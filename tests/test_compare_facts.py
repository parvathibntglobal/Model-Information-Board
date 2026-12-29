"""The comparison's words (web/src/compare/facts.js), 2026-12-01: Compare rebuilt
after llm-stats.com's layout, keeping this board's rules where that page breaks
them (run through node as tests/js/compare_facts.mjs).

What is pinned:
  1. NO VERDICT (rule 3). The reference opens with "Which is better?", "2.7x
     cheaper" and a "Best" badge; here a difference states BOTH values, no text
     says best/better choice/choose/winner, and no ratio between two models'
     figures is written.
  2. A MISSING FIGURE MAKES NO DIFFERENCE (rule 6): a model with no published
     price is never "lower", never "free", and the other model is not called
     cheaper than it.
  3. A COUNT CARRIES ITS DENOMINATOR AND ITS LIMIT (rule 7): "more engineers
     have written about it" names both counts and says it is not a better model.
  4. SHARED BENCHMARKS are the (benchmark, leaderboard) pairs every model has,
     each value as printed, a rank row never read, and a named setting
     ("(max)") carried beside its value.
  5. POPULAR PAIRS are chosen by stated rules over tracked models only.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "tests" / "js" / "compare_facts.mjs"
VERDICT = re.compile(r"\b(best|better choice|better model|choose|winner|wins?)\b", re.I)
RATIO = re.compile(r"\d+(\.\d+)?\s*(x|×|times)\s+(cheaper|more|larger|bigger|faster)", re.I)


@pytest.fixture(scope="module")
def out() -> dict:
    node = shutil.which("node")
    if node is None:
        # NOT A SKIP, as in test_seo_head_text: CI runs node.
        pytest.fail("node is required to run web/src/compare/facts.js")
    run = subprocess.run([node, str(PROBE)], capture_output=True, text=True, encoding="utf-8",
                         cwd=ROOT, check=False)
    if run.returncode != 0:
        pytest.fail(f"compare_facts.mjs failed:\n{run.stderr}")
    return json.loads(run.stdout)


def _texts(out) -> list[str]:
    texts = [out["lede"], out["ledeC"]]
    for key in ("apartAB", "apartAC"):
        texts += [p for a in out[key] for p in a["points"]]
    for key in ("faq", "faqNoBench"):
        texts += [x["a"] for x in out[key]]
    return texts


#: The two places the words appear only to be denied.
DENIALS = ("not a better model", "does not pick an overall winner")


def test_no_text_names_a_winner_or_a_ratio(out):
    for t in _texts(out):
        # "Which is better" is the QUESTION people search; its answer must not pick.
        bare = t
        for d in DENIALS:
            bare = bare.replace(d, "")
        assert not VERDICT.search(bare), t
        assert not RATIO.search(t), t


def test_a_difference_states_both_values(out):
    alpha, beta = out["apartAB"]
    assert "Lower list price for input: $5.00 per 1M tokens, against $10.00" in alpha["points"]
    assert "Larger context window: 1M tokens, against 400K" in alpha["points"]
    newer = "Newer: released 4 Sept 2026, against 24 Jul 2026"
    assert any(p.startswith(newer) for p in beta["points"])
    assert any("audio as input, which Beta does not list" in p for p in alpha["points"])


def test_a_missing_figure_makes_no_difference(out):
    alpha, gamma = out["apartAC"]
    joined = " ".join(alpha["points"] + gamma["points"])
    assert "price" not in joined and "context" not in joined and "free" not in joined
    assert "no published per-token price" in out["ledeC"]


def test_more_writing_names_both_counts_and_is_not_a_better_model(out):
    alpha = out["apartAB"][0]
    point = next(p for p in alpha["points"] if p.startswith("More engineers"))
    # Since the slop audit (2026-12-23) the point no longer ends "- more writing,
    # not a better model": it says what the count is ("have written about it"),
    # and the page's list of limits says a bigger count is not a better model.
    assert "40 people, against 12" in point and "have written about it" in point
    assert not VERDICT.search(point), point


def test_the_which_is_better_answer_shows_scores_with_their_counts(out):
    first = out["faq"][0]
    assert first["q"] == "Which is better, Alpha or Beta?"
    assert first["a"].startswith("This board does not pick an overall winner")
    # Agents is too few for Beta, so only Coding is scored for both.
    assert "Coding and software (Alpha 58 from 20 reports, Beta 71 from 20 reports)" in first["a"]
    assert "Agents and tool use (" not in first["a"]


def test_shared_benchmarks_keep_the_boards_values_and_settings(out):
    s = out["shared"]
    rows = {r["key"]: r for r in s["rows"]}
    # HLE is on two boards for Alpha and one for Beta: only the shared board pairs.
    assert set(rows) == {"gpqa|Board One", "hle|Board One"}
    gpqa = rows["gpqa|Board One"]
    assert [v["display"] for v in gpqa["values"]] == ["93.7", "96.2"]
    assert gpqa["values"][1]["setting"] == "(max)" and gpqa["values"][0]["setting"] is None
    # The rank row is never read as a score.
    assert all(v.get("metric") != "rank" for r in s["rows"] for v in r["values"])
    assert s["counts"] == [2, 2]


def test_popular_pairs_follow_their_rules(out):
    pairs = {p["kind"]: p for p in out["pairs"]}
    assert pairs["Most reported"]["ids"] == ["acme/alpha", "acme/alpha-mini"]
    # Untracked models and other types never appear.
    every = {i for p in out["pairs"] for i in p["ids"]}
    assert "off/x" not in every and "img/one" not in every
    assert pairs["Newest"]["ids"] == ["zed/z", "acme/alpha-mini"]
    # The two lowest input prices are the same pair, so it is offered once.
    assert "Lowest input price" not in pairs
    assert len({tuple(sorted(p["ids"])) for p in out["pairs"]}) == len(out["pairs"])


def test_related_comparisons_skip_the_models_on_the_page(out):
    assert out["related"] == ["acme/alpha-mini", "zed/z"]


def test_an_unpublished_figure_is_never_zero(out):
    assert out["usd"] == [None, "free", "$5.00", "$0.25", "$0.007"]
    assert out["tokens"] == [None, "1M", "1.05M", "400K"]
