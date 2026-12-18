"""Run each nightly workflow once, in order, and stand down late duplicates.

    python scripts/nightly_guard.py --workflow <file>

The first job (`guard`) of each workflow in contract/nightly_guard.yaml. For a
start listed in `guard_events` it writes `run=false` to $GITHUB_OUTPUT, so the
workflow's main job is skipped, when:

* a `workflow_run` start: the run that finished ($GITHUB_EVENT_PATH) was not real
  nightly work for its own workflow;
* `waits_for` names a workflow (one, or a list) whose nightly run is still going;
* this workflow already did real work tonight.

Otherwise `run=true`. A start not listed in `guard_events` (a hand start) always
runs. Uses the run's own GH_TOKEN, GITHUB_REPOSITORY, GITHUB_EVENT_NAME,
GITHUB_RUN_ID and GITHUB_EVENT_PATH; refuses rather than guesses when one is missing.

"Real work" = a run started by one of `counts_events` whose main `job` did not
end skipped; `nightly_dispatch` is a hand start whose run name ends
NIGHTLY_SUFFIX. A run the guard stood down does not count. A run whose main job
has not started yet counts only if it is OLDER than this one, so two runs that
start together cannot both stand down.

GitHub's `schedule` starts our runs 3 to 10 hours late (measured 2026-11-13; the
contract has the figures). anooj decided on 2026-11-13 against a timer outside
GitHub for now, so this orders the late runs rather than making them on time.

Standard library plus PyYAML only, so the guard job installs one package.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml

CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "nightly_guard.yaml"
API = "https://api.github.com"

# A hand start with this input stands in for the night's run; each workflow that
# counts `nightly_dispatch` declares the input and turns it into this run-name
# suffix. tests/test_nightly_guard.py pins the workflows to both.
NIGHTLY_INPUT = ("slot", "nightly")
NIGHTLY_SUFFIX = " (nightly)"

GUARDABLE = frozenset({"schedule", "workflow_run"})
COUNTABLE = frozenset({"schedule", "workflow_run", "nightly_dispatch"})
#: `run_days` names, in `datetime.weekday()` order (Monday is 0).
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class GuardConfigError(ValueError):
    """contract/nightly_guard.yaml is missing a key or carries a wrong value."""


@dataclass(frozen=True)
class Entry:
    file: str
    job: str
    window_opens: tuple[int, int]
    #: The workflows it never runs beside, in contract order; empty for none. The
    #: contract writes one as a string, several as a list (2026-12-14: the Industry
    #: AI harvest waits for the model fetch AND the agent fetch).
    waits_for: tuple[str, ...]
    guard_events: frozenset[str]
    counts_events: frozenset[str]
    run_days: frozenset[int]
    #: Where a `workflow_run` start counts earlier real work from (2026-12-17):
    #: `trigger`, the finished run's creation (#631: a late model fetch's feed must
    #: not hold off the next night's); `window`, the window's opening, so the
    #: workflow does real work at most once a window however many chains reach it
    #: (AI Watch ran twice on Wed 16 Dec 2026: Tuesday's chain, its model fetch
    #: started by GitHub at 23:54, reached it at 07:13, and Wednesday's at 23:13).
    chained_counts_from: str


#: The values `chained_counts_from` takes.
CHAINED_COUNTS_FROM = ("trigger", "window")


@dataclass(frozen=True)
class Trigger:
    """The verdict on the run that finished, for a `workflow_run` start."""

    ok: bool
    why: str
    created: datetime


def _events(v, allowed, where):
    if not isinstance(v, list) or not v or not set(v) <= allowed:
        raise GuardConfigError(
            f"{where} must be a non-empty list from {sorted(allowed)}, not {v!r}"
        )
    return frozenset(v)


def _hhmm(v, where) -> tuple[int, int]:
    try:
        if not isinstance(v, str) or len(v) != 5 or v[2] != ":":
            raise ValueError
        h, m = int(v[:2]), int(v[3:])
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError
    except ValueError:
        raise GuardConfigError(f'{where} must be "HH:MM" (UTC), not {v!r}') from None
    return h, m


REQUIRED = ("job", "window_opens_utc", "waits_for", "guard_events", "counts_events",
            "run_days", "chained_counts_from")


def _days(v, where) -> frozenset[int]:
    if not isinstance(v, list) or not v or not set(v) <= set(DAYS) or len(set(v)) != len(v):
        raise GuardConfigError(
            f"{where} must be a non-empty list of distinct days from {list(DAYS)}, not {v!r}"
        )
    return frozenset(DAYS.index(d) for d in v)


def _counts_from(v, where) -> str:
    if v not in CHAINED_COUNTS_FROM:
        raise GuardConfigError(f"{where} must be one of {list(CHAINED_COUNTS_FROM)}, not {v!r}")
    return v


def parse_contract(raw) -> dict[str, Entry]:
    """Every key required, nothing defaulted (rule 12)."""
    if (
        not isinstance(raw, dict)
        or not isinstance(raw.get("workflows"), dict)
        or not raw["workflows"]
    ):
        raise GuardConfigError("nightly_guard.yaml needs a non-empty `workflows` mapping")
    files = set(raw["workflows"])
    entries = {}
    for file, e in raw["workflows"].items():
        where = f"workflows.{file}"
        if not isinstance(e, dict):
            raise GuardConfigError(f"{where} must be a mapping")
        for key in REQUIRED:
            if key not in e:
                raise GuardConfigError(f"{where}: `{key}` is required (waits_for: null for none)")
        if not isinstance(e["job"], str) or not e["job"]:
            raise GuardConfigError(f"{where}.job must name the workflow's main job")
        waits = e["waits_for"]
        names = [] if waits is None else [waits] if isinstance(waits, str) else waits
        if (
            not isinstance(names, list)
            or (waits is not None and not names)
            or len(set(map(str, names))) != len(names)
            or any(not isinstance(w, str) or w not in files or w == file for w in names)
        ):
            raise GuardConfigError(
                f"{where}.waits_for must be null, another workflow listed here, or a "
                f"non-empty list of them, not {waits!r}"
            )
        entries[file] = Entry(
            file=file,
            job=e["job"],
            window_opens=_hhmm(e["window_opens_utc"], f"{where}.window_opens_utc"),
            waits_for=tuple(names),
            guard_events=_events(e["guard_events"], GUARDABLE, f"{where}.guard_events"),
            counts_events=_events(e["counts_events"], COUNTABLE, f"{where}.counts_events"),
            run_days=_days(e["run_days"], f"{where}.run_days"),
            chained_counts_from=_counts_from(e["chained_counts_from"],
                                             f"{where}.chained_counts_from"),
        )
    return entries


def load_contract(path: Path = CONTRACT) -> dict[str, Entry]:
    return parse_contract(yaml.safe_load(path.read_text(encoding="utf-8")))


#: Marks a guard line that names a run it did not wait for (see running_checker).
PASSED_OVER = "passed over"


def parse_stale_queued_hours(raw) -> int:
    """`stale_queued_hours`, required and never defaulted (rule 12)."""
    hours = raw.get("stale_queued_hours") if isinstance(raw, dict) else None
    if isinstance(hours, bool) or not isinstance(hours, int) or hours < 1:
        raise GuardConfigError(
            "nightly_guard.yaml: `stale_queued_hours` is required and must be a whole "
            f"number of hours >= 1, not {hours!r}"
        )
    return hours


def load_stale_queued_hours(path: Path = CONTRACT) -> int:
    return parse_stale_queued_hours(yaml.safe_load(path.read_text(encoding="utf-8")))


def window_start(entry: Entry, now: datetime) -> datetime:
    """The most recent `window_opens_utc` at or before `now`: never a rolling span."""
    h, m = entry.window_opens
    start = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return start if start <= now else start - timedelta(days=1)


def counted_start(entry: Entry, run: dict) -> bool:
    """Was `run` started in a way `entry.counts_events` counts? (Not: did it do work.)"""
    event = run.get("event")
    if event == "workflow_dispatch":
        title = str(run.get("display_title") or "")
        return "nightly_dispatch" in entry.counts_events and title.endswith(NIGHTLY_SUFFIX)
    return event in entry.counts_events


def _when(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(UTC)


def guard_decision(
    entry: Entry,
    event: str,
    now: datetime,
    did_real_work: Callable[[Entry, datetime], bool],
    *,
    trigger: Trigger | None = None,
    still_running: Callable[[str], tuple[bool, str]] | None = None,
) -> tuple[bool, str]:
    """(run?, why) for one run of `entry`'s workflow started by `event`."""
    if event not in entry.guard_events:
        return True, f"`{event}` is not a guarded start for {entry.file}"
    since = window_start(entry, now)
    # NOT ONE OF ITS DAYS (2026-12-14): tonight is the UTC day its window last
    # opened, so a backup cron GitHub starts after midnight still counts as the
    # night it belongs to.
    if since.weekday() not in entry.run_days:
        days = ", ".join(d for i, d in enumerate(DAYS) if i in entry.run_days)
        return False, (
            f"{entry.file} runs on {days} only; tonight is {DAYS[since.weekday()]}, "
            f"so this `{event}` run stands down (contract/nightly_guard.yaml run_days)"
        )
    if event == "workflow_run":
        if trigger is None:
            raise ValueError("a guarded workflow_run start needs the finished run's verdict")
        if not trigger.ok:
            return False, f"{trigger.why}; this `workflow_run` start of {entry.file} stands down"
        if entry.chained_counts_from == "trigger":
            since = trigger.created
        # `window`: `since` stays the window's opening, so a second chain reaching
        # this workflow inside one window finds the first's real work and stands down.
    notes: list[str] = []
    if entry.waits_for:
        if still_running is None:
            raise ValueError(
                f"{entry.file} waits for {', '.join(entry.waits_for)}; "
                "nothing asked whether it runs"
            )
        for other in entry.waits_for:
            busy, why = still_running(other)
            if busy:
                return False, (
                    f"{why}; {entry.file} never runs beside it (`waits_for`), "
                    f"so this `{event}` run stands down"
                )
            if PASSED_OVER in why:
                # A run it did not wait for is said on the line, never silent.
                notes.append(why)
    said = "".join(f"; {n}" for n in notes)
    if did_real_work(entry, since):
        return False, (
            f"{entry.file} already did real work since {since:%Y-%m-%d %H:%M}Z; "
            f"this `{event}` run stands down (contract/nightly_guard.yaml){said}"
        )
    return True, f"no real run of {entry.file} since {since:%Y-%m-%d %H:%M}Z{said}"


