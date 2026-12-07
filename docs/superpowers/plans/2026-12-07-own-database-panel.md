# The panel without Fragrantica: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The extension panel gets everything from the Fragrance Notes API (database → the shop page's own notes →
a Fragrantica search link), with no hidden window, and favourites, alerts and prices keyed by our own ids.

**Architecture:** The server's anonymous `GET /catalog/lookup` grows into the panel's single data source (votes,
estimated "when to wear", similar, photos, labels, and a name key for unknown perfumes); prices accept our ids next
to Fragrantica numbers. In the extension, background.js asks the API, turns the answer into the panel's existing
data shape with the pure `FN.panelData` (settings.js), inlines the pictures, and content.js renders it as today.

**Tech Stack:** Python 3 stdlib server (app.py, unittest over HTTP, SQLite); Manifest V3 extension (plain JS, Chrome
+ Firefox from one zip).

**Spec:** `docs/superpowers/specs/2026-12-07-own-database-panel-design.md`

## Global Constraints

- The extension never fetches Fragrantica, Bing or fimgs.net; the only Fragrantica use is a link the user clicks.
- `GET /catalog/lookup` stays anonymous: no install id, nothing stored, the query never logged (log_request prints
  the path only). The same for the panel's search (`/catalog/search`).
- Facts and prices stay opt-in and off by default; nothing new is sent without opt-in beyond anonymous lookups/search.
- manifest.json: content_scripts `matches` are frozen; no permission with an install warning may be added (removing
  is fine). Version `2.0.0`.
- Old clients (1.3–1.5) keep working: Fragrantica numbers stay valid in `POST /prices`, `GET /prices/{n}`, facts.
- The panel shows a database perfume only with `FN.OWN_MIN_CONFIRMED` (3) confirmed notes, the 1.5 rule; below that,
  notes come from the shop page and the rest (id, votes, similar, prices) from the database.
- Data shown from the database credits it: footer "Data: Fragrance Notes (ODbL), incl. Open Beauty Facts".
- After editing extension files: `node --check <file>` on each; tell Tygo to reload the extension (↻).
- Server deploy: `deploy.sh` (backup, all `test_*.py` in the new image, restart only when all pass); test output to
  files, never a pipe that decides the exit code. Commit, push and deploy without asking (auto-deploy permission);
  ask before deleting data.
- PRIVACY.md and site/privacy.html change together.

## Review Focus

1. A favourite saved under a Fragrantica number the database doesn't know: it stays in the list, opens by name, can
   still be removed. (Task 7 test: migration keeps it.)
2. A perfume whose database id moved (catalog_moved): prices stored under the old id still count. (Task 2 test.)
3. A brand + name that fits two perfumes (Guilty for men and women): the lookup returns no perfume, never the wrong
   one, and the panel falls to the shop's notes. (Task 1 test.)
4. A shop page that lists notes without tiers (only `mentioned`): step 2 shows them as one untiered list instead of
   "Not in Fragrance Notes yet". (Task 4 test.)
5. An old client posting price 64501 for a perfume new clients post as its database id: the site page and both
   clients see one combined set of prices. (Task 2 test.)

## How to run the checks

- Server tests (Windows has no Python; they run on ubuntu-t in a throwaway container):
  `tar cf - -C server . | ssh tygo@ubuntu-t 'rm -rf /tmp/fn-t && mkdir /tmp/fn-t && tar xf - -C /tmp/fn-t && cd /tmp/fn-t && docker run --rm -v /tmp/fn-t:/app -w /app fragrance-api:local python TESTFILE > /tmp/fn-t.log 2>&1; echo exit=$?; tail -15 /tmp/fn-t.log'`
  Expected: `exit=0` and `OK` at the end.
- Extension unit test: `node tests/panel-data.test.js` → prints `panel-data: all passed`.
- Syntax: `node --check <file>` → no output.

---

### Task 1: Server: the lookup answers with everything the panel shows

**Files:**
- Create: `server/panel_api.py`
- Modify: `server/app.py` (the `/catalog/lookup` handler near line 1001; `/photo/` responses)
- Test: `server/test_pages.py` (its fixtures already have a published perfume, Stronger With You Intensely, and an
  unpublished Gucci Guilty for women)

