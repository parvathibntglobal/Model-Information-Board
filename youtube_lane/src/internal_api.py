from datetime import datetime, timezone, timedelta
import logging
import os
from dotenv import load_dotenv

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path
from typing import Optional, Dict, Any
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import threading
import re
import random
from yaml import safe_load

# PORT NOTE (youtube_lane, phase 3): ours. With LLM_BY_HAND=true, OpenRouter
# chat requests are answered by Claude Code by hand (anooj, 2026-12-11) and no
# OpenRouter request leaves the machine. Imported BEFORE llm_call_monitor so
# the team's monitor wraps it and logs each call to llm_usage_log.
import src.services.llm_by_hand  # noqa: F401
# PORT NOTE (youtube_lane, 2026-12-17): ours. With LLM_BY_HAND off, a chat request
# to OpenRouter is sent only for LANE_LLM_MODEL, under LANE_LLM_DAILY_BUDGET_USD and
# LANE_LLM_MAX_CALLS_PER_DAY, and every call is written down for spend_ledger.
import src.services.llm_gate  # noqa: F401
import src.llm_call_monitor  # noqa: F401  — auto-intercept all LLM API calls
# PORT NOTE (youtube_lane, phase 2): ours. With YT_DATA_SOURCE=official it answers
# the team's RapidAPI requests from the YouTube Data API; otherwise it does nothing.
import src.services.official_api_bridge  # noqa: F401
# PORT NOTE (youtube_lane, phase 2): ours. When the lane is on RapidAPI, writes one
# rapidapi_call_log row per YT-API call, as src/x/twitter/rapidapi_logger.py does
# for X; with YT_DATA_SOURCE=official it does nothing (the bridge logs instead).
import src.services.yt_rapidapi_call_logger  # noqa: F401

# Import all route modules
from src.api.routes.auth import router as auth_router
# NOT PORTED YET: from src.api.routes.videos import router as videos_router
# NOT PORTED YET: from src.api.routes.collections import router as collections_router, episodes_router
# NOT PORTED YET: from src.api.routes.speakers import router as speakers_router
from src.api.routes.metrics import router as metrics_router
from src.api.routes.settings import router as settings_router
# NOT PORTED YET: from src.api.routes.channels import router as channels_router
# NOT PORTED YET: from src.api.routes.personas import router as personas_router
# NOT PORTED YET: from src.api.routes.users import router as users_router  # Added users router
# NOT PORTED YET: from src.api.routes.topics import router as topics_router
from src.api.routes.jobs import router as jobs_router
# NOT PORTED YET: from src.api.routes.channel_suggestions import router as channel_suggestions_router
# NOT PORTED YET: from src.api.routes.config import router as config_router
from src.api.routes.agent_io_logs import router as agent_io_logs_router
# NOT PORTED YET: from src.api.routes.podcasts import router as podcasts_router
# NOT PORTED YET: from src.api.routes.keywords import router as keywords_router
from src.api.routes.relevance_keywords import router as relevance_keywords_router, candidate_router as candidate_keywords_router
from src.api.routes.relevance_test import router as relevance_test_router
from src.api.routes.prompts import router as prompts_router
# NOT PORTED YET: from src.api.routes.keyword_analytics import router as keyword_analytics_router
# NOT PORTED YET: from src.api.routes.admin_channels import router as admin_channels_router
# NOT PORTED YET: from src.api.routes.admin_videos import router as admin_videos_router
# NOT PORTED YET: from src.api.routes.admin_home import router as admin_home_router
# NOT PORTED YET: from src.api.routes.admin_pool import router as admin_pool_router
# NOT PORTED YET: from src.api.routes.admin_keyword_tags import router as admin_keyword_tags_router
# NOT PORTED YET: from src.api.routes.admin_query_suggestions import router as admin_query_suggestions_router
# NOT PORTED YET: from src.api.routes.rapidapi import router as rapidapi_router
# NOT PORTED YET: from src.api.routes.rapid_search import router as rapid_search_router
from src.api.routes.channel_history import router as channel_history_router
# NOT PORTED YET: from src.api.routes.newsboard import router as newsboard_router
from src.api.routes.admin_selection import router as admin_selection_router
# NOT PORTED YET: from src.api.routes.ai_pis import router as ai_pis_router
# NOT PORTED YET: from src.api.routes.ai_pis_test import router as ai_pis_test_router
# NOT PORTED YET: from src.api.routes.ai_pis_chat import router as ai_pis_chat_router
from src.api.routes.llm_usage import router as llm_usage_router
# NOT PORTED YET: from src.api.routes.x_research import router as x_research_router
# NOT PORTED YET: from src.api.routes.x_twitter import router as x_twitter_router
# NOT PORTED YET: from src.api.routes.x_reddit import router as x_reddit_router
# NOT PORTED YET: from src.api.routes.news_publisher import router as news_publisher_router
# NOT PORTED YET: from src.transcribe_api import router as transcribe_router
# NOT PORTED YET: from src.api.routes.user_app import router as user_app_router
# NOT PORTED YET: from src.api.routes.user_tasks import router as user_tasks_router
# NOT PORTED YET: from src.api.routes.user_feeds import router as user_feeds_router
# NOT PORTED YET: from src.api.routes.user_suggestions import router as user_suggestions_router
from src.api.routes.user_system_topics import router as user_system_topics_router
# NOT PORTED YET: from src.api.routes.admin_system_topics import router as admin_system_topics_router
# NOT PORTED YET: from src.api.routes.admin_categories import router as admin_categories_router
from src.api.routes.user_articles import router as user_articles_router
# NOT PORTED YET: from src.api.routes.article_chat import router as article_chat_router
# NOT PORTED YET: from src.api.routes.article_engagement import router as article_engagement_router
# NOT PORTED YET: from src.api.routes.notifications import router as notifications_router
# NOT PORTED YET: from src.api.routes.conversation_updates import router as conversation_updates_router
# NOT PORTED YET: from src.api.routes.admin_monitors import router as admin_monitors_router
from src.api.routes.admin_articles import router as admin_articles_router
# NOT PORTED YET: from src.api.routes.admin_speakers import router as admin_speakers_router
# NOT PORTED YET: from src.api.routes.admin_logs import router as admin_logs_router
# NOT PORTED YET: from src.api.routes.admin_observability import router as admin_observability_router
# NOT PORTED YET: from src.api.routes.auto_play import router as auto_play_router
from src.api.routes.multi_signal import router as multi_signal_router
# NOT PORTED YET: from src.api.routes.chip_rotation import (
# NOT PORTED YET:     config_router as chip_collection_config_router,
# NOT PORTED YET:     candidate_router as candidate_chips_router,
# NOT PORTED YET:     rotation_router as chip_rotation_router,
# NOT PORTED YET: )
from src.api.utils import (
    API_PREFIX, get_db_connection, require_auth,
    normalize_query_value, parse_iso_date, parse_iso_datetime,
    AUTH_DISABLED, ensure_database_initialized_on_startup,
    bootstrap_super_admin_account
)

# Load environment variables
load_dotenv()

# Windows Git Bash often provides TEMP/TMP that point to session-specific or non-existent paths.
# Ensure TEMP/TMP/TMPDIR resolve to a valid, writable directory before any Playwright usage.
def _ensure_windows_temp_env() -> None:
    try:
        if os.name != "nt":
            return
        # Allow explicit override
        prefer = os.getenv("PLAYWRIGHT_TEMP_DIR")
        if prefer:
            target = Path(prefer)
        else:
            local_appdata = os.getenv("LOCALAPPDATA")
            if local_appdata:
                target = Path(local_appdata) / "Temp" / "Playwright"
            else:
                # Fallback for unusual environments
                target = Path("C:/Temp/Playwright")
        # Create the directory if missing
        try:
            target.mkdir(parents=True, exist_ok=True)
        except Exception:
            # best-effort; continue
            pass
        # Fix environment variables if unset or pointing to a missing directory
        for key in ("TEMP", "TMP", "TMPDIR"):
            cur = os.getenv(key)
            if not cur or not Path(cur).exists():
                os.environ[key] = str(target)
    except Exception:
        logging.getLogger("yt.internal_api").exception("Temp dir bootstrap failed")

