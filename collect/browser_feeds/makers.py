"""Which accounts are a tool's or company's own (platforms.<p>.maker_list).

Selection reads the list: a post from a listed account is the team's
"official_company" channel with "promotional" content (selection.as_video), as
the YouTube lane marks a vendor's own channel. A person keeps the list
(`browser_feeds.py maker x @handle`); nothing is added to it by code.

Selection reads only the kept list. The Industry AI tiers, a recorded field
that decides nothing (tiers.py, restored 2026-12-14), also find a maker by its
handle spelled out in the post's words; that match is unmeasured and stays
there, out of the selection.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


def fold_account(handle: str) -> str:
    """`@Name`, `name` and `@NAME` are one X account: X compares handles without case."""
    return "@" + handle.strip().lstrip("@").lower()


@dataclass(frozen=True)
class Makers:
    """The person-kept list, folded. `list_present` False means the file does not
    exist yet, which a page says, rather than reading as "a list with nobody on it"."""

    accounts: frozenset[str]
    list_path: str
    list_present: bool


def read_maker_list(list_path: str) -> tuple[frozenset[str], bool]:
    """The listed accounts, folded, and whether the file exists at all."""
    p = Path(list_path) if list_path else None
    if p is None or not p.is_file():
        return frozenset(), False
    accounts = set()
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            accounts.add(fold_account(line))
    return frozenset(accounts), True


def makers_for(plat) -> Makers:
    """The platform's maker list."""
    accounts, present = read_maker_list(plat.maker_list)
    return Makers(accounts, plat.maker_list, present)
