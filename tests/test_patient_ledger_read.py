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

    def execute(self, sql, params=()):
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


def test_the_picture_cap_reads_patiently_and_only_today(monkeypatch):
    import generate_sample_blogs as g

    seen: list[dict] = []

    def fake_read_everywhere_why(path=None, **kw):
        seen.append(kw)
        return [], True, None

    monkeypatch.setattr(spend_ledger, "read_everywhere_why", fake_read_everywhere_why)
    g.picture_spend_today(DSN)
    assert seen == [{"dsn": DSN, "patient": True, "since": spend_ledger.day_start()}]


def test_an_unreadable_table_still_stops_the_pictures_and_says_why(monkeypatch):
    import generate_sample_blogs as g

    monkeypatch.setattr(spend_ledger, "read_everywhere_why",
                        lambda path=None, **kw: ([], False, "failed: ConnectionTimeout: timed out"))
    said = r"cannot be read \(failed: ConnectionTimeout: timed out\)"
    with pytest.raises(g.BuildError, match=said):
        g.picture_spend_today(DSN)


# ── today's rows only, and why a read failed (#844 review) ──────────────────


class _RecordingConn(_FakeConn):
    def __init__(self, sink, rows=()):
        self.sink, self.rows = sink, list(rows)

    def execute(self, sql, params=()):
        self.sink.append((sql, params))
        rows = self.rows

        class _Rows:
            def fetchall(self):
                return rows

        return _Rows()


def test_since_puts_the_day_in_the_query(monkeypatch):
    import psycopg

    asked: list = []
    monkeypatch.setenv("MODELBOARD_ALLOW_TEST_TELEMETRY", "1")
    monkeypatch.setattr(psycopg, "connect", lambda url, **kw: _RecordingConn(asked))
    spend_ledger.reset_telemetry_backoff()
    start = spend_ledger.day_start()
    assert spend_ledger.read_database(DSN, since=start) == []
    ((sql, params),) = asked
    assert sql.rstrip().endswith("where at >= %s") and params == (start,)
    asked.clear()
    spend_ledger.read_database(DSN)
    ((sql, params),) = asked
    assert "where" not in sql and params == (), "without since, the whole table as before"


def test_since_drops_older_file_rows_so_they_are_not_counted_missing(monkeypatch, tmp_path):
    from datetime import timedelta

    start = spend_ledger.day_start()
    old = spend_ledger.Call(at=start - timedelta(days=1), stage="blog", model="m", input_tokens=1,
                            output_tokens=1, usd=0.01, unmetered=False, machine="here")
    new = spend_ledger.Call(at=start + timedelta(minutes=1), stage="blog", model="m",
                            input_tokens=1, output_tokens=1, usd=0.02, unmetered=False,
                            machine="here")
    path = tmp_path / "ledger.jsonl"
    path.write_text(old.as_row() + "\n" + new.as_row() + "\n", encoding="utf-8")
    monkeypatch.setattr(spend_ledger, "read_database_why",
                        lambda dsn=None, **kw: spend_ledger.LedgerRead([new]))
    calls, readable, why = spend_ledger.read_everywhere_why(path, dsn=DSN, since=start)
    assert ([c.id for c in calls], readable, why) == ([new.id], True, None)


def test_a_failed_connect_says_why(monkeypatch):
    import psycopg

    def refuse(url, **kw):
        raise psycopg.OperationalError("connection timeout expired")

    monkeypatch.setenv("MODELBOARD_ALLOW_TEST_TELEMETRY", "1")
    monkeypatch.setattr(psycopg, "connect", refuse)
    spend_ledger.reset_telemetry_backoff()
    try:
        read = spend_ledger.read_database_why(DSN, patient=True)
    finally:
        spend_ledger.reset_telemetry_backoff()
    assert read.calls is None
    assert read.reason == "failed: OperationalError: connection timeout expired"
    assert DSN not in read.reason, "never the address"


def test_a_failed_query_says_why(monkeypatch):
    import psycopg

    class _Broken(_FakeConn):
        def execute(self, sql, params=()):
            raise psycopg.errors.UndefinedTable('relation "spend_ledger" does not exist')

    monkeypatch.setenv("MODELBOARD_ALLOW_TEST_TELEMETRY", "1")
    monkeypatch.setattr(psycopg, "connect", lambda url, **kw: _Broken())
    spend_ledger.reset_telemetry_backoff()
    read = spend_ledger.read_database_why(DSN, patient=True)
    assert read.calls is None and read.reason.startswith("failed: UndefinedTable:")


def test_no_address_and_the_test_guard_are_named_too(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("MODELBOARD_ALLOW_TEST_TELEMETRY", "1")
    spend_ledger.reset_telemetry_backoff()
    why = spend_ledger.read_database_why(None, patient=True).reason
    assert why == spend_ledger.MIRROR_NOT_CONFIGURED
    monkeypatch.delenv("MODELBOARD_ALLOW_TEST_TELEMETRY")
    why = spend_ledger.read_database_why(DSN, patient=True).reason
    assert why == spend_ledger.MIRROR_TEST_GUARD
