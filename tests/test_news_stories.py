"""The public News page's grouping and community match (judge/news_stories.py).

Pure functions only - no database. What these pin are the failures measured on
2026-11-29 (docs/measurements/news-story-grouping-2026-11-29.md): a name
grouping unrelated interviews, chains through a common word, single headlines
matching noise, and Reddit / X text leaving the module outside an embed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from judge import news_stories as ns

ROOT = Path(__file__).resolve().parents[1]

T0 = datetime(2026, 11, 23, 20, 0, tzinfo=UTC)


def _rules(**over):
    r = ns.rules()
    return r | over


def _item(title, *, src="verge_ai", hours=0.0, models=()):
    return {"title": title, "source_key": src, "at": T0 + timedelta(hours=hours),
            "models": set(models), "title_models": set(models)}


def _df(*titles):
    r = ns.rules()
    return Counter(w for t in titles for w in ns.content_words(t, r["stop_words"]))


def _dfp(*titles):
    r = ns.rules()
    return Counter(p for t in titles for p in ns.pairs(ns.words(t), r["stop_words"]))


# ── the contract ─────────────────────────────────────────────────────────────

def test_the_contract_block_loads_and_every_key_is_required():
    r = ns.rules()
    assert r["group_window_hours"] > 0 and "ai" in r["stop_words"]
    raw = ns.news._contract()
    broken = dict(raw["stories"])
    del broken["min_shared"]
    with pytest.raises(ValueError, match="min_shared"):
        ns.rules(raw | {"stories": broken})
    com = dict(raw["stories"]["community"])
    del com["max_shown"]
    with pytest.raises(ValueError, match="max_shown"):
        ns.rules(raw | {"stories": raw["stories"] | {"community": com}})


def _story(key, coverage, first_at, sources=1):
    return {"key": key, "title": key, "lead_source": "S", "lead_url": "https://e.x/" + key,
            "first_at": first_at, "sources": sources, "coverage": coverage}


def test_blindspot_models_are_the_reported_ones_no_headline_names():
    """Engineers' side against the headlines' side: over the threshold AND named
    by no headline, most reported first; each list says its denominator."""
    r = _rules(blindspot_min_reports=10, blindspot_max=2, labs_only_max=5)
    reports = {
        "a/one": {"positive": 8, "negative": 6, "neutral": 1},   # 15, unnamed
        "a/two": {"positive": 20, "negative": 0, "neutral": 0},  # 20, named
        "a/three": {"positive": 5, "negative": 5, "neutral": 2},  # 12, unnamed
        "a/four": {"positive": 3, "negative": 2, "neutral": 0},  # 5, under
        "a/five": {"positive": 9, "negative": 2, "neutral": 0},  # 11, unnamed, past max
    }
    out = ns.blindspots(reports, {"a/two"}, set(reports), [], r)
    assert [m["id"] for m in out["engineers"]] == ["a/one", "a/three"]
    assert out["engineers_total"] == 3 and out["models_over_min"] == 4
    assert out["models_reported"] == 5 and out["min_reports"] == 10


def test_labs_only_means_a_lab_said_it_and_no_news_site_or_writer_did():
    """Release notes alone are not a blindspot (measured 2026-12-02: they were
    llama.cpp build numbers); a lab's post beside its own release notes is."""
    r = _rules(blindspot_min_reports=10, blindspot_max=2, labs_only_max=5)
    stories = [
        _story("vendor-old", {"vendor": 1}, "2026-12-01T00:00:00+00:00"),
        _story("vendor-new", {"vendor": 1, "release": 1}, "2026-12-02T00:00:00+00:00", 2),
        _story("press", {"press": 1}, "2026-12-02T01:00:00+00:00"),
        _story("vendor-and-writer", {"vendor": 1, "newsletter": 1}, "2026-12-02T02:00:00+00:00", 2),
        _story("other-only", {"other": 1}, "2026-12-02T03:00:00+00:00"),
        _story("release-only", {"release": 1}, "2026-12-02T04:00:00+00:00"),
    ]
    out = ns.blindspots({}, set(), set(), stories, r)
    assert [s["key"] for s in out["labs_only"]] == ["vendor-new", "vendor-old"]
    assert out["labs_only_total"] == 2 and out["stories_total"] == 6
    assert out["engineers"] == [] and out["engineers_total"] == 0


