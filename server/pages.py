"""Public web pages for the open perfume database, in English and Dutch (/nl/…):
/database, /database/search, /perfume/<id>-<slug>, /note/<slug>, /notes, /brand/<slug>.

Only perfumes that are worth a page get one: at least PAGE_MIN_CONFIRMED notes confirmed by two or more
shops (catalog.CONFIRM_SHOPS). Everything else answers 404, so search engines never see near-empty pages.
A note gets a page once it is confirmed in at least one published perfume and has an English name; a brand
once it has a published perfume.

What a page shows comes only from our own data: the catalog (shop facts + Open Beauty Facts), the
anonymous price reports (app.stats and the daily lows), texts written by AI (note_texts.json and
brand_texts.json, translations in langs/) and bottle photos from Open
Beauty Facts (CC BY-SA, cached under IMG_DIR, see refresh_images). Nothing from Fragrantica, which is only
linked to.

All values are escaped with html.escape. Links are root-relative, so the pages work on any host that
forwards these paths to the API; <link rel="canonical"> and the hreflang links use PAGES_BASE. The pages run
no scripts (the JSON-LD block is data).
"""
import difflib
import hashlib
import itertools
import html
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date

import catalog
import gate
import obf
import accords
import regions
import notephotos
import views
import lifecycle
import votes
import related

PAGE_MIN_CONFIRMED = int(os.environ.get("PAGE_MIN_CONFIRMED", "3"))
BASE = os.environ.get("PAGES_BASE", "https://fragrancenotes.app").rstrip("/")
SITE = "https://fragrancenotes.app/"
STORE = "https://chromewebstore.google.com/detail/fragrance-notes/hhhiolpcmkdkegcmjmpglcnfolohldgc"
IMG_DIR = os.environ.get("IMG_DIR", os.path.join(os.path.dirname(os.environ.get("DB_PATH", "/data/prices.db")), "img"))
IMG_MAX = 600_000          # bytes; Open Beauty Facts' 400 px photos are 20-60 KB
IMG_RECHECK = 30 * 86400   # look again for a photo after 30 days
TEXTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "note_texts.json")

CONC = {"edt": "Eau de Toilette", "edp": "Eau de Parfum", "edc": "Eau de Cologne", "parfum": "Parfum",
        "extrait": "Extrait de Parfum"}
CURRENCY = {"EUR": "€", "GBP": "£", "USD": "$", "CHF": "CHF ", "PLN": "zł ", "SEK": "kr ", "DKK": "kr "}
TIER_KEYS = ("top", "heart", "base")
LANGS = ("en", "nl", "de", "fr", "es", "it", "pt", "pl")   # English without a prefix, the others under /<code>
# The languages with note and house texts of their own. Only these and English are for search engines: 23 languages made
# ~21,000 pages of 230 perfumes, and Google dropped the site (2026-12-13). The others work for visitors, with noindex.
TEXT_LANGS = ("nl", "de", "fr", "es", "it", "pt", "pl", "tr")
INDEX_LANGS = ("en",) + TEXT_LANGS


def _n(one, many):
    return lambda n: (one if n == 1 else many).format(n=n)


T = {
    "en": {
        "langName": "English", "getExt": "Get the extension", "back": "← All perfumes",
        "notePhotos": "Note photos: Wikimedia Commons",
        "accordsH": "Main accords", "accordsSub": "Worked out from the notes and fragrance families the shops give, not voted.",
        "versionsH": "Other versions", "similarH": "Smells similar", "similarSub": "Other perfumes with the same confirmed notes and accords.", "sharesNotes": "shared",
        "theDb": "All perfumes", "allNotes": "All notes", "privacy": "Privacy", "source": "Source",
        "footData": 'From the open Fragrance Notes perfume database: what perfume shops and brands show on their own pages, partly shared '
                    'anonymously by users, and <a href="https://world.openbeautyfacts.org/">Open Beauty Facts</a>. Available under the '
                    '<a href="https://opendatacommons.org/licenses/odbl/1-0/">Open Database License</a>. Photos from Open Beauty Facts (CC BY-SA).',
        "footNot": "Not affiliated with the brands or shops named. Prices change; check the shop.",
        "months": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
        "gender": {"m": "For men", "f": "For women", "u": "Unisex"},
        "tiers": (("top", "Top", "first minutes"), ("heart", "Heart", "first hours"), ("base", "Base", "the dry-down")),
        "shops": _n("{n} shop", "{n} shops"), "sources": _n("{n} source", "{n} sources"),
        "perfumes": _n("{n} perfume", "{n} perfumes"), "perfume": "perfume",
        "by": "{name} by {brand}", "bottleOf": "Bottle of {name} by {brand}", "photo": "Photo",
        "trustShops": _n("<b>{n} source</b> describes it", "<b>{n} sources</b> describe it"),
        "trustNotes": _n("<b>{n} note</b> confirmed", "<b>{n} notes</b> confirmed"), "lastSeen": "Last seen",
        "notes": "Notes", "notesSub": "The notes at least two different shops agree on.", "singleH": "Also named by one shop ({n})", "singleSub": "Not confirmed yet. Shops sometimes use their own, different note list, so these can differ from the official one.",
        "legendOk": "Confirmed by 2 or more shops", "legendOne": "Named by one shop so far",
        "prices": "Prices", "pricesSub": "Lowest price per size in the last {days} days at {shops}, shared anonymously by Fragrance Notes users.",
        "size": "Size", "lowest": "Lowest", "at": "At", "perMl": "Per ml", "range": "Range", "oneShop": "1 shop",
        "atEachShop": "{size} at each shop", "chartTitle": "Lowest price for {size}, day by day",
        "chartLabel": "from {low} to {high}",
        "family": "Fragrance family", "sizes": "Sizes", "describedBy": "Described by", "otherSites": _n("{n} other website", "{n} other websites"), "barcodes": "Barcodes (EAN)",
        "more": "More about it", "moreFrag": "Accords, reviews and votes on {link}", "details": "Details",
        "helpT": "See this on every shop page",
        "helpD": "The free Fragrance Notes extension shows the notes, accords and prices right on the product page. Turn on “Help other perfume lovers” and the shops you visit help confirm these notes.",
        "getFN": "Get Fragrance Notes",
        "perfumeDesc": "Notes of {full} ({conc}), confirmed by shops or by the brand: {notes}.",
        "perfumeTitle": "{full} – notes, similar perfumes and prices | Fragrance Notes",
        "smellsLike": "What it smells like", "comesFrom": "Where it comes from",
        "aiNote": "Written by AI.",
        "sourceWord": "Source", "confirmedBy": "confirmed by {n} shops", "perfumeNote": "Perfume note",
        "alsoWrite": "Shops also write", "perfumesWith": "Perfumes with {note}", "whereSits": "Where it sits", "showAllN": "Show all {n}",
        "pairedWith": "Often paired with", "noteDesc": "Perfumes with a confirmed {note} note in the open Fragrance Notes database.",
        "noteTitle": "{name} – what it smells like, perfumes with this note | Fragrance Notes",
        "notesLead": "Every note that is confirmed in at least one perfume, with the number of perfumes.",
        "notesTitle": "All perfume notes | Fragrance Notes", "nothingYet": "Nothing here yet.",
        "brandSig": "Notes that come back most", "brandFams": "By scent family", "brandOther": "Other",
        "brandKind": "Perfume house", "brandLead": "{n} by {brand} with notes confirmed by shops or by the brand itself.",
        "brandMore": "{n} more perfumes by {brand} are in the database, but don't have enough confirmed notes for a page yet.",
        "brandTitle": "{brand} perfumes – notes and prices | Fragrance Notes",
        "from": "{size} from",
        "dbH1": "Find your next perfume",
        "dbLead": "Notes, accords, prices and what people who wear them think. From the shops that sell them and from the brands themselves.",
        "searchPh": "Search a perfume, brand or note", "search": "Search",
        "statPerfumes": "perfumes", "statBrands": "brands", "statShops": "shops with prices",
        "counted": "Counted {day}. The database grows every day.",
        "howH": "How a note gets confirmed",
        "howIntro": "No note here is copied from another perfume database. It's only what shops and brands show on their own pages. We read brand and shop sites every night, and people who turned sharing on add the shop pages they visit:",
        "step1T": "You visit a perfume page", "step1D": "On any of 750+ supported shops, as you normally would. Sharing is off until you turn on “Help other perfume lovers”.",
        "step2T": "The shop's facts are shared", "step2D": "The notes, family, sizes, barcode and price that the shop itself shows. Never who you are or what you buy.",
        "step3T": "Shops agree, it's confirmed", "step3D": "Once two different shops list the same note, or the brand does on its own website, it gets <span class='chip'>confirmed</span> and shows up in the extension and on this site.",
        "withConfirmed": "All perfumes", "pageRule": "A perfume gets its own page once at least {n} of its notes are confirmed.",
        "nextT": "Yours could be next", "nextD": "Visit a perfume at two shops with sharing on.",
        "brandsH": "Brands", "notesH": "Most confirmed notes",
        "openH": "Open data",
        "openD1": 'The database is published under the <a href="https://opendatacommons.org/licenses/odbl/1-0/">Open Database License</a>. Use it in your own app, research or site, as long as you name the source and share improvements under the same licence.',
        "openD2": 'It also includes perfume data from <a href="https://world.openbeautyfacts.org/">Open Beauty Facts</a>.',
        "apiSearch": "Search", "apiOne": "One perfume", "apiStats": "Totals", "growBtn": "Help it grow: get the extension",
        "dsName": "Fragrance Notes open perfume database",
        "dbTitle": "Perfumes: notes, accords and prices | Fragrance Notes",
        "dbDesc": "Find perfumes by name, brand or note: notes, accords, prices across shops and what people who wear them think.",
        "noMatch": "No perfume page matches that yet.",
        "moreMatch": _n("{n} more perfume in the database matches, but doesn't have enough confirmed notes for a page yet.",
                        "{n} more perfumes in the database match, but don't have enough confirmed notes for a page yet."),
        "nfH": "Not here (yet)",
        "voteH": "What do people think?", "yourVoteH": "Your vote", "rateOpen": "Rate this perfume",
        "voteIntro": "Own it or have you worn it? Share how it performs for you.",
        "owns": "I own this perfume or have worn it", "send": "Send my vote",
        "voteNote": 'One vote per browser; vote again to change it. We keep a random code in a cookie and nothing about you (<a href="https://fragrancenotes.app/privacy">privacy</a>).',
        "q": {"rating": "Overall", "longevity": "How long does it last?", "sillage": "Sillage: how far can others smell it?",
              "value": "Value for money", "gender": "Who is it for?"},
        "r": {"longevity": "Longevity", "sillage": "Sillage", "value": "Value for money", "gender": "Gender"},
        "star": _n("{n} star", "{n} stars"),
        "voteMsg": {"thanks": "Thanks! Your vote is in. The results on this page update within about 10 minutes.",
                    "own": "Tick “I own this perfume or have worn it” to vote.", "empty": "Choose at least one answer.",
                    "busy": "Too many votes at once. Please try again later."},
        "votesSoFar": _n("{n} person voted so far. Results appear from 3 votes.", "{n} people voted so far. Results appear from 3 votes."),
        "votesNone": "No votes yet. Be the first.", "votedBy": _n("from {n} vote", "from {n} votes"),
        "voteSaved": "Your vote is saved.", "voteChange": "These are your answers. Change any of them and update your vote.",
        "update": "Update my vote", "rateTitle": "Rate {full} | Fragrance Notes",
        "rateLead": "Not enough shops confirm the notes of this perfume yet for a full page, but you can already rate it.",
        "nfD": "This perfume or note has no page yet. A perfume gets one once at least {n} of its notes are confirmed by two different shops or by the brand itself.",
    },
    "nl": {
        "langName": "Nederlands", "getExt": "Installeer de extensie", "back": "← Alle parfums",
        "notePhotos": "Foto’s van noten: Wikimedia Commons",
        "accordsH": "Hoofdaccoorden", "accordsSub": "Afgeleid uit de geurnoten en geurfamilies die de winkels noemen, niet gestemd.",
        "versionsH": "Andere versies", "similarH": "Ruikt vergelijkbaar", "similarSub": "Andere parfums met dezelfde bevestigde geurnoten en accoorden.", "sharesNotes": "gedeeld",
        "theDb": "Alle parfums", "allNotes": "Alle geurnoten", "privacy": "Privacy", "source": "Broncode",
        "footData": 'Uit de open parfumdatabase van Fragrance Notes: wat parfumwinkels en merken op hun eigen pagina\'s laten zien, deels anoniem '
                    'gedeeld door gebruikers, en <a href="https://world.openbeautyfacts.org/">Open Beauty Facts</a>. Beschikbaar onder de '
                    '<a href="https://opendatacommons.org/licenses/odbl/1-0/">Open Database License</a>. Foto\'s van Open Beauty Facts (CC BY-SA).',
        "footNot": "Niet verbonden aan de genoemde merken of winkels. Prijzen veranderen; kijk altijd even bij de winkel.",
        "months": "jan feb mrt apr mei jun jul aug sep okt nov dec".split(),
        "gender": {"m": "Voor mannen", "f": "Voor vrouwen", "u": "Unisex"},
        "tiers": (("top", "Top", "eerste minuten"), ("heart", "Hart", "eerste uren"), ("base", "Basis", "wat blijft hangen")),
        "shops": _n("{n} winkel", "{n} winkels"), "sources": _n("{n} bron", "{n} bronnen"),
        "perfumes": _n("{n} parfum", "{n} parfums"), "perfume": "parfum",
        "by": "{name} van {brand}", "bottleOf": "Fles {name} van {brand}", "photo": "Foto",
        "trustShops": _n("<b>{n} bron</b> beschrijft het", "<b>{n} bronnen</b> beschrijven het"),
        "trustNotes": _n("<b>{n} noot</b> bevestigd", "<b>{n} noten</b> bevestigd"), "lastSeen": "Laatst gezien",
        "notes": "Geurnoten", "notesSub": "De geurnoten waar minstens twee verschillende winkels het over eens zijn.", "singleH": "Ook genoemd door één winkel ({n})", "singleSub": "Nog niet bevestigd. Winkels gebruiken soms hun eigen, afwijkende notenlijst, dus deze kunnen verschillen van de officiële.",
        "legendOk": "Bevestigd door 2 of meer winkels", "legendOne": "Tot nu toe door één winkel genoemd",
        "prices": "Prijzen", "pricesSub": "Laagste prijs per inhoud in de afgelopen {days} dagen bij {shops}, anoniem gedeeld door gebruikers van Fragrance Notes.",
        "size": "Inhoud", "lowest": "Laagste", "at": "Bij", "perMl": "Per ml", "range": "Van – tot", "oneShop": "1 winkel",
        "atEachShop": "{size} per winkel", "chartTitle": "Laagste prijs voor {size}, per dag",
        "chartLabel": "van {low} tot {high}",
        "family": "Geurfamilie", "sizes": "Inhoud", "describedBy": "Beschreven door", "otherSites": _n("{n} andere website", "{n} andere websites"), "barcodes": "Barcodes (EAN)",
        "more": "Meer erover", "moreFrag": "Accoorden, reviews en stemmen op {link}", "details": "Details",
        "helpT": "Zie dit op elke winkelpagina",
        "helpD": "De gratis extensie Fragrance Notes toont de geurnoten, accoorden en prijzen direct op de productpagina. Zet “Help andere parfumliefhebbers” aan en de winkels die je bezoekt helpen deze noten bevestigen.",
        "getFN": "Installeer Fragrance Notes",
        "perfumeDesc": "Geurnoten van {full} ({conc}), bevestigd door winkels of het merk: {notes}.",
        "perfumeTitle": "{full} – geurnoten, vergelijkbare parfums en prijzen | Fragrance Notes",
        "smellsLike": "Hoe het ruikt", "comesFrom": "Waar het vandaan komt",
        "aiNote": "Geschreven door AI.",
        "sourceWord": "Bron", "confirmedBy": "bevestigd door {n} winkels", "perfumeNote": "Geurnoot",
        "alsoWrite": "Winkels schrijven ook", "perfumesWith": "Parfums met {note}", "whereSits": "Waar hij zit", "showAllN": "Toon alle {n}",
        "pairedWith": "Vaak samen met", "noteDesc": "Parfums met een bevestigde noot {note} in de open parfumdatabase van Fragrance Notes.",
        "noteTitle": "{name} – hoe het ruikt, parfums met deze geurnoot | Fragrance Notes",
        "notesLead": "Elke geurnoot die in minstens één parfum bevestigd is, met het aantal parfums.",
        "notesTitle": "Alle geurnoten | Fragrance Notes", "nothingYet": "Nog niets te zien.",
        "brandSig": "Geurnoten die het vaakst terugkomen", "brandFams": "Per geurfamilie", "brandOther": "Overig",
        "brandKind": "Parfumhuis", "brandLead": "{n} van {brand} met geurnoten die door winkels of door het merk zelf bevestigd zijn.",
        "brandMore": "Er staan nog {n} parfums van {brand} in de database, maar die hebben nog te weinig bevestigde noten voor een eigen pagina.",
        "brandTitle": "Parfums van {brand} – geurnoten en prijzen | Fragrance Notes",
        "from": "{size} vanaf",
        "dbH1": "Vind je volgende parfum",
        "dbLead": "Geurnoten, accoorden, prijzen en wat dragers ervan vinden. Van de winkels die ze verkopen en van de merken zelf.",
        "searchPh": "Zoek een parfum, merk of geurnoot", "search": "Zoeken",
        "statPerfumes": "parfums", "statBrands": "merken", "statShops": "winkels met prijzen",
        "counted": "Geteld op {day}. De database groeit elke dag.",
        "howH": "Hoe een geurnoot bevestigd wordt",
        "howIntro": "Geen enkele noot is gekopieerd van een andere parfumdatabase. Het is alleen wat winkels en merken op hun eigen pagina's laten zien. We lezen elke nacht sites van merken en winkels, en mensen die delen aan hebben gezet vullen dat aan met de winkelpagina's die ze bezoeken:",
        "step1T": "Je bezoekt een parfumpagina", "step1D": "Bij een van de 750+ ondersteunde winkels, zoals je normaal doet. Delen staat uit tot je “Help andere parfumliefhebbers” aanzet.",
        "step2T": "De gegevens van de winkel worden gedeeld", "step2D": "De geurnoten, familie, inhoud, barcode en prijs die de winkel zelf laat zien. Nooit wie je bent of wat je koopt.",
        "step3T": "Winkels zijn het eens: bevestigd", "step3D": "Zodra twee verschillende winkels dezelfde noot noemen, of het merk dat op zijn eigen website doet, wordt hij <span class='chip'>bevestigd</span> en verschijnt hij in de extensie en op deze site.",
        "withConfirmed": "Alle parfums", "pageRule": "Een parfum krijgt een eigen pagina zodra minstens {n} van zijn noten bevestigd zijn.",
        "nextT": "Jouw parfum kan de volgende zijn", "nextD": "Bekijk een parfum bij twee winkels met delen aan.",
        "brandsH": "Merken", "notesH": "Meest bevestigde noten",
        "openH": "Open data",
        "openD1": 'De database valt onder de <a href="https://opendatacommons.org/licenses/odbl/1-0/">Open Database License</a>. Gebruik hem in je eigen app, onderzoek of site, zolang je de bron noemt en verbeteringen onder dezelfde licentie deelt.',
        "openD2": 'Hij bevat ook parfumgegevens van <a href="https://world.openbeautyfacts.org/">Open Beauty Facts</a>.',
        "apiSearch": "Zoeken", "apiOne": "Eén parfum", "apiStats": "Totalen", "growBtn": "Help hem groeien: installeer de extensie",
        "dsName": "Open parfumdatabase van Fragrance Notes",
        "dbTitle": "Parfums: geurnoten, accoorden en prijzen | Fragrance Notes",
        "dbDesc": "Zoek parfums op naam, merk of geurnoot: geurnoten, accoorden, prijzen bij verschillende winkels en wat dragers ervan vinden.",
        "noMatch": "Nog geen parfumpagina die daarop past.",
        "moreMatch": _n("Er past nog {n} parfum in de database, maar die heeft te weinig bevestigde noten voor een pagina.",
                        "Er passen nog {n} parfums in de database, maar die hebben te weinig bevestigde noten voor een pagina."),
        "nfH": "(Nog) niet hier",
        "voteH": "Wat vinden mensen ervan?", "yourVoteH": "Jouw stem", "rateOpen": "Beoordeel dit parfum",
        "voteIntro": "Heb je hem, of heb je hem gedragen? Deel hoe hij bij jou presteert.",
        "owns": "Ik heb dit parfum of heb het gedragen", "send": "Stem versturen",
        "voteNote": 'Eén stem per browser; stem opnieuw om hem te wijzigen. We bewaren een willekeurige code in een cookie en verder niets over jou (<a href="https://fragrancenotes.app/privacy">privacy</a>).',
        "r": {"longevity": "Hoe lang hij blijft", "sillage": "Sillage", "value": "Prijs-kwaliteit", "gender": "Voor wie"},
        "q": {"rating": "Totaal", "longevity": "Hoe lang blijft hij?", "sillage": "Sillage: hoe ver ruiken anderen hem?",
              "value": "Prijs-kwaliteit", "gender": "Voor wie?"},
        "star": _n("{n} ster", "{n} sterren"),
        "voteMsg": {"thanks": "Bedankt! Je stem is binnen. De uitslag op deze pagina wordt binnen zo'n 10 minuten bijgewerkt.",
                    "own": "Vink “Ik heb dit parfum of heb het gedragen” aan om te stemmen.", "empty": "Kies minstens één antwoord.",
                    "busy": "Te veel stemmen tegelijk. Probeer het later nog eens."},
        "votesSoFar": _n("{n} persoon heeft gestemd. De uitslag verschijnt vanaf 3 stemmen.", "{n} mensen hebben gestemd. De uitslag verschijnt vanaf 3 stemmen."),
        "votesNone": "Nog geen stemmen. Wees de eerste.", "votedBy": _n("uit {n} stem", "uit {n} stemmen"),
        "voteSaved": "Je stem is opgeslagen.", "voteChange": "Dit zijn je antwoorden. Pas er een aan en werk je stem bij.",
        "update": "Stem bijwerken", "rateTitle": "{full} beoordelen | Fragrance Notes",
        "rateLead": "Nog niet genoeg winkels bevestigen de geurnoten van dit parfum voor een volledige pagina, maar je kunt het al wel beoordelen.",
        "nfD": "Dit parfum of deze noot heeft nog geen pagina. Een parfum krijgt er een zodra minstens {n} van zijn noten door twee verschillende winkels of door het merk zelf bevestigd zijn.",
    },
}

# German, French, Spanish, Italian, Portuguese and Polish (pages_i18n.py); missing texts fall back to English.
from pages_i18n import EXTRA, SCALES as SCALE_TEXT  # noqa: E402
from pages_home import HOME  # noqa: E402
for _l, _d in EXTRA.items():
    T[_l] = {**T["en"], **_d}
# The answers of the voting questions, for every language (one list in pages_i18n.SCALES).
for _l, _s in SCALE_TEXT.items():
    T[_l]["scale"] = _s
T["en"]["r"] = {"longevity": "Longevity", "sillage": "Sillage", "value": "Value for Money", "gender": "Gender"}
T["nl"]["r"] = {**T["nl"]["r"], "longevity": "Houdbaarheid"}

# The Dutch name of a note: the first spelling of its line in catalog.NOTE_WORDS (written Dutch first).
NOTE_NL = {line.split(":", 1)[0].strip(): line.split(":", 1)[1].split("|")[0].strip()
           for line in catalog.NOTE_WORDS.strip().splitlines() if ":" in line}


