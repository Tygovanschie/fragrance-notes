#!/usr/bin/env python3
"""Nightly maintenance with the local LLM (Ollama on 127.0.0.1, see ~/ollama). Runs on the host (cron), like backup.py.

Six jobs, each writing a list to review/. Since 2026-11-25 two of them also fix things themselves, but only where a
mistake is unlikely and easy to take back; they never touch the main database or the code, only their own
data/auto.db (maintenance.py), which the API reads:
- a shop's spelling of a note becomes that known note when the model is sure AND a second question agrees (never a
  new note: the model guessed "almond wood" for "Belambra Hout");
- a note description goes online when it passes every check against its Wikipedia source.
Everything else (unknown notes, possible duplicates, possible non-perfumes, texts that failed a check) goes on the
todo list for the weekly email (GET /maintenance/week, sent by the Worker). `--undo NIGHT` takes a night back.


1. notes-DATE.md  Note names in the catalog that catalog.NOTE_WORDS doesn't know: an English name, and whether it
                  is the same as a note the dictionary has. Good ones go into NOTE_WORDS by hand.
2. obf-DATE.md    Open Beauty Facts products that are probably not a perfume (deodorant, body mist, shower gel…),
                  which came in through a perfume category tag. Good ones become a filter in obf.py.
3. names-DATE.md  (a) Perfume names with promotion or packaging words ("- Summer Deal", "Giftset", "Tester") that
                  split one perfume in two when there's no barcode; (b) pairs of perfumes of the same house that
                  are probably the same perfume under another spelling. Good ones become rules in catalog.py.

4. texts-DATE.md   Descriptions for the note pages (pages.py): the model rewrites the Wikipedia intro of the plant
                  or material, with a check for names it added. Good ones go into server/note_texts.json by hand.

5. shops-DATE.md   Shops users added themselves (domain only, opt-in), with how many installs: candidates for
                  the built-in list. No model involved.

7. (no list)      Names the gate (gate.py) held: the model may only leave words out, and the result must pass the
                  gate's own name check; it goes into auto.db name_fix (undo with --undo NIGHT), the rest to the todo list.

8. brands-DATE.md  One or two sentences about each perfume house with a brand page (who founded it, when, where,
                  what it is known for), written from its English Wikipedia intro. Online by itself (auto.db
                  brand_text) when it passes every check against the source; undo with --undo NIGHT.

6. photos-DATE.md  Free bottle photos on Wikimedia Commons for published perfumes without one; good ones go into
                  server/perfume_photos.json by hand. No model involved.

What was asked before is remembered in review/seen.json, so each list only has new items.
Prints one line per job; under cron through `systemd-cat -t fragrance-llm` (journalctl -t fragrance-llm).
"""
import datetime
import json
import os
import sqlite3
import sys
import time
import re
import urllib.parse
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import catalog  # noqa: E402  (NOTE_EN, brand_key, name_key, plain)

DB = os.environ.get("DB_PATH", os.path.join(BASE, "data", "prices.db"))
OUT = os.environ.get("REVIEW_DIR", os.path.join(BASE, "review"))
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
# qwen3:8b since 2026-12-04: it fits the 8 GB GPU whole (6.2 GB with an 8k context), so it uses hardly any RAM and is
# many times faster. qwen2.5:14b knew a bit more, but ran a third on the CPU with about 10 GB of RAM for hours, and
# the kernel killed it when the server ran out of memory. Every text still has to pass the same checks.
MODEL = os.environ.get("LLM_MODEL", "qwen3:8b")
MAX_ITEMS = int(os.environ.get("LLM_MAX_ITEMS", "500"))   # per job and night
# How long one run may keep the model busy. The old 14b model sat partly in RAM (about 10 GB) while it worked; runs of
# 2-6 hours filled the swap and the kernel killed the model (2026-12-02 and -04). The slow jobs (texts, brand texts,
# translations) stop starting new items after this; what they didn't reach comes first next run.
RUN_MINUTES = int(os.environ.get("LLM_MINUTES", "45"))
DEADLINE = time.time() + RUN_MINUTES * 60


def out_of_time(until=None):
    return time.time() > min(DEADLINE, until or DEADLINE)


def share(minutes):
    """A slow job's own end time, so one job can't use the whole run and starve the ones after it."""
    return time.time() + minutes * 60
DAY = datetime.date.today().isoformat()
import maintenance  # noqa: E402  (data/auto.db: what the job fixes itself)

# The job's own database (maintenance.py): set in main(). Changes there are logged per night and can be undone.
AUTO = None


def changed(kind, item, detail):
    AUTO.execute("INSERT INTO changes (night, kind, item, detail) VALUES (?,?,?,?)", (DAY, kind, str(item)[:120], str(detail)[:300]))


def todo(kind, item, detail):
    """Something the job doesn't fix itself: in the weekly email for a person to decide."""
    AUTO.execute("INSERT OR REPLACE INTO todo (night, kind, item, detail) VALUES (?,?,?,?)",
                 (DAY, kind, str(item)[:120], str(detail)[:300]))



def ask(prompt, model=None, attempt=0):
    """The model's JSON answer. attempt 0 is the steady answer (temperature 0); a later attempt asks again with some
    variation, so a note that failed a check gets a different text instead of the same one every night."""
    opts = {"temperature": 0} if not attempt else {"temperature": 0.6, "seed": attempt}
    opts["num_ctx"] = 8192   # the prompts are short; with 8k the 8b model fits the GPU whole
    req_ = {"model": model or MODEL, "prompt": prompt, "format": "json", "stream": False, "options": opts}
    if (model or MODEL).startswith("qwen3"):
        req_["think"] = False   # qwen3 reasons out loud first by default: many times slower, and the JSON is all we use
    body = json.dumps(req_).encode()
    req = urllib.request.Request(f"{OLLAMA}/api/generate", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:   # the bigger model is slow on this GPU, which is fine at night
        return json.loads(json.loads(r.read())["response"])


def unload():
    """Free the model's memory right away instead of after Ollama's 5 minutes."""
    try:
        body = json.dumps({"model": MODEL, "keep_alive": 0}).encode()
        urllib.request.urlopen(urllib.request.Request(f"{OLLAMA}/api/generate", body, {"Content-Type": "application/json"}), timeout=60).read()
    except Exception:
        pass


def cell(s):
    return str(s if s is not None else "").replace("|", "/").replace("\n", " ")


def write_list(name, title, intro, header, rows):
    path = os.path.join(OUT, f"{name}-{DAY}.md")
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"# {title} ({DAY}, {MODEL})\n\n{intro}\n\n| " + " | ".join(header) + " |\n|"
                + "---|" * len(header) + "\n")
        for r in rows:
            f.write("| " + " | ".join(cell(c) for c in r) + " |\n")
        f.write("\n")
    os.chmod(path, 0o600)
    return path


# ---------- 1. note names ----------
NOTE_PROMPT = """You normalise perfume note names (in any language or script: Dutch, French, Swedish, Russian, Greek,
Japanese …) for a perfume database. Be careful and honest.

Reply in JSON: {{"english": ..., "same_as": ..., "sure": ...}}
- "english": the usual English perfumery name, lowercase. Translate word by word; never replace a note by a
  different note. If the name is a brand-name aroma chemical or a word you don't know, keep it as written
  (lowercase) instead of guessing.
- "same_as": ONLY if it is exactly the same note as one in the list below (only the language or spelling
  differs), that list entry; otherwise null. A note with an extra word is a different note:
  "bourbon vanilla" is not "vanilla", "glazed chestnut" is not "chestnut", "black tea" is not "tea".
- "sure": true only if you know this note; false if you kept an unknown word.

Examples:
"Roze peper" -> {{"english": "pink pepper", "same_as": "pink pepper", "sure": true}}
"Бергамот" -> {{"english": "bergamot", "same_as": "bergamot", "sure": true}}
"essence de sauge sclarée" -> {{"english": "clary sage", "same_as": "clary sage", "sure": true}}
"Geglazuurde kastanje" -> {{"english": "glazed chestnut", "same_as": null, "sure": true}}
"Zibetone" -> {{"english": "zibetone", "same_as": null, "sure": false}}

List: {existing}
Name: "{name}" ->"""


# A second question, the other way round, before a spelling is mapped by itself.
VERIFY_PROMPT = """Are these two perfume note names exactly the same note, only in another language or spelling?
A note with an extra word is a different note: "glazed chestnut" is not "chestnut", "bourbon vanilla" is not
"vanilla", "white musk" is not "musk", "pink pepper" is not "pepper".
Reply in JSON: {{"same": true or false}}

A: "{a}"
B: "{b}\""""

def _words(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).split()


def note_hint(name, english, existing):
    """The email line for an unknown note: the model's translation only when it differs from the name (a name that
    is already English otherwise comes back as itself), plus the known notes it is built on, so the choice is
    'new note' or 'same as a known one'."""
    eng = str(english).strip().lower()[:40]
    words = _words(eng)
    parts = ["new note? name is already English" if words == _words(name) else f"maybe {eng}"]
    known, text = [], f" {' '.join(words)} "
    for k in sorted(existing, key=len, reverse=True):
        kk = " ".join(_words(k))
        if kk and f" {kk} " in text and not any(f" {kk} " in f" {o} " for o in known):
            known.append(kk)
    if known:
        parts.append("contains known " + ", ".join(known[:3]))
    return "; ".join(parts)


def job_notes(con, seen):
    notes = {}
    for brand, name, data in con.execute("SELECT brand, name, data FROM catalog"):
        d = json.loads(data)
        for tier in ("top", "heart", "base"):
            for n in d["notes"][tier]:
                if n.get("en"):
                    continue
                u = notes.setdefault(n["key"], {"name": n["name"], "shops": 0, "perfumes": []})
                u["shops"] += n["shops"]
                if len(u["perfumes"]) < 3:
                    u["perfumes"].append(f"{brand} {name}")
    new = sorted((k for k in notes if k not in seen), key=lambda k: (-notes[k]["shops"], k))[:MAX_ITEMS]
    if not new:
        return f"notes: nothing new ({len(notes)} unknown, all asked before)", []
    existing = sorted(catalog.NOTE_EN)
    rows, fixed = [], 0
    for k in new:
        n = notes[k]
        a = ask(NOTE_PROMPT.format(existing=", ".join(existing), name=n["name"]))
        same, remark = a.get("same_as"), ""
        if same is not None and same not in existing:   # the model named a note that isn't in the list
            remark, same = f"model said same as '{same}', which the dictionary doesn't have", None
        # Fixed by itself only when the model is sure, names a note the dictionary has, and a second question asked
        # the other way round agrees. It never adds a new note: unknown ones stay for a person.
        if same and a.get("sure") is True and ask(VERIFY_PROMPT.format(a=n["name"], b=same)).get("same") is True:
            AUTO.execute("INSERT OR REPLACE INTO note_alias (word, canon, night) VALUES (?,?,?)", (k, same, DAY))
            changed("note name", n["name"], f"now read as {same} ({n['shops']} shops)")
            fixed += 1
            remark = "fixed: mapped automatically"
        elif a.get("english"):
            todo("unknown note", n["name"], f"{note_hint(n['name'], a.get('english'), existing)}; seen on {'; '.join(n['perfumes'])}")
        rows.append([n["name"], str(a.get("english") or "").strip().lower()[:60], same or "—",
                     "yes" if a.get("sure") is True else "no", n["shops"], "; ".join(n["perfumes"]), remark])
    path = write_list("notes", "Note names to review",
                      "Proposals only: nothing was changed. Add the good ones to NOTE_WORDS in server/catalog.py\n"
                      "(same_as: as a spelling of that note; otherwise as a new note), then regenerate the extension's\n"
                      "NOTE_GROUPS. Not sure = the model kept a word it doesn't know.",
                      ["Shop spelling", "English (proposal)", "Same as", "Sure", "Shops", "Seen on", "Remark"], rows)
    sure = sum(r[3] == "yes" for r in rows)
    return f"notes: {len(rows)} new names ({sure} sure, {fixed} mapped automatically) -> {path}", new


