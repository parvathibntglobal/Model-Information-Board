"""THREAD RADAR, Hacker News, phase 2 (2026-12-09): the model ORDERS the
candidate comments hn.collect found. Settings: hn.yaml `model:`.

    step 1   one call per judged comment: story title + the comment it
             replies to + the comment. Same tool fields and the same code
             checks as X's step 1 (x_flow.post_tool / check_post); evidence
             must be an exact part of the COMMENT.
    step 2   one more call only when step 1 asks for the replies
             (needs_comments) and the comment has direct replies: the same,
             plus its first `replies_shown` direct replies. No fetch: the
             replies come from the tree hn.collect already read.
    fit      code sets it from the score (x_flow.fit_for); the better of the
             two steps (reach.best_fit), as on X.
    order    stories by their best comment's fit, then score; comments the
             same way inside a story. Nothing is dropped: a comment not judged
             says why.

Limits: `max_judged_per_story` (the first N in the story's own order),
`max_judged_per_run`, `model_budget_usd`; a call with no reported cost stops
the step (an unpriced call is not free).

An LLM may propose, it may never decide (CLAUDE.md rule 2): the answer only
orders the page. An answer that fails a check is stored as invalid, never
corrected, and gives no fit.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from pathlib import Path
from typing import Any

import engine
import hn
import x_flow
import yaml
from engine import Config, ConfigError, _need
from reach import FIT_RANK, best_fit

PROMPTS = engine.HERE / "prompts"
INT_KEYS = ("max_judged_per_story", "max_judged_per_run", "comment_max_chars",
            "parent_max_chars", "replies_shown", "reply_max_chars", "picked_min_score",
            "medium_min_score", "busy_thread_comments", "evidence_max_words",
            "reason_max_words", "developer_problem_max_words", "developer_problems_max_items")
STAGES = ("comment", "replies")


def load_model(path: Path = hn.HN_FILE) -> dict[str, Any]:
    """hn.yaml `model:`. Every key is required; nothing has a default."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    m = _need(raw, "model", "hn.yaml")
    out: dict[str, Any] = {}
    for k in INT_KEYS:
        out[k] = int(_need(m, k, "hn.yaml model"))
        if out[k] < 1:
            raise ConfigError(f"hn.yaml model.{k} is {out[k]}")
    out["model_budget_usd"] = float(_need(m, "model_budget_usd", "hn.yaml model"))
    if out["model_budget_usd"] <= 0:
        raise ConfigError("hn.yaml model.model_budget_usd must be above 0")
    if not 0 < out["medium_min_score"] < out["picked_min_score"] <= 10:
        raise ConfigError("hn.yaml model: need 0 < medium_min_score < picked_min_score <= 10")
    return out


def xconfig(cfg: Config, mc: dict[str, Any]) -> x_flow.XConfig:
    """X's features and does-not list, with HN's own limits as `flow`: the
    X checks read their word limits and score bands from there."""
    return dataclasses.replace(x_flow.load_x_config(cfg), flow=dict(mc))


def system_prompt(cfg: Config, xc: x_flow.XConfig, stage: str) -> str:
    lines = [(PROMPTS / "hn_system.md").read_text(encoding="utf-8").strip(), "",
             "KITE PULSE FEATURES (key: what it does. Comments about it might discuss ...):"]
    for f in xc.features:
        lines.append(f"- {f.key}, {f.name}: {f.does} Comments about it might discuss "
                     f"{f.discussed_as}")
    lines += ["", "WHAT KITE PULSE DOES NOT DO (a need for one of these is not a match):"]
    lines += [f"- {d}" for d in xc.does_not]
    lines += ["", f"THE {len(cfg.problems)} PROBLEMS (key, then an example of someone who has "
              "it; real comments are worded differently):"]
    for p in cfg.problems:
        lines += [f"- {p.key}: {p.title}. {p.description}", f"  Example: {p.example}"]
    step = "hn_step1_comment.md" if stage == "comment" else "hn_step2_replies.md"
    lines += ["", x_flow._fill((PROMPTS / step).read_text(encoding="utf-8").strip(), xc)]
    return "\n".join(lines)


def comment_shown(mc: dict[str, Any], c: dict[str, Any]) -> str:
    """The comment as the model is shown it. Evidence is checked against this."""
    return c["text"][: mc["comment_max_chars"]]


def replies_shown(mc: dict[str, Any], c: dict[str, Any]) -> list[str]:
    return [x_flow._fold(r)[: mc["reply_max_chars"]]
            for r in (c.get("replies") or [])][: mc["replies_shown"]]


