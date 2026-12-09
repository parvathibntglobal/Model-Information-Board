"""The public pages' cache (judge/page_cache.py, 2026-12-07).

Pinned:
  1. EVERY PUBLIC READ IS NAMED in contract/page_cache.yaml - kept, with its
     times, or skipped with a reason - and the file names nothing the gate does
     not serve publicly. A new public page cannot ship without a decision.
  2. The contract refuses a missing or malformed key (rules 5 and 12).
  3. An anonymous GET is kept and answered from memory, saying its age; a
     request carrying Authorization is always worked out live and never kept.
  4. Skipped paths, errors, non-JSON answers and answers that say they could not
     read their data are never kept.
  5. A stale answer is sent at once and recounted once in the background; one
     past its max age is recounted while the visitor waits; only the cache's
     own background recount forces one (an anonymous `X-Recount` cannot).
  7. A kept answer keeps its content type; a recount running when a write
     clears the cache is not stored.
  6. A successful write clears it, except the one public write.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.testclient import TestClient

from judge import gate, page_cache

ROOT = Path(__file__).resolve().parents[1]


# ── 1-2. the contract ─────────────────────────────────────────────────────────


def test_every_public_read_is_named_in_the_contract():
    r = page_cache.load()
    named = set(r.keep) | set(r.skip)
    public = set(gate.PUBLIC_READ_PATHS) | set(gate.PUBLIC_READ_PREFIXES)
    missing = public - named
    assert not missing, (
        f"public reads contract/page_cache.yaml does not name: {sorted(missing)}. Add each "
        "as `keep` (or with its own times) or `skip: <reason>`.")
    stale = named - public
    assert not stale, f"page_cache.yaml names paths the gate does not serve: {sorted(stale)}"


def test_every_path_resolves_to_its_own_entry():
    r = page_cache.load()
    for p in gate.PUBLIC_READ_PATHS:
        assert (page_cache.policy_for(p, r) is None) == (p in r.skip), p
    for prefix in gate.PUBLIC_READ_PREFIXES:
        assert (page_cache.policy_for(prefix + "x", r) is None) == (prefix in r.skip), prefix


def _write(tmp_path, data) -> Path:
    p = tmp_path / "page_cache.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


GOOD = {
    "enabled": True, "max_entries": 10, "max_total_bytes": 10_000, "max_body_bytes": 5_000,
    "default": {"fresh_seconds": 60, "max_age_seconds": 600},
    "paths": {"/faq": "keep", "/news": {"fresh_seconds": 10, "max_age_seconds": 20},
              "/news-stories": {"skip": "kept by its own cache"}},
    "industry_ai_cache": {"max_total_bytes": 10_000, "max_body_bytes": 5_000},
}


def test_the_industry_ai_limits_load_from_the_same_file(tmp_path):
    assert page_cache.industry_ai_limits(_write(tmp_path, GOOD)) == (10_000, 5_000)


def test_each_cache_fails_only_on_its_own_settings(tmp_path):
    """#735 review, point 1: the Industry AI cache reads its limits at import, so a
    mistake in the PUBLIC cache's settings must not stop the app - it breaks only
    public reads, and Admin stays up. A mistake in its own block still refuses."""
    bad_paths = GOOD | {"paths": {"faq": "keep"}}
    with pytest.raises(ValueError):
        page_cache.load(_write(tmp_path, bad_paths))
    assert page_cache.industry_ai_limits(_write(tmp_path, bad_paths)) == (10_000, 5_000)
    bad_own = GOOD | {"industry_ai_cache": {"max_total_bytes": 10_000}}
    with pytest.raises(ValueError):
        page_cache.industry_ai_limits(_write(tmp_path, bad_own))


def test_the_contract_loads_and_every_key_is_required(tmp_path):
    r = page_cache.load(_write(tmp_path, GOOD))
    assert r.keep["/faq"] == page_cache.Policy(60, 600)
    assert r.keep["/news"] == page_cache.Policy(10, 20)
    assert r.skip == {"/news-stories": "kept by its own cache"}
    for key in GOOD:
        broken = {k: v for k, v in GOOD.items() if k != key}
        with pytest.raises(ValueError):
            page_cache.load(_write(tmp_path, broken))


@pytest.mark.parametrize("bad", [
    {"default": {"fresh_seconds": 600, "max_age_seconds": 60}},       # fresh > max age
    {"default": {"fresh_seconds": 60}},                                # a key missing
    {"paths": {"/faq": {"skip": "no"}}},                               # a reason in one word
    {"paths": {"faq": "keep"}},                                        # not a path
    {"max_entries": 0},
    {"industry_ai_cache": {"max_total_bytes": 10_000}},                # a limit missing
    {"industry_ai_cache": {"max_total_bytes": 100, "max_body_bytes": 200}},  # body > total
    {"industry_ai_cache": {"max_total_bytes": 0, "max_body_bytes": 0}},
])
def test_a_malformed_contract_refuses_to_load(tmp_path, bad):
    with pytest.raises(ValueError):
        page_cache.load(_write(tmp_path, GOOD | bad))


# ── 3-6. the middleware, on a small app with real public paths ───────────────


@pytest.fixture
def served(monkeypatch):
    """A small app answering four public paths and one write, counting calls."""
    calls: dict[str, int] = {}
    answers: dict[str, object] = {}

    def count(path: str) -> None:
        calls[path] = calls.get(path, 0) + 1

    app = FastAPI()
    page_cache.install(app)

    @app.middleware("http")
    async def clear_on_write(request: Request, call_next):
        response = await call_next(request)
        if page_cache.clears_on_write(request.method, request.url.path, response.status_code):
            page_cache.clear()
        return response

    @app.get("/faq")
    def faq():
        count("/faq")
        return answers.get("/faq", {"n": calls["/faq"]})

    @app.get("/news-stories")
    def stories():
        count("/news-stories")
        return {"n": calls["/news-stories"]}

    @app.get("/glossary-terms/{slug}")
    def term(slug: str):
        count(f"/glossary-terms/{slug}")
        return {"slug": slug, "n": calls[f"/glossary-terms/{slug}"]}

    @app.get("/models")
    def models():
        count("/models")
        return PlainTextResponse("not json")

    @app.post("/admin/rule")
    def rule():
        return {"ok": True}

    @app.post("/discussions/posts")
    def post():
        return JSONResponse({"ok": True})

    rules = page_cache.Rules(
        enabled=True, max_entries=50, max_total_bytes=1_000_000, max_body_bytes=100_000,
        keep={"/faq": page_cache.Policy(60, 600), "/models": page_cache.Policy(60, 600),
              "/glossary-terms/": page_cache.Policy(60, 600)},
        skip={"/news-stories": "kept by its own cache"})
    monkeypatch.setattr(page_cache, "ENABLED", True)
    monkeypatch.setattr(page_cache, "_rules", rules)
    page_cache.clear()
    with TestClient(app) as client:
        yield client, calls, answers
    page_cache.clear()


def _age_all(seconds: float) -> None:
    with page_cache._lock:
        for entry in page_cache._entries.values():
            entry.at -= seconds


def test_an_anonymous_read_is_kept_and_says_its_age(served):
    client, calls, _ = served
    first = client.get("/faq")
    second = client.get("/faq")
    assert first.json() == second.json() == {"n": 1} and calls["/faq"] == 1
    assert first.headers["x-page-cache"] == "miss"
    assert second.headers["x-page-cache"] == "hit" and "age" in second.headers
    # A different query is a different page.
    client.get("/faq?x=1")
    assert calls["/faq"] == 2


def test_a_prefix_path_is_kept_per_path(served):
    client, calls, _ = served
    for slug in ("a", "a", "b"):
        client.get(f"/glossary-terms/{slug}")
    assert calls == {"/glossary-terms/a": 1, "/glossary-terms/b": 1}


def test_a_signed_in_read_is_always_live_and_never_kept(served):
    client, calls, _ = served
    for _ in range(2):
        r = client.get("/faq", headers={"Authorization": "Bearer t"})
        assert "x-page-cache" not in r.headers
    assert calls["/faq"] == 2 and page_cache.size()[0] == 0


def test_skipped_paths_and_non_json_answers_are_not_kept(served):
    client, calls, _ = served
    for _ in range(2):
        client.get("/news-stories"), client.get("/models")
    assert calls == {"/news-stories": 2, "/models": 2}


def test_an_answer_that_could_not_read_its_data_is_not_kept(served):
    client, calls, answers = served
    answers["/faq"] = {"reason": "not migrated"}
    client.get("/faq"), client.get("/faq")
    assert calls["/faq"] == 2


def test_a_stale_answer_is_sent_and_recounted_once_in_the_background(served):
    client, calls, _ = served
    client.get("/faq")
    _age_all(61)
    r = client.get("/faq")
    assert r.headers["x-page-cache"] == "stale" and r.json() == {"n": 1}
    deadline = time.monotonic() + 5
    while calls["/faq"] < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert calls["/faq"] == 2
    deadline = time.monotonic() + 5
    while client.get("/faq").json() != {"n": 2} and time.monotonic() < deadline:
        time.sleep(0.05)
    assert client.get("/faq").json() == {"n": 2}


def test_an_answer_past_its_max_age_is_recounted_while_waiting(served):
    client, calls, _ = served
    client.get("/faq")
    _age_all(601)
    r = client.get("/faq")
    assert r.json() == {"n": 2} and r.headers["x-page-cache"] == "miss"


def test_an_answer_from_an_earlier_utc_day_is_recounted_while_waiting(served):
    # Some answers count days from the server's "today" (judge/verdict.py), so a
    # fresh-by-the-clock answer from before UTC midnight is not sent.
    client, calls, _ = served
    client.get("/faq")
    with page_cache._lock:
        for entry in page_cache._entries.values():
            entry.day = "2000-01-01"
    r = client.get("/faq")
    assert r.json() == {"n": 2} and r.headers["x-page-cache"] == "miss"


def test_an_anonymous_caller_cannot_force_a_recount(served):
    client, calls, _ = served
    client.get("/faq")
    for headers in ({"X-Recount": "1"}, {"x-page-cache-refresh": "1"}):
        r = client.get("/faq", headers=headers)
        assert r.json() == {"n": 1} and r.headers["x-page-cache"] == "hit"
    assert calls["/faq"] == 1


def test_the_cache_s_own_recount_replaces_the_kept_answer(served):
    client, calls, _ = served
    client.get("/faq")
    r = client.get("/faq", headers={"x-page-cache-refresh": page_cache._REFRESH_TOKEN})
    assert r.json() == {"n": 2} and r.headers["x-page-cache"] == "recount"
    assert client.get("/faq").json() == {"n": 2}


def test_a_kept_answer_keeps_its_content_type(served):
    client, _, _ = served
    client.get("/faq")
    hit = client.get("/faq")
    assert hit.headers["x-page-cache"] == "hit"
    assert hit.headers["content-type"].startswith("application/json")


def test_an_answer_worked_out_before_a_clear_is_not_stored():
    r = page_cache.Rules(True, 10, 10_000, 5_000, {}, {})
    page_cache.clear()
    before = page_cache._generation
    page_cache.clear()  # a write lands while the answer is being worked out
    entry = page_cache.Entry(time.monotonic(), 200, [("content-type", "application/json")],
                             b"{}", None, page_cache._utc_day())
    page_cache._store(("/faq", ()), entry, r, before)
    assert page_cache.size() == (0, 0)


def test_a_finished_background_recount_releases_its_page(served):
    client, calls, _ = served
    client.get("/faq")
    _age_all(61)
    client.get("/faq")
    deadline = time.monotonic() + 5
    while page_cache._refreshing and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not page_cache._refreshing


def test_a_write_clears_it_and_the_public_write_does_not(served):
    client, calls, _ = served
    client.get("/faq")
    client.post("/discussions/posts")
    client.get("/faq")
    assert calls["/faq"] == 1
    client.post("/admin/rule")
    client.get("/faq")
    assert calls["/faq"] == 2


def test_clears_on_write_rules():
    assert page_cache.clears_on_write("POST", "/admin/x", 200)
    assert not page_cache.clears_on_write("POST", "/admin/x", 403)
    assert not page_cache.clears_on_write("GET", "/faq", 200)
    assert not page_cache.clears_on_write("POST", "/discussions/posts", 201)
    # #727 review: the router's trailing-slash redirect, before the gate runs.
    assert not page_cache.clears_on_write("POST", "/discussions/posts/", 307)
    assert not page_cache.clears_on_write("POST", "/admin/board-entries/rule/", 307)


def test_the_cache_sits_inside_cors_in_the_real_app():
    # Installed before CORS is added, so CORS wraps it and a kept answer never
    # carries one caller's Access-Control-Allow-Origin to another.
    text = (ROOT / "judge" / "app.py").read_text(encoding="utf-8")
    cors = text.index("app.add_middleware(\n        CORSMiddleware")
    assert text.index("page_cache.install(app)") < cors
