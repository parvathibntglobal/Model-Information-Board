"""The Reddit community branch's code checks (collect/industry_ai/community_discovery.py,
scripts/community_branch.py), comm-4: the contract's refusals, the keyword plan and its
rotation, the free checks on a community's own fields, the read tiers and queue, the
retried search, the evidence of a listing, its gates and its grade. No network, no DB."""

from __future__ import annotations

import copy
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from collect.industry_ai import community_discovery as cd
from collect.industry_ai.pipeline import Result
from scripts import community_branch as cb

NOW = datetime(2026, 12, 21, tzinfo=UTC)


@pytest.fixture(scope="module")
def ccfg():
    return cd.load()


def _write(tmp_path: Path, raw: dict) -> Path:
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return p


def _raw():
    return yaml.safe_load(cd.CONTRACT.read_text(encoding="utf-8"))


# ── the contract ──


def test_the_shipped_contract_loads_against_the_industries():
    from collect.industry_ai import config as iai_config

    ccfg = cd.load(cfg=iai_config.load())
    assert ccfg["pipeline_version"] == "comm-6" and ccfg["keywords"]


def _kw(r, ind):
    return r["keywords"][ind]


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.pop("reads"),
        lambda r: r.__setitem__("extra", 1),
        lambda r: r["grades"].__setitem__("min_ai_share", 1.5),
        lambda r: r["grades"].__setitem__("a_min_posts", -1),
        lambda r: r["grades"].__setitem__("busy_min_ai_share", 0.9),
        lambda r: r["community_search"].__setitem__("max_requests", True),
        lambda r: r["community_search"].__setitem__("per_minute", 0),
        lambda r: r["community_search"].__setitem__("keywords_per_run", 0),
        lambda r: r["community_search"].__setitem__("search_industry_words", "no"),
        lambda r: r.__setitem__("leave_out_watched", "yes"),
        lambda r: r["s2"].__setitem__("english_only", 1),
        lambda r: r["s2"].__setitem__("very_large_at", 10),
        lambda r: r["s2"].__setitem__("english_words", []),
        lambda r: r["gates"]["name_patterns"].__setitem__("jobs", "(unclosed"),
        lambda r: r["gates"].__setitem__("name_patterns", ["job"]),
        lambda r: r["reads"].__setitem__("read_tiers", [5]),
        lambda r: r["reads"].__setitem__("sample_tiers", [1]),
        lambda r: r["keywords"].__setitem__(
            "personal", {"industry": ["x"], "ai_pairs": [], "post_words": []}
        ),
        lambda r: r["keywords"].__setitem__(
            "legal", {"industry": [], "ai_pairs": [], "post_words": []}
        ),
        lambda r: _kw(r, "legal").pop("post_words"),
        lambda r: _kw(r, "legal")["industry"].append("legal   tech"),
        # one word, one industry
        lambda r: _kw(r, "finance")["industry"].append("compliance"),
        lambda r: _kw(r, "legal")["post_words"].append("lawyer"),
        lambda r: _kw(r, "finance")["post_words"].append("lawyers"),
        lambda r: _kw(r, "finance")["ai_pairs"].append("legal AI"),
    ],
)
def test_the_contract_refuses_a_wrong_value(tmp_path, change):
    raw = _raw()
    change(raw)
    with pytest.raises(cd.CommunityConfigError):
        cd.load(_write(tmp_path, raw))


# ── S1: the keyword plan and its rotation ──


def _plan_cfg(industry_words=False):
    return {
        "community_search": {"search_industry_words": industry_words},
        "keywords": {
            "legal": {"industry": ["legal tech"], "ai_pairs": ["legal AI"], "post_words": []},
            "finance": {"industry": ["fintech"], "ai_pairs": ["AI finance"], "post_words": []},
        },
    }


def test_the_search_asks_ai_pairs_only_unless_industry_words_are_on():
    assert [p["keyword"] for p in cd.plan(_plan_cfg())] == ["legal AI", "AI finance"]
    on = {p["keyword"]: p["industries"] for p in cd.plan(_plan_cfg(industry_words=True))}
    assert on["legal tech"] == {"legal": "industry"} and len(on) == 4


def test_a_run_asks_the_keywords_asked_longest_ago_first():
    planned = [{"keyword": k, "industries": {}} for k in ("a", "b", "c", "d")]
    asked = {"a": NOW, "b": NOW - timedelta(days=3), "c": NOW - timedelta(days=1)}
    # never asked first, then oldest
    assert [p["keyword"] for p in cd.rotate(planned, asked, 3)] == ["d", "b", "c"]
    assert [p["keyword"] for p in cd.rotate(planned, {}, 2)] == ["a", "b"]


# ── S2: words, the free checks and the read tiers ──


def _cfg():
    return SimpleNamespace(ai_terms=("ai", "llm", "machine learning"))


def _m():
    keywords = {
        "legal": {"industry": ["legal tech", "lawyer"], "ai_pairs": [], "post_words": []},
        "film": {"industry": ["filmmaking"], "ai_pairs": [], "post_words": []},
    }
    return cd.Matcher(_cfg(), {"keywords": keywords})


def _c(name="somecommunity", title="", desc="", **kw):
    return {"name": name, "title": title, "public_description": desc, **kw}


@pytest.mark.parametrize(
    "c, ai",
    [
        (_c(title="Legal AI tools"), True),
        (_c(name="ClinicianAI"), True),
        (_c(name="legal_ai"), True),
        (_c(desc="We said nothing about airlines or Thai food"), False),
        (_c(name="aircraft"), False),
        (_c(desc="LLM workflows"), True),
    ],
)
def test_ai_terms_match_whole_words_only(c, ai):
    assert _m().has_ai(c) is ai


