"""A keyword run whose searches failed is not a success (PORT FIX, 2026-12-23).

On 2026-12-23 at 09:36 IST the machine had no internet: every RapidAPI search
failed, 0 videos were collected, and the job answered SUCCESS, because the run
logged each failed search and went on, and both dispatchers threw the run's own
result away. No network, no database.
"""

import sys
import types

import pytest
import src.services.rapidapi_search_client as rsc

STARTED = "2026-12-23T04:06:53+00:00"


# --- searched_and_failed -----------------------------------------------------


def test_only_entries_whose_search_answered_are_not_failures():
    per_term = [
        {"term": "a", "ok": True, "count": 0, "inserted": 0},  # answered, nothing new
        {"term": "b", "ok": False, "error": "Request failed: offline"},
        {"term": "c"},  # no `ok`: never read as a search that worked
        "junk",
    ]
    failed = rsc.searched_and_failed(per_term)
    assert [f.get("term") for f in failed] == ["b", "c", None]
    assert "unreadable entry" in failed[2]["error"]


@pytest.mark.parametrize("per_term", [None, {}, "x"])
def test_no_per_term_list_is_no_failure_list(per_term):
    assert rsc.searched_and_failed(per_term) == []


# --- keywords_job_result: what the dispatchers answer ------------------------


@pytest.mark.parametrize("result", [None, "SUCCESS", 0, {}])
def test_no_readable_result_is_a_failure_never_a_success(result):
    r = rsc.keywords_job_result(result, STARTED)
    assert (r["ok"], r["status"], r["source"]) == (False, "FAILED", "KEYWORDS")


def test_a_failed_run_answers_failed_with_its_error():
    failed = {"ok": False, "summary": {}, "error": "every keyword search failed"}
    r = rsc.keywords_job_result(failed, STARTED)
    assert (r["ok"], r["status"], r["error"]) == (False, "FAILED", "every keyword search failed")


def test_some_failed_searches_answer_partial_with_the_counts():
    summary = {
        "keywords": [{"term": "a", "ok": True}, {"term": "b", "ok": False, "error": "x"}],
        "failed_terms": 1, "inserted": 3, "selected": 1,
    }
    r = rsc.keywords_job_result({"ok": True, "summary": summary}, STARTED)
    assert (r["ok"], r["status"]) == (True, "PARTIAL")
    assert (r["searched"], r["failed_terms"], r["inserted"], r["selected"]) == (2, 1, 3, 1)


def test_every_search_answered_is_success_even_with_no_new_video():
    summary = {"keywords": [{"term": "a", "ok": True, "count": 0, "inserted": 0}],
               "failed_terms": 0, "inserted": 0, "selected": 0}
    r = rsc.keywords_job_result({"ok": True, "summary": summary}, STARTED)
    assert (r["ok"], r["status"], r["inserted"]) == (True, "SUCCESS", 0)


# --- the run itself, every search failing ------------------------------------


class _Cursor:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, *a):
        pass

    def fetchall(self):
        return [("ai agents",), ("rag evaluation",)]


class _Conn:
    def cursor(self):
        return _Cursor()

    def close(self):
        pass


class _Tracker:
    last = None

    def __init__(self, *a, **k):
        self.finished = None
        self.error = None
        _Tracker.last = self

    def inc(self, *a):
        pass

    def set_error(self, e):
        self.error = e

    def finish(self, status):
        self.finished = status


class _Storage:
    def __init__(self, *a, **k):
        pass

    def close(self):
        pass


class _Offline:
    """Answers every search as the client does with no internet."""

    def __init__(self, *a, **k):
        pass

    def search(self, term):
        return {"ok": False, "status_code": None, "data": None, "keyword": term,
                "error": "Request failed: [Errno 11001] getaddrinfo failed"}


def test_a_run_whose_every_search_failed_fails(monkeypatch):
    monkeypatch.setenv("POSTGRES_URL", "postgresql://unused")
    monkeypatch.setitem(sys.modules, "src.api.utils",
                        types.SimpleNamespace(get_bg_db_connection=lambda: _Conn()))
    monkeypatch.setitem(sys.modules, "src.storage", types.SimpleNamespace(PostgresStorage=_Storage))
    monkeypatch.setattr(rsc, "build_client_from_config", lambda *a, **k: None)
    monkeypatch.setattr(rsc, "RunTracker", _Tracker)
    monkeypatch.setattr(rsc, "RapidAPISearchClient", _Offline)

    result = rsc.run_keywords_via_rapidapi(max_per_keyword=1)

    assert result["ok"] is False
    assert "every keyword search failed (2 of 2)" in result["error"]
    assert "getaddrinfo failed" in result["error"]
    assert result["summary"]["inserted"] == 0
    assert _Tracker.last.finished == rsc.IngestionStatus.FAILED
    # and the dispatcher answers FAILED, not SUCCESS
    assert rsc.keywords_job_result(result, STARTED)["status"] == "FAILED"
