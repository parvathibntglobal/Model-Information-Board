"""The scheduled-fetch summary says when X went quiet, and why, in fixed kinds.

The summary is posted on a public issue, so a failure's own text (which can be
the provider's message) never reaches it: only `HTTP <status>`, a few fixed
kinds and an exception's class name do. No database.
"""
from __future__ import annotations

import ast
from pathlib import Path

from collect.adapters.x import NOT_OK_PAGE, UNRECOGNISED_PAGE
from judge import scheduler

ROOT = Path(__file__).resolve().parents[1]


def _kind(cause):
    return scheduler.x_failure_kind(cause, unrecognised=UNRECOGNISED_PAGE, not_ok=NOT_OK_PAGE)


def _run(model, posts=None, failures=None, **more):
    rec = {"model": model, "status": "ok", **more}
    if posts is not None:
        rec["x_posts"] = posts
    if failures is not None:
        rec["x_failures"] = failures
    return rec


def test_each_adapter_cause_becomes_a_fixed_kind():
    assert _kind("HTTP 503") == "HTTP 503"
    assert _kind(UNRECOGNISED_PAGE) == scheduler.X_SHAPE_NOT_RECOGNISED
    assert _kind("page shape not recognised") == scheduler.X_SHAPE_NOT_RECOGNISED
    assert _kind("timeline page not JSON") == scheduler.X_NOT_JSON
    assert _kind("ReadTimeout") == "no response (ReadTimeout)"


def test_a_providers_own_words_never_become_the_kind():
    said = f"{NOT_OK_PAGE} (ok=False): quota exceeded for host 203.0.113.5"
    assert _kind(said) == scheduler.X_NOT_OK
    assert _kind("something nobody listed, at 203.0.113.5") == scheduler.X_OTHER
    assert _kind("HTTP 503 from 203.0.113.5") == scheduler.X_OTHER
    assert _kind(None) == scheduler.X_OTHER


def test_the_line_counts_only_runs_that_searched_x():
    body = scheduler.summarise_runs([
        _run("A", 0, ["HTTP 503"]),
        _run("B", 0, ["HTTP 503", scheduler.X_SHAPE_NOT_RECOGNISED]),
        _run("C", 0),             # answered, nothing in it
        _run("D", 12),
        _run("E"),                # the arm was skipped, or an older run
    ])
    assert ("X: 0 posts on 3 of 4 run(s) that searched it (HTTP 503 on 2; "
            "shape not recognised on 1; no failure recorded on 1).") in body


def test_no_line_when_no_run_reported_x_or_none_came_back_empty():
    assert "X: 0 posts" not in scheduler.summarise_runs([_run("A"), _run("B")])
    assert "X: 0 posts" not in scheduler.summarise_runs([_run("A", 3), _run("B", 9)])
    # A failure beside posts is not this line's subject: the arm was not emptied.
    assert "X: 0 posts" not in scheduler.summarise_runs([_run("A", 3, ["HTTP 503"])])


def test_safe_record_keeps_the_kinds_and_replaces_anything_else():
    safe = scheduler.safe_record({
        "model": "A", "x_posts": 0, "detail": "203.0.113.5",
        "x_failures": ["HTTP 429", "no response (ConnectError)", "see 203.0.113.5",
                       scheduler.X_NOT_OK, 7],
    })
    assert safe == {"model": "A", "x_posts": 0,
                    "x_failures": ["HTTP 429", "no response (ConnectError)",
                                   scheduler.X_OTHER, scheduler.X_NOT_OK]}
    assert "203.0.113.5" not in scheduler.summarise_runs([safe])


def test_safe_record_drops_a_value_of_the_wrong_shape_rather_than_reading_it():
    safe = scheduler.safe_record({"model": "A", "x_posts": "0", "x_failures": "HTTP 503"})
    assert safe == {"model": "A"}
    # ...and the line then leaves that run out of its denominator (rule 6).
    assert "X: 0 posts" not in scheduler.summarise_runs([safe])
    assert scheduler.safe_record({"model": "A", "x_posts": True}) == {"model": "A"}


def test_a_raw_record_with_free_text_is_still_not_shown():
    body = scheduler.summarise_runs([_run("A", 0, ["quota exceeded at 203.0.113.5"])])
    assert "203.0.113.5" not in body
    assert "X: 0 posts on 1 of 1 run(s) that searched it (other on 1)." in body


def test_the_fetch_records_x_through_the_kind_function_only():
    """`scripts/fetch_model.py` writes `x_failures` in one place, and every
    entry goes through `x_failure_kind`: a raw cause passed straight in would
    be turned into "other" by `safe_record`, losing the kind without a failure
    anywhere. AST, because the fetch needs a database to run."""
    tree = ast.parse((ROOT / "scripts" / "fetch_model.py").read_text(encoding="utf-8"))
    writers = [kw.value for call in ast.walk(tree) if isinstance(call, ast.Call)
               for kw in call.keywords if kw.arg == "x_failures"]
    assert len(writers) == 1
    called = {n.func.id for n in ast.walk(writers[0])
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "x_failure_kind" in called
