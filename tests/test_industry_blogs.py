"""AI in industries blogs (judge/industry_blogs.py, 2026-12-01, PROPOSED).

What a stored story must be, and what the public reads may show: only approved
stories, in their edition's order, with keep-reading cards that carry no body.
"""

from __future__ import annotations

import copy
import pathlib

import psycopg
import pytest

from judge import industry_blogs as ib

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "contract" / "migrations" / "20261201T1000_industry_blog_post.sql"
KP_SKIP_MIGRATION = ROOT / "contract" / "migrations" / "20261214T1600_kite_pulse_skip.sql"

SVG = (
    '<svg viewBox="0 0 10 10" xmlns="http://www.w3.org/2000/svg">'
    '<rect width="10" height="10"/></svg>'
)
X = "https://x.com/someone/status/123"
REDDIT = "https://www.reddit.com/comments/abc123/"
REFS = (
    '<section class="refs" id="src"><h2>Sources</h2><ol>'
    '<li><a href="https://dev.to/a">One</a></li><li><a href="https://github.com/b">Two</a></li>'
    "</ol></section>"
)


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
        "body_html": ib.clean_body(
            '<h2 id="s1">One</h2><p>Text.</p><figure class="ib-embed" data-embed="0"></figure>'
            + REFS
        ),
        "embeds": [{"platform": "x", "url": X, "caption": "An X post on one thing."}],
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


def test_no_story_file_is_committed():
    # THE STORIES LIVE IN THE DATABASE, NOT THE REPO (Parvathi, 2026-12-08): the
    # finance, healthcare and retail story files were removed, and the repo is
    # public, so a story is drafted elsewhere, checked by `validate` at ingest
    # (scripts/industry_blogs.py), and stored in `industry_blog_post`. The folder
    # keeps only the writing standard and the writer agent's plan.
    import subprocess

    out = subprocess.run(["git", "ls-files", "--", "industry_blogs"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    # An empty listing (a sparse checkout, a renamed folder) must not pass.
    assert "industry_blogs/WRITING.md" in out, out
    stories = [p for p in out if p.endswith(".json")]
    assert stories == [], f"story files committed to the public repo: {stories}"
    assert {pathlib.PurePosixPath(p).name for p in out} <= {
        "WRITING.md", "ai-industries-blog-agent.md"}, out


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
        # The #705 review's probes, which a blocklist let through:
        "<img/onerror=alert(1) src=x>",
        "<svg/onload=alert(1)>",
        '<a href="jav&#x61;script:alert(1)">x</a>',
        '<a href="&#106;avascript:alert(1)">x</a>',
        '<a href="java	script:alert(1)">x</a>',
    ],
)
def test_markup_outside_the_allowlist_is_refused(bad):
    doc = story()
    doc["body_html"] += bad
    assert any("outside the allowlist" in r for r in reasons(doc))


def test_a_reddit_title_is_read_at_serve_time_never_stored(conn):
    conn.execute("CREATE TABLE iai_item (url text, platform text, title text)")
    conn.execute(
        "INSERT INTO iai_item VALUES (%s, 'reddit', 'A post title')",
        ("https://www.reddit.com/r/medicine/comments/abc123/a_post_title/",),
    )
    doc = story(
        embeds=[{"platform": "reddit", "url": REDDIT, "caption": "A Reddit post on one thing."}]
    )
    ib.store(conn, [doc], writer="test")
    ib.decide(conn, "a-story", "approve", by="Parvathi")
    stored = conn.execute("SELECT doc::text FROM industry_blog_post").fetchone()[0]
    assert "A post title" not in stored and "/r/medicine/" not in stored
    e = ib.find(conn, "healthcare", "a-story")["post"]["embeds"][0]
    assert (e["community"], e["title"]) == ("medicine", "A post title")
    assert e["url"].startswith("https://www.reddit.com/r/medicine/comments/abc123/")


def test_a_reddit_address_that_spells_its_title_is_refused():
    long = "https://www.reddit.com/r/sub/comments/abc123/in_just_100_days/"
    doc = story(embeds=[{"platform": "reddit", "url": long, "caption": "A post."}])
    assert any("reddit.com/comments/<id>/" in r for r in reasons(doc))


def test_the_reference_count_is_the_lists_own():
    assert any("reference list has 2" in r for r in reasons(story(references=5)))


def test_a_cover_the_html_parser_lowercased_is_refused():
    # An <img> parses SVG as XML: `viewbox` silently drops the picture's size.
    doc = story(cover={"svg": SVG.replace("viewBox", "viewbox"), "alt": "A picture."})
    assert any("well-formed SVG" in r for r in reasons(doc))


def test_an_unknown_industry_and_format_are_refused():
    got = reasons(story(domain="nowhere", kind="Listicle"))
    assert any("unknown industry" in r for r in got) and any("unknown format" in r for r in got)


def test_an_x_post_is_only_an_embed():
    # As in the board's blog posts: X and Reddit are data in `embeds`, one
    # numbered placeholder each, never the platform's markup in the body.
    assert any("placeholders" in r for r in reasons(story(embeds=[])))
    doc = story()
    doc["body_html"] += ib.clean_body(
        '<figure><blockquote><a href="https://twitter.com/i/status/9">x</a></blockquote></figure>'
    ).replace("<blockquote>", '<blockquote class="twitter-tweet">')
    assert any("embed's markup" in r for r in reasons(doc))
    assert any("caption" in r for r in reasons(story(embeds=[{"platform": "x", "url": X}])))


