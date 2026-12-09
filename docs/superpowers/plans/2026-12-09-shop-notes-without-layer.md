# Shop notes without a layer — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A shop's labelled notes list without a layer (`notes.listed`) is sent, stored and counted as that shop naming those notes.

**Architecture:** New facts field `listed` beside `mentioned`. The server's `merge_notes` treats a listed note as an entry without a tier from that shop (any shop), so it counts towards the 2 shops and takes its layer from shops that give one, else `usual_tier`. The extension and the crawler fill `listed` from labels like "Geurnoten".

**Tech Stack:** Python 3 stdlib (server, unittest), plain JS (extension, node tests via tests/load.js).

**Spec:** docs/superpowers/specs/2026-12-09-shop-notes-without-layer-design.md

## Global Constraints
- `listed`: at most 20 notes of at most 40 characters (same as `mentioned`).
- `mentioned` keeps its meaning (words from a text) and stays brand-site only.
- The extension sends the `listed` key only when it holds notes (today's server answers 422 to an unknown key).
- Server deploy before the extension release that sends `listed`.
- No change to PRIVACY.md / site/privacy.html.

## Review Focus
1. One shop with a note both in a tier and in `listed` counts as one shop, not two → test in Task 1.
2. Spellings across languages ("Cipres" listed, "Cypress" tiered) merge into one note → test in Task 1.
3. An empty `listed` never reaches the server as a key (old server would refuse the whole body) → test in Task 2.
4. A shop's `mentioned` (text words) still confirms nothing → existing assertion kept in Task 1.
5. A skins.nl page whose only notes are "Geurnoten" pills gives `listed`, not tiers → test in Task 3.

---

### Task 1: Server accepts and counts `listed`

**Files:** Modify `server/app.py` (facts validation, ~line 500), `server/catalog.py` (`merge_notes`), tests `server/test_api.py`, `server/test_catalog.py` (helper `add` gets `listed=()`).

**Interfaces:** Produces: facts rows may hold `notes.listed: [str]`; `merge_notes(rows)` unchanged signature.

- [ ] Step 1: tests.
  - test_api `test_facts_validation` (the block with `mentioned`): `fact(notes={"top": ["Vanille"], "listed": ["x"] * 21})[0] == 422`; `fact(notes={"listed": ["Bergamot", "Cipres"]})[0] == 201`.
  - test_catalog new `test_shop_lists_without_a_layer` in the class holding `test_brand_site_notes_are_official`:
    skins.nl listed `["Bergamot", "Cipres"]` + douglas.nl `top=["Bergamot"], heart=["Cypress"]` → bergamot `("top", True)`, cypress `("heart", True)`;
    two shops listing `["Vanille"]` only → vanilla in `usual_tier("vanilla")`, confirmed;
    one shop listing `["Iris"]` → iris not confirmed;
    douglas.nl `top=["Bergamot"], listed=["Bergamot"]` alone → bergamot not confirmed (one shop).
- [ ] Step 2: run both files, expect the new assertions to fail (422 on `listed`; notes missing).
- [ ] Step 3: app.py allows the key `listed` and stores `text_list(..., "notes", 20, 40)` when non-empty; merge_notes adds `(shop, None, note_key(n), n)` for every row's `listed`.
- [ ] Step 4: run every server test file; all pass.

### Task 2: Extension sends `listed`

**Files:** Modify `content.js` (NOTE_LABELS key `mentioned` → `listed`; fallback and `notesLater` check `listed`; `readFacts` adds `listed`), `background.js` (new pure `factNotes(f, host)` used by `shareFacts`; `factsQuery` sends `listed` inside `mentioned`), test `tests/background-lookup.test.js`.

**Interfaces:** Produces `factNotes(f, host) -> {top, heart, base, mentioned, listed?}` (global, like `panelLookup`).

- [ ] Step 1: tests in background-lookup: `factNotes({notes:{listed:['Bergamot']}}, 'www.skins.nl').listed` deep-equals `['Bergamot']`; `'listed' in factNotes({notes:{top:['x']}}, 'www.skins.nl')` is false; `factNotes({notes:{mentioned:['x']}}, 'www.skins.nl').mentioned` is `[]`; a lookup with `facts.notes.listed=['Citroen']` and no tiers asks `/catalog/lookup` with `mentioned=Citroen`.
- [ ] Step 2: run, expect failure (`factNotes` undefined).
- [ ] Step 3: implement as in Files.
- [ ] Step 4: `node --check content.js background.js`; all `tests/*.test.js` pass.

### Task 3: Crawler reads lists without a layer; skins.nl joins

**Files:** Modify `server/crawl_brands.py` (`label_notes` also returns `listed` for the labels of content.js's `listed` entry; `parse_page` counts `listed` as notes; `SHOPS["skins.nl"] = "https://www.skins.nl"`), test `server/test_crawl.py`.

- [ ] Step 1: test: a page with `<span>Geurnoten</span><ul><li>Bergamot</li><li>Specerijen</li><li>Cipres</li></ul>` and `og:type product` → `notes["listed"] == ["Bergamot", "Specerijen", "Cipres"]`, tiers empty, why `"ok"` with `shop=True`.
- [ ] Step 2: run, expect failure.
- [ ] Step 3: implement.
- [ ] Step 4: all server tests pass.

### After the tasks
Ask Tygo before: commit + push; server deploy (backup, all tests in the new image, then restart; copies crawl files too); the extension release (zip) comes later and must follow the deploy.
