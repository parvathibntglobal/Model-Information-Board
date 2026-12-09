"""One domain's page (judge/industry_ai/view.py `industry_ai_domain_view`; #665 review,
point 4), on the disposable test database (TEST_DATABASE_URL).

The labels are written straight into `iai_item`, so these tests pin the PAGE's SQL,
not the rules that would have chosen the labels. What they pin:
  * the three tabs (kept, below the show bar, filtered out) never overlap, "kept" and
    "below the show bar" add up to the summary card's kept posts, and a watch-list
    post filed here by its words is in none (it is on AI Watch);
  * a post waiting for its labels (#663: verdict 'dropped', drop_stage 'pending') is
    in no tab, and never counted as filtered out;
  * a filter narrows both the posts and the breakdowns;
  * a post whose text retention cleared comes back with no excerpt and its date, and
    a Hacker News item with no title left is "unknown", never guessed a comment;
  * a long post is cut at EXCERPT_CHARS, a short one is shown whole;
  * an unknown domain or a bad tab is refused.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from collect.industry_ai.rules import Item

NOW = datetime.now(UTC)
D = "marketing"


@pytest.fixture
def conn(test_dsn):
    from collect.db import apply_schema, connect
    from tests.conftest import assert_disposable, assert_safe_target

    assert_safe_target(test_dsn)
    connection = connect(test_dsn)
    try:
        assert_disposable(connection, test_dsn)
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        apply_schema(connection)
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _item(iid, *, title="", body="", hints=(D,), days=1):
    platform, external = iid.split(":", 1)
    return Item(
        id=iid,
        platform=platform,
        external_id=external,
        url=f"https://e.x/{iid}",
        title=title,
        body=body,
        created_at=NOW - timedelta(days=days),
        author_id=f"a-{iid}",
        engagement={"likes": 3},
        domain_hints=set(hints),
        query_keys={f"iai:{D}:{platform}:q"},
    )


def _label(
    conn,
    iid,
    *,
    verdict="kept",
    stage=None,
    reason=None,
    domains=(D,),
    flags=(),
    content_type="discussion",
    terms=("ad copy",),
    ai=("ChatGPT",),
    signals=None,
):
    conn.execute(
        "UPDATE iai_item SET verdict = %s, drop_stage = %s, drop_reason = %s, domains = %s, "
        "flags = %s, content_type = %s, matched_terms = %s, ai_terms = %s, "
        "score_signals = %s WHERE id = %s",
        (
            verdict,
            stage,
            reason,
            list(domains),
            list(flags),
            content_type,
            json.dumps({D: {"terms": list(terms), "groups": {}}}),
            list(ai),
            None if signals is None else list(signals),
            iid,
        ),
    )


@pytest.fixture
def page(conn):
    """Seven posts under one domain, one of each case the page must keep apart."""
    from collect.industry_ai import store

    store.start_run(
        conn, "iai-dv", mode="harvest", domains=[D], platforms=["reddit"], pipeline_version="test"
    )
    long_body = "We used ChatGPT to draft our ad copy. " * 40  # well over EXCERPT_CHARS
    store.upsert_items(
        conn,
        [
            _item("reddit:t3_k1", title="Ad copy with ChatGPT", body=long_body),
            _item("x:k2", body="Short post: ChatGPT wrote our ad copy."),
            _item("hackernews:c1", title="", body="An old post about ad copy and ChatGPT."),
            _item("bluesky:w1", body="Watched: ChatGPT for ad copy.", hints=()),
            _item("reddit:t3_d1", title="Ad copy tips", body="No AI named here at all."),
            _item("reddit:t3_p1", title="Saved, not yet labelled", body="ChatGPT ad copy."),
            _item("x:b1", body="ChatGPT for ad copy, anyone?"),
        ],
        run_id="iai-dv",
    )
    _label(conn, "reddit:t3_k1")
    _label(conn, "x:k2", content_type="how_to")
    _label(conn, "hackernews:c1")
    # Kept and counted, below the show bar (iai-15): its own tab, not "kept".
    _label(conn, "x:b1", flags=("below_score_bar",))
    _label(conn, "bluesky:w1", flags=(f"domain_from_terms:{D}",))
    _label(
        conn,
        "reddit:t3_d1",
        verdict="dropped",
        stage="sieve",
        reason="no_ai_term",
        domains=(),
        content_type=None,
        ai=(),
    )
    # What #663 leaves behind when labelling fails: never filtered out.
    _label(
        conn,
        "reddit:t3_p1",
        verdict="dropped",
        stage="pending",
        reason="not_labelled",
        domains=(),
        content_type=None,
        ai=(),
    )
    conn.execute(
        "UPDATE iai_item SET title = '', body = '', text_cleared_at = now() "
        "WHERE id = 'hackernews:c1'"
    )
    conn.commit()
    return conn


def _view(conn, **kw):
    from judge.industry_ai.view import industry_ai_domain_view

    return industry_ai_domain_view(conn, D, **kw)


def _ids(view):
    return {it["id"] for it in view["items"]}


def test_the_tabs_never_overlap_and_match_the_card(page):
    from judge.industry_ai.view import industry_ai_view

    kept, dropped = (_view(page, scope=s) for s in ("kept", "dropped"))
    assert kept["scopes"] == {"kept": 3, "dropped": 1}
    assert _ids(kept) == {"reddit:t3_k1", "x:k2", "hackernews:c1"}
    assert _ids(dropped) == {"reddit:t3_d1"}
    assert not _ids(kept) & _ids(dropped)
    every = _ids(kept) | _ids(dropped)
    assert "bluesky:w1" not in every, "filed by its words: on AI Watch"
    # BELOW THE BAR: counted, never listed (no tab since 2026-12-07, anooj), and never
    # silently gone - the payload says how many, for the Kept tab's note (rule 4).
    assert "x:b1" not in every and kept["below_bar"] == 1

    # The card counts every kept post, and says how many of them are below the bar.
    card = {d["key"]: d for d in industry_ai_view(page)["domains"]}[D]
    assert card["kept"] == kept["scopes"]["kept"] + kept["below_bar"]
    assert card["below_bar"] == 1


def test_below_the_bar_is_no_longer_a_scope_a_page_can_list(page):
    from judge.industry_ai.view import BadFilter

    with pytest.raises(BadFilter, match="scope"):
        _view(page, scope="below_bar")


def test_a_post_waiting_for_its_labels_is_never_filtered_out(page):
    dropped = _view(page, scope="dropped")
    assert "reddit:t3_p1" not in _ids(dropped)
    assert [r["value"] for r in dropped["facets"]["reason"]] == ["no_ai_term"]
    assert dropped["matching"] == 1


def test_a_filter_narrows_the_posts_and_the_breakdowns(page):
    view = _view(page, filters={"platform": "reddit"})
    assert _ids(view) == {"reddit:t3_k1"} and view["matching"] == 1
    assert [r["value"] for r in view["facets"]["platform"]] == ["reddit"]
    assert [r["value"] for r in view["facets"]["type"]] == ["discussion"]
    assert _view(page, filters={"type": "how_to"})["matching"] == 1
    assert _view(page, filters={"term": "ad copy"})["matching"] == 3
    assert _view(page, filters={"q": "100%_off"})["matching"] == 0, "% and _ are literal"


def test_a_cleared_post_has_no_text_and_an_untitled_hn_item_is_unknown(page):
    c1 = {it["id"]: it for it in _view(page)["items"]}["hackernews:c1"]
    assert c1["text_cleared_at"] and c1["excerpt"] == "" and c1["title"] == ""
    assert c1["kind"] == "unknown", "no title left: never guessed a comment (rule 6)"
    assert _view(page)["text_cleared"] == 1


def test_a_long_post_is_cut_and_a_short_one_shown_whole(page):
    from judge.industry_ai.view import EXCERPT_CHARS

    items = {it["id"]: it for it in _view(page)["items"]}
    assert (
        len(items["reddit:t3_k1"]["excerpt"]) == EXCERPT_CHARS
        and items["reddit:t3_k1"]["excerpt_cut"]
    )
    assert items["x:k2"]["excerpt"] == "Short post: ChatGPT wrote our ad copy."
    assert not items["x:k2"]["excerpt_cut"]
    assert items["reddit:t3_k1"]["kind"] == "post" and items["x:k2"]["kind"] == "post"


def test_an_unknown_domain_or_a_bad_tab_is_refused(page):
    from judge.industry_ai.view import BadFilter, DomainNotFound, industry_ai_domain_view

    with pytest.raises(DomainNotFound):
        industry_ai_domain_view(page, "no_such_domain")
    with pytest.raises(BadFilter):
        _view(page, scope="everything")
    with pytest.raises(BadFilter):
        _view(page, scope="from_watch")
    with pytest.raises(DomainNotFound):
        industry_ai_domain_view(page, "general")  # General AI is on AI Watch (2026-11-25)


# ── MOST USEFUL FIRST (anooj, 2026-12-07) ────────────────────────────────────────


@pytest.fixture
def useful(page):
    """`page` plus a newest post that only sells and an older first-hand use case, with
    the signals the pipeline would have recorded (iai-16). The cleared Hacker News post
    keeps NULL: labelled before iai-16, so it cannot be placed."""
    from collect.industry_ai import store

    store.upsert_items(
        page,
        [
            _item("x:p9", body="Comment AI and I'll send you the full ad copy workflow.", days=0),
            _item("reddit:t3_u9", title="",
                  body="I used Claude to reconcile our supplier invoices before month-end close.",
                  days=5),
        ],
        run_id="iai-dv",
    )
    # Under the contract: k1 = +1 +2, u9 = -1 +2, k2 = +1 -1, p9 = -1 -3.
    _label(page, "reddit:t3_k1", signals=["words_200_plus", "use_case_story"])
    _label(page, "reddit:t3_u9", signals=["words_under_60", "use_case_story"])
    _label(page, "x:k2", content_type="how_to", signals=["type_how_to", "words_under_60"])
    _label(page, "x:p9", signals=["words_under_60", "selling_pitch"])
    page.commit()
    return page


def test_most_useful_first_orders_the_kept_tab_and_hides_nothing(useful):
    """The contract's points over each post's recorded signals: the long first-hand post
    first, then the short use case, then the plain how-to, then the pitch; the post
    with no signals recorded cannot be placed and comes last (rule 6), and the payload
    counts it. Newest first would put the pitch on top."""
    newest = [it["id"] for it in _view(useful)["items"]]
    assert newest[0] == "x:p9"
    got = _view(useful, sort="useful")
    order = [it["id"] for it in got["items"]]
    assert order == ["reddit:t3_k1", "reddit:t3_u9", "x:k2", "x:p9", "hackernews:c1"]
    assert got["unplaced"] == 1
    # An ORDER, never a filter: the same posts and counts as newest first (rule 8).
    assert set(order) == set(newest) and got["matching"] == _view(useful)["matching"]
    # A page of it is a slice of the same order.
    page2 = _view(useful, sort="useful", offset=1, limit=2)
    assert [it["id"] for it in page2["items"]] == ["reddit:t3_u9", "x:k2"]


def test_the_order_reads_the_contracts_points(useful, monkeypatch):
    """The points are the contract's, read where the list is sorted: turn the pitch's
    -3 into +9 and the pitch comes first."""
    from judge.industry_ai import view

    real = view._contract()
    flipped = {**real, "score": {**real["score"],
                                 "order_points": {**real["score"]["order_points"],
                                                  "selling_pitch": 9}}}
    monkeypatch.setattr(view, "_contract", lambda: flipped)
    assert _view(useful, sort="useful")["items"][0]["id"] == "x:p9"


def test_the_order_leaves_out_bluesky_and_the_bar_still_reads_it():
    """#726 review: Bluesky's -1 is held out of the order's sum until the platform
    points are re-fitted (#719's decision), and only there - the bar still has it."""
    import json

    from judge.industry_ai import view

    real = view._contract()
    summed = json.loads(view._useful_points(real))
    assert real["score"]["order_leaves_out"] == ["platform_bluesky"]
    assert "platform_bluesky" not in summed
    assert real["score"]["points"]["platform_bluesky"] == -1
    assert summed["platform_hackernews"] == real["score"]["points"]["platform_hackernews"]
    assert summed["selling_pitch"] == real["score"]["order_points"]["selling_pitch"]


def test_posts_it_cannot_place_are_counted_only_under_that_order(useful):
    """#726 review: the count is read only under "most useful first", so it is made only
    there. None under any other order is "not counted", never zero (rule 6)."""
    assert _view(useful)["unplaced"] is None
    assert _view(useful, sort="useful")["unplaced"] == 1


def test_most_useful_first_sends_no_points(useful):
    """Rule 3, first exception: the points sort the list and are discarded. A post comes
    back with exactly what it carries under any other order."""
    by_new = {it["id"]: it for it in _view(useful)["items"]}
    for it in _view(useful, sort="useful")["items"]:
        assert it == by_new[it["id"]]


def test_most_useful_first_is_the_kept_tabs_alone(useful):
    from judge.industry_ai.view import BadFilter, ai_watch_posts

    with pytest.raises(BadFilter, match="Kept tab only"):
        _view(useful, scope="dropped", sort="useful")
    with pytest.raises(BadFilter, match="sort"):
        ai_watch_posts(useful, sort="useful")


def test_a_domain_is_matched_with_contains_so_its_index_is_used():
    """2026-12-08: `%(d)s = ANY(domains)` cannot use the GIN index, so every count on
    a domain page read all of iai_item; `@>` reads the index. The tests above pin
    that the rows are the same; this pins the form, because the slow one passes
    them too."""
    from pathlib import Path

    src = (Path(__file__).resolve().parents[1] / "judge" / "industry_ai" / "view.py").read_text(
        encoding="utf-8"
    )
    code = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
    for column in ("domains", "domain_hints"):
        assert f"= ANY({column})" not in code, column
        assert f"{column} @> ARRAY[%(d)s]::text[]" in code, column
