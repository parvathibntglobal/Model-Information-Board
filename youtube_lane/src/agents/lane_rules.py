"""Selection rules of our lane (ours, not the team's), anooj 2026-12-11.

Set after the first selection run was labelled by hand. The team's project is
inactive; the leads' instruction is to build on its architecture, so these sit
beside the team's selection agent and use its columns and its own pieces where
they exist (the title similarity below is the team's, from
src/ai_pis/module_9_2.py, copied unchanged).

1. Older videos score lower. importance_score is multiplied by an age factor:
   1.0 up to AGE_FULL_SCORE_DAYS (7) days after upload, falling in a straight
   line to AGE_MIN_FACTOR (0.5) at VIDEO_RETENTION_DAYS (60). Videos older than
   that are deleted by src/jobs/video_retention_job.py. A video with no upload
   date is not decayed and says so in its breakdown (age_unknown): a missing
   date is not read as fresh or as old.
2. News channels are skipped for now. A video whose channel's channel_type is
   'media_outlet' is SKIPPED unless its importance_score (after the age factor)
   is at least NEWS_CHANNEL_MIN_IMPORTANCE (80). channel_type is set by hand.
3. The same content from two accounts keeps one video. SELECTED videos from
   different channels whose titles are at least DUPLICATE_TITLE_SIMILARITY
   (0.80, the team's own threshold for near-duplicate titles) alike form a
   group. The trusted account's video is kept; another account's video is kept
   instead only if its importance_score is strictly higher than the trusted
   one's. A group with no trusted video keeps its highest score. The others
   become SKIPPED, with the kept video named in skip_reason. Only titles are
   compared: two videos on one story with different titles are not caught.
4. Podcasts and interviews come first (anooj, 2026-12-15). A video from Home,
   Subscriptions or a keyword search (feed_type HOME, SUBSCRIPTION, KEYWORD)
   whose selection answer labels its format "podcast" or "interview" has its
   importance_score multiplied by PODCAST_INTERVIEW_FACTOR (1.5), capped at 100
   like the team's composite. It runs after the age factor and AFTER rule 2's
   news bar, so a news channel's video still needs 80 on its own score for
   every format (anooj, 2026-12-15, #757 review: news channels run many
   "interview" segments); rule 3's duplicate pick sees the raised score. The
   format is the selection model's reading of the video, never a title match:
   title words (podcast, interview, an episode number, "in conversation" and
   the like) are recorded beside it in the breakdown as a check and change
   nothing. Label and title words are recorded for EVERY source, so the label
   can be checked on all videos; only the three sources are raised. An answer
   with no format, or a format outside the three values, raises nothing and
   says so in the breakdown (format_unknown), and the run logs how many: a
   missing label is not read as "other". SELECTED or SKIPPED stays the
   model's answer. The selection
   prompt (prompts/multi_signal_selection_prompt.txt) is also told, with each
   video's feedType, to prefer an AI podcast or interview from these sources
   when it is otherwise undecided, and not to raise its scores for the format,
   so the factor is applied once, here.

   EDUCATIONAL JOINS THEM (anooj, 2026-12-16: Home "should show podcasts more,
   or deeply educational and industry related"). A fourth label, "educational"
   (a lecture, a keynote or conference talk, a course, or an in-depth tutorial
   that teaches), is raised by the same factor from the same three sources. A
   short how-to or a demo stays "other". "Industry related" is not a label: the
   prompt tells the model to prefer AI in a named industry or company on Home,
   and the factor is not applied for it.
5. A Home video needs AI as its subject (anooj, 2026-12-16: "AI or
   AI-in-industry only"; the 60-day window stays for every format). The team's
   prompt selects a video when ANY one signal reaches 7, so on Home a trending
   clip with no AI content came in on virality or user interest alone. Measured
   2026-12-16 over the 33 SELECTED Home videos in the lane: 4 had the model's
   ai_relevance at 0-2 (a self-help talk, a business leader's clip, a trade deal,
   a founder's pep talk) and the other 29 had 7 or more. A SELECTED Home video
   whose ai_relevance is below HOME_MIN_AI_RELEVANCE (5, the bar rule 4's
   prompt line already uses for "about AI") is made SKIPPED, with the reason
   saying why. The score is the model's own; code only compares it. A result
   with no readable ai_relevance is left as the model answered and counted
   in the run's LANE_RULES log line, never read as 0. Other sources are
   untouched. Runs after rule 2 and before rule 4, so a skipped video is not
   raised. No breakdown flag is written (#776 review, rule 9): the reason text
   is what a person reads, stored in videos.skip_reason and shown by the
   lane's Admin (port/lane_admin.py). The prompt does not name the bar
   (#776 review), so the model scores the subject without aiming at it; the
   spread of Home's ai_relevance at 3-4, 5-6 and 7+ is reported on #776 over
   the first runs.

Every number is a setting (settings table, then env, then the default here).
"""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("yt.lane_rules")


