"""The nightly guard (contract/nightly_guard.yaml, scripts/nightly_guard.py).

No network: GitHub is a fake. What these pin:
* the contract is read strictly (rule 12);
* "tonight" is ANCHORED: a `schedule` start counts from `window_opens_utc`, not a
  rolling span (#631 review: model ran in the afternoon, GitHub's model schedule
  fires 02:48); a `workflow_run` start counts from the finished run's creation;
* only a nightly start counts: a hand-started test holds nothing off;
* a `workflow_run` start follows only a finished run that did real nightly work
  (#631 review: a test started by hand must not start the full run after it);
* the Industry AI backup cron stands down while a nightly model or agent run goes;
* a run the guard stood down is NOT real work, so it cannot hold off the next;
* a run still waiting in its guard counts only if it is older (no mutual stand-down);
* the workflows are wired: guard job first, main job gated on it, crons where
  anooj put them, and model fetch -> agent fetch -> Industry AI has no loop
  (2026-12-14).
"""

from __future__ import annotations

import pathlib
from datetime import UTC, datetime

import pytest
import yaml

from scripts import nightly_guard as ng

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _at(day, hh, mm=0):
    return datetime(2026, 11, day, hh, mm, tzinfo=UTC)


def _entries():
    return ng.load_contract()


def _raw():
    return yaml.safe_load((ROOT / "contract" / "nightly_guard.yaml").read_text(encoding="utf-8"))


NOTHING_RUNS = lambda file: (False, f"no nightly run of {file} is going")  # noqa: E731
NEVER = lambda e, since: False  # noqa: E731


def _ok(created):
    return ng.Trigger(True, "the night's run ran", created)


# ── the contract ────────────────────────────────────────────────────────────


def test_the_contract_loads_and_names_its_workflows():
    e = _entries()
    assert set(e) == {
        "agent-fetches.yml",
        "scheduled-fetches.yml",
        "topic-harvest.yml",
        "industry-ai-harvest.yml",
        "evidence-feed.yml",
        "coding-lane.yml",
    }
    # 2026-12-14 (anooj): model fetch -> agent fetch -> Industry AI. The model fetch
    # is started by its cron only and waits for nothing; the agents by its finish only.
    model, agents = e["scheduled-fetches.yml"], e["agent-fetches.yml"]
    assert model.waits_for == () and model.guard_events == {"schedule"}
    assert agents.waits_for == () and agents.guard_events == {"workflow_run"}
    assert "workflow_run" in agents.counts_events
    # 2026-11-25 (#669 review), widened 2026-12-14: the AI Watch run never runs
    # beside the model or agent fetch, which share its RapidAPI Reddit plan and that
    # plan's per-minute limit.
    iai = e["industry-ai-harvest.yml"]
    assert iai.waits_for == ("scheduled-fetches.yml", "agent-fetches.yml")
    assert {"schedule", "workflow_run"} <= set(iai.guard_events)
    assert iai.window_opens == (4, 0)
    # The night begins at the model cron, for the model fetch and the runs that
    # follow it.
    for f in ("agent-fetches.yml", "scheduled-fetches.yml", "evidence-feed.yml"):
        assert e[f].window_opens == (4, 0), f


