"""Velocity tiers: how fast a post is gathering engagement.

Adopted from the team's X pipeline (ytvideocollection, src/x/twitter/scheduler.py,
read 2026-12-10):

    weighted  = sum of weight x count       (contract `virality.weights.<platform>`)
    age       = hours from the post's own time to the session's start,
                at least `min_age_hours`
    velocity  = weighted / age

and the first tier that applies: breakout, viral, top_performer (at or above the
session's own `top_performer_percentile` of organic velocities, and never below
the trending bar), trending, normal.

Where ours differs from theirs, and why:

- X has no quotes term (theirs weighs quotes 3): the feed's action bar gives no
  quote count. Reddit has no awards term (theirs weighs awards 5): the feed does
  not give awards.
- Their percentile is over the tweets selected in the last 12 hours; ours is over
  one session's organic posts, the only batch a session has.
- The counts are read when the post scrolled into view, a few minutes after the
  session started; `age` uses the start, so it is a little short, never long.

A post without its own time, or without a count its platform's weights need, gets
tier None and the name of what was missing. Never a velocity of 0, which would
read as "nobody engaged".

Shadow, like Jev: it decides nothing, and the review page never shows it, so
judging stays blind. `report_lines` and `scores` set it beside the verdicts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from collect.browser_feeds.config import Virality

METHOD = "browser_feeds.virality/1"

#: Highest first; `label_all` takes the first that applies.
TIERS = ("breakout", "viral", "top_performer", "trending", "normal")


def _hours(created: str | None, seen: datetime) -> float | None:
    if not created:
        return None
    try:
        t = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        return None  # a time with no zone cannot be set against the session's
    return (seen - t).total_seconds() / 3600.0


def measure(post: dict[str, Any], weights: dict[str, float], seen: datetime, min_age: float):
    """The post's weighted engagement, age and velocity, or what was missing."""
    eng = post.get("engagement")
    if not eng:
        return {"tier": None, "missing": "engagement"}
    absent = [k for k in weights if eng.get(k) is None]
    if absent:
        return {"tier": None, "missing": ",".join(absent)}
    age = _hours(post.get("created_at"), seen)
    if age is None:
        return {"tier": None, "missing": "created_at"}
    weighted = sum(w * eng[k] for k, w in weights.items())
    age = max(age, min_age)
    return {
        "weighted": round(weighted, 2),
        "age_hours": round(age, 2),
        "velocity": round(weighted / age, 2),
        "tier": None,  # set by label_all, which needs the session's percentile
    }


def _percentile(values: list[float], pct: int) -> float | None:
    if not values:
        return None
    s = sorted(values)
    return s[int(pct / 100 * (len(s) - 1))]  # the team's index, not an interpolation


def _tier(v: float, cfg: Virality, top_at: float | None) -> str:
    if v >= cfg.breakout:
        return "breakout"
    if v >= cfg.viral:
        return "viral"
    if top_at is not None and v >= max(top_at, cfg.trending):
        return "top_performer"
    if v >= cfg.trending:
        return "trending"
    return "normal"


def label_all(posts: list[dict[str, Any]], cfg: Virality, platform: str, seen: datetime):
    """Put `virality` on every post; return the session's summary."""
    weights = cfg.weights.get(platform)
    for p in posts:
        p["virality"] = (
            measure(p, weights, seen, cfg.min_age_hours)
            if weights is not None
            else {"tier": None, "missing": "weights"}  # its parser gives no counts
        )
    organic = [
        p["virality"]["velocity"]
        for p in posts
        if not p.get("promoted") and "velocity" in p["virality"]
    ]
    top_at = _percentile(organic, cfg.top_performer_percentile)
    counts = dict.fromkeys(TIERS, 0)
    missing = 0
    for p in posts:
        v = p["virality"]
        if "velocity" not in v:
            missing += 1
            continue
        v["tier"] = _tier(v["velocity"], cfg, top_at)
        counts[v["tier"]] += 1
    return {
        "method": METHOD,
        "seen_at": seen.isoformat(),
        "weights": dict(weights) if weights is not None else None,
        "top_performer_at": top_at,
        "tiers": counts,
        "unmeasured": missing,
    }


def report_lines(summary: dict[str, Any] | None) -> list[str]:
    if not summary:
        return ["  virality: not measured"]
    t = summary["tiers"]
    top = summary["top_performer_at"]
    return [
        "  virality (shadow): "
        + ", ".join(f"{k} {t[k]}" for k in TIERS)
        + f"; unmeasured {summary['unmeasured']}"
        + (f"; top_performer at velocity >= {top:g}" if top is not None else "")
    ]


def scores(recs, judged, drawn) -> dict[str, dict[str, list]]:
    """Each judged post's velocity tier and verdict, all judged and sample only.

    `judged` is verdicts.load's latest verdict per post; `drawn` each session's
    sampled post ids. Ads are left out: the feed's choice is the organic posts."""
    out: dict[str, dict[str, list]] = {"all judged": {}, "random sample only": {}}
    for rec in recs:
        sampled = drawn.get(rec.get("session_id", ""), set())
        for p in rec.get("posts", []):
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            if p.get("promoted") or v not in ("useful", "not_useful"):
                continue
            tier = (p.get("virality") or {}).get("tier") or "unmeasured"
            for scope in out:
                if scope == "random sample only" and p["post_id"] not in sampled:
                    continue
                out[scope].setdefault(tier, []).append(v == "useful")
    return out


def score_lines(groups: dict[str, dict[str, list]]) -> list[str]:
    if not any(groups.values()):
        return ["virality: no judged post has been measured yet"]
    lines = ["velocity tier against your verdicts (shadow; counts, not a ruling):"]
    for scope, by_tier in groups.items():
        n = sum(len(v) for v in by_tier.values())
        u = sum(sum(v) for v in by_tier.values())
        lines.append(f"  {scope}: {n} judged, {u} useful")
        for tier in (*TIERS, "unmeasured"):
            rows = by_tier.get(tier)
            if rows:
                lines.append(f"    {tier:<14} {sum(rows)} useful of {len(rows)}")
    return lines