def trigger_verdict(
    entries: dict[str, Entry], finished: dict, main_job: Callable[[int, str], dict | None]
) -> Trigger:
    """Did the run that finished (the `workflow_run` payload) do real nightly work?

    Judged by ITS OWN workflow's `counts_events` and main job.
    """
    file = Path(str(finished.get("path") or "").split("@")[0]).name
    source = entries.get(file)
    if source is None:
        raise SystemExit(
            f"the finished run's workflow {file!r} is not in contract/nightly_guard.yaml; "
            "refusing to guess whether it was the night's run"
        )
    created = _when(finished["created_at"])
    label = f"{file} run {finished.get('id')} ({finished.get('display_title')!r})"
    if not counted_start(source, finished):
        return Trigger(
            False,
            f"{label} was started by `{finished.get('event')}` and is not a nightly start "
            "(a test run holds nothing off and starts nothing)",
            created,
        )
    job = main_job(int(finished["id"]), source.job)
    if job is None or job.get("conclusion") == "skipped":
        return Trigger(False, f"{label} stood down without running `{source.job}`", created)
    return Trigger(True, f"{label} ran `{source.job}` ({job.get('conclusion')})", created)


# ── GitHub ──────────────────────────────────────────────────────────────────


class GitHub:
    def __init__(self, token: str, repo: str):
        if not token or not repo or "/" not in repo:
            raise SystemExit(
                "a token and GITHUB_REPOSITORY (owner/name) are required; refusing to guess"
            )
        self.token, self.repo = token, repo

    def get(self, path: str):
        req = urllib.request.Request(
            API + path,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "mib-nightly-guard",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())


