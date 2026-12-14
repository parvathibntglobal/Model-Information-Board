from __future__ import annotations

import json
import logging
import os
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import parse_qs, urlparse
import asyncio
import threading


from dotenv import load_dotenv
from playwright.sync_api import BrowserContext, Page, Playwright, TimeoutError as PlaywrightTimeoutError, sync_playwright
from yaml import safe_load
from src.browser_lock import browser_profile_lock
# PORT FIX (LANE RULE, 2026-12-14): a block page switches YouTube off (shared_browser).
from src.shared_browser import check_page
from src.credentials_guard import maybe_reset_profile
from src.settings_provider import get_setting_value
from src.services.rapidapi_client import RapidAPIClient

try:
    from src.authentication_recovery import recover_authentication
    from src.agents.ai_video_discovery_agent import (
        AIVideoDiscoveryAgent,
        HomeVideoCandidate,
        SelectedHomeVideo,
    )
    from src.exceptions import AuthenticationRequiredError
    from src.storage import PostgresStorage
    from src.telemetry import build_client_from_config, IngestionSource, IngestionStatus, RunTracker
    # PORT NOTE: `from src.channel_actions import scrape_channel_details` removed
    # (here and below). Its only use in this file is commented out (the team
    # disabled Playwright channel scraping; _schedule_channel_scrape uses
    # RapidAPI), and channel_actions is not ported: it calls the person-imitating
    # anti_detection methods this lane removed (no automation-hiding code,
    # decided 2026-12-09).
except ModuleNotFoundError:
    from authentication_recovery import recover_authentication
    from agents.ai_video_discovery_agent import (  # type: ignore[assignment]
        AIVideoDiscoveryAgent,
        HomeVideoCandidate,
        SelectedHomeVideo,
    )
    from exceptions import AuthenticationRequiredError
    from storage import PostgresStorage  # type: ignore[assignment]
    from telemetry import build_client_from_config, IngestionSource, IngestionStatus, RunTracker

ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.+?))?\}")


# Title sanitation: YouTube's new yt-lockup-view-model DOM (rolled out ~2026-04-25)
# leaks duration overlays / "LIVE" / "Watch" badges and aria-label duration suffixes
# into title slots that worked before. These guard against persisting garbage titles.
_DURATION_LIKE_RE = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")
_DURATION_SUFFIX_RE = re.compile(
    r"\s+\d+\s+(?:hours?|minutes?|seconds?)"
    r"(?:\s*,\s*\d+\s+(?:hours?|minutes?|seconds?))*\s*$",
    re.IGNORECASE,
)
_BAD_TITLE_TOKENS = {"LIVE", "WATCH", "PLAY", "MIX", "PREMIERING NOW", "UPCOMING"}


def _is_bad_title(text: Optional[str]) -> bool:
    if not text:
        return True
    t = text.strip()
    if not t:
        return True
    if t.upper() in _BAD_TITLE_TOKENS:
        return True
    if _DURATION_LIKE_RE.match(t):
        return True
    return False


def _strip_duration_suffix(text: Optional[str]) -> str:
    if not text:
        return ""
    return _DURATION_SUFFIX_RE.sub("", text).strip()


# ---------------------------
# Daily JSONL + S3 helpers for HOME recommendations and enrichment audit
# ---------------------------

# Once-per-process S3 upload guards
_HR_S3_ATTEMPTED = False  # home recommendations structured log
_HEA_S3_ATTEMPTED = False  # home enrichment audit log
_HRS_S3_ATTEMPTED = False  # home recommendations daily snapshot


def _truthy_env(name: str, default: str = "false") -> bool:
    try:
        return (os.getenv(name, default) or default).strip().lower() in {"1", "true", "yes", "on"}
    except Exception:
        return False


# ----- HOME recommendations JSONL -----
def _home_recs_daily_jsonl_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("HOME_RECOMMENDATIONS_LOG_DIR") or "logs/home_recommendations").strip() or "logs/home_recommendations"
    try:
        Path(base_dir).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return str(Path(base_dir) / f"{day}.jsonl")


def _maybe_upload_previous_home_recs_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_HOME_RECOMMENDATIONS_LOGS_PREFIX", "logs/home_recommendations") or "logs/home_recommendations").strip("/")
    local_dir = os.getenv("HOME_RECOMMENDATIONS_LOG_DIR", "logs/home_recommendations")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = str(Path(local_dir) / f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if _truthy_env("S3_SET_PUBLIC_READ"):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if _truthy_env("DELETE_LOCAL_HOME_RECOMMENDATIONS_LOGS"):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        # Best effort; do not raise
        pass


def _home_recs_jsonl_log(obj: Dict[str, Any]) -> None:
    global _HR_S3_ATTEMPTED
    if not _HR_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_home_recs_to_s3()
        except Exception:
            pass
        _HR_S3_ATTEMPTED = True
    path = _home_recs_daily_jsonl_path()
    try:
        Path(Path(path).parent).mkdir(parents=True, exist_ok=True)
    except Exception:
        path = Path(path).name
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ----- HOME enrichment audit JSONL -----
def _home_enrichment_audit_daily_jsonl_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("HOME_ENRICHMENT_AUDIT_LOG_DIR") or "logs/home_enrichment_audit").strip() or "logs/home_enrichment_audit"
    try:
        Path(base_dir).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return str(Path(base_dir) / f"{day}.jsonl")


def _maybe_upload_previous_home_enrichment_audit_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_HOME_ENRICHMENT_AUDIT_LOGS_PREFIX", "logs/home_enrichment_audit") or "logs/home_enrichment_audit").strip("/")
    local_dir = os.getenv("HOME_ENRICHMENT_AUDIT_LOG_DIR", "logs/home_enrichment_audit")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = str(Path(local_dir) / f"{yday}.jsonl")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.jsonl"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if _truthy_env("S3_SET_PUBLIC_READ"):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if _truthy_env("DELETE_LOCAL_HOME_ENRICHMENT_AUDIT_LOGS"):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        pass


def _home_enrichment_audit_log(obj: Dict[str, Any]) -> None:
    global _HEA_S3_ATTEMPTED
    if not _HEA_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_home_enrichment_audit_to_s3()
        except Exception:
            pass
        _HEA_S3_ATTEMPTED = True
    path = _home_enrichment_audit_daily_jsonl_path()
    try:
        Path(Path(path).parent).mkdir(parents=True, exist_ok=True)
    except Exception:
        path = Path(path).name
    try:
        rec = obj if isinstance(obj, dict) else {"data": obj}
        if "ts" not in rec:
            rec = {"ts": datetime.now(timezone.utc).isoformat(), **rec}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ----- HOME snapshot daily JSON (+ optional S3) -----
def _home_snapshot_daily_json_path() -> str:
    day = date.today().isoformat()
    base_dir = (os.getenv("HOME_RECOMMENDATIONS_SNAPSHOT_DIR") or "logs/home_recommendations_snapshot").strip() or "logs/home_recommendations_snapshot"
    try:
        Path(base_dir).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return str(Path(base_dir) / f"{day}.json")


def _maybe_upload_previous_home_snapshot_to_s3() -> None:
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_HOME_RECOMMENDATIONS_SNAPSHOT_PREFIX", "logs/home_recommendations_snapshot") or "logs/home_recommendations_snapshot").strip("/")
    local_dir = os.getenv("HOME_RECOMMENDATIONS_SNAPSHOT_DIR", "logs/home_recommendations_snapshot")
    yday = (date.today() - timedelta(days=1)).isoformat()
    local_path = str(Path(local_dir) / f"{yday}.json")
    if not os.path.isfile(local_path):
        return
    s3_key = f"{prefix}/{yday}.json"
    try:
        import boto3  # type: ignore
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        extra: Dict[str, Any] = {"ContentType": "application/json"}
        if _truthy_env("S3_SET_PUBLIC_READ"):
            extra["ACL"] = "public-read"
        with open(local_path, "rb") as fh:
            s3.put_object(Bucket=bucket, Key=s3_key, Body=fh, **extra)
        if _truthy_env("DELETE_LOCAL_HOME_RECOMMENDATIONS_SNAPSHOT"):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        pass

def _expand_env_placeholders(raw: str) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        default = match.group(2)
        value = os.getenv(key)
        if value is None:
            return "" if default is None else default
        return value

    return ENV_VAR_PATTERN.sub(replace, raw)


@dataclass
class HomeRecommendation:
    """Normalized representation of a video discovered on the YouTube home feed."""
    video_id: Optional[str]
    title: str
    watch_url: str
    channel_name: Optional[str] = None
    channel_url: Optional[str] = None
    badges: List[str] = field(default_factory=list)
    view_count_text: Optional[str] = None
    published_time_text: Optional[str] = None
    description_snippet: Optional[str] = None
    thumbnail_url: Optional[str] = None
    duration_text: Optional[str] = None
    skip_reason: Optional[str] = None
    raw_payload: Dict[str, Any] = field(default_factory=dict)
    skip_reason: Optional[str] = None

    # Selection metadata populated by intelligent agent
    selected_status: bool = False
    ai_relevance_score: Optional[float] = None
    trend_probability: Optional[float] = None
    channel_follow_status: Optional[bool] = None
    follow_recommendation_score: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "video_id": self.video_id,
            "title": self.title,
            "watch_url": self.watch_url,
            "channel_name": self.channel_name,
            "channel_url": self.channel_url,
            "badges": list(self.badges),
            "view_count_text": self.view_count_text,
            "published_time_text": self.published_time_text,
            "description_snippet": self.description_snippet,
            "skip_reason": self.skip_reason,
            "thumbnail_url": self.thumbnail_url,
            "duration_text": self.duration_text,
            "raw_payload": dict(self.raw_payload),
            "skip_reason": self.skip_reason,
            "selected_status": self.selected_status,
            "ai_relevance_score": self.ai_relevance_score,
            "trend_probability": self.trend_probability,
            "channel_follow_status": self.channel_follow_status,
            "follow_recommendation_score": self.follow_recommendation_score,
            "metadata": dict(self.metadata),
        }


