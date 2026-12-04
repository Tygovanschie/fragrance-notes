"""Where a perfume is in its life: still made, or discontinued.

Tygo marks a perfume discontinued by hand on the private review page (/review/discontinued); the website then
shows it on the perfume page and its cards. There is no reliable automatic source (Fragrantica relies on members
and editors too), so nothing is marked without him.

The framework for a later automatic hint is here too: unseen() lists published perfumes that no shop has shown
for UNSEEN_DAYS. That is a fact ("not seen in shops lately"), not a claim it is discontinued, and with few
installs sharing it mostly means nobody looked. So it is shown only to Tygo on the review page, as candidates to
check, and on the public site only once SHOW_UNSEEN is turned on (Tygo, 2026-12-04: not yet).
"""
import sqlite3
from datetime import date, timedelta

STATUSES = ("discontinued",)
UNSEEN_DAYS = 120
SHOW_UNSEEN = False   # public "not seen in shops lately" label; off until enough shops are covered


def init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS perfume_status (
        id TEXT PRIMARY KEY, status TEXT NOT NULL, day TEXT NOT NULL)""")


def mark(con, pid, status):
    """Set a perfume's status (one of STATUSES), or clear it with status None. False for an unknown status."""
    if status is not None and status not in STATUSES:
        return False
    init(con)
    with con:
        if status is None:
            con.execute("DELETE FROM perfume_status WHERE id=?", (pid,))
        else:
            con.execute("INSERT OR REPLACE INTO perfume_status (id, status, day) VALUES (?,?,date('now'))", (pid, status))
    return True


def statuses(con):
    """{perfume id: {"status", "day"}}. A mark follows the perfume when the catalog merges it into another id."""
    try:
        rows = con.execute("SELECT id, status, day FROM perfume_status").fetchall()
    except sqlite3.OperationalError:
        return {}
    out = {r[0]: {"status": r[1], "day": r[2]} for r in rows}
    try:
        moved = dict(con.execute("SELECT old, new FROM catalog_moved").fetchall())
    except sqlite3.OperationalError:
        moved = {}
    for old in [k for k in out if k in moved]:
        new, seen = moved[old], {old}
        while new in moved and new not in seen:   # a chain of merges
            seen.add(new)
            new = moved[new]
        out.setdefault(new, out[old])
    return out


def status_of(con, pid):
    return (statuses(con).get(pid) or {}).get("status")


def unseen(perfumes, today=None, days=UNSEEN_DAYS):
    """Published perfumes no shop has shown for `days` (their lastSeen is older), longest unseen first."""
    cut = ((today or date.today()) - timedelta(days=days)).isoformat()
    old = [p for p in perfumes if p.get("lastSeen") and p["lastSeen"] < cut]
    return sorted(old, key=lambda p: p["lastSeen"])


# ---------- the private page (/review/discontinued?key=…) ----------

def review_html(perfumes, marks, key, q="", done="", today=None):
    """Search a published perfume and mark it discontinued (or undo); below, what is marked and, as hints only,
    the perfumes no shop has shown lately. Forms only, no script, like /review."""
    import html
    import catalog
    E = html.escape
    by_id = {p["id"]: p for p in perfumes}

    def row(p, extra=""):
        st = (marks.get(p["id"]) or {}).get("status")
        action, label = ("clear", "Undo") if st else ("discontinued", "Mark discontinued")
        form = (f'<form method="post" action="/review/discontinued"><input type="hidden" name="key" value="{E(key)}">'
                f'<input type="hidden" name="id" value="{E(p["id"])}"><input type="hidden" name="status" value="{action}">'
                f'<input type="hidden" name="q" value="{E(q)}"><button class="{"reject" if st else "approve"}">{label}</button></form>')
        tag = f' <span class="tag">discontinued since {E(marks[p["id"]]["day"])}</span>' if st else ""
        return (f'<li><p><b>{E(p["brand"])}</b> {E(p["name"])}{tag}{extra} '
                f'<a href="https://fragrancenotes.app/perfume/{E(p["id"])}">page</a></p><div class="b">{form}</div></li>')

    words = catalog.plain(q).split()
    hits = [p for p in perfumes if words and all(f" {w}" in " " + catalog.plain(f'{p["brand"]} {p["name"]}') for w in words)][:30]
    found = ("<ul>" + "".join(row(p) for p in hits) + "</ul>") if hits else (f"<p class='muted'>Nothing found for “{E(q)}”.</p>" if q else "")
    marked = [by_id[i] for i in sorted(marks, key=lambda i: marks[i]["day"], reverse=True) if i in by_id]
    marked_html = ("<ul>" + "".join(row(p) for p in marked) + "</ul>") if marked else "<p class='muted'>None yet.</p>"
    old = [p for p in unseen(perfumes, today) if p["id"] not in marks][:40]
    old_html = ("<ul>" + "".join(row(p, f' <span class="muted">last seen {E(p["lastSeen"])}</span>') for p in old) + "</ul>"
                if old else "<p class='muted'>None: every perfume was seen in a shop in the last "
                            f"{UNSEEN_DAYS} days.</p>")
    note = f'<p class="done">{E(done)}</p>' if done else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>Discontinued | Fragrance Notes</title><style>
body{{margin:0;background:#f4eef3;color:#2b1426;font:16px/1.5 system-ui,sans-serif}}main{{max-width:860px;margin:0 auto;padding:24px 16px 60px}}
h1{{font-size:1.8rem;margin:0 0 4px}}h2{{font-size:1.15rem;margin:28px 0 10px}}ul{{list-style:none;margin:0;padding:0}}
li{{background:#fff;border:1px solid #e3d6e0;border-radius:14px;padding:12px 14px;margin:0 0 10px;display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}}
li p{{margin:0;flex:1 1 380px}}form{{margin:0}}button{{border:0;border-radius:999px;padding:9px 16px;font:600 .95rem system-ui;cursor:pointer}}
.approve{{background:#7e2f63;color:#fff}}.reject{{background:#f4eef3;color:#7e2f63;box-shadow:inset 0 0 0 1.5px #c58bb0}}a{{color:#7e2f63}}
.done{{background:#e6f2ea;color:#173f28;padding:10px 14px;border-radius:12px}}.muted{{color:#5e4a59;font-size:.9rem}}
.tag{{font-size:.8rem;color:#4a1a3b;border:1px solid #c58bb0;border-radius:999px;padding:1px 8px;margin-left:4px}}
.s{{display:flex;gap:8px;margin:14px 0}}.s input{{flex:1;padding:10px 14px;border:1.5px solid #e3d6e0;border-radius:999px;font:inherit}}</style></head><body><main>
<p><a href="/review?key={E(key)}">← Review</a></p>
<h1>Discontinued perfumes</h1>
<p class="muted">Marked perfumes show “Discontinued” on their page and cards, right away. Undo takes it off again.</p>
{note}
<form class="s" method="get" action="/review/discontinued"><input type="hidden" name="key" value="{E(key)}">
<input type="search" name="q" value="{E(q)}" placeholder="Search a perfume or brand"><button class="approve">Search</button></form>
{found}
<h2>Marked ({len(marked)})</h2>{marked_html}
<h2>Not seen in a shop for {UNSEEN_DAYS}+ days ({len(old)})</h2>
<p class="muted">Only a hint: with few installs sharing, “not seen” often just means nobody looked. Check the brand's site before
marking. This list is not shown on the website.</p>{old_html}
</main></body></html>"""
