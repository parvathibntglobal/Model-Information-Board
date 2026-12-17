"""The News edition: the editor-in-chief's proposals for /ai-news, checked by
code, approved by a person (2026-11-30, anooj; feat/data-representation).

AN LLM MAY PROPOSE, IT MAY NEVER DECIDE (rule 2). Claude Code, run by hand once
a day, reads the day's material (`export_pack`) and writes an edition:

    {"order": [story keys, lead first],
     "paragraphs": {story key: text},
     "merges": {story key: [story keys folded into it]},
     "splits": {story key: [headline ids taken out of it, never the lead]},
     "attach": {story key: [post ids]}, "detach": {story key: [post ids]},
     "debates": [{"label": text, "for": ref, "against": ref}]}

where a ref is "feed:<model id>:<report id>" (an evidence-feed report) or
"post:<iai_item id>" (a community post). `check` turns it into ITEMS, each with
its own verdict and the public form it would take; `store` keeps it as a
proposed edition; a person approves it in Admin, striking any item
(`approve`); `latest_approved` serves only the approved, unstruck items that
passed. A refused or struck item leaves the page's code-built view in place.

WHAT CODE CHECKS (judge/feed/checks.py `paraphrase_problem`, the feed's own):
a paragraph or a label copies no run longer than `max_copied_words` from its
sources, carries no number the sources do not, no URL, domain or handle, and
stays under its length; every story key, post id and report id must be in the
pack the edition was written from; a post is shown only as the public pages may
show it (news_stories.pointer: Reddit and X as embeds by id, no text); two feed
reports in a pair must take opposite sides as the extractor labelled them.
NOT CHECKED: whether a paragraph is faithful beyond numbers and copying, and
whether two community posts really disagree - the approver reads those, and
the Admin view says so beside each item.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from judge import news, news_stories

PIPELINE_VERSION = "edition-1"


class EditionError(ValueError):
    """An edition that cannot be stored or approved as asked."""


def rules(contract: dict[str, Any] | None = None) -> dict[str, int]:
    """contract/news_sources.yaml `edition`, validated (rule 12: none defaulted)."""
    raw = (contract if contract is not None else news._contract()).get("edition")
    if not isinstance(raw, dict):
        raise ValueError("contract/news_sources.yaml: no `edition` block")
    keys = (
        "window_days",
        "carry_days",
        "paragraph_max_chars",
        "max_copied_words",
        "label_max_chars",
        "max_debates",
    )
    for k in keys:
        if not isinstance(raw.get(k), int) or raw[k] <= 0:
            raise ValueError(f"contract/news_sources.yaml: edition.{k} must be a positive integer")
    return {k: raw[k] for k in keys}


# ── the material ─────────────────────────────────────────────────────────────


def export_pack(
    conn, *, now: datetime | None = None, feed_per_side: int = 4, days: int | None = None
) -> dict[str, Any]:
    """Everything the editor may use, by id: the window's stories with their
    headlines and briefs, the community posts each could attach (WITH TEXT -
    restricted data: the caller writes this to a local file, never a commit or
    a public read), and evidence-feed reports for the models in play.
    `feed_per_side` bounds the reports read per model and side. `days`
    overrides the contract's window for a one-off backfill (the first edition,
    or after a missed day); the pack records the window it was cut from."""
    from judge.config import evidence_feed_settings
    from judge.feed import items as feed_items

    r = rules()
    now = now or datetime.now(UTC)
    window = days or r["window_days"]
    view = news_stories.stories_view(conn, days=window, now=now, keep_candidates=True)
    stories = []
    models: dict[str, str] = {}
    for st in view["stories"]:
        for m in st["models"]:
            models[m["id"]] = m["name"]
        stories.append(
            {
                "key": st["key"],
                "title": st["title"],
                "sources": st["sources"],
                "first_at": st["first_at"],
                "coverage": st["coverage"],
                "headlines": st["_headline_text"],
                "models": st["models"],
                "engineers": st["engineers"],
                "shown_posts": [
                    p.get("post_id") or p.get("status_id") or p.get("url")
                    for p in st["community"]["shown"]
                ],
                "candidates": st["_candidates"],
            }
        )
    for m in view["split"]:
        models[m["id"]] = m["name"]
    cfg = evidence_feed_settings()
    pool = []
    for cid, name in models.items():
        for side in ("positive", "negative"):
            try:
                got = feed_items.feed(
                    conn,
                    cid,
                    polarity=side,
                    page=1,
                    per_page=cfg["page"]["per_page"],
                    prompt_version=cfg["paraphrase"]["prompt_version"],
                )
            except (feed_items.UnknownModel, feed_items.NotSeated, ValueError):
                continue
            kept = [
                it
                for it in got["items"]
                if it["paraphrase"] and it["source"].get("kind") in ("embed", "link")
            ]
            for it in kept[:feed_per_side]:
                pool.append(
                    {
                        "ref": f"feed:{cid}:{it['id']}",
                        "model": cid,
                        "model_name": name,
                        "polarity": side,
                        "paraphrase": it["paraphrase"],
                        "source": it["source"],
                        "posted_at": it["posted_at"],
                    }
                )
    return {
        "made_at": now.isoformat(),
        "pipeline_version": PIPELINE_VERSION,
        "window_from": (now - timedelta(days=window)).isoformat(),
        "window_to": now.isoformat(),
        "rules": r,
        "stories": stories,
        "debate_pool": pool,
        "split": [
            {"id": m["id"], "name": m["name"], "reports": m["reports"]} for m in view["split"]
        ],
    }


# ── the checks ───────────────────────────────────────────────────────────────


def _item(
    item_id: str,
    kind: str,
    problems: list[str],
    public: Any,
    note: str | None = None,
    story: str | None = None,
) -> dict[str, Any]:
    return {
        "id": item_id,
        "kind": kind,
        "story": story,
        "ok": not problems,
        "problems": problems,
        "public": public if not problems else None,
        "reviewer_note": note,
    }


def check(edition: dict[str, Any], pack: dict[str, Any]) -> list[dict[str, Any]]:
    """Every item of `edition` with its verdict. Nothing is corrected: a
    failing item is refused with its reasons, never rewritten (rule 12)."""
    from judge.feed.checks import paraphrase_problem

    r = pack["rules"]
    by_key = {s["key"]: s for s in pack["stories"]}
    pool = {p["ref"]: p for p in pack["debate_pool"]}
    posts = {c["id"]: c for s in pack["stories"] for c in s["candidates"]}
    items: list[dict[str, Any]] = []

    order = edition.get("order") or []
    missing = [k for k in order if k not in by_key]
    dupes = sorted({k for k in order if order.count(k) > 1})
    items.append(
        _item(
            "order",
            "order",
            ([f"not in the pack: {missing}"] if missing else [])
            + ([f"listed twice: {dupes}"] if dupes else [])
            + ([] if order else ["empty"]),
            {"order": order},
        )
    )

    merged_into: dict[str, list[str]] = {}
    for key, folded in (edition.get("merges") or {}).items():
        problems = []
        if key not in by_key:
            problems.append(f"no story {key!r} in the pack")
        bad = [k for k in folded if k not in by_key or k == key]
        if bad:
            problems.append(f"cannot fold in {bad}")
        items.append(
            _item(
                f"merge:{key}",
                "merge",
                problems,
                {"into": key, "keys": folded},
                note="Code checks the keys exist; whether they are one event is yours to judge.",
                story=key,
            )
        )
        if not problems:
            merged_into[key] = list(folded)

    # A SPLIT takes headlines code grouped wrongly out of a story (Parvathi,
    # #701 review: a SpaceX/FCC headline sat in the Character.AI story with no
    # way to fix it on the page). Each named headline must be in that story,
    # and the lead never moves: the story's key, title and picture are its own.
    for key, ids in (edition.get("splits") or {}).items():
        story = by_key.get(key)
        problems = [] if story else [f"no story {key!r} in the pack"]
        if story:
            heads = [h["id"] for h in story["headlines"]]
            stray = [i for i in ids if i not in heads]
            if stray:
                problems.append(f"not headlines of this story: {stray}")
            if heads and heads[0] in ids:
                problems.append("the lead headline cannot be split out; it is the story")
            if not ids:
                problems.append("names no headline")
        titles = {h["id"]: h["title"] for h in (story or {}).get("headlines", [])}
        items.append(
            _item(
                f"split:{key}",
                "split",
                problems,
                {"headlines": list(ids), "titles": [titles.get(i) for i in ids]},
                note="Code checks the headlines are this story's; whether they belong to "
                "another event is yours to judge.",
                story=key,
            )
        )

    for key, text in (edition.get("paragraphs") or {}).items():
        story = by_key.get(key)
        if story is None:
            items.append(
                _item(
                    f"paragraph:{key}",
                    "paragraph",
                    [f"no story {key!r} in the pack"],
                    None,
                    story=key,
                )
            )
            continue
        heads = [h for k in [key, *merged_into.get(key, [])] for h in by_key[k]["headlines"]]
        excerpts = [t for h in heads for t in (h["title"], h["summary"] or "") if t]
        label = " ".join(m["name"] for m in story["models"])
        why = paraphrase_problem(
            text,
            excerpts,
            label,
            max_chars=r["paragraph_max_chars"],
            max_copied_words=r["max_copied_words"],
        )
        items.append(
            _item(
                f"paragraph:{key}",
                "paragraph",
                [why] if why else [],
                {"text": text.strip(), "from": len(heads)},
                note="Code checks numbers and copying; read it for faithfulness.",
                story=key,
            )
        )

    for verb in ("attach", "detach"):
        for key, ids in (edition.get(verb) or {}).items():
            story = by_key.get(key)
            problems = [] if story else [f"no story {key!r} in the pack"]
            public = []
            for pid in ids:
                c = posts.get(pid)
                if not c or (story and c not in story["candidates"]):
                    problems.append(f"post {pid!r} was not among this story's candidates")
                elif c["public"] is None:
                    problems.append(f"post {pid!r} cannot be shown on a public page")
                else:
                    public.append(c["public"] | {"at": c["at"]})
            items.append(
                _item(
                    f"{verb}:{key}",
                    verb,
                    problems,
                    public,
                    note=(
                        "Code checks the posts were candidates; whether each is about "
                        "the story is yours to judge."
                    ),
                    story=key,
                )
            )

    debates = edition.get("debates") or []
    for n, d in enumerate(debates, 1):
        problems = []
        if n > r["max_debates"]:
            problems.append(f"more than {r['max_debates']} pairs")
        sides, texts, pols = [], [], []
        for side in ("for", "against"):
            ref = d.get(side) or ""
            if ref.startswith("feed:") and ref in pool:
                p = pool[ref]
                sides.append(
                    {
                        "kind": "feed",
                        "model": p["model"],
                        "model_name": p["model_name"],
                        "polarity": p["polarity"],
                        "paraphrase": p["paraphrase"],
                        "source": p["source"],
                        "posted_at": p["posted_at"],
                    }
                )
                texts.append(p["paraphrase"])
                pols.append(p["polarity"])
            elif ref.startswith("post:") and ref[5:] in posts and posts[ref[5:]]["public"]:
                c = posts[ref[5:]]
                sides.append({"kind": "post", "pointer": c["public"], "at": c["at"]})
                texts.append(c["text"])
                pols.append(None)
            else:
                problems.append(f"{side}: {ref!r} is not in the pack, or cannot be shown publicly")
        if len(pols) == 2 and None not in pols and pols[0] == pols[1]:
            problems.append("both reports take the same side")
        label = (d.get("label") or "").strip()
        why = (
            paraphrase_problem(
                label,
                texts,
                "",
                max_chars=r["label_max_chars"],
                max_copied_words=r["max_copied_words"],
            )
            if label
            else "no label"
        )
        if why:
            problems.append(f"label: {why}")
        posts_in = None in pols
        items.append(
            _item(
                f"debate:{n}",
                "debate",
                problems,
                {"label": label, "sides": sides},
                note=(
                    "A community post has no side code can read: check the two really disagree."
                    if posts_in
                    else "Code checks the two reports take opposite sides."
                ),
            )
        )
    # The approver reads each item against its story: carry the lead headline
    # so Admin needs no second fetch, and a story gone from the board by review
    # time still says what it was.
    for i in items:
        s = by_key.get(i["story"] or "")
        i["story_title"] = s["headlines"][0]["title"] if s and s["headlines"] else None
    return items


# ── storing and approving ────────────────────────────────────────────────────

_INSERT = """
INSERT INTO news_edition (id, edition_date, writer, window_from, window_to, status, edition, items,
                          pipeline_version)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""