_ensure_windows_temp_env()

app = FastAPI(title="YTVideoCollection Internal API", version="1.0.0")

# CORS configuration
_cors_origins_env = os.getenv("API_CORS_ORIGINS")
_cors_origins = (
    [origin.strip() for origin in _cors_origins_env.split(",") if origin.strip()]
    if _cors_origins_env
    else ["*"]
)
# Ensure explane.ai is always allowed
if _cors_origins != ["*"] and "https://explane.ai" not in _cors_origins:
    _cors_origins.append("https://explane.ai")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_origin_regex=r"(https://.*\.ngrok-free\.dev|https://explane\.ai|http://localhost:\d+)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize database on first run (only if core tables are missing)
@app.on_event("startup")
def _init_db_on_startup():
    ensure_database_initialized_on_startup()
    # Ensure a super admin exists if env vars are provided
    bootstrap_super_admin_account()

# Handle default icon fallback before mounting static directories
@app.get("/icons/default.png")
@app.get("/assets/icons/default.png")
def get_default_icon():
    """Serve a default icon, falling back to an existing icon if default.png doesn't exist"""
    default_path = Path("assets/icons/default.png")
    if default_path.exists():
        return FileResponse(str(default_path), media_type="image/png")
    
    # Fallback to an existing icon (e.g., arrow.svg or first persona icon)
    fallback_paths = [
        Path("assets/icons/arrow.svg"),
        Path("assets/icons/persona/business.png"),
        Path("assets/icons/sources/youtb_icon.png"),
    ]
    
    for fallback in fallback_paths:
        if fallback.exists():
            media_type = "image/svg+xml" if fallback.suffix == ".svg" else "image/png"
            return FileResponse(str(fallback), media_type=media_type)
    
    # If no fallback exists, return a 404
    from fastapi import HTTPException, status
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No default icon available")

# Serve static files (after fallback route so it can override missing file)
app.mount("/podcast", StaticFiles(directory="podcast"), name="podcast")
app.mount("/assets", StaticFiles(directory="assets", html=True), name="assets")
app.mount("/icons", StaticFiles(directory="assets/icons", html=True), name="icons")

# Ensure screenshots directory exists and expose it for direct linking from API responses
Path("logs/screenshots").mkdir(parents=True, exist_ok=True)
app.mount("/screenshots", StaticFiles(directory="logs/screenshots"), name="screenshots")

# Logger setup
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
logger = logging.getLogger("yt.internal_api")

# -------------------------------
# Background scheduler (restored from legacy internal_api)
# -------------------------------

CONFIG_PATH = Path("config/config.yml").resolve()
DEFAULT_SCHEDULER_TZ = "UTC"

_scheduler: Optional[BackgroundScheduler] = None
_scheduler_lock = threading.Lock()
_ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.+?))?\}")

def _expand_env_placeholders(raw: str) -> str:
    def repl(m: "re.Match[str]") -> str:
        key = m.group(1)
        default = m.group(2)
        val = os.getenv(key)
        return val if val is not None else (default or "")
    return _ENV_VAR_PATTERN.sub(repl, raw)

def _load_config_dict() -> Dict[str, Any]:
    try:
        raw = CONFIG_PATH.read_text(encoding="utf-8")
    except Exception:
        return {}
    expanded = _expand_env_placeholders(raw)
    data = safe_load(expanded) or {}
    return data if isinstance(data, dict) else {}

def _resolve_scheduler_timezone(cfg: Dict[str, Any]) -> ZoneInfo:
    tz_name = str(cfg.get("timezone") or DEFAULT_SCHEDULER_TZ)
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo(DEFAULT_SCHEDULER_TZ)

