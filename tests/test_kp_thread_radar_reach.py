"""THREAD RADAR, high-reach X search (reach.py): no network, no model."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "web/src/kitepulse/thread_radar"))
import engine  # noqa: E402
import reach  # noqa: E402


def test_config_loads_and_every_key_is_required(tmp_path):
    rc = reach.load()
    assert rc.phrases and rc.comments_per_post >= 1
    text = reach.REACH_FILE.read_text(encoding="utf-8")
    bad = tmp_path / "x_reach.yaml"
    bad.write_text(text.replace("min_replies:", "min_repliez:"), encoding="utf-8")
    with pytest.raises(engine.ConfigError):
        reach.load(bad)
    bad.write_text(text.replace("comments_per_post: 20", "comments_per_post: 0"),
                   encoding="utf-8")
    with pytest.raises(engine.ConfigError):
        reach.load(bad)


def test_query_puts_topic_before_size():
    rc = reach.ReachConfig(('"software factory"', '"parallel agents"'), (), 100, 20, 20)
    q = reach.query(rc, rc.phrases, "lang:en -filter:retweets", "2026-10-27")
    assert q == ('("software factory" OR "parallel agents") min_faves:100 min_replies:20 '
                 'lang:en -filter:retweets since:2026-10-27')
    with_ctx = reach.ReachConfig(rc.phrases, ("cursor", "codex"), 100, 20, 20)
    assert "(cursor OR codex) min_faves:100" in reach.query(with_ctx, rc.phrases, "s", "d")


def test_run_block_is_required_and_second_page_must_name_a_phrase(tmp_path):
    lim = reach.load_run()
    assert lim["max_x_calls"] >= 1 and lim["model_budget_usd"] > 0
    assert set(lim["second_page"]) <= set(reach.load().phrases)
    text = reach.REACH_FILE.read_text(encoding="utf-8")
    bad = tmp_path / "x_reach.yaml"
    bad.write_text(text.replace("max_x_calls:", "max_x_callz:"), encoding="utf-8")
    with pytest.raises(engine.ConfigError):
        reach.load_run(bad)
    bad.write_text(text.replace("  second_page:\n", "  second_page:\n    - '\"no such phrase\"'\n"),
                   encoding="utf-8")
    with pytest.raises(engine.ConfigError):
        reach.load_run(bad)


def test_best_fit_takes_the_better_and_keeps_unknown_unknown():
    assert reach.best_fit("medium", "low") == "medium"
    assert reach.best_fit("low", "high") == "high"
    assert reach.best_fit(None, "low") == "low"
    assert reach.best_fit(None, None) is None


def test_comments_only_for_a_feature_or_problem_or_an_unknown():
    def valid(feature, problem):
        return {"state": "valid", "arguments": {"feature_area": feature, "problem": problem}}
    assert reach.wants_conversation(valid("plan-limits", "none"))
    assert reach.wants_conversation(valid("none", "some-problem"))
    assert not reach.wants_conversation(valid("none", "none"))
    assert reach.wants_conversation({"state": "invalid"})       # unknown is not "no"
    assert reach.wants_conversation({"state": "failed"})


class _Run:
    """A stand-in XRun: canned answers, counts comment reads."""
    def __init__(self, first, conv):
        self.answers = {"post": first, "conversation": conv}
        self.model = {"stopped_because": None}
        self.reads = 0

    def ask(self, t, stage):
        return self.answers[stage]

    def read_replies(self, t, upto):
        self.reads += 1
        t.replies = ["a comment"]


class _XC:
    flow = {"picked_min_score": 8, "medium_min_score": 6}


def _thread(comments=30):
    return engine.Thread("x", "x:1", "u", "", "post", "@a", None, comments, "reach: p")


def test_judge_step2_can_raise_the_fit_never_lower_it():
    feature = {"state": "valid", "arguments": {"feature_area": "plan-limits",
                                               "problem": "none", "score": 7}}
    t = _thread()
    run = _Run(feature, {"state": "valid", "arguments": {"score": 2}})
    assert reach.judge(run, _XC, t, 20) == "medium" and t.model["fit_from"] == "step 1"
    assert run.reads == 1
    run = _Run(feature, {"state": "valid", "arguments": {"score": 9}})
    assert reach.judge(run, _XC, _thread(), 20) == "high"


def test_judge_skips_comments_when_step1_finds_nothing():
    nothing = {"state": "valid", "arguments": {"feature_area": "none", "problem": "none",
                                               "score": 1}}
    t = _thread()
    run = _Run(nothing, None)
    assert reach.judge(run, _XC, t, 20) == "low"
    assert run.reads == 0 and t.model["conversation_check"] is None


def test_engagement_reads_counts_and_keeps_a_missing_one_missing():
    payload = {"result": {"timeline": [
        {"rest_id": "1", "legacy": {"favorite_count": 7599, "reply_count": 592,
                                    "retweet_count": 346, "bookmark_count": 2920},
         "views": {"count": "583580"},
         "core": {"user_results": {"result": {"legacy": {"followers_count": 412361}}}}},
        {"rest_id": "2", "legacy": {"favorite_count": 3}}]}}
    e = reach.engagement(payload)
    assert e["x:1"] == {"likes": 7599, "replies": 592, "reposts": 346, "bookmarks": 2920,
                        "views": 583580, "followers": 412361}
    assert e["x:2"]["likes"] == 3
    assert e["x:2"]["views"] is None and e["x:2"]["followers"] is None   # absent, not 0
