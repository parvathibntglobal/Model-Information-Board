import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from datetime import datetime, timezone, date, timedelta

import requests
from dotenv import load_dotenv
from src.settings_provider import get_setting_value, get_secret
from src.agents.video_selection_agent import download_subtitle_for_video
from src.transcript_processor import TranscriptProcessor
from src.agents.tools.agent_io_logger import log_agent_io
from src.services import llm_waiting  # PORT FIX (ours, #795 review)

try:  # pragma: no cover - psycopg might be unavailable during linting
    import psycopg
    from psycopg.rows import dict_row
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore[assignment]

from src.storage import PostgresStorage
from src.db_pool import get_bg_connection

try:
    from src.llm_usage_tracker import track_llm_usage, extract_usage
except Exception:
    track_llm_usage = lambda **kwargs: None
    extract_usage = lambda resp_json: {}

load_dotenv()

_SUB_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's subtitle daily JSONL is attempted once per process


def _subtitle_day() -> str:
    return date.today().isoformat()


def _subtitle_base_dir() -> str:
    # Env override; default logs/subtitle
    base = (os.getenv("SUBTITLE_LOG_DIR") or os.path.join("logs", "subtitle")).strip()
    return base or os.path.join("logs", "subtitle")


def _subtitle_daily_jsonl_path() -> str:
    base_dir = _subtitle_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subtitle_day()}.jsonl")


def _subtitle_daily_plaintext_path() -> str:
    base_dir = _subtitle_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subtitle_day()}.log")


