"""
Composite Importance Scorer — Combines all signals into a single importance score.

7 signals weighted to produce a 0-100 importance score:
  Signal 1: AI/Topic Relevance      25%
  Signal 2: Virality Score           25%
  Signal 3: User Interest Match      15%
  Signal 4: Breaking News/Freshness  15%
  Signal 5: Channel Trust            10%
  Signal 6: Sentiment Score           5%
  Signal 7: Content Velocity          5%

The composite score determines:
  - Whether a video gets SELECTED vs SKIPPED
  - Priority in the transcription queue
  - Ranking in seekbot feeds

Threshold: SELECT if importance >= 40 OR any single signal >= 7
"""
from __future__ import annotations

import json
import logging
import math
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from src.scoring.virality import compute_virality_score, compute_view_velocity, engagement_tag_to_score
from src.scoring.user_interest import compute_user_interest_score, get_cached_interests

logger = logging.getLogger("yt.scoring.importance")


# ---------------------------------------------------------------------------
# Signal weights (must sum to 1.0)
# ---------------------------------------------------------------------------

DEFAULT_WEIGHTS = {
    "ai_relevance": 0.25,
    "virality": 0.25,
    "user_interest": 0.15,
    "breaking_news": 0.15,
    "channel_quality": 0.10,
    "sentiment": 0.05,
    "content_velocity": 0.05,
}

# Thresholds
SELECT_COMPOSITE_THRESHOLD = 40  # composite score >= 40 -> SELECT
SELECT_SINGLE_SIGNAL_THRESHOLD = 7  # any single signal >= 7 -> SELECT
BREAKING_NEWS_HOURS = 48  # content < 48h old gets freshness boost
MIN_VIRALITY_FOR_SELECT = 3.0  # minimum virality score to be SELECTED
MIN_VIEWS_FOR_VIRAL_TAG = 5000  # don't trust viral_trending engagement_tag below this view count
MIN_VIEWS_FOR_SELECT = 1000  # absolute minimum views required for selection (unless AI >= 8)


# ---------------------------------------------------------------------------
# Individual signal scorers (0-10 each)
# ---------------------------------------------------------------------------

def _score_breaking_news(
    published_at: Optional[datetime] = None,
    view_velocity: Optional[float] = None,
    engagement_tag: Optional[str] = None,
) -> float:
    """
    Breaking news / freshness score (0-10).

    High score when: content is fresh AND gaining traction fast.
      - Published < 6h ago + trending = 10
      - Published < 24h ago + rising = 7
      - Published < 48h ago + moderate engagement = 4
      - Older than 48h = 0-2 (only if extremely viral)
    """
    if not published_at:
        return 0.0

    try:
        pub = published_at
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=timezone.utc)
        hours = (datetime.now(timezone.utc) - pub).total_seconds() / 3600
    except Exception:
        return 0.0

    # Freshness component (0-5)
    if hours <= 6:
        freshness = 5.0
    elif hours <= 12:
        freshness = 4.0
    elif hours <= 24:
        freshness = 3.0
    elif hours <= 48:
        freshness = 2.0
    elif hours <= 72:
        freshness = 1.0
    else:
        freshness = 0.0

    # Velocity/trending component (0-5)
    # Don't trust viral_trending tag on low-view videos (false positive from DB trigger)
    trending = 0.0
    tag = (engagement_tag or "").lower()
    actual_views = int(view_velocity or 0) if view_velocity else 0
    # Rough check: if we have view_velocity, use it to validate the tag
    if tag == "viral_trending":
        trending = 5.0
    elif tag == "trending":
        trending = 4.0
    elif tag == "rising":
        trending = 3.0
    elif tag == "moderate":
        trending = 1.5

    # Velocity boost
    if view_velocity and view_velocity > 10000:
        trending = min(5.0, trending + 2.0)
    elif view_velocity and view_velocity > 5000:
        trending = min(5.0, trending + 1.0)

    return min(10.0, freshness + trending)


