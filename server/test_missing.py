"""Tests for missing.py (the "missing notes" list on the review page). Run: python test_missing.py"""
import json
import sqlite3
import unittest

import catalog
import missing
import obf


def db(rows):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    catalog.init(con)
    for i, (brand, name, conf, shops, notes) in enumerate(rows):
        data = {"notes": {"top": [{"name": n} for n in notes], "heart": [], "base": []}, "shopList": shops}
        con.execute("INSERT INTO catalog VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (f"p{i}", brand, name, "edp", None, name.lower(), len(shops), 1, conf, "", json.dumps(data), 0))
    return con


ROWS = [("Dior", "Sauvage", 3, ["douglas.nl", "notino.nl"], ["bergamot"]),          # has a page: not listed
        ("Dior", "Addict", 0, ["douglas.nl"], []),
        ("Viktor&Rolf", "Spicebomb Extreme", 2, ["douglas.nl", "notino.nl"], ["tobacco"]),
        ("Van Gils", "Strictly", 0, ["douglas.nl"], ["lavender", "cedar"]),
        ("Gisada", "Ambassador", 0, ["douglas.nl", "notino.nl"], []),
        ("Enchanteur", "Romantic", 0, [obf.SOURCE], [])]


class Todo(unittest.TestCase):
    def test_groups_and_order(self):
        brand, shops = missing.todo(db(ROWS), page_min=3)
        self.assertEqual([x["name"] for x in brand], ["Spicebomb Extreme", "Addict"])     # closest to a page first
        self.assertIn("dior.com", brand[1]["sites"])
        # one shop already named notes: a second shop confirms them, so it comes first
        self.assertEqual([x["name"] for x in shops][0], "Strictly")
        self.assertNotIn("Sauvage", [x["name"] for x in brand + shops])
        self.assertEqual(shops[-1]["seen"], [])                                             # Open Beauty Facts is no shop

    def test_a_source_that_already_sent_its_notes_is_not_offered_again(self):
        con = db([("Tom Ford", "Azure Lime", 2, ["tomfordbeauty.com"], ["lime", "cardamom"]),
                  ("Van Gils", "Strictly", 0, ["douglas.nl"], ["lavender"])])
        brand, shops = missing.todo(con, page_min=3)
        self.assertEqual(brand, [])
        self.assertEqual([x["name"] for x in shops], ["Azure Lime", "Strictly"])
        page = missing.html_page(con, "k" * 30, page_min=3)
        strictly = page[page.index("Strictly"):]
        self.assertIn("notino.nl/search", strictly)
        self.assertNotIn("douglas.nl/nl/search", strictly)

    def test_brand_site_that_gave_no_notes_is_offered_again(self):
        # jomalone.co.uk sent names but no notes until the extension could read its pyramid (2026-12-03).
        con = db([("Jo Malone", "Wood Sage & Sea Salt", 0, ["jomalone.co.uk"], [])])
        if "jomalone.co.uk" not in catalog.OFFICIAL_SITES:
            self.skipTest("jomalone.co.uk not an official site")
        brand, shops = missing.todo(con, page_min=3)
        self.assertEqual([x["name"] for x in brand], ["Wood Sage & Sea Salt"])

    def test_page_groups(self):
        con = db(ROWS + [("Van Gils", "Between Sheets", 0, ["parfumwebshop.nl"], ["lemon", "lilac", "patchouli"])])
        page = missing.html_page(con, "k" * 30, page_min=3)
        self.assertIn("One shop visit away (2)", page)          # Strictly and Between Sheets
        self.assertIn("Seen at a shop, but no notes (1)", page)  # Gisada Ambassador
        self.assertIn("Only a barcode so far (1)", page)        # Enchanteur Romantic
        self.assertIn("<b>1</b> with a page", page)
        guilty = page[page.index("Between Sheets"):page.index("</li>", page.index("Between Sheets"))]
        self.assertIn("douglas.nl", guilty)
        self.assertNotIn("parfumwebshop.nl/catalogsearch", guilty)   # it came from there

    def test_top_for_the_email(self):
        con = db(ROWS + [("Tom Ford", "Azure Lime", 2, ["tomfordbeauty.com"], ["lime"])])
        t = missing.top(con, 3, page_min=3)
        self.assertEqual([x["item"] for x in t], ["Viktor&Rolf Spicebomb Extreme (edp)", "Tom Ford Azure Lime (edp)",
                                                  "Dior Addict (edp)"])                    # 2/3 first, brand before shop
        self.assertEqual(t[0]["links"][0][0], "Brand site")
        self.assertEqual([l[0] for l in t[1]["links"]], ["Douglas", "Notino", "Parfumwebshop"])

    def test_page_escapes_and_links(self):
        con = db(ROWS + [("<b>Evil</b>", "<script>x</script>", 0, ["douglas.nl"], [])])
        page = missing.html_page(con, "k" * 30, page_min=3)
        self.assertNotIn("<script>x", page)
        self.assertIn("site%3Adior.com", page)
        # The buttons open the product page itself (first result on that site); the search stays as a second link.
        self.assertIn("https://duckduckgo.com/?q=%5C+site%3Anotino.nl+%22Van+Gils%22+Strictly+Eau+de+Parfum", page)
        self.assertIn('href="https://duckduckgo.com/?q=%5C+site%3Adior.com+Dior+Addict', page)
        self.assertTrue(all(l[1].startswith("https://duckduckgo.com/?q=%5C+site%3A")
                            for x in missing.top(con, 5, page_min=3) for l in x["links"]))
        self.assertIn("notino.nl/search.asp?exps=Van+Gils+Strictly+Eau+de+Parfum", page)
        self.assertIn("/review?key=" + "k" * 30, page)


if __name__ == "__main__":
    unittest.main()