def test_a_roundup_naming_more_than_max_models_counts_every_model_as_named():
    """#709 review, point 1: the per-headline cap is what a story SHOWS, never
    what Blindspots reads. A brief naming eight models with max_models 6 keeps
    six for the story and all eight for "named"; none of the eight reaches the
    "no headline names it" list."""
    ids = [f"lab/model-{n}" for n in range(1, 9)]
    names = {f"model {n}": cid for n, cid in enumerate(ids, 1)}
    pattern = ns.news.name_pattern(names)
    brief = "This week: " + ", ".join(f"Model {n}" for n in range(1, 9)) + "."
    title_m, shown, named = ns.headline_models("A roundup of releases", brief, names,
                                               pattern, 6)
    assert title_m == [] and shown == ids[:6] and named == ids
    items = [{"named_models": named}]
    assert ns.named_anywhere(items) == set(ids)
    reports = {cid: {"positive": 30, "negative": 0, "neutral": 0} for cid in ids}
    out = ns.blindspots(reports, ns.named_anywhere(items), set(ids), [],
                        _rules(blindspot_min_reports=10, blindspot_max=8, labs_only_max=5))
    assert out["engineers"] == [] and out["models_over_min"] == 8


def test_a_model_the_matcher_cannot_name_is_held_out_not_a_blindspot():
    """#709 review, point 2: a model with no version-numbered name (Claude
    Code) can never be "named", so listing it would claim something about the
    press that the matcher cannot know. It is held out and listed apart, and
    still counted among the models over the threshold (rule 6: said, not
    dropped)."""
    reports = {"lab/product": {"positive": 40, "negative": 0, "neutral": 0},
               "lab/model-1": {"positive": 30, "negative": 0, "neutral": 0}}
    out = ns.blindspots(reports, set(), {"lab/model-1"}, [],
                        _rules(blindspot_min_reports=10, blindspot_max=5, labs_only_max=5))
    assert [m["id"] for m in out["engineers"]] == ["lab/model-1"]
    assert out["unreadable"] == [{"id": "lab/product"}]
    assert out["engineers_total"] == 1 and out["models_over_min"] == 2


def test_the_blindspot_settings_are_required():
    raw = ns.news._contract()
    for key in ("blindspot_min_reports", "blindspot_max", "labs_only_max",
                "pair_title_max", "pair_min_words", "discussed_min"):
        broken = dict(raw["stories"])
        del broken[key]
        with pytest.raises(ValueError, match=key):
            ns.rules(raw | {"stories": broken})


def test_every_source_group_has_a_coverage_kind():
    """A group with no kind counts as "other" on the page (rule 6) - fine, but a
    group added without one should be a decision, not an accident."""
    raw = ns.news._contract()
    groups = {s["group"] for s in raw["sources"]}
    assert groups <= set(raw["stories"]["coverage_kinds"])


# ── words ────────────────────────────────────────────────────────────────────

def test_a_non_breaking_hyphen_is_the_same_word():
    assert ns.words("GPT‑6.2 Astra") == ns.words("GPT-6.2 Astra") == ["gpt-6.2", "astra"]


def test_a_two_word_name_is_one_run():
    order = ns.words("Sam Altman says he wants more RAM")
    assert ns.runs(order, {"sam", "altman"}) == 1
    assert ns.runs(order, {"sam", "ram"}) == 2


# ── grouping ─────────────────────────────────────────────────────────────────

def test_one_launch_covered_by_four_outlets_is_one_story():
    titles = ["Claude AI can review pull requests and ship fixes on its own now",
              "Anthropic's Claude Ship lets Claude approve routine pull requests",
              "Anthropic launches Claude Ship, letting AI agents review, fix, and approve code",
              "Anthropic Launches Claude Ship for GitHub Pull Request Review and Fixes"]
    items = [_item(t, src=f"s{i}", hours=i) for i, t in enumerate(titles)]
    stories = ns.group(items, df_titles=_df(*titles), df_pairs=_dfp(*titles), r=_rules())
    assert len(stories) == 1 and len(stories[0]) == 4


