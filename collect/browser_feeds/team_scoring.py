"""The team's selection scorers, copied from the YouTube lane (mib-yt-build).

Source: the team's repo ytvideocollection at 0fac27b (2026-05-15), as ported to
youtube_lane/ on feat/youtube-lane-build, PORT FIXes included. Every function
below is the team's, copied unchanged except where a line says `OURS:`. The
browser feeds adopt the YouTube lane's selection whole (anooj, 2026-12-11:
"start making our logic just like that, even with the filtering"), so where
the two lanes disagree this file follows the lane, not the board's own design.

    _kw_in, AI_KEYWORDS, score_ai_relevance
        src/agents/ai_video_discovery_agent.py (PORT FIX #3: whole words for a
        term of 4 characters or fewer)
    engagement_tag_to_score, compute_virality_score, compute_view_velocity
        src/scoring/virality.py
    compute_user_interest_score
        src/scoring/user_interest.py (interests passed in, never loaded here)
    DEFAULT_WEIGHTS, the thresholds, _score_breaking_news,
    _score_channel_quality, _score_sentiment, _score_content_velocity,
    compute_importance_score, _generate_reason
        src/scoring/importance.py (the code-only fallback when no model answer)
    age_factor, _char_ngrams, _jaccard, duplicate_groups, pick_kept
        src/agents/lane_rules.py (ours in the lane, anooj 2026-12-11; _char_ngrams
        and _jaccard are the team's src/ai_pis/module_9_2.py)

Changed everywhere, by ruff's safe fixes and its formatter only: annotations
(`Optional[X]` -> `X | None`, `Dict` -> `dict`), `timezone.utc` -> `UTC`, line
wrapping, and debug log lines dropped. No expression or branch was changed.

Not copied: anything that reads a database. A feed run touches no database
(contract browser_feeds.yaml, model_names_file), so the interests and the
keyword library are read once into a state file (selection.read_lane_inputs).
"""

from __future__ import annotations

import logging
import math
import re
import statistics
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger("browser_feeds.team_scoring")


# ---------------------------------------------------------------------------
# Round 1: the keyword pre-score (src/agents/ai_video_discovery_agent.py)
# ---------------------------------------------------------------------------


def _kw_in(keyword: str, text: str) -> bool:
    """PORT FIX #3: whole words for a term of 4 characters or fewer."""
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


def score_ai_relevance(title_tokens: str, description_tokens: str, keywords: set[str]) -> float:
    """AIVideoDiscoveryAgent._score_ai_relevance. OURS: a function, `keywords` passed in."""
    text = f"{title_tokens} {description_tokens}"
    if not text.strip():
        return 0.0
    alphas = [
        1.0
        if _kw_in(keyword, title_tokens)
        else 0.65
        if _kw_in(keyword, description_tokens)
        else 0.0
        for keyword in (keywords or [])
    ]
    ai_matches = [1.0 if _kw_in(keyword, text) else 0.0 for keyword in AI_KEYWORDS]
    combined = alphas + ai_matches
    filtered = [score for score in combined if score > 0.0]
    if not filtered:
        return 0.0
    return min(1.0, statistics.mean(filtered) + 0.15)


# ---------------------------------------------------------------------------
# Virality (src/scoring/virality.py)
# ---------------------------------------------------------------------------

_ENGAGEMENT_TAG_SCORES: dict[str, float] = {
    "viral_trending": 9.0,
    "trending": 7.0,
    "rising": 5.0,
    "moderate": 3.0,
    "low_engagement": 1.0,
    "declining": 1.0,
}


def engagement_tag_to_score(tag: str | None) -> float:
    if not tag:
        return 0.0
    return _ENGAGEMENT_TAG_SCORES.get(tag.strip().lower(), 0.0)


