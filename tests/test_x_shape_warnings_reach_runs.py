"""X's schema-move detectors reach what a real run records (#717 review, point 1).

On 2026-12-04 the provider moved where a tweet's date and text sit, and a whole day's
posts were stored undated with nothing in any run's notes to say so. #717 counted
them on the run (`posts_without_date`, `posts_without_text`, ...), but only
`XHarvester.counts()` read those counters, and no real run calls it. These pin the
path through the Industry AI X runner (`_X.run`): the query's own line, the run's
notes, and `Harvest.adapter_counts`, which scripts/run_industry_ai.py stores in
`iai_run.counts`. No network: the search answers with posts read by `_post_of`.
"""
from __future__ import annotations

from collect.adapters.documents import _as_timestamp
from collect.adapters.x import SHAPE_FIELDS, XRun, _post_of, shape_counts, shape_warnings
from collect.industry_ai.harvest import _X, Harvest, _shape_note


def _tweet(**overrides):
    """A tweet result in the 2026-12-04 shape (key names from 4 Dec probe pages)."""
    t = {"rest_id": "2047527303824236545", "legacy": {"lang": "en"},
         "details": {"full_text": "it broke on 1M context", "created_at_ms": 1777024800000},
         "counts": {"favorite_count": 1}, "media_entities": [],
         "core": {"user_results": {"result": {"rest_id": "1", "core": {"screen_name": "a"}}}}}
    t.update(overrides)
    return t


class _Cfg:
    watch: dict = {}

    def x_pages(self, query):
        return 1


class _Harvester:
    """Answers a search with posts read from `tweets`, as the adapter would."""

    def __init__(self, tweets):
        self.tweets = tweets

    def search(self, query, search_type="Latest"):
        run = XRun(query=query, search_type=search_type, started_at=_as_timestamp(0))
        run.search_calls = 1
        for i, t in enumerate(self.tweets):
            post = _post_of({**t, "rest_id": str(2047527303824236545 + i)}, run)
            if post:
                run.posts.append(post)
        return run


def _runner(tweets) -> _X:
    r = object.__new__(_X)
    r.cfg, r.suffix, r.since = _Cfg(), "", None
    r.quota = None
    r.shape = dict.fromkeys(SHAPE_FIELDS, 0)
    r._by_pages = {1: _Harvester(tweets)}
    return r


def test_a_moved_shape_is_named_on_the_query_line_and_summed_on_the_runner():
    runner = _runner([_tweet(details={}), _tweet(details={}), _tweet()])
    items, used, detail, failure, provider = runner.run("Claude accounting")
    assert len(items) == 3 and used == 1 and failure is None
    assert "2 post(s) had no date and 2 no text" in detail
    assert runner.shape["posts_without_date"] == 2 and runner.shape["posts_without_text"] == 2
    # A second query adds to the same totals: one more undated post, one healthy.
    runner._by_pages[1] = _Harvester([_tweet(details={}), _tweet()])
    runner.run("Claude audit")
    assert runner.shape["posts_without_date"] == 3 and runner.shape["posts_without_text"] == 3


def test_a_healthy_page_says_nothing_extra():
    runner = _runner([_tweet()])
    _, _, detail, _, _ = runner.run("Claude accounting")
    assert detail == "1 page(s)"
    out = Harvest()
    _shape_note(runner, "x", out)
    assert out.notes == [] and out.adapter_counts == {}


def test_the_harvest_records_it_in_its_notes_and_adapter_counts():
    runner = _runner([_tweet(details={})])
    runner.run("Claude accounting")
    out = Harvest()
    _shape_note(runner, "watch x", out)
    assert out.adapter_counts == {"watch x": {"posts_without_date": 1, "posts_without_text": 1,
                                              "author_legacy_fallbacks": 0,
                                              "unparseable_entries": 0}}
    assert any(n.startswith("watch x: ⚠ 1 post(s) had no date") for n in out.notes)


def test_a_runner_without_detectors_adds_nothing():
    out = Harvest()
    _shape_note(object(), "reddit", out)
    assert out.notes == [] and out.adapter_counts == {}


def test_warnings_read_the_same_from_a_run_and_from_summed_counts():
    run = XRun(query="q", search_type="Latest", started_at=_as_timestamp(0))
    _post_of(_tweet(details={}), run)
    assert shape_warnings(run) == shape_warnings(shape_counts(run))
