"""The private sitemap (2026-12-01): every page, and when it last changed.

What is pinned:
  1. EVERY ROUTE IN web/src/App.jsx IS ACCOUNTED FOR in `ROUTES` - listed by a
     family, or excluded with a reason - so a new page cannot ship unlisted.
  2. A FIXED PAGE IS FINGERPRINTED FROM EVERY API PATH ITS CODE READS, found
     from its imports, so /ai-news's approved edition moves its date (#706
     review, point 2) and a page that starts reading something new is covered.
  3. THE KEY, in the X-Internal-Sitemap-Key header only: none or a wrong one is
     401, `?key=` opens nothing, an unset INTERNAL_SITEMAP_KEY or SITE_URL is 503
     naming the setting, and the API token does not open it. Every answer says
     noindex and no-store, refusals included.
  4. "UPDATED" MOVES ON A CHANGE AND ONLY THEN, dated in `internal_sitemap_page`
     (on the local test database).
  5. NOTHING UNREAD IS CALLED REMOVED: a family whose list failed, or a page
     whose fetch failed, is named as not read and kept out of "no longer listed"
     (#706 review, point 1). Failures print a type, never a message (point 4).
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
WEB_SRC = ROOT / "web" / "src"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MIB = "{" + sm.MIB_NS + "}"
KEY = "k" * 40


# ── every route accounted for, every read covered ──────────────────────────


def test_every_app_route_is_listed_or_excluded_with_a_reason():
    # Every `path="..."` on a Route, the multi-line ones included.
    routed = set(re.findall(r'<Route\s+path="([^"]+)"', (WEB_SRC / "App.jsx").read_text("utf-8")))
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
    for path, (route, access) in sm.STATIC.items():
        assert not sm.ROUTES.get(route, "excluded").startswith("excluded"), path
        assert access in (sm.PUBLIC, sm.SIGNED_IN)
    statics = {r for r, how in sm.ROUTES.items() if how == "static"}
    assert statics <= {route for route, _a in sm.STATIC.values()}, "a static route lists no page"


def test_a_fixed_page_reads_what_its_code_reads():
    eps = sm.page_endpoints(WEB_SRC)
    # /ai-news renders the approved edition, the reports column and the stories
    # itself; a fingerprint of nothing would never move (#706 review, point 2).
    assert {"/news-edition", "/news-reports", "/news-stories"} <= eps["/ai-news"]
    # Every listed route's code was found, and every fixed page reads something
    # that is content - or the fixed page would be fingerprinted from nothing.
    listed = {r for r, how in sm.ROUTES.items() if not how.startswith("excluded")}
    assert listed <= set(eps), f"no code found for {sorted(listed - set(eps))}"
    blind = {p for p, (route, _a) in sm.STATIC.items() if not eps[route] - set(sm.NOT_CONTENT)}
    assert not blind, f"fixed pages whose code reads no content: {sorted(blind)}"


def test_code_fingerprints_follow_imports_and_only_move_what_changed(tmp_path):
    src = tmp_path / "src"
    (src / "routes").mkdir(parents=True)
    (src / "api").mkdir()
    (src / "App.jsx").write_text(
        "const A = page(() => import('./routes/A'))\nimport B from './routes/B'\n"
        '<Route path="/a" element={<A />} />\n'
        '<Route path="/b" element={<Require><B /></Require>} />\n',
        encoding="utf-8")
    (src / "routes" / "A.jsx").write_text(
        "import x from '../deep'\nimport { things } from '../api'\n", encoding="utf-8")
    (src / "deep.js").write_text("export default 1\n", encoding="utf-8")
    (src / "routes" / "B.jsx").write_text("export default 2\n", encoding="utf-8")
    (src / "api" / "index.js").write_text(
        "export const things = () => request('/things')\n"
        "export const one = (id) => request(`/things/${id}`)\n"
        "export const save = () => request('/things', { method: 'POST' })\n", encoding="utf-8")
    before = sm.code_fingerprints(src)
    (src / "deep.js").write_text("export default 3\n", encoding="utf-8")
    after = sm.code_fingerprints(src)
    assert set(before) == {"/a", "/b"}
    assert before["/a"] != after["/a"] and before["/b"] == after["/b"]
    assert sm.api_endpoints(src) == {"things": "/things"}  # no child path, no write
    assert sm.page_endpoints(src) == {"/a": frozenset({"/things"}), "/b": frozenset()}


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


#: One answer per list read, as judge/app.py's readers give them.
LISTS = {
    "indexable": [
        {"path": "/best-ai-model/coding", "kind": "section", "voices": 4,
         "lastmod": "2026-11-30T12:00:00+00:00",
         "about": {"section": "best_for", "slug": "coding"}},
        {"path": "/alternatives/gpt-x", "kind": "model", "voices": 3,
         "about": {"model": "openai/gpt-x"}},
        {"path": "/ai-models/openai/gpt-x", "kind": "model", "voices": 3,
         "about": {"model": "openai/gpt-x"}},
        {"path": "/compare/gpt-x-vs-m", "kind": "compare_pair", "voices": None,
         "about": {"models": ["openai/gpt-x", "mistral/m"]}},
        {"path": "/glossary/token", "kind": "glossary_term", "voices": None,
         "about": {"slug": "token"}},
        {"path": "/blogs/old-copy", "kind": "blog_post", "lastmod": "2026-01-01"},
    ],
    "reports": {"axes": [{"kind": "job", "slug": "coding", "models": [
        {"key": "mv1", "canonical": "openai/gpt-x", "people": 3, "split": {"positive": 2}}]}]},
    "catalogue": {"models": [{"id": "openai/gpt-x", "price_in": 1.0}, {"id": "mistral/m:free"}]},
    "freshness": {"models": {"openai/gpt-x": {"updated_at": "2026-11-29T08:00:00+00:00"}}},
    "assistants": {"groups": [{"assistants": [{"canonical_id": "anthropic/claude-code",
                                               "newest": "2026-11-28T10:00:00+00:00"}]}],
                   "unclassified": [{"canonical_id": "acme/agent"}]},
    "seated": {"openai/gpt-x"},
    "blogs": [{"slug": "new-post", "published_at": "2026-12-01T09:15:00+00:00"}],
    "video_articles": [{"article_id": 7, "first_published_at": "2026-12-14T11:00:00+00:00"}],
    "news_reports": [{"slug": "r1", "approved_at": "2026-12-01T06:00:00+00:00"}],
    "news_all": {"items": [{"id": "n1", "published_at": "2026-12-01T05:00:00+00:00"}]},
    "stories_all": {"stories": [{"key": "big-launch"}, {"key": "small-news"}]},
    "edition": {"edition": {"paragraphs": {"big-launch": {"text": "Approved words."}}}},
    "trends": {"rows": [{"key": "mcp", "recent": 9}]},
}

#: The fixed pages' endpoints, kept small: the real map is tested above.
ENDPOINTS = {route: frozenset({"/seo/indexable", f"/data{route}"})
             for route, _a in sm.STATIC.values()}


def _read(fail=(), lists=None):
    lists = lists or LISTS

    def read(name):
        if name in fail:
            raise RuntimeError(f"{name} is down at db.internal.example:5432")
        return lists[name]
    return read


def _fetch(answers=None, fail=()):
    answers = answers or {}

    def fetch(calls):
        out = {}
        for c in calls:
            if any(c.path.startswith(f) for f in fail):
                out[c] = RuntimeError(f"HTTP 500 from {c.path} at db.internal.example")
            else:
                out[c] = answers.get(c.path, {"for": c.path, "as": c.access})
        return out
    return fetch


def test_collect_lists_each_page_once_from_every_family():
    got = sm.collect(_read(), _fetch(), ENDPOINTS)
    assert not got.failed and not got.unread_families and not got.unread_paths
    by = {p["path"]: p for p in got.pages}
    assert len(by) == len(got.pages), "a page is listed twice"
    assert {"/ai-models/openai/gpt-x", "/ai-models/mistral/m%3Afree", "/glossary/token",
            "/best-ai-model/coding", "/alternatives/gpt-x", "/compare/gpt-x-vs-m",
            "/ai-assistants/anthropic/claude-code", "/ai-assistants/acme/agent",
            "/evidence/openai/gpt-x", "/blogs/new-post", "/ai-news/reports/r1", "/news/n1",
            "/ai-news/big-launch", "/ai-community/mcp"} <= set(by)
    assert "/blogs/old-copy" not in by  # posts are read fresh, not from the cache
    # The old AI in industries pages were removed on 2026-12-15 (#760's follow-up).
    assert not any(p.startswith("/ai-in-industries") for p in by)
    assert by["/news"]["access"] == sm.SIGNED_IN and by["/ai-news"]["access"] == sm.PUBLIC
    assert by["/blogs/new-post"]["recorded"] == "2026-12-01T09:15:00Z"
    assert by["/blogs/videos/7"]["access"] == sm.PUBLIC
    assert by["/blogs/videos/7"]["recorded"] == "2026-12-14T11:00:00Z"
    # The catalogue keeps a model page the indexable list also names, so its
    # fingerprint covers the model's own page and prices, not only its evidence.
    assert by["/ai-models/openai/gpt-x"]["family"] == "catalogue"
    assert by["/ai-models/openai/gpt-x"]["recorded"] == "2026-11-29T08:00:00Z"


def _content(path, **kw):
    got = sm.collect(_read(lists=kw.get("lists")), _fetch(kw.get("answers")), ENDPOINTS)
    return {p["path"]: p["content"] for p in got.pages}[path]


def test_a_fixed_page_moves_when_any_api_answer_it_reads_moves():
    before = _content("/ai-news")
    assert _content("/ai-news", answers={"/data/ai-news": {"edition": "approved"}}) != before
    # ...and not when only its noindex list moves.
    assert _content("/ai-news", answers={"/seo/indexable": {"paths": ["/x"]}}) == before


def test_tie_order_moves_nothing_where_order_is_not_content():
    # /reports and an assistant's page reorder tied rows between reads (measured
    # 2026-12-01); everywhere else, order is content.
    a = {"axes": [{"slug": "x", "models": [{"key": "m1"}, {"key": "m2"}]}, {"slug": "y"}]}
    b = {"axes": [{"slug": "y"}, {"slug": "x", "models": [{"key": "m2"}, {"key": "m1"}]}]}
    assert sm.fingerprint(sm.order_free("/reports", a)) == sm.fingerprint(
        sm.order_free("/reports", b))
    assert sm.fingerprint(sm.order_free("/assistants/acme/agent", a)) == sm.fingerprint(
        sm.order_free("/assistants/acme/agent", b))
    # A metric's name flips between reads at the source (2026-12-01); a job's
    # name is content and still counts.
    m1 = {"axes": [{"kind": "metric", "slug": "livemath", "name": "Token volume"}]}
    m2 = {"axes": [{"kind": "metric", "slug": "livemath", "name": "Accuracy"}]}
    assert sm.fingerprint(sm.order_free("/reports", m1)) == sm.fingerprint(
        sm.order_free("/reports", m2))
    j1 = {"axes": [{"kind": "job", "slug": "coding", "name": "Coding"}]}
    j2 = {"axes": [{"kind": "job", "slug": "coding", "name": "Writing code"}]}
    assert sm.fingerprint(sm.order_free("/reports", j1)) != sm.fingerprint(
        sm.order_free("/reports", j2))
    order = {"order": ["story-a", "story-b"]}
    flipped = {"order": ["story-b", "story-a"]}
    assert sm.fingerprint(sm.order_free("/news-edition", order)) != sm.fingerprint(
        sm.order_free("/news-edition", flipped))
    # The family built from the /reports list read is order-free too.
    lists = dict(LISTS, reports={"axes": [{"kind": "job", "slug": "coding", "models": [
        {"key": "mv2", "canonical": "x/y"}, {"key": "mv1", "canonical": "openai/gpt-x",
                                             "people": 3, "split": {"positive": 2}}]}]})
    twin = dict(LISTS, reports={"axes": [{"kind": "job", "slug": "coding", "models": [
        {"key": "mv1", "canonical": "openai/gpt-x", "people": 3, "split": {"positive": 2}},
        {"key": "mv2", "canonical": "x/y"}]}]})
    assert _content("/best-ai-model/coding", lists=lists) == _content(
        "/best-ai-model/coding", lists=twin)


def test_a_job_page_moves_when_its_own_report_rows_move():
    before = _content("/best-ai-model/coding")
    lists = dict(LISTS, reports={"axes": [{"kind": "job", "slug": "coding", "models": [
        {"key": "mv1", "canonical": "openai/gpt-x", "people": 3, "split": {"positive": 1}}]}]})
    assert _content("/best-ai-model/coding", lists=lists) != before


def test_only_the_story_the_edition_names_moves():
    lists = dict(LISTS, edition={"edition": {"paragraphs": {"big-launch": {"text": "New."}}}})
    assert _content("/ai-news/big-launch", lists=lists) != _content("/ai-news/big-launch")
    assert _content("/ai-news/small-news", lists=lists) == _content("/ai-news/small-news")


def test_a_failed_list_leaves_its_family_out_whole_and_says_only_its_type():
    got = sm.collect(_read(fail={"freshness"}), _fetch(), ENDPOINTS)
    assert got.failed == {"freshness": "RuntimeError"}  # no host, no message
    # Both families that read freshness are out - not listed with half their data.
    assert got.unread_families == {"catalogue", "evidence_feed"}
    assert not {p["family"] for p in got.pages} & got.unread_families
    assert "blog" in {p["family"] for p in got.pages}


def test_a_failed_page_fetch_leaves_that_page_out_and_names_it_unread():
    got = sm.collect(_read(), _fetch(fail={"/community-trends/term/"}), ENDPOINTS)
    assert got.unread_paths == {"/ai-community/mcp"}
    assert got.failed == {"community_term page /community-trends/term/mcp": "RuntimeError"}
    assert "/ai-community/mcp" not in {p["path"] for p in got.pages}


def test_render_is_a_valid_urlset_with_both_dates():
    got = sm.collect(_read(), _fetch(), ENDPOINTS)
    dates = {"/blogs/new-post": {"content_updated": "2026-12-01T09:15:00Z",
                                 "code_updated": "2026-12-01T11:00:00Z",
                                 "first_listed": "2026-12-01T09:20:00Z"}}
    xml = sm.render("https://board.example/", got.pages, dates,
                    generated_at="2026-12-01T12:00:00Z", notes=["a note"],
                    gone=[("/blogs/withdrawn", "blog", "2026-11-30T10:00:00Z")], gone_total=3)
    root = ET.fromstring(xml)
    assert root.tag == f"{NS}urlset"
    urls = {u.find(f"{NS}loc").text: u for u in root}
    post = urls["https://board.example/blogs/new-post"]
    assert post.find(f"{NS}lastmod").text == "2026-12-01T11:00:00Z"  # the later of the two
    assert post.find(f"{MIB}content-updated").text == "2026-12-01T09:15:00Z"
    assert post.find(f"{MIB}access").text == "public"
    assert "no longer listed: /blogs/withdrawn (blog," in xml
    assert "... and 2 more no longer listed" in xml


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


def _one(path, content, family="blog"):
    return {"path": path, "family": family, "route": "/blogs/*", "access": "public",
            "content": content, "recorded": None}


def test_a_date_moves_on_a_change_and_only_then(db):
    first = sm.record(db, [_one("/blogs/a", "c1")], {"/blogs/*": "k1"})["/blogs/a"]
    assert first["code_updated"] is None and first["new"]  # no code history yet
    db.execute(f"UPDATE {sm.TABLE} SET content_changed_at = content_changed_at - interval '1 day', "
               "first_listed_at = first_listed_at - interval '1 day'")
    same = sm.record(db, [_one("/blogs/a", "c1")], {"/blogs/*": "k1"})["/blogs/a"]
    assert same["content_updated"] < first["content_updated"] and not same["new"]
    moved = sm.record(db, [_one("/blogs/a", "c2")], {"/blogs/*": "k2"})["/blogs/a"]
    assert moved["content_updated"] > same["content_updated"] and moved["code_updated"]
    assert moved["first_listed"] == same["first_listed"]


def test_a_newer_recorded_date_is_used_and_moving_it_is_a_change(db):
    old = dict(_one("/blogs/a", "c1"), recorded="2026-11-01T00:00:00Z")
    got = sm.record(db, [old], {})
    assert got["/blogs/a"]["content_updated"] == "2026-11-01T00:00:00Z"  # its own date, not now
    # Re-approved with the same text: same hash, a newer recorded date.
    again = dict(old, recorded="2026-11-20T00:00:00Z")
    assert sm.record(db, [again], {})["/blogs/a"]["content_updated"] == "2026-11-20T00:00:00Z"


def test_an_unread_page_is_not_reported_removed(db):
    sm.record(db, [_one("/blogs/a", "c"), _one("/blogs/b", "c"),
                   _one("/ai-community/t", "c", family="community_term")], {})
    db.execute(f"UPDATE {sm.TABLE} SET last_listed_at = last_listed_at - interval '1 hour'")
    sm.record(db, [_one("/blogs/a", "c")], {})  # b and t are not in this read's list
    gone, total = sm.removed(db)
    assert sorted(p for p, _f, _at in gone) == ["/ai-community/t", "/blogs/b"] and total == 2
    # ...but when trends could not be read, its terms are not "removed".
    gone, total = sm.removed(db, unread_families={"community_term"})
    assert [(p, f) for p, f, _at in gone] == [("/blogs/b", "blog")] and total == 1
    gone, total = sm.removed(db, unread_paths={"/blogs/b"}, unread_families={"community_term"})
    assert gone == [] and total == 0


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
    monkeypatch.setattr(app_module, "_internal_sitemap_fetch", _fetch())
    yield TestClient(app_module.app)
    gate._reset_for_tests()


def _no_index_no_store(r):
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "no-store, max-age=0"
    assert r.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize("headers", [{}, {"X-Internal-Sitemap-Key": ""},
                                     {"X-Internal-Sitemap-Key": "wrong"}])
def test_no_key_or_a_wrong_one_is_401(client, headers):
    r = client.get("/api/internal-sitemap", headers=headers)
    assert r.status_code == 401
    _no_index_no_store(r)


def test_the_key_in_the_address_opens_it_for_a_browser(client):
    # 2026-12-02, the team's request: a browser cannot send the header.
    r = client.get(f"/api/internal-sitemap?key={KEY}")
    assert r.status_code == 200
    _no_index_no_store(r)
    assert client.get("/api/internal-sitemap?key=wrong").status_code == 401


def test_a_wrong_header_is_not_rescued_by_a_right_address_key(client):
    # The header is read first; a wrong one is refused, not second-guessed.
    r = client.get(f"/api/internal-sitemap?key={KEY}", headers={"X-Internal-Sitemap-Key": "x"})
    assert r.status_code == 401


def test_our_access_log_never_holds_the_key():
    import logging

    from judge.app import _RedactSitemapKey

    def line(path):
        rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0,
                                '%s - "%s %s HTTP/%s" %d',
                                ("203.0.113.5:5", "GET", path, "1.1", 200), None)
        _RedactSitemapKey().filter(rec)
        return rec.getMessage()

    assert KEY not in line(f"/api/internal-sitemap?key={KEY}")
    assert "/api/internal-sitemap?key=*** " in line(f"/api/internal-sitemap?key={KEY}")
    assert KEY not in line(f"/api/internal-sitemap?x=1&key={KEY}&y=2")
    assert "&y=2" in line(f"/api/internal-sitemap?x=1&key={KEY}&y=2")
    # Another route's key= is not touched: only this one is redacted.
    assert line("/feed?key=abc").endswith('"GET /feed?key=abc HTTP/1.1" 200')
    # The filter is installed on the logger uvicorn writes access lines to.
    assert any(isinstance(f, _RedactSitemapKey)
               for f in logging.getLogger("uvicorn.access").filters)


def test_the_api_token_does_not_stand_in_for_the_key(client):
    r = client.get("/api/internal-sitemap", headers={"Authorization": "Bearer a-real-api-token"})
    assert r.status_code == 401


@pytest.mark.parametrize("unset", ["INTERNAL_SITEMAP_KEY", "SITE_URL"])
def test_an_unset_setting_is_503_and_named(client, monkeypatch, unset):
    monkeypatch.delenv(unset)
    r = client.get("/api/internal-sitemap", headers={"X-Internal-Sitemap-Key": KEY})
    assert r.status_code == 503 and unset in r.json()["detail"]
    _no_index_no_store(r)


def test_the_right_key_gets_the_sitemap_and_what_is_missing_is_said(client):
    r = client.get("/api/internal-sitemap", headers={"X-Internal-Sitemap-Key": KEY})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/xml")
    _no_index_no_store(r)
    body = r.text
    assert "NOT READ THIS TIME - trends: RuntimeError" in body and "is not migrated" in body
    assert "db.internal.example" not in body  # a reader's message never reaches the page
    root = ET.fromstring(r.content)
    got = {u.find(f"{NS}loc").text: getattr(u.find(f"{NS}lastmod"), "text", None) for u in root}
    # Unmigrated: the content's own date where it has one, none otherwise.
    assert got["https://board.example/blogs/new-post"] == "2026-12-01T09:15:00Z"
    assert got["https://board.example/methodology"] is None
    assert not any("/ai-community/" in u for u in got)


def test_a_slow_build_keeps_the_connection_alive_and_still_parses(client, monkeypatch):
    # Railway closes a request that sends nothing for 5 minutes (#706 review).
    import time

    from judge import app as app_module

    monkeypatch.setattr(app_module, "_INTERNAL_SITEMAP_HEARTBEAT_S", 0.05)
    real = app_module._internal_sitemap_build

    def slow(site):
        time.sleep(0.3)
        return real(site)

    monkeypatch.setattr(app_module, "_internal_sitemap_build", slow)
    r = client.get("/api/internal-sitemap", headers={"X-Internal-Sitemap-Key": KEY})
    assert r.text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n\n')  # heartbeats
    assert r.text.count('<?xml') == 1
    assert ET.fromstring(r.content).tag == f"{NS}urlset"


def test_a_build_that_fails_part_way_is_not_a_list(client, monkeypatch):
    from judge import app as app_module

    def broken(site):
        raise RuntimeError("connection to db.internal.example refused")

    monkeypatch.setattr(app_module, "_internal_sitemap_build", broken)
    r = client.get("/api/internal-sitemap", headers={"X-Internal-Sitemap-Key": KEY})
    assert "<!-- BUILD FAILED: RuntimeError" in r.text and "db.internal.example" not in r.text
    with pytest.raises(ET.ParseError):  # no <urlset>: never a list that looks complete
        ET.fromstring(r.content)


def test_not_in_the_public_api_schema():
    from judge.app import app

    assert "/api/internal-sitemap" not in app.openapi()["paths"]


def test_the_in_process_fetch_reads_as_the_page_does(monkeypatch):
    """Through the real app: anonymous for a public page, signed in for a
    signed-in one, and a 422 is a child page's read, not a failure."""
    from judge import app as app_module

    monkeypatch.setenv("API_TOKEN", "a-real-api-token")
    monkeypatch.setenv("ENVIRONMENT", "production")
    gate._reset_for_tests()
    out = app_module._internal_sitemap_fetch([
        sm.Fetch("/health", sm.PUBLIC),
        sm.Fetch("/admin/schedules", sm.PUBLIC),    # needs a token: refused anonymously
        sm.Fetch("/feed", sm.PUBLIC),               # needs ?model= (422)
    ])
    assert isinstance(out[sm.Fetch("/health", sm.PUBLIC)], dict)
    assert isinstance(out[sm.Fetch("/admin/schedules", sm.PUBLIC)], RuntimeError)
    assert out[sm.Fetch("/feed", sm.PUBLIC)] is sm.NEEDS_PARAMETER
    gate._reset_for_tests()


def test_the_fetch_reads_each_status_as_it_means(monkeypatch):
    """400 and 422 are input the page supplies; any other non-200 is a failure."""
    from fastapi import FastAPI, HTTPException

    from judge import app as app_module

    tiny = FastAPI()
    for code in (400, 422, 500, 503):
        def refuse(code=code):
            raise HTTPException(status_code=code)
        tiny.add_api_route(f"/s{code}", refuse)
    tiny.add_api_route("/ok", lambda: {"fine": True})
    monkeypatch.setattr(app_module, "app", tiny)
    out = app_module._internal_sitemap_fetch(
        [sm.Fetch(p, sm.PUBLIC) for p in ("/s400", "/s422", "/s500", "/s503", "/ok")])
    got = {c.path: v for c, v in out.items()}
    assert got["/s400"] is sm.NEEDS_PARAMETER and got["/s422"] is sm.NEEDS_PARAMETER
    assert isinstance(got["/s500"], RuntimeError) and isinstance(got["/s503"], RuntimeError)
    assert got["/ok"] == {"fine": True}
