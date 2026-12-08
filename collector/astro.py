"""Birth chart and today's sky, computed from planet positions (tropical zodiac).

Uses PyEphem for positions. Everything here is arithmetic; the written
reading on the page comes from the AI summary step, which is handed only
the placements and aspects worked out below.
"""

import math
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ephem

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
         "Libra", "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
BODIES = [("Sun", ephem.Sun), ("Moon", ephem.Moon), ("Mercury", ephem.Mercury),
          ("Venus", ephem.Venus), ("Mars", ephem.Mars), ("Jupiter", ephem.Jupiter),
          ("Saturn", ephem.Saturn), ("Uranus", ephem.Uranus), ("Neptune", ephem.Neptune),
          ("Pluto", ephem.Pluto)]
ASPECTS = [(0, "conjunct"), (60, "sextile"), (90, "square"), (120, "trine"), (180, "opposite")]
# How close (in degrees) a transit must be to count, by moving planet.
ORBS = {"Moon": 5.0, "Sun": 2.0, "Mercury": 2.0, "Venus": 2.0, "Mars": 2.0,
        "Jupiter": 1.5, "Saturn": 1.5, "Uranus": 1.0, "Neptune": 1.0, "Pluto": 1.0}


def sign_of(lon):
    lon %= 360
    return SIGNS[int(lon // 30)], lon % 30


def fmt_pos(lon):
    sign, deg = sign_of(lon)
    return f"{int(deg)}° {sign}"


def _positions(when_utc):
    d = ephem.Date(when_utc.replace(tzinfo=None))
    out = {}
    for name, cls in BODIES:
        body = cls(d)
        out[name] = math.degrees(float(ephem.Ecliptic(body, epoch=d).lon))
    return out


def _angles(when_utc, lat, lon):
    """Ascendant and Midheaven (ecliptic longitudes, degrees)."""
    obs = ephem.Observer()
    obs.lat, obs.lon = str(lat), str(lon)
    obs.date = ephem.Date(when_utc.replace(tzinfo=None))
    ramc = float(obs.sidereal_time())                      # local sidereal time, radians
    t = (ephem.julian_date(obs.date) - 2451545.0) / 36525.0
    eps = math.radians(23.439291 - 0.0130042 * t)          # obliquity of the ecliptic
    phi = math.radians(lat)
    asc = math.degrees(math.atan2(math.cos(ramc),
                                  -(math.sin(ramc) * math.cos(eps) + math.tan(phi) * math.sin(eps))))
    mc = math.degrees(math.atan2(math.sin(ramc), math.cos(ramc) * math.cos(eps)))
    return asc % 360, mc % 360


def natal_chart(birth):
    zone = ZoneInfo(birth.get("timezone", "America/New_York"))
    local = datetime.fromisoformat(f"{birth['date']}T{birth['time']}").replace(tzinfo=zone)
    utc = local.astimezone(timezone.utc)
    pos = _positions(utc)
    asc, mc = _angles(utc, float(birth["lat"]), float(birth["lon"]))
    pos["Ascendant"], pos["Midheaven"] = asc, mc
    return pos


def _moon_phase(when_utc):
    d = ephem.Date(when_utc.replace(tzinfo=None))
    moon, sun = ephem.Moon(d), ephem.Sun(d)
    elong = (math.degrees(float(ephem.Ecliptic(moon, epoch=d).lon))
             - math.degrees(float(ephem.Ecliptic(sun, epoch=d).lon))) % 360
    illum = moon.phase
    names = [(22.5, "New Moon"), (67.5, "Waxing Crescent"), (112.5, "First Quarter"),
             (157.5, "Waxing Gibbous"), (202.5, "Full Moon"), (247.5, "Waning Gibbous"),
             (292.5, "Last Quarter"), (337.5, "Waning Crescent"), (360.1, "New Moon")]
    name = next(n for limit, n in names if elong < limit)
    return name, illum


def today_sky(when_utc, natal, local_zone):
    now = _positions(when_utc)
    later = _positions(when_utc + timedelta(days=1))
    retro = [p for p in now if p not in ("Sun", "Moon")
             and ((later[p] - now[p] + 540) % 360 - 180) < 0]

    # Moon sign changes today?
    moon_sign = sign_of(now["Moon"])[0]
    moon_next = sign_of(later["Moon"])[0]

    hits = []
    for t_name, t_lon in now.items():
        orb_max = ORBS.get(t_name, 1.0)
        for n_name, n_lon in natal.items():
            sep = abs((t_lon - n_lon + 180) % 360 - 180)
            for angle, word in ASPECTS:
                orb = abs(sep - angle)
                if orb <= orb_max:
                    hits.append({"transit": t_name, "aspect": word, "natal": n_name,
                                 "orb": round(orb, 1), "text": f"{t_name} {word} your {n_name}"})
    weight = {"Moon": 3, "Sun": 1, "Mercury": 1, "Venus": 1, "Mars": 1,
              "Jupiter": 0.6, "Saturn": 0.6, "Uranus": 0.5, "Neptune": 0.5, "Pluto": 0.5}
    hits.sort(key=lambda h: h["orb"] / ORBS.get(h["transit"], 1.0) * weight.get(h["transit"], 1))
    phase, illum = _moon_phase(when_utc)
    return {
        "positions": {k: fmt_pos(v) for k, v in now.items()},
        "moon": f"Moon in {moon_sign}" + (f", entering {moon_next} by tomorrow" if moon_next != moon_sign else ""),
        "phase": f"{phase}, {round(illum)}% lit",
        "retrograde": retro,
        "aspects": hits[:8],
    }


# ------------------------------------------------------------------ plain reading
# A simple, traditional keyword reading used when no AI summary is available.
VERB = {"Sun": "lights up", "Moon": "stirs", "Mercury": "sharpens", "Venus": "sweetens",
        "Mars": "fires up", "Jupiter": "expands", "Saturn": "steadies and tests",
        "Uranus": "shakes up", "Neptune": "softens the edges of", "Pluto": "deepens"}
THEME = {"Sun": "your sense of self", "Moon": "your moods and needs",
         "Mercury": "your thinking and conversations", "Venus": "your relationships and tastes",
         "Mars": "your drive", "Jupiter": "your appetite for growth",
         "Saturn": "your long-term commitments", "Uranus": "your need for freedom",
         "Neptune": "your imagination", "Pluto": "your deepest motives",
         "Ascendant": "how you come across", "Midheaven": "your work and public life"}
TONE = {"conjunct": "head-on", "sextile": "with an opening you can take",
        "trine": "in an easy, flowing way", "square": "with some friction to work through",
        "opposite": "by pulling you toward balance"}


def reading(aspects, n=3):
    out = []
    for a in aspects[:n]:
        verb = VERB.get(a["transit"], "touches")
        theme = THEME.get(a["natal"], f"your {a['natal']}")
        out.append(f"{a['text']}: {verb} {theme}, {TONE.get(a['aspect'], '')}.")
    return out