def _score_channel_quality(
    channel_score: Optional[float] = None,
    trust_tag: Optional[str] = None,
) -> float:
    """
    Channel quality score (0-10).

    Uses existing channel scoring system (migration 081/109):
      channel_score: 0-100 composite (trust + selection + subscribers + engagement + consistency + recency)
      trust_tag: trusted|reliable|mixed|dubious|untrusted|unknown
    """
    score = 0.0

    # Channel score: 0-100 mapped to 0-7
    if channel_score is not None:
        try:
            score = min(7.0, float(channel_score) / 100 * 7)
        except (TypeError, ValueError):
            pass

    # Trust tag bonus: 0-3
    tag_bonus = {
        "trusted": 3.0,
        "reliable": 2.5,
        "mixed": 1.5,
        "unknown": 1.0,
        "dubious": 0.5,
        "untrusted": 0.0,
    }
    if trust_tag:
        score += tag_bonus.get(trust_tag.strip().lower(), 1.0)

    return min(10.0, round(score, 2))


def _score_sentiment(
    like_count: Optional[int] = None,
    comment_count: Optional[int] = None,
    view_count: Optional[int] = None,
) -> float:
    """
    Sentiment proxy score (0-10).

    Without actual comment sentiment analysis, we use engagement ratios:
      - like/view ratio > 5% = highly rated (score 8-10)
      - like/view ratio > 3% = well received (score 5-7)
      - comment/view ratio > 1% = high engagement (bonus +2)
    """
    views = int(view_count or 0)
    likes = int(like_count or 0)
    comments = int(comment_count or 0)

    if views <= 0:
        return 0.0

    like_ratio = likes / views
    comment_ratio = comments / views

    score = 0.0
    if like_ratio >= 0.05:
        score = 8.0
    elif like_ratio >= 0.03:
        score = 6.0
    elif like_ratio >= 0.02:
        score = 4.0
    elif like_ratio >= 0.01:
        score = 2.0

    # Comment engagement bonus
    if comment_ratio >= 0.02:
        score = min(10.0, score + 2.0)
    elif comment_ratio >= 0.01:
        score = min(10.0, score + 1.0)

    return round(score, 2)


def _score_content_velocity(
    view_count: Optional[int] = None,
    prev_view_count: Optional[int] = None,
    published_at: Optional[datetime] = None,
) -> float:
    """
    Content velocity score (0-10) — is engagement accelerating?

    Uses the prev_view_count field (set by DB trigger migration 064)
    to detect acceleration vs deceleration.
    """
    views = int(view_count or 0)
    prev = int(prev_view_count or 0)

    if views <= 0:
        return 0.0

    # If we have previous checkpoint, compute acceleration
    if prev > 0 and views > prev:
        growth_pct = (views - prev) / max(prev, 1) * 100
        if growth_pct >= 100:
            return 9.0  # doubled
        elif growth_pct >= 50:
            return 7.0
        elif growth_pct >= 20:
            return 5.0
        elif growth_pct >= 5:
            return 3.0
        return 1.0

    # Fallback: use absolute velocity
    velocity = compute_view_velocity(view_count, published_at)
    if velocity is None:
        return 0.0
    if velocity >= 50000:
        return 9.0
    elif velocity >= 10000:
        return 7.0
    elif velocity >= 5000:
        return 5.0
    elif velocity >= 1000:
        return 3.0
    return 1.0


# ---------------------------------------------------------------------------
# Composite scorer
# ---------------------------------------------------------------------------

