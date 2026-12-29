"""The latest discussions page (/ai-discussions; PROPOSED 2026-12-21,
feat/public-discussions).

Pins what Parvathi's #811 review asked to be pinned:
  - the public read never selects the selection's reason, the post's excerpt
    or its importance, and no browser-read text reaches any public field
    (condition 3: by the SQL, and by every key and value of the payload);
  - the feeds' state is in the payload from the first day (condition 2);
  - a struck or withdrawn post leaves the public read at once (condition 5),
    and the public reads are cleared by any API write (the page cache).
And the contract's own rules: every key required, the two contracts agree,
the daily cap, the age limit, and a withdrawal needs its reason.
"""
from __future__ import annotations

import dataclasses
import json
import pathlib
import sys
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
import yaml
from starlette.requests import Request

from judge import feed_discussions as fd
from judge import gate

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
MIGRATIONS = [ROOT / "contract" / "migrations" / name for name in (
    "20261221T1600_feed_discussion.sql", "20261221T1900_feed_discussion_dailydev.sql")]
NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)

from collect.browser_feeds import discussions as cd  # noqa: E402

#: Marker strings put in the admin-only fields: none may appear in a payload.
SECRET_REASON = "REASON-ONLY-FOR-ADMIN-7f3a"
SECRET_EXCERPT = "EXCERPT-READ-BY-THE-BROWSER-91c2"

#: Every key a public payload may carry, at any depth.
PUBLIC_KEYS = {"items", "not_shown", "window_days", "counts", "feeds", "held_until",
               "platform", "time", "time_is", "last_pushed_at", "form", "embed", "status_id",
               "post_id", "title", "author", "source_name", "url", "source_url", "picked",
               "selected", "read",
               "days", "last_read_at", "stale", "stale_after_hours"}


def _keys(v, out=None):
    out = set() if out is None else out
    if isinstance(v, dict):
        for k, x in v.items():
            out.add(k)
            _keys(x, out)
    elif isinstance(v, list):
        for x in v:
            _keys(x, out)
    return out


# ------------------------------------------------------------------ contract

def _write(tmp_path, feed: dict, pub: dict):
    a, b = tmp_path / "feed_discussions.yaml", tmp_path / "publication.yaml"
    a.write_text(yaml.safe_dump(feed), encoding="utf-8")
    b.write_text(yaml.safe_dump({"discussions_page": pub}), encoding="utf-8")
    return a, b


def _real():
    feed = yaml.safe_load(fd.CONTRACT.read_text(encoding="utf-8"))
    pub = yaml.safe_load(fd.PUBLICATION.read_text(encoding="utf-8"))["discussions_page"]
    return feed, pub


def test_the_real_contracts_load_and_agree():
    cfg = fd.load()
    assert cfg.platforms == {"x": "embed", "reddit": "embed", "substack": "rss",
                             "github": "rest_api", "dailydev": "dailydev_api"}
    assert (cfg.daily_cap, cfg.max_age_days, cfg.window_days) == (10, 3, 14)
    # 6 a UTC day is 186 in a 31-day month: under daily.dev's free 200
    assert cfg.dailydev_requests_per_day * 31 < 200


@pytest.mark.parametrize("key", ["max_age_days", "daily_cap", "window_days", "counts_days",
                                 "feeds_stale_after_hours", "home_rail_count",
                                 "review_after_days", "dailydev_requests_per_day",
                                 "platforms", "shown_time"])
def test_every_key_is_required(tmp_path, key):
    feed, pub = _real()
    del feed[key]
    with pytest.raises(fd.NotConfigured, match=key):
        fd.load(*_write(tmp_path, feed, pub))


def test_the_hold_is_required_and_null_means_launched(tmp_path):
    """#817 review: launch waits for a contact address. An absent key is not
    'launched' (rule 6); only an explicit null is."""
    feed, pub = _real()
    assert fd.load().held_until is None  # launched (PROPOSED 2026-12-22)
    del pub["held_until"]
    with pytest.raises(fd.NotConfigured, match="held_until"):
        fd.load(*_write(tmp_path, feed, pub))
    feed, pub = _real()
    assert fd.load(*_write(tmp_path, feed, {**pub, "held_until": None})).held_until is None


def test_the_launched_page_is_in_the_community_menu_and_still_noindex():
    """Launched (held_until null, PROPOSED 2026-12-22): both Community menus link
    it, and its head still asks not to be listed - out of contract/indexing.yaml's
    `always` list like /ai-community, decided separately (publication.yaml says so).
    Were the key set again, the page must leave the menus: the held branch below."""
    pages = (ROOT / "web" / "src" / "seo" / "pages.js").read_text(encoding="utf-8")
    head = pages.split("export function feedDiscussionsHead()", 1)[1].split("\n}\n", 1)[0]
    assert "noindex: true" in head
    menus = ("components/Nav.jsx", "design/chrome/Masthead.jsx")
    linked = {f: "/ai-discussions" in (ROOT / "web" / "src" / f).read_text(encoding="utf-8")
              for f in menus}
    if fd.load().held_until:
        assert not any(linked.values()), linked
    else:
        assert all(linked.values()), linked


