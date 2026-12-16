"""The one browser lock, shared by the browser feeds and the YouTube lane.

    <BROWSER_FEEDS_DIR>/browser.lock

Created with O_EXCL, so exactly one process holds it; it records who holds it
(`holder`, `pid`, `pid_started`, `at`). The board's feeds take it in
collect/browser_feeds/session.py and the YouTube lane in
youtube_lane/src/shared_browser.py, both through `browser_lock` here, so the
two cannot drift apart. Standard library only: the lane's CI installs none of
the board's requirements.

THREE THINGS FROM THE YOUTUBE TEAM'S OWN LOCK (youtube_lane/src/browser_lock.py,
anooj 2026-12-16: "adopt everything we can"):

1. A BOUNDED WAIT. A run that finds the lock held waits up to `wait_seconds`
   for it, saying every minute who holds it and for how long, then refuses and
   names the holder. 0 refuses at once.
2. A DEAD HOLDER'S LOCK IS RELEASED. When the process the lock names has ended,
   nothing can still be using the browser under it, so the lock is removed and
   the run goes on, saying whose lock it removed. Before this, a run killed
   mid-session (Task Scheduler's time limit, a crash, a closed window) left a
   lock that refused every later run until a person deleted it: twice on
   2026-12-16 alone. A holder whose process is ALIVE is never touched, however
   long it has held the lock; the time limit on each scheduled task is what
   ends a stuck run (scripts/register_browser_tasks.ps1), and its lock is then
   a dead holder's.
3. THE PROCESS IS IDENTIFIED BY ITS START TIME AS WELL AS ITS PID. Windows
   reuses process ids, so a pid alone can name an unrelated live process and
   keep a dead holder's lock forever; `pid_started` catches that. A lock
   written without it (by code older than this module) is judged on its pid
   alone, which can only err towards waiting.

What it does not adopt: the team's watchdog that raises inside a holder after
2 hours. A run by hand has a person watching it, and a scheduled run has the
task's time limit, which stops the whole process tree rather than one thread.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

LOCK_NAME = "browser.lock"
#: Seconds between two tries while waiting.
POLL_SECONDS = 5
#: Seconds between two "still waiting" lines.
SAY_EVERY_SECONDS = 60


class LockHeld(RuntimeError):
    """The lock stayed held by a live process for the whole wait."""


# ── is the holder still running? ─────────────────────────────────────────


def _kernel32():
    """kernel32 with full-width handles (a 64-bit HANDLE truncated to an int can
    name another process) and the last error kept for get_last_error."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    ft = ctypes.POINTER(wintypes.FILETIME)
    k32.GetProcessTimes.argtypes = [wintypes.HANDLE, ft, ft, ft, ft]
    return k32


