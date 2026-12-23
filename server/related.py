"""Which published perfumes belong together, worked out from the data alone (nothing voted, nothing guessed):

- versions: the same line from one house, such as flankers and other concentrations ("Stronger With You",
  "… Absolutely", "… Intensely"; Sauvage EDT and Sauvage Parfum). Two perfumes are one line when one name, without
  brand and filler words, is the other's name with words added at the end (or the same name).
- similar: perfumes of other lines that share confirmed notes and main accords. A precise note also counts a little
  for its general one (pink pepper for pepper), so close cousins still match.

pages.index calls lines() and similar() once per catalog change; a page only reads the result.
"""
import math
from collections import defaultdict

import accords
import catalog

TIER_W = {"top": 0.8, "heart": 1.0, "base": 1.2}   # the dry-down is what you smell longest
PARENT_W = 0.5        # how much "pink pepper" counts for "pepper"
NOTES_SHARE = 0.65    # the rest is the main accords
MIN_SCORE = 0.30      # below this two perfumes aren't shown as similar
MIN_SHARED = 2        # confirmed notes (or a note and its general form) they must have in common
MAX_LINE = 8         # a "line" bigger than this is a collection (Prada Olfactories: 11 perfumes) or a naming accident
SHOW = 6


def _line_key(p):
    """The name as a key without brand words, filler and a trailing gender word ("Le Male Pour Homme" = "le male")."""
    bk = catalog.brand_key(p["brand"])
    nk, _ = catalog.gender_tail(catalog.name_key(p["name"], bk))
    return bk, nk


def lines(perfumes):
    """{id: [ids of the other versions]}, nearest first (same name before longer names)."""
    by_brand = defaultdict(list)
    for p in perfumes:
        bk, nk = _line_key(p)
        if nk:
            by_brand[bk].append((nk, p))
    out = {}
    for items in by_brand.values():
        parent = {p["id"]: p["id"] for _, p in items}

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for a, pa in items:
            for b, pb in items:
                if pa["id"] != pb["id"] and (a == b or b.startswith(a + " ")):
                    parent[find(pb["id"])] = find(pa["id"])
        groups = defaultdict(list)
        for nk, p in items:
            groups[find(p["id"])].append((nk, p))
        for g in groups.values():
            if len(g) < 2 or len(g) > MAX_LINE:
                continue
            for nk, p in g:
                others = sorted((x for x in g if x[1]["id"] != p["id"]),
                                key=lambda x: (x[0] != nk, len(x[0]), x[1]["name"], x[1].get("conc") or ""))
                out[p["id"]] = [x[1]["id"] for x in others]
    return out


def note_vector(p):
    """{note: weight} of the confirmed, known notes, plus a smaller weight for each one's general note."""
    v = defaultdict(float)
    for tier, w in TIER_W.items():
        for n in p.get("notes", {}).get(tier, []):
            k = n.get("en")
            if not k or not n.get("confirmed"):
                continue
            v[k] = max(v[k], w)
            g = catalog.parent_of(k, catalog.NOTE_EN)
            if g and g != k:
                v[g] = max(v[g], w * PARENT_W)
    return dict(v)


def _cos(a, b):
    dot = sum(x * b[k] for k, x in a.items() if k in b)
    if not dot:
        return 0.0
    return dot / (math.sqrt(sum(x * x for x in a.values())) * math.sqrt(sum(x * x for x in b.values())))


def _unit(v):
    size = math.sqrt(sum(x * x for x in v.values())) or 1
    return {k: x / size for k, x in v.items()}


def similar(perfumes, versions=None):
    """{id: [(other id, score 0-1, [shared notes])]} best first, without the perfume's own line."""
    versions = versions if versions is not None else lines(perfumes)
    vecs = {p["id"]: note_vector(p) for p in perfumes}
    accs = {p["id"]: dict(accords.main_accords(p)) for p in perfumes}
    own = {p["id"]: {k for k, w in vecs[p["id"]].items() if w >= min(TIER_W.values())} for p in perfumes}
    keys = {i: set(v) for i, v in vecs.items()}
    nv, av = ({i: _unit(v) for i, v in x.items()} for x in (vecs, accs))   # every pair is compared: lengths only once
    out = {}
    for p in perfumes:
        i, same = p["id"], set(versions.get(p["id"], ()))
        found = []
        for q in perfumes:
            j = q["id"]
            if j == i or j in same:
                continue
            both = keys[i] & keys[j]
            if len(both) < MIN_SHARED:
                continue
            shared = own[i] & own[j]
            # A note of one and its general form in the other ("pink pepper" / "pepper") count as shared too.
            if len(shared) + 0.5 * len(both - shared) < MIN_SHARED:
                continue
            a, b = av[i], av[j]
            score = (NOTES_SHARE * sum(nv[i][k] * nv[j][k] for k in both)
                     + (1 - NOTES_SHARE) * sum(x * b[k] for k, x in a.items() if k in b))
            if score >= MIN_SCORE:
                found.append((j, round(score, 3), sorted(shared, key=lambda k: -vecs[i][k] - vecs[j][k])))
        found.sort(key=lambda x: (-x[1], x[0]))
        out[i] = found[:SHOW]
    return out


# ---------- the match calculator (/match): your favourites in, the perfumes that fit them out ----------

MATCH_MAX = 5        # favourites you can pick
MATCH_SHOW = 12      # results shown
MATCH_MIN = 0.20     # below this a perfume isn't a match


def taste(perfumes):
    """The combined profile of the picked perfumes: ({note: weight}, {accord: weight}). Each perfume counts the same,
    however many notes it has (its vectors are scaled to length 1 first)."""
    notes, accs = defaultdict(float), defaultdict(float)
    for p in perfumes:
        for target, v in ((notes, note_vector(p)), (accs, dict(accords.main_accords(p)))):
            size = math.sqrt(sum(x * x for x in v.values())) or 1
            for k, x in v.items():
                target[k] += x / size
    return dict(notes), dict(accs)


def match(perfumes, picked_ids):
    """[(id, score 0-1, [shared notes, strongest first], id of the closest pick)] best first, for every published
    perfume that isn't one of the picks. Scored like similar(): notes (by layer) and main accords, against the
    picks together; a perfume close to just one pick still scores, but one close to all of them scores higher."""
    by_id = {p["id"]: p for p in perfumes}
    picks = [by_id[i] for i in picked_ids if i in by_id]
    if not picks:
        return []
    notes, accs = taste(picks)
    pick_vecs = [(p["id"], note_vector(p), dict(accords.main_accords(p))) for p in picks]
    strong = {k for k, w in notes.items() if w >= min(TIER_W.values()) / 2}
    out = []
    for q in perfumes:
        if q["id"] in picked_ids:
            continue
        v, a = note_vector(q), dict(accords.main_accords(q))
        if not v:
            continue
        score = NOTES_SHARE * _cos(notes, v) + (1 - NOTES_SHARE) * _cos(accs, a)
        if score < MATCH_MIN:
            continue
        shared = sorted((k for k in v if k in strong and v[k] >= min(TIER_W.values())), key=lambda k: -notes[k] - v[k])
        closest = max(pick_vecs, key=lambda pv: NOTES_SHARE * _cos(pv[1], v) + (1 - NOTES_SHARE) * _cos(pv[2], a))[0]
        out.append((q["id"], round(score, 3), shared, closest))
    out.sort(key=lambda x: (-x[1], x[0]))
    return out