@pytest.mark.parametrize("change, match", [
    (lambda f, p: p.update(prerender_posts=True), "prerender_posts"),
    (lambda f, p: p.update(prerender_posts=0), "prerender_posts"),
    (lambda f, p: p.update(embeds_load="on_render"), "embeds_load"),
    (lambda f, p: p.update(embed_only=["x"]), "reddit is shown by embed"),
    (lambda f, p: p.update(held=["bluesky", "github"]), "github is held"),
    (lambda f, p: f["platforms"].update(substack="embed"), "substack is shown by embed"),
    (lambda f, p: f["platforms"].update(medium="rss"), "not one the table takes"),
    # daily.dev's API takes only daily.dev ids, and daily.dev has no other source
    (lambda f, p: f["platforms"].update(dailydev="rss"), "source of dailydev posts only"),
    (lambda f, p: f["platforms"].update(github="dailydev_api"), "source of dailydev posts only"),
    (lambda f, p: p.update(official_source_only=["substack", "github"]),
     "dailydev is shown from its official source"),
    (lambda f, p: f.update(daily_cap=0), "daily_cap"),
    # Reddit's own time is known only from the browser read (#817 review)
    (lambda f, p: f["shown_time"].update(reddit="posted"), "comes only from the browser read"),
    (lambda f, p: f["shown_time"].pop("github"), "shown_time must name exactly"),
    (lambda f, p: f["shown_time"].update(x="when"), "shown_time.x must be one of"),
    (lambda f, p: p.update(held_until=""), "held_until must be null"),
])
def test_the_two_contracts_must_agree(tmp_path, change, match):
    feed, pub = _real()
    change(feed, pub)
    with pytest.raises(fd.NotConfigured, match=match):
        fd.load(*_write(tmp_path, feed, pub))


# --------------------------------------------------------- the public read

def test_the_public_read_selects_no_admin_only_column():
    assert not set(fd.PUBLIC_COLUMNS) & set(fd.ADMIN_ONLY_COLUMNS)
    for col in fd.ADMIN_ONLY_COLUMNS:
        assert col not in fd._PUBLIC_SQL


def test_an_embed_is_built_from_the_id_alone_and_carries_no_link():
    cfg = fd.load()
    picked = NOW + timedelta(hours=1)
    x = fd.public_item(cfg, {"platform": "x", "post_id": "2134601995743068667",
                             "url": "https://x.com/someone/status/2134601995743068667",
                             "posted_at": NOW, "decided_at": picked})
    assert x == {"platform": "x", "time": NOW.isoformat(), "time_is": "posted", "form": "embed",
                 "embed": {"platform": "x", "status_id": "2134601995743068667"}}
    r = fd.public_item(cfg, {"platform": "reddit", "post_id": "t3_1ymeogt",
                             "url": "https://www.reddit.com/r/Some/comments/1ymeogt/a/",
                             "posted_at": NOW, "decided_at": picked})
    assert r["embed"] == {"platform": "reddit", "post_id": "1ymeogt"}
    assert "url" not in x and "url" not in r
    assert fd.public_item(cfg, {"platform": "x", "post_id": "not-an-id", "url": "https://x",
                                "posted_at": NOW, "decided_at": picked}) is None


def test_a_reddit_row_shows_its_pick_day_never_the_browser_read_time():
    """#817 review: the browser read chooses WHICH posts and never WHAT is shown,
    and Reddit's post time is known only from the browser read."""
    cfg = fd.load()
    read_time, picked = NOW - timedelta(hours=7), NOW
    r = fd.public_item(cfg, {"platform": "reddit", "post_id": "t3_1ymeogt", "url": None,
                             "posted_at": read_time, "decided_at": picked})
    assert (r["time"], r["time_is"]) == (picked.isoformat(), "picked")
    assert read_time.isoformat() not in json.dumps(r)


def test_a_github_row_is_its_pick_day_with_last_pushed_beside_it():
    """#817 review: a repository's `pushed_at` is not when the post was written,
    so the row is dated and ordered by its pick, and says "last pushed"."""
    cfg = fd.load()
    pushed = NOW - timedelta(days=2)
    g = fd.public_item(cfg, {"platform": "github", "post_id": "o/r", "url": "https://github.com/o/r",
                             "posted_at": pushed, "decided_at": NOW, "official_title": "o/r",
                             "official_author": "o", "official_source_name": "GitHub"})
    assert (g["time"], g["time_is"], g["last_pushed_at"]) == (
        NOW.isoformat(), "picked", pushed.isoformat())


def test_an_official_post_needs_all_four_fields():
    cfg = fd.load()
    row = {"platform": "substack", "post_id": "p", "url": "https://a.substack.com/p/b",
           "posted_at": NOW, "decided_at": NOW, "official_title": "T", "official_author": "A",
           "official_source_name": "Pub"}
    assert fd.public_item(cfg, row)["form"] == "official"
    for k in ("official_title", "official_author", "official_source_name", "url"):
        assert fd.public_item(cfg, {**row, k: None}) is None
    assert fd.public_item(cfg, {**row, "url": "http://a.substack.com/p/b"}) is None


def test_the_build_never_saves_a_picked_post_into_a_page():
    """#811, condition 5: the saved HTML of /ai-discussions and of the home page
    carries no post, so a strike needs no build (web/prerender.js)."""
    src = (ROOT / "web" / "prerender.js").read_text(encoding="utf-8")
    assert "const LIVE_ONLY_READS = ['/feed-discussions']" in src
    assert "if (isApi(url) && isLiveOnly(url))" in src
    assert src.index("isLiveOnly(url))") < src.index("const r = await fetchOnce(url)")
    pub = yaml.safe_load(fd.PUBLICATION.read_text(encoding="utf-8"))["discussions_page"]
    assert pub["prerender_posts"] is False


