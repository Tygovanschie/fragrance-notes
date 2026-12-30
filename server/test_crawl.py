"""crawl_notino.py: reading a Notino product page, matching it to the perfume we miss, and stopping when blocked."""
import datetime
import http.client
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import crawl_brands as cb
import crawl_notino as cn

LD = {"@context": "https://schema.org", "@type": "Product", "gtin13": "03605522040588",
      "category": "Eau de Toilette voor Mannen ", "name": "Armani Emporio Stronger With You",
      "brand": {"@type": "Brand", "name": "Armani"},
      "offers": [{"@type": "Offer", "name": "Armani Emporio Stronger With You 100 ml"},
                 {"@type": "Offer", "name": "Armani Emporio Stronger With You 50 ml"}]}
# The shape of the real page (2026-12-08): the tier label with a tooltip in one cell, the notes in the next.
PAGE = (f'<html><script type="application/ld+json">{json.dumps(LD)}</script><table>'
        '<tr><td class="a">Topnoten<div class="d"><div>Topnoten - Zijn de geuren die in de eerste minuten …</div></div></td>'
        '<td class="c1egxfdy">Kardemom, Roze Peper , Viooltjesblad , Munt </td></tr>'
        '<tr><td class="a">Hartnoten<div>Hartnoten - …</div></td><td class="c1egxfdy">Salie , Meloen , Ananas </td></tr>'
        '<tr><td class="a">Basisnoten<div>…</div></td><td class="c1egxfdy">Vanille , Kastanje , Ceder , Belambra Hout </td></tr>'
        '</table></html>')
SEARCH = ('<a href="/armani/emporio-stronger-with-you-intensely-eau-de-parfum-voor-mannen/p-16286591/">'
          '<a href="/armani/emporio-stronger-with-you-absolutely-parfum-voor-mannen/p-16067709/">'
          '<a href="/armani/emporio-stronger-with-you-eau-de-toilette-voor-mannen/p-650688/">'
          '<a href="/armani/emporio-because-its-you-eau-de-parfum-voor-vrouwen/p-652812/">')
ITEM = {"id": "b32aac0729de", "brand": "Armani", "name": "Stronger With You", "conc": "edt", "seen": ["douglas.nl"]}


class FakeShop:
    def __init__(self, block_at=None):
        self.urls, self.block_at = [], block_at

    def search(self, item):
        self.urls.append("search")
        if self.block_at == "search":
            raise cn.Blocked("HTTP 429")
        return SEARCH

    def product(self, url):
        self.urls.append(url)
        return PAGE


class Crawl(unittest.TestCase):
    def test_reads_a_product_page(self):
        f = cn.parse_product(PAGE)
        self.assertEqual((f["shop"], f["brand"], f["conc"], f["gender"], f["sizes"], f["gtins"]),
                         ("notino.nl", "Armani", "edt", "m", [50.0, 100.0], ["3605522040588"]))
        self.assertEqual(f["notes"]["top"], ["Kardemom", "Roze Peper", "Viooltjesblad", "Munt"])
        self.assertEqual(f["notes"]["base"], ["Vanille", "Kastanje", "Ceder", "Belambra Hout"])
        self.assertIsNone(cn.parse_product("<html>a search page</html>"))

    def test_only_the_same_perfume(self):
        f = cn.parse_product(PAGE)
        self.assertTrue(cn.same_perfume(ITEM, f))
        self.assertFalse(cn.same_perfume({**ITEM, "name": "Stronger With You Intensely"}, f))
        self.assertFalse(cn.same_perfume({**ITEM, "conc": "edp"}, f))

    def test_candidates_from_search(self):
        got = cn.candidates(SEARCH, ITEM)
        self.assertEqual(got, ["https://www.notino.nl/armani/emporio-stronger-with-you-eau-de-toilette-voor-mannen/p-650688/"])
        self.assertEqual(cn.candidates(SEARCH, {**ITEM, "name": "Stronger With You Intensely", "conc": "edp"}),
                         ["https://www.notino.nl/armani/emporio-stronger-with-you-intensely-eau-de-parfum-voor-mannen/p-16286591/"])

    def _run(self, shop, items):
        old = (cn.DB, cn.STATE, cn.missing.todo, cn.send)
        sent = []
        with tempfile.TemporaryDirectory() as d:
            cn.DB, cn.STATE = os.path.join(d, "prices.db"), os.path.join(d, "crawl_notino.json")
            sqlite3.connect(cn.DB).close()
            cn.missing.todo = lambda con: ([], items)
            cn.send = lambda facts: sent.append(facts) or 201
            try:
                line = cn.run(shop=shop, today=datetime.date(2026, 12, 8))
                again = cn.run(shop=shop, today=datetime.date(2026, 12, 9))
            finally:
                cn.DB, cn.STATE, cn.missing.todo, cn.send = old
        return line, again, sent

    def test_sends_once_and_skips_shops_that_did(self):
        shop = FakeShop()
        line, again, sent = self._run(shop, [ITEM, {**ITEM, "id": "x", "seen": ["notino.nl"]}])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["notes"]["heart"], ["Salie", "Meloen", "Ananas"])
        self.assertIn("1 sent", line)
        self.assertIn("(0 to try)", again)          # tried once: not again the next night

    def test_stops_when_blocked(self):
        line, again, sent = self._run(FakeShop(block_at="search"), [ITEM])
        self.assertEqual(sent, [])
        self.assertIn("stopped: HTTP 429", line)
        self.assertIn("(1 to try)", again)          # not marked as tried


