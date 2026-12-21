"""The Reddit community branch's code checks (collect/industry_ai/community_discovery.py,
scripts/community_branch.py), comm-3: the contract's refusals, the keyword plan, the
free checks on a community's own fields, the reading order, the retried search, and
each bar of the listing check. No network, no DB."""

from __future__ import annotations

import copy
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


def test_the_shipped_contract_loads_against_the_industries():
    from collect.industry_ai import config as iai_config

    ccfg = cd.load(cfg=iai_config.load())
    assert ccfg["pipeline_version"] and ccfg["keywords"]


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r.pop("listing"),
        lambda r: r.__setitem__("extra", 1),
        lambda r: r["listing"].__setitem__("general_min_ai_share", 1.5),
        lambda r: r["industry"].__setitem__("min_posts", -1),
        lambda r: r["community_search"].__setitem__("max_requests", True),
        lambda r: r["community_search"].__setitem__("per_minute", 0),
        lambda r: r.__setitem__("leave_out_watched", "yes"),
        lambda r: r["r2"].__setitem__("english_only", 1),
        lambda r: r["junk"]["name_patterns"].__setitem__("jobs", "(unclosed"),
        lambda r: r["junk"].__setitem__("name_patterns", ["job"]),
        lambda r: r["keywords"].__setitem__("personal", {"industry": ["x"], "ai_pairs": []}),
        lambda r: r["keywords"].__setitem__("legal", {"industry": [], "ai_pairs": []}),
        lambda r: r["keywords"]["legal"]["industry"].append("legal   tech"),
        lambda r: r["r2"].__setitem__("very_large_at", 10),
        lambda r: r["r2"].__setitem__("english_words", []),
        lambda r: r["labels"]["name_labels"].__setitem__("money_making", "(unclosed"),
        lambda r: r["labels"]["name_labels"].__setitem__(cd.UNDER_FLOOR, "x"),
        lambda r: r["labels"].__setitem__("name_labels", ["income"]),
    ],
)
def test_the_contract_refuses_a_wrong_value(tmp_path, change):
    raw = _raw()
    change(raw)
    with pytest.raises(cd.CommunityConfigError):
        cd.load(_write(tmp_path, raw))


def test_a_keyword_under_two_industries_is_one_search_for_both():
    ccfg = {
        "keywords": {
            "legal": {"industry": ["legal tech", "Compliance"], "ai_pairs": ["legal ai"]},
            "finance": {"industry": ["compliance"], "ai_pairs": []},
        }
    }
    plan = {p["keyword"].lower(): p["industries"] for p in cd.plan(ccfg)}
    assert plan["compliance"] == {"legal": "industry", "finance": "industry"}
    assert plan["legal ai"] == {"legal": "ai_pair"}
    assert len(plan) == 3


# ── the free checks and the reading order ──


def _cfg():
    legal = SimpleNamespace(
        terms=SimpleNamespace(domain_terms=("law firm", "contract review"), queries={}),
        groups={},
    )
    return SimpleNamespace(ai_terms=("ai", "llm", "machine learning"), domains={"legal": legal})


def _m():
    return cd.Matcher(_cfg(), {"keywords": {"legal": {"industry": ["legal tech"], "ai_pairs": []}}})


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


def test_an_industry_word_matches_whole_words_only():
    m = _m()
    assert m.names_industry(_c(title="Legal tech news"), "legal")
    assert m.names_industry(_c(desc="for any law firm"), "legal")
    assert not m.names_industry(_c(desc="paralegal techniques"), "legal")


def test_an_own_keyword_run_together_in_the_name_names_the_industry():
    m = _m()
    assert m.names_industry(_c(name="legaltechnews"), "legal")
    # Only in the name, and only its own keywords: not a broad term, not the text.
    assert not m.names_industry(_c(name="lawfirmlife"), "legal")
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
    ],
)
def test_each_free_check_sets_a_community_aside(ccfg, fields, reason):
    why, _ = cd.r2_check({**_c(), **fields}, ccfg, in_keyword_config=False)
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
    why, _ = cd.r2_check(_c(title=title, desc=desc, lang=lang), ccfg, in_keyword_config=False)
    assert ("not_english" not in why) is english