def _run_job(job: str) -> Dict[str, Any]:
    started_at = datetime.now(timezone.utc).isoformat()
    try:
        j = (job or "").strip().lower()
        if j == "subscriptions":
            flow = str(os.getenv("SUBSCRIPTION_FLOW", "feed")).strip().lower()
            if flow == "legacy":
                from src.subscription_collector import SubscriptionCollector
                SubscriptionCollector().collect()
            else:
                # PORT FIX: fall back only when the feed collector is unavailable
                # (cannot be imported), as the team's comment says. Their
                # `except Exception` also fell back after a run failure, a
                # captcha / unusual-traffic stop included, starting the legacy
                # collector, which visits every subscribed channel's page, on the
                # same account straight after a block.
                try:
                    from src.subscription_feed_collector import FeedSubscriptionCollector
                except ImportError:
                    FeedSubscriptionCollector = None  # type: ignore[assignment]
                if FeedSubscriptionCollector is not None:
                    FeedSubscriptionCollector().collect()
                else:
                    # Fallback to legacy when feed collector unavailable
                    from src.subscription_collector import SubscriptionCollector
                    SubscriptionCollector().collect()
        elif j == "home":
            from src.home_recommendations_collector import HomeRecommendationsCollector
            HomeRecommendationsCollector().collect()
        elif j == "ai_filtered":
            from src.ai_recommendations_collector import AIRecommendationsCollector
            AIRecommendationsCollector().collect()
        elif j == "new_to_you":
            from src.new_to_you_collector import NewToYouRecommendationsCollector
            NewToYouRecommendationsCollector().collect()
        elif j == "channel_history":
            import asyncio
            from src.channel_history_collector import run_channel_history_collection
            asyncio.run(run_channel_history_collection())
        elif j == "keywords":
            # Legacy Playwright scraping flow (kept for reuse):
            # from src.keyword_monitoring_collector import KeywordMonitoringCollector
            # KeywordMonitoringCollector().collect()
            # New RapidAPI-based keyword search flow:
            # PORT FIX (ours, 2026-12-23): answer from the run's own result; it was
            # thrown away, so a run whose every search failed answered SUCCESS.
            from src.services.rapidapi_search_client import (  # type: ignore
                keywords_job_result,
                run_keywords_via_rapidapi,
            )
            return keywords_job_result(run_keywords_via_rapidapi(), started_at)
        elif j == "transcription":
            # Daily transcription job: scans DB and processes pending videos via local pipeline
            from src.jobs.transcription_cron import run_transcription_daily  # type: ignore
            run_transcription_daily()
        elif j == "live_status_recheck":
            # Daily live-stream recheck: re-queries RapidAPI for is_live=TRUE rows,
            # refreshes metadata when the stream has ended, and re-promotes rows
            # that were SKIPPED solely because they were live.
            from src.jobs.live_status_recheck_cron import run_live_status_recheck_daily  # type: ignore
            run_live_status_recheck_daily()
        elif j == "article_generation":
            # Daily article generation job: picks up videos with completed transcription
            # but no article and runs the article_generation_agent for each
            from src.jobs.article_generation_cron import run_article_generation_daily  # type: ignore
            run_article_generation_daily()
        elif j == "newsboard":
            # Daily newsboard job: triggers newsboard pipeline for configured profiles
            from src.jobs.newsboard_cron import run_newsboard_daily  # type: ignore
            run_newsboard_daily()
        elif j == "logs_backup":
            # Daily logs backup job: uploads yesterday's logs to S3 and deletes local on success
            from src.jobs.logs_backup_cron import run_logs_backup_daily  # type: ignore
            run_logs_backup_daily()
        elif j == "srt_backup":
            # Daily SRT backup job: uploads yesterday's SRT files from downloads/ to S3
            from src.jobs.srt_backup_cron import run_srt_backup_daily  # type: ignore
            run_srt_backup_daily()
        elif j == "keyword_performance":
            # Weekly keyword maintenance: promote/demote, NER candidates
            from src.jobs.keyword_performance_cron import run_keyword_performance_weekly  # type: ignore
            run_keyword_performance_weekly()
        elif j == "keyword_mining":
            # Daily LLM keyword generation from fresh topic + video titles (T4-4/D3)
            from src.jobs.keyword_performance_cron import run_keyword_mining_daily  # type: ignore
            run_keyword_mining_daily()
        elif j == "keyword_hits":
            # Index keyword hits against stored transcript segments
            from src.jobs.keyword_hits_cron import run_keyword_hits_cron  # type: ignore
            run_keyword_hits_cron()
        elif j == "channel_trust_review":
            # Weekly channel trust tag auto-promote/demote and score refresh
            from src.jobs.channel_trust_review_cron import run_channel_trust_review_weekly  # type: ignore
            run_channel_trust_review_weekly()
        elif j == "keyword_channel_discovery":
            # Weekly keyword→channel discovery via RapidAPI (T4-1)
            from src.jobs.keyword_channel_discovery_cron import discover_channels_for_keywords  # type: ignore
            discover_channels_for_keywords()
        elif j == "related_channel_discovery":
            # Weekly related-channel graph traversal from trusted channels (T4-2)
            from src.jobs.related_channel_discovery_cron import run_related_channel_discovery_weekly  # type: ignore
            run_related_channel_discovery_weekly()
        elif j == "monitoring_jobs":
            # Hourly check of active monitoring_jobs for new matching videos (T5-10)
            from src.jobs.monitoring_jobs_cron import run_monitoring_jobs_cron  # type: ignore
            run_monitoring_jobs_cron()
        elif j == "suggestion_refresh":
            # Daily AI PIS suggestion generation + stale cleanup
            from src.ai_pis.suggestion_agent import refresh_all_suggestions, expire_stale_suggestions  # type: ignore
            expire_stale_suggestions()
            refresh_all_suggestions()
        elif j == "user_monitors_check":
            # Check active user monitors for new matching content (24/7 agent)
            from src.jobs.user_monitors_cron import run_user_monitors_check  # type: ignore
            run_user_monitors_check()
        elif j == "notifications_fanout":
            # Daily fan-out: new_article + bookmark_activity notifications
            from src.jobs.notifications_cron import run_notifications_fanout_daily  # type: ignore
            run_notifications_fanout_daily()
        elif j == "notifications_cleanup":
            # Daily cleanup: prune read >7d and stale unread >90d notifications
            from src.jobs.notifications_cron import run_notifications_cleanup_daily  # type: ignore
            run_notifications_cleanup_daily()
        elif j == "auto_play":
            # Play selected home-rec videos to train YouTube algorithm
            from src.auto_play_collector import run_auto_play  # type: ignore
            run_auto_play()
        elif j == "chip_rotation":
            # Chip rotation orchestrator: picks at most one chip per wake-up under
            # round-robin fairness with daily cap, min-gap, quiet hours, captcha pause
            from src.jobs.chip_rotation_cron import run_chip_rotation_hourly  # type: ignore
            run_chip_rotation_hourly()
        elif j == "multi_signal_scoring":
            # Multi-signal scoring: refresh growth + virality + importance via
            # LLM over recent + unscored videos. Wired to APScheduler through
            # the config.yml `multi_signal_scoring` entry plus MAP in
            # _register_scheduled_jobs.
            from src.jobs.multi_signal_scoring_job import run_multi_signal_scoring_job  # type: ignore
            run_multi_signal_scoring_job()
        elif j == "video_retention":
            # PORT NOTE (ours, anooj 2026-12-11): delete videos uploaded more
            # than VIDEO_RETENTION_DAYS (60) days ago; src/jobs/video_retention_job.py.
            from src.jobs.video_retention_job import run_video_retention_job  # type: ignore
            return {"ok": True, "source": "VIDEO_RETENTION", "status": "SUCCESS",
                    "startedAt": started_at, **run_video_retention_job()}
        elif j == "pool_health_watchdog":
            # Read recent pool_health_snapshots, classify exhaustion / idle-in-tx
            # / pgbouncer waiters, fire ntfy + in-app alerts, auto-resolve cleared.
            from src.jobs.pool_health_watchdog_cron import run_pool_health_watchdog  # type: ignore
            run_pool_health_watchdog()
        elif j == "srt_backfill":
            # Pace-controlled SRT backfill across all feed_types: pulls SRT
            # for AI_FILTERED / KEYWORD / HISTORY_COLLECTION / chip-auto-select
            # rows that the synchronous selector path doesn't cover. RapidAPI
            # first, yt-dlp fallback (batch throttle bucket).
            from src.jobs.srt_backfill_cron import run_srt_backfill_cron  # type: ignore
            run_srt_backfill_cron()
        else:
            return {"ok": False, "error": f"Unknown job '{job}'", "startedAt": started_at}
        return {"ok": True, "source": j.upper(), "status": "SUCCESS", "startedAt": started_at}
    except Exception as exc:
        return {"ok": False, "source": job, "status": "FAILED", "error": str(exc), "startedAt": started_at}

def _execute_scheduled_job(job_name: str, config_key: str) -> None:
    try:
        logging.getLogger("yt.internal_api").info("Scheduler triggered '%s' (config=%s)", job_name, config_key)
    except Exception:
        pass
    _run_job(job_name)

def _schedule_ai_filtered_splayed_run(config_key: str, window_minutes: int = 30) -> None:
    """
    Schedule the AI-FILTERED ingestion to run once within [cron_time, cron_time + window_minutes].
    Uses a one-off DateTrigger at a random offset each day.
    Honors env override AI_SPLAY_WINDOW_MINUTES and avoids replacing an existing future splay.
    """
    try:
        with _scheduler_lock:
            sched = _scheduler
        if sched is None or not getattr(sched, "running", False):
            return

        # Allow overriding the splay window via env for testing/tuning
        try:
            _env_val = os.getenv("AI_SPLAY_WINDOW_MINUTES")
            if _env_val is not None and str(_env_val).strip() != "":
                window_minutes = int(str(_env_val).strip())
        except Exception:
            # ignore env parse issues
            pass

        # If a splayed run is already scheduled in the future, do not replace it
        job_id = f"ai_filtered:{config_key}:splay"
        try:
            existing = sched.get_job(job_id)
        except Exception:
            existing = None
        if existing is not None:
            try:
                nrt = getattr(existing, "next_run_time", None)
                if nrt is not None:
                    now_local = datetime.now(sched.timezone)
                    # Ensure aware comparison if next_run_time is naive
                    try:
                        if getattr(nrt, "tzinfo", None) is None:
                            nrt = nrt.replace(tzinfo=sched.timezone)
                    except Exception:
                        pass
                    if nrt > now_local:
                        logging.getLogger("yt.internal_api").info(
                            "AI_FILTERED splay already scheduled at %s; skipping reschedule",
                            nrt.isoformat(),
                        )
                        return
            except Exception:
                # If inspection fails, proceed to schedule a new job
                pass

        # Random delay in [0, window_minutes]
        delay_seconds = int(random.uniform(0, max(1, window_minutes) * 60))
        run_at = datetime.now(sched.timezone) + timedelta(seconds=delay_seconds)
        sched.add_job(
            _execute_scheduled_job,
            trigger="date",
            run_date=run_at,
            args=["ai_filtered", config_key],
            id=job_id,
            replace_existing=True,
            max_instances=1,
            misfire_grace_time=300,
        )
        logging.getLogger("yt.internal_api").info(
            "AI_FILTERED splay scheduled at %s (offset=%ds)", run_at.isoformat(), delay_seconds
        )
    except Exception:
        logging.getLogger("yt.internal_api").exception("Failed to schedule AI_FILTERED splayed run")

