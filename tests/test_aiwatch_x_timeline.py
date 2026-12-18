"""AI Watch reads X by timeline (#768, Parvathi 2026-12-15).

X's search answered 503 from 12 Dec. The provider's timeline (`/user-tweets`) reads one
account's posts by its user id (`/user`, looked up once and stored). The pages here are
SYNTHETIC, built in the shape the three test calls of 2026-12-15 returned (a pinned
post first on every page, conversation modules, a "who to follow" carousel of accounts,
a Bottom cursor): no real post, handle or id from those responses is in this file.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from collect.adapters import x as xa
from collect.industry_ai import harvest as hv
from collect.industry_ai.config import (
    CONTRACT,
    IndustryAIConfigError,
    is_timeline_x,
    is_watch_x,
    parse,
)
from collect.industry_ai.config import load as load_config

ACCOUNT = "1001"
NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def _date(dt: datetime) -> str:
    return dt.strftime("%a %b %d %H:%M:%S +0000 %Y")


def tweet(pid, text, when, *, author=ACCOUNT, handle="someone", reply_to=None,
          reply_user=None, repost=False):
    t = {
        "__typename": "Tweet",
        "rest_id": pid,
        "core": {"user_results": {"result": {"__typename": "User", "rest_id": author,
                                             "core": {"screen_name": handle}}}},
        "legacy": {"full_text": text, "created_at": _date(when), "lang": "en",
                   "favorite_count": 3},
    }
    if reply_to:
        t["reply_to_results"] = {"rest_id": reply_to}
        t["reply_to_user_results"] = {"result": {"__typename": "User",
                                                 "rest_id": reply_user or author}}
    if repost:
        t["legacy"]["retweeted_status_result"] = {"result": {"rest_id": "9"}}
    return t


def item(t):
    return {"item": {"content": {"__typename": "TimelineTweet",
                                 "tweet_results": {"rest_id": t["rest_id"], "result": t}}}}


def page(tweets, *, pinned=None, cursor="next", carousel=False):
    entries = [{"content": {"__typename": "TimelineTimelineModule",
                            "display_type": "VerticalConversation",
                            "items": [item(t) for t in tweets]}}]
    if carousel:
        entries.append({"content": {"__typename": "TimelineTimelineModule",
                                    "display_type": "Carousel",
                                    "items": [{"item": {"content": {"user_results": {"result": {
                                        "__typename": "User", "rest_id": "77",
                                        "core": {"screen_name": "suggested"},
                                        "legacy": {}}}}}}]}})
    if cursor:
        entries.append({"content": {"__typename": "TimelineTimelineCursor",
                                    "cursorType": "Bottom", "value": cursor}})
    instructions = [{"__typename": "TimelineClearCache"}]
    if pinned:
        instructions.append({"__typename": "TimelinePinEntry",
                             "entry": {"content": {"__typename": "TimelineTimelineItem",
                                                   "itemContent": {"tweet_results": {
                                                       "rest_id": pinned["rest_id"],
                                                       "result": pinned}}}}})
    instructions.append({"__typename": "TimelineAddEntries", "entries": entries})
    return {"cursor": {"bottom": cursor}, "result": {"timeline": {"instructions": instructions}}}


class _Resp:
    def __init__(self, payload):
        self._p = payload
        self.content = json.dumps(payload).encode()
        self.status_code = 200
        self.headers = {}

    def json(self):
        return self._p


class _Store:
    def put(self, content, namespace):
        return type("S", (), {"ref": f"ref{len(content)}"})()


def harvester(pages, *, max_pages=3, user=None):
    """An XHarvester whose requests answer from `pages` in turn (no network)."""
    h = xa.XHarvester(client=None, store=_Store(), api_key="k", provider="twitter241",
                      max_pages=max_pages, sleeper=lambda s: None)
    answers = list(pages)
    calls = []

    def get(path, params, run):
        calls.append((path, dict(params)))
        if path == xa.USER_PATH:
            return _Resp(user if user is not None else {"result": {"data": {"user_result": {
                "result": {"rest_id": ACCOUNT, "core": {"screen_name": params["username"]}}}}}})
        return _Resp(answers.pop(0)) if answers else None

    h._get = get
    h.calls = calls
    return h


OLD_PIN = tweet("50", "My book is out", NOW - timedelta(days=50))


# ── config ──────────────────────────────────────────────────────────────────────


def test_timeline_mode_asks_one_query_per_account():
    cfg = load_config()
    assert cfg.watch["x_read"] == "timeline"
    xs = [q for p, q in cfg.watch_queries() if p == "x"]
    assert len(xs) == len(cfg.watch["x"])
    assert all(is_timeline_x(q) and is_watch_x(q) for q in xs)
    assert cfg.x_pages(xs[0]) == cfg.watch["x_timeline_pages"]
    # One page per account at least, so the cap must cover the list.
    assert cfg.watch["max_requests"]["x"] >= len(cfg.watch["x"])


def test_search_mode_still_clubs():
    cfg = load_config()
    cfg.watch["x_read"] = "search"
    xs = [q for p, q in cfg.watch_queries() if p == "x"]
    assert all(q.startswith("(from:") and not is_timeline_x(q) for q in xs)
    assert cfg.x_pages(xs[0]) == cfg.watch["x_pages"]


def test_an_unknown_read_is_refused():
    import yaml

    raw = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    raw["watch"]["x_read"] = "scrape"
    with pytest.raises(IndustryAIConfigError, match="watch.x_read"):
        parse(raw)


def test_a_keyword_query_is_never_a_timeline():
    assert not is_timeline_x('"claude code" lang:en')
    assert not is_timeline_x("(from:a OR from:b)")


# ── adapter ─────────────────────────────────────────────────────────────────────


def test_lookup_reads_the_id_and_a_missing_account_is_an_answer():
    run = xa.XRun(query="from:a", search_type="timeline", started_at=NOW)
    assert harvester([]).lookup_user("Someone", run) == (ACCOUNT, "Someone")
    gone = xa.XRun(query="from:b", search_type="timeline", started_at=NOW)
    # The provider's real answer for a handle that does not exist (#768 review, 16 Dec):
    # `data` is there and empty, with no `user_result` at all.
    assert harvester([], user={"result": {"data": {}}}).lookup_user("b", gone) is None
    assert gone.answered_errors == 1 and gone.failures == ["no such account"]


def test_timeline_skips_the_carousel_and_stops_at_the_window():
    since = NOW - timedelta(days=6)
    p1 = page([tweet("110", "new", NOW - timedelta(days=1))], pinned=OLD_PIN, carousel=True)
    p2 = page([tweet("100", "older", NOW - timedelta(days=8))], pinned=OLD_PIN)
    h = harvester([p1, p2, page([tweet("90", "never asked", NOW - timedelta(days=9))])])
    run = h.user_tweets(ACCOUNT, since=since, run=xa.XRun("from:a", "timeline", NOW))
    ids = [p.post_id for p in run.posts]
    assert "77" not in ids  # the suggested account is not a post
    assert ids == ["50", "110", "50", "100"]  # the pinned post on every page
    assert run.pages_fetched == 2 and not run.cut_at_cap  # page 2 reached past `since`
    assert h.calls[0] == (xa.TIMELINE_PATH, {"user": ACCOUNT, "count": xa.COUNT_PER_PAGE})
    assert h.calls[1][1]["cursor"] == "next"


def test_a_page_in_an_unknown_shape_is_a_failure_not_an_empty_account():
    """#768 review, point 1: search moved to a flat `items` shape on 15-16 Dec."""
    flat = {"ok": True, "count": 1, "items": [{"id": "1", "text": "hi", "author": "a"}],
            "next_cursor": "c"}
    run = harvester([flat]).user_tweets(
        ACCOUNT, since=NOW - timedelta(days=6), run=xa.XRun("from:a", "timeline", NOW))
    assert run.posts == [] and not run.exhausted
    assert run.failures == ["page shape not recognised"] and run.http_errors == 1
    assert hv.failure_of(run) and hv.provider_failed(run)  # counts toward the stop


