"""The "missing notes" list on the private review page (/review/notes?key=…): perfumes in the catalog that don't have
enough confirmed notes for a page yet, with links to where the extension can read them in Tygo's own browser.

Nothing here fetches anything: the server only builds links. The notes arrive the normal way, when someone with the
"Help build the open perfume database" setting on opens the page.

- Brand site: one visit is enough, because notes from the brand's own website count as confirmed (catalog.OFFICIAL_SITES,
  the same list as OFFICIAL_SITES in settings.js). The link is a web search limited to the brand's domains, since the
  server doesn't keep page addresses.
- Shops: a note is confirmed once two different shops list it, so the list says which shops already did.
"""
import html
import json
from urllib.parse import quote_plus

import catalog
import obf

SHOW = 60
SHOPS = (("Douglas", "douglas.nl", "https://www.douglas.nl/nl/search?q="),
         ("Notino", "notino.nl", "https://www.notino.nl/search.asp?exps="),
         ("Parfumwebshop", "parfumwebshop.nl", "https://parfumwebshop.nl/catalogsearch/result/?q="))
CONC = {"edp": "Eau de Parfum", "edt": "Eau de Toilette", "parfum": "Parfum", "edc": "Eau de Cologne",
        "extrait": "Extrait de Parfum", "elixir": "Elixir"}


def brand_sites():
    """{brand_key: [domains]} for the brands with an official site the extension reads."""
    out = {}
    for d, b in catalog.OFFICIAL_SITES.items():
        out.setdefault(catalog.brand_key(b), []).append(d)
    return out


def todo(con, page_min=catalog.PAGE_CONFIRMED):
    """(brand, shops): perfumes without a page, closest to one first. Each item: id, brand, name, conc, confirmed,
    named (notes any source names), seen (shops that sent facts), sites (brand domains, empty when there is none or it already sent its notes)."""
    sites = brand_sites()
    brand, shops = [], []
    for r in con.execute("SELECT id, brand, name, conc, shops, reports, confirmed, data FROM catalog WHERE confirmed < ?",
                         (page_min,)):
        d = json.loads(r["data"])
        seen = [s for s in d.get("shopList", []) if s != obf.SOURCE]
        named = sum(len(t) for t in d.get("notes", {}).values())
        own = sites.get(catalog.brand_key(r["brand"]), [])
        # The brand site already sent what it has: another visit adds nothing. Unless that visit gave no notes at all:
        # then the extension couldn't read them (jomalone.co.uk before 2026-12-03) and a visit after an update may.
        if set(own) & set(seen) and named:
            own = []
        it = {"id": r["id"], "brand": r["brand"], "name": r["name"], "conc": r["conc"], "confirmed": r["confirmed"],
              "named": named, "seen": seen, "pop": r["shops"] + r["reports"],
              "sites": own}
        (brand if it["sites"] else shops).append(it)
    brand.sort(key=lambda x: (-x["confirmed"], -x["pop"], -x["named"], x["brand"], x["name"]))
    # Without a brand site a note needs a second shop: perfumes whose notes one shop already named come first.
    shops.sort(key=lambda x: (-x["confirmed"], -(x["named"] > 0 and len(x["seen"]) == 1), -x["pop"], -x["named"],
                              x["brand"], x["name"]))
    return brand, shops


def _query(it):
    return f'{it["brand"]} {it["name"]} {CONC.get(it["conc"], "")}'.strip()


def html_page(con, key, page_min=catalog.PAGE_CONFIRMED):
    E = html.escape
    brand, shops = todo(con, page_min)

    def row(it, links):
        state = f'{it["confirmed"]} of {page_min} confirmed' + (f', {it["named"]} named' if it["named"] else ", no notes yet")
        seen = f' · seen at {E(", ".join(it["seen"]))}' if it["seen"] else ""
        return (f'<li><p><b>{E(it["brand"])}</b> {E(it["name"])} <span class="muted">{E(it["conc"])}</span><br>'
                f'<span class="muted">{E(state)}{seen}</span></p><div class="b">{links}</div></li>')

    def a(cls, url, text):
        return f'<a class="{cls}" href="{E(url)}" target="_blank" rel="noreferrer">{text}</a>'

    def brand_links(it):
        return a("go", brand_link(it), "Brand site") + a("alt", brand_search(it), "search")

    def shops_html(it):
        return "".join(a("go", u, n) + a("alt", s, "search") for n, u, s in shop_links(it, search=True))

    def block(title, sub, items, links):
        if not items:
            return ""
        more = f'<p class="muted">… and {len(items) - SHOW} more.</p>' if len(items) > SHOW else ""
        return (f'<h2>{E(title)} ({len(items)})</h2><p class="muted">{sub}</p>'
                f'<ul>{"".join(row(it, links(it)) for it in items[:SHOW])}</ul>{more}')

    # The shop list in three: one visit gives these a page (notes from one shop, or some already confirmed); seen at a
    # shop that gave no notes; and only a barcode from Open Beauty Facts (no shop has sent anything yet).
    close = [it for it in shops if it["confirmed"] or (it["named"] and len(it["seen"]) == 1)]
    bare = [it for it in shops if it not in close and it["seen"]]
    barcode = [it for it in shops if it not in close and not it["seen"]]
    pages = con.execute("SELECT COUNT(*) FROM catalog WHERE confirmed >= ?", (page_min,)).fetchone()[0]
    summary = (f'<p class="sum"><b>{pages}</b> with a page · <b>{len(brand) + len(close)}</b> one visit away · '
               f'<b>{len(bare)}</b> seen without notes · <b>{len(barcode)}</b> only a barcode</p>')
    body = (block("One visit to the brand site is enough",
                  "Notes on the brand's own product page count as confirmed straight away. Open the product page, "
                  "wait for the panel, done. The button jumps to the first web result on the brand's site; if that's "
                  "the wrong page, \"search\" lists all results.", brand, brand_links)
            + block("One shop visit away",
                    "One shop already named the notes; the same notes at a second shop confirm them. Only shops that "
                    "haven't sent this perfume are offered.", close, shops_html)
            + block("Seen at a shop, but no notes",
                    "A shop sent the name but no notes (often a page without a notes list). Another shop usually has them.",
                    bare, shops_html)
            + block("Only a barcode so far",
                    "From Open Beauty Facts: a name and barcode, no notes. Most popular first; two shop visits each.",
                    barcode, shops_html)) or "<p>Every perfume in the catalog has a page.</p>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Missing notes | Fragrance Notes</title><style>
