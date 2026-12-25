"""contract/writer_habits.yaml through judge/writer_habits.py, and the news
check's "habits" part. No database: the list is a contract file and the checks
are plain text matching. The writing handover of 2026-12-22 (section 6J) asked
for these; the contract file records what each pattern matched on our stored
writing before it was listed."""

import copy

import pytest

from judge import news_reports as nr
from judge import writer_habits as wh
from tests.test_news_reports import GOOD, PACK, _parts


@pytest.mark.parametrize("title", [
    "Explainer: Google's new AI training opt-out",
    "Q&A: Google loosens its grip on Antigravity",
    "Feature: Haiku 5.5 read the news sensibly",
    "follow-up: the encryption scare is over",
    # A spine's name is a label too.
    "Timeline: one repo hid an attack",
    "Our call: a lead for review, not clearance",
    "Two sides: the vote and the bills",
])
def test_a_label_before_the_title_is_refused(title):
    assert wh.title_problems(title)


@pytest.mark.parametrize("title", [
    "Maintainers turned down about half of 296 AI-written pull requests",
    "How to move from GPT-6.1 Sol to GPT-6 Luna",
    "What is fine-tuning, and what does a tuned model inherit?",
    # A colon later in a title is not a label.
    "Codex and Claude Code side by side: the commands that differ",
    # A prefix that names the subject is not a label.
    "Data centres: a trade group reads the vote as living costs",
    "RAG: what retrieval does to a long context",
    # A subject that shares a word with the label list is not a label: the
    # pattern needs the listed word alone before the colon (#829 review, q2).
    "Reviews: AI code review turned down half of what passed",
    "Review of a coding agent's changes: what the logs showed",
    "Updates to Claude Code's settings: three that leak",
])
def test_a_title_that_starts_with_its_finding_passes(title):
    assert wh.title_problems(title) == []


@pytest.mark.parametrize("text", [
    "For anyone asking what is context engineering: it is choosing what goes in.",
    "Our advice for anyone asking how to make inference faster is simple.",
    "The tests are the wall they climb against. Hold that thought.",
    "Take the steelman first. The standard is short.",
    "Notice what changed. The curve's shape didn't move at all.",
    "Judge it by failure recovery\u2014not by one benchmark score.",
])
def test_the_listed_habits_are_refused_in_our_prose(text):
    assert wh.prose_problems(text)


@pytest.mark.parametrize("text", [
    # Measured and left out (the contract file says why): honest statements.
    "Why the slow call was slow is not recorded, so treat our reading as analysis.",
    "Fears spread that a paper, not yet published at the time, could break encryption.",
    # "notice" that is not a stage direction.
    "Teams did not notice the regression for a week.",
    # An en dash in a range is not a long dash.
    "Prices held from March\u2013May.",
])
def test_ordinary_sentences_pass(text):
    assert wh.prose_problems(text) == []


def test_a_sources_own_words_keep_their_punctuation():
    """«» marks a source's words in a blog post; its long dash is the source's."""
    quoted = "The release notes say «faster \u2014 and cheaper» and stop there."
    assert wh.prose_problems(quoted) == []
    assert wh.prose_problems("Our view\u2014plainly. «Quoted words»") != []


@pytest.mark.parametrize("text", [
    # The slop audit's tells (2026-12-23): turns announced, verdicts on our own
    # material, stock lines and stage directions.
    "Here's the catch: the cache expires after five minutes.",
    "Then came the reversal. The second run passed.",
    "The method is the useful part.",
    "What would settle it is a held-out test.",
    "Put the two side by side and the gap is plain.",
    "Every count comes with its denominator.",
])
def test_the_slop_audits_tells_are_refused(text):
    assert wh.prose_problems(text)


# A question the same paragraph answers: ADVICE, never a refusal (Parvathi,
# #853 review; writer_habits.yaml `advisory`).
@pytest.mark.parametrize("text", [
    "What is tokenization in LLMs? It splits text into pieces from a fixed vocabulary.",
    "So why did the run fail? The cache had expired.",
])
def test_a_question_the_paragraph_answers_is_advice_not_a_refusal(text):
    assert wh.advisory_problems(text)
    assert wh.prose_problems(text) == []


