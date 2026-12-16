"""AI in industries blogs (2026-12-01, PROPOSED with feat/industry-blogs).

Stories about AI in one industry, shown under Blogs -> AI in industries, one
industry per story. The industries are the domains of contract/industry_ai.yaml,
the same list the Industry AI agent collects posts for, so a story's industry is
always one the board already knows.

WRITTEN BY HAND FOR NOW. Claude Code writes each story from the Industry AI posts
in the shared database, and `scripts/industry_blogs.py ingest` stores it. The
agent that will write them later is planned, not built
(the plan lives outside the repo, ai-industries-blog-agent.md). Whoever or
whatever writes a story, the same three steps hold:

    validate()   refuses a story that is missing a field or carries markup a
                 page must never run (a script, an iframe, an event handler)
    store()      stores it `pending`, never overwriting a stored story
    decide()     a person approves, rejects or moves it back, in Admin

Only `approved` stories reach the public reads (index, domain_view, find).

THE STORED FORM (`doc`) is what the page renders: header fields, a cover SVG, the
table of contents and the article body as HTML. The body is the reviewed text, not
a template: X and Reddit posts are in it as their platforms' own embed markup
(blockquote.twitter-tweet / blockquote.reddit-embed-bq), loaded on the page by
web/src/board/embeds.js, never quoted.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import nh3
import yaml

from judge import kite_pulse_mix as kpm

ROOT = Path(__file__).resolve().parents[1]
DOMAINS_FILE = ROOT / "contract" / "industry_ai.yaml"

#: The story formats the plan names. A story in any other format is refused
#: rather than shown under a tab nobody made (rule 12).
FORMATS = (
    "Field guide",
    "Field report",
    "Tutorial",
    "Explainer",
    "Analysis",
    "Research radar",
    "Debate",
    "Myth vs reality",
    "Roundup",
    "Essay",
)
#: The six header styles the page knows how to draw.
STYLES = ("classic", "split", "italic", "watermark", "marker", "boxed")
STATES = ("pending", "approved", "rejected")
DECISIONS = {"approve": "approved", "reject": "rejected", "move_back": "pending"}

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
#: THE BODY IS CHECKED AGAINST AN ALLOWLIST, NOT A BLOCKLIST (#705 review, anooj).
#: The page puts it in through innerHTML - Admin's preview too, where the reader
#: is signed in - and a blocklist let `<svg/onload=...>`, an entity-encoded
#: `javascript:` and a tab inside the scheme through. nh3 (ammonia) keeps only
#: these tags and attributes and http(s) links; a stored body must be exactly
#: what it returns, so anything outside the list refuses the story rather than
#: being dropped quietly. The tags are the ones the stories use (text, lists,
#: figures as inline SVG, embed blocks), counted over the 22 stories, 2026-12-01.
_SVG_SHAPE = frozenset(
    {"g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text", "tspan"}
)
_SVG_ATTRS = frozenset(
    {
        "fill",
        "stroke",
        "stroke-width",
        "stroke-dasharray",
        "stroke-linecap",
        "stroke-linejoin",
        "opacity",
        "transform",
        "font-family",
        "font-size",
        "font-weight",
        "letter-spacing",
        "text-anchor",
        "x",
        "y",
        "cx",
        "cy",
        "r",
        "rx",
        "ry",
        "width",
        "height",
        "d",
    }
)
BODY_TAGS = frozenset(
    {
        "a",
        "b",
        "em",
        "strong",
        "i",
        "blockquote",
        "br",
        "cite",
        "div",
        "figcaption",
        "figure",
        "h2",
        "h3",
        "li",
        "ol",
        "ul",
        "p",
        "section",
        "span",
        "svg",
        *_SVG_SHAPE,
    }
)
BODY_ATTRS = {
    "*": {"class", "id"},
    "a": {"href", "target", "rel"},
    "blockquote": {"style"},
    "figure": {"data-embed"},
    "p": {"style"},
    "svg": {"viewBox", "xmlns", "role", "aria-label", "width", "height", "preserveAspectRatio"},
    **{t: set(_SVG_ATTRS) for t in _SVG_SHAPE},
}


def clean_body(html: str) -> str:
    """The body as the allowlist keeps it. A stored body must equal this."""
    return nh3.clean(
        html,
        tags=set(BODY_TAGS),
        attributes=BODY_ATTRS,
        url_schemes={"http", "https"},
        link_rel=None,
        strip_comments=True,
        filter_style_properties={"height", "font-size", "color"},
    )


#: The cover is shown as an <img>, where nothing runs; it is still refused when it
#: carries a script, a frame or a handler, so a cover never depends on that.
_UNSAFE = re.compile(
    r"<\s*/?\s*(script|iframe|object|embed|style|link|meta|form|input|textarea|base|foreignobject)\b"
    r"|\son[a-z]+\s*="
    r"|javascript\s*:"
    r"|\bsrcdoc\s*=",
    re.IGNORECASE,
)
_X_URL = re.compile(r"^https://x\.com/[A-Za-z0-9_]+/status/\d+$")
#: A Reddit post by its id alone, as the evidence feed embeds it: the long
#: address spells out the post's title, and a post's words stay out of the repo.
_REDDIT_URL = re.compile(r"^https://www\.reddit\.com/comments/[a-z0-9]+/$")
#: WHERE AN EMBED GOES (#705, after the board's blog posts): X and Reddit posts
#: are DATA in `embeds` - platform, link, our caption - and the body holds only a
#: numbered placeholder. The page draws each one with the board's own embedBlock
#: (web/src/board/views.js), as a model post does, and a Reddit post's title is
#: read from the database when the story is served (find), never stored here.
_EMBED_SLOT = re.compile(r'<figure class="ib-embed" data-embed="(\d+)"></figure>')
_PLATFORM_MARKUP = re.compile(
    r'class="(?:twitter-tweet|reddit-embed-bq)"|platform\.twitter|embed\.reddit'
)
_REFS = re.compile(r'<section class="refs"[^>]*>(.*?)</section>', re.S)

#: Every key a stored story carries, with its type. A missing or mistyped key is
#: refused; nothing is defaulted (rule 12).
FIELDS: dict[str, type | tuple[type, ...]] = {
    "domain": str,
    "slug": str,
    "position": int,
    "kind": str,
    "style": str,
    "mark": str,
    "hook": str,
    "title": str,
    "accent": str,
    "dek": str,
    "read_minutes": int,
    "written_on": str,
    "cover": dict,
    "toc": list,
    "body_html": str,
    "embeds": list,
    "references": int,
    "related": list,
}


def _svg_is_xml(svg: str) -> bool:
    """True when the cover parses as XML with an <svg viewBox>. A cover is shown
    as an image, and an image parses SVG as XML, case-sensitively: an HTML
    parser's lowercased `viewbox` or `lineargradient` silently drops the
    picture's size and fills (found 2026-12-01 on the first export)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(svg)
    except ET.ParseError:
        return False
    return root.tag in ("svg", "{http://www.w3.org/2000/svg}svg") and "viewBox" in root.attrib


