"""iai-14, the three tests #718's review asked for (point 7).

  * the KEYWORD arm: `generic_ai_only` fires there only together with
    `ai_far_from_industry` (a keyword post with an industry word near a generic AI
    word is filed and not flagged);
  * a `run.reddit_search_sort` the adapter does not know is refused by the config;
  * the Reddit runner hands the configured sort to `search()`, so the contract
    value is the one the provider is asked for.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import yaml

from collect.industry_ai import config as iai_config
from collect.industry_ai.config import CONTRACT, IndustryAIConfigError
from collect.industry_ai.harvest import _Reddit
from collect.industry_ai.pipeline import evaluate
from collect.industry_ai.rules import Item

NOW = datetime(2026, 12, 4, tzinfo=UTC)
SINCE = NOW - timedelta(days=365)
FILLER = "the cat sat on the mat and then it slept for a while. " * 8


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


@pytest.fixture
def raw():
    return copy.deepcopy(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")))


def keyword_item(text, iid):
    return Item(
        id=iid, platform="reddit", external_id=iid.split(":", 1)[1], url=f"https://e.x/{iid}",
        title="", body=text, created_at=NOW - timedelta(hours=72), author_id=f"t2_{iid}",
        engagement={"score": 5}, domain_hints={"finance"}, query_keys={"iai:finance:reddit:q"},
    )


def test_on_the_keyword_arm_generic_only_comes_with_ai_far_from_industry(cfg):
    far = keyword_item("Accounting season is here for the whole team again. " + FILLER
                       + "Separately, machine learning keeps getting better.", "reddit:k1")
    r = evaluate([far], cfg, since=SINCE, now=NOW)[0][far.id]
    assert r.verdict == "kept"
    assert {"ai_far_from_industry", "generic_ai_only"} <= set(r.flags)


def test_on_the_keyword_arm_a_generic_word_near_its_industry_is_not_flagged(cfg):
    near = keyword_item("Our accounting team uses machine learning to match invoices "
                        "to purchase orders every month.", "reddit:k2")
    r = evaluate([near], cfg, since=SINCE, now=NOW)[0][near.id]
    assert r.verdict == "kept" and r.domains
    assert not {"ai_far_from_industry", "generic_ai_only"} & set(r.flags)


@pytest.mark.parametrize("sort", ["SIDEWAYS", "new", "", None])
def test_an_unknown_reddit_search_sort_is_refused(raw, sort):
    raw["run"]["reddit_search_sort"] = sort
    with pytest.raises(IndustryAIConfigError, match="reddit_search_sort"):
        iai_config.parse(raw)


def test_the_reddit_runner_asks_search_for_the_configured_sort(cfg):
    asked = []

    class _H:
        def search(self, query, *, sort, pages):
            asked.append((query, sort, pages))
            return SimpleNamespace(posts=[], pages_fetched=1, truncated_by=None,
                                   http_errors=0, answered_errors=0,
                                   quota_limit=None, quota_remaining=None)

    runner = object.__new__(_Reddit)
    runner.h, runner.pages, runner.sort = _H(), 1, cfg.run["reddit_search_sort"]
    runner.run("accounting ChatGPT")
    assert asked == [("accounting ChatGPT", "NEW", 1)]
    assert cfg.run["reddit_search_sort"] == "NEW"
