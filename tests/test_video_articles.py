"""Blogs -> Videos (judge/video_articles.py, 2026-12-14, PROPOSED).

What one sync does with the lane's answer (insert, update, leave, withdraw, keep
what the lane deleted, refuse), and what the public reads may show: articles not
withdrawn, cards without a body, a withdrawn address that says so and shows none
of its text, and related groups named by what they share.
"""

from __future__ import annotations

import pathlib
from datetime import UTC, datetime

import psycopg
import pytest

from judge import video_articles as va

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATIONS = [ROOT / "contract" / "migrations" / name for name in (
    "20261214T1500_yt_video_article.sql", "20261217T1500_yt_video_article_format.sql",
    "20261222T1600_yt_video_article_scored_high.sql")]
T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 14, 11, 0, tzinfo=UTC)


def art(aid=1, vid="abcdefghijk", **over) -> dict:
    row = {
        "article_id": aid, "yt_video_id": vid, "title": f"Title {aid}",
        "summary": "A summary.", "body": "## One\n\nText.",
        "key_takeaways": ["One."], "tags": ["agents"], "categories": ["Software"],
        "topics": ["Industry Analysis"], "channel_name": "A channel",
        "yt_channel_id": "UCabcdefghijklmnopqrstuv", "thumbnail_url": None,
        "video_published_at": T0, "lane_updated_at": T0, "video_format": None,
        "scored_high": None,
    }
    row.update(over)
    return row


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        for m in MIGRATIONS:
            c.execute(m.read_text(encoding="utf-8"))
        c.commit()
        yield c


# ---------------------------------------------------------------- validate


def test_a_good_article_passes():
    assert va.validate(art()) == []


@pytest.mark.parametrize("over, reason", [
    ({"yt_video_id": "short"}, "11-character"),
    ({"title": "  "}, "empty title"),
    ({"title": "x" * 201}, "longer than"),
    ({"body": ""}, "empty body"),
    ({"tags": "agents"}, "tags is not a list"),
    ({"topics": None}, "topics is not a list"),
    ({"categories": "Software"}, "categories is neither"),
    ({"lane_updated_at": None}, "lane_updated_at"),
    ({"body": "Text <script>x</script>"}, "markup"),
    ({"key_takeaways": ["<b>bold</b>"]}, "markup"),
    ({"yt_channel_id": "UC/../x"}, "yt_channel_id"),
    ({"yt_channel_id": ""}, "yt_channel_id"),
])
def test_validate_names_what_is_wrong(over, reason):
    assert any(reason in r for r in va.validate(art(**over)))


def test_a_less_than_sign_in_prose_is_not_markup():
    assert va.validate(art(body="Latency fell to < 200 ms, and 3 < 4.")) == []


def test_categories_may_be_null_but_not_a_string():
    assert va.validate(art(categories=None)) == []


# -------------------------------------------------------------------- sync


def test_sync_inserts_then_leaves_alone(conn):
    got = va.sync(conn, [art(1), art(2, vid="bcdefghijkl")], {1: "completed", 2: "completed"})
    assert got["inserted"] == [1, 2]
    again = va.sync(conn, [art(1), art(2, vid="bcdefghijkl")], {1: "completed", 2: "completed"})
    assert again["unchanged"] == [1, 2] and again["inserted"] == again["updated"] == []


def test_a_changed_article_is_updated(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [art(1, body="New text.", lane_updated_at=T1)], {1: "completed"})
    assert got["updated"] == [1]
    assert conn.execute("SELECT body FROM yt_video_article").fetchone()[0] == "New text."


def test_an_article_the_lane_stops_approving_is_withdrawn_not_deleted(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [], {1: "failed"})
    assert got["withdrawn"] == [1]
    assert conn.execute("SELECT withdrawn_at IS NOT NULL FROM yt_video_article").fetchone()[0]
    assert va.published(conn) == []
    assert va.find(conn, 1) == {"article_id": 1, "withdrawn": True}


def test_a_withdrawn_article_approved_again_comes_back(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [], {1: "pending"})
    got = va.sync(conn, [art(1)], {1: "completed"})
    assert got["updated"] == [1] and len(va.published(conn)) == 1


def test_an_article_the_lane_deleted_is_kept_and_counted(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [], {})
    assert got["gone_kept"] == [1] and got["withdrawn"] == []
    assert len(va.published(conn)) == 1


