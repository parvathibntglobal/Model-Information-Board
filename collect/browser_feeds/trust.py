"""Account trust: how often an account's posts are useful, and what that suggests.

Adopted from the channel trust job in the team's YouTube collector (read
2026-12-10):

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

"Selected" is read three ways and never mixed: a person's verdict (`useful`),
Jev's shadow answer (useful >= `jev_useful_at`, status ok), and the feed's own
selection (SELECTED / SKIPPED, selection.py). Theirs is their model's
select/skip, so `selection` is the like-for-like reading (added 2026-12-16;
until then only verdicts and Jev were read, and both are sparse) and the
verdicts are the ground truth. A post selection did not ask the model about is
no evidence for it: one a trusted account got through on (SELECTED without the
model, so it would rate the account by the list that trusts it) and one the
code-only fallback decided while a reply waited. Nothing is stored: tags are
recomputed from every kept session each time, so they cannot drift from the
evidence. Nothing is followed or unfollowed here; a person does that by hand.

Two things beside the rule, for accounts the rule cannot speak about yet
(anooj, 2026-12-16: account suggestions come from the feed, not from keyword
searches on the APIs). Both are marks on a row, never a tag, and drop nothing:

    worth_a_look  not followed, and at least `suggest_at_selected` of its posts
                  were SELECTED. A count, not a rate: under `min_evaluated`
                  a rate says little. The row shows selected of judged beside it.
    quoted_by     the followed accounts whose posts quoted this account's post
                  (X's quoted posts; None-safe: a platform with no quoted
                  posts lists nobody).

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

METHOD = "browser_feeds.trust/2"
SOURCES = ("verdicts", "jev", "selection")

#: `selection.answered_by` values that are not the model's answer about the
#: post: a trusted account's pass, and the code-only fallback (which is written
#: "fallback" or "fallback:<why>"). selection.py writes both.
_NOT_THE_MODEL = ("trusted", "fallback")


@dataclass
class Evidence:
    account: str
    followed: bool
    seen: int = 0
    # One entry per organic post: (the person's verdict, Jev's reading, the
    # feed's selection), each True / False, or None where that source said
    # nothing about the post.
    posts: list[tuple[bool | None, bool | None, bool | None]] = field(default_factory=list)
    # The followed accounts whose posts quoted a post of this account.
    quoted_by: set[str] = field(default_factory=set)

    @property
    def rows(self) -> dict[str, list[bool]]:
        return {s: [p[i] for p in self.posts if p[i] is not None] for i, s in enumerate(SOURCES)}


def _jev_useful(post: dict[str, Any], at: float) -> bool | None:
    a = post.get("jev") or {}
    if a.get("status") != "ok":
        return None
    return a["useful"] >= at


def _selected(post: dict[str, Any]) -> bool | None:
    """What the model's selection said of a post: True SELECTED, False SKIPPED,
    None when there is no selection, when its status is neither word, or when
    the model was not what answered (`_NOT_THE_MODEL`). A selection with no
    `answered_by` is not read as the model's (rule 6)."""
    s = post.get("selection") or {}
    by = s.get("answered_by")
    if not isinstance(by, str) or by.split(":", 1)[0] in _NOT_THE_MODEL:
        return None
    return {"SELECTED": True, "SKIPPED": False}.get(s.get("status"))


def _quoted_account(platform: str, post: dict[str, Any]) -> str | None:
    """The account behind the post this post quotes, folded as `account_of`
    folds it, or None when it quotes nothing or the page gave no author."""
    q = post.get("quoted_post")
    if not isinstance(q, dict):
        return None
    return account_of(platform, {"author": q.get("author")})


def gather(platform, recs, judged, follows, cfg: Trust) -> dict[str, Evidence]:
    """Each account's organic posts and what each source said about them, and
    which followed accounts quoted it."""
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
                    _selected(p),
                )
            )
            quoted = _quoted_account(platform, p)
            if quoted is not None and quoted != acct and acct in follows:
                out.setdefault(quoted, Evidence(quoted, quoted in follows)).quoted_by.add(acct)
    return out


