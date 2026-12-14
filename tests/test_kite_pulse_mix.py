"""Kite Pulse pieces in the content sections (judge/kite_pulse_mix.py,
contract/kite_pulse_mix.yaml; anooj, 2026-12-14).

One or two of every five pieces a section stores are problem-first Kite Pulse
pieces: the problem told from the sources, then ONE closing section, under a
heading naming the product, with its address and only figures from the product
overview. Code counts and checks; no model takes part (rule 2).

The shape and window tests need no database; the store tests at the end use the
local test database (`test_dsn`) with only each section's own table.
"""

from __future__ import annotations

import copy
import pathlib

import psycopg
import pytest

from judge import industry_blogs as ib
from judge import kite_pulse_mix as kpm
from judge import news_reports as nr

ROOT = pathlib.Path(__file__).resolve().parents[1]
R = kpm.rules()
P = kpm.Part

OPENING = P("", "Teams hit their plan limits in the middle of a task and lose the afternoon. " * 4)
PROBLEM = P(
    "Why the limit arrives as a surprise", "Nobody sees the shared usage until it is gone. " * 6
)
CLOSING = P(
    "How Kite Pulse shows the limit coming",
    "Kite Pulse shows how much of each plan limit is used, per person and across the team, "
    "and an agent heads to the lounge after 15 idle minutes. See kitepulse.com.",
)


def _problems(parts):
    return kpm.piece_problems(parts)


# ── the contract ────────────────────────────────────────────────────────────


def test_the_contract_holds_what_anooj_decided():
    # anooj, 2026-12-14: "1 or 2 if 5 are written", problem first, in the Blogs
    # section, the industry blogs and the News page's Analysis. A change to any of
    # these is a decision, not a tuning.
    assert (R["size"], R["min"], R["max"]) == (5, 1, 2)
    assert set(R["sections"]) == {"blogs", "industry_blogs", "news_reports"}
    assert R["domain"] == "kitepulse.com" and R["name"] == "Kite Pulse"


def test_the_product_overview_is_there_and_is_about_the_product():
    text = kpm.overview_text()
    assert "Kite Pulse" in text and len(text) > 5000


@pytest.mark.parametrize(
    "mutate, match",
    [
        (lambda c: c.pop("window"), "window"),
        (lambda c: c["product"].pop("overview"), "product.overview"),
        (lambda c: c["product"].update(url="http://kitepulse.com"), "https"),
        (lambda c: c["piece"].update(closing_max_share=1.5), "between 0 and 1"),
        (lambda c: c["window"].update(min=3, max=2), "min <= max"),
        (lambda c: c["window"].update(size=True), "whole numbers"),
        (lambda c: c.update(sections=["blogs", "youtube"]), "sections"),
    ],
)
def test_a_wrong_or_missing_key_is_refused_not_defaulted(mutate, match):
    import yaml

    raw = yaml.safe_load(kpm.CONTRACT.read_text(encoding="utf-8"))
    mutate(raw)
    with pytest.raises(kpm.MixConfigError, match=match):
        kpm.parse_rules(raw)


@pytest.mark.parametrize("text", ["Kite Pulse", "KitePulse", "kite-pulse", "see KITEPULSE.COM"])
def test_the_product_is_recognised_however_it_is_spelled(text):
    assert kpm.names_product(text)


def test_a_kite_and_a_pulse_apart_are_not_the_product():
    assert not kpm.names_product("a kite on the beach and a steady pulse")


# ── one piece's shape ───────────────────────────────────────────────────────


def test_a_piece_that_never_names_the_product_has_nothing_to_check():
    assert _problems([OPENING, PROBLEM]) == (False, [])


def test_a_problem_first_piece_passes():
    is_kp, problems = _problems([OPENING, PROBLEM, CLOSING])
    assert is_kp and problems == []


def test_the_product_named_before_its_closing_section_is_refused():
    early = P(PROBLEM.heading, PROBLEM.text + " Kite Pulse fixes this.")
    is_kp, problems = _problems([OPENING, early, CLOSING])
    assert is_kp and any("named only in the closing section" in p for p in problems)


def test_the_product_named_in_the_title_is_refused():
    titled = P("", "Kite Pulse and the plan limit. " + OPENING.text)
    assert any("the opening" in p for p in _problems([titled, PROBLEM, CLOSING])[1])


def test_the_closing_heading_must_name_the_product():
    unnamed = P("What to do about it", CLOSING.text)
    assert any("heading names" in p for p in _problems([OPENING, PROBLEM, unnamed])[1])


def test_the_closing_section_gives_the_address():
    bare = P(CLOSING.heading, CLOSING.text.replace(" See kitepulse.com.", ""))
    assert any("kitepulse.com" in p for p in _problems([OPENING, PROBLEM, bare])[1])


