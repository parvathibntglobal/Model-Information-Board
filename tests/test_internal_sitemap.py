"""The private sitemap (2026-12-01): every page, and when it last changed.

What is pinned:
  1. EVERY ROUTE IN web/src/App.jsx IS ACCOUNTED FOR in `ROUTES` - listed by a
     family, or excluded with a reason - so a new page cannot ship unlisted.
  2. THE KEY: no key or a wrong one is 401, an unset INTERNAL_SITEMAP_KEY or
     SITE_URL is 503 naming the setting, and the API token does not open it.
     Every answer says noindex and no-store, refusals included.
  3. The body is a sitemaps.org 0.9 urlset of full addresses, each page once.
  4. "UPDATED" MOVES ON A CHANGE AND ONLY THEN: content and code fingerprints,
     dated in `internal_sitemap_page` (on the local test database).
  5. A reader that fails leaves its family out WHOLE and says so, rather than
     listing fewer pages or moving every fingerprint.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from judge import gate
from judge import internal_sitemap as sm

ROOT = Path(__file__).resolve().parents[1]
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MIB = "{" + sm.MIB_NS + "}"
KEY = "k" * 40


# ── every route accounted for ──────────────────────────────────────────────


def _app_jsx() -> str:
    return (ROOT / "web" / "src" / "App.jsx").read_text(encoding="utf-8")


def test_every_app_route_is_listed_or_excluded_with_a_reason():
    # Every `path="..."` on a Route, the multi-line ones included.
    routed = set(re.findall(r'<Route\s+path="([^"]+)"', _app_jsx()))
    assert len(routed) > 30, "the Route pattern found too few routes - it is broken, not the app"
    missing = routed - set(sm.ROUTES)
    assert not missing, (
        f"App.jsx routes the private sitemap does not account for: {sorted(missing)}. Add each "
        "to ROUTES in judge/internal_sitemap.py with the family that lists its pages, or "
        "excluded('why') - the team reviews the site through this list.")
    stale = set(sm.ROUTES) - routed
    assert not stale, f"ROUTES names routes App.jsx no longer has: {sorted(stale)}"


def test_each_route_names_a_real_family_or_a_reason():
    families = set(sm.FAMILIES) | {"static", "glossary"}
    for route, how in sm.ROUTES.items():
        reason = how.removeprefix("excluded: ") if how.startswith("excluded: ") else ""
        assert how in families or len(reason.split()) >= 3, (route, how)
    for path, (route, access, _reader) in sm.STATIC.items():
        assert not sm.ROUTES.get(route, "excluded").startswith("excluded"), path
        assert access in (sm.PUBLIC, sm.SIGNED_IN)
    statics = {r for r, how in sm.ROUTES.items() if how == "static"}
    listed = {route for route, _a, _r in sm.STATIC.values()}
    assert statics <= listed, "a static route lists no page"


def test_code_fingerprints_cover_the_listed_routes_and_follow_imports(tmp_path):
    code = sm.code_fingerprints(ROOT / "web" / "src")
    listed = {r for r, how in sm.ROUTES.items() if not how.startswith("excluded")}
    assert listed <= set(code), f"no code fingerprint for {sorted(listed - set(code))}"

    # A change to a file a page imports, two levels down, moves only that page.
    src = tmp_path / "src"
    (src / "routes").mkdir(parents=True)
    (src / "App.jsx").write_text(
        "const A = page(() => import('./routes/A'))\nimport B from './routes/B'\n"
        '<Route path="/a" element={<A />} />\n'
        '<Route path="/b" element={<Require><B /></Require>} />\n',
        encoding="utf-8")
    (src / "routes" / "A.jsx").write_text("import x from '../deep'\n", encoding="utf-8")
    (src / "deep.js").write_text("export default 1\n", encoding="utf-8")
    (src / "routes" / "B.jsx").write_text("export default 2\n", encoding="utf-8")
    before = sm.code_fingerprints(src)
    (src / "deep.js").write_text("export default 3\n", encoding="utf-8")
    after = sm.code_fingerprints(src)
    assert set(before) == {"/a", "/b"}
    assert before["/a"] != after["/a"] and before["/b"] == after["/b"]


# ── the pure parts ─────────────────────────────────────────────────────────


def test_lastmod_is_utc_seconds_or_a_bare_day():
    ist = timezone(timedelta(hours=5, minutes=30))
    assert sm.lastmod(datetime(2026, 12, 1, 10, 0, 0, tzinfo=ist)) == "2026-12-01T04:30:00Z"
    assert sm.lastmod("2026-11-30T23:59:59.123+00:00") == "2026-11-30T23:59:59Z"
    assert sm.lastmod("2026-11-30") == "2026-11-30"
    assert sm.lastmod(None) is None


@pytest.mark.parametrize("bad", ["yesterday", "2026-13-01", datetime(2026, 12, 1, 10, 0)])
def test_lastmod_refuses_what_it_would_have_to_guess(bad):
    with pytest.raises(sm.SitemapError):
        sm.lastmod(bad)


def test_fingerprint_ignores_volatile_keys_and_key_order():
    a = {"rows": [{"key": "x", "n": 1}], "generated_at": "2026-12-01T00:00:00Z"}
    b = {"generated_at": "2026-12-02T09:00:00Z", "rows": [{"n": 1, "key": "x"}]}
    assert sm.fingerprint(a) == sm.fingerprint(b)
    assert sm.fingerprint(a) != sm.fingerprint({"rows": [{"key": "x", "n": 2}]})


#: One answer per reader, as judge/app.py's readers give them.
ANSWERS = {
    "indexable": [
        {"path": "/best-ai-model/coding", "kind": "section", "voices": 4,
         "lastmod": "2026-11-30T12:00:00+00:00"},
        {"path": "/glossary/token", "kind": "glossary_term", "voices": None},
        {"path": "/blogs/old-copy", "kind": "blog_post", "lastmod": "2026-01-01"},
        {"path": "/ai-models/openai/gpt-x", "kind": "model", "voices": 3},
    ],
    "catalogue": {"models": [{"id": "openai/gpt-x", "price_in": 1.0}, {"id": "mistral/m:free"}]},
    "freshness": {"models": {"openai/gpt-x": {"updated_at": "2026-11-29T08:00:00+00:00"}}},
    "assistants": {"groups": [{"assistants": [{"canonical_id": "anthropic/claude-code",
                                               "newest": "2026-11-28T10:00:00+00:00"}]}],
                   "unclassified": [{"canonical_id": "acme/agent"}]},
    "seated": {"openai/gpt-x"},
    "blogs": [{"slug": "new-post", "published_at": "2026-12-01T09:15:00+00:00"}],
    "reports": [{"slug": "r1", "approved_at": "2026-12-01T06:00:00+00:00"}],
    "news": {"items": []},
    "news_all": {"items": [{"id": "n1", "published_at": "2026-12-01T05:00:00+00:00"}]},
    "stories_all": {"stories": [{"key": "big-launch"}]},
    "trends": {"rows": [{"key": "mcp", "recent": 9}]},
    "industry": {"domains": [{"key": "health"}]},
    "ai_watch": {}, "updates": {}, "discussions": {}, "ai_benchmarks": {},
    "local_models": {}, "price_changes": {}, "benchmarks_table": {},
}


def _read(fail=()):
    def read(name):
        if name in fail:
            raise RuntimeError(f"{name} is down")
        return ANSWERS[name]
    return read


def test_collect_lists_each_page_once_from_every_family():
    pages, failed = sm.collect(_read())
    assert not failed
    by = {p["path"]: p for p in pages}
    assert len(by) == len(pages), "a page is listed twice"
    assert {"/ai-models/openai/gpt-x", "/ai-models/mistral/m%3Afree", "/glossary/token",
            "/best-ai-model/coding", "/ai-assistants/anthropic/claude-code",
            "/ai-assistants/acme/agent", "/evidence/openai/gpt-x", "/blogs/new-post",
            "/ai-news/reports/r1", "/news/n1", "/ai-news/big-launch", "/ai-community/mcp",
            "/ai-in-industries/health"} <= set(by)
    assert "/blogs/old-copy" not in by  # posts are read fresh, not from the cache
    assert by["/ai-in-industries/health"]["access"] == sm.SIGNED_IN
    assert by["/news"]["access"] == sm.SIGNED_IN and by["/ai-news"]["access"] == sm.PUBLIC
    assert by["/blogs/new-post"]["recorded"] == "2026-12-01T09:15:00Z"
    assert by["/ai-models/openai/gpt-x"]["recorded"] == "2026-11-29T08:00:00Z"
    # The catalogue keeps a model page the indexable list also names, so its
    # fingerprint covers the model's prices, not only its evidence.
    assert by["/ai-models/openai/gpt-x"]["family"] == "catalogue"
    assert [p["family"] for p in pages[:len(sm.STATIC)]] == ["static"] * len(sm.STATIC)


def test_a_failed_reader_leaves_its_whole_family_out_and_is_named():
    pages, failed = sm.collect(_read(fail={"freshness"}))
    assert set(failed) == {"freshness"}
    families = {p["family"] for p in pages}
    # Both families that read freshness are out - not listed with half their data.
    assert "catalogue" not in families and "evidence_feed" not in families
    assert "blog" in families


def test_render_is_a_valid_urlset_with_both_dates():
    pages, _ = sm.collect(_read())
    dates = {"/blogs/new-post": {"content_updated": "2026-12-01T09:15:00Z",
                                 "code_updated": "2026-12-01T11:00:00Z",
                                 "first_listed": "2026-12-01T09:20:00Z"}}
    xml = sm.render("https://board.example/", pages, dates, generated_at="2026-12-01T12:00:00Z",
                    notes=["NOT LISTED, reader failed - x: y"],
                    gone=[("/blogs/withdrawn", "blog", "2026-11-30T10:00:00Z")])
    root = ET.fromstring(xml)
    assert root.tag == f"{NS}urlset"
    urls = {u.find(f"{NS}loc").text: u for u in root}
    post = urls["https://board.example/blogs/new-post"]
    assert post.find(f"{NS}lastmod").text == "2026-12-01T11:00:00Z"  # the later of the two
    assert post.find(f"{MIB}content-updated").text == "2026-12-01T09:15:00Z"
    assert post.find(f"{MIB}access").text == "public"
    assert "no longer listed: /blogs/withdrawn" in xml and "reader failed - x: y" in xml


# ── the change log, on the local test database ─────────────────────────────


@pytest.fixture
def db(test_dsn):
    import psycopg

    with psycopg.connect(test_dsn, connect_timeout=10) as conn:
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute((ROOT / "contract" / "tables.sql").read_text(encoding="utf-8"))
        conn.commit()
        yield conn


def _one(path, content):
    return {"path": path, "family": "blog", "route": "/blogs/*", "access": "public",
            "content": content, "recorded": None}


def test_a_date_moves_on_a_change_and_only_then(db):
    first = sm.record(db, [_one("/blogs/a", "c1")], {"/blogs/*": "k1"})["/blogs/a"]
    assert first["code_updated"] is None  # no history before the first fingerprint
    db.execute(f"UPDATE {sm.TABLE} SET content_changed_at = content_changed_at - interval '1 day', "
               "first_listed_at = first_listed_at - interval '1 day'")
    same = sm.record(db, [_one("/blogs/a", "c1")], {"/blogs/*": "k1"})["/blogs/a"]
    assert same["content_updated"] < first["content_updated"]  # unchanged: the old date stays
    moved = sm.record(db, [_one("/blogs/a", "c2")], {"/blogs/*": "k2"})["/blogs/a"]
    assert moved["content_updated"] > same["content_updated"] and moved["code_updated"]
    assert moved["first_listed"] == same["first_listed"]


def test_a_newer_recorded_date_is_used_and_a_dropped_page_is_reported(db):
    old = dict(_one("/blogs/a", "c1"), recorded="2026-11-01T00:00:00Z")
    got = sm.record(db, [old, _one("/blogs/b", "c1")], {})
    assert got["/blogs/a"]["content_updated"] == "2026-11-01T00:00:00Z"  # its own date, not now
    db.execute(f"UPDATE {sm.TABLE} SET last_listed_at = last_listed_at - interval '1 hour'")
    sm.record(db, [_one("/blogs/a", "c1")], {})  # /blogs/b is no longer listed
    assert [(p, f) for p, f, _ in sm.removed(db)] == [("/blogs/b", "blog")]


# ── the route ──────────────────────────────────────────────────────────────


@pytest.fixture
def client(monkeypatch):
    from contextlib import contextmanager

    import psycopg

    from judge import app as app_module

    monkeypatch.setenv("INTERNAL_SITEMAP_KEY", KEY)
    monkeypatch.setenv("SITE_URL", "https://board.example")
    monkeypatch.setenv("API_TOKEN", "a-real-api-token")
    monkeypatch.setenv("ENVIRONMENT", "production")
    gate._reset_for_tests()

    @contextmanager
    def unmigrated():
        # The change log's table is not there: the list is served anyway.
        raise psycopg.errors.UndefinedTable("relation internal_sitemap_page does not exist")
        yield  # pragma: no cover

    monkeypatch.setattr(app_module, "_conn", unmigrated)
    monkeypatch.setattr(app_module, "_internal_sitemap_read", _read(fail={"trends"}))
    yield TestClient(app_module.app)
    gate._reset_for_tests()


def _no_index_no_store(r):
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "no-store, max-age=0"


@pytest.mark.parametrize("query", ["", "?key=", "?key=wrong"])
def test_no_key_or_a_wrong_one_is_401(client, query):
    r = client.get(f"/api/internal-sitemap{query}")
    assert r.status_code == 401
    _no_index_no_store(r)


def test_the_api_token_does_not_stand_in_for_the_key(client):
    r = client.get("/api/internal-sitemap", headers={"Authorization": "Bearer a-real-api-token"})
    assert r.status_code == 401


@pytest.mark.parametrize("unset", ["INTERNAL_SITEMAP_KEY", "SITE_URL"])
def test_an_unset_setting_is_503_and_named(client, monkeypatch, unset):
    monkeypatch.delenv(unset)
    r = client.get(f"/api/internal-sitemap?key={KEY}")
    assert r.status_code == 503 and unset in r.json()["detail"]
    _no_index_no_store(r)


@pytest.mark.parametrize("how", ["query", "header"])
def test_the_right_key_gets_the_sitemap_and_what_is_missing_is_said(client, how):
    r = (client.get(f"/api/internal-sitemap?key={KEY}") if how == "query"
         else client.get("/api/internal-sitemap", headers={"X-Internal-Sitemap-Key": KEY}))
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/xml")
    _no_index_no_store(r)
    assert r.headers["x-sitemap-incomplete"] == "trends"
    body = r.text
    assert "reader failed - trends" in body and "is not migrated" in body
    root = ET.fromstring(r.content)
    got = {u.find(f"{NS}loc").text: getattr(u.find(f"{NS}lastmod"), "text", None) for u in root}
    # Unmigrated: the content's own date where it has one, none otherwise.
    assert got["https://board.example/blogs/new-post"] == "2026-12-01T09:15:00Z"
    assert got["https://board.example/methodology"] is None
    assert not any("/ai-community/" in u for u in got)


def test_not_in_the_public_api_schema():
    from judge.app import app

    assert "/api/internal-sitemap" not in app.openapi()["paths"]
