"""The coding lane's phase-0 rules (collect/coding_lane/). No database, no network."""

from __future__ import annotations

# allow-concurrent-pytest (this file uses no database)
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from collect.coding_lane import config as cl_config
from collect.coding_lane import harvest as harvest_mod
from collect.coding_lane.config import ContractError, load
from collect.coding_lane.harvest import Item, clean
from collect.coding_lane.rules import SIGNALS, has_term, platforms_found, signals_of, topic_match

CFG = load()
TOPIC = CFG.topics["agent_instructions"]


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
    m = topic_match("What I keep in AGENTS.md", TOPIC, [], CFG.beside_ai)
    assert m["matched"] and m["strong"] == ["AGENTS.md"]


def test_a_general_term_needs_a_platform():
    text = "How I write a system prompt"
    assert not topic_match(text, TOPIC, platforms_found(text, CFG), CFG.beside_ai)["matched"]
    text = "How I write a system prompt for Claude Code"
    assert topic_match(text, TOPIC, platforms_found(text, CFG), CFG.beside_ai)["matched"]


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


def test_save_this_as_a_file_is_not_bait():
    tutorial = "Save this as `scripts/check.py`, then run it."
    assert "engagement_bait" not in signals_of("", tutorial, "devto", CFG)
    assert "engagement_bait" in signals_of("", "Save this post for later!", "x", CFG)


def test_first_hand_and_question_open():
    assert "first_hand" in signals_of(
        "", "We moved our rules into AGENTS.md and it helped", "reddit", CFG
    )
    assert "question_open" in signals_of("How do you structure CLAUDE.md?", "", "reddit", CFG)


def test_a_full_body_is_measured_and_a_missing_one_is_not():
    # The lane's own fetch says whether the body is the whole post (rule 6).
    s = signals_of("t", "a few words", "devto", CFG, length_known=True)
    assert "under_floor" in s and "length_unknown" not in s
    s = signals_of("t", "", "hackernews", CFG, length_known=False)
    assert "length_unknown" in s and "under_floor" not in s


# ── the widened topic ────────────────────────────────────────────────────────


@pytest.mark.parametrize("text", [
    "My SKILL.md for release notes",
    "agents live in .claude/agents/reviewer.md",
    "set the server in .mcp.json",
    "the .codex/config.toml sandbox setting",
])
def test_setup_files_file_a_post_alone(text):
    assert topic_match(text, TOPIC, [], CFG.beside_ai)["matched"], text


def test_setup_words_need_a_platform():
    for text in ("my hooks run the tests", "plan mode first, then code"):
        assert not topic_match(text, TOPIC, platforms_found(text, CFG), CFG.beside_ai)["matched"]
        text = f"{text} in Claude Code"
        assert topic_match(text, TOPIC, platforms_found(text, CFG), CFG.beside_ai)["matched"], text


# ── the run settings ─────────────────────────────────────────────────────────


def test_run_settings_load_for_every_fetch_platform():
    assert set(CFG.run["max_requests"]) == set(cl_config.FETCH_PLATFORMS)
    assert CFG.run["reddit"]["sort"] in {"RELEVANCE", "TOP", "NEW"}


@pytest.mark.parametrize("path, value, match", [
    (("run", "reddit", "sort"), "HOT", "sort"),
    (("run", "max_requests", "x"), 0, "max_requests"),
    (("run", "window_dayz"), 30, "window_dayz"),
    (("run", "delete_unseen_after_days"), 0, "delete_unseen_after_days"),
])
def test_a_bad_run_setting_is_refused(tmp_path, path, value, match):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    node = raw
    for k in path[:-1]:
        node = node[k]
    node[path[-1]] = value
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match=match):
        load(p)


# ── clean: line breaks kept ──────────────────────────────────────────────────


def test_clean_keeps_line_breaks_and_indentation():
    text, cut = clean("## Setup\r\n\r\n\r\n\r\n    npm test   \nend", max_chars=1000)
    assert text == "## Setup\n\n    npm test\nend" and not cut


