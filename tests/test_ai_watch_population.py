"""EVERY READER OF THE STORED POSTS READS AI WATCH POSTS ONLY (iai-20, Parvathi 2026-12-15).

AI Watch is the only post pipeline. The old keyword search saves no posts since
2026-12-14 (its keywords only find accounts now), and the 116,540 posts it found alone
stay in `iai_item` as an archive, hidden from every reader: kept in the database, read
by nothing that shows or uses them. Hiding them works only if EVERY reader filters, and
a reader written later is the one that forgets. So this test reads the source of every
tracked Python file that queries `iai_item` and requires one of:

  * it uses `WATCH_ARM` (judge/industry_ai/view.py), the one definition of an AI Watch
    post: a watch list found it, whatever else did; or
  * it is named below with the reason it may read the whole table.

A new reader fails here until it does one or the other. The test is per FILE, so a
file that uses WATCH_ARM once is trusted for its other queries; those are named in
`ALSO_READS_BY_ID` where they look a post up by its own id or link.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Files that read the whole table on purpose, and why.
WHOLE_TABLE = {
    "scripts/audit_columns.py": "the column audit finds each column's readers",
    # Asked on the PR that added this test: the coding lane is anooj's, and its study
    # reads every stored post, kept or dropped.
    "scripts/coding_lane_phase0.py": "the coding lane's read-only study of every stored post",
    # Looks a post up by its own link, to embed a Reddit post a story already cites.
    "judge/industry_blogs.py": "looks up a cited Reddit post by its link",
}
#: Files that use WATCH_ARM and also look single posts up by id or link.
ALSO_READS_BY_ID = {
    "judge/news_stories.py": "a story's cited Reddit posts, by external id",
}


def _readers() -> set[str]:
    files = subprocess.run(
        ["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    out = set()
    for f in files:
        if f.startswith(("tests/", "docs/")):
            continue
        text = (ROOT / f).read_text(encoding="utf-8", errors="replace")
        if "FROM iai_item" in text or "from iai_item" in text:
            out.add(f)
    return out


def test_every_reader_of_the_posts_reads_ai_watch_posts_or_says_why_not():
    unexplained = []
    for f in sorted(_readers()):
        uses_arm = "WATCH_ARM" in (ROOT / f).read_text(encoding="utf-8", errors="replace")
        if not uses_arm and f not in WHOLE_TABLE:
            unexplained.append(f)
    assert not unexplained, (
        "these files query iai_item without WATCH_ARM (judge/industry_ai/view.py), so they "
        f"would read the old keyword search's archive: {unexplained}. Filter on WATCH_ARM, "
        "or name the file in WHOLE_TABLE with the reason it reads every row."
    )


def test_the_named_files_still_exist_and_still_read_the_table():
    """A stale entry is an exception nobody needs, and hides the next reader by name."""
    readers = _readers()
    stale = [f for f in [*WHOLE_TABLE, *ALSO_READS_BY_ID] if f not in readers]
    assert not stale, f"no longer query iai_item: {stale}"


def test_the_news_readers_and_community_trends_read_ai_watch_posts():
    for f in ("judge/news_reports.py", "judge/news_stories.py", "judge/community_trends.py",
              "judge/industry_ai/kind_read.py"):
        assert "WATCH_ARM" in (ROOT / f).read_text(encoding="utf-8"), f


def test_an_ai_watch_post_is_any_post_a_watch_list_found():
    from judge.industry_ai.view import KEYWORD_ARM, WATCH_ARM

    assert "left(qk, 6) = 'watch:'" in WATCH_ARM
    assert "general_ai" not in WATCH_ARM  # the flag no longer decides the page
    assert "NOT EXISTS" not in WATCH_ARM
    assert KEYWORD_ARM.startswith("(cardinality(query_keys) > 0 AND NOT EXISTS (")
    assert KEYWORD_ARM.endswith("WHERE left(qk, 6) = 'watch:'))")
