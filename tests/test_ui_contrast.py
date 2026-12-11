"""Every text colour must be readable on every surface it can land on.

WHY THIS IS A TEST AND NOT A REVIEW NOTE. `--text-3` was `#71717A` and failed
on ALL FIVE backgrounds this palette defined — 4.04:1 on `--bg` down to 3.24:1
on `--surface-3`, against a 4.5:1 minimum for body text. It was used 43 times
across `app.css` and `board.css`: evidence citations, meta lines, table
headers, timestamps, the breadcrumb. Nobody chose an unreadable colour; one
token drifted and every surface using it inherited the problem.

A ratio is arithmetic over two colours, so it can be checked rather than
argued about. This computes it the way WCAG defines it — sRGB relative
luminance, `(L1 + 0.05) / (L2 + 0.05)` — and fails with the numbers.

SINCE 2026-12-11 THE VALUES ARE THE DESIGN LIBRARY'S. `tokens.css` keeps the
board's names and points each at a semantic token of the library
(`web/src/design/css/tokens.css`), which sets it per edition: Day (`:root`,
`[data-theme="light"]`) and Night (`[data-theme="dark"]`). So this resolves
every name through the chain — board name, library semantic, library
primitive, hex — once per edition, and holds BOTH editions to the bar. A
translucent tint (`rgba(...)`, the Night edition's state tints) is composited
over the page background before it is measured, which is how it is painted.

OPACITY IS CHECKED TOO, because it multiplies against the token and is
invisible in a colour picker. `--text-3` at `opacity: .55` on the hero computed
to `#444449` — 2.02:1, the worst on the site — and neither the colour nor the
opacity looks wrong on its own.

SIZE IS DELIBERATELY NOT CHECKED HERE. It is a real legibility question and a
separate one; this file is about colour, and mixing them would make a contrast
failure and a typography preference fail the same test.
"""

from __future__ import annotations

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
STYLES = ROOT / "web" / "src" / "styles"
TOKENS = STYLES / "tokens.css"
LIBRARY_TOKENS = ROOT / "web" / "src" / "design" / "css" / "tokens.css"

#: WCAG 2.1 AA for body text. Large text (>=24px, or >=18.66px bold) may use
#: 3:1, but nothing in this palette is only ever used large, so the stricter
#: bar is the honest one to hold.
MINIMUM = 4.5

#: Every colour text is painted in.
TEXT_TOKENS = ("text", "text-2", "text-3", "pass", "warn", "fail", "info")
#: Every background text can land on.
SURFACE_TOKENS = ("bg", "bg-elev", "surface", "surface-2", "surface-3")
#: The model-type colours, painted as text on the Models pages.
TYPE_TOKENS = (
    "ty-text",
    "ty-image",
    "ty-video",
    "ty-speech",
    "ty-audio",
    "ty-transcription",
    "ty-decisions",
)
EDITIONS = ("day", "night")


def _strip(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def _decls(block: str) -> dict[str, str]:
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", block)}


def _block(css: str, selector_pattern: str) -> str:
    m = re.search(selector_pattern + r"\s*\{(.*?)\n\}", css, re.S | re.M)
    if not m:
        raise AssertionError(f"no block matching {selector_pattern!r}")
    return m.group(1)


def _edition(edition: str) -> dict[str, str]:
    """Every custom property in force in one edition: the board's names first,
    then the library's primitives and scales, then its edition block."""
    lib = _strip(LIBRARY_TOKENS.read_text(encoding="utf-8"))
    board = _strip(TOKENS.read_text(encoding="utf-8"))
    names: dict[str, str] = {}
    names.update(_decls(_block(board, r"^:root")))
    names.update(_decls(_block(lib, r"^:root")))  # 1 primitives + 4 scales
    if edition == "day":
        names.update(_decls(_block(lib, r'^:root,\s*\[data-theme="light"\]')))
        names.update(_decls(_block(board, r'^:root,\s*\[data-theme="light"\]')))
    else:
        names.update(_decls(_block(lib, r'^\[data-theme="dark"\]')))
        names.update(_decls(_block(board, r'^\[data-theme="dark"\]')))
    return names


def _rgba(value: str, names: dict[str, str], depth: int = 0) -> tuple[float, float, float, float]:
    if depth > 8:
        raise AssertionError(f"token chain too deep at {value!r}")
    value = value.strip()
    m = re.fullmatch(r"var\(\s*(--[a-z0-9-]+)\s*\)", value)
    if m:
        if m.group(1) not in names:
            raise AssertionError(f"{m.group(1)} is not defined in this edition")
        return _rgba(names[m.group(1)], names, depth + 1)
    m = re.fullmatch(r"#([0-9A-Fa-f]{6})", value)
    if m:
        h = m.group(1)
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 1.0)
    m = re.fullmatch(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([\d.]+)\s*\)", value)
    if m:
        return (int(m.group(1)), int(m.group(2)), int(m.group(3)), float(m.group(4)))
    raise AssertionError(f"cannot read a colour from {value!r}")


