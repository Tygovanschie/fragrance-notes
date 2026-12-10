"""What the extension's panel shows about a perfume, added to the anonymous GET /catalog/lookup answer (extension
2.0: the panel no longer reads Fragrantica). Votes from the site, "when to wear" worked out from the accords (an
estimate, the panel says so: the site has too few votes for it), similar perfumes, photos and labels in the panel's
language, and the name key a perfume the database doesn't know yet is filed under (prices and favourites)."""
import json

import accords
import catalog
import notephotos
import pages
import votes

CONCS = ("extrait", "parfum", "edp", "edt", "edc")
WEAR_KEYS = ("winter", "spring", "summer", "fall", "day", "night")
# How much each accord leans toward each season and day or night (judgement, Tygo chose this over votes 2026-12-07).
#                 winter spring summer fall  day  night
WEAR = {
    "citrus":       (0.1, 0.8, 1.0, 0.3, 1.0, 0.2), "fresh":        (0.1, 0.8, 1.0, 0.3, 1.0, 0.2),
    "aquatic":      (0.0, 0.6, 1.0, 0.2, 1.0, 0.2), "green":        (0.1, 1.0, 0.7, 0.4, 1.0, 0.2),
    "fruity":       (0.2, 0.9, 0.9, 0.4, 0.8, 0.4), "floral":       (0.3, 1.0, 0.7, 0.4, 0.8, 0.4),
    "white floral": (0.3, 0.9, 0.8, 0.4, 0.6, 0.6), "aromatic":     (0.4, 0.8, 0.6, 0.6, 0.8, 0.4),
    "fresh spicy":  (0.4, 0.7, 0.6, 0.7, 0.7, 0.5), "powdery":      (0.5, 0.8, 0.3, 0.6, 0.7, 0.5),
    "musky":        (0.5, 0.6, 0.5, 0.6, 0.6, 0.6), "woody":        (0.7, 0.5, 0.4, 0.9, 0.6, 0.6),
    "earthy":       (0.6, 0.4, 0.3, 1.0, 0.6, 0.5), "sweet":        (0.8, 0.5, 0.3, 0.8, 0.4, 0.8),
    "vanilla":      (1.0, 0.3, 0.2, 0.8, 0.3, 0.9), "gourmand":     (1.0, 0.3, 0.1, 0.8, 0.3, 0.9),
    "nutty":        (0.9, 0.3, 0.1, 0.9, 0.4, 0.7), "warm spicy":   (1.0, 0.2, 0.1, 0.9, 0.3, 1.0),
    "amber":        (1.0, 0.2, 0.1, 0.8, 0.2, 1.0), "balsamic":     (1.0, 0.2, 0.1, 0.8, 0.3, 0.9),
    "leather":      (0.9, 0.2, 0.1, 0.9, 0.4, 0.9), "smoky":        (1.0, 0.1, 0.1, 0.9, 0.3, 1.0),
}


WEAR_SHARPEN = 3


def shop_notes(con, q, lang):
    """The notes a shop page lists (GET /catalog/lookup ?top=&heart=&base=&mentioned=, comma separated), as the panel
    shows ours: matched to our known notes where we can (named in the panel's language, with our photo; others as the
    shop wrote them), plus when to wear worked out from them (the caller adds the accords). None without notes."""
    site_lang = lang if lang in pages.T else "en"
    notes = {}
    for tier in ("top", "heart", "base", "mentioned"):
        names = [x.strip()[:60] for x in ",".join(q.get(tier) or []).split(",") if x.strip()][:30]
        out, seen = [], set()
        for name in names:
            k = catalog.note_key(name)
            # One note twice in a layer ("Vanille", "Madagascar vanille") once; two layers stay, that's what the shop says.
            if k and k in seen:
                continue
            seen.add(k)
            en = k if k in catalog.NOTE_EN else None
            ph = notephotos.get(con, en) if en else None
            out.append({"name": name, "key": k, "en": en, "label": pages.note_name(en, site_lang) if en else name,
                        "photo": pages.photo_src(ph["url"], 72) if ph else None, "confirmed": True})
        notes[tier] = out
    if not any(notes.values()):
        return None
    # Notes a brand site only mentions (no layer) count for the accords like heart notes.
    return {"notes": notes, "forAccords": {"top": notes["top"], "heart": notes["heart"] + notes["mentioned"], "base": notes["base"]}}


