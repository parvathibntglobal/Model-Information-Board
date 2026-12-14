"""
Virality Score Module — Computes a 0-10 virality score for YouTube videos.

Combines three signals:
  1. Engagement ratio: (likes + 5*comments) / views
  2. View velocity: views per hour since publish
  3. Recency: time decay — fresher content scores higher

Also provides a helper to convert the existing DB engagement_tag
(set by the PostgreSQL trigger in migration 064) to a numeric score.

Adapted from: scripts/compute_virality.py
DB trigger: db/migrations/064_add_video_engagement_tags.sql
"""
from __future__ import annotations

import math
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger("yt.scoring.virality")


# ---------------------------------------------------------------------------
# Engagement tag -> numeric score mapping
# ---------------------------------------------------------------------------

_ENGAGEMENT_TAG_SCORES: Dict[str, float] = {
    "viral_trending": 9.0,
    "trending": 7.0,
    "rising": 5.0,
    "moderate": 3.0,
    "low_engagement": 1.0,
    "declining": 1.0,
}


def engagement_tag_to_score(tag: Optional[str]) -> float:
    """
    Convert the engagement_tag (auto-set by DB trigger) to a 0-10 score.

    Tags are computed by the PostgreSQL trigger in migration 064:
      - viral_trending: VPH >= 5000 or trend >= 3000
      - trending: VPH >= 1000 or trend >= 800
      - rising: VPH >= 500 or trend >= 300
      - moderate: VPH >= 100 or trend >= 50
      - low_engagement / declining: everything else
    """
    if not tag:
        return 0.0
    return _ENGAGEMENT_TAG_SCORES.get(tag.strip().lower(), 0.0)


# ---------------------------------------------------------------------------
# Core virality formula
# ---------------------------------------------------------------------------

def compute_virality_score(
    view_count: Optional[int] = None,
    like_count: Optional[int] = None,
    comment_count: Optional[int] = None,
    duration_sec: Optional[int] = None,
    published_at: Optional[datetime] = None,
    engagement_tag: Optional[str] = None,
) -> float:
    """
    Compute a 0-10 virality score from engagement metrics.

    Formula (adapted from scripts/compute_virality.py):
      engagement_ratio = (likes + 5 * comments) / views
      velocity = log10(views / max(duration, 1))
      recency = 1 / (1 + hours_since_publish / 24)
      raw = engagement_ratio * velocity * recency * 100

    Falls back to engagement_tag if numeric metrics are unavailable.

    Args:
        view_count: Total views
        like_count: Total likes
        comment_count: Total comments
        duration_sec: Video duration in seconds
        published_at: When the video was published (timezone-aware)
        engagement_tag: DB trigger tag (viral_trending, trending, etc.)

    Returns:
        float: Score in range [0, 10]
    """
    views = int(view_count or 0)
    likes = int(like_count or 0)
    comments = int(comment_count or 0)
    duration = max(int(duration_sec or 60), 1)

    tag_score = engagement_tag_to_score(engagement_tag)

    # If no view data at all, fall back to engagement tag only
    if views <= 0:
        if tag_score > 0:
            logger.debug("virality: no view data, using engagement_tag='%s' -> %.1f", engagement_tag, tag_score)
            return tag_score
        return 0.0

    # If likes AND comments are both missing, use engagement_tag + velocity only
    # (many videos have views but no like/comment data from the collection API)
    if likes <= 0 and comments <= 0:
        velocity = math.log10(max(views / duration, 1))
        velocity_score = min(5.0, velocity * 1.5)  # 0-5 from view velocity

        # View count floor: don't trust viral_trending on very low view counts
        # The DB trigger flags new videos as viral just because VPH is high in first few minutes
        if views < 5000 and tag_score >= 7:
            tag_score = min(tag_score, 3.0)  # cap viral_trending to 3 for <5k views
            logger.debug("virality: capping tag score to 3.0 for low views=%d tag=%s", views, engagement_tag)
        if views < 1000 and tag_score >= 5:
            tag_score = min(tag_score, 2.0)  # cap trending to 2 for <1k views
            logger.debug("virality: capping tag score to 2.0 for very low views=%d tag=%s", views, engagement_tag)

        if tag_score > 0:
            # Blend: 60% tag + 40% velocity
            blended = tag_score * 0.6 + velocity_score * 0.4
            logger.debug("virality: no like/comment data, using tag=%s(%.1f) + velocity=%.1f -> %.1f",
                         engagement_tag, tag_score, velocity_score, blended)
            return round(min(10.0, blended), 2)
        else:
            logger.debug("virality: no like/comment/tag data, velocity only -> %.1f", velocity_score)
            return round(velocity_score, 2)

    # Full formula when all data available
    # Engagement ratio: higher likes + comments per view = more engaging
    engagement_ratio = (likes + 5 * comments) / max(views, 1)

    # Velocity: views relative to duration — big numbers for popular content
    velocity = math.log10(max(views / duration, 1))

    # Recency: fresher content gets higher score
    hours_since = 1000.0  # default: old content
    if published_at:
        try:
            pub_aware = published_at
            if pub_aware.tzinfo is None:
                pub_aware = pub_aware.replace(tzinfo=timezone.utc)
            hours_since = max((datetime.now(timezone.utc) - pub_aware).total_seconds() / 3600, 0.01)
        except Exception:
            hours_since = 1000.0

    recency = 1.0 / (1.0 + hours_since / 24.0)

    # Combine signals
    raw = engagement_ratio * velocity * recency * 100

    # Clamp to 0-10
    score = min(10.0, max(0.0, round(raw, 2)))

    # Blend with engagement tag if available (30% tag, 70% computed)
    tag_score = engagement_tag_to_score(engagement_tag)
    if tag_score > 0 and score > 0:
        blended = score * 0.7 + tag_score * 0.3
        score = round(blended, 2)

    logger.debug(
        "virality: views=%d likes=%d comments=%d dur=%d hours=%.1f "
        "engagement=%.4f velocity=%.2f recency=%.3f tag=%s -> score=%.2f",
        views, likes, comments, duration, hours_since,
        engagement_ratio, velocity, recency, engagement_tag, score,
    )
    return score


# ---------------------------------------------------------------------------
# View velocity helper
# ---------------------------------------------------------------------------

def compute_view_velocity(
    view_count: Optional[int],
    published_at: Optional[datetime],
) -> Optional[float]:
    """
    Compute views per day since publish.

    This is what the LLM prompt calls 'viewVelocity'.
    Currently computed at runtime in _build_llm_payload() but not stored.

    Returns:
        float: Views per day, or None if data is insufficient
    """
    if not view_count or not published_at:
        return None
    try:
        pub_aware = published_at
        if pub_aware.tzinfo is None:
            pub_aware = pub_aware.replace(tzinfo=timezone.utc)
        days = max((datetime.now(timezone.utc) - pub_aware).days, 1)
        return round(view_count / days, 1)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Batch scorer for DB rows
# ---------------------------------------------------------------------------

def score_video_row(row: Dict[str, Any]) -> float:
    """
    Score a single DB row (dict with video fields).
    Expects keys: view_count, like_count, comment_count, duration_sec, published_at, engagement_tag
    """
    return compute_virality_score(
        view_count=row.get("view_count"),
        like_count=row.get("like_count"),
        comment_count=row.get("comment_count"),
        duration_sec=row.get("duration_sec"),
        published_at=row.get("published_at"),
        engagement_tag=row.get("engagement_tag"),
    )
