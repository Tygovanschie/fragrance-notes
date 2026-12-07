# Fragrance Notes – Privacy policy

Last updated: 7 December 2026 (extension 2.0: everything comes from the Fragrance Notes database; no more requests to Fragrantica or Bing)

Fragrance Notes is a browser extension that shows information from the open Fragrance Notes perfume database about the perfume you are looking at in a web shop. This policy explains what the extension reads, where it sends it and what it stores.

## What the extension reads

On perfume product pages of supported shops (and shops you add yourself, or with **Work on every website** on, any site), the extension reads the product name, brand, concentration, barcode, whether it is for men or women, the sizes and prices, the release year, and the notes and fragrance family the shop lists. It does not read other pages, forms, passwords or payment details.

## Where information is sent

- **The Fragrance Notes database** (api.fragrancenotes.app): everything the panel shows comes from here. On a product page the extension asks which perfume it is; the question contains only the brand, name, concentration, men/women, barcode and notes shown on the page. A search you type in the panel sends your search words the same way, and a perfume you pick from the suggestions sends its id. The bottle and note pictures come from the same server. No install ID, page address or anything about you goes with these questions; the server answers and does not store or log them (they pass through Cloudflare, see below). When you click a note, the extension asks the same server for that note's description in the same way: the question contains only the note's name and the panel's language. Once a day the extension also downloads the list of supported shops from the same server, so shops added later can be turned on without an update; that request contains nothing at all about you. After the update to version 2.0 the extension asks once, in the same anonymous way, which perfume each favourite saved by an older version is (by its old Fragrantica number).

Since version 2.0 the extension no longer contacts Fragrantica, Bing or fimgs.net. When the database doesn't know a perfume and the shop lists no notes, the panel shows a link to search Fragrantica; it opens Fragrantica in a normal tab only when you click it, like any other link.

Apart from these anonymous questions, nothing is sent to the developer of Fragrance Notes unless you turn on **Help other perfume lovers** (Settings → Data). That one setting covers both kinds of sharing described below: prices, and perfume facts for the open perfume database. The extension asks once, on the welcome page, whether you want to help (nothing is on until you say yes); if you never answer, it may ask once more in the panel and once in the toolbar menu.

## Sharing prices (part of Help other perfume lovers, off by default)

While **Help other perfume lovers** is on:

- **What is sent** to the Fragrance Notes price server, for each size on a perfume product page of a shop or brand website the extension works on (the built-in list, shops you added yourself, and with **Work on every website** on, any other site):
  the perfume's id in the Fragrance Notes database (for example a9d474f9ba78; for a perfume the database doesn't know yet, its brand, name, concentration and men/women), the size in ml, the price, the currency and the shop's domain (for example douglas.nl).
  With it goes a random install ID that the extension creates when you turn sharing on.
- **What is not sent:** page addresses, your search terms, your name, e-mail, account or any other personal details. On sites outside the built-in list, prices are only sent from pages the extension recognises as a perfume, and other users only see a price from such a site once at least two different installs reported it.
- **What you get back:** for the perfume you are looking at, the extension asks the server for the prices other users shared in the last 30 days (median, lowest and highest price per ml, and the cheapest shops). This request contains only the perfume id and currency.
- **On the server:** the install ID is only stored as a salted hash, used to limit how often one install can send prices and to keep one price per install, perfume, shop and size. IP addresses are not stored or logged by the server. Shared prices are deleted after 90 days.
- **Connection:** the server runs on the developer's own machine and is reached over HTTPS at api.fragrancenotes.app through Cloudflare. Like for any website that uses Cloudflare, Cloudflare handles the connection on its way to the server: it can see your IP address and the request itself (the perfume id, sizes, prices, shop and install ID described above), and processes this under its own privacy policy (cloudflare.com/privacypolicy). The server itself does not store or log IP addresses.
- **Turning the setting off** stops all sending and deletes the install ID from your browser. If you turn it on again, you get a new install ID that cannot be linked to the old one. Prices shared earlier stay on the server, without anything that identifies you, until they expire after 90 days.

Shared prices are only used to show price information to users of Fragrance Notes. They are not sold and not shared with anyone else.

## Building the open perfume database (part of Help other perfume lovers, off by default)

While **Help other perfume lovers** is on, on a perfume product page of a shop or brand website the extension works on (the built-in list, shops you added yourself, and with **Work on every website** on, any other site that sells perfume):

