"""Admin -> YouTube lane on the deployed board (judge/lane_admin_copy.py, 2026-12-14,
PROPOSED). What a copy may hold (no post text past the feeds' retention, a section
the table knows), and that the board's views filter and page the stored answer the
way the lane's own routes do, so a section reads the same on both.
"""
from __future__ import annotations

import pathlib
import re
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from starlette.requests import Request

from judge import gate
from judge import lane_admin_copy as lc

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "contract" / "migrations" / "20261214T1800_lane_admin_copy.sql"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
COPY = {"read_at": "2026-12-14T11:00:00+00:00", "copied_at": "2026-12-14T11:00:05+00:00"}


def got(payload: dict) -> dict:
    return {"payload": payload, "copy": COPY}


# ------------------------------------------------------------- what is kept


def post(pid, *, days_ago=1, text="words", status="SELECTED", session="s1", **over):
    started = (NOW - timedelta(days=days_ago)).isoformat() if days_ago is not None else None
    row = {"session_id": session, "started_at": started, "post_id": pid, "text": text,
           "text_cut": False, "author": "someone", "community": "r/example", "status": status}
    row.update(over)
    return row


def test_text_older_than_the_feeds_retention_is_blanked():
    days = lc.retention_days()
    out = lc.blank_old_text({"x": {"items": [post(1, days_ago=days + 1), post(2, days_ago=1)],
                                   "sessions": []}}, now=NOW, days=days)
    old, new = out["x"]["items"]
    assert (old["text"], old["text_cleared"], old["post_id"]) == ("", True, 1)
    assert new["text"] == "words" and "text_cleared" not in new


@pytest.mark.parametrize("started", [None, "", "not a time", "2026-12-14T10:00:00"])
def test_a_session_whose_start_cannot_be_placed_keeps_no_text(started):
    # rule 12: a missing or zone-less date must not keep text forever
    item = post(1, days_ago=None, started_at=started)
    out = lc.blank_old_text({"x": {"items": [item]}}, now=NOW, days=30)
    assert out["x"]["items"][0]["text"] == ""


def test_text_is_cut_to_what_the_lanes_admin_shows():
    out = lc.blank_old_text({"x": {"items": [post(1, text="a" * 900)]}}, now=NOW, days=30)
    item = out["x"]["items"][0]
    assert len(item["text"]) == lc.TEXT_MAX and item["text_cut"] is True


def test_retention_comes_from_the_feeds_contract_with_no_default(tmp_path):
    p = tmp_path / "f.yaml"
    for bad in ("retention: {}", "retention: {clear_text_after_days: 0}",
                "retention: {clear_text_after_days: true}", "other: 1"):
        p.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match="clear_text_after_days"):
            lc.retention_days(p)
    p.write_text("retention: {clear_text_after_days: 30}", encoding="utf-8")
    assert lc.retention_days(p) == 30


class _Conn:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append(params)


@pytest.mark.parametrize("section, payload, read_at, match", [
    ("everything", {}, NOW, "unknown section"),
    ("videos", [], NOW, "object"),
    ("videos", {}, NOW.replace(tzinfo=None), "time zone"),
])
def test_store_refuses_what_the_page_would_misread(section, payload, read_at, match):
    with pytest.raises(ValueError, match=match):
        lc.store(_Conn(), section, payload, read_at)


def test_store_blanks_old_feed_text_before_writing():
    c = _Conn()
    lc.store(c, "feed_posts", {"x": {"items": [post(1, days_ago=40)]}}, NOW, now=NOW, days=30)
    assert '"text": ""' in c.calls[0][1]


class _OneRowConn(_Conn):
    """Answers the clearing SELECT with one stored payload; records the rest."""

    def __init__(self, payload):
        super().__init__()
        self.payload = payload

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        row = (self.payload,) if "SELECT payload" in sql else None
        return type("R", (), {"fetchone": lambda _s: row})()


def test_serving_the_feed_posts_clears_the_stored_row_first():
    """The route's read goes through clear_old_text before load, in one
    transaction (judge/app.py, _lane_copy)."""
    src = (ROOT / "judge" / "app.py").read_text(encoding="utf-8")
    body = src[src.index("def _lane_copy("):src.index("def admin_lane_overview(")]
    assert body.index("clear_old_text(conn)") < body.index("load(conn, section)")
    c = _OneRowConn({"x": {"items": [post(1, days_ago=40), post(2, days_ago=1)]}})
    assert lc.clear_old_text(c, now=NOW, days=30) == 1
    sql, params = c.calls[-1]
    assert sql.startswith("UPDATE lane_admin_copy") and '"text": ""' in params[0]


