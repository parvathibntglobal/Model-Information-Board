"""A post's Kite Pulse closing section links to Kite Pulse (slop audit, 2026-12-23).

The audit: "the Kite Pulse section in the Codex essay has no link, so an
interested reader has nowhere to click." Measured that day: 13 of the 498 stored
blog posts not rejected end on a Kite Pulse section, and none carried a link.
views.js adds it at render, so stored posts need no rewrite. There is no Kite
Pulse site: the link goes to the home page's Kite Pulse section.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LINK = '<a href="/#kite-pulse">See Kite Pulse on our home page</a>'


@pytest.fixture(scope="module")
def pages():
    node = shutil.which("node")
    if node is None:
        pytest.fail("node is required to render web/src/board/views.js")
    probe = str(ROOT / "tests" / "js" / "kp_closing_link.mjs")
    run = subprocess.run([node, probe], capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    if run.returncode:
        pytest.fail(f"kp_closing_link.mjs failed:\n{run.stderr}")
    return json.loads(run.stdout)


@pytest.mark.parametrize("slug", ["kp", "kp-versus"])
def test_the_kite_pulse_section_ends_with_its_link(pages, slug):
    page = pages[slug]
    assert page.count(LINK) == 1
    # After the section's own text, not before it.
    assert page.index("Kite Pulse is made by the company") < page.index(LINK)


def test_a_post_without_a_kite_pulse_section_has_no_link(pages):
    assert "#kite-pulse" not in pages["plain"]


def test_the_link_goes_to_our_home_page_and_nowhere_else():
    note = (ROOT / "web" / "src" / "kitePulseNote.js").read_text(encoding="utf-8")
    assert "export const KP_HOME = '/#kite-pulse'" in note
    assert "kitepulse.com" not in note.lower()
    route = (ROOT / "web" / "src" / "components" / "KitePulseRoute.jsx").read_text(encoding="utf-8")
    assert "from '../kitePulseNote'" in route and "'/#kite-pulse'" not in route
