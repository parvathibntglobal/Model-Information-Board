"""The agent fetch (#609-#611): its own list, its own run, never mixed with models.

No database: the contract is read from disk, and the runner's query is faked.
"""
from __future__ import annotations

import pathlib
from datetime import UTC, datetime

import pytest
import yaml

import scripts.fetch_model as fetch_model
import scripts.run_scheduled_fetches as runner
from collect.registry.aliases import classify_specificity
from collect.registry.load import load_seed_file
from judge import config, scheduler

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _fresh_contract_cache():
    for fn in (config._agents_raw, config.agent_run_rule, config.tracked_agents):
        fn.cache_clear()
    yield
    for fn in (config._agents_raw, config.agent_run_rule, config.tracked_agents):
        fn.cache_clear()


# ── the contract ─────────────────────────────────────────────────────────────

def test_the_real_lists_agree_and_never_touch_the_model_list():
    agents = config.tracked_agents()
    seed = load_seed_file(ROOT / "contract" / "agent_models.yaml")
    seeded = {m.canonical_id for m in seed.models}
    assert len(agents) == 14  # nine (#609-#611) + five coding agents (2026-11-10)
    assert {a.registry for a in agents} == seeded  # every tracked agent has a registry row
    # NEVER IN tracked_models.yaml: that list feeds the model fetch, the models
    # page and auto_track (whose providers would then admit Meta's models).
    model_ids = {m.registry for m in config.tracked_models() if m.registry}
    assert not model_ids & seeded
    assert all(m.kind != "agent" for m in config.tracked_models())


def test_the_coding_agents_are_tracked_and_bare_codex_is_no_alias():
    """anooj, 2026-11-10: Claude Code and Codex must be in the list. Bare "codex"
    stays held: the registry holds GPT Codex MODELS it would also name."""
    tracked = {a.registry for a in config.tracked_agents()}
    assert {"anthropic/claude-code", "openai/openai-codex"} <= tracked
    from collect.registry.aliases import normalize

    keys = {normalize(v) for m in load_seed_file(ROOT / "contract" / "agent_models.yaml").models
            for v in [m.aliases.surface, *m.aliases.variants]}
    assert {"codex", "cursor", "copilot", "antigravity"}.isdisjoint(keys)


def test_every_agent_alias_is_a_snapshot_never_a_family_row():
    """Test B's lesson: a digitless name is searched only as a snapshot, i.e. the
    id's local part. A family row is never searched and resolves at family level."""
    for m in load_seed_file(ROOT / "contract" / "agent_models.yaml").models:
        for surface in [m.aliases.surface, *m.aliases.variants]:
            assert classify_specificity(surface, m) == "snapshot", (m.canonical_id, surface)


def test_the_run_settings_are_read_strictly():
    rule = config.agent_run_rule()
    assert rule.enabled is True and rule.run_spend_ceiling_usd > 0


def _with_raw(monkeypatch, raw):
    monkeypatch.setattr(config, "_read", lambda name: raw if name == "tracked_agents.yaml" else {})


_RUN = {"enabled": True, "run_spend_ceiling_usd": 1, "group_turns": ["g"]}


@pytest.mark.parametrize("broken, says", [
    ({"run": {"enabled": True, "group_turns": ["g"]}}, "run_spend_ceiling_usd"),
    ({"run": {**_RUN, "enabled": "yes"}}, "run.enabled"),
    ({"run": {**_RUN, "run_spend_ceiling_usd": 0}}, "positive number"),
    ({"run": {"enabled": True, "run_spend_ceiling_usd": 1}}, "group_turns"),
    ({"run": {**_RUN, "group_turns": []}}, "group_turns"),
    ({"run": {**_RUN, "group_turns": ["g", "g"]}}, "twice"),
])
def test_a_missing_or_wrong_run_setting_is_refused(monkeypatch, broken, says):
    _with_raw(monkeypatch, broken)
    with pytest.raises(config.AgentConfigError, match=says):
        config.agent_run_rule()