def compute_virality_score(
    view_count: int | None = None,
    like_count: int | None = None,
    comment_count: int | None = None,
    duration_sec: int | None = None,
    published_at: datetime | None = None,
    engagement_tag: str | None = None,
) -> float:
    views = int(view_count or 0)
    likes = int(like_count or 0)
    comments = int(comment_count or 0)
    duration = max(int(duration_sec or 60), 1)
    tag_score = engagement_tag_to_score(engagement_tag)
    if views <= 0:
        if tag_score > 0:
            return tag_score
        return 0.0
    if likes <= 0 and comments <= 0:
        velocity = math.log10(max(views / duration, 1))
        velocity_score = min(5.0, velocity * 1.5)
        if views < 5000 and tag_score >= 7:
            tag_score = min(tag_score, 3.0)
        if views < 1000 and tag_score >= 5:
            tag_score = min(tag_score, 2.0)
        if tag_score > 0:
            blended = tag_score * 0.6 + velocity_score * 0.4
            return round(min(10.0, blended), 2)
        return round(velocity_score, 2)
    engagement_ratio = (likes + 5 * comments) / max(views, 1)
    velocity = math.log10(max(views / duration, 1))
    hours_since = 1000.0
    if published_at:
        try:
            pub_aware = published_at
            if pub_aware.tzinfo is None:
                pub_aware = pub_aware.replace(tzinfo=UTC)
            hours_since = max((datetime.now(UTC) - pub_aware).total_seconds() / 3600, 0.01)
        except Exception:
            hours_since = 1000.0
    recency = 1.0 / (1.0 + hours_since / 24.0)
    raw = engagement_ratio * velocity * recency * 100
    score = min(10.0, max(0.0, round(raw, 2)))
    tag_score = engagement_tag_to_score(engagement_tag)
    if tag_score > 0 and score > 0:
        score = round(score * 0.7 + tag_score * 0.3, 2)
    return score


def compute_view_velocity(view_count: int | None, published_at: datetime | None) -> float | None:
    if not view_count or not published_at:
        return None
    try:
        pub_aware = published_at
        if pub_aware.tzinfo is None:
            pub_aware = pub_aware.replace(tzinfo=UTC)
        days = max((datetime.now(UTC) - pub_aware).days, 1)
        return round(view_count / days, 1)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# User interest (src/scoring/user_interest.py)
# ---------------------------------------------------------------------------

#: load_all_user_interests' own filter, applied by selection.read_lane_inputs.
INTEREST_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "are",
    "was",
    "has",
    "have",
    "will",
    "can",
    "not",
    "but",
    "all",
    "their",
    "what",
}


def compute_user_interest_score(
    title: str | None = None,
    description: str | None = None,
    interests: set[str] | None = None,
) -> float:
    if not interests:
        return 0.0
    text = ""
    if title:
        text += title.lower() + " "
    if description:
        text += description[:500].lower()
    if not text.strip():
        return 0.0
    matched = set()
    for interest in interests:
        if len(interest) <= 4:
            if re.search(r"\b" + re.escape(interest) + r"\b", text):
                matched.add(interest)
        elif interest in text:
            matched.add(interest)
    if not matched:
        return 0.0
    return round(min(10.0, len(matched) * 2.0), 2)


# ---------------------------------------------------------------------------
# The code-only composite (src/scoring/importance.py)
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
SIGNALS = tuple(DEFAULT_WEIGHTS)

SELECT_COMPOSITE_THRESHOLD = 40
SELECT_SINGLE_SIGNAL_THRESHOLD = 7
MIN_VIRALITY_FOR_SELECT = 3.0
MIN_VIEWS_FOR_VIRAL_TAG = 5000
MIN_VIEWS_FOR_SELECT = 1000


def _score_breaking_news(
    published_at: datetime | None = None,
    view_velocity: float | None = None,
    engagement_tag: str | None = None,
) -> float:
    if not published_at:
        return 0.0
    try:
        pub = published_at
        if pub.tzinfo is None:
            pub = pub.replace(tzinfo=UTC)
        hours = (datetime.now(UTC) - pub).total_seconds() / 3600
    except Exception:
        return 0.0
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
    trending = 0.0
    tag = (engagement_tag or "").lower()
    if tag == "viral_trending":
        trending = 5.0
    elif tag == "trending":
        trending = 4.0
    elif tag == "rising":
        trending = 3.0
    elif tag == "moderate":
        trending = 1.5
    if view_velocity and view_velocity > 10000:
        trending = min(5.0, trending + 2.0)
    elif view_velocity and view_velocity > 5000:
        trending = min(5.0, trending + 1.0)
    return min(10.0, freshness + trending)