def _num(key: str, default: float) -> float:
    try:
        from src.settings_provider import get_setting_value

        val = get_setting_value(key) or os.getenv(key)
    except Exception:
        val = os.getenv(key)
    try:
        return float(val) if val not in (None, "") else default
    except (TypeError, ValueError):
        raise ValueError(f"setting {key}={val!r} is not a number") from None


def retention_days() -> float:
    return _num("VIDEO_RETENTION_DAYS", 60)


# ---------------------------------------------------------------------------
# 1. Age factor
# ---------------------------------------------------------------------------


def age_factor(
    published_at: datetime | None, now: datetime | None = None
) -> tuple[float | None, int | None]:
    """(factor, days_old); (None, None) when the upload date is unknown."""
    if published_at is None:
        return None, None
    now = now or datetime.now(UTC)
    p = published_at if published_at.tzinfo else published_at.replace(tzinfo=UTC)
    days = max(0, (now - p).days)
    full, floor_, keep = (
        _num("AGE_FULL_SCORE_DAYS", 7),
        _num("AGE_MIN_FACTOR", 0.5),
        retention_days(),
    )
    if days <= full:
        return 1.0, days
    if days >= keep:
        return floor_, days
    return round(1.0 - (1.0 - floor_) * (days - full) / (keep - full), 3), days


def apply_age_decay(results: list[dict[str, Any]], video_map: dict[str, dict[str, Any]]) -> int:
    """Multiply each result's importance_score by its age factor, in place.
    Returns how many were lowered."""
    lowered = 0
    for r in results:
        v = video_map.get(r.get("yt_video_id", ""), {})
        factor, days = age_factor(v.get("published_at"))
        bd = r.setdefault("breakdown", {}) if isinstance(r.get("breakdown", {}), dict) else {}
        if factor is None:
            bd["age_unknown"] = True
            continue
        before = float(r.get("importance_score") or 0)
        r["importance_score"] = round(before * factor, 2)
        bd.update({"age_days": days, "age_factor": factor, "importance_before_age": before})
        if factor < 1.0:
            lowered += 1
    return lowered


# ---------------------------------------------------------------------------
# 2. News channels
# ---------------------------------------------------------------------------


def skip_news_channels(results: list[dict[str, Any]], video_map: dict[str, dict[str, Any]]) -> int:
    """SKIPPED for a media_outlet channel's video below the bar, in place."""
    bar = _num("NEWS_CHANNEL_MIN_IMPORTANCE", 80)
    skipped = 0
    for r in results:
        v = video_map.get(r.get("yt_video_id", ""), {})
        if (v.get("channel_type") or "") != "media_outlet" or r.get("final_status") != "SELECTED":
            continue
        score = float(r.get("importance_score") or 0)
        if score < bar:
            r["final_status"] = "SKIPPED"
            r["reason"] = (
                f"Skipped: news channel (media outlet), and its score {score:g} is below {bar:g}."
            )
            if isinstance(r.get("breakdown"), dict):
                r["breakdown"]["news_channel_skipped"] = True
            skipped += 1
    return skipped


# ---------------------------------------------------------------------------
# 4. Podcasts and interviews
# ---------------------------------------------------------------------------

FORMATS = ("podcast", "interview", "educational", "other")
PRIORITY_FORMATS = ("podcast", "interview", "educational")
PRIORITY_SOURCES = ("HOME", "SUBSCRIPTION", "KEYWORD")

