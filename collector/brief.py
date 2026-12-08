"""Section summaries and questions, written by an AI model.

Works with either of two services; add ONE key as a GitHub secret:
  ANTHROPIC_API_KEY  -> Claude (default model claude-haiku-5-5)
  GEMINI_API_KEY     -> Google Gemini free tier (a Flash-Lite model)

Summaries are kept and reused until they are older than `refresh_minutes`,
so the model is asked only a few dozen times a day even though the page
rebuilds every 15 minutes. The model sees only the items already on the
page, and is told to use nothing else.
"""

import json
import os
import re
import time
from datetime import timedelta

from . import fmt, net

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"
BATCH_CHARS = 9000      # material per request

SYSTEM = """You write the short notes at the top of each section of a personal daily news sheet.
For each section you get its material. Write:
1. "summary": 2-3 sentences of plain, calm newspaper prose saying what matters in it today.
2. "questions": the requested number of open questions worth thinking about.

Rules:
- Use ONLY facts found in that section's material. Never add names, numbers, scores, dates or events that are not in it. If the material is thin, write less.
- Headlines are claims made by their publishers; attribute when it matters ("Reuters reports...").
- Government and politics: strictly neutral and even-handed. Describe what happened and who said or did it; no loaded words, no verdicts, no taking sides.
- Sports: name the results and what's next; no hype.
- Questions: thoughtful and open-ended (causes, trade-offs, what to watch, what it means for a reader in Cincinnati). Not leading, not partisan, not trivia. Under 25 words each.
- No exclamation marks. No preamble.
- If a section includes "Special instructions", follow them for that section.
Return JSON only: {"sections":[{"id":"...","summary":"...","questions":["..."]}]}"""


# ------------------------------------------------------------------ material

def _lines_games(days, limit=14):
    out = []
    for day in days:
        games = day.get("games") or []
        if not games:
            continue
        out.append(f"{day['label']}:")
        for g in games[:limit]:
            a, h = g["away"], g["home"]
            an = (f"No. {a['rank']} " if a.get("rank") else "") + a["name"]
            hn = (f"No. {h['rank']} " if h.get("rank") else "") + h["name"]
            if g["state"] == "pre":
                out.append(f"  {an} at {hn}, {g['status']}")
            else:
                out.append(f"  {an} {a['score']}, {hn} {h['score']} ({g['status']})")
    return out


def material(section):
    d, kind = section.get("data") or {}, section.get("kind")
    lines = []
    if kind == "weather":
        for p in d.get("places", []):
            lines.append(f"{p['name']} now: {p['now']}")
            lines += [f"  {r['day']}: {r['sky']}, high {r['high']}, low {r['low']}, precip {r['precip']}"
                      for r in p.get("rows", [])]
            lines += [f"  ALERT: {a['event']} {a['until']}" for a in p.get("alerts", [])]
    elif kind == "astrology":
        n = d.get("natal", {})
        lines.append("Reader's birth chart: " + "; ".join(f"{k} {v}" for k, v in n.items()))
        lines.append(f"Today: {d.get('moon', '')}; {d.get('phase', '')}.")
        if d.get("retrograde"):
            lines.append("Retrograde today: " + ", ".join(d["retrograde"]))
        lines.append("Today's planets: " + "; ".join(f"{k} {v}" for k, v in d.get("today", {}).items()))
        lines.append("Transits to the reader's chart (tightest first): "
                     + "; ".join(f"{a['text']} ({a['orb']}°)" for a in d.get("aspects", [])))
    elif kind == "teams":
        for r in d.get("rows", []):
            if r.get("error"):
                continue
            bits = [f"{r['team']} ({r.get('record') or 'no record'}{', ' + r['standing'] if r.get('standing') else ''})"]
            if r.get("live"):
                bits.append(f"playing now: {r['live']['text']}, {r['live']['detail']}")
            if r.get("last"):
                bits.append(f"last: {r['last']['text']} on {r['last']['when']}")
            if r.get("next"):
                bits.append(f"next: {r['next']['text']} on {r['next']['when']}")
            lines.append("; ".join(bits))
    elif kind == "league":
        if d.get("poll"):
            lines.append(d["poll"]["headline"] + ": " + ", ".join(
                f"{r['rank']}. {r['team']} ({r['record']}, prev {r['prev']})" for r in d["poll"]["rows"][:15]))
        for g in d.get("standings") or []:
            lines.append(f"{g['name']} standings ({', '.join(g['columns'])}): " + "; ".join(
                f"{r['team']} {' '.join(r['values'])}" for r in g["rows"][:8]))
        lines += _lines_games(d.get("days") or [])
    elif kind in ("news", "web"):
        for i in (d.get("items") or [])[:14]:
            line = f"- {i['title']}"
            if i.get("source"):
                line += f" ({i['source']})"
            if i.get("blurb"):
                line += f": {i['blurb']}"
            lines.append(line)
    elif kind == "on_this_day":
        lines += [f"- {e['year']}: {e['text']}" for e in d.get("events", [])]
    elif kind == "markets":
        lines += [f"- {r['name']}: {r.get('last')} ({r.get('pct')} today, {r.get('ytd')} YTD)"
                  for r in d.get("rows", []) if not r.get("error")]
    text = "\n".join(lines)
    return text[:2400]


# ------------------------------------------------------------------ model call

def _prompt(payload_sections):
    return "\n\n".join(
        f"### Section id: {s['id']}\nTitle: {s['title']}\nQuestions wanted: {s['n_questions']}\n"
        + (f"Special instructions: {s['style']}\n" if s.get("style") else "")
        + f"Material:\n{s['material']}"
        for s in payload_sections)


