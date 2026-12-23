from datetime import datetime, timezone, date, timedelta
from typing import Optional, Any, Dict, Tuple, List
import hmac
import os
import re
import logging
import uuid
import json
from pathlib import Path
from fastapi import HTTPException, status, Header, Request
from psycopg.rows import dict_row
from src.auth_service import AuthenticatedUser, TokenMetadata, auth_service
from src.crypto_utils import encryption_available, encrypt_secret, is_encrypted_value
from src.security import hash_password

# Import Json from psycopg with fallback
try:
    from psycopg.types.json import Json
except Exception:
    Json = None  # type: ignore

logger = logging.getLogger("yt.internal_api")

# Scheduler components
from threading import Lock
_scheduler_lock = Lock()
_scheduler = None

# Constants
API_PREFIX = "/api/v1"
AUTH_DISABLED = (os.getenv("API_AUTH_DISABLED", "false").strip().lower() in {"1", "true", "yes", "on"})
PROFILE_PICS_DIR = Path("data/profile_pics")
GUEST_TOKEN_TTL_HOURS = int(os.getenv("GUEST_TOKEN_TTL_HOURS", "24"))
ACCESS_TOKEN_TTL_MINUTES = int(os.getenv("ACCESS_TOKEN_TTL_MINUTES", "30"))
REFRESH_TOKEN_TTL_DAYS = int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "30"))
GUEST_REFRESH_TOKEN_TTL_DAYS = int(os.getenv("GUEST_REFRESH_TOKEN_TTL_DAYS", "7"))

def get_db_connection():
    """Get a database connection from the shared pool.

    The returned connection's .close() method is patched so that it returns the
    connection to the pool instead of destroying it.  This prevents the
    PoolTimeout exhaustion that occurs when callers do ``conn.close()`` in their
    ``finally`` blocks (the vast majority of route handlers).
    """
    from src.db_pool import _get_pool
    from psycopg.rows import dict_row
    pool = _get_pool()

    # Try up to 2 times to get a healthy connection (first may be stale from PgBouncer)
    conn = None
    for _attempt in range(2):
        try:
            conn = pool.getconn()
            # Health check — verify connection is alive
            conn.execute("SELECT 1")
            if conn.info.transaction_status != 0:  # IDLE = 0
                conn.rollback()
            break
        except Exception as _hc_err:
            if conn is not None:
                try:
                    pool.putconn(conn, close=True)
                except Exception:
                    pass
                conn = None
            if _attempt == 0:
                logger.warning("API pool: connection failed health check (%s), retrying...", _hc_err)
            else:
                raise

    if conn is None:
        raise RuntimeError("Could not get a healthy DB connection from pool")

    # Patch .close() so callers that do ``conn.close()`` return the connection
    # to the pool rather than destroying it.
    _original_close = conn.close

    _returned = False

    def _close_returns_to_pool():
        nonlocal _returned
        if _returned:
            return  # Prevent double-return which corrupts pool state
        _returned = True
        try:
            from psycopg.pq import TransactionStatus
            if conn.info.transaction_status == TransactionStatus.INTRANS:
                conn.rollback()
        except Exception:
            pass
        try:
            pool.putconn(conn)
        except Exception:
            try:
                _original_close()
            except Exception:
                pass

    conn.close = _close_returns_to_pool  # type: ignore[assignment]

    try:
        with conn.cursor() as cur:
            cur.execute("SET TIME ZONE 'UTC'")
        conn.commit()
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        try: logger.warning("Failed to enforce session UTC time zone: %s", exc)
        except Exception: pass
    return conn

def get_bg_db_connection():
    """Get a database connection from the **background** pool.

    Identical behaviour to ``get_db_connection()`` (patched .close(), UTC
    timezone) but draws from a separate pool reserved for long-running
    pipelines so they cannot starve API route handlers.
    """
    from src.db_pool import _get_bg_pool
    pool = _get_bg_pool()
    conn = pool.getconn()

    _original_close = conn.close
    _returned = False

    def _close_returns_to_pool():
        nonlocal _returned
        if _returned:
            return
        _returned = True
        try:
            from psycopg.pq import TransactionStatus
            if conn.info.transaction_status == TransactionStatus.INTRANS:
                conn.rollback()
        except Exception:
            pass
        try:
            pool.putconn(conn)
        except Exception:
            try:
                _original_close()
            except Exception:
                pass

    conn.close = _close_returns_to_pool  # type: ignore[assignment]

    try:
        with conn.cursor() as cur:
            cur.execute("SET TIME ZONE 'UTC'")
        conn.commit()
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        try: logger.warning("Failed to enforce session UTC time zone: %s", exc)
        except Exception: pass
    return conn