class StoryRefused(ValueError):
    """A story that may not be stored, with every reason at once."""

    def __init__(self, slug: str, reasons: list[str]):
        self.slug, self.reasons = slug, reasons
        super().__init__(f"{slug}: " + "; ".join(reasons))


class DecisionRefused(ValueError):
    """A decision on a story that does not exist, or one that is not a decision."""


def domains() -> dict[str, dict]:
    """The industries, in the contract's order: key -> name, kind and whether the
    agent is collecting for it. Read on every call so an edit to the contract shows
    without a restart; it is a small file."""
    raw = yaml.safe_load(DOMAINS_FILE.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("domains"), dict):
        raise ValueError("contract/industry_ai.yaml needs `domains`")
    return {
        k: {"name": d["name"], "kind": d.get("kind", "industry"), "active": d.get("active", True)}
        for k, d in raw["domains"].items()
    }


def validate(doc: dict, known: dict[str, dict] | None = None) -> None:
    """Refuse a story that is incomplete, unsafe or names an unknown industry.
    Raises StoryRefused with every reason found, never the first only."""
    known = domains() if known is None else known
    slug = str(doc.get("slug", "?"))
    bad: list[str] = []
    for key, typ in FIELDS.items():
        if key not in doc:
            bad.append(f"missing `{key}`")
        elif not isinstance(doc[key], typ) or (typ is int and isinstance(doc[key], bool)):
            bad.append(f"`{key}` must be {typ.__name__}")
    if bad:
        raise StoryRefused(slug, bad)
    if doc["domain"] not in known:
        bad.append(f"unknown industry `{doc['domain']}` (contract/industry_ai.yaml)")
    if not _SLUG.match(doc["slug"]):
        bad.append("slug must be lowercase words joined by hyphens")
    if doc["kind"] not in FORMATS:
        bad.append(f"unknown format `{doc['kind']}`")
    if doc["style"] not in STYLES:
        bad.append(f"unknown header style `{doc['style']}`")
    if not _DATE.match(doc["written_on"]):
        bad.append("written_on must be YYYY-MM-DD")
    for key in ("hook", "title", "dek", "body_html"):
        if not doc[key].strip():
            bad.append(f"`{key}` is empty")
    if doc["position"] < 1:
        bad.append("position must be 1 or more (the story's place in its industry's edition)")
    if doc["read_minutes"] < 1:
        bad.append("read_minutes must be at least 1")
    cover = doc["cover"]
    if not (isinstance(cover.get("svg"), str) and cover["svg"].lstrip().startswith("<svg")):
        bad.append("cover.svg must be an <svg> element")
    elif not _svg_is_xml(cover["svg"]):
        bad.append(
            "cover.svg must be well-formed SVG with its viewBox (it is shown as an image, "
            "which rejects lowercased names such as `viewbox` or `lineargradient`)"
        )
    if not isinstance(cover.get("alt"), str) or not cover["alt"].strip():
        bad.append("cover.alt is required (the picture's description)")
    if m := _UNSAFE.search(cover.get("svg") or ""):
        bad.append(f"cover.svg carries markup a page must not run: {m.group(0)!r}")
    if clean_body(doc["body_html"]) != doc["body_html"]:
        bad.append(
            "body_html carries markup outside the allowlist (a script, a handler, an unsafe "
            "link or an unlisted tag or attribute); store judge.industry_blogs.clean_body(body)"
        )
    refs = _REFS.search(doc["body_html"])
    listed = refs.group(1).count("<li") if refs else 0
    if listed != doc["references"]:
        bad.append(f"`references` is {doc['references']} but the reference list has {listed}")
    for i, t in enumerate(doc["toc"]):
        if not (
            isinstance(t, dict) and isinstance(t.get("id"), str) and isinstance(t.get("label"), str)
        ):
            bad.append(f"toc[{i}] needs an id and a label")
        elif f'id="{t["id"]}"' not in doc["body_html"]:
            bad.append(f"toc[{i}] points at #{t['id']}, which the body does not have")
    for i, e in enumerate(doc["embeds"]):
        url = e.get("url") if isinstance(e, dict) else None
        plat = e.get("platform") if isinstance(e, dict) else None
        pattern = {"x": _X_URL, "reddit": _REDDIT_URL}.get(plat)
        if not (pattern and isinstance(url, str) and pattern.match(url)):
            bad.append(f"embeds[{i}] must be an x.com status or a reddit.com/comments/<id>/ post")
        cap = e.get("caption") if isinstance(e, dict) else None
        if not (isinstance(cap, str) and cap.strip()) or "<" in (cap or ""):
            bad.append(f"embeds[{i}] needs a caption in our words, as plain text")
    # X and Reddit appear only through `embeds`, one placeholder each, in order
    # (blog_rules.yaml reddit-x-embedded): never as markup in the body.
    if _PLATFORM_MARKUP.search(doc["body_html"]):
        bad.append("the body holds an X or Reddit embed's markup; list the post in `embeds`")
    slots = [int(n) for n in _EMBED_SLOT.findall(doc["body_html"])]
    if slots != list(range(len(doc["embeds"]))):
        bad.append(
            f"the body's embed placeholders {slots} must number "
            f"`embeds` 0..{len(doc['embeds']) - 1} in order"
        )
    if not all(isinstance(s, str) and _SLUG.match(s) for s in doc["related"]):
        bad.append("related must be story slugs")
    # A KITE PULSE STORY (2026-12-14, contract/kite_pulse_mix.yaml): the product
    # named only in its closing section, under a heading naming it, with its
    # address; figures there from the product overview alone.
    if kpm.applies("industry_blogs"):
        bad += kpm.piece_problems(_kp_parts(doc))[1]
    if bad:
        raise StoryRefused(slug, bad)