# Recorded beside the model's label as a check; they decide nothing.
FORMAT_TITLE_WORDS = {
    "podcast": re.compile(r"\bpodcast\b", re.I),
    "interview": re.compile(r"\binterview(s|ed)?\b", re.I),
    "episode": re.compile(r"\b(ep\.?\s?\d+|episode\s?\d+)\b", re.I),
    "conversation": re.compile(
        r"\b(conversation with|in conversation|fireside|sits down with)\b", re.I
    ),
}


def format_title_words(title: str | None) -> list[str]:
    """Which of FORMAT_TITLE_WORDS the title carries, in their order."""
    return [k for k, rx in FORMAT_TITLE_WORDS.items() if rx.search(title or "")]


def apply_podcast_priority(
    results: list[dict[str, Any]], video_map: dict[str, dict[str, Any]]
) -> int:
    """Record every result's format label and title words; multiply a podcast's
    or interview's importance_score by the factor, in place, for PRIORITY_SOURCES
    only. Returns {"raised": n, "unknown": n} (unknown = no usable label)."""
    factor = _num("PODCAST_INTERVIEW_FACTOR", 1.5)
    counts = {"raised": 0, "unknown": 0}
    for r in results:
        v = video_map.get(r.get("yt_video_id", ""), {})
        if not isinstance(r.get("breakdown"), dict):
            r["breakdown"] = {}
        bd = r["breakdown"]
        label = r.get("format")
        label = label.strip().lower() if isinstance(label, str) else None
        bd["format_title_words"] = format_title_words(v.get("title"))
        if label not in FORMATS:
            bd["format_unknown"] = True
            counts["unknown"] += 1
            continue
        bd["format"] = label
        if label not in PRIORITY_FORMATS:
            continue
        if (v.get("feed_type") or "").upper() not in PRIORITY_SOURCES:
            continue
        before = float(r.get("importance_score") or 0)
        r["importance_score"] = round(min(100.0, before * factor), 2)
        bd.update({"format_factor": factor, "importance_before_format": before})
        counts["raised"] += 1
    return counts


# ---------------------------------------------------------------------------
# 5. A Home video needs AI as its subject
# ---------------------------------------------------------------------------


def home_needs_ai(
    results: list[dict[str, Any]], video_map: dict[str, dict[str, Any]]
) -> dict[str, int]:
    """SKIPPED for a SELECTED Home video whose ai_relevance is below the bar, in
    place. Returns {"skipped": n, "unknown": n} (unknown = no readable score)."""
    bar = _num("HOME_MIN_AI_RELEVANCE", 5)
    counts = {"skipped": 0, "unknown": 0}
    for r in results:
        v = video_map.get(r.get("yt_video_id", ""), {})
        if (v.get("feed_type") or "").upper() != "HOME" or r.get("final_status") != "SELECTED":
            continue
        signals = r.get("signals") if isinstance(r.get("signals"), dict) else {}
        ai = signals.get("ai_relevance")
        if isinstance(ai, bool) or not isinstance(ai, (int, float)):
            counts["unknown"] += 1
            continue
        if ai < bar:
            r["final_status"] = "SKIPPED"
            r["reason"] = (
                f"Skipped: from Home, and AI is not its subject (AI relevance {ai:g}, "
                f"Home needs {bar:g})."
            )
            counts["skipped"] += 1
    return counts


