"""A random sample of each session's posts, for a person to judge.

Judging every post stops being possible once sessions run unattended (anooj,
2026-12-09: 40 a session can be judged, 200 over three sessions cannot). The
verdicts exist to measure the selection - how often is a SELECTED post useful,
how often is a SKIPPED one useful anyway - and a measure needs posts chosen by
chance, not by the status it checks. So each session draws
`review.sample.size` of its organic posts (with text), each with equal chance.

Each status's drawn posts are then an equal-chance draw of that status, so
"useful in n of m judged, out of N with the status" is an honest figure for
it, whatever the status is when the measure runs: a Round 3 reply that comes
after the draw changes the status, not the chance a post had of being drawn.
The review page's sample table does not show the status, so it cannot steer
a verdict.

The draw is seeded by the session id and written ONCE, beside the session, as
`<session>.sample.json`. Samples drawn before 2026-12-11 (method
browser_feeds.sample/1) were drawn per Industry AI tier, with rare tiers
over-drawn on purpose: they are not an equal-chance draw of a status, so the
measure leaves them out and says how many it left out.

THE WEEKLY QUOTA (2026-12-15, anooj): what To do asks a person to judge. 15 a
session asked more than a person could judge, so To do takes, per platform and
ISO week, the `review.quota` lowest-ranked SELECTED and SKIPPED posts, the rank a
fixed hash of the post (`quota_members`). That is bottom-k sampling: at any time
the members are an equal-chance draw of the week's posts of that status so far,
and once the week is over they are an equal-chance draw of all of them. Nothing
is written. ONE DEFINITION (#764 review): the lane's copy to the board
(scripts/sync_lane_admin.py feed_quota) marks each post `in_quota` with
`quota_members`, and the board's To do (judge/lane_admin_copy.py) reads that
mark; the measure here (`quota_measure`) uses the same function on the same
records. The board never computes the set itself (judge/ never imports collect/).

THE MEASURE IS PER WEEK (#764 review, point 1). Each week's quota is the same
size whatever the week's volume, so adding weeks together weights every week
equally, not every post. `quota_measure` keeps each week's counts beside the
week's posts with the status, and the pooled line says it is unweighted.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from collect.browser_feeds.config import Quota, Sample
from collect.browser_feeds.state import session_path

METHOD = "browser_feeds.sample/2"
SUFFIX = ".sample.json"
#: What a drawn post is counted under when selection has not labelled it.
UNLABELLED = "not selected yet"


def eligible(posts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Posts a sample may draw: organic (not an ad), with text that was read."""
    return [
        p
        for p in posts
        if p.get("post_id") and p.get("promoted") is not True and p.get("text") is not None
    ]


