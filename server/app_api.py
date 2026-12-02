"""JSON for the Android app (app/, Capacitor): what the website shows, so only the perfumes the gate published
(gate.py) with their confirmed notes, in English for now. Anonymous like the pages: nothing about the visitor is
stored, and log_request writes only the path, never the query (search words and barcodes are in the query).

  GET /app/home              popular perfumes for the start screen
  GET /app/search?q=         perfumes by brand, name or note
  GET /app/perfume/{id}      one perfume: photo, accords, notes per tier, sizes, lowest prices per size
  GET /app/barcode?gtin=     the perfume with this barcode: {found, id} (id None: known, but no page yet)
  GET /app/match?text=       the perfumes named in text the phone read from a photo of a box or bottle
"""
import difflib
import re

import accords
import catalog
import notephotos
import pages

SITE = "https://fragrancenotes.app"


def _hex(c):
    c = c.lstrip("#")
    return "#" + ("".join(x * 2 for x in c) if len(c) == 3 else c)


def _photo(con, p, shown):
    ph = pages.photo(con, p)
    return pages.photo_src(f"/photo/{ph[0]}", shown) if ph else None


def _accords(p):
    return [{"key": a, "name": accords.name(a, "en"), "share": v, "bg": _hex(accords.COLOURS[a][0]),
             "fg": _hex(accords.COLOURS[a][1])} for a, v in pages.shares(accords.main_accords(p))]


def summary(con, p):
    """A perfume in a list: name, photo (or None: the app draws its own bottle) and its three main accords."""
    return {"id": p["id"], "brand": p["brand"], "name": p["name"], "conc": pages.conc_name(p),
            "photo": _photo(con, p, 96), "accords": _accords(p)[:3]}


def home(con):
    idx = pages.index(con)
    return {"count": len(idx["perfumes"]), "perfumes": [summary(con, p) for p in pages.popular(idx)[:30]]}


def search(con, q):
    """As the site's search: perfumes whose brand or name match every word first, then those that match by a note."""
    q = " ".join(str(q or "").split())[:100]
    words = catalog.plain(q).split()
    if not words:
        return {"q": q, "perfumes": []}
    pop = pages.popular(pages.index(con))
    by_name = [p for p in pop if all(f" {w}" in " " + catalog.plain(p["brand"] + " " + p["name"]) for w in words)]
    by_note = [p for p in pop if p not in by_name and pages.matches(p, words, "en")]
    return {"q": q, "perfumes": [summary(con, p) for p in (by_name + by_note)[:40]]}


def perfume(con, pid, prices=None):
    """One published perfume, or None. prices(fragrantica_id) is app.page_prices for the visitor's country."""
    idx = pages.index(con)
    p = idx["byId"].get(pid)
    if not p:
        return None
    t = pages.T["en"]
    tiers = []
    for tier, label, hint in t["tiers"]:
        notes = []
        for n in p["notes"][tier]:
            if not n["confirmed"]:   # as on the site: only notes two shops (or the brand) agree on
                continue
            k = n.get("en")
            ph = notephotos.get(con, k) if k else None
            acc = accords.NOTES.get(k or "")
            notes.append({"key": k, "name": pages.note_name(k) if k else n["name"],
                          "photo": pages.photo_src(ph["url"], 72) if ph else None,
                          "color": _hex(accords.COLOURS[max(acc, key=acc.get)][0]) if acc else None,
                          "hasPage": bool(k and k in idx["notes"])})
        if notes:
            tiers.append({"tier": tier, "label": label, "hint": hint, "notes": notes})
    out = {**summary(con, p), "photo": _photo(con, p, 400), "accords": _accords(p),
           "gender": t["gender"].get(p.get("gender") or "", ""), "sizes": p.get("sizes") or [],
           "tiers": tiers, "url": SITE + pages.perfume_path(p), "prices": None}
    st = prices(p["fragrantica"][0]) if prices and p.get("fragrantica") else None
    if st and st.get("currency"):
        sizes = []
        for s in st.get("sizes") or []:
            lows = s.get("lows") or {}
            if lows:   # the lowest price each shown shop had in 30 days; the cheapest of them
                shop, price = min(lows.items(), key=lambda x: x[1])
                sizes.append({"ml": s["ml"], "price": price, "shop": shop, "shops": len(lows)})
        if sizes:
            out["prices"] = {"currency": st["currency"], "sizes": sizes}
    return out