def test_a_very_large_community_and_the_name_labels_are_labels_not_reasons(ccfg):
    why, labels = cd.r2_check(
        _c(name="AIToolsForMoney", subscribers=5 * 10**6), ccfg, in_keyword_config=False
    )
    assert why == []
    assert {cd.VERY_LARGE, "money_making", "tool_roundup"} <= set(labels)
    # Name only: the description is not read for them.
    _, labels = cd.r2_check(_c(desc="AI tools to make money"), ccfg, in_keyword_config=False)
    assert not {"money_making", "tool_roundup"} & set(labels)


def test_a_restricted_or_unknown_community_is_not_set_aside(ccfg):
    for f in ({"subreddit_type": "restricted"}, {"lang": None}, {"over18": None}):
        assert cd.r2_check({**_c(), **f}, ccfg, in_keyword_config=False)[0] == []


def test_the_floor_and_the_keyword_config_are_labels_not_reasons(ccfg):
    why, labels = cd.r2_check({**_c(), "subscribers": 10}, ccfg, in_keyword_config=True)
    assert why == [] and set(labels) == {cd.UNDER_FLOOR, cd.IN_KEYWORD_CONFIG}
    assert cd.r2_check({**_c(), "subscribers": None}, ccfg, in_keyword_config=False)[1] == []


@pytest.mark.parametrize(
    "c, found_for, tier",
    [
        (_c(title="Legal tech and AI"), {"legal": "industry"}, (1, "legal")),
        (_c(title="Legal tech chat"), {"legal": "industry"}, (2, "legal")),
        (_c(title="AI tools"), {"legal": "industry"}, (3, None)),
        # Found by an industry word but naming none of the industry: not tier 2.
        (_c(name="pcmasterrace", title="Gaming rigs"), {"legal": "industry"}, (4, None)),
        (_c(name="legaltechnews", title="News"), {"legal": "industry"}, (2, "legal")),
        (_c(name="misc", title="anything"), {"legal": "ai_pair"}, (4, None)),
    ],
)
def test_the_reading_tiers(c, found_for, tier):
    assert cd.reading_tier(c, found_for, _m()) == tier


def test_an_ai_pair_alone_needs_the_industrys_own_keyword_for_tier_one():
    m = _m()
    # "contract review" is a broad legal term, not one of its search keywords.
    broad = _c(name="aitools", title="AI for contract review")
    assert cd.reading_tier(broad, {"legal": "ai_pair"}, m) == (3, None)
    assert cd.reading_tier(broad, {"legal": "industry"}, m) == (1, "legal")
    own = _c(name="aitools", title="AI in legal tech")
    assert cd.reading_tier(own, {"legal": "ai_pair"}, m) == (1, "legal")


def test_the_reading_order():
    def row(name, tier, subs, labels=(), inds=1):
        return {
            "name": name,
            "found": {"search": {"found_for": {f"i{i}": "ai_pair" for i in range(inds)}}},
            "counts": {"tier": tier, "meta": {"subscribers": subs}, "labels": list(labels)},
        }

    rows = [
        row("small", 1, 50, labels=[cd.UNDER_FLOOR]),
        row("big", 1, 9000),
        row("many_industries", 1, 10**5, inds=9),
        row("mid", 1, 2000),
        row("huge", 1, 4 * 10**7, labels=[cd.VERY_LARGE]),
        row("t2", 2, 10**6),
    ]
    # Fewer finding industries first (many = a general community), then more members;
    # under the floor after those, very large last in its tier.
    order = [r["name"] for r in sorted(rows, key=cd.order_key)]
    assert order == ["big", "mid", "many_industries", "small", "huge", "t2"]


def test_a_community_wrapped_in_data_is_read():
    # Reddit wraps each community as {"kind": "t5", "data": {...}} (2026-12-21).
    f = cd.community_fields({"kind": "t5", "data": {"display_name": "Accounting"}})
    assert f["name"] == "Accounting"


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
    f = cd.community_fields(raw)
    assert f["name"] == "LegalTech" and f["subscribers"] == 12000
    assert len(f["title"]) == 200 and "description" not in f
    assert cd.community_fields({**raw, "subscribers": None})["subscribers"] is None


# ── the search's retries and pacing ──


class _Runner:
    def __init__(self, answers):
        self.answers = list(answers)
        self.asked = []

    def search_communities(self, kw, cursor):
        self.asked.append((kw, cursor))
        return self.answers.pop(0)


