# The panel without Fragrantica: everything from the Fragrance Notes API

2026-12-07. Agreed with Tygo in chat; calls marked *(my call)* are Claude's and can be overruled.

## Why

Tygo: "i want the database to grow and not use fragantica at all so the extension can work on api and not open the
sketchy tab and load slow." And: "it looks the same but uses my api."

Today (1.5.0) the panel asks the database first, then opens Fragrantica in a hidden window, searches it through
Bing, scrapes the page and inlines its pictures. That window looks suspicious, is slow, and the data isn't ours
(PROJECT-CONTEXT: Fragrantica's terms forbid reuse). The database (593 perfumes, 182 with confirmed notes) only grows
from shop pages, so the panel should run on that and help it grow.

## Goals

- The panel never opens, fetches or scrapes Fragrantica or Bing. No hidden window.
- The panel looks the same: same layout, same sections, filled from the API wherever the API has the data.
- Faster: one API request instead of a search + page load.
- Favourites, price alerts and shared prices keep working, keyed by our own perfume ids.

## Non-goals

- Voting inside the panel (the existing "★ Rate it" link to the site stays).
- Changing what is shared or turning sharing on by default: facts and prices stay opt-in and off by default.
- New data sources for the database (separate project; see "Growth" below).
- Changing the website, except where prices are read by id.

## Anti-goals (a failure even if it works)

- The panel shows the wrong perfume. The lookup stays exact-match only; when unsure, it shows the shop's notes.
- The panel gets slower or emptier on perfumes the database knows well.
- Anything is sent that the privacy texts don't describe.
- Old extension versions in the stores (1.3 to 1.5) stop getting prices.

## Where the panel's data comes from (agreed order)

1. **The database knows the perfume** (catalog lookup by barcode, else brand + name + concentration + gender, exactly
   as now; shown when it has 3+ confirmed notes, the 1.5 rule). The panel shows its notes, accords, votes, similar
   perfumes, photo and prices.
2. **It doesn't (or knows too little):** the notes the shop page lists itself (content.js readFacts already reads
   them), labelled "Notes from this shop", plus this shop's prices and other shops' prices. When sharing is on these
   notes are sent as today, so the next visitor gets step 1. *(My call)* when the database knows the perfume but has
   fewer than 3 confirmed notes, the notes come from the shop page and everything else (id, votes, similar,
   prices) from the database.
3. **The shop lists no notes either:** "Not in Fragrance Notes yet" with a **Look it up on Fragrantica ↗** link that
   opens Fragrantica's search for the perfume in a normal tab when clicked. Nothing is fetched by the extension.

## What each panel section becomes

| Section | Today (Fragrantica) | From now on |
|---|---|---|
| Name, photo | Fragrantica title + bottle picture | Database brand + name (+ concentration); its photo when it has one, else no photo |
| Rating tile, meta line | Fragrantica stars | Site votes: average stars and number of voters, shown from 1 voter like the site |
| Longevity, sillage, value, gender | Fragrantica votes | Site votes, same scales and labels as the site's perfume page |
| Accords | Fragrantica | Database accords (already used when known) |
| Notes pyramid | Fragrantica | Database confirmed notes per tier; step 2: the shop's own notes |
| When to wear (seasons, day/night) | Fragrantica | Worked out on the server from the perfume's accords (Tygo chose this over votes, 2026-12-07: the site has 5 votes): each accord leans toward seasons and day or night (citrus, aquatic: summer, day; vanilla, amber, oud: winter, night), weighted by the accord's share. Same bars as now, labelled "based on its notes". Voting on it can come later. |
| Pros & cons | Fragrantica | Not available: hidden |
| Similar perfumes | Fragrantica | The site's "Smells similar" (top 3), linking to their pages on fragrancenotes.app |
| Dupes | Fragrantica | Not available: hidden |
| Year | Fragrantica | Collected from now on (Tygo, 2026-12-07: "I want release year"): shop pages that state a launch year send it with the facts (opt-in, like notes). The database shows it when at least one shop states it and no shop states another year; empty until then. Not copied from Fragrantica. |
| Note pop-up | Site text, else Fragrantica | Site text only (already preferred) |
| Prices | Keyed by Fragrantica number | Same display, keyed by our id |
| Search box in the panel | Bing + Fragrantica | Searches the database (brand, name, note), results to pick from |