def user_message(mc: dict[str, Any], story: dict[str, Any], c: dict[str, Any], stage: str,
                 replies: list[str]) -> str:
    n = story.get("comments")
    parts = [f"Hacker News story: {story.get('title') or '(no title)'!r}, "
             f"{n if n is not None else 'an unknown number of'} comments.",
             f"Found by: {', '.join(c['found_by'])}"]
    if c.get("parent_text"):
        parts.append(f"The comment replies to this comment:\n<<<PARENT\n"
                     f"{c['parent_text'][: mc['parent_max_chars']]}\nPARENT>>>")
    else:
        parts.append("The comment replies to the story itself.")
    parts.append(f"<<<COMMENT\n{comment_shown(mc, c)}\nCOMMENT>>>")
    if stage == "replies":
        parts.append(f"Replies: {len(replies)} shown.\n<<<REPLIES\n"
                     + "\n".join(f"[{i}] {r}" for i, r in enumerate(replies, 1))
                     + "\nREPLIES>>>")
    return "\n\n".join(parts)


def tools(cfg: Config, xc: x_flow.XConfig) -> dict[str, dict[str, Any]]:
    return {"comment": {**x_flow.post_tool(cfg, xc), "name": "check_comment",
                        "description": "Step 1: is this Hacker News comment an opening to "
                                       "tell someone about Kite Pulse?"},
            "replies": {**x_flow.conversation_tool(cfg, xc), "name": "check_replies",
                        "description": "Step 2: does the commenter or a replier have one of "
                                       "the problems?"}}


class Judge:
    """Model calls, spend and limits for one run."""

    def __init__(self, cfg: Config, mc: dict[str, Any], http: Any, log: engine.RunLog,
                 api_key: str, user_agent: str, xc: x_flow.XConfig | None = None):
        self.cfg, self.mc, self.http, self.log = cfg, mc, http, log
        self.api_key, self.user_agent = api_key.strip(), user_agent
        self.xc = xc or xconfig(cfg, mc)
        self.systems = {s: system_prompt(cfg, self.xc, s) for s in STAGES}
        self.tools = tools(cfg, self.xc)
        self.spent = Decimal("0")
        self.judged = 0
        self.stats = {"calls": 0, "valid": 0, "invalid": 0, "failed": 0,
                      "step2_calls": 0, "stopped_because": None}
        if not self.api_key:
            self.stats["stopped_because"] = "OPENROUTER_API_KEY not set; no call made"

    def ask(self, story: dict[str, Any], c: dict[str, Any], stage: str) -> dict[str, Any] | None:
        """One call. The stored answer with its state, or None once stopped."""
        if self.stats["stopped_because"]:
            return None
        replies = replies_shown(self.mc, c) if stage == "replies" else []
        user = user_message(self.mc, story, c, stage, replies)
        self.stats["calls"] += 1
        self.stats["step2_calls"] += stage == "replies"
        try:
            ans = engine.call_model(self.cfg, self.api_key, self.user_agent, self.systems[stage],
                                    user, self.http, self.tools[stage])
        except Exception as exc:  # noqa: BLE001 - logged, counted, the run goes on
            self.stats["failed"] += 1
            self.log.event("ask", f"{c['id']} {stage} FAILED: {exc}", comment=c["id"],
                           user_message=user)
            if str(exc).startswith(("HTTP 401", "HTTP 402", "HTTP 403")):
                self.stats["stopped_because"] = f"OpenRouter refused: {str(exc)[:120]}"
            return {"state": "failed", "why": str(exc)[:300], "check_failures": []}
        text = comment_shown(self.mc, c)
        problems = (x_flow.check_post(self.cfg, self.xc, ans["arguments"], text)
                    if stage == "comment" else
                    x_flow.check_conversation(self.cfg, self.xc, ans["arguments"], text, replies))
        self.stats["invalid" if problems else "valid"] += 1
        if ans["usd"] is None:
            self.stats["stopped_because"] = "a call reported no cost (an unpriced call is not free)"
        else:
            self.spent += Decimal(ans["usd"])
            budget = Decimal(str(self.mc["model_budget_usd"]))
            if self.spent >= budget:
                self.stats["stopped_because"] = f"spend ${self.spent} reached the budget ${budget}"
        a = ans["arguments"] or {}
        self.log.event("ask", f"{c['id']} {stage}: {'invalid' if problems else 'valid'} "
                       f"score={a.get('score')} feature={a.get('feature_area')} "
                       f"problem={a.get('problem')} tokens {ans['input_tokens']}/"
                       f"{ans['output_tokens']} ${ans['usd']}"
                       + (f" CHECK FAILED: {problems}" if problems else ""),
                       comment=c["id"], stage=stage, user_message=user, answer=ans,
                       check_failures=problems)
        return {"state": "invalid" if problems else "valid", "check_failures": problems,
                **(ans["arguments"] if isinstance(ans["arguments"], dict) else {}),
                "usd": ans["usd"]}