def worth_a_look(rows: list[bool], followed: bool, cfg: Trust) -> bool:
    """Not followed, with at least `suggest_at_selected` SELECTED posts. A mark
    for a person, below the rule's bar; it follows nobody and ranks nothing.

    NOT WHEN THE RULE'S OWN NUMBERS ALREADY SAY IT IS MOSTLY SKIPPED (#781
    review, point 1): with at least `min_evaluated` posts judged and a rate
    under `demote_below`, 3 selected of 60 is not a suggestion. No new
    threshold: these are the two numbers that demote a followed account."""
    if followed or sum(rows) < cfg.suggest_at_selected:
        return False
    return not (len(rows) >= cfg.min_evaluated and sum(rows) / len(rows) < cfg.demote_below)


#: The platforms whose parser records the post a post quotes (`quoted_post`,
#: parse.py): X only. Anywhere else an empty `quoted_by` means "not recorded",
#: never "nobody quoted it" (rule 6); tests/test_browser_feeds.py checks this
#: against the parser's own Post field, so a second platform cannot be added
#: there and forgotten here.
QUOTES_RECORDED = ("x",)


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
    """Rows for every account with any evidence or a followed account's quote,
    most evidence first."""
    c = cfg if min_evaluated is None else dataclasses.replace(cfg, min_evaluated=min_evaluated)
    rows = []
    for ev in evidence.values():
        if not any(ev.rows.values()) and not ev.quoted_by:
            continue
        rows.append(
            {
                "account": ev.account,
                "followed": ev.followed,
                "seen": ev.seen,
                **{s: (sum(ev.rows[s]), len(ev.rows[s])) for s in SOURCES},
                **{f"tag_{s}": tag(ev.rows[s], ev.followed, c) for s in SOURCES},
                "worth_a_look": worth_a_look(ev.rows["selection"], ev.followed, c),
                "quoted_by": sorted(ev.quoted_by),
            }
        )
    rows.sort(key=lambda r: (-r["verdicts"][1], -r["jev"][1], -r["selection"][1], r["account"]))
    return rows, c


def empty_row(account: str, followed: bool) -> dict[str, Any]:
    """A row for an account with no evidence at all (a followed account the feed
    never showed, an account only a search found), in `table`'s shape."""
    return {"account": account, "followed": followed, "seen": 0,
            **{s: (0, 0) for s in SOURCES}, **{f"tag_{s}": "too_few" for s in SOURCES},
            "worth_a_look": False, "quoted_by": []}


def table_lines(rows, cfg: Trust, limit: int = 30) -> list[str]:
    lines = [
        f"account trust (promote > {cfg.promote_above:g}, demote < {cfg.demote_below:g}, "
        f"at least {cfg.min_evaluated} posts per source; counts are useful of evidenced):",
        # "in seed", not "followed": an account followed by hand and not yet added
        # to the seed list reads as no here, and is then a follow suggestion.
        f"  {'account':<28} {'in seed':<8} {'seen':>4}  {'verdicts':>8}  {'jev':>7}  "
        f"{'selected':>9}  tag by verdicts / by jev / by selection",
    ]
    for r in rows[:limit]:
        v, j, s = r["verdicts"], r["jev"], r["selection"]
        marks = (["worth a look"] if r["worth_a_look"] else []) + (
            [f"quoted by {', '.join(r['quoted_by'])}"] if r["quoted_by"] else [])
        lines.append(
            f"  {r['account'][:28]:<28} {'yes' if r['followed'] else 'no':<8} {r['seen']:>4}  "
            f"{v[0]:>3} of {v[1]:<3} {j[0]:>2} of {j[1]:<3} {s[0]:>3} of {s[1]:<3}  "
            f"{r['tag_verdicts']} / {r['tag_jev']} / {r['tag_selection']}"
            + (f"  [{'; '.join(marks)}]" if marks else "")
        )
    if len(rows) > limit:
        lines.append(f"  ... {len(rows) - limit} more accounts with evidence")
    looks = sum(1 for r in rows if r["worth_a_look"])
    lines.append(
        f"  worth a look (not followed, at least {cfg.suggest_at_selected} posts SELECTED): "
        f"{looks} of {sum(1 for r in rows if not r['followed'])} accounts not followed"
    )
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
        for i, post in enumerate(ev.posts):
            useful = post[0]  # the person's verdict: SOURCES[0]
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
