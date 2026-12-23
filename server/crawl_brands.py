"""Reads the notes of perfumes we're missing from the brand's own site (agreed with Tygo 2026-12-08), for the brand
sites that put the notes in the page itself (tested 2026-12-08), and sends them to the API the way the extension does:
POST /facts with the brand's domain as the shop, so they count as the brand's notes.

Safe on purpose, because brand notes are confirmed straight away:
- only a page that is one product (its ld+json says Product), whose name gives the same perfume key as ours, and whose
  concentration is ours (or, when the page doesn't say, we know only one concentration of that name);
- notes only from labelled lists ("Top Notes" + the notes), else the known note words in the product description;
- viktor-rolf.com and tomfordbeauty.com are left out: their pages describe a whole line (Spicebomb, Night Vision …).
Also a few shops that allow bots and list notes in the page (SHOPS, agreed 2026-12-08): the same reading, plus the
page's brand must be ours; their notes count as one shop each, like the extension's.
Polite like crawl_notino.py (robots.txt, its user agent, DELAY between requests, a site stops at its first refusal).
Runs on the host:  python3 crawl_brands.py [--dry-run] [--max N]
"""
import datetime
import html
import json
import os
import re
import sys
import urllib.parse

import accords
import catalog
import crawl_notino as cn
import missing

STATE = os.path.join(os.path.dirname(cn.DB), "crawl_brands.json")
SEEDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed_perfumes.txt")
SITES = {"lattafa-usa.com": "https://www.lattafa-usa.com", "arianagrandefragrances.com": "https://arianagrandefragrances.com",
         "armaf.com": "https://armaf.com", "swissarabian.com": "https://swissarabian.com",
         "burberry.com": "https://row.burberry.com"}
# Shops that put the notes in the product page (tested 2026-12-08). Each counts as one shop: a note still needs a
# second shop or the brand. skins.nl lists notes without a layer ("listed", 2026-12-09). Not parfumcity.nl (its notes are Fragrantica's text) nor any notino.* (notino.nl blocks us).
SHOPS = {"escentual.com": "https://escentual.com", "perfumania.com": "https://perfumania.com",
         "mecca.com": "https://www.mecca.com", "lyko.com": "https://lyko.com",
         "ausliebezumduft.de": "https://www.ausliebezumduft.de", "skins.nl": "https://www.skins.nl",
         # 2026-12-15, from a look at 70 shops (about 25 refuse bots). Not decantx, fragranceoutlet, scentsplit,
         # fragrancelord or luxuryperfume: their lists are Fragrantica's, so two of them would "confirm" one source.
         "parfumcenter.nl": "https://www.parfumcenter.nl", "kicks.se": "https://www.kicks.se"}   # not lookfantastic.nl: its sitemap led to category pages only
# Shops whose product addresses always name the brand ("/products/chanel-bleu-de-chanel-…", "/l-objet/bois-sauvage-…"):
# there an address without our brand is another house's perfume (2026-12-09 night: ausliebezumduft.de opened 34 pages
# of other houses, "Bleu Abysse" for Bleu de Chanel). Not perfumania.com: "/products/ari-gift-set".
BRAND_IN_URL = set(SHOPS) - {"perfumania.com"}
# Help, blog, info and category pages (kicks.se "/serie/", parfumcenter.nl "/parfum/parfum-heren/"), and pictures, are never a product (skins.nl "/faq/…-in-one-of-your-boutiques" for ck one).
NOT_PRODUCT = re.compile(r"/(?:faq|blogs?|help|service|klantenservice|pages|news|magazine|serie|grupp|parfum-(?:heren|dames))/|\.(?:jpe?g|png|webp|gif|pdf)$", re.I)
MAX_SITEMAPS = 10
MAX_PAGES = 40   # product pages opened per site per night
# Also Scandinavian ("Top:", "Hjerte:", "Bundnoter"), Dutch ("Hartnoten") and German ("Kopfnote").
LABELS = {"top": r"top|topp|head|kopf", "heart": r"heart|middle|mid|hjerte|hjärta?|hart|herz", "base": r"base|bas|basis|bund"}
# "Top Notes", "Base Note:", "Mid: Coconut, Praline": a label alone on its line, or with a colon before the notes
# (so "Top Handle Bags" in burberry.com's menu is no label). The third group is a list without a layer (skins.nl
# "Geurnoten"; the same words as content.js's "listed" label), sent as "listed".
LABEL = re.compile(r"^(?:(top|topp|head|kopf|heart|middle|mid|hjerte|hjärta?|hart|herz|base|bas|basis|bund)(?:\s*(?:notes?|noten|noter))?|notes?\s+de\s+(t[eê]te|c(?:oe|œ)ur|fond)|"
                   r"(fragrance notes|scent notes|key notes|main notes|geur ?noten|duft ?noten|notes olfactives|notas olfativas|"
                   r"note olfattive|nuty zapachowe|doftnoter|duftnoter|tuoksunuotit))\s*(?:$|[:：]\s*(.*)$)", re.I)