def test_the_public_reads_are_kept_and_cleared_by_any_api_write():
    cache = yaml.safe_load((ROOT / "contract" / "page_cache.yaml").read_text(encoding="utf-8"))
    assert cache["paths"]["/feed-discussions"] == "keep"
    assert cache["paths"]["/feed-discussions/rail"] == "keep"


def test_the_routes_are_public_or_signed_in_as_intended():
    def req(method, path):
        return Request({"type": "http", "method": method, "path": path, "query_string": b"",
                        "headers": []})
    assert gate.is_public_read(req("GET", "/feed-discussions"))
    assert gate.is_public_read(req("GET", "/feed-discussions/rail"))
    assert not gate.is_public_read(req("GET", "/admin/feed-discussions"))
    assert not gate.is_public_write(req("POST", "/admin/feed-discussions/decisions"))


# ------------------------------------------------- the feeds' machine (no DB)

def _rec(sid, started, posts):
    return {"session_id": sid, "started_at": started, "outcome": "ok", "posts": posts}


def _post(pid, url, status="SELECTED", **kw):
    return {"post_id": pid, "url": url, "selection": {"status": status, "reason": SECRET_REASON,
                                                      "importance": 20.0},
            "text": SECRET_EXCERPT * 20, **kw}


def test_an_x_post_time_comes_from_its_id():
    t = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    pid = (int(t.timestamp() * 1000) - cd.X_EPOCH_MS) << 22
    assert cd.x_posted_at(str(pid)) == t
    assert cd.x_posted_at("abc") is None


def test_candidates_are_selected_young_unpromoted_and_the_newest_reading_wins():
    t = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    pid = str((int(t.timestamp() * 1000) - cd.X_EPOCH_MS) << 22)
    url = f"https://x.com/a/status/{pid}"
    recs = [
        _rec("x-old", "2026-12-10T09:00:00+00:00", [_post("1", "https://x.com/a/status/1")]),
        _rec("x-1", "2026-12-20T09:00:00+00:00", [
            _post(pid, url), _post("2", "https://x.com/a/status/2", status="SKIPPED"),
            _post("3", "https://x.com/a/status/3", promoted=True)]),
        _rec("x-2", "2026-12-21T08:00:00+00:00", [_post(pid, url)]),
    ]
    rows = cd.candidates(recs, "x", "embed", max_age_days=3, now=NOW, sources=None)
    assert [(r["post_id"], r["session_id"], r["state"]) for r in rows] == [(pid, "x-2",
                                                                            "candidate")]
    assert rows[0]["posted_at"] == t and rows[0]["posted_at_from"] == "x_post_id"
    assert len(rows[0]["candidate_excerpt"]) == 280
    s = cd.sessions(recs, "x")
    assert [(x["posts_read"], x["posts_selected"]) for x in s] == [(1, 1), (2, 1), (1, 1)]


def test_a_reddit_post_with_no_time_has_no_official_source():
    recs = [_rec("r-1", "2026-12-21T08:00:00+00:00", [
        _post("t3_abc", "https://www.reddit.com/r/A/comments/abc/x/")])]
    (row,) = cd.candidates(recs, "reddit", "embed", max_age_days=3, now=NOW, sources=None)
    assert row["state"] == "no_official_source"
    assert row["no_source_reason"] == "the post's own time is not known"


class _Resp:
    def __init__(self, status=200, content=b"", data=None):
        self.status_code, self.content, self._data = status, content, data
        self.is_redirect = False

    def json(self):
        return self._data


class _Client:
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def get(self, url, headers=None, follow_redirects=False):
        self.asked.append(url)
        return self.answers[url]


class _Gate:
    def __init__(self, refuse=()):
        self.refuse = set(refuse)

    def allows(self, url):
        class D:
            allowed = not any(url.startswith(r) for r in self.refuse)
            reason = "disallowed"
        return D()


RSS = b"""<?xml version="1.0"?><rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
<title>The Pub</title>
<item><title>On agents</title><link>https://pub.substack.com/p/on-agents</link>
<dc:creator>Writer</dc:creator><pubDate>Sat, 20 Dec 2026 10:00:00 GMT</pubDate></item>
</channel></rss>"""


def test_a_substack_post_takes_its_fields_from_the_publications_rss():
    client = _Client({"https://pub.substack.com/feed": _Resp(content=RSS)})
    src = cd.Sources(client, _Gate(), clock=lambda: NOW)
    got, why = src.substack({"url": "https://pub.substack.com/p/on-agents?utm=x", "kind": "post"})
    assert why is None
    assert (got["official_title"], got["official_author"], got["official_source_name"]) == (
        "On agents", "Writer", "The Pub")
    assert got["posted_at"] == datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    assert src.substack({"url": "https://pub.substack.com/p/other", "kind": "post"}) == (
        None, "the publication's RSS feed does not hold this post")
    assert src.substack({"url": "https://substack.com/@a/note/c-1", "kind": "note"})[1] == (
        "a Substack note has no RSS entry")
    assert client.asked == ["https://pub.substack.com/feed"]  # one read per feed


def test_robots_refusal_is_the_reason_and_nothing_is_fetched():
    client = _Client({})
    src = cd.Sources(client, _Gate(refuse=["https://pub.substack.com"]))
    got, why = src.substack({"url": "https://pub.substack.com/p/on-agents", "kind": "post"})
    assert got is None and why.startswith("robots.txt:") and client.asked == []


