"""The SKIPPED sample (#748 review point 2, src/agents/skip_audit.py). No DB."""

import pytest

from src.agents import skip_audit as sa


def test_the_rate_comes_from_config_with_no_default(tmp_path):
    p = tmp_path / "a.yaml"
    p.write_text("skipped_sample_rate: 0.2\n", encoding="utf-8")
    assert sa.load_rate(p) == 0.2
    p.write_text("other: 1\n", encoding="utf-8")
    with pytest.raises(KeyError):
        sa.load_rate(p)
    with pytest.raises(FileNotFoundError):
        sa.load_rate(tmp_path / "missing.yaml")


@pytest.mark.parametrize("bad", ["0", "1.5", "-0.1"])
def test_a_rate_outside_zero_to_one_is_refused(tmp_path, bad):
    p = tmp_path / "a.yaml"
    p.write_text(f"skipped_sample_rate: {bad}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        sa.load_rate(p)


def test_the_shipped_config_reads():
    assert 0 < sa.load_rate() <= 1


@pytest.mark.parametrize(
    "n,rate,k", [(0, 0.2, 0), (1, 0.2, 1), (7, 0.2, 2), (10, 0.2, 2), (11, 0.2, 3), (3, 1.0, 3)]
)
def test_the_count_is_rounded_up(n, rate, k):
    ids = [f"v{i:010d}" for i in range(n)]
    assert len(sa.choose(ids, rate, seed=1)) == k


def test_the_same_seed_draws_the_same_videos_whatever_the_order():
    ids = [f"v{i:010d}" for i in range(20)]
    assert sa.choose(ids, 0.2, seed=42) == sa.choose(list(reversed(ids)), 0.2, seed=42)


def test_every_video_has_an_equal_chance():
    # 10 ids, 2 drawn each time: over 5,000 seeds each id is drawn ~1,000 times.
    ids = [f"v{i:010d}" for i in range(10)]
    hits = dict.fromkeys(ids, 0)
    for seed in range(5000):
        for v in sa.choose(ids, 0.2, seed):
            hits[v] += 1
    assert min(hits.values()) > 850 and max(hits.values()) < 1150


def test_the_candidate_rule_lets_a_drawn_video_through_and_never_a_rejected_one():
    sql = sa.CANDIDATE_STATUS_SQL
    assert "skip_audit_draw" in sql and "d.drawn" in sql
    assert sql.count("'REJECTED'") == 3  # both branches refuse REJECTED
