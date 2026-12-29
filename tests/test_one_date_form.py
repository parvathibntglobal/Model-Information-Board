"""Every date the web app prints is in one form, "22 Dec 2026" (2026-12-23).

The slop audit found three forms of one day across the site: "22 Dec 2026",
"Dec 22, 2026" and "2026-12-22". The second came from formatters that passed
the reader's locale (`undefined`, or no argument at all), so a US browser
printed US dates beside pages that print British ones. `web/src/dates.js`'s
`fmtDayUtc` was one of them.

This reads the source, not a page: every call that formats a date must name
'en-GB' as its locale. A call that formats a number (`n.toLocaleString()`) is
not a date and is not checked.
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "src"

# The first argument of these is always a locale, whatever the receiver is.
DATE_ONLY = re.compile(r"\.(toLocaleDateString|toLocaleTimeString)\(\s*([^,)]*)")
INTL = re.compile(r"Intl\.DateTimeFormat\(\s*([^,)]*)")
# toLocaleString formats numbers too: checked only when its options name a
# date part, or its receiver is a `new Date(...)` on the same line.
ANY = re.compile(r"\.toLocaleString\(\s*([^,)]*)([^)]*)")
DATE_PART = re.compile(r"\b(day|month|year|hour|minute|weekday|dateStyle|timeStyle)\s*:")
DATE_RECEIVER = re.compile(r"new Date\([^()]*(\([^()]*\)[^()]*)*\)\s*\.toLocaleString\(")

EN_GB = {"'en-GB'", '"en-GB"'}


def _sources():
    for p in sorted(WEB.rglob("*")):
        if p.suffix in {".js", ".jsx"} and "node_modules" not in p.parts:
            yield p


def _offences():
    out = []
    for p in _sources():
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//")[0] if line.lstrip().startswith("//") else line
            rel = f"{p.relative_to(ROOT).as_posix()}:{n}"
            for m in DATE_ONLY.finditer(code):
                if m.group(2).strip() not in EN_GB:
                    out.append(f"{rel}  {m.group(1)}({m.group(2).strip() or ''})")
            for m in INTL.finditer(code):
                if m.group(1).strip() not in EN_GB:
                    out.append(f"{rel}  Intl.DateTimeFormat({m.group(1).strip()})")
            for m in ANY.finditer(code):
                loc = m.group(1).strip()
                if loc in EN_GB:
                    continue
                if DATE_PART.search(m.group(1) + m.group(2)) or DATE_RECEIVER.search(code):
                    out.append(f"{rel}  toLocaleString({loc})")
    return out


def test_the_scan_reads_the_web_source():
    """An empty scan is a broken scan until shown otherwise."""
    files = list(_sources())
    assert len(files) > 200, f"only {len(files)} files under {WEB}"
    text = (WEB / "dates.js").read_text(encoding="utf-8")
    assert DATE_ONLY.search(text), "dates.js formats a date; the pattern no longer finds it"


def test_every_date_names_en_gb():
    offences = _offences()
    assert not offences, (
        "These format a date in the reader's locale, so a US browser prints "
        "'Dec 22, 2026' beside '22 Dec 2026'. Pass 'en-GB':\n  " + "\n  ".join(offences)
    )


def test_the_check_catches_what_it_is_for(tmp_path, monkeypatch):
    """One known offence of each shape, and one number that is not a date."""
    bad = tmp_path / "web" / "src"
    bad.mkdir(parents=True)
    (bad / "a.jsx").write_text(
        "const a = (iso) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric' })\n"
        "const b = (iso) => new Date(iso).toLocaleString()\n"
        "const c = new Intl.DateTimeFormat(undefined, { month: 'short' })\n"
        "const d = (n) => n.toLocaleString()\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "WEB", bad)
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    found = _offences()
    assert [f.split(":")[1].split()[0] for f in found] == ["1", "2", "3"], found