@pytest.mark.parametrize(
    "mutate, says",
    [
        (lambda r: r["workflows"]["agent-fetches.yml"].pop("counts_events"), "counts_events"),
        (lambda r: r["workflows"]["agent-fetches.yml"].pop("window_opens_utc"), "window_opens"),
        (lambda r: r["workflows"]["agent-fetches.yml"].pop("waits_for"), "waits_for"),
        (lambda r: r["workflows"]["agent-fetches.yml"].update(window_opens_utc="4am"), "HH:MM"),
        (lambda r: r["workflows"]["agent-fetches.yml"].update(window_opens_utc=4), "HH:MM"),
        (lambda r: r["workflows"]["agent-fetches.yml"].update(window_opens_utc="24:00"), "HH:MM"),
        (
            lambda r: r["workflows"]["agent-fetches.yml"].update(guard_events=["push"]),
            "guard_events",
        ),
        # A hand start is never guarded: a person asked for it.
        (
            lambda r: r["workflows"]["agent-fetches.yml"].update(
                guard_events=["workflow_dispatch"]
            ),
            "guard_events",
        ),
        # Counting every hand start is the defect #631's review found; refused by name.
        (
            lambda r: r["workflows"]["agent-fetches.yml"].update(
                counts_events=["schedule", "workflow_dispatch"]
            ),
            "counts_events",
        ),
        (
            lambda r: r["workflows"]["scheduled-fetches.yml"].update(waits_for="ci.yml"),
            "waits_for",
        ),
        (lambda r: r["workflows"]["industry-ai-harvest.yml"].pop("run_days"), "run_days"),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].pop("chained_counts_from"),
            "chained_counts_from",
        ),
        (
            lambda r: r["workflows"]["agent-fetches.yml"].update(chained_counts_from="anchor"),
            "chained_counts_from",
        ),
        (lambda r: r["workflows"]["industry-ai-harvest.yml"].update(run_days=[]), "run_days"),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].update(run_days=["monday"]),
            "run_days",
        ),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].update(run_days=["mon", "mon"]),
            "run_days",
        ),
        (
            lambda r: r["workflows"]["scheduled-fetches.yml"].update(
                waits_for="scheduled-fetches.yml"
            ),
            "waits_for",
        ),
        # A list (2026-12-14) is held to the same rules, and an empty one is refused:
        # `null` says "none", so `[]` can only be a list that lost its entries.
        (lambda r: r["workflows"]["industry-ai-harvest.yml"].update(waits_for=[]), "waits_for"),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].update(
                waits_for=["scheduled-fetches.yml", "ci.yml"]
            ),
            "waits_for",
        ),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].update(
                waits_for=["agent-fetches.yml", "agent-fetches.yml"]
            ),
            "waits_for",
        ),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].update(
                waits_for=["industry-ai-harvest.yml"]
            ),
            "waits_for",
        ),
        (
            lambda r: r["workflows"]["industry-ai-harvest.yml"].update(
                waits_for={"scheduled-fetches.yml": 1}
            ),
            "waits_for",
        ),
    ],
)
def test_a_missing_or_wrong_setting_is_refused(mutate, says):
    raw = _raw()
    mutate(raw)
    with pytest.raises(ng.GuardConfigError, match=says):
        ng.parse_contract(raw)


# ── tonight ─────────────────────────────────────────────────────────────────


def test_the_window_is_anchored_not_rolling():
    """#631 review, Parvathi: GitHub's model schedule has arrived as late as
    02:48. After an afternoon model fetch, a rolling 12 hours lets that second
    run through, after UTC midnight, on the next day's budget. Anchored at the
    model cron, it stands down."""
    model = _entries()["scheduled-fetches.yml"]
    real_runs = [_at(14, 16, 30)]  # the afternoon's model fetch

    def did_real_work(e, since):
        return any(t >= since for t in real_runs)

    run, why = ng.guard_decision(
        model, "schedule", _at(15, 2, 48), did_real_work, still_running=NOTHING_RUNS
    )
    assert run is False, why
    assert "2026-11-14 04:00Z" in why

    # ... and the NEXT day's model schedule still runs.
    run, why = ng.guard_decision(model, "schedule", _at(15, 16, 35), did_real_work)
    assert run is True, why


def test_a_chained_start_counts_from_the_finished_run_not_the_anchor():
    """A backup model fetch fired near 02:00 ends after 04:00, and its feed ran
    at 08:00 - inside the next night's window. Counted from the anchor, that feed
    would hold off the next night's feed; counted from the model run that
    finished, it does not."""
    feed = _entries()["evidence-feed.yml"]
    feed_ran = [_at(15, 8, 0)]

    def did_real_work(e, since):
        return any(t >= since for t in feed_ran)

    run, why = ng.guard_decision(
        feed,
        "workflow_run",
        _at(15, 22, 30),
        did_real_work,
        trigger=_ok(_at(15, 16, 30)),  # tonight's model fetch
    )
    assert run is True, why
    # A second feed for the SAME model run is the duplicate, and stands down.
    run, _ = ng.guard_decision(
        feed, "workflow_run", _at(15, 9, 0), did_real_work, trigger=_ok(_at(15, 2, 0))
    )
    assert run is False