def require_auth(authorization: Optional[str] = Header(None, alias="Authorization")) -> AuthenticatedUser:
    """Require authentication and return the authenticated user."""
    if AUTH_DISABLED:
        return AuthenticatedUser(
            id="dev-user",
            email="dev@local",
            full_name="Development User",
            role="admin",
            is_active=True,
        )

    token = _extract_bearer_token(authorization)
    user, _ = _resolve_authenticated_user(token)
    return user


def require_admin_or_ops_key(
    x_ops_key: Optional[str] = Header(None, alias="X-Ops-Key"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> AuthenticatedUser:
    """Admin auth that ALSO accepts a static OPS_API_KEY header.

    Why: ops/diagnostic endpoints (DB-pool diagnose, healthz detail) must stay
    reachable when normal token auth would itself hang on a saturated DB pool
    — `validate_bearer_token` requires a `auth_tokens` lookup. The static-key
    path skips that lookup so the operator can still drill into a stuck pool.

    Order of attempts:
      1) X-Ops-Key matches `OPS_API_KEY` (settings → env, constant-time compare) → admin.
      2) AUTH_DISABLED → dev admin (matches require_auth).
      3) Bearer token + admin/super_admin role.
    """
    if x_ops_key:
        configured: Optional[str] = None
        try:
            from src.settings_provider import get_secret as _gs  # type: ignore
            configured = _gs("OPS_API_KEY") or os.getenv("OPS_API_KEY")
        except Exception:
            configured = os.getenv("OPS_API_KEY")
        if configured and hmac.compare_digest(str(x_ops_key), str(configured)):
            return AuthenticatedUser(
                id="ops-key",
                email="ops@local",
                full_name="Ops API key",
                role="admin",
                is_active=True,
            )

    if AUTH_DISABLED:
        return AuthenticatedUser(
            id="dev-user",
            email="dev@local",
            full_name="Development User",
            role="admin",
            is_active=True,
        )

    token = _extract_bearer_token(authorization)
    user, _ = _resolve_authenticated_user(token)
    if (user.role or "").lower() not in {"admin", "super_admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Admin privileges required"},
        )
    return user

def _resolve_authenticated_user(token: str) -> Tuple[AuthenticatedUser, Optional[TokenMetadata]]:
    """Resolve authenticated user from token."""
    try:
        with auth_service() as service:
            user, metadata = service.validate_bearer_token(token)
            if not user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "Account is inactive"},
                )
            return user, metadata
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Invalid token"},
        ) from exc

def _resolve_requested_ttl_hours(ttl_hours: Optional[int]) -> Optional[int]:
    """Resolve requested TTL hours."""
    if ttl_hours is None:
        return None
    if ttl_hours <= 0:
        return None
    max_ttl = int(os.getenv("MAX_TOKEN_TTL_HOURS", "720"))
    return min(ttl_hours, max_ttl) if max_ttl > 0 else ttl_hours

def _resolve_or_create_guest_user_id() -> str:
    # Deprecated: fixed guest flow removed in favor of per-browser guest users.
    # Use provision_guest_user() and the /api/v1/auth/guest endpoint to create per-guest accounts.
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail={"error": "Fixed guest user flow removed. Use per-guest provisioning via /auth/guest."},
    )

