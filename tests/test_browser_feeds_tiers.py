"""The Industry AI tiers as a recorded field (collect/browser_feeds/tiers.py).

Restored at Parvathi's #746 review: condition 8 counts Tier 1 + 2, which code
alone computes, so the model that steers the account does not also grade the
steering. These tests pin the labels (main's tests before 2026-12-11, adapted)
and that nothing but condition 8's reader and the report lines reads the field.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import model_names, tiers, trend
from collect.browser_feeds.makers import Makers, read_maker_list

REL = feeds_config.load().relevance
NO_MAKERS = Makers(frozenset(), "", False)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def rules_cfg():
    return tiers.load_rules(REL.priority_types, "")  # no registry names: the contract's terms


def _post(pid, text, promoted=False, author=None):
    p = {
        "platform": "x",
        "post_id": pid,
        "url": f"https://x.com/a/status/{pid}",
        "text": text,
        "created_at": "2026-12-09T10:00:00Z",
        "lang": "en",
        "promoted": promoted,
    }
    if author:
        p["author"] = author
    return p


def _label(post, rules_cfg, makers=NO_MAKERS):
    return tiers.label_post(post, rules_cfg, REL, makers)


def test_tiers_from_the_industry_ai_rules(rules_cfg):
    cases = {
        "1": "How our hospital uses an AI model to triage radiology scans for patients",
        "2": "Opinion: the AI hype in healthcare is overblown",
        "3": "AI is changing everything, what do you think about LLMs?",
        "0": "Hospital nurses strike over pay",
    }
    for tier, text in cases.items():
        assert _label(_post("1", text), rules_cfg)["tier"] == tier, text


def test_an_ad_and_an_unread_post_are_not_tiered(rules_cfg):
    assert _label(_post("1", "AI in hospitals", True), rules_cfg) == {"tier": "ad"}
    assert _label(_post("2", None), rules_cfg)["tier"] is None  # never read as 0 (rule 6)


_TOOL_LAUNCH = "Our clinic triage tool is now live on Vals AI: an AI model for hospitals"


def test_a_maker_posting_its_own_tool_is_not_tier_1(rules_cfg):
    assert _label(_post("9", _TOOL_LAUNCH, author="someone"), rules_cfg)["tier"] == "1"
    lab = _label(_post("9", _TOOL_LAUNCH, author="ValsAI"), rules_cfg)
    assert lab["tier"] == "maker" and lab["ai_tier"] == "1"
    assert lab["maker"] == {"by": "name", "match": "Vals AI"}


def test_naming_another_account_or_a_short_handle_is_not_a_maker(rules_cfg):
    mention = "Using @ValsAI and https://valsai.com an AI model for hospitals triage"
    assert "maker" not in _label(_post("9", mention, author="ValsAI"), rules_cfg)
    assert "maker" not in _label(_post("9", "xyz: " + _TOOL_LAUNCH, author="xyz"), rules_cfg)
    four_words = _post("9", "a b c d " + _TOOL_LAUNCH, author="abcd")  # bound is 3 words
    assert "maker" not in _label(four_words, rules_cfg)


def test_a_name_match_that_also_names_other_models_stays_in_its_tier(rules_cfg):
    board = "Nano Banana 3 debuts at #1 on the Higgsfield Arena image leaderboard, tied with GPT"
    lab = _label(_post("9", board, author="higgsfield"), rules_cfg)
    assert lab["tier"] != "maker" and "maker" not in lab
    assert lab["maker_check"]["exempt"] is True
    assert "Higgsfield" not in lab["maker_check"]["names_others"]


def test_the_kept_maker_list_rules_whatever_the_words(rules_cfg, tmp_path):
    f = tmp_path / "makers.txt"
    f.write_text("# ruled by hand\n@GoogleDeepMind  # a lab\n", encoding="utf-8")
    accounts, present = read_maker_list(str(f))
    makers = Makers(accounts, str(f), present)
    t1 = "How our hospital uses an AI model to triage radiology scans beats GPT and Claude"
    lab = _label(_post("9", t1, author="googledeepmind"), rules_cfg, makers)
    assert lab["maker"] == {"by": "list"}  # a listed maker has no exemption
    zero = _label(_post("9", "Hospital nurses strike", author="googledeepmind"), rules_cfg, makers)
    assert zero["tier"] == "0" and "maker" not in zero


def test_the_record_carries_condition_8s_count_with_its_denominator(rules_cfg):
    rec = {
        "posts": [
            _post("1", "How our hospital uses an AI model to triage radiology scans"),
            _post("2", "Opinion: the AI hype in healthcare is overblown"),
            _post("3", "Hospital nurses strike over pay", promoted=None),
            _post("4", "AI for banks", promoted=True),
            _post("5", None),
        ]
    }
    s = tiers.label_record(rec, rules_cfg, REL, NO_MAKERS)
    assert rec["industry_tiers"] is s
    assert s["organic"] == 3  # not the ad, not the unread post
    assert s["condition8"] == 2 and s["tiers"]["1"] == 1 and s["tiers"]["2"] == 1
    assert s["tiers"]["ad"] == 1 and s["tiers"]["none"] == 1
    assert [tiers.tier_of(p) for p in rec["posts"]] == ["1", "2", "0", "ad", None]
    assert "Tier 1 + 2 2 of 3 organic" in tiers.report_line(s)
    assert "not labelled" in tiers.report_line(None)


def test_an_unknown_priority_type_and_a_missing_names_file_are_refused(tmp_path):
    with pytest.raises(tiers.TiersError):
        tiers.load_rules(("use_case", "gossip"), "")
    p = tmp_path / "model-names.txt"
    with pytest.raises(tiers.TiersError, match="model-names"):
        tiers.load_rules(REL.priority_types, str(p))
    # A made-up model name, so only the names file can make it an AI term ("Muse
    # Ember 1.1" served until iai-22 listed "Muse Ember" in the contract's ai_terms).
    model_names.write(p, ["Corvid Lark 3.2"], rows=3)
    cfg = tiers.load_rules(REL.priority_types, str(p))
    post = _post("1", "Corvid Lark 3.2 now writes our hospital's radiology reports")
    assert _label(post, cfg)["tier"] != "0"
    assert _label(post, tiers.load_rules(REL.priority_types, ""))["tier"] == "0"


# ── the contract section ─────────────────────────────────────────────────


def _raw():
    return yaml.safe_load(feeds_config.CONFIG_PATH.read_text(encoding="utf-8"))


def test_the_relevance_section_is_required_and_its_old_key_refused():
    raw = _raw()
    del raw["relevance"]
    with pytest.raises(feeds_config.ConfigError, match="relevance"):
        feeds_config.parse(raw)
    raw = _raw()
    raw["relevance"]["model_names_file"] = "x.txt"  # moved to selection: on 2026-12-11
    raw["importance"] = {}
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    joined = " | ".join(e.value.problems)
    assert "moved to selection.model_names_file" in joined and "importance: was removed" in joined


# ── decides nothing: only its reader and the report lines name the field ──


def test_only_condition_8s_reader_and_the_reports_read_the_tiers():
    allowed = {
        "collect/browser_feeds/tiers.py",  # writes it
        "collect/browser_feeds/trend.py",  # condition 8's reader (rule 9)
        "collect/browser_feeds/session.py",  # prints the session's line
        "scripts/browser_feeds.py",  # prints `select`'s line
    }
    found = set()
    for path in [*ROOT.glob("collect/browser_feeds/**/*.py"), ROOT / "scripts/browser_feeds.py"]:
        if re.search(r"industry_tier|tier_of\(|condition8", path.read_text(encoding="utf-8")):
            found.add(path.relative_to(ROOT).as_posix())
    assert found <= allowed, f"{sorted(found - allowed)} read the tiers, which decide nothing"
    assert "collect/browser_feeds/trend.py" in found


# ── the trend: condition 8 beside the model-based figure ─────────────────


def _row(**over):
    base = {
        "session_id": "x-20261212T100000",
        "feed": "home",
        "organic": 30,
        "selected": 20,
        "tier12": 6,
        "tier_organic": 30,
        "industry": 5,
        "one_decider": True,
        "by": {"claude-code-by-hand": 30},
        "followed": 2,
        "acted_before": None,
        "sample": None,
        "same_labels_as_newest": True,
    }
    return base | over


def test_the_trend_shows_tier_1_and_2_as_the_measure_and_marks_a_mixed_session():
    text = "\n".join(trend.report_lines([_row(), _row(session_id="x-2", one_decider=False)]))
    assert "6/30" in text and "5/30" in text
    assert "CONDITION 8'S MEASURE" in text and "MODEL-BASED figure" in text
    lines = text.splitlines()
    assert lines[1].endswith("first session") and lines[2].endswith(" m")
    assert "condition 8 does not count it" in text
    # A session selected before the field existed is unknown, never "mixed" (rule 6).
    old = trend.report_lines([_row(one_decider=None, tier12=None, tier_organic=None)])
    assert not old[1].endswith(" m") and "condition 8 does not count it" not in "\n".join(old)
    assert " -  " in old[1]  # no tiers recorded: '-', never 0
