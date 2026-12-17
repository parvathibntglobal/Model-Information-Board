"""The News edition (judge/news_edition.py): the editor proposes, code checks,
a person approves (rule 2).

The check tests need no database; the store/approve tests use the local test
database (`test_dsn`) with only the edition's own table.
"""

from __future__ import annotations

import pathlib
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from judge import news_edition as ed

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "contract" / "migrations" / "20261130T1200_news_edition.sql"
NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
SHIP_BRIEF = "Anthropic launched Claude Ship, three agents that review, fix and approve code."
RULES = {
    "window_days": 2,
    "paragraph_max_chars": 400,
    "max_copied_words": 6,
    "label_max_chars": 120,
    "max_debates": 2,
}


def _pack():
    reddit = {"kind": "embed", "platform": "reddit", "post_id": "abc123"}
    hn = {
        "kind": "link",
        "platform": "Hacker News",
        "title": "Ship it",
        "url": "https://news.ycombinator.com/item?id=1",
    }
    return {
        "rules": RULES,
        "window_from": "2026-11-28T00:00:00+00:00",
        "window_to": "2026-11-30T00:00:00+00:00",
        "stories": [
            {
                "key": "claude-ship",
                "models": [],
                "headlines": [
                    {
                        "id": "h1",
                        "source": "Verge",
                        "title": "Claude can review pull requests",
                        "summary": SHIP_BRIEF,
                    },
                    {
                        "id": "h2",
                        "source": "TechCrunch",
                        "title": "Anthropic launches Claude Ship",
                        "summary": "It bundles 3 agents for pull requests.",
                    },
                ],
                "candidates": [
                    {
                        "id": "p1",
                        "platform": "reddit",
                        "tier": "strong",
                        "text": "tried it",
                        "public": reddit,
                        "at": "t",
                    },
                    {
                        "id": "p2",
                        "platform": "bluesky",
                        "tier": "loose",
                        "text": "held",
                        "public": None,
                        "at": "t",
                    },
                    {
                        "id": "p3",
                        "platform": "hackernews",
                        "tier": "naming",
                        "text": "works",
                        "public": hn,
                        "at": "t",
                    },
                ],
            },
            {
                "key": "tidal-ban",
                "models": [],
                "headlines": [
                    {"id": "h3", "source": "Ars", "title": "Tidal bans AI music", "summary": None}
                ],
                "candidates": [],
            },
        ],
        "debate_pool": [
            {
                "ref": "feed:m/x:r1",
                "model": "m/x",
                "model_name": "X",
                "polarity": "positive",
                "paraphrase": "Reports that it fixed a long refactor in one pass.",
                "source": hn,
                "posted_at": "t",
            },
            {
                "ref": "feed:m/x:r2",
                "model": "m/x",
                "model_name": "X",
                "polarity": "negative",
                "paraphrase": "Reports that it stalled on a large repository.",
                "source": reddit,
                "posted_at": "t",
            },
            {
                "ref": "feed:m/x:r3",
                "model": "m/x",
                "model_name": "X",
                "polarity": "positive",
                "paraphrase": "Says the answers were quick.",
                "source": hn,
                "posted_at": "t",
            },
        ],
    }


def _by_id(items):
    return {i["id"]: i for i in items}


def test_a_clean_paragraph_passes_and_its_public_form_is_the_text():
    items = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "paragraphs": {
                    "claude-ship": "Anthropic released a code reviewer that can also fix and "
                    "merge routine changes, built from 3 cooperating agents."
                },
            },
            _pack(),
        )
    )
    assert items["paragraph:claude-ship"]["ok"], items["paragraph:claude-ship"]["problems"]
    assert items["paragraph:claude-ship"]["public"]["from"] == 2


def test_a_number_no_source_carries_is_refused_and_never_corrected():
    items = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "paragraphs": {
                    "claude-ship": "Anthropic released a reviewer used by 40 percent of teams."
                },
            },
            _pack(),
        )
    )
    p = items["paragraph:claude-ship"]
    assert not p["ok"] and p["public"] is None and "40" in " ".join(p["problems"])


