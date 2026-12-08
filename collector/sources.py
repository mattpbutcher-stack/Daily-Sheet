"""One builder per section type. Each returns (data, notes).

`data` is display-ready (already formatted) so the page template stays simple
and the same data can be reused if a later run fails. `notes` are short
messages shown under the section (for example, a team that wasn't found).
"""

import calendar
import html
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, quote_plus, urljoin
from zoneinfo import ZoneInfo

import feedparser
from bs4 import BeautifulSoup

from . import astro, espn, fmt, net


# ================================================================ weather

WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Showers", 81: "Showers", 82: "Heavy showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorms", 96: "Thunderstorms, hail", 99: "Thunderstorms, hail",
}
COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def _compass(deg):
    if deg is None:
        return ""
    return COMPASS[int((deg % 360) / 22.5 + 0.5) % 16]


def build_weather(sec):
    places, notes = [], []
    for p in sec.get("places") or []:
        lat, lon = p["lat"], p["lon"]
        data = net.get_json("https://api.open-meteo.com/v1/forecast", params={
            "latitude": lat, "longitude": lon,
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                       "weather_code,wind_speed_10m,wind_direction_10m,wind_gusts_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max,sunrise,sunset",
            "temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
            "precipitation_unit": "inch", "timezone": fmt.tz().key,
            "forecast_days": int(sec.get("days", 5)),
        })
        cur = data.get("current") or {}
        now_line = (
            f"{round(cur.get('temperature_2m', 0))}°, "
            f"{WMO.get(cur.get('weather_code'), 'Conditions unknown').lower()}; "
            f"feels like {round(cur.get('apparent_temperature', 0))}°. "
            f"Wind {_compass(cur.get('wind_direction_10m'))} {round(cur.get('wind_speed_10m', 0))} mph"
        )
        gust = cur.get("wind_gusts_10m")
        if gust and gust >= (cur.get("wind_speed_10m") or 0) + 8:
            now_line += f", gusts to {round(gust)}"
        now_line += f". Humidity {round(cur.get('relative_humidity_2m', 0))}%."

        d = data.get("daily") or {}
        rows = []
        for i, day in enumerate(d.get("time") or []):
            dd = datetime.fromisoformat(day).date()
            label = "Today" if dd == fmt.today() else ("Tomorrow" if (dd - fmt.today()).days == 1
                                                         else fmt.day_date(dd))
            pp = (d.get("precipitation_probability_max") or [None] * 99)[i]
            rows.append({
                "day": label,
                "sky": WMO.get((d.get("weather_code") or [None] * 99)[i], "—"),
                "high": f"{round(d['temperature_2m_max'][i])}°",
                "low": f"{round(d['temperature_2m_min'][i])}°",
                "precip": f"{pp}%" if pp is not None else "—",
            })
        sun = ""
        if d.get("sunrise") and d.get("sunset"):
            sr = datetime.fromisoformat(d["sunrise"][0]).replace(tzinfo=fmt.tz())
            ss = datetime.fromisoformat(d["sunset"][0]).replace(tzinfo=fmt.tz())
            sun = f"Sunrise {fmt.clock(sr)}, sunset {fmt.clock(ss)}"

        alerts = []
        if sec.get("alerts", True):
            try:
                a = net.get_json("https://api.weather.gov/alerts/active",
                                 params={"point": f"{lat},{lon}"},
                                 headers={"Accept": "application/geo+json"})
                for f in a.get("features") or []:
                    pr = f.get("properties") or {}
                    until = fmt.parse_iso(pr.get("ends") or pr.get("expires"))
                    alerts.append({
                        "event": pr.get("event") or "Weather alert",
                        "until": f"until {fmt.game_time(until)}" if until else "",
                    })
            except net.FetchError as e:
                notes.append(f"Weather alerts unavailable ({e}).")
        places.append({
            "name": p.get("name", f"{lat}, {lon}"),
            "now": now_line, "sun": sun, "rows": rows, "alerts": alerts,
            "link": f"https://forecast.weather.gov/MapClick.php?lat={lat}&lon={lon}",
        })
    return {"places": places}, notes


# ================================================================ markets

def _chart(symbol):
    last_error = None
    for host in ("query1", "query2"):
        try:
            return net.get_json(
                f"https://{host}.finance.yahoo.com/v8/finance/chart/{quote(symbol, safe='')}",
                params={"range": "1y", "interval": "1d", "includePrePost": "false"},
                retries=0)
        except net.FetchError as e:
            last_error = e
    raise last_error