**Interfaces:**
- Produces:
  - `panel_api.WEAR: dict[str, tuple[float, float, float, float, float, float]]` — accord → weights for
    (winter, spring, summer, fall, day, night).
  - `panel_api.wear(p: dict) -> list[dict] | None` — `[{"key": "winter", "n": 41}, …]` in the order winter, spring,
    summer, fall, day, night; the 4 season `n` sum to 100, day + night sum to 100 (rounded so they do); None when
    `accords.main_accords(p)` is empty.
  - `panel_api.name_key(brand: str, name: str, conc: str = "", gender: str = "") -> str | None` —
    `"{bk}|{nk}|{conc}|{g}"` with `catalog.brand_key`, `catalog.name_key`, `catalog.gender_tail` exactly as
    `catalog.lookup` does; conc kept only if in `("extrait","parfum","edp","edt","edc")`; g = gender if `m`/`f`,
    else the implied one, else `""`; None without a brand or name key.
  - `panel_api.enrich(con, p: dict, lang: str) -> dict` — p plus: `photo` (absolute url or None), `url` (site url
    when published, else None), `votes` (below), `wear` (wear(p)), `similar` (≤3 of
    `{"id","name","brand","url","photo"}`, published perfumes only, from `pages.index(con)["similar"]`), `labels`
    (below), and on every note in `p["notes"]` a `label` (the note's name in `lang` via `pages.note_name` when it
    has an `en` key, else its `name`) and `photo` (`pages.photo_src(notephotos url, 72)` or None).
  - `votes`: `{"voters": n, "rating": {"avg": 4.25, "n": 2} | None, "longevity"|"sillage"|"value"|"gender":
    {"top": label, "rows": [{"label": str, "n": int}, …]} | None}`; row labels are `pages.T[lang]["scale"][field]`;
    `top` is the label of the step with most votes (ties: the higher step). From `votes.summary`.
  - `labels`: with `t = pages.T.get(lang, pages.T["en"])`: `{"accords": t["accordsH"], "similar": t["similarH"],
    "longevity": t["r"]["longevity"], "sillage": t["r"]["sillage"], "priceValue": t["r"]["value"],
    "gender": t["r"]["gender"]}`.
  - `GET /catalog/lookup` also takes `id=` (12 hex; follows `catalog.moved_to`) and `fragrantica=` (digits; the
    catalog perfume whose `fragrantica` list holds it); they win over brand/name. Answer:
    `{"perfume": enrich(...) | None, "key": name_key(...) | None}` (`key` only when `perfume` is None).
  - `/photo/...` responses send `Access-Control-Allow-Origin: *` (the extension inlines them as data: URLs).
  - Release year, collected from now on: `POST /facts` accepts optional `"year"` (int, 1900 to this year; else 400);
    the facts table gets `year INTEGER` (added with `ALTER TABLE` when missing, in `init_db`); `catalog.combine`
    sets `"year"`: the one year the rows state when they all agree, else None; the lookup answer carries it.

- [ ] **Step 1: Write the failing tests** in `test_pages.py`:

