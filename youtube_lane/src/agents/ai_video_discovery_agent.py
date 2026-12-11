from __future__ import annotations

import logging
import math
import re  # PORT FIX #3
import statistics
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set


def _kw_in(keyword: str, text: str) -> bool:
    """PORT FIX #3: the team's matching rule from src/scoring/user_interest.py.

    A term of 4 characters or fewer must be a whole word (re \\b on both
    sides); a longer term may appear inside a word, as before.
    """
    if not keyword:
        return False
    if len(keyword) <= 4:
        return re.search(r"\b" + re.escape(keyword) + r"\b", text) is not None
    return keyword in text


AI_KEYWORDS = {
    "ai",
    "artificial intelligence",
    "machine learning",
    "ml",
    "deep learning",
    "neural",
    "neural network",
    "large language model",
    "llm",
    "chatgpt",
    "gpt",
    "openai",
    "anthropic",
    "claude",
    "midjourney",
    "stability ai",
    "diffusion",
    "transformer",
    "autonomous agent",
    "agentic",
    "robot",
    "robotics",
    "computer vision",
    "reinforcement learning",
    "generative",
    "genai",
    "langchain",
    "auto gpt",
    "ai news",
    "ai update",
    "ai trend",
}

ENGAGEMENT_KEYS = ("viewCount", "likeCount", "commentCount", "subscriberCount")