def test_a_github_repository_takes_its_fields_from_the_rest_api():
    data = {"full_name": "o/r", "owner": {"login": "o"}, "html_url": "https://github.com/o/r",
            "pushed_at": "2026-12-20T01:00:00Z", "description": "never shown"}
    client = _Client({"https://api.github.com/repos/o/r": _Resp(data=data)})
    got, why = cd.Sources(client, _Gate(), clock=lambda: NOW).github(
        {"url": "https://github.com/o/r"})
    assert why is None and got["official_title"] == "o/r" and got["official_author"] == "o"
    assert "never shown" not in json.dumps(got, default=str)
    assert cd.Sources(client, _Gate()).github({"url": "https://github.com/o/r/releases"})[1] == (
        "not a repository link")


# daily.dev (PROPOSED 2026-12-21, feat/discussions-dailydev): its Public API,
# one request per post ever, a daily budget, nothing taken from the browser read.

DD_POST = {"data": {
    "id": "rGFBvQEpj", "title": "A llama.cpp flag made a model faster",
    "url": "https://publisher.example/article", "summary": "never shown",
    "commentsPermalink": "https://daily.dev/posts/a-flag-rgfbvqepj",
    "createdAt": "2026-12-20T15:31:53.538Z", "type": "article",
    "source": {"id": "pub", "name": "The Publisher"}, "author": None, "numUpvotes": 57}}


class _DDClient(_Client):
    """Records each request's headers, to check the token and the redirect rule."""

    def __init__(self, answers):
        super().__init__(answers)
        self.headers, self.redirects = [], []

    def get(self, url, headers=None, follow_redirects=False):
        self.headers.append(headers or {})
        self.redirects.append(follow_redirects)
        return super().get(url, headers, follow_redirects)


def _dd(tmp_path, answers, *, per_day=6, token="tok-test", clock=lambda: NOW):
    client = _DDClient(answers)
    # robots.txt is refused for everything: daily.dev's API is not asked of it
    src = cd.Sources(client, _Gate(refuse=["https://"]), dailydev_token=token, clock=clock)
    src.dailydev_budget(per_day, cd.dailydev_store(tmp_path), 14)
    return src, client


def _dd_post(pid="rGFBvQEpj", seen="2026-12-20T15:31:53Z", importance=20.0):
    return {"post_id": pid, "url": f"https://daily.dev/posts/x-{pid.lower()}", "created_at": seen,
            "selection": {"status": "SELECTED", "reason": SECRET_REASON, "importance": importance},
            "text": SECRET_EXCERPT}


def test_a_dailydev_post_takes_its_fields_from_its_api_once(tmp_path):
    url = cd.DAILYDEV_API + "rGFBvQEpj"
    src, client = _dd(tmp_path, {url: _Resp(data=DD_POST)})
    got, why = src.dailydev(_dd_post())
    assert why is None
    assert (got["official_title"], got["official_source_name"], got["official_author"]) == (
        "A llama.cpp flag made a model faster", "The Publisher", None)
    assert got["url"] == "https://daily.dev/posts/a-flag-rgfbvqepj"
    assert got["official_source_url"] == "https://publisher.example/article"  # the original
    assert got["posted_at"] == datetime(2026, 12, 20, 15, 31, 53, 538000, tzinfo=UTC)
    assert got["posted_at_from"] == "dailydev_api"
    assert "never shown" not in json.dumps(got, default=str)
    assert client.headers[0]["Authorization"] == "Bearer tok-test"
    assert client.redirects == [False], "a redirect would carry the token off the host"
    # asked once, ever: a later sync (a new Sources) reads the kept answer
    src2, client2 = _dd(tmp_path, {})
    got2, why2 = src2.dailydev(_dd_post())
    assert why2 is None and got2 == got and client2.asked == []
    assert "tok-test" not in cd.dailydev_store(tmp_path).read_text(encoding="utf-8")


def test_a_dailydev_author_is_kept_only_when_the_api_names_one(tmp_path):
    named = {"data": {**DD_POST["data"], "author": {"name": "A Writer", "id": "u1"}}}
    src, _ = _dd(tmp_path, {cd.DAILYDEV_API + "rGFBvQEpj": _Resp(data=named)})
    assert src.dailydev(_dd_post())[0]["official_author"] == "A Writer"


LACKS = "daily.dev's API answer lacks: "


# The reason names exactly the checks that failed, and whether the value was
# missing or of the wrong form: the answer is not kept (no standing copy), so
# this reason is all anyone can later read of why a post was not shown.
@pytest.mark.parametrize("change, why", [
    (lambda d: d.pop("title"), "title"),
    (lambda d: d.update(source=None), "source name"),
    (lambda d: d.update(createdAt="2026-12-20T15:31:53"),  # no zone
     "time (createdAt missing or unreadable)"),
    (lambda d: d.update(commentsPermalink="https://elsewhere.example/p"),
     "daily.dev link (not a daily.dev post link)"),
    (lambda d: d.pop("commentsPermalink"), "daily.dev link (missing)"),
    # daily.dev's terms: shown only with a link to the original source
    (lambda d: d.pop("url"), "original link (missing)"),
    (lambda d: d.update(url="http://publisher.example/article"), "original link (not https)"),
    (lambda d: (d.pop("title"), d.pop("url")), "title, original link (missing)"),
])
def test_a_dailydev_answer_missing_a_field_is_no_official_source(tmp_path, change, why):
    data = json.loads(json.dumps(DD_POST))
    change(data["data"])
    src, _ = _dd(tmp_path, {cd.DAILYDEV_API + "rGFBvQEpj": _Resp(data=data)})
    got, reason = src.dailydev(_dd_post())
    assert got is None and reason == LACKS + why