```python
def test_panel_lookup_published(self):
    pid = self.pid("Intensely")
    with app.db() as con:
        votes.add(con, pid, "v1", {"rating": 5, "longevity": 4}); votes.add(con, pid, "v2", {"rating": 4}); con.commit()
    pages._cache["stamp"] = None
    s, body = get_json("/catalog/lookup?brand=Armani&name=Stronger%20With%20You%20Intensely&conc=edp&gender=m&lang=nl")
    p = body["perfume"]
    self.assertEqual(p["id"], pid)
    self.assertTrue(p["url"].startswith("https://fragrancenotes.app/perfume/"))
    self.assertEqual(p["votes"]["rating"], {"avg": 4.5, "n": 2})
    self.assertEqual(p["votes"]["longevity"]["rows"][3], {"label": pages.T["nl"]["scale"]["longevity"][3], "n": 1})
    self.assertEqual(p["labels"]["accords"], pages.T["nl"]["accordsH"])
    self.assertEqual([w["key"] for w in p["wear"]], ["winter", "spring", "summer", "fall", "day", "night"])
    self.assertEqual(sum(w["n"] for w in p["wear"][:4]), 100)
    self.assertEqual(sum(w["n"] for w in p["wear"][4:]), 100)
    self.assertIsNone(body["key"])

def test_panel_lookup_by_id_and_fragrantica(self):
    pid = self.pid("Intensely")
    self.assertEqual(get_json(f"/catalog/lookup?id={pid}")[1]["perfume"]["id"], pid)
    self.assertEqual(get_json("/catalog/lookup?fragrantica=52802")[1]["perfume"]["id"], pid)
    self.assertIsNone(get_json("/catalog/lookup?id=000000000000")[1]["perfume"])

def test_panel_lookup_unknown_and_ambiguous_give_a_key(self):
    s, body = get_json("/catalog/lookup?brand=Creed&name=Aventus&conc=edp&gender=m")
    self.assertEqual((body["perfume"], body["key"]), (None, "creed|aventus|edp|m"))
    with app.db() as con:   # Guilty for men too: brand + name without gender now fits two perfumes
        for shop in ("douglas.nl", "notino.nl"):
            add(con, shop, "Gucci", "Guilty", top=["Citroen", "Lavendel", "Peper"], gender="m")
        catalog.build(con); con.commit()
    s, body = get_json("/catalog/lookup?brand=Gucci&name=Guilty")
    self.assertIsNone(body["perfume"])
    self.assertEqual(body["key"], "gucci|guilty||")

def test_wear_estimate(self):
    hot = panel_api.wear({"notes": {"top": [{"en": "lemon", "confirmed": True}, {"en": "bergamot", "confirmed": True}], "heart": [], "base": []}, "families": []})
    cold = panel_api.wear({"notes": {"top": [], "heart": [], "base": [{"en": "vanilla", "confirmed": True}, {"en": "amber", "confirmed": True}]}, "families": []})
    n = lambda w, k: next(x["n"] for x in w if x["key"] == k)
    self.assertGreater(n(hot, "summer"), n(hot, "winter"))
    self.assertGreater(n(hot, "day"), n(hot, "night"))
    self.assertGreater(n(cold, "winter"), n(cold, "summer"))
    self.assertGreater(n(cold, "night"), n(cold, "day"))
    self.assertIsNone(panel_api.wear({"notes": {"top": [], "heart": [], "base": []}, "families": []}))

def test_release_year_when_shops_agree(self):
    pid = self.pid("Intensely")
    with app.db() as con:
        con.execute("UPDATE facts SET year=2019 WHERE name LIKE '%Intensely%'"); catalog.build(con); con.commit()
    pages._cache["stamp"] = None
    self.assertEqual(get_json(f"/catalog/lookup?id={pid}")[1]["perfume"]["year"], 2019)
    with app.db() as con:
        con.execute("UPDATE facts SET year=2020 WHERE shop='notino.nl' AND name LIKE '%Intensely%'"); catalog.build(con); con.commit()
    self.assertIsNone(get_json(f"/catalog/lookup?id={pid}")[1]["perfume"]["year"])

def test_photo_allows_the_extension(self):
    # any /photo/ address the fixtures produce (or a 404 for an unknown one) carries the header
    req = urllib.request.Request(BASE + "/photo/unknown", method="GET")
    try: h = urllib.request.urlopen(req).headers
    except urllib.error.HTTPError as e: h = e.headers
    self.assertEqual(h["Access-Control-Allow-Origin"], "*")
```

Add `get_json(path) -> (status, dict)` next to `get` in test_pages.py, and `import panel_api, votes`. Adjust the
fixture shape in `test_wear_estimate` to what `accords.main_accords` reads, if it reads other fields.

In `test_api.py` `test_validation`, add: a fact with `year: 1700` and one with `year: "abc"` get 400; `year: 2019` gets 200.

- [ ] **Step 2: Run** `test_pages.py` (see "How to run the checks"). Expected: the six new tests fail
  (`ModuleNotFoundError: panel_api` first).

- [ ] **Step 3: Implement `server/panel_api.py`** with the interfaces above and this table (the spec's examples;
  weights are judgement, tune freely):

```python
#          winter spring summer fall  day  night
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
```

`wear`: sum `share × weight` over `pages.shares(accords.main_accords(p))`, then turn each group into whole
percentages that add up to 100. A test asserts every key of `accords.COLOURS` is in `WEAR` (add it to
`test_wear_estimate`: `self.assertEqual(set(panel_api.WEAR), set(accords.COLOURS))`).

- [ ] **Step 4: Wire the handler** in app.py: `id=` / `fragrantica=` first, then the existing barcode/name lookup;
  `p = panel_api.enrich(con, p, lang)` replaces the inline accords code (keep `full_hex` on accord colours);
  `key` from `panel_api.name_key(...)` when no perfume. Add the CORS header where `/photo/` is served.

- [ ] **Step 5: Run** `test_pages.py` and `test_api.py`. Expected: both `exit=0`; `test_catalog_lookup_is_anonymous`
  still passes (nothing logged).

- [ ] **Step 6: Commit** `server/panel_api.py server/app.py server/test_pages.py`:
  "Lookup answers with what the panel shows: votes, when to wear, similar, photos, labels, a key for unknown perfumes".