def fresh_search_items(
    items: list[dict[str, Any]],
    parse_relative: Any,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Keyword search, before anything is stored (anooj 2026-12-11).

    Drops a result whose upload time ("2 months ago", the search reply's
    publishedTimeText, read by the team's PostgresStorage._parse_relative_time)
    is VIDEO_RETENTION_DAYS or more, in whole days, before now. The text is
    coarse and the parser counts a month as 30 days, so "2 months ago" reads
    as exactly 60 days; YouTube shows it only once a video is two months old,
    which is past 60 days, so it is dropped. "8 weeks ago" (56) is kept.
    video_retention would delete a dropped one the next night anyway.
    A result with no readable time is KEPT and counted, never treated as old
    or new (the details backfill can date it).

    Returns (kept, dropped_too_old, kept_undated).
    """
    now = now or datetime.now(UTC)
    limit = retention_days()
    kept: list[dict[str, Any]] = []
    too_old = undated = 0
    for it in items:
        text = it.get("publishedTimeText") if isinstance(it, dict) else None
        dt = parse_relative(text) if text else None
        if dt is None:
            undated += 1
            kept.append(it)
        elif round((now - dt).total_seconds() / 86400) >= limit:
            too_old += 1
        else:
            kept.append(it)
    return kept, too_old, undated


# ---------------------------------------------------------------------------
# 3. Duplicates across accounts
# ---------------------------------------------------------------------------


# From the team's src/ai_pis/module_9_2.py (_char_ngrams, _jaccard), unchanged.
def _char_ngrams(text: str, n: int = 3) -> set[str]:
    """Return the set of character n-grams from a normalised string."""
    s = re.sub(r"\s+", " ", text.lower().strip())
    return {s[i : i + n] for i in range(len(s) - n + 1)} if len(s) >= n else set()


def _jaccard(a: str, b: str, n: int = 3) -> float:
    """Jaccard similarity between two strings based on character n-grams."""
    if not a or not b:
        return 0.0
    sa, sb = _char_ngrams(a, n), _char_ngrams(b, n)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def duplicate_groups(rows: list[dict[str, Any]], threshold: float) -> list[list[dict[str, Any]]]:
    """Groups (2 or more) of rows from different channels with alike titles."""
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if rows[i].get("yt_channel_id") == rows[j].get("yt_channel_id"):
                continue
            if (
                _jaccard(str(rows[i].get("title") or ""), str(rows[j].get("title") or ""))
                >= threshold
            ):
                parent[find(i)] = find(j)
    groups: dict[int, list[dict[str, Any]]] = {}
    for i, r in enumerate(rows):
        groups.setdefault(find(i), []).append(r)
    return [g for g in groups.values() if len({r.get("yt_channel_id") for r in g}) > 1]


def pick_kept(group: list[dict[str, Any]]) -> dict[str, Any]:
    """The trusted account's video, unless another scores strictly higher;
    with no trusted video, the highest score. Ties go to the earlier upload."""

    def key(r):
        pub = r.get("published_at")
        return (float(r.get("importance_score") or 0), -(pub.timestamp() if pub else float("inf")))

    trusted = [r for r in group if (r.get("trust_tag") or "").lower() == "trusted"]
    best = max(group, key=key)
    if not trusted:
        return best
    best_trusted = max(trusted, key=key)
    if float(best.get("importance_score") or 0) > float(best_trusted.get("importance_score") or 0):
        return best
    return best_trusted


def run_duplicate_resolution(dry_run: bool = False) -> dict[str, Any]:
    """Apply rule 3 to every SELECTED video in the database."""
    from psycopg.rows import dict_row

    from src.db_pool import get_connection

    threshold = _num("DUPLICATE_TITLE_SIMILARITY", 0.80)
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT v.yt_video_id, v.yt_channel_id, v.title, v.importance_score, v.published_at,
                       COALESCE(c.trust_tag, 'unknown') AS trust_tag
                FROM videos v LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
                WHERE v.status = 'SELECTED'
            """)
            rows = cur.fetchall()
        groups = duplicate_groups(rows, threshold)
        dropped = []
        for g in groups:
            kept = pick_kept(g)
            for r in g:
                if r is kept:
                    continue
                dropped.append((r["yt_video_id"], kept["yt_video_id"]))
                logger.info(
                    "lane_rules.duplicate drop=%s keep=%s", r["yt_video_id"], kept["yt_video_id"]
                )
        if not dry_run and dropped:
            with conn.cursor() as cur:
                for vid, keep in dropped:
                    cur.execute(
                        """
                        UPDATE videos SET status = 'SKIPPED', updated_at = NOW(),
                               skip_reason = %s,
                               importance_breakdown = COALESCE(importance_breakdown, '{}'::jsonb)
                                   || jsonb_build_object('duplicate_of', %s::text)
                        WHERE yt_video_id = %s AND status = 'SELECTED'
                    """,
                        (
                            f"Skipped: same content as {keep}, which is kept "
                            "(trusted account, or higher score).",
                            keep,
                            vid,
                        ),
                    )
            conn.commit()
    return {
        "selected_checked": len(rows),
        "groups": len(groups),
        "dropped": len(dropped),
        "pairs": dropped,
        "dry_run": dry_run,
        "threshold": threshold,
    }
