"""The blog picture cap reads the shared ledger patiently (2026-12-23).

The cap REFUSES to draw when the `spend_ledger` table cannot be read, so the
per-call 2-second connect - right for `spent_today()`, which reads a floor
before every model call - stopped a blog ingest twice on a connection measured
at 1.5-1.7s. These pin the repair: a patient read waits the long timeout and is
not skipped by a pause an earlier miss started, and the short path is unchanged.
"""

from __future__ import annotations

import time

import pytest

from judge import spend_ledger

DSN = "postgresql://nobody@127.0.0.1:1/none"


class _FakeConn:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql):
        class _Rows:
            def fetchall(self):
                return []

        return _Rows()

    def close(self):
        pass


@pytest.fixture
def connects(monkeypatch):
    """Every connect_timeout psycopg was asked for; each connect succeeds."""
    import psycopg

    asked: list[float] = []

    def fake_connect(url, *, connect_timeout):
        asked.append(connect_timeout)
        return _FakeConn()

    monkeypatch.setenv("MODELBOARD_ALLOW_TEST_TELEMETRY", "1")
    monkeypatch.setattr(psycopg, "connect", fake_connect)
    spend_ledger.reset_telemetry_backoff()
    yield asked
    spend_ledger.reset_telemetry_backoff()


def test_the_patient_read_waits_longer_than_the_per_call_connect(connects):
    assert spend_ledger.read_database(DSN, patient=True) == []
    assert connects == [spend_ledger.PATIENT_READ_CONNECT_TIMEOUT]
    assert spend_ledger.PATIENT_READ_CONNECT_TIMEOUT > spend_ledger.TELEMETRY_CONNECT_TIMEOUT


def test_the_default_read_keeps_the_short_connect(connects):
    assert spend_ledger.read_database(DSN) == []
    assert connects == [spend_ledger.TELEMETRY_CONNECT_TIMEOUT]


def test_a_pause_skips_the_default_read_but_not_the_patient_one(connects, monkeypatch):
    monkeypatch.setattr(spend_ledger, "_unreachable_until", time.monotonic() + 1000)
    assert spend_ledger.read_database(DSN) is None, "the per-call path still backs off"
    assert connects == []
    assert spend_ledger.read_database(DSN, patient=True) == []
    assert connects == [spend_ledger.PATIENT_READ_CONNECT_TIMEOUT]
    # Skipped, not cleared: the other callers keep their short path.
    assert spend_ledger._unreachable_until > time.monotonic()


def test_read_everywhere_passes_patience_through(connects, tmp_path):
    calls, readable = spend_ledger.read_everywhere(tmp_path / "none.jsonl", dsn=DSN, patient=True)
    assert (calls, readable) == ([], True)
    assert connects == [spend_ledger.PATIENT_READ_CONNECT_TIMEOUT]


def test_the_picture_cap_reads_patiently(monkeypatch):
    import generate_sample_blogs as g

    seen: list[dict] = []

    def fake_read_everywhere(path=None, **kw):
        seen.append(kw)
        return [], True

    monkeypatch.setattr(spend_ledger, "read_everywhere", fake_read_everywhere)
    g.picture_spend_today(DSN)
    assert seen == [{"dsn": DSN, "patient": True}]


def test_an_unreadable_table_still_stops_the_pictures(monkeypatch):
    import generate_sample_blogs as g

    monkeypatch.setattr(spend_ledger, "read_everywhere", lambda path=None, **kw: ([], False))
    with pytest.raises(g.BuildError, match="cannot be read"):
        g.picture_spend_today(DSN)
