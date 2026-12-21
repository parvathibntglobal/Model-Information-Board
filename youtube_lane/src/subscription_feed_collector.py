from __future__ import annotations

import json
import logging
import re
import time
import os
from pathlib import Path
from datetime import datetime
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional, Any, Tuple  # PORT FIX (2026-12-14): Tuple was used, never imported (ruff F821)

from playwright.sync_api import sync_playwright

from src.browser_lock import browser_profile_lock
# PORT FIX (LANE RULE, 2026-12-14): a block page switches YouTube off (shared_browser).
from src.shared_browser import YouTubeObjected, check_page
from src.subscription_collector import (
    AuthenticationRequiredError,
    ChannelEntry,
    SubscriptionCollector,
    SubscriptionVideo,
)
from src.settings_provider import get_setting_value
from src.storage import PostgresStorage
from src.telemetry import build_client_from_config, IngestionSource, IngestionStatus, RunTracker
from src.anti_detection import AntiDetectionGuard, AntiDetectionConfig
from src.services.channel_id_resolver import ChannelIdResolver, is_uc_id
from src.services import llm_waiting as _llm_waiting  # PORT FIX (ours, #795 review)
from src.pipeline_logger import get_logger as _get_pl_logger, log_step as _log_step

if TYPE_CHECKING:
    from src.storage import ChannelIngestionState, PostgresStorage

logger = logging.getLogger(__name__)


@dataclass
class FeedChannelBundle:
    channel: ChannelEntry
    videos: List[SubscriptionVideo] = field(default_factory=list)
    metadata: Dict[str, Optional[str]] = field(default_factory=dict)
    card_count: int = 0