def wear(p):
    """[{"key": "winter", "n": percent}, …] for winter, spring, summer, fall (adding up to 100) and day, night (100),
    from the perfume's main accords; None when it has too few known notes for accords."""
    acc = pages.shares(accords.main_accords(p))
    if not acc:
        return None
    tot = [sum(share * WEAR.get(a, (0,) * 6)[i] for a, share in acc) for i in range(6)]
    # Every accord adds a little to every season, so the sums sit close together; cubing them lets the season the
    # perfume suits stand out (Tygo: "always really evenly spread").
    tot = [x ** WEAR_SHARPEN for x in tot]
    seasons, time = pages.shares(list(zip(WEAR_KEYS[:4], tot[:4]))), pages.shares(list(zip(WEAR_KEYS[4:], tot[4:])))
    if not seasons or not time:
        return None
    return [{"key": k, "n": n} for k, n in seasons + time]


def name_key(brand, name, conc="", gender=""):
    """The key the catalog would file this perfume under ("brand|name|conc|gender", as catalog_keys), or None."""
    bk = catalog.brand_key(brand or "")
    nk, implied = catalog.gender_tail(catalog.name_key(name or "", bk)) if bk else ("", "")
    if not bk or not nk:
        return None
    return f"{bk}|{nk}|{conc if conc in CONCS else ''}|{gender if gender in ('m', 'f') else implied}"


def _votes(con, pid, t):
    s = votes.summary(con, pid)
    out = {"voters": s["voters"], "rating": {"avg": s["rating"]["avg"], "n": s["rating"]["n"]} if s["rating"]["n"] else None}
    for f, labels in t["scale"].items():
        v = s.get(f)
        if not v or not v["n"]:
            out[f] = None
            continue
        top = max(range(len(v["dist"])), key=lambda i: (v["dist"][i], i))   # ties: the higher step
        out[f] = {"top": labels[top], "rows": [{"label": lab, "n": v["dist"][i]} for i, lab in enumerate(labels)]}
    return out


def enrich(con, p, lang):
    """p (a catalog perfume as catalog.perfume gives it) plus what the panel shows, in `lang` where the site has it."""
    site_lang = lang if lang in pages.T else "en"
    t = pages.T[site_lang]
    idx = pages.index(con)
    pub = idx["byId"].get(p["id"])
    url = lambda q: pages.BASE + pages.P(site_lang, pages.perfume_path(q))
    shot = lambda q, w: (lambda ph: pages.photo_src(f"/photo/{ph[0]}", w) if ph else None)(pages.photo(con, q))
    for tier in p.get("notes", {}).values():
        for n in tier:
            k = n.get("en")
            n["label"] = pages.note_name(k, site_lang) if k else n["name"]
            ph = notephotos.get(con, k) if k else None
            n["photo"] = pages.photo_src(ph["url"], 72) if ph else None
    sims = [idx["byId"][i] for i, *_ in idx.get("similar", {}).get(p["id"], []) if i in idx["byId"]][:3]
    return {**p, "photo": shot(p, 200), "url": url(pub) if pub else None, "votes": _votes(con, p["id"], t),
            "wear": wear(p), "year": p.get("year"),
            "similar": [{"id": q["id"], "name": q["name"], "brand": q["brand"], "url": url(q), "photo": shot(q, 96)} for q in sims],
            "labels": {"accords": t["accordsH"], "similar": t["similarH"], "longevity": t["r"]["longevity"],
                       "sillage": t["r"]["sillage"], "priceValue": t["r"]["value"], "gender": t["r"]["gender"]}}


_owners = {"stamp": None, "map": {}}


def fragrantica_owners(con):
    """{Fragrantica number: catalog id}. 1.x clients now and then matched a perfume to another one's Fragrantica page,
    so a number can be listed under several perfumes; it belongs to the one whose shop reports carried it most (then
    where it is the most common number, then the most reports). Rebuilt only when the catalog changes."""
    stamp = tuple(con.execute("SELECT MAX(updated), COUNT(*) FROM catalog").fetchone())
    if _owners["stamp"] != stamp:
        best = {}
        for pid, data, reports in con.execute("SELECT id, data, reports FROM catalog"):
            d = json.loads(data)
            counts = d.get("fragranticaCounts") or []
            for i, n in enumerate(d.get("fragrantica", [])):
                c = counts[i] if i < len(counts) else (reports if i == 0 else 0)   # rows built before the counts
                if n not in best or (c, -i, reports) > best[n][0]:
                    best[n] = ((c, -i, reports), pid)
        _owners.update(stamp=stamp, map={n: pid for n, (_, pid) in best.items()})
    return _owners["map"]


def by_fragrantica(con, number):
    """The catalog perfume an old Fragrantica perfume number belongs to (old favourites, old clients), or None."""
    pid = fragrantica_owners(con).get(int(number))
    return catalog.perfume(con, pid) if pid else None