def _maybe_upload_previous_subtitle_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's subtitle daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_SUBTITLE_LOGS_PREFIX (default: logs/subtitle)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_SUBTITLE_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_SUBTITLE_LOGS_PREFIX", "logs/subtitle") or "logs/subtitle").strip("/")
    local_dir = _subtitle_base_dir()
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = os.path.join(local_dir, f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if (os.getenv("S3_SET_PUBLIC_READ", "false").strip().lower() in {"1", "true", "yes", "on"}):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if (os.getenv("DELETE_LOCAL_SUBTITLE_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            logging.getLogger("subtitle").debug("S3 upload for subtitle daily log failed", exc_info=True)
        except Exception:
            pass


def _subtitle_jsonl_log(obj: Dict[str, Any]) -> None:
    global _SUB_S3_ATTEMPTED
    if not _SUB_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_subtitle_log_to_s3()
        except Exception:
            pass
        _SUB_S3_ATTEMPTED = True
    path = _subtitle_daily_jsonl_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        path = os.path.basename(path)
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _subtitle_logger() -> logging.Logger:
    logger = logging.getLogger("subtitle")
    if not logger.handlers:
        try:
            daily_path = _subtitle_daily_plaintext_path()
            os.makedirs(os.path.dirname(daily_path), exist_ok=True)
            fh = logging.FileHandler(daily_path)
            fh.setLevel(logging.INFO)
            fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
            logger.addHandler(fh)
        except Exception:
            pass
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger

LOGGER = logging.getLogger("yt.home_recommendation_selection_agent")
LLM_LOGGER = logging.getLogger("yt.rapid_keyword_llm")

OPENROUTER_API_URL = get_setting_value("OPENROUTER_API_URL") or os.getenv("OPENROUTER_API_URL", "https://openrouter.ai/api/v1/chat/completions")
OPENROUTER_MODEL = (get_setting_value("OPENROUTER_MODEL") or os.getenv("OPENROUTER_MODEL") or "").strip()
def _get_openrouter_key() -> str:
    """Lazy-load from DB then env to avoid stale import-time caching."""
    return get_secret("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY") or ""
POSTGRES_URL = os.getenv("POSTGRES_URL")


def _prompt_path() -> Path:
    return Path(__file__).resolve().parents[2] / "prompts" / "home_selection_prompt.txt"


def load_prompt() -> str:
    path = _prompt_path()
    return path.read_text(encoding="utf-8")


_DISC_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's daily log is attempted once per process


def _discovery_daily_log_path() -> str:
    """
    Compute daily JSONL path for Discovery LLM logs.
    Pattern: logs/discovery/YYYY-MM-DD.jsonl
    Override base dir with DISCOVERY_LOG_DIR if provided.
    """
    day = date.today().isoformat()
    base_dir = (os.getenv("DISCOVERY_LOG_DIR") or "logs/discovery").strip() or "logs/discovery"
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{day}.jsonl")


def _maybe_upload_previous_discovery_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's discovery daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_DISCOVERY_LOGS_PREFIX (default: logs/discovery)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_DISCOVERY_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_DISCOVERY_LOGS_PREFIX", "logs/discovery") or "logs/discovery").strip("/")
    local_dir = os.getenv("DISCOVERY_LOG_DIR", "logs/discovery")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = os.path.join(local_dir, f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if (os.getenv("S3_SET_PUBLIC_READ", "false").strip().lower() in {"1", "true", "yes", "on"}):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if (os.getenv("DELETE_LOCAL_DISCOVERY_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            LOGGER.debug("S3 upload for discovery daily log failed", exc_info=True)
        except Exception:
            pass


def _log_discovery_jsonl(data: Dict[str, Any]) -> None:
    """
    Append a JSON line to a daily JSONL under logs/discovery/YYYY-MM-DD.jsonl.
    Always include an ISO-8601 UTC timestamp. Best-effort only.
    """
    global _DISC_S3_ATTEMPTED
    if not _DISC_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_discovery_log_to_s3()
        except Exception:
            pass
        _DISC_S3_ATTEMPTED = True

    path = _discovery_daily_log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        path = os.path.basename(path)
    try:
        envelope = {"ts": datetime.now(timezone.utc).isoformat(), **data}
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(envelope, ensure_ascii=False) + "\n")
    except Exception:
        # Logging to file is best-effort; never disrupt pipeline
        pass


# LANE RULE (anooj 2026-12-14): marks a heuristic fallback's decision, so it is
# persisted without recording selection_status (see split_fallback_updates).
FALLBACK_RATIONALE = "Fallback heuristic decision"


def without_waiting(
    updates: Sequence[Tuple[Any, ...]], waiting: Dict[str, str]
) -> List[Tuple[Any, ...]]:
    """PORT FIX (ours, #795 review): the updates, less any for a video that an
    unanswered call left waiting. Such a video is decided by nothing, so no
    status, score or reason is written for it."""
    return [u for u in updates if str(u[0]).strip() not in waiting]


def split_fallback_updates(
    updates: Sequence[Tuple[Any, ...]],
) -> Tuple[List[Tuple[Any, ...]], List[Tuple[Any, ...]]]:
    """Split (vid, status, skip_reason, select_reason, score, rationale) updates
    into (model decisions, heuristic fallback decisions), by the rationale."""
    decided: List[Tuple[Any, ...]] = []
    fallback: List[Tuple[Any, ...]] = []
    for u in updates:
        is_fallback = len(u) >= 6 and (u[5] or "").strip() == FALLBACK_RATIONALE
        (fallback if is_fallback else decided).append(u)
    return decided, fallback


def _fallback_decisions(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    When OpenRouter is unavailable, fall back to the heuristic selection
    that was already recorded by the collector. SELECTED remains selected;
    SKIPPED is marked using the stored skip reason (default OTHER).
    """
    decisions: List[Dict[str, Any]] = []
    for row in rows:
        context = row.get("context") or {}
        heuristic_selected = bool(context.get("selected_status"))
        skip_reason: Optional[str] = None
        status = "SELECTED"
        if not heuristic_selected:
            status = "SKIPPED"
            # Preserve any existing heuristic skip_reason; keep sentence casing; do not force placeholders
            raw_sr = context.get("skip_reason")
            try:
                skip_reason = (str(raw_sr).strip() or None) if raw_sr is not None else None
            except Exception:
                skip_reason = None
            # Ensure a clear sentence fallback for skipped items in heuristic mode
            if skip_reason is None:
                skip_reason = "Skipped because it appears unrelated to AI/technology based on heuristics."
        decisions.append(
            {
                "videoId": row["yt_video_id"],
                "status": status,
                "skip_reason": skip_reason,
                "rationale": FALLBACK_RATIONALE,
            }
        )
    return decisions


def fetch_home_recommendations(conn: "psycopg.Connection[Any]", run_started_at: str) -> List[Dict[str, Any]]:
    """
    Retrieve home recommendations tied to the provided run marker (legacy path using recommendations.context).
    """
    query = """
        SELECT
            r.yt_video_id,
            r.rank_position,
            r.context,
            v.title,
            COALESCE(v.description, '') AS description,
            v.language,
            v.duration_sec,
            v.yt_channel_id,
            v.view_count,
            v.like_count,
            v.comment_count,
            v.published_at,
            v.status AS current_status,
            -- Include raw payload and watch_url from videos for robust LLM fallbacks
            v.raw_payload AS raw_payload,
            v.watch_url AS watch_url,
            COALESCE(c.channel_type, 'unknown') AS channel_type
        FROM recommendations r
        JOIN videos v ON v.yt_video_id = r.yt_video_id
        LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
        WHERE r.surface IN ('HOME','NEW_TO_YOU')
          AND r.context ->> 'home_run_started_at' = %s
          AND COALESCE((r.raw_payload->>'isShort')::boolean, FALSE) = FALSE
        ORDER BY r.rank_position ASC, r.yt_video_id ASC
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (run_started_at,))
        rows = cur.fetchall() or []
    return rows


def fetch_first_seen_recommendations_for_run(conn: "psycopg.Connection[Any]", run_started_at: str) -> List[Dict[str, Any]]:
    """
    Fallback: retrieve first-seen recommendations for a run marker only (exclude items that had any prior recommendations).
    This helps when home_run_items are unavailable; it returns rows shaped like fetch_home_recommendations().
    """
    query = """
        SELECT
            r.yt_video_id,
            r.rank_position,
            r.context,
            v.title,
            COALESCE(v.description, '') AS description,
            v.language,
            v.duration_sec,
            v.yt_channel_id,
            v.view_count,
            v.like_count,
            v.comment_count,
            v.published_at,
            v.status AS current_status,
            v.raw_payload AS raw_payload,
            v.watch_url AS watch_url,
            COALESCE(c.channel_type, 'unknown') AS channel_type
        FROM recommendations r
        JOIN videos v ON v.yt_video_id = r.yt_video_id
        LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
        WHERE r.surface IN ('HOME','NEW_TO_YOU','SUBSCRIPTIONS')
          AND r.context ->> 'home_run_started_at' = %s
          AND COALESCE((r.raw_payload->>'isShort')::boolean, FALSE) = FALSE
          AND NOT EXISTS (
            SELECT 1
            FROM recommendations r_prev
            WHERE r_prev.yt_video_id = r.yt_video_id
              AND r_prev.id < r.id
          )
        ORDER BY r.rank_position ASC, r.yt_video_id ASC
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (run_started_at,))
        rows = cur.fetchall() or []
    return rows


def fetch_home_run_items_for_job(conn: "psycopg.Connection[Any]", run_id: str) -> List[Dict[str, Any]]:
    """
    Retrieve Home run items for a given job/run_id, filtered to 'new-to-system' (no prior recommendations).
    Only these should be sent to the LLM for selection.

    Returns rows with the same shape expected by _build_llm_payload(), i.e.,
    fields from videos plus rank_position; context may be absent.
    """
    query = """
        SELECT
            h.yt_video_id,
            h.rank_position,
            v.title,
            COALESCE(v.description, '') AS description,
            v.language,
            v.duration_sec,
            v.yt_channel_id,
            v.view_count,
            v.like_count,
            v.comment_count,
            v.published_at,
            v.status AS current_status,
            -- Include context and raw_payload so LLM can fall back to RapidAPI fields when DB fields are missing
            h.context AS context,
            v.raw_payload AS raw_payload,
            v.watch_url AS watch_url,
            COALESCE(c.channel_type, 'unknown') AS channel_type
        FROM home_run_items h
        JOIN videos v ON v.yt_video_id = h.yt_video_id
        LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
        WHERE h.surface IN ('HOME','NEW_TO_YOU','SUBSCRIPTIONS')
          AND h.run_id = %s
          AND COALESCE(h.is_short, FALSE) = FALSE
          AND NOT EXISTS (
            SELECT 1
            FROM recommendations r_any
            WHERE r_any.yt_video_id = h.yt_video_id
          )
        ORDER BY h.rank_position ASC, h.yt_video_id ASC
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (run_id,))
        rows = cur.fetchall() or []
    return rows

    
def fetch_home_run_items_for_job_since(conn: "psycopg.Connection[Any]", run_id: str, started_at: datetime) -> List[Dict[str, Any]]:
    """
    Retrieve Home run items for a given job/run_id, scoped to 'new-to-system-before-this-run':
      - Include items that have no recommendations created BEFORE this run's started_at.
      - This allows items inserted into recommendations DURING this run to still be sent to LLM.

    Returns rows with the shape expected by _build_llm_payload().
    """
    query = """
        SELECT
            h.yt_video_id,
            h.rank_position,
            v.title,
            COALESCE(v.description, '') AS description,
            v.language,
            v.duration_sec,
            v.yt_channel_id,
            v.view_count,
            v.like_count,
            v.comment_count,
            v.published_at,
            v.status AS current_status,
            h.context AS context,
            v.raw_payload AS raw_payload,
            v.watch_url AS watch_url,
            COALESCE(c.channel_type, 'unknown') AS channel_type
        FROM home_run_items h
        JOIN videos v ON v.yt_video_id = h.yt_video_id
        LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
        WHERE h.surface IN ('HOME','NEW_TO_YOU','SUBSCRIPTIONS')
          AND h.run_id = %s
          AND COALESCE(h.is_short, FALSE) = FALSE
          AND NOT EXISTS (
            SELECT 1
            FROM recommendations r_prev
            WHERE r_prev.yt_video_id = h.yt_video_id
              AND r_prev.created_at < %s
          )
        ORDER BY h.rank_position ASC, h.yt_video_id ASC
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (run_id, started_at))
        rows = cur.fetchall() or []
    return rows


def fetch_new_home_run_items_for_job_by_created_at(conn: "psycopg.Connection[Any]", run_id: str, started_at: datetime) -> List[Dict[str, Any]]:
    """
    Retrieve Home run items for a given job/run_id that correspond to videos created in DB during this run.
    This targets strictly NEW-to-system videos for HOME selection.
    """
    query = """
        SELECT
            h.yt_video_id,
            h.rank_position,
            v.title,
            COALESCE(v.description, '') AS description,
            v.language,
            v.duration_sec,
            v.yt_channel_id,
            v.view_count,
            v.like_count,
            v.comment_count,
            v.published_at,
            v.status AS current_status,
            h.context AS context,
            v.raw_payload AS raw_payload,
            v.watch_url AS watch_url,
            COALESCE(c.channel_type, 'unknown') AS channel_type
        FROM home_run_items h
        JOIN videos v ON v.yt_video_id = h.yt_video_id
        LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
        WHERE h.surface IN ('HOME','NEW_TO_YOU','SUBSCRIPTIONS')
          AND h.run_id = %s
          AND COALESCE(h.is_short, FALSE) = FALSE
          AND v.created_at >= %s
        ORDER BY h.rank_position ASC, h.yt_video_id ASC
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, (run_id, started_at))
        rows = cur.fetchall() or []
    return rows


#: PORT FIX (ours, #795 review): the run items a video left waiting
#: (llm_waiting, step "home") was last seen as, while it is still NEW. The
#: same columns and filters as fetch_new_home_run_items_for_job_by_created_at,
#: so the video goes back through the same prompt.
WAITING_HOME_ROWS_SQL = """
    SELECT DISTINCT ON (h.yt_video_id)
        h.yt_video_id,
        h.rank_position,
        v.title,
        COALESCE(v.description, '') AS description,
        v.language,
        v.duration_sec,
        v.yt_channel_id,
        v.view_count,
        v.like_count,
        v.comment_count,
        v.published_at,
        v.status AS current_status,
        h.context AS context,
        v.raw_payload AS raw_payload,
        v.watch_url AS watch_url,
        COALESCE(c.channel_type, 'unknown') AS channel_type
    FROM home_run_items h
    JOIN videos v ON v.yt_video_id = h.yt_video_id
    LEFT JOIN channels c ON c.yt_channel_id = v.yt_channel_id
    WHERE h.surface IN ('HOME','NEW_TO_YOU','SUBSCRIPTIONS')
      AND COALESCE(h.is_short, FALSE) = FALSE
      AND h.yt_video_id = ANY(%s)
      AND v.status::text = 'NEW'
    ORDER BY h.yt_video_id, h.collected_at DESC
"""


def fetch_waiting_home_rows(conn: "psycopg.Connection[Any]", ids: Sequence[str]) -> List[Dict[str, Any]]:
    """Rows for the videos waiting for Home, in the list's order (oldest first);
    one no longer NEW leaves the list."""
    if not ids:
        return []
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(WAITING_HOME_ROWS_SQL, (list(ids),))
        rows = cur.fetchall() or []
    found = {str(r.get("yt_video_id") or ""): r for r in rows}
    gone = [i for i in ids if i not in found]
    if gone:
        # decided some other way since, or no longer a run item: nothing to wait for
        llm_waiting.done("home", gone)
    return [found[i] for i in ids if i in found]


def _build_llm_payload(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Normalize DB rows into the JSON structure expected by the LLM prompt.
    """
    payload: List[Dict[str, Any]] = []
    for row in rows:
        context = row.get("context") or {}
        metadata = context.get("metadata") or {}

        # Prefer DB description; if absent, fall back to RapidAPI payload or descriptionSnippet
        # Support both sources: recommendations.context.raw_payload and videos.raw_payload (job path)
        row_raw_payload = row.get("raw_payload") or {}
        if not isinstance(row_raw_payload, dict):
            row_raw_payload = {}
        raw_payload = context.get("raw_payload") or row_raw_payload
        if not isinstance(raw_payload, dict):
            raw_payload = {}
        rapid = raw_payload.get("rapidapi") if isinstance(raw_payload.get("rapidapi"), dict) else {}

        desc_db = row.get("description")
        description_val: str
        if isinstance(desc_db, str) and desc_db.strip():
            description_val = desc_db
        else:
            try:
                ra_desc = None
                if isinstance(rapid, dict):
                    ra_desc = rapid.get("description") or rapid.get("shortDescription")
                    if isinstance(ra_desc, str):
                        ra_desc = ra_desc.strip() or None
                if not ra_desc:
                    snip = raw_payload.get("descriptionSnippet")
                    if isinstance(snip, str):
                        ra_desc = snip.strip() or None
                # Final fallback: some payloads place description directly at top-level
                if not ra_desc:
                    direct = raw_payload.get("description")
                    if isinstance(direct, str) and direct.strip():
                        ra_desc = direct.strip()
                description_val = ra_desc or ""
            except Exception:
                description_val = ""

        # Compute viewCount with robust fallbacks and prefer the best available (fixes earlier under-parsing like "20 lakh")
        candidates: list[int] = []
        try:
            # Context numeric (from collector enrichment)
            ctx_vc = context.get("view_count")
            if isinstance(ctx_vc, (int, float)):
                candidates.append(int(ctx_vc))
            # DB numeric
            db_vc = row.get("view_count")
            if isinstance(db_vc, (int, float)):
                candidates.append(int(db_vc))
            # Raw payload numeric
            rv = raw_payload.get("viewCount")
            if isinstance(rv, (int, float)):
                candidates.append(int(rv))
            elif isinstance(rv, str) and rv.strip():
                parsed = PostgresStorage._parse_view_count(rv)  # type: ignore[arg-type]
                if isinstance(parsed, int):
                    candidates.append(parsed)
            # Raw payload text (handles Indian numbering like 'lakh/crore')
            txt = raw_payload.get("viewCountText") or raw_payload.get("views")
            if isinstance(txt, str) and txt.strip():
                parsed = PostgresStorage._parse_view_count(txt)
                if isinstance(parsed, int):
                    candidates.append(parsed)
        except Exception:
            pass
        view_count_val = max(candidates) if candidates else None

        # Compute view velocity: views per day since publish (T1-5)
        view_velocity_val: Optional[float] = None
        try:
            pub = row.get("published_at")
            if pub and view_count_val is not None:
                if isinstance(pub, datetime):
                    pub_aware = pub.replace(tzinfo=timezone.utc) if pub.tzinfo is None else pub
                else:
                    pub_aware = datetime.fromisoformat(str(pub)).replace(tzinfo=timezone.utc)
                days_since = max((datetime.now(timezone.utc) - pub_aware).days, 1)
                view_velocity_val = round(view_count_val / days_since, 1)
        except Exception:
            pass

        # Watch URL fallback to DB if context not present
        watch_url_val = context.get("watch_url") or row.get("watch_url")

        payload.append(
            {
                "videoId": row["yt_video_id"],
                "title": row.get("title"),
                "description": description_val,
                "language": (row.get("language") or "").lower() or context.get("language"),
                "durationSec": row.get("duration_sec"),
                "channelId": row.get("yt_channel_id"),
                "rankPosition": row.get("rank_position"),
                "heuristicSelected": bool(context.get("selected_status")),
                "heuristicSkipReason": context.get("skip_reason"),
                "aiRelevanceScore": context.get("ai_relevance_score"),
                "trendProbability": context.get("trend_probability"),
                "channelFollowStatus": context.get("channel_follow_status"),
                "viewCount": view_count_val,
                "viewVelocity": view_velocity_val,
                "badges": context.get("badges", []),
                "watchUrl": watch_url_val,
                "notes": metadata.get("notes") if isinstance(metadata, dict) else None,
                "channelType": row.get("channel_type") or None,
                # T4-10: hint for LLM when channel is an official brand/company
                "contentOrigin": "promotional" if (row.get("channel_type") or "") == "official_company" else None,
            }
        )
    return payload


def _parse_plaintext_decisions(content: str) -> List[Dict[str, Any]]:
    decisions: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip(" -*\t")
        if not line:
            continue

        id_match = re.match(r"(?:\d+\.\s*)?Video ID:\s*(.+)", line, re.IGNORECASE)
        if id_match:
            if current.get("status"):
                decisions.append(current)
            current = {}
            video_id = id_match.group(1).strip().strip('"').strip("'")
            video_id = video_id.split("&", 1)[0].split("?", 1)[0]
            current["videoId"] = video_id
            continue

        title_match = re.match(r'(?:\d+\.\s*)?Video (?:with )?title\s*["“](.+?)["”]', line, re.IGNORECASE)
        if title_match:
            if current.get("status"):
                decisions.append(current)
            current = {"title": title_match.group(1).strip()}
            continue

        status_match = (
            re.match(r"(?:-?\s*)Status:\s*\*{0,2}([A-Z_]+)\*{0,2}", line, re.IGNORECASE)
            or re.match(r"(?:-?\s*)Decision:\s*\*{0,2}([A-Z_]+)\*{0,2}", line, re.IGNORECASE)
        )
        if status_match:
            current["status"] = status_match.group(1).upper()
            reason_inline = re.search(r"Reason:\s*(.+)", line, re.IGNORECASE)
            if reason_inline:
                val = reason_inline.group(1).strip().strip('"').strip("'")
                current["skip_reason"] = None if val.lower() in {"null", "none", "n/a", ""} else val
            continue

        skip_match = re.match(r"(?:-?\s*)Skip Reason:\s*(.+)", line, re.IGNORECASE)
        if skip_match:
            val = skip_match.group(1).strip().strip('"').strip("'")
            current["skip_reason"] = None if val.lower() in {"null", "none", "n/a", ""} else val
            continue

    if current.get("status"):
        decisions.append(current)
    return decisions


def call_llm(prompt: str, videos: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Invoke the OpenRouter chat completion endpoint with the prepared payload.
    Tolerates provider/model variations:
      - message.content as str | list | dict
      - tool_calls with function.arguments JSON
      - provider-specific parsed/json/object fields
      - prose-wrapped JSON and fenced code blocks
    """
    request_payload = {
        "model": OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(videos)},
        ],
        "temperature": 0,
        "max_tokens": 16384,  # Increased from 4096 to prevent truncation (Gemini Flash supports up to 1M input, 8K output standard)
        "top_p": 1.0,
        "n": 1,
        "response_format": {"type": "json_object"},
        # Gemini 3 Flash: request summarized reasoning trace and deeper thinking level
        "include_thoughts": True,
        "thinking_level": "high",
    }
    headers = {
        "Authorization": f"Bearer {_get_openrouter_key()}",
        "Content-Type": "application/json",
        # OpenRouter recommends sending Referer/Title for attribution; optional
        "HTTP-Referer": os.getenv("APP_URL", "http://localhost"),
        "X-Title": os.getenv("APP_NAME", "YTVideoCollection"),
    }

    # Brief input log to Rapid keyword LLM log for traceability
    try:
        LLM_LOGGER.info(
            "llm.input model=%s items=%d sample_ids=%s",
            OPENROUTER_MODEL,
            len(videos),
            [
                (v.get("videoId") or v.get("video_id") or v.get("yt_video_id"))
                for v in videos[:10]
            ],
        )
    except Exception:
        pass

    import time as _time
    t0 = _time.time()
    response = requests.post(OPENROUTER_API_URL, headers=headers, json=request_payload, timeout=90)
    elapsed_ms = int((_time.time() - t0) * 1000)
    try:
        response.raise_for_status()
    except Exception:
        track_llm_usage(module="home_recommendation_agent", step_label="select_recommendations", model=OPENROUTER_MODEL,
                        http_status=response.status_code, latency_ms=elapsed_ms, error=f"HTTP {response.status_code}")
        raise
    try:
        track_llm_usage(module="home_recommendation_agent", step_label="select_recommendations", model=OPENROUTER_MODEL,
                        http_status=response.status_code, latency_ms=elapsed_ms, **extract_usage(response.json()))
    except Exception:
        pass
    raw_text = response.text.strip()

    # Also log raw response to Rapid keyword LLM log (truncated)
    try:
        LLM_LOGGER.info("llm.response_raw %s", raw_text[:4000])
    except Exception:
        pass

    # Log exact raw LLM response body to console for diagnostics
    try:
        LOGGER.info("home_selection.llm.raw_response %s", raw_text)
    except Exception:
        # Never fail pipeline due to logging issues
        pass

    if not raw_text:
        raise RuntimeError("OpenRouter API returned an empty response body.")
    try:
        parsed = json.loads(raw_text)
    except Exception as e:
        raise RuntimeError(f"OpenRouter API returned non-JSON body: {e}")

    # Helper: extract text from possibly structured content formats
    def _coerce_content_to_text(content_val: Any) -> str:
        if content_val is None:
            return ""
        if isinstance(content_val, str):
            return content_val
        # Some providers return content as list of segments
        if isinstance(content_val, list):
            parts: List[str] = []
            for seg in content_val:
                if isinstance(seg, str):
                    parts.append(seg)
                elif isinstance(seg, dict):
                    txt = seg.get("text") or seg.get("content") or seg.get("output_text")
                    if isinstance(txt, str):
                        parts.append(txt)
            return "\n".join(parts).strip()
        # Content may be a dict (rare) – stringify to JSON for the downstream parser
        if isinstance(content_val, dict):
            try:
                return json.dumps(content_val, ensure_ascii=False)
            except Exception:
                return str(content_val)
        return str(content_val)

    # Generic JSON finder: recursively locate a "decisions" list anywhere in the object
    def _find_decisions_anywhere(obj: Any) -> Optional[List[Dict[str, Any]]]:
        try:
            if isinstance(obj, dict):
                # Direct decisions key
                dec = obj.get("decisions")
                if isinstance(dec, list):
                    return dec
                if isinstance(dec, dict):
                    # Some providers return an object mapping: { "decisions": { "<videoId>": { ... }, ... } }
                    out: List[Dict[str, Any]] = []
                    for k, v in dec.items():
                        if isinstance(v, dict):
                            item = dict(v)
                            item.setdefault("videoId", k)
                            out.append(item)
                    if out:
                        return out

                # Provider-specific fields inside 'message'
                for key in ("parsed", "json", "object"):
                    if isinstance(obj.get(key), dict):
                        inner = obj[key]
                        dec = inner.get("decisions")
                        if isinstance(dec, list):
                            return dec
                        if isinstance(dec, dict):
                            out: List[Dict[str, Any]] = []
                            for k, v in dec.items():
                                if isinstance(v, dict):
                                    item = dict(v)
                                    item.setdefault("videoId", k)
                                    out.append(item)
                            if out:
                                return out

                # Recurse into values
                for v in obj.values():
                    found = _find_decisions_anywhere(v)
                    if found:
                        return found
            elif isinstance(obj, list):
                for it in obj:
                    found = _find_decisions_anywhere(it)
                    if found:
                        return found
        except Exception:
            return None
        return None

    # Text-oriented parser tolerant of fences and prose
    from typing import Optional as _Optional
    
    def _extract_decisions_lenient(text: str) -> List[Dict[str, Any]]:
        """
        Lenient extractor for decision-like objects from malformed JSON/prose.
        Finds JSON object fragments for decision items and heals common issues:
          - Accept alternate id keys: videoId, video_id, id
          - Accept watchUrl/watch_url and derive videoId from it
          - Fallback mapping by unique title from the input 'videos' chunk
        Useful when the model returns a truncated `{ "decisions": [ ... ] }` or leaves trailing commas.
        """
        results: List[Dict[str, Any]] = []
        if not text:
            return results

        # Build a unique-title -> videoId map from the input for later healing
        title_counts: Dict[str, int] = {}
        try:
            for v in videos:
                t = str((v or {}).get("title") or "").strip().lower()
                if t:
                    title_counts[t] = title_counts.get(t, 0) + 1
        except Exception:
            title_counts = {}
        input_by_title: Dict[str, str] = {}
        try:
            for v in videos:
                vid = str((v or {}).get("videoId") or "").strip()
                t = str((v or {}).get("title") or "").strip().lower()
                if vid and t and title_counts.get(t, 0) == 1:
                    input_by_title[t] = vid
        except Exception:
            input_by_title = {}

        def _extract_id_from_url(u: Any) -> Optional[str]:
            try:
                if not isinstance(u, str):
                    return None
                s = u.strip()
                if not s:
                    return None
                import urllib.parse as _up
                pr = _up.urlparse(s)
                if pr.query:
                    qs = _up.parse_qs(pr.query)
                    v = qs.get("v", [])
                    if v and isinstance(v[0], str) and v[0].strip():
                        return v[0].strip()
                if "watch?v=" in s:
                    return s.split("watch?v=", 1)[-1].split("&", 1)[0].split("#", 1)[0].strip()
                m = re.search(r"[A-Za-z0-9_-]{11}", s)
                return m.group(0) if m else None
            except Exception:
                return None

        def _heal_video_id(d: Dict[str, Any]) -> None:
            if "videoId" in d and isinstance(d["videoId"], str) and d["videoId"].strip():
                d["videoId"] = d["videoId"].strip()
                return
            # Alternate id-like keys
            for alt in ("video_id", "yt_video_id", "id", "videoID", "VideoId", "VideoID"):
                val = d.get(alt)
                if isinstance(val, str) and val.strip():
                    d["videoId"] = val.strip()
                    return
            # URL-based extraction
            for url_key in ("watchUrl", "watch_url", "url"):
                vid = _extract_id_from_url(d.get(url_key))
                if vid:
                    d["videoId"] = vid
                    return
            # Unique title mapping
            t = d.get("title")
            tnorm = str(t).strip().lower() if isinstance(t, str) else ""
            if tnorm and tnorm in input_by_title:
                d["videoId"] = input_by_title[tnorm]

        # If possible, narrow search to the region after `"decisions": [`
        segment = text
        m = re.search(r'"decisions"\s*:\s*\[([\s\S]*)', text, re.IGNORECASE)
        if m:
            segment = m.group(1)

        # Find shallow JSON-like objects that include any id-ish or url-ish field
        obj_re = re.compile(
            r"\{[^{}]*?(?:\"videoId\"|\"video_id\"|\"yt_video_id\"|\"id\"|\"watchUrl\"|\"watch_url\")[^{}]*\}",
            re.IGNORECASE | re.DOTALL,
        )
        for mo in obj_re.finditer(segment):
            frag = mo.group(0)
            # Try direct parse
            parsed_ok = False
            for candidate in (frag, re.sub(r",\s*([}\]])", r"\1", frag)):
                try:
                    obj = json.loads(candidate)
                    if isinstance(obj, dict):
                        _heal_video_id(obj)
                        results.append(obj)
                        parsed_ok = True
                        break
                except Exception:
                    continue
            if not parsed_ok:
                continue

        return results
    
    def _try_parse_text(text: str) -> _Optional[List[Dict[str, Any]]]:
        t = (text or "").strip()
        if not t:
            return None
        # Strip code fences ```json ... ```
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", t, re.IGNORECASE)
        if m:
            t = m.group(1).strip()
        # Direct parse
        try:
            obj = json.loads(t)
            if isinstance(obj, list):
                return obj
            if isinstance(obj, dict):
                decisions_obj = obj.get("decisions")
                if isinstance(decisions_obj, list):
                    return decisions_obj
        except Exception:
            pass
        # Extract a JSON array from surrounding prose
        m = re.search(r"\[\s*\{[\s\S]*\}\s*\]", t)
        if m:
            try:
                arr = json.loads(m.group(0))
                if isinstance(arr, list):
                    return arr
            except Exception:
                pass
        # Extract an object wrapper and unwrap .decisions if present
        m = re.search(r"\{[\s\S]*\}", t)
        if m:
            try:
                obj = json.loads(m.group(0))
                if isinstance(obj, dict):
                    decisions_obj = obj.get("decisions")
                    if isinstance(decisions_obj, list):
                        return decisions_obj
            except Exception:
                pass
        # Lenient extraction for partially formed content (e.g., truncated JSON)
        candidates = _extract_decisions_lenient(t)
        if candidates:
            return candidates
        return None

    # 1) Try common OpenRouter shapes via choices
    decisions: Optional[List[Dict[str, Any]]] = None
    choices = parsed.get("choices") or []
    for choice in choices:
        message = choice.get("message") or {}
        # Provider-specific: parsed/json/object on message
        for key in ("parsed", "json", "object"):
            maybe_obj = message.get(key)
            found = _find_decisions_anywhere(maybe_obj)
            if found:
                decisions = found
                break
        if decisions:
            break

        # tool_calls with function.arguments JSON
        tool_calls = message.get("tool_calls") or []
        for tc in tool_calls:
            fn = (tc or {}).get("function") or {}
            args = fn.get("arguments")
            if isinstance(args, (dict, list)):
                found = _find_decisions_anywhere(args)
                if found:
                    decisions = found
                    break
            elif isinstance(args, str):
                # Try parse as JSON text
                found = _try_parse_text(args)
                if not found:
                    # If args is an object string without "decisions", try recursive
                    try:
                        obj = json.loads(args)
                        found = _find_decisions_anywhere(obj)
                    except Exception:
                        found = None
                if found:
                    decisions = found
                    break
        if decisions:
            break

        # content as str | list | dict
        content_val = message.get("content", "")
        content_text = _coerce_content_to_text(content_val)
        if content_text:
            found = _try_parse_text(content_text)
            if not found:
                # If parse as text failed, attempt recursive search on JSON if content is JSON-ish
                try:
                    obj = json.loads(content_text)
                    found = _find_decisions_anywhere(obj)
                except Exception:
                    found = None
            if found:
                decisions = found
                break

    # 2) If still not found, scan the entire response JSON recursively
    if decisions is None:
        decisions = _find_decisions_anywhere(parsed)

    # 3) Last textual attempt from any string fields in the response
    if decisions is None:
        # Gather candidate text blobs
        texts: List[str] = []
        try:
            def _gather_texts(o: Any) -> None:
                if isinstance(o, str):
                    texts.append(o)
                elif isinstance(o, list):
                    for el in o:
                        _gather_texts(el)
                elif isinstance(o, dict):
                    for v in o.values():
                        _gather_texts(v)
            _gather_texts(parsed)
        except Exception:
            pass
        for txt in texts:
            found = _try_parse_text(txt)
            if found:
                decisions = found
                break

    # 4) Plaintext fallback (heuristic)
    content_for_error = ""
    try:
        first_choice_msg = (parsed.get("choices") or [{}])[0].get("message", {})
        content_for_error = _coerce_content_to_text(first_choice_msg.get("content", ""))
    except Exception:
        content_for_error = ""

    if decisions is None:
        # Try plaintext parser on most likely content field
        if content_for_error:
            decisions = _parse_plaintext_decisions(content_for_error)
            if not decisions:
                # Lenient JSON fragment extraction (handles truncated/invalid JSON)
                try:
                    decisions = _extract_decisions_lenient(content_for_error) or None
                except Exception:
                    pass

    if not decisions:
        snippet = (content_for_error or json.dumps(parsed, ensure_ascii=False))[:800]
        raise ValueError(f"Model response did not contain parseable decisions. First 800 chars: {snippet}")
    
    # Post-normalization: ensure each decision has a usable videoId by healing common variants
    try:
        # Build input maps for title/url -> videoId
        title_counts: Dict[str, int] = {}
        for v in videos:
            try:
                t = str((v or {}).get("title") or "").strip().lower()
                if t:
                    title_counts[t] = title_counts.get(t, 0) + 1
            except Exception:
                continue
        input_by_title: Dict[str, str] = {}
        input_by_watch: Dict[str, str] = {}
        for v in videos:
            try:
                vid = str((v or {}).get("videoId") or "").strip()
                if not vid:
                    continue
                t = str((v or {}).get("title") or "").strip().lower()
                w = str((v or {}).get("watchUrl") or "").strip()
                if t and title_counts.get(t, 0) == 1:
                    input_by_title[t] = vid
                if w:
                    input_by_watch[w] = vid
            except Exception:
                continue

        def _extract_id_from_url(u: Any) -> Optional[str]:
            try:
                if not isinstance(u, str):
                    return None
                s = u.strip()
                if not s:
                    return None
                import urllib.parse as _up
                pr = _up.urlparse(s)
                if pr.query:
                    qs = _up.parse_qs(pr.query)
                    v = qs.get("v", [])
                    if v and isinstance(v[0], str) and v[0].strip():
                        return v[0].strip()
                if "watch?v=" in s:
                    return s.split("watch?v=", 1)[-1].split("&", 1)[0].split("#", 1)[0].strip()
                m = re.search(r"[A-Za-z0-9_-]{11}", s)
                return m.group(0) if m else None
            except Exception:
                return None

        for d in decisions:
            if not isinstance(d, dict):
                continue
            if not d.get("videoId"):
                # Accept common alternate keys (include yt_video_id from some models)
                assigned = False
                for alt in ("video_id", "yt_video_id", "id", "videoID", "VideoId", "VideoID"):
                    val = d.get(alt)
                    if isinstance(val, str) and val.strip():
                        d["videoId"] = val.strip()
                        assigned = True
                        break
                if not assigned:
                    u = d.get("watchUrl") or d.get("watch_url") or d.get("url")
                    vid = _extract_id_from_url(u)
                    if vid:
                        d["videoId"] = vid
                        assigned = True
                if not assigned:
                    t = d.get("title")
                    tnorm = str(t).strip().lower() if isinstance(t, str) else ""
                    if tnorm and tnorm in input_by_title:
                        d["videoId"] = input_by_title[tnorm]

        # Map alternate 'decision' field to 'status' when the latter is missing
        for d in decisions:
            if isinstance(d, dict) and not d.get("status"):
                try:
                    dec_token = str(d.get("decision") or d.get("Decision") or "").strip().lower()
                except Exception:
                    dec_token = ""
                if dec_token in {"keep", "select", "include", "approve", "approved", "selected", "yes"}:
                    d["status"] = "SELECTED"
                elif dec_token in {"skip", "reject", "remove", "exclude", "discard", "no", "skipped", "rejected"}:
                    d["status"] = "SKIPPED"
    except Exception:
        # Do not fail pipeline on normalization heuristics
        pass

    return decisions

def normalize_decision(decision: Dict[str, Any]) -> Optional[Tuple[str, str, Optional[str], str]]:
    """
    Ensure each decision has the minimal fields required for DB update.
    """
    video_id = (decision.get("videoId") or "").strip()
    if not video_id:
        return None
    status_raw = (decision.get("status") or "").strip().upper()
    if status_raw not in {"SELECTED", "SKIPPED"}:
        return None
    skip_reason: Optional[str]
    if status_raw == "SELECTED":
        skip_reason = None
    else:
        # Accept multiple key variants; do not default to OTHER
        raw = decision.get("skip_reason")
        if raw is None:
            raw = decision.get("skipReason") or decision.get("reason") or decision.get("reason_code") or decision.get("reasonCode")
        try:
            token = str(raw).strip() if raw is not None else ""
        except Exception:
            token = ""
        skip_reason = token or None
    rationale = (decision.get("rationale") or "").strip()
    return video_id, status_raw, skip_reason, rationale


def _to_float_or_none(val: Any) -> Optional[float]:
    try:
        if val is None:
            return None
        f = float(val)
        # Accept only finite numbers
        if f != f or f in (float("inf"), float("-inf")):
            return None
        return f
    except Exception:
        return None


def normalize_decision_with_score(decision: Dict[str, Any]) -> Optional[Tuple[str, str, Optional[str], Optional[str], str, Optional[float]]]:
    """
    Ensure each decision has minimal fields + optional select_reason and relevance score (LLM output).
    Returns (video_id, status, skip_reason, select_reason, rationale, relevance_score)
    """
    base = normalize_decision(decision)
    if not base:
        return None
    video_id, status_raw, skip_reason, rationale = base

    # Extract optional select_reason for SELECTED items (accept common variants; also accept generic 'reason')
    raw_sel = decision.get("select_reason")
    if raw_sel is None:
        raw_sel = decision.get("selectReason")
    if raw_sel is None:
        # Many models return a single 'reason' field for both statuses
        raw_sel = decision.get("reason")
    try:
        select_reason = (str(raw_sel).strip() or None) if raw_sel is not None else None
    except Exception:
        select_reason = None
    if status_raw != "SELECTED":
        select_reason = None

    # Fallback enforcement so reasons are never empty (per prompt schema)
    def _clip(txt: Optional[str]) -> Optional[str]:
        if not isinstance(txt, str):
            return None
        t = txt.strip()
        return t[:200] if t else None

    if status_raw == "SELECTED":
        if not select_reason:
            # Prefer rationale as a clear sentence; else use a safe generic sentence
            sr = _clip(decision.get("rationale"))
            if not sr:
                sr = "Selected because the title/description indicate AI/tech relevance."
            select_reason = _clip(sr)
        # SELECTED never has a skip_reason
        skip_reason = None
    else:
        # SKIPPED must have a sentence skip_reason; use rationale as fallback
        if not skip_reason or not str(skip_reason).strip():
            sr = _clip(decision.get("rationale"))
            if not sr:
                sr = "Skipped because it does not appear related to AI/technology."
            skip_reason = _clip(sr)
        # SKIPPED never has a select_reason
        select_reason = None

    # Accept common key variants for score
    score = decision.get("relevanceScore")
    if score is None:
        score = decision.get("relevance_score")
    if score is None:
        score = decision.get("score")
    s_val = _to_float_or_none(score)
    return video_id, status_raw, skip_reason, select_reason, rationale, s_val


def run_home_selection_agent(run_started_at: Optional[str]) -> None:
    """
    Entry point: load recommendations (by run marker) OR run items (by CURRENT_JOB_ID),
    invoke LLM (or fallback), and persist status/skip_reason and LLM relevance score to videos.
    """
    if psycopg is None:
        LOGGER.warning("psycopg is not available; cannot execute home selection agent.")
        return
    if not POSTGRES_URL:
        LOGGER.warning("POSTGRES_URL not configured; cannot execute home selection agent.")
        return

    # Prefer CURRENT_JOB_ID; also accept JOB_ID, RUN_ID, or INGESTION_JOB_ID; if absent, fall back to latest ingestion_runs.id for HOME/NEW_TO_YOU
    job_id_env = (
        os.getenv("CURRENT_JOB_ID")
        or os.getenv("JOB_ID")
        or os.getenv("RUN_ID")
        or os.getenv("INGESTION_JOB_ID")
    )
    if not job_id_env:
        try:
            if psycopg is not None:
                with get_bg_connection() as _tmp_conn:
                    with _tmp_conn.cursor() as _cur:
                        _cur.execute(
                            "SELECT id FROM ingestion_runs WHERE source IN (%s,%s,%s) ORDER BY started_at DESC LIMIT 1",
                            ("HOME", "NEW_TO_YOU", "SUBSCRIPTIONS"),
                        )
                        _row = _cur.fetchone()
                        if _row and _row[0]:
                            job_id_env = str(_row[0])
        except Exception:
            job_id_env = None
    using_job_items = bool(job_id_env)

    if not using_job_items and not run_started_at:
        LOGGER.debug("Home selection agent invoked without job id or run marker; skipping.")
        return

    try:
        _conn_ctx = get_bg_connection()
        conn = _conn_ctx.__enter__()
    except Exception as exc:  # pragma: no cover
        LOGGER.exception("Failed to connect to Postgres for home selection agent: %s", exc)
        return

    try:
        rows: List[Dict[str, Any]] = []
        rows_job: List[Dict[str, Any]] = []
        rows_run: List[Dict[str, Any]] = []
        if using_job_items:
            # Resolve authoritative started_at for this ingestion run to accurately scope NEW videos to this run
            job_started_at_db: Optional[datetime] = None
            try:
                with conn.cursor() as _cur0:
                    _cur0.execute("SELECT started_at FROM ingestion_runs WHERE id = %s", (job_id_env,))
                    _row0 = _cur0.fetchone()
                    if _row0 and _row0[0]:
                        job_started_at_db = _row0[0]
            except Exception:
                job_started_at_db = None
            _started_at = job_started_at_db or datetime.now(timezone.utc)

            # 1) Prefer videos created during this run (strict NEW-to-system)
            rows_job = fetch_new_home_run_items_for_job_by_created_at(
                conn,
                job_id_env,  # type: ignore[arg-type]
                _started_at,
            )
            try:
                _log_discovery_jsonl({
                    "section": "home_selection",
                    "direction": "job.created_at.filter",
                    "jobId": job_id_env,
                    "runMarker": run_started_at,
                    "count": len(rows_job)
                })
            except Exception:
                pass

            # 2) If none, fall back to "no prior recommendations before started_at"
            if not rows_job:
                rows_job = fetch_home_run_items_for_job_since(
                    conn,
                    job_id_env,  # type: ignore[arg-type]
                    _started_at,
                )
                try:
                    _log_discovery_jsonl({
                        "section": "home_selection",
                        "direction": "job.since.filter",
                        "jobId": job_id_env,
                        "runMarker": run_started_at,
                        "count": len(rows_job)
                    })
                except Exception:
                    pass

            # Also fetch all recommendations for the run marker (if available) to ensure full decision coverage and reasons
            if run_started_at:
                rows_run = fetch_home_recommendations(conn, run_started_at)

            # Fallback: if home_run_items are empty but we have a run marker, restrict to first-seen for this run
            if (not rows_job) and run_started_at:
                try:
                    with get_bg_connection() as conn2:
                        rows_job = fetch_first_seen_recommendations_for_run(conn2, run_started_at)
                        try:
                            _log_discovery_jsonl({
                                "section": "home_selection",
                                "direction": "first_seen.fallback",
                                "jobId": job_id_env,
                                "runMarker": run_started_at,
                                "count": len(rows_job)
                            })
                        except Exception:
                            pass
                except Exception:
                    pass

            # Merge: prefer job-scoped (new-to-system) rows when both exist
            by_id: Dict[str, Dict[str, Any]] = {}
            for r in rows_run or []:
                vid = (r.get("yt_video_id") or "").strip()
                if vid:
                    by_id[vid] = r
            for r in rows_job or []:
                vid = (r.get("yt_video_id") or "").strip()
                if vid:
                    by_id[vid] = r
            rows = list(by_id.values()) if (rows_run or rows_job) else []
            # If nothing resolved at all, fall back to recommendations by run marker as last resort
            if (not rows) and run_started_at:
                try:
                    LOGGER.info(
                        "home_selection.fallback_to_recommendations job_id=%s run_marker=%s",
                        job_id_env,
                        run_started_at,
                    )
                except Exception:
                    pass
                rows = fetch_home_recommendations(conn, run_started_at)
        else:
            rows = fetch_home_recommendations(conn, run_started_at or "")

        # PORT FIX (ours, #795 review): videos an unanswered call left waiting
        # rejoin this run, through this same prompt, even when Home did not
        # show them again.
        try:
            have = {str(r.get("yt_video_id") or "") for r in rows}
            rejoin = fetch_waiting_home_rows(conn, [w for w in llm_waiting.ids("home") if w not in have])
            if rejoin:
                LOGGER.info("home_selection.waiting_rejoin count=%d", len(rejoin))
                rows = list(rows) + rejoin
                if using_job_items and rows_job:
                    rows_job = list(rows_job) + rejoin
        except Exception as exc:  # the run goes on; the list keeps them for the next
            LOGGER.warning("home_selection.waiting_rejoin_failed error=%s", exc)
    finally:
        _conn_ctx.__exit__(None, None, None)

    if not rows:
        if using_job_items:
            LOGGER.info("No new-to-system home run items found for job %s; skipping LLM selection.", job_id_env)
        else:
            LOGGER.info("No home recommendations found for run marker %s; skipping LLM selection.", run_started_at)
        return

    # Build LLM payload from job-scoped items when available; else use all run rows
    rows_llm_base: List[Dict[str, Any]] = rows_job if (using_job_items and rows_job) else rows
    llm_input = _build_llm_payload(rows_llm_base)
    # Diagnostics: measure how many items carry non-empty description and numeric viewCount for LLM
    try:
        total_items = len(llm_input)
        with_description = sum(
            1
            for v in llm_input
            if isinstance(v.get("description"), str) and bool(v.get("description").strip())
        )
        with_view_count = sum(1 for v in llm_input if v.get("viewCount") is not None)
        LOGGER.info(
            "home_selection.input_stats total=%d with_description=%d with_viewCount=%d",
            total_items,
            with_description,
            with_view_count,
        )
        # Persist to JSONL trace
        _log_discovery_jsonl({
            "section": "home_selection",
            "direction": "input.stats",
            "total": total_items,
            "withDescription": with_description,
            "withViewCount": with_view_count,
        })
    except Exception:
        pass

    rows_by_id: Dict[str, Dict[str, Any]] = {}
    # Prepare fallback decisions for items not included in LLM base (e.g., existing videos not new-to-system)
    predecisions: List[Dict[str, Any]] = []
    try:
        rows_by_id: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            vid = str((r.get("yt_video_id") or "")).strip()
            if vid and vid not in rows_by_id:
                rows_by_id[vid] = r
        input_ids_set = { str((v.get("videoId") or "")).strip() for v in llm_input if v.get("videoId") }
        all_ids_set = set(rows_by_id.keys())
        initially_excluded_ids = sorted([vid for vid in all_ids_set if vid not in input_ids_set])
        if initially_excluded_ids:
            excluded_rows = [rows_by_id[vid] for vid in initially_excluded_ids if vid in rows_by_id]
            predecisions.extend(_fallback_decisions(excluded_rows))
            try:
                _log_discovery_jsonl({
                    "section": "home_selection",
                    "direction": "fallback.pre_excluded",
                    "count": len(excluded_rows),
                    "sample": initially_excluded_ids[:10],
                    "jobId": job_id_env,
                    "runMarker": run_started_at,
                })
            except Exception:
                pass
    except Exception:
        predecisions = []
    # Optional hard cap on total items sent to the LLM (saves tokens on very large runs).
    # Priority order when capping:
    #   1) heuristicSelected == True first
    #   2) language == "en"
    #   3) rankPosition ascending
    #   4) viewCount descending
    missing_reasons: List[str] = []
    try:
        _max_items_token = get_setting_value("HOME_SELECTION_MAX_ITEMS") or os.getenv("HOME_SELECTION_MAX_ITEMS")
        MAX_ITEMS = int(str(_max_items_token)) if (_max_items_token not in (None, "", "0")) else 0
    except Exception:
        MAX_ITEMS = 0

    if MAX_ITEMS and len(llm_input) > MAX_ITEMS:
        def _to_int_safe(x: Any, default: int) -> int:
            try:
                if x is None:
                    return default
                return int(x)
            except Exception:
                return default

        def _priority_key(v: Dict[str, Any]) -> tuple[int, int, int, int]:
            hs = 0 if bool(v.get("heuristicSelected")) else 1
            lang = str((v.get("language") or "")).strip().lower()
            is_en = 0 if lang == "en" else 1
            rank = _to_int_safe(v.get("rankPosition"), 1_000_000)
            view = -_to_int_safe(v.get("viewCount"), 0)
            # Lower tuple sorts first; so use negatives where needed above
            return (1 - hs, is_en, rank, view)

        # Sort and cap
        sorted_input = sorted(llm_input, key=_priority_key)
        capped = sorted_input[:MAX_ITEMS]
        skipped_ids = [str((v.get("videoId") or "")).strip() for v in sorted_input[MAX_ITEMS:]]
    
        try:
            _log_discovery_jsonl({
                "section": "home_selection",
                "direction": "input.capped",
                "before": len(llm_input),
                "after": len(capped),
                "skippedCount": len(skipped_ids),
                "skippedSample": skipped_ids[:10],
            })
            LOGGER.info("home_selection.input_capped before=%d after=%d", len(llm_input), len(capped))
        except Exception:
            pass
    
        llm_input = capped

        # Ensure dropped-by-capping items still get a clear skip_reason via heuristic fallback
        try:
            if skipped_ids:
                dropped_rows = [rows_by_id.get(vid) for vid in skipped_ids if rows_by_id.get(vid)]
                if dropped_rows:
                    predecisions.extend(_fallback_decisions(dropped_rows))  # type: ignore[arg-type]
                    try:
                        _log_discovery_jsonl({
                            "section": "home_selection",
                            "direction": "fallback.capped_excluded",
                            "count": len(dropped_rows),
                            "sample": skipped_ids[:10],
                            "jobId": job_id_env,
                            "runMarker": run_started_at,
                        })
                    except Exception:
                        pass
        except Exception:
            pass

        # missing_reasons initialized earlier
    if not _get_openrouter_key():
        missing_reasons.append("OPENROUTER_API_KEY")
    if not OPENROUTER_MODEL:
        missing_reasons.append("OPENROUTER_MODEL")

    # Track what was used for logging to agent_io_logs
    prompt_used: Optional[str] = None
    used_fallback: bool = False
    error_info: Optional[str] = None
    # PORT FIX (ours, #795 review): videos whose call no model answered because
    # of our own limits (the gate, or by hand): decided by nothing, so no
    # fallback is written for them, and they wait for the next run.
    home_waiting: Dict[str, str] = {}

    if missing_reasons:
        LOGGER.warning(
            "Missing OpenRouter config (%s); falling back to heuristic selections for %s.",
            ", ".join(missing_reasons),
            f"job {job_id_env}" if using_job_items else f"run {run_started_at}",
        )
        decisions = _fallback_decisions(rows)
        used_fallback = True
        prompt_used = f"fallback: missing config ({', '.join(missing_reasons)})"
        # discovery_llm.log: record fallback reason
        try:
            _log_discovery_jsonl({
                "section": "home_selection",
                "direction": "fallback",
                "reason": f"missing OpenRouter config ({', '.join(missing_reasons)})",
                "jobId": job_id_env,
                "runMarker": run_started_at,
            })
        except Exception:
            pass
    else:
        try:
            prompt = load_prompt()
            prompt_used = prompt
            # discovery_llm.log: input
            try:
                _log_discovery_jsonl({
                    "section": "home_selection",
                    "direction": "input",
                    "system": prompt,
                    "user": llm_input,
                    "jobId": job_id_env,
                    "runMarker": run_started_at,
                })
            except Exception:
                pass

            # Helper: robust per-chunk decision with split-and-retry and chunk-local fallback
            def _decide_chunk(chunk_items: Sequence[Dict[str, Any]], depth: int = 0) -> List[Dict[str, Any]]:
                asked = llm_waiting.mark()
                try:
                    return call_llm(prompt, chunk_items)
                except Exception as exc_chunk:
                    # PORT FIX (ours, #795 review): not answered by our own
                    # limits -> no split, no fallback; the chunk waits.
                    why = llm_waiting.not_answered_since(asked)
                    if why:
                        for it in chunk_items:
                            vid = str(it.get("videoId") or "").strip()
                            if vid:
                                home_waiting[vid] = why
                        return []
                    # Log the chunk-level error
                    try:
                        _log_discovery_jsonl({
                            "section": "home_selection",
                            "direction": "output.chunk.error",
                            "error": str(exc_chunk),
                            "depth": depth,
                            "size": len(chunk_items),
                            "jobId": job_id_env,
                            "runMarker": run_started_at,
                        })
                    except Exception:
                        pass
                    # Split and retry if possible
                    if len(chunk_items) > 1 and depth < 4:
                        mid = max(1, len(chunk_items) // 2)
                        left = _decide_chunk(chunk_items[:mid], depth + 1)
                        right = _decide_chunk(chunk_items[mid:], depth + 1)
                        return (left or []) + (right or [])
                    # Last resort: heuristic fallback for this chunk only
                    vids = [str((it.get("videoId") or "")).strip() for it in chunk_items if it.get("videoId")]
                    fb_rows = [rows_by_id.get(v) for v in vids if rows_by_id.get(v)]
                    fb = _fallback_decisions(fb_rows) if fb_rows else []
                    try:
                        _log_discovery_jsonl({
                            "section": "home_selection",
                            "direction": "fallback.chunk",
                            "count": len(fb),
                            "videoIds": vids[:20],
                            "jobId": job_id_env,
                            "runMarker": run_started_at,
                        })
                    except Exception:
                        pass
                    return fb

            # Chunked LLM calls to avoid token truncation and ensure coverage
            CHUNK_SIZE = int(get_setting_value("HOME_SELECTION_CHUNK_SIZE", os.getenv("HOME_SELECTION_CHUNK_SIZE", "20")))
            decisions: List[Dict[str, Any]] = []
            total_inputs = len(llm_input)
            for idx in range(0, total_inputs, CHUNK_SIZE):
                chunk = llm_input[idx: idx + CHUNK_SIZE]
                # discovery_llm.log: chunk input
                try:
                    _log_discovery_jsonl({
                        "section": "home_selection",
                        "direction": "input.chunk",
                        "chunkIndex": idx // CHUNK_SIZE,
                        "chunkSize": len(chunk),
                        "jobId": job_id_env,
                        "runMarker": run_started_at,
                    })
                except Exception:
                    pass
                chunk_decisions = _decide_chunk(chunk)
                # discovery_llm.log: chunk output
                try:
                    _log_discovery_jsonl({
                        "section": "home_selection",
                        "direction": "output.chunk",
                        "chunkIndex": idx // CHUNK_SIZE,
                        "chunkSize": len(chunk),
                        "decisionCount": len(chunk_decisions),
                        "jobId": job_id_env,
                        "runMarker": run_started_at,
                    })
                except Exception:
                    pass
                decisions.extend(chunk_decisions)

            # Normalize and deduplicate by videoId (first decision wins)
            def _normalize_vid(raw: Any) -> str:
                try:
                    s = str(raw or "").strip()
                except Exception:
                    return ""
                if not s:
                    return ""
                # If a full URL or query string was returned, extract the v= param or a 11-char YT id
                try:
                    # Extract v= parameter if present
                    import urllib.parse as _up
                    parsed = _up.urlparse(s)
                    if parsed.query:
                        qs = _up.parse_qs(parsed.query)
                        v = qs.get("v", [])
                        if v and isinstance(v[0], str) and v[0].strip():
                            s = v[0].strip()
                    # Remove trailing query params if any residual
                    if "watch?v=" in s:
                        s = s.split("watch?v=", 1)[-1].split("&", 1)[0].split("#", 1)[0].strip()
                except Exception:
                    pass
                # Fallback: find first 11-char YouTube-like id
                import re as _re
                m = _re.search(r"[A-Za-z0-9_-]{11}", s)
                if m:
                    return m.group(0)
                return s

            seen_ids: set[str] = set()
            unique_decisions: List[Dict[str, Any]] = []
            for d in decisions:
                vid = _normalize_vid(d.get("videoId"))
                if vid and vid not in seen_ids:
                    # Write back normalized id so downstream updates match DB ids exactly
                    d["videoId"] = vid
                    unique_decisions.append(d)
                    seen_ids.add(vid)
            decisions = unique_decisions

            # Coverage diagnostics + retry on missing, then fallback fill; finally force-fill any residual
            try:
                def _norm_input_maps(items: Sequence[Dict[str, Any]]) -> Tuple[set[str], Dict[str, Dict[str, Any]]]:
                    out_ids: set[str] = set()
                    by_id: Dict[str, Dict[str, Any]] = {}
                    for it in items:
                        vid = _normalize_vid(it.get("videoId"))
                        if vid:
                            out_ids.add(vid)
                            by_id[vid] = it
                    return out_ids, by_id

                input_ids, input_by_id = _norm_input_maps(llm_input)
                input_total_items = len(llm_input)
                input_unique_count = len(input_ids)
                duplicates_count = max(0, input_total_items - input_unique_count)

                found_ids = { _normalize_vid(d.get("videoId")) for d in decisions if d.get("videoId") }
                missing_ids = sorted([vid for vid in input_ids if vid not in found_ids])

                _log_discovery_jsonl({
                    "section": "home_selection",
                    "direction": "coverage",
                    "totalInputItems": input_total_items,
                    "totalUniqueInputIds": input_unique_count,
                    "duplicateInputCount": duplicates_count,
                    "decisionCount": len(decisions),
                    "uniqueDecisionCount": len(found_ids),
                    "missingCount": len(missing_ids),
                    "missingIdsSample": missing_ids[:10],
                    "jobId": job_id_env,
                    "runMarker": run_started_at,
                })

                # PORT FIX (ours, #795 review): a waiting video was not answered,
                # not missed; it is not asked again in this run.
                missing_ids = [vid for vid in missing_ids if vid not in home_waiting]

                # Single retry pass for missing IDs with a smaller batch to encourage full coverage
                if missing_ids:
                    retry_payload = [input_by_id[vid] for vid in missing_ids if vid in input_by_id]
                    if retry_payload:
                        try:
                            _log_discovery_jsonl({
                                "section": "home_selection",
                                "direction": "retry.input",
                                "retryCount": len(retry_payload),
                                "jobId": job_id_env,
                                "runMarker": run_started_at,
                            })
                        except Exception:
                            pass
                        asked_retry = llm_waiting.mark()
                        try:
                            retry_decisions = call_llm(prompt, retry_payload)
                        except Exception:
                            # PORT FIX (ours, #795 review): unanswered -> waiting
                            why = llm_waiting.not_answered_since(asked_retry)
                            if not why:
                                raise
                            for vid in missing_ids:
                                home_waiting[vid] = why
                            retry_decisions = []
                        # Normalize and merge retry decisions
                        for d in retry_decisions:
                            d_vid = _normalize_vid(d.get("videoId"))
                            if d_vid and d_vid not in found_ids:
                                d["videoId"] = d_vid
                                decisions.append(d)
                                found_ids.add(d_vid)

                        # Recompute missing after retry
                        missing_ids = sorted([vid for vid in input_ids
                                              if vid not in found_ids and vid not in home_waiting])

                        try:
                            _log_discovery_jsonl({
                                "section": "home_selection",
                                "direction": "retry.coverage",
                                "remainingMissing": len(missing_ids),
                                "remainingMissingSample": missing_ids[:10],
                                "jobId": job_id_env,
                                "runMarker": run_started_at,
                            })
                        except Exception:
                            pass

                # Fallback fill for any still-missing items (using heuristic signals from the DB rows)
                if missing_ids:
                    id_set = set(missing_ids)
                    rows_for_missing = [r for r in rows if _normalize_vid(r.get("yt_video_id")) in id_set]
                    if rows_for_missing:
                        fb = _fallback_decisions(rows_for_missing)
                        # Normalize and append
                        for d in fb:
                            d_vid = _normalize_vid(d.get("videoId"))
                            if d_vid and d_vid not in found_ids:
                                d["videoId"] = d_vid
                                decisions.append(d)
                                found_ids.add(d_vid)
                        _log_discovery_jsonl({
                            "section": "home_selection",
                            "direction": "fallback.fill",
                            "filled": len(fb),
                            "jobId": job_id_env,
                            "runMarker": run_started_at,
                        })

                # Force-fill for any residual missing IDs to guarantee 1:1 coverage by unique ID
                remaining = sorted([vid for vid in input_ids
                                    if vid not in found_ids and vid not in home_waiting])
                if remaining:
                    forced: List[Dict[str, Any]] = []
                    for vid in remaining:
                        forced.append({
                            "videoId": vid,
                            "status": "SKIPPED",
                            "skip_reason": "Skipped because no decision was returned by the model; defaulting to a conservative skip due to unclear AI relevance.",
                            "select_reason": None,
                            "relevanceScore": 1,
                            # LANE RULE (anooj 2026-12-14): no model decided this, so it is
                            # marked as a fallback and not recorded as the first selection.
                            "rationale": FALLBACK_RATIONALE,
                        })
                    decisions.extend(forced)
                    for vid in remaining:
                        found_ids.add(vid)
                    try:
                        _log_discovery_jsonl({
                            "section": "home_selection",
                            "direction": "coverage.forcefill",
                            "forcedCount": len(remaining),
                            "forcedIdsSample": remaining[:10],
                            "jobId": job_id_env,
                            "runMarker": run_started_at,
                        })
                    except Exception:
                        pass

                # Final de-dup to be safe
                tmp_seen: set[str] = set()
                merged: List[Dict[str, Any]] = []
                for d in decisions:
                    vid = _normalize_vid(d.get("videoId"))
                    if vid and vid not in tmp_seen:
                        d["videoId"] = vid
                        merged.append(d)
                        tmp_seen.add(vid)
                decisions = merged
            except Exception:
                pass

            # discovery_llm.log: merged output
            try:
                _log_discovery_jsonl({
                    "section": "home_selection",
                    "direction": "output.merged",
                    "decisions": decisions,
                    "jobId": job_id_env,
                    "runMarker": run_started_at,
                })
            except Exception:
                pass
        except Exception as exc:  # pragma: no cover - best effort logging
            LOGGER.exception(
                "LLM call failed for home recommendations (%s): %s",
                f"job {job_id_env}" if using_job_items else f"run {run_started_at}",
                exc,
            )
            # PORT FIX (ours, #795 review): the team's fallback, but never for a
            # video an unanswered call left waiting.
            decisions = _fallback_decisions(
                [r for r in rows if str(r.get("yt_video_id") or "").strip() not in home_waiting]
            )
            used_fallback = True
            error_info = str(exc)
            # discovery_llm.log: error
            try:
                _log_discovery_jsonl({
                    "section": "home_selection",
                    "direction": "error",
                    "error": str(exc),
                    "jobId": job_id_env,
                    "runMarker": run_started_at,
                })
            except Exception:
                pass

    # Merge predecisions (for excluded items) ensuring no duplicates by videoId
    if isinstance(predecisions, list) and predecisions:
        try:
            seen_ids: set[str] = set()
            for d in decisions:
                vid = str((d.get("videoId") or "")).strip()
                if vid:
                    seen_ids.add(vid)
            for d in predecisions:
                vid = str((d.get("videoId") or "")).strip()
                if vid and vid not in seen_ids:
                    decisions.append(d)
                    seen_ids.add(vid)
        except Exception:
            pass

    # Best-effort DB log of input/output for traceability
    try:
        log_agent_io(
            "home_selection",
            {"system": prompt_used or "<none>", "user": llm_input},
            {"decisions": decisions, "fallback": used_fallback, "error": error_info, "jobId": job_id_env, "runMarker": run_started_at},
            collection_id=None,
        )
    except Exception:
        # Do not disrupt pipeline if logging fails
        pass

    updates_with_score: List[Tuple[Any, ...]] = []
    rationale_by_video: Dict[str, str] = {}

    for decision in decisions:
        parsed = normalize_decision_with_score(decision)
        if not parsed:
            LOGGER.debug("Skipping malformed decision entry: %s", decision)
            continue
        video_id, status, skip_reason, select_reason, rationale, score = parsed
        # Persist rationale alongside relevance_score so APIs can display the score justification
        updates_with_score.append((video_id, status, skip_reason, select_reason, score, rationale))
        if rationale:
            rationale_by_video[video_id] = rationale

    # Server-side safeguard: only update DB status/skip_reason for "new-to-system" items.
    # Prefer the explicit new-video set (rows_job) when job-mode is active; otherwise fall back to llm_input.
    try:
        job_ids: set[str] = set()
        try:
            # rows_job exists only when using CURRENT_JOB_ID/RUN_ID path; each row has yt_video_id.
            job_ids = {
                str((r.get("yt_video_id") or "")).strip()
                for r in (rows_job or [])
                if r.get("yt_video_id")
            }
        except Exception:
            job_ids = set()
        if job_ids:
            allowed_update_ids = job_ids
        else:
            allowed_update_ids = {
                str((v.get("videoId") or "")).strip()
                for v in (llm_input or [])
                if v.get("videoId")
            }
    except Exception:
        allowed_update_ids = set()

    if allowed_update_ids:
        before_cnt = len(updates_with_score)
        updates_with_score = [u for u in updates_with_score if str(u[0]).strip() in allowed_update_ids]
        try:
            LOGGER.info(
                "home_selection.updates_filtered kept=%d dropped=%d",
                len(updates_with_score),
                before_cnt - len(updates_with_score),
            )
        except Exception:
            pass

    # PORT FIX (ours, #795 review): nothing is written for a waiting video
    # (whatever produced a decision for it), and the list keeps it.
    updates_with_score = without_waiting(updates_with_score, home_waiting)
    if home_waiting:
        llm_waiting.add("home", list(home_waiting), next(iter(home_waiting.values())))

    # Backward-compat projection for downstream usage (subtitles + logging)
    normalized: List[Tuple[str, str, Optional[str]]] = []
    for item in updates_with_score:
        try:
            vid, st, sr = item[0], item[1], item[2]
            normalized.append((vid, st, sr))
        except Exception:
            continue

    if not updates_with_score:
        LOGGER.warning(
            "No valid decisions produced for home %s; nothing to update.",
            f"job {job_id_env}" if using_job_items else f"run {run_started_at}",
        )
        return

    storage = PostgresStorage(POSTGRES_URL)
    try:
        decided_updates, fallback_updates = split_fallback_updates(updates_with_score)
        if decided_updates:
            storage.update_video_selection_with_score(decided_updates)
        if fallback_updates:
            # LANE RULE: the heuristic's verdict sets status, but is not recorded
            # as the first selection (selection_status stays as it was).
            LOGGER.info("home_selection.fallback_not_recorded count=%d", len(fallback_updates))
            storage.update_video_selection_with_score(fallback_updates, record_selection=False)
        # PORT FIX (ours, #795 review): decided now, so no longer waiting.
        llm_waiting.done("home", [str(u[0]).strip() for u in updates_with_score])
    finally:
        storage.close()

    # After selection: enqueue background audio prefetch for SELECTED videos
        try:
            from src.services import audio_prefetch  # type: ignore
            selected_ids_prefetch = [vid for (vid, status, _reason) in normalized if status == "SELECTED"]
            if selected_ids_prefetch:
                # Build watch URL lookup from fetched rows
                try:
                    watch_by_id = {}
                    metadata_by_id: Dict[str, Dict[str, Any]] = {}
                    for rvid, r in (rows_by_id or {}).items():
                        try:
                            w = r.get("watch_url") if isinstance(r, dict) else None
                            if rvid and w:
                                watch_by_id[rvid] = w
                            if rvid and isinstance(r, dict):
                                rp = r.get("raw_payload") or {}
                                rapid = rp.get("rapidapi") if isinstance(rp, dict) else None
                                if rapid:
                                    metadata_by_id[rvid] = rapid
                        except Exception:
                            continue
                except Exception:
                    watch_by_id = {}
                    metadata_by_id = {}
                for vid in selected_ids_prefetch:
                    try:
                        audio_prefetch.enqueue(vid, watch_by_id.get(vid), metadata_by_id.get(vid))
                    except Exception:
                        continue
                # Optional: wait briefly for daemon prefetch threads to complete so files are written
                try:
                    try:
                        _wait_s = float(os.getenv("PREFETCH_WAIT_SECONDS", "10") or 10)
                    except Exception:
                        _wait_s = 10.0
                    if _wait_s and _wait_s > 0:
                        audio_prefetch.wait_for_idle(_wait_s)
                        try:
                            LOGGER.info("home_selection.prefetch_wait seconds=%.1f", _wait_s)
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            # Best-effort prefetch; never block selection pipeline
            pass

    # After selection: download subtitles for SELECTED videos, update DB srt_path, then clean+persist to transcripts.subtitle
    try:
        selected_ids = [vid for (vid, status, _reason) in normalized if status == "SELECTED"]
        sublogger = _subtitle_logger()
        sublogger.info(f"subtitle.batch total={len(selected_ids)}")
        if selected_ids:
            out_dir = Path("./downloads")
            out_dir.mkdir(exist_ok=True)
            processor = TranscriptProcessor(subtitle_dir=str(out_dir), cleaned_dir=str(Path("./cleaned_subtitles")))

            updated = 0
            with get_bg_connection() as conn:
                for vid in selected_ids:
                    try:
                        sublogger.info(f"subtitle.download.start video_id={vid}")
                        # Use the shared, ban-free SRT fetcher (RapidAPI → transcript-api).
                        # No yt-dlp = no 429 storms.
                        from src.agents.srt_fetcher import fetch_srt as _fetch_srt_shared
                        srt_path, _sr_reason, _sr_extras = _fetch_srt_shared(vid)
                        if srt_path:
                            sublogger.info(f"subtitle.download.success video_id={vid} path={srt_path}")
                            with conn.cursor() as cur:
                                cur.execute(
                                    """
                                    UPDATE videos
                                    SET srt_path = %s,
                                        updated_at = NOW()
                                    WHERE yt_video_id = %s
                                    """,
                                    (srt_path, vid),
                                )
                            updated += 1
                        else:
                            sublogger.warning(f"subtitle.download.missing video_id={vid}")

                        # Process cleaned transcript -> transcripts.subtitle
                        try:
                            sublogger.info(f"subtitle.clean.start video_id={vid}")
                            _res = processor.process_video(vid)
                            sublogger.info(
                                f"subtitle.clean.saved video_id={vid} segments={_res.get('segments')} db_rows={_res.get('db_subtitle_rows')}"
                            )
                        except Exception as pe:
                            sublogger.error(f"subtitle.clean.error video_id={vid} error={pe}")
                            LOGGER.debug("TranscriptProcessor failed for %s: %s", vid, pe)
                    except Exception as e:
                        sublogger.error(f"subtitle.download.error video_id={vid} error={e}")
                        LOGGER.debug("Subtitle download failed for %s: %s", vid, e)

                try:
                    conn.commit()
                except Exception:
                    pass

            LOGGER.info("Downloaded subtitles for %d/%d selected videos.", updated, len(selected_ids))
    except Exception as e:
        LOGGER.debug("Post-selection subtitle workflow failed: %s", e)

    LOGGER.info(
        "Home selection agent processed %d videos for run %s (selected=%d skipped=%d).",
        len(normalized),
        run_started_at,
        sum(1 for _, status, _ in normalized if status == "SELECTED"),
        sum(1 for _, status, _ in normalized if status == "SKIPPED"),
    )
    if rationale_by_video:
        LOGGER.debug("Sample rationales: %s", json.dumps(rationale_by_video, ensure_ascii=False)[:500])
