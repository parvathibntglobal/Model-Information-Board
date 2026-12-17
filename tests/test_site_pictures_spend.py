"""The home page's picture calls reach spend_ledger as stage 'site_picture' (#767 review).

No database: these check the rows scripts/record_site_pictures_spend.py builds
from the committed manifest, and that the stage is allowed everywhere a row of it
must pass (the code's list, contract/tables.sql, the migration).
"""

from __future__ import annotations

import importlib.util
import json
import pathlib

import pytest

from judge import spend_ledger

ROOT = pathlib.Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "web" / "src" / "design" / "art" / "home" / "manifest.json"
MIGRATION = ROOT / "contract" / "migrations" / "20261216T1000_spend_ledger_site_picture_stage.sql"


def _script():
    spec = importlib.util.spec_from_file_location(
        "record_site_pictures_spend", ROOT / "scripts" / "record_site_pictures_spend.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _entries() -> list[dict]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_one_row_per_manifest_entry_at_the_reported_cost():
    entries = _entries()
    calls = _script().calls_from(entries)
    assert len(calls) == len(entries)
    assert sum(c.usd for c in calls) == pytest.approx(sum(e["reported_usd"] for e in entries))
    assert {c.stage for c in calls} == {spend_ledger.STAGE_SITE_PICTURE}
    assert all(not c.unpriced for c in calls)


def test_every_row_has_its_own_id_and_the_ids_do_not_depend_on_the_host():
    calls = _script().calls_from(_entries())
    assert len({c.id for c in calls}) == len(calls)
    again = _script().calls_from(_entries())
    assert [c.id for c in calls] == [c.id for c in again]
    assert {c.machine for c in calls} == {"recorded-from-manifest"}


def test_an_entry_with_no_reported_cost_stops_the_run():
    bad = [dict(_entries()[0], reported_usd=None)]
    with pytest.raises(ValueError, match="no reported cost"):
        _script().calls_from(bad)


def test_the_manifest_holds_no_key():
    text = MANIFEST.read_text(encoding="utf-8").lower()
    for needle in ("sk-or-", "bearer ", "authorization", "api_key"):
        assert needle not in text


def test_the_stage_is_allowed_in_code_in_the_schema_and_by_the_migration():
    assert spend_ledger.STAGE_SITE_PICTURE == "site_picture"
    assert spend_ledger.STAGE_SITE_PICTURE in spend_ledger.RECORDED_STAGES
    assert spend_ledger.STAGE_SITE_PICTURE in spend_ledger.STAGE_LABELS
    tables = (ROOT / "contract" / "tables.sql").read_text(encoding="utf-8")
    # A later stage ('yt_lane', 2026-12-17) follows it in the list.
    assert "'iai_kind', 'site_picture'" in tables
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "''site_picture''::text])" in sql
    # The runner owns the transaction (a BEGIN/COMMIT here half-applies it).
    code = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    assert "COMMIT" not in code.upper() and "BEGIN;" not in code.upper()


def test_the_script_takes_the_write_gate_before_writing():
    src = (ROOT / "scripts" / "record_site_pictures_spend.py").read_text(encoding="utf-8")
    assert src.index("writeguard_check(") < src.index("append_to_database(")