def provision_guest_user(existing_conn=None) -> str:
    """
    Create and return a new per-browser guest user id.
    - Generates a unique email guest+<uuid>@local
    - Sets is_guest = TRUE when the column exists (falls back gracefully if not)
    - Returns the created user's UUID as string
    If existing_conn is provided, reuses it; otherwise manages its own connection lifecycle.
    """
    local_conn = existing_conn is None
    conn = existing_conn or get_db_connection()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            email = f"guest+{uuid.uuid4().hex}@local"
            pwd_hash = hash_password("guest")
            user_id: Optional[str] = None

            # Preferred insert including is_guest column
            try:
                cur.execute(
                    """
                    INSERT INTO users (email, full_name, password_hash, is_admin, is_active, is_guest)
                    VALUES (%s, %s, %s, FALSE, TRUE, TRUE)
                    RETURNING id
                    """,
                    (email, "Guest", pwd_hash),
                )
                row = cur.fetchone()
                user_id = str(row["id"]) if row and row.get("id") else None
            except Exception:
                # Column may not exist yet; fallback without is_guest
                try:
                    conn.rollback()
                except Exception:
                    pass
                cur.execute(
                    """
                    INSERT INTO users (email, full_name, password_hash, is_admin, is_active)
                    VALUES (%s, %s, %s, FALSE, TRUE)
                    RETURNING id
                    """,
                    (email, "Guest", pwd_hash),
                )
                row = cur.fetchone()
                user_id = str(row["id"]) if row and row.get("id") else None

            if local_conn:
                conn.commit()

            if not user_id:
                raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail={"error": "Failed to create guest user"})
            return user_id
    except HTTPException:
        # Propagate application errors
        raise
    except Exception as exc:
        try:
            if local_conn:
                conn.rollback()
        except Exception:
            pass
        logger.exception("Failed to provision guest user: %s", exc)
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={"error": "Database error creating guest"})
    finally:
        if local_conn:
            try:
                from src.db_pool import _get_pool
                _get_pool().putconn(conn)
            except Exception:
                pass

def _isoformat(dt: Optional[datetime]) -> Optional[str]:
    """Format datetime as ISO 8601 string in UTC timezone."""
    return dt.astimezone(timezone.utc).isoformat() if dt else None

def parse_iso_date(value: Optional[str]) -> Optional[date]:
    """Parse ISO 8601 date string (YYYY-MM-DD)."""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except Exception:
        return None

def parse_iso_datetime(value: Optional[str]) -> Optional[datetime]:
    """
    Parse ISO 8601 datetime string. If date-only is provided (YYYY-MM-DD), returns start-of-day UTC.
    Naive datetimes are assumed to be UTC.
    """
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        try:
            d = date.fromisoformat(value)
            return datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc)
        except Exception:
            return None

def _user_payload(user: AuthenticatedUser) -> Dict[str, Any]:
    """Convert AuthenticatedUser to API response format."""
    # Compute profile picture URL if a stored image exists for this user
    pic_url: Optional[str] = None
    try:
        for ext in ("jpg", "jpeg", "png", "webp"):
            p = PROFILE_PICS_DIR / f"{user.id}.{ext}"
            if p.exists():
                pic_url = f"{API_PREFIX}/users/{user.id}/profile-pic"
                break
    except Exception:
        pic_url = None

    return {
        "id": user.id,
        "email": user.email,
        "fullName": user.full_name,
        "role": user.role,
        "isActive": bool(user.is_active),
        "profilePicUrl": pic_url,
    }

def _token_payload(metadata: Optional[TokenMetadata]) -> Dict[str, Optional[str]]:
    """Convert TokenMetadata to API response format."""
    if metadata is None:
        return {
            "id": "legacy-static-token",
            "label": "legacy-token",
            "createdAt": None,
            "expiresAt": None,
            "lastUsedAt": None,
            "revokedAt": None,
        }
    return metadata.as_dict()

def _extract_bearer_token(authorization: Optional[str]) -> str:
    """Extract bearer token from Authorization header."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Missing Bearer token"},
        )
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "Missing Bearer token"},
        )
    return token

def _client_key(request: Request) -> str:
    """Generate rate limit key from request."""
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()
        if token:
            # avoid logging full token; use suffix for fingerprinting
            return f"tok:{token[-8:]}"
    client_ip = request.client.host if request.client else "unknown"
    return f"ip:{client_ip}"

def normalize_query_value(value: Optional[str]) -> Optional[str]:
    """Normalize query parameter value, returning None for empty strings."""
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None

def _stringify_value(value: Any) -> Optional[str]:
    """Convert value to string, handling dicts and lists as JSON."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)

def _json_param(value: Any) -> Any:
    """Convert value to JSON for database storage."""
    if value is None:
        return None
    if Json is not None:
        return Json(value)
    return json.dumps(value)

def _make_podcast_url(request: Request, filename: str, default_filename: Optional[str] = None) -> str:
    """Generate absolute URL for podcast file or pass through absolute URLs (S3/public)."""
    # Resolve effective value
    value = filename
    if not value:
        if not default_filename:
            raise ValueError("Either filename or default_filename must be provided")
        value = default_filename

    s = str(value).strip()
    # If already an absolute URL (e.g., S3 public URL), return unchanged
    if s.startswith("http://") or s.startswith("https://"):
        return s

    # Legacy/local behavior: treat as local filename under /podcast static mount
    return str(request.url_for("podcast", path=s))

