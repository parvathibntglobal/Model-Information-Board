import logging
from datetime import datetime, timezone, timedelta, date
from typing import Optional, Dict, Any, List, Tuple
from fastapi import APIRouter, Body, Depends, Query, HTTPException, status, BackgroundTasks
from psycopg.rows import dict_row
import yaml
import os
import re

logger = logging.getLogger("yt.api.metrics")

from src.api.models.jobs import (
    JobRunRequest, JobListRequest, MetricsRequest, ActiveJobsRequest,
    JOB_KEY_TO_INTERNAL_JOB, JOB_INTERNAL_TO_SOURCE,
    DEFAULT_SCHEDULER_TIMEZONE, JOB_STATUSES, JOB_SOURCES
)
from src.api.utils import (
    parse_iso_date, parse_iso_datetime, normalize_query_value,
    _isoformat, get_db_connection, require_auth, API_PREFIX,
    _run_job, _scheduler_lock, _scheduler, _update_cron_interval_only,
    _parse_range_token, _resolve_bucket_param, _floor_to_bucket,
    _generate_bucket_series
)
from src.auth_service import AuthenticatedUser

router = APIRouter(prefix=f"{API_PREFIX}", tags=["metrics"])

@router.get("/stats/overview")
def stats_overview(
    date_str: Optional[str] = Query(None, alias="date", description="YYYY-MM-DD"),
    auth: None = Depends(require_auth),
):
    """
    Provide daily metrics and feed summaries for dashboards.
    """
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            run_date: Optional[date] = parse_iso_date(date_str)

            # Decision counts
            sql_counts = """
                SELECT decision, COUNT(*) AS cnt
                FROM rankings
                WHERE (%s::date IS NULL OR run_date = %s::date)
                GROUP BY decision
            """
            cur.execute(sql_counts, (run_date, run_date))
            rows = cur.fetchall() or []
            decision_counts = {str(r["decision"]): int(r["cnt"]) for r in rows}

            # Ingestion runs status counts by source
            sql_runs = """
                SELECT source, status, COUNT(*) AS cnt
                FROM ingestion_runs
                WHERE (%s::timestamptz IS NULL OR started_at::date = %s::date)
                GROUP BY source, status
            """
            cur.execute(sql_runs, (run_date, run_date))
            rows2 = cur.fetchall() or []
            run_status = {}
            for r in rows2:
                src = str(r["source"])
                st = str(r["status"])
                run_status.setdefault(src, {})[st] = int(r["cnt"])

            # Fetch recap periods
            cur.execute(
                """
                SELECT id, name, days_back, sort_order
                FROM recap_periods
                ORDER BY sort_order
                """
            )
            recap_rows = cur.fetchall() or []
            recap_periods = [
                {
                    "id": int(r.get("id")),
                    "name": r.get("name"),
                    "daysBack": int(r.get("days_back")) if r.get("days_back") is not None else None,
                    "sortOrder": int(r.get("sort_order")),
                }
                for r in recap_rows
            ]

            # Fetch podcast durations
            cur.execute(
                """
                SELECT id, duration_minutes, sort_order
                FROM podcast_duration
                ORDER BY sort_order
                """
            )
            duration_rows = cur.fetchall() or []
            podcast_durations = [
                {
                    "id": int(r.get("id")),
                    "durationMinutes": int(r.get("duration_minutes")),
                    "sortOrder": int(r.get("sort_order")),
                }
                for r in duration_rows
            ]

            return {
                "date": run_date.isoformat() if run_date else None,
                "decisionCounts": decision_counts,
                "runStatus": run_status,
                "recapPeriods": recap_periods,
                "podcastDurations": podcast_durations,
            }
    finally:
        conn.close()

@router.get("/metrics/videos/statuses")
def metrics_videos_statuses(
    range: Optional[str] = Query(None, description="24h|7d|30d"),
    bucket: Optional[str] = Query(None, description="hour|day"),
    auth: None = Depends(require_auth),
):
    """
    Status totals and time series by final canonical stage only.
    Rules:
      - In-progress variants map to their stage bucket.
      - All explicit *_FAILED statuses map to FAILED.
      - NER_COMPLETED -> COMPLETED (implies all prior stages done)
      - NER_FAILED -> FAILED, NER_STARTED -> TRANSCRIBED (post-transcription but not complete)
      - COMPLETED/FAILED remain terminal.
      - SKIPPED is surfaced (final selection outcome, outside pipeline).
    """
    since_ts, range_token = _parse_range_token(range, "7d")
    bucket_val = _resolve_bucket_param(bucket, range_token)

    # Canonical keys for this endpoint (includes SKIPPED for visibility)
    CANONICAL_KEYS = [
        "NEW",
        "SELECTED",
        "SKIPPED",
        "METADATA_FETCHED",
        "DOWNLOADED",
        "DIARIZED",
        "TRANSCRIBED",
        "COMPLETED",
        "FAILED",
    ]

    STATUS_TO_BUCKET = {
        # Selection/final decision states
        "NEW": "NEW",
        "SELECTED": "SELECTED",
        "SKIPPED": "SKIPPED",

        # Metadata stage
        "METADATA_FETCHING_STARTED": "METADATA_FETCHED",
        "METADATA_FETCHED": "METADATA_FETCHED",
        "METADATA_FETCHING_FAILED": "FAILED",

        # Download stage
        "DOWNLOAD_STARTED": "DOWNLOADED",
        "DOWNLOADED": "DOWNLOADED",
        "DOWNLOAD_FAILED": "FAILED",

        # Diarization stage
        "DIARIZATION_STARTED": "DIARIZED",
        "DIARIZED": "DIARIZED",
        "DIARIZATION_FAILED": "FAILED",

        # Transcription stage
        "TRANSCRIPTION_STARTED": "TRANSCRIBED",
        "TRANSCRIBED": "TRANSCRIBED",
        "TRANSCRIPTION_FAILED": "FAILED",

        # NER stage semantics
        "NER_STARTED": None,
        "NER_COMPLETED": "COMPLETED",
        "NER_FAILED": "FAILED",

        # Terminal aggregates
        "COMPLETED": "COMPLETED",
        "FAILED": "FAILED",
    }

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Totals across all time by current status
            cur.execute(
                """
                SELECT v.status::text AS status, COUNT(*) AS cnt
                FROM videos v
                GROUP BY v.status
                """
            )
            total_rows = cur.fetchall() or []

            totals: Dict[str, int] = {k: 0 for k in CANONICAL_KEYS}
            for r in total_rows:
                st = str(r.get("status") or "").strip().upper()
                cnt = int(r.get("cnt") or 0)
                bucket_key = STATUS_TO_BUCKET.get(st)
                if bucket_key in totals:
                    totals[bucket_key] += cnt

            # Time series within range by bucket
            cur.execute(
                f"""
                SELECT date_trunc('{bucket_val}', v.updated_at) AS t,
                       v.status::text AS status,
                       COUNT(*) AS cnt
                FROM videos v
                WHERE v.updated_at >= %s
                GROUP BY 1, 2
                """,
                (since_ts,),
            )
            rows = cur.fetchall() or []

        now_utc = datetime.now(timezone.utc)
        buckets = _generate_bucket_series(since_ts, now_utc, bucket_val)

        # Build mapping: (t -> canonical_bucket -> count)
        series_map: Dict[datetime, Dict[str, int]] = {b: {k: 0 for k in CANONICAL_KEYS} for b in buckets}
        for r in rows:
            t = r["t"].astimezone(timezone.utc)
            t_key = _floor_to_bucket(t, bucket_val)
            st = str(r.get("status") or "").strip().upper()
            cnt = int(r.get("cnt") or 0)
            bucket_key = STATUS_TO_BUCKET.get(st)
            if t_key in series_map and bucket_key in series_map[t_key]:
                series_map[t_key][bucket_key] += cnt

        series: List[Dict[str, Any]] = []
        for b in buckets:
            entry: Dict[str, Any] = {
                "t": b.date().isoformat() if bucket_val == "day" else b.isoformat()
            }
            entry.update(series_map[b])
            series.append(entry)

        return {"totals": totals, "series": series}
    finally:
        conn.close()