def _plain(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment or "")).split())


def _kp_parts(doc: dict) -> list:
    """The story in reading order for the Kite Pulse check: its header (hook,
    title, dek, the cover's description) and the body before the first h2, then
    one part per h2. The reference list is left out: it is a list of sources."""
    chunks = re.split(r"<h2\b[^>]*>(.*?)</h2>", _REFS.sub("", doc["body_html"]), flags=re.S | re.I)
    head = " ".join(str(doc.get(k) or "") for k in ("hook", "title", "dek"))
    head += " " + str((doc.get("cover") or {}).get("alt") or "")
    parts = [kpm.Part("", _plain(head + " " + chunks[0]))]
    for i in range(1, len(chunks), 2):
        parts.append(kpm.Part(_plain(chunks[i]), _plain(chunks[i + 1])))
    return parts


def store(conn, docs: list[dict], *, writer: str) -> dict:
    """Validate every story first, then store them `pending` in one transaction.
    One refused story stores nothing, so a batch never lands half-checked. A slug
    already stored is left as it is (ON CONFLICT DO NOTHING) and named."""
    known = domains()
    refused = []
    for d in docs:
        try:
            validate(d, known)
        except StoryRefused as e:
            refused.append({"slug": e.slug, "reasons": e.reasons})
    # THE MIX (contract/kite_pulse_mix.yaml): 1-2 Kite Pulse stories in every 5
    # stored, counted over the pending and approved ones and then this batch in
    # its own order. A story that breaks it refuses the batch, like any refusal.
    if not refused and kpm.applies("industry_blogs"):
        seen = kpm.recent(conn, "industry_blogs")
        # A slug already stored is left as it is below, so it is not a new piece.
        slugs = [d["slug"] for d in docs]
        there = {
            s
            for (s,) in conn.execute(
                "SELECT slug FROM industry_blog_post WHERE slug = ANY(%s)", (slugs,)
            ).fetchall()
        }
        for d in docs:
            if d["slug"] in there:
                continue
            is_kp = kpm.names_product(" ".join(p.heading + " " + p.text for p in _kp_parts(d)))
            if why := kpm.window_problem(seen, is_kp, "industry_blogs"):
                refused.append({"slug": d["slug"], "reasons": [why]})
            seen.append(is_kp)
    if refused:
        return {"stored": [], "already": [], "refused": refused}
    stored, already = [], []
    from psycopg.types.json import Jsonb

    with conn.transaction():
        for d in docs:
            cur = conn.execute(
                # stored_at: this insert's own moment, so a batch has an order (the
                # Kite Pulse mix reads it); now() gives the whole batch one time.
                "INSERT INTO industry_blog_post (slug, domain, status, doc, writer, stored_at) "
                "VALUES (%s, %s, 'pending', %s, %s, clock_timestamp()) "
                "ON CONFLICT (slug) DO NOTHING",
                (d["slug"], d["domain"], Jsonb(d), writer),
            )
            (stored if cur.rowcount else already).append(d["slug"])
    return {"stored": stored, "already": already, "refused": []}


