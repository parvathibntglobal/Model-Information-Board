"""`run_industry_ai.py --relabel-dry-run` (#747, ask 4): the comparison of stored
labels with the rules' new answer, and the public pages' hide lists it reads. Pure:
no database, no network."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from collect.industry_ai.pipeline import Result
from collect.industry_ai.relabel_preview import KEYWORD, WATCH, compare, found_by

HIDE = {"News": ["heavy_poster"], "Community trends": ["heavy_poster", "low_engagement"]}
W = ["watch:reddit:r/ChatGPT"]
K = ["iai:finance:reddit:q"]


def row(verdict="kept", reason=None, flags=(), domains=(), keys=W):
    return {"verdict": verdict, "reason": reason, "flags": list(flags),
            "domains": list(domains), "query_keys": list(keys)}


def test_found_by_reads_the_query_keys():
    assert found_by(W) == WATCH
    # Found by a watch list AND a keyword query: an AI Watch post (iai-20).
    assert found_by(W + K) == WATCH
    assert found_by(K) == KEYWORD
    assert found_by([]) == KEYWORD and found_by(None) == KEYWORD


def test_an_unchanged_row_changes_nothing():
    r = compare({"a": row(flags=["x"])}, {"a": Result("kept", flags=["x"])}, HIDE)
    assert r["read"] == 1 and r["would_change"] == 0
    assert not any(r[k] for k in ("verdicts", "flags_gained", "flags_lost", "newly_hidden",
                                  "newly_shown", "filing"))


def test_a_verdict_change_is_counted_with_its_reason_and_not_as_flags():
    r = compare({"a": row()}, {"a": Result("dropped", reason="removed_or_deleted",
                                           flags=["heavy_poster"])}, HIDE)
    assert r["would_change"] == 1
    assert r["verdicts"] == {f"{WATCH} / kept -> dropped / removed_or_deleted": 1}
    assert not r["flags_gained"] and not r["newly_hidden"]


def test_a_hidden_flag_gained_or_lost_is_counted_per_page():
    stored = {"a": row(), "b": row(flags=["heavy_poster"], keys=K)}
    results = {"a": Result("kept", flags=["low_engagement"]), "b": Result("kept")}
    r = compare(stored, results, HIDE)
    assert r["newly_hidden"] == {f"{WATCH} / Community trends": 1}
    assert r["newly_shown"] == {f"{KEYWORD} / Community trends": 1, f"{KEYWORD} / News": 1}
    assert r["flags_gained"] == {f"{WATCH} / low_engagement": 1}
    assert r["flags_lost"] == {f"{KEYWORD} / heavy_poster": 1}


def test_filing_changes_name_general_ai():
    stored = {"a": row(domains=["finance"]), "b": row(flags=["general_ai"]),
              "c": row(domains=["finance"])}
    results = {"a": Result("kept", flags=["general_ai"]),
               "b": Result("kept", domains=["legal"]),
               "c": Result("kept", domains=["legal"])}
    r = compare(stored, results, HIDE)
    assert r["filing"] == {f"{WATCH} / different industries": 1,
                           f"{WATCH} / from General AI": 1, f"{WATCH} / to General AI": 1}


def test_a_row_the_rules_did_not_return_is_never_read_as_unchanged():
    r = compare({"a": row()}, {}, HIDE)
    assert r["unmatched"] == 1 and r["would_change"] == 0


def test_the_hide_lists_are_the_pages_own():
    path = Path(__file__).resolve().parents[1] / "scripts" / "run_industry_ai.py"
    spec = importlib.util.spec_from_file_location("run_industry_ai", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    lists = mod._hide_lists()
    assert set(lists) == {"Community trends", "News"}
    assert "heavy_poster" in lists["Community trends"] and "heavy_poster" in lists["News"]


def test_a_watch_list_decides_the_page_not_the_flags():
    assert found_by(W + K, ["general_ai"]) == WATCH
    assert found_by(W + K, []) == WATCH
    assert found_by(K, []) == KEYWORD


def test_a_row_never_labelled_is_counted_apart_under_its_first_label():
    old = {**row(verdict="dropped", reason="not_labelled"), "pending": True}
    r = compare({"a": old}, {"a": Result("kept")}, HIDE)
    assert r["first_label"] == {f"{WATCH} / kept / -": 1} and not r["verdicts"]
