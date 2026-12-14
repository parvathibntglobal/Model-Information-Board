from __future__ import annotations

import heapq
import json
import logging
import os
import random
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple, Any

from dotenv import load_dotenv
from playwright.sync_api import BrowserContext, Page, Playwright, TimeoutError as PlaywrightTimeoutError, sync_playwright
from yaml import safe_load
from scripts.sync_subscriptions import scrape_subscriptions

from src.anti_detection import AntiDetectionConfig, AntiDetectionGuard
from src.authentication_recovery import recover_authentication
from src.exceptions import AuthenticationRequiredError
from src.storage import ChannelIngestionState, PostgresStorage
from src.telemetry import IngestionSource, IngestionStatus, RunTracker, build_client_from_config
from src.pipeline_logger import get_logger as _get_pl_logger, log_step as _log_step
from src.browser_lock import browser_profile_lock
from src.credentials_guard import maybe_reset_profile
from src.services.rapidapi_client import RapidAPIClient
from datetime import datetime
from pathlib import Path as _Path
from src.services.channel_id_resolver import ChannelIdResolver, is_uc_id

# PORT FIX (2026-12-14): two methods log through a module `logger` that was
# never defined (ruff F821). Both calls sit in `try/except Exception: pass`,
# so the NameError was swallowed and the line never logged.
logger = logging.getLogger("yt.subscriptions")

ENV_VAR_PATTERN = re.compile(r"\$\{([^}:]+)(?::-(.+?))?\}")

# ------------------------------
# Daily JSONL + S3 helpers (Subscriptions run logs)
# ------------------------------
from datetime import date, timedelta

_SUBS_S3_ATTEMPTED = False  # ensure S3 upload of yesterday's daily JSONL is attempted once per process


def _subs_day() -> str:
    return date.today().isoformat()


def _subs_base_dir() -> str:
    # Env override; default logs/subscriptions
    base = (os.getenv("SUBSCRIPTIONS_LOG_DIR") or os.path.join("logs", "subscriptions")).strip()
    return base or os.path.join("logs", "subscriptions")


def _subs_daily_jsonl_path() -> str:
    base_dir = _subs_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subs_day()}.jsonl")


def _subs_daily_plaintext_path() -> str:
    base_dir = _subs_base_dir()
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, f"{_subs_day()}.log")


def _maybe_upload_previous_subscriptions_log_to_s3() -> None:
    """
    If AWS_S3_BUCKET is set, upload yesterday's subscriptions daily JSONL to S3.
    Env:
      - AWS_S3_BUCKET (required to enable)
      - AWS_REGION / AWS_DEFAULT_REGION (optional)
      - S3_SUBSCRIPTIONS_LOGS_PREFIX (default: logs/subscriptions)
      - S3_SET_PUBLIC_READ (truthy to set ACL=public-read)
      - DELETE_LOCAL_SUBSCRIPTIONS_LOGS (truthy to remove yesterday's local file after successful upload)
    Soft-fail on all errors.
    """
    bucket = os.getenv("AWS_S3_BUCKET")
    if not bucket:
        return
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    prefix = (os.getenv("S3_SUBSCRIPTIONS_LOGS_PREFIX", "logs/subscriptions") or "logs/subscriptions").strip("/")
    local_dir = _subs_base_dir()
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
        if (os.getenv("DELETE_LOCAL_SUBSCRIPTIONS_LOGS", "false").strip().lower() in {"1", "true", "yes", "on"}):
            try:
                os.remove(local_path)
            except Exception:
                pass
    except Exception:
        try:
            logging.getLogger("yt.pipeline").debug("S3 upload for subscriptions daily log failed", exc_info=True)
        except Exception:
            pass


def _subs_jsonl_log(obj: Dict[str, Any]) -> None:
    """
    Append a JSON object to today's subscriptions JSONL; attempt S3 upload once per process.
    Never blocks ingestion on errors.
    """
    global _SUBS_S3_ATTEMPTED
    if not _SUBS_S3_ATTEMPTED:
        try:
            _maybe_upload_previous_subscriptions_log_to_s3()
        except Exception:
            pass
        _SUBS_S3_ATTEMPTED = True
    path = _subs_daily_jsonl_path()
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


def _expand_env_placeholders(raw: str) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        default = match.group(2)
        value = os.getenv(key)
        if value is None:
            return "" if default is None else default
        return value

    return ENV_VAR_PATTERN.sub(replace, raw)


@dataclass(frozen=True)
class SubscriptionVideo:
    """Normalized representation of a channel upload scraped from the Videos tab."""

    video_id: str
    title: str
    watch_url: str
    published_text: Optional[str] = None
    view_count_text: Optional[str] = None
    duration_text: Optional[str] = None
    badges: List[str] = field(default_factory=list)
    raw_payload: Dict[str, object] = field(default_factory=dict)
    channel_display_name: Optional[str] = None
    channel_handle: Optional[str] = None
    channel_url: Optional[str] = None

    def as_dict(self) -> Dict[str, object]:
        return {
            "video_id": self.video_id,
            "title": self.title,
            "watch_url": self.watch_url,
            "published_text": self.published_text,
            "view_count_text": self.view_count_text,
            "duration_text": self.duration_text,
            "badges": list(self.badges),
            "channel_display_name": self.channel_display_name,
            "channel_handle": self.channel_handle,
            "channel_url": self.channel_url,
        }

    def as_storage_dict(self, yt_channel_id: str) -> Dict[str, object]:
        payload = dict(self.raw_payload)
        payload.setdefault("published_text", self.published_text)
        payload.setdefault("view_count_text", self.view_count_text)
        payload.setdefault("duration_text", self.duration_text)
        payload.setdefault("badges", list(self.badges))
        if self.channel_display_name is not None:
            payload.setdefault("channel_display_name", self.channel_display_name)
        if self.channel_handle is not None:
            payload.setdefault("channel_handle", self.channel_handle)
        if self.channel_url is not None:
            payload.setdefault("channel_url", self.channel_url)
        return {
            "yt_video_id": self.video_id,
            "yt_channel_id": yt_channel_id,
            "title": self.title,
            "watch_url": self.watch_url,
            "duration_text": self.duration_text,
            "raw_payload": payload,
        }


@dataclass(frozen=True)
class ChannelEntry:
    """Discovered subscription channel metadata."""

    yt_channel_id: str
    display_name: Optional[str]
    url: str
    handle: Optional[str] = None

    def videos_url(self) -> str:
        base = self.url.rstrip("/")
        if base.endswith("/videos"):
            return base
        return f"{base}/videos"


@dataclass
class ChannelIngestionSummary:
    """Result payload for a single channel run."""

    yt_channel_id: str
    channel_display_name: Optional[str]
    new_video_records: Sequence[SubscriptionVideo]
    known_video_count: int
    full_scrape_complete: bool

    def as_dict(self) -> Dict[str, object]:
        return {
            "yt_channel_id": self.yt_channel_id,
            "channel_display_name": self.channel_display_name,
            "new_videos": [video.as_dict() for video in self.new_video_records],
            "known_video_count": self.known_video_count,
            "full_scrape_complete": self.full_scrape_complete,
        }


@dataclass(order=True)
class ChannelQueueItem:
    priority: Tuple[int, float]
    channel: ChannelEntry = field(compare=False)
    state: ChannelIngestionState = field(compare=False)


