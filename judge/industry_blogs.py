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

import re
from pathlib import Path

import yaml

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
#: Markup a stored story may never carry: anything that runs, loads a frame or
#: submits. The page puts the body in through innerHTML, where a <script> would
#: not run anyway, but an event handler or a javascript: link would.
_UNSAFE = re.compile(
    r"<\s*/?\s*(script|iframe|object|embed|style|link|meta|form|input|textarea|base|foreignobject)\b"
    r"|\son[a-z]+\s*="
    r"|javascript\s*:"
    r"|\bsrcdoc\s*=",
    re.IGNORECASE,
)
_X_URL = re.compile(r"^https://x\.com/[A-Za-z0-9_]+/status/\d+$")
_REDDIT_URL = re.compile(r"^https://www\.reddit\.com/r/\w+/comments/\w+/[^\s\"<>]*$")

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
    for where, text in (("body_html", doc["body_html"]), ("cover.svg", cover.get("svg") or "")):
        if m := _UNSAFE.search(text):
            bad.append(f"{where} carries markup a page must not run: {m.group(0)!r}")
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
            bad.append(f"embeds[{i}] must be an x.com status or a reddit.com post")
            continue
        if url not in doc["body_html"]:
            bad.append(f"embeds[{i}] is not in the body")
    # X and Reddit appear only as their platforms' embeds: the body may not hold
    # one outside an embed block (blog_rules.yaml reddit-x-embedded).
    embedded = len(re.findall(r'class="(?:twitter-tweet|reddit-embed-bq)"', doc["body_html"]))
    if embedded != len(doc["embeds"]):
        bad.append(
            f"the body holds {embedded} embed blocks but `embeds` lists {len(doc['embeds'])}"
        )
    if not all(isinstance(s, str) and _SLUG.match(s) for s in doc["related"]):
        bad.append("related must be story slugs")
    if bad:
        raise StoryRefused(slug, bad)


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
    if refused:
        return {"stored": [], "already": [], "refused": refused}
    stored, already = [], []
    from psycopg.types.json import Jsonb

    with conn.transaction():
        for d in docs:
            cur = conn.execute(
                "INSERT INTO industry_blog_post (slug, domain, status, doc, writer) "
                "VALUES (%s, %s, 'pending', %s, %s) ON CONFLICT (slug) DO NOTHING",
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
        # How many sources the story was written from: its numbered references
        # and the posts it embeds. Counted from the stored story, never typed.
        "sources": doc["references"] + len(doc["embeds"]),
    }


def _approved(conn, domain: str, slugs: list[str] | None = None) -> list[dict]:
    """One industry's approved stories, WITHOUT their bodies and contents (a card
    needs neither, and the body is most of a story's size), or only `slugs`."""
    sql = (
        "SELECT doc - 'body_html' - 'toc' FROM industry_blog_post "
        "WHERE status = 'approved' AND domain = %s"
    )
    args: tuple = (domain,)
    if slugs is not None:
        sql += " AND slug = ANY(%s)"
        args = (domain, slugs)
    # The story's place in its industry's edition (`position`, set by whoever
    # wrote it): a landing page places the stories in this order, the first as
    # its lead. Stories stored in one batch share `stored_at`, so it cannot order them.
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


def find(conn, key: str, slug: str, *, include_drafts: bool = False) -> dict | None:
    """One story with its "keep reading" cards. Approved only unless
    `include_drafts` (Admin's preview). None when there is no such story."""
    row = conn.execute(
        "SELECT doc, status FROM industry_blog_post WHERE slug = %s AND domain = %s", (slug, key)
    ).fetchone()
    if row is None or (row[1] != "approved" and not include_drafts):
        return None
    doc, status = row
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
        "decided_by, decided_at, decision_note FROM industry_blog_post "
        "ORDER BY domain, (doc->>'position')::int, slug"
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
            }
            for r in rows
        ]
    }


def decide(conn, slug: str, decision: str, *, by: str, note: str | None = None) -> dict:
    """Approve, reject or move back one story. Who decided is required."""
    if decision not in DECISIONS:
        raise DecisionRefused(f"decision must be one of {sorted(DECISIONS)}")
    if not by or not by.strip():
        raise DecisionRefused("who decided is required")
    status = DECISIONS[decision]
    decided = status != "pending"
    cur = conn.execute(
        "UPDATE industry_blog_post SET status = %s, decided_by = %s, decided_at = "
        "CASE WHEN %s THEN now() END, decision_note = %s WHERE slug = %s",
        (
            status,
            by.strip() if decided else None,
            decided,
            (note or None) if decided else None,
            slug,
        ),
    )
    if not cur.rowcount:
        raise DecisionRefused(f"no stored story `{slug}`")
    return {"slug": slug, "status": status}