def test_dailydev_refuses_without_its_budget_its_token_or_a_real_id(tmp_path):
    client = _DDClient({})
    src = cd.Sources(client, _Gate(), dailydev_token="tok-test")
    assert "budget was not set" in src.dailydev(_dd_post())[1]  # no default (rule 12)
    src, client = _dd(tmp_path, {}, token=None)
    assert "no daily.dev token" in src.dailydev(_dd_post())[1]
    assert src.dailydev(_dd_post(pid="a/b"))[1] == "not a daily.dev post id"
    assert client.asked == []
    with pytest.raises(ValueError):
        cd.Sources(client, _Gate()).dailydev_budget(0, tmp_path / "s.json", 14)
    with pytest.raises(ValueError, match="window_days"):
        cd.Sources(client, _Gate()).dailydev_budget(6, tmp_path / "s.json", 0)


class _LeakyClient(_DDClient):
    """A failed request whose error text and log line carry the token, as a
    client library's might (#823 review: the token must not reach a log line or
    an error message)."""

    def get(self, url, headers=None, follow_redirects=False):
        self.headers.append(headers or {})
        import logging
        logging.getLogger("httpx").debug("request headers %s", headers)
        raise RuntimeError(f"connection failed while sending {headers}")


def test_a_failed_dailydev_request_never_carries_the_token_into_a_reason_or_log(tmp_path, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    client = _LeakyClient({})
    src = cd.Sources(client, _Gate(refuse=["https://"]), dailydev_token="tok-secret-xyz",
                     clock=lambda: NOW)
    src.dailydev_budget(6, cd.dailydev_store(tmp_path), 14)
    got, why = src.dailydev(_dd_post())
    assert got is None and why == "daily.dev's API could not be read: RuntimeError"
    assert client.headers[0]["Authorization"] == "Bearer tok-secret-xyz"  # it was sent
    # Only the error's TYPE is recorded, never its text; nothing this module
    # logs names the token (the client's own debug line is the client's).
    ours = [r for r in caplog.records if r.name.startswith("collect")]
    assert all("tok-secret-xyz" not in r.getMessage() for r in ours)
    assert "tok-secret-xyz" not in why
    store = cd.dailydev_store(tmp_path)
    assert not store.exists() or "tok-secret-xyz" not in store.read_text(encoding="utf-8")


def test_dailydev_spends_at_most_the_daily_budget_and_keeps_only_final_answers(tmp_path):
    api = cd.DAILYDEV_API
    answers = {api + "aaaa1": _Resp(status=404), api + "bbbb2": _Resp(status=429),
               api + "cccc3": _Resp(data=DD_POST)}
    src, client = _dd(tmp_path, answers, per_day=2)
    assert src.dailydev(_dd_post("aaaa1"))[1] == "daily.dev has no such post"
    assert src.dailydev(_dd_post("bbbb2"))[1] == "daily.dev's API answered 429"
    assert "today's 2 daily.dev requests are used" in src.dailydev(_dd_post("cccc3"))[1]
    assert client.asked == [api + "aaaa1", api + "bbbb2"]
    # the next UTC day: the 404 is kept and never asked again; the 429 is
    tomorrow = lambda: NOW + timedelta(days=1)  # noqa: E731
    src, client = _dd(tmp_path, answers, per_day=2, clock=tomorrow)
    assert src.dailydev(_dd_post("aaaa1"))[1] == "daily.dev has no such post"
    assert src.dailydev(_dd_post("bbbb2"))[1] == "daily.dev's API answered 429"
    assert src.dailydev(_dd_post("cccc3"))[1] is None
    assert client.asked == [api + "bbbb2", api + "cccc3"]


def test_a_damaged_dailydev_record_stops_rather_than_spends_the_month(tmp_path):
    store = cd.dailydev_store(tmp_path)
    store.parent.mkdir(parents=True)
    store.write_text('{"answers": []}', encoding="utf-8")
    src, client = _dd(tmp_path, {})
    with pytest.raises(ValueError, match="not a daily.dev answer record"):
        src.dailydev(_dd_post())
    assert client.asked == []


def test_dailydev_candidates_skip_old_posts_and_ask_the_most_important_first(tmp_path):
    api = cd.DAILYDEV_API
    answers = {api + pid: _Resp(data={"data": {**DD_POST["data"], "id": pid}})
               for pid in ("low11", "high2", "mid33")}
    src, client = _dd(tmp_path, answers, per_day=2)
    recs = [_rec("dd-1", "2026-12-21T08:00:00+00:00", [
        _dd_post("low11", importance=5.0), _dd_post("high2", importance=90.0),
        _dd_post("mid33", importance=40.0),
        _dd_post("old44", seen="2026-12-10T08:00:00Z", importance=99.0)])]
    rows = {r["post_id"]: r for r in cd.candidates(recs, "dailydev", "dailydev_api",
                                                   max_age_days=3, now=NOW, sources=src)}
    assert client.asked == [api + "high2", api + "mid33"]  # the budget went to the best two
    assert rows["high2"]["state"] == rows["mid33"]["state"] == "candidate"
    assert "requests are used" in rows["low11"]["no_source_reason"]
    assert "daily.dev's API was not asked" in rows["old44"]["no_source_reason"]
    assert all(r["candidate_excerpt"] == SECRET_EXCERPT for r in rows.values())  # admin only


def test_a_dailydev_row_shows_its_source_and_no_stand_in_author():
    cfg = fd.load()
    row = {"platform": "dailydev", "post_id": "rGFBvQEpj",
           "url": "https://daily.dev/posts/a-flag-rgfbvqepj", "posted_at": NOW,
           "decided_at": NOW, "official_title": "T", "official_author": None,
           "official_source_name": "The Publisher",
           "official_source_url": "https://publisher.example/article"}
    item = fd.public_item(cfg, row)
    assert item["form"] == "official" and item["author"] is None
    assert (item["time_is"], item["source_name"]) == ("posted", "The Publisher")
    # daily.dev's terms: attribution and a link to the original source
    assert item["source_url"] == "https://publisher.example/article"
    for k in ("official_title", "official_source_name", "url", "official_source_url"):
        assert fd.public_item(cfg, {**row, k: None}) is None
    assert fd.public_item(cfg, {**row, "official_source_url": "http://publisher.example/a"}) is None
    # the author stays required for Substack, which has no original link to send
    assert fd.public_item(cfg, {**row, "platform": "substack"}) is None
    sub = fd.public_item(cfg, {**row, "platform": "substack", "official_author": "A"})
    assert "source_url" not in sub


# ----------------------------------------------------------------- database

@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        for m in MIGRATIONS:
            c.execute(m.read_text(encoding="utf-8"))
        c.commit()
        yield c


def _row(platform="x", post_id="2134601995743068667", posted=None, **kw):
    official = platform in ("substack", "github", "dailydev")
    return {"platform": platform, "post_id": post_id,
            "url": kw.pop("url", f"https://example.com/{platform}/{post_id}"),
            "posted_at": posted or NOW - timedelta(hours=5),
            "posted_at_from": fd.POSTED_AT_FROM[platform], "session_id": f"{platform}-s1",
            "selected_at": NOW - timedelta(hours=4), "importance": 30.0,
            "official_title": "A title" if official else None,
            "official_author": "An author" if official else None,
            "official_source_name": "A source" if official else None,
            "official_fetched_at": NOW if official else None,
            "candidate_reason": SECRET_REASON, "candidate_excerpt": SECRET_EXCERPT,
            "state": "candidate", "no_source_reason": None, **kw}


def _session(conn, started, outcome="ok", read=10, selected=4, sid=None, platform="x"):
    fd.write_sessions(conn, [{"session_id": sid or f"{platform}-{started.isoformat()}",
                              "platform": platform, "started_at": started, "outcome": outcome,
                              "posts_read": read, "posts_selected": selected}])


def test_a_decided_post_is_never_overwritten_by_the_next_sync(conn):
    cfg = fd.load()
    assert fd.write_candidates(conn, [_row()]) == {"new": 1, "refreshed": 0, "kept": 0}
    assert fd.write_candidates(conn, [_row()]) == {"new": 0, "refreshed": 1, "kept": 0}
    fd.decide(conn, cfg, "x", "2134601995743068667", "pick", by="A", now=NOW)
    assert fd.write_candidates(conn, [_row()]) == {"new": 0, "refreshed": 0, "kept": 1}
    state = conn.execute("SELECT state FROM feed_discussion").fetchone()[0]
    assert state == "picked"


def test_the_public_payload_carries_no_admin_only_text_and_only_known_keys(conn):
    cfg = fd.load()
    fd.write_candidates(conn, [
        _row(), _row("reddit", "t3_abc"),
        _row("substack", "s1", url="https://a.substack.com/p/s1"),
        _row("github", "g1", url="https://github.com/o/r")])
    for p, pid in (("x", "2134601995743068667"), ("reddit", "t3_abc"), ("substack", "s1"),
                   ("github", "g1")):
        fd.decide(conn, cfg, p, pid, "pick", by="A", now=NOW)
    _session(conn, NOW - timedelta(hours=2))
    page = fd.public_view(conn, cfg, now=NOW)
    assert len(page["items"]) == 4 and page["not_shown"] == 0
    assert _keys(page) <= PUBLIC_KEYS, _keys(page) - PUBLIC_KEYS
    text = json.dumps(page)
    assert SECRET_REASON not in text and SECRET_EXCERPT not in text
    assert "importance" not in text and "candidate" not in text
    # the X and Reddit links (which carry a handle or a community) are not sent
    assert "example.com/x" not in text and "example.com/reddit" not in text


def test_the_feeds_state_is_in_the_payload_and_a_stall_reads_as_one(conn):
    cfg = fd.load()
    page = fd.public_view(conn, cfg, now=NOW)
    assert page["feeds"] == {"last_read_at": None, "stale": True, "stale_after_hours": 24}
    _session(conn, NOW - timedelta(hours=30))
    _session(conn, NOW - timedelta(hours=2), outcome="error", read=0, selected=0)
    assert fd.public_view(conn, cfg, now=NOW)["feeds"]["stale"] is True  # an error is no read
    _session(conn, NOW - timedelta(hours=3))
    feeds = fd.public_view(conn, cfg, now=NOW)["feeds"]
    assert feeds["stale"] is False and feeds["last_read_at"] == (
        NOW - timedelta(hours=3)).isoformat()


def test_the_counts_are_totals_over_the_window(conn):
    cfg = fd.load()
    _session(conn, NOW - timedelta(days=2), read=10, selected=4)
    _session(conn, NOW - timedelta(days=1), read=6, selected=3, platform="reddit")
    _session(conn, NOW - timedelta(days=9), read=100, selected=50)  # outside counts_days
    fd.write_candidates(conn, [_row()])
    fd.decide(conn, cfg, "x", "2134601995743068667", "pick", by="A", now=NOW)
    assert fd.public_view(conn, cfg, now=NOW)["counts"] == {
        "picked": 1, "selected": 7, "read": 16, "days": 7}


def test_a_struck_or_withdrawn_post_leaves_the_public_read_at_once(conn):
    cfg = fd.load()
    fd.write_candidates(conn, [_row(), _row("reddit", "t3_abc")])
    fd.decide(conn, cfg, "x", "2134601995743068667", "pick", by="A", now=NOW)
    fd.decide(conn, cfg, "reddit", "t3_abc", "pick", by="A", now=NOW)
    assert len(fd.public_view(conn, cfg, now=NOW)["items"]) == 2
    fd.decide(conn, cfg, "x", "2134601995743068667", "strike", by="A", now=NOW)
    fd.decide(conn, cfg, "reddit", "t3_abc", "withdraw", by="A", note="the poster asked",
              now=NOW)
    assert fd.public_view(conn, cfg, now=NOW)["items"] == []


def test_the_public_list_is_newest_first_by_the_date_each_row_shows(conn):
    """X by its own time; Reddit by its pick, never by the browser-read time
    (#817 review), so the order a reader sees is the order of the dates shown."""
    cfg = fd.load()
    fd.write_candidates(conn, [
        _row("reddit", "t3_a", posted=NOW - timedelta(hours=1)),   # read as newest...
        _row("reddit", "t3_b", posted=NOW - timedelta(hours=9)),
        _row("x", "2134601995743068667", posted=NOW - timedelta(hours=2))])
    fd.decide(conn, cfg, "reddit", "t3_a", "pick", by="A", now=NOW - timedelta(hours=3))
    fd.decide(conn, cfg, "reddit", "t3_b", "pick", by="A", now=NOW - timedelta(minutes=30))
    fd.decide(conn, cfg, "x", "2134601995743068667", "pick", by="A", now=NOW)
    items = fd.public_view(conn, cfg, now=NOW)["items"]
    got = [i["embed"].get("post_id") or i["embed"]["status_id"] for i in items]
    assert got == ["b", "2134601995743068667", "a"]  # ...but picked first, so last
    assert [i["time_is"] for i in items] == ["picked", "posted", "picked"]
    assert len(fd.public_view(conn, cfg, now=NOW, limit=1)["items"]) == 1


def test_the_payload_says_what_launch_waits_for(conn):
    cfg = fd.load()
    assert fd.public_view(conn, cfg, now=NOW)["held_until"] == cfg.held_until
    launched = dataclasses.replace(cfg, held_until=None)
    assert fd.public_view(conn, launched, now=NOW)["held_until"] is None


def test_the_rules_of_a_pick(conn):
    cfg = dataclasses.replace(fd.load(), daily_cap=2)
    fd.write_candidates(conn, [
        _row("reddit", "t3_a"), _row("reddit", "t3_b"), _row("reddit", "t3_c"),
        _row("reddit", "t3_old", posted=NOW - timedelta(days=4)),
        _row("substack", "s-none", state="no_official_source", no_source_reason="a note",
             official_title=None, official_author=None, official_source_name=None,
             official_fetched_at=None)])
    with pytest.raises(fd.DecisionRefused, match="older than 3 days"):
        fd.decide(conn, cfg, "reddit", "t3_old", "pick", by="A", now=NOW)
    with pytest.raises(fd.DecisionRefused, match="only a candidate"):
        fd.decide(conn, cfg, "substack", "s-none", "pick", by="A", now=NOW)
    with pytest.raises(fd.DecisionRefused, match="say who"):
        fd.decide(conn, cfg, "reddit", "t3_a", "pick", by=" ", now=NOW)
    fd.decide(conn, cfg, "reddit", "t3_a", "pick", by="A", now=NOW)
    fd.decide(conn, cfg, "reddit", "t3_b", "pick", by="A", now=NOW)
    with pytest.raises(fd.DecisionRefused, match="today's 2 picks are taken"):
        fd.decide(conn, cfg, "reddit", "t3_c", "pick", by="A", now=NOW)
    # the next UTC day has its own cap
    fd.decide(conn, cfg, "reddit", "t3_c", "pick", by="A", now=NOW + timedelta(days=1))
    with pytest.raises(fd.DecisionRefused, match="needs its reason"):
        fd.decide(conn, cfg, "reddit", "t3_a", "withdraw", by="A", now=NOW)
    with pytest.raises(fd.DecisionRefused, match="only a picked post can be struck"):
        fd.decide(conn, cfg, "reddit", "t3_old", "strike", by="A", now=NOW)


def test_the_table_refuses_a_picked_official_post_without_its_fields(conn):
    fd.write_candidates(conn, [_row("substack", "s1")])
    conn.commit()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE feed_discussion SET state = 'picked', decided_at = now(), "
                     "official_author = NULL WHERE post_id = 's1'")
    conn.rollback()