def test_ai_watch_runs_once_a_run_day_however_many_chains_reach_it():
    """2026-12-17: on Wed 16 Dec 2026 AI Watch ran twice. GitHub started Tuesday's
    model fetch at 23:54, so that chain reached AI Watch at 07:13 Wednesday, inside
    Wednesday's window; Wednesday's own chain reached it again at 23:13. Counted from
    the finished agent run (created 20:15), the morning run was not a duplicate.
    `chained_counts_from: window` counts from Wednesday's 04:00 instead. 18 Nov 2026
    is a Wednesday."""
    e = _entries()
    iai = e["industry-ai-harvest.yml"]
    assert iai.chained_counts_from == "window"
    assert {f for f, x in e.items() if x.chained_counts_from == "window"} == {
        "industry-ai-harvest.yml"}, "every other workflow keeps #631's rule"
    morning = [_at(18, 7, 13)]

    def did_real_work(entry, since):
        return any(t >= since for t in morning)

    run, why = ng.guard_decision(iai, "workflow_run", _at(18, 23, 13), did_real_work,
                                 trigger=_ok(_at(18, 20, 15)), still_running=NOTHING_RUNS)
    assert run is False and "2026-11-18 04:00Z" in why, why
    # The first chain of the day still runs.
    run, why = ng.guard_decision(iai, "workflow_run", _at(18, 7, 13), NEVER,
                                 trigger=_ok(_at(18, 5, 13)), still_running=NOTHING_RUNS)
    assert run is True, why
    # The same two chains under #631's rule: the second would have run (the bug).
    as_before = ng.Entry(*[getattr(iai, f) for f in (
        "file", "job", "window_opens", "waits_for", "guard_events", "counts_events",
        "run_days")], "trigger")
    run, _ = ng.guard_decision(as_before, "workflow_run", _at(18, 23, 13), did_real_work,
                               trigger=_ok(_at(18, 20, 15)), still_running=NOTHING_RUNS)
    assert run is True


def test_the_industry_ai_backup_stands_down_while_a_model_or_agent_run_goes():
    """2026-12-14: the 17:00 backup fires 3-10 hours late, into the model fetch or
    the agents after it. Either one going stands it down, whichever it is; the
    chain then starts it."""
    iai = _entries()["industry-ai-harvest.yml"]
    for going in ("scheduled-fetches.yml", "agent-fetches.yml"):
        def busy(file, going=going):
            return (file == going, f"{file} run 9 is still going")

        # 16 Nov 2026 is a Monday, one of AI Watch's run days (#753).
        run, why = ng.guard_decision(iai, "schedule", _at(16, 22, 0), NEVER, still_running=busy)
        assert run is False and going in why, going
    # Neither running and no harvest today: the backup runs.
    run, _ = ng.guard_decision(iai, "schedule", _at(16, 22, 0), NEVER, still_running=NOTHING_RUNS)
    assert run is True


def test_a_workflow_that_waits_for_another_needs_the_check():
    iai = _entries()["industry-ai-harvest.yml"]
    # A Monday (16 Nov 2026): on a day it does not run, it stands down before it asks.
    with pytest.raises(ValueError, match="waits for"):
        ng.guard_decision(iai, "schedule", _at(16, 19), NEVER)


def test_a_guarded_start_stands_down_after_real_work_and_a_hand_start_runs():
    entries = _entries()
    ran = lambda e, since: True  # noqa: E731
    now = _at(14, 19)
    model, agents = entries["scheduled-fetches.yml"], entries["agent-fetches.yml"]
    assert ng.guard_decision(model, "schedule", now, ran)[0] is False
    assert ng.guard_decision(agents, "workflow_run", now, ran, trigger=_ok(_at(14, 10)))[0] is False
    for e in (model, agents):
        assert ng.guard_decision(e, "workflow_dispatch", now, ran)[0] is True


def test_a_guarded_workflow_run_without_the_finished_runs_verdict_is_refused():
    e = _entries()["agent-fetches.yml"]
    with pytest.raises(ValueError, match="verdict"):
        ng.guard_decision(e, "workflow_run", _at(14, 19), NEVER, still_running=NOTHING_RUNS)


# ── which starts count ──────────────────────────────────────────────────────


