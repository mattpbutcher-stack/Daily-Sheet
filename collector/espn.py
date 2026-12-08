"""Scores, schedules, standings and polls from ESPN's public JSON feeds.

These are the same feeds espn.com uses. They are free and need no key, but
they are unofficial, so if ESPN changes a field name this is the file to fix.
"""

import re
from datetime import timedelta

from . import fmt, net

SITE = "https://site.api.espn.com/apis/site/v2/sports"
STANDINGS = "https://site.api.espn.com/apis/v2/sports"

# Short names you can use for `league:` in config.yaml.
# Anything else in the form "sport/league" (as in ESPN's URLs) also works.
LEAGUES = {
    "nfl": "football/nfl",
    "ncaaf": "football/college-football",
    "nba": "basketball/nba",
    "wnba": "basketball/wnba",
    "ncaam": "basketball/mens-college-basketball",
    "ncaaw": "basketball/womens-college-basketball",
    "mlb": "baseball/mlb",
    "nhl": "hockey/nhl",
    "mls": "soccer/usa.1",
    "nwsl": "soccer/usa.nwsl",
    "epl": "soccer/eng.1",
    "laliga": "soccer/esp.1",
    "bundesliga": "soccer/ger.1",
    "seriea": "soccer/ita.1",
    "ligue1": "soccer/fra.1",
    "ucl": "soccer/uefa.champions",
}


def league_path(league):
    key = str(league).strip().lower()
    if key in LEAGUES:
        return LEAGUES[key]
    if "/" in key:
        return key
    raise ValueError(f'Unknown league "{league}". Use one of: {", ".join(LEAGUES)} '
                     f'or an ESPN path like "basketball/nba".')


def is_college(league):
    return "college" in league_path(league)


def is_soccer(league):
    return league_path(league).startswith("soccer/")


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


# ---------------------------------------------------------------- teams

def list_teams(league):
    data = net.get_json(f"{SITE}/{league_path(league)}/teams", params={"limit": 1000})
    teams = []
    for sport in data.get("sports", []):
        for lg in sport.get("leagues", []):
            for t in lg.get("teams", []):
                teams.append(t.get("team", t))
    if not teams:
        raise net.FetchError(f"ESPN returned no {league} teams")
    return teams


def resolve_team(league, query):
    """Find a team by ESPN id, abbreviation, school/city, short name or full name."""
    teams = list_teams(league)
    q = str(query).strip()
    if q.isdigit():
        for t in teams:
            if str(t.get("id")) == q:
                return t
    nq = _norm(q)
    for fields in (("abbreviation",), ("location",), ("shortDisplayName",),
                   ("displayName",), ("name", "nickname")):
        hits = [t for t in teams if any(_norm(t.get(f)) == nq for f in fields)]
        if len(hits) == 1:
            return hits[0]
    hits = [t for t in teams if nq and nq in _norm(t.get("displayName"))]
    if len(hits) == 1:
        return hits[0]
    if hits:
        names = ", ".join(sorted(t.get("displayName", "?") for t in hits)[:6])
        raise ValueError(f'"{q}" matches more than one {league} team ({names}); be more specific')
    raise ValueError(f'could not find a {league} team called "{q}"')


# ---------------------------------------------------------------- games

def _score(v):
    if isinstance(v, dict):
        v = v.get("displayValue", v.get("value"))
    if v is None or v == "":
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


def _side(c, ranks=None, college=True):
    team = c.get("team") or {}
    tid = str(team.get("id") or c.get("id") or "")
    rank = None  # rankings only mean something in college sports
    if college and ranks is not None:
        rank = ranks.get(tid)
    elif college:
        cr = (c.get("curatedRank") or {}).get("current")
        if isinstance(cr, int) and 0 < cr <= 25:
            rank = cr
    record = None
    recs = c.get("records") or c.get("record") or []
    if isinstance(recs, list) and recs:
        record = recs[0].get("summary") or recs[0].get("displayValue")
    return {
        "id": tid,
        "name": team.get("shortDisplayName") or team.get("displayName") or team.get("name") or "?",
        "abbr": team.get("abbreviation") or "",
        "score": _score(c.get("score")),
        "winner": bool(c.get("winner")),
        "rank": rank,
        "record": record,
    }