def _normalize_cron_expression(expr: str) -> str:
    """Normalize cron expression format."""
    if not expr:
        return ""
    parts = expr.strip().split()
    if len(parts) != 5:
        return ""
    return " ".join(parts)

def _apply_db_cron_overrides(config: Dict[str, Any]) -> Dict[str, Any]:
    """Apply any cron overrides from database settings."""
    try:
        conn = get_db_connection()
    except Exception as exc:
        logger.warning("_apply_db_cron_overrides: could not get DB connection (%s), skipping", exc)
        return config
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT key, value
                FROM settings
                WHERE key LIKE 'cron_%'
                """
            )
            rows = cur.fetchall() or []
            
            for row in rows:
                key = str(row.get("key") or "")
                value = str(row.get("value") or "").strip()
                if key and value and key.startswith("cron_"):
                    job_key = key[5:]  # Remove 'cron_' prefix
                    if "jobs" in config:
                        config["jobs"][job_key] = value
                        
    finally:
        conn.close()
    return config

def _apply_global_interval_override(config: Dict[str, Any]) -> Dict[str, Any]:
    """Apply global interval override if configured."""
    try:
        conn = get_db_connection()
    except Exception as exc:
        logger.warning("_apply_global_interval_override: could not get DB connection (%s), skipping", exc)
        return config
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT value::int AS hours
                FROM settings
                WHERE key = 'CRON_REFRESH_INTERVAL_HOURS'
                  AND value ~ '^[0-9]+$'
                """
            )
            row = cur.fetchone()
            if row and row.get("hours"):
                hours = int(row["hours"])
                if hours > 0 and "jobs" in config:
                    jobs = config["jobs"]
                    for key in jobs:
                        expr = jobs.get(key)
                        if expr:
                            new_expr = _update_cron_interval_only(str(expr), hours)
                            if new_expr:
                                jobs[key] = new_expr
    finally:
        conn.close()
    return config

@router.post("/jobs/run")
def run_job(
    payload: Dict[str, Any],
    background_tasks: BackgroundTasks,
    auth: None = Depends(require_auth),
):
    """
    Trigger an ingestion job asynchronously.
    Body: { "job": "subscriptions|home|new_to_you|ai_filtered|keywords|google_serp|channel_history|keyword_performance|keyword_channel_discovery|related_channel_discovery|channel_trust_review|article_generation|auto_play|chip_rotation" }
    """
    job = str(payload.get("job") or "").strip().lower()
    if job not in {"subscriptions", "home", "new_to_you", "ai_filtered", "keywords", "google_serp", "channel_history", "keyword_performance", "keyword_channel_discovery", "related_channel_discovery", "channel_trust_review", "multi_signal_scoring", "article_generation", "auto_play", "chip_rotation"}:
        raise HTTPException(status_code=400, detail={"error": "Invalid job; use subscriptions|home|new_to_you|ai_filtered|keywords|google_serp|channel_history|keyword_performance|keyword_channel_discovery|related_channel_discovery|channel_trust_review|multi_signal_scoring|article_generation|auto_play|chip_rotation"})

    # Schedule background execution
    def _task():
        _run_job(job)

    background_tasks.add_task(_task)
    return {"accepted": True, "job": job, "queuedAt": datetime.now(timezone.utc).isoformat()}

@router.post("/jobs/run-now")
def run_job_now(
    payload: Dict[str, Any],
    auth: None = Depends(require_auth),
):
    """
    Trigger an ingestion job synchronously (immediate run, no queuing).
    Body: { "job": "subscriptions|home|new_to_you|ai_filtered|keywords|google_serp|channel_history|keyword_performance|keyword_channel_discovery|related_channel_discovery|channel_trust_review|article_generation|auto_play|chip_rotation" }
    """
    job = str(payload.get("job") or "").strip().lower()
    if job not in {"subscriptions", "home", "new_to_you", "ai_filtered", "keywords", "google_serp", "channel_history", "keyword_performance", "keyword_channel_discovery", "related_channel_discovery", "channel_trust_review", "multi_signal_scoring", "article_generation", "auto_play", "chip_rotation"}:
        raise HTTPException(status_code=400, detail={"error": "Invalid job; use subscriptions|home|new_to_you|ai_filtered|keywords|google_serp|channel_history|keyword_performance|keyword_channel_discovery|related_channel_discovery|channel_trust_review|multi_signal_scoring|article_generation|auto_play|chip_rotation"})

    return _run_job(job)