def draw(posts: list[dict[str, Any]], rule: Sample, seed: str) -> list[dict[str, Any]]:
    """The drawn posts as {position, post_id}, by position."""
    rng = random.Random(f"{METHOD}:{seed}")
    pool = eligible(posts)
    picked = rng.sample(pool, min(rule.size, len(pool)))
    return [
        {"position": p["position"], "post_id": p["post_id"]}
        for p in sorted(picked, key=lambda p: p["position"])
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
    rec = {
        "session_id": session["session_id"],
        "platform": session["platform"],
        "method": METHOD,
        "drawn_at": datetime.now().astimezone().isoformat(),
        "rule": {"size": rule.size},
        "pool": len(eligible(session["posts"])),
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


def statuses_of(recs: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """(session id, post id) -> SELECTED / SKIPPED, from the session records now,
    for the posts a sample could draw."""
    out = {}
    for rec in recs:
        for p in eligible(rec.get("posts", [])):
            s = (p.get("selection") or {}).get("status")
            if s:
                out[(rec["session_id"], p["post_id"])] = s
    return out


def measure(
    smps: list[dict[str, Any]],
    judged: dict[str, dict[str, Any]],
    recs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Per status, over every equal-chance sample: posts with the status in the
    sampled sessions, drawn, judged, useful. The status is the one on the
    session record now. `judged` is verdicts.load's latest verdict per post id."""
    statuses = statuses_of(recs)
    fair = [s for s in smps if s.get("method") == METHOD]
    rows: dict[str, Counter] = defaultdict(Counter)
    for s in fair:
        sid = s["session_id"]
        for (rid, _), st in statuses.items():
            if rid == sid:
                rows[st]["with_status"] += 1
        for d in s["drawn"]:
            r = rows[statuses.get((sid, d["post_id"]), UNLABELLED)]
            r["drawn"] += 1
            v = (judged.get(d["post_id"]) or {}).get("verdict")
            if v is not None:
                r["judged"] += 1
                r["useful"] += v == "useful"
    order = {"SELECTED": 0, "SKIPPED": 1, UNLABELLED: 2}
    return {
        "sessions": len(fair),
        "left_out_by_tier": len(smps) - len(fair),
        "by_status": {
            st: {k: rows[st][k] for k in ("with_status", "drawn", "judged", "useful")}
            for st in sorted(rows, key=lambda t: order.get(t, 9))
        },
    }


def report_lines(m: dict[str, Any]) -> list[str]:
    left = m["left_out_by_tier"]
    note = (
        f"  {left} earlier sample(s) drawn per tier are left out: not an equal-chance draw "
        "of a status."
        if left
        else None
    )
    if not m["sessions"]:
        lines = ["random sample: no equal-chance sample drawn yet (the review page draws one)"]
        return lines + ([note] if note else [])
    lines = [f"random sample, {m['sessions']} session(s), by each drawn post's status now:"]
    for st, c in m["by_status"].items():
        lines.append(
            f"  {st:16} {c['useful']} useful of {c['judged']} judged; "
            f"{c['drawn']} drawn of {c['with_status']} posts with the status"
        )
    return lines + ([note] if note else [])


# ── the weekly quota (To do) ─────────────────────────────────────────────

QUOTA_METHOD = "browser_feeds.quota/1"
QUOTA_STATUSES = {"SELECTED": "selected", "SKIPPED": "skipped"}


def quota_week(started_at: Any) -> str | None:
    """The ISO week of a session's start, in UTC, as '2026-W51'; None when the
    start is missing or unreadable (such a post is in no week, so in no quota)."""
    if not isinstance(started_at, str) or not started_at.strip():
        return None
    try:
        t = datetime.fromisoformat(started_at)
    except ValueError:
        return None
    if t.tzinfo is None:
        return None  # a start with no zone cannot be placed in a UTC week
    y, w, _ = t.astimezone(UTC).isocalendar()
    return f"{y}-W{w:02d}"


def quota_rank(platform: str, session_id: str, post_id: Any) -> int:
    """A post's fixed random rank: the same on every machine and every read."""
    h = hashlib.sha256(f"{QUOTA_METHOD}|{platform}|{session_id}|{post_id}".encode())
    return int.from_bytes(h.digest()[:8], "big")


def quota_rows(recs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Session records -> the flat rows quota_members reads (session_id,
    started_at, post_id, promoted, status), with whether the session's words
    were cleared (`text_cleared`), which the measure counts and the draw ignores."""
    return [
        {
            "session_id": r.get("session_id"),
            "started_at": r.get("started_at"),
            "post_id": p.get("post_id"),
            "promoted": p.get("promoted"),
            "status": (p.get("selection") or {}).get("status"),
            "text_cleared": bool(r.get("text_cleared_at")),
        }
        for r in recs
        for p in r.get("posts", [])
    ]


def quota_members(
    platform: str, rows: Iterable[dict[str, Any]], rule: Quota
) -> set[tuple[str, str]]:
    """(session id, post id) of the posts in the quota: per ISO week and status,
    the `rule` count of organic posts with the lowest quota_rank. Text is not
    asked for, so clearing a post's words after the retention never changes
    which posts were in a week's quota."""
    pools: dict[tuple[str, str], list[tuple[int, str, str]]] = defaultdict(list)
    for x in rows:
        st, sid, pid = x.get("status"), x.get("session_id"), x.get("post_id")
        week = quota_week(x.get("started_at"))
        if st not in QUOTA_STATUSES or not sid or not pid or x.get("promoted") is True or not week:
            continue
        pools[(week, st)].append((quota_rank(platform, sid, pid), sid, str(pid)))
    out: set[tuple[str, str]] = set()
    for (_, st), pool in pools.items():
        n = getattr(rule, QUOTA_STATUSES[st])
        out.update((sid, pid) for _, sid, pid in sorted(pool)[:n])
    return out


#: What quota_measure counts, per week and status. A post is in exactly one of
#: in_quota / outside; judged, useful and cleared are among in_quota, and
#: judged_outside among outside.
QUOTA_COUNTS = ("with_status", "in_quota", "judged", "useful", "cleared", "judged_outside")


def quota_measure(platform: str, recs: list[dict[str, Any]], judged: dict[str, dict[str, Any]],
                  rule: Quota) -> dict[str, Any]:
    """Per ISO week and status: posts with the status, in the quota, judged and
    useful among those, `cleared` (in the quota, words cleared before anyone
    judged it: a short week, not a smaller draw) and `judged_outside` (judged,
    but not in the quota now: judged on its platform's Select stage, or pushed
    out by a later post with a lower rank). judged_outside is counted and kept
    out of the rate: posts that were EVER in a bottom-k set are not an
    equal-chance draw. The status is the one on the session record now, as
    `measure` reads it. `judged` is verdicts.load's latest verdict per post id.

    `pooled` adds the weeks together and is UNWEIGHTED: every week's quota is the
    same size, so a quiet week counts as much as a busy one (#764 review)."""
    rows = quota_rows(recs)
    members = quota_members(platform, rows, rule)
    weeks: dict[str, dict[str, Counter]] = defaultdict(
        lambda: {st: Counter() for st in QUOTA_STATUSES})
    for x in rows:
        st = x["status"]
        if st not in QUOTA_STATUSES or x.get("promoted") is True or not x.get("post_id"):
            continue
        week = quota_week(x.get("started_at"))
        if not week:
            continue
        c = weeks[week][st]
        c["with_status"] += 1
        v = (judged.get(x["post_id"]) or {}).get("verdict")
        if (x["session_id"], str(x["post_id"])) in members:
            c["in_quota"] += 1
            if v is not None:
                c["judged"] += 1
                c["useful"] += v == "useful"
            elif x.get("text_cleared"):
                c["cleared"] += 1
        elif v is not None:
            c["judged_outside"] += 1
    by_week = {w: {st: {k: weeks[w][st][k] for k in QUOTA_COUNTS} for st in QUOTA_STATUSES}
               for w in sorted(weeks)}
    pooled = {st: {k: sum(by_week[w][st][k] for w in by_week) for k in QUOTA_COUNTS}
              for st in QUOTA_STATUSES}
    return {"weeks": len(by_week), "rule": {"selected": rule.selected, "skipped": rule.skipped},
            "by_week": by_week, "pooled": pooled}


def _quota_line(label: str, c: dict[str, int]) -> str:
    extra = "".join(
        f"; {c[k]} {words}" for k, words in (
            ("cleared", "in the quota whose words were cleared before anyone judged them"),
            ("judged_outside", "judged outside the quota, set aside")) if c[k])
    return (f"  {label:22} {c['useful']} useful of {c['judged']} judged; "
            f"{c['in_quota']} in the quota of {c['with_status']} posts with the status{extra}")


def quota_lines(m: dict[str, Any]) -> list[str]:
    r = m["rule"]
    if not m["weeks"]:
        return ["weekly quota: no labelled post in any week yet"]
    lines = [f"weekly quota ({r['selected']} SELECTED and {r['skipped']} SKIPPED a week), "
             f"{m['weeks']} week(s), by each post's status now.",
             "  all weeks together, UNWEIGHTED (each week's quota counts the same, "
             "whatever the week's size):"]
    lines += [_quota_line(st, m["pooled"][st]) for st in QUOTA_STATUSES]
    lines.append("  each week:")
    for w, by in m["by_week"].items():
        lines += [_quota_line(f"{w} {st}", by[st])
                  for st in QUOTA_STATUSES if by[st]["with_status"]]
    return lines
