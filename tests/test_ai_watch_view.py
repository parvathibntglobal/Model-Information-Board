"""AI Watch (judge/industry_ai/view.py `ai_watch_view`, `ai_watch_posts`; 2026-11-25),
on the disposable test database (TEST_DATABASE_URL).

Labels are written straight into `iai_item`, so these pin the PAGES' SQL, not the rules
that would have chosen the labels. What they pin:
  * every stored post is on exactly one page: AI Watch when a watch list found it,
    whatever else did (iai-20); the old keyword search's archive (AI in industries)
    when only keyword queries did (rule 7);
  * a watched source's yield counts every post it found, and lists a source the
    contract no longer names apart;
  * an X account's yield is read from the handle in each post's link;
  * the post lists' scopes never overlap, filters narrow them, a post waiting for its
    labels (#663) is in none, and a bad scope is refused.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from collect.industry_ai.rules import Item

NOW = datetime.now(UTC)
REDDIT_KEY = "watch:reddit:r/ClaudeAI"  # in contract/industry_ai.yaml watch.reddit
GONE_KEY = "watch:reddit:r/no_longer_watched_here"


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


def _item(iid, keys, *, url=None, hints=()):
    platform, external = iid.split(":", 1)
    return Item(
        id=iid, platform=platform, external_id=external, url=url or f"https://e.x/{iid}",
        title="", body=f"A post about ChatGPT ({iid}).", created_at=NOW - timedelta(days=1),
        author_id=f"a-{iid}", engagement={"likes": 2}, domain_hints=set(hints),
        query_keys=set(keys),
    )


def _label(conn, iid, *, verdict="kept", stage=None, reason=None, domains=(), flags=()):
    conn.execute(
        "UPDATE iai_item SET verdict = %s, drop_stage = %s, drop_reason = %s, domains = %s, "
        "flags = %s, content_type = 'discussion' WHERE id = %s",
        (verdict, stage, reason, list(domains), list(flags), iid),
    )


@pytest.fixture
def page(conn):
    from collect.industry_ai import store

    store.start_run(conn, "iai-aw", mode="harvest", domains=["marketing"],
                    platforms=["reddit", "x"], pipeline_version="test")
    store.upsert_items(conn, [
        # k1 is the keyword archive's (keyword queries only); k2, which a watch list
        # found too, is an AI Watch post since iai-20.
        _item("reddit:t3_k1", ["iai:marketing:reddit:q"], hints=["marketing"]),
        _item("reddit:t3_k2", ["iai:marketing:reddit:q", REDDIT_KEY], hints=["marketing"]),
        # The observer's: General AI, a mention, a drop, a waiting post, a gone source.
        _item("reddit:t3_g1", [REDDIT_KEY]),
        _item("reddit:t3_m1", [REDDIT_KEY]),
        _item("reddit:t3_d1", [REDDIT_KEY]),
        _item("reddit:t3_p1", [REDDIT_KEY]),
        _item("reddit:t3_o1", [GONE_KEY]),
        # An X post from a clubbed watch query, read by the handle in its link.
        _item("x:1", ["watch:x:(from:karpathy OR from:simonw)"],
              url="https://x.com/Karpathy/status/1"),
    ], run_id="iai-aw")
    _label(conn, "reddit:t3_k1", domains=["marketing"])
    # As iai-20 labels it: an AI Watch post, filed by its own terms.
    _label(conn, "reddit:t3_k2", domains=["marketing"], flags=["domain_from_terms:marketing"])
    _label(conn, "reddit:t3_g1", flags=["general_ai"])
    _label(conn, "reddit:t3_m1", domains=["marketing"], flags=["domain_from_terms:marketing"])
    _label(conn, "reddit:t3_d1", verdict="dropped", stage="sieve", reason="no_ai_term")
    _label(conn, "reddit:t3_p1", verdict="dropped", stage="pending", reason="not_labelled")
    _label(conn, "reddit:t3_o1", flags=["general_ai"])
    _label(conn, "x:1", flags=["general_ai"])
    conn.commit()
    return conn


def test_every_post_is_on_exactly_one_page(page):
    from judge.industry_ai.view import KEYWORD_ARM, ai_watch_view

    watch = ai_watch_view(page)
    (total,) = page.execute("SELECT count(*) FROM iai_item").fetchone()
    archive = page.execute(f"SELECT count(*), count(*) FILTER (WHERE verdict = 'kept') "
                           f"FROM iai_item WHERE {KEYWORD_ARM}").fetchone()
    assert archive[0] + watch["collected"] == total == 8
    assert archive == (1, 1)
    assert (watch["kept"], watch["general"], watch["mentions"]) == (5, 3, 2)
    assert (watch["filtered"], watch["pending"]) == (1, 1)
    assert watch["mentioned"][0]["key"] == "marketing" and watch["mentioned"][0]["items"] == 2


def test_a_sources_yield_counts_what_it_found_and_names_a_gone_source(page):
    from judge.industry_ai.view import ai_watch_view

    src = ai_watch_view(page)["sources"]
    claude = next(s for s in src if s.get("key") == REDDIT_KEY)
    # k2 (also found by keyword), g1, m1, d1 and the waiting p1: found = kept + filtered
    # + waiting (#673 review, point 5); k2 is an AI Watch post since iai-20.
    assert (claude["found"], claude["kept"], claude["filtered"], claude["waiting"]) == (5, 3, 1, 1)
    assert "also_keyword" not in claude and "kept_keyword" not in claude
    assert claude["listed"] and claude["source"] == "r/ClaudeAI"
    gone = next(s for s in src if s.get("key") == GONE_KEY)
    assert not gone["listed"] and gone["found"] == 1
    karpathy = next(s for s in src if s.get("account") == "karpathy")
    assert karpathy["listed"] and karpathy["kept"] == 1, "read from the link's handle"
    simonw = next(s for s in src if s.get("account") == "simonw")
    assert simonw["found"] == 0 and simonw["newest"] is None


def test_the_feed_takes_sources_in_turn(conn):
    # 2026-11-27, the AI Watch review, item 8: a busy community cannot fill the first
    # screens. Platforms in turn; within one, sources in turn (newest source first);
    # each source's newest post first. Every post is still listed.
    from collect.industry_ai import store
    from judge.industry_ai.view import BadFilter, ai_watch_posts

    busy, quiet = "watch:reddit:r/ClaudeAI", "watch:reddit:r/LocalLLaMA"

    def post(iid, key, hours, url=None):
        it = _item(iid, [key], url=url)
        it.created_at = NOW - timedelta(hours=hours)
        return it

    store.start_run(conn, "iai-turn", mode="harvest", domains=["marketing"],
                    platforms=["reddit", "x"], pipeline_version="test")
    store.upsert_items(conn, [
        post("reddit:t3_b1", busy, 1), post("reddit:t3_b2", busy, 2),
        post("reddit:t3_b3", busy, 3), post("reddit:t3_b4", busy, 4),
        post("reddit:t3_q1", quiet, 5), post("reddit:t3_q2", quiet, 6),
        # Two X accounts from ONE clubbed query: each account is its own source.
        post("x:1", "watch:x:(from:karpathy OR from:simonw)", 7,
             url="https://x.com/karpathy/status/1"),
        post("x:2", "watch:x:(from:karpathy OR from:simonw)", 8,
             url="https://x.com/karpathy/status/2"),
        post("x:3", "watch:x:(from:karpathy OR from:simonw)", 9,
             url="https://x.com/simonw/status/3"),
    ], run_id="iai-turn")
    for iid in ("reddit:t3_b1", "reddit:t3_b2", "reddit:t3_b3", "reddit:t3_b4",
                "reddit:t3_q1", "reddit:t3_q2", "x:1", "x:2", "x:3"):
        _label(conn, iid, flags=["general_ai"])
    conn.commit()

    def ids(**kw):
        return [i["id"] for i in ai_watch_posts(conn, limit=100, **kw)["items"]]

    # Reddit's queue: b1 q1 b2 q2 b3 b4 (busy has the newest post, so it goes first).
    # X's: x:1 x:3 x:2 (karpathy, simonw, karpathy). The platforms alternate, reddit
    # first (alphabetical), until X runs out.
    assert ids() == ["reddit:t3_b1", "x:1", "reddit:t3_q1", "x:3", "reddit:t3_b2", "x:2",
                     "reddit:t3_q2", "reddit:t3_b3", "reddit:t3_b4"]
    assert ids(sort="newest")[:3] == ["reddit:t3_b1", "reddit:t3_b2", "reddit:t3_b3"]
    # Pages join up: the same order, cut at any offset.
    first = ai_watch_posts(conn, limit=4)["items"]
    rest = ai_watch_posts(conn, offset=4, limit=100)["items"]
    assert [i["id"] for i in first + rest] == ids()
    # A filter narrows the turn to what it keeps.
    assert ids(filters={"platform": "reddit"}) == [
        "reddit:t3_b1", "reddit:t3_q1", "reddit:t3_b2", "reddit:t3_q2",
        "reddit:t3_b3", "reddit:t3_b4"]
    with pytest.raises(BadFilter):
        ai_watch_posts(conn, sort="random")


def test_the_domain_pages_do_not_offer_in_turn():
    from judge.industry_ai.view import SORTS, WATCH_SORTS

    assert "in_turn" not in SORTS and WATCH_SORTS[0] == "in_turn"


def test_a_sources_flagged_posts_are_counted_flag_by_flag(page):
    # 2026-11-27, the AI Watch review, item 8: kept posts carrying a review flag, per
    # source and per X account. Other flags (general_ai, person:...) are not review flags.
    from judge.industry_ai.view import ai_watch_view

    _label(page, "reddit:t3_g1", flags=["general_ai", "support_chatter"])
    _label(page, "reddit:t3_m1", domains=["marketing"],
           flags=["domain_from_terms:marketing", "support_chatter", "heavy_poster"])
    _label(page, "x:1", flags=["general_ai", "reply_fragment"])
    page.commit()
    src = ai_watch_view(page)["sources"]
    claude = next(s for s in src if s.get("key") == REDDIT_KEY)
    assert (claude["kept"], claude["flagged"]) == (3, 2)
    assert claude["flags"] == {"heavy_poster": 1, "support_chatter": 2}
    karpathy = next(s for s in src if s.get("account") == "karpathy")
    assert (karpathy["flagged"], karpathy["flags"]) == (1, {"reply_fragment": 1})
    simonw = next(s for s in src if s.get("account") == "simonw")
    assert (simonw["flagged"], simonw["flags"]) == (0, {})


def test_the_post_lists_never_overlap_and_filters_narrow_them(page):
    from judge.industry_ai.view import WATCH_SCOPES, ai_watch_posts

    ids = {s: {it["id"] for it in ai_watch_posts(page, scope=s)["items"]} for s in WATCH_SCOPES}
    assert ids["general"] == {"reddit:t3_g1", "reddit:t3_o1", "x:1"}
    assert ids["mentions"] == {"reddit:t3_m1", "reddit:t3_k2"}
    assert ids["kept"] == ids["general"] | ids["mentions"]
    # KEPT POSTS ONLY (2026-12-15): a dropped post and one waiting for its labels are
    # counted (ai_watch_view) and listed in no scope.
    assert WATCH_SCOPES == ("general", "mentions", "kept")
    assert not {"reddit:t3_d1", "reddit:t3_p1"} & set().union(*ids.values())

    assert ai_watch_posts(page, scope="kept", filters={"platform": "x"})["matching"] == 1
    assert ai_watch_posts(page, scope="kept", filters={"account": "KARPATHY"})["matching"] == 1
    assert ai_watch_posts(page, scope="kept", filters={"source": GONE_KEY})["matching"] == 1
    m = ai_watch_posts(page, scope="mentions", filters={"domain": "marketing"})
    assert m["matching"] == 2 and m["facets"]["domain"] == [{"value": "marketing", "items": 2}]
    assert {s: ai_watch_posts(page, scope=s)["matching"] for s in WATCH_SCOPES} == {
        "general": 3, "mentions": 2, "kept": 5}


def test_the_general_feed_leaves_out_posts_kept_only_on_the_flag(page):
    """iai-21 (#766, anooj's answer C): a post kept only on `no_ai_term` stays out of
    the default General AI feed and its chart, old or new; it is in Every kept post,
    under the Flag filter, and counted beside General AI."""
    from judge.industry_ai.view import ai_watch_posts, ai_watch_view

    _label(page, "reddit:t3_g1", flags=["general_ai", "no_ai_term"])
    page.commit()
    general = {i["id"] for i in ai_watch_posts(page, scope="general")["items"]}
    kept = {i["id"] for i in ai_watch_posts(page, scope="kept")["items"]}
    assert "reddit:t3_g1" not in general and "reddit:t3_g1" in kept
    flagged = ai_watch_posts(page, scope="kept", filters={"flag": "no_ai_term"})["items"]
    assert [i["id"] for i in flagged] == ["reddit:t3_g1"]
    view = ai_watch_view(page)
    assert (view["general"], view["general_no_ai_term"]) == (3, 1)
    assert sum(view["general_by_type"].values()) == 2, "the chart matches the feed"


def test_a_bad_scope_is_refused(page):
    from judge.industry_ai.view import BadFilter, ai_watch_posts

    for scope in ("everything", "dropped", "unread"):
        with pytest.raises(BadFilter):
            ai_watch_posts(page, scope=scope)


def test_the_flag_group_word_stage_and_run_filters(page):
    """The filters the industry pages had and AI Watch lacked (2026-12-15), and "found
    in run", each with its values offered as a facet."""
    from judge.industry_ai.view import ai_watch_posts

    page.execute("UPDATE iai_item SET groups = %s, stage_guess = 'pilot', ai_terms = %s, "
                 "matched_terms = %s::jsonb WHERE id = 'reddit:t3_m1'",
                 (["marketing/seo"], ["ChatGPT"],
                  '{"marketing": {"terms": ["seo", "ad copy"]}, "_ai_terms": {"where": {}}}'))
    page.execute("UPDATE iai_item SET flags = flags || '{support_chatter}' "
                 "WHERE id = 'reddit:t3_g1'")
    page.commit()

    def got(**f):
        return {i["id"] for i in ai_watch_posts(page, scope="kept", filters=f)["items"]}

    assert got(flag="support_chatter") == {"reddit:t3_g1"}
    # "Without flag" (2026-12-17): every kept post but the ones carrying it.
    assert got(not_flag="support_chatter") == got() - {"reddit:t3_g1"}
    m1 = {"reddit:t3_m1"}
    assert got(group="marketing/seo") == got(stage="pilot") == got(term="ad copy") == m1
    assert got(ai_term="ChatGPT") == {"reddit:t3_m1"}
    assert got(run="iai-aw") == got()
    facets = ai_watch_posts(page, scope="kept")["facets"]
    flags = {r["value"] for r in facets["flag"]}
    assert "support_chatter" in flags and not any(":" in v for v in flags)
    assert {r["value"] for r in facets["term"]} == {"seo", "ad copy"}
    assert facets["group"] == [{"value": "marketing/seo", "items": 1}]
    assert facets["run"] == [{"value": "iai-aw", "items": 5}]
    names = ai_watch_posts(page, scope="kept")["group_names"]
    assert all("/" in k for k in names)
    # #763 review, point 3: with an industry picked, each post shows that industry's
    # matched words; with none picked, none (a post can match several).
    picked = ai_watch_posts(page, scope="mentions", filters={"domain": "marketing"})["items"]
    assert {i["id"]: i["terms"] for i in picked}["reddit:t3_m1"] == ["seo", "ad copy"]
    assert all(i["terms"] == [] for i in ai_watch_posts(page, scope="kept")["items"])


def test_admin_counts_each_agents_posts_as_its_page_does(page):
    """Admin's two sections (AI in industries, AI Watch) show each agent's own posts."""
    from judge.industry_ai.view import industry_ai_admin

    arms = industry_ai_admin(page)["arms"]
    assert arms == {"keyword": {"stored": 1, "kept": 1, "pending": 0, "unread": 0},
                    "watch": {"stored": 7, "kept": 5, "pending": 1, "unread": 0}}


def test_the_last_run_shown_is_the_observers(page):
    """A newer relabel (no watch query) must not date the observer (#673 review, point 1);
    Admin's AI Watch runs are the observer's only."""
    from collect.industry_ai import store
    from judge.industry_ai.view import ai_watch_view, industry_ai_admin

    store.start_run(page, "iai-relabel", mode="relabel", domains=[], platforms=[],
                    pipeline_version="test")
    page.execute("UPDATE iai_run SET started_at = now() + interval '1 hour' "
                 "WHERE id = 'iai-relabel'")
    page.execute("""UPDATE iai_run SET queries = '[{"domain": "watch", "platform": "reddit",
                 "requests": 1}]'::jsonb WHERE id = 'iai-aw'""")
    page.commit()
    assert ai_watch_view(page)["last_run"]["mode"] == "harvest"
    admin = industry_ai_admin(page)
    # Admin lists AI Watch's runs only: the relabel read no watch list.
    assert len(admin["watch_runs"]) == 1 and "runs" not in admin


def test_an_x_link_naming_nobody_is_no_account(page):
    """`x.com/i/status/` is X's anonymous form (rules.handle_of): never an account "i"."""
    from collect.industry_ai import store
    from judge.industry_ai.view import ai_watch_view

    store.upsert_items(page, [_item("x:2", ["watch:x:(from:karpathy)"],
                                    url="https://x.com/i/status/2")], run_id="iai-aw")
    _label(page, "x:2", flags=["general_ai"])
    page.commit()
    src = ai_watch_view(page)["sources"]
    assert not any(s.get("account") == "i" for s in src)
    nobody = next(s for s in src if s["platform"] == "x" and s.get("account") is None)
    assert nobody["source"] == "no account in the link" and not nobody["listed"]


def _read(conn, iid, kind, confidence, state="answered"):
    conn.execute("INSERT INTO iai_kind_read (item_id, state, kind, confidence, pipeline_version) "
                 "VALUES (%s, %s, %s, %s, 't')", (iid, state, kind, confidence))


def _ids(got):
    return sorted(it["id"] for it in got["items"])


def test_jev_leaves_a_hidden_post_out_of_the_list_and_counts_it(page):
    """JEV DECIDES (2026-12-21, Anooj's conditions 3 and 4 on #760): the list leaves out a
    kept post the hide rule names, says how many, and every total still counts it. A
    "Jev says" filter lists it; a post under the floor or of another kind stays."""
    from judge.industry_ai.view import ai_watch_posts, ai_watch_view

    _read(page, "reddit:t3_g1", "selling", 0.95)     # hidden
    _read(page, "reddit:t3_m1", "selling", 0.85)     # under the 0.9 floor: stays
    _read(page, "reddit:t3_o1", "opinion", 0.99)     # not a hidden kind: stays
    page.commit()
    kept = ai_watch_posts(page, scope="kept")
    assert "reddit:t3_g1" not in _ids(kept) and kept["matching"] == 4
    assert kept["jev_rule"]["deciding"] and kept["jev_rule"]["hidden"] == 1
    assert kept["jev_rule"]["min_confidence"] == 0.9 and kept["jev_rule"]["kinds"] == ["selling"]
    assert "sql" not in kept["jev_rule"] and "params" not in kept["jev_rule"]
    # Counted, not dropped: the totals do not move; hidden is said of how many answered.
    watch = ai_watch_view(page)
    assert watch["kept"] == 5 and watch["general"] == 3
    assert (watch["jev"]["deciding"], watch["jev"]["hidden"], watch["jev"]["of"]) == (True, 1, 3)
    # One click lists them, and the facet counts what that filter lists.
    listed = ai_watch_posts(page, scope="kept", filters={"jev": "would_hide"})
    assert _ids(listed) == ["reddit:t3_g1"] and listed["jev_rule"]["hidden"] is None
    assert {"value": "would_hide", "items": 1} in kept["facets"]["jev"]
    # Filtering by kind lists every post of that kind, hidden or not.
    assert _ids(ai_watch_posts(page, scope="kept", filters={"jev": "selling"})) == [
        "reddit:t3_g1", "reddit:t3_m1"]
    # The other filters narrow it too, and the hidden count follows them.
    narrowed = ai_watch_posts(page, scope="kept", filters={"platform": "reddit"})
    assert narrowed["jev_rule"]["hidden"] == 1 and "reddit:t3_g1" not in _ids(narrowed)


def _shadow(monkeypatch, tmp_path, **changes):
    import yaml

    from judge.industry_ai import kind_read

    raw = yaml.safe_load(kind_read.CONTRACT.read_text(encoding="utf-8"))
    for key, value in changes.items():
        if value is ...:
            del raw["kind_read"][key]
        else:
            raw["kind_read"][key] = value
    p = tmp_path / "industry_ai.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    monkeypatch.setattr(kind_read, "CONTRACT", p)


def test_in_shadow_the_list_hides_nothing(page, monkeypatch, tmp_path):
    from judge.industry_ai.view import ai_watch_posts, ai_watch_view, jev_hidden_posts

    _read(page, "reddit:t3_g1", "selling", 0.95)
    page.commit()
    _shadow(monkeypatch, tmp_path, affects_labels=False)
    got = ai_watch_posts(page, scope="kept")
    assert got["matching"] == 5 and got["jev_rule"]["deciding"] is False
    assert got["jev_rule"]["hidden"] is None
    assert ai_watch_view(page)["jev"]["deciding"] is False
    # Admin still lists what it WOULD hide, and says it is in shadow.
    admin = jev_hidden_posts(page)
    assert admin["deciding"] is False and admin["hidden"] == 1


def test_a_hide_rule_that_cannot_be_read_hides_nothing_and_says_so(page, monkeypatch, tmp_path):
    """Rule 12: a bad block never becomes a silently unhidden list. The page gets the reason."""
    from judge.industry_ai.view import ai_watch_posts, jev_hidden_posts

    _read(page, "reddit:t3_g1", "selling", 0.95)
    page.commit()
    _shadow(monkeypatch, tmp_path, hide=...)
    got = ai_watch_posts(page, scope="kept")
    assert got["matching"] == 5 and "hide" in got["jev_rule"]["error"]
    assert jev_hidden_posts(page)["items"] == []


def test_admin_lists_each_hidden_post_with_its_confidence(page):
    """Anooj's condition 3: Admin lists them, newest first, with what it was sure of."""
    from judge.industry_ai.view import BadFilter, jev_hidden_posts

    _read(page, "reddit:t3_g1", "selling", 0.97)
    _read(page, "x:1", "selling", 0.91)
    _read(page, "reddit:t3_m1", "selling", 0.5)
    page.commit()
    got = jev_hidden_posts(page)
    assert got["deciding"] and (got["hidden"], got["of"]) == (2, 3)
    assert sorted((p["id"], p["confidence"]) for p in got["items"]) == [
        ("reddit:t3_g1", 0.97), ("x:1", 0.91)]
    assert all(p["url"] and p["run"] == "iai-aw" for p in got["items"])
    assert len(jev_hidden_posts(page, offset=1, limit=1)["items"]) == 1
    with pytest.raises(BadFilter):
        jev_hidden_posts(page, limit=0)


def test_both_routes_stay_behind_the_token(monkeypatch):
    """/ai-watch/posts carries post text: a public prefix must never reach it
    (#673 review, point 3). No database needed: the gate answers first."""
    from fastapi.testclient import TestClient

    from judge.app import app

    monkeypatch.setenv("API_TOKEN", "s3cret")
    client = TestClient(app)
    assert client.get("/ai-watch").status_code == 401
    assert client.get("/ai-watch/posts").status_code == 401
    # The hidden posts carry post text: an /admin route, signed in only.
    assert client.get("/admin/industry-ai/jev-hidden").status_code == 401