def test_only_a_nightly_hand_start_counts():
    agent = _entries()["agent-fetches.yml"]
    assert ng.counted_start(
        agent, {"event": "workflow_dispatch", "display_title": "Agent fetches (nightly)"}
    )
    assert not ng.counted_start(
        agent, {"event": "workflow_dispatch", "display_title": "Agent fetches"}
    )
    assert ng.counted_start(agent, {"event": "workflow_run", "display_title": "Agent fetches"})
    # No cron, so a `schedule` start of the agents is not one of its nights.
    assert not ng.counted_start(agent, {"event": "schedule", "display_title": "Agent fetches"})
    feed = _entries()["evidence-feed.yml"]
    assert not ng.counted_start(
        feed, {"event": "workflow_dispatch", "display_title": "Evidence feed (nightly)"}
    )


# ── the run that finished, for a workflow_run start ─────────────────────────


def _finished(event, title, run_id=7, path=".github/workflows/agent-fetches.yml"):
    return {
        "id": run_id,
        "event": event,
        "display_title": title,
        "path": path,
        "created_at": "2026-11-14T10:30:00Z",
    }


def _job(conclusion):
    return lambda run_id, name: {"name": name, "status": "completed", "conclusion": conclusion}


MODEL_PATH = ".github/workflows/scheduled-fetches.yml"


def test_a_test_start_does_not_start_the_next_link():
    """#631 review, Parvathi: a test started by hand (with `max_models`) must not
    start the full run after it. 2026-12-14: a model test does not start the
    agents, and an agent test does not start the AI Watch run."""
    e = _entries()
    for finished, nxt in (
        (_finished("workflow_dispatch", "Scheduled fetches", path=MODEL_PATH), "agent-fetches.yml"),
        (_finished("workflow_dispatch", "Agent fetches"), "industry-ai-harvest.yml"),
    ):
        t = ng.trigger_verdict(e, finished, _job("success"))
        assert t.ok is False and "not a nightly start" in t.why
        run, _ = ng.guard_decision(
            e[nxt], "workflow_run", _at(12, 6, 30), NEVER, trigger=t, still_running=NOTHING_RUNS
        )
        assert run is False, nxt


def test_the_nightly_model_run_starts_the_agents_and_theirs_the_industry_ai_harvest():
    e = _entries()
    for finished, nxt in (
        (_finished("schedule", "Scheduled fetches", path=MODEL_PATH), "agent-fetches.yml"),
        (
            _finished("workflow_dispatch", "Scheduled fetches (nightly)", path=MODEL_PATH),
            "agent-fetches.yml",
        ),
        (_finished("workflow_run", "Agent fetches"), "industry-ai-harvest.yml"),
        (_finished("workflow_dispatch", "Agent fetches (nightly)"), "industry-ai-harvest.yml"),
    ):
        t = ng.trigger_verdict(e, finished, _job("success"))
        assert t.ok is True and t.created == _at(14, 10, 30)
        # It finished badly: the next link still follows. A failed run did real
        # work and is not a reason to skip the next one.
        assert ng.trigger_verdict(e, finished, _job("failure")).ok is True
        # Decided on a Monday (16 Nov 2026), one of AI Watch's run days (#753).
        run, why = ng.guard_decision(
            e[nxt], "workflow_run", _at(16, 16), NEVER, trigger=t, still_running=NOTHING_RUNS
        )
        assert run is True, why


def test_a_schedule_run_that_stood_down_starts_nothing():
    """A late model `schedule` that finds the models already ran stands down within
    a minute; following it would start a second agent run that night."""
    e = _entries()
    stood_down = _finished("schedule", "Scheduled fetches", path=MODEL_PATH)
    t = ng.trigger_verdict(e, stood_down, _job("skipped"))
    assert t.ok is False and "stood down" in t.why
    assert ng.trigger_verdict(e, stood_down, lambda run_id, name: None).ok is False


def test_the_chain_has_no_loop():
    """2026-12-14: model fetch -> agent fetch -> AI Watch run. Until then the
    agents started the model fetch; with both directions wired, every model run
    would start an agent run that starts another model run. Read from the
    workflows' own `on.workflow_run`, so a trigger added back is caught here."""
    by_name = {}
    for file in _entries():
        by_name[_wf(file)["name"]] = file
    follows = {}  # file -> the files whose finish starts it
    for file in _entries():
        names = (_wf(file)[True].get("workflow_run") or {}).get("workflows") or []
        follows[file] = {by_name[n] for n in names}
    assert follows["agent-fetches.yml"] == {"scheduled-fetches.yml"}
    assert follows["industry-ai-harvest.yml"] == {"agent-fetches.yml"}
    assert follows["scheduled-fetches.yml"] == set()
    assert follows["coding-lane.yml"] == {"industry-ai-harvest.yml"}

    def reaches(start, target, seen=()):
        return any(
            nxt == target or (nxt not in seen and reaches(nxt, target, (*seen, nxt)))
            for nxt, before in follows.items()
            if start in before
        )

    for file in follows:
        assert not reaches(file, file), f"{file} starts itself through the chain"


