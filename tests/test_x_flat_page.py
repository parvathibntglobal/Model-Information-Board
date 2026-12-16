"""X's flat search page (2026-12-16), and a page the adapter cannot read.

On or before 16 Dec the provider's `/search-v2` stopped sending GraphQL tweet
results and began sending `{ok, count, items, next_cursor, previous_cursor}`. The
walker found no tweet result in it, so every search returned zero posts and the
E2X stage said `ok`. These pin reading that page, every reader of the stored
post, and that a 200 page no reader recognises is an error, never "no posts".

The items are SYNTHETIC: key names and value types from the 16 Dec probe pages,
no text, handle or id from them. No network: `httpx.MockTransport` answers.
"""
from __future__ import annotations

import httpx

from collect.adapters import x as x_module
from collect.adapters.documents import _as_timestamp
from collect.adapters.x import (
    NOT_OK_PAGE,
    UNRECOGNISED_PAGE,
    XHarvester,
    XRun,
    _post_of_item,
)
from collect.assemble.prose import x_post_prose
from collect.industry_ai import media
from collect.industry_ai.harvest import failure_of, x_link
from scripts.fetch_model import _harvest_verdict, payload_links


def _item(i=0, **overrides):
    item = {
        "id": str(1900000000000000000 + i),
        "url": f"https://x.com/example_handle/status/{1900000000000000000 + i}",
        "text": f"synthetic post {i}: the model lost the tool call after a long context",
        "lang": "en",
        "created_at": "2026-12-16T05:00:00.000Z",
        "timestamp": 1797397200,
        "conversation_id": str(1900000000000000000 + i),
        "reply_to": None,
        "is_quote": False,
        "is_repost": False,
        "author": {"id": "1234567", "username": "example_handle", "name": "Example",
                   "bio": "", "location": "", "avatar": "", "banner": None,
                   "verified": False, "protected": False, "followers": 10,
                   "following": 5, "posts_count": 100, "joined_at": "2020-01-01T00:00:00.000Z"},
        "stats": {"views": 250, "likes": 3, "reposts": 1, "replies": 2, "quotes": 0,
                  "bookmarks": 1},
        "media": [],
        "tags": {"hashtags": [], "cashtags": [], "mentions": [], "links": []},
        "quoted_post": None,
    }
    item.update(overrides)
    return item


def _page(items, cursor="CURSOR-2"):
    return {"ok": True, "count": len(items), "items": items, "next_cursor": cursor,
            "previous_cursor": ""}


def _run():
    return XRun(query="q", search_type="Latest", started_at=_as_timestamp(0))


class _Stored:
    ref = "raw:test"


class _Store:
    def put(self, content, namespace=None):
        return _Stored()


class _NoWait:
    def wait(self, url):
        return None


def _harvester(pages, monkeypatch, *, max_pages=3):
    """A harvester answered by `pages` in order; returns it and the requests made."""
    monkeypatch.setattr(x_module, "record_rapidapi_quota", lambda **kw: None)
    queue, seen = list(pages), []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=queue.pop(0))

    client = httpx.Client(transport=httpx.MockTransport(handler))
    h = XHarvester(client=client, store=_Store(), api_key="k", provider="twitter241",
                   limiter=_NoWait(), max_pages=max_pages, sleeper=lambda _s: None)
    return h, seen


# ── one item ─────────────────────────────────────────────────────────────────

def test_an_item_is_read_into_a_post():
    run = _run()
    post = _post_of_item(_item(reply_to={"post_id": "1800000000000000001",
                                         "user_id": None, "username": None}), run)
    assert post.post_id == "1900000000000000000"
    assert post.text.startswith("synthetic post 0")
    assert (post.author_external_id, post.author_handle) == ("1234567", "example_handle")
    assert post.url == "https://x.com/example_handle/status/1900000000000000000"
    assert post.lang == "en"
    assert post.conversation_id == "1900000000000000000"
    assert post.replied_to_id == "1800000000000000001"
    assert post.engagement == {"score": 3, "comments": 2, "reposts": 1, "quotes": 0,
                               "bookmarks": 1, "views": 250}
    assert (run.posts_without_date, run.posts_without_text) == (0, 0)


def test_its_date_is_the_form_every_reader_parses():
    post = _post_of_item(_item(), _run())
    assert post.created_at == "Wed Dec 16 05:00:00 +0000 2026"
    assert _as_timestamp(post.created_at).isoformat() == "2026-12-16T05:00:00+00:00"


def test_the_iso_date_is_read_when_there_is_no_timestamp():
    post = _post_of_item(_item(timestamp=None), _run())
    assert post.created_at == "Wed Dec 16 05:00:00 +0000 2026"


def test_absent_counts_stay_absent_and_missing_date_or_text_is_counted():
    run = _run()
    post = _post_of_item(_item(stats={"likes": 3, "views": None}, timestamp=None,
                               created_at=None, text=""), run)
    assert post.engagement["views"] is None and post.engagement["comments"] is None
    assert (run.posts_without_date, run.posts_without_text) == (1, 1)


