"""
Unit tests for the two Phase 3 port fixes (ours; not in the team's repo).

#3  src/agents/ai_video_discovery_agent._kw_in: a short AI keyword must be a
    whole word, so "ai" no longer matches inside "said" (the team's own rule
    from src/scoring/user_interest.py).
#7  src/agents/multi_signal_selection_agent.keep_round1_skips: Round 3 may not
    turn a video stored as SKIPPED into SELECTED unless its AI-relevance
    signal is at least 8.

No database, no network.
"""

import pytest
from src.agents.ai_video_discovery_agent import _kw_in
from src.agents.multi_signal_selection_agent import ROUND3_OVERTURN_MIN_AI, keep_round1_skips


@pytest.mark.parametrize(
    "keyword,text,expected",
    [
        ("ai", "how ai agents work", True),
        ("ai", "she said it rained", False),
        ("ai", "why software factories fail", False),
        ("ml", "learn html fast", False),
        ("ml", "ml ops in 2026", True),
        ("gpt", "gpt-5 review", True),
        ("chatgpt", "using chatgpt daily", True),  # longer than 4: substring, as before
        ("", "anything", False),
    ],
)
def test_short_keywords_are_whole_words(keyword, text, expected):
    assert _kw_in(keyword, text) is expected


def _result(vid, status, ai):
    return {
        "yt_video_id": vid,
        "final_status": status,
        "reason": "x",
        "signals": {"ai_relevance": ai, "virality": 9},
        "breakdown": {},
    }


def test_round3_keeps_a_round1_skip_on_popularity_alone():
    results = [_result("v1", "SELECTED", 3)]
    kept = keep_round1_skips(results, {"v1": {"status": "SKIPPED"}})
    assert kept == 1
    assert results[0]["final_status"] == "SKIPPED"
    assert results[0]["breakdown"]["round1_skip_kept"] is True
    assert "Kept skipped" in results[0]["reason"]


def test_round3_may_overturn_a_skip_on_strong_ai():
    results = [_result("v1", "SELECTED", ROUND3_OVERTURN_MIN_AI)]
    assert keep_round1_skips(results, {"v1": {"status": "SKIPPED"}}) == 0
    assert results[0]["final_status"] == "SELECTED"


@pytest.mark.parametrize("prior", ["NEW", "SELECTED", None])
def test_round3_unchanged_when_round1_did_not_skip(prior):
    results = [_result("v1", "SELECTED", 1)]
    assert keep_round1_skips(results, {"v1": {"status": prior}}) == 0
    assert results[0]["final_status"] == "SELECTED"


def test_round3_may_still_skip_a_round1_selection():
    results = [_result("v1", "SKIPPED", 1)]
    assert keep_round1_skips(results, {"v1": {"status": "SELECTED"}}) == 0
    assert results[0]["final_status"] == "SKIPPED"