def _tv(comp):
    names = []
    for b in comp.get("broadcasts") or []:
        for n in b.get("names") or []:
            names.append(n)
        media = b.get("media") or {}
        if media.get("shortName"):
            names.append(media["shortName"])
    for b in comp.get("geoBroadcasts") or []:
        media = b.get("media") or {}
        if media.get("shortName"):
            names.append(media["shortName"])
    out = []
    for n in names:
        if n and n not in out:
            out.append(n)
    return ", ".join(out[:2])


def channels(comp):
    """Every channel for a game: [{name, kind: tv|streaming|radio, market: national|home|away}]."""
    out, seen = [], set()
    for b in comp.get("geoBroadcasts") or []:
        name = (b.get("media") or {}).get("shortName")
        kind = ((b.get("type") or {}).get("shortName") or "TV").lower()
        market = ((b.get("market") or {}).get("type") or "National").lower()
        if name and (name, market) not in seen:
            seen.add((name, market))
            out.append({"name": name, "kind": "streaming" if "stream" in kind else ("radio" if "radio" in kind else "tv"),
                        "market": market})
    if not out:
        for b in comp.get("broadcasts") or []:
            market = (b.get("market") or "national").lower() if isinstance(b.get("market"), str) \
                else ((b.get("market") or {}).get("type") or "national").lower()
            names = list(b.get("names") or [])
            if (b.get("media") or {}).get("shortName"):
                names.append(b["media"]["shortName"])
            for name in names:
                if (name, market) not in seen:
                    seen.add((name, market))
                    stream = any(x in name.lower() for x in ("espn+", "peacock", "prime", "paramount+", "max", "apple tv", "netflix", "youtube"))
                    out.append({"name": name, "kind": "streaming" if stream else "tv", "market": market})
    return out


def _link(ev, league):
    for l in ev.get("links") or []:
        rel = " ".join(l.get("rel") or []) + " " + (l.get("text") or "")
        if l.get("href") and ("summary" in rel.lower() or "gamecast" in rel.lower()):
            return l["href"]
    for l in ev.get("links") or []:
        if l.get("href"):
            return l["href"]
    gid = ev.get("id")
    if not gid:
        return None
    path = league_path(league)
    if path.startswith("soccer/"):
        return f"https://www.espn.com/soccer/match/_/gameId/{gid}"
    return f"https://www.espn.com/{path.split('/')[1]}/game/_/gameId/{gid}"


def normalize_game(ev, league, ranks=None):
    comp = (ev.get("competitions") or [{}])[0]
    st = (comp.get("status") or ev.get("status") or {}).get("type") or {}
    sides = {}
    college = is_college(league)
    for i, c in enumerate(comp.get("competitors") or []):
        ha = c.get("homeAway") or ("home" if i == 0 else "away")
        sides[ha] = _side(c, ranks, college)
    notes = comp.get("notes") or []
    return {
        "id": str(ev.get("id") or ""),
        "start": fmt.parse_iso(ev.get("date") or comp.get("date")),
        "time_valid": comp.get("timeValid", ev.get("timeValid", True)) is not False,
        "state": st.get("state") or "pre",
        "completed": bool(st.get("completed")),
        "detail": st.get("shortDetail") or st.get("detail") or st.get("description") or "",
        "home": sides.get("home") or {"name": "?", "id": "", "score": None, "winner": False, "rank": None, "record": None},
        "away": sides.get("away") or {"name": "?", "id": "", "score": None, "winner": False, "rank": None, "record": None},
        "neutral": bool(comp.get("neutralSite")),
        "tv": _tv(comp),
        "channels": channels(comp),
        "link": _link(ev, league),
        "note": (notes[0].get("headline") if notes else None),
    }