def _require_db_user_id(user: AuthenticatedUser) -> str:
    """Extract DB-backed user ID, rejecting legacy/static IDs."""
    try:
        return str(uuid.UUID(str(user.id)))
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "Operation not allowed for legacy/static user IDs"},
        )

def _serialize_setting(data: Dict[str, Any]) -> Dict[str, Any]:
    """Convert DB setting row to API response format."""
    return {
        "key": str(data.get("key") or ""),
        "displayName": str(data.get("display_name") or ""),
        "value": str(data.get("value") or "") if data.get("value") is not None else None,
        "type": str(data.get("type") or "text"),
        "options": data.get("options"),
        "category": str(data.get("category") or "General"),
        "visible": bool(data.get("visible")),
        "createdAt": _isoformat(data.get("created_at")),
        "updatedAt": _isoformat(data.get("updated_at")),
    }

def _reload_scheduler_jobs_internal() -> None:
    """Reload scheduler jobs with updated settings.

    Bridge to the real scheduler rebuild implemented in src.internal_api,
    so settings updates (cron changes) take effect immediately without restart.
    """
    try:
        # Delegate to internal_api's implementation which has access to the running scheduler
        from src.internal_api import _reload_scheduler_jobs_internal as _core_reload  # type: ignore
        result = _core_reload()
        try:
            # Log result for visibility (non-fatal if logging fails)
            logger.info("Scheduler reload triggered via api.utils; result=%s", result)
        except Exception:
            pass
    except Exception as exc:
        # Surface for callers that want to handle failures; settings route ignores failures by design
        logger.exception("Scheduler reload bridge failed: %s", exc)
        raise

def _update_cron_interval_only(cron_expr: str, hours: int) -> Optional[str]:
    """Update only the hour interval in a cron expression."""
    if not cron_expr or not hours or hours <= 0:
        return None
    try:
        parts = cron_expr.strip().split()
        if len(parts) != 5:
            return None
        # Only modify the hour part (index 1)
        parts[1] = f"*/{hours}"
        return " ".join(parts)
    except Exception:
        return None

def _trigger_subscription_channel_scraping():
    """
    Trigger channel scraping for channels that have videos from subscription collection.
    Scrapes channel About details and updates the database.
    """
    try:
        postgres_url = os.getenv("POSTGRES_URL")
        if not postgres_url:
            logger.warning("POSTGRES_URL not configured; skipping channel scraping.")
            return
        
        try:
            from psycopg.rows import dict_row
            from src.channel_actions import scrape_channel_details
            from src.storage import PostgresStorage
            from src.db_pool import _get_bg_pool  # noqa: F811
        except ImportError as e:
            logger.warning(f"Required modules not available for channel scraping: {e}")
            return

        # Get unique channel IDs from videos in subscription feed (feed_type='SUBSCRIPTION' or NULL defaults to SUBSCRIPTION)
        # that were created in the current run (last 10 minutes) - only use channels from videos actually collected
        conn = _get_bg_pool().getconn()
        try:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("""
                    SELECT DISTINCT yt_channel_id
                    FROM videos
                    WHERE (feed_type = 'SUBSCRIPTION' OR feed_type IS NULL)
                      AND yt_channel_id IS NOT NULL
                      AND yt_channel_id != ''
                      AND created_at >= NOW() - INTERVAL '10 minutes'
                    LIMIT 100
                """)
                rows = cur.fetchall() or []
                channel_ids = [str(row["yt_channel_id"]).strip() for row in rows if row.get("yt_channel_id")]
        finally:
            _get_bg_pool().putconn(conn)
        
        if not channel_ids:
            logger.info("No channels found for scraping after subscription video selection.")
            return
        
        logger.info(f"Triggering channel scraping for {len(channel_ids)} channel(s) after subscription video selection.")
        
        def _scrape_and_update(ids_list: List[str]) -> None:
            try:
                from src.channel_actions import scrape_channel_details
                det = scrape_channel_details(ids_list)
            except Exception as e:
                logger.exception("Channel scraping worker failed: %s", e)
                return
            if not det:
                return
            try:
                storage_local = PostgresStorage(postgres_url) if postgres_url else None
                if storage_local:
                    try:
                        storage_local.update_channel_details_bulk(det)
                        logger.info("Channel details updated for %d channel(s) after subscription video selection.", len(det))
                    finally:
                        storage_local.close()
            except Exception as upd_exc:
                logger.exception("Failed to persist scraped channel details: %s", upd_exc)
        
        # Run synchronously since we're already in a background job context
        _scrape_and_update(channel_ids)
    except Exception as scrape_exc:
        logger.exception("Channel scraping step failed after subscription video selection: %s", scrape_exc)