def card(doc: dict) -> dict:
    """What a landing page needs of a story: no body."""
    return {
        "slug": doc["slug"],
        "domain": doc["domain"],
        "position": doc["position"],
        "kind": doc["kind"],
        "hook": doc["hook"],
        "title": doc["title"],
        "accent": doc["accent"],
        "dek": doc["dek"],
        "read_minutes": doc["read_minutes"],
        "written_on": doc["written_on"],
        "cover": {"svg": doc["cover"]["svg"], "alt": doc["cover"]["alt"]},
        # The story ends on our product: its card says so (#752 review point 1).
        # Set by `_approved` from the full story, body included; never defaulted.
        "kite_pulse": doc["kite_pulse"],
        # No source count: the cards showed "From N posts" until 2026-12-04, when it
        # was taken off the public page (it described how a story was assembled,
        # not anything a reader could use). Each story lists its sources at the end.
    }


def _approved(conn, domain: str, slugs: list[str] | None = None) -> list[dict]:
    """One industry's approved stories, WITHOUT their bodies and contents (a card
    needs neither, and the body is most of a story's size), or only `slugs`."""
    # `kite_pulse` is read from the WHOLE story (the product is named only in its
    # closing section, inside the body the card leaves out), with the mix module's
    # own pattern.
    sql = (
        "SELECT (doc - 'body_html' - 'toc') "
        "|| jsonb_build_object('kite_pulse', doc::text ~* %s) FROM industry_blog_post "
        "WHERE status = 'approved' AND domain = %s"
    )
    args: tuple = (kpm.NAME_SQL, domain)
    if slugs is not None:
        sql += " AND slug = ANY(%s)"
        args = (kpm.NAME_SQL, domain, slugs)
    # The story's place in its industry's edition (`position`, set by whoever
    # wrote it): a landing page places the stories in this order, the first as
    # its lead. `stored_at` is the order they were stored in (until 2026-12-14 a
    # batch shared one), which is not the edition's order.
    rows = conn.execute(sql + " ORDER BY (doc->>'position')::int, stored_at, slug", args).fetchall()
    return [r[0] for r in rows]