def main_job_reader(gh) -> Callable[[int, str], dict | None]:
    def main_job(run_id: int, name: str) -> dict | None:
        jobs = gh.get(f"/repos/{gh.repo}/actions/runs/{run_id}/jobs?per_page=50")["jobs"]
        return next((j for j in jobs if j["name"] == name), None)

    return main_job


def real_work_checker(gh, *, this_run_id: int | None = None):
    main_job = main_job_reader(gh)

    def did_real_work(entry: Entry, since: datetime) -> bool:
        created = since.strftime("%Y-%m-%dT%H:%M:%SZ")
        runs = gh.get(
            f"/repos/{gh.repo}/actions/workflows/{entry.file}/runs"
            f"?created=%3E%3D{created}&per_page=50"
        )["workflow_runs"]
        for r in runs:
            if r["id"] == this_run_id or not counted_start(entry, r):
                continue
            job = main_job(r["id"], entry.job)
            if job is None:
                # The main job not created yet: the run is still in its guard
                # job. It counts only if it is older than this run.
                if this_run_id is not None and r["id"] < this_run_id:
                    return True
                continue
            if job["status"] == "completed":
                # A FAILED RUN DOES NOT USE UP A ONCE-A-WINDOW DAY (independent review
                # of `chained_counts_from: window`, 2026-12-17): there a later chain or
                # the backup cron is the only way to make the day's run up, so only a
                # run whose main job succeeded counts. Under `trigger` any run that
                # was not stood down counts, as before (#631).
                done = (job["conclusion"] == "success" if entry.chained_counts_from == "window"
                        else job["conclusion"] != "skipped")
                if done:
                    return True
            elif this_run_id is None or r["id"] < this_run_id or job["status"] == "in_progress":
                return True
        return False

    return did_real_work