def _score_channel_quality(
    channel_score: float | None = None, trust_tag: str | None = None
) -> float:
    score = 0.0
    if channel_score is not None:
        try:  # noqa: SIM105 - the team's code, kept as written
            score = min(7.0, float(channel_score) / 100 * 7)
        except (TypeError, ValueError):
            pass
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
    like_count: int | None = None,
    comment_count: int | None = None,
    view_count: int | None = None,
) -> float:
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
    if comment_ratio >= 0.02:
        score = min(10.0, score + 2.0)
    elif comment_ratio >= 0.01:
        score = min(10.0, score + 1.0)
    return round(score, 2)


def _score_content_velocity(
    view_count: int | None = None,
    prev_view_count: int | None = None,
    published_at: datetime | None = None,
) -> float:
    views = int(view_count or 0)
    prev = int(prev_view_count or 0)
    if views <= 0:
        return 0.0
    if prev > 0 and views > prev:
        growth_pct = (views - prev) / max(prev, 1) * 100
        if growth_pct >= 100:
            return 9.0
        elif growth_pct >= 50:
            return 7.0
        elif growth_pct >= 20:
            return 5.0
        elif growth_pct >= 5:
            return 3.0
        return 1.0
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


def _composite(signals: dict[str, float], w: dict[str, float]) -> float:
    c = sum(signals[k] * w[k] for k in w) * 10
    return round(min(100.0, max(0.0, c)), 2)


def compute_importance_score(
    video: dict[str, Any],
    ai_relevance_score: float | None = None,
    user_interests: set[str] | None = None,
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """The team's code-only decision. OURS: interests are passed in (never loaded)."""
    w = weights or DEFAULT_WEIGHTS
    sig_ai = min(10.0, max(0.0, float(ai_relevance_score or video.get("relevance_score") or 0)))
    sig_virality = compute_virality_score(
        view_count=video.get("view_count"),
        like_count=video.get("like_count"),
        comment_count=video.get("comment_count"),
        duration_sec=video.get("duration_sec"),
        published_at=video.get("published_at"),
        engagement_tag=video.get("engagement_tag"),
    )
    sig_interest = compute_user_interest_score(
        title=video.get("title"), description=video.get("description"), interests=user_interests
    )
    view_velocity = compute_view_velocity(video.get("view_count"), video.get("published_at"))
    sig_breaking = _score_breaking_news(
        published_at=video.get("published_at"),
        view_velocity=view_velocity,
        engagement_tag=video.get("engagement_tag"),
    )
    sig_channel = _score_channel_quality(
        channel_score=video.get("channel_score") or video.get("score"),
        trust_tag=video.get("trust_tag") or video.get("channel_trust_tag"),
    )
    sig_sentiment = _score_sentiment(
        like_count=video.get("like_count"),
        comment_count=video.get("comment_count"),
        view_count=video.get("view_count"),
    )
    sig_velocity = _score_content_velocity(
        view_count=video.get("view_count"),
        prev_view_count=video.get("prev_view_count"),
        published_at=video.get("published_at"),
    )
    all_signals = {
        "ai_relevance": sig_ai,
        "virality": sig_virality,
        "user_interest": sig_interest,
        "breaking_news": sig_breaking,
        "channel_quality": sig_channel,
        "sentiment": sig_sentiment,
        "content_velocity": sig_velocity,
    }
    composite = _composite(all_signals, w)
    any_high = any(v >= SELECT_SINGLE_SIGNAL_THRESHOLD for v in all_signals.values())
    above_threshold = composite >= SELECT_COMPOSITE_THRESHOLD
    views = int(video.get("view_count") or 0)
    has_real_virality = sig_virality >= MIN_VIRALITY_FOR_SELECT
    has_enough_views = views >= MIN_VIEWS_FOR_VIRAL_TAG
    if not has_enough_views and (video.get("engagement_tag") or "").lower() in (
        "viral_trending",
        "trending",
    ):
        sig_breaking = min(sig_breaking, 3.0)
        all_signals["breaking_news"] = sig_breaking
        composite = _composite(all_signals, w)
        above_threshold = composite >= SELECT_COMPOSITE_THRESHOLD
    meets_min_views = views >= MIN_VIEWS_FOR_SELECT
    strong_ai = sig_ai >= 8
    if (
        (any_high or above_threshold)
        and (has_real_virality or has_enough_views or strong_ai)
        and (meets_min_views or strong_ai)
    ):
        status = "SELECTED"
        top_signal = max(all_signals, key=all_signals.get)
        reason = _generate_reason(status, top_signal, all_signals[top_signal], all_signals)
    else:
        status = "SKIPPED"
        skip_reasons = []
        if not has_real_virality:
            skip_reasons.append(f"low virality ({sig_virality:.1f}/10)")
        if not meets_min_views:
            skip_reasons.append(f"low views ({views})")
        if not strong_ai:
            skip_reasons.append(f"weak AI signal ({sig_ai:.0f}/10)")
        reason = (
            "Skipped: " + ", ".join(skip_reasons) + "."
            if skip_reasons
            else _generate_reason(status, None, 0, all_signals)
        )
    return {
        "importance_score": composite,
        "virality_score": sig_virality,
        "user_interest_score": sig_interest,
        "status_recommendation": status,
        "breakdown": {
            "signals": all_signals,
            "weights": w,
            "composite": composite,
            "threshold": SELECT_COMPOSITE_THRESHOLD,
            "any_high_signal": any_high,
            "view_velocity": view_velocity,
        },
        "reason": reason,
        "signals": all_signals,
    }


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
    status: str, top_signal: str | None, top_value: float, signals: dict[str, float]
) -> str:
    if status == "SELECTED":
        label = _SIGNAL_LABELS.get(top_signal, top_signal or "unknown")
        secondary = [
            _SIGNAL_LABELS.get(k, k)
            for k, v in sorted(signals.items(), key=lambda x: -x[1])
            if k != top_signal and v >= 4
        ][:2]
        sec_text = f"; also scores on {', '.join(secondary)}" if secondary else ""
        return f"Selected for {label} (score {top_value:.0f}/10){sec_text}."
    best = max(signals.items(), key=lambda x: x[1])
    label = _SIGNAL_LABELS.get(best[0], best[0])
    return f"All signals below threshold. Strongest: {label} ({best[1]:.0f}/10)."


