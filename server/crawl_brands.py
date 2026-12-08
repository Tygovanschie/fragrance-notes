"""Reads the notes of perfumes we're missing from the brand's own site (agreed with Tygo 2026-12-08), for the brand
sites that put the notes in the page itself (tested 2026-12-08), and sends them to the API the way the extension does:
POST /facts with the brand's domain as the shop, so they count as the brand's notes.

Safe on purpose, because brand notes are confirmed straight away:
- only a page that is one product (its ld+json says Product), whose name gives the same perfume key as ours, and whose
  concentration is ours (or, when the page doesn't say, we know only one concentration of that name);
- notes only from labelled lists ("Top Notes" + the notes), else the known note words in the product description;
- viktor-rolf.com and tomfordbeauty.com are left out: their pages describe a whole line (Spicebomb, Night Vision …).
Polite like crawl_notino.py (robots.txt, its user agent, DELAY between requests, a site stops at its first refusal).
Runs on the host:  python3 crawl_brands.py [--dry-run] [--max N]
"""
import datetime
import html
import json
import os
import re
import sys

import accords
import catalog
import crawl_notino as cn
import missing

STATE = os.path.join(os.path.dirname(cn.DB), "crawl_brands.json")
SITES = {"lattafa-usa.com": "https://www.lattafa-usa.com", "arianagrandefragrances.com": "https://arianagrandefragrances.com",
         "armaf.com": "https://armaf.com", "swissarabian.com": "https://swissarabian.com",
         "burberry.com": "https://row.burberry.com"}
MAX_SITEMAPS = 10
LABELS = {"top": r"top|head", "heart": r"heart|middle|mid", "base": r"base"}
# "Top Notes", "Base Note:", "Mid: Coconut, Praline": a label alone on its line, or with a colon before the notes
# (so "Top Handle Bags" in burberry.com's menu is no label).
LABEL = re.compile(r"^(?:(top|head|heart|middle|mid|base)(?:\s+notes?)?|notes?\s+de\s+(t[eê]te|c(?:oe|œ)ur|fond))\s*(?:$|[:：]\s*(.*)$)", re.I)
# Where the product ends and other products start: their notes are not this perfume's.
OTHERS = re.compile(r"^(?:you may also like|more by|related products|recommended|customers also|complete the look|"
                    r"frequently bought|recently viewed)", re.I)
CONC_WORDS = [(r"extrait(?: de parfum)?", "extrait"), (r"eau de parfum|\bedp\b", "edp"), (r"eau de toilette|\bedt\b", "edt"),
              (r"eau de cologne|\bedc\b", "edc"), (r"\bparfum\b", "parfum")]
SIZE = re.compile(r"\b\d+(?:[.,]\d+)?\s?ml\b", re.I)
# Known note spellings for running text, longest first; fragrance families ("woody", "fresh") and everyday words are not notes.
SPELLINGS = sorted((v for v, c in catalog.NOTE_CANON.items() if c not in accords.FAMILIES and v not in catalog.PROSE_NOISE),
                   key=len, reverse=True)


def conc_of(s):
    s = str(s or "").lower()
    return next((c for rx, c in CONC_WORDS if re.search(rx, s)), None)


def key(name, brand):
    """The name key without concentration and size: "Goddess Amber Vanilla Eau de Parfum Intense 50ml" and our
    "Goddess Amber Vanilla Intense" are both "goddess amber vanilla intense"."""
    s = SIZE.sub(" ", str(name or ""))
    for rx, _ in CONC_WORDS:
        s = re.sub(rx, " ", s, flags=re.I)
    return catalog.name_key(s, catalog.brand_key(brand))


def lines(page):
    """The page as text lines, one per block element, without scripts, styles and the site's menus."""
    page = re.sub(r"(?is)<(script|style|noscript|template|nav|header|footer)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)</?(?:p|div|li|dt|dd|tr|td|th|h[1-6]|br|section|article|ul|ol|table|summary|details)\b[^>]*>", "\n", page)
    return [t for t in (cn.text(x) for x in page.split("\n")) if t]


