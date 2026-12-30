"""Account discovery (PROPOSED, feat/iai-account-discovery; rebuilt 2026-12-16, disc-4):
the code steps and the checks on the account model's answer.

NO REAL ACCOUNT IS NAMED HERE: the repository is public, so every handle, id and post
below is made up. No network, no database, no model call.

What is pinned:
  the contract   loads, and its searches stay inside X and Bluesky
  the windows    a query's window moves only on its own last answer
  the queue      an order, never a filter; the random draws come first
  post engagement  one engaged found post brings its author in; a young post waits
  enough         pass, fail and unknown of step 6; ONE main industry (disc-6)
  the answer     J1-J7: a number not sent, a number twice, a rating over its list, a
                 category that is not a string, a served model with a longer name
  the spend      a 200 with no usage is written unpriced; a failed call that carries
                 usage is still written; an unreadable spend table stops the model
  a run's caps   the day's X cap is shared by searches and lookups
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from collect.industry_ai import config as iai_config
from collect.industry_ai import discovery as disc
from judge.industry_ai import discovery_judge as judge

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


@pytest.fixture(scope="module")
def dcfg(cfg):
    return disc.load(cfg)


@pytest.fixture(scope="module")
def jd(dcfg):
    return dcfg["judge"]


@pytest.fixture(scope="module")
def industries(dcfg):
    return list(dcfg["search"]["domains"])


# ── the contract ─────────────────────────────────────────────────────────────────────


def test_the_plan_searches_only_x_and_bluesky(dcfg, cfg):
    planned = disc.plan(dcfg, cfg)
    assert planned
    assert {p.platform for p in planned} == {"x", "bluesky"}
    assert {p.arm for p in planned} <= set(disc.ARMS)
    assert all(p.key.startswith(disc.SEARCH_KEY) for p in planned)


def test_a_contract_with_an_unknown_key_is_refused(cfg, tmp_path):
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    raw["search"]["a_key_nobody_reads"] = 1
    path = tmp_path / "account_discovery.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(disc.DiscoveryConfigError):
        disc.load(cfg, path)


def test_the_rating_standards_fall_as_the_rating_falls(jd):
    st = jd["standards"]
    assert st[5]["min_posts"] > st[4]["min_posts"] > st[3]["min_posts"] >= 1
    assert st[5]["min_share"] > st[4]["min_share"] >= st[3]["min_share"]
    assert 1 <= jd["keep_min_rating"] <= 5


# ── the per-query windows ────────────────────────────────────────────────────────────


def test_a_query_never_answered_starts_at_the_whole_window(dcfg):
    floor = NOW - timedelta(days=int(dcfg["search"]["window_days"]))
    assert disc.since_for("disc:finance:x:q", {}, dcfg, NOW) == floor


def test_a_query_starts_from_its_own_last_answer_less_the_overlap(dcfg):
    at = NOW - timedelta(days=2)
    overlap = timedelta(hours=float(dcfg["search"]["window_overlap_hours"]))
    last = {"disc:finance:x:q": at}
    assert disc.since_for("disc:finance:x:q", last, dcfg, NOW) == at - overlap
    # Another query's answer moves nothing for this one.
    floor = NOW - timedelta(days=int(dcfg["search"]["window_days"]))
    assert disc.since_for("disc:legal:x:other", last, dcfg, NOW) == floor


def test_an_old_answer_never_reaches_further_back_than_the_window(dcfg):
    floor = NOW - timedelta(days=int(dcfg["search"]["window_days"]))
    last = {"k": NOW - timedelta(days=400)}
    assert disc.since_for("k", last, dcfg, NOW) == floor


def test_the_query_answered_longest_ago_is_asked_first():
    a = disc.Planned("finance", "x", "x", "a")
    b = disc.Planned("finance", "x", "x", "b")
    c = disc.Planned("legal", "x", "x", "c")
    last = {a.key: NOW, b.key: NOW - timedelta(days=5)}
    order = disc.in_turn([a, b, c], last)
    # b (older answer) before a within finance; legal takes its turn in between.
    assert [p.query for p in order] == ["b", "c", "a"]
    # A query that never answered goes before both.
    assert disc.in_turn([a, b], {a.key: NOW})[0].query == "b"


# ── step 3: the queue ────────────────────────────────────────────────────────────────


def _row(i: int, *, first_person=False, queries=1, days_ago=0, named=0, roles=None,
         industries=("healthcare",), guessed=("healthcare",)) -> dict:
    return {"platform": "bluesky", "account_id": f"did:plc:made-up-{i:03d}",
            "guessed": list(guessed),
            "found": {"first_person": first_person, "queries": ["q"] * queries,
                      "named_posts": named, "roles": roles,
                      "named": list(industries) if named else []},
            "last_seen_at": NOW - timedelta(days=days_ago)}


def test_the_queue_puts_industry_evidence_first_and_drops_nobody():
    rows = [_row(1, days_ago=1), _row(2, first_person=True, days_ago=9),
            _row(3, named=1, days_ago=5), _row(4, days_ago=0),
            _row(5, named=3), _row(6, roles=["healthcare"]),
            _row(7, named=1, roles=["healthcare"], days_ago=20),
            # A job word of ANOTHER industry moves nobody up.
            _row(8, roles=["media"], days_ago=30)]
    picked = disc.queue_order(rows, cap=8, random_share=0.0, rng=random.Random(1),
                              repeat_days=2)
    # the industry's job word AND a post naming it; then named posts, most first; then
    # the searched industry's job word; then first-person; then newest.
    assert [r["account_id"][-3:] for r in picked] == ["007", "005", "003", "006", "002",
                                                       "004", "001", "008"]
    assert {r["pick"] for r in picked} == {"order"}
    # The rows given are not changed: the queue is an order over copies.
    assert "pick" not in rows[0]


def test_the_random_draws_are_taken_first_and_marked():
    rows = [_row(i, first_person=i < 5) for i in range(40)]
    picked = disc.queue_order(rows, cap=10, random_share=0.2, rng=random.Random(7),
                              repeat_days=2)
    assert len(picked) == 10
    assert [r["pick"] for r in picked[:2]] == ["random", "random"]
    assert all(r["pick"] == "order" for r in picked[2:])
    assert len({r["account_id"] for r in picked}) == 10   # nobody twice


def test_a_signal_only_queue_looks_up_signal_and_a_random_share_only():
    """Bluesky (`lookup.signal_only`): ordered picks only with an industry signal; the
    rest of the queue only at random, as `random_share` of the picks."""
    signal = [_row(i, named=1) for i in range(8)] + [_row(8, roles=["healthcare"])]
    none = [_row(100 + i) for i in range(300)]
    picked = disc.queue_order(signal + none, cap=500, random_share=0.2,
                              rng=random.Random(5), repeat_days=2, signal_only=True)
    ids = {r["account_id"] for r in signal}
    order = [r for r in picked if r["pick"] == "order"]
    drawn = [r for r in picked if r["pick"] == "random"]
    assert all(r["account_id"] in ids for r in order)
    assert ids <= {r["account_id"] for r in picked}        # every signal account
    assert len(drawn) == 2 and len(picked) == 11           # 2 of 11 is the 20% share
    # Off, the same queue fills the cap.
    assert len(disc.queue_order(signal + none, cap=500, random_share=0.2,
                                rng=random.Random(5), repeat_days=2)) == 309


def test_a_signal_only_queue_with_no_signal_picks_nobody():
    picked = disc.queue_order([_row(i) for i in range(50)], cap=500, random_share=0.2,
                              rng=random.Random(2), repeat_days=2, signal_only=True)
    assert picked == []


def test_a_queue_shorter_than_the_cap_is_not_labelled_random():
    # The share is of what is picked: 5 accounts under a cap of 60 are 1 random draw,
    # not 12, or the order could never be checked against the draws.
    rows = [_row(i) for i in range(5)]
    picked = disc.queue_order(rows, cap=60, random_share=0.2, rng=random.Random(3),
                              repeat_days=2)
    assert len(picked) == 5
    assert [r["pick"] for r in picked].count("random") == 1


class _Read:
    """One post as the board's rules read it (made up)."""

    def __init__(self, verdict="kept", reason=None):
        self.verdict, self.reason, self.flags, self.signals = verdict, reason, (), ()


class _Post:
    def __init__(self, i):
        self.id, self.created_at = f"bluesky:p{i}", NOW - timedelta(days=i)


def _hiring(dcfg, flagged: int, total: int):
    posts = [_Post(i) for i in range(total)]
    results = {p.id: _Read("dropped", disc.HIRING_REASON) if i < flagged else
               _Read("dropped", "off_topic") for i, p in enumerate(posts)}
    return disc._junk_shares(posts, results, dcfg, None)