def index(conn) -> dict:
    """Every industry in the contract's order, each with its approved stories'
    count. An industry with none says 0 - "no stories yet", never hidden."""
    counts = dict(
        conn.execute(
            "SELECT domain, count(*) FROM industry_blog_post "
            "WHERE status = 'approved' GROUP BY domain"
        ).fetchall()
    )
    return {
        "domains": [
            {"key": k, "name": d["name"], "kind": d["kind"], "stories": counts.get(k, 0)}
            for k, d in domains().items()
            if d["active"] or counts.get(k)
        ]
    }


def domain_view(conn, key: str) -> dict | None:
    """One industry's approved stories as cards. None for an unknown industry."""
    known = domains()
    if key not in known:
        return None
    return {
        "domain": {"key": key, "name": known[key]["name"], "kind": known[key]["kind"]},
        "posts": [card(d) for d in _approved(conn, key)],
    }


_REDDIT_ID = re.compile(r"/comments/([a-z0-9]+)/")
_REDDIT_FULL = re.compile(r"^https://www\.reddit\.com/r/(\w+)/comments/[a-z0-9]+/")


def _resolve_embeds(conn, embeds: list[dict]) -> list[dict]:
    """Each embed as the board's blog posts draw it (web/src/board/views.js
    embedBlock): a Reddit post gets its full address, community and title from
    the Industry AI post it came from, read now and never stored with the story.
    A post the database no longer holds keeps its short address and no title,
    and the page shows the fixed label "View this post on Reddit"."""
    if not any(e["platform"] == "reddit" for e in embeds):
        return embeds
    have_posts = conn.execute("SELECT to_regclass('iai_item') IS NOT NULL").fetchone()[0]
    out = []
    for e in embeds:
        m = _REDDIT_ID.search(e["url"]) if e["platform"] == "reddit" else None
        row = None
        if m and have_posts:
            row = conn.execute(
                "SELECT url, title FROM iai_item WHERE platform = 'reddit' AND url LIKE %s "
                "ORDER BY url LIMIT 1",
                (f"%/comments/{m.group(1)}/%",),
            ).fetchone()
        full = _REDDIT_FULL.match(row[0]) if row else None
        if full:
            out.append({**e, "url": row[0], "community": full.group(1), "title": row[1] or None})
        else:
            out.append(e)
    return out


def find(conn, key: str, slug: str, *, include_drafts: bool = False) -> dict | None:
    """One story with its "keep reading" cards. Approved only unless
    `include_drafts` (Admin's preview). None when there is no such story."""
    row = conn.execute(
        "SELECT doc, status FROM industry_blog_post WHERE slug = %s AND domain = %s", (slug, key)
    ).fetchone()
    if row is None or (row[1] != "approved" and not include_drafts):
        return None
    doc, status = row
    doc = {**doc, "embeds": _resolve_embeds(conn, doc["embeds"]),
           "kite_pulse": kpm.is_piece(doc)}
    shown = {d["slug"]: d for d in _approved(conn, key, list(doc["related"]))}
    related = [card(shown[s]) for s in doc["related"] if s in shown]
    known = domains()
    return {
        "post": doc,
        "status": status,
        "related": related,
        "domain": {"key": key, "name": known.get(key, {}).get("name", key)},
    }