@pytest.mark.parametrize("agent, says", [
    ({"name": "X", "registry": "a/x", "search_terms": [], "group": "g"}, "subreddits"),
    ({"name": "X", "registry": "nope", "search_terms": [], "subreddits": [], "group": "g"},
     "canonical id"),
    ({"name": "X", "registry": "a/x", "search_terms": [""], "subreddits": [], "group": "g"},
     "non-empty strings"),
    ({"name": "X", "registry": "a/x", "search_terms": [], "subreddits": []}, "`group` is required"),
    ({"name": "X", "registry": "a/x", "search_terms": [], "subreddits": [], "group": "h"},
     "not one of"),
])
def test_a_malformed_agent_is_refused_not_defaulted(monkeypatch, agent, says):
    _with_raw(monkeypatch, {"run": _RUN, "agents": [agent]})
    with pytest.raises(config.AgentConfigError, match=says):
        config.tracked_agents()


def test_an_agent_listed_twice_is_refused(monkeypatch):
    a = {"name": "X", "registry": "a/x", "search_terms": [], "subreddits": [], "group": "g"}
    _with_raw(monkeypatch, {"run": _RUN, "agents": [a, dict(a)]})
    with pytest.raises(config.AgentConfigError, match="listed twice"):
        config.tracked_agents()


def test_a_group_with_no_agent_is_refused(monkeypatch):
    """A renamed group must not leave its old name taking empty turns."""
    a = {"name": "X", "registry": "a/x", "search_terms": [], "subreddits": [], "group": "g"}
    _with_raw(monkeypatch, {"run": {**_RUN, "group_turns": ["g", "old"]}, "agents": [a]})
    with pytest.raises(config.AgentConfigError, match="no agent is in"):
        config.tracked_agents()


def test_the_real_list_puts_every_agent_in_one_of_the_three_groups():
    """anooj's three archetypes (2026-11-12), the same keys as the page's grouping."""
    assert config.agent_run_rule().group_turns == ("works-for-you", "workspaces",
                                                   "coding-builders")
    by = {a.registry: a.group for a in config.tracked_agents()}
    assert by["anthropic/claude-cowork"] == by["openai/chatgpt-work"] == "workspaces"
    assert {r for r, g in by.items() if g == "coding-builders"} == {
        "anthropic/claude-code", "openai/openai-codex", "google/gemini-cli",
        "github/github-copilot", "google/google-antigravity"}


# ── the groups take turns ────────────────────────────────────────────────────

def _due(*ids_and_last):
    now = datetime(2026, 11, 12, 15, tzinfo=UTC)
    rows = [{"model_version_id": i, "display_name": i.upper(), "tracked": True,
             "in_window": True, "last_success": last} for i, last in ids_and_last]
    return scheduler.rank_due(rows, now)


def test_the_groups_take_turns_and_each_keeps_its_own_order():
    old, older = datetime(2026, 11, 8, tzinfo=UTC), datetime(2026, 11, 5, tzinfo=UTC)
    due = _due(("w1", None), ("w2", None), ("w3", older), ("c1", None), ("c2", old),
               ("c3", older), ("s1", old))
    group = {"w1": "w", "w2": "w", "w3": "w", "c1": "c", "c2": "c", "c3": "c", "s1": "s"}
    out = scheduler.take_turns(due, group, ("w", "s", "c"))
    # rank_due: first fetches, then the longest-stale - kept inside each group
    assert [d.model_version_id for d in out] == ["w1", "s1", "c1", "w2", "c3", "w3", "c2"]
    assert sorted(out, key=id) == sorted(due, key=id)  # a permutation: none added or dropped


def test_a_group_with_nothing_due_is_passed_over():
    due = _due(("c1", None), ("c2", None))
    assert [d.model_version_id for d in
            scheduler.take_turns(due, {"c1": "c", "c2": "c"}, ("w", "s", "c"))] == ["c1", "c2"]
    assert scheduler.take_turns([], {}, ("w",)) == []


def test_a_due_agent_with_no_group_raises_rather_than_dropping():
    with pytest.raises(ValueError, match="C1 has group None"):
        scheduler.take_turns(_due(("c1", None)), {}, ("w", "c"))


# ── the fetch ────────────────────────────────────────────────────────────────

def test_an_agent_takes_the_name_only_path():
    assert "agent" in fetch_model.MEDIA_KINDS


def test_an_agent_is_recognised_by_either_id_and_a_model_is_not(monkeypatch):
    import judge.tracked as tracked

    monkeypatch.setattr(tracked, "all_tracked", lambda conn: ())
    assert fetch_model._tracked_kind(None, "mv_x", "meta/meta-muse") == "agent"
    assert fetch_model._tracked_kind(None, "mv_x", "openai/gpt-6-astra") is None