def brand_page(name, body, ld_type="Product", description=""):
    ld = {"@context": "https://schema.org", "@type": ld_type, "name": name, "description": description}
    return (f'<html><head><script type="application/ld+json">{json.dumps(ld)}</script></head><body>'
            '<header><nav><a>Top Handle Bags</a><a>Base Camp</a></nav></header>' + body + '</body></html>')


# The shapes of the real pages (2026-12-08): lattafa-usa.com, armaf.com, arianagrandefragrances.com, burberry.com.
LATTAFA = brand_page("Khamrah", '<div><h3>Top Notes</h3><p>Cinnamon, Nutmeg, Bergamot</p><h3>Middle Notes</h3>'
                     '<p>Dates, Praline, Tuberose</p><h3>Base Notes</h3><p>Vanilla, Tonka Bean, Amberwood</p></div>'
                     '<h2>You may also like</h2><div><h3>Top Notes</h3><p>Rose, Oud</p></div>', "ProductGroup")
ARMAF = brand_page("Odyssey Artisto", '<li>Top Notes</li><li>Bergamot</li><li>Nutty Notes</li><li>Sage</li><li>Middle Notes</li>'
                   '<li>Coconut</li><li>Base Notes</li><li>Amber</li><li>Vanilla</li><li>Add to cart</li>')
# No ld+json there: the Open Graph tags say it's a product.
ARIANA = ('<html><meta property="og:type" content="product"><meta property="og:title" content="Cloud">'
          '<p>Top: Lavender, Pear, Bergamot</p><p>Mid: Coconut, Praline</p><p>Base: Cashmere</p></html>')
BURBERRY = brand_page("Burberry Goddess Amber Vanilla Eau de Parfum Intense 50ml - Women | Burberry® Official", "<p>Free delivery</p>",
                      description="At the top, a luminous lavender essence meets a maple syrup accord, with vanilla.")