def test_the_table_lets_a_picked_dailydev_post_have_no_author_and_nothing_else(conn):
    """Migration 20261221T1900: daily.dev's author may be absent; its title,
    source and time may not, and Substack still needs its author."""
    cfg = fd.load()
    fd.write_candidates(conn, [_row("dailydev", "rGFBvQEpj", official_author=None,
                                    url="https://daily.dev/posts/a-rgfbvqepj",
                                    official_source_url="https://publisher.example/a")])
    fd.decide(conn, cfg, "dailydev", "rGFBvQEpj", "pick", by="A", now=NOW)
    (item,) = fd.public_view(conn, cfg, now=NOW)["items"]
    assert (item["platform"], item["author"]) == ("dailydev", None)
    assert item["source_url"] == "https://publisher.example/a"
    conn.commit()
    for col in ("official_source_name", "official_source_url"):
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(f"UPDATE feed_discussion SET {col} = NULL WHERE post_id = 'rGFBvQEpj'")
        conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE feed_discussion SET official_source_url = "
                     "'http://publisher.example/a' WHERE post_id = 'rGFBvQEpj'")
    conn.rollback()
    fd.write_sessions(conn, [{"session_id": "dd-1", "platform": "dailydev", "started_at": NOW,
                              "outcome": "ok", "posts_read": 3, "posts_selected": 1}])


