# Shop notes without a layer — design (short)

Date: 2026-12-09. Asked by Tygo after skins.nl ("Geurnoten": Bergamot, Specerijen, Cipres) gave nothing.

## Why
Some shops list a perfume's notes under one label without top/heart/base (skins.nl "Geurnoten", "Fragrance notes",
"Duftnoten"). Since 584eb18 the extension reads those lists and shows them when our database lacks the perfume, but
the server drops them: it only takes notes without a layer from a brand's own site, because for shops those used to
be words guessed from a description ("met tonen van perzik …", body mists, "room", "the"). A labelled list is not a
guess; it is as reliable as a "Topnoten" list.

## Goal / non-goals
- Goal: a shop's **labelled** list without a layer counts as that shop naming those notes: it helps confirm a note
  (2 shops) without deciding its layer.
- Non-goal: notes guessed from a shop's running text stay out, as now.
- Non-goal: no change to how the website or panel shows notes.

## Approaches
1. **A new field `listed` next to `mentioned`** (chosen). The extension sends labelled lists as `notes.listed`;
   `mentioned` keeps meaning "words from the text" and stays brand-site only. Old extension versions never send
   `listed`, so nothing guessed can come in through it.
2. Let shops send `mentioned`, marked as labelled. Rejected: one field with two meanings, and older versions' prose
   would be hard to tell apart.
3. Guess a layer for the list on the extension (usual tier per note). Rejected: a shop that didn't give a layer
   would then vote for one.

## Design
- **content.js**: the label table's untiered entry becomes `listed` (was filed as `mentioned` in 584eb18); the
  description fallback keeps filling `mentioned`. The lookup sends `listed` with `mentioned` for the panel (as now).
- **background.js**: facts carry `notes.listed` (at most 20 notes of 40 characters) from every shop.
- **app.py** (`POST /facts`): accepts `notes.listed` with the same limits as `mentioned`.
- **catalog.merge_notes**: a `listed` note is an entry without a tier from that shop, for every shop (like a brand's
  `mentioned`). So it counts towards the 2 shops; its layer comes from the shops that give one; with none, it goes
  where it usually sits (`usual_tier`), the same rule brand notes without a layer follow today.
- **crawl_brands.py**: the label reader also reads these lists as `listed`; skins.nl joins `SHOPS` (open to bots,
  54k sitemap addresses, tested 2026-12-08).
- No change to PRIVACY.md / privacy.html: notes are already among the facts sent with sharing on.

## Order and risk
- The server must be deployed **before** the extension version that sends `listed`: today's server rejects facts
  with an unknown notes field (400), so earlier would lose those facts.
- A shop that lists only a few "key notes" makes those count as named by that shop, the same trust as its tiered
  lists. A note named only in untiered lists still needs 2 shops.

## Tests
- test_catalog: a listed note + another shop's tiered note = confirmed, the other shop's layer; listed by 2 shops =
  confirmed in its usual layer; listed by 1 shop = not confirmed; a shop's `mentioned` is still ignored.
- test_api: `/facts` accepts and stores `listed`; too many or too long is refused like `mentioned`.
- tests/background-lookup: `listed` goes into the facts body and into the lookup's `mentioned`.
- test_crawl: a skins.nl-shaped page gives `listed`.
