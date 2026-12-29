"""No internet is not a stop (2026-12-29).

On 2026-12-26 a waking laptop started five feeds before its Wi-Fi was back; each
failed on its first page, each failure counted, and all five were halted for
three days. These tests hold the two halves of the fix: an offline machine
starts no session, and a session the network leaves under pauses nothing."""

from __future__ import annotations

import contextlib
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml

from collect.browser_feeds import config as feeds_config
from collect.browser_feeds import online, session
from collect.browser_feeds.state import load_state

ROOT = Path(__file__).resolve().parents[1]
OFFLINE_ERROR = "Page.goto: net::ERR_INTERNET_DISCONNECTED at https://x.com/home"


def _raw() -> dict:
    return yaml.safe_load((ROOT / "contract" / "browser_feeds.yaml").read_text(encoding="utf-8"))


def _cfg(tmp_path, **platform):
    seed = tmp_path / "seed.txt"
    seed.write_text("@alpha\n", encoding="utf-8")
    raw = _raw()
    raw["platforms"]["x"].update(account_label="trial-x-1", seed_list=str(seed), **platform)
    return feeds_config.parse(raw)


def _script():
    spec = importlib.util.spec_from_file_location("_bf", ROOT / "scripts" / "browser_feeds.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Clock:
    """Time that passes only when slept."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


# ── the check ────────────────────────────────────────────────────────────


def test_one_host_answering_is_online():
    c = _Clock()
    up = online.wait_until_online(("a", "b"), 60, probe=lambda h: h == "b", sleep=c.sleep, clock=c)
    assert up and c.t == 0


def test_it_waits_for_the_wifi_to_come_back():
    c = _Clock()
    up = online.wait_until_online(("a",), 60, probe=lambda h: c.t >= 30, sleep=c.sleep, clock=c)
    assert up and 30 <= c.t <= 40


def test_it_gives_up_after_the_wait_and_asks_at_least_once():
    c, asked = _Clock(), []
    probe = lambda h: asked.append(h) or False  # noqa: E731
    assert not online.wait_until_online(("a",), 25, probe=probe, sleep=c.sleep, clock=c)
    assert c.t == 25
    asked.clear()
    assert not online.wait_until_online(("a",), 0, probe=probe, sleep=c.sleep, clock=c)
    assert asked == ["a"]


def test_no_host_to_ask_is_an_error_not_an_answer():
    with pytest.raises(ValueError, match="no host"):
        online.wait_until_online((), 0)


def test_a_connection_that_fails_is_not_an_answer(monkeypatch):
    def fail(*a, **k):
        raise OSError("getaddrinfo failed")

    monkeypatch.setattr(online.socket, "create_connection", fail)
    assert online.reaches("x.com") is False


@pytest.mark.parametrize(
    ("network", "says"),
    [
        (None, "network"),
        ({"hosts": [], "wait_seconds": 1}, "network.hosts"),
        ({"hosts": ["https://x.com/"], "wait_seconds": 1}, "network.hosts"),
        ({"hosts": ["x.com"], "wait_seconds": -1}, "network.wait_seconds"),
        ({"hosts": ["x.com"]}, "network.wait_seconds"),
    ],
)
def test_the_settings_have_no_default(network, says):
    raw = _raw()
    raw.pop("network")
    if network is not None:
        raw["network"] = network
    with pytest.raises(feeds_config.ConfigError) as e:
        feeds_config.parse(raw)
    assert any(says in p for p in e.value.problems)


# ── the command ──────────────────────────────────────────────────────────


@pytest.fixture
def feeds(tmp_path, monkeypatch):
    script = _script()
    cfg = _cfg(tmp_path, quiet_hours={"start": 0, "end": 1}, capture_only=False)
    monkeypatch.setattr(script.feeds_config, "load", lambda: cfg)
    monkeypatch.setattr(script, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(script.guard, "refusals", lambda *a: [])
    ran = []
    for name in ("run", "capture"):
        monkeypatch.setattr(script.session, name, lambda *a, _n=name, **k: ran.append(_n))
    for name in ("search_after_run", "cmd_spend", "copy_lane_admin"):
        monkeypatch.setattr(script, name, lambda *a, _n=name: ran.append(_n))
    return script, ran, tmp_path


@pytest.mark.parametrize("cmd", ["run", "capture"])
def test_offline_starts_no_session_and_records_nothing(feeds, monkeypatch, capsys, cmd):
    script, ran, root = feeds
    monkeypatch.setattr(script.online, "wait_until_online", lambda *a: False)
    assert script.main([cmd, "x"]) == script.EXIT_OFFLINE == 4
    assert ran == []
    st = load_state("x", root)
    assert (st.sessions, st.stops, st.paused) == ([], [], None)
    assert "no internet" in capsys.readouterr().out


def test_a_refused_session_does_not_ask_for_internet(feeds, monkeypatch):
    # Its own reasons are what a person needs, and at once.
    script, ran, _ = feeds
    monkeypatch.setattr(script.guard, "refusals", lambda *a: ["paused since ..."])
    monkeypatch.setattr(script.online, "wait_until_online",
                        lambda *a: pytest.fail("asked although refused"))
    assert script.main(["run", "x"]) == script.EXIT_REFUSED
    assert ran[0] == "run"  # the session prints the refusal, as before


# ── a session the network leaves under ───────────────────────────────────


class _Page:
    url = "about:blank"

    def __init__(self, error):
        self.error = error

    def goto(self, *a, **k):
        raise RuntimeError(self.error)

    def on(self, *a):
        pass

    def content(self):
        return "<html></html>"


def _session(tmp_path, monkeypatch, command, error):
    cfg = _cfg(tmp_path)
    ctx = type("Ctx", (), {"pages": [_Page(error)], "close": lambda self: None})()
    monkeypatch.setattr(session, "_playwright", lambda: contextlib.nullcontext(object()))
    monkeypatch.setattr(session, "open_context", lambda *a: (ctx, "test agent"))
    monkeypatch.setattr(session, "board_user_agent", lambda: "test agent")
    monkeypatch.setattr(session.robots, "ask", lambda *a: {"allowed": True})
    monkeypatch.setattr(session.guard, "refusals", lambda *a: [])
    monkeypatch.setattr(session.selection, "load_inputs", lambda cfg: None)
    monkeypatch.setattr(session.selection, "round1_terms", lambda inputs: ())
    monkeypatch.setattr(session.pictures, "check_reader", lambda cfg: None)
    monkeypatch.setattr(session.jev, "check", lambda cfg: None)
    now = datetime.now().astimezone() - timedelta(minutes=1)
    rec = getattr(session, command)(cfg, cfg.platforms["x"], tmp_path, now=now)
    return rec, load_state("x", tmp_path)


@pytest.mark.parametrize("command", ["run", "capture"])
def test_a_network_lost_in_the_session_pauses_nothing(tmp_path, monkeypatch, capsys, command):
    rec, st = _session(tmp_path, monkeypatch, command, OFFLINE_ERROR)
    assert rec["outcome"] == "offline" and "ERR_INTERNET" in rec["stop_reason"]
    assert (st.stops, st.paused, st.switched_off) == ([], None, None)
    assert [s["outcome"] for s in st.sessions] == ["offline"]  # it did use a session
    assert "not paused" in capsys.readouterr().out


@pytest.mark.parametrize("error", ["Page.goto: net::ERR_NAME_NOT_RESOLVED",
                                   "Page.goto: net::ERR_CONNECTION_RESET", "Timeout 60000ms"])
def test_any_other_failure_still_pauses(tmp_path, monkeypatch, error):
    rec, st = _session(tmp_path, monkeypatch, "run", error)
    assert rec["outcome"] == "error"
    assert st.paused is not None and len(st.stops) == 1


def test_an_offline_session_is_a_failed_run_never_a_good_one():
    assert _script().session_exit_code({"outcome": "offline"}, command="run") == 1