@router.get("/jobs/status")
def get_jobs_status(
    auth: None = Depends(require_auth),
):
    """
    Return status for each job type (subscriptions/home/keywords/channel_history):
      - cron expressions from config
      - last run info (startedAt, endedAt, status, counters, error)
      - aggregate totals from videos table by feedType (total/selected/watchlist/excluded)
    """
    # Collect cron expressions per internal job from config
    config = yaml.safe_load(open(os.path.join("config", "config.yml")))
    # Reflect DB cron overrides in status as well
    config = _apply_db_cron_overrides(config)
    # Apply global interval override from DB (CRON_REFRESH_INTERVAL_HOURS) after per-job overrides
    config = _apply_global_interval_override(config)
    jobs_cfg = config.get("jobs") or {}
    # Only expose daily cron entries for the 3 primary jobs
    DAILY_JOB_KEY = {
        "subscriptions": "subscriptions_daily",
        "home": "home_recs_daily",
        "new_to_you": "new_to_you_daily",
        "ai_filtered": "ai_filtered_daily",
        "keywords": "keywords_daily",
        "google_serp": "google_serp_daily",
        # Expose channel history collection when scheduled via cron (optional; may be absent in config)
        "channel_history": "channel_history_daily",
        "multi_signal_scoring": "multi_signal_scoring",
        "article_generation": "article_generation_daily",
        "auto_play": "auto_play_daily",
    }

    items: List[Dict[str, Any]] = []
    try:
        conn = get_db_connection()
    except Exception as exc:
        logger.warning("get_jobs_status: could not get DB connection (%s), returning config-only response", exc)
        # Return minimal response with just cron config, no DB stats
        # PORT FIX (2026-12-14): this read `cron_map`, which is defined nowhere
        # (ruff F821), so a missing database raised NameError here instead of
        # returning this config-only answer. The cron comes from the same config
        # lookup the normal path uses below (DAILY_JOB_KEY -> jobs_cfg).
        for job in ("subscriptions", "home", "new_to_you", "ai_filtered", "keywords", "google_serp", "channel_history", "multi_signal_scoring", "chip_rotation"):
            _key = DAILY_JOB_KEY.get(job)
            _expr = jobs_cfg.get(_key) if _key else None
            items.append({"job": job, "cron": _normalize_cron_expression(str(_expr)) if _expr is not None else None, "error": "DB connection unavailable"})
        return {"items": items}
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Expose AI‑Filtered Discovery as its own section in the response.
            # It is similar to HOME but tracked separately (distinct source token and schedule key).
            for job in ("subscriptions", "home", "new_to_you", "ai_filtered", "keywords", "google_serp", "channel_history", "multi_signal_scoring", "article_generation", "auto_play", "chip_rotation"):
                # Use a distinct source label for response; query ingestion_runs with the same token.
                if job == "ai_filtered":
                    source = "AI_FILTERED"   # for response
                    run_source = "AI_FILTERED"  # ingestion_runs now records AI runs with AI_FILTERED
                elif job == "google_serp":
                    # Expose as its own section, but reuse KEYWORDS ingestion_runs to avoid enum changes
                    source = "GOOGLE_SERP"
                    run_source = "KEYWORDS"
                elif job == "channel_history":
                    # Channel history collection uses dedicated ingestion_runs source
                    source = "CHANNEL_HISTORY"
                    run_source = "CHANNEL_HISTORY"
                elif job == "multi_signal_scoring":
                    # Multi-signal scoring doesn't use ingestion_runs — it writes to videos table directly.
                    # Build stats from videos.importance_score instead.
                    try:
                        cur.execute("""
                            SELECT COUNT(importance_score) AS scored,
                                   COUNT(*) - COUNT(importance_score) AS unscored,
                                   COUNT(CASE WHEN importance_score >= 40 THEN 1 END) AS selected_count,
                                   MAX(updated_at) AS last_updated
                            FROM videos
                            WHERE importance_score IS NOT NULL OR status::text IN ('NEW','SELECTED','SKIPPED','AI_FILTERED')
                        """)
                        ms_row = cur.fetchone() or {}
                        ms_scored = int(ms_row.get("scored") or 0)
                        ms_selected = int(ms_row.get("selected_count") or 0)
                        ms_last = ms_row.get("last_updated")
                    except Exception:
                        ms_scored = 0
                        ms_selected = 0
                        ms_last = None

                    items.append({
                        "job": job,
                        "source": "MULTI_SIGNAL_SCORING",
                        "cron": [],
                        "lastUpdatedAt": ms_last.isoformat() if ms_last else None,
                        "lastRun": None,
                        "totals": {
                            "totalVideos": ms_scored,
                            "selectedVideos": ms_selected,
                        },
                        "totalVideosCollected": ms_scored,
                        "lastRunCollectedVideos": 0,
                        "lastRunSelectedVideos": 0,
                    })
                    continue
                elif job == "article_generation":
                    # Article generation doesn't use ingestion_runs — it writes to video_articles.
                    # Stats: completed articles, pending (merged_text exists but no article), last update.
                    try:
                        cur.execute("""
                            SELECT COUNT(*) AS completed_count,
                                   MAX(updated_at) AS last_updated
                            FROM video_articles
                            WHERE status = 'completed'
                        """)
                        art_row = cur.fetchone() or {}
                        completed_count = int(art_row.get("completed_count") or 0)
                        art_last = art_row.get("last_updated")
                    except Exception:
                        completed_count = 0
                        art_last = None

                    try:
                        cur.execute("""
                            SELECT COUNT(*) AS pending_count
                            FROM video_texts vt
                            LEFT JOIN video_articles va
                                   ON va.yt_video_id = vt.yt_video_id
                            -- LANE RULE (approval step): an article of any status counts as
                            -- written; one awaiting approval is not "no article yet".
                            WHERE COALESCE(vt.merged_text, '') <> ''
                              AND va.article_id IS NULL
                        """)
                        pend_row = cur.fetchone() or {}
                        pending_count = int(pend_row.get("pending_count") or 0)
                    except Exception:
                        pending_count = 0

                    # Resolve cron from config, same as mapped jobs below
                    ag_expr = jobs_cfg.get("article_generation_daily")
                    ag_cron_list = [str(ag_expr)] if ag_expr else []

                    items.append({
                        "job": job,
                        "source": "ARTICLE_GENERATION",
                        "cron": ag_cron_list,
                        "lastUpdatedAt": art_last.isoformat() if art_last else None,
                        "lastRun": None,
                        "totals": {
                            "totalVideos": completed_count,
                            "selectedVideos": pending_count,
                        },
                        "totalVideosCollected": completed_count,
                        "lastRunCollectedVideos": 0,
                        "lastRunSelectedVideos": 0,
                    })
                    continue
                elif job == "auto_play":
                    # Auto-play stats from auto_play_log table
                    try:
                        cur.execute("""
                            SELECT COUNT(*)                                    AS total_plays,
                                   COUNT(*) FILTER (WHERE playback_verified)   AS verified,
                                   COUNT(*) FILTER (WHERE blocked)             AS blocked,
                                   COALESCE(ROUND(AVG(watch_pct)::numeric, 1), 0) AS avg_watch_pct,
                                   MAX(started_at)                             AS last_play
                            FROM auto_play_log
                        """)
                        ap_row = cur.fetchone() or {}
                        ap_total = int(ap_row.get("total_plays") or 0)
                        ap_verified = int(ap_row.get("verified") or 0)
                        ap_blocked = int(ap_row.get("blocked") or 0)
                        ap_avg_pct = float(ap_row.get("avg_watch_pct") or 0)
                        ap_last = ap_row.get("last_play")
                    except Exception:
                        ap_total = ap_verified = ap_blocked = 0
                        ap_avg_pct = 0
                        ap_last = None

                    # Candidates remaining
                    try:
                        cur.execute("""
                            SELECT COUNT(*) AS cnt
                            FROM videos v
                            WHERE v.feed_type = 'HOME'
                              AND v.status = 'SELECTED'
                              AND v.yt_video_id NOT IN (SELECT yt_video_id FROM auto_play_log)
                        """)
                        ap_candidates = int((cur.fetchone() or {}).get("cnt") or 0)
                    except Exception:
                        ap_candidates = 0

                    ap_expr = jobs_cfg.get("auto_play_daily")
                    ap_cron_list = [str(ap_expr)] if ap_expr else []

                    # Resolve nextRunAt from scheduler
                    ap_next_run: Optional[str] = None
                    try:
                        with _scheduler_lock:
                            sched = _scheduler
                        if sched:
                            ap_job = sched.get_job("auto_play:auto_play_daily")
                            if ap_job and getattr(ap_job, "next_run_time", None):
                                ap_next_run = ap_job.next_run_time.astimezone(timezone.utc).isoformat()
                    except Exception:
                        pass

                    items.append({
                        "job": job,
                        "source": "AUTO_PLAY",
                        "cron": ap_cron_list,
                        "nextRunAt": ap_next_run,
                        "lastUpdatedAt": ap_last.isoformat() if ap_last else None,
                        "lastRun": None,
                        "totals": {
                            "totalVideos": ap_total,
                            "selectedVideos": ap_candidates,
                            "verified": ap_verified,
                            "blocked": ap_blocked,
                            "avgWatchPct": ap_avg_pct,
                        },
                        "totalVideosCollected": ap_total,
                        "lastRunCollectedVideos": 0,
                        "lastRunSelectedVideos": 0,
                    })
                    continue
                elif job == "chip_rotation":
                    # Chip rotation orchestrator — picks one chip per hourly tick.
                    # Spans many chip_labels (AI / New to you / admin-approved chips), so
                    # totals are aggregated; per-chip breakdown lives under chipBreakdown.
                    try:
                        cur.execute(
                            """
                            SELECT COUNT(*) AS total_runs,
                                   COUNT(*) FILTER (WHERE status='success') AS success_runs,
                                   COUNT(*) FILTER (WHERE status='failed')  AS failed_runs,
                                   COUNT(*) FILTER (WHERE status='chip_missing') AS chip_missing_runs,
                                   COALESCE(SUM(videos_collected), 0)       AS videos_collected,
                                   MAX(finished_at)                          AS last_finished_at
                            FROM chip_rotation_runs
                            """
                        )
                        cr_row = cur.fetchone() or {}
                        cr_total = int(cr_row.get("total_runs") or 0)
                        cr_success = int(cr_row.get("success_runs") or 0)
                        cr_failed = int(cr_row.get("failed_runs") or 0)
                        cr_chip_missing = int(cr_row.get("chip_missing_runs") or 0)
                        cr_videos = int(cr_row.get("videos_collected") or 0)
                        cr_last_finished = cr_row.get("last_finished_at")
                    except Exception:
                        cr_total = cr_success = cr_failed = cr_chip_missing = cr_videos = 0
                        cr_last_finished = None

                    # Most recent ingestion_runs row tagged CHIP_ROTATION (with chip_label)
                    cr_last_run: Optional[Dict[str, Any]] = None
                    cr_last_updated: Optional[str] = None
                    try:
                        cur.execute(
                            """
                            SELECT id, chip_label, started_at, ended_at, status,
                                   counters, error_summary
                            FROM ingestion_runs
                            WHERE source::text = 'CHIP_ROTATION'
                            ORDER BY started_at DESC
                            LIMIT 1
                            """
                        )
                        ir = cur.fetchone()
                        if ir:
                            started = ir.get("started_at")
                            ended = ir.get("ended_at")
                            cr_last_run = {
                                "id": ir.get("id"),
                                "chipLabel": ir.get("chip_label"),
                                "startedAt": started.isoformat() if started else None,
                                "endedAt": ended.isoformat() if ended else None,
                                "status": ir.get("status"),
                                "counters": ir.get("counters"),
                                "error": ir.get("error_summary"),
                            }
                            dt = ended or started
                            cr_last_updated = dt.isoformat() if dt else None
                    except Exception:
                        pass

                    # Per-chip breakdown — selected/new counts grouped by chip_label
                    cr_breakdown: List[Dict[str, Any]] = []
                    try:
                        cur.execute(
                            """
                            SELECT chip_label,
                                   COUNT(*) AS runs,
                                   COUNT(*) FILTER (WHERE status::text = 'SUCCESS') AS success_runs,
                                   COUNT(*) FILTER (WHERE status::text = 'FAILED')  AS failed_runs,
                                   COALESCE(SUM(NULLIF(counters->>'selected','')::int), 0) AS selected,
                                   COALESCE(SUM(NULLIF(counters->>'new','')::int), 0)      AS new_videos,
                                   COALESCE(SUM(NULLIF(counters->>'found','')::int), 0)    AS found_videos,
                                   MAX(started_at) AS last_started_at
                            FROM ingestion_runs
                            WHERE source::text = 'CHIP_ROTATION' AND chip_label IS NOT NULL
                            GROUP BY chip_label
                            ORDER BY last_started_at DESC NULLS LAST
                            """
                        )
                        for r in (cur.fetchall() or []):
                            ls = r.get("last_started_at")
                            cr_breakdown.append({
                                "chipLabel": r.get("chip_label"),
                                "runs": int(r.get("runs") or 0),
                                "successRuns": int(r.get("success_runs") or 0),
                                "failedRuns": int(r.get("failed_runs") or 0),
                                "selected": int(r.get("selected") or 0),
                                "newVideos": int(r.get("new_videos") or 0),
                                "foundVideos": int(r.get("found_videos") or 0),
                                "lastStartedAt": ls.isoformat() if ls else None,
                            })
                    except Exception:
                        pass

                    cr_expr = jobs_cfg.get("chip_rotation_hourly")
                    cr_cron_list = [str(cr_expr)] if cr_expr else []

                    cr_next_run: Optional[str] = None
                    try:
                        with _scheduler_lock:
                            sched = _scheduler
                        if sched:
                            cr_job = sched.get_job("chip_rotation:chip_rotation_hourly")
                            if cr_job and getattr(cr_job, "next_run_time", None):
                                cr_next_run = cr_job.next_run_time.astimezone(timezone.utc).isoformat()
                    except Exception:
                        pass

                    items.append({
                        "job": job,
                        "source": "CHIP_ROTATION",
                        "cron": cr_cron_list,
                        "nextRunAt": cr_next_run,
                        "lastUpdatedAt": cr_last_updated or (
                            cr_last_finished.isoformat() if cr_last_finished else None
                        ),
                        "lastRun": cr_last_run,
                        "totals": {
                            "totalVideos": cr_videos,
                            "totalRuns": cr_total,
                            "successRuns": cr_success,
                            "failedRuns": cr_failed,
                            "chipMissingRuns": cr_chip_missing,
                        },
                        "chipBreakdown": cr_breakdown,
                        "totalVideosCollected": cr_videos,
                        "lastRunCollectedVideos": 0,
                        "lastRunSelectedVideos": 0,
                    })
                    continue
                else:
                    source = JOB_INTERNAL_TO_SOURCE.get(job, job.upper())
                    run_source = source

                # Last run from ingestion_runs
                cur.execute(
                    """
                    SELECT id, started_at, ended_at, status, counters, error_summary
                    FROM ingestion_runs
                    WHERE source = %s
                    ORDER BY started_at DESC
                    LIMIT 1
                    """,
                    (run_source,),
                )
                row = cur.fetchone()
                last_run: Optional[Dict[str, Any]] = None
                last_updated_at: Optional[str] = None
                last_run_started_dt: Optional[datetime] = None
                last_run_ended_dt: Optional[datetime] = None
                if row:
                    started_at = row.get("started_at")
                    ended_at = row.get("ended_at")
                    last_run_started_dt = started_at
                    last_run_ended_dt = ended_at
                    last_run = {
                        "id": row.get("id"),
                        "startedAt": started_at.isoformat() if started_at else None,
                        "endedAt": ended_at.isoformat() if ended_at else None,
                        "status": row.get("status"),
                        "counters": row.get("counters"),
                        "error": row.get("error_summary"),
                    }
                    dt = ended_at or started_at
                    last_updated_at = dt.isoformat() if dt else None

                # Totals and status breakdowns by feed_type (statuses sourced from DB; no hardcoded list)
                # Note: AI‑Filtered Discovery uses its own feed type label to keep it separate from HOME
                if job == "subscriptions":
                    feed_type = "SUBSCRIPTION"
                elif job == "home":
                    feed_type = "HOME"
                elif job == "ai_filtered":
                    feed_type = "AI_FILTERED"
                elif job == "channel_history":
                    feed_type = "HISTORY_COLLECTION"
                else:
                    feed_type = "KEYWORD"

                # Overall totals
                cur.execute(
                    """
                    SELECT COUNT(*) AS total
                    FROM videos v
                    WHERE v.feed_type::text = %s
                    """,
                    (feed_type,),
                )
                vrow_total = cur.fetchone() or {"total": 0}
                overall_total = int(vrow_total.get("total") or 0)

                # Overall counts by status
                cur.execute(
                    """
                    SELECT v.status::text AS status, COUNT(*) AS cnt
                    FROM videos v
                    WHERE v.feed_type::text = %s
                    GROUP BY v.status
                    """,
                    (feed_type,),
                )
                rows_status = cur.fetchall() or []
                counts_by_status: Dict[str, int] = {str(r["status"]): int(r["cnt"]) for r in rows_status}

                # Determine lastUpdatedAt: prefer latest ingestion run; else fallback to videos.updated_at max
                if last_updated_at is None:
                    cur.execute(
                        """
                        SELECT MAX(v.updated_at) AS last_updated_at
                        FROM videos v
                        WHERE v.feed_type::text = %s
                        """,
                        (feed_type,),
                    )
                    lr = cur.fetchone() or {}
                    dt = lr.get("last_updated_at")
                    last_updated_at = dt.isoformat() if isinstance(dt, datetime) else (str(dt) if dt else None)

                # Since lastUpdatedAt window (if available)
                since_block: Dict[str, Any] = {}
                since_ts: Optional[datetime] = None
                if last_updated_at:
                    try:
                        since_ts = datetime.fromisoformat(last_updated_at)
                    except Exception:
                        since_ts = None

                if since_ts is not None:
                    cur.execute(
                        """
                        SELECT COUNT(*) AS total
                        FROM videos v
                        WHERE v.feed_type::text = %s
                          AND v.updated_at >= %s
                        """,
                        (feed_type, since_ts),
                    )
                    srow_total = cur.fetchone() or {"total": 0}
                    since_total = int(srow_total.get("total") or 0)

                    cur.execute(
                        """
                        SELECT v.status::text AS status, COUNT(*) AS cnt
                        FROM videos v
                        WHERE v.feed_type::text = %s
                          AND v.updated_at >= %s
                        GROUP BY v.status
                        """,
                        (feed_type, since_ts),
                    )
                    srows = cur.fetchall() or []
                    counts_by_status_since: Dict[str, int] = {str(r["status"]): int(r["cnt"]) for r in srows}
                    since_block = {
                        "sinceAt": last_updated_at,
                        "totalVideos": since_total,
                        "countsByStatus": counts_by_status_since,
                        "selectedVideos": counts_by_status_since.get("SELECTED", 0),
                    }
                else:
                    since_block = {
                        "sinceAt": None,
                        "totalVideos": 0,
                        "countsByStatus": {},
                        "selectedVideos": 0,
                    }

                # Expose overall totals (including selectedVideos) and status map
                totals = {
                    "totalVideos": overall_total,
                    "selectedVideos": counts_by_status.get("SELECTED", 0),
                }

                # Compute last-run collected videos based on videos.updated_at within the last run window
                last_run_collected = 0
                last_run_selected_videos = 0
                if last_run_started_dt is not None:
                    # Total videos updated during the last run window
                    cur.execute(
                        """
                        SELECT COUNT(*) AS cnt
                        FROM videos v
                        WHERE v.feed_type::text = %s
                          AND v.updated_at >= %s
                          AND (%s::timestamptz IS NULL OR v.updated_at <= %s::timestamptz)
                        """,
                        (feed_type, last_run_started_dt, last_run_ended_dt, last_run_ended_dt),
                    )
                    lrrow = cur.fetchone() or {}
                    last_run_collected = int(lrrow.get("cnt") or 0)

                    # Counts by status during the last run window (no hardcoded statuses; derive from DB)
                    cur.execute(
                        """
                        SELECT v.status::text AS status, COUNT(*) AS cnt
                        FROM videos v
                        WHERE v.feed_type::text = %s
                          AND v.updated_at >= %s
                          AND (%s::timestamptz IS NULL OR v.updated_at <= %s::timestamptz)
                        GROUP BY v.status
                        """,
                        (feed_type, last_run_started_dt, last_run_ended_dt, last_run_ended_dt),
                    )
                    lr_status_rows = cur.fetchall() or []
                    lr_counts_by_status: Dict[str, int] = {str(r["status"]): int(r["cnt"]) for r in lr_status_rows}
                    last_run_selected_videos = lr_counts_by_status.get("SELECTED", 0)

                # Only expose daily cron for each job
                daily_cfg_key = DAILY_JOB_KEY.get(job)
                cron_exprs: List[str] = []
                if daily_cfg_key:
                    expr = jobs_cfg.get(daily_cfg_key)
                    cron_val = _normalize_cron_expression(str(expr)) if expr is not None else ""
                    if cron_val:
                        cron_exprs = [cron_val]

                # Compute nextRunAt from scheduler (if available)
                next_run_at: Optional[str] = None
                try:
                    with _scheduler_lock:
                        sched = _scheduler
                    if sched and daily_cfg_key:
                        job_id = f"{job}:{daily_cfg_key}"
                        j = sched.get_job(job_id)
                        if j and getattr(j, "next_run_time", None):
                            nrt = j.next_run_time
                            try:
                                next_run_at = nrt.astimezone(timezone.utc).isoformat()  # type: ignore[attr-defined]
                            except Exception:
                                next_run_at = str(nrt)
                except Exception:
                    next_run_at = None

                items.append(
                    {
                        "job": job,
                        "source": source,
                        "cron": cron_exprs,
                        "nextRunAt": next_run_at,
                        "lastUpdatedAt": last_updated_at,
                        "lastRun": last_run,
                        "totals": totals,
                        "countsByStatus": counts_by_status,
                        "since": since_block,
                        "totalVideosCollected": overall_total,
                        "lastRunCollectedVideos": last_run_collected,
                        "lastRunSelectedVideos": last_run_selected_videos,
                    }
                )
            return {"items": items}
    finally:
        conn.close()