def _run_job(job: str) -> Dict[str, Any]:
    """
    Execute the requested ingestion job in-process.
    Returns a minimal status dict; detailed telemetry is written by collectors.
    """
    started_at = datetime.now(timezone.utc).isoformat()
    try:
        if job == "subscriptions":
            flow_variant = os.getenv("SUBSCRIPTION_FLOW", "feed").strip().lower()
            if flow_variant == "legacy":
                from src.subscription_collector import SubscriptionCollector
                collector = SubscriptionCollector()
            else:
                from src.subscription_feed_collector import FeedSubscriptionCollector
                collector = FeedSubscriptionCollector()
            collector.collect()
            # Execute video selection after ingestion via LLM agent
            from src.agents.video_selection_agent import run_agent
            run_agent()
            # Trigger channel scraping after video selection for channels with selected/skipped videos
            _trigger_subscription_channel_scraping()
        elif job == "home":
            from src.home_recommendations_collector import HomeRecommendationsCollector
            collector = HomeRecommendationsCollector()
            collector.collect()
        elif job == "new_to_you":
            from src.new_to_you_collector import NewToYouRecommendationsCollector
            collector = NewToYouRecommendationsCollector()
            collector.collect()
        elif job == "ai_filtered":
            from src.ai_recommendations_collector import AIRecommendationsCollector
            collector = AIRecommendationsCollector()
            collector.collect()
        elif job == "channel_history":
            import asyncio
            from src.channel_history_collector import run_channel_history_collection
            asyncio.run(run_channel_history_collection())
        elif job == "keywords":
            # Legacy Playwright scraping flow (kept for reuse):
            # from src.keyword_monitoring_collector import KeywordMonitoringCollector
            # collector = KeywordMonitoringCollector()
            # collector.collect()
            # New RapidAPI-based keyword search flow:
            # PORT FIX (ours, 2026-12-23): answer from the run's own result, as
            # src/internal_api.py does; it was thrown away here too.
            from src.services.rapidapi_search_client import (  # type: ignore
                keywords_job_result,
                run_keywords_via_rapidapi,
            )
            return keywords_job_result(run_keywords_via_rapidapi(), started_at)
        elif job == "google_serp":
            # Google SERP scraper for YouTube results (site:youtube.com <keyword> -shorts -reel)
            # This job writes JSONL results and logs. It also records an ingestion run (source=KEYWORDS)
            # to surface execution in telemetry without affecting video tables.
            # Reload .env so recent edits are picked up without server restart.
            try:
                from dotenv import load_dotenv  # type: ignore
                load_dotenv(override=True)
            except Exception:
                pass
            from src.google_serp_scraper import GoogleYouTubeSerpScraper  # type: ignore
            from src.telemetry import build_client_from_config, RunTracker, IngestionStatus
            import json as _json

            # Load jobs from env JSON (same contract as CLI):
            raw = os.getenv("GOOGLE_SEARCH_JOBS_JSON", "[]")
            try:
                jobs = _json.loads(raw)
                if not isinstance(jobs, list):
                    jobs = []
            except Exception:
                jobs = []
            if not jobs:
                # Fallback: single job from GOOGLE_SEARCH_KEYWORD/GOOGLE_SEARCH_PAGES for convenience
                kw = (os.getenv("GOOGLE_SEARCH_KEYWORD") or "").strip()
                pg = int(os.getenv("GOOGLE_SEARCH_PAGES") or "1")
                if kw:
                    jobs = [{"keyword": kw, "page_count": pg}]

            # Telemetry setup
            client = build_client_from_config(Path("config/config.yml"))
            tracker = RunTracker(client=client, source="KEYWORDS")

            try:
                scraper = GoogleYouTubeSerpScraper()
                total_found = scraper.scrape_jobs(jobs)
                tracker.inc("found", total_found)
                tracker.finish(IngestionStatus.SUCCESS)
            except Exception as exc2:
                tracker.set_error(str(exc2))
                tracker.finish(IngestionStatus.FAILED)
                raise
        elif job == "multi_signal_scoring":
            os.environ["ENABLE_MULTI_SIGNAL_SCORING"] = "true"
            from src.agents.multi_signal_selection_agent import run_multi_signal_selection
            result = run_multi_signal_selection(limit=200, dry_run=False)
            return {"ok": True, "source": "MULTI_SIGNAL_SCORING", "status": "SUCCESS", "startedAt": started_at, **result}
        elif job == "article_generation":
            # Recovery cron: generate articles for videos whose transcription is
            # complete but no article exists yet. Writes to video_articles.
            from src.jobs.article_generation_cron import run_article_generation_daily  # type: ignore
            result = run_article_generation_daily()
            return {"ok": bool(result.get("ok")), "source": "ARTICLE_GENERATION", "status": "SUCCESS" if result.get("ok") else "FAILED", "startedAt": started_at, **result}
        elif job == "auto_play":
            # Play selected home-rec videos to train YouTube algorithm
            from src.auto_play_collector import run_auto_play  # type: ignore
            run_auto_play()
        elif job == "chip_rotation":
            # Chip rotation orchestrator: picks at most one chip per wake-up under
            # round-robin fairness with daily cap, min-gap, quiet hours, captcha pause
            from src.jobs.chip_rotation_cron import run_chip_rotation_hourly  # type: ignore
            run_chip_rotation_hourly()
        else:
            return {"ok": False, "error": f"Unknown job '{job}'", "startedAt": started_at}

        # Auto-run multi-signal scoring after any collection job
        # This scores all newly collected videos with 7-signal importance
        if job in ("subscriptions", "home", "new_to_you", "ai_filtered", "keywords", "google_serp"):
            try:
                os.environ["ENABLE_MULTI_SIGNAL_SCORING"] = "true"
                from src.agents.multi_signal_selection_agent import run_multi_signal_selection
                _ms_result = run_multi_signal_selection(limit=100, recent_hours=6, dry_run=False)
                logger.info("Auto multi-signal scoring after '%s': %s", job, _ms_result)
            except Exception as _ms_exc:
                logger.warning("Auto multi-signal scoring after '%s' failed: %s", job, _ms_exc)

        return {"ok": True, "source": job, "status": "SUCCESS", "startedAt": started_at}
    except Exception as exc:
        return {"ok": False, "source": job, "status": "FAILED", "error": str(exc), "startedAt": started_at}