def test_an_industry_word_matches_whole_singular_or_plural():
    m = _m()
    assert m.names_industry(_c(title="Legal tech news"), "legal")
    assert m.names_industry(_c(desc="for lawyers"), "legal")
    assert not m.names_industry(_c(desc="paralegal techniques"), "legal")
    assert cd.words_pattern(("tax",)).search("taxes due") is not None
    assert cd.words_pattern(("car",)).search("carpet") is None


def test_an_industry_word_run_together_in_the_name_names_the_industry():
    m = _m()
    assert m.names_industry(_c(name="legaltechnews"), "legal")
    # Only in the name: run together in the text names nothing.
    assert not m.names_industry(_c(desc="legaltech"), "legal")


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({"subreddit_type": "private"}, "type_private"),
        ({"quarantine": True}, "quarantined"),
        ({"over18": True}, "adult"),
        ({"lang": "de"}, "not_english"),
        ({"name": "legaltechjobs"}, "name_jobs"),
        ({"name": "NoAIArt"}, "name_against_ai"),
        ({"name": "sideproject"}, "name_showcase"),
        ({"name": "AIToolsCompare"}, "name_tool_roundup"),
        ({"name": "aiincomelab"}, "name_money_making"),
        ({"subscribers": 10}, cd.UNDER_FLOOR),
    ],
)
def test_each_free_check_sets_a_community_aside(ccfg, fields, reason):
    why, _ = cd.s2_check({**_c(), **fields}, ccfg, in_keyword_config=False)
    assert reason in why


@pytest.mark.parametrize(
    "lang, title, desc, english",
    [
        ("en-us", "", "", True),
        ("en-gb", "Kliniken", "", True),
        ("ar", "Project managers", "A place for project managers to talk", True),
        ("de", "Finanzen", "Alles rund um Geld und Finanzen", False),
        ("pt", "Medicina", "Comunidade para estudantes de medicina do Brasil", False),
        (None, "", "", True),
    ],
)
def test_not_english_needs_both_the_language_and_no_english_word(ccfg, lang, title, desc, english):
    why, _ = cd.s2_check(_c(title=title, desc=desc, lang=lang), ccfg, in_keyword_config=False)
    assert ("not_english" not in why) is english


def test_size_and_the_keyword_config_are_labels_and_unknowns_pass(ccfg):
    why, labels = cd.s2_check(_c(subscribers=5 * 10**6), ccfg, in_keyword_config=True)
    assert why == [] and labels == [cd.IN_KEYWORD_CONFIG, cd.VERY_LARGE]
    for f in ({"subreddit_type": "restricted"}, {"lang": None}, {"subscribers": None}):
        assert cd.s2_check({**_c(), **f}, ccfg, in_keyword_config=False) == ([], [])


def test_tier_one_has_its_own_lower_member_floor(ccfg):
    s2 = ccfg["s2"]
    low, floor = int(s2["tier1_subscriber_floor"]), int(s2["subscriber_floor"])
    assert low < floor
    between = _c(subscribers=low)
    assert cd.UNDER_FLOOR not in cd.s2_check(between, ccfg, in_keyword_config=False, tier=1)[0]
    for tier in (None, 2, 3, 4):
        why, _ = cd.s2_check(between, ccfg, in_keyword_config=False, tier=tier)
        assert cd.UNDER_FLOOR in why
    under = _c(subscribers=low - 1)
    assert cd.UNDER_FLOOR in cd.s2_check(under, ccfg, in_keyword_config=False, tier=1)[0]


def test_a_new_s2_answer_replaces_s2_and_retired_labels_and_keeps_listing_labels():
    old = [cd.VERY_LARGE, cd.UNDER_FLOOR, "tool_roundup", cd.LOW_ENGAGEMENT]
    assert cd.with_s2_labels(old, [cd.IN_KEYWORD_CONFIG]) == [
        cd.IN_KEYWORD_CONFIG,
        cd.LOW_ENGAGEMENT,
    ]


@pytest.mark.parametrize(
    "c, found_for, tier",
    [
        (_c(title="Legal tech and AI"), {}, (1, "legal")),
        (_c(title="Lawyers chat"), {}, (2, "legal")),
        (_c(title="AI tools"), {"legal": "ai_pair"}, (3, None)),
        (_c(name="pcmasterrace", title="Gaming rigs"), {"legal": "ai_pair"}, (4, None)),
        # Naming two industries: one whose keywords found it first.
        (_c(title="AI for lawyers and filmmaking"), {"film": "ai_pair"}, (1, "film")),
    ],
)
def test_the_read_tiers_come_from_the_pipelines_own_words(c, found_for, tier):
    assert cd.reading_tier(c, found_for, _m()) == tier


def test_the_order_inside_a_tier():
    def row(name, tier, subs, labels=(), inds=1):
        return {
            "name": name,
            "found": {"search": {"found_for": {f"i{i}": "ai_pair" for i in range(inds)}}},
            "counts": {"tier": tier, "meta": {"subscribers": subs}, "labels": list(labels)},
        }

    rows = [
        row("big", 1, 9000),
        row("many_industries", 1, 10**5, inds=9),
        row("mid", 1, 2000),
        row("huge", 1, 4 * 10**7, labels=[cd.VERY_LARGE]),
        row("t2", 2, 10**6),
    ]
    order = [r["name"] for r in sorted(rows, key=cd.order_key)]
    assert order == ["big", "mid", "many_industries", "huge", "t2"]


def test_community_fields_from_a_search_result():
    raw = {
        "display_name": "LegalTech",
        "subscribers": 12000,
        "over18": False,
        "subreddit_type": "public",
        "lang": "en",
        "title": "t" * 500,
        "public_description": "d",
        "description": "long sidebar not kept",
    }
    f = cd.community_fields({"kind": "t5", "data": raw})  # Reddit's wrapping, 2026-12-21
    assert f["name"] == "LegalTech" and f["subscribers"] == 12000
    assert len(f["title"]) == 200 and "description" not in f
    assert cd.community_fields({**raw, "subscribers": None})["subscribers"] is None


