"""Fragrance Notes API: anonymous, crowd-sourced perfume prices and the open perfume database.

Python standard library only. Runs behind a Cloudflare Tunnel (api.fragrancenotes.app), which does TLS.

  POST /prices              {perfumeId, ml, price, currency, shop}   header X-Install-Id: <uuid4>
  GET  /prices/{perfumeId}  ?currency=EUR (optional; defaults to the most-reported one)
  POST /facts               product facts a shop shows (opt-in "Help build the open perfume database")
  GET  /facts/stats         how the collection is growing
  GET  /facts/mine          header X-Install-Id: what this install's shared facts helped confirm (popup)
  POST /shops/suggest       {domains: [...]} shops this install added itself (opt-in, domain only), for review
  GET  /shops               every supported shop (shops.txt) and brand site (anonymous), for the extension
  GET  /catalog/stats       the combined open perfume database (see catalog.py; includes Open Beauty Facts, obf.py)
  GET  /catalog/search?q=   find perfumes in it
  GET  /catalog/perfume/{id}
  GET  /catalog/lookup?gtin=&brand=&name=&conc=&gender=   the perfume on a shop page (anonymous, query not logged)
  GET  /app/home, /app/search?q=, /app/perfume/{id}, /app/barcode?gtin=   JSON for the Android app (app_api.py)
  GET  /health
  GET  /maintenance/week   what the gate holds and which perfumes miss notes, for the Worker's morning email
  POST /views/seen         one perfume page view, sent by /seen.js in the visitor's browser; views.py
  GET  /review?key=        the private review page: what the gate (gate.py) held, with Approve / Reject (POST /review)
  GET  /review/status      {brake, waiting}: for the Worker's alert when the safety brake is on
  GET  /review/notes?key=  the private "missing notes" list (missing.py): perfumes without a page and where to read their notes

  Web pages (pages.py), for fragrancenotes.app: /database, /database/search?q=, /perfume/{id}-{slug},
  /note/{slug}, /photo/{barcode}.jpg, /assets/pages.css, /sitemap.xml

Privacy: no IP addresses are stored or logged. The install id is a random UUID made by the
extension; only a salted hash of it is stored. Reports older than RETENTION_DAYS are deleted.
"""
import contextlib
import hashlib
import json
import os
import re
import secrets
import sqlite3
import statistics
import threading
import time

from datetime import date, timedelta

import accords
import app_api
import catalog
import gate
import hmac
import html
import lifecycle
import missing
import regions
import pages
import notephotos
import panel_api
import votes
import views
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

DB_PATH = os.environ.get("DB_PATH", "/data/prices.db")
SALT_PATH = os.environ.get("SALT_PATH", os.path.join(os.path.dirname(DB_PATH), "salt"))
SHOPS_FILE = os.environ.get("SHOPS_FILE", os.path.join(os.path.dirname(__file__), "shops.txt"))
PORT = int(os.environ.get("PORT", "8787"))
# Browsers only: CORS is not a security boundary, curl can post anyway (rate limits handle that).
ALLOWED_ORIGINS = {o.strip() for o in os.environ.get(
    "ALLOWED_ORIGINS", "chrome-extension://hhhiolpcmkdkegcmjmpglcnfolohldgc").split(",") if o.strip()}
# Firefox gives every install its own random moz-extension:// UUID, so those can't be listed one by one.
MOZ_ORIGIN_RE = re.compile(r"moz-extension://[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


# Votes come from the form on a perfume page (pages.py, through the site's Worker): only that origin.
VOTE_ORIGINS = {o.strip() for o in os.environ.get("VOTE_ORIGINS", pages.BASE).split(",") if o.strip()}
VOTE_PATH = re.compile(r"(/[a-z]{2})?/perfume/([0-9a-f]{12})/vote")


def full_hex(c):
    """#fff -> #ffffff: extension 1.4.0 only accepts six-digit colours in the accords of /catalog/lookup."""
    return "#" + "".join(ch * 2 for ch in c[1:]) if re.fullmatch(r"#[0-9a-fA-F]{3}", c) else c


SITE_ORIGIN = "https://fragrancenotes.app"   # the website; /views/seen only answers its pages
SITE_HOST = "fragrancenotes.app"
# The website's own files (Handler.static_get): site/ in the repo, copied here by worker/deploy.sh.
SITE_DIR = os.environ.get("SITE_DIR", "/site")
STATIC_PAGES = {"/privacy": "privacy.html", "/extension": "extension.html"}
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".png": "image/png",
                ".webp": "image/webp", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2",
                ".jpg": "image/jpeg", ".webmanifest": "application/manifest+json"}


def origin_ok(origin):
    return origin in ALLOWED_ORIGINS or bool(origin and MOZ_ORIGIN_RE.fullmatch(origin))


WINDOW_DAYS = 30          # stats cover the last 30 days
RETENTION_DAYS = 90       # rows older than this are deleted
MAX_BODY = 1024
MAX_FACTS_BODY = 4096
# Facts: a page sends one report, so far fewer per install than prices.
FACT_LIMITS = [(600, 30), (86400, 120)]
GLOBAL_FACT_LIMIT = (3600, 3000)
CRAWLER_LIMITS = [(600, 100), (86400, 1500)]   # our own nightly crawler (crawl_brands.py), known by its private id file
LIMITS = [(600, 60), (86400, 500)]   # per install: 60 reports / 10 min, 500 / day (a page sends up to 8 sizes)
GLOBAL_LIMIT = (3600, 5000)          # all installs together
# Outliers are never rejected or deleted, only left out when stats are calculated (on every GET):
# per size, a shop whose median per-ml price is below OUTLIER_LOW x or above OUTLIER_HIGH x the median
# of all shops' values is dropped, but only once the size has at least OUTLIER_MIN_SHOPS shops.
OUTLIER_LOW = float(os.environ.get("OUTLIER_LOW", "0.4"))
OUTLIER_HIGH = float(os.environ.get("OUTLIER_HIGH", "2.5"))
OUTLIER_MIN_SHOPS = 3
# Neighbouring sizes: every shop's per-ml price for a size is compared with the nearest smaller and the
# nearest larger size of the same perfume that OTHER shops sell (median of those shops' values).
# Bigger bottles are normally a bit cheaper per ml, so a price is left out when it breaks that badly:
#  - a smaller bottle more than 15% cheaper per ml than the larger size  (below SMALLER_MAX x larger)
#  - a larger bottle under 0.4x the per-ml price of the smaller size     (below LARGER_MIN x smaller)
SMALLER_MAX = float(os.environ.get("SMALLER_MAX", "0.85"))
LARGER_MIN = float(os.environ.get("LARGER_MIN", "0.4"))
# A size's "shops" (what the extension's deal label uses) stays empty until this many distinct
# installs reported the kept prices. Raise it later without an extension update.
LABEL_MIN_INSTALLS = int(os.environ.get("LABEL_MIN_INSTALLS", "1"))

# Rough EUR value of one unit, only for the absolute sanity bounds below (not for display).
EUR_PER = {"EUR": 1, "USD": 0.9, "GBP": 1.15, "CHF": 1.05, "PLN": 0.23, "SEK": 0.087, "DKK": 0.134,
           "NOK": 0.085, "CZK": 0.04, "RON": 0.2, "HUF": 0.0025, "TRY": 0.025, "RUB": 0.01, "UAH": 0.022,
           "AUD": 0.6, "CAD": 0.66, "JPY": 0.006, "KRW": 0.00065}
PER_ML_EUR = (0.03, 150.0)   # nothing sells below 3 cents or above 150 euro per ml

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
ID_RE = re.compile(r"^[1-9][0-9]{0,8}$")   # a Fragrantica perfume number (extension 1.x)
# Our own perfume id (catalog.perfume_id) and the name key of a perfume the catalog doesn't know yet (panel_api.name_key).
OWN_ID_RE = re.compile(r"^[0-9a-f]{12}$")
KEY_RE = re.compile(r"^[^|\x00-\x1f]{1,80}\|[^|\x00-\x1f]{1,120}\|(extrait|parfum|edp|edt|edc)?\|[mf]?$")
# Photos may be read by the extension (it turns them into data: URLs for the panel on shop pages).
ANY_ORIGIN = [("Access-Control-Allow-Origin", "*")]
HOST_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")


def load_shops():
    with open(SHOPS_FILE, encoding="utf-8") as f:
        return {l.strip().lower() for l in f if l.strip() and not l.startswith("#")}


SHOPS = load_shops()