### Task 2: Server: prices by our own id

**Files:**
- Modify: `server/app.py` (validate ~374, hidden_shops ~160, page_prices ~573, stats ~612, add_report ~728,
  `GET /prices/…` ~851), `server/pages.py` (lines ~1735, ~2122, ~3033), `server/app_api.py` (~85)
- Test: `server/test_api.py`

**Interfaces:**
- Consumes: catalog tables `catalog_keys(key, id)`, `catalog_moved(old, new)`, the perfume's `fragrantica` list.
- Produces:
  - `OWN_ID_RE = re.compile(r"^[0-9a-f]{12}$")`,
    `KEY_RE = re.compile(r"^[^|\x00-\x1f]{1,80}\|[^|\x00-\x1f]{1,120}\|(extrait|parfum|edp|edt|edc)?\|[mf]?$")`.
  - `price_key(con, raw: str) -> int | str` — stored form: Fragrantica number → `int`; database id → `"c:" + id`
    (after `catalog.moved_to`); name key → `"c:" + id` when `catalog_keys` has it, else `"k:" + key`;
    raises `Invalid` for anything else. (Prefixes keep text ids from ever looking numeric in the INTEGER columns.)
  - `price_ids(con, raw: str) -> list[int | str]` — everything stored for one perfume: for a database id X (also
    reached from a Fragrantica number or name key that resolves to X): `"c:X"`, `"c:" + old` for each
    `catalog_moved.old` with `new = X`, `"k:" + key` for each `catalog_keys` row of X, and X's Fragrantica numbers
    as ints. Unresolved: `[price_key(con, raw)]`.
  - `validate(body) -> (str, ml, price, currency, shop)` — perfumeId may be a Fragrantica number, an `OWN_ID_RE` id
    or a `KEY_RE` key (error text: "perfumeId must be a Fragrance Notes id, name key or Fragrantica number");
    `add_report` stores `price_key(con, pid)`.
  - `stats(ids: list, currency=None, countries=None)`, `hidden_shops(con, ids, cur, since)` and every price query:
    `perfume_id IN (…)`.
  - `page_prices(pid: str, visitor=None, region=None)` takes the database id; pages.py and app_api.py call
    `prices(p["id"])` (no more `p["fragrantica"][0]`).
  - `GET /prices/{pid}`: a Fragrantica number, a database id, or a URL-encoded name key; answers for
    `price_ids(con, pid)`; `"perfumeId"` in the answer echoes the request.

- [ ] **Step 1: Write the failing tests** in `test_api.py` (helpers `report`, `fact` exist; `fact()` makes Stronger
  With You Absolutely with Fragrantica number 64501):

```python
def test_prices_by_own_id_and_old_number_combine(self):
    fact(); fact(shop="notino.nl", notes={"top": ["Rum"], "heart": ["Davana"], "base": []})
    with app.db() as con:
        app.catalog.build(con); pid = con.execute("SELECT id FROM catalog").fetchone()[0]
    self.assertEqual(report(pid=64501, shop="douglas.nl", price=300)[0], 200)   # an old client
    self.assertEqual(report(pid=pid, shop="notino.nl", price=280)[0], 200)      # a new client
    for ask in (pid, "64501"):
        self.assertEqual(call("GET", f"/prices/{ask}")[1]["count"], 2)
    self.assertEqual(app.page_prices(pid)["count"], 2)

def test_prices_by_name_key_move_to_the_id_later(self):
    key = "armani|stronger with you absolutely|parfum|m"
    self.assertEqual(report(pid=key, shop="douglas.nl")[0], 200)                 # before the database knows it
    fact(); fact(shop="notino.nl", notes={"top": ["Rum"], "heart": ["Davana"], "base": []})
    with app.db() as con:
        app.catalog.build(con); pid = con.execute("SELECT id FROM catalog").fetchone()[0]
    self.assertEqual(call("GET", f"/prices/{pid}")[1]["count"], 1)

def test_prices_follow_a_moved_id(self):
    with app.db() as con:
        con.execute("INSERT INTO catalog_moved VALUES ('aaaaaaaaaaaa', 'bbbbbbbbbbbb', '2026-12-07')")
        con.execute("INSERT INTO reports VALUES ('c:aaaaaaaaaaaa', 100, 300, 'EUR', 3, 'douglas.nl', 'i1', ?)", (app.now_ms(),))
        self.assertIn("c:aaaaaaaaaaaa", app.price_ids(con, "bbbbbbbbbbbb"))

def test_price_ids_reject_junk(self):
    for bad in ("abc", "x|y", "a|b|eau|m", "1" * 13):
        self.assertEqual(report(pid=bad)[0], 400)
```


