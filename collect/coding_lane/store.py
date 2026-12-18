"""The coding lane's writes: `coding_run` and `coding_item` (migration 20261211T1500),
and its retention delete (`delete_unseen`, contract `run.delete_unseen_after_days`).

Only scripts/run_coding_lane.py calls this. Every value an item row carries is
computed here by code from the item's own text (rules 1-2: no model). A post found
again keeps its first run and first-seen time; its text, signals and terms are
rewritten, since the rules may have changed (`pipeline_version`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from psycopg.types.json import Jsonb

from collect.coding_lane.config import Config
from collect.coding_lane.harvest import Item, QueryStat
from collect.coding_lane.rules import platforms_found, signals_of, topic_match, word_count

TABLES = ("coding_run", "coding_item")


def tables_present(conn) -> list[str]:
    """Which of the lane's tables exist on this database."""
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_name = ANY(%s)",
        (list(TABLES),),
    ).fetchall()
    return sorted(r[0] for r in rows)


def start_run(conn, run_id: str, *, topic: str, platforms: list[str], cfg: Config) -> None:
    conn.execute(
        "INSERT INTO coding_run (id, started_at, status, topic, platforms, pipeline_version) "
        "VALUES (%s, %s, 'running', %s, %s, %s)",
        (run_id, datetime.now(UTC), topic, platforms, cfg.pipeline_version),
    )


def finish_run(conn, run_id: str, *, status: str, requests: dict, quota: dict,
               queries: list[QueryStat], detail: str | None) -> None:
    conn.execute(
        "UPDATE coding_run SET finished_at = %s, status = %s, requests = %s, quota = %s, "
        "queries = %s, detail = %s WHERE id = %s",
        (datetime.now(UTC), status, Jsonb(requests), Jsonb(quota),
         Jsonb([q.__dict__ for q in queries]), detail, run_id),
    )


def describe(it: Item, cfg: Config, topic: str) -> dict:
    """What code reads in one item: platforms named, topic terms, signals, words."""
    text = f"{it.title}\n{it.body}".strip()
    named = platforms_found(text, cfg)
    terms = topic_match(text, cfg.topics[topic], named, cfg.beside_ai)
    known = not ({"article_not_fetched"} & it.flags)
    return {
        "coding_platforms": named,
        "strong_terms": sorted(terms["strong"]),
        "general_terms": sorted(terms["with_platform"]),
        "signals": sorted(signals_of(it.title, it.body, it.platform, cfg, length_known=known)),
        "words": word_count(text),
    }


_UPSERT = """
INSERT INTO coding_item (
  id, platform, external_id, url, title, body, body_source, created_at, author_id,
  engagement, link, topic, query_keys, flags, coding_platforms, strong_terms,
  general_terms, signals, words, pipeline_version, first_seen_at, last_seen_at,
  first_run_id, last_run_id)
VALUES (%(id)s, %(platform)s, %(external_id)s, %(url)s, %(title)s, %(body)s,
  %(body_source)s, %(created_at)s, %(author_id)s, %(engagement)s, %(link)s, %(topic)s,
  %(query_keys)s, %(flags)s, %(coding_platforms)s, %(strong_terms)s, %(general_terms)s,
  %(signals)s, %(words)s, %(pipeline_version)s, %(now)s, %(now)s, %(run_id)s, %(run_id)s)
ON CONFLICT (id) DO UPDATE SET
  url = EXCLUDED.url, title = EXCLUDED.title, body = EXCLUDED.body,
  body_source = EXCLUDED.body_source, created_at = EXCLUDED.created_at,
  engagement = EXCLUDED.engagement, link = EXCLUDED.link,
  query_keys = ARRAY(SELECT DISTINCT unnest(coding_item.query_keys || EXCLUDED.query_keys)),
  flags = EXCLUDED.flags, coding_platforms = EXCLUDED.coding_platforms,
  strong_terms = EXCLUDED.strong_terms, general_terms = EXCLUDED.general_terms,
  signals = EXCLUDED.signals, words = EXCLUDED.words,
  pipeline_version = EXCLUDED.pipeline_version, last_seen_at = EXCLUDED.last_seen_at,
  last_run_id = EXCLUDED.last_run_id
WHERE coding_item.topic = EXCLUDED.topic
RETURNING (xmax = 0) AS inserted
"""
# ONE ROW PER POST, UNDER THE FIRST TOPIC THAT FILED IT (2026-12-17, the second
# topic). `id` is the post, so a post a second topic also files is NOT rewritten:
# its terms and signals are its first topic's, and rewriting them with another
# topic's terms under the first topic's name would make the row say two things.
# The WHERE above leaves such a row untouched; `upsert_items` counts it.
# Untouched includes `last_seen_at`: a post only the second topic still finds is not
# kept alive by it, so retention (`delete_unseen`) can delete it after
# `run.delete_unseen_after_days`, and the second topic then stores it again under
# its own name. Intended, not a bug (Parvathi, #789 review): the row always says
# which topic's run last saw it.


def delete_unseen(conn, cfg: Config, *, now: datetime | None = None) -> int:
    """Delete every post no run has seen for `run.delete_unseen_after_days` (the
    contract's retention; no default in code). Returns how many were deleted."""
    days = int(cfg.run["delete_unseen_after_days"])
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    return conn.execute("DELETE FROM coding_item WHERE last_seen_at < %s", (cutoff,)).rowcount


def upsert_items(conn, items: list[Item], *, cfg: Config, topic: str,
                 run_id: str) -> tuple[int, int]:
    """Write every item; return (new to this database, already stored under another
    topic and left as it was)."""
    now = datetime.now(UTC)
    new = other_topic = 0
    for it in items:
        row = {
            "id": it.id, "platform": it.platform, "external_id": it.external_id,
            "url": it.url, "title": it.title, "body": it.body, "body_source": it.body_source,
            "created_at": it.created_at, "author_id": it.author_id,
            "engagement": Jsonb(it.engagement or {}), "link": it.link, "topic": topic,
            "query_keys": sorted(it.query_keys), "flags": sorted(it.flags),
            "pipeline_version": cfg.pipeline_version, "now": now, "run_id": run_id,
            **describe(it, cfg, topic),
        }
        got = conn.execute(_UPSERT, row).fetchone()
        if got is None:  # the WHERE refused: the post is another topic's row
            other_topic += 1
        else:
            new += bool(got[0])
    return new, other_topic