def _fetch_all_statuses(conn) -> List[str]:
    """Fetch all video statuses from the database."""
    from psycopg.rows import dict_row
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT status::text AS status FROM video_statuses ORDER BY status")
        rows = cur.fetchall() or []
    return [str(r["status"]) for r in rows]

def _get_active_persona_slugs() -> List[str]:
    """
    Fetch allowed collection categories from personas table (active slugs).
    Returns a list of lowercased persona slugs (e.g., ['student','leader',...]).
    """
    conn = get_db_connection()
    try:
        from psycopg.rows import dict_row
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT slug FROM personas WHERE active IS TRUE ORDER BY slug")
            rows = cur.fetchall() or []
            values: List[str] = []
            for r in rows:
                try:
                    slug = (r.get("slug") if isinstance(r, dict) else r[0])
                    if slug is None:
                        continue
                    values.append(str(slug).strip().lower())
                except Exception:
                    continue
            return [v for v in values if v]
    except HTTPException:
        # Propagate HTTP errors from get_db_connection
        raise
    except Exception as exc:
        logger.error("Failed to fetch active persona slugs from DB: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error": "Database error resolving allowed categories"},
        ) from exc
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _normalize_collection_category(token: Optional[str]) -> Optional[str]:
    """Normalize collection category against active persona slugs."""
    if token is None:
        return None
    s = str(token).strip()
    if not s:
        return None
    allowed = set(_get_active_persona_slugs())
    slug = s.lower()
    return slug if slug in allowed else None

def _parse_range_token(value: Optional[str], default_token: str) -> tuple[datetime, str]:
    """Parse range token (24h, 7d, 30d) and return datetime and normalized token."""
    token = normalize_query_value(value) or default_token
    token = token.lower()
    if token not in {"24h", "7d", "30d"}:
        token = default_token
    now = datetime.now(timezone.utc)
    delta = timedelta(hours=24) if token == "24h" else (timedelta(days=7) if token == "7d" else timedelta(days=30))
    return now - delta, token

def _resolve_bucket_param(bucket: Optional[str], range_token: str, fallback: Optional[str] = None) -> str:
    """Resolve bucket parameter based on range token."""
    val = normalize_query_value(bucket)
    val = val.lower() if val else None
    if val in {"hour", "day"}:
        return val
    if fallback:
        return fallback
    return "hour" if range_token == "24h" else "day"

