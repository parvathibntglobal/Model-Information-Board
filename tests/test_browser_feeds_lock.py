"""The one browser lock (collect/browser_feeds/lock.py), shared by the feeds and
the YouTube lane: a bounded wait, a dead holder's lock released, a live one's
never."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from collect.browser_feeds import lock
from collect.browser_feeds.config import load as load_config


def _ended_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _write(root, **info):
    (root / lock.LOCK_NAME).write_text(json.dumps(info), encoding="utf-8")


def test_the_lock_records_who_holds_it_and_is_gone_after(tmp_path):
    with lock.browser_lock(tmp_path, "run x-1", 0):
        info = lock.read_holder(tmp_path)
        assert info["holder"] == "run x-1" and info["pid"] == os.getpid()
        assert lock.holder_alive(info) is True
    assert lock.read_holder(tmp_path) is None


def test_the_lock_is_removed_when_the_block_raises(tmp_path):
    with pytest.raises(ValueError), lock.browser_lock(tmp_path, "run x-1", 0):
        raise ValueError("boom")
    assert not (tmp_path / lock.LOCK_NAME).exists()


def test_the_exit_leaves_a_lock_that_is_no_longer_its_own(tmp_path):
    """#773 review: in the accepted three-run race this run's lock can be
    replaced while it runs; its exit must not then remove the other run's."""
    said: list[str] = []
    with lock.browser_lock(tmp_path, "run x-1", 0, say=said.append):
        (tmp_path / lock.LOCK_NAME).unlink()
        _write(tmp_path, holder="run reddit-1", pid=os.getpid(), at="t")
    assert lock.read_holder(tmp_path)["holder"] == "run reddit-1"
    assert said and "run reddit-1" in said[-1] and "left the browser lock" in said[-1]


def test_a_lock_whose_write_failed_is_still_removed(tmp_path, monkeypatch):
    def fail(fd, data):
        raise OSError("disk full")

    monkeypatch.setattr(lock.os, "write", fail)
    with pytest.raises(OSError, match="disk full"), lock.browser_lock(tmp_path, "run x-1", 0):
        pytest.fail("must not enter")
    assert not (tmp_path / lock.LOCK_NAME).exists()


def test_a_live_holder_is_refused_by_name_and_left_alone(tmp_path):
    _write(tmp_path, holder="run reddit-1", pid=os.getpid(), at="t")
    with (
        pytest.raises(lock.LockHeld, match="run reddit-1"),
        lock.browser_lock(tmp_path, "run x-1", 0),
    ):
        pytest.fail("must not enter")
    assert lock.read_holder(tmp_path)["holder"] == "run reddit-1"


def test_a_live_holder_is_waited_for_then_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(lock, "POLL_SECONDS", 0.05)
    _write(tmp_path, holder="run reddit-1", pid=os.getpid(), at="t")
    said: list[str] = []
    with (
        pytest.raises(lock.LockHeld, match="waited"),
        lock.browser_lock(tmp_path, "run x-1", 1, say=said.append),
    ):
        pytest.fail("must not enter")
    assert said and "waiting for the browser lock, held by run reddit-1" in said[0]


def test_a_dead_holders_lock_is_released_saying_whose(tmp_path):
    _write(tmp_path, holder="run reddit-1", pid=_ended_pid(), at="t")
    said: list[str] = []
    with lock.browser_lock(tmp_path, "run x-1", 0, say=said.append):
        assert lock.read_holder(tmp_path)["holder"] == "run x-1"
    assert len(said) == 1 and said[0].startswith("released the browser lock of run reddit-1")
    assert [p.name for p in tmp_path.iterdir()] == []  # nothing left aside


def test_a_reused_pid_is_a_dead_holder(tmp_path):
    # this process is alive, but it is not the process that wrote the lock
    started = lock._process_started(os.getpid())
    if started is None:
        pytest.skip("no process start time on this platform")
    info = {"holder": "run reddit-1", "pid": os.getpid(), "pid_started": started + 1}
    assert lock.holder_alive(info) is False
    assert lock.holder_alive({**info, "pid_started": started}) is True


@pytest.mark.parametrize(
    "raw",
    ["", "not json", json.dumps({"holder": "old", "at": "t"}), json.dumps({"pid": "12"})],
)
def test_a_lock_naming_no_usable_pid_is_never_released(tmp_path, raw):
    (tmp_path / lock.LOCK_NAME).write_text(raw, encoding="utf-8")
    with pytest.raises(lock.LockHeld), lock.browser_lock(tmp_path, "run x-1", 0):
        pytest.fail("must not enter")
    assert (tmp_path / lock.LOCK_NAME).read_text(encoding="utf-8") == raw


def test_a_new_lock_caught_by_a_slower_waiters_release_is_put_back(tmp_path, monkeypatch):
    """Two waiters judge one dead lock; the faster releases it and takes a new
    one before the slower renames. The slower must put that new lock back."""
    dead = json.dumps({"holder": "run reddit-1", "pid": _ended_pid(), "at": "t"})
    new = json.dumps({"holder": "run x-1", "pid": os.getpid(), "at": "t2"})
    path = tmp_path / lock.LOCK_NAME
    path.write_text(dead, encoding="utf-8")
    real_replace = os.replace

    def faster_waiter_in_between(src, dst):
        path.write_text(new, encoding="utf-8")  # the other waiter's new lock
        real_replace(src, dst)

    monkeypatch.setattr(lock.os, "replace", faster_waiter_in_between)
    assert lock._release_if_dead(tmp_path, print) is False
    assert path.read_text(encoding="utf-8") == new
    assert [p.name for p in tmp_path.iterdir()] == [lock.LOCK_NAME]


@pytest.mark.parametrize("bad", [-1, 1.5, True, None])
def test_a_wait_that_is_not_a_whole_number_of_seconds_is_refused(tmp_path, bad):
    with pytest.raises(ValueError, match="wait_seconds"), lock.browser_lock(tmp_path, "x", bad):
        pass


def test_the_shipped_contract_waits_half_an_hour():
    """The YouTube team's collectors waited 1800 s for their lock; the shared
    lock refused at once until 2026-12-16."""
    assert load_config().lock_wait_seconds == 1800


def test_the_feeds_take_this_lock_and_raise_their_own_error(tmp_path):
    from collect.browser_feeds.session import browser_lock
    from collect.browser_feeds.state import StateError

    _write(tmp_path, holder="run youtube-1", pid=os.getpid(), at="t")
    with pytest.raises(StateError, match="run youtube-1"), browser_lock(tmp_path, "run x-1", 0):
        pytest.fail("must not enter")