def for_review(conn) -> dict:
    """Admin: every stored story with its state, by industry then stored order."""
    known = domains()
    rows = conn.execute(
        "SELECT slug, domain, status, doc->>'title', doc->>'kind', writer, stored_at, "
        "decided_by, decided_at, decision_note, doc::text ~* %s FROM industry_blog_post "
        "ORDER BY domain, (doc->>'position')::int, slug",
        (kpm.NAME_SQL,),
    ).fetchall()
    return {
        "posts": [
            {
                "slug": r[0],
                "domain": r[1],
                "domain_name": known.get(r[1], {}).get("name", r[1]),
                "status": r[2],
                "title": r[3],
                "kind": r[4],
                "writer": r[5],
                "stored": r[6].isoformat() if r[6] else None,
                "decided_by": r[7],
                "decided_at": r[8].isoformat() if r[8] else None,
                "decision_note": r[9],
                # Admin's list tags a story ending on our product, as the public cards do.
                "kite_pulse": r[10],
            }
            for r in rows
        ]
    }


#: A numbered reference as the stories write it: its platform's label, then its link
#: and the source's title. A reference without a label still counts, as "Unlabelled"
#: - the unknown stays visible rather than reading as a platform (rule 6, #723 review).
_REF_ITEM = re.compile(
    r'<li[^>]*>\s*(?:<span class="plat">([^<]*)</span>\s*)?<a href="([^"]+)"[^>]*>([^<]*)</a>'
)
_EMBED_LABEL = {"x": "X", "reddit": "Reddit"}


def _posts_used(doc: dict) -> list[dict]:
    """Every post a story embeds or cites, in the story's order: its platform, link,
    whether it was embedded or cited, and what it is - the story's own caption for an
    embed, the source's title for a reference."""
    used = [
        {"platform": _EMBED_LABEL.get(e["platform"], e["platform"]), "url": e["url"],
         "use": "embedded", "label": e.get("caption") or ""}
        for e in doc["embeds"]
    ]
    refs = _REFS.search(doc["body_html"])
    if refs:
        used += [
            {"platform": label.strip() or "Unlabelled", "url": url, "use": "cited",
             "label": html.unescape(title).strip()}
            for label, url, title in _REF_ITEM.findall(refs.group(1))
        ]
    return used


def stats(conn) -> dict:
    """For Admin -> AI in industries blogs (2026-12-04, Parvathi; the old AI in industries
    page's Blogs tab until 2026-12-15): per industry,
    how many stories are written and in which state, the formats used, and the posts
    the stories were written from. COUNTS ONLY (rule 3), plus the MAPPING of each story
    to its posts (`stories`, 2026-12-04, Parvathi) - links and the stories' own
    descriptions, never a post's text, and only on this signed-in page.

    Posts used are counted once per industry however many of its stories use them
    (`repeat_uses` counts the uses beyond each post's first), from the stories that are
    not rejected. A post is used by its link, so one post embedded in two
    industries' stories is counted in each. Each mapped post names the industry's
    OTHER not-rejected stories that also use it (`also_in`, their slugs). Every
    industry in the contract that is collecting is listed, with none yet as 0
    (rule 4), plus any other holding stories. A rejected story is listed in the
    mapping with its state, and counted nowhere else but `written` and `states`."""
    known = domains()
    rows = conn.execute(
        "SELECT domain, status, doc - 'cover' - 'toc', decided_at FROM industry_blog_post "
        "ORDER BY domain, (doc->>'position')::int, slug"
    ).fetchall()
    by: dict[str, dict] = {}
    for domain, status, doc, decided_at in rows:
        s = by.setdefault(domain, {
            "written": 0, "states": {k: 0 for k in STATES}, "formats": {}, "links": {},
            "uses": 0, "latest_written": None, "last_approved": None, "stories": [],
        })
        s["written"] += 1
        s["states"][status] = s["states"].get(status, 0) + 1
        if status == "approved" and decided_at:
            day = decided_at.date().isoformat()
            s["last_approved"] = max(filter(None, (s["last_approved"], day)))
        posts = _posts_used(doc)
        s["stories"].append({
            "slug": doc["slug"], "title": doc["title"], "kind": doc["kind"], "status": status,
            "written_on": doc["written_on"], "posts": posts,
        })
        if status == "rejected":
            continue
        s["formats"][doc["kind"]] = s["formats"].get(doc["kind"], 0) + 1
        s["latest_written"] = max(filter(None, (s["latest_written"], doc["written_on"])))
        for p in posts:
            s["uses"] += 1
            s["links"].setdefault(p["url"], {"platform": p["platform"], "stories": set()})
            s["links"][p["url"]]["stories"].add(doc["slug"])
    out = []
    keys = [k for k, d in known.items() if d["active"] or k in by] + sorted(set(by) - set(known))
    for key in keys:
        s = by.get(key)
        platforms: dict[str, int] = {}
        for link in (s["links"].values() if s else ()):
            platforms[link["platform"]] = platforms.get(link["platform"], 0) + 1
        def also_in(url: str, slug: str, s=s) -> list[str]:
            used_by = s["links"][url]["stories"] if url in s["links"] else set()
            return sorted(used_by - {slug})

        stories = [
            {**st, "posts": [{**p, "also_in": also_in(p["url"], st["slug"])} for p in st["posts"]]}
            for st in (s["stories"] if s else [])
        ]
        out.append({
            "key": key,
            "name": known.get(key, {}).get("name", key),
            "written": s["written"] if s else 0,
            "states": s["states"] if s else {k: 0 for k in STATES},
            "formats": s["formats"] if s else {},
            "posts_used": len(s["links"]) if s else 0,
            "repeat_uses": (s["uses"] - len(s["links"])) if s else 0,
            "platforms": dict(sorted(platforms.items(), key=lambda kv: (-kv[1], kv[0]))),
            "latest_written": s["latest_written"] if s else None,
            "last_approved": s["last_approved"] if s else None,
            "stories": stories,
        })
    return {"domains": out, "formats": list(FORMATS)}


