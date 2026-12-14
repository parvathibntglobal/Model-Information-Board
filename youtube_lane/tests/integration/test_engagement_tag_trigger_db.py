"""
Integration tests for the videos engagement-tag trigger (migration 177,
PORT FIX for team defect #20). Requires POSTGRES_URL with migrations applied.

The trigger only fires on UPDATE OF view_count / published_at / like_count /
comment_count, so a test moves the last checkpoint back in time by updating
prev_view_checked_at alone, which does not fire it.
"""

import pytest


def _set_counts(db_conn, vid, *, views, published_hours_ago):
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE videos SET view_count = %s, published_at = NOW() - make_interval(hours => %s) "
            "WHERE yt_video_id = %s",
            (views, published_hours_ago, vid),
        )
    db_conn.commit()


def _age_checkpoint(db_conn, vid, hours):
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE videos SET prev_view_checked_at = NOW() - make_interval(hours => %s) "
            "WHERE yt_video_id = %s",
            (hours, vid),
        )
    db_conn.commit()


def _update_views(db_conn, vid, sql_expr):
    with db_conn.cursor() as cur:
        cur.execute(
            f"UPDATE videos SET view_count = {sql_expr} WHERE yt_video_id = %s "
            "RETURNING engagement_tag, prev_view_count, "
            "prev_view_checked_at > NOW() - interval '1 minute' AS moved",
            (vid,),
        )
        row = cur.fetchone()
    db_conn.commit()
    return row


@pytest.mark.integration
def test_new_counts_use_views_per_hour(db_conn, create_video):
    vid = create_video()
    _set_counts(db_conn, vid, views=12000, published_hours_ago=10)  # 1,200 views/hour
    with db_conn.cursor() as cur:
        cur.execute("SELECT engagement_tag FROM videos WHERE yt_video_id = %s", (vid,))
        assert cur.fetchone()["engagement_tag"] == "trending"


@pytest.mark.integration
def test_rewriting_the_same_count_keeps_the_tag(db_conn, create_video):
    vid = create_video()
    _set_counts(db_conn, vid, views=12000, published_hours_ago=10)
    _age_checkpoint(db_conn, vid, 24)
    row = _update_views(db_conn, vid, "view_count")
    assert row["engagement_tag"] == "trending"  # 064 gave 'declining'


@pytest.mark.integration
def test_small_gain_over_a_day_is_declining_not_viral(db_conn, create_video):
    vid = create_video()
    _set_counts(db_conn, vid, views=12000, published_hours_ago=10)
    _age_checkpoint(db_conn, vid, 24)
    row = _update_views(db_conn, vid, "view_count + 100")  # about 4 views/hour
    assert row["engagement_tag"] == "declining"  # 064 gave 'viral_trending'
    assert row["prev_view_count"] == 12000
    assert row["moved"] is True


@pytest.mark.integration
def test_real_gain_is_measured_over_the_time_since_the_last_count(db_conn, create_video):
    vid = create_video()
    _set_counts(db_conn, vid, views=12000, published_hours_ago=10)
    _age_checkpoint(db_conn, vid, 24)
    row = _update_views(db_conn, vid, "view_count + 24000")  # 1,000 views/hour
    assert row["engagement_tag"] == "trending"