class HomeRecommendationsCollector:
    """Scrape the authenticated YouTube home feed to capture recommended videos."""

    HOME_URL = "https://www.youtube.com/"

    # Classification knobs used by persistence and downstream APIs
    # Subclasses (e.g., AI‑Filtered Discovery) can override these to split metrics and status sections.
    FEED_TYPE = "HOME"
    SURFACE = "HOME"

    def __init__(
        self,
        config_path: Path | str = "config/config.yml",
        env_file: Optional[Path | str] = ".env",
        persistent_context_dir: Optional[Path | str] = None,
        headless: Optional[bool] = None,
    ) -> None:
        self.env_file = Path(env_file).expanduser().resolve() if env_file else None
        if self.env_file:
            load_dotenv(dotenv_path=self.env_file)

        self.root_path = Path.cwd()
        self.config_path = Path(config_path).expanduser().resolve()
        if not self.config_path.exists():
            raise FileNotFoundError(f"Config file not found at {self.config_path}")

        self.config = self._load_config(self.config_path)
        playwright_cfg = self.config.get("playwright", {}) or {}
        recs_cfg = self.config.get("home_recommendations", {}) or {}

        # Use DB settings with fallback to config/env
        # Note: For HOME we enforce scroll-based collection; default 50 scrolls (tunable via settings/env).
        self.max_cards = int(get_setting_value("HOME_RECS_MAX_CARDS", recs_cfg.get("max_cards", 200)))
        self.scroll_steps = int(get_setting_value("HOME_RECS_SCROLL_STEPS", recs_cfg.get("scroll_steps", 50)))
        self.scroll_delay_ms = int(recs_cfg.get("scroll_delay_ms", 1_500))
        self.initial_wait_ms = int(recs_cfg.get("initial_wait_ms", 4_000))
        self.humanize_min_ms = int(get_setting_value("HOME_RECS_HUMANIZE_MIN_MS", recs_cfg.get("humanize_delay_min_ms", 350)))
        self.humanize_max_ms = int(get_setting_value("HOME_RECS_HUMANIZE_MAX_MS", recs_cfg.get("humanize_delay_max_ms", 1_250)))
        if self.humanize_max_ms < self.humanize_min_ms:
            self.humanize_max_ms = self.humanize_min_ms

        log_path_value = recs_cfg.get("log_path", "logs/home_recommendations.log")
        self.log_path = self._resolve_path(log_path_value)
        # Daily log directory for dated files (replaces flat .log append)
        self._daily_log_dir = self.log_path.parent / "home_recommendations"
        try:
            self._daily_log_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        snapshot_value = recs_cfg.get("snapshot_path", "logs/home_recommendations_snapshot.json")
        self.snapshot_path = self._resolve_path(snapshot_value)

        # Full-page screenshot configuration (for end-of-scroll capture)
        screenshot_enabled_value = recs_cfg.get("screenshot_enabled", True)
        self.screenshot_enabled = self._as_bool(screenshot_enabled_value, True)
        screenshot_dir_value = recs_cfg.get("screenshot_dir", "logs/screenshots")
        self.screenshot_dir = self._resolve_path(screenshot_dir_value)
 
        self.playwright_locale = str(playwright_cfg.get("locale", "en-IN"))
        viewport_cfg = playwright_cfg.get("viewport", {}) or {}
        self.viewport_width = int(viewport_cfg.get("width", 1280))
        self.viewport_height = int(viewport_cfg.get("height", 720))
        self.navigation_timeout_ms = int(playwright_cfg.get("navigation_timeout_ms", 45_000))
        self.timezone_id = str(self.config.get("timezone", "Asia/Kolkata"))

        persistent_dir_value = persistent_context_dir or playwright_cfg.get("persistent_context_dir", "data/yt_profile")
        self.persistent_context_dir = self._resolve_path(persistent_dir_value)

        if headless is None:
            self.headless = self._as_bool(playwright_cfg.get("headless", True))
        else:
            self.headless = headless

        self.random = random.Random()

        storage_cfg = self.config.get("storage", {}) or {}
        self.postgres_url = os.getenv("POSTGRES_URL") or storage_cfg.get("postgres_url")

        agent_cfg = self.config.get("ai_video_agent", {}) or {}
        self.selection_threshold = float(agent_cfg.get("selection_threshold", 0.55))
        self.min_ai_threshold = float(agent_cfg.get("min_ai_threshold", 0.4))

        # T3-14 / E1: config-file keywords deprecated; AIVideoDiscoveryAgent now loads from DB.
        # self.keywords kept as [] for debug logging; agent uses None to trigger DB load.
        self.keywords: List[str] = []
        self.logger = logging.getLogger("yt.home_recommendations")
        self._agent: Optional[AIVideoDiscoveryAgent] = None
        self._last_home_run_marker: Optional[str] = None
        # Captured list of visible chip labels on Home chip bar for this run
        self._chip_inventory: List[str] = []
        # Channels whose videos are NEW in this run; to be scraped after Playwright context closes
        self._pending_channels_to_scrape: List[str] = []
        self._home_run_mapping_buffer: List[Dict[str, Any]] = []
        # Run-level analytics helpers (filled during persistence)
        self._last_existing_count: int = 0
        # Video IDs that were NEW to the system at the time of this run (computed in _persist_recommendations)
        self._last_new_video_ids: Set[str] = set()
        # Video IDs auto-selected by trust policy in this run
        self._auto_trusted_video_ids: Set[str] = set()
        # Video IDs auto-rejected by trust policy in this run
        self._auto_rejected_video_ids: Set[str] = set()
        self.logger.debug(
            "Initialized HomeRecommendationsCollector with selection_threshold=%.2f min_ai_threshold=%.2f (keywords from DB)",
            self.selection_threshold,
            self.min_ai_threshold,
        )

    def collect(self) -> Sequence[HomeRecommendation]:
        """Collect home recommendations and persist them to a snapshot + log with telemetry."""
        self._ensure_context_ready()
        self._last_home_run_marker = None
        # Reset per-run NEW-video tracker
        self._last_new_video_ids = set()
        # PORT FIX (team defect #18): videos already in the DB before this run touched it; read
        # before RapidAPI enrichment, which inserts every missing row. None = not read (old behaviour).
        self._pre_run_existing_video_ids = None

        # Structured JSONL: run start
        try:
            _home_recs_jsonl_log({
                "event": "home.run.start",
                "surface": str(self.SURFACE),
                "feedType": str(self.FEED_TYPE),
                "maxCards": int(self.max_cards),
                "scrollSteps": int(self.scroll_steps),
                "headless": bool(self.headless),
            })
        except Exception:
            pass


        # Initialize telemetry
        client = build_client_from_config(self.config_path)
        # Determine ingestion_runs.source token based on SURFACE/FEED_TYPE
        try:
            surface_upper = str(self.SURFACE).upper()
        except Exception:
            surface_upper = "HOME"
        if surface_upper == "AI_FILTERED":
            source_token = IngestionSource.AI_FILTERED
        elif surface_upper == "NEW_TO_YOU":
            source_token = IngestionSource.NEW_TO_YOU
        else:
            source_token = IngestionSource.HOME
        tracker = RunTracker(client=client, source=source_token)
        status = IngestionStatus.SUCCESS

        recommendations: List[HomeRecommendation] = []
        try:
            # max_wait_seconds=1800: cron runs every 4h — skip this run rather than
            # pile up behind a stuck holder. See browser_lock docstring.
            with browser_profile_lock(job_name="home_recommendations_collector", max_wait_seconds=1800), sync_playwright() as playwright:
                context: Optional[BrowserContext] = None
                try:
                    context = self._launch_authenticated_context(playwright)
                    page = context.new_page()
                    page.set_default_navigation_timeout(self.navigation_timeout_ms)
                    try:
                        # Ensure we are logged in; if not, bootstrap auth and retry once inline
                        try:
                            self._ensure_logged_in(page)
                        except AuthenticationRequiredError as auth_exc_first:
                            self.logger.warning("Login check failed; attempting auth bootstrap and retry. reason=%s", auth_exc_first)
                            # Close our Chromium context BEFORE spawning the login
                            # subprocess — otherwise both processes fight over the
                            # same persistent profile dir (Chromium SingletonLock)
                            # and the profile can get wedged.
                            try:
                                if not page.is_closed():
                                    page.close()
                            except Exception:
                                pass
                            try:
                                context.close()
                            except Exception:
                                pass
                            context = None  # type: ignore[assignment]
                            # Attempt login bootstrap
                            try:
                                recover_authentication(
                                    reason=str(auth_exc_first),
                                    persistent_context_dir=self.persistent_context_dir,
                                    headless=self.headless,
                                    env_file=self.env_file,
                                )
                            except Exception as bootstrap_exc:
                                self.logger.exception("Auth bootstrap failed: %s", bootstrap_exc)
                                raise auth_exc_first
                            # Fresh context and page after bootstrap
                            context = self._launch_authenticated_context(playwright)
                            page = context.new_page()
                            page.set_default_navigation_timeout(self.navigation_timeout_ms)
                            # Final assert
                            self._ensure_logged_in(page)
                        # Proceed with collection after successful login
                        recommendations = self._collect_home_feed(page)
                        # PORT FIX (team defect #18): enrichment below inserts a row for every video
                        # it does not find, so _persist_recommendations, which decides NEW as "not
                        # in the DB", found none (counters new 0, no new-channel scrape, no
                        # auto_select_new stamp). Read which videos existed BEFORE enrichment.
                        if self.postgres_url:
                            try:
                                _pre_ids = tuple(sorted({(r.video_id or "").strip() for r in recommendations} - {""}))
                                self._pre_run_existing_video_ids = (
                                    set(PostgresStorage(self.postgres_url).get_existing_video_ids(_pre_ids)) if _pre_ids else set()
                                )
                            except Exception as pre_exc:
                                self._pre_run_existing_video_ids = None
                                self.logger.warning("Could not read existing video ids before enrichment: %s", pre_exc)
                        # Enrich with RapidAPI metadata prior to selection for LLM context
                        try:
                            self._enrich_with_rapidapi_metadata(recommendations)
                        except Exception as enrich_exc:
                            self.logger.warning("RapidAPI enrichment failed: %s", enrich_exc)
                        # Apply trust policy: auto-select trusted channels and skip LLM for them
                        try:
                            self._apply_trust_policy(recommendations)
                        except Exception:
                            self.logger.exception("Failed to apply trust policy; continuing without auto-select.")
                        selected_items: List[SelectedHomeVideo] = []
                        try:
                            selected_items = self._evaluate_recommendations(recommendations)


                        except Exception as agent_exc:
                            self.logger.exception("Failed to evaluate home recommendations: %s", agent_exc)
                        tracker.inc("found", len(recommendations))
                        # Defer 'new' and selection/ai_filtered metrics until after persistence when we know true NEW video IDs.
                        # Metrics for AI_FILTERED/HOME will be computed post-persistence.
                        try:
                            persisted = self._persist_recommendations(recommendations)
                            if persisted:
                                tracker.inc("persisted", persisted)
                                self.logger.info("Persisted %d home recommendations into storage.", persisted)
                            # Auto-select-new path: bulk-stamp NEW videos with the chip's surface
                            # status/tag. Triggered by either (a) the chip's auto_select_new flag
                            # in chip_collection_config, or (b) the legacy SURFACE=='AI_FILTERED'
                            # check for hardcoded collectors.
                            if self.postgres_url and self._last_home_run_marker:
                                _auto_select_new = bool(getattr(self, "auto_select_new", False)) or str(self.SURFACE).upper() == "AI_FILTERED"
                                if _auto_select_new:
                                    storage_local = PostgresStorage(self.postgres_url)
                                    try:
                                        new_ids = sorted([vid for vid in getattr(self, "_last_new_video_ids", set()) if vid])
                                        # Tag persisted with each NEW video. Falls back to legacy AI_FILTERED_FEED
                                        # so the hardcoded AI collector (no video_tag attr) keeps its old tag.
                                        _tag = str(getattr(self, "video_tag", "") or "").strip() or "AI_FILTERED_FEED"
                                        _surface_label = str(self.SURFACE or "").strip() or "AI_FILTERED"
                                        _reason = f"Auto-selected from {_surface_label} chip ({getattr(self, 'chip_label', _surface_label)})"
                                        if new_ids:
                                            try:
                                                # status enum supports 'AI_FILTERED' — used as a generic "auto-selected without LLM" marker.
                                                storage_local.update_video_statuses([(vid, "AI_FILTERED", None) for vid in new_ids])
                                            except Exception:
                                                # If status enum or column is unavailable, continue gracefully
                                                pass
                                            try:
                                                storage_local.set_videos_reason(new_ids, _reason)
                                            except Exception:
                                                # Reason column may not exist; safe to ignore
                                                pass
                                            try:
                                                storage_local.add_video_tags(new_ids, [_tag])
                                            except Exception:
                                                # Tags column may not exist; ignore
                                                pass
                                            try:
                                                self.logger.info(
                                                    "auto_select_new (%s): status=AI_FILTERED, tag=%s applied to %d NEW videos.",
                                                    _surface_label, _tag, len(new_ids),
                                                )
                                            except Exception:
                                                pass
                                        # LLM path intentionally disabled when auto_select_new is on.
                                    finally:
                                        storage_local.close()
                                else:
                                    try:
                                        self.logger.info("Deferring LLM selection until home_run_items are inserted for run %s.", self._last_home_run_marker)
                                    except Exception:
                                        pass

                                # Background audio prefetch for ALL surfaces' NEW videos (best-effort, no LLM step)
                                try:
                                    from src.services import audio_prefetch  # type: ignore
                                    _prefetch_ids = sorted([vid for vid in getattr(self, "_last_new_video_ids", set()) if vid])
                                    if _prefetch_ids:
                                        # Build watch URL and RapidAPI metadata lookups from in-memory recommendations
                                        watch_by_id: Dict[str, str] = {}
                                        metadata_by_id: Dict[str, Any] = {}
                                        try:
                                            for rec in (recommendations or []):
                                                try:
                                                    vid = (rec.video_id or "").strip()
                                                except Exception:
                                                    vid = ""
                                                if not vid:
                                                    continue
                                                try:
                                                    wu = (rec.watch_url or f"https://www.youtube.com/watch?v={vid}").strip()
                                                except Exception:
                                                    wu = f"https://www.youtube.com/watch?v={vid}"
                                                watch_by_id[vid] = wu
                                                try:
                                                    _rapi = (rec.raw_payload or {}).get("rapidapi")
                                                    if _rapi:
                                                        metadata_by_id[vid] = _rapi
                                                except Exception:
                                                    pass
                                        except Exception:
                                            watch_by_id = {vid: f"https://www.youtube.com/watch?v={vid}" for vid in _prefetch_ids}

                                        for vid in _prefetch_ids:
                                            try:
                                                audio_prefetch.enqueue(vid, watch_by_id.get(vid), metadata_by_id.get(vid))
                                            except Exception:
                                                continue
                                        # Optional best‑effort join to let daemon workers finish
                                        try:
                                            _wait_s = float(os.getenv("PREFETCH_WAIT_SECONDS", "0") or 0)
                                        except Exception:
                                            _wait_s = 0.0
                                        if _wait_s > 0:
                                            try:
                                                audio_prefetch.wait_for_idle(_wait_s)
                                            except Exception:
                                                pass
                                except Exception:
                                    # Prefetch is best‑effort; never block the pipeline
                                    pass
                        except Exception as storage_exc:
                            self.logger.exception("Failed to persist home recommendations: %s", storage_exc)
                        # Metrics recomputation based on persisted NEW IDs and trust policy (post-persistence for accuracy)
                        try:
                            new_ids = sorted([vid for vid in getattr(self, "_last_new_video_ids", set()) if vid])
                            # Always record true NEW count derived from DB existence check
                            tracker.inc("new", len(new_ids))
                            surface_upper = str(getattr(self, "SURFACE", "HOME")).upper()
                            if surface_upper == "AI_FILTERED":
                                # For AI_FILTERED, split NEW into trusted-selected, untrusted-rejected, and ai_only AI_FILTERED
                                trusted_set = set(getattr(self, "_auto_trusted_video_ids", set()) or set())
                                rejected_set = set(getattr(self, "_auto_rejected_video_ids", set()) or set())
                                trusted_new = [vid for vid in new_ids if vid in trusted_set]
                                rejected_new = [vid for vid in new_ids if vid in rejected_set]
                                ai_only = [vid for vid in new_ids if (vid not in trusted_set and vid not in rejected_set)]
                                if trusted_new:
                                    tracker.inc("selected", len(trusted_new))
                                if rejected_new:
                                    tracker.inc("skipped", len(rejected_new))
                                if ai_only:
                                    tracker.inc("ai_filtered", len(ai_only))
                            else:
                                # For HOME/NEW_TO_YOU, preserve heuristic selected/skipped metrics from pre-persist evaluation
                                tracker.inc("selected", len(selected_items))
                                tracker.inc("skipped", max(0, len(recommendations) - len(selected_items)))
                        except Exception:
                            # Best-effort metrics; never break the run
                            pass
                        # Record how many collected videos already existed system-wide
                        try:
                            ex_count = int(getattr(self, "_last_existing_count", 0) or 0)
                            if ex_count:
                                tracker.inc("existing", ex_count)
                        except Exception:
                            pass
                        self.logger.info(
                            "Home recommendations collected total=%d selected=%d",
                            len(recommendations),
                            len(selected_items),
                        )
                    finally:
                        if not page.is_closed():
                            page.close()
                finally:
                    if context is not None:
                        context.close()
            # After closing Playwright context, schedule channel scraping for channels of NEW videos only
            try:
                self._schedule_channel_scrape()
            except Exception:
                self.logger.exception("Failed to schedule post-run channel scraping")
        except Exception as exc:
            status = IngestionStatus.FAILED
            tracker.set_error(str(exc))
        finally:
            tracker.finish(status)
            # After run finishes, persist buffered home_run_items with the ingestion_runs.id
            try:
                if self.postgres_url and getattr(self, "_home_run_mapping_buffer", None):
                    storage_local = PostgresStorage(self.postgres_url)
                    try:
                        conn = storage_local._ensure_conn()
                        run_id_val: Optional[str] = None
                        with conn.cursor() as cur:
                            cur.execute(
                                "SELECT id FROM ingestion_runs WHERE source = %s AND started_at = %s LIMIT 1",
                                (source_token, tracker.started_at),
                            )
                            row = cur.fetchone()
                            if row:
                                run_id_val = str(row["id"] if isinstance(row, dict) else row[0])
                        if run_id_val:
                            items = [
                                {**it, "run_id": run_id_val}
                                for it in self._home_run_mapping_buffer
                                if it.get("yt_video_id")
                            ]
                            if items:
                                try:
                                    self.logger.info(
                                        "home_run_items.insert final requesting=%d run_id=%s",
                                        len(items),
                                        run_id_val,
                                    )
                                except Exception:
                                    pass
                                storage_local.insert_home_run_items(items)
                        else:
                            self.logger.warning(
                                "home_run_items.insert skipped: could not resolve ingestion_runs.id for source=HOME"
                            )
                    finally:
                        storage_local.close()
                    self._home_run_mapping_buffer = []
            except Exception:
                self.logger.exception("Failed to insert buffered home_run_items mapping rows (final).")

        # Post-run: after home_run_items are inserted, trigger LLM selection so only new-to-system items are sent.
        # Skipped when this chip uses the auto_select_new bulk-stamp flow (or legacy SURFACE=='AI_FILTERED').
        try:
            if self.postgres_url and self._last_home_run_marker:
                _auto_select_new = bool(getattr(self, "auto_select_new", False)) or str(self.SURFACE).upper() == "AI_FILTERED"
                if not _auto_select_new:
                    try:
                        from src.agents.home_recommendation_selection_agent import run_home_selection_agent
                        run_home_selection_agent(run_started_at=self._last_home_run_marker)
                    except Exception as llm_exc:
                        self.logger.exception("Home LLM selection agent failed (post-run): %s", llm_exc)
        except Exception:
            # Best-effort; do not block snapshot/logging
            pass

        self._write_snapshot(recommendations)
        self._append_log(recommendations)
        # Structured JSONL: run end
        try:
            _home_recs_jsonl_log({
                "event": "home.run.end",
                "surface": str(self.SURFACE),
                "feedType": str(self.FEED_TYPE),
                "count": len(recommendations),
                "selected": sum(1 for r in recommendations if getattr(r, "selected_status", False)),
            })
        except Exception:
            pass
        # Insert distinct chip labels into catalog table (insert-only, case-insensitive)
        try:
            if self.postgres_url and getattr(self, "_chip_inventory", None):
                storage_local = PostgresStorage(self.postgres_url)
                try:
                    uniq: List[str] = []
                    seen_ci: Set[str] = set()
                    for ch in (self._chip_inventory or []):
                        try:
                            t = " ".join(str(ch).split()).strip()
                        except Exception:
                            t = None
                        if not t:
                            continue
                        k = t.lower()
                        if k in seen_ci:
                            continue
                        seen_ci.add(k)
                        uniq.append(t)
                    if uniq:
                        storage_local.add_home_feed_chips(uniq)
                finally:
                    try:
                        storage_local.close()
                    except Exception:
                        pass
        except Exception:
            pass
        return recommendations

    def _collect_home_feed(self, page: Page) -> List[HomeRecommendation]:
        # Navigate and prepare
        resp = page.goto(self.HOME_URL, wait_until="domcontentloaded")
        check_page(page, "home feed", resp)  # PORT FIX: a block page switches YouTube off
        self._dismiss_consent(page)
        page.wait_for_timeout(self.initial_wait_ms)
        # Capture chip labels visible on the Home chip bar for this run (best-effort)
        try:
            chips = self._read_chip_labels(page)
            if chips:
                self._chip_inventory = chips
        except Exception:
            pass
        card_selector = "ytd-rich-item-renderer, ytd-rich-grid-media, ytd-video-renderer, yt-lockup-view-model"
        cards = page.query_selector_all(card_selector)
        # If primary selectors find nothing, probe the DOM for any element containing a /watch link
        if not cards:
            self.logger.warning("Primary card selectors matched 0 elements — probing DOM for video cards")
            try:
                dom_tags = page.evaluate("""() => {
                    const tags = new Set();
                    document.querySelectorAll('a[href*="/watch"]').forEach(a => {
                        let el = a.closest('[class]');
                        for (let i = 0; i < 5 && el; i++) {
                            tags.add(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className ? '.' + String(el.className).split(' ')[0] : ''));
                            el = el.parentElement;
                        }
                    });
                    return [...tags].slice(0, 30);
                }""")
                self.logger.warning("DOM tags near /watch links: %s", dom_tags)
            except Exception:
                pass
            # Fallback: any element whose direct child contains a /watch? link
            try:
                fallback_cards = page.query_selector_all("a[href*='/watch?v=']")
                if fallback_cards:
                    # Walk up to the nearest meaningful container per card
                    parent_cards = page.evaluate("""() => {
                        const links = document.querySelectorAll('a[href*="/watch?v="]');
                        const containers = new Set();
                        for (const a of links) {
                            // Walk up to find a rich-item or lockup container
                            let el = a;
                            for (let i = 0; i < 8 && el.parentElement; i++) {
                                el = el.parentElement;
                                const tag = el.tagName.toLowerCase();
                                if (tag.includes('rich-item') || tag.includes('lockup') || tag.includes('renderer')) {
                                    containers.add(tag);
                                    break;
                                }
                            }
                        }
                        return [...containers];
                    }""")
                    if parent_cards:
                        self.logger.warning("Detected card container tags: %s — using as fallback selector", parent_cards)
                        card_selector = ", ".join(parent_cards)
                        cards = page.query_selector_all(card_selector)
            except Exception as fb_exc:
                self.logger.warning("Fallback card detection failed: %s", fb_exc)
        self.logger.info("Initial load: found %d cards on YouTube home feed (selector: %s)", len(cards), card_selector)

        collected: List[HomeRecommendation] = []
        seen: set[str] = set()
        scrolls = 0

        # Attempt up to scroll_steps scrolls; stop early only if end-of-feed (no page growth)
        while True:
            cards = page.query_selector_all(card_selector)
            for card in cards:
                recommendation = self._extract_recommendation(card)

                if not recommendation:
                    snippet = ""
                    try:
                        snippet = card.inner_html()[:200]
                    except Exception:
                        snippet = "<failed to get html>"
                    self.logger.debug("Card skipped during extraction, html snippet: %s", snippet)
                    continue

                key = recommendation.video_id or recommendation.watch_url
                if key in seen:
                    continue

                seen.add(key)
                collected.append(recommendation)

            if scrolls >= self.scroll_steps:
                break

            if not self._scroll_once(page):
                break

            scrolls += 1
            self._humanized_delay(page)

        self.logger.debug("Collected %d recommendations after %d scrolls", len(collected), scrolls)
        # Save a full-page screenshot after finishing all scrolls (if enabled)
        try:
            self._save_fullpage_screenshot(page)
        except Exception:
            # Best-effort only; do not affect scraping flow
            pass
        return collected

    def _enrich_with_rapidapi_metadata(self, recommendations: Sequence[HomeRecommendation]) -> None:
        """
        Fetch RapidAPI metadata for collected video IDs and enrich both:
          - In-memory recommendation payloads (raw_payload, fields like viewCount/thumbnail/description)
          - Database videos table (view_count, duration_sec, description, thumbnail_url, published_at, etc.)
        This runs before LLM selection so richer details are available.
        """
        # Gather unique video IDs
        video_ids: List[str] = []
        seen_ids: Set[str] = set()
        for rec in recommendations:
            vid = (rec.video_id or "").strip()
            if vid and vid not in seen_ids:
                seen_ids.add(vid)
                video_ids.append(vid)
        if not video_ids:
            return

        client = RapidAPIClient()
        results = client.fetch_videos_details_sync(video_ids)
        by_id: Dict[str, Dict[str, Any]] = {}
        for res in results:
            vid = (res.get("video_id") or "").strip()
            if vid:
                by_id[vid] = res
        # Map video_id -> canonical UC... channel id (from RapidAPI payload) for DB correction
        canon_by_vid: Dict[str, str] = {}

        # Structured audit logger (daily JSONL + optional S3)
        def _audit_write(event: str, payload: Dict[str, Any]) -> None:
            try:
                rec = {"event": event}
                if isinstance(payload, dict):
                    rec.update(payload)
                _home_enrichment_audit_log(rec)
            except Exception:
                pass

        def _to_int(val: Any) -> Optional[int]:
            try:
                if val is None:
                    return None
                s = str(val).strip().replace(",", "")
                if s == "":
                    return None
                return int(float(s))
            except Exception:
                return None

        def _pick_url(data: Dict[str, Any]) -> Optional[str]:
            def _from_list(lst: Any) -> Optional[str]:
                if isinstance(lst, list) and lst:
                    # Prefer max width if present; else last then first
                    try:
                        with_width = [it for it in lst if isinstance(it, dict) and ("width" in it or "height" in it or "url" in it)]
                        if with_width:
                            best = max(with_width, key=lambda it: int(it.get("width") or 0))
                            u = best.get("url")
                            if isinstance(u, str) and u.strip():
                                return u.strip()
                    except Exception:
                        pass
                    for pick in (lst[-1], lst[0]):
                        try:
                            u = pick.get("url") if isinstance(pick, dict) else None
                        except Exception:
                            u = None
                        if isinstance(u, str) and u.strip():
                            return u.strip()
                return None

            # Direct string fields or nested dicts/lists
            for k in ("thumbnailUrl", "thumb", "image"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
                if isinstance(v, dict):
                    u = v.get("url")
                    if isinstance(u, str) and u.strip():
                        return u.strip()
                    cand = v.get("thumbnails") or v.get("images")
                    if cand:
                        u2 = _from_list(cand)
                        if u2:
                            return u2
                if isinstance(v, list):
                    u3 = _from_list(v)
                    if u3:
                        return u3

            # Common list/dict containers used by various API variants
            for k in ("thumbnail", "thumbnails", "images", "richThumbnails"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
                if isinstance(v, dict):
                    u = v.get("url")
                    if isinstance(u, str) and u.strip():
                        return u.strip()
                    cand = v.get("thumbnails") or v.get("images")
                    if cand:
                        u2 = _from_list(cand)
                        if u2:
                            return u2
                if isinstance(v, list):
                    u3 = _from_list(v)
                    if u3:
                        return u3

            return None

        def _parse_published_at(s: Optional[str]) -> Optional[datetime]:
            if not s or not isinstance(s, str):
                return None
            txt = s.strip()
            if not txt:
                return None
            try:
                if txt.endswith("Z"):
                    txt = txt.replace("Z", "+00:00")
                # date only
                if len(txt) == 10 and re.match(r"^\d{4}-\d{2}-\d{2}$", txt):
                    dt = datetime.strptime(txt, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                    return dt
                # full iso
                return datetime.fromisoformat(txt)
            except Exception:
                return None

        # Language extraction from RapidAPI payload
        def _pick_language_code(data: Dict[str, Any]) -> Optional[str]:
            # New schema: /video/info → data["subtitles"]["subtitles"][i]
            try:
                subs_root = data.get("subtitles") or {}
                sub_tracks = subs_root.get("subtitles") if isinstance(subs_root, dict) else None
                if isinstance(sub_tracks, list) and sub_tracks:
                    def _is_auto_sub(t: Dict[str, Any]) -> bool:
                        name = str(t.get("languageName") or "").lower()
                        url = str(t.get("url") or "")
                        return ("auto-generated" in name) or ("kind=asr" in url)
                    with_code = [
                        t for t in sub_tracks
                        if isinstance(t, dict) and isinstance(t.get("languageCode"), str) and t.get("languageCode").strip()
                    ]
                    if with_code:
                        preferred = next((t for t in with_code if not _is_auto_sub(t)), with_code[0])
                        code = preferred.get("languageCode")
                        if isinstance(code, str) and code.strip():
                            return code.strip().lower()
            except Exception:
                pass
            # Legacy schema: /dl → data["captions"]["captionTracks"][i]
            try:
                caps = data.get("captions") or {}
                tracks = caps.get("captionTracks") if isinstance(caps, dict) else None
                if isinstance(tracks, list) and tracks:
                    def is_auto(t: Dict[str, Any]) -> bool:
                        vss = str(t.get("vssId") or "").strip()
                        return vss.startswith("a.")  # auto-generated
                    with_lang = [t for t in tracks if isinstance(t, dict) and (t.get("languageCode") or t.get("lang"))]
                    if with_lang:
                        preferred = next((t for t in with_lang if not is_auto(t)), with_lang[0])
                        code = preferred.get("languageCode") or preferred.get("lang")
                        if isinstance(code, str) and code.strip():
                            return code.strip().lower()
            except Exception:
                pass
            # Fallback: microformat language if present
            try:
                mf = data.get("microformat") or {}
                pmr = mf.get("playerMicroformatRenderer") if isinstance(mf, dict) else None
                lang = pmr.get("language") if isinstance(pmr, dict) else None
                if isinstance(lang, str) and lang.strip():
                    return lang.strip().lower()
            except Exception:
                pass
            return None

        # Keywords normalization: store as CSV
        def _extract_keywords_csv(data: Dict[str, Any]) -> Optional[str]:
            try:
                raw_kw = data.get("keywords")
                tokens: List[str] = []

                def _clean_token(s: str) -> Optional[str]:
                    if not isinstance(s, str):
                        return None
                    t = s.strip()
                    if not t:
                        return None
                    if t.startswith("#"):
                        t = t[1:]
                    return t.strip() or None

                def _extend_from_string(s: str) -> None:
                    # Split on comma or whitespace; keep hyphens and apostrophes
                    parts = re.split(r"[,\s]+", s)
                    for p in parts:
                        c = _clean_token(p)
                        if c:
                            tokens.append(c)

                if isinstance(raw_kw, list):
                    # Some APIs return ['#tag1 #tag2'] or ['a','b',...]
                    for item in raw_kw:
                        if isinstance(item, str):
                            _extend_from_string(item)
                        elif isinstance(item, list):
                            for it in item:
                                if isinstance(it, str):
                                    _extend_from_string(it)
                elif isinstance(raw_kw, str):
                    _extend_from_string(raw_kw)

                # Deduplicate preserving order (case-insensitive)
                seen: Set[str] = set()
                out: List[str] = []
                for tok in tokens:
                    key = tok.lower()
                    if key not in seen:
                        out.append(tok)
                        seen.add(key)
                return ", ".join(out) if out else None
            except Exception:
                return None

        # Prepare DB updates
        updates: List[Tuple[Any, ...]] = []
        # Track per-video fields needed to upsert missing rows before UPDATE
        desc_by_id: Dict[str, Optional[str]] = {}
        published_at_by_id: Dict[str, Optional[datetime]] = {}

        for rec in recommendations:
            vid = (rec.video_id or "").strip()
            if not vid:
                continue
            res = by_id.get(vid)
            if not res or not bool(res.get("ok")):
                continue
            data = res.get("data") or {}
            vd = data.get("videoDetails") or {}
            # Canonical channel id when available from RapidAPI (prefer UC... id)
            try:
                ch_can = str((data.get("channelId") or vd.get("channelId") or data.get("ownerChannelId") or "")).strip()
                if ch_can and ch_can.upper().startswith("UC"):
                    canon_by_vid[vid] = ch_can
            except Exception:
                pass

            # Extract fields
            title = (data.get("title") or vd.get("title") or "").strip() or None
            description = (data.get("description") or data.get("shortDescription") or vd.get("shortDescription") or "").strip() or None
            view_count = _to_int(data.get("viewCount") or data.get("view_count") or vd.get("viewCount"))
            like_count = _to_int(data.get("likeCount") or data.get("likes") or data.get("like_count"))
            comment_count = _to_int(data.get("commentCount") or data.get("comments") or data.get("comment_count"))
            duration_sec = _to_int(data.get("lengthSeconds") or vd.get("lengthSeconds"))
            thumbnail_url = _pick_url(data) or _pick_url(vd) or rec.thumbnail_url
            watch_url = rec.watch_url or f"https://www.youtube.com/watch?v={vid}"

            pub_raw = (
                data.get("publishDate")
                or data.get("publishedAt")
                or data.get("publishedDate")
                or data.get("uploadDate")
                or data.get("uploadedAt")
            )
            published_at_dt = _parse_published_at(pub_raw if isinstance(pub_raw, str) else None)
            # Additional enrichment fields
            language_code = _pick_language_code(data) or _pick_language_code(vd)  # prefer explicit code when available
            keywords_csv = _extract_keywords_csv(data) or _extract_keywords_csv(vd)
            # Debug visibility for enrichment outputs per video
            try:
                self.logger.debug(
                    "RapidAPI enrich: video_id=%s thumb_present=%s lang=%s keywords_count=%s",
                    vid,
                    bool(thumbnail_url),
                    language_code,
                    (len(keywords_csv.split(",")) if isinstance(keywords_csv, str) and keywords_csv else 0),
                )
            except Exception:
                pass

            # Record fields for potential insert/upsert later
            if vid:
                desc_by_id[vid] = description
                published_at_by_id[vid] = published_at_dt

            # Enrich in-memory recommendation
            rec.raw_payload = dict(rec.raw_payload or {})
            rec.raw_payload["rapidapi"] = data
            if view_count is not None:
                rec.raw_payload["viewCount"] = view_count
            if like_count is not None:
                rec.raw_payload["likeCount"] = like_count
            if comment_count is not None:
                rec.raw_payload["commentCount"] = comment_count
            if thumbnail_url and not rec.thumbnail_url:
                rec.thumbnail_url = thumbnail_url
            if description and not rec.description_snippet:
                rec.description_snippet = (description[:300] + "…") if len(description) > 300 else description
            # If we have a duration in seconds and no readable duration, add a hint to payload
            if duration_sec is not None and not rec.duration_text:
                try:
                    h = duration_sec // 3600
                    m = (duration_sec % 3600) // 60
                    s = duration_sec % 60
                    rec.raw_payload["durationText"] = f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:d}:{s:02d}"
                except Exception:
                    pass

            # Queue DB update tuple
            # Include a JSON patch of the enriched raw_payload so existing DB rows get RapidAPI fields merged
            try:
                raw_payload_patch = json.dumps(rec.raw_payload or {"rapidapi": data}, ensure_ascii=False)
            except Exception:
                raw_payload_patch = json.dumps({"rapidapi": data}, ensure_ascii=False)
            updates.append((
                title,              # 0: title
                description,        # 1: description
                duration_sec,       # 2: duration_sec
                view_count,         # 3: view_count
                like_count,         # 4: like_count
                comment_count,      # 5: comment_count
                thumbnail_url,      # 6: thumbnail_url
                watch_url,          # 7: watch_url
                published_at_dt,    # 8: published_at
                raw_payload_patch,  # 9: raw_payload patch (json)
                language_code,      # 10: language
                keywords_csv,       # 11: keywords_csv
                vid,                # 12: WHERE yt_video_id
            ))

        if not updates:
            return

        # Apply DB updates if storage is configured
        if self.postgres_url:
            storage_local = PostgresStorage(self.postgres_url)
            try:
                conn = storage_local._ensure_conn()

                # 0) Correct videos.yt_channel_id using canonical channelId from RapidAPI when available
                try:
                    if canon_by_vid:
                        # Ensure FK by pre-upserting channel rows
                        for _cid in sorted(set(canon_by_vid.values())):
                            try:
                                storage_local.upsert_channel(
                                    yt_channel_id=_cid,
                                    name=None,
                                    canonical_url=f"https://www.youtube.com/channel/{_cid}",
                                    handle=None,
                                    subscriber_text=None,
                                    is_subscribed=None,
                                    thumbnail_url=None,
                                    description=None,
                                )
                            except Exception:
                                # best-effort
                                pass
                        # Update videos to point to canonical channel ids
                        pairs = [(cid, vid, cid) for vid, cid in canon_by_vid.items() if cid and vid]
                        if pairs:
                            with conn.cursor() as cur0:
                                cur0.executemany(
                                    """
                                    UPDATE videos
                                    SET yt_channel_id = %s,
                                        updated_at = NOW()
                                    WHERE yt_video_id = %s
                                      AND (yt_channel_id IS DISTINCT FROM %s)
                                    """,
                                    pairs,
                                )
                            conn.commit()
                except Exception:
                    # Do not fail enrichment if channel correction fails
                    pass

                # Ensure rows exist before UPDATE; otherwise UPDATE affects 0 rows.
                try:
                    # Collect the set of video_ids we plan to update
                    ids_for_update: List[str] = [u[-1] for u in updates if isinstance(u[-1], str) and (u[-1] or "").strip()]
                    existing_ids: Set[str] = set()
                    if ids_for_update:
                        existing_ids = storage_local.get_existing_video_ids(tuple(ids_for_update))

                    missing_ids = set(ids_for_update) - existing_ids
                    if missing_ids:
                        # Build a quick index of recommendations by video_id for lookup
                        rec_index: Dict[str, HomeRecommendation] = {}
                        for _rec in recommendations:
                            _vid = (_rec.video_id or "").strip()
                            if _vid and _vid not in rec_index:
                                rec_index[_vid] = _rec

                        # Prepare payloads for missing videos so that UPDATE can succeed afterwards
                        video_payloads: List[Dict[str, Any]] = []
                        for _vid in missing_ids:
                            rec_ref = rec_index.get(_vid)
                            if not rec_ref:
                                continue
                            # Resolve channel id as in persistence
                            # Resolve channel id with multiple fallbacks (card -> URL -> RapidAPI payload)
                            ch_id = (
                                str((rec_ref.raw_payload or {}).get("channelId") or "").strip()
                                or self._extract_channel_identifier(rec_ref.channel_url)
                            )
                            if not ch_id:
                                try:
                                    res_ent = by_id.get(_vid) or {}
                                    d = res_ent.get("data") or {}
                                    vd2 = d.get("videoDetails") or {}
                                    # RapidAPI often exposes channel id here
                                    ch_id = (
                                        str(d.get("channelId") or "").strip()
                                        or str(vd2.get("channelId") or "").strip()
                                        or str(d.get("ownerChannelId") or "").strip()
                                    )
                                except Exception:
                                    ch_id = None
                            # If we only have a handle (@...) but RapidAPI payload exposes canonical UC... id, prefer canonical id
                            try:
                                if ch_id and ch_id.startswith("@"):
                                    res_ent2 = by_id.get(_vid) or {}
                                    d2 = res_ent2.get("data") or {}
                                    vd2b = d2.get("videoDetails") or {}
                                    canonical_id = (
                                        str(d2.get("channelId") or "").strip()
                                        or str(vd2b.get("channelId") or "").strip()
                                        or str(d2.get("ownerChannelId") or "").strip()
                                    )
                                    if canonical_id and canonical_id.upper().startswith("UC"):
                                        ch_id = canonical_id
                            except Exception:
                                pass
                            if not ch_id:
                                # Skip if we still cannot safely resolve channel id (videos table requires it)
                                continue

                            payload: Dict[str, Any] = {
                                "yt_video_id": _vid,
                                "yt_channel_id": ch_id,
                                "title": rec_ref.title or _vid,
                                "watch_url": rec_ref.watch_url or f"https://www.youtube.com/watch?v={_vid}",
                                # Prefer RapidAPI description if we captured it earlier
                                "description": desc_by_id.get(_vid),
                                # upsert_videos expects duration_text and will derive duration_sec
                                "duration_text": rec_ref.duration_text,
                                # Place enriched payload (contains 'rapidapi' + numeric viewCount if available)
                                "raw_payload": rec_ref.raw_payload,
                                # Use the current collector's FEED_TYPE (HOME or AI_FILTERED)
                                "feed_type": self.FEED_TYPE,
                                # Attempt to pass published_at when available from RapidAPI
                                "published_at": published_at_by_id.get(_vid),
                            }
                            video_payloads.append(payload)

                        if video_payloads:
                            # Ensure channel rows exist to satisfy FK before inserting missing videos
                            try:
                                # Build a unique set of channels to upsert with best-available metadata
                                ch_upserts: Dict[str, Dict[str, Optional[str]]] = {}
                                for vp in video_payloads:
                                    try:
                                        vid_key = (vp.get("yt_video_id") or "").strip()
                                        cid = (vp.get("yt_channel_id") or "").strip()
                                        if not vid_key or not cid:
                                            continue
                                        rec_ref2 = rec_index.get(vid_key)
                                        ch_name = None
                                        ch_url = None
                                        if rec_ref2:
                                            try:
                                                ch_name = rec_ref2.channel_name or (rec_ref2.raw_payload or {}).get("channelName")
                                            except Exception:
                                                ch_name = rec_ref2.channel_name
                                            try:
                                                ch_url = rec_ref2.channel_url or (rec_ref2.raw_payload or {}).get("channelUrl")
                                            except Exception:
                                                ch_url = rec_ref2.channel_url
                                        # Derive a plausible canonical URL if missing
                                        if not ch_url:
                                            if cid.startswith("@"):
                                                ch_url = f"https://www.youtube.com/{cid}"
                                            else:
                                                ch_url = f"https://www.youtube.com/channel/{cid}"
                                        handle_val = cid if cid.startswith("@") else None
                                        ch_upserts[cid] = {"name": ch_name, "url": ch_url, "handle": handle_val}
                                    except Exception:
                                        continue
                                # Upsert channels first (best-effort; tolerate partial failures)
                                for _cid, meta in ch_upserts.items():
                                    try:
                                        storage_local.upsert_channel(
                                            yt_channel_id=_cid,
                                            name=meta.get("name"),
                                            canonical_url=meta.get("url"),
                                            handle=meta.get("handle"),
                                            subscriber_text=None,
                                            is_subscribed=None,
                                            thumbnail_url=None,
                                            description=None,
                                        )
                                    except Exception:
                                        # Do not abort if a single channel upsert fails
                                        continue
                            except Exception:
                                # Channel pre-upsert is best-effort
                                pass
                            # Ensure placeholder channel rows exist for handle-style IDs
                            # that upsert_channel skips (non-UC format).
                            try:
                                _all_cids = list({(vp.get("yt_channel_id") or "").strip() for vp in video_payloads} - {""})
                                if _all_cids:
                                    storage_local.ensure_channels_exist(_all_cids)
                            except Exception:
                                pass
                            try:
                                storage_local.upsert_videos(video_payloads)
                                try:
                                    self.logger.info("RapidAPI enrichment inserted %d missing video row(s) prior to update.", len(video_payloads))
                                except Exception:
                                    pass
                            except Exception:
                                # Best-effort; continue with UPDATE anyway
                                self.logger.exception("Failed to upsert missing videos prior to RapidAPI update.")
                except Exception:
                    # Do not fail enrichment if existence probe fails
                    pass

                # Now perform the UPDATE to apply RapidAPI fields
                # Build a robust UPDATE that tolerates partially migrated schemas by checking available columns.
                with conn.cursor() as cur:
                    try:
                        cur.execute(
                            """
                            SELECT column_name
                            FROM information_schema.columns
                            WHERE table_schema = 'public' AND table_name = 'videos'
                            """
                        )
                        _rows = cur.fetchall() or []
                        cols = {str(r[0]) for r in _rows}
                    except Exception:
                        # Fallback: assume a conservative baseline of columns
                        cols = {
                            "title",
                            "description",
                            "duration_sec",
                            "view_count",
                            "like_count",
                            "comment_count",
                            "thumbnail_url",
                            "watch_url",
                            "published_at",
                        }
                    # Log which columns are available to catch schema mismatches
                    try:
                        self.logger.debug(
                            "RapidAPI DB columns detected on 'videos': %s | has_language=%s has_keywords_csv=%s has_thumbnail_url=%s has_raw_payload=%s",
                            sorted(list(cols)),
                            "language" in cols, "keywords_csv" in cols, "thumbnail_url" in cols, "raw_payload" in cols,
                        )
                    except Exception:
                        pass
                    set_fragments: list[str] = []
                    order_indices: list[int] = []
    
                    def _maybe_add(col: str, idx: int) -> None:
                        if col in cols:
                            set_fragments.append(f"{col} = COALESCE(%s, {col})")
                            order_indices.append(idx)
    
                    # Map tuple indices from `updates`:
                    # 0=title,1=description,2=duration_sec,3=view_count,4=like_count,5=comment_count,6=thumbnail_url,7=watch_url,8=published_at,9=raw_payload_patch,10=language,11=keywords_csv,12=yt_video_id
                    _maybe_add("title", 0)
                    _maybe_add("description", 1)
                    _maybe_add("duration_sec", 2)
                    _maybe_add("view_count", 3)
                    _maybe_add("like_count", 4)
                    _maybe_add("comment_count", 5)
                    _maybe_add("thumbnail_url", 6)
                    _maybe_add("watch_url", 7)
                    _maybe_add("published_at", 8)
                    # Optional columns
                    _maybe_add("language", 10)
                    if "keywords_csv" in cols:
                        set_fragments.append("keywords_csv = COALESCE(%s, keywords_csv)")
                        order_indices.append(11)
                    # Merge JSON payload if column exists (preserve existing keys, overlay new)
                    if "raw_payload" in cols:
                        set_fragments.append("raw_payload = COALESCE(raw_payload, '{}'::jsonb) || %s::jsonb")
                        order_indices.append(9)

                    # Always bump updated_at when any change is attempted
                    set_fragments.append("updated_at = NOW()")

                    if set_fragments:
                        sql = f"UPDATE videos SET {', '.join(set_fragments)} WHERE yt_video_id = %s"
                        # Remap update tuples to the parameter order required by the dynamic SQL
                        mapped_updates = [tuple([u[i] for i in order_indices] + [u[12]]) for u in updates]
                        cur.executemany(sql, mapped_updates)
                conn.commit()
                try:
                    self.logger.info("RapidAPI enrichment updated %d video(s) in DB.", len(updates))
                except Exception:
                    pass
                # Post-update verification: sample up to 5 video rows and write audit lines with persisted values
                try:
                    sample_ids = [u[12] for u in updates if isinstance(u[12], str) and (u[12] or "").strip()][:5]
                    if sample_ids:
                        with conn.cursor() as vcur:
                            vcur.execute(
                                """
                                SELECT yt_video_id, language, COALESCE(keywords_csv, '') AS keywords_csv, thumbnail_url
                                FROM videos
                                WHERE yt_video_id = ANY(%s)
                                """,
                                (sample_ids,),
                            )
                            rows = vcur.fetchall() or []
                        snap = [{"yt_video_id": r[0], "language": r[1], "keywords_csv": r[2], "thumbnail_url": r[3]} for r in rows]
                        _audit_write("post_update_snapshot", {"count": len(snap), "rows": snap})
                except Exception:
                    pass
            except Exception as db_exc:
                self.logger.warning("RapidAPI DB enrichment failed: %s", db_exc)
            finally:
                storage_local.close()

    def _apply_trust_policy(self, recommendations: Sequence[HomeRecommendation]) -> None:
        """
        Identify recommendations from channels whose trust tag has:
          - auto_select = TRUE: mark SELECTED immediately (skip LLM) and tag TRUSTED_VIDEO
          - auto_reject = TRUE: mark for REJECTED immediately (skip LLM) with reason UNTRUSTED_CHANNEL
        """
        if not recommendations or not self.postgres_url:
            self._auto_trusted_video_ids = set()
            self._auto_rejected_video_ids = set()
            return

        # Gather channel ids and mapping to recs
        channel_ids: Set[str] = set()
        recs_by_video: Dict[str, HomeRecommendation] = {}
        channel_id_by_video: Dict[str, Optional[str]] = {}
        for rec in recommendations:
            vid = (rec.video_id or "").strip()
            ch = (
                str((rec.raw_payload or {}).get("channelId") or "").strip()
                or self._extract_channel_identifier(rec.channel_url)
            )
            if ch:
                channel_ids.add(ch.lower())
            if vid:
                recs_by_video[vid] = rec
                channel_id_by_video[vid] = ch.lower() if ch else None

        if not channel_ids:
            self._auto_trusted_video_ids = set()
            self._auto_rejected_video_ids = set()
            return

        # Query storage for trusted/untrusted channel ids
        storage = PostgresStorage(self.postgres_url)
        trusted_ids: Set[str] = set()
        untrusted_ids: Set[str] = set()
        try:
            trusted_ids = storage.get_trusted_channel_ids(tuple(channel_ids)) or set()
        except Exception:
            try:
                self.logger.warning("Trust lookup (auto_select) failed; skipping auto-select.")
            except Exception:
                pass
            trusted_ids = set()
        try:
            # get_untrusted_channel_ids may not exist on older storage versions
            if hasattr(storage, "get_untrusted_channel_ids"):
                untrusted_ids = storage.get_untrusted_channel_ids(tuple(channel_ids)) or set()
        except Exception:
            try:
                self.logger.warning("Trust lookup (auto_reject) failed; skipping auto-reject.")
            except Exception:
                pass
            untrusted_ids = set()
        finally:
            storage.close()

        auto_selected: Set[str] = set()
        auto_rejected: Set[str] = set()
        for rec in recommendations:
            vid = (rec.video_id or "").strip()
            ch = (
                str((rec.raw_payload or {}).get("channelId") or "").strip()
                or self._extract_channel_identifier(rec.channel_url)
            )
            chl = ch.lower() if ch else None
            if not vid or not chl:
                continue
            if chl in trusted_ids:
                # Auto-select
                rec.selected_status = True
                rec.skip_reason = None
                try:
                    rec.metadata = dict(rec.metadata or {})
                    rec.metadata["selectedBy"] = "AUTO_TRUST"
                    tags = list(rec.metadata.get("tags") or [])
                    if "TRUSTED_VIDEO" not in tags:
                        tags.append("TRUSTED_VIDEO")
                    rec.metadata["tags"] = tags
                except Exception:
                    pass
                auto_selected.add(vid)
            elif chl in untrusted_ids:
                # Auto-reject
                rec.selected_status = False
                rec.skip_reason = "UNTRUSTED_CHANNEL"
                try:
                    rec.metadata = dict(rec.metadata or {})
                    rec.metadata["selectedBy"] = "AUTO_REJECT"
                    tags = list(rec.metadata.get("tags") or [])
                    if "UNTRUSTED_VIDEO" not in tags:
                        tags.append("UNTRUSTED_VIDEO")
                    rec.metadata["tags"] = tags
                except Exception:
                    pass
                auto_rejected.add(vid)

        self._auto_trusted_video_ids = auto_selected
        self._auto_rejected_video_ids = auto_rejected

    def _extract_recommendation(self, card) -> Optional[HomeRecommendation]:
        # Skip ads or non-video renderers.
        if card.query_selector("ytd-ad-slot-renderer"):
            return None

        # Skip upcoming videos
        if card.query_selector('ytd-thumbnail-overlay-time-status-renderer[overlay-style="UPCOMING"]'):
            return None

        # Skip Shorts reel renderers (defensive)
        try:
            if card.query_selector("ytd-reel-shelf-renderer, ytd-reel-video-renderer, ytd-reel-item-renderer, ytd-reel-lockup-view-model, ytm-shorts-lockup-view-model"):
                return None
        except Exception:
            pass

        def pick_first(selectors: Sequence[str]):
            for selector in selectors:
                try:
                    node = card.query_selector(selector)
                except Exception:
                    node = None
                if node:
                    return node
            return None

        thumb_link = pick_first((
            "a#thumbnail",
            "a#thumbnail.ytd-thumbnail",
            "a#video-title-link",
            "a.yt-simple-endpoint.inline-block.style-scope.ytd-thumbnail",
            "a.yt-lockup-view-model__content-image",
            "a[href*='/watch']",
        ))
        watch_href = ((thumb_link.get_attribute("href") if thumb_link else None) or "").strip()

        # Title link element — used for href fallback AND as aria-label source for
        # both the title (with duration suffix stripped) and the published-time block below.
        title_link_el = pick_first((
            "h3.yt-lockup-metadata-view-model__heading-reset a",
            "a.yt-lockup-metadata-view-model__title",
            "a#video-title-link",
            "a#video-title",
        ))
        if not watch_href and title_link_el:
            try:
                watch_href = (title_link_el.get_attribute("href") or "").strip()
            except Exception:
                watch_href = ""

        if not watch_href:
            return None

        watch_url = watch_href if watch_href.startswith("http") else f"https://www.youtube.com{watch_href}"
        video_id = self._extract_video_id(watch_href)
        if "/shorts/" in watch_url and not video_id:
            video_id = self._extract_video_id(watch_url)
        # Skip Shorts entirely
        if "/shorts/" in watch_url:
            return None

        title = ""

        # 1) New yt-lockup-view-model DOM — span[role='text'] holds the clean title
        #    without the visually-hidden duration sibling that pollutes inner_text on
        #    the parent <a>.
        new_dom_title_node = pick_first((
            "h3.yt-lockup-metadata-view-model__heading-reset a span[role='text']",
            ".yt-lockup-metadata-view-model__title span[role='text']",
            "a.yt-lockup-metadata-view-model__title span[role='text']",
            "a.yt-lockup-metadata-view-model__title span",
        ))
        if new_dom_title_node:
            try:
                cand = (new_dom_title_node.inner_text() or "").strip()
                if cand and not _is_bad_title(cand):
                    title = cand
            except Exception:
                pass

        # 2) Legacy ytd-rich-grid-media DOM
        if not title:
            legacy_title_node = pick_first((
                "a#video-title",
                "a#video-title-link",
                "yt-formatted-string#video-title",
                "a.yt-simple-endpoint.style-scope.ytd-rich-grid-media",
            ))
            if legacy_title_node:
                try:
                    cand = (legacy_title_node.inner_text() or "").strip()
                    if cand and not _is_bad_title(cand):
                        title = cand
                except Exception:
                    pass

        # 3) `title` attribute on the title link
        if not title and title_link_el:
            try:
                cand = (title_link_el.get_attribute("title") or "").strip()
                if cand and not _is_bad_title(cand):
                    title = _strip_duration_suffix(cand) or cand
            except Exception:
                pass

        # 4) `aria-label` on the title link — strip trailing duration words
        #    ("Real title 1 hour, 11 minutes" -> "Real title").
        if not title and title_link_el:
            try:
                cand = (title_link_el.get_attribute("aria-label") or "").strip()
                cleaned = _strip_duration_suffix(cand)
                if cleaned and not _is_bad_title(cleaned):
                    title = cleaned
            except Exception:
                pass

        # 5) Coarse fallbacks (older lockup variants). Guarded so duration/badge
        #    text never sneaks in as a title.
        if not title:
            fallback_title_node = pick_first((
                "h3 a",
                "h3",
                "span.yt-core-attributed-string--white-space-pre-wrap",
                "yt-formatted-string.ytd-rich-grid-media",
                "[id='video-title']",
            ))
            if fallback_title_node:
                try:
                    cand = (fallback_title_node.inner_text() or "").strip()
                    if cand and not _is_bad_title(cand):
                        title = cand
                except Exception:
                    pass

        title = (title or "").strip()
        if not title or _is_bad_title(title):
            return None

        # Backward-compat alias retained for any later references in this method
        # that still expect a `title_node` reference (e.g. aria-label fallbacks
        # in the published-time extraction below).
        title_node = title_link_el

        channel_link = pick_first((
            "ytd-channel-name a",
            "a.ytd-video-owner-renderer",
            "div#channel-name a",
            "div.yt-lockup-metadata-view-model__metadata a[href*='/@']",
            "div.yt-lockup-metadata-view-model__metadata a[href*='/channel/']",
            "a[href*='/@']",
        ))
        if not channel_link:
            for anchor in card.query_selector_all("a"):
                try:
                    href = (anchor.get_attribute("href") or "").strip()
                except Exception:
                    continue
                if not href or "/watch" in href or href.startswith("#"):
                    continue
                if href.startswith("/channel/") or href.startswith("/@") or href.startswith("/c/") or "youtube.com/channel/" in href or "youtube.com/@" in href:
                    channel_link = anchor
                    break

        channel_name: Optional[str] = None
        channel_href: Optional[str] = None
        if channel_link:
            try:
                channel_name = channel_link.inner_text().strip() or None
            except Exception:
                channel_name = None
            try:
                channel_href = channel_link.get_attribute("href")
            except Exception:
                channel_href = None

        channel_url = (
            channel_href if channel_href and channel_href.startswith("http") else
            f"https://www.youtube.com{channel_href}" if channel_href else None
        )

        # Prioritized extraction for published time, especially for live stream end cases
        published_time_text = None
        try:
            published_time_text = card.eval_on_selector(
                '#metadata-line span:last-child, #metadata-line yt-formatted-string:last-child, yt-formatted-string:has-text("Streamed")',
                'el => el.innerText.trim()'
            ).strip()
        except Exception:
            pass

        # New yt-lockup-view-model DOM: relative time appears in metadata-row spans
        # next to the views count. Also frequently available in the title link's
        # aria-label (e.g. "Title by Channel 12K views 3 hours ago"). This is the
        # most reliable source after YouTube's 2026-04 rollout.
        if not published_time_text and title_link_el:
            try:
                aria_full = (title_link_el.get_attribute("aria-label") or "").strip()
            except Exception:
                aria_full = ""
            if aria_full:
                m_rel = re.search(
                    r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago",
                    aria_full,
                    re.IGNORECASE,
                )
                if m_rel:
                    published_time_text = m_rel.group(0)
                elif re.search(r"\bstreamed\s+\d+", aria_full, re.IGNORECASE):
                    m_streamed = re.search(
                        r"streamed\s+\d+\s+(?:second|minute|hour|day|week|month|year)s?\s+ago",
                        aria_full,
                        re.IGNORECASE,
                    )
                    if m_streamed:
                        published_time_text = m_streamed.group(0)
                elif re.search(r"\bpremiered\s+\d+", aria_full, re.IGNORECASE):
                    m_premiered = re.search(
                        r"premiered\s+\d+\s+(?:second|minute|hour|day|week|month|year)s?\s+ago",
                        aria_full,
                        re.IGNORECASE,
                    )
                    if m_premiered:
                        published_time_text = m_premiered.group(0)
                elif "yesterday" in aria_full.lower():
                    published_time_text = "yesterday"

        # Fallback to existing metadata spans extraction
        if not published_time_text:
            metadata_spans = card.query_selector_all("#metadata-line span")
            view_count_text = metadata_spans[0].inner_text().strip() if len(metadata_spans) >= 1 else None
            published_time_text = metadata_spans[1].inner_text().strip() if len(metadata_spans) >= 2 else None
        else:
            # If prioritized extraction succeeded, still extract view_count_text from spans
            metadata_spans = card.query_selector_all("#metadata-line span")
            view_count_text = metadata_spans[0].inner_text().strip() if len(metadata_spans) >= 1 else None
        # If the first span isn't actually a views token (e.g., channel name), reset it so fallbacks can fill correctly
        if view_count_text and ("view" not in view_count_text.lower() and "watch" not in view_count_text.lower()) and not re.search(r"\d", view_count_text):
            view_count_text = None

        if not view_count_text or not published_time_text:
            # New lockup model: attempt to read rows inside yt-content-metadata-view-model
            alt_spans = card.query_selector_all("yt-content-metadata-view-model .yt-content-metadata-view-model__metadata-row span")
            alt_texts: List[str] = []
            for node in alt_spans:
                try:
                    text = node.inner_text().strip()
                except Exception:
                    text = ""
                if text and text != "•":
                    alt_texts.append(text)
            if alt_texts:
                if not view_count_text:
                    view_count_text = next(
                        (text for text in alt_texts if "view" in text.lower() or "watching" in text.lower()),
                        view_count_text,
                    )
                if not published_time_text:
                    published_time_text = next(
                        (
                            text
                            for text in alt_texts
                            if any(marker in text.lower() for marker in ("ago", "streamed", "premiered", "scheduled", "today", "yesterday"))
                            and text != (view_count_text or "")
                        ),
                        published_time_text,
                    )

            # Additional fallback: query the lockup metadata container rows and split by dot bullets
            if not view_count_text or not published_time_text:
                try:
                    meta_container = card.query_selector("div.yt-lockup-metadata-view-model__metadata")
                except Exception:
                    meta_container = None
                if meta_container:
                    try:
                        rows = meta_container.query_selector_all(".yt-content-metadata-view-model__metadata-row")
                    except Exception:
                        rows = []
                    row_texts: List[str] = []
                    for row in rows:
                        try:
                            t = row.inner_text().strip()
                        except Exception:
                            t = ""
                        if t:
                            for part in [p.strip() for p in re.split(r"[•·]", t) if p.strip()]:
                                row_texts.append(part)
                    if row_texts:
                        if not view_count_text:
                            view_count_text = next(
                                (t for t in row_texts if "view" in t.lower() or "watching" in t.lower()),
                                view_count_text,
                            )
                        if not published_time_text:
                            published_time_text = next(
                                (t for t in row_texts if any(m in t.lower() for m in ("ago", "streamed", "premiered", "scheduled", "today", "yesterday"))),
                                published_time_text,
                            )

            # Legacy meta block fallback
            if not view_count_text or not published_time_text:
                legacy_items = card.query_selector_all("span.inline-metadata-item")
                legacy_texts: List[str] = []
                for node in legacy_items:
                    try:
                        t = node.inner_text().strip()
                    except Exception:
                        t = ""
                    if t and t != "•":
                        legacy_texts.append(t)
                if legacy_texts:
                    if not view_count_text:
                        view_count_text = next(
                            (t for t in legacy_texts if "view" in t.lower() or "watching" in t.lower()),
                            view_count_text,
                        )
                    if not published_time_text:
                        published_time_text = next(
                            (t for t in legacy_texts if any(m in t.lower() for m in ("ago", "streamed", "premiered", "scheduled", "today", "yesterday")) and t != (view_count_text or "")),
                            published_time_text,
                        )

            # Aria-label fallback from title/thumbnail (last resort)
            if not view_count_text or not published_time_text:
                aria_sources: List[str] = []
                for n in (title_node, thumb_link):
                    if n:
                        try:
                            aria = (n.get_attribute("aria-label") or "").strip()
                        except Exception:
                            aria = ""
                        if aria:
                            aria_sources.append(aria)
                for aria in aria_sources:
                    if not view_count_text:
                        m_views = re.search(r"([\d.,]+)\s*([KMB])?\s*views", aria, re.IGNORECASE)
                        if m_views:
                            num = m_views.group(1)
                            suf = (m_views.group(2) or "").upper()
                            view_count_text = f"{num}{(' ' + suf) if suf else ''} views".strip()
                    if not published_time_text:
                        m_time = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", aria, re.IGNORECASE)
                        if m_time:
                            published_time_text = m_time.group(0)
                        elif "yesterday" in aria.lower():
                            published_time_text = "yesterday"
                        elif "today" in aria.lower():
                            published_time_text = "today"

            # Final coarse fallback: parse entire card text for views and relative time
            if not view_count_text or not published_time_text:
                try:
                    block_text = card.inner_text().strip()
                except Exception:
                    block_text = ""
                if block_text:
                    if not view_count_text:
                        m_views_all = re.search(r"([\d.,]+)\s*([KMBkmb])?\s+views?\b", block_text, re.IGNORECASE)
                        if m_views_all:
                            num = m_views_all.group(1)
                            suf = m_views_all.group(2) or ""
                            view_count_text = f"{num}{(' ' + suf) if suf else ''} views".strip()
                    if not published_time_text:
                        m_time_all = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", block_text, re.IGNORECASE)
                        if m_time_all:
                            published_time_text = m_time_all.group(0)
                        elif re.search(r"\byesterday\b", block_text, re.IGNORECASE):
                            published_time_text = "yesterday"
                        elif re.search(r"\btoday\b", block_text, re.IGNORECASE):
                            published_time_text = "today"
 
        description_node = pick_first((
            "#description-text",
            "yt-formatted-string#description",
            ".yt-lockup-metadata-view-model__description",
        ))
        description_snippet = None
        if description_node:
            try:
                description_snippet = description_node.inner_text().strip()
            except Exception:
                description_snippet = None
            if description_snippet == "":
                description_snippet = None

        thumbnail_img = None
        if thumb_link:
            try:
                thumbnail_img = thumb_link.query_selector("img")
            except Exception:
                thumbnail_img = None
        if not thumbnail_img:
            thumbnail_img = pick_first((
                "img#img",
                "img.yt-img-shadow",
                "img.yt-core-image",
                "img.ytCoreImageHost",
            ))
        thumbnail_url = None
        if thumbnail_img:
            try:
                thumbnail_url = thumbnail_img.get_attribute("src")
            except Exception:
                thumbnail_url = None

        duration_text = (
            self._text_or_none(card, "span.ytd-thumbnail-overlay-time-status-renderer")
            or self._text_or_none(card, "span#text.ytd-thumbnail-overlay-time-status-renderer")
        )
        if not duration_text:
            duration_candidates = card.query_selector_all("yt-thumbnail-overlay-badge-view-model div.yt-badge-shape__text")
            for node in duration_candidates:
                try:
                    candidate = node.inner_text().strip()
                except Exception:
                    candidate = ""
                if candidate and candidate != "•":
                    duration_text = candidate
                    break

        badge_nodes = list(card.query_selector_all("ytd-badge-supported-renderer"))
        badge_nodes.extend(card.query_selector_all("div.yt-spec-avatar-shape__badge-text"))
        duration_candidate_from_badges: Optional[str] = None
        badges: List[str] = []
        for node in badge_nodes:
            try:
                text = node.inner_text().strip()
            except Exception:
                text = ""
            if not text or text == "•":
                continue
            if re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", text) and not duration_text and not duration_candidate_from_badges:
                duration_candidate_from_badges = text
                continue
            normalized = text.upper()
            if normalized == "LIVE":
                if "LIVE" not in badges:
                    badges.append("LIVE")
                continue
            if text not in badges:
                badges.append(text)
        if not duration_text and duration_candidate_from_badges:
            duration_text = duration_candidate_from_badges

        # Strict short-form exclusion (badge/length)
        shorts_badge = any((b or "").strip().lower() == "shorts" for b in badges)
        duration_seconds_val: Optional[int] = None
        try:
            duration_seconds_val = PostgresStorage._parse_duration_seconds(duration_text)
        except Exception:
            duration_seconds_val = None
        if shorts_badge or (duration_seconds_val is not None and duration_seconds_val <= 90):
            return None

        channel_id = (
            self._extract_channel_id_from_card(card)
            or self._extract_channel_identifier(channel_url)
        )
        view_count_numeric = self._parse_count_text(view_count_text)

        raw_payload: Dict[str, Any] = {
            "videoId": video_id,
            "watchUrl": watch_url,
            "channelId": channel_id,
            "channelUrl": channel_url,
            "channelName": channel_name,
            "badges": list(badges),
            "viewCountText": view_count_text,
            "viewCount": view_count_numeric,
            "publishedTimeText": published_time_text,
            "descriptionSnippet": description_snippet,
            "thumbnailUrl": thumbnail_url,
            "durationText": duration_text,
            "isShort": ("/shorts/" in watch_url) or shorts_badge or (duration_seconds_val is not None and duration_seconds_val <= 90),
        }

        return HomeRecommendation(
            video_id=video_id,
            title=title,
            watch_url=watch_url,
            channel_name=channel_name,
            channel_url=channel_url,
            badges=badges,
            view_count_text=view_count_text,
            published_time_text=published_time_text,
            description_snippet=description_snippet,
            thumbnail_url=thumbnail_url,
            duration_text=duration_text,
            raw_payload=raw_payload,
        )

    def _launch_authenticated_context(self, playwright: Playwright) -> BrowserContext:
        """
        Launch a persistent authenticated Playwright context with robust recovery:
          - Attempt 0: launch and assert; if unauthenticated -> trigger login bootstrap and retry
          - Attempt 1: launch again after bootstrap; if still unauthenticated -> raise
        """
        last_error: Optional[AuthenticationRequiredError] = None
        for attempt in range(2):
            # Fix for Windows temp subdirectory missing (ENOENT error on launch_persistent_context)
            try:
                import tempfile
                temp_base = tempfile.gettempdir()
                # Playwright may use various temp subdirectories - create common ones if missing
                # Common subdirs: "2", "Playwright", "playwright-artifacts", "scoped_dir*"
                for subdir in ["2", "Playwright", "playwright-artifacts"]:
                    temp_subdir = os.path.join(temp_base, subdir)
                    if not os.path.exists(temp_subdir):
                        try:
                            os.makedirs(temp_subdir, exist_ok=True)
                            self.logger.info(f"Created missing Playwright temp directory: {temp_subdir}")
                        except Exception as mkdir_err:
                            self.logger.warning(f"Could not create temp subdirectory {temp_subdir}: {mkdir_err}")
            except Exception:
                pass  # Best effort
                
            # Ensure the persistent profile aligns with current DB credentials; reset if changed
            try:
                maybe_reset_profile(self.persistent_context_dir)
            except Exception:
                pass

            # Clean up stale SingletonLock (file lock serialises access across collectors)
            try:
                lock_path = self.persistent_context_dir / "SingletonLock"
                if lock_path.exists():
                    lock_path.unlink(missing_ok=True)
            except Exception:
                pass

            # PORT FIX: channel from PLAYWRIGHT_CHANNEL ("chrome" in this lane).
            # The profile is signed in by a person in plain Chrome
            # (port/youtube_login.py); on Windows, Chrome binds a profile's
            # saved logins to Chrome itself, so the bundled Chromium (the
            # team's default, kept when the variable is unset) sees it signed out.
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.persistent_context_dir),
                channel=(os.getenv("PLAYWRIGHT_CHANNEL") or "").strip() or None,
                headless=self.headless,
                viewport={"width": self.viewport_width, "height": self.viewport_height},
                locale=self.playwright_locale,
                timezone_id=self.timezone_id,
            )
            context.set_default_navigation_timeout(self.navigation_timeout_ms)
    
            # Best-effort cookie hydration from storage_state file (helps stabilize session)
            try:
                storage_state_path = os.getenv("YT_STORAGE_STATE_PATH", "youtube_session.json").strip()
                if storage_state_path and os.path.exists(storage_state_path):
                    with open(storage_state_path, "r", encoding="utf-8") as fh:
                        state = json.load(fh)
                    cookies = state.get("cookies") or []
                    if cookies:
                        context.add_cookies(cookies)
            except Exception:
                pass
    
            try:
                self._assert_logged_in(context)
                return context
            except AuthenticationRequiredError as auth_exc:
                last_error = auth_exc
                try:
                    context.close()
                except Exception:
                    pass
    
                # Try automatic login bootstrap on the first failure, then retry once
                disable_auto = str(os.getenv("YT_DISABLE_AUTO_LOGIN_RECOVERY", "false")).lower() in {"1", "true", "yes", "on"}
                if disable_auto:
                    break
    
                if attempt == 0:
                    try:
                        recover_authentication(
                            reason=str(auth_exc),
                            persistent_context_dir=self.persistent_context_dir,
                            headless=self.headless,
                            env_file=self.env_file,
                        )
                    except Exception:
                        # If bootstrap itself fails, break and propagate last_error
                        break
                    # Retry loop (attempt 1) after successful bootstrap
                    continue
                else:
                    # Already retried after bootstrap, stop
                    break
    
        if last_error:
            raise last_error
        raise AuthenticationRequiredError("Unable to authenticate YouTube session.")

    def _assert_logged_in(self, context: BrowserContext) -> None:
        page = context.new_page()
        page.set_default_navigation_timeout(self.navigation_timeout_ms)
        try:
            self._ensure_logged_in(page)
        finally:
            if not page.is_closed():
                page.close()

    def _ensure_logged_in(self, page: Page) -> Page:
        resp = page.goto(self.HOME_URL, wait_until="domcontentloaded")
        # PORT FIX: checked BEFORE the login test, which reads a block page as
        # signed out and sends it to authentication recovery.
        check_page(page, "sign-in check", resp)
        self._dismiss_consent(page)

        # More robust login detection with longer timeout and alternative selectors
        avatar_sel = (
            "button#avatar-btn, "
            "ytd-topbar-menu-button-renderer #avatar-btn, "
            "button[aria-label*='Account'], "
            "#end button#avatar-btn"
        )
        sign_in_sel = "ytd-button-renderer:has-text('Sign in'), a[href*='ServiceLogin']"
        timeout_ms = int(os.getenv("YT_LOGIN_AVATAR_TIMEOUT_MS", "15000"))

        # Auth detection: prefer avatar; only treat 'Sign in' as definitive if avatar absent after timeout
        try:
            page.wait_for_selector(avatar_sel, state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            # If avatar not found within timeout, check for 'Sign in' as a secondary signal
            try:
                if page.query_selector(sign_in_sel):
                    raise AuthenticationRequiredError("Detected 'Sign in' button. Playwright session is not logged in.") from exc
            except Exception:
                pass
            raise AuthenticationRequiredError("YouTube session is not authenticated. Run the login bootstrap.") from exc

        return page

    def _evaluate_recommendations(self, recommendations: Sequence[HomeRecommendation]) -> List[SelectedHomeVideo]:
        if not recommendations:
            return []

        agent = self._get_agent()
        candidates: List[HomeVideoCandidate] = []
        video_ids: List[str] = []
        channel_ids: Set[str] = set()
        channel_urls: Set[str] = set()
        channel_names: Set[str] = set()

        auto_rejected_lookup = set(getattr(self, "_auto_rejected_video_ids", set()) or set())
        for recommendation in recommendations:
            # Skip items already auto-selected or auto-rejected by trust to avoid sending them to the LLM
            vid_ = (recommendation.video_id or "").strip()
            if recommendation.selected_status or (vid_ and vid_ in auto_rejected_lookup):
                continue
            candidate = self._to_home_candidate(recommendation)
            candidates.append(candidate)
            if candidate.video_id:
                video_ids.append(candidate.video_id)
            channel_id = str(candidate.raw_payload.get("channelId") or "").strip()
            if channel_id:
                channel_ids.add(channel_id)
            if candidate.channel_url:
                channel_urls.add(candidate.channel_url)
            if candidate.channel_name:
                channel_names.add(candidate.channel_name)

        existing_video_ids: Set[str] = set()
        follow_lookup: Dict[str, Any] = {"channel_ids": set(), "by_custom_url": {}, "by_name": {}}
        storage: Optional[PostgresStorage] = None

        if self.postgres_url:
            try:
                storage = PostgresStorage(self.postgres_url)
                if video_ids:
                    existing_video_ids = storage.get_existing_video_ids(video_ids)
                follow_lookup = storage.get_followed_channel_lookup(
                    custom_urls=tuple(channel_urls),
                    channel_ids=tuple(channel_ids),
                    names=tuple(channel_names),
                )
            except Exception as exc:
                self.logger.warning("Postgres lookup failed during home evaluation: %s", exc)
            finally:
                if storage:
                    storage.close()
        else:
            self.logger.debug("POSTGRES_URL not configured; skipping DB deduplication for home recommendations.")

        followed_ids = set(follow_lookup.get("channel_ids", set()))
        followed_names = follow_lookup.get("by_name", {})
        followed_urls = follow_lookup.get("by_custom_url", {})

        selected = agent.select_videos(
            candidates,
            existing_video_ids=existing_video_ids,
            followed_channel_ids=followed_ids,
            followed_channel_names=followed_names,
            followed_channel_urls=followed_urls,
        )
        selected_index = {item.video_id: item for item in selected if item.video_id}

        for recommendation in recommendations:
            video_id = (recommendation.video_id or "").strip()
            if video_id and video_id in selected_index:
                result = selected_index[video_id]
                recommendation.selected_status = result.selected_status
                recommendation.ai_relevance_score = result.ai_relevance_score
                recommendation.trend_probability = result.trend_probability
                recommendation.channel_follow_status = result.channel_follow_status
                recommendation.follow_recommendation_score = result.follow_recommendation_score
                recommendation.metadata = dict(result.metadata or {})
            else:
                # Leave skip_reason unset here; LLM will supply precise value
                pass

        # Do not force a default skip_reason here; leave None unless explicitly set by agent
        return selected

    def _get_agent(self) -> AIVideoDiscoveryAgent:
        if self._agent is None:
            # Pass keywords=None so AIVideoDiscoveryAgent loads keywords from DB (T3-14 / B9)
            self._agent = AIVideoDiscoveryAgent(
                keywords=None,
                selection_threshold=self.selection_threshold,
                min_ai_threshold=self.min_ai_threshold,
            )
        return self._agent

    def _to_home_candidate(self, recommendation: HomeRecommendation) -> HomeVideoCandidate:
        raw_payload = dict(recommendation.raw_payload or {})
        if "channelId" not in raw_payload:
            channel_id = self._extract_channel_identifier(recommendation.channel_url)
            if channel_id:
                raw_payload["channelId"] = channel_id
        view_count_numeric = self._parse_count_text(recommendation.view_count_text)
        if view_count_numeric is not None:
            raw_payload["viewCount"] = view_count_numeric
        raw_payload.setdefault("badges", list(recommendation.badges))
        raw_payload.setdefault("publishedTimeText", recommendation.published_time_text)
        raw_payload.setdefault("viewCountText", recommendation.view_count_text)
        raw_payload.setdefault("channelName", recommendation.channel_name)
        raw_payload.setdefault("channelUrl", recommendation.channel_url)
        raw_payload.setdefault("watchUrl", recommendation.watch_url)
        raw_payload.setdefault("title", recommendation.title)
        if recommendation.duration_text:
            raw_payload.setdefault("durationText", recommendation.duration_text)

        recommendation.raw_payload = raw_payload

        return HomeVideoCandidate(
            video_id=recommendation.video_id,
            title=recommendation.title,
            watch_url=recommendation.watch_url,
            channel_name=recommendation.channel_name,
            channel_url=recommendation.channel_url,
            description=recommendation.description_snippet,
            badges=list(recommendation.badges),
            published_time_text=recommendation.published_time_text,
            view_count_text=recommendation.view_count_text,
            raw_payload=raw_payload,
        )

    def _persist_recommendations(self, recommendations: Sequence[HomeRecommendation]) -> int:
        if not self.postgres_url:
            self.logger.debug("POSTGRES_URL not configured; skipping home recommendations persistence.")
            return 0

        if not recommendations:
            return 0

        records: List[Dict[str, Any]] = []
        channels: Dict[str, Dict[str, Optional[str]]] = {}
        status_map: Dict[str, Tuple[str, Optional[str]]] = {}
        video_ids_for_lookup: Set[str] = set()
        video_payload_map: Dict[str, Dict[str, Any]] = {}
        mapping_items: List[Dict[str, Any]] = []

        discovered_at_base = datetime.now(timezone.utc)
        run_marker = discovered_at_base.isoformat()

        for index, recommendation in enumerate(recommendations, start=1):
            video_id = (recommendation.video_id or "").strip()
            if not video_id:
                continue

            # Only pre-write statuses for trust policy results.
            # Non-trust items must be decided by the LLM (do not mark SKIPPED heuristically).
            trusted_set = set(getattr(self, "_auto_trusted_video_ids", set()) or set())
            rejected_set = set(getattr(self, "_auto_rejected_video_ids", set()) or set())
            if video_id in trusted_set:
                status_map[video_id] = ("SELECTED", None)
            elif video_id in rejected_set:
                status_map[video_id] = ("REJECTED", "UNTRUSTED_CHANNEL")
            # else: leave for LLM decision (no heuristic SKIPPED)

            channel_id = (
                str(recommendation.raw_payload.get("channelId") or "").strip()
                or self._extract_channel_identifier(recommendation.channel_url)
            )
            if not channel_id:
                self.logger.debug(
                    "Skipping recommendation %s because channel identifier is missing.",
                    video_id,
                )
                continue

            channel_name = recommendation.channel_name or recommendation.raw_payload.get("channelName")
            channel_url = recommendation.channel_url or recommendation.raw_payload.get("channelUrl")
            channel_record = channels.setdefault(
                channel_id,
                {
                    "name": channel_name,
                    "url": channel_url,
                    "is_subscribed": recommendation.channel_follow_status,
                },
            )
            if channel_name and not channel_record.get("name"):
                channel_record["name"] = channel_name
            if channel_url and not channel_record.get("url"):
                channel_record["url"] = channel_url
            if recommendation.channel_follow_status is not None:
                channel_record["is_subscribed"] = recommendation.channel_follow_status

            video_ids_for_lookup.add(video_id)

            # Derive a best-available description so initial video upsert stores it.
            description_value: Optional[str] = None
            try:
                rp = recommendation.raw_payload or {}
                ra = rp.get("rapidapi") or {}
                if isinstance(ra, dict):
                    # Prefer top-level RapidAPI 'description' or 'shortDescription'
                    for _k in ("description", "shortDescription"):
                        _v = ra.get(_k)
                        if isinstance(_v, str) and _v.strip():
                            description_value = _v.strip()
                            break
                    # Fallback to nested videoDetails.*Description
                    if description_value is None:
                        vd = ra.get("videoDetails") or {}
                        if isinstance(vd, dict):
                            for _k in ("shortDescription", "description"):
                                _v = vd.get(_k)
                                if isinstance(_v, str) and _v.strip():
                                    description_value = _v.strip()
                                    break
                # Final fallback to the on-card snippet if available
                if description_value is None and isinstance(recommendation.description_snippet, str):
                    description_value = recommendation.description_snippet.strip() or None
            except Exception:
                description_value = description_value or None

            video_payload_map[video_id] = {
                "yt_video_id": video_id,
                "yt_channel_id": channel_id,
                "title": recommendation.title or video_id,
                "watch_url": recommendation.watch_url
                or f"https://www.youtube.com/watch?v={video_id}",
                "description": description_value,
                "duration_text": recommendation.duration_text,
                "raw_payload": recommendation.raw_payload,
                "feed_type": self.FEED_TYPE,
            }

            context: Dict[str, Any] = {
                "title": recommendation.title,
                "watch_url": recommendation.watch_url,
                "channel_name": channel_name,
                "channel_url": channel_url,
                "badges": list(recommendation.badges),
                "view_count_text": recommendation.view_count_text,
                "published_time_text": recommendation.published_time_text,
                "description_snippet": recommendation.description_snippet,
                "skip_reason": recommendation.skip_reason,
                "selected_status": recommendation.selected_status,
                "ai_relevance_score": recommendation.ai_relevance_score,
                "trend_probability": recommendation.trend_probability,
                "follow_recommendation_score": recommendation.follow_recommendation_score,
                "metadata": dict(recommendation.metadata),
                "raw_payload": recommendation.raw_payload,
                "home_run_started_at": run_marker,
                "home_rank_position": index,
            }

            view_count_value: Optional[int] = None
            raw_view_count = recommendation.raw_payload.get("viewCount")
            if isinstance(raw_view_count, (int, float)):
                view_count_value = int(raw_view_count)
            elif isinstance(raw_view_count, str):
                view_count_value = PostgresStorage._parse_view_count(raw_view_count)
            elif recommendation.view_count_text:
                view_count_value = PostgresStorage._parse_view_count(recommendation.view_count_text)
            # Surface numeric view_count into the context so downstream LLM always sees it even if videos.view_count isn't updated yet.
            if view_count_value is not None:
                context["view_count"] = view_count_value

            duration_seconds = PostgresStorage._parse_duration_seconds(recommendation.duration_text)
            like_count_value = recommendation.raw_payload.get("likeCount")
            if isinstance(like_count_value, str):
                like_count_value = PostgresStorage._parse_view_count(like_count_value)
            comment_count_value = recommendation.raw_payload.get("commentCount")
            if isinstance(comment_count_value, str):
                comment_count_value = PostgresStorage._parse_view_count(comment_count_value)

            channel_name_value = channel_record.get("name") or channel_name
            channel_url_value = channel_record.get("url") or channel_url
            is_live_flag = any((badge or "").upper() == "LIVE" for badge in recommendation.badges)

            discovered_at = discovered_at_base + timedelta(milliseconds=index)
            records.append(
                {
                    "yt_video_id": video_id,
                    "yt_channel_id": channel_id,
                    "discovered_at": discovered_at,
                    "surface": self.SURFACE,
                    "feed_type": self.FEED_TYPE,
                    "rank_position": index,
                    "watch_url": recommendation.watch_url,
                    "title": recommendation.title,
                    "channel_name": channel_name_value,
                    "channel_url": channel_url_value,
                    "duration_sec": duration_seconds,
                    "view_count": view_count_value,
                    "like_count": like_count_value,
                    "comment_count": comment_count_value,
                    "is_live": is_live_flag,
                    "thumbnail_url": recommendation.thumbnail_url,
                    "raw_payload": recommendation.raw_payload,
                    "context": context,
                    "created_at": discovered_at,
                    "updated_at": discovered_at,
                }
            )
            self.logger.debug(
                "Prepared home recommendation payload: video_id=%s watch_url=%s context_contains_watch=%s surface=%s discovered_at=%s",
                video_id,
                recommendation.watch_url,
                bool(context.get("watch_url")),
                self.SURFACE,
                discovered_at.isoformat(),
            )

        self._last_home_run_marker = run_marker

        # Buffer analytics mapping rows (attach run_id after ingestion_runs row is available)
        self._home_run_mapping_buffer = []
        for index, recommendation in enumerate(recommendations, start=1):
            try:
                vid = (recommendation.video_id or "").strip()
                if not vid:
                    continue
                # Shorts are filtered earlier; keep defensive flag from payload
                try:
                    is_short_flag = bool((recommendation.raw_payload or {}).get("isShort"))
                except Exception:
                    is_short_flag = False
                collected_at = discovered_at_base + timedelta(milliseconds=index)
                self._home_run_mapping_buffer.append(
                    {
                        "yt_video_id": vid,
                        "surface": self.SURFACE,
                        "rank_position": index,
                        "is_short": is_short_flag,
                        "collected_at": collected_at,
                        "context": {"home_run_started_at": run_marker},
                    }
                )
            except Exception:
                # best-effort; continue
                continue
        try:
            self.logger.info("home_run_items.buffered count=%d", len(self._home_run_mapping_buffer))
        except Exception:
            pass

        status_updates: List[Tuple[str, str, Optional[str]]] = [
            (video_id, status, reason)
            for video_id, (status, reason) in status_map.items()
        ]

        if not records:
            # Only auto-write SELECTED/SKIPPED for classic HOME surface; AI_FILTERED defers to manual confirmation.
            if status_updates and str(self.SURFACE).upper() == "HOME":
                status_storage = PostgresStorage(self.postgres_url)
                try:
                    status_storage.update_video_statuses(status_updates)
                except Exception:
                    self.logger.exception("Failed to update video statuses for home recommendations.")
                finally:
                    status_storage.close()
            return 0

        storage = PostgresStorage(self.postgres_url)
        persisted = 0
        try:
            # Fallback DB enrichment when RapidAPI is unavailable (e.g., 429/quota):
            # - Merge description from descriptionSnippet or any available rapidapi fields (if present)
            # - Improve view_count using parsed text (supports lakh/crore) without lowering existing DB values
            try:
                conn2 = storage._ensure_conn()
                fallback_updates: List[Tuple[Optional[str], Optional[int], str]] = []
                for recommendation in recommendations:
                    vid2 = (recommendation.video_id or "").strip()
                    if not vid2:
                        continue
                    # Derive description fallback (mirror earlier derivation)
                    desc_fallback: Optional[str] = None
                    try:
                        rp2 = recommendation.raw_payload or {}
                        ra2 = rp2.get("rapidapi") or {}
                        if isinstance(ra2, dict):
                            for _k in ("description", "shortDescription"):
                                _v = ra2.get(_k)
                                if isinstance(_v, str) and _v.strip():
                                    desc_fallback = _v.strip()
                                    break
                            if desc_fallback is None:
                                vd2 = ra2.get("videoDetails") or {}
                                if isinstance(vd2, dict):
                                    for _k in ("shortDescription", "description"):
                                        _v = vd2.get(_k)
                                        if isinstance(_v, str) and _v.strip():
                                            desc_fallback = _v.strip()
                                            break
                        if desc_fallback is None and isinstance(recommendation.description_snippet, str):
                            t = recommendation.description_snippet.strip()
                            desc_fallback = t if t else None
                    except Exception:
                        desc_fallback = desc_fallback or None

                    # Derive numeric view_count fallback
                    vc_fallback: Optional[int] = None
                    raw_vc2 = (recommendation.raw_payload or {}).get("viewCount")
                    if isinstance(raw_vc2, (int, float)):
                        vc_fallback = int(raw_vc2)
                    elif isinstance(raw_vc2, str):
                        vc_fallback = PostgresStorage._parse_view_count(raw_vc2)
                    if vc_fallback is None and recommendation.view_count_text:
                        vc_fallback = PostgresStorage._parse_view_count(recommendation.view_count_text)

                    if desc_fallback is not None or vc_fallback is not None:
                        fallback_updates.append((desc_fallback, vc_fallback, vid2))

                if fallback_updates:
                    with conn2.cursor() as cur2:
                        cur2.executemany(
                            """
                            UPDATE videos
                            SET
                                description = COALESCE(%s, description),
                                view_count = GREATEST(COALESCE(%s, view_count), view_count),
                                updated_at = NOW()
                            WHERE yt_video_id = %s
                            """,
                            fallback_updates,
                        )
                    conn2.commit()
            except Exception:
                # Best-effort; do not fail persistence if fallback merge fails
                pass

            for channel_id, channel_info in channels.items():
                try:
                    storage.upsert_channel(
                        yt_channel_id=channel_id,
                        name=channel_info.get("name"),
                        canonical_url=channel_info.get("url"),
                        handle=None,
                        subscriber_text=None,
                        is_subscribed=channel_info.get("is_subscribed"),
                    )
                except Exception:
                    self.logger.exception("Failed to upsert channel %s", channel_id)

            # PORT FIX (team defect #18): NEW = not in the DB before this run (read in collect()
            # before enrichment inserted rows). None when that read did not happen: the team's
            # own "not in the DB now" is used, as before.
            _pre_run_existing = getattr(self, "_pre_run_existing_video_ids", None)
            new_before_run: Optional[Set[str]] = (
                set(video_ids_for_lookup) - set(_pre_run_existing) if _pre_run_existing is not None else None
            )

            # Plan channel About scraping only for channels whose videos are NEW to the system.
            # Defer actual scraping until after the Playwright context is closed to avoid profile lock conflicts.
            try:
                if channels:
                    # Compute new video ids for this run (not present in DB)
                    new_video_ids_for_scrape: Set[str] = set()
                    try:
                        if video_ids_for_lookup:
                            existing_video_ids_pre: Set[str] = set()
                            try:
                                existing_video_ids_pre = storage.get_existing_video_ids(tuple(video_ids_for_lookup))
                            except Exception:
                                pass
                            new_video_ids_for_scrape = set(video_ids_for_lookup) - set(existing_video_ids_pre)
                    except Exception:
                        new_video_ids_for_scrape = set()
                    if new_before_run is not None:  # PORT FIX (team defect #18)
                        new_video_ids_for_scrape = set(new_before_run)

                    # Map new videos -> channel ids
                    channels_to_scrape: Set[str] = set()
                    for _vid in new_video_ids_for_scrape:
                        payload = video_payload_map.get(_vid)
                        if payload:
                            ch_id = (payload.get("yt_channel_id") or "").strip()
                            if ch_id:
                                channels_to_scrape.add(ch_id)

                    # Additionally, schedule channels from this batch that are missing profile details in DB
                    try:
                        all_batch_channel_ids: List[str] = [cid for cid in channels.keys() if isinstance(cid, str) and cid.strip()]
                        channels_missing_details: Set[str] = set()
                        if all_batch_channel_ids:
                            conn_chk = storage._ensure_conn()
                            with conn_chk.cursor() as cur_chk:
                                # Discover available columns to build a portable WHERE clause
                                cur_chk.execute(
                                    """
                                    SELECT column_name
                                    FROM information_schema.columns
                                    WHERE table_schema = 'public' AND table_name = 'channels'
                                    """
                                )
                                col_rows = cur_chk.fetchall() or []
                                colset = {str(r[0]) for r in col_rows}
                                # Build conditions for "missing details"
                                conds: List[str] = []
                                if "description" in colset:
                                    conds.append("COALESCE(description, '') = ''")
                                if "subscribers_text" in colset:
                                    conds.append("COALESCE(subscribers_text, '') = ''")
                                if "thumbnail_url" in colset:
                                    conds.append("COALESCE(thumbnail_url, '') = ''")
                                if "videos_count" in colset:
                                    conds.append("(videos_count IS NULL OR videos_count = 0)")
                                if "total_views" in colset:
                                    conds.append("total_views IS NULL")
                                if "joined_date" in colset:
                                    conds.append("joined_date IS NULL")
                                # If none of the extended columns exist, skip this probe
                                if conds:
                                    placeholders = ", ".join(["%s"] * len(all_batch_channel_ids))
                                    where_missing = " OR ".join(conds)
                                    sql = f"""
                                        SELECT yt_channel_id
                                        FROM channels
                                        WHERE yt_channel_id IN ({placeholders})
                                          AND ({where_missing})
                                    """
                                    cur_chk.execute(sql, all_batch_channel_ids)
                                    rows_miss = cur_chk.fetchall() or []
                                    channels_missing_details = { ((row["yt_channel_id"] if isinstance(row, dict) else row[0]) or "").strip() for row in rows_miss if row }
                        # Union sets for final scrape list
                        final_to_scrape = set(channels_to_scrape) | set(channels_missing_details)
                        try:
                            self.logger.info(
                                "Channel scrape planned: new_video_channels=%d missing_profile_channels=%d total=%d",
                                len(channels_to_scrape), len(channels_missing_details), len(final_to_scrape)
                            )
                        except Exception:
                            pass
                    except Exception:
                        # If probe fails, fall back to new-video channels only
                        final_to_scrape = set(channels_to_scrape)

                    # Save for post-run scheduling (avoid Playwright ProcessSingleton lock)
                    self._pending_channels_to_scrape = list(final_to_scrape)
            except Exception as scrape_exc:
                self.logger.exception("Channel scraping planning failed after home channel upserts: %s", scrape_exc)
            # Summary stats for this collection batch
            try:
                existing_ids_for_counts = set(existing_video_ids_pre) if 'existing_video_ids_pre' in locals() and existing_video_ids_pre else set()
            except Exception:
                existing_ids_for_counts = set()
            if new_before_run is not None:  # PORT FIX (team defect #18)
                existing_ids_for_counts = set(video_ids_for_lookup) - new_before_run
            # Surface existing count to run-level tracker via instance field
            try:
                self._last_existing_count = len(existing_ids_for_counts)
            except Exception:
                self._last_existing_count = 0
            try:
                total_collected_count = len(video_ids_for_lookup)
                already_in_db_count = len(existing_ids_for_counts)
                new_llm_input_count = max(total_collected_count - already_in_db_count, 0)
                self.logger.info(
                    "Home run summary total_collected=%d already_in_db=%d new_llm_input=%d",
                    total_collected_count,
                    already_in_db_count,
                    new_llm_input_count,
                )
            except Exception:
                pass

            # home_run_items insertion deferred until run completion to attach ingestion_runs.id

            existing_video_ids: Set[str] = set()
            if video_ids_for_lookup:
                try:
                    existing_video_ids = storage.get_existing_video_ids(tuple(video_ids_for_lookup))
                except Exception as lookup_exc:
                    self.logger.warning(
                        "Failed to resolve existing videos for home recommendations: %s",
                        lookup_exc,
                    )

            missing_video_ids = video_ids_for_lookup - existing_video_ids
            # PORT FIX (team defect #18): missing_video_ids still drives the placeholder insert
            # below; NEW (status scope, tracker, auto-select, prefetch) is new_ids_this_run.
            new_ids_this_run: Set[str] = set(new_before_run) if new_before_run is not None else set(missing_video_ids)
            # Track which videos were NEW to the system prior to upsert; used to scope AI_FILTERED status updates.
            try:
                self._last_new_video_ids = set(new_ids_this_run)
            except Exception:
                self._last_new_video_ids = set()
            if missing_video_ids:
                video_payloads = [
                    video_payload_map[video_id]
                    for video_id in missing_video_ids
                    if video_id in video_payload_map
                ]
                if video_payloads:
                    # Ensure placeholder channel rows exist before video insert (FK constraint)
                    try:
                        _all_cids2 = list({(vp.get("yt_channel_id") or "").strip() for vp in video_payloads} - {""})
                        if _all_cids2:
                            storage.ensure_channels_exist(_all_cids2)
                    except Exception:
                        pass
                    try:
                        storage.upsert_videos(video_payloads)
                    except Exception as video_exc:
                        self.logger.exception(
                            "Failed to insert placeholder videos for home recommendations."
                        )
                    else:
                        try:
                            existing_video_ids.update(
                                storage.get_existing_video_ids(tuple(missing_video_ids))
                            )
                        except Exception as verify_exc:
                            self.logger.warning(
                                "Failed to verify placeholder video inserts: %s",
                                verify_exc,
                            )

            # home_run_items insertion deferred until run completion to attach ingestion_runs.id

            # Limit recommendations insert to first-seen only (system-wide)
            existing_rec_ids: Set[str] = set()
            try:
                if video_ids_for_lookup:
                    existing_rec_ids = storage.get_existing_recommended_video_ids(tuple(video_ids_for_lookup))
            except Exception:
                existing_rec_ids = set()

            first_seen_ids = set(video_ids_for_lookup) - set(existing_rec_ids)
            records_to_persist = [
                record
                for record in records
                if (record["yt_video_id"] in existing_video_ids) and (record["yt_video_id"] in first_seen_ids)
            ]
            if not records_to_persist:
                self.logger.debug(
                    "No first-seen home recommendations to persist for this run."
                )
                # IMPORTANT (HOME): Do not bulk SKIP previously known videos without LLM decisions.
                # Only apply heuristic status updates to NEW videos (if any) and only attach trust reasons to those NEW items.
                if status_updates:
                    try:
                        surface_upper = str(self.SURFACE).upper()
                        if surface_upper == "HOME":
                            allowed_ids = set(new_ids_this_run or [])  # PORT FIX (team defect #18)
                            if allowed_ids:
                                filtered_updates = [
                                    (vid, status, reason)
                                    for (vid, status, reason) in status_updates
                                    if vid in allowed_ids
                                ]
                                if filtered_updates:
                                    storage.update_video_statuses(filtered_updates)
                                    # Trust tagging only for NEW items
                                    try:
                                        trusted_ids = sorted([
                                            vid for vid in (getattr(self, "_auto_trusted_video_ids", set()) or set())
                                            if vid and vid in allowed_ids
                                        ])
                                        if trusted_ids:
                                            storage.set_videos_reason(trusted_ids, "TRUSTED_VIDEO")
                                            try:
                                                storage.add_video_tags(trusted_ids, ["TRUSTED_VIDEO"])
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                                    try:
                                        rejected_ids = sorted([
                                            vid for vid in (getattr(self, "_auto_rejected_video_ids", set()) or set())
                                            if vid and vid in allowed_ids
                                        ])
                                        if rejected_ids:
                                            storage.set_videos_reason(rejected_ids, "UNTRUSTED_CHANNEL")
                                            try:
                                                storage.add_video_tags(rejected_ids, ["UNTRUSTED_VIDEO"])
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                        else:
                            # For AI_FILTERED runs, do not auto-write statuses (keep NEW)
                            surface_upper = str(self.SURFACE).upper()
                            if surface_upper != "AI_FILTERED":
                                storage.update_video_statuses(status_updates)
                    except Exception:
                        self.logger.exception("Failed to update video statuses for home recommendations.")
                return 0

            try:
                storage.upsert_home_recommendations(records_to_persist)
                persisted = len(records_to_persist)
            except Exception:
                self.logger.exception("Failed to upsert home recommendations records.")
            # Only auto-write SELECTED/SKIPPED for classic HOME surface; AI_FILTERED defers to manual confirmation.
            if status_updates and str(self.SURFACE).upper() == "HOME":
                try:
                    # Restrict heuristic status updates to NEW videos only (those inserted this run)
                    allowed_ids = set(new_ids_this_run or [])  # PORT FIX (team defect #18)
                    filtered_updates = [
                        (vid, status, reason)
                        for (vid, status, reason) in status_updates
                        if vid in allowed_ids
                    ]
                    if filtered_updates:
                        storage.update_video_statuses(filtered_updates)
                        # Attach reasons/tags for trust policy only for NEW videos
                        try:
                            trusted_ids = sorted([
                                vid for vid in (getattr(self, "_auto_trusted_video_ids", set()) or set())
                                if vid and vid in allowed_ids
                            ])
                            if trusted_ids:
                                storage.set_videos_reason(trusted_ids, "TRUSTED_VIDEO")
                                try:
                                    storage.add_video_tags(trusted_ids, ["TRUSTED_VIDEO"])
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        try:
                            rejected_ids = sorted([
                                vid for vid in (getattr(self, "_auto_rejected_video_ids", set()) or set())
                                if vid and vid in allowed_ids
                            ])
                            if rejected_ids:
                                storage.set_videos_reason(rejected_ids, "UNTRUSTED_CHANNEL")
                                try:
                                    storage.add_video_tags(rejected_ids, ["UNTRUSTED_VIDEO"])
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    self.logger.exception("Failed to update video statuses for home recommendations.")
            # (mapping rows already inserted early)
        finally:
            storage.close()
        return persisted

    def _schedule_channel_scrape(self) -> None:
        """
        Execute (or schedule) channel scraping for channels accumulated in _pending_channels_to_scrape.
        Runs after the collector's Playwright context is closed to avoid profile singleton lock.
        """
        try:
            ids = list(dict.fromkeys(self._pending_channels_to_scrape or []))
        except Exception:
            ids = []
        if not ids:
            return

        def _scrape_and_update(ids_list: List[str]) -> None:
            # Legacy Playwright-based channel scraping is disabled for HOME/AI_FILTERED:
            # det = scrape_channel_details(ids_list)
            try:
                from src.services.rapidapi_channel_client import get_channel_details_sync  # type: ignore
            except Exception:
                self.logger.exception("RapidAPI channel client unavailable")
                return

            if not self.postgres_url:
                return

            # Open storage once for all updates
            try:
                storage_local = PostgresStorage(self.postgres_url)
            except Exception as e:
                self.logger.exception("Storage init failed: %s", e)
                return

            def _to_int(val: Any) -> Optional[int]:
                try:
                    if val is None:
                        return None
                    if isinstance(val, (int, float)):
                        return int(val)
                    s = str(val).strip().replace(",", "")
                    if not s:
                        return None
                    import re as _re
                    m = _re.match(r"^([\d.]+)\s*([kmb])?$", s.lower())
                    if m:
                        x = float(m.group(1))
                        suf = m.group(2)
                        mult = 1
                        if suf == "k":
                            mult = 1_000
                        elif suf == "m":
                            mult = 1_000_000
                        elif suf == "b":
                            mult = 1_000_000_000
                        return int(x * mult)
                    return int(float(s))
                except Exception:
                    return None

            def _pick_thumb_url(d: Dict[str, Any]) -> Optional[str]:
                v = d.get("avatar") or d.get("image") or d.get("thumbnail") or d.get("thumbnails")
                if isinstance(v, str) and v.strip():
                    return v.strip()
                if isinstance(v, dict):
                    u = v.get("url")
                    if isinstance(u, str) and u.strip():
                        return u.strip()
                    lst = v.get("thumbnails") or v.get("images")
                    if isinstance(lst, list):
                        for it in lst:
                            u2 = (it.get("url") if isinstance(it, dict) else None)
                            if isinstance(u2, str) and u2.strip():
                                return u2.strip()
                if isinstance(v, list):
                    for it in v:
                        u3 = (it.get("url") if isinstance(it, dict) else None)
                        if isinstance(u3, str) and u3.strip():
                            return u3.strip()
                return None

            try:
                items: List[Dict[str, Any]] = []
                for cid in ids_list:
                    cid_str = (cid or "").strip()
                    if not cid_str:
                        continue

                    res = get_channel_details_sync(cid_str)
                    if not isinstance(res, dict) or not bool(res.get("ok")):
                        try:
                            self.logger.warning("RapidAPI channel fetch failed for %s: %s", cid_str, res.get("error"))
                        except Exception:
                            pass
                        continue

                    data = res.get("data") or {}
                    # RapidAPI /channel and /channel/home responses place channel attributes under data.meta
                    # Fallback to root for legacy or alternate endpoints.
                    meta = data.get("meta") if isinstance(data, dict) else None
                    src = meta if isinstance(meta, dict) else data
                    cid_effective = (str(src.get("channelId") or data.get("channelId") or cid_str).strip() or cid_str)

                    name = (src.get("title") or src.get("name") or src.get("channelTitle") or "").strip() or None
                    handle = (src.get("handle") or src.get("channelHandle") or "").strip() or None
                    thumb = _pick_thumb_url(src)
                    desc = (src.get("description") or "").strip() or None

                    subscribers_text = (src.get("subscriberCountText") or src.get("subscribersText") or None)
                    subscribers_count = _to_int(src.get("subscriberCount") or src.get("subscribers"))
                    videos_count = _to_int(src.get("videoCount") or src.get("videosCount"))
                    # Robust channel total views extraction:
                    # Prefer values under meta (src), but also check common locations inside the full payload.
                    total_views: Optional[int] = None
                    try:
                        candidates = [
                            src.get("viewCount"),
                            src.get("views"),
                            (data.get("meta") or {}).get("viewCount") if isinstance(data, dict) else None,
                            (data.get("meta") or {}).get("views") if isinstance(data, dict) else None,
                            (data.get("about") or {}).get("views") if isinstance(data, dict) else None,
                            ((data.get("about") or {}).get("stats") or {}).get("views") if isinstance(data, dict) else None,
                            ((data.get("about") or {}).get("stats") or {}).get("viewCount") if isinstance(data, dict) else None,
                        ]
                        for cand in candidates:
                            val = _to_int(cand)
                            if val is not None:
                                total_views = val
                                break
                    except Exception:
                        total_views = _to_int(src.get("views"))

                    joined_iso: Optional[str] = None
                    for k in ("joinedDate", "joinedDateIso", "joinedDateISO", "joinedAt"):
                        v = src.get(k)
                        if isinstance(v, str) and v.strip():
                            joined_iso = v.strip()
                            break

                    channel_url = (src.get("canonicalUrl") or src.get("channelUrl") or None)
                    if not channel_url:
                        if handle and handle.startswith("@"):
                            channel_url = f"https://www.youtube.com/{handle}"
                        else:
                            channel_url = f"https://www.youtube.com/channel/{cid_effective}"

                    # Upsert core channel row (name/url/handle/subscribers/thumbnail/description)
                    try:
                        storage_local.upsert_channel(
                            yt_channel_id=cid_effective,
                            name=name,
                            canonical_url=channel_url,
                            handle=handle,
                            subscriber_text=subscribers_text,
                            is_subscribed=None,
                            thumbnail_url=thumb,
                            description=desc,
                        )
                    except Exception:
                        self.logger.exception("upsert_channel failed for %s", cid_str)

                    # Accumulate extended details for bulk update
                    items.append(
                        {
                            "channelId": cid_effective,
                            "channelUrl": channel_url,
                            "channelName": name,
                            "handle": handle,
                            "description": desc,
                            "country": data.get("country"),
                            "videosCount": videos_count,
                            "subscribersText": subscribers_text,
                            "subscribersCount": subscribers_count,
                            "joinedDateISO": joined_iso,
                            "views": total_views,
                        }
                    )

                if items:
                    try:
                        storage_local.update_channel_details_bulk(items)
                        self.logger.info(
                            "RapidAPI channel details updated for %d channel(s) after %s ingestion.",
                            len(items),
                            self.SURFACE,
                        )
                    except Exception as upd_exc:
                        self.logger.exception("Failed to persist RapidAPI channel details: %s", upd_exc)
            finally:
                try:
                    storage_local.close()
                except Exception:
                    pass

        try:
            # If we're in an event loop (FastAPI/uvicorn), offload to a separate thread
            asyncio.get_running_loop()
            threading.Thread(target=_scrape_and_update, args=(ids,), daemon=True).start()
        except RuntimeError:
            # No running loop; safe to run inline synchronously
            _scrape_and_update(ids)
        finally:
            # Clear pending list to avoid repeated attempts
            self._pending_channels_to_scrape = []

    def _write_snapshot(self, recommendations: Sequence[HomeRecommendation]) -> None:
        # Legacy path (back-compat)
        try:
            self.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "count": len(recommendations),
            "videos": [rec.as_dict() for rec in recommendations],
        }
        # Write legacy single-file snapshot if possible (non-blocking)
        try:
            with self.snapshot_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
        except Exception:
            pass

        # Daily JSON snapshot + once-per-process S3 uploader
        global _HRS_S3_ATTEMPTED
        if not _HRS_S3_ATTEMPTED:
            try:
                _maybe_upload_previous_home_snapshot_to_s3()
            except Exception:
                pass
            _HRS_S3_ATTEMPTED = True
        try:
            daily_path = _home_snapshot_daily_json_path()
            Path(Path(daily_path).parent).mkdir(parents=True, exist_ok=True)
        except Exception:
            daily_path = Path(_home_snapshot_daily_json_path()).name
        try:
            with open(daily_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _append_log(self, recommendations: Sequence[HomeRecommendation]) -> None:
        # Daily log: logs/home_recommendations/{YYYY-MM-DD}.log
        try:
            self._daily_log_dir.mkdir(parents=True, exist_ok=True)
            daily_path = self._daily_log_dir / f"{date.today().isoformat()}.log"
            record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "count": len(recommendations),
                "videos": [rec.as_dict() for rec in recommendations],
            }
            with daily_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False))
                handle.write("\n")
        except Exception:
            pass

        # Structured JSONL for ingestion
        try:
            _home_recs_jsonl_log({
                "event": "home.run.snapshot",
                "count": len(recommendations),
                # keep payload summary small: only videoIds
                "videoIds": [ (rec.video_id or "").strip() for rec in recommendations if getattr(rec, "video_id", None) ],
            })
        except Exception:
            pass

    def _ensure_context_ready(self) -> None:
        if not self.persistent_context_dir.exists():
            raise FileNotFoundError(
                f"Persistent context directory {self.persistent_context_dir} does not exist. "
                "Run the login bootstrap to generate the authenticated profile."
            )

    def _scroll_once(self, page: Page) -> bool:
        """
        Scroll the page to trigger lazy loading of more home cards.
        Returns True if page height increased (more content loaded), else False.
        Strategy:
          - Scroll to bottom (scrollTo with documentElement.scrollHeight)
          - Wait configured delay
          - If no growth, nudge slightly and wait a short jitter to re-trigger loading
        """
        try:
            previous_height = page.evaluate("() => document.documentElement.scrollHeight")
            # Scroll to bottom to force load
            page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
            page.wait_for_timeout(self.scroll_delay_ms)
            current_height = page.evaluate("() => document.documentElement.scrollHeight")
            if current_height > previous_height:
                return True
            # Nudge: small extra scroll to trigger any pending lazy-loaders
            try:
                page.evaluate("() => window.scrollBy(0, Math.floor(window.innerHeight * 0.5))")
            except Exception:
                pass
            page.wait_for_timeout(max(500, min(self.scroll_delay_ms, 1500)))
            newer_height = page.evaluate("() => document.documentElement.scrollHeight")
            return newer_height > previous_height
        except Exception:
            return False

    def _humanized_delay(self, page: Page, base_ms: Optional[int] = None) -> None:
        jitter = self.random.randint(self.humanize_min_ms, self.humanize_max_ms)
        wait_ms = (base_ms or 0) + jitter
        page.wait_for_timeout(wait_ms)

    def _save_fullpage_screenshot(self, page: Page) -> None:
        """
        Best-effort full-page screenshot to a timestamped file when enabled.
        Path pattern: {baseDir}/{SURFACE}_{YYYYMMDD_HHMMSS}.png
        If environment variable SCREENSHOT_S3_BUCKET is set, the screenshot will be uploaded to S3
        using key: {SCREENSHOT_S3_PREFIX or 'screenshots'}/{SURFACE}_{YYYYMMDD_HHMMSS}.png instead of
        saving locally. Fallback to local save if S3 upload fails.
        """
        if not getattr(self, "screenshot_enabled", False):
            return
        try:
            # Build filename and common identifiers
            surface = str(getattr(self, "SURFACE", "HOME")).upper()
            ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            filename = f"{surface}_{ts}.png"
            bucket = os.getenv("SCREENSHOT_S3_BUCKET")
            if bucket:
                # Attempt S3 upload
                region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
                prefix = (os.getenv("SCREENSHOT_S3_PREFIX") or "screenshots").strip("/")
                s3_key = f"{prefix}/{filename}"
                try:
                    # Capture to memory
                    data: bytes = page.screenshot(full_page=True)
                    # Lazy import boto3
                    import boto3  # type: ignore
                    s3_client = boto3.client("s3", region_name=region) if region else boto3.client("s3")
                    extra_args = {"ContentType": "image/png"}
                    # Avoid ACL by default (bucket policy should manage ownership). If SCREENSHOT_S3_ACL is set, use it.
                    acl = os.getenv("SCREENSHOT_S3_ACL")
                    if acl:
                        extra_args["ACL"] = acl
                    # Use put_object with bytes body
                    s3_client.put_object(Bucket=bucket, Key=s3_key, Body=data, **extra_args)
                    try:
                        self.logger.info("Uploaded full-page screenshot to s3://%s/%s", bucket, s3_key)
                    except Exception:
                        pass
                    return
                except Exception:
                    # Fall back to local save on any failure
                    try:
                        self.logger.debug("S3 upload failed; falling back to local save.", exc_info=True)
                    except Exception:
                        pass

            # Local save path fallback or when S3 not configured
            out_dir: Path = getattr(self, "screenshot_dir", self._resolve_path("logs/screenshots"))
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / filename
            page.screenshot(path=str(out_path), full_page=True)
            try:
                self.logger.info("Saved full-page screenshot locally: %s", out_path)
            except Exception:
                pass
        except Exception:
            # Do not raise; screenshots are non-critical
            try:
                self.logger.debug("Full-page screenshot capture failed.", exc_info=True)
            except Exception:
                pass

    @staticmethod
    def _extract_video_id(href: str) -> Optional[str]:
        if not href:
            return None
        if href.startswith("/watch"):
            parsed = urlparse(href)
            return parse_qs(parsed.query).get("v", [None])[0]
        if href.startswith("https://") or href.startswith("http://"):
            parsed = urlparse(href)
            if parsed.path == "/watch":
                return parse_qs(parsed.query).get("v", [None])[0]
            if parsed.path.startswith("/shorts/"):
                return parsed.path.split("/shorts/")[1].split("/")[0]
        if href.startswith("/shorts/"):
            return href.split("/shorts/")[1].split("?")[0]
        return None

    @staticmethod
    def _dismiss_consent(page: Page) -> None:
        selectors = [
            "button:has-text('I agree')",
            "button:has-text('Accept all')",
            "button:has-text('Accept')",
        ]
        for selector in selectors:
            button = page.query_selector(selector)
            if button:
                button.click()
                page.wait_for_timeout(1_000)
                break

    @staticmethod
    def _resolve_path(value: Path | str | None) -> Path:
        if value is None:
            raise ValueError("Path value cannot be None.")
        path = Path(str(value)).expanduser()
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        return path

    @staticmethod
    def _as_bool(value: object, default: bool = True) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        normalized = str(value).strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        return default

    def _load_config(self, path: Path) -> Dict[str, object]:
        raw = path.read_text(encoding="utf-8")
        expanded = _expand_env_placeholders(raw)
        data = safe_load(expanded)
        return data or {}

    def _read_chip_labels(self, page: Page) -> List[str]:
        """
        Extract visible chip labels from the Home chip bar.
        Returns de-duplicated list preserving first-seen casing.
        """
        try:
            result = page.evaluate(
                """
                () => {
                  const host = document.querySelector('ytd-feed-filter-chip-bar-renderer');
                  if (!host) return [];
                  const norm = (s) => String(s || '').replace(/[\s\u00A0]+/g, ' ').trim();
                  const items = [];
                  const chips = host.querySelectorAll("yt-chip-cloud-chip-renderer, button[role='tab']");
                  for (const el of chips) {
                    const txt = norm(el.innerText || el.textContent || '');
                    if (txt) items.push(txt);
                  }
                  return items;
                }
                """
            )
        except Exception:
            return []
        out: List[str] = []
        if isinstance(result, list):
            for it in result:
                try:
                    t = " ".join(str(it).split()).strip()
                except Exception:
                    t = None
                if t:
                    out.append(t)
        seen: Set[str] = set()
        uniq: List[str] = []
        for t in out:
            key = t.lower()
            if key in seen:
                continue
            seen.add(key)
            uniq.append(t)
        return uniq

    @staticmethod
    def _normalize_keywords(raw_keywords: Any) -> List[str]:
        if not raw_keywords:
            return []
        resolved: Iterable[str]
        tokens: List[str] = []

        if isinstance(raw_keywords, list):
            for entry in raw_keywords:
                if isinstance(entry, str):
                    tokens.append(entry)
                elif isinstance(entry, dict):
                    term = entry.get("term")
                    if term:
                        tokens.append(str(term))
        elif isinstance(raw_keywords, dict):
            tokens.extend(str(key) for key in raw_keywords.keys())
        else:
            tokens.append(str(raw_keywords))

        normalized: List[str] = []
        seen: Set[str] = set()
        for token in tokens:
            lowered = token.strip().lower()
            if lowered and lowered not in seen:
                normalized.append(lowered)
                seen.add(lowered)
        return normalized

    @staticmethod
    def _parse_count_text(text: Optional[str]) -> Optional[int]:
        """
        Parse human-readable view counts into integers.
        Supports:
          - 1.2k / 3.4m / 5b
          - 20 lakh / 3.5 crore (Indian numbering)
          - Plain numbers with punctuation
        """
        if not text:
            return None
        s = text.strip().lower()
        if not s:
            return None
        # Remove common noise tokens
        for marker in ("views", "view", "watching", "current", "currently"):
            s = s.replace(marker, "")
        s = s.replace("\xa0", " ").strip()  # collapse non-breaking spaces

        if not s or s in {"no", "none"}:
            return None

        # Handle Indian numbering system
        # e.g., "20 lakh", "3.5 crore"
        try:
            if "lakh" in s:
                m = re.search(r"([\d.,]+)\s*lakh", s)
                if m:
                    num = float(m.group(1).replace(",", ""))
                    return int(num * 100_000)
            if "crore" in s or "cr" in s:
                m = re.search(r"([\d.,]+)\s*(crore|cr)\b", s)
                if m:
                    num = float(m.group(1).replace(",", ""))
                    return int(num * 10_000_000)
        except Exception:
            pass

        # Standard K/M/B suffixes
        m = re.search(r"([\d.,]+)\s*([kmb])\b", s)
        if m:
            number = float(m.group(1).replace(",", ""))
            suffix = m.group(2).lower()
            multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}[suffix]
            return int(number * multiplier)

        # Plain digits fallback
        digits = re.sub(r"[^\d]", "", s)
        return int(digits) if digits else None

    @staticmethod
    def _extract_channel_id_from_card(card) -> Optional[str]:
        attribute_candidates = [
            "data-channel-id",
            "data-ytid",
            "data-entity-id",
            "data-owner-id",
            "data-source-id",
        ]
        for attribute in attribute_candidates:
            try:
                value = card.get_attribute(attribute)
            except Exception:
                value = None
            if value:
                token = value.strip()
                if token:
                    return token
        return None

    @staticmethod
    def _extract_channel_identifier(channel_url: Optional[str]) -> Optional[str]:
        if not channel_url:
            return None
        try:
            parsed = urlparse(channel_url)
            path = parsed.path or channel_url
        except Exception:
            path = channel_url
        path = path.strip("/")
        if not path:
            return None
        segments = path.split("/")
        if segments[0] == "channel" and len(segments) >= 2:
            return segments[1]
        if segments[0].startswith("@"):
            return segments[0]
        return None

    @staticmethod
    def _text_or_none(node, selector: str) -> Optional[str]:
        element = node.query_selector(selector)
        if not element:
            return None
        try:
            text = element.inner_text().strip()
        except Exception:
            return None
        return text or None


def collect_home_recommendations() -> Dict[str, Any]:
    """Wrapper function to collect home recommendations and return result dict."""
    collector = HomeRecommendationsCollector()
    videos = collector.collect()
    return {
        "success": True,
        "count": len(videos),
        "videos": [video.as_dict() for video in videos]
    }

if __name__ == "__main__":
    collector = HomeRecommendationsCollector()
    videos = collector.collect()
    print(json.dumps([video.as_dict() for video in videos], ensure_ascii=False, indent=2))
