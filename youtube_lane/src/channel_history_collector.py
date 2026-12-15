"""
Channel history collection implementation (MVP).

Features (best-effort, idempotent):
- Determines target channels (explicit list or all subscribed from DB)
- Stratified sampling across channels up to sample_size
- Collects recent videos per channel using RapidAPI channel/videos when configured,
  with fallback to existing DB videos if RapidAPI is unavailable
- Upserts sampled videos into the canonical videos table
- Records a run into ingestion_runs (source='CHANNEL_HISTORY') via telemetry
- Logs per-run mapping rows into channel_history_run_items

Notes:
- AI classification (is_ai_related) is left to a subsequent step/agent; this function focuses on sampling and persistence.
- Metrics endpoint in src/api/routes/channel_history.py expects is_ai_related to be set later.
"""
from typing import List, Optional, Dict, Any, Tuple
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import json
import re

logger = logging.getLogger("yt.channel_history_collector")
 
# Dedicated RapidAPI logger for channel history input/response
RAPID_LOGGER = logging.getLogger("yt.channel_history_rapid")
try:
    RAPID_LOGGER.setLevel((os.getenv("LOG_LEVEL", "INFO") or "INFO").upper())
except Exception:
    RAPID_LOGGER.setLevel(logging.INFO)
RAPID_LOGGER.propagate = False
if not RAPID_LOGGER.handlers:
    try:
        log_dir = Path(os.getenv("LOG_DIR") or "logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "channel_history_rapid.log"
        fh = logging.FileHandler(log_path, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s rapidapi.history %(message)s"))
        try:
            fh.setLevel((os.getenv("LOG_LEVEL", "INFO") or "INFO").upper())
        except Exception:
            pass
        RAPID_LOGGER.addHandler(fh)
    except Exception:
        # best-effort; no stdout spam
        pass

# Control how many characters of RapidAPI HTTP bodies are logged.
try:
    _LOG_BODY_MAX = int(os.getenv("RAPIDAPI_LOG_BODY_MAX_CHARS", "0") or "0")
except Exception:
    _LOG_BODY_MAX = 0

def _log_body_preview(text: object) -> str:
    try:
        s = "" if text is None else str(text)
    except Exception:
        try:
            s = repr(text)
        except Exception:
            s = ""
    if _LOG_BODY_MAX and _LOG_BODY_MAX > 0:
        return s[:_LOG_BODY_MAX]
    return s

# Optional dependencies used when DB is configured
try:  # pragma: no cover
    import psycopg  # type: ignore
    from psycopg.rows import dict_row  # type: ignore
except Exception:  # pragma: no cover
    psycopg = None  # type: ignore

try:
    from src.db_pool import get_bg_connection
except Exception:  # pragma: no cover
    get_bg_connection = None  # type: ignore

try:  # pragma: no cover
    import httpx  # type: ignore
except Exception:  # pragma: no cover
    httpx = None  # type: ignore

try:
    from src.telemetry import build_client_from_config, RunTracker  # type: ignore
except Exception:  # pragma: no cover
    build_client_from_config = None  # type: ignore
    RunTracker = None  # type: ignore

try:
    from src.storage import PostgresStorage  # type: ignore
except Exception:  # pragma: no cover
    PostgresStorage = None  # type: ignore

# Optional settings provider for secrets (DB-backed), fallback to env
try:  # pragma: no cover
    from src.settings_provider import get_secret as _get_secret  # type: ignore
except Exception:  # pragma: no cover
    def _get_secret(key: str, default: Optional[str] = None) -> Optional[str]:
        val = os.getenv(key)
        return val.strip() if isinstance(val, str) and val.strip() != "" else default

# Optional LLM selector for AI-related classification of NEW videos
try:  # pragma: no cover
    from src.agents.home_recommendation_selection_agent import call_llm as _home_call_llm  # type: ignore
except Exception:  # pragma: no cover
    _home_call_llm = None  # type: ignore


def _resolve_sample_size(sample_size: Optional[int]) -> int:
    if sample_size is None:
        try:
            sample_size = int(os.getenv("CHANNEL_HISTORY_SAMPLE_SIZE", "100"))
        except Exception:
            sample_size = 100
    if sample_size < 2:
        return 2
    if sample_size > 500:
        return 500
    return int(sample_size)


def _read_postgres_url() -> Optional[str]:
    # Prefer env; fallback to config.yml via telemetry builder if available
    pg = os.getenv("POSTGRES_URL")
    if pg:
        return pg
    try:
        if build_client_from_config is not None:
            # Try to read config to resolve storage DSN without creating a client
            from pathlib import Path
            cfg_path = Path("config/config.yml")
            if cfg_path.exists():
                client = build_client_from_config(cfg_path)
                return client.postgres_url  # type: ignore[attr-defined]
    except Exception:
        pass
    return None


def _fetch_target_channels(postgres_url: Optional[str], provided_ids: Optional[List[str]]) -> List[Tuple[str, Optional[int]]]:
    """
    Returns a list of (yt_channel_id, subscribers_est) to consider.
    - If provided_ids is given: return ALL provided ids (sanitized), enriching subscribers_est from DB when available.
    - Otherwise: return ALL channels from the DB (both subscribed and unsubscribed), with subscribers_est when available.
    - Only includes channels where: sampled_count < min(100, total_channel_videos)
      This handles both:
      * Channels with >100 videos: keep sampling until we have 100 samples
      * Channels with <100 videos: keep sampling until we have all available videos
    """
    ids: List[Tuple[str, Optional[int]]] = []
    sanitized: List[str] = []
    try:
        sanitized = [str(c).strip() for c in (provided_ids or []) if str(c or "").strip()]
    except Exception:
        sanitized = []

    # If DB not available, return sanitized provided ids or empty list
    if get_bg_connection is None:
        if provided_ids:
            return [(cid, None) for cid in sanitized]
        return []

    try:
        with get_bg_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                if sanitized:
                    # Fetch channels, checking sampled count vs available videos
                    # Only include channels where sampled_count < least(100, total_available_videos)
                    cur.execute(
                        """
                        WITH channel_stats AS (
                            SELECT
                                c.yt_channel_id,
                                c.subscribers_est,
                                COALESCE(COUNT(DISTINCT chr.yt_video_id), 0) AS sampled_count,
                                COALESCE(COUNT(DISTINCT v.yt_video_id), 0) AS total_videos
                            FROM channels c
                            LEFT JOIN channel_history_run_items chr ON chr.yt_channel_id = c.yt_channel_id
                            LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id
                            WHERE c.yt_channel_id = ANY(%s)
                            GROUP BY c.yt_channel_id, c.subscribers_est
                        )
                        SELECT yt_channel_id, subscribers_est, sampled_count, total_videos
                        FROM channel_stats
                        WHERE sampled_count < LEAST(100, GREATEST(total_videos, 1))
                        """,
                        (sanitized,),
                    )
                    rows = cur.fetchall() or []
                    subs_by_id: Dict[str, Optional[int]] = {}
                    filtered_ids: List[str] = []
                    for r in rows:
                        cid = (r.get("yt_channel_id") or "").strip()
                        sub = r.get("subscribers_est")
                        sampled_ct = int(r.get("sampled_count") or 0)
                        total_ct = int(r.get("total_videos") or 0)
                        if cid:
                            subs_by_id[cid] = int(sub) if isinstance(sub, int) else None
                            filtered_ids.append(cid)
                            logger.info(f"Channel {cid} included (sampled={sampled_ct}, total_videos={total_ct}, target={min(100, max(total_ct, 1))})")
                    # Log excluded channels
                    excluded = set(sanitized) - set(filtered_ids)
                    if excluded:
                        logger.info(f"Excluded {len(excluded)} channels (already fully sampled): {list(excluded)[:5]}")
                    # Preserve caller-provided order, only include channels that passed the filter
                    return [(cid, subs_by_id.get(cid)) for cid in sanitized if cid in filtered_ids]
                else:
                    # No provided list -> return ALL channels (subscribed and unsubscribed)
                    # Only include channels where sampled_count < least(100, total_available_videos)
                    cur.execute(
                        """
                        WITH channel_stats AS (
                            SELECT
                                c.yt_channel_id,
                                c.subscribers_est,
                                COALESCE(COUNT(DISTINCT chr.yt_video_id), 0) AS sampled_count,
                                COALESCE(COUNT(DISTINCT v.yt_video_id), 0) AS total_videos
                            FROM channels c
                            LEFT JOIN channel_history_run_items chr ON chr.yt_channel_id = c.yt_channel_id
                            LEFT JOIN videos v ON v.yt_channel_id = c.yt_channel_id
                            GROUP BY c.yt_channel_id, c.subscribers_est
                        )
                        SELECT yt_channel_id, subscribers_est, sampled_count, total_videos
                        FROM channel_stats
                        WHERE sampled_count < LEAST(100, GREATEST(total_videos, 1))
                        """
                    )
                    rows = cur.fetchall() or []
                    total_channels = 0
                    for r in rows:
                        cid = (r.get("yt_channel_id") or "").strip()
                        sub = r.get("subscribers_est")
                        sampled_ct = int(r.get("sampled_count") or 0)
                        total_ct = int(r.get("total_videos") or 0)
                        if cid:
                            ids.append((cid, int(sub) if isinstance(sub, int) else None))
                            total_channels += 1
                    logger.info(f"Fetched {total_channels} channels needing more samples (filtered by sampled vs total_videos)")
    except Exception:
        # Fallback: return provided ids if DB query fails
        if sanitized:
            return [(cid, None) for cid in sanitized]
    return ids


def _distribute_quota(channels: List[Tuple[str, Optional[int]]], sample_size: int) -> List[Tuple[str, int]]:
    """Return per-channel quotas as list of (channel_id, quota) summing to sample_size."""
    if not channels or sample_size <= 0:
        return []
    n = len(channels)
    base = max(1, sample_size // n)
    quotas = [(cid, base) for cid, _ in channels]
    assigned = base * n
    remaining = max(0, sample_size - assigned)
    # Distribute remainders by subscribers_est desc (None treated as 0)
    ordered = sorted(enumerate(channels), key=lambda t: int(t[1][1] or 0), reverse=True)
    i = 0
    while remaining > 0 and i < len(ordered):
        idx = ordered[i][0]
        cid, q = quotas[idx]
        quotas[idx] = (cid, q + 1)
        remaining -= 1
        i += 1
        if i >= len(ordered):
            i = 0
    return quotas


def _rapidapi_headers(api_key: str, host: str) -> Dict[str, str]:
    return {
        "X-RapidAPI-Key": api_key,
        "X-RapidAPI-Host": host,
        "Content-Type": "application/json",
    }


def _resolve_rapidapi_cfg() -> Tuple[Optional[str], str, str, Optional[str]]:
    """Return (api_key, host, base_url, cgeo) for RapidAPI channel videos endpoint.

    Precedence for API key: DB settings (get_secret) -> env -> None.
    Keys tried: RAPID_API_KEY, RAPIDAPI_KEY, RAPIDAPI_TEST_KEY (dev only).
    """
    key = (
        (_get_secret("RAPID_API_KEY") or _get_secret("RAPIDAPI_KEY"))
        or os.getenv("RAPID_API_KEY")
        or os.getenv("RAPIDAPI_KEY")
        or os.getenv("RAPIDAPI_TEST_KEY")
        or None
    )
    host = (os.getenv("RAPIDAPI_HOST") or "yt-api.p.rapidapi.com").strip() or "yt-api.p.rapidapi.com"
    base_url = (os.getenv("RAPIDAPI_CHANNEL_VIDEOS_URL") or f"https://{host}/channel/videos").strip() or f"https://{host}/channel/videos"
    cgeo = (os.getenv("RAPID_CGEO") or "").strip() or None
    return key, host, base_url, cgeo


def _parse_int(val: Any) -> Optional[int]:
    try:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return int(val)
        s = str(val).replace(",", "").strip()
        if not s:
            return None
        return int(float(s))
    except Exception:
        return None


def _load_history_selection_prompt() -> str:
    """Load LLM selection prompt for history collection (re-use home selection prompt)."""
    # Allow override via env
    override = os.getenv("HISTORY_PROMPT_FILE") or os.getenv("KEYWORD_PROMPT_FILE")
    path: str
    try:
        if override:
            path = override if os.path.isabs(override) else os.path.abspath(override)
        else:
            here = os.path.dirname(__file__)
            path = os.path.abspath(os.path.join(here, "..", "prompts", "home_selection_prompt.txt"))
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except Exception:
        # Minimal fallback
        return "You are an AI selection agent. Return a JSON object with {\"decisions\": [...]} including status, reasons, and score."


# Negative statuses for AI-related fallback logic
# Only these are considered "negative" across collection enrichment and metrics refresh.
# Any other statuses are treated as non-negative for AI derivation unless explicitly classified.
NEGATIVE_STATUSES = {
    "NEW",
    "SKIPPED",
    "REJECTED",
}

def refresh_channel_history_metrics(channel_ids: Optional[List[str]] = None) -> Dict[str, Any]:  # refresh_channel_history_metrics()
    """
    Recompute and persist per-channel metrics for total videos and history-collected subsets.

    Rules:
      - Positive statuses = all except {NEW, SKIPPED, REJECTED}
      - AI-related = COALESCE(is_ai_related, status IN positive_statuses)
      - History subset = videos with in_history_collection = TRUE
        Fallback when column missing: videos that appear in channel_history_run_items

    Persists results into channel_history_metrics_cache (JSONB) so admin UI can render quickly.

    Args:
      channel_ids: Optional list of specific channel ids; if None/empty, processes all channels found in videos.

    Returns:
      { "updated": int, "channels": int }
    """
    postgres_url = _read_postgres_url()
    if get_bg_connection is None:
        return {"updated": 0, "channels": 0, "message": "Database not configured"}

    ids: List[str] = []
    try:
        ids = [str(c).strip() for c in (channel_ids or []) if str(c or "").strip()]
    except Exception:
        ids = []

    # Primary SQL uses videos.in_history_collection; we'll fallback to join against channel_history_run_items if column is absent
    WHERE_FILTER = ""
    params: List[Any] = []
    if ids:
        WHERE_FILTER = "WHERE v.yt_channel_id = ANY(%s)"
        params.append(ids)

    # Use a Python list so psycopg adapts to PostgreSQL text[] for ANY(...)
    # Keep this in sync with NEGATIVE_STATUSES constant above.
    POS_NEG = list(NEGATIVE_STATUSES)

    sql_primary = f"""
        WITH base AS (
            SELECT
                v.yt_channel_id,
                v.is_ai_related,
                v.status::text AS status,
                COALESCE(v.view_count, 0) AS view_count,
                COALESCE(v.in_history_collection, FALSE) AS in_hist
            FROM videos v
            {WHERE_FILTER}
        )
        SELECT
            yt_channel_id,
            COUNT(*) AS total_videos,
            COUNT(*) FILTER (WHERE NOT (status = ANY(%s))) AS total_positive_count,
            ROUND(COUNT(*) FILTER (WHERE NOT (status = ANY(%s)))::NUMERIC / NULLIF(COUNT(*), 0), 4) AS total_positive_ratio,
            COUNT(*) FILTER (WHERE COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS total_ai_count,
            COUNT(*) FILTER (WHERE NOT COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS total_non_ai_count,
            COALESCE(SUM(view_count) FILTER (WHERE COALESCE(is_ai_related, NOT (status = ANY(%s)))), 0) AS total_ai_views,
            COALESCE(SUM(view_count) FILTER (WHERE NOT (status = ANY(%s))), 0) AS total_positive_views,

            COUNT(*) FILTER (WHERE in_hist) AS history_videos,
            COUNT(*) FILTER (WHERE in_hist AND NOT (status = ANY(%s))) AS history_positive_count,
            ROUND(COUNT(*) FILTER (WHERE in_hist AND NOT (status = ANY(%s)))::NUMERIC / NULLIF(COUNT(*) FILTER (WHERE in_hist), 0), 4) AS history_positive_ratio,
            COUNT(*) FILTER (WHERE in_hist AND COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS history_ai_count,
            COUNT(*) FILTER (WHERE in_hist AND NOT COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS history_non_ai_count,
            COALESCE(SUM(view_count) FILTER (WHERE in_hist AND COALESCE(is_ai_related, NOT (status = ANY(%s)))), 0) AS history_ai_views,
            COALESCE(SUM(view_count) FILTER (WHERE in_hist AND NOT (status = ANY(%s))), 0) AS history_positive_views,
            ROUND(COUNT(*) FILTER (WHERE in_hist AND COALESCE(is_ai_related, NOT (status = ANY(%s))))::NUMERIC / NULLIF(COUNT(*) FILTER (WHERE in_hist), 0), 4) AS history_ai_ratio
        FROM base
        GROUP BY yt_channel_id
    """

    # Fallback SQL when in_history_collection column is missing
    sql_fallback = f"""
        WITH base AS (
            SELECT
                v.yt_channel_id,
                v.is_ai_related,
                v.status::text AS status,
                COALESCE(v.view_count, 0) AS view_count,
                EXISTS (
                    SELECT 1 FROM channel_history_run_items chr
                    WHERE chr.yt_video_id = v.yt_video_id
                ) AS in_hist
            FROM videos v
            {WHERE_FILTER}
        )
        SELECT
            yt_channel_id,
            COUNT(*) AS total_videos,
            COUNT(*) FILTER (WHERE NOT (status = ANY(%s))) AS total_positive_count,
            ROUND(COUNT(*) FILTER (WHERE NOT (status = ANY(%s)))::NUMERIC / NULLIF(COUNT(*), 0), 4) AS total_positive_ratio,
            COUNT(*) FILTER (WHERE COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS total_ai_count,
            COUNT(*) FILTER (WHERE NOT COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS total_non_ai_count,
            COALESCE(SUM(view_count) FILTER (WHERE COALESCE(is_ai_related, NOT (status = ANY(%s)))), 0) AS total_ai_views,
            COALESCE(SUM(view_count) FILTER (WHERE NOT (status = ANY(%s))), 0) AS total_positive_views,

            COUNT(*) FILTER (WHERE in_hist) AS history_videos,
            COUNT(*) FILTER (WHERE in_hist AND NOT (status = ANY(%s))) AS history_positive_count,
            ROUND(COUNT(*) FILTER (WHERE in_hist AND NOT (status = ANY(%s)))::NUMERIC / NULLIF(COUNT(*) FILTER (WHERE in_hist), 0), 4) AS history_positive_ratio,
            COUNT(*) FILTER (WHERE in_hist AND COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS history_ai_count,
            COUNT(*) FILTER (WHERE in_hist AND NOT COALESCE(is_ai_related, NOT (status = ANY(%s)))) AS history_non_ai_count,
            COALESCE(SUM(view_count) FILTER (WHERE in_hist AND COALESCE(is_ai_related, NOT (status = ANY(%s)))), 0) AS history_ai_views,
            COALESCE(SUM(view_count) FILTER (WHERE in_hist AND NOT (status = ANY(%s))), 0) AS history_positive_views,
            ROUND(COUNT(*) FILTER (WHERE in_hist AND COALESCE(is_ai_related, NOT (status = ANY(%s))))::NUMERIC / NULLIF(COUNT(*) FILTER (WHERE in_hist), 0), 4) AS history_ai_ratio
        FROM base
        GROUP BY yt_channel_id
    """

    updated = 0
    total_channels = 0
    try:
        with get_bg_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                # Ensure cache table exists
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS channel_history_metrics_cache (
                        yt_channel_id TEXT PRIMARY KEY REFERENCES channels(yt_channel_id) ON UPDATE CASCADE ON DELETE CASCADE,
                        metrics JSONB NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )

                # Try primary computation first
                try:
                    cur.execute(
                        sql_primary,
                        tuple(
                            params
                            + [
                                POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG,
                                POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG,
                                POS_NEG,
                            ]
                        ),
                    )
                except Exception as e:
                    # Reset and try fallback (likely in_history_collection column missing)
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    cur.execute(
                        sql_fallback,
                        tuple(
                            params
                            + [
                                POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG,
                                POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG, POS_NEG,
                                POS_NEG,
                            ]
                        ),
                    )

                rows = cur.fetchall() or []
                total_channels = len(rows)

                for r in rows:
                    cid = str(r.get("yt_channel_id") or "")
                    if not cid:
                        continue
                    metrics_obj: Dict[str, Any] = {
                        "total": {
                            "videosCount": int(r.get("total_videos") or 0),
                            "positiveCount": int(r.get("total_positive_count") or 0),
                            "positiveRatio": float(r.get("total_positive_ratio") or 0),
                            "aiCount": int(r.get("total_ai_count") or 0),
                            "nonAiCount": int(r.get("total_non_ai_count") or 0),
                            "aiViews": int(r.get("total_ai_views") or 0),
                            "positiveViews": int(r.get("total_positive_views") or 0),
                        },
                        "history": {
                            "videosCount": int(r.get("history_videos") or 0),
                            "positiveCount": int(r.get("history_positive_count") or 0),
                            "positiveRatio": float(r.get("history_positive_ratio") or 0),
                            "aiCount": int(r.get("history_ai_count") or 0),
                            "nonAiCount": int(r.get("history_non_ai_count") or 0),
                            "aiViews": int(r.get("history_ai_views") or 0),
                            "positiveViews": int(r.get("history_positive_views") or 0),
                            "aiRatio": float(r.get("history_ai_ratio") or 0),
                        },
                    }

                    cur.execute(
                        """
                        INSERT INTO channel_history_metrics_cache (yt_channel_id, metrics, updated_at)
                        VALUES (%s, %s::jsonb, NOW())
                        ON CONFLICT (yt_channel_id)
                        DO UPDATE SET metrics = EXCLUDED.metrics, updated_at = NOW()
                        """,
                        (cid, json.dumps(metrics_obj, ensure_ascii=False)),
                    )

                    # Also persist onto channels table columns
                    cur.execute(
                        """
                        UPDATE channels SET
                            history_total_videos_count = %s,
                            history_total_positive_count = %s,
                            history_total_positive_ratio = %s,
                            history_total_ai_count = %s,
                            history_total_non_ai_count = %s,
                            history_total_ai_views = %s,
                            history_total_positive_views = %s,
                            history_videos_count = %s,
                            history_positive_count = %s,
                            history_positive_ratio = %s,
                            history_ai_count = %s,
                            history_non_ai_count = %s,
                            history_ai_views = %s,
                            history_positive_views = %s,
                            history_ai_ratio = %s,
                            updated_at = NOW()
                        WHERE yt_channel_id = %s
                        """,
                        (
                            metrics_obj["total"]["videosCount"],
                            metrics_obj["total"]["positiveCount"],
                            metrics_obj["total"]["positiveRatio"],
                            metrics_obj["total"]["aiCount"],
                            metrics_obj["total"]["nonAiCount"],
                            metrics_obj["total"]["aiViews"],
                            metrics_obj["total"]["positiveViews"],
                            metrics_obj["history"]["videosCount"],
                            metrics_obj["history"]["positiveCount"],
                            metrics_obj["history"]["positiveRatio"],
                            metrics_obj["history"]["aiCount"],
                            metrics_obj["history"]["nonAiCount"],
                            metrics_obj["history"]["aiViews"],
                            metrics_obj["history"]["positiveViews"],
                            metrics_obj["history"]["aiRatio"],
                            cid,
                        ),
                    )
                    updated += 1

            conn.commit()
    except Exception as e:
        logger.exception("Failed to refresh channel history metrics: %s", e)
        return {"updated": updated, "channels": total_channels, "error": str(e)}

    return {"updated": updated, "channels": total_channels}


def refresh_ai_flags_from_status(channel_ids: Optional[List[str]] = None) -> Dict[str, Any]:  # refresh_ai_flags_from_status()
    """
    Re-derive videos.is_ai_related based solely on the unified negative status set
    (NEW, SKIPPED, REJECTED) for all videos, optionally scoped to provided channel_ids.

    Rules:
      is_ai_related = FALSE if status IN NEGATIVE_STATUSES else TRUE

    This does not fetch/collect any new data and does not call any LLMs.

    Returns: { "updated": int, "channels": int }
    """
    postgres_url = _read_postgres_url()
    if get_bg_connection is None:
        return {"updated": 0, "channels": 0, "message": "Database not configured"}

    ids: List[str] = []
    try:
        ids = [str(c).strip() for c in (channel_ids or []) if str(c or "").strip()]
    except Exception:
        ids = []

    where_filter = ""
    params: List[Any] = []
    if ids:
        where_filter = "WHERE yt_channel_id = ANY(%s)"
        params.append(ids)

    neg_list = list(NEGATIVE_STATUSES)

    updated = 0
    channels = 0
    try:
        with get_bg_connection() as conn:
            with conn.cursor() as cur:
                # Count distinct channels affected (before update to be robust)
                cur.execute(f"SELECT COUNT(DISTINCT yt_channel_id) FROM videos {where_filter}", tuple(params))
                row = cur.fetchone()
                if row and row[0] is not None:
                    channels = int(row[0])

                # Perform the update in one pass
                # Use status::text comparison against provided NEGATIVE_STATUSES list
                if ids:
                    cur.execute(
                        """
                        UPDATE videos
                        SET is_ai_related = CASE WHEN status::text = ANY(%s) THEN FALSE ELSE TRUE END,
                            ai_classification_source = 'status',
                            ai_classified_at = NOW(),
                            updated_at = NOW()
                        WHERE yt_channel_id = ANY(%s)
                          AND (ai_classification_source IS NULL OR ai_classification_source = 'status')
                        """,
                        (neg_list, ids),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE videos
                        SET is_ai_related = CASE WHEN status::text = ANY(%s) THEN FALSE ELSE TRUE END,
                            ai_classification_source = 'status',
                            ai_classified_at = NOW(),
                            updated_at = NOW()
                        WHERE (ai_classification_source IS NULL OR ai_classification_source = 'status')
                        """,
                        (neg_list,),
                    )

                updated = int(cur.rowcount or 0)
            conn.commit()
    except Exception as e:
        logger.exception("Failed to refresh AI flags from status: %s", e)
        return {"updated": updated, "channels": channels, "error": str(e)}

    return {"updated": updated, "channels": channels}

async def _fetch_channel_videos_via_rapidapi(channel_id: str, limit: int) -> List[Dict[str, Any]]:
    """
    Fetch up to `limit` videos for a channel using RapidAPI /channel/videos with pagination.
    Returns a list of normalized dicts with at least: videoId, title, publishedAt, lengthText, viewCount.

    Channel identifier handling (two cases only):
    - If channel_id starts with '@' (YouTube handle), call RapidAPI with forUsername=<handle> and do NOT send 'id'.
    - Otherwise, call RapidAPI with id=<channel_id> (covers canonical UC... IDs and any non-handle identifiers).

    Pagination param notice (per provider schema):
    - Request uses token=<string> to fetch subsequent pages
    - Response returns continuation=<string>; we read this and pass it back as token on the next request

    Sorting:
    - We include sort_by, defaulting to 'popular' (override via env RAPIDAPI_SORT_BY)
    """
    key, host, base_url, cgeo = _resolve_rapidapi_cfg()
    # Log and short-circuit when RapidAPI is not configured
    if not key or httpx is None:
        try:
            params_preview = {"id": channel_id, **({"cgeo": cgeo} if cgeo else {})}
            RAPID_LOGGER.info(
                "request channel_id=%s attempt=%d url=%s params=%s host=%s",
                channel_id,
                1,
                base_url,
                params_preview,
                host,
            )
            RAPID_LOGGER.info(
                "response channel_id=%s attempt=%d status=%s body=%s",
                channel_id,
                1,
                401 if not key else "client_not_available",
                _log_body_preview("Missing RapidAPI key" if not key else "httpx not available"),
            )
        except Exception:
            pass
        return []
    results: List[Dict[str, Any]] = []
    # Build params depending on identifier type (two conditions as requested)
    ch_raw = channel_id if isinstance(channel_id, str) else str(channel_id)
    ch = ch_raw.strip()
    params: Dict[str, str]
    try:
        if ch.startswith("@"):  # explicit handle (as requested)
            params = {"forUsername": ch}
        else:
            params = {"id": ch}
        
    except Exception:
        params = {"id": ch}

    # sort_by support (default popular; can override via env)
    sort_by = (os.getenv("RAPIDAPI_SORT_BY") or "popular").strip() or "popular"
    params["sort_by"] = sort_by

    if cgeo:
        params["cgeo"] = cgeo
    continuation: Optional[str] = None
    timeout = float(os.getenv("RAPIDAPI_TIMEOUT_SEC", "30") or 30)
    max_pages = int(os.getenv("RAPIDAPI_MAX_PAGES", "10") or 10)
    pages = 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout)) as client:
        while len(results) < limit and pages < max_pages:
            if continuation:
                # Provider expects request param name 'token' while response key is 'continuation'
                params = {**params, "token": continuation}
            attempt = pages + 1
            # Log request (never logs API key)
            try:
                RAPID_LOGGER.info(
                    "request channel_id=%s attempt=%d url=%s params=%s host=%s",
                    channel_id,
                    attempt,
                    base_url,
                    params,
                    host,
                )
            except Exception:
                pass
            try:
                resp = await client.get(base_url, headers=_rapidapi_headers(key, host), params=params)
            except Exception as e:
                try:
                    RAPID_LOGGER.info(
                        "response channel_id=%s attempt=%d status=%s body=%s",
                        channel_id,
                        attempt,
                        "request_error",
                        _log_body_preview(str(e)),
                    )
                except Exception:
                    pass
                break
            pages += 1
            sc = resp.status_code
            body_preview = _log_body_preview(getattr(resp, "text", ""))
            try:
                RAPID_LOGGER.info(
                    "response channel_id=%s attempt=%d status=%s body=%s",
                    channel_id,
                    attempt,
                    sc,
                    body_preview,
                )
            except Exception:
                pass
            if sc != 200:
                break
            payload = resp.json()
            # Response provides 'continuation'; pass it back as 'token' on next request
            continuation = payload.get("continuation") if isinstance(payload, dict) else None
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, list):
                break
            for item in data:
                if not isinstance(item, dict):
                    continue
                if (item.get("type") or "video").lower() != "video":
                    continue
                vid = (item.get("videoId") or "").strip()
                if not vid:
                    continue
                pub_iso = item.get("publishedAt") or item.get("publishDate") or item.get("uploadedAt")
                results.append(
                    {
                        "videoId": vid,
                        "title": (item.get("title") or "").strip(),
                        "publishedAt": pub_iso,
                        "lengthText": item.get("lengthText") or item.get("durationText"),
                        "viewCount": _parse_int(item.get("viewCount") or item.get("views")),
                        "channelId": (item.get("channelId") or channel_id),
                    }
                )
            if not continuation:
                break
    # Return all items from the last fetched page even if it exceeds 'limit'.
    # The loop condition prevents fetching a NEW page once the limit has been reached/exceeded.
    return results


def _fallback_channel_videos_from_db(postgres_url: Optional[str], channel_id: str, limit: int) -> List[Dict[str, Any]]:
    if get_bg_connection is None or limit <= 0:
        return []
    try:
        with get_bg_connection() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT yt_video_id AS "videoId",
                           title,
                           published_at AS "publishedAt",
                           duration_sec,
                           view_count,
                           yt_channel_id AS "channelId"
                    FROM videos
                    WHERE yt_channel_id = %s
                    ORDER BY published_at DESC NULLS LAST, updated_at DESC
                    LIMIT %s
                    """,
                    (channel_id, max(1, int(limit))),
                )
                rows = cur.fetchall() or []
                out: List[Dict[str, Any]] = []
                for r in rows:
                    out.append(
                        {
                            "videoId": r.get("videoId"),
                            "title": r.get("title"),
                            "publishedAt": r.get("publishedAt").isoformat() if r.get("publishedAt") else None,
                            "lengthText": None,
                            "viewCount": r.get("view_count"),
                            "channelId": r.get("channelId") or channel_id,
                        }
                    )
                return out
    except Exception:
        return []


def _ensure_channel_rows(storage: Optional[Any], channel_ids: List[str]) -> None:
    if not storage or not channel_ids:
        return
    for cid in channel_ids:
        try:
            storage.upsert_channel(
                yt_channel_id=cid,
                name=None,
                canonical_url=f"https://www.youtube.com/channel/{cid}" if cid and not cid.startswith("@") else None,
                handle=cid if cid and cid.startswith("@") else None,
                subscriber_text=None,
                is_subscribed=None,
                thumbnail_url=None,
                description=None,
            )
        except Exception:
            # best-effort
            continue


async def run_channel_history_collection(
    channel_ids: Optional[List[str]] = None,
    sample_size: Optional[int] = None,
) -> Dict[str, Any]:  # run_channel_history_collection()
    """
    Execute a channel history sampling run and persist mapping rows.

    Returns a result dict including success flag, run_id when available, and counters.
    """
    ssz = _resolve_sample_size(sample_size)
    logger.info("Channel history collection start: channels=%s sample_size=%d", (len(channel_ids) if channel_ids else "auto"), ssz)

    # Resolve DB/config context
    postgres_url = _read_postgres_url()
    # Ensure settings_provider can access DB to read RAPID_API_KEY
    try:
        if postgres_url and not os.getenv("POSTGRES_URL"):
            os.environ["POSTGRES_URL"] = postgres_url
    except Exception:
        pass

    # Initialize telemetry run tracker (file log even without DB)
    tracker: Optional[Any] = None
    try:
        if build_client_from_config is not None:
            client = build_client_from_config("config/config.yml")
            tracker = RunTracker(client=client, source="CHANNEL_HISTORY")
    except Exception:
        tracker = None

    counters = {
        "requested_sample_size": ssz,
        "channels": 0,
        "sampled_videos": 0,
        "persisted_videos": 0,
        "mapping_rows": 0,
    }
    status = "SUCCESS"
    error_summary: Optional[str] = None
    per_channel_allocs: List[Tuple[str, int]] = []
    collected_items: List[Dict[str, Any]] = []  # flattened: {videoId, channelId, rank}

    try:
        # Determine target channels
        channels_with_meta = _fetch_target_channels(postgres_url, channel_ids)
        if not channels_with_meta:
            logger.warning("No target channels resolved for channel history collection")
            counters["channels"] = 0
            status = "FAILED"
            error_summary = "No target channels to process"
            return {
                "success": False,
                "run_id": None,
                "message": "No target channels to process",
                "counters": counters,
                "channel_metrics": [],
            }
        counters["channels"] = len(channels_with_meta)
        # Per-channel semantics: allocate 'ssz' items to each channel
        per_channel_allocs = [(cid, ssz) for cid, _ in channels_with_meta]

        # Prepare storage if DB configured
        storage = PostgresStorage(postgres_url) if (postgres_url and PostgresStorage is not None) else None
        try:
            # Ensure channel rows exist to satisfy FK for mapping later
            _ensure_channel_rows(storage, [cid for cid, _ in channels_with_meta])

            # Collect per channel
            for cid, quota in per_channel_allocs:
                if quota <= 0:
                    continue
                videos = await _fetch_channel_videos_via_rapidapi(cid, quota)
                if not videos:
                    # Fallback to DB recents if RapidAPI unavailable
                    videos = _fallback_channel_videos_from_db(postgres_url, cid, quota)
                if not videos:
                    continue
                # Normalize and assign rank per channel by publishedAt desc (best effort)
                def _pub_dt(x: Dict[str, Any]) -> datetime:
                    raw = x.get("publishedAt")
                    try:
                        if isinstance(raw, str) and raw.strip():
                            s = raw.strip().replace("Z", "+00:00")
                            return datetime.fromisoformat(s)
                    except Exception:
                        pass
                    return datetime.now(timezone.utc)

                # Sort by publishedAt desc; do not hard-truncate to 'quota'.
                # We allow exceeding the requested quota with the remainder of the last fetched page,
                # and we simply avoid requesting an additional page once the quota has been met/exceeded.
                videos_sorted = sorted(videos, key=_pub_dt, reverse=True)
                for idx, v in enumerate(videos_sorted, start=1):
                    vid = (v.get("videoId") or "").strip()
                    if not vid:
                        continue
                    collected_items.append({"yt_video_id": vid, "yt_channel_id": cid, "rank_position": idx, "payload": v})

            counters["sampled_videos"] = len(collected_items)

            # Upsert videos into canonical table (best-effort)
            if storage and collected_items:
                # Determine existing vs new
                all_ids: List[str] = [it["yt_video_id"] for it in collected_items if it.get("yt_video_id")]
                try:
                    existing_set = storage.get_existing_video_ids(all_ids)
                except Exception:
                    existing_set = set()
                new_ids_set = set(all_ids) - set(existing_set or set())

                payloads: List[Dict[str, Any]] = []
                for it in collected_items:
                    v = it["payload"]
                    vid = it["yt_video_id"]
                    ch = it["yt_channel_id"]
                    title = (v.get("title") or vid)
                    desc_val = None
                    try:
                        dv = v.get("description")
                        if isinstance(dv, str) and dv.strip():
                            # normalize excessive whitespace
                            desc_val = " ".join(dv.split())
                    except Exception:
                        desc_val = None
                    # Publish time best-effort
                    published_at = v.get("publishedAt")
                    try:
                        if isinstance(published_at, str) and published_at.strip():
                            published_at = published_at.strip()
                    except Exception:
                        published_at = None
                    # Build raw payload for storage enrichment (flattened keys expected by storage)
                    # storage.upsert_videos expects top-level keys like viewCount, publishedTimeText or metadata.description
                    thumb_url = None
                    try:
                        thumbs = v.get("thumbnail")
                        if isinstance(thumbs, list):
                            for t in thumbs:
                                u = t.get("url") if isinstance(t, dict) else None
                                if isinstance(u, str) and u.strip():
                                    thumb_url = u.strip()
                                    break
                    except Exception:
                        thumb_url = None

                    raw_payload = {
                        "viewCount": v.get("viewCount"),
                        "metadata": {
                            "description": desc_val,
                            "thumbnail_url": thumb_url,
                            "publishDate": v.get("publishedAt"),
                        },
                    }
                    payloads.append(
                        {
                            "yt_video_id": vid,
                            "yt_channel_id": ch,
                            "title": title,
                            "watch_url": f"https://www.youtube.com/watch?v={vid}",
                            "description": desc_val,
                            "duration_text": v.get("lengthText"),
                            "raw_payload": raw_payload,
                            "feed_type": "HISTORY_COLLECTION",
                            # Do not overwrite feed_type for existing rows on upsert
                            "preserve_existing_feed_type": True,
                            "published_at": published_at,
                        }
                    )
                try:
                    storage.upsert_videos(payloads)
                    counters["persisted_videos"] = len(payloads)
                except Exception as e:
                    logger.exception("Failed to upsert sampled videos: %s", e)

                # LLM selection for NEW videos only
                if new_ids_set and _home_call_llm is not None:
                    # Prepare LLM items
                    llm_items: List[Dict[str, Any]] = []
                    for it in collected_items:
                        vid = it.get("yt_video_id")
                        if not vid or vid not in new_ids_set:
                            continue
                        v = it.get("payload") or {}
                        title = (v.get("title") or vid)
                        # Description as above
                        desc_val2 = None
                        try:
                            dv = v.get("description")
                            if isinstance(dv, str) and dv.strip():
                                desc_val2 = " ".join(dv.split())
                        except Exception:
                            desc_val2 = None
                        # durationSec best-effort from lengthText
                        dur_txt = v.get("lengthText")
                        dur_sec = None
                        if isinstance(dur_txt, str) and ":" in dur_txt:
                            try:
                                parts = [int(p) for p in dur_txt.split(":")]
                                mult = 1
                                s = 0
                                for p in reversed(parts):
                                    s += p * mult
                                    mult *= 60
                                dur_sec = s
                            except Exception:
                                dur_sec = None
                        llm_items.append(
                            {
                                "videoId": vid,
                                "title": title,
                                "description": desc_val2 or "",
                                "durationSec": dur_sec,
                                "watchUrl": f"https://www.youtube.com/watch?v={vid}",
                            }
                        )

                    if llm_items:
                        decisions: List[Dict[str, Any]] = []
                        try:
                            prompt = _load_history_selection_prompt()
                            # Process in small chunks to keep LLM consistent
                            CHUNK = 15
                            for i in range(0, len(llm_items), CHUNK):
                                chunk = llm_items[i : i + CHUNK]
                                dec = _home_call_llm(prompt, chunk) or []  # type: ignore[misc]
                                if isinstance(dec, list):
                                    decisions.extend([d for d in dec if isinstance(d, dict)])
                        except Exception as e:
                            logger.exception("LLM selection failed: %s", e)
                            decisions = []

                        # Apply selection results to videos.status and reasons
                        if decisions:
                            updates_ext: List[tuple] = []
                            for d in decisions:
                                vid = str(d.get("videoId") or d.get("video_id") or "").strip()
                                if not vid:
                                    continue
                                st = str(d.get("status") or "").strip().upper()
                                if st not in {"SELECTED", "SKIPPED"}:
                                    continue
                                skip_reason = (str(d.get("skip_reason") or d.get("skipReason") or "").strip() or None)
                                select_reason = (str(d.get("select_reason") or d.get("selectReason") or d.get("reason") or "").strip() or None)
                                score_raw = d.get("relevanceScore") or d.get("relevance_score") or d.get("score")
                                try:
                                    score_val = float(score_raw) if score_raw is not None else None
                                except Exception:
                                    score_val = None
                                rationale = (str(d.get("rationale") or "").strip() or None)
                                updates_ext.append((vid, st, skip_reason, select_reason, score_val, rationale))

                            if updates_ext:
                                try:
                                    storage.update_video_selection_with_score(updates_ext)
                                except Exception as e:
                                    logger.exception("Status updates failed: %s", e)

                            # Also set is_ai_related for new videos based on LLM decision
                            if get_bg_connection is not None and updates_ext:
                                try:
                                    with get_bg_connection() as conn3:
                                        with conn3.cursor() as cur3:
                                            for (vid, st, *_rest) in updates_ext:
                                                try:
                                                    is_ai = True if st == "SELECTED" else False
                                                    cur3.execute(
                                                        """
                                                        UPDATE videos
                                                        SET is_ai_related = %s,
                                                            ai_classification_source = 'llm',
                                                            ai_classified_at = NOW(),
                                                            updated_at = NOW()
                                                        WHERE yt_video_id = %s
                                                        """,
                                                        (is_ai, vid),
                                                    )
                                                except Exception:
                                                    continue
                                        conn3.commit()
                                except Exception:
                                    pass

                # For EXISTING videos: set AI flag derived from current status; update description/thumbnail_url best-effort
                if get_bg_connection is not None and existing_set:
                    try:
                        existing_ids = list(existing_set)
                        with get_bg_connection() as conn4:
                            with conn4.cursor() as cur4:
                                # Load existing statuses
                                cur4.execute(
                                    "SELECT yt_video_id, status FROM videos WHERE yt_video_id = ANY(%s)",
                                    (existing_ids,),
                                )
                                rows = cur4.fetchall() or []
                                status_map: Dict[str, str] = {str(r[0]): str(r[1]).upper() for r in rows if r and r[0]}

                                # Now iterate collected items for enrichment and AI flag
                                for it in collected_items:
                                    vid = str(it.get("yt_video_id") or "").strip()
                                    if not vid or vid not in status_map:
                                        continue
                                    st = status_map.get(vid, "").upper()
                                    is_ai = False if st in NEGATIVE_STATUSES else True

                                    v = it.get("payload") or {}
                                    desc_val2 = None
                                    try:
                                        dv = v.get("description")
                                        if isinstance(dv, str) and dv.strip():
                                            desc_val2 = " ".join(dv.split())
                                    except Exception:
                                        desc_val2 = None
                                    thumb_url2 = None
                                    try:
                                        thumbs = v.get("thumbnail")
                                        if isinstance(thumbs, list):
                                            for t in thumbs:
                                                u = t.get("url") if isinstance(t, dict) else None
                                                if isinstance(u, str) and u.strip():
                                                    thumb_url2 = u.strip()
                                                    break
                                    except Exception:
                                        thumb_url2 = None

                                    set_parts: List[str] = [
                                        "is_ai_related = %s",
                                        "ai_classification_source = COALESCE(ai_classification_source, 'status')",
                                        "ai_classified_at = COALESCE(ai_classified_at, NOW())",
                                        "updated_at = NOW()",
                                    ]
                                    params2: List[Any] = [is_ai]
                                    if desc_val2:
                                        set_parts.insert(0, "description = CASE WHEN COALESCE(description,'') = '' THEN %s ELSE description END")
                                        params2.insert(0, desc_val2)
                                    if thumb_url2:
                                        set_parts.insert(0, "thumbnail_url = COALESCE(NULLIF(%s,''), thumbnail_url)")
                                        params2.insert(0, thumb_url2)

                                    sql2 = f"UPDATE videos SET {', '.join(set_parts)} WHERE yt_video_id = %s"
                                    params2.append(vid)
                                    try:
                                        cur4.execute(sql2, params2)
                                    except Exception:
                                        continue
                            conn4.commit()
                    except Exception:
                        pass

                # Background audio prefetch ONLY for SELECTED new videos (post-LLM selection)
                try:
                    # Collect selected IDs from LLM decisions (updates_ext) intersected with new_ids_set
                    selected_new_ids: set[str] = set()
                    try:
                        if 'updates_ext' in locals() and isinstance(updates_ext, list):
                            for tup in updates_ext:
                                try:
                                    vid, st = str(tup[0] or '').strip(), str(tup[1] or '').strip().upper()
                                except Exception:
                                    continue
                                if vid and st == 'SELECTED' and vid in (new_ids_set or set()):
                                    selected_new_ids.add(vid)
                    except Exception:
                        selected_new_ids = set()

                    if selected_new_ids:
                        from src.services import audio_prefetch  # type: ignore
                        # Build metadata lookup from collected RapidAPI payloads so
                        # enqueue can reuse it instead of making a second API call.
                        metadata_by_id: Dict[str, Any] = {}
                        try:
                            for _it in collected_items:
                                _mid = str(_it.get("yt_video_id") or "").strip()
                                if _mid and _it.get("payload"):
                                    metadata_by_id[_mid] = _it["payload"]
                        except Exception:
                            metadata_by_id = {}
                        for _vid in selected_new_ids:
                            try:
                                audio_prefetch.enqueue(_vid, f"https://www.youtube.com/watch?v={_vid}", metadata_by_id.get(_vid))
                            except Exception:
                                continue
                except Exception:
                    pass

        finally:
            try:
                if storage:
                    storage.close()
            except Exception:
                pass

        # Finish telemetry and resolve run_id
        run_id_val: Optional[int] = None
        if tracker is not None:
            try:
                # Append basic counters and finish
                for k, v in counters.items():
                    try:
                        tracker.inc(k, int(v))  # type: ignore[attr-defined]
                    except Exception:
                        pass
                tracker.finish(status)  # type: ignore[attr-defined]
            except Exception:
                pass
            # Resolve ingestion_runs.id for this run using (source, started_at)
            if get_bg_connection is not None:
                try:
                    with get_bg_connection() as conn:
                        with conn.cursor() as cur:
                            cur.execute(
                                "SELECT id FROM ingestion_runs WHERE source = %s AND started_at = %s LIMIT 1",
                                ("CHANNEL_HISTORY", tracker.started_at),  # type: ignore[attr-defined]
                            )
                            row = cur.fetchone()
                            if row and row[0]:
                                run_id_val = int(row[0])
                except Exception:
                    run_id_val = None

        # Insert mapping rows with run_id
        inserted = 0
        if get_bg_connection is not None and collected_items:
            try:
                with get_bg_connection() as conn:
                    with conn.cursor() as cur:
                        # If run_id not resolved (e.g., telemetry not configured), insert a temporary run row
                        if run_id_val is None:
                            started = datetime.now(timezone.utc)
                            cur.execute(
                                """
                                INSERT INTO ingestion_runs (source, started_at, ended_at, status, counters)
                                VALUES (%s, %s, %s, %s, %s::jsonb)
                                RETURNING id
                                """,
                                (
                                    "CHANNEL_HISTORY",
                                    started,
                                    started,
                                    status,
                                    json.dumps(counters, ensure_ascii=False),
                                ),
                            )
                            row = cur.fetchone()
                            if row and row[0]:
                                run_id_val = int(row[0])
                            conn.commit()

                        if run_id_val is not None:
                            for it in collected_items:
                                try:
                                    cur.execute(
                                        """
                                        INSERT INTO channel_history_run_items (run_id, yt_video_id, yt_channel_id, surface, rank_position, collected_at, context)
                                        VALUES (%s, %s, %s, 'HISTORY_COLLECTION', %s, NOW(), %s::jsonb)
                                        ON CONFLICT (run_id, yt_video_id) DO NOTHING
                                        """,
                                        (
                                            run_id_val,
                                            it["yt_video_id"],
                                            it["yt_channel_id"],
                                            it.get("rank_position") or None,
                                            json.dumps({"sampled_for_ai_classification": True}),
                                        ),
                                    )
                                    if cur.rowcount and cur.rowcount > 0:
                                        inserted += int(cur.rowcount)
                                except Exception:
                                    continue
                            conn.commit()
                # Mark all collected videos as included in a history collection (existing and new)
                try:
                    vid_ids = [str(it.get("yt_video_id") or "").strip() for it in collected_items if (it.get("yt_video_id") or "").strip()]
                    if vid_ids:
                        with get_bg_connection() as conn_flag:
                            with conn_flag.cursor() as cur_flag:
                                try:
                                    cur_flag.execute(
                                        """
                                        UPDATE videos
                                        SET in_history_collection = TRUE,
                                            updated_at = NOW()
                                        WHERE yt_video_id = ANY(%s)
                                        """,
                                        (vid_ids,),
                                    )
                                except Exception:
                                    # Column may not exist on older schemas; ignore
                                    pass
                            conn_flag.commit()
                except Exception:
                    pass
            except Exception as e:
                logger.exception("Failed to insert channel_history_run_items: %s", e)

        counters["mapping_rows"] = inserted

        result_obj = {
            "success": True,
            "run_id": run_id_val,
            "message": "Channel history collection completed",
            "counters": counters,
            "channel_metrics": [],  # Metrics endpoint computes per run from DB
        }

        # Post-step: refresh per-channel history metrics; do not allow failures to affect collection result
        try:
            refresh_channel_history_metrics([cid for cid, _ in (channels_with_meta or [])] if channel_ids else None)
        except Exception as _e:
            try:
                logger.warning("History metrics refresh failed: %s", _e)
            except Exception:
                pass

        return result_obj

    except Exception as exc:
        logger.exception("Channel history collection failed: %s", exc)
        status = "FAILED"
        error_summary = str(exc)
        try:
            if tracker is not None:
                tracker.set_error(error_summary)  # type: ignore[attr-defined]
                tracker.finish(status)  # type: ignore[attr-defined]
        except Exception:
            pass
        return {
            "success": False,
            "run_id": None,
            "message": f"Channel history collection failed: {exc}",
            "counters": counters,
            "channel_metrics": [],
        }