# Where the product ends and other products start: their notes are not this perfume's.
OTHERS = re.compile(r"^(?:you may also like|more by|related products|recommended|customers also|complete the look|"
                    r"frequently bought|recently viewed)", re.I)
CONC_WORDS = [(r"extrait(?: de parfum)?", "extrait"), (r"eau de parfum|\bedp\b", "edp"), (r"eau de toilette|\bedt\b", "edt"),
              (r"eau de cologne|\bedc\b", "edc"), (r"\bparfum\b", "parfum")]
SIZE = re.compile(r"\b\d+(?:[.,]\d+)?\s?(?:ml\b|(?:fl\.?\s?)?oz\b\.?)", re.I)
GENDERS = {"homme": "m", "femme": "f"}   # the words catalog.name_key writes for men and women
# Address words that say nothing about which perfume it is, and products that aren't the bottle itself.
PLAIN_WORDS = set("eau de du parfum toilette cologne edp edt edc perfume spray for by p ml oz fl men man mens women woman womens unisex".split())
NOT_BOTTLE = set("gift set coffret kit refill travel giftset sample body lotion shower gel deodorant stick balm aftershave cream soap "
                 "oil wash lipstick bodylotion mist".split())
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


def name_parts(name, brand):
    """(the words that make the name, the gender it says): "Fierce Cologne for Men by Abercrombie & Fitch" ->
    (["fierce"], "m"). In any order: "Myrrh & Tonka Intense" is "Intense Myrrh & Tonka"."""
    words = key(name, brand).split()
    said = {GENDERS[w] for w in words if w in GENDERS}
    return sorted(w for w in words if w not in GENDERS and w not in ("by", "unisex")), said.pop() if len(said) == 1 else None


def not_same(name, item, url=""):
    """Why a page's product isn't this perfume, or None when it is."""
    (words, said), (ours, our) = name_parts(name, item["brand"]), name_parts(item["name"], item["brand"])
    if words != ours:   # "Fierce Cologne", "Oud Wood Perfume": American for men's and women's perfume
        words = [w for w in words if w not in ("cologne", "perfume")]
    if words != ours or (our and not said):   # "Armani Code" isn't "Armani Code Homme"
        return f"other perfume: {name}"
    said = said or name_parts(re.sub(r"\b(wom[ae]n|m[ae]n)s\b", r"\1", urllib.parse.urlsplit(url).path.replace("-", " ")), item["brand"])[1]
    if said and said != (our or item.get("gender")):
        return f"other gender: {name}"   # also when we don't know ours: Eros for women isn't Eros


def lines(page):
    """The page as text lines, one per block element, without scripts, styles and the site's menus."""
    page = re.sub(r"(?is)<(script|style|noscript|template|nav|header|footer)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)</a>\s*(?=<a\b)", ", ", page)   # notes as links side by side (ausliebezumduft.de) are a list
    page = re.sub(r"(?i)</?(?:p|div|li|dt|dd|tr|td|th|h[1-6]|br|section|article|ul|ol|table|summary|details)\b[^>]*>", "\0", page)
    # Other tags go before splitting: their attributes can run over several lines (ausliebezumduft.de).
    return [t for t in (cn.text(x) for x in re.sub(r"<[^>]+>", " ", page).split("\0")) if t]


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
        tier = "listed" if m.group(3) else tier_of(g) or ("top" if g.lower().startswith("t") else "heart" if g.lower().startswith("c") else "base")
        if tier in found:
            continue
        rest = (m.group(4) or "").strip()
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
                        notes.append(x.strip(" ."))
        if notes and not any(len(n.split()) > 4 for n in notes):
            found[tier] = notes
    return found