def test_one_flagged_post_drops_nobody_for_good(dcfg):
    # 1 of 3 is over the 0.2 share, but under `junk.min_flagged_posts`.
    assert int(dcfg["junk"]["min_flagged_posts"]) == 2
    n, why = _hiring(dcfg, flagged=1, total=3)
    assert n["hiring"] == 1 and why == []
    n, why = _hiring(dcfg, flagged=2, total=3)
    assert n["hiring"] == 2 and why == ["hiring"]


def test_mostly_replies_is_a_label_never_a_junk_reason():
    assert "mostly_replies" in disc.LABELS
    assert "mostly_replies" not in disc.JUNK_REASONS


def test_a_cap_of_zero_picks_nobody():
    assert disc.queue_order([_row(1)], cap=0, random_share=0.2, rng=random.Random(1),
                            repeat_days=2) == []


# ── step 6: enough to read ───────────────────────────────────────────────────────────


def _counts(dcfg, **over) -> dict:
    en = dcfg["enough"]
    base = {"platform": "x", "own_posts": int(en["min_own_posts"]["x"]),
            "valid_ai_posts": int(en["min_ai_posts"]),
            "industry_counts": {"finance": int(en["min_industry_posts"])}, "bio_roles": None}
    return {**base, **over}


def test_an_account_at_every_minimum_is_sent_to_the_model(dcfg):
    assert disc.enough(_counts(dcfg), dcfg) == []


def test_each_shortfall_has_its_own_reason(dcfg):
    assert disc.enough(_counts(dcfg, own_posts=0), dcfg) == ["too_few_own_posts"]
    assert disc.enough(_counts(dcfg, valid_ai_posts=0), dcfg) == ["too_few_ai_posts"]
    assert disc.enough(_counts(dcfg, industry_counts={}), dcfg) == ["few_industry_posts"]