def test_a_shared_name_alone_does_not_group_two_interviews():
    """Measured: "Sam Altman" grouped five unrelated interviews."""
    a = "Sam Altman on Nvidia without Jensen Huang: the industry will be fine"
    b = "Sam Altman says he wants everyone to have a lot of RAM"
    stories = ns.group([_item(a, src="techcrunch_ai"), _item(b, hours=2)],
                       df_titles=_df(a, b), df_pairs=_dfp(a, b), r=_rules())
    assert len(stories) == 2


def test_a_headline_joins_the_lead_never_a_chain_through_another_member():
    """A~B and B~C must not make A~C: C shares words with B only."""
    lead = "Tidal will ban AI-generated music tracks"
    b = "Tidal ban on AI-generated tracks hits music labels and streaming royalties"
    c = "Streaming royalties and music labels: a guide to the new rules"
    items = [_item(lead, src="a"), _item(b, src="b", hours=1), _item(c, src="c", hours=2)]
    stories = ns.group(items, df_titles=_df(lead, b, c), df_pairs=_dfp(lead, b, c), r=_rules())
    assert [len(s) for s in stories] == [2, 1]


def test_a_headline_older_than_the_window_starts_its_own_story():
    a = "OpenAI and Cisco introduce Shirudo runtime"
    b = "OpenAI and Cisco release Shirudo runtime for agents"
    hours = ns.rules()["group_window_hours"] + 1
    stories = ns.group([_item(a, src="a"), _item(b, src="b", hours=hours)],
                       df_titles=_df(a, b), df_pairs=_dfp(a, b), r=_rules())
    assert len(stories) == 2


def _common(df_titles, *common):
    """The counts with these words common on the whole board (over the limit)."""
    return df_titles | Counter({w: ns.rules()["rare_title_max"] + 1 for w in common})


def test_two_headlines_join_on_a_rare_pair_of_common_words():
    """The Gemini code theft, 2026-12-30: "gemini", "code" and "google" are common
    words, so the two headlines shared one rare word and stayed apart. "gemini
    code" side by side is rare, and names the event."""
    a = "Gemini code stolen, pass@k effectiveness, predictions for 2027"
    b = "Google says Gemini 4 code was stolen. It hasn't said whether the weights were, too."
    items = [_item(a, src="tldr_ai"), _item(b, src="thenewstack", hours=13)]
    df = _common(_df(a, b), "gemini", "code", "google")

    def stories(df_pairs):
        return ns.group([dict(i) for i in items], df_titles=df, df_pairs=df_pairs, r=_rules())
    assert len(stories(_dfp(a, b))) == 1
    # The same pair in many headlines says nothing about this event.
    often = _dfp(a, b) | Counter({"gemini code": ns.rules()["pair_title_max"] + 1})
    assert len(stories(often)) == 2


def test_a_rare_pair_alone_is_not_enough():
    """A name is a pair too: with nothing else in common, two headlines stay apart."""
    a = "Ada Lovelace joins the board of a chip maker"
    b = "What Ada Lovelace reads before breakfast"
    stories = ns.group([_item(a, src="a"), _item(b, src="b", hours=1)],
                       df_titles=_df(a, b), df_pairs=_dfp(a, b), r=_rules())
    assert len(stories) == 2


def test_a_quiet_window_is_filled_with_one_source_stories_engineers_report_on():
    """web/src/news/edition.js `oneSourceFill`, run through node."""
    node = shutil.which("node")
    if node is None:
        pytest.fail("node is required to run web/src/news/edition.js")  # not a skip: CI has it
    run = subprocess.run([node, str(ROOT / "tests" / "js" / "news_quiet_week.mjs")],
                         capture_output=True, text=True, encoding="utf-8", cwd=ROOT, check=False)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    # One widely carried story, room for two: most reports first, newest on a tie,
    # never a story with no reports, never the widely carried one again.
    assert out["quiet"] == ["many", "tie-new"]
    assert out["roomy"] == ["many", "tie-new", "tie-old"]
    assert out["busy"] == [] and out["old_backend"] == []


