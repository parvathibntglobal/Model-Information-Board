"""THREAD RADAR, X: one topic at a time; read comments where a feature is discussed.

Reddit still runs through `engine.fetch_platform` + `engine.sort_threads`.
Second version of the X flow, 2026-11-24. For each topic, in topic order:

    1. search    each of the topic's phrases (x_keywords.yaml); 30 days,
                 replies allowed, no reply minimum. A next page goes to the
                 end of the topic's queue. (A builder-accounts search was
                 tried and removed the same day.)
    2. collect   new posts only: not seen in this run (id or same words), not
                 older than the limit. No keyword decides anything.
                 prefilter.py then drops, before any model call, engagement
                 bait, near copies of a post already seen, and an author's
                 posts past `prefilter.max_posts_per_author` (2026-11-25).
    3. step 1    the main judgement, from the POST (since 2026-11-25): what
                 does the person need, which Kite Pulse feature
                 (config/kite_pulse_features.yaml) answers it and how, and a
                 score 0-10 for how good an opening the post is. Code sets the
                 fit from the score; `picked_min_score`+ is picked, and it
                 counts for the topic when its conversation was not counted
                 before.
    4. comments  only when step 1 asks for them (`needs_comments`) and X
                 reports some: the first `replies.first_batch` (1 X call)
    5. step 2    the model reads post + comments as extra context and scores
                 again; that score replaces step 1's. A failed step 2 leaves
                 step 1's. A 6-7 the model says more comments would settle gets
                 up to `replies.max_total` comments and step 2 again (at most
                 `replies.max_deeper_per_run` a run).
    6. stop      the topic at `high_quality_per_topic` picked,
                 `max_candidates_per_topic` judged, `max_searches_per_topic`
                 searches or no search left; the run at
                 `max_api_calls_per_run` X calls, `max_candidates_per_run`
                 judged, or `model_budget_usd`.

An LLM may propose, it may never decide (CLAUDE.md rule 2): the answers decide
where calls are spent and the review order, and code checks every field of
every answer, including that each `evidence` quote is an exact part of the
text the model was shown. An answer that fails a check is stored as invalid,
never corrected, and moves nothing forward. Every judged post is in
review.json; every other post is in threads.jsonl with the reason.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import engine
import prefilter
import yaml
from engine import Config, ConfigError, RunLog, SourceStats, Thread, _need

X_KEYWORDS = engine.CONFIG_DIR / "x_keywords.yaml"
X_FEATURES = engine.CONFIG_DIR / "kite_pulse_features.yaml"
PROMPT_DIR = engine.HERE / "prompts"

FLOW_KEYS = ("query_suffix", "search_type", "posts_per_search", "max_judged_per_search",
             "max_searches_per_topic", "max_candidates_per_topic", "max_candidates_per_run",
             "high_quality_per_topic", "max_api_calls_per_run", "model_budget_usd",
             "picked_min_score", "medium_min_score", "busy_thread_comments",
             "evidence_max_words", "reason_max_words",
             "replies", "developer_problem_max_words", "developer_problems_max_items",
             "prefilter")
REPLY_KEYS = ("first_batch", "max_total", "max_chars_each", "deeper_min_score",
              "max_deeper_per_run")
WHO_HAS_IT = ("author", "commenter", "both", "nobody")


# --------------------------------------------------------------------- config

@dataclass(frozen=True)
class XTopic:
    key: str
    needs_context: bool
    phrases: tuple[str, ...]


@dataclass(frozen=True)
class Feature:
    key: str
    name: str
    does: str
    discussed_as: str


@dataclass(frozen=True)
class XConfig:
    context_words: tuple[str, ...]
    topics: tuple[XTopic, ...]       # in reddit_keywords.yaml's problem order
    features: tuple[Feature, ...]
    does_not: tuple[str, ...]
    flow: dict[str, Any]


def _fold(s: Any) -> str:
    return " ".join(str(s).split())


def load_x_config(cfg: Config, path: Path = X_KEYWORDS,
                  features_path: Path = X_FEATURES) -> XConfig:
    """x_keywords.yaml, kite_pulse_features.yaml and engine.yaml's `x_flow`.
    Every topic in reddit_keywords.yaml must have an entry and no other may; nothing
    has a default."""
    kw = yaml.safe_load(path.read_text(encoding="utf-8"))
    fx = yaml.safe_load(features_path.read_text(encoding="utf-8"))
    flow = _need(cfg.engine, "x_flow", "engine.yaml")
    for k in FLOW_KEYS:
        _need(flow, k, "engine.yaml x_flow")
    for k in REPLY_KEYS:
        _need(flow["replies"], k, "engine.yaml x_flow.replies")
    if not 0 < flow["medium_min_score"] < flow["picked_min_score"] <= 10:
        raise ConfigError("engine.yaml x_flow: need 0 < medium_min_score < picked_min_score <= 10")
    prefilter.load(flow)     # refuse a missing key or a bad pattern now, not mid-run
    raw = _need(kw, "topics", "x_keywords.yaml")
    known = [p.key for p in cfg.problems]
    if extra := sorted(set(raw) - set(known)):
        raise ConfigError(f"x_keywords.yaml: topics not in {engine.REDDIT_KEYWORDS}: {extra}")
    if missing := [k for k in known if k not in raw]:
        raise ConfigError(f"x_keywords.yaml: no entry for topics {missing}")
    topics = []
    for key in known:
        t, where = raw[key], f"x_keywords.yaml topics.{key}"
        phrases = tuple(str(p) for p in _need(t, "phrases", where))
        if not phrases:
            raise ConfigError(f"{where}: no phrases")
        topics.append(XTopic(key, bool(_need(t, "needs_context", where)), phrases))
    features = []
    for key, f in _need(fx, "features", "kite_pulse_features.yaml").items():
        where = f"kite_pulse_features.yaml features.{key}"
        features.append(Feature(key, _fold(_need(f, "name", where)), _fold(_need(f, "does", where)),
                                _fold(_need(f, "discussed_as", where))))
    ctx = tuple(str(w) for w in _need(kw, "context_words", "x_keywords.yaml"))
    does_not = tuple(_fold(d) for d in _need(fx, "does_not", "kite_pulse_features.yaml"))
    if not ctx or not features or not does_not:
        raise ConfigError("x_keywords.yaml context_words and kite_pulse_features.yaml "
                          "features/does_not need entries")
    return XConfig(ctx, tuple(topics), tuple(features), does_not, flow)


# --------------------------------------------------------------------- search

def _since(cfg: Config, now: datetime) -> str:
    return (now - timedelta(days=cfg.engine["max_thread_age_days"])).date().isoformat()


def phrase_query(cfg: Config, xc: XConfig, topic: XTopic, phrase: str, now: datetime) -> str:
    """ONE phrase (its words, AND-ed by X), a context group where the topic
    needs one, the suffix, then `since:`."""
    q = f"({phrase})"
    if topic.needs_context:
        q += " (" + " OR ".join(xc.context_words) + ")"
    return f"{q} {xc.flow['query_suffix']} since:{_since(cfg, now)}"


def _norm(text: str) -> str:
    """Text with @handles, links and spacing removed: two posts that are the
    same words are one post."""
    return " ".join(w for w in text.lower().split() if not w.startswith(("@", "http")))


# --------------------------------------------------------------------- replies

def x_reply_page(payload: dict[str, Any], tweet_id: str, conversation_id: str | None
                 ) -> tuple[list[str], str | None]:
    """Reply texts below one post in a /comments response, and the next-page
    cursor. A reply is in the post's conversation and newer than the post (X
    ids grow with time), which leaves out the posts above it and promoted
    tweets from other conversations."""
    found: list[dict[str, Any]] = []
    engine._tweets_in(payload, found)
    conv = conversation_id or tweet_id
    out, seen = [], set()
    for r in found:
        if r.get("__typename") == "TweetWithVisibilityResults" and "tweet" in r:
            r = r["tweet"]
        leg = r.get("legacy") or {}
        tid = r.get("rest_id") or leg.get("id_str")
        if not tid or tid in seen or leg.get("conversation_id_str") != conv:
            continue
        if not (tid.isdigit() and tweet_id.isdigit() and int(tid) > int(tweet_id)):
            continue
        seen.add(tid)
        note = ((r.get("note_tweet") or {}).get("note_tweet_results") or {}).get("result") or {}
        text = note.get("text") or leg.get("full_text") or ""
        if text.strip():
            out.append(text)
    cursor = payload.get("cursor") or {}
    return out, (cursor.get("bottom") if isinstance(cursor, dict) else None)


def shown(xc: XConfig, t: Thread) -> list[str]:
    """The comments the model is shown: all read (at most `max_total`), each
    cut to `max_chars_each`. Evidence is checked against exactly this."""
    rc = xc.flow["replies"]
    return [_fold(r)[: rc["max_chars_each"]] for r in (t.replies or [])][: rc["max_total"]]


def post_text(cfg: Config, t: Thread) -> str:
    """The post as the model is shown it. Evidence is checked against this."""
    return t.text[: cfg.engine["model"]["max_input_chars"]]


# ----------------------------------------------------------------------- model

def _fill(text: str, xc: XConfig) -> str:
    f = xc.flow
    for k, v in {"{EVIDENCE_WORDS}": f["evidence_max_words"],
                 "{REASON_WORDS}": f["reason_max_words"],
                 "{PICKED_MIN}": f["picked_min_score"],
                 "{PICKED_BELOW}": f["picked_min_score"] - 1,
                 "{MEDIUM_MIN}": f["medium_min_score"],
                 "{MEDIUM_BELOW}": f["medium_min_score"] - 1,
                 "{BUSY}": f["busy_thread_comments"],
                 "{MAX_ITEMS}": f["developer_problems_max_items"],
                 "{MAX_WORDS}": f["developer_problem_max_words"]}.items():
        text = text.replace(k, str(v))
    return text


def system_prompt(cfg: Config, xc: XConfig, stage: str) -> str:
    """x_system.md, the features, what Kite Pulse does not do, the problems,
    then the stage's own instructions."""
    lines = [(PROMPT_DIR / "x_system.md").read_text(encoding="utf-8").strip(), "",
             "KITE PULSE FEATURES (key: what it does. Posts about it might discuss ...):"]
    for f in xc.features:
        lines.append(f"- {f.key}, {f.name}: {f.does} Posts about it might discuss "
                     f"{f.discussed_as}")
    lines += ["", "WHAT KITE PULSE DOES NOT DO (a need for one of these is not a match):"]
    lines += [f"- {d}" for d in xc.does_not]
    lines += ["", f"THE {len(cfg.problems)} PROBLEMS (key, then an example of someone who has "
              "it; real posts are worded differently):"]
    for p in cfg.problems:
        lines += [f"- {p.key}: {p.title}. {p.description}", f"  Example: {p.example}"]
    step = "x_step1_post.md" if stage == "post" else "x_step2_conversation.md"
    lines += ["", _fill((PROMPT_DIR / step).read_text(encoding="utf-8").strip(), xc)]
    return "\n".join(lines)