@router.get("/jobs/active")
def jobs_active(
    stage: Optional[str] = Query(None, description="DOWNLOADED|DIARIZED|TRANSCRIBED"),
    limit: int = Query(100, ge=1, le=500),
    auth: None = Depends(require_auth),
):
    ALLOWED = {"DOWNLOADED", "DIARIZED", "TRANSCRIBED"}
    stages: List[str]
    stage_norm = normalize_query_value(stage)
    if stage_norm:
        stage_norm = stage_norm.upper()
        if stage_norm not in ALLOWED:
            raise HTTPException(status_code=400, detail={"error": "Invalid 'stage'. Use DOWNLOADED|DIARIZED|TRANSCRIBED"})
        stages = [stage_norm]
    else:
        stages = sorted(list(ALLOWED))

    since_active = datetime.now(timezone.utc) - timedelta(hours=6)
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT v.yt_video_id AS "videoId",
                       v.status::text AS "stage",
                       v.updated_at AS "startedAt"
                FROM videos v
                WHERE v.status::text = ANY(%s)
                  AND v.updated_at >= %s
                ORDER BY v.updated_at DESC
                LIMIT %s
                """,
                (stages, since_active, limit),
            )
            rows = cur.fetchall() or []
        items = []
        for r in rows:
            started_at = r.get("startedAt")
            items.append({
                "jobId": f"{r['stage']}:{r['videoId']}",
                "videoId": r["videoId"],
                "stage": r["stage"],
                "startedAt": started_at.isoformat() if started_at else None,
                "progress": 0.0,
                "etaSec": 0,
            })
        return {"items": items}
    finally:
        conn.close()

@router.get("/jobs/queue-depth")
def jobs_queue_depth(auth: None = Depends(require_auth)):
    STAGES = ["METADATA_FETCHED", "DOWNLOADED", "DIARIZED", "TRANSCRIBED"]
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT v.status::text AS status, COUNT(*) AS cnt
                FROM videos v
                WHERE v.status::text = ANY(%s)
                GROUP BY v.status
                """,
                (STAGES,),
            )
            rows = cur.fetchall() or []
        per_stage = {s: 0 for s in STAGES}
        for r in rows:
            per_stage[str(r["status"])] = int(r["cnt"])
        total_queued = sum(per_stage.values())
        return {"perStage": per_stage, "totalQueued": total_queued}
    finally:
        conn.close()


