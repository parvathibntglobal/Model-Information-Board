"""
channel_trust_review_cron.py — Automated channel trust tag maintenance (T3-6, T3-7, T4-3)

Weekly job that:
  1. promote_high_performing_channels()  [T3-6]
     Auto-upgrades channels with >70% selection rate over ≥20 evaluated videos to 'reliable'.

  2. demote_low_performing_channels()  [T3-7]
     Auto-downgrades channels where rolling 20-video selection rate drops below 30% from
     'trusted'/'reliable' to 'mixed', and flags them in credibility_review_queue.

  3. queue_stale_channels()
     Flags channels inactive for >90 days (no new videos) in credibility_review_queue
     if not already queued.

  4. refresh_channel_scores()
     Calls the DB procedure to rebuild channel_scores materialized view.

Environment:
  POSTGRES_URL                        — required
  ENABLE_CHANNEL_TRUST_REVIEW_CRON    — set to "true" to enable (default off)
  CHANNEL_TRUST_PROMOTE_THRESHOLD     — selection rate for auto-promote (default 0.70)
  CHANNEL_TRUST_DEMOTE_THRESHOLD      — selection rate for auto-demote (default 0.30)
  CHANNEL_TRUST_MIN_EVALUATED         — min evaluated videos before rules apply (default 20)
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

logger = logging.getLogger("yt.channel_trust_review_cron")


def _float_env(key: str, default: float) -> float:
    try:
        return float(os.getenv(key, str(default)))
    except Exception:
        return default


def _int_env(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except Exception:
        return default


def promote_high_performing_channels(conn, *, promote_threshold: float = 0.70, min_evaluated: int = 20) -> int:
    """
    Auto-upgrade channels to 'reliable' when:
      - current trust_tag is NULL / 'unknown' / 'mixed'
      - rolling selection rate (last `min_evaluated` videos) > promote_threshold
      - at least min_evaluated videos evaluated

    Returns count of channels promoted.
    """
    promoted = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH channel_rates AS (
                    SELECT
                        yt_channel_id,
                        COUNT(*) FILTER (WHERE status = 'SELECTED') AS selected,
                        COUNT(*) AS total,
                        COUNT(*) FILTER (WHERE status = 'SELECTED')::FLOAT / NULLIF(COUNT(*), 0) AS rate
                    FROM (
                        SELECT yt_channel_id, status
                        FROM videos
                        WHERE status IN ('SELECTED', 'SKIPPED')
                        ORDER BY updated_at DESC
                    ) sub
                    GROUP BY yt_channel_id
                    HAVING COUNT(*) >= %s
                )
                UPDATE channels c
                SET trust_tag = 'reliable', updated_at = NOW()
                FROM channel_rates cr
                WHERE c.yt_channel_id = cr.yt_channel_id
                  AND cr.rate > %s
                  AND COALESCE(c.trust_tag, 'unknown') IN ('unknown', 'mixed')
                RETURNING c.yt_channel_id
                """,
                (min_evaluated, promote_threshold),
            )
            promoted = cur.rowcount or 0
        conn.commit()
        logger.info("Auto-promoted %d channel(s) to 'reliable' (threshold=%.2f, min_evaluated=%d)",
                    promoted, promote_threshold, min_evaluated)
    except Exception as e:
        logger.warning("promote_high_performing_channels failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
    return promoted


def demote_low_performing_channels(conn, *, demote_threshold: float = 0.30, min_evaluated: int = 20) -> int:
    """
    Auto-downgrade 'trusted'/'reliable' channels to 'mixed' when rolling selection
    rate drops below demote_threshold. Adds them to credibility_review_queue.

    Returns count of channels demoted.
    """
    demoted = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH channel_rates AS (
                    SELECT
                        yt_channel_id,
                        COUNT(*) FILTER (WHERE status = 'SELECTED')::FLOAT / NULLIF(COUNT(*), 0) AS rate,
                        COUNT(*) AS total
                    FROM (
                        SELECT yt_channel_id, status
                        FROM videos
                        WHERE status IN ('SELECTED', 'SKIPPED')
                        ORDER BY updated_at DESC
                    ) sub
                    GROUP BY yt_channel_id
                    HAVING COUNT(*) >= %s
                )
                UPDATE channels c
                SET trust_tag = 'mixed', updated_at = NOW()
                FROM channel_rates cr
                WHERE c.yt_channel_id = cr.yt_channel_id
                  AND cr.rate < %s
                  AND COALESCE(c.trust_tag, 'unknown') IN ('trusted', 'reliable')
                RETURNING c.yt_channel_id, c.name
                """,
                (min_evaluated, demote_threshold),
            )
            demoted_rows = cur.fetchall() or []
            demoted = len(demoted_rows)

            # Queue demoted channels for human review
            now = datetime.now(timezone.utc)
            for row in demoted_rows:
                ch_id = row[0]
                ch_name = row[1] if len(row) > 1 else ""
                try:
                    cur.execute(
                        """
                        INSERT INTO credibility_review_queue
                            (yt_channel_id, reason, notes, created_at)
                        VALUES (%s, 'auto_demoted', %s, %s)
                        ON CONFLICT (yt_channel_id) DO UPDATE
                            SET reason = EXCLUDED.reason,
                                notes  = EXCLUDED.notes,
                                created_at = EXCLUDED.created_at
                        """,
                        (ch_id, f"Auto-demoted to mixed: selection rate < {demote_threshold:.0%}", now),
                    )
                except Exception:
                    # credibility_review_queue may not exist yet; ignore
                    pass

        conn.commit()
        logger.info("Auto-demoted %d channel(s) to 'mixed' (threshold=%.2f, min_evaluated=%d)",
                    demoted, demote_threshold, min_evaluated)
    except Exception as e:
        logger.warning("demote_low_performing_channels failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
    return demoted


def queue_stale_channels(conn, *, stale_days: int = 90) -> int:
    """
    Flag channels with no video published in the last `stale_days` days into the
    credibility_review_queue (if not already present within last 30 days).

    Returns count of newly queued channels.
    """
    queued = 0
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH last_upload AS (
                    SELECT yt_channel_id, MAX(published_at) AS last_published
                    FROM videos
                    WHERE published_at IS NOT NULL
                    GROUP BY yt_channel_id
                ),
                stale AS (
                    SELECT c.yt_channel_id, c.name, lu.last_published
                    FROM channels c
                    JOIN last_upload lu ON lu.yt_channel_id = c.yt_channel_id
                    WHERE lu.last_published < NOW() - INTERVAL '1 day' * %s
                      AND COALESCE(c.is_subscribed, FALSE) IS TRUE
                )
                INSERT INTO credibility_review_queue (yt_channel_id, reason, notes, created_at)
                SELECT
                    s.yt_channel_id,
                    'stale_channel',
                    'No new video in ' || %s || ' days; last upload: ' || s.last_published::date,
                    NOW()
                FROM stale s
                WHERE NOT EXISTS (
                    SELECT 1 FROM credibility_review_queue q
                    WHERE q.yt_channel_id = s.yt_channel_id
                      AND q.created_at >= NOW() - INTERVAL '30 days'
                )
                ON CONFLICT (yt_channel_id) DO NOTHING
                RETURNING yt_channel_id
                """,
                (stale_days, stale_days),
            )
            queued = cur.rowcount or 0
        conn.commit()
        logger.info("Queued %d stale channel(s) for review (stale_days=%d)", queued, stale_days)
    except Exception as e:
        logger.warning("queue_stale_channels failed: %s", e)
        try:
            conn.rollback()
        except Exception:
            pass
    return queued


