"""Registry model names as extra AI terms for the feed, from a local file.

The Industry AI lane adds every registry model name to its AI terms when it
runs (scripts/run_industry_ai.py, `_registry_names`). The feed read the
contract's terms only, so a post naming a model and no listed term was tier 0:
4 of session 1's 11 tier-0 posts (2026-12-09, read by hand) were about AI, and
those that named a model named one the list lacked.

The feed touches no database while it runs. `refresh` reads the names ONCE,
read-only, and writes them to `relevance.model_names_file`; every session reads
that file. The file says when it was read and how many names it holds, and the
session record carries the count, so a stale or empty list is visible rather
than silent (rule 6). New models appear daily: refresh before a run of sessions.

The selection is the lane's, line for line: the part of `display_name` after
"Provider: ", kept only when it is at least 4 characters and has a digit (a
bare word such as "Claude" or "Grok" is in the contract's list already, and a
digit-free short name is too likely an everyday word).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

QUERY = "SELECT display_name FROM model_version WHERE display_name IS NOT NULL"


class ModelNamesError(Exception):
    pass


def select(display_names: list[str]) -> list[str]:
    """The lane's rule (scripts/run_industry_ai.py `_registry_names`)."""
    names = set()
    for name in display_names:
        short = name.split(": ", 1)[-1].strip()
        if len(short) >= 4 and any(ch.isdigit() for ch in short):
            names.add(short)
    return sorted(names)


def refresh(dsn: str | None, path: Path) -> list[str]:
    """Read the registry read-only and rewrite the file. Refuses loudly: a
    refresh that silently wrote nothing would read as "no models exist"."""
    if not dsn:
        raise ModelNamesError("DATABASE_URL is not set; nothing was read")
    import psycopg

    with psycopg.connect(
        dsn, connect_timeout=10, options="-c default_transaction_read_only=on"
    ) as conn:
        rows = [r[0] for r in conn.execute(QUERY).fetchall()]
    names = select(rows)
    if not names:
        raise ModelNamesError(f"{len(rows)} registry rows gave no name; the file was not changed")
    write(path, names, rows=len(rows))
    return names


def write(path: Path, names: list[str], *, rows: int) -> None:
    head = (
        f"# Registry model names, read {datetime.now().astimezone().isoformat()} read-only\n"
        f"# from model_version.display_name ({rows} rows) by browser_feeds.py model-names.\n"
        f"# {len(names)} names, selected by the Industry AI lane's rule. Do not edit by hand:\n"
        "# a refresh rewrites it.\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(head + "".join(f"{n}\n" for n in names), encoding="utf-8")
    tmp.replace(path)


def read(path_text: str) -> tuple[tuple[str, ...], str | None]:
    """(names, the "read ..." line) from the file. "" in the contract means no
    file on purpose: no names, and the session record says so. A path that
    names a missing or empty file is refused, never read as "no models"."""
    if not path_text.strip():
        return (), None
    p = Path(path_text)
    if not p.is_file():
        raise ModelNamesError(
            f"relevance.model_names_file {path_text!r} does not exist; "
            "run `browser_feeds.py model-names` first"
        )
    lines = p.read_text(encoding="utf-8").splitlines()
    names = tuple(ln.strip() for ln in lines if ln.strip() and not ln.startswith("#"))
    if not names:
        raise ModelNamesError(f"{path_text} holds no names; refresh it")
    when = next((ln[2:] for ln in lines if ln.startswith("# Registry model names, read")), None)
    return names, when