def cn_split(s):
    return [n for n in (x.strip(" .") for x in re.split(r"\s*(?:[,;](?:\s*(?:and|en|och|und)\s)?|\s(?:&|and|en|och|und)\s)\s*", s, flags=re.I)) if 2 <= len(n) <= 40][:15]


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


def same_brand(ld, name, item):
    """A shop sells every house: the page's brand (ld+json) is ours, or our brand's words are in the product name."""
    b = ld.get("brand")
    b = b.get("name") if isinstance(b, dict) else b
    bk = catalog.brand_key(item["brand"])
    if b and catalog.brand_key(str(b)) == bk:
        return True
    words = set(catalog.plain(name).split())
    return any(set(w.split()) <= words for w in [bk] + [a for a, k in catalog.BRAND_ALIASES.items() if k == bk])


def parse_page(page, item, ambiguous, url="", shop=False):
    """(facts, why): the facts to send for this perfume, or None and the reason the page isn't used."""
    ld = product_ld(page)
    if not ld:
        return None, "not a product page"
    # Without the site's tail: "… Intense 50ml - Women | Burberry® Official".
    name = re.split(r"\s+[|–]\s+", html.unescape(str(ld.get("name") or "")))[0]
    name = re.sub(r"\s+-\s+(?:women|men|unisex|for (?:him|her))\b.*$", "", name, flags=re.I)
    if shop and not same_brand(ld, name, item):
        return None, f"other brand: {name}"
    if why := not_same(name, item, url):
        return None, why
    # A bare "Cologne" is an eau de cologne: "Dior Homme Cologne" isn't Dior Homme.
    conc = conc_of(name) or conc_of(url.replace("-", " ")) or ("edc" if re.search(r"\bcologne\b", name, re.I) else conc_of(ld.get("description")))
    if conc and conc != item["conc"]:
        return None, f"other concentration: {conc}"
    if not conc and ambiguous:
        return None, "concentration unknown"
    notes = {"top": [], "heart": [], "base": [], "mentioned": []}
    props = ld.get("additionalProperty")   # some shops keep the layers there
    props = [f"{p.get('name')}: {p.get('value')}" for p in props if isinstance(p, dict)] if isinstance(props, list) else []
    notes.update(label_notes(props + lines(page)))
    if notes["top"] or notes["heart"] or notes["base"]:
        notes.pop("listed", None)   # "Key Notes" next to the layers repeat them, with scent families
    if not any(notes.values()) and not shop:   # the server only takes notes without a layer from a brand's own site
        notes["mentioned"] = known_in(cn.text(html.unescape(str(ld.get("description") or ""))))
    if not any(notes.values()):
        return None, "no notes"
    lang = re.search(r'<html[^>]*\blang="([a-zA-Z]{2})', page)
    return {"shop": None, "perfumeId": None, "brand": item["brand"], "name": item["name"], "conc": item["conc"],
            "gender": None, "sizes": [], "gtins": [], "notes": notes, "families": [],
            "lang": lang.group(1).lower() if lang else "en", "year": None}, "ok"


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


def candidates(urls, item, brand_in_url=False):
    """At most 2 addresses whose name part holds every word of the name, fewest other words first. Each product once
    (shops list it per language: /de/, /en/, /fr/), never help or blog pages or pictures, and with brand_in_url only
    addresses that name our brand (or another name of it: yves-saint-laurent for YSL, lobjet for L'Objet)."""
    words = key(item["name"], item["brand"]).split()
    bk = catalog.brand_key(item["brand"])
    forms = [bk] + [a for a, k in catalog.BRAND_ALIASES.items() if k == bk]
    out = []
    for u in urls:
        path = urllib.parse.urlsplit(u).path.lower()
        if NOT_PRODUCT.search(path):
            continue
        # The name part: the last part with letters (skins.nl ends in a number: "…/bois-sauvage-eau-de-parfum/147947/").
        name_part = next((x for x in reversed(path.split("/")) if re.search(r"[a-z]", x)), "")
        slug = [w for w in re.split(r"[^a-z0-9]+", name_part) if w]
        if not (words and all(w in slug for w in words)):
            continue
        if brand_in_url:
            pw = set(re.split(r"[^a-z0-9]+", path))
            if not any(set(f.split()) <= pw or f.replace(" ", "") in pw for f in forms):
                continue
        # A gift set, refill or body lotion only after the bottle itself (perfumania.com "eros-gift-set"), and the right
        # concentration first.
        conc = conc_of(" ".join(slug))
        rest = [w for w in slug if w not in words and w not in PLAIN_WORDS and not w.isdigit()]
        out.append((bool(NOT_BOTTLE & set(rest)), bool(conc and item.get("conc") and conc != item["conc"]), len(rest), len(slug), u, name_part))
    seen, found = set(), []
    for *_, u, name_part in sorted(out):
        if name_part not in seen:
            seen.add(name_part)
            found.append(u)
    return found[:cn.CANDIDATES]