def test_a_refused_article_is_stored_nowhere_and_named(conn):
    got = va.sync(conn, [art(1), art(2, title="")], {1: "completed", 2: "completed"})
    assert got["inserted"] == [1] and got["refused"] == [2]
    assert "empty title" in got["refusal_reasons"][2]
    assert conn.execute("SELECT count(*) FROM yt_video_article").fetchone()[0] == 1


def _reason(conn, aid):
    return conn.execute("SELECT withdrawn_reason FROM yt_video_article WHERE article_id = %s",
                        (aid,)).fetchone()[0]


def test_an_article_replaced_by_a_newer_one_for_its_video_is_superseded(conn):
    """#749 review point 1: the lane offers one article per video, so an older
    one stops being offered while the lane still approves it."""
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [art(2)], {1: "completed", 2: "completed"})
    assert got["inserted"] == [2] and got["superseded"] == [1] and got["withdrawn"] == []
    assert _reason(conn, 1) == "superseded"
    assert [c["article_id"] for c in va.published(conn)] == [2]


def test_a_superseded_article_returns_only_when_it_is_the_newest_again(conn):
    """#749 review, second round: a superseded row stays down while the newer one
    is offered, and comes back if the lane offers it again."""
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [art(2)], {1: "completed", 2: "completed"})
    again = va.sync(conn, [art(2)], {1: "completed", 2: "completed"})
    assert again["unchanged"] == [2] and again["updated"] == [] and _reason(conn, 1) == "superseded"
    back = va.sync(conn, [art(1)], {1: "completed", 2: "failed"})   # 2 un-approved
    assert back["updated"] == [1] and back["withdrawn"] == [2]
    assert _reason(conn, 1) is None and [c["article_id"] for c in va.published(conn)] == [1]


def test_the_lane_unapproving_then_approving_again_brings_it_back(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [], {1: "pending"})
    assert _reason(conn, 1) == "lane"
    got = va.sync(conn, [art(1)], {1: "completed"})
    assert got["updated"] == [1] and _reason(conn, 1) is None


def test_a_refused_newer_article_leaves_the_shown_one_alone(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [art(2, title="")], {1: "completed", 2: "completed"})
    assert got["refused"] == [2] and got["superseded"] == [] and got["not_eligible"] == []
    assert [c["article_id"] for c in va.published(conn)] == [1]


def test_an_approved_article_whose_video_is_no_longer_offered_is_withdrawn(conn):
    """#749 review point 3: the sync publishes only videos found through RapidAPI;
    one that stops being offered while still approved comes down, named apart."""
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [], {1: "completed"})
    assert got["not_eligible"] == [1] and got["withdrawn"] == [] and got["gone_kept"] == []
    assert _reason(conn, 1) == "not_eligible" and va.published(conn) == []


def test_the_lane_withdrawal_records_its_reason(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [], {1: "failed"})
    assert _reason(conn, 1) == "lane"


def test_a_person_withdrawal_holds_against_an_approved_changed_row(conn):
    """#749 review point 2: once the lane has deleted a row, or whatever it says,
    a person can take a page down here, with a reason, and no sync brings it back
    - not even the lane approving a changed version of it."""
    va.sync(conn, [art(1)], {1: "completed"})
    assert va.withdraw(conn, 1, "creator's request") == "withdrawn"
    assert va.withdraw(conn, 1, "again") == "already"
    assert va.withdraw(conn, 99, "no row") == "no such article"
    for _ in range(2):
        got = va.sync(conn, [art(1, body="Changed.", lane_updated_at=T1)], {1: "completed"})
        assert got["person_withdrawn"] == [1] and got["updated"] == []
    row = conn.execute("SELECT withdrawn_reason, withdrawn_note, body FROM yt_video_article"
                       ).fetchone()
    assert row == ("person", "creator's request", "## One\n\nText.")
    assert va.published(conn) == [] and va.find(conn, 1) == {"article_id": 1, "withdrawn": True}


def test_a_person_withdrawal_of_a_sync_withdrawn_row_stays_down(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [], {1: "pending"})          # the lane withdrew it
    assert va.withdraw(conn, 1, "wrong attribution") == "withdrawn"
    got = va.sync(conn, [art(1)], {1: "completed"})
    assert got["person_withdrawn"] == [1] and va.published(conn) == []


def test_a_person_withdrawal_of_a_kept_row_stays_down(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [], {})                      # the lane deleted it: kept
    assert va.withdraw(conn, 1, "creator's request") == "withdrawn"
    got = va.sync(conn, [], {})
    assert got["gone_kept"] == [] and va.published(conn) == []