def load_texts(path=TEXTS_FILE):
    try:
        with open(path, encoding="utf-8") as f:
            return {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    except FileNotFoundError:
        return {}


TEXTS = load_texts()
BRAND_TEXTS = load_texts(os.path.join(os.path.dirname(TEXTS_FILE), "brand_texts.json"))


# A note confirmed by one source: that is always the brand's own website (catalog.CONFIRM_SHOPS is 2 for shops).
BY_BRAND = {"en": "confirmed by the brand", "nl": "bevestigd door het merk", "de": "von der Marke bestätigt",
            "fr": "confirmée par la marque", "es": "confirmada por la marca", "it": "confermata dal marchio",
            "pt": "confirmada pela marca", "pl": "potwierdzona przez markę"}

def brand_text(key, lang="en"):
    """The text about a perfume house (brand_texts.json) in this language, else in English ("lang" says which), or None."""
    bt = BRAND_TEXTS.get(key)
    if not bt:
        return None
    tr = bt["tr"].get(lang)
    return {"about": tr, "lang": lang} if tr else {"about": bt["about"], "lang": "en"}


e = html.escape


# ---------- small helpers ----------

def P(lang, path):
    """The path in a language: English without a prefix, Dutch under /nl."""
    return path if lang == "en" else f"/{lang}{path}"


def slug(s):
    return "-".join(catalog.plain(s).split())[:80] or "perfume"


def perfume_path(p):
    return f"/perfume/{p['id']}-{slug(p['brand'] + ' ' + p['name'])}"


def note_path(key):
    return "/note/" + "-".join(key.split())


def nice(key):
    return key[:1].upper() + key[1:]


def note_name(key, lang="en"):
    if lang == "nl":
        return nice(NOTE_NL.get(key, key))
    return nice(NOTE_I18N.get(lang, {}).get("names", {}).get(key, key))


def note_lower(name, lang):
    """A note name inside a sentence ("Perfumes with vanilla"): lower case, except in German, where nouns keep theirs."""
    return name if lang == "de" else name.lower()


def day(s, lang="en"):
    try:
        d = date.fromisoformat(s)
        return f"{d.day} {T[lang]['months'][d.month - 1]} {d.year}"
    except (TypeError, ValueError):
        return ""


def money(v, cur, lang="en", decimals=2):
    sym = CURRENCY.get(cur, (cur or "") + " ")
    s = f"{v:,.{decimals}f}"
    if lang in COMMA_DECIMAL:   # 1.234,56
        s = s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return f"{sym}{s}"


def num(n, lang="en"):
    s = f"{n:,}"
    return s.replace(",", ".") if lang in COMMA_DECIMAL else s


def ml(v):
    return f"{v:g} ml"


# ---------- the published set, cached until the catalog changes ----------

_cache = {"stamp": None, "index": None}
_building = threading.Lock()


def index(con):
    """Published perfumes and the note index, rebuilt only when the catalog changes (hourly at most)."""
    con.row_factory = sqlite3.Row
    # What the gate (gate.py) approved; before its first run, the catalog as it is.
    stamp = (gate.version(con),) + tuple(con.execute("SELECT MAX(updated), COUNT(*) FROM catalog").fetchone())
    if _cache["stamp"] == stamp:
        return _cache["index"]
    # Building takes seconds: one thread does it, the other visitors get the index of an hour ago meanwhile.
    if not _building.acquire(blocking=_cache["index"] is None):
        return _cache["index"]
    try:
        if _cache["stamp"] != stamp:
            _cache.update(stamp=stamp, index=_build_index(con))
        return _cache["index"]
    finally:
        _building.release()


def _build_index(con):
    perfumes = gate.published(con)
    if perfumes is None:
        perfumes = [catalog.row_out(r, full=True) for r in
                    con.execute("SELECT * FROM catalog WHERE confirmed >= ?", (PAGE_MIN_CONFIRMED,))]
    perfumes.sort(key=lambda p: (-(p.get("confirmedNotes") or 0), -(p.get("shops") or 0), p["name"]))
    notes = defaultdict(lambda: {"perfumes": [], "tiers": Counter(), "names": Counter(), "pairs": Counter()})
    for p in perfumes:
        en = {n["en"] for t in p["notes"].values() for n in t if n.get("en") and n["confirmed"]}
        listed = set()   # a note in two layers (catalog.merge_notes) lists the perfume once
        for tier in TIER_KEYS:
            for n in p["notes"][tier]:
                k = n.get("en")
                if not k:
                    continue
                x = notes[k]
                x["tiers"][tier] += n["confirmed"]
                if k in listed:
                    continue
                listed.add(k)
                x["names"][n["name"]] += n["shops"]
                if n["confirmed"]:
                    x["perfumes"].append((p, n["shops"]))
                    x["pairs"].update(en - {k})
    notes = {k: v for k, v in notes.items() if v["perfumes"]}
    brands = {}
    for p in perfumes:
        b = brands.setdefault(slug(p["brand"]), {"name": p["brand"], "perfumes": []})
        b["perfumes"].append(p)
    versions = related.lines(perfumes)
    return {"perfumes": perfumes, "byId": {p["id"]: p for p in perfumes}, "notes": notes, "brands": brands,
            "versions": versions, "similar": related.similar(perfumes, versions)}


# ---------- photos from Open Beauty Facts ----------

def init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS page_images (
        gtin TEXT PRIMARY KEY, file TEXT, product TEXT, checked INTEGER NOT NULL)""")
    # Where a photo comes from (one of OPEN_FACTS, or "commons") and, for Commons, its credit (JSON).
    for col in ("source TEXT", "credit TEXT"):
        try:
            con.execute(f"ALTER TABLE page_images ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass   # already there


# The Open Facts projects share barcodes and all publish their photos under CC BY-SA. A perfume's barcode is
# sometimes only in Open Products Facts or Open Food Facts ("product found with a different product type").
OPEN_FACTS = [("openbeautyfacts.org", "Open Beauty Facts"), ("openproductsfacts.org", "Open Products Facts"),
              ("openfoodfacts.org", "Open Food Facts")]
PHOTOS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "perfume_photos.json")


def open_facts_image(gtin, opener=urllib.request.urlopen):
    """(photo URL, site) of the front photo any Open Facts project has for this barcode (any language), or None."""
    for site, _ in OPEN_FACTS:
        url = f"https://world.{site}/api/v2/product/{gtin}.json?fields=code,image_front_url,selected_images"
        req = urllib.request.Request(url, headers={"User-Agent": obf.USER_AGENT})
        try:
            with opener(req, timeout=20) as r:
                d = json.loads(r.read(400_000))
        except urllib.error.HTTPError as err:
            if err.code == 404:   # not in this project (or another product type): try the next one
                continue
            raise
        prod = d.get("product") or {} if d.get("status") == 1 else {}
        front = (prod.get("selected_images") or {}).get("front", {}).get("display", {})
        for u in [prod.get("image_front_url")] + list(front.values()):
            if u and re.match(r"https://images\.open(beauty|products|food)facts\.org/", u):
                return u, site
    return None


def fetch_image(url, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, headers={"User-Agent": obf.USER_AGENT})
    with opener(req, timeout=20) as r:
        data = r.read(IMG_MAX + 1)
    if len(data) > IMG_MAX or not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
        return None
    return data


def approved_photos(path=PHOTOS_FILE):
    """{perfume id: Commons file name} checked by hand (perfume_photos.json)."""
    try:
        with open(path, encoding="utf-8") as f:
            return {k: v for k, v in json.load(f).items() if not k.startswith("_") and re.fullmatch(r"[0-9a-f]{12}", k)}
    except FileNotFoundError:
        return {}


def _save(con, key, data, product, source, credit, now):
    file = f"{key}.jpg" if data[:2] == b"\xff\xd8" else f"{key}.png"
    with open(os.path.join(IMG_DIR, file), "wb") as f:
        f.write(data)
    con.execute("INSERT OR REPLACE INTO page_images (gtin, file, product, checked, source, credit) VALUES (?,?,?,?,?,?)",
                (key, file, product, now, source, json.dumps(credit) if credit else None))


def refresh_images(con, opener=urllib.request.urlopen, now=None, limit=40, approved=None):
    """A bottle photo for each published perfume that has none yet: first from the Open Facts projects (every
    barcode, front photo in any language; each barcode again only after IMG_RECHECK), else the Commons photo
    approved for it in perfume_photos.json. At most `limit` lookups per run. Returns the number of new photos."""
    init(con)
    now = int(now or time.time())
    os.makedirs(IMG_DIR, exist_ok=True)
    approved = approved_photos() if approved is None else approved
    done = 0
    for p in index(con)["perfumes"]:
        if limit <= 0:
            break
        if photo(con, p):
            continue
        for g in p.get("gtins", []):
            r = con.execute("SELECT checked FROM page_images WHERE gtin=?", (g,)).fetchone()
            if r and now - r[0] < IMG_RECHECK:
                continue
            limit -= 1
            try:
                found = open_facts_image(g, opener)
                data = fetch_image(found[0], opener) if found else None
            except Exception as err:   # network trouble: try this barcode again next time
                print("photo lookup failed:", g, type(err).__name__, flush=True)
                continue
            if data:
                _save(con, g, data, g, found[1], None, now)
                con.commit()
                done += 1
                break
            con.execute("INSERT OR REPLACE INTO page_images (gtin, file, product, checked) VALUES (?,?,?,?)",
                        (g, None, None, now))
            con.commit()   # never hold the write lock over the next download: other writes fail after 5 s
            if limit <= 0:
                break
        name = approved.get(p["id"])
        if name and not photo(con, p) and limit > 0:
            limit -= 1
            try:
                found = notephotos.commons_file(name, opener)
            except Exception as err:
                print("commons photo failed:", p["id"], type(err).__name__, flush=True)
                found = None
            if found:
                data, info = found
                _save(con, "c-" + p["id"], data, info["page"], "commons",
                      {"artist": info["artist"], "license": info["license"], "license_url": info["license_url"]}, now)
                con.commit()
                done += 1
    con.commit()
    return done


def photo(con, p):
    """(file, product, source, credit) of the perfume's stored photo, or None. product is the barcode (Open Facts)
    or the Commons file page; credit is a dict for Commons photos."""
    keys = list(p.get("gtins") or []) + ["c-" + p["id"]]
    try:
        rows = con.execute(f"SELECT file, product, source, credit, gtin FROM page_images WHERE file IS NOT NULL "
                           f"AND gtin IN ({','.join('?' * len(keys))})", keys).fetchall()
    except sqlite3.OperationalError:   # table not made yet
        return None
    rows = sorted(rows, key=lambda r: (r[4].startswith("c-"), r[4]))   # an Open Facts photo before a Commons one
    for file, product, source, credit, _ in rows:
        if os.path.exists(os.path.join(IMG_DIR, file)):
            return file, product, source or "openbeautyfacts.org", json.loads(credit) if credit else None
    return None


# "Sources and credits" at the end of a perfume, note or brand page (Tygo, 2026-12-04): who made the photos and texts,
# under which licence, and which texts our AI wrote. One block per page, each line saying what it is for, so the
# CC BY-SA and ODbL credits stay on the page they belong to. (heading, bottle photo, photo, note photos, text)
CREDITS = {
    "en": ("Sources and credits", "Bottle photo", "Photo", "Note photos", "Text"),
    "nl": ("Bronnen en vermeldingen", "Foto van de fles", "Foto", "Foto’s van noten", "Tekst"),
    "de": ("Quellen und Nachweise", "Foto des Flakons", "Foto", "Fotos der Noten", "Text"),
    "fr": ("Sources et crédits", "Photo du flacon", "Photo", "Photos des notes", "Texte"),
    "es": ("Fuentes y créditos", "Foto del frasco", "Foto", "Fotos de las notas", "Texto"),
    "it": ("Fonti e crediti", "Foto del flacone", "Foto", "Foto delle note", "Testo"),
    "pt": ("Fontes e créditos", "Foto do frasco", "Foto", "Fotos das notas", "Texto"),
    "pl": ("Źródła i autorzy", "Zdjęcie flakonu", "Zdjęcie", "Zdjęcia nut", "Tekst"),
    "ar": ("المصادر والإشارات", "صورة الزجاجة", "صورة", "صور النوتات", "النص"),
    "cs": ("Zdroje a autoři", "Fotografie flakonu", "Fotografie", "Fotografie tónů", "Text"),
    "el": ("Πηγές και αναφορές", "Φωτογραφία φιάλης", "Φωτογραφία", "Φωτογραφίες νοτών", "Κείμενο"),
    "he": ("מקורות וקרדיטים", "צילום הבקבוק", "צילום", "צילומי תווים", "טקסט"),
    "hu": ("Források és szerzők", "Az üveg fotója", "Fotó", "A jegyek fotói", "Szöveg"),
    "ja": ("出典とクレジット", "ボトルの写真", "写真", "ノートの写真", "テキスト"),
    "ko": ("출처 및 저작권", "병 사진", "사진", "노트 사진", "텍스트"),
    "mn": ("Эх сурвалж ба зохиогчид", "Савны зураг", "Зураг", "Нотын зургууд", "Текст"),
    "ro": ("Surse și credite", "Fotografia flaconului", "Fotografie", "Fotografiile notelor", "Text"),
    "ru": ("Источники и авторы", "Фото флакона", "Фото", "Фото нот", "Текст"),
    "sr": ("Izvori i autori", "Fotografija bočice", "Fotografija", "Fotografije nota", "Tekst"),
    "sv": ("Källor och upphov", "Foto av flaskan", "Foto", "Foton av noter", "Text"),
    "tr": ("Kaynaklar ve emeği geçenler", "Şişe fotoğrafı", "Fotoğraf", "Nota fotoğrafları", "Metin"),
    "uk": ("Джерела та автори", "Фото флакона", "Фото", "Фото нот", "Текст"),
    "zh": ("来源与致谢", "瓶身照片", "照片", "香调照片", "文字"),
}


def credits_html(lang, rows):
    """The page's credits block: rows of (label, html). Empty when there is nothing to credit."""
    rows = [(k, v) for k, v in rows if v]
    if not rows:
        return ""
    c = CREDITS.get(lang, CREDITS["en"])
    return (f'<section class="credits" aria-labelledby="cred-h"><h2 id="cred-h">{c[0]}</h2><dl>'
            + "".join(f"<div><dt>{e(k)}</dt><dd>{v}</dd></div>" for k, v in rows) + "</dl></section>")


def commons_credit(artist, license_, license_url, page):
    lic = (f'<a href="{e(license_url)}" rel="nofollow">{e(license_)}</a>' if str(license_url or "").startswith("https://")
           else e(license_))
    return f'{e(artist)}, {lic}, <a href="{e(page)}" rel="nofollow">Wikimedia Commons</a>'


def photo_source(ph):
    """Who made a bottle photo, its licence and where it is from (for the credits block)."""
    file, product, source, credit = ph
    if source == "commons" and credit:
        return commons_credit(credit["artist"], credit["license"], credit.get("license_url"), product)
    name = dict(OPEN_FACTS).get(source, "Open Beauty Facts")
    return f'<a href="https://world.{e(source)}/product/{e(product)}">{name}</a>, CC BY-SA'


def photo_credit(ph, t):
    """The caption under a bottle photo, linking to where it comes from."""
    file, product, source, credit = ph
    if source == "commons" and credit:
        lic = (f'<a href="{e(credit["license_url"])}" rel="nofollow">{e(credit["license"])}</a>'
               if str(credit.get("license_url", "")).startswith("https://") else e(credit["license"]))
        return f'{t["photo"]}: {e(credit["artist"])}, {lic}, <a href="{e(product)}" rel="nofollow">Wikimedia Commons</a>'
    name = dict(OPEN_FACTS).get(source, "Open Beauty Facts")
    return f'{t["photo"]}: <a href="https://world.{e(source)}/product/{e(product)}">{name}</a>, CC BY-SA'


# Photos are stored as their source sent them (a JPG or PNG of about 400 px). Pages ask for ?w=<size> (photo_src) and
# get a WebP whose shorter side is that size, never larger than the original: about twice the size shown, so it stays
# sharp on phone screens. Made once and kept in SMALL_DIR (named after the original's contents, so a replaced photo
# gets new ones). Without Pillow, for a size not in the list or a file Pillow can't read, the original is sent.
PHOTO_WIDTHS = (144, 192, 400)
# Photos are linked from the API address, not the site's: there Cloudflare's cache answers them without running the
# Worker, whose free plan stops the whole site after 100,000 requests a day (every thumbnail on a page counted).
PHOTO_HOST = "https://api.fragrancenotes.app"
SMALL_DIR = os.environ.get("SMALL_IMG_DIR", os.path.join(os.path.dirname(IMG_DIR), "small"))


def photo_src(url, shown):
    """The full address of a photo shown `shown` px wide: the smallest WebP of at least twice that, on PHOTO_HOST
    (our own photos only)."""
    if not url.startswith("/photo/"):
        return url
    w = next((w for w in PHOTO_WIDTHS if w >= 2 * shown), PHOTO_WIDTHS[-1])
    return f"{PHOTO_HOST}{url}{'&' if '?' in url else '?'}w={w}"


def small_image(f, w):
    """(bytes, content type): the photo f = (bytes, type) as a WebP whose shorter side is w px, or f itself."""
    try:
        w = int(w)
    except (TypeError, ValueError):
        return f
    if w not in PHOTO_WIDTHS:
        return f
    path = os.path.join(SMALL_DIR, f"{hashlib.sha1(f[0]).hexdigest()[:20]}-{w}.webp")
    try:
        with open(path, "rb") as fh:
            return fh.read(), "image/webp"
    except OSError:
        pass
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(f[0]))
        im.load()
        scale = min(1.0, w / min(im.size))
        if scale < 1:
            im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
        im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P", "PA") else "RGB")
        out = io.BytesIO()
        im.save(out, "WEBP", quality=80, method=5)
        data = out.getvalue()
    except Exception:   # not an image Pillow reads (or no Pillow): the original
        return f
    try:
        os.makedirs(SMALL_DIR, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except OSError:
        pass
    return data, "image/webp"


def image_file(name):
    """(bytes, content type) of a cached photo, for GET /photo/<file>, or None."""
    if not re.fullmatch(r"(\d{8,14}|c-[0-9a-f]{12})\.(jpg|png)", name):   # barcode (Open Facts) or c-<id> (Commons)
        return None
    path = os.path.join(IMG_DIR, name)
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return f.read(), "image/jpeg" if name.endswith(".jpg") else "image/png"


# ---------- page frame ----------

CSS = """
:root{--ink:#2b1426;--ink-soft:#5e4a59;--plum:#7e2f63;--plum-deep:#4a1a3b;--mauve:#c58bb0;--paper:#f4eef3;--white:#fff;
--line:#e3d6e0;--ok:#2f7a4f;--ok-bg:#e6f2ea;--display:"Bricolage Grotesque",system-ui,sans-serif;--text:"Figtree",system-ui,sans-serif}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:400 1.0625rem/1.6 var(--text)}
a{color:var(--plum);text-underline-offset:3px}a:hover{color:var(--plum-deep)}
:focus-visible{outline:3px solid var(--plum);outline-offset:3px;border-radius:4px}
.wrap{width:min(1120px,100% - 32px);margin-inline:auto}
.top{padding:22px 0}.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px}
.brand{display:flex;align-items:center;gap:10px;color:var(--ink);text-decoration:none;font:700 1.125rem/1 var(--display)}
.brand img{width:30px;height:30px}
.btn{display:inline-flex;align-items:center;gap:10px;padding:13px 22px;border-radius:999px;background:var(--plum);color:var(--white);font:600 1rem/1 var(--text);text-decoration:none;border:0;cursor:pointer}
.btn:hover{background:var(--plum-deep);color:var(--white)}.btn.small{padding:10px 18px;font-size:.9375rem}
.btn.quiet{background:transparent;color:var(--plum);box-shadow:inset 0 0 0 1.5px var(--mauve)}.btn.quiet:hover{background:var(--white);color:var(--plum-deep)}
.back{display:inline-flex;gap:6px;margin:0 0 10px;padding:8px 0;font:600 .9375rem/1 var(--text);text-decoration:none}.back:hover{text-decoration:underline}
h1{margin:0 0 18px;font:800 clamp(2.3rem,5.6vw,4rem)/1 var(--display);letter-spacing:-.035em}
h2{margin:0 0 6px;font:750 1.6rem/1.1 var(--display);letter-spacing:-.02em}
.sub{margin:0 0 22px;color:var(--ink-soft);font-size:.9375rem}.muted{color:var(--ink-soft);font-size:.875rem}
.card{background:var(--white);border:1px solid var(--line);border-radius:22px;padding:30px}.card+.card{margin-top:28px}
.grid{display:grid;grid-template-columns:1.25fr .75fr;gap:28px;align-items:start;padding-bottom:72px}
.head{padding:0 0 36px;display:grid;grid-template-columns:220px 1fr;gap:36px;align-items:center}.head.nophoto{grid-template-columns:1fr}
.house,.kind{font:600 1.0625rem/1 var(--display);color:var(--plum);margin:0 0 10px}
.photo{margin:0}.photo img{width:100%;aspect-ratio:1;object-fit:contain;background:var(--white);border:1px solid var(--line);border-radius:22px;padding:14px;display:block}
.photo figcaption{margin-top:8px;font-size:.75rem;color:var(--ink-soft)}.photo figcaption a{color:var(--ink-soft)}
.tags{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 22px;padding:0;list-style:none}
.tags li{padding:6px 12px;border-radius:999px;background:var(--white);border:1px solid var(--line);font-size:.9375rem}
.trust{display:flex;flex-wrap:wrap;gap:6px 22px;color:var(--ink-soft);font-size:.9375rem;margin:0}.trust b{color:var(--ink);font-weight:600}
.tier{display:grid;grid-template-columns:92px 1fr;gap:14px;padding:18px 0;border-top:1px solid var(--line)}.tier:last-of-type{border-bottom:1px solid var(--line)}.tier:last-of-type:has(+ details.single){border-bottom:0}
.tier h3{margin:4px 0 0;font:700 1rem/1.2 var(--display)}.tier h3 small{display:block;font:400 .8125rem/1.3 var(--text);color:var(--ink-soft);margin-top:3px}
.notes{display:flex;flex-wrap:wrap;gap:8px;margin:0;padding:0;list-style:none}
.note{display:inline-flex;align-items:center;gap:7px;padding:7px 13px;border-radius:999px;font:500 .9688rem/1.2 var(--text);text-decoration:none}
a.note:hover{box-shadow:0 0 0 2px var(--plum)}
.note.ok{background:var(--white);color:var(--ink);border:1px solid var(--line)}a.note.ok:hover{border-color:var(--mauve);box-shadow:none}
.note.one{background:var(--paper);color:var(--ink-soft);border:1px dashed var(--mauve)}.note small{font-size:.75rem;opacity:.75}
.legend{display:flex;flex-wrap:wrap;gap:8px 20px;margin:18px 0 0;font-size:.875rem;color:var(--ink-soft)}
.legend span{display:inline-flex;align-items:center;gap:7px}.legend i{width:14px;height:14px;border-radius:50%;display:inline-block}
.k-ok{background:var(--ok-bg);box-shadow:inset 0 0 0 1.5px var(--ok)}.k-one{background:var(--paper);border:1px dashed var(--mauve)}
table{width:100%;border-collapse:collapse;font-size:.9688rem}
th{text-align:start;font:600 .8125rem/1.2 var(--text);color:var(--ink-soft);text-transform:uppercase;letter-spacing:.06em;padding:0 0 10px;padding-inline-end:8px}
td{padding:12px 0;padding-inline-end:8px;border-top:1px solid var(--line);vertical-align:baseline}.num{text-align:end;font-variant-numeric:tabular-nums}
th.num+th,td.num+td{padding-inline-start:14px}td .low{font:700 1.0625rem/1 var(--display)}
.bars{margin:26px 0 0;display:grid;grid-template-columns:fit-content(45%) minmax(0,1fr) auto;gap:10px}.bars h3{grid-column:1/-1;margin:0 0 4px;font:700 1rem/1.2 var(--display)}
.bar{display:grid;grid-column:1/-1;grid-template-columns:104px 1fr 72px;grid-template-columns:subgrid;gap:10px;align-items:center;font-size:.9063rem}
.bar span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.track{height:12px;background:var(--paper);border-radius:6px;overflow:hidden}.fill{display:block;height:100%;background:var(--mauve);border-radius:6px}
.bar.best .fill{background:var(--plum)}.bar .eur{text-align:end;font-variant-numeric:tabular-nums}.bar.best .eur{font-weight:700}
dl.facts{margin:0}dl.facts div{padding:12px 0;border-top:1px solid var(--line)}dl.facts div:first-child{border-top:0;padding-top:0}
dl.facts dt{font:600 .8125rem/1.2 var(--text);color:var(--ink-soft);text-transform:uppercase;letter-spacing:.06em}dl.facts dd{margin:5px 0 0}
.codes{font:500 .875rem/1.7 ui-monospace,Consolas,monospace}
.recent[hidden]{display:none}.recent h2{font-size:1.05rem;margin:0 0 8px}.recent ul{list-style:none;margin:0;padding:0}
.recent a{display:flex;align-items:center;gap:10px;padding:6px 0;color:var(--ink);text-decoration:none;font:650 .9rem/1.25 var(--display)}
.recent a:hover span{text-decoration:underline}.recent img,.recent i{width:40px;height:40px;flex:none;border-radius:8px;object-fit:cover;background:var(--paper)}
.recent i{display:grid;place-items:center;font:800 1.1rem/1 var(--display);color:var(--plum)}
.recent small{display:block;font:500 .75rem/1.3 var(--text);color:var(--ink-soft)}
.rclear{margin-top:8px;border:0;background:none;padding:0;color:var(--ink-soft);font:500 .8rem/1 var(--text);text-decoration:underline;cursor:pointer}
.help{background:var(--plum);color:var(--white);border:0}.help h2{color:var(--white);font-size:1.35rem}
.help p{color:#f3dcea;margin:0 0 18px;font-size:.9688rem}.help .btn{background:var(--white);color:var(--plum-deep)}
.hero{padding:36px 0 56px}.hero h1{font-size:clamp(2.5rem,5.6vw,4.4rem);line-height:.98;max-width:14ch}
.lead{margin:0 0 28px;font-size:1.1875rem;color:var(--ink-soft);max-width:36em}
.search{display:flex;gap:10px;max-width:560px}
.search input{flex:1;min-width:0;padding:14px 20px;border-radius:999px;border:1.5px solid var(--mauve);background:var(--white);font:400 1rem/1 var(--text);color:var(--ink)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);background:var(--white);border:1px solid var(--line);border-radius:22px;overflow:hidden}
.stats div{padding:26px 26px 24px;border-inline-start:1px solid var(--line)}.stats div:first-child{border-inline-start:0}
.stats b{display:block;font:800 clamp(2rem,4vw,2.8rem)/1 var(--display);letter-spacing:-.03em}
.stats span{display:block;margin-top:8px;color:var(--ink-soft);font-size:.9375rem;line-height:1.35}.stats .hl b{color:var(--plum)}
.asof{margin:12px 0 0;color:var(--ink-soft);font-size:.875rem}
section.part{padding:80px 0 0}section.part h2{font-size:clamp(1.8rem,3.4vw,2.5rem);margin-bottom:14px}
.intro{margin:0 0 32px;color:var(--ink-soft);max-width:38em}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin:0;padding:0;list-style:none;counter-reset:s}
.steps li{background:var(--white);border:1px solid var(--line);border-radius:22px;padding:26px;counter-increment:s}
.steps li::before{content:counter(s);display:grid;place-items:center;width:38px;height:38px;border-radius:50%;background:var(--paper);color:var(--plum);font:800 1.125rem/1 var(--display);margin-bottom:16px}
.steps h3{margin:0 0 6px;font:700 1.1875rem/1.25 var(--display)}.steps p{margin:0;color:var(--ink-soft);font-size:.9688rem}
.chip{display:inline-flex;gap:6px;padding:3px 10px;border-radius:999px;background:var(--paper);color:var(--ink);font-weight:500;font-size:.875rem}
.chip::before{content:"\\2713";color:var(--ok);font-weight:700}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:20px}
.pcard{display:flex;flex-direction:column;background:var(--white);border:1px solid var(--line);border-radius:22px;padding:22px;color:var(--ink);text-decoration:none}
.pcard:hover{color:var(--ink);box-shadow:0 18px 40px -22px rgba(74,26,59,.45)}
.ptop{display:grid;grid-template-columns:minmax(0,1fr) 84px;gap:14px;height:100px;margin-bottom:12px}.pt{min-width:0}
.pimg{width:84px;height:84px;border-radius:14px;background:var(--paper);overflow:hidden}
.pimg img{width:100%;height:100%;object-fit:contain;padding:6px;display:block}
.ph{display:grid;place-items:center;font:800 2.1rem/1 var(--display);color:#fff;text-shadow:0 1px 10px rgba(43,20,38,.35)}
.pimg .ph{width:100%;height:100%}
.photo .ph{width:100%;aspect-ratio:1;border-radius:22px;font-size:clamp(3rem,9vw,5.5rem)}
.plist .ph{width:56px;height:56px;border-radius:12px;flex:none;font-size:1.5rem}
.chead .ph{width:96px;height:96px;border-radius:14px;margin-bottom:10px;font-size:2.6rem}
.pcard .h{font:600 .9375rem/1 var(--display);color:var(--plum);margin:0 0 8px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pcard .n{font:750 1.25rem/1.15 var(--display);margin:0 0 4px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.pcard .c{color:var(--ink-soft);font-size:.875rem;line-height:1.4;margin:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pcard ul{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 16px;padding:0;list-style:none}
.pcard li{padding:4px 10px;border-radius:999px;background:var(--white);border:1px solid var(--line);color:var(--ink);font-size:.8438rem}
.pcard .p{display:flex;justify-content:space-between;border-top:1px solid var(--line);padding-top:12px;font-size:.9375rem;color:var(--ink-soft);margin:auto 0 0}
.pcard .p b{color:var(--ink)}.pcard li.more{border-color:transparent;background:none;padding-inline:4px;color:var(--ink-soft)}
.soon{border-style:dashed;background:transparent;display:grid;place-content:center;text-align:center;color:var(--ink-soft);min-height:220px}
.soon b{display:block;font:700 1.125rem/1.3 var(--display);color:var(--ink);margin-bottom:6px}
.open{margin:80px 0 0;background:var(--plum);color:var(--white);border-radius:28px;padding:52px;display:grid;grid-template-columns:1fr 1fr;gap:44px}
.open h2{color:var(--white);font-size:clamp(1.8rem,3.4vw,2.5rem)}.open p,.open ul{margin:0 0 16px;color:#f3dcea}.open a{color:var(--white)}
.open code{font:500 .875rem/1.5 ui-monospace,Consolas,monospace;background:rgba(255,255,255,.12);padding:2px 7px;border-radius:6px;color:var(--white);word-break:break-all}
.open .btn{background:var(--white);color:var(--plum-deep)}
.swatch{height:150px;border-radius:22px}
.where{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.where div{border-radius:14px;padding:12px 14px;background:var(--paper);color:var(--ink-soft);font-size:.9375rem}
.where div.on{background:var(--plum);color:var(--white)}.where b{display:block;font:700 1rem/1.2 var(--display)}
.plist{margin:0;padding:0;list-style:none}.plist li{border-top:1px solid var(--line)}.plist li:first-child{border-top:0}
.plist a{display:grid;grid-template-columns:56px 1fr;gap:14px;align-items:center;padding:14px 0;color:var(--ink);text-decoration:none}
.plist a:hover b{text-decoration:underline}.plist img,.plist i{width:56px;height:56px;object-fit:contain;background:var(--paper);border-radius:12px;padding:4px;display:block}
.plist small{display:block;color:var(--ink-soft);font-size:.875rem}
.pairs{display:flex;flex-wrap:wrap;gap:8px;margin:0;padding:0;list-style:none}
.pairs a{display:inline-block;padding:7px 13px;border-radius:999px;background:var(--paper);color:var(--ink);text-decoration:none;font-size:.9375rem}
.pairs a:hover{box-shadow:0 0 0 2px var(--plum)}
.brandintro{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin:0 0 8px;align-items:start}.brandintro .card,.brandintro .card+.card{margin:0}.pairs small{opacity:.6;margin-inline-start:2px}
.famh{margin:32px 0 12px;scroll-margin-top:16px}.famh small{font-weight:400;opacity:.55;font-size:.8em}
.src{font-size:.875rem;color:var(--ink-soft);border-top:1px solid var(--line);padding-top:14px;margin-top:18px}
.results{margin:0;padding:0;list-style:none}.results li{border-top:1px solid var(--line);padding:14px 0}
footer{padding:36px 0 56px;color:var(--ink-soft);font-size:.875rem;border-top:1px solid var(--line);margin-top:40px}footer p{margin:0 0 8px;max-width:75ch}
@media (max-width:900px){.grid,.open,.steps{grid-template-columns:1fr}.head{grid-template-columns:120px 1fr;gap:18px;align-items:start}
.card{padding:22px 18px;border-radius:18px}.tier{grid-template-columns:1fr;gap:10px}
.hide-sm{display:none}.stats{grid-template-columns:1fr 1fr}.stats div:nth-child(3){border-inline-start:0}.stats div:nth-child(n+3){border-top:1px solid var(--line)}
.stats div{padding:20px 18px}.open{padding:34px 22px;gap:24px}section.part{padding-top:60px}.search{flex-direction:column}.swatch{height:90px}}
.top nav{display:flex;align-items:center;gap:14px}.lang{font:600 .9375rem/1 var(--text);text-decoration:none;color:var(--ink-soft)}
.langsel{position:relative}.langsel summary{list-style:none;display:inline-flex;align-items:center;gap:7px;cursor:pointer;padding:9px 14px;border-radius:999px;border:1.5px solid var(--line);background:var(--white);font:600 .9375rem/1 var(--text);color:var(--ink)}
.langsel summary::-webkit-details-marker{display:none}.langsel summary::after{content:"";width:7px;height:7px;border:solid var(--ink-soft);border-width:0 2px 2px 0;transform:rotate(45deg) translate(-2px,-2px);margin-inline-start:2px}
.langsel[open] summary{border-color:var(--mauve)}
.langsel ul{position:absolute;inset-inline-end:0;top:calc(100% + 6px);z-index:10;margin:0;padding:6px;list-style:none;background:var(--white);border:1px solid var(--line);border-radius:16px;box-shadow:0 18px 40px -18px rgba(74,26,59,.45);min-width:170px}
.langsel li a{display:block;padding:9px 12px;border-radius:10px;color:var(--ink);text-decoration:none;font-size:.9688rem}
.langsel li a:hover{background:var(--paper)}.langsel li a[aria-current]{font-weight:700;color:var(--plum)}
@media (max-width:560px){.top .btn.small{display:none}}
.lang:hover{color:var(--plum)}
.chart{margin:26px 0 0}.chart h3{margin:0 0 8px;font:700 1rem/1.2 var(--display)}.chart svg{width:100%;height:auto;display:block}
.chart .axis{display:flex;justify-content:space-between;font-size:.8125rem;color:var(--ink-soft);margin-top:4px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0;padding:0;list-style:none}
.chips a{display:inline-block;padding:8px 14px;border-radius:999px;background:var(--white);border:1px solid var(--line);color:var(--ink);text-decoration:none;font-size:.9688rem}
.chips a:hover{box-shadow:0 0 0 2px var(--plum)}.chips small{color:var(--ink-soft);margin-inline-start:4px}
.letter{font:750 1.25rem/1 var(--display);margin:26px 0 12px;color:var(--plum)}.card h2.letter:first-child{margin-top:0}
.tiles.notegrid{grid-template-columns:repeat(auto-fill,minmax(112px,1fr));gap:22px 12px}.notegrid .nimg{width:96px;height:96px;border-radius:22px;font-size:2rem}
.notegrid .tile small{color:var(--ink-soft);font-size:.8125rem;margin-top:-4px}
.sr{position:absolute;opacity:0;width:1px;height:1px;margin:0;pointer-events:none}.sr-t{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.score{display:flex;align-items:baseline;gap:10px;margin:4px 0 6px}.score .big{font:800 2.4rem/1 var(--display)}.score .st{color:var(--plum);font-size:1.3rem;letter-spacing:2px}
form.vote{margin-top:22px;padding-top:18px;border-top:1px solid var(--line)}form.vote h3{margin:0 0 2px;font:700 1.05rem/1.2 var(--display)}form.vote .sub{margin:0 0 12px;font-size:.875rem}
form.vote fieldset{border:0;padding:0;margin:12px 0 0;min-width:0}form.vote legend{font:600 .875rem/1.3 var(--text);margin-bottom:6px;padding:0}.qgrid{display:grid;grid-template-columns:1fr;gap:4px}
.own{display:flex;gap:10px;align-items:center;padding:9px 12px;background:var(--paper);border-radius:12px;font-weight:600;font-size:.9375rem;cursor:pointer}
.own input{width:20px;height:20px;accent-color:var(--plum)}
.stars .opts{display:inline-flex;flex-direction:row-reverse;gap:2px}
.stars label{cursor:pointer;font-size:1.6rem;line-height:1;color:var(--ink-soft);padding:0 2px}.stars label::before{content:"\\2606"}
.stars label:hover,.stars label:hover~label,.stars input:checked~label{color:var(--plum)}
.stars label:hover::before,.stars label:hover~label::before,.stars input:checked~label::before{content:"\\2605"}
.scale .opts{display:grid;grid-template-columns:repeat(5,1fr);gap:6px}
.scale label{display:grid;place-items:center;text-align:center;min-height:40px;padding:6px 8px;border-radius:14px;border:1.5px solid var(--line);background:var(--white);cursor:pointer;font-size:.8438rem;line-height:1.2}
.scale label:hover{border-color:var(--mauve)}.scale input:checked+label{background:var(--plum);border-color:var(--plum);color:var(--white)}
form.vote input:focus-visible+label{outline:3px solid var(--plum);outline-offset:2px}
form.vote .btn{margin-top:16px;padding:11px 20px;font-size:.9375rem}form.vote .muted{margin-top:10px;font-size:.8125rem}form.vote .vmsg{margin:4px 0 12px;padding:9px 14px;font-size:.9375rem}
.vmsg{padding:12px 16px;border-radius:14px;background:#fdf0e6;color:#6b3a12;margin:0 0 14px}.vmsg.ok{background:var(--ok-bg);color:#173f28}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(84px,1fr));gap:14px 10px;margin:0;padding:0;list-style:none}
.tile{display:flex;flex-direction:column;align-items:center;gap:7px;text-align:center;font:500 .875rem/1.25 var(--text);color:var(--ink);text-decoration:none}
.nimg{width:72px;height:72px;border-radius:18px;overflow:hidden;display:grid;place-items:center;background:var(--c,var(--paper));color:var(--f,var(--ink-soft));font:700 1.625rem/1 var(--display);box-shadow:0 0 0 1px var(--line)}
.nimg img{width:100%;height:100%;object-fit:cover;display:block}a.tile:hover .nimg{box-shadow:0 0 0 2px var(--mauve)}a.tile:hover{color:var(--plum)}
.credit{margin:10px 0 0;font-size:.8125rem}
/* Sources and credits at the end of a page: quiet, two columns (what / who and licence). */
.credits{margin:48px 0 0;padding:22px 0 0;border-top:1px solid var(--line);color:var(--ink-soft);font-size:.8125rem;line-height:1.5}
.credits h2{font:700 .95rem/1.2 var(--display);color:var(--ink);margin:0 0 10px}
.credits dl{margin:0;display:grid;gap:6px}.credits dl div{display:grid;grid-template-columns:minmax(110px,160px) 1fr;gap:12px}
.credits dt{font-weight:600;color:var(--ink)}.credits dd{margin:0}.credits a{color:var(--ink-soft)}
@media (max-width:560px){.credits dl div{grid-template-columns:1fr;gap:0}}
.notehead{grid-template-columns:1.25fr .75fr;gap:28px;align-items:start}.notehead h1{margin-bottom:0}
.notesmell{margin:20px 0 0}
@media (max-width:900px){.notehead{grid-template-columns:1fr;gap:20px}.notehead>figure,.notehead>.astrip,.notehead>.swatch{order:-1;max-width:420px}}
.notephoto{margin:0}.notephoto img{width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:22px;display:block;background:var(--paper)}
.notephoto figcaption{margin-top:6px;font-size:.75rem;color:var(--ink-soft)}.notephoto figcaption a{color:var(--ink-soft)}
details.single{border-top:1px solid var(--line);padding-top:14px}details.single summary{cursor:pointer;font-weight:600;font-size:.9375rem;color:var(--ink-soft)}
details.single summary:hover{color:var(--plum)}details.single p{margin:8px 0 6px}details.single ul{margin:0;padding:0;list-style:none;columns:2;column-gap:24px}
details.single li{font-size:.9063rem;padding:3px 0;break-inside:avoid}details.single li .muted{display:inline-block;min-width:3.6em}
@media (max-width:560px){details.single ul{columns:1}}
.astrip{display:flex;gap:3px;height:44px;border-radius:12px;overflow:hidden;margin-top:6px}.astrip i{flex:var(--w) 1 0;min-width:8px;background:var(--c)}
.achips{display:flex;flex-wrap:wrap;gap:8px 18px;margin:14px 0 0;padding:0;list-style:none}
.achips li{display:inline-flex;align-items:center;gap:7px;font:500 .9375rem/1.2 var(--text);color:var(--ink)}
.achips li i{width:12px;height:12px;border-radius:50%;flex:none;background:var(--c);box-shadow:inset 0 0 0 1px rgba(0,0,0,.12)}
.achips small{color:var(--ink-soft);font-size:.8125rem;font-variant-numeric:tabular-nums}
@media (prefers-reduced-motion:no-preference){.astrip i{animation:grow .9s cubic-bezier(.2,.7,.2,1) both;animation-delay:calc(var(--i) * 70ms + 150ms);transform-origin:left}@keyframes grow{from{transform:scaleX(0)}}}
.vlist{display:grid;gap:18px;margin:14px 0 4px}.vq h3{margin:0 0 8px;font:700 .9375rem/1.2 var(--display)}
.vrow{display:grid;grid-template-columns:repeat(5,1fr);gap:6px}.vcell{display:grid;justify-items:center;align-content:start;gap:4px;text-align:center;font-size:.8125rem;line-height:1.2;color:var(--ink-soft)}
.vcol{width:100%;height:44px;background:var(--paper);border-radius:10px;display:flex;align-items:flex-end;overflow:hidden}.vcol i{display:block;width:100%;height:var(--h);min-height:3px;background:var(--mauve)}
.vcell b{font:700 .875rem/1 var(--text);color:var(--ink)}.vcell.best i{background:var(--plum)}.vcell.best .l{color:var(--ink);font-weight:600}
.vbar{display:grid;grid-template-columns:8.5em minmax(48px,1fr) 1.6em;gap:10px;align-items:center;font-size:.8125rem;line-height:1.5;color:var(--ink-soft)}
.vbar .l{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.vbar .track{height:8px}.vbar .n{text-align:end;font-variant-numeric:tabular-nums}
.vbar.best{color:var(--ink)}.vbar.best .fill{background:var(--plum)}.vbar.best .n{font-weight:700}
.score{margin:2px 0 4px}.score .big{font-size:2rem}
@media (max-width:560px){.scale label,.vcell{font-size:.75rem}.scale label{padding:6px 4px}.astrip{height:32px;border-radius:10px}}
.sizes{margin-top:24px}.szpick{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:4px}
.szpick label{padding:8px 14px;border-radius:999px;border:1.5px solid var(--line);background:var(--white);font:600 .875rem/1 var(--text);color:var(--ink-soft);cursor:pointer}
.szpick label:hover{border-color:var(--mauve);color:var(--ink)}.szp{display:none}.sizes .bars{margin-top:18px}
.dbhero{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:40px;align-items:end;padding:28px 0 4px}
.dbhero h1{font-size:clamp(2.2rem,4.4vw,3.6rem);max-width:none;margin:0}.dbhero .lead{font-size:1.0625rem;margin:0 0 6px}
section.part.first{padding-top:44px}.parthead{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}
.parthead h2{margin:0}.parthead h2 small{font:600 1rem/1 var(--text);color:var(--ink-soft);margin-inline-start:6px;vertical-align:middle}
section.part.first .parthead{margin-bottom:22px}.showsel ul,.regsel ul{min-width:150px}
.regsel li button{display:block;width:100%;text-align:start;border:0;background:none;cursor:pointer;padding:9px 12px;border-radius:10px;color:var(--ink);font:inherit;font-size:.9688rem}
.regsel li button:hover{background:var(--paper)}.regsel li button[aria-current]{font-weight:700;color:var(--plum)}#prices .parthead{margin-bottom:6px}#prices .parthead h2{margin:0}
.pager{display:flex;flex-wrap:wrap;justify-content:center;align-items:center;gap:6px;margin:30px 0 0}
.pager a,.pager span{min-width:40px;height:40px;padding:0 12px;display:inline-grid;place-items:center;border-radius:999px;font:600 .9375rem/1 var(--text);text-decoration:none}
.pager a{background:var(--white);border:1.5px solid var(--line);color:var(--ink)}.pager a:hover{border-color:var(--mauve);color:var(--plum)}
.pager .cur{background:var(--plum);color:var(--white)}.pager .gap{color:var(--ink-soft);min-width:20px;padding:0}.pager .step{padding:0 16px}
.top .wrap{gap:18px}.hsearch{flex:1;max-width:440px;display:flex;align-items:center;background:var(--white);border:1.5px solid var(--line);border-radius:999px;padding:3px;padding-inline-start:16px}
.hsearch:focus-within{border-color:var(--mauve)}.hsearch input{flex:1;min-width:0;border:0;background:none;font:400 .9688rem/1.2 var(--text);color:var(--ink);padding:8px 0;outline:none}
.hsearch button{border:0;background:var(--plum);color:var(--white);width:38px;height:38px;border-radius:50%;display:grid;place-items:center;cursor:pointer}.hsearch button:hover{background:var(--plum-deep)}
@media (max-width:760px){.top .wrap{flex-wrap:wrap}.hsearch{order:3;flex-basis:100%;max-width:none}}
.listsearch{display:flex;align-items:center;max-width:560px;margin:0 0 24px;background:var(--white);border:1.5px solid var(--line);border-radius:999px;padding:4px;padding-inline-start:18px}
.listsearch:focus-within{border-color:var(--mauve)}.listsearch input{flex:1;min-width:0;border:0;background:none;font:400 1rem/1.2 var(--text);color:var(--ink);padding:9px 0;outline:none}
.listsearch button{border:0;background:var(--plum);color:var(--white);width:40px;height:40px;border-radius:50%;display:grid;place-items:center;cursor:pointer}.listsearch button:hover{background:var(--plum-deep)}
.nomatch{margin:8px 0 14px;color:var(--ink-soft)}.sugg{margin:18px 0 12px;font-size:1.1rem}
/* Filters under the search on /database: pill selects with a drawn chevron (no image: CSP), a set one in plum. */
.dbfind{margin:0 0 24px}.dbfind .listsearch{margin:0 0 14px}
.filters{display:flex;flex-wrap:wrap;align-items:flex-end;gap:10px 12px}
.fsel{display:flex;flex-direction:column;gap:5px;font:600 .75rem/1 var(--text);color:var(--ink-soft)}
.fsel select{-webkit-appearance:none;appearance:none;min-width:150px;max-width:220px;padding:9px 14px;padding-inline-end:34px;border:1.5px solid var(--line);border-radius:999px;
background-color:var(--white);
font:500 .9rem/1.2 var(--text);color:var(--ink);cursor:pointer}
.fsel select{background-image:linear-gradient(45deg,transparent 50%,var(--ink-soft) 50%),linear-gradient(135deg,var(--ink-soft) 50%,transparent 50%);
background-position:calc(100% - 20px) 52%,calc(100% - 15px) 52%;background-size:5px 5px;background-repeat:no-repeat}
[dir=rtl] .fsel select{background-position:15px 52%,20px 52%}
.fsel select:hover{border-color:var(--mauve)}.fsel select:focus-visible{outline:2px solid var(--plum);outline-offset:2px}
.fsel.on select{border-color:var(--plum);background-color:var(--paper);font-weight:600}
.fcount{margin:0 0 16px;color:var(--ink-soft);font-size:.9rem}.fcount a{margin-inline-start:14px;color:var(--plum);font-weight:600}
@media (max-width:560px){.fsel{flex:1 1 calc(50% - 6px)}.fsel select{min-width:0;max-width:none;width:100%}}.listsearch input::-webkit-search-cancel-button,.hsearch input::-webkit-search-cancel-button{-webkit-appearance:none;appearance:none}
.pcard{transition:opacity .22s ease,transform .22s ease}.pcard.out{opacity:0;transform:scale(.96)}
.pcard.in{animation:cardin .28s ease both}@keyframes cardin{from{opacity:0;transform:translateY(6px)}}
#results.live .astrip i{animation:none}
.langsel summary{height:40px;padding:0 14px}.top .btn.small{height:40px;padding:0 18px}
.how h2{font-size:clamp(1.3rem,2.4vw,1.6rem)}.how .intro{font-size:.9375rem;margin-bottom:18px}.how .steps{gap:14px}
.how .steps li{padding:18px;border-radius:18px}.how .steps li::before{width:28px;height:28px;font-size:.9375rem;margin-bottom:10px}
.how .steps h3{font-size:1rem}.how .steps p{font-size:.875rem}
.astrip.mini{height:12px;border-radius:6px;gap:2px;margin:0 0 14px}.astrip.mini.none{background:var(--paper)}
.official{margin:0 0 18px;font-size:.875rem;font-weight:600;color:var(--plum)}.astrip.big{height:150px;border-radius:22px;gap:4px;margin:0}
@media (max-width:900px){.dbhero{grid-template-columns:1fr;gap:12px}.astrip.big{height:90px}}
.top .mainnav{display:flex;gap:2px}.mainnav a{padding:10px 14px;border-radius:999px;font:600 .9688rem/1 var(--text);color:var(--ink);text-decoration:none;white-space:nowrap}
.mainnav a:hover{background:var(--white);color:var(--plum)}.mainnav a[aria-current]{background:var(--white);color:var(--plum);box-shadow:inset 0 0 0 1.5px var(--line)}
@media (max-width:1060px){.top .wrap{flex-wrap:wrap}.hsearch{order:3;flex-basis:100%;max-width:none}}
@media (max-width:700px){.top .mainnav{order:2;flex-basis:100%;overflow-x:auto;margin:0 -6px;scrollbar-width:none}.mainnav a{padding:9px 12px}}
.kicker{font:700 .8125rem/1.2 var(--text);letter-spacing:.09em;text-transform:uppercase;color:var(--plum);margin:0 0 14px}
.homehero{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr);gap:56px;align-items:center;padding:28px 0 56px}
.homehero h1{font-size:clamp(2.4rem,5.2vw,4.2rem);line-height:.98;max-width:13ch}.homehero .lead{font-size:1.125rem}
.bigsearch{margin:0 0 16px}.bigsearch input{font-size:1.0625rem;padding:12px 0}.bigsearch button{width:46px;height:46px}
.tries{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0;font-size:.9375rem;color:var(--ink-soft)}
.tries a{padding:6px 13px;border-radius:999px;background:var(--white);border:1px solid var(--line);color:var(--ink);text-decoration:none}.tries a:hover{border-color:var(--mauve);color:var(--plum)}
.hp .notegrid{grid-template-columns:repeat(6,minmax(0,1fr))}.mosaic a,.mosaic img{min-width:0}
.mosaic{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;padding-bottom:26px}
.mosaic a{position:relative;display:block;aspect-ratio:1;border-radius:22px;overflow:hidden;background:var(--line);color:#fff;text-decoration:none}
.mosaic a:nth-child(3n+2){transform:translateY(26px)}.mosaic img{width:100%;height:100%;object-fit:cover;display:block;transition:transform .4s ease}
.mosaic span{position:absolute;inset:auto 0 0 0;padding:26px 12px 10px;font:600 .875rem/1.2 var(--text);background:linear-gradient(transparent,rgba(43,20,38,.72))}
.mosaic a:hover img{transform:scale(1.05)}
.doors{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin:0;padding:0;list-style:none}
.door{position:relative;display:flex;flex-direction:column;gap:6px;height:100%;background:var(--white);border:1px solid var(--line);border-radius:22px;padding:22px;color:var(--ink);text-decoration:none}
.door b{font:750 1.375rem/1.1 var(--display);letter-spacing:-.01em}.door .dn{font:600 .9375rem/1.2 var(--text);color:var(--plum)}
.door .dd{margin-top:4px;color:var(--ink-soft);font-size:.9375rem;line-height:1.45}
.door .go{position:absolute;top:22px;inset-inline-end:22px;font:700 1.25rem/1 var(--display);color:var(--plum);transition:transform .2s ease}
.door:hover{color:var(--ink);border-color:var(--mauve);box-shadow:0 18px 40px -22px rgba(74,26,59,.45)}.door:hover .go{transform:translateX(4px)}[dir=rtl] .chart .axis{direction:ltr}
.hp .parthead{margin-bottom:18px}.hp .parthead+.intro{margin:-6px 0 22px}.parthead .more{font:600 .9688rem/1 var(--text);text-decoration:none}.parthead .more:hover{text-decoration:underline}
.extband{margin:80px 0 0;background:var(--plum);color:var(--white);border-radius:28px;padding:48px 56px 0;display:grid;grid-template-columns:280px minmax(0,1fr);gap:56px;overflow:hidden}
.extband img{width:100%;height:auto;align-self:end;display:block;border-radius:22px 22px 0 0;box-shadow:0 -12px 40px -16px rgba(0,0,0,.45)}
.extband>div{align-self:center;padding-bottom:48px}.extband .kicker{color:#f3c6e2}
.extband h2{color:var(--white);font-size:clamp(1.8rem,3.4vw,2.5rem);margin:0 0 12px}.extband p{color:#f3dcea;margin:0 0 16px;max-width:34em}
.extband ul{margin:0 0 26px;padding:0;list-style:none;display:grid;gap:10px}.extband li{display:flex;gap:10px}.extband li::before{content:"\\2713";font-weight:700}
.extband .acts{display:flex;flex-wrap:wrap;gap:12px;margin:0}.extband .btn{background:var(--white);color:var(--plum-deep)}
.extband .btn.quiet{background:transparent;color:var(--white);box-shadow:inset 0 0 0 1.5px rgba(255,255,255,.55)}.extband .btn.quiet:hover{background:rgba(255,255,255,.12)}
@media (max-width:900px){.homehero{grid-template-columns:minmax(0,1fr);gap:28px;padding-bottom:36px}.mosaic{max-width:520px}.doors{grid-template-columns:1fr 1fr}.hp .notegrid{grid-template-columns:repeat(4,minmax(0,1fr))}
.extband{grid-template-columns:1fr;padding:34px 22px 0;gap:28px}.extband>div{padding-bottom:0}.extband img{order:2;max-width:260px;justify-self:center}}
.sh1{font-size:clamp(2rem,4.4vw,3.2rem);margin:0 0 20px}.sres{padding-top:44px}.listsearch+.sres{padding-top:24px}.sres h2 small{font:600 1rem/1 var(--text);color:var(--ink-soft);margin-inline-start:6px;vertical-align:middle}.pcard .rate{color:var(--plum)}
@media (max-width:430px){.top .wrap{gap:10px 8px}.brand{font-size:1rem;gap:8px}.brand img{width:26px;height:26px}.langsel summary{padding:0 11px}}
@media (max-width:560px){.doors{grid-template-columns:1fr}.hp .notegrid{grid-template-columns:repeat(3,minmax(0,1fr))}.mosaic{gap:8px}.mosaic a{border-radius:16px}.mosaic span{font-size:.8125rem;padding:20px 8px 7px}}
"""
# The size picker of the price card (no script): the n-th radio shows the n-th panel and marks the n-th button.
MAX_SIZES = 8
CSS += "".join(
    f".sizes input:nth-of-type({n}):checked~.szp:nth-of-type({n}){{display:block}}"
    f".sizes input:nth-of-type({n}):checked~.szpick label:nth-of-type({n}){{background:var(--plum);border-color:var(--plum);color:#fff}}"
    f".sizes input:nth-of-type({n}):focus-visible~.szpick label:nth-of-type({n}){{outline:2px solid var(--mauve);outline-offset:2px}}\n"
    for n in range(1, MAX_SIZES + 1))


def ld_json(obj):
    """JSON for a <script type="application/ld+json"> block: <, > and & as \\u escapes, so no value can end
    the block or start markup in it."""
    s = json.dumps(obj, ensure_ascii=False)
    return s.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def crumbs(lang, items):
    """Breadcrumbs for search engines (Home › Armani › Stronger With You): [(name, path without language)], home first."""
    trail = [("Fragrance Notes", "/")] + list(items)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": BASE + P(lang, u)}
                                for i, (n, u) in enumerate(trail)]}


