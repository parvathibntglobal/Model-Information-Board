"""
SRT backfill cron — closes the feed-type SRT coverage gaps.

Today only SUBSCRIPTION / HOME / NEW_TO_YOU (LLM path) and AI_PIS_SEARCH (M3)
videos get an SRT downloaded around collection time. AI_FILTERED, KEYWORD,
HISTORY_COLLECTION, and chip-rotation auto-select branches collect videos with
no SRT step at all. This cron fills the gap by scanning recent rows that have
no ``videos.srt_path`` and pulling SRT in a paced batch.

Order per video (matches M3's preference): RapidAPI ``/get_transcript`` first
(no IP exposure), yt-dlp fallback (uses the global ``batch`` throttle bucket
and the 429 circuit breaker in ``src/services/srt_throttle.py``).

On success, ``videos.srt_path`` is set and — if SRT_BACKFILL_RUN_PROCESSOR is
true (default) — ``TranscriptProcessor.process_video()`` runs so cleaned
subtitles + ``transcripts.subtitle`` rows materialise for AI_FILTERED / KEYWORD
/ HISTORY rows that today never see the processor.

Schedule via ``config/config.yml`` (env: ``SRT_BACKFILL_CRON``); disable with
``ENABLE_SRT_BACKFILL_CRON=false`` or ``SRT_BACKFILL_ENABLED=false``.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from src.settings_provider import get_setting_value  # type: ignore
except Exception:
    get_setting_value = lambda key, default=None: os.getenv(key, default)  # type: ignore

from src.jobs._cron_run_recorder import record_cron_run
from src.agents.skip_audit import CANDIDATE_STATUS_SQL, draw as _draw_skip_sample  # LANE RULE (#748 point 2)


_logger = logging.getLogger("yt.srt_backfill_cron")


# Once-per-process S3 upload guard
_SB_S3_ATTEMPTED = False


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _jsonl_base_dir() -> str:
    return os.getenv("SRT_BACKFILL_CRON_LOG_DIR", "logs/srt_backfill_cron")


def _date_str(d: Optional[datetime] = None) -> str:
    return (d or datetime.now()).strftime("%Y-%m-%d")


def _daily_log_path(date: Optional[datetime] = None) -> str:
    base = Path(_jsonl_base_dir())
    base.mkdir(parents=True, exist_ok=True)
    return str(base / f"{_date_str(date)}.jsonl")


def _maybe_upload_previous_daily_log_to_s3() -> None:
    global _SB_S3_ATTEMPTED
    if _SB_S3_ATTEMPTED:
        return
    _SB_S3_ATTEMPTED = True
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_SRT_BACKFILL_CRON_LOGS_PREFIX", "logs/srt_backfill_cron") or "logs/srt_backfill_cron").strip("/")
    local_dir = _jsonl_base_dir()
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        yday = datetime.now() - timedelta(days=1)
        local_path = os.path.join(local_dir, f"{_date_str(yday)}.jsonl")
        if not os.path.isfile(local_path):
            return
        key = f"{prefix}/{_date_str(yday)}.jsonl"
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if (os.getenv("S3_SET_PUBLIC_READ", "false").strip().lower() in {"1", "true", "yes", "on"}):
            extra["ACL"] = "public-read"
        try:
            s3.upload_file(local_path, bucket, key, ExtraArgs=extra)
            if os.getenv("DELETE_LOCAL_SRT_BACKFILL_CRON_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}:
                try:
                    os.remove(local_path)
                except Exception:
                    pass
        except Exception:
            _logger.debug("S3 upload for srt_backfill_cron daily log failed", exc_info=True)
    except Exception:
        pass


def _jsonl_log(obj: Dict[str, Any]) -> None:
    try:
        _maybe_upload_previous_daily_log_to_s3()
    except Exception:
        pass
    path = _daily_log_path()
    try:
        obj = dict(obj)
        obj.setdefault("time", _now_utc_iso())
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        try:
            _logger.debug("Failed writing JSONL log line", exc_info=True)
        except Exception:
            pass


def _bump(counter: Dict[str, int], key: str) -> None:
    counter[key] = int(counter.get(key, 0)) + 1


def _bool(key: str, default: bool) -> bool:
    raw = get_setting_value(key, None)
    if raw is None:
        raw = os.getenv(key)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _int(key: str, default: int) -> int:
    raw = get_setting_value(key, None)
    if raw is None:
        raw = os.getenv(key)
    try:
        return int(str(raw).strip()) if raw is not None and str(raw).strip() != "" else default
    except Exception:
        return default


def _select_candidates(batch_size: int, lookback_days: int) -> List[Dict[str, Any]]:
    """Find recent videos with no SRT yet, with tiered retry to avoid hammering stale failures.

    Filters mirror the transcription cron's defensive gates:
    - non-live, duration in [MIN_VIDEO_DURATION_SEC, MAX_VIDEO_DURATION_SEC]
    - excludes SKIPPED / REJECTED / NEW
    - selection_status not SKIPPED / REJECTED (chip-misfire backfill writes here)

    Tiered retry schedule (uses `videos.srt_attempt_count` + `last_srt_attempt_at`):
      - 0 attempts (never tried)        → always eligible
      - 1-3 attempts                    → re-eligible after 9 minutes
      - 4-6 attempts                    → re-eligible after 6 hours
      - 7-13 attempts                   → re-eligible after 24 hours
      - 14+ attempts                    → permanently exhausted (excluded)
    Lookback window (14d) still applies as the outer cap.

    Fresh videos are ordered first so we always rescue new content fastest.
    """
    try:
        min_dur = _int("MIN_VIDEO_DURATION_SEC", 600)
        max_dur = _int("MAX_VIDEO_DURATION_SEC", 12600)
    except Exception:
        min_dur, max_dur = 600, 12600
    if min_dur < 0:
        min_dur = 0
    if max_dur <= 0:
        max_dur = 10**9

    rows: List[Dict[str, Any]] = []
    try:
        from src.db_pool import get_bg_connection
        from psycopg.rows import dict_row  # type: ignore
        with get_bg_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"""
                    SELECT v.yt_video_id, v.feed_type, v.watch_url,
                           COALESCE(v.srt_attempt_count, 0) AS srt_attempt_count
                    FROM videos v
                    WHERE (v.srt_path IS NULL OR v.srt_path = '')
                      AND v.yt_video_id IS NOT NULL
                      AND COALESCE(v.is_live, FALSE) = FALSE
                      AND COALESCE(v.raw_payload->>'isLive', 'false') NOT IN ('true','1','yes','live')
                      AND COALESCE(v.duration_sec, 0) BETWEEN %s AND %s
                      -- LANE RULE (#748 point 2): not SKIPPED/REJECTED/NEW, OR a
                      -- SKIPPED video drawn for the sample (src/agents/skip_audit.py)
                      AND {CANDIDATE_STATUS_SQL}
                      AND v.created_at > NOW() - (%s || ' days')::interval
                      AND COALESCE(v.srt_attempt_count, 0) < 14   -- not exhausted
                      AND (
                            v.last_srt_attempt_at IS NULL                                          -- never tried
                         OR (COALESCE(v.srt_attempt_count,0) <= 3  AND v.last_srt_attempt_at < NOW() - INTERVAL '9 minutes')
                         OR (COALESCE(v.srt_attempt_count,0) BETWEEN 4 AND 6  AND v.last_srt_attempt_at < NOW() - INTERVAL '6 hours')
                         OR (COALESCE(v.srt_attempt_count,0) BETWEEN 7 AND 13 AND v.last_srt_attempt_at < NOW() - INTERVAL '24 hours')
                      )
                    -- Order: never-attempted first (NULLS FIRST), then by recency.
                    ORDER BY v.last_srt_attempt_at ASC NULLS FIRST,
                             COALESCE(v.published_at, v.created_at) DESC NULLS LAST
                    LIMIT %s
                    """,
                    (int(min_dur), int(max_dur), str(int(lookback_days)), int(batch_size)),
                )
                for r in cur.fetchall() or []:
                    rows.append({
                        "yt_video_id": r.get("yt_video_id"),
                        "feed_type": r.get("feed_type"),
                        "watch_url": r.get("watch_url"),
                        "srt_attempt_count": int(r.get("srt_attempt_count") or 0),
                    })
    except Exception:
        _logger.exception("srt_backfill_cron: candidate selection failed")
    return rows


def _record_srt_attempt(yt_video_id: str) -> None:
    """Bump srt_attempt_count + set last_srt_attempt_at. Called once per fetch attempt."""
    if not yt_video_id:
        return
    try:
        from src.db_pool import get_bg_connection
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE videos
                       SET srt_attempt_count = COALESCE(srt_attempt_count, 0) + 1,
                           last_srt_attempt_at = NOW()
                     WHERE yt_video_id = %s
                    """,
                    (yt_video_id,),
                )
            conn.commit()
    except Exception:
        _logger.debug("srt_backfill_cron: failed to record attempt for %s", yt_video_id, exc_info=True)