# ---------- 2. Open Beauty Facts products that aren't perfume ----------
OBF_PROMPT = """You check products from an open cosmetics database for a perfume database.
Is this product a perfume to wear (eau de parfum, eau de toilette, eau de cologne, parfum, extrait, perfume oil,
a perfume sample, a perfume gift set with the perfume in it)? Or something else, such as a deodorant, body mist or
body spray, shower gel, body lotion, hair mist, aftershave balm, room spray, candle or soap?
Most products here ARE perfumes. Answer false ONLY when the brand or the name itself says it is something else
(words like deodorant, deo, body mist, brume, body spray, perfumed body, hair mist, shower, lotion, soap, room,
candle, aftershave balm). A perfume name without such a word is a perfume, also when you don't know it, also a
small size (1-10 ml samples, perfume oils) and also without a concentration.
Reply in JSON: {{"perfume": true or false, "kind": "what it is, in 1 to 3 English words", "evidence": "the word in
the brand or name that shows it, or null", "sure": true or false}}

Product: brand "{brand}", name "{name}", concentration "{conc}", size {ml}"""


def job_obf(con, seen):
    rows_in = con.execute("SELECT code, brand, name, conc, ml FROM obf_products ORDER BY code").fetchall()
    new = [r for r in rows_in if r[0] not in seen][:MAX_ITEMS]
    if not new:
        return f"obf: nothing new ({len(rows_in)} products, all asked before)", []
    flagged = []
    for code, brand, name, conc, ml in new:
        a = ask(OBF_PROMPT.format(brand=brand, name=name, conc=conc or "unknown", ml=f"{ml:g} ml" if ml else "unknown"))
        evidence = catalog.plain(a.get("evidence") or "")
        # Only a flag the model can point to in the brand or name itself (it tends to call unknown perfumes "body mist").
        if a.get("perfume") is False and evidence and evidence in catalog.plain(f"{brand} {name}"):
            todo("not a perfume?", f"{brand} {name}", f"Open Beauty Facts {code}: the model says {str(a.get('kind') or '')[:40]}")
            flagged.append([code, brand, name, conc or "—", f"{ml:g} ml" if ml else "—",
                            str(a.get("kind") or "")[:40], "yes" if a.get("sure") is True else "no"])
    path = write_list("obf", "Open Beauty Facts products that are probably not perfume",
                      f"Proposals only: nothing was changed. {len(new)} products checked, {len(flagged)} flagged.\n"
                      "Good ones become a filter in server/obf.py (by word or by barcode).",
                      ["Barcode", "Brand", "Name", "Conc.", "Size", "Model says it is", "Sure"], flagged)
    return f"obf: {len(new)} products checked, {len(flagged)} flagged -> {path}", [r[0] for r in new]


# ---------- 3. names: promotion words, and the same perfume under two names ----------
PROMO_PROMPT = """You clean up perfume product names from web shops.
Remove only promotion and packaging words that are not part of the perfume's own name, such as "summer deal",
"sale", "aanbieding", "actie", "giftset", "gift set", "coffret", "tester", "navulling", "refill", "travel size",
"limited offer", "black friday", or a size like "100 ml". Keep the real name exactly as written, including
versions such as "Intense", "Intensely", "Elixir", "Absolu", "Le Parfum", "Pour Homme", "Night", "Sport".
Reply in JSON: {{"clean": "the name without those words", "removed": ["words you removed"]}}

Name: "{name}\""""

# Words that name a version of a perfume, not a promotion: never accepted as "promotion words" on their own.
VERSION_WORDS = {"intense", "intensely", "absolu", "absolute", "elixir", "parfum", "perfume", "extrait", "le", "la", "l",
                 "eau", "de", "black", "red", "white", "blue", "gold", "noir", "rouge", "blanc", "night", "nuit", "day",
                 "summer", "winter", "sport", "fresh", "powerfully", "pour", "homme", "femme", "for", "her", "him", "men",
                 "women", "man", "woman", "in", "full", "edition", "cologne", "toilette", "privee", "prive", "oud",
                 "pure", "extreme", "classic", "original", "s", "x", "one", "only"}

SAME_PROMPT ="""Two product names from web shops, both by the perfume house "{brand}", both {conc}.
Are they the same perfume, only written differently (other word order, an abbreviation, the house name inside
the name, a translated "for men")? Different versions are NOT the same: "Intense", "Intensely", "Elixir",
"Absolu", "Le Parfum", "Night", "Sport", "Powerfully" or another added word make it another perfume.
Reply in JSON: {{"same": true or false, "sure": true or false}}

A: "{a}"
B: "{b}\""""


def job_names(con, seen):
    perfumes = con.execute("SELECT id, brand, name, conc, gender FROM catalog").fetchall()
    # (a) promotion and packaging words
    new_names = [p for p in perfumes if "name:" + p[0] not in seen][:MAX_ITEMS]
    promo = []
    for pid, brand, name, conc, gender in new_names:
        a = ask(PROMO_PROMPT.format(name=name))
        clean = str(a.get("clean") or "").strip()
        removed = set(catalog.plain(name).split()) - set(catalog.plain(clean).split())
        # The model also strips real version names ("Intense", "Black", "Powerfully"): only keep proposals that
        # remove at least one word that isn't such a version word or a number.
        if not removed or all(w in VERSION_WORDS or w.isdigit() for w in removed):
            continue
        if catalog.plain(clean) != catalog.plain(name) and catalog.plain(clean) in catalog.plain(name):
            promo.append([brand, name, clean, ", ".join(map(str, a.get("removed") or []))[:60], pid])
            todo("shop words in name", f"{brand} {name}", f"maybe just \"{clean}\"")
    # (b) same house, same concentration (or one unknown), compatible gender, names that overlap a lot
    groups = {}
    for p in perfumes:
        groups.setdefault(catalog.brand_key(p[1]), []).append(p)
    pairs = []
    for bk, ps in groups.items():
        for i, p in enumerate(ps):
            for q in ps[i + 1:]:
                if p[3] and q[3] and p[3] != q[3]:
                    continue
                if p[4] in ("m", "f") and q[4] in ("m", "f") and p[4] != q[4]:
                    continue
                a, b = set(catalog.name_key(p[2], bk).split()), set(catalog.name_key(q[2], bk).split())
                if a and b and len(a & b) / len(a | b) >= 0.5:
                    key = "pair:" + "+".join(sorted([p[0], q[0]]))
                    if key not in seen:
                        pairs.append((key, p, q))
    pairs = pairs[:MAX_ITEMS]
    same = []
    for key, p, q in pairs:
        a = ask(SAME_PROMPT.format(brand=p[1], conc=p[3] or q[3] or "concentration unknown", a=p[2], b=q[2]))
        if a.get("same") is True:
            same.append([p[1], p[2], q[2], p[3] or q[3] or "—", "yes" if a.get("sure") is True else "no", f"{p[0]} / {q[0]}"])
            todo("same perfume?", f"{p[1]}: {p[2]} = {q[2]}", f"{p[3] or q[3] or ''} ids {p[0]} / {q[0]}")
    if not new_names and not pairs:
        return f"names: nothing new ({len(perfumes)} perfumes, all asked before)", []
    path = write_list("names", "Perfume names: promotion words",
                      f"Proposals only: nothing was changed. {len(new_names)} names checked, {len(promo)} with words to remove.\n"
                      "Good ones become words that catalog.name_key ignores (then \"- Summer Deal\" no longer splits a perfume).",
                      ["Brand", "Name now", "Name without them", "Removed", "Catalog id"], promo)
    write_list("names", "Perfume names: probably the same perfume",
               f"{len(pairs)} pairs checked (same house and concentration, names overlapping), {len(same)} judged the same.\n"
               "Good ones become a rule in catalog.py so they merge.",
               ["Brand", "Name A", "Name B", "Conc.", "Sure", "Catalog ids"], same)
    return (f"names: {len(new_names)} names checked, {len(promo)} with promotion words; "
            f"{len(pairs)} pairs checked, {len(same)} the same -> {path}"), ["name:" + p[0] for p in new_names] + [k for k, _, _ in pairs]


# ---------- 4. descriptions for the note pages ----------
PAGE_MIN_CONFIRMED = int(os.environ.get("PAGE_MIN_CONFIRMED", "3"))   # as in pages.py
TEXTS_PER_NIGHT = int(os.environ.get("LLM_TEXTS", "100"))   # every note with a page gets a turn in one night
WIKI = "https://en.wikipedia.org/w/api.php"
# Notes whose Wikipedia article has another title than the note's name (the plant or material itself).
WIKI_TITLES = {"sage": "Salvia officinalis", "cedar": "Cedrus", "juniper": "Juniperus communis", "pink pepper": "Schinus molle",
               "violet leaf": "Viola odorata", "violet": "Viola odorata", "lavender": "Lavandula angustifolia",
               "cardamom": "Cardamom", "chestnut": "Castanea sativa", "amber": "Amber (perfumery)", "musk": "Musk",
               "iris": "Orris root", "orris": "Orris root", "oud": "Agarwood", "patchouli": "Patchouli",
               "vetiver": "Chrysopogon zizanioides", "bergamot": "Bergamot orange", "mandarin": "Mandarin orange",
               "orange blossom": "Neroli", "neroli": "Neroli", "tuberose": "Polianthes tuberosa", "jasmine": "Jasmine",
               "rose": "Rose oil", "sandalwood": "Sandalwood", "tonka bean": "Tonka bean", "vanilla": "Vanilla",
               "cinnamon": "Cinnamon", "leather": "Leather", "ambroxan": "Ambroxide", "guaiac wood": "Guaiacum",
               # Perfumery uses another part or plant than the general article: birch = birch tar (smoky, leathery),
               # geranium = Pelargonium (not the Geranium genus), lavandin = the lavender hybrid.
               "birch": "Birch tar", "geranium": "Pelargonium graveolens", "lavandin": "Lavandula × intermedia",
               "rum": "Rum"}
