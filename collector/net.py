"""Small HTTP helper: one place for headers, timeouts, retries and caching.

Every source goes through get()/get_json(), so if a site starts refusing
requests you only have to change things here.
"""

import json
import threading
import time
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36 daily-sheet/1.0 (personal news page)"
)

_local = threading.local()
_cache = {}
_lock = threading.Lock()


class FetchError(Exception):
    """A source could not be reached or answered with an error."""


def _host(url):
    return urlparse(url).netloc or url


def _session():
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
        })
        _local.session = s
    return s


def get(url, params=None, headers=None, timeout=20, retries=2):
    """Return the raw bytes of a URL. Results are cached for the run."""
    key = (url, tuple(sorted((params or {}).items())))
    with _lock:
        if key in _cache:
            return _cache[key]

    last_error = None
    for attempt in range(retries + 1):
        try:
            r = _session().get(url, params=params, headers=headers, timeout=timeout)
        except requests.RequestException as e:
            last_error = FetchError(f"could not reach {_host(url)} ({e.__class__.__name__})")
        else:
            if r.status_code in (429, 500, 502, 503, 504):
                last_error = FetchError(f"{_host(url)} answered {r.status_code}")
                wait = r.headers.get("Retry-After", "")
                if r.status_code == 429 and wait.isdigit() and attempt < retries:
                    time.sleep(min(int(wait), 30))  # do what the site asks
                    continue
            elif r.status_code >= 400:
                raise FetchError(f"{_host(url)} answered {r.status_code}")
            else:
                with _lock:
                    _cache[key] = r.content
                return r.content
        if attempt < retries:
            time.sleep(3 * (attempt + 1))
    raise last_error


def post_json(url, payload, headers=None, timeout=90, retries=1):
    """POST JSON and return the JSON reply (not cached)."""
    last_error = None
    for attempt in range(retries + 1):
        try:
            # A plain request with only the caller's headers (no shared session defaults).
            r = requests.post(url, data=json.dumps(payload), headers=headers, timeout=timeout)
        except requests.RequestException as e:
            last_error = FetchError(f"could not reach {_host(url)} ({e.__class__.__name__})")
        else:
            if r.status_code < 400:
                try:
                    return r.json()
                except ValueError:
                    where = r.headers.get("location", "")
                    raise FetchError(f"{_host(url)} answered {r.status_code} with non-JSON "
                                     f"({r.headers.get('content-type', '?')}, server="
                                     f"{r.headers.get('server', '?')}{', location=' + where if where else ''}): "
                                     f"{r.text[:200]!r}")
            last_error = FetchError(f"{_host(url)} answered {r.status_code}: {r.text[:160]}")
            if r.status_code not in (429, 500, 502, 503, 504):
                raise last_error
        if attempt < retries:
            time.sleep(8)
    raise last_error


def get_json(url, params=None, headers=None, **kw):
    raw = get(url, params=params, headers=headers, **kw)
    try:
        return json.loads(raw)
    except ValueError:
        raise FetchError(f"{_host(url)} did not send valid JSON")
