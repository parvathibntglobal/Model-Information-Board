"""Say when a run of a concurrency group was cancelled before it started.

    python -m scripts.queue_cancellations      (from the repo root)

A step in the `guard` job of every workflow in the group named by
contract/nightly_guard.yaml `queue_cancellations.group` (`arxiv-requests`: the
three workflows that ask arXiv, which must never run at once; contract/sources.yaml
`arxiv-api-terms`). Asked for on #722's review (Parvathi, 2026-12-07).

WHY IT EXISTS. GitHub keeps ONE pending run per concurrency group, and a newly
queued run cancels the one already waiting. The cancelled run never starts, so its
own summary never posts. The costly case: a late model fetch waiting behind a long
agent fetch is cancelled when the 19:00 topic harvest queues, and that night has no
blog, forum or model fetch at all, with nothing on SCHEDULER_ISSUE to say so (rule 4).

WHAT IT REPORTS. Every run of a group workflow created in the last
`lookback_days`, ended `cancelled`, with ZERO jobs: a run cancelled after it
started has its jobs listed, a run cancelled while waiting has none (checked
2026-12-07 on this repo's CI runs). GitHub's API does not say WHY a waiting run was
cancelled, so a person cancelling a waiting run by hand reads the same, and the
comment says both. For each, it says whether a run of that workflow has done real
work since (scripts/nightly_guard.py's definition, from the window the guard would
have used), so a cancelled duplicate is told apart from a lost night.

Each run is posted once: the comment carries a hidden marker per run id, and a run
whose marker is already on the issue in the lookback window is not posted again.
Nothing found posts nothing and says so in the step summary.

It must never stop the night's work: the workflow step is `continue-on-error`, so a
failure here shows as a warning on the run and the guard step after it still runs.
Uses GH_TOKEN, GITHUB_REPOSITORY and SCHEDULER_ISSUE; refuses when one is missing.
Standard library plus PyYAML only, like the guard.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

from scripts import nightly_guard as ng

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
MARKER = "<!-- queue-cancelled:{} -->"
MARKER_RE = re.compile(r"<!-- queue-cancelled:(\d+) -->")


class QueueConfigError(ValueError):
    """contract/nightly_guard.yaml `queue_cancellations` is missing or wrong."""


@dataclass(frozen=True)
class Config:
    group: str
    lookback_days: int


@dataclass(frozen=True)
class Cancelled:
    run_id: int
    workflow: str
    event: str
    title: str
    created: datetime
    url: str
    listed: bool  # in contract/nightly_guard.yaml, so its real work can be checked
    nightly: bool  # a start the guard counts as the night's run (not a hand test)
    worked_since: datetime | None  # the window start checked; None = not checked
    worked: bool | None  # did a run of the workflow do real work since then?
    # The run doing this report, when it is the same workflow, a night's start, created
    # after the cancelled one, and nothing has done the work yet: it is about to (#722
    # follow-up, Parvathi). None otherwise.
    taken_up_by: int | None = None


@dataclass(frozen=True)
class Current:
    """The run this step runs in, read from GitHub (`current_run`)."""

    run_id: int
    workflow: str  # its workflow file, e.g. scheduled-fetches.yml
    nightly: bool  # a start the guard counts as the night's run (not a hand test)
    created: datetime


def current_run(gh, entries, env=os.environ) -> Current | None:
    """The run this step is in, from GITHUB_RUN_ID and GITHUB_WORKFLOW_REF.

    Both are always set inside Actions. Outside it (a hand run, a test) there is no
    current run, and None only takes away the "about to do it" wording: a cancelled
    night is then reported as not done, never as done (the safe side).

    A FAILED READ OF THIS RUN IS NONE TOO, AND SAYS SO (#730 review, Parvathi,
    2026-12-08). This call comes before everything else, so letting it raise would
    post no report at all that night: a silence the step did not have before
    (rule 4). The report then goes out with the plain "did not happen" wording, and
    the warning names why."""
    run_id, ref = env.get("GITHUB_RUN_ID", ""), env.get("GITHUB_WORKFLOW_REF", "")
    if not run_id.isdigit() or not ref:
        return None
    # "owner/repo/.github/workflows/<file>@refs/heads/main"
    file = Path(ref.split("@")[0]).name
    try:
        r = gh.get(f"/repos/{gh.repo}/actions/runs/{run_id}")
        entry = entries.get(file)
        return Current(
            run_id=int(run_id),
            workflow=file,
            nightly=entry is not None and ng.counted_start(entry, r),
            created=_when(r["created_at"]),
        )
    except Exception as e:  # noqa: BLE001 - named in the warning; the safe wording follows
        print(f"::warning::could not read this run ({run_id}) from GitHub: {e!r}; a cancelled "
              "run is reported as not done tonight, without naming a rerun")
        return None


def parse_config(raw) -> Config:
    """Both keys required, nothing defaulted (rule 12)."""
    block = raw.get("queue_cancellations") if isinstance(raw, dict) else None
    if not isinstance(block, dict):
        raise QueueConfigError("nightly_guard.yaml needs a `queue_cancellations` mapping")
    for key in ("group", "lookback_days"):
        if key not in block:
            raise QueueConfigError(f"queue_cancellations.{key} is required")
    group, days = block["group"], block["lookback_days"]
    if not isinstance(group, str) or not group:
        raise QueueConfigError(f"queue_cancellations.group must name a group, not {group!r}")
    if not isinstance(days, int) or isinstance(days, bool) or days < 1:
        raise QueueConfigError(
            f"queue_cancellations.lookback_days must be a whole number of days >= 1, not {days!r}"
        )
    return Config(group, days)


def load_config(path: Path = ng.CONTRACT) -> Config:
    return parse_config(yaml.safe_load(path.read_text(encoding="utf-8")))


def _group_of(wf) -> str | None:
    c = wf.get("concurrency") if isinstance(wf, dict) else None
    if isinstance(c, str):
        return c
    if isinstance(c, dict):
        return c.get("group")
    return None


def group_members(group: str, workflows_dir: Path = WORKFLOWS) -> list[str]:
    """The workflow files whose workflow-level concurrency group is `group`.

    Read from the workflows themselves, so a workflow that joins the group is
    covered without a second list. None found is a wrong group name, not a quiet
    night: it raises (rule 12).
    """
    members = sorted(
        p.name
        for p in workflows_dir.glob("*.yml")
        if _group_of(yaml.safe_load(p.read_text(encoding="utf-8"))) == group
    )
    if not members:
        raise QueueConfigError(
            f"no workflow in {workflows_dir} has concurrency group {group!r}; "
            "the contract names a group nothing uses"
        )
    return members


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(UTC)


def _stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def find_cancelled(
    gh, members: list[str], since: datetime, entries, current: Current | None = None
) -> list[Cancelled]:
    """Runs of `members` created since `since`, cancelled before any job started.

    `current` is the run doing this report. When it is the cancelled run's own
    workflow, a night's start, and newer, it is likeliest the run that replaced it
    (someone rerunning with `slot: nightly` while the original waited), and it has not
    reached its main job yet, so the real-work check cannot see it."""
    did_real_work = ng.real_work_checker(gh)
    found: list[Cancelled] = []
    for file in members:
        runs = gh.get(
            f"/repos/{gh.repo}/actions/workflows/{file}/runs"
            f"?status=cancelled&created=%3E%3D{_stamp(since)}&per_page=100"
        )["workflow_runs"]
        for r in runs:
            if r.get("conclusion") != "cancelled":
                continue
            jobs = gh.get(f"/repos/{gh.repo}/actions/runs/{r['id']}/jobs?per_page=1")
            if jobs.get("total_count", len(jobs.get("jobs", []))) != 0:
                continue  # it started; its own summary had the chance to post
            created = _when(r["created_at"])
            entry = entries.get(file)
            worked_since = worked = None
            nightly = entry is not None and ng.counted_start(entry, r)
            if nightly:
                # The window the guard would have used: a schedule start counts
                # from the night's anchor, anything else from its own creation.
                worked_since = (
                    ng.window_start(entry, created) if r.get("event") == "schedule" else created
                )
                worked = did_real_work(entry, worked_since)
            taken_up_by = None
            if (
                worked is False
                and current is not None
                and current.workflow == file
                and current.nightly
                and current.run_id != int(r["id"])
                and current.created > created
            ):
                taken_up_by = current.run_id
            found.append(
                Cancelled(
                    run_id=int(r["id"]),
                    workflow=file,
                    event=str(r.get("event") or ""),
                    title=str(r.get("display_title") or r.get("name") or file),
                    created=created,
                    url=str(r.get("html_url") or ""),
                    listed=entry is not None,
                    nightly=nightly,
                    worked_since=worked_since,
                    worked=worked,
                    taken_up_by=taken_up_by,
                )
            )
    return sorted(found, key=lambda c: c.created)


def reported_ids(gh, issue: int, since: datetime) -> set[int]:
    """Run ids already posted to `issue` by a comment made since `since`."""
    ids: set[int] = set()
    page = 1
    while True:
        comments = gh.get(
            f"/repos/{gh.repo}/issues/{issue}/comments"
            f"?since={_stamp(since)}&per_page=100&page={page}"
        )
        for c in comments:
            ids.update(int(m) for m in MARKER_RE.findall(str(c.get("body") or "")))
        if len(comments) < 100:
            return ids
        page += 1


def _line(c: Cancelled) -> str:
    head = (
        f"- **{c.title}** (`{c.workflow}`, started by `{c.event}`), queued "
        f"{c.created:%Y-%m-%d %H:%M}Z, cancelled before it started"
        + (f": [run {c.run_id}]({c.url})" if c.url else f": run {c.run_id}")
    )
    if not c.listed:
        tail = "Not in contract/nightly_guard.yaml, so whether its work was done is not checked."
    elif not c.nightly:
        tail = "A hand-started test, not the night's run, so nothing nightly was lost."
    elif c.worked:
        tail = (
            f"A run of `{c.workflow}` has done real work since "
            f"{c.worked_since:%Y-%m-%d %H:%M}Z, so this one was a duplicate."
        )
    elif c.taken_up_by is not None:
        # Not "this run is doing it": the step runs before the guard, and the guard
        # can still stand the run down (a workflow it waits for is running).
        tail = (
            f"No run of `{c.workflow}` had done real work since "
            f"{c.worked_since:%Y-%m-%d %H:%M}Z. Run {c.taken_up_by}, which started after "
            "it and is posting this, is about to do that work unless its guard stands "
            "it down; that run's guard job says which."
        )
    else:
        tail = (
            f"**No run of `{c.workflow}` has done real work since "
            f"{c.worked_since:%Y-%m-%d %H:%M}Z: that work did not happen.**"
        )
    return f"{head}. {tail} {MARKER.format(c.run_id)}"


def compose(group: str, new: list[Cancelled]) -> str:
    return "\n".join(
        [
            f"**A run of the `{group}` group was cancelled before it started.** "
            "GitHub keeps one waiting run per group, and a newly queued run cancels the "
            "one already waiting, so its own summary never posted. (A person cancelling "
            "a waiting run by hand looks the same; GitHub does not say which.)",
            "",
            *(_line(c) for c in new),
            "",
            "Rerun a lost night from Actions with `slot: nightly`. "
            "Reported by scripts/queue_cancellations.py (#722 review).",
        ]
    )


class GitHub(ng.GitHub):
    def post(self, path: str, payload: dict):
        req = urllib.request.Request(
            ng.API + path,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "mib-nightly-guard",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())


def run(
    gh, cfg: Config, issue: int, now: datetime, entries, current: Current | None = None
) -> tuple[list[Cancelled], str]:
    """Post any not-yet-reported cancellations; returns (posted, what to print)."""
    since = now - timedelta(days=cfg.lookback_days)
    members = group_members(cfg.group)
    found = find_cancelled(gh, members, since, entries, current)
    seen = reported_ids(gh, issue, since)
    new = [c for c in found if c.run_id not in seen]
    scope = (
        f"{', '.join(members)} since {since:%Y-%m-%d %H:%M}Z: "
        f"{len(found)} cancelled before starting, {len(found) - len(new)} already on #{issue}"
    )
    if not new:
        return [], f"No new run of the `{cfg.group}` group cancelled before it started ({scope})."
    gh.post(f"/repos/{gh.repo}/issues/{issue}/comments", {"body": compose(cfg.group, new)})
    return new, f"Posted {len(new)} to #{issue} ({scope})."


def main() -> int:
    issue_raw = os.environ.get("SCHEDULER_ISSUE", "")
    if not issue_raw.isdigit():
        raise SystemExit(
            f"SCHEDULER_ISSUE must be an issue number, not {issue_raw!r}; refusing to guess"
        )
    gh = GitHub(os.environ.get("GH_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", ""))
    entries = ng.load_contract()
    posted, said = run(
        gh, load_config(), int(issue_raw), datetime.now(UTC), entries, current_run(gh, entries)
    )
    for c in posted:
        print(f"::warning::{c.title} (run {c.run_id}) was cancelled before it started")
    print(said)
    out = os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(said + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