def search_form(lang, cls, action, value="", hidden=""):
    """The round search field with its magnifier button: in the header ("hsearch"), and under "All perfumes"
    ("listsearch", filtered live as you type by /assets/live.js)."""
    t = T[lang]
    ph = t["search" if cls == "hsearch" else "searchPh"]   # the header's field is too narrow for the long one
    return (f'<form class="{cls}" role="search" action="{action}">{hidden}<input type="search" name="q" value="{e(value)}" '
            f'placeholder="{ph}" aria-label="{t["searchPh"]}" maxlength="100" autocomplete="off">'
            f'<button type="submit" aria-label="{t["search"]}"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" '
            f'stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/>'
            f'<path d="m20 20-3.5-3.5"/></svg></button></form>')


LONG_MENU = 58   # letters in the menu and the button that still fit beside the search


def main_nav(lang, path):
    """The site menu in the header: the parts of the database, then the extension (an English page for now).
    The part the page belongs to is marked."""
    h = HOME[lang]
    here = ("perfumes" if path.startswith(("/database", "/perfume")) else "notes" if path.startswith(("/note", "/notes"))
            else "brands" if path.startswith(("/brand", "/brands")) else "compare" if path.startswith("/compare") else "match" if path.startswith("/match") else "")
    items = (("perfumes", P(lang, "/database"), h["navPerfumes"]), ("notes", P(lang, "/notes"), h["navNotes"]),
             ("brands", P(lang, "/brands"), h["navBrands"]), ("compare", P(lang, "/compare"), CMP.get(lang, CMP["en"])["nav"]),
             ("match", P(lang, "/match"), MATCH.get(lang, MATCH["en"])["nav"]),
             ("ext", "/extension", h["navExt"]))
    links = "".join(f'<a href="{e(u)}"{" aria-current=" + chr(34) + "page" + chr(34) if k == here else ""}>{e(label)}</a>'
                    for k, u, label in items)
    return f'<nav class="mainnav" aria-label="Menu">{links}</nav>'


# Accessibility words: the "skip to content" link (first thing a keyboard user reaches) and the hidden word before the
# language code. All languages here (test_pages checks they're complete).
A11Y = {
    "en": ("Skip to content", "Language"), "nl": ("Naar de inhoud", "Taal"), "de": ("Zum Inhalt springen", "Sprache"),
    "fr": ("Aller au contenu", "Langue"), "es": ("Ir al contenido", "Idioma"), "it": ("Vai al contenuto", "Lingua"),
    "pt": ("Ir para o conteúdo", "Idioma"), "pl": ("Przejdź do treści", "Język"), "cs": ("Přejít na obsah", "Jazyk"),
    "ro": ("Salt la conținut", "Limbă"), "hu": ("Ugrás a tartalomhoz", "Nyelv"), "sv": ("Hoppa till innehållet", "Språk"),
    "el": ("Μετάβαση στο περιεχόμενο", "Γλώσσα"), "tr": ("İçeriğe geç", "Dil"), "ru": ("Перейти к содержимому", "Язык"),
    "uk": ("Перейти до вмісту", "Мова"), "sr": ("Pređi na sadržaj", "Jezik"), "mn": ("Агуулга руу шилжих", "Хэл"),
    "ar": ("انتقل إلى المحتوى", "اللغة"), "he": ("דלג לתוכן", "שפה"), "zh": ("跳到内容", "语言"),
    "ja": ("コンテンツへスキップ", "言語"), "ko": ("본문으로 건너뛰기", "언어"),
}

# The site icon in every size browsers and search engines ask for (Google wants a square of 48px or more and also
# tries /favicon.ico). site/extension.html and site/privacy.html carry the same lines.
ICONS = (f'<link rel="icon" href="{SITE}favicon.ico?v=2" sizes="48x48">'
         f'<link rel="icon" href="{SITE}img/icon.svg?v=2" type="image/svg+xml">'
         f'<link rel="icon" href="{SITE}img/icon-192.png?v=2" type="image/png" sizes="192x192">'
         f'<link rel="apple-touch-icon" href="{SITE}apple-touch-icon.png?v=2">')


# "Recently viewed" on perfume pages (site/seen.js fills it from the browser's own storage): (heading, clear button).
RECENT = {
    "en": ("Recently viewed", "Clear"),
    "nl": ("Onlangs bekeken", "Wissen"),
    "de": ("Zuletzt angesehen", "Löschen"),
    "fr": ("Consultés récemment", "Effacer"),
    "es": ("Vistos recientemente", "Borrar"),
    "it": ("Visti di recente", "Cancella"),
    "pt": ("Vistos recentemente", "Limpar"),
    "pl": ("Ostatnio oglądane", "Wyczyść"),
    "ar": ("شوهدت مؤخرًا", "مسح"),
    "cs": ("Naposledy prohlížené", "Vymazat"),
    "el": ("Είδατε πρόσφατα", "Διαγραφή"),
    "he": ("נצפו לאחרונה", "ניקוי"),
    "hu": ("Nemrég megtekintett", "Törlés"),
    "ja": ("最近見た香水", "消去"),
    "ko": ("최근 본 향수", "지우기"),
    "mn": ("Саяхан үзсэн", "Арилгах"),
    "ro": ("Văzute recent", "Șterge"),
    "ru": ("Недавно просмотренные", "Очистить"),
    "sr": ("Nedavno pregledano", "Obriši"),
    "sv": ("Nyligen visade", "Rensa"),
    "tr": ("Son görüntülenenler", "Temizle"),
    "uk": ("Нещодавно переглянуті", "Очистити"),
    "zh": ("最近浏览", "清除"),
}


def frame(lang, title, desc, path, body, noindex=False, image=None, jsonld=None, foot="", search=True, script=False, view=None):
    """A whole page. `path` is the page's path without the language prefix (the same in every language).
    The header is the same on every page; `search` is False on pages with a search field of their own (the header's
    then hides where it would take a row of its own).
    `view`: a perfume page's {id, name, brand, path, img}; the page loads site/seen.js, which counts one view for
    "most popular" (views.py) and keeps "recently viewed" in the browser. A site file, not a Worker path, so it costs
    no Worker request; bots that don't run JavaScript aren't counted."""
    seen = ("" if not view else '<script src="/seen.js?v=3" ' + " ".join(f'data-{k}="{e(view.get(k) or "")}"' for k in ("id", "name", "brand", "path", "img"))
            + ' defer></script>')
    t = T[lang]
    alt = "".join(f'<link rel="alternate" hreflang="{l}" href="{e(BASE + P(l, path))}">' for l in INDEX_LANGS)
    head = ('<meta name="robots" content="noindex">' if noindex or lang not in INDEX_LANGS else
            f'<link rel="canonical" href="{e(BASE + P(lang, path))}">{alt}<link rel="alternate" hreflang="x-default" href="{e(BASE + path)}">')
    ld = "".join(f'<script type="application/ld+json">{ld_json(x)}</script>' for x in (jsonld if isinstance(jsonld, list) else [jsonld] if jsonld else []))
    # Language menu: a <details> list (no script), every language's version of this same page.
    langs = "".join(f'<li><a href="{e(P(l, path))}" hreflang="{l}" lang="{l}"{" aria-current=" + chr(34) + "true" + chr(34) if l == lang else ""}>'
                    f'{T[l]["langName"]}</a></li>' for l in LANGS)
    # Its name for screen readers is "Language: EN" (hidden word + the visible code), so it includes what's on screen.
    skip, word = A11Y.get(lang, A11Y["en"])
    menu = (f'<details class="langsel"><summary>'
            f'<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">'
            f'<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg>'
            f'<span class="vh">{word}: </span><span title="{t["langName"]}">{lang.upper()}</span></summary><ul>{langs}</ul></details>')
    # A menu too long for one row beside the search (Russian, Greek …): the search always goes under it.
    nav = main_nav(lang, path)
    long = " long" if len(re.sub("<[^>]+>", "", nav)) + len(t["getExt"]) > LONG_MENU else ""
    return f"""<!doctype html>
<html lang="{lang}"{' dir="rtl"' if lang in RTL else ''}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
{head}
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:image" content="{e(image or SITE + 'img/og-2.png')}">
<meta property="og:type" content="website">
<meta property="og:url" content="{e(BASE + P(lang, path))}">
<meta name="twitter:card" content="{'summary' if image else 'summary_large_image'}">
{ICONS}
<link rel="preload" href="/fonts/figtree-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="/fonts/bricolage-grotesque-latin-800-normal.woff2" as="font" type="font/woff2" crossorigin>
<style>{FONT_CSS}{CSS}</style>
{ld}{f'<script src="/assets/live.js?v={JS_VERSION}" defer></script>' if script else ""}{seen}
</head>
<body>
<a class="skip" href="#content">{skip}</a>
<header class="top{long}{'' if search else ' onesearch'}"><div class="wrap">
<a class="brand" href="{P(lang, '/')}"><img src="{SITE}img/icon-96.png?v=2" width="30" height="30" alt="">Fragrance Notes</a>
{nav}
{search_form(lang, "hsearch", P(lang, "/database/search"))}
<div class="hside">{menu}
<a class="btn small" href="{STORE}">{t["getExt"]}</a></div>
</div></header>
<main class="wrap" id="content" tabindex="-1">
{body}
</main>
<footer><div class="wrap">
<p>{t["footData"]}</p>
<p>{t["footNot"]}</p>
{foot}
<p><a href="{P(lang, '/database')}">{t["theDb"]}</a> · <a href="{P(lang, '/notes')}">{t["allNotes"]}</a> · <a href="{P(lang, '/brands')}">{HOME[lang]["allBrands"]}</a> · <a href="/extension">{HOME[lang]["navExt"]}</a> · <a href="{SITE}privacy">{t["privacy"]}</a> · <a href="https://github.com/Tygovanschie/fragrance-notes">{t["source"]}</a></p>
</div></footer>
</body>
</html>"""


# The header is the same everywhere: logo + name on one line, menu, search, language, button. The search shrinks
# first and moves to its own row before anything else has to wrap. site/style.css copies these rules.
CSS += """
.top .wrap{gap:14px}.brand,.top .btn.small,.langsel summary{white-space:nowrap;flex:none}
.top .hside{display:flex;align-items:center;gap:14px}
.vh:where(:not(:focus-within,:active)){position:absolute!important;clip-path:inset(50%)!important;overflow:hidden!important;width:1px!important;height:1px!important;margin:-1px!important;padding:0!important;border:0!important;white-space:nowrap!important}
.skip{position:fixed;top:8px;inset-inline-start:8px;z-index:100;padding:10px 16px;border-radius:999px;background:var(--plum);color:var(--white);font-weight:600;text-decoration:none;transform:translateY(-200%)}
.skip:focus-visible{transform:none}main:focus{outline:none}
.hsearch:focus-within,.listsearch:focus-within{border-color:var(--plum)}
:root{color-scheme:light}
@media (min-width:701px){.top .mainnav{flex:none}}.hsearch{min-width:170px;max-width:360px}
@media (max-width:1180px){.top .wrap{flex-wrap:wrap}.hsearch{order:3;flex-basis:100%;max-width:none}}
@media (min-width:1181px){.top .wrap{gap:10px}.top .mainnav a{padding:10px 11px;font-size:.9375rem}.top .hside{gap:8px}}
.top.long .wrap{flex-wrap:wrap}.top.long .hsearch{order:3;flex-basis:100%;max-width:none}
@media (max-width:700px){.top .mainnav{margin:0;gap:0;justify-content:space-between}.mainnav a{padding:9px 8px;font-size:.9375rem}.mainnav a[href="/extension"]{display:none}.mainnav a[aria-current]{scroll-initial-target:nearest}}
/* Tablets: logo and buttons on the first row, menu and search on the second (a long menu puts the search on a third) */
@media (min-width:701px) and (max-width:1180px){.top .wrap{display:grid;grid-template-columns:auto minmax(0,1fr)}.brand{grid-area:1/1;justify-self:start}
.top .hside{grid-area:1/1/2/-1;justify-self:end}.top .mainnav{grid-area:2/1}.top .hsearch{grid-area:2/2;min-width:0}
.top.long .mainnav{grid-area:2/1/3/-1}.top.long .hsearch{grid-area:3/1/4/-1}}
/* A page with a search field of its own doesn't spend a header row on a second one */
@media (max-width:1180px){.top.onesearch .hsearch{display:none}}.top.long.onesearch .hsearch{display:none}
"""

# The compare page (/compare) and its button on perfume pages.
CSS += """
.hacts{margin:14px 0 0}.btn.ghost{background:var(--white);color:var(--plum);box-shadow:inset 0 0 0 1.5px var(--mauve);padding:10px 18px;font-size:.9375rem}
.btn.ghost:hover{color:var(--plum-deep);box-shadow:inset 0 0 0 2px var(--plum)}
.cshared{background:var(--white);border:1px solid var(--line);border-radius:14px;padding:12px 16px;margin:0 0 18px}
.cshared b{color:var(--plum)}
.vslinks{margin:14px 0 0;font-size:.9375rem;line-height:1.8}.vslinks a{color:var(--plum)}
.cgrid{display:grid;gap:16px;margin:0 0 24px}.cgrid.n2{grid-template-columns:repeat(2,minmax(0,1fr))}
.ccol{position:relative;background:var(--white);border:1px solid var(--line);border-radius:22px;padding:20px 18px;min-width:0}
.mchips li>form{display:contents}
.mx{border:0;background:none;cursor:pointer;padding:0;font-family:inherit}
.mlist button{width:100%;border:0;font:inherit;text-align:start;cursor:pointer}
.chead{display:flex;flex-direction:column;gap:2px;color:var(--ink);text-decoration:none}
.chead img{width:96px;height:96px;object-fit:contain;border-radius:14px;background:var(--paper);margin-bottom:10px}
.chead .h{font-size:.875rem;color:var(--ink-soft)}.chead .n{font:700 1.25rem/1.2 var(--display)}.chead .c{font-size:.875rem;color:var(--ink-soft)}
.ccol .astrip{margin:14px 0 4px}
.ccol section{border-top:1px solid var(--line);margin-top:14px;padding-top:12px}
.ccol h3{margin:0 0 8px;font:700 .9375rem/1.2 var(--display)}.ccol h4{margin:8px 0 4px;font:600 .8125rem/1.2 var(--text);color:var(--ink-soft);text-transform:uppercase;letter-spacing:.04em}
.ccol p{margin:4px 0;font-size:.9375rem}
.ct ul,.cacc{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.ct li{padding:3px 10px;border-radius:999px;background:var(--paper);font-size:.875rem}
.ct li.sh{background:var(--plum);color:var(--white);font-weight:600}
.cacc{flex-direction:column;gap:4px}.cacc li{display:flex;align-items:center;gap:8px;font-size:.9375rem}
.cacc i{width:12px;height:12px;border-radius:4px;background:var(--c)}.cacc small{color:var(--ink-soft)}
.cscore b{font:700 1.375rem/1 var(--display);color:var(--plum)}
/* /compare picks like /match (picker), in two wide slots; with one chosen, the second column is an empty place
   that opens the picker */
.mpicks{scroll-margin-top:16px}
.cnext{display:flex;align-items:flex-start;justify-content:center;gap:10px;min-height:220px;padding-top:64px;line-height:34px;border:1.5px dashed var(--mauve);
background:repeating-linear-gradient(135deg,transparent 0 8px,rgba(126,47,99,.04) 8px 16px);color:var(--plum);text-decoration:none;font:650 1rem/1.2 var(--display)}
.cnext b{display:inline-grid;place-items:center;width:34px;height:34px;border-radius:999px;background:var(--plum);color:var(--white);font-size:1.3rem;line-height:1}
.cnext:hover{border-style:solid;border-color:var(--plum);background:var(--white);color:var(--plum-deep)}
/* The match calculator (/match): five slots for favourites, the blended profile, results with a match bar. */
.mpicks h2 small{font:600 .95rem/1 var(--text);color:var(--ink-soft);margin-inline-start:6px}
.mslot{z-index:5}.mpick{height:100%}
.mpick summary{list-style:none;cursor:pointer;height:100%;min-height:64px;box-sizing:border-box;display:flex;align-items:center;justify-content:center;gap:8px;padding:8px;
border:1.5px dashed var(--mauve);border-radius:16px;background:var(--white);color:var(--plum);font:650 .9rem/1.2 var(--display);text-align:center}
.mpick summary::-webkit-details-marker{display:none}.mpick summary b{font-size:1.3rem;line-height:1}
.mpick summary:hover{border-style:solid;background:var(--paper)}.mpick summary:focus-visible{outline:2px solid var(--plum);outline-offset:2px}
.mpick[open] summary{display:none}
.mfind{margin:0;height:100%;min-height:64px;box-sizing:border-box;max-width:none;border-radius:16px;border-color:var(--plum);padding:4px 6px;padding-inline-start:14px}
.mfind input{font-size:.95rem}.mfind button{width:34px;height:34px;flex:none}
#mhits{position:absolute;top:calc(100% + 6px);inset-inline-start:0;width:max(100%,340px);max-width:calc(100vw - 32px);max-height:min(60vh,430px);overflow:auto;
box-sizing:border-box;padding:6px;background:var(--white);border:1px solid var(--line);border-radius:16px;box-shadow:0 14px 36px rgba(43,20,38,.18);animation:mdrop .16s ease-out}
#mhits .muted{margin:10px 12px}.mlh{margin:8px 12px 4px;font:600 .75rem/1.2 var(--text);color:var(--ink-soft)}
.mlist{list-style:none;margin:0;padding:0}
.mlist button{background:none;display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:10px;color:var(--ink);text-decoration:none;font:650 .9rem/1.25 var(--display)}
.mlist button:hover,.mlist button:focus-visible{background:var(--paper);outline:none}
.mlist img,.mlist .ph{width:36px;height:36px;flex:none;border-radius:8px;object-fit:cover}
.mlist span{flex:1;min-width:0}.mlist small{display:block;font:500 .75rem/1.3 var(--text);color:var(--ink-soft)}
.mlist b{color:var(--plum);font-size:1.2rem;line-height:1;padding:0 4px}
.mopen{width:100%;height:100%;border:0;background:none;color:transparent;font-size:1.4rem;cursor:pointer;border-radius:16px}
.mopen:hover{color:var(--mauve)}
@keyframes mdrop{from{opacity:0;transform:translateY(-4px)}to{opacity:1;transform:none}}
@media (max-width:760px){.mslot{grid-column:1/-1}#mhits{width:100%}}
@media (prefers-reduced-motion:reduce){#mhits{animation:none}}
.mchips{list-style:none;margin:0 0 18px;padding:0;display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px}
.mchips li{position:relative;min-height:64px}
.mchip{display:flex;align-items:center;gap:10px;height:100%;padding:10px;padding-inline-end:36px;background:var(--white);border:1.5px solid var(--plum);border-radius:16px;color:var(--ink);text-decoration:none;font:650 .9rem/1.25 var(--display);animation:mpop .35s ease-out both}
.mchip img,.mchip .ph{width:40px;height:40px;flex:none;border-radius:10px;object-fit:cover}
.mchip span{min-width:0;overflow:hidden;text-overflow:ellipsis}.mchip small{display:block;font:500 .75rem/1.3 var(--text);color:var(--ink-soft)}
.mx{position:absolute;top:2px;inset-inline-end:2px;width:32px;height:32px;display:grid;place-items:center;border-radius:50%;color:var(--ink-soft);font-size:1.25rem;line-height:1}.mx:hover{color:var(--plum)}
.mempty{border:1.5px dashed var(--line);border-radius:16px;background:repeating-linear-gradient(135deg,transparent 0 8px,rgba(126,47,99,.04) 8px 16px)}
@keyframes mpop{from{transform:scale(.94);opacity:0}to{transform:none;opacity:1}}
.mprofile{margin:34px 0;padding:22px 24px;background:var(--white);border:1px solid var(--line);border-radius:20px}
.mprofile h2{margin-top:0}
.macc{display:flex;flex-direction:row;flex-wrap:wrap;gap:6px 18px;margin:12px 0 0;padding:0;list-style:none}
.mnotes{list-style:none;margin:16px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:8px}
.mnotes a{display:block;padding:6px 12px;border-radius:999px;background:var(--paper);color:var(--plum-deep);text-decoration:none;font-weight:600;font-size:.9rem}.mnotes a:hover{background:var(--plum);color:var(--white)}
.mresults{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:16px}
.mres{display:flex;flex-direction:column;gap:8px}.mres .pcard{flex:1}
.mwhy{margin:0;display:grid;grid-template-columns:auto 1fr;align-items:center;gap:4px 10px;font-size:.85rem;color:var(--ink-soft)}
.mwhy b{font:750 1.05rem/1 var(--display);color:var(--plum);font-variant-numeric:tabular-nums}
.mbar{height:6px;border-radius:999px;background:var(--paper);overflow:hidden}.mbar i{display:block;height:100%;background:var(--plum);border-radius:inherit}
.mwhy span:not(.mbar){grid-column:1/-1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.mwhy .msh{color:var(--plum-deep)}
.mchips.n2{grid-template-columns:repeat(2,minmax(0,1fr))}
@media (max-width:760px){.mchips{grid-template-columns:repeat(2,minmax(0,1fr))}.mempty{display:none}.mchips.n2{grid-template-columns:minmax(0,1fr)}}
@media (prefers-reduced-motion:reduce){.mchip{animation:none}}
"""

