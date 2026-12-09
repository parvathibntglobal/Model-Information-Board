"""NFR-5: terms reviewed and recorded per source, enforced rather than hoped.

The first version of this gate grepped `tos_notes` for a `REVIEW REQUIRED`
placeholder. That caught "nobody did the reading" and nothing else, and let
through the worse failure: a ruling made once, dated, and asserted forever
against a site that changed its terms three months later.

So the gate is now a known unexpired ruling, evidence that has not gone stale,
and preconditions re-verified on the run. These are the tests that make each of
those a gate rather than a hope.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import yaml

from collect.adapters.basis import PUBLIC_DERIVED_PUBLICATION
from collect.config import CONTRACT_DIR
from collect.registry.assertions import TermsNotReviewedError, assert_terms_reviewed
from collect.registry.sources import (
    SourcesContractError,
    load_sources,
    parse_sources,
    ruling_for,
)

SOURCES_YAML = CONTRACT_DIR / "sources.yaml"

#: The day the class rulings and every feed measurement were made.
REVIEWED_ON = date(2026, 8, 14)


def _contract():
    return yaml.safe_load(SOURCES_YAML.read_text(encoding="utf-8"))


def _feed(feed_id: str):
    return next(f for f in _contract()["feeds"] if f["id"] == feed_id)


def _observations(source, *, allowed=True):
    """What a healthy run would observe for one source."""
    evidence = source.get("terms_evidence") or {}
    if source.get("endpoint") is None:
        return {"endpoint_is_null": True}
    return {
        "endpoint_is_null": False,
        "robots_status": evidence.get("robots_status"),
        "feed_path_allowed": allowed,
        "access_path": evidence.get("access_path"),
        # ⚠ ADDED 2026-09-15. Both blog rulings now ENFORCE the basis they
        # name, so a healthy run observes it - previously they named it and
        # checked nothing, and this helper modelled that gap faithfully.
        "use_basis": PUBLIC_DERIVED_PUBLICATION,
        # THE PLATFORM-SPECIFIC ONES, spelled as the real adapters spell them.
        # Supplied for every source rather than only the one that needs each:
        # `_check_facts` ignores an observation no ruling asks for, and a helper
        # that has to know which platform it is describing drifts from the
        # adapters it is modelling.
        **_PLATFORM_OBSERVATIONS,
        # A SEARCH ENDPOINT IS PER PLATFORM since Bluesky (2026-10-26) became
        # the second source to rule on one: each observes its own, as recorded.
        **({"search_endpoint": evidence["search_endpoint"]}
           if evidence.get("search_endpoint") else {}),
    }


#: What the real observers return, for the preconditions that are not shared.
#: `collect/adapters/x.py:observe_x_use` and `devto.py:observe_devto_use`.
_PLATFORM_OBSERVATIONS = {
    "scraper_provider": "twitter241",
    # `collect/adapters/instagram.py:observe_instagram_use` (2026-11-25).
    "instagram_provider": "instagram-looter2",
    "credential_present": True,
    "search_endpoint": "/articles/search",
    # The Google AI forum's paths, as a healthy run's robots gate sees them.
    "listing_path_allowed": True,
    "topic_path_allowed": True,
    "raw_path_allowed": True,
}


# ── the file itself ───────────────────────────────────────────────────────


def test_the_contract_file_exists():
    """Sign-off item 13. Without it, watermark.source_id has nothing to point at."""
    assert SOURCES_YAML.exists()


def test_every_declared_platform_is_the_expected_one():
    """Three until 2026-09-08, five after arXiv and X, eight after 2026-09-09.

    THE SET, NOT THE COUNT. `>= 3` would pass on a file that had lost `reddit`
    and gained two others, which is the change worth catching - a platform
    silently leaving the contract renders as an absence, and rule 4 is about
    exactly that. The name says "expected" rather than a number so the next
    addition edits one list instead of also renaming the test.

    dev.to, Hacker News and Hugging Face arrived 2026-09-09. Each is ruled on an
    internal-development-only basis with NO TERMS DOCUMENT READ, recorded in the
    ruling rather than left as an absence - the arXiv precedent. A passing gate
    here means the preconditions hold, never that the terms were cleared.
    """
    ids = {s["id"] for s in _contract()["sources"]}
    # The Google AI Developers Forum and Bluesky added 2026-10-26; Instagram
    # 2026-11-25, for the Industry AI observer only.
    assert ids == {"github", "blogs", "reddit", "arxiv", "x", "devto", "hackernews",
                   "huggingface", "forum:discuss.ai.google.dev", "bluesky",
                   "instagram"}


def test_base_trust_matches_the_documented_weights():
    """Weights, so rule 5 puts them here rather than in code.

    EVERY ONE OF THESE FIVE IS A GUESS and nothing has calibrated any of them;
    `contract/sources.yaml` carries the argument for each beside the number.
    This test pins them so a change is deliberate, and says nothing about
    whether they are right.

    arxiv 0.70 and x 0.60 arrived 2026-09-08 as the two lowest: an arXiv
    abstract is third-party rather than own-experience and is unattributable to
    one voice, and X is mostly marketing until a filter separates the
    substantive posts from the announcements.

    THE THREE ADDED 2026-09-09, placed against that ladder and not beside each
    other:
      hackernews 0.80  substantive engineer commentary, attributable to a
                       handle, but shorter and more opinion-dense than a GitHub
                       issue carrying a repro - so below reddit, well above X.
      huggingface 0.75 mixed by construction. Repo discussions are practitioners
                       reporting real failures; model cards on the same platform
                       are the vendor describing its own product. One number
                       cannot separate them, so it sits between the two and the
                       `speaking` field does the separating at extraction.
      devto 0.60       user-authored, and the platform is dense with tutorial and
                       SEO filler. Level with X for the same reason: the signal
                       is there and the ratio is poor.
      forum:discuss.ai.google.dev 0.80  added 2026-10-26: first-hand developer
                       reports, attributable to an account, often operational.
                       Level with Hacker News.
      bluesky 0.60     added 2026-10-26: short social posts, with price and
                       release bots among the engineers. Level with X.
    """
    trust = {s["id"]: s["base_trust"] for s in _contract()["sources"]}
    assert trust == {
        "github": 0.95,
        "blogs": 0.90,
        "reddit": 0.85,
        "hackernews": 0.80,
        "huggingface": 0.75,
        "arxiv": 0.70,
        "x": 0.60,
        "devto": 0.60,
        "forum:discuss.ai.google.dev": 0.80,
        "bluesky": 0.60,
        "instagram": 0.60,
    }


def test_every_source_and_feed_has_tos_notes():
    """`source.tos_notes` is NOT NULL precisely so this cannot be skipped."""
    contract = _contract()
    assert all(s.get("tos_notes") for s in contract["sources"])
    assert all(f.get("tos_notes") for f in contract["feeds"])


# ── the seeded feeds ──────────────────────────────────────────────────────


def test_the_seeded_feeds_are_the_reviewed_list():
    """Forty-three. Dropbox is dropped on data quality, not terms.

    Was nine until 2026-09-21, when the class A re-review seated three feeds
    proposed in #372 and six probed the same day; eighteen until 2026-10-26,
    when ten newsletters were seated (one class A, nine on the two newsletter
    platform rulings); twenty-five from 2026-10-30, when three *.substack.com
    feeds left because the runner is refused; forty-three from 2026-11-05, when
    eighteen Substack newsletters (those three among them) were seated, the
    sixteen on *.substack.com as `harvest: manual` (#599, #601); forty-six from
    later that day, when three Medium publications were seated (#603). The count is
    asserted rather than derived because a
    feed arriving without a re-reading of the ruling is exactly what the
    `RE-REVIEW REQUIRED BEFORE` clause exists to stop, and a test that counts
    whatever it finds would not notice.
    """
    feeds = _contract()["feeds"]
    assert len(feeds) == 46
    assert sum(1 for f in feeds if f.get("harvest") == "manual") == 16
    assert not any("dropbox" in f["id"] for f in feeds)


def test_the_newsletter_rulings_are_feed_only_and_record_the_decision():
    """2026-10-26: Substack's 2026-09-18 refusal is superseded by the team's
    decision, not by a new reading - and the ruling must say so, or it reads
    as a permission nobody granted."""
    rulings = load_sources().rulings
    substack = rulings["newsletter-substack-feed-only"]
    beehiiv = rulings["newsletter-beehiiv-feed-only"]
    assert substack.fetch_articles is False and beehiiv.fetch_articles is False
    assert substack.platform_host == "substack.com"
    assert beehiiv.platform_host == "beehiiv.com"
    assert "SUPERSEDED BY THAT" in substack.summary and "accepted risk" in substack.summary
    assert "SUPERSEDED 2026-10-26" in SOURCES_YAML.read_text(encoding="utf-8")
    # #564 review: who decided, and the page, date and words each reading rests on.
    for ruling in (substack, beehiiv):
        assert "the MD" in ruling.summary, ruling.id
        assert "accepted risk" in ruling.summary, ruling.id
    assert "https://substack.com/tos" in substack.summary
    assert "October 6, 2026" in substack.summary and "'scrapes,'" in substack.summary
    assert "https://beehiiv.com/tou" in beehiiv.summary
    assert "crawling, scraping" in beehiiv.summary
    assert "NOT BEEN READ" not in beehiiv.summary


def test_a_harvest_refuses_a_feed_with_no_source_row():
    """#564 review: between merging a feed and `registry load-sources`, its
    ledger row would be refused while its documents landed. The script must
    refuse such a feed by name, before any request, and exit non-zero."""
    src = (CONTRACT_DIR.parent / "scripts" / "harvest_blogs.py").read_text(encoding="utf-8")
    loop = src[src.index("for feed in feeds:\n                feed_id"):]
    assert loop.index("if feed_id in unloaded:") < loop.index("fetcher_for_source(")
    assert "SELECT id FROM source WHERE id = ANY(%s)" in src
    tail = src[src.rindex("if unloaded:"):]
    assert "return 1" in tail


def test_import_ai_is_not_seated_twice():
    """Its Substack feed carries every post blog:jack-clark.net does."""
    ids = {f["id"] for f in _contract()["feeds"]}
    assert "blog:jack-clark.net" in ids
    assert not any("importai" in i for i in ids)


def test_dropbox_is_recorded_as_checked_and_rejected():
    """A rejection nobody wrote down gets re-litigated every quarter."""
    text = SOURCES_YAML.read_text(encoding="utf-8")
    assert "dropbox.tech" in text
    assert "cumulative" in text


def test_every_seeded_row_carries_provenance():
    """Item 20's shape. Without it a discovered feed inherits a vetted ruling."""
    contract = _contract()
    for row in (*contract["sources"], *contract["feeds"]):
        assert row.get("provenance") == "seed", row["id"]


def test_every_feed_dates_its_measurements():
    """A class ruling on a stale robots check is a placeholder with a date.

    ⚠ WAS `== REVIEWED_ON`, AND THAT WAS THE WRONG ASSERTION ONCE A SECOND
      DATE EXISTED. Feeds are now measured on the day they are seated - three
      dates across eighteen rows - so equality against one day would force a
      re-measurement of every feed on every pass, which is the opposite of
      what this test wants. What it actually wants is that no row's evidence
      has gone stale, which is what the GATE enforces, so it is asserted here
      the same way: against the ruling's own `evidence_valid_days`.
    """
    contract = load_sources()
    today = date.today()
    for feed in _contract()["feeds"]:
        ruling = contract.rulings[feed["terms_ruling"]]
        horizon = timedelta(days=ruling.evidence_valid_days)
        for block in ("terms_evidence", "measured"):
            checked = feed[block]["checked_on"]
            assert isinstance(checked, date), f"{feed['id']}.{block}"
            assert checked <= today, f"{feed['id']}.{block} is dated ahead"
            # ONLY THE TERMS EVIDENCE EXPIRES (2026-11-13). The gate refuses
            # stale `terms_evidence` and never reads `measured`, which is the
            # feed's dated SHAPE (entries, span, bylines) - a description, not
            # a permission. Holding it to the terms horizon turned this test,
            # and main's CI, red on day 91 without any rule having lapsed, and
            # re-dating it without re-measuring every field would record a
            # measurement nobody made (rule 6). It stays dated (rule 11).
            if block != "terms_evidence":
                continue
            assert today - checked <= horizon, (
                f"{feed['id']}.{block} checked {checked}, which is older than "
                f"{ruling.id}'s evidence_valid_days of "
                f"{ruling.evidence_valid_days} days"
            )


def test_every_feed_records_the_mechanical_evidence():
    """robots status and code, both paths, paywall, feed type, date checked."""
    required = {
        "checked_on",
        "robots_status",
        "robots_http",
        "feed_path_allowed",
        "robots_allows_article_path",
        "paywall_observed",
        "login_required",
        "feed_type",
    }
    for feed in _contract()["feeds"]:
        assert required <= set(feed["terms_evidence"]), feed["id"]


def test_every_feed_names_a_declared_ruling():
    contract = load_sources()
    for feed in contract.feeds:
        assert feed["terms_ruling"] in contract.rulings, feed["id"]


def test_the_two_classes_split_self_hosted_from_platform_hosted():
    contract = load_sources()
    by_class = {}
    for feed in contract.feeds:
        ruling = contract.rulings[feed["terms_ruling"]]
        by_class.setdefault(ruling.klass, []).append(feed["id"])

    # Two until three Medium publications were seated on 2026-11-05 (#603).
    assert sorted(by_class["B"]) == [
        "blog:medium.com/airbnb-engineering",
        "blog:medium.com/google-developer-experts",
        "blog:medium.com/mongodb",
        "blog:medium.com/pinterest-engineering",
        "blog:netflixtechblog.com",
    ]
    # 7 until 2026-09-21, 16 after the re-review seated nine more, 17 when
    # Latent Space (self-hosted) was seated with the newsletters, 2026-10-26.
    assert len(by_class["A"]) == 17
    # Class C: newsletter platforms, feed only. Twenty-three on Substack, one on
    # beehiiv (eight on Substack until three *.substack.com feeds left
    # 2026-10-30; five until eighteen were seated on 2026-11-05, #599 and #601).
    assert len(by_class["C"]) == 24


def test_the_medium_ruling_is_feed_only_and_says_why():
    """Two independent grounds, and neither is "we got a 403 so we stopped"."""
    ruling = load_sources().rulings["blog-class-b-medium"]
    assert ruling.fetch_articles is False
    assert ruling.platform_host == "medium.com"
    assert "/*/*source=" in ruling.summary
    assert "403" in ruling.summary
    # The gate cannot see the robots rule, and saying so is the point.
    assert "urllib.robotparser" in ruling.summary


def test_the_medium_ruling_demonstrates_the_split_rather_than_asserting_it():
    """Measured on 2026-08-14: 37 identical rule lines, one templated Sitemap.

    The `License` line is *not* substituted — it reads medium.com from both
    hosts. A custom domain is a skin over one host's rules, which is the whole
    argument for reading the platform's document rather than the publisher's.
    """
    summary = load_sources().rulings["blog-class-b-medium"].summary
    assert "netflixtechblog.com/robots.txt" in summary
    assert "37 rule lines" in summary
    assert "https://medium.com/license.xml" in summary
    assert "Sitemap" in summary


def test_the_medium_feeds_record_the_refusal_rather_than_a_clean_bill():
    for feed_id in ("blog:netflixtechblog.com", "blog:medium.com/airbnb-engineering"):
        evidence = _feed(feed_id)["terms_evidence"]
        assert evidence["article_http"] == 403
        assert evidence["article_fetch_refused"] is True
        # Rule 6: a 403 page cannot show a paywall, so we do not claim it has none.
        assert evidence["paywall_observed"] == "unknown"


def test_the_two_medium_rows_DISAGREE_about_robots_and_that_is_the_point():
    """The split's whole reason, in one assertion.

    `article_path_allowed` was `false` on both rows and meant two different
    things: on Airbnb robots disallows the path; on Netflix robots PERMITS it
    and a Cloudflare 403 is the only refusal. The ruling says so in capitals
    and the old field could not, because one boolean cannot hold two facts.

    Same ruling, same 37 robots lines, OPPOSITE values - `Disallow:
    /*/*source=` needs two slashes and a custom domain serves `/<slug>`. The
    effect depends on the URL shape the DOMAIN serves, which is the ruling's
    per-domain paragraph and is the shape Substack has.
    """
    netflix = _feed("blog:netflixtechblog.com")["terms_evidence"]
    airbnb = _feed("blog:medium.com/airbnb-engineering")["terms_evidence"]

    assert netflix["robots_allows_article_path"] is True
    assert airbnb["robots_allows_article_path"] is False

    # And the fact they DO share is the one that refuses the fetch.
    assert netflix["article_fetch_refused"] is airbnb["article_fetch_refused"] is True


def test_the_class_a_ruling_carries_the_404_caveat_in_its_text():
    """In the ruling, not a footnote — it is the reasoning, not a remark."""
    summary = load_sources().rulings["blog-class-a-self-hosted"].summary
    assert "404" in summary
    assert "no crawl rules" in summary
    assert "engineering.grab.com" in summary
    assert "dropbox.tech" in summary


def test_thorstenball_is_the_live_404_case():
    """Was grab's test. engineering.grab.com published a robots.txt between
    2026-08-14 and the 2026-11-13 re-measurement, so the live 404 case is now
    thorstenball.com (measured 2026-09-21, still 404 on 2026-12-07), the other
    feed in that position."""
    evidence = _feed("blog:thorstenball.com")["terms_evidence"]
    assert evidence["robots_status"] == "no-rules"
    assert evidence["robots_http"] == 404


def test_grab_now_has_rules_and_still_allows_us():
    evidence = _feed("blog:engineering.grab.com")["terms_evidence"]
    assert evidence["robots_status"] == "rules" and evidence["robots_http"] == 200
    assert evidence["feed_path_allowed"] and evidence["robots_allows_article_path"]


def test_team_bylined_feeds_collapse_to_one_voice_not_zero():
    """Engineer 2's ruling. Reading a team blog as no voice loses the evidence."""
    for feed_id in (
        "blog:netflixtechblog.com",
        "blog:engineering.atspotify.com",
        "blog:engineering.grab.com",
    ):
        measured = _feed(feed_id)["measured"]
        assert measured["byline_source"] == "team"
        assert measured["resolves_to_voices"] == 1


def test_simon_willison_passes_on_the_declared_fact():
    measured = _feed("blog:simonwillison.net")["measured"]
    assert measured["byline_source"] == "feed_declared"
    assert measured["declared_author"] == "Simon Willison"
    assert measured["entry_bylines_present"] == 0  # nothing dissents
    assert measured["resolves_to_voices"] == 1


def test_a_feed_with_no_byline_and_no_org_stays_unresolved():
    """rule 6. Inferring the author from the domain manufactures the byline."""
    measured = _feed("blog:vickiboykis.com")["measured"]
    assert measured["byline_source"] == "none"
    assert measured["declared_author"] is None
    assert measured["resolves_to_voices"] is None


def test_the_entry_byline_beats_the_declaration():
    """hamel.dev declares nothing and its entries name two people, not one."""
    measured = _feed("blog:hamel.dev")["measured"]
    assert measured["byline_source"] == "entry"
    assert measured["distinct_entry_bylines"] == 2
    assert measured["resolves_to_voices"] == 2


def test_every_feed_becomes_a_source_row():
    """Seeded in contract/, ordinary rows at runtime — seed_models' pattern."""
    contract = load_sources()
    rows = {row["id"]: row for row in contract.source_rows()}
    assert len(rows) == 57  # eleven platforms + forty-six feeds; 56 until
    #                        Instagram was added 2026-11-25. 53 from
    #                        2026-11-05 until three Medium publications were
    #                        seated later that day (#603). 35 from
    #                        2026-10-30 until eighteen Substack newsletters were
    #                        seated on 2026-11-05; 38 until
    #                        three *.substack.com feeds left 2026-10-30. 12 before
    #                        2026-09-08, 14 after arXiv and X, 17 after dev.to
    #                        / HN / Hugging Face, 26 after the 2026-09-21
    #                        class A re-review seated nine blogs, 36 after the
    #                        2026-10-26 newsletters, 37 with the Google AI forum,
    #                        38 with Bluesky.
    assert rows["blog:simonwillison.net"]["provenance"] == "seed"
    # Re-measured 2026-12-07 (was 2026-11-13); the row carries the evidence date,
    # not the ruling's.
    assert rows["blog:simonwillison.net"]["terms_checked_on"] == date(2026, 12, 7)
    assert all(row["base_trust"] for row in rows.values())


# ── the gate ──────────────────────────────────────────────────────────────


def test_a_source_naming_no_ruling_is_refused():
    """The property `reddit` used to demonstrate, on a row that cannot age out.

    `reddit` named no ruling until 2026-08-18 and was the example here. It now
    names `reddit-via-rapidapi`, so the example moved to a synthetic row and the
    Reddit-specific assertions live in `tests/test_reddit_terms_gate.py`.
    """
    contract = load_sources()
    unruled = {"id": "no-ruling-anywhere", "platform": "blog"}

    with pytest.raises(TermsNotReviewedError) as excinfo:
        assert_terms_reviewed(
            [unruled], rulings=contract.rulings, observations={}, today=REVIEWED_ON
        )
    assert "names no terms ruling" in str(excinfo.value)


def test_reddit_now_names_a_ruling_and_it_constrains_rather_than_clears():
    """The replacement for the block-forever assertion.

    A ruling that permitted everything would pass this file and be a worse
    outcome than the refusal it replaced, so what is asserted is the CONSTRAINT:
    the permission is conditional on a basis, and the basis is live-checked.
    """
    contract = load_sources()
    reddit = next(s for s in contract.platforms if s["id"] == "reddit")
    assert reddit["terms_ruling"] == "reddit-via-rapidapi"

    ruling = contract.rulings["reddit-via-rapidapi"]
    assert ruling.basis == "public-derived-publication"
    assert ruling.live_preconditions["use_basis"] == ["public-derived-publication"]

    with pytest.raises(TermsNotReviewedError):
        assert_terms_reviewed(
            [reddit],
            rulings=contract.rulings,
            observations={"reddit": {"use_basis": "not-internal (ENVIRONMENT=production)"}},
            today=REVIEWED_ON,
        )


def test_every_seeded_feed_passes_when_the_run_observes_what_was_recorded():
    """The state this commit is claiming: nine feeds cleared to harvest."""
    contract = load_sources()
    observations = {f["id"]: _observations(f) for f in contract.feeds}
    assert_terms_reviewed(
        contract.feeds,
        rulings=contract.rulings,
        observations=observations,
        today=REVIEWED_ON,
    )


def test_every_platform_naming_the_basis_stands_or_falls_together():
    """⚠ THIS TEST USED TO ASSERT THE BUG.

    It was `test_github_and_blogs_pass_and_reddit_does_not`, and it passed
    because only THREE of the eight rulings naming `internal-development-only`
    listed it as a live precondition. So the same run refused Reddit and cleared
    blogs under the identical sentence, and this test called that correct.

    Measured 2026-09-14 on the hosted backend: Reddit, arXiv and X refused;
    dev.to harvested 60 items. Nothing about dev.to's ruling permitted more than
    Reddit's - it simply did not check.

    Now all eight enforce it, so the property is consistency: with the
    undertaking observed they all pass; without it they all refuse. GitHub is
    the control - `github-api-terms` names NO basis, because it rests on an
    actual terms reading rather than on who can reach us, so it is unaffected
    either way.
    """
    contract = load_sources()

    observed = {s["id"]: _observations(s) for s in contract.platforms}
    assert_terms_reviewed(
        contract.platforms, rulings=contract.rulings,
        observations=observed, today=REVIEWED_ON,
    )

    # Drop the basis observation and every ruling that NAMES one must refuse.
    without = {
        sid: {k: v for k, v in obs.items() if k != "use_basis"}
        for sid, obs in observed.items()
    }
    with pytest.raises(TermsNotReviewedError) as excinfo:
        assert_terms_reviewed(
            contract.platforms, rulings=contract.rulings,
            observations=without, today=REVIEWED_ON,
        )
    message = str(excinfo.value)
    on_the_basis = {
        s["id"] for s in contract.platforms
        if (r := contract.rulings.get(s.get("terms_ruling"))) and r.basis
    }
    assert on_the_basis, "no platform rests on a basis - the fixture moved"
    for source_id in on_the_basis:
        assert source_id in message, (
            f"{source_id} rests on a basis and did not refuse when the basis "
            f"was not observed. That is the eight-declare-three-enforce gap."
        )
    assert "github" not in message, (
        "github-api-terms names no basis - it rests on a terms reading, and "
        "must be unaffected by the undertaking"
    )


def test_a_ruling_that_expired_stops_the_run():
    """The October failure, which the marker check could never have caught."""
    contract = load_sources()
    feed = _feed("blog:simonwillison.net")
    ruling = contract.rulings[feed["terms_ruling"]]
    a_day_late = ruling.expires_on() + timedelta(days=1)

    with pytest.raises(TermsNotReviewedError, match="expired") as excinfo:
        assert_terms_reviewed(
            [feed],
            rulings=contract.rulings,
            observations={feed["id"]: _observations(feed)},
            today=a_day_late,
        )
    assert "Re-read the terms rather than extending the date" in str(excinfo.value)


def test_evidence_that_went_stale_stops_the_run_even_under_a_fresh_ruling():
    """The ruling reads a document; the evidence measures a host. Both age."""
    contract = load_sources()
    feed = dict(_feed("blog:engineering.grab.com"))
    feed["terms_evidence"] = {**feed["terms_evidence"], "checked_on": date(2025, 1, 1)}

    with pytest.raises(TermsNotReviewedError, match="stale") as excinfo:
        assert_terms_reviewed(
            [feed],
            rulings=contract.rulings,
            observations={feed["id"]: _observations(feed)},
            today=REVIEWED_ON,
        )
    assert "Re-check robots.txt" in str(excinfo.value)


def test_undated_evidence_is_refused():
    contract = load_sources()
    feed = dict(_feed("blog:hamel.dev"))
    feed["terms_evidence"] = {
        k: v for k, v in feed["terms_evidence"].items() if k != "checked_on"
    }
    with pytest.raises(TermsNotReviewedError, match="no date"):
        assert_terms_reviewed(
            [feed],
            rulings=contract.rulings,
            observations={feed["id"]: _observations(feed)},
            today=REVIEWED_ON,
        )


def test_a_precondition_nobody_observed_is_not_a_precondition_that_passed():
    """Rule 6, at the gate. An empty observation set must not read as consent."""
    contract = load_sources()
    feed = _feed("blog:slack.engineering")
    with pytest.raises(TermsNotReviewedError, match="observed nothing"):
        assert_terms_reviewed(
            [feed], rulings=contract.rulings, observations={}, today=REVIEWED_ON
        )


def test_a_host_that_changed_its_mind_stops_the_run_the_same_night():
    """robots is re-read every run, so `Disallow: /` is obeyed immediately."""
    contract = load_sources()
    feed = _feed("blog:vickiboykis.com")
    observed = _observations(feed, allowed=False)

    with pytest.raises(TermsNotReviewedError, match="feed_path_allowed"):
        assert_terms_reviewed(
            [feed],
            rulings=contract.rulings,
            observations={feed["id"]: observed},
            today=REVIEWED_ON,
        )


def test_a_robots_refusal_stops_the_run():
    """`refused` is a 401/403 on robots.txt — not one of the accepted statuses."""
    contract = load_sources()
    feed = _feed("blog:jxnl.co")
    observed = {**_observations(feed), "robots_status": "refused"}

    with pytest.raises(TermsNotReviewedError, match="robots_status"):
        assert_terms_reviewed(
            [feed],
            rulings=contract.rulings,
            observations={feed["id"]: observed},
            today=REVIEWED_ON,
        )


def test_recorded_evidence_the_ruling_asks_for_and_the_source_lacks():
    contract = load_sources()
    feed = dict(_feed("blog:slack.engineering"))
    feed["terms_evidence"] = {
        k: v for k, v in feed["terms_evidence"].items() if k != "paywall_observed"
    }
    with pytest.raises(TermsNotReviewedError, match="paywall_observed"):
        assert_terms_reviewed(
            [feed],
            rulings=contract.rulings,
            observations={feed["id"]: _observations(feed)},
            today=REVIEWED_ON,
        )


def test_an_unknown_ruling_id_is_refused_and_lists_the_known_ones():
    contract = load_sources()
    row = {
        "id": "blog:example.com",
        "endpoint": "https://example.com/feed",
        "tos_notes": "Class A, obviously.",
        "terms_ruling": "class-a",  # nearly right, which is the dangerous kind
        "terms_evidence": {"checked_on": REVIEWED_ON},
    }
    with pytest.raises(TermsNotReviewedError, match="nothing declares"):
        assert_terms_reviewed(
            [row], rulings=contract.rulings, observations={}, today=REVIEWED_ON
        )


def test_a_row_naming_a_ruling_while_still_carrying_the_marker_contradicts_itself():
    contract = load_sources()
    row = {
        "id": "blog:example.com",
        "endpoint": "https://example.com/feed",
        "tos_notes": "REVIEW REQUIRED before first harvest.",
        "terms_ruling": "blog-class-a-self-hosted",
        "terms_evidence": {
            "checked_on": REVIEWED_ON,
            "robots_status": "rules",
            "robots_allows_article_path": True,
            "paywall_observed": False,
            "login_required": False,
        },
    }
    with pytest.raises(TermsNotReviewedError, match="One of the two is wrong"):
        assert_terms_reviewed(
            [row],
            rulings=contract.rulings,
            observations={row["id"]: _observations(row)},
            today=REVIEWED_ON,
        )


def test_a_discovered_feed_is_gated_exactly_like_a_seeded_one():
    """The point of provenance: it labels the row, it does not excuse it."""
    contract = load_sources()
    discovered = {
        "id": "blog:example.com",
        "platform": "blog",
        "endpoint": "https://example.com/feed",
        "base_trust": 0.90,
        "provenance": "discovered",
        "tos_notes": "Class A, checked on discovery.",
        "terms_ruling": "blog-class-a-self-hosted",
        "terms_evidence": {
            "checked_on": REVIEWED_ON,
            "robots_status": "rules",
            "robots_allows_article_path": True,
            "paywall_observed": False,
            "login_required": False,
            # The class A ruling now conditions on this, so a discovered feed
            # has to record it too — which is the point the test is making. A
            # feed that arrived by a link answers the same questions as a
            # seeded one, including "has anybody read the terms" (answer: no).
            "terms_document_read": False,
        },
    }
    assert_terms_reviewed(
        [discovered],
        rulings=contract.rulings,
        observations={discovered["id"]: _observations(discovered)},
        today=REVIEWED_ON,
    )

    # ... and the same row with nothing measured underneath it does not pass.
    bare = {**discovered, "terms_evidence": {"checked_on": REVIEWED_ON}}
    with pytest.raises(TermsNotReviewedError, match="Absent is not acceptable"):
        assert_terms_reviewed(
            [bare],
            rulings=contract.rulings,
            observations={bare["id"]: _observations(bare)},
            today=REVIEWED_ON,
        )


def test_the_refusal_cites_the_requirement():
    contract = load_sources()
    reddit = next(s for s in contract.platforms if s["id"] == "reddit")
    with pytest.raises(TermsNotReviewedError, match="NFR-5"):
        assert_terms_reviewed(
            [reddit], rulings=contract.rulings, observations={}, today=REVIEWED_ON
        )


def test_one_unreviewed_source_blocks_the_run():
    """Fails closed. Eight good feeds do not excuse the ninth."""
    contract = load_sources()
    feeds = list(contract.feeds)
    observations = {f["id"]: _observations(f) for f in feeds}
    observations[feeds[-1]["id"]] = {}  # the run observed nothing for this one

    with pytest.raises(TermsNotReviewedError) as excinfo:
        assert_terms_reviewed(
            feeds,
            rulings=contract.rulings,
            observations=observations,
            today=REVIEWED_ON,
        )
    message = str(excinfo.value)
    assert feeds[-1]["id"] in message
    assert feeds[0]["id"] not in message


def test_it_accepts_objects_as_well_as_mappings():
    """The loader may hand it rows or dataclasses; neither should surprise it."""

    class Row:
        id = "blogs"
        tos_notes = "..."
        terms_ruling = None

    with pytest.raises(TermsNotReviewedError, match="blogs"):
        assert_terms_reviewed([Row()], observations={}, today=REVIEWED_ON)


def test_no_sources_is_not_a_failure():
    assert_terms_reviewed([], observations={}, today=REVIEWED_ON)


# ── the loader ────────────────────────────────────────────────────────────


def test_a_ruling_with_no_expiry_is_rejected_at_load():
    """An undated ruling is a placeholder that learned to spell."""
    with pytest.raises(SourcesContractError, match="review date and an expiry"):
        parse_sources(
            {
                "terms_rulings": [
                    {"id": "class-a", "summary": "trust me", "reviewed_on": REVIEWED_ON}
                ]
            }
        )


def test_ruling_for_resolves_a_source_to_its_ruling():
    contract = load_sources()
    feed = _feed("blog:netflixtechblog.com")
    assert ruling_for(feed, rulings=contract.rulings).id == "blog-class-b-medium"
    assert ruling_for({"terms_ruling": None}, rulings=contract.rulings) is None


def test_the_marker_lives_in_the_contract_file():
    """The assertion default and the YAML must not drift apart."""
    assert _contract()["review_marker"] == "REVIEW REQUIRED"
