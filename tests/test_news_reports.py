"""Our reports (judge/news_reports.py): the reporter proposes, code checks,
a person approves (rule 2).

The check tests need no database; the store/decide tests use the local test
database (`test_dsn`) with only the report's own table.
"""

from __future__ import annotations

import copy
import pathlib
from datetime import UTC, datetime

import psycopg
import pytest

from judge import news_reports as nr

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "contract" / "migrations" / "20261130T1500_news_report.sql"
NOW = datetime(2026, 11, 30, 12, tzinfo=UTC)
BRIEF = "Tidal will delete around 29 million AI-generated songs starting December 9th."

RULES = {
    "window_days": 2,
    "per_day_max": 5,
    "words_min": 20,
    "words_max": 200,
    "headline_max_chars": 110,
    "standfirst_max_chars": 200,
    "max_copied_words": 6,
    "quote_max_words": 20,
    "max_quotes": 2,
    "max_embeds": 2,
    "posts_read": 10,
    "feed_models": 3,
    "feed_per_model": 3,
}


def _ref(kind, text, **kw):
    return {
        "kind": kind,
        "label": kind,
        "text": text,
        "quotable": kw.get("quotable", []),
        "credit": kw.get("credit", {"kind": "link", "label": kind, "url": "https://e.x/a"}),
        "public": kw.get("public"),
        "picture": kw.get("picture"),
        "at": "t",
        "own_words": kw.get("own", False),
    }


PACK = {
    "rules": RULES,
    "models": [{"id": "m/x", "name": "Model X 5", "has_page": True}],
    "refs": {
        "news:1": _ref(
            "news",
            f"Tidal bans AI music. {BRIEF}",
            quotable=["Tidal bans AI music", BRIEF],
            picture="https://p.x/1.jpg",
        ),
        "news:2": _ref("news", "Character.AI faces 42 state AGs. A sale of user chats."),
        "post:r": _ref(
            "post",
            "my own words on reddit about tidal",
            public={"kind": "embed", "platform": "reddit", "post_id": "abc"},
        ),
        "post:held": _ref("post", "held text", public=None),
        "feed:m/x:d1": _ref(
            "feed",
            "Reports that Model X 5 fixed a refactor in one pass.",
            own=True,
            public={
                "kind": "link",
                "platform": "HN",
                "url": "https://news.ycombinator.com/item?id=1",
            },
        ),
        "count:m/x": _ref(
            "count",
            "Model X 5: 12 working, 3 problems and 1 neutral reports",
            own=True,
            credit={"kind": "board", "model": "m/x"},
        ),
    },
}

GOOD = {
    "slug": "tidal-clears-ai-music",
    "headline": "Tidal will clear AI-made songs from its catalogue",
    "standfirst": "The streaming service says AI tracks go from December 9th.",
    "sources": ["news:1", "post:r", "count:m/x"],
    "body": [
        {
            "p": "Tidal is removing music that AI generated outright, about 29 million songs, "
            "from December 9th onwards, the company told reporters this week.",
            "cites": ["news:1"],
        },
        {"quote": "Tidal will delete around 29 million AI-generated songs", "from": "news:1"},
        {"embed": "post:r"},
        {
            "p": "On this board, Model X 5 drew 12 working reports and 3 problems.",
            "cites": ["count:m/x"],
        },
    ],
    "picture": {"from": "news:1"},
}


def _parts(verdict):
    return {p["id"]: p for p in verdict["parts"]}


def test_a_clean_report_passes_and_carries_its_public_form():
    v = nr.check(GOOD, PACK)
    assert v["ok"], [p for p in v["parts"] if not p["ok"]]
    assert v["public"]["picture"]["url"] == "https://p.x/1.jpg"
    assert [b["kind"] for b in v["public"]["body"]] == ["p", "quote", "embed", "p"]
    assert v["public"]["models"] == [PACK["models"][0]]


def test_a_number_its_cited_sources_lack_refuses_the_report():
    bad = copy.deepcopy(GOOD)
    bad["body"][3]["p"] = "On this board, Model X 5 drew 40 working reports."
    v = nr.check(bad, PACK)
    assert not v["ok"] and v["public"] is None
    assert "40" in " ".join(_parts(v)["body:4"]["problems"])


