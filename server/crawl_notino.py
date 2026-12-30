"""Reads the notes of perfumes we're missing from their Notino page (agreed with Tygo 2026-12-08), and sends them to the
API the way the extension does: POST /facts with shop "notino.nl". Notino counts as one shop like any other, so a note
still needs a second shop (or the brand's site) before it is confirmed.

Only perfumes on the missing-notes list (missing.todo) that Notino hasn't sent facts for. Polite on purpose:
- it says who it is (USER_AGENT) and follows notino.nl/robots.txt;
- one request every DELAY seconds, at most MAX_PERFUMES perfumes a night, each perfume tried once (state file);
- it stops for the night at the first 403, 429, 5xx or challenge page, and never tries to get round one
  (CLAUDE.md: never work around bot protection).
Runs on the host:  python3 crawl_notino.py [--dry-run] [--max N]
"""
import datetime
import gzip
import html
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import urllib.robotparser
import uuid
from urllib.parse import quote_plus, urljoin

import catalog
import missing

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("DB_PATH", os.path.join(BASE, "data", "prices.db"))
API = os.environ.get("API_URL", "http://127.0.0.1:8787")
STATE = os.path.join(os.path.dirname(DB), "crawl_notino.json")
SITE = "https://www.notino.nl"
USER_AGENT = "Mozilla/5.0 (compatible; FragranceNotesBot/1.0; +https://fragrancenotes.app; support@fragrancenotes.app)"
DELAY = 10
MAX_PERFUMES = 100            # the API takes 120 facts a day from one install (app.FACT_LIMITS)
CANDIDATES = 2                # product pages opened per perfume at most
RETRY_DAYS = 30               # a perfume Notino didn't have is looked up again after this
TIERS = {"Topnoten": "top", "Hartnoten": "heart", "Basisnoten": "base"}
CONC = [("extrait", "extrait"), ("eau de parfum", "edp"), ("eau de toilette", "edt"), ("eau de cologne", "edc"),
        ("parfum", "parfum")]
SLUG_CONC = {"edp": "eau-de-parfum", "edt": "eau-de-toilette", "edc": "eau-de-cologne", "parfum": "parfum",
             "extrait": "extrait"}


class Blocked(Exception):
    """Notino said no (status or challenge page): stop for tonight."""


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse_product(page):
    """The facts on a Notino product page, in the shape of POST /facts; None when it isn't a product page."""
    ld = None
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "Product":
            ld = d
            break
    if not ld:
        return None
    brand = ((ld.get("brand") or {}).get("name") or "").strip()
    category = str(ld.get("category") or "").lower()
    conc = next((c for words, c in CONC if words in category), None)
    gender = "m" if "mannen" in category else "f" if "vrouwen" in category else "u" if "unisex" in category else None
    offers = ld.get("offers") or []
    offers = offers if isinstance(offers, list) else [offers]
    sizes = sorted({float(m.group(1).replace(",", ".")) for o in offers
                    for m in [re.search(r"(\d+(?:[.,]\d+)?)\s*ml\b", str(o.get("name") or ""), re.I)] if m})
    gtins = [g[1:] if len(g) == 14 and g[0] == "0" else g for g in [str(ld.get("gtin13") or "")] if re.fullmatch(r"\d{8,14}", g)]
    notes = {"top": [], "heart": [], "base": [], "mentioned": []}
    for label, tier in TIERS.items():
        m = re.search(r">\s*" + label + r"\s*<.*?</td>\s*<td[^>]*>(.*?)</td>", page, re.S)
        if m:
            notes[tier] = [n for n in (x.strip() for x in text(m.group(1)).split(",")) if n][:15]
    return {"shop": "notino.nl", "perfumeId": None, "brand": brand, "name": str(ld.get("name") or "").strip(),
            "conc": conc, "gender": gender, "sizes": [x for x in sizes if 0 < x <= 1000][:8], "gtins": gtins[:8],
            "notes": notes, "families": [], "lang": "nl", "year": None}


def same_perfume(item, facts):
    """True when the page is this perfume: same house, same name key, same concentration."""
    bk = catalog.brand_key(item["brand"])
    return (catalog.brand_key(facts["brand"]) == bk and facts["conc"] == item["conc"]
            and catalog.name_key(facts["name"], bk) == catalog.name_key(item["name"], bk))


