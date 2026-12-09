"""THREAD RADAR, X: the high-reach search, separate from the complaint search.

Added 2026-11-26. The complaint search (x_keywords.yaml, x_flow.run_x) finds
people who have a problem; this one finds big discussions on Kite Pulse's
subjects, where the openings are in the replies. Config: x_reach.yaml. Not
wired into run.py yet: try it with try_reach.py.

    search    discussion phrases + min_faves/min_replies, Top, 30 days
    prefilter the same as the complaint search (prefilter.py)
    step 1    EVERY post left, from the post alone: is it about a Kite Pulse
              feature or problem? (x_flow's step 1, unchanged)
    comments  the first `comments_per_post`, only when step 1 names a feature
              or a problem, or step 1 gave no valid answer (unknown is not "no")
    step 2    post + comments (x_flow's step 2, unchanged)
    fit       the BETTER of step 1's and step 2's (best_fit). Step 2 asks
              whether readers raise a problem, so on a thread about a feature
              where nobody complains it scores low; it may add to step 1's
              fit, never take it away. Changed 2026-11-27: before, reach ran
              step 2 alone and missed threads about a feature that raise no
              problem, which are what reach is for.

An LLM may propose, it may never decide (CLAUDE.md rule 2): as in x_flow,
code checks every answer and sets the fit from the score.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import engine
import x_flow
import yaml
from engine import ConfigError, _need

REACH_FILE = engine.CONFIG_DIR / "x_reach.yaml"
KEYS = ("phrases", "context_words", "min_faves", "min_replies", "comments_per_post")


@dataclass(frozen=True)
class ReachConfig:
    phrases: tuple[str, ...]
    context_words: tuple[str, ...]
    min_faves: int
    min_replies: int
    comments_per_post: int


def load(path: Path = REACH_FILE) -> ReachConfig:
    """x_reach.yaml. Every key is required; nothing has a default."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for k in KEYS:
        _need(raw, k, "x_reach.yaml")
    phrases = tuple(str(p) for p in raw["phrases"] or ())
    if not phrases:
        raise ConfigError("x_reach.yaml: phrases is empty")
    nums = {k: int(raw[k]) for k in ("min_faves", "min_replies", "comments_per_post")}
    if any(v < 0 for v in nums.values()) or nums["comments_per_post"] < 1:
        raise ConfigError("x_reach.yaml: min_faves and min_replies must be >= 0, "
                          "comments_per_post >= 1")
    return ReachConfig(phrases, tuple(str(w) for w in raw["context_words"] or ()), **nums)


RUN_KEYS = ("max_x_calls", "model_budget_usd", "second_page")


def load_run(path: Path = REACH_FILE) -> dict[str, Any]:
    """x_reach.yaml's `run` block. Every key is required; nothing has a default.
    A `second_page` phrase must be one of `phrases`, character for character,
    so a typo fails here instead of quietly getting no second page."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    _need(raw, "run", "x_reach.yaml")
    run = raw["run"] or {}
    for k in RUN_KEYS:
        _need(run, k, "x_reach.yaml run")
    out = {"max_x_calls": int(run["max_x_calls"]),
           "model_budget_usd": float(run["model_budget_usd"]),
           "second_page": tuple(str(p) for p in run["second_page"] or ())}
    if out["max_x_calls"] < 1 or out["model_budget_usd"] <= 0:
        raise ConfigError("x_reach.yaml run: max_x_calls >= 1 and model_budget_usd > 0")
    phrases = {str(p) for p in raw.get("phrases") or ()}
    unknown = [p for p in out["second_page"] if p not in phrases]
    if unknown:
        raise ConfigError(f"x_reach.yaml run.second_page: not in phrases: {unknown}")
    return out


FIT_RANK = {"high": 0, "medium": 1, "low": 2}


def best_fit(*fits: str | None) -> str | None:
    """The better of the fits given; None when none was set."""
    known = [f for f in fits if f in FIT_RANK]
    return min(known, key=FIT_RANK.__getitem__) if known else None


def wants_conversation(first: dict[str, Any] | None) -> bool:
    """Read comments + step 2 when step 1 names a feature or a problem, or
    when step 1 gave no valid answer: an unknown is not a "no" (rule 6)."""
    if not first or first.get("state") != "valid":
        return True
    a = first.get("arguments") or {}
    return a.get("feature_area") != "none" or a.get("problem") != "none"


def judge(run: Any, xc: Any, t: Any, comments: int) -> str | None:
    """Step 1, then comments + step 2 when wanted. Sets t.model to
    {"fit", "fit_from", "post_check", "conversation_check", "note"} and
    returns the fit (None when nothing valid came back)."""
    first = run.ask(t, "post")
    if first is None:
        t.model = {"fit": None, "note": f"model stopped: {run.model['stopped_because']}"}
        return None
    fit1 = (x_flow.fit_for(xc, first["arguments"]["score"])
            if first["state"] == "valid" else None)
    out: dict[str, Any] = {"post_check": first, "conversation_check": None}
    fit2, note = None, None
    if not wants_conversation(first):
        note = "step 1: no feature, no problem; comments not read"
    elif t.comments == 0:
        note = "X reports 0 comments; judged from the post"
    else:
        run.read_replies(t, comments)
        conv = run.ask(t, "conversation")
        if conv is None:
            note = f"model stopped before step 2: {run.model['stopped_because']}"
        else:
            out["conversation_check"] = conv
            if conv["state"] == "valid":
                fit2 = x_flow.fit_for(xc, conv["arguments"]["score"])
            else:
                note = "step 2 answer failed; judged from the post"
    fit = best_fit(fit1, fit2)
    out["fit"] = fit
    out["fit_from"] = ("step 1" if fit and fit == fit1 and fit != fit2 else
                       "step 2" if fit and fit == fit2 and fit != fit1 else
                       "both" if fit else None)
    out["note"] = note
    t.model = out
    return fit


def query(rc: ReachConfig, phrases: tuple[str, ...] | list[str], suffix: str, since: str) -> str:
    """(p1 OR p2 ...) [(context ...)] min_faves:N min_replies:N <suffix> since:<date>"""
    q = "(" + " OR ".join(phrases) + ")"
    if rc.context_words:
        q += " (" + " OR ".join(rc.context_words) + ")"
    return f"{q} min_faves:{rc.min_faves} min_replies:{rc.min_replies} {suffix} since:{since}"


def engagement(payload: dict[str, Any]) -> dict[str, dict[str, int | None]]:
    """Likes, replies, reposts, bookmarks, views and the author's followers for
    every tweet in a search response, by thread id ("x:<id>"). A count X did
    not send is None, never 0 (rule 6)."""
    found: list[dict[str, Any]] = []
    engine._tweets_in(payload.get("result"), found)
    out: dict[str, dict[str, int | None]] = {}
    for r in found:
        if r.get("__typename") == "TweetWithVisibilityResults" and "tweet" in r:
            r = r["tweet"]
        leg = r.get("legacy") or {}
        user = ((r.get("core") or {}).get("user_results") or {}).get("result") or {}
        views = (r.get("views") or {}).get("count")
        tid = r.get("rest_id") or leg.get("id_str")
        if not tid:
            continue
        out[f"x:{tid}"] = {
            "likes": leg.get("favorite_count"), "replies": leg.get("reply_count"),
            "reposts": leg.get("retweet_count"), "bookmarks": leg.get("bookmark_count"),
            "views": int(views) if views is not None and str(views).isdigit() else None,
            "followers": (user.get("legacy") or {}).get("followers_count")}
    return out
