"""
Cross-process file lock that serialises access to the shared Chromium
persistent profile directory.

Jobs that need the browser profile are queued automatically — if another
collector is already running, this lock will wait (with periodic logging)
until the profile is free.

Features:
  - Holder identification: the lock file records the current holder
    (pid, job name, acquired_at) as JSON so waiters can log who is
    blocking them.
  - Hold-time watchdog: while holding, a background thread logs a warning
    every `warn_hold_seconds` (default 30 min). Crossing the threshold is
    a signal that the collector may be stuck.
  - Optional bounded wait: pass `max_wait_seconds` to have the lock raise
    `BrowserLockTimeout` rather than queue indefinitely — useful for cron
    jobs that prefer to skip this run rather than pile up 8h-deep.

Usage (all collectors):

    from src.browser_lock import browser_profile_lock

    with browser_profile_lock(job_name="subscription_collector"):
        context = playwright.chromium.launch_persistent_context(...)
        try:
            # ... scrape ...
        finally:
            context.close()

The lock file lives next to the profile dir (e.g. ``data/yt_profile.lock``).
"""

from __future__ import annotations

import contextlib
import inspect
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger("yt.browser_lock")

_DEFAULT_LOCK_DIR = Path("data").resolve()
_LOCK_FILENAME = "yt_profile.lock"

# How often to log "still waiting" messages (seconds)
_WAIT_LOG_INTERVAL = 30

# How often the hold-time watchdog wakes up to check elapsed time (seconds)
_HOLD_CHECK_INTERVAL = 60

# Default warn-threshold for hold time (seconds). Crossing this line is the
# signal that a collector is likely stuck and operators should investigate.
_DEFAULT_WARN_HOLD_SECONDS = 30 * 60

# Hard ceiling on how long any single holder may keep the lock (seconds).
# After this, the watchdog sets an Event to interrupt the holder thread.
_DEFAULT_MAX_HOLD_SECONDS = 2 * 60 * 60  # 2 hours


class BrowserLockTimeout(TimeoutError):
    """Raised when a caller's `max_wait_seconds` elapses before the lock is acquired."""


class BrowserLockHoldTimeout(RuntimeError):
    """Raised inside the holder thread when the max hold time is exceeded."""


