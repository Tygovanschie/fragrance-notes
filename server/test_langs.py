"""Checks the website languages in langs/*.json against English. Run: python test_langs.py

Every file must have the same texts as English (a missing text would silently stay English), keep every placeholder
({n}, {brand}, {q} …) and give enough plural forms for its language's rule (pages.plural_form)."""
import json
import os
import re
import unittest

import accords
import pages

DIR = pages.LANG_DIR
FILES = sorted(f for f in os.listdir(DIR) if re.fullmatch(r"[a-z]{2}\.json", f))   # not notes_xx.json
UNUSED = {"owns"}   # the "I own this perfume" box is gone from the site
FORMS = {"zh": 1, "ja": 1, "ko": 1, "ru": 3, "uk": 3, "sr": 3, "cs": 3, "ro": 3, "ar": 4}


def holes(s):
    return sorted(set(re.findall(r"\{[a-z]+\}", s)))


class Languages(unittest.TestCase):
    def test_every_file_is_complete_and_keeps_its_placeholders(self):
        en = pages.T["en"]
        for f in FILES:
            lang = f[:2]
            with self.subTest(lang=lang):
                d = json.load(open(os.path.join(DIR, f), encoding="utf-8"))
                t = d["T"]
                want = {k for k, v in en.items() if k not in UNUSED and k not in ("scale",)}
                self.assertEqual(sorted(want - set(t)), [], "missing texts")
                for k, v in en.items():
                    if k not in t:
                        continue
                    if callable(v):
                        forms = t[k]
                        self.assertGreaterEqual(len(forms), FORMS.get(lang, 2), k)
                        self.assertTrue(any("{n}" in x for x in forms), k)   # Arabic spells out 1 and 2
                    elif isinstance(v, str):
                        self.assertEqual(holes(t[k]), holes(v), k)
                    elif isinstance(v, dict) and k != "voteMsg":
                        self.assertEqual(sorted(t[k]), sorted(v), k)
                self.assertEqual(len(t["months"]), 12)
                self.assertEqual(sorted(d["SCALES"]), sorted(en["scale"]))
                self.assertTrue(all(len(x) == 5 for x in d["SCALES"].values()))
                for k, v in pages.HOME["en"].items():
                    self.assertIn(k, d["HOME"], k)
                    self.assertEqual(holes(d["HOME"][k]), holes(v), k)
                for k, v in pages.CMP["en"].items():
                    self.assertEqual(holes(d["CMP"][k]), holes(v), k)
                self.assertEqual(sorted(d["ACCORDS"]), sorted(accords.NAMES["en"]))
                self.assertEqual(len(d["REGION_T"]), 4)
                self.assertEqual(len(d["PAGER"]), 3)

    def test_note_files_name_every_note(self):
        import catalog
        for lang, d in pages.NOTE_I18N.items():
            with self.subTest(lang=lang):
                if lang != "nl":   # Dutch names are in catalog.NOTE_WORDS
                    self.assertEqual(sorted(set(catalog.NOTE_EN) - set(d["names"])), [], "notes without a name")
                for k, tr in d["texts"].items():
                    self.assertIn(k, catalog.NOTE_EN)
                    self.assertRegex(tr["h"], r"^[0-9a-f]{10}$")
                    self.assertTrue(tr["s"])
        # A translation is only used for the English text it was made from.
        pages.TEXTS["zz test"] = {"smell": "Smells of tests.", "origin": ""}
        pages.NOTE_I18N.setdefault("de", {"names": {}, "texts": {}})["texts"]["zz test"] = {
            "h": pages.text_hash(pages.TEXTS["zz test"]), "s": "Riecht nach Tests."}
        self.assertEqual(pages.note_text("zz test", "de")["smell_de"], "Riecht nach Tests.")
        pages.TEXTS["zz test"] = {"smell": "Smells of tests, changed.", "origin": ""}
        self.assertNotIn("smell_de", pages.note_text("zz test", "de"))
        del pages.TEXTS["zz test"], pages.NOTE_I18N["de"]["texts"]["zz test"]

    def test_loaded_and_plural_rules(self):
        self.assertEqual(len(pages.LANGS), 8 + len(FILES))
        self.assertEqual(pages.T["ru"]["perfumes"](21), "21 аромат")
        self.assertEqual(pages.T["ru"]["perfumes"](3), "3 аромата")
        self.assertEqual(pages.T["ru"]["perfumes"](11), "11 ароматов")
        self.assertEqual(pages.T["cs"]["perfumes"](4), "4 parfémy")
        self.assertEqual(pages.T["ro"]["perfumes"](20), "20 de parfumuri")
        self.assertEqual(pages.T["ar"]["perfumes"](2), "عطران")
        self.assertEqual(pages.T["ja"]["perfumes"](5), "5 本の香水")
        self.assertEqual(pages.money(1234.5, "EUR", "ru"), "€1.234,50")
        self.assertEqual(pages.money(1234.5, "EUR", "ja"), "€1,234.50")


if __name__ == "__main__":
    unittest.main()
