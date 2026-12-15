"""Blog posts in the shared database: pending, approved, or rejected.

Migration `20261006T1500_blog_post_store.sql` says why posts moved here from
files, and why a rejected post is kept. In short:

  pending    stored, awaiting review in Admin -> Blogs; never on the Blogs page
  approved   on the Blogs page
  rejected   never on the Blogs page, CONTENT KEPT with its reason in
             `blog_post_review` - so a later change can show the generator what
             was rejected and why. Its `plan_key` already stops the planner
             writing the same (format, subject) again.

WHO PUTS POSTS HERE. The generator still writes draft FILES on the machine that
runs it (it calls a paid model and is local only). `store_drafts` copies drafts
into this table: automatically for a run started from Admin -> Blogs
(`judge/blog_runs._finish`), and from the "store this machine's drafts" action
for anything else - the drafts that predate this table, or a run started from a
terminal.

STORING NEVER OVERWRITES A REVIEWED POST. An approved or rejected slug is left
exactly as it is, whatever the file now says. A PENDING slug is replaced when the
incoming draft is NEWER - both `generated_at` dates known, the incoming one
later - because nobody has reviewed the old text yet and the rewrite is what they
should see. Found 2026-10-14: 15 posts were regenerated under the same slugs and
Admin -> Blogs kept showing the old drafts, because storing skipped every slug it
already had. A draft with no date, or an older or equal one, never replaces
anything: an unknown date is not "newer" (rule 6).

FAILS CLOSED. Every reader raises `StoreUnreadable` when the table cannot be
read, and the routes turn that into "no posts, and here is why" - never into
"show the files instead". A Blogs page that cannot tell what was approved shows
nothing, rather than everything (CLAUDE.md rule 12; #508 review).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from judge import blog_posts

STATES = ("pending", "approved", "rejected")
DECISIONS = ("approved", "rejected", "reopened")

#: What each decision does to a post in each state. Absent = refused: the
#: decision would change nothing ("approve" an approved post, "move back" a
#: pending one), and a no-op row would read as a decision somebody made.
_TRANSITIONS = {
    ("pending", "approved"): "approved",
    ("pending", "rejected"): "rejected",
    ("approved", "rejected"): "rejected",
    ("approved", "reopened"): "pending",
    ("rejected", "reopened"): "pending",
}
_REFUSAL = {
    "rejected": "this post is already rejected; move it back to drafts first",
    "pending": "this post is already awaiting review",
    "approved": "this post is already approved",
}


class StoreUnreadable(Exception):
    """The `blog_post` table could not be read. Carries a reader-facing reason."""


class DecisionRefused(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


def _read(conn, sql: str, params: tuple = ()) -> list[tuple]:
    try:
        return conn.execute(sql, params).fetchall()
    except psycopg.errors.UndefinedTable as e:
        raise StoreUnreadable(
            "this database has no blog_post table yet - run the pending migration "
            "(20261006T1500_blog_post_store.sql) with `python -m collect.cli db migrate`"
        ) from e
    except psycopg.Error as e:
        raise StoreUnreadable(f"the blog store could not be read ({type(e).__name__})") from e


def _when(ts: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _order(docs: list[dict]) -> list[dict]:
    # The order blog_posts.load() always used: the featured post first, then by title.
    return sorted(docs, key=lambda p: (not p.get("feat"), str(p.get("title", ""))))


# ── storing ─────────────────────────────────────────────────────────────────

def store_drafts(conn, posts: list[dict], run_id: str | None = None) -> dict[str, list]:
    """Store drafts as `pending`. Returns what was stored, what REPLACED an
    older pending draft of the same slug, what was already here (left
    untouched: reviewed, or not newer), and what was refused and why."""
    stored, replaced, already, refused = [], [], [], []
    for doc in posts:
        slug = doc.get("slug") if isinstance(doc, dict) else None
        why = blog_posts._problem(doc)
        if why or not slug:
            refused.append({"slug": slug, "why": why or "no slug"})
            continue
        prov = doc.get("provenance") or {}
        # `xmax = 0` is true for a row this statement INSERTED and false for one
        # it UPDATED - the standard Postgres way to tell the two apart.
        row = conn.execute(
            "INSERT INTO blog_post (slug, state, doc, plan_key, run_id, generated_at, stored_at) "
            # clock_timestamp: each row's own moment, so posts stored in one
            # transaction keep an order (judge/kite_pulse_mix.py reads it).
            "VALUES (%s, 'pending', %s, %s, %s, %s, clock_timestamp()) "
            "ON CONFLICT (slug) DO UPDATE SET doc = EXCLUDED.doc, plan_key = EXCLUDED.plan_key, "
            "run_id = EXCLUDED.run_id, generated_at = EXCLUDED.generated_at, "
            "stored_at = clock_timestamp() "
            "WHERE blog_post.state = 'pending' AND blog_post.generated_at IS NOT NULL "
            "AND EXCLUDED.generated_at IS NOT NULL "
            "AND EXCLUDED.generated_at > blog_post.generated_at "
            "RETURNING (xmax = 0) AS inserted",
            (slug, Jsonb(doc), prov.get("plan_key"), run_id, _when(prov.get("generated_at"))),
        ).fetchone()
        if row is None:
            already.append(slug)
        else:
            (stored if row[0] else replaced).append(slug)
    return {"stored": stored, "replaced": replaced, "already": already, "refused": refused}


# ── reading ─────────────────────────────────────────────────────────────────

def published(conn) -> list[dict]:
    """The approved posts, as the Blogs page renders them.

    `published_at` is when the post was APPROVED - the latest `approved`
    decision in `blog_post_review` - and it is what a post's Article markup
    gives as `datePublished` (SEO item 11, web/src/seo/structured.js). Not the
    generation date: a draft written on the 1st and approved on the 7th was
    published on the 7th. None when no approval is recorded, never a
    substitute date (rule 6).
    """
    rows = _read(
        conn,
        "SELECT p.doc, a.decided_at FROM blog_post p "
        "LEFT JOIN LATERAL (SELECT decided_at FROM blog_post_review "
        "                   WHERE slug = p.slug AND decision = 'approved' "
        "                   ORDER BY decided_at DESC LIMIT 1) a ON true "
        "WHERE p.state = 'approved'",
    )
    from judge import kite_pulse_mix as kpm
    from judge.publication import public_post

    # `kite_pulse`: the post ends on our product, so every card and its page say so
    # before it is read (#752 review point 1). The window's own test, on the doc.
    return _order([public_post({**doc, "published_at": at.isoformat() if at else None,
                                "kite_pulse": kpm.is_piece(doc)})
                   for doc, at in rows])


def approved_plan(conn, slug: str) -> tuple[str | None, str] | None:
    """(plan_key, title) of one APPROVED post, or None when no approved post
    has this slug. For a page part that depends on what the post is about
    (judge/migrations.py `guide`)."""
    rows = _read(conn, "SELECT plan_key, doc->>'title' FROM blog_post "
                       "WHERE slug = %s AND state = 'approved'", (slug,))
    return (rows[0][0], rows[0][1] or "") if rows else None


def for_review(conn) -> list[dict]:
    """Every stored post, whatever its state, for Admin -> Blogs and its preview:
    the post itself plus its `review` state and the latest decision's reason."""
    rows = _read(
        conn,
        "SELECT p.doc, p.state, p.run_id, p.stored_at, r.reason, r.decided_at "
        "FROM blog_post p "
        "LEFT JOIN LATERAL (SELECT reason, decided_at FROM blog_post_review "
        "                   WHERE slug = p.slug ORDER BY decided_at DESC LIMIT 1) r ON true",
    )
    from judge import kite_pulse_mix as kpm
    from judge.publication import with_credits

    return _order([with_credits(
        {**doc, "kite_pulse": kpm.is_piece(doc),
         "review": state, "run_id": run_id, "stored_at": stored_at.isoformat(),
         "review_reason": reason, "decided_at": decided_at.isoformat() if decided_at else None})
        for doc, state, run_id, stored_at, reason, decided_at in rows])