def test_search_terms_come_right_after_the_primary_spelling():
    v = ["meta muse", "meta-muse", "metamuse"]
    assert fetch_model._with_search_terms(v, ("muse whatsapp",)) == [
        "meta muse", "muse whatsapp", "meta-muse", "metamuse"]
    assert fetch_model._with_search_terms(v, ("meta muse",)) == v  # never duplicated
    assert fetch_model._with_search_terms([], ("muse whatsapp",)) == []  # no name, no search


def test_own_subreddits_are_lower_cased_and_shared_ones_are_absent():
    by = {a.registry: a for a in config.tracked_agents()}
    assert by["xai/grok-bot"].subreddits == {"grokbot"}
    assert by["openclaw/openclaw"].subreddits == {"openclaw"}
    assert all("askclaw" not in a.subreddits and "chatgptpro" not in a.subreddits
               for a in by.values())


# ── the runner ───────────────────────────────────────────────────────────────

class _Conn:
    def execute(self, *a, **k):
        return self

    def fetchall(self):
        return []


def test_the_agent_list_is_fetched_and_a_missing_row_is_named(monkeypatch):
    rows = runner.due_rows(_Conn(), "agents")
    assert {r["registry"] for r in rows} == {a.registry for a in config.tracked_agents()}
    assert all(r.get("registry_row_missing") for r in rows)  # named, not dropped (rule 4)


def test_an_unknown_list_is_refused():
    with pytest.raises(ValueError, match="models' or 'agents"):
        runner.due_rows(_Conn(), "everything")


def test_the_workflow_runs_agents_on_their_own_schedule_and_issue():
    workflows = ROOT / ".github" / "workflows"
    wf = yaml.safe_load((workflows / "agent-fetches.yml").read_text(encoding="utf-8"))
    job = wf["jobs"]["fetch"]
    # Shared with every workflow that asks arXiv since 2026-12-07 (arXiv's rate
    # limit covers all our machines; tests/test_arxiv_and_x_terms_gate.py).
    assert wf["concurrency"]["group"] == "arxiv-requests"
    assert job["env"]["SCHEDULER_ISSUE"] == "${{ vars.AGENT_SCHEDULER_ISSUE }}"
    assert any("--list agents" in (s.get("run") or "") for s in job["steps"])
    model_wf = (workflows / "scheduled-fetches.yml").read_text(encoding="utf-8")
    assert "--list agents" not in model_wf


def test_the_agent_job_uses_the_runners_time_and_its_limits_nest():
    """2026-11-13: at 200 minutes the job launched 4 agents and cut one off. The
    limits must nest - launch deadline < fetch stop < job timeout <= GitHub's 360 -
    or a fetch is killed by GitHub before the runner can stop it and post."""
    import re

    workflows = ROOT / ".github" / "workflows"
    wf = yaml.safe_load((workflows / "agent-fetches.yml").read_text(encoding="utf-8"))
    job = wf["jobs"]["fetch"]
    run = next(s["run"] for s in job["steps"] if "--list agents" in (s.get("run") or ""))
    deadline = int(re.search(r"--deadline-minutes (\d+)", run).group(1))
    job_limit = int(re.search(r"--job-limit-minutes (\d+)", run).group(1))
    timeout = job["timeout-minutes"]
    assert deadline < job_limit < timeout <= 360
    assert timeout - job_limit >= 5, "room for setup and the summary post"
    model = yaml.safe_load((workflows / "scheduled-fetches.yml").read_text(encoding="utf-8"))
    assert timeout == model["jobs"]["fetch"]["timeout-minutes"]


# ── the ceiling holds inside a fetch (#618 review follow-up) ─────────────────