def test_copying_a_source_is_refused():
    items = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "paragraphs": {"claude-ship": SHIP_BRIEF},
            },
            _pack(),
        )
    )
    assert not items["paragraph:claude-ship"]["ok"]


def test_order_must_name_stories_in_the_pack_once():
    items = _by_id(ed.check({"order": ["claude-ship", "nope", "claude-ship"]}, _pack()))
    assert not items["order"]["ok"]


def test_a_post_must_be_a_candidate_and_showable():
    items = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "attach": {"claude-ship": ["p1", "p3"]},
                "detach": {"tidal-ban": ["p1"]},
            },
            _pack(),
        )
    )
    assert items["attach:claude-ship"]["ok"]
    assert [p["kind"] for p in items["attach:claude-ship"]["public"]] == ["embed", "link"]
    assert not items["detach:tidal-ban"]["ok"]  # p1 is not tidal-ban's candidate
    held = _by_id(ed.check({"order": ["claude-ship"], "attach": {"claude-ship": ["p2"]}}, _pack()))
    assert not held["attach:claude-ship"]["ok"]  # a held source cannot be shown


def test_a_pair_of_feed_reports_must_take_opposite_sides():
    good = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "debates": [
                    {
                        "label": "Does it cope with big codebases?",
                        "for": "feed:m/x:r1",
                        "against": "feed:m/x:r2",
                    }
                ],
            },
            _pack(),
        )
    )
    assert good["debate:1"]["ok"], good["debate:1"]["problems"]
    same = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "debates": [
                    {"label": "Is it quick?", "for": "feed:m/x:r1", "against": "feed:m/x:r3"}
                ],
            },
            _pack(),
        )
    )
    assert not same["debate:1"]["ok"]


def test_a_pair_with_a_community_post_tells_the_approver_code_cannot_read_its_side():
    items = _by_id(
        ed.check(
            {
                "order": ["claude-ship"],
                "debates": [
                    {
                        "label": "Is the reviewer worth turning on?",
                        "for": "feed:m/x:r1",
                        "against": "post:p3",
                    }
                ],
            },
            _pack(),
        )
    )
    d = items["debate:1"]
    assert d["ok"] and "check the two really disagree" in d["reviewer_note"]
    assert d["public"]["sides"][1] == {
        "kind": "post",
        "pointer": _pack()["stories"][0]["candidates"][2]["public"],
        "at": "t",
    }


def test_a_split_takes_out_a_named_headline_but_never_the_lead():
    # Parvathi, #701 review: a wrongly grouped headline had no fix on the page.
    items = _by_id(ed.check({"order": ["claude-ship"], "splits": {"claude-ship": ["h2"]}}, _pack()))
    assert items["split:claude-ship"]["ok"]
    assert items["split:claude-ship"]["public"] == {
        "headlines": ["h2"],
        "titles": ["Anthropic launches Claude Ship"],
    }
    lead = _by_id(ed.check({"order": ["claude-ship"], "splits": {"claude-ship": ["h1"]}}, _pack()))
    assert not lead["split:claude-ship"]["ok"]  # the lead is the story
    stray = _by_id(ed.check({"order": ["claude-ship"], "splits": {"claude-ship": ["h3"]}}, _pack()))
    assert not stray["split:claude-ship"]["ok"]  # h3 is tidal-ban's


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_only_approved_unstruck_passing_items_are_served(conn):
    edition = {
        "order": ["tidal-ban", "claude-ship"],
        "paragraphs": {
            "claude-ship": "Anthropic released a code reviewer built from 3 agents.",
            "tidal-ban": "Tidal says it will remove music made by 40 tools.",
        },
    }
    row = ed.store(
        conn, edition, _pack(), writer="claude-code", now=datetime(2026, 11, 30, 8, tzinfo=UTC)
    )
    assert row["status"] == "proposed"
    assert ed.latest_approved(conn, now=NOW) == {"edition": None}  # nothing until approved
    with pytest.raises(ed.EditionError):
        ed.approve(conn, row["id"], struck=[], by="")  # who approved is required
    with pytest.raises(ed.EditionError):
        ed.approve(conn, row["id"], struck=["paragraph:nope"], by="anooj")
    ed.approve(conn, row["id"], struck=["order"], by="anooj")
    got = ed.latest_approved(conn, now=NOW)["edition"]
    assert got["order"] is None  # struck
    assert set(got["paragraphs"]) == {"claude-ship"}  # tidal-ban's "40" refused
    with pytest.raises(ed.EditionError):
        ed.approve(conn, row["id"], struck=[], by="anooj")  # approved once only