# Words on a box or bottle that say nothing about which perfume it is.
_FILLER = set("""eau de du des la le les of the for and pour et for men women man woman him her homme femme parfum
perfume profumo toilette cologne spray vaporisateur natural naturel vapo ml fl oz edp edt edc made in france italy
paris london new york""".split())
_CONC = {"parfum", "toilette", "cologne", "intense", "extrait", "elixir", "absolu", "edp", "edt"}


def _close(w, words):
    """w is in the photo's words, or (for longer words) one differs from it by a letter or two: text recognition
    misreads a letter now and then (0 for O, l for I)."""
    if w in words:
        return True
    if len(w) < 5:
        return False
    return any(abs(len(x) - len(w)) <= 2 and difflib.SequenceMatcher(None, w, x).ratio() >= 0.84 for x in words)


def match(con, text):
    """The perfumes whose brand and name are in the text read from a photo of a box or bottle (on the phone, by the
    app), best first: {"perfumes": [...], "sure": bool}. sure: the first is clearly the one (its whole name found)."""
    words = set(catalog.plain(str(text or "")[:3000]).split())
    joined = "".join(sorted(words))
    if not words:
        return {"perfumes": [], "sure": False}
    scored = []
    for p in pages.popular(pages.index(con)):
        name = [w for w in catalog.plain(p["name"]).split() if w not in _FILLER] or catalog.plain(p["name"]).split()
        brand = catalog.plain(p["brand"]).split()
        hit = [w for w in name if _close(w, words) or (len(w) >= 6 and w in joined)]
        if not hit:
            continue
        b = sum(1 for w in brand if _close(w, words)) / len(brand)
        if b == 0 and len(hit) < len(name):   # neither the brand nor the whole name: a word they share by chance
            continue
        # The concentration: the box's (Elixir, Eau de Toilette...) must be this perfume's, or it's a sibling.
        conc = {w for w in catalog.plain(pages.conc_name(p) or "").split() if w in _CONC}
        on_box = (words & _CONC) - {"parfum"} | ({"parfum"} if "parfum" in words and not words & {"toilette", "cologne"} else set())
        own = conc | set(catalog.plain(p["name"]).split())
        other = bool(on_box - own) or bool(conc and on_box and not conc <= words)
        score = 3 * len(hit) / len(name) + 2 * b + 0.3 * len(hit) + (0.5 if conc and conc <= words else 0) - (1 if other else 0)
        scored.append((score, len(hit) == len(name) and b > 0 and not other, p))
    scored.sort(key=lambda x: -x[0])
    top = scored[:6]
    sure = bool(top) and top[0][1] and (len(top) == 1 or top[0][0] - top[1][0] >= 0.5)
    return {"perfumes": [summary(con, p) for _, _, p in top], "sure": sure}


def barcode(con, gtin):
    """{found, id}: the perfume with this barcode. A 12-digit UPC is the same product as its 13-digit EAN with a
    leading 0, so both spellings are tried. Known but without a page: id None, with its brand and name."""
    gtin = str(gtin or "")
    if not re.fullmatch(r"\d{8,14}", gtin):
        return None
    tries = dict.fromkeys([gtin, gtin.lstrip("0"), "0" + gtin, gtin.zfill(13), gtin.zfill(14)])
    for g in tries:
        r = con.execute("SELECT id FROM catalog_gtins WHERE gtin=?", (g,)).fetchone()
        if r:
            pid = r[0]
            if pid in pages.index(con)["byId"]:
                return {"found": True, "id": pid}
            p = catalog.perfume(con, pid)
            return {"found": True, "id": None, "brand": p["brand"] if p else "", "name": p["name"] if p else ""}
    return {"found": False, "id": None}
