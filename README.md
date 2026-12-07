# Fragrance Notes

A browser extension that shows what a perfume smells like while you shop. On a perfume product page it adds a small button with the Fragrance Notes logo (fn); click it for the perfume's notes, accords, when to wear it, the votes and similar perfumes — all from the open [Fragrance Notes database](https://fragrancenotes.app/database), which shops and users build together.

Website: https://fragrancenotes.app

Data: Fragrance Notes (ODbL), with photos from Open Beauty Facts and Wikimedia Commons. Not affiliated with Fragrantica.

## Install

- **Chrome Web Store:** https://chromewebstore.google.com/detail/fragrance-notes/hhhiolpcmkdkegcmjmpglcnfolohldgc?hl=en-US.
- **By hand:** open `chrome://extensions`, turn on *Developer mode*, choose *Load unpacked* and select this folder.

Works in Chrome, Edge, Brave, Opera, Vivaldi and Arc (version 102 or newer).

## Using it

1. Open a perfume on a shop such as Douglas, Notino, Sephora, Skins or De Bijenkorf.
2. The Fragrance Notes button (the fn logo) appears in the corner. A green dot on it means the results are ready.
3. Click it to open the panel:
   - **Summary:** rating, longevity, sillage and the best seasons (votes from fragrancenotes.app, once a perfume has them).
   - **Main accords** and the **notes pyramid** (click a note for its scent description). When the database doesn't know the perfume yet, the shop's own notes; when there are none, a link to look it up on Fragrantica.
   - **When to wear** (worked out from the accords) and the **votes** (click a line for all votes).
   - **Prices** for each size on this shop. With price sharing on: how each size compares with other shops in your country, and the lowest price in the last 30 days.
   - **Smells similar**: perfumes from the database whose notes and accords are closest.

The toolbar menu (click the extension icon) shows the perfume on the current page, lets you look up any perfume, turns the extension on or off, and adds the current site if it isn't supported yet.

## Settings

Right-click the icon → *Options*, or use the gear in the panel or menu.

- **General:** language (23 languages), automatic search, open on click or automatically, keyboard shortcut.
- **Look:** colour theme (Plum, Iris, Amber, Minimal — each light and dark, or automatic), Rich or Simple style, accords as bars or a colour strip.
- **Panel:** corner and size.
- **What to show:** turn each part of the panel on or off.
- **Shops:** add a missing shop, or let the extension work on every website.
- **Data:** turn anonymous price sharing on or off, clear saved results, or reset all settings.

## Privacy

The extension reads the perfume name and prices on shop product pages and asks the Fragrance Notes database about the perfume, searches you type and notes you click, anonymously: no install ID, nothing stored, and the question is not logged. Since 2.0 it doesn't contact Fragrantica or Bing at all. There is no account, tracking or advertising.

Price sharing is off until you turn it on. Then only the perfume, size, price and shop are sent to the Fragrance Notes price server, with a random install ID and nothing about you. See the [privacy policy](PRIVACY.md).

## What's new in 2.0

- Everything in the panel comes from the open Fragrance Notes database (api.fragrancenotes.app): no hidden Fragrantica tab, no Bing search, so it is faster and nothing is read from Fragrantica any more.
- On a shop page: the database's notes when it knows the perfume; else the notes the shop lists, marked as the shop's; else a link to look it up on Fragrantica (a normal tab, only when you click it).
- When to wear is worked out from the perfume's accords (marked "based on its notes"). Pros & cons and dupes are gone; they were Fragrantica's.
- Searches in the panel find perfumes in the database; the toolbar menu's search opens fragrancenotes.app/database.
- Favourites, price alerts and remembered prices move to the database's ids on update. Favourites it doesn't know yet stay in the list and are looked up by name.
- With sharing on, the release year a shop states goes with the shared facts.

## What's new in 1.5