@contextlib.contextmanager
def browser_profile_lock(
    lock_dir: Path | str | None = None,
    *,
    job_name: Optional[str] = None,
    max_wait_seconds: Optional[float] = None,
    warn_hold_seconds: float = _DEFAULT_WARN_HOLD_SECONDS,
    max_hold_seconds: float = _DEFAULT_MAX_HOLD_SECONDS,
):
    """Acquire an exclusive file lock before launching the browser.

    By default the lock waits **indefinitely** (backwards-compatible); set
    ``max_wait_seconds`` to bound the wait. If the wait budget elapses,
    ``BrowserLockTimeout`` is raised so the caller can skip-this-run rather
    than queue up behind a stuck holder.

    On Windows ``msvcrt.locking`` is used; on POSIX ``fcntl.flock``. Both are
    *advisory* but sufficient because every collector goes through this helper.

    Parameters
    ----------
    lock_dir:
        Directory where the lock file is written.  Defaults to ``data/``.
    job_name:
        Human-readable identifier of the collector acquiring the lock. Recorded
        in the lock file and in log lines so waiters know who is blocking them.
        If omitted, inferred from the caller's module name.
    max_wait_seconds:
        Abort the wait after this many seconds (raises ``BrowserLockTimeout``).
        ``None`` (default) means wait forever.
    warn_hold_seconds:
        How long a holder may keep the lock before the watchdog starts logging
        warnings (logged once per interval crossed). Defaults to 30 min.
    max_hold_seconds:
        Hard ceiling on lock hold time. The watchdog raises
        ``BrowserLockHoldTimeout`` via ``ctypes`` in the holder thread when
        exceeded. Defaults to 2 hours.
    """
    if lock_dir is None:
        lock_dir = Path(
            os.getenv("PLAYWRIGHT_PERSISTENT_CONTEXT_DIR", str(_DEFAULT_LOCK_DIR))
        ).resolve().parent
    else:
        lock_dir = Path(lock_dir).resolve()

    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / _LOCK_FILENAME

    job_label = job_name or _infer_caller_module() or f"pid-{os.getpid()}"

    fd = None
    watchdog_stop: Optional[threading.Event] = None
    watchdog_thread: Optional[threading.Thread] = None
    try:
        # Ensure the file exists so "r+" mode can open it without racing to create.
        lock_path.touch(exist_ok=True)
        fd = open(lock_path, "r+")  # noqa: SIM115
        _acquire(fd, lock_path, max_wait_seconds=max_wait_seconds, job_label=job_label)

        # Record holder metadata so waiters can see who's blocking them.
        # Write-then-truncate (not truncate-then-write) so the file never
        # transiently appears empty to a concurrent reader — that was the
        # source of `holder [unknown]` reports while the lock was in fact held.
        try:
            payload = json.dumps({
                "pid": os.getpid(),
                "job": job_label,
                "acquired_at": datetime.now(timezone.utc).isoformat(),
            })
            fd.seek(0)
            fd.write(payload)
            fd.truncate()  # drop any leftover bytes past new payload
            fd.flush()
        except Exception as exc:
            # Don't leave waiters staring at [unknown] silently.
            logger.warning(
                "Failed to write lock holder metadata for %s: %s",
                job_label, exc,
            )

        logger.info(
            "Acquired browser profile lock (%s) holder=%s pid=%d",
            lock_path, job_label, os.getpid(),
        )

        # Start hold-time watchdog so stuck collectors are obvious in the logs.
        # The watchdog also enforces max_hold_seconds — if the holder exceeds
        # the ceiling the watchdog raises BrowserLockHoldTimeout in the holder
        # thread so resources (browser, lock) are cleaned up normally.
        watchdog_stop = threading.Event()
        holder_thread = threading.current_thread()
        watchdog_thread = threading.Thread(
            target=_hold_watchdog,
            args=(watchdog_stop, job_label, warn_hold_seconds,
                  max_hold_seconds, holder_thread),
            name=f"browser-lock-watchdog-{job_label}",
            daemon=True,
        )
        watchdog_thread.start()

        # PORT FIX (LANE RULE, 2026-12-14): YouTube shares ONE browser with the
        # board's browser feeds. Inside this profile lock, also take the feeds'
        # lock and record the run in their stop state; a paused YouTube refuses
        # here, before Chrome opens, and any error pauses it. src/shared_browser.py.
        from src.shared_browser import youtube_session

        with youtube_session(job_label):
            yield
    finally:
        if watchdog_stop is not None:
            watchdog_stop.set()
        if fd is not None:
            # Release the flock BEFORE truncating metadata. If we truncate first
            # and another process reads the file between truncate and unlock, it
            # sees an empty file while the lock is still held — a misleading
            # `holder [unknown]` state. The next acquirer will overwrite the
            # contents anyway (see write-then-truncate above).
            try:
                _release(fd)
            except Exception:
                pass
            try:
                fd.seek(0)
                fd.truncate()
            except Exception:
                pass
            try:
                fd.close()
            except Exception:
                pass
            logger.info("Released browser profile lock (holder=%s)", job_label)


