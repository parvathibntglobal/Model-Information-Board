"""One holder at a time across threads and processes. OURS (#795 review, 2026-12-17).

The lane's model gate (llm_gate) and the list of videos it left waiting
(llm_waiting) are files that overlapping runs write: two scheduled jobs, or a
job and a by-hand script. A thread lock alone does not reach another process,
so this takes an OS lock on a lock file as well.

A holder that cannot get the lock within `wait_seconds` gets TimeoutError: the
caller decides what that means, and the gate refuses the call rather than
letting it through unchecked.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from pathlib import Path

_THREAD_LOCKS: dict[str, threading.Lock] = {}
_GUARD = threading.Lock()


def _thread_lock(path: Path) -> threading.Lock:
    with _GUARD:
        return _THREAD_LOCKS.setdefault(str(path.resolve()), threading.Lock())


def _try_lock(fh) -> None:
    if os.name == "nt":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fh) -> None:
    if os.name == "nt":
        import msvcrt

        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def locked(path: Path, wait_seconds: float):
    """Hold `path` (created if missing) for the block."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tl = _thread_lock(path)
    if not tl.acquire(timeout=wait_seconds):
        raise TimeoutError(f"{path.name} was held too long")
    try:
        with open(path, "a+b") as fh:
            deadline = time.monotonic() + wait_seconds
            while True:
                try:
                    _try_lock(fh)
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"{path.name} was held too long") from None
                    time.sleep(0.05)
            try:
                yield
            finally:
                _unlock(fh)
    finally:
        tl.release()