def test_nothing_is_written_when_no_stored_text_is_old():
    c = _OneRowConn({"x": {"items": [post(1, days_ago=2)]}})
    assert lc.clear_old_text(c, now=NOW, days=30) == 0
    assert not any(sql.startswith("UPDATE") for sql, _ in c.calls)


def test_the_sections_match_the_tables_check():
    """The sections the code stores are the ones the database takes: tables.sql
    (a fresh database), and the NEWEST migration that sets the section CHECK (a
    migrated one; 20261215T1700 replaced the list 20261214T1800 created)."""
    tables = (ROOT / "contract" / "tables.sql").read_text(encoding="utf-8")
    block = tables[tables.index("CREATE TABLE IF NOT EXISTS lane_admin_copy"):]
    listed = re.search(r"section IN \(([^)]*)\)", block).group(1)
    assert tuple(re.findall(r"'([a-z_]+)'", listed)) == lc.SECTIONS, "tables.sql"
    setters = sorted(p for p in (ROOT / "contract" / "migrations").glob("*.sql")
                     if "lane_admin_copy_section_check" in p.read_text(encoding="utf-8")
                     or p == MIGRATION)
    newest = setters[-1].read_text(encoding="utf-8")
    listed = re.findall(r"section IN \(([^)]*)\)", newest)[-1]
    assert set(re.findall(r"'([a-z_]+)'", listed)) == set(lc.SECTIONS), setters[-1].name


# ---------------------------------------------------------------- the views


def vid(t, channel, status, source):
    return {"yt_video_id": t[0] * 11, "title": t, "channel": channel, "status": status,
            "source": source}


VIDEOS = got({"total": 3, "items": [
    vid("Agents at work", "Tech", "SELECTED", "KEYWORD"),
    vid("Cooking", "Agents Daily", "SKIPPED", "HOME"),
    vid("Other", "Tech", "SELECTED", "HOME"),
]})


def test_videos_filter_like_the_lane():
    assert lc.videos(VIDEOS, status="SELECTED")["total"] == 2
    assert lc.videos(VIDEOS, source="HOME")["total"] == 2
    # q in the title OR the channel's name, any case
    found = lc.videos(VIDEOS, q="AGENTS")["items"]
    assert [v["title"] for v in found] == ["Agents at work", "Cooking"]
    page = lc.videos(VIDEOS, limit=1, offset=1)
    assert page["total"] == 3 and [v["title"] for v in page["items"]] == ["Cooking"]
    assert page["copy"] == COPY


def chan(cid, name, handle, subscribed, selected):
    return {"yt_channel_id": cid, "name": name, "handle": handle, "is_subscribed": subscribed,
            "selected": selected}


CHANNELS = got({"trust_tags": {"trusted": 1}, "news_ids": ["N"], "items": [
    chan("A", "Alpha", "@alpha", True, 2),
    chan("N", "News", "@news", True, 0),
    chan("B", "Beta", "@b", False, 0),
]})


def test_channels_hide_news_by_default_and_filter_like_the_lane():
    out = lc.channels(CHANNELS)
    assert [c["name"] for c in out["items"]] == ["Alpha", "Beta"] and out["news_hidden"] == 1
    assert lc.channels(CHANNELS, hide_news=False)["total"] == 3
    assert [c["name"] for c in lc.channels(CHANNELS, subscribed=False)["items"]] == ["Beta"]
    assert [c["name"] for c in lc.channels(CHANNELS, with_selected=True)["items"]] == ["Alpha"]
    assert [c["name"] for c in lc.channels(CHANNELS, q="@B")["items"]] == ["Beta"]


def test_articles_take_the_shown_or_the_stored_status_word():
    arts = got({"items": [{"article_id": 1, "status": "approved"},
                          {"article_id": 2, "status": "waiting"}]})
    assert [a["article_id"] for a in lc.articles(arts, status="approved")["items"]] == [1]
    assert [a["article_id"] for a in lc.articles(arts, status="completed")["items"]] == [1]
    assert len(lc.articles(arts)["items"]) == 2