CSS += """
/* The lighter look (Tygo picked "D in plum", 2026-12-01): a white page with a faint plum glow at the top, smaller
   roundings, photos in a thin frame, chips with soft corners, labels in sentence case. Later rules win. */
:root{--line:#e8dce5;--frame:#fbf8fa}
/* Tygo, 2026-12-01: the white page was too white; back to the soft plum-grey page, with white blocks on it */
body{background:var(--paper)}
.top{background:var(--white);border-bottom:1px solid var(--line);margin-bottom:24px}.mainnav a:hover{background:var(--paper)}
.card,.pcard,.door,.steps li,.stats{border-radius:16px;border-color:var(--line)}.card+.card{margin-top:22px}
/* the top of a perfume page as one soft block, the photo on the right in a thin frame (mockup D) */
.head{grid-template-columns:minmax(0,1fr) 280px;gap:40px;background:linear-gradient(180deg,#fbf6f9 0,var(--white) 100%);border:1px solid var(--line);border-radius:16px;padding:30px 32px;margin-bottom:24px;align-items:center}
/* Discontinued (lifecycle.py): a quiet stamp on cards, a short note on the perfume page. */
.pcard .disc{margin-inline-end:6px;padding:1px 7px;border:1px solid var(--mauve);border-radius:999px;color:var(--plum-deep);font:600 .75rem/1.3 var(--text)}
.discnote{margin:0 0 16px;padding:10px 14px;border-inline-start:3px solid var(--plum);background:var(--paper);border-start-end-radius:10px;border-end-end-radius:10px;color:var(--ink-soft);font-size:.95rem;line-height:1.45}
.discnote b{color:var(--plum-deep);margin-inline-end:4px}
.head h1{margin-bottom:16px}.head .tags{margin-bottom:16px}.head .hacts{margin:16px 0 0}
.photo .frame,.notephoto .frame{display:block;background:var(--white);padding:12px;border-radius:18px;box-shadow:0 0 0 1px var(--line),0 16px 36px -24px rgba(74,26,59,.45)}
.photo img{width:100%;height:auto;aspect-ratio:1;object-fit:cover;border:0;border-radius:10px;padding:0;background:var(--paper);box-shadow:none}
.photo figcaption{margin:8px 4px 0}
.notephoto img{border-radius:10px;height:auto}.notephoto figcaption{margin:8px 4px 0}
.lowbox{display:flex;justify-content:space-between;align-items:baseline;gap:16px;max-width:460px;margin:0 0 16px;padding:12px 16px;border-radius:10px;background:var(--paper);color:var(--ink);text-decoration:none;font-size:.9375rem}
.lowbox b{font:700 1.125rem/1 var(--display);color:var(--plum)}.lowbox:hover{color:var(--ink);box-shadow:inset 0 0 0 1.5px var(--mauve)}
@media (max-width:900px){.head{grid-template-columns:minmax(0,1fr) 120px;gap:18px;padding:20px 18px;align-items:start}.photo .frame,.notephoto .frame{padding:8px;border-radius:14px}}
@media (max-width:600px){.head{grid-template-columns:minmax(0,1fr);gap:16px}.head>.photo{order:-1;width:min(240px,70%);justify-self:center}.lowbox{flex-direction:column;align-items:flex-start;gap:6px}}
.tags li,.pcard li{border-radius:6px;background:var(--frame);border-color:var(--line)}
.nimg{border-radius:8px}.notegrid .nimg{border-radius:10px}.mosaic a{border-radius:14px}
.pimg{border-radius:10px;background:var(--frame);box-shadow:inset 0 0 0 1px var(--line)}
.plist img,.plist i{border-radius:8px;background:var(--frame);box-shadow:inset 0 0 0 1px var(--line)}
th,dl.facts dt,.kicker,.ccol h4{text-transform:none;letter-spacing:0}
th,dl.facts dt{font-size:.875rem;font-weight:500}.kicker{font-size:.9375rem}
/* the drawn bottle for perfumes without a photo (placeholder()) */
.ph{background:var(--frame)!important;box-shadow:inset 0 0 0 1px var(--line);text-shadow:none;overflow:hidden}
.ph svg{height:86%;width:auto;display:block}
.ph text{font-family:var(--display);font-weight:700;fill:#2b1426;text-anchor:middle}
.plist .ph text,.pimg .ph text{display:none}
.ccol{border-radius:16px}.photo .ph{border-radius:10px;box-shadow:none}.chead .ph{border-radius:10px}.plist .ph{border-radius:8px}.pimg .ph{border-radius:10px}
/* Smells similar: a row of bottles instead of a list (the mockups) */
.plist.simgrid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.plist.simgrid li{border-top:0}
.plist.simgrid a{display:flex;flex-direction:column;align-items:stretch;gap:10px;padding:0}
.plist.simgrid img,.plist.simgrid .ph{width:100%;height:auto;aspect-ratio:1;padding:8px}
.plist.simgrid .ph{padding:0;display:grid;place-items:center}.plist.simgrid .ph text{display:inline}
@media (max-width:560px){.plist.simgrid{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}}
/* Perfume page refresh (2026-12-03): the notes block first, with the main accords at its top; the layers on a rail
   from light (top notes, gone first) to deep plum (base notes, stay longest); prices before the rest; the vote form
   folded behind a button; the side column stays in view while scrolling. */
@media (min-width:901px){.grid>aside{position:sticky;top:20px}}
.scentacc{margin:2px 0 22px;padding-bottom:22px;border-bottom:1px solid var(--line)}
.scentacc h3{margin:0 0 2px;font:600 .9375rem/1.3 var(--text);color:var(--ink-soft)}
.scentacc .muted{margin:10px 0 0;font-size:.8125rem}
.scent>.sub{margin-bottom:6px}
.pyr .tier{position:relative;margin-inline-start:26px;border:0}
.pyr .tier+.tier{border-top:1px dashed var(--line)}
.pyr .t1{--dot:#e2bcd5;--next:#a4568a}.pyr .t2{--dot:#a4568a;--next:#4a1a3b}.pyr .t3{--dot:#4a1a3b;--next:#4a1a3b}
.pyr .tier:not(:last-child)::before{content:"";position:absolute;inset-inline-start:-19px;top:32px;bottom:-32px;width:2px;border-radius:2px;background:linear-gradient(var(--dot),var(--next))}
.pyr .tier h3{position:relative}
.pyr .tier h3::before{content:"";position:absolute;z-index:1;inset-inline-start:-25px;top:3px;width:14px;height:14px;border-radius:50%;background:var(--dot);box-shadow:0 0 0 4px var(--white)}
.pyr .tiles{grid-template-columns:repeat(auto-fill,minmax(100px,1fr));gap:18px 12px}
.pyr .nimg{width:88px;height:88px;font-size:1.875rem}
@media (max-width:560px){.pyr .tiles{grid-template-columns:repeat(auto-fill,minmax(84px,1fr))}.pyr .nimg{width:76px;height:76px}}
.votefold{margin-top:18px;border-top:1px solid var(--line);padding-top:18px}
.votefold>summary{display:inline-flex;align-items:center;gap:8px;cursor:pointer;list-style:none;font:600 .9375rem/1 var(--text);color:var(--plum);border:1.5px solid var(--plum);border-radius:999px;padding:11px 20px}
.votefold>summary::-webkit-details-marker{display:none}.votefold>summary::before{content:"★";font-size:1rem}
.votefold>summary:hover,.votefold[open]>summary{background:var(--plum);color:var(--white)}
.votefold form.vote{border-top:0;margin-top:6px;padding-top:0}
.brandabout{max-width:40em;margin:0 0 10px}.brandabout p{margin:0;font-size:1.1875rem;line-height:1.55;color:var(--ink)}
.brandabout .src{margin-top:6px;font-size:.8125rem;color:var(--ink-soft)}
/* Home page in the perfume page's style (2026-12-04): the hero shows a real perfume's notes on the layer rail, the
   four parts of the site in one card, notes to explore by the layer they usually sit in */
.specimen{display:block;background:var(--white);border:1px solid var(--line);border-radius:16px;padding:24px 24px 18px;color:var(--ink);text-decoration:none;box-shadow:0 30px 60px -40px rgba(74,26,59,.45)}
.specimen:hover{border-color:var(--mauve)}
.specimen .house{margin:0;font:600 .875rem/1.2 var(--text);color:var(--plum)}
.specimen h2{margin:2px 0 14px;font:750 1.75rem/1.05 var(--display);letter-spacing:-.01em}
.specimen .astrip{margin-bottom:16px;height:14px;border-radius:7px}
.specimen .pyr .tier{grid-template-columns:96px 1fr;padding:12px 0;gap:10px}
.specimen .pyr .tier:not(:last-child)::before{top:26px;bottom:-26px}
.specimen .tiles{display:flex;flex-wrap:wrap;gap:8px 12px;margin:0;padding:0;list-style:none}
.specimen .tiles li{display:flex;align-items:center;gap:8px;font-size:.875rem}
.specimen .nimg{width:36px;height:36px;border-radius:8px;font-size:1rem}
.specimen .foot{display:flex;justify-content:space-between;gap:12px;margin:12px 0 0;padding-top:12px;border-top:1px solid var(--line);font-size:.875rem;color:var(--ink-soft)}
.specimen .foot b{color:var(--plum);font-weight:600}
.homehero .specimen{animation:specin .5s ease both .1s}.specimen .tier{animation:specin .45s ease both}
.specimen .t1{animation-delay:.25s}.specimen .t2{animation-delay:.4s}.specimen .t3{animation-delay:.55s}
@keyframes specin{from{opacity:0;transform:translateY(8px)}}
@media (prefers-reduced-motion:reduce){.homehero .specimen,.specimen .tier{animation:none}}
.parts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:0;padding:6px;list-style:none;background:var(--white);border:1px solid var(--line);border-radius:16px}
.parts li+li{border-inline-start:1px solid var(--line)}
.parts a{display:flex;flex-direction:column;gap:4px;height:100%;padding:16px 18px;border-radius:12px;color:var(--ink);text-decoration:none}
.parts a:hover{background:var(--paper)}
.parts b{font:750 1.25rem/1.1 var(--display)}.parts .dn{font:600 .875rem/1.2 var(--text);color:var(--plum)}
.parts .dd{margin-top:2px;color:var(--ink-soft);font-size:.875rem;line-height:1.45}
/* Live numbers under the strip (pulse()): what happened lately, not totals; the dot breathes like a live sign. */
.pulse{display:flex;flex-wrap:wrap;align-items:center;gap:6px 22px;margin:14px 6px 0;color:var(--ink-soft);font-size:.875rem;line-height:1.4}
.pulse b{font-weight:700;color:var(--plum);font-variant-numeric:tabular-nums}
.pulse .live{width:8px;height:8px;border-radius:50%;background:var(--plum);margin-inline-end:-12px;animation:breathe 2.4s ease-in-out infinite}
@keyframes breathe{0%,100%{box-shadow:0 0 0 0 rgba(126,47,99,.35)}50%{box-shadow:0 0 0 5px rgba(126,47,99,0)}}
@media (prefers-reduced-motion:reduce){.pulse .live{animation:none}}
.layers{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px}
.layers>div{position:relative;padding-inline-start:26px}
.layers>div::before{content:"";position:absolute;inset-inline-start:5px;top:22px;bottom:4px;width:2px;border-radius:2px;background:linear-gradient(var(--dot),transparent)}
.layers h3{position:relative;margin:0 0 10px;font:700 1.0625rem/1.2 var(--display)}
.layers h3::before{content:"";position:absolute;inset-inline-start:-26px;top:3px;width:12px;height:12px;border-radius:50%;background:var(--dot)}
.layers h3 small{display:block;font:400 .8125rem/1.3 var(--text);color:var(--ink-soft);margin-top:2px}
.layers ul{margin:0;padding:0;list-style:none}
.layers a{display:grid;grid-template-columns:44px 1fr auto;align-items:center;gap:12px;padding:7px 0;color:var(--ink);text-decoration:none;border-top:1px solid var(--line)}
.layers li:first-child a{border-top:0}
.layers a:hover{color:var(--plum)}.layers .nimg{width:44px;height:44px;font-size:1.125rem}
.layers small{color:var(--ink-soft);font-size:.8125rem}
@media (max-width:900px){.parts{grid-template-columns:1fr 1fr}.parts li:nth-child(3){border-inline-start:0}.parts li:nth-child(n+3){border-top:1px solid var(--line)}.layers{grid-template-columns:1fr}}
@media (max-width:560px){.parts{grid-template-columns:1fr}.parts li+li{border-inline-start:0;border-top:1px solid var(--line)}.specimen{padding:18px 16px 14px}.specimen .pyr .tier{grid-template-columns:1fr}}
/* Note pages (2026-12-04): the perfumes in two columns, the rest behind "Show all"; the layer dots in the rail's
   colours, also on the "where it sits" blocks */
.l1{--dot:#e2bcd5}.l2{--dot:#a4568a}.l3{--dot:#4a1a3b}
.plist.notelist{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:28px}
.plist.notelist li:nth-child(2){border-top:0}
.notelist a{grid-template-columns:56px 1fr 12px}
.ldot{width:12px;height:12px;border-radius:50%;background:var(--dot);align-self:center}
.morelist{margin-top:6px;border-top:1px solid var(--line);padding-top:16px}
.morelist>summary{display:inline-flex;cursor:pointer;list-style:none;font:600 .9375rem/1 var(--text);color:var(--plum);border:1.5px solid var(--plum);border-radius:999px;padding:11px 20px}
.morelist>summary::-webkit-details-marker{display:none}.morelist>summary:hover{background:var(--plum);color:var(--white)}
.morelist[open]>summary{display:none}.morelist .notelist li:nth-child(-n+2){border-top:1px solid var(--line)}
.where div{position:relative;padding-inline-start:34px}.where div::before{content:"";position:absolute;inset-inline-start:14px;top:16px;width:11px;height:11px;border-radius:50%;background:var(--dot)}
.where div.on::before{box-shadow:0 0 0 2px var(--white)}
.where{grid-template-columns:minmax(0,1fr);gap:6px}.where div{display:flex;justify-content:space-between;align-items:baseline;gap:12px;padding-top:10px;padding-bottom:10px}.where div::before{top:50%;margin-top:-5.5px}.where b{display:inline}
@media (max-width:700px){.plist.notelist{grid-template-columns:minmax(0,1fr)}.plist.notelist li:nth-child(2){border-top:1px solid var(--line)}}
/* 2026-12-24, after a look at every page. Room under a heading unless its own small line follows. */
.card>h2,.mpicks h2,.mprofile h2,.mstarth,#mres-h{margin-bottom:14px}.card>h2:has(+.sub){margin-bottom:6px}
/* The perfume page's side column also holds what smells similar and the other versions: too tall to stay in view */
.grid>aside{min-width:0}@media (min-width:901px){.grid>aside.tall{position:static}aside .plist.simgrid{grid-template-columns:repeat(2,minmax(0,1fr))}}
/* Compare: the parts of both columns line up */
.cgrid.n2{gap:0 16px;grid-template-rows:repeat(6,auto)}.cgrid.n2>.ccol{grid-row:span 6}.cgrid.n2>.ccol:not(.cnext){display:grid;grid-template-rows:subgrid}
@media (max-width:760px){.cgrid.n2{column-gap:8px}.ccol{padding:14px 12px}.chead img,.chead .ph{width:80px;height:80px}.chead .n{font-size:1.0625rem;overflow-wrap:anywhere}.ct li{font-size:.8125rem;padding:3px 8px}.cnext{padding-inline:8px}}
/* Letters that jump down a long list (/notes, /brands) */
.az{position:sticky;top:0;z-index:6;display:flex;gap:2px;overflow-x:auto;margin:0 0 14px;padding:6px 0;background:var(--paper);scrollbar-width:none}
.az a{flex:1 0 36px;height:40px;display:grid;place-items:center;border-radius:10px;font:700 1rem/1 var(--display);text-decoration:none}.az a:hover{background:var(--white)}
.letter[id]{scroll-margin-top:66px}
/* Popular perfumes to begin with, on an empty /match or /compare */
.mlist.mstart{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px;padding-bottom:40px}
.mstart button{height:100%;padding:12px 14px;background:var(--white);border:1px solid var(--line);border-radius:14px}.mstart button:hover,.mstart button:focus-visible{background:var(--white);border-color:var(--plum)}
.mstart img,.mstart .ph{width:52px;height:52px}
/* The .head rule for perfumes left a note page on a tablet a 120px text column */
@media (max-width:900px){.head.notehead{grid-template-columns:minmax(0,1fr)}}
@media (max-width:560px){.notegrid.tiles{grid-template-columns:repeat(3,minmax(0,1fr));gap:18px 8px}.notegrid .nimg{width:88px;height:88px}}
/* Phones: the results of /database start on the first screen */
@media (max-width:700px){.dbhero{padding:4px 0 0}section.part.first h2{font-size:1.375rem}.dbhero h1{font-size:1.75rem}.dbhero .lead{display:none}section.part.first{padding-top:16px}section.part.first .parthead{margin-bottom:12px}
.dbfind{margin-bottom:16px}.filters{flex-wrap:nowrap;overflow-x:auto;margin-inline:-16px;padding:0 16px 4px;scrollbar-width:none}.fsel{flex:0 0 136px}}
"""
# The fonts (site/fonts, served by Cloudflare): put in every page with the rest of the CSS, so nothing blocks the
# first paint and the browser finds the font files at once (font-display:swap shows text before they arrive).
FONT_CSS = "@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:600;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-latin-600-normal.woff2) format(\"woff2\");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:600;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-latin-ext-600-normal.woff2) format(\"woff2\");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:600;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-vietnamese-600-normal.woff2) format(\"woff2\");unicode-range:U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:700;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-latin-700-normal.woff2) format(\"woff2\");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:700;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-latin-ext-700-normal.woff2) format(\"woff2\");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:700;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-vietnamese-700-normal.woff2) format(\"woff2\");unicode-range:U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:800;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-latin-800-normal.woff2) format(\"woff2\");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:800;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-latin-ext-800-normal.woff2) format(\"woff2\");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}@font-face{font-family:'Bricolage Grotesque';font-style:normal;font-weight:800;font-stretch:100%;font-display:swap;src:url(/fonts/bricolage-grotesque-vietnamese-800-normal.woff2) format(\"woff2\");unicode-range:U+0102-0103,U+0110-0111,U+0128-0129,U+0168-0169,U+01A0-01A1,U+01AF-01B0,U+0300-0301,U+0303-0304,U+0308-0309,U+0323,U+0329,U+1EA0-1EF9,U+20AB}@font-face{font-family:'Figtree';font-style:normal;font-weight:400;font-stretch:100%;font-display:swap;src:url(/fonts/figtree-latin-400-normal.woff2) format(\"woff2\");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}@font-face{font-family:'Figtree';font-style:normal;font-weight:400;font-stretch:100%;font-display:swap;src:url(/fonts/figtree-latin-ext-400-normal.woff2) format(\"woff2\");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}@font-face{font-family:'Figtree';font-style:normal;font-weight:500;font-stretch:100%;font-display:swap;src:url(/fonts/figtree-latin-500-normal.woff2) format(\"woff2\");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}@font-face{font-family:'Figtree';font-style:normal;font-weight:500;font-stretch:100%;font-display:swap;src:url(/fonts/figtree-latin-ext-500-normal.woff2) format(\"woff2\");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}@font-face{font-family:'Figtree';font-style:normal;font-weight:600;font-stretch:100%;font-display:swap;src:url(/fonts/figtree-latin-600-normal.woff2) format(\"woff2\");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}@font-face{font-family:'Figtree';font-style:normal;font-weight:600;font-stretch:100%;font-display:swap;src:url(/fonts/figtree-latin-ext-600-normal.woff2) format(\"woff2\");unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}"
CSS_VERSION = hashlib.sha1(CSS.encode()).hexdigest()[:8]

# The only script on the site (CSP: script-src 'self'): live search in the perfume list. While you type it asks the
# server for the same page with ?q= and lets the cards that no longer match fade out; matching cards stay where they
# are. Without it the search form still works (Enter loads /database?q=).
LIVE_JS = r"""(() => {
  const form = document.querySelector('form.dbfind');
  const box = document.getElementById('results');
  if (!form || !box || !window.fetch || !window.DOMParser) return;
  const input = form.querySelector('input[name=q]');
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  // The address the form would go to: the search words and every filter that is set.
  const query = () => {
    const u = new URL(form.getAttribute('action'), location.href);
    for (const [k, v] of new FormData(form)) { const s = String(v).trim(); if (s) u.searchParams.set(k, s); }
    return u;
  };
  let timer = 0, ctl = null, last = query().search;
  const key = a => a.getAttribute('href');
  async function run(force) {
    const url = query();
    const q = url.search;
    if (q === last && !force) return;
    last = q;
    if (ctl) ctl.abort();
    ctl = new AbortController();
    let doc;
    try {
      const r = await fetch(url, { signal: ctl.signal, headers: { Accept: 'text/html' } });
      doc = new DOMParser().parseFromString(await r.text(), 'text/html');
    } catch (err) { return; }
    const next = doc.getElementById('results');
    if (!next || q !== query().search) return;
    const cards = box.querySelector('.cards'), nextCards = next.querySelector('.cards');
    const keep = new Set([...nextCards.children].map(key));
    box.classList.add('live');   // from now on the strips stay filled (no grow animation when cards move)
    const gone = [...cards.children].filter(a => !keep.has(key(a)));
    gone.forEach(a => a.classList.add('out'));
    if (gone.length && !still) await new Promise(r => setTimeout(r, 230));
    if (q !== query().search) return;
    const have = new Map([...cards.children].map(a => [key(a), a]));
    cards.replaceChildren(...[...nextCards.children].map(a => {
      const old = have.get(key(a));
      if (old) { old.classList.remove('out'); return old; }
      if (!still) a.classList.add('in');
      return a;
    }));
    [...box.children].filter(n => n !== cards).forEach(n => n.remove());
    [...next.children].filter(n => !n.classList.contains('cards')).forEach(n => n.classList.contains('fcount') ? box.prepend(n) : box.append(n));
    history.replaceState(null, '', url.pathname + url.search);
  }
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 160); });
  form.addEventListener('change', e => { if (e.target.matches('select')) { clearTimeout(timer); run(); } });
  form.addEventListener('submit', e => { e.preventDefault(); clearTimeout(timer); run(true); });
})();
(() => {
  const pick = document.querySelector('details.mpick');
  if (pick) {
    const field = pick.querySelector('input[name=q]');
    pick.addEventListener('toggle', () => { if (pick.open) field.focus(); });
    document.querySelectorAll('.mopen, .cnext').forEach(b => b.addEventListener('click', e => { e.preventDefault(); pick.open = true; }));
    document.addEventListener('click', e => { if (pick.open && !pick.contains(e.target) && !e.target.closest('.mopen, .cnext')) pick.open = false; });
    pick.addEventListener('keydown', e => { if (e.key === 'Escape') { pick.open = false; pick.querySelector('summary').focus(); } });
  }
  const form = document.querySelector('form.mfind');
  const list = document.getElementById('mhits');
  if (!form || !list || !window.fetch || !window.DOMParser) return;
  const input = form.querySelector('input[name=q]');
  const query = () => {
    const u = new URL(form.getAttribute('action'), location.href);
    for (const [k, v] of new FormData(form)) { const s = String(v).trim(); if (s) u.searchParams.set(k, s); }
    return u;
  };
  let timer = 0, ctl = null, last = query().search;
  async function run(force) {
    const url = query();
    if (url.search === last && !force) return;
    last = url.search;
    if (ctl) ctl.abort();
    ctl = new AbortController();
    let doc;
    try {
      const r = await fetch(url, { signal: ctl.signal, headers: { Accept: 'text/html' } });
      doc = new DOMParser().parseFromString(await r.text(), 'text/html');
    } catch (err) { return; }
    const next = doc.getElementById('mhits');
    if (!next || url.search !== query().search) return;
    list.replaceChildren(...next.childNodes);
    history.replaceState(null, '', url.pathname + url.search);
  }
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 180); });
  form.addEventListener('submit', e => { e.preventDefault(); clearTimeout(timer); run(true); });
})();
"""
JS_VERSION = hashlib.sha1(LIVE_JS.encode()).hexdigest()[:8]


def back(lang, path="/database", text=None):
    """The way up: to all perfumes, or to the list the page belongs to (path and its name)."""
    label = f'{"→" if lang in RTL else "←"} {text}' if text else T[lang]["back"]
    return f'<a class="back" href="{P(lang, path)}">{label}</a>'


def img_tag(con, p, cls="", size=400):
    ph = photo(con, p)
    if not ph:
        return ""
    return f'<img{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} src="{e(photo_src(f"/photo/{ph[0]}", size))}" alt="" width="{size}" height="{size}" loading="lazy">'


_ph_ids = itertools.count()


def _label_lines(name):
    """The perfume's name on the bottle label: one line, or two split at the word nearest the middle."""
    words = name.split()
    if len(name) <= 11 or len(words) == 1:
        return [name[:22]]
    best = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
    return [" ".join(words[:best])[:22], " ".join(words[best:])[:22]]


def placeholder(p):
    """Where a perfume has no photo: a drawn bottle in its own accord colours with its name on the label, so every
    layout keeps the shape it has with a photo (cards, the perfume page, lists, the compare columns). The label text
    is hidden where the bottle is too small to read it (CSS .ph text)."""
    cols = [accords.COLOURS[a][0] for a, _ in shares(accords.main_accords(p))[:3]] or ["#c58bb0", "#7e2f63"]
    cols = cols * 2 if len(cols) == 1 else cols
    gid = f"phg{next(_ph_ids)}"
    stops = "".join(f'<stop offset="{i / (len(cols) - 1):.2f}" stop-color="{c}"/>' for i, c in enumerate(cols))
    lines = _label_lines(p["name"])
    size = min(11.5, 58 / (0.56 * max(len(x) for x in lines)))   # fits the 64-wide label
    y0 = 104 - (len(lines) - 1) * size * 0.6
    text = "".join(f'<text x="50" y="{y0 + i * size * 1.15:.1f}" font-size="{size:.1f}">{e(x)}</text>' for i, x in enumerate(lines))
    return (f'<span class="ph" aria-hidden="true"><svg viewBox="0 0 100 150" focusable="false">'
            f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="1">{stops}</linearGradient></defs>'
            f'<rect x="39" y="8" width="22" height="20" rx="4" fill="#2b1426"/><rect x="33" y="27" width="34" height="9" rx="2" fill="#4a1a3b"/>'
            f'<rect x="14" y="36" width="72" height="106" rx="12" fill="url(#{gid})"/>'
            f'<rect x="14" y="36" width="72" height="106" rx="12" fill="#fff" opacity=".18"/>'
            f'<rect x="18" y="{y0 - size - 6:.1f}" width="64" height="{len(lines) * size * 1.15 + 12:.1f}" rx="3" fill="#fff" opacity=".92"/>'
            f'{text}</svg></span>')


def pic(con, p, size):
    """The perfume's photo, or its placeholder."""
    return img_tag(con, p, "", size) or placeholder(p)


# The country menu on the price card (regions.py): (summary word, eurozone, "no prices for X yet", "fallback to the
# eurozone" note).
REGION_T = {
    "en": ("Prices for", "Eurozone", "No prices for {where} yet. Prices are known for:", "No shop in {where} yet: prices from other eurozone shops."),
    "nl": ("Prijzen voor", "Eurozone", "Nog geen prijzen voor {where}. Wel bekend voor:", "Nog geen winkel in {where}: prijzen van andere winkels in de eurozone."),
    "de": ("Preise für", "Eurozone", "Noch keine Preise für {where}. Bekannt für:", "Noch kein Shop in {where}: Preise anderer Shops in der Eurozone."),
    "fr": ("Prix pour", "Zone euro", "Pas encore de prix pour {where}. Prix connus pour :", "Pas encore de boutique en {where} : prix d’autres boutiques de la zone euro."),
    "es": ("Precios para", "Eurozona", "Aún no hay precios para {where}. Hay precios para:", "Aún no hay tiendas en {where}: precios de otras tiendas de la eurozona."),
    "it": ("Prezzi per", "Eurozona", "Ancora nessun prezzo per {where}. Prezzi noti per:", "Ancora nessun negozio in {where}: prezzi di altri negozi dell’eurozona."),
    "pt": ("Preços para", "Zona euro", "Ainda não há preços para {where}. Há preços para:", "Ainda não há lojas em {where}: preços de outras lojas da zona euro."),
    "pl": ("Ceny dla", "Strefa euro", "Brak jeszcze cen dla {where}. Ceny są znane dla:", "Brak jeszcze sklepu w {where}: ceny z innych sklepów strefy euro."),
}


def region_name(code, lang):
    return REGION_T[lang][1] if code == regions.ZONE else code


def region_menu(info, lang, path):
    """Buttons for the same page with the prices of another country (or the whole eurozone): no script needed. A form,
    not links: Google crawled every perfume page once per country (?region=, 1,235 "alternative pages" in Search
    Console on 2026-12-05), each a Worker request (see the crawl-safety rule in CLAUDE.md)."""
    avail = info.get("available") or {}
    if not avail:
        return ""
    opts = sorted(avail) + ([regions.ZONE] if sum(1 for c in avail.values() if c == "EUR") >= 2 else [])
    now = regions.ZONE if info.get("kind") == "zone" else (info["shown"][0] if len(info.get("shown") or []) == 1 else None)
    label = region_name(now, lang) if now else REGION_T[lang][0]
    return (f'<details class="langsel regsel"><summary aria-label="{REGION_T[lang][0]}">{label}</summary>'
            f'<form action="{P(lang, path)}#prices"><ul>'
            + "".join(f'<li><button name="region" value="{c}"{" aria-current=" + chr(34) + "true" + chr(34) if c == now else ""}>'
                      f'{region_name(c, lang)}</button></li>' for c in opts) + "</ul></form></details>")


def best_prices(stats):
    """[(ml, lowest, shop, high, n_shops, lows)] from app.stats output."""
    out = []
    for s in (stats or {}).get("sizes", []):
        lows = s.get("lows") or {}
        if not lows:
            continue
        shop, low = min(lows.items(), key=lambda kv: kv[1])
        out.append((s["ml"], low, shop, max(lows.values()), len(lows), lows))
    return out


def chart(points, cur, lang):
    """An inline SVG line of the lowest price per day (no script); None with fewer than three days (two dots only
    draw a slope that says little) or when the price never changed. Spaced by date; a price holds until the next one, so the line has steps."""
    lo, hi = min((v for _, v in points), default=0), max((v for _, v in points), default=0)
    if len(points) < 3 or lo == hi:
        return None
    w, h, pad = 600, 140, 8
    span = hi - lo
    days = [date.fromisoformat(d).toordinal() for d, _ in points]
    xs = [pad + (d - days[0]) * (w - 2 * pad) / (days[-1] - days[0]) for d in days]
    ys = [pad + (h - 2 * pad) * (1 - (v - lo) / span) for _, v in points]
    line = " ".join(f"{x:.1f},{y:.1f}" for i, (x, y) in enumerate(zip(xs, ys))
                    for x, y in ([(x, ys[i - 1]), (x, y)] if i and ys[i - 1] != y else [(x, y)]))
    area = f"{xs[0]:.1f},{h} {line} {xs[-1]:.1f},{h}"
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="#7e2f63"/>' for x, y in zip(xs, ys)) if len(points) <= 31 else ""
    label = T[lang]["chartLabel"].format(low=money(lo, cur, lang), high=money(hi, cur, lang))
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{e(label)}" preserveAspectRatio="none">'
            f'<polygon points="{area}" fill="#c58bb0" fill-opacity=".18"/>'
            f'<polyline points="{line}" fill="none" stroke="#7e2f63" stroke-width="2.5" stroke-linejoin="round"/>{dots}</svg>'
            f'<div class="axis"><span>{e(day(points[0][0], lang))}</span><span>{e(label)}</span><span>{e(day(points[-1][0], lang))}</span></div>')


# ---------- votes (votes.py) ----------

def vote_results(s, t):
    """The result bars per question; only from votes.MIN_VOTERS voters."""
    if s["voters"] < votes.MIN_VOTERS:
        return f'<p class="sub">{t["votesSoFar"](s["voters"]) if s["voters"] else t["votesNone"]}</p>'
    out = []
    r = s["rating"]
    # One line with the stars and how many votes in total; then the four questions in a compact 2 x 2 grid, each
    # answer with its number of votes.
    if r["n"]:
        full = round(r["avg"])
        stars = "★" * full + "☆" * (5 - full)
        out.append(f'<p class="score"><span class="big">{r["avg"]:.1f}</span> <span class="st" aria-hidden="true">{stars}</span>'
                   f' <span class="muted">{t["votedBy"](s["voters"])}</span></p>')
    else:
        out.append(f'<p class="score"><span class="muted">{t["votedBy"](s["voters"])}</span></p>')
    # The questions below each other; each one a row of its 5 answers from left (least) to right (most), the same
    # order as the voting form, with a column showing how many people chose it.
    blocks = []
    for f, labels in t["scale"].items():
        x = s[f]
        if not x["n"]:
            continue
        top = max(x["dist"]) or 1
        cells = "".join(
            f'<div class="vcell{" best" if c == top else ""}"><span class="vcol" aria-hidden="true"><i style="--h:{c / top * 100:.0f}%"></i></span>'
            f'<b>{c}</b><span class="l" title="{e(lab)}">{e(lab.split(" (")[0])}</span></div>' for lab, c in zip(labels, x["dist"]))
        blocks.append(f'<div class="vq"><h3>{t["r"][f]}</h3><div class="vrow">{cells}</div></div>')
    if blocks:
        out.append(f'<div class="vlist">{"".join(blocks)}</div>')
    return "".join(out)


def vote_section(con, p, lang, state=None, voter=None, fold=True):
    """Results plus the form. Someone who voted before (voter = hash of their cookie code) sees their answers
    filled in and a "saved" note; the page is then never cached (app.page_get). On a perfume page (fold) the form
    sits behind a "Rate this perfume" button (a <details>, no script), open when there is a message or an earlier
    vote to show."""
    t = T[lang]
    s = votes.summary(con, p["id"])
    my = votes.mine(con, p["id"], voter) or {}
    msg = t["voteMsg"].get(state or "")
    note = f'<p class="vmsg{" ok" if state == "thanks" else ""}" role="status">{e(msg)}</p>' if msg and not (my and state == "thanks") else ""
    if my:
        note = f'<p class="vmsg ok" role="status">✓ {e(t["voteSaved"])}</p>' + note
    on = lambda f, i: " checked" if my.get(f) == i else ""
    stars = "".join(f'<input class="sr" type="radio" name="rating" id="r{i}" value="{i}"{on("rating", i)}><label for="r{i}" title="{e(t["star"](i))}">'
                    f'<span class="sr-t">{e(t["star"](i))}</span></label>' for i in range(5, 0, -1))
    scales = "".join(
        f'<fieldset class="scale"><legend>{t["r"][f]}</legend><div class="opts">'
        + "".join(f'<input class="sr" type="radio" name="{f}" id="{f}{i}" value="{i}"{on(f, i)}><label for="{f}{i}">{e(lab)}</label>'
                  for i, lab in enumerate(labels, 1))
        + "</div></fieldset>" for f, labels in t["scale"].items())
    form = f"""<form class="vote{' voted' if my else ''}" method="post" action="{P(lang, f'/perfume/{p["id"]}/vote')}">
<h3>{t["yourVoteH"]}</h3>{note}<p class="sub">{t["voteChange"] if my else t["voteIntro"]}</p>
<fieldset class="stars"><legend>{t["q"]["rating"]}</legend><div class="opts">{stars}</div></fieldset>
<div class="qgrid">{scales}</div>
<button class="btn" type="submit">{t["update"] if my else t["send"]}</button>
<p class="muted">{t["voteNote"]}</p></form>"""
    if fold:
        form = f'<details class="votefold"{" open" if my or msg else ""}><summary>{e(t["rateOpen"])}</summary>{form}</details>'
    return f'<section class="card" id="vote" aria-labelledby="vote-h"><h2 id="vote-h">{t["voteH"]}</h2>{vote_results(s, t)}{form}</section>', s