def _ai_filtered_wrapper_job(config_key: str) -> None:
    """
    Wrapper triggered by cron at the window start time.
    It schedules the actual AI-FILTERED run at a random time within the next 30 minutes.
    """
    _schedule_ai_filtered_splayed_run(config_key, window_minutes=30)

def _schedule_home_splayed_run(config_key: str, window_minutes: int = 30) -> None:
    """
    Schedule the HOME ingestion to run once within [cron_time, cron_time + window_minutes].
    Uses a one-off DateTrigger at a random offset each day.
    Honors env override HOME_SPLAY_WINDOW_MINUTES and avoids replacing an existing future splay.
    """
    try:
        with _scheduler_lock:
            sched = _scheduler
        if sched is None or not getattr(sched, "running", False):
            return

        # Allow overriding the splay window via env
        try:
            _env_val = os.getenv("HOME_SPLAY_WINDOW_MINUTES")
            if _env_val is not None and str(_env_val).strip() != "":
                window_minutes = int(str(_env_val).strip())
        except Exception:
            pass

        # If a splayed run is already scheduled in the future, do not replace it
        job_id = f"home:{config_key}:splay"
        try:
            existing = sched.get_job(job_id)
        except Exception:
            existing = None
        if existing is not None:
            try:
                nrt = getattr(existing, "next_run_time", None)
                if nrt is not None:
                    now_local = datetime.now(sched.timezone)
                    try:
                        if getattr(nrt, "tzinfo", None) is None:
                            nrt = nrt.replace(tzinfo=sched.timezone)
                    except Exception:
                        pass
                    if nrt > now_local:
                        logging.getLogger("yt.internal_api").info(
                            "HOME splay already scheduled at %s; skipping reschedule",
                            nrt.isoformat(),
                        )
                        return
            except Exception:
                pass

        # Random delay in [0, window_minutes]
        delay_seconds = int(random.uniform(0, max(1, window_minutes) * 60))
        run_at = datetime.now(sched.timezone) + timedelta(seconds=delay_seconds)
        sched.add_job(
            _execute_scheduled_job,
            trigger="date",
            run_date=run_at,
            args=["home", config_key],
            id=job_id,
            replace_existing=True,
            max_instances=1,
            misfire_grace_time=300,
        )
        logging.getLogger("yt.internal_api").info(
            "HOME splay scheduled at %s (offset=%ds)", run_at.isoformat(), delay_seconds
        )
    except Exception:
        logging.getLogger("yt.internal_api").exception("Failed to schedule HOME splayed run")

def _home_wrapper_job(config_key: str) -> None:
    """
    Wrapper triggered by cron at the window start time for HOME.
    It schedules the actual HOME run at a random time within the next 30 minutes.
    """
    _schedule_home_splayed_run(config_key, window_minutes=30)

def _schedule_subscriptions_splayed_run(config_key: str, window_minutes: int = 30) -> None:
    """
    Schedule the SUBSCRIPTIONS ingestion to run once within [cron_time, cron_time + window_minutes].
    Uses a one-off DateTrigger at a random offset each cycle.
    Honors env override SUBSCRIPTIONS_SPLAY_WINDOW_MINUTES and avoids replacing an existing future splay.
    """
    try:
        with _scheduler_lock:
            sched = _scheduler
        if sched is None or not getattr(sched, "running", False):
            return

        # Allow overriding the splay window via env for testing/tuning
        try:
            _env_val = os.getenv("SUBSCRIPTIONS_SPLAY_WINDOW_MINUTES")
            if _env_val is not None and str(_env_val).strip() != "":
                window_minutes = int(str(_env_val).strip())
        except Exception:
            pass

        # If a splayed run is already scheduled in the future, do not replace it
        job_id = f"subscriptions:{config_key}:splay"
        try:
            existing = sched.get_job(job_id)
        except Exception:
            existing = None
        if existing is not None:
            try:
                nrt = getattr(existing, "next_run_time", None)
                if nrt is not None:
                    now_local = datetime.now(sched.timezone)
                    try:
                        if getattr(nrt, "tzinfo", None) is None:
                            nrt = nrt.replace(tzinfo=sched.timezone)
                    except Exception:
                        pass
                    if nrt > now_local:
                        logging.getLogger("yt.internal_api").info(
                            "SUBSCRIPTIONS splay already scheduled at %s; skipping reschedule",
                            nrt.isoformat(),
                        )
                        return
            except Exception:
                pass

        # Random delay in [0, window_minutes]
        delay_seconds = int(random.uniform(0, max(1, window_minutes) * 60))
        run_at = datetime.now(sched.timezone) + timedelta(seconds=delay_seconds)
        sched.add_job(
            _execute_scheduled_job,
            trigger="date",
            run_date=run_at,
            args=["subscriptions", config_key],
            id=job_id,
            replace_existing=True,
            max_instances=1,
            misfire_grace_time=300,
        )
        logging.getLogger("yt.internal_api").info(
            "SUBSCRIPTIONS splay scheduled at %s (offset=%ds)", run_at.isoformat(), delay_seconds
        )
    except Exception:
        logging.getLogger("yt.internal_api").exception("Failed to schedule SUBSCRIPTIONS splayed run")

def _subscriptions_wrapper_job(config_key: str) -> None:
    """
    Wrapper triggered by cron at the window start time for SUBSCRIPTIONS.
    It schedules the actual SUBSCRIPTIONS run at a random time within the next 30 minutes.
    """
    _schedule_subscriptions_splayed_run(config_key, window_minutes=30)

def _is_cron_enabled(config_key: str) -> bool:
    """Check if a cron job is enabled via settings/env. Default: True (all jobs enabled unless explicitly disabled)."""
    _LEGACY = {
        "transcription_daily": "ENABLE_TRANSCRIPTION_CRON",
        "article_generation_daily": "ENABLE_ARTICLE_GENERATION_CRON",
        "ai_generated_detection_daily": "ENABLE_AI_DETECTION",
        "live_status_recheck_daily": "ENABLE_LIVE_STATUS_RECHECK_CRON",
    }
    gate_key = _LEGACY.get(config_key, f"ENABLE_{config_key.upper()}_CRON")
    try:
        from src.settings_provider import get_bool as _get_bool
        return _get_bool(gate_key, True)
    except Exception:
        return os.getenv(gate_key, "1").strip().lower() in {"1", "true", "yes", "on"}

