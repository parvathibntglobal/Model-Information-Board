"""Move one group of followed accounts from a draft list into the seed list.

A draft is a text file of groups, each opened by a `# <group name>` line and
listing one account per line. After a person has followed a group BY HAND,
`move_group` appends its accounts to the seed list and removes the group from
the draft. It is safe to run twice: a group that is not in the draft is
refused by name (never read as "from the top"), and an account the seed list
already names is skipped and reported, never written again (observation 0037:
a pasted block re-run on a missing header wrote the draft's top into the seed
list).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class SeedError(RuntimeError):
    pass


@dataclass(frozen=True)
class Moved:
    added: list[str]
    already: list[str]


def _accounts(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        s = line.split("#", 1)[0].strip()
        if s:
            out.append(s)
    return out


def move_group(draft: Path, seed: Path, group: str) -> Moved:
    if not draft.is_file():
        raise SeedError(f"draft {draft} does not exist")
    if not seed.is_file():
        raise SeedError(f"seed list {seed} does not exist")
    lines = draft.read_text(encoding="utf-8-sig").splitlines()
    header = f"# {group}".strip().lower()
    # "day 2" names "# day 2 - researchers"; it never names "# day 20".
    starts = [
        i
        for i, ln in enumerate(lines)
        if ln.strip().lower() == header or ln.strip().lower().startswith(header + " - ")
    ]
    if not starts:
        names = [
            ln.strip()[2:] for ln in lines if ln.strip().startswith("# ") and _is_group(lines, ln)
        ]
        raise SeedError(
            f"no group '# {group}' in {draft.name} - already moved? Groups left: {names or 'none'}"
        )
    if len(starts) > 1:
        raise SeedError(
            f"'# {group}' appears {len(starts)} times in {draft.name}; fix the draft by hand"
        )
    start = starts[0]
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].strip().startswith("# ")), len(lines)
    )
    wanted = _accounts(lines[start + 1 : end])
    if not wanted:
        raise SeedError(f"group '# {group}' names no account")

    seed_text = seed.read_text(encoding="utf-8-sig")
    have = {a.lower() for a in _accounts(seed_text.splitlines())}
    added = [a for a in wanted if a.lower() not in have]
    already = [a for a in wanted if a.lower() in have]

    if added:
        sep = "" if seed_text.endswith("\n") or not seed_text else "\n"
        seed.write_text(seed_text + sep + "\n".join(added) + "\n", encoding="utf-8")
    rest = lines[:start] + lines[end:]
    while rest and not rest[-1].strip():
        rest.pop()
    draft.write_text("\n".join(rest) + "\n", encoding="utf-8")
    return Moved(added=added, already=already)


def _is_group(lines: list[str], header_line: str) -> bool:
    """A '# ...' line is a group header when an account line follows it."""
    i = lines.index(header_line)
    for ln in lines[i + 1 :]:
        s = ln.strip()
        if s.startswith("#"):
            return False
        if s:
            return True
    return False