def user_message(cfg: Config, t: Thread, stage: str, replies: list[str]) -> str:
    found = t.found_by.split(": ", 1)[-1]
    head = (f"Posted on X by {t.place}. X reports "
            f"{t.comments if t.comments is not None else 'an unknown number of'} comments.\n"
            f"Found by the search: {found!r}\n\n<<<POST\n{post_text(cfg, t)}\nPOST>>>")
    if stage == "post":
        return head
    if not replies:
        return head + "\n\nComments: none."
    return (head + f"\n\nComments: {len(replies)} shown.\n<<<COMMENTS\n"
            + "\n".join(f"[{i}] {r}" for i, r in enumerate(replies, 1)) + "\nCOMMENTS>>>")


def post_tool(cfg: Config, xc: XConfig) -> dict[str, Any]:
    """Step 1, the main judgement, from the post alone. `need` and
    `kite_pulse_angle` come before `score` so the model states what the person
    needs and how Kite Pulse meets it before it scores."""
    return {"name": "check_post",
            "description": "Step 1: is this X post an opening to tell someone about Kite Pulse?",
            "parameters": {"type": "object", "properties": {
                "need": {"type": "string"},
                "feature_area": {"type": "string",
                                 "enum": [f.key for f in xc.features] + ["none"]},
                "kite_pulse_angle": {"type": "string"},
                "author_has_problem": {"type": "string", "enum": list(engine.YES_NO)},
                "problem": {"type": "string", "enum": [p.key for p in cfg.problems] + ["none"]},
                "evidence": {"type": "string"},
                "score": {"type": "integer", "minimum": 0, "maximum": 10},
                "who": {"type": "string", "enum": list(engine.WHO)},
                "thread_kind": {"type": "string", "enum": list(engine.KINDS)},
                "needs_comments": {"type": "string", "enum": ["yes", "no"]},
                "reason": {"type": "string"}},
                "required": ["need", "feature_area", "kite_pulse_angle", "author_has_problem",
                             "problem", "evidence", "score", "who", "thread_kind",
                             "needs_comments", "reason"],
                "additionalProperties": False}}