def _night(monkeypatch, *, which_rows, spent=0.30, cap="2.00", ceiling=0.40,
           groups=("g", "g", "g"), turns=("g",)):
    """A batch of three with a fake ledger at `spent`; returns each launch's kwargs."""
    import types

    import judge.spend_ledger as ledger

    monkeypatch.setenv("SCHEDULER_ENABLED", "1")
    monkeypatch.setenv("EXTRACTION_DAILY_BUDGET_USD", cap)
    monkeypatch.delenv("FETCH_EXTRACT", raising=False)
    monkeypatch.setattr(runner, "_read_only_dsn", lambda: "postgresql://x@h/db")

    class _Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr("psycopg.connect", lambda *a, **k: _Conn())
    rows = [{"model_version_id": m, "display_name": m.upper(), "tracked": True,
             "in_window": True, "last_success": None, "group": g}
            for m, g in zip(("a", "b", "c"), groups, strict=True)]
    monkeypatch.setattr(runner, "due_rows", lambda conn, which="models": (
        which_rows.append(which) or rows))
    def rule():
        return types.SimpleNamespace(enabled=True, run_spend_ceiling_usd=ceiling,
                                     group_turns=turns)
    rule.cache_clear = lambda: None  # the autouse fixture clears the real one's cache
    monkeypatch.setattr(config, "agent_run_rule", rule)
    monkeypatch.setattr(ledger, "spent_today", lambda *a, **k: spent)
    launches = []
    monkeypatch.setattr(runner, "run_one", lambda d, **k: launches.append(
                        {**k, "_id": d.model_version_id})
                        or {"_end": {"kind": "end", "status": "ok"}})
    monkeypatch.setattr(runner, "post_summary", lambda recs: None)
    monkeypatch.setattr(runner, "in_progress", lambda conn, now: set())
    return launches


def test_each_agent_fetch_is_launched_with_the_run_ceiling_as_its_budget(monkeypatch):
    """Spent $0.30 today when the run starts, ceiling $0.40: each agent fetch's own
    cap is $0.70 on the team-wide ledger, so a first fetch cannot run on to $2."""
    which = []
    launches = _night(monkeypatch, which_rows=which)
    assert runner.main(["--list", "agents"]) == 0
    assert which == ["agents"]
    assert [round(k["budget_usd"], 6) for k in launches] == [0.70, 0.70, 0.70]


def test_the_agent_budget_never_exceeds_the_daily_cap(monkeypatch):
    launches = _night(monkeypatch, which_rows=[], spent=1.80, cap="2.00")
    runner.main(["--list", "agents"])
    assert launches and all(k["budget_usd"] == 2.00 for k in launches)


def test_max_models_keeps_a_share_of_every_group(monkeypatch):
    """Turns come before --max-models: two of a, b (group w) and c (group c) is
    one from each group, not the first two in file order."""
    launches = _night(monkeypatch, which_rows=[], groups=("w", "w", "c"), turns=("w", "c"))
    assert runner.main(["--list", "agents", "--max-models", "2"]) == 0
    assert [k["_id"] for k in launches] == ["a", "c"]


def test_the_model_run_takes_no_turns(monkeypatch):
    """The model list has no groups: its order is rank_due's, unchanged."""
    launches = _night(monkeypatch, which_rows=[], groups=("w", "w", "c"), turns=("w", "c"))
    runner.main(["--max-models", "2"])
    assert [k["_id"] for k in launches] == ["a", "b"]


def test_the_model_run_keeps_the_daily_cap(monkeypatch):
    launches = _night(monkeypatch, which_rows=[])
    runner.main([])
    assert launches and all(k.get("budget_usd") is None for k in launches)


def test_run_one_lowers_only_the_child_budget(monkeypatch):
    """The lowered figure reaches the child's env and nowhere else."""
    import os

    monkeypatch.setenv("EXTRACTION_DAILY_BUDGET_USD", "2.00")
    seen = []

    class _Proc:
        returncode = 0

    monkeypatch.setattr(runner.subprocess, "run",
                        lambda cmd, **kw: seen.append(kw["env"]) or _Proc())
    monkeypatch.setattr(runner, "_end_record", lambda rid: None)
    due = scheduler.rank_due([{"model_version_id": "a", "display_name": "A", "tracked": True,
                               "in_window": True, "last_success": None}],
                             datetime.now(UTC))[0]
    runner.run_one(due, sources=None, development_write=False, budget_usd=0.7)
    runner.run_one(due, sources=None, development_write=False)
    assert seen[0]["EXTRACTION_DAILY_BUDGET_USD"] == "0.700000"
    assert seen[1]["EXTRACTION_DAILY_BUDGET_USD"] == "2.00"
    assert os.environ["EXTRACTION_DAILY_BUDGET_USD"] == "2.00"