def test_the_feed_follows_only_a_model_fetch_that_ran():
    e = _entries()
    path = MODEL_PATH
    model_run = _finished("schedule", "Scheduled fetches", path=path)
    assert ng.trigger_verdict(e, model_run, _job("success")).ok is True
    assert ng.trigger_verdict(e, model_run, _job("skipped")).ok is False
    model_test = _finished("workflow_dispatch", "Scheduled fetches", path=path)
    assert ng.trigger_verdict(e, model_test, _job("success")).ok is False


def test_a_finished_run_from_an_unlisted_workflow_is_refused():
    with pytest.raises(SystemExit, match="refusing to guess"):
        ng.trigger_verdict(
            _entries(),
            _finished("schedule", "X", path=".github/workflows/ci.yml"),
            _job("success"),
        )


# ── against GitHub's run list ───────────────────────────────────────────────


class _FakeGH:
    """Runs of one workflow, each with its run status and its main job."""

    repo = "o/r"

    def __init__(self, runs):
        # [(id, event, job_status, job_conclusion, display_title, run_status)];
        # job_status None = no main job yet
        defaults = ("Scheduled fetches", "completed")
        self.runs = [r + defaults[len(r) - 4 :] for r in runs]
        #: run id -> created_at, for the runs a test dates; absent = no time given
        self.created: dict[int, str] = {}

    def get(self, path):
        if "/jobs" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            st, concl = next((r[2], r[3]) for r in self.runs if r[0] == rid)
            return {
                "jobs": [] if st is None else [{"name": "fetch", "status": st, "conclusion": concl}]
            }
        return {
            "workflow_runs": [
                {"id": i, "event": ev, "display_title": t, "status": s}
                | ({"created_at": self.created[i]} if i in self.created else {})
                for i, ev, _, _, t, s in self.runs
            ]
        }


ENTRY = ng.Entry(
    "scheduled-fetches.yml",
    "fetch",
    (4, 0),
    (),
    frozenset({"schedule", "workflow_run"}),
    frozenset({"schedule", "workflow_run", "nightly_dispatch"}),
    frozenset(range(7)),
    "trigger",
)
SINCE = _at(14, 4)


def test_a_stood_down_run_is_not_real_work():
    gh = _FakeGH([(10, "schedule", "completed", "skipped")])
    assert ng.real_work_checker(gh, this_run_id=20)(ENTRY, SINCE) is False


def test_a_finished_or_running_main_job_is_real_work():
    for conclusion in ("success", "failure"):
        gh = _FakeGH([(10, "workflow_run", "completed", conclusion)])
        assert ng.real_work_checker(gh, this_run_id=20)(ENTRY, SINCE)
    gh = _FakeGH([(30, "schedule", "in_progress", None)])
    assert ng.real_work_checker(gh, this_run_id=20)(ENTRY, SINCE)


def test_a_hand_started_test_is_not_real_work_and_a_nightly_one_is():
    test = [(10, "workflow_dispatch", "completed", "success", "Scheduled fetches")]
    assert ng.real_work_checker(_FakeGH(test), this_run_id=20)(ENTRY, SINCE) is False
    nightly = [(10, "workflow_dispatch", "completed", "success", "Scheduled fetches (nightly)")]
    assert ng.real_work_checker(_FakeGH(nightly), this_run_id=20)(ENTRY, SINCE) is True


def test_a_run_still_in_its_guard_counts_only_if_older():
    """Two runs starting together must not both stand down."""
    waiting = [(10, "schedule", None, None)]
    assert ng.real_work_checker(_FakeGH(waiting), this_run_id=20)(ENTRY, SINCE) is True
    assert ng.real_work_checker(_FakeGH(waiting), this_run_id=5)(ENTRY, SINCE) is False