def _fit(xc: x_flow.XConfig, check: dict[str, Any] | None) -> tuple[str | None, int | None]:
    if not check or check["state"] != "valid":
        return None, None
    return x_flow.fit_for(xc, check["score"]), check["score"]


def judge_one(j: Judge, story: dict[str, Any], c: dict[str, Any]) -> None:
    """Steps 1 and 2 for one comment. Sets c["model"]."""
    first = j.ask(story, c, "comment")
    if first is None:
        c["model"] = {"fit": None, "note": f"not judged: {j.stats['stopped_because']}"}
        return
    j.judged += 1
    fit1, s1 = _fit(j.xc, first)
    second, note = None, None
    if first["state"] != "valid":
        note = "step 1 answer failed its checks; replies not read"
    elif first.get("needs_comments") != "yes":
        note = "judged from the comment; replies not asked for"
    elif not c.get("replies"):
        note = ("replies asked for but the comment has none; judged from the comment"
                if c.get("replies") == [] else
                "replies asked for but its thread was not read; judged from the comment")
    else:
        second = j.ask(story, c, "replies")
        if second is None:
            note = f"stopped before step 2 ({j.stats['stopped_because']}); judged from the comment"
        elif second["state"] != "valid":
            note = "step 2 answer failed; judged from the comment"
    fit2, s2 = _fit(j.xc, second)
    fit = best_fit(fit1, fit2)
    from2 = fit is not None and fit == fit2 and fit != fit1
    c["model"] = {"fit": fit, "score": s2 if from2 else s1,
                  "fit_from": None if fit is None else "step 2" if from2 else "step 1",
                  "comment_check": first, "replies_check": second, "note": note}


def _rank(c: dict[str, Any]) -> tuple[int, int]:
    m = c.get("model") or {}
    return FIT_RANK.get(m.get("fit"), len(FIT_RANK)), -(m.get("score") or 0)


def judge_all(cfg: Config, mc: dict[str, Any], result: dict[str, Any], http: Any,
              log: engine.RunLog, api_key: str, user_agent: str,
              off: str | None = None) -> dict[str, Any]:
    """Judge the reply stories' candidates in place, then order them. Returns
    the model summary (also stored as result["model"]). `off` names why no
    call is to be made (e.g. "--no-model")."""
    j = Judge(cfg, mc, http, log, api_key, user_agent)
    if off:
        j.stats["stopped_because"] = off
    per_story = mc["max_judged_per_story"]
    for story in result["stories"]:
        for i, c in enumerate(story["candidates"]):
            if i >= per_story:
                c["model"] = {"fit": None, "note": f"not judged: only the first {per_story} "
                              "comments of each story are judged (max_judged_per_story)"}
            elif j.judged >= mc["max_judged_per_run"]:
                c["model"] = {"fit": None, "note": f"not judged: the run judged "
                              f"{j.judged} comments (max_judged_per_run)"}
            else:
                judge_one(j, story, c)
    for story in result["stories"]:
        story["candidates"].sort(key=_rank)      # stable: the run's order breaks ties
    result["stories"].sort(key=lambda s: _rank(s["candidates"][0]))
    fits = [(c.get("model") or {}).get("fit") for s in result["stories"] for c in s["candidates"]]
    summary = {"name": cfg.engine["model"]["name"], **j.stats, "judged": j.judged,
               "usd": str(j.spent), "budget_usd": mc["model_budget_usd"],
               "high": fits.count("high"), "medium": fits.count("medium"),
               "low": fits.count("low"), "not_rated": fits.count(None)}
    result["model"] = summary
    result["how_ordered"] = (
        "The model rated each comment (fit high, medium or low, from a 0-10 score set by code). "
        "Stories with the best-rated comment first; inside a story, best-rated comments first. "
        f"At most {per_story} comments of each story were rated; the rest, and any the run "
        "did not reach, are listed as not rated and say why. The model only orders the list.")
    log.event("model", f"done: {j.judged} judged, {j.stats['calls']} calls "
              f"({j.stats['step2_calls']} step 2), ${j.spent}; high {summary['high']}, "
              f"medium {summary['medium']}, low {summary['low']}, not rated "
              f"{summary['not_rated']}. Stopped: {j.stats['stopped_because']}", model=summary)
    return summary
