from __future__ import annotations

import time
import random
from dataclasses import dataclass, field
from typing import Iterable, Optional

from playwright.sync_api import Page, Locator


@dataclass(frozen=True)
class AntiDetectionConfig:
    """Runtime knobs that reduce automation fingerprints and detect soft blocks."""
    min_delay_ms: int = 250
    max_delay_ms: int = 1200
    max_requests_per_minute: Optional[int] = 20
    cooldown_after_block_ms: int = 60_000
    block_keywords: tuple[str, ...] = (
        "unusual traffic",
        "verify it's you",
        "are you a robot",
        "press & hold",
        "enter the characters you see",
        "complete the challenge",
    )
    block_selectors: tuple[str, ...] = (
        "text=Unusual traffic",
        "text=Verify it’s you",
        "text=Press & hold",
        "text=Please show you’re not a robot",
        "iframe[src*='recaptcha']",
        "#captcha-form",
    )

    @staticmethod
    def from_dict(data: Optional[dict]) -> AntiDetectionConfig:
        if not isinstance(data, dict):
            return AntiDetectionConfig()
        return AntiDetectionConfig(
            min_delay_ms=int(data.get("min_delay_ms", 250)),
            max_delay_ms=int(data.get("max_delay_ms", 1200)),
            max_requests_per_minute=(
                int(data["max_requests_per_minute"])
                if data.get("max_requests_per_minute") is not None
                else None
            ),
            cooldown_after_block_ms=int(data.get("cooldown_after_block_ms", 60_000)),
            block_keywords=tuple(data.get("block_keywords", AntiDetectionConfig.block_keywords)),
            block_selectors=tuple(data.get("block_selectors", AntiDetectionConfig.block_selectors)),
        )


@dataclass
class AntiDetectionGuard:
    """Enforces pacing and detects soft/hard blocks while scraping."""
    config: AntiDetectionConfig
    rng: Optional[object] = None
    _navigation_history: list[float] = field(default_factory=list)
    _last_block_timestamp: Optional[float] = None
    _last_mouse_pos: Optional[tuple[float, float]] = field(default=None, init=False, repr=False)

    def human_delay(self, page: Page, base_ms: Optional[int] = None) -> None:
        """Pause execution with jitter to emulate human pacing."""
        delay_ms = (base_ms or 0) + self._random_between(self.config.min_delay_ms, self.config.max_delay_ms)
        page.wait_for_timeout(delay_ms)

    def before_navigation(self, page: Optional[Page] = None) -> None:
        """Throttle navigations to respect the configured RPM ceiling."""
        if self.config.max_requests_per_minute is None:
            return
        cutoff = time.time() - 60.0
        self._navigation_history = [ts for ts in self._navigation_history if ts >= cutoff]
        if len(self._navigation_history) >= self.config.max_requests_per_minute:
            wait_seconds = max(0.1, self._navigation_history[0] + 60.0 - time.time())
            if page:
                page.wait_for_timeout(int(wait_seconds * 1000))
            else:
                time.sleep(wait_seconds)

    def record_navigation(self) -> None:
        """Record a completed navigation for rate limiting."""
        self._navigation_history.append(time.time())

    def check_for_blocks(self, page: Page) -> None:
        """Inspect DOM for anti-bot interstitials and raise if detected."""
        # PORT FIX (LANE RULE, 2026-12-14, "fix the youtube block page"): the
        # team matched its keywords over page.content() (every title and script,
        # so "blocked" or "are you a robot" in any video title fired) and raised
        # a plain RuntimeError that the subscriptions collector met with a 60 s
        # wait and up to 3 retries. A block page now SWITCHES YOUTUBE OFF:
        # src/shared_browser.check_page records it, closes the browser and raises
        # YouTubeObjected, on the rules in config/browser_stops.yaml.
        from src.shared_browser import check_page

        check_page(page, "check_for_blocks")

    def cooldown_if_blocked(self, page: Page) -> None:
        """Apply a cool-down period when a block was recently detected."""
        if self._last_block_timestamp is None:
            return
        elapsed = (time.time() - self._last_block_timestamp) * 1000
        if elapsed < self.config.cooldown_after_block_ms:
            remaining_ms = self.config.cooldown_after_block_ms - elapsed
            page.wait_for_timeout(int(remaining_ms))
        self._last_block_timestamp = None

    def _check_keywords(self, page: Page, keywords: Iterable[str]) -> bool:
        text = (page.content() or "").lower()
        return any(keyword.lower() in text for keyword in keywords)

    def _check_selectors(self, page: Page, selectors: Iterable[str]) -> bool:
        for selector in selectors:
            try:
                if page.query_selector(selector):
                    return True
            except Exception:
                continue
        return False

    # PORT NOTE (youtube_lane): methods that imitate a person are removed here:
    # random_scroll, _move_mouse, _get_viewport, random_mouse_moves, get_random_video_locator, random_num_videos, random_watch_duration_ms, move_mouse_to_locator, hover_near_locator, watch_video_humanized.
    # This lane does not build automation-hiding or person-imitating code
    # (decided 2026-12-09). The subscription collectors call none of them; a
    # later port that does (auto_play, channel_actions) fails loudly here.
    # Kept: human_delay and random_delay_seconds (pacing), before_navigation /
    # record_navigation (requests-per-minute throttle), check_for_blocks and
    # cooldown_if_blocked (stop on captcha / unusual-traffic pages).

    def random_delay_seconds(self, page: Page, min_sec: int, max_sec: int) -> None:
        """Random wait within a seconds range (converted to ms)."""
        ms = random.randint(min_sec * 1000, max_sec * 1000)
        page.wait_for_timeout(ms)

    def _random_between(self, start: int, end: int) -> int:
        if start >= end:
            return start
        if self.rng and hasattr(self.rng, "randint"):
            return int(self.rng.randint(start, end))
        return int(start + (end - start) / 2)