def _parse(content):
    content = (content or "").strip()
    if not content:
        raise ValueError("empty reply")
    match = re.search(r"\{.*\}", content, re.S)
    try:
        return json.loads(match.group(0) if match else content)
    except ValueError:
        raise ValueError(f"reply was not JSON: {content[:200]!r}")


def _ask_anthropic(model, prompt, key):
    resp = net.post_json(ANTHROPIC_URL, {
        "model": model,
        "max_tokens": 2500,
        "temperature": 0.3,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": prompt}],
    }, headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                "content-type": "application/json"})
    text = "".join(part.get("text", "") for part in resp.get("content") or [] if part.get("type") == "text")
    return _parse(text)


_gemini_model = None


def _gemini_pick(key, wanted):
    """Use the configured model if it exists, else the newest Flash-Lite model."""
    global _gemini_model
    if _gemini_model:
        return _gemini_model
    try:
        listing = net.get_json(f"{GEMINI_URL}/models", params={"pageSize": 1000},
                               headers={"x-goog-api-key": key}, retries=0)
        names = [m["name"].split("/", 1)[-1] for m in listing.get("models", [])
                 if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    except Exception:  # noqa: BLE001
        names = []
    if wanted in names or not names:
        _gemini_model = wanted
    else:
        lite = [n for n in names if "flash-lite" in n and "preview" not in n and "exp" not in n]
        def version(n):
            nums = re.findall(r"\d+(?:\.\d+)?", n)
            return float(nums[0]) if nums else 0.0
        _gemini_model = max(lite, key=version) if lite else wanted
    print(f"[briefs] using Gemini model {_gemini_model}")
    return _gemini_model


def _ask_gemini(model, prompt, key):
    model = _gemini_pick(key, model)
    resp = net.post_json(f"{GEMINI_URL}/models/{model}:generateContent", {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3, "maxOutputTokens": 2500,
                             "responseMimeType": "application/json"},
    }, headers={"x-goog-api-key": key, "content-type": "application/json"})
    cands = resp.get("candidates") or [{}]
    parts = ((cands[0].get("content") or {}).get("parts")) or []
    return _parse("".join(p.get("text", "") for p in parts))


def _provider(opts):
    """Return (name, caller, model, key) for whichever key is present."""
    anthropic = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    gemini = os.environ.get("GEMINI_API_KEY", "").strip()
    choice = (opts.get("provider") or "auto").lower()
    if anthropic and choice in ("auto", "anthropic", "claude"):
        return "Claude", _ask_anthropic, opts.get("anthropic_model", "claude-haiku-5-5"), anthropic
    if gemini and choice in ("auto", "gemini", "google"):
        return "Gemini", _ask_gemini, opts.get("gemini_model", "gemini-flash-lite-latest"), gemini
    return None


def add_briefs(cfg, sections, sections_cfg, previous):
    opts = cfg.get("briefs") or {}
    if opts.get("enabled", True) is False:
        return
    provider = _provider(opts)
    now = fmt.now()
    default_refresh = int(opts.get("refresh_minutes", 120))
    default_q = int(opts.get("questions", 2))

    todo = []
    for sec, conf in zip(sections, sections_cfg):
        if conf.get("brief") is False or not sec.get("data"):
            continue
        old = (previous.get(sec["id"]) or {}).get("brief")
        refresh = int(conf.get("brief_refresh_minutes", default_refresh))
        made = fmt.parse_iso(old.get("made_at")) if old else None
        if old and made and now - made < timedelta(minutes=refresh):
            sec["brief"] = old
            continue
        mat = material(sec)
        if not mat.strip():
            continue
        if old:
            sec["brief"] = old        # keep the older note if the new request fails
        todo.append({"id": sec["id"], "title": sec["title"], "material": mat,
                     "n_questions": int(conf.get("questions", default_q)),
                     "style": conf.get("brief_style", "")})

    if not todo:
        print("[briefs] all summaries are fresh; no model calls this run")
        return
    if not provider:
        print("[briefs] no ANTHROPIC_API_KEY or GEMINI_API_KEY secret, so summaries were skipped")
        return
    name, ask, model, key = provider

    batches, cur, size = [], [], 0
    for item in todo:
        if cur and size + len(item["material"]) > BATCH_CHARS:
            batches.append(cur)
            cur, size = [], 0
        cur.append(item)
        size += len(item["material"])
    if cur:
        batches.append(cur)

    by_id = {s["id"]: s for s in sections}
    made_at = now.isoformat()
    for batch in batches:
        result, err = None, ""
        try:
            result = ask(model, _prompt(batch), key)
        except Exception as e:  # noqa: BLE001
            err = f"{name} {model}: {e}"
        if result is None:
            print(f"[briefs] could not write summaries for {[b['id'] for b in batch]} ({err})")
            continue
        for r in result.get("sections") or []:
            sec = by_id.get(r.get("id"))
            if not sec or not r.get("summary"):
                continue
            want = next((b["n_questions"] for b in batch if b["id"] == r["id"]), 2)
            sec["brief"] = {
                "summary": str(r["summary"]).strip(),
                "questions": [str(q).strip() for q in (r.get("questions") or [])][:want],
                "made_at": made_at,
                "as_of": fmt.clock(now),
            }
        print(f"[briefs] {name} wrote {len(result.get('sections') or [])} summaries for {[b['id'] for b in batch]}")
        time.sleep(4)
