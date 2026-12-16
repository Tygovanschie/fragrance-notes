"""Tests for the public web pages (pages.py), through the real server on a temporary database.
Run: python test_pages.py   (inside the container: docker compose run --rm --no-deps api python test_pages.py)"""
import io
import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

TMP = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(TMP, "pages.db")
os.environ["IMG_DIR"] = os.path.join(TMP, "img")
os.environ["NOTE_IMG_DIR"] = os.path.join(TMP, "notes")
import app  # noqa: E402
import catalog  # noqa: E402
import pages  # noqa: E402
import accords  # noqa: E402
import panel_api  # noqa: E402
import votes  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPEN = urllib.request.build_opener(NoRedirect)


def get(path):
    try:
        with OPEN.open(BASE + path, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), e.headers


def get_json(path):
    s, body, _ = get(path)
    return s, json.loads(body)


def add(con, shop, brand, name, top=(), heart=(), base=(), gtins=(), pid=None, conc="edp", gender="m"):
    con.execute("INSERT INTO facts (install, day, shop, perfume_id, brand, name, conc, gender, lang, sizes, gtins, notes, families) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("i-" + shop, "2026-11-24", shop, pid, brand, name, conc, gender, "nl", json.dumps([50, 100]),
                 json.dumps(list(gtins)), json.dumps({"top": list(top), "heart": list(heart), "base": list(base)}), "[]"))


class FakeOBF:
    """Stands in for urllib.request.urlopen: answers the OBF product API and the image download."""
    def __init__(self, image=JPEG, has=True):
        self.image, self.has, self.calls = image, has, []

    def __call__(self, req, timeout=None):
        url = req.full_url
        self.calls.append(url)
        if "/api/v2/product/" in url:
            if self.has == 404:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b'{"status":0}'))
            body ={"status": 1, "product": {"image_front_url": "https://images.openbeautyfacts.org/x/front.400.jpg"}} \
                if self.has else {"status": 0}
            return io.BytesIO(json.dumps(body).encode())
        return io.BytesIO(self.image)


class PagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global BASE
        cls.srv = app.make_server(0)
        BASE = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        with app.db() as con:
            for t in ("facts", "reports", "daily_lows", "page_images", "catalog", "catalog_keys", "catalog_gtins", "votes", "note_images"):
                con.execute(f"DELETE FROM {t}")
            # Published: 4 notes confirmed by two shops.
            for shop in ("douglas.nl", "notino.nl"):
                add(con, shop, "Armani", "Stronger With You Intensely", top=["Roze peper", "Jenever"],
                    heart=["Kaneel"], base=["Tonkaboon", "Vanille"] if shop == "douglas.nl" else ["Tonkaboon"],
                    gtins=["3614272225695"], pid=52802)
            # Not published: only 1 confirmed note.
            for shop in ("douglas.nl", "notino.nl"):
                add(con, shop, "Gucci", "Guilty", top=["Mandarijn"], heart=["Lila"] if shop == "douglas.nl" else [],
                    gtins=["8005610298900"], gender="f")
            # Escaping: a brand with markup, published.
            for shop in ("douglas.nl", "notino.nl"):
                add(con, shop, "<b>Evil</b>", 'Name "<script>x</script>', top=["Bergamot", "Ceder"], base=["Muskus"])
            catalog.build(con)
            con.commit()
        pages._cache["stamp"] = None

    def pid(self, name):
        with app.db() as con:
            return con.execute("SELECT id FROM catalog WHERE name LIKE ?", (f"%{name}%",)).fetchone()[0]

    def test_no_crawler_trap(self):
        """Crawl the site like a bot that ignores robots.txt and rel=nofollow: every <a href> on our pages, from the
        home page. The number of addresses must stay bounded (pages per perfume, note, brand, plus a few lists).
        2026-12-05: /match linked 30 new combinations from every page, bots walked them and used up Cloudflare's
        daily limit. A new page that builds addresses from choices must use forms, not links, or this test fails."""
        with app.db() as con:
            idx = pages.index(con)
            n = len(idx["perfumes"]) + len(idx["notes"]) + len(idx["brands"])
        limit = 6 * n + 60   # perfume, rate, vs pages … per item, generously; a trap grows without end
        lang = re.compile(r"^/(?:%s)(?:/|$)" % "|".join(l for l in pages.LANGS if l != "en"))
        seen, todo = {"/"}, ["/"]
        while todo and len(seen) <= limit:
            path = todo.pop()
            code, body, _ = get(path)
            if code != 200:
                continue
            for href in re.findall(r'<a\b[^>]*\bhref="(/[^"#]*)', body):
                href = href.replace("&amp;", "&")
                if lang.match(href) or href.startswith(("/photo/", "/assets/")):
                    continue   # other languages repeat the English pages; photos are files
                if href not in seen:
                    seen.add(href)
                    todo.append(href)
        self.assertLessEqual(len(seen), limit, "endless addresses, e.g.: " + ", ".join(sorted(seen, key=len)[-5:]))
        self.assertFalse([u for u in seen if re.search(r"[?&]p=[^&]*,", u)], "links that combine perfumes")

    def test_match_page(self):
        pid = self.pid("Stronger With You Intensely")
        code, body, _ = get("/match")
        self.assertEqual(code, 200)
        self.assertIn("Find your match", body)
        self.assertNotIn("noindex", body)                                   # the empty page may be found
        self.assertIn('href="/match" aria-current="page"', body)            # in the menu
        self.assertEqual(body.count('class="mempty"'), 4)                   # the first of five slots is the picker
        self.assertIn('<li class="mslot"><details class="mpick">', body)     # closed until clicked
        self.assertIn(f'<button name="add" value="{pid}">', body)              # popular ones in its list
        code, body, _ = get(f"/match?p={pid},nope,{pid}")
        self.assertEqual(code, 200)
        self.assertIn("noindex", body)
        self.assertEqual(body.count('class="mchip"'), 1)                    # unknown and doubles dropped
        self.assertIn("Your scent profile", body)
        self.assertIn('class="astrip', body)
        self.assertIn('class="mprofile"', body)
        self.assertIn("1/5", body)
        lst = body[body.index('id="mhits"'):]
        lst = lst[:lst.index("</ul>")]
        self.assertIn("Most popular", lst)
        self.assertNotIn(f'<button name="add" value="{pid}">', lst)            # already chosen: not offered
        self.assertNotIn('href="/match?p=', body)                             # buttons, not links crawlers walk
        other = re.search(r'<button name="add" value="([0-9a-f]{12})">', lst)
        self.assertTrue(other)
        _, body, _ = get(f"/match?p={pid}&q=evil")
        self.assertIn('<details class="mpick" open>', body)               # a search without JavaScript: open
        self.assertIn("&lt;b&gt;Evil&lt;/b&gt;", body)                      # escaped
        self.assertNotIn("<b>Evil</b>", body)
        self.assertIn('class="listsearch mfind"', body)
        self.assertIn('<script src="/assets/live.js', body)
        _, body, _ = get(f"/match?p={pid}&add={other.group(1)}")             # ?add= still adds
        self.assertEqual(body.count('class="mchip"'), 2)
        self.assertIn("form.mfind", pages.LIVE_JS)
        self.assertIn("details.mpick", pages.LIVE_JS)
        self.assertIn("Vind je match", get("/nl/match")[1])
        self.assertIn("/match", get("/sitemap-en.xml")[1])
        for lang in pages.LANGS:
            self.assertEqual(sorted(pages.MATCH[lang]), sorted(pages.MATCH["en"]), lang)

    def test_discontinued_marked_by_hand(self):
        import lifecycle
        from datetime import date
        pid = self.pid("Stronger With You Intensely")
        key = urllib.parse.quote(app.REVIEW_KEY)
        self.assertEqual(get("/review/discontinued")[0], 404)
        self.assertEqual(get("/review/discontinued?key=wrong")[0], 404)
        code, body, _ = get(f"/review/discontinued?key={key}&q=stronger")
        self.assertEqual(code, 200)
        self.assertIn("Mark discontinued", body)
        self.assertIn("Stronger With You Intensely", body)
        self.assertNotIn('class="discnote"', get(f"/perfume/{pid}")[1] + get(f"/perfume/{pid}")[1])
        post = lambda k, status: urllib.request.Request(
            BASE + "/review/discontinued", method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"},
            data=urllib.parse.urlencode({"key": k, "id": pid, "status": status, "q": "stronger"}).encode())
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(post("wrong", "discontinued"), timeout=5)
        self.assertEqual(e.exception.code, 404)
        with urllib.request.urlopen(post(app.REVIEW_KEY, "discontinued"), timeout=5) as r:   # 303 back to the page
            self.assertIn("Marked discontinued: Armani Stronger With You Intensely", r.read().decode())
        with app.db() as con:
            self.assertEqual(lifecycle.status_of(con, pid), "discontinued")
            page = pages.perfume_page(con, pid, None, "nl")[1]
            cards = pages.database_page(con, None, "en")
        self.assertIn('<p class="discnote"><b>Uit productie</b>', page)
        self.assertIn('<b class="disc">Discontinued</b>', cards)
        self.assertEqual(cards.count('class="disc"'), 1)                    # only the marked one
        with urllib.request.urlopen(post(app.REVIEW_KEY, "clear"), timeout=5) as r:
            self.assertIn("Undone", r.read().decode())
        with app.db() as con:
            self.assertIsNone(lifecycle.status_of(con, pid))
            self.assertFalse(lifecycle.mark(con, pid, "gone"))                # only known statuses
            # A mark follows a merge into another id.
            lifecycle.mark(con, "oldid", "discontinued")
            con.execute("INSERT OR REPLACE INTO catalog_moved (old, new, day) VALUES ('oldid', 'newid', '2026-12-04')")
            self.assertEqual(lifecycle.status_of(con, "newid"), "discontinued")
            con.execute("DELETE FROM catalog_moved")
            lifecycle.mark(con, "oldid", None)
        # Not seen lately: a hint for the review page only, never on the website while SHOW_UNSEEN is off.
        ps = [{"id": "a", "lastSeen": "2026-01-01"}, {"id": "b", "lastSeen": "2026-11-30"}, {"id": "c"}]
        self.assertEqual([p["id"] for p in lifecycle.unseen(ps, date(2026, 12, 4))], ["a"])
        self.assertFalse(lifecycle.SHOW_UNSEEN)
        for lang in pages.LANGS:
            self.assertIn(lang, pages.DISC)

    def test_brand_site_confirms_notes(self):
        # Guilty has 1 confirmed note (no page). Gucci's own site names three more in its text: now it has a page.
        with app.db() as con:
            con.execute("INSERT INTO facts (install, day, shop, perfume_id, brand, name, conc, gender, lang, sizes, gtins, notes, families) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        ("i-gucci", "2026-11-25", "gucci.com", None, "Gucci", "Guilty", "edp", "f", "en", "[50]", "[]",
                         json.dumps({"top": [], "heart": [], "base": [], "mentioned": ["Lilac", "Peach", "Patchouli"]}), "[]"))
            catalog.build(con)
            con.commit()
        pages._cache["stamp"] = None
        code, body, _ = get(f"/perfume/{self.pid('Guilty')}-gucci-guilty")
        self.assertEqual(code, 200)
        self.assertIn("✓ Confirmed by the brand's own website: gucci.com", body)
        _, nl, _ = get(f"/nl/perfume/{self.pid('Guilty')}-gucci-guilty")
        self.assertIn("Bevestigd door de eigen website van het merk: gucci.com", nl)
        _, other, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertNotIn('class="official"', other)

    def test_only_perfumes_with_enough_confirmed_notes_get_a_page(self):
        pid = self.pid("Intensely")
        code, body, h = get(f"/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertEqual(code, 200, body[:300])
        self.assertIn("Stronger With You Intensely", body)
        self.assertIn('class="tile"', body)
        self.assertIn("Vanilla", body)        # one shop only: shown, not confirmed
        self.assertIn("Also named by one shop (1)", body)   # not in the pyramid, in the list underneath
        self.assertIn("Vanilla <small>(douglas.nl)</small>", body)
        self.assertNotIn('class="note one"', body)
        self.assertIn('rel="canonical"', body)
        self.assertIn("default-src 'none'", h["Content-Security-Policy"])
        self.assertIn("script-src 'self';", h["Content-Security-Policy"])                 # only our own file, no inline code
        # Only the JSON-LD data block and seen.js (the view count, a site file with this perfume's id).
        tags = re.findall(r'<script(?! type="application/ld\+json")[^>]*>', body)
        self.assertEqual(len(tags), 1)
        self.assertTrue(tags[0].startswith(f'<script src="/seen.js?v=2" data-id="{pid}" data-name="Stronger With You Intensely"'))
        self.assertIn(f'data-path="/perfume/{pid}-armani-stronger-with-you-intensely"', tags[0])
        self.assertIn('<section class="card recent" id="recent" hidden', body)   # filled by seen.js, from the browser only
        self.assertIn("connect-src 'self' https://api.fragrancenotes.app;", h["Content-Security-Policy"])
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', body).group(1))
        self.assertEqual((ld["@type"], ld["name"], ld["brand"]["name"]), ("Product", "Stronger With You Intensely", "Armani"))
        # The search snippet answers "what are the top notes of …": the confirmed notes per layer.
        self.assertIn("Top: Juniper, Pink pepper; Heart: Cinnamon; Base: Tonka bean", ld["description"])
        _, de, _ = get(f"/de/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertIn("Kopf: ", re.search(r'<meta name="description" content="([^"]*)"', de).group(1))
        self.assertIn('hreflang="nl"', body)
        code, body, _ = get(f"/perfume/{self.pid('Guilty')}")
        self.assertEqual(code, 404)
        self.assertIn("noindex", body)

    def test_compare_published_perfumes_only(self):
        a, b, g = self.pid("Intensely"), self.pid("script"), self.pid("Guilty")
        code, body, _ = get("/compare")
        self.assertEqual(code, 200)
        self.assertIn("noindex", body)
        # Picked the way /match picks (pages.picker), in two slots: the first opens into a search with a list.
        self.assertIn('<ul class="mchips n2"><li class="mslot"><details class="mpick">', body)
        self.assertEqual(body.count('class="mempty"'), 1)
        self.assertIn(f'<button name="add" value="{a}">', body)              # the most popular to start from
        self.assertIn("/assets/live.js", body)                              # the list follows the typing, as on /match
        self.assertEqual(pages.CMP_MAX, 2)
        _, body, _ = get(f"/compare?p={a},{b},{g},zzz")
        self.assertEqual(body.count('class="ccol"'), 2)                     # Guilty has no page, zzz isn't a perfume
        self.assertNotIn("<script>x", body)
        self.assertIn(f'<form action="/compare"><input type="hidden" name="p" value="{b}"><button class="mx"', body)  # remove one
        self.assertNotIn('href="/compare?p=', body)                         # no links for crawlers to walk every combination
        self.assertIn('<small>2/2</small>', body)
        self.assertNotIn('class="mslot"', body)                             # two is the most: no free slot
        self.assertIn("Two is the most", body)
        self.assertIn('class="cgrid n2"', body)
        self.assertNotIn('class="ccol cnext"', body)
        _, body, _ = get(f"/compare?p={a}")
        self.assertIn('<small>1/2</small>', body)
        self.assertIn('<a class="ccol cnext" href="#mp-h">', body)          # the empty second column opens the picker
        _, body, _ = get(f"/compare?p={a}&q=evil")
        self.assertIn('<details class="mpick" open>', body)                 # a search without JavaScript: open
        self.assertIn(f'<button name="add" value="{b}">', body)              # the search adds the hit (a form button)
        self.assertEqual(get(f"/compare?p={a}&add={b}")[1].count('class="ccol"'), 2)
        self.assertIn(f'name="p" value="{a}"', body)
        _, body, _ = get(f"/nl/compare?p={a}&q=zzzz")
        self.assertIn("Geen parfum in de database past bij", body)
        _, page, _ = get(f"/perfume/{a}-armani-stronger-with-you-intensely")
        self.assertIn(f'<form class="hacts" action="/compare" method="get"><button class="btn ghost" name="p" value="{a}">', page)
        self.assertNotIn('href="/compare?', page)                           # a form, not a link: nothing for crawlers to walk
        self.assertLess(page.index('id="vote-h"'), page.index("</main>"))

    def test_vs_pages_for_similar_perfumes(self):
        fake = {"perfumes": [{"id": "a"}, {"id": "b"}, {"id": "c"}], "byId": {"a": 1, "b": 1, "c": 1},
                "similar": {"a": [("b", .5, []), ("x", .4, [])], "b": [("a", .5, [])]}}
        self.assertEqual(pages.vs_pairs(fake), {("a", "b")})                  # once per pair, only published ones
        # The test perfumes don't smell alike, so this test makes Stronger With You Intensely and the other one a pair.
        with app.db() as con:
            idx = pages.index(con)
        a, b = idx["byId"][self.pid("Intensely")], idx["byId"][self.pid("script")]
        saved, idx["vs"] = idx.get("vs"), {tuple(sorted((a["id"], b["id"])))}
        self.addCleanup(lambda: idx.pop("vs", None) if saved is None else idx.update(vs=saved))
        path = pages.vs_path(a, b)
        self.assertEqual(path, pages.vs_path(b, a))                           # one address whatever the order
        self.assertIn(f'href="{path}"', pages.vs_links(idx, a, [b], "en"))    # the link under "Smells similar"
        a, b = sorted((a, b), key=lambda p: p["id"])
        code, body, _ = get(path)
        self.assertEqual(code, 200)
        self.assertNotIn("noindex", body)                                     # for search engines, unlike /compare
        self.assertIn(f'<link rel="canonical" href="https://fragrancenotes.app{path}">', body)
        self.assertIn(f"<h1>{pages.e(a['name'])} vs {pages.e(b['name'])}</h1>", body)
        self.assertEqual(body.count('class="ccol"'), 2)
        self.assertNotIn('id="add"', body)                                    # no add column, a link to /compare instead
        self.assertNotIn('class="mpicks"', body)                             # a fixed pair: nothing to pick here
        self.assertIn(f'name="p" value="{a["id"]},{b["id"]}"', body)
        self.assertNotIn('href="/compare?', body)
        self.assertIn('"@type": "BreadcrumbList"', body)
        self.assertIn("vergeleken", get("/nl" + path)[1])
        code, _, h = get(f"/vs/{b['id']}-{a['id']}")                           # other order, no words: to the address
        self.assertEqual((code, h["Location"]), (301, path))
        with app.db() as con:                                                 # an id that merged into another: on to the pair
            con.execute("INSERT INTO catalog_moved (old, new, day) VALUES ('0123456789ab', ?, '2026-12-16')", (a["id"],))
        code, _, h = get(f"/nl/vs/0123456789ab-{b['id']}-old-name-vs-other")
        with app.db() as con:
            con.execute("DELETE FROM catalog_moved")
        self.assertEqual((code, h["Location"]), (301, "/nl" + path))
        self.assertIn(path, get("/sitemap-en.xml")[1])
        code, index_, _ = get("/sitemap.xml")
        self.assertIn("<sitemapindex", index_)
        self.assertIn("<loc>https://fragrancenotes.app/sitemap-de.xml</loc>", index_)
        self.assertEqual(get("/sitemap-xx.xml")[0], 404)
        self.assertEqual(get("/vs/000000000000-111111111111")[0], 404)
        for lang in pages.LANGS:                                              # every language has the texts
            v, en = pages.vs_text(lang), pages.vs_text("en")
            self.assertEqual(sorted(v), sorted(en))
            self.assertTrue(all("{a}" in v[k] and "{b}" in v[k] for k in ("vsTitle", "vsLead")), lang)

    def test_wrong_slug_redirects_to_the_canonical_path(self):
        pid = self.pid("Intensely")
        code, _, h = get(f"/perfume/{pid}")
        self.assertEqual(code, 301)
        self.assertEqual(h["Location"], f"/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertEqual(get("/perfume/000000000000-x")[0], 404)
        self.assertEqual(get("/perfume/../../etc/passwd")[0], 404)

    def test_values_are_escaped(self):
        code, body, _ = get(f"/perfume/{self.pid('script')}")
        self.assertEqual(code, 301)
        code, body, _ = get(get(f"/perfume/{self.pid('script')}")[2]["Location"])
        self.assertEqual(code, 200)
        self.assertNotIn("<script>x", body)
        self.assertNotIn("<b>Evil</b>", body)
        self.assertIn("&lt;b&gt;Evil&lt;/b&gt;", body)

    def test_a_note_in_two_layers(self):
        # Both shops put tonka in heart and base: the perfume shows it in both layers, but it is one note (counted once,
        # listed once on the note's page and in the house's signature notes).
        with app.db() as con:
            for shop in ("douglas.nl", "notino.nl"):
                add(con, shop, "Jean Paul Gaultier", "Le Male Elixir", top=["Lavendel"], heart=["Tonkaboon", "Benzoë"],
                    base=["Tonkaboon", "Honing"])
            catalog.build(con)
            con.commit()
            pages._cache["stamp"] = None
            idx = pages.index(con)
        x = idx["notes"]["tonka bean"]
        self.assertEqual(sum(1 for p, _ in x["perfumes"] if p["name"] == "Le Male Elixir"), 1)
        self.assertEqual((x["tiers"]["heart"], x["tiers"]["base"]), (1, 2))   # Elixir in both, Intensely (fixture) in the base
        pid = self.pid("Le Male Elixir")
        body = get(f"/perfume/{pid}-jean-paul-gaultier-le-male-elixir")[1]
        self.assertIn("<b>4 notes</b> confirmed", body)   # lavender, tonka, benzoin, honey
        self.assertEqual(body.count('href="/note/tonka-bean"'), 2)   # in the heart and in the base
        self.assertEqual(get("/note/tonka-bean")[1].count(f"/perfume/{pid}-"), 1)

    def test_note_pages_and_links(self):
        pid = self.pid("Intensely")
        _, body, _ = get(f"/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertIn('href="/note/tonka-bean"', body)
        self.assertIn('href="/note/pink-pepper"', body)
        self.assertNotIn('href="/note/vanilla"', body)     # vanilla is confirmed nowhere: no page
        code, body, _ = get("/note/tonka-bean")
        self.assertEqual(code, 200)
        self.assertIn("Tonka bean", body)
        self.assertIn("Tonkaboon", body)                  # how shops write it
        self.assertIn("Dipteryx odorata", body)           # the reviewed text from note_texts.json
        self.assertIn('class="plist notelist"', body)
        self.assertIn('<span class="ldot l3" title="Base">', body)   # tonka sits in the base of Intensely
        self.assertNotIn('<details class="morelist">', body)        # one perfume: nothing folded
        shown, pages.NOTE_LIST_SHOWN = pages.NOTE_LIST_SHOWN, 0   # with more perfumes than shown, the rest is folded
        pages._cache["stamp"] = None
        try:
            body = get("/note/tonka-bean?x=fold")[1]
        finally:
            pages.NOTE_LIST_SHOWN = shown
        self.assertIn('<details class="morelist"><summary>Show all 1 perfume</summary>', body)
        # The extension's note pop-up: found by any spelling a shop uses, the page in the panel's language.
        n = json.loads(get("/catalog/note?key=Tonkaboon&lang=nl")[1])["note"]
        self.assertEqual((n["key"], n["url"]), ("tonka bean", "https://fragrancenotes.app/nl/note/tonka-bean"))
        self.assertIn("Dipteryx odorata", n["origin"] + n["smell"])
        self.assertIn("Wikipedia", body)
        self.assertIn(f"/perfume/{pid}-", body)
        code, body, _ = get("/note/juniper")
        self.assertEqual(code, 200)
        self.assertNotIn('class="card notesmell"', body)     # no reviewed text: facts only
        self.assertEqual(get("/note/vanilla")[0], 404)
        # Another language with a name quite unlike the English one: the English name in the title too.
        title = lambda b: re.search(r"<title>(.*?)</title>", b).group(1)
        self.assertIn("(Juniper)", title(get("/de/note/juniper")[1]))
        self.assertNotIn("(Tonka bean)", title(get("/de/note/tonka-bean")[1]))     # Tonkabohne: close enough
        self.assertNotIn("(", title(get("/note/juniper")[1]).split("–")[0])
        clip = pages.clip
        self.assertEqual(clip("One two. Three four five six seven.", 12), "One two.")
        self.assertEqual(clip("Ambra riecht salzig und hautähnlich und lange", 30), "Ambra riecht salzig und…")
        self.assertEqual(clip("Short.", 155), "Short.")
        self.assertEqual(get("/note/mandarin")[0], 404)   # only in an unpublished perfume

    def test_database_search_and_sitemap(self):
        code, body, _ = get("/database")
        self.assertEqual(code, 200)
        self.assertIn("Stronger With You Intensely", body)
        self.assertNotIn("Guilty", body)
        self.assertLess(body.index('id="perfumes"'), body.index('class="stats"'))     # perfumes first, then numbers
        self.assertLess(body.index('class="stats"'), body.index('class="part how"'))
        self.assertIn('class="astrip mini"', body)                                      # accord strip on each card
        self.assertEqual(body.count('class="pcard"'), body.count('<div class="pimg">'))              # every card has its square
        self.assertIn('<span class="ph" aria-hidden="true"><svg viewBox="0 0 100 150"', body)          # no photo: a drawn bottle
        self.assertRegex(body, r'<linearGradient id="phg\d+"')                                         # in its accord colours

        self.assertNotIn('class="pcard soon"', body)                                     # no card left alone in a row
        self.assertIn('<form class="dbfind" role="search" action="/database">', body)    # search + filters under "All perfumes"
        self.assertIn('<form class="hsearch" role="search" action="/database/search">', body)  # same header everywhere
        self.assertIn('<form class="hsearch" role="search" action="/nl/database/search">', get("/nl/note/tonka-bean")[1])
        self.assertIn('<script src="/assets/live.js?v=', body)
        self.assertNotIn("<small>", body.split('id="perfumes"')[1].split("</h2>")[0])        # no count next to the title
        # The search filters the same page (also without the script), and pages keep the words.
        _, found, _ = get("/database?q=stronger")
        self.assertIn("Stronger With You Intensely", found)
        self.assertIn("noindex", found)
        _, found, _ = get("/database?q=tonka")                                               # by note, too
        self.assertIn("Stronger With You Intensely", found)
        _, none, _ = get("/database?q=zzzz")
        self.assertIn('class="nomatch"', none)
        self.assertEqual(pages.db_link("en", 48, 2, "tom ford"), "/database?q=tom+ford&amp;show=48&amp;page=2#perfumes")
        with urllib.request.urlopen(BASE + "/assets/live.js", timeout=5) as r:
            self.assertIn("form.dbfind", r.read().decode())
        # Filters: brand, gender, a note, the order; unknown values are ignored; links keep them.
        _, body, _ = get("/database?brand=armani")
        self.assertIn("Stronger With You Intensely", body)
        self.assertNotIn("&lt;b&gt;Evil", body.split('id="results"')[1].split("</section>")[0])
        self.assertIn('<option value="armani" selected>Armani</option>', body)
        self.assertIn('class="fsel on"', body)
        self.assertIn("noindex", body)
        self.assertIn("Clear filters", body)
        self.assertIn('<p class="fcount">1 perfume', body)
        _, body, _ = get("/database?gender=f")
        self.assertIn('class="nomatch"', body)                                       # both published ones are for men
        _, body, _ = get("/database?note=tonka+bean")
        self.assertIn("Stronger With You Intensely", body)
        _, body, _ = get("/database?note=bergamot")
        self.assertNotIn("Stronger With You Intensely", body.split('id="results"')[1].split("</section>")[0])
        _, body, _ = get("/database?brand=nope&gender=x&note=zz&sort=weird")
        self.assertNotIn('class="fsel on"', body)                                    # all dropped
        self.assertNotIn("Clear filters", body)
        self.assertEqual(pages.db_link("en", 12, 2, "", {"brand": "armani", "note": "tonka bean", "sort": "new"}),
                         "/database?brand=armani&amp;note=tonka+bean&amp;sort=new&amp;page=2#perfumes")
        with app.db() as con:
            pid = self.pid("Stronger With You Intensely")
            con.execute("INSERT INTO votes (perfume, voter, rating, day) VALUES (?, 'v1', 2, '2026-12-04')", (pid,))
            evil = con.execute("SELECT id FROM catalog WHERE brand LIKE '%Evil%'").fetchone()[0]
            con.execute("INSERT INTO votes (perfume, voter, rating, day) VALUES (?, 'v2', 5, '2026-12-04')", (evil,))
            self.assertEqual(pages.ratings(con)[evil], (5.0, 1))
        _, body, _ = get("/database?sort=rated")
        res = body.split('id="results"')[1]
        self.assertLess(res.index("&lt;b&gt;Evil"), res.index("Stronger With You Intensely"))   # 5 stars before 2
        for lang in pages.LANGS:
            self.assertEqual(sorted(pages.FILTERS[lang]), sorted(pages.FILTERS["en"]), lang)
        self.assertEqual(get("/database?show=48&page=2")[0], 200)
        self.assertEqual(get("/database?show=abc&page=x")[0], 200)
        self.assertTrue(all(n % 12 == 0 for n in pages.SHOW_STEPS))                       # full rows in 1-4 columns
        with app.db() as con:
            self.assertEqual(pages.database_page(con, None, "en", 7).count('class="pcard"'),
                             min(12, len(pages.index(con)["perfumes"])))                  # unknown count: 12
        self.assertIn("← All perfumes", get("/note/tonka-bean")[1])
        # While searching, the best name match first; without words, the most popular first.
        mk = lambda brand, name: {"brand": brand, "name": name}
        w = ["sauvage"]
        ranks = [pages.match_rank(mk("Dior", n), w) for n in ("Sauvage", "Sauvage Elixir", "Eau Sauvage", "Fahrenheit")]
        self.assertEqual(ranks, [0, 1, 2, 4])
        self.assertEqual(pages.match_rank(mk("Dior", "Fahrenheit"), ["dior", "fahrenheit"]), 0)
        self.assertEqual(pages.match_rank(mk("Dior", "Homme Intense"), ["dior", "intense"]), 3)
        with app.db() as con:
            pop = pages.popular(pages.index(con))
            body = pages.database_page(con, None, "en")
        cards = body[body.index('class="cards"'):]
        self.assertIn(pages.e(pop[0]["name"]), cards[:cards.index('class="pcard"', cards.index('class="pcard"') + 1)])
        # Page numbers: 20 perfumes in pages of 12 → 2 pages; 100 → 1 … around the current one … 5.
        self.assertEqual(pages.pager("en", 12, 1, 1), "")
        p = pages.pager("en", 12, 1, 2)
        self.assertIn('aria-current="page">1<', p)
        self.assertIn('href="/database?page=2#perfumes" rel="next">Next →', p)
        p = pages.pager("en", 48, 5, 9)
        self.assertEqual(re.findall(r">(\d+|…)<", p), ["1", "…", "3", "4", "5", "6", "7", "…", "9"])
        self.assertIn('href="/database?show=48&amp;page=4#perfumes" rel="prev"', p)
        code, body, _ = get("/database/search?q=stronger")
        self.assertEqual(code, 200)
        self.assertIn("Stronger With You Intensely", body)
        self.assertIn("noindex", body)
        self.assertIn("Results for “stronger”", body)
        self.assertIn('class="pcard"', body)                                     # results as cards, with their square
        self.assertEqual(body.count('class="pcard"'), body.count('<div class="pimg">'))
        code, body, _ = get("/database/search?q=guilty")
        self.assertIn("In the database, no page yet", body)                      # no page yet: to its rating page
        self.assertIn(f'href="/perfume/{self.pid("Guilty")}/rate"', body)
        self.assertIn("Rate it<", body)
        _, body, _ = get("/database/search?q=tonka")
        self.assertIn('href="/note/tonka-bean"', body)                           # the note as a tile
        self.assertIn("Stronger With You Intensely", body)                       # and the perfumes that have it
        _, body, _ = get("/database/search?q=zzzz")
        self.assertIn("Nothing matches “zzzz” yet", body)
        self.assertIn('class="tries"', body)
        _, body, _ = get("/database/search?q=%3Cscript%3E")
        self.assertNotIn("<script>", body)
        code, body, h = get("/sitemap-en.xml")
        self.assertEqual(code, 200)
        self.assertIn("/perfume/", body)
        self.assertIn("/note/tonka-bean", body)
        self.assertNotIn(self.pid("Guilty"), body)
        self.assertIn("<loc>https://fragrancenotes.app/extension</loc>", body)      # the install page, English only
        self.assertNotIn("/privacy", get("/sitemap-nl.xml")[1])
        code, body, h = get("/assets/pages.css")
        self.assertEqual(code, 200)
        self.assertIn("text/css", h["Content-Type"])
        # The CSS and the font rules are in the page itself: no stylesheet blocks the first paint (PageSpeed).
        body = get("/")[1]
        self.assertNotIn('rel="stylesheet"', body)
        self.assertIn("@font-face{font-family:'Figtree'", body)
        self.assertIn("url(/fonts/figtree-latin-400-normal.woff2)", body)

    def test_dataset_description_length(self):
        # Google's Dataset rule: description 50-5000 characters, in every language (zh was too short, 2026-12-02).
        for lang in pages.LANGS:
            d = pages.dataset_desc(lang)
            self.assertTrue(50 <= len(d) <= 5000, (lang, len(d), d))
        self.assertEqual(pages.dataset_desc("en"), pages.T["en"]["dbLead"])   # long enough: unchanged

    def test_placeholder_bottle(self):
        p = {"name": "Stronger With You Intensely", "notes": {"top": [], "heart": [], "base": []}, "families": []}
        svg = pages.placeholder(p)
        self.assertEqual(svg.count("<text "), 2)                                   # a long name on two lines
        self.assertIn(">Stronger With<", svg)
        self.assertIn(">You Intensely<", svg)
        self.assertEqual(pages.placeholder({**p, "name": "Y"}).count("<text "), 1)
        self.assertIn("&lt;b&gt;", pages.placeholder({**p, "name": "<b>"}))       # escaped
        a, b = pages.placeholder(p), pages.placeholder(p)
        self.assertNotEqual(re.search(r'id="(phg\d+)"', a)[1], re.search(r'id="(phg\d+)"', b)[1])   # unique gradient ids

    def test_prices_on_the_page(self):
        now = int(time.time() * 1000)
        with app.db() as con:
            for shop, price in (("zalando.nl", 68.95), ("douglas.nl", 74.95), ("notino.nl", 69.52)):
                con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)", (52802, 100, price, "EUR", price / 100, shop, "h-" + shop, now))
            con.commit()
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn("Prices", body)
        self.assertIn("€68.95", body)
        self.assertIn("zalando.nl", body)
        self.assertIn("100 ml at each shop", body)
        self.assertIn("€68.95", get("/database")[1])
        self.assertNotIn('class="szpick"', body)   # one size: nothing to pick
        self.assertIn('<a class="lowbox" href="#prices"><span>Lowest: zalando.nl, 100 ml</span><b>€68.95</b></a>', body)
        self.assertLess(body.index('<h1>'), body.index('<figure class="photo">'))   # photo on the right, after the name
        self.assertIn('class="plist simgrid"', body) if "sim-h" in body else None

    def test_prices_per_country(self):
        import regions
        self.assertEqual(regions.country_of("douglas.nl", "EUR"), "NL")
        self.assertEqual(regions.country_of("tomfordbeauty.com", "USD"), "US")
        self.assertEqual(regions.country_of("tomfordbeauty.com", "EUR"), "EU")      # euros, country unknown
        self.assertEqual(regions.country_of("notino.co.uk", "GBP"), "GB")
        self.assertEqual(regions.country_of("ulta.com", "USD"), "US")
        self.assertEqual(regions.country_of("douglas.de", "USD"), "US")              # the currency wins
        now = int(time.time() * 1000)
        with app.db() as con:
            for shop, cur, price in (("douglas.nl", "EUR", 79.0), ("notino.nl", "EUR", 75.5), ("tomfordbeauty.com", "USD", 120.0),
                                     ("ulta.com", "USD", 115.0)):
                con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)", (52802, 100, price, cur, price / 100, shop, "c-" + shop, now))
            con.commit()
        page = f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely"
        _, nl, _ = get(page + "?vc=NL")
        self.assertIn("€75.50", nl)
        self.assertNotIn("$", nl.split('id="prices"')[1].split("</section>")[0])     # never dollars for a Dutch visitor
        _, us, _ = get(page + "?vc=US")
        self.assertIn("$115.00", us)
        self.assertNotIn("€75.50", us)
        _, de, _ = get(page + "?vc=DE")                                              # no German shop: the eurozone
        self.assertIn("€75.50", de)
        self.assertIn("No shop in \U0001F1E9\U0001F1EA DE yet", de)
        _, jp, _ = get(page + "?vc=JP")                                              # nothing in yen: say so
        self.assertIn("No prices for \U0001F1EF\U0001F1F5 JP yet", jp)
        self.assertNotIn("$115.00", jp)
        _, picked, _ = get(page + "?vc=NL&region=US")                                # the visitor's own choice wins
        self.assertIn("$115.00", picked)
        self.assertIn('<form action="' + page + '#prices"><ul>', picked)                # buttons, not links (crawling)
        self.assertIn('<button name="region" value="US" aria-current="true">', picked)
        self.assertNotIn("?region=", picked)
        _, cards, _ = get("/database?vc=NL")
        self.assertIn("€75.50", cards)
        self.assertNotIn("$115.00", cards)

    def test_price_size_picker(self):
        now = int(time.time() * 1000)
        with app.db() as con:
            for shop, ml, price in (("zalando.nl", 30, 39.95), ("douglas.nl", 50, 59.95), ("notino.nl", 50, 57.5),
                                    ("deloox.nl", 100, 79.0)):
                con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)", (52802, ml, price, "EUR", price / ml, shop, "s-" + shop, now))
            con.commit()
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        pick = re.search(r'<div class="szpick"[^>]*>(.*?)</div>', body).group(1)
        self.assertEqual(re.findall(r">(\d+ ml)<", pick), ["30 ml", "50 ml", "100 ml"])   # every size can be picked
        self.assertEqual(body.count('class="szp"'), 3)
        for size in ("30 ml", "50 ml", "100 ml"):
            self.assertIn(f"{size} at each shop", body)
        radios = re.findall(r'<input class="sr" type="radio" name="sz[0-9a-f]+" id="sz[0-9a-f]+-(\d)"( checked)?>', body)
        self.assertEqual([i for i, c in radios if c], ["1"])                # starts on 50 ml: the most shops
        self.assertIn(".sizes input:nth-of-type(3):checked~.szp:nth-of-type(3){display:block}", pages.CSS)

    def test_photos_from_open_beauty_facts(self):
        fake = FakeOBF()
        with app.db() as con:
            self.assertEqual(pages.refresh_images(con, opener=fake), 1)
            self.assertEqual(pages.refresh_images(con, opener=fake), 0)    # has one: no new lookups
        self.assertTrue(any("3614272225695" in c for c in fake.calls))
        self.assertFalse(any("8005610298900" in c for c in fake.calls))   # unpublished: never looked up
        code, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn('src="https://api.fragrancenotes.app/photo/3614272225695.jpg?w=400"', body)
        self.assertIn("Open Beauty Facts</a>, CC BY-SA", body)
        with urllib.request.urlopen(BASE + "/photo/3614272225695.jpg", timeout=5) as r:
            self.assertEqual(r.headers["Content-Type"], "image/jpeg")
            self.assertEqual(r.read(), JPEG)
        self.assertEqual(get("/photo/..%2Fpages.db")[0], 404)
        self.assertEqual(get("/photo/x.jpg")[0], 404)

    def test_app_api(self):
        # The Android app's JSON: only what the website shows (published perfumes, confirmed notes).
        def js(path):
            try:
                with urllib.request.urlopen(BASE + path, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read() or b"{}")
        pid = self.pid("Intensely")
        code, home = js("/app/home")
        self.assertEqual(code, 200)
        self.assertIn(pid, [p["id"] for p in home["perfumes"]])
        self.assertNotIn(self.pid("Guilty"), [p["id"] for p in home["perfumes"]])   # no page: not in the app either
        _, res = js("/app/search?q=stronger")
        self.assertEqual([p["id"] for p in res["perfumes"]], [pid])
        self.assertEqual(js("/app/search?q=tonka")[1]["perfumes"][0]["id"], pid)      # by a note
        self.assertEqual(js("/app/search?q=")[1]["perfumes"], [])
        code, p = js(f"/app/perfume/{pid}")
        self.assertEqual(code, 200)
        self.assertEqual((p["brand"], p["name"]), ("Armani", "Stronger With You Intensely"))
        names = [n["name"] for t in p["tiers"] for n in t["notes"]]
        self.assertIn("Pink pepper", names)
        self.assertNotIn("Vanilla", names)                       # one shop only: not confirmed, not shown
        self.assertTrue(p["url"].startswith("https://fragrancenotes.app/perfume/"))
        self.assertTrue(all(a["bg"].startswith("#") and len(a["bg"]) == 7 for a in p["accords"]))
        self.assertEqual(js(f"/app/perfume/{self.pid('Guilty')}")[0], 404)
        self.assertEqual(js("/app/barcode?gtin=3614272225695")[1], {"found": True, "id": pid})
        self.assertEqual(js("/app/barcode?gtin=03614272225695")[1]["id"], pid)      # the same barcode as GTIN-14
        self.assertEqual(js("/app/barcode?gtin=8005610298900")[1]["id"], None)       # known, no page
        self.assertTrue(js("/app/barcode?gtin=8005610298900")[1]["found"])
        self.assertEqual(js("/app/barcode?gtin=1111111111116")[1], {"found": False, "id": None})
        self.assertEqual(js("/app/barcode?gtin=abc")[0], 400)
        # Text read from a photo of the box, with line breaks, other words and a misread letter.
        box = urllib.parse.quote("GIORGIO\nARMANI\nSTR0NGER WITH YOU\nINTENSELY\neau de parfum\n50 ml 1.7 FL.OZ")
        m = js(f"/app/match?text={box}")[1]
        self.assertEqual(m["perfumes"][0]["id"], pid)
        self.assertTrue(m["sure"])
        # Another concentration on the box (an Elixir of it, not in the database): offered, but not "this is it".
        self.assertFalse(js("/app/match?text=" + urllib.parse.quote("ARMANI STRONGER WITH YOU INTENSELY ELIXIR"))[1]["sure"])
        self.assertEqual(js("/app/match?text=" + urllib.parse.quote("eau de parfum 100 ml made in france"))[1],
                         {"perfumes": [], "sure": False})
        self.assertEqual(js("/app/match?text=")[1], {"perfumes": [], "sure": False})

    def test_photos_are_sent_small_as_webp(self):
        # Pages ask for ?w=<size>: a WebP whose shorter side is that size (never larger than the original), kept on
        # disk. An unknown size or a file Pillow can't read gets the original.
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), (126, 47, 99)).save(buf, "JPEG", quality=95)
        real = buf.getvalue()
        os.makedirs(pages.IMG_DIR, exist_ok=True)
        with open(os.path.join(pages.IMG_DIR, "1234567890123.jpg"), "wb") as f:
            f.write(real)
        for w, size in (("192", (256, 192)), ("400", (400, 300))):
            with urllib.request.urlopen(f"{BASE}/photo/1234567890123.jpg?w={w}", timeout=5) as r:
                self.assertEqual(r.headers["Content-Type"], "image/webp")
                data = r.read()
            self.assertEqual(Image.open(io.BytesIO(data)).size, size)
            self.assertLess(len(data), len(real))
        self.assertTrue(os.listdir(pages.SMALL_DIR))   # made once, then read from disk
        with urllib.request.urlopen(f"{BASE}/photo/1234567890123.jpg?w=193", timeout=5) as r:
            self.assertEqual((r.headers["Content-Type"], r.read()), ("image/jpeg", real))
        self.assertEqual(pages.small_image((JPEG, "image/jpeg"), "192"), (JPEG, "image/jpeg"))
        self.assertEqual(pages.photo_src("/photo/n/rose.jpg?v=1", 96), "https://api.fragrancenotes.app/photo/n/rose.jpg?v=1&w=192")
        self.assertEqual(pages.photo_src("/photo/1.jpg", 72), "https://api.fragrancenotes.app/photo/1.jpg?w=144")
        self.assertEqual(pages.photo_src("/photo/1.jpg", 400), "https://api.fragrancenotes.app/photo/1.jpg?w=400")

    def test_no_photo_or_not_an_image(self):
        with app.db() as con:
            fake = FakeOBF(image=b"<html>nope</html>")
            self.assertEqual(pages.refresh_images(con, opener=fake), 0)
            n = len(fake.calls)
            pages.refresh_images(con, opener=fake)                          # checked: wait IMG_RECHECK
            self.assertEqual(len(fake.calls), n)
            pages.refresh_images(con, opener=fake, now=time.time() + pages.IMG_RECHECK + 1)
            self.assertGreater(len(fake.calls), n)
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertNotIn("/photo/", body)
        with app.db() as con:   # "not found" from Open Beauty Facts counts as checked, not as a network error
            con.execute("DELETE FROM page_images")
            fake = FakeOBF(has=404)
            pages.refresh_images(con, opener=fake)
            n = len(fake.calls)
            pages.refresh_images(con, opener=fake)
            self.assertEqual(len(fake.calls), n)

    def test_dutch_pages(self):
        pid = self.pid("Intensely")
        code, body, _ = get(f"/nl/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertEqual(code, 200)
        self.assertIn('<html lang="nl">', body)
        self.assertIn("Geurnoten", body)
        self.assertIn('href="/nl/note/tonka-bean"', body)
        self.assertIn(">Tonkaboon<", body)                     # the note's Dutch name
        self.assertIn('hreflang="en"', body)
        code, _, h = get(f"/nl/perfume/{pid}")
        self.assertEqual((code, h["Location"]), (301, f"/nl/perfume/{pid}-armani-stronger-with-you-intensely"))
        code, body, _ = get("/nl/note/tonka-bean")
        self.assertEqual(code, 200)
        self.assertIn("Hoe het ruikt", body)                   # how it smells: its own card next to the photo
        self.assertIn("cumaruboom", body)                      # the Dutch text from note_texts.json
        self.assertEqual(get("/nl/database")[0], 200)
        self.assertIn("← Alle parfums", get("/nl/notes")[1])
        self.assertEqual(get("/nl")[0], 200)                  # the Dutch home page
        self.assertEqual(get("/nl/nothing")[0], 404)
        # The other languages, and the language menu on every page.
        for lang, word in (("de", "Duftnoten"), ("fr", "Notes"), ("es", "Notas"), ("it", "Note"), ("pt", "Notas"), ("pl", "Nuty")):
            code, body, _ = get(f"/{lang}/perfume/{pid}-armani-stronger-with-you-intensely")
            self.assertEqual(code, 200, lang)
            self.assertIn(f'<html lang="{lang}">', body)
            self.assertIn(f">{word}<", body)
            self.assertIn(f'href="/{lang}/perfume/{pid}-armani-stronger-with-you-intensely" hreflang="{lang}" lang="{lang}" aria-current="true"', body)
        _, body, _ = get("/database")
        for lang in ("nl", "de", "fr", "es", "it", "pt", "pl"):
            self.assertIn(f'href="/{lang}/database"', body)
        self.assertIn("€1.234,50", pages.money(1234.5, "EUR", "de"))

    def test_brand_and_notes_pages(self):
        code, body, _ = get("/brand/armani")
        self.assertEqual(code, 200)
        self.assertIn("Stronger With You Intensely", body)
        self.assertIn('"@type": "Brand"', body)
        self.assertEqual(get("/brand/gucci")[0], 404)          # no published perfume
        self.assertNotIn('class="famh"', body)                 # one perfume: one list, no families
        # A larger house: its shared notes on top, the perfumes per scent family (a family of one goes under Other).
        with app.db() as con:
            for i, (top, base) in enumerate([(["Citroen", "Bergamot"], ["Ceder"])] * 3 + [(["Vanille", "Tonkaboon"], ["Amber"])] * 2
                                           + [(["Leer", "Rook"], ["Oud"])]):
                for shop in ("douglas.nl", "notino.nl"):
                    add(con, shop, "Armani", f"Test {i}", top=top, heart=["Lavendel"], base=base)
            catalog.build(con)
            con.commit()
        pages._cache["stamp"] = None
        code, body, _ = get("/brand/armani")
        self.assertEqual(code, 200)
        self.assertIn("Notes that come back most", body)
        self.assertIn('href="/note/lavender"', body[body.index("Notes that come back most"):body.index("By scent family")])
        heads = re.findall(r'<h2 class="famh" id="f-([a-z-]+)">', body)
        self.assertEqual(heads[-1], "other")
        self.assertGreaterEqual(len(heads), 2)
        self.assertIn('href="#f-other"', body)
        _, de, _ = get("/de/brand/armani")
        self.assertIn("Nach Duftfamilie", de)
        code, body, _ = get("/notes")
        self.assertEqual(code, 200)
        self.assertIn('href="/note/tonka-bean"', body)
        self.assertNotIn('href="/note/mandarin"', body)
        _, body, _ = get("/database")
        self.assertIn('href="/brand/armani"', body)
        self.assertIn('"@type": "Dataset"', body)
        _, body, _ = get("/sitemap-en.xml")
        self.assertIn("/nl/perfume/", body)
        self.assertIn("/brand/armani", body)
        self.assertIn('hreflang="nl"', body)


    def test_home_and_brands_pages(self):
        code, body, _ = get("/")
        self.assertEqual(code, 200)
        self.assertIn('<nav class="mainnav" aria-label="Menu">', body)
        self.assertIn('<form class="listsearch bigsearch" role="search" action="/database/search">', body)
        self.assertIn('class="hsearch"', body)                          # same header on every page
        self.assertIn('href="https://fragrancenotes.app/favicon.ico?v=2"', body)
        # Accessibility (Modern Web Guidance): a skip link to the main content, the language button named "Language: EN"
        # (it shows EN), one <nav> in the header, and the words in every language.
        self.assertIn('<a class="skip" href="#content">Skip to content</a>', body)
        self.assertIn('<main class="wrap" id="content" tabindex="-1">', body)
        self.assertIn('<span class="vh">Language: </span><span title="English">EN</span>', body)
        self.assertEqual(body.split("</header>")[0].count("<nav"), 1)
        self.assertEqual(sorted(pages.A11Y), sorted(pages.LANGS))
        self.assertIn("Naar de inhoud", get("/nl/")[1])
        # Live numbers under the strip, in every language (not English left over), and only numbers that aren't 0.
        with app.db() as con:
            pl = pages.pulse(con)
        self.assertEqual(sorted(pl), ["countries", "shops", "votes", "week"])
        self.assertEqual('class="pulse"' in body, bool(pl["week"] or pl["votes"] or (pl["shops"] and pl["countries"])))
        for lang in pages.LANGS:
            h = pages.HOME[lang]
            self.assertIn("{n}", h["pulsePrices"])
            self.assertIn("{c}", h["pulseShops"])
            if lang != "en":
                self.assertNotEqual(h["pulseVotes"], pages.HOME["en"]["pulseVotes"], lang)
        self.assertIn('img/icon-96.png', body)
        self.assertIn('<ul class="parts">', body)                    # the four parts of the site in one card
        # The hero shows a real perfume's notes on the layer rail, and notes to explore come by layer.
        self.assertIn('<a class="specimen" href="/perfume/', body)
        self.assertIn('<div class="tier t3"><h3>Base', body.split('class="specimen"')[1])
        self.assertIn('<div class="card layers">', body)
        self.assertIn('href="/brands"', body)
        self.assertIn('href="/extension"', body)
        self.assertIn("Stronger With You Intensely", body)             # the best-documented perfumes
        self.assertIn('href="/note/tonka-bean"', body)                 # notes to explore
        self.assertIn('"@type": "WebSite"', body)
        self.assertIn(f'{pages.shop_count()} shops', body)
        self.assertGreater(pages.shop_count(), 400)
        self.assertEqual(re.findall(r'<script(?! type="application/ld\+json")', body), [])
        code, body, _ = get("/nl/")
        self.assertEqual(code, 200)
        self.assertIn('<html lang="nl">', body)
        self.assertIn(">Merken<", body)
        self.assertIn('href="/nl/brands"', body)
        self.assertIn('<link rel="canonical" href="https://fragrancenotes.app/nl/">', body)
        _, body, _ = get("/note/tonka-bean")
        self.assertIn('<a href="/notes" aria-current="page">Notes</a>', body)   # the menu marks where you are
        code, body, _ = get("/brands")
        self.assertEqual(code, 200)
        self.assertIn('href="/brand/armani"', body)
        self.assertIn('<a href="/brands" aria-current="page">Brands</a>', body)
        self.assertEqual(get("/de/brands")[0], 200)
        self.assertIn("<loc>https://fragrancenotes.app/brands</loc>", get("/sitemap-en.xml")[1])

    def test_perfume_page_order(self):
        # the notes block (with the main accords at its top) comes first, then the votes, prices, similar perfumes; the vote
        # form is folded behind a button on a perfume page, but open on the rate-only page
        with app.db() as con:
            con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)", (52802, 100, 70.0, "EUR", .7, "zalando.nl", "o-z", int(time.time() * 1000)))
            con.commit()
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        notes, accs, price, vote = (body.index('id="notes-h"'), body.index('class="scentacc"'),
                                    body.index('id="prices"'), body.index('id="vote"'))
        self.assertLess(notes, accs)
        self.assertLess(accs, vote)
        self.assertLess(vote, price)
        if 'id="sim-h"' in body:
            self.assertLess(price, body.index('id="sim-h"'))
        self.assertIn('<details class="votefold"><summary>Rate this perfume</summary>', body)
        self.assertIn('class="tier t1"', body)
        _, body, _ = get(f"/de/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn("<summary>Dieses Parfum bewerten</summary>", body)

    def test_price_chart(self):
        now = int(time.time() * 1000)
        with app.db() as con:
            con.execute("INSERT INTO reports VALUES (?,?,?,?,?,?,?,?)", (52802, 100, 68.95, "EUR", .6895, "zalando.nl", "h-z", now))
            for i, price in enumerate((79.0, 74.5, 68.95)):
                d = time.strftime("%Y-%m-%d", time.gmtime(time.time() - (2 - i) * 86400))
                con.execute("INSERT INTO daily_lows VALUES (?,?,?,?,?,?,?,?)", ("h-z", 52802, "zalando.nl", 100, "EUR", d, price, now))
            con.commit()
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn("day by day", body)
        self.assertIn("<polyline", body)
        self.assertIn("from €68.95 to €79.00", body)
        self.assertIn('"lowPrice": "68.95"', body)
        _, body, _ = get(f"/nl/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn("van €68,95 tot €79,00", body)

    def vote(self, pid, form, cookie=None, origin="https://fragrancenotes.app", lang=""):
        data = urllib.parse.urlencode(form).encode()
        h = {"Content-Type": "application/x-www-form-urlencoded"}
        if origin:
            h["Origin"] = origin
        if cookie:
            h["Cookie"] = cookie
        req = urllib.request.Request(f"{BASE}{lang}/perfume/{pid}/vote", data=data, method="POST", headers=h)
        try:
            with OPEN.open(req, timeout=5) as r:
                return r.status, r.headers
        except urllib.error.HTTPError as err:
            return err.code, err.headers

    def test_voting(self):
        pid = self.pid("Intensely")
        page = f"/perfume/{pid}-armani-stronger-with-you-intensely"
        _, body, _ = get(page)
        self.assertIn(f'action="/perfume/{pid}/vote"', body)
        self.assertIn("No votes yet", body)
        # At least one answer (the "I own it" box is gone: a vote without it counts).
        self.assertNotIn('name="owns"', body)
        self.assertEqual(self.vote(pid, {"owns": "1"})[1]["Location"], page + "?vote=empty#vote")
        self.assertEqual(self.vote(pid, {"owns": "1", "sillage": "9"})[1]["Location"], page + "?vote=empty#vote")
        # A first vote sets the cookie; voting again with it changes the vote instead of adding one.
        code, h = self.vote(pid, {"owns": "1", "rating": "4", "longevity": "3", "gender": "5"})
        self.assertEqual((code, h["Location"]), (303, page + "?vote=thanks#vote"))
        cookie = h["Set-Cookie"].split(";")[0]
        self.assertRegex(cookie, r"^fn_voter=[0-9a-f]{32}$")
        self.assertIn("HttpOnly", h["Set-Cookie"])
        code, h = self.vote(pid, {"owns": "1", "rating": "5"}, cookie=cookie)
        self.assertEqual(code, 303)
        self.assertIsNone(h["Set-Cookie"])
        with app.db() as con:
            rows = con.execute("SELECT voter, rating, longevity FROM votes").fetchall()
        self.assertEqual([(r[1], r[2]) for r in rows], [(5, 3)])           # rating changed, longevity kept
        self.assertNotIn(cookie.split("=")[1], rows[0][0])                # only the hash is stored
        code, body, h = get(page + "?vote=thanks")
        self.assertIn("Thanks! Your vote is in", body)
        self.assertEqual(h["Cache-Control"], "private, no-store")
        self.assertIn("from 1 vote", body)                               # results from the first vote
        self.assertIn('<span class="big">5.0</span>', body)
        self.assertNotIn('"aggregateRating"', body)                       # for search engines only from 3
        # With the cookie: the own answers filled in, a "saved" note, and never cached.
        req = urllib.request.Request(BASE + page, headers={"Cookie": cookie})
        with OPEN.open(req, timeout=5) as r:
            mine, hdr = r.read().decode(), r.headers
        self.assertIn("Your vote is saved", mine)
        self.assertIn('id="r5" value="5" checked', mine)
        self.assertIn('id="longevity3" value="3" checked', mine)
        self.assertIn("Update my vote", mine)
        self.assertEqual(hdr["Cache-Control"], "private, no-store")
        # The Google rating appears from 3 voters.
        for r in ("3", "4"):
            self.vote(pid, {"owns": "1", "rating": r, "sillage": "2"})
        _, body, _ = get(page)
        self.assertIn('<span class="big">4.0</span>', body)
        self.assertIn('<label for="sillage2">Moderate</label>', body)          # one word per sillage step
        self.assertIn('<div class="vcell best"><span class="vcol" aria-hidden="true"><i style="--h:100%"></i></span>'
                      '<b>2</b><span class="l" title="Moderate">Moderate</span></div>', body)
        self.assertIn('class="vlist"', body)
        # The answers from least to most, left to right: Intimate first, Scent trail last.
        row = re.search(r'<h3>Sillage</h3><div class="vrow">(.*?)</div></div>', body).group(1)
        self.assertEqual(re.findall(r'title="([^"]+)"', row), ["Intimate", "Moderate", "Enveloping", "Room-filling", "Scent trail"])
        self.assertIn("<h3>Sillage</h3>", body)
        self.assertIn('"aggregateRating"', body)
        # Dutch page, other origin, unknown perfume.
        _, body, _ = get("/nl" + page)
        self.assertIn("Jouw stem", body)
        self.assertEqual(self.vote(pid, {"owns": "1", "rating": "5"}, lang="/nl")[1]["Location"], "/nl" + page + "?vote=thanks#vote")
        self.assertEqual(self.vote(pid, {"owns": "1", "rating": "1"}, origin="https://evil.example")[0], 403)
        self.assertEqual(self.vote(pid, {"owns": "1", "rating": "1"}, origin=None)[0], 403)
        # A perfume without a page yet: its rating page (not indexed) takes votes too.
        gid = self.pid("Guilty")
        code, body, _ = get(f"/perfume/{gid}/rate")
        self.assertEqual(code, 200)
        self.assertIn("noindex", body)
        self.assertIn(f'action="/perfume/{gid}/vote"', body)
        self.assertNotIn("<details class=\"votefold", body)                           # the rate-only page shows the form open
        self.assertEqual(self.vote(gid, {"owns": "1", "rating": "2"})[1]["Location"], f"/perfume/{gid}/rate?vote=thanks#vote")
        code, _, h = get(f"/perfume/{pid}/rate")
        self.assertEqual((code, h["Location"]), (301, page + "#vote"))
        self.assertEqual(get("/perfume/000000000000/rate")[0], 404)
        self.assertEqual(self.vote("000000000000", {"owns": "1", "rating": "1"})[0], 404)

    def test_main_accords(self):
        import accords
        p = {"notes": {"top": [{"en": "pink pepper", "confirmed": True}, {"en": "juniper", "confirmed": True}],
                       "heart": [{"en": "cinnamon", "confirmed": True}],
                       "base": [{"en": "tonka bean", "confirmed": True}, {"en": "vanilla", "confirmed": False}]},
             "families": [{"key": "spicy", "confirmed": True}]}
        acc = accords.main_accords(p)
        self.assertEqual(acc[0][1], 100)
        self.assertIn("warm spicy", dict(acc))
        self.assertTrue(all(v >= accords.MIN_SHOWN for _, v in acc))
        self.assertEqual(accords.main_accords({"notes": {"top": [{"en": "vanilla", "confirmed": True}]}}), [])   # too few notes
        self.assertTrue(set(accords.NOTES) <= set(catalog.NOTE_EN))      # only notes the dictionary has
        for m in list(accords.NOTES.values()) + list(accords.FAMILIES.values()):
            self.assertTrue(set(m) <= set(accords.COLOURS))
        for lang in pages.LANGS:
            self.assertEqual(set(accords.NAMES[lang]), set(accords.COLOURS), lang)
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn("Main accords", body)
        self.assertIn('class="astrip"', body)
        pct = [int(x) for x in re.findall(r'<li><i style="--c:#[0-9a-f]{6}"></i>[^<]+<small>(\d+)%</small></li>', body)]
        self.assertGreater(len(pct), 1)
        self.assertEqual(sum(pct), 100)                                    # shares, not "strength of the top one"
        self.assertEqual(pct, sorted(pct, reverse=True))
        self.assertEqual(pages.shares([("a", 100), ("b", 100), ("c", 100)]), [("a", 34), ("b", 33), ("c", 33)])
        self.assertEqual(pages.shares([]), [])
        _, body, _ = get(f"/nl/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertIn("Hoofdaccoorden", body)

    def test_menu_fits_a_phone(self):
        # 2026-12-10: ".top .mainnav{flex:none}" (keep the menu whole on wide screens) came after the phone rule with the
        # same weight and cancelled it: the menu stayed as wide as its six links and phones got a 501px page that zoomed
        # out. It may only hold where the phone rule doesn't (max-width:700px).
        site_css = os.path.join(app.SITE_DIR, "style.css")
        for css in [pages.CSS] + ([open(site_css, encoding="utf-8").read()] if os.path.exists(site_css) else []):
            found = re.findall(r"(@media \([^)]*\)\{)?\.top \.mainnav\{flex:none\}", css)
            self.assertTrue(found)
            self.assertEqual(set(found), {"@media (min-width:701px){"})

    def test_accords_revisited(self):
        # 2026-12-10. A note in two layers (catalog.merge_notes) counts once, at its strongest layer.
        import accords
        n = lambda k: {"en": k, "confirmed": True}
        twice = {"notes": {"top": [n("vanilla"), n("ginger")], "heart": [n("lavender")], "base": [n("vanilla"), n("cocoa")]}}
        once = {"notes": {"top": [n("ginger")], "heart": [n("lavender")], "base": [n("vanilla"), n("cocoa")]}}
        self.assertEqual(accords.main_accords(twice), accords.main_accords(once))
        # A variety without weights of its own: the longest known note in its name (shops write "White Leather").
        self.assertEqual(accords.weights("white leather"), accords.NOTES["leather"])
        self.assertEqual(accords.weights("williams pear"), accords.NOTES["pear"])
        self.assertEqual(accords.weights("orange blossom absolute"), accords.NOTES["orange blossom"])
        self.assertEqual(accords.weights("pink pepper"), accords.NOTES["pink pepper"])
        self.assertIsNone(accords.weights("iced"))
        # Every note of the dictionary has accords.
        self.assertEqual([k for k in catalog.NOTE_EN if not accords.weights(k)], [])
        # Top notes are gone in minutes: they colour the accords less than heart and base (Cloud: one pear in the
        # top made it "fruity" first).
        self.assertLess(accords.TIER["top"], accords.TIER["heart"])
        cloud = {"notes": {"top": [n("bergamot"), n("lavender"), n("pear")], "heart": [n("praline"), n("coconut")],
                           "base": [n("cashmeran")]}}
        self.assertNotEqual(accords.main_accords(cloud)[0][0], "fruity")

    def test_photos_from_other_sources(self):
        pid = self.pid("Intensely")

        def sites(req, timeout=None):
            u = req.full_url
            if "openbeautyfacts.org/api" in u:
                raise urllib.error.HTTPError(u, 404, "Not Found", {}, io.BytesIO(b"{}"))
            if "openproductsfacts.org/api" in u:   # only the sister project has it, in another language
                return io.BytesIO(json.dumps({"status": 1, "product": {"selected_images": {"front": {"display": {
                    "fr": "https://images.openproductsfacts.org/x/front_fr.400.jpg"}}}}}).encode())
            if "openfoodfacts.org/api" in u:
                raise urllib.error.HTTPError(u, 404, "Not Found", {}, io.BytesIO(b"{}"))
            return io.BytesIO(JPEG)

        with app.db() as con:
            self.assertEqual(pages.refresh_images(con, opener=sites, approved={}), 1)
        _, body, _ = get(f"/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertIn('href="https://world.openproductsfacts.org/product/3614272225695">Open Products Facts</a>, CC BY-SA', body)

        # No Open Facts photo at all: the Commons photo approved in perfume_photos.json, with its credit.
        def commons(req, timeout=None):
            u = req.full_url
            if "/api/v2/product/" in u:
                raise urllib.error.HTTPError(u, 404, "Not Found", {}, io.BytesIO(b"{}"))
            if "commons.wikimedia.org" in u:
                return io.BytesIO(json.dumps({"query": {"pages": {"-1": {"imageinfo": [{
                    "thumburl": "https://upload.wikimedia.org/x/400px-Bottle.jpg", "url": "https://upload.wikimedia.org/x/Bottle.jpg",
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Bottle.jpg", "mime": "image/jpeg",
                    "extmetadata": {"LicenseShortName": {"value": "CC BY 4.0"}, "Artist": {"value": "Sam Photo"},
                                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0"}}}]}}}}).encode())
            return io.BytesIO(JPEG)

        with app.db() as con:
            con.execute("DELETE FROM page_images")
            self.assertEqual(pages.refresh_images(con, opener=commons, approved={pid: "Bottle.jpg"}), 1)
        _, body, _ = get(f"/perfume/{pid}-armani-stronger-with-you-intensely")
        self.assertIn(f'src="https://api.fragrancenotes.app/photo/c-{pid}.jpg?w=400"', body)
        self.assertIn("Sam Photo", body)
        self.assertIn('Wikimedia Commons</a>', body)
        with urllib.request.urlopen(f"{BASE}/photo/c-{pid}.jpg", timeout=5) as r:
            self.assertEqual(r.read(), JPEG)

    def test_brand_text_checks(self):
        import llm_review
        src = "Chanel is a French luxury fashion house founded in Paris by Coco Chanel in 1910. It makes perfume."
        ok = {"is_house": True, "from_source": True}
        good = "A French fashion house founded by Coco Chanel in Paris in 1910. It is known for perfumes such as Chanel No. 5."
        self.assertEqual(llm_review.brand_checks(good, src + " Chanel No. 5.", ok), [])
        self.assertTrue(llm_review.brand_checks(good, src + " Chanel No. 5.", {"is_house": False, "from_source": True}))
        self.assertIn("not in source: Milan", llm_review.brand_checks(good.replace("Paris", "Milan"), src + " Chanel No. 5.", ok))
        self.assertTrue(any("promotional" in p for p in llm_review.brand_checks(good.replace("French", "iconic French"), src + " Chanel No. 5.", ok)))
        self.assertTrue(any("link" in p for p in llm_review.brand_checks(good + " See www.example.com", src + " Chanel No. 5.", ok)))
        self.assertEqual(llm_review.brand_slug("Jean Paul Gaultier"), pages.slug("Jean Paul Gaultier"))
        # The night's run: every house with a page is tried; a passing text goes into auto.db, a failing one is retried.
        import maintenance
        with tempfile.TemporaryDirectory() as d:
            llm_review.AUTO = maintenance.open_rw(os.path.join(d, "auto.db"))
            llm_review.OUT = d
            old = llm_review.brand_source, llm_review.ask
            llm_review.brand_source = lambda brand: ("https://en.wikipedia.org/wiki/X", src) if brand == "Armani" else None
            llm_review.ask = lambda prompt, model=None, attempt=0: (
                {"ok": True} if prompt.startswith("Source text") else
                {"is_house": True, "from_source": True, "about": "A French fashion house founded by Coco Chanel in Paris in 1910."})
            try:
                with app.db() as con:
                    line = llm_review.job_brands(con, set())[0]
                texts = dict(llm_review.AUTO.execute("SELECT key, about FROM brand_text"))
                tries = dict(llm_review.AUTO.execute("SELECT key, nights FROM brand_tries"))
            finally:
                llm_review.brand_source, llm_review.ask = old
                llm_review.AUTO.close()
        self.assertIn("1 texts online", line)
        self.assertEqual(list(texts), ["armani"])
        self.assertNotIn("armani", tries)
        # Translations of the house texts: numbers, people's names and the house's name stay; then a second question.
        en = "A French fashion house founded by Coco Chanel in Paris in 1910."
        self.assertEqual(llm_review.brand_tr_checks(en, "Ein französisches Modehaus, 1910 von Coco Chanel in Paris gegründet.", "Chanel"), [])
        self.assertTrue(any("numbers" in p for p in llm_review.brand_tr_checks(en, "Ein französisches Modehaus, 1911 von Coco Chanel in Paris gegründet.", "Chanel")))
        self.assertTrue(any("Coco Chanel" in p for p in llm_review.brand_tr_checks(en, "Ein französisches Modehaus, 1910 von Koko Schanel in Paris gegründet.", "Chanel")))
        self.assertTrue(llm_review.brand_tr_checks(en, en, "Chanel"))                      # not translated
        self.assertTrue(any("script" in p for p in llm_review.brand_tr_checks(en, "Ein französisches Modehaus, 1910 von Coco Chanel in Paris gegründet.系列产品", "Chanel")))
        self.assertEqual(llm_review.brand_tr_checks(en, "Lancôme, 1910 yılında Coco Chanel tarafından Paris'te kurulan bir Fransız moda evi; “Chanel” – şık.", "Chanel"), [])
        self.assertIsNone(llm_review.misspelled("tekst", "xx", ""))   # no dictionary: no verdict
        # Names from the English text are no spelling mistakes, also with punctuation attached (a missing backslash
        # made every name one, 2026-12-04: 11 of 96 translations passed); real unknown words still are.
        import subprocess, types
        known = {"is", "een", "frans", "parfum", "en", "cosmeticabedrijf", "van"}
        fake = lambda cmd, input="", **kw: types.SimpleNamespace(stdout="\n".join(
            w for w in input.split() if not all(x.lower() in known for x in re.findall(r"\w+", w))))
        old_run, old_dict = subprocess.run, llm_review.hunspell_dict
        subprocess.run, llm_review.hunspell_dict = fake, lambda lang: "nl_NL"
        try:
            got = llm_review.misspelled("Lancôme is een Frans parfum- en cosmeticabedrijf van L'Oréal. Ondernehmen.",
                                        "nl", "Lancôme is a French perfume and cosmetics company owned by L'Oréal. Lancôme")
        finally:
            subprocess.run, llm_review.hunspell_dict = old_run, old_dict
        self.assertEqual(got, ["Ondernehmen"])
        with tempfile.TemporaryDirectory() as d:
            llm_review.AUTO = maintenance.open_rw(os.path.join(d, "auto.db"))
            llm_review.OUT = d
            llm_review.AUTO.execute("INSERT INTO brand_text VALUES ('chanel', 'Chanel', ?, 'https://x', '2026-12-04')", (en,))
            old, old_sp = llm_review.ask, llm_review.misspelled
            llm_review.misspelled = lambda text, lang, keep: []   # no dictionaries in the test image
            def fake_ask(prompt, model=None, attempt=0):
                if prompt.startswith("English:"):
                    return {"ok": True}
                if prompt.startswith("Back-translate"):
                    return {"english": "A French fashion house, founded in 1910 by Coco Chanel in Paris."}
                if prompt.startswith("A:"):
                    return {"same": True}
                if "into Dutch" in prompt:   # the language's word list is in the prompt
                    assert "modehuis (het" in prompt and "Never use: modehuishouden" in prompt, prompt
                return {"text": "Een Frans modehuis, in 1910 opgericht door Coco Chanel in Parijs."}
            llm_review.ask = fake_ask
            old_deadline = llm_review.DEADLINE
            try:
                # Past the run's time limit nothing is started (the model stayed loaded for hours, 2026-12-04).
                llm_review.DEADLINE = time.time() - 1
                late = llm_review.job_brands_tr(None, set())[0]
                late_n = llm_review.AUTO.execute("SELECT COUNT(*) FROM brand_text_tr").fetchone()[0]
                llm_review.DEADLINE = time.time() + 600
                line = llm_review.job_brands_tr(None, set())[0]
                again = llm_review.job_brands_tr(None, set())[0]
                tr = dict(llm_review.AUTO.execute("SELECT lang, about FROM brand_text_tr"))
            finally:
                llm_review.ask, llm_review.misspelled, llm_review.DEADLINE = old, old_sp, old_deadline
                llm_review.AUTO.close()
        # The back-translation catches a wrong word the spelling check can't (Turkish "kokuşmaları" = rotting) and other numbers.
        old = llm_review.ask
        try:
            llm_review.ask = lambda prompt, model=None, attempt=0: (
                {"english": "A French fashion house founded in 1910, known for its rotting."} if prompt.startswith("Back-translate")
                else {"same": False, "problem": "rotting"})
            self.assertTrue(llm_review.back_check(en, "…", "Turkish"))
            llm_review.ask = lambda prompt, model=None, attempt=0: (
                {"english": "A French fashion house founded in 1911 by Coco Chanel in Paris."} if prompt.startswith("Back-translate")
                else {"same": True})
            self.assertIn("other numbers", llm_review.back_check(en, "…", "German")[0])
            llm_review.ask = lambda prompt, model=None, attempt=0: (
                {"english": "A French fashion house, founded in 1910 by Coco Chanel in Paris."} if prompt.startswith("Back-translate")
                else {"same": True})
            self.assertEqual(llm_review.back_check(en, "…", "German"), [])
        finally:
            llm_review.ask = old
        self.assertTrue(all(lang in llm_review.BRAND_TR_TERMS for lang in llm_review.BRAND_LANGS))
        # Dutch adjective endings after "een", which the model doesn't hear.
        nl = llm_review.nl_agreement
        self.assertTrue(nl("Tom Ford is een Amerikaanse luxe modehuis."))
        self.assertTrue(nl("Lancôme is een Frans parfum- en cosmeticaonderneming die geuren aanbiedt."))
        self.assertTrue(nl("Het is een grote parfumhuis."))
        for ok_ in ("Jean Paul Gaultier is een Frans modehuis.", "Tom Ford is een Amerikaans luxemodehuis.",
                    "Het is een luxe modehuis.", "Lancôme is een Franse onderneming.", "Een groot bedrijf."):
            self.assertEqual(nl(ok_), [], ok_)
        self.assertTrue(llm_review.brand_tr_checks("A big house.", "Tom Ford is een Amerikaanse luxe modehuis.", "Tom Ford", "nl"))
        # Proofreading: a fix of a few words is taken, a rewrite or an empty answer is not.
        de = "Lancôme ist ein französisches Parfumhaus, die Düfte und Make-up anbietet."
        try:
            llm_review.ask = lambda prompt, model=None, attempt=0: {"text": de.replace(", die", ", das")}
            self.assertIn(", das Düfte", llm_review.proofread(de, "German"))
            llm_review.ask = lambda prompt, model=None, attempt=0: {"text": "Lancôme."}
            self.assertEqual(llm_review.proofread(de, "German"), de)
            llm_review.ask = lambda prompt, model=None, attempt=0: {}
            self.assertEqual(llm_review.proofread(de, "German"), de)
        finally:
            llm_review.ask = old
        self.assertEqual(late_n, 0)
        self.assertNotIn("nothing new", late)
        self.assertEqual(len(tr), len(llm_review.BRAND_LANGS))   # the stand-in says the same in every language
        self.assertIn("nothing new", again)

    def test_note_text_translations(self):
        # The nightly job translates note texts that langs/notes_<code>.json doesn't have (2026-12-05: 46 of 154
        # notes showed English on the German, French … pages); the note page then shows them, while they match.
        import llm_review
        import maintenance
        smell = "Juniper smells fresh and piney, like a glass of gin. It is usually a top note."
        origin = "The berries of a shrub from the north."
        de_smell = "Wacholder riecht frisch und harzig, wie ein Glas Gin. Er ist meist eine Kopfnote."
        de_origin = "Die Beeren eines Strauchs aus dem Norden."

        def fake_ask(prompt, model=None, attempt=0):
            if prompt.startswith("English:"):
                return {"ok": True}
            if prompt.startswith("Back-translate"):
                return {"english": origin if "Beeren" in prompt else smell}
            if prompt.startswith("A:"):
                assert "perfume note" in prompt, prompt   # the note version of the question, not the house one
                return {"same": True}
            return {"text": de_origin if ("Beeren" in prompt or "berries" in prompt) else de_smell}

        old = (llm_review.ask, llm_review.misspelled, llm_review.BASE, llm_review.OUT, llm_review.DEADLINE,
               maintenance.AUTO_DB)
        with tempfile.TemporaryDirectory() as d:
            try:
                llm_review.AUTO = maintenance.open_rw(os.path.join(d, "auto.db"))
                llm_review.ask, llm_review.misspelled = fake_ask, (lambda text, lang, keep: [])
                llm_review.BASE, llm_review.OUT, llm_review.DEADLINE = d, d, time.time() + 600   # no note_texts.json, no langs/
                llm_review.AUTO.execute("INSERT INTO note_text VALUES ('juniper', ?, ?, 'https://x', '2026-12-05')", (smell, origin))
                llm_review.AUTO.commit()
                line = llm_review.job_notes_tr(None, set())[0]
                again = llm_review.job_notes_tr(None, set())[0]
                got = {l: (s, o) for l, s, o in llm_review.AUTO.execute("SELECT lang, smell, origin FROM note_text_tr")}
                llm_review.AUTO.close()
                maintenance.AUTO_DB = os.path.join(d, "auto.db")
                pages._auto.update(mtime=None)
                de = pages.note_text("juniper", "de")
                nl = pages.note_text("juniper", "nl")   # Dutch too now (was English unless written by hand)
                en = pages.note_text("juniper", "en")
                # The English text changes: the old translation is no longer shown.
                con = maintenance.open_rw()
                con.execute("UPDATE note_text SET smell='Juniper smells like gin.' WHERE key='juniper'")
                con.commit()
                con.close()
                os.utime(maintenance.AUTO_DB, (time.time() + 5, time.time() + 5))
                changed = pages.note_text("juniper", "de")
            finally:
                (llm_review.ask, llm_review.misspelled, llm_review.BASE, llm_review.OUT, llm_review.DEADLINE,
                 maintenance.AUTO_DB) = old
                pages._auto.update(mtime=None, texts={}, brands={}, note_tr={})
        self.assertIn("8 online", line)
        self.assertIn("nothing new", again)
        self.assertEqual(sorted(got), sorted(llm_review.BRAND_LANGS))
        self.assertEqual(got["de"], (de_smell, de_origin))
        self.assertEqual((de["smell_de"], de["origin_de"]), (de_smell, de_origin))
        self.assertEqual(nl["smell_nl"], de_smell)   # the stand-in model answers German for every language
        self.assertNotIn("smell_de", en)
        self.assertNotIn("smell_de", changed)

    def test_translations_that_keep_failing_stop(self):
        # 2026-12-15: the same 42 note texts failed run after run, so the 500 behind them never got a turn. After
        # TR_TRIES runs a text is left alone, until its English changes. A model that is down doesn't count.
        import llm_review
        import maintenance
        old = (llm_review.ask, llm_review.misspelled, llm_review.BASE, llm_review.OUT, llm_review.DEADLINE)
        def down(prompt, model=None, attempt=0):
            raise OSError("down")
        with tempfile.TemporaryDirectory() as d:
            try:
                llm_review.AUTO = maintenance.open_rw(os.path.join(d, "auto.db"))
                llm_review.BASE, llm_review.OUT, llm_review.DEADLINE = d, d, time.time() + 600
                llm_review.misspelled = lambda text, lang, keep: []
                llm_review.AUTO.execute("INSERT INTO note_text VALUES ('juniper', 'Juniper smells like gin.', '', '', '2026-12-05')")
                llm_review.AUTO.execute("INSERT INTO brand_text VALUES ('chanel', 'Chanel', 'A French house.', 'https://x', '2026-12-04')")
                jobs = (llm_review.job_notes_tr, llm_review.job_brands_tr)
                llm_review.ask = down
                for _ in range(llm_review.TR_TRIES + 1):
                    for job in jobs:
                        self.assertIn("8 tried, 0 online", job(None, set())[0])
                llm_review.ask = lambda prompt, model=None, attempt=0: {"text": ""}   # never a usable answer
                for _ in range(llm_review.TR_TRIES):
                    for job in jobs:
                        self.assertIn("8 tried, 0 online", job(None, set())[0])
                for job in jobs:
                    self.assertIn("nothing new", job(None, set())[0])
                llm_review.AUTO.execute("UPDATE note_text SET smell='Juniper smells fresh, like gin.'")
                self.assertIn("8 tried", llm_review.job_notes_tr(None, set())[0])
                llm_review.AUTO.close()
            finally:
                llm_review.ask, llm_review.misspelled, llm_review.BASE, llm_review.OUT, llm_review.DEADLINE = old

    def test_morning_digest_sees_the_midnight_run(self):
        # The run at 00:00 Dutch time is 23:00 UTC, so it files its work under the day before; the 07:00 UTC digest
        # (days=1) must still show it, and must not show the run before the previous digest.
        import maintenance, datetime
        old = maintenance.AUTO_DB
        with tempfile.TemporaryDirectory() as d:
            maintenance.AUTO_DB = os.path.join(d, "auto.db")
            try:
                con = maintenance.open_rw()
                con.execute("INSERT INTO changes VALUES ('2026-12-07', 'note text nl', 'black pepper', 'new text')")
                con.execute("INSERT INTO changes VALUES ('2026-12-06', 'note text nl', 'old', 'mailed yesterday')")
                con.commit()
                con.close()
                got = maintenance.week(today=datetime.date(2026, 12, 8), days=1)
            finally:
                maintenance.AUTO_DB = old
        self.assertEqual([c["item"] for c in got["changes"]], ["black pepper"])

    def test_nightly_maintenance(self):
        import maintenance
        old = maintenance.AUTO_DB
        with tempfile.TemporaryDirectory() as d:
            maintenance.AUTO_DB = os.path.join(d, "auto.db")
            try:
                self.assertEqual(maintenance.aliases(), {})          # no file yet: nothing learned, nothing breaks
                self.assertEqual(maintenance.week()["changes"], [])
                con = maintenance.open_rw()
                day = time.strftime("%Y-%m-%d")
                con.execute("INSERT INTO note_alias VALUES ('kardemonn', 'cardamom', ?)", (day,))
                con.execute("INSERT INTO note_text VALUES ('juniper', 'Warm, sweet and almondy.', 'Seeds of a tree.', "
                            "'https://en.wikipedia.org/wiki/Tonka_bean', ?)", (day,))
                con.execute("INSERT INTO brand_text VALUES ('armani', 'Armani', 'An Italian fashion house founded by Giorgio Armani in Milan in 1975.', "
                            "'https://en.wikipedia.org/wiki/Giorgio_Armani_S.p.A.', ?)", (day,))
                con.execute("INSERT INTO changes VALUES (?, 'note name', 'Kardemonn', 'now read as cardamom')", (day,))
                con.execute("INSERT INTO todo VALUES (?, 'same perfume?', 'Armani: A = B', 'edp')", (day,))
                con.commit()
                con.close()
                # A spelling the job learned is read as the known note at the next rebuild.
                with app.db() as db:
                    add(db, "deloox.nl", "Armani", "Stronger With You Intensely", top=["Kardemonn"], pid=52802)
                    add(db, "kruidvat.nl", "Armani", "Stronger With You Intensely", top=["Kardemom"], pid=52802)
                    catalog.build(db)
                    db.commit()
                    p = catalog.perfume(db, self.pid("Intensely"))
                keys = [n["key"] for t in p["notes"].values() for n in t]
                self.assertIn("cardamom", keys)
                self.assertNotIn("kardemonn", keys)
                # Its note text is on the note page; the weekly summary lists both lists.
                pages._cache["stamp"] = None
                _, body, _ = get("/note/juniper")
                self.assertIn("Warm, sweet and almondy.", body)
                self.assertIn("checked against it automatically", body)          # honest: not checked by hand
                self.assertNotIn("Warm, sweet and almondy.", get("/note/tonka-bean")[1] or "")   # hand-made text wins
                # The house text on its brand page, with its source; in English (marked so) on other languages' pages.
                _, body, _ = get("/brand/armani")
                self.assertIn("founded by Giorgio Armani in Milan in 1975.", body)
                self.assertIn('href="https://en.wikipedia.org/wiki/Giorgio_Armani_S.p.A."', body)
                self.assertIn('"description": "An Italian fashion house', body)
                self.assertIn('<div class="brandabout" lang=en>', get("/de/brand/armani")[1])
                # Translated by the job: shown in that language, only while it matches the current English text.
                con = maintenance.open_rw()
                about = "An Italian fashion house founded by Giorgio Armani in Milan in 1975."
                con.execute("INSERT INTO brand_text_tr VALUES ('armani', 'de', 'Ein italienisches Modehaus, 1975 von Giorgio Armani in Mailand gegründet.', ?, ?)",
                            (maintenance.brand_hash(about), day))
                con.execute("INSERT INTO brand_text_tr VALUES ('armani', 'fr', 'Une ancienne traduction.', 'oldhash', ?)", (day,))
                con.commit()
                con.close()
                os.utime(maintenance.AUTO_DB, (time.time() + 5, time.time() + 5))
                de = get("/de/brand/armani")[1]
                self.assertIn('<div class="brandabout"><p>Ein italienisches Modehaus', de)
                fr = get("/fr/brand/armani")[1]
                self.assertNotIn("ancienne", fr)
                self.assertIn('<div class="brandabout" lang=en><p>An Italian', fr)
                # A text without an origin (it failed its checks) or a source: only the smell, and an honest credit.
                con = maintenance.open_rw()
                con.execute("UPDATE note_text SET origin='', source='' WHERE key='juniper'")
                con.commit()
                con.close()
                pages._auto.update(mtime=None, texts={})
                pages._cache["stamp"] = None
                _, body, _ = get("/note/juniper")
                self.assertIn("Warm, sweet and almondy.", body)
                self.assertNotIn("Seeds of a tree.", body)
                self.assertNotIn(pages.T["en"]["comesFrom"], body)
                self.assertIn("checked automatically against our perfume data", body)
                with urllib.request.urlopen(BASE + "/maintenance/week", timeout=5) as r:
                    w = json.loads(r.read())
                self.assertEqual([c["item"] for c in w["changes"]], ["Kardemonn"])
                self.assertEqual([t["kind"] for t in w["todo"]], ["same perfume?"])
            finally:
                maintenance.AUTO_DB = old
                pages._auto.update(mtime=None, texts={}, brands={})
                with app.db() as db:
                    catalog.build(db)
                    db.commit()

    def test_note_photos(self):
        import notephotos
        # Fallback photos from the article: real photos yes; maps, satellite views, molecules, drawings no.
        for name, ok in [("Apricots.jpg", True), ("Large_breaking_wave.jpg", True), ("Blood_orange_slices.jpg", True),
                         ("Mediterranean_Sea_16.61811E_38.99124N.jpg", False), ("Coriander distribution map.jpg", False),
                         ("Vanillin structure.svg", False), ("Köhler's Medizinal-Pflanzen 1887.jpg", False),
                         ("Pacific Ocean as viewed from GOES-18.jpg", False)]:
            self.assertEqual(notephotos.usable(name), ok, name)

        def commons(license):
            def opener(req, timeout=None):
                u = req.full_url
                if "en.wikipedia.org" in u:
                    return io.BytesIO(json.dumps({"query": {"pages": {"1": {"pageimage": "Tonka.jpg"}}}}).encode())
                if "commons.wikimedia.org" in u:
                    return io.BytesIO(json.dumps({"query": {"pages": {"-1": {"imageinfo": [{
                        "thumburl": "https://upload.wikimedia.org/x/400px-Tonka.jpg", "url": "https://upload.wikimedia.org/x/Tonka.jpg",
                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Tonka.jpg", "mime": "image/jpeg",
                        "extmetadata": {"LicenseShortName": {"value": license}, "Artist": {"value": "<a href='x'>Jane Doe</a>"},
                                        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0"}}}]}}}}).encode())
                return io.BytesIO(JPEG)
            return opener

        with app.db() as con:
            self.assertEqual(notephotos.refresh(con, ["tonka bean", "musk"], opener=commons("CC BY-NC-SA 2.0")), 0)   # not free
            con.execute("DELETE FROM note_images")
            self.assertEqual(notephotos.refresh(con, ["tonka bean", "musk"], opener=commons("CC BY-SA 4.0")), 1)
            self.assertIsNone(con.execute("SELECT 1 FROM note_images WHERE key='musk'").fetchone())   # animal note: skipped
            ph = notephotos.get(con, "tonka bean")
        self.assertEqual((ph["file"], ph["artist"], ph["license"]), ("tonka-bean.jpg", "Jane Doe", "CC BY-SA 4.0"))
        _, body, _ = get("/note/tonka-bean")
        self.assertRegex(body, r'src="https://api.fragrancenotes.app/photo/n/tonka-bean\.jpg\?v=[0-9a-f]+&amp;w=\d+"')
        self.assertIn("Jane Doe", body)
        self.assertIn("Wikimedia Commons</a>", body)
        self.assertIn('<section class="credits"', body)
        self.assertLess(body.index("Jane Doe"), body.index("</main>"))         # on the page, after everything else
        self.assertGreater(body.index("Jane Doe"), body.index('class="where"'))       # below the page content
        self.assertNotIn('class="swatch"', body)
        _, body, _ = get(f"/perfume/{self.pid('Intensely')}-armani-stronger-with-you-intensely")
        self.assertRegex(body, r'<span class="nimg"><img src="https://api.fragrancenotes.app/photo/n/tonka-bean\.jpg\?v=[0-9a-f]+&amp;w=\d+"')
        v1 = re.search(r'/photo/n/tonka-bean\.jpg\?v=([0-9a-f]+)', body).group(1)
        self.assertIn("<dt>Note photos</dt><dd>Wikimedia Commons", body)                 # in the credits block
        self.assertNotIn("<figcaption>", body)
        with urllib.request.urlopen(BASE + "/photo/n/tonka-bean.jpg?v=1", timeout=5) as r:
            self.assertEqual(r.read(), JPEG)
        for name in ("Piper_nigrum_-_Köhler–s_Medizinal-Pflanzen-107.jpg", "Ficus_carica_L,_1771.jpg",
                     "Orange_Blossom_(NGM_XXXI_p504).jpg"):
            self.assertTrue(notephotos.DRAWING.search(name.replace("_", " ")), name)
        for name in ("Bergamot_orange_-_whole_and_slice.jpg", "Vetiver_grass.jpg", "02017_0119_Kardamom,_Winter_in_den_Beskiden.jpg"):
            self.assertFalse(notephotos.DRAWING.search(name.replace("_", " ")), name)
        # A file picked by hand in FILES replaces the stored photo right away (no 30-day wait), and when that file
        # isn't free the photo we have stays.
        old = dict(notephotos.FILES)
        try:
            notephotos.FILES["tonka bean"] = "Tonka beans.jpg"
            with app.db() as con:
                self.assertEqual(notephotos.refresh(con, ["tonka bean"], opener=commons("CC BY-NC 2.0")), 0)
                self.assertIsNotNone(notephotos.get(con, "tonka bean"))
                self.assertEqual(notephotos.refresh(con, ["tonka bean"], opener=commons("CC0"), now=time.time() + 60), 1)
                self.assertEqual(con.execute("SELECT title FROM note_images WHERE key='tonka bean'").fetchone()[0], "Tonka beans.jpg")
                self.assertNotIn(f"?v={v1}", notephotos.get(con, "tonka bean")["url"])   # new address: no stale browser copy
                self.assertEqual(notephotos.refresh(con, ["tonka bean"], opener=commons("CC0")), 0)   # done: not again
        finally:
            notephotos.FILES.clear()
            notephotos.FILES.update(old)
        self.assertEqual(get("/photo/n/..%2F..%2Fpages.db")[0], 404)

    def test_api_still_answers_json(self):
        with urllib.request.urlopen(BASE + "/catalog/stats", timeout=5) as r:
            self.assertIn("perfumes", json.loads(r.read()))
        self.assertEqual(get("/nothing")[0], 404)


    # GET /catalog/lookup as the extension's only data source (2.0): votes, when to wear, similar, labels, year.

    def test_panel_lookup_published(self):
        pid = self.pid("Intensely")
        with app.db() as con:
            votes.add(con, pid, "v1", {"rating": 5, "longevity": 4})
            votes.add(con, pid, "v2", {"rating": 4})
            con.commit()
        pages._cache["stamp"] = None
        s, body = get_json("/catalog/lookup?brand=Armani&name=Stronger%20With%20You%20Intensely&conc=edp&gender=m&lang=nl")
        p = body["perfume"]
        self.assertEqual(p["id"], pid)
        self.assertTrue(p["url"].startswith("https://fragrancenotes.app/"), p["url"])
        self.assertEqual(p["votes"]["rating"], {"avg": 4.5, "n": 2})
        self.assertEqual(p["votes"]["longevity"]["rows"][3], {"label": pages.T["nl"]["scale"]["longevity"][3], "n": 1})
        self.assertEqual(p["votes"]["longevity"]["top"], pages.T["nl"]["scale"]["longevity"][3])
        self.assertIsNone(p["votes"]["sillage"])
        self.assertEqual(p["labels"]["accords"], pages.T["nl"]["accordsH"])
        self.assertEqual([w["key"] for w in p["wear"]], ["winter", "spring", "summer", "fall", "day", "night"])
        self.assertEqual(sum(w["n"] for w in p["wear"][:4]), 100)
        self.assertEqual(sum(w["n"] for w in p["wear"][4:]), 100)
        self.assertTrue(all("label" in n for t in p["notes"].values() for n in t))
        self.assertIsNone(body["key"])

    def test_panel_lookup_by_id_and_fragrantica(self):
        pid = self.pid("Intensely")
        self.assertEqual(get_json(f"/catalog/lookup?id={pid}")[1]["perfume"]["id"], pid)
        self.assertEqual(get_json("/catalog/lookup?fragrantica=52802")[1]["perfume"]["id"], pid)
        self.assertIsNone(get_json("/catalog/lookup?id=000000000000")[1]["perfume"])
        self.assertIsNone(get_json("/catalog/lookup?fragrantica=1")[1]["perfume"])

    def test_panel_lookup_unknown_and_ambiguous_give_a_key(self):
        s, body = get_json("/catalog/lookup?brand=Creed&name=Aventus&conc=edp&gender=m")
        self.assertEqual((body["perfume"], body["key"]), (None, "creed|aventus|edp|m"))
        with app.db() as con:   # Guilty for men too: brand + name without a gender now fits two perfumes
            for shop in ("douglas.nl", "notino.nl"):
                add(con, shop, "Gucci", "Guilty", top=["Citroen", "Lavendel", "Peper"], gender="m")
            catalog.build(con)
            con.commit()
        s, body = get_json("/catalog/lookup?brand=Gucci&name=Guilty")
        self.assertIsNone(body["perfume"])
        self.assertEqual(body["key"], "gucci|guilty||")

    def test_wear_estimate(self):
        self.assertEqual(set(panel_api.WEAR), set(accords.COLOURS))
        notes = lambda *ks: {"top": [{"en": k, "key": k, "name": k, "confirmed": True} for k in ks], "heart": [], "base": []}
        hot = panel_api.wear({"name": "x", "notes": notes("lemon", "bergamot", "grapefruit"), "families": []})
        cold = panel_api.wear({"name": "x", "notes": notes("vanilla", "amber", "benzoin"), "families": []})
        n = lambda w, k: next(x["n"] for x in w if x["key"] == k)
        self.assertGreater(n(hot, "summer"), n(hot, "winter"))
        self.assertGreater(n(hot, "day"), n(hot, "night"))
        self.assertGreater(n(cold, "winter"), n(cold, "summer"))
        self.assertGreater(n(cold, "night"), n(cold, "day"))
        self.assertIsNone(panel_api.wear({"name": "x", "notes": {"top": [], "heart": [], "base": []}, "families": []}))
        # Not evenly spread: the season a perfume suits stands out (Tygo 2026-12-07: "always really evenly spread").
        self.assertGreaterEqual(n(hot, "summer"), 50)
        self.assertGreaterEqual(n(cold, "winter") - n(cold, "summer"), 30)
        mixed = panel_api.wear({"name": "x", "notes": notes("bergamot", "pepper", "vetiver", "ambroxan", "cedar"), "families": []})
        seasons = [n(mixed, k) for k in ("winter", "spring", "summer", "fall")]
        self.assertGreaterEqual(max(seasons) - min(seasons), 15, seasons)

    def test_lookup_reads_the_shop_notes(self):
        # A perfume the database doesn't know: the notes the shop page lists (here Dutch) come back matched to ours,
        # named in the panel's language, with the main accords and when to wear worked out from them.
        s, body = get_json("/catalog/lookup?brand=Nobody&name=Unknown%20One&lang=en"
                           "&top=Citroen,Bergamot&heart=Lavendel,Zwarte%20peper&base=Vanille,Cederhout,Iets%20Raars")
        self.assertIsNone(body["perfume"])
        shop = body["shop"]
        self.assertEqual([n["label"] for n in shop["notes"]["top"]], ["Lemon", "Bergamot"])
        self.assertEqual(shop["notes"]["base"][2]["label"], "Iets Raars")   # unknown: as the shop wrote it
        self.assertTrue(shop["accords"] and all(a["bg"].startswith("#") and len(a["bg"]) == 7 for a in shop["accords"]))
        self.assertEqual([w["key"] for w in shop["wear"]], ["winter", "spring", "summer", "fall", "day", "night"])
        # Without notes nothing extra.
        self.assertNotIn("shop", get_json("/catalog/lookup?brand=Nobody&name=Unknown%20One&lang=en")[1])
        # The shop's layers as it gives them (vanilla in heart and base is what it says), but one note twice in one
        # layer ("Vanille" and "Madagascar vanille", both our vanilla) shows once.
        shop = get_json("/catalog/lookup?brand=Nobody&name=Unknown%20One&lang=en"
                        "&heart=Vanille,Jasmijn&base=Madagascar%20vanille,Vanille,Muskus")[1]["shop"]
        self.assertEqual([n["label"] for n in shop["notes"]["heart"]], ["Vanilla", "Jasmine"])
        self.assertEqual([n["label"] for n in shop["notes"]["base"]], ["Vanilla", "Musk"])

    def test_release_year_when_shops_agree(self):
        pid = self.pid("Intensely")
        with app.db() as con:
            con.execute("UPDATE facts SET year=2019 WHERE name LIKE '%Intensely%'")
            catalog.build(con)
            con.commit()
        self.assertEqual(get_json(f"/catalog/lookup?id={pid}")[1]["perfume"]["year"], 2019)
        with app.db() as con:
            con.execute("UPDATE facts SET year=2020 WHERE shop='notino.nl' AND name LIKE '%Intensely%'")
            catalog.build(con)
            con.commit()
        self.assertIsNone(get_json(f"/catalog/lookup?id={pid}")[1]["perfume"]["year"])

    def test_photo_allows_the_extension(self):
        self.assertEqual(get("/photo/unknown.jpg")[2]["Access-Control-Allow-Origin"], "*")


if __name__ == "__main__":
    unittest.main(verbosity=2)