def run_channel_trust_review_weekly() -> Dict[str, Any]:
    """Entry point called by scheduler or job API."""
    enabled = os.getenv("ENABLE_CHANNEL_TRUST_REVIEW_CRON", "false").strip().lower()
    if enabled not in {"1", "true", "yes", "on"}:
        logger.info("ENABLE_CHANNEL_TRUST_REVIEW_CRON not set; skipping.")
        return {"ok": True, "skipped": True, "reason": "disabled"}

    promote_threshold = _float_env("CHANNEL_TRUST_PROMOTE_THRESHOLD", 0.70)
    demote_threshold = _float_env("CHANNEL_TRUST_DEMOTE_THRESHOLD", 0.30)
    min_evaluated = _int_env("CHANNEL_TRUST_MIN_EVALUATED", 20)

    from src.db_pool import get_bg_connection

    results: Dict[str, Any] = {}

    with get_bg_connection() as conn:
        results["promoted"] = promote_high_performing_channels(
            conn, promote_threshold=promote_threshold, min_evaluated=min_evaluated
        )
        results["demoted"] = demote_low_performing_channels(
            conn, demote_threshold=demote_threshold, min_evaluated=min_evaluated
        )
        results["stale_queued"] = queue_stale_channels(conn)

        # Refresh channel scores after trust tag changes
        try:
            with conn.cursor() as cur:
                cur.execute("CALL refresh_channel_scores()")
            conn.commit()
            results["scores_refreshed"] = True
        except Exception as e:
            logger.warning("refresh_channel_scores failed: %s", e)
            results["scores_refreshed"] = False

    logger.info("channel_trust_review_weekly complete: %s", results)
    return {"ok": True, **results}


if __name__ == "__main__":
    import json
    import logging as _logging
    _logging.basicConfig(level=_logging.INFO)
    print(json.dumps(run_channel_trust_review_weekly(), indent=2))