class FeedSubscriptionCollector(SubscriptionCollector):
    """Collects YouTube subscription feed videos using Playwright with automatic login handling."""

    def __init__(self, n_videos: int = 50, headless: Optional[bool] = None):
        super().__init__(headless=headless)
        # Use DB settings with fallback to env/config
        self.n_videos = int(get_setting_value("SUBSCRIPTIONS_INITIAL_FULL_LIMIT", str(n_videos)))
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
        self.screenshot_dir = self._resolve_path(screenshot_dir_value)

        # Subscriptions step logger -> logs/subscriptions.log
        try:
            self.subs_logger = _get_pl_logger("subscriptions")
        except Exception:
            self.subs_logger = logging.getLogger("yt.subscriptions")

    def collect(self) -> List[FeedChannelBundle]:
        logger.info("Starting YouTube subscription feed collection (with project auth)...")
        # initialize database storage
        storage = PostgresStorage(self.postgres_url)

        # Initialize telemetry for SUBSCRIPTIONS runs so /jobs/status can compute last-run windows
        client = build_client_from_config(self.config_path)
        tracker = RunTracker(client=client, source=IngestionSource.SUBSCRIPTIONS)
        status = IngestionStatus.SUCCESS

        try:
            try:
                _log_step(self.subs_logger, step="subscriptions.run", status="START", message="feed collector started", headless=bool(self.headless), n_videos=self.n_videos)
            except Exception:
                pass
            # determine if this is the first run via ingestion state
            state = storage.get_channel_states(["feed"]).get("feed")
            configured_first_run = not state.initial_full_scrape_completed if state else True

            # Scrape with auto-login recovery. Multi-strategy:
            #   1. Precheck credentials and persistent-context dir before spawning login
            #   2. Run YouTubeLogin subprocess (force_reauth=True) — wipes stale profile
            #   3. VERIFY login actually worked by inspecting cookies in the persistent-context dir
            #   4. If verify fails, try again with manual-login mode (headful, waits for user)
            #   5. Retry scrape only after verification passes
            videos = []
            live_streams = []
            encountered_existing = False
            max_auth_attempts = 2
            for auth_attempt in range(1, max_auth_attempts + 1):
                try:
                    videos, live_streams, encountered_existing = self._scrape_subscriptions(first_run=configured_first_run)
                    break  # success
                except AuthenticationRequiredError as auth_exc:
                    logger.warning(
                        "Subscription scrape hit AuthenticationRequiredError (attempt %d/%d): %s",
                        auth_attempt, max_auth_attempts, auth_exc,
                    )
                    try:
                        _log_step(self.subs_logger, step="subscriptions.run", status="AUTH_RECOVERY",
                                  attempt=auth_attempt, max_attempts=max_auth_attempts,
                                  message="triggering automatic login", error=str(auth_exc))
                    except Exception:
                        pass
                    if auth_attempt >= max_auth_attempts:
                        logger.error("Auto-login gave up after %d attempts.", max_auth_attempts)
                        try:
                            _log_step(self.subs_logger, step="subscriptions.run", status="AUTH_RECOVERY_FAILED",
                                      message=f"exhausted {max_auth_attempts} login attempts", error=str(auth_exc))
                        except Exception:
                            pass
                        raise

                    # Step 1: resolve the SAME persistent-context dir the scraper uses
                    pctx_path = self._resolve_persistent_context_path()
                    logger.info("Auto-login: using persistent_context_dir=%s", pctx_path)

                    # Step 2: precheck credentials
                    from src.settings_provider import get_secret as _get_secret
                    yt_email = _get_secret("YT_EMAIL") or os.getenv("YT_EMAIL")
                    yt_password = _get_secret("YT_PASSWORD") or os.getenv("YT_PASSWORD")
                    has_creds = bool(yt_email and yt_password)
                    if not has_creds:
                        logger.warning(
                            "Auto-login: YT_EMAIL/YT_PASSWORD not set. Will run in MANUAL login mode — "
                            "a Chromium window will open; complete Google sign-in within YT_LOGIN_MANUAL_TIMEOUT_MS (default 180s)."
                        )
                        try:
                            _log_step(self.subs_logger, step="subscriptions.run", status="AUTH_MANUAL_MODE",
                                      message="YT_EMAIL/YT_PASSWORD missing — manual browser login required")
                        except Exception:
                            pass

                    # Step 3: invoke login subprocess (wipes profile via force_reauth=True)
                    try:
                        from src.authentication_recovery import recover_authentication
                        recover_authentication(
                            reason="subscription feed not authenticated",
                            persistent_context_dir=pctx_path,
                            headless=False,  # always headful — more reliable through consent/MFA screens
                            env_file=self.root_path / ".env",
                        )
                    except Exception as login_exc:
                        logger.error("Login subprocess failed: %s", login_exc)
                        try:
                            _log_step(self.subs_logger, step="subscriptions.run", status="AUTH_LOGIN_SUBPROCESS_FAILED",
                                      error=str(login_exc))
                        except Exception:
                            pass
                        # Bubble up so operator sees the real cause
                        raise AuthenticationRequiredError(
                            f"Login subprocess failed: {login_exc}. "
                            f"Check YT_EMAIL/YT_PASSWORD in .env and persistent_context_dir={pctx_path}"
                        ) from login_exc

                    # Step 4: VERIFY login actually wrote valid auth cookies
                    verified, verify_reason = self._verify_youtube_login(pctx_path)
                    if not verified:
                        logger.error("Auto-login verification FAILED: %s", verify_reason)
                        try:
                            _log_step(self.subs_logger, step="subscriptions.run", status="AUTH_VERIFY_FAILED",
                                      reason=verify_reason, context_dir=str(pctx_path))
                        except Exception:
                            pass
                        # Will retry on next iteration (force_reauth wipes profile again)
                        continue
                    logger.info("Auto-login verified: %s. Retrying subscription scrape...", verify_reason)
                    try:
                        _log_step(self.subs_logger, step="subscriptions.run", status="AUTH_VERIFIED",
                                  message="cookies present; retrying scrape", reason=verify_reason)
                    except Exception:
                        pass
                    # Loop continues — next iteration calls _scrape_subscriptions again

            # Reconnect DB after potentially long scraping session (PgBouncer may kill idle connections)
            logger.info("Scraping complete, verifying DB connection is still alive...")
            storage.reconnect_if_needed()
            logger.info("DB connection verified, proceeding to save %d videos + %d live streams",
                        len(videos), len(live_streams))

            # 📝 Log collected feed videos and metadata
            from datetime import date as _date
            _cv_dir = self.root_path / "logs" / "collected_videos"
            _cv_dir.mkdir(parents=True, exist_ok=True)
            log_file = _cv_dir / f"{_date.today().isoformat()}.log"
            with log_file.open("a", encoding="utf-8") as f:
                for vid in videos + live_streams:
                    f.write(json.dumps({"video": vid, "metadata": vid.get("metadata", {})}, ensure_ascii=False))
                    f.write("\n")

            # determine feed ingestion state and new items
            raw_items = videos + live_streams
            tracker.inc("found_total", len(raw_items))

            # ─── Publish-time freshness filter ───────────────────────────────
            # Drop videos whose `uploaded` text indicates they are older than
            # SUBSCRIPTIONS_PUBLISH_WINDOW_HOURS (default 24h). This guarantees
            # the daily run only scores videos actually published in the last
            # 24h, not just videos new to our DB.
            try:
                _window_h = int(os.getenv("SUBSCRIPTIONS_PUBLISH_WINDOW_HOURS", "24"))
            except ValueError:
                _window_h = 24

            def _within_window(uploaded_text: Optional[str], window_hours: int) -> bool:
                """Return True if `uploaded_text` (e.g. '2 hours ago') is within window."""
                if not uploaded_text:
                    # Unknown publish time — be permissive; the LLM scorer will judge.
                    return True
                t = str(uploaded_text).strip().lower()
                if "stream" in t or "live" in t or "premier" in t:
                    return True  # live/streaming content — pass through
                # Strip common prefixes and find a number + unit
                m = re.search(
                    r"(\d+)\s*(second|minute|hour|day|week|month|year)s?\s*ago",
                    t,
                )
                if not m:
                    # Couldn't parse — let it through; downstream will handle.
                    return True
                qty = int(m.group(1))
                unit = m.group(2)
                hours = {
                    "second": qty / 3600,
                    "minute": qty / 60,
                    "hour":   qty,
                    "day":    qty * 24,
                    "week":   qty * 24 * 7,
                    "month":  qty * 24 * 30,   # approximate
                    "year":   qty * 24 * 365,  # approximate
                }.get(unit, 0)
                return hours <= window_hours

            _before = len(raw_items)
            raw_items = [v for v in raw_items if _within_window(v.get("uploaded"), _window_h)]
            _filtered = _before - len(raw_items)
            tracker.inc("filtered_old_uploads", _filtered)
            tracker.inc("found", len(raw_items))  # keep existing dashboards working
            if _filtered:
                logger.info(
                    "Publish-window filter: kept %d/%d items (window=%dh, dropped %d as stale)",
                    len(raw_items), _before, _window_h, _filtered,
                )
            # Compute unique channels encountered in this feed run (scraped), regardless of newness
            scraped_channel_ids: set[str] = set()
            for _vid in raw_items:
                _cu = (_vid.get("channel_url") or "").strip()
                _cid = _cu.rstrip("/").split("/")[-1] if _cu else (str(_vid.get("channel") or "").strip())
                if _cid:
                    scraped_channel_ids.add(_cid)
            # Persist channel scraping counts into ingestion_runs.counters
            tracker.inc("channelsScraped", len(scraped_channel_ids))
            # Backward-compatible alias so dashboards can read a generic key
            tracker.inc("channels", len(scraped_channel_ids))

            existing_ids = storage.get_existing_video_ids([v["video_id"] for v in raw_items])
            new_items = [vid for vid in raw_items if vid["video_id"] not in existing_ids]
            tracker.inc("new", len(new_items))

            logger.info(
                f"Processing {len(new_items)} new items from {len(raw_items)} total scraped ({len(existing_ids)} existing)."
            )
            bundles: List[FeedChannelBundle] = []
            seen_channels: Dict[str, FeedChannelBundle] = {}
            # ensure no duplicate videos by ID
            seen_video_ids: set[str] = set()

            for vid in new_items:
                logger.info(f"Grouping vid={vid.get('video_id')} url={vid.get('channel_url')}")
                if vid["video_id"] in seen_video_ids:
                    continue
                seen_video_ids.add(vid["video_id"])
                try:
                    sub_vid = SubscriptionVideo(
                        video_id=vid["video_id"],
                        title=vid["title"],
                        watch_url=vid["url"],
                        published_text=vid.get("uploaded"),
                        view_count_text=vid.get("views"),
                        duration_text=vid.get("duration"),
                        badges=[],
                        raw_payload=vid,
                        channel_display_name=vid.get("channel"),
                        channel_handle=None,
                        channel_url=vid.get("channel_url"),
                    )
                    channel_url = vid.get("channel_url") or ""
                    channel_id = channel_url.split("/")[-1] if channel_url else ""
                    if channel_url in seen_channels:
                        seen_channels[channel_url].videos.append(sub_vid)
                    else:
                        bundle = FeedChannelBundle(
                            channel=ChannelEntry(
                                yt_channel_id=channel_id,
                                display_name=vid.get("channel"),
                                url=channel_url
                            ),
                            videos=[sub_vid]
                        )
                        bundles.append(bundle)
                        seen_channels[channel_url] = bundle
                except Exception as e:
                    logger.exception(f"Error creating SubscriptionVideo object: {e}")

            logger.info(f"Total collected bundles: {len(bundles)}")
            try:
                _log_step(self.subs_logger, step="subscriptions.feed.group", status="INFO", message="grouped channel bundles", bundles=len(bundles))
            except Exception:
                pass

            # Pre-ensure channels exist to avoid FK violations when inserting videos
            try:
                resolver = ChannelIdResolver()
                pre_uc_ids: set[str] = set()
                for _vid in raw_items:
                    channel_url = (_vid.get("channel_url") or None)
                    raw_channel_id = ""
                    if channel_url:
                        try:
                            token = channel_url.strip()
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
                    if raw_channel_id:
                        if is_uc_id(raw_channel_id):
                            uc = raw_channel_id
                        else:
                            try:
                                uc = resolver.resolve_uc_from_identifier(raw_channel_id) or ""
                            except Exception:
                                uc = ""
                        if uc and is_uc_id(uc):
                            pre_uc_ids.add(uc)

                if pre_uc_ids:
                    for uc_id in sorted(pre_uc_ids):
                        try:
                            storage.upsert_channel(
                                yt_channel_id=uc_id,
                                name=None,
                                canonical_url=None,
                                handle=None,
                                subscriber_text=None,
                                is_subscribed=True,
                            )
                        except Exception:
                            # Best-effort: continue; per-video path will also attempt upsert
                            continue
            except Exception:
                # Do not fail collection if pre-ensure step hits an unexpected error
                pass

            # persist videos from all scraped items (update views for existing too)
            unique_channel_ids: set[str] = set()
            # Initialize channel resolver for converting handles to UC IDs (also used above)
            resolver = ChannelIdResolver()

            logger.info("Starting DB persist for %d scraped videos...", len(raw_items))
            persist_ok = 0
            persist_fail = 0
            # Buffer of items to insert into home_run_items after persist loop completes.
            # This is what the /logs/{id} UI queries to show what this run collected.
            run_mapping_buffer: list[Dict[str, Any]] = []

            for idx, vid in enumerate(raw_items):
                channel_url = (vid.get("channel_url") or None)
                # Derive a robust channel_id from URL: prefer /channel/UC..., else /@handle, else /c/...
                raw_channel_id = ""
                if channel_url:
                    try:
                        token = channel_url.strip()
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
                # If we still couldn't derive a channel_id, skip persisting this video (avoid writing 'Unknown')
                if not raw_channel_id:
                    logger.warning(f"feed.persist.skip_no_channel_id video_id={vid.get('video_id')} url={vid.get('url')}")
                    persist_fail += 1
                    continue

                # Resolve handles to canonical UC IDs to satisfy foreign key constraint
                if is_uc_id(raw_channel_id):
                    channel_id = raw_channel_id
                else:
                    # Try to resolve handle/URL to UC ID
                    resolved_uc = resolver.resolve_uc_from_identifier(raw_channel_id)
                    channel_id = resolved_uc if resolved_uc else raw_channel_id

                unique_channel_ids.add(channel_id)

                try:
                    # Upsert channel first to ensure FK target exists
                    storage.upsert_channel(
                        yt_channel_id=channel_id,
                        name=vid.get("channel"),
                        canonical_url=channel_url or None,
                        handle=raw_channel_id if raw_channel_id.startswith("@") else None,
                        subscriber_text=None,
                        is_subscribed=True,
                    )
                    payload = {
                        "yt_video_id": vid["video_id"],
                        "yt_channel_id": channel_id,
                        "title": vid["title"],
                        "watch_url": vid["url"],
                        "duration_text": vid.get("duration"),
                        "view_count_text": vid.get("views"),
                        "published_text": vid.get("uploaded"),
                        "feed_type": "SUBSCRIPTION",
                        "raw_payload": vid,
                    }
                    storage.upsert_videos([payload])
                    persist_ok += 1
                    # Buffer mapping for home_run_items (flushed after loop)
                    run_mapping_buffer.append({
                        "yt_video_id": vid["video_id"],
                        "surface": "SUBSCRIPTIONS",
                        "rank_position": idx,
                        "is_short": False,
                        "collected_at": None,  # DB default NOW()
                        "context": {
                            "feed_url": vid.get("url"),
                            "channel_url": vid.get("channel_url"),
                        },
                    })
                except Exception as e:
                    persist_fail += 1
                    logger.warning("feed.persist.fail video_id=%s error=%s", vid.get("video_id"), e)
                    # Try to reconnect for next iteration
                    try:
                        storage.reconnect_if_needed()
                    except Exception:
                        pass

                # Progress log every 50 videos
                if (idx + 1) % 50 == 0:
                    logger.info("Persist progress: %d/%d done (%d ok, %d failed)",
                                idx + 1, len(raw_items), persist_ok, persist_fail)

            logger.info("Persist complete: %d ok, %d failed out of %d total", persist_ok, persist_fail, len(raw_items))

            # Count persisted actual successful inserts
            tracker.inc("persisted", persist_ok)
            # Also record channel scraping/upserts in this ingestion run
            tracker.inc("channels", len(unique_channel_ids))

            # Flush home_run_items mapping so /logs/{run_id} UI can show these videos.
            # This mirrors the HOME collector pattern and makes the run-details endpoint
            # work correctly (no more fallback-query guessing).
            if run_mapping_buffer:
                try:
                    conn_sel = storage._ensure_conn()
                    run_id_val = None
                    try:
                        with conn_sel.cursor() as cur_sel:
                            cur_sel.execute(
                                "SELECT id FROM ingestion_runs WHERE source = %s AND started_at = %s ORDER BY id DESC LIMIT 1",
                                ("SUBSCRIPTIONS", tracker.started_at),
                            )
                            row = cur_sel.fetchone()
                            if row:
                                run_id_val = str(row["id"] if isinstance(row, dict) else row[0])
                    except Exception as _sel_err:
                        logger.warning("home_run_items.insert skipped (SELECT run_id failed): %s", _sel_err)

                    if run_id_val:
                        items_to_insert = [{**it, "run_id": run_id_val} for it in run_mapping_buffer]
                        storage.insert_home_run_items(items_to_insert)
                        logger.info("home_run_items.insert SUBSCRIPTIONS: %d items run_id=%s",
                                    len(items_to_insert), run_id_val)
                        try:
                            _log_step(self.subs_logger, step="subscriptions.feed.persist",
                                      status="HOME_RUN_ITEMS", message="mapping saved",
                                      run_id=run_id_val, count=len(items_to_insert))
                        except Exception:
                            pass
                    else:
                        logger.warning("home_run_items.insert skipped: could not resolve run_id for started_at=%s",
                                       tracker.started_at)
                except Exception as _hri_err:
                    logger.exception("Failed to insert SUBSCRIPTIONS home_run_items mapping: %s", _hri_err)

            # ================================================================
            # ROUND 1: LLM Selection — clean, title+description only
            # ================================================================
            # PORT FIX (ours, #795 review): videos an unanswered call left
            # waiting rejoin round 1 (only new videos are ever sent, so nothing
            # else would send them again), rebuilt from their stored row.
            _waiting_rows: List[Dict[str, Any]] = []
            try:
                storage.reconnect_if_needed()
                _waiting_rows = _llm_waiting.still_new(
                    storage._ensure_conn(), "subscriptions",
                    exclude=[v["video_id"] for v in new_items],
                )
                if _waiting_rows:
                    logger.info("ROUND 1 — %d video(s) left waiting by an earlier run rejoin", len(_waiting_rows))
            except Exception as _wait_err:
                logger.warning("ROUND 1 — waiting videos not read (they stay listed): %s", _wait_err)
            try:
                if new_items or _waiting_rows:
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

                    # Build simple LLM payload — just scraped data, no DB lookups
                    llm_payload: List[Dict[str, object]] = []
                    for vid in new_items:
                        llm_payload.append({
                            "videoId": vid["video_id"],
                            "title": vid.get("title") or vid["video_id"],
                            "description": str(vid.get("description") or "")[:400],
                            "durationSec": _parse_dur(vid.get("duration")),
                            "channelFollowStatus": "subscribed",
                            "viewCountText": vid.get("views"),
                            "publishedText": vid.get("uploaded"),
                            "badges": [],
                            "notes": "SUBSCRIPTIONS_FEED",
                        })
                    for _w in _waiting_rows:  # PORT FIX (ours, #795 review)
                        llm_payload.append({
                            "videoId": _w["yt_video_id"],
                            "title": _w.get("title") or _w["yt_video_id"],
                            "description": str(_w.get("description") or "")[:400],
                            "durationSec": _w.get("duration_sec"),
                            "channelFollowStatus": "subscribed",
                            "viewCountText": (f"{_w['view_count']} views"
                                              if _w.get("view_count") is not None else None),
                            "publishedText": None,
                            "badges": [],
                            "notes": "SUBSCRIPTIONS_FEED",
                        })

                    logger.info("ROUND 1 — LLM selection: %d new videos (title+description only, no virality)", len(llm_payload))

                    try:
                        from src.agents.home_recommendation_selection_agent import (
                            load_prompt as _load_prompt,
                            call_llm as _call_llm,
                            normalize_decision_with_score as _norm_decision,
                        )
                    except Exception:
                        _load_prompt = None
                        _call_llm = None
                        _norm_decision = None

                    selected_count = 0
                    skipped_count = 0
                    updates6_llm: List[Tuple[Any, ...]] = []

                    if _load_prompt and _call_llm and _norm_decision:
                        try:
                            _log_step(self.subs_logger, step="subscriptions.llm.call", status="START",
                                      message="LLM selection round 1", items=len(llm_payload))
                        except Exception:
                            pass

                        prompt = _load_prompt()

                        # Chunk into batches of 20 to avoid token limits
                        _LLM_CHUNK = 20
                        total_chunks = (len(llm_payload) + _LLM_CHUNK - 1) // _LLM_CHUNK
                        logger.info("Sending %d videos in %d chunks (size=%d)", len(llm_payload), total_chunks, _LLM_CHUNK)

                        # PORT FIX (ours, #795 review): the team's chunk loop, in
                        # llm_waiting.ask_in_chunks; chunks no model answered
                        # because of our own limits wait for the next run.
                        all_decisions, _waiting_now = _llm_waiting.ask_in_chunks(
                            lambda _chunk: _call_llm(prompt, _chunk), llm_payload, _LLM_CHUNK,
                            on_chunk=lambda _n, _c, _got: logger.info(
                                "LLM chunk %d/%d: %d decisions", _n + 1, total_chunks, len(_got)),
                            on_error=lambda _n, _err: logger.warning(
                                "LLM chunk %d/%d failed: %s", _n + 1, total_chunks, _err),
                        )

                        # Process decisions
                        for dec in all_decisions:
                            parsed = _norm_decision(dec)
                            if not parsed:
                                continue
                            _vid, _st, _skip, _select, _rationale, _score = parsed
                            _vid = (_vid or "").strip()
                            if not _vid:
                                continue
                            updates6_llm.append((_vid, _st, _skip if _st == "SKIPPED" else None,
                                                 _select if _st == "SELECTED" else None, _score, _rationale))
                            if _st == "SELECTED":
                                selected_count += 1
                            elif _st == "SKIPPED":
                                skipped_count += 1

                        # Save LLM decisions to DB
                        if updates6_llm:
                            storage.reconnect_if_needed()
                            storage.update_video_selection_with_score(updates6_llm)
                            logger.info("ROUND 1 complete: %d selected, %d skipped out of %d",
                                        selected_count, skipped_count, len(updates6_llm))
                        # PORT FIX (ours, #795 review): the unanswered wait; the decided leave.
                        if _waiting_now:
                            _llm_waiting.add("subscriptions", list(_waiting_now),
                                             next(iter(_waiting_now.values())))
                        _llm_waiting.done("subscriptions", [t[0] for t in updates6_llm])

                        try:
                            _log_step(self.subs_logger, step="subscriptions.llm.call", status="FINISH",
                                      message="LLM selection done", selected=selected_count, skipped=skipped_count)
                        except Exception:
                            pass

                        # ================================================================
                        # ROUND 2: Collect proper view counts + data from RapidAPI
                        # ================================================================
                        _selected_ids = [t[0] for t in updates6_llm if t[0]]
                        if _selected_ids:
                            logger.info("ROUND 2 — Fetching view counts from RapidAPI for %d videos...", len(_selected_ids))
                            try:
                                import httpx as _rapid_http
                                _rapid_key = os.getenv("RAPID_API_KEY") or ""
                                if not _rapid_key:
                                    from src.settings_provider import get_secret as _gs
                                    _rapid_key = _gs("RAPID_API_KEY") or ""
                                _rapid_host = os.getenv("RAPIDAPI_HOST", "yt-api.p.rapidapi.com")

                                if _rapid_key:
                                    storage.reconnect_if_needed()
                                    conn = storage._ensure_conn()
                                    _fetched = 0
                                    for _vid_id in _selected_ids[:50]:  # Cap to avoid rate limits
                                        try:
                                            _vresp = _rapid_http.get(
                                                f"https://{_rapid_host}/video/info",
                                                params={"id": _vid_id},
                                                headers={"X-RapidAPI-Key": _rapid_key, "X-RapidAPI-Host": _rapid_host},
                                                timeout=10,
                                            )
                                            if _vresp.status_code == 200:
                                                _vdata = _vresp.json()
                                                _vc = _vdata.get("viewCount")
                                                _pub_iso = _vdata.get("uploadDate") or _vdata.get("publishDate")
                                                _lc = _vdata.get("likeCount")
                                                _cc = _vdata.get("commentCount")
                                                _desc = _vdata.get("description")

                                                # Update DB with real data
                                                _sets = []
                                                _vals = []
                                                if isinstance(_vc, (int, float)):
                                                    _sets.append("view_count = %s")
                                                    _vals.append(int(_vc))
                                                if isinstance(_lc, (int, float)):
                                                    _sets.append("like_count = %s")
                                                    _vals.append(int(_lc))
                                                if isinstance(_cc, (int, float)):
                                                    _sets.append("comment_count = %s")
                                                    _vals.append(int(_cc))
                                                if _pub_iso and isinstance(_pub_iso, str):
                                                    _sets.append("published_at = %s::timestamptz")
                                                    _vals.append(_pub_iso)
                                                if _desc and isinstance(_desc, str) and len(_desc) > 10:
                                                    _sets.append("description = COALESCE(NULLIF(description, ''), %s)")
                                                    _vals.append(_desc[:2000])

                                                if _sets:
                                                    _vals.append(_vid_id)
                                                    with conn.cursor() as _ucur:
                                                        _ucur.execute(
                                                            f"UPDATE videos SET {', '.join(_sets)}, updated_at = NOW() WHERE yt_video_id = %s",
                                                            _vals,
                                                        )
                                                    _fetched += 1
                                        except Exception as _re:
                                            logger.debug("RapidAPI fetch failed for %s: %s", _vid_id, _re)

                                    conn.commit()
                                    logger.info("ROUND 2 complete: enriched %d/%d videos with RapidAPI data (views, likes, published_at)",
                                                _fetched, len(_selected_ids))
                                else:
                                    logger.warning("ROUND 2 skipped: RAPID_API_KEY not configured")
                            except Exception as _rve:
                                logger.warning("ROUND 2 failed: %s", _rve)

                        # ================================================================
                        # ROUND 3: Multi-signal scoring with complete data
                        # Scope to the exact videos collected in this run — not "any recent"
                        # ================================================================
                        if _selected_ids:
                            logger.info("ROUND 3 — Multi-signal scoring for %d videos collected in this run...", len(_selected_ids))
                            try:
                                from src.agents.multi_signal_selection_agent import run_multi_signal_selection
                                _ms_result = run_multi_signal_selection(
                                    limit=len(_selected_ids),
                                    video_ids=list(_selected_ids),  # scope to this run's videos only
                                )
                                logger.info("ROUND 3 complete: %s", _ms_result)
                            except Exception as _mse:
                                logger.warning("ROUND 3 multi-signal scoring failed: %s", _mse)
                    else:
                        logger.warning("HOME selection agent not available, videos will remain in NEW status")

                    # Update telemetry
                    tracker.set("selected", selected_count)
                    tracker.inc("skipped", skipped_count)
                    tracker.inc("existing", len(existing_ids))
            except Exception as e:
                logger.exception("LLM selection pipeline failed: %s", e)
                tracker.set("selected", len(new_items) if 'new_items' in locals() else 0)

            # Group videos into bundles for return value (but LLM selection already happened above)
            for vid in new_items:
                if vid["video_id"] in seen_video_ids:
                    continue
                seen_video_ids.add(vid["video_id"])
                try:
                    sub_vid = SubscriptionVideo(
                        video_id=vid["video_id"],
                        title=vid["title"],
                        watch_url=vid["url"],
                        published_text=vid.get("uploaded"),
                        view_count_text=vid.get("views"),
                        duration_text=vid.get("duration"),
                        badges=[],
                        raw_payload=vid,
                        channel_display_name=vid.get("channel"),
                        channel_handle=None,
                        channel_url=vid.get("channel_url"),
                    )
                    channel_url = vid.get("channel_url") or ""
                    channel_id = channel_url.split("/")[-1] if channel_url else ""
                    if channel_url in seen_channels:
                        seen_channels[channel_url].videos.append(sub_vid)
                    else:
                        bundle = FeedChannelBundle(
                            channel=ChannelEntry(
                                yt_channel_id=channel_id,
                                display_name=vid.get("channel"),
                                url=channel_url
                            ),
                            videos=[sub_vid]
                        )
                        bundles.append(bundle)
                        seen_channels[channel_url] = bundle
                except Exception as e:
                    logger.exception(f"Error creating SubscriptionVideo object: {e}")

            # Pre-ensure channels and persist videos
            try:
                resolver = ChannelIdResolver()
                pre_uc_ids: set[str] = set()
                for _vid in raw_items:
                    channel_url = (_vid.get("channel_url") or None)
                    raw_channel_id = ""
                    if channel_url:
                        try:
                            token = channel_url.strip()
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
                    if raw_channel_id:
                        if is_uc_id(raw_channel_id):
                            uc = raw_channel_id
                        else:
                            try:
                                uc = resolver.resolve_uc_from_identifier(raw_channel_id) or ""
                            except Exception:
                                uc = ""
                        if uc and is_uc_id(uc):
                            pre_uc_ids.add(uc)

                if pre_uc_ids:
                    for uc_id in sorted(pre_uc_ids):
                        try:
                            storage.upsert_channel(
                                yt_channel_id=uc_id,
                                name=None,
                                canonical_url=None,
                                handle=None,
                                subscriber_text=None,
                                is_subscribed=True,
                            )
                        except Exception:
                            continue
            except Exception:
                pass

            # persist videos from all scraped items
            unique_channel_ids: set[str] = set()
            resolver = ChannelIdResolver()
            
            for vid in raw_items:
                channel_url = (vid.get("channel_url") or None)
                raw_channel_id = ""
                if channel_url:
                    try:
                        token = channel_url.strip()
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
                if not raw_channel_id:
                    logger.warning(f"feed.persist.skip_no_channel_id video_id={vid.get('video_id')} url={vid.get('url')}")
                    continue

                if is_uc_id(raw_channel_id):
                    channel_id = raw_channel_id
                else:
                    resolved_uc = resolver.resolve_uc_from_identifier(raw_channel_id)
                    channel_id = resolved_uc if resolved_uc else raw_channel_id
                    
                unique_channel_ids.add(channel_id)
                
                storage.upsert_channel(
                    yt_channel_id=channel_id,
                    name=vid.get("channel"),
                    canonical_url=channel_url or None,
                    handle=raw_channel_id if raw_channel_id.startswith("@") else None,
                    subscriber_text=None,
                    is_subscribed=True,
                )
                payload = {
                    "yt_video_id": vid["video_id"],
                    "yt_channel_id": channel_id,
                    "title": vid["title"],
                    "watch_url": vid["url"],
                    "duration_text": vid.get("duration"),
                    "view_count_text": vid.get("views"),
                    "published_text": vid.get("uploaded"),
                    "raw_payload": vid,
                }
                storage.upsert_videos([payload])

            # Use the configured_first_run flag computed above
            if configured_first_run and state and not state.initial_full_scrape_completed:
                try:
                    storage.mark_initial_scrape_completed("feed")
                except Exception:
                    logger.exception("Failed to mark initial feed scrape as completed.")

            return bundles
        except Exception as exc:
            status = IngestionStatus.FAILED
            try:
                tracker.set_error(str(exc))
            except Exception:
                pass
            try:
                _log_step(self.subs_logger, step="subscriptions.run", status="ERROR", message="feed collector failed", error=str(exc))
            except Exception:
                pass
            raise
        finally:
            try:
                tracker.finish(status)
            except Exception:
                pass
            try:
                storage.close()
            except Exception:
                pass
            try:
                _log_step(self.subs_logger, step="subscriptions.run", status="FINISH", message="feed collector finished")
            except Exception:
                pass

    def _scrape_subscriptions(self, first_run: bool) -> tuple[list[Dict[str, Any]], list[Dict[str, Any]], bool]:
        """Scrapes subscription feed videos using Playwright, no login/auth required."""
        # initialize DB storage to check existing videos
        storage = PostgresStorage(self.postgres_url)
        videos, live_streams = [], []
        encountered_existing = False
        _context_ref = None  # track for cleanup on error

        try:
            try:
                _log_step(self.subs_logger, step="subscriptions.feed.scrape", status="START", message="scrape subscriptions feed", first_run=bool(first_run))
            except Exception:
                pass
            # max_wait_seconds=1800: bounded wait; cron job skips this run if stuck.
            with browser_profile_lock(job_name="subscription_feed_collector", max_wait_seconds=1800), sync_playwright() as p:
                context = super()._launch_authenticated_context(p)
                _context_ref = context
                logger.info("Using authenticated Playwright context from project...")

                guard = AntiDetectionGuard(AntiDetectionConfig.from_dict(None))

                page = context.new_page()
                # Use generous timeouts for YT + flaky network conditions
                try:
                    page.set_default_navigation_timeout(120_000)
                except Exception:
                    pass
                try:
                    page.set_default_timeout(60_000)
                except Exception:
                    pass

                target_url = "https://www.youtube.com/feed/subscriptions?flow=2"
                for attempt in range(1, 4):
                    try:
                        # Throttle navigation to avoid bursty requests
                        try:
                            guard.before_navigation(page)
                        except Exception:
                            pass

                        logger.info(f"Navigating to subscriptions page (attempt {attempt})...")
                        # Avoid waiting solely on "networkidle" which can be unreliable on YT
                        resp = page.goto(target_url, wait_until="domcontentloaded", timeout=90_000)
                        check_page(page, "subscriptions feed", resp)  # PORT FIX
                        # Best-effort extra settling time; do not fail if this times out
                        try:
                            page.wait_for_load_state("networkidle", timeout=20_000)
                        except Exception:
                            pass

                        # Consent/accept dialogs (best-effort close)
                        try:
                            consent = page.locator("button:has-text('I agree'), button:has-text('Agree'), button:has-text('Accept all')")
                            if consent and consent.count() > 0:
                                consent.first.click()
                        except Exception:
                            pass

                        # If we still see sign-in, treat as unauthenticated to trigger recovery
                        try:
                            sign_in = page.query_selector("ytd-button-renderer:has-text('Sign in'), a[href*='ServiceLogin']")
                            if sign_in:
                                raise AuthenticationRequiredError("Subscriptions page shows 'Sign in'; session not authenticated.")
                        except AuthenticationRequiredError:
                            raise
                        except Exception:
                            pass

                        # Wait for any of the video card types to attach
                        try:
                            page.wait_for_selector(
                                "ytd-rich-item-renderer, ytd-video-renderer, ytd-grid-video-renderer, yt-lockup-view-model, a[href*='/watch']",
                                state="attached",
                                timeout=90_000,
                            )
                        except Exception:
                            logger.warning("Feed card wait timed out — proceeding with available content")

                        # Detect possible soft blocks
                        # PORT FIX (LANE RULE, 2026-12-14): the team waited 60 s and
                        # retried a block page up to 3 times. A block page now switches
                        # YouTube off and closes the browser (shared_browser.check_page);
                        # nothing here retries it.
                        guard.check_for_blocks(page)

                        logger.info("Opened YouTube Subscriptions page...")
                        break
                    except (AuthenticationRequiredError, YouTubeObjected):
                        # Auth errors can't be fixed by reloading — bubble up immediately
                        # so the outer auto-login handler can trigger a fresh login.
                        # PORT FIX: nor can an objection; it is never retried.
                        raise
                    except Exception as nav_e:
                        logger.warning(f"Navigation attempt {attempt} failed: {nav_e}")
                        if attempt >= 3:
                            raise
                        # Cooldown and retry
                        try:
                            guard.cooldown_if_blocked(page)
                        except Exception:
                            pass
                        try:
                            page.reload(wait_until="domcontentloaded", timeout=60_000)
                        except Exception:
                            pass
                        time.sleep(2)

                last_count = 0
                scroll_pause = 2
                seen_urls: set[str] = set()
                stop_existing_ids: set[str] = set()
                current_first_run = first_run

                # Recent-only mode: stop scrolling once we've caught up to previously-seen videos.
                # Configurable via:
                #   SUBSCRIPTIONS_STOP_ON_EXISTING_HITS (default 3) — stop after N consecutive batches with ≥1 existing hit
                #   SUBSCRIPTIONS_MAX_AGE_HOURS (optional) — stop when entire batch is older than this
                import os as _os
                try:
                    stop_existing_threshold = int(get_setting_value("SUBSCRIPTIONS_STOP_ON_EXISTING_HITS", _os.getenv("SUBSCRIPTIONS_STOP_ON_EXISTING_HITS", "3")))
                except Exception:
                    stop_existing_threshold = 3
                try:
                    max_age_hours_raw = get_setting_value("SUBSCRIPTIONS_MAX_AGE_HOURS", _os.getenv("SUBSCRIPTIONS_MAX_AGE_HOURS", ""))
                    max_age_hours = float(max_age_hours_raw) if max_age_hours_raw else 0.0
                except Exception:
                    max_age_hours = 0.0
                consecutive_existing_batches = 0
                scroll_iterations = 0
                max_scroll = int(self.max_scroll_steps or 0)

                while True:
                    scroll_iterations += 1
                    page.evaluate("window.scrollBy(0, document.documentElement.scrollHeight)")
                    time.sleep(scroll_pause)
                    cards = page.query_selector_all("ytd-rich-item-renderer, ytd-video-renderer, ytd-grid-video-renderer, yt-lockup-view-model")
                    logger.info(f"Found {len(cards)} cards so far (scroll #{scroll_iterations})...")
                    try:
                        _log_step(self.subs_logger, step="subscriptions.feed.scroll", status="INFO", message="scroll batch", cards=len(cards), iteration=scroll_iterations)
                    except Exception:
                        pass
                    new_cards = cards[last_count:]
                    new_ids: list[str] = []
                    new_card_ages_hours: list[float] = []
                    for c in new_cards:
                        el = c.query_selector("a#video-title, a#video-title-link, a.yt-lockup-view-model__content-image, a.yt-lockup-metadata-view-model__title, a[href*='/watch']")
                        href = el.get_attribute("href") if el else ""
                        if not href or not href.startswith("/watch"):
                            continue
                        video_id = self._extract_video_id(f"https://www.youtube.com{href}")
                        if video_id:
                            new_ids.append(video_id)
                        # Try to parse relative upload time for age-based cutoff
                        if max_age_hours > 0:
                            try:
                                block_text = (c.inner_text() or "")
                            except Exception:
                                block_text = ""
                            m = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", block_text.lower())
                            if m:
                                qty = int(m.group(1))
                                unit = m.group(2)
                                hrs = {"second": qty / 3600.0, "minute": qty / 60.0, "hour": float(qty),
                                       "day": qty * 24.0, "week": qty * 168.0, "month": qty * 720.0, "year": qty * 8760.0}.get(unit, 9999.0)
                                new_card_ages_hours.append(hrs)
                    existing_in_batch = storage.get_existing_video_ids(new_ids)

                    # Age-based stop: entire new batch is older than cutoff
                    if max_age_hours > 0 and new_card_ages_hours and all(h > max_age_hours for h in new_card_ages_hours):
                        logger.info(f"All {len(new_card_ages_hours)} new cards older than {max_age_hours}h cutoff. Stopping scroll.")
                        try:
                            _log_step(self.subs_logger, step="subscriptions.feed.scroll", status="STOP_AGE", message=f"all cards > {max_age_hours}h old", cards=len(new_cards))
                        except Exception:
                            pass
                        break

                    if existing_in_batch:
                        stop_existing_ids.update(existing_in_batch)
                        encountered_existing = True
                        if current_first_run:
                            logger.info("Encountered existing video during scroll; switching to refresh behavior.")
                            current_first_run = False
                            consecutive_existing_batches = 0  # reset — just flipped mode
                        else:
                            consecutive_existing_batches += 1
                            logger.info(f"Encountered {len(existing_in_batch)} existing video(s) in batch (consecutive batches with hits: {consecutive_existing_batches}/{stop_existing_threshold}).")
                            # Non-first-run: stop once we've seen existing videos in enough consecutive batches
                            # (feed is chronological, so seen-boundary reached = everything below is already collected)
                            if consecutive_existing_batches >= stop_existing_threshold:
                                logger.info(f"Caught up to previously-collected videos ({consecutive_existing_batches} batches). Stopping scroll — recent-only mode.")
                                try:
                                    _log_step(self.subs_logger, step="subscriptions.feed.scroll", status="STOP_CAUGHT_UP", message="reached already-collected boundary", batches=consecutive_existing_batches)
                                except Exception:
                                    pass
                                break
                    else:
                        # Batch had no existing hits — reset counter
                        consecutive_existing_batches = 0

                    if current_first_run and len(cards) >= self.n_videos:
                        logger.info(f"Reached initial collection target of {self.n_videos} cards; stopping scroll.")
                        break
                    # Hard scroll-step ceiling (from config/env SUBSCRIPTIONS_MAX_SCROLL_STEPS)
                    if max_scroll and scroll_iterations >= max_scroll:
                        logger.info(f"Reached max_scroll_steps={max_scroll}; stopping scroll.")
                        break
                    # stop when no new cards loaded
                    if len(cards) == last_count:
                        logger.info("No more new cards loaded. Stopping scroll.")
                        break
                    last_count = len(cards)

                total_collected = 0
                skipped_too_old = 0
                for card in page.query_selector_all("ytd-rich-item-renderer, ytd-video-renderer, ytd-grid-video-renderer, yt-lockup-view-model"):
                    try:
                        # Skip upcoming videos
                        if card.query_selector('ytd-thumbnail-overlay-time-status-renderer[overlay-style="UPCOMING"]'):
                            continue
                        # Additional guards for upcoming/scheduled items
                        upcoming_flag = False
                        # Notify-me button is shown for upcoming items
                        try:
                            if card.query_selector("button:has-text('Notify me')"):
                                upcoming_flag = True
                        except Exception:
                            pass
                        # Badge/text-based detection on overlays
                        try:
                            # PORT FIX (team defect #19): YouTube renamed .yt-badge-shape__text to .ytBadgeShapeText.
                            for _bn in card.query_selector_all(".yt-badge-shape__text, .ytBadgeShapeText, #time-status #text, .thumbnail-overlay-badge-shape .yt-badge-shape__text"):
                                try:
                                    _bt = (_bn.inner_text() or "").strip().lower()
                                except Exception:
                                    _bt = ""
                                if _bt and ("upcoming" in _bt or "premieres in" in _bt or "starts in" in _bt or "live in" in _bt or "scheduled" in _bt):
                                    upcoming_flag = True
                                    break
                        except Exception:
                            pass
                        # Fallback: scan entire card text for schedule cues
                        card_block_text = ""
                        if not upcoming_flag:
                            try:
                                card_block_text = (card.inner_text() or "")
                            except Exception:
                                card_block_text = ""
                            _lb = card_block_text.lower()
                            if _lb and (" scheduled for " in _lb or " notify me " in _lb or " upcoming " in _lb or " premieres in " in _lb or " starts in " in _lb or " live in " in _lb):
                                upcoming_flag = True
                        if upcoming_flag:
                            continue

                        # Per-card age filter: skip if "X ago" text shows older than max_age_hours
                        if max_age_hours > 0:
                            if not card_block_text:
                                try:
                                    card_block_text = (card.inner_text() or "")
                                except Exception:
                                    card_block_text = ""
                            # PORT FIX (team defect #19): the visible age is now abbreviated ("3 hr ago"),
                            # which this pattern does not match; each metadata span's aria-label still
                            # carries the full form ("3 hours ago"), so those are searched first.
                            _age_src = card_block_text
                            try:
                                _arias = [
                                    (_s.get_attribute("aria-label") or "")
                                    for _s in card.query_selector_all(".ytContentMetadataViewModelMetadataText[aria-label]")
                                ]
                                _age_src = " ".join(a for a in _arias if a) + " " + card_block_text
                            except Exception:
                                pass
                            m_age = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", _age_src.lower())
                            if m_age:
                                qty = int(m_age.group(1))
                                unit = m_age.group(2)
                                hrs = {"second": qty / 3600.0, "minute": qty / 60.0, "hour": float(qty),
                                       "day": qty * 24.0, "week": qty * 168.0, "month": qty * 720.0, "year": qty * 8760.0}.get(unit, 9999.0)
                                if hrs > max_age_hours:
                                    skipped_too_old += 1
                                    continue

                        # Video link
                        link_el = card.query_selector(
                            "a#video-title, a#video-title-link, a.yt-lockup-view-model__content-image, a.yt-lockup-metadata-view-model__title, a[href*='/watch']"
                        )
                        if not link_el:
                            continue
                        href = link_el.get_attribute("href") or ""
                        if not href.startswith("/watch"):
                            continue
                        url = "https://www.youtube.com" + href
                        if url in seen_urls:
                            continue
                        seen_urls.add(url)
                        video_id = self._extract_video_id(url)
                        if not video_id:
                            continue

                        # Title (robust extraction from anchor first, then fallbacks)
                        # Add duration detection to avoid setting duration as title
                        def _is_duration_like(s: str) -> bool:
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
                        # NEW: Try yt-lockup-view-model title structure FIRST (current YouTube DOM)
                        try:
                            # PORT FIX (team defect #19): camelCase class names added beside the old ones;
                            # without them the title fell back to the link's aria-label ("<title> 44 minutes").
                            tnode = card.query_selector(
                                "h3.ytLockupMetadataViewModelHeadingReset a span[role='text'], "
                                "a.ytLockupMetadataViewModelTitle span[role='text'], "
                                "a.ytLockupMetadataViewModelTitle, "
                                "h3.yt-lockup-metadata-view-model__heading-reset a span[role='text'], "
                                "h3.yt-lockup-metadata-view-model__heading-reset a, "
                                ".yt-lockup-metadata-view-model__title span[role='text'], "
                                "a.yt-lockup-metadata-view-model__title span, "
                                "a.yt-lockup-metadata-view-model__title"
                            )
                            if tnode:
                                ttxt = (tnode.inner_text() or "").strip()
                                if ttxt and not _is_duration_like(ttxt):
                                    title = ttxt
                                # Also try title attribute on the anchor
                                if not title:
                                    try:
                                        tattr = (tnode.get_attribute("title") or "").strip()
                                        if tattr and not _is_duration_like(tattr):
                                            title = tattr
                                    except Exception:
                                        pass
                        except Exception:
                            pass
                        # Fallback 1: title attribute on link element
                        if not title:
                            try:
                                title_attr = (link_el.get_attribute("title") or "").strip()
                                if title_attr and not _is_duration_like(title_attr):
                                    title = title_attr
                            except Exception:
                                pass
                        # Fallback 2: aria-label on link element
                        if not title:
                            try:
                                aria_label = (link_el.get_attribute("aria-label") or "").strip()
                                if aria_label and not _is_duration_like(aria_label):
                                    title = aria_label
                            except Exception:
                                pass
                        # Fallback 3: inner_text of link element
                        if not title:
                            try:
                                inner = (link_el.inner_text() or "").strip()
                                if inner and not _is_duration_like(inner):
                                    title = inner
                            except Exception:
                                pass
                        # Fallback 4: any a[href*='/watch'] anchor that has title/aria-label
                        if not title:
                            try:
                                for _anchor in card.query_selector_all("a[href*='/watch']"):
                                    for _attr in ("title", "aria-label"):
                                        try:
                                            _val = (_anchor.get_attribute(_attr) or "").strip()
                                        except Exception:
                                            _val = ""
                                        if _val and not _is_duration_like(_val):
                                            title = _val
                                            break
                                    if title:
                                        break
                            except Exception:
                                pass
                        # Fallback 5: legacy selectors (older DOM)
                        if not title:
                            try:
                                tnode = card.query_selector(
                                    "h3.title-and-badge a#video-title, "
                                    "a#video-title"
                                )
                                if tnode:
                                    ttxt = (tnode.inner_text() or "").strip()
                                    if ttxt and not _is_duration_like(ttxt):
                                        title = ttxt
                            except Exception:
                                pass
                        if not title:
                            title = video_id

                        # Duration
                        # PORT FIX (team defect #19): .ytBadgeShapeText is the current class.
                        duration_el = card.query_selector_all(".yt-badge-shape__text, .ytBadgeShapeText")
                        duration = duration_el[-1].inner_text().strip() if duration_el else ""
                        if not duration:
                            overlay = card.query_selector("span.ytd-thumbnail-overlay-time-status-renderer, span#text.ytd-thumbnail-overlay-time-status-renderer")
                            duration = overlay.inner_text().strip() if overlay else ""
                        # Strategy 3: parse duration from link aria-label or title attribute
                        # YouTube accessibility format: "<title> by <channel> <views> views <time ago> <H hours, M minutes, S seconds>"
                        if not duration or duration.lower() == "unknown":
                            import re as _re_dur
                            for _attr_src in ("aria-label", "title"):
                                try:
                                    _aria = (link_el.get_attribute(_attr_src) or "").strip()
                                except Exception:
                                    _aria = ""
                                if not _aria:
                                    continue
                                # Match patterns like "1 hour, 23 minutes, 45 seconds" or "9 minutes, 38 seconds" or "45 seconds"
                                _m = _re_dur.search(
                                    r"(?:(\d+)\s*hours?[, ]+)?(?:(\d+)\s*minutes?[, ]+)?(\d+)\s*seconds?",
                                    _aria,
                                    flags=_re_dur.IGNORECASE,
                                )
                                if _m:
                                    _h = int(_m.group(1) or 0)
                                    _mn = int(_m.group(2) or 0)
                                    _s = int(_m.group(3) or 0)
                                    _total = _h * 3600 + _mn * 60 + _s
                                    if _total > 0:
                                        duration = f"{_h:d}:{_mn:02d}:{_s:02d}" if _h > 0 else f"{_mn:d}:{_s:02d}"
                                        break
                        if not duration:
                            duration = "Unknown"

                        # Channel + channel URL — NEW yt-lockup-view-model structure
                        channel = None
                        channel_url = None

                        # Strategy 1: Find any anchor in the card pointing to /@handle or /channel/UC... (excluding /watch)
                        try:
                            for _anchor in card.query_selector_all(
                                "a[href*='/@'], a[href*='/channel/']"
                            ):
                                try:
                                    _href = (_anchor.get_attribute("href") or "").strip()
                                except Exception:
                                    _href = ""
                                if not _href or "/watch" in _href:
                                    continue
                                # Accept channel-like URLs
                                if "/@" in _href or "/channel/" in _href:
                                    channel_url = _href
                                    try:
                                        _atxt = (_anchor.inner_text() or "").strip()
                                    except Exception:
                                        _atxt = ""
                                    if _atxt and not channel:
                                        channel = _atxt
                                    if channel_url and channel:
                                        break
                        except Exception:
                            pass

                        # Normalize channel URL to absolute
                        if isinstance(channel_url, str) and channel_url.startswith("/"):
                            channel_url = "https://www.youtube.com" + channel_url

                        # Strategy 2: Fallback to older DOM selectors
                        if not channel_url:
                            channel_el = (
                                card.query_selector("ytd-channel-name a.yt-simple-endpoint")
                                or card.query_selector("div#channel-name a")
                                or card.query_selector("a.yt-simple-endpoint[href*='/channel/'], a.yt-simple-endpoint[href^='/@']")
                            )
                            if channel_el:
                                try:
                                    _c = (channel_el.inner_text() or "").strip()
                                    if _c and not channel:
                                        channel = _c
                                    _cu = (channel_el.get_attribute("href") or "").strip()
                                    if _cu:
                                        channel_url = _cu
                                        if channel_url.startswith("/"):
                                            channel_url = "https://www.youtube.com" + channel_url
                                except Exception:
                                    pass

                        # Channel name fallback: extract from aria-label (e.g. "Title by Channel Name X views")
                        if not channel:
                            try:
                                aria = (link_el.get_attribute("aria-label") or "").strip()
                            except Exception:
                                aria = ""
                            if aria:
                                import re as _re
                                try:
                                    mch = _re.search(
                                        r"\bby\s+(.+?)\s+(?:No\s+views?|[\d.,]+(?:\s?[KMBkmb])?\s+views?)",
                                        aria,
                                        flags=_re.IGNORECASE,
                                    )
                                    if mch:
                                        candidate = mch.group(1).strip()
                                        if candidate:
                                            channel = candidate
                                except Exception:
                                    pass

                        # Views + Uploaded — NEW yt-content-metadata-view-model structure
                        views = "Unknown"
                        uploaded = "Unknown"
                        try:
                            # PORT FIX (team defect #19): camelCase row/text classes added. The visible
                            # text is now abbreviated ("36k", "3 hr ago"); the span's aria-label keeps the
                            # full form ("36 thousand views", "3 hours ago"). An age is taken from the
                            # aria-label, so storage._parse_relative_time reads it unchanged; a view count
                            # is the visible text plus " views" ("36k views"), the form the team's
                            # _parse_view_count reads (it has no "thousand").
                            meta_rows = card.query_selector_all(
                                ".yt-content-metadata-view-model__metadata-row, .ytContentMetadataViewModelMetadataRow"
                            )
                            if meta_rows and len(meta_rows) >= 1:
                                # Usually: row[0] = channel name, row[1] = views + uploaded
                                # But on subscriptions sometimes row[0] = views + uploaded directly
                                _collected_texts: list = []
                                for _row in meta_rows:
                                    try:
                                        for _span in _row.query_selector_all(
                                            "span[role='text'], .yt-content-metadata-view-model__metadata-text, .ytContentMetadataViewModelMetadataText"
                                        ):
                                            try:
                                                _txt = (_span.inner_text() or "").strip()
                                            except Exception:
                                                _txt = ""
                                            try:
                                                _aria = (_span.get_attribute("aria-label") or "").strip()
                                            except Exception:
                                                _aria = ""
                                            _la = _aria.lower()
                                            if _txt and _la.endswith(" ago"):
                                                _txt = _aria
                                            elif _txt and (_la.endswith(" views") or _la.endswith(" view")) and "view" not in _txt.lower():
                                                _txt = _txt + (" views" if _la.endswith(" views") else " view")
                                            if _txt and _txt != "•":
                                                _collected_texts.append(_txt)
                                    except Exception:
                                        continue

                                # Identify views and uploaded from collected texts
                                import re as _re_vu
                                for _t in _collected_texts:
                                    _lt = _t.lower()
                                    # views patterns: "1.2M views", "No views"
                                    if views == "Unknown" and (
                                        "view" in _lt or _re_vu.search(r"^\d[\d.,]*\s*[kmb]?\s*views?$", _lt)
                                    ):
                                        views = _t
                                    # uploaded patterns: "3 hours ago", "2 days ago", "1 month ago"
                                    elif uploaded == "Unknown" and (
                                        "ago" in _lt or "premier" in _lt or "streamed" in _lt
                                    ):
                                        uploaded = _t
                        except Exception:
                            pass

                        # Fallback: older DOM selector for metadata-line
                        if views == "Unknown" or uploaded == "Unknown":
                            try:
                                legacy_meta = card.query_selector_all("#metadata-line span.inline-metadata-item")
                                if legacy_meta:
                                    if views == "Unknown" and len(legacy_meta) > 0:
                                        views = (legacy_meta[0].inner_text() or "").strip() or "Unknown"
                                    if uploaded == "Unknown" and len(legacy_meta) > 1:
                                        uploaded = (legacy_meta[1].inner_text() or "").strip() or "Unknown"
                            except Exception:
                                pass
                        # Skip if uploaded indicates a scheduled/upcoming item
                        try:
                            _u = (uploaded or "").lower()
                        except Exception:
                            _u = ""
                        if any(k in _u for k in ("scheduled", "upcoming", "premieres in", "starts in", "live in")):
                            continue

                        # LIVE check
                        is_live = bool(card.query_selector(".yt-spec-avatar-shape__live-badge"))

                        video_data = {
                            "video_id": video_id,
                            "title": title,
                            "url": url,
                            "channel": channel,
                            "channel_url": channel_url,
                            "views": views,
                            "uploaded": uploaded,
                            "duration": duration,
                        }
                        # 🆕 Extract metadata and description from microformat JSON in the listing card, with visible fallback
                        metadata_json: Dict[str, Any] = {}
                        description: str = ""
                        try:
                            desc_json_el = card.query_selector("script[type='application/ld+json']")
                            if desc_json_el:
                                metadata_json = json.loads(desc_json_el.inner_text())
                                description = (metadata_json.get("description") or "").strip()
                        except Exception:
                            metadata_json = {}
                            # keep description as empty for fallback
                        if not description:
                            # Prefer the inline description shown in list view: yt-formatted-string#description-text
                            for dsel in [
                                "#description-text",
                                "yt-formatted-string#description-text",
                                "#description",
                                "yt-formatted-string#description",
                                "yt-attributed-string",
                                "yt-formatted-string.metadata-snippet",
                                ".yt-lockup-metadata-view-model__description",
                            ]:
                                try:
                                    el = card.query_selector(dsel)
                                    if el:
                                        txt = (el.inner_text() or "").strip()
                                        if txt:
                                            description = " ".join(txt.split())
                                            break
                                except Exception:
                                    continue
                        video_data["metadata"] = metadata_json
                        video_data["description"] = description
                        # no DB checks here; full feed loaded

                        if is_live:
                            live_streams.append(video_data)
                        else:
                            videos.append(video_data)
                        total_collected = len(videos) + len(live_streams)
                        if current_first_run and total_collected >= self.n_videos:
                            logger.info(f"Reached first-run extraction limit of {self.n_videos} items; stopping.")
                            break

                        # record video

                    except Exception:
                        continue

                if max_age_hours > 0 and skipped_too_old > 0:
                    logger.info(f"Age filter: skipped {skipped_too_old} card(s) older than {max_age_hours}h during extraction.")
                    try:
                        _log_step(self.subs_logger, step="subscriptions.feed.extract", status="AGE_FILTER",
                                  message=f"skipped {skipped_too_old} cards > {max_age_hours}h",
                                  skipped=skipped_too_old, cutoff_hours=max_age_hours)
                    except Exception:
                        pass

                logger.info("Scraping completed successfully using authenticated session.")
                try:
                    _log_step(self.subs_logger, step="subscriptions.feed.scrape", status="FINISH", message="scrape done",
                              videos=len(videos), live=len(live_streams), skipped_too_old=skipped_too_old)
                except Exception:
                    pass
                # Best-effort full-page screenshot at end of subscriptions feed scrape
                try:
                    self._save_fullpage_screenshot(page, surface="SUBSCRIPTIONS")
                except Exception:
                    pass
                # 📝 Log collected videos and metadata
                from datetime import date as _date
                _cv_dir = self.root_path / "logs" / "collected_videos"
                _cv_dir.mkdir(parents=True, exist_ok=True)
                log_file = _cv_dir / f"{_date.today().isoformat()}.log"
                with log_file.open("a", encoding="utf-8") as f:
                    for vid in videos + live_streams:
                        f.write(json.dumps({"video": vid, "metadata": vid.get("metadata", {})}, ensure_ascii=False))
                        f.write("\n")

        except AuthenticationRequiredError as auth_e:
            # Don't swallow auth errors — they need to bubble up to trigger
            # the auto-login recovery flow in collect().
            logger.warning(f"Authentication required during subscription scraping: {auth_e}")
            try:
                _log_step(self.subs_logger, step="subscriptions.feed.scrape", status="AUTH_REQUIRED",
                          message="session not authenticated — will trigger auto-login", error=str(auth_e))
            except Exception:
                pass
            if _context_ref is not None:
                try:
                    _context_ref.close()
                except Exception:
                    pass
            storage.close()
            raise  # bubble up to collect() so auto-login can kick in
        except Exception as e:
            logger.exception(f"Error during subscription scraping: {e}")
            try:
                _log_step(self.subs_logger, step="subscriptions.feed.scrape", status="ERROR", message="scrape error", error=str(e))
            except Exception:
                pass
        finally:
            if _context_ref is not None:
                try:
                    _context_ref.close()
                except Exception:
                    pass
            storage.close()

        return videos, live_streams, encountered_existing

    def _resolve_persistent_context_path(self) -> Path:
        """Resolve the SAME persistent-context dir that the scraper's browser_lock uses.

        Precedence:
          1. Env var PLAYWRIGHT_PERSISTENT_CONTEXT_DIR (primary — also what browser_lock reads)
          2. config.yml playwright.persistent_context_dir
          3. Default 'data/yt_profile' (matches YouTubeLogin default)
        Paths are resolved against self.root_path when relative.
        """
        _pctx = os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR")
        if not _pctx:
            try:
                pw_cfg = self.config.get("playwright", {}) or {}
                _pctx = pw_cfg.get("persistent_context_dir")
            except Exception:
                _pctx = None
        if not _pctx:
            _pctx = "data/yt_profile"
        pctx_path = Path(_pctx).expanduser()
        if not pctx_path.is_absolute():
            pctx_path = (self.root_path / pctx_path).resolve()
        else:
            pctx_path = pctx_path.resolve()
        return pctx_path

    def _verify_youtube_login(self, persistent_context_dir: Path) -> tuple[bool, str]:
        """Verify the login subprocess actually produced valid YouTube auth cookies.

        Uses multiple checks:
          1. Persistent-context dir exists and was modified recently (post-login)
          2. The profile's Cookies SQLite file contains YouTube auth cookies (SID/SAPISID/HSID/LOGIN_INFO)
          3. Fallback: generated cookies.txt file (Netscape format) contains YouTube auth cookies

        Returns (verified, reason).
        """
        try:
            if not persistent_context_dir.exists():
                return False, f"persistent_context_dir does not exist: {persistent_context_dir}"

            # Check 1: directory was modified recently (within last 5 minutes)
            import time as _time
            mtime = persistent_context_dir.stat().st_mtime
            age_sec = _time.time() - mtime
            if age_sec > 600:  # 10 min tolerance for slow systems
                logger.warning("Persistent context dir stale (age=%.0fs); login may not have written new cookies", age_sec)

            # Check 2: inspect Chromium profile's Cookies SQLite for YouTube auth cookies
            required_any = {"SID", "SAPISID", "HSID", "LOGIN_INFO", "__Secure-1PSID", "__Secure-3PSID"}
            candidates = [
                persistent_context_dir / "Default" / "Cookies",
                persistent_context_dir / "Default" / "Network" / "Cookies",
                persistent_context_dir / "Cookies",
            ]
            cookies_path = next((p for p in candidates if p.exists()), None)
            if cookies_path:
                try:
                    import sqlite3
                    # Copy to a temp file because Chromium may hold a lock
                    import shutil as _shutil
                    import tempfile
                    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tf:
                        tmp_cookies = Path(tf.name)
                    try:
                        _shutil.copy2(str(cookies_path), str(tmp_cookies))
                        conn = sqlite3.connect(str(tmp_cookies))
                        try:
                            cur = conn.cursor()
                            cur.execute(
                                "SELECT name, host_key FROM cookies WHERE host_key LIKE ? OR host_key LIKE ?",
                                ("%youtube.com", "%google.com"),
                            )
                            rows = cur.fetchall()
                            names = {r[0] for r in rows}
                            matched = required_any & names
                            if matched:
                                return True, f"found {len(matched)} YouTube auth cookie(s): {sorted(matched)}"
                            else:
                                return False, (
                                    f"cookies DB has {len(rows)} YouTube/Google cookies but none of "
                                    f"{sorted(required_any)} — login did not complete"
                                )
                        finally:
                            conn.close()
                    finally:
                        try:
                            tmp_cookies.unlink()
                        except Exception:
                            pass
                except Exception as db_exc:
                    logger.warning("Cookies DB inspection failed: %s — falling through to cookies.txt check", db_exc)

            # Check 3: fallback — look for Netscape cookies.txt generated by YouTubeLogin
            cookies_txt_candidates = [
                self.root_path / "youtube_cookies.txt",
                self.root_path / "cookies.txt",
                Path("youtube_cookies.txt").resolve(),
            ]
            for ctxt in cookies_txt_candidates:
                if ctxt.exists() and ctxt.stat().st_size > 500:
                    try:
                        content = ctxt.read_text(encoding="utf-8", errors="ignore")
                        if any(k in content for k in ("SAPISID", "SID", "__Secure-1PSID", "LOGIN_INFO")):
                            return True, f"found auth cookies in {ctxt.name}"
                    except Exception:
                        continue

            return False, (
                f"no Cookies DB or cookies.txt with YouTube auth cookies found under {persistent_context_dir}"
            )
        except Exception as exc:
            return False, f"verification error: {exc}"

    def _save_fullpage_screenshot(self, page, *, surface: str = "SUBSCRIPTIONS") -> None:
        """
        Best-effort full-page screenshot to a timestamped file when enabled.
        Path pattern: {baseDir}/{SURFACE}_{YYYYMMDD_HHMMSS}.png
        If environment variable SCREENSHOT_S3_BUCKET is set, the screenshot will be uploaded to S3
        using key: {SCREENSHOT_S3_PREFIX or 'screenshots'}/{SURFACE}_{YYYYMMDD_HHMMSS}.png instead of
        saving locally. Fallback to local save if S3 upload fails.
        """
        if not getattr(self, "screenshot_enabled", False):
            return
        # Bound the screenshot wall-clock. full_page=True on the subscriptions
        # page after scroll (often 6k+ cards) can hang Chromium indefinitely
        # without this cap — which would keep the browser_profile_lock held
        # and pile up every subsequent cron run. See browser_lock hang
        # incident 2026-04-15.
        SCREENSHOT_TIMEOUT_MS = 15000
        try:
            ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            filename = f"{surface}_{ts}.png"
            bucket = os.getenv("SCREENSHOT_S3_BUCKET")
            if bucket:
                # Capture to memory, then upload
                try:
                    data: bytes = page.screenshot(full_page=True, timeout=SCREENSHOT_TIMEOUT_MS)
                except Exception:
                    data = page.screenshot(timeout=SCREENSHOT_TIMEOUT_MS)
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
                        logger.info(f"Uploaded full-page screenshot to s3://{bucket}/{s3_key}")
                    except Exception:
                        pass
                    return
                except Exception:
                    # fall back to local save
                    pass
            # Local save
            out_dir: Path = getattr(self, "screenshot_dir", self._resolve_path("logs/screenshots"))
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            out_path = out_dir / filename
            try:
                page.screenshot(path=str(out_path), full_page=True, timeout=SCREENSHOT_TIMEOUT_MS)
            except Exception:
                page.screenshot(path=str(out_path), timeout=SCREENSHOT_TIMEOUT_MS)
            try:
                logger.info(f"Saved full-page screenshot locally: {out_path}")
            except Exception:
                pass
        except Exception:
            try:
                logger.debug("Full-page screenshot capture failed.", exc_info=True)
            except Exception:
                pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    collector = FeedSubscriptionCollector(n_videos=30)
    results = collector.collect()
    for result in results:
        print(json.dumps({
            "channel": result.channel.url,
            "videos": [v.as_dict() for v in result.videos]
        }, ensure_ascii=False, indent=2))