body{{margin:0;background:#f4eef3;color:#2b1426;font:16px/1.5 system-ui,sans-serif}}main{{max-width:860px;margin:0 auto;padding:24px 16px 60px}}
h1{{font-size:1.8rem;margin:0 0 4px}}h2{{font-size:1.15rem;margin:28px 0 4px}}ul{{list-style:none;margin:10px 0 0;padding:0}}
li{{background:#fff;border:1px solid #e3d6e0;border-radius:14px;padding:12px 14px;margin:0 0 10px;display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}}
li p{{margin:0;flex:1 1 380px;overflow-wrap:anywhere}}.b{{display:flex;gap:8px;flex-wrap:wrap}}a{{color:#7e2f63}}
.go{{background:#7e2f63;color:#fff;border-radius:999px;padding:8px 14px;font:600 .9rem system-ui;text-decoration:none}}
.alt{{align-self:center;font-size:.85rem;margin:0 6px 0 -2px}}.muted{{color:#5e4a59;font-size:.9rem}}
.go:visited{{background:#c9b8c4}}.sum{{background:#fff;border:1px solid #e3d6e0;border-radius:14px;padding:10px 14px}}</style></head><body><main>
<p><a href="/review?key={E(quote_plus(key))}">← Review</a></p>
<h1>Missing notes</h1><p class="muted">Perfumes in the database without a page yet: a page needs {page_min} confirmed notes.
The extension reads the notes in your browser when "Help build the open perfume database" is on (Settings → Data).
The catalog rebuilds every hour, so a perfume leaves this list within the hour after it has enough. Buttons you
already opened turn grey.</p>
{summary}{body}</main></body></html>"""


def jump(domain, words):
    """A link that opens the first web result on `domain` straight away (DuckDuckGo's "\\" query), so a click lands on
    the product page itself rather than on a list of results. The server still keeps no page addresses."""
    return "https://duckduckgo.com/?q=" + quote_plus(f"\\ site:{domain} {words}")


def brand_domain(it):
    """The brand's main site: a .com one first, else the first in the list."""
    return next((d for d in it["sites"] if d.endswith(".com")), it["sites"][0])


def brand_link(it):
    return jump(brand_domain(it), _query(it))


def brand_search(it):
    q = " OR ".join(f"site:{d}" for d in it["sites"][:4]) + f' {it["name"]}'
    return "https://www.google.com/search?q=" + quote_plus(q)


def shop_links(it, search=False):
    """[(shop, link to the product page)]; with search=True [(shop, product link, the shop's own search)]."""
    q = _query(it)
    # The brand in quotes: without it "Van Gils Strictly" jumped to Jil Sander's Strictly.
    exact = f'"{it["brand"]}" ' + f'{it["name"]} {CONC.get(it["conc"], "")}'.strip()
    new = [s for s in SHOPS if s[1] not in it["seen"]] or SHOPS   # a shop that already sent facts adds nothing
    return [(n, jump(d, exact), u + quote_plus(q)) if search else (n, jump(d, exact)) for n, d, u in new]


def top(con, n=10, page_min=catalog.PAGE_CONFIRMED):
    """The n perfumes where one visit helps most, for the daily email: closest to a page first, a brand-site visit
    (which confirms at once) before a shop visit. [{item, detail, links: [[label, url]]}]"""
    brand, shops = todo(con, page_min)
    pick = sorted([(0, i, it) for i, it in enumerate(brand)] + [(1, i, it) for i, it in enumerate(shops)],
                  key=lambda x: (-x[2]["confirmed"], x[0], x[1]))[:n]
    out = []
    for kind, _, it in pick:
        detail = f'{it["confirmed"]}/{page_min} confirmed' + (f', seen at {", ".join(it["seen"])}' if it["seen"] else "")
        links = [["Brand site", brand_link(it)]] if kind == 0 else [list(x) for x in shop_links(it)]
        out.append({"item": f'{it["brand"]} {it["name"]}' + (f' ({it["conc"]})' if it["conc"] else ""),
                    "detail": detail, "links": links})
    return out