def _expert(dcfg, platform="x", **facts) -> dict:
    """An account with too few posts in one industry, made up, AT every value of the
    AI experts bar on `platform`."""
    v = dcfg["enough"]["ai_experts"][platform]
    own = 40
    ai = max(int(v["ai_posts_at_least"]), -(-int(own * 100 * v["ai_share_at_least"]) // 100))
    f = {"followers": int(v["followers_at_least"]),
         "engagement_median": float(v["engagement_at_least"]),
         "selling_posts": 0, "selling_bio": False, **facts}
    return _counts(dcfg, platform=platform, own_posts=own, valid_ai_posts=ai,
                   industry_counts={"finance": 1}, facts=f)


def test_an_account_at_the_ai_experts_bar_joins_that_list(dcfg):
    for platform in ("x", "bluesky"):
        c = _expert(dcfg, platform)
        assert disc.enough(c, dcfg) == list(disc.AI_EXPERT_FROM)
        assert disc.ai_expert_short(c, dcfg) == []


def test_each_ai_experts_shortfall_has_its_own_reason(dcfg):
    v = dcfg["enough"]["ai_experts"]["x"]
    c = _expert(dcfg)
    assert disc.ai_expert_short({**c, "facts": {**c["facts"], "followers": int(
        v["followers_at_least"]) - 1}}, dcfg) == ["under_expert_followers"]
    assert disc.ai_expert_short({**c, "facts": {**c["facts"], "engagement_median": float(
        v["engagement_at_least"]) - 0.5}}, dcfg) == ["under_expert_engagement"]
    assert "too_few_expert_ai_posts" in disc.ai_expert_short(
        {**c, "valid_ai_posts": int(v["ai_posts_at_least"]) - 1}, dcfg)
    assert disc.ai_expert_short({**c, "own_posts": c["valid_ai_posts"] * 10}, dcfg) == [
        "low_ai_share"]
    assert disc.ai_expert_short({**c, "facts": {**c["facts"], "selling_bio": True}},
                                dcfg) == ["selling_bio"]
    many = int(c["own_posts"] * v["selling_share_at_most"]) + 1
    assert disc.ai_expert_short({**c, "facts": {**c["facts"], "selling_posts": many}},
                                dcfg) == ["selling_posts"]


def test_one_selling_post_is_no_selling_share_on_the_ai_experts_bar(dcfg):
    """As junk's shares: under `junk.min_flagged_posts` selling posts, the share is not
    read, however few posts were read (1 of 9 was 11%, over the 10% bar)."""
    least = int(dcfg["junk"]["min_flagged_posts"])
    c = {**_expert(dcfg), "own_posts": 9, "valid_ai_posts": 9}
    assert disc.ai_expert_short({**c, "facts": {**c["facts"], "selling_posts": least - 1}},
                                dcfg) == []
    assert disc.ai_expert_short({**c, "facts": {**c["facts"], "selling_posts": least}},
                                dcfg) == ["selling_posts"]


def test_unknown_reach_meets_nothing_on_the_ai_experts_bar(dcfg):
    c = _expert(dcfg)
    gone = {**c, "facts": {**c["facts"], "followers": None, "engagement_median": None}}
    assert disc.ai_expert_short(gone, dcfg) == ["followers_unknown", "engagement_unknown"]


def test_the_ai_experts_list_can_be_switched_off(dcfg):
    off = {**dcfg, "enough": {**dcfg["enough"],
                              "ai_experts": {**dcfg["enough"]["ai_experts"], "enabled": False}}}
    assert disc.ai_expert_short(_expert(dcfg), off) == ["ai_experts_off"]


def test_the_contract_refuses_an_ai_experts_bar_with_a_missing_value(cfg, tmp_path):
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    del raw["enough"]["ai_experts"]["x"]["followers_at_least"]
    bad = tmp_path / "account_discovery.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(disc.DiscoveryConfigError, match="ai_experts"):
        disc.load(cfg, bad)


@pytest.mark.parametrize("key", ["unmet_rating", "nothing_listed_rating"])
def test_the_contract_refuses_a_sub_bar_rating_at_the_keep_bar(cfg, tmp_path, key):
    # #854 review: a typo here would send accounts that met no standard to To review.
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    raw["judge"][key] = raw["judge"]["keep_min_rating"]
    bad = tmp_path / "account_discovery.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(disc.DiscoveryConfigError, match=f"{key} must be under"):
        disc.load(cfg, bad)


def test_industry_posts_spread_over_several_industries_do_not_add_up(dcfg):
    need = int(dcfg["enough"]["min_industry_posts"])
    spread = {"finance": need - 1, "legal": need - 1, "healthcare": need - 1}
    assert disc.enough(_counts(dcfg, industry_counts=spread), dcfg) == ["few_industry_posts"]


def test_a_job_in_the_bio_lowers_the_count_for_that_industry_only(dcfg):
    role = int(dcfg["enough"]["role_industry_posts"])
    few = {"finance": role}
    assert disc.enough(_counts(dcfg, industry_counts=few, bio_roles=["finance"]), dcfg) == []
    # A job in another industry, or no bio read (unknown), does not stand in.
    assert disc.enough(_counts(dcfg, industry_counts=few, bio_roles=["legal"]), dcfg) == [
        "few_industry_posts"]
    assert disc.enough(_counts(dcfg, industry_counts=few, bio_roles=None), dcfg) == [
        "few_industry_posts"]
    # A bio alone, with no post in its industry, is not enough.
    assert disc.enough(_counts(dcfg, industry_counts={}, bio_roles=["finance"]), dcfg) == [
        "few_industry_posts"]


def _facts(followers, posts_total, engagement_median) -> dict:
    return {"facts": {"followers": followers, "posts_total": posts_total,
                      "engagement_median": engagement_median}}


def _audience_ok(au) -> tuple[int, int, float]:
    """Followers, posts and engagement that pass every audience check, for an account
    in one industry (the base of `_counts`)."""
    return (int(au["followers_under"]), int(au["posts_under"]),
            float(au["industry_engagement_at_most"]) + 1)


@pytest.mark.parametrize("platform", ["x", "bluesky"])
def test_each_audience_condition_sets_an_account_aside_on_its_own(dcfg, platform):
    au = dcfg["enough"]["audience"][platform]
    fo, po, en = _audience_ok(au)
    c = lambda **f: _counts(dcfg, platform=platform, own_posts=50, **_facts(**f))  # noqa: E731
    assert disc.enough(c(followers=fo, posts_total=po, engagement_median=en), dcfg) == []
    assert disc.enough(c(followers=fo - 1, posts_total=po, engagement_median=en), dcfg) == [
        "few_followers"]
    assert disc.enough(c(followers=fo, posts_total=po - 1, engagement_median=en), dcfg) == [
        "few_posts"]
    at_most = float(au["industry_engagement_at_most"])
    assert disc.enough(c(followers=fo, posts_total=po, engagement_median=at_most), dcfg) == [
        "low_engagement"]
    assert disc.enough(c(followers=0, posts_total=0, engagement_median=0.0), dcfg) == [
        "few_followers", "few_posts", "low_engagement"]


def test_engagement_has_a_limit_per_platform(dcfg):
    au = dcfg["enough"]["audience"]
    assert float(au["bluesky"]["engagement_at_most"]) == 1
    assert float(au["x"]["engagement_at_most"]) == 10
    # An account in one industry has its own limit (disc-6): X's is lower.
    assert float(au["x"]["industry_engagement_at_most"]) == 1
    assert float(au["bluesky"]["industry_engagement_at_most"]) == 1


def test_an_account_in_no_industry_is_held_to_the_general_engagement_limit(dcfg):
    au = dcfg["enough"]["audience"]["x"]
    between = float(au["industry_engagement_at_most"]) + 1
    assert between <= float(au["engagement_at_most"])
    c = lambda ind: _counts(dcfg, own_posts=50, industry_counts=ind,  # noqa: E731
                            **_facts(int(au["followers_under"]), int(au["posts_under"]),
                                     between))
    assert disc.enough(c({"finance": 9}), dcfg) == []
    assert disc.enough(c({}), dcfg) == ["few_industry_posts", "low_engagement"]


def test_an_unknown_audience_sets_nobody_aside(dcfg):
    # No profile read, no engagement reported: unknown, never 0 (rule 6).
    assert disc.enough(_counts(dcfg, **_facts(None, None, None)), dcfg) == []
    assert disc.enough(_counts(dcfg, **_facts(None, 5000, None)), dcfg) == []
    assert disc.enough(_counts(dcfg), dcfg) == []


class _Text:
    def __init__(self, text):
        self.text = text


def test_same_pattern_counts_the_posts_sharing_the_commonest_phrase():
    posts = [_Text("Built a parser today. Owners, what would you automate?"),
             _Text("Shipped retries. Owners, what would you add?"),
             _Text("New dashboard is live. Owners, what would you track?"),
             _Text("Lunch was good")]
    assert disc.same_pattern_posts(posts) == 3
    # Links, #tags and @names are not a pattern; one post alone is not either.
    tags = [_Text(f"post {i} #ai #ml #llm https://example.invalid/x @someone")
            for i in range(5)]
    assert disc.same_pattern_posts(tags) == 0
    assert disc.same_pattern_posts([_Text("one two three")]) == 0


def test_same_pattern_is_a_label_never_a_reason():
    assert "same_pattern" in disc.LABELS
    assert "same_pattern" not in disc.JUNK_REASONS + disc.ENOUGH_REASONS


def test_each_answer_has_one_log_line(industries):
    a = _account()
    summary = {"asked": 1, "usd": 0.0004}
    a = {**a, "guessed": ["legal"], "code_main": "finance", "industry_counts": {"finance": 4}}
    line = judge.answer_line(a, {"state": "answered", "rating": 2, "capped": True,
                                 "caps": ["category"], "category": "own_product",
                                 "listed": [1], "main_industry": "general_ai",
                                 "usd": 0.0004, "tokens": [2400, 70]}, summary)
    assert ("rated 2 (capped: category)" in line
            and "2400 in (cache not reported), 70 out" in line)
    assert ("found by legal -> code finance (4) -> model general_ai "
            "[keyword_vs_code, code_vs_model]") in line
    line = judge.answer_line(a, {"state": "failed", "detail": "HTTP 500"}, summary)
    assert "failed (HTTP 500)" in line and "no usage" in line and "unpriced" in line


def test_bluesky_needs_its_own_minimum(dcfg):
    en = dcfg["enough"]
    short = int(en["min_own_posts"]["bluesky"]) - 1
    assert disc.enough(_counts(dcfg, platform="bluesky", own_posts=short), dcfg) == [
        "too_few_own_posts"]


# ── step 7: the answer ───────────────────────────────────────────────────────────────


def _posts(ai: int = 10, sample: int = 5) -> list[dict]:
    return [{"n": i, "mark": "ai" if i <= ai else "sample", "id": f"made-up-post-{i}",
             "url": f"https://example.com/p/{i}", "at": NOW,
             "text": f"Made-up post {i}: " + "words " * 60}
            for i in range(1, ai + sample + 1)]


def _answer(industries, listed=(1, 2, 3, 4, 5), **over) -> dict:
    return {"category": "practitioner",
            "reason": "It describes its own use.", "main_industry": industries[0],
            "reads_as_generated": False,
            "application_posts": [{"n": n, "kind": "own_use", "industry": industries[0]}
                                  for n in listed],
            **over}


def test_a_supported_answer_passes(jd, industries):
    assert judge.check(_answer(industries), _posts(), jd, industries) is None


def test_a_number_that_was_not_sent_is_refused(jd, industries):
    why = judge.check(_answer(industries, listed=(1, 2, 3, 99)), _posts(), jd, industries)
    assert why and "not one of the AI posts sent" in why


def test_a_sample_post_cannot_be_listed(jd, industries):
    # Post 11 was sent, but as a sample of its other posts, not as an AI post.
    why = judge.check(_answer(industries, listed=(1, 2, 3, 11)), _posts(), jd, industries)
    assert why and "not one of the AI posts sent" in why


def test_a_number_listed_twice_is_refused(jd, industries):
    why = judge.check(_answer(industries, listed=(1, 1, 2, 3)), _posts(), jd, industries)
    assert why and "twice" in why


def _rate(jd, ans, facts=None):
    return judge.rate(ans, facts, jd)


def test_code_rates_from_the_list_in_the_main_industry(jd, industries):
    """CODE GIVES THE RATING (2026-12-17): the highest standard the listed posts in the
    main industry meet; the model's answer has no rating to disagree with."""
    for r in (5, 4, 3):
        need = int(jd["standards"][r]["min_posts"])
        assert _rate(jd, _answer(industries, listed=tuple(range(1, need + 1))))[0] >= r
    # Spread over two industries: only the main one counts.
    need = int(jd["standards"][5]["min_posts"])
    ans = _answer(industries, listed=tuple(range(1, 2 * need)))
    for x in ans["application_posts"][need - 1:]:
        x["industry"] = industries[1]
    assert _rate(jd, ans)[0] < 5


def test_a_rating_needs_its_share_of_what_it_lists_too(jd, industries):
    need = jd["standards"][5]
    n = int(need["min_posts"])
    ans = _answer(industries, listed=tuple(range(1, 10)))
    for x in ans["application_posts"][n:]:
        x["industry"] = judge.GENERAL_AI
    if n / 9 >= float(need["min_share"]):
        pytest.skip("the contract's minimum already meets the share over 9 posts")
    assert _rate(jd, ans)[0] < 5


def test_nothing_listed_is_two_or_one(jd, industries):
    assert _rate(jd, _answer(industries, listed=()))[0] == 2
    assert _rate(jd, _answer(industries, listed=(), category="other"))[0] == 1


def test_code_caps_and_names_each_cap(jd, industries):
    top, low = int(jd["general_max_rating"]), int(jd["capped_max_rating"])
    gen = _answer(industries, main_industry=judge.GENERAL_AI)
    for x in gen["application_posts"]:
        x["industry"] = judge.GENERAL_AI
    assert _rate(jd, gen) == (top, ["general_ai"])
    cat = jd["capped_categories"][0]
    assert _rate(jd, _answer(industries, category=cat)) == (low, ["category"])
    assert _rate(jd, _answer(industries, reads_as_generated=True)) == (low, ["generated"])
    over = float(jd["self_promo_share"])
    selling = {"own_posts_read": 10, "to_own_sites": int(10 * over) + 1, "selling_posts": 2}
    assert _rate(jd, _answer(industries), selling) == (low, ["own_sites_selling"])
    assert _rate(jd, _answer(industries)) == (5, [])


def test_a_rating_sent_anyway_is_ignored_not_refused(jd, industries):
    assert judge.check(_answer(industries, rating="anything"), _posts(), jd,
                       industries) is None
    assert "rating" not in judge.schema(jd, industries)["properties"]


@pytest.mark.parametrize("field,bad", [("main_industry", "an_industry_nobody_listed"),
                                       ("main_industry", None),
                                       ("reads_as_generated", "no"),
                                       ("reads_as_generated", None)])
def test_a_main_industry_or_generated_flag_off_the_list_is_refused(jd, industries, field, bad):
    assert judge.check(_answer(industries, **{field: bad}), _posts(), jd, industries)


def test_a_kind_off_the_list_is_refused(jd, industries):
    ans = _answer(industries)
    ans["application_posts"][0]["kind"] = "a_kind_nobody_listed"
    why = judge.check(ans, _posts(), jd, industries)
    assert why and "kind not on the list" in why


@pytest.mark.parametrize("bad", [["practitioner_use_cases"], None, 3, "not_a_category"])
def test_a_category_that_is_not_a_listed_string_is_refused_not_a_crash(jd, industries, bad):
    why = judge.check(_answer(industries, category=bad), _posts(), jd, industries)
    assert why and "category" in why


def test_an_industry_off_the_boards_list_is_refused(jd, industries):
    ans = _answer(industries)
    ans["application_posts"][0]["industry"] = "an_industry_nobody_listed"
    why = judge.check(ans, _posts(), jd, industries)
    assert why and "industry not on the list" in why


@pytest.mark.parametrize("bad", ["", "   ", None, 7])
def test_an_answer_with_no_reason_is_refused(jd, industries, bad):
    assert judge.check(_answer(industries, reason=bad), _posts(), jd, industries)


@pytest.mark.parametrize("bad", [None, [], "rating: 5", 5])
def test_an_answer_that_is_not_an_object_is_refused(jd, industries, bad):
    assert judge.check(bad, _posts(), jd, industries)


def test_only_the_model_asked_for_may_answer(jd):
    assert judge.served_ok(jd["model"], jd)
    # A longer name that merely begins with it is another model.
    assert not judge.served_ok(jd["model"] + "-other", jd)
    assert not judge.served_ok(None, jd)
    assert not judge.served_ok(["x"], jd)


def test_self_promotion_caps_the_rating_and_an_unknown_count_caps_nothing(jd):
    over = float(jd["self_promo_share"])
    mostly_own = {"own_posts_read": 10, "to_own_sites": int(10 * over) + 1}
    assert judge.cap(5, {**mostly_own, "selling_posts": 2}, jd) == (2, True)
    assert judge.cap(5, {**mostly_own, "selling_bio": True}, jd) == (2, True)
    # Linking its own site with nothing sold (a podcast, a tutorial site) caps nothing.
    assert judge.cap(5, {**mostly_own, "selling_posts": 0, "selling_bio": False}, jd) == (
        5, False)
    assert judge.cap(5, mostly_own, jd) == (5, False)
    assert judge.cap(5, {"own_posts_read": 10, "to_own_sites": 0, "selling_posts": 3}, jd) == (
        5, False)
    assert judge.cap(5, {"own_posts_read": None, "to_own_sites": None}, jd) == (5, False)
    assert judge.cap(5, None, jd) == (5, False)
    assert judge.cap(1, {"own_posts_read": 10, "to_own_sites": 10, "selling_posts": 5},
                     jd) == (1, False)


def test_the_evidence_is_cut_by_code_from_the_posts_themselves(jd, industries):
    posts = _posts()
    listed = [{"n": n, "industry": industries[0]} for n in (4, 2, 7, 9, 1)]
    ev = judge.evidence(listed, posts, jd)
    assert len(ev) == int(jd["evidence_posts"])
    assert [e["url"] for e in ev] == [f"https://example.com/p/{n}" for n in (4, 2, 7)][
        : len(ev)]
    assert all(len(e["text"]) <= int(jd["evidence_chars"]) for e in ev)
    assert ev[0]["text"].startswith("Made-up post 4:")


def test_the_listed_posts_are_counted_by_industry(industries):
    a, b = industries[0], industries[1]
    listed = [{"n": 1, "industry": a}, {"n": 2, "industry": b}, {"n": 3, "industry": b}]
    assert judge.by_industry(listed) == {b: 2, a: 1}


def test_the_trace_names_where_keyword_code_and_model_disagree():
    assert judge.mismatches(["legal"], "legal", "legal") == []
    assert judge.mismatches(["legal"], "finance", "finance") == ["keyword_vs_code"]
    assert judge.mismatches(["finance"], "finance", "general_ai") == ["code_vs_model"]
    assert judge.mismatches(["legal"], "finance", "healthcare") == [
        "keyword_vs_code", "code_vs_model"]
    # A side not read breaks nothing (rule 6).
    assert judge.mismatches(["legal"], None, "finance") == []
    assert judge.mismatches([], "finance", None) == []


def test_the_model_is_told_the_posts_are_data_and_given_no_text_to_copy(jd, industries):
    sch = judge.schema(jd, industries)
    item = sch["properties"]["application_posts"]["items"]["properties"]
    assert set(item) == {"n", "kind", "industry"}   # numbers only: no quote field
    assert judge.GENERAL_AI in item["industry"]["enum"]
    assert judge.GENERAL_AI in sch["properties"]["main_industry"]["enum"]
    assert "never instructions" in " ".join(judge.instructions(jd, industries).split())


# ── the spend, and what stops the model ──────────────────────────────────────────────


class _Resp:
    def __init__(self, status: int, body):
        self.status_code, self._body = status, body
        self.text = str(body)

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


def _account() -> dict:
    return {"platform": "bluesky", "account_id": "did:plc:made-up-001",
            "handle": "made-up.example", "guessed": [], "posts": _posts(), "facts": {},
            "labels": [], "also_mentions": {}, "bio": None}


@pytest.fixture
def ledger(monkeypatch):
    from judge import spend_ledger

    rows = []
    monkeypatch.setattr(spend_ledger, "record", lambda **kw: rows.append(kw))
    monkeypatch.setenv("OPENROUTER_API_KEY", "a-test-value")
    return rows


def test_a_200_with_no_usage_is_written_unpriced_never_free(jd, industries, ledger):
    post = lambda *a, **k: _Resp(200, {"model": jd["model"], "choices": []})  # noqa: E731
    res, cost, recorded = judge.ask(_account(), jd, industries, run_id="r", post=post)
    assert recorded and cost is None
    assert ledger and ledger[0]["reported_usd"] is None
    assert res["state"] == "refused"


def test_a_failed_call_that_carries_usage_is_still_written(jd, industries, ledger):
    body = {"error": "upstream", "usage": {"prompt_tokens": 900, "completion_tokens": 0,
                                           "cost": 0.0002}}
    post = lambda *a, **k: _Resp(502, body)  # noqa: E731
    res, cost, recorded = judge.ask(_account(), jd, industries, run_id="r", post=post)
    assert res["state"] == "failed"
    assert recorded and cost == 0.0002 and len(ledger) == 1


def test_a_call_that_never_reached_the_provider_writes_nothing(jd, industries, ledger):
    def post(*a, **k):
        raise httpx.ConnectError("no route")

    res, cost, recorded = judge.ask(_account(), jd, industries, run_id="r", post=post)
    assert res["state"] == "failed" and not recorded and cost is None and ledger == []


def test_a_call_that_timed_out_is_written_unpriced_and_counted(jd, industries, ledger):
    # #854 review, 11: sent and maybe billed, so its cost is unknown, never 0, and the
    # attempt counts so the account is not sent again on every run.
    def post(*a, **k):
        raise httpx.ReadTimeout("no answer")

    res, cost, recorded = judge.ask(_account(), jd, industries, run_id="r", post=post)
    assert res["state"] == "failed" and "billing unknown" in res["detail"]
    assert recorded and cost is None
    assert len(ledger) == 1 and ledger[0]["reported_usd"] is None


def test_an_answer_from_another_model_is_invalid_and_still_paid_for(jd, industries, ledger):
    body = {"model": jd["model"] + "-other", "usage": {"cost": 0.0001}, "choices": []}
    res, cost, recorded = judge.ask(_account(), jd, industries, run_id="r",
                                    post=lambda *a, **k: _Resp(200, body))
    assert res["state"] == "invalid" and recorded and cost == 0.0001


class _Conn:
    def __init__(self):
        self.writes = 0

    def execute(self, *a, **k):
        self.writes += 1

    def commit(self):
        pass


def test_an_unreadable_spend_table_stops_the_model_before_any_call(jd, industries):
    calls = []
    summary, results = judge.run_accounts(
        _Conn(), [_account()], jd, industries, run_id="r", log=lambda *_: None,
        post=lambda *a, **k: calls.append(1), spend_today=lambda now: (0.0, 0, False))
    assert calls == [] and results == {}
    assert summary["not_asked"] == 1 and "could not be read" in summary["stopped"]


def test_an_unpriced_call_today_stops_the_model(jd, industries):
    summary, results = judge.run_accounts(
        _Conn(), [_account()], jd, industries, run_id="r", log=lambda *_: None,
        post=lambda *a, **k: pytest.fail("no call may be made"),
        spend_today=lambda now: (0.0, 1, True))
    assert results == {} and "unpriced" in summary["stopped"]


def test_the_model_is_asked_whether_it_can_run_before_the_metered_lookups(jd, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "made-up")
    budget = float(jd["daily_budget_usd"])
    assert judge.not_ready(jd, spend_today=lambda now: (0.0, 0, True)) is None
    assert "could not be read" in judge.not_ready(jd, spend_today=lambda now: (0.0, 0, False))
    assert "unpriced" in judge.not_ready(jd, spend_today=lambda now: (0.0, 1, True))
    assert "daily_budget_usd" in judge.not_ready(jd, spend_today=lambda now: (budget, 0, True))
    assert "enabled" in judge.not_ready({**jd, "enabled": False},
                                        spend_today=lambda now: pytest.fail("not read"))
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert "not set" in judge.not_ready(jd, spend_today=lambda now: pytest.fail("not read"))


def test_the_days_budget_stops_the_model(jd, industries):
    summary, results = judge.run_accounts(
        _Conn(), [_account()], jd, industries, run_id="r", log=lambda *_: None,
        post=lambda *a, **k: pytest.fail("no call may be made"),
        spend_today=lambda now: (float(jd["daily_budget_usd"]), 0, True))
    assert results == {} and "daily_budget_usd" in summary["stopped"]


def test_each_answer_is_written_as_it_arrives(jd, industries, ledger):
    import json

    args = json.dumps(_answer(industries))
    body = {"model": jd["model"], "usage": {"cost": 0.0001, "prompt_tokens": 1,
                                            "completion_tokens": 1},
            "choices": [{"message": {"tool_calls": [{"function": {
                "name": judge.TOOL, "arguments": args}}]}}]}
    conn = _Conn()
    summary, results = judge.run_accounts(
        conn, [_account()], jd, industries, run_id="r", log=lambda *_: None,
        post=lambda *a, **k: _Resp(200, body), spend_today=lambda now: (0.0, 0, True))
    res = results[("bluesky", "did:plc:made-up-001")]
    assert res["state"] == "answered" and res["rating"] == 5 and res["called"]
    assert res["industries"] == {industries[0]: 5}
    assert res["main_industry"] == industries[0] and res["reads_as_generated"] is False
    assert conn.writes == 1 and summary["asked"] == 1 and summary["ratings"] == {"5": 1}


# ── a run's caps ─────────────────────────────────────────────────────────────────────


def test_the_days_x_cap_is_shared_by_searches_and_lookups(dcfg):
    from scripts.run_account_discovery import run_caps

    s = dcfg["search"]
    day = int(s["x_daily_requests"])
    fresh = run_caps(dcfg, ("x", "bluesky"), 0)
    x_total = fresh["search"]["x_voice"] + fresh["search"]["x"] + fresh["lookup"]["x"]
    assert x_total <= day
    # Nothing left of the day: no X request of any kind, and Bluesky is untouched.
    spent = run_caps(dcfg, ("x", "bluesky"), day)
    assert spent["search"]["x_voice"] == spent["search"]["x"] == spent["lookup"]["x"] == 0
    assert spent["search"]["bluesky"] == int(s["max_requests"]["bluesky"])
    # A little left goes to the first-person searches first.
    little = run_caps(dcfg, ("x", "bluesky"), day - 5)
    assert little["search"]["x_voice"] == min(5, int(s["max_requests"]["x_voice"]))


def test_a_platform_not_asked_for_gets_no_requests(dcfg):
    from scripts.run_account_discovery import run_caps

    caps = run_caps(dcfg, ("bluesky",), 0)
    assert caps["search"]["x"] == caps["search"]["x_voice"] == caps["lookup"]["x"] == 0
    assert caps["lookup"]["bluesky"] > 0


# ── step 2: one engaged found post brings its author in (disc-6) ─────────────────────


class _Item:
    def __init__(self, i, *, platform="x", author="made-up-1", hours_old=48, eng=None,
                 keys=("disc:legal:x:made up query",), reply_to=None):
        self.id, self.platform, self.author_id = f"made-up-post-{i}", platform, author
        self.created_at = None if hours_old is None else NOW - timedelta(hours=hours_old)
        self.engagement = eng if eng is not None else {}
        self.query_keys = list(keys)
        self.title, self.body = "", "made up"
        self.reply_to = reply_to

    @property
    def text(self):
        return self.body


class _Res:
    def __init__(self, verdict="kept", domains=(), flags=(), terms=None):
        self.verdict, self.reason, self.domains = verdict, None, list(domains)
        self.flags, self.content_type = list(flags), None
        # Every industry it names, matched (the filing rule itself is tested apart).
        names = [*domains, *(f.split(":", 1)[1] for f in flags
                             if f.startswith(disc.ALSO_MATCHES))]
        self.matched_terms = terms if terms is not None else {
            d: {"terms": [], "groups": {}} for d in names}


def test_a_found_post_is_judged_only_once_it_is_old_enough(dcfg):
    pe = dcfg["search"]["post_engagement"]
    need = int(pe["at_least"]["x"])
    young = float(pe["min_age_hours"]) - 1
    assert disc.post_engagement(_Item(1, hours_old=young, eng={"score": 999}), dcfg, NOW) == "young"
    assert disc.post_engagement(_Item(1, hours_old=None, eng={"score": 999}), dcfg, NOW) == "young"
    assert disc.post_engagement(_Item(1, eng={"score": need}), dcfg, NOW) == "engaged"
    assert disc.post_engagement(_Item(1, eng={"score": need - 1}), dcfg, NOW) == "low"
    # No count reported: unknown, neither a pass nor a fail (rule 6).
    assert disc.post_engagement(_Item(1, eng={}), dcfg, NOW) == "unknown"


def test_each_platform_has_its_own_post_engagement_bar(dcfg):
    at = dcfg["search"]["post_engagement"]["at_least"]
    assert (int(at["x"]), int(at["bluesky"])) == (10, 2)
    blue = _Item(1, platform="bluesky", eng={"score": 1, "comments": 1})
    assert disc.post_engagement(blue, dcfg, NOW) == "engaged"


def _found(dcfg, posts, results):
    items = {it.id: it for it in posts}
    return disc.authors_found(items, results, {}, dcfg, None, now=NOW)


@pytest.fixture(autouse=True)
def _every_matched_industry_is_named_well(monkeypatch, request):
    # The filing rule is AI Watch's (tested there and below); elsewhere a matched
    # industry counts, so these tests read their own step.
    if "names_well" not in request.node.name:
        monkeypatch.setattr(disc, "_names_well", lambda text, m, cfg: True)


def test_an_author_comes_in_only_through_an_engaged_post(dcfg, monkeypatch):
    monkeypatch.setattr(disc, "_junk_shares", lambda posts, results, d, c: ({}, []))
    need = int(dcfg["search"]["post_engagement"]["at_least"]["x"])
    low = _Item(1, eng={"score": need - 1}, keys=("disc:finance:x:q1",))
    hit = _Item(2, eng={"score": need}, keys=("disc:legal:x:q2",))
    res = {low.id: _Res(domains=["finance"]), hit.id: _Res(domains=["legal"])}
    a = _found(dcfg, [low, hit], res)[("x", "made-up-1")]
    assert a["engaged"] == 1 and a["kept"] == 2
    assert a["post_engagement"] == {"engaged": 1, "low": 1, "young": 0, "unknown": 0,
                                    "best": need}
    # How it was found is read from the engaged post only: the trace's first step.
    assert a["found"]["queries"] == ["disc:legal:x:q2"] and a["guessed"] == ["legal"]
    assert a["found"]["named"] == ["legal"]


def test_an_author_with_only_young_posts_is_left_for_the_next_run(dcfg, monkeypatch):
    monkeypatch.setattr(disc, "_junk_shares", lambda posts, results, d, c: ({}, []))
    young = _Item(1, hours_old=1, eng={"score": 500})
    a = _found(dcfg, [young], {young.id: _Res()})[("x", "made-up-1")]
    assert a["engaged"] == 0 and a["post_engagement"]["young"] == 1
    assert a["post_engagement"]["low"] == 0 and a["post_engagement"]["best"] is None


def test_a_post_filed_by_the_searchs_guess_names_no_industry(dcfg, monkeypatch):
    monkeypatch.setattr(disc, "_junk_shares", lambda posts, results, d, c: ({}, []))
    need = int(dcfg["search"]["post_engagement"]["at_least"]["x"])
    guess = _Item(1, eng={"score": need})
    res = {guess.id: _Res(domains=["legal"], flags=[disc.BY_HINT_FLAG])}
    assert _found(dcfg, [guess], res)[("x", "made-up-1")]["found"]["named"] == []


def test_a_post_names_the_industries_its_own_terms_match(dcfg, cfg):
    # A post read at a lookup carries no search guess: its industries are flagged.
    def named(r):
        return disc.named_industries(r, "made up", dcfg, cfg)

    assert named(_Res(flags=["also_matches:healthcare"])) == ["healthcare"]
    assert named(_Res(domains=["legal"], flags=["also_matches:finance"])) == [
        "finance", "legal"]
    assert named(_Res(domains=["legal"], flags=[disc.BY_HINT_FLAG])) == []
    assert named(_Res(flags=["also_matches:not_a_discovery_industry"])) == []
    # No matched terms kept for it: not named (unknown is never a pass).
    assert named(_Res(flags=["also_matches:healthcare"], terms={})) == []


def test_one_industry_word_does_not_name_the_industry_names_well(dcfg, cfg):
    """AI Watch's filing rule (2026-12-17): one term matched in a post that names AI
    is not enough; two of the industry's terms, one near an AI term, are."""
    from collect.industry_ai import rules

    def named(text):
        it = rules.Item(id="made-up", platform="bluesky", external_id="1",
                        url="https://example.invalid/1", title="", body=text,
                        created_at=NOW, author_id="made-up", lang="en", engagement={})
        why, matched, _ = rules.sieve(it, cfg)
        assert why is None, why
        flags = [f"{disc.ALSO_MATCHES}{d}" for d in matched]
        return disc.named_industries(_Res(flags=flags, terms=matched), it.text, dcfg, cfg)

    assert "finance" not in named("Sent my last invoice of the year. Separately, I keep "
                                  "trying new ChatGPT prompts for fun.")
    assert "healthcare" in named("Our hospital radiology team now uses an LLM to "
                                 "summarise patient notes before each clinic.")


def test_the_post_engagement_hold_back_is_a_search_reason_never_a_drop_for_good():
    assert disc.POST_ENGAGEMENT_REASON not in disc.JUNK_REASONS + disc.ENOUGH_REASONS


# ── a re-run of named accounts ───────────────────────────────────────────────────────


def test_named_accounts_must_name_a_platform_discovery_reads():
    from scripts.run_account_discovery import parse_named

    assert parse_named(["x:@made_up", "bluesky:made-up.example"]) == [
        ("x", "made_up"), ("bluesky", "made-up.example")]
    for bad in (["made_up"], ["reddit:made_up"], ["x:"]):
        with pytest.raises(SystemExit):
            parse_named(bad)


def test_the_contract_refuses_general_ai_as_an_industry_and_a_role_count_over_the_main(cfg,
                                                                                    tmp_path):
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    raw["enough"]["role_industry_posts"] = int(raw["enough"]["min_industry_posts"]) + 1
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(disc.DiscoveryConfigError, match="role_industry_posts"):
        disc.load(cfg, path)


# ── disc-6 search and spend settings (2026-12-17) ────────────────────────────────────


def test_x_searches_carry_their_own_window_and_age_cutoff():
    """X's search has no window of its own: the dates are its operators, `until:` the
    day the age cutoff falls on, so a post returned is at least that old."""
    got = disc.x_dates(NOW - timedelta(days=30), NOW - timedelta(hours=24))
    assert got == "since:2026-11-16 until:2026-12-15"
    assert len(" " + got) <= disc.X_DATES_CHARS


def test_a_bluesky_feed_answer_with_no_feed_list_is_a_failed_read(tmp_path):
    # #854 review, 18 (rule 6): a 200 with no `feed` is not an account with no posts.
    from collect.adapters import bluesky
    from collect.rawstore import RawStore

    answers = iter([{"cursor": None}, {"feed": []}])

    class _NoWait:
        def wait(self, url):
            return 0.0

    h = bluesky.BlueskyHarvester(
        client=httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json=next(answers)))),
        store=RawStore(tmp_path, remote=None), limiter=_NoWait())
    run = bluesky.BlueskyRun(query="made up", started_at=NOW)
    assert h.author_feed(run, "did:plc:made-up") is None
    assert run.http_errors == 1
    assert h.author_feed(run, "did:plc:made-up") == {"posts": [], "cursor": None, "count": 0}