def stored_slugs(conn) -> set[str]:
    return {r[0] for r in _read(conn, "SELECT slug FROM blog_post")}


def planned_keys(conn) -> set[str]:
    """Every (format, subject) key a stored post was written for - rejected ones
    included, so a rejected post is never written (and paid for) again."""
    return {r[0] for r in _read(conn, "SELECT plan_key FROM blog_post WHERE plan_key IS NOT NULL")}


# ── deciding ────────────────────────────────────────────────────────────────

def decide(conn, slug: str, decision: str, reason: str | None) -> dict:
    """Approve, reject or move back one post. The state change and its
    `blog_post_review` row are one transaction (the route's connection).
    Nothing is deleted: rejecting only takes the post off the Blogs page."""
    if decision not in DECISIONS:
        raise DecisionRefused(422, f"decision must be one of {list(DECISIONS)}")
    row = _read(conn, "SELECT state, run_id FROM blog_post WHERE slug = %s FOR UPDATE", (slug,))
    if not row:
        raise DecisionRefused(404, "no stored post has this slug; store the draft first")
    state, run_id = row[0]
    new = _TRANSITIONS.get((state, decision))
    if new is None:
        raise DecisionRefused(409, _REFUSAL[state])
    conn.execute("UPDATE blog_post SET state = %s WHERE slug = %s", (new, slug))
    rid = f"bpr_{uuid.uuid4().hex[:16]}"
    # STRICTLY AFTER the slug's previous decision: two clicks inside one
    # coarse clock tick (Windows) must not tie, or "the latest decision" is
    # whichever row the index returns first.
    conn.execute(
        "INSERT INTO blog_post_review (id, slug, run_id, decision, reason, decided_at) "
        "VALUES (%s, %s, %s, %s, %s, GREATEST(clock_timestamp(), "
        "(SELECT max(decided_at) FROM blog_post_review WHERE slug = %s) "
        "+ interval '1 microsecond'))",
        (rid, slug, run_id, decision, (reason or "").strip() or None, slug),
    )
    return {"id": rid, "slug": slug, "run_id": run_id, "decision": decision, "state": new}