# ── the community match ──────────────────────────────────────────────────────

def _post(text, *, hours=1.0, platform="x", models=()):
    r = ns.rules()
    order = ns.words(text)
    return {"at": T0 + timedelta(hours=hours), "platform": platform, "_words": set(order),
            "_pairs": ns.pairs(order, r["stop_words"]), "models": set(models)}


def _match(story, posts, **kw):
    r = ns.rules()
    stop = r["stop_words"]
    titles = [it["title"] for it in story]
    df_titles = _df(*titles)
    ns.group(story, df_titles=df_titles, df_pairs=_dfp(*titles), r=r)  # fills _order / _rare
    df_pairs = Counter(p for t in titles for p in ns.pairs(ns.words(t), stop))
    sig_w, sig_p = ns.signature(story, stop, df_titles, df_pairs, r)
    df_posts = Counter(w for p in posts for w in p["_words"])
    df_post_pairs = Counter(x for p in posts for x in p["_pairs"])
    return ns.match_posts(story, posts, sig_words=sig_w, sig_pairs=sig_p, df_titles=df_titles,
                          df_posts=df_posts, df_post_pairs=df_post_pairs,
                          n_posts=max(len(posts), 10000), r=r | kw)


def test_a_post_cut_to_the_signatures_words_matches_exactly_as_the_whole_post():
    """2026-12-08: `stories_view` keeps, per post, only the words and pairs some
    story's signature holds (the memory fix: whole posts' pairs were most of a
    1 GB peak). `match_posts` only reads a post through a signature, so the
    strong / loose / naming tiers must be the same either way."""
    r = ns.rules()
    stop = r["stop_words"]
    story = [_item("Anthropic launches Claude Ship to review pull requests", src="a"),
             _item("Claude Ship reviews pull requests and approves fixes", src="b", hours=1)]
    texts = ["Tried Claude Ship today: it reviews pull requests in our repo",
             "Claude Ship approves fixes nobody asked for",
             "Pull requests pile up while we review by hand",
             "Our team reviews code by hand",
             "A ship arrived in the harbour today"]
    titles = [it["title"] for it in story]
    df_titles = _df(*titles)
    ns.group(story, df_titles=df_titles, df_pairs=_dfp(*titles), r=r)
    df_pairs = Counter(p for t in titles for p in ns.pairs(ns.words(t), stop))
    sig_w, sig_p = ns.signature(story, stop, df_titles, df_pairs, r)

    def run(posts):
        return ns.match_posts(
            story, posts, sig_words=sig_w, sig_pairs=sig_p, df_titles=df_titles,
            df_posts=Counter(w for p in posts for w in p["_words"]),
            df_post_pairs=Counter(x for p in posts for x in p["_pairs"]),
            n_posts=10000, r=r)

    whole = [_post(t) | {"id": i} for i, t in enumerate(texts)]
    cut = [p | {"_words": p["_words"] & sig_w, "_pairs": p["_pairs"] & sig_p} for p in whole]
    assert any(len(p["_words"]) > len(q["_words"]) for p, q in zip(whole, cut, strict=True))
    ids = [[p["id"] for p in tier] for tier in run(whole)]
    assert ids == [[p["id"] for p in tier] for tier in run(cut)]
    assert ids[0], "the case exercises a strong match"


def test_a_post_using_two_of_the_storys_shared_phrases_is_shown():
    story = [_item("Anthropic launches Claude Ship to review pull requests", src="a"),
             _item("Claude Ship reviews pull requests and approves fixes", src="b", hours=1)]
    on = _post("Tried Claude Ship today: it reviews pull requests in our repo")
    off = _post("Our team reviews code by hand")
    strong, loose, naming = _match(story, [on, off])
    assert strong == [on] and not loose and not naming