@pytest.mark.parametrize("note", ["", "   ", None, "x" * (va.NOTE_MAX + 1)])
def test_a_person_withdrawal_needs_a_short_reason(conn, note):
    va.sync(conn, [art(1)], {1: "completed"})
    with pytest.raises(ValueError):
        va.withdraw(conn, 1, note)
    assert len(va.published(conn)) == 1


def test_the_note_belongs_to_a_person_withdrawal_only(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    conn.commit()
    for sql in (
        "UPDATE yt_video_article SET withdrawn_at = now(), withdrawn_reason = 'person'",
        "UPDATE yt_video_article SET withdrawn_at = now(), withdrawn_reason = 'lane', "
        "withdrawn_note = 'why'",
        "UPDATE yt_video_article SET withdrawn_note = 'why'",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(sql)
        conn.rollback()


def _between(sql: str, start: str, end: str) -> list[str]:
    part = sql.split(start, 1)[1].split(end, 1)[0]
    return [c.strip().split(" = ")[0] for c in part.split(",") if c.strip()]


def test_the_written_out_sql_lists_fields_in_order():
    """judge/video_articles.py writes its SQL out so the column audit can read it;
    this is what keeps it in step with FIELDS (a value in the wrong column)."""
    assert _between(va._STORED_SQL, "SELECT ", " FROM") == [
        "article_id", *va.FIELDS, "withdrawn_at", "withdrawn_reason"]
    assert _between(va._INSERT_SQL, "(", ")") == ["article_id", *va.FIELDS]
    assert va._INSERT_SQL.count("%s") == 1 + len(va.FIELDS)
    assert _between(va._UPDATE_SQL, "SET ", ", synced_at") == list(va.FIELDS)
    assert _between(va._CARDS_SQL, "SELECT ", " FROM") == list(va.CARD_KEYS)
    assert _between(va._ONE_SQL, "SELECT ", " FROM") == [
        *va.CARD_KEYS, "key_takeaways", "body", "withdrawn_at"]


def test_withdrawn_at_and_its_reason_go_together(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    conn.commit()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE yt_video_article SET withdrawn_at = now()")
    conn.rollback()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE yt_video_article SET withdrawn_at = now(), withdrawn_reason = 'other'")
    conn.rollback()


def test_the_card_carries_the_channel_id_for_its_link(conn):
    va.sync(conn, [art(1), art(2, vid="bcdefghijkl", yt_channel_id=None)],
            {1: "completed", 2: "completed"})
    by = {c["article_id"]: c for c in va.published(conn)}
    assert by[1]["yt_channel_id"] == "UCabcdefghijklmnopqrstuv"
    assert by[2]["yt_channel_id"] is None


def test_null_categories_stay_null(conn):
    va.sync(conn, [art(1, categories=None)], {1: "completed"})
    assert conn.execute("SELECT categories FROM yt_video_article").fetchone()[0] is None
    assert va.published(conn)[0]["categories"] is None


# ------------------------------------------------------------------- reads


def test_cards_carry_no_body_and_come_newest_video_first(conn):
    old = art(1, video_published_at=T0)
    new = art(2, vid="bcdefghijkl", video_published_at=T1)
    va.sync(conn, [old, new], {1: "completed", 2: "completed"})
    cards = va.published(conn)
    assert [c["article_id"] for c in cards] == [2, 1]
    assert "body" not in cards[0] and "key_takeaways" not in cards[0]


def test_the_format_is_copied_onto_the_card_and_null_stays_null(conn):
    """Migration 20261217T1500: the lane selection's label, or NULL when it gave
    none (unknown, never 'other', rule 6)."""
    va.sync(conn, [art(1, video_format="podcast"), art(2, vid="bcdefghijkl")],
            {1: "completed", 2: "completed"})
    by = {c["article_id"]: c for c in va.published(conn)}
    assert by[1]["video_format"] == "podcast"
    assert by[2]["video_format"] is None
    assert va.find(conn, 1)["video_format"] == "podcast"


def test_a_label_arriving_later_updates_the_row(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    got = va.sync(conn, [art(1, video_format="interview")], {1: "completed"})
    assert got["updated"] == [1]
    assert va.published(conn)[0]["video_format"] == "interview"


def test_a_format_outside_the_four_is_refused_by_validate_and_the_table(conn):
    assert "video_format is neither null nor one of" in "; ".join(
        va.validate(art(video_format="lecture")))
    va.sync(conn, [art(1)], {1: "completed"})
    conn.commit()
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE yt_video_article SET video_format = 'lecture'")
    conn.rollback()


def test_the_live_home_rule_lifts_podcasts_and_interviews_then_videos_scored_highly():
    """contract/video_articles.yaml `home_first` (anooj, 2026-12-17; the second
    group PROPOSED 2026-12-22). The threshold is not in what the API sends."""
    assert va.home_first() == {"formats": ["podcast", "interview"], "within_days": 30,
                               "scored_high": True}
    assert va.scored_high_min() == 45.0


_HIGH = ", scored_high: {min_importance: 45}"


@pytest.mark.parametrize("text", [
    "publish: rapidapi_only\n",                                   # no rule
    "home_first: {formats: [], within_days: 30" + _HIGH + "}\n",
    "home_first: {formats: [other], within_days: 30" + _HIGH + "}\n",   # 'other' lifts nothing
    "home_first: {formats: [lecture], within_days: 30" + _HIGH + "}\n",
    "home_first: {formats: [podcast]" + _HIGH + "}\n",                  # no window
    "home_first: {formats: [podcast], within_days: 0" + _HIGH + "}\n",
    "home_first: {formats: [podcast], within_days: true" + _HIGH + "}\n",
    "home_first: {formats: [podcast], within_days: 30}\n",              # no threshold
    "home_first: {formats: [podcast], within_days: 30, scored_high: {}}\n",
    "home_first: {formats: [podcast], within_days: 30, scored_high: {min_importance: 0}}\n",
    "home_first: {formats: [podcast], within_days: 30, scored_high: {min_importance: 101}}\n",
    "home_first: {formats: [podcast], within_days: 30, scored_high: {min_importance: true}}\n",
    "home_first: {formats: [podcast], within_days: 30, scored_high: {min_importance: '45'}}\n",
])
def test_a_missing_or_wrong_home_rule_refuses(tmp_path, text):
    f = tmp_path / "video_articles.yaml"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        va.home_first(f)


def test_the_lane_query_reads_the_selection_format():
    import scripts.sync_yt_video_articles as sync_script
    assert "importance_breakdown->>'format' AS video_format" in sync_script.LANE_APPROVED


def test_a_threshold_refusal_also_stops_the_sync(tmp_path):
    f = tmp_path / "video_articles.yaml"
    f.write_text("home_first: {formats: [podcast], within_days: 30}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="min_importance"):
        va.scored_high_min(f)


# ------------------------------------------------- scored highly (2026-12-22)


@pytest.mark.parametrize(("score", "want"), [
    (None, None),        # no score: unknown, never low (rule 6)
    (44.99, False), (45, True), (45.0, True), (80.5, True), (0, False),
])
def test_scored_high_is_the_answer_and_none_stays_none(score, want):
    assert va.scored_high(score, 45.0) is want


def test_the_answer_is_copied_onto_the_card_never_the_score(conn):
    va.sync(conn, [art(1, scored_high=True), art(2, vid="bcdefghijkl", scored_high=False),
                   art(3, vid="cdefghijklm")],
            {1: "completed", 2: "completed", 3: "completed"})
    by = {c["article_id"]: c for c in va.published(conn)}
    assert (by[1]["scored_high"], by[2]["scored_high"], by[3]["scored_high"]) == (True, False, None)
    assert va.find(conn, 1)["scored_high"] is True
    for card in by.values():
        assert not {k for k in card if "importance" in k or k == "score"}
    columns = {r[0] for r in conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_name = 'yt_video_article'")}
    assert "scored_high" in columns and not {c for c in columns if "importance" in c}


def test_an_answer_that_changes_updates_the_row(conn):
    va.sync(conn, [art(1, scored_high=False)], {1: "completed"})
    got = va.sync(conn, [art(1, scored_high=True)], {1: "completed"})
    assert got["updated"] == [1]
    assert va.published(conn)[0]["scored_high"] is True


def test_a_scored_high_that_is_not_a_yes_or_no_is_refused():
    assert "scored_high is neither null nor true or false" in "; ".join(
        va.validate(art(scored_high=47.5)))


def test_the_lane_query_reads_the_score_and_the_sync_keeps_it_on_the_lane():
    """The score is selected in the lane and turned into the answer there; the
    row the sync copies carries scored_high, never the score."""
    import scripts.sync_yt_video_articles as sync_script
    assert "v.importance_score" in sync_script.LANE_APPROVED
    # a trusted channel's fixed 90 is not a reading of the video (#836 review)
    assert ("WHEN v.importance_breakdown->>'auto_selected' = 'true' THEN NULL"
            in sync_script.LANE_APPROVED)
    assert "importance_score" not in va.FIELDS and "importance_score" not in va.CARD_KEYS

    row = (1, "abcdefghijk", "T", "S", "B", [], [], None, "C", None, T0, T0, [], "UCx",
           "podcast", 52.0)

    class Lane:
        def execute(self, sql, params=None):
            return [row] if "DISTINCT ON" in sql else [(1, "completed")]

    approved, _ = sync_script.read_lane(Lane(), "rapidapi_only", ["KEYWORD"])
    assert approved[0]["scored_high"] is True
    assert "importance_score" not in approved[0] and 52.0 not in approved[0].values()


def test_find_unknown_is_none(conn):
    assert va.find(conn, 99) is None


def test_related_groups_say_what_they_share_and_never_repeat(conn):
    rows = [
        art(1),
        art(2, vid="bcdefghijkl"),                                    # same channel
        art(3, vid="cdefghijklm", channel_name="Other"),              # same category
        art(4, vid="defghijklmn", channel_name="Other", categories=["Startups"]),
    ]
    va.sync(conn, rows, {r["article_id"]: "completed" for r in rows})
    got = va.find(conn, 1)
    rel = got["related"]
    assert rel["channel"] == "A channel" and [c["article_id"] for c in rel["from_channel"]] == [2]
    assert rel["category"] == "Software" and [c["article_id"] for c in rel["in_category"]] == [3]
    assert got["body"] and got["key_takeaways"] == ["One."]


# ------------------------------------------------------------------ script


def test_the_live_setting_publishes_videos_rapidapi_found_first():
    """Live since 2026-12-29 (#868). Was rapidapi_only from 2026-12-14 (#749 review)."""
    import scripts.sync_yt_video_articles as sync_script
    assert sync_script.publish_rule() == ("rapidapi_first", ["HISTORY_COLLECTION", "KEYWORD"])


_TYPES = "rapidapi_feed_types: [HISTORY_COLLECTION, KEYWORD]\n"


@pytest.mark.parametrize("text", [
    "{}",
    _TYPES,                                         # no `publish`
    "publish: everything\n" + _TYPES,               # not a mode
    "publish: all_approved\n",                      # the list is required either way
    "publish: rapidapi_only\nrapidapi_feed_types: []\n",
    "publish: rapidapi_only\nrapidapi_feed_types: HOME\n",
    "publish: rapidapi_only\nrapidapi_feed_types: ['  ']\n",
])
def test_a_missing_or_wrong_setting_refuses(tmp_path, text, monkeypatch):
    import scripts.sync_yt_video_articles as sync_script
    monkeypatch.setattr(sync_script, "ROOT", tmp_path)
    f = tmp_path / "video_articles.yaml"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit):
        sync_script.publish_rule(f)


def test_switching_is_one_setting(tmp_path, monkeypatch):
    import scripts.sync_yt_video_articles as sync_script
    monkeypatch.setattr(sync_script, "ROOT", tmp_path)
    f = tmp_path / "video_articles.yaml"
    f.write_text("publish: all_approved\n" + _TYPES, encoding="utf-8")
    assert sync_script.publish_rule(f)[0] == "all_approved"


#: The lane's columns the query reads, and no others.
_LANE_TABLES = """
CREATE TABLE videos (yt_video_id text, yt_channel_id text, thumbnail_url text,
    published_at timestamptz, feed_type text, importance_breakdown jsonb,
    importance_score float);
CREATE TABLE video_articles (article_id int, yt_video_id text, title text, summary text,
    body text, key_takeaways jsonb, tags jsonb, updated_at timestamptz, status text,
    source text);
CREATE TABLE channels (yt_channel_id text, name text);
CREATE TABLE video_texts (yt_video_id text, categories_csv text);
CREATE TABLE system_topics (id int, name text, sort_order int, active boolean);
CREATE TABLE video_system_topic_mappings (yt_video_id text, system_topic_id int);
CREATE TABLE home_run_items (yt_video_id text, collected_at timestamptz);
CREATE TABLE recommendations (yt_video_id text, discovered_at timestamptz);
CREATE TABLE channel_history_run_items (yt_video_id text, collected_at timestamptz);
"""

#: name: (feed type, channel-history records, home_run_items, recommendations)
_VIDEOS = {
    "never_home": ("HISTORY_COLLECTION", [T0], [], []),
    "keyword_never_home": ("KEYWORD", [], [], []),
    "api_first": ("HISTORY_COLLECTION", [T0], [T1], [T1]),
    "keyword_api_first": ("KEYWORD", [T0], [T1], []),
    # one Home table is enough to date a sighting
    "api_first_one_table": ("HISTORY_COLLECTION", [T0], [], [T1]),
    "home_first": ("HISTORY_COLLECTION", [T1], [T0], [T0]),
    # listed again after Home: the first sighting on each side is what counts
    "home_first_seen_again": ("HISTORY_COLLECTION", [T1], [T0, T2], [T2]),
    "home_first_in_one_table": ("HISTORY_COLLECTION", [T1], [T2], [T0]),
    "same_moment": ("HISTORY_COLLECTION", [T0], [T0], []),
    "keyword_no_dated_record": ("KEYWORD", [], [T1], [T1]),
    # the feed type is still required, whatever the order says
    "home_type": ("HOME", [T0], [T1], [T1]),
    "subscription_type": ("SUBSCRIPTION", [T0], [], []),
}
_ONLY = {"never_home", "keyword_never_home"}
_FIRST = _ONLY | {"api_first", "keyword_api_first", "api_first_one_table"}


@pytest.mark.parametrize(("mode", "offered"), [
    ("rapidapi_only", _ONLY), ("rapidapi_first", _FIRST), ("all_approved", set(_VIDEOS))])
def test_which_videos_each_mode_offers(test_dsn, mode, offered):
    """The real query on a real database: the order of the sightings decides, and a
    missing date never counts as first."""
    import scripts.sync_yt_video_articles as sync_script
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(_LANE_TABLES)
        for i, (vid, (feed, history, home, recs)) in enumerate(_VIDEOS.items()):
            c.execute("INSERT INTO videos (yt_video_id, feed_type) VALUES (%s, %s)", (vid, feed))
            c.execute("INSERT INTO video_articles (article_id, yt_video_id, title, body,"
                      " updated_at, status, source) VALUES (%s, %s, 'T', 'B', %s,"
                      " 'completed', 'srt')", (i, vid, T0))
            for t in history:
                c.execute("INSERT INTO channel_history_run_items VALUES (%s, %s)", (vid, t))
            for t in home:
                c.execute("INSERT INTO home_run_items VALUES (%s, %s)", (vid, t))
            for t in recs:
                c.execute("INSERT INTO recommendations VALUES (%s, %s)", (vid, t))
        approved, _ = sync_script.read_lane(c, mode, ["HISTORY_COLLECTION", "KEYWORD"])
        c.rollback()
    assert {a["yt_video_id"] for a in approved} == offered


def test_withdraw_needs_a_reason_on_the_command_line(monkeypatch):
    import scripts.sync_yt_video_articles as sync_script
    monkeypatch.setenv(sync_script.BOARD_DSN_KEY, "postgresql://board/z")
    with pytest.raises(SystemExit):
        sync_script.main(["--withdraw", "1"])
    with pytest.raises(SystemExit):
        sync_script.main(["--withdraw", "1", "--reason", "  "])
    with pytest.raises(SystemExit):
        sync_script.main(["--reason", "why"])


def test_the_board_address_never_falls_back_to_database_url(tmp_path, monkeypatch):
    import scripts.sync_yt_video_articles as sync_script
    env = tmp_path / ".env"
    env.write_text("DATABASE_URL=postgresql://local/x\n", encoding="utf-8")
    monkeypatch.setattr(sync_script, "BOARD_ENV", env)
    monkeypatch.delenv(sync_script.BOARD_DSN_KEY, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://local/y")
    with pytest.raises(SystemExit, match="not DATABASE_URL"):
        sync_script._board_dsn()
    env.write_text(f"{sync_script.BOARD_DSN_KEY}=postgresql://board/z\n", encoding="utf-8")
    assert sync_script._board_dsn() == "postgresql://board/z"


def test_the_script_takes_no_address_on_the_command_line():
    import scripts.sync_yt_video_articles as sync_script
    with pytest.raises(SystemExit):
        sync_script.main(["--dsn", "postgresql://board/z"])
