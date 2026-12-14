"""A run of the arXiv concurrency group cancelled before it started is said (#722 review).

scripts/queue_cancellations.py, contract/nightly_guard.yaml `queue_cancellations`.
No network: GitHub is a fake. What these pin:
* the contract block is read strictly (rule 12), and its group is the one the arXiv
  workflows share, found from the workflows themselves;
* only a run cancelled with ZERO jobs is reported: one that started had its own
  summary (checked on this repo's CI runs 2026-12-08: 3 known zero-job cancels found,
  1 started-then-cancelled run left out);
* each report says whether the night's work happened anyway (a cancelled duplicate)
  or did not (a lost night), and a hand-started test is not called a lost night;
* each run is posted once: a run whose marker is already on the issue is not posted
  again, and nothing new posts nothing;
* every workflow in the group runs the step in its guard job, before the guard, and
  the step can never stop the run (`continue-on-error`).
"""

from __future__ import annotations

import pathlib
from datetime import UTC, datetime

import pytest
import yaml

from scripts import nightly_guard as ng
from scripts import queue_cancellations as q

ROOT = pathlib.Path(__file__).resolve().parents[1]
GROUP_FILES = ["agent-fetches.yml", "coding-lane.yml", "scheduled-fetches.yml",
               "topic-harvest.yml"]
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
JOB_DONE = [{"name": "fetch", "status": "completed", "conclusion": "success"}]


def _wf(name):
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


class FakeGitHub:
    repo = "o/r"

    def __init__(self, runs, comments=()):
        # runs: (id, file, event, created ISO, conclusion, jobs)
        self.runs = runs
        self.comments = [{"body": b} for b in comments]
        self.posted = []
        self.current_runs = {}  # run id -> the run as /actions/runs/{id} returns it

    def get(self, path):
        if "/issues/" in path:
            return self.comments
        if "/actions/runs/" in path and "/jobs" not in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            return self.current_runs[rid]
        if "/jobs" in path:
            rid = int(path.split("/runs/")[1].split("/")[0])
            jobs = next(r[5] for r in self.runs if r[0] == rid)
            return {"total_count": len(jobs), "jobs": jobs}
        file = path.split("/actions/workflows/")[1].split("/")[0]
        rows = [r for r in self.runs if r[1] == file]
        if "status=cancelled" in path:
            rows = [r for r in rows if r[4] == "cancelled"]
        return {
            "workflow_runs": [
                {
                    "id": rid,
                    "event": ev,
                    "display_title": f"run {rid}",
                    "status": "completed",
                    "conclusion": concl,
                    "created_at": created,
                    "html_url": f"https://example.invalid/{rid}",
                }
                for rid, _, ev, created, concl, _ in rows
            ]
        }

    def post(self, path, payload):
        self.posted.append((path, payload["body"]))


def _found(runs, current=None):
    gh = FakeGitHub(runs)
    since = datetime(2026, 12, 1, tzinfo=UTC)
    return q.find_cancelled(gh, ["scheduled-fetches.yml"], since, ng.load_contract(), current)


# ── the contract ────────────────────────────────────────────────────────────


def test_the_contract_names_the_arxiv_group_and_a_window():
    cfg = q.load_config()
    assert cfg.group == "arxiv-requests"
    assert cfg.lookback_days >= 1
    assert q.group_members(cfg.group) == GROUP_FILES
    for file in GROUP_FILES:
        assert _wf(file)["concurrency"]["group"] == cfg.group, file


@pytest.mark.parametrize(
    "block, says",
    [
        (None, "queue_cancellations"),
        ({"lookback_days": 7}, "group"),
        ({"group": "arxiv-requests"}, "lookback_days"),
        ({"group": "", "lookback_days": 7}, "group"),
        ({"group": "arxiv-requests", "lookback_days": 0}, "lookback_days"),
        ({"group": "arxiv-requests", "lookback_days": True}, "lookback_days"),
        ({"group": "arxiv-requests", "lookback_days": "7"}, "lookback_days"),
    ],
)
def test_a_missing_or_wrong_setting_is_refused(block, says):
    raw = {} if block is None else {"queue_cancellations": block}
    with pytest.raises(q.QueueConfigError, match=says):
        q.parse_config(raw)