class SubscriptionCollector:
    """Scrape subscribed channel uploads using an authenticated persistent Playwright context."""

    SUBSCRIPTIONS_FEED_URL = "https://www.youtube.com/feed/subscriptions?flow=2"

    def __init__(
        self,
        config_path: Path | str = "config/config.yml",
        env_file: Optional[Path | str] = ".env",
        persistent_context_dir: Optional[Path | str] = None,
        headless: Optional[bool] = None,
        log_path: Path | str = "logs/subscriptions_run.log",
    ) -> None:
        self.env_file = Path(env_file).expanduser().resolve() if env_file else None
        if self.env_file:
            load_dotenv(dotenv_path=self.env_file)

        self.root_path = Path.cwd()
        self.config_path = Path(config_path).expanduser().resolve()
        if not self.config_path.exists():
            raise FileNotFoundError(f"Config file not found at {self.config_path}")

        self.config = self._load_config(self.config_path)
        subscriptions_cfg = self.config.get("subscriptions", {}) or {}
        playwright_cfg = self.config.get("playwright", {}) or {}
        storage_cfg = self.config.get("storage", {}) or {}

        self.refresh_interval_hours = float(subscriptions_cfg.get("refresh_interval_hours", 12))
        self.max_videos_per_channel = int(subscriptions_cfg.get("max_videos_per_channel", 120))
        self.max_scroll_steps = int(subscriptions_cfg.get("max_scroll_steps", 30))
        self.initial_wait_ms = int(subscriptions_cfg.get("initial_wait_ms", 5_000))
        self.scroll_wait_ms = int(subscriptions_cfg.get("scroll_wait_ms", 2_000))
        self.discovery_scroll_steps = int(subscriptions_cfg.get("discovery_scroll_steps", 20))
        self.discovery_wait_ms = int(subscriptions_cfg.get("discovery_wait_ms", 1_500))
        self.known_video_cache_limit = int(subscriptions_cfg.get("known_video_cache_limit", 500))
        requested_workers = int(subscriptions_cfg.get("max_workers", 2))
        self.max_workers = max(1, min(requested_workers, 2))
        self.max_feed_videos = int(subscriptions_cfg.get("feed_video_limit", self.max_videos_per_channel))

        humanize_cfg = playwright_cfg.get("humanize", {}) or {}
        self.humanize_min_ms = int(humanize_cfg.get("min_delay_ms", 250))
        self.humanize_max_ms = int(humanize_cfg.get("max_delay_ms", 1_200))
        if self.humanize_max_ms < self.humanize_min_ms:
            self.humanize_max_ms = self.humanize_min_ms

        self.playwright_locale = str(playwright_cfg.get("locale", "en-IN"))
        viewport_cfg = playwright_cfg.get("viewport", {}) or {}
        self.viewport_width = int(viewport_cfg.get("width", 1280))
        self.viewport_height = int(viewport_cfg.get("height", 720))
        self.navigation_timeout_ms = int(playwright_cfg.get("navigation_timeout_ms", 45_000))
        self.timezone_id = str(self.config.get("timezone", "Asia/Kolkata"))

        persistent_dir_value = persistent_context_dir or playwright_cfg.get("persistent_context_dir", "data/yt_profile")
        self.persistent_context_dir = self._resolve_path(persistent_dir_value, base=self.root_path)

        self._explicit_headless = headless

        if headless is None:
            self.headless = self._as_bool(playwright_cfg.get("headless", True))
        else:
            self.headless = headless

        env_headless = os.getenv("YT_SUBSCRIPTIONS_HEADLESS")
        if env_headless is not None and headless is None:
            self.headless = self._as_bool(env_headless, default=self.headless)

        self.postgres_url = os.getenv("POSTGRES_URL") or storage_cfg.get("postgres_url")
        if not self.postgres_url:
            raise ValueError(
                "POSTGRES_URL must be configured (via environment variable or storage.postgres_url in config.yml)"
            )

        # Rotate operator plaintext log to daily file under SUBSCRIPTIONS_LOG_DIR
        try:
            daily_plain = _subs_daily_plaintext_path()
            self.log_path = Path(daily_plain).resolve()
        except Exception:
            self.log_path = Path(log_path)
            if not self.log_path.is_absolute():
                self.log_path = (self.root_path / self.log_path).resolve()

        from src.pipeline_logger import DailyFolderHandler
        self.playwright_logger = logging.getLogger("playwright.steps")
        if not any(isinstance(h, DailyFolderHandler) for h in self.playwright_logger.handlers):
            handler = DailyFolderHandler("playwright")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            self.playwright_logger.addHandler(handler)
        self.playwright_logger.setLevel(logging.INFO)
        self.playwright_logger.propagate = False
        self._log_playwright_event("Initialized SubscriptionCollector", headless=self.headless)

        self.random = random.Random()

        # Subscriptions step logger -> logs/subscriptions.log
        try:
            self.subs_logger = _get_pl_logger("subscriptions")
        except Exception:
            self.subs_logger = logging.getLogger("yt.subscriptions")

        base_anti_detection = AntiDetectionConfig.from_dict(self.config.get("anti_detection"))
        guard_config = AntiDetectionConfig(
            min_delay_ms=self.humanize_min_ms,
            max_delay_ms=self.humanize_max_ms,
            max_requests_per_minute=base_anti_detection.max_requests_per_minute,
            cooldown_after_block_ms=base_anti_detection.cooldown_after_block_ms,
            block_keywords=base_anti_detection.block_keywords,
            block_selectors=base_anti_detection.block_selectors,
        )
        self.anti_detection_guard = AntiDetectionGuard(config=guard_config, rng=self.random)

        # Full-page screenshot configuration (for end-of-run capture)
        try:
            subs_cfg = self.config.get("subscriptions", {}) or {}
        except Exception:
            subs_cfg = {}
        try:
            screenshot_enabled_value = subs_cfg.get("screenshot_enabled", True)
        except Exception:
            screenshot_enabled_value = True
        self.screenshot_enabled = self._as_bool(
            os.getenv("SUBSCRIPTIONS_SCREENSHOT_ENABLED", str(screenshot_enabled_value)),
            default=True,
        )
        try:
            screenshot_dir_value = subs_cfg.get("screenshot_dir", "logs/screenshots")
        except Exception:
            screenshot_dir_value = "logs/screenshots"
        # Reuse resolver; base = project root
        self.screenshot_dir = self._resolve_path(screenshot_dir_value, base=self.root_path)

    def collect(self) -> List[ChannelIngestionSummary]:
        """Execute the subscriptions ingestion flow using dynamic channel discovery."""
        self._ensure_directories()
        storage = PostgresStorage(self.postgres_url)

        client = build_client_from_config(self.config_path)
        tracker = RunTracker(client=client, source=IngestionSource.SUBSCRIPTIONS)
        status = IngestionStatus.SUCCESS
        summaries: List[ChannelIngestionSummary] = []

        try:
            # Operator-friendly start marker
            try:
                _log_step(self.subs_logger, step="subscriptions.run", status="START", message="subscriptions pipeline started", headless=bool(self.headless), max_workers=self.max_workers)
            except Exception:
                pass
            # Structured run start event
            try:
                _subs_jsonl_log({
                    "event": "subscriptions.run.start",
                    "headless": bool(self.headless),
                    "max_workers": self.max_workers,
                    "initial_wait_ms": self.initial_wait_ms,
                    "scroll_wait_ms": self.scroll_wait_ms,
                })
            except Exception:
                pass
            # max_wait_seconds=1800: bounded wait; cron job skips this run if stuck.
            with browser_profile_lock(job_name="subscription_collector", max_wait_seconds=1800), sync_playwright() as playwright:
                context: Optional[BrowserContext] = None
                try:
                    self._log_playwright_event("Launching authenticated context", headless=self.headless)
                    context = self._launch_authenticated_context(playwright)
                    self._log_playwright_event(
                        "Authenticated context ready",
                        page_count=len(context.pages),
                        headless=self.headless,
                    )
                    # 🌀 Use internal scraper with logging to collected_videos.log
                    self._log_playwright_event("Starting internal feed scraper")
                    # Feed scraping entry
                    try:
                        _log_step(self.subs_logger, step="subscriptions.feed.scrape", status="START", message="scrape subscriptions feed")
                    except Exception:
                        pass
                    summary = self._scrape_subscription_feed(context, storage)
                    tracker.inc("found", len(summary.new_video_records))
                    tracker.inc("new", len(summary.new_video_records))
                    summaries.append(summary)
                    try:
                        _log_step(self.subs_logger, step="subscriptions.feed.scrape", status="FINISH", message="scrape completed", new_count=len(summary.new_video_records), known_count=summary.known_video_count)
                    except Exception:
                        pass
                    try:
                        _subs_jsonl_log({
                            "event": "subscriptions.feed.summary",
                            "new_count": len(summary.new_video_records),
                            "known_count": summary.known_video_count,
                        })
                    except Exception:
                        pass
                    return summaries
                    discovered_channels = self._discover_subscribed_channels(context)

                    if not discovered_channels:
                        self._log_playwright_event("No subscribed channels discovered")
                        return []

                    states = storage.get_channel_states([channel.yt_channel_id for channel in discovered_channels])
                    queue = self._build_channel_queue(discovered_channels, states)
                    worker_count = max(1, min(self.max_workers, len(queue)))

                    pages: List[Page] = []
                    try:
                        while len(pages) < worker_count:
                            page = context.new_page()
                            page.set_default_navigation_timeout(self.navigation_timeout_ms)
                            pages.append(page)
                            self._log_playwright_event(
                                "Spawned worker page",
                                page_index=len(pages) - 1,
                                navigation_timeout_ms=self.navigation_timeout_ms,
                            )

                        while queue:
                            for page in pages:
                                if not queue:
                                    break
                                item = heapq.heappop(queue)
                                existing_ids = storage.get_known_video_ids(
                                    item.channel.yt_channel_id,
                                    limit=self.known_video_cache_limit,
                                )
                                summary = self._process_channel(
                                    context=context,
                                    page=page,
                                    channel=item.channel,
                                    state=item.state,
                                    storage=storage,
                                    existing_video_ids=existing_ids,
                                )
                                tracker.inc("found", len(summary.new_video_records))
                                tracker.inc("new", len(summary.new_video_records))
                                summaries.append(summary)
                    finally:
                        for page in pages:
                            if not page.is_closed():
                                try:
                                    self._log_playwright_event("Closing worker page", page_id=id(page))
                                    page.close()
                                except Exception as exc:
                                    self._log_playwright_event(
                                        "Failed to close worker page",
                                        page_id=id(page),
                                        error=str(exc),
                                    )
                finally:
                    if context is not None:
                        try:
                            self._log_playwright_event("Closing authenticated context")
                            context.close()
                        except Exception as exc:
                            self._log_playwright_event(
                                "Failed to close authenticated context",
                                error=str(exc),
                            )
        except Exception as exc:
            status = IngestionStatus.FAILED
            tracker.set_error(str(exc))
            try:
                _subs_jsonl_log({"event": "subscriptions.run.error", "error": str(exc)})
            except Exception:
                pass
            try:
                _log_step(self.subs_logger, step="subscriptions.run", status="ERROR", message="pipeline failed", error=str(exc))
            except Exception:
                pass
            raise
        finally:
            tracker.finish(status)
            storage.close()
            self._write_run_log(summaries)
            try:
                _subs_jsonl_log({
                    "event": "subscriptions.run.finish",
                    "status": str(status.name if hasattr(status, 'name') else status),
                    "channels": len(summaries or []),
                })
            except Exception:
                pass
            try:
                _log_step(self.subs_logger, step="subscriptions.run", status="FINISH", message="subscriptions pipeline finished", channels=len(summaries or []), result=str(status.name if hasattr(status, 'name') else status))
            except Exception:
                pass

        return summaries

    def _build_channel_queue(
        self,
        channels: Sequence[ChannelEntry],
        states: Dict[str, ChannelIngestionState],
    ) -> List[ChannelQueueItem]:
        queue: List[ChannelQueueItem] = []
        for channel in channels:
            state = states.get(
                channel.yt_channel_id,
                ChannelIngestionState(
                    yt_channel_id=channel.yt_channel_id,
                    initial_full_scrape_completed=False,
                    initial_scraped_at=None,
                    last_ingested_at=None,
                ),
            )
            priority = (
                0 if not state.initial_full_scrape_completed else 1,
                state.initial_scraped_at.timestamp() if state.initial_scraped_at else 0.0,
            )
            heapq.heappush(
                queue,
                ChannelQueueItem(priority=priority, channel=channel, state=state),
            )
        heapq.heapify(queue)
        return queue

    def _discover_subscribed_channels(self, context: BrowserContext) -> List[ChannelEntry]:
        page = context.new_page()
        page.set_default_navigation_timeout(self.navigation_timeout_ms)
        channels: Dict[str, ChannelEntry] = {}
        self._log_playwright_event(
            "Opened page for subscription channel discovery",
            url=self.SUBSCRIPTIONS_FEED_URL,
            navigation_timeout_ms=self.navigation_timeout_ms,
        )
        try:
            self.anti_detection_guard.before_navigation(page)
            self._log_playwright_event(
                "Navigating to subscriptions channel list",
                url=self.SUBSCRIPTIONS_FEED_URL,
                wait_until="domcontentloaded",
            )
            page.goto(self.SUBSCRIPTIONS_FEED_URL, wait_until="domcontentloaded")
            self.anti_detection_guard.record_navigation()
            self._dismiss_consent(page)
            self._log_playwright_event("Dismissed consent dialog if present")
            self.anti_detection_guard.check_for_blocks(page)
            self._log_playwright_event("Completed block detection checks")
            page.wait_for_timeout(self.discovery_wait_ms)
            self._log_playwright_event(
                "Initial wait after subscriptions navigation",
                wait_ms=self.discovery_wait_ms,
            )

            scrolls = 0
            while True:
                renderers = page.query_selector_all("ytd-channel-renderer,ytd-rich-item-renderer")
                self._log_playwright_event(
                    "Evaluated subscription renderer batch",
                    renderer_count=len(renderers),
                    scroll_index=scrolls,
                )
                for renderer in renderers:
                    channel_id = renderer.get_attribute("data-external-id") or renderer.get_attribute("data-channel-id")
                    if not channel_id:
                        channel_id = self._extract_channel_id_from_renderer(renderer)
                    if not channel_id:
                        continue
                    if channel_id in channels:
                        continue

                    display_name = self._text_or_none(renderer, "#text-container yt-formatted-string")
                    handle = self._text_or_none(renderer, "yt-formatted-string.ytd-channel-handle")
                    link = renderer.query_selector("a.yt-simple-endpoint")
                    href = link.get_attribute("href") if link else None
                    if href and (href.startswith("/watch") or "/watch?" in href):
                        href = None
                    url = self._normalize_channel_url(href, channel_id)
                    channels[channel_id] = ChannelEntry(
                        yt_channel_id=channel_id,
                        display_name=display_name,
                        url=url,
                        handle=handle,
                    )

                if self.discovery_scroll_steps and scrolls >= self.discovery_scroll_steps:
                    self._log_playwright_event(
                        "Stopping discovery scroll due to configured limit",
                        scroll_index=scrolls,
                        discovery_scroll_steps=self.discovery_scroll_steps,
                    )
                    break

                did_scroll = self._scroll_channel_page(page, wait_ms=self.discovery_wait_ms)
                scrolls += 1
                if not did_scroll:
                    self._log_playwright_event(
                        "Scroll attempt did not increase page height; stopping discovery",
                        scroll_index=scrolls,
                    )
                    break
                self._humanized_delay(page, base_ms=self.discovery_wait_ms)
        finally:
            if not page.is_closed():
                page.close()
                self._log_playwright_event("Closed subscription channel discovery page")

        self._log_playwright_event(
            "Channel discovery complete",
            discovered_channel_count=len(channels),
        )
        return list(channels.values())

    def _process_channel(
        self,
        context: BrowserContext,
        page: Page,
        channel: ChannelEntry,
        state: ChannelIngestionState,
        storage: PostgresStorage,
        existing_video_ids: Set[str],
    ) -> ChannelIngestionSummary:
        own_page = page is None
        if own_page:
            page = context.new_page()
            page.set_default_navigation_timeout(self.navigation_timeout_ms)

        first_run = not state.initial_full_scrape_completed
        self._log_playwright_event(
            "Processing channel videos",
            channel_id=channel.yt_channel_id,
            first_run=first_run,
            using_shared_page=not own_page,
        )
        try:
            self.anti_detection_guard.before_navigation(page)
            self._log_playwright_event(
                "Navigating to channel videos",
                channel_id=channel.yt_channel_id,
                url=channel.videos_url(),
                wait_until="domcontentloaded",
            )
            page.goto(channel.videos_url(), wait_until="domcontentloaded")
            self.anti_detection_guard.record_navigation()
            self._dismiss_consent(page)
            self._log_playwright_event("Dismissed consent dialog if present", channel_id=channel.yt_channel_id)
            self.anti_detection_guard.check_for_blocks(page)
            self._log_playwright_event("Completed block detection checks", channel_id=channel.yt_channel_id)
            page.wait_for_timeout(self.initial_wait_ms)
            self._log_playwright_event(
                "Initial delay before scraping channel videos",
                channel_id=channel.yt_channel_id,
                wait_ms=self.initial_wait_ms,
            )
            page.wait_for_selector(
                "ytd-rich-grid-media, ytd-grid-video-renderer, ytd-rich-item-renderer, yt-lockup-view-model",
                state="attached",
                timeout=self.navigation_timeout_ms,
            )
            self._log_playwright_event(
                "Channel video grid visible",
                channel_id=channel.yt_channel_id,
                selector="ytd-rich-grid-media, ytd-grid-video-renderer, ytd-rich-item-renderer, yt-lockup-view-model",
            )

            new_videos, metadata, feed_exhausted = self._scrape_channel_videos(
                page=page,
                channel=channel,
                existing_ids=existing_video_ids,
                first_run=first_run,
            )
            self._log_playwright_event(
                "Scraped channel videos",
                channel_id=channel.yt_channel_id,
                new_video_count=len(new_videos),
                encountered_feed_exhausted=feed_exhausted,
            )

            storage.upsert_channel(
                yt_channel_id=channel.yt_channel_id,
                name=metadata.get("display_name"),
                canonical_url=metadata.get("canonical_url"),
                handle=metadata.get("handle"),
                subscriber_text=metadata.get("subscriber_text"),
                is_subscribed=True,
            )

            if new_videos:
                storage_payloads = [video.as_storage_dict(channel.yt_channel_id) for video in new_videos]
                storage.upsert_videos(storage_payloads)

            full_scrape_complete = state.initial_full_scrape_completed
            if first_run and feed_exhausted:
                storage.mark_initial_scrape_completed(channel.yt_channel_id)
                full_scrape_complete = True

            summary = ChannelIngestionSummary(
                yt_channel_id=channel.yt_channel_id,
                channel_display_name=metadata.get("display_name") or channel.display_name,
                new_video_records=new_videos,
                known_video_count=len(existing_video_ids) + len(new_videos),
                full_scrape_complete=full_scrape_complete,
            )
            self._log_playwright_event(
                "Channel ingestion summary prepared",
                channel_id=channel.yt_channel_id,
                new_video_count=len(new_videos),
                known_video_count=summary.known_video_count,
                full_scrape_complete=summary.full_scrape_complete,
            )
            return summary
        finally:
            if own_page:
                if page and not page.is_closed():
                    self._log_playwright_event(
                        "Closing dedicated channel page",
                        channel_id=channel.yt_channel_id,
                    )
                    page.close()
            else:
                if page and not page.is_closed():
                    self._log_playwright_event(
                        "Resetting shared channel page",
                        channel_id=channel.yt_channel_id,
                    )
                    self._reset_page(page)

    def _scrape_channel_videos(
        self,
        page: Page,
        channel: ChannelEntry,
        existing_ids: Iterable[str],
        first_run: bool,
    ) -> Tuple[List[SubscriptionVideo], Dict[str, Optional[str]], bool]:
        existing_id_set = {video_id for video_id in existing_ids if video_id}
        new_videos: List[SubscriptionVideo] = []
        seen_ids: set[str] = set()
        feed_exhausted = False
        stop_due_to_max = False

        scrolls = 0
        while True:
            cards = page.query_selector_all("ytd-rich-grid-media,ytd-grid-video-renderer")
            if not cards and scrolls == 0:
                raise RuntimeError(f"No video cards found for channel {channel.yt_channel_id}")

            for card in cards:
                video = self._extract_video_from_card(card)
                if not video:
                    continue
                video = self._attach_channel_context(video, channel)
                if video.video_id in seen_ids:
                    continue
                seen_ids.add(video.video_id)

                # Do not stop on encountering existing videos; follow HOME logic of fixed scrolls or growth end
                # Always accumulate until limits reached; persistence layer will dedupe by existence later
                new_videos.append(video)
                if self.max_videos_per_channel and len(new_videos) >= self.max_videos_per_channel:
                    stop_due_to_max = True
                    break

            if stop_due_to_max:
                break

            if self.max_scroll_steps and scrolls >= self.max_scroll_steps:
                break

            did_scroll = self._scroll_channel_page(page)
            scrolls += 1
            if not did_scroll:
                feed_exhausted = True
                break
            self._humanized_delay(page)

        # Mark feed_exhausted when natural end-of-feed encountered (no further page growth)
        # If we stopped due to max video limit or max scroll steps, keep feed_exhausted as observed above
        if not stop_due_to_max and not feed_exhausted and (not self.max_scroll_steps or scrolls < self.max_scroll_steps):
            # Conservative: if we exited early without a no-growth event, assume not exhausted
            feed_exhausted = False

        metadata = self._extract_channel_metadata(page, channel)
        return new_videos, metadata, feed_exhausted

    def _extract_video_from_card(self, card) -> Optional[SubscriptionVideo]:
        link: Optional[object] = None
        href: str = ""
        link_selectors = [
            "a#video-title",
            "a#video-title-link",
            "h3#video-title a",
            "a#thumbnail",
            "a.yt-simple-endpoint[href]",
        ]
        for selector in link_selectors:
            candidate = card.query_selector(selector)
            if not candidate:
                continue
            candidate_href = (candidate.get_attribute("href") or "").strip()
            video_id = self._extract_video_id(candidate_href)
            if not video_id:
                continue
            link = candidate
            href = candidate_href
            break
        if not link:
            return None

        video_id = self._extract_video_id(href)
        if not video_id:
            return None

        raw_title = ""
        try:
            raw_title = link.inner_text().strip()
        except Exception:
            raw_title = ""
        if not raw_title:
            raw_title = (link.get_attribute("title") or "").strip()
        if not raw_title:
            fallback_title = self._text_or_none(card, "h3#video-title")
            raw_title = fallback_title.strip() if fallback_title else ""
        if not raw_title:
            # Fallback to aria-label which often mirrors the title in list view
            try:
                al = (link.get_attribute("aria-label") or "").strip()
                if al:
                    raw_title = al
            except Exception:
                pass

        watch_url = href if href.startswith("http") else f"https://www.youtube.com{href}"

        try:
            aria_label = (link.get_attribute("aria-label") or "").strip()
        except Exception:
            aria_label = ""

        metadata_items = self._collect_inline_metadata_texts(card)
        view_text = metadata_items[0] if metadata_items else None
        published_text = metadata_items[1] if len(metadata_items) > 1 else None

        if aria_label:
            parsed_view, parsed_published = self._parse_metadata_from_text(aria_label)
            if not view_text and parsed_view:
                view_text = parsed_view
            if not published_text and parsed_published:
                published_text = parsed_published
        duration_text = (
            self._text_or_none(card, "span.ytd-thumbnail-overlay-time-status-renderer")
            or self._text_or_none(card, "span#text.ytd-thumbnail-overlay-time-status-renderer")
        )

        badge_nodes = card.query_selector_all("ytd-badge-supported-renderer,ytd-badge-supported-renderer-renderer")
        badges: List[str] = []
        for node in badge_nodes:
            try:
                badge_text = node.inner_text().strip()
            except Exception:
                badge_text = ""
            if badge_text:
                badges.append(badge_text)

        raw_payload = {
            "view_count_text": view_text,
            "published_text": published_text,
            "duration_text": duration_text,
            "badges": badges,
            "metadata_items": metadata_items,
            "aria_label": aria_label or None,
        }

        return SubscriptionVideo(
            video_id=video_id,
            title=raw_title or video_id,
            watch_url=watch_url,
            published_text=published_text,
            view_count_text=view_text,
            duration_text=duration_text,
            badges=badges,
            raw_payload=raw_payload,
        )

    def _collect_inline_metadata_texts(self, card) -> List[str]:
        selectors = [
            "#metadata-line span.inline-metadata-item",
            "div#metadata-line span.inline-metadata-item",
            "span.inline-metadata-item",
            "yt-formatted-string.inline-metadata-item",
        ]
        texts: List[str] = []
        seen: Set[str] = set()
        for selector in selectors:
            try:
                nodes = card.query_selector_all(selector)
            except Exception:
                nodes = []
            for node in nodes:
                try:
                    text = node.inner_text().strip()
                except Exception:
                    text = ""
                if not text:
                    continue
                normalized = " ".join(text.split())
                if normalized.lower() in seen:
                    continue
                texts.append(normalized)
                seen.add(normalized.lower())
            if texts:
                break
        return texts

    def _attach_channel_context(
        self,
        video: SubscriptionVideo,
        channel: ChannelEntry,
    ) -> SubscriptionVideo:
        if video is None:
            return video
        raw_payload = dict(video.raw_payload or {})
        raw_payload.setdefault("yt_channel_id", channel.yt_channel_id)
        display_name = video.channel_display_name or channel.display_name
        handle = video.channel_handle or channel.handle
        channel_url = video.channel_url or channel.url
        if display_name:
            raw_payload.setdefault("channel_display_name", display_name)
        if handle:
            raw_payload.setdefault("channel_handle", handle)
        if channel_url:
            raw_payload.setdefault("channel_url", channel_url)
        return replace(
            video,
            channel_display_name=display_name,
            channel_handle=handle,
            channel_url=channel_url,
            raw_payload=raw_payload,
        )

    @staticmethod
    def _parse_metadata_from_text(text: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """
        Parse aria-label style text commonly present on YouTube feed cards.
        Tries to extract:
          - view_text (e.g., "5.9K views" or "No views")
          - published_text (e.g., "29 minutes ago", "Streamed 2 hours ago")
          - channel_name (text after 'by ' and before the views token)
        """
        if not text:
            return None, None, None
        sanitized = " ".join(text.replace("\xa0", " ").split())

        # Extract channel name first: "... by CHANNEL_NAME 5.9K views ..."
        channel_name: Optional[str] = None
        try:
            mch = re.search(
                r"\bby\s+(.+?)\s+(?:No\s+views?|[\d.,]+(?:\s?[KMBkmb])?\s+views?)",
                sanitized,
                flags=re.IGNORECASE,
            )
            if mch:
                channel_name = mch.group(1).strip()
        except Exception:
            channel_name = None

        # Tail after 'by ' to parse views/published
        tail = sanitized
        marker = " by "
        if marker in sanitized:
            tail = sanitized.split(marker, 1)[1]

        view_match = re.search(r"(No views?|[\d.,]+(?:\s?[KMBkmb])?\s+views?)", tail, flags=re.IGNORECASE)
        view_text: Optional[str] = view_match.group(1) if view_match else None

        published_text: Optional[str] = None
        remainder = tail[view_match.end():] if view_match else tail
        remainder = remainder.strip(" -•·,")
        if remainder:
            parts = re.split(r"\s*[•·]\s*", remainder)
            if parts:
                candidate = parts[0].strip()
                if candidate:
                    published_text = candidate
        if not published_text and remainder:
            match = re.search(
                r"(Streamed\s+.+|Premiered\s+.+|Scheduled\s+.+|Started\s+.+|Live\s+.+|.+ago)",
                remainder,
                flags=re.IGNORECASE,
            )
            if match:
                published_text = match.group(1).strip()
        return view_text, published_text, channel_name

    def _extract_channel_metadata(self, page: Page, channel: ChannelEntry) -> Dict[str, Optional[str]]:
        meta_name = self._get_attribute(page, "meta[itemprop='name']", "content")
        canonical_url = self._get_attribute(page, "link[rel='canonical']", "href")
        subscriber_text = self._text_or_none(page, "#subscriber-count")
        handle_text = self._text_or_none(page, "yt-formatted-string.ytd-channel-handle")
        title_text = self._text_or_none(page, "ytd-channel-name#channel-name yt-formatted-string a") or self._text_or_none(
            page, "ytd-channel-name#channel-name yt-formatted-string"
        )

        display_name = meta_name or title_text or channel.display_name
        return {
            "yt_channel_id": channel.yt_channel_id,
            "display_name": display_name,
            "canonical_url": canonical_url or channel.url,
            "subscriber_text": subscriber_text,
            "handle": handle_text or channel.handle,
        }

    def _launch_authenticated_context(self, playwright: Playwright) -> BrowserContext:
        last_error: Optional[AuthenticationRequiredError] = None
        for attempt in range(3):
            # Fix for Windows temp subdirectory missing (ENOENT error on launch_persistent_context)
            try:
                import tempfile
                temp_base = tempfile.gettempdir()
                # Playwright may use various temp subdirectories - create common ones if missing
                for subdir in ["2", "Playwright", "playwright-artifacts"]:
                    temp_subdir = os.path.join(temp_base, subdir)
                    if not os.path.exists(temp_subdir):
                        try:
                            os.makedirs(temp_subdir, exist_ok=True)
                        except Exception:
                            pass  # Best effort
            except Exception:
                pass
                
            # Reset the persistent profile if YT credentials changed in DB/settings
            try:
                maybe_reset_profile(self.persistent_context_dir)
            except Exception:
                pass

            # Clean up stale SingletonLock left by a crashed Chromium (the file lock
            # already serialises access, so if we're here we own the mutex).
            try:
                lock_path = self.persistent_context_dir / "SingletonLock"
                if lock_path.exists():
                    lock_path.unlink(missing_ok=True)
                    logger.info("Removed leftover SingletonLock before launch")
            except Exception:
                pass

            # PORT FIX: (1) channel from PLAYWRIGHT_CHANNEL ("chrome" in this
            # lane), as in home_recommendations_collector.py: the profile is
            # signed in by a person in plain Chrome, and the bundled Chromium
            # cannot read Chrome's saved login on Windows. (2) The team's
            # args=["--disable-blink-features=AutomationControlled"] is removed:
            # it hides that the browser is automated, and this lane does not
            # (decided 2026-12-09).
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.persistent_context_dir),
                channel=(os.getenv("PLAYWRIGHT_CHANNEL") or "").strip() or None,
                headless=self.headless,
                viewport={"width": self.viewport_width, "height": self.viewport_height},
                locale=self.playwright_locale,
                timezone_id=self.timezone_id,
            )
            context.set_default_navigation_timeout(self.navigation_timeout_ms)
            # Hydrate cookies from storage_state JSON if available (stabilizes session across jobs)
            try:
                storage_state_path = os.getenv("YT_STORAGE_STATE_PATH", "youtube_session.json").strip()
                if storage_state_path and os.path.exists(storage_state_path):
                    with open(storage_state_path, "r", encoding="utf-8") as fh:
                        state = json.load(fh)
                    cookies = state.get("cookies") or []
                    if cookies:
                        context.add_cookies(cookies)
            except Exception:
                # Non-fatal; proceed with existing persistent profile cookies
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
                if attempt == 0:
                    # Quick retry: same profile + any storage_state cookies
                    continue
                if attempt == 1:
                    # Trigger bootstrap, then retry once more with a fresh context
                    disable_auto = str(os.getenv("YT_DISABLE_AUTO_LOGIN_RECOVERY", "false")).lower() in {"1", "true", "yes", "on"}
                    if disable_auto:
                        break
                    recover_authentication(
                        reason=str(auth_exc),
                        persistent_context_dir=self.persistent_context_dir,
                        headless=self.headless,
                        env_file=self.env_file,
                    )
                    continue
                # attempt == 2: final failure
                break
        raise last_error if last_error else AuthenticationRequiredError(
            "Unable to authenticate YouTube session even after invoking the login bootstrap."
        )

    def _assert_logged_in(self, context: BrowserContext) -> None:
        page = context.new_page()
        page.set_default_navigation_timeout(self.navigation_timeout_ms)
        try:
            self.anti_detection_guard.before_navigation(page)
            page.goto("https://www.youtube.com/", wait_until="domcontentloaded")
            self.anti_detection_guard.record_navigation()
            self._dismiss_consent(page)
            self.anti_detection_guard.check_for_blocks(page)
 
            # Robust checks: prefer avatar; fall back to cookie-based auth markers
            avatar_sel = (
                "button#avatar-btn, "
                "ytd-topbar-menu-button-renderer #avatar-btn, "
                "button[aria-label*='Account'], "
                "#end button#avatar-btn, "
                "yt-img-shadow#avatar, "
                "img#img[alt*='Avatar']"
            )
            sign_in_sel = "ytd-button-renderer:has-text('Sign in'), a[href*='ServiceLogin']"
            timeout_ms = int(os.getenv("YT_LOGIN_AVATAR_TIMEOUT_MS", "20000"))
 
            # 1) Try to see the avatar within the configured timeout
            try:
                page.wait_for_selector(avatar_sel, state="visible", timeout=timeout_ms)
                return
            except PlaywrightTimeoutError:
                pass
 
            # 2) Cookie-based detection: if auth cookies exist, consider session authenticated
            if self._has_auth_cookies(context):
                return
 
            # 3) If sign-in button is visible and no auth cookies, treat as unauthenticated
            if page.query_selector(sign_in_sel):
                try:
                    page.reload()
                    page.wait_for_selector(avatar_sel, state="visible", timeout=3000)
                    return
                except Exception:
                    pass
                if not self._has_auth_cookies(context):
                    self._log_auth_diagnostics(page, context)
                    raise AuthenticationRequiredError("Detected 'Sign in' button. Playwright session is not logged in.")
 
            # 4) Refresh once; sometimes the topbar avatar lazy-loads
            try:
                page.reload()
                page.wait_for_selector(avatar_sel, state="visible", timeout=3000)
                return
            except Exception:
                pass
 
            # 5) Final cookie check before failing
            if self._has_auth_cookies(context):
                return

            self._log_auth_diagnostics(page, context)
            raise AuthenticationRequiredError("YouTube session is not authenticated. Run the login bootstrap.")
        finally:
            if not page.is_closed():
                page.close()
 
    @staticmethod
    def _has_auth_cookies(context: BrowserContext) -> bool:
        """
        Determine if the browser context holds authentication cookies for YouTube.
        Presence of SAPISID/APISID/SID family cookies on the YouTube domain indicates a logged-in session.
        We intentionally require markers on youtube.com to avoid false positives where only
        accounts.google.com cookies exist but the YouTube session is not actually logged in.
        """
        def _collect(domain: str):
            try:
                return context.cookies(domain)
            except Exception:
                return []

        yt_cookies = _collect("https://www.youtube.com")

        # Expanded cookie markers: Google has migrated to additional __Secure-* and *CC cookies.
        # We look specifically for markers on https://www.youtube.com (not just accounts.google.com).
        auth_markers = {
            "SID",
            "HSID",
            "SSID",
            "APISID",
            "SAPISID",
            "SIDCC",
            "SAPISIDTS",
            "__Secure-1PAPISID",
            "__Secure-3PAPISID",
            "__Secure-1PSID",
            "__Secure-3PSID",
            "__Secure-1PSIDCC",
            "__Secure-3PSIDCC",
            "LOGIN_INFO",
        }

        yt_names = set()
        for c in yt_cookies or []:
            try:
                name = c.get("name")
                if name:
                    yt_names.add(name)
            except Exception:
                continue
        return bool(yt_names & auth_markers)

    @staticmethod
    def _log_auth_diagnostics(page: Page, context: BrowserContext) -> None:
        try:
            url = page.url
        except Exception:
            url = "<unknown>"
        try:
            cookies = context.cookies("https://www.youtube.com")
            names = sorted({c.get("name") for c in cookies if c.get("name")})
        except Exception:
            names = []
        try:
            logger.warning("Auth diagnostics: url=%s yt_cookie_names=%s", url, names)
        except Exception:
            pass

    def _scroll_channel_page(self, page: Page, wait_ms: Optional[int] = None) -> bool:
        wait = wait_ms or self.scroll_wait_ms
        self._log_playwright_event("Attempting channel scroll", wait_ms=wait)
        try:
            previous_height = page.evaluate("() => document.documentElement.scrollHeight")
            page.evaluate("() => window.scrollBy(0, window.innerHeight)")
            page.wait_for_timeout(wait)
            current_height = page.evaluate("() => document.documentElement.scrollHeight")
            increased = current_height > previous_height
            self._log_playwright_event(
                "Completed channel scroll",
                wait_ms=wait,
                previous_height=previous_height,
                current_height=current_height,
                increased=increased,
            )
            return increased
        except Exception as exc:
            self._log_playwright_event("Channel scroll failed", error=str(exc))
            return False

    def _humanized_delay(self, page: Page, base_ms: Optional[int] = None) -> None:
        self.anti_detection_guard.human_delay(page, base_ms=base_ms)

    def _log_playwright_event(self, message: str, **context: object) -> None:
        logger = getattr(self, "playwright_logger", logging.getLogger("playwright.steps"))
        payload: Dict[str, object] = {"message": message}
        if context:
            payload["context"] = context
        try:
            logger.info(json.dumps(payload, ensure_ascii=False))
        except Exception:
            logger.info("%s | %s", message, context)

    @staticmethod
    def _dismiss_consent(page: Page) -> None:
        """
        Dismiss YouTube/Google consent banners.
        Handles both top-level banners and consent iframes used in some regions.
        """
        # 1) Try obvious top-level buttons first
        top_level_selectors = [
            "button:has-text('I agree')",
            "button:has-text('Accept all')",
            "button:has-text('Accept')",
            "tp-yt-paper-button:has-text('I agree')",
            "tp-yt-paper-button:has-text('Accept all')",
            "tp-yt-paper-button:has-text('Accept')",
            "yt-button-shape button:has-text('I agree')",
            "yt-button-shape button:has-text('Accept all')",
            "yt-button-shape button:has-text('Accept')",
        ]
        try:
            for selector in top_level_selectors:
                try:
                    el = page.query_selector(selector)
                except Exception:
                    el = None
                if el:
                    try:
                        el.click()
                        page.wait_for_timeout(1000)
                        return
                    except Exception:
                        continue
        except Exception:
            pass

        # 2) Try common "Reject/No thanks" variants if accept not found (still unblocks UI)
        reject_level_selectors = [
            "button:has-text('Reject all')",
            "button:has-text('No thanks')",
            "tp-yt-paper-button:has-text('Reject')",
            "tp-yt-paper-button:has-text('No thanks')",
        ]
        try:
            for selector in reject_level_selectors:
                try:
                    el = page.query_selector(selector)
                except Exception:
                    el = None
                if el:
                    try:
                        el.click()
                        page.wait_for_timeout(800)
                        return
                    except Exception:
                        continue
        except Exception:
            pass

        # 3) Look inside likely consent iframes
        try:
            frames = list(getattr(page, "frames", []) or [])
        except Exception:
            frames = []

        def _is_consent_frame(f) -> bool:
            try:
                url = (f.url or "").lower()
            except Exception:
                url = ""
            return ("consent" in url) or ("consent.youtube" in url) or ("consent.google" in url) or ("privacy" in url)

        for f in frames:
            try:
                if not _is_consent_frame(f):
                    continue
                candidates = [
                    "button:has-text('I agree')",
                    "button:has-text('Accept all')",
                    "button:has-text('Accept')",
                    "div[role='button']:has-text('I agree')",
                    "div[role='button']:has-text('Accept all')",
                    "div[role='button']:has-text('Accept')",
                ]
                clicked = False
                for sel in candidates:
                    try:
                        el = f.query_selector(sel)
                    except Exception:
                        el = None
                    if el:
                        try:
                            el.click()
                            page.wait_for_timeout(1000)
                            clicked = True
                            break
                        except Exception:
                            continue
                if clicked:
                    return

                # Fallback to reject/no-thanks in the iframe if accept not found
                candidates_reject = [
                    "button:has-text('Reject all')",
                    "button:has-text('No thanks')",
                    "div[role='button']:has-text('Reject all')",
                    "div[role='button']:has-text('No thanks')",
                ]
                for sel in candidates_reject:
                    try:
                        el = f.query_selector(sel)
                    except Exception:
                        el = None
                    if el:
                        try:
                            el.click()
                            page.wait_for_timeout(800)
                            return
                        except Exception:
                            continue
            except Exception:
                continue

        # 4) As a last resort, try to accept via any visible button text in either scope
        final_texts = ["I agree", "Accept all", "Accept", "Got it", "OK"]
        for txt in final_texts:
            try:
                loc = page.locator(
                    f"button:has-text('{txt}'), div[role='button']:has-text('{txt}'), "
                    f"tp-yt-paper-button:has-text('{txt}'), yt-button-shape:has-text('{txt}')"
                )
                if loc.count() > 0:
                    loc.first.click()
                    page.wait_for_timeout(800)
                    return
            except Exception:
                continue

    @staticmethod
    def _extract_video_id(href: str) -> Optional[str]:
        if not href:
            return None
        if href.startswith("/watch"):
            parsed = re.search(r"[?&]v=([^&]+)", href)
            if parsed:
                return parsed.group(1)
        if href.startswith("https://") or href.startswith("http://"):
            parsed = re.search(r"[?&]v=([^&]+)", href)
            if parsed:
                return parsed.group(1)
            shorts_match = re.search(r"/shorts/([^?/]+)", href)
            if shorts_match:
                return shorts_match.group(1)
        if href.startswith("/shorts/"):
            return href.split("/shorts/")[1].split("?")[0]
        return None

    @staticmethod
    def _extract_channel_id_from_renderer(renderer) -> Optional[str]:
        candidate = renderer.get_attribute("data-entity-key")
        if candidate:
            return candidate

        link = renderer.query_selector("a.yt-simple-endpoint")
        href = link.get_attribute("href") if link else None
        if not href:
            return None
        if "/channel/" in href:
            return href.split("/channel/")[1].split("/")[0].split("?")[0]
        if "/c/" in href:
            return href.split("/c/")[1].split("/")[0].split("?")[0]
        if "/@" in href:
            return href.split("/@")[1].split("/")[0].split("?")[0]
        return None

    @staticmethod
    def _normalize_channel_url(href: Optional[str], channel_id: str) -> str:
        fallback = f"https://www.youtube.com/channel/{channel_id}"
        if not href:
            return fallback
        token = str(href).strip()
        if not token:
            return fallback
        if token.startswith("//"):
            token = f"https:{token}"
        if token.startswith("http://") or token.startswith("https://"):
            candidate = token
        elif token.startswith("/"):
            candidate = f"https://www.youtube.com{token}"
        else:
            candidate = f"https://www.youtube.com/{token}"
        parsed = urlparse(candidate)
        netloc = parsed.netloc.lower()
        if "youtube.com" not in netloc:
            return fallback
        path = parsed.path or ""
        normalized_path = path.rstrip("/") or ""
        disallowed_prefixes = ("/watch", "/shorts", "/clip", "/embed")
        if any(normalized_path == prefix or normalized_path.startswith(f"{prefix}/") for prefix in disallowed_prefixes):
            return fallback
        allowed_prefixes = ("/channel/", "/c/", "/@", "/user/")
        if not any(normalized_path.startswith(prefix) for prefix in allowed_prefixes):
            return fallback
        return f"https://www.youtube.com{normalized_path}"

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

    @staticmethod
    def _get_attribute(node: Page, selector: str, attribute: str) -> Optional[str]:
        element = node.query_selector(selector)
        if not element:
            return None
        value = element.get_attribute(attribute)
        if value is None:
            return None
        value = value.strip()
        return value or None

    def _ensure_directories(self) -> None:
        try:
            self.persistent_context_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            # Fall back to raising so callers surface a clear error
            raise FileNotFoundError(
                f"Failed to prepare persistent context directory {self.persistent_context_dir}. "
                "Ensure the process has write permissions."
            )

    def _resolve_path(self, value: Path | str | None, base: Optional[Path] = None) -> Path:
        if value is None:
            raise ValueError("Path value cannot be None.")
        path = Path(str(value)).expanduser()
        if path.is_absolute():
            return path
        base_path = base or self.config_path.parent
        return (base_path / path).resolve()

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

    @staticmethod
    def _reset_page(page: Page) -> None:
        if page.is_closed():
            return
        try:
            page.goto("about:blank", wait_until="domcontentloaded")
        except Exception:
            try:
                page.reload()
            except Exception:
                pass
        page.wait_for_timeout(200)

    def _load_config(self, path: Path) -> Dict[str, object]:
        raw = path.read_text(encoding="utf-8")
        expanded = _expand_env_placeholders(raw)
        data = safe_load(expanded)
        return data or {}

    def _write_run_log(self, summaries: Sequence[ChannelIngestionSummary]) -> None:
        if not summaries:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "channels": [summary.as_dict() for summary in summaries],
        }
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False))
            handle.write("\n")


    def _scrape_subscription_feed(
        self, context: BrowserContext, storage: PostgresStorage
    ) -> ChannelIngestionSummary:
        """Scrape the authenticated subscriptions feed for videos."""
        page = context.new_page()
        page.set_default_navigation_timeout(self.navigation_timeout_ms)
        self._log_playwright_event("Navigating to subscriptions feed", url=self.SUBSCRIPTIONS_FEED_URL)
        try:
            page.goto(self.SUBSCRIPTIONS_FEED_URL, wait_until="domcontentloaded")
        except PlaywrightTimeoutError as exc:
            self._log_playwright_event("Page.goto timed out, proceeding with available content", error=str(exc))
        self._dismiss_consent(page)
        # wait for initial feed cards to render
        page.wait_for_timeout(self.initial_wait_ms)
        try:
            page.wait_for_selector(
                "ytd-rich-item-renderer, ytd-video-renderer, yt-lockup-view-model, a[href*='/watch']",
                state="attached",
                timeout=self.navigation_timeout_ms,
            )
        except Exception:
            self._log_playwright_event("Feed card selector wait timed out — proceeding with available content")
        # manual scroll to load additional feed content
        previous_height = page.evaluate("() => document.documentElement.scrollHeight")
        for i in range(self.max_scroll_steps):
            page.evaluate("() => window.scrollBy(0, document.body.scrollHeight)")
            page.wait_for_timeout(self.scroll_wait_ms)
            current_height = page.evaluate("() => document.documentElement.scrollHeight")
            if current_height <= previous_height:
                self._log_playwright_event("Feed scroll no new content, stopping scroll", context={"scroll_index": i})
                break
            previous_height = current_height
            # stop if loaded enough feed cards
            count = len(page.query_selector_all("ytd-rich-item-renderer, ytd-video-renderer, yt-lockup-view-model"))
            if count >= self.max_feed_videos:
                self._log_playwright_event("Reached target video count, stopping scroll", context={"video_count": count})
                break
            self._log_playwright_event("Manual feed scroll", context={"scroll_index": i})
        # Extract full cards to capture description and metadata in List view (?flow=2)
        videos: List[SubscriptionVideo] = []
        cards = page.query_selector_all("ytd-rich-item-renderer, ytd-video-renderer, yt-lockup-view-model")
        self._log_playwright_event("Feed cards extracted", context={"card_count": len(cards)})
        try:
            _log_step(self.subs_logger, step="subscriptions.feed.extract", status="INFO", message="feed cards extracted", card_count=len(cards))
        except Exception:
            pass
        for card in cards:
            # Video link/title
            link = None
            for sel in ["a#video-title", "a#video-title-link", "a.yt-lockup-metadata-view-model__title", "a[href*='/watch']"]:
                link = card.query_selector(sel)
                if link:
                    break
            if not link:
                continue
            href = (link.get_attribute("href") or "").strip()
            video_id = self._extract_video_id(href)
            if not video_id:
                continue
            # Title: prefer anchor title attribute, then inner_text, finally limited use of aria-label
            def _is_duration_like(s: Optional[str]) -> bool:
                if not s or not isinstance(s, str):
                    return False
                t = s.strip()
                if not t:
                    return False
                # Pure duration patterns like 1:23 or 01:23:45
                import re as _re
                if _re.match(r"^\d{1,2}:\d{2}(:\d{2})?$", t):
                    return True
                return False

            title = ""
            title_attr = (link.get_attribute("title") or "").strip()
            if title_attr and not _is_duration_like(title_attr):
                title = title_attr
            if not title:
                try:
                    txt = (link.inner_text() or "").strip()
                except Exception:
                    txt = ""
                if txt and not _is_duration_like(txt):
                    title = txt
            if not title:
                aria_label = (link.get_attribute("aria-label") or "").strip()
                if aria_label and not _is_duration_like(aria_label):
                    # Avoid using aria-label when it seems to be a duration or empty
                    title = aria_label
            if not title:
                # Fallback to nearby title nodes
                tnode = None
                for tsel in [
                    ".yt-lockup-metadata-view-model__title span",
                    ".yt-lockup-metadata-view-model__title",
                    "h3.title-and-badge a#video-title",
                    "a#video-title",
                ]:
                    try:
                        tnode = card.query_selector(tsel)
                    except Exception:
                        tnode = None
                    if tnode:
                        try:
                            ttxt = (tnode.inner_text() or "").strip()
                        except Exception:
                            ttxt = ""
                        if ttxt and not _is_duration_like(ttxt):
                            title = ttxt
                            break
            if not title:
                title = video_id
            watch_url = href if href.startswith("http") else f"https://www.youtube.com{href}"

            # Channel info
            channel_el = (
                card.query_selector("ytd-channel-name a.yt-simple-endpoint")
                or card.query_selector("div#channel-name a")
                or card.query_selector(".yt-content-metadata-view-model__metadata-row a[href*='/@']")
            )
            try:
                channel_name = channel_el.inner_text().strip() if channel_el else None
            except Exception:
                channel_name = None
            channel_href = channel_el.get_attribute("href") if channel_el else None
            if channel_href and channel_href.startswith("/"):
                channel_url = f"https://www.youtube.com{channel_href}"
            else:
                channel_url = channel_href or None

            # Inline metadata (views, uploaded)
            # Prioritized extraction for published time, especially for live stream end cases
            uploaded_text = None
            try:
                uploaded_text = card.eval_on_selector(
                    '#metadata-line span:last-child, #metadata-line yt-formatted-string:last-child, yt-formatted-string:has-text("Streamed")',
                    'el => el.innerText.trim()'
                ).strip()
            except Exception:
                pass

            # Fallback to existing metadata items extraction
            if not uploaded_text:
                metadata_items: List[str] = []
                try:
                    for meta in card.query_selector_all("div#metadata-line span.inline-metadata-item, #metadata-line span.inline-metadata-item"):
                        try:
                            text = (meta.inner_text() or "").strip()
                        except Exception:
                            text = ""
                        if text:
                            metadata_items.append(" ".join(text.split()))
                except Exception:
                    pass
                view_text = metadata_items[0] if len(metadata_items) > 0 else None
                uploaded_text = metadata_items[1] if len(metadata_items) > 1 else None
            else:
                # If prioritized extraction succeeded, still extract view_text from metadata items
                metadata_items: List[str] = []
                try:
                    for meta in card.query_selector_all("div#metadata-line span.inline-metadata-item, #metadata-line span.inline-metadata-item"):
                        try:
                            text = (meta.inner_text() or "").strip()
                        except Exception:
                            text = ""
                        if text:
                            metadata_items.append(" ".join(text.split()))
                except Exception:
                    pass
                view_text = metadata_items[0] if len(metadata_items) > 0 else None

            # Duration
            duration_text = None
            for dsel in [
                "span.ytd-thumbnail-overlay-time-status-renderer",
                "span#text.ytd-thumbnail-overlay-time-status-renderer",
                ".yt-badge-shape__text",
            ]:
                try:
                    el = card.query_selector(dsel)
                    if el:
                        duration_text = (el.inner_text() or "").strip() or None
                        if duration_text:
                            break
                except Exception:
                    continue

            # Badges
            badges: List[str] = []
            try:
                for node in card.query_selector_all("ytd-badge-supported-renderer,ytd-badge-supported-renderer-renderer,.yt-badge-shape__text"):
                    try:
                        bt = (node.inner_text() or "").strip()
                    except Exception:
                        bt = ""
                    if bt:
                        badges.append(bt)
            except Exception:
                pass

            # Description: prefer JSON-LD if present, else visible snippet
            description = ""
            try:
                desc_json_el = card.query_selector("script[type='application/ld+json']")
                if desc_json_el:
                    try:
                        metadata_json = json.loads(desc_json_el.inner_text())
                        description = (metadata_json.get("description") or "").strip()
                    except Exception:
                        description = ""
            except Exception:
                description = ""
            if not description:
                for dsel in [
                    "#description-text", "yt-formatted-string#description-text", "#description", "yt-formatted-string#description", "yt-attributed-string",
                    "yt-formatted-string.metadata-snippet", ".yt-lockup-metadata-view-model__description"
                ]:
                    try:
                        el = card.query_selector(dsel)
                        if el:
                            txt = (el.inner_text() or "").strip()
                            txt = " ".join((txt or "").split())
                            if txt:
                                description = txt
                                break
                    except Exception:
                        continue

            raw_payload = {
                "view_count_text": view_text,
                "published_text": uploaded_text,
                "duration_text": duration_text,
                "badges": badges,
                "metadata_items": metadata_items,
                "channel": channel_name,
                "channel_url": channel_url,
                "description": description,
            }

            videos.append(
                SubscriptionVideo(
                    video_id=video_id,
                    title=title,
                    watch_url=watch_url,
                    published_text=uploaded_text,
                    view_count_text=view_text,
                    duration_text=duration_text,
                    badges=badges,
                    raw_payload=raw_payload,
                    channel_display_name=channel_name,
                    channel_handle=None,
                    channel_url=channel_url,
                )
            )

        # log all extracted feed videos for inspection
        from datetime import date as _date
        _cv_dir = Path("logs") / "collected_videos"
        _cv_dir.mkdir(parents=True, exist_ok=True)
        _cv_path = _cv_dir / f"{_date.today().isoformat()}.log"
        with _cv_path.open("a", encoding="utf-8") as f:
            for video in videos:
                f.write(json.dumps({"video": video.as_dict(), "metadata": video.raw_payload}, ensure_ascii=False))
                f.write("\n")
        # Best-effort full-page screenshot after finishing extraction (subscriptions surface)
        try:
            self._save_fullpage_screenshot(page, surface="SUBSCRIPTIONS")
        except Exception:
            pass
        page.close()
        video_ids = [v.video_id for v in videos]
        existing_ids = storage.get_existing_video_ids(video_ids)
        try:
            _log_step(self.subs_logger, step="subscriptions.db.existing_lookup", status="INFO", message="checked existing videos", total=len(video_ids), existing=len(existing_ids))
        except Exception:
            pass
        # first run collects up to max_feed_videos, subsequent only new videos
        first_run = True
        if first_run:
            new_videos = videos[: self.max_feed_videos]
        else:
            new_videos = [v for v in videos if v.video_id not in existing_ids]
        if new_videos:
            # Enrich with RapidAPI metadata before LLM selection
            try:
                _log_step(self.subs_logger, step="subscriptions.enrich.rapidapi", status="START", message="rapidapi enrichment start", new_count=len(new_videos))
            except Exception:
                pass
            try:
                self._enrich_with_rapidapi_metadata(new_videos)
            except Exception as enrich_exc:
                self._log_playwright_event("RapidAPI enrichment failed", error=str(enrich_exc))
            try:
                _log_step(self.subs_logger, step="subscriptions.enrich.rapidapi", status="FINISH", message="rapidapi enrichment done")
            except Exception:
                pass

            # Apply trust policy: auto-select trusted channels and skip LLM for them
            try:
                _log_step(self.subs_logger, step="subscriptions.trust.apply", status="START", message="apply trust policy")
            except Exception:
                pass
            try:
                self._apply_trust_policy(new_videos)
            except Exception as trust_exc:
                self._log_playwright_event("Trust policy application failed", error=str(trust_exc))
            try:
                _log_step(self.subs_logger, step="subscriptions.trust.apply", status="FINISH", message="trust policy applied")
            except Exception:
                pass

            # Resolve channel identifiers to canonical UC IDs and upsert channels first (avoid FK failures)
            resolver = ChannelIdResolver()
            storage_payloads: List[Dict[str, object]] = []
            ensured_uc_channels: Set[str] = set()
            for v in new_videos:
                # Prefer robust derivation of channel identifier from URL
                ch_url = (v.channel_url or v.raw_payload.get("channel_url") or "").strip()
                raw_channel_id = ""
                if ch_url:
                    try:
                        token = ch_url
                        if "/channel/" in token:
                            raw_channel_id = token.split("/channel/")[1].split("/")[0].split("?")[0]
                        elif "/@" in token:
                            handle = token.split("/@")[1].split("/")[0].split("?")[0]
                            raw_channel_id = f"@{handle}" if not handle.startswith("@") else handle
                        elif "/c/" in token:
                            raw_channel_id = token.split("/c/")[1].split("/")[0].split("?")[0]
                        else:
                            raw_channel_id = token.rstrip("/").split("/")[-1].split("?")[0]
                    except Exception:
                        raw_channel_id = ""

                # Resolve to canonical UC… id
                if is_uc_id(raw_channel_id):
                    channel_id = raw_channel_id
                else:
                    try:
                        channel_id = resolver.resolve_uc_from_identifier(raw_channel_id) or raw_channel_id
                    except Exception:
                        channel_id = raw_channel_id

                # Skip if we still don't have a plausible channel id
                if not channel_id:
                    self._log_playwright_event(
                        "feed.persist.skip_no_channel_id",
                        video_id=v.video_id,
                        watch_url=v.watch_url,
                        channel_url=ch_url,
                    )
                    continue

                # Ensure channel row exists (required by videos FK on many schemas); only proceed for canonical UC ids
                if is_uc_id(channel_id):
                    ensured = False
                    try:
                        storage.upsert_channel(
                            yt_channel_id=channel_id,
                            name=v.channel_display_name,
                            canonical_url=ch_url or None,
                            handle=raw_channel_id if str(raw_channel_id).startswith("@") else None,
                            subscriber_text=None,
                            is_subscribed=True,
                        )
                        ensured = True
                        ensured_uc_channels.add(channel_id)
                    except Exception as e:
                        # Best-effort: log and skip payload to avoid FK violation if channel absent
                        try:
                            self._log_playwright_event(
                                "subscriptions.persist.channel_upsert_failed",
                                channel_id=channel_id,
                                error=str(e),
                            )
                        except Exception:
                            pass
                    if ensured:
                        storage_payloads.append(v.as_storage_dict(channel_id))
                else:
                    # Skip non-UC identifiers to avoid FK violations; they will be retried after resolver improves
                    try:
                        self._log_playwright_event(
                            "subscriptions.persist.skip_non_uc_channel",
                            video_id=v.video_id,
                            channel_identifier=raw_channel_id,
                            channel_url=ch_url,
                        )
                    except Exception:
                        pass

            if storage_payloads:
                try:
                    self._log_playwright_event(
                        "subscriptions.persist.batch",
                        total_collected=len(videos),
                        new_count=len(new_videos),
                        payload_count=len(storage_payloads),
                    )
                except Exception:
                    pass
                storage.upsert_videos(storage_payloads)
                try:
                    _log_step(self.subs_logger, step="subscriptions.db.upsert", status="INFO", message="upserted videos", payload_count=len(storage_payloads))
                except Exception:
                    pass
            # log collected feed videos
            from datetime import date as _date
            _cv_dir = Path("logs") / "collected_videos"
            _cv_dir.mkdir(parents=True, exist_ok=True)
            _cv_path = _cv_dir / f"{_date.today().isoformat()}.log"
            with _cv_path.open("a", encoding="utf-8") as f:
                for video in new_videos:
                    f.write(json.dumps({"video": video.as_dict(), "metadata": video.raw_payload}, ensure_ascii=False))
                    f.write("\n")

            # LLM selection (scoped to NEW videos) and audio prefetch to S3
            try:
                # Determine true NEW set against DB as it existed BEFORE upserts, so LLM runs on fresh items
                all_ids: List[str] = [v.video_id for v in videos if getattr(v, "video_id", None)]
                try:
                    # Use the pre-insert existing_ids snapshot computed earlier
                    baseline_existing: Set[str] = set(existing_ids or set())
                except Exception:
                    baseline_existing = set()
                new_ids_now: Set[str] = {vid for vid in all_ids if vid and vid not in baseline_existing}

                if new_ids_now:
                    # Build minimal LLM input matching video_selection_agent expectations
                    def _parse_dur(d: Optional[str]) -> Optional[int]:
                        try:
                            if not d:
                                return None
                            parts = [int(x) for x in str(d).strip().split(":") if x != ""]
                            if not parts:
                                return None
                            sec = 0
                            mult = 1
                            for p in reversed(parts):
                                sec += p * mult
                                mult *= 60
                            return sec
                        except Exception:
                            return None

                    by_id = {v.video_id: v for v in videos if getattr(v, "video_id", None)}
                    llm_items: List[Dict[str, object]] = []
                    # Prepare trust policy status updates
                    trust_updates: List[Tuple[str, str, Optional[str]]] = []
                    selected_ids: List[str] = []
                    
                    for vid in new_ids_now:
                        sv = by_id.get(vid)
                        if not sv:
                            continue
                        
                        # Check if this video was handled by trust policy
                        trust_policy = (sv.raw_payload or {}).get("trust_policy")
                        if trust_policy == "AUTO_SELECTED":
                            trust_updates.append((vid, "SELECTED", None))
                            selected_ids.append(vid)
                            continue
                        elif trust_policy == "AUTO_REJECTED":
                            skip_reason = (sv.raw_payload or {}).get("skip_reason", "UNTRUSTED_CHANNEL")
                            trust_updates.append((vid, "SKIPPED", skip_reason))
                            continue
                        
                        # Only add to LLM items if not handled by trust policy
                        desc = None
                        try:
                            desc = (sv.raw_payload or {}).get("description")
                        except Exception:
                            desc = None
                        llm_items.append({
                            "yt_video_id": vid,
                            "title": sv.title or vid,
                            "description": (desc or ""),
                            "duration_sec": _parse_dur(sv.duration_text),
                        })

                    # Apply trust policy updates first
                    if trust_updates:
                        try:
                            updates6_trust: List[Tuple[Any, ...]] = []
                            for _vid, _st, _reason in trust_updates:
                                if (_st or "").upper() == "SELECTED":
                                    # (yt_video_id, status, skip_reason, select_reason, relevance_score, relevance_rationale)
                                    updates6_trust.append((_vid, "SELECTED", None, "Selected via subscriptions trust policy", None, None))
                                else:
                                    # Clip long reasons to keep within DB column constraints
                                    try:
                                        rclip = (str(_reason).strip() or None) if _reason is not None else None
                                        if rclip and len(rclip) > 200:
                                            rclip = rclip[:200]
                                    except Exception:
                                        rclip = _reason
                                    updates6_trust.append((_vid, "SKIPPED", rclip, None, None, None))
                            storage.update_video_selection_with_score(updates6_trust)
                        except Exception:
                            pass

                    if llm_items:
                        # Switch to HOME selection style prompt/adapter to leverage richer input/output schema
                        try:
                            from src.agents.home_recommendation_selection_agent import (
                                load_prompt as _load_prompt,
                                call_llm as _call_llm,
                            )  # type: ignore
                        except Exception:
                            _load_prompt = None  # type: ignore
                            _call_llm = None  # type: ignore

                        updates: List[Tuple[str, str, Optional[str]]] = []
                        # Extended updates carrying select_reason and scoring for DB API that supports it
                        updates6_llm: List[Tuple[Any, ...]] = []
                        # Normalizer from HOME agent to ensure non-empty reasons and consistent schema
                        try:
                            from src.agents.home_recommendation_selection_agent import (
                                normalize_decision_with_score as _norm_decision,
                            )  # type: ignore
                        except Exception:
                            _norm_decision = None  # type: ignore
                        if _load_prompt and _call_llm:
                            try:
                                _log_step(self.subs_logger, step="subscriptions.llm.call", status="START", message="calling LLM", items=len(llm_items))
                            except Exception:
                                pass
                            try:
                                # Build HOME-style payload expected by the HOME selection prompt
                                # Map from our minimal llm_items (yt_video_id, title, description, duration_sec)
                                # to the richer HOME schema (videoId, title, description, language, durationSec, ...)
                                def _to_home_payload(items: Sequence[Dict[str, object]]) -> List[Dict[str, object]]:
                                    out: List[Dict[str, object]] = []
                                    for it in items:
                                        try:
                                            vid = str(it.get("yt_video_id") or it.get("videoId") or "").strip()
                                        except Exception:
                                            vid = ""
                                        if not vid:
                                            continue
                                        # Find backing SubscriptionVideo (for additional fields like badges/viewCount/watchUrl)
                                        _sv = by_id.get(vid)
                                        # description
                                        try:
                                            desc_val = str(it.get("description") or "")
                                        except Exception:
                                            desc_val = ""
                                        # duration (seconds)
                                        try:
                                            dur = it.get("duration_sec")
                                            duration_sec_val = int(dur) if isinstance(dur, (int, float)) else None
                                        except Exception:
                                            duration_sec_val = None
                                        # viewCount/badges/watchUrl if available
                                        view_count_val = None
                                        badges_val: List[str] = []
                                        watch_url_val = None
                                        if _sv is not None:
                                            try:
                                                rp = _sv.raw_payload or {}
                                                vc = rp.get("viewCount")
                                                if isinstance(vc, (int, float)):
                                                    view_count_val = int(vc)
                                            except Exception:
                                                view_count_val = None
                                            try:
                                                badges_val = list(_sv.badges or [])
                                            except Exception:
                                                badges_val = []
                                            try:
                                                watch_url_val = _sv.watch_url
                                            except Exception:
                                                watch_url_val = None
                                        out.append(
                                            {
                                                "videoId": vid,
                                                "title": it.get("title"),
                                                "description": desc_val,
                                                # Language may be unknown here; leave as lowercased empty string to signal unknown
                                                "language": None,
                                                "durationSec": duration_sec_val,
                                                "channelId": None,
                                                "rankPosition": None,
                                                # Trust policy already handled above; for LLM items keep heuristicSelected False
                                                "heuristicSelected": False,
                                                "heuristicSkipReason": None,
                                                "aiRelevanceScore": None,
                                                "trendProbability": None,
                                                # We are in the subscriptions surface; hint this to the model if helpful
                                                "channelFollowStatus": "subscribed",
                                                "viewCount": view_count_val,
                                                "badges": badges_val,
                                                "watchUrl": watch_url_val,
                                                "notes": "SUBSCRIPTIONS_FEED",
                                            }
                                        )
                                    return out

                                prompt = _load_prompt()
                                home_items = _to_home_payload(llm_items)
                                decisions = _call_llm(prompt, home_items) or []
                                try:
                                    self._log_playwright_event(
                                        "subscriptions.llm.decisions",
                                        items=len(home_items),
                                        decisions=len(decisions),
                                    )
                                except Exception:
                                    pass
                                try:
                                    _log_step(self.subs_logger, step="subscriptions.llm.call", status="FINISH", message="LLM returned decisions", items=len(home_items), decisions=len(decisions))
                                except Exception:
                                    pass
                                for dec in decisions:
                                    try:
                                        # Prefer robust normalization from HOME agent when available
                                        if _norm_decision is not None:
                                            parsed = _norm_decision(dec)
                                            if not parsed:
                                                continue
                                            _vid, _st, _skip, _select, _rationale, _score = parsed
                                            _vid = (_vid or "").strip()
                                            if not _vid or _vid not in new_ids_now:
                                                continue
                                            updates.append((_vid, _st, _skip))
                                            updates6_llm.append((_vid, _st, _skip if _st == "SKIPPED" else None, _select if _st == "SELECTED" else None, _score, _rationale))
                                            if _st == "SELECTED" and _vid not in selected_ids:
                                                selected_ids.append(_vid)
                                        else:
                                            # Local fallback normalization mirroring HOME rules
                                            def _clip200(s: Optional[str]) -> Optional[str]:
                                                if not isinstance(s, str):
                                                    return None
                                                t = s.strip()
                                                return t[:200] if t else None
                                            _vid = str(dec.get("videoId") or dec.get("video_id") or "").strip()
                                            if not _vid or _vid not in new_ids_now:
                                                continue
                                            _st = str(dec.get("status") or "").strip().upper()
                                            if _st not in {"SELECTED", "SKIPPED"}:
                                                continue
                                            _rationale = _clip200(dec.get("rationale"))
                                            if _st == "SELECTED":
                                                _select = _clip200(dec.get("select_reason") or dec.get("selectReason") or dec.get("reason"))
                                                updates.append((_vid, _st, None))
                                                _sraw = dec.get("relevanceScore") or dec.get("relevance_score") or dec.get("score")
                                                try:
                                                    _score_val = float(_sraw) if isinstance(_sraw, (int, float, str)) and str(_sraw).strip() != "" else None
                                                except Exception:
                                                    _score_val = None
                                                updates6_llm.append((_vid, "SELECTED", None, _select, _score_val, _rationale))
                                                if _vid not in selected_ids:
                                                    selected_ids.append(_vid)
                                            else:
                                                _skip = _clip200(dec.get("skip_reason") or dec.get("skipReason") or dec.get("reason"))
                                                updates.append((_vid, _st, _skip))
                                                _sraw = dec.get("relevanceScore") or dec.get("relevance_score") or dec.get("score")
                                                try:
                                                    _score_val = float(_sraw) if isinstance(_sraw, (int, float, str)) and str(_sraw).strip() != "" else None
                                                except Exception:
                                                    _score_val = None
                                                updates6_llm.append((_vid, "SKIPPED", _skip, None, _score_val, _rationale))
                                    except Exception:
                                        continue
                            except Exception:
                                updates = []
                                updates6_llm = []
                        # Don't fallback to SKIPPED - let videos remain NEW for later LLM processing
                        if not updates:
                            try:
                                self._log_playwright_event(
                                    "subscriptions.llm.no_decisions",
                                    items=len(llm_items),
                                    new_ids=len(new_ids_now),
                                )
                            except Exception:
                                pass
                            try:
                                _log_step(self.subs_logger, step="subscriptions.llm.no_decisions", status="INFO", message="no decisions from LLM", items=len(llm_items), new_ids=len(new_ids_now))
                            except Exception:
                                pass
                            # Keep videos as NEW to allow later processing

                        # Apply DB updates (prefer LLM-enriched 6-tuples only)
                        if updates6_llm:
                            try:
                                # Deduplicate by video id; first occurrence wins
                                final_updates6: List[Tuple[Any, ...]] = []
                                seen_ids_set: Set[str] = set()
                                for tup in updates6_llm:
                                    try:
                                        _vid0 = str(tup[0]).strip()
                                    except Exception:
                                        _vid0 = ""
                                    if not _vid0 or _vid0 in seen_ids_set:
                                        continue
                                    seen_ids_set.add(_vid0)
                                    final_updates6.append(tup)
                                if final_updates6:
                                    storage.update_video_selection_with_score(final_updates6)
                            except Exception:
                                pass
                            try:
                                _log_step(self.subs_logger, step="subscriptions.db.update_selection", status="INFO", message="applied selection updates", updated=len(updates6_llm))
                            except Exception:
                                pass

                        # Background audio prefetch for SELECTED videos
                        if selected_ids:
                            try:
                                from src.services import audio_prefetch  # type: ignore
                                watch_by_id: Dict[str, str] = {}
                                metadata_by_id: Dict[str, Any] = {}
                                for _vid in selected_ids:
                                    try:
                                        vref = by_id.get(_vid)
                                        if vref and vref.watch_url:
                                            watch_by_id[_vid] = vref.watch_url
                                        else:
                                            watch_by_id[_vid] = f"https://www.youtube.com/watch?v={_vid}"
                                        if vref and hasattr(vref, "raw_payload") and isinstance(vref.raw_payload, dict):
                                            _rapi = vref.raw_payload.get("rapidapi")
                                            if _rapi is not None:
                                                metadata_by_id[_vid] = _rapi
                                    except Exception:
                                        watch_by_id[_vid] = f"https://www.youtube.com/watch?v={_vid}"
                                for _vid in selected_ids:
                                    try:
                                        audio_prefetch.enqueue(_vid, watch_by_id.get(_vid), metadata_by_id.get(_vid))
                                    except Exception:
                                        continue
                                # Optional short join to let daemon threads start writes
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
                                pass
                            try:
                                _log_step(self.subs_logger, step="subscriptions.audio.prefetch", status="INFO", message="queued audio prefetch", selected_count=len(selected_ids))
                            except Exception:
                                pass
            except Exception:
                # Best-effort: never block subscriptions ingestion on LLM/prefetch issues
                pass
        summary = ChannelIngestionSummary(
            yt_channel_id="feed",
            channel_display_name="Subscriptions Feed",
            new_video_records=new_videos,
            known_video_count=len(existing_ids) + len(new_videos),
            full_scrape_complete=True,
        )
        return summary

    def _enrich_with_rapidapi_metadata(self, videos: List[SubscriptionVideo]) -> None:
        """
        Fetch RapidAPI metadata for collected video IDs and enrich both:
          - In-memory video payloads (raw_payload, fields like viewCount/thumbnail/description)
          - Database videos table (view_count, duration_sec, description, thumbnail_url, published_at, etc.)
        This runs before LLM selection so richer details are available.
        """
        # Gather unique video IDs
        video_ids: List[str] = []
        seen_ids: Set[str] = set()
        for video in videos:
            vid = (video.video_id or "").strip()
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

        # Enrich subscription videos
        for video in videos:
            vid = (video.video_id or "").strip()
            if not vid:
                continue
            res = by_id.get(vid)
            if not res or not bool(res.get("ok")):
                continue
            data = res.get("data") or {}
            vd = data.get("videoDetails") or {}

            # Extract fields
            title = (data.get("title") or vd.get("title") or "").strip() or None
            description = (data.get("description") or data.get("shortDescription") or vd.get("shortDescription") or "").strip() or None
            view_count = _to_int(data.get("viewCount") or data.get("view_count") or vd.get("viewCount"))
            like_count = _to_int(data.get("likeCount") or data.get("likes") or data.get("like_count"))
            comment_count = _to_int(data.get("commentCount") or data.get("comments") or data.get("comment_count"))
            duration_sec = _to_int(data.get("lengthSeconds") or vd.get("lengthSeconds"))
            thumbnail_url = _pick_url(data) or _pick_url(vd)

            # Enrich in-memory video object
            video.raw_payload = dict(video.raw_payload or {})
            video.raw_payload["rapidapi"] = data
            if view_count is not None:
                video.raw_payload["viewCount"] = view_count
            if like_count is not None:
                video.raw_payload["likeCount"] = like_count
            if comment_count is not None:
                video.raw_payload["commentCount"] = comment_count
            if description:
                video.raw_payload["description"] = description
            if thumbnail_url:
                video.raw_payload["thumbnailUrl"] = thumbnail_url
            # If we have a duration in seconds and no readable duration, add a hint to payload
            if duration_sec is not None and not video.duration_text:
                try:
                    h = duration_sec // 3600
                    m = (duration_sec % 3600) // 60
                    s = duration_sec % 60
                    video.raw_payload["durationText"] = f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:d}:{s:02d}"
                except Exception:
                    pass

        try:
            self._log_playwright_event("RapidAPI enrichment completed for subscriptions", video_count=len(video_ids))
        except Exception:
            pass

    def _apply_trust_policy(self, videos: List[SubscriptionVideo]) -> None:
        """
        Identify videos from channels whose trust tag has:
          - auto_select = TRUE: mark SELECTED immediately (skip LLM) and tag TRUSTED_VIDEO
          - auto_reject = TRUE: mark for REJECTED immediately (skip LLM) with reason UNTRUSTED_CHANNEL
        """
        if not videos or not self.postgres_url:
            return

        # Gather channel ids and mapping to videos
        channel_ids: Set[str] = set()
        videos_by_channel: Dict[str, List[SubscriptionVideo]] = {}
        for video in videos:
            # Extract channel ID from raw payload, URL, or display name
            ch = None
            try:
                ch = str((video.raw_payload or {}).get("yt_channel_id") or "").strip()
            except Exception:
                ch = None
            
            if not ch and video.channel_url:
                # Extract from URL
                if "/channel/" in video.channel_url:
                    ch = video.channel_url.split("/channel/")[1].split("/")[0].split("?")[0]
                elif "/@" in video.channel_url:
                    handle = video.channel_url.split("/@")[1].split("/")[0].split("?")[0]
                    ch = f"@{handle}" if not handle.startswith("@") else handle
                elif "/c/" in video.channel_url:
                    ch = video.channel_url.split("/c/")[1].split("/")[0].split("?")[0]

            if ch:
                channel_ids.add(ch.lower())
                if ch.lower() not in videos_by_channel:
                    videos_by_channel[ch.lower()] = []
                videos_by_channel[ch.lower()].append(video)

        if not channel_ids:
            return

        # Query storage for trusted/untrusted channel ids
        storage = PostgresStorage(self.postgres_url)
        trusted_ids: Set[str] = set()
        untrusted_ids: Set[str] = set()
        try:
            trusted_ids = storage.get_trusted_channel_ids(tuple(channel_ids)) or set()
        except Exception:
            try:
                self._log_playwright_event("Trust lookup (auto_select) failed; skipping auto-select.")
            except Exception:
                pass
            trusted_ids = set()
        try:
            # get_untrusted_channel_ids may not exist on older storage versions
            if hasattr(storage, "get_untrusted_channel_ids"):
                untrusted_ids = storage.get_untrusted_channel_ids(tuple(channel_ids)) or set()
        except Exception:
            try:
                self._log_playwright_event("Trust lookup (auto_reject) failed; skipping auto-reject.")
            except Exception:
                pass
            untrusted_ids = set()
        finally:
            storage.close()

        auto_selected_count = 0
        auto_rejected_count = 0
        
        # Apply trust policy to videos
        for ch_id_lower, ch_videos in videos_by_channel.items():
            if ch_id_lower in trusted_ids:
                # Auto-select videos from trusted channels
                for video in ch_videos:
                    # Mark as selected in raw_payload for later LLM filtering
                    video.raw_payload = dict(video.raw_payload or {})
                    video.raw_payload["trust_policy"] = "AUTO_SELECTED"
                    video.raw_payload["selected_by"] = "TRUST_POLICY"
                    auto_selected_count += 1
            elif ch_id_lower in untrusted_ids:
                # Auto-reject videos from untrusted channels
                for video in ch_videos:
                    # Mark as rejected in raw_payload for later LLM filtering
                    video.raw_payload = dict(video.raw_payload or {})
                    video.raw_payload["trust_policy"] = "AUTO_REJECTED"
                    video.raw_payload["skip_reason"] = "UNTRUSTED_CHANNEL"
                    auto_rejected_count += 1

        try:
            self._log_playwright_event(
                "Trust policy applied to subscriptions",
                auto_selected=auto_selected_count,
                auto_rejected=auto_rejected_count,
                total_videos=len(videos),
            )
        except Exception:
            pass

    def _save_fullpage_screenshot(self, page: Page, *, surface: str = "SUBSCRIPTIONS") -> None:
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
            ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            filename = f"{surface}_{ts}.png"
            bucket = os.getenv("SCREENSHOT_S3_BUCKET")
            if bucket:
                # Capture to memory, then upload
                try:
                    data: bytes = page.screenshot(full_page=True)
                except Exception:
                    # Fallback to non-full if full fails
                    data = page.screenshot()
                try:
                    import boto3  # lazy import
                    s3 = boto3.client(
                        "s3",
                        region_name=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or None,
                    )
                    prefix = (os.getenv("SCREENSHOT_S3_PREFIX") or "screenshots").strip("/")
                    s3_key = f"{prefix}/{filename}"
                    extra_args = {"ContentType": "image/png"}
                    acl = os.getenv("SCREENSHOT_S3_ACL")
                    if acl:
                        extra_args["ACL"] = acl
                    s3.put_object(Bucket=bucket, Key=s3_key, Body=data, **extra_args)
                    try:
                        self._log_playwright_event(
                            "Uploaded full-page screenshot to S3",
                            surface=surface,
                            bucket=bucket,
                            key=s3_key,
                        )
                    except Exception:
                        pass
                    return
                except Exception:
                    # fall back to local save
                    pass
            # Local save
            out_dir: _Path = getattr(self, "screenshot_dir", self.root_path / "logs" / "screenshots")
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            out_path = out_dir / filename
            try:
                page.screenshot(path=str(out_path), full_page=True)
            except Exception:
                page.screenshot(path=str(out_path))
            try:
                self._log_playwright_event("Saved full-page screenshot locally", surface=surface, path=str(out_path))
            except Exception:
                pass
        except Exception:
            # Non-critical
            try:
                self._log_playwright_event("Full-page screenshot capture failed", surface=surface)
            except Exception:
                pass

if __name__ == "__main__":
    collector = SubscriptionCollector()
    results = collector.collect()
    for result in results:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