def test_under_window_only_a_run_that_succeeded_uses_up_the_day():
    """Review of `chained_counts_from: window` (2026-12-17): a failed or cancelled
    AI Watch run must not stand the day's later chain down, or a bad morning (X
    down, a timeout) could not be made up. Under `trigger` it still counts."""
    import dataclasses

    once = dataclasses.replace(ENTRY, chained_counts_from="window")
    for conclusion in ("failure", "cancelled", "timed_out"):
        gh = _FakeGH([(10, "workflow_run", "completed", conclusion)])
        assert ng.real_work_checker(gh, this_run_id=20)(once, SINCE) is False, conclusion
        assert ng.real_work_checker(gh, this_run_id=20)(ENTRY, SINCE) is True, conclusion
    gh = _FakeGH([(10, "workflow_run", "completed", "success")])
    assert ng.real_work_checker(gh, this_run_id=20)(once, SINCE) is True
    # One still going counts under both: it may yet succeed.
    gh = _FakeGH([(10, "workflow_run", "in_progress", None)])
    assert ng.real_work_checker(gh, this_run_id=20)(once, SINCE) is True


def test_this_run_and_uncounted_events_are_ignored():
    gh = _FakeGH([(20, "schedule", "completed", "success")])
    assert ng.real_work_checker(gh, this_run_id=20)(ENTRY, SINCE) is False
    weekly_only = ng.Entry(
        "evidence-feed.yml",
        "fetch",
        (4, 0),
        (),
        frozenset({"workflow_run"}),
        frozenset({"workflow_run"}),
        frozenset(range(7)),
        "trigger",
    )
    gh = _FakeGH([(10, "schedule", "completed", "success")])
    assert ng.real_work_checker(gh, this_run_id=20)(weekly_only, SINCE) is False


CHECK_NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def _checker(gh, e, hours=24):
    return ng.running_checker(gh, e, stale_queued_hours=hours, now=lambda: CHECK_NOW)


def test_only_a_going_nightly_agent_run_holds_the_industry_ai_backup():
    e = _entries()
    going = ("workflow_run", "in_progress", None, "Agent fetches", "in_progress")
    check = _checker(_FakeGH([(5, *going)]), e)
    assert check("agent-fetches.yml")[0] is True
    # A hand-started test that is going does not hold the harvest off.
    test = ("workflow_dispatch", "in_progress", None, "Agent fetches", "in_progress")
    assert _checker(_FakeGH([(5, *test)]), e)("agent-fetches.yml")[0] is False
    # Nor does a finished run, or a run whose guard already stood it down.
    done = ("workflow_run", "completed", "success", "Agent fetches", "completed")
    assert _checker(_FakeGH([(5, *done)]), e)("agent-fetches.yml")[0] is False
    closing = ("workflow_run", "completed", "skipped", "Agent fetches", "in_progress")
    assert _checker(_FakeGH([(5, *closing)]), e)("agent-fetches.yml")[0] is False


# A run that never started (#505, run 47900492320) ---------------------------

STUCK = ("workflow_run", None, None, "Industry AI harvest", "queued")
FILE = "industry-ai-harvest.yml"


def _stuck(created, *more):
    gh = _FakeGH([(47900492320, *STUCK), *more])
    if created is not None:
        gh.created[47900492320] = created
    return gh


def test_a_run_queued_past_the_limit_with_no_job_is_passed_over_and_named():
    busy, why = _checker(_stuck("2026-12-07T19:25:43Z"), _entries())(FILE)
    assert busy is False
    assert ng.PASSED_OVER in why and "47900492320" in why
    assert "queued for 209 h with no job started" in why and "24 h" in why


def test_a_run_queued_within_the_limit_still_holds():
    # 23 h 59 min before CHECK_NOW, and exactly 24 h: neither is over the limit.
    for created in ("2026-12-15T12:01:00Z", "2026-12-15T12:00:00Z"):
        busy, why = _checker(_stuck(created), _entries())(FILE)
        assert busy is True and ng.PASSED_OVER not in why


def test_a_queued_run_with_no_readable_time_still_holds():
    """Rule 6: a missing time is not read as old."""
    for created in (None, "", "not a time", "2026-12-07T19:25:43"):
        busy, _ = _checker(_stuck(created), _entries())(FILE)
        assert busy is True