def known_in(s):
    """The known notes named in a text, in order, each once: "a luminous lavender essence meets a maple syrup accord"
    -> ["lavender", "maple syrup"]."""
    s, hits = f" {catalog.plain(s)} ", []
    for w in SPELLINGS:
        while (i := s.find(f" {w} ")) != -1:
            hits.append((i, w))
            s = s[:i + 1] + " " * len(w) + s[i + 1 + len(w):]   # a word is used once
    out = []
    for _, w in sorted(hits):
        if catalog.NOTE_CANON[w] not in [catalog.NOTE_CANON[x] for x in out]:
            out.append(w)
    return out[:20]


def tier_of(label):
    return next((t for t, rx in LABELS.items() if re.fullmatch(rx, label.lower())), None)


def label_notes(ls):
    """{tier: [notes]} from labelled lists: "Top: Lavender, Pear" on one line, or the label on its own line and the
    notes on the next (comma separated), or one note per line (then only known notes, so "Add to cart" stays out).
    The first list of each tier counts (later ones are other products)."""
    found = {}
    ls = ls[:next((i for i, l in enumerate(ls) if OTHERS.match(l)), len(ls))]
    for i, l in enumerate(ls):
        m = LABEL.match(l) if len(l) <= 200 else None
        if not m:
            continue
        g = m.group(1) or m.group(2)
        tier = tier_of(g) or ("top" if g.lower().startswith("t") else "heart" if g.lower().startswith("c") else "base")
        if tier in found:
            continue
        rest = (m.group(3) or "").strip()
        if rest:
            notes = cn_split(rest)
        else:
            nxt = ls[i + 1] if i + 1 < len(ls) else ""
            if "," in nxt and not LABEL.match(nxt):
                notes = cn_split(nxt)
            else:
                notes = []
                for x in ls[i + 1:i + 9]:
                    if LABEL.match(x) or len(x) > 40:
                        break
                    if catalog.note_key(x) in catalog.NOTE_EN:   # armaf.com's "Nutty Notes" is skipped, not the end
                        notes.append(x)
        if notes and not any(len(n.split()) > 4 for n in notes):
            found[tier] = notes
    return found


def cn_split(s):
    return [n for n in (x.strip(" .") for x in re.split(r"\s*(?:,|;|\s&\s|\sand\s)\s*", s)) if 2 <= len(n) <= 40][:15]


def product_ld(page):
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        for x in d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []:
            if isinstance(x, dict) and x.get("@type") in ("Product", "ProductGroup"):
                return x
    # Without ld+json (arianagrandefragrances.com): the Open Graph tags say "product" and give its name.
    og = dict(re.findall(r'<meta[^>]+property="og:(type|title|description)"[^>]+content="([^"]*)"', page))
    return {"name": og.get("title"), "description": og.get("description")} if og.get("type") == "product" else None


def parse_page(page, item, ambiguous):
    """(facts, why): the facts to send for this perfume, or None and the reason the page isn't used."""
    ld = product_ld(page)
    if not ld:
        return None, "not a product page"
    # Without the site's tail: "… Intense 50ml - Women | Burberry® Official".
    name = re.split(r"\s+[|–]\s+", html.unescape(str(ld.get("name") or "")))[0]
    name = re.sub(r"\s+-\s+(?:women|men|unisex|for (?:him|her))\b.*$", "", name, flags=re.I)
    if key(name, item["brand"]) != key(item["name"], item["brand"]):
        return None, f"other perfume: {name}"
    conc = conc_of(name) or conc_of(ld.get("description"))
    if conc and conc != item["conc"]:
        return None, f"other concentration: {conc}"
    if not conc and ambiguous:
        return None, "concentration unknown"
    notes = {"top": [], "heart": [], "base": [], "mentioned": []}
    notes.update(label_notes(lines(page)))
    if not any(notes.values()):
        notes["mentioned"] = known_in(cn.text(html.unescape(str(ld.get("description") or ""))))
    if not any(notes.values()):
        return None, "no notes"
    return {"shop": None, "perfumeId": None, "brand": item["brand"], "name": item["name"], "conc": item["conc"],
            "gender": None, "sizes": [], "gtins": [], "notes": notes, "families": [], "lang": "en", "year": None}, "ok"