def vote_target(con, pid):
    """Where a vote on this perfume goes back to: its page, or its rating page when it has no page yet; None if
    it isn't in the catalog."""
    p = index(con)["byId"].get(pid)
    if p:
        return perfume_path(p)
    con.row_factory = sqlite3.Row
    return f"/perfume/{pid}/rate" if con.execute("SELECT 1 FROM catalog WHERE id=?", (pid,)).fetchone() else None


def rate_page(con, pid, lang="en", state=None, voter=None):
    """/perfume/<id>/rate: just the voting block, for any perfume in the catalog (the extension's "Own it? Rate
    it" button opens it). Perfumes with a full page redirect there; this page itself is not indexed."""
    t = T[lang]
    idx = index(con)
    if pid in idx["byId"]:
        return perfume_path(idx["byId"][pid]) + "#vote", None
    p = catalog.perfume(con, pid)
    if not p:
        return None
    vote_html, _ = vote_section(con, p, lang, state, voter, fold=False)
    ph = photo(con, p)
    photo_html = (f'<figure class="photo"><span class="frame"><img fetchpriority="high" src="{e(photo_src(f"/photo/{ph[0]}", 400))}" alt="" width="400" height="400"></span>'
                  f'</figure>') if ph else f'<figure class="photo"><span class="frame">{placeholder(p)}</span></figure>'
    tags = [conc_name(p), t["gender"].get(p.get("gender") or "", "")]
    body = f"""{back(lang)}
<section class="head"><div>
<p class="house">{e(p["brand"])}</p><h1>{e(p["name"])}</h1>
<ul class="tags">{"".join(f"<li>{e(x)}</li>" for x in tags if x)}</ul>
<p class="trust">{t["rateLead"]}</p></div>{photo_html}</section>
<div class="grid"><div>{vote_html}</div></div>"""
    return None, frame(lang, t["rateTitle"].format(full=t["by"].format(name=p["name"], brand=p["brand"])),
                       t["voteIntro"], f"/perfume/{pid}/rate", body, noindex=True)


# ---------- /perfume/<id>-<slug> ----------

def accord_strip(acc, cls=""):
    """The colour strip of [(accord, share)]: the site's (and the extension's) way of showing a scent."""
    return (f'<div class="astrip{" " + cls if cls else ""}" aria-hidden="true">'
            + "".join(f'<i style="--w:{v};--c:{accords.COLOURS[a][0]};--i:{i}"></i>' for i, (a, v) in enumerate(acc)) + "</div>")


def shares(acc):
    """[(accord, strength 0–100)] → [(accord, whole percent)] that add up to exactly 100 (largest remainder)."""
    total = sum(v for _, v in acc)
    if not total:
        return []
    raw = [(a, v * 100 / total) for a, v in acc]
    out = [[a, int(x)] for a, x in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i][1] - int(raw[i][1]), reverse=True)[:100 - sum(v for _, v in out)]:
        out[i][1] += 1
    return [(a, v) for a, v in out]


def conc_name(p):
    return CONC.get(p.get("conc") or "", "")


def perfume_page(con, pid, prices=None, lang="en", vote=None, voter=None):
    """(path, html) for a published perfume, path without language prefix; None if it has no page."""
    t = T[lang]
    idx = index(con)
    p = idx["byId"].get(pid)
    if not p:
        return None
    path = perfume_path(p)
    linkable = idx["notes"]
    conf = len({n["key"] for tr in p["notes"].values() for n in tr if n["confirmed"]})   # a note in two layers counts once
    tags = [conc_name(p), t["gender"].get(p.get("gender") or "", "")]
    sizes = p.get("sizes") or []
    if sizes:
        tags.append(ml(sizes[0]) if len(sizes) == 1 else f"{sizes[0]:g} – {sizes[-1]:g} ml")
    ph = photo(con, p)
    photo_html = (f'<figure class="photo"><span class="frame"><img fetchpriority="high" src="{e(photo_src(f"/photo/{ph[0]}", 400))}" alt="{e(t["bottleOf"].format(name=p["name"], brand=p["brand"]))}" width="400" height="400"></span>'
                  f'</figure>') if ph else f'<figure class="photo"><span class="frame">{placeholder(p)}</span></figure>'
    full = t["by"].format(name=p["name"], brand=p["brand"])

    # The pyramid shows the confirmed notes only (2+ shops agree). Notes a single shop names often come from that
    # shop's own, different note list (Douglas: Iris and Amberwood on Stronger With You Intensely), so they go in a
    # closed list underneath, with the shop that named them.
    shown = []

    def thumb(n, name):   # the note's photo from Wikimedia Commons, else a square in its main accord's colour
        ph = notephotos.get(con, n.get("en") or "")
        if ph:
            shown.append(1)
            return (f'<span class="nimg"><img src="{e(photo_src(ph["url"], 72))}" alt="" width="72" height="72" '
                    f'loading="lazy"></span>')
        acc = accords.NOTES.get(n.get("en") or "")
        bg, fg = accords.COLOURS[max(acc, key=acc.get)] if acc else ("var(--paper)", "var(--ink-soft)")
        return f'<span class="nimg" style="--c:{bg};--f:{fg}" aria-hidden="true">{e(name[:1].upper())}</span>'

    tiers, single = [], []
    for tier, label, hint in t["tiers"]:
        chips = []
        for n in p["notes"][tier]:
            name = note_name(n["en"], lang) if n.get("en") else n["name"]
            if not n["confirmed"]:
                single.append((label, name, ", ".join(n.get("from") or [])))
                continue
            if n.get("en") in linkable:
                chips.append(f'<li><a class="tile" href="{P(lang, note_path(n["en"]))}">{thumb(n, name)}<span>{e(name)}</span></a></li>')
            else:
                chips.append(f'<li><span class="tile">{thumb(n, name)}<span>{e(name)}</span></span></li>')
        if chips:
            tiers.append(f'<div class="tier t{len(tiers) + 1}"><h3>{label}<small>{hint}</small></h3><ul class="tiles">{"".join(chips)}</ul></div>')
    single_html = (f'<details class="single"><summary>{t["singleH"].format(n=len(single))}</summary><p class="muted">{t["singleSub"]}</p><ul>'
                   + "".join(f'<li><span class="muted">{e(lab)}</span> {e(nm)}{f" <small>({e(src)})</small>" if src else ""}</li>'
                             for lab, nm, src in single) + "</ul></details>") if single else ""
    # "At least two shops agree" only where that is so for every note; else the brand's line below says who confirmed.
    agreed = all(n["shops"] >= 2 for tr in p["notes"].values() for n in tr if n["confirmed"])
    sites = sorted({n["official"] for tr in p["notes"].values() for n in tr if n.get("official")})
    official_html = (f'<p class="official">✓ {OFFICIAL[lang].format(site=e(", ".join(sites)))}</p>') if sites else ""

    price_html, offers = "", None
    low_html = ""   # the lowest price next to the name, linking to the price card
    st = prices(p["id"]) if prices else None
    rows = best_prices(st)
    if rows:
        cur = st.get("currency")
        trs = "".join(
            f'<tr><td>{ml(m)}</td><td class="num"><span class="low">{e(money(low, cur, lang))}</span></td><td>{e(shop)}</td>'
            f'<td class="num hide-sm">{e(money(low / m, cur, lang))}</td>'
            f'<td class="num hide-sm muted">{t["oneShop"] if n == 1 else e(money(low, cur, lang, 0) + " – " + money(high, cur, lang, 0))}</td></tr>'
            for m, low, shop, high, n, _ in rows)
        # Per size: the price at each shop and the price history. Without a script (the pages have none), size
        # buttons are radio inputs and CSS shows the panel of the checked one (see .sizes in CSS). It starts on the
        # size most shops sell.
        rows = rows[:MAX_SIZES]
        start = max(range(len(rows)), key=lambda i: (rows[i][4], rows[i][0] == 100, rows[i][0]))
        panels = []
        for m, _, _, _, _, lows in rows:
            top = max(lows.values())
            bars = "".join(
                f'<div class="bar{" best" if i == 0 else ""}"><span>{e(s)}</span><span class="track"><span class="fill" style="width:{v / top * 100:.0f}%"></span></span>'
                f'<span class="eur">{e(money(v, cur, lang))}</span></div>'
                for i, (s, v) in enumerate(sorted(lows.items(), key=lambda kv: kv[1])))
            hist = chart([(d, v) for d, v in (st.get("history") or {}).get(m, [])], cur, lang)
            panels.append(f'<article class="szp"><div class="bars"><h3>{t["atEachShop"].format(size=ml(m))}</h3>{bars}</div>'
                          + (f'<div class="chart"><h3>{t["chartTitle"].format(size=ml(m))}</h3>{hist}</div>' if hist else "")
                          + "</article>")
        k = f"sz{p['id']}"
        inputs = "".join(f'<input class="sr" type="radio" name="{k}" id="{k}-{i}"{" checked" if i == start else ""}>' for i in range(len(rows)))
        picker = (f'<div class="szpick" role="group" aria-label="{t["size"]}">'
                  + "".join(f'<label for="{k}-{i}">{ml(r[0])}</label>' for i, r in enumerate(rows)) + "</div>") if len(rows) > 1 else ""
        shops_n = len({s for r in rows for s in r[5]})
        info = st.get("region") or {}
        zone_note = (f'<p class="muted">{REGION_T[lang][3].format(where=region_name(info["want"], lang))}</p>'
                     if info.get("kind") == "zone" and info.get("want") not in ("", regions.ZONE) else "")
        price_html = f"""<section class="card" id="prices" aria-labelledby="price-h"><div class="parthead"><h2 id="price-h">{t["prices"]}</h2>{region_menu(info, lang, perfume_path(p))}</div>
<p class="sub">{t["pricesSub"].format(days=st.get("days", 30), shops=t["shops"](shops_n))}</p>{zone_note}
<table><thead><tr><th>{t["size"]}</th><th class="num">{t["lowest"]}</th><th>{t["at"]}</th><th class="num hide-sm">{t["perMl"]}</th><th class="num hide-sm">{t["range"]}</th></tr></thead>
<tbody>{trs}</tbody></table>
<div class="sizes">{inputs}{picker}{"".join(panels)}</div></section>"""
        cheapest = rows[start]   # the size most shops sell (a 10 ml sample is no "lowest price")
        low_html = (f'<a class="lowbox" href="#prices"><span>{t["lowest"]}: {e(cheapest[2])}, {ml(cheapest[0])}</span>'
                    f'<b>{e(money(cheapest[1], cur, lang))}</b></a>')
        offers = {"@type": "AggregateOffer", "priceCurrency": cur, "lowPrice": f"{min(r[1] for r in rows):.2f}",
                  "highPrice": f"{max(r[3] for r in rows):.2f}", "offerCount": shops_n}
    elif st and (st.get("region") or {}).get("kind") == "none" and st["region"].get("available"):
        # Prices exist, but not for the visitor's country: say so and offer the others (never show them unasked).
        info = st["region"]
        price_html = (f'<section class="card" id="prices" aria-labelledby="price-h"><div class="parthead"><h2 id="price-h">{t["prices"]}</h2>'
                      f'{region_menu(info, lang, perfume_path(p))}</div><p class="sub">'
                      f'{REGION_T[lang][2].format(where=region_name(info["want"], lang))} '
                      f'{", ".join(region_name(c, lang) for c in sorted(info["available"]))}</p></section>')

    fams = [note_name(f["key"], lang) if f["key"] in catalog.NOTE_EN else f["name"] for f in p.get("families", [])
            if f["confirmed"] or f["key"] in catalog.NOTE_EN]
    # Sites outside the extension's shop list (the "every website" setting) are counted, not named: anything can be there.
    known = listed_shops()
    srcs = ["Open Beauty Facts" if s == obf.SOURCE else s for s in p.get("shopList", []) if s == obf.SOURCE or s in known]
    unlisted = sum(1 for s in p.get("shopList", []) if s != obf.SOURCE and s not in known)
    if unlisted:
        srcs.append(t["otherSites"](unlisted))
    facts = []
    if fams:
        facts.append((t["family"], e(", ".join(fams))))
    if sizes:
        facts.append((t["sizes"], e(", ".join(f"{s:g}" for s in sizes) + " ml")))
    # Where the facts come from: a small line under the notes (it also credits Open Beauty Facts, as its licence asks).
    sources_html = f'<p class="src">{t["describedBy"]}: {e(", ".join(srcs))}</p>' if srcs else ""
    if p.get("gtins"):
        facts.append((t["barcodes"], f'<span class="codes">{"<br>".join(e(g) for g in p["gtins"][:8])}</span>'))
    q = urllib.parse.quote(f"{p['brand']} {p['name']}")
    facts.append((t["more"], t["moreFrag"].format(link=f'<a href="https://www.fragrantica.com/search/?query={q}" rel="nofollow">Fragrantica ↗</a>')))
    facts_html = "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in facts)
    vote_html, vs = vote_section(con, p, lang, vote, voter)
    acc = shares(accords.main_accords(p))
    # The main accords open the notes block (one block for "how does it smell"), above the notes as Tygo likes.
    acc_html = (f'<div class="scentacc"><h3>{t["accordsH"]}</h3>'
                + accord_strip(acc)
                + '<ul class="achips">' + "".join(f'<li><i style="--c:{accords.COLOURS[a][0]}"></i>{e(accords.name(a, lang))}<small>{v}%</small></li>' for a, v in acc) + "</ul>"
                + f'<p class="muted">{t["accordsSub"]}</p></div>') if acc else ""

    def plist_item(q, extra):
        im = pic(con, q, 56)
        return (f'<li><a href="{P(lang, perfume_path(q))}">{im}<span><b>{e(q["name"])}</b>'
                f'<small>{e(q["brand"])}</small>{"<small>" + e(extra) + "</small>" if extra else ""}</span></a></li>')
    vers = [idx["byId"][i] for i in idx.get("versions", {}).get(p["id"], []) if i in idx["byId"]]
    versions_html = (f'<section class="card" aria-labelledby="ver-h"><h2 id="ver-h">{t["versionsH"]}</h2><ul class="plist">'
                     + "".join(plist_item(q, conc_name(q) or t["perfume"]) for q in vers) + "</ul></section>") if vers else ""
    sims = [(idx["byId"][i], shared) for i, _, shared in idx.get("similar", {}).get(p["id"], []) if i in idx["byId"]]
    similar_html = (f'<section class="card" aria-labelledby="sim-h"><h2 id="sim-h">{t["similarH"]}</h2><p class="sub">{t["similarSub"]}</p><ul class="plist simgrid">'
                    + "".join(plist_item(q, (f'{t["sharesNotes"]}: ' + ", ".join(note_name(k, lang) for k in shared[:4])) if shared else "") for q, shared in sims)
                    + "</ul>" + vs_links(idx, p, [q for q, _ in sims], lang) + "</section>") if sims else ""

    disc_html = (f'<p class="discnote"><b>{e(DISC.get(lang, DISC["en"])[0])}</b> {e(DISC.get(lang, DISC["en"])[1])}</p>'
                 if lifecycle.status_of(con, p["id"]) == "discontinued" else "")
    body = f"""{back(lang)}
<section class="head"><div>
<p class="house"><a href="{P(lang, brand_path(p['brand']))}" style="color:inherit;text-decoration:none">{e(p["brand"])}</a></p>
<h1>{e(p["name"])}</h1>
<ul class="tags">{"".join(f"<li>{e(x)}</li>" for x in tags if x)}</ul>
{disc_html}{low_html}<p class="trust"><span>{t["trustShops"](p["shops"])}</span><span>{t["trustNotes"](conf)}</span><span>{t["lastSeen"]} <b>{e(day(p.get("lastSeen"), lang))}</b></span></p>
{compare_button(lang, [p["id"]], CMP.get(lang, CMP["en"])["btn"])}
</div>{photo_html}</section>
<div class="grid"><div>
<section class="card scent" aria-labelledby="notes-h"><h2 id="notes-h">{t["notes"]}</h2>
{acc_html}
{f'<p class="sub">{t["notesSub"]}</p>' if agreed or not sites else ""}{official_html}
<div class="pyr">{"".join(tiers)}</div>
{single_html}
{sources_html}
</section>
{vote_html}
{price_html}
</div><aside class="tall">
<section class="card" aria-label="{t["details"]}"><dl class="facts">{facts_html}</dl></section>
{similar_html}
{versions_html}
<section class="card help"><h2>{t["helpT"]}</h2>
<p>{t["helpD"]}</p>
<a class="btn" href="{STORE}">{t["getFN"]}</a></section>
<section class="card recent" id="recent" hidden aria-labelledby="recent-h"><h2 id="recent-h">{RECENT.get(lang, RECENT["en"])[0]}</h2>
<ul></ul><button type="button" class="rclear">{RECENT.get(lang, RECENT["en"])[1]}</button></section>
</aside></div>"""
    # The notes per layer ("Top: Lavender; Heart: Leather; Base: Vanilla"): searches ask exactly that ("welche Duftnote
    # bildet die Kopfnote von Armani I Will", Search Console 2026-12-03), and the snippet then answers it.
    by_tier = []
    for tier, label, _ in t["tiers"]:
        ns = [note_name(n["en"], lang) if n.get("en") else n["name"] for n in p["notes"].get(tier, []) if n["confirmed"]]
        if ns:
            by_tier.append(f'{label}: {", ".join(ns[:4])}')
    desc = t["perfumeDesc"].format(full=full, conc=conc_name(p) or t["perfume"], notes="; ".join(by_tier))
    image = PHOTO_HOST + f"/photo/{ph[0]}" if ph else None
    ld = {"@context": "https://schema.org", "@type": "Product", "name": p["name"], "category": "Perfume",
          "brand": {"@type": "Brand", "name": p["brand"]}, "url": BASE + P(lang, path), "description": desc}
    if image:
        ld["image"] = image
    if p.get("gtins"):
        ld["gtin13"] = p["gtins"][0]
    if vs["rating"]["n"] >= votes.GOOGLE_MIN:
        ld["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": vs["rating"]["avg"],
                                 "ratingCount": vs["rating"]["n"], "bestRating": 5, "worstRating": 1}
    if offers:
        ld["offers"] = offers
    cr = CREDITS.get(lang, CREDITS["en"])
    body += credits_html(lang, [(cr[1], photo_source(ph) if ph else ""),
                                (cr[3], f'Wikimedia Commons (<a href="{P(lang, "/notes")}">{e(t["allNotes"])}</a>)' if shown else "")])
    trail = crumbs(lang, [(p["brand"], brand_path(p["brand"])), (p["name"], path)])
    return path, frame(lang, t["perfumeTitle"].format(full=full), desc, path, body, image=image, jsonld=[ld, trail],
                       view={"id": pid, "name": p["name"], "brand": p["brand"], "path": path,
                             "img": photo_src(f"/photo/{ph[0]}", 40) if ph else ""})


# ---------- /note/<slug> and /notes ----------

def swatch(key):
    """A soft colour field per note (no photo): three warm circles on a gradient, from a hash of the name."""
    h = hashlib.sha1(key.encode()).digest()
    hue = h[0] * 360 // 256
    c = lambda i, s, l: f"hsl({(hue + h[i] % 40 - 20) % 360} {s}% {l}%)"
    return (f"background:radial-gradient(circle at 25% 35%,{c(1, 45, 78)} 0 18%,transparent 19%),"
            f"radial-gradient(circle at 62% 60%,{c(2, 40, 55)} 0 22%,transparent 23%),"
            f"radial-gradient(circle at 85% 25%,{c(3, 45, 35)} 0 12%,transparent 13%),"
            f"linear-gradient(120deg,{c(4, 50, 90)},{c(5, 35, 62)} 60%,{c(6, 40, 40)})")


def clip(s, n):
    """At most n characters, ending after a whole sentence when one fits, else after a whole word (with "…")."""
    s = " ".join(str(s or "").split())
    if len(s) <= n:
        return s
    cut = s[:n]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end >= n // 2:
        return cut[:end + 1]
    return cut[:cut.rfind(" ")].rstrip(",;:–-") + "…"


NOTE_LIST_SHOWN = 12


def note_page(con, slug_, lang="en"):
    t = T[lang]
    key = " ".join(slug_.split("-"))
    idx = index(con)
    x = idx["notes"].get(key)
    if not x:
        return None
    path = note_path(key)
    name = note_name(key, lang)
    aka = {}
    for n, _ in x["names"].most_common():
        if catalog.plain(n) not in (key, catalog.plain(name)):
            aka.setdefault(catalog.plain(n), n)   # once, whatever its capitals
    aka = list(aka.values())[:6]
    # People search the English name too ("ambergris" from Germany, where the page says "Ambra": Search Console
    # 2026-12-03, position 10, no clicks). When it looks quite different, it goes in the title and the "also" line.
    en = note_name(key, "en")
    other = lang != "en" and difflib.SequenceMatcher(None, catalog.plain(name).replace(" ", ""),
                                                     catalog.plain(en).replace(" ", "")).ratio() < 0.6
    if other and catalog.plain(en) not in map(catalog.plain, aka):
        aka = [en] + aka[:5]
    text = note_text(key, lang)
    about = lead = credit = ""
    if text:
        smell = text.get(f"smell_{lang}") or text["smell"]
        origin = text.get(f"origin_{lang}") or text["origin"]
        english = lang != "en" and not text.get(f"smell_{lang}")
        src = text.get("source", "")
        # How it smells is the intro under the name (next to the photo); where it comes from and the credit below.
        credit = (f'{t["aiNote"]} '
                  f'{f"""{t["sourceWord"]}: <a href="{e(src)}" rel="nofollow">{e(text.get("sourceName", "source"))}</a> ({e(text.get("license", ""))}).""" if src else ""}')
        lead = f'<section class="card notesmell"{" lang=en" if english else ""}><h2>{t["smellsLike"]}</h2><p>{e(smell)}</p></section>'
        about = f"""<section class="card"{' lang="en"' if english else ""}>
{f'<h2>{t["comesFrom"]}</h2><p>{e(origin)}</p>' if origin else ""}</section>""" if origin else ""
    # The perfumes in two columns; the first NOTE_LIST_SHOWN show, the rest open with "Show all" (still in the page
    # for search engines; Tygo 2026-12-04: the full list scrolled too long). A dot in the perfume page's rail colours
    # says where the note sits in that perfume (top, heart, base).
    tier_no = {tr: i for i, (tr, _, _) in enumerate(t["tiers"], 1)}
    tier_label = {tr: label for tr, label, _ in t["tiers"]}
    items = []
    for p, shops in sorted(x["perfumes"], key=lambda q: (-q[1], q[0]["name"])):
        im = pic(con, p, 56)
        sits = next((tr for tr in tier_no for n in p["notes"].get(tr, []) if n.get("en") == key and n["confirmed"]), None)
        dot = (f'<span class="ldot l{tier_no[sits]}" title="{e(tier_label[sits])}"><span class="vh">{e(tier_label[sits])}</span></span>'
               if sits else "")
        items.append(f'<li><a href="{P(lang, perfume_path(p))}">{im}<span><b>{e(p["name"])}</b>'
                     f'<small>{e(p["brand"])}, {e(conc_name(p) or t["perfume"])}, {BY_BRAND[lang] if shops == 1 else t["confirmedBy"].format(n=shops)}</small></span>{dot}</a></li>')
    list_html = f'<ul class="plist notelist">{"".join(items[:NOTE_LIST_SHOWN])}</ul>'
    if len(items) > NOTE_LIST_SHOWN:
        list_html += (f'<details class="morelist"><summary>{e(t["showAllN"].format(n=t["perfumes"](len(items))))}</summary>'
                      f'<ul class="plist notelist">{"".join(items[NOTE_LIST_SHOWN:])}</ul></details>')
    total = sum(x["tiers"].values()) or 1
    where = "".join(f'<div class="l{i}{" on" if x["tiers"][tr] * 2 >= total and x["tiers"][tr] else ""}"><b>{label}</b>'
                    f'{t["perfumes"](x["tiers"][tr])}</div>' for i, (tr, label, _) in enumerate(t["tiers"], 1))
    pairs = [k for k, _ in x["pairs"].most_common(8) if k in idx["notes"]]
    pairs_html = (f'<section class="card"><h2>{t["pairedWith"]}</h2><ul class="pairs">'
                  f'{"".join(f"<li><a href={chr(34)}{P(lang, note_path(k))}{chr(34)}>{e(note_name(k, lang))}</a></li>" for k in pairs)}</ul></section>') if pairs else ""
    # A free photo from Wikimedia Commons with its credit (notephotos.py), or else the note's colour field.
    ph = notephotos.get(con, key)
    if ph:
        lic = (f'<a href="{e(ph["license_url"])}" rel="nofollow">{e(ph["license"])}</a>' if ph["license_url"].startswith("https://")
               else e(ph["license"]))
        visual = (f'<figure class="notephoto"><span class="frame"><img src="{e(photo_src(ph["url"], 400))}" alt="{e(name)}" width="400" height="300"></span>'
                  f'</figure>')
    elif accords.NOTES.get(key):   # no photo: the note's accords in the site's colour-strip style
        visual = accord_strip(shares(sorted(accords.NOTES[key].items(), key=lambda kv: -kv[1])), "big")
    else:
        visual = f'<div class="swatch" style="{swatch(key)}" aria-hidden="true"></div>'
    body = f"""{back(lang, "/notes", t["allNotes"])}
<section class="head notehead"><div>
<p class="kind"><a href="{P(lang, '/notes')}" style="color:inherit;text-decoration:none">{t["perfumeNote"]}</a></p><h1>{e(name)}</h1>
{lead}
{f'<p class="muted" style="font-size:1rem">{t["alsoWrite"]}: {", ".join(f"<b>{e(a)}</b>" for a in aka)}</p>' if aka else ""}
</div>{visual}</section>
<div class="grid"><div>
{about}
<section class="card"><h2>{t["perfumesWith"].format(note=e(note_lower(name, lang)))}</h2>{list_html}</section>
</div><aside>
<section class="card"><h2>{t["whereSits"]}</h2><div class="where">{where}</div></section>
{pairs_html}
</aside></div>"""
    cr = CREDITS.get(lang, CREDITS["en"])
    body += credits_html(lang, [(cr[2], commons_credit(ph["artist"], ph["license"], ph["license_url"], ph["page"]) if ph else ""),
                                (cr[4], credit)])
    if text:
        desc = clip(text.get(f"smell_{lang}") or text["smell"], 155)
    else:
        desc = t["noteDesc"].format(note=note_lower(name, lang))
    return path, frame(lang, t["noteTitle"].format(name=f"{name} ({en})" if other else name), desc, path, body,
                       jsonld=crumbs(lang, [(t["allNotes"], "/notes"), (name, path)]))


def note_info(con, key, lang="en"):
    """A note for the extension's note pop-up: how it smells, where it comes from, its photo and page on the site.
    A note without a page (no published perfume has it confirmed) links to all notes; None when we know nothing about it."""
    lang = lang if lang in LANGS else "en"
    key = catalog.note_key(key) or " ".join(catalog.plain(key).split())   # "Ceder", "cedarwood" → "cedar"
    text, page = note_text(key, lang) or {}, key in index(con)["notes"]
    if not (text or page):
        return None
    ph = notephotos.get(con, key)
    return {"key": key, "name": note_name(key, lang),
            "smell": text.get(f"smell_{lang}") or text.get("smell", ""),
            "origin": text.get(f"origin_{lang}") or text.get("origin", ""),
            "photo": ph["url"] if ph and ph["url"].startswith("https://") else "",
            "url": "https://fragrancenotes.app" + P(lang, note_path(key) if page else "/notes")}


def note_tile(con, idx, k, lang):
    """A note in the grid: its photo, or a square in its main accord's colour (as in the pyramid on perfume pages)."""
    name = note_name(k, lang)
    ph = notephotos.get(con, k)
    if ph:
        img = f'<span class="nimg"><img src="{e(photo_src(ph["url"], 96))}" alt="" width="96" height="96" loading="lazy"></span>'
    else:
        acc = accords.NOTES.get(k)
        bg, fg = accords.COLOURS[max(acc, key=acc.get)] if acc else ("var(--paper)", "var(--ink-soft)")
        img = f'<span class="nimg" style="--c:{bg};--f:{fg}" aria-hidden="true">{e(name[:1].upper())}</span>'
    n = len(idx["notes"][k]["perfumes"])
    return f'<li><a class="tile" href="{P(lang, note_path(k))}">{img}<span>{e(name)}</span><small>{n}</small></a></li>'


def letter_nav(groups, label):
    """A row of first letters that jump down the page (/notes, /brands). Not for Chinese, Japanese and Korean, where
    nearly every name has its own first character."""
    if len(groups) > 40:
        return ""
    return f'<nav class="az" aria-label="{e(label)}">' + "".join(f'<a href="#l{i}">{e(x)}</a>' for i, x in enumerate(groups)) + "</nav>"


def notes_page(con, lang="en"):
    t = T[lang]
    idx = index(con)
    keys = sorted(idx["notes"], key=lambda k: catalog.plain(note_name(k, lang)))
    groups = defaultdict(list)
    for k in keys:
        groups[catalog.plain(note_name(k, lang))[:1].upper() or "#"].append(k)
    def tile(k):
        return note_tile(con, idx, k, lang)

    blocks = "".join(f'<h2 class="letter" id="l{i}">{e(letter)}</h2><ul class="tiles notegrid">{"".join(tile(k) for k in ks)}</ul>'
                     for i, (letter, ks) in enumerate(groups.items()))
    body = f"""{back(lang)}<h1>{t["allNotes"]}</h1><p class="lead">{t["notesLead"]}</p>{letter_nav(groups, t["allNotes"])}
<section class="card">{blocks or f"<p>{t['nothingYet']}</p>"}</section>"""
    return frame(lang, t["notesTitle"], t["notesLead"], "/notes", body)


# ---------- /brand/<slug> ----------

def brand_path(brand):
    return "/brand/" + slug(brand)


def brand_page(con, slug_, lang="en"):
    t = T[lang]
    idx = index(con)
    b = idx["brands"].get(slug_)
    if not b:
        return None
    # The house in short: the confirmed notes most of its perfumes share, and its scent families (each perfume's
    # strongest accord). Larger houses are listed per family, biggest first; families of one go under "Other".
    ps = b["perfumes"]
    counts = Counter(k for p in ps for k in {n["en"] for tr in p["notes"].values() for n in tr if n["confirmed"] and n.get("en")})
    sig = [k for k, c in counts.most_common() if c >= 2 and k in idx["notes"]][:6]
    fams = defaultdict(list)
    for p in ps:
        acc = accords.main_accords(p)
        fams[acc[0][0] if acc else ""].append(p)
    groups = sorted(((a, l) for a, l in fams.items() if a and len(l) > 1), key=lambda x: (-len(x[1]), x[0]))
    rest = [p for a, l in fams.items() if not a or len(l) == 1 for p in l]
    cap = lambda s: s[:1].upper() + s[1:]
    intro = ""
    if sig:
        intro += (f'<section class="card"><h2>{t["brandSig"]}</h2><ul class="pairs">'
                  + "".join(f'<li><a href="{P(lang, note_path(k))}">{e(note_name(k, lang))}</a></li>' for k in sig)
                  + "</ul></section>")
    if len(ps) >= 6 and groups:
        fam_list = groups + ([("", rest)] if rest else [])
        name_of = lambda a: cap(accords.name(a, lang)) if a else t["brandOther"]
        intro += (f'<section class="card"><h2>{t["brandFams"]}</h2><ul class="pairs">'
                  + "".join(f'<li><a href="#f-{slug(a or "other")}">{e(name_of(a))} <small>{len(l)}</small></a></li>'
                            for a, l in fam_list) + "</ul></section>")
        cards = "".join(f'<h2 class="famh" id="f-{slug(a or "other")}">{e(name_of(a))} <small>{len(l)}</small></h2>'
                        f'<div class="cards">{"".join(card(con, p, None, lang) for p in l)}</div>' for a, l in fam_list)
    else:
        cards = f'<div class="cards">{"".join(card(con, p, None, lang) for p in ps)}</div>'
    con.row_factory = sqlite3.Row
    more = 0
    for r in con.execute("SELECT brand FROM catalog WHERE confirmed < ?", (PAGE_MIN_CONFIRMED,)):
        more += slug(r["brand"]) == slug_
    more_html = f'<p class="asof">{t["brandMore"].format(n=more, brand=e(b["name"]))}</p>' if more else ""
    # Who founded the house, when and where.
    bt = brand_text(slug_, lang)
    about_html = brand_credit = ""
    if bt:
        about_html = f'<div class="brandabout"{" lang=en" if bt["lang"] != lang else ""}><p>{e(bt["about"])}</p></div>'
        brand_credit = t["aiNote"]
    body = f"""{back(lang, "/brands", HOME[lang]["allBrands"])}<p class="kind">{t["brandKind"]}</p><h1>{e(b["name"])}</h1>
{about_html}<p class="lead">{t["brandLead"].format(brand=e(b["name"]), n=t["perfumes"](len(b["perfumes"])))}</p>
<div class="brandintro">{intro}</div>{cards}{more_html}"""
    body += credits_html(lang, [(CREDITS.get(lang, CREDITS["en"])[4], brand_credit)])
    path = brand_path(b["name"])
    ld = {"@context": "https://schema.org", "@type": "Brand", "name": b["name"], "url": BASE + P(lang, path)}
    if bt:
        ld["description"] = bt["about"]
    return path, frame(lang, t["brandTitle"].format(brand=b["name"]), t["brandLead"].format(brand=b["name"], n=t["perfumes"](len(b["perfumes"]))),
                       path, body, jsonld=[ld, crumbs(lang, [(HOME[lang]["allBrands"], "/brands"), (b["name"], path)])])


# ---------- /database and /database/search ----------