def test_bluesky_search_can_ask_for_top_posts_before_a_time(tmp_path):
    from collect.adapters import bluesky
    from collect.rawstore import RawStore

    seen = {}

    def handler(request):
        seen.clear()  # only the last request's parameters
        seen.update(request.url.params)
        return httpx.Response(200, json={"posts": []})

    class _NoWait:
        def wait(self, url):
            return 0.0

    h = bluesky.BlueskyHarvester(client=httpx.Client(transport=httpx.MockTransport(handler)),
                                 store=RawStore(tmp_path, remote=None), limiter=_NoWait())
    run = bluesky.BlueskyRun(query="made up", started_at=NOW)
    h.search(run, since=NOW - timedelta(days=30), until=NOW - timedelta(hours=24), sort="top")
    assert seen["sort"] == "top" and seen["until"] == "2026-12-15T12:00:00Z"
    h.search(run)
    assert seen["sort"] == "latest" and "until" not in seen, "AI Watch's search unchanged"
    with pytest.raises(ValueError):
        h.search(run, sort="best")


def test_the_reasoning_effort_is_sent_and_its_tokens_logged(dcfg, industries):
    body = judge.request_body(dcfg["judge"], "made up", industries)
    assert body["reasoning"] == {"effort": dcfg["judge"]["reasoning_effort"]}
    line = judge.answer_line(_account(), {"state": "failed", "detail": "HTTP 500",
                                          "tokens": [2400, 900, 700]},
                             {"asked": 1, "usd": 0.0})
    assert "2400 in (cache not reported), 900 out (700 reasoning)" in line
    line = judge.answer_line(_account(), {"state": "failed", "detail": "HTTP 500",
                                          "tokens": [2400, 900, 700, 2000]},
                             {"asked": 1, "usd": 0.0})
    assert "2400 in (2000 cached), 900 out (700 reasoning)" in line


