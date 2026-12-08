"""Date, time and number formatting (newspaper style: 'Dec. 8', '7:00 p.m.')."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

_TZ = ZoneInfo("America/New_York")

MONTHS = ["Jan.", "Feb.", "March", "April", "May", "June",
          "July", "Aug.", "Sept.", "Oct.", "Nov.", "Dec."]
MONTHS_FULL = ["January", "February", "March", "April", "May", "June", "July",
               "August", "September", "October", "November", "December"]
DAYS = ["Mon.", "Tue.", "Wed.", "Thu.", "Fri.", "Sat.", "Sun."]
DAYS_FULL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def set_timezone(name):
    global _TZ
    if name:
        _TZ = ZoneInfo(name)


def tz():
    return _TZ


def now():
    return datetime.now(timezone.utc)


def local(dt):
    return dt.astimezone(_TZ)


def today():
    return local(now()).date()


def parse_iso(value):
    """Parse ESPN/RSS-style ISO strings such as '2026-12-06T20:30Z'."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    s = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def clock(dt):
    dt = local(dt)
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d} {'a.m.' if dt.hour < 12 else 'p.m.'}"


def month_day(d):
    return f"{MONTHS[d.month - 1]} {d.day}"


def day_date(d):
    """'Tue., Dec. 9'"""
    return f"{DAYS[d.weekday()]}, {month_day(d)}"


def game_time(dt, time_valid=True):
    """'Sun., Dec. 14, 1:00 p.m.'"""
    d = local(dt)
    s = day_date(d)
    return f"{s}, {clock(d)}" if time_valid else f"{s}, time TBA"


def relative_day_label(d):
    t = today()
    delta = (d - t).days
    prefix = {0: "Today", -1: "Yesterday", 1: "Tomorrow"}.get(delta)
    return f"{prefix} — {day_date(d)}" if prefix else day_date(d)


def long_date(d):
    return f"{DAYS_FULL[d.weekday()]}, {MONTHS_FULL[d.month - 1]} {d.day}, {d.year}"


def stamp(dt):
    """'1:15 p.m. EST, Tue., Dec. 8'"""
    d = local(dt)
    return f"{clock(d)} {d.strftime('%Z')}, {day_date(d)}"


def news_when(dt):
    if dt is None:
        return ""
    d = local(dt)
    return clock(d) if d.date() == today() else month_day(d)


def number(x, decimals=2):
    if x is None:
        return "—"
    return f"{x:,.{decimals}f}"


def signed(x, decimals=2, suffix=""):
    if x is None:
        return "—"
    sign = "+" if x > 0 else ("−" if x < 0 else "")
    return f"{sign}{abs(x):,.{decimals}f}{suffix}"
