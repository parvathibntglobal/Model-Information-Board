"""AI in industries blogs (judge/industry_blogs.py, 2026-12-01, PROPOSED).

What a stored story must be, and what the public reads may show: only approved
stories, in their edition's order, with keep-reading cards that carry no body.
"""

from __future__ import annotations

import copy
import json
import pathlib

import psycopg
import pytest

from judge import industry_blogs as ib

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "contract" / "migrations" / "20261201T1000_industry_blog_post.sql"
STORIES = ROOT / "industry_blogs"

SVG = (
    '<svg viewBox="0 0 10 10" xmlns="http://www.w3.org/2000/svg">'
    '<rect width="10" height="10"/></svg>'
)
X = "https://x.com/someone/status/123"


def story(slug="a-story", position=1, **over) -> dict:
    doc = {
        "domain": "healthcare",
        "slug": slug,
        "position": position,
        "kind": "Field guide",
        "style": "classic",
        "mark": "",
        "hook": "A hook.",
        "title": "A title.",
        "accent": "An accent.",
        "dek": "A dek.",
        "read_minutes": 6,
        "written_on": "2026-11-30",
        "cover": {"svg": SVG, "alt": "A picture.", "caption": ""},
        "toc": [{"id": "s1", "label": "One"}],
        "body_html": (
            '<h2 id="s1">One</h2><p>Text.</p><figure class="ib-embed">'
            f'<blockquote class="twitter-tweet"><a href="https://twitter.com/i/status/123">x</a></blockquote>'
            f'<figcaption><a href="{X}">Open on X</a></figcaption></figure>'
        ),
        "embeds": [{"platform": "x", "url": X}],
        "references": 2,
        "related": [],
    }
    doc.update(over)
    return doc


def reasons(doc) -> list[str]:
    with pytest.raises(ib.StoryRefused) as e:
        ib.validate(doc)
    return e.value.reasons


def test_a_complete_story_passes():
    ib.validate(story())


def test_every_stored_story_file_passes():
    files = sorted(STORIES.rglob("*.json"))
    assert files, "the repo carries the hand-written stories"
    known = ib.domains()
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        assert f.stem == doc["slug"]
        ib.validate(doc, known)


def test_a_missing_field_is_refused_not_defaulted():
    doc = story()
    del doc["position"]
    assert any("position" in r for r in reasons(doc))


@pytest.mark.parametrize(
    "bad",
    [
        "<script>alert(1)</script>",
        '<img src=x onerror="alert(1)">',
        '<a href="javascript:void(0)">x</a>',
        "<iframe src='https://example.com'></iframe>",
    ],
)
def test_markup_that_runs_is_refused(bad):
    doc = story()
    doc["body_html"] += bad
    assert any("must not run" in r for r in reasons(doc))


def test_a_cover_the_html_parser_lowercased_is_refused():
    # An <img> parses SVG as XML: `viewbox` silently drops the picture's size.
    doc = story(cover={"svg": SVG.replace("viewBox", "viewbox"), "alt": "A picture."})
    assert any("well-formed SVG" in r for r in reasons(doc))


def test_an_unknown_industry_and_format_are_refused():
    got = reasons(story(domain="nowhere", kind="Listicle"))
    assert any("unknown industry" in r for r in got) and any("unknown format" in r for r in got)


def test_an_x_post_is_only_an_embed():
    doc = story(embeds=[])
    assert any("embed blocks" in r for r in reasons(doc))
    doc = story(embeds=[{"platform": "x", "url": "https://x.com/a/status/9"}])
    assert any("not in the body" in r for r in reasons(doc))


def test_a_contents_entry_must_point_into_the_body():
    assert any("#s9" in r for r in reasons(story(toc=[{"id": "s9", "label": "Nine"}])))


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_one_refused_story_stores_nothing(conn):
    got = ib.store(conn, [story("good"), story("bad", kind="Listicle")], writer="test")
    assert got["stored"] == [] and got["refused"][0]["slug"] == "bad"
    assert conn.execute("SELECT count(*) FROM industry_blog_post").fetchone()[0] == 0


def test_storing_again_leaves_a_stored_story_as_it_is(conn):
    ib.store(conn, [story()], writer="test")
    ib.decide(conn, "a-story", "approve", by="Parvathi")
    changed = story(title="A new title.")
    assert ib.store(conn, [changed], writer="test")["already"] == ["a-story"]
    assert conn.execute("SELECT status, doc->>'title' FROM industry_blog_post").fetchone() == (
        "approved",
        "A title.",
    )


def test_only_approved_stories_are_public(conn):
    ib.store(conn, [story("one", 1), story("two", 2, related=["one"])], writer="test")
    assert ib.domain_view(conn, "healthcare")["posts"] == []
    assert ib.find(conn, "healthcare", "one") is None
    assert ib.find(conn, "healthcare", "one", include_drafts=True)["status"] == "pending"
    ib.decide(conn, "two", "approve", by="Parvathi")
    got = ib.find(conn, "healthcare", "two")
    assert got["related"] == []  # "one" is not approved, so it is not linked
    ib.decide(conn, "one", "approve", by="Parvathi")
    assert [c["slug"] for c in ib.find(conn, "healthcare", "two")["related"]] == ["one"]
    counts = {d["key"]: d["stories"] for d in ib.index(conn)["domains"]}
    assert counts["healthcare"] == 2 and counts["retail"] == 0


def test_an_edition_is_in_position_order_and_its_cards_carry_no_body(conn):
    # One batch shares stored_at, so position alone orders it.
    ib.store(conn, [story("c-third", 3), story("a-second", 2), story("b-first", 1)], writer="test")
    for s in ("a-second", "b-first", "c-third"):
        ib.decide(conn, s, "approve", by="Parvathi")
    cards = ib.domain_view(conn, "healthcare")["posts"]
    assert [c["slug"] for c in cards] == ["b-first", "a-second", "c-third"]
    assert "body_html" not in cards[0] and cards[0]["sources"] == 3  # 2 references + 1 embed


def test_a_decision_needs_a_name_and_a_stored_story(conn):
    ib.store(conn, [story()], writer="test")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "a-story", "approve", by=" ")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "nope", "approve", by="Parvathi")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "a-story", "publish", by="Parvathi")
    ib.decide(conn, "a-story", "reject", by="Parvathi", note="not fair")
    ib.decide(conn, "a-story", "move_back", by="Parvathi")
    row = conn.execute(
        "SELECT status, decided_by, decided_at, decision_note FROM industry_blog_post"
    ).fetchone()
    assert row == ("pending", None, None, None)


def test_a_story_is_not_mutated_by_validation():
    doc = story()
    before = copy.deepcopy(doc)
    ib.validate(doc)
    assert doc == before
