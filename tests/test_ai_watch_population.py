"""EVERY READER OF THE STORED POSTS READS AI WATCH POSTS ONLY (iai-20, Parvathi 2026-12-15).

AI Watch is the only post pipeline. The old keyword search saves no posts since
2026-12-14 (its keywords only find accounts now), and the posts it found alone (116,540
on the shared database on 2026-12-15) stay in `iai_item` as an archive, hidden from
every reader: kept in the database, read by nothing that shows or uses them. Hiding
them works only if EVERY reader filters, and a reader written later is the one that
forgets. So this test reads the source of every
tracked Python file that queries `iai_item` and requires one of:

  * it uses `WATCH_ARM` (judge/industry_ai/view.py), the one definition of an AI Watch
    post: a watch list found it, whatever else did. USED IN CODE (#760 review, point 3):
    the name must appear as a name in the program, read by `ast`, so a comment or a
    docstring that mentions it does not count; or
  * it is named below with the reason it may read the whole table.

A new reader fails here until it does one or the other. The test is per FILE, so a
file that uses WATCH_ARM once is trusted for its other queries; those are named in
`ALSO_READS_BY_ID` where they look a post up by its own id or link.

WHAT IT DOES NOT SEE: a file that reaches the table without the literal `FROM iai_item`
(only a `JOIN iai_item`, or a table name built at run time). One does today, in
docs/measurements/, which this test skips anyway; a reviewer still asks.
"""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Files that read the whole table on purpose, and why.
WHOLE_TABLE = {
    # The writer: stores, labels and retains every row, both populations.
    "collect/industry_ai/store.py": "the pipeline's writer, and retention over every row",
    # The relabel dry run reads every stored post and splits it by population itself
    # (`found_by`, which mirrors WATCH_ARM in Python).
    "collect/industry_ai/relabel_preview.py": "the relabel dry run reads every stored post",
    "scripts/audit_columns.py": "the column audit finds each column's readers",
    # Looks a post up by its own link, to embed a Reddit post a story already cites.
    "judge/industry_blogs.py": "looks up a cited Reddit post by its link",
    # Account discovery reads the KEYWORD posts on purpose: keywords find accounts and
    # communities only, never AI Watch posts (both exclude `watch:` query keys).
    "scripts/run_account_discovery.py": "--archive: kept keyword posts stand in for searches",
    "scripts/discover_reddit_communities.py": "communities from keyword-found Reddit posts",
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


def _uses_watch_arm(f: str, root: Path = ROOT) -> bool:
    """WATCH_ARM used IN CODE: as a name or an attribute (`view.WATCH_ARM`), including
    inside an f-string's braces. A comment, a docstring or a plain string that only
    mentions it is not a use (#760 review, point 3)."""
    tree = ast.parse((root / f).read_text(encoding="utf-8", errors="replace"))
    return any((isinstance(n, ast.Name) and n.id == "WATCH_ARM")
               or (isinstance(n, ast.Attribute) and n.attr == "WATCH_ARM")
               for n in ast.walk(tree))


def test_a_mention_in_a_comment_or_a_docstring_is_not_a_use(tmp_path):
    (tmp_path / "a.py").write_text('"""Reads WATCH_ARM."""\n# WATCH_ARM\nQ = "WATCH_ARM"\n')
    (tmp_path / "b.py").write_text('from v import WATCH_ARM\nQ = f"WHERE {WATCH_ARM}"\n')
    assert not _uses_watch_arm("a.py", tmp_path) and _uses_watch_arm("b.py", tmp_path)


def test_every_reader_of_the_posts_reads_ai_watch_posts_or_says_why_not():
    unexplained = []
    for f in sorted(_readers()):
        if not _uses_watch_arm(f) and f not in WHOLE_TABLE:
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
        assert _uses_watch_arm(f), f


def test_an_ai_watch_post_is_any_post_a_watch_list_found():
    from judge.industry_ai.view import KEYWORD_ARM, WATCH_ARM

    assert "left(qk, 6) = 'watch:'" in WATCH_ARM
    assert "general_ai" not in WATCH_ARM  # the flag no longer decides the page
    assert "NOT EXISTS" not in WATCH_ARM
    assert KEYWORD_ARM.startswith("(cardinality(query_keys) > 0 AND NOT EXISTS (")
    assert KEYWORD_ARM.endswith("WHERE left(qk, 6) = 'watch:'))")