def test_dailydev_data_is_blanked_past_the_window_and_nothing_else_is(conn):
    """daily.dev's terms forbid a standing copy of its API's data (18.3(iii),
    #823 review): past the page's window, its title, author, source and
    original link are blanked together; the fetch time stays, and other
    platforms' rows are untouched."""
    cfg = fd.load()
    old = NOW - timedelta(days=cfg.window_days + 1)
    fd.write_candidates(conn, [
        _row("dailydev", "oldPost1", posted=NOW - timedelta(hours=2),
             url="https://daily.dev/posts/o-oldpost1",
             official_source_url="https://publisher.example/o"),
        _row("dailydev", "newPost2", url="https://daily.dev/posts/n-newpost2",
             official_source_url="https://publisher.example/n"),
        _row("substack", "s1", url="https://a.substack.com/p/s1", posted=old)])
    fd.decide(conn, cfg, "dailydev", "oldPost1", "pick", by="A", now=NOW)
    # it was picked while young; now it is past the window by its own time
    conn.execute("UPDATE feed_discussion SET posted_at = %s WHERE post_id = 'oldPost1'", (old,))
    assert fd.clear_dailydev_copy(conn, days=cfg.window_days, now=NOW) == 1
    got = {r[0]: r[1:] for r in conn.execute(
        "SELECT post_id, official_title, official_author, official_source_name, "
        "official_source_url, official_fetched_at FROM feed_discussion").fetchall()}
    assert got["oldPost1"][:4] == (None, None, None, None) and got["oldPost1"][4] is not None
    assert got["newPost2"][0] == "A title" and got["s1"][0] == "A title"
    assert fd.clear_dailydev_copy(conn, days=cfg.window_days, now=NOW) == 0  # once
    conn.commit()  # the blanked PICKED row satisfies the table's CHECK