def test_an_account_with_no_posts_is_still_an_answer():
    empty = {"result": {"timeline": {"instructions": [{"__typename": "TimelineClearCache"}]}}}
    run = harvester([empty]).user_tweets(
        ACCOUNT, since=NOW - timedelta(days=6), run=xa.XRun("from:a", "timeline", NOW))
    assert run.posts == [] and run.exhausted and run.failures == []


def test_a_lookup_in_an_unknown_shape_is_not_a_gone_account():
    run = xa.XRun(query="from:a", search_type="timeline", started_at=NOW)
    got = harvester([], user={"ok": True, "items": []}).lookup_user("a", run)
    assert got is None and run.failures == ["page shape not recognised"]
    assert run.answered_errors == 0  # the provider failing, not "no such account"


def test_an_old_pinned_post_does_not_stop_paging():
    since = NOW - timedelta(days=6)
    p1 = page([tweet("110", "new", NOW - timedelta(days=1))], pinned=OLD_PIN)
    p2 = page([tweet("105", "still new", NOW - timedelta(days=2))], pinned=OLD_PIN)
    run = harvester([p1, p2], max_pages=2).user_tweets(
        ACCOUNT, since=since, run=xa.XRun("from:a", "timeline", NOW))
    assert run.pages_fetched == 2
    assert run.cut_at_cap  # still inside the window at the cap: recorded, rule 4


