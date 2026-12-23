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
Since 2026-12-23 it also finds perfumes the catalog doesn't have (discover): sold by at least two of the SHOPS.
Runs on the host:  python3 crawl_brands.py [--dry-run]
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
import obf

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
MAX_PAGES = 100   # product pages opened per site per night (17 minutes at one per 10 seconds)
FOLDERS = {"products", "collections", "parfum", "parfums", "perfume", "perfumes", "fragrance", "fragrances", "doft", "dam", "herr"}   # address parts that are no house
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
PLAIN_WORDS = set("eau de du parfum toilette cologne edp edt edc perfume spray for by p ml oz fl men man mens women woman womens unisex refillable navulbaar".split())
NOT_BOTTLE = set("gift set coffret kit refill travel giftset sample body lotion shower gel deodorant stick balm aftershave cream soap "
                 "oil wash lipstick bodylotion mist candle hand hair mascara deo deostick soap duo mini miniature".split())
# Known note spellings for running text, longest first; fragrance families ("woody", "fresh") and everyday words are not notes.
SPELLINGS = sorted((v for v, c in catalog.NOTE_CANON.items() if c not in accords.FAMILIES and v not in catalog.PROSE_NOISE
                    and v not in ("ice", "iced", "eis", "ijs", "cotton", "currant", "bourbon")),   # a note in a list, not in a story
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


def without_house(name, brand):
    """The name without a house whose words the key keeps: "Parfums de Marly - Valaya" -> "Valaya"."""
    name = re.sub(r"(?i)\bkurkdjian paris\b", "Kurkdjian", name)   # "Yves Saint Laurent Paris" is a perfume
    house = catalog.plain(brand)
    if set(house.split()) <= catalog.brand_words(catalog.brand_key(brand)):
        return name
    words = name.split()
    for i in range(len(words)):
        for n in range(len(house.split()), len(house.split()) + 2):   # "&" and "-" are words here, not in plain()
            if catalog.plain(" ".join(words[i:i + n])) == house and len(words) > n:
                return " ".join(words[:i] + words[i + n:]).strip(" -–")
    return name


def glue(words, house=()):
    """"infusion d iris" and "infusion diris" are one name in addresses, "angel s" and "angels" too; "terre d hermes" is
    "terre"."""
    s = re.sub(r"\b([dl]) (?=[a-z]{2})", r"\1", re.sub(r"(?<=[a-z]{2}) s\b", "s", " ".join(words)))
    return [w for w in s.split() if w not in ("d", "l") and not (w[0] in "dl" and w[1:] in house)]


def name_parts(name, brand):
    """(the words that make the name, the gender it says): "Fierce Cologne for Men by Abercrombie & Fitch" ->
    (["fierce"], "m"). In any order: "Myrrh & Tonka Intense" is "Intense Myrrh & Tonka"."""
    words = glue(key(without_house(name, brand), brand).split(), catalog.brand_words(catalog.brand_key(brand)))
    said = {GENDERS[w] for w in words if w in GENDERS}
    return sorted(w for w in words if w not in GENDERS and w not in ("by", "unisex", "refillable", "navulbaar")), said.pop() if len(said) == 1 else None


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
        if tier == "listed":   # skins.nl also puts "Sprankelend" (sparkling) there
            notes = [n for n in notes if catalog.note_key(n) in catalog.NOTE_EN]
        if notes and not any(len(n.split()) > 4 for n in notes):
            found[tier] = notes
    return found


def cn_split(s):
    return [n for n in (x.strip(" .") for x in re.split(r"\s*(?:[,;](?:\s*(?:and|en|och|og|und)\s)?|\s(?:&|and|en|och|og|und)\s)\s*", s, flags=re.I)) if 2 <= len(n) <= 40][:15]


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


def page_name(name, brand):
    """A shop's product name without the house, size, concentration and "spray for women": "Byredo Mojave Ghost Eau de
    Parfum Spray 100ml" -> "Mojave Ghost". For perfumes we don't have yet; the others keep our name."""
    for rx in [SIZE.pattern] + [rx for rx, _ in CONC_WORDS] + [r"\b(?:refillable |natural )?spray\b", r"\brefillable\b", r"\bfor (?:wom[ae]n|m[ae]n)\b", r"\([^)]*\)"]:
        name = re.sub(r"(?<!\ble )(?:" + rx + ")", " ", name, flags=re.I)   # "Libre Le Parfum" is its name
    words = name.split()
    for form in sorted(brand_forms(catalog.brand_key(brand)) + [catalog.plain(brand)], key=len, reverse=True):
        for n in range(len(words) - 1, 0, -1):
            if catalog.plain(" ".join(words[:n])) == form:
                words = words[n:]
                break
            if catalog.plain(" ".join(words[-n:])) == "by " + form:
                words = words[:-n]
                break
    return " ".join(words).strip(" -–|,.")


def gtins_of(ld):
    """The barcodes of the product itself (they bring its bottle photo and let the extension find it)."""
    offers = ld.get("offers")
    out = {re.sub(r"^0(?=\d{13}$)", "", str(v)) for d in [ld] + (offers if isinstance(offers, list) else [offers]) if isinstance(d, dict)
           for k, v in d.items() if k.startswith("gtin")}
    return sorted(g for g in out if re.fullmatch(r"\d{12,13}", g) and obf.gtin_ok(g))[:8]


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
    brand, ours, gender = item["brand"], item["name"], None
    if item.get("new"):   # the shop's spelling: ours is only the words of an address
        b = ld.get("brand")
        b = b.get("name") if isinstance(b, dict) else b
        brand = str(b) if b and catalog.brand_key(str(b)) == catalog.brand_key(brand) else brand.title() if brand.islower() else brand
        ours, gender = page_name(name, brand), name_parts(name, brand)[1]
        if not ours:
            return None, "no name"
    ml = re.search(r"\b(\d{1,3})\s?ml\b", name, re.I)
    return {"shop": None, "perfumeId": None, "brand": brand, "name": ours, "conc": item["conc"],
            "gender": gender, "sizes": [int(ml.group(1))] if ml else [], "gtins": gtins_of(ld), "notes": notes, "families": [],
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


def index(urls):
    """The product addresses of one shop by the words in their name part: {"all": [(address, words of the whole path,
    words of the name part, name part)], "by": {word: places in "all"}}. Built once per night: a shop lists up to 85,000
    addresses and hundreds of perfumes are looked up in them. A product listed per language (/de/, /en/) counts once."""
    pages = {}
    for u in urls:
        path = urllib.parse.urlsplit(u).path.lower()
        if NOT_PRODUCT.search(path) or re.match(r"/(?:c|collections)/[^/]+/?$", path) or "skins.nl/" in u and not re.search(r"/\d+/$", path):   # there a line's page has no number
            continue
        # The name part: the last part with letters (skins.nl ends in a number: "…/bois-sauvage-eau-de-parfum/147947/").
        parts = [x for x in path.split("/") if re.search(r"[a-z]", x)]
        if parts and (tuple(parts[-2:]) not in pages or u < pages[tuple(parts[-2:])][0]):
            pages[tuple(parts[-2:])] = (u, path, re.sub(r"\.html?$", "", parts[-1]))
    out = {"all": [], "by": {}}
    for u, path, name_part in pages.values():
        slug = [w for w in re.split(r"[^a-z0-9]+", name_part) if w]
        slug = glue(slug)
        for w in set(slug):
            out["by"].setdefault(w, []).append(len(out["all"]))
        out["all"].append((u, path, slug, name_part))
    return out


def brand_forms(bk):
    """A house as shops write it in an address: "ysl", "yves saint laurent"."""
    return [bk] + [a for a, k in catalog.BRAND_ALIASES.items() if k == bk]


def candidates(idx, item, brand_in_url=False):
    """At most 2 addresses whose name part holds every word of the name, fewest other words first. Each product once,
    never help or blog pages or pictures (index), and with brand_in_url only addresses that name our brand (or another
    name of it: yves-saint-laurent for YSL, lobjet for L'Objet)."""
    words, our = name_parts(item["name"], item["brand"])
    forms = brand_forms(catalog.brand_key(item["brand"]))
    out = []
    # "Burberry Her", "Dior Homme": nothing but the house and who it's for.
    gendered = {"m": catalog.MALE_WORDS, "f": catalog.FEMALE_WORDS}.get(our, ()) if not words else ()
    for i in (sorted({i for w in gendered for i in idx["by"].get(w, [])}) if gendered else
              min((idx["by"].get(w, []) for w in words), key=len, default=[])):
        u, path, slug, name_part = idx["all"][i]
        if not all(w in slug for w in words):
            continue
        if brand_in_url:
            pw = set(re.split(r"[^a-z0-9]+", path))
            if not any(set(f.split()) <= pw or f.replace(" ", "") in pw for f in forms):
                continue
        # A gift set, candle or body lotion, or another concentration, isn't opened.
        conc = conc_of(" ".join(slug))
        if NOT_BOTTLE & set(slug) - set(words) or conc and item.get("conc") and conc != item["conc"]:
            continue
        said = {g for g, ws in (("m", catalog.MALE_WORDS), ("f", catalog.FEMALE_WORDS)) if ws & set(slug)}
        if (our or item.get("gender")) in ("m", "f") and said and (our or item["gender"]) not in said:
            continue
        house = {x for f in forms + [catalog.plain(item["brand"])] for w in f.split() for x in (w, "d" + w, "l" + w)}
        rest = [w for w in slug if w not in words and w not in PLAIN_WORDS | catalog.MALE_WORDS | catalog.FEMALE_WORDS
                and w not in house and not re.fullmatch(r"\d+(?:ml)?", w)]
        if rest and not words:
            continue
        out.append((len(rest), bool(our and not said), not conc, len(slug), u, " ".join(w for w in slug if not re.fullmatch(r"\d+(?:ml)?|ml", w))))
    seen, found = set(), []
    for n, *_, u, same in sorted(out):   # words left over are another perfume ("delina-exclusif"); sizes are one page
        if same not in seen and n == min(out)[0]:
            seen.add(same)
            found.append(u)
    return found[:cn.CANDIDATES]


def discover(shops, concs, brands):
    """Perfumes the catalog doesn't have that at least two of the shops sell (a note needs two sources), the ones most
    shops sell first, as items like missing.todo's. Read from the addresses alone: "/byredo/mojave-ghost-eau-de-parfum"
    and "/products/byredo-mojave-ghost-edp-100ml" are one perfume. shops: {domain: index}; brands: {brand key: name}."""
    forms, brands = {}, dict(brands)
    for bk in list(brands):
        for f in brand_forms(bk) + [catalog.plain(brands[bk])]:
            forms[tuple(f.split())] = forms[(f.replace(" ", ""),)] = bk
    for idx in shops.values():   # houses we don't have: a shop's folder ("/en/amouage/…") that names a house
        for _, path, slug, _ in idx["all"]:
            parts = [x for x in path.split("/") if re.search(r"[a-z]", x)]
            if len(parts) > 1 and conc_of(" ".join(slug)) and re.fullmatch(r"[a-z0-9-]{4,40}", parts[-2]) and parts[-2] not in FOLDERS:
                bk = forms.setdefault(tuple(parts[-2].split("-")), catalog.brand_key(parts[-2].replace("-", " ")))
                brands.setdefault(bk, parts[-2].replace("-", " "))
    found = {}
    for dom, idx in shops.items():
        for _, path, slug, _ in idx["all"]:
            conc = conc_of(" ".join(slug))
            if not conc or NOT_BOTTLE & set(slug):
                continue
            parts = [tuple(x.split("-")) for x in path.split("/") if x]
            by = slug.index("by") + 1 if "by" in slug else 0
            bk = next((forms[p] for p in parts[:-1] if p in forms), None) or next(
                (forms[t] for i in {0, by} for n in range(5, 0, -1) if (t := tuple(slug[i:i + n])) in forms), None)
            if not bk:
                continue
            # Without mecca.com's "V 048306", "3 4 oz" and lyko.com's "edp w".
            words, said = name_parts(re.sub(r" [vi] \d{6}$| \d+ \d+ (?=(?:fl )?oz)|(?<= ed[pt]) [wum]\b", " ", " ".join(slug)), brands[bk])
            words = tuple(w for w in words if w not in PLAIN_WORDS)
            if words and conc not in concs.get((bk, words), ()):
                x = found.setdefault((bk, words, conc), {"shops": set(), "said": set()})
                x["shops"].add(dom)
                x["said"] |= {said} - {None}
    out = [{"id": f"new {bk}|{' '.join(words)}|{conc}", "brand": brands[bk], "name": " ".join(words), "conc": conc,
            "gender": next(iter(x["said"]), None), "seen": [], "sites": [], "shops": x["shops"], "new": True}
           for (bk, words, conc), x in found.items()
           if len(x["shops"]) > 1 and len(x["said"]) < 2]   # men's and women's with one name: which is which isn't clear
    return sorted(out, key=lambda x: (-len(x["shops"]), x["id"]))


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


def run(dry=False, sites=None, today=None, log=print, seed_file=SEEDS):
    import sqlite3
    today = today or datetime.date.today()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    con = sqlite3.connect(f"file:{cn.DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    brand, shops = missing.todo(con)
    concs, genders, names, have = {}, {}, {}, {}
    for r in con.execute("SELECT id, brand, name, conc, gender FROM catalog"):
        bk = catalog.brand_key(r["brand"])
        genders[r["id"]], names[bk] = r["gender"], r["brand"]
        concs.setdefault((bk, key(r["name"], r["brand"])), set()).add(r["conc"])
        have.setdefault((bk, tuple(name_parts(r["name"], r["brand"])[0])), set()).add(r["conc"])
    con.close()
    for it in brand + shops:
        it["gender"] = genders.get(it["id"])
    new = seeds(concs, seed_file)
    for it in new:
        bk = catalog.brand_key(it["brand"])
        names.setdefault(bk, it["brand"])
        have.setdefault((bk, tuple(name_parts(it["name"], it["brand"])[0])), set()).add(it["conc"])

    counts, stopped, idx, site = {}, [], {}, {}
    for dom, base in {**SITES, **SHOPS}.items():   # every site's addresses first: discover compares the shops
        try:
            if sites is None or dom in sites:
                site[dom] = sites[dom] if sites else cn.Site(base, lang="en")
                idx[dom] = index(product_urls(site[dom]))
        except cn.Blocked as e:
            stopped.append(f"{dom}: {e}")
    found = discover({d: x for d, x in idx.items() if d in SHOPS}, have, names)
    for it in found:
        concs.setdefault((catalog.brand_key(it["brand"]), key(it["name"], it["brand"])), set()).add(it["conc"])

    def due(sk):
        s = state.get(sk)   # "not found" costs no page: the address list is read every night anyway
        return not s or s["result"] == "not found" or (
            s["result"] != "sent" and (today - datetime.date.fromisoformat(s["day"])).days >= cn.RETRY_DAYS)
    for dom in idx:
        shop, pages = dom in SHOPS, 0
        items = ([(f"{dom} {it['id']}", it) for it in brand + new + shops + found if dom not in it["seen"]] if shop else
                 [(it["id"], it) for it in brand + new if dom in it["sites"]])
        try:
            for sk, it in items:
                if pages >= MAX_PAGES:
                    break   # the night's page budget for this site is used: the rest stays due
                if not it["conc"] or not due(sk):
                    continue
                result = "not found"
                amb = len(concs.get((catalog.brand_key(it["brand"]), key(it["name"], it["brand"])), ())) > 1
                for url in candidates(idx[dom], it, dom in BRAND_IN_URL):
                    pages += 1
                    facts, why = parse_page(site[dom].product(url), it, amb, url, shop)
                    log(f"  {dom} {it['brand']} {it['name']} ({it['conc']}): {url} -> {why}"
                        + (f" {facts['brand']} | {facts['name']} {json.dumps({k: v for k, v in facts['notes'].items() if v}, ensure_ascii=False)}" if facts else ""))
                    if not facts:
                        result = why.split(":")[0]
                        continue
                    status = 201 if dry else cn.send({**facts, "shop": dom})
                    if status == 429:
                        raise cn.Blocked("our own API's daily limit")
                    result = "sent" if status == 201 else f"API {status}"
                    break
                if result != "not found":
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
    line = "brands: " + ", ".join(f"{v} {k}" for k, v in counts.items()) + f" ({len(found)} new perfumes known from two shops)"
    return line + (f"; stopped: {'; '.join(stopped)}" if stopped else "")


if __name__ == "__main__":
    print(run(dry="--dry-run" in sys.argv), flush=True)