def test_a_contents_entry_must_point_into_the_body():
    assert any("#s9" in r for r in reasons(story(toc=[{"id": "s9", "label": "Nine"}])))


@pytest.fixture
def conn(test_dsn):
    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        # The Kite Pulse window reads recorded skips too (#752).
        c.execute(KP_SKIP_MIGRATION.read_text(encoding="utf-8"))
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
    # No body, and no source count: "From N posts" was taken off the cards (2026-12-04).
    assert "body_html" not in cards[0] and "sources" not in cards[0]


def test_a_decision_needs_a_name_and_a_stored_story(conn):
    ib.store(conn, [story()], writer="test")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "a-story", "approve", by=" ")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "nope", "approve", by="Parvathi")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "a-story", "publish", by="Parvathi")
    with pytest.raises(ib.DecisionRefused):
        ib.decide(conn, "a-story", "move_back", by="Parvathi")  # nothing to undo yet


def test_moving_back_keeps_who_decided_and_why(conn):
    ib.store(conn, [story()], writer="test")
    ib.decide(conn, "a-story", "approve", by="Parvathi", note="read it")
    ib.decide(conn, "a-story", "move_back", by="Anooj", note="numbers to check")
    status, by, at, note = conn.execute(
        "SELECT status, decided_by, decided_at, decision_note FROM industry_blog_post"
    ).fetchone()
    assert (status, by, at) == ("pending", "Parvathi", None)
    assert note.startswith("Was approved by Parvathi on ") and "(read it)" in note
    assert note.endswith("moved back by Anooj: numbers to check.")
    assert ib.find(conn, "healthcare", "a-story") is None


def test_a_story_is_not_mutated_by_validation():
    doc = story()
    before = copy.deepcopy(doc)
    ib.validate(doc)
    assert doc == before


def test_stats_count_stories_by_state_and_the_posts_they_used(conn):
    # The Blogs tab of the signed-in AI in industries page (2026-12-04).
    labelled = (
        '<section class="refs" id="src"><h2>Sources</h2><ol>'
        '<li><span class="plat">GitHub</span><a href="https://github.com/b">Two</a></li>'
        "</ol></section>"
    )
    second = story(
        "b-second", 2, kind="Tutorial", written_on="2026-12-02", references=1,
        body_html=ib.clean_body('<h2 id="s1">One</h2><p>Text.</p>'
                                '<figure class="ib-embed" data-embed="0"></figure>' + labelled),
        embeds=[{"platform": "reddit", "url": REDDIT, "caption": "A Reddit post on one thing."}],
    )
    third = story("c-third", 3, kind="Debate", written_on="2026-12-03")
    ib.store(conn, [story(), second, third], writer="test")
    ib.decide(conn, "a-story", "approve", by="Parvathi")
    ib.decide(conn, "c-third", "reject", by="Parvathi")
    got = {d["key"]: d for d in ib.stats(conn)["domains"]}
    hc = got["healthcare"]
    assert hc["written"] == 3
    assert hc["states"] == {"pending": 1, "approved": 1, "rejected": 1}
    # The rejected story counts as written, never in formats or posts.
    assert hc["formats"] == {"Field guide": 1, "Tutorial": 1}
    # X once, Reddit once, dev.to and GitHub from the unlabelled list ("Unlabelled"), and
    # GitHub again from the labelled one: the same link counts once, under its first label.
    assert hc["posts_used"] == 4 and hc["repeat_uses"] == 1
    assert hc["platforms"] == {"Unlabelled": 2, "Reddit": 1, "X": 1}
    # No reader for an industry's kind on this tab, so stats() does not send it (rule 9).
    assert "kind" not in hc
    assert hc["latest_written"] == "2026-12-02" and hc["last_approved"] is not None
    # An industry with no story is listed as none, not left out (rule 4).
    assert all(d["written"] == 0 for k, d in got.items() if k != "healthcare")
    # THE MAPPING: each story, in position order, with the posts it used.
    st = {x["slug"]: x for x in hc["stories"]}
    assert [x["slug"] for x in hc["stories"]] == ["a-story", "b-second", "c-third"]
    assert [(q["platform"], q["use"]) for q in st["b-second"]["posts"]] == [
        ("Reddit", "embedded"), ("GitHub", "cited")]
    # The GitHub link is used by two not-rejected stories; the rejected story's X post
    # is used by one other story, and the rejected story itself is not counted.
    assert st["b-second"]["posts"][1]["also_in"] == ["a-story"]
    assert st["c-third"]["status"] == "rejected"
    assert st["c-third"]["posts"][0]["also_in"] == ["a-story"]
    assert st["a-story"]["posts"][0]["label"] == "An X post on one thing."


def test_the_writing_guide_is_read_from_the_file_by_section(tmp_path, monkeypatch):
    # The Info view's rules, templates and brief come from WRITING.md as it stands.
    f = tmp_path / "WRITING.md"
    f.write_text(
        "# The rules\n\nOpening.\n\n## Voice\n\nA.\n\n## Brief\n\n```\n## not a section\n```\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(ib, "WRITING_FILE", f)
    got = ib.writing_guide()
    assert got["title"] == "The rules" and got["intro"] == "Opening."
    # A "## " inside a fenced block stays in its section.
    assert [s["title"] for s in got["sections"]] == ["Voice", "Brief"]
    assert "## not a section" in got["sections"][1]["body"]


def test_the_real_writing_guide_has_the_template_and_the_brief():
    titles = [s["title"] for s in ib.writing_guide()["sections"]]
    assert "The story template" in titles and "Brief for the writer" in titles