# ── S3: the read queue ──


class _Conn:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, *_a):
        return self

    def fetchall(self):
        return self.rows


def _queue_rows(first="old", last="old"):
    return [
        (f"t{t}_{i}", "candidate", {"search": {}}, {"tier": t}, first, last)
        for t in (1, 2, 3, 4)
        for i in range(10)
    ]


def test_the_queue_reads_tier_one_and_draws_a_share_from_tier_two(ccfg):
    backlog = {**ccfg, "reads": {**ccfg["reads"], "read_backlog": True}}
    got = cb.pick(_Conn(_queue_rows()), backlog, NOW, 20, rng=random.Random(1))
    drawn = [r for r in got if r["counts"]["picked"] == "drawn"]
    assert len(drawn) == round(20 * ccfg["reads"]["sample_share"])
    assert {r["counts"]["tier"] for r in drawn} == {2}
    # tier 1 in order; tiers 3 and 4 are never read
    assert {r["counts"]["tier"] for r in got if r["counts"]["picked"] == "order"} == {1}
    assert len(got) == 10 + len(drawn)


def test_the_backlog_is_not_read(ccfg):
    assert ccfg["reads"]["read_backlog"] is False
    rows = [
        *_queue_rows(),
        ("new_1", "candidate", {"search": {}}, {"tier": 1}, "run1", "run1"),
        # Found first by an earlier run and found again by this one (comm-5).
        ("again_1", "candidate", {"search": {}}, {"tier": 1}, "old", "run1"),
    ]
    got = cb.pick(_Conn(rows), ccfg, NOW, 20, run_id="run1")
    assert sorted(r["name"] for r in got) == ["again_1", "new_1"]


def test_the_run_caps_stay_under_the_days_requests(ccfg):
    assert cb.caps(ccfg, 0)["reddit_search"] == ccfg["community_search"]["max_requests"]
    late = cb.caps(ccfg, int(ccfg["reddit_daily_requests"]) - 10)
    assert late["reddit_search"] + late["reddit_listing"] <= 10
    assert cb.caps(ccfg, 10**6) == {"reddit_search": 0, "reddit_listing": 0, "left": 0}
    # A named read makes no search, so its listings keep the requests.
    assert cb.caps(ccfg, 0, search=False)["reddit_search"] == 0


# ── the search's retries and pacing ──


class _Runner:
    def __init__(self, answers):
        self.answers = list(answers)
        self.asked = []

    def search_communities(self, kw, cursor):
        self.asked.append((kw, cursor))
        return self.answers.pop(0)


def _search_cfg(retries=2):
    return {"community_search": {"retries": retries, "retry_wait_seconds": 120}}


def test_a_failed_search_is_asked_again_after_the_wait():
    slept = []
    r = _Runner([(None, None, "success false"), ([{"name": "a"}], "c2", None)])
    got, nxt, n, failure = cd.search_with_retries(
        r,
        "legal tech",
        "c1",
        _search_cfg(),
        cd.Pacer(6000, sleep=slept.append),
        sleep=slept.append,
    )
    assert (got, nxt, n, failure) == ([{"name": "a"}], "c2", 2, None)
    assert 120.0 in slept and r.asked == [("legal tech", "c1")] * 2


def test_a_search_failing_every_time_is_a_failure_not_nothing_found():
    r = _Runner([(None, None, "HTTP 429")] * 3)
    got, _, n, failure = cd.search_with_retries(
        r, "x", None, _search_cfg(), cd.Pacer(6000, sleep=lambda s: None), sleep=lambda s: None
    )
    assert got is None and n == 3 and failure == "HTTP 429"


def test_the_pacer_spaces_requests():
    t = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        t[0] += s

    p = cd.Pacer(20, sleep=sleep, clock=lambda: t[0])
    p.wait()
    t[0] += 1.0
    p.wait()
    assert slept == [pytest.approx(2.0)] and p.waited == pytest.approx(2.0)


def test_a_provider_stop_is_asked_once_more_before_it_holds():
    from collect.industry_ai.discovery import stop_step

    assert stop_step(4, 5, 1) == "go"
    assert stop_step(5, 5, 1) == "probe"
    assert stop_step(5, 5, 0) == "stop"


# ── S4: the evidence and counts of a listing ──


def _item(n, author="a1", day=1, text="", **kw):
    return SimpleNamespace(
        id=f"reddit:{n}",
        text=text,
        title=text,
        body="",
        url=f"https://www.reddit.com/r/legaltech/comments/{n}/x/",
        author_id=author,
        created_at=NOW - timedelta(days=day),
        removed_by=kw.get("removed_by", ""),
        flair=kw.get("flair"),
    )


def _res(verdict="kept", ai=True, reason=None, flags=(), ctype=None):
    return Result(
        verdict=verdict,
        reason=reason,
        domains=[],
        flags=list(flags),
        ai_terms=["ai"] if ai else [],
        content_type=ctype,
    )


def test_evidence_reads_the_pipelines_own_words_in_every_post(ccfg):
    texts = [
        "How AI Overviews change SERP rankings",  # AI, a marketing post word
        "A law firm tried AI on its contracts",  # AI, a legal industry word
        "AI and nothing else",  # AI, no industry
        "Selling SEO audits",  # junk: not AI
        "Our law firm hired a paralegal",  # not AI, names legal
    ]
    items = [_item(i, author=f"a{i}", text=t) for i, t in enumerate(texts)]
    res = {
        "reddit:0": _res(),
        "reddit:1": _res(),
        "reddit:2": _res(),
        "reddit:3": _res(verdict="dropped", reason="selling"),
        "reddit:4": _res(ai=False),
    }
    ccfg = copy.deepcopy(ccfg)
    ccfg["gates"]["junk_reasons"] = ["selling"]
    ev = cd.evidence_of(items, res, ccfg)
    assert [r[0] for r in ev["ai"]] == ["reddit:0", "reddit:1", "reddit:2"]
    assert [r[0] for r in ev["industries"]["marketing"]] == ["reddit:0"]
    assert [r[0] for r in ev["industries"]["legal"]] == ["reddit:1"]
    # C reads any post naming an industry, AI or not
    assert [r[0] for r in ev["named"]["legal"]] == ["reddit:1", "reddit:4"]
    assert ev["ai"][0][1] != "a0"  # an author is a hash, never the id
    ccfg["skip_industries"] = ["marketing"]
    assert "marketing" not in cd.evidence_of(items, res, ccfg)["industries"]