def _hold_watchdog(
    stop: threading.Event,
    job_label: str,
    warn_seconds: float,
    max_hold_seconds: float,
    holder_thread: threading.Thread,
) -> None:
    """Log warnings and enforce max hold time.

    When ``max_hold_seconds`` is exceeded, raises ``BrowserLockHoldTimeout``
    asynchronously in the holder thread via ``ctypes.pythonapi``.  This lets
    the context-manager ``finally`` block run normally (closing the browser and
    releasing the lock) instead of leaving a zombie holder.
    """
    import ctypes

    start = time.monotonic()
    next_warn = warn_seconds if warn_seconds > 0 else float("inf")
    while not stop.wait(_HOLD_CHECK_INTERVAL):
        held = time.monotonic() - start

        # --- hard ceiling: force-interrupt the holder thread ---------------
        if max_hold_seconds > 0 and held >= max_hold_seconds:
            logger.error(
                "Browser profile lock held by %s for %.0fs — EXCEEDS max "
                "hold time (%.0fs). Interrupting holder thread.",
                job_label, held, max_hold_seconds,
            )
            try:
                tid = holder_thread.ident
                if tid is not None:
                    ctypes.pythonapi.PyThreadState_SetAsyncExc(
                        ctypes.c_ulong(tid),
                        ctypes.py_object(BrowserLockHoldTimeout),
                    )
            except Exception as exc:
                logger.error("Failed to interrupt holder thread: %s", exc)
            return

        # --- periodic warning ---------------------------------------------
        if held >= next_warn:
            logger.warning(
                "Browser profile lock held by %s for %.0fs — possible stuck collector",
                job_label, held,
            )
            next_warn += warn_seconds


