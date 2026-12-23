"""Tests for the open perfume database (catalog.py). Run: python test_catalog.py"""
import json
import sqlite3
import unittest
import unittest.mock

import catalog


def db():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE facts (
        install TEXT NOT NULL, day TEXT NOT NULL, shop TEXT NOT NULL, perfume_id INTEGER,
        brand TEXT NOT NULL, name TEXT NOT NULL, conc TEXT NOT NULL DEFAULT '', gender TEXT NOT NULL DEFAULT '', lang TEXT,
        sizes TEXT NOT NULL, gtins TEXT NOT NULL, notes TEXT NOT NULL, families TEXT NOT NULL,
        PRIMARY KEY (install, shop, brand, name, conc, gender, day))""")
    catalog.init(con)
    return con


def add(con, shop, brand, name, conc="edp", gender=None, top=(), heart=(), base=(), gtins=(), sizes=(50, 100),
        families=(), install="a", pid=None, day="2026-11-24", lang="nl", mentioned=(), listed=()):
    con.execute("INSERT INTO facts (install, day, shop, perfume_id, brand, name, conc, gender, lang, sizes, gtins, notes, families) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (install, day, shop, pid, brand, name, conc, gender or '', lang, json.dumps(list(sizes)), json.dumps(list(gtins)),
                 json.dumps({"top": list(top), "heart": list(heart), "base": list(base), **({"mentioned": list(mentioned)} if mentioned else {}),
                             **({"listed": list(listed)} if listed else {})}),
                 json.dumps(list(families))))


class Keys(unittest.TestCase):
    def test_brand_spellings(self):
        for a, b in [("Yves Saint Laurent", "YSL"), ("Christian Dior", "Dior"), ("Giorgio Armani", "Armani"),
                     ("Emporio Armani", "ARMANI"), ("Paco Rabanne", "Rabanne"), ("Lancôme", "Lancome"),
                     ("Jean Paul Gaultier", "Jean-Paul Gaultier"), ("Lataffa | Lattafa", "Lattafa"), ("Parfums de Marly", "Parfums de Marly")]:
            self.assertEqual(catalog.brand_key(a), catalog.brand_key(b), (a, b))
        self.assertNotEqual(catalog.brand_key("Gucci"), catalog.brand_key("Prada"))

    def test_names_without_brand_words(self):
        bk = catalog.brand_key("Armani")
        self.assertEqual(catalog.name_key("Emporio Armani Stronger With You Absolutely", bk),
                         catalog.name_key("Stronger With You Absolutely", bk))
        self.assertEqual(catalog.name_key("N°5", "chanel"), catalog.name_key("No. 5", "chanel"))
        self.assertEqual(catalog.name_key("Guilty Pour Homme", "gucci"), catalog.name_key("Gucci Guilty for Men", "gucci"))
        self.assertNotEqual(catalog.name_key("Guilty Pour Homme", "gucci"), catalog.name_key("Guilty", "gucci"))

    def test_pick_brand(self):
        name = "Giorgio Armani Acqua di Giò Pour Homme"
        self.assertEqual(catalog.pick_brand(["L'Oréal", " Giorgio Armani"], name), "Giorgio Armani")
        self.assertEqual(catalog.pick_brand(["L'Oréal", "Armani"], name), "Armani")       # via the alias
        self.assertEqual(catalog.pick_brand(["L'Oréal", "Lancôme"], "La Vie est Belle"), "Lancôme")  # known house
        self.assertEqual(catalog.pick_brand(["Creed", "Other"], "Aventus"), "Creed")      # else the first
        self.assertEqual(catalog.pick_brand(["", " "], "X"), "")

    def test_strip_brand(self):
        self.assertEqual(catalog.strip_brand("Hugo Boss RED", "Hugo Boss"), "RED")
        self.assertEqual(catalog.strip_brand("Chanel - Chance Eau Tendre", "Chanel"), "Chance Eau Tendre")
        self.assertEqual(catalog.strip_brand("Lancôme La Vie est Belle", "Lancome"), "La Vie est Belle")
        self.assertEqual(catalog.strip_brand("Coco Chanel", "Chanel"), "Coco Chanel")      # not in front
        self.assertEqual(catalog.strip_brand("Boss Woman", "Hugo Boss"), "Boss Woman")     # not the brand as written
        self.assertEqual(catalog.strip_brand("Gucci Pour Homme", "Gucci"), "Gucci Pour Homme")  # nothing real left
        self.assertEqual(catalog.strip_brand("Chanel", "Chanel"), "Chanel")
        for name, brand in [("WhatsApp Perfume", "WhatsApp"), ("Touareg déodorant", "Touareg"),
                            ("Denver Deodorant Body", "Denver")]:               # only a product word left
            self.assertEqual(catalog.strip_brand(name, brand), name)
        self.assertEqual(catalog.strip_brand("Diorissimo", "Dior"), "Diorissimo")         # whole words only

    def test_note_keys(self):
        self.assertEqual(catalog.note_key("Rum Akkoord"), catalog.note_key("rum"))
        self.assertEqual(catalog.note_key("Crème brûlée"), "creme brulee")

    def test_notes_across_shops_and_languages(self):
        same = [("Kastanjes", "Kastanje", "Chestnut", "Châtaigne"), ("Vanille", "Vanilla", "Vainilla"),
                ("Tonkaboon", "Tonka Bean", "Fève Tonka"), ("Roze Peper", "Pink Pepper", "Baies roses"),
                ("compositie van zure kersen", "Zure kersen", "Sour cherry"), ("Jenever", "Jeneverbes", "Juniper"),
                ("Kruidig", "specerijen", "Spicy"), ("Oriëntaalse", "Oriental"), ("Houtachtig", "Woody"),
                ("Maracuja", "Passion fruit")]
        for group in same:
            self.assertEqual({catalog.note_key(n) for n in group}, {catalog.note_key(group[0])}, group)
        # Not the same note: glazed chestnut, pepper vs pink pepper, a word that isn't in the table.
        self.assertNotEqual(catalog.note_key("Geglazuurde kastanje"), catalog.note_key("Kastanje"))
        self.assertNotEqual(catalog.note_key("Peper"), catalog.note_key("Roze Peper"))
        self.assertEqual(catalog.note_key("Maanstof Hout"), "maanstof hout")
        # A note in another script is kept as written (it used to become "" and vanish), until NOTE_WORDS
        # has it; Latin names are cleaned as before.
        self.assertEqual(catalog.note_key("Бергамот"), "bergamot")
        self.assertEqual(catalog.note_key("Βανίλια"), "βανιλια")
        self.assertEqual(catalog.note_key("バニラ"), "バニラ")
        self.assertEqual(catalog.note_key("Słodka Wanilia"), catalog.plain("Słodka Wanilia"))
        # Brand sites decorate their notes (versace.com): the known note inside the name.
        for raw, want in (("essence de sauge sclarée", "clary sage"), ("bois de cèdre de l'Atlas", "cedar"),
                          ("huile de menthe", "mint"), ("mandarine italiens", "mandarin"), ("fleur de géranium", "geranium"),
                          ("essence de vétiver Orpur®", "vetiver"), ("fleur d'oranger", "orange blossom"), ("de Virginie", "")):
            self.assertEqual(catalog.note_key(raw), want, raw)
        self.assertEqual(catalog.note_key("Belambra Hout"), "belambre")    # Givaudan's woody amber, as shops misspell it

    def test_display_name(self):
        self.assertEqual(catalog.display_name("STRONGER WITH YOU MANNEN"), "STRONGER WITH YOU")
        self.assertEqual(catalog.display_name("Power of You voor Vrouwen"), "Power of You")
        self.assertEqual(catalog.display_name("Olfactories - Compulsion - Neutral", "prada"), "Olfactories Compulsion")   # prada.com colour option
        self.assertEqual(catalog.display_name("Luna Rossa Carbon - ( )", "prada"), "Luna Rossa Carbon")
        self.assertEqual(catalog.display_name("Paradigme - Le Parfum ( )", "prada"), "Paradigme Le Parfum")
        self.assertEqual(catalog.display_name("Neutral Ground"), "Neutral Ground")                                # only a tail after a dash
        self.assertEqual(catalog.display_name("Guilty Pour Homme"), "Guilty Pour Homme")   # part of the name
        self.assertEqual(catalog.display_name("Mannen"), "Mannen")
        self.assertTrue(catalog.shouting("STRONGER WITH YOU"))
        self.assertFalse(catalog.shouting("Stronger With You"))
        self.assertFalse(catalog.shouting("CK"))


class Build(unittest.TestCase):
    def test_same_perfume_from_several_shops(self):
        con = db()
        add(con, "douglas.nl", "Armani", "Emporio Armani Stronger With You Absolutely", "parfum", "m",
            top=["Rum", "Bergamot"], heart=["Ceder", "Davana"], base=["Lavendel", "Cederhout"], families=["Houtachtig"])
        add(con, "notino.nl", "Giorgio Armani", "Stronger With You Absolutely", "parfum", None,
            top=["Rum"], heart=["Davana"], base=["Vanille"], install="b")
        add(con, "douglas.nl", "Armani", "Emporio Armani Stronger With You Absolutely", "parfum", "m",
            top=["Rum", "Bergamot"], install="c")   # same shop again: no extra confirmation
        self.assertEqual(catalog.build(con), 1)
        p = catalog.search(con, "stronger absolutely")[0]
        self.assertEqual((p["name"], p["conc"], p["shops"]), ("Stronger With You Absolutely", "parfum", 2))
        full = catalog.perfume(con, p["id"])
        top = {n["name"]: n for n in full["notes"]["top"]}
        self.assertTrue(top["Rum"]["confirmed"])
        self.assertFalse(top["Bergamot"]["confirmed"])          # only Douglas says so
        self.assertEqual(full["reports"], 3)
        self.assertEqual(full["license"], "ODbL-1.0")

    def test_versions_stay_apart(self):
        con = db()
        add(con, "douglas.nl", "Dior", "Sauvage", "edt")
        add(con, "douglas.nl", "Dior", "Sauvage", "parfum")
        add(con, "douglas.nl", "Dior", "Sauvage Elixir", "parfum")
        add(con, "notino.nl", "Gucci", "Guilty", "edp", "m", install="b")
        add(con, "notino.nl", "Gucci", "Guilty", "edp", "f", install="b")
        self.assertEqual(catalog.build(con), 5)

    def test_unknown_gender_joins_the_only_version(self):
        con = db()
        add(con, "douglas.nl", "Gucci", "Guilty Pour Homme", "edp", "m")
        add(con, "notino.nl", "Gucci", "Gucci Guilty Pour Homme", "edp", None, install="b")
        self.assertEqual(catalog.build(con), 1)

    def test_unknown_conc_joins_the_only_one(self):
        con = db()
        add(con, "openbeautyfacts.org", "Chanel", "Coco Mademoiselle", "", "f")
        add(con, "douglas.nl", "Chanel", "Coco Mademoiselle", "edp", "f", install="b")
        self.assertEqual(catalog.build(con), 1)
        self.assertEqual(catalog.search(con, "coco mademoiselle")[0]["conc"], "edp")
        con.execute("DELETE FROM facts")
        add(con, "openbeautyfacts.org", "Dior", "Sauvage", "")
        add(con, "douglas.nl", "Dior", "Sauvage", "edt", install="b")
        add(con, "notino.nl", "Dior", "Sauvage", "parfum", install="c")
        self.assertEqual(catalog.build(con), 3)

    def test_gender_word_at_the_end_is_the_gender(self):
        # As sent on 2026-11-24: ICI Paris XL adds "Mannen", Douglas doesn't; no shared barcode.
        con = db()
        add(con, "douglas.nl", "Armani", "Emporio Armani Stronger With You", "edt", "m", base=["Kastanjes", "Vanille"])
        add(con, "iciparisxl.nl", "ARMANI", "STRONGER WITH YOU MANNEN", "edt", "m",
            base=["Geglazuurde kastanje", "Vanille"], install="b")
        self.assertEqual(catalog.build(con), 1)
        p = catalog.search(con, "stronger with you")[0]
        self.assertEqual((p["gender"], p["shops"], p["confirmedNotes"]), ("m", 2, 2))   # Vanille, and Kastanjes + Geglazuurde kastanje = glazed chestnut
        # A gender word in the name also gives the gender when the shop doesn't.
        con.execute("DELETE FROM facts")
        add(con, "douglas.nl", "Gucci", "Guilty Pour Homme", "edp", None)
        add(con, "notino.nl", "Gucci", "Guilty", "edp", "f", install="b")
        add(con, "notino.nl", "Dior", "Dior Homme", "edt", None, install="b")         # the name is only that word
        self.assertEqual(catalog.build(con), 3)
        self.assertEqual(sorted((p["name"], p["gender"]) for p in catalog.search(con, "guilty")),
                         [("Guilty", "f"), ("Guilty Pour Homme", "m")])
        self.assertEqual(catalog.search(con, "dior homme")[0]["name"], "Dior Homme")

    def test_ids_stay_when_the_gender_word_moves(self):
        # Before this rule the key had the gender word in the name; that perfume must keep its id.
        con = db()
        add(con, "douglas.nl", "Gucci", "Guilty Pour Homme", "edp", "m")
        con.execute("INSERT INTO catalog_keys VALUES ('gucci|guilty homme|edp|m', 'abcdef123456')")
        catalog.build(con)
        self.assertEqual(catalog.search(con, "guilty")[0]["id"], "abcdef123456")

    def test_ids_stay_when_the_concentration_becomes_known(self):
        # Initio Power Self (2026-12-10): only the brand's site, without a concentration; then a shop said "extrait"
        # and the perfume got a new id, so its page and every comparison with it was "Not found".
        con = db()
        add(con, "initioparfums.com", "Initio", "POWER SELF", "")
        catalog.build(con)
        first = catalog.search(con, "power")[0]["id"]
        add(con, "skins.nl", "Initio", "Power Self", "extrait", install="b")
        catalog.build(con)
        self.assertEqual([p["id"] for p in catalog.search(con, "power")], [first])
        # A second concentration: the one without stays apart, and nobody takes over the id that is in use.
        add(con, "skins.nl", "Initio", "Power Self", "edp", install="b")
        catalog.build(con)
        ids = [p["id"] for p in catalog.search(con, "power")]
        self.assertEqual(len(set(ids)), 3)
        self.assertIn(first, ids)

    def test_notes_confirmed_across_languages(self):
        con = db()
        add(con, "douglas.nl", "Armani", "Stronger With You", "edt", "m", base=["Kastanjes", "Vanille"], families=["Kruidig"])
        add(con, "notino.de", "Armani", "Stronger With You", "edt", "m", base=["Kastanie", "Vanille"],
            families=["würzig"], install="b", lang="de")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "stronger")[0]["id"])
        self.assertEqual({(n["key"], n["confirmed"]) for n in p["notes"]["base"]}, {("chestnut", True), ("vanilla", True)})
        self.assertEqual([(f["key"], f["shops"]) for f in p["families"]], [("spicy", 2)])
        self.assertEqual(p["confirmedNotes"], 2)
        self.assertEqual(p["review"], [])   # the notes no longer look different

    def test_clean_display_names(self):
        con = db()
        add(con, "douglas.nl", "Armani", "Emporio Armani Stronger With You", "edt", "m")
        add(con, "iciparisxl.nl", "ARMANI", "STRONGER WITH YOU MANNEN", "edt", "m", install="b")
        add(con, "zalando.nl", "Armani Beauty", "Acqua di Giò", "edt", "m", install="c")
        add(con, "notino.nl", "hugo boss", "Boss Bottled", "edt", "m", install="d")
        add(con, "douglas.nl", "Hugo Boss", "Boss The Scent", "edt", "m", install="e")
        add(con, "notino.nl", "Hugo Boss", "Boss Alive", "edp", "f", install="e")
        catalog.build(con)
        p = catalog.search(con, "stronger with you")[0]
        self.assertEqual((p["brand"], p["name"]), ("Armani", "Emporio Armani Stronger With You"))
        self.assertEqual(catalog.search(con, "acqua")[0]["brand"], "Armani")             # one spelling per house
        self.assertEqual(catalog.search(con, "bottled")[0]["brand"], "Hugo Boss")        # not "hugo boss"
        self.assertEqual(catalog.search(con, "armani beauty acqua")[0]["name"], "Acqua di Giò")   # old spellings still found
        self.assertEqual(len(catalog.search(con, "mannen")), 1)

    def test_lookup(self):
        con = db()
        add(con, "douglas.nl", "Gucci", "Guilty Pour Homme", "edp", "m", gtins=["8005610298764"])
        add(con, "douglas.nl", "Gucci", "Guilty", "edp", "f", install="b")
        add(con, "notino.nl", "Armani", "Stronger With You", "edt", "m", install="c")
        catalog.build(con)
        name = lambda p: p and p["name"]
        self.assertEqual(name(catalog.lookup(con, gtins=["8005610298764"])), "Guilty Pour Homme")
        # Same name, men's and women's version: the shop's gender (or the name) decides; unknown is no match.
        self.assertEqual(name(catalog.lookup(con, brand="Gucci", name="Guilty", conc="edp", gender="f")), "Guilty")
        self.assertEqual(name(catalog.lookup(con, brand="GUCCI", name="Gucci Guilty voor Mannen", conc="edp")), "Guilty Pour Homme")
        self.assertIsNone(catalog.lookup(con, brand="Gucci", name="Guilty", conc="edp"))
        # Another shop's spelling and no concentration on the page.
        self.assertEqual(name(catalog.lookup(con, brand="Giorgio Armani", name="Emporio Armani Stronger With You")), "Stronger With You")
        self.assertIsNone(catalog.lookup(con, brand="Armani", name="Stronger With You", conc="parfum", gender="m"))
        self.assertIsNone(catalog.lookup(con, brand="", name="", gtins=["123", "x"]))

    def test_armani_spellings(self):
        con = db()
        add(con, "zalando.nl", "Armani Beauty", "EA STRONGER WITH YOU INTENSELY", "edp")
        add(con, "notino.nl", "Armani", "Emporio Stronger With You Intensely", "edp", install="b")
        self.assertEqual(catalog.build(con), 1)

    def test_same_barcode_joins_different_names(self):
        con = db()
        add(con, "douglas.nl", "Lancôme", "La Vie est Belle", gtins=["3605532612768"])
        add(con, "sephora.nl", "Lancome", "La vie est belle L'Eau de Parfum", gtins=["3605532612768"], install="b")
        self.assertEqual(catalog.build(con), 1)

    def test_review_flags(self):
        con = db()
        add(con, "douglas.nl", "Creed", "Aventus", top=["Pineapple"], pid=9828)
        add(con, "notino.nl", "Creed", "Aventus", top=["Lemon"], pid=1234, install="b")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "aventus")[0]["id"])
        self.assertIn("several Fragrantica matches", p["review"])
        self.assertIn("shops list different notes", p["review"])
        self.assertEqual(catalog.stats(con)["toReview"], 1)

    def test_ids_stay_when_spelling_shifts(self):
        con = db()
        add(con, "douglas.nl", "Creed", "Aventus", gtins=["4006381333931"])
        catalog.build(con)
        first = catalog.search(con, "aventus")[0]["id"]
        # More shops arrive with a different spelling of the name (same barcode), so that becomes the
        # most common key; the id must not change.
        for i, shop in enumerate(["notino.nl", "sephora.nl", "ici.nl"]):
            add(con, shop, "Creed", "Aventus for Men", gtins=["4006381333931"], install=str(i))
        catalog.build(con)
        self.assertEqual([p["id"] for p in catalog.search(con, "aventus")], [first])
        self.assertIsNotNone(catalog.perfume(con, first))

    def test_promotion_words_dont_split_a_perfume(self):
        con = db()
        add(con, "douglas.nl", "Armani", "Emporio Stronger With You Intensely", top=["Roze peper"])
        catalog.build(con)
        first = catalog.search(con, "intensely")[0]["id"]
        add(con, "parfumerie.nl", "Armani", "Stronger With You Intensely - Summer Deal", top=["Roze peper"], install="b")
        add(con, "zalando.nl", "Armani Beauty", "EA STRONGER WITH YOU INTENSELY", install="c")
        add(con, "deloox.nl", "Armani", "Giorgio Stronger With You Intensely (Travel)", install="d")
        catalog.build(con)
        found = catalog.search(con, "intensely")
        self.assertEqual([p["id"] for p in found], [first])
        self.assertEqual(found[0]["name"], "Stronger With You Intensely")
        self.assertEqual(found[0]["confirmedNotes"], 1)
        for raw, clean in [("YSL Libre - Rechargeable", "YSL Libre"), ("Acqua di Giò Pour Homme Refillable", "Acqua di Giò Pour Homme"),
                           ("Angel recharge", "Angel"), ("Tester", "Tester"), ("Club De Nuit Intense Man New in Box", "Club De Nuit Intense Man"),
                           ("Libre Refillable - Summer Deal", "Libre"), ("Sunset", "Sunset"), ("Jet Set", "Jet Set")]:
            self.assertEqual(catalog.strip_promo(raw), clean, raw)

    def test_unknown_note_spellings_of_known_notes(self):
        # The night job's unknown list of 2026-12-08: spellings of notes we know, and one word that is no note.
        for raw, key in [("cedar wood", "cedar"), ("Oud wood", "oud"), ("cinnamon bark oil", "cinnamon"), ("Rozenblaadjes", "rose"),
                         ("warme aroma's van amber", "amber"), ("CHINESE ROZE PIOENROOS", "peony"), ("Spaanse Peper", "chili pepper"),
                         ("Orris Germanica Resinoid", "iris"), ("Sensuele", "")]:
            self.assertEqual(catalog.note_key(raw), key, raw)
        self.assertNotEqual(catalog.note_key("cedarwood Alaska"), "cedar")   # another tree

    def test_douglas_product_types(self):
        # Review page 2026-12-07: a purse spray is the perfume itself, a body oil is another product.
        import obf
        for raw, clean in [("N°5 Tasverstuiver", "N°5"), ("Libre Reisverstuiver", "Libre"), ("Good Girl Purse Spray", "Good Girl")]:
            self.assertEqual(catalog.strip_promo(raw), clean, raw)
        for name in ["1957 Geparfumeerde Olie Voor Het Lichaam", "Coco Mademoiselle Body Oil", "Libre Huile pour le Corps", "Black Opium Hair Oil"]:
            self.assertTrue(obf.not_perfume("Chanel", name), name)
        for name in ["Burberry Body", "Oud Wood", "Olie"]:
            self.assertFalse(obf.not_perfume("X", name), name)

    def test_shop_words_and_collection_names_tygo_picked(self):
        # From the maintenance email of 2026-11-26: VERSTUIVER and "kopen" are shop words, "Signature Fragrances"
        # a Tom Ford collection label, "J.P. Gaultier" the house; "Absolutely" is part of the name.
        for raw, clean in [("ALLURE HOMME SPORT VERSTUIVER", "ALLURE HOMME SPORT"), ("I (1) - kopen", "I (1)"),
                           ("Stronger With You Absolutely", "Stronger With You Absolutely")]:
            self.assertEqual(catalog.strip_promo(raw), clean, raw)
        self.assertEqual(catalog.display_name("Signature Fragrances Ombré Leather", "tom ford"), "Ombré Leather")
        self.assertEqual(catalog.name_key("Signature Fragrances Ombré Leather", "tom ford"), catalog.name_key("Ombré Leather", "tom ford"))
        self.assertEqual(catalog.name_key("J.P. Gaultier Le Male", catalog.brand_key("Jean Paul Gaultier")), "le male")
        self.assertEqual(catalog.display_name("Private Blend", "tom ford"), "Private Blend")   # nothing left: unchanged
        for spelling, note in [("Rode Peper", "chili pepper"), ("Permento Bes", "allspice"), ("Bes", "berries"),
                               ("Exclusief Kaneellikeur Akkoord", "cinnamon liqueur"), ("Amberever", "amberever")]:
            self.assertEqual(catalog.NOTE_CANON.get(catalog.note_key(spelling)), note, spelling)

    def test_house_words_in_front_of_the_name(self):
        for name, brand, shown in [("Emporio Stronger With You", "armani", "Stronger With You"),
                                   ("Giorgio Stronger With You", "armani", "Stronger With You"),
                                   ("EA STRONGER WITH YOU INTENSELY", "armani", "STRONGER WITH YOU INTENSELY"),
                                   ("Armani Privé Cuir Améthyste", "armani", "Armani Privé Cuir Améthyste"),
                                   ("Emporio Armani Stronger With You", "armani", "Emporio Armani Stronger With You"),
                                   ("Armani Code", "armani", "Armani Code"),
                                   ("Narciso Poudrée", "narciso rodriguez", "Narciso Poudrée"),
                                   ("Cerruti 1881 Black", "cerruti 1881", "Cerruti 1881 Black"),
                                   ("Emporio Homme", "armani", "Emporio Homme"),               # nothing real left
                                   ("Emporio Armani", "armani", "Emporio Armani"),
                                   ("Aventus", "creed", "Aventus")]:
            self.assertEqual(catalog.display_name(name, brand), shown, name)

    def test_note_dictionary_is_unambiguous(self):
        seen = {}
        for line in catalog.NOTE_WORDS.strip().splitlines():
            canon, variants = line.split(":", 1)
            for v in (x.strip() for x in variants.split("|")):
                if v:
                    self.assertEqual(seen.get(v, canon), canon, f"{v!r} is in both {seen.get(v)!r} and {canon!r}")
                    seen[v] = canon
        self.assertEqual(set(catalog.NOTE_PARENTS) - catalog.NOTE_EN, set())
        self.assertEqual(set(catalog.NOTE_PARENTS.values()) - catalog.NOTE_EN, set())
        self.assertEqual(set(catalog.USUAL_TIER) - catalog.NOTE_EN, set())
        self.assertEqual(catalog.usual_tier("oakmoss"), "base")    # its main accord is green, but it is a base note

    def test_note_names_shops_use(self):
        for raw, key in [("Tuberoos (Nachthyacint)", "tuberose"), ("Indiase Patchouli", "patchouli"),
                         ("Transparant Frangipani Akkoord", "frangipani"), ("Tonka Boon", "tonka bean"),
                         ("Oranje Bloesem", "orange blossom"), ("Mariene Notities", "marine"), ("Benzoine", "benzoin"),
                         ("Bloed mandarijn", "blood mandarin"), ("Italiaanse Bergamot", "bergamot"),
                         ("Vioolblaadjes", "violet leaf"), ("Zachte Muskus", "musk"), ("Witte Musk", "white musk"),
                         ("Monoi-olie", "monoi"), ("Iris", "iris"), ("Pruim", "plum"), ("Anjer", "carnation"),
                         ("Ambroxan", "ambroxan"), ("Ozonische Noten", "ozonic"), ("Kruidige geurnoten", "spicy")]:
            self.assertEqual(catalog.note_key(raw), key, raw)
        for raw, key in [("Vanilla Orchid", "orchid"), ("White Flowers", "floral"), ("Iced accord", "ice"), ("grønn mandel", "almond"),
                         ("Rökelseackord", "incense"), ("Gedroogd Fruit", "dried fruit"), ("Black Cherry", "cherry"),
                         ("African Orange Flower", "orange blossom")]:
            self.assertEqual(catalog.note_key(raw), key, raw)
        for junk in ("Bovenlichaam", "Noot", "Geurnoten", "", "White", "Fresh Spicy"):
            self.assertEqual(catalog.note_key(junk), "", junk)

    def test_lists_without_commas(self):
        for raw, notes in [("Koriander Basilicum Grapefruit", ["Koriander", "Basilicum", "Grapefruit"]),
                           ("Bulgaarse Roos Jasmijn Oranjebloesem", ["Bulgaarse Roos", "Jasmijn", "Oranjebloesem"]),
                           ("Zwarte bes Fresia Tangerine", ["Zwarte bes", "Fresia", "Tangerine"]),
                           ("sandel-en cederhout", ["sandel", "cederhout"]), ("strawberry apple", ["strawberry apple"]),
                           ("Lily of the Valley", ["Lily of the Valley"]), ("Goldenwood uit Alaska", ["Goldenwood uit Alaska"])]:
            self.assertEqual(catalog.tier_notes([raw], "top"), notes, raw)

    def test_each_note_once(self):
        con = db()
        add(con, "douglas.nl", "Dior", "Sauvage", "edp", top=["Bergamot", "Peper"], heart=["Vanille", "Lavendel"],
            base=["Ambroxan"])
        add(con, "notino.nl", "Dior", "Sauvage", "edp", top=["Roze Peper"], heart=["Lavendel"], base=["Bergamot", "Vanille"],
            install="b")
        add(con, "deloox.nl", "Dior", "Sauvage", "edp", base=["Vanille", "Ambroxan (Ambrox)"], install="c")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "sauvage")[0]["id"])
        where = {n["key"]: (t, n["shops"], n["confirmed"]) for t in ("top", "heart", "base") for n in p["notes"][t]}
        self.assertEqual(len(where), sum(len(p["notes"][t]) for t in ("top", "heart", "base")))   # no note twice
        self.assertEqual(where["pink pepper"], ("top", 2, True))       # "Peper" + "Roze Peper": one note, both shops
        self.assertNotIn("pepper", where)
        self.assertEqual(where["vanilla"], ("base", 3, True))          # 2 shops say base, 1 heart
        self.assertEqual(where["bergamot"], ("top", 2, True))          # 1 top, 1 base: where it usually sits
        self.assertEqual(where["ambroxan"], ("base", 2, True))
        # Two precise forms: the general one stays on its own.
        con = db()
        add(con, "douglas.nl", "X", "Y", top=["Peper", "Roze peper"])
        add(con, "notino.nl", "X", "Y", top=["Zwarte peper"], install="b")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "y")[0]["id"])
        self.assertEqual(sorted(n["key"] for n in p["notes"]["top"]), ["black pepper", "pepper", "pink pepper"])

    def test_name_most_shops_use(self):
        con = db()
        for i, (shop, brand, name) in enumerate([("deloox.nl", "Hugo Boss", "Boss Bottled"), ("douglas.nl", "Hugo Boss", "Boss Bottled"),
                                                 ("douglas.nl", "Hugo Boss", "Boss Bottled"), ("iciparisxl.nl", "HUGO BOSS", "BOTTLED"),
                                                 ("kruidvat.nl", "Hugo Boss", "Bottled")]):
            add(con, shop, brand, name, "edt", install=str(i))
        catalog.build(con)
        self.assertEqual(catalog.search(con, "bottled")[0]["name"], "Boss Bottled")

    def test_one_word_name_with_the_house_after_it(self):
        con = db()
        add(con, "dior.com", "DIOR", "Miss", "edp", "f")                       # the brand site leaves "Dior" out
        add(con, "douglas.nl", "DIOR", "Miss Dior", "edp", "f", install="b")
        add(con, "dior.com", "DIOR", "Sauvage", "edt", "m", install="c")
        add(con, "notino.nl", "Dior", "Dior Sauvage", "edt", "m", install="d")
        catalog.build(con)
        self.assertEqual(catalog.search(con, "miss")[0]["name"], "Miss Dior")
        self.assertEqual(catalog.search(con, "sauvage")[0]["name"], "Sauvage")   # the house in front is no name

    def test_deodorant_is_not_the_perfume(self):
        con = db()
        add(con, "deloox.nl", "Hugo Boss", "Boss Bottled", "edt", top=["Appel"])
        add(con, "deloox.nl", "Hugo Boss", "Boss Bottled Deodorant", "", install="b")
        add(con, "douglas.nl", "Hugo Boss", "Boss Bottled Shower Gel", "", install="c")
        catalog.build(con)
        self.assertEqual([p["name"] for p in catalog.search(con, "bottled")], ["Boss Bottled"])

    def test_new_note_words(self):
        self.assertEqual(catalog.note_key("Geglazuurde kastanje"), "glazed chestnut")
        self.assertEqual(catalog.note_key("Bourbon Vanille"), "bourbon vanilla")
        self.assertEqual(catalog.note_key("Kastanje"), "chestnut")
        self.assertEqual(catalog.note_key("Frangipani"), "frangipani")

    def test_shop_lists_without_a_layer(self):
        def where(con, q):
            catalog.build(con)
            p = catalog.perfume(con, catalog.search(con, q)[0]["id"])
            return {n["key"]: (t, n["confirmed"]) for t in ("top", "heart", "base") for n in p["notes"][t]}
        # skins.nl lists "Geurnoten" without a layer: it confirms Douglas's notes, Douglas's layer stays.
        con = db()
        add(con, "skins.nl", "Dior", "Sauvage", listed=["Bergamot", "Cipres"])
        add(con, "douglas.nl", "Dior", "Sauvage", top=["Bergamot"], heart=["Cypress"], install="b")
        self.assertEqual(where(con, "sauvage"), {"bergamot": ("top", True), "cypress": ("heart", True)})
        # Two shops' lists alone: confirmed, where the note usually sits; one shop's list: not confirmed.
        con = db()
        add(con, "skins.nl", "Dior", "Sauvage", listed=["Vanille", "Iris"])
        add(con, "parfumerie.nl", "Dior", "Sauvage", listed=["Vanilla"], install="b")
        self.assertEqual(where(con, "sauvage"), {"vanilla": (catalog.usual_tier("vanilla"), True),
                                                 "iris": (catalog.usual_tier("iris"), False)})
        # A note in a shop's pyramid and in its own list is still one shop.
        con = db()
        add(con, "douglas.nl", "Dior", "Sauvage", top=["Bergamot"], listed=["Bergamot"])
        self.assertEqual(where(con, "sauvage"), {"bergamot": ("top", False)})

    def test_a_note_in_several_layers(self):
        # Tygo 2026-12-10: a note in two layers is a fact when it's backed up. The main layer is chosen as before; an
        # extra layer shows when the brand's own site gives it, or at least two shops do.
        def where(con, q):
            catalog.build(con)
            hit = catalog.search(con, q)[0]
            p = catalog.perfume(con, hit["id"])
            out = {}
            for t in ("top", "heart", "base"):
                for n in p["notes"][t]:
                    out.setdefault(n["key"], ([], n["confirmed"]))[0].append(t)
            return out, p["confirmedNotes"]
        # versace.com lists lemon in top and heart (Eros, 2026-12): both, confirmed.
        con = db()
        add(con, "versace.com", "Versace", "Eros", conc="edt", top=["Lemon", "Mint"], heart=["Lemon", "Tonka"])
        got, conf = where(con, "eros")
        self.assertEqual(got["lemon"], (["top", "heart"], True))
        self.assertEqual(conf, 3)   # lemon, mint, tonka: lemon counts once
        # Two shops both put vanilla in heart and base (Burberry Goddess): both layers.
        con = db()
        add(con, "douglas.nl", "Burberry", "Goddess", heart=["Vanille"], base=["Vanille", "Muskus"])
        add(con, "notino.nl", "Burberry", "Goddess", heart=["Vanilla"], base=["Vanilla"], install="b")
        got, _ = where(con, "goddess")
        self.assertEqual(got["vanilla"], (["heart", "base"], True))
        # One shop's "also in the heart" isn't enough when the other shop has it in the base only.
        con = db()
        add(con, "douglas.nl", "Burberry", "Goddess", heart=["Vanille"], base=["Vanille"])
        add(con, "notino.nl", "Burberry", "Goddess", base=["Vanilla"], install="b")
        got, _ = where(con, "goddess")
        self.assertEqual(got["vanilla"], (["base"], True))
        # Shops that disagree (heart at one, base at the other) still give one layer: where it usually sits.
        con = db()
        add(con, "douglas.nl", "Burberry", "Goddess", heart=["Vanille"])
        add(con, "notino.nl", "Burberry", "Goddess", base=["Vanilla"], install="b")
        got, _ = where(con, "goddess")
        self.assertEqual(got["vanilla"], ([catalog.usual_tier("vanilla")], True))

    def test_brand_site_notes_are_official(self):
        con = db()
        # armani.com only tells its story: chestnut, vanilla, leather, no tiers. Douglas has a pyramid with one of them.
        add(con, "armani.com", "Emporio Armani", "Stronger With You Intensely", mentioned=["The", "Chestnut", "Vanilla", "Leather", "Room"])
        add(con, "douglas.nl", "Armani", "Stronger With You Intensely", top=["Roze peper"], base=["Vanille", "Iris"], install="b")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "intensely")[0]["id"])
        where = {n["key"]: (t, n["confirmed"], n.get("official")) for t in ("top", "heart", "base") for n in p["notes"][t]}
        self.assertEqual(where["vanilla"], ("base", True, "armani.com"))       # Douglas's tier, confirmed by the brand
        self.assertEqual(where["chestnut"], (catalog.usual_tier("chestnut"), True, "armani.com"))   # only mentioned: where it usually sits
        self.assertTrue(where["leather"][1])
        self.assertEqual(where["iris"], ("base", False, None))                 # one shop, not the brand: not confirmed
        self.assertEqual(where["pink pepper"][1:], (False, None))
        self.assertNotIn("tea", where)                                          # "The" in a story is not thé
        self.assertNotIn("cream", where)
        # The brand's own pyramid decides the tier, and its notes need no second shop.
        con = db()
        add(con, "jeanpaulgaultier.com", "Jean Paul Gaultier", "Le Male", "edt", top=["Lavande"], heart=["Menthe"], base=["Vanille"])
        add(con, "douglas.nl", "Jean Paul Gaultier", "Le Male", "edt", top=["Munt"], install="b")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "le male")[0]["id"])
        where = {n["key"]: (t, n["confirmed"]) for t in ("top", "heart", "base") for n in p["notes"][t]}
        self.assertEqual(where, {"lavender": ("top", True), "mint": ("heart", True), "vanilla": ("base", True)})
        # Another house's site, or "mentioned" from a normal shop, confirms nothing.
        con = db()
        add(con, "armani.com", "Dior", "Sauvage", mentioned=["Bergamot", "Ambroxan"])
        add(con, "douglas.nl", "Dior", "Sauvage", top=["Bergamot"], mentioned=["Pepper"], install="b")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "sauvage")[0]["id"])
        notes = {n["key"]: n["confirmed"] for t in ("top", "heart", "base") for n in p["notes"][t]}
        self.assertEqual(notes, {"bergamot": False})
        self.assertTrue(catalog.is_official("armani.com", "Giorgio Armani"))
        self.assertTrue(catalog.is_official("tomfordbeauty.com", "TOM FORD BEAUTY"))
        self.assertTrue(catalog.is_official("bykilian.com", "By Kilian"))
        self.assertTrue(catalog.is_official("maisonmargiela-fragrances.com", "Replica"))
        self.assertFalse(catalog.is_official("armani.com", "Dior"))
        self.assertFalse(catalog.is_official("douglas.nl", "Armani"))

    def test_parfumwebshop_notes(self):
        for raw, key in [("Kastanjeakkoord", "chestnut"), ("Vetiveressence", "vetiver"), ("Muntolie", "mint"),
                         ("Houtachtige Leernoten", "leather"), ("roosfacetten", "rose"), ("Ceder Hout", "cedar"),
                         ("Barnsteen", "amber"), ("Pure Roze Peper", "pink pepper"), ("Roos Absoluut", "rose"),
                         ("Echte Arabische Jasmijn", "jasmine"), ("Eiken Mos", "oakmoss"), ("Patchuli", "patchouli"),
                         ("Trio van Cederhout", "cedar"), ("Aquatische Noten", "aquatic"), ("Lavandin", "lavandin"),
                         ("Pepermunt Olie", "peppermint"), ("Sinaasappelboom bloesem", "orange blossom"),
                         ("Witte Muskus", "white musk"), ("Witte peper", "white pepper"), ("Ambrofix™", "ambroxan"),
                         ("Vanille-Absolu uit Madagaskar", "vanilla"), ("Gekristalliseerd Kastanje Akkoord", "glazed chestnut")]:
            self.assertEqual(catalog.note_key(raw), key, raw)
        self.assertEqual(catalog.note_key("Een intrigerende"), "")
        top = ["Bergamot", "Gember", "Appel Hart noten: Salie", "Jeneverbes", "Geranium Basis noten: Vetiver", "Ceder- Amberhout"]
        self.assertEqual(catalog.tier_notes(top, "top"), ["Bergamot", "Gember", "Appel"])
        self.assertEqual(catalog.tier_notes(["Vetiver", "Ceder- Amberhout"], "base"), ["Vetiver", "Ceder", "Amberhout"])
        self.assertEqual(catalog.tier_notes(["Hartnoten: Peperhout", "Iris"], "heart"), ["Peperhout", "Iris"])
        self.assertEqual(catalog.tier_notes(["Basisnoten: ceder", "Iris"], "top"), [])
        # Heart and base notes that came in under "top" stay in their own tier.
        con = db()
        add(con, "parfumwebshop.nl", "Yves Saint Laurent", "Y", "edp", top=top, heart=["Salie", "Jeneverbes", "Geranium"],
            base=["Vetiver", "Ceder- Amberhout"])
        add(con, "douglas.nl", "Yves Saint Laurent", "Y", "edp", top=["Appel", "Gember"], heart=["Salie"], base=["Amberhout"],
            install="b")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "y")[0]["id"])
        where = {n["key"]: t for t in ("top", "heart", "base") for n in p["notes"][t]}
        self.assertEqual((where["sage"], where["juniper"], where["vetiver"], where["amberwood"]), ("heart", "heart", "base", "base"))
        self.assertNotIn("appel hart salie", where)

    def test_gender_is_text_on_perfume_page(self):
        con = db()
        add(con, "douglas.nl", "Gucci", "Guilty Pour Homme", gender="m")
        catalog.build(con)
        p = catalog.perfume(con, catalog.search(con, "guilty")[0]["id"])
        self.assertEqual(p["gender"], "m")
        self.assertEqual(p["genderVotes"][0]["name"], "m")

    def test_rebuild_replaces(self):
        con = db()
        add(con, "douglas.nl", "Creed", "Aventus")
        catalog.build(con)
        con.execute("DELETE FROM facts")
        self.assertEqual(catalog.build(con), 0)
        self.assertEqual(catalog.search(con, "aventus"), [])


class Gate(unittest.TestCase):
    """gate.py: what the website shows after a rebuild."""
    NOTES = (["Bergamot", "Pepper"], ["Lavender"], ["Ambroxan"])

    def perfume(self, con, brand, name, install="a", gender="m", conc="edt"):
        top, heart, base = self.NOTES
        for shop in ("douglas.nl", "notino.nl"):
            add(con, shop, brand, name, conc, gender, top=top, heart=heart, base=base, install=install + shop)

    def setUp(self):
        import gate
        self.gate = gate
        self.con = db()
        self.perfume(self.con, "Dior", "Sauvage")
        self.perfume(self.con, "Armani", "Stronger With You", install="b")
        catalog.build(self.con)
        self.run_gate()

    def run_gate(self, now=None):
        return self.gate.run(self.con, now=now)

    def shown(self):
        return {p["id"]: p for p in self.gate.published(self.con)}

    def pid(self, name):
        return self.con.execute("SELECT id FROM catalog WHERE name=?", (name,)).fetchone()[0]

    def test_first_run_keeps_what_is_online(self):
        self.assertEqual(sorted(p["name"] for p in self.shown().values()), ["Sauvage", "Stronger With You"])
        self.assertEqual(self.gate.open_items(self.con), [])

    def test_growth_goes_through_by_itself(self):
        add(self.con, "iciparisxl.nl", "Dior", "Sauvage", "edt", "m", top=["Bergamot", "Pepper", "Elemi"], heart=["Lavender"],
            base=["Ambroxan"], install="z")
        catalog.build(self.con)
        self.run_gate()
        self.assertEqual(self.shown()[self.pid("Sauvage")]["shops"], 3)
        self.assertEqual(self.gate.open_items(self.con), [])

    def test_a_rename_is_held_until_approved(self):
        pid = self.pid("Sauvage")
        self.con.execute("UPDATE catalog SET name='Sauvage - Summer Box' WHERE id=?", (pid,))
        self.run_gate()
        self.assertEqual(self.shown()[pid]["name"], "Sauvage")                 # the page keeps its approved name
        item = self.gate.open_items(self.con)[0]
        self.assertEqual((item["id"], item["kind"]), (pid, "name"))
        self.assertTrue(self.gate.decide(self.con, pid, "name", item["value"], "approve"))
        self.assertEqual(self.shown()[pid]["name"], "Sauvage - Summer Box")
        self.assertEqual(self.gate.open_items(self.con), [])
        self.run_gate()
        self.assertEqual(self.gate.open_items(self.con), [])                   # never asked again

    def test_rejected_change_keeps_the_page_and_is_not_asked_again(self):
        pid = self.pid("Sauvage")
        self.con.execute("UPDATE catalog SET gender='f' WHERE id=?", (pid,))
        self.run_gate()
        item = self.gate.open_items(self.con)[0]
        self.assertEqual(item["kind"], "gender")
        self.gate.decide(self.con, pid, "gender", item["value"], "reject")
        self.run_gate()
        self.assertEqual(self.shown()[pid]["gender"], "m")
        self.assertEqual(self.gate.open_items(self.con), [])

    def test_new_perfumes_need_a_clean_name(self):
        self.perfume(self.con, "Prada", "Olfactories - Compulsion - ( )", install="c", gender="u", conc="edp")
        self.perfume(self.con, "Prada", "Luna Rossa Ocean", install="d")
        catalog.build(self.con)
        self.run_gate()
        names = sorted(p["name"] for p in self.shown().values())
        self.assertIn("Luna Rossa Ocean", names)
        held = self.gate.open_items(self.con)
        self.assertEqual([i["kind"] for i in held], [])  # catalog.tidy_name already cleans this title
        self.assertIn("Olfactories Compulsion", names)

    def test_new_perfume_with_a_problem_waits(self):
        self.perfume(self.con, "Hugo Boss", "Bottled Night × Bottled", install="c")
        catalog.build(self.con)
        self.run_gate()
        before = len(self.shown())
        item = self.gate.open_items(self.con)[0]
        self.assertEqual(item["kind"], "new")
        self.assertNotIn(item["id"], self.shown())
        self.gate.decide(self.con, item["id"], "new", item["value"], "approve")
        self.assertEqual(len(self.shown()), before + 1)

    def test_name_in_capitals_is_written_normally(self):
        # 2026-12-03: chanel.com writes every name in capitals and the nightly model returned them unchanged, so they
        # waited on the review page. Now written normally by rule; the nightly job's own spelling still wins.
        self.perfume(self.con, "Chanel", "N°5 L'ÉCRIN D'HIVER", install="c")
        catalog.build(self.con)
        self.run_gate()
        self.assertIn("N°5 L'Écrin d'Hiver", [p["name"] for p in self.shown().values()])
        self.assertEqual(self.gate.open_items(self.con), [])
        sc = catalog.smart_case
        self.assertEqual(sc("OUD FOR GREATNESS"), "Oud for Greatness")
        self.assertEqual(sc("BLEU DE CHANEL"), "Bleu de Chanel")
        self.assertEqual(sc("XJ 1861 NAXOS"), "XJ 1861 Naxos")
        self.assertEqual(sc("Y"), "Y")
        self.assertEqual(sc("PARIS-DEAUVILLE"), "Paris-Deauville")

    def test_brand_taken_out_of_the_name_comes_back(self):
        # The extension took "CHANEL" out of chanel.com's "BLEU DE CHANEL" as if it were the brand in front.
        self.assertEqual(catalog.restore_brand("BLEU DE", "Chanel"), "BLEU DE CHANEL")
        self.assertEqual(catalog.restore_brand("Bleu de", "Chanel"), "Bleu de Chanel")
        self.assertEqual(catalog.restore_brand("Coco Mademoiselle", "Chanel"), "Coco Mademoiselle")
        self.perfume(self.con, "Chanel", "BLEU DE", install="c")
        catalog.build(self.con)
        self.run_gate()
        self.assertIn("Bleu de Chanel", [p["name"] for p in self.shown().values()])

    def test_site_menu_words_are_no_notes(self):
        # A word a brand site "mentions" on most pages while other shops never name it (its menu, Apple Pay) is
        # dropped; one the shops name too, or one nobody else has described yet, stays.
        site = lambda mentioned, name="X": {"shop": "jomalone.co.uk", "name": name, "notes": {"top": [], "heart": [], "base": [], "mentioned": mentioned}}
        shop = lambda *notes: {"shop": "douglas.nl", "name": "X", "notes": {"top": list(notes), "heart": [], "base": []}}
        clusters = [[site(["Tangerine", "Hazelnut", "Musk"]), shop("Tangerine", "Musk")],
                    [site(["Lime", "Hazelnut", "Musk"]), shop("Lime", "Musk")],
                    [site(["Pear", "Hazelnut", "Musk"]), shop("Pear")],
                    [site(["Fig", "Hazelnut", "Musk"])]] + [[site(["Rose", "Hazelnut", "Musk"])] for _ in range(6)]
        noise = catalog.site_chrome(clusters)
        self.assertIn(("jomalone.co.uk", "hazelnut"), noise)       # on every page, no shop ever names it
        self.assertNotIn(("jomalone.co.uk", "musk"), noise)        # the shops name it for most: a real note
        self.assertNotIn(("jomalone.co.uk", "rose"), noise)        # on 6 of 10, but nobody else describes those
        self.assertEqual(catalog.site_chrome(clusters[:5]), set())  # too few perfumes to say

    def test_co2_extract_is_a_note(self):
        self.assertEqual(catalog.note_key("Pink Peppercorn CO2 Orpur"), "pink pepper")
        self.assertEqual(catalog.note_key("pink pepper CO2"), "pink pepper")
        p = {"notes": {"top": [{"name": "pink pepper CO2", "confirmed": True}]}}
        self.assertEqual(self.gate.note_problems(p), [])
        p = {"notes": {"top": [{"name": "Rose 2", "confirmed": True}]}}
        self.assertTrue(self.gate.note_problems(p))

    def test_brand_site_colour_option_merges_and_keeps_the_published_id(self):
        # 2026-11-27: prada.com's "Paradigme - Neutral" (a page, official notes) and Douglas's "Paradigme" were two
        # perfumes. Now they are one, under the published id; the other id redirects and nothing waits for a person.
        add(self.con, "prada.com", "PRADA", "Paradigme - Neutral", "edp", "m", top=["Calabrian Bergamot Heart"],
            heart=["Bourbon Geranium"], base=["Ambery Woods"], install="p")
        add(self.con, "douglas.nl", "Prada", "Paradigme", "edp", "m", top=["Bergamot"], install="q")
        import pages
        orig = catalog.name_key   # the old name_key kept the colour option (here the same as promo=False)
        with unittest.mock.patch.object(catalog, "name_key", lambda n, b, promo=True: orig(n, b, promo=False)):
            catalog.build(self.con)          # the old rule: two perfumes, the brand site's one gets a page
        self.run_gate()
        ids = {r[0]: r[1] for r in self.con.execute("SELECT id, shops FROM catalog WHERE name LIKE 'Paradigme%'")}
        self.assertEqual(len(ids), 2)
        page = next(i for i in ids if i in self.shown())
        other = next(i for i in ids if i != page)
        catalog.build(self.con)
        self.assertEqual([r[0] for r in self.con.execute("SELECT id FROM catalog WHERE name='Paradigme'")], [page])
        self.assertEqual(catalog.moved_to(self.con, other), page)
        self.assertEqual(catalog.perfume(self.con, other)["id"], page)
        self.run_gate()
        self.assertEqual(self.gate.open_items(self.con), [])
        status, _, where = pages.route(self.con, f"/perfume/{other}", "", None)
        self.assertEqual((status, where.split("-")[0]), (301, f"/perfume/{page}"))
        notes = {n["en"] for t in self.shown()[page]["notes"].values() for n in t}
        self.assertEqual(notes, {"bergamot", "bourbon geranium", "amberwood"})

    def test_a_note_the_dictionary_learned_is_not_lost(self):
        old = {"notes": {"top": [{"name": "Nylon Accord", "confirmed": True}, {"name": "Blackcurrant", "en": "blackcurrant",
                                  "confirmed": True}], "heart": [], "base": []}}
        new = {"notes": {"top": [{"name": "Nylon Accord", "en": "nylon", "confirmed": True},
                                 {"name": "Blackcurrant Buds", "en": "blackcurrant bud", "confirmed": True}],
                         "heart": [], "base": []}}
        self.assertEqual(self.gate.lost_notes(old, new), [])
        self.assertEqual(self.gate.lost_notes(new, {"notes": {"top": [], "heart": [], "base": []}}), ["blackcurrant bud", "nylon"])
        # 2026-12-07: a shop's spelling became the label ("Peper") while the note stayed pink pepper.
        old = {"notes": {"top": [{"name": "Pink Pepper", "key": "pink pepper", "confirmed": True}], "heart": [], "base": []}}
        new = {"notes": {"top": [{"name": "Peper", "key": "pink pepper", "en": "pink pepper", "confirmed": True}],
                         "heart": [], "base": []}}
        self.assertEqual(self.gate.lost_notes(old, new), [])

    def test_page_that_would_disappear_stays(self):
        pid = self.pid("Sauvage")
        self.con.execute("DELETE FROM catalog WHERE id=?", (pid,))
        self.run_gate()
        self.assertIn(pid, self.shown())
        self.assertEqual(self.gate.open_items(self.con)[0]["kind"], "gone")

    def test_safety_brake(self):
        for i in range(12):
            self.perfume(self.con, "Brand", f"Perfume {chr(65 + i)}", install=f"x{i}")
        catalog.build(self.con)
        self.run_gate()
        self.assertEqual(len(self.shown()), 14)
        # A broken rebuild renames all of them at once: nothing at all changes on the website.
        self.con.execute("UPDATE catalog SET name = name || ' Wrong'")
        self.perfume(self.con, "Prada", "Luna Rossa Ocean", install="new")
        catalog.build(self.con)
        self.con.execute("UPDATE catalog SET name = name || ' Wrong'")
        line = self.run_gate(now=1000)
        self.assertIn("BRAKE", line)
        self.assertEqual(len(self.shown()), 14)                               # not even the new perfume
        self.assertTrue(self.gate.status(self.con)["brake"])
        self.con.execute("UPDATE catalog SET name = replace(name, ' Wrong', '')")
        self.assertIn("BRAKE", self.run_gate(now=2000))                         # stays on until approved
        self.gate.decide(self.con, "*", "brake", "", "reject")
        self.assertIn("BRAKE", self.run_gate(now=3000))
        self.assertTrue(self.gate.decide(self.con, "*", "brake", "", "approve", now=4000))
        self.assertIsNone(self.gate.status(self.con)["brake"])
        self.assertIn("Luna Rossa Ocean", [p["name"] for p in self.shown().values()])

    def test_a_decision_under_the_brake_shows_at_once(self):
        # 2026-12-07: with the brake on, a rejected item stayed on the review page ("nothing happened").
        for i in range(12):
            self.perfume(self.con, "Brand", f"Perfume {chr(65 + i)}", install=f"x{i}")
        catalog.build(self.con)
        self.run_gate()
        self.con.execute("UPDATE catalog SET name = name || ' Wrong'")
        self.assertIn("BRAKE", self.run_gate(now=1000))
        item = next(it for it in self.gate.open_items(self.con) if it["kind"] == "name")
        self.assertTrue(self.gate.decide(self.con, item["id"], "name", item["value"], "reject", now=2000))
        self.assertNotIn(item["id"], [it["id"] for it in self.gate.open_items(self.con)])
        self.assertTrue(self.gate.status(self.con)["brake"])                    # the brake itself still needs an OK
        # A change that undid itself (the next rebuild has the old name again) leaves the list, brake or not.
        self.con.execute("UPDATE catalog SET name = replace(name, ' Wrong', '')")
        self.assertIn("BRAKE", self.run_gate(now=3000))
        self.assertEqual([it["kind"] for it in self.gate.open_items(self.con)], ["brake"])

    def test_a_lost_note_says_where_it_came_from(self):
        old = {"brand": "Chanel", "name": "N°5", "notes": {"top": [
            {"name": "Apple", "en": "apple", "confirmed": True, "official": "chanel.com", "shops": 1},
            {"name": "Rose", "en": "rose", "confirmed": True, "shops": 3}], "heart": [], "base": []}}
        new = {"brand": "Chanel", "name": "N°5", "notes": {"top": [], "heart": [], "base": []}}
        [(kind, value, detail)] = self.gate.changes(old, new)
        self.assertEqual((kind, value), ("notes", "apple, rose"))                # the decision key stays the same
        self.assertIn("apple: only from chanel.com", detail)
        self.assertIn("rose: from 3 shops", detail)
        # From the brand site's page text rather than its notes list: say so, and on how many of its perfumes.
        add(self.con, "versace.com", "Versace", "Bright Crystal", top=["Yuzu"], mentioned=["Yuzu", "Date"], install="v")
        add(self.con, "versace.com", "Versace", "Eros", top=["Mint"], mentioned=["Date"], install="v")
        add(self.con, "versace.com", "Versace", "Dylan Blue", top=["Fig"], install="v")
        seen = self.gate.site_mentions(self.con)
        self.assertEqual(seen[("versace.com", "date")], (2, 3))
        self.assertNotIn(("versace.com", "yuzu"), seen)                          # also in its notes list
        old["notes"]["top"][0].update(name="Date", en="date", official="versace.com")
        [(_, _, detail)] = self.gate.changes(old, new, seen)
        self.assertIn("date: only in versace.com’s page text, not a notes list (on 2 of its 3 perfumes)", detail)

    def test_capitals_are_written_normally(self):
        self.perfume(self.con, "Initio", "OUD FOR GREATNESS", install="c")
        catalog.build(self.con)
        self.run_gate()
        self.assertIn("Oud for Greatness", [p["name"] for p in self.shown().values()])

    def test_two_perfumes_joined_are_held(self):
        g = self.gate
        self.assertIn("two perfumes joined (×)", g.name_problems("Can't Get Enough × Side Effect", "Initio"))
        self.assertIn("two perfumes joined (×)", g.name_problems("Side Effect x Rehab", "Initio"))
        self.assertEqual(g.name_problems("Oud for Greatness", "Initio"), [])
        self.assertEqual(g.name_problems("XJ 1861 Naxos", "Xerjoff"), [])


class NamesOf20261223(unittest.TestCase):
    """Found in the scan of 2026-12-23."""

    def test_the_house_in_another_spelling(self):
        for name, house, shown in (("YSL Mon Paris", "ysl", "Mon Paris"), ("Paco Rabanne Invictus", "paco rabanne", "Invictus"),
                                   ("Mont Blanc Legend", "montblanc", "Legend"), ("Lattafa | Asad", "lattafa", "Asad"),
                                   ("Gentlemen Only Givenchy", "givenchy", "Gentlemen Only"),
                                   ("Private Blend Fragrances Oud Wood", "tom ford", "Oud Wood"),
                                   # part of the name: these stay
                                   ("Miss Dior", "dior", "Miss Dior"), ("Bleu de Chanel", "chanel", "Bleu de Chanel"),
                                   ("Terre d'Hermès", "hermes", "Terre d'Hermès"), ("Boss Bottled", "hugo boss", "Boss Bottled"),
                                   ("Armani Code", "armani", "Armani Code"), ("Flower by Kenzo", "kenzo", "Flower by Kenzo")):
            self.assertEqual(catalog.display_name(name, house), shown)
        self.assertEqual(catalog.brand_key("Lataffa"), "lattafa")
        self.assertEqual(catalog.brand_key("Mont Blanc"), "montblanc")

    def test_scent_descriptions_and_a_double_concentration(self):
        f = catalog.fact_name
        self.assertEqual(f("N°22 Bloemig - Poederig - Aldehydeachtig", "edp"), "N°22")
        self.assertEqual(f("Citrusachtig - Fris - Bloemig", "edc"), "")      # only a description: no perfume
        self.assertEqual(f("Bright Crystal Parfum", "parfum"), "Bright Crystal")
        self.assertEqual(f("Le Male Le Parfum", "parfum"), "Le Male Le Parfum")
        self.assertEqual(f("Bright Crystal Parfum", ""), "Bright Crystal Parfum")
        self.assertEqual(f("Honig", "edp"), "Honig")

    def test_men_and_women_with_one_name(self):
        con = db()
        men, women = ["Mint", "Green Apple", "Lemon", "Geranium"], ["Pomegranate", "Peony", "Jasmine", "Lemon"]
        add(con, "douglas.nl", "Versace", "Eros", top=men, conc="edt", gender="m", install="a")
        add(con, "versace.com", "Versace", "Eros", top=women, conc="edt", gender="f", install="b")
        add(con, "parfumcenter.nl", "Versace", "Eros", top=men, conc="edt", gender="", install="c")
        catalog.build(con)
        got = {(r["name"], r["gender"]): r["shops"] for r in con.execute("SELECT name, gender, shops FROM catalog")}
        self.assertEqual(got, {("Eros", "m"): 2, ("Eros Pour Femme", "f"): 1})

    def test_coco_is_not_coconut(self):
        con = db()
        add(con, "chanel.com", "Chanel", "Coco Mademoiselle", install="a")
        con.execute("UPDATE facts SET notes=?", (json.dumps({"top": [], "heart": [], "base": [], "mentioned": ["Coco", "Jasmijn"]}),))
        catalog.build(con)
        notes = catalog.perfume(con, catalog.search(con, "coco")[0]["id"])["notes"]
        self.assertEqual([n["key"] for t in notes.values() for n in t], ["jasmine"])

    def test_short_names_of_houses_are_found(self):
        con = db()
        add(con, "douglas.nl", "Yves Saint Laurent", "Black Opium", install="a")
        catalog.build(con)
        self.assertEqual(len(catalog.search(con, "ysl black opium")), 1)

    def test_new_spellings(self):
        for raw, key in (("Tangerine", "mandarin"), ("Texas Cedar", "cedar"), ("Kanel", "cinnamon"), ("Theeblaadjes", "tea"),
                         ("Opopanax", "opoponax"), ("Meidoorn", "hawthorn"), ("Kasjmiermuskus", "cashmeran")):
            self.assertEqual(catalog.note_key(raw), key)


if __name__ == "__main__":
    unittest.main()