def conversation_tool(cfg: Config, xc: XConfig) -> dict[str, Any]:
    return {"name": "check_conversation",
            "description": "Step 2: does anyone in this X thread have one of the problems?",
            "parameters": {"type": "object", "properties": {
                "problem": {"type": "string", "enum": [p.key for p in cfg.problems] + ["none"]},
                "who_has_it": {"type": "string", "enum": list(WHO_HAS_IT)},
                "evidence": {"type": "string"},
                "score": {"type": "integer", "minimum": 0, "maximum": 10},
                "who": {"type": "string", "enum": list(engine.WHO)},
                "thread_kind": {"type": "string", "enum": list(engine.KINDS)},
                "developer_problems": {"type": "array", "items": {"type": "string"},
                                       "maxItems": xc.flow["developer_problems_max_items"]},
                "needs_more_replies": {"type": "string", "enum": ["yes", "no"]},
                "reason": {"type": "string"}},
                "required": ["problem", "who_has_it", "evidence", "score", "who", "thread_kind",
                             "developer_problems", "needs_more_replies", "reason"],
                "additionalProperties": False}}


def _check_common(xc: XConfig, args: dict[str, Any], allowed: dict[str, Any],
                  texts: list[str]) -> list[str]:
    problems = [f"{k}={args.get(k)!r} is not one of {list(v)}"
                for k, v in allowed.items() if args.get(k) not in v]
    reason, rmax = args.get("reason"), xc.flow["reason_max_words"]
    if not isinstance(reason, str) or not reason.strip():
        problems.append("reason is empty")
    elif len(reason.split()) > rmax:
        problems.append(f"reason is {len(reason.split())} words, over {rmax}")
    ev, emax = args.get("evidence"), xc.flow["evidence_max_words"]
    if not isinstance(ev, str):
        problems.append("evidence is missing")
    elif ev.strip():
        if not any(_fold(ev) in _fold(t) for t in texts):
            problems.append("evidence is not an exact part of the text shown")
        if len(ev.split()) > emax:
            problems.append(f"evidence is {len(ev.split())} words, over {emax}")
    return problems


