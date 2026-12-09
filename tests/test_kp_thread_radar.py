"""THREAD RADAR: the code-only parts. No network, no database."""

import copy
import dataclasses
import json
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web/src/kitepulse/thread_radar"))
import engine  # noqa: E402


@pytest.fixture(scope="module")
def cfg():
    return engine.load_config()


def test_config_has_fourteen_numbered_problems(cfg):
    # 13 from the team doc, plus 14 working-with-agents (2026-11-23)
    assert [p.number for p in cfg.problems] == list(range(1, 15))


def test_corrected_phrases_are_not_searched(cfg):
    # 2026-11-23 sales-doc corrections: these are things Kite Pulse does not do.
    phrases = " | ".join(ph.lower() for p in cfg.problems for ph in p.phrases)
    for banned in ("going in circles", "sso", "single sign", "windsurf", "dora",
                   # noisy in the first full run, 2026-11-23
                   "who owns", "bus factor", "only one person knows", "secret in prompt",
                   "ai bill"):
        assert banned not in phrases


def test_phrase_is_whole_words_any_order():
    assert engine.phrase_in("weekly limit", "the LIMIT, weekly, again")
    assert engine.phrase_in("limit", "limits reached")
    assert not engine.phrase_in("ai", "aim higher")
    assert not engine.phrase_in("hit", "hitting it")


def test_phrase_words_must_be_close():
    text = "hit my Claude weekly limit today"
    assert engine.phrase_span("claude weekly limit", text) == 3
    far = "claude is great. " + "filler words here. " * 20 + "weekly limit"
    assert engine.phrase_in("claude weekly limit", text, 2)
    assert not engine.phrase_in("claude weekly limit", far, 2)
    assert engine.phrase_span("claude weekly limit", "nothing here") is None


def test_every_problem_has_an_example_for_the_model(cfg):
    # 2026-11-24: every topic is shown an example, not only working-with-agents
    prompt = engine.system_prompt(cfg)
    for p in cfg.problems:
        assert p.example and p.example in prompt


def test_context_word_needed_where_configured(cfg):
    pair = ("who-knows-what", "take ownership")
    assert pair not in engine.matched_phrases(cfg, "take ownership of the bakery")
    assert pair in engine.matched_phrases(cfg, "take ownership of a codebase claude wrote")
    # plan-limits needs a context word since 2026-11-26 ("weekly quota")
    assert ("plan-limits", "5 hour limit") not in engine.matched_phrases(cfg, "5 hour limit again")
    assert ("plan-limits", "5 hour limit") in engine.matched_phrases(cfg, "claude 5 hour limit")
    # scattered-history's one phrase names the tool, so no context word is needed
    assert (("scattered-history", "cursor chat history")
            in engine.matched_phrases(cfg, "lost my cursor chat history"))


def test_the_ideal_thread_now_matches(cfg):
    # x.com/trq212/status/2122438326431154210, the thread the user named as ideal
    text = ("software factories feel like a temporary problem. the models will learn to "
            "build them for you\n\nthe more interesting question to me is how to build a "
            "workspace where agents can collaborate with you")
    assert ("working-with-agents", "agents collaborate") in engine.matched_phrases(cfg, text)


def test_old_and_duplicate_threads_are_dropped(cfg):
    now = datetime(2026, 11, 23, tzinfo=UTC)
    t = engine.Thread("reddit", "reddit:1", "u", "claude weekly limit", "", "r/x",
                      "2026-09-01T00:00:00+00:00", 0, "f")
    assert engine.check_thread(cfg, t, set(), now).startswith("older than")
    t.created = "2026-11-22T00:00:00+00:00"
    assert engine.check_thread(cfg, t, {"reddit:1"}, now) == "duplicate"
    assert engine.check_thread(cfg, t, set(), now) is None


GOOD = {"problem": "plan-limits", "author_has_problem": "yes", "thread_kind": "asking_for_help",
        "who": "team", "kite_pulse_fit": "high", "best_reply": "",
        "reason": "Asks how the team plans around limits."}
REPLIES = ["i want to jump into an agent's work halfway through and change direction"]


def test_valid_answer_passes(cfg):
    assert engine.check_answer(cfg, GOOD) == []


@pytest.mark.parametrize("change, expect", [
    ({"problem": "made-up"}, "problem="),
    ({"kite_pulse_fit": "very high"}, "kite_pulse_fit="),
    ({"reason": "word " * 31}, "31 words"),
    ({"problem": "none"}, "problem is none"),
    ({"thread_kind": "showing_own_tool"}, "kind is showing_own_tool"),
    ({"author_has_problem": "unclear"}, "author_has_problem is unclear"),
])
def test_bad_answer_is_flagged_not_fixed(cfg, change, expect):
    failures = engine.check_answer(cfg, {**GOOD, **change})
    assert any(expect in f for f in failures)


def test_best_reply_must_be_an_exact_part_of_a_shown_reply(cfg):
    ok = {**GOOD, "best_reply": "jump into an agent's work halfway through"}
    assert engine.check_answer(cfg, ok, REPLIES) == []
    reworded = {**GOOD, "best_reply": "jump into the agent's work midway"}
    assert any("not an exact part" in f for f in engine.check_answer(cfg, reworded, REPLIES))
    assert any("no replies were shown" in f for f in engine.check_answer(cfg, ok, []))