- [ ] **Step 2: Run** `test_api.py`. Expected: the four new tests fail.

- [ ] **Step 3: Implement** the interfaces above; then the three pages.py callers and app_api.py.

- [ ] **Step 4: Run** `test_api.py`, `test_pages.py`. Expected: `exit=0` for both (existing price tests, which use
  Fragrantica numbers, still pass unchanged).

- [ ] **Step 5: Commit** "Prices by our own perfume id (and name key); Fragrantica numbers still work and count together".

- [ ] **Step 6: Deploy Tasks 1–2**: `sh deploy.sh panel1 app.py panel_api.py pages.py app_api.py test_api.py test_pages.py`
  (scratchpad deploy.sh, run from `server/`). Expected: every `test_*.py PASS`, `RESTARTED`. Then
  `curl -s "https://api.fragrancenotes.app/catalog/lookup?brand=Dior&name=Sauvage&conc=edt&gender=m&lang=nl"`
  shows `votes`, `wear`, `labels`. Push.

### Task 3: Panel texts (23 languages)

**Files:**
- Modify: `settings.js` (`PANEL_KEYS`, `EN_FALLBACK`), `i18n-panel.js` (every language array and the header comment)

**Interfaces:**
- Produces new panel keys, appended to `PANEL_KEYS` in this order with these English texts:
  `wear` "When to wear", `winter` "Winter", `spring` "Spring", `summer` "Summer", `fall` "Autumn", `day` "Day",
  `night` "Night", `fromNotes` "based on its notes", `shopNotes` "Notes from this shop", `notInDb` "Not in Fragrance
  Notes yet.", `lookFrag` "Look it up on Fragrantica".
- Changed English texts (translate the meaning into every language): `placeholder` "Brand + perfume",
  `data` "Data: Fragrance Notes (ODbL), incl. Open Beauty Facts", `looking` "Looking it up…",
  `noNotes` "No notes known for this perfume yet.", `didYouMean` "Did you mean:",
  `notFound` "Not in Fragrance Notes yet. Try just brand + perfume above."

- [ ] **Step 1:** Write a one-off node script (scratchpad, not committed) that loads `i18n-panel.js` in a `vm`
  context, appends the 11 new texts and replaces the 6 changed ones in all 23 arrays, and writes the file back in
  its existing one-line-per-language format. Translations: natural, short, same tone as the neighbours.
- [ ] **Step 2: Check**: `node --check i18n-panel.js settings.js`; then
  `node -e "…load settings.js + i18n-panel.js in a vm; for every lang assert FN_PANEL_I18N[lang].length === PANEL_KEYS.length and FN.t(lang,'lookFrag') is non-empty"`.
  Expected: no output from `--check`, the assert script prints nothing / exits 0.
- [ ] **Step 3: Commit** "Panel texts without Fragrantica, plus when-to-wear and step 2/3 texts in 23 languages".

### Task 4: `FN.panelData`: API answer → the panel's data shape

**Files:**
- Modify: `settings.js` (add `panelData`, `isOwnId`; export both on `globalThis.FN`)
- Create: `tests/panel-data.test.js` (node, `assert`, loads settings.js + i18n-panel.js in a `vm`; not in the zip)

**Interfaces:**
- Consumes: Task 1's lookup answer (`perfume` with `notes[tier][]` having `label`, `photo`, `confirmed`; `votes`,
  `wear`, `similar`, `labels`, `accords`, `photo`, `url`, `id`), Task 3's keys.
