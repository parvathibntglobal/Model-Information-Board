"""On the design pages, every text colour must be readable on every surface.

The design team's Phase 01 library (`web/src/design/`) is worn by selected
pages only: those `isDesignPage` in `web/src/design/pages.js` says yes to. Inside
them, `design/alias.css` keeps the board's token names (--bg, --text-2, --pass
...) and points each at a semantic token of the library
(`design/css/tokens.css`), which sets it per edition: Day (`:root`,
`[data-theme="light"]`) and Night (`[data-theme="dark"]`). Parts of those pages
not yet rebuilt on the library's own classes paint with those names, so they
are held to the same bar as the board's own palette in `test_ui_contrast.py`.

This resolves every name through the chain - board name, library semantic,
library primitive, hex - once per edition, and holds BOTH editions to the bar.
A translucent tint (`rgba(...)`, the Night edition's state tints) is composited
over the page background before it is measured, which is how it is painted.

Both files are scoped to `.mib-scope` at build time (`web/design-scope.js`);
the scoping keeps each rule's specificity and order, so reading the files'
own selectors here gives the values the design pages get.

Two findings this test made on 2026-12-11, now in alias.css: the library's
per-modality chart colours fail as text on paper (3.2-4.4:1), so the model-type
text colours (--ty-*) keep the board's text-tuned sets per edition; and the
problems red measures 4.45:1 on the library's sunken paper (the library's open
item VAL-81), so --surface-2 is the band paper, not the sunken one.
"""

from __future__ import annotations

import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DESIGN = ROOT / "web" / "src" / "design"
ALIASES = DESIGN / "alias.css"
LIBRARY_TOKENS = DESIGN / "css" / "tokens.css"

#: WCAG 2.1 AA for body text, as in test_ui_contrast.py.
MINIMUM = 4.5

#: Every colour text is painted in.
TEXT_TOKENS = ("text", "text-2", "text-3", "pass", "warn", "fail", "info")
#: Every background text can land on.
SURFACE_TOKENS = ("bg", "bg-elev", "surface", "surface-2", "surface-3")
#: The model-type colours, painted as text.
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
    """Every custom property in force in one edition inside the scope: the
    library's primitives and scales, the aliases (loaded after the library),
    then each file's edition block in the same order."""
    lib = _strip(LIBRARY_TOKENS.read_text(encoding="utf-8"))
    alias = _strip(ALIASES.read_text(encoding="utf-8"))
    names: dict[str, str] = {}
    names.update(_decls(_block(lib, r"^:root")))  # 1 primitives + 4 scales
    names.update(_decls(_block(alias, r"^:root")))
    if edition == "day":
        names.update(_decls(_block(lib, r'^:root,\s*\[data-theme="light"\]')))
        names.update(_decls(_block(alias, r'^:root,\s*\[data-theme="light"\]')))
    else:
        names.update(_decls(_block(lib, r'^\[data-theme="dark"\]')))
        names.update(_decls(_block(alias, r'^\[data-theme="dark"\]')))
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
    """Otherwise the hierarchy collapses and a third tier earns nothing."""
    assert contrast(colour("text", edition), colour("text-2", edition)) > 1.5
    assert contrast(colour("text-2", edition), colour("text-3", edition)) > 1.05


@pytest.mark.parametrize("edition", EDITIONS)
@pytest.mark.parametrize("state", ("pass", "warn", "fail", "info"))
def test_a_state_colour_reads_on_its_own_tint(state, edition):
    ratio = contrast(colour(state, edition), colour(f"{state}-dim", edition))
    assert ratio >= MINIMUM, f"{edition}: --{state} on --{state}-dim is {ratio:.2f}:1"