def test_listing_counts_activity_and_shares(ccfg):
    items = [_item(i, author=f"a{i % 5}", day=i % 7) for i in range(14)]
    items[0].removed_by = "moderator"
    res = {it.id: _res(ai=i < 7) for i, it in enumerate(items)}
    lc = cd.listing_counts(items, res, ccfg)
    assert lc["posts"] == 14 and lc["ai_posts"] == 7 and lc["removed_posts"] == 1
    assert lc["span_days"] == 6.0 and lc["posts_per_week"] == pytest.approx(16.3)


# ── S5 and S6: gates, labels and grades ──


def _ev(top=5, authors=3, days=3, industry="legal", extra_ai=0, named=0, ai_people=None):
    rows = [[f"p{i}", f"h{i % authors}", f"2026-12-{10 + i % days:02d}"] for i in range(top)]
    ai = rows + [[f"x{i}", f"hx{i % (ai_people or 1)}", "2026-12-01"] for i in range(extra_ai)]
    plain = rows + [[f"n{i}", f"hn{i}", "2026-12-02"] for i in range(named)]
    return cd.evidence_counts(
        {
            "ai": ai,
            "industries": {industry: rows} if rows else {},
            "named": {industry: plain} if plain else {},
        }
    )


def _listing(**kw):
    base = {
        "posts": 25,
        "span_days": 5.0,
        "posts_per_week": 35.0,
        "ai_posts": 13,
        "ai_share": 0.52,
        "junk_posts": 0,
        "junk_share": 0.0,
        "removed_posts": 0,
        "removed_share": 0.0,
        "one_voice_share": 0.2,
        "product_posts": 0,
        "product_share": 0.0,
        "question_share": 0.0,
    }
    return {**base, **kw}


def _grade(name, ev, lc, ccfg, **kw):
    status, on_list, industry, why, _ = cd.classify(name, ev, lc, ccfg, **kw)
    return cd.grade_of(status, on_list, why, read=True), industry, why


def test_a_is_ai_posts_naming_one_industry(ccfg):
    assert _grade("legaltech", _ev(), _listing(), ccfg) == ("A", "legal", [])
    assert "few_industry_authors" in cd.a_short(_ev(authors=1), ccfg)
    assert "few_industry_days" in cd.a_short(_ev(days=1), ccfg)
    # A listing that spans less than the days bar is not held to it.
    assert _grade("x", _ev(days=1), _listing(span_days=0.5), ccfg)[0] == "A"
    # Short of A with AI under the bar, its industry posts make it C.
    assert _grade("x", _ev(days=1), _listing(ai_posts=8, ai_share=0.32), ccfg)[0] == "C"
    weak = _ev(top=3, extra_ai=200, ai_people=1)
    assert "weak_industry_fit" in cd.a_short(weak, ccfg)


def test_a_needs_half_its_posts_about_ai_or_forty_percent_when_busy_and_big(ccfg):
    floor = int(ccfg["s2"]["subscriber_floor"])
    lc = _listing(ai_posts=11, ai_share=0.44, median_score=9, median_comments=3)
    assert _grade("legaltech", _ev(), lc, ccfg, subscribers=floor)[0] == "A"
    quiet = {**lc, "median_score": 1, "median_comments": 0}
    assert _grade("legaltech", _ev(), quiet, ccfg, subscribers=floor)[0] != "A"
    assert _grade("legaltech", _ev(), lc, ccfg, subscribers=None)[0] != "A"
    unknown = {**lc, "median_score": None, "median_comments": None}
    assert _grade("legaltech", _ev(), unknown, ccfg, subscribers=floor)[0] != "A"


def test_b_is_a_tier_one_community_posting_ai_whose_posts_rarely_name_the_industry(ccfg):
    # r/film_ai on 2026-12-22: AI from many people, few posts name film.
    ev = _ev(top=2, authors=1, days=1, industry="film", extra_ai=14, ai_people=8)
    lc = _listing(ai_posts=16, ai_share=0.6, span_days=5.0)
    assert _grade("film_ai", ev, lc, ccfg, tier_industry="film") == ("B", "film", [])
    # Not tier 1: no B.
    assert _grade("film_ai", ev, lc, ccfg)[0] == "D"
    # A general AI community whose description mentions an industry once, with no AI post
    # naming it, is not B (r/artificialintelligenc and "self-driving cars", 2026-12-22).
    general = _ev(top=0, extra_ai=20, ai_people=10)
    assert _grade("x", general, lc, ccfg, tier_industry="automotive")[2] == [cd.GENERAL_AI]


def test_the_description_admits_nobody(ccfg):
    # Naming AI and an industry is not a way in (r/voxelgamedev, 1 AI post of 25).
    ev = _ev(top=0, extra_ai=1)
    lc = _listing(ai_posts=1, ai_share=0.04)
    assert _grade("legaltech", ev, lc, ccfg, tier_industry="legal")[0] == "D"


