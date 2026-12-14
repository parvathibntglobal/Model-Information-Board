"""Lint the YouTube lane in two parts (#748 review, point 4).

    python youtube_lane/port/lint.py          (from the repository root)

The root `ruff check .` skips youtube_lane/ (pyproject.toml, extend-exclude),
because the team's files would fail the board's style rules thousands of times
and fixing them would turn the manifest's IDENTICAL rows into EDITED ones. This
script lints what that skip would otherwise hide:

- OUR files get the board's full rules (pyproject.toml's [tool.ruff]). A file
  is ours unless port/MANIFEST.md marks it IDENTICAL or EDITED, so a new file,
  and everything in port/, is linted in full by default.
- THE TEAM'S files (IDENTICAL or EDITED) get only the rules that find real
  bugs: E9, F63, F7 and F82 (syntax errors, broken comparisons, misplaced
  statements, undefined names). That set found 8 undefined names on
  2026-12-14, fixed as PORT FIXes.

Files come from `git ls-files`, so nothing untracked is read. Exits non-zero
when either part finds anything, or when either list is empty (an empty list
would pass over nothing).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

LANE = Path(__file__).resolve().parent.parent
REPO = LANE.parent
MANIFEST = LANE / "port" / "MANIFEST.md"
BUG_RULES = "E9,F63,F7,F82"
ROW = re.compile(r"^\| `([^`]+)` \| (IDENTICAL|EDITED|OURS) \|")


def team_files() -> set[str]:
    """Lane-relative paths the manifest marks IDENTICAL or EDITED."""
    out = set()
    for line in MANIFEST.read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if m and m.group(2) != "OURS":
            out.add(m.group(1))
    return out


def tracked_python() -> list[str]:
    """Lane-relative paths of every tracked .py file under youtube_lane/."""
    res = subprocess.run(
        ["git", "ls-files", "--", "*.py"],
        cwd=LANE, capture_output=True, text=True, check=True,
    )
    return sorted(p for p in res.stdout.splitlines() if p)


def split() -> tuple[list[str], list[str]]:
    team = team_files()
    files = tracked_python()
    ours = [f for f in files if f not in team]
    theirs = [f for f in files if f in team]
    return ours, theirs


def ruff(args: list[str], files: list[str]) -> int:
    paths = [str(Path("youtube_lane") / f) for f in files]
    return subprocess.run(
        [sys.executable, "-m", "ruff", "check", *args, *paths], cwd=REPO,
    ).returncode


def main() -> int:
    ours, theirs = split()
    if not ours or not theirs:
        print(f"lint: a list is empty (ours {len(ours)}, team {len(theirs)}); "
              "the manifest or git ls-files was not read")
        return 2
    print(f"lint: {len(ours)} of our files, full rules")
    a = ruff([], ours)
    print(f"lint: {len(theirs)} team files, bug rules only ({BUG_RULES})")
    b = ruff(["--select", BUG_RULES], theirs)
    return 1 if (a or b) else 0


if __name__ == "__main__":
    sys.exit(main())