def _register_scheduled_jobs(scheduler: BackgroundScheduler, cfg: Dict[str, Any]) -> int:
    jobs_cfg = cfg.get("jobs") or {}
    if not isinstance(jobs_cfg, dict):
        return 0
    # Map config keys -> internal job names
    MAP = {
        # "subscriptions_daily": "subscriptions",  # managed via randomized wrapper
        # "home_recs_daily": "home",  # managed via randomized wrapper
        "keywords_daily": "keywords",
        "transcription_daily": "transcription",
        "live_status_recheck_daily": "live_status_recheck",
        "article_generation_daily": "article_generation",
        # "newsboard_daily": "newsboard",  # disabled — high LLM cost ($5/run via topic_selection_newsboard)
        "logs_backup_daily": "logs_backup",
        "srt_backup_daily": "srt_backup",
        "keyword_performance_weekly": "keyword_performance",
        "keyword_mining_daily": "keyword_mining",
        "keyword_hits_daily": "keyword_hits",
        "channel_trust_review_weekly": "channel_trust_review",
        "keyword_channel_discovery_weekly": "keyword_channel_discovery",
        "related_channel_discovery_weekly": "related_channel_discovery",
        "monitoring_jobs_hourly": "monitoring_jobs",
        "suggestion_refresh": "suggestion_refresh",
        "user_monitors_check": "user_monitors_check",
        "notifications_fanout_daily": "notifications_fanout",
        "notifications_cleanup_daily": "notifications_cleanup",
        "auto_play_daily": "auto_play",
        "chip_rotation_hourly": "chip_rotation",
        "multi_signal_scoring": "multi_signal_scoring",
        "video_retention_daily": "video_retention",  # PORT NOTE (ours, 2026-12-11)
        "pool_health_watchdog": "pool_health_watchdog",
        "srt_backfill_hourly": "srt_backfill",
    }
    registered = 0
    # Register standard mapped daily jobs
    for key, expr in jobs_cfg.items():
        job = MAP.get(key)
        if not job:
            continue
        # Generic enable/disable gate: ENABLE_{KEY}_CRON (default=true)
        if not _is_cron_enabled(key):
            try:
                logging.getLogger("yt.internal_api").info("Skipping schedule for %s: disabled via env", key)
            except Exception:
                pass
            continue
        cron = str(expr or "").strip().strip('"').strip("'")
        if not cron:
            continue
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _execute_scheduled_job,
                trigger=trigger,
                args=[job, key],
                id=f"{job}:{key}",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
        except Exception as exc:
            logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", cron, key, exc)
    # Special-case: AI-FILTERED runs at a random time window on its cron (e.g., every 4 hours).
    ai_expr = jobs_cfg.get("ai_filtered")
    ai_cron = str(ai_expr or "").strip().strip('"').strip("'")
    if ai_cron and _is_cron_enabled("ai_filtered"):
        try:
            ai_trigger = CronTrigger.from_crontab(ai_cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _ai_filtered_wrapper_job,
                trigger=ai_trigger,
                args=["ai_filtered"],
                id="ai_filtered:ai_filtered",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
        except Exception as exc:
            logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", ai_cron, "ai_filtered", exc)

    # Special-case: HOME runs at a random time in a window each day.
    home_expr = jobs_cfg.get("home_recs_daily")
    home_cron = str(home_expr or "").strip().strip('"').strip("'")
    if home_cron and _is_cron_enabled("home_recs_daily"):
        try:
            home_trigger = CronTrigger.from_crontab(home_cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _home_wrapper_job,
                trigger=home_trigger,
                args=["home_recs_daily"],
                id="home:home_recs_daily",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
        except Exception as exc:
            logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", home_cron, "home_recs_daily", exc)

    # Special-case: SUBSCRIPTIONS runs at a random time in a window each cycle.
    subs_expr = jobs_cfg.get("subscriptions_daily")
    subs_cron = str(subs_expr or "").strip().strip('"').strip("'")
    if subs_cron and _is_cron_enabled("subscriptions_daily"):
        try:
            subs_trigger = CronTrigger.from_crontab(subs_cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _subscriptions_wrapper_job,
                trigger=subs_trigger,
                args=["subscriptions_daily"],
                id="subscriptions:subscriptions_daily",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
        except Exception as exc:
            logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", subs_cron, "subscriptions_daily", exc)

    # NEW_TO_YOU: runs twice daily at configured times (direct cron, no splay)
    new_to_you_expr = jobs_cfg.get("new_to_you")
    new_to_you_cron = str(new_to_you_expr or "").strip().strip('"').strip("'")
    if new_to_you_cron and _is_cron_enabled("new_to_you"):
        try:
            new_to_you_trigger = CronTrigger.from_crontab(new_to_you_cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _execute_scheduled_job,
                trigger=new_to_you_trigger,
                args=["new_to_you", "new_to_you"],
                id="new_to_you:new_to_you",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
        except Exception as exc:
            logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", new_to_you_cron, "new_to_you", exc)

    # --- X (Twitter/Reddit) scheduler jobs (env-based config) ---
    registered += _register_x_scheduled_jobs(scheduler)

    return registered


def _register_x_scheduled_jobs(scheduler: BackgroundScheduler) -> int:
    """Register X pipeline cron jobs from env vars. Returns count of jobs added."""
    _log = logging.getLogger("yt.internal_api")
    registered = 0

    # Twitter pipeline hourly
    if os.getenv("TWITTER_PIPELINE_ENABLED", "false").strip().lower() in ("1", "true"):
        cron = os.getenv("TWITTER_PIPELINE_CRON", "0 * * * *").strip()
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _run_x_twitter_pipeline,
                trigger=trigger,
                id="x:twitter_pipeline",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
            _log.info("X twitter_pipeline scheduled: %s", cron)
        except Exception as exc:
            _log.error("Invalid X twitter_pipeline cron '%s': %s", cron, exc)

    # Growth check (12h)
    if os.getenv("GROWTH_CHECK_ENABLED", "false").strip().lower() in ("1", "true"):
        cron = os.getenv("GROWTH_CHECK_CRON", "0 */12 * * *").strip()
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _run_x_growth_check,
                trigger=trigger,
                id="x:growth_check",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
            _log.info("X growth_check scheduled: %s", cron)
        except Exception as exc:
            _log.error("Invalid X growth_check cron '%s': %s", cron, exc)

    # Reddit daily
    if os.getenv("REDDIT_DAILY_ENABLED", "false").strip().lower() in ("1", "true"):
        cron = os.getenv("REDDIT_DAILY_CRON", "40 2 * * *").strip()
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _run_x_reddit_daily,
                trigger=trigger,
                id="x:reddit_daily",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
            _log.info("X reddit_daily scheduled: %s", cron)
        except Exception as exc:
            _log.error("Invalid X reddit_daily cron '%s': %s", cron, exc)

    # Reddit weekly
    if os.getenv("REDDIT_WEEKLY_ENABLED", "false").strip().lower() in ("1", "true"):
        cron = os.getenv("REDDIT_WEEKLY_CRON", "10 3 * * 3").strip()
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=scheduler.timezone)
            scheduler.add_job(
                _run_x_reddit_weekly,
                trigger=trigger,
                id="x:reddit_weekly",
                max_instances=1,
                replace_existing=True,
                misfire_grace_time=300,
            )
            registered += 1
            _log.info("X reddit_weekly scheduled: %s", cron)
        except Exception as exc:
            _log.error("Invalid X reddit_weekly cron '%s': %s", cron, exc)

    return registered


def _run_x_twitter_pipeline():
    """Execute the X Twitter pipeline job."""
    _log = logging.getLogger("yt.internal_api")
    try:
        from src.x.twitter.scheduler import job
        _log.info("[X] Starting twitter pipeline job")
        job()
        _log.info("[X] Twitter pipeline job completed")
    except Exception as e:
        _log.error("[X] Twitter pipeline job failed: %s", e, exc_info=True)


def _run_x_growth_check():
    """Execute the X growth check job."""
    _log = logging.getLogger("yt.internal_api")
    try:
        from src.x.twitter.scheduler import growth_check_job
        _log.info("[X] Starting growth check job")
        growth_check_job()
        _log.info("[X] Growth check job completed")
    except Exception as e:
        _log.error("[X] Growth check job failed: %s", e, exc_info=True)


def _run_x_reddit_daily():
    """Execute the X Reddit daily job."""
    _log = logging.getLogger("yt.internal_api")
    try:
        from src.x.reddit.scheduler import run_daily_job
        _log.info("[X] Starting reddit daily job")
        run_daily_job()
        _log.info("[X] Reddit daily job completed")
    except Exception as e:
        _log.error("[X] Reddit daily job failed: %s", e, exc_info=True)


def _run_x_reddit_weekly():
    """Execute the X Reddit weekly job."""
    _log = logging.getLogger("yt.internal_api")
    try:
        from src.x.reddit.scheduler import run_weekly_job
        _log.info("[X] Starting reddit weekly job")
        run_weekly_job()
        _log.info("[X] Reddit weekly job completed")
    except Exception as e:
        _log.error("[X] Reddit weekly job failed: %s", e, exc_info=True)

    # --- Scheduler config overrides (DB-driven) ---

SETTING_TO_CONFIG_KEY = {
    "SUBSCRIPTIONS_DAILY_CRON": "subscriptions_daily",
    "HOME_RECS_DAILY_CRON": "home_recs_daily",
    "AI_FILTERED_CRON": "ai_filtered",
    "NEW_TO_YOU_CRON": "new_to_you",
    "KEYWORD_RECS_DAILY_CRON": "keywords_daily",
    "TRANSCRIPTION_DAILY_CRON": "transcription_daily",
    "ARTICLE_GENERATION_DAILY_CRON": "article_generation_daily",
    "LOGS_BACKUP_DAILY_CRON": "logs_backup_daily",
    "SRT_BACKUP_DAILY_CRON": "srt_backup_daily",
    "KEYWORD_PERFORMANCE_WEEKLY_CRON": "keyword_performance_weekly",
    "KEYWORD_MINING_DAILY_CRON": "keyword_mining_daily",
    "KEYWORD_HITS_DAILY_CRON": "keyword_hits_daily",
    "CHANNEL_TRUST_REVIEW_WEEKLY_CRON": "channel_trust_review_weekly",
    "KEYWORD_CHANNEL_DISCOVERY_WEEKLY_CRON": "keyword_channel_discovery_weekly",
    "RELATED_CHANNEL_DISCOVERY_WEEKLY_CRON": "related_channel_discovery_weekly",
    "MONITORING_JOBS_HOURLY_CRON": "monitoring_jobs_hourly",
    "USER_MONITORS_CHECK_CRON": "user_monitors_check",
}

def _fetch_db_cron_overrides() -> Dict[str, str]:
    try:
        conn = get_db_connection()
    except Exception:
        return {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key, value FROM settings WHERE key = ANY(%s)",
                (list(SETTING_TO_CONFIG_KEY.keys()),),
            )
            rows = cur.fetchall() or []
    except Exception:
        logging.getLogger("yt.internal_api").exception("Failed reading cron overrides from DB")
        return {}
    finally:
        try:
            conn.close()
        except Exception:
            pass
    out: Dict[str, str] = {}
    for r in rows:
        # Support both tuple rows and dict-like rows depending on connection row_factory
        k = str(((r.get("key") if isinstance(r, dict) else r[0]) or "")).strip()
        v = str(((r.get("value") if isinstance(r, dict) else r[1]) or "")).strip()
        if not v:
            continue
        try:
            CronTrigger.from_crontab(v)
            out[k] = v
        except Exception as exc:
            logging.getLogger("yt.internal_api").error("Ignoring invalid cron '%s' for setting %s: %s", v, k, exc)
    return out

def _apply_db_cron_overrides(cfg: Dict[str, Any]) -> Dict[str, Any]:
    overrides = _fetch_db_cron_overrides()
    if not overrides:
        return cfg
    jobs = dict(cfg.get("jobs") or {})
    for setting_key, config_key in SETTING_TO_CONFIG_KEY.items():
        cron = overrides.get(setting_key)
        if cron:
            jobs[config_key] = cron
    new_cfg = dict(cfg)
    new_cfg["jobs"] = jobs
    return new_cfg

def _fetch_cron_interval_hours() -> Optional[int]:
    try:
        conn = get_db_connection()
    except Exception:
        return None
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM settings WHERE key = %s LIMIT 1", ("CRON_REFRESH_INTERVAL_HOURS",))
            row = cur.fetchone()
            if not row:
                return None
            try:
                raw = row.get("value") if isinstance(row, dict) else row[0]
                hours = int(str(raw).strip())
                return hours if hours > 0 else None
            except Exception:
                return None
    except Exception:
        logging.getLogger("yt.internal_api").exception("Error reading CRON_REFRESH_INTERVAL_HOURS")
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass

def _update_cron_interval_only(cron_expr: Optional[str], new_hours: int) -> Optional[str]:
    try:
        s = str(cron_expr or "").strip()
        if not s:
            return None
        parts = s.split()
        if len(parts) < 5:
            return None
        hour = parts[1].strip()
        if "/" not in hour:
            return None
        base, _, step = hour.partition("/")
        if not step.strip().isdigit():
            return None
        parts[1] = f"{base}/{int(new_hours)}" if base else f"*/{int(new_hours)}"
        candidate = " ".join(parts[:5])
        CronTrigger.from_crontab(candidate)
        return candidate
    except Exception:
        return None

def _apply_global_interval_override(cfg: Dict[str, Any]) -> Dict[str, Any]:
    hours = _fetch_cron_interval_hours()
    if not hours:
        return cfg
    jobs = dict(cfg.get("jobs") or {})
    applied = False
    for key, expr in list(jobs.items()):
        updated = _update_cron_interval_only(str(expr), hours)
        if updated:
            jobs[key] = updated
            applied = True
    if applied:
        new_cfg = dict(cfg)
        new_cfg["jobs"] = jobs
        return new_cfg
    return cfg

@app.on_event("startup")
def _start_background_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None and getattr(_scheduler, "running", False):
            return
        cfg = _load_config_dict()
        cfg = _apply_db_cron_overrides(cfg)
        cfg = _apply_global_interval_override(cfg)
        tz = _resolve_scheduler_timezone(cfg)
        scheduler = BackgroundScheduler(timezone=tz)
        try:
            n = _register_scheduled_jobs(scheduler, cfg)
            scheduler.start()
            _log = logging.getLogger("yt.internal_api")
            _log.info("Background scheduler started with %d job(s)", n)
            # Emit next run times for visibility
            try:
                jobs = scheduler.get_jobs()
                _log.info("Scheduler timezone=%s now_utc=%s", scheduler.timezone, datetime.now(timezone.utc).isoformat())
                for j in jobs:
                    nrt = getattr(j, "next_run_time", None)
                    if nrt is not None:
                        try:
                            local_nrt = nrt.astimezone(scheduler.timezone)
                        except Exception:
                            local_nrt = nrt
                        _log.info("Job id=%s next_run_local=%s next_run_utc=%s", j.id, local_nrt.isoformat(), nrt.astimezone(timezone.utc).isoformat())
                    else:
                        _log.info("Job id=%s next_run_local=None next_run_utc=None", j.id)
            except Exception:
                # best-effort logging; don't fail startup for diagnostics
                pass
            # Expose the running scheduler via api.utils for other routers
            try:
                import src.api.utils as api_utils  # type: ignore
                api_utils._scheduler = scheduler
                api_utils._scheduler_lock = _scheduler_lock
            except Exception:
                pass
            _scheduler = scheduler
        except Exception:
            try:
                scheduler.shutdown(wait=False)
            except Exception:
                pass
            logging.getLogger("yt.internal_api").exception("Failed to initialize background scheduler")

def _reload_scheduler_jobs_internal() -> Dict[str, Any]:
    """
    Rebuild the background scheduler from current config + DB settings.
    Removes and re-registers mapped daily jobs (subscriptions/home/keywords).
    """
    global _scheduler
    with _scheduler_lock:
        sched = _scheduler
        if sched is None or not getattr(sched, "running", False):
            return {"ok": False, "error": "Scheduler not running"}

        # Rebuild config and apply overrides
        cfg = _load_config_dict()
        cfg = _apply_db_cron_overrides(cfg)
        cfg = _apply_global_interval_override(cfg)

        # Remove existing mapped jobs
        removed = 0
        for config_key, job_name in {
            "subscriptions_daily": "subscriptions",
            "home_recs_daily": "home",
            "ai_filtered": "ai_filtered",
            "keywords_daily": "keywords",
            "transcription_daily": "transcription",
            "article_generation_daily": "article_generation",
            "newsboard_daily": "newsboard",
            "logs_backup_daily": "logs_backup",
            "srt_backup_daily": "srt_backup",
            "new_to_you": "new_to_you",
            "suggestion_refresh": "suggestion_refresh",
        }.items():
            job_id = f"{job_name}:{config_key}"
            try:
                sched.remove_job(job_id)
                removed += 1
            except Exception:
                pass

        # Re-register jobs
        registered = 0
        jobs_cfg = cfg.get("jobs") or {}
        for key, expr in jobs_cfg.items():
            job = {
                # "subscriptions_daily": "subscriptions",  # managed via randomized wrapper
                # "home_recs_daily": "home",  # managed via randomized wrapper
                "keywords_daily": "keywords",
                "transcription_daily": "transcription",
                "article_generation_daily": "article_generation",
                # "newsboard_daily": "newsboard",  # disabled — high LLM cost ($5/run via topic_selection_newsboard)
                "logs_backup_daily": "logs_backup",
                "srt_backup_daily": "srt_backup",
                "suggestion_refresh": "suggestion_refresh",
                "chip_rotation_hourly": "chip_rotation",
            }.get(key)
            if not job:
                continue
            # Generic enable/disable gate: ENABLE_{KEY}_CRON (default=true)
            if not _is_cron_enabled(key):
                try:
                    logging.getLogger("yt.internal_api").info("Skipping schedule for %s (reload): disabled via env", key)
                except Exception:
                    pass
                continue
            cron = str(expr or "").strip().strip('"').strip("'")
            if not cron:
                continue
            try:
                trigger = CronTrigger.from_crontab(cron, timezone=sched.timezone)
                sched.add_job(
                    _execute_scheduled_job,
                    trigger=trigger,
                    args=[job, key],
                    id=f"{job}:{key}",
                    max_instances=1,
                    replace_existing=True,
                    misfire_grace_time=300,
                )
                registered += 1
            except Exception as exc:
                logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", cron, key, exc)

        # Special-case: AI-FILTERED daily wrapper at configured time to splay the actual run
        ai_expr = jobs_cfg.get("ai_filtered")
        ai_cron = str(ai_expr or "").strip().strip('"').strip("'")
        if ai_cron and _is_cron_enabled("ai_filtered"):
            try:
                ai_trigger = CronTrigger.from_crontab(ai_cron, timezone=sched.timezone)
                sched.add_job(
                    _ai_filtered_wrapper_job,
                    trigger=ai_trigger,
                    args=["ai_filtered"],
                    id="ai_filtered:ai_filtered",
                    max_instances=1,
                    replace_existing=True,
                    misfire_grace_time=300,
                )
                registered += 1
            except Exception as exc:
                logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", ai_cron, "ai_filtered", exc)


        # Special-case: HOME daily wrapper at configured time to splay the actual run
        home_expr = jobs_cfg.get("home_recs_daily")
        home_cron = str(home_expr or "").strip().strip('"').strip("'")
        if home_cron and _is_cron_enabled("home_recs_daily"):
            try:
                home_trigger = CronTrigger.from_crontab(home_cron, timezone=sched.timezone)
                sched.add_job(
                    _home_wrapper_job,
                    trigger=home_trigger,
                    args=["home_recs_daily"],
                    id="home:home_recs_daily",
                    max_instances=1,
                    replace_existing=True,
                    misfire_grace_time=300,
                )
                registered += 1
            except Exception as exc:
                logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", home_cron, "home_recs_daily", exc)

        # Special-case: SUBSCRIPTIONS wrapper at configured time to splay the actual run
        subs_expr = jobs_cfg.get("subscriptions_daily")
        subs_cron = str(subs_expr or "").strip().strip('"').strip("'")
        if subs_cron and _is_cron_enabled("subscriptions_daily"):
            try:
                subs_trigger = CronTrigger.from_crontab(subs_cron, timezone=sched.timezone)
                sched.add_job(
                    _subscriptions_wrapper_job,
                    trigger=subs_trigger,
                    args=["subscriptions_daily"],
                    id="subscriptions:subscriptions_daily",
                    max_instances=1,
                    replace_existing=True,
                    misfire_grace_time=300,
                )
                registered += 1
            except Exception as exc:
                logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", subs_cron, "subscriptions_daily", exc)

        # NEW_TO_YOU: runs twice daily at configured times (direct cron, no splay)
        new_to_you_expr = jobs_cfg.get("new_to_you")
        new_to_you_cron = str(new_to_you_expr or "").strip().strip('"').strip("'")
        if new_to_you_cron and _is_cron_enabled("new_to_you"):
            try:
                new_to_you_trigger = CronTrigger.from_crontab(new_to_you_cron, timezone=sched.timezone)
                sched.add_job(
                    _execute_scheduled_job,
                    trigger=new_to_you_trigger,
                    args=["new_to_you", "new_to_you"],
                    id="new_to_you:new_to_you",
                    max_instances=1,
                    replace_existing=True,
                    misfire_grace_time=300,
                )
                registered += 1
            except Exception as exc:
                logging.getLogger("yt.internal_api").error("Invalid cron '%s' for %s: %s", new_to_you_cron, "new_to_you", exc)

        return {
            "ok": True,
            "removed": removed,
            "registered": registered,
            "timezone": str(sched.timezone),
        }

@app.on_event("shutdown")
def _shutdown_background_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        sched = _scheduler
        _scheduler = None
    if not sched:
        return
    try:
        sched.shutdown(wait=False)
        logging.getLogger("yt.internal_api").info("Background scheduler stopped")
    except Exception:
        logging.getLogger("yt.internal_api").exception("Error stopping background scheduler")


@app.on_event("shutdown")
def _shutdown_db_pools() -> None:
    try:
        from src.db_pool import close_pool
        close_pool()
        logging.getLogger("yt.internal_api").info("DB connection pools closed")
    except Exception:
        logging.getLogger("yt.internal_api").exception("Error closing DB connection pools")

# Include all routers with auth dependency
app.include_router(auth_router)
# NOT PORTED YET: app.include_router(videos_router)
# NOT PORTED YET: app.include_router(collections_router)
# NOT PORTED YET: app.include_router(episodes_router)
# NOT PORTED YET: app.include_router(speakers_router)
app.include_router(metrics_router)
app.include_router(settings_router)
# NOT PORTED YET: app.include_router(channels_router)
# NOT PORTED YET: app.include_router(channel_suggestions_router)
# NOT PORTED YET: app.include_router(personas_router)
# NOT PORTED YET: app.include_router(topics_router)
app.include_router(jobs_router)
# NOT PORTED YET: app.include_router(users_router)  # Added users router
# NOT PORTED YET: app.include_router(config_router)
# NOT PORTED YET: app.include_router(keywords_router)
app.include_router(relevance_keywords_router)
app.include_router(candidate_keywords_router)
app.include_router(relevance_test_router)
app.include_router(prompts_router)
app.include_router(agent_io_logs_router)
# NOT PORTED YET: app.include_router(podcasts_router)
# NOT PORTED YET: app.include_router(admin_channels_router)
# NOT PORTED YET: app.include_router(admin_videos_router)
# NOT PORTED YET: app.include_router(admin_home_router)
# NOT PORTED YET: app.include_router(admin_pool_router)
# NOT PORTED YET: app.include_router(admin_keyword_tags_router)
# NOT PORTED YET: app.include_router(admin_query_suggestions_router)
# NOT PORTED YET: app.include_router(rapidapi_router)
# NOT PORTED YET: app.include_router(rapid_search_router)
# NOT PORTED YET: app.include_router(transcribe_router)
# NOT PORTED YET: app.include_router(keyword_analytics_router)
app.include_router(channel_history_router)
# NOT PORTED YET: app.include_router(newsboard_router)
app.include_router(admin_selection_router)
# NOT PORTED YET: app.include_router(ai_pis_router)
# NOT PORTED YET: app.include_router(ai_pis_test_router)
# NOT PORTED YET: app.include_router(ai_pis_chat_router)
app.include_router(llm_usage_router)
# NOT PORTED YET: app.include_router(x_research_router)
# NOT PORTED YET: app.include_router(x_reddit_router)
# NOT PORTED YET: app.include_router(x_twitter_router)
# NOT PORTED YET: app.include_router(user_app_router)
# NOT PORTED YET: app.include_router(user_tasks_router)
# NOT PORTED YET: app.include_router(user_feeds_router)
# NOT PORTED YET: app.include_router(user_suggestions_router)
# NOT PORTED YET: app.include_router(news_publisher_router)
app.include_router(user_system_topics_router)
# NOT PORTED YET: app.include_router(admin_system_topics_router)
# NOT PORTED YET: app.include_router(admin_categories_router)
# NOT PORTED YET: app.include_router(admin_monitors_router)
app.include_router(admin_articles_router)
# NOT PORTED YET: app.include_router(admin_speakers_router)
# NOT PORTED YET: app.include_router(admin_logs_router)
# NOT PORTED YET: app.include_router(admin_observability_router)
# NOT PORTED YET: app.include_router(article_engagement_router)
# NOT PORTED YET: app.include_router(notifications_router)
app.include_router(user_articles_router)
# NOT PORTED YET: app.include_router(article_chat_router)
# NOT PORTED YET: app.include_router(conversation_updates_router)
# NOT PORTED YET: app.include_router(auto_play_router)
# NOT PORTED YET: app.include_router(chip_collection_config_router)
# NOT PORTED YET: app.include_router(candidate_chips_router)
# NOT PORTED YET: app.include_router(chip_rotation_router)
app.include_router(multi_signal_router)

@app.get("/")
def root():
    """
    Root endpoint providing API information and available endpoints.
    """
    return {
        "service": "YTVideoCollection Internal API",
        "version": "1.0.0",
        "basePath": API_PREFIX,
        "endpoints": [
            f"{API_PREFIX}/healthz",
            # Auth endpoints
            f"{API_PREFIX}/auth/login",
            f"{API_PREFIX}/auth/guest",
            f"{API_PREFIX}/auth/me",
            f"{API_PREFIX}/auth/logout",
            f"{API_PREFIX}/auth/change-password",
            f"{API_PREFIX}/auth/tokens/{{tokenId}}/revoke",
            # User endpoints
            f"{API_PREFIX}/users/me",
            f"{API_PREFIX}/users/me/profile-pic",
            f"{API_PREFIX}/users/{{userId}}/profile-pic",
            # Video endpoints
            f"{API_PREFIX}/videos",
            f"{API_PREFIX}/videos/{{videoId}}",
            f"{API_PREFIX}/videos/{{videoId}}/retry",
            f"{API_PREFIX}/videos/{{videoId}}/status",
            f"{API_PREFIX}/videos/filters",
            # Topics endpoints
            f"{API_PREFIX}/topics",
            f"{API_PREFIX}/episodes/{{episodeId}}",
            # Job endpoints
            f"{API_PREFIX}/jobs/run",
            f"{API_PREFIX}/jobs/run-now",
            f"{API_PREFIX}/jobs/status",
            f"{API_PREFIX}/jobs/active",
            f"{API_PREFIX}/jobs/queue-depth",
            # Runs & Sessions
            f"{API_PREFIX}/runs",
            f"{API_PREFIX}/sessions",
            # Channel endpoints
            f"{API_PREFIX}/channels",
            f"{API_PREFIX}/channels/{{channelId}}",
            f"{API_PREFIX}/channels/{{channelId}}/videos",
            f"{API_PREFIX}/channels/upsert",
            f"{API_PREFIX}/channels/subscriptions/channels",
            # Channel suggestion admin endpoints
            f"{API_PREFIX}/channel-suggestions",
            f"{API_PREFIX}/channel-suggestions/status",
            f"{API_PREFIX}/channel-suggestions/subscribe",
            f"{API_PREFIX}/channel-suggestions/refresh",
            f"{API_PREFIX}/channel-suggestions/subscribe-and-refresh",
            # Job endpoints
            f"{API_PREFIX}/jobs/run",
            f"{API_PREFIX}/jobs/run-now",
            f"{API_PREFIX}/jobs/status",
            f"{API_PREFIX}/jobs/active",
            f"{API_PREFIX}/jobs/queue-depth",
            # Metrics endpoints
            f"{API_PREFIX}/metrics/videos/statuses",
            f"{API_PREFIX}/metrics/videos/funnel",
            f"{API_PREFIX}/metrics/videos/collected",
            f"{API_PREFIX}/metrics/videos/stage-transitions",
            f"{API_PREFIX}/metrics/videos/success-failure",
            f"{API_PREFIX}/metrics/pipeline/e2e-latency",
            # Error endpoints
            f"{API_PREFIX}/errors/top-types",
            # Other endpoints
            f"{API_PREFIX}/agent-io-logs",
            f"{API_PREFIX}/keywords",
            f"{API_PREFIX}/stats/overview",
            f"{API_PREFIX}/relevance/test",
            f"{API_PREFIX}/config",
            # Persona endpoints
            f"{API_PREFIX}/personas",
            f"{API_PREFIX}/personas/{{personaId}}",
        ],
        "auth": {"requireAuth": not AUTH_DISABLED},
    }

@app.get(f"{API_PREFIX}/healthz")
def healthz():
    """Liveness + lightweight readiness. Does not require auth.

    Returns booleans only — load balancers can route on `ok`, but no internal
    pool numbers are exposed here. For detailed pool stats use
    GET /api/v1/admin/pool/health (admin token or X-Ops-Key required).
    """
    db_ok = False
    pool_ok = False
    try:
        from src.db_pool import _get_pool  # type: ignore
        pool = _get_pool()
        try:
            stats = pool.get_stats() or {}
            avail = int(stats.get("pool_available") or 0)
            waiting = int(stats.get("requests_waiting") or 0)
            pool_ok = avail > 0 and waiting == 0
        except Exception:
            pool_ok = False
        # Cheapest possible DB liveness ping — borrows a conn for <10ms.
        with pool.connection() as _conn:
            with _conn.cursor() as _cur:
                _cur.execute("SELECT 1")
                _cur.fetchone()
        db_ok = True
    except Exception as exc:
        logging.getLogger("yt.internal_api").debug("healthz pool/db check failed: %r", exc)
    return {
        "ok": db_ok and pool_ok,
        "db_ok": db_ok,
        "pool_ok": pool_ok,
        "time": datetime.now(timezone.utc).isoformat(),
    }

__all__ = ['app']