# ── folding ─────────────────────────────────────────────────────────────────────


def _posts(*tweets):
    run = xa.XRun("from:a", "timeline", NOW)
    return [xa._post_of(t, run) for t in tweets]


def test_a_thread_folds_onto_its_first_post_in_time_order():
    t0 = NOW - timedelta(days=1)
    posts = _posts(
        tweet("3", "part three", t0 + timedelta(minutes=9), reply_to="2"),
        tweet("1", "We tested 5 models. Results below", t0),
        tweet("2", "part two", t0 + timedelta(minutes=4), reply_to="1"),
        tweet("4", "alone", t0 - timedelta(hours=1)),
    )
    out, tally = hv.fold_threads(posts, ACCOUNT, 4000)
    by = {p.post_id: (p, n) for p, n in out}
    assert set(by) == {"1", "4"}
    first, parts = by["1"]
    assert parts == 3
    assert first.text == "We tested 5 models. Results below\n\npart two\n\npart three"
    assert first.metrics == posts[1].metrics  # its own engagement, nothing added
    assert by["4"][1] == 1
    assert tally == {"threads": 1, "joined_parts": 2, "orphan_parts": 0, "cut_threads": 0}


def test_a_part_whose_first_post_was_not_read_is_dropped():
    """Kept for now (review of #801, 2026-12-18): with overlapping windows such a part
    is often of a thread already stored whole, and keeping it would store its text
    twice. Keeping them waits for a check against the stored posts."""
    posts = _posts(tweet("8", "continuing", NOW, reply_to="7"))
    out, tally = hv.fold_threads(posts, ACCOUNT, 4000)
    assert out == [] and tally["orphan_parts"] == 1


def test_a_long_thread_is_cut_and_counted():
    posts = _posts(tweet("1", "a" * 30, NOW), tweet("2", "b" * 30, NOW, reply_to="1"))
    out, tally = hv.fold_threads(posts, ACCOUNT, 40)
    assert len(out[0][0].text) == 40 and tally["cut_threads"] == 1


# ── the runner ──────────────────────────────────────────────────────────────────


def _runner(h, x_ids=None):
    cfg = load_config()
    r = hv._X.__new__(hv._X)
    r.cfg, r.since, r.suffix = cfg, NOW - timedelta(days=6), ""
    r.shape = dict.fromkeys(xa.SHAPE_FIELDS, 0)
    r._by_pages = {cfg.watch["x_timeline_pages"]: h}
    r.x_ids, r.found, r.lookups, r.renamed = dict(x_ids or {}), {}, 0, []
    r.timeline = dict.fromkeys(
        ("accounts", "reposts", "replies_to_others", "not_by_account", "older", "threads",
         "joined_parts", "orphan_parts", "cut_threads", "cut_at_cap", "subscriber_only"), 0)
    return r


def test_the_runner_keeps_only_the_accounts_own_posts_and_threads():
    t = NOW - timedelta(days=1)
    p1 = page([
        tweet("20", "first", t),
        tweet("21", "second part", t + timedelta(minutes=3), reply_to="20"),
        tweet("22", "@other you are wrong", t, reply_to="5", reply_user="555"),
        tweet("23", "RT @other: their post", t, repost=True),
        tweet("24", "too old", NOW - timedelta(days=7)),
    ], pinned=OLD_PIN, cursor=None)
    r = _runner(harvester([p1]))
    items, used, detail, failure, provider = r.run("from:Someone")
    assert [(i.id, i.thread_parts) for i in items] == [("x:20", 2)]
    assert items[0].body.endswith("second part")
    assert used == 1 and failure is None
    assert r.lookups == 1 and r.found == {"someone": (ACCOUNT, "Someone")}
    assert r.timeline["reposts"] == 1 and r.timeline["replies_to_others"] == 1
    assert r.timeline["older"] == 2  # the old pinned post and the old post
    assert "1 thread part(s) joined into 1" in detail
    note = r.timeline_notes()[0]
    assert "1 user-id lookup(s)" in note and "1 repost(s)" in note