def _quote(symbol):
    res = (_chart(symbol).get("chart") or {}).get("result") or []
    if not res:
        raise net.FetchError(f"no data for {symbol}")
    res = res[0]
    meta = res.get("meta") or {}
    zone = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
    ts = res.get("timestamp") or []
    closes = ((res.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    pts = [(datetime.fromtimestamp(t, zone).date(), c) for t, c in zip(ts, closes) if c is not None]
    price = meta.get("regularMarketPrice") or (pts[-1][1] if pts else None)
    if price is None:
        raise net.FetchError(f"no price for {symbol}")
    mtime = (datetime.fromtimestamp(meta["regularMarketTime"], timezone.utc)
             if meta.get("regularMarketTime") else fmt.now())
    mday = mtime.astimezone(zone).date()

    before = [c for d, c in pts if d < mday]
    prev = before[-1] if before else meta.get("chartPreviousClose")
    month_ago = [c for d, c in pts if d <= mday - timedelta(days=30)]
    last_year = [c for d, c in pts if d.year < mday.year]
    year_closes = [c for d, c in pts if d >= mday - timedelta(days=365)] + [price]

    def pct(base):
        return (price / base - 1) * 100 if base else None

    lo = meta.get("fiftyTwoWeekLow") or min(year_closes)
    hi = meta.get("fiftyTwoWeekHigh") or max(year_closes)
    return {
        "price": price,
        "change": price - prev if prev else None,
        "pct": pct(prev),
        "month": pct(month_ago[-1]) if month_ago else None,
        "ytd": pct(last_year[-1]) if last_year else None,
        "low": lo, "high": hi,
        "time": mtime,
        "name": meta.get("shortName") or meta.get("longName") or symbol,
    }


def build_markets(sec):
    items = sec.get("symbols") or []
    notes, rows, times = [], [], []

    def one(item):
        sym = item["symbol"] if isinstance(item, dict) else str(item)
        name = item.get("name") if isinstance(item, dict) else None
        try:
            q = _quote(sym)
        except Exception as e:  # noqa: BLE001 - one bad symbol shouldn't sink the table
            return {"name": name or sym, "symbol": sym, "error": str(e)}
        times.append(q["time"])
        dec = 2
        return {
            "name": name or q["name"], "symbol": sym,
            "last": fmt.number(q["price"], dec),
            "change": fmt.signed(q["change"], dec),
            "pct": fmt.signed(q["pct"], 2, "%"),
            "month": fmt.signed(q["month"], 1, "%"),
            "ytd": fmt.signed(q["ytd"], 1, "%"),
            "range": f"{fmt.number(q['low'], dec)} – {fmt.number(q['high'], dec)}",
            "link": f"https://finance.yahoo.com/quote/{quote(sym, safe='')}",
        }

    # Yahoo limits bursts, so ask for one symbol at a time with a short pause.
    rows = []
    for item in items:
        if len(rows) >= 2 and all("429" in (r.get("error") or "") for r in rows):
            # Yahoo is turning this server away; don't keep knocking.
            rows.append({"name": item.get("name") or item["symbol"], "symbol": item["symbol"],
                         "error": rows[0]["error"]})
            continue
        rows.append(one(item))
        time.sleep(1.0)
    bad = [r for r in rows if r.get("error")]
    if bad and len(bad) == len(rows):
        raise net.FetchError(bad[0]["error"])
    for r in bad:
        print(f"  [{sec.get('title')}] {r['name']}: {r['error']}")
    asof = f"Prices as of {fmt.stamp(max(times))}. Quotes may be delayed." if times else ""
    return {"rows": rows, "asof": asof}, notes


# ================================================================ teams

def build_teams(sec):
    teams = sec.get("teams") or []

    def one(t):
        try:
            return espn.team_snapshot(t["league"], t["team"], t.get("label"))
        except Exception as e:  # noqa: BLE001
            return {"team": t.get("label") or t.get("team"), "error": str(e)}

    with ThreadPoolExecutor(max_workers=8) as ex:
        rows = list(ex.map(one, teams))
    if rows and all(r.get("error") for r in rows):
        raise net.FetchError(rows[0]["error"])
    return {"rows": rows}, []


# ================================================================ league / conference / poll

def build_league(sec):
    league = sec["league"]
    group = sec.get("group")
    data, notes = {}, []
    ranks = None

    if sec.get("poll"):
        try:
            data["poll"], ranks = espn.poll(league, sec["poll"])
        except Exception as e:  # noqa: BLE001
            notes.append(f"Poll unavailable ({e}).")

    if sec.get("standings"):
        try:
            data["standings"] = espn.standings(league, group, sec.get("standings_columns"),
                                               sec.get("standings_limit"))
        except Exception as e:  # noqa: BLE001
            notes.append(f"Standings unavailable ({e}).")

    if sec.get("games", True):
        back, ahead = int(sec.get("days_back", 1)), int(sec.get("days_ahead", 0))
        ranked_only = bool(sec.get("ranked_only"))
        board_group = group or (50 if ranked_only and espn.is_college(league) else None)
        days = []
        for offset in range(-back, ahead + 1):
            day = fmt.today() + timedelta(days=offset)
            try:
                games = espn.scoreboard(league, day, board_group, ranks if ranked_only else None)
            except Exception as e:  # noqa: BLE001
                notes.append(f"Games for {fmt.day_date(day)} unavailable ({e}).")
                continue
            if ranked_only:
                games = [g for g in games if g["home"]["rank"] or g["away"]["rank"]]
            games.sort(key=lambda g: (g["start"] or fmt.now()))
            cap = sec.get("max_games_per_day")
            if cap:
                games = games[:int(cap)]
            days.append({
                "label": fmt.relative_day_label(day),
                "games": [_game_row(g) for g in games],
            })
        data["days"] = days

    if not data.get("poll") and not data.get("standings") and not data.get("days"):
        raise net.FetchError(notes[0] if notes else "nothing to show")
    return data, notes


def _game_row(g):
    def side(s):
        score = "" if g["state"] == "pre" else (s["score"] or "")  # ESPN sends 0 before tip-off
        return {"name": s["name"], "rank": s["rank"], "score": score,
                "winner": s["winner"] and g["state"] == "post", "record": s["record"] or ""}
    if g["state"] == "pre":
        status = fmt.clock(g["start"]) if g["time_valid"] else "TBA"
    else:
        status = g["detail"]
    return {"status": status, "state": g["state"], "away": side(g["away"]),
            "home": side(g["home"]), "tv": g["tv"] if g["state"] != "post" else "",
            "link": g["link"], "neutral": g["neutral"], "note": g["note"] or ""}


# ================================================================ sports on TV

LEAGUE_NAMES = {"nba": "NBA", "wnba": "WNBA", "ncaam": "Men's college hoops",
                "ncaaw": "Women's college hoops", "nhl": "NHL", "mlb": "MLB", "mls": "MLS",
                "nwsl": "NWSL", "epl": "Premier League", "ucl": "Champions League"}


def build_tv(sec):
    """Today's games on national TV, plus every game involving a team you follow."""
    leagues = sec.get("leagues") or ["nba", "ncaam", "nhl", "mlb", "mls", "wnba"]
    streaming = bool(sec.get("include_streaming"))
    follow_ids, notes = set(), []
    for f in sec.get("_follow") or []:
        try:
            follow_ids.add((f["league"], str(espn.resolve_team(f["league"], f["team"])["id"])))
        except Exception:  # noqa: BLE001 - the team sections report these
            pass

    rows, failures = [], 0
    now = fmt.now()
    for lg in leagues:
        try:
            games = espn.scoreboard(lg, fmt.today(), 50 if espn.is_college(lg) else None)
        except Exception as e:  # noqa: BLE001
            failures += 1
            print(f"  [{sec.get('title')}] skipped {lg}: {e}")
            continue
        for g in games:
            if g["state"] == "post" or not g["start"]:
                continue
            if g["state"] == "pre" and g["start"] < now - timedelta(hours=3):
                continue
            mine = (lg, g["home"]["id"]) in follow_ids or (lg, g["away"]["id"]) in follow_ids
            chans = g.get("channels") or []
            national = [c["name"] for c in chans if c["market"] == "national"
                        and (c["kind"] == "tv" or (streaming and c["kind"] == "streaming"))]
            if not national and not mine:
                continue
            shown = national if not mine else [c["name"] for c in chans if c["kind"] != "radio"]
            a, h = g["away"], g["home"]
            name = lambda t: (f"No. {t['rank']} " if t.get("rank") else "") + t["name"]
            rows.append({
                "_start": g["start"],
                "time": (f"LIVE · {g['detail']}" if g["state"] == "in"
                         else (fmt.clock(g["start"]) if g["time_valid"] else "TBA")),
                "live": g["state"] == "in",
                "game": f"{name(a)} {'vs.' if g['neutral'] else 'at'} {name(h)}",
                "league": LEAGUE_NAMES.get(lg, lg.upper()),
                "channels": ", ".join(dict.fromkeys(shown)) or "—",
                "mine": mine,
                "link": g["link"],
            })
    if failures and failures == len(leagues):
        raise net.FetchError("ESPN schedules could not be reached")
    rows.sort(key=lambda r: (not r["live"], r["_start"]))
    for r in rows:
        r.pop("_start")
    cap = sec.get("max_items")
    if cap:
        rows = rows[:int(cap)]
    return {"rows": rows}, notes


# ================================================================ news

def _google_news_url(query, hours):
    days = max(1, math.ceil(hours / 24)) if hours else None
    q = f"{query} when:{days}d" if days else query
    return f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-US&gl=US&ceid=US:en"


def _clean(text, limit=None):
    text = BeautifulSoup(html.unescape(text or ""), "html.parser").get_text(" ")
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


def _title_key(title):
    return re.sub(r"[^a-z0-9]", "", title.lower())[:70]


STOP = set("a an and are as at be by for from has have in into is it its new of on or over "
           "says said the their this to up was what who why will with after about more than "
           "how could would can not no".split())


def _words(title):
    text = re.sub(r"['’]s\b", "", title.lower())           # Shirilla's -> shirilla
    return {w for w in re.findall(r"[a-z0-9]+", text) if w not in STOP and len(w) > 2}


def _same_story(a, b):
    """Two headlines about the same story (shared names and key words)."""
    if not a or not b:
        return False
    shared = len(a & b)
    return shared >= 4 and shared / min(len(a), len(b)) >= 0.6


def _matches(text, words):
    """True if any of the words/phrases appears as a whole word (so "odds" won't hit "Hodds")."""
    t = text.lower()
    for w in words:
        w = str(w).lower().strip()
        if not w:
            continue
        pattern = (r"\b" if w[0].isalnum() else "") + re.escape(w) + (r"\b" if w[-1].isalnum() else "")
        if re.search(pattern, t):
            return True
    return False


def build_news(sec):
    urls = [("feed", u) for u in sec.get("feeds") or []]
    hours = sec.get("max_age_hours")
    urls += [("google", _google_news_url(q, hours)) for q in sec.get("google_news") or []]
    if not urls:
        raise ValueError("this news section has no feeds or google_news searches")

    def fetch(item):
        kind, url = item
        try:
            return kind, url, feedparser.parse(net.get(url)), None
        except Exception as e:  # noqa: BLE001
            return kind, url, None, str(e)

    with ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(fetch, urls))

    notes, items, seen = [], [], set()
    failures = [r for r in results if r[3]]
    if len(failures) == len(results):
        raise net.FetchError(failures[0][3])
    for _, url, _, err in failures:   # partial failures go to the log, not the page
        print(f"  [{sec.get('title')}] skipped one source: {err}")

    cutoff = fmt.now() - timedelta(hours=hours) if hours else None
    include = sec.get("include") or []
    exclude = sec.get("exclude") or []
    highlight = sec.get("highlight") or []

    for kind, url, feed, err in results:
        if not feed:
            continue
        feed_title = _clean((feed.get("feed") or {}).get("title", ""))
        for e in feed.get("entries") or []:
            title = _clean(e.get("title", ""))
            if not title:
                continue
            source = _clean((e.get("source") or {}).get("title", "")) or feed_title
            if kind == "google" and source and title.endswith(" - " + source):
                title = title[: -len(" - " + source)].strip()
            if sec.get("source_label"):
                source = sec["source_label"]
            t = e.get("published_parsed") or e.get("updated_parsed")
            when = datetime.fromtimestamp(calendar.timegm(t), timezone.utc) if t else None
            if cutoff and when and when < cutoff:
                continue
            blurb = "" if kind == "google" else _clean(e.get("summary", ""), 220)
            if blurb and _title_key(blurb).startswith(_title_key(title)[:40]):
                blurb = ""            # some feeds just repeat the headline
            summary = blurb if sec.get("show_summary") else ""
            blob = f"{title} {summary}"
            tags = " ".join(tg.get("term", "") for tg in e.get("tags") or [])
            slug = re.sub(r"[-_/]+", " ", (e.get("link") or "").split("://")[-1])
            filter_text = f"{blob} {blurb} {tags} {slug}"   # categories and URL words count too
            if include and not _matches(filter_text, include):
                continue
            if exclude and _matches(filter_text, exclude):
                continue
            key = _title_key(title)
            if key in seen:
                continue
            words = _words(title)
            if any(_same_story(words, i["_words"]) for i in items):
                continue
            seen.add(key)
            items.append({
                "title": title, "link": e.get("link"), "source": source,
                "time": when, "summary": summary, "blurb": blurb[:160],
                "bold": bool(highlight) and _matches(blob, highlight),
                "_words": words,
            })

    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    if sec.get("sort", "newest") == "newest":
        items.sort(key=lambda i: i["time"] or epoch, reverse=True)
    if sec.get("highlight_first"):
        items.sort(key=lambda i: not i["bold"])
    items = items[: int(sec.get("max_items", 15))]
    for i in items:
        i["when"] = fmt.news_when(i.pop("time"))
        i.pop("_words", None)
    return {"items": items, "show_source": sec.get("show_source", True)}, notes


# ================================================================ on this day

def build_on_this_day(sec):
    d = fmt.today()
    path = f"onthisday/all/{d.month:02d}/{d.day:02d}"
    data, err = None, None
    for base in ("https://en.wikipedia.org/api/rest_v1/feed/",
                 "https://api.wikimedia.org/feed/v1/wikipedia/en/"):
        try:
            data = net.get_json(base + path)
            break
        except net.FetchError as e:
            err = e
    if data is None:
        raise err

    def rows(kind, n):
        out = []
        for ev in (data.get(kind) or [])[:n]:
            pages = ev.get("pages") or []
            link = None
            if pages:
                link = (((pages[0].get("content_urls") or {}).get("desktop") or {}).get("page"))
            out.append({"year": ev.get("year", ""), "text": ev.get("text", ""), "link": link})
        return out

    events = rows("selected", int(sec.get("max_items", 8))) or rows("events", int(sec.get("max_items", 8)))
    births = rows("births", int(sec.get("births", 0)))
    holidays = [h.get("text", "") for h in (data.get("holidays") or [])[: int(sec.get("holidays", 0))]]
    return {
        "date": f"{fmt.MONTHS_FULL[d.month - 1]} {d.day}",
        "events": events, "births": births, "holidays": holidays,
    }, []


# ================================================================ any web page

def build_web(sec):
    """Scrape a plain HTML page with CSS selectors (see README)."""
    raw = net.get(sec["url"])
    soup = BeautifulSoup(raw, "html.parser")
    fields = sec.get("fields") or {}

    def pick(node, spec):
        sel, _, attr = str(spec).partition("@")
        el = node.select_one(sel) if sel else node
        if el is None:
            return ""
        if attr:
            v = el.get(attr) or ""
            return urljoin(sec["url"], v) if attr in ("href", "src") else v
        return _clean(el.get_text(" "))

    items = []
    for node in soup.select(sec["item"])[: int(sec.get("max_items", 15))]:
        row = {name: pick(node, spec) for name, spec in fields.items()}
        if row.get("title"):
            items.append(row)
    if not items:
        raise ValueError("the selectors matched nothing; the page layout may have changed")
    extra = [k for k in fields if k not in ("title", "link")]
    return {"items": items, "extra": extra}, []


# ================================================================ astrology

def build_astrology(sec):
    birth = sec["birth"]
    natal = astro.natal_chart(birth)
    sky = astro.today_sky(fmt.now(), natal, fmt.tz())
    big3 = (f"Sun in {astro.sign_of(natal['Sun'])[0]}, Moon in {astro.sign_of(natal['Moon'])[0]}, "
            f"{astro.sign_of(natal['Ascendant'])[0]} rising")
    return {
        "big3": big3,
        "born": birth.get("label", ""),
        "natal": {k: astro.fmt_pos(v) for k, v in natal.items()},
        "today": sky["positions"],
        "moon": sky["moon"], "phase": sky["phase"],
        "retrograde": sky["retrograde"],
        "aspects": sky["aspects"],
        "reading": astro.reading(sky["aspects"]),
    }, []


BUILDERS = {
    "tv": build_tv,
    "astrology": build_astrology,
    "weather": build_weather,
    "markets": build_markets,
    "teams": build_teams,
    "league": build_league,
    "news": build_news,
    "on_this_day": build_on_this_day,
    "web": build_web,
}