def test_clean_turns_hn_html_into_lines():
    text, _ = clean("First &amp; one<p>Second<p><pre><code>  x = 1\n</code></pre>",
                    max_chars=1000, is_html=True)
    assert text.split("\n")[0] == "First & one"
    assert "Second" in text and "  x = 1" in text


def test_clean_cuts_and_says_so():
    text, cut = clean("abcdef", max_chars=4)
    assert (text, cut) == ("abcd", True)
    assert clean(None, max_chars=4) == ("", False)


def test_clean_drops_nul_bytes_postgres_refuses():
    assert clean("a\x00b\x00", max_chars=100) == ("ab", False)


# ── the harvest: what is not kept is counted ─────────────────────────────────


class _Contract:
    platforms = [{"id": "hackernews"}]
    feeds = []
    rulings = None


def _item(n, title, body, days_old=1):
    return Item(id=f"hackernews:{n}", platform="hackernews", external_id=str(n),
                url=f"u{n}", title=title, body=body,
                created_at=datetime.now(UTC) - timedelta(days=days_old), author_id=None,
                engagement={}, body_source="post")


class _FakeRunner:
    calls = 0

    def __init__(self, *a):
        pass

    def run(self, query, cfg, topic):
        _FakeRunner.calls += 1
        return ([_item(1, "My AGENTS.md", "body"),
                 _item(2, "unrelated", "nothing here"),
                 _item(3, "Old CLAUDE.md post", "b", days_old=400)], 1, "", None)

    def close(self):
        pass


def test_harvest_counts_what_it_does_not_keep_and_stops_at_the_cap(monkeypatch):
    import dataclasses

    monkeypatch.setitem(harvest_mod._RUNNERS, "hackernews", _FakeRunner)
    run = dict(CFG.run, max_requests=dict(CFG.run["max_requests"], hackernews=2))
    cfg = dataclasses.replace(CFG, run=run)
    _FakeRunner.calls = 0
    got = harvest_mod.harvest(cfg, topic="agent_instructions", platforms=["hackernews"],
                              contract=_Contract(), store=None, client_factory=None,
                              scheduled=False, log=lambda s: None)
    assert _FakeRunner.calls == 2 and got.requests["hackernews"] == 2
    ran = [q for q in got.queries if q.status == "ok"]
    assert all((q.got, q.kept, q.not_filed, q.outside_window) == (3, 1, 1, 1) for q in ran)
    assert {q.status for q in got.queries} == {"ok", "capped"}
    assert list(got.items) == ["hackernews:1"]
    assert len(got.items["hackernews:1"].query_keys) == 2


def test_retention_has_no_default_in_code(tmp_path):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    del raw["run"]["delete_unseen_after_days"]
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match="delete_unseen_after_days"):
        load(p)


def test_retention_deletes_by_last_sighting_at_the_contract_age():
    from collect.coding_lane import store

    asked = []

    class _Conn:
        def execute(self, sql, params):
            asked.append((sql, params))
            return type("R", (), {"rowcount": 4})()

    now = datetime(2026, 12, 14, tzinfo=UTC)
    assert store.delete_unseen(_Conn(), CFG, now=now) == 4
    sql, (cutoff,) = asked[0]
    assert "DELETE FROM coding_item" in sql and "last_seen_at <" in sql
    assert cutoff == now - timedelta(days=CFG.run["delete_unseen_after_days"])


class _ThrottledRunner(_FakeRunner):
    def run(self, query, cfg, topic):
        return ([_item(1, "My AGENTS.md", "body")], 3, "issues", "rate-limited")


def test_a_throttled_query_is_rate_limited_not_an_error_or_a_quiet_day(monkeypatch):
    monkeypatch.setitem(harvest_mod._RUNNERS, "hackernews", _ThrottledRunner)
    got = harvest_mod.harvest(CFG, topic="agent_instructions", platforms=["hackernews"],
                              contract=_Contract(), store=None, client_factory=None,
                              scheduled=False, log=lambda s: None)
    assert {q.status for q in got.queries} == {"rate_limited"}
    assert all("rate-limited" in q.detail for q in got.queries)
    # What it did return is still kept: truncated, not discarded.
    assert list(got.items) == ["hackernews:1"]