def _floor_to_bucket(dt: datetime, bucket: str) -> datetime:
    """Floor datetime to bucket boundary."""
    dt = dt.astimezone(timezone.utc)
    if bucket == "hour":
        return dt.replace(minute=0, second=0, microsecond=0)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)

def _bucket_step(bucket: str) -> timedelta:
    """Get step size for bucket."""
    return timedelta(hours=1) if bucket == "hour" else timedelta(days=1)

def _generate_bucket_series(start: datetime, end: datetime, bucket: str) -> List[datetime]:
    """Generate series of bucket timestamps between start and end."""
    start_b = _floor_to_bucket(start, bucket)
    end_b = _floor_to_bucket(end, bucket)
    step = _bucket_step(bucket)
    buckets = []
    current = start_b
    while current <= end_b:
        buckets.append(current)
        current += step
    return buckets


def ensure_database_initialized_on_startup() -> None:
    """
    Ensure DB schema exists by running scripts/init_db.py if a core table is missing.
    - Uses POSTGRES_URL (psycopg3) to check for public.users.
    - If missing, invokes scripts/init_db.py with DATABASE_URL env var set (for psycopg2).
    """
    try:
        postgres_url = os.getenv("POSTGRES_URL")
        if not postgres_url:
            logger.warning("POSTGRES_URL not configured; skipping DB init check.")
            return

        try:
            from src.db_pool import get_connection
        except Exception as e:
            logger.warning(f"db_pool not available; skipping DB init check: {e}")
            return

        # Check if a core table exists
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.users') IS NOT NULL AS exists")
                exists = bool(cur.fetchone()["exists"])

        if exists:
            logger.info("Database already initialized; applying migrations via init script...")
        else:
            logger.info("Database appears uninitialized; invoking scripts/init_db.py...")
        env = os.environ.copy()
        if not env.get("DATABASE_URL"):
            env["DATABASE_URL"] = postgres_url

        root = Path(__file__).resolve().parents[2]
        script = root / "scripts" / "init_db.py"
        if not script.exists():
            logger.error(f"Init script not found at {script}; cannot initialize database.")
            return

        import subprocess, sys
        result = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
        )

        if result.returncode != 0:
            tail = (result.stderr or "").splitlines()[-10:]
            logger.error("DB init failed (exit=%s): %s", result.returncode, "\n".join(tail))
            return

        tail = (result.stdout or "").splitlines()[-10:]
        if tail:
            logger.info("DB init output tail:\n%s", "\n".join(tail))
        logger.info("Database initialization completed successfully.")
    except Exception as exc:
        logger.exception("Database initialization check failed: %s", exc)


def bootstrap_super_admin_account() -> None:
    """
    Ensure a super admin account exists based on environment variables.

    Env vars:
      - INTERNAL_ADMIN_EMAIL        (required to attempt bootstrap)
      - INTERNAL_ADMIN_PASSWORD     (required; otherwise no-op with warning)
      - INTERNAL_ADMIN_NAME         (optional display name)
      - INTERNAL_ADMIN_RESET        (truthy to force password reset; default: false)
      - INTERNAL_ADMIN_ACTIVATE     (truthy to ensure is_active=TRUE; default: true)

    Safe to call multiple times; will be a no-op when already configured.
    """
    try:
        email = (os.getenv("INTERNAL_ADMIN_EMAIL") or "").strip()
        if not email:
            return  # no bootstrap requested

        password = os.getenv("INTERNAL_ADMIN_PASSWORD")
        if not password or not password.strip():
            try:
                logger.warning("INTERNAL_ADMIN_PASSWORD not set; skipping super admin bootstrap for %s", email)
            except Exception:
                pass
            return

        full_name = os.getenv("INTERNAL_ADMIN_NAME")
        reset_flag = (os.getenv("INTERNAL_ADMIN_RESET", "false").strip().lower() in {"1", "true", "yes", "on"})
        activate_flag = (os.getenv("INTERNAL_ADMIN_ACTIVATE", "true").strip().lower() in {"1", "true", "yes", "on"})

        with auth_service() as service:
            created, password_updated = service.ensure_admin_user(
                email=email,
                password=password.strip(),
                full_name=(full_name.strip() if full_name else None),
                reset_password=reset_flag,
                activate=activate_flag,
            )

        try:
            if created:
                logger.info("Bootstrap super admin account created for %s", email)
            elif password_updated:
                logger.info("Bootstrap super admin password reset for %s", email)
            else:
                logger.info("Bootstrap super admin already present for %s; no changes applied", email)
        except Exception:
            pass
    except Exception as exc:
        try:
            logger.exception("Bootstrap super admin failed: %s", exc)
        except Exception:
            pass