def test_a_group_no_workflow_uses_is_refused_not_read_as_a_quiet_night(tmp_path):
    (tmp_path / "a.yml").write_text("concurrency: other\n", encoding="utf-8")
    (tmp_path / "b.yml").write_text("concurrency:\n  group: mine\n", encoding="utf-8")
    assert q.group_members("other", tmp_path) == ["a.yml"]  # the short form counts too
    assert q.group_members("mine", tmp_path) == ["b.yml"]
    with pytest.raises(q.QueueConfigError, match="nothing uses"):
        q.group_members("arxiv-requests", tmp_path)


# ── what is reported ────────────────────────────────────────────────────────


def test_only_a_run_cancelled_before_any_job_is_reported():
    found = _found(
        [
            (1, "scheduled-fetches.yml", "schedule", "2026-12-05T09:00:00Z", "cancelled", []),
            (2, "scheduled-fetches.yml", "schedule", "2026-12-06T09:00:00Z", "cancelled", JOB_DONE),
            (3, "scheduled-fetches.yml", "schedule", "2026-12-07T09:00:00Z", "success", []),
        ]
    )
    assert [c.run_id for c in found] == [1]


def test_a_lost_night_is_told_apart_from_a_cancelled_duplicate():
    lost = _found(
        [(1, "scheduled-fetches.yml", "schedule", "2026-12-05T09:00:00Z", "cancelled", [])]
    )[0]
    assert lost.nightly and lost.worked is False
    # A schedule start is checked from the night's anchor, as the guard would.
    assert lost.worked_since == datetime(2026, 12, 5, 4, 0, tzinfo=UTC)
    assert "did not happen" in q.compose("arxiv-requests", [lost])

    later = "2026-12-05T10:00:00Z"
    dup = _found(
        [
            (1, "scheduled-fetches.yml", "schedule", "2026-12-05T09:00:00Z", "cancelled", []),
            (2, "scheduled-fetches.yml", "schedule", later, "success", JOB_DONE),
        ]
    )[0]
    assert dup.worked is True
    assert "duplicate" in q.compose("arxiv-requests", [dup])


def test_a_hand_started_test_is_not_called_a_lost_night():
    c = _found(
        [(1, "scheduled-fetches.yml", "workflow_dispatch", "2026-12-05T09:00:00Z", "cancelled", [])]
    )[0]
    assert not c.nightly and c.worked is None
    text = q.compose("arxiv-requests", [c])
    assert "hand-started test" in text and "did not happen" not in text


def test_the_comment_says_github_does_not_give_the_reason():
    c = _found(
        [(1, "scheduled-fetches.yml", "schedule", "2026-12-05T09:00:00Z", "cancelled", [])]
    )[0]
    text = q.compose("arxiv-requests", [c])
    assert "by hand looks the same" in text
    assert q.MARKER.format(1) in text


# ── the run that replaced it (#722 follow-up) ───────────────────────────────

WAITING = [(1, "scheduled-fetches.yml", "schedule", "2026-12-05T09:00:00Z", "cancelled", [])]


def _current(workflow="scheduled-fetches.yml", nightly=True, created="2026-12-05T10:00:00Z"):
    return q.Current(run_id=9, workflow=workflow, nightly=nightly,
                     created=datetime.fromisoformat(created.replace("Z", "+00:00")))


def test_a_nightly_rerun_of_the_same_workflow_is_named_as_about_to_do_the_work():
    """Parvathi's follow-up: someone reruns with `slot: nightly` while the original
    waits, and the rerun's own guard job posts the report before its fetch. It must
    not say the work did not happen, and it must not promise it either: the guard
    can still stand the run down."""
    c = _found(WAITING, current=_current())[0]
    assert c.worked is False and c.taken_up_by == 9
    text = q.compose("arxiv-requests", [c])
    assert "Run 9" in text and "about to do that work unless its guard stands it down" in text
    assert "did not happen" not in text


@pytest.mark.parametrize(
    "current, why",
    [
        (None, "outside Actions there is no current run"),
        (_current(workflow="topic-harvest.yml"), "a different workflow does not do this work"),
        (_current(nightly=False), "a hand-started test does not do the night's work"),
        (_current(created="2026-12-05T08:00:00Z"), "an older run did not replace it"),
    ],
)
def test_anything_else_still_says_the_work_did_not_happen(current, why):
    c = _found(WAITING, current=current)[0]
    assert c.taken_up_by is None, why
    assert "did not happen" in q.compose("arxiv-requests", [c]), why