def test_the_plan_reaches_every_new_platform_within_its_cap():
    from collect.coding_lane.config import window_of
    from collect.registry.sources import load_sources

    plan = harvest_mod.plan(CFG, ["github", "bluesky", "arxiv", "feeds", "forum"],
                            scheduled=False, topic="agent_instructions")
    by = {}
    for p, q in plan:
        by.setdefault(p, []).append(q)
    assert any(q.startswith("discussions:") for q in by["github"])
    assert by["forum"] == [CFG.run["forum"]["id"]]
    assert len(by["feeds"]) == len(load_sources().feeds)  # `ids: all`
    for p, qs in by.items():
        cost = sum(harvest_mod._cost(CFG, p, q) for q in qs)
        assert cost <= CFG.run["max_requests"][p], (p, cost)
    assert window_of(CFG.run, "arxiv") == CFG.run["arxiv"]["window_days"]
    assert window_of(CFG.run, "reddit") == CFG.run["window_days"]


class _FakeIssues:
    """GitHub issue search by date range: 400 issues a day, ids `r#<day>-<n>`."""

    PER_DAY = 400

    def __init__(self, pages, asked):
        self.pages, self.asked = pages, asked

    def search(self, req, run):
        import re as _re
        from datetime import date as _date
        from types import SimpleNamespace

        lo, hi = (_date.fromisoformat(d) for d in
                  _re.search(r"created:(\S+)\.\.(\S+)", req.query).groups())
        days = [lo + timedelta(days=i) for i in range((hi - lo).days + 1)]
        run.total_count = self.PER_DAY * len(days)
        run.search_calls = self.pages
        self.asked.append((lo, hi, run.total_count, self.pages))
        ids = [f"{d}-{n}" for d in days for n in range(self.PER_DAY)]
        return [SimpleNamespace(external_id=f"r#{i}") for i in ids[: self.pages * 100]]


def _fake_github(asked):
    gh = object.__new__(harvest_mod._GitHub)
    gh._issues_h = lambda pages: _FakeIssues(pages, asked)
    gh.since = datetime(2026, 12, 1, tzinfo=UTC)
    return gh


def test_github_splits_by_date_until_each_part_is_under_the_ceiling():
    from datetime import date as _date

    asked = []
    st = harvest_mod._GhState(budget=1000)
    _fake_github(asked)._issues("q", _date(2026, 12, 1), _date(2026, 12, 10), st)
    assert st.matched == 4000  # what the whole window matched, said once
    read = [a for a in asked if a[3] > 1]
    assert all(total <= 1000 for _, _, total, _ in read)
    assert len(st.hits) == 4000 and st.parts == len(read)
    assert st.calls == sum(a[3] for a in asked)


def test_github_stops_at_the_query_cap_and_says_so():
    from datetime import date as _date

    st = harvest_mod._GhState(budget=6)
    _fake_github([])._issues("q", _date(2026, 12, 1), _date(2026, 12, 10), st)
    assert "truncated: query cap" in st.notes and st.calls <= 6 + 4


def test_the_run_script_refuses_a_remote_database():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "run_coding_lane", Path(__file__).resolve().parents[1] / "scripts" / "run_coding_lane.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.local_only("postgresql://u:p@localhost:5433/x")
    with pytest.raises(SystemExit, match="not local"):
        mod.local_only("postgresql://u:p@db.example.net:5432/x")


# ── the order stored posts are listed in ─────────────────────────────────────


def _row(i, strong, days_old, platform="reddit"):
    when = None if days_old is None else datetime(2026, 12, 11, tzinfo=UTC) - timedelta(
        days=days_old)
    return {"id": i, "strong_terms": strong, "created_at": when, "platform": platform}