def test_an_old_run_that_has_a_job_or_is_in_progress_still_holds():
    e = _entries()
    old = "2026-12-07T19:25:43Z"
    # Queued, but its guard job exists: it started, so it is not this case.
    gh = _FakeGH([(7, "workflow_run", "queued", None, "Industry AI harvest", "queued")])
    gh.created[7] = old
    assert _checker(gh, e)(FILE)[0] is True
    # In progress with no job listed: never passed over.
    gh = _FakeGH([(7, "workflow_run", None, None, "Industry AI harvest", "in_progress")])
    gh.created[7] = old
    assert _checker(gh, e)(FILE)[0] is True


def test_a_going_run_behind_a_stuck_one_holds_and_the_stuck_one_is_still_named():
    going = (8, "workflow_run", "in_progress", None, "AI Watch", "in_progress")
    busy, why = _checker(_stuck("2026-12-07T19:25:43Z", going), _entries())(FILE)
    assert busy is True and "run 8 " in why
    assert ng.PASSED_OVER in why and "47900492320" in why


def test_the_guards_line_says_which_run_it_passed_over():
    e = _entries()
    lane = e["coding-lane.yml"]
    check = _checker(_stuck("2026-12-07T19:25:43Z"), e)

    def still_running(file):
        return check(file) if file == FILE else (False, f"no nightly run of {file} is going")

    run, why = ng.guard_decision(lane, "schedule", _at(16, 21, 0), NEVER,
                                 still_running=still_running)
    assert run is True
    assert ng.PASSED_OVER in why and "47900492320" in why
    # Standing down for its own reason, it still says so.
    run, why = ng.guard_decision(lane, "schedule", _at(16, 21, 0), lambda *_: True,
                                 still_running=still_running)
    assert run is False and "47900492320" in why


def test_the_limit_is_required_and_never_defaulted():
    assert ng.load_stale_queued_hours() == 24
    for bad in ({}, {"stale_queued_hours": None}, {"stale_queued_hours": 0},
                {"stale_queued_hours": True}, {"stale_queued_hours": "24"},
                {"stale_queued_hours": 2.5}, None):
        with pytest.raises(ng.GuardConfigError, match="stale_queued_hours"):
            ng.parse_stale_queued_hours(bad)
    import inspect

    assert inspect.signature(ng.running_checker).parameters["stale_queued_hours"].default \
        is inspect.Parameter.empty


# ── the workflows ───────────────────────────────────────────────────────────


def _wf(file):
    return yaml.safe_load((ROOT / ".github" / "workflows" / file).read_text(encoding="utf-8"))


def test_the_industry_ai_harvest_follows_only_an_agent_run_that_ran():
    """#669 review, moved one link along 2026-12-14: the agent fetch's finish starts
    the harvest, and an agent run that stood down starts nothing."""
    e = _entries()
    iai = e["industry-ai-harvest.yml"]
    # 16 Nov 2026 is a Monday, one of AI Watch's run days (#753).
    agent_run = _finished("workflow_run", "Agent fetches")
    t = ng.trigger_verdict(e, agent_run, _job("success"))
    run, _ = ng.guard_decision(iai, "workflow_run", _at(16, 16), NEVER, trigger=t,
                               still_running=NOTHING_RUNS)
    assert run is True
    stood_down = ng.trigger_verdict(e, agent_run, _job("skipped"))
    run, _ = ng.guard_decision(iai, "workflow_run", _at(16, 16), NEVER, trigger=stood_down,
                               still_running=NOTHING_RUNS)
    assert run is False


def test_the_industry_ai_cadence_names_the_guards_run_days():
    """#753 review, point 1: `run.cadence` (what the Info view's "How it works" says)
    and the guard's `run_days` (what actually stands a start down, and what "When it
    runs" says) must name the same days, or the page contradicts itself."""
    days = {"daily": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
            "mon_wed_fri": ["mon", "wed", "fri"]}
    iai = yaml.safe_load((ROOT / "contract/industry_ai.yaml").read_text(encoding="utf-8"))
    guard = yaml.safe_load((ROOT / "contract/nightly_guard.yaml").read_text(encoding="utf-8"))
    cadence = iai["run"]["cadence"]
    assert cadence in days, f"add {cadence!r} here and to cadenceDays in IndustryAIInfo.jsx"
    assert guard["workflows"]["industry-ai-harvest.yml"]["run_days"] == days[cadence]


