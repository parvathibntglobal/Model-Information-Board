"""The paper fonts are fetched at build and never committed (2026-12-02).

Cabinet Grotesk and Switzer are under the ITF Free Font License v2.0, whose
section 02 forbids making the font files available through a public
repository; self-hosting them for our own site is allowed (section 01). So
`web/fetch-fonts.js` downloads them into a git-ignored folder at build
(#709 review, point 5; first raised on #705). These tests keep a later change
from committing them again, or from pointing a stylesheet at a committed copy.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER = "web/src/assets/fonts/paper"
FACES = {"cabinet-grotesk-500", "cabinet-grotesk-700", "cabinet-grotesk-800",
         "switzer-400", "switzer-500", "switzer-600"}


def _tracked(path: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "--", path], cwd=ROOT,
                         capture_output=True, text=True, check=True)
    return [line for line in out.stdout.splitlines() if line]


def test_no_paper_font_file_is_committed():
    assert _tracked(PAPER) == []
    tracked = _tracked("web")
    leaked = [p for p in tracked if Path(p).stem in FACES]
    assert leaked == [], f"paper fonts committed elsewhere: {leaked}"


def test_the_paper_font_folder_is_git_ignored():
    probe = f"{PAPER}/switzer-400.woff2"
    out = subprocess.run(["git", "check-ignore", "-q", "--no-index", probe], cwd=ROOT)
    assert out.returncode == 0, f"{probe} is not ignored by git"


def test_every_build_fetches_the_fonts_first():
    import json
    scripts = json.loads((ROOT / "web/package.json").read_text(encoding="utf-8"))["scripts"]
    for name in ("build", "dev", "build:single"):
        assert scripts.get(f"pre{name}") == "node fetch-fonts.js", name


def test_the_stylesheets_use_only_faces_the_build_fetches():
    """A weight added to a stylesheet but not to fetch-fonts.js would fail the
    build at bundling; this names it first."""
    fetch = (ROOT / "web/fetch-fonts.js").read_text(encoding="utf-8")
    fetched = set()
    for slug, weights in re.findall(r"slug: '([\w-]+)', weights: \[([\d, ]+)\]", fetch):
        fetched |= {f"{slug}-{w.strip()}" for w in weights.split(",")}
    assert fetched == FACES
    used = set()
    for css in (ROOT / "web/src/styles").glob("*.css"):
        used |= set(re.findall(r"fonts/paper/([\w-]+)\.woff2", css.read_text(encoding="utf-8")))
    assert used and used <= fetched, used - fetched


def test_every_fetched_face_has_a_sha256_pin():
    """#710 review: a font is used only when its hash is the pinned one, so
    every weight the script fetches carries a pin, written out in full."""
    fetch = (ROOT / "web/fetch-fonts.js").read_text(encoding="utf-8")
    faces = re.findall(r"slug: '([\w-]+)', weights: \[([\d, ]+)\], sha256: \{([^}]*)\}", fetch)
    assert {s for s, _, _ in faces} == {"cabinet-grotesk", "switzer"}
    for slug, weights, pins in faces:
        pinned = dict(re.findall(r"(\d+): '([0-9a-f]{64})'", pins))
        assert sorted(pinned) == sorted(w.strip() for w in weights.split(",")), slug
    assert "rename(part, face.file)" in fetch, \
        "a download must be renamed into place only after its hash matched"