def test_file_named_first_then_long_form_bluesky_github_then_newest_and_undated_last():
    from collect.coding_lane.view import order_words, sort_key

    assert CFG.order["listed_last"] == ["bluesky", "github"]
    rows = [
        _row("general-new", [], 0),
        _row("file-github-newest", ["AGENTS.md"], 0, "github"),
        _row("file-undated", ["CLAUDE.md"], None),
        _row("file-bluesky-newest", ["AGENTS.md"], 0, "bluesky"),
        _row("file-old", ["AGENTS.md"], 20),
        _row("general-github", [], 0, "github"),
        _row("general-bluesky", [], 0, "bluesky"),
        _row("general-undated", [], None),
        _row("file-new", ["SKILL.md"], 1, "devto"),
        _row("general-old", [], 9),
    ]
    got = [r["id"] for r in sorted(rows, key=lambda r: sort_key(r, CFG))]
    assert got == ["file-new", "file-old", "file-undated", "file-bluesky-newest",
                   "file-github-newest", "general-new", "general-old", "general-undated",
                   "general-bluesky", "general-github"]
    assert "then bluesky, then github" in order_words(CFG, "agent_instructions")


@pytest.mark.parametrize("order, match", [
    ({"groups": ["names_a_file"], "listed_last": [], "within_group": "newest_first"},
     "order.groups"),
    ({"groups": ["names_a_file", "general_term_with_platform"], "listed_last": [],
      "within_group": "score"}, "within_group"),
    ({"groups": ["names_a_file", "general_term_with_platform"], "listed_last": ["tiktok"],
      "within_group": "newest_first"}, "listed_last"),
    ({"groups": ["names_a_file", "general_term_with_platform"],
      "listed_last": ["github", "github"], "within_group": "newest_first"}, "listed_last"),
])
def test_a_bad_order_is_refused(tmp_path, order, match):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    raw["order"] = order
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match=match):
        load(p)


def test_the_export_refuses_a_folder_inside_the_repo():
    from scripts.export_coding_lane import REPO, main

    with pytest.raises(SystemExit, match="inside the repository"):
        main(["--topic", "agent_instructions", "--dsn", "postgresql://u@localhost/x",
              "--out", str(REPO / "tmp_export")])
    assert not (REPO / "tmp_export").exists()


def test_contract_path_is_the_repo_file():
    assert (
        Path(__file__).resolve().parents[1] / "contract" / "coding_lane.yaml" == cl_config.CONTRACT
    )


# ── the second topic, team_ai_work (PROPOSED 2026-12-17) ─────────────────────

TEAM = CFG.topics["team_ai_work"]


def test_the_team_topic_fetches_only_the_platforms_its_own_searches_name():
    assert TEAM.platforms() == ("hackernews", "devto", "arxiv")
    assert TOPIC.search is None and TOPIC.platforms() == cl_config.FETCH_PLATFORMS
    planned = harvest_mod.plan(CFG, list(TEAM.platforms()), scheduled=True,
                               topic="team_ai_work")
    assert planned == [(p, q) for p in TEAM.platforms() for q in TEAM.search[p]]
    # Never the queries written under `run:` for the first topic.
    assert not {q for _, q in planned} & set(CFG.run["hackernews"]["search"])


def test_a_platform_the_team_topic_has_no_searches_for_is_refused_not_run_with_others():
    with pytest.raises(ValueError, match="no searches for"):
        harvest_mod.plan(CFG, ["reddit"], scheduled=True, topic="team_ai_work")
    with pytest.raises(ValueError, match="no searches for"):
        harvest_mod.harvest(CFG, topic="team_ai_work", platforms=["github"],
                            contract=_Contract(), store=None, client_factory=None,
                            scheduled=False, log=lambda s: None)