def _check_score(args: dict[str, Any]) -> tuple[list[str], int | None]:
    s = args.get("score")
    if isinstance(s, bool) or not isinstance(s, int) or not 0 <= s <= 10:
        return [f"score={s!r} is not a whole number from 0 to 10"], None
    return [], s


def _check_short_text(xc: XConfig, args: dict[str, Any], key: str) -> list[str]:
    v, wmax = args.get(key), xc.flow["reason_max_words"]
    if not isinstance(v, str):
        return [f"{key} is missing"]
    if len(v.split()) > wmax:
        return [f"{key} is {len(v.split())} words, over {wmax}"]
    return []


def check_post(cfg: Config, xc: XConfig, args: Any, post: str) -> list[str]:
    """Every step-1 field checked in code."""
    if not isinstance(args, dict):
        return ["no tool call arguments"]
    problems = _check_common(xc, args, {
        "feature_area": [f.key for f in xc.features] + ["none"],
        "author_has_problem": engine.YES_NO,
        "problem": [p.key for p in cfg.problems] + ["none"],
        "who": engine.WHO, "thread_kind": engine.KINDS,
        "needs_comments": ("yes", "no")}, [post])
    score_problems, s = _check_score(args)
    problems += score_problems
    problems += _check_short_text(xc, args, "need") + _check_short_text(xc, args,
                                                                        "kite_pulse_angle")
    if problems:
        return problems
    has = args["author_has_problem"] == "yes"
    about = args["feature_area"] != "none"
    if has and args["problem"] == "none":
        problems.append("author_has_problem is yes but problem is none")
    if not has and args["problem"] != "none":
        problems.append(f"problem is {args['problem']} but author_has_problem is "
                        f"{args['author_has_problem']}")
    if (about or has) and not args["evidence"].strip():
        problems.append("evidence is empty but the post is about a feature or a problem")
    if about and not args["kite_pulse_angle"].strip():
        problems.append(f"feature_area is {args['feature_area']} but kite_pulse_angle is empty")
    if not about and args["kite_pulse_angle"].strip():
        problems.append("kite_pulse_angle given but feature_area is none")
    if not about and s >= xc.flow["medium_min_score"]:
        problems.append(f"score {s} but feature_area is none")
    return problems