def test_review_order_hides_nothing():
    def t(i, state, fit=None, who="individual", replies=0, text=""):
        model = {"state": state}
        if state == "valid":
            model["arguments"] = {**GOOD, "kite_pulse_fit": fit, "who": who}
        return engine.Thread("x", f"x:{i}", "u", "", text, "@a", None, replies, "f", model=model)
    threads = [t(1, "not_sorted"), t(2, "valid", "low"), t(3, "invalid"),
               t(4, "valid", "high"), t(5, "valid", "high", "team"),
               t(6, "valid", "high", replies=500), t(7, "valid", "high", replies=None),
               t(8, "valid", "high", replies=900, text="x" * 1200)]
    # x:8 has the most replies but is a long post, so it sorts after the short ones
    assert [x.id for x in engine.review_order(threads, 1000)] == [
        "x:5", "x:6", "x:4", "x:7", "x:8", "x:2", "x:3", "x:1"]


def test_review_is_json_and_picks_hold_only_high_and_medium(cfg, tmp_path):
    def t(i, fit, state="valid"):
        model = {"state": state, "arguments": {**GOOD, "kite_pulse_fit": fit}}
        return engine.Thread("x", f"x:{i}", "u", "", "text", "@a", None, i, "f",
                             matched=[("plan-limits", "codex limit")],
                             counted_under="plan-limits", model=model)
    threads = [t(1, "low"), t(2, "medium"), t(3, "high"), t(4, "medium", "invalid")]
    engine.write_review(cfg, threads, tmp_path, {"run_at": "now"})
    assert not (tmp_path / "review.md").exists()
    review = json.loads((tmp_path / "review.json").read_text(encoding="utf-8"))
    assert review["run_at"] == "now" and len(review["threads"]) == 4
    picks = json.loads((tmp_path / "model-picks.json").read_text(encoding="utf-8"))
    assert [e["url"] and e["model"]["fit"] for e in picks["threads"]] == [
        "high", "medium", "medium"]
    # the answer that failed a check comes after the one that passed
    assert [e["model"]["state"] for e in picks["threads"]] == ["valid", "valid", "invalid"]
    assert picks["picked"] == {"high": 1, "medium": 2, "of_kept": 4}


def test_reply_parsers():
    x = {"result": [{"rest_id": "1", "legacy": {"conversation_id_str": "1", "full_text": "root"}},
                    {"rest_id": "2", "legacy": {"conversation_id_str": "1", "full_text": "yes"}},
                    {"rest_id": "3", "legacy": {"conversation_id_str": "9", "full_text": "ad"}}]}
    assert engine.x_replies(x, "1") == ["yes"]
    r = {"data": [{}, {"data": {"children": [
        {"kind": "t1", "data": {"body": "top", "replies": {"data": {"children": [
            {"kind": "t1", "data": {"body": "child"}}]}}}},
        {"kind": "t1", "data": {"body": "[deleted]"}}, {"kind": "more", "data": {}}]}}]}
    assert engine.reddit_replies(r) == ["top", "child"]


def test_a_thread_counts_toward_one_problem_with_room():
    t = engine.Thread("reddit", "reddit:1", "u", "", "", "r/x", None, 0, "f",
                      matched=[("plan-limits", "a"), ("agent-failing", "b")])
    empty = Counter()
    # the problem whose search found it comes first, when the thread matched it
    assert engine.assign_problem(t, "agent-failing", empty, 10) == "agent-failing"
    # otherwise the lowest-numbered matched problem
    assert engine.assign_problem(t, "ai-spend", empty, 10) == "plan-limits"
    assert engine.assign_problem(t, "agent-failing", Counter({"agent-failing": 10}),
                                 10) == "plan-limits"
    full = Counter({"plan-limits": 10, "agent-failing": 10})
    assert engine.assign_problem(t, "agent-failing", full, 10) is None


class _Resp:
    status_code = 200
    headers: dict = {}

    def __init__(self, body):
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


class _FakeReddit:
    """Every search returns 4 new posts, all about the Claude weekly limit."""

    def __init__(self, now):
        self.now, self.queries, self.n = now, [], 0

    def get(self, url, params, headers):
        self.queries.append(params["query"])
        posts = []
        for _ in range(4):
            self.n += 1
            posts.append({"data": {"id": str(self.n), "permalink": f"/r/x/{self.n}",
                                   "title": "hit my claude weekly limit again",
                                   "selftext": "", "subreddit": "ClaudeAI",
                                   "created_utc": (self.now - timedelta(days=1)).timestamp(),
                                   "num_comments": 0}})
        return _Resp({"data": {"posts": posts, "cursor": None}})


def test_each_problem_keeps_at_most_its_cap_and_full_searches_are_skipped(cfg, tmp_path):
    now = datetime(2026, 11, 24, tzinfo=UTC)
    eng = copy.deepcopy(cfg.engine)
    eng["sources"]["reddit"].update(max_per_problem=2, max_calls=16, max_threads=140)
    small = dataclasses.replace(cfg, engine=eng)
    http = _FakeReddit(now)
    log = engine.RunLog(tmp_path, echo=False)
    kept, dropped, stats = engine.fetch_platform(small, http, log, "reddit", key="k", host="h",
                                                 user_agent="ua", now=now,
                                                 sleep=lambda s: None)
    log.close()
    assert [t.counted_under for t in kept] == ["plan-limits", "plan-limits"]
    assert stats.per_problem == {"plan-limits": 2}
    assert stats.dropped["topic full"] == 4 * stats.calls - 2
    assert all(t.drop_reason.startswith("topic full: every matched topic (plan-limits)")
               for t in dropped)
    # round 1 searched phrase 1 of all 14 problems; in round 2 plan-limits was
    # already full, so its second phrase was never sent
    assert stats.calls == 16 and stats.skipped_searches >= 1
    assert not any(q.startswith("claude usage limit ") for q in http.queries)


def test_reddit_query_is_limited_to_the_subreddits(cfg):
    q = engine.reddit_query(cfg, "keeps retrying")
    assert q.startswith("keeps retrying (subreddit:ClaudeAI OR subreddit:ClaudeCode")
    assert q.endswith(")")
