"""A random sample of each session's posts, for a person to judge.

Judging every post stops being possible once sessions run unattended (anooj,
2026-12-09: 40 a session can be judged, 200 over three sessions cannot). The
verdicts exist to measure the tiers - is a Tier 1 post useful, how often is a
tier 0 post useful anyway - and a measure needs posts chosen by chance, not by
the tiers it checks. So each session draws `review.sample.size` posts:

1. every tier in `review.sample.tiers` that the session has gets
   `min_per_tier` posts drawn from it (all of them when it has fewer), so a
   rare tier such as Tier 1 is never left out;
2. the remaining places are drawn from every eligible post not yet drawn.

Within one tier, the drawn posts are an equal-chance draw of that tier, so
"useful in n of m judged, out of N in the tier" is an honest per-tier figure.
Across tiers it is not: a rare tier is over-drawn on purpose, so an all-tier
rate would need weighting, and none is computed.

The draw is seeded by the session id and written ONCE, beside the session, as
`<session>.sample.json`, with the rule and each tier's count AT DRAW TIME. A
later reparse that moves a post to another tier does not move it in the
sample; the measure counts it under the tier it was drawn from, so the
per-tier draw stays an equal-chance one.
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds.config import Sample
from collect.browser_feeds.state import session_path

METHOD = "browser_feeds.sample/1"
SUFFIX = ".sample.json"


def eligible(posts: list[dict[str, Any]], tiers: tuple[str, ...]) -> list[dict[str, Any]]:
    """Posts a sample may draw: in one of `tiers`, and not an ad. A post with no
    ad marking either way is kept; its tier already says whether it was read."""
    return [
        p
        for p in posts
        if p.get("promoted") is not True and (p.get("relevance") or {}).get("tier") in tiers
    ]


def draw(posts: list[dict[str, Any]], rule: Sample, seed: str) -> list[dict[str, Any]]:
    """The drawn posts as {position, post_id, tier, how}, by position."""
    rng = random.Random(f"{METHOD}:{seed}")
    pool = eligible(posts, rule.tiers)
    by_tier: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in pool:
        by_tier[p["relevance"]["tier"]].append(p)
    picked: dict[int, str] = {}
    for tier in rule.tiers:
        group = by_tier.get(tier, [])
        for p in rng.sample(group, min(rule.min_per_tier, len(group))):
            picked[p["position"]] = "floor"
    rest = [p for p in pool if p["position"] not in picked]
    for p in rng.sample(rest, min(rule.size - len(picked), len(rest))):
        picked[p["position"]] = "rest"
    by_pos = {p["position"]: p for p in pool}
    return [
        {
            "position": n,
            "post_id": by_pos[n]["post_id"],
            "tier": by_pos[n]["relevance"]["tier"],
            "how": picked[n],
        }
        for n in sorted(picked)
    ]


def sample_path(root: Path, session: dict[str, Any]) -> Path:
    return session_path(root, session, SUFFIX)


def ensure(root: Path, session: dict[str, Any], rule: Sample) -> dict[str, Any]:
    """The session's sample: read when drawn before, else drawn now and written.

    Written with exclusive create, so a draw is never replaced, even when the
    rule in the contract changes later; the file records the rule it used."""
    p = sample_path(root, session)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    pool = eligible(session["posts"], rule.tiers)
    rec = {
        "session_id": session["session_id"],
        "platform": session["platform"],
        "method": METHOD,
        "drawn_at": datetime.now().astimezone().isoformat(),
        "rule": {"size": rule.size, "min_per_tier": rule.min_per_tier, "tiers": list(rule.tiers)},
        "population": dict(Counter(q["relevance"]["tier"] for q in pool)),
        "drawn": draw(session["posts"], rule, session["session_id"]),
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    return rec


def samples(root: Path, platform: str) -> list[dict[str, Any]]:
    """Every sample drawn for the platform, oldest session first."""
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((root / "sessions").glob(f"*/{platform}-*{SUFFIX}"))
    ]


def measure(recs: list[dict[str, Any]], judged: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Per tier, over every sample: posts in the tier, drawn, judged, useful.

    `judged` is verdicts.load's latest verdict per post id. A post drawn in two
    sessions' samples counts in each: each draw is its own chance event."""
    rows: dict[str, Counter] = defaultdict(Counter)
    for rec in recs:
        for tier, n in rec["population"].items():
            rows[tier]["in_tier"] += n
        for d in rec["drawn"]:
            r = rows[d["tier"]]
            r["drawn"] += 1
            v = (judged.get(d["post_id"]) or {}).get("verdict")
            if v is not None:
                r["judged"] += 1
                r["useful"] += v == "useful"
    order = {t: i for i, t in enumerate(("1", "2", "3", "0", "maker", "filtered"))}
    return {
        "sessions": len(recs),
        "by_tier": {
            t: {k: rows[t][k] for k in ("in_tier", "drawn", "judged", "useful")}
            for t in sorted(rows, key=lambda t: order.get(t, 99))
        },
    }


def report_lines(m: dict[str, Any]) -> list[str]:
    if not m["sessions"]:
        return ["random sample: none drawn yet (the review page draws one per session)"]
    lines = [f"random sample, {m['sessions']} session(s), by the tier each post was drawn from:"]
    for t, c in m["by_tier"].items():
        lines.append(
            f"  tier {t:8} {c['useful']} useful of {c['judged']} judged; "
            f"{c['drawn']} drawn of {c['in_tier']} posts in the tier"
        )
    lines.append(
        "  each row is its own figure; rare tiers are drawn more often on purpose, so the "
        "rows do not add up to a rate for the whole feed."
    )
    return lines