def test_c_is_an_industry_community_with_some_ai(ccfg):
    ev = _ev(top=1, authors=1, days=1, named=6)
    lc = _listing(ai_posts=1, ai_share=0.04)
    assert _grade("radiology", ev, lc, ccfg) == ("C", "legal", [cd.PLAIN_INDUSTRY])
    # Mostly AI, naming no one industry well: general AI, not C (r/creatorsai).
    mostly_ai = _ev(top=1, authors=1, days=1, named=6, extra_ai=20, ai_people=10)
    assert _grade("creatorsai", mostly_ai, _listing(ai_posts=21, ai_share=0.84), ccfg)[2] == [
        cd.GENERAL_AI
    ]
    no_ai = _ev(top=0, named=6)
    assert _grade("radiology", no_ai, _listing(ai_posts=0, ai_share=0.0), ccfg)[0] == "D"


def test_d_names_a_general_ai_community_or_what_fell_short(ccfg):
    gen = _ev(top=0, extra_ai=20, ai_people=10)
    assert _grade("localllm", gen, _listing(ai_posts=20, ai_share=0.8), ccfg) == (
        "D",
        None,
        [cd.GENERAL_AI],
    )
    none = _ev(top=0)
    assert _grade("x", none, _listing(ai_posts=0, ai_share=0.0), ccfg)[2] == ["no_ai_in_listing"]


@pytest.mark.parametrize(
    "lc, reason",
    [
        ({"junk_posts": 10, "junk_share": 0.4}, "junk_share"),
        ({"removed_posts": 10, "removed_share": 0.4}, "removed_share"),
        ({"one_voice_share": 0.9}, "one_voice"),
        ({"product_posts": 10, "product_share": 0.8}, "product_showcase"),
        ({"posts": 3}, "too_quiet"),
        ({"posts_per_week": 0.5}, "inactive"),
    ],
)
def test_each_gate_sets_a_read_community_aside(ccfg, lc, reason):
    status, _, _, why, _ = cd.classify("legaltech", _ev(), _listing(**lc), ccfg)
    assert status == "set_aside" and reason in why


def test_engagement_is_a_label_never_a_reason(ccfg):
    items = [_item(i, author=f"a{i % 3}", day=i % 7 + 2) for i in range(10)]
    for it in items:
        it.engagement = {"score": 1, "comments": 0}
    res = {it.id: _res() for it in items}
    lc = cd.listing_counts(items, res, ccfg, NOW)
    assert lc["median_score"] == 1 and lc["median_comments"] == 0 and lc["distinct_authors"] == 3
    _, _, _, why, labels = cd.classify("legaltech", _ev(), lc, ccfg, now=NOW)
    assert cd.LOW_ENGAGEMENT in labels and cd.LOW_ENGAGEMENT not in why
    for it in items:  # no count carried: unknown, never low
        del it.engagement
    lc = cd.listing_counts(items, res, ccfg, NOW)
    assert lc["median_score"] is None
    assert cd.LOW_ENGAGEMENT not in cd.classify("legaltech", _ev(), lc, ccfg)[4]


def test_link_dump_english_and_new_community_are_labels(ccfg):
    words = "kaufen sie jetzt diese werkzeuge heute billig online hier"
    items = [_item(i, author=f"a{i}", day=2, text=words) for i in range(10)]
    for it in items:
        it.link = "https://www.Tools.example.com/x"
    res = {it.id: _res() for it in items}
    lc = cd.listing_counts(items, res, ccfg, NOW)
    assert lc["link_share"] == 1.0 and lc["top_link_domain"] == "tools.example.com"
    assert lc["english_share"] == 0.0
    born = (NOW - timedelta(days=10)).timestamp()
    labels = cd.classify("legaltech", _ev(), lc, ccfg, created_utc=born, now=NOW)[4]
    assert {cd.LINK_DUMP, cd.POSTS_NOT_ENGLISH, cd.NEW_COMMUNITY} <= set(labels)


def test_the_grade_is_derived_from_where_a_read_put_a_community():
    assert cd.grade_of("verified", "industry", [], read=True) == "A"
    assert cd.grade_of("rejected", "likely", [], read=True) == "B"
    assert cd.grade_of("set_aside", None, [cd.PLAIN_INDUSTRY], read=True) == "C"
    assert cd.grade_of("set_aside", None, ["too_quiet"], read=True) == "D"
    assert cd.grade_of("candidate", None, [], read=False) is None


def test_similar_names_are_grouped_for_the_reviewer():
    from judge.industry_ai.discovery_view import sibling_groups

    g = sibling_groups(["seo", "doseo", "seo_llm", "aivideo", "aivideos", "ai", "film_ai"])
    assert g["seo"] == ["doseo", "seo_llm"] and g["aivideo"] == ["aivideos"]
    assert "film_ai" not in g and "ai" not in g


# ── a person's decision (judge/industry_ai/discovery_view.py decide_community) ──


class _DecideConn:
    """Answers decide_community's reads from one community row and records its writes."""

    def __init__(self, status, industry="legal", tables=True, audit=False):
        self.row = None if status is None else (status, industry)
        self.tables = tables
        self.audit = audit
        self.writes = []
        self.committed = False
        self._last = None

    def execute(self, sql, params=()):
        if "to_regclass('public.iai_community_decision')" in sql:
            self._last = (self.tables,)
        elif "to_regclass('public.iai_community')" in sql:
            self._last = (False,)
        elif sql.startswith("SELECT status"):
            self._last = self.row
        elif sql.startswith("SELECT counts ? 'audit'"):
            self._last = None if self.row is None else (self.audit, self.row[0])
        else:
            self.writes.append((sql.split()[0], params))
            self._last = None
        return self

    def fetchone(self):
        return self._last

    def commit(self):
        self.committed = True


