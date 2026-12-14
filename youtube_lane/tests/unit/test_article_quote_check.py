"""LANE RULE (anooj 2026-12-14): an article's quotes are the captions' own words."""
from src.agents.article_quote_check import check_quotes, find_quotes

CAPTIONS = ("so the thing is >> Yeah. >> we never trusted the model with the deploy "
            "button and that's why it worked for us")


def test_a_quote_from_the_captions_passes():
    body = '> "we never trusted the model with the deploy button"\n\nMore prose.'
    assert check_quotes(body, CAPTIONS) == {"quotes": 1, "misses": []}


def test_a_quote_not_in_the_captions_is_a_miss():
    body = 'She said "we always trusted the model with the deploy button" and left.'
    res = check_quotes(body, CAPTIONS)
    assert res["quotes"] == 1 and len(res["misses"]) == 1


def test_curly_quotes_case_and_interjections_are_ignored():
    body = "“So the thing is we never trusted THE model” was the line."
    assert check_quotes(body, CAPTIONS)["misses"] == []
    body2 = "“and that’s why it worked for us”"
    assert check_quotes(body2, CAPTIONS)["misses"] == []


def test_short_quoted_terms_are_not_checked():
    assert find_quotes('People call it "vibe coding" now.') == []


def test_a_word_changed_inside_a_quote_is_a_miss():
    body = '> "we never trusted the agent with the deploy button"'
    assert len(check_quotes(body, CAPTIONS)["misses"]) == 1