def _is_pid_alive(pid: int) -> bool:
    """Check whether a process with the given PID is still running."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)  # signal 0 = existence check, no actual signal sent
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # Process exists but we lack permission to signal it — still alive.
        return True


def _read_holder_pid(lock_path: Path) -> Optional[int]:
    """Best-effort read of the holder PID from the lock file JSON."""
    try:
        data = lock_path.read_text(encoding="utf-8").strip()
        if data:
            return json.loads(data).get("pid")
    except Exception:
        pass
    return None


def _clear_stale_lock(lock_path: Path, holder_pid: int, job_label: str) -> None:
    """Remove a lock file left behind by a dead process."""
    logger.warning(
        "Holder pid=%d is dead — clearing stale lock file for %s (%s)",
        holder_pid, job_label, lock_path,
    )
    try:
        lock_path.unlink(missing_ok=True)
        lock_path.touch(exist_ok=True)
    except Exception as exc:
        logger.warning("Failed to clear stale lock file: %s", exc)


def _read_holder_info(lock_path: Path) -> str:
    """Best-effort read of the JSON holder metadata written on acquire."""
    try:
        data = lock_path.read_text(encoding="utf-8").strip()
        if not data:
            return "unknown"
        try:
            obj = json.loads(data)
            return (
                f"pid={obj.get('pid')} job={obj.get('job')} "
                f"acquired_at={obj.get('acquired_at')}"
            )
        except Exception:
            # Older lock files / partial writes: surface the raw contents.
            return data
    except Exception:
        return "unknown"


def _infer_caller_module() -> Optional[str]:
    """Find the first frame outside this module for use as the default job label."""
    try:
        for frame_info in inspect.stack()[1:8]:
            mod = frame_info.frame.f_globals.get("__name__", "")
            if mod and mod != __name__ and not mod.startswith("contextlib"):
                return mod
    except Exception:
        pass
    return None


# -- platform helpers ---------------------------------------------------------

def _acquire(fd, lock_path: Path, *, max_wait_seconds: Optional[float], job_label: str) -> None:
    if os.name == "nt":
        _acquire_win(fd, lock_path, max_wait_seconds=max_wait_seconds, job_label=job_label)
    else:
        _acquire_posix(fd, lock_path, max_wait_seconds=max_wait_seconds, job_label=job_label)


def _release(fd) -> None:
    if os.name == "nt":
        _release_win(fd)
    else:
        _release_posix(fd)


def _acquire_posix(
    fd,
    lock_path: Path,
    *,
    max_wait_seconds: Optional[float],
    job_label: str,
) -> None:
    import fcntl

    # Try non-blocking first
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return
    except (OSError, BlockingIOError):
        pass

    # Lock is held — check if the holder is already dead.
    # When a process is killed (OOM, SIGKILL, etc.) the OS releases the flock
    # automatically, but the metadata JSON stays behind.  Detect this early,
    # log clearly, and clean the stale metadata so the next flock() succeeds.
    holder_pid = _read_holder_pid(lock_path)
    if holder_pid is not None and not _is_pid_alive(holder_pid):
        _clear_stale_lock(lock_path, holder_pid, job_label)
        # OS flock is already released — retry should succeed immediately.
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            logger.info(
                "Acquired browser profile lock (%s) after clearing stale holder (pid=%d)",
                lock_path, holder_pid,
            )
            return
        except (OSError, BlockingIOError):
            pass  # Genuinely held by another live process — fall through.

    # Queue up and wait
    holder = _read_holder_info(lock_path)
    logger.info(
        "Browser profile is busy, queuing %s behind holder [%s] (%s)...",
        job_label, holder, lock_path,
    )
    start = time.monotonic()
    last_log = start
    last_holder = holder
    last_stale_check = start

    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            waited = time.monotonic() - start
            logger.info(
                "Browser profile lock acquired by %s after waiting %.0fs",
                job_label, waited,
            )
            return
        except (OSError, BlockingIOError):
            now = time.monotonic()
            waited = now - start
            if max_wait_seconds is not None and waited >= max_wait_seconds:
                raise BrowserLockTimeout(
                    f"{job_label} waited {waited:.0f}s for browser profile lock "
                    f"(max {max_wait_seconds:.0f}s); holder [{_read_holder_info(lock_path)}]"
                )
            # Periodic stale-PID check — holder may have died mid-wait
            if now - last_stale_check >= 60:
                last_stale_check = now
                current_pid = _read_holder_pid(lock_path)
                if current_pid is not None and not _is_pid_alive(current_pid):
                    _clear_stale_lock(lock_path, current_pid, job_label)
                    continue  # retry flock immediately
            if now - last_log >= _WAIT_LOG_INTERVAL:
                current_holder = _read_holder_info(lock_path)
                if current_holder != last_holder:
                    logger.info(
                        "Lock holder changed while %s was waiting: [%s]",
                        job_label, current_holder,
                    )
                    last_holder = current_holder
                logger.info(
                    "Still waiting (%s, %.0fs elapsed) — holder [%s]",
                    job_label, waited, current_holder,
                )
                last_log = now
            time.sleep(2)


def _release_posix(fd) -> None:
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire_win(
    fd,
    lock_path: Path,
    *,
    max_wait_seconds: Optional[float],
    job_label: str,
) -> None:
    import msvcrt

    # Try non-blocking first
    try:
        msvcrt.locking(fd.fileno(), msvcrt.LK_NBLCK, 1)
        return
    except (OSError, IOError):
        pass

    # Lock is held — queue up and wait
    holder = _read_holder_info(lock_path)
    logger.info(
        "Browser profile is busy, queuing %s behind holder [%s] (%s)...",
        job_label, holder, lock_path,
    )
    start = time.monotonic()
    last_log = start
    last_holder = holder

    while True:
        try:
            msvcrt.locking(fd.fileno(), msvcrt.LK_NBLCK, 1)
            waited = time.monotonic() - start
            logger.info(
                "Browser profile lock acquired by %s after waiting %.0fs",
                job_label, waited,
            )
            return
        except (OSError, IOError):
            now = time.monotonic()
            waited = now - start
            if max_wait_seconds is not None and waited >= max_wait_seconds:
                raise BrowserLockTimeout(
                    f"{job_label} waited {waited:.0f}s for browser profile lock "
                    f"(max {max_wait_seconds:.0f}s); holder [{_read_holder_info(lock_path)}]"
                )
            if now - last_log >= _WAIT_LOG_INTERVAL:
                current_holder = _read_holder_info(lock_path)
                if current_holder != last_holder:
                    logger.info(
                        "Lock holder changed while %s was waiting: [%s]",
                        job_label, current_holder,
                    )
                    last_holder = current_holder
                logger.info(
                    "Still waiting (%s, %.0fs elapsed) — holder [%s]",
                    job_label, waited, current_holder,
                )
                last_log = now
            time.sleep(2)


def _release_win(fd) -> None:
    import msvcrt
    try:
        fd.seek(0)
        msvcrt.locking(fd.fileno(), msvcrt.LK_UNLCK, 1)
    except Exception:
        pass