def card(con, p, prices=None, lang="en", href=None, rate=""):
    """A perfume card. Without a page of its own (search results), href is its rating page and rate the link text
    at the bottom; its notes are then all the ones shops name, as few are confirmed yet."""
    t = T[lang]
    conf = list(dict.fromkeys(note_name(n["en"], lang) if n.get("en") else n["name"] for tr in p["notes"].values()
                              for n in tr if n["confirmed"] or href))   # a note in two layers once
    tail = f'<p class="p"><span></span><b class="rate">{e(rate)}</b></p>' if rate else ""
    st = prices(p["id"]) if prices else None
    rows = best_prices(st)
    if rows:
        m, low, *_ = min(rows, key=lambda r: (abs(r[0] - 100), r[0]))
        tail = f'<p class="p"><span>{t["from"].format(size=ml(m))}</span><b>{e(money(low, st.get("currency"), lang))}</b></p>'
    more = f'<li class="more" dir="ltr">+{len(conf) - 8}</li>' if len(conf) > 8 else ""
    bits = [conc_name(p), (t["gender"].get(p.get("gender") or "", "") or "").lower()]   # the sources count is on the page itself
    disc = lifecycle.status_of(con, p["id"]) == "discontinued" if p.get("id") else False
    acc = shares(accords.main_accords(p))
    # Every card has the same shape: a text block of fixed height with a square on the right (the bottle photo, or
    # without one a field in the perfume's own accord colours with its initial), so the accord strips line up.
    ph = pic(con, p, 84)
    return (f'<a class="pcard" href="{href or P(lang, perfume_path(p))}"><div class="ptop"><div class="pt">'
            f'<p class="h">{e(p["brand"])}</p><p class="n">{e(p["name"])}</p><p class="c">{"<b class=" + chr(34) + "disc" + chr(34) + ">" + e(DISC.get(lang, DISC["en"])[0]) + "</b>" if disc else ""}{e(", ".join(b for b in bits if b))}</p>'
            f'</div><div class="pimg">{ph}</div></div>'
            f'{accord_strip(acc, "mini") if acc else "<div class=" + chr(34) + "astrip mini none" + chr(34) + "></div>"}'
            f'<ul>{"".join(f"<li>{e(c)}</li>" for c in conf[:8])}{more}</ul>{tail}</a>')


# The "discontinued" label (lifecycle.py): (label, sentence on the perfume page).
DISC = {
    "en": ("Discontinued", "No longer made. Shops may still sell the last bottles."),
    "nl": ("Uit productie", "Wordt niet meer gemaakt. Winkels verkopen soms nog de laatste flessen."),
    "de": ("Eingestellt", "Wird nicht mehr hergestellt. Shops verkaufen eventuell noch die letzten Flakons."),
    "fr": ("Arrêté", "N'est plus fabriqué. Des boutiques vendent peut-être encore les derniers flacons."),
    "es": ("Descatalogado", "Ya no se fabrica. Algunas tiendas aún pueden vender los últimos frascos."),
    "it": ("Fuori produzione", "Non viene più prodotto. Alcuni negozi potrebbero vendere ancora gli ultimi flaconi."),
    "pt": ("Descontinuado", "Já não é fabricado. Algumas lojas podem ainda vender os últimos frascos."),
    "pl": ("Wycofany", "Nie jest już produkowany. Sklepy mogą jeszcze sprzedawać ostatnie flakony."),
    "ar": ("متوقف إنتاجه", "لم يعد يُصنع. قد تبيع المتاجر آخر الزجاجات المتبقية."),
    "cs": ("Ukončená výroba", "Už se nevyrábí. Obchody možná ještě prodávají poslední flakony."),
    "el": ("Καταργήθηκε", "Δεν παράγεται πια. Τα καταστήματα ίσως πουλούν ακόμη τα τελευταία μπουκάλια."),
    "he": ("הופסק", "כבר לא מיוצר. ייתכן שחנויות עדיין מוכרות את הבקבוקים האחרונים."),
    "hu": ("Megszűnt", "Már nem gyártják. A boltok még árulhatják az utolsó üvegeket."),
    "ja": ("製造終了", "現在は製造されていません。ショップに在庫が残っている場合があります。"),
    "ko": ("단종", "더 이상 생산되지 않습니다. 매장에 남은 재고가 있을 수 있습니다."),
    "mn": ("Үйлдвэрлэлээ зогсоосон", "Дахин үйлдвэрлэхгүй. Дэлгүүрүүд сүүлийн савнуудыг зарж магадгүй."),
    "ro": ("Retras din producție", "Nu mai este produs. Magazinele pot vinde încă ultimele flacoane."),
    "ru": ("Снят с производства", "Больше не выпускается. В магазинах ещё могут быть последние флаконы."),
    "sr": ("Povučen iz proizvodnje", "Više se ne proizvodi. Prodavnice možda još prodaju poslednje bočice."),
    "sv": ("Utgått", "Tillverkas inte längre. Butiker kan fortfarande sälja de sista flaskorna."),
    "tr": ("Üretimi durduruldu", "Artık üretilmiyor. Mağazalarda son şişeler hâlâ satılıyor olabilir."),
    "uk": ("Знято з виробництва", "Більше не випускається. У магазинах ще можуть бути останні флакони."),
    "zh": ("已停产", "已不再生产。商店可能仍在出售最后的库存。"),
}


# Notes confirmed by the brand's own website (catalog.OFFICIAL_SITES): they don't need a second shop.
OFFICIAL = {"en": "Confirmed by the brand's own website: {site}", "nl": "Bevestigd door de eigen website van het merk: {site}",
            "de": "Bestätigt von der eigenen Website der Marke: {site}", "fr": "Confirmé par le site officiel de la marque : {site}",
            "es": "Confirmado por la web oficial de la marca: {site}", "it": "Confermato dal sito ufficiale del marchio: {site}",
            "pt": "Confirmado pelo site oficial da marca: {site}", "pl": "Potwierdzone przez oficjalną stronę marki: {site}"}


# Cards per page: multiples of 12, so the grid's 1, 2, 3 or 4 columns always end in a full row.
SHOW_STEPS = (12, 24, 48)   # cards per page on /database; 12 by default (Tygo, 2026-12-04: 24 was too many)
SHOW = {"en": "Show {n}", "nl": "Toon {n}", "de": "{n} anzeigen", "fr": "Afficher {n}", "es": "Mostrar {n}",
        "it": "Mostra {n}", "pt": "Mostrar {n}", "pl": "Pokaż {n}"}
PAGER = {"en": ("Previous", "Next", "Pages"), "nl": ("Vorige", "Volgende", "Pagina's"), "de": ("Zurück", "Weiter", "Seiten"),
         "fr": ("Précédent", "Suivant", "Pages"), "es": ("Anterior", "Siguiente", "Páginas"),
         "it": ("Precedente", "Successiva", "Pagine"), "pt": ("Anterior", "Seguinte", "Páginas"),
         "pl": ("Poprzednia", "Następna", "Strony")}


# Filters on /database (Tygo, 2026-12-04): a brand, who it is for, a note, and the order.
FILTERS = {
    "en": {"brand": "Brand", "allBrands": "All brands", "gender": "Gender", "anyGender": "Everyone", "note": "Note", "anyNote": "Any note", "sort": "Sort", "popular": "Most popular", "best": "Best match", "new": "Newest", "rated": "Highest rated", "clear": "Clear filters", "apply": "Apply"},
    "nl": {"brand": "Merk", "allBrands": "Alle merken", "gender": "Voor wie", "anyGender": "Iedereen", "note": "Noot", "anyNote": "Elke noot", "sort": "Sorteren", "popular": "Populairst", "best": "Beste match", "new": "Nieuwst", "rated": "Best beoordeeld", "clear": "Filters wissen", "apply": "Toepassen"},
    "de": {"brand": "Marke", "allBrands": "Alle Marken", "gender": "Für wen", "anyGender": "Alle", "note": "Note", "anyNote": "Jede Note", "sort": "Sortieren", "popular": "Am beliebtesten", "best": "Beste Übereinstimmung", "new": "Neueste", "rated": "Am besten bewertet", "clear": "Filter zurücksetzen", "apply": "Anwenden"},
    "fr": {"brand": "Marque", "allBrands": "Toutes les marques", "gender": "Pour qui", "anyGender": "Tout le monde", "note": "Note", "anyNote": "Toutes les notes", "sort": "Trier", "popular": "Les plus populaires", "best": "Meilleure correspondance", "new": "Les plus récents", "rated": "Les mieux notés", "clear": "Effacer les filtres", "apply": "Appliquer"},
    "es": {"brand": "Marca", "allBrands": "Todas las marcas", "gender": "Para quién", "anyGender": "Todos", "note": "Nota", "anyNote": "Cualquier nota", "sort": "Ordenar", "popular": "Más populares", "best": "Mejor coincidencia", "new": "Más nuevos", "rated": "Mejor valorados", "clear": "Borrar filtros", "apply": "Aplicar"},
    "it": {"brand": "Marchio", "allBrands": "Tutti i marchi", "gender": "Per chi", "anyGender": "Tutti", "note": "Nota", "anyNote": "Qualsiasi nota", "sort": "Ordina", "popular": "Più popolari", "best": "Più pertinenti", "new": "Più recenti", "rated": "Più votati", "clear": "Cancella filtri", "apply": "Applica"},
    "pt": {"brand": "Marca", "allBrands": "Todas as marcas", "gender": "Para quem", "anyGender": "Todos", "note": "Nota", "anyNote": "Qualquer nota", "sort": "Ordenar", "popular": "Mais populares", "best": "Melhor correspondência", "new": "Mais recentes", "rated": "Mais bem avaliados", "clear": "Limpar filtros", "apply": "Aplicar"},
    "pl": {"brand": "Marka", "allBrands": "Wszystkie marki", "gender": "Dla kogo", "anyGender": "Wszyscy", "note": "Nuta", "anyNote": "Dowolna nuta", "sort": "Sortuj", "popular": "Najpopularniejsze", "best": "Najlepsze dopasowanie", "new": "Najnowsze", "rated": "Najwyżej oceniane", "clear": "Wyczyść filtry", "apply": "Zastosuj"},
    "ar": {"brand": "العلامة", "allBrands": "كل العلامات", "gender": "لمن", "anyGender": "الجميع", "note": "النوتة", "anyNote": "أي نوتة", "sort": "الترتيب", "popular": "الأكثر شيوعًا", "best": "الأكثر تطابقًا", "new": "الأحدث", "rated": "الأعلى تقييمًا", "clear": "مسح الفلاتر", "apply": "تطبيق"},
    "cs": {"brand": "Značka", "allBrands": "Všechny značky", "gender": "Pro koho", "anyGender": "Pro všechny", "note": "Tón", "anyNote": "Jakýkoli tón", "sort": "Řadit", "popular": "Nejoblíbenější", "best": "Nejlepší shoda", "new": "Nejnovější", "rated": "Nejlépe hodnocené", "clear": "Zrušit filtry", "apply": "Použít"},
    "el": {"brand": "Μάρκα", "allBrands": "Όλες οι μάρκες", "gender": "Για ποιον", "anyGender": "Για όλους", "note": "Νότα", "anyNote": "Οποιαδήποτε νότα", "sort": "Ταξινόμηση", "popular": "Πιο δημοφιλή", "best": "Καλύτερη αντιστοιχία", "new": "Νεότερα", "rated": "Υψηλότερη βαθμολογία", "clear": "Καθαρισμός φίλτρων", "apply": "Εφαρμογή"},
    "he": {"brand": "מותג", "allBrands": "כל המותגים", "gender": "למי", "anyGender": "לכולם", "note": "תו", "anyNote": "כל תו", "sort": "מיון", "popular": "הפופולריים ביותר", "best": "ההתאמה הטובה ביותר", "new": "החדשים ביותר", "rated": "המדורגים ביותר", "clear": "ניקוי מסננים", "apply": "החלה"},
    "hu": {"brand": "Márka", "allBrands": "Minden márka", "gender": "Kinek", "anyGender": "Mindenkinek", "note": "Jegy", "anyNote": "Bármely jegy", "sort": "Rendezés", "popular": "Legnépszerűbb", "best": "Legjobb egyezés", "new": "Legújabb", "rated": "Legjobbra értékelt", "clear": "Szűrők törlése", "apply": "Alkalmaz"},
    "ja": {"brand": "ブランド", "allBrands": "すべてのブランド", "gender": "対象", "anyGender": "すべて", "note": "ノート", "anyNote": "すべてのノート", "sort": "並べ替え", "popular": "人気順", "best": "関連度順", "new": "新着順", "rated": "評価順", "clear": "フィルターを解除", "apply": "適用"},
    "ko": {"brand": "브랜드", "allBrands": "모든 브랜드", "gender": "대상", "anyGender": "모두", "note": "노트", "anyNote": "모든 노트", "sort": "정렬", "popular": "인기순", "best": "관련도순", "new": "최신순", "rated": "평점순", "clear": "필터 지우기", "apply": "적용"},
    "mn": {"brand": "Брэнд", "allBrands": "Бүх брэнд", "gender": "Хэнд", "anyGender": "Бүгдэд", "note": "Нот", "anyNote": "Дурын нот", "sort": "Эрэмбэлэх", "popular": "Хамгийн алдартай", "best": "Хамгийн тохирох", "new": "Хамгийн шинэ", "rated": "Хамгийн өндөр үнэлгээтэй", "clear": "Шүүлтүүр арилгах", "apply": "Хэрэглэх"},
    "ro": {"brand": "Marcă", "allBrands": "Toate mărcile", "gender": "Pentru cine", "anyGender": "Toată lumea", "note": "Notă", "anyNote": "Orice notă", "sort": "Sortare", "popular": "Cele mai populare", "best": "Cea mai bună potrivire", "new": "Cele mai noi", "rated": "Cele mai bine evaluate", "clear": "Șterge filtrele", "apply": "Aplică"},
    "ru": {"brand": "Бренд", "allBrands": "Все бренды", "gender": "Для кого", "anyGender": "Для всех", "note": "Нота", "anyNote": "Любая нота", "sort": "Сортировка", "popular": "Популярные", "best": "Лучшее совпадение", "new": "Новые", "rated": "С высокой оценкой", "clear": "Сбросить фильтры", "apply": "Применить"},
    "sr": {"brand": "Brend", "allBrands": "Svi brendovi", "gender": "Za koga", "anyGender": "Za sve", "note": "Nota", "anyNote": "Bilo koja nota", "sort": "Sortiraj", "popular": "Najpopularniji", "best": "Najbolje podudaranje", "new": "Najnoviji", "rated": "Najbolje ocenjeni", "clear": "Obriši filtere", "apply": "Primeni"},
    "sv": {"brand": "Märke", "allBrands": "Alla märken", "gender": "För vem", "anyGender": "Alla", "note": "Not", "anyNote": "Valfri not", "sort": "Sortera", "popular": "Populärast", "best": "Bäst matchning", "new": "Nyast", "rated": "Högst betyg", "clear": "Rensa filter", "apply": "Använd"},
    "tr": {"brand": "Marka", "allBrands": "Tüm markalar", "gender": "Kimin için", "anyGender": "Herkes", "note": "Nota", "anyNote": "Herhangi bir nota", "sort": "Sırala", "popular": "En popüler", "best": "En iyi eşleşme", "new": "En yeni", "rated": "En yüksek puanlı", "clear": "Filtreleri temizle", "apply": "Uygula"},
    "uk": {"brand": "Бренд", "allBrands": "Усі бренди", "gender": "Для кого", "anyGender": "Для всіх", "note": "Нота", "anyNote": "Будь-яка нота", "sort": "Сортування", "popular": "Найпопулярніші", "best": "Найкращий збіг", "new": "Найновіші", "rated": "З найвищою оцінкою", "clear": "Скинути фільтри", "apply": "Застосувати"},
    "zh": {"brand": "品牌", "allBrands": "所有品牌", "gender": "适用", "anyGender": "所有人", "note": "香调", "anyNote": "任意香调", "sort": "排序", "popular": "最受欢迎", "best": "最相关", "new": "最新", "rated": "评分最高", "clear": "清除筛选", "apply": "应用"},
}
SORTS = ("new", "rated")   # besides the default: most popular, or the best match while searching
FILTER_KEYS = ("brand", "gender", "note", "sort")


def db_filters(idx, raw):
    """The valid filters from the query string ({"brand": brand slug, "gender": m/f/u, "note": note key,
    "sort": one of SORTS}); unknown values are dropped, so a link can't break the page."""
    raw, out = raw or {}, {}
    b = str(raw.get("brand") or "").strip().lower()
    if b in idx["brands"]:
        out["brand"] = b
    if str(raw.get("gender") or "") in ("m", "f", "u"):
        out["gender"] = raw["gender"]
    n = " ".join(str(raw.get("note") or "").lower().split())
    if n in idx["notes"]:
        out["note"] = n
    if str(raw.get("sort") or "") in SORTS:
        out["sort"] = raw["sort"]
    return out


def ratings(con):
    """{perfume id: (average rating, number of ratings)} from the votes."""
    if not _has(con, "votes"):
        return {}
    return {r[0]: (r[1], r[2]) for r in con.execute(
        "SELECT perfume, AVG(rating), COUNT(rating) FROM votes WHERE rating > 0 GROUP BY perfume")}


def db_link(lang, show, page, q="", f=None):
    """/database with only the settings that differ from the defaults (and the search words and filters, if any)."""
    f = f or {}
    parts = [f"q={urllib.parse.quote_plus(q)}" if q else ""]
    parts += [f"{k}={urllib.parse.quote_plus(f[k])}" for k in FILTER_KEYS if f.get(k)]
    parts += [f"show={show}" if show != SHOW_STEPS[0] else "", f"page={page}" if page > 1 else ""]
    qs = "&amp;".join(x for x in parts if x)
    return P(lang, "/database") + (f"?{qs}" if qs else "") + "#perfumes"


def matches(p, words, lang):
    """True when every search word starts a word of the perfume's brand, name or one of its notes (in English or
    the page's language): "tom", "vanil", "stronger with" all find what you'd expect."""
    notes = " ".join(f'{n.get("en") or ""} {note_name(n["en"], lang) if n.get("en") else n["name"]}'
                     for tier in p["notes"].values() for n in tier if n["confirmed"])
    hay = f' {brand_and_name(p)} {catalog.plain(notes)}'
    return all(f" {w}" in hay for w in words)


def brand_and_name(p):
    """The words to find a perfume by, with the house's other names: "ysl", "jpg", "mfk", "paco"."""
    return f'{catalog.plain(p["brand"] + " " + p["name"])} {" ".join(sorted(catalog.brand_words(catalog.brand_key(p["brand"]))))}'


def respelled(con, idx, words, lang):
    """Searches to try when nothing matches, the closest first: every word we don't have replaced by the one it looks
    like ("savage" -> "sauvage"), then without its short words ("stronger with u"). [] when a word looks like nothing."""
    vocab = {w for p in idx["perfumes"] for w in brand_and_name(p).split()}
    vocab |= {w for k in idx["notes"] for n in (k, note_name(k, lang)) for w in catalog.plain(n).split()}
    vocab |= {w for r in con.execute("SELECT search FROM catalog") for w in r[0].split()}
    out = []
    for w in words[:8]:
        if len(w) < 3 or any(v.startswith(w) for v in vocab):
            out.append(w)
            continue
        close = difflib.get_close_matches(w, vocab, 1, 0.7)
        if not close:
            return []
        out.append(close[0])
    return [x for x in (out, [w for w in out if len(w) > 2]) if x and x != words]


def match_rank(p, words):
    """How well a perfume found by matches() fits the search, lower is better: the name is the search, the name
    starts with it, every word is in the name, every word is in brand + name, or (last) only the notes have them."""
    name, q = catalog.plain(p["name"]), " ".join(words)
    both = " " + catalog.plain(f'{p["brand"]} {p["name"]}')
    if name == q or catalog.plain(f'{p["brand"]} {p["name"]}') == q:
        return 0
    if name.startswith(q):
        return 1
    if all(f" {w}" in " " + name for w in words):
        return 2
    if all(f" {w}" in both for w in words):
        return 3
    return 4


def pager(lang, show, page, pages, q="", f=None):
    """Page numbers under the cards: previous, 1 … around the current page … last, next (links, no script)."""
    if pages <= 1:
        return ""
    prev_t, next_t, label = PAGER[lang]
    nums = sorted({1, pages, *range(max(1, page - 2), min(pages, page + 2) + 1)})
    out, last = [], 0
    for n in nums:
        if n - last > 1:
            out.append('<span class="gap">…</span>')
        out.append(f'<span class="cur" aria-current="page">{n}</span>' if n == page else f'<a href="{db_link(lang, show, n, q, f)}">{n}</a>')
        last = n
    prev = f'<a class="step" href="{db_link(lang, show, page - 1, q, f)}" rel="prev">{"→" if lang in RTL else "←"} {prev_t}</a>' if page > 1 else ""
    nxt = f'<a class="step" href="{db_link(lang, show, page + 1, q, f)}" rel="next">{next_t} {"←" if lang in RTL else "→"}</a>' if page < pages else ""
    return f'<nav class="pager" aria-label="{label}">{prev}{"".join(out)}{nxt}</nav>'


def dataset_desc(lang):
    """The Dataset description for search engines. Google wants 50 to 5000 characters; Chinese, Japanese and Korean say
    the same in far fewer (Search Console, 2026-12-02: /zh/database was 'Invalid string length'), so short ones get the
    page's meta description added, and if that's still too short the English text too."""
    t = T[lang]
    desc = t["dbLead"]
    for extra in (t["dbDesc"], T["en"]["dbLead"]):
        if len(desc) >= 50:
            break
        if extra not in desc:
            desc = f"{desc} {extra}"
    return desc[:5000]


