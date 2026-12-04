"""How often each perfume page is opened, for the "most popular" order (Tygo, 2026-12-04: mostly page views).

The pages are cached at Cloudflare, so the server can't count them itself: the Worker sends one small POST
/views/hit per perfume page it serves to a person (not to bots or prefetches), with the review key so nobody else
can inflate the counts. Stored is only a number per perfume per day. The visitor's address arrives with the hit,
is only used to count one person once per perfume per day, and lives in memory as a salted hash until the day ends;
it is never written to disk.

Popularity = page views in the last WINDOW_DAYS + SHOP_WEIGHT per shop that sells it. Shops keep the order sensible
while there are few visitors; as traffic grows, views take over.
"""
import hashlib
import secrets
import threading
import time
from datetime import date, timedelta

WINDOW_DAYS = 30
KEEP_DAYS = 90
SHOP_WEIGHT = 3          # one shop selling it counts like 3 views
CACHE_SECONDS = 300      # the views behind the order are re-read at most every 5 minutes

_lock = threading.Lock()
_salt = secrets.token_bytes(16)   # new on every start, so yesterday's hashes can't be matched to anything
_seen = {"day": "", "keys": set()}
_recent = {"t": 0.0, "data": {}}


def _table(con):
    con.execute("""CREATE TABLE IF NOT EXISTS page_views (
        id TEXT NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (id, day))""")


def init(con):
    """At start: the table, and days older than KEEP_DAYS dropped."""
    _table(con)
    cut = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
    con.execute("DELETE FROM page_views WHERE day < ?", (cut,))


def first_today(pid, visitor, today=None):
    """True the first time this visitor (an address, or "" when unknown) opens this perfume today."""
    day = (today or date.today()).isoformat()
    if not visitor:
        return True
    k = hashlib.sha256(_salt + f"{visitor}|{pid}".encode()).digest()[:12]
    with _lock:
        if _seen["day"] != day:
            _seen["day"], _seen["keys"] = day, set()
        if k in _seen["keys"]:
            return False
        if len(_seen["keys"]) < 2_000_000:   # a memory cap; past it, repeats simply count again
            _seen["keys"].add(k)
        return True


def hit(con, pid, visitor="", today=None):
    """Count one view of a perfume page. False when the same visitor already counted today."""
    if not first_today(pid, visitor, today):
        return False
    _table(con)
    day = (today or date.today()).isoformat()
    con.execute("INSERT INTO page_views (id, day, n) VALUES (?, ?, 1) "
                "ON CONFLICT (id, day) DO UPDATE SET n = n + 1", (pid, day))
    return True


def recent(con, days=WINDOW_DAYS, today=None, fresh=False):
    """{perfume id: views in the last `days` days}; cached for CACHE_SECONDS."""
    t = time.monotonic()
    if not fresh and today is None and _recent["t"] and t - _recent["t"] < CACHE_SECONDS:
        return _recent["data"]
    cut = ((today or date.today()) - timedelta(days=days - 1)).isoformat()
    try:
        data = dict(con.execute("SELECT id, SUM(n) FROM page_views WHERE day >= ? GROUP BY id", (cut,)).fetchall())
    except Exception:   # no table yet
        data = {}
    if today is None:
        _recent["t"], _recent["data"] = t, data
    return data


def score(p, seen):
    return (seen.get(p["id"]) or 0) + SHOP_WEIGHT * (p.get("shops") or 0)
