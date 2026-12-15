"""The board trust decisions' log (port/channel_trust_log.py; #765 review, point 2):
found from the lane's own folder whatever folder a command runs in, and compared
with the trusted-channel list's approval by whole times. No database."""

import importlib.util
import json
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml

PORT = Path(__file__).resolve().parents[2] / "port"
LANE = PORT.parent
_spec = importlib.util.spec_from_file_location("channel_trust_log", PORT / "channel_trust_log.py")
tl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tl)

EXPECTED = LANE / "var" / "channel_trust" / "decisions.jsonl"
SHOW_LOG = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "import channel_trust_log as m; print(m.LOG)")


def test_the_log_is_under_the_lane_from_any_folder(tmp_path):
    assert tl.LOG == EXPECTED
    out = subprocess.run([sys.executable, "-c", SHOW_LOG, str(PORT)], cwd=tmp_path,
                         capture_output=True, text=True, check=True)
    assert Path(out.stdout.strip()) == EXPECTED
    assert not (tmp_path / "var").exists()


def test_channel_trust_starts_from_another_folder_and_writes_nothing_there(tmp_path):
    # a tag the team does not use is refused before any database is asked; the
    # point is that the command found its log module and its .env from elsewhere
    got = subprocess.run([sys.executable, str(PORT / "channel_trust.py"), "set", "UCx",
                          "great", "--expect", "unknown"],
                         cwd=tmp_path, capture_output=True, text=True)
    assert got.returncode != 0
    assert "refused: 'great'" in got.stderr and "ModuleNotFoundError" not in got.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["channel_trust.py", "apply_trust_list.py"])
def test_neither_script_names_a_path_relative_to_the_working_folder(name):
    src = (PORT / name).read_text(encoding="utf-8")
    assert 'Path("var' not in src and "Path('var" not in src


def _log(tmp_path, *entries):
    p = tmp_path / "decisions.jsonl"
    p.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return p


def test_the_latest_decision_per_channel_is_kept_whole(tmp_path):
    p = _log(tmp_path,
             {"at": "2026-12-14T09:00:00+00:00", "channel_id": "UCa"},
             {"at": "2026-12-14T18:30:00+00:00", "channel_id": "UCa"},
             {"at": "2026-12-13T23:59:00+00:00", "channel_id": "UCb"})
    last = tl.board_last(p)
    assert last["UCa"] == datetime(2026, 12, 14, 18, 30, tzinfo=UTC)
    assert last["UCb"] == datetime(2026, 12, 13, 23, 59, tzinfo=UTC)
    assert tl.board_last(tmp_path / "none.jsonl") == {}


def test_a_list_approved_with_a_time_is_compared_to_the_minute():
    approved = tl.approved_at(
        yaml.safe_load("approved_on: 2026-12-14 12:00:00+00:00")["approved_on"])
    morning = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    evening = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)
    assert tl.board_wins(morning, approved) is False     # the list came later the same day
    assert tl.board_wins(evening, approved) is True
    assert tl.board_wins(None, approved) is False


def test_a_list_approved_with_a_date_alone_lets_that_days_board_decision_win():
    loaded = yaml.safe_load("approved_on: 2026-12-14")["approved_on"]
    for value in ("2026-12-14", date(2026, 12, 14), loaded):
        approved = tl.approved_at(value)
        assert approved == datetime(2026, 12, 14, tzinfo=UTC)
        assert tl.board_wins(datetime(2026, 12, 14, 0, 5, tzinfo=UTC), approved) is True
        assert tl.board_wins(datetime(2026, 12, 13, 23, 55, tzinfo=UTC), approved) is False


def test_a_time_without_a_timezone_is_refused_not_guessed():
    with pytest.raises(ValueError, match="without a timezone"):
        tl.approved_at("2026-12-14T12:00:00")
    with pytest.raises(ValueError, match="empty"):
        tl.approved_at(None)