def _search_cfg(retries=2):
    return {
        "community_search": {
            "pages_per_keyword": 1,
            "max_requests": 10,
            "per_minute": 6000,
            "retries": retries,
            "retry_wait_seconds": 120,
            "stop_after_failed_in_a_row": 3,
        }
    }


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


# ── the listing check ──


def _item(n, author="a1", day=1, **kw):
    return SimpleNamespace(
        id=f"reddit:{n}",
        text="",
        url=f"https://www.reddit.com/r/legaltech/comments/{n}/x/",
        author_id=author,
        created_at=NOW - timedelta(days=day),
        removed_by=kw.get("removed_by", ""),
        flair=kw.get("flair"),
    )


def _res(verdict="kept", domains=("legal",), ai=True, reason=None, flags=(), ctype=None):
    return Result(
        verdict=verdict,
        reason=reason,
        domains=list(domains),
        flags=list(flags),
        ai_terms=["ai"] if ai else [],
        content_type=ctype,
    )


def test_evidence_counts_ai_posts_and_files_kept_ones_by_industry(ccfg, monkeypatch):
    # Which industries a post names is the filing rule's (checked on stored posts);
    # here a kept post names its `domains`.
    monkeypatch.setattr(cd, "industries_named", lambda r, text, cfg, ccfg: list(r.domains))
    items = [_item(1), _item(2, author="a2"), _item(3), _item(4)]
    res = {
        "reddit:1": _res(),
        "reddit:2": _res(verdict="dropped", reason="no_industry"),
        "reddit:3": _res(ai=False),
        "reddit:4": _res(verdict="dropped", reason="selling"),
    }
    ccfg = copy.deepcopy(ccfg)
    ccfg["junk"]["reasons"] = ["selling"]
    ev = cd.evidence_of(items, res, ccfg, None)
    assert [r[0] for r in ev["ai"]] == ["reddit:1", "reddit:2"]  # junk is not AI
    assert [r[0] for r in ev["industries"]["legal"]] == ["reddit:1"]
    assert ev["ai"][0][1] != "a1"  # an author is a hash, never the id


def test_evidence_adds_up_without_counting_a_post_twice():
    a = {"ai": [["p1", "h1", "2026-12-10"]], "industries": {"legal": [["p1", "h1", "2026-12-10"]]}}
    b = {
        "ai": [["p1", "h1", "2026-12-10"], ["p2", "h2", "2026-12-12"]],
        "industries": {"legal": [["p2", "h2", "2026-12-12"]]},
    }
    m = cd.merge_found(cd.merge_found(None, a, 10), b, 10)
    assert [r[0] for r in m["ai"]] == ["p2", "p1"]  # newest first, p1 once
    assert len(m["industries"]["legal"]) == 2
    assert len(cd.merge_found(None, b, 1)["ai"]) == 1  # the cap keeps the newest


def _found(n_posts, authors, days, industry="legal", extra_ai=0):
    rows = [[f"p{i}", f"h{i % authors}", f"2026-12-{10 + i % days:02d}"] for i in range(n_posts)]
    ai = rows + [[f"x{i}", "hx", "2026-12-01"] for i in range(extra_ai)]
    return {"ai": ai, "industries": {industry: rows} if rows else {}}


def test_the_industry_bars(ccfg):
    ok = cd.evidence_counts(_found(5, 3, 3))
    assert cd.industry_short(ok, ccfg) == []
    assert "few_industry_authors" in cd.industry_short(cd.evidence_counts(_found(5, 1, 3)), ccfg)
    assert "few_industry_days" in cd.industry_short(cd.evidence_counts(_found(5, 3, 1)), ccfg)
    weak = cd.evidence_counts(_found(3, 3, 3, extra_ai=200))
    assert "weak_industry_fit" in cd.industry_short(weak, ccfg)


