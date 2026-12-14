"""Fail on any disguise or direct YouTube fetch in the port that nobody reviewed. OURS.

    .venv/Scripts/python.exe port/outbound_check.py        # exit 1 on an unreviewed hit
    (port/manifest.py runs it too, on every regeneration)

Why (2026-12-11, team defect #22): our decision of 2026-12-09 - no browser
User-Agent, no disguise - was enforced only by the official-API bridge, which
is active in one data-source mode and hooks only httpx. After the switch to
RapidAPI, two team handle lookups sent browser-UA youtube.com fetches and one
stored 50 nonexistent channel ids. A decision held in memory and in a
mode-dependent layer did not survive the switch, so it is checked here, over
the code, whatever the mode.

Every hit must have a line in port/outbound_allowlist.txt:

    <path>|<pattern name>|<status>|<reason>

status is one of: held (the code cannot run: say why), unreached (no ported
caller: name the only callers), allowed (a request we accept: say what it
is). A listed entry that no longer matches anything is reported as stale.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "browser-ua": re.compile(r"Mozilla/5\.0"),
    "yt-dlp-lib": re.compile(r"^\s*(import yt_dlp|from yt_dlp)|YoutubeDL\(", re.M),
    "yt-dlp-cli": re.compile(r"""["']yt-dlp["']|yt_dlp_bin"""),
    "cookies": re.compile(r"cookiefile|MozillaCookieJar|cookies\.txt|YT_COOKIES"),
    "urllib-fetch": re.compile(r"urllib\.request\.(urlopen|Request)\("),
    "youtube-page-fetch": re.compile(
        r"""\.(get|post|request)\(\s*f?["']https?://(www\.|m\.)?youtube\.com"""
    ),
    "youtube-transcript-api": re.compile(r"youtube_transcript_api"),
}
STATUSES = {"held", "unreached", "allowed"}


def scan() -> dict[tuple[str, str], list[int]]:
    hits: dict[tuple[str, str], list[int]] = {}
    for p in sorted((ROOT / "src").rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        text = p.read_text(encoding="utf-8", errors="ignore")
        for name, rx in PATTERNS.items():
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                hits.setdefault((rel, name), []).append(line)
    return hits


def main() -> int:
    allow: dict[tuple[str, str], tuple[str, str]] = {}
    bad_lines = []
    path = ROOT / "port" / "outbound_allowlist.txt"
    for n, raw in (
        enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if path.exists() else []
    ):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        parts = raw.split("|", 3)
        if len(parts) != 4 or parts[2] not in STATUSES or not parts[3].strip():
            bad_lines.append(f"  allowlist line {n} malformed: {raw}")
            continue
        allow[(parts[0], parts[1])] = (parts[2], parts[3])
    hits = scan()
    unreviewed = sorted(k for k in hits if k not in allow)
    stale = sorted(k for k in allow if k not in hits)
    for (rel, name), lines in sorted(hits.items()):
        st = allow.get((rel, name), ("UNREVIEWED", ""))[0]
        print(f"  {st:10} {name:22} {rel}:{','.join(map(str, lines))}")
    for line in bad_lines:
        print(line)
    for rel, name in stale:
        print(f"  STALE      {name:22} {rel} (listed, no longer matches)")
    print(
        f"outbound check: {len(hits)} hits, {len(unreviewed)} unreviewed, "
        f"{len(stale)} stale, {len(bad_lines)} malformed"
    )
    return 1 if (unreviewed or bad_lines) else 0


if __name__ == "__main__":
    sys.exit(main())