def _queued_hours(run: dict, now: datetime) -> float | None:
    """Hours since the run was created, or None when its time cannot be read."""
    try:
        created = datetime.fromisoformat(str(run["created_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    if created.tzinfo is None:
        return None
    return (now - created).total_seconds() / 3600


def running_checker(
    gh,
    entries: dict[str, Entry],
    *,
    stale_queued_hours: int,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Callable[[str], tuple[bool, str]]:
    """Is a nightly run of `file` still going? A run still in its own guard counts:
    if it is about to stand down, the night's real run of it already started us.

    A RUN THAT NEVER STARTED IS PASSED OVER, AND SAID (#505, 2026-12-16). Run
    47900492320 of the AI Watch workflow was created on 2026-12-07 and stayed
    `queued` with 0 jobs; GitHub refused to cancel it, and for 9 days every
    automatic coding-lane start stood down behind it. A run whose status is
    `queued`, that has NO job at all, and that was created more than
    `stale_queued_hours` (contract) ago is not waited for, and the line returned
    names it, with PASSED_OVER in it, whether or not another run is going. A
    queued run whose creation time cannot be read still counts as going.
    """

    def still_running(file: str) -> tuple[bool, str]:
        other = entries[file]
        runs = gh.get(f"/repos/{gh.repo}/actions/workflows/{file}/runs?per_page=20")[
            "workflow_runs"
        ]
        passed: list[str] = []
        for r in runs:
            if r["status"] == "completed" or not counted_start(other, r):
                continue
            jobs = gh.get(f"/repos/{gh.repo}/actions/runs/{r['id']}/jobs?per_page=50")["jobs"]
            job = next((j for j in jobs if j["name"] == other.job), None)
            if job is not None and job["status"] == "completed" and job["conclusion"] == "skipped":
                continue
            hours = _queued_hours(r, now()) if r["status"] == "queued" and not jobs else None
            if hours is not None and hours > stale_queued_hours:
                passed.append(
                    f"{PASSED_OVER} {file} run {r['id']} ({r.get('display_title')!r}): queued "
                    f"for {hours:.0f} h with no job started, over the {stale_queued_hours} h "
                    "of `stale_queued_hours`"
                )
                continue
            return True, "; ".join(
                [f"{file} run {r['id']} ({r.get('display_title')!r}) is still going", *passed]
            )
        return False, "; ".join([f"no nightly run of {file} is going", *passed])

    return still_running


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workflow", required=True)
    args = ap.parse_args(argv)
    entries = load_contract()
    entry = entries.get(args.workflow)
    if entry is None:
        raise SystemExit(
            f"{args.workflow} is not in contract/nightly_guard.yaml; refusing to guess"
        )
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    run_id = int(os.environ.get("GITHUB_RUN_ID", "0")) or None
    gh = GitHub(os.environ.get("GH_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", ""))
    trigger = None
    if event == "workflow_run" and event in entry.guard_events:
        payload_path = os.environ.get("GITHUB_EVENT_PATH", "")
        if not payload_path:
            raise SystemExit("a workflow_run start without GITHUB_EVENT_PATH; refusing to guess")
        finished = json.loads(Path(payload_path).read_text(encoding="utf-8"))["workflow_run"]
        trigger = trigger_verdict(entries, finished, main_job_reader(gh))
    run, why = guard_decision(
        entry,
        event,
        datetime.now(UTC),
        real_work_checker(gh, this_run_id=run_id),
        trigger=trigger,
        still_running=running_checker(
            gh, entries, stale_queued_hours=load_stale_queued_hours()
        ),
    )
    print(("::notice::" if not run else "") + why)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"run={'true' if run else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