@router.get("/metrics/videos/funnel")
def metrics_videos_funnel(
    range: Optional[str] = Query(None, description="7d (default)"),
    auth: None = Depends(require_auth),
):
    """
    Funnel counts by final canonical stage only.
    Status-to-stage rules:
      - In-progress variants map to their stage bucket.
      - All explicit *_FAILED statuses map to FAILED.
      - NER_COMPLETED -> COMPLETED (implies all prior stages done)
      - NER_FAILED -> FAILED, NER_STARTED -> TRANSCRIBED (post-transcription but not complete)
      - COMPLETED/FAILED remain terminal.
    """
    since_ts, _ = _parse_range_token(range, "7d")

    INCLUDE_KEYS = [
        "NEW",
        "SELECTED",
        "METADATA_FETCHED",
        "DOWNLOADED",
        "DIARIZED",
        "TRANSCRIBED",
        "COMPLETED",
        "FAILED",
    ]

    STATUS_TO_BUCKET = {
        # Selection
        "NEW": "NEW",
        "SELECTED": "SELECTED",

        # Metadata stage
        "METADATA_FETCHING_STARTED": "METADATA_FETCHED",
        "METADATA_FETCHED": "METADATA_FETCHED",
        "METADATA_FETCHING_FAILED": "FAILED",

        # Download stage
        "DOWNLOAD_STARTED": "DOWNLOADED",
        "DOWNLOADED": "DOWNLOADED",
        "DOWNLOAD_FAILED": "FAILED",

        # Diarization stage
        "DIARIZATION_STARTED": "DIARIZED",
        "DIARIZED": "DIARIZED",
        "DIARIZATION_FAILED": "FAILED",

        # Transcription stage
        "TRANSCRIPTION_STARTED": "TRANSCRIBED",
        "TRANSCRIBED": "TRANSCRIBED",
        "TRANSCRIPTION_FAILED": "FAILED",

        # NER stage semantics
        "NER_STARTED": None,          # downstream of transcription but not complete
        "NER_COMPLETED": "COMPLETED", # implies all prior stages completed
        "NER_FAILED": "FAILED",

        # Terminal aggregates
        "COMPLETED": "COMPLETED",
        "FAILED": "FAILED",
    }

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT v.status::text AS status, COUNT(*) AS cnt
                FROM videos v
                WHERE v.updated_at >= %s
                GROUP BY v.status
                """,
                (since_ts,),
            )
            rows = cur.fetchall() or []
    finally:
        conn.close()

    # Aggregate into canonical buckets, counting each video once by its current/final status
    result: Dict[str, int] = {k: 0 for k in INCLUDE_KEYS}
    for r in rows:
        st = str(r.get("status") or "").strip().upper()
        cnt = int(r.get("cnt") or 0)
        bucket = STATUS_TO_BUCKET.get(st)
        if bucket in result:
            result[bucket] += cnt

    return result


@router.get("/errors/top-types")
def errors_top_types(
    range: Optional[str] = Query(None, description="7d default"),
    auth: None = Depends(require_auth),
):
    """
    Top error types extracted from ingestion_runs.error_summary within time window.
    Returns: { items: [ { type, count } ] }
    """
    since_ts, _ = _parse_range_token(range, "7d")

    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT error_summary
                FROM ingestion_runs
                WHERE error_summary IS NOT NULL
                  AND started_at >= %s
                """,
                (since_ts,),
            )
            rows = cur.fetchall() or []
    finally:
        conn.close()

    counts: Dict[str, int] = {}
    pattern = re.compile(r"[A-Z][A-Z0-9_]{2,}")
    for r in rows:
        summary = str(r.get("error_summary") or "")
        m = pattern.search(summary)
        key = m.group(0) if m else "OTHER"
        counts[key] = counts.get(key, 0) + 1

    items = [{"type": k, "count": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {"items": items}

@router.get("/metrics/videos/collected")
def metrics_videos_collected(
    range: Optional[str] = Query(None, description="30d default"),
    bucket: str = Query("day", pattern="^(day)$", description="Only 'day' supported"),
    auth: None = Depends(require_auth),
):
    """
    Daily count of videos collected (by created_at or updated_at when created_at is null).
    Returns: { series: [ { t: 'YYYY-MM-DD', count: N } ] }
    """
    since_ts, _ = _parse_range_token(range, "30d")
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT date_trunc('day', COALESCE(v.created_at, v.updated_at)) AS t,
                       COUNT(*) AS cnt
                FROM videos v
                WHERE COALESCE(v.created_at, v.updated_at) >= %s
                GROUP BY 1
                """,
                (since_ts,),
            )
            rows = cur.fetchall() or []
        now_utc = datetime.now(timezone.utc)
        days = _generate_bucket_series(since_ts, now_utc, "day")
        mp: Dict[str, int] = {d.date().isoformat(): 0 for d in days}
        for r in rows:
            key = r["t"].date().isoformat()
            mp[key] = int(r["cnt"])
        series = [{"t": k, "count": v} for k, v in sorted(mp.items())]
        return {"series": series}
    finally:
        conn.close()

@router.get("/metrics/videos/stage-transitions")
def metrics_videos_stage_transitions(
    range: Optional[str] = Query(None, description="30d default"),
    bucket: str = Query("day", pattern="^(day)$", description="Only 'day' supported"),
    auth: None = Depends(require_auth),
):
    """
    Daily counts by exact video status (all enum values), based on updated_at.
    Returns: { series: [ { t: 'YYYY-MM-DD', STATUS1: n, STATUS2: n, ... } ] }
    """
    since_ts, _ = _parse_range_token(range, "30d")
    conn = get_db_connection()
    try:
        statuses: List[str] = []
        with conn.cursor(row_factory=dict_row) as cur:
            # Load all possible statuses from enum table to keep keys stable
            cur.execute("SELECT status::text AS status FROM video_statuses ORDER BY status")
            statuses = [str(r["status"]) for r in (cur.fetchall() or [])]

            cur.execute(
                """
                SELECT date_trunc('day', v.updated_at) AS t,
                       v.status::text AS status,
                       COUNT(*) AS cnt
                FROM videos v
                WHERE v.updated_at >= %s
                GROUP BY 1, 2
                """,
                (since_ts,),
            )
            rows = cur.fetchall() or []

        now_utc = datetime.now(timezone.utc)
        days = _generate_bucket_series(since_ts, now_utc, "day")
        series_map: Dict[str, Dict[str, int]] = {d.date().isoformat(): {s: 0 for s in statuses} for d in days}
        for r in rows:
            key = r["t"].date().isoformat()
            series_map.setdefault(key, {s: 0 for s in statuses})
            series_map[key][str(r["status"])] = int(r["cnt"])

        series: List[Dict[str, Any]] = []
        for day_key in sorted(series_map.keys()):
            entry = {"t": day_key}
            entry.update(series_map[day_key])
            series.append(entry)
        return {"series": series}
    finally:
        conn.close()

@router.get("/metrics/videos/success-failure")
def metrics_videos_success_failure(
    range: Optional[str] = Query(None, description="30d default"),
    bucket: str = Query("day", pattern="^(day)$", description="Only 'day' supported"),
    auth: None = Depends(require_auth),
):
    """
    Daily COMPLETED vs FAILED counts and overall successRate in the range.
    Returns: { series: [ { t, COMPLETED, FAILED } ], successRate }
    """
    since_ts, _ = _parse_range_token(range, "30d")
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            # Per-day series
            cur.execute(
                """
                SELECT date_trunc('day', v.updated_at) AS t,
                       v.status::text AS status,
                       COUNT(*) AS cnt
                FROM videos v
                WHERE v.updated_at >= %s
                  AND v.status IN ('COMPLETED'::video_status, 'FAILED'::video_status)
                GROUP BY 1, 2
                """,
                (since_ts,),
            )
            rows = cur.fetchall() or []

            # Overall totals for successRate
            cur.execute(
                """
                SELECT v.status::text AS status, COUNT(*) AS cnt
                FROM videos v
                WHERE v.updated_at >= %s
                  AND v.status IN ('COMPLETED'::video_status, 'FAILED'::video_status)
                GROUP BY v.status
                """,
                (since_ts,),
            )
            totals_rows = cur.fetchall() or []

        now_utc = datetime.now(timezone.utc)
        days = _generate_bucket_series(since_ts, now_utc, "day")
        mp: Dict[str, Dict[str, int]] = {d.date().isoformat(): {"COMPLETED": 0, "FAILED": 0} for d in days}
        for r in rows:
            key = r["t"].date().isoformat()
            st = str(r["status"])
            if st in mp.get(key, {}):
                mp[key][st] = int(r["cnt"])
        series = [{"t": k, "COMPLETED": v["COMPLETED"], "FAILED": v["FAILED"]} for k, v in sorted(mp.items())]

        total_completed = 0
        total_failed = 0
        for r in totals_rows:
            if str(r["status"]) == "COMPLETED":
                total_completed = int(r["cnt"])
            elif str(r["status"]) == "FAILED":
                total_failed = int(r["cnt"])
        denom = total_completed + total_failed
        success_rate = (float(total_completed) / float(denom)) if denom > 0 else 0.0

        return {"series": series, "successRate": success_rate}
    finally:
        conn.close()

@router.get("/metrics/pipeline/e2e-latency")
def metrics_pipeline_e2e_latency(
    range: Optional[str] = Query(None, description="30d default"),
    auth: None = Depends(require_auth),
):
    """
    Distribution percentiles (p50/p95/p99, seconds) of (updated_at - created_at) for COMPLETED videos.
    Returns: { p50Sec, p95Sec, p99Sec }
    """
    since_ts, _ = _parse_range_token(range, "30d")
    conn = get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT
                  percentile_disc(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (v.updated_at - v.created_at))) AS p50,
                  percentile_disc(0.95) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (v.updated_at - v.created_at))) AS p95,
                  percentile_disc(0.99) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (v.updated_at - v.created_at))) AS p99
                FROM videos v
                WHERE v.status = 'COMPLETED'::video_status
                  AND v.created_at IS NOT NULL
                  AND v.updated_at IS NOT NULL
                  AND v.created_at >= %s
                """,
                (since_ts,),
            )
            row = cur.fetchone() or {}
        def _as_int(x: Any) -> int:
            try:
                return int(float(x))
            except Exception:
                return 0
        return {
            "p50Sec": _as_int(row.get("p50")),
            "p95Sec": _as_int(row.get("p95")),
            "p99Sec": _as_int(row.get("p99")),
        }
    finally:
        conn.close()