def test_a_closing_section_that_is_most_of_the_piece_is_refused():
    long = P(CLOSING.heading, CLOSING.text + " It shows the whole team at once." * 40)
    assert any("words; at most" in p for p in _problems([OPENING, PROBLEM, long])[1])


def test_a_figure_the_overview_does_not_give_is_refused():
    assert "47" not in kpm.overview_text()
    claim = P(CLOSING.heading, CLOSING.text + " It cuts spend by 47%.")
    problems = _problems([OPENING, PROBLEM, claim])[1]
    assert any("does not give: 47" in p for p in problems)


def test_a_figure_the_overview_gives_passes():
    assert "15 idle minutes" in kpm.overview_text()
    assert _problems([OPENING, PROBLEM, CLOSING])[1] == []


# ── the window ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "recent, is_kp, refused",
    [
        ([False] * 4, False, True),  # 0 in five: this one must be Kite Pulse
        ([False] * 4, True, False),
        ([True, True, False, False], True, True),  # 3 in five
        ([True, False, False, False], True, False),  # 2 in five
        ([True, False, False, False], False, False),  # 1 in five
        ([False, False], False, False),  # a new section: too few stored to need one
        ([True, False, True, False, False, False], True, False),  # only the last 4 count
    ],
)
def test_one_or_two_in_every_five(recent, is_kp, refused):
    assert (kpm.window_problem(recent, is_kp, "blogs") is not None) is refused


def test_the_slot_tells_the_writer_what_the_next_piece_is():
    assert kpm.slot([False] * 4, "blogs") == "must"
    assert kpm.slot([True, True, False, False], "blogs") == "must not"
    assert kpm.slot([True, False, False, False], "blogs") == "may"


def test_the_brief_is_problem_first_and_never_calls_it_a_coding_tool():
    must = kpm.brief("blogs", "must")
    assert "MUST be one" in must and "never call it a coding tool" in must
    assert R["overview"] in must and "kitepulse.com" in must
    assert "MUST NOT name Kite Pulse" in kpm.brief("blogs", "must not")


# ── each section's own format ───────────────────────────────────────────────

# News: the product overview is the ref a closing section cites.
from tests.test_news_reports import GOOD, PACK  # noqa: E402

KP_PACK = copy.deepcopy(PACK)
KP_PACK["refs"][nr.KP_REF] = nr._ref(
    "product",
    "Kite Pulse",
    "Kite Pulse (kitepulse.com). " + kpm.overview_text(),
    credit={"kind": "link", "label": "Kite Pulse", "url": "https://kitepulse.com"},
    own_words=True,
)
KP_REPORT = copy.deepcopy(GOOD)
KP_REPORT["slug"] = "tidal-and-the-plan-limit"
KP_REPORT["sources"] = [*GOOD["sources"], nr.KP_REF]
KP_REPORT["body"] += [
    {"h": "Where Kite Pulse comes in"},
    {
        "p": "Kite Pulse, from the company behind this board, shows each plan limit's use "
        "per person, at kitepulse.com.",
        "cites": [nr.KP_REF],
    },
]


def _ok(verdict):
    return verdict["ok"], [p for p in verdict["parts"] if not p["ok"]]


def test_a_kite_pulse_report_passes_and_says_so_in_its_public_form():
    v = nr.check(KP_REPORT, KP_PACK)
    assert v["ok"], _ok(v)
    assert v["public"]["kite_pulse"] is True


def test_a_plain_report_is_not_a_kite_pulse_report():
    v = nr.check(GOOD, KP_PACK)
    assert v["ok"] and v["public"]["kite_pulse"] is False


def test_a_report_naming_the_product_in_its_headline_is_refused():
    bad = copy.deepcopy(KP_REPORT)
    bad["headline"] = "Kite Pulse and the AI music purge"
    v = nr.check(bad, KP_PACK)
    assert not v["ok"]
    assert any(p["id"] == "kite_pulse" for p in _ok(v)[1])


def test_the_kite_pulse_domain_needs_the_product_ref_cited():
    bad = copy.deepcopy(KP_REPORT)
    bad["body"][-1]["cites"] = ["news:1"]
    assert not nr.check(bad, KP_PACK)["ok"]


# Industry blogs: the closing section is the last <h2> before the sources.
from tests.test_industry_blogs import REFS, story  # noqa: E402


def kp_story(slug="kp-story", position=1, **over):
    body = (
        '<h2 id="s1">One</h2><p>' + "Teams lose afternoons to plan limits nobody saw coming. " * 8
        + '</p><h2 id="s2">How Kite Pulse shows the limit coming</h2><p>Kite Pulse shows how '
        "much of each plan limit is used, per person and across the team, at kitepulse.com.</p>"
        + REFS
    )
    return story(slug, position, body_html=ib.clean_body(body), embeds=[], **over)