def product_urls(site):
    """The product addresses in the site's sitemaps (product sitemaps first)."""
    robots = site._get(site.site + "/robots.txt", check=False)
    queue = re.findall(r"(?im)^sitemap:\s*(\S+)", robots) or [site.site + "/sitemap.xml"]
    urls, n = [], 0
    while queue and n < MAX_SITEMAPS:
        body, n = site._get(queue.pop(0)), n + 1
        locs = [html.unescape(u) for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)]
        if "<sitemapindex" in body:
            locs.sort(key=lambda u: not re.search(r"product", u, re.I))
            queue = locs + queue
        else:
            urls += locs
    return urls


def candidates(urls, item):
    """At most 2 addresses whose last part holds every word of the name, fewest other words first."""
    words = key(item["name"], item["brand"]).split()
    out = []
    for u in urls:
        slug = [w for w in re.split(r"[^a-z0-9]+", u.rstrip("/").rsplit("/", 1)[-1].lower()) if w]
        if words and all(w in slug for w in words):
            out.append((len(slug) - len(words), u))
    return [u for _, u in sorted(out)][:cn.CANDIDATES]


def run(max_perfumes=cn.MAX_PERFUMES, dry=False, sites=None, today=None, log=print):
    import sqlite3
    today = today or datetime.date.today()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    con = sqlite3.connect(f"file:{cn.DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    brand, _ = missing.todo(con)
    concs = {}
    for r in con.execute("SELECT brand, name, conc FROM catalog"):
        concs.setdefault((catalog.brand_key(r["brand"]), key(r["name"], r["brand"])), set()).add(r["conc"])
    con.close()

    def due(it):
        s = state.get(it["id"])
        return not s or (s["result"] != "sent" and (today - datetime.date.fromisoformat(s["day"])).days >= cn.RETRY_DAYS)
    todo = {}
    for it in brand:
        dom = next((d for d in it["sites"] if d in SITES), None)
        if dom and it["conc"] and due(it) and sum(map(len, todo.values())) < max_perfumes:
            todo.setdefault(dom, []).append(it)
    counts, stopped = {}, []
    for dom, items in todo.items():
        try:
            site = (sites or {}).get(dom) or cn.Site(SITES[dom], lang="en")
            urls = product_urls(site)
            for it in items:
                result = "not found"
                amb = len(concs.get((catalog.brand_key(it["brand"]), key(it["name"], it["brand"])), ())) > 1
                for url in candidates(urls, it):
                    facts, why = parse_page(site.product(url), it, amb)
                    log(f"  {dom} {it['brand']} {it['name']} ({it['conc']}): {url} -> {why}"
                        + (f" {json.dumps({k: v for k, v in facts['notes'].items() if v}, ensure_ascii=False)}" if facts else ""))
                    if not facts:
                        result = why.split(":")[0]
                        continue
                    status = 201 if dry else cn.send({**facts, "shop": dom})
                    if status == 429:
                        raise cn.Blocked("our own API's daily limit")
                    result = "sent" if status == 201 else f"API {status}"
                    break
                counts[result] = counts.get(result, 0) + 1
                state[it["id"]] = {"day": today.isoformat(), "result": result}
        except cn.Blocked as e:
            stopped.append(f"{dom}: {e}")
            if "our own API" in str(e):
                break
    if not dry:
        with open(STATE + ".tmp", "w") as f:
            json.dump(state, f)
        os.replace(STATE + ".tmp", STATE)
    line = "brands: " + ", ".join(f"{v} {k}" for k, v in counts.items()) + f" ({sum(map(len, todo.values()))} to try)"
    return line + (f"; stopped: {'; '.join(stopped)}" if stopped else "")


if __name__ == "__main__":
    args = sys.argv[1:]
    n = int(args[args.index("--max") + 1]) if "--max" in args else cn.MAX_PERFUMES
    print(run(max_perfumes=n, dry="--dry-run" in args), flush=True)
