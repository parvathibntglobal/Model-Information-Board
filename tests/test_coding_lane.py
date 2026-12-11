"""The coding lane's phase-0 rules (collect/coding_lane/). No database, no network."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from collect.coding_lane import config as cl_config
from collect.coding_lane.config import ContractError, load
from collect.coding_lane.rules import SIGNALS, has_term, platforms_found, signals_of, topic_match

CFG = load()
TOPIC = CFG.topics["system_prompts"]


# ── the contract ─────────────────────────────────────────────────────────────


def test_contract_loads_with_both_platform_groups():
    groups = {p.group for p in CFG.platforms.values()}
    assert groups == {"kite_pulse", "other"}
    assert sum(p.group == "kite_pulse" for p in CFG.platforms.values()) == 10


@pytest.mark.parametrize("drop", ["ambiguous_window", "signals", "pipeline_version"])
def test_a_missing_top_key_is_refused(tmp_path, drop):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    del raw[drop]
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match=drop):
        load(p)


def test_an_unknown_signal_setting_is_refused(tmp_path):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    raw["signals"]["words_flor"] = 300
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match="words_flor"):
        load(p)


# ── terms: one known match and one known non-match each ──────────────────────


@pytest.mark.parametrize(
    "term, hit, miss",
    [
        ("CLAUDE.md", "my ~/.claude/CLAUDE.md says", "MYCLAUDE.md and CLAUDE.mdx"),
        ("AGENTS.md", "keep AGENTS.md short.", "SUBAGENTS.md"),
        (".cursorrules", "the .cursorrules file", "nocursorrules"),
        (".cursor/rules", "put it in .cursor/rules/backend.mdc", "cursor rules"),
        ("copilot-instructions.md", ".github/copilot-instructions.md", "copilot instructions"),
        ("cursor rules", "my Cursor rules for React", "the cursor rulesets"),
        ("system prompt", "the system prompt of Claude Code", "systemprompt"),
    ],
)
def test_term_known_match_and_non_match(term, hit, miss):
    assert has_term(hit, term)
    assert not has_term(miss, term)


def test_a_dot_look_alike_still_names_the_file():
    assert has_term("start from your global CLAUDE․md", "CLAUDE.md")
    assert has_term("edit AGENTS．md", "AGENTS.md")


def test_every_strong_term_matches_itself_in_a_sentence():
    for t in TOPIC.strong:
        assert has_term(f"I edited {t} yesterday.", t), t


# ── platforms ────────────────────────────────────────────────────────────────


def test_bare_cursor_counts_only_beside_a_context_word():
    assert platforms_found("I moved the cursor to the end of the line", CFG) == []
    assert "cursor" in platforms_found("Switched from Cursor to Claude Code last week", CFG)
    assert "cursor" in platforms_found("Cursor's agent rewrote the file", CFG)


def test_codex_alone_is_not_the_tool_but_with_cli_it_is():
    assert platforms_found("the Codex Sinaiticus is a manuscript", CFG) == []
    assert platforms_found("ran the Codex CLI on the repo", CFG) == ["codex"]


def test_plain_platform_names():
    found = platforms_found("Claude Code vs Gemini CLI vs GitHub Copilot", CFG)
    assert found == ["claude_code", "gemini_cli", "copilot"]


# ── the topic ────────────────────────────────────────────────────────────────


def test_a_strong_term_files_a_post_alone():
    m = topic_match("What I keep in AGENTS.md", TOPIC, [])
    assert m["matched"] and m["strong"] == ["AGENTS.md"]


def test_a_general_term_needs_a_platform():
    text = "How I write a system prompt"
    assert not topic_match(text, TOPIC, platforms_found(text, CFG))["matched"]
    text = "How I write a system prompt for Claude Code"
    assert topic_match(text, TOPIC, platforms_found(text, CFG))["matched"]


# ── signals ──────────────────────────────────────────────────────────────────


def test_signals_are_named_only_from_the_list():
    body = "word " * 900
    assert signals_of("t", body, "reddit", CFG) <= set(SIGNALS)


def test_length_bands_and_devto_length_is_unknown_not_short():
    assert "under_floor" in signals_of("t", "a few words", "reddit", CFG)
    assert "long" in signals_of("t", "w " * 900, "reddit", CFG)
    s = signals_of("t", "a few words", "devto", CFG)
    assert "length_unknown" in s and "under_floor" not in s


def test_code_block_specifics_structure():
    body = (
        "## Setup\n## Rules\n## Testing\n```\nnpm test\n```\n"
        "Put it in .claude/settings.json, run `claude --resume` and /compact.\n"
    )
    s = signals_of("My setup", body, "reddit", CFG)
    assert {"code_block", "specifics", "structured"} <= s


def test_bait_listicle_promo_and_a_reply_is_not_bait():
    assert "engagement_bait" in signals_of(
        "", 'Comment "PROMPT" and I will DM it', "instagram", CFG
    )
    assert "engagement_bait" not in signals_of("", "comment on this if you disagree", "reddit", CFG)
    assert "listicle" in signals_of("7 Claude Code tips nobody tells you", "x", "x", CFG)
    assert "promo" in signals_of("", "use promo code at checkout", "x", CFG)


def test_first_hand_and_question_open():
    assert "first_hand" in signals_of(
        "", "We moved our rules into AGENTS.md and it helped", "reddit", CFG
    )
    assert "question_open" in signals_of("How do you structure CLAUDE.md?", "", "reddit", CFG)


def test_contract_path_is_the_repo_file():
    assert (
        Path(__file__).resolve().parents[1] / "contract" / "coding_lane.yaml" == cl_config.CONTRACT
    )