def check_conversation(cfg: Config, xc: XConfig, args: Any, post: str,
                       replies: list[str]) -> list[str]:
    """Every step-2 field checked in code, including that the evidence is an
    exact part of the post or of one comment shown."""
    if not isinstance(args, dict):
        return ["no tool call arguments"]
    problems = _check_common(xc, args, {
        "problem": [p.key for p in cfg.problems] + ["none"], "who_has_it": WHO_HAS_IT,
        "who": engine.WHO, "thread_kind": engine.KINDS, "needs_more_replies": ("yes", "no")},
        [post, *replies])
    score_problems, s = _check_score(args)
    problems += score_problems
    items = args.get("developer_problems")
    n_max, w_max = xc.flow["developer_problems_max_items"], xc.flow["developer_problem_max_words"]
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        problems.append("developer_problems is not a list of text")
    elif len(items) > n_max:
        problems.append(f"developer_problems has {len(items)} items, over {n_max}")
    elif any(len(i.split()) > w_max for i in items):
        problems.append(f"a developer_problems item is over {w_max} words")
    if problems:
        return problems
    nobody = args["who_has_it"] == "nobody"
    if nobody != (args["problem"] == "none"):
        problems.append(f"who_has_it is {args['who_has_it']} but problem is {args['problem']}")
    if nobody and args["evidence"].strip():
        problems.append("evidence given but who_has_it is nobody")
    if not nobody and not args["evidence"].strip():
        problems.append("evidence is empty but someone has the problem")
    if nobody and s >= xc.flow["medium_min_score"]:
        problems.append(f"score {s} but who_has_it is nobody")
    return problems


def fit_for(xc: XConfig, score: int) -> str:
    """Code's fit from step 2's score, never the model's."""
    if score >= xc.flow["picked_min_score"]:
        return "high"
    return "medium" if score >= xc.flow["medium_min_score"] else "low"


# ------------------------------------------------------------------------ run