def scoreboard(league, day, group=None, ranks=None):
    params = {"dates": day.strftime("%Y%m%d"), "limit": 500}
    if group:
        params["groups"] = str(group)
    data = net.get_json(f"{SITE}/{league_path(league)}/scoreboard", params=params)
    return [normalize_game(ev, league, ranks) for ev in data.get("events") or []]


# ---------------------------------------------------------------- one team

def _opp_label(opp):
    return (f"No. {opp['rank']} " if opp.get("rank") else "") + opp["name"]


def _perspective(g, team_id):
    home, away = g["home"], g["away"]
    me, opp = (home, away) if home["id"] == team_id else (away, home)
    where = "vs." if (me is home or g["neutral"]) else "at"
    return me, opp, where


def team_snapshot(league, query, label=None):
    team = resolve_team(league, query)
    tid = str(team.get("id"))
    path = league_path(league)
    url = f"{SITE}/{path}/teams/{tid}/schedule"
    data = net.get_json(url)
    events = {str(e.get("id")): e for e in data.get("events") or []}

    def upcoming_exists():
        for e in events.values():
            st = ((e.get("competitions") or [{}])[0].get("status") or {}).get("type") or {}
            if st.get("state") in ("pre", "in"):
                return True
        return False

    if not upcoming_exists():
        # Soccer lists fixtures separately; other sports list playoffs separately.
        extra = {"fixture": "true"} if is_soccer(league) else {"seasontype": 3}
        try:
            more = net.get_json(url, params=extra)
            for e in more.get("events") or []:
                events.setdefault(str(e.get("id")), e)
        except net.FetchError:
            pass

    games = [normalize_game(e, league) for e in events.values()]
    games = [g for g in games if g["start"]]
    games.sort(key=lambda g: g["start"])
    info = data.get("team") or {}
    row = {
        "team": label or team.get("shortDisplayName") or team.get("displayName"),
        "link": next((l.get("href") for l in team.get("links") or [] if l.get("href")), None),
        "record": info.get("recordSummary") or "",
        "standing": info.get("standingSummary") or "",
        "live": None, "last": None, "next": None,
    }

    now = fmt.now()
    finished = [g for g in games if g["state"] == "post"]
    live = [g for g in games if g["state"] == "in"]
    ahead = [g for g in games if g["state"] == "pre" and g["start"] >= now - timedelta(hours=6)]

    if live:
        g = live[0]
        me, opp, where = _perspective(g, tid)
        row["live"] = {
            "text": f"{me['score'] or 0}–{opp['score'] or 0} {where} {_opp_label(opp)}",
            "detail": g["detail"], "tv": g["tv"], "link": g["link"],
        }
    if finished:
        g = finished[-1]
        me, opp, where = _perspective(g, tid)
        if g["completed"] and me["score"] is not None:
            if me["winner"]:
                res = "W"
            elif opp["winner"]:
                res = "L"
            else:
                res = "D" if is_soccer(league) else "T"
            text = f"{res} {me['score']}–{opp['score']} {where} {_opp_label(opp)}"
        else:
            text = f"{g['detail'] or 'No result'} {where} {_opp_label(opp)}"
        row["last"] = {"text": text, "when": fmt.day_date(fmt.local(g["start"])), "link": g["link"]}
    if ahead:
        g = ahead[0]
        me, opp, where = _perspective(g, tid)
        row["next"] = {
            "text": f"{where} {_opp_label(opp)}",
            "when": fmt.game_time(g["start"], g["time_valid"]),
            "tv": g["tv"], "link": g["link"], "note": g["note"],
        }
    return row


# ---------------------------------------------------------------- standings