@pytest.mark.parametrize("text", [
    # A question standing alone: a heading, a Q&A subhead, a FAQ question.
    "What would a reviewer check first?",
    "Is GPT-6 Sol worth the price?",
    # A question later in a paragraph is not one that opens it.
    "The team asked one thing. Was it worth the price? The bill said yes.",
    # The words, used for something else.
    "The catch rate rose to 91% after the change.",
    "Nobody could settle the bill that month.",
])
def test_ordinary_questions_and_lookalikes_pass(text):
    assert wh.prose_problems(text) == []
    assert wh.advisory_problems(text) == []


def test_in_our_view_is_counted_over_the_whole_piece():
    once = ["In our view the cheaper model is enough.", "The bill fell by half."]
    assert wh.piece_problems(once) == []
    twice = ["In our view the cheaper model is enough.", "In our view the bill decides."]
    [problem] = wh.piece_problems(twice)
    assert problem.startswith("'in our view' more than once") and "(2 times; at most 1)" in problem
    # A source's own words are not ours.
    quoted = ["In our view the cheaper model is enough.", "One lead wrote «in our view, no»."]
    assert wh.piece_problems(quoted) == []


@pytest.mark.parametrize("bad", [
    [{"pattern": "x", "why": "y"}],                    # no max
    [{"pattern": "x", "why": "y", "max": -1}],
    [{"pattern": "x", "why": "y", "max": True}],       # a bool is not a count
    [{"pattern": "x", "max": 1}],                      # no why
    {"pattern": "x", "why": "y", "max": 1},            # not a list
])
def test_a_malformed_cap_raises(bad):
    import yaml

    raw = yaml.safe_load(wh.CONTRACT.read_text("utf-8"))
    raw["capped"] = bad
    with pytest.raises(ValueError):
        wh.load(raw)


def test_the_news_check_counts_in_our_view_over_the_report():
    r = copy.deepcopy(GOOD)
    r["body"][0]["p"] += " In our view that is enough."
    r["body"][-1]["p"] += " In our view it is not."
    habits = _parts(nr.check(r, PACK))["habits"]
    assert not habits["ok"]
    assert any(p.startswith("report: 'in our view' more than once") for p in habits["problems"])


def test_the_blog_check_counts_in_our_view_over_the_post():
    import generate_sample_blogs as g

    essay = {"title": "t", "sections": [{"heading": "h", "paragraphs": [
        "In our view the cheaper model is enough.", "In our view the bill decides."]}]}
    assert any(v.startswith("post: 'in our view' more than once") for v in g.check(essay, "", {}))


def test_the_news_check_reports_a_question_opener_as_advice_and_still_passes():
    r = copy.deepcopy(GOOD)
    ok_before = nr.check(r, PACK)["ok"]
    r["body"][0]["p"] = "Why did the run fail? " + r["body"][0]["p"]
    v = nr.check(r, PACK)
    assert v["ok"] == ok_before and _parts(v)["habits"]["ok"]
    assert any(a.startswith("body:1: a question the next sentence answers") for a in v["advice"])


def test_the_blog_check_records_a_question_opener_as_a_style_line():
    import generate_sample_blogs as g

    essay = {"title": "t", "sections": [{"heading": "h", "paragraphs": [
        "Why did the run fail? The cache had expired."]}]}
    hits = [v for v in g.check(essay, "", {}) if "a question the next sentence answers" in v]
    assert hits and all(g.is_style(v) for v in hits)


@pytest.mark.parametrize("key", ["title_label", "phrases", "long_dash", "advisory", "capped"])
def test_a_missing_block_raises_rather_than_checking_nothing(key):
    """Rule 12: a contract that lost a block must not pass every draft."""
    import yaml

    raw = yaml.safe_load(wh.CONTRACT.read_text("utf-8"))
    del raw[key]
    with pytest.raises(ValueError):
        wh.load(raw)


def test_the_news_check_refuses_a_labelled_headline_and_names_the_part():
    r = copy.deepcopy(GOOD)
    r["headline"] = "Explainer: " + r["headline"]
    v = nr.check(r, PACK)
    assert not v["ok"] and v["public"] is None
    assert not _parts(v)["habits"]["ok"]
    assert _parts(v)["habits"]["problems"][0].startswith("headline:")


def test_the_news_check_reads_paragraphs_but_not_a_publishers_quote():
    r = copy.deepcopy(GOOD)
    r["body"][0]["p"] += " Hold that thought."
    assert not _parts(nr.check(r, PACK))["habits"]["ok"]
    r = copy.deepcopy(GOOD)
    assert _parts(nr.check(r, PACK))["habits"]["ok"]
