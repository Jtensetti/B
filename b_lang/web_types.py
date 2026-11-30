"""Visual types, WCAG 2.1 contrast math, CSS layout units, and UI/Style schemas for B 0.21."""
from __future__ import annotations

import re
from typing import Any

from .types import BError

BUILTIN_VISUAL_UNITS = frozenset({"px", "rem", "pct", "vh", "vw", "ms", "deg"})
LENGTH_UNITS = frozenset({"px", "rem", "pct", "vh", "vw"})
DURATION_UNITS = frozenset({"ms"})
ANGLE_UNITS = frozenset({"deg"})

_HEX3_RE = re.compile(r"^#([0-9a-fA-F]{3})$")
_HEX6_RE = re.compile(r"^#([0-9a-fA-F]{6})$")


def parse_hex_color(raw: str) -> tuple[int, int, int, str]:
    """Validate #RGB or #RRGGBB hex string and return (r, g, b, canonical_hex)."""
    if not isinstance(raw, str):
        raise BError("E_COLOR", f"hex() expects a Text color literal like \"#0f172a\", got {type(raw).__name__}")
    m6 = _HEX6_RE.match(raw)
    if m6:
        h = m6.group(1).lower()
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), f"#{h}"
    m3 = _HEX3_RE.match(raw)
    if m3:
        h = m3.group(1).lower()
        h6 = f"{h[0]*2}{h[1]*2}{h[2]*2}"
        return int(h6[0:2], 16), int(h6[2:4], 16), int(h6[4:6], 16), f"#{h6}"
    raise BError("E_COLOR", f"Invalid hex color {raw!r}; expected #RGB or #RRGGBB (e.g. \"#0f172a\")")


def validate_rgb(r: int, g: int, b: int) -> tuple[int, int, int, str]:
    for name, val in (("r", r), ("g", g), ("b", b)):
        if type(val) is not int or not (0 <= val <= 255):
            raise BError("E_COLOR", f"rgb() channel {name}={val!r} must be an Int in 0..255")
    return r, g, b, f"#{r:02x}{g:02x}{b:02x}"


def _linearize(channel_255: int) -> float:
    s = channel_255 / 255.0
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def relative_luminance(r: int, g: int, b: int) -> float:
    return 0.2126 * _linearize(r) + 0.7152 * _linearize(g) + 0.0722 * _linearize(b)


def contrast_ratio(fg: tuple[int, int, int], bg: tuple[int, int, int]) -> float:
    l1 = relative_luminance(*fg)
    l2 = relative_luminance(*bg)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def is_large_text_style(props: dict[str, Any]) -> bool:
    """WCAG 2.1 large text: >= 24px (1.5rem) regular, or >= 18.66px (1.167rem) bold."""
    size_val = props.get("size")
    weight = props.get("weight")
    if not isinstance(size_val, tuple) or len(size_val) != 2:
        return False
    num, unit = size_val
    if not isinstance(num, (int, float)):
        return False
    px = num * 16.0 if unit == "rem" else (num if unit == "px" else 0.0)
    if px >= 24.0:
        return True
    if px >= 18.66 and weight in ("bold", "semibold"):
        return True
    return False


def check_wcag_contrast(fg: tuple[int, int, int, str], bg: tuple[int, int, int, str],
                        context: str, *, large_text: bool = False) -> float:
    ratio = contrast_ratio(fg[:3], bg[:3])
    required = 3.0 if large_text else 4.5
    if ratio < required:
        raise BError(
            "E_CONTRAST",
            f"{context}: WCAG AA contrast ratio {ratio:.2f}:1 is below {required:.1f}:1 "
            f"(foreground {fg[3]} on background {bg[3]})",
        )
    return ratio


# Style property schema: name -> (kind, extra)
# kind in {"color", "length_nonneg", "length_any", "pos_int", "duration_nonneg", "opacity", "enum"}
STYLE_PROPS: dict[str, tuple[str, Any]] = {
    "bg": ("color", "background-color"),
    "color": ("color", "color"),
    "border_color": ("color", "border-color"),
    "accent": ("color", "accent-color"),
    "padding": ("length_nonneg", "padding"),
    "padding_x": ("length_nonneg", "padding-inline"),
    "padding_y": ("length_nonneg", "padding-block"),
    "margin": ("length_any", "margin"),
    "margin_top": ("length_any", "margin-top"),
    "margin_bottom": ("length_any", "margin-bottom"),
    "gap": ("length_nonneg", "gap"),
    "radius": ("length_nonneg", "border-radius"),
    "width": ("length_nonneg", "width"),
    "min_width": ("length_nonneg", "min-width"),
    "max_width": ("length_nonneg", "max-width"),
    "height": ("length_nonneg", "height"),
    "min_height": ("length_nonneg", "min-height"),
    "size": ("length_pos", "font-size"),
    "border_width": ("length_nonneg", "border-width"),
    "columns": ("pos_int", "grid-template-columns"),
    "transition": ("duration_nonneg", "transition-duration"),
    "opacity": ("opacity", "opacity"),
    "weight": ("enum", {"normal": "400", "medium": "500", "semibold": "600", "bold": "700"}),
    "align": ("enum", {"start": "flex-start", "center": "center", "end": "flex-end", "stretch": "stretch"}),
    "justify": ("enum", {"start": "flex-start", "center": "center", "end": "flex-end", "between": "space-between", "around": "space-around"}),
    "wrap": ("enum", {"wrap": "wrap", "nowrap": "nowrap"}),
    "shadow": ("enum", {
        "none": "none",
        "sm": "0 1px 2px rgba(0,0,0,0.12)",
        "md": "0 4px 12px rgba(0,0,0,0.18)",
        "lg": "0 12px 28px rgba(0,0,0,0.25)",
    }),
    "cursor": ("enum", {"default": "default", "pointer": "pointer"}),
    "text_align": ("enum", {"left": "left", "center": "center", "right": "right"}),
}

UNIT_TO_CSS = {
    "px": "px",
    "rem": "rem",
    "pct": "%",
    "vh": "vh",
    "vw": "vw",
    "ms": "ms",
    "deg": "deg",
}

UI_CONTAINERS = frozenset({"header", "main", "section", "box", "row", "col", "grid", "card"})
UI_BUILTINS = frozenset({
    "page", "header", "main", "section", "box", "row", "col", "grid", "card",
    "group", "empty", "heading", "text", "badge", "metric", "divider",
    "button", "input", "number_input", "select", "toggle",
    "bar_chart", "progress_bar", "svg",
})
SVG_BUILTINS = frozenset({"svg_rect", "svg_circle", "svg_line", "svg_text"})
