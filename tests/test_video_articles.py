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
MIGRATION = ROOT / "contract" / "migrations" / "20261214T1500_yt_video_article.sql"
T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
T1 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)


def art(aid=1, vid="abcdefghijk", **over) -> dict:
    row = {
        "article_id": aid, "yt_video_id": vid, "title": f"Title {aid}",
        "summary": "A summary.", "body": "## One\n\nText.",
        "key_takeaways": ["One."], "tags": ["agents"], "categories": ["Software"],
        "topics": ["Industry Analysis"], "channel_name": "A channel",
        "yt_channel_id": "UCabcdefghijklmnopqrstuv", "thumbnail_url": None,
        "video_published_at": T0, "lane_updated_at": T0,
    }
    row.update(over)
    return row


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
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


def test_a_board_withdrawal_holds_against_every_later_sync(conn):
    """#749 review point 2: once the lane has deleted a row, or whatever it says,
    a person can take a page down here and no sync brings it back."""
    va.sync(conn, [art(1)], {1: "completed"})
    assert va.withdraw(conn, 1) == "withdrawn"
    assert va.withdraw(conn, 1) == "already"
    assert va.withdraw(conn, 99) == "no such article"
    for _ in range(2):
        got = va.sync(conn, [art(1, body="Changed.", lane_updated_at=T1)], {1: "completed"})
        assert got["board_withdrawn"] == [1] and got["updated"] == []
    assert _reason(conn, 1) == "board" and va.published(conn) == []
    assert va.find(conn, 1) == {"article_id": 1, "withdrawn": True}


def test_a_board_withdrawal_of_a_kept_row_stays_down(conn):
    va.sync(conn, [art(1)], {1: "completed"})
    va.sync(conn, [], {})                      # the lane deleted it: kept
    assert va.withdraw(conn, 1) == "withdrawn"
    got = va.sync(conn, [], {})
    assert got["gone_kept"] == [] and va.published(conn) == []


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


def test_the_contract_publishes_only_rapidapi_feed_types():
    """#749 review point 3: anooj, 2026-12-14, "RapidAPI videos only, for now"."""
    import scripts.sync_yt_video_articles as sync_script
    assert sync_script.published_feed_types() == ["HISTORY_COLLECTION", "KEYWORD"]


@pytest.mark.parametrize("text", ["{}", "published_feed_types: []\n",
                                  "published_feed_types: HOME\n",
                                  "published_feed_types: ['  ']\n"])
def test_a_missing_or_empty_feed_type_list_refuses(tmp_path, text, monkeypatch):
    import scripts.sync_yt_video_articles as sync_script
    monkeypatch.setattr(sync_script, "ROOT", tmp_path)
    f = tmp_path / "video_articles.yaml"
    f.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit):
        sync_script.published_feed_types(f)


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