def test_paragraphs_carry_forward_and_the_order_does_not(conn):
    day1 = {
        "order": ["claude-ship"],
        "paragraphs": {"claude-ship": "Anthropic released a code reviewer built from 3 agents."},
    }
    day2 = {
        "order": ["tidal-ban"],
        "paragraphs": {"tidal-ban": "Tidal says it will remove music that AI made."},
    }
    a = ed.store(
        conn, day1, _pack(), writer="claude-code", now=datetime(2026, 11, 29, 8, tzinfo=UTC)
    )
    ed.approve(conn, a["id"], struck=[], by="anooj")
    b = ed.store(
        conn, day2, _pack(), writer="claude-code", now=datetime(2026, 11, 30, 8, tzinfo=UTC)
    )
    ed.approve(conn, b["id"], struck=[], by="anooj")
    got = ed.latest_approved(conn, now=NOW)["edition"]
    assert got["id"] == b["id"] and got["order"] == ["tidal-ban"]  # newest order only
    assert set(got["paragraphs"]) == {"claude-ship", "tidal-ban"}  # day 1's carried
    assert got["editions_in_use"] == 2
    # past carry_days, day 1 no longer applies
    later = ed.latest_approved(conn, now=datetime(2027, 1, 15, tzinfo=UTC))
    assert later == {"edition": None}


def test_the_order_ends_after_window_days_and_the_paragraph_stays(conn):
    """#785, Option A (Parvathi, #794, 2026-12-17): with no newer edition, the
    newest one's order is used only while it is at most `window_days` old;
    its paragraphs carry on for `carry_days`, and only what is used is counted."""
    window = ed.rules()["window_days"]
    text = "Anthropic released a code reviewer built from 3 agents."
    row = ed.store(
        conn,
        {"order": ["claude-ship"], "paragraphs": {"claude-ship": text}},
        _pack(),
        writer="claude-code",
        now=datetime(2026, 11, 30, 8, tzinfo=UTC),
    )
    ed.approve(conn, row["id"], struck=[], by="anooj")
    last_day = datetime(2026, 11, 30, 12, tzinfo=UTC) + timedelta(days=window)
    live = ed.latest_approved(conn, now=last_day)["edition"]
    assert live["order_live"] is True and live["order"] == ["claude-ship"]
    assert live["items_in_use"] == 2 and live["window_days"] == window
    over = ed.latest_approved(conn, now=last_day + timedelta(days=1))["edition"]
    assert over["order_live"] is False
    assert over["order"] is None and over["debates"] == []  # code's order returns
    assert set(over["paragraphs"]) == {"claude-ship"}  # still within carry_days
    assert over["items_in_use"] == 1  # the expired order is not counted


def test_an_approved_split_is_served_and_carried_like_a_paragraph(conn):
    a = ed.store(
        conn,
        {"order": ["claude-ship"], "splits": {"claude-ship": ["h2"]}},
        _pack(),
        writer="claude-code",
        now=datetime(2026, 11, 29, 8, tzinfo=UTC),
    )
    ed.approve(conn, a["id"], struck=[], by="anooj")
    b = ed.store(
        conn,
        {"order": ["tidal-ban"]},
        _pack(),
        writer="claude-code",
        now=datetime(2026, 11, 30, 8, tzinfo=UTC),
    )
    ed.approve(conn, b["id"], struck=[], by="anooj")
    got = ed.latest_approved(conn, now=NOW)["edition"]
    assert got["splits"] == {"claude-ship": ["h2"]}  # day 1's split still applies
    assert got["order"] == ["tidal-ban"]