def _load_keywords_from_db() -> Optional[Set[str]]:
    """
    Load active primary/secondary keywords from the DB for heuristic scoring (B9).
    Returns a set of lowercased keyword strings (including aliases), or None on error.
    """
    try:
        from src.db_pool import get_bg_connection as _get_bg_connection
        with _get_bg_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT keyword, COALESCE(aliases, '[]'::jsonb) AS aliases
                    FROM relevance_keywords
                    WHERE is_active = TRUE
                      AND priority_type IN ('primary', 'secondary')
                    """
                )
                rows = cur.fetchall() or []
            terms: Set[str] = set()
            for r in rows:
                kw = str(r.get("keyword") or "").strip().lower()
                if kw:
                    terms.add(kw)
                for alias in (r.get("aliases") or []):
                    a = str(alias).strip().lower()
                    if a:
                        terms.add(a)
            return terms if terms else None
    except Exception:
        return None


@dataclass(frozen=True)
class HomeVideoCandidate:
    video_id: Optional[str]
    title: str
    watch_url: str
    channel_name: Optional[str]
    channel_url: Optional[str]
    description: Optional[str]
    badges: Sequence[str]
    published_time_text: Optional[str]
    view_count_text: Optional[str]
    raw_payload: Dict[str, Any]


@dataclass(frozen=True)
class SelectedHomeVideo:
    video_id: str
    yt_channel_id: Optional[str]
    title: str
    watch_url: str
    channel_name: Optional[str]
    channel_url: Optional[str]
    badges: Sequence[str]
    published_time_text: Optional[str]
    view_count_text: Optional[str]
    ai_relevance_score: float
    trend_probability: float
    follow_recommendation_score: float
    channel_follow_status: bool
    selected_status: bool
    metadata: Dict[str, Any]


class AIVideoDiscoveryAgent:
    def __init__(
        self,
        *,
        keywords: Optional[Sequence[str]] = None,
        selection_threshold: float = 0.55,
        min_ai_threshold: float = 0.4,
    ) -> None:
        self.logger = logging.getLogger("yt.ai_video_discovery_agent")
        self.selection_threshold = float(selection_threshold)
        self.min_ai_threshold = float(min_ai_threshold)
        if keywords is not None:
            self.keywords = self._normalize_keywords(keywords)
        else:
            # B9: Load active primary/secondary keywords from DB; fall back to empty list
            db_kws = _load_keywords_from_db()
            self.keywords = list(db_kws) if db_kws else []
        self.logger.debug(
            "Initialized AIVideoDiscoveryAgent selection_threshold=%.2f min_ai_threshold=%.2f keyword_count=%d",
            self.selection_threshold,
            self.min_ai_threshold,
            len(self.keywords),
        )

    def select_videos(
        self,
        candidates: Sequence[HomeVideoCandidate],
        *,
        existing_video_ids: Set[str],
        followed_channel_ids: Set[str],
        followed_channel_names: Dict[str, str],
        followed_channel_urls: Dict[str, str],
    ) -> List[SelectedHomeVideo]:
        selected: List[SelectedHomeVideo] = []
        for candidate in candidates:
            if not candidate.video_id:
                self.logger.debug("Skipping recommendation without video_id title=%s", candidate.title)
                continue
            normalized_id = candidate.video_id.strip()
            if not normalized_id or normalized_id in existing_video_ids:
                self.logger.debug("Skipping known video_id=%s title=%s", normalized_id, candidate.title)
                continue
            title_tokens = candidate.title.lower()
            description_tokens = (candidate.description or "").lower()
            ai_relevance = self._score_ai_relevance(title_tokens, description_tokens)
            if ai_relevance < self.min_ai_threshold:
                self.logger.debug(
                    "low AI relevance %.2f < %.2f for video_id=%s title=%s",
                    ai_relevance,
                    self.min_ai_threshold,
                    normalized_id,
                    candidate.title,
                )
                continue
            trend_probability = self._estimate_trend_probability(candidate.raw_payload)
            follow_status = self._is_followed(
                candidate=candidate,
                followed_ids=followed_channel_ids,
                followed_names=followed_channel_names,
                followed_urls=followed_channel_urls,
            )
            follow_recommendation = self._score_follow_recommendation(
                ai_relevance=ai_relevance,
                trend_probability=trend_probability,
                already_followed=follow_status,
            )
            selected_status = ai_relevance >= self.selection_threshold
            metadata = {
                "raw_payload": candidate.raw_payload,
                "badges": list(candidate.badges),
                "published_time_text": candidate.published_time_text,
                "view_count_text": candidate.view_count_text,
                "selection_timestamp": datetime.utcnow().isoformat(),
            }
            selected.append(
                SelectedHomeVideo(
                    video_id=normalized_id,
                    yt_channel_id=candidate.raw_payload.get("channelId"),
                    title=candidate.title,
                    watch_url=candidate.watch_url,
                    channel_name=candidate.channel_name,
                    channel_url=candidate.channel_url,
                    badges=list(candidate.badges),
                    published_time_text=candidate.published_time_text,
                    view_count_text=candidate.view_count_text,
                    ai_relevance_score=round(ai_relevance, 3),
                    trend_probability=round(trend_probability, 3),
                    follow_recommendation_score=round(follow_recommendation, 3),
                    channel_follow_status=follow_status,
                    selected_status=selected_status,
                    metadata=metadata,
                )
            )
        selected.sort(key=lambda item: item.ai_relevance_score, reverse=True)
        return selected

    def _score_ai_relevance(self, title_tokens: str, description_tokens: str) -> float:
        text = f"{title_tokens} {description_tokens}"
        if not text.strip():
            return 0.0
        keywords = self.keywords or []
        # PORT FIX (team defect #3, anooj 2026-12-11: "fix both"): the test was
        # `keyword in text`, a substring test, so "ai" matched inside "said" and
        # "ml" inside "html". _kw_in uses the team's own rule from
        # src/scoring/user_interest.py: whole words for a term of 4 characters
        # or fewer, substring for a longer one.
        alphas = [
            1.0 if _kw_in(keyword, title_tokens) else 0.65 if _kw_in(keyword, description_tokens) else 0.0
            for keyword in keywords
        ]
        ai_matches = [
            1.0 if _kw_in(keyword, text) else 0.0
            for keyword in AI_KEYWORDS
        ]
        combined = alphas + ai_matches
        filtered = [score for score in combined if score > 0.0]
        if not filtered:
            return 0.0
        return min(1.0, statistics.mean(filtered) + 0.15)

    def _estimate_trend_probability(self, raw_payload: Dict[str, Any]) -> float:
        metrics = [
            float(raw_payload.get(key, 0) or 0.0)
            for key in ENGAGEMENT_KEYS
        ]
        non_zero = [value for value in metrics if value > 0]
        if not non_zero:
            return 0.15
        log_sum = sum(math.log(value + 1.0) for value in non_zero)
        normalized = min(1.0, log_sum / 25.0)
        return max(0.05, normalized)

    def _score_follow_recommendation(
        self,
        *,
        ai_relevance: float,
        trend_probability: float,
        already_followed: bool,
    ) -> float:
        if already_followed:
            return min(1.0, ai_relevance * 0.6 + trend_probability * 0.2)
        return min(1.0, ai_relevance * 0.6 + trend_probability * 0.4 + 0.15)

    def _is_followed(
        self,
        *,
        candidate: HomeVideoCandidate,
        followed_ids: Set[str],
        followed_names: Dict[str, str],
        followed_urls: Dict[str, str],
    ) -> bool:
        channel_id = (candidate.raw_payload.get("channelId") or "").strip().lower()
        if channel_id and channel_id in followed_ids:
            return True
        channel_url = (candidate.channel_url or "").strip().rstrip("/").lower()
        if channel_url and channel_url in followed_urls:
            return True
        channel_name = (candidate.channel_name or "").strip().lower()
        if channel_name and channel_name in followed_names:
            return True
        return False

    @staticmethod
    def _normalize_keywords(raw_keywords: Any) -> List[str]:
        resolved: Iterable[str]
        if isinstance(raw_keywords, dict):
            resolved = raw_keywords.values()
        elif isinstance(raw_keywords, (list, tuple, set)):
            resolved = raw_keywords
        elif raw_keywords:
            resolved = [str(raw_keywords)]
        else:
            resolved = []
        normalized: List[str] = []
        for keyword in resolved:
            token = str(keyword or "").strip().lower()
            if token:
                normalized.append(token)
        return normalized