@dataclass
class XRun:
    """Counters and limits for one X run, shared by every topic."""
    cfg: Config
    xc: XConfig
    http: Any
    log: RunLog
    key: str
    host: str
    user_agent: str
    now: datetime
    api_key: str
    sleep: Any
    systems: dict[str, str] = field(default_factory=dict)
    stats: SourceStats = field(default_factory=SourceStats)
    spent: Decimal = Decimal("0")
    model: dict[str, Any] = field(default_factory=lambda: {
        "calls": 0, "valid": 0, "invalid": 0, "failed": 0, "usd": "0", "stopped_because": None})
    stop_all: str | None = None      # why the whole run stopped, None while it goes on
    candidates: int = 0              # judged posts, all topics
    deeper: int = 0                  # conversations that had more comments read
    cursors: dict[str, str | None] = field(default_factory=dict)  # comment cursor per post

    @property
    def api_calls(self) -> int:
        return self.stats.calls + self.stats.reply_calls

    def _api(self, path: str, params: dict[str, Any], replies: bool) -> dict[str, Any] | None:
        cap = self.xc.flow["max_api_calls_per_run"]
        if self.api_calls >= cap:
            self.stop_all = self.stop_all or f"spent {cap} X calls (max_api_calls_per_run)"
            return None
        if self.api_calls:
            self.sleep(self.cfg.engine["min_interval_seconds"])
        return engine._api_get(self.http, self.log, "x", self.host, self.key, self.user_agent,
                               path, params, self.stats, replies=replies)

    def search(self, query: str, cursor: str | None) -> dict[str, Any] | None:
        params = {"query": query, "type": self.xc.flow["search_type"],
                  "count": self.xc.flow["posts_per_search"]}
        if cursor:
            params["cursor"] = cursor
        return self._api(engine.X_SEARCH, params, replies=False)

    def read_replies(self, t: Thread, upto: int) -> None:
        """Read comment pages until `upto` comments are held or no page is
        left. Repeats (same words) are dropped. A failure leaves what was read
        (None when nothing came back at all)."""
        root = t.id.split(":", 1)[1]
        have = list(t.replies or [])
        norms = {_norm(r) for r in have}
        while len(have) < upto and not self.stop_all:
            if t.id in self.cursors and self.cursors[t.id] is None:
                break
            params = {"pid": root, "count": self.xc.flow["replies"]["first_batch"]}
            if self.cursors.get(t.id):
                params["cursor"] = self.cursors[t.id]
            payload = self._api(engine.X_REPLIES, params, replies=True)
            if payload is None:
                break
            texts, cursor = x_reply_page(payload, root, t.conversation_id)
            self.cursors[t.id] = cursor if texts else None
            for r in texts:
                if _norm(r) not in norms:
                    norms.add(_norm(r))
                    have.append(r)
        if have or t.id in self.cursors:
            t.replies = have[:upto]
            self.stats.reply_threads += 1 if len(have) else 0
        self.log.event("replies", f"{t.id}: {len(t.replies or [])} comments held (X reports "
                       f"{t.comments}); more pages: {'yes' if self.cursors.get(t.id) else 'no'}",
                       thread=t.id, count=len(t.replies or []))

    def ask(self, t: Thread, stage: str) -> dict[str, Any] | None:
        """One model call for `stage` ("post" or "conversation"). Returns the
        stored answer (with state), or None when the model step has stopped."""
        if self.model["stopped_because"]:
            return None
        replies = shown(self.xc, t) if stage == "conversation" else []
        user = user_message(self.cfg, t, stage, replies)
        tool = (post_tool if stage == "post" else conversation_tool)(self.cfg, self.xc)
        self.model["calls"] += 1
        try:
            ans = engine.call_model(self.cfg, self.api_key, self.user_agent, self.systems[stage],
                                    user, self.http, tool)
        except Exception as exc:  # noqa: BLE001 - logged, counted, the run goes on
            self.model["failed"] += 1
            self.log.event("ask", f"{t.id} {stage} FAILED: {exc}", thread=t.id, user_message=user)
            if str(exc).startswith(("HTTP 401", "HTTP 402", "HTTP 403")):
                self._stop_model(f"OpenRouter refused: {str(exc)[:120]}")
            return {"state": "failed", "why": str(exc)[:300], "stage": stage}
        post = post_text(self.cfg, t)
        problems = (check_post(self.cfg, self.xc, ans["arguments"], post) if stage == "post"
                    else check_conversation(self.cfg, self.xc, ans["arguments"], post, replies))
        out = {"state": "invalid" if problems else "valid", "check_failures": problems,
               "stage": stage, **ans}
        self.model["invalid" if problems else "valid"] += 1
        budget = Decimal(str(self.xc.flow["model_budget_usd"]))
        if ans["usd"] is None:
            self._stop_model("a call reported no cost (an unpriced call is not free)")
        else:
            self.spent += Decimal(ans["usd"])
            self.model["usd"] = str(self.spent)
            if self.spent >= budget:
                self._stop_model(f"spend ${self.spent} reached the budget ${budget}")
        a = ans["arguments"] or {}
        summary = (f"score={a.get('score')} feature={a.get('feature_area')} "
                   f"needs_comments={a.get('needs_comments')}" if stage == "post" else
                   f"score={a.get('score')} problem={a.get('problem')} "
                   f"who_has_it={a.get('who_has_it')}")
        self.log.event("ask", f"{t.id} {stage}: {out['state']} {summary} tokens "
                       f"{ans['input_tokens']}/{ans['output_tokens']} ${ans['usd']}"
                       + (f" CHECK FAILED: {problems}" if problems else ""),
                       thread=t.id, stage=stage, user_message=user, answer=ans,
                       check_failures=problems)
        return out

    def _stop_model(self, why: str) -> None:
        self.model["stopped_because"] = why
        self.stop_all = self.stop_all or f"model step stopped: {why}"


def _post_check(ans: dict[str, Any]) -> dict[str, Any]:
    """Step 1's answer as the review file shows it beside step 2's."""
    return {"state": ans["state"], **(ans.get("arguments") or {}),
            "check_failures": ans.get("check_failures") or None}