def compute_importance_score(
    video: Dict[str, Any],
    ai_relevance_score: Optional[float] = None,
    user_interests: Optional[Set[str]] = None,
    weights: Optional[Dict[str, float]] = None,
) -> Dict[str, Any]:
    """
    Compute the composite importance score for a video.

    Args:
        video: Dict with video fields from DB (title, description, view_count, etc.)
        ai_relevance_score: Pre-computed AI relevance from the LLM (0-10). If None, set to 0.
        user_interests: Pre-loaded user interests set. If None, loads from cache.
        weights: Custom signal weights. If None, uses DEFAULT_WEIGHTS.

    Returns:
        Dict with:
          importance_score: float (0-100)
          virality_score: float (0-10)
          user_interest_score: float (0-10)
          status_recommendation: "SELECTED" or "SKIPPED"
          breakdown: dict of per-signal scores
          reason: human-readable explanation
    """
    w = weights or DEFAULT_WEIGHTS

    # --- Signal 1: AI Relevance (from LLM or existing relevance_score) ---
    sig_ai = float(ai_relevance_score or video.get("relevance_score") or 0)
    sig_ai = min(10.0, max(0.0, sig_ai))

    # --- Signal 2: Virality ---
    sig_virality = compute_virality_score(
        view_count=video.get("view_count"),
        like_count=video.get("like_count"),
        comment_count=video.get("comment_count"),
        duration_sec=video.get("duration_sec"),
        published_at=video.get("published_at"),
        engagement_tag=video.get("engagement_tag"),
    )

    # --- Signal 3: User Interest Match ---
    if user_interests is None:
        user_interests = get_cached_interests()
    sig_interest = compute_user_interest_score(
        title=video.get("title"),
        description=video.get("description"),
        interests=user_interests,
    )

    # --- Signal 4: Breaking News / Freshness ---
    view_velocity = compute_view_velocity(video.get("view_count"), video.get("published_at"))
    sig_breaking = _score_breaking_news(
        published_at=video.get("published_at"),
        view_velocity=view_velocity,
        engagement_tag=video.get("engagement_tag"),
    )

    # --- Signal 5: Channel Quality ---
    sig_channel = _score_channel_quality(
        channel_score=video.get("channel_score") or video.get("score"),
        trust_tag=video.get("trust_tag") or video.get("channel_trust_tag"),
    )

    # --- Signal 6: Sentiment ---
    sig_sentiment = _score_sentiment(
        like_count=video.get("like_count"),
        comment_count=video.get("comment_count"),
        view_count=video.get("view_count"),
    )

    # --- Signal 7: Content Velocity ---
    sig_velocity = _score_content_velocity(
        view_count=video.get("view_count"),
        prev_view_count=video.get("prev_view_count"),
        published_at=video.get("published_at"),
    )

    # --- Composite score (0-100) ---
    composite = (
        sig_ai * w["ai_relevance"]
        + sig_virality * w["virality"]
        + sig_interest * w["user_interest"]
        + sig_breaking * w["breaking_news"]
        + sig_channel * w["channel_quality"]
        + sig_sentiment * w["sentiment"]
        + sig_velocity * w["content_velocity"]
    ) * 10  # scale from 0-10 weighted to 0-100

    composite = round(min(100.0, max(0.0, composite)), 2)

    # --- Decision ---
    all_signals = {
        "ai_relevance": sig_ai,
        "virality": sig_virality,
        "user_interest": sig_interest,
        "breaking_news": sig_breaking,
        "channel_quality": sig_channel,
        "sentiment": sig_sentiment,
        "content_velocity": sig_velocity,
    }

    any_high = any(v >= SELECT_SINGLE_SIGNAL_THRESHOLD for v in all_signals.values())
    above_threshold = composite >= SELECT_COMPOSITE_THRESHOLD

    # Virality gate: require minimum virality to be selected
    # This prevents low-view videos with false viral_trending tags from being selected
    views = int(video.get("view_count") or 0)
    has_real_virality = sig_virality >= MIN_VIRALITY_FOR_SELECT
    has_enough_views = views >= MIN_VIEWS_FOR_VIRAL_TAG

    # Cap breaking_news score for low-view videos with viral tag (false positive)
    if not has_enough_views and (video.get("engagement_tag") or "").lower() in ("viral_trending", "trending"):
        sig_breaking = min(sig_breaking, 3.0)  # cap at 3 for low-view "viral" videos
        all_signals["breaking_news"] = sig_breaking
        # Recompute composite with capped breaking_news
        composite = (
            sig_ai * w["ai_relevance"]
            + sig_virality * w["virality"]
            + sig_interest * w["user_interest"]
            + sig_breaking * w["breaking_news"]
            + sig_channel * w["channel_quality"]
            + sig_sentiment * w["sentiment"]
            + sig_velocity * w["content_velocity"]
        ) * 10
        composite = round(min(100.0, max(0.0, composite)), 2)
        above_threshold = composite >= SELECT_COMPOSITE_THRESHOLD

    meets_min_views = views >= MIN_VIEWS_FOR_SELECT
    strong_ai = sig_ai >= 8  # very strong AI signal can override low views

    if (any_high or above_threshold) and (has_real_virality or has_enough_views or strong_ai) and (meets_min_views or strong_ai):
        # SELECT only if:
        # - Has real virality (>=3) OR enough views (>=5k) OR very strong AI (>=8)
        # - AND has minimum views (>=1k) OR very strong AI (>=8)
        status = "SELECTED"
        top_signal = max(all_signals, key=all_signals.get)
        top_value = all_signals[top_signal]
        reason = _generate_reason(status, top_signal, top_value, all_signals, video)
    else:
        status = "SKIPPED"
        skip_reasons = []
        if not has_real_virality:
            skip_reasons.append(f"low virality ({sig_virality:.1f}/10)")
        if not meets_min_views:
            skip_reasons.append(f"low views ({views})")
        if not strong_ai:
            skip_reasons.append(f"weak AI signal ({sig_ai:.0f}/10)")
        if skip_reasons:
            reason = "Skipped: " + ", ".join(skip_reasons) + "."
        else:
            reason = _generate_reason(status, None, 0, all_signals, video)

    breakdown = {
        "signals": all_signals,
        "weights": w,
        "composite": composite,
        "threshold": SELECT_COMPOSITE_THRESHOLD,
        "any_high_signal": any_high,
        "view_velocity": view_velocity,
    }

    logger.info(
        "importance: video=%s composite=%.1f status=%s top_signals=[ai=%.1f vir=%.1f int=%.1f brk=%.1f ch=%.1f]",
        video.get("yt_video_id", "?"), composite, status,
        sig_ai, sig_virality, sig_interest, sig_breaking, sig_channel,
    )

    return {
        "importance_score": composite,
        "virality_score": sig_virality,
        "user_interest_score": sig_interest,
        "status_recommendation": status,
        "breakdown": breakdown,
        "reason": reason,
        "signals": all_signals,
    }