def test_feed_posts_count_a_session_before_the_status_and_search_filters():
    copy = got({"reddit": {"sessions": [{"session_id": "s1"}], "items": [
        post(1, status="SELECTED", text="about agents"),
        post(2, status="SKIPPED", text="about cooking"),
        post(3, status="SELECTED", session="s2"),
    ]}})
    out = lc.feed_posts(copy, platform="reddit", session="s1", status="SELECTED", q="agents",
                        now=NOW, days=30)
    assert out["counts"] == {"SELECTED": 1, "SKIPPED": 1, "NOT_JUDGED": 0}
    assert [x["post_id"] for x in out["items"]] == [1] and out["total"] == 1
    assert out["sessions"] == [{"session_id": "s1"}]


def test_feed_posts_blank_old_text_when_served_from_an_old_copy():
    copy = got({"x": {"items": [post(1, days_ago=40)]}})
    out = lc.feed_posts(copy, platform="x", now=NOW, days=30)
    assert out["items"][0]["text"] == "" and out["items"][0]["text_cleared"] is True
    # and a search cannot find words the copy no longer shows
    assert lc.feed_posts(copy, platform="x", q="words", now=NOW, days=30)["total"] == 0


def test_an_unknown_platform_is_refused():
    with pytest.raises(ValueError):
        lc.feed_posts(got({}), platform="myspace", now=NOW, days=30)


# --------------------------------------------------------------- signed in


@pytest.mark.parametrize("path", ["/admin/lane/overview", "/admin/lane/feed-posts",
                                  "/admin/lane/videos", "/admin/lane/browser"])
def test_no_lane_copy_route_is_public(path):
    req = Request({"type": "http", "method": "GET", "path": path, "query_string": b"",
                   "headers": []})
    assert gate.is_public_read(req) is False


# ------------------------------------------------------------- the database


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_a_copy_replaces_the_last_one_and_says_when_it_was_read(conn):
    with pytest.raises(lc.NoCopy):
        lc.load(conn, "overview")
    lc.store(conn, "overview", {"totals": {"videos": 1}}, NOW - timedelta(hours=2))
    lc.store(conn, "overview", {"totals": {"videos": 2}}, NOW)
    conn.commit()
    out = lc.load(conn, "overview")
    assert out["payload"] == {"totals": {"videos": 2}}
    assert datetime.fromisoformat(out["copy"]["read_at"]) == NOW
    assert conn.execute("SELECT count(*) FROM lane_admin_copy").fetchone()[0] == 1


def test_the_table_refuses_an_unknown_section(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO lane_admin_copy (section, payload, read_at) "
                     "VALUES ('everything', '{}'::jsonb, now())")


def _stored_texts(conn) -> list[str]:
    payload = conn.execute(
        "SELECT payload FROM lane_admin_copy WHERE section = 'feed_posts'").fetchone()[0]
    return [it["text"] for block in payload.values() for it in block["items"]]


def test_a_stored_copy_past_retention_holds_no_text_in_the_row(conn):
    """#756 review: retention holds in the database, not only in what is served.
    A copy stored while its posts were fresh, and never replaced, loses their text
    in the row itself once they pass retention."""
    lc.store(conn, "feed_posts",
             {"x": {"items": [post(1, days_ago=1), post(2, days_ago=20)]},
              "reddit": {"items": [post(3, days_ago=5)]}},
             NOW, now=NOW, days=30)
    conn.commit()
    assert _stored_texts(conn) == ["words", "words", "words"]
    later = NOW + timedelta(days=15)          # posts are now 16, 35 and 20 days old
    assert lc.clear_old_text(conn, now=later, days=30) == 1
    conn.commit()
    assert _stored_texts(conn) == ["words", "", "words"]
    copy = lc.load(conn, "feed_posts")
    assert copy["payload"]["x"]["items"][1]["text_cleared"] is True
    assert datetime.fromisoformat(copy["copy"]["read_at"]) == NOW   # the copy's time is kept
    # a second pass finds nothing new and writes nothing
    assert lc.clear_old_text(conn, now=later, days=30) == 0


def test_clearing_with_no_copy_writes_nothing(conn):
    assert lc.clear_old_text(conn, now=NOW, days=30) == 0
    assert conn.execute("SELECT count(*) FROM lane_admin_copy").fetchone()[0] == 0
