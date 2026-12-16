"""Each AI Watch run's printed log is kept on its record (#769, Parvathi and anooj,
2026-12-15). It lived only in the GitHub Actions log, which is deleted after 90 days.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from collect.industry_ai import config as iai_config

ROOT = Path(__file__).resolve().parents[1]


def _script():
    spec = importlib.util.spec_from_file_location(
        "run_industry_ai_log", ROOT / "scripts" / "run_industry_ai.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def script():
    return _script()


@pytest.fixture(scope="module")
def cfg():
    return iai_config.load()


def test_the_contract_caps_the_log(cfg):
    assert int(cfg.run["log_max_chars"]) > 0


def test_say_keeps_every_line_and_the_log_joins_them(script, cfg, capsys):
    script._LOG.clear()
    script.say("1 Harvest")
    script.say("  watch x: 3 request(s)")
    assert script.run_log(cfg) == "1 Harvest\n  watch x: 3 request(s)"
    assert "watch x" in capsys.readouterr().out  # still printed


def test_a_long_log_is_cut_and_says_so(script, cfg):
    script._LOG.clear()
    script.say("x" * 50)
    small = dataclasses.replace(cfg, run={**cfg.run, "log_max_chars": 20})
    got = script.run_log(small)
    assert got.startswith("x" * 20)
    assert got.endswith("[log cut at run.log_max_chars (20): 50 characters in all]")


def test_an_address_with_credentials_is_withheld(script, cfg):
    script._LOG.clear()
    script.say("error: could not reach postgresql://user:secret@db.example:5432/board now")
    got = script.run_log(cfg)
    assert "secret" not in got and "db.example" not in got
    assert "[an address with credentials, withheld] now" in got
    script._LOG.clear()
    script.say("linked https://example.com/post")
    assert script.run_log(cfg) == "linked https://example.com/post"  # no credentials


def test_each_run_starts_a_new_log(script):
    script._LOG.append("from an earlier run in this process")
    script.main(["--plan", "--platforms", "reddit", "--domains", "marketing"])
    assert "from an earlier run in this process" not in script._LOG


@pytest.fixture
def conn(test_dsn):
    from collect.db import apply_schema, connect
    from tests.conftest import assert_disposable, assert_safe_target

    assert_safe_target(test_dsn)
    connection = connect(test_dsn)
    try:
        assert_disposable(connection, test_dsn)
        connection.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        apply_schema(connection)
        connection.commit()
        yield connection
    finally:
        connection.rollback()
        connection.close()


def _watch_run(conn, rid, log):
    from collect.industry_ai import store

    store.start_run(conn, rid, mode="harvest", domains=[], platforms=["x"],
                    pipeline_version="test")
    store.finish_run(conn, rid, status="ok", requests={"x": 1}, quota={},
                     queries=[{"domain": "watch", "platform": "x", "query": "from:a"}],
                     counts={}, detail="1 new item(s)", log=log)


def test_the_log_is_stored_and_admin_reads_it_one_run_at_a_time(conn):
    from judge.industry_ai.view import WATCH_RUN, run_log

    _watch_run(conn, "with-log", "1 Harvest\n  watch x: 1 request(s)")
    _watch_run(conn, "no-log", None)
    assert conn.execute(f"SELECT count(*) FROM iai_run WHERE {WATCH_RUN}").fetchone()[0] == 2
    got = run_log(conn, "with-log")
    assert got["log"] == "1 Harvest\n  watch x: 1 request(s)" and got["status"] == "ok"
    assert run_log(conn, "no-log")["log"] is None  # kept none: said, not ''
    assert run_log(conn, "nobody") is None


def test_the_admin_list_says_which_runs_have_a_log_and_carries_none(conn):
    from judge.industry_ai.view import industry_ai_admin

    _watch_run(conn, "with-log", "a line")
    _watch_run(conn, "no-log", None)
    runs = {r["id"]: r for r in industry_ai_admin(conn)["watch_runs"]}
    assert runs["with-log"]["has_log"] is True and runs["no-log"]["has_log"] is False
    assert "a line" not in json.dumps(runs), "the list never carries the log itself"


def test_the_log_so_far_is_saved_at_a_stage_boundary(conn):
    """#769 review, point 1: a run stopped before `finish_run` keeps its log so far."""
    from collect.industry_ai import store
    from judge.industry_ai.view import run_log

    store.start_run(conn, "killed", mode="harvest", domains=[], platforms=["x"],
                    pipeline_version="test")
    conn.execute("UPDATE iai_run SET queries = %s WHERE id = 'killed'",
                 (json.dumps([{"domain": "watch", "platform": "x", "query": "from:a"}]),))
    store.save_log(conn, "killed", "1 Harvest\n  watch x: 1 request(s)")
    status, = conn.execute("SELECT status FROM iai_run WHERE id = 'killed'").fetchone()
    assert status == "running"  # never finished
    assert run_log(conn, "killed")["log"].endswith("watch x: 1 request(s)")


def test_the_script_saves_the_log_at_both_stage_boundaries_and_on_a_cancel():
    src = (ROOT / "scripts" / "run_industry_ai.py").read_text(encoding="utf-8")
    assert src.count("iai_store.save_log(conn, run_id, run_log(cfg))") == 2
    # The harvest's handler and the labelling block's (#769 review): matched on the code,
    # not on the comment beside it, so rewording the comment cannot fail this.
    assert src.count("except BaseException as e:") == 2


def test_a_run_refuses_before_any_request_without_the_column(conn):
    from collect.industry_ai import store

    conn.execute("ALTER TABLE iai_run DROP COLUMN log")
    assert "iai_run.log" in store.missing_columns(conn)