def test_the_team_topic_runs_its_own_queries(monkeypatch):
    asked = []

    class _Records(_FakeRunner):
        def run(self, query, cfg, topic):
            asked.append(query)
            return ([_item(1, "Our AI code review rules", "body"),
                     _item(2, "How we do code review", "no tool named")], 1, "", None)

    monkeypatch.setitem(harvest_mod._RUNNERS, "hackernews", _Records)
    got = harvest_mod.harvest(CFG, topic="team_ai_work", platforms=["hackernews"],
                              contract=_Contract(), store=None, client_factory=None,
                              scheduled=False, log=lambda s: None)
    assert asked == list(TEAM.search["hackernews"])
    assert list(got.items) == ["hackernews:1"]


@pytest.mark.parametrize("search, match", [
    ("all", "search"),
    ({}, "search"),
    ({"feeds": ["x"]}, "take no searches"),
    ({"hackernews": []}, "non-empty"),
])
def test_a_bad_topic_search_is_refused(tmp_path, search, match):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    raw["topics"]["team_ai_work"]["search"] = search
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match=match):
        load(p)


@pytest.mark.parametrize("drop", ["search", "strong_heading"])
def test_a_topic_must_say_its_searches_and_heading(tmp_path, drop):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    del raw["topics"]["agent_instructions"][drop]
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match=drop):
        load(p)


def test_every_team_strong_term_matches_itself_in_a_sentence():
    for t in TEAM.strong:
        assert has_term(f"We wrote about {t} yesterday.", t), t


@pytest.mark.parametrize("text, filed", [
    ("Trust in AI-assisted code review: a study", True),
    ("Spec-driven development with coding agents", True),
    ("Technical debt in AI-generated code", True),
    ("How we do code review", False),               # practice word, no tool named
    ("Code review habits on our Claude Code team", True),
    ("Spec-Driven Hardware Evolution via RTL refinement", False),
    ("Onboarding packet for every row of a sheet", False),
    ("Product tour onboarding breaks after release", False),
    # Parvathi, #789 review: these need a coding tool's name.
    ("Automated code review with static analysis and linters", False),
    ("Token costs on crypto exchanges this year", False),
    ("AI adoption in hospitals and banks", False),
    ("AI spend across the enterprise", False),
    ("Token costs of Claude Code for a team of ten", True),
])
def test_team_terms_known_matches_and_non_matches(text, filed):
    assert topic_match(
        text, TEAM, platforms_found(text, CFG), CFG.beside_ai
    )["matched"] is filed


# ── beside an AI word (Parvathi, #789 review) ────────────────────────────────


@pytest.mark.parametrize("text, filed", [
    # the re-filed posts' shapes: an AI word near the term files it
    ("A comparative evaluation of LLMs for automated code review", True),
    ("Large language models are deployed in automated code-review systems", True),
    ("Who pays the AI token costs of a team's developers?", True),
    ("Tools powering code generation, automated code review. As these LLM-based tools",
     True),
    # the senses Parvathi named stay out: no AI word near the term
    ("Automated code review with static analysis and linters", False),
    ("Token costs on crypto exchanges this year", False),
    # bare agent/agents is not an AI word (#792 review): trading bots, user agents
    ("Trading agents' token costs on crypto exchanges", False),
    ("Token costs of our support agents and user agents", False),
    ("An automated code review pass over AGENTS.md", False),
    # ... while a coding agent, an AI agent or an LLM agent still is
    ("Token costs of the coding agents our developers run", True),
    ("Automated code review by an AI agent on every pull request", True),
    # not in the tier: AI in any industry names AI twice as a matter of course
    ("AI adoption in hospitals: AI tools for triage", False),
    ("AI spend across the enterprise on AI pilots", False),
])
def test_beside_ai_known_matches_and_non_matches(text, filed):
    assert topic_match(
        text, TEAM, platforms_found(text, CFG), CFG.beside_ai
    )["matched"] is filed, text