def database_page(con, prices=None, lang="en", show=12, page=1, q="", filters=None):
    t = T[lang]
    idx = index(con)
    shops = con.execute("SELECT COUNT(DISTINCT shop) FROM reports").fetchone()[0] if _has(con, "reports") else 0
    show = show if show in SHOW_STEPS else SHOW_STEPS[0]
    q = " ".join(str(q or "").split())[:100]
    words, meant = catalog.plain(q).split(), ""
    f = db_filters(idx, filters)
    # All perfumes: the most popular first. While searching: the best name match first, popularity among equals
    # (Tygo, 2026-12-04). A chosen order (newest, highest rated) wins over both; ties keep popularity.
    pool = popular(idx, con)
    if "brand" in f:
        pool = [p for p in pool if slug(p["brand"]) == f["brand"]]
    if "gender" in f:
        pool = [p for p in pool if p.get("gender") == f["gender"]]
    if "note" in f:
        with_note = {p["id"] for p, _ in idx["notes"][f["note"]]["perfumes"]}
        pool = [p for p in pool if p["id"] in with_note]
    if f.get("sort") == "new":
        pool = sorted(pool, key=lambda p: p.get("firstSeen") or "", reverse=True)
    elif f.get("sort") == "rated":
        r = ratings(con)
        pool = sorted(pool, key=lambda p: (-(r.get(p["id"], (0, 0))[0] or 0), -r.get(p["id"], (0, 0))[1]))
    if words:
        rank = {id(p): i for i, p in enumerate(pool)}
        found = [p for p in pool if matches(p, words, lang)]
        for other in [] if found else respelled(con, idx, words, lang):
            found = [p for p in pool if matches(p, other, lang)]
            if found:
                words, meant = other, " ".join(other)
                break
        if not f.get("sort"):
            found.sort(key=lambda p: (match_rank(p, words), rank[id(p)]))
    else:
        found = pool
    pages = max(1, -(-len(found) // show))
    page = min(max(1, page), pages)
    cards = "".join(card(con, p, prices, lang) for p in found[(page - 1) * show:page * show])
    empty = f'<p class="nomatch">{HOME[lang]["resultsFor"].format(q=e(meant))}</p>' if meant else ""
    if not found:
        m = MATCH.get(lang, MATCH["en"])
        empty = (f'<p class="nomatch">{m["noMatch"].format(q=e(q)) if q else t["noMatch"]}</p><h3 class="sugg">{m["suggest"]}</h3>'
                 f'<div class="cards">{"".join(card(con, p, prices, lang) for p in popular(idx, con)[:4])}</div>')
    hidden = f'<input type="hidden" name="show" value="{show}">' if show != SHOW_STEPS[0] else ""
    # The search and the filters are one form (GET /database): without the script the button sends it; with it
    # (/assets/live.js) every change updates the cards at once.
    fl = FILTERS.get(lang, FILTERS["en"])

    def sel(name, label, opts):
        cur = f.get(name, "")
        o = "".join(f'<option value="{e(v)}"{" selected" if v == cur else ""}>{e(txt)}</option>' for v, txt in opts)
        return f'<label class="fsel{" on" if cur else ""}"><span>{label}</span><select name="{name}">{o}</select></label>'
    inner = search_form(lang, "listsearch", P(lang, "/database"), q)
    inner = inner[inner.index(">") + 1:-len("</form>")]
    gender = t["gender"]
    finder = (f'<form class="dbfind" role="search" action="{P(lang, "/database")}">{hidden}<div class="listsearch">{inner}</div>'
              f'<div class="filters">'
              + sel("brand", fl["brand"], [("", fl["allBrands"])] + [(k, b["name"]) for k, b in
                    sorted(idx["brands"].items(), key=lambda kv: catalog.plain(kv[1]["name"]))])
              + sel("gender", fl["gender"], [("", fl["anyGender"])] + [(g, gender.get(g, g)) for g in ("m", "f", "u")])
              + sel("note", fl["note"], [("", fl["anyNote"])] + [(k, note_name(k, lang)) for k in
                    sorted(idx["notes"], key=lambda k: catalog.plain(note_name(k, lang)))])
              + sel("sort", fl["sort"], [("", fl["best"] if words else fl["popular"]), ("new", fl["new"]), ("rated", fl["rated"])])
              + f'<noscript><button type="submit" class="btn">{fl["apply"]}</button></noscript></div></form>')
    count = (f'<p class="fcount">{t["perfumes"](len(found))}'
             + (f'<a href="{db_link(lang, show, 1, q)}#perfumes">{fl["clear"]}</a>' if f else "") + "</p>") if (f or words) else ""
    # How many cards to show, as a menu of links (the pages have no script), like the language menu.
    showsel = (f'<details class="langsel showsel"><summary>{SHOW[lang].format(n=show)}</summary><ul>'
               + "".join(f'<li><a href="{db_link(lang, n, 1, q, f)}"'
                         f'{" aria-current=" + chr(34) + "true" + chr(34) if n == show else ""}>{SHOW[lang].format(n=n)}</a></li>'
                         for n in SHOW_STEPS) + "</ul></details>")
    brands = "".join(f'<li><a href="{P(lang, brand_path(b["name"]))}">{e(b["name"])}<small>{len(b["perfumes"])}</small></a></li>'
                     for b in sorted(idx["brands"].values(), key=lambda b: catalog.plain(b["name"])))
    notes = "".join(f'<li><a href="{P(lang, note_path(k))}">{e(note_name(k, lang))}<small>{len(v["perfumes"])}</small></a></li>'
                    for k, v in sorted(idx["notes"].items(), key=lambda kv: (-len(kv[1]["perfumes"]), kv[0]))[:16])
    body = f"""<section class="hero dbhero">
<h1>{t["dbH1"]}</h1>
<p class="lead">{t["dbLead"]}</p>
</section>
<section class="part first" id="perfumes"><div class="parthead"><h2>{t["withConfirmed"]}</h2>{showsel}</div>
{finder}
<div id="results">{count}{empty}<div class="cards">{cards}</div>{pager(lang, show, page, pages, q, f)}</div>
</section>
<section class="part"><div class="stats">
<div class="hl"><b>{num(len(idx["perfumes"]), lang)}</b><span>{t["statPerfumes"]}</span></div>
<div><b>{num(len(idx["brands"]), lang)}</b><span>{t["statBrands"]}</span></div>
<div><b>{num(len(idx["notes"]), lang)}</b><span>{HOME[lang]["navNotes"] if lang == "de" else HOME[lang]["navNotes"].lower()}</span></div>
<div><b>{num(shops, lang)}</b><span>{t["statShops"]}</span></div>
</div>
<p class="asof">{t["counted"].format(day=e(day(date.today().isoformat(), lang)))}</p></section>
<section class="part how"><h2>{t["howH"]}</h2>
<p class="intro">{t["howIntro"]}</p>
<ol class="steps">
<li><h3>{t["step1T"]}</h3><p>{t["step1D"]}</p></li>
<li><h3>{t["step2T"]}</h3><p>{t["step2D"]}</p></li>
<li><h3>{t["step3T"]}</h3><p>{t["step3D"]}</p></li>
</ol></section>
{f'<section class="part"><h2>{t["brandsH"]}</h2><ul class="chips">{brands}</ul></section>' if brands else ""}
{f'<section class="part"><h2>{t["notesH"]}</h2><ul class="chips">{notes}</ul><p class="asof"><a href="{P(lang, "/notes")}">{t["allNotes"]}</a></p></section>' if notes else ""}
<section class="open"><div><h2>{t["openH"]}</h2>
<p>{t["openD1"]}</p>
<p>{t["openD2"]}</p></div>
<div><ul><li>{t["apiSearch"]}: <code>api.fragrancenotes.app/catalog/search?q=</code></li><li>{t["apiOne"]}: <code>api.fragrancenotes.app/catalog/perfume/{{id}}</code></li>
<li>{t["apiStats"]}: <code>api.fragrancenotes.app/catalog/stats</code></li></ul>
<a class="btn" href="{STORE}">{t["growBtn"]}</a></div></section>"""
    ld = {"@context": "https://schema.org", "@type": "Dataset", "name": t["dsName"], "description": dataset_desc(lang),
          "url": BASE + P(lang, "/database"), "license": "https://opendatacommons.org/licenses/odbl/1-0/",
          "creator": {"@type": "Organization", "name": "Fragrance Notes", "url": SITE},
          "isAccessibleForFree": True,
          "distribution": [{"@type": "DataDownload", "encodingFormat": "application/json",
                            "contentUrl": "https://api.fragrancenotes.app/catalog/stats"}]}
    # A search result (?q=) is the same page filtered: not a page of its own for search engines.
    return frame(lang, t["dbTitle"], t["dbDesc"], "/database", body, noindex=bool(q or f), jsonld=None if (q or f) else ld,
                 search=False, script=True)


def search_page(con, q, lang="en", prices=None, words=None):
    """Search results in the site's own shapes: perfume cards with their photo (or accord-coloured placeholder),
    note tiles with their photo, brand chips, and the matching perfumes without a page yet (to their rating page)."""
    t, h = T[lang], HOME[lang]
    q = " ".join(str(q or "").split())[:100]
    idx = index(con)
    given = words is None
    words = catalog.plain(q).split() if given else words
    # By name first, then perfumes that only match through a note ("vanilla" also finds perfumes with vanilla).
    by_name = sorted((p for p in popular(idx, con) if words and all(f" {w}" in " " + brand_and_name(p) for w in words)),
                     key=lambda p: match_rank(p, words))   # stable: popularity among equal matches
    by_note = [p for p in popular(idx, con) if words and p not in by_name and matches(p, words, lang)]
    hits = by_name + by_note
    notes = sorted((k for k in idx["notes"] if words and all(w in k or w in catalog.plain(note_name(k, lang)) for w in words)),
                   key=lambda k: -len(idx["notes"][k]["perfumes"]))
    brands = [b for b in idx["brands"].values() if words and all(f" {w}" in " " + catalog.plain(b["name"]) for w in words)]
    others = [catalog.perfume(con, r["id"]) for r in catalog.search(con, " ".join(words)) if r["id"] not in idx["byId"]] if words else []
    others = [p for p in others if p][:12]
    parts = []
    if hits:
        parts.append(f'<section class="part hp sres"><div class="parthead"><h2>{h["navPerfumes"]} <small>{len(hits)}</small></h2></div>'
                     f'<div class="cards">{"".join(card(con, p, prices, lang) for p in hits[:24])}</div></section>')
    if notes:
        parts.append(f'<section class="part hp sres"><div class="parthead"><h2>{h["navNotes"]} <small>{len(notes)}</small></h2></div>'
                     f'<ul class="tiles notegrid">{"".join(note_tile(con, idx, k, lang) for k in notes[:18])}</ul></section>')
    if brands:
        parts.append(f'<section class="part hp sres"><div class="parthead"><h2>{h["navBrands"]} <small>{len(brands)}</small></h2></div><ul class="chips">'
                     + "".join(f'<li><a href="{P(lang, brand_path(b["name"]))}">{e(b["name"])}<small>{len(b["perfumes"])}</small></a></li>'
                               for b in brands) + "</ul></section>")
    if others:
        parts.append(f'<section class="part hp sres"><div class="parthead"><h2>{h["notYetH"]} <small>{len(others)}</small></h2></div>'
                     f'<p class="intro">{h["notYetD"].format(n=PAGE_MIN_CONFIRMED)}</p><div class="cards">'
                     + "".join(card(con, p, None, lang, P(lang, f"/perfume/{p['id']}/rate"), h["rateIt"]) for p in others)
                     + "</div></section>")
    if notes and not by_name and hits:   # a note ("vanilla"): the note itself first, then the perfumes with it
        parts[0], parts[1] = parts[1], parts[0]
    if not parts and given and words:
        for other in respelled(con, idx, words, lang):
            page = search_page(con, q, lang, prices, other)
            if page:
                return page
    if not parts and not given:
        return None
    if not parts:
        top = sorted(idx["notes"], key=lambda k: -len(idx["notes"][k]["perfumes"]))[:4]
        sugg = "".join(f'<a href="{P(lang, note_path(k))}">{e(note_name(k, lang))}</a>' for k in top)
        sugg += "".join(f'<a href="{P(lang, brand_path(b["name"]))}">{e(b["name"])}</a>'
                        for b in sorted(idx["brands"].values(), key=lambda b: -len(b["perfumes"]))[:2])
        parts.append(f'<p class="nomatch">{h["nothingFor"].format(q=e(q)) if q else t["noMatch"]}</p>'
                     f'<p class="tries"><span>{h["try"]}:</span>{sugg}</p>')
    title = h["resultsFor"].format(q=q if given else " ".join(words)) if q else t["search"]
    body = f"""{back(lang)}<h1 class="sh1">{e(title)}</h1>
{search_form(lang, "listsearch bigsearch", P(lang, "/database/search"), q)}
{"".join(parts)}"""
    return frame(lang, f'{title} | Fragrance Notes', t["dbDesc"], "/database/search", body, noindex=True, search=False)


def not_found(lang="en", con=None, prices=None):
    """The 404 page; with the database at hand also some popular perfumes to go on with."""
    t = T[lang]
    body = f"""{back(lang)}<h1>{t["nfH"]}</h1><p class="lead">{t["nfD"].format(n=PAGE_MIN_CONFIRMED)}</p>"""
    if con is not None and (ps := popular(index(con), con)[:6]):
        body += (f'<section class="part hp"><div class="parthead"><h2>{HOME[lang]["popularH"]}</h2><a class="more" href="{P(lang, "/database")}">'
                 f'{HOME[lang]["allPerfumes"]}</a></div><div class="cards">{"".join(card(con, p, prices, lang) for p in ps)}</div></section>')
    return frame(lang, "Not found | Fragrance Notes", t["nfH"], "/database", body, noindex=True)


# ---------- / (home) and /brands ----------

SHOPS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shops.txt")


_listed = None


def listed_shops():
    """The shops in shops.txt (the extension's built-in list), read once."""
    global _listed
    if _listed is None:
        try:
            with open(SHOPS_FILE, encoding="utf-8") as f:
                _listed = {l.strip().lower() for l in f if l.strip() and not l.lstrip().startswith("#")}
        except OSError:
            _listed = set()
    return _listed


def pulse(con):
    """Live numbers for the home page: prices shared in the last 7 days, the shops and countries prices come from,
    and ratings given. No visitor counts (Tygo, 2026-12-04: possible without accounts, but not something to show)."""
    out = {"week": 0, "shops": 0, "countries": 0, "votes": 0}
    if _has(con, "reports"):
        since = (time.time() - 7 * 86400) * 1000   # reports.t is in milliseconds
        out["week"] = con.execute("SELECT COUNT(*) FROM reports WHERE t > ?", (since,)).fetchone()[0]
        pairs = con.execute("SELECT DISTINCT shop, currency FROM reports").fetchall()
        out["shops"] = len({s for s, _ in pairs})
        out["countries"] = len({c for c in (regions.country_of(s, cur) for s, cur in pairs) if c and c != "EU"})
    if _has(con, "votes"):
        out["votes"] = con.execute("SELECT COUNT(*) FROM votes").fetchone()[0]
    return out


def shop_count():
    """How many shops the extension works on (shops.txt, the same list as the manifest)."""
    try:
        with open(SHOPS_FILE, encoding="utf-8") as f:
            return sum(1 for line in f if line.strip() and not line.lstrip().startswith("#"))
    except OSError:
        return 0


def popular(idx, con=None):
    """The published perfumes, most popular first: mostly how often its page was opened lately, plus the shops that
    sell it (views.score; Tygo, 2026-12-04), then the most prices shared for it."""
    seen = views.recent(con) if con is not None else {}
    return sorted(idx["perfumes"], key=lambda p: (-views.score(p, seen), -(p.get("reports") or 0),
                                                  -(p.get("confirmedNotes") or 0), p["name"]))


def home_page(con, prices=None, lang="en"):
    """The front page: what the site is, a search, the parts of the database, the best-documented perfumes, notes to
    explore and the extension."""
    t, h = T[lang], HOME[lang]
    idx = index(con)
    notes = sorted(idx["notes"], key=lambda k: (-len(idx["notes"][k]["perfumes"]), k))
    brands = sorted(idx["brands"].values(), key=lambda b: (-len(b["perfumes"]), catalog.plain(b["name"])))
    shops = shop_count()
    def thumb(k, size):   # the note's photo, else a square in its main accord's colour (as in the pyramid)
        name = note_name(k, lang)
        ph = notephotos.get(con, k)
        if ph:
            return (f'<span class="nimg"><img src="{e(photo_src(ph["url"], 96))}" alt="" width="{size}" height="{size}" '
                    f'loading="lazy"></span>')
        acc = accords.NOTES.get(k)
        bg, fg = accords.COLOURS[max(acc, key=acc.get)] if acc else ("var(--paper)", "var(--ink-soft)")
        return f'<span class="nimg" style="--c:{bg};--f:{fg}" aria-hidden="true">{e(name[:1].upper())}</span>'

    # The hero's picture: what the site does, shown on a real perfume. One of the popular ones with confirmed notes
    # in all three layers (the most with a photo), as its notes block: the accord strip and the layer rail.
    def layered(p):
        return {tr: [n["en"] for n in p["notes"][tr] if n["confirmed"] and n.get("en")] for tr, _, _ in t["tiers"]}
    picks = [p for p in popular(idx, con)[:12] if all(layered(p).values())]
    specimen = ""
    if picks:
        sp = max(picks, key=lambda p: sum(bool(notephotos.get(con, k)) for ks in layered(p).values() for k in ks[:4]))
        rows = []
        for i, (tr, label, hint) in enumerate(t["tiers"], 1):
            ks = layered(sp)[tr][:4]
            rows.append(f'<div class="tier t{i}"><h3>{label}<small>{hint}</small></h3><ul class="tiles">'
                        + "".join(f"<li>{thumb(k, 36)}{e(note_name(k, lang))}</li>" for k in ks) + "</ul></div>")
        conf = len({n["key"] for tr in sp["notes"].values() for n in tr if n["confirmed"]})
        specimen = (f'<a class="specimen" href="{P(lang, perfume_path(sp))}"><p class="house">{e(sp["brand"])}</p>'
                    f'<h2>{e(sp["name"])}</h2>{accord_strip(shares(accords.main_accords(sp)))}'
                    f'<div class="pyr">{"".join(rows)}</div>'
                    f'<p class="foot"><span>{t["trustNotes"](conf)}</span><b>{e(conc_name(sp))}</b></p></a>')
    tries = [(P(lang, note_path(k)), note_name(k, lang)) for k in notes[:3]]
    tries += [(P(lang, brand_path(b["name"])), b["name"]) for b in brands[:1]]
    try_html = (f'<p class="tries"><span>{h["try"]}:</span>'
                + "".join(f'<a href="{e(u)}">{e(n)}</a>' for u, n in tries) + "</p>") if tries else ""
    doors = [(P(lang, "/database"), h["navPerfumes"], h["nPerfumes"].format(n=num(len(idx["perfumes"]), lang)), h["doorPerfumes"]),
             (P(lang, "/notes"), h["navNotes"], h["nNotes"].format(n=num(len(notes), lang)), h["doorNotes"]),
             (P(lang, "/brands"), h["navBrands"], h["nBrands"].format(n=num(len(brands), lang)), h["doorBrands"]),
             ("/extension", h["navExt"], h["nShops"].format(n=num(shops, lang)) if shops else "Chrome", h["doorExt"])]
    doors_html = "".join(f'<li><a href="{e(u)}"><b>{e(name)}</b><span class="dn">{e(count)}</span>'
                         f'<span class="dd">{e(d)}</span></a></li>'
                         for u, name, count, d in doors)
    pl = pulse(con)
    beats = [h["pulsePrices"].format(n=f'<b>{num(pl["week"], lang)}</b>') if pl["week"] else "",
             h["pulseShops"].format(n=f'<b>{num(pl["shops"], lang)}</b>', c=f'<b>{num(pl["countries"], lang)}</b>')
             if pl["shops"] and pl["countries"] else "",
             h["pulseVotes"].format(n=f'<b>{num(pl["votes"], lang)}</b>') if pl["votes"] else ""]
    pulse_html = (f'<p class="pulse"><span class="live" aria-hidden="true"></span>'
                  + "".join(f"<span>{x}</span>" for x in beats if x) + "</p>") if any(beats) else ""
    cards = "".join(card(con, p, prices, lang) for p in popular(idx, con)[:6])
    # Notes to explore, under the layer each one usually sits in (the rail's colours), the most used first.
    by_layer = defaultdict(list)
    for k in notes:
        tiers_ = idx["notes"][k]["tiers"]
        if tiers_:
            by_layer[max(tiers_, key=lambda tr: (tiers_[tr], tr == "heart"))].append(k)
    layers = "".join(
        f'<div class="l{i}"><h3>{label}<small>{hint}</small></h3><ul>'
        + "".join(f'<li><a href="{P(lang, note_path(k))}">{thumb(k, 44)}<span>{e(note_name(k, lang))}</span>'
                  f'<small>{num(len(idx["notes"][k]["perfumes"]), lang)}</small></a></li>' for k in by_layer[tr][:6])
        + "</ul></div>" for i, (tr, label, hint) in enumerate(t["tiers"], 1) if by_layer[tr])
    body = f"""<section class="homehero">
<div class="hh">
<p class="kicker">{h["kicker"]}</p>
<h1>{h["h1"]}</h1>
<p class="lead">{h["lead"]}</p>
{search_form(lang, "listsearch bigsearch", P(lang, "/database/search"))}
{try_html}
</div>
{specimen}
</section>
<ul class="parts">{doors_html}</ul>
{pulse_html}
{f'''<section class="part hp"><div class="parthead"><h2>{h["popularH"]}</h2><a class="more" href="{P(lang, "/database")}">{h["allPerfumes"]}</a></div>
<div class="cards">{cards}</div></section>''' if cards else ""}
{f'''<section class="part hp"><div class="parthead"><h2>{h["notesH"]}</h2><a class="more" href="{P(lang, "/notes")}">{t["allNotes"]}</a></div>
<p class="intro">{h["notesD"]}</p><div class="card layers">{layers}</div></section>''' if layers else ""}
<section class="extband">
<img src="{SITE}img/1-overview.webp" width="360" height="590" loading="lazy" alt="">
<div><p class="kicker">{h["extKicker"]}</p><h2>{h["extH"]}</h2><p>{h["extD"]}</p>
<ul><li>{h["ext1"]}</li><li>{h["ext2"]}</li><li>{h["ext3"]}</li><li>{h["ext4"]}</li></ul>
<p class="acts"><a class="btn" href="{STORE}">{h["extAdd"]}</a><a class="btn quiet" href="/extension">{h["extMore"]}</a></p></div>
</section>
<section class="part how"><h2>{t["howH"]}</h2>
<p class="intro">{t["howIntro"]}</p>
<ol class="steps">
<li><h3>{t["step1T"]}</h3><p>{t["step1D"]}</p></li>
<li><h3>{t["step2T"]}</h3><p>{t["step2D"]}</p></li>
<li><h3>{t["step3T"]}</h3><p>{t["step3D"]}</p></li>
</ol></section>"""
    ld = {"@context": "https://schema.org", "@type": "WebSite", "name": "Fragrance Notes", "url": BASE + P(lang, "/"),
          "inLanguage": lang,
          "potentialAction": {"@type": "SearchAction", "target": BASE + P(lang, "/database/search") + "?q={q}",
                              "query-input": "required name=q"}}
    org = {"@context": "https://schema.org", "@type": "Organization", "name": "Fragrance Notes", "url": SITE,
           "logo": SITE + "img/icon-512.png", "sameAs": [STORE, "https://github.com/Tygovanschie/fragrance-notes"]}
    return frame(lang, h["homeTitle"], h["homeDesc"], "/", body, jsonld=[ld, org], search=False)


def brands_page(con, lang="en"):
    t, h = T[lang], HOME[lang]
    idx = index(con)
    brands = sorted(idx["brands"].values(), key=lambda b: catalog.plain(b["name"]))
    groups = defaultdict(list)
    for b in brands:
        groups[catalog.plain(b["name"])[:1].upper() or "#"].append(b)
    blocks = "".join(f'<h2 class="letter" id="l{i}">{e(letter)}</h2><ul class="chips">'
                     + "".join(f'<li><a href="{P(lang, brand_path(b["name"]))}">{e(b["name"])}<small>{len(b["perfumes"])}</small></a></li>'
                               for b in bs) + "</ul>" for i, (letter, bs) in enumerate(groups.items()))
    body = f"""{back(lang)}<h1>{h["allBrands"]}</h1><p class="lead">{h["brandsLead"]}</p>{letter_nav(groups, h["allBrands"])}
<section class="card">{blocks or f"<p>{t['nothingYet']}</p>"}</section>"""
    return frame(lang, h["brandsTitle"], h["brandsLead"], "/brands", body)


# The match calculator (/match): pick up to five favourites, see the perfumes that fit them (related.match).
MATCH = {
    "en": {"nav": "Match", "h": "Find your match", "lead": "Pick up to five perfumes you love. We blend their notes and accords into your scent profile and look for the perfumes closest to it.",
           "picks": "Your favourites", "ph": "Search a perfume", "full": "Five is the most. Remove one to add another.",
           "none": "No favourites yet. Search one below, or start with a popular one.", "profile": "Your scent profile",
           "results": "Perfumes for you", "pct": "{n}% match", "like": "closest to {name}", "nothing": "No close matches yet. The database grows every week, so try again soon or add another favourite.",
           "noMatch": "No perfume in the database matches “{q}”.", "suggest": "Popular to start with"},
    "nl": {"nav": "Match", "h": "Vind je match", "lead": "Kies tot vijf parfums waar je van houdt. We mengen hun noten en akkoorden tot jouw geurprofiel en zoeken de parfums die daar het dichtst bij liggen.",
           "picks": "Jouw favorieten", "ph": "Zoek een parfum", "full": "Vijf is het maximum. Verwijder er een om een ander toe te voegen.",
           "none": "Nog geen favorieten. Zoek er hieronder een, of begin met een populaire.", "profile": "Jouw geurprofiel",
           "results": "Parfums voor jou", "pct": "{n}% match", "like": "lijkt het meest op {name}", "nothing": "Nog geen goede matches. De database groeit elke week, dus probeer het binnenkort opnieuw of voeg nog een favoriet toe.",
           "noMatch": "Geen parfum in de database past bij “{q}”.", "suggest": "Populair om mee te beginnen"},
    "de": {"nav": "Match", "h": "Finde deinen Duft", "lead": "Wähle bis zu fünf Düfte, die du liebst. Wir mischen ihre Noten und Akkorde zu deinem Duftprofil und suchen die Düfte, die ihm am nächsten kommen.",
           "picks": "Deine Favoriten", "ph": "Duft suchen", "full": "Fünf sind das Maximum. Entferne einen, um einen anderen hinzuzufügen.",
           "none": "Noch keine Favoriten. Suche unten einen oder beginne mit einem beliebten.", "profile": "Dein Duftprofil",
           "results": "Düfte für dich", "pct": "{n}% Übereinstimmung", "like": "am ähnlichsten zu {name}", "nothing": "Noch keine passenden Düfte. Die Datenbank wächst jede Woche, versuche es bald wieder oder füge einen weiteren Favoriten hinzu.",
           "noMatch": "Kein Duft in der Datenbank passt zu „{q}“.", "suggest": "Beliebt für den Anfang"},
    "fr": {"nav": "Match", "h": "Trouvez votre parfum", "lead": "Choisissez jusqu’à cinq parfums que vous aimez. Nous mélangeons leurs notes et accords en un profil olfactif et cherchons les parfums les plus proches.",
           "picks": "Vos favoris", "ph": "Chercher un parfum", "full": "Cinq au maximum. Retirez-en un pour en ajouter un autre.",
           "none": "Pas encore de favoris. Cherchez-en un ci-dessous ou commencez par un parfum populaire.", "profile": "Votre profil olfactif",
           "results": "Des parfums pour vous", "pct": "{n} % de correspondance", "like": "le plus proche de {name}", "nothing": "Pas encore de parfum proche. La base grandit chaque semaine : réessayez bientôt ou ajoutez un autre favori.",
           "noMatch": "Aucun parfum de la base ne correspond à « {q} ».", "suggest": "Populaires pour commencer"},
    "es": {"nav": "Match", "h": "Encuentra tu perfume", "lead": "Elige hasta cinco perfumes que te encanten. Mezclamos sus notas y acordes en tu perfil olfativo y buscamos los perfumes más cercanos.",
           "picks": "Tus favoritos", "ph": "Buscar un perfume", "full": "Cinco es el máximo. Quita uno para añadir otro.",
           "none": "Aún no hay favoritos. Busca uno abajo o empieza con uno popular.", "profile": "Tu perfil olfativo",
           "results": "Perfumes para ti", "pct": "{n} % de coincidencia", "like": "el más parecido a {name}", "nothing": "Aún no hay coincidencias cercanas. La base de datos crece cada semana: vuelve pronto o añade otro favorito.",
           "noMatch": "Ningún perfume de la base de datos coincide con «{q}».", "suggest": "Populares para empezar"},
    "it": {"nav": "Match", "h": "Trova il tuo profumo", "lead": "Scegli fino a cinque profumi che ami. Uniamo le loro note e i loro accordi nel tuo profilo olfattivo e cerchiamo i profumi più vicini.",
           "picks": "I tuoi preferiti", "ph": "Cerca un profumo", "full": "Al massimo cinque. Rimuovine uno per aggiungerne un altro.",
           "none": "Ancora nessun preferito. Cercane uno qui sotto o inizia da uno popolare.", "profile": "Il tuo profilo olfattivo",
           "results": "Profumi per te", "pct": "{n}% di affinità", "like": "il più simile a {name}", "nothing": "Ancora nessun profumo vicino. Il database cresce ogni settimana: riprova presto o aggiungi un altro preferito.",
           "noMatch": "Nessun profumo del database corrisponde a «{q}».", "suggest": "Popolari per iniziare"},
    "pt": {"nav": "Match", "h": "Encontre o seu perfume", "lead": "Escolha até cinco perfumes de que gosta. Juntamos as suas notas e acordes no seu perfil olfativo e procuramos os perfumes mais próximos.",
           "picks": "Os seus favoritos", "ph": "Procurar perfume", "full": "Cinco é o máximo. Remova um para adicionar outro.",
           "none": "Ainda sem favoritos. Procure um abaixo ou comece por um popular.", "profile": "O seu perfil olfativo",
           "results": "Perfumes para si", "pct": "{n}% de afinidade", "like": "o mais parecido com {name}", "nothing": "Ainda sem perfumes próximos. A base de dados cresce todas as semanas: volte em breve ou adicione outro favorito.",
           "noMatch": "Nenhum perfume da base de dados corresponde a “{q}”.", "suggest": "Populares para começar"},
    "pl": {"nav": "Dopasuj", "h": "Znajdź swój zapach", "lead": "Wybierz do pięciu ulubionych perfum. Łączymy ich nuty i akordy w Twój profil zapachowy i szukamy perfum, które są mu najbliższe.",
           "picks": "Twoje ulubione", "ph": "Szukaj perfum", "full": "Maksymalnie pięć. Usuń jedne, aby dodać inne.",
           "none": "Brak ulubionych. Wyszukaj poniżej lub zacznij od popularnych.", "profile": "Twój profil zapachowy",
           "results": "Perfumy dla Ciebie", "pct": "Dopasowanie: {n}%", "like": "najbliżej: {name}", "nothing": "Brak bliskich dopasowań. Baza rośnie co tydzień: wróć wkrótce lub dodaj kolejne ulubione.",
           "noMatch": "Żadne perfumy w bazie nie pasują do „{q}”.", "suggest": "Popularne na początek"},
    "ar": {"nav": "تطابق", "h": "اعثر على عطرك", "lead": "اختر حتى خمسة عطور تحبها. نمزج نوتاتها وتوليفاتها في ملفك العطري ونبحث عن أقرب العطور إليه.",
           "picks": "عطورك المفضلة", "ph": "ابحث عن عطر", "full": "الحد الأقصى خمسة. احذف واحدًا لإضافة آخر.",
           "none": "لا توجد عطور مفضلة بعد. ابحث عن واحد أدناه أو ابدأ بعطر شائع.", "profile": "ملفك العطري",
           "results": "عطور لك", "pct": "تطابق {n}%", "like": "الأقرب إلى {name}", "nothing": "لا توجد تطابقات قريبة بعد. قاعدة البيانات تكبر كل أسبوع، فحاول قريبًا أو أضف عطرًا مفضلًا آخر.",
           "noMatch": "لا يوجد عطر في قاعدة البيانات يطابق “{q}”.", "suggest": "عطور شائعة للبداية"},
    "cs": {"nav": "Shoda", "h": "Najděte svou vůni", "lead": "Vyberte až pět parfémů, které máte rádi. Spojíme jejich tóny a akordy do vašeho vonného profilu a najdeme parfémy, které jsou mu nejblíž.",
           "picks": "Vaše oblíbené", "ph": "Hledat parfém", "full": "Maximálně pět. Odeberte jeden a přidejte jiný.",
           "none": "Zatím žádné oblíbené. Vyhledejte níže nebo začněte populárním.", "profile": "Váš vonný profil",
           "results": "Parfémy pro vás", "pct": "Shoda {n} %", "like": "nejblíže: {name}", "nothing": "Zatím žádné blízké shody. Databáze každý týden roste, zkuste to brzy znovu nebo přidejte další oblíbený.",
           "noMatch": "Žádný parfém v databázi neodpovídá „{q}“.", "suggest": "Populární na začátek"},
    "el": {"nav": "Ταίριασμα", "h": "Βρες το άρωμά σου", "lead": "Διάλεξε έως πέντε αρώματα που αγαπάς. Συνδυάζουμε τις νότες και τις συγχορδίες τους στο αρωματικό σου προφίλ και βρίσκουμε τα πιο κοντινά αρώματα.",
           "picks": "Τα αγαπημένα σου", "ph": "Αναζήτηση αρώματος", "full": "Έως πέντε. Αφαίρεσε ένα για να προσθέσεις άλλο.",
           "none": "Δεν υπάρχουν αγαπημένα ακόμη. Αναζήτησε ένα παρακάτω ή ξεκίνα με ένα δημοφιλές.", "profile": "Το αρωματικό σου προφίλ",
           "results": "Αρώματα για σένα", "pct": "Ταίριασμα {n}%", "like": "πιο κοντά στο {name}", "nothing": "Δεν υπάρχουν ακόμη κοντινά αρώματα. Η βάση μεγαλώνει κάθε εβδομάδα: δοκίμασε ξανά σύντομα ή πρόσθεσε άλλο αγαπημένο.",
           "noMatch": "Κανένα άρωμα της βάσης δεν ταιριάζει με «{q}».", "suggest": "Δημοφιλή για αρχή"},
    "he": {"nav": "התאמה", "h": "מצאו את הבושם שלכם", "lead": "בחרו עד חמישה בשמים שאתם אוהבים. נשלב את התווים והאקורדים שלהם לפרופיל הריח שלכם ונחפש את הבשמים הקרובים אליו ביותר.",
           "picks": "המועדפים שלכם", "ph": "חיפוש בושם", "full": "עד חמישה. הסירו אחד כדי להוסיף אחר.",
           "none": "אין עדיין מועדפים. חפשו אחד למטה או התחילו מבושם פופולרי.", "profile": "פרופיל הריח שלכם",
           "results": "בשמים בשבילכם", "pct": "התאמה של {n}%", "like": "הכי קרוב ל-{name}", "nothing": "אין עדיין התאמות קרובות. מאגר הנתונים גדל כל שבוע, נסו שוב בקרוב או הוסיפו מועדף נוסף.",
           "noMatch": "אין בושם במאגר שמתאים ל-“{q}”.", "suggest": "פופולריים להתחלה"},
    "hu": {"nav": "Párosítás", "h": "Találd meg az illatodat", "lead": "Válassz legfeljebb öt parfümöt, amelyet szeretsz. Jegyeiket és akkordjaikat illatprofillá keverjük, és megkeressük a hozzá legközelebb álló parfümöket.",
           "picks": "Kedvenceid", "ph": "Parfüm keresése", "full": "Legfeljebb öt. Távolíts el egyet, hogy újat adj hozzá.",
           "none": "Még nincs kedvenced. Keress egyet lent, vagy kezdj egy népszerűvel.", "profile": "Az illatprofilod",
           "results": "Parfümök neked", "pct": "{n}% egyezés", "like": "leginkább ehhez hasonlít: {name}", "nothing": "Még nincs közeli egyezés. Az adatbázis hétről hétre nő, próbáld újra hamarosan, vagy adj hozzá még egy kedvencet.",
           "noMatch": "Az adatbázisban egy parfüm sem illik ehhez: „{q}”.", "suggest": "Népszerűek kezdésnek"},
    "ja": {"nav": "マッチ", "h": "あなたに合う香水を探す", "lead": "好きな香水を最大5本選んでください。ノートとアコードを合わせてあなたの香りのプロフィールを作り、それに最も近い香水を探します。",
           "picks": "お気に入り", "ph": "香水を検索", "full": "最大5本です。別の香水を追加するには1本削除してください。",
           "none": "お気に入りはまだありません。下で検索するか、人気の香水から始めましょう。", "profile": "あなたの香りのプロフィール",
           "results": "あなたへのおすすめ", "pct": "一致度 {n}%", "like": "{name} に最も近い", "nothing": "近い香水はまだ見つかりません。データベースは毎週増えています。また試すか、お気に入りを追加してください。",
           "noMatch": "「{q}」に一致する香水はデータベースにありません。", "suggest": "人気の香水から始める"},
    "ko": {"nav": "매치", "h": "나에게 맞는 향수 찾기", "lead": "좋아하는 향수를 최대 5개 고르세요. 노트와 어코드를 합쳐 나만의 향 프로필을 만들고 가장 가까운 향수를 찾아드립니다.",
           "picks": "내 즐겨찾기", "ph": "향수 검색", "full": "최대 5개입니다. 다른 향수를 추가하려면 하나를 삭제하세요.",
           "none": "아직 즐겨찾기가 없습니다. 아래에서 검색하거나 인기 향수로 시작하세요.", "profile": "나의 향 프로필",
           "results": "추천 향수", "pct": "일치도 {n}%", "like": "{name}와 가장 비슷함", "nothing": "아직 가까운 향수가 없습니다. 데이터베이스는 매주 늘어나니 곧 다시 시도하거나 즐겨찾기를 추가하세요.",
           "noMatch": "데이터베이스에 “{q}”와 일치하는 향수가 없습니다.", "suggest": "인기 향수로 시작하기"},
    "mn": {"nav": "Тохирол", "h": "Өөрийн үнэртнээ ол", "lead": "Дуртай үнэртнээсээ таваас ихгүйг сонго. Бид тэдгээрийн нот, аккордыг нэгтгэн таны үнэрийн профайлыг гаргаж, хамгийн ойр үнэртнүүдийг хайна.",
           "picks": "Таны дуртай", "ph": "Үнэртэн хайх", "full": "Хамгийн ихдээ тав. Өөр нэмэхийн тулд нэгийг хас.",
           "none": "Дуртай үнэртэн алга. Доороос хайх эсвэл алдартайгаас эхэл.", "profile": "Таны үнэрийн профайл",
           "results": "Танд зориулсан үнэртэн", "pct": "Тохирол {n}%", "like": "{name}-д хамгийн ойр", "nothing": "Ойр тохирол алга. Мэдээллийн сан долоо хоног бүр томорч байгаа тул удахгүй дахин оролдох эсвэл өөр дуртайгаа нэм.",
           "noMatch": "“{q}”-д тохирох үнэртэн мэдээллийн санд алга.", "suggest": "Эхлэхэд алдартай"},
    "ro": {"nav": "Potrivire", "h": "Găsește-ți parfumul", "lead": "Alege până la cinci parfumuri pe care le iubești. Le combinăm notele și acordurile în profilul tău olfactiv și căutăm parfumurile cele mai apropiate.",
           "picks": "Preferatele tale", "ph": "Caută un parfum", "full": "Maximum cinci. Elimină unul pentru a adăuga altul.",
           "none": "Încă nu ai preferate. Caută unul mai jos sau începe cu unul popular.", "profile": "Profilul tău olfactiv",
           "results": "Parfumuri pentru tine", "pct": "Potrivire {n}%", "like": "cel mai apropiat de {name}", "nothing": "Încă nu există potriviri apropiate. Baza de date crește în fiecare săptămână: revino curând sau adaugă încă un preferat.",
           "noMatch": "Niciun parfum din baza de date nu se potrivește cu „{q}”.", "suggest": "Populare pentru început"},
    "ru": {"nav": "Подбор", "h": "Найдите свой аромат", "lead": "Выберите до пяти любимых ароматов. Мы объединим их ноты и аккорды в ваш ароматический профиль и найдём самые близкие к нему ароматы.",
           "picks": "Ваши любимые", "ph": "Найти аромат", "full": "Не больше пяти. Удалите один, чтобы добавить другой.",
           "none": "Любимых пока нет. Найдите аромат ниже или начните с популярного.", "profile": "Ваш ароматический профиль",
           "results": "Ароматы для вас", "pct": "Совпадение {n}%", "like": "ближе всего к {name}", "nothing": "Близких совпадений пока нет. База растёт каждую неделю: зайдите позже или добавьте ещё один любимый аромат.",
           "noMatch": "В базе нет аромата, подходящего под «{q}».", "suggest": "Популярные для начала"},
    "sr": {"nav": "Podudaranje", "h": "Pronađi svoj parfem", "lead": "Izaberi do pet parfema koje voliš. Spajamo njihove note i akorde u tvoj mirisni profil i tražimo parfeme koji su mu najbliži.",
           "picks": "Tvoji omiljeni", "ph": "Pretraži parfem", "full": "Najviše pet. Ukloni jedan da dodaš drugi.",
           "none": "Još nema omiljenih. Pretraži ispod ili počni od popularnog.", "profile": "Tvoj mirisni profil",
           "results": "Parfemi za tebe", "pct": "Podudaranje {n}%", "like": "najbliži parfemu {name}", "nothing": "Još nema bliskih podudaranja. Baza raste svake nedelje: probaj uskoro ponovo ili dodaj još jedan omiljeni.",
           "noMatch": "Nijedan parfem u bazi ne odgovara „{q}”.", "suggest": "Popularni za početak"},
    "sv": {"nav": "Matcha", "h": "Hitta din doft", "lead": "Välj upp till fem parfymer du älskar. Vi blandar deras noter och ackord till din doftprofil och letar upp parfymerna som ligger närmast.",
           "picks": "Dina favoriter", "ph": "Sök parfym", "full": "Fem är max. Ta bort en för att lägga till en annan.",
           "none": "Inga favoriter än. Sök en nedan eller börja med en populär.", "profile": "Din doftprofil",
           "results": "Parfymer för dig", "pct": "{n} % matchning", "like": "närmast {name}", "nothing": "Inga nära matchningar än. Databasen växer varje vecka, så försök igen snart eller lägg till en favorit till.",
           "noMatch": "Ingen parfym i databasen matchar ”{q}”.", "suggest": "Populära att börja med"},
    "tr": {"nav": "Eşleştir", "h": "Kokunu bul", "lead": "Sevdiğin en fazla beş parfüm seç. Notalarını ve akorlarını koku profilinde birleştirip ona en yakın parfümleri buluyoruz.",
           "picks": "Favorilerin", "ph": "Parfüm ara", "full": "En fazla beş. Başka bir tane eklemek için birini kaldır.",
           "none": "Henüz favori yok. Aşağıda ara ya da popüler bir parfümle başla.", "profile": "Koku profilin",
           "results": "Senin için parfümler", "pct": "%{n} eşleşme", "like": "en çok {name} parfümüne yakın", "nothing": "Henüz yakın eşleşme yok. Veritabanı her hafta büyüyor; yakında tekrar dene ya da bir favori daha ekle.",
           "noMatch": "Veritabanında “{q}” ile eşleşen parfüm yok.", "suggest": "Başlamak için popüler olanlar"},
    "uk": {"nav": "Підбір", "h": "Знайдіть свій аромат", "lead": "Виберіть до п’яти улюблених ароматів. Ми поєднаємо їхні ноти й акорди у ваш ароматичний профіль і знайдемо найближчі до нього аромати.",
           "picks": "Ваші улюблені", "ph": "Знайти аромат", "full": "Не більше п’яти. Видаліть один, щоб додати інший.",
           "none": "Улюблених поки немає. Знайдіть аромат нижче або почніть із популярного.", "profile": "Ваш ароматичний профіль",
           "results": "Аромати для вас", "pct": "Збіг {n}%", "like": "найближче до {name}", "nothing": "Близьких збігів поки немає. База зростає щотижня: зайдіть пізніше або додайте ще один улюблений аромат.",
           "noMatch": "У базі немає аромату, що відповідає «{q}».", "suggest": "Популярні для початку"},
    "zh": {"nav": "匹配", "h": "找到适合你的香水", "lead": "最多选择五款你喜欢的香水。我们会把它们的香调和香型融合成你的香味档案，并找出最接近的香水。",
           "picks": "你的最爱", "ph": "搜索香水", "full": "最多五款。删除一款后才能添加新的。",
           "none": "还没有最爱。在下方搜索，或从热门香水开始。", "profile": "你的香味档案",
           "results": "为你推荐", "pct": "匹配度 {n}%", "like": "最接近 {name}", "nothing": "暂时没有接近的香水。数据库每周都在增长，请稍后再试或再添加一款最爱。",
           "noMatch": "数据库中没有与“{q}”匹配的香水。", "suggest": "从热门香水开始"},
}


def pick_form(lang, page, ids, inner, cls=""):
    """A GET form to /match or /compare that keeps the chosen ids (p) and adds or removes with its buttons. Forms, not
    links: crawlers follow links, and every combination of perfumes was a new address (2026-12-05, Cloudflare limit)."""
    hidden = f'<input type="hidden" name="p" value="{e(",".join(ids))}">' if ids else ""
    return f'<form{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} action="{P(lang, page)}">{hidden}{inner}</form>'


def pick_rows(con, ps):
    """Perfumes as the "add" buttons of a pick_form."""
    return "".join(f'<li><button name="add" value="{p["id"]}">{pic(con, p, 40)}'
                   f'<span><small>{e(p["brand"])}</small>{e(p["name"])}</span><b aria-hidden="true">+</b></button></li>' for p in ps)


def starters(con, idx, lang, page):
    """On /match and /compare with nothing picked yet: popular perfumes to begin with (buttons, see pick_form)."""
    rows = pick_rows(con, popular(idx, con)[:12])
    return (f'<section aria-labelledby="mstart-h"><h2 class="mstarth" id="mstart-h">{MATCH.get(lang, MATCH["en"])["suggest"]}</h2>'
            + pick_form(lang, page, [], f'<ul class="mlist mstart">{rows}</ul>') + "</section>")


def picker(con, idx, lang, page, ids, q, most, title, start=None, start_label=None, full=""):
    """The perfumes picked on /match or /compare as chips (× removes one) and the free slots, the same on both pages.
    The first free slot opens into a search field with a list under it: `start` (else the most popular perfumes)
    until you type, then what matches (live.js swaps #mhits as you type); the other free slots open it too. Without
    JavaScript the field still searches (a normal form) and the list's buttons add. `full` shows when no slot is left."""
    t, m, c = T[lang], MATCH.get(lang, MATCH["en"]), CMP.get(lang, CMP["en"])
    ps = [idx["byId"][i] for i in ids]
    chips = "".join(f'<li><a class="mchip" href="{P(lang, perfume_path(p))}">{pic(con, p, 40)}<span><small>{e(p["brand"])}</small>{e(p["name"])}</span></a>'
                    + pick_form(lang, page, [i for i in ids if i != p["id"]],
                                f'<button class="mx" aria-label="{c["remove"]}: {e(p["name"])}" title="{c["remove"]}">×</button>')
                    + '</li>' for p in ps)
    free = most - len(ps)
    slots, note = "", "" if free else f'<p class="muted">{full}</p>'
    if free:
        hidden = f'<input type="hidden" name="p" value="{e(",".join(ids))}">' if ids else ""
        form = (f'<form class="listsearch mfind" role="search" action="{P(lang, page)}">{hidden}<input type="search" name="q" value="{e(q)}" '
                f'placeholder="{m["ph"]}" aria-label="{m["ph"]}" maxlength="100" autocomplete="off">'
                f'<button type="submit" aria-label="{t["search"]}"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" '
                f'stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/>'
                f'<path d="m20 20-3.5-3.5"/></svg></button></form>')
        words = catalog.plain(q).split()
        if words:
            hits = sorted((p for p in popular(idx, con) if p["id"] not in ids and matches(p, words, lang)),
                          key=lambda p: match_rank(p, words))[:10]
            head = "" if hits else f'<p class="muted">{m["noMatch"].format(q=e(q))}</p>'
        else:
            hits = [p for p in (popular(idx, con) if start is None else start) if p["id"] not in ids][:30]
            head = f'<p class="mlh">{start_label or FILTERS.get(lang, FILTERS["en"])["popular"]}</p>'
        rows = pick_rows(con, hits)
        hits_html = f'<div id="mhits" aria-live="polite">{head}{pick_form(lang, page, ids, f"<ul class={chr(34)}mlist{chr(34)}>{rows}</ul>")}</div>'
        opener = (f'<summary><b aria-hidden="true">+</b> {c["add"]}</summary>')
        slots = (f'<li class="mslot"><details class="mpick"{" open" if q else ""}>{opener}{form}{hits_html}</details></li>'
                 + "".join(f'<li class="mempty"><button type="button" class="mopen" tabindex="-1" aria-label="{c["add"]}">+</button></li>'
                           for _ in range(free - 1)))
    wide = "" if most == related.MATCH_MAX else f" n{most}"   # /compare: two wide slots, one above each column
    return (f'<section class="mpicks" aria-labelledby="mp-h"><h2 id="mp-h">{title} <small>{len(ps)}/{most}</small></h2>'
            f'<ul class="mchips{wide}">{chips}{slots}</ul>{note}</section>')


def match_path(lang, ids, q=""):
    qs = [f"p={','.join(ids)}"] if ids else []
    if q:
        qs.append(f"q={urllib.parse.quote_plus(q)}")
    return P(lang, "/match") + ("?" + "&amp;".join(qs) if qs else "")


def match_page(con, query, lang="en", prices=None):
    """/match?p=id,id&q=…: your favourites (up to related.MATCH_MAX published perfumes), a search to add one, your
    blended scent profile, and the published perfumes closest to it. Forms and links only, like /compare."""
    t, m, c = T[lang], MATCH.get(lang, MATCH["en"]), CMP.get(lang, CMP["en"])
    qs = urllib.parse.parse_qs(query)
    idx = index(con)
    ids = []
    for i in (qs.get("p") or [""])[0].split(","):
        i = i.strip().lower()
        if i in idx["byId"] and i not in ids:
            ids.append(i)
    ids = ids[:related.MATCH_MAX]
    add_id = str((qs.get("add") or [""])[0]).strip().lower()   # from the dropdown without JavaScript
    if add_id in idx["byId"] and add_id not in ids and len(ids) < related.MATCH_MAX:
        ids.append(add_id)
    q = " ".join(str((qs.get("q") or [""])[0]).split())[:100]
    ps = [idx["byId"][i] for i in ids]
    parts = [picker(con, idx, lang, "/match", ids, q, related.MATCH_MAX, m["picks"], full=m["full"])]
    if ps:
        notes, accs = related.taste(ps)
        acc = shares(sorted(accs.items(), key=lambda kv: -kv[1])[:8])
        top = [k for k, _ in sorted(notes.items(), key=lambda kv: -kv[1]) if k in idx["notes"]][:8]
        prof = (f'<section class="mprofile" aria-labelledby="mprof-h"><h2 id="mprof-h">{m["profile"]}</h2>'
                + (accord_strip(acc) if acc else "")
                + ('<ul class="cacc macc">' + "".join(f'<li><i style="--c:{accords.COLOURS[a][0]}"></i>{e(accords.name(a, lang))} <small>{v}%</small></li>'
                                                     for a, v in acc[:6]) + "</ul>" if acc else "")
                + ('<ul class="mnotes">' + "".join(f'<li><a href="{P(lang, note_path(k))}">{e(note_name(k, lang))}</a></li>' for k in top) + "</ul>" if top else "")
                + "</section>")
        parts.append(prof)
        found = related.match(idx["perfumes"], ids)[:related.MATCH_SHOW]
        if found:
            names = {p["id"]: p["name"] for p in ps}
            rows = "".join(
                f'<li class="mres"><p class="mwhy"><b>{m["pct"].format(n=round(s * 100))}</b>'
                f'<span class="mbar" aria-hidden="true"><i style="width:{round(s * 100)}%"></i></span>'
                f'<span>{e(m["like"].format(name=names[near]))}'
                + (f'</span><span class="msh">{", ".join(e(note_name(k, lang)) for k in shared[:3])}' if shared else "")
                + f'</span></p>{card(con, idx["byId"][j], prices, lang)}</li>'
                for j, s, shared, near in found if j in idx["byId"])
            parts.append(f'<section aria-labelledby="mres-h"><h2 id="mres-h">{m["results"]}</h2><ul class="mresults">{rows}</ul></section>')
        else:
            parts.append(f'<p class="muted">{m["nothing"]}</p>')
    else:
        parts.append(starters(con, idx, lang, "/match"))
    title = m["h"] + (": " + ", ".join(p["name"] for p in ps) if ps else "")
    body = f'{back(lang)}<h1>{e(m["h"])}</h1><p class="lead">{m["lead"]}</p>{"".join(parts)}'
    return frame(lang, f"{title} | Fragrance Notes", m["lead"], "/match", body, noindex=bool(ids or q), script=True)


def sitemap(con, lang=None):
    """/sitemap.xml: an index of one sitemap per language in INDEX_LANGS (/sitemap-de.xml …). No /vs pages (noindex)."""
    if lang is None:
        maps = "".join(f"<sitemap><loc>{BASE}/sitemap-{l}.xml</loc></sitemap>\n" for l in INDEX_LANGS)
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                + maps + "</sitemapindex>\n")
    idx = index(con)
    paths = (["/", "/database", "/notes", "/brands", "/match"] + [perfume_path(p) for p in idx["perfumes"]]
             + [note_path(k) for k in sorted(idx["notes"])] + [brand_path(b["name"]) for b in idx["brands"].values()])
    urls = "".join(
        f"<url><loc>{e(BASE + P(lang, u))}</loc>"
        + "".join(f'<xhtml:link rel="alternate" hreflang="{a}" href="{e(BASE + P(a, u))}"/>' for a in INDEX_LANGS)
        + "</url>\n" for u in paths)
    if lang == "en":   # the static English-only pages in site/ (no other languages, so no alternates)
        urls += "".join(f"<url><loc>{BASE}{u}</loc></url>\n" for u in ("/extension", "/privacy"))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + urls + "</urlset>\n")