- Produces:
  - `FN.isOwnId(id: string) -> boolean` — 12 hex, or a name key (3 `|`, like `KEY_RE`).
  - `FN.panelData(p: object, lang: string, shopNotes: object | null = null) -> object` with exactly the fields
    panel-ui.js `renderBody` reads: `id` (p.id, or p.key for unknown), `title` (`${brand} ${name}`), `url`
    (p.url || ''), `photo` (p.photo || ''), `rating` (avg with one decimal as a string, '' without votes),
    `ratingCount`, `longevity`/`sillage`/`priceValue`/`gender` (`{top, rows}` from votes, priceValue ← votes.value,
    else null), `wear` (6 × `{label: FN.t(lang, key), n}` or []), `wearEstimated: true`, `accords`
    (`{name, width, bg, fg}`), `notes` (tiers `{tier, label: FN.t(lang,'tierTop'|'tierHeart'|'tierBase'),
    names: [{name: n.label || n.name, img: n.photo || '', url: ''}]}`, confirmed notes only), `notesFrom` ('db' or
    'shop'), `similar` (`{name, brand, url, img: photo || ''}`), `labels` (p.labels plus `wear: FN.t(lang,'wear')`), `year` (`String(p.year)` or ''), `audience: ''` (gender shows as the gender vote line).
  - With `shopNotes` (readFacts' `notes`: `{top, heart, base, mentioned}` arrays of strings), `notes` come from it
    instead: tiers that have notes, or, when no tier has any, one tier `{tier: '', label: '', names: mentioned}`;
    `notesFrom: 'shop'`. p may then be a minimal `{key, brand, name}`.

- [ ] **Step 1: Write `tests/panel-data.test.js`** with these cases (build `p` objects by hand in the Task 1 shape):
  - a full database perfume → `d.rating === '4.5'`, `d.notes[0].tier === 'top'`, unconfirmed notes left out,
    `d.wear.length === 6`, `d.wear[0].label === FN.t('nl','winter')`, `d.priceValue` from `votes.value`.
  - no votes → `d.rating === ''`, `d.longevity === null`.
  - shop notes with tiers → `d.notesFrom === 'shop'`, tiers match the shop's.
  - shop notes only `mentioned` (Review Focus 4) → one tier with `tier: ''` holding them.
  - unknown perfume `{key:'creed|aventus|edp|m', brand:'Creed', name:'Aventus'}` + shop notes → `d.id === key`.
  - `FN.isOwnId`: true for `'a9d474f9ba78'` and `'creed|aventus|edp|m'`; false for `'64501'`, `'x|y'`, `''`.
  Last line: `console.log('panel-data: all passed')`.
- [ ] **Step 2: Run** `node tests/panel-data.test.js`. Expected: fails (`FN.panelData is not a function`).
- [ ] **Step 3: Implement** both functions in settings.js.
- [ ] **Step 4: Run** the test and `node --check settings.js`. Expected: `panel-data: all passed`.
- [ ] **Step 5: Commit** "FN.panelData: the panel's data from the Fragrance Notes API".

### Task 5: background.js runs on the API only

**Files:**
- Modify: `background.js`, `manifest.json`

**Interfaces:**
- Consumes: `FN.panelData`, `FN.isOwnId`, lookup `id=`/`fragrantica=`/`key`, `/catalog/search?q=`.
- Produces (messages content.js and favourites.js send):
  - `{type:'lookup', facts?, id?, query?, lang, force?}` → `{data: d, cached?}` | `{error:'notfound',
    candidates:[{id, name, brand}]}` | `{error:'unknown', query}`.
    - with `facts` (a shop's product page): lookup by facts; perfume with ≥3 confirmed notes → `panelData(p)`;
      else if the facts have any notes → `panelData(p || {key, brand, name}, lang, facts.notes)`;
      else `{error:'unknown'}`.
    - with `id`: lookup `?id=` (12 hex) or `?fragrantica=` (digits, old favourites); not found → `{error:'unknown'}`.
    - with `query` (typed in the panel or popup): `/catalog/search`; no results → `unknown`; first result whose
      brand + name contain every query word (as `catalog.plain` would) → its lookup; else `notfound` with up to 6.
    - pictures (`d.photo`, `d.similar[].img`, note `img`) turned into data: URLs with the existing `toDataUrl`,
      in parallel; one that fails becomes ''.
    - answers cached in memory 1 hour per request (the existing `ownCache` pattern); `force` skips it.
  - `{type:'community', perfumeId}` and `{type:'share', perfumeId, prices}` accept `FN.isOwnId` ids or Fragrantica
    numbers; `GET /prices/${encodeURIComponent(id)}`.
- Removes: `bing`, `noteInfo`, `openHidden`, `closeHidden`, `fragranticaSearch`, `findUrl`, `toLang`,
  `scrapeInPage`, `readFragrantica`, `englishOpinions`, `inlineImages`, `isFragranticaUrl`, `keyFor`/TTL cache and
  the `'note'` and `'opinions'` messages. `importScripts('settings.js', 'i18n-settings.js', 'i18n-panel.js')`.
- manifest.json: `version` "2.0.0"; host_permissions without every fragrantica.*, bing.com and fimgs.net entry
  (the key goes away if empty); `background.scripts` gets `i18n-panel.js` before background.js; nothing else.

- [ ] **Step 1: Implement** the message handlers and removals above.
- [ ] **Step 2: Check**: `node --check background.js`; `grep -n -i "fragrantica\|bing" background.js manifest.json`
  → only the Fragrantica search link text/URL if any, no fetches; `node -e "JSON.parse(require('fs').readFileSync('manifest.json','utf8'))"`.
- [ ] **Step 3: Commit** "Background: lookups only from the Fragrance Notes API; no hidden window, no Fragrantica or Bing".

### Task 6: The panel: database → shop notes → link

**Files:**
- Modify: `content.js` (lookup ~822–861, renderError ~874, showNote ~926, render ~1099–1195, perfumeId ~1017,
  own* helpers ~1019–1078), `panel-ui.js` (`renderBody`)

**Interfaces:**
- Consumes: Task 5 messages; `d` from `FN.panelData`.
- Produces: `d.id` is the only perfume id in content.js (`perfumeId(url)` is removed): favourites (`FN.favs.has/add/
  remove`), `seenPrices` (`fn:seen` keyed by d.id), `community`/`share` messages, `priceWatch.pid`.

- [ ] **Step 1: content.js lookup flow**: on the product page (`query === current.query`) send
  `{type:'lookup', facts: readFacts(current, prices), lang}`; typed queries send `{query}`; a picked candidate sends
  `{id: c.id}`. Drop the parallel "own first" render, `askOpinions`, `ownChecks`, `ownByPage`, `ownPyramid`,
  `ownAccords` (accords now come in `d`); `rateUrl(d)` uses `d.id` when it is 12 hex. `renderError`: `notfound`
  lists candidates (name + brand, no pictures); `unknown` shows `notInDb` and a link
  `https://www.fragrantica.com/search/?query=${encodeURIComponent(query)}` with text `lookFrag ↗`
  (target `_blank`, `rel="noopener noreferrer"`). Facts sharing sends `perfumeId: ''` as before.
- [ ] **Step 1b: Release year in readFacts**: `year` = a 4-digit year 1900..this year from a "label: value" row whose
  label is a launch-year label (en: year of launch/release, launch year; nl: jaar van lancering/introductie,
  lanceringsjaar; de: Erscheinungsjahr; fr: année de lancement/sortie; es: año de lanzamiento; it: anno di lancio;
  pt: ano de lançamento; pl: rok wprowadzenia), else null; background `shareFacts` passes it through.
- [ ] **Step 2: Note pop-up**: only `ownNote`; without a description it shows the note's name alone.
- [ ] **Step 3: panel-ui.js**: under the pyramid, `d.notesFrom === 'shop'` shows `FN.t(lang,'shopNotes')` in place
  of the ✓ line (and the ✓ line shows for `'db'`); the wear heading gets `· ${FN.t(lang,'fromNotes')}` when
  `d.wearEstimated`, and its bars' title says the share without "votes"; pros & cons and dupes blocks are deleted;
  `okImg` accepts `data:` images only (the fimgs.net exception goes).
- [ ] **Step 4: Check**: `node --check content.js panel-ui.js`; `grep -n "fimgs\|opinions\|perfumeId(" content.js panel-ui.js` → nothing.
- [ ] **Step 5: Manual check in Chrome** (Tygo reloads the extension): Sauvage EDT on douglas.nl shows database
  notes, accords, wear "based on its notes"; a perfume the database lacks on a shop that lists notes shows "Notes
  from this shop"; a page with no notes shows the Fragrantica link; the search box finds "sauvage".
- [ ] **Step 6: Commit** "Panel: database first, then the shop's own notes, then a Fragrantica search link".

### Task 7: Favourites, alerts, popup, settings and welcome on our ids

**Files:**
- Modify: `settings.js` (`favs`, `DEFAULTS.sections`, `SECTION_GROUPS`), `favourites.js`, `background.js`
  (migration, `checkAlerts`), `popup.js` (~144–147), `options.js`/`example-data.js` (preview sample),
  `welcome.js` (~36–52), `i18n-settings.js` (every Fragrantica mention, 8 languages)
- Test: `tests/panel-data.test.js` (migration helper case)

**Interfaces:**
- Produces:
  - `FN.favs.add(d)` stores `fav:<d.id>` = `{id, name: d.title, t}` (no remote picture); `has/remove(id)` as now.
  - `FN.migrateIds(store: object, resolve: (n: string) => Promise<string|null>) -> Promise<{set: object, remove: string[]}>`
    (settings.js, pure, testable): for `fav:<digits>`, `alert:<digits>` and `fn:seen` keys that are Fragrantica
    numbers, the new key/entry when `resolve` maps it; unmapped entries are left untouched (never removed).
  - background `runtime.onInstalled` (reason `update`, once: flag `fn:ids2`): runs `FN.migrateIds` over
    `storage.sync` (favs, alerts) and `storage.local` (`fn:seen`) with `resolve = n => lookup ?fragrantica=n → id`.
  - favourites.js loads each favourite with `{type:'lookup', id}` when `FN.isOwnId(id)` or digits, else
    `{type:'lookup', query: f.name}`; its note pop-up drops the Fragrantica fallback (as Task 6 Step 2).
  - popup.js: with no panel on the page, a search opens `https://fragrancenotes.app/database?q=${encodeURIComponent(q)}`.
  - settings: `prosCons` and `dupes` leave `DEFAULTS.sections` and `SECTION_GROUPS` (the "When to wear" group keeps
    only `wear`); the settings preview renders `FN.panelData(sample)` from a hand-written API-shaped sample in
    example-data.js, no remote pictures.
  - welcome.js: with no host_permissions left, the Firefox access card checks the shop origins from
    `content_scripts` and remembers a granted request in `fn:permOk` (Firefox may keep reporting those as missing).

- [ ] **Step 1: Add migration cases to `tests/panel-data.test.js`**: a store with `fav:64501` (resolves to
  `a9d474f9ba78`), `alert:64501`, `fav:99999` (does not resolve), `fn:seen` `{64501:[…], 99999:[…]}` →
  `set` has `fav:a9d474f9ba78` with `id:'a9d474f9ba78'`, `alert:a9d474f9ba78`, seen under the new id;
  `remove` has `fav:64501`, `alert:64501`; `fav:99999` and seen `99999` untouched (Review Focus 1).
- [ ] **Step 2: Run** `node tests/panel-data.test.js`. Expected: fails on `FN.migrateIds`.
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run** the test; `node --check` on every changed .js file;
  `grep -c -i fragrantica i18n-settings.js` → 0 (or only the link text). Expected: all passed, no output.
- [ ] **Step 5: Commit** "Favourites, alerts and remembered prices move to our ids; settings, popup and welcome without Fragrantica".

### Task 8: Texts, privacy, release

**Files:**
- Modify: `PRIVACY.md`, `site/privacy.html`, `README.md`, `PROJECT-CONTEXT.md` (not committed), `i18n-panel.js` +
  `settings.js` (dead keys), `make-zip.ps1` only if the allowlist would pick up `tests/`

- [ ] **Step 1: Dead panel keys**: remove from `PANEL_KEYS` and every language array (same vm script approach as
  Task 3) the keys no code reads after Tasks 5–7: check each of `pros`, `cons`, `prosCons`, `dupes`, `dupe`,
  `blocked`, `unreadable`, `openFrag` with grep first. Re-run Task 3's length assert and `node tests/panel-data.test.js`.
- [ ] **Step 2: Privacy texts** (both files, same content): the extension no longer contacts Fragrantica, Bing or
  fimgs.net; searches typed in the panel go to api.fragrancenotes.app anonymously (no install id, nothing stored,
  search words not logged), like the lookup; "Last updated" date. README: what's new in 2.0, no Fragrantica data.
- [ ] **Step 3: Deploy the site** (privacy page): the site deploy command in PROJECT-CONTEXT/CLAUDE.md
  (`tar cf - site worker | ssh … sh worker/deploy.sh`). Check `curl -s https://fragrancenotes.app/privacy | grep -c Bing` → 0.
- [ ] **Step 4: Full check**: `node --check` on every extension .js; `node tests/panel-data.test.js`; build the
  zip with `make-zip.ps1` and confirm it has no `tests/` and no Fragrantica host permission.
- [ ] **Step 5: Commit and push** "Extension 2.0: everything from the Fragrance Notes API"; update PROJECT-CONTEXT.md
  (versions, decisions: no Fragrantica; open: wear is an estimate, voting on it later).
- [ ] **Step 6: Hand to Tygo**: reload the extension (↻ in chrome://extensions), then the checklist: Sauvage EDT on
  douglas.nl (database), a perfume the database lacks on a shop with notes (shop notes), a page without notes
  (Fragrantica link opens a normal tab), an old favourite still listed and opening, a price alert still set, the
  search box, Firefox welcome card. Store upload is his.