def test_a_kite_pulse_story_passes():
    ib.validate(kp_story())


def test_a_story_naming_the_product_in_its_title_is_refused():
    with pytest.raises(ib.StoryRefused) as e:
        ib.validate(kp_story(title="Kite Pulse and the plan limit."))
    assert any("closing section" in r for r in e.value.reasons)


# Blogs: everything outside the sections is the post's opening.
def test_a_blog_post_naming_the_product_in_its_title_is_caught():
    from generate_sample_blogs import blog_kp_parts

    essay = {
        "title": "Kite Pulse and plan limits",
        "sections": [
            {"heading": "Why limits surprise teams", "paragraphs": ["Nobody sees them coming."]},
            {"heading": "How Kite Pulse helps", "paragraphs": ["See kitepulse.com."]},
        ],
    }
    parts = blog_kp_parts(essay)
    assert [p.heading for p in parts] == ["", "Why limits surprise teams", "How Kite Pulse helps"]
    assert any("the opening" in p for p in kpm.piece_problems(parts)[1])


# Glossary: a few terms on the product's ground, each ending with its address.
def test_the_glossary_carries_kite_pulse_terms_that_end_with_the_address():
    from judge import glossary

    terms = {t["slug"]: t for t in glossary.load()}
    for slug in ("ai-plan-usage-limit", "shared-ai-seat", "ai-spend-attribution"):
        text = " ".join(str(v) for v in terms[slug].values() if isinstance(v, str))
        assert "Kite Pulse" in text and text.rstrip().endswith("(kitepulse.com).")


# ── the window at store time ────────────────────────────────────────────────


@pytest.fixture
def news_conn(test_dsn):
    from tests.test_news_reports import MIGRATION, PICTURE_TABLE

    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        c.execute("CREATE TABLE news_report_picture" + PICTURE_TABLE)
        c.commit()
        yield c


def _store_plain(conn, n, **kw):
    r = copy.deepcopy(GOOD)
    r["slug"] = f"plain-{n}"
    return nr.store(conn, r, KP_PACK, writer="claude-code", batch=True, **kw)


def test_a_fifth_plain_report_is_stored_refused_and_a_kite_pulse_one_is_not(news_conn):
    from tests.test_news_reports import NOW

    for n in range(4):
        assert _store_plain(news_conn, n, now=NOW)["status"] == "proposed"
    fifth = _store_plain(news_conn, 4, now=NOW)
    assert fifth["status"] == "refused"
    assert any(c["id"] == "kite_pulse_mix" for c in fifth["checks"])
    kp = nr.store(news_conn, KP_REPORT, KP_PACK, writer="claude-code", now=NOW, batch=True)
    assert kp["status"] == "proposed"
    assert kpm.recent(news_conn, "news_reports") == [False, False, False, True]


def test_a_rejected_report_is_not_counted(news_conn):
    from tests.test_news_reports import NOW

    for n in range(4):
        _store_plain(news_conn, n, now=NOW)
    news_conn.execute(
        "UPDATE news_report SET status = 'rejected', decided_at = now() WHERE slug = 'plain-0'"
    )
    assert kpm.recent(news_conn, "news_reports") == [False, False, False]
    assert _store_plain(news_conn, 4, now=NOW)["status"] == "proposed"


@pytest.fixture
def ib_conn(test_dsn):
    from tests.test_industry_blogs import MIGRATION

    with psycopg.connect(test_dsn, connect_timeout=10) as c:
        c.execute("DROP SCHEMA IF EXISTS public CASCADE")
        c.execute("CREATE SCHEMA public")
        c.execute(MIGRATION.read_text(encoding="utf-8"))
        c.commit()
        yield c


def test_an_industry_batch_of_five_without_a_kite_pulse_story_stores_nothing(ib_conn):
    docs = [story(f"s{n}", n + 1) for n in range(5)]
    got = ib.store(ib_conn, docs, writer="test")
    assert got["stored"] == [] and got["refused"][0]["slug"] == "s4"
    docs[2] = kp_story("s2", 3)
    assert len(ib.store(ib_conn, docs, writer="test")["stored"]) == 5


def test_an_industry_story_stored_again_is_not_counted_twice(ib_conn):
    ib.store(ib_conn, [story(f"s{n}", n + 1) for n in range(4)], writer="test")
    # s3 again changes nothing, so it does not make a fifth plain story.
    assert ib.store(ib_conn, [story("s3", 4)], writer="test")["already"] == ["s3"]
