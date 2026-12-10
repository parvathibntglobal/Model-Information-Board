"""Account trust: how often an account's posts are useful, and what that suggests.

Adopted from the team's channel trust job (ytvideocollection,
src/jobs/channel_trust_review_cron.py, read 2026-12-10):

    promote   a channel NOT already trusted, with at least `min_evaluated` videos
              evaluated and a selection rate ABOVE `promote_above` (0.70),
              becomes "reliable"
    demote    a trusted or reliable channel with at least `min_evaluated`
              evaluated and a rate BELOW `demote_below` (0.30) becomes "mixed"
              and goes to a person's review queue
    otherwise unchanged; a low-rate channel nobody trusted is left alone

Here the followed accounts (the seed list; for Reddit, the joined
communities) stand where their trusted channels stand, so:

    promote   not followed, rate above promote_above  -> a person may follow it
    demote    followed, rate below demote_below       -> a person may unfollow it
    too_few   under min_evaluated posts with evidence
    steady    everything else

"Selected" is read two ways and never mixed: a person's verdict (`useful`), and
Jev's shadow answer (useful >= `jev_useful_at`, status ok). Theirs is their
model's select/skip, so Jev is the like-for-like reading and the verdicts are
the ground truth. Nothing is stored: tags are recomputed from every kept
session each time, so they cannot drift from the evidence. Nothing is followed
or unfollowed here; a person does that by hand.

Where ours differs: their "rolling last 20" has no per-channel limit in its
query, so it rates every evaluated video; ours does the same, on purpose,
and says so. Their demote also queues for review; ours is a suggestion, which
is a person's review already.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from collect.browser_feeds.config import Trust
from collect.browser_feeds.review import account_of

METHOD = "browser_feeds.trust/1"
SOURCES = ("verdicts", "jev")


@dataclass
class Evidence:
    account: str
    followed: bool
    seen: int = 0
    # One entry per organic post: (the person's verdict, Jev's reading), each
    # True / False, or None where that source said nothing about the post.
    posts: list[tuple[bool | None, bool | None]] = field(default_factory=list)

    @property
    def rows(self) -> dict[str, list[bool]]:
        return {s: [p[i] for p in self.posts if p[i] is not None] for i, s in enumerate(SOURCES)}


def _jev_useful(post: dict[str, Any], at: float) -> bool | None:
    a = post.get("jev") or {}
    if a.get("status") != "ok":
        return None
    return a["useful"] >= at


def gather(platform, recs, judged, follows, cfg: Trust) -> dict[str, Evidence]:
    """Each account's organic posts and what each source said about them."""
    out: dict[str, Evidence] = {}
    for rec in recs:
        for p in rec.get("posts", []):
            if p.get("promoted"):
                continue
            acct = account_of(platform, p)
            if acct is None:
                continue
            ev = out.setdefault(acct, Evidence(acct, acct in follows))
            ev.seen += 1
            v = (judged.get(p["post_id"]) or {}).get("verdict")
            ev.posts.append(
                (
                    v == "useful" if v in ("useful", "not_useful") else None,
                    _jev_useful(p, cfg.jev_useful_at),
                )
            )
    return out


def tag(rows: list[bool], followed: bool, cfg: Trust) -> str:
    if len(rows) < cfg.min_evaluated:
        return "too_few"
    rate = sum(rows) / len(rows)
    if not followed and rate > cfg.promote_above:
        return "promote"
    if followed and rate < cfg.demote_below:
        return "demote"
    return "steady"


def table(evidence: dict[str, Evidence], cfg: Trust, min_evaluated: int | None = None):
    """Rows for every account with any evidence, most evidence first."""
    c = cfg if min_evaluated is None else dataclasses.replace(cfg, min_evaluated=min_evaluated)
    rows = []
    for ev in evidence.values():
        if not any(ev.rows.values()):
            continue
        rows.append(
            {
                "account": ev.account,
                "followed": ev.followed,
                "seen": ev.seen,
                **{s: (sum(ev.rows[s]), len(ev.rows[s])) for s in SOURCES},
                **{f"tag_{s}": tag(ev.rows[s], ev.followed, c) for s in SOURCES},
            }
        )
    rows.sort(key=lambda r: (-r["verdicts"][1], -r["jev"][1], r["account"]))
    return rows, c


def table_lines(rows, cfg: Trust, limit: int = 30) -> list[str]:
    lines = [
        f"account trust (promote > {cfg.promote_above:g}, demote < {cfg.demote_below:g}, "
        f"at least {cfg.min_evaluated} posts per source; counts are useful of evidenced):",
        # "in seed", not "followed": an account followed by hand and not yet added
        # to the seed list reads as no here, and is then a follow suggestion.
        f"  {'account':<28} {'in seed':<8} {'seen':>4}  {'verdicts':>8}  {'jev':>7}  "
        "tag by verdicts / by jev",
    ]
    for r in rows[:limit]:
        v, j = r["verdicts"], r["jev"]
        lines.append(
            f"  {r['account'][:28]:<28} {'yes' if r['followed'] else 'no':<8} {r['seen']:>4}  "
            f"{v[0]:>3} of {v[1]:<3} {j[0]:>2} of {j[1]:<3} {r['tag_verdicts']} / {r['tag_jev']}"
        )
    if len(rows) > limit:
        lines.append(f"  ... {len(rows) - limit} more accounts with evidence")
    for s in SOURCES:
        n = sum(1 for r in rows if r[s][1] >= cfg.min_evaluated)
        tags = defaultdict(int)
        for r in rows:
            tags[r[f"tag_{s}"]] += 1
        lines.append(
            f"  by {s}: {n} of {len(rows)} accounts reach {cfg.min_evaluated}; "
            + ", ".join(f"{k} {tags[k]}" for k in ("promote", "demote", "steady", "too_few"))
        )
    return lines


def prior_scores(evidence: dict[str, Evidence], cfg: Trust) -> dict[str, dict[str, list]]:
    """Does an account's record predict a post's verdict? Leave-one-out.

    For each judged post: the account's rate on its OTHER posts, read by each
    source, bucketed (no other evidence / above promote_above / below
    demote_below / between), beside the post's own verdict. The post's own
    verdict never rates its account, and neither does its own Jev answer, so
    this tests the record, not the post."""
    out: dict[str, dict[str, list]] = {s: {} for s in SOURCES}
    for ev in evidence.values():
        for i, (useful, _) in enumerate(ev.posts):
            if useful is None:
                continue
            rest = ev.posts[:i] + ev.posts[i + 1 :]
            for k, s in enumerate(SOURCES):
                others = [p[k] for p in rest if p[k] is not None]
                if not others:
                    bucket = "no other evidence"
                else:
                    rate = sum(others) / len(others)
                    bucket = (
                        f"above {cfg.promote_above:g}"
                        if rate > cfg.promote_above
                        else f"below {cfg.demote_below:g}"
                        if rate < cfg.demote_below
                        else "between"
                    )
                out[s].setdefault(bucket, []).append(useful)
    return out


def prior_lines(groups: dict[str, dict[str, list]]) -> list[str]:
    lines = ["an account's record on its OTHER posts against this post's verdict:"]
    for s, by in groups.items():
        lines.append(f"  record read by {s}:")
        for k in sorted(by):
            lines.append(f"    {k:<18} {sum(by[k])} useful of {len(by[k])}")
    return lines