def test_beside_ai_counts_the_window_from_each_end_of_the_term():
    w = CFG.beside_ai.window
    fill = " ".join(f"w{i}" for i in range(w - 1))
    near = [f"automated code review {fill} LLM", f"LLM {fill} automated code review"]
    far = [f"automated code review {fill} w9 LLM", f"LLM w9 {fill} automated code review"]
    for text in near:
        assert topic_match(text, TEAM, [], CFG.beside_ai)["matched"], text
    for text in far:
        assert not topic_match(text, TEAM, [], CFG.beside_ai)["matched"], text


def test_a_term_s_own_ai_word_does_not_count_as_beside_it():
    from dataclasses import replace

    t = replace(TEAM, beside_ai=("AI adoption",))
    assert not topic_match("AI adoption in hospitals and banks", t, [], CFG.beside_ai)[
        "matched"]
    assert topic_match("AI adoption in hospitals: AI tools", t, [], CFG.beside_ai)["matched"]


def test_beside_ai_is_a_second_way_in_never_a_way_out():
    # a beside_ai term with a platform named still files, as any with_platform term
    text = "Token costs of Claude Code for a team of ten"
    assert topic_match(text, TEAM, platforms_found(text, CFG), CFG.beside_ai)["matched"]


@pytest.mark.parametrize("edit, match", [
    (lambda r: r.pop("beside_ai"), "beside_ai"),
    (lambda r: r["beside_ai"].pop("window"), "window"),
    (lambda r: r["beside_ai"].update(window=0), "window"),
    (lambda r: r["beside_ai"].update(words=[]), "words"),
    (lambda r: r["topics"]["agent_instructions"].pop("beside_ai"), "beside_ai"),
    (lambda r: r["topics"]["team_ai_work"].update(beside_ai=["cognitive debt"]),
     "not in topics.team_ai_work.with_platform"),
])
def test_a_bad_beside_ai_setting_is_refused(tmp_path, edit, match):
    raw = yaml.safe_load(cl_config.CONTRACT.read_text(encoding="utf-8"))
    edit(raw)
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ContractError, match=match):
        load(p)


def test_the_general_heading_says_ai_word_only_where_the_topic_uses_it():
    from collect.coding_lane.view import group_titles, order_words

    assert "AI word" in group_titles(CFG, "team_ai_work")["general_term_with_platform"]
    assert "AI word" in order_words(CFG, "team_ai_work")
    assert "AI word" not in group_titles(CFG, "agent_instructions")[
        "general_term_with_platform"]
    assert "AI word" not in order_words(CFG, "agent_instructions")


def test_the_team_listing_uses_its_own_heading():
    from collect.coding_lane.view import group_titles, order_words

    assert group_titles(CFG, "team_ai_work")["names_a_file"] == TEAM.strong_heading
    assert group_titles(CFG, "agent_instructions")["names_a_file"] == (
        "Names an instruction or setup file")
    assert TEAM.strong_heading in order_words(CFG, "team_ai_work")
    assert "AGENTS.md" not in order_words(CFG, "team_ai_work")


def test_the_run_script_leaves_out_and_names_a_platform_the_topic_has_no_searches_for(capsys):
    from scripts.run_coding_lane import main

    assert main(["--topic", "team_ai_work", "--plan", "--platforms", "hackernews,reddit"]) == 0
    out = capsys.readouterr().out
    assert "no searches for ['reddit'], left out" in out
    assert TEAM.search["hackernews"][0] in out
    with pytest.raises(SystemExit, match="fetches"):
        main(["--topic", "team_ai_work", "--plan", "--platforms", "reddit"])


def test_a_post_another_topic_stored_first_is_counted_and_left_as_it_was():
    from collect.coding_lane import store

    class _Conn:
        def execute(self, sql, row):
            assert "WHERE coding_item.topic = EXCLUDED.topic" in sql
            answer = None if row["id"] == "hackernews:2" else (True,)
            return type("R", (), {"fetchone": lambda self: answer})()

    items = [_item(1, "AI code review", "b"), _item(2, "AI code review", "b")]
    assert store.upsert_items(_Conn(), items, cfg=CFG, topic="team_ai_work",
                              run_id="r") == (1, 1)