Sections with no data don't show, as now. *(My call)* their switches (Pros & cons, Dupes) leave the
settings page; the settings preview uses a sample in the new shape.

## Ids

- A perfume's id is the database id (12 hex characters, as on the site).
- A perfume the database doesn't know yet still needs a key for prices and favourites. *(My call)* it is the name
  key the database would file it under (brand | name | concentration | gender, the same normalisation as
  catalog_keys), returned by the lookup. When the database learns the perfume, that key points at its new id, so
  prices and favourites gathered before carry over.
- Old clients keep sending Fragrantica numbers. The server keeps accepting them and counts them under the database
  perfume that number belongs to (catalog's `fragrantica` list).

## Server (api.fragrancenotes.app)

- `GET /catalog/lookup` keeps its anonymous rules (no install id, nothing stored, query not logged) and returns, in
  the panel's language where the site has translations: the perfume as now plus votes summary, top-3 similar
  (name, brand, site url, photo url), photo url, site url (published perfumes only, as now for "Rate it"), and the
  `key` for unknown perfumes. Extra fields don't bother 1.5 clients.
- Facts (`POST /facts`) accept an optional `year`; the catalog keeps the year the shops agree on.
- Search for the panel: the database search (an existing endpoint) returning id, brand, name, concentration, photo.
  A lookup by id for a picked result.
- Prices: reports and reads accept a database id or name key as well as Fragrantica numbers; a read for an id also
  counts rows stored under its keys and its Fragrantica numbers. The website's prices read the same way. Existing
  rows are not rewritten *(my call: reading through the mapping is safer than a data migration; no data is deleted)*.

## Extension

- Removed: the hidden window, Bing and Fragrantica search, the scraper, `englishOpinions`, note info from
  Fragrantica, the 14-day Fragrantica cache, the Fragrantica and Bing host permissions in the manifest (removing
  permissions shows no prompt). content_scripts matches stay frozen.
- Pictures come from fragrancenotes.app and are turned into data: URLs by the background script, as today, because
  shop pages may block outside images.
- Favourites (`fav:<id>`) and alerts (`alert:<id>`) move to our id. On update, existing entries are mapped once
  through the server (Fragrantica number → database id); entries it can't map keep their name and are looked up by
  name when opened. Nothing is deleted.
- The favourites page and compare load perfumes from the API instead of Fragrantica.
- Locally remembered prices from other shops ("fn:seen") move to our id the same way.
- Version 2.0.0 (the data source changes for everyone).

## Privacy and store texts

PRIVACY.md and site/privacy.html together: the extension no longer contacts Fragrantica or Bing; panel searches go
to the API anonymously (search words not logged, like the lookup). Store listing texts and README lose Fragrantica.
Nothing new is sent without opt-in.

## Growth

Coverage will be thin at first: most shop pages land in step 2. Growth still comes from users with sharing on (5
installs so far). Making that more attractive (e.g. the parked "ask after N lookups" card, Tygo 2026-12-04: "too
bloaty right now") is a separate decision for Tygo.

## Testing

- Server: tests for the new lookup fields, the name key for unknown perfumes, prices by id/key/Fragrantica number,
  the website's prices still right. Deploy as always (backup, all tests in the new image).
- Extension: `node --check` on every changed file, the 24-case search set re-checked against the database search
  where it applies, and a Chrome checklist for Tygo: a known perfume (Sauvage EDT on Douglas), an unknown one with
  shop notes, one with no notes (link shows), favourites carried over, an alert still firing, search box.

## Left to the builder

Exact endpoint and field names, how the name key is computed on the server (reuse catalog's normalisation),
the order of the work, and the wording of the new panel texts in the 23 panel languages.
