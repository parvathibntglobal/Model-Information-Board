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


def _prior(status, selection=None):
    return {"v1": {"status": status, "selection_status": selection}}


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
    kept = keep_round1_skips(results, _prior("SKIPPED", "SKIPPED"))
    assert kept == 1
    assert results[0]["final_status"] == "SKIPPED"
    assert results[0]["breakdown"]["round1_skip_kept"] is True
    assert "Kept skipped" in results[0]["reason"]


def test_round3_may_overturn_a_skip_on_strong_ai():
    results = [_result("v1", "SELECTED", ROUND3_OVERTURN_MIN_AI)]
    assert keep_round1_skips(results, _prior("SKIPPED", "SKIPPED")) == 0
    assert results[0]["final_status"] == "SELECTED"


@pytest.mark.parametrize("prior", ["NEW", "SELECTED", None])
def test_round3_unchanged_when_round1_did_not_skip(prior):
    results = [_result("v1", "SELECTED", 1)]
    assert keep_round1_skips(results, _prior(prior, prior)) == 0
    assert results[0]["final_status"] == "SELECTED"


def test_round3_may_still_skip_a_round1_selection():
    results = [_result("v1", "SKIPPED", 1)]
    assert keep_round1_skips(results, _prior("SELECTED", "SELECTED")) == 0
    assert results[0]["final_status"] == "SKIPPED"


def test_round3_ignores_a_fallback_skip_with_no_recorded_selection():
    # LANE RULE 2026-12-14: a heuristic fallback sets status SKIPPED but records
    # no selection_status, so it is not a first selection Round 3 must keep.
    results = [_result("v1", "SELECTED", 3)]
    assert keep_round1_skips(results, _prior("SKIPPED", None)) == 0
    assert results[0]["final_status"] == "SELECTED"


def test_home_fallback_updates_are_split_from_model_decisions():
    from src.agents.home_recommendation_selection_agent import (
        FALLBACK_RATIONALE,
        split_fallback_updates,
    )

    model = ("v1", "SELECTED", None, "on topic", 8, "the model's reason")
    fallback = ("v2", "SKIPPED", "heuristic skip", None, None, FALLBACK_RATIONALE)
    short = ("v3", "SKIPPED", "x", 1)
    decided, fb = split_fallback_updates([model, fallback, short])
    assert decided == [model, short]
    assert fb == [fallback]


class _FakeCursor:
    def __init__(self, sqls):
        self.sqls = sqls

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sqls.append(sql)

    def fetchall(self):
        cols = ["status", "skip_reason", "reason", "relevance_score"]
        cols += ["relevance_rationale", "selection_status"]
        return [(c,) for c in cols]


class _FakeConn:
    def __init__(self):
        self.sqls = []

    def cursor(self, *a, **k):
        return _FakeCursor(self.sqls)


@pytest.mark.parametrize("record,expected", [(True, True), (False, False)])
def test_storage_records_selection_only_when_asked(record, expected):
    from src.storage import PostgresStorage

    storage = object.__new__(PostgresStorage)
    conn = _FakeConn()
    storage._run = lambda op: op(conn)
    storage.update_video_selection_with_score(
        [("v1", "SKIPPED", "heuristic skip", None, None, "r")], record_selection=record
    )
    updates = [s for s in conn.sqls if s.startswith("UPDATE videos")]
    assert len(updates) == 1
    assert ("selection_status" in updates[0]) is expected