def colour(name: str, edition: str) -> tuple[int, int, int]:
    """The painted colour of `--name` in an edition; a translucent value is
    composited over the page background."""
    names = _edition(edition)
    if f"--{name}" not in names:
        raise AssertionError(f"--{name} is not defined")
    r, g, b, a = _rgba(names[f"--{name}"], names)
    if a < 1:
        pr, pg, pb, _ = _rgba(names["--bg-page"], names)
        r, g, b = (a * r + (1 - a) * pr, a * g + (1 - a) * pg, a * b + (1 - a) * pb)
    return (round(r), round(g), round(b))


def _luminance(rgb: tuple[int, int, int]) -> float:
    parts = [v / 255 for v in rgb]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def test_the_formula_matches_known_values():
    """A checker nobody has checked is not a checker."""
    assert contrast((255, 255, 255), (0, 0, 0)) == pytest.approx(21.0, abs=0.01)
    assert contrast((255, 255, 255), (255, 255, 255)) == pytest.approx(1.0, abs=0.01)


def test_the_chain_resolves_to_the_library_values():
    """Pins the premise: the board's names reach the library's hex values. If
    the chain broke, every pair below would fail or - worse - pass on a value
    nobody paints."""
    assert colour("bg", "day") == (0xFA, 0xF3, 0xE7)    # --p-paper-100
    assert colour("text", "day") == (0x22, 0x1E, 0x17)  # --p-ink-900
    assert colour("bg", "night") == (0x0E, 0x10, 0x20)  # --p-navy-950
    assert colour("text", "night") == (0xED, 0xEB, 0xF6)  # --p-lav-50


@pytest.mark.parametrize("edition", EDITIONS)
@pytest.mark.parametrize("text", TEXT_TOKENS + TYPE_TOKENS)
@pytest.mark.parametrize("surface", SURFACE_TOKENS)
def test_every_text_colour_is_readable_on_every_surface(text, surface, edition):
    t, s = colour(text, edition), colour(surface, edition)
    ratio = contrast(t, s)
    assert ratio >= MINIMUM, (
        f"{edition}: --{text} {t} on --{surface} {s} is "
        f"{ratio:.2f}:1, below the {MINIMUM}:1 minimum for body text"
    )


@pytest.mark.parametrize("edition", EDITIONS)
def test_the_three_text_tiers_stay_distinguishable(edition):
    """Otherwise the hierarchy collapses and a third tier earns nothing.

    Lifting `--text-3` until it passes is easy; lifting it until it is
    `--text-2` fixes contrast by deleting the distinction the token exists for.
    """
    assert contrast(colour("text", edition), colour("text-2", edition)) > 1.5
    assert contrast(colour("text-2", edition), colour("text-3", edition)) > 1.05


@pytest.mark.parametrize("edition", EDITIONS)
@pytest.mark.parametrize("state", ("pass", "warn", "fail", "info"))
def test_a_state_colour_reads_on_its_own_tint(state, edition):
    ratio = contrast(colour(state, edition), colour(f"{state}-dim", edition))
    assert ratio >= MINIMUM, f"{edition}: --{state} on --{state}-dim is {ratio:.2f}:1"


class TestNothingDimsTextTwice:
    def test_the_hero_hint_does_not_stack_opacity_on_the_dimmest_token(self):
        # --text-3 at .55 computed to #444449 — 2.02:1, and the opacity is
        # invisible in a colour picker.
        css = (STYLES / "app.css").read_text(encoding="utf-8")
        block = css[css.index(".hero-hint{"):]
        block = block[: block.index("}")]
        # COMMENTS STRIPPED FIRST. The rule's own comment explains why the
        # opacity was removed, and a check that cannot tell a mention from a
        # declaration fails on its own documentation - the fourth time that
        # has caught me in this codebase.
        block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
        assert "opacity" not in block, (
            "the token already carries the dimming; a second one on top is how "
            "text becomes unreadable without anybody choosing an unreadable colour"
        )

    def test_no_rule_combines_text_3_with_an_opacity_below_one(self):
        for css_file in STYLES.glob("*.css"):
            css = css_file.read_text(encoding="utf-8")
            for block in re.findall(r"\{[^{}]*\}", css):
                if "var(--text-3)" in block and re.search(r"opacity:\s*0?\.\d", block):
                    raise AssertionError(
                        f"{css_file.name}: a rule dims --text-3 with opacity as "
                        f"well: {block.strip()[:120]}"
                    )