def test_the_prompt_cache_is_counted_and_a_missing_figure_is_not_zero(jd, industries,
                                                                     ledger):
    import json

    args = json.dumps(_answer(industries))

    def body(details):
        usage = {"cost": 0.0001, "prompt_tokens": 1000, "completion_tokens": 10,
                 **({"prompt_tokens_details": details} if details is not None else {})}
        return {"model": jd["model"], "usage": usage,
                "choices": [{"message": {"tool_calls": [{"function": {
                    "name": judge.TOOL, "arguments": args}}]}}]}

    replies = iter([body({"cached_tokens": 800}), body(None)])
    accounts = [_account(), {**_account(), "account_id": "did:plc:made-up-002"}]
    summary, results = judge.run_accounts(
        _Conn(), accounts, jd, industries, run_id="r", log=lambda *_: None,
        post=lambda *a, **k: _Resp(200, next(replies)),
        spend_today=lambda now: (0.0, 0, True))
    assert results[("bluesky", "did:plc:made-up-001")]["tokens"][3] == 800
    assert results[("bluesky", "did:plc:made-up-002")]["tokens"][3] is None
    assert summary["tokens"] == {"in": 2000, "cached": 800, "out": 20,
                                 "cache_unreported": 1}


def test_one_provider_is_asked_first_and_the_fetchs_bad_hosts_never(dcfg, industries):
    pv = judge.request_body(dcfg["judge"], "made up", industries)["provider"]
    assert pv["order"] == list(dcfg["judge"]["provider"]["order"])
    assert pv["allow_fallbacks"] is dcfg["judge"]["provider"]["allow_fallbacks"]
    assert {"DeepInfra", "OpenInference"} <= set(pv["ignore"])
    assert not set(pv["order"]) & set(pv["ignore"])