def test_a_stored_id_costs_no_lookup():
    p1 = page([tweet("30", "hello", NOW - timedelta(hours=2))], cursor=None)
    h = harvester([p1])
    r = _runner(h, x_ids={"someone": ACCOUNT})
    items, *_ = r.run("from:Someone")
    assert [i.id for i in items] == ["x:30"]
    assert r.lookups == 0 and all(path == xa.TIMELINE_PATH for path, _ in h.calls)


def test_a_renamed_handle_is_reported():
    p1 = page([tweet("31", "hello", NOW - timedelta(hours=2), handle="NewName")], cursor=None)
    r = _runner(harvester([p1]), x_ids={"oldname": ACCOUNT})
    r.run("from:OldName")
    assert any("OldName -> NewName" in n for n in r.timeline_notes())


def test_lookups_stop_at_their_own_cap():
    r = _runner(harvester([]))
    r.lookups = r.cfg.watch["x_lookup_max"]
    items, used, _, failure, provider = r.run("from:Someone")
    assert items == [] and used == 0 and "x_lookup_max" in failure and provider is False


def test_a_subscriber_only_post_is_counted_and_never_read_as_a_post():
    """2026-12-17: X sends a creator's subscriber-only posts wrapped as
    `TweetPreviewDisplay` with a preview of the text only (one account's four posts of
    8-15 Dec 2026). Read as posts they were stored empty and dropped as "no AI term".
    They are counted on the run and left out, and the text is never fetched another
    way (no paywall circumvention)."""
    t = NOW - timedelta(days=1)
    paid = tweet("31", "", t)
    del paid["legacy"]
    paid.update({"text": "We need to talk about \u2026", "created_at": _date(t)})
    wrapped = {"__typename": "TweetPreviewDisplay", "cta": {}, "limited_action_results": {},
               "tweet": paid}
    p1 = page([tweet("30", "an open post", t)], cursor=None)
    p1["result"]["timeline"]["instructions"][-1]["entries"][0]["content"]["items"].append(
        {"item": {"content": {"__typename": "TimelineTweet",
                              "tweet_results": {"rest_id": "31", "result": wrapped}}}})
    run = xa.XRun("from:a", "timeline", NOW)
    harvester([p1]).user_tweets(ACCOUNT, since=NOW - timedelta(days=6), run=run)
    assert [p.post_id for p in run.posts] == ["30"]
    assert run.subscriber_only == 1 and run.posts_without_text == 0
    r = _runner(harvester([p1]), {"someone": ACCOUNT})
    items, *_ = r.run("from:Someone")
    assert [i.id for i in items] == ["x:30"]
    assert r.timeline["subscriber_only"] == 1
    assert "1 subscriber-only" in r.timeline_notes()[0]


def test_a_subscriber_only_post_still_says_how_far_back_a_page_reached():
    """Review of #801: an account posting only subscriber-only posts must not page to
    the cap, or say it was cut off still posting inside the window."""
    def paid(pid, when):
        t = tweet(pid, "", when)
        del t["legacy"]
        t.update({"text": "preview \u2026", "created_at": _date(when)})
        return {"__typename": "TweetPreviewDisplay", "cta": {}, "tweet": t}

    old = NOW - timedelta(days=9)
    p1 = page([], cursor="more")
    p1["result"]["timeline"]["instructions"][-1]["entries"][0]["content"]["items"] = [
        {"item": {"content": {"__typename": "TimelineTweet",
                              "tweet_results": {"rest_id": pid, "result": paid(pid, old)}}}}
        for pid in ("41", "42")]
    h = harvester([p1, page([tweet("43", "more", old)], cursor=None)])
    run = xa.XRun("from:a", "timeline", NOW)
    h.user_tweets(ACCOUNT, since=NOW - timedelta(days=6), run=run)
    assert run.subscriber_only == 2 and run.pages_fetched == 1 and not run.cut_at_cap