WRITING_FILE = ROOT / "industry_blogs" / "WRITING.md"


def writing_guide() -> dict:
    """The writing standard, `industry_blogs/WRITING.md`, as the signed-in AI in
    industries Info view shows it (2026-12-04, Parvathi): its title, its opening and
    each `## ` section as written. Read from the file on every call, so the page shows
    the rules as they stand and never a copy of them. No database read."""
    text = WRITING_FILE.read_text(encoding="utf-8")
    lines = text.splitlines()
    title = lines[0][2:].strip() if lines and lines[0].startswith("# ") else ""
    intro: list[str] = []
    sections: list[dict] = []
    fenced = False
    for line in lines[1:]:
        if line.startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("## "):
            sections.append({"title": line[3:].strip(), "body": []})
        elif sections:
            sections[-1]["body"].append(line)
        else:
            intro.append(line)
    return {
        "path": "industry_blogs/WRITING.md",
        "title": title,
        "intro": "\n".join(intro).strip(),
        "sections": [{"title": x["title"], "body": "\n".join(x["body"]).strip()} for x in sections],
    }


def decide(conn, slug: str, decision: str, *, by: str, note: str | None = None) -> dict:
    """Approve, reject or move back one story. Who decided is required.

    MOVING BACK KEEPS THE RECORD (#705 review): a story that was shown and then
    pulled must still say who approved it. The table holds `decided_at` only for
    a decided story (its CHECK), so the earlier decision - its state, who, when
    and why - is written into `decision_note` beside who moved it back, and
    `decided_by` keeps the person who last decided. A waiting story cannot be
    moved back: there is nothing to undo."""
    if decision not in DECISIONS:
        raise DecisionRefused(f"decision must be one of {sorted(DECISIONS)}")
    if not by or not by.strip():
        raise DecisionRefused("who decided is required")
    by = by.strip()
    status = DECISIONS[decision]
    row = conn.execute(
        "SELECT status, decided_by, decided_at, decision_note FROM industry_blog_post "
        "WHERE slug = %s FOR UPDATE",
        (slug,),
    ).fetchone()
    if row is None:
        raise DecisionRefused(f"no stored story `{slug}`")
    if status == "pending":
        was, was_by, was_at, was_note = row
        if was == "pending":
            raise DecisionRefused(f"`{slug}` is already waiting")
        when = was_at.date().isoformat() if was_at else "an unrecorded date"
        record = f"Was {was} by {was_by} on {when}" + (f" ({was_note})" if was_note else "")
        record += f"; moved back by {by}" + (f": {note}" if note else "") + "."
        conn.execute(
            "UPDATE industry_blog_post SET status = 'pending', decided_at = NULL, "
            "decision_note = %s WHERE slug = %s",
            (record, slug),
        )
    else:
        conn.execute(
            "UPDATE industry_blog_post SET status = %s, decided_by = %s, decided_at = now(), "
            "decision_note = %s WHERE slug = %s",
            (status, by, note or None, slug),
        )
    return {"slug": slug, "status": status}