# ---------------------------------------------------------------------------
# Reason generator
# ---------------------------------------------------------------------------

_SIGNAL_LABELS = {
    "ai_relevance": "AI/ML topic relevance",
    "virality": "high virality and engagement",
    "user_interest": "matches user interests",
    "breaking_news": "breaking/fresh news content",
    "channel_quality": "trusted channel",
    "sentiment": "positive audience sentiment",
    "content_velocity": "rapidly growing engagement",
}


def _generate_reason(
    status: str,
    top_signal: Optional[str],
    top_value: float,
    signals: Dict[str, float],
    video: Dict[str, Any],
) -> str:
    """Generate a human-readable reason for the selection decision."""
    title = (video.get("title") or "")[:60]

    if status == "SELECTED":
        label = _SIGNAL_LABELS.get(top_signal, top_signal or "unknown")
        # Find secondary signals
        secondary = [
            _SIGNAL_LABELS.get(k, k)
            for k, v in sorted(signals.items(), key=lambda x: -x[1])
            if k != top_signal and v >= 4
        ][:2]
        sec_text = f"; also scores on {', '.join(secondary)}" if secondary else ""
        return f"Selected for {label} (score {top_value:.0f}/10){sec_text}."
    else:
        # Find what was closest to threshold
        best = max(signals.items(), key=lambda x: x[1])
        return f"All signals below threshold. Strongest: {_SIGNAL_LABELS.get(best[0], best[0])} ({best[1]:.0f}/10)."


# ---------------------------------------------------------------------------
# Batch processing
# ---------------------------------------------------------------------------

def score_videos_batch(
    videos: List[Dict[str, Any]],
    ai_scores: Optional[Dict[str, float]] = None,
    weights: Optional[Dict[str, float]] = None,
) -> List[Dict[str, Any]]:
    """
    Score a batch of videos and return results.

    Args:
        videos: List of video dicts from DB
        ai_scores: Optional mapping of yt_video_id -> AI relevance score (0-10)
        weights: Custom signal weights

    Returns:
        List of result dicts, each containing importance_score, breakdown, etc.
    """
    user_interests = get_cached_interests()
    results = []

    for video in videos:
        vid = video.get("yt_video_id", "")
        ai_score = (ai_scores or {}).get(vid)
        result = compute_importance_score(
            video=video,
            ai_relevance_score=ai_score,
            user_interests=user_interests,
            weights=weights,
        )
        result["yt_video_id"] = vid
        results.append(result)

    return results