class Brands(unittest.TestCase):
    def test_reads_labelled_lists(self):
        it = {"brand": "Lattafa", "name": "Khamrah", "conc": "edp"}
        f, why = cb.parse_page(LATTAFA, it, False)
        self.assertEqual(f["notes"]["top"], ["Cinnamon", "Nutmeg", "Bergamot"])   # not the next product's
        self.assertEqual(f["notes"]["base"], ["Vanilla", "Tonka Bean", "Amberwood"])
        f, _ = cb.parse_page(ARMAF, {"brand": "Armaf", "name": "Odyssey Artisto", "conc": "edp"}, False)
        self.assertEqual((f["notes"]["top"], f["notes"]["base"]), (["Bergamot", "Sage"], ["Amber", "Vanilla"]))
        f, _ = cb.parse_page(ARIANA, {"brand": "Ariana Grande", "name": "Cloud", "conc": "edp"}, False)
        self.assertEqual((f["notes"]["heart"], f["notes"]["base"]), (["Coconut", "Praline"], ["Cashmere"]))

    def test_description_when_no_lists(self):
        it = {"brand": "Burberry", "name": "Goddess Amber Vanilla Intense", "conc": "edp"}
        f, why = cb.parse_page(BURBERRY, it, True)       # the page says Eau de Parfum: no doubt about the concentration
        self.assertEqual(f["notes"]["mentioned"], ["lavender", "maple syrup", "vanilla"])
        self.assertEqual((f["notes"]["top"], f["name"]), ([], "Goddess Amber Vanilla Intense"))

    def test_only_the_same_perfume(self):
        it = {"brand": "Lattafa", "name": "Ana Abiyedh", "conc": "edp"}
        self.assertEqual(cb.parse_page(brand_page("Ana Abiyedh Coral", "<p>Top: Coral</p>"), it, False)[1],
                         "other perfume: Ana Abiyedh Coral")
        burberry = {"brand": "Burberry", "name": "Goddess Amber Vanilla Intense", "conc": "parfum"}
        self.assertEqual(cb.parse_page(BURBERRY, burberry, False)[1], "other concentration: edp")
        self.assertEqual(cb.parse_page(ARIANA, {"brand": "Ariana Grande", "name": "Cloud", "conc": "edp"}, True)[1],
                         "concentration unknown")   # we know Cloud in two concentrations and the page doesn't say
        self.assertEqual(cb.parse_page("<p>Top: Rose</p>", it, False)[1], "not a product page")

    def test_shop_pages(self):
        # ausliebezumduft.de: each note a link; lyko.com: Danish labels; a shop's page must be our brand.
        links = brand_page("L'Objet Bois Sauvage", '<div><span>Top note:</span> <a href="/n/bergamot">Bergamot</a>'
                           '\n<a href="/n/spices">Spices</a></div><div>Hjerte: Neroli, lavendel</div>')
        it = {"brand": "L'Objet", "name": "Bois Sauvage", "conc": "edp"}
        f, why = cb.parse_page(links, it, False, "https://x.de/products/lobjet-bois-sauvage-eau-de-parfum", shop=True)
        self.assertEqual((f["notes"]["top"], f["notes"]["heart"]), (["Bergamot", "Spices"], ["Neroli", "lavendel"]))
        other = brand_page("Sauvage Elixir", "<p>Top: Nutmeg</p>").replace('"name": "Sauvage Elixir"',
                                                                         '"name": "Sauvage Elixir", "brand": {"name": "Dior"}')
        self.assertEqual(cb.parse_page(other, {"brand": "Creed", "name": "Sauvage Elixir", "conc": "edp"}, False, "", True)[1],
                         "other brand: Sauvage Elixir")
        self.assertEqual(cb.parse_page(other, {"brand": "Dior", "name": "Sauvage Elixir", "conc": "edp"}, False, "", True)[1], "ok")
        self.assertEqual(cb.parse_page(BURBERRY, {"brand": "Burberry", "name": "Goddess Amber Vanilla Intense", "conc": "edp"},
                                       False, "", True)[1], "no notes")   # a shop's story has no layers: not sent

    def test_list_without_a_layer(self):
        # skins.nl: "Geurnoten" and the notes as pills, no layers (2026-12-09).
        page = ('<html><meta property="og:type" content="product"><meta property="og:title" content="Vanilla Powder Eau de Parfum">'
                '<div><span>Geurfamilie</span><span>Zacht amber</span></div>'
                '<div><span class="label">Geurnoten</span><ul><li>Kokosnoot</li><li>Madagascar vanille</li><li>Witte muskus</li></ul></div>'
                '<p>Bestel vandaag</p></html>')
        it = {"brand": "Matiere Premiere", "name": "Vanilla Powder", "conc": "edp"}
        f, why = cb.parse_page(page.replace("Vanilla Powder Eau", "Matiere Premiere Vanilla Powder Eau"), it, False, "", True)
        self.assertEqual(why, "ok")
        self.assertEqual(f["notes"]["listed"], ["Kokosnoot", "Madagascar vanille", "Witte muskus"])
        self.assertEqual((f["notes"]["top"], f["notes"]["mentioned"]), ([], []))
        self.assertIn("skins.nl", cb.SHOPS)

    def test_candidates_from_sitemap(self):
        urls = ["https://www.lattafa-usa.com/products/ana-abiyedh-coral", "https://www.lattafa-usa.com/products/ana-abiyedh",
                "https://www.lattafa-usa.com/products/khamrah-qahwa", "https://www.lattafa-usa.com/products/khamrah"]
        self.assertEqual(cb.candidates(cb.index(urls), {"brand": "Lattafa", "name": "Ana Abiyedh"}), urls[1:2])   # not "Coral": another perfume
        self.assertEqual(cb.candidates(cb.index(urls), {"brand": "Lattafa", "name": "Khamrah"}), [urls[3]])
        eros = ["https://perfumania.com/products/eros-gift-set", "https://perfumania.com/products/eros-eau-de-toilette-for-men"]
        self.assertEqual(cb.candidates(cb.index(eros), {"brand": "Versace", "name": "Eros"})[0], eros[1])

    def test_candidates_at_shops(self):
        # skins.nl (2026-12-09 night: 14 pages read, none a perfume): product addresses end in a number, every product
        # is listed per language, and words like "one" are in its help pages.
        skins = ["https://www.skins.nl/en/faq/return-refunds/Can-I-return-my-online-purchase-in-one-of-your-boutiques",
                 "https://www.skins.nl/de/l-objet/bois-sauvage-eau-de-parfum/147947/",
                 "https://www.skins.nl/fr/l-objet/bois-sauvage-eau-de-parfum/147947/",
                 "https://www.skins.nl/l-objet/bois-sauvage-eau-de-parfum/147965/",
                 "https://www.skins.nl/calvin-klein/ck-one-eau-de-toilette/120001/",
                 "https://www.skins.nl/blog/vind-jouw-signature-fragrance"]
        got = cb.candidates(cb.index(skins), {"brand": "L'Objet", "name": "Bois Sauvage"}, brand_in_url=True)
        self.assertEqual(len(got), 1, got)
        self.assertIn("/l-objet/bois-sauvage-eau-de-parfum/", got[0])
        self.assertEqual(cb.candidates(cb.index(skins), {"brand": "Calvin Klein", "name": "ck one"}, brand_in_url=True), [skins[4]])
        self.assertEqual(cb.candidates(cb.index(skins), {"brand": "Chloé", "name": "Signature"}, brand_in_url=True), [])
        # ausliebezumduft.de: another house's "Bleu" is not Bleu de Chanel when the shop puts the brand in its addresses.
        az = ["https://www.ausliebezumduft.de/products/parfums-de-rosine-les-extravagants-bleu-abysse",
              "https://www.ausliebezumduft.de/en/products/parfums-de-rosine-les-extravagants-bleu-abysse",
              "https://www.ausliebezumduft.de/products/chanel-bleu-de-chanel-eau-de-parfum"]
        self.assertEqual(cb.candidates(cb.index(az), {"brand": "Chanel", "name": "BLEU DE CHANEL"}, brand_in_url=True), [az[2]])
        # The brand as one word ("lobjet") or by another name (YSL in the address as yves-saint-laurent) counts too.
        self.assertEqual(cb.candidates(cb.index(["https://www.ausliebezumduft.de/products/lobjet-bois-sauvage"]),
                                       {"brand": "L'Objet", "name": "Bois Sauvage"}, brand_in_url=True), ["https://www.ausliebezumduft.de/products/lobjet-bois-sauvage"])
        lyko = ["https://lyko.com/sv/yves-saint-laurent/yves-saint-laurent-libre-edp-intense-50-ml"]
        self.assertEqual(cb.candidates(cb.index(lyko), {"brand": "Yves Saint Laurent", "name": "Libre Intense"}, brand_in_url=True), lyko)
        # mecca.com lists pictures in its sitemap: never opened as pages.
        mecca = ["https://contenthub-delivery.mecca.com/api/public/content/I-031308-M1-MaisonMargiela-JazzClub-Edt-x.jpg",
                 "https://www.mecca.com/en-au/maison-margiela/jazz-club-edt-V-031308/",
                 "https://www.mecca.com/en-nz/maison-margiela/jazz-club-edt-V-031308/"]
        self.assertEqual(cb.candidates(cb.index(mecca), {"brand": "Maison Margiela", "name": "REPLICA Jazz Club"}, brand_in_url=True), [mecca[1]])
        # Only perfumania.com leaves the brand out of some addresses ("ari-gift-set"): it isn't asked for there.
        self.assertNotIn("perfumania.com", cb.BRAND_IN_URL)
        self.assertTrue({"skins.nl", "ausliebezumduft.de", "mecca.com", "lyko.com", "escentual.com"} <= cb.BRAND_IN_URL)

    def test_shop_spellings(self):
        # 2026-12-15: shops write the size, "for men", "by <brand>" or "Cologne" in the name; that is still our perfume.
        def why(name, item, url="", gender=None):
            return cb.parse_page(brand_page(name, "<p>Topnoten: Pruim</p>"), {**item, "gender": gender}, False, url, True)[1]
        fierce = {"brand": "Abercrombie & Fitch", "name": "Fierce", "conc": "edc"}
        for name in ("Abercrombie &amp; Fitch Fierce Eau de Cologne 100 ml (man)", "Abercrombie & Fitch Fierce Cologne Spray 100ml",
                     "Fierce Eau de Cologne for Men by Abercrombie & Fitch 3.4 fl.oz."):
            self.assertEqual(why(name, fierce, gender="m"), "ok", name)
        myrrh = {"brand": "Jo Malone London", "name": "Intense Myrrh & Tonka", "conc": "edc"}
        self.assertEqual(why("Jo Malone London Myrrh & Tonka Cologne Intense 100 ml", myrrh), "ok")
        # Men's and women's are two perfumes, also when only the address says which; unsure is no.
        eros = {"brand": "Versace", "name": "Eros", "conc": "edp"}
        self.assertEqual(why("Versace Eros Eau de Parfum for Men", eros, gender="m"), "ok")
        self.assertIn("other gender", why("Versace Eros Eau de Parfum for Women", eros, gender="m"))
        self.assertIn("other gender", why("Versace Eros Perfume", eros, "https://x.com/products/versace-eros-womens-eau-de-parfum-spray", "m"))
        self.assertIn("other gender", why("Versace Eros Eau de Parfum for Women", eros))
        # A "Cologne" without another concentration is an edc; another product of the line stays another perfume.
        self.assertEqual(why("Dior Homme Cologne", {"brand": "Dior", "name": "Dior Homme", "conc": "edt"}), "other concentration: edc")
        self.assertIn("other perfume", why("Versace Eros Energy Eau de Parfum", eros, gender="m"))
        self.assertIn("other perfume", why("Armani Code Eau de Parfum", {"brand": "Armani", "name": "Armani Code Homme", "conc": "edp"}, gender="m"))

    def test_labels_in_other_languages(self):
        for a, b, c in (("Topnoten", "Hartnoten", "Basisnoten"), ("Kopfnote", "Herznote", "Basisnote"),
                        ("Toppnoter", "Hjärtnoter", "Bundnoter"), ("Topnoter", "Hjertenoter", "Basenoter")):
            self.assertEqual(cb.label_notes([f"{a}: Iris, Rose", f"{b}:", "Jasmin", f"{c}: Vanille"]),
                             {"top": ["Iris", "Rose"], "heart": ["Jasmin"], "base": ["Vanille"]}, a)
        self.assertEqual(cb.label_notes(["Topnoten: Appel, Pruim en Kaneel", "Base: Musk, And Cedar", "Hjärtnoter: ros och viol"]),
                         {"top": ["Appel", "Pruim", "Kaneel"], "base": ["Musk", "Cedar"], "heart": ["ros", "viol"]})
        self.assertEqual(cb.label_notes(["Basisvoorwaarden: rose, iris", "Hartelijk welkom"]), {})

    def test_notes_in_the_product_data(self):
        # Some shops: the layers are ld+json properties; its "Key Notes" repeat them and name scent families.
        page = brand_page("Tom Ford Oud Wood Eau de Parfum", "").replace('"description": ""', '"additionalProperty": ['
            '{"@type": "PropertyValue", "name": "Top Notes", "value": "Oud, Cardamom."}, {"name": "Gender", "value": "Men"},'
            '{"name": "Base Notes", "value": "Vanilla, Amber."}, {"name": "Key Notes", "value": "Woody, Rose"}]')
        f, why = cb.parse_page(page, {"brand": "Tom Ford", "name": "Oud Wood", "conc": "edp"}, False, "", True)
        self.assertEqual(why, "ok")
        self.assertEqual({k: v for k, v in f["notes"].items() if v}, {"top": ["Oud", "Cardamom"], "base": ["Vanilla", "Amber"]})

    def test_category_pages_are_not_opened(self):
        urls = ["https://www.kicks.se/versace/serie/eros", "https://www.parfumcenter.nl/parfum/parfum-heren/versace/eros.html",
                "https://www.parfumcenter.nl/versace-eros-100ml-eau-de-toilette-spray.html"]
        self.assertEqual(cb.candidates(cb.index(urls), {"brand": "Versace", "name": "Eros", "conc": "edt"}, True), urls[2:])

    def test_the_bottle_before_the_rest(self):
        # The right concentration first; a body lotion or aftershave only after every perfume.
        urls = ["https://x.com/products/dior-sauvage-balm", "https://x.com/products/dior-sauvage-parfum",
                "https://x.com/products/dior-sauvage-eau-de-toilette-spray-for-men-100-ml", "https://x.com/products/dior-sauvage-elixir"]
        self.assertEqual(cb.candidates(cb.index(urls), {"brand": "Dior", "name": "Sauvage", "conc": "edt"}, True)[0], urls[2])
        self.assertEqual(cb.candidates(cb.index(urls), {"brand": "Dior", "name": "Sauvage", "conc": "parfum"}, True)[0], urls[1])
        self.assertNotIn(urls[0], cb.candidates(cb.index(urls), {"brand": "Dior", "name": "Sauvage", "conc": "edt"}, True))


