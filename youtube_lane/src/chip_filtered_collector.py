from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Sequence

from playwright.sync_api import Page

from src.home_recommendations_collector import (
    HomeRecommendationsCollector,
    HomeRecommendation,
)
# PORT FIX (LANE RULE, 2026-12-14): a block page switches YouTube off (shared_browser).
from src.shared_browser import check_page


class ChipMissingError(Exception):
    """Raised when the configured chip is not present in YouTube's filter bar.

    Signals the rotation orchestrator to auto-disable the chip rather than
    silently scrape the default ('All') feed.
    """


class ChipFilteredRecommendationsCollector(HomeRecommendationsCollector):
    """
    Parameterized chip-filtered YouTube Home recommendations collector.

    Replaces the duplicated AIRecommendationsCollector / NewToYouRecommendationsCollector
    pair with a single class that takes the chip label, feed_type, and video_tag at
    construction time. Behavior parity with both predecessors:

    - Uses the same authenticated context + recovery flow as HomeRecommendationsCollector
    - After loading Home, selects the configured chip in the feed-filter chip bar
    - Continues with the same card extraction, enrichment, selection, and persistence
    - Captures visible chip labels into ``self._chip_inventory`` for the rotation job

    The chip-selection routine combines the strategies of both predecessors:
        1. JS-powered scroll + click (best for horizontally-overflowing chips,
           originally from new_to_you_collector.py)
        2. Playwright ARIA role lookup within the chip bar (originally from
           ai_recommendations_collector.py)
        3. CSS-only fallback over known chip-bar selectors
        4. Final JS exact-text search across the chip bar

    The ``FEED_TYPE`` and ``SURFACE`` attributes are overridden on the instance
    (not the class) — the base collector reads via attribute lookup, which finds
    instance attributes before class-level defaults, so this is equivalent to the
    class-level constants used by the previous AI/NTY subclasses.
    """

    def __init__(
        self,
        chip_label: str,
        feed_type: str,
        video_tag: str,
        *,
        chip_label_alternates: Optional[Sequence[str]] = None,
        auto_select_new: bool = False,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.chip_label = chip_label
        # Override class-level FEED_TYPE / SURFACE on the instance.
        # The base HomeRecommendationsCollector reads these via attribute lookup,
        # so instance-level overrides take precedence over the class defaults.
        self.FEED_TYPE = feed_type
        self.SURFACE = feed_type
        self.video_tag = video_tag
        # Drives the AI_FILTERED-style bulk-stamp-NEW flow when TRUE; the deferred
        # NEW_TO_YOU-style LLM selection flow when FALSE. Read by base collector.
        self.auto_select_new = bool(auto_select_new)
        self._chip_label_alternates = list(chip_label_alternates or [])
        self._chip_inventory: List[str] = []
        # Set True by _collect_home_feed when neither the primary chip label nor
        # any alternate is found in YouTube's filter bar. Read by the rotation
        # orchestrator after collect() to auto-disable the chip.
        self._chip_missing: bool = False
        # Set True when the chip *was* found and clicked (aria-selected=true) but
        # YouTube did not refresh the underlying grid — top video IDs match the
        # 'All' feed baseline. Distinct from _chip_missing: the chip is fine, this
        # is a transient YouTube response. Orchestrator skips persistence and does
        # NOT count this toward auto-disable.
        self._feed_not_transitioned: bool = False

    def _collect_home_feed(self, page: Page) -> List[HomeRecommendation]:
        """
        Override base to click the configured chip before collecting the grid.
        Mirrors base implementation otherwise.
        """
        # Navigate and prepare
        resp = page.goto(self.HOME_URL, wait_until="domcontentloaded")
        check_page(page, "chip feed", resp)  # PORT FIX: a block page switches YouTube off
        self._dismiss_consent(page)
        page.wait_for_timeout(self.initial_wait_ms)

        # Capture the unfiltered ('All') feed's top video IDs as a baseline so we
        # can confirm the chip click actually transitions the grid below. YouTube
        # sometimes renders the chip as aria-selected=true without swapping the
        # underlying feed (verified 2026-05-05: 'AI'-tagged collection contained
        # videos like aMkJ2u8j6uM that are not AI-related — feed never updated).
        ids_before = self._capture_top_video_ids(page, n=6)

        # Ensure the configured chip is selected; fall back through alternate casings
        try:
            selected = self._select_chip_by_label(page, label=self.chip_label, timeout_ms=12_000)
            if not selected:
                for alt in self._chip_label_alternates:
                    if self._select_chip_by_label(page, label=alt, timeout_ms=6_000):
                        selected = True
                        break
            if not selected:
                # Emit chip inventory at WARNING level for visibility in default logs
                try:
                    inventory = page.evaluate(
                        """
                        () => {
                          const host = document.querySelector('ytd-feed-filter-chip-bar-renderer');
                          if (!host) return [];
                          const norm = (s) => String(s || '').toLowerCase().replace(/[\\s\\u00A0]+/g, ' ').trim();
                          const items = [];
                          const chips = host.querySelectorAll("yt-chip-cloud-chip-renderer, button[role='tab']");
                          for (const el of chips) {
                            const btn = el.matches('button') ? el : (el.querySelector("button[role='tab'], .ytChipShapeButtonReset") || el);
                            const txt = norm(el.innerText || el.textContent || '');
                            const sel = btn ? String(btn.getAttribute("aria-selected") || "").toLowerCase() : "";
                            if (txt) items.push(`${txt}${sel === "true" ? " [selected]" : ""}`);
                          }
                          return items;
                        }
                        """
                    )
                except Exception:
                    inventory = None
                try:
                    if inventory and isinstance(inventory, list) and inventory:
                        self.logger.warning(
                            "'%s' chip not found; chips visible: %s — auto-disabling chip",
                            self.chip_label, inventory,
                        )
                    else:
                        self.logger.warning(
                            "'%s' chip not found and no chip-bar inventory captured — auto-disabling chip",
                            self.chip_label,
                        )
                except Exception:
                    pass
                self._chip_missing = True
                # Capture inventory for fold-into-candidates so admin can re-add via approval
                if inventory and isinstance(inventory, list):
                    try:
                        self._chip_inventory = [str(x) for x in inventory if x]
                    except Exception:
                        pass
                raise ChipMissingError(
                    f"chip '{self.chip_label}' not present in YouTube filter bar"
                )
        except ChipMissingError:
            raise
        except Exception as chip_exc:
            try:
                self.logger.warning(
                    "Failed to select '%s' chip: %s", self.chip_label, chip_exc
                )
            except Exception:
                pass

        # Short settle after chip click to allow feed to update
        page.wait_for_timeout(max(1200, int(self.scroll_delay_ms * 0.75)))

        # Confirm the feed actually transitioned. aria-selected=true on the chip
        # is not sufficient — YouTube can flip the chip's selected state without
        # swapping the grid below (verified 2026-05-05: contamination risk).
        #
        # Poll instead of a fixed wait so slow networks get headroom: succeed
        # early on the first poll where ≥4 of 6 top IDs differ from the 'All'
        # baseline; fail only when the full timeout elapses with no transition.
        # Override timeout via CHIP_FEED_VERIFY_TIMEOUT_SEC (default 8s).
        if not self._wait_for_feed_transition(page, ids_before=ids_before):
            try:
                self._chip_inventory = self._read_chip_labels(page) or self._chip_inventory
            except Exception:
                pass
            self._feed_not_transitioned = True
            self.logger.warning(
                "chip '%s' click registered but feed did not transition within timeout — "
                "skipping scrape to avoid contaminating %s with 'All' feed videos",
                self.chip_label, self.FEED_TYPE,
            )
            return []

        # Capture chip labels visible on the Home chip bar for this run (best-effort).
        # The rotation job reads self._chip_inventory after collection to fold these
        # into candidate_chips — do not remove or break this attribute.
        try:
            chips = self._read_chip_labels(page)
            if chips:
                self._chip_inventory = chips
        except Exception:
            pass

        # Follow the base collector's logic from here
        card_selector = "ytd-rich-item-renderer, ytd-rich-grid-media, ytd-video-renderer, yt-lockup-view-model"
        cards = page.query_selector_all(card_selector)
        # If primary selectors find nothing, probe the DOM for any element containing a /watch link
        if not cards:
            self.logger.warning(
                "Primary card selectors matched 0 elements (%s) — probing DOM for video cards",
                self.FEED_TYPE,
            )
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
            # Fallback: walk up from /watch links to find meaningful container tags
            try:
                fallback_cards = page.query_selector_all("a[href*='/watch?v=']")
                if fallback_cards:
                    parent_cards = page.evaluate("""() => {
                        const links = document.querySelectorAll('a[href*="/watch?v="]');
                        const containers = new Set();
                        for (const a of links) {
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
                        self.logger.warning(
                            "Detected card container tags: %s — using as fallback selector",
                            parent_cards,
                        )
                        card_selector = ", ".join(parent_cards)
                        cards = page.query_selector_all(card_selector)
            except Exception as fb_exc:
                self.logger.warning("Fallback card detection failed: %s", fb_exc)
        self.logger.info(
            "Initial load (%s): found %d cards on YouTube home feed (selector: %s)",
            self.FEED_TYPE,
            len(cards),
            card_selector,
        )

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
                    self.logger.debug(
                        "Card skipped during extraction (%s), html snippet: %s",
                        self.FEED_TYPE,
                        snippet,
                    )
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

        self.logger.info(
            "Collected %d %s recommendations after %d scrolls",
            len(collected),
            self.FEED_TYPE,
            scrolls,
        )
        # Diagnostic: if cards were found but none extracted, dump sample HTML for debugging
        if not collected and cards:
            try:
                sample = cards[0]
                html_sample = sample.inner_html()[:2000]
                self.logger.warning(
                    "EXTRACTION DIAGNOSTIC — 0/%d cards extracted. First card HTML:\n%s",
                    len(cards),
                    html_sample,
                )
            except Exception:
                pass
        # Save a full-page screenshot after finishing all scrolls (if enabled)
        try:
            self._save_fullpage_screenshot(page)
        except Exception:
            # Best-effort only; do not affect scraping flow
            pass
        return collected

    # ------------------------------ Helpers --------------------------------- #

    def _capture_top_video_ids(self, page: Page, *, n: int = 6) -> List[str]:
        """Return the first N unique /watch?v=... ids visible in the feed grid."""
        try:
            ids = page.evaluate(
                """
                (n) => {
                  const out = [];
                  const seen = new Set();
                  const sel = 'ytd-rich-grid-media a[href*="/watch?v="], ' +
                              'ytd-rich-item-renderer a[href*="/watch?v="], ' +
                              'ytd-video-renderer a[href*="/watch?v="]';
                  for (const a of document.querySelectorAll(sel)) {
                    const m = (a.getAttribute('href') || '').match(/[?&]v=([\\w-]{11})/);
                    if (m && !seen.has(m[1])) {
                      seen.add(m[1]);
                      out.push(m[1]);
                      if (out.length >= n) break;
                    }
                  }
                  return out;
                }
                """,
                n,
            )
            return [str(x) for x in (ids or []) if x]
        except Exception:
            return []

    def _wait_for_feed_transition(
        self,
        page: Page,
        *,
        ids_before: List[str],
        timeout_sec: Optional[float] = None,
        poll_interval_ms: int = 500,
        min_changed: int = 4,
    ) -> bool:
        """Poll for feed transition, succeeding as soon as ≥min_changed top IDs
        differ from ``ids_before``. Returns False only when the timeout elapses.

        Slow Windows servers can legitimately need 6-10s for YouTube to refresh
        the grid after a chip click, so a single fixed wait is too brittle. The
        poll exits as soon as we see the transition, so fast networks pay no
        extra latency.

        Timeout default 8s, override via ``CHIP_FEED_VERIFY_TIMEOUT_SEC`` env or
        the ``timeout_sec`` arg. The final attempt logs a warning when it fails.
        """
        if timeout_sec is None:
            try:
                timeout_sec = float(os.getenv("CHIP_FEED_VERIFY_TIMEOUT_SEC", "8"))
            except Exception:
                timeout_sec = 8.0
        deadline = time.monotonic() + max(0.5, float(timeout_sec))
        # Quiet polls until the very last attempt — only the final failure logs.
        while time.monotonic() < deadline:
            if self._verify_feed_transitioned(
                page, ids_before=ids_before, min_changed=min_changed, quiet=True
            ):
                return True
            page.wait_for_timeout(max(50, int(poll_interval_ms)))
        # Final attempt with logging so admins see the actual before/after IDs.
        return self._verify_feed_transitioned(
            page, ids_before=ids_before, min_changed=min_changed, quiet=False
        )

    def _verify_feed_transitioned(
        self,
        page: Page,
        *,
        ids_before: List[str],
        min_changed: int = 4,
        quiet: bool = False,
    ) -> bool:
        """Confirm the chip click actually swapped the underlying feed.

        Compares top video IDs after the click against ``ids_before``. If the
        majority overlap, the feed is still on its previous state ('All' on a
        fresh page load). Caller decides what to do with a False result.

        Set ``quiet=True`` on the first attempt of a retry sequence to suppress
        the warning log; only the final failure should log so admins aren't
        spammed with duplicate lines per run.
        """
        ids_after = self._capture_top_video_ids(page, n=6)
        if not ids_after:
            if not quiet:
                self.logger.warning(
                    "feed verification: 0 cards after '%s' chip click — treating as not transitioned",
                    self.chip_label,
                )
            return False
        if not ids_before:
            return True
        before_set = set(ids_before)
        unchanged = sum(1 for vid in ids_after if vid in before_set)
        changed = len(ids_after) - unchanged
        ok = changed >= min_changed
        if not ok and not quiet:
            self.logger.warning(
                "feed verification failed for '%s': %d/%d top cards unchanged "
                "(before=%s, after=%s) — chip click did not transition the grid",
                self.chip_label, unchanged, len(ids_after),
                ids_before[:6], ids_after[:6],
            )
        return ok

    def _select_chip_by_label(self, page: Page, *, label: str, timeout_ms: int = 8000) -> bool:
        """
        Find and activate the chip with the exact text label (case-insensitive).

        Combines the strategies from both legacy collectors for maximum robustness
        across YouTube layout variants. Strategy order:

          1. Playwright ARIA role + real `.click()` — uses Playwright's mouse-event
             dispatch which YouTube treats as a real user click and actually fires
             the feed-transition XHR (mirrors ai_recommendations_collector.py
             which the user confirms works). Tried FIRST because a JS `el.click()`
             only flips aria-selected client-side without triggering the navigation.
          2. JS-powered scroll + click — handles horizontally-overflowing chip
             carousels by programmatically scrolling the chip into view before
             clicking (originally from new_to_you_collector.py).
          3. CSS-only fallback iterating through known chip-bar selectors.
          4. Final JS exact-text search across all tab-role nodes in the chip bar.

        Returns True when we can verify the chip is selected (aria-selected=true),
        else False.
        """
        # 1) Wait for the chip bar to appear
        try:
            page.wait_for_selector("ytd-feed-filter-chip-bar-renderer", timeout=timeout_ms)
        except Exception:
            # Older/alternate layouts – attempt continued anyway
            pass

        # 2) Primary: ARIA role + Playwright real click. Strategy 1 in the legacy
        # ai_recommendations_collector.py — known to actually transition the feed.
        try:
            container = page.locator("ytd-feed-filter-chip-bar-renderer").first
            chip_tab = container.get_by_role(
                "tab", name=re.compile(rf"^{re.escape(label)}$", re.IGNORECASE)
            ).first
            if chip_tab and chip_tab.count() > 0:
                # If already selected, we're done
                try:
                    current = chip_tab.get_attribute("aria-selected")
                    if isinstance(current, str) and current.strip().lower() == "true":
                        return True
                except Exception:
                    pass

                # Ensure visible and centered
                try:
                    chip_tab.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass

                # Perform the click — Playwright dispatches a real mouse event,
                # which YouTube's chip handler requires for feed transition.
                try:
                    chip_tab.click(timeout=4000)
                except Exception:
                    # Fallback: sometimes chip click requires clicking the inner button
                    try:
                        inner = chip_tab.locator("button[role='tab']").first
                        if inner and inner.count() > 0:
                            inner.click(timeout=4000)
                    except Exception:
                        pass

                # Small wait for feed update and attribute to toggle
                page.wait_for_timeout(800)
                try:
                    current = chip_tab.get_attribute("aria-selected")
                    if isinstance(current, str) and current.strip().lower() == "true":
                        return True
                except Exception:
                    pass
        except Exception:
            pass

        # 3) Secondary: JS-powered search and scroll for chips that are
        # off-screen in the horizontally-scrolling chip carousel. Note that
        # JS `.click()` may only flip aria without triggering transition; the
        # feed-transition verifier in _collect_home_feed catches this.
        try:
            found_and_clicked = page.evaluate(
                """
                (target) => {
                  const host = document.querySelector('ytd-feed-filter-chip-bar-renderer');
                  if (!host) return false;

                  // Find all chip buttons
                  const chips = Array.from(host.querySelectorAll("yt-chip-cloud-chip-renderer"));
                  const targetLower = String(target).toLowerCase().trim();

                  let targetChip = null;
                  for (const chip of chips) {
                    const text = (chip.innerText || chip.textContent || '').toLowerCase().trim();
                    if (text === targetLower) {
                      targetChip = chip;
                      break;
                    }
                  }

                  if (!targetChip) return false;

                  // Scroll the container to reveal the chip
                  const scrollContainer = host.querySelector('#scroll-container, #chips, [role="tablist"]') || host;
                  try {
                    targetChip.scrollIntoView({behavior: 'smooth', block: 'nearest', inline: 'center'});
                  } catch (e) {}

                  // Also try programmatic horizontal scroll
                  try {
                    const chipRect = targetChip.getBoundingClientRect();
                    const containerRect = scrollContainer.getBoundingClientRect();
                    if (chipRect.left < containerRect.left || chipRect.right > containerRect.right) {
                      const scrollLeft = (scrollContainer.scrollLeft || 0) + (chipRect.left - containerRect.left) - 100;
                      scrollContainer.scrollLeft = Math.max(0, scrollLeft);
                    }
                  } catch (e) {}

                  // Find the button within the chip and click it
                  const btn = targetChip.querySelector("button[role='tab'], .ytChipShapeButtonReset, button") || targetChip;
                  try {
                    btn.click();
                    return true;
                  } catch (e) {
                    try {
                      targetChip.click();
                      return true;
                    } catch (e2) {
                      return false;
                    }
                  }
                }
                """,
                label,
            )
            if found_and_clicked:
                page.wait_for_timeout(900)
                # Verify selection via ARIA role
                try:
                    container = page.locator("ytd-feed-filter-chip-bar-renderer").first
                    verify = container.get_by_role(
                        "tab", name=re.compile(rf"^{re.escape(label)}$", re.IGNORECASE)
                    ).first
                    aria = verify.get_attribute("aria-selected")
                    if isinstance(aria, str) and aria.strip().lower() == "true":
                        return True
                except Exception:
                    pass
                # Fallback verification via selected-chip CSS
                try:
                    selected_chip = page.locator(
                        "ytd-feed-filter-chip-bar-renderer yt-chip-cloud-chip-renderer.iron-selected, "
                        "ytd-feed-filter-chip-bar-renderer [aria-selected='true']"
                    ).filter(has_text=re.compile(rf"^{re.escape(label)}$", re.IGNORECASE))
                    if selected_chip.count() > 0:
                        return True
                except Exception:
                    pass
        except Exception:
            pass

        # 4) CSS-only selection fallback
        css_candidates = [
            # New chip cloud renderer
            "ytd-feed-filter-chip-bar-renderer #chips yt-chip-cloud-chip-renderer button[role='tab']",
            "ytd-feed-filter-chip-bar-renderer button[role='tab']",
            # Legacy paper tabs
            "tp-yt-paper-tabs tp-yt-paper-tab",
        ]
        for sel in css_candidates:
            try:
                buttons = page.locator(sel)
                count = buttons.count()
            except Exception:
                count = 0

            if not count:
                continue

            try:
                for idx in range(min(count, 50)):  # defensive cap
                    btn = buttons.nth(idx)
                    try:
                        text = (btn.inner_text() or "").strip()
                    except Exception:
                        text = ""
                    if text.lower() == label.lower():
                        # If already selected, done
                        try:
                            aria = btn.get_attribute("aria-selected")
                            if isinstance(aria, str) and aria.strip().lower() == "true":
                                return True
                        except Exception:
                            pass

                        try:
                            btn.scroll_into_view_if_needed(timeout=1500)
                        except Exception:
                            pass
                        try:
                            btn.click(timeout=3000)
                        except Exception:
                            # Retry with direct JS click
                            try:
                                page.evaluate("(el) => el.click()", btn)
                            except Exception:
                                pass
                        page.wait_for_timeout(700)
                        try:
                            aria = btn.get_attribute("aria-selected")
                            if isinstance(aria, str) and aria.strip().lower() == "true":
                                return True
                        except Exception:
                            pass
                        # If we clicked a parent, try to read inner button aria
                        try:
                            inner_btn = btn.locator("button[role='tab']").first
                            aria = inner_btn.get_attribute("aria-selected")
                            if isinstance(aria, str) and aria.strip().lower() == "true":
                                return True
                        except Exception:
                            pass
                        return False
            except Exception:
                continue

        # 5) Final JS search across the chip bar for exact label match
        try:
            found_and_clicked = page.evaluate(
                """
                (target) => {
                  const host = document.querySelector('ytd-feed-filter-chip-bar-renderer') || document;
                  const nodes = host.querySelectorAll("button[role='tab'], yt-chip-cloud-chip-renderer button, tp-yt-paper-tabs tp-yt-paper-tab");
                  let candidate = null;
                  for (const el of nodes) {
                    const txt = (el.innerText || el.textContent || '').trim();
                    if (txt.toLowerCase() === String(target).toLowerCase()) {
                      candidate = el;
                      break;
                    }
                  }
                  if (!candidate) return false;
                  try { candidate.scrollIntoView({block:'nearest', inline:'center'}); } catch (e) {}
                  candidate.click();
                  return true;
                }
                """,
                label,
            )
            if found_and_clicked:
                page.wait_for_timeout(900)
                # Verify by checking the labelled tab has aria-selected
                try:
                    verify = page.locator("ytd-feed-filter-chip-bar-renderer").first.get_by_role(
                        "tab", name=re.compile(rf"^{re.escape(label)}$", re.IGNORECASE)
                    ).first
                    aria = verify.get_attribute("aria-selected")
                    return isinstance(aria, str) and aria.strip().lower() == "true"
                except Exception:
                    # As a weaker signal, ensure label text exists in a selected chip
                    try:
                        selected_chip = page.locator(
                            "ytd-feed-filter-chip-bar-renderer yt-chip-cloud-chip-renderer.iron-selected, "
                            "ytd-feed-filter-chip-bar-renderer [aria-selected='true']"
                        ).filter(has_text=re.compile(rf"^{re.escape(label)}$", re.IGNORECASE))
                        return selected_chip.count() > 0
                    except Exception:
                        return False
        except Exception:
            pass

        return False


def collect_chip_recommendations(
    chip_label: str,
    feed_type: str,
    video_tag: str,
    chip_label_alternates: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Wrapper function to collect chip-filtered home recommendations and return a result dict."""
    collector = ChipFilteredRecommendationsCollector(
        chip_label,
        feed_type,
        video_tag,
        chip_label_alternates=chip_label_alternates,
    )
    videos = collector.collect()
    return {
        "success": True,
        "count": len(videos),
        "chip_label": chip_label,
        "feed_type": feed_type,
        "videos": [v.as_dict() for v in videos],
        "chips_observed": list(getattr(collector, "_chip_inventory", []) or []),
    }


# Basic logger setup for this module if imported directly
logger = logging.getLogger("yt.chip_filtered")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