def seeds(concs, path=SEEDS):
    """Well-known perfumes the catalog doesn't have yet (seed_perfumes.txt), as items like missing.todo's. Without them
    a perfume only came in once someone opened it in a shop: Creed Aventus was missing until 2026-12-23."""
    own, out = missing.brand_sites(), []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            brand, name, conc, gender = line.strip().split("|")
            k = (catalog.brand_key(brand), key(name, brand))
            if conc not in concs.get(k, ()):
                out.append({"id": f"seed {k[0]}|{k[1]}|{conc}", "brand": brand, "name": name, "conc": conc,
                            "gender": gender, "seen": [], "sites": own.get(k[0], [])})
    for it in out:   # after the check above: two concentrations of one name in the list are told apart too
        concs.setdefault((catalog.brand_key(it["brand"]), key(it["name"], it["brand"])), set()).add(it["conc"])
    return out


def run(max_perfumes=cn.MAX_PERFUMES, dry=False, sites=None, today=None, log=print, seed_file=SEEDS):
    import sqlite3
    today = today or datetime.date.today()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    con = sqlite3.connect(f"file:{cn.DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    brand, shops = missing.todo(con)
    concs, genders = {}, {}
    for r in con.execute("SELECT id, brand, name, conc, gender FROM catalog"):
        genders[r["id"]] = r["gender"]
        concs.setdefault((catalog.brand_key(r["brand"]), key(r["name"], r["brand"])), set()).add(r["conc"])
    con.close()
    for it in brand + shops:
        it["gender"] = genders.get(it["id"])
    new = seeds(concs, seed_file)
    brand, shops = brand + [it for it in new if it["sites"]], [it for it in new if not it["sites"]] + shops

    def due(sk):
        s = state.get(sk)
        return not s or (s["result"] != "sent" and (today - datetime.date.fromisoformat(s["day"])).days >= cn.RETRY_DAYS)
    todo = {}   # {site: [(state key, item)]}; brand sites by the perfume's id (as before), shops by "shop id"
    for it in brand:
        dom = next((d for d in it["sites"] if d in SITES), None)
        if dom and it["conc"] and due(it["id"]) and len(todo.get(dom, [])) < max_perfumes:
            todo.setdefault(dom, []).append((it["id"], it))
    for dom in SHOPS:
        for it in brand + shops:
            sk = f"{dom} {it['id']}"
            if it["conc"] and dom not in it["seen"] and due(sk) and len(todo.get(dom, [])) < max_perfumes:
                todo.setdefault(dom, []).append((sk, it))
    counts, stopped = {}, []
    for dom, items in todo.items():
        shop, pages = dom in SHOPS, 0
        try:
            site = (sites or {}).get(dom) or cn.Site(SHOPS.get(dom) or SITES[dom], lang="en")
            urls = product_urls(site)
            for sk, it in items:
                result = "not found"
                amb = len(concs.get((catalog.brand_key(it["brand"]), key(it["name"], it["brand"])), ())) > 1
                for url in candidates(urls, it, dom in BRAND_IN_URL):
                    if pages >= MAX_PAGES:
                        break
                    pages += 1
                    facts, why = parse_page(site.product(url), it, amb, url, shop)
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
                if pages >= MAX_PAGES and result == "not found":
                    break   # the night's page budget for this site is used: the rest stays due
                counts[result] = counts.get(result, 0) + 1
                state[sk] = {"day": today.isoformat(), "result": result}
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
