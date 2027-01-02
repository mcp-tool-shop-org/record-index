"""Static WCAG 2.2 AA contrast checks for handbook Expressive Code focus rings."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STARLIGHT_CSS = ROOT / "site" / "src" / "styles" / "starlight-custom.css"


def _hex_luminance(color: str) -> float:
    clean = color.lstrip("#")
    value = int(clean, 16)
    channels = []
    for shift in (16, 8, 0):
        c = ((value >> shift) & 255) / 255.0
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _hex_luminance(fg)
    l2 = _hex_luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def _extract_focus_brd(css: str, selector_marker: str) -> str:
    idx = css.find(selector_marker)
    assert idx >= 0, f"missing selector marker: {selector_marker}"
    open_brace = css.find("{", idx)
    close_brace = css.find("}", open_brace)
    block = css[open_brace + 1 : close_brace]
    match = re.search(r"--ec-focusBrd\s*:\s*(#[0-9a-fA-F]{6})\s*;", block)
    assert match is not None, f"missing --ec-focusBrd in {selector_marker}"
    return match.group(1)


def test_expressive_code_focus_ring_contrast() -> None:
    css = STARLIGHT_CSS.read_text(encoding="utf-8")

    dark_root = _extract_focus_brd(css, ':root:not([data-theme="light"]) {')
    dark_ec = _extract_focus_brd(
        css,
        'html:root:not([data-theme="light"]) .expressive-code:not([data-theme="light"])',
    )
    assert dark_root == dark_ec
    assert _contrast_ratio(dark_ec, "#011627") >= 3.0
    assert _contrast_ratio(dark_ec, "#09090b") >= 3.0

    light_root = _extract_focus_brd(css, ':root[data-theme="light"] {')
    light_ec = _extract_focus_brd(
        css,
        'html:root[data-theme="light"] .expressive-code:not([data-theme="dark"])',
    )
    assert light_root == light_ec
    assert _contrast_ratio(light_ec, "#fbfbfb") >= 3.0
    assert _contrast_ratio(light_ec, "#ffffff") >= 3.0

    assert ".expressive-code pre:focus-visible" in css
    assert "outline: 3px solid var(--ec-focusBrd);" in css


def test_starlight_search_persistent_live_status_and_visible_label() -> None:
    """f3158215 & 1468907c: pre-mounted live status region and persistent search label."""
    search_src = (ROOT / "site" / "src" / "components" / "Search.astro").read_text(
        encoding="utf-8"
    )
    assert "data-st-search-status" in search_src
    assert 'role="status"' in search_src
    assert 'aria-live="polite"' in search_src
    assert 'aria-atomic="true"' in search_src
    assert "characterData: true" in search_src
    assert "setAttribute('role', 'status')" not in search_src
    assert "data-st-search-label" in search_src
    assert "Search documentation" in search_src
