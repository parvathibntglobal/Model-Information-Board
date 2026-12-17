"""The coding lane's schedule, switch and write gate (2026-12-14).

No network, no database: GitHub is a fake and the run script's gate is read from its
functions. What these pin:
* the lane comes last in the nightly chain and never runs beside the three askers of
  the RapidAPI Reddit plan (contract/nightly_guard.yaml);
* its workflow joins the `arxiv-requests` group, is switched by CODING_LANE_ENABLED,
  and writes with ENVIRONMENT=staging and the staging database's secret only;
* the run script refuses a shared write without that environment (rule 12), and a
  source it cannot ask is skipped AND recorded, never fatal and never dropped.
"""

from __future__ import annotations

import importlib.util
import pathlib
from datetime import UTC, datetime

import pytest
import yaml

from scripts import nightly_guard as ng

ROOT = pathlib.Path(__file__).resolve().parents[1]
LANE = ROOT / ".github" / "workflows" / "coding-lane.yml"
HARVEST_PATH = ".github/workflows/industry-ai-harvest.yml"


def _at(day, hh, mm=0):
    return datetime(2026, 12, day, hh, mm, tzinfo=UTC)


def _wf(file):
    return yaml.safe_load((ROOT / ".github" / "workflows" / file).read_text(encoding="utf-8"))


NOTHING_RUNS = lambda file: (False, f"no nightly run of {file} is going")  # noqa: E731
NEVER = lambda e, since: False  # noqa: E731


def _finished(event, title, path=HARVEST_PATH):
    return {"id": 7, "event": event, "display_title": title, "path": path,
            "created_at": "2026-12-14T10:30:00Z"}


def _job(conclusion):
    return lambda run_id, name: {"name": name, "status": "completed", "conclusion": conclusion}


# ── the schedule ────────────────────────────────────────────────────────────


def test_the_lane_comes_last_and_never_runs_beside_the_reddit_askers():
    lane = ng.load_contract()["coding-lane.yml"]
    assert lane.waits_for == (
        "scheduled-fetches.yml", "agent-fetches.yml", "industry-ai-harvest.yml")
    assert set(lane.guard_events) == {"schedule", "workflow_run"}
    assert "nightly_dispatch" not in lane.counts_events
    for going in lane.waits_for:
        def busy(file, going=going):
            return (file == going, f"{file} run 9 is still going")

        run, why = ng.guard_decision(lane, "schedule", _at(14, 22), NEVER, still_running=busy)
        assert run is False and going in why, going
    run, _ = ng.guard_decision(lane, "schedule", _at(14, 22), NEVER, still_running=NOTHING_RUNS)
    assert run is True
    # A hand start is never guarded.
    run, _ = ng.guard_decision(lane, "workflow_dispatch", _at(14, 22), NEVER)
    assert run is True


def test_the_lane_follows_only_a_harvest_that_ran_and_not_twice_for_one_harvest():
    e = ng.load_contract()
    lane = e["coding-lane.yml"]
    harvest = _finished("workflow_run", "AI Watch")
    t = ng.trigger_verdict(e, harvest, _job("success"))
    run, _ = ng.guard_decision(lane, "workflow_run", _at(14, 16), NEVER, trigger=t,
                               still_running=NOTHING_RUNS)
    assert run is True
    # A harvest that stood down, or a test started by hand, starts nothing.
    for finished, job in ((harvest, _job("skipped")),
                          (_finished("workflow_dispatch", "AI Watch"), _job("success"))):
        t = ng.trigger_verdict(e, finished, job)
        run, _ = ng.guard_decision(lane, "workflow_run", _at(14, 16), NEVER, trigger=t,
                                   still_running=NOTHING_RUNS)
        assert run is False
    # The same harvest run starting a second lane run: real lane work since it began.
    t = ng.trigger_verdict(e, harvest, _job("success"))
    run, _ = ng.guard_decision(lane, "workflow_run", _at(14, 16), lambda en, since: True,
                               trigger=t, still_running=NOTHING_RUNS)
    assert run is False
    # The backup cron stands down once the lane did real work since the 04:00 window.
    run, _ = ng.guard_decision(lane, "schedule", _at(14, 22), lambda en, since: True,
                               still_running=NOTHING_RUNS)
    assert run is False