def _process_started(pid: int) -> int | None:
    """When process `pid` started, in the OS's own units, or None if unknown.

    Windows: the creation FILETIME (100 ns ticks). Elsewhere: field 22 of
    /proc/<pid>/stat (clock ticks since boot), where there is a /proc.
    """
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        k32 = _kernel32()
        h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not k32.GetProcessTimes(h, *(ctypes.byref(t) for t in times)):
                return None
            c = times[0]
            return (c.dwHighDateTime << 32) | c.dwLowDateTime
        finally:
            k32.CloseHandle(h)
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return int(stat.rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _pid_running(pid: int) -> bool:
    """Is a process with this pid running now? os.kill(pid, 0) is NOT used on
    Windows, where it terminates the process."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        k32 = _kernel32()
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            # Access denied means it exists; anything else means it does not.
            return ctypes.get_last_error() == 5
        try:
            code = wintypes.DWORD()
            ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
            return not ok or code.value == 259  # STILL_ACTIVE; unreadable counts as alive
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def holder_alive(info: dict[str, Any]) -> bool | None:
    """True while the process the lock names is running, False once it has
    ended, None when the lock names no usable pid (then it is never released:
    an unreadable lock is a person's to judge)."""
    pid = info.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    if not _pid_running(pid):
        return False
    started = info.get("pid_started")
    if isinstance(started, int) and not isinstance(started, bool):
        now_started = _process_started(pid)
        if now_started is not None and now_started != started:
            return False  # the pid was reused by another process
    return True


# ── reading and releasing ────────────────────────────────────────────────


def read_holder(root: Path) -> dict[str, Any] | None:
    """What the lock file says, or None when there is no lock."""
    p = root / LOCK_NAME
    try:
        raw = p.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    try:
        info = json.loads(raw)
        if isinstance(info, dict):
            return info
    except ValueError:
        pass
    return {"holder": "unreadable lock file", "raw": raw[:200]}


def describe(info: dict[str, Any] | None) -> str:
    if info is None:
        return "nobody"
    return (
        f"{info.get('holder')} (pid {info.get('pid')}, since {info.get('at')})"
        if "pid" in info
        else str(info.get("holder"))
    )


def _release_if_dead(root: Path, say: Callable[[str], None]) -> bool:
    """Remove the lock when its holder has ended. True when it did.

    Rename first, then check that the renamed file is the one judged dead: two
    waiters can judge the same dead lock, and the slower one's rename may catch
    the faster one's NEW lock. That lock is put back as it was.

    ACCEPTED RACE (#773 review, 2026-12-16): if a THIRD run creates a lock in
    the moment between that rename and the put-back, the put-back finds the
    path taken and the faster waiter's lock is dropped, so two runs believe
    they hold the browser. It needs three starts within a few milliseconds of
    one another, and every scheduled start has a random delay of up to 20
    minutes (scripts/register_browser_tasks.ps1). What it can no longer do is
    spread: a run's exit removes only a lock that still says it is that run's
    (`browser_lock`), so the faster waiter cannot remove the third run's lock.
    """
    path = root / LOCK_NAME
    try:
        before = path.read_bytes()
    except FileNotFoundError:
        return False
    info = read_holder(root)
    if info is None or holder_alive(info) is not False:
        return False
    aside = root / f"{LOCK_NAME}.released-{os.getpid()}-{time.monotonic_ns()}"
    try:
        os.replace(path, aside)
    except FileNotFoundError:
        return False
    taken = aside.read_bytes()
    if taken != before:
        # Not the dead holder's lock: another waiter released it and took a new
        # one in between. Put that one back; this waiter keeps waiting.
        with contextlib.suppress(FileExistsError):
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, taken)
            os.close(fd)
        aside.unlink(missing_ok=True)
        return False
    aside.unlink(missing_ok=True)
    say(
        f"released the browser lock of {describe(info)}: that process has ended, so it "
        "was not using the browser"
    )
    return True


# ── taking it ────────────────────────────────────────────────────────────


@contextlib.contextmanager
def browser_lock(
    root: Path,
    holder: str,
    wait_seconds: int,
    *,
    make_error: Callable[[str], Exception] = LockHeld,
    say: Callable[[str], None] = print,
) -> Iterator[None]:
    """One browser at a time across every platform, command and lane.

    Waits up to `wait_seconds` for a live holder, releases a dead one's lock at
    once, and raises `make_error(message)` naming the holder when the wait runs
    out. Removes its own lock on the way out, however the block ends, and only
    its own: a lock that by then says another run holds it is left in place.
    """
    if not isinstance(wait_seconds, int) or isinstance(wait_seconds, bool) or wait_seconds < 0:
        raise ValueError(f"wait_seconds must be a whole number of 0 or more, got {wait_seconds!r}")
    path = root / LOCK_NAME
    root.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    next_say = start
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if _release_if_dead(root, say):
                continue
            info = read_holder(root)
            waited = time.monotonic() - start
            if waited >= wait_seconds:
                raise make_error(
                    f"the browser lock is held by {describe(info)}"
                    + (f"; waited {waited / 60:.0f} min" if wait_seconds else "")
                    + ". That process is still running (a lock whose process has ended is "
                    f"released by itself); if no browser from this tool is open, delete {path} "
                    "by hand."
                ) from None
            if time.monotonic() >= next_say:
                say(
                    f"waiting for the browser lock, held by {describe(info)}; "
                    f"{waited / 60:.0f} of {wait_seconds / 60:.0f} min waited"
                )
                next_say += SAY_EVERY_SECONDS
            time.sleep(min(POLL_SECONDS, max(0.1, wait_seconds - waited)))
    mine: bytes | None = None
    try:
        pid = os.getpid()
        body = json.dumps(
            {
                "holder": holder,
                "pid": pid,
                "pid_started": _process_started(pid),
                "at": datetime.now().astimezone().isoformat(),
            }
        ).encode()
        try:
            os.write(fd, body)
        finally:
            os.close(fd)
        mine = body
        yield
    finally:
        _remove_own(path, mine, say)


def _remove_own(path: Path, mine: bytes | None, say: Callable[[str], None]) -> None:
    """Remove the lock this run created, and no other run's.

    `mine` is what this run wrote, or None when the write did not complete:
    then the file is still the one this run created with O_EXCL a moment ago
    (a lock that names no usable pid is never released by a waiter), so it is
    removed."""
    if mine is not None:
        try:
            now = path.read_bytes()
        except FileNotFoundError:
            return
        if now != mine:
            say(
                "left the browser lock in place on the way out: it is no longer this "
                f"run's, it names {describe(read_holder(path.parent))}"
            )
            return
    with contextlib.suppress(FileNotFoundError):
        path.unlink()