# ---------------------------------------------------------------------------
# The lane's rules (src/agents/lane_rules.py)
# ---------------------------------------------------------------------------


def age_factor(
    published_at: datetime | None,
    full_days: float,
    min_factor: float,
    keep_days: float,
    now: datetime | None = None,
) -> tuple[float | None, int | None]:
    """OURS: the three settings are passed in (the lane reads them from its settings)."""
    if published_at is None:
        return None, None
    now = now or datetime.now(UTC)
    p = published_at if published_at.tzinfo else published_at.replace(tzinfo=UTC)
    days = max(0, (now - p).days)
    if days <= full_days:
        return 1.0, days
    if days >= keep_days:
        return min_factor, days
    return round(1.0 - (1.0 - min_factor) * (days - full_days) / (keep_days - full_days), 3), days


def _char_ngrams(text: str, n: int = 3) -> set[str]:
    s = re.sub(r"\s+", " ", text.lower().strip())
    return {s[i : i + n] for i in range(len(s) - n + 1)} if len(s) >= n else set()


def _jaccard(a: str, b: str, n: int = 3) -> float:
    if not a or not b:
        return 0.0
    sa, sb = _char_ngrams(a, n), _char_ngrams(b, n)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def duplicate_groups(rows: list[dict[str, Any]], threshold: float) -> list[list[dict[str, Any]]]:
    """Groups (2 or more) of rows from different channels with alike titles."""
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if rows[i].get("yt_channel_id") == rows[j].get("yt_channel_id"):
                continue
            if (
                _jaccard(str(rows[i].get("title") or ""), str(rows[j].get("title") or ""))
                >= threshold
            ):
                parent[find(i)] = find(j)
    groups: dict[int, list[dict[str, Any]]] = {}
    for i, r in enumerate(rows):
        groups.setdefault(find(i), []).append(r)
    return [g for g in groups.values() if len({r.get("yt_channel_id") for r in g}) > 1]


def pick_kept(group: list[dict[str, Any]]) -> dict[str, Any]:
    """The trusted account's item, unless another scores strictly higher."""

    def key(r):
        pub = r.get("published_at")
        return (float(r.get("importance_score") or 0), -(pub.timestamp() if pub else float("inf")))

    trusted = [r for r in group if (r.get("trust_tag") or "").lower() == "trusted"]
    best = max(group, key=key)
    if not trusted:
        return best
    best_trusted = max(trusted, key=key)
    if float(best.get("importance_score") or 0) > float(best_trusted.get("importance_score") or 0):
        return best
    return best_trusted