def candidates(search_page, item):
    """Product links from Notino's search results that could be this perfume, best first: the brand's folder, the
    concentration in the address, and as many of the name's words as possible."""
    words = [w for w in catalog.name_key(item["name"], catalog.brand_key(item["brand"])).split() if w]
    conc = SLUG_CONC.get(item["conc"] or "", "")
    seen, out = set(), []
    for href in re.findall(r'href="(/[a-z0-9-]+/[a-z0-9-]+/(?:p-\d+/)?)"', search_page):
        if href in seen:
            continue
        seen.add(href)
        slug = href.split("/")[2]
        if conc and conc not in slug:
            continue
        hits = sum(1 for w in words if re.search(r"(?:^|-)" + re.escape(w) + r"(?:-|$)", slug))
        if hits == len(words):
            extra = len(slug.split("-")) - hits
            out.append((extra, href))
    return [urljoin(SITE, h) for _, h in sorted(out)][:CANDIDATES]


class Site:
    """One polite visitor of one website: robots.txt, DELAY between requests, Blocked on any refusal."""
    def __init__(self, site=SITE, lang="nl", delay=DELAY):
        self.site, self.lang, self.delay, self.last = site, lang, delay, 0.0
        self.robots = urllib.robotparser.RobotFileParser(site + "/robots.txt")
        self.robots.parse(self._get(site + "/robots.txt", check=False).splitlines())

    def _get(self, url, check=True):
        if check and not self.robots.can_fetch(USER_AGENT, url):
            raise Blocked("robots.txt does not allow " + url)
        time.sleep(max(0.0, self.last + self.delay - time.time()))
        self.last = time.time()
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": self.lang})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read(20_000_000)
            body = (gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body).decode("utf-8", "replace")   # .xml.gz sitemaps
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return ""
            raise Blocked(f"HTTP {e.code} for {url}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise Blocked(f"{e} for {url}")
        if re.search(r"<title>\s*(?:Just a moment|Attention Required)", body, re.I):
            raise Blocked("challenge page for " + url)
        return body

    def product(self, url):
        return self._get(url)


class Notino(Site):
    def search(self, item):
        q = f'{item["brand"]} {item["name"]}'
        return self._get(SITE + "/search.asp?exps=" + quote_plus(q))


def install_id():
    """The crawler's own random install id (the API only uses it to limit how much one sender sends)."""
    path = os.path.join(os.path.dirname(DB), "crawl_notino.id")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(str(uuid.uuid4()))
    with open(path) as f:
        return f.read().strip()


def send(facts):
    req = urllib.request.Request(API + "/facts", data=json.dumps(facts).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Install-Id": install_id()})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, http.client.HTTPException):   # the API dropped one request: skip it, not the whole night
        return 0


def run(max_perfumes=MAX_PERFUMES, dry=False, shop=None, today=None):
    import sqlite3
    today = today or datetime.date.today()
    state = {}
    if os.path.exists(STATE):
        with open(STATE) as f:
            state = json.load(f)
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    brand, shops = missing.todo(con)
    con.close()

    def due(it):
        s = state.get(it["id"])
        return not s or (s["result"] != "sent" and
                         (today - datetime.date.fromisoformat(s["day"])).days >= RETRY_DAYS)
    todo = [it for it in brand + shops if "notino.nl" not in it["seen"] and it["conc"] and due(it)][:max_perfumes]
    shop = shop or Notino()
    counts = {"sent": 0, "no notes": 0, "not found": 0}
    stopped = ""
    try:
        for it in todo:
            result = "not found"
            try:
                urls = candidates(shop.search(it), it)
            except Blocked:
                raise
            except Exception as e:   # one odd search page doesn't end the night
                urls, result = [], f"error: {e}"[:80]
            for url in urls:
                facts = parse_product(shop.product(url))
                if not facts or not same_perfume(it, facts):
                    continue
                if not any(facts["notes"][t] for t in ("top", "heart", "base")):
                    result = "no notes"
                    break
                status = 201 if dry else send(facts)
                if status == 429:
                    raise Blocked("our own API's daily limit")
                result = "sent" if status == 201 else f"API {status}"
                break
            counts[result] = counts.get(result, 0) + 1
            state[it["id"]] = {"day": today.isoformat(), "result": result}
    except Blocked as e:
        stopped = str(e)
    if not dry:
        with open(STATE + ".tmp", "w") as f:
            json.dump(state, f)
        os.replace(STATE + ".tmp", STATE)
    line = "notino: " + ", ".join(f"{v} {k}" for k, v in counts.items()) + f" ({len(todo)} to try)"
    return line + (f"; stopped: {stopped}" if stopped else "")


if __name__ == "__main__":
    args = sys.argv[1:]
    n = int(args[args.index("--max") + 1]) if "--max" in args else MAX_PERFUMES
    print(run(max_perfumes=n, dry="--dry-run" in args), flush=True)