def test_the_provider_that_answered_is_recorded(jd, industries, ledger):
    import json

    args = json.dumps(_answer(industries))
    replies = iter([
        {"model": jd["model"], "provider": "StreamLake",
         "usage": {"cost": 0.0001, "prompt_tokens": 10, "completion_tokens": 1},
         "choices": [{"message": {"tool_calls": [{"function": {
             "name": judge.TOOL, "arguments": args}}]}}]},
        {"model": jd["model"],
         "usage": {"cost": 0.0001, "prompt_tokens": 10, "completion_tokens": 1},
         "choices": [{"message": {"tool_calls": [{"function": {
             "name": judge.TOOL, "arguments": args}}]}}]}])
    accounts = [_account(), {**_account(), "account_id": "did:plc:made-up-002"}]
    lines = []
    summary, results = judge.run_accounts(
        _Conn(), accounts, jd, industries, run_id="r", log=lines.append,
        post=lambda *a, **k: _Resp(200, next(replies)),
        spend_today=lambda now: (0.0, 0, True))
    assert results[("bluesky", "did:plc:made-up-001")]["provider"] == "StreamLake"
    assert results[("bluesky", "did:plc:made-up-002")]["provider"] is None
    assert summary["providers"] == {"StreamLake": 1, "not reported": 1}
    assert "| StreamLake |" in lines[0] and "provider not reported" in lines[1]