_FOR_REVIEW = """
SELECT id, edition_date, created_at, writer, window_from, window_to, status, edition, items, struck,
       approved_by, approved_at, pipeline_version
FROM news_edition ORDER BY edition_date DESC, created_at DESC LIMIT %s
"""
_APPROVED_SINCE = """
SELECT id, edition_date, created_at, writer, window_from, window_to, status, edition, items, struck,
       approved_by, approved_at, pipeline_version
FROM news_edition WHERE status = 'approved' AND edition_date >= %s
ORDER BY edition_date DESC, created_at DESC
"""
_COLUMNS = (
    "id",
    "edition_date",
    "created_at",
    "writer",
    "window_from",
    "window_to",
    "status",
    "edition",
    "items",
    "struck",
    "approved_by",
    "approved_at",
    "pipeline_version",
)


def _row(r) -> dict[str, Any]:
    out = dict(zip(_COLUMNS, r, strict=True))
    for k in ("edition_date", "created_at", "window_from", "window_to", "approved_at"):
        out[k] = out[k].isoformat() if out[k] else None
    return out


def store(
    conn, edition: dict[str, Any], pack: dict[str, Any], *, writer: str, now: datetime | None = None
) -> dict[str, Any]:
    """Check and keep an edition as `proposed` - or `refused` when no item
    passed. Returns the stored row."""
    now = now or datetime.now(UTC)
    items = check(edition, pack)
    status = "proposed" if any(i["ok"] for i in items) else "refused"
    digest = hashlib.sha256(json.dumps(edition, sort_keys=True).encode()).hexdigest()[:8]
    edition_id = f"ed-{now:%Y%m%d-%H%M}-{digest}"
    conn.execute(
        _INSERT,
        (
            edition_id,
            now.date(),
            writer,
            pack["window_from"],
            pack["window_to"],
            status,
            json.dumps(edition),
            json.dumps(items),
            PIPELINE_VERSION,
        ),
    )
    return _row(
        conn.execute(
            _FOR_REVIEW.replace("ORDER BY", "WHERE id = %s ORDER BY"), (edition_id, 1)
        ).fetchone()
    )