- **What is sent** to the Fragrance Notes server: the facts the shop shows about that perfume. That is the brand, the name, the concentration (for example Eau de Parfum), the sizes, the barcode (EAN) if the shop includes it, the top, heart and base notes and fragrance family if the shop lists them (on a brand's own website also the note names its product text mentions, such as "chestnut" or "vanilla"), whether it is sold for men, women or both, the release year if the page states it, the page's language, and the shop's domain. With it goes the same random install ID as for price sharing.
- **What is not sent:** page addresses, prices, your search terms, your name, e-mail, account or any other personal details. On sites outside the built-in list, only pages the extension recognises as a perfume are used; on the website, such sites are counted but not named.
- **On the server:** the install ID is only stored as a salted hash, used to limit how much one install can send and to keep one report per install, shop and perfume a day. After 90 days the hash is replaced by a random value, so older facts can't be linked to each other or to an install. IP addresses are not stored or logged by the server. The facts themselves are kept: they are combined with facts from other users and other open sources into an open perfume database, published under the Open Database License (ODbL), so anyone may use it. They contain nothing about you.
- **Shops you added yourself:** the domain names of shops you added yourself in Settings (for example armani.com, never a page address) are sent once, with the install ID, so shops that many people add can be reviewed and added to the built-in list. Their prices and product facts are shared like those of the built-in shops (see above), under the site's domain. On the server each domain is stored with the install hash, which is replaced by a random value after 90 days.
- **What you see back:** the toolbar menu shows how many notes your shared facts helped confirm. To count them, it sends the install ID to the server, which only reads the facts you shared in the last 90 days and stores nothing about this request.
- **Connection:** the same as for price sharing (through Cloudflare, see above).
- **Turning the setting off** stops this too (see above).

## The Android app (in testing)

The Fragrance Notes app for Android shows the same open database as the website. It has no account and no install ID, and it sends nothing about you.

- **Scanning a barcode:** the camera view is Google's code scanner, which runs on the phone. The app sends only the barcode number to api.fragrancenotes.app to ask which perfume it is.
- **A photo of the name:** the photo stays on the phone. Google's text recognition (ML Kit) reads the words on it on the phone itself, and the app sends only those words, to ask which perfume they name. Neither the photo nor the words are stored.
- **Searching:** your search words are sent in the same way to find matching perfumes.
- **Saved perfumes** are kept only on your phone. Uninstalling the app deletes them.
- The server answers these questions without storing or logging them. Cloudflare handles the connection, as described under Connection above.

## Prices for your country on fragrancenotes.app (website only)

The perfume pages show shop prices for the country you visit from, so you only see prices you can actually buy at. That country comes from Cloudflare, which already knows it from the connection; the site passes only the two-letter country code (for example NL) to the server to pick the prices, and neither stores it nor links it to you. You can pick another country in the price menu.

Bots have flooded the site with made-up match and compare addresses, so when such an address with perfumes already chosen is opened from outside the site (for example a shared link), Cloudflare first checks that you are a person. That check can set Cloudflare's own security cookie (cf_clearance), under Cloudflare's privacy policy; the site itself sets no cookie for it and learns nothing from it.

## Voting on fragrancenotes.app (website only)

The perfume pages on fragrancenotes.app let you rate a perfume (stars, longevity, sillage, value for money and who it is for). Voting is optional and needs no account.

- **What is sent:** your answers, and that you ticked "I own this perfume or have worn it".
- **Cookie:** when you vote, the site stores one cookie, `fn_voter`, with a random code, so you have one vote per perfume and can change it. It is set only when you vote, contains nothing about you, and expires after a year. Without it you can still read everything.
- **On the server:** your answers per perfume and a salted hash of the code, never the code itself. After a year the hash is replaced by a random value. Your IP address is used only in memory to limit how many votes can be sent at once, and is not stored or logged.
- **What is shown:** only totals (averages and how many people chose each answer), and only once at least 3 people voted on that perfume.

## Page views on fragrancenotes.app (website only)

To sort perfumes by popularity, the site counts how often each perfume page is opened. A small script on the perfume page (seen.js) sends only that perfume's number to api.fragrancenotes.app. No cookie is set for this.

- **What is stored:** per perfume, per day, a number: how many times its page was opened. Nothing else: not who, from where, or what else they looked at. Counts older than 90 days are deleted.
- **Your IP address:** used only so one person opening the same page again that day counts once. It is kept in the server's memory as a salted hash until the end of the day, never written to disk or logged, and the salt changes on every restart.
- **Not counted:** search engines and other bots, link previews, pages your browser loads in advance until you open them, and visits with scripts turned off.
- **Recently viewed:** the same script keeps the last 12 perfume pages you opened (name, brand, page and photo address) in your own browser (local storage), to show them on perfume pages. They are never sent anywhere. The Clear button under the list removes them.

## What is stored

In your own browser:

- your settings and the shops you added (synced by your browser if you use browser sync);
- your favourites: for each perfume its id, name and the address of its photo on api.fragrancenotes.app (synced by your browser if you use browser sync);
- your price alerts: for each favourite with an alert, the size and the price you set (synced by your browser if you use browser sync). While sharing is on, the extension checks them every six hours with the same anonymous price request as above (only the perfume id and currency), and shows a notification if you allowed notifications;
- a count of how many perfumes you have looked up, used only to ask once for a store review and once whether you want to share;
- whether you already answered those questions;
- descriptions of notes you opened, kept for 3 days;
- prices you saw on shop pages, kept for 90 days, to show prices at other shops;
- if sharing is on: the random install ID, and for one day a list of the prices already sent, so they are not sent twice.

You can delete saved results at any time under Settings → Data, or by removing the extension.

On the Fragrance Notes server, only if you turned the matching setting on: the shared prices described above, for 90 days; and the perfume facts described above, which are kept as part of the open perfume database (their install hash is replaced after 90 days).

## What the extension does not do

No account, no analytics, no tracking, no advertising. Your data is not sold, shared or used for any other purpose.

## Changes

If this policy changes, the new version will be posted here with a new date. Earlier versions stay visible in this file's history.

## Contact

Questions? Open an issue at https://github.com/Tygovanschie/fragrance-notes/issues

Fragrance Notes is an independent project and is not affiliated with or endorsed by Fragrantica.