def test_a_duplicate_stays_a_duplicate_whoever_reports_it():
    later = "2026-12-05T09:30:00Z"
    c = _found(
        [*WAITING, (2, "scheduled-fetches.yml", "schedule", later, "success", JOB_DONE)],
        current=_current(),
    )[0]
    assert c.worked is True and c.taken_up_by is None


def test_the_current_run_is_read_from_the_actions_environment():
    gh = FakeGitHub([])
    gh.current_runs[9] = {"id": 9, "event": "workflow_dispatch",
                          "display_title": "Scheduled fetches (nightly)",
                          "created_at": "2026-12-05T10:00:00Z"}
    env = {"GITHUB_RUN_ID": "9", "GITHUB_WORKFLOW_REF":
           "o/r/.github/workflows/scheduled-fetches.yml@refs/heads/main"}
    cur = q.current_run(gh, ng.load_contract(), env)
    assert cur == _current()
    gh.current_runs[9]["display_title"] = "Scheduled fetches"  # a plain hand test
    assert q.current_run(gh, ng.load_contract(), env).nightly is False
    assert q.current_run(gh, ng.load_contract(), {}) is None


def test_a_failed_read_of_the_current_run_still_posts_the_safe_report(capsys):
    # #730 review: the read of this run comes first, so a raise there would post no
    # report that night (rule 4). It falls back to None, says why, and the cancelled
    # run is reported with the plain "did not happen" wording.
    gh = FakeGitHub([])  # no current_runs entry: the read raises KeyError
    env = {"GITHUB_RUN_ID": "9", "GITHUB_WORKFLOW_REF":
           "o/r/.github/workflows/scheduled-fetches.yml@refs/heads/main"}
    assert q.current_run(gh, ng.load_contract(), env) is None
    assert "::warning::could not read this run (9)" in capsys.readouterr().out


# ── posted once ─────────────────────────────────────────────────────────────


def test_each_run_is_posted_once_and_nothing_new_posts_nothing(monkeypatch):
    monkeypatch.setattr(q, "group_members", lambda group: ["scheduled-fetches.yml"])
    runs = [
        (1, "scheduled-fetches.yml", "schedule", "2026-12-05T09:00:00Z", "cancelled", []),
        (2, "scheduled-fetches.yml", "schedule", "2026-12-06T09:00:00Z", "cancelled", []),
    ]
    cfg = q.Config("arxiv-requests", 7)
    gh = FakeGitHub(runs, comments=[f"earlier {q.MARKER.format(1)}"])
    posted, said = q.run(gh, cfg, 505, NOW, ng.load_contract())
    assert [c.run_id for c in posted] == [2]
    assert len(gh.posted) == 1 and gh.posted[0][0] == "/repos/o/r/issues/505/comments"
    assert q.MARKER.format(2) in gh.posted[0][1] and q.MARKER.format(1) not in gh.posted[0][1]
    assert "1 already on #505" in said

    gh = FakeGitHub(runs, comments=[q.MARKER.format(1) + q.MARKER.format(2)])
    posted, said = q.run(gh, cfg, 505, NOW, ng.load_contract())
    assert posted == [] and gh.posted == []
    assert said.startswith("No new run")


def test_a_missing_issue_number_is_refused(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ISSUE", "")
    with pytest.raises(SystemExit, match="SCHEDULER_ISSUE"):
        q.main()


# ── the workflows ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("file", GROUP_FILES)
def test_every_group_workflow_reports_in_its_guard_job_and_cannot_be_stopped_by_it(file):
    wf = _wf(file)
    steps = wf["jobs"]["guard"]["steps"]
    names = [s.get("name") for s in steps]
    i = names.index("Report runs cancelled before they started")
    step = steps[i]
    assert step["run"] == "python -m scripts.queue_cancellations"
    assert step["continue-on-error"] is True
    assert step["env"]["SCHEDULER_ISSUE"] == "${{ vars.SCHEDULER_ISSUE }}"
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert steps[-1].get("id") == "guard" and i < len(steps) - 1  # the guard runs after it
    assert wf["permissions"]["issues"] == "write"
    assert wf["permissions"]["actions"] == "read"