def test_a_community_on_to_review_is_verified_or_rejected_with_who_decided():
    from judge.industry_ai import discovery_view as dv

    conn = _DecideConn("to_review")
    got = dv.decide_community(conn, name="r/LegalTech", action="verify", by="a@example.org")
    assert got == {"ok": True, "decision": "verified", "industry": "legal"}
    assert [w[0] for w in conn.writes] == ["UPDATE", "INSERT"] and conn.committed
    assert conn.writes[1][1] == ("reddit", "legaltech", "legal", None, "a@example.org")

    conn = _DecideConn("verified")
    dv.decide_community(conn, name="legaltech", action="verify", by="a", industry="healthcare")
    assert conn.writes[0][1][0] == "healthcare"

    conn = _DecideConn("to_review")
    got = dv.decide_community(conn, name="legaltech", action="reject", by="a", reason="selling")
    assert got["decision"] == "rejected" and conn.writes[1][1][3] == "selling"


@pytest.mark.parametrize(
    "status, kw, refused",
    [
        ("to_review", {"action": "reject"}, "needs its reason"),
        ("to_review", {"action": "delete"}, "unknown action"),
        ("candidate", {"action": "verify"}, "not one a person decides"),
        ("set_aside", {"action": "verify"}, "not one a person decides"),
        (None, {"action": "verify"}, "not one a person decides"),
        ("to_review", {"action": "verify", "industry": "astrology"}, "not one of the"),
    ],
)
def test_a_decision_the_page_may_not_make_is_refused_and_writes_nothing(status, kw, refused):
    from judge.industry_ai import discovery_view as dv

    conn = _DecideConn(status)
    with pytest.raises(dv.DecisionRefused, match=refused):
        dv.decide_community(conn, name="legaltech", by="a", **kw)
    assert conn.writes == [] and not conn.committed


def test_without_the_decision_table_nothing_is_decided():
    from judge.industry_ai import discovery_view as dv

    conn = _DecideConn("to_review", tables=False)
    with pytest.raises(dv.DecisionRefused, match="20261223T1200"):
        dv.decide_community(conn, name="legaltech", action="verify", by="a")
    assert conn.writes == []


def test_an_audit_reading_is_recorded_on_a_drawn_set_aside_and_moves_nothing():
    from judge.industry_ai import discovery_view as dv

    conn = _DecideConn("set_aside", audit=True)
    got = dv.decide_community(conn, name="aiui", action="audit_keep", by="a", reason="real")
    assert got == {"ok": True, "decision": "audit_keep"}
    # One INSERT, and no UPDATE: the community keeps its status.
    assert [w[0] for w in conn.writes] == ["INSERT"]
    assert conn.writes[0][1] == ("reddit", "aiui", "audit_keep", "real", "a")

    conn = _DecideConn("set_aside", audit=False)
    with pytest.raises(dv.DecisionRefused, match="not on the audit list"):
        dv.decide_community(conn, name="aiui", action="audit_agree", by="a")
    assert conn.writes == []


def test_an_audit_reading_is_refused_once_the_community_left_set_aside():
    # #854 review, 8: a later run moved it to To review with its audit mark still on.
    from judge.industry_ai import discovery_view as dv

    conn = _DecideConn("to_review", audit=True)
    with pytest.raises(dv.DecisionRefused, match="no longer set aside"):
        dv.decide_community(conn, name="aiui", action="audit_agree", by="a")
    assert conn.writes == []


def test_the_audit_mark_goes_when_a_community_leaves_set_aside():
    counts = {"tier": 1, "audit": {"run": "r1", "step": "s2"}}
    assert cb.audit_kept(counts, "set_aside") == counts
    assert "audit" not in cb.audit_kept(counts, "to_review")
    assert "audit" not in cb.audit_kept(counts, "candidate")
    assert cb.audit_kept(counts, "to_review")["tier"] == 1


class _ListingConn:
    """Records not_readable's write."""

    def __init__(self):
        self.sql, self.params, self.committed = None, None, False

    def execute(self, sql, params=()):
        self.sql, self.params = sql, params
        return self

    def commit(self):
        self.committed = True


def test_a_named_read_of_an_unreadable_community_changes_no_status():
    # #854 review, 6: a verified community that now answers 404 stays verified.
    conn = _ListingConn()
    cb.not_readable(conn, "legaltech", {"tier": 1}, "HTTP 404", "run9", named=True)
    assert "status" not in conn.sql and "industry" not in conn.sql and conn.committed
    assert json.loads(conn.params[0])["listing_error"] == "HTTP 404"

    conn = _ListingConn()
    cb.not_readable(conn, "legaltech", {"tier": 1}, "HTTP 404", "run9", named=False)
    assert "status = 'set_aside'" in conn.sql and conn.params[0] == ["not_readable"]


def test_the_audit_draws_at_most_per_step_from_each_step_it_was_given():
    rows = {"s2": [f"s{i}" for i in range(30)], "listing": ["a", "b"], "empty": []}
    got = cd.audit_draw(rows, 5, random.Random(3))
    assert set(got) == {"s2", "listing"}
    assert len(got["s2"]) == 5 and set(got["s2"]) <= set(rows["s2"])
    assert got["listing"] == ["a", "b"]


def test_the_contract_carries_a_whole_audit_count(ccfg, tmp_path):
    assert int(ccfg["audit"]["per_step"]) >= 1
    raw = yaml.safe_load(cd.CONTRACT.read_text(encoding="utf-8"))
    raw["audit"]["per_step"] = 2.5
    with pytest.raises(cd.CommunityConfigError, match="whole number"):
        cd.load(_write(tmp_path, raw))


def test_reddit_s_own_picture_and_video_hosts_are_not_outside_links():
    for link in (
        "https://i.redd.it/x.jpg",
        "https://v.redd.it/abc",
        "https://www.reddit.com/r/x/",
        "https://preview.redd.it/y.png",
        "https://old.reddit.com/r/x",
    ):
        assert cd.link_domain(link) is None
    assert cd.link_domain("https://www.youtube.com/watch?v=1") == "youtube.com"
    assert cd.link_domain("https://notredd.it.example.com/") == "notredd.it.example.com"


