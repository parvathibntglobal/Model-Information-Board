"""Video retention job (ours, anooj 2026-12-11): delete videos uploaded more than
VIDEO_RETENTION_DAYS (60) days ago. Users want fresh data.

Every table that references videos does so ON DELETE CASCADE (checked
2026-12-11: 20 tables, transcripts, video_texts, video_articles and topics
among them), so a deleted video takes its transcript, article and topics with
it. A video with no upload date (published_at NULL) is never deleted: a
missing date is not read as old. Its count is reported instead.

Runs from the scheduler daily at 03:45 (config.yml `video_retention_daily`;
on, like every team job, unless ENABLE_VIDEO_RETENTION_DAILY_CRON=false) or by
hand: `port/run_job.py video_retention`. Set VIDEO_RETENTION_DRY_RUN=true to
count without deleting.
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("yt.jobs.video_retention")


def run_video_retention_job(dry_run: bool | None = None) -> dict[str, Any]:
    from src.agents.lane_rules import retention_days
    from src.db_pool import get_connection

    if dry_run is None:
        dry_run = os.getenv("VIDEO_RETENTION_DRY_RUN", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
    days = retention_days()
    from psycopg.rows import tuple_row  # the team's pool hands out dict-row connections

    with get_connection() as conn:
        with conn.cursor(row_factory=tuple_row) as cur:
            cur.execute("SELECT count(*) FROM videos WHERE published_at IS NULL")
            no_date = cur.fetchone()[0]
            cur.execute(
                "SELECT yt_video_id FROM videos "
                "WHERE published_at < NOW() - make_interval(days => %s)",
                (int(days),),
            )
            old = [r[0] for r in cur.fetchall()]
            deleted = 0
            if old and not dry_run:
                cur.execute("DELETE FROM videos WHERE yt_video_id = ANY(%s)", (old,))
                deleted = cur.rowcount
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    result = {
        "retention_days": days,
        "older": len(old),
        "deleted": deleted,
        "kept_without_upload_date": no_date,
        "dry_run": dry_run,
    }
    logger.info("video_retention: %s", result)
    return result