# Sites outside shops.txt (the "Work on every website" setting, shops people added themselves) send their data too,
# under the site's own domain. Their prices are only shown to other users once this many installs reported them for the
# perfume, so one install can't put an unknown shop into everyone's panel.
UNLISTED_MIN_INSTALLS = int(os.environ.get("UNLISTED_MIN_INSTALLS", "2"))
# Public suffixes with two parts: the site is the label in front of them ("shop.example.co.uk" -> "example.co.uk").
TWO_PART_SUFFIXES = {f"{a}.{b}" for a in ("co", "com", "net", "org", "ac", "gov", "ne", "or") for b in (
    "uk", "au", "nz", "jp", "kr", "il", "in", "za", "br", "mx", "ar", "tr", "sg", "my", "hk", "tw", "cn", "id", "th",
    "ph", "vn", "pe", "co", "ec", "uy", "eg", "sa", "pk", "ng", "ke", "ua")}


def site_domain(host):
    """The registrable domain of a host: "nl.example.com" -> "example.com", "www.example.co.uk" -> "example.co.uk"."""
    parts = host.split(".")
    n = 3 if ".".join(parts[-2:]) in TWO_PART_SUFFIXES else 2
    return ".".join(parts[-n:])


def listed(shop):
    return shop in SHOPS


def in_ids(ids):
    return f"perfume_id IN ({','.join('?' * len(ids))})"


def price_key(con, raw):
    """How a perfume's prices are stored: a Fragrantica number (extension 1.x) as an int, our own id as "c:<id>" (the
    id it merged into, if it did), a name key the catalog doesn't know yet as "k:<key>". The prefixes keep text ids
    from ever looking like numbers in the INTEGER columns."""
    if ID_RE.match(raw):
        return int(raw)
    if OWN_ID_RE.match(raw):
        return "c:" + (catalog.moved_to(con, raw) or raw)
    if KEY_RE.match(raw):
        r = con.execute("SELECT id FROM catalog_keys WHERE key=?", (raw,)).fetchone()
        return "c:" + r[0] if r else "k:" + raw
    raise Invalid("perfumeId must be a Fragrance Notes id, name key or Fragrantica number")


def price_ids(con, raw):
    """Every id one perfume's prices are stored under: its own id, ids that merged into it, its name keys and its
    Fragrantica numbers, so prices sent before and after the catalog knew it (or by 1.x clients) count together."""
    k = price_key(con, raw)
    if isinstance(k, int):
        p = panel_api.by_fragrantica(con, k)
        pid = p["id"] if p else None
    else:
        pid = k[2:] if k.startswith("c:") else None
    if not pid:
        return [k]
    ids = ["c:" + pid] + ["c:" + r[0] for r in con.execute("SELECT old FROM catalog_moved WHERE new=?", (pid,))]
    ids += ["k:" + r[0] for r in con.execute("SELECT key FROM catalog_keys WHERE id=?", (pid,))]
    p = catalog.perfume(con, pid)
    owners = panel_api.fragrantica_owners(con)   # a number listed under several perfumes counts for one of them
    return list(dict.fromkeys(ids + [n for n in (p["fragrantica"] if p else []) if owners.get(n) == pid]))


def hidden_shops(con, ids, cur, since):
    """Shops outside shops.txt that fewer than UNLISTED_MIN_INSTALLS installs reported this perfume at (not shown yet)."""
    return {s for s, n in con.execute(
        f"SELECT shop, COUNT(DISTINCT install) FROM reports WHERE {in_ids(ids)} AND currency=? AND t>=? GROUP BY shop",
        (*ids, cur, since)) if not listed(s) and n < UNLISTED_MIN_INSTALLS}


def load_salt():
    try:
        with open(SALT_PATH, "rb") as f:
            return f.read()
    except FileNotFoundError:
        salt = secrets.token_bytes(32)
        with open(SALT_PATH, "wb") as f:
            f.write(salt)
        return salt


SALT = b""

# The private review page (/review?key=…) where Tygo approves or rejects what the gate held (gate.py). The key is made
# once and kept next to the database; the Worker's daily email links to the page with it.
REVIEW_KEY_PATH = os.environ.get("REVIEW_KEY_PATH", os.path.join(os.path.dirname(DB_PATH), "review.key"))
REVIEW_KEY = ""


