"""Every page the old nav and footer linked is linked from the new ones (#778).

#767 replaced `components/Nav.jsx` and `components/Footer.jsx` with the design
library's masthead and footer (`design/chrome/Masthead.jsx`, `Colophon.jsx`) and
left the old two unmounted. Blogs -> Videos was linked only from the old pair,
so the page lost every link to it and nothing failed: its route still answered,
and a suite that visits pages by address cannot see that no reader can get
there. Found on the deployed site, 2026-12-16.

The old files are kept, unmounted, so they serve here as the record of what the
site linked before the swap. If one is deleted, the first test fails and this
file is revisited, rather than passing over nothing.

WHAT THIS DOES NOT CHECK: links written some other way than `to: '/path'` in
those four files, and whether the masthead or footer is itself mounted.
"""

from __future__ import annotations

import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[1] / "web" / "src"
OLD = ("components/Nav.jsx", "components/Footer.jsx")
NEW = ("design/chrome/Masthead.jsx", "design/chrome/Colophon.jsx")
TO = re.compile(r"""\bto:\s*['"](/[^'"]*)['"]""")

#: An old link that is deliberately NOT carried over, with the reason. Empty on
#: 2026-12-16: every old link was in the new chrome once Videos was added.
DROPPED: dict[str, str] = {}


def _links(files: tuple[str, ...]) -> set[str]:
    return {m for f in files for m in TO.findall((SRC / f).read_text(encoding="utf-8"))}


def test_the_matcher_finds_links_in_all_four_files():
    # An empty set here would make the test below pass over nothing (rule 12).
    for f in (*OLD, *NEW):
        found = TO.findall((SRC / f).read_text(encoding="utf-8"))
        assert len(found) >= 10, f"{f}: only {len(found)} `to: '/...'` links matched"


def test_videos_is_linked_from_the_masthead_and_the_footer():
    for f in NEW:
        assert "/blogs/videos" in _links((f,)), f"{f} does not link /blogs/videos"


def test_every_old_link_is_in_the_new_chrome_or_declared_dropped():
    missing = sorted(_links(OLD) - _links(NEW) - set(DROPPED))
    assert not missing, (
        f"the old nav or footer linked {missing}, and the masthead and footer do "
        f"not. Add the link, or add the path to DROPPED with the reason."
    )


def test_no_declared_drop_is_stale():
    stale = sorted(p for p in DROPPED if p in _links(NEW) or p not in _links(OLD))
    assert not stale, f"DROPPED lists {stale}, which the new chrome links or the old never did"
