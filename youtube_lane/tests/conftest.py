"""
Shared fixtures for the speaker pipeline test suite.

Integration tests require POSTGRES_URL to be set.
All test data uses 'test-' prefixed IDs for safe cleanup.
"""
import os
import uuid
import pytest

# ---------------------------------------------------------------------------
# Marker registration
# ---------------------------------------------------------------------------

def pytest_configure(config):
    config.addinivalue_line("markers", "integration: requires PostgreSQL")
    config.addinivalue_line("markers", "unit: no external dependencies")


# ---------------------------------------------------------------------------
# Database connection (session-scoped)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def db_conn():
    """Session-scoped DB connection. Skips all integration tests if POSTGRES_URL is missing."""
    dsn = os.getenv("POSTGRES_URL")
    if not dsn:
        pytest.skip("POSTGRES_URL not set — skipping integration tests")

    import psycopg
    from psycopg.rows import dict_row
    conn = psycopg.connect(dsn, row_factory=dict_row)
    yield conn
    conn.close()


# ---------------------------------------------------------------------------
# Cleanup (function-scoped, autouse for integration)
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean_speaker_tables(request):
    """Delete test data after each integration test. Only runs for tests that use db_conn."""
    yield

    # Only clean up if db_conn was actually requested (integration tests)
    if "db_conn" not in request.fixturenames:
        return

    db_conn = request.getfixturevalue("db_conn")
    with db_conn.cursor() as cur:
        cur.execute("DELETE FROM speaker_voice_candidates WHERE yt_video_id LIKE 'test-%%'")
        cur.execute("DELETE FROM speaker_merge_candidates WHERE speaker_id_a IN (SELECT id FROM speakers WHERE name LIKE 'Test %%')")
        cur.execute("DELETE FROM video_speaker_assignments WHERE yt_video_id LIKE 'test-%%'")
        cur.execute("DELETE FROM speaker_embeddings WHERE speaker_id IN (SELECT id FROM speakers WHERE name LIKE 'Test %%')")
        cur.execute("DELETE FROM speakers WHERE name LIKE 'Test %%'")
        cur.execute("DELETE FROM transcripts WHERE yt_video_id LIKE 'test-%%'")
        cur.execute("DELETE FROM videos WHERE yt_video_id LIKE 'test-%%'")
        cur.execute("DELETE FROM channels WHERE yt_channel_id LIKE 'test-%%'")
    db_conn.commit()


# ---------------------------------------------------------------------------
# Factory fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def create_channel(db_conn):
    """Factory: insert a test channel, return yt_channel_id."""
    def _create(name="Test Channel"):
        cid = f"test-ch-{uuid.uuid4().hex[:8]}"
        with db_conn.cursor() as cur:
            cur.execute(
                "INSERT INTO channels (yt_channel_id, name) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (cid, name),
            )
        db_conn.commit()
        return cid
    return _create


@pytest.fixture
def create_video(db_conn, create_channel):
    """Factory: insert a test video row (satisfies FK for voice candidates / assignments)."""
    def _create(channel_name="Test Channel"):
        cid = create_channel(channel_name)
        vid = f"test-vid-{uuid.uuid4().hex[:8]}"
        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO videos (yt_video_id, yt_channel_id, title, watch_url)
                VALUES (%s, %s, %s, %s)
                """,
                (vid, cid, f"Test Video {vid}", f"https://youtube.com/watch?v={vid}"),
            )
        db_conn.commit()
        return vid
    return _create


@pytest.fixture
def create_speaker(db_conn):
    """Factory: insert a speaker, return dict with id and name."""
    def _create(name=None, description=None):
        name = name or f"Test Speaker {uuid.uuid4().hex[:6]}"
        with db_conn.cursor() as cur:
            cur.execute(
                "INSERT INTO speakers (name, description) VALUES (%s, %s) RETURNING id, name, description",
                (name, description),
            )
            row = cur.fetchone()
        db_conn.commit()
        return dict(row)
    return _create


@pytest.fixture
def create_transcript_segments(db_conn):
    """Factory: insert transcript segments for a video."""
    def _create(yt_video_id, segments):
        """segments: list of (segment_id, speaker, start_time, end_time)"""
        with db_conn.cursor() as cur:
            for seg_id, speaker, start, end in segments:
                cur.execute(
                    """
                    INSERT INTO transcripts (yt_video_id, segment_id, speaker, start_time, end_time)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT DO NOTHING
                    """,
                    (yt_video_id, seg_id, speaker, start, end),
                )
        db_conn.commit()
    return _create


@pytest.fixture
def create_voice_candidate(db_conn):
    """Factory: insert a pending voice candidate, return the row dict."""
    def _create(yt_video_id, original_speaker, speaker_id, score=1.0):
        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO speaker_voice_candidates
                    (yt_video_id, original_speaker, matched_speaker_id, similarity_score, status)
                VALUES (%s, %s, %s, %s, 'pending')
                RETURNING id, yt_video_id, original_speaker, matched_speaker_id, similarity_score, status
                """,
                (yt_video_id, original_speaker, speaker_id, score),
            )
            row = cur.fetchone()
        db_conn.commit()
        return dict(row)
    return _create


@pytest.fixture
def create_merge_candidate(db_conn):
    """Factory: insert a pending merge candidate, return the row dict."""
    def _create(speaker_id_a, speaker_id_b, sim_score=0.9, llm_confidence=0.95, llm_reasoning="Same person"):
        a, b = min(speaker_id_a, speaker_id_b), max(speaker_id_a, speaker_id_b)
        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO speaker_merge_candidates
                    (speaker_id_a, speaker_id_b, similarity_score, llm_confidence, llm_reasoning, status)
                VALUES (%s, %s, %s, %s, %s, 'pending')
                RETURNING id, speaker_id_a, speaker_id_b, similarity_score, llm_confidence, status
                """,
                (a, b, sim_score, llm_confidence, llm_reasoning),
            )
            row = cur.fetchone()
        db_conn.commit()
        return dict(row)
    return _create


@pytest.fixture
def create_assignment(db_conn):
    """Factory: insert a video_speaker_assignment, return the row dict."""
    def _create(yt_video_id, original_speaker, speaker_id):
        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO video_speaker_assignments (yt_video_id, original_speaker, speaker_id)
                VALUES (%s, %s, %s)
                ON CONFLICT (yt_video_id, original_speaker) DO UPDATE SET speaker_id = EXCLUDED.speaker_id
                RETURNING id, yt_video_id, original_speaker, speaker_id
                """,
                (yt_video_id, original_speaker, speaker_id),
            )
            row = cur.fetchone()
        db_conn.commit()
        return dict(row)
    return _create


# ---------------------------------------------------------------------------
# FastAPI TestClient with auth override
# ---------------------------------------------------------------------------

@pytest.fixture
def test_app():
    """FastAPI TestClient with auth dependency overridden."""
    from src.auth_service import AuthenticatedUser
    from src.api.utils import require_auth
    from src.api import app

    fake_user = AuthenticatedUser(
        id="00000000-0000-0000-0000-000000000001",
        email="test@test.com",
        full_name="Test User",
        role="admin",
        is_active=True,
    )
    app.dependency_overrides[require_auth] = lambda: fake_user

    from fastapi.testclient import TestClient
    client = TestClient(app)
    yield client

    app.dependency_overrides.clear()
