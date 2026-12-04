"""Page views behind "most popular" (views.py) and the Worker's POST /views/hit."""
import sqlite3
import unittest
from datetime import date

import views


class Views(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        views.init(self.con)
        views._seen["day"] = ""

    def test_one_count_per_visitor_per_perfume_per_day(self):
        d = date(2026, 12, 4)
        self.assertTrue(views.hit(self.con, "a" * 12, "1.2.3.4", d))
        self.assertFalse(views.hit(self.con, "a" * 12, "1.2.3.4", d))   # a reload
        self.assertTrue(views.hit(self.con, "b" * 12, "1.2.3.4", d))    # another perfume
        self.assertTrue(views.hit(self.con, "a" * 12, "5.6.7.8", d))    # another person
        self.assertTrue(views.hit(self.con, "a" * 12, "1.2.3.4", date(2026, 12, 5)))   # the next day
        self.assertEqual(views.recent(self.con, today=date(2026, 12, 5)), {"a" * 12: 3, "b" * 12: 1})
        # Nothing about the visitor is stored: only id, day, count.
        cols = [r[1] for r in self.con.execute("PRAGMA table_info(page_views)")]
        self.assertEqual(cols, ["id", "day", "n"])

    def test_window_and_pruning(self):
        self.con.execute("INSERT INTO page_views VALUES ('old000000000', '2026-01-01', 50)")
        self.con.execute("INSERT INTO page_views VALUES ('new000000000', '2026-12-01', 2)")
        self.assertEqual(views.recent(self.con, today=date(2026, 12, 4)), {"new000000000": 2})
        views.init(self.con)   # older than KEEP_DAYS: gone
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM page_views").fetchone()[0], 1)

    def test_score_views_first_shops_help(self):
        seen = {"x": 40}
        self.assertEqual(views.score({"id": "x", "shops": 2}, seen), 40 + 2 * views.SHOP_WEIGHT)
        self.assertEqual(views.score({"id": "y", "shops": 5}, seen), 5 * views.SHOP_WEIGHT)
        self.assertGreater(views.score({"id": "x", "shops": 1}, seen), views.score({"id": "y", "shops": 9}, seen))


if __name__ == "__main__":
    unittest.main()