def test_inside_a_tier_an_industry_in_the_name_or_title_is_read_first():
    def row(name, in_title):
        return {
            "name": name,
            "counts": {"tier": 1, "tier_in_title": in_title, "labels": []},
            "found": {"search": {"found_for": {"legal": "industry"}}},
        }

    rows = [row("desc_only", False), row("unknown", None), row("titled", True)]
    assert [r["name"] for r in sorted(rows, key=cd.order_key)] == ["titled", "unknown", "desc_only"]


def test_the_name_patterns_do_not_fire_inside_other_words(ccfg):
    import re

    pats = ccfg["gates"]["name_patterns"]

    def hits(name):
        return [k for k, v in pats.items() if re.search(v, name, re.I)]

    # 2026-12-24, the first audit draw: Suno is an AI music tool, and a tax community
    # is not a money-making one.
    assert hits("sunoai") == [] and hits("incometax_india") == []
    assert hits("noaiwriting") == ["against_ai"] and hits("motiondesignnoai") == ["against_ai"]
    assert hits("passive_income") == ["money_making"]


def test_the_matcher_reads_the_name_and_title_apart_from_the_description(ccfg):
    from collect.industry_ai import config as iai_config

    m = cd.Matcher(iai_config.load(), ccfg)
    desc_only = {
        "name": "autogptx",
        "title": "AutoGPT",
        "public_description": "agents for sales teams",
    }
    assert m.names_industry(desc_only, "sales_support")
    assert m.names_industry_in_title(desc_only, "sales_support") is False
    assert (
        m.names_industry_in_title({"name": "aisales", "title": "AI Sales"}, "sales_support") is True
    )
    assert m.names_industry_in_title(desc_only, None) is None


def test_a_game_campaign_names_no_marketing(ccfg):
    # 2026-12-24: r/dndwithai's D&D campaigns were filed as Marketing.
    assert "marketing" not in cd.industries_in("Using AI to run my D&D campaign", ccfg)
    assert "marketing" in cd.industries_in("AI wrote our ad campaign", ccfg)
    assert "marketing" in cd.industries_in("an email campaign drafted with AI", ccfg)


# ── the first shared-DB run's fixes (#861, 2026-12-25) ──


def test_an_old_newest_post_sets_a_community_aside(ccfg):
    # r/healthcareai: newest post 187 days old, 1.9 a week, passed `inactive`.
    limit = ccfg["gates"]["max_newest_post_days"]
    why = cd.classify("healthcareai", _ev(), _listing(newest_post_days=187.0), ccfg)[3]
    assert "no_recent_post" in why and "inactive" not in why
    assert "no_recent_post" not in cd.gate_reasons("x", _listing(newest_post_days=limit), ccfg)
    # A listing read before comm-6 carries no date: unknown, nothing set aside.
    assert "no_recent_post" not in cd.gate_reasons("x", _listing(), ccfg)
    items = [_item(i, author=f"a{i}", day=200 + i) for i in range(6)]
    lc = cd.listing_counts(items, {it.id: _res() for it in items}, ccfg, NOW)
    assert lc["newest_post_days"] == 200.0


def test_english_is_judged_only_on_posts_long_enough(ccfg):
    def share(texts):
        items = [_item(i, author=f"a{i}", day=2, text=t) for i, t in enumerate(texts)]
        return cd.listing_counts(items, {it.id: _res() for it in items}, ccfg, NOW)["english_share"]

    english = "What did you guys get when it made my first video yesterday?"
    portuguese = "Criei um robô em Python com o Claude que traz esta coisa nova"
    # Short English titles (r/aicontentautomators' listing) are unknown, never non-English.
    assert share(["Faceless video ideas?", "My first AI channel"]) is None
    # Long ones read English with the wider list: none holds two of s2's own words.
    assert share([english] * 5) == 1.0
    assert share([portuguese] * 5) == 0.0
    # Under gates.min_posts judged posts the share is unknown (#864 review, 2): one long
    # German post among 24 short English titles no longer reads "mostly not English".
    german = "Kaufen Sie jetzt diese Werkzeuge heute billig online hier"
    assert ccfg["gates"]["min_posts"] == 5
    assert share(["My first AI channel"] * 24 + [german]) is None
    # A Chinese or Japanese character is a word (#864 review, 3): no spaces between words,
    # so a sentence was one word and never judged.
    assert share(["我今天用人工智能写了一份报告"] * 5) == 0.0
    assert share(["今日はAIで報告書を書きました"] * 5) == 0.0