def _listing(**kw):
    base = {
        "posts": 25,
        "span_days": 5.0,
        "posts_per_week": 35.0,
        "ai_posts": 5,
        "ai_share": 0.2,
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


def test_an_industry_community_goes_to_review_under_its_industry(ccfg):
    ev = cd.evidence_counts(_found(5, 3, 3))
    assert cd.classify("legaltech", ev, _listing(), ccfg)[:3] == ("to_review", "industry", "legal")


def test_a_general_ai_community_needs_ai_in_its_own_listing(ccfg):
    ev = cd.evidence_counts(
        {"ai": [[f"p{i}", f"h{i}", "2026-12-10"] for i in range(20)], "industries": {}}
    )
    assert cd.classify("aitools", ev, _listing(ai_share=0.6), ccfg)[:2] == (
        "to_review",
        "general_ai",
    )
    status, _, _, why, _ = cd.classify("askanything", ev, _listing(ai_share=0.05), ccfg)
    assert status == "set_aside" and why


def test_ai_in_the_description_alone_goes_to_review_with_a_label(ccfg):
    ev = cd.evidence_counts({})
    quiet = _listing(ai_posts=1, ai_share=0.04)
    # Never the industry list on its description alone (r/moroccopreneur, 12% AI).
    s, lst, ind, why, labels = cd.classify(
        "legaltech", ev, quiet, ccfg, ai_in_description=True, tier_industry="legal"
    )
    assert (s, lst, ind, why) == ("to_review", "general_ai", None, [])
    assert cd.AI_IN_DESCRIPTION_ONLY in labels
    s, lst, *_ = cd.classify("aistuff", ev, quiet, ccfg, ai_in_description=True)
    assert (s, lst) == ("to_review", "general_ai")
    # ...never with no AI post in its listing (r/marketinghelp, 2026-12-21)...
    none = _listing(ai_posts=0, ai_share=0.0)
    assert cd.classify("aistuff", ev, none, ccfg, ai_in_description=True)[0] == "set_aside"
    # ...and never past a junk or activity check.
    s, *_ = cd.classify("aistuff", ev, _listing(posts=2), ccfg, ai_in_description=True)
    assert s == "set_aside"


def test_a_tier_one_community_mostly_about_ai_takes_its_industry_from_its_description(ccfg):
    ev = cd.evidence_counts({})  # no post names the industry well enough
    share = ccfg["listing"]["industry_from_description_min_ai_share"]
    s, lst, ind, _, labels = cd.classify(
        "aifilmmaking", ev, _listing(ai_posts=17, ai_share=share), ccfg, tier_industry="film"
    )
    assert (s, lst, ind) == ("to_review", "industry", "film")
    assert cd.INDUSTRY_FROM_DESCRIPTION in labels
    # Below the share, or not tier 1: not the industry list.
    low = _listing(ai_posts=3, ai_share=share - 0.1)
    assert cd.classify("x", ev, low, ccfg, tier_industry="film")[1] != "industry"
    assert cd.classify("x", ev, _listing(ai_share=0.9), ccfg)[1] != "industry"


@pytest.mark.parametrize(
    "name, listing, reason",
    [
        ("legaltechjobs", {}, "name_jobs"),
        ("legaltech", {"junk_posts": 10, "junk_share": 0.4}, "junk_share"),
        ("legaltech", {"removed_posts": 10, "removed_share": 0.4}, "removed_share"),
        ("legaltech", {"one_voice_share": 0.9}, "one_voice"),
        ("legaltech", {"product_posts": 5, "product_share": 0.8}, "product_showcase"),
        ("legaltech", {"posts": 2}, "too_quiet"),
        ("legaltech", {"posts_per_week": 1.0}, "inactive"),
    ],
)
def test_each_listing_check_sets_a_community_aside(ccfg, name, listing, reason):
    ev = cd.evidence_counts(_found(5, 3, 3))
    status, on_list, _, why, _ = cd.classify(name, ev, _listing(**listing), ccfg)
    assert (status, on_list) == ("set_aside", None) and reason in why


def test_listing_counts_activity_and_shares(ccfg):
    items = [_item(i, author=f"a{i % 5}", day=i % 7) for i in range(14)]
    items[0].removed_by = "moderator"
    res = {it.id: _res(ai=i < 7) for i, it in enumerate(items)}
    lc = cd.listing_counts(items, res, ccfg)
    assert lc["posts"] == 14 and lc["ai_posts"] == 7 and lc["removed_posts"] == 1
    assert lc["span_days"] == 6.0 and lc["posts_per_week"] == pytest.approx(16.3)


def test_the_run_caps_stay_under_the_days_requests(ccfg):
    assert cb.caps(ccfg, 0)["reddit_search"] == ccfg["community_search"]["max_requests"]
    late = cb.caps(ccfg, int(ccfg["reddit_daily_requests"]) - 10)
    assert late["reddit_search"] + late["reddit_listing"] <= 10
    assert cb.caps(ccfg, 10**6) == {"reddit_search": 0, "reddit_listing": 0, "left": 0}