def test_the_lane_workflow_is_switched_joins_the_arxiv_group_and_writes_to_staging():
    wf = _wf("coding-lane.yml")
    text = LANE.read_text(encoding="utf-8")
    assert wf[True]["workflow_run"]["workflows"] == ["AI Watch"]
    assert wf[True]["schedule"] == [{"cron": "0 21 * * *"}]
    assert wf["concurrency"] == {"group": "arxiv-requests", "cancel-in-progress": False}
    # The switch: unset = nothing on a schedule; a hand start always runs.
    assert "CODING_LANE_ENABLED: ${{ vars.CODING_LANE_ENABLED }}" in text
    assert '"$CODING_LANE_ENABLED" != "1"' in text
    # The write gate: the staging environment, the shared database's secret, --shared.
    env = wf["jobs"]["fetch"]["env"]
    assert env["ENVIRONMENT"] == "staging"
    assert env["DATABASE_URL"] == "${{ secrets.STAGING_DATABASE_URL }}"
    assert "scripts/run_coding_lane.py $args" in text
    # Every topic in the contract runs, each into its own log (2026-12-17).
    from collect.coding_lane.config import load

    assert 'args="--topic $topic --shared"' in text
    loops = [line.strip() for line in text.splitlines()
             if line.strip().startswith("for topic in ")]
    assert len(loops) == 2, "the fetch and the summary each loop over the topics"
    for loop in loops:
        named = loop.removeprefix("for topic in ").removesuffix("; do").split()
        assert sorted(named) == sorted(load().topics), loop
    # The same GitHub token and provider keys as the AI Watch run.
    iai = _wf("industry-ai-harvest.yml")["jobs"]["harvest"]["env"]
    for key in ("GITHUB_TOKEN", "GH_TOKEN", "RAPIDAPI_KEY", "X_RAPIDAPI_KEY", "USER_AGENT",
                "REDDIT_PROVIDER", "SCRAPER_PROVIDER"):
        assert env[key] == iai[key], key
    # The cancelled-run report runs in this workflow's guard, like the other group members.
    steps = [s.get("run") for s in wf["jobs"]["guard"]["steps"]]
    assert "python -m scripts.queue_cancellations" in steps


def test_every_workflow_in_the_arxiv_group_is_one_queue_cancellations_reads():
    from scripts import queue_cancellations as q

    members = q.group_members("arxiv-requests", ROOT / ".github" / "workflows")
    assert "coding-lane.yml" in {getattr(m, "file", m) for m in members}


# ── the run script's write gate ─────────────────────────────────────────────