def test_a_single_headline_gets_no_word_match_only_its_model():
    """Measured: every word rule tried matched noise for a one-headline story."""
    story = [_item("Google's AI agents cut quantum computing costs", src="a", models={"g/m1"})]
    words_only = _post("quantum computing costs are falling, AI agents everywhere")
    names_it = _post("trying g model one", models={"g/m1"})
    strong, loose, naming = _match(story, [words_only, names_it])
    assert strong == [] and loose == [] and naming == [names_it]


def test_a_post_outside_the_window_is_never_matched():
    story = [_item("Anthropic launches Claude Ship to review pull requests", src="a"),
             _item("Claude Ship reviews pull requests and approves fixes", src="b", hours=1)]
    late = _post("Claude Ship reviews pull requests", hours=24 * 30)
    strong, loose, naming = _match(story, [late])
    assert strong == loose == naming == []


def test_a_date_or_an_amount_is_not_a_rare_name():
    for w in ("2026-11-23", "20m", "$20m", "b12638", "0.40.20"):
        assert ns._NOT_A_NAME.fullmatch(w), w
    for w in ("shirudo", "glm-5.4", "tidal"):
        assert not ns._NOT_A_NAME.fullmatch(w), w


# ── the story's paragraph ────────────────────────────────────────────────────

def _h(src, summary):
    return {"source_label": src, "url": f"https://{src}.example/a", "summary": summary}


def test_the_paragraph_is_the_sources_own_sentences_repeats_dropped_each_credited():
    stop = ns.rules()["stop_words"]
    story = [
        _h("verge", "Anthropic launched Claude Ship today. It reviews and approves pull requests."),
        _h("tc", "Anthropic launched Claude Ship on Monday. Three agents review, fix and approve."),
    ]
    out = ns.brief(story, max_words=200, stop=stop)
    assert [p["source"] for p in out] == ["verge", "tc"]
    # tc's first sentence repeats verge's and is dropped; its second is kept whole.
    assert out[1]["text"] == "Three agents review, fix and approve."
    joined = " ".join(p["text"] for p in out)
    for sentence in ("Anthropic launched Claude Ship today.",
                     "It reviews and approves pull requests."):
        assert sentence in joined  # never reworded


def test_the_paragraph_stops_at_its_word_limit_on_a_whole_sentence():
    stop = ns.rules()["stop_words"]
    story = [_h("a", "One two three four five six alpha. Seven eight nine ten eleven beta.")]
    out = ns.brief(story, max_words=8, stop=stop)
    assert out == [{"source": "a", "url": "https://a.example/a",
                    "text": "One two three four five six alpha."}]


def test_a_sentence_about_another_event_is_left_out():
    """Measured 2026-11-30: a feed brief carried an FCC sentence into a story
    about state attorneys general."""
    stop = ns.rules()["stop_words"]
    story = [
        _h("tc", "State AGs challenged the plan to auction users' chats."),
        _h("verge", "The FCC authorized satellites for another company. Attorneys general "
                    "want to stop the chats sale."),
    ]
    out = ns.brief(story, max_words=200, stop=stop, anchor={"chats", "auction", "ags"})
    joined = " ".join(p["text"] for p in out)
    assert "FCC" not in joined and "stop the chats sale" in joined


def test_a_source_with_no_brief_adds_nothing():
    stop = ns.rules()["stop_words"]
    assert ns.brief([_h("a", None), _h("b", "")], max_words=100, stop=stop) == []


# ── what a shown post may carry ──────────────────────────────────────────────

TERMS = {"held": ("bluesky",), "embed_only": ("reddit", "x")}


def _p(platform, ext, *, title="A title", url="https://example.com/a"):
    return {"platform": platform, "external_id": ext, "title": title, "url": url}


def test_reddit_and_x_are_ids_only_never_text_or_url():
    # Made-up ids: no real post is named in this repository.
    r = ns.pointer(_p("reddit", "t3_abc123", url="https://www.reddit.com/r/x/comments/abc123/slug/"),
                   TERMS, may_show=lambda s: True)
    x = ns.pointer(_p("x", "1000000000000000001", url="https://x.com/someone/status/1"),
                   TERMS, may_show=lambda s: True)
    assert r == {"kind": "embed", "platform": "reddit", "post_id": "abc123"}
    assert x == {"kind": "embed", "platform": "x", "status_id": "1000000000000000001"}