def evaluate(run: XRun, t: Thread) -> bool:
    """Steps 3-5 for one post. Sets t.model. True when it is picked
    (uniqueness is the caller's).

    Step 1 judges the post and its score sets the fit. Comments are read only
    when step 1 asks for them (`needs_comments`) and X reports any; then step
    2's score replaces step 1's. A step 2 that fails or is not made leaves
    step 1's fit, and says so in `note`."""
    flow, rc = run.xc.flow, run.xc.flow["replies"]
    first = run.ask(t, "post")
    if first is None:
        t.model = {"state": "not_sorted", "why": run.model["stopped_because"]}
        return False
    if first["state"] != "valid":
        t.model = {**first, "note": "step 1 answer failed; comments not read"}
        return False
    a = first["arguments"]
    s1 = a["score"]
    pc = _post_check(first)
    from_post = {**first, "fit": fit_for(run.xc, s1), "post_check": pc}
    if a["needs_comments"] != "yes":
        t.model = {**from_post, "note": "judged from the post; comments not asked for"}
        return s1 >= flow["picked_min_score"]
    if t.comments == 0:
        t.model = {**from_post, "note": "comments asked for but X reports 0; judged from the post"}
        return s1 >= flow["picked_min_score"]
    run.read_replies(t, rc["first_batch"])
    conv = run.ask(t, "conversation")
    if conv is None:
        t.model = {**from_post, "note": "model step stopped before step 2; judged from the post"}
        return s1 >= flow["picked_min_score"]
    if conv["state"] != "valid":
        t.model = {**from_post, "conversation_check": {
            "state": conv["state"], "check_failures": conv.get("check_failures"),
            "why": conv.get("why")},
            "note": "step 2 answer failed; judged from the post"}
        return s1 >= flow["picked_min_score"]
    cs = conv["arguments"]["score"]
    if (cs is not None and rc["deeper_min_score"] <= cs < flow["picked_min_score"]
            and conv["arguments"]["needs_more_replies"] == "yes"
            and run.cursors.get(t.id) and run.deeper < rc["max_deeper_per_run"]):
        run.deeper += 1
        before = len(t.replies or [])
        run.read_replies(t, rc["max_total"])
        if len(t.replies or []) > before:
            again = run.ask(t, "conversation")
            if again is not None:
                conv = {**again, "note": f"step 2 again with {len(t.replies)} comments "
                        f"(first score {cs} with {before})"}
                cs = conv["arguments"]["score"] if conv["state"] == "valid" else None
    t.model = {**conv, "post_check": pc}
    if cs is not None:
        t.model["fit"] = fit_for(run.xc, cs)
    return cs is not None and cs >= flow["picked_min_score"]


def _stop_reason(run: XRun, st: dict[str, Any]) -> str | None:
    """Why this topic (or the whole run) must stop now, or None."""
    flow = run.xc.flow
    if st["picked"] >= flow["high_quality_per_topic"]:
        return f"{st['picked']} picked conversations"
    if st["judged"] >= flow["max_candidates_per_topic"]:
        return f"judged {st['judged']} posts (max_candidates_per_topic)"
    if run.candidates >= flow["max_candidates_per_run"]:
        run.stop_all = run.stop_all or f"judged {run.candidates} posts (max_candidates_per_run)"
    return run.stop_all