class Seeds(unittest.TestCase):
    def test_only_what_the_catalog_misses(self):
        concs = {("creed", "aventus"): {"edp"}}
        got = cb.seeds(concs)
        names = [(x["brand"], x["name"], x["conc"]) for x in got]
        self.assertNotIn(("Creed", "Aventus", "edp"), names)
        self.assertIn(("Tom Ford", "Lost Cherry", "edp"), names)
        self.assertEqual(len({x["id"] for x in got}), len(got))                      # no perfume twice
        self.assertTrue(all(cb.key(x["name"], x["brand"]) for x in got))
        self.assertTrue(all(x["conc"] in ("edp", "edt", "edc", "parfum", "extrait") and x["gender"] in "mfu" for x in got))
        self.assertEqual(concs[("mfk", "baccarat rouge 540")], {"edp", "extrait"})   # told apart on a page without one


class Discover(unittest.TestCase):
    SHOPS = {
        "mecca.com": ["https://www.mecca.com/en-au/byredo/mojave-ghost-edp-V-048306/", "https://www.mecca.com/en-au/byredo/mojave-ghost-hand-cream-V-1/"],
        "escentual.com": ["https://www.escentual.com/products/byredo-mojave-ghost-eau-de-parfum-spray-50ml",
                          "https://www.escentual.com/products/prada-infusion-d-iris-eau-de-parfum-spray",
                          "https://www.escentual.com/products/prada-luna-rossa-eau-de-toilette-spray"],
        "kicks.se": ["https://www.kicks.se/prada-infusion-diris-edp-100-ml", "https://www.kicks.se/byredo-only-here-edp-50-ml"]}

    def found(self, have=()):
        return cb.discover({d: cb.index(u) for d, u in self.SHOPS.items()}, dict(have), {"prada": "Prada"})

    def test_sold_by_two_shops(self):
        # Byredo is a house only the shop's folder names; one shop alone, or a hand cream, is nothing.
        self.assertEqual([(x["brand"], x["name"], x["conc"], len(x["shops"])) for x in self.found()],
                         [("byredo", "ghost mojave", "edp", 2), ("Prada", "diris infusion", "edp", 2)])
        self.assertEqual([x["brand"] for x in self.found({("byredo", ("ghost", "mojave")): {"edp"}})], ["Prada"])

    def test_the_page_gives_the_name(self):
        it = self.found()[0]
        self.assertEqual(cb.candidates(cb.index(self.SHOPS["escentual.com"]), it, True), self.SHOPS["escentual.com"][:1])
        page = brand_page("Byredo Mojave Ghost Eau de Parfum Spray 50ml", "<p>Top notes: Ambrette, Nesberry</p>").replace(
            '"name": "Byredo Mojave', '"brand": {"name": "BYREDO"}, "gtin13": "7340032806045", "name": "Byredo Mojave')
        f, why = cb.parse_page(page, it, False, "https://x.com/products/byredo-mojave-ghost-edp", True)
        self.assertEqual((why, f["brand"], f["name"], f["sizes"]), ("ok", "BYREDO", "Mojave Ghost", [50]))
        self.assertEqual(cb.gtins_of({"gtin13": "7340032806045", "offers": [{"gtin": "123"}, {"gtin12": "3348901250146"}]}),
                         [g for g in ("3348901250146", "7340032806045") if cb.obf.gtin_ok(g)])

    def test_page_names(self):
        for raw, brand, name in [("Giorgio Armani Code Parfum Refillable Spray", "Armani", "Code"),
                                 ("YSL Libre Le Parfum 50ml", "Yves Saint Laurent", "Libre Le Parfum"),
                                 ("Eros by Versace for Men Eau de Toilette Spray", "Versace", "Eros"),
                                 ("Byredo - Bal d'Afrique - Eau de Parfum 100ml", "Byredo", "Bal d'Afrique")]:
            self.assertEqual(cb.page_name(raw, brand), name, raw)

    def test_houses_and_spellings(self):
        for a, b, brand in [("Parfums de Marly - Valaya", "Valaya", "Parfums de Marly"), ("Infusion d'Iris", "Infusion diris", "Prada"),
                            ("Maison Francis Kurkdjian Paris - Grand Soir", "Grand Soir", "Maison Francis Kurkdjian"),
                            ("Angel's Powder", "angels powder", "Borntostandout"), ("Alien Refillable", "Alien", "Mugler")]:
            self.assertEqual(cb.name_parts(a, brand), cb.name_parts(b, brand), a)
        self.assertNotEqual(cb.name_parts("Delina Exclusif", "Parfums de Marly"), cb.name_parts("Delina", "Parfums de Marly"))

    def test_a_perfume_named_after_who_it_is_for(self):
        urls = ["https://www.escentual.com/products/burberry-her-eau-de-parfum-spray", "https://www.escentual.com/products/burberry-goddess-eau-de-parfum"]
        self.assertEqual(cb.candidates(cb.index(urls), {"brand": "Burberry", "name": "Her", "conc": "edp"}, True), urls[:1])


class SendTest(unittest.TestCase):
    def test_dropped_connection_does_not_crash_the_run(self):
        for err in (http.client.RemoteDisconnected("closed"), TimeoutError()):
            with mock.patch.object(cn.urllib.request, "urlopen", side_effect=err), mock.patch.object(cn, "install_id", return_value="x"):
                self.assertEqual(cn.send({}), 0)


if __name__ == "__main__":
    unittest.main()
