"""The YouTube lane's paid model calls reach spend_ledger as stage 'yt_lane'.

No database and no network: these check the rows scripts/yt_lane_spend.py builds
from the gate's record, what it refuses to turn into a row, and that the stage is
one the ledger, the schema and the migration all name.
"""

import importlib.util
import json
import pathlib

import pytest

from judge import spend_ledger

ROOT = pathlib.Path(__file__).resolve().parent.parent
MIGRATION = ROOT / "contract" / "migrations" / "20261217T0900_spend_ledger_yt_lane_stage.sql"


def _script():
    spec = importlib.util.spec_from_file_location(
        "yt_lane_spend", ROOT / "scripts" / "yt_lane_spend.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sent(**over):
    row = {"at": "2026-12-17T07:00:00+00:00", "kind": "sent", "caller": "agents/x.py:1 f",
           "model_asked": "deepseek/deepseek-v4-flash",
           "model_answered": "deepseek/deepseek-v4-flash-0423", "http_status": 200,
           "generation_id": "gen-1", "input_tokens": 6000, "output_tokens": 3000,
           "cost_usd": 0.0016}
    row.update(over)
    return row


def test_a_priced_call_becomes_one_row_at_the_reported_cost():
    mod = _script()
    kinds = mod.split([_sent()])
    (r,) = kinds["priced"]
    call = mod.call_from(r, r["cost_usd"])
    assert call.stage == spend_ledger.STAGE_YT_LANE == "yt_lane"
    assert (call.usd, call.unpriced, call.run_id) == (0.0016, False, "gen-1")
    assert call.model == "deepseek/deepseek-v4-flash-0423"
    assert (call.input_tokens, call.output_tokens) == (6000, 3000)


def test_the_row_id_is_its_content_so_a_second_run_adds_nothing():
    mod = _script()
    a = mod.call_from(_sent(), 0.0016)
    b = mod.call_from(_sent(), 0.0016)
    other = mod.call_from(_sent(generation_id="gen-2"), 0.0016)
    assert a.id == b.id and a.id != other.id


def test_what_is_not_a_row():
    mod = _script()
    kinds = mod.split([
        _sent(cost_usd=None),                       # waits for OpenRouter's figure
        _sent(http_status=502, generation_id=None),  # an error: billing unknown
        _sent(generation_id=None),                   # nothing to price by
        {"at": "2026-12-17T07:00:00+00:00", "kind": "refused", "why": "budget"},
        _sent(cost_usd=True),                        # a bool is not a cost
    ])
    assert [len(kinds[k]) for k in ("priced", "unpriced", "errors", "no_id", "refused")] == [
        0, 2, 1, 1, 1]


def test_unreadable_lines_are_counted_not_dropped(tmp_path):
    mod = _script()
    f = tmp_path / "calls.jsonl"
    f.write_text(json.dumps(_sent()) + "\nnot json\n[1]\n\n", encoding="utf-8")
    rows, bad = mod.read_lines(f)
    assert (len(rows), bad) == (1, 2)
    assert mod.read_lines(tmp_path / "absent.jsonl") == ([], 0)


def test_a_missing_cost_is_asked_of_openrouter_and_none_stays_none():
    mod = _script()

    class R:
        def __init__(self, status, body):
            self.status_code, self._b = status, body

        def json(self):
            return self._b

    priced = R(200, {"data": {"total_cost": 0.002}})
    assert mod.generation_cost("g", "k", get=lambda *a, **k: priced) == 0.002
    assert mod.generation_cost("g", "k", get=lambda *a, **k: R(200, {"data": {}})) is None
    assert mod.generation_cost("g", "k", get=lambda *a, **k: R(404, {})) is None

    def boom(*a, **k):
        raise OSError("no network")

    assert mod.generation_cost("g", "k", get=boom) is None


def test_the_stage_is_named_by_the_ledger_the_schema_and_the_migration():
    assert spend_ledger.STAGE_YT_LANE in spend_ledger.RECORDED_STAGES
    assert spend_ledger.STAGE_YT_LANE in spend_ledger.STAGE_LABELS
    tables = (ROOT / "contract" / "tables.sql").read_text(encoding="utf-8")
    # The last stage in the list; 'iai_discovery' (20261216T1100) sorts before it.
    assert "'iai_discovery', 'yt_lane'))" in tables
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "''yt_lane''::text])" in sql
    assert "WHO RUNS THIS MIGRATION, AND WHEN" in sql
    body = "\n".join(x for x in sql.splitlines() if not x.lstrip().startswith("--")).upper()
    assert "BEGIN;" not in body and "COMMIT" not in body


def test_the_script_takes_the_write_gate_and_never_estimates():
    src = (ROOT / "scripts" / "yt_lane_spend.py").read_text(encoding="utf-8")
    assert "writeguard_check(dsn" in src
    assert src.index("writeguard_check(") < src.index("spend_ledger.append_to_database(new")
    assert "llm_usage_log" in src.split('"""', 2)[1]  # the docstring says why it is not read
    assert "pricing_for" not in src and "_estimate_cost" not in src


def test_a_call_let_through_with_no_answer_is_reported_not_dropped():
    mod = _script()
    admitted = {"at": "2026-12-17T07:00:00+00:00", "kind": "admitted", "call_id": "a"}
    answered = {"at": "2026-12-17T07:00:00+00:00", "kind": "admitted", "call_id": "b"}
    kinds = mod.split([admitted, answered, _sent(call_id="b")])
    assert [r["call_id"] for r in kinds["no_answer"]] == ["a"]
    assert len(kinds["priced"]) == 1


def test_the_board_address_is_never_database_url(monkeypatch, tmp_path):
    # run after a job, DATABASE_URL is the lane's own local database (rule 12)
    mod = _script()
    monkeypatch.setattr(mod, "ROOT", tmp_path)  # no .env there
    monkeypatch.setattr(mod, "REPO_ENV", tmp_path / ".env")
    monkeypatch.delenv(mod.BOARD_DSN_KEY, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://example_user@127.0.0.1/lane")
    assert mod.board_dsn() is None
    monkeypatch.setenv(mod.BOARD_DSN_KEY, "postgresql://example_user@example.invalid/board")
    assert mod.board_dsn() == "postgresql://example_user@example.invalid/board"
    src = (ROOT / "scripts" / "yt_lane_spend.py").read_text(encoding="utf-8")
    code = src.split('"""', 2)[2]
    assert 'os.environ.get("DATABASE_URL")' not in code and "load_dotenv" not in code


def _without_environment(monkeypatch):
    # set, then delete: monkeypatch restores the original state afterwards, even
    # though the function under test writes the variable meanwhile
    monkeypatch.setenv("ENVIRONMENT", "placeholder")
    monkeypatch.delenv("ENVIRONMENT")


def test_a_hand_apply_reads_environment_from_the_repos_env(monkeypatch, tmp_path):
    """#833 review: the same gap as the publish sync. The board's address may
    come from the repo's .env, so ENVIRONMENT does too when the shell sets none."""
    from judge import writeguard

    mod = _script()
    env = tmp_path / ".env"
    env.write_text("ENVIRONMENT=staging\nSOME_OTHER_KEY=x\n", encoding="utf-8")
    monkeypatch.setattr(mod, "REPO_ENV", env)
    _without_environment(monkeypatch)
    monkeypatch.delenv("SOME_OTHER_KEY", raising=False)
    mod.environment_from_repo_env()
    assert mod.os.environ["ENVIRONMENT"] == "staging"
    assert "SOME_OTHER_KEY" not in mod.os.environ        # only ENVIRONMENT is taken
    writeguard.check("postgresql://u:p@db.example.net:5432/board",
                     command="yt_lane_spend.py --apply")   # passes


def test_a_hand_apply_still_refuses_development(monkeypatch, tmp_path):
    from judge import writeguard

    mod = _script()
    env = tmp_path / ".env"
    env.write_text("ENVIRONMENT=staging\n", encoding="utf-8")
    monkeypatch.setattr(mod, "REPO_ENV", env)
    monkeypatch.setenv("ENVIRONMENT", "development")     # the shell wins
    mod.environment_from_repo_env()
    with pytest.raises(writeguard.UnsafeWriteRefused):
        writeguard.check("postgresql://u:p@db.example.net:5432/board",
                         command="yt_lane_spend.py --apply")
    env.write_text("ENVIRONMENT=development\n", encoding="utf-8")
    _without_environment(monkeypatch)
    mod.environment_from_repo_env()                      # a .env saying development
    with pytest.raises(writeguard.UnsafeWriteRefused):
        writeguard.check("postgresql://u:p@db.example.net:5432/board",
                         command="yt_lane_spend.py --apply")


def test_the_lane_runner_records_spend_after_every_run():
    src = (ROOT / "youtube_lane" / "port" / "run_job.py").read_text(encoding="utf-8")
    assert '"yt_lane_spend.py"' in src and '"--apply", "--after-run"' in src
    assert "model_settings_check()" in src