def test_ai_watch_runs_on_monday_wednesday_and_friday_only():
    """2026-12-14 (Parvathi, #747): AI Watch is one run three times a week. A
    scheduled or chained start on another day stands down; a hand start always runs;
    a backup cron GitHub starts after midnight belongs to the night it was for."""
    e = _entries()
    iai = e["industry-ai-harvest.yml"]
    assert iai.run_days == frozenset({0, 2, 4})
    for f, entry in e.items():
        if f != "industry-ai-harvest.yml":
            assert entry.run_days == frozenset(range(7)), f
    t = ng.trigger_verdict(e, _finished("workflow_run", "Agent fetches"), _job("success"))
    # 16-22 Nov 2026 is Monday to Sunday.
    for day, runs in ((16, True), (17, False), (18, True), (19, False), (20, True),
                      (21, False), (22, False)):
        run, why = ng.guard_decision(iai, "workflow_run", _at(day, 12), NEVER, trigger=t,
                                     still_running=NOTHING_RUNS)
        assert run is runs, (day, why)
        run, why = ng.guard_decision(iai, "schedule", _at(day, 21), NEVER,
                                     still_running=NOTHING_RUNS)
        assert run is runs, (day, why)
    run, why = ng.guard_decision(iai, "schedule", _at(17, 21), NEVER,
                                 still_running=NOTHING_RUNS)
    assert "mon, wed, fri only" in why and "tue" in why
    # Friday's backup cron started at 02:00 on Saturday is still Friday's night.
    assert ng.guard_decision(iai, "schedule", _at(21, 2), NEVER,
                             still_running=NOTHING_RUNS)[0] is True
    # A hand start on a Tuesday is never guarded.
    assert ng.guard_decision(iai, "workflow_dispatch", _at(17, 12), NEVER)[0] is True


def test_every_workflow_is_wired_to_the_guard():
    for file, entry in _entries().items():
        wf = _wf(file)
        jobs = wf["jobs"]
        assert list(jobs)[0] == "guard", file
        assert f"scripts/nightly_guard.py --workflow {file}" in jobs["guard"]["steps"][-1]["run"]
        main = jobs[entry.job]
        assert main["needs"] == "guard", file
        assert main["if"] == "needs.guard.outputs.run == 'true'", file
        assert wf["permissions"]["actions"] == "read", file
    agents = _wf("agent-fetches.yml")
    assert agents[True]["workflow_run"]["workflows"] == ["Scheduled fetches"]  # `on:` is True
    assert "workflow_run" not in _wf("scheduled-fetches.yml")[True]
    assert agents["name"] == "Agent fetches"
    assert _wf("scheduled-fetches.yml")["name"] == "Scheduled fetches"
    iai = _wf("industry-ai-harvest.yml")
    assert iai[True]["workflow_run"]["workflows"] == ["Agent fetches"]


def test_the_crons_are_where_anooj_put_them():
    """2026-11-25 (anooj): the model fetch's own cron, 04:00 UTC, is its trigger, so
    even a start 10 hours late ends inside the UTC day the extraction cap counts.
    The agent fetch has no cron: by hand only until 2026-12-14, and since then the
    model fetch's finish starts it. (2026-11-13, #631: the agents had 04:00 and the
    model fetch a 16:00 backup behind them.)"""
    assert "schedule" not in _wf("agent-fetches.yml")[True]
    assert _wf("scheduled-fetches.yml")[True]["schedule"] == [{"cron": "0 4 * * *"}]
    # The model cron is not later than the day's window opening it counts from, so
    # its run is never counted against the previous day's.
    assert _entries()["scheduled-fetches.yml"].window_opens == (4, 0)


def test_every_workflow_counting_a_nightly_hand_start_can_be_given_one():
    """The guard can only tell a stand-in for the night by the run name, and
    GitHub refuses a start carrying an input the workflow does not declare."""
    key, value = ng.NIGHTLY_INPUT
    for file, entry in _entries().items():
        if "nightly_dispatch" not in entry.counts_events:
            continue
        wf = _wf(file)
        assert key in (wf[True]["workflow_dispatch"] or {}).get("inputs", {}), file
        run_name = wf["run-name"]
        assert f"inputs.{key} == '{value}'" in run_name, file
        assert f"'{{0}}{ng.NIGHTLY_SUFFIX}'" in run_name, file