def test_an_item_without_a_numeric_id_is_not_a_post():
    for bad in (None, "", "abc", True, {"id": 1}):
        assert _post_of_item(_item(id=bad), _run()) is None
    assert _post_of_item("not an object", _run()) is None


# ── a search ─────────────────────────────────────────────────────────────────

def test_a_search_reads_the_flat_pages_and_follows_next_cursor(monkeypatch):
    h, seen = _harvester([_page([_item(0), _item(1)]), _page([_item(2)], cursor="")],
                         monkeypatch)
    run = h.search("q")
    assert [p.post_id[-1] for p in run.posts] == ["0", "1", "2"]
    assert "cursor" not in seen[0].url.params
    assert seen[1].url.params["cursor"] == "CURSOR-2"
    assert run.exhausted and run.failures == [] and run.http_errors == 0


def test_an_empty_flat_page_is_nothing_found_not_an_error(monkeypatch):
    h, _ = _harvester([_page([], cursor="")], monkeypatch)
    run = h.search("q")
    assert run.posts == [] and run.failures == [] and run.exhausted
    assert failure_of(run) is None
    assert _harvest_verdict(run.http_errors - run.recovered, len(run.posts)) == "ok"


def test_a_page_whose_every_item_is_unreadable_is_an_error(monkeypatch):
    h, _ = _harvester([_page([{"post": {"id_moved": "1"}}, {"post": {}}])], monkeypatch)
    run = h.search("q")
    assert run.failures == [UNRECOGNISED_PAGE] and run.http_errors == 1
    assert run.unparseable_entries == 2
    assert _harvest_verdict(run.http_errors - run.recovered, len(run.posts)) == "error"
    assert UNRECOGNISED_PAGE in failure_of(run)


def test_a_page_that_says_it_did_not_answer_is_an_error_with_its_words(monkeypatch):
    """#772 review, point 1: `ok` anything but true is the provider not answering,
    never "answered with nothing", whatever `items` holds."""
    cases = [
        ({"ok": False, "count": 0, "items": [], "next_cursor": ""}, "(ok=False)"),
        ({"ok": False, "items": [_item(0)]}, "(ok=False)"),  # items are not read
        ({"ok": False, "message": "rate limited"}, "(ok=False): rate limited"),
        ({"ok": "false", "error": "x" * 500}, "(ok='false'): " + "x" * 160),
        ({"count": 0, "items": [], "next_cursor": ""}, "(ok=None)"),  # flat, no ok at all
    ]
    for body, tail in cases:
        h, _ = _harvester([body], monkeypatch)
        run = h.search("q")
        assert run.posts == [] and run.http_errors == 1, body
        assert run.failures == [f"{NOT_OK_PAGE} {tail}"], body
        assert _harvest_verdict(run.http_errors - run.recovered, len(run.posts)) == "error"
        assert NOT_OK_PAGE in failure_of(run)


def test_a_page_in_no_shape_this_adapter_reads_is_an_error(monkeypatch):
    """What the 16 Dec page was to the walker: no tweet result, no cursor."""
    for body in ({}, {"data": [{"tweet": {"id": "1"}}]}, ["a", "list"]):
        h, _ = _harvester([body], monkeypatch)
        run = h.search("q")
        assert run.failures == [UNRECOGNISED_PAGE], body
        assert _harvest_verdict(run.http_errors - run.recovered, len(run.posts)) == "error"


# ── every reader of the stored post ─────────────────────────────────────────

def test_prose_reads_the_stored_item():
    post = _post_of_item(_item(), _run())
    assert x_post_prose(post.payload) == post.text


def test_media_kind_picture_and_link_are_read_from_the_item():
    photo = {"type": "photo", "url": "https://pbs.example/p.jpg",
             "preview_url": "https://pbs.example/p.jpg", "width": 10, "height": 10}
    video = {"type": "video", "url": "https://video.example/v.mp4",
             "preview_url": "https://pbs.example/v.jpg", "width": 10, "height": 10,
             "duration_ms": 1000}
    links = {"hashtags": [], "cashtags": [], "mentions": [],
             "links": ["https://x.com/someone/status/1", "https://example.org/page"]}
    assert media.x(_item(media=[photo])) == "image"
    assert media.x(_item(media=[photo, photo])) == "gallery"
    assert media.x(_item(media=[video])) == "video"
    assert media.x(_item(tags=links)) == "link"
    assert media.x(_item()) == "none"
    assert media.x_picture(_item(media=[photo])) == "https://pbs.example/p.jpg"
    assert media.x_picture(_item(media=[video])) is None
    assert x_link(_item(tags=links)) == "https://example.org/page"
    assert payload_links("x", _item(tags=links)) == links["links"]


def test_media_it_cannot_read_is_unknown_not_none():
    assert media.x(_item(media=[{"url": "https://pbs.example/p.jpg"}])) is None
    assert media.x(_item(media=None)) is None


def test_a_flat_quoted_post_with_text_is_read():
    text, kinds = media.x_text(_item(quoted_post={"id": "1", "text": "the quoted words"}))
    assert text == "the quoted words" and kinds == ["quoted_post"]
    assert media.x_text(_item()) == (None, [])