def test_a_failed_later_page_keeps_the_first_page_as_a_listing(tmp_path, reddit_env):
    """#864 review, 1: a second page that fails is a note; the first page is graded."""
    import httpx

    from collect.adapters import reddit
    from collect.limiter import HostLimiter
    from collect.rawstore import RawStore

    first = {
        "success": True,
        "data": {
            "posts": [
                {
                    "data": {
                        "name": f"t3_{i}",
                        "title": "t",
                        "created_utc": NOW.timestamp() - i * 3600,
                    }
                }
                for i in range(3)
            ],
            "cursor": "c1",
        },
    }

    def read(answers, search=False):
        calls = []

        def answer(request):
            calls.append(request)
            got = answers[min(len(calls), len(answers)) - 1]
            if isinstance(got, Exception):
                raise got
            status, body = got
            if isinstance(body, bytes):
                return httpx.Response(status, content=body)
            return httpx.Response(status, json=body)

        h = reddit.RedditHarvester(
            client=httpx.Client(transport=httpx.MockTransport(answer)),
            store=RawStore(tmp_path / "raw_store"),
            limiter=HostLimiter(min_interval=0.0, clock=lambda: 0.0, sleeper=lambda _s: None),
            clock=lambda: NOW,
            sleeper=lambda _s: None,
        )
        if search:
            return h.search("ai in legal", pages=2)
        return h.list_subreddit("busy", pages=2, more_while_span_under_days=1)

    for status in (404, 429, 500):
        run = read([(200, first), (status, {"message": "no"})])
        assert len(run.posts) == 3
        detail, failure, provider = cd.listing_outcome(run)
        assert failure is None and provider is False, status
        assert "a later page was not read" in detail
    # A failing FIRST page holds no posts: still a failed listing.
    run = read([(404, {"message": "no"})])
    detail, failure, provider = cd.listing_outcome(run)
    assert not run.posts and failure

    # #869: a later page that RAISES (no answer with a status) keeps the first page too.
    from collect.industry_ai import harvest as hv

    raised = (
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("dropped"),
        (200, b"<html>not json</html>"),
    )
    kinds = ("ReadTimeout", "ConnectError", "JSONDecodeError")
    for second, kind in zip(raised, kinds, strict=True):
        run = read([(200, first), second])
        assert len(run.posts) == 3 and run.pages_fetched == 2, second
        assert not run.exhausted, second  # cut short, never read as finished
        detail, failure, provider = cd.listing_outcome(run)
        assert failure is None and "a later page was not read" in detail, second
        # Other callers (coding lane, sweep) read the same run: its posts are kept,
        # the read is still an error naming what failed (#870 review, 3), and the
        # provider is counted as failing (it gave no answer).
        assert hv.failure_of(run) == f"1 request(s) failed ({kind})"
        assert hv.provider_failed(run), second
        # `search` pages the same way (#870 review, 2).
        run = read([(200, first), second], search=True)
        assert len(run.posts) == 3 and not run.exhausted, second
        assert hv.failure_of(run) == f"1 request(s) failed ({kind})"
    # A FIRST page that raises still raises: there is nothing to keep.
    for second in raised:
        for search in (False, True):
            with pytest.raises((httpx.TransportError, ValueError)):
                read([second], search=search)


def test_a_fit_share_under_the_bar_is_weak(ccfg):
    assert ccfg["grades"]["a_min_fit_share"] == 0.35
    # r/aicontentautomators: 8 of its 25 AI posts name media, 0.32.
    assert "weak_industry_fit" in cd.a_short(_ev(top=8, extra_ai=17, ai_people=9), ccfg)
    assert "weak_industry_fit" not in cd.a_short(_ev(top=9, extra_ai=13, ai_people=9), ccfg)


def test_a_file_only_industry_must_be_one_no_keyword_searches(tmp_path):
    raw = _raw()
    assert raw["file_only_industries"] == ["personal"]
    raw["file_only_industries"] = ["legal"]
    with pytest.raises(cd.CommunityConfigError, match="file_only_industries"):
        cd.load(_write(tmp_path, raw))


def test_a_person_may_file_a_community_under_personal(ccfg):
    # Parvathi, 2026-12-25: people using AI on themselves (r/therapygpt) come under
    # Personal & everyday life only.
    from judge.industry_ai import discovery_view as dv

    conn = _DecideConn("to_review", industry="healthcare")
    got = dv.decide_community(conn, name="therapygpt", action="verify", by="a", industry="personal")
    assert got["industry"] == "personal" and conn.writes[0][1][0] == "personal"


@pytest.fixture
def reddit_env(monkeypatch):
    """CI has no .env: the host and key are set here, as tests/test_watch_answered_errors.py
    does, and the cached settings are cleared before and after."""
    from collect import config
    from collect.adapters import reddit

    monkeypatch.setenv("RAPIDAPI_HOST", "https://reddit34.p.rapidapi.com/getPopularPosts?sort=new")
    monkeypatch.setenv("RAPIDAPI_KEY", "test")
    monkeypatch.setattr(reddit, "record_rapidapi_quota", lambda **kw: None)
    config.settings.cache_clear()
    yield
    config.settings.cache_clear()


def test_a_busy_listing_reads_a_second_page_only_while_it_spans_under_a_day(tmp_path, reddit_env):
    import httpx

    from collect.adapters import reddit
    from collect.limiter import HostLimiter
    from collect.rawstore import RawStore

    def page(start_hours, cursor):
        posts = [
            {
                "data": {
                    "name": f"t3_{start_hours}_{i}",
                    "title": "t",
                    "created_utc": NOW.timestamp() - (start_hours + i) * 3600,
                }
            }
            for i in range(3)
        ]
        return {"success": True, "data": {"posts": posts, "cursor": cursor}}

    def harvester(pages):
        calls = []

        def answer(request):
            calls.append(request)
            return httpx.Response(200, json=pages[len(calls) - 1])

        h = reddit.RedditHarvester(
            client=httpx.Client(transport=httpx.MockTransport(answer)),
            store=RawStore(tmp_path / "raw_store"),
            limiter=HostLimiter(min_interval=0.0, clock=lambda: 0.0, sleeper=lambda _s: None),
            clock=lambda: NOW,
            sleeper=lambda _s: None,
        )
        return h, calls

    # The first page spans 2 hours: a second page is asked.
    h, calls = harvester([page(0, "c1"), page(3, "c2")])
    run = h.list_subreddit("busy", pages=2, more_while_span_under_days=1)
    assert len(calls) == 2 and len(run.posts) == 6
    assert "more_while_span_under:1d" in run.query
    # The first page already spans 2 days: no second page.
    h, calls = harvester(
        [
            {
                "success": True,
                "data": {
                    "posts": [
                        {"data": {"name": "t3_a", "title": "t", "created_utc": NOW.timestamp()}},
                        {
                            "data": {
                                "name": "t3_b",
                                "title": "t",
                                "created_utc": NOW.timestamp() - 2 * 86400,
                            }
                        },
                    ],
                    "cursor": "c1",
                },
            }
        ]
    )
    run = h.list_subreddit("calm", pages=2, more_while_span_under_days=1)
    assert len(calls) == 1 and run.truncated_by == "result-ceiling"