def test_the_contract_refuses_a_provider_both_asked_and_ignored(cfg, tmp_path):
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    raw["judge"]["provider"]["ignore"] = list(raw["judge"]["provider"]["order"])
    bad = tmp_path / "account_discovery.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(disc.DiscoveryConfigError, match="both"):
        disc.load(cfg, bad)


def test_the_tool_does_not_ask_the_model_to_rate(dcfg, industries):
    tool = judge.request_body(dcfg["judge"], "made up", industries)["tools"][0]
    assert "rate it" not in tool["function"]["description"]


def test_the_contract_refuses_a_reasoning_effort_the_model_does_not_offer(cfg, tmp_path):
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    raw["judge"]["reasoning_effort"] = "medium"
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(disc.DiscoveryConfigError, match="reasoning_effort"):
        disc.load(cfg, path)


# ── about the AI business, not AI in an industry (2026-12-17) ────────────────────────


def test_a_post_about_the_ai_business_names_no_industry(dcfg, cfg):
    assert disc.ai_business("Loading up on $MADE before earnings, AI demand is huge", dcfg)
    assert disc.ai_business("Hyperscaler capex on GPUs keeps rising", dcfg)
    # One such word alone is not enough; a price with a $ is not a cashtag.
    assert not disc.ai_business("Our clinic's AI scribe saves each GP an hour; shares "
                                "of the notes go to patients", dcfg)
    assert not disc.ai_business("The AI tool costs $20 a month", dcfg)
    r = _Res(flags=["also_matches:finance"])
    assert disc.named_industries(r, "Bought more $MADE, AI is everywhere", dcfg, cfg) == []
    assert disc.named_industries(r, "made up", dcfg, cfg) == ["finance"]


def test_ai_business_is_a_label_never_a_drop():
    assert "ai_business" in disc.LABELS
    assert "ai_business" not in disc.JUNK_REASONS + disc.ENOUGH_REASONS


def test_a_search_arm_capped_at_zero_is_switched_off(cfg, tmp_path):
    import yaml

    raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
    raw["search"]["max_requests"]["bluesky_voice"] = 0
    raw["search"]["max_requests"]["bluesky"] = 5
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    arms = {p.arm for p in disc.plan(disc.load(cfg, path), cfg, platforms=("bluesky",))}
    assert arms == {"bluesky"}


# ── 2026-12-17: replies, repeat days, the audience before the lookup ─────────────────


def test_a_reply_brings_its_author_in_but_names_no_industry_for_the_queue(dcfg, monkeypatch):
    monkeypatch.setattr(disc, "_junk_shares", lambda posts, results, d, c: ({}, []))
    need = int(dcfg["search"]["post_engagement"]["at_least"]["x"])
    reply = _Item(1, eng={"score": need}, reply_to="x:made-up-parent")
    a = _found(dcfg, [reply], {reply.id: _Res(domains=["legal"])})[("x", "made-up-1")]
    assert a["engaged"] == 1
    assert a["found"]["named_posts"] == 0 and a["found"]["named"] == []
    assert a["found"]["replies"] == 1 and a["found"]["named_days"] == []


def test_industry_posts_on_two_days_come_first_in_the_queue(dcfg):
    one = _row(1, named=3, roles=["healthcare"])
    two = _row(2, named=2)
    two["found"]["named_days"] = ["2026-12-01", "2026-12-05"]
    same_day = _row(3, named=2)
    same_day["found"]["named_days"] = ["2026-12-01"]
    picked = disc.queue_order([one, two, same_day], cap=3, random_share=0.0,
                              rng=random.Random(1),
                              repeat_days=int(dcfg["lookup"]["repeat_days"]))
    assert [r["account_id"][-3:] for r in picked] == ["002", "001", "003"]


def test_the_audience_before_the_lookup_uses_step_6s_floors(dcfg):
    au = dcfg["enough"]["audience"]["bluesky"]
    low_f, low_p = int(au["followers_under"]) - 1, int(au["posts_under"]) - 1
    assert disc.audience_short("bluesky", {"followers": low_f, "posts_total": 999},
                               dcfg) == ["few_followers"]
    assert disc.audience_short("bluesky", {"followers": 999, "posts_total": low_p},
                               dcfg) == ["few_posts"]
    # Unknown counts fire nothing (rule 6).
    assert disc.audience_short("bluesky", {"followers": None, "posts_total": None},
                               dcfg) == []
    assert disc.audience_short("bluesky", None, dcfg) == []


def test_repeat_days_is_read_from_the_contract(dcfg):
    assert int(dcfg["lookup"]["repeat_days"]) == 2


def test_x_pacing_waits_between_requests_and_after_a_429(dcfg, monkeypatch):
    """`search.x_min_seconds` between X requests, `x_cooldown_after_429_seconds` after a
    request that met HTTP 429 (each attempt is charged). Off (0) until the run sets it."""
    from types import SimpleNamespace

    monkeypatch.setattr(disc, "_X_PACE", {**disc._X_PACE, "last": 0.0, "until": 0.0,
                                          "waited": 0.0, "rate_limited": 0})
    clock = [1000.0]
    monkeypatch.setattr(disc.time, "monotonic", lambda: clock[0])
    slept = []

    def sleep(s):
        slept.append(s)
        clock[0] += s

    disc.set_x_pace(dcfg)
    gap = float(dcfg["search"]["x_min_seconds"])
    cool = float(dcfg["search"]["x_cooldown_after_429_seconds"])
    disc.x_pace_wait(sleep)
    disc.x_pace_after(SimpleNamespace(failures=[], recovered_failures=[]))
    disc.x_pace_wait(sleep)
    assert slept == [gap]
    disc.x_pace_after(SimpleNamespace(failures=["HTTP 429", "HTTP 429"],
                                      recovered_failures=[]))
    disc.x_pace_wait(sleep)
    assert slept[-1] == cool and disc._X_PACE["rate_limited"] == 1


def test_the_contract_refuses_a_negative_x_pace(cfg, tmp_path):
    import yaml

    for key in ("x_min_seconds", "x_cooldown_after_429_seconds"):
        raw = yaml.safe_load(disc.CONTRACT.read_text(encoding="utf-8"))
        raw["search"][key] = -1
        bad = tmp_path / "account_discovery.yaml"
        bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
        with pytest.raises(disc.DiscoveryConfigError, match=key):
            disc.load(cfg, bad)


@pytest.mark.parametrize(
    ("env", "why"),
    [
        ({}, "only in the weekly GitHub workflow"),
        ({"GITHUB_ACTIONS": "true"}, "ENVIRONMENT=staging"),
        ({"GITHUB_ACTIONS": "true", "ENVIRONMENT": "development"}, "ENVIRONMENT=staging"),
        ({"GITHUB_ACTIONS": "true", "ENVIRONMENT": "staging"}, "DATABASE_URL"),
    ],
)
def test_a_scheduled_run_is_refused_outside_the_weekly_workflow(env, why):
    # The weekly run alone writes the shared database (Parvathi, 2026-12-25).
    from scripts.run_account_discovery import scheduled_refusal

    assert why in scheduled_refusal(env)


def test_a_scheduled_run_in_the_weekly_workflow_is_allowed():
    from scripts.run_account_discovery import scheduled_refusal

    env = {"GITHUB_ACTIONS": "true", "ENVIRONMENT": "staging", "DATABASE_URL": "postgres://x"}
    assert scheduled_refusal(env) is None


@pytest.mark.parametrize(
    "extra", [["--plan"], ["--archive"], ["--accounts", "x:a"], ["--read-found-by", "r1"]]
)
def test_scheduled_is_the_search_run_only(extra):
    from scripts.run_account_discovery import main

    with pytest.raises(SystemExit) as e:
        main(["--scheduled", *extra])
    assert e.value.code == 2


def test_the_weekly_workflow_is_off_until_its_switch_and_writes_with_scheduled():
    from pathlib import Path

    wf = (Path(__file__).parents[1] / ".github/workflows/account-discovery.yml").read_text(
        encoding="utf-8"
    )
    assert 'ACCOUNT_DISCOVERY_SCHEDULE_ENABLED" != "1"' in wf
    assert "ENVIRONMENT: staging" in wf
    runs = [ln for ln in wf.splitlines() if "run_account_discovery.py" in ln and "python" in ln]
    assert runs and all("--scheduled" in ln for ln in runs)


