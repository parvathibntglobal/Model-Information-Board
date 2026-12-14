"""Topic articles from the browser feeds (LANE RULE, anooj 2026-12-14; OURS).

"Just like we are making articles for a single youtube video, we have to make
article combining topics from the other 5 platforms." Decided the same day:
SELECTED posts from the last 7 days; a topic needs 3+ posts from 2+ platforms;
X, Reddit, Substack, daily.dev and GitHub only (YouTube keeps its per-video
articles); shaped like the video articles, pending until a person approves.

The steps follow the team's own X research pipeline (docs/X_Reddit,
x-twitter-research-workflow.md: one topic per post, topic clustering with a
minimum cluster of 3, then one synthesis from the pooled facts), with the
team's caption-article fields for the result:

    pool     code: SELECTED posts of the five platforms whose session started
             in the window, one copy per post (the latest session's).
    group    a model PROPOSES topics and the posts behind each
             (prompts/topic_grouping_prompt.md). Code checks every id, refuses
             a reply naming an unknown post or one post twice, and keeps only
             topics meeting min_posts and min_platforms.
    write    a model PROPOSES one article per kept topic
             (prompts/topic_article_prompt.md). Code checks it (check_article)
             and refuses it, recorded and never corrected, on any failure.
    store    topic_articles + topic_article_sources (migration 179), status
             'pending'; port/topic_articles.py approves or rejects.

Code decides membership, sizes and every check; the model decides nothing but
the proposals. The model is whatever OPENROUTER_MODEL names; in the lane that is
Claude Code by hand (src/services/llm_by_hand.py).
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from psycopg.rows import tuple_row

from src.agents.article_quote_check import find_quotes, norm

PLATFORMS = ("x", "reddit", "substack", "dailydev", "github")
# The board's rule for its own written reports: an engineer's words from X or
# Reddit appear only as an embed or a paraphrase, never quoted in our text.
QUOTABLE = frozenset({"substack", "dailydev", "github"})

_SESSION_FILE = re.compile(r"^(?P<platform>[a-z]+)-(?P<stamp>\d{8}T\d{6})\.json$")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_URL = re.compile(r"https?://|www\.|\b[a-z0-9-]+\.(?:com|org|net|io|ai|dev|app|co)\b", re.I)
_HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_]{2,}")
# A platform's own name is how the article says where a post came from.
_PLATFORM_NAMES = frozenset({"daily.dev"})


def _links(text: str) -> list[str]:
    return [
        m.group(0) for m in _URL.finditer(text or "") if m.group(0).lower() not in _PLATFORM_NAMES
    ]


@dataclass
class Settings:
    days: int = 7
    min_posts: int = 3
    min_platforms: int = 2
    platforms: tuple[str, ...] = PLATFORMS


# ---------------------------------------------------------------------------
# pool
# ---------------------------------------------------------------------------


def _session_day(record: dict[str, Any], fallback: str) -> date:
    raw = record.get("started_at") or ""
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return datetime.strptime(fallback[:8], "%Y%m%d").date()


def load_pool(feeds_dir: Path, settings: Settings, today: date) -> dict[str, Any]:
    """SELECTED, non-promoted posts with text, from sessions started in the window.

    A post kept by several sessions is taken once, from the latest session.
    A session file that cannot be read is named in `unreadable`, never skipped
    silently.
    """
    start = today - timedelta(days=settings.days - 1)
    chosen: dict[tuple[str, str], dict[str, Any]] = {}
    sessions: Counter[str] = Counter()
    unreadable: list[str] = []
    root = Path(feeds_dir) / "sessions"
    for path in sorted(root.glob("*/*.json")):
        m = _SESSION_FILE.match(path.name)
        if not m or m["platform"] not in settings.platforms:
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable.append(str(path))
            continue
        day = _session_day(record, m["stamp"])
        if not (start <= day <= today):
            continue
        sessions[m["platform"]] += 1
        for post in record.get("posts") or []:
            sel = post.get("selection")
            if not isinstance(sel, dict) or sel.get("status") != "SELECTED":
                continue
            text = (post.get("text") or "").strip()
            if post.get("promoted") or not text or not post.get("post_id"):
                continue
            key = (m["platform"], str(post["post_id"]))
            item = {
                "id": f"{m['platform']}:{post['post_id']}",
                "platform": m["platform"],
                "post_id": str(post["post_id"]),
                "session_id": record.get("session_id") or path.stem,
                "author": post.get("author") or "",
                "community": post.get("community") or "",
                "posted": post.get("created_at") or post.get("time_text") or "",
                "url": post.get("url") or "",
                "text": text,
                "_stamp": m["stamp"],
            }
            if key not in chosen or chosen[key]["_stamp"] < item["_stamp"]:
                chosen[key] = item
    posts = sorted(chosen.values(), key=lambda p: (p["platform"], p["_stamp"], p["post_id"]))
    for p in posts:
        p.pop("_stamp")
    return {
        "window_start": start.isoformat(),
        "window_end": today.isoformat(),
        "posts": posts,
        "by_platform": dict(Counter(p["platform"] for p in posts)),
        "sessions": dict(sessions),
        "unreadable": unreadable,
    }


# ---------------------------------------------------------------------------
# group
# ---------------------------------------------------------------------------


def grouping_payload(pool: dict[str, Any], settings: Settings) -> dict[str, Any]:
    return {
        "posts": [
            {k: p[k] for k in ("id", "platform", "author", "community", "text")}
            for p in pool["posts"]
        ],
        "min_posts": settings.min_posts,
        "min_platforms": settings.min_platforms,
    }


class RefusedReply(ValueError):
    """A model reply that code will not use. Nothing in it is corrected."""


def check_groups(reply: Any, pool: dict[str, Any], settings: Settings) -> dict[str, Any]:
    """Keep the proposed topics that meet the size rule; refuse a reply that is wrong.

    Refused (the whole reply): not {"topics": [...]}, a topic without a title,
    an id not in the pool, or one post in two topics. Dropped (recorded, not an
    error): a topic under min_posts or min_platforms.
    """
    if not isinstance(reply, dict) or not isinstance(reply.get("topics"), list):
        raise RefusedReply("reply is not an object with a 'topics' array")
    by_id = {p["id"]: p for p in pool["posts"]}
    seen: dict[str, str] = {}
    kept, dropped = [], []
    for n, t in enumerate(reply["topics"], 1):
        if not isinstance(t, dict) or not str(t.get("topic") or "").strip():
            raise RefusedReply(f"topic {n} has no title")
        ids = t.get("post_ids")
        if not isinstance(ids, list) or not ids:
            raise RefusedReply(f"topic {n} names no posts")
        title = str(t["topic"]).strip()
        for pid in ids:
            if pid not in by_id:
                raise RefusedReply(f"topic {n} names a post not in the pool: {pid!r}")
            if pid in seen:
                raise RefusedReply(f"post {pid!r} is in topic {seen[pid]!r} and in {title!r}")
            seen[pid] = title
        ids = list(dict.fromkeys(ids))
        platforms = sorted({by_id[i]["platform"] for i in ids})
        entry = {
            "topic": title,
            "post_ids": ids,
            "platforms": platforms,
            "why": str(t.get("why") or "").strip(),
        }
        if len(ids) < settings.min_posts:
            dropped.append(
                {**entry, "dropped": f"{len(ids)} posts, fewer than {settings.min_posts}"}
            )
        elif len(platforms) < settings.min_platforms:
            dropped.append(
                {
                    **entry,
                    "dropped": f"{len(platforms)} platform(s), fewer than {settings.min_platforms}",
                }
            )
        else:
            kept.append(entry)
    return {"kept": kept, "dropped": dropped}


# ---------------------------------------------------------------------------
# write
# ---------------------------------------------------------------------------


def article_payload(topic: dict[str, Any], posts: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "topic": topic["topic"],
        "posts": [
            {
                "id": p["id"],
                "platform": p["platform"],
                "author": p["author"],
                "community": p["community"],
                "posted": p["posted"],
                "text": p["text"],
                "quotable": p["platform"] in QUOTABLE,
            }
            for p in posts
        ],
    }


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text or "")}


@dataclass
class ArticleCheck:
    problems: list[str] = field(default_factory=list)
    quotes: int = 0
    cited: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def check_article(article: Any, posts: list[dict[str, Any]], settings: Settings) -> ArticleCheck:
    """Code's checks on a proposed article. Any problem refuses it.

    1. title, body and sources_used present; sources are this topic's posts and
       span at least min_platforms platforms.
    2. every quote (article_quote_check's definition) is in the text of one
       quotable post (Substack, daily.dev, GitHub); a quote found only in an X
       or Reddit post is named as such.
    3. every number in digits, in any field, appears in some post's text.
    4. no link, bare domain or @handle in any field.
    Not checked: faithfulness of the prose, and who a point is attributed to.
    The approver reads for those.
    """
    res = ArticleCheck()
    if not isinstance(article, dict):
        res.problems.append("reply is not an object")
        return res
    title = str(article.get("title") or "").strip()
    body = str(article.get("body") or "").strip()
    if not title or not body:
        res.problems.append("title or body missing")
        return res
    by_id = {p["id"]: p for p in posts}
    used = article.get("sources_used")
    if not isinstance(used, list) or not used:
        res.problems.append("sources_used missing")
        used = []
    unknown = [u for u in used if u not in by_id]
    if unknown:
        res.problems.append(f"sources_used names posts not given: {unknown}")
    res.cited = [u for u in dict.fromkeys(used) if u in by_id]
    cited_platforms = {by_id[u]["platform"] for u in res.cited}
    if len(cited_platforms) < settings.min_platforms:
        res.problems.append(
            f"sources_used spans {len(cited_platforms)} platform(s), "
            f"fewer than {settings.min_platforms}"
        )

    quotable = [norm(p["text"]) for p in posts if p["platform"] in QUOTABLE]
    other = [norm(p["text"]) for p in posts if p["platform"] not in QUOTABLE]
    quotes = find_quotes(body)
    res.quotes = len(quotes)
    for q in quotes:
        # A closing period or comma inside the quotation marks is the article's
        # punctuation, not the post's; the words themselves must all match.
        nq = norm(q).rstrip(".,;:!?").rstrip()
        if any(nq in t for t in quotable):
            continue
        if any(nq in t for t in other):
            res.problems.append(f"quotes an X or Reddit post (paraphrase it): {q!r}")
        else:
            res.problems.append(f"quote not in any post: {q!r}")

    fields = [
        title,
        str(article.get("summary") or ""),
        body,
        *[str(x) for x in article.get("key_takeaways") or []],
        *[str(x) for x in article.get("tags") or []],
    ]
    allowed = set().union(*(_numbers(p["text"]) for p in posts)) if posts else set()
    for f in fields:
        missing = sorted(_numbers(f) - allowed)
        if missing:
            res.problems.append(f"numbers not in the posts: {missing} in {f[:60]!r}")
        links = _links(f)
        if links:
            res.problems.append(f"a link or domain: {links[0]!r} in {f[:60]!r}")
        if _HANDLE.search(f):
            res.problems.append(f"a handle: {_HANDLE.search(f).group(0)!r} in {f[:60]!r}")
    return res


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------


def persist(
    conn: Any,
    topic: dict[str, Any],
    posts: list[dict[str, Any]],
    article: dict[str, Any],
    check: ArticleCheck,
    *,
    window: tuple[str, str],
    run: str,
    model: str,
) -> int:
    """One article and its source rows, in one transaction; status 'pending'."""
    cited = set(check.cited)
    # tuple_row explicitly: the lane's pooled connections default to dict rows,
    # and reading the id by position from one of those raised KeyError(0).
    with conn.transaction(), conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(
            """INSERT INTO topic_articles
                 (topic, title, summary, body, key_takeaways, tags, platforms, post_count,
                  window_start, window_end, grouping_run, model, quotes_checked)
               VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id""",
            (
                topic["topic"],
                str(article["title"]).strip(),
                str(article.get("summary") or "").strip(),
                str(article["body"]).strip(),
                json.dumps(article.get("key_takeaways") or []),
                json.dumps(article.get("tags") or []),
                sorted({p["platform"] for p in posts}),
                len(posts),
                window[0],
                window[1],
                run,
                model,
                check.quotes,
            ),
        )
        aid = cur.fetchone()[0]
        for p in posts:
            cur.execute(
                """INSERT INTO topic_article_sources
                     (article_id, platform, post_id, session_id, url, author, community,
                      posted, cited)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    aid,
                    p["platform"],
                    p["post_id"],
                    p["session_id"],
                    p["url"],
                    p["author"],
                    p["community"],
                    p["posted"],
                    p["id"] in cited,
                ),
            )
    return aid


def stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


__all__ = [
    "PLATFORMS",
    "QUOTABLE",
    "Settings",
    "RefusedReply",
    "ArticleCheck",
    "load_pool",
    "grouping_payload",
    "check_groups",
    "article_payload",
    "check_article",
    "persist",
    "stamp",
]