def for_review(conn, *, limit: int = 5) -> dict[str, Any]:
    """The newest editions, every item with its verdict - for Admin."""
    return {"editions": [_row(r) for r in conn.execute(_FOR_REVIEW, (limit,)).fetchall()]}


def approve(
    conn, edition_id: str, *, struck: list[str], by: str, now: datetime | None = None
) -> dict[str, Any]:
    """Approve a proposed edition, striking any items. Only `proposed` can be
    approved; a struck id must be one of its items; who approved is required."""
    if not (by or "").strip():
        raise EditionError("say who is approving")
    row = conn.execute(
        _FOR_REVIEW.replace("ORDER BY", "WHERE id = %s ORDER BY"), (edition_id, 1)
    ).fetchone()
    if row is None:
        raise EditionError(f"no edition {edition_id!r}")
    got = _row(row)
    if got["status"] != "proposed":
        raise EditionError(f"edition {edition_id!r} is {got['status']}, not proposed")
    ids = {i["id"] for i in got["items"]}
    stray = sorted(set(struck) - ids)
    if stray:
        raise EditionError(f"not items of this edition: {stray}")
    conn.execute(
        "UPDATE news_edition SET status = 'approved', struck = %s, approved_by = %s, "
        "approved_at = %s WHERE id = %s",
        (sorted(set(struck)), by.strip(), now or datetime.now(UTC), edition_id),
    )
    return _row(
        conn.execute(
            _FOR_REVIEW.replace("ORDER BY", "WHERE id = %s ORDER BY"), (edition_id, 1)
        ).fetchone()
    )