# Channel Scoring Utilities

def calculate_trust_score(trust_tag: str) -> float:
    """Calculate trust score (0-35) based on trust tag.
    
    Args:
        trust_tag: Trust tag value ('trusted', 'reliable', 'mixed', 'dubious', 'untrusted', 'unknown')
        
    Returns:
        Score from 0 to 35
    """
    trust_weights = {
        'trusted': 35,
        'reliable': 28,
        'mixed': 17,
        'dubious': 8,
        'untrusted': 0,
        'unknown': 12  # Default for new channels
    }
    tag = str(trust_tag).lower() if trust_tag else 'unknown'
    return float(trust_weights.get(tag, 12))


def calculate_selection_score(selected: int, skipped: int) -> float:
    """Calculate selection score (0-30) based on AI selection rate.
    
    Args:
        selected: Count of SELECTED videos
        skipped: Count of SKIPPED videos
        
    Returns:
        Score from 0 to 30
    """
    total_evaluated = selected + skipped
    if total_evaluated == 0:
        return 15.0  # Neutral score for channels with no evaluations yet
    
    selection_rate = selected / total_evaluated
    return selection_rate * 30


def calculate_subscriber_score(subscribers_est: int) -> float:
    """Calculate subscriber score (0-15) based on subscriber count (logarithmic scale).
    
    Args:
        subscribers_est: Estimated subscriber count
        
    Returns:
        Score from 0 to 15
    """
    import math
    
    if subscribers_est <= 0:
        return 0.0
    
    log_scale = math.log10(subscribers_est)
    score = log_scale * 2.5
    return min(15.0, score)


def calculate_engagement_score(total_views: int, videos_count: int) -> float:
    """Calculate engagement score (0-12) based on average views per video.
    
    Args:
        total_views: Total channel views
        videos_count: Total videos published
        
    Returns:
        Score from 0 to 12
    """
    if videos_count <= 0:
        return 0.0
    
    avg_views_per_video = total_views / videos_count
    score = (avg_views_per_video / 50000) * 12
    return min(12.0, score)


def calculate_consistency_score(videos_count: int) -> float:
    """Calculate consistency score (0-8) based on video publishing volume.
    
    Args:
        videos_count: Total videos published
        
    Returns:
        Score from 0 to 8
    """
    if videos_count <= 0:
        return 0.0
    
    score = (videos_count / 250) * 8
    return min(8.0, score)


def calculate_channel_score(
    trust_tag: str,
    selected_count: int,
    skipped_count: int,
    subscribers_est: int,
    total_views: int,
    videos_count: int
) -> Dict[str, Any]:
    """Calculate comprehensive channel score.
    
    Args:
        trust_tag: Trust tag classification
        selected_count: Number of SELECTED videos
        skipped_count: Number of SKIPPED videos
        subscribers_est: Estimated subscriber count
        total_views: Total channel views
        videos_count: Total videos published
    
    Returns:
        Dictionary with component scores and total:
        {
            'total_score': float,
            'components': {
                'trust_score': float,
                'selection_score': float,
                'subscriber_score': float,
                'engagement_score': float,
                'consistency_score': float
            }
        }
    """
    trust = calculate_trust_score(trust_tag)
    selection = calculate_selection_score(selected_count, skipped_count)
    subscribers = calculate_subscriber_score(subscribers_est)
    engagement = calculate_engagement_score(total_views, videos_count)
    consistency = calculate_consistency_score(videos_count)
    
    total = trust + selection + subscribers + engagement + consistency
    
    return {
        'total_score': round(total, 2),
        'components': {
            'trust_score': round(trust, 2),
            'selection_score': round(selection, 2),
            'subscriber_score': round(subscribers, 2),
            'engagement_score': round(engagement, 2),
            'consistency_score': round(consistency, 2)
        }
    }


def refresh_channel_scores_async() -> None:
    """Trigger async refresh of channel scores using database procedure."""
    try:
        conn = get_db_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("CALL refresh_channel_scores()")
            conn.commit()
            logger.info("Channel scores refresh triggered successfully")
        finally:
            try:
                conn.close()
            except Exception:
                pass
    except Exception as exc:
        logger.exception("Failed to trigger channel scores refresh: %s", exc)