TEXT_PROMPT = """You write short descriptions of perfume notes for a perfume website. Plain, friendly English for
shoppers. No marketing words, no brand or perfume names, no lists.

Note: {note}
Where it sits: {tier}
Notes it is often paired with on our site: {pairs}
Source text (from Wikipedia):
\"\"\"{source}\"\"\"

Reply in JSON: {{"smell": ..., "origin": ..., "from_source": ...}}
- "smell": 2 sentences. First: what it smells like, compared with things people know (fruits, spices, wood,
  sweets, the outdoors), as concrete as you can. {first_rule} Second: what it does in a perfume, and that it is {tier_short}
  (use exactly that; never another tier). Keep to what is common knowledge in perfumery. Avoid empty phrases such
  as "adds depth and longevity", "depth and complexity", "evokes", "invigorating", "a popular choice".
- "origin": 1 sentence on what it is: the plant (or material), the part that is used, and where it is native, as
  far as the source text says. Use ONLY facts in the source. Never claim how much or where most of it comes from:
  no "primarily", "mainly", "mostly", "most", "largest", "main producer", "commonly produced in". If the source
  says nothing useful, write "".
- "from_source": true if every fact in "origin" is in the source text.

An example of the tone we want (cardamom):
{{"smell": "Fresh and spicy at the same time, with hints of eucalyptus, citrus and a little sweetness. It's usually
a top note that gives a perfume a cool, aromatic start.", "origin": "The seeds of plants of the ginger family, from
the genera Elettaria and Amomum, native to the Indian subcontinent and Indonesia.", "from_source": true}}"""

# Words that mark a text as not good enough to go online by itself: claims about quantity or the main producer in
# "origin", and filler in "smell" (both seen in the first night's drafts, 2026-11-26).
CLAIM = re.compile(r"\b(primarily|mainly|mostly|most|largest|main|leading|majority|chiefly|predominantly|commonly "
                   r"produced|best[- ]known)\b", re.I)
FILLER = re.compile(r"depth and (longevity|complexity)|adds? depth|evok|invigorat|popular choice|complexity|"
                    r"\bhug\b|embrace|armchair|loved one|calm day|envelop|comforting aroma|reminiscent of|"
                    r"a touch of|a hint of", re.I)
# Notes perfumers build from other materials: Wikipedia's article is about the real thing (animal hides for
# leather), so a text for these always waits for a person.
ACCORD_NOTES = {"leather", "suede", "amber", "musk", "white musk", "aquatic", "marine", "ozonic", "ambergris", "civet",
                "castoreum", "smoke", "mineral", "salt", "toffee", "caramel", "praline", "cotton candy"}