def test_a_number_is_checked_against_the_paragraphs_own_cites():
    # 29 is in news:1, but this paragraph cites only the count
    bad = copy.deepcopy(GOOD)
    bad["body"][3]["p"] = "On this board, Model X 5 drew 12 working reports, of 29."
    assert not nr.check(bad, PACK)["ok"]


def test_a_quote_must_be_exact_and_from_a_quotable_source():
    bad = copy.deepcopy(GOOD)
    bad["body"][1]["quote"] = "Tidal will remove around 29 million AI songs"
    assert not _parts(nr.check(bad, PACK))["body:2"]["ok"]
    post = copy.deepcopy(GOOD)
    post["body"][1] = {"quote": "my own words", "from": "post:r"}
    assert "may be quoted" in " ".join(_parts(nr.check(post, PACK))["body:2"]["problems"])


def test_copying_a_source_outside_a_quote_is_refused():
    bad = copy.deepcopy(GOOD)
    bad["body"][0]["p"] = f"{BRIEF} That is the news, reported this week by the company."
    assert not _parts(nr.check(bad, PACK))["body:1"]["ok"]


def test_a_held_post_cannot_be_a_source_or_an_embed():
    bad = copy.deepcopy(GOOD)
    bad["sources"].append("post:held")
    bad["body"][2] = {"embed": "post:held"}
    p = _parts(nr.check(bad, PACK))
    assert not p["sources"]["ok"] and not p["body:3"]["ok"]


def test_a_brand_named_like_a_domain_passes_only_when_its_source_spells_it():
    ok = copy.deepcopy(GOOD)
    ok["sources"].append("news:2")
    ok["body"][0] = {
        "p": "Character.AI now faces attorneys general from 42 states over a "
        "planned sale of its users' chats, which they want stopped.",
        "cites": ["news:2"],
    }
    assert _parts(nr.check(ok, PACK))["body:1"]["ok"]
    bad = copy.deepcopy(ok)
    bad["body"][0]["p"] = bad["body"][0]["p"].replace("Character.AI", "example.com")
    assert not _parts(nr.check(bad, PACK))["body:1"]["ok"]


def test_a_generated_picture_is_refused_until_phase_two():
    bad = copy.deepcopy(GOOD)
    bad["picture"] = {"generated": {"prompt": "a record shop"}}
    assert not _parts(nr.check(bad, PACK))["picture"]["ok"]


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_only_an_approved_report_is_served(conn):
    row = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    assert row["status"] == "proposed"
    assert nr.published(conn)["reports"] == []
    with pytest.raises(nr.ReportError):
        nr.decide(conn, row["id"], decision="approve", by="")  # who decided is required
    nr.decide(conn, row["id"], decision="approve", by="anooj")
    got = nr.published(conn)["reports"]
    assert [r["slug"] for r in got] == ["tidal-clears-ai-music"]
    assert nr.find(conn, "tidal-clears-ai-music")["headline"] == GOOD["headline"]
    with pytest.raises(nr.ReportError):
        nr.decide(conn, row["id"], decision="reject", by="anooj")  # decided once only


def test_a_refused_report_is_kept_and_can_never_be_approved(conn):
    bad = copy.deepcopy(GOOD)
    bad["headline"] = "Tidal deletes 99 million songs"
    row = nr.store(conn, bad, PACK, writer="claude-code", now=NOW)
    assert row["status"] == "refused" and row["public"] is None
    with pytest.raises(nr.ReportError):
        nr.decide(conn, row["id"], decision="approve", by="anooj")


def test_an_approved_address_cannot_be_taken_twice(conn):
    a = nr.store(conn, GOOD, PACK, writer="claude-code", now=NOW)
    nr.decide(conn, a["id"], decision="approve", by="anooj")
    again = copy.deepcopy(GOOD)
    again["standfirst"] = "The streaming service says AI tracks leave from December 9th."
    b = nr.store(conn, again, PACK, writer="claude-code", now=NOW)
    with pytest.raises(nr.ReportError):
        nr.decide(conn, b["id"], decision="approve", by="anooj")