def test_kept_dailydev_answers_are_dropped_past_the_window(tmp_path):
    """No standing copy in the feeds' folder either: an answer older than the
    window leaves the kept file at the next save, and a fresh one stays."""
    store = cd.dailydev_store(tmp_path)
    store.parent.mkdir(parents=True, exist_ok=True)
    stale = (NOW - timedelta(days=15)).isoformat()
    store.write_text(json.dumps({
        "answers": {"oldPost1": {"got": None, "why": "daily.dev has no such post",
                                 "asked_at": stale}},
        "asked": [stale]}), encoding="utf-8")
    url = cd.DAILYDEV_API + "rGFBvQEpj"
    src, _ = _dd(tmp_path, {url: _Resp(data=DD_POST)})
    assert src.dailydev(_dd_post())[1] is None
    kept = json.loads(store.read_text(encoding="utf-8"))
    assert set(kept["answers"]) == {"rGFBvQEpj"} and len(kept["asked"]) == 1


def test_old_reason_and_excerpt_are_blanked_on_read_and_cleared_nightly(conn):
    cfg = fd.load()
    fd.write_candidates(conn, [_row(selected_at=NOW - timedelta(days=2),
                                    posted=NOW - timedelta(hours=1))])
    got = fd.admin_view(conn, cfg, retention_days=1, now=NOW)
    (c,) = got["candidates"]["x"]
    assert c["candidate_reason"] is None and c["candidate_excerpt"] is None
    assert fd.clear_old_text(conn, days=1, now=NOW) == 1
    assert conn.execute("SELECT candidate_reason FROM feed_discussion").fetchone()[0] is None


def test_admin_lists_candidates_by_platform_with_todays_count(conn):
    cfg = fd.load()
    fd.write_candidates(conn, [_row("reddit", "t3_a", importance=5.0),
                               _row("reddit", "t3_b", importance=50.0)])
    fd.decide(conn, cfg, "reddit", "t3_a", "pick", by="A", now=NOW)
    got = fd.admin_view(conn, cfg, retention_days=30, now=NOW)
    assert [c["post_id"] for c in got["candidates"]["reddit"]] == ["t3_b"]
    assert got["candidates"]["reddit"][0]["candidate_reason"] == SECRET_REASON
    assert got["today"] == {"picked": 1, "cap": 10}
    assert [d["post_id"] for d in got["decided"]] == ["t3_a"]
