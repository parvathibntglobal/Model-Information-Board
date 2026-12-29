"""The API gate: who may call, and how often.

Before this, `Depends`, `HTTPBearer`, `Security` and `OAuth2` appeared nowhere
in `judge/app.py`. Anyone who could open a socket got the whole board, including
`/admin/usage`, which reports spend on the OpenRouter key.

The tests worth having are about the THREE-STATE rule, because a two-state one
(open or closed) is what would have shipped by accident: unset-in-development
has to stay open or nobody can run a fresh clone, and unset-anywhere-else has to
refuse or that convenience follows someone to a server.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from judge import gate
from judge.app import app
from judge.ask import spend


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("API_TOKEN", raising=False)
    monkeypatch.delenv("ASK_RATE_PER_HOUR", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "development")
    gate._reset_for_tests()
    yield
    gate._reset_for_tests()


#: Any route behind the gate that answers without a database. `/capabilities`
#: played this part until it was removed 2026-10-08 (no page called it).
# `/faq` played this part until 2026-10-15, when it became a public read
# (judge/gate.py: PUBLIC_READ_PATHS). `/admin/settings` answers without a
# database too, and stays behind the gate.
GATED = "/admin/settings"


def _client() -> TestClient:
    return TestClient(app)


# ── the three states ────────────────────────────────────────────────────────


def test_development_without_a_token_stays_open():
    """Otherwise a fresh clone cannot be run, and this file gets deleted."""
    assert _client().get(GATED).status_code == 200


def test_a_set_token_is_required_everywhere():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get(GATED).status_code == 401


def test_a_set_token_admits_the_right_bearer():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        r = _client().get(GATED, headers={"Authorization": "Bearer s3cret"})
        assert r.status_code == 200


def test_a_wrong_token_is_401_not_403():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        r = _client().get(GATED, headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401
        assert r.headers.get("WWW-Authenticate") == "Bearer"


def test_no_token_outside_development_refuses_rather_than_serving():
    """The state that stops local convenience reaching a server.

    503, not 401: nothing is wrong with the request. Nobody decided.
    """
    with pytest.MonkeyPatch.context() as m:
        m.setenv("ENVIRONMENT", "staging")
        r = _client().get(GATED)
        assert r.status_code == 503
        assert "missing decision" in r.json()["detail"]


# ── /health is the one exception, and says so ───────────────────────────────


def test_health_never_needs_a_token_even_when_one_is_set():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get("/health").status_code == 200


def test_health_answers_whether_the_board_is_exposed():
    """One unauthenticated GET, rather than inferring it from config."""
    body = _client().get("/health").json()
    assert body["auth"]["required"] is False
    assert "OPEN" in body["auth"]["reason"]

    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get("/health").json()["auth"]["required"] is True


def test_health_still_refuses_to_leak_the_token_itself():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret-do-not-print")
        assert "s3cret-do-not-print" not in _client().get("/health").text


# ── the money endpoint ──────────────────────────────────────────────────────


def test_admin_usage_is_behind_the_gate():
    """It reports spend on the key, including a cross-machine total."""
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get("/admin/usage").status_code == 401


def test_the_ask_rate_limit_binds_and_names_itself():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("ASK_RATE_PER_HOUR", "2")
        # The handler refuses with 503 before it reaches a model, which is
        # what makes this test meaningful: the limiter is a route dependency so
        # it runs BEFORE the handler, and a 429 on the third call proves it
        # bound without any request having been allowed to spend anything.
        #
        # Patched rather than unset via the environment: `spend` caches
        # `Budget.from_env()` in a module global on first use, so by the time
        # this test runs the cap is already resolved and deleting the variable
        # changes nothing.
        m.setattr(spend, "is_configured", lambda: False)
        c = _client()
        body = {"text": "summarise tickets", "shape": "task"}

        first = [c.post("/ask/understand", json=body).status_code for _ in range(2)]
        third = c.post("/ask/understand", json=body)

        assert 429 not in first
        assert third.status_code == 429
        assert "spends money" in third.json()["detail"]
        assert third.headers.get("Retry-After")


def test_the_rate_limit_can_be_turned_off_deliberately():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("ASK_RATE_PER_HOUR", "0")
        m.setattr(spend, "is_configured", lambda: False)
        c = _client()
        body = {"text": "summarise tickets", "shape": "task"}
        codes = [c.post("/ask/understand", json=body).status_code for _ in range(4)]
        assert 429 not in codes


# ── the public reads (2026-10-15) ─────────────────────────────────────────


def test_a_public_read_needs_no_token_even_when_one_is_set():
    """The published pages are opened by visitors who have not signed in."""
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get("/faq").status_code == 200


def test_a_stale_token_on_a_public_read_is_served_not_refused():
    """A browser holding an expired session must not lose the public pages."""
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        r = _client().get("/faq", headers={"Authorization": "Bearer stale"})
        assert r.status_code == 200


def test_only_reads_are_public():
    """A write to a public path is not a public read. (Asked of the gate's own
    rule: FastAPI answers 405 for a method a route lacks before any dependency
    runs, so an HTTP POST here would not reach the gate at all.)"""
    from starlette.requests import Request

    def req(method, path, query=b""):
        return Request({"type": "http", "method": method, "path": path,
                        "query_string": query, "headers": []})

    assert gate.is_public_read(req("GET", "/faq"))
    assert not gate.is_public_read(req("POST", "/faq"))
    assert not gate.is_public_read(req("GET", "/blog-posts", b"include=all"))
    assert gate.is_public_read(req("GET", "/model-catalog/anthropic/claude-opus-5"))
    assert not gate.is_public_read(req("GET", "/board"))


def test_blog_drafts_are_not_a_public_read():
    """`/blog-posts` is public for the APPROVED posts only; `include=all` -
    drafts and the review queue - still needs a token."""
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get("/blog-posts?include=all").status_code == 401


def test_the_board_and_a_models_evidence_stay_behind_the_gate():
    with pytest.MonkeyPatch.context() as m:
        m.setenv("API_TOKEN", "s3cret")
        assert _client().get("/board").status_code == 401
        assert _client().get("/models/anthropic/claude-opus-5/evidence").status_code == 401


def test_the_public_list_names_only_reads_that_were_checked():
    """Adding a path here publishes it. Each one was checked for what it sends
    (judge/gate.py); a new one has to be checked the same way."""
    assert {
        "/reports", "/model-catalog", "/faq", "/models", "/freshness",
        "/seo/indexable", "/blog-posts", "/compare", "/discussions",
        # 2026-10-20: the glossary - reviewed copy from glossary.yaml, no source text
        "/glossary-terms",
        # 2026-10-21 (PROPOSED): the evidence feed - paraphrases, tags, dates and
        # sources, never a quote (tests/test_evidence_feed.py checks what it sends).
        # 2026-10-23: /feed/models - the seated model ids, nothing else.
        # 2026-11-30: /feed/recent - the same items across seated models, newest
        # first (tests/test_evidence_feed.py TestTheNewestAcrossModels).
        # 2026-12-01: /feed/overview - one model's counts by category, topic,
        # platform and week (tests/test_evidence_feed.py TestTheOverview).
        "/feed", "/feed/summary", "/feed/models", "/feed/recent", "/feed/overview",
        # 2026-10-23: the local VRAM tool - measured file sizes and header fields,
        # registry prices, contract constants; no source text
        "/local-models",
        # 2026-10-29 (PROPOSED): the home page's updates strip - published words,
        # kind and time only (tests/test_updates.py checks what it sends).
        "/updates/published",
        # 2026-10-30 (PROPOSED): the AI benchmarks page - shown figures, ranks and
        # their source, link and date; no unreviewed value
        # (tests/test_benchmark_charts.py checks what it sends).
        "/ai-benchmarks",
        # 2026-10-30 (PROPOSED): the verified-facts box inside a migration guide -
        # registry figures, a checklist from contract/migrations.yaml and counts of
        # board entries; no quote or source (tests/test_guide_facts.py).
        "/guide-facts",
        # 2026-10-30 (PROPOSED): the AI updates page - approved updates' words,
        # kind, label and date (tests/test_updates.py checks what it sends).
        "/updates/approved",
        # 2026-11-02 (PROPOSED, prototype): Watch my models - counts from every
        # source, quotes only from shown sources (tests/test_watch.py).
        "/watch",
        # 2026-11-03 (PROPOSED, prototype): the launch verdict - counts from every
        # source, quotes only from shown sources (tests/test_verdict.py).
        "/verdict",
        "/verdict/week",
        # 2026-12-21 (phase 5 part B, #798): one model's OpenRouter list prices,
        # one step per move - prices only (tests/test_price_history.py).
        "/price-history",
        # 2026-11-12 (PROPOSED): the AI assistants page - counts only
        # (tests/test_assistants_db.py checks what it sends).
        "/assistants",
        # 2026-11-24: the News page - headlines, the feeds' own briefs and picture
        # links, sources and links out; an anonymous caller gets no fetch error
        # text (test_an_anonymous_news_read_carries_no_fetch_error_text).
        "/news",
        # 2026-11-29 (PROPOSED): the public News page's stories - counts only on
        # the list; the story (/news-stories/<key>) adds posts under the
        # assistants page's rule (tests/test_news_stories.py checks the shapes).
        "/news-stories",
        # 2026-12-21: news marks - key, title, date, source count of public
        # stories (tests/test_news_marks.py checks the shape).
        "/model-news-marks",
        # 2026-11-30 (PROPOSED): the Models hub - benchmark values across models
        # as printed (with source, link, date), and the Reports page's job counts.
        "/ai-benchmarks/axes", "/models-hub/jobs",
        # 2026-12-17 (PROPOSED): the hub's category grid - counts only, no score.
        "/models-hub/grid",
        # 2026-12-17 (PROPOSED): reports beside a benchmark - counts only, no score.
        "/models-hub/benchmark-reports",
        # 2026-12-21 (phase 6 part E, #798): the hub's map - counts, dates and
        # the split only (tests/test_models_hub_map.py).
        "/models-hub/map",
        # 2026-12-21 (phase 5 part C, #798): the hub's release strip - registry
        # names and release dates only (tests/test_models_hub_releases.py).
        "/models-hub/releases",
        # 2026-11-30 (PROPOSED): the approved News edition only; drafts are /admin.
        "/news-edition",
        # 2026-11-30 (PROPOSED): Our reports, approved only; drafts are /admin.
        "/news-reports",
        # 2026-12-01 (PROPOSED): community trends - counts only on the list; a
        # term (/community-trends/term/<key>) adds shown posts under the assistants
        # page's rule (tests/test_community_trends.py checks the shapes).
        "/community-trends",
        # 2026-12-01 (PROPOSED): AI in industries blogs, approved only; drafts are /admin.
        "/industry-blogs",
        # 2026-12-14 (PROPOSED): Blogs -> Videos, caption articles approved in the
        # YouTube lane and copied here; withdrawn ones send no text
        # (tests/test_video_articles.py).
        "/video-articles",
        # 2026-12-21 (PROPOSED, #817): the latest discussions page and its home
        # rail - picked posts as an embed pointer or official fields only, never
        # the selection's reason, excerpt or importance
        # (tests/test_feed_discussions.py checks every key the payload sends).
        "/feed-discussions", "/feed-discussions/rail",
    } == gate.PUBLIC_READ_PATHS
    assert gate.PUBLIC_READ_PREFIXES == ("/model-catalog/", "/glossary-terms/", "/assistants/",
                                         "/news/", "/news-stories/", "/news-reports/",
                                         "/news-report-pictures/", "/community-trends/",
                                         "/industry-blogs/", "/video-articles/")


def test_an_anonymous_news_read_carries_no_fetch_error_text(monkeypatch):
    """/news is public (2026-11-24). A source's last read keeps its outcome,
    status and time for everyone; the fetcher's error text, our notes on each
    publisher's terms and the labels to consider are for the team."""
    from contextlib import contextmanager

    import judge.app as app_mod
    from judge import news

    def view(conn, days=None):
        failed = {"outcome": "failed", "http_status": 503,
                  "at": "2026-11-24T00:00:00+00:00", "detail": "boom at host"}
        return {
            "items": [],
            "population": {"sponsor_like_unlisted": {"Partner content": 2}},
            "sources": [
                {"key": "a", "terms": "they may ask us to stop", "last_read": failed},
                {"key": "b", "terms": None, "last_read": None},
            ],
        }

    @contextmanager
    def no_conn():
        yield None

    monkeypatch.setattr(news, "news_view", view)
    monkeypatch.setattr(app_mod, "_conn", no_conn)
    monkeypatch.setenv("API_TOKEN", "s3cret")
    anon = _client().get("/news").json()
    assert anon["sources"][0]["last_read"] == {"outcome": "failed", "http_status": 503,
                                               "at": "2026-11-24T00:00:00+00:00", "detail": None}
    assert "boom" not in str(anon)
    # Our notes on the publisher's terms and the labels to consider (#661 review).
    assert anon["sources"][0]["terms"] is None
    # Withheld reads as None, never as an empty "none found" (rule 6).
    assert anon["population"]["sponsor_like_unlisted"] is None
    assert "ask us to stop" not in str(anon) and "Partner content" not in str(anon)
    signed = _client().get("/news", headers={"Authorization": "Bearer s3cret"}).json()
    assert signed["sources"][0]["last_read"]["detail"] == "boom at host"
    assert signed["sources"][0]["terms"] == "they may ask us to stop"
    assert signed["population"]["sponsor_like_unlisted"] == {"Partner content": 2}


