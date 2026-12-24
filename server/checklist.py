"""What needs a person (or Claude) now: run it when Tygo asks for a check (there is no nightly AI job since 2026-12-23).

    docker exec fragrance-api python checklist.py

- names and changes the gate holds (gate.py; decide on the review page);
- note names the dictionary doesn't know (add the spelling to catalog.NOTE_WORDS, or a new note with accords and names);
- notes and houses without a text or a translation (note_texts.json, brand_texts.json, langs/notes_<code>.json);
- shops people added themselves (candidates for shops.txt).
Only reads."""
import os
import sqlite3
from collections import Counter

import catalog
import gate
import pages

TEXT_LANGS = ("nl", "de", "fr", "es", "it", "pt", "pl", "tr")   # the languages that get their own texts
SHOW = 80
# Looked at on 2026-12-23: real but rare notes (or a word whose meaning isn't clear); they stay as the shop wrote them.
CHECKED = {"goldenwood alaska", "cedarwood alaska", "grapevine", "orange peel", "maninka", "strawberry apple", "carrot blossom", "doftranka",
           "sesamolja", "palmboom", "acacia farnesiana", "pomarose", "nesberry"}


def unknown_notes(con):
    """[(name, perfumes)]: note names in the catalog that are no note of the dictionary, most used first."""
    con.row_factory = sqlite3.Row
    n = Counter()
    for r in con.execute("SELECT * FROM catalog"):
        n.update({x["name"] for t in catalog.row_out(r, full=True)["notes"].values() for x in t if not x.get("en") and catalog.note_key(x["name"]) not in CHECKED})
    return n.most_common()


def missing_texts(idx):
    """["note clove: no text", "house dior: no pl"]: for every house with a page and every note (the extension shows them all)."""
    out = []
    for k in sorted(catalog.NOTE_EN | set(idx["notes"])):
        if not pages.note_text(k):
            out.append(f"note {k}: no text")
        elif lack := [l for l in TEXT_LANGS if f"smell_{l}" not in pages.note_text(k, l)]:
            out.append(f"note {k}: no {', '.join(lack)}")
    for k in sorted(idx["brands"]):
        if not pages.brand_text(k):
            out.append(f"house {k}: no text")
        elif lack := [l for l in TEXT_LANGS if pages.brand_text(k, l)["lang"] != l]:
            out.append(f"house {k}: no {', '.join(lack)}")
    return out


def report(con):
    idx = pages.index(con)
    con.row_factory = sqlite3.Row
    shops = con.execute("SELECT domain, COUNT(*) FROM shop_suggestions GROUP BY domain ORDER BY 2 DESC, 1").fetchall()
    parts = [("Held by the gate", [x["detail"] for x in gate.open_items(con)]),
             ("Note names the dictionary doesn't know", [f"{name} ({n})" for name, n in unknown_notes(con)]),
             ("Texts to write", missing_texts(idx)),
             ("Shops people added", [f"{d} ({n})" for d, n in shops])]
    out = [f"{len(idx['perfumes'])} perfumes with a page, {catalog.stats(con)['perfumes']} in the catalog."]
    for title, items in parts:
        out += ["", f"{title}: {len(items)}"] + [f"  {x}" for x in items[:SHOW]]
        if len(items) > SHOW:
            out.append(f"  … and {len(items) - SHOW} more")
    return "\n".join(out)


if __name__ == "__main__":
    db = sqlite3.connect(f"file:{os.environ.get('DB_PATH', '/data/prices.db')}?mode=ro", uri=True)
    print(report(db))
