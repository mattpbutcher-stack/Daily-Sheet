"""Build the page: read config.yaml, collect every section, write public/.

Run locally with:   python -m collector.main
"""

import json
import os
import random
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import fmt, net
from .sources import BUILDERS

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "public"


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "section"


def previous_url(cfg):
    """Where the last published copy lives, so a failed source can fall back to it."""
    if cfg.get("site_url"):
        return cfg["site_url"].rstrip("/") + "/data.json"
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" not in repo:
        return None
    owner, name = repo.split("/", 1)
    owner = owner.lower()
    if name.lower() == f"{owner}.github.io":
        return f"https://{owner}.github.io/data.json"
    return f"https://{owner}.github.io/{name}/data.json"


def load_previous(cfg):
    url = previous_url(cfg)
    if not url:
        return {}
    try:
        data = net.get_json(url, timeout=10, retries=0)
        return {s["id"]: s for s in data.get("sections", []) if s.get("data")}
    except Exception:  # noqa: BLE001 - first run, or site not up yet
        return {}


def describe(kind, d):
    """One-line summary of a section for the build log."""
    if kind == "league":
        parts = [f"{sum(len(day['games']) for day in d.get('days', []))} games"]
        if d.get("poll"):
            parts.append(f"poll of {len(d['poll']['rows'])}")
        for g in d.get("standings") or []:
            parts.append(f"{g['name']} standings ({len(g['rows'])})")
        return "; ".join(parts)
    if kind in ("news", "web"):
        return f"{len(d.get('items', []))} headlines"
    if kind in ("teams", "markets"):
        rows = d.get("rows", [])
        return f"{sum(1 for r in rows if not r.get('error'))}/{len(rows)} loaded"
    if kind == "weather":
        return f"{len(d.get('places', []))} place(s)"
    if kind == "tv":
        return f"{len(d.get('rows', []))} games on TV"
    if kind == "on_this_day":
        return f"{len(d.get('events', []))} events"
    if kind == "astrology":
        return f"{d.get('big3', '')}; {len(d.get('aspects', []))} transits"
    return ""


def quote_of_the_day(path):
    """Pick today's quote: a fixed shuffle per year, so no repeats until the list runs out."""
    if not path.exists():
        return None
    quotes = [q for q in (yaml.safe_load(path.read_text(encoding="utf-8")) or []) if q and q.get("text")]
    if not quotes:
        return None
    day = fmt.today()
    order = list(range(len(quotes)))
    random.Random(day.year).shuffle(order)
    return quotes[order[(day.timetuple().tm_yday - 1) % len(quotes)]]


def run_section(sec):
    kind = sec.get("type")
    builder = BUILDERS.get(kind)
    started = time.time()
    if not builder:
        raise ValueError(f'unknown section type "{kind}" (use one of: {", ".join(BUILDERS)})')
    data, notes = builder(sec)
    return data, notes, time.time() - started


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    fmt.set_timezone(cfg.get("timezone", "America/New_York"))
    sections_cfg, part = [], ""
    for s in cfg.get("sections") or []:
        if not s:
            continue
        part = s.get("part", part)          # a section's part carries on to the ones after it
        if s.get("hide"):
            continue
        s["_part"] = part
        s.setdefault("id", slug(s.get("title", s.get("type"))))
        sections_cfg.append(s)

    # The TV schedule also lists every game of the teams in the team sections.
    follow = [t for s in sections_cfg if s.get("type") == "teams" for t in s.get("teams") or []]
    for s in sections_cfg:
        if s.get("type") == "tv" and s.get("follow_my_teams", True):
            s["_follow"] = follow

    previous = load_previous(cfg)
    built_at = fmt.now()

    with ThreadPoolExecutor(max_workers=6) as ex:
        futures = [ex.submit(run_section, s) for s in sections_cfg]

    sections, failures = [], 0
    for sec, fut in zip(sections_cfg, futures):
        out = {"id": sec["id"], "title": sec.get("title", sec["id"]), "kind": sec.get("type"),
               "part": sec["_part"], "short": sec.get("short", sec.get("title", sec["id"])),
               "data": None, "notes": [], "error": None, "stale": None,
               "updated": fmt.stamp(built_at)}
        try:
            data, notes, secs = fut.result()
            out["data"], out["notes"] = data, notes
            print(f"[ok]     {out['title']}  ({secs:.1f}s)  {describe(out['kind'], data)}"
                  + (f"  notes: {notes}" if notes else ""))
            for r in data.get("rows") or []:
                if r.get("error"):
                    print(f"           ! {r.get('team') or r.get('name')}: {r['error']}")
        except Exception as e:  # noqa: BLE001
            failures += 1
            out["error"] = str(e) or e.__class__.__name__
            old = previous.get(sec["id"])
            if old and old.get("kind") == out["kind"]:
                out["data"] = old["data"]
                out["stale"] = old.get("stale") or old.get("updated")
            print(f"[failed] {out['title']}: {out['error']}" + ("  (showing last good copy)" if out["data"] else ""))
        sections.append(out)

    parts = []
    for sec in sections:
        if not parts or parts[-1]["name"] != sec["part"]:
            parts.append({"name": sec["part"], "id": slug(sec["part"] or "main"), "sections": []})
        parts[-1]["sections"].append(sec)

    page = {
        "title": cfg.get("title", "THE DAILY SHEET"),
        "dateline_place": cfg.get("dateline_place", ""),
        "quote": quote_of_the_day(ROOT / "quotes.yaml"),
        "parts": parts,
        "subtitle": cfg.get("subtitle", ""),
        "date_line": fmt.long_date(fmt.today()),
        "updated_line": fmt.stamp(built_at),
        "updated_clock": f"{fmt.clock(built_at)} {fmt.local(built_at).strftime('%Z')}",
        "generated_at": built_at.isoformat(),
        "reload_minutes": int(cfg.get("auto_reload_minutes", 0) or 0),
        "footer": cfg.get("footer", ""),
        "sections": sections,
    }

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    env = Environment(loader=FileSystemLoader(ROOT / "templates"),
                      autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    (OUT / "index.html").write_text(env.get_template("page.html").render(**page), encoding="utf-8")
    (OUT / "data.json").write_text(json.dumps(page, indent=1, default=str), encoding="utf-8")
    for f in (ROOT / "static").iterdir():
        if f.is_file():
            shutil.copy(f, OUT / f.name)

    print(f"\nBuilt {len(sections)} sections ({failures} failed) -> {OUT / 'index.html'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