def test_an_anonymous_comparison_carries_counts_and_no_words():
    """What /compare sends a visitor: every quote, post link and Board link
    emptied, the counts left as they were."""
    from judge.app import _counts_only

    payload = {"models": [{"reported": {
        "polarity": {"positive": 3, "negative": 1},
        "discovered": {"best_for": [{
            "slug": "coding-agent", "reports": 4,
            "quotes": [{"quote": "it worked", "url": "https://example.com/p/1"}],
            "board_path": "jobs/coding-agent", "board_model_path": "jobs/coding-agent/m",
        }], "metrics": [{"figures": [{"value": "$5", "url": "https://x", "document_id": "d1"}]}]},
    }}]}
    out = _counts_only(payload)
    row = out["models"][0]["reported"]["discovered"]["best_for"][0]
    assert row["quotes"] == [] and row["board_path"] is None and row["board_model_path"] is None
    assert row["reports"] == 4
    fig = out["models"][0]["reported"]["discovered"]["metrics"][0]["figures"][0]
    assert fig["url"] is None and fig["document_id"] is None and fig["value"] == "$5"
    assert out["models"][0]["reported"]["polarity"] == {"positive": 3, "negative": 1}
    assert "it worked" not in str(out)


def test_an_anonymous_comparison_says_how_many_platforms_but_not_which():
    """No per-platform split on a public endpoint (contract/sources.yaml:
    `per_platform_counts_shown: false`): the number of platforms survives,
    because the page shows it; which ones, and how many documents each, do not."""
    from judge.app import _no_platform_split

    payload = {"models": [{"reported": {"polarity": {
        "positive": 3,
        "platforms": [
            {"source": "hackernews", "documents": 36},
            {"source": "devto", "documents": 12},
        ],
    }}}]}
    out = _no_platform_split(payload)
    platforms = out["models"][0]["reported"]["polarity"]["platforms"]
    assert len(platforms) == 2
    assert platforms == [{"source": None, "documents": None}] * 2
    assert out["models"][0]["reported"]["polarity"]["positive"] == 3
    assert "hackernews" not in str(out) and "36" not in str(out)