# ---------- /vs: fixed pages for perfumes that smell alike ("Sauvage vs Bleu de Chanel"), linked on perfume pages; noindex ----------
VS_PER = 3   # each perfume with its 3 closest matches from "Smells similar"


def vs_pairs(idx):
    """The pairs that get a link to their /vs page: (smaller id, larger id). Kept on the cached index, so worked out once an hour."""
    if "vs" not in idx:
        idx["vs"] = {tuple(sorted((p["id"], j))) for p in idx["perfumes"]
                     for j, *_ in idx["similar"].get(p["id"], [])[:VS_PER] if j in idx["byId"]}
    return idx["vs"]


# Texts of the /vs pages, all languages here (test_pages checks every language has them, with the same placeholders).
VS_T = {
    "en": ("{a} vs {b}: notes and prices compared", "{a} or {b}? Their notes, main accords, votes and prices side by side. Notes they share are highlighted.", "Compare with another perfume", "Side by side"),
    "nl": ("{a} vs {b}: geurnoten en prijzen vergeleken", "{a} of {b}? Hun geurnoten, hoofdakkoorden, stemmen en prijzen naast elkaar. Gedeelde noten zijn gemarkeerd.", "Vergelijk met een ander parfum", "Naast elkaar"),
    "de": ("{a} vs {b}: Duftnoten und Preise im Vergleich", "{a} oder {b}? Duftnoten, Hauptakkorde, Stimmen und Preise nebeneinander. Gemeinsame Noten sind hervorgehoben.", "Mit einem anderen Duft vergleichen", "Im Vergleich"),
    "fr": ("{a} vs {b} : notes et prix comparés", "{a} ou {b} ? Leurs notes, accords principaux, votes et prix côte à côte. Les notes communes sont mises en avant.", "Comparer avec un autre parfum", "Côte à côte"),
    "es": ("{a} vs {b}: notas y precios comparados", "¿{a} o {b}? Sus notas, acordes principales, votos y precios lado a lado. Las notas que comparten se destacan.", "Comparar con otro perfume", "Lado a lado"),
    "it": ("{a} vs {b}: note e prezzi a confronto", "{a} o {b}? Note, accordi principali, voti e prezzi uno accanto all’altro. Le note in comune sono evidenziate.", "Confronta con un altro profumo", "A confronto"),
    "pt": ("{a} vs {b}: notas e preços comparados", "{a} ou {b}? As notas, acordes principais, votos e preços lado a lado. As notas em comum ficam destacadas.", "Comparar com outro perfume", "Lado a lado"),
    "pl": ("{a} vs {b}: porównanie nut i cen", "{a} czy {b}? Nuty, główne akordy, głosy i ceny obok siebie. Wspólne nuty są wyróżnione.", "Porównaj z innymi perfumami", "Obok siebie"),
    "cs": ("{a} vs {b}: srovnání not a cen", "{a}, nebo {b}? Noty, hlavní akordy, hlasy a ceny vedle sebe. Společné noty jsou zvýrazněné.", "Porovnat s jiným parfémem", "Vedle sebe"),
    "ro": ("{a} vs {b}: note și prețuri comparate", "{a} sau {b}? Notele, acordurile principale, voturile și prețurile alăturate. Notele comune sunt evidențiate.", "Compară cu alt parfum", "Alăturate"),
    "hu": ("{a} vs {b}: jegyek és árak összehasonlítva", "{a} vagy {b}? Jegyeik, fő akkordjaik, szavazataik és áraik egymás mellett. A közös jegyek ki vannak emelve.", "Összehasonlítás egy másik parfümmel", "Egymás mellett"),
    "sv": ("{a} vs {b}: noter och priser jämförda", "{a} eller {b}? Noter, huvudackord, röster och priser sida vid sida. Gemensamma noter är markerade.", "Jämför med en annan parfym", "Sida vid sida"),
    "el": ("{a} vs {b}: σύγκριση νοτών και τιμών", "{a} ή {b}; Νότες, κύρια ακόρντα, ψήφοι και τιμές δίπλα δίπλα. Οι κοινές νότες επισημαίνονται.", "Σύγκριση με άλλο άρωμα", "Δίπλα δίπλα"),
    "tr": ("{a} vs {b}: notalar ve fiyatlar karşılaştırması", "{a} mı {b} mi? Notalar, ana akorlar, oylar ve fiyatlar yan yana. Ortak notalar vurgulanır.", "Başka bir parfümle karşılaştır", "Yan yana"),
    "ru": ("{a} vs {b}: сравнение нот и цен", "{a} или {b}? Ноты, основные аккорды, голоса и цены рядом. Общие ноты выделены.", "Сравнить с другим ароматом", "Рядом"),
    "uk": ("{a} vs {b}: порівняння нот і цін", "{a} чи {b}? Ноти, основні акорди, голоси та ціни поруч. Спільні ноти виділено.", "Порівняти з іншим ароматом", "Поруч"),
    "sr": ("{a} vs {b}: poređenje nota i cena", "{a} ili {b}? Note, glavni akordi, glasovi i cene jedni pored drugih. Zajedničke note su istaknute.", "Uporedi sa drugim parfemom", "Jedan pored drugog"),
    "mn": ("{a} vs {b}: нот ба үнийн харьцуулалт", "{a} уу, {b} уу? Нот, гол аккорд, санал болон үнийг зэрэгцүүлэв. Нийтлэг нотуудыг тодруулсан.", "Өөр үнэртэнтэй харьцуулах", "Зэрэгцүүлэн"),
    "ar": ("{a} مقابل {b}: مقارنة النوتات والأسعار", "{a} أم {b}؟ النوتات والأكوردات الرئيسية والأصوات والأسعار جنبًا إلى جنب. النوتات المشتركة مميزة.", "قارن بعطر آخر", "جنبًا إلى جنب"),
    "he": ("{a} מול {b}: השוואת תווים ומחירים", "{a} או {b}? התווים, האקורדים העיקריים, ההצבעות והמחירים זה לצד זה. תווים משותפים מודגשים.", "השוו לבושם אחר", "זה לצד זה"),
    "zh": ("{a} vs {b}：香调与价格对比", "{a} 还是 {b}？并排查看它们的香调、主要香调、投票和价格。共同的香调已高亮。", "与另一款香水比较", "并排对比"),
    "ja": ("{a} vs {b}：ノートと価格を比較", "{a}と{b}、どちら？ノート、メインアコード、投票、価格を並べて比較。共通のノートは強調表示。", "別の香水と比較", "並べて比較"),
    "ko": ("{a} vs {b}: 노트와 가격 비교", "{a}, {b} 중 어느 쪽? 노트, 주요 어코드, 투표, 가격을 나란히 비교합니다. 공통 노트는 강조됩니다.", "다른 향수와 비교", "나란히 비교"),
}


def vs_text(lang):
    return dict(zip(("vsTitle", "vsLead", "vsMore", "vsCmp"), VS_T.get(lang, VS_T["en"])))


def vs_links(idx, p, others, lang):
    """Under "Smells similar": links to the /vs pages of this perfume with the similar ones that have one."""
    pairs = vs_pairs(idx)
    links = [f'<a href="{P(lang, vs_path(p, q))}">{e(p["name"])} vs {e(q["name"])}</a>'
             for q in others if tuple(sorted((p["id"], q["id"]))) in pairs]
    return f'<p class="vslinks"><b>{vs_text(lang)["vsCmp"]}:</b> {", ".join(links)}</p>' if links else ""


def vs_path(a, b):
    a, b = sorted((a, b), key=lambda p: p["id"])
    return f"/vs/{a['id']}-{b['id']}-{slug(a['brand'] + ' ' + a['name'])}-vs-{slug(b['brand'] + ' ' + b['name'])}"

# ---------- /compare: two published perfumes side by side (three until 2026-12-06) ----------
CMP_MAX = 2
CMP = {
    "en": {"nav": "Compare", "h": "Compare perfumes", "picks": "Perfumes to compare", "lead": "Put two perfumes from the database side by side. Notes they share are highlighted.",
           "add": "Add a perfume", "remove": "Remove", "full": "Two is the most. Remove one to add another.",
           "suggest": "Suggestions", "shared": "Notes they share",
           "accords": "Main accords", "price": "Lowest price", "noPrice": "No prices yet", "noVotes": "No votes yet",
           "btn": "Compare"},
    "nl": {"nav": "Vergelijken", "h": "Parfums vergelijken", "picks": "Te vergelijken parfums", "lead": "Zet twee parfums uit de database naast elkaar. Noten die ze delen zijn gemarkeerd.",
           "add": "Parfum toevoegen", "remove": "Verwijderen", "full": "Twee is het maximum. Verwijder er een om een ander toe te voegen.",
           "suggest": "Suggesties", "shared": "Noten die ze delen",
           "accords": "Hoofdakkoorden", "price": "Laagste prijs", "noPrice": "Nog geen prijzen", "noVotes": "Nog geen stemmen",
           "btn": "Vergelijken"},
    "de": {"nav": "Vergleichen", "h": "Düfte vergleichen", "picks": "Düfte im Vergleich", "lead": "Zwei Düfte aus der Datenbank nebeneinander. Gemeinsame Noten sind hervorgehoben.",
           "add": "Duft hinzufügen", "remove": "Entfernen", "full": "Zwei sind das Maximum. Entferne einen, um einen anderen hinzuzufügen.",
           "suggest": "Vorschläge", "shared": "Gemeinsame Noten",
           "accords": "Hauptakkorde", "price": "Niedrigster Preis", "noPrice": "Noch keine Preise", "noVotes": "Noch keine Stimmen",
           "btn": "Vergleichen"},
    "fr": {"nav": "Comparer", "h": "Comparer des parfums", "picks": "Parfums à comparer", "lead": "Placez deux parfums de la base côte à côte. Les notes communes sont mises en avant.",
           "add": "Ajouter un parfum", "remove": "Retirer", "full": "Deux au maximum. Retirez-en un pour en ajouter un autre.",
           "suggest": "Suggestions", "shared": "Notes communes",
           "accords": "Accords principaux", "price": "Prix le plus bas", "noPrice": "Pas encore de prix", "noVotes": "Pas encore de votes",
           "btn": "Comparer"},
    "es": {"nav": "Comparar", "h": "Comparar perfumes", "picks": "Perfumes para comparar", "lead": "Pon dos perfumes de la base de datos uno al lado del otro. Las notas que comparten se destacan.",
           "add": "Añadir un perfume", "remove": "Quitar", "full": "Dos es el máximo. Quita uno para añadir otro.",
           "suggest": "Sugerencias", "shared": "Notas en común",
           "accords": "Acordes principales", "price": "Precio más bajo", "noPrice": "Aún no hay precios", "noVotes": "Aún no hay votos",
           "btn": "Comparar"},
    "it": {"nav": "Confronta", "h": "Confronta profumi", "picks": "Profumi da confrontare", "lead": "Metti due profumi del database uno accanto all’altro. Le note in comune sono evidenziate.",
           "add": "Aggiungi un profumo", "remove": "Rimuovi", "full": "Al massimo due. Rimuovine uno per aggiungerne un altro.",
           "suggest": "Suggerimenti", "shared": "Note in comune",
           "accords": "Accordi principali", "price": "Prezzo più basso", "noPrice": "Ancora nessun prezzo", "noVotes": "Ancora nessun voto",
           "btn": "Confronta"},
    "pt": {"nav": "Comparar", "h": "Comparar perfumes", "picks": "Perfumes a comparar", "lead": "Coloque dois perfumes da base de dados lado a lado. As notas em comum ficam destacadas.",
           "add": "Adicionar um perfume", "remove": "Remover", "full": "Dois é o máximo. Remova um para adicionar outro.",
           "suggest": "Sugestões", "shared": "Notas em comum",
           "accords": "Acordes principais", "price": "Preço mais baixo", "noPrice": "Ainda sem preços", "noVotes": "Ainda sem votos",
           "btn": "Comparar"},
    "pl": {"nav": "Porównaj", "h": "Porównaj perfumy", "picks": "Zapachy do porównania", "lead": "Zestaw obok siebie dwa zapachy z bazy. Wspólne nuty są wyróżnione.",
           "add": "Dodaj perfumy", "remove": "Usuń", "full": "Maksymalnie dwa. Usuń jeden, aby dodać inny.",
           "suggest": "Propozycje", "shared": "Wspólne nuty",
           "accords": "Główne akordy", "price": "Najniższa cena", "noPrice": "Brak cen", "noVotes": "Brak głosów",
           "btn": "Porównaj"},
}


def compare_button(lang, ids, label):
    """"⇄ Compare" as a GET form, not a link: crawlers don't submit forms, so they can't walk /compare addresses
    (CLAUDE.md crawl safety; Cloudflare also challenges /compare?… requests that don't come from the site itself)."""
    return (f'<form class="hacts" action="{P(lang, "/compare")}" method="get">'
            f'<button class="btn ghost" name="p" value="{e(",".join(ids))}">⇄ {label}</button></form>')


def compare_page(con, query, lang="en", prices=None, fixed=None):
    """Two published perfumes side by side (?p=id,id), picked the way /match picks them (picker: chips with a ×, a
    free slot that opens into a search with a list; ?q=, ?add=). Only perfumes with a page: their notes are
    confirmed, so the comparison means something. `fixed` (two ids) makes it a /vs page: the same columns, its own
    title and address, and a button to the free compare page."""
    t, c = T[lang], CMP.get(lang, CMP["en"])
    qs = urllib.parse.parse_qs("" if fixed else query)
    idx = index(con)
    ids = list(fixed or [])
    for i in (qs.get("p") or [""])[0].split(","):
        i = i.strip().lower()
        if i in idx["byId"] and i not in ids:
            ids.append(i)
    ids = ids[:CMP_MAX]
    add_id = str((qs.get("add") or [""])[0]).strip().lower()   # a button from the add list
    if add_id in idx["byId"] and add_id not in ids and len(ids) < CMP_MAX:
        ids.append(add_id)
    q = " ".join(str((qs.get("q") or [""])[0]).split())[:100]
    ps = [idx["byId"][i] for i in ids]
    conf = [{n["en"] for tr in p["notes"].values() for n in tr if n["confirmed"] and n.get("en")} for p in ps]
    shared = set().union(*[a & b for k, a in enumerate(conf) for b in conf[k + 1:]]) if len(conf) > 1 else set()

    def col(p):
        acc = shares(accords.main_accords(p))
        tiers = []
        for tier, label, _ in t["tiers"]:
            items = [n for n in p["notes"][tier] if n["confirmed"]]
            if items:
                lis = "".join(f'<li{" class=" + chr(34) + "sh" + chr(34) if n.get("en") in shared else ""}>'
                              f'{e(note_name(n["en"], lang) if n.get("en") else n["name"])}</li>' for n in items)
                tiers.append(f'<div class="ct"><h4>{label}</h4><ul>{lis}</ul></div>')
        s = votes.summary(con, p["id"])
        if s["voters"]:
            r = s["rating"]
            rows = [f'<p class="cscore"><b>{r["avg"]:.1f}</b> <span aria-hidden="true">{"★" * round(r["avg"]) + "☆" * (5 - round(r["avg"]))}</span>'
                    f' <span class="muted">{t["votedBy"](s["voters"])}</span></p>'] if r["n"] else []
            for f, labels in t["scale"].items():
                x = s[f]
                if x["n"]:
                    rows.append(f'<p><span class="muted">{t["r"][f]}:</span> {e(labels[x["dist"].index(max(x["dist"]))].split(" (")[0])}</p>')
            vhtml = "".join(rows)
        else:
            vhtml = f'<p class="muted">{c["noVotes"]}</p>'
        st = prices(p["id"]) if prices else None
        best = best_prices(st)
        if best:
            m, low, *_ = min(best, key=lambda r: (abs(r[0] - 100), r[0]))
            phtml = f'<p><b>{e(money(low, st.get("currency"), lang))}</b> <span class="muted">{e(ml(m))}</span></p>'
        else:
            phtml = f'<p class="muted">{c["noPrice"]}</p>'
        accs = "".join(f'<li><i style="--c:{accords.COLOURS[a][0]}"></i>{e(accords.name(a, lang))} <small>{v}%</small></li>' for a, v in acc[:5])
        return (f'<article class="ccol"><a class="chead" href="{P(lang, perfume_path(p))}">{pic(con, p, 120)}<span class="h">{e(p["brand"])}</span>'
                f'<span class="n">{e(p["name"])}</span><span class="c">{e(conc_name(p))}</span></a>'
                f'{accord_strip(acc) if acc else "<div></div>"}'   # always six parts: they line up with the other column
                f'<section><h3>{c["accords"]}</h3><ul class="cacc">{accs}</ul></section>'
                f'<section><h3>{t["notes"]}</h3>{"".join(tiers)}</section>'
                f'<section><h3>{t["voteH"]}</h3>{vhtml}</section>'
                f'<section><h3>{c["price"]}</h3>{phtml}</section></article>')

    parts = []
    if not fixed:
        # Picked like on /match (picker): the list starts with what smells like the first one, then the most popular.
        sim = [idx["byId"][j] for j, *_ in idx["similar"].get(ids[0], []) if j in idx["byId"]] if ids else []
        start = list({p["id"]: p for p in sim + popular(idx, con)}.values()) if sim else None
        parts.append(picker(con, idx, lang, "/compare", ids, q, CMP_MAX, c["picks"], start,
                            c["suggest"] if sim else None, c["full"]))
    if ps:
        if shared:
            parts.append(f'<p class="cshared"><b>{c["shared"]}:</b> '
                         + ", ".join(e(note_name(k, lang)) for k in sorted(shared, key=lambda k: note_name(k, lang))) + "</p>")
        # One chosen: the place of the second column says where it goes, and opens the picker (live.js; without
        # JavaScript it jumps up to it).
        nxt = (f'<a class="ccol cnext" href="#mp-h"><b aria-hidden="true">+</b> {c["add"]}</a>'
               if len(ps) < CMP_MAX and not fixed else "")
        parts.append(f'<div class="cgrid n2">{"".join(col(p) for p in ps)}{nxt}</div>')
        if fixed:
            parts.append(compare_button(lang, ids, vs_text(lang)["vsMore"]))
    else:
        parts.append(starters(con, idx, lang, "/compare"))
    if fixed:
        a, b = ps
        by = lambda p: t["by"].format(name=p["name"], brand=p["brand"])
        h1, path = f'{a["name"]} vs {b["name"]}', vs_path(a, b)
        lead = vs_text(lang)["vsLead"].format(a=by(a), b=by(b))
        body = f'{back(lang)}<h1>{e(h1)}</h1><p class="lead">{e(lead)}</p>{"".join(parts)}'
        trail = crumbs(lang, [(a["brand"], brand_path(a["brand"])), (a["name"], perfume_path(a)), (h1, path)])
        return frame(lang, vs_text(lang)["vsTitle"].format(a=a["name"], b=b["name"]) + " | Fragrance Notes", lead, path, body,
                     noindex=True, jsonld=trail)
    title = c["h"] + (": " + " · ".join(p["name"] for p in ps) if ps else "")
    body = f'{back(lang)}<h1>{e(c["h"])}</h1><p class="lead">{c["lead"]}</p>{"".join(parts)}'
    return frame(lang, f"{title} | Fragrance Notes", c["lead"], "/compare", body, noindex=True, script=True)


def vs_page(con, a_id, b_id, lang="en", prices=None):
    """(path, html) for two different published perfumes, also when they're no longer a linked pair (old addresses)."""
    idx = index(con)
    pair = tuple(sorted((a_id, b_id)))
    return vs_path(idx["byId"][pair[0]], idx["byId"][pair[1]]), compare_page(con, "", lang, prices, fixed=pair)



def route(con, path, query, prices, voter=None):
    """(status, html or None, redirect target or None) for a page path, in either language."""
    lang = "en"
    m = re.match(r"/([a-z]{2})(?=/|$)", path)
    if m and m.group(1) in LANGS and m.group(1) != "en":
        lang, path = m.group(1), path[3:] or "/"
    state = (urllib.parse.parse_qs(query).get("vote") or [None])[0]
    m = re.fullmatch(r"/perfume/([0-9a-f]{12})/rate", path)
    if m:
        r = rate_page(con, m.group(1), lang, state, voter)
        if not r and (new := catalog.moved_to(con, m.group(1))):
            return 301, None, P(lang, f"/perfume/{new}/rate")
        if not r:
            return 404, not_found(lang, con, prices), None
        return (301, None, P(lang, r[0])) if r[0] else (200, r[1], None)
    if path in ("/", ""):
        return 200, home_page(con, prices, lang), None
    if path in ("/brands", "/brands/"):
        return 200, brands_page(con, lang), None
    if path in ("/database", "/database/"):
        qs = urllib.parse.parse_qs(query)

        def number(k, default):
            try:
                return int((qs.get(k) or [default])[0])
            except ValueError:
                return default
        return 200, database_page(con, prices, lang, number("show", SHOW_STEPS[0]), number("page", 1),
                                  (qs.get("q") or [""])[0], {k: (qs.get(k) or [""])[0] for k in FILTER_KEYS}), None
    if path == "/database/search":
        q = (urllib.parse.parse_qs(query).get("q") or [""])[0]
        return 200, search_page(con, q, lang, prices), None
    if path in ("/compare", "/compare/"):
        return 200, compare_page(con, query, lang, prices), None
    if path in ("/match", "/match/"):
        return 200, match_page(con, query, lang, prices), None
    if path in ("/notes", "/notes/"):
        return 200, notes_page(con, lang), None
    m = re.fullmatch(r"/vs/([0-9a-f]{12})-([0-9a-f]{12})(?:-[a-z0-9-]*)?", path)
    if m:
        idx = index(con)
        # An id that merged into another perfume: that one's.
        a, b = (i if i in idx["byId"] else catalog.moved_to(con, i) for i in m.groups())
        if a in idx["byId"] and b in idx["byId"]:
            if a == b:   # the two merged into one perfume
                return 301, None, P(lang, perfume_path(idx["byId"][a]))
            r = vs_page(con, a, b, lang, prices)
            return (301, None, P(lang, r[0])) if path != r[0] else (200, r[1], None)
        return 404, not_found(lang, con, prices), None
    m = re.fullmatch(r"/perfume/([0-9a-f]{12})(?:-[a-z0-9-]*)?", path)
    if m and (r := perfume_page(con, m.group(1), prices, lang, state, voter)):
        return (301, None, P(lang, r[0])) if path != r[0] else (200, r[1], None)
    # An id that merged into another perfume: on to that one's page (or its rate page when it has none).
    if m and (new := catalog.moved_to(con, m.group(1))):
        p = index(con)["byId"].get(new)
        return 301, None, P(lang, perfume_path(p) if p else f"/perfume/{new}/rate")
    m = re.fullmatch(r"/note/([a-z0-9-]{1,60})", path)
    if m and (r := note_page(con, m.group(1), lang)):
        return 200, r[1], None
    m = re.fullmatch(r"/brand/([a-z0-9-]{1,80})", path)
    if m and (r := brand_page(con, m.group(1), lang)):
        return 200, r[1], None
    return 404, not_found(lang, con, prices), None


def _has(con, table):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


# ---------- the other languages of the extension (langs/<code>.json) ----------
# The extension speaks 23 languages; the site's first 8 are in this file and pages_i18n.py, the rest are one JSON file
# each in langs/. A file holds the same texts as the English tables (T, HOME, SCALES, REGION_T, …); what it leaves
# out stays English. Texts with a number are lists of plural forms, picked by plural_form() below.
LANG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "langs")
RTL = {"ar", "he"}
# Languages that write 1.234,56 (the others 1,234.56).
COMMA_DECIMAL = {"nl", "de", "fr", "es", "it", "pt", "pl", "cs", "ro", "hu", "sv", "el", "tr", "ru", "uk", "sr"}


def plural_form(lang, n):
    """Which of a language's plural forms goes with n (a simplified CLDR rule)."""
    if lang in ("zh", "ja", "ko"):
        return 0
    if lang in ("ru", "uk", "sr"):
        return 0 if n % 10 == 1 and n % 100 != 11 else 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2
    if lang == "cs":
        return 0 if n == 1 else 1 if 2 <= n <= 4 else 2
    if lang == "ro":
        return 0 if n == 1 else 1 if n == 0 or 1 <= n % 100 <= 19 else 2
    if lang == "ar":
        return 0 if n == 1 else 1 if n == 2 else 2 if 3 <= n % 100 <= 10 else 3
    return 0 if n == 1 else 1


def _plural(lang, forms):
    forms = [forms] if isinstance(forms, str) else list(forms)
    return lambda n: forms[min(plural_form(lang, n), len(forms) - 1)].format(n=n)


def load_languages(folder=LANG_DIR):
    global LANGS
    try:
        files = sorted(f for f in os.listdir(folder) if re.fullmatch(r"[a-z]{2}\.json", f))
    except OSError:
        return
    for f in files:
        lang = f[:2]
        if lang in T:
            continue
        with open(os.path.join(folder, f), encoding="utf-8") as fh:
            d = json.load(fh)
        t = dict(T["en"])
        for k, v in d.get("T", {}).items():
            if callable(T["en"].get(k)):
                t[k] = _plural(lang, v)
            elif k == "tiers":
                t[k] = tuple((key, *v[key]) for key, _, _ in T["en"]["tiers"])
            elif isinstance(T["en"].get(k), dict):
                t[k] = {**T["en"][k], **v}
            else:
                t[k] = v
        t["scale"] = {**T["en"]["scale"], **d.get("SCALES", {})}
        T[lang] = t
        HOME[lang] = {**HOME["en"], **d.get("HOME", {})}
        REGION_T[lang] = tuple(d.get("REGION_T") or REGION_T["en"])
        for table, key in ((BY_BRAND, "BY_BRAND"), (OFFICIAL, "OFFICIAL"), (SHOW, "SHOW")):
            table[lang] = d.get(key) or table["en"]
        PAGER[lang] = tuple(d.get("PAGER") or PAGER["en"])
        CMP[lang] = {**CMP["en"], **d.get("CMP", {})}
        accords.NAMES[lang] = {**accords.NAMES["en"], **d.get("ACCORDS", {})}
        if lang not in LANGS:
            LANGS = LANGS + (lang,)


load_languages()


# ---------- note names and descriptions in other languages (langs/notes_<code>.json) ----------
# {"names": {English key: name}, "texts": {English key: {"h": hash of the English text, "s": smell, "o": origin}}}.
# A translation is only used while the English text is still the one it was made from (text_hash): after a
# change the page shows the new English until the translation is redone.
NOTE_I18N = {}


def text_hash(text):
    return hashlib.sha1(((text.get("smell") or "") + "\n" + (text.get("origin") or "")).encode()).hexdigest()[:10]


def load_note_languages(folder=LANG_DIR):
    try:
        files = sorted(f for f in os.listdir(folder) if re.fullmatch(r"notes_[a-z]{2}\.json", f))
    except OSError:
        return
    for f in files:
        with open(os.path.join(folder, f), encoding="utf-8") as fh:
            NOTE_I18N[f[6:8]] = json.load(fh)


def note_text(key, lang="en"):
    """The note's description, with this language's translation as smell_<lang>/origin_<lang> when there is one for the
    current English text: from note_texts.json itself or from langs/notes_<lang>.json."""
    text = TEXTS.get(key)
    if not text or lang == "en" or text.get(f"smell_{lang}"):
        return text
    tr = NOTE_I18N.get(lang, {}).get("texts", {}).get(key)
    if tr and tr.get("h") == text_hash(text):
        return {**text, f"smell_{lang}": tr["s"], f"origin_{lang}": tr.get("o", "")}
    return text


load_note_languages()