def load_review_key():
    try:
        with open(REVIEW_KEY_PATH) as f:
            k = f.read().strip()
        if len(k) >= 24:
            return k
    except FileNotFoundError:
        pass
    k = secrets.token_urlsafe(24)
    with os.fdopen(os.open(REVIEW_KEY_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:   # owner only
        f.write(k)
    return k


def review_key_ok(k):
    return bool(REVIEW_KEY) and hmac.compare_digest(str(k or "").encode(), REVIEW_KEY.encode())


def review_html(items, key, brake, done=""):
    """The review page: every held item with Approve and Reject (forms, no script)."""
    E = html.escape
    groups = {}
    for it in items:
        groups.setdefault(it["kind"], []).append(it)
    blocks = []
    for kind in sorted(groups, key=lambda k: list(gate.KINDS).index(k) if k in gate.KINDS else 99):
        rows = []
        for it in groups[kind]:
            links = "" if it["id"] == "*" else (
                f' <a href="https://fragrancenotes.app/perfume/{E(it["id"])}">page</a>'
                f' · <a href="/catalog/perfume/{E(it["id"])}">data</a>')
            form = lambda d, label: (f'<form method="post" action="/review"><input type="hidden" name="key" value="{E(key)}">'
                                     f'<input type="hidden" name="id" value="{E(it["id"])}"><input type="hidden" name="kind" value="{E(it["kind"])}">'
                                     f'<input type="hidden" name="value" value="{E(it["value"])}"><input type="hidden" name="decision" value="{d}">'
                                     f'<button class="{d}">{label}</button></form>')
            buttons = form("approve", "Approve") + ("" if kind == "brake" else form("reject", "Reject"))
            rows.append(f'<li><p>{E(it["detail"])}{links}</p><div class="b">{buttons}</div></li>')
        blocks.append(f'<h2>{E(gate.KINDS.get(kind, kind))} ({len(groups[kind])})</h2><ul>{"".join(rows)}</ul>')
    body = "".join(blocks) or "<p>Nothing is waiting. Everything on the website passed the checks.</p>"
    head = f'<p class="brake">Safety brake is on: {E(brake)}. Nothing changes on the website until you approve it below.</p>' if brake else ""
    note = f'<p class="done">{E(done)}</p>' if done else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Review | Fragrance Notes</title><style>
body{{margin:0;background:#f4eef3;color:#2b1426;font:16px/1.5 system-ui,sans-serif}}main{{max-width:860px;margin:0 auto;padding:24px 16px 60px}}
h1{{font-size:1.8rem;margin:0 0 4px}}h2{{font-size:1.15rem;margin:28px 0 10px}}ul{{list-style:none;margin:0;padding:0}}
li{{background:#fff;border:1px solid #e3d6e0;border-radius:14px;padding:12px 14px;margin:0 0 10px;display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}}
li p{{margin:0;flex:1 1 380px}}.b{{display:flex;gap:8px}}form{{margin:0}}button{{border:0;border-radius:999px;padding:9px 16px;font:600 .95rem system-ui;cursor:pointer}}
.approve{{background:#2f7a4f;color:#fff}}.reject{{background:#f4eef3;color:#7e2f63;box-shadow:inset 0 0 0 1.5px #c58bb0}}a{{color:#7e2f63}}
.brake{{background:#fdf0e6;color:#6b3a12;padding:12px 14px;border-radius:12px}}.done{{background:#e6f2ea;color:#173f28;padding:10px 14px;border-radius:12px}}
.muted{{color:#5e4a59;font-size:.9rem}}</style></head><body><main>
<h1>Waiting for your OK</h1><p class="muted">Approve: the change goes online at once and this exact change is never asked again.
Reject: the page keeps its current version (a new perfume stays without a page) until the data changes.</p>
<p><a href="/review/notes?key={E(key)}">Missing notes: perfumes that need a visit with the extension →</a><br>
<a href="/review/discontinued?key={E(key)}">Discontinued: mark perfumes that are no longer made →</a></p>
{note}{head}{body}</main></body></html>"""


@contextlib.contextmanager
def db():
    """`with db() as con:` commits on success, rolls back on an error, and always closes the connection.
    (A plain sqlite3 connection's `with` only commits: before 2026-12-01 every request left one open, each with its
    own page cache, until the 128 MB container limit killed the API several times a day.)"""
    con = sqlite3.connect(DB_PATH, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def init_db():
    with db() as con:
        con.execute("PRAGMA journal_mode=WAL")
        gate.init(con)
        con.execute("""CREATE TABLE IF NOT EXISTS reports (
            perfume_id INTEGER NOT NULL, ml REAL NOT NULL, price REAL NOT NULL, currency TEXT NOT NULL,
            per_ml REAL NOT NULL, shop TEXT NOT NULL, install TEXT NOT NULL, t INTEGER NOT NULL,
            UNIQUE (install, perfume_id, shop, ml))""")
        con.execute("CREATE INDEX IF NOT EXISTS reports_lookup ON reports (perfume_id, currency, t)")
        # Price history for "lowest in 30 days": one row per install, perfume, shop, size, currency and
        # UTC day, holding the lowest price of that day. `reports` keeps only each install's latest price.
        new = not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_lows'").fetchone()
        con.execute("""CREATE TABLE IF NOT EXISTS daily_lows (
            install TEXT NOT NULL, perfume_id INTEGER NOT NULL, shop TEXT NOT NULL, ml REAL NOT NULL,
            currency TEXT NOT NULL, day TEXT NOT NULL, price REAL NOT NULL, t INTEGER NOT NULL,
            PRIMARY KEY (install, perfume_id, shop, ml, currency, day))""")
        con.execute("CREATE INDEX IF NOT EXISTS daily_lows_lookup ON daily_lows (perfume_id, currency, day)")
        # Product facts for the open perfume database: one row per install, shop, perfume and UTC day.
        # Nothing about the user: no IP, no page address; the install id only as the salted hash.
        con.execute("""CREATE TABLE IF NOT EXISTS facts (
            install TEXT NOT NULL, day TEXT NOT NULL, shop TEXT NOT NULL, perfume_id INTEGER,
            brand TEXT NOT NULL, name TEXT NOT NULL, conc TEXT NOT NULL DEFAULT '', gender TEXT NOT NULL DEFAULT '', lang TEXT,
            sizes TEXT NOT NULL, gtins TEXT NOT NULL, notes TEXT NOT NULL, families TEXT NOT NULL,
            PRIMARY KEY (install, shop, brand, name, conc, gender, day))""")
        con.execute("CREATE INDEX IF NOT EXISTS facts_day ON facts (day)")
        if "year" not in {r[1] for r in con.execute("PRAGMA table_info(facts)")}:   # release year, since 2026-12-07
            con.execute("ALTER TABLE facts ADD COLUMN year INTEGER")
        # Shops people added themselves (opt-in, domain only), to find shops worth adding to the built-in list.
        # One row per domain and install; like facts, the install hash is replaced after RETENTION_DAYS.
        con.execute("""CREATE TABLE IF NOT EXISTS shop_suggestions (
            domain TEXT NOT NULL, install TEXT NOT NULL, day TEXT NOT NULL, PRIMARY KEY (domain, install))""")
        catalog.init(con)
        pages.init(con)
        votes.init(con)
        lifecycle.init(con)
        views.init(con)
        notephotos.init(con)
        if new:   # one-time migration: start the history with the prices we have
            con.execute("""INSERT OR IGNORE INTO daily_lows (install, perfume_id, shop, ml, currency, day, price, t)
                SELECT install, perfume_id, shop, ml, currency, date(t / 1000, 'unixepoch'), price, t FROM reports""")


def purge_old():
    cutoff = now_ms() - RETENTION_DAYS * 86400_000
    with db() as con:
        con.execute("DELETE FROM reports WHERE t < ?", (cutoff,))
        con.execute("DELETE FROM daily_lows WHERE day < ?", (day_of(cutoff),))
        # Facts stay (they're about perfumes, not people), but after RETENTION_DAYS the install hash is
        # replaced by a random value per row, so old rows can't be linked to each other or to an install.
        con.execute("""UPDATE facts SET install = 'old-' || lower(hex(randomblob(12)))
            WHERE day < ? AND install NOT LIKE 'old-%'""", (day_of(cutoff),))
        con.execute("""UPDATE shop_suggestions SET install = 'old-' || lower(hex(randomblob(12)))
            WHERE day < ? AND install NOT LIKE 'old-%'""", (day_of(cutoff),))
        votes.purge(con)


def day_of(ms):
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def now_ms():
    return int(time.time() * 1000)


class RateLimiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.hits = defaultdict(deque)

    def allow(self, key, limits):
        """Sliding windows; returns seconds to wait (0 = allowed, and the hit is counted)."""
        t = time.monotonic()
        with self.lock:
            q = self.hits[key]
            longest = max(w for w, _ in limits)
            while q and q[0] <= t - longest:
                q.popleft()
            for window, n in limits:
                recent = [x for x in q if x > t - window]
                if len(recent) >= n:
                    return int(recent[0] + window - t) + 1
            q.append(t)
            if len(self.hits) > 100_000:   # forget idle installs
                for k in [k for k, v in self.hits.items() if not v or v[-1] < t - longest]:
                    del self.hits[k]
            return 0


LIMITER = RateLimiter()


class Invalid(Exception):
    pass


def num(v, name, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not (lo <= v <= hi):
        raise Invalid(f"{name} must be a number between {lo} and {hi}")
    return float(v)


def shop_of(v):
    if not isinstance(v, str):
        raise Invalid("shop must be a string")
    s = v.strip().lower()
    if s.startswith("www."):
        s = s[4:]
    if len(s) > 100 or not HOST_RE.match(s):
        raise Invalid("shop must be a host name like douglas.nl")
    # Store the shop as its built-in domain (nl.example.com -> example.com).
    for d in (s, *[s.split(".", i)[-1] for i in range(1, s.count("."))]):
        if d in SHOPS:
            return d
    d = site_domain(s)
    if d.count(".") < 1 or d in TWO_PART_SUFFIXES:
        raise Invalid("shop must be a host name like douglas.nl")
    return d


def validate(body):
    if not isinstance(body, dict):
        raise Invalid("body must be a JSON object")
    extra = set(body) - {"perfumeId", "ml", "price", "currency", "shop"}
    if extra:
        raise Invalid("unknown fields: " + ", ".join(sorted(extra)))
    pid = body.get("perfumeId")
    if isinstance(pid, int) and not isinstance(pid, bool):
        pid = str(pid)
    if not isinstance(pid, str) or not (ID_RE.match(pid) or OWN_ID_RE.match(pid) or KEY_RE.match(pid)):
        raise Invalid("perfumeId must be a Fragrance Notes id, name key or Fragrantica number")
    ml = num(body.get("ml"), "ml", 0.5, 1000)
    price = num(body.get("price"), "price", 0.01, 10_000_000)
    cur = body.get("currency")
    if cur not in EUR_PER:
        raise Invalid("currency must be one of " + ", ".join(sorted(EUR_PER)))
    per_eur = price / ml * EUR_PER[cur]
    if not (PER_ML_EUR[0] <= per_eur <= PER_ML_EUR[1]):
        raise Invalid("price per ml is not plausible")
    return pid, round(ml, 2), round(price, 2), cur, shop_of(body.get("shop"))


FACT_FIELDS = {"shop", "perfumeId", "brand", "name", "conc", "gender", "sizes", "gtins", "notes", "families", "lang", "year"}
CONCS = {"extrait", "parfum", "edp", "edt", "edc"}
GTIN_RE = re.compile(r"^[0-9]{8,14}$")
LANG_RE = re.compile(r"^[a-z]{2}(-[a-z]{2})?$")


def text(v, name, max_len, required=False):
    if v is None and not required:
        return ""
    if not isinstance(v, str):
        raise Invalid(f"{name} must be a string")
    s = re.sub(r"\s+", " ", v).strip()
    if required and not s:
        raise Invalid(f"{name} is required")
    if len(s) > max_len:
        raise Invalid(f"{name} is longer than {max_len} characters")
    return s


def text_list(v, name, max_items, max_len):
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > max_items:
        raise Invalid(f"{name} must be a list of at most {max_items} items")
    out = []
    for x in v:
        s = text(x, name, max_len)
        if s and s.lower() not in (o.lower() for o in out):
            out.append(s)
    return out


def validate_facts(body):
    if not isinstance(body, dict):
        raise Invalid("body must be a JSON object")
    extra = set(body) - FACT_FIELDS
    if extra:
        raise Invalid("unknown fields: " + ", ".join(sorted(extra)))
    pid = body.get("perfumeId")
    if isinstance(pid, int) and not isinstance(pid, bool):
        pid = str(pid)
    if pid is not None and (not isinstance(pid, str) or not ID_RE.match(pid)):
        raise Invalid("perfumeId must be a Fragrantica perfume number or null")
    conc = body.get("conc")
    if conc is not None and conc not in CONCS:
        raise Invalid("conc must be one of " + ", ".join(sorted(CONCS)) + " or null")
    gender = body.get("gender")
    if gender is not None and gender not in ("m", "f", "u"):
        raise Invalid("gender must be m, f, u or null")
    lang = body.get("lang")
    if lang is not None and (not isinstance(lang, str) or not LANG_RE.match(lang)):
        raise Invalid("lang must look like nl or nl-nl")
    sizes = body.get("sizes") or []
    if not isinstance(sizes, list) or len(sizes) > 8:
        raise Invalid("sizes must be a list of at most 8 numbers")
    sizes = sorted({round(num(x, "sizes", 0.5, 1000), 1) for x in sizes})
    gtins = body.get("gtins") or []
    if not isinstance(gtins, list) or len(gtins) > 8 or not all(isinstance(g, str) and GTIN_RE.match(g) for g in gtins):
        raise Invalid("gtins must be a list of at most 8 barcodes (8-14 digits)")
    notes = body.get("notes") or {}
    if not isinstance(notes, dict) or set(notes) - {"top", "heart", "base", "mentioned", "listed"}:
        raise Invalid("notes must be an object with top, heart, base, mentioned and listed lists")
    notes = {k: text_list(notes.get(k), "notes", 15, 40) for k in ("top", "heart", "base")}
    # Notes a brand's own site names in its text, without a tier (catalog.OFFICIAL_SITES; ignored for other shops).
    mentioned = text_list(notes_in.get("mentioned"), "notes", 20, 40) if isinstance(notes_in := body.get("notes"), dict) else []
    if mentioned:
        notes["mentioned"] = mentioned
    # A shop's labelled list without a layer (skins.nl "Geurnoten", 2026-12-09): counts for any shop (catalog.merge_notes).
    listed = text_list(notes_in.get("listed"), "notes", 20, 40) if isinstance(notes_in, dict) else []
    if listed:
        notes["listed"] = listed
    shop = shop_of(body.get("shop"))
    # A brand's own site often doesn't name itself on the product page (or names itself differently from its page
    # title, which the extension checks): there the brand is the house the site belongs to.
    house = catalog.OFFICIAL_SITES.get(shop)
    # The release year the page states (extension 2.0), optional.
    year = body.get("year")
    if year is not None and (isinstance(year, bool) or not isinstance(year, int) or not 1900 <= year <= time.gmtime().tm_year):
        raise Invalid("year must be a year from 1900 to now, or null")
    brand = text(body.get("brand"), "brand", 80, required=not house) or house
    return {
        "shop": shop,
        "perfume_id": int(pid) if pid else None,
        "brand": brand,
        "name": text(body.get("name"), "name", 120, required=True),
        "conc": conc or "",
        "gender": gender or "",
        "lang": lang,
        "sizes": sizes,
        "gtins": sorted({g.zfill(13)[-13:] if len(g) <= 13 else g for g in gtins}),
        "notes": notes,
        "families": text_list(body.get("families"), "families", 6, 40),
        "year": year,
    }


def crawler_key():
    try:
        with open(os.path.join(os.path.dirname(DB_PATH), "crawl_notino.id")) as f:
            return hashlib.sha256(SALT + f.read().strip().encode()).hexdigest()[:32]
    except OSError:
        return None


def add_facts(install, f):
    with db() as con:
        con.execute("""INSERT INTO facts (install, day, shop, perfume_id, brand, name, conc, gender, lang,
                sizes, gtins, notes, families, year) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT (install, shop, brand, name, conc, gender, day) DO UPDATE SET
              perfume_id=excluded.perfume_id, lang=excluded.lang, sizes=excluded.sizes,
              gtins=excluded.gtins, notes=excluded.notes, families=excluded.families, year=excluded.year""",
                    (install, day_of(now_ms()), f["shop"], f["perfume_id"], f["brand"], f["name"], f["conc"],
                     f["gender"], f["lang"], json.dumps(f["sizes"]), json.dumps(f["gtins"]),
                     json.dumps(f["notes"], ensure_ascii=False), json.dumps(f["families"], ensure_ascii=False), f["year"]))


_facts_stats = {"t": 0, "data": None}


def add_suggestions(key, body):
    """POST /shops/suggest {"domains": ["armani.com", …]}: shops this install added itself (opt-in). Only domain
    names; built-in shops are ignored. Returns how many were new for this install."""
    domains = body.get("domains") if isinstance(body, dict) else None
    if not isinstance(domains, list) or not 1 <= len(domains) <= 20:
        raise Invalid("domains must be a list of 1-20 host names")
    clean = set()
    for d in domains:
        if not isinstance(d, str):
            raise Invalid("domains must be host names")
        s = d.strip().lower().removeprefix("www.")
        if len(s) > 100 or not HOST_RE.match(s):
            raise Invalid("domains must be host names like example.com")
        if not any(p in SHOPS for p in (s, *[s.split(".", i)[-1] for i in range(1, s.count("."))])):
            clean.add(s)
    day = day_of(now_ms())
    with db() as con:
        before = con.total_changes
        con.executemany("INSERT OR IGNORE INTO shop_suggestions (domain, install, day) VALUES (?,?,?)",
                        [(d, key, day) for d in sorted(clean)])
        return con.total_changes - before


def shop_suggestions(min_installs=1):
    """Domains people added themselves, most installs first (for checklist.py)."""
    with db() as con:
        return [tuple(r) for r in con.execute("SELECT domain, COUNT(*) FROM shop_suggestions GROUP BY domain HAVING COUNT(*) >= ? "
                                              "ORDER BY COUNT(*) DESC, domain", (min_installs,))]


def contribution(key):
    """What one install's shared facts (last RETENTION_DAYS; older rows no longer carry the install) did for the
    database: GET /facts/mine, for the popup's "You helped confirm …". Only reads; the perfumes are found the
    same way as /catalog/lookup, and a note counts when this install named it and it is confirmed now."""
    with db() as con:
        rows = con.execute("SELECT brand, name, conc, gender, gtins, notes FROM facts WHERE install=?", (key,)).fetchall()
        perfumes, notes = {}, set()
        for r in rows:
            p = catalog.lookup(con, json.loads(r["gtins"] or "[]")[:8], r["brand"], r["name"], r["conc"], r["gender"])
            if not p:
                continue
            perfumes[p["id"]] = p
            mine = {catalog.note_key(n) for tier in json.loads(r["notes"] or "{}").values() for n in tier}
            for tier in p["notes"].values():
                for n in tier:
                    if n["confirmed"] and n["key"] in mine:
                        notes.add((p["id"], n["key"]))
    return {"shared": len(rows), "perfumes": len(perfumes), "notesConfirmed": len(notes),
            "withPage": sum(p["confirmedNotes"] >= pages.PAGE_MIN_CONFIRMED for p in perfumes.values()),
            "days": RETENTION_DAYS}


def facts_stats():
    if time.monotonic() - _facts_stats["t"] < 60 and _facts_stats["data"]:
        return _facts_stats["data"]
    since = day_of(now_ms() - 30 * 86400_000)
    with db() as con:
        q = lambda sql, *a: con.execute(sql, a).fetchone()[0]
        data = {
            "rows": q("SELECT COUNT(*) FROM facts"),
            "perfumes": q("SELECT COUNT(*) FROM (SELECT 1 FROM facts GROUP BY lower(brand), lower(name), conc)"),
            # Installs of the last RETENTION_DAYS: older rows have a random 'old-…' value per row instead.
            "installs": q("SELECT COUNT(DISTINCT install) FROM facts WHERE install NOT LIKE 'old-%'"),
            "withNotes": q("""SELECT COUNT(*) FROM facts WHERE json_array_length(notes, '$.top')
                + json_array_length(notes, '$.heart') + json_array_length(notes, '$.base') > 0"""),
            "gtins": q("SELECT COUNT(DISTINCT value) FROM facts, json_each(facts.gtins)"),
            "shops": {r[0]: r[1] for r in con.execute(
                "SELECT shop, COUNT(*) FROM facts GROUP BY shop ORDER BY COUNT(*) DESC LIMIT 50")},
            "perDay": {r[0]: r[1] for r in con.execute(
                "SELECT day, COUNT(*) FROM facts WHERE day >= ? GROUP BY day ORDER BY day", (since,))},
        }
    _facts_stats.update(t=time.monotonic(), data=data)
    return data


def page_prices(perfume_id, visitor=None, region=None):
    """Price stats for a perfume page (pages.py) plus "history": per size the lowest price on each day a price was
    seen (all shown shops together, each with its last price of the past WINDOW_DAYS), for the price chart. Only the prices for one country (regions.pick: the visitor's,
    the one picked in the menu, or the eurozone), never mixed currencies; "region" says which, and where else there
    are prices. Without a visitor country (tests, the API): the most-reported currency, as before."""
    since = now_ms() - WINDOW_DAYS * 86400_000
    with db() as con:
        ids = price_ids(con, perfume_id)
        available = {}
        for shop, cur in con.execute(f"SELECT DISTINCT shop, currency FROM reports WHERE {in_ids(ids)} AND t>=?", (*ids, since)):
            available.setdefault(regions.country_of(shop, cur), cur)
    countries, kind = regions.pick(available, visitor, region)
    region_info = {"kind": kind, "want": (region or visitor or "").upper(), "shown": sorted(countries or available),
                   "available": available}
    if kind == "none":
        return {"perfumeId": perfume_id, "currency": None, "count": 0, "sizes": [], "history": {}, "region": region_info}
    cur = available[next(iter(countries))] if countries else None
    out = {**stats(ids, cur, countries), "perfumeId": perfume_id}
    cur = out.get("currency")
    region_info["shown"] = sorted(countries) if countries else sorted(c for c, x in available.items() if x == cur)
    history = defaultdict(list)
    if cur:
        seen = defaultdict(dict)   # (ml, day) -> {shop: its lowest that day}
        with db() as con:
            hide = hidden_shops(con, ids, cur, since)
            # The chart shows all the history kept (RETENTION_DAYS), not just the 30 days of the table.
            for ml, day, shop, low in con.execute(
                    f"SELECT ml, day, shop, MIN(price) FROM daily_lows WHERE {in_ids(ids)} AND currency=? AND day>=? "
                    "GROUP BY ml, day, shop", (*ids, cur, day_of(now_ms() - RETENTION_DAYS * 86400_000))):
                if shop not in hide and (countries is None or regions.country_of(shop, cur) in countries):
                    seen[(ml, day)][shop] = low
        # A shop nobody opened today still has its price of yesterday: without that, a day on which only a dearer shop
        # was seen looked like a price jump (Eros 100 ml, €70.50 -> €127 -> €70.50).
        last = defaultdict(dict)   # ml -> {shop: (day, low)}
        for ml, day in sorted(seen):
            last[ml].update({shop: (day, low) for shop, low in seen[(ml, day)].items()})
            since_day = (date.fromisoformat(day) - timedelta(days=WINDOW_DAYS)).isoformat()
            history[ml].append((day, round(min(low for d, low in last[ml].values() if d >= since_day), 2)))
    out["history"] = dict(history)
    out["region"] = region_info
    return out


def stats(ids, currency=None, countries=None):
    """ids: what one perfume's prices are stored under (price_ids). countries: only prices for these countries
    (regions.country_of), e.g. {"NL"}; None: all of the currency."""
    since = now_ms() - WINDOW_DAYS * 86400_000
    with db() as con:
        curs = [r[0] for r in con.execute(
            f"SELECT currency FROM reports WHERE {in_ids(ids)} AND t>=? GROUP BY currency ORDER BY COUNT(*) DESC",
            (*ids, since))]
        cur = currency if currency in curs else (curs[0] if curs and not currency else currency)
        all_rows = con.execute(
            f"SELECT ml, price, per_ml, shop, install, t FROM reports WHERE {in_ids(ids)} AND currency=? AND t>=?",
            (*ids, cur, since)).fetchall() if cur else []
        if countries is not None:
            all_rows = [r for r in all_rows if regions.country_of(r["shop"], cur) in countries]
        hide = hidden_shops(con, ids, cur, since) if cur else set()
        all_rows = [r for r in all_rows if r["shop"] not in hide]
        history = defaultdict(list)   # (ml, shop) -> daily lowest prices in the window
        for ml, shop, price in (con.execute(
                f"SELECT ml, shop, price FROM daily_lows WHERE {in_ids(ids)} AND currency=? AND day>=?",
                (*ids, cur, day_of(since))) if cur else []):
            if shop not in hide and (countries is None or regions.country_of(shop, cur) in countries):
                history[(ml, shop)].append(price)
    out = {"perfumeId": str(ids[0]), "currency": cur, "currencies": curs, "days": WINDOW_DAYS, "count": len(all_rows)}
    if not all_rows:
        return out
    r4 = lambda x: round(x, 4)

    # Per size: one value per shop (that shop's median), then drop outlier shops against their median.
    by_size = defaultdict(lambda: defaultdict(list))   # ml -> shop -> rows
    for r in all_rows:
        by_size[r["ml"]][r["shop"]].append(r)
    # Pass 1: sizes with 3+ shops, against the median of their own shops.
    values, kept_by = {}, {}
    for ml, shops in by_size.items():
        value = {s: statistics.median(r["per_ml"] for r in rs) for s, rs in shops.items()}
        kept = dict(value)
        if len(value) >= OUTLIER_MIN_SHOPS:
            base = statistics.median(value.values())
            kept = {s: v for s, v in value.items() if OUTLIER_LOW * base <= v <= OUTLIER_HIGH * base}
        values[ml], kept_by[ml] = value, kept
    # Pass 2: neighbouring sizes, using only other shops' prices (as kept by pass 1) as reference.
    def neighbour(ml, shop, sizes_in_order):
        """Median of other shops' values at the nearest size in that order that has any."""
        for m in sizes_in_order:
            other = [v for s, v in pass1[m].items() if s != shop]
            if other:
                return statistics.median(other)
        return None
    order = sorted(by_size)
    pass1 = {ml: dict(k) for ml, k in kept_by.items()}   # judge against pass-1 values, not each other's results
    for i, ml in enumerate(order):
        keep = {}
        for shop, v in pass1[ml].items():
            larger = neighbour(ml, shop, order[i + 1:])
            smaller = neighbour(ml, shop, reversed(order[:i]))
            if (larger is not None and v < SMALLER_MAX * larger) or (smaller is not None and v < LARGER_MIN * smaller):
                continue
            keep[shop] = v
        kept_by[ml] = keep

    sizes, dropped = [], set()   # dropped: (ml, shop) pairs left out everywhere
    for ml, shops in sorted(by_size.items()):
        value, kept = values[ml], kept_by[ml]
        dropped.update((ml, s) for s in value if s not in kept)
        kept_rows = [r for s in kept for r in shops[s]]
        installs = len({r["install"] for r in kept_rows})
        show = installs >= LABEL_MIN_INSTALLS
        sizes.append({
            "ml": ml, "count": len(kept_rows),
            "median": r4(statistics.median(r["per_ml"] for r in kept_rows)) if kept_rows else None,
            # The extension compares a page with the *other* shops in here (one value per shop, so one
            # busy shop doesn't outweigh the rest). Empty until enough distinct installs back it up.
            "shops": {s: r4(v) for s, v in sorted(kept.items())} if show else {},
            # Lowest full price (not per ml) each kept shop had for this size in the last 30 days, from the
            # daily history; same visibility rule as "shops".
            "lows": lows_for(ml, kept, shops, kept_rows, history) if show else {},
            "installs": installs, "outliers": len(value) - len(kept),
        })

    rows = [r for r in all_rows if (r["ml"], r["shop"]) not in dropped]
    per = [r["per_ml"] for r in rows]
    if not per:   # everything was left out
        out.update({"count": 0, "shopCount": 0, "sizes": sizes, "cheapest": []})
        return out
    best = {}
    for r in rows:
        b = best.get(r["shop"])
        if b is None or r["per_ml"] < b["per_ml"] or (r["per_ml"] == b["per_ml"] and r["t"] > b["t"]):
            best[r["shop"]] = r
    out.update({
        "count": len(rows),
        "median": r4(statistics.median(per)), "min": r4(min(per)), "max": r4(max(per)),
        "shopCount": len(best),
        "sizes": sizes,
        "cheapest": [{"shop": r["shop"], "perMl": r4(r["per_ml"]), "ml": r["ml"], "price": r["price"], "t": r["t"]}
                     for r in sorted(best.values(), key=lambda r: r["per_ml"])[:5]],
    })
    return out


def lows_for(ml, kept, shops, kept_rows, history):
    """Per kept shop: the lowest daily price in the window. A past day only counts if its per-ml price is
    at least OUTLIER_LOW x the size's current median, so an old misreading (later corrected, so no longer
    in `reports`) can't stay on show as "lowest in 30 days" for a month."""
    floor = OUTLIER_LOW * statistics.median(r["per_ml"] for r in kept_rows) * ml
    out = {}
    for s in sorted(kept):
        current = min(r["price"] for r in shops[s])          # always valid: it passed the filters
        past = [p for p in history.get((ml, s), []) if p >= floor]
        out[s] = round(min([current] + past), 2)
    return out


def add_report(install, pid, ml, price, cur, shop):
    # No outlier check here: odd prices are stored and only left out in stats() (see OUTLIER_LOW).
    per, t = price / ml, now_ms()
    with db() as con:
        pid = price_key(con, pid)
        con.execute("""INSERT INTO reports (perfume_id, ml, price, currency, per_ml, shop, install, t)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT (install, perfume_id, shop, ml) DO UPDATE SET
              price=excluded.price, currency=excluded.currency, per_ml=excluded.per_ml, t=excluded.t""",
                    (pid, ml, price, cur, per, shop, install, t))
        # SET expressions see the old row, so both use the stored price for the comparison.
        con.execute("""INSERT INTO daily_lows (install, perfume_id, shop, ml, currency, day, price, t)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT (install, perfume_id, shop, ml, currency, day) DO UPDATE SET
              t = CASE WHEN excluded.price < price THEN excluded.t ELSE t END,
              price = MIN(price, excluded.price)""",
                    (install, pid, shop, ml, cur, day_of(t), price, t))


class Handler(BaseHTTPRequestHandler):
    server_version = "fragrance-api"
    sys_version = ""
    timeout = 10                 # drop slow clients
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # no client addresses in the logs
        pass

    def log_request(self, code="-", size="-"):
        print(f"{self.command} {urlsplit(self.path).path} {code}", flush=True)

    def cors(self):
        origin = self.headers.get("Origin")
        if self.command == "GET":
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origin_ok(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def reply(self, code, obj, headers=()):
        data = json.dumps(obj, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in headers:
            self.send_header(k, v)
        self.cors()
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Install-Id")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        u = urlsplit(self.path)
        if u.path == "/maintenance/week":
            # What the gate holds for review (perfume names only; the review page itself needs the key): the Worker mails it.
            out = {}
            with db() as con:
                out["review"] = [{k: it[k] for k in ("kind", "detail")} for it in gate.open_items(con)[:60]]
                out["brake"] = gate.status(con)["brake"]
                out["missing"] = missing.top(con, 10)   # perfumes without a page where one visit helps most
            return self.reply(200, out)
        if u.path == "/review/status":
            with db() as con:
                return self.reply(200, gate.status(con), [("Cache-Control", "no-store")])
        if u.path == "/review/notes":   # perfumes without a page yet, with links to read their notes (missing.py)
            q = parse_qs(u.query)
            k = (q.get("key") or [""])[0]
            if not review_key_ok(k):
                return self.send(404, "not found", "text/plain; charset=utf-8", "no-store")
            with db() as con:
                page = missing.html_page(con, REVIEW_KEY)
            return self.send(200, page, "text/html; charset=utf-8", "no-store", [("Referrer-Policy", "no-referrer")])
        if u.path == "/review/discontinued":   # mark perfumes discontinued (lifecycle.py)
            q = parse_qs(u.query)
            if not review_key_ok((q.get("key") or [""])[0]):
                return self.send(404, "not found", "text/plain; charset=utf-8", "no-store")
            with db() as con:
                page = lifecycle.review_html(pages.index(con)["perfumes"], lifecycle.statuses(con), REVIEW_KEY,
                                             (q.get("q") or [""])[0][:100], (q.get("done") or [""])[0][:80])
            return self.send(200, page, "text/html; charset=utf-8", "no-store", [("Referrer-Policy", "no-referrer")])
        if u.path == "/review":
            q = parse_qs(u.query)
            if not review_key_ok((q.get("key") or [""])[0]):
                return self.send(404, "not found", "text/plain; charset=utf-8", "no-store")
            with db() as con:
                items, brake = gate.open_items(con), gate.status(con)["brake"]
            return self.send(200, review_html(items, REVIEW_KEY, brake, (q.get("done") or [""])[0][:80]),
                             "text/html; charset=utf-8", "no-store", [("Referrer-Policy", "no-referrer")])
        if u.path == "/health":
            return self.reply(200, {"ok": True})
        if u.path == "/facts/mine":
            # The install id is sent only by installs that share (it's made when sharing is turned on). Read-only:
            # nothing is stored or logged (log_request writes the path only).
            install = (self.headers.get("X-Install-Id") or "").lower()
            if not UUID_RE.match(install):
                return self.reply(400, {"error": "X-Install-Id must be a random UUID"})
            key = hashlib.sha256(SALT + install.encode()).hexdigest()[:32]
            wait = LIMITER.allow("m:" + key, [(600, 30)])
            if wait:
                return self.reply(429, {"error": "too many requests"}, [("Retry-After", str(wait))])
            return self.reply(200, contribution(key), [("Cache-Control", "private, max-age=300")])
        if u.path == "/facts/stats":
            return self.reply(200, facts_stats(), [("Cache-Control", "public, max-age=60")])
        if u.path == "/shops":
            # Asked once a day by every install (anonymous: nothing in the request, nothing stored). The extension
            # offers the shops that aren't in its own frozen manifest list (settings.js manifestShops).
            return self.reply(200, {"shops": sorted(SHOPS), "official": sorted(catalog.OFFICIAL_SITES)},
                              [("Cache-Control", "public, max-age=3600")])
        if u.path.startswith("/catalog/"):
            return self.catalog_get(u)
        if u.path.startswith("/app/"):
            return self.app_get(u)
        if u.path.split("/")[1] in ("", "database", "perfume", "note", "notes", "brand", "brands", "compare", "match", "vs", "photo", "assets", "sitemap.xml") or u.path.split("/")[1] in pages.LANGS \
                or re.fullmatch(r"/sitemap-[a-z]{2}\.xml", u.path):
            return self.page_get(u)
        if self.static_get(u):
            return
        m = re.fullmatch(r"/prices/([^/]+)", u.path)
        raw = unquote(m.group(1)) if m else ""
        if not (ID_RE.match(raw) or OWN_ID_RE.match(raw) or KEY_RE.match(raw)):
            if (self.headers.get("Host") or "").split(":")[0] == SITE_HOST:   # a person on the website: a real page
                with db() as con:
                    return self.send(404, pages.not_found("en", con), "text/html; charset=utf-8", "public, max-age=300")
            return self.reply(404, {"error": "not found"})
        cur = (parse_qs(u.query).get("currency") or [None])[0]
        if cur is not None and cur not in EUR_PER:
            return self.reply(400, {"error": "unknown currency"})
        with db() as con:
            ids = price_ids(con, raw)
        self.reply(200, {**stats(ids, cur), "perfumeId": raw}, [("Cache-Control", "public, max-age=300")])

    def send(self, code, data, ctype, cache="public, max-age=600", headers=()):
        if isinstance(data, str):
            data = data.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", cache)
        # Browsers only use https for these addresses (the Worker added this before 2026-12-06).
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if ctype.startswith("text/html"):
            # Pages run only our own scripts (/assets/live.js, the live search; /seen.js, the view count) and no inline
            # code: our CSS, our own fonts (site/fonts, served by Cloudflare on the same address) and our own images.
            # seen.js posts to the API address (connect-src), so a view costs no Worker request.
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; connect-src 'self' https://api.fragrancenotes.app; "
                             "style-src 'self' 'unsafe-inline'; "
                             "font-src 'self'; img-src 'self' https://fragrancenotes.app https://api.fragrancenotes.app; form-action 'self'; "
                             "base-uri 'none'; frame-ancestors 'none'")
            if not any(k == "Referrer-Policy" for k, _ in headers):   # the review pages send no-referrer instead
                self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def static_get(self, u):
        """The website's own files (site/: fonts, images, style.css, privacy and extension pages, robots.txt, seen.js),
        kept in SITE_DIR by worker/deploy.sh. Since 2026-12-06 Cloudflare passes fragrancenotes.app straight to this
        server (no Worker in between: its free plan stopped the whole site twice after 100,000 requests a day), so
        these come from here, with the headers site/_headers gave them. True when answered."""
        path = u.path
        if path in ("/privacy.html", "/extension.html"):   # the addresses without .html are the real ones
            self.send_response(301)
            self.send_header("Location", path[:-5])
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            return True
        name = STATIC_PAGES.get(path) or path[1:]
        ext = os.path.splitext(name)[1]
        if (ext not in STATIC_TYPES or name.startswith(("_", ".")) or name == "index.html"
                or not re.fullmatch(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*", name)):
            return False
        full = os.path.realpath(os.path.join(SITE_DIR, name))
        if not full.startswith(os.path.realpath(SITE_DIR) + os.sep) or not os.path.isfile(full):
            return False
        with open(full, "rb") as f:
            data = f.read()
        cache = ("public, max-age=31536000, immutable" if name.startswith("fonts/")
                 else "public, max-age=86400" if name.startswith("img/") or name == "seen.js" or ext in (".ico", ".png")
                 else "public, max-age=3600")
        self.send_response(200)
        self.send_header("Content-Type", STATIC_TYPES[ext])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        if name.startswith("fonts/"):
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        return True

    def page_get(self, u):
        """The public web pages (pages.py). Read-only; nothing about the visitor is stored."""
        html_t = "text/html; charset=utf-8"
        path = u.path
        if path == "/assets/live.js":
            return self.send(200, pages.LIVE_JS, "text/javascript; charset=utf-8", "public, max-age=31536000, immutable")
        if path == "/assets/pages.css":
            return self.send(200, pages.CSS, "text/css; charset=utf-8", "public, max-age=31536000, immutable")
        if path.startswith("/photo/"):
            f = notephotos.image_file(path[9:]) if path.startswith("/photo/n/") else pages.image_file(path[7:])
            if not f:
                return self.send(404, "not found", "text/plain; charset=utf-8", headers=ANY_ORIGIN)
            w = (parse_qs(u.query).get("w") or [""])[0]
            if w:   # a WebP of the size the page shows (pages.photo_src)
                f = pages.small_image(f, w)
            return self.send(200, f[0], f[1], "public, max-age=2592000", headers=ANY_ORIGIN)
        with db() as con:
            if path == "/sitemap.xml":
                return self.send(200, pages.sitemap(con), "application/xml; charset=utf-8", "public, max-age=3600")
            m = re.fullmatch(r"/sitemap-([a-z]{2})\.xml", path)
            if m:
                if m.group(1) not in pages.INDEX_LANGS:
                    return self.send(404, "not found", "text/plain; charset=utf-8")
                return self.send(200, pages.sitemap(con, m.group(1)), "application/xml; charset=utf-8", "public, max-age=3600")
            # Someone who voted before (fn_voter cookie) gets the page with their own vote filled in: never cached.
            token = self.voter_token()
            # Prices for the visitor's country: a Cloudflare Transform Rule adds Cloudflare's country of the request as
            # ?vc=NL (the Worker did until 2026-12-06), so Cloudflare's cache keeps a copy per country; ?region= is the
            # visitor's own choice in the price menu. Neither is stored. XX (unknown) and T1 (Tor) are no country.
            q = parse_qs(u.query)
            code_re = re.compile(r"[A-Z]{2}|" + regions.ZONE)
            vc = next((v for v in q.get("vc", []) if code_re.fullmatch(v) and v not in ("XX", "T1")), None)
            region = next((v for v in q.get("region", []) if code_re.fullmatch(v)), None)
            code, body, location = pages.route(con, path, u.query, lambda fid: page_prices(fid, vc, region),
                                               votes.voter_hash(SALT, token) if token else None)
        if location:
            return self.send(301, "", html_t, headers=[("Location", location)])
        cache = "public, max-age=300" if code != 200 or path.endswith("/search") else "public, max-age=600"
        if "vote=" in u.query or token:   # right after voting, or with the voter's own answers: never cached
            cache = "private, no-store"
        return self.send(code, body, html_t, cache)

    def app_get(self, u):
        """JSON for the Android app (app_api.py): what the website shows. Anonymous; the query isn't logged."""
        cache = [("Cache-Control", "public, max-age=300")]
        q = parse_qs(u.query)
        with db() as con:
            if u.path == "/app/home":
                return self.reply(200, app_api.home(con), cache)
            if u.path == "/app/search":
                return self.reply(200, app_api.search(con, (q.get("q") or [""])[0]), cache)
            if u.path == "/app/barcode":
                r = app_api.barcode(con, (q.get("gtin") or [""])[0])
                return self.reply(200, r, cache) if r else self.reply(400, {"error": "gtin must be 8 to 14 digits"})
            if u.path == "/app/match": return self.reply(200, app_api.match(con, (q.get("text") or [""])[0]), cache)
            m = re.fullmatch(r"/app/perfume/([0-9a-f]{12})", u.path)
            if m:
                # Prices for the visitor's country (Cloudflare's guess, as on the site); nothing is stored.
                country = self.headers.get("CF-IPCountry") or ""
                country = country if re.fullmatch(r"[A-Z]{2}", country) else None
                p = app_api.perfume(con, m.group(1), lambda fid: page_prices(fid, country))
                return self.reply(200, p, cache) if p else self.reply(404, {"error": "not found"})
        return self.reply(404, {"error": "not found"})

    def catalog_get(self, u):
        cache = [("Cache-Control", "public, max-age=300")]
        if u.path == "/catalog/stats":
            with db() as con:
                return self.reply(200, catalog.stats(con), cache)
        if u.path == "/catalog/search":
            q = (parse_qs(u.query).get("q") or [""])[0][:100]
            with db() as con:
                return self.reply(200, {"results": catalog.search(con, q)}, cache)
        if u.path == "/catalog/lookup":
            # The extension's panel asks this for the perfume on a shop page, a picked search result (id=) or an old
            # favourite (fragrantica=). Anonymous: no install id, nothing stored, log_request writes only the path.
            # Since extension 2.0 it is the panel's only source (panel_api: votes, when to wear, similar, labels);
            # "key" is what a perfume the database doesn't know yet is filed under (prices, favourites).
            q = parse_qs(u.query)
            one = lambda k, n: (q.get(k) or [""])[0][:n]
            gtins = [g for g in one("gtin", 200).split(",") if g][:8]
            lang = one("lang", 2) if one("lang", 2) in pages.LANGS else "en"
            with db() as con:
                if re.fullmatch(r"[0-9a-f]{12}", one("id", 12)):
                    p = catalog.perfume(con, one("id", 12))
                elif re.fullmatch(r"[1-9][0-9]{0,8}", one("fragrantica", 9)):
                    p = panel_api.by_fragrantica(con, one("fragrantica", 9))
                else:
                    p = catalog.lookup(con, gtins, one("brand", 80), one("name", 120), one("conc", 10), one("gender", 1))
                # our own main accords for the panel's colour strip, named in the panel's language when we can
                acc = lambda x: [{"key": a, "name": accords.name(a, lang), "width": v, "bg": full_hex(accords.COLOURS[a][0]),
                                  "fg": full_hex(accords.COLOURS[a][1])} for a, v in pages.shares(accords.main_accords(x))]
                if p:
                    p["accords"] = acc(p)
                    p = panel_api.enrich(con, p, one("lang", 2) or "en")
                # The notes the shop page lists (extension 2.0, when the database lacks them): matched to ours.
                shop = panel_api.shop_notes(con, q, one("lang", 2) or "en")
                if shop:
                    x = {"name": one("name", 120), "notes": shop.pop("forAccords")}
                    shop.update(accords=acc(x), wear=panel_api.wear(x))
            key = None if p else panel_api.name_key(one("brand", 80), one("name", 120), one("conc", 10), one("gender", 1))
            return self.reply(200, {"perfume": p, "key": key, **({"shop": shop} if shop else {})}, cache)
        if u.path == "/catalog/note":
            # The extension's note pop-up. Anonymous like /catalog/lookup: the note is in the query, never logged.
            q = parse_qs(u.query)
            key, lang = (q.get("key") or [""])[0][:60], (q.get("lang") or ["en"])[0][:2]
            with db() as con:
                n = pages.note_info(con, key, lang)
            return self.reply(200, {"note": n}, cache)
        m = re.fullmatch(r"/catalog/perfume/([0-9a-f]{12})", u.path)
        if m:
            with db() as con:
                p = catalog.perfume(con, m.group(1))
            return self.reply(200, p, cache) if p else self.reply(404, {"error": "not found"})
        return self.reply(404, {"error": "not found"})

    def voter_token(self):
        """The fn_voter code from the Cookie header (only set by voting), or ''."""
        for c in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = c.strip().partition("=")
            if k == "fn_voter" and re.fullmatch(r"[0-9a-f]{32}", v):
                return v
        return ""

    def vote_post(self, prefix, pid, raw):
        """A vote from the form on a perfume page (no JavaScript): stored, then back to the page (303).
        Only from the site itself (Origin), for any perfume in the catalog (back to its page, or to its rating page
        when it has no page yet), and rate-limited per voter, per visitor address (kept in memory only, never
        stored or logged) and overall."""
        lang = prefix.strip("/") if prefix.strip("/") in pages.LANGS else "en"
        if self.headers.get("Origin") not in VOTE_ORIGINS:
            return self.send(403, "Votes can only be sent from the perfume page.", "text/plain; charset=utf-8", "no-store")
        with db() as con:
            target = pages.vote_target(con, pid)
        if not target:
            return self.send(404, pages.not_found(lang), "text/html; charset=utf-8", "no-store")
        back = pages.P(lang, target)
        token = self.voter_token()
        new = not token
        if new:
            token = secrets.token_hex(16)
        voter = votes.voter_hash(SALT, token)
        # Cloudflare's address of the visitor (it overwrites this header, so a visitor can't fake it). The Worker sent
        # X-Visitor-IP until 2026-12-06; that header is no longer trusted, as anyone could now send it.
        addr = self.headers.get("CF-Connecting-IP") or ""
        checks = [("v:" + voter, [(3600, 40)]), ("v:*", [(3600, 3000)])]
        if addr:
            checks.append(("va:" + hashlib.sha256(SALT + addr.encode()).hexdigest()[:24], [(3600, 120)]))
        for k, lim in checks:
            if LIMITER.allow(k, lim):
                return self.send(303, "", "text/html; charset=utf-8", "no-store", [("Location", back + "?vote=busy#vote")])
        try:
            answers = votes.parse(parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True))
        except votes.Invalid as e:
            return self.send(303, "", "text/html; charset=utf-8", "no-store",
                             [("Location", back + ("?vote=own" if str(e) == "owns" else "?vote=empty") + "#vote")])
        with db() as con:
            votes.add(con, pid, voter, answers)
        headers = [("Location", back + "?vote=thanks#vote")]
        if new:
            headers.append(("Set-Cookie", f"fn_voter={token}; Path=/; Max-Age={votes.VOTE_KEEP_DAYS * 86400}; "
                                          "HttpOnly; Secure; SameSite=Lax"))
        return self.send(303, "", "text/html; charset=utf-8", "no-store", headers)

    def do_POST(self):
        self.close_connection = True   # never reuse a connection whose body we may not have read
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        # Read (or drain) the body first, so an early error reply isn't lost to a connection reset.
        raw = self.rfile.read(min(max(length, 0), 65536))
        path = urlsplit(self.path).path
        limit = MAX_FACTS_BODY if path == "/facts" else MAX_BODY
        if not (0 < length <= limit):
            return self.reply(413 if length > limit else 400, {"error": f"body must be 1-{limit} bytes"})
        if path == "/review":   # a decision from the review page (form, needs the key)
            f = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
            one = lambda k: (f.get(k) or [""])[0]
            if not review_key_ok(one("key")):
                return self.send(404, "not found", "text/plain; charset=utf-8", "no-store")
            with db() as con:
                ok = gate.decide(con, one("id")[:20], one("kind")[:20], one("value")[:400], one("decision"))
            done = ("Approved" if one("decision") == "approve" else "Rejected") if ok else "That item was already decided"
            from urllib.parse import quote
            return self.send(303, "", "text/plain; charset=utf-8", "no-store",
                             [("Location", f"/review?key={quote(REVIEW_KEY)}&done={quote(done)}")])
        if path == "/review/discontinued":   # mark or undo (form, needs the key)
            f = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
            one = lambda k: (f.get(k) or [""])[0]
            if not review_key_ok(one("key")):
                return self.send(404, "not found", "text/plain; charset=utf-8", "no-store")
            pid, st = one("id")[:40], one("status")
            with db() as con:
                p = pages.index(con)["byId"].get(pid)
                ok = bool(p) and lifecycle.mark(con, pid, None if st == "clear" else st)
            done = (f'{"Undone" if st == "clear" else "Marked discontinued"}: {p["brand"]} {p["name"]}' if ok
                    else "Nothing changed")
            from urllib.parse import quote
            return self.send(303, "", "text/plain; charset=utf-8", "no-store",
                             [("Location", f"/review/discontinued?key={quote(REVIEW_KEY)}&q={quote(one('q')[:100])}&done={quote(done[:80])}")])
        if path == "/views/seen":   # one perfume page view, from site/seen.js in a real browser (views.py)
            # Only from the site's own pages; bots that fetch pages without running JavaScript never send it.
            # The address (Cloudflare's CF-Connecting-IP) only counts one person once a day, in memory (views.py),
            # and keys the limit below as a salted hash; it is never written to disk.
            if self.headers.get("Origin") != SITE_ORIGIN:
                return self.send(403, "", "text/plain; charset=utf-8", "no-store")
            pid = (parse_qs(raw.decode("utf-8", "replace")).get("id") or [""])[0]
            visitor = self.headers.get("CF-Connecting-IP") or ""
            checks = [("vs:*", [(60, 3000)])]
            if visitor:
                checks.append(("vs:" + hashlib.sha256(SALT + visitor.encode()).hexdigest()[:24], [(3600, 300)]))
            if any(LIMITER.allow(k, lim) for k, lim in checks):
                return self.send(429, "", "text/plain; charset=utf-8", "no-store")
            with db() as con:
                if re.fullmatch(r"[0-9a-f]{12}", pid) and pid in pages.index(con)["byId"]:
                    views.hit(con, pid, visitor)
            return self.send(204, "", "text/plain; charset=utf-8", "no-store")
        m = VOTE_PATH.fullmatch(path)
        if m:
            return self.vote_post(m.group(1) or "", m.group(2), raw)
        if path not in ("/prices", "/facts", "/shops/suggest"):
            return self.reply(404, {"error": "not found"})
        if self.headers.get("Origin") and not origin_ok(self.headers.get("Origin")):
            return self.reply(403, {"error": "origin not allowed"})
        install = (self.headers.get("X-Install-Id") or "").lower()
        if not UUID_RE.match(install):
            return self.reply(400, {"error": "X-Install-Id must be a random UUID"})
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self.reply(415, {"error": "use application/json"})
        key = hashlib.sha256(SALT + install.encode()).hexdigest()[:32]
        if path == "/shops/suggest":
            wait = LIMITER.allow("s:" + key, [(86400, 20)]) or LIMITER.allow("s:*", [(3600, 2000)])
            if wait:
                return self.reply(429, {"error": "too many reports"}, [("Retry-After", str(wait))])
            try:
                n = add_suggestions(key, json.loads(raw))
            except Invalid as e:
                return self.reply(422, {"error": str(e)})
            except ValueError:
                return self.reply(400, {"error": "invalid JSON"})
            return self.reply(201, {"ok": True, "new": n})
        if path == "/facts":
            for k, lim in (("f:" + key, CRAWLER_LIMITS if key == crawler_key() else FACT_LIMITS), ("f:*", [GLOBAL_FACT_LIMIT])):
                wait = LIMITER.allow(k, lim)
                if wait:
                    return self.reply(429, {"error": "too many reports"}, [("Retry-After", str(wait))])
            try:
                add_facts(key, validate_facts(json.loads(raw)))
            except Invalid as e:
                return self.reply(422, {"error": str(e)})
            except ValueError:
                return self.reply(400, {"error": "invalid JSON"})
            return self.reply(201, {"ok": True})
        for k, lim in ((key, LIMITS), ("*", [GLOBAL_LIMIT])):
            wait = LIMITER.allow(k, lim)
            if wait:
                return self.reply(429, {"error": "too many reports"}, [("Retry-After", str(wait))])
        try:
            add_report(key, *validate(json.loads(raw)))
        except Invalid as e:
            return self.reply(422, {"error": str(e)})
        except ValueError:   # includes JSON and UTF-8 decode errors
            return self.reply(400, {"error": "invalid JSON"})
        self.reply(201, {"ok": True})


def purge_loop():
    while True:
        time.sleep(3600)
        try:
            purge_old()
        except Exception as e:  # keep serving even if a purge fails
            print("purge failed:", e, flush=True)


def obf_loop():
    """Import Open Beauty Facts once every OBF_EVERY seconds (default a week), then rebuild the catalog.
    The last import time is stored, so restarts don't download it again; after a failed import (network
    error, or an export without perfumes) it waits at least a day (obf.RETRY_AFTER). OBF_EVERY=0 turns it off."""
    every = int(os.environ.get("OBF_EVERY", str(7 * 86400)))
    if every <= 0:
        return
    time.sleep(int(os.environ.get("OBF_DELAY", "600")))   # let the API settle after a restart
    while True:
        try:
            with db() as con:
                due = catalog.obf.due(con, every)
            if due:
                with db() as con:
                    lines, kept = catalog.obf.run(con)
                    n = catalog.build(con)
                    line = gate.run(con)
                print(f"open beauty facts: {kept} perfumes from {lines} products; catalog {n} perfumes; {line}", flush=True)
        except Exception as e:  # keep serving; obf.due waits a day before the next download
            print("open beauty facts import failed:", e, flush=True)
        time.sleep(3600)


def catalog_loop():
    """Rebuild the open perfume database from the collected facts: once at start, then on every whole CATALOG_EVERY
    (default each full hour: 14:00, 15:00, ...), not counted from the last restart."""
    every = int(os.environ.get("CATALOG_EVERY", "3600"))
    while True:
        try:
            with db() as con:
                n = catalog.build(con)
                # What the website shows: only what passed the checks (gate.py).
                line = gate.run(con)
            print(f"catalog rebuilt: {n} perfumes; {line}", flush=True)
            with db() as con:
                pages.index(con)   # here, so no visitor waits for it
            if os.environ.get("PAGE_IMAGES", "1") != "0":
                with db() as con:
                    got = pages.refresh_images(con)
                if got:
                    print(f"pages: {got} new bottle photos", flush=True)
                # Note photos from Wikimedia Commons (free licences only, see notephotos.py).
                with db() as con:
                    got = notephotos.refresh(con, pages.index(con)["notes"])
                if got:
                    print(f"pages: {got} new note photos", flush=True)
        except Exception as e:  # keep serving even if a rebuild fails
            print("catalog rebuild failed:", e, flush=True)
        time.sleep(every - time.time() % every + 1)


def make_server(port=PORT):
    global SALT, REVIEW_KEY
    SALT = load_salt()
    REVIEW_KEY = load_review_key()
    init_db()
    purge_old()
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)


if __name__ == "__main__":
    srv = make_server()
    srv.daemon_threads = True
    threading.Thread(target=purge_loop, daemon=True).start()
    threading.Thread(target=catalog_loop, daemon=True).start()
    threading.Thread(target=obf_loop, daemon=True).start()
    print(f"fragrance-api listening on :{PORT}, {len(SHOPS)} shops", flush=True)
    srv.serve_forever()
