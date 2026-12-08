"""What the nightly maintenance job (llm_review.py, on the host) fixed by itself, kept apart from the main database.

The job writes data/auto.db; the API only reads it:
- note_alias: a shop's spelling of a note that the dictionary (catalog.NOTE_WORDS) didn't know, mapped to a note it
  does know ("kardemon" -> cardamom). Only ever to an existing note; catalog.note_key uses them.
- note_text:  a description for a note page, written from the Wikipedia intro and checked against it; note_texts.json
  (reviewed by hand) wins over it.
- brand_text: one or two sentences about a perfume house for its brand page, written from its Wikipedia intro and
  checked against it.
- brand_text_tr: that text in the site's other languages, translated by the job and checked; `h` is the hash of
  the English it was made from (brand_hash), so a changed English text is shown in English until translated again.
- note_text_tr: a note description (note_text or note_texts.json) in the site's other languages, translated by the
  job and checked; `h` is the hash of the English it was made from (pages.text_hash), like brand_text_tr.
- name_fix:   a cleaner displayed name for a perfume the gate (gate.py) held, with words left out only
  ("Olfactories - Compulsion - Neutral" -> "Olfactories Compulsion"); the gate checks it again before using it.
- changes:    a log of every change, per night (llm_review.py --undo NIGHT takes a night back).
- todo:       what the job didn't dare to fix itself (possible duplicates, possible non-perfumes), for the weekly email.
Nothing here is personal: note names, perfume names and counts.
"""
import datetime
import hashlib
import os
import sqlite3

AUTO_DB = os.environ.get("AUTO_DB", os.path.join(os.path.dirname(os.environ.get("DB_PATH", "/data/prices.db")), "auto.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS note_alias (word TEXT PRIMARY KEY, canon TEXT NOT NULL, night TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS note_text (key TEXT PRIMARY KEY, smell TEXT NOT NULL, origin TEXT NOT NULL,
    source TEXT NOT NULL, night TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes (night TEXT NOT NULL, kind TEXT NOT NULL, item TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS brand_text (key TEXT PRIMARY KEY, name TEXT NOT NULL, about TEXT NOT NULL, source TEXT NOT NULL,
    night TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS brand_text_tr (key TEXT NOT NULL, lang TEXT NOT NULL, about TEXT NOT NULL, h TEXT NOT NULL,
    night TEXT NOT NULL, PRIMARY KEY (key, lang));
CREATE TABLE IF NOT EXISTS note_text_tr (key TEXT NOT NULL, lang TEXT NOT NULL, smell TEXT NOT NULL, origin TEXT NOT NULL,
    h TEXT NOT NULL, night TEXT NOT NULL, PRIMARY KEY (key, lang));
CREATE TABLE IF NOT EXISTS name_fix (id TEXT PRIMARY KEY, name TEXT NOT NULL, before TEXT NOT NULL, night TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS todo (night TEXT NOT NULL, kind TEXT NOT NULL, item TEXT NOT NULL, detail TEXT NOT NULL,
    PRIMARY KEY (kind, item));
"""


def open_rw(path=None):
    """The job's own connection (on the host)."""
    con = sqlite3.connect(path or AUTO_DB)
    con.executescript(SCHEMA)
    return con


def _ro(path=None):
    path = path or AUTO_DB
    if not os.path.exists(path):
        return None
    try:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None


def aliases(path=None):
    """{shop spelling key: known note} learned by the job; {} when there's nothing (yet)."""
    con = _ro(path)
    if not con:
        return {}
    try:
        return dict(con.execute("SELECT word, canon FROM note_alias"))
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def name_fixes(path=None):
    """{perfume id: cleaner name} from the job; gate.py only uses one that leaves words out and passes its checks."""
    con = _ro(path)
    if not con:
        return {}
    try:
        return dict(con.execute("SELECT id, name FROM name_fix"))
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def texts(path=None):
    """{note: {smell, origin, source, sourceName, license}} written by the job."""
    con = _ro(path)
    if not con:
        return {}
    try:
        return {k: {"smell": s, "origin": o, "source": src, "sourceName": "Wikipedia", "license": "CC BY-SA 4.0", "auto": True}
                for k, s, o, src in con.execute("SELECT key, smell, origin, source FROM note_text")}
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def note_hash(text):
    """Which English note text (smell + origin) a translation was made from; the same as pages.text_hash."""
    return hashlib.sha1(((text.get("smell") or "") + "\n" + (text.get("origin") or "")).encode()).hexdigest()[:10]


def note_translations(path=None):
    """{(note, lang): {smell, origin, h}} written by the job; whether h still matches is for the reader to check."""
    con = _ro(path)
    if not con:
        return {}
    try:
        return {(k, l): {"smell": s, "origin": o, "h": h}
                for k, l, s, o, h in con.execute("SELECT key, lang, smell, origin, h FROM note_text_tr")}
    except sqlite3.Error:   # an auto.db from before the note translations
        return {}
    finally:
        con.close()


def brand_hash(about):
    """Which English house text a translation was made from."""
    return hashlib.sha1((about or "").encode()).hexdigest()[:10]


def brand_texts(path=None):
    """{brand slug: {about, source, sourceName, license, tr: {lang: text}}} written by the job; tr only holds
    translations of the current English text."""
    con = _ro(path)
    if not con:
        return {}
    try:
        out = {k: {"about": a, "source": src, "sourceName": "Wikipedia", "license": "CC BY-SA 4.0", "tr": {}}
               for k, a, src in con.execute("SELECT key, about, source FROM brand_text")}
        try:
            for k, lang, a, h in con.execute("SELECT key, lang, about, h FROM brand_text_tr"):
                if k in out and h == brand_hash(out[k]["about"]):
                    out[k]["tr"][lang] = a
        except sqlite3.Error:   # an auto.db from before the translations
            pass
        return out
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def week(path=None, today=None, days=7):
    """What the job did in the last 7 nights and what it left for a person: for GET /maintenance/week (the
    Worker's weekly email)."""
    today = today or datetime.date.today()
    # days=1: the runs since the last morning email. The 00:00 Dutch run is 23:00 UTC, filed under the day before.
    since = (today - datetime.timedelta(days=days)).isoformat()
    out = {"since": since, "changes": [], "todo": []}
    con = _ro(path)
    if not con:
        return out
    try:
        out["changes"] = [dict(zip(("night", "kind", "item", "detail"), r)) for r in con.execute(
            "SELECT night, kind, item, detail FROM changes WHERE night >= ? ORDER BY night, kind, item", (since,))]
        out["todo"] = [dict(zip(("night", "kind", "item", "detail"), r)) for r in con.execute(
            "SELECT night, kind, item, detail FROM todo WHERE night >= ? ORDER BY kind, night, item LIMIT 60", (since,))]
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return out