def test_a_served_reddit_post_gets_only_its_own_full_address():
    """The short /comments/<id>/ form drew a blank embed (anooj, 2026-12-08), so a
    served page adds the post's full address; never another post's, never a
    look-alike host, never a comment's."""
    full = "https://www.reddit.com/r/x/comments/abc123/slug/"
    assert ns.reddit_address(full, "abc123") == full
    assert ns.reddit_address(full, "ABC123") == full
    assert ns.reddit_address(full, "zzz") is None
    assert ns.reddit_address("https://www.reddit.com/comments/abc123/", "abc123") is None
    assert ns.reddit_address("https://evil.example/r/x/comments/abc123/", "abc123") is None
    assert ns.reddit_address('https://www.reddit.com/r/x/comments/abc123/a"b/', "abc123") is None
    assert ns.reddit_address(None, "abc123") is None


class _Rows:
    """A stand-in connection: answers the table check, then the post lookup."""

    def __init__(self, rows, documents=()):
        self.rows, self.documents = rows, list(documents)

    def execute(self, sql, params=None):
        out = ([(True,)] if "to_regclass" in sql
               else self.documents if "FROM document" in sql else self.rows)
        return type("R", (), {"fetchone": lambda s: out[0], "fetchall": lambda s: out})()


def test_every_pointer_to_one_reddit_post_gets_its_address():
    """A report cites one post in its body AND its sources, and two reports can
    cite the same post. Keyed by id alone, only the last pointer got the address
    and the rest drew a blank box (19 of 21 on 2026-12-08)."""
    full = "https://www.reddit.com/r/x/comments/abc123/slug/"
    ptrs = [{"kind": "embed", "platform": "reddit", "post_id": "abc123"} for _ in range(3)]
    gone = {"kind": "embed", "platform": "reddit", "post_id": "zzz999"}
    ns.with_reddit_addresses(_Rows([("t3_abc123", full)]), [*ptrs, gone, None])
    assert [p.get("url") for p in ptrs] == [full, full, full]
    assert "url" not in gone   # a post no longer held keeps its id only


def test_an_evidence_feed_post_gets_its_address_from_the_harvested_document():
    """A report can cite a feed post, which is a `document`, not an Industry AI
    post (2 of 66 embeds on 2026-12-08). The document's own address is used
    only when it is the full address of exactly that post."""
    full = "https://www.reddit.com/r/x/comments/def456/slug/"
    feed = {"kind": "embed", "platform": "reddit", "post_id": "def456"}
    other = {"kind": "embed", "platform": "reddit", "post_id": "ghi789"}
    ns.with_reddit_addresses(
        _Rows([], documents=[("t3_def456", full),
                             ("t3_ghi789", "https://www.reddit.com/comments/ghi789/")]),
        [feed, other])
    assert feed["url"] == full
    assert "url" not in other   # a short address is not a full one


def test_a_reddit_comment_has_no_post_id_so_it_is_counted_not_shown():
    assert ns.pointer(_p("reddit", "t1_abc"), TERMS, may_show=lambda s: True) is None


def test_a_held_or_withheld_source_shows_nothing():
    assert ns.pointer(_p("bluesky", "at://x"), TERMS, may_show=lambda s: True) is None
    assert ns.pointer(_p("arxiv", "1"), TERMS, may_show=lambda s: False) is None


def test_another_source_shows_its_title_with_credit_and_an_https_link_or_nothing():
    hn = ns.pointer(_p("hackernews", "1", url="https://news.ycombinator.com/item?id=1"),
                    TERMS, may_show=lambda s: True)
    assert hn == {"kind": "link", "platform": "Hacker News", "title": "A title",
                  "url": "https://news.ycombinator.com/item?id=1"}
    assert ns.pointer(_p("hackernews", "1", url="http://insecure"), TERMS,
                      may_show=lambda s: True) is None
    assert ns.pointer(_p("devto", "1", title=""), TERMS, may_show=lambda s: True) is None