def _stat(entry, key):
    k = key.lower()
    stats = entry.get("stats") or []
    for s in stats:
        if str(s.get("type", "")).lower() == k:
            return s.get("displayValue") or s.get("summary")
    for s in stats:
        if str(s.get("name", "")).lower() == k:
            return s.get("displayValue") or s.get("summary")
    return None


def _num(v):
    try:
        return float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None


DEFAULT_COLUMNS = {
    "college": [("Conf.", "vsconf"), ("Overall", "total"), ("Strk", "streak")],
    "soccer": [("Pts", "points"), ("GP", "gamesPlayed"), ("GD", "pointDifferential")],
    "pro": [("W", "wins"), ("L", "losses"), ("GB", "gamesBehind"), ("Strk", "streak")],
}


def standings(league, group=None, columns=None, limit=None):
    params = {"group": str(group)} if group else None
    data = net.get_json(f"{STANDINGS}/{league_path(league)}/standings", params=params)

    found = []

    def walk(node):
        st = node.get("standings") or {}
        if st.get("entries"):
            found.append((node.get("name") or node.get("shortName") or "", st["entries"]))
        for ch in node.get("children") or []:
            walk(ch)

    walk(data)
    if not found:
        raise net.FetchError("ESPN returned no standings")

    if columns:
        cols = [(c["label"], c["stat"]) for c in columns]
    elif is_college(league):
        cols = DEFAULT_COLUMNS["college"]
    elif is_soccer(league):
        cols = DEFAULT_COLUMNS["soccer"]
    else:
        cols = DEFAULT_COLUMNS["pro"]

    groups = []
    for name, entries in found:
        rows = []
        for e in entries:
            t = e.get("team") or {}
            seed = _num(_stat(e, "playoffSeed"))
            pct = _num(_stat(e, "winPercent")) or 0.0
            rows.append({
                "team": t.get("shortDisplayName") or t.get("location") or t.get("displayName") or "?",
                "values": [(_stat(e, key) or "—") for _, key in cols],
                "_seed": seed, "_pct": pct,
            })
        if rows and all(r["_seed"] is not None for r in rows):
            rows.sort(key=lambda r: r["_seed"])
        else:
            rows.sort(key=lambda r: -r["_pct"])
        for r in rows:
            r.pop("_seed"), r.pop("_pct")
        if limit:
            rows = rows[:limit]
        groups.append({"name": name, "columns": [c[0] for c in cols], "rows": rows})
    return groups


# ---------------------------------------------------------------- polls

def poll(league, which="AP Top 25"):
    data = net.get_json(f"{SITE}/{league_path(league)}/rankings")
    want = which.lower()
    chosen = None
    for r in data.get("rankings") or []:
        names = [str(r.get(k, "")).lower() for k in ("name", "shortName", "type")]
        if want in names or any(want in n for n in names if n):
            chosen = r
            break
    if not chosen:
        raise net.FetchError(f'ESPN has no poll called "{which}" right now')
    rows, ranks = [], {}
    for r in chosen.get("ranks") or []:
        t = r.get("team") or {}
        prev = r.get("previous")
        rows.append({
            "rank": r.get("current"),
            "team": t.get("location") or t.get("nickname") or t.get("name") or "?",
            "record": r.get("recordSummary") or "",
            "points": int(r["points"]) if isinstance(r.get("points"), (int, float)) else "",
            "first": r.get("firstPlaceVotes") or 0,
            "prev": prev if prev else "NR",
        })
        if t.get("id") and r.get("current"):
            ranks[str(t["id"])] = r["current"]
    released = fmt.parse_iso(chosen.get("date"))
    name = chosen.get("name") or which
    week = re.search(r"\b(Week \d+|Preseason|Final)\b", chosen.get("headline") or "", re.I)
    return {
        "name": name,
        "headline": f"{name}, {week.group(1)}" if week else name,
        "released": fmt.day_date(fmt.local(released)) if released else "",
        "rows": rows,
    }, ranks