def wiki_intro(title):
    """(title, url, plain-text intro) of an English Wikipedia article, or None (missing or a disambiguation page)."""
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts|info", "exintro": 1, "explaintext": 1,
                                "redirects": 1, "inprop": "url", "format": "json", "titles": title})
    req = urllib.request.Request(f"{WIKI}?{q}", headers={"User-Agent": "FragranceNotes/1.3 (https://fragrancenotes.app)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        pg = next(iter(json.loads(r.read())["query"]["pages"].values()))
    text = (pg.get("extract") or "").strip()
    if "missing" in pg or not text or "may refer to" in text[:300]:
        return None
    return pg["title"], pg.get("fullurl", ""), text[:3000]



def wrong_tier(smell, counts):
    """Why a text's top/heart/base doesn't fit where the note sits in our perfumes, or "" when it fits (or we don't
    know). A tier counts as fitting when at least a third of the perfumes put the note there; the model guessed
    "top note" for birch (smoky birch tar, a base note)."""
    if not counts:
        return ""
    said = {("heart" if t == "middle" else t) for t in re.findall(r"\b(top|heart|middle|base)\b", smell.lower())}
    if not said:
        return ""
    total = sum(counts.values())
    fits = {t for t, c in counts.items() if c / total >= 1 / 3}
    if said & fits:
        return ""
    where = max(counts, key=counts.get)
    return f"says {'/'.join(sorted(said))} note, but in our perfumes it is mostly a {where} note"

def unsupported(origin, source):
    """Names and numbers in the model's origin text that the source doesn't have (a sign it made them up)."""
    words = re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]{2,}\b|\b\d+\b", origin)
    return sorted({w for w in words if w.lower() not in source.lower()})


# Accords and abstract notes have no single material behind them, so Wikipedia's article (about animal hides for
# leather, the sea for aquatic) is the wrong source. For these the model writes only how the note smells, from
# common perfumery knowledge, and "comes from" is this fixed sentence, which is true for all of them.
ACCORD_PROMPT = """You write short descriptions of perfume notes for a perfume website. Plain, friendly English for
shoppers. No marketing words, no brand or perfume names, no lists.

Note: {note} (an accord or a family: perfumers build it from several ingredients, it is not one material)
Where it sits: {tier}
Notes it is often paired with on our site: {pairs}

Reply in JSON: {{"smell": ...}}
- "smell": 2 sentences. First: what it smells like, compared with things people know, as concrete as you can.
  {first_rule} Second: what it does in a perfume, and that it is {tier_short} (use exactly that; never another tier). Avoid
  empty phrases such as "adds depth and longevity", "depth and complexity", "evokes", "invigorating"."""
# The browser extension shows only the first sentence (a short pop-up while shopping), so that sentence has to say
# how the note smells by itself.
FIRST_RULE = ("The first sentence is also shown on its own, so it must say how the note smells by itself: at most 20 "
              "words, starting with the note's name or with something concrete (\"Cedar smells like a freshly "
              "sharpened pencil\", \"Like biting into a ripe pear\"), never with \"It\" and never with general words "
              "such as \"Warm and sweet\" or \"Fresh and green\", and nothing in it about tiers or what the note does "
              "in a perfume. No similes about feelings (hugs, embraces, a calm day).")
# 2026-11-27: the old rule gave "Warm and sweet, ..." as its example and 13 of 22 texts that night opened with it
# (ginger, tea and violet leaf included). Now an opening of general words fails, and so does one another note uses.
GENERIC_START = re.compile(r"^(intensely |very |slightly |somewhat )?(warm|sweet|fresh|sharp|rich|soft|cool|light|"
                           r"bright|green|spicy|woody|earthy|deep|smooth|clean|dry|bitter|tangy|juicy|creamy|"
                           r"zesty|fruity|floral|aromatic|refreshing)\b\s*(and|,)", re.I)
# Accords (accords.NOTES) that make a note smell warm, and ones that make it fresh: a mostly fresh note called warm,
# or a note with nothing sweet about it called sweet, is a wrong description (tea and violet leaf, 2026-11-27).
WARM_ACCORDS = {"warm spicy", "amber", "vanilla", "balsamic", "gourmand", "leather", "sweet", "woody", "musky", "smoky"}
FRESH_ACCORDS = {"citrus", "fresh", "green", "aquatic", "fresh spicy", "aromatic", "ozonic"}
SWEET_ACCORDS = {"sweet", "vanilla", "gourmand", "fruity", "floral", "white floral", "powdery", "balsamic", "amber"}


def opening(smell):
    """The first three words of a text, lowercase: two notes must not open the same way."""
    return " ".join(re.findall(r"[a-z']+", (smell or "").lower())[:3])


def style_problems(k, smell, others=()):
    """Why a text reads like every other one or contradicts the note's accords, or []. others = the openings of the
    texts of all other notes (online and reviewed)."""
    f, p = first_sentence(smell), []
    if GENERIC_START.match(f):
        p.append(f"opens with general words (\"{' '.join(f.split()[:3])}\") instead of something concrete")
    op, name = opening(smell), " ".join(re.findall(r"[a-z']+", k.lower()))
    if op and not op.startswith(name) and op in others:
        p.append(f"opens like another note's text (\"{op}\")")
    try:
        import accords
        acc = accords.NOTES.get(k) or accords.FAMILIES.get(k) or {}
    except ImportError:
        acc = {}
    if acc:
        warm = sum(w for a, w in acc.items() if a in WARM_ACCORDS)
        fresh = sum(w for a, w in acc.items() if a in FRESH_ACCORDS)
        if fresh >= .8 and warm < .3 and re.search(r"\bwarm(th|ing)?\b", f, re.I):
            p.append("calls a fresh note warm")
        if not any(a in SWEET_ACCORDS for a in acc) and re.search(r"\bsweet(ness)?\b", f, re.I):
            p.append("calls it sweet, but nothing in its accords is")
    return p
FIRST_MAX_WORDS = 24


def first_sentence(smell):
    m = re.match(r"(.+?[.!?])(?:\s|$)", (smell or "").strip())
    return m.group(1) if m else (smell or "").strip()


def first_problem(smell):
    """Why the first sentence can't stand alone as the note's smell, or "" (see FIRST_RULE)."""
    f = first_sentence(smell)
    if len(f.split()) > FIRST_MAX_WORDS:
        return f"first sentence too long ({len(f.split())} words)"
    if re.match(r"(it|this|similar to)\b", f, re.I):
        return f"first sentence starts with \"{f.split()[0]}\" instead of the smell"
    if re.search(r"\b(top|heart|middle|base) note|\bperfumes?\b", f, re.I):
        return "first sentence is about the perfume, not the smell"
    return ""


ACCORD_ORIGIN = "In today's perfumes this note isn't taken from one natural material: perfumers build it from several other ingredients."
TRIES_PER_NIGHT = 3        # differently worded attempts per note and night before it waits for the next night
TODO_AFTER = 5             # nights in a row without a passing text before a note shows up in the email

# A second, separate question: the model reads the finished text as a checker and says what is wrong. It caught what
# the word checks can't, like "black pepper can remind of dark chocolate" or birch described as a spring forest
# (in perfumes birch is smoky birch tar). Style is not judged here: "cozy" is fine when the smell is cozy.
FACT_PROMPT = """You check a short description of a perfume note for a perfume website. Look only for facts that
are wrong: a smell the note does not have in perfumes, a comparison that doesn't fit it, the wrong plant, part or
material, a place it is not from, a sentence that says nothing about it at all, or a first sentence that doesn't
say what the note smells like. Do not judge the style or the
choice of words.

Note: {note}
Smells like: "{smell}"
Comes from: "{origin}"

Reply in JSON: {{"smell_ok": true or false, "smell_problem": "what is wrong, or null",
"origin_ok": true or false, "origin_problem": "what is wrong, or null"}}"""


def fact_check(k, smell, origin, accord):
    """(smell problems, []) the checker found. Only the smell is judged: the origin comes from the source and is
    checked against it, and the checker's own memory is less reliable than Wikipedia (it called saffron's Khorasan
    origin wrong). A smell only fails when the checker objects twice, asked in two ways: once it called saffron's
    well-known hay note wrong."""
    problems = []
    for attempt in (0, 1):
        try:
            a = ask(FACT_PROMPT.format(note=k, smell=smell, origin="(not checked here)"), attempt=attempt)
        except Exception:
            return [], []
        if a.get("smell_ok") is not False:
            return [], []
        problems.append(str(a.get("smell_problem") or "wrong")[:150])
    return [f"fact check: {problems[0]}"], []


def tier_words(counts):
    """("mostly a base note in the perfumes on our site", "usually a base note") from where the note sits in our
    perfumes; two tiers when both hold at least a third ("a top or heart note")."""
    if not counts:
        return "unknown", "a top, heart or base note"
    total = sum(counts.values())
    order = [t for t in ("top", "heart", "base") if counts.get(t, 0) / total >= 1 / 3] or [max(counts, key=counts.get)]
    t = " or ".join(order)
    return f"mostly a {t} note in the perfumes on our site", f"usually a {t} note"


LINKY = re.compile(r"https?:|www\.|\b[\w-]+\.(?:com|net|org|app|io|nl|de|co|ru|xyz)\b|@|<\s*[a-z/!]", re.I)


def text_checks(k, smell, origin, source, a, counts, accord, others=()):
    """(problems with smell, problems with origin): a text goes online when smell has none; origin is shown only
    when it has none either (otherwise the page shows the smell alone, and the note is tried again for an origin)."""
    s, o = style_problems(k, smell, others), []
    # Never a link, web or mail address or markup: the texts go online by themselves, and what reaches the prompt
    # (note names) comes from shop pages, so a planted instruction can't put one on the site.
    if (m := LINKY.search(smell or "")):
        s.append(f"link or markup: \"{m.group(0)}\"")
    if (m := LINKY.search(origin or "")):
        o.append(f"link or markup: \"{m.group(0)}\"")
    if not smell or len(smell) > 400:
        s.append("empty or too long")
    if (m := FILLER.search(smell)):
        s.append(f"empty phrase: \"{m.group(0)}\"")
    if smell and (why := first_problem(smell)):
        s.append(why)
    if not re.search(r"\b(top|heart|middle|base)\b", smell, re.I):
        s.append("doesn't say top, heart or base")
    elif (why := wrong_tier(smell, counts)):
        s.append(why)
    if not accord:
        if not source:
            o.append("no source found")
        if a.get("from_source") is not True:
            o.append("model: origin not fully from the source")
        if (extra := unsupported(origin, source or "")):
            o.append("not in source: " + ", ".join(extra))
        if not origin or len(origin) > 700:
            o.append("empty or too long")
        if (m := CLAIM.search(origin)):
            o.append(f"claim about quantity: \"{m.group(0)}\"")
    return s, o


def job_texts(con, seen):
    """Every note with a page gets a text by itself: tried every night until one passes the checks (new notes
    included), with the tier taken from our own data. Never waits for a person; only a note that failed TODO_AFTER
    nights in a row is mentioned in the email."""
    import accords
    try:
        with open(os.path.join(BASE, "note_texts.json"), encoding="utf-8") as f:
            reviewed = {k: v for k, v in json.load(f).items() if isinstance(v, dict)}
    except FileNotFoundError:
        reviewed = {}
    done = set(reviewed)
    AUTO.execute("CREATE TABLE IF NOT EXISTS text_tries (key TEXT PRIMARY KEY, nights INTEGER NOT NULL, last TEXT NOT NULL)")
    want, tiers, pairs = {}, {}, {}
    for (data,) in con.execute("SELECT data FROM catalog WHERE confirmed >= ?", (PAGE_MIN_CONFIRMED,)):
        notes = json.loads(data)["notes"]
        here = [n["en"] for ns in notes.values() for n in ns if n.get("en") and n["confirmed"]]
        for tier, ns in notes.items():
            for n in ns:
                if n.get("en") and n["confirmed"]:
                    want[n["en"]] = want.get(n["en"], 0) + 1
                    tiers.setdefault(n["en"], {}).setdefault(tier, 0)
                    tiers[n["en"]][tier] += 1
                    for other in here:
                        if other != n["en"]:
                            pairs.setdefault(n["en"], {}).setdefault(other, 0)
                            pairs[n["en"]][other] += 1
    # Texts already online that say another tier than where the note sits in our perfumes: taken back (every night,
    # also when the data changes), and written again below.
    online = {k: o for k, s, o in AUTO.execute("SELECT key, smell, origin FROM note_text").fetchall()}
    for k, smell in AUTO.execute("SELECT key, smell FROM note_text").fetchall():
        why = wrong_tier(smell, tiers.get(k))
        if why:
            AUTO.execute("DELETE FROM note_text WHERE key=?", (k,))
            changed("note text taken back", k, why + " (written again)")
            online.pop(k)
    AUTO.commit()
    # Texts online whose first sentence can't stand alone (the extension shows only that): written again, and the
    # old text stays online until a new one passes every check.
    # Since 2026-11-27 also texts that open with general words, open like another note's text, or contradict the
    # note's accords (style_problems).
    opens = {k: opening(v.get("smell")) for k, v in reviewed.items()}
    opens.update({k: opening(smell) for k, smell in AUTO.execute("SELECT key, smell FROM note_text").fetchall()
                  if k not in reviewed})

    def others(k):
        return {o for n, o in opens.items() if n != k and o}

    redo = {k for k, smell in AUTO.execute("SELECT key, smell FROM note_text").fetchall()
            if k not in reviewed and (first_problem(smell) or style_problems(k, smell, others(k)))}
    accord_keys = ACCORD_NOTES | set(accords.FAMILIES)
    # Without a text, or online with the smell only (no origin yet, and one could exist). As with the houses, one that
    # keeps failing is left alone, but only while it has a text online.
    stuck = {k for (k,) in AUTO.execute("SELECT key FROM text_tries WHERE nights >= ?", (2 * TODO_AFTER,)) if k in online}
    new = [k for k in want if k not in done and k not in stuck
           and (k not in online or k in redo or (not online[k] and k not in accord_keys))]
    new = sorted(new, key=lambda k: (k in online, -want[k], k))[:TEXTS_PER_NIGHT]
    if not new:
        return f"texts: nothing new ({len(want)} notes with a page, {len(done & set(want)) + len(online)} have a text)", []
    rows, drafts, wrote = [], {}, 0
    for k in new:
        if out_of_time():
            break
        accord = k in accord_keys
        source, url = "", ""
        if not accord:
            try:
                src = wiki_intro(WIKI_TITLES.get(k, k[:1].upper() + k[1:]))
            except Exception as err:   # Wikipedia not reachable: this note again next night, the others go on
                print(f"llm review texts: {k} skipped ({err})", flush=True)
                continue
            if src:
                _, url, source = src
        tier, tier_short = tier_words(tiers.get(k))
        with_ = ", ".join(sorted(pairs.get(k, {}), key=lambda x: -pairs[k][x])[:6]) or "none yet"
        prompt = (ACCORD_PROMPT if accord else TEXT_PROMPT).format(
            note=k, tier=tier, tier_short=tier_short, pairs=with_, first_rule=FIRST_RULE, source=source or "(none found: leave origin empty)")
        taken = sorted(others(k))
        if taken:
            prompt += "\n\nOther notes' texts already open with these words; don't open the same way: " + "; ".join(taken[:60])
        best, feedback = None, ""
        for attempt in range(TRIES_PER_NIGHT):
            try:
                a = ask(prompt + feedback, attempt=attempt)
            except Exception as err:   # the model server failed once (HTTP 500): next attempt, or next night
                print(f"llm review texts: {k} attempt {attempt} failed ({err})", flush=True)
                continue
            smell = str(a.get("smell") or "").strip()
            origin = ACCORD_ORIGIN if accord else str(a.get("origin") or "").strip()
            s, o = text_checks(k, smell, origin, source, a, tiers.get(k), accord, others(k))
            if not s:   # only a text that passed the simple checks is worth the extra question
                fs, fo = fact_check(k, smell, origin if not o else "", accord)
                s, o = s + fs, o + fo
            # The next attempt hears what was wrong with this one.
            feedback = ("\n\nA checker found problems in an earlier answer: " + "; ".join(s + o)[:400]
                        + ". Write it again without those mistakes.") if s or o else ""
            score = (not s, not o)
            if best is None or score > best[0]:
                best = (score, smell, origin, s, o)
            if not s and not o:
                break
        if best is None:
            continue
        _, smell, origin, s, o = best
        drafts[k] = {"smell": smell, "origin": origin, "source": url, "problems": s + o}
        if not s:
            if o and k in online and k not in redo:   # it had the smell already and still no good origin: nothing new
                pass
            elif o and k in redo:   # a better smell; the origin that was online stays
                AUTO.execute("UPDATE note_text SET smell=?, night=? WHERE key=?", (smell, DAY, k))
                changed("note text", k, smell[:100] + " (smell rewritten: first sentence)")
                wrote += 1
            else:
                AUTO.execute("INSERT OR REPLACE INTO note_text (key, smell, origin, source, night) VALUES (?,?,?,?,?)",
                             (k, smell, "" if o else origin, url if not o else "", DAY))
                changed("note text", k, smell[:100] + (" (without origin: " + "; ".join(o) + ")" if o else ""))
                wrote += 1
        if not s and not (o and k in online and k not in redo):
            opens[k] = opening(smell)   # the next note tonight must not open the same way
        if s or (o and not accord):
            n = AUTO.execute("SELECT nights FROM text_tries WHERE key=?", (k,)).fetchone()
            n = (n[0] if n else 0) + 1
            AUTO.execute("INSERT OR REPLACE INTO text_tries (key, nights, last) VALUES (?,?,?)", (k, n, DAY))
            if s and n >= TODO_AFTER:
                todo("note text", k, f"no good text after {n} nights: " + "; ".join(s))
        else:
            AUTO.execute("DELETE FROM text_tries WHERE key=?", (k,))
        AUTO.commit()   # saved per note: a long night that stops halfway keeps what it wrote
        rows.append([k, smell, origin, "; ".join(s + o) or "ok", url])
    path = write_list("texts", "Note descriptions written tonight",
                      "Online by themselves when the smell text passed every check; the origin only when it passed too.",
                      ["Note", "Smells like", "Comes from", "Problems", "Source"], rows)
    with open(os.path.join(OUT, f"texts-{DAY}.json"), "w", encoding="utf-8") as f:
        json.dump(drafts, f, ensure_ascii=False, indent=2)
    os.chmod(os.path.join(OUT, f"texts-{DAY}.json"), 0o600)
    return f"texts: {len(rows)} notes tried, {wrote} texts online -> {path}", []


# ---------- 8. perfume houses ----------
BRANDS_PER_NIGHT = int(os.environ.get("LLM_BRANDS", "40"))
# Houses whose Wikipedia article has a title the guesses below don't find.
BRAND_TITLES = {"dior": "Dior", "armani": "Giorgio Armani S.p.A.", "rabanne": "Rabanne", "jean paul gaultier": "Jean Paul Gaultier",
                "hugo boss": "Hugo Boss", "yves saint laurent": "Yves Saint Laurent (brand)", "ysl": "Yves Saint Laurent (brand)",
                "chanel": "Chanel", "guerlain": "Guerlain", "lancome": "Lancôme", "valentino": "Valentino (fashion house)"}
HOUSE_WORDS = re.compile(r"perfum|fragrance|parfum|fashion|couture|luxury|cosmetic|designer|beauty", re.I)
BRAND_PROMPT = """You write a short introduction to a perfume house for a perfume website. Plain English for shoppers.
No marketing words.

House: {brand}
Source text (from Wikipedia):
\"\"\"{source}\"\"\"

Reply in JSON: {{"is_house": ..., "about": ..., "from_source": ...}}
- "is_house": true only if the source is about this perfume or fashion house, or about the designer who founded it
  and whose name it carries; false if it is about something else (a place, another company, someone else).
- "about": 1 or 2 sentences: who founded it, when and where, and what it is known for, as far as the source says.
  Use ONLY facts in the source. No prices, sales or staff numbers, no owners' deals, no claims such as "largest",
  "leading", "most famous", "iconic". If "is_house" is false, write "".
- "from_source": true if every fact in "about" is in the source text.

An example of the tone we want:
{{"is_house": true, "about": "A French fashion house founded by Coco Chanel in Paris in 1910. It is known for
women's clothing, handbags and perfumes such as Chanel No. 5.", "from_source": true}}"""
BRAND_CHECK_PROMPT = """Source text:
\"\"\"{source}\"\"\"

Text: "{about}"

Is every fact the text states (names, places, years, what the house makes) also in the source text?
The text is meant to be short: leaving out facts from the source is fine and is NOT a problem. Answer false only
when the text states something the source does not say, or says it differently.
Reply in JSON: {{"ok": true or false, "problem": "..."}}"""
BRAND_FILLER = re.compile(r"iconic|renowned|famous|prestigious|world-class|luxurious|exquisite|timeless|elegan|"
                          r"\bleading\b|\blargest\b|\bmost\b|\bbest\b|billion|million|revenue|\bsales\b|employ", re.I)


def brand_checks(about, source, a):
    """Problems with a house text; it goes online only without any."""
    p = []
    if a.get("is_house") is not True:
        p.append("source is not about this house")
    if a.get("from_source") is not True:
        p.append("model: not fully from the source")
    if not about or not 40 <= len(about) <= 400:
        p.append("empty, too short or too long")
    if (m := LINKY.search(about or "")):
        p.append(f"link or markup: \"{m.group(0)}\"")
    if (m := BRAND_FILLER.search(about or "")):
        p.append(f"empty or promotional word: \"{m.group(0)}\"")
    if (extra := unsupported(about or "", source or "")):
        p.append("not in source: " + ", ".join(extra))
    if len(re.findall(r"[.!?](?:\s+[A-Z]|\s*$)", about or "")) > 2:   # "Chanel No. 5" is no sentence end
        p.append("more than two sentences")
    return p


def brand_source(brand):
    """(url, intro) of the house's English Wikipedia article, or None: the first guess whose intro is about
    perfume, fashion or cosmetics (a brand name alone is often a person, a place or something else)."""
    key = catalog.plain(brand)
    guesses = ([BRAND_TITLES[key]] if key in BRAND_TITLES else []) + [
        f"{brand} (fashion house)", f"{brand} (company)", f"{brand} (brand)", f"{brand} (perfume)", brand]
    for title in guesses:
        src = wiki_intro(title)
        if src and HOUSE_WORDS.search(src[2][:1500]):
            return src[1], src[2][:2500]
    return None


def brand_slug(brand):
    return "-".join(catalog.plain(brand).split())[:80]   # as pages.slug: the brand page's address


def job_brands(con, seen):
    """Every house with a brand page gets a short text by itself: tried each night until one passes; after
    TODO_AFTER failed nights it is mentioned in the email, and a house Wikipedia has no article on is left alone."""
    AUTO.execute("CREATE TABLE IF NOT EXISTS brand_tries (key TEXT PRIMARY KEY, nights INTEGER NOT NULL, last TEXT NOT NULL)")
    count, names = {}, {}
    for (b,) in con.execute("SELECT brand FROM catalog WHERE confirmed >= ?", (PAGE_MIN_CONFIRMED,)):
        b = (b or "").strip()
        if b and brand_slug(b):
            k = brand_slug(b)
            count[k] = count.get(k, 0) + 1
            names.setdefault(k, b)
    have = {k for (k,) in AUTO.execute("SELECT key FROM brand_text")}
    tries = dict(AUTO.execute("SELECT key, nights FROM brand_tries").fetchall())
    new = [k for k in count if k not in have and tries.get(k, 0) < 2 * TODO_AFTER]
    new = sorted(new, key=lambda k: (tries.get(k, 0), -count[k], k))[:BRANDS_PER_NIGHT]
    if not new:
        return f"brands: nothing new ({len(count)} houses with a page, {len(have & set(count))} have a text)", []
    rows, wrote = [], 0
    until = share(10)
    for k in new:
        if out_of_time(until):
            break
        brand = names[k]
        try:
            src = brand_source(brand)
        except Exception as err:   # Wikipedia not reachable: this house again next night
            print(f"llm review brands: {brand} skipped ({err})", flush=True)
            continue
        problems, about, url = ["no Wikipedia article found"], "", ""
        if src:
            url, source = src
            prompt, feedback = BRAND_PROMPT.format(brand=brand, source=source), ""
            for attempt in range(TRIES_PER_NIGHT):
                try:
                    a = ask(prompt + feedback, attempt=attempt)
                except Exception as err:
                    print(f"llm review brands: {brand} attempt {attempt} failed ({err})", flush=True)
                    continue
                about = " ".join(str(a.get("about") or "").split())
                problems = brand_checks(about, source, a)
                if not problems:
                    try:
                        c = ask(BRAND_CHECK_PROMPT.format(source=source, about=about))
                        if c.get("ok") is not True:
                            problems = ["fact check: " + str(c.get("problem") or "not in source")[:150]]
                    except Exception:
                        problems = ["fact check failed to run"]
                if not problems:
                    break
                feedback = ("\n\nA checker found problems in an earlier answer: " + "; ".join(problems)[:400]
                            + ". Write it again without those mistakes.")
        if not problems:
            AUTO.execute("INSERT OR REPLACE INTO brand_text (key, name, about, source, night) VALUES (?,?,?,?,?)",
                         (k, brand, about, url, DAY))
            AUTO.execute("DELETE FROM brand_tries WHERE key=?", (k,))
            changed("brand text", brand, about[:200])
            wrote += 1
        else:
            n = tries.get(k, 0) + 1
            AUTO.execute("INSERT OR REPLACE INTO brand_tries (key, nights, last) VALUES (?,?,?)", (k, n, DAY))
            if n == TODO_AFTER and src:
                todo("brand text", brand, f"no good text after {n} nights: " + "; ".join(problems))
        AUTO.commit()   # saved per house
        rows.append([brand, about, "; ".join(problems) or "ok", url])
    path = write_list("brands", "Perfume house texts written tonight",
                      "Online by themselves when they passed every check against the Wikipedia intro.",
                      ["House", "Text", "Problems", "Source"], rows)
    return f"brands: {len(rows)} houses tried, {wrote} texts online -> {path}", []


# ---------- 8b. perfume house texts in the site's other languages ----------
# The languages the note descriptions have (langs/notes_<code>.json and Dutch); other languages show the English.
BRAND_LANGS = {"nl": "Dutch", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese",
               "pl": "Polish", "tr": "Turkish"}
BRAND_TR_PER_NIGHT = int(os.environ.get("LLM_BRAND_TR", "120"))
BRAND_TR_PROMPT = """Translate this short text about a perfume house for a perfume website into {language}.
Natural, plain {language} for shoppers, as a native writer would put it. Translate everything; keep the names of
people, houses and perfumes exactly as they are (place names in their usual {language} form), and every year and
number. Add nothing, leave nothing out.
{terms}
Text: "{about}"

Reply in JSON: {{"text": "..."}}"""
# The usual words for this kind of text, per language, and wrong words the model used (2026-12-04 test with
# qwen3:8b: Turkish "kokuşmaları" = "rotting" for fragrances, "modacık"; Dutch "modehuishouden", "een Frans
# parfum- en cosmeticaonderneming"; Polish "perfumeryczna"; Portuguese "maquiagem" is Brazilian, the dictionary
# is Portugal's).
BRAND_TR_TERMS = {
    "nl": ("parfumhuis, modehuis (het: 'een Frans modehuis'), cosmeticabedrijf (het: 'een Frans cosmeticabedrijf'), "
           "onderneming (de: 'een Franse onderneming'), geur / geuren, parfumlijn, opgericht door, dochteronderneming, "
           "cosmetica, make-up, huidverzorging, luxe-",
           "modehuishouden, ondernehmen"),
    "de": ("Parfumhaus, Modehaus, Kosmetikunternehmen, Duft / Düfte, Parfümlinie, gegründet von, Tochtergesellschaft, "
           "Kosmetik, Make-up, Hautpflege, Luxus-", "Modengeschäft, Duftwässer"),
    "fr": ("maison de parfum, maison de mode, entreprise de cosmétiques, parfum / parfums, ligne de parfums, fondée par, "
           "filiale, cosmétiques, maquillage, soins de la peau, de luxe", ""),
    "es": ("casa de perfumes, casa de moda, empresa de cosméticos, fragancia / fragancias, línea de fragancias, "
           "fundada por, filial, cosméticos, maquillaje, cuidado de la piel, de lujo", ""),
    "it": ("casa profumiera, casa di moda, azienda di cosmetici, fragranza / fragranze, linea di profumi, fondata da, "
           "filiale, cosmetici, trucco, cura della pelle, di lusso", "maison"),
    "pt": ("Portuguese as written in Portugal: casa de perfumes, casa de moda, empresa de cosméticos, fragrância / "
           "fragrâncias, linha de fragrâncias, fundada por, filial, cosméticos, maquilhagem, cuidados de pele, de luxo",
           "maquiagem (Brazilian)"),
    "pl": ("dom perfumeryjny, dom mody, firma kosmetyczna, zapach / zapachy, perfumy, linia zapachów, założony przez / "
           "założona przez (match the noun's gender), spółka zależna, kosmetyki, makijaż, pielęgnacja skóry, luksusowy",
           "perfumeryczna, dominka"),
    "tr": ("parfüm evi, moda evi, kozmetik şirketi, koku / kokular, parfüm / parfümler, parfüm serisi, ... tarafından "
           "kurulan, yan kuruluşu, kozmetik, makyaj, cilt bakımı, lüks",
           "kokuşma (means rotting), modacık, makeup"),
}


# Proofreading its own translation: in a test (2026-12-04) qwen3:8b fixed German and Italian agreement errors this
# way ("ein Parfumhaus, die" -> "das", "un azienda … fondato" -> "un'azienda … fondata") and left correct texts alone;
# it fixed nothing in Dutch. LanguageTool 6.6 (open source) caught none of these errors and was not kept.
BRAND_TR_PROOF = """Proofread this {language} text from a perfume website. Fix only real mistakes: grammar (articles,
gender and agreement of adjectives, nouns and verbs), wrong or non-existent words, and word order. Keep names,
numbers, meaning and style; change nothing that is already correct.

Text: "{text}"

Reply in JSON: {{"text": "the corrected text, or the same text when it was correct"}}"""


def proofread(text, language):
    """The model's corrected version of text, or text itself when the answer is unusable."""
    try:
        fixed = " ".join(str(ask(BRAND_TR_PROOF.format(language=language, text=text)).get("text") or "").split())
    except Exception:
        return text
    # A correction changes a few words; anything that changes the length a lot is a rewrite, not a fix.
    return fixed if fixed and 0.85 <= len(fixed) / max(len(text), 1) <= 1.15 else text


def back_check(about, text, language, same=None):
    """Problems found by translating text back into English and comparing it with the original (question: same, else
    BRAND_TR_SAME)."""
    try:
        back = " ".join(str(ask(BRAND_TR_BACK.format(language=language, text=text)).get("english") or "").split())
    except Exception:
        return ["back-translation failed to run"]
    if not back:
        return ["back-translation empty"]
    if sorted(re.findall(r"\d+", about)) != sorted(re.findall(r"\d+", back)):
        return [f"back-translation has other numbers: {back[:120]}"]
    try:
        c = ask((same or BRAND_TR_SAME).format(about=about, back=back, language=language))
    except Exception:
        return ["back-translation check failed to run"]
    if c.get("same") is not True:
        return [f"back-translation differs: {str(c.get('problem') or '')[:100]} (back: {back[:120]})"]
    return []


def brand_tr_terms(lang):
    use, avoid = BRAND_TR_TERMS.get(lang, ("", ""))
    return ((f"Usual words for this in {BRAND_LANGS[lang]}: {use}.\n" if use else "")
            + (f"Never use: {avoid}.\n" if avoid else ""))


# A second opinion that doesn't need the model to judge grammar in a language it writes less well: it translates its
# own text back into English without seeing the original, and then only compares two English texts.
BRAND_TR_BACK = """Back-translate this {language} text into plain English. Translate what it really says, word by
word in meaning; don't correct, improve or guess what was meant. An odd or wrong word stays odd or wrong in English.

Text: "{text}"

Reply in JSON: {{"english": "..."}}"""
BRAND_TR_SAME = """A: "{about}"
B: "{back}"

B was translated back into English from a {language} translation of A. Do A and B say the same thing: the same kind of
company, the same people, places, years and products, nothing added or missing? Different wording is fine; a different
meaning, or an odd, wrong or insulting word (for example "rotting" for fragrances, "household" for a fashion house) is
not. Reply in JSON: {{"same": true or false, "problem": "..."}}"""
BRAND_TR_CHECK = """English: "{about}"
{language}: "{text}"

Does the {language} text say exactly the same as the English: nothing added, nothing left out, no facts changed? Is it
written fully in {language} (names aside), with correct grammar (articles, gender, word endings) and only real
{language} words, as a native speaker would write it? Reply in JSON: {{"ok": true or false, "problem": "..."}}"""
# Spelling: every word of a translation has to be in the language's hunspell dictionary (names from the English text
# aside). Caught on the first run (2026-12-04): Dutch "ondernehmen" (German), Polish "dominka", Turkish "makeup".
# A language without a dictionary on the host is not translated (sudo apt install hunspell hunspell-nl …).
HUNSPELL_DIRS = ("/usr/share/hunspell", "/usr/share/myspell/dicts", "/usr/share/myspell")
HUNSPELL_DICT = {"nl": ("nl_NL", "nl"), "de": ("de_DE", "de_DE_frami"), "fr": ("fr_FR", "fr"), "es": ("es_ES", "es"),
                 "it": ("it_IT",), "pt": ("pt_PT", "pt_BR"), "pl": ("pl_PL",), "tr": ("tr_TR",)}
# Letters a translation into these languages may contain: Latin script only (the first run's Turkish text slid into Chinese).
NOT_LATIN = re.compile(r"[^\x00-ɏ\s’‘“”„«»–—…]")


# Good words the dictionaries lack (hunspell reports "Make-up" as "Make" and "up").
SPELL_OK = {"de": {"Make", "up"}, "nl": {"make", "up"}}


def hunspell_dict(lang):
    for name in HUNSPELL_DICT.get(lang, ()):
        for d in HUNSPELL_DIRS:
            if os.path.isfile(os.path.join(d, name + ".dic")):
                return os.path.join(d, name)
    return None


def misspelled(text, lang, keep):
    """Words of text the language's dictionary doesn't know, apart from words in keep (names, the English text).
    None when there is no dictionary or no hunspell."""
    import subprocess
    d = hunspell_dict(lang)
    if not d:
        return None
    try:
        out = subprocess.run(["hunspell", "-d", d, "-l"], input=text, capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    # hunspell reports words with what hangs on them ("L'Oréal.", "parfum-" in "parfum- en cosmetica"): judge the
    # word parts, and the parts again by themselves when punctuation was attached.
    keep_ = {w.lower() for w in re.findall(r"\w+", keep)}
    unknown, retry = set(), set()
    for w in out.split():
        parts = [x for x in re.findall(r"\w+", w) if not x.isdigit() and x.lower() not in keep_]
        if not parts:
            continue
        if re.fullmatch(r"\w+", w):
            unknown.add(w)
        else:
            retry.update(parts)
    if retry:
        try:
            out2 = subprocess.run(["hunspell", "-d", d, "-l"], input="\n".join(sorted(retry)), capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        unknown.update(out2.split())
    # German and Dutch glue words together ("Parfümlinie", "luxemodehuis"): hunspell lacks most such compounds, so a
    # word counts as known when it splits into two known words (with a linking s or e allowed).
    if lang in ("de", "nl") and unknown:
        splits = {}
        for w in unknown:
            for i in range(3, len(w) - 2):
                a, b = w[:i], w[i:]
                b = b[:1].upper() + b[1:] if lang == "de" else b
                cands = [(a, b)] + ([(a[:-1], b)] if a[-1:] in "se" and len(a) > 3 else [])
                splits.setdefault(w, []).extend(cands)
        parts = sorted({x for c in splits.values() for pair in c for x in pair})
        try:
            out3 = subprocess.run(["hunspell", "-d", d, "-l"], input="\n".join(parts), capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        bad = set(out3.split())
        unknown = {w for w in unknown if not any(a not in bad and b not in bad for a, b in splits.get(w, []))}
    unknown -= SPELL_OK.get(lang, set())
    return sorted(unknown)


# Dutch adjective endings after "een", which neither qwen model hears (2026-12-04: "een Amerikaanse luxe modehuis",
# "een Frans parfum- en cosmeticaonderneming"): no -e before a het-word, an -e before a de-word. Only the nouns and
# adjectives these texts use; the noun is matched by its last part, so compounds count too.
NL_HET = r"(?:huis|bedrijf|merk|label|concern|imperium|atelier)"
NL_DE = r"(?:onderneming|firma|maatschappij|lijn|collectie|keten|groep|dochter)"
NL_ADJ = (r"(?:Frans|Amerikaans|Italiaans|Brits|Engels|Spaans|Duits|Japans|Zwitsers|Nederlands|Belgisch|Libanees|"
          r"Arabisch|Russisch|Zweeds|Deens|Portugees|Grieks|Indiaas|Koreaans|Chinees|Canadees|Australisch|Turks|"
          r"Pools|groot|klein|bekend|onafhankelijk|internationaal|exclusief|oud|jong|nieuw|luxueus|beroemd)")
# The forms with -e (spelling changes: groot -> grote, Libanees -> Libanese, exclusief -> exclusieve).
NL_ADJ_E = (r"(?:Franse|Amerikaanse|Italiaanse|Britse|Engelse|Spaanse|Duitse|Japanse|Zwitserse|Nederlandse|Belgische|"
            r"Libanese|Arabische|Russische|Zweedse|Deense|Portugese|Griekse|Indiase|Koreaanse|Chinese|Canadese|"
            r"Australische|Turkse|Poolse|grote|kleine|bekende|onafhankelijke|internationale|exclusieve|oude|jonge|"
            r"nieuwe|luxueuze|beroemde)")


def nl_agreement(text):
    p = []
    for m in re.finditer(rf"\been ((?:{NL_ADJ_E}|luxe)\s+(?:(?:luxe|{NL_ADJ_E})\s+)*[\w-]*{NL_HET})\b", text, re.I):
        if re.match(rf"{NL_ADJ_E}\b", m.group(1), re.I):
            p.append(f"Dutch: no -e before a het-word: een {m.group(1)}")
    for m in re.finditer(rf"\been ({NL_ADJ}\s+(?:[\w]+-\s+en\s+)?[\w-]*{NL_DE})\b", text, re.I):
        p.append(f"Dutch: -e before a de-word: een {m.group(1)}")
    return p


def brand_tr_checks(about, text, brand, lang="", names=True):
    """Problems with a translated house text (or note text: names=False, place names are translated there); it goes
    online only without any."""
    p = nl_agreement(text or "") if lang == "nl" else []
    if not text or text == about:
        p.append("empty or not translated")
    elif not 0.6 <= len(text) / max(len(about), 1) <= 1.9:
        p.append("much shorter or longer than the English")
    if sorted(re.findall(r"\d+", about)) != sorted(re.findall(r"\d+", text or "")):
        p.append("years or numbers differ")
    if brand.lower() not in (text or "").lower() and brand.lower() in about.lower():
        p.append("house name missing")
    # People's names stay as they are ("Coco Chanel", "Mario Prada"): two capitalised words in a row in the English.
    for name in (re.findall(r"\b[A-Z][a-zé]+(?: [A-Z][a-zé]+)+\b", about) if names else []):
        if name not in (text or "") and not re.match(r"(It|The|A|An) ", name):
            p.append(f"name changed: {name}")
    if (m := LINKY.search(text or "")):
        p.append(f"link or markup: \"{m.group(0)}\"")
    if (m := NOT_LATIN.search(text or "")):
        p.append(f"letters of another script: \"{m.group(0)}\"")
    return p


TR_TRIES = 3   # runs a translation may fail before it is left alone (until its English text changes)
NOT_COUNTED = re.compile(r"(origin: )?(model failed|check failed|back-translation (check )?failed|no spelling dictionary)")


def tr_given_up(kind):
    """{(key, lang, hash of the English text)} of the translations that failed TR_TRIES runs: without this the same
    texts failed run after run and the ones behind them never got a turn (2026-12-15)."""
    AUTO.execute("CREATE TABLE IF NOT EXISTS tr_tries (kind TEXT NOT NULL, key TEXT NOT NULL, lang TEXT NOT NULL, "
                 "h TEXT NOT NULL, runs INTEGER NOT NULL, PRIMARY KEY (kind, key, lang, h))")
    return set(AUTO.execute("SELECT key, lang, h FROM tr_tries WHERE kind=? AND runs>=?", (kind, TR_TRIES)))


def tr_result(kind, key, lang, h, problems):
    """Count a failed run, or forget the earlier ones after a success. A model that didn't answer doesn't count."""
    if not problems:
        AUTO.execute("DELETE FROM tr_tries WHERE kind=? AND key=? AND lang=?", (kind, key, lang))
    elif not any(NOT_COUNTED.match(p) for p in problems):
        AUTO.execute("INSERT INTO tr_tries VALUES (?,?,?,?,1) ON CONFLICT DO UPDATE SET runs=runs+1", (kind, key, lang, h))
    AUTO.commit()


def job_brands_tr(con, seen):
    """Each house text in BRAND_LANGS, translated by the model and checked (numbers, names, length, then a second
    question whether it says the same); a translation of an older English text is redone."""
    texts = list(AUTO.execute("SELECT key, name, about FROM brand_text"))
    done = {(k, l): h for k, l, h in AUTO.execute("SELECT key, lang, h FROM brand_text_tr")}
    # Stored translations are checked again with the current checks (they get stricter); one that fails is redone.
    stored = {(k, l): t for k, l, t in AUTO.execute("SELECT key, lang, about FROM brand_text_tr")}
    names = {k: b for k, b, _ in texts}
    for (k, l), t in stored.items():
        en = next((a for kk, _, a in texts if kk == k), "")
        bad = misspelled(t, l, en + " " + names.get(k, ""))
        if brand_tr_checks(en, t, names.get(k, ""), l) or bad is None or bad:
            done.pop((k, l), None)
    given_up = tr_given_up("brand")
    todo_ = [(k, b, a, l) for k, b, a in texts for l in BRAND_LANGS
             if done.get((k, l)) != maintenance.brand_hash(a) and (k, l, maintenance.brand_hash(a)) not in given_up]
    if not todo_:
        return f"brand translations: nothing new ({len(texts)} texts)", []
    rows, wrote = [], 0
    until = share(15)
    for k, brand, about, lang in todo_[:BRAND_TR_PER_NIGHT]:
        if out_of_time(until):
            break
        language, text, problems = BRAND_LANGS[lang], "", ["not tried"]
        for attempt in range(TRIES_PER_NIGHT):
            try:
                text = " ".join(str(ask(BRAND_TR_PROMPT.format(language=language, about=about, terms=brand_tr_terms(lang)),
                                        attempt=attempt).get("text") or "").split())
            except Exception as err:
                problems = [f"model failed ({err})"]
                continue
            if text:
                text = proofread(text, language)
            problems = brand_tr_checks(about, text, brand, lang)
            if not problems:
                bad = misspelled(text, lang, about + " " + brand)
                if bad is None:
                    problems = ["no spelling dictionary for this language on the server"]
                elif bad:
                    problems = ["not in the dictionary: " + ", ".join(bad[:6])]
            if not problems:
                problems = back_check(about, text, language)
            if not problems:
                try:
                    c = ask(BRAND_TR_CHECK.format(about=about, language=language, text=text))
                    if c.get("ok") is not True:
                        problems = ["check: " + str(c.get("problem") or "not the same")[:150]]
                except Exception:
                    problems = ["check failed to run"]
            if not problems:
                break
        if not problems:
            AUTO.execute("INSERT OR REPLACE INTO brand_text_tr (key, lang, about, h, night) VALUES (?,?,?,?,?)",
                         (k, lang, text, maintenance.brand_hash(about), DAY))
            changed("brand text " + lang, brand, text[:200])
            wrote += 1
            AUTO.commit()
        elif (k, lang) in stored:   # an older translation that fails today's checks: the page shows English again
            AUTO.execute("DELETE FROM brand_text_tr WHERE key=? AND lang=?", (k, lang))
            changed("brand text " + lang + " taken offline", brand, "; ".join(problems)[:200])
            AUTO.commit()
        tr_result("brand", k, lang, maintenance.brand_hash(about), problems)
        rows.append([brand, lang, text, "; ".join(problems) or "ok"])
    path = write_list("brands-tr", "Perfume house texts translated tonight",
                      f"Online by themselves when they passed every check; the others show the English and get {TR_TRIES} runs.",
                      ["House", "Language", "Text", "Problems"], rows)
    return f"brand translations: {len(rows)} tried, {wrote} online -> {path}", []


# ---------- 8c. note descriptions in the site's other languages ----------
# The note texts the job writes (job_texts) and new hand-written ones were only ever in English; langs/notes_<code>.json
# (2026-11-30) covers the texts of that day. This translates the rest, with the same checks as the house texts.
NOTE_TR_PER_NIGHT = int(os.environ.get("LLM_NOTE_TR", "200"))
NOTE_TR_PROMPT = """Translate this short text from a perfume website's page about the note "{note}" into {language}.
Natural, plain {language} for perfume lovers, as a native writer would put it. Perfume words as perfumers in that
language use them (top note, heart note, base note, accord). Translate everything; keep Latin plant names, names and
every number exactly as they are. Add nothing, leave nothing out.

Text: "{text}"

Reply in JSON: {{"text": "..."}}"""
NOTE_TR_SAME = """A: "{about}"
B: "{back}"

B was translated back into English from a {language} translation of A, a text about a perfume note. Do A and B say the
same thing: the same smell, the same plant, place, years and facts, nothing added or missing? Different wording is
fine; a different meaning, or an odd, wrong or insulting word, is not. Reply in JSON: {{"same": true or false, "problem": "..."}}"""


def note_tr_one(note, en, lang):
    """(text, problems) for one English text (a smell or an origin) translated into lang."""
    language, text, problems = BRAND_LANGS[lang], "", ["not tried"]
    for attempt in range(TRIES_PER_NIGHT):
        try:
            text = " ".join(str(ask(NOTE_TR_PROMPT.format(note=note, language=language, text=en), attempt=attempt)
                                .get("text") or "").split())
        except Exception as err:
            problems = [f"model failed ({err})"]
            continue
        if text:
            text = proofread(text, language)
        problems = brand_tr_checks(en, text, "", lang, names=False)
        if not problems:
            bad = misspelled(text, lang, en + " " + note)
            if bad is None:
                problems = ["no spelling dictionary for this language on the server"]
            elif bad:
                problems = ["not in the dictionary: " + ", ".join(bad[:6])]
        if not problems:
            problems = back_check(en, text, language, NOTE_TR_SAME)
        if not problems:
            try:
                c = ask(BRAND_TR_CHECK.format(about=en, language=language, text=text))
                if c.get("ok") is not True:
                    problems = ["check: " + str(c.get("problem") or "not the same")[:150]]
            except Exception:
                problems = ["check failed to run"]
        if not problems:
            break
    return text, problems


def job_notes_tr(con, seen):
    """Each note description (hand-written in note_texts.json, else the job's) in BRAND_LANGS, unless that language
    already has it for the current English text (by hand, or langs/notes_<code>.json). Smell and origin are
    translated and checked separately; both must pass. A translation of an older English text is redone. The notes
    on the most perfumes come first."""
    try:
        with open(os.path.join(BASE, "note_texts.json"), encoding="utf-8") as f:
            texts = {k: v for k, v in json.load(f).items() if isinstance(v, dict) and not k.startswith("_")}
    except FileNotFoundError:
        texts = {}
    for k, sm, o in AUTO.execute("SELECT key, smell, origin FROM note_text"):
        texts.setdefault(k, {"smell": sm, "origin": o})
    static = {}
    for lang in BRAND_LANGS:
        try:
            with open(os.path.join(BASE, "langs", f"notes_{lang}.json"), encoding="utf-8") as f:
                static[lang] = json.load(f).get("texts", {})
        except (FileNotFoundError, ValueError):
            static[lang] = {}
    done = {(k, l): h for k, l, h in AUTO.execute("SELECT key, lang, h FROM note_text_tr")}
    count = {}
    for (data,) in (con.execute("SELECT data FROM catalog WHERE confirmed >= ?", (PAGE_MIN_CONFIRMED,)) if con else []):
        for ns in json.loads(data)["notes"].values():
            for n in ns:
                if n.get("en") and n["confirmed"]:
                    count[n["en"]] = count.get(n["en"], 0) + 1
    given_up = tr_given_up("note")
    todo_ = []
    for k in sorted(texts, key=lambda k: (-count.get(k, 0), k)):
        t = texts[k]
        if not t.get("smell"):
            continue
        h = maintenance.note_hash(t)
        for lang in BRAND_LANGS:
            if t.get(f"smell_{lang}") or (static[lang].get(k) or {}).get("h") == h or done.get((k, lang)) == h or (k, lang, h) in given_up:
                continue
            todo_.append((k, t, h, lang))
    if not todo_:
        return f"note translations: nothing new ({len(texts)} texts)", []
    rows, wrote = [], 0
    until = share(20)
    for k, t, h, lang in todo_[:NOTE_TR_PER_NIGHT]:
        if out_of_time(until):
            break
        smell, problems = note_tr_one(k, t["smell"], lang)
        origin, p2 = (note_tr_one(k, t["origin"], lang) if t.get("origin") else ("", []))
        problems = problems + [f"origin: {x}" for x in p2]
        if not problems:
            AUTO.execute("INSERT OR REPLACE INTO note_text_tr (key, lang, smell, origin, h, night) VALUES (?,?,?,?,?,?)",
                         (k, lang, smell, origin, h, DAY))
            changed("note text " + lang, k, smell[:200])
            wrote += 1
            AUTO.commit()
        tr_result("note", k, lang, h, problems)
        rows.append([k, lang, smell + (" / " + origin if origin else ""), "; ".join(problems) or "ok"])
    path = write_list("notes-tr", "Note texts translated tonight",
                      f"Online by themselves when they passed every check; the others show the English and get {TR_TRIES} runs.",
                      ["Note", "Language", "Text", "Problems"], rows)
    return f"note translations: {len(rows)} tried, {wrote} online ({len(todo_)} waiting) -> {path}", []


# ---------- 6. bottle photos from Wikimedia Commons ----------
def job_photos(con, seen):
    """No model needed: for published perfumes without a bottle photo, free photos on Wikimedia Commons that match
    the brand and name. Only a list: a person checks it's the right perfume and bottle (not an older version or
    another concentration) and adds the good ones to server/perfume_photos.json."""
    import notephotos
    try:
        with open(os.path.join(BASE, "perfume_photos.json"), encoding="utf-8") as f:
            done = set(json.load(f))
    except FileNotFoundError:
        done = set()
    have = {r[0] for r in con.execute("SELECT gtin FROM page_images WHERE file IS NOT NULL")} if \
        con.execute("SELECT 1 FROM sqlite_master WHERE name='page_images'").fetchone() else set()
    todo = []
    for pid, brand, name, data in con.execute("SELECT id, brand, name, data FROM catalog WHERE confirmed >= ?", (PAGE_MIN_CONFIRMED,)):
        gtins = json.loads(data).get("gtins", [])
        if pid in done or pid in seen or "c-" + pid in have or any(g in have for g in gtins):
            continue
        todo.append((pid, brand, name))
    rows, asked = [], []
    for pid, brand, name in todo[:20]:
        asked.append(pid)
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srnamespace": 6, "srlimit": 8, "format": "json",
                                    "srsearch": f'"{name}" {brand} perfume'})
        req = urllib.request.Request(f"https://commons.wikimedia.org/w/api.php?{q}", headers={"User-Agent": notephotos.USER_AGENT})
        time.sleep(1)   # be gentle with the Commons API
        with urllib.request.urlopen(req, timeout=30) as r:
            answer = json.loads(r.read())
        if "query" not in answer:   # an error or a "slow down" answer: try this perfume again next night
            asked.pop()
            rows.append([f"{brand} {name}", "—", "—", "search failed: " + str(answer.get("error", {}).get("code", "?")), ""])
            continue
        hits = [h["title"].removeprefix("File:") for h in answer["query"]["search"]]
        hits = [h for h in hits if re.search(r"\.(jpe?g|png|webp|tiff?)$", h, re.I)]
        free = notephotos.commons_info(hits) if hits else {}
        if not free:
            rows.append([f"{brand} {name}", "—", "—", "no free photo found", ""])
        for file, info in list(free.items())[:3]:
            rows.append([f"{brand} {name}", f"[{file}]({info['page']})", info["license"], info["artist"][:40],
                         f'"{pid}": "{file}"'])
    if not rows:
        return "photos: nothing new", []
    path = write_list("photos", "Bottle photos to review (Wikimedia Commons)",
                      "Free licences only. Open each link and check it is this perfume (same version and bottle).\n"
                      "Good ones: copy the last column into server/perfume_photos.json and deploy.",
                      ["Perfume", "Commons file", "Licence", "Maker", "Line for perfume_photos.json"], rows)
    return f"photos: {len(asked)} perfumes checked -> {path}", asked


# ---------- 5. shops people added themselves ----------
def job_shops(con, seen):
    """No model needed: the domains users added as their own shop (opt-in, see app.add_suggestions), with how
    many installs added each. New ones are listed; popular ones are candidates for the built-in list."""
    try:
        rows = con.execute("SELECT domain, COUNT(*) FROM shop_suggestions GROUP BY domain ORDER BY COUNT(*) DESC, domain").fetchall()
    except sqlite3.OperationalError:   # table not there yet
        return "shops: no table yet", []
    new = [(d, n) for d, n in rows if f"{d}:{n}" not in seen]
    if not new:
        return f"shops: nothing new ({len(rows)} domains)", []
    path = write_list("shops", "Shops people added themselves",
                      "Domains only, from users who share. Popular ones can go into server/shops.txt (the extension\n"
                      "offers them without an update; manifest.json stays frozen); check first that it sells perfume and shows product data.",
                      ["Domain", "Installs"], new)
    return f"shops: {len(new)} new or grown -> {path}", [f"{d}:{n}" for d, n in new]


# ---------- 7. names the gate held (gate.py) ----------
GATE_NAME_PROMPT = """A perfume name taken from a web shop's product title still has leftovers that are not part of
the perfume's own name: a colour or size option, packaging words, brackets, loose dashes, or the brand repeated.
Brand: "{brand}". What our check found: {problems}.
Remove only those leftovers. Never add, translate, respell or reorder words. Keep versions such as "Intense",
"Elixir", "Absolu", "Le Parfum", "Pour Homme", "Night". If nothing should be removed, return the name unchanged.
If the name is written in capitals, write it the way the brand writes it in running text ("OUD FOR GREATNESS" ->
"Oud for Greatness"), changing only capital letters; keep real abbreviations (such as "XJ" or "EDP") in capitals.
Reply in JSON: {{"clean": "the name without the leftovers"}}

Name: "{name}\""""


def job_gate(con, seen):
    """Names the gate held: the model may leave words out and write capitals normally (never other changes; gate.fix_ok),
    and the result must pass the gate's own
    name check. Stored in auto.db name_fix; the gate checks it again before a page uses it."""
    import gate
    try:
        items = con.execute("SELECT id, kind, value FROM gate_review WHERE kind IN ('new', 'name')").fetchall()
    except sqlite3.Error:
        return "gate names: no review list yet", []
    done = dict(AUTO.execute("SELECT id, before FROM name_fix"))
    asked, fixed = [], 0
    for pid, kind, value in items[:MAX_ITEMS]:
        row = con.execute("SELECT brand, name FROM catalog WHERE id=?", (pid,)).fetchone()
        if not row:
            continue
        brand, name = row
        problems = gate.name_problems(name, brand)
        if not problems or done.get(pid) == name or f"gate:{pid}:{name}" in seen:
            continue
        asked.append(f"gate:{pid}:{name}")
        a = ask(GATE_NAME_PROMPT.format(brand=brand, problems="; ".join(problems), name=name))
        if "two perfumes joined (×)" in problems:   # leaving one half out would make it the other perfume
            todo("name the gate held", f"{brand} {name}", "; ".join(problems))
            continue
        answer = " ".join(str(a.get("clean") or "").split())
        clean = gate.keep_words(name, answer)
        if clean and answer.casefold() == clean.casefold():   # the model's capitals; the letters themselves stay the shop's
            clean = answer
        removed = set(catalog.plain(name).split()) - set(catalog.plain(clean).split())
        if (not clean or not gate.fix_ok(name, clean) or gate.name_problems(clean, brand)
                or removed & VERSION_WORDS):
            todo("name the gate held", f"{brand} {name}", "; ".join(problems) + (f" (the model suggested “{clean}”, not safe)" if clean else ""))
            continue
        AUTO.execute("INSERT OR REPLACE INTO name_fix (id, name, before, night) VALUES (?,?,?,?)", (pid, clean, name, DAY))
        changed("name cleaned", f"{brand} {name}", f"→ {clean}")
        fixed += 1
    return f"gate names: {len(asked)} held names asked, {fixed} cleaned", asked


def undo(night):
    """Take back what the job fixed itself in one night: `python3 llm_review.py --undo 2026-11-26`. The catalog
    follows at its next hourly rebuild."""
    con = maintenance.open_rw(os.path.join(os.path.dirname(DB), "auto.db"))
    n = con.execute("DELETE FROM note_alias WHERE night=?", (night,)).rowcount
    t = con.execute("DELETE FROM note_text WHERE night=?", (night,)).rowcount
    f = con.execute("DELETE FROM name_fix WHERE night=?", (night,)).rowcount
    b = con.execute("DELETE FROM brand_text WHERE night=?", (night,)).rowcount
    b += con.execute("DELETE FROM brand_text_tr WHERE night=?", (night,)).rowcount
    b += con.execute("DELETE FROM note_text_tr WHERE night=?", (night,)).rowcount
    con.execute("INSERT INTO changes (night, kind, item, detail) VALUES (?,?,?,?)",
                (DAY, "undo", night, f"{n} note names, {t} note texts, {f} perfume names and {b} brand texts taken back"))
    con.commit()
    con.close()
    print(f"llm review undo {night}: {n} note names, {t} note texts, {f} perfume names and {b} brand texts taken back", flush=True)


def main():
    global AUTO, DEADLINE
    DEADLINE = time.time() + RUN_MINUTES * 60   # from the start of this run, not from when the module was loaded
    if not os.path.isfile(DB):
        raise RuntimeError(f"database not found: {DB}")
    auto_path = os.path.join(os.path.dirname(DB), "auto.db")
    AUTO = maintenance.open_rw(auto_path)
    os.chmod(auto_path, 0o644)   # the API (another user in its container) only reads it
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    seen_file = os.path.join(OUT, "seen.json")
    seen = json.load(open(seen_file)) if os.path.exists(seen_file) else {}
    if isinstance(seen, list):   # the first version only had note names
        seen = {"notes": seen}
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    failed = []
    try:
        # The gate's held names first: a few minutes, and they keep perfumes off the site. The note texts take hours.
        for name, job in (("gate", job_gate), ("notes", job_notes), ("obf", job_obf), ("names", job_names), ("shops", job_shops), ("photos", job_photos), ("brands", job_brands), ("brands_tr", job_brands_tr), ("notes_tr", job_notes_tr), ("texts", job_texts)):
            try:
                line, asked = job(con, set(seen.get(name, [])))
            except Exception as e:   # one job failing doesn't stop the others (what it fixed so far is kept)
                AUTO.commit()
                failed.append(f"{name}: {e}")
                continue
            AUTO.commit()
            seen[name] = sorted(set(seen.get(name, [])) | set(asked))
            with open(seen_file + ".tmp", "w") as f:
                json.dump(seen, f)
            os.replace(seen_file + ".tmp", seen_file)
            print(f"llm review {line}", flush=True)
        if out_of_time():
            print(f"llm review: stopped at the {RUN_MINUTES}-minute limit; the rest comes first next run", flush=True)
    finally:
        con.close()
        AUTO.close()
        unload()
    if failed:
        raise RuntimeError("; ".join(failed))


if __name__ == "__main__":
    try:
        if len(sys.argv) == 3 and sys.argv[1] == "--undo" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", sys.argv[2]):
            undo(sys.argv[2])
        else:
            main()
    except Exception as e:
        print(f"llm review FAILED: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