- The notes pyramid looks like the perfume pages on fragrancenotes.app: the layers on a line that deepens from top to base notes, each with when you smell it ("first minutes", "first hours", "the dry-down", in all 23 languages), and the notes as picture tiles. The Simple style keeps small labels without pictures.
- Notes from the Fragrance Notes database first: on a shop's product page, a perfume the database knows (3 or more notes confirmed by several shops) shows its notes and accords at once. Fragrantica's fuller result, with photos and opinions, replaces them when it arrives; when Fragrantica has nothing, they stay.
- Fix: perfumes whose name ends in the brand, like "Bleu de Chanel", were searched as "Bleu de". After "de", "of", "pour" and similar words the brand now stays in the name.
- Fix: on jomalone.co.uk the notes sit in a block the extension skipped as "related products"; they are read again.
- Fix: on brand websites, words from the menu, links, other products and tips ("Peony & Blush Suede" in Jo Malone's menu, "Layer with Grapefruit", "Apple Pay") were read as notes of the perfume on the page. Those parts of the page are skipped now, and note headings like Tom Ford's "Sandalwood" or "Oud notes" are read.

## What's new in 1.4.2

- Fix: the "Help other perfume lovers" switch showed on for settings from before 1.3 that only shared prices, so notes were never sent. A half-on setting now counts as off; turning the switch on shares both.
- Fix: on a brand's own website (initioparfums.com and others) the notes were not shared when the page doesn't name the brand in the way the extension expected; the brand is now taken from the site.
- Fix: "No perfume found" on shops whose product data names the brand only by reference and puts "Eau de Parfum" in a short description (lancome.nl). The page's own brand tag and that short description now count.
- Fix: on brand sites whose product data has the wrong brand (jomalone.co.uk says "United Kingdom - English"), perfumes weren't found. The site's own name is now used as the brand when the page title shows it.
- The toolbar menu shows the new logo (it still had the old flower), and spring in "When to wear" is now 🌱 so nothing looks like the old logo. Loading animations follow the logo's rounded-square shape.

## What's new in 1.4.1

- In Google Chrome, Fragrantica pages are read in a background tab instead of a minimized window, which Chrome briefly showed as a black window.
- Brand websites: notes listed as "Cœur : …" or "Base : …" and notes in text that appears a few seconds after the page loads are now read too.
- Note lists are recognised in about 30 languages (Scandinavian, Central and Eastern European, Greek, Turkish, Russian, Japanese, Chinese, Korean, Arabic, Hebrew and more), in any script.
- Shops added after your version arrive without an extension update: the toolbar icon shows "NEW" and the menu offers to turn them on with one click (also in Settings → Shops). Updates no longer need new permissions for new shops.

- New logo: the "fn" monogram, as the extension icon and as the button on shop pages (it was a flower).

## What's new in 1.4

- **Own database first:** the panel asks the open [Fragrance Notes database](https://fragrancenotes.app) about the perfume on the page (anonymously: no install ID, nothing stored). Notes confirmed by two or more shops get a ✓, and when it knows enough notes the accord line comes from the database, in the panel's language.
- **Notes explained:** click any note for a one-line description of how it smells, with a link to its page on fragrancenotes.app.
- **Rate it:** "Own it? Rate it" under the perfume's name takes you to its rating page (no account).
- **447 shops and brand websites**, up from about 350, including brand sites such as Tom Ford, whose own note lists count as confirmed.
- Gift sets are recognised, price alerts on favourites, and "notes you helped confirm" in the settings.
- The panel hides at once when you leave a perfume page, and comes back when you open the next one.

## What's new in 1.3

- Help build the open perfume database (Settings → Data, off by default): on built-in shops, the facts the shop shows about a perfume (name, brand, concentration, sizes, barcode, notes it lists) are sent without personal details, to become an open perfume database (ODbL).
- Favourites: save a perfume with the ♥ next to its name in the panel; the ♥ in the panel header opens them (also in the toolbar menu). Compare two or three side by side: lowest price seen, accords as bars, notes with pictures (click one for its description) and the notes they share, longevity, sillage and value as scores with the difference, and when to wear. Add or remove perfumes right in the comparison. Favourites sync between computers through your browser account.
- Better matching: the words that tell versions apart ("Absolutely", "Intense", "Pour Homme") count much more, a perfume from another house (clones like Armaf for Creed) is ruled out, shop extras like "Refill" or "Coffret" no longer get in the way, and "N°5" matches "No 5".

## What's new in 1.2

- Works in Firefox and Edge as well as Chrome.
- A close button (×) in the panel header, and Esc closes the panel.
- Cleaner When to wear section and more room in the summary tiles.
- A one-time request for a store review in the toolbar menu, after you've looked up 10 perfumes. It's only a count kept in your browser.

## What's new in 1.1

- **Compare prices (optional):** with anonymous price sharing on, each size shows how its price compares with other shops in your country (Great deal, Fair price or Overpriced), where it's cheapest, and the lowest price in the last 30 days.
- **More shops and countries:** niche perfume shops such as Jovoy, Nose, Santa Maria Novella and 24S, and US shops with sizes in fl oz.
- **Better price reading:** every size, also ones behind "show all sizes" or a size menu; no more prices from recommended products, instalment plans or samples.
- **New look:** the fonts and style of [fragrancenotes.app](https://fragrancenotes.app) in the panel, menu and settings, and a welcome page after installing.

## Making the store zip

Run `make-zip.ps1` in PowerShell. It builds `fragrance-notes-<version>.zip` next to this folder from an explicit list of files, so notes, the website (`site/`) and the server (`server/`) never end up in it.

## License

[MIT](LICENSE) © 2026 Tygo van Schie. The perfume database is published under the Open Database License (ODbL), see fragrancenotes.app.

## Firefox and Edge (1.2)

One folder works in Chrome, Edge and Firefox. The manifest lists the background script twice:
`service_worker` for Chrome and Edge, `scripts` for Firefox (each browser ignores the other one), and
`browser_specific_settings.gecko` holds the Firefox add-on ID and its data-collection declaration.

- Test in Firefox: open `about:debugging#/runtime/this-firefox` → *Load Temporary Add-on…* → pick `manifest.json`.
- Check before uploading to Firefox: `npx addons-linter fragrance-notes-<version>.zip` (expect 0 errors;
  the service_worker and innerHTML warnings are fine).
- The same zip from `make-zip.ps1` goes to the Chrome Web Store, Edge Add-ons and addons.mozilla.org.
- After the Edge listing is approved: add its ID to REVIEW_URL in settings.js and to the server's ALLOWED_ORIGINS.