def latest_approved(conn, *, now: datetime | None = None) -> dict[str, Any]:
    """What the public page may use: approved items that passed and were not
    struck, in their public forms only. None when no edition is approved - the
    page then shows its code-built view, and says so.

    THE ORDER AND THE PAIRS ARE THE NEWEST EDITION'S; A STORY'S PARAGRAPH AND
    POSTS CARRY FORWARD. An edition covers `window_days`, the page shows up to
    30 days, so a story paragraphed yesterday keeps its paragraph today: each
    story takes its paragraph, merge and posts from the newest approved edition
    within `carry_days` that has one. An order or a pair is a judgement about
    one day's news and is never carried.

    AND IT ENDS WITH ITS DAYS (#785, Option A, decided by Parvathi on #794,
    2026-12-17). The newest edition's order and pairs are used only while its
    date is no more than `window_days` old - the days the edition was made
    from. Past that, `order_live` is false, no order or pair is sent, and the
    page returns to code's order and says so. Without this, an edition with no
    newer one kept its order on the page for all of `carry_days` (16 days on
    16 Dec, still labelled as the editor's order)."""
    r = rules()
    now = now or datetime.now(UTC)
    since = (now - timedelta(days=r["carry_days"])).date()
    rows = [_row(x) for x in conn.execute(_APPROVED_SINCE, (since,)).fetchall()]
    if not rows:
        return {"edition": None}
    age_days = (now.date() - datetime.fromisoformat(rows[0]["edition_date"]).date()).days
    order_live = age_days <= r["window_days"]
    out: dict[str, Any] = {
        "order": None,
        "paragraphs": {},
        "merges": {},
        "splits": {},
        "attach": {},
        "detach": {},
        "debates": [],
    }
    used, editions = 0, set()
    for n, got in enumerate(rows):
        struck = set(got["struck"] or [])
        for i in got["items"]:
            if not i["ok"] or i["id"] in struck:
                continue
            k = i["kind"]
            if k in ("order", "debate"):
                if n or not order_live:
                    continue  # never carried, and over once its days are over
                if k == "order":
                    out["order"] = i["public"]["order"]
                else:
                    out["debates"].append(i["public"])
            else:
                slot = {"paragraph": "paragraphs", "merge": "merges", "split": "splits"}.get(k, k)
                if i["story"] in out[slot]:
                    continue  # a newer edition already decided this story
                out[slot][i["story"]] = (
                    i["public"]["keys"]
                    if k == "merge"
                    else i["public"]["headlines"]
                    if k == "split"
                    else i["public"]
                )
            used += 1
            editions.add(got["id"])
    newest = rows[0]
    return {
        "edition": {
            "id": newest["id"],
            "edition_date": newest["edition_date"],
            "writer": newest["writer"],
            "approved_at": newest["approved_at"],
            "window_from": newest["window_from"],
            "window_to": newest["window_to"],
            "items_in_use": used,
            "editions_in_use": len(editions),
            "carry_days": r["carry_days"],
            # Read by web/src/routes/NewsHub.jsx (the page's sentence).
            "order_live": order_live,
            "window_days": r["window_days"],
            **out,
        }
    }