def run_x(cfg: Config, xc: XConfig, http: Any, log: RunLog, *, key: str, host: str,
          user_agent: str, now: datetime, api_key: str | None = None,
          sleep: Any = time.sleep) -> tuple[list[Thread], list[Thread], dict[str, Any],
                                            dict[str, Any]]:
    """The X flow. Returns (judged, not judged, stats, model summary)."""
    api_key = api_key if api_key is not None else (os.environ.get("OPENROUTER_API_KEY") or "")
    run = XRun(cfg, xc, http, log, key, host, user_agent, now, api_key.strip(), sleep)
    run.systems = {s: system_prompt(cfg, xc, s) for s in ("post", "conversation")}
    if not run.api_key:
        run._stop_model("OPENROUTER_API_KEY not set; no call made")
    flow = xc.flow
    max_age = timedelta(days=cfg.engine["max_thread_age_days"])
    judged: list[Thread] = []
    dropped: list[Thread] = []
    seen_ids: set[str] = set()
    seen_texts: set[str] = set()
    counted: set[str] = set()
    pre = prefilter.Prefilter(prefilter.load(flow))
    topics: dict[str, dict[str, Any]] = {}
    log.event("x", f"start: {len(xc.topics)} topics, "
              f"{sum(len(t.phrases) for t in xc.topics)} phrases; per topic "
              f"{flow['high_quality_per_topic']} picked, "
              f"{flow['max_candidates_per_topic']} judged, {flow['max_searches_per_topic']} "
              f"searches; run {flow['max_api_calls_per_run']} X calls, "
              f"${flow['model_budget_usd']} model", system_prompts=run.systems)

    def drop(t: Thread, why: str, tally: str) -> None:
        t.status, t.drop_reason = "dropped", why
        run.stats.dropped[tally] += 1
        dropped.append(t)
        log.event("check", f"x DROP {t.id}: {why}", thread=t.id, reason=why, title=t.text[:120])

    for topic in xc.topics:
        st = {"searches": 0, "posts_read": 0, "judged": 0, "about_a_feature": 0,
              "comments_read": 0, "picked": 0, "picked_not_unique": 0, "stopped_because": None}
        topics[topic.key] = st
        if run.stop_all:
            st["stopped_because"] = f"not searched: {run.stop_all}"
            continue
        queue: list[tuple[str, str, str | None]] = [
            (ph, phrase_query(cfg, xc, topic, ph, now), None) for ph in topic.phrases]
        while not st["stopped_because"]:
            if why := _stop_reason(run, st):
                st["stopped_because"] = why
                break
            if st["searches"] >= flow["max_searches_per_topic"]:
                st["stopped_because"] = f"sent {st['searches']} searches (max_searches_per_topic)"
                break
            if not queue:
                st["stopped_because"] = "every search used up"
                break
            label, query, cursor = queue.pop(0)
            payload = run.search(query, cursor)
            if payload is None:
                if not run.stop_all:
                    st["searches"] += 1
                continue
            st["searches"] += 1
            try:
                threads, next_cursor = engine.x_threads(payload, f"{topic.key}: {label}")
            except ValueError as exc:
                run.stats.http_errors += 1
                log.event("x", f"could not read the response: {exc}")
                continue
            if next_cursor and threads:
                queue.append((label, query, next_cursor))
            run.stats.posts_read += len(threads)
            st["posts_read"] += len(threads)
            fresh: list[Thread] = []
            for t in threads:
                norm = _norm(t.text)
                if t.id in seen_ids:
                    drop(t, "duplicate", "duplicate")
                    continue
                seen_ids.add(t.id)
                if t.created and now - datetime.fromisoformat(t.created) > max_age:
                    drop(t, f"older than {cfg.engine['max_thread_age_days']} days", "too old")
                    continue
                if norm in seen_texts:
                    drop(t, "same words as a post already seen", "same words")
                    continue
                seen_texts.add(norm)
                if spam := pre.copy_or_bait(t):
                    drop(t, spam[1], spam[0])
                    continue
                t.counted_under = topic.key
                fresh.append(t)
            # Posts the prefilter drops take no judging slot of the search.
            per_search, judged_here = flow["max_judged_per_search"], 0
            for t in fresh:
                if why := _stop_reason(run, st):
                    drop(t, f"not judged: topic stopped ({why})", "topic stopped")
                    continue
                if capped := pre.author_full(t):
                    drop(t, capped[1], capped[0])
                    continue
                if judged_here >= per_search:
                    drop(t, f"not judged: only the first {per_search} new posts of each search "
                         "are judged (max_judged_per_search)", "past max_judged_per_search")
                    continue
                judged_here += 1
                pre.judged(t)
                st["judged"] += 1
                run.candidates += 1
                picked = evaluate(run, t)
                t.status = "kept"
                judged.append(t)
                run.stats.per_problem[topic.key] += 1
                pc = (t.model or {}).get("post_check") or {}
                st["about_a_feature"] += pc.get("feature_area") not in (None, "none")
                st["comments_read"] += t.replies is not None
                if picked:
                    conv = t.conversation_id or t.id.split(":", 1)[1]
                    t.model["high_quality"] = True
                    t.model["unique"] = conv not in counted
                    if conv not in counted:
                        counted.add(conv)
                        st["picked"] += 1
                    else:
                        st["picked_not_unique"] += 1
            log.event("x", f"{topic.key}: '{label}' gave {len(threads)} posts, {len(fresh)} new; "
                      f"topic has {st['judged']} judged, {st['picked']} picked", topic=topic.key)
        log.event("x", f"{topic.key}: stopped, {st['stopped_because']}; {st['searches']} "
                  f"searches, {st['judged']} judged, {st['about_a_feature']} about a feature, "
                  f"{st['comments_read']} with comments read, {st['picked']} picked",
                  topic=topic.key, **st)

    run.stats.kept = len(judged)
    run.stats.stopped_because = run.stop_all or "every topic stopped on its own limits"
    stats = {**run.stats.as_dict(), "api_calls": run.api_calls, "deeper_reads": run.deeper,
             "topics": topics}
    log.event("x", f"done. {run.api_calls} X calls ({run.stats.calls} search, "
              f"{run.stats.reply_calls} comments), {len(judged)} judged, "
              f"{sum(s['picked'] for s in topics.values())} picked, ${run.spent}. "
              f"Stopped: {run.stats.stopped_because}", stats=stats, model=run.model)
    return judged, dropped, stats, run.model