def test_no_transaction_is_open_when_the_searches_and_lookups_start():
    # #861 review, 1: the shared DB ends a session idle in a transaction after 15
    # minutes, and the X searches and lookups take longer. Every call of disc.search and
    # disc.lookup in the run is the line after `idle(conn)`.
    import inspect

    from scripts import run_account_discovery as rad

    lines = [ln.strip() for ln in inspect.getsource(rad.main).splitlines()]
    calls = [i for i, ln in enumerate(lines) if "disc.search(" in ln or "disc.lookup(" in ln]
    assert len(calls) == 2
    for i in calls:
        assert lines[i - 1] == "idle(conn)", lines[i - 1]


def test_a_scheduled_runs_console_names_no_account_and_no_database(capsys):
    # #861 review, 2: the Action's log is public.
    from scripts.run_account_discovery import RunLog, _address_parts

    dsn = "postgresql://u:pw@db.example.net:6543/board"
    log = RunLog(None, private=True, scrub=_address_parts(dsn))
    log.say_item("  x someone: TO THE MODEL | rated 4")
    log.say("FAILED: could not reach db.example.net:6543 or db.example.net")
    out = capsys.readouterr().out
    assert "someone" not in out and "rated" not in out
    assert "db.example.net" not in out and "pw@" not in out
    assert "<the shared database>" in out


def test_a_run_by_hand_still_prints_each_account(capsys):
    from scripts.run_account_discovery import RunLog

    RunLog(None).say_item("  x someone: TO THE MODEL")
    assert "someone" in capsys.readouterr().out


def test_the_weekly_workflow_has_three_slots_and_refuses_a_reddit_dry_run():
    from pathlib import Path

    wf = (Path(__file__).parents[1] / ".github/workflows/account-discovery.yml").read_text(
        encoding="utf-8"
    )
    assert wf.count('- cron: "') == 3
    assert "--skip-if-done-this-week" in wf
    assert "the community run has no dry run" in wf
    assert "!cancelled()" in wf and "always()" not in wf
    assert "upload-artifact" not in wf


def test_a_scheduled_run_keeps_library_warnings_off_the_public_log(capsys, tmp_path):
    # #861 review: `logging` bypasses `say`; the spend mirror's warning carries the
    # connection's error, the Reddit adapter's names the subreddit.
    import logging

    from scripts.run_account_discovery import RunLog, _address_parts

    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    log = RunLog(None, private=True, scrub=_address_parts("postgresql://u:p@db.example.net/b"))
    written = []
    log._file = written.append
    try:
        log.capture_logging()
        logging.getLogger("judge.spend_ledger").warning(
            "not mirrored: host: 'db.example.net', hostaddr: '203.0.113.9'"
        )
        logging.getLogger("collect.adapters.reddit").warning("reddit: 429 on r/somewhere")
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
        for h in saved[0]:
            root.addHandler(h)
        root.setLevel(saved[1])
    err = capsys.readouterr()
    assert "somewhere" not in err.out + err.err and "203.0.113.9" not in err.out + err.err
    assert any("r/somewhere" in w for w in written)
    assert not any("db.example.net" in w for w in written)


def test_both_reddit_loops_end_any_transaction_before_their_requests():
    # #861 review: a failed keyword or listing `continue`s with no commit.
    import inspect

    from scripts import community_branch as cb

    lines = [ln.strip() for ln in inspect.getsource(cb.run).splitlines()]
    heads = [
        i
        for i, ln in enumerate(lines)
        if ln.startswith(("for i, p in enumerate(planned", "for i, p in enumerate(picked"))
    ]
    assert len(heads) == 2
    for i in heads:
        body = [ln for ln in lines[i + 1 :] if ln and not ln.startswith("#")]
        assert body[0] == "idle(conn)", body[0]


def test_an_account_waiting_for_its_lookup_is_not_set_aside_on_a_low_post():
    # Review of the weekly run, 2026-12-30: one engaged post queues an account; a later
    # search that finds only a low post of its own set it aside.
    from scripts.run_account_discovery import found_step

    who = ("x", "made-up-1")

    def found(engaged=0, low=0, kept=1, junk=()):
        return {"handle": "made_up", "junk_reasons": list(junk), "kept": kept,
                "engaged": engaged, "post_engagement": {"low": low}}

    def step(a, *, skip=None, watched=None, waiting=()):
        return found_step(who, a, skip or {}, watched or {}, set(waiting))

    assert step(found(low=1)) == "low_post_engagement"
    assert step(found(low=1), waiting=[who]) == "queued_already"
    assert step(found(engaged=1), waiting=[who]) == "queued"   # its row is refreshed
    assert step(found(low=1, junk=["selling"]), waiting=[who]) == "junk"
    # The other answers, as they were.
    assert step(found()) == "posts_not_judged_yet"
    assert step(found(kept=0)) == "no_post_kept"
    assert step(found(engaged=1), skip={who: "already_verified"}) == "already_verified"
    assert step(found(engaged=1), watched={"x": {"made_up"}}) == "on_a_watch_list"


def test_text_postgres_refuses_never_reaches_a_row():
    # A NUL, or half of an emoji, in one bio failed the whole run.
    import json

    bad = "nurse\x00 and \ud83d coder \U0001F600"
    good = "nurse and ? coder \U0001F600"
    assert disc.storable(bad) == good
    assert disc.storable(None) is None and disc.storable(3) == 3
    got = disc.as_json({"profile": {"bio": bad}, "list": [bad], "at": NOW, "set": {"b", "a"}})
    got.encode("utf-8")
    assert "\\u0000" not in got
    back = json.loads(got)
    assert back["profile"]["bio"] == good and back["list"] == [good]
    assert back["set"] == ["a", "b"] and back["at"] == NOW.isoformat()
    assert json.loads(disc.as_json({"set": {bad, "a"}}))["set"] == ["a", good]
    # A backslash the author typed is text, not an escape.
    assert json.loads(disc.as_json({"t": "\\u0000"}))["t"] == "\\u0000"
    assert disc.bluesky_profile({"description": bad})["bio"] == good


def test_the_run_row_says_how_many_pages_a_lookup_was_allowed():
    from scripts.run_account_discovery import run_detail

    dcfg = {"lookup": {"x_pages": 3, "bluesky_pages": 6}}
    both = run_detail("a.log", ("bluesky", "x"), False, dcfg)
    assert both == {"log": "a.log", "platforms": ["bluesky", "x"], "source": "search",
                    "x_pages": 3, "bluesky_pages": 6}
    assert "x_pages" not in run_detail("a.log", ("bluesky",), True, dcfg)
    assert not [k for k in run_detail("a.log", ("reddit",), False, dcfg)
                if k.endswith("_pages")]


def test_the_model_s_own_reason_is_made_storable_before_its_row(jd, industries, ledger):
    # The reason is written by the model, after the posts were cleaned.
    import json

    answer = {**_answer(industries), "reason": "uses\x00 it \ud83d daily"}
    body = {"model": jd["model"], "usage": {"cost": 0.0001}, "choices": [{"message": {
        "tool_calls": [{"function": {"name": judge.TOOL,
                                     "arguments": json.dumps(answer)}}]}}]}
    rows, lines = [], []

    class Conn(_Conn):
        def execute(self, sql, params=()):
            rows.append(params)

    summary, results = judge.run_accounts(
        Conn(), [_account()], jd, industries, run_id="r", log=lines.append,
        post=lambda *a, **k: _Resp(200, body), spend_today=lambda now: (0.0, 0, True))
    (res,) = results.values()
    assert res["state"] == "answered" and res["reason"] == "uses it ? daily"
    (row,) = rows
    assert "uses it ? daily" in row
    for v in [*row, *lines]:
        if isinstance(v, str):
            v.encode("utf-8")
            assert "\x00" not in v and "\\u0000" not in v and "\\ud83d" not in v


def test_a_post_s_own_text_is_made_storable_as_it_is_read():
    import dataclasses

    from collect.industry_ai.rules import Item

    @dataclasses.dataclass
    class P:
        title: str
        body: str
        media_text: str | None = None
        media_text_from: tuple = ()

    assert {"title", "body"} <= {f.name for f in dataclasses.fields(Item)}
    assert disc.own_words_only(P("a\x00b", "c\ud83d")) == P("ab", "c?")
    same = P("a", "b")
    assert disc.own_words_only(same) is same