def _persist_srt_path(yt_video_id: str, srt_path: str) -> None:
    try:
        from src.db_pool import get_bg_connection
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE videos
                       SET srt_path = %s,
                           updated_at = NOW()
                     WHERE yt_video_id = %s
                    """,
                    (srt_path, yt_video_id),
                )
            conn.commit()
    except Exception:
        _logger.exception("srt_backfill_cron: failed to persist srt_path for %s", yt_video_id)


def _fetch_srt(yt_video_id: str) -> tuple[Optional[str], Optional[str], Dict[str, Any]]:
    """Thin wrapper over ``src.agents.srt_fetcher.fetch_srt`` for backwards compat.

    Three tiers (no yt-dlp): RapidAPI ``/get_transcript`` → ``youtube-transcript-api``
    anonymous → ``youtube-transcript-api`` with cookies. See `srt_fetcher` for details.

    Success: ``(srt_path, None, {"source": "cache|s3|rapidapi|transcript_api|transcript_api_cookies"})``
    Failure: ``(None, reason, {...})``
    """
    from src.agents.srt_fetcher import fetch_srt as _fetch
    return _fetch(yt_video_id)


def _maybe_run_processor(yt_video_id: str) -> None:
    """Run TranscriptProcessor so AI_FILTERED / KEYWORD / HISTORY rows also
    produce cleaned_subtitles and transcripts.subtitle (matching the selector
    flow). Disabled by setting SRT_BACKFILL_RUN_PROCESSOR=false."""
    if not _bool("SRT_BACKFILL_RUN_PROCESSOR", True):
        return
    try:
        from src.transcript_processor import TranscriptProcessor
        out_dir = get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads"
        cleaned_dir = get_setting_value("CLEANED_SUBTITLES_DIR", "cleaned_subtitles") or "cleaned_subtitles"
        processor = TranscriptProcessor(subtitle_dir=str(out_dir), cleaned_dir=str(cleaned_dir))
        processor.process_video(yt_video_id)
    except Exception:
        _logger.debug("srt_backfill_cron: TranscriptProcessor failed for %s", yt_video_id, exc_info=True)


def _maybe_generate_srt_article(yt_video_id: str) -> bool:
    """Generate the SRT-derived stop-gap article for ``yt_video_id``.

    Skips silently when:
    - SRT_BACKFILL_GENERATE_ARTICLE is false
    - the agent itself decides to skip (transcription article exists, etc.)

    Returns True if a new SRT article was written, False otherwise.
    """
    if not _bool("SRT_BACKFILL_GENERATE_ARTICLE", True):
        return False
    try:
        import asyncio
        from src.agents.srt_article_generation_agent import generate_srt_article_for_video
        result = asyncio.run(generate_srt_article_for_video(yt_video_id))
        return bool(result and result.get("ok") and not result.get("skipped"))
    except Exception:
        _logger.debug("srt_backfill_cron: SRT article generation failed for %s", yt_video_id, exc_info=True)
        return False


def _read_srt_text_for_video(yt_video_id: str) -> Optional[str]:
    """Best-effort read of the cleaned SRT text for a video. Used to feed the
    system_topic + category classifiers without touching ``video_texts.merged_text``
    (the diarization path's authoritative field). Returns None when no SRT
    is reachable locally or in S3."""
    try:
        from pathlib import Path as _P
        out_dir = _P(get_setting_value("AUDIO_DOWNLOAD_DIR", "downloads") or "downloads")
        candidate = out_dir / f"{yt_video_id}.srt"
        if not candidate.is_file() or candidate.stat().st_size < 200:
            try:
                from src.services.srt_storage import fetch_srt_from_s3
                rehydrated = fetch_srt_from_s3(yt_video_id, out_dir)
                if rehydrated:
                    candidate = _P(rehydrated)
            except Exception:
                pass
        if not candidate.is_file() or candidate.stat().st_size < 200:
            return None

        # Reuse the in-place SRT-text reader that strips timestamps + sequence
        # numbers (kept local to the agent module so we don't import the AI PIS
        # module from a cron file).
        from src.agents.srt_article_generation_agent import _read_srt_text
        text = _read_srt_text(str(candidate))
        return text or None
    except Exception:
        _logger.debug("srt_backfill_cron: could not read SRT for %s", yt_video_id, exc_info=True)
        return None


def _maybe_classify_video(yt_video_id: str) -> None:
    """Map the video to existing system_topics + feed_categories using the
    SRT text. Both calls are gated by individual settings and are resilient —
    a failure on one path never blocks the other.

    These run AFTER ``_maybe_generate_srt_article`` so the article surface is
    written first. The classifier outputs are pure metadata used by feed
    filters (``video_system_topic_mappings``) and card display
    (``video_texts.categories_csv``); they do not touch the article body.
    """
    if not _bool("SRT_BACKFILL_RUN_CLASSIFIERS", True):
        return

    srt_text = _read_srt_text_for_video(yt_video_id)
    if not srt_text:
        _logger.info("srt_backfill_cron: no SRT text for classifiers (%s)", yt_video_id)
        return

    # System-topic classifier — uses summary_override so we never write the
    # SRT text into video_texts.merged_text (which is the diarization path's
    # authoritative slot and would mask its later overwrite if we did).
    if _bool("SRT_BACKFILL_RUN_SYSTEM_TOPIC", True):
        try:
            from src.system_topic_classifier import classify_video_system_topics
            res = classify_video_system_topics(
                yt_video_id,
                summary_override=srt_text,
                key_insights_override="",
            )
            mapped = (res or {}).get("mapped") or []
            _logger.info(
                "srt_backfill_cron: system_topic classifier %s -> mapped=%d, suggested=%d",
                yt_video_id, len(mapped), len((res or {}).get("suggested") or []),
            )
        except Exception:
            _logger.exception("srt_backfill_cron: system_topic classifier failed for %s", yt_video_id)

    # Video-level category classifier — writes joined names to
    # video_texts.categories_csv (display only). The ?category= query filter
    # joins via topics → topic_categories which still has no row for SRT-only
    # videos; that gap is intentional, see the plan.
    if _bool("SRT_BACKFILL_RUN_CATEGORY", True):
        try:
            from src.category_classifier import classify_video_to_categories
            # Pull the title once; the function expects it explicitly.
            from src.db_pool import get_bg_connection
            from psycopg.rows import dict_row  # type: ignore
            title = ""
            with get_bg_connection() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute("SELECT title FROM videos WHERE yt_video_id = %s", (yt_video_id,))
                    row = cur.fetchone()
                    title = (row or {}).get("title") or ""
            ids = classify_video_to_categories(
                yt_video_id,
                title=title,
                summary=srt_text,
                auto_create=False,
            )
            _logger.info(
                "srt_backfill_cron: category classifier %s -> %d categories",
                yt_video_id, len(ids),
            )
        except Exception:
            _logger.exception("srt_backfill_cron: category classifier failed for %s", yt_video_id)


def _select_articleless_candidates(batch_size: int, lookback_days: int) -> List[Dict[str, Any]]:
    """Second pass: rows that already have srt_path but lack any article.

    Covers two cases:
    1. Videos collected before this feature shipped (have SRT but no article).
    2. Videos whose first article-generation attempt failed transiently.

    Filters mirror ``_select_candidates`` for status / duration / live, plus
    the explicit ``NOT EXISTS`` against ``video_articles`` so we don't burn
    LLM cost on videos that already got either article kind.
    """
    try:
        min_dur = _int("MIN_VIDEO_DURATION_SEC", 600)
        max_dur = _int("MAX_VIDEO_DURATION_SEC", 12600)
    except Exception:
        min_dur, max_dur = 600, 12600
    if min_dur < 0:
        min_dur = 0
    if max_dur <= 0:
        max_dur = 10**9

    rows: List[Dict[str, Any]] = []
    try:
        from src.db_pool import get_bg_connection
        from psycopg.rows import dict_row  # type: ignore
        with get_bg_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"""
                    SELECT v.yt_video_id, v.feed_type
                    FROM videos v
                    WHERE v.srt_path IS NOT NULL
                      AND v.srt_path <> ''
                      AND v.yt_video_id IS NOT NULL
                      AND COALESCE(v.is_live, FALSE) = FALSE
                      AND COALESCE(v.duration_sec, 0) BETWEEN %s AND %s
                      -- LANE RULE (#748 point 2): the same status rule as captions
                      AND {CANDIDATE_STATUS_SQL}
                      AND v.created_at > NOW() - (%s || ' days')::interval
                      -- LANE RULE (approval step, anooj 2026-12-11): an article of ANY
                      -- status counts, so a pending one awaiting approval, or a
                      -- rejected one, is not written again on every run.
                      AND NOT EXISTS (
                          SELECT 1 FROM video_articles va
                           WHERE va.yt_video_id = v.yt_video_id
                      )
                    ORDER BY COALESCE(v.published_at, v.created_at) DESC NULLS LAST
                    LIMIT %s
                    """,
                    (int(min_dur), int(max_dur), str(int(lookback_days)), int(batch_size)),
                )
                for r in cur.fetchall() or []:
                    rows.append({"yt_video_id": r.get("yt_video_id"), "feed_type": r.get("feed_type")})
    except Exception:
        _logger.exception("srt_backfill_cron: articleless candidate selection failed")
    return rows


def run_srt_backfill_cron() -> Dict[str, Any]:
    """Cron entrypoint. Pulls SRT for a paced batch of recent rows that lack one."""
    if not _bool("SRT_BACKFILL_ENABLED", True):
        _logger.info("srt_backfill_cron: disabled via SRT_BACKFILL_ENABLED")
        _jsonl_log({"event": "cron", "status": "DISABLED", "message": "SRT_BACKFILL_ENABLED is false"})
        return {"ok": False, "reason": "disabled"}

    batch_size = max(1, _int("SRT_BACKFILL_BATCH_SIZE", 3))
    lookback_days = max(1, _int("SRT_BACKFILL_LOOKBACK_DAYS", 14))

    with record_cron_run("srt_backfill") as run_ctx:
        # LANE RULE (#748 review point 2): every SKIPPED video gets its one
        # equal-chance draw BEFORE candidates are picked, so a drawn one is
        # among them. Not caught: a failed draw stops the job, because captions
        # without the sample would gate on an unmeasured check (rule 8).
        from src.db_pool import get_bg_connection
        with get_bg_connection() as _conn:
            skip_draw = _draw_skip_sample(_conn)
        _logger.info("srt_backfill_cron: skip sample %s", skip_draw)
        run_ctx["counters"].update({
            "skip_sample_batch": skip_draw["batch"],
            "skip_sample_drawn": skip_draw["drawn"],
        })
        candidates = _select_candidates(batch_size=batch_size, lookback_days=lookback_days)

        run_ctx["counters"].update({
            "srt_batch_size": batch_size,
            "lookback_days": lookback_days,
            "srt_candidates": len(candidates),
            "srt_filled": 0,
            "srt_failed": 0,
            "srt_fail_reasons": {},
            "article_candidates": 0,
            "article_attempted": 0,
            "articles_written": 0,
            "article_errors": 0,
            "elapsed_sec": 0,
        })

        if not candidates:
            _logger.info("srt_backfill_cron: no candidates found")
            _jsonl_log({"event": "cron", "status": "NO_SRT_CANDIDATES"})
            # Still run articleless pass below — return path handled there.

        _jsonl_log({
            "event": "cron",
            "status": "STARTED",
            "srt_candidates": len(candidates),
            "lookback_days": lookback_days,
            "batch_size": batch_size,
        })
        _logger.info(
            "srt_backfill_cron: starting batch | candidates=%d | lookback_days=%d",
            len(candidates), lookback_days,
        )

        filled = 0
        failed = 0
        articles_written = 0
        article_errors = 0
        started = time.monotonic()
        srt_fail_reasons: Dict[str, int] = run_ctx["counters"]["srt_fail_reasons"]

        for c in candidates:
            vid = c.get("yt_video_id")
            if not vid:
                continue
            # Record the attempt unconditionally — even on success we want the
            # counter bumped so a future re-attempt (cache miss) doesn't bypass
            # the tier schedule. Failures rely on this to back off correctly.
            _record_srt_attempt(vid)
            try:
                path, fetch_reason, fetch_extras = _fetch_srt(vid)
                if path:
                    _persist_srt_path(vid, path)
                    _maybe_run_processor(vid)
                    article_ok = False
                    try:
                        article_ok = _maybe_generate_srt_article(vid)
                    except Exception as ae:
                        article_errors += 1
                        _jsonl_log({
                            "event": "item",
                            "yt_video_id": vid,
                            "feed_type": c.get("feed_type"),
                            "status": "ARTICLE_ERROR",
                            "reason": "article_gen_exception",
                            "error": str(ae)[:500],
                        })
                    if article_ok:
                        articles_written += 1
                        _maybe_classify_video(vid)
                    filled += 1
                    _jsonl_log({
                        "event": "item",
                        "yt_video_id": vid,
                        "feed_type": c.get("feed_type"),
                        "status": "FILLED",
                        "source": fetch_extras.get("source"),
                        "article_written": bool(article_ok),
                    })
                    _logger.info(
                        "srt_backfill_cron: filled | video_id=%s | feed_type=%s | path=%s | source=%s",
                        vid, c.get("feed_type"), path, fetch_extras.get("source"),
                    )
                else:
                    failed += 1
                    reason = fetch_reason or "unknown"
                    _bump(srt_fail_reasons, reason)
                    # Map specific reasons to a descriptive status, but keep NO_TRANSCRIPT
                    # as the umbrella for the historical "no caption track" case.
                    if reason == "no_caption_track":
                        status_label = "NO_TRANSCRIPT"
                    elif reason in {"ytdlp_exception", "rapidapi_exception"}:
                        status_label = "ERROR"
                    else:
                        status_label = "NO_TRANSCRIPT"
                    event = {
                        "event": "item",
                        "yt_video_id": vid,
                        "feed_type": c.get("feed_type"),
                        "status": status_label,
                        "reason": reason,
                    }
                    # Pass through diagnostic context (rapidapi/ytdlp states + any error excerpts).
                    for k, v in (fetch_extras or {}).items():
                        if v is not None and k not in event:
                            event[k] = v
                    _jsonl_log(event)
                    _logger.info(
                        "srt_backfill_cron: no transcript | video_id=%s | feed_type=%s | reason=%s | rapidapi=%s | transcript_api=%s | transcript_api_cookies=%s",
                        vid, c.get("feed_type"), reason,
                        fetch_extras.get("rapidapi"),
                        fetch_extras.get("transcript_api"),
                        fetch_extras.get("transcript_api_cookies"),
                    )
            except Exception as e:
                failed += 1
                reason = "fetch_exception"
                _bump(srt_fail_reasons, reason)
                _jsonl_log({
                    "event": "item",
                    "yt_video_id": vid,
                    "feed_type": c.get("feed_type"),
                    "status": "ERROR",
                    "reason": reason,
                    "error": str(e)[:500],
                })
                _logger.exception("srt_backfill_cron: error processing %s", vid)

        # Second pass: cover videos that already have srt_path but no article
        # (e.g. collected before this feature shipped, or a previous LLM call
        # transiently failed). Bounded by SRT_ARTICLE_BATCH_SIZE so LLM cost is
        # capped independently of the SRT-download batch above.
        article_only_attempted = 0
        article_only_count = 0
        if _bool("SRT_BACKFILL_GENERATE_ARTICLE", True):
            article_batch = max(1, _int("SRT_ARTICLE_BATCH_SIZE", 3))
            article_only = _select_articleless_candidates(batch_size=article_batch, lookback_days=lookback_days)
            article_only_count = len(article_only)
            if article_only:
                _logger.info(
                    "srt_backfill_cron: starting articleless pass | candidates=%d",
                    article_only_count,
                )
                _jsonl_log({
                    "event": "cron",
                    "status": "ARTICLELESS_PASS_STARTED",
                    "article_candidates": article_only_count,
                })
                for c in article_only:
                    vid = c.get("yt_video_id")
                    if not vid:
                        continue
                    article_only_attempted += 1
                    try:
                        ok = _maybe_generate_srt_article(vid)
                        if ok:
                            articles_written += 1
                            _maybe_classify_video(vid)
                            _jsonl_log({
                                "event": "item",
                                "yt_video_id": vid,
                                "feed_type": c.get("feed_type"),
                                "status": "ARTICLE_WRITTEN",
                                "phase": "articleless",
                            })
                        else:
                            _jsonl_log({
                                "event": "item",
                                "yt_video_id": vid,
                                "feed_type": c.get("feed_type"),
                                "status": "ARTICLE_SKIPPED",
                                "phase": "articleless",
                                "reason": "agent_returned_false",
                            })
                    except Exception as e:
                        article_errors += 1
                        _jsonl_log({
                            "event": "item",
                            "yt_video_id": vid,
                            "feed_type": c.get("feed_type"),
                            "status": "ARTICLE_ERROR",
                            "phase": "articleless",
                            "reason": "article_gen_exception",
                            "error": str(e)[:500],
                        })
                        _logger.exception("srt_backfill_cron: articleless gen failed for %s", vid)

        elapsed = round(time.monotonic() - started, 1)
        run_ctx["counters"].update({
            "srt_filled": filled,
            "srt_failed": failed,
            "article_candidates": article_only_count,
            "article_attempted": article_only_attempted,
            "articles_written": articles_written,
            "article_errors": article_errors,
            "elapsed_sec": elapsed,
        })

        total_attempted = len(candidates) + article_only_attempted
        total_errors = failed + article_errors
        if total_errors > 0 and (filled + articles_written) > 0:
            run_ctx["status"] = "PARTIAL"
        elif total_errors > 0 and (filled + articles_written) == 0 and total_attempted > 0:
            run_ctx["status"] = "FAILED"
            run_ctx["error_summary"] = f"{total_errors}/{total_attempted} items failed"

        _jsonl_log({
            "event": "cron",
            "status": "FINISHED",
            "srt_candidates": len(candidates),
            "srt_filled": filled,
            "srt_failed": failed,
            "article_attempted": article_only_attempted,
            "articles_written": articles_written,
            "article_errors": article_errors,
            "elapsed_sec": elapsed,
        })
        _logger.info(
            "srt_backfill_cron: done | candidates=%d | filled=%d | failed=%d | "
            "articleless_attempted=%d | articles_written=%d | elapsed_sec=%s",
            len(candidates), filled, failed, article_only_attempted, articles_written, elapsed,
        )
        return {
            "ok": True,
            "candidates": len(candidates),
            "filled": filled,
            "failed": failed,
            "articleless_attempted": article_only_attempted,
            "articles_written": articles_written,
            "elapsed_sec": elapsed,
        }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print(run_srt_backfill_cron())
