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
        "thumbnail_url": None, "video_published_at": T0, "lane_updated_at": T0,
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