def _script():
    spec = importlib.util.spec_from_file_location(
        "run_coding_lane", ROOT / "scripts" / "run_coding_lane.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("environment", [None, "development", "production", "Dev"])
def test_a_shared_write_refuses_without_the_staging_environment(monkeypatch, environment):
    if environment is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example.net:5432/x")
    with pytest.raises(SystemExit, match="needs ENVIRONMENT=staging"):
        _script().shared_dsn()


def test_a_shared_write_needs_a_database_url_and_otherwise_returns_it(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit, match="needs DATABASE_URL"):
        _script().shared_dsn()
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example.net:5432/x")
    assert _script().shared_dsn() == "postgresql://u:p@db.example.net:5432/x"


def test_shared_and_dsn_together_and_shared_init_are_refused_before_any_request(monkeypatch):
    mod = _script()
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db.example.net:5432/x")
    with pytest.raises(SystemExit, match="give one"):
        mod.main(["--topic", "agent_instructions", "--shared", "--dsn",
                  "postgresql://u@localhost/x"])
    with pytest.raises(SystemExit, match="local database only"):
        mod.main(["--topic", "agent_instructions", "--shared", "--init"])


def test_a_run_with_neither_database_flag_is_refused(monkeypatch):
    with pytest.raises(SystemExit, match="there is no default"):
        _script().main(["--topic", "agent_instructions"])


# ── a source that cannot be asked ───────────────────────────────────────────


class _Contract:
    platforms = [{"id": "hackernews"}]
    feeds = []
    rulings = None


def test_an_expired_terms_ruling_skips_the_platform_and_records_it(monkeypatch):
    """X's ruling expired once (2026-12-07). The terms gate raises when the platform's
    runner is built; that platform is SKIPPED and every one of its queries is recorded
    with the reason, and the other platforms still run."""
    import dataclasses

    from collect.coding_lane import harvest as h
    from collect.coding_lane.config import load
    from collect.registry.assertions import TermsNotReviewedError

    cfg = load()

    class _Expired:
        def __init__(self, *a):
            raise TermsNotReviewedError("x-via-rapidapi-scraper: ruling expired 2026-12-07")

    class _Fine:
        def __init__(self, *a):
            pass

        def run(self, query, cfg, topic):
            return [], 1, "", None

        def close(self):
            pass

    monkeypatch.setitem(h._RUNNERS, "x", _Expired)
    monkeypatch.setitem(h._RUNNERS, "hackernews", _Fine)
    cfg = dataclasses.replace(cfg)
    got = h.harvest(cfg, topic="agent_instructions", platforms=["x", "hackernews"],
                    contract=_Contract(), store=None, client_factory=None, scheduled=False,
                    log=lambda s: None)
    skipped = [q for q in got.queries if q.platform == "x"]
    assert skipped and {q.status for q in skipped} == {"skipped"}
    assert all("expired" in q.detail for q in skipped)
    assert any(n.startswith("x: skipped") for n in got.notes)
    assert {q.status for q in got.queries if q.platform == "hackernews"} == {"ok"}

    status, detail = _script().outcome(got)
    assert status == "ok" and detail.startswith("x skipped (") and "expired" in detail


def test_a_run_where_nothing_succeeded_is_an_error_and_names_every_platform():
    from collect.coding_lane.harvest import Harvest, QueryStat

    got = Harvest(queries=[
        QueryStat("x:q", "x", "q", status="skipped", detail="ruling expired"),
        QueryStat("reddit:q", "reddit", "q", status="skipped", detail="RAPIDAPI_KEY is not set"),
    ])
    status, detail = _script().outcome(got)
    assert status == "error"
    assert "x skipped (ruling expired)" in detail and "reddit skipped" in detail


def test_failed_queries_are_named_and_the_run_still_stands():
    from collect.coding_lane.harvest import Harvest, QueryStat

    got = Harvest(queries=[
        QueryStat("a:1", "arxiv", "1", status="error", detail="HTTP 503"),
        QueryStat("a:2", "arxiv", "2", status="ok"),
        QueryStat("h:1", "hackernews", "1", status="ok"),
    ])
    status, detail = _script().outcome(got)
    assert status == "ok" and detail == "arxiv: 1 of 2 quer(ies) failed"
    assert _script().outcome(Harvest(queries=[QueryStat("h:1", "hackernews", "1")])) == ("ok", None)


def test_a_rate_limited_query_is_named_as_truncated():
    from collect.coding_lane.harvest import Harvest, QueryStat

    got = Harvest(queries=[
        QueryStat("g:1", "github", "1", status="rate_limited", detail="issues; rate-limited"),
        QueryStat("g:2", "github", "2", status="ok"),
    ])
    status, detail = _script().outcome(got)
    assert status == "ok"
    assert detail == "github: 1 of 2 quer(ies) rate-limited, results truncated"


def test_a_run_whose_only_queries_were_throttled_but_answered_is_truncated_not_failed():
    from collect.coding_lane.harvest import Harvest, QueryStat

    answered = QueryStat("g:1", "github", "1", status="rate_limited", got=40)
    status, detail = _script().outcome(Harvest(queries=[answered]))
    assert status == "ok" and "rate-limited, results truncated" in detail
    silent = QueryStat("g:1", "github", "1", status="rate_limited", got=0)
    assert _script().outcome(Harvest(queries=[silent]))[0] == "error"


def test_the_workflow_prints_githubs_rate_limit_before_and_after_and_never_fails_on_it():
    steps = {s.get("name"): s for s in _wf("coding-lane.yml")["jobs"]["fetch"]["steps"]}
    names = list(steps)
    before, after = "GitHub rate limit, before", "GitHub rate limit, after"
    assert names.index(before) < names.index("Fetch") < names.index(after)
    for name in (before, after):
        assert steps[name]["continue-on-error"] is True
        assert "gh api rate_limit" in steps[name]["run"]
        assert "GITHUB_STEP_SUMMARY" in steps[name]["run"]
    assert "always()" in steps[after]["if"]


# ── a scheduled run: feeds harvested by hand, and each platform's time (#755) ─


class _Quiet:
    def __init__(self, *a):
        pass

    def run(self, query, cfg, topic):
        return [], 1, "", None

    def close(self):
        pass


def _manual_feeds():
    from collect.registry.sources import load_sources

    return [f["id"] for f in load_sources().feeds if f.get("harvest") == "manual"]


def test_a_scheduled_run_leaves_the_hand_harvested_feeds_out_and_a_hand_run_reads_them():
    """Substack refuses the runner, so its feeds carry `harvest: manual`; on the runner
    each was an error every run (dry run 2026-12-15). The workflow's run (--shared) is
    scheduled and leaves them out before any request; a run by hand reads them."""
    from collect.coding_lane import harvest as h
    from collect.coding_lane.config import load

    cfg = load()
    manual = _manual_feeds()
    assert manual, "no `harvest: manual` feed in contract/sources.yaml: this test is empty"
    scheduled = [q for _, q in h.plan(cfg, ["feeds"], scheduled=True,
                                      topic="agent_instructions")]
    by_hand_run = [q for _, q in h.plan(cfg, ["feeds"], scheduled=False,
                                        topic="agent_instructions")]
    assert not set(manual) & set(scheduled)
    assert set(manual) <= set(by_hand_run)
    assert len(scheduled) + len(manual) == len(by_hand_run)
    assert h.by_hand(cfg, scheduled=True) == manual
    assert h.by_hand(cfg, scheduled=False) == []


def test_an_unknown_harvest_value_is_refused_not_read_as_scheduled(monkeypatch):
    from collect.coding_lane import harvest as h
    from collect.coding_lane.config import load
    from collect.registry import sources as reg

    real = reg.load_sources()

    class _Typo:
        feeds = [dict(real.feeds[0], harvest="manaul")]

    monkeypatch.setattr(reg, "load_sources", lambda: _Typo())
    with pytest.raises(ValueError, match="manaul"):
        h.plan(load(), ["feeds"], scheduled=True, topic="agent_instructions")


def test_a_left_out_feed_is_named_in_the_run_detail_and_never_counted_as_refused(monkeypatch):
    from collect.coding_lane import harvest as h
    from collect.coding_lane.config import load

    monkeypatch.setitem(h._RUNNERS, "feeds", _Quiet)
    got = h.harvest(load(), topic="agent_instructions", platforms=["feeds"],
                    contract=_Contract(), store=None, client_factory=None, scheduled=True,
                    log=lambda s: None)
    manual = _manual_feeds()
    assert got.left_out == manual
    assert not {q.query for q in got.queries} & set(manual)
    assert {q.status for q in got.queries} <= {"ok", "capped"}
    assert any(n.startswith(f"feeds: {len(manual)} feed(s) harvested by hand") for n in got.notes)
    status, detail = _script().outcome(got)
    assert status == "ok" and f"feeds: {len(manual)} harvested by hand" in detail


def test_each_platforms_time_is_recorded_logged_and_printed_at_the_end(monkeypatch):
    from collect.coding_lane import harvest as h
    from collect.coding_lane.config import load

    monkeypatch.setitem(h._RUNNERS, "hackernews", _Quiet)
    ticks = iter([100.0, 172.4])
    logged = []
    got = h.harvest(load(), topic="agent_instructions", platforms=["hackernews"],
                    contract=_Contract(), store=None, client_factory=None, scheduled=False,
                    log=logged.append, clock=lambda: next(ticks))
    assert got.seconds == {"hackernews": 72.4}
    assert logged[-1].endswith(", 1m 12s")
    assert _script().timing(got) == "time per platform: hackernews 1m 12s; fetch total 1m 12s"
    assert h.duration(41.3) == "41.3s"


def test_a_skipped_platform_still_has_its_time(monkeypatch):
    """A platform whose runner is refused still gets a time (a few ms), so the line
    names every platform the run was given."""
    from collect.coding_lane import harvest as h
    from collect.coding_lane.config import load

    class _Refused:
        def __init__(self, *a):
            raise RuntimeError("refused")

    monkeypatch.setitem(h._RUNNERS, "hackernews", _Refused)
    ticks = iter([5.0, 5.2])
    got = h.harvest(load(), topic="agent_instructions", platforms=["hackernews"],
                    contract=_Contract(), store=None, client_factory=None, scheduled=False,
                    log=lambda s: None, clock=lambda: next(ticks))
    assert got.seconds == {"hackernews": 0.2}
    assert {q.status for q in got.queries} == {"skipped"}
