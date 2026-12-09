#!/usr/bin/env python3
"""
validate_storyboard.py (v1.0.5): Deterministic pre-render linter for
Papercut Studio storyboards.

Checks:
- Schema integrity & normalized coordinate bounds (rejects pixel coords as ERROR)
- Valid animation (`enter`/`exit`) and `anchor` values
- Element-to-element opaque cutout overlap detection (time-window aware)
- Real rendered bounding boxes for polaroid, headline_strip, torn_card, sticker_badge, highlighter
- Font readability floor & card text overflow checks
- Aspect-ratio-aware safe-zone checks (9:16 mobile HUD vs landscape/square 3% canvas bounds)
"""

import argparse
import json
import sys
from pathlib import Path

from papercut_engine import (
    DEFAULT_ANCHOR,
    OPAQUE_ELEMENTS,
    SAFEZONE_9_16,
    SAFEZONE_LANDSCAPE,
    SUPPORTED_ANCHORS,
    SUPPORTED_ELEMENTS,
    SUPPORTED_ENTERS,
    SUPPORTED_EXITS,
    SUPPORTED_TRANSITIONS,
    compute_polaroid_box,
    is_valid_color_spec,
    load_themes,
    measure_headline_strip_metrics,
    measure_torn_card_text_layout,
    resolve_anchor_center,
)

COLOR_FIELDS = ("color", "bg", "kicker_color", "text_color")
COLOR_LIST_FIELDS = ("colors", "text_colors")


def _as_number(value) -> float | None:
    """Return `value` as a float only when it is a real JSON number.

    Numeric-looking strings ("0.5") and booleans are rejected: the schema
    declares these fields numeric, and silently coercing them would hide
    authoring mistakes (in Python `float("0.5")` and `float(True)` both
    succeed, so a bare cast is not a type check).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _num_or(el: dict, field: str, default: float) -> float:
    """Numeric element field with fallback to its schema default.

    Used by compute_element_bounds() for fields the coordinate/dimension
    checks do not cover (doodle stroke/curve fields, headline max_width):
    a mistyped value must never crash bounds computation. The schema error
    itself is reported by _validate_secondary_numbers(); here the value
    simply falls back to the documented default so the remaining checks
    can still run for the rest of the storyboard.
    """
    val = _as_number(el.get(field, default))
    return default if val is None else val


def compute_element_bounds(el: dict, width: int, height: int) -> tuple[float, float, float, float] | None:
    """Return normalized (x1, y1, x2, y2) bounding box for foreground elements."""
    etype = el.get("type", "")
    if etype == "polaroid":
        return compute_polaroid_box(el, width, height)
    if etype == "headline_strip":
        m = measure_headline_strip_metrics(el, width, height)
        return (m["x1"], m["y1"], m["x2"], m["y2"])
    if etype == "torn_card":
        ew = float(el.get("w", 0.72)) * width
        eh = float(el.get("h", 0.22)) * height
        anchor = el.get("anchor", DEFAULT_ANCHOR["torn_card"])
        cx, cy = resolve_anchor_center(float(el.get("x", 0.44)) * width, float(el.get("y", 0.52)) * height, ew, eh, anchor)
        return ((cx - ew / 2.0) / width, (cy - eh / 2.0) / height, (cx + ew / 2.0) / width, (cy + eh / 2.0) / height)
    if etype == "sticker_badge":
        rad_px = float(el.get("radius", 0.095)) * min(width, height)
        anchor = el.get("anchor", DEFAULT_ANCHOR["sticker_badge"])
        cx, cy = resolve_anchor_center(float(el.get("x", 0.70)) * width, float(el.get("y", 0.22)) * height, rad_px * 2, rad_px * 2, anchor)
        return ((cx - rad_px) / width, (cy - rad_px) / height, (cx + rad_px) / width, (cy + rad_px) / height)
    if etype == "highlighter":
        ew = float(el.get("w", 0.58)) * width
        eh = float(el.get("h", 0.038)) * height
        anchor = el.get("anchor", DEFAULT_ANCHOR["highlighter"])
        cx, cy = resolve_anchor_center(float(el.get("x", 0.14)) * width, float(el.get("y", 0.48)) * height, ew, eh, anchor)
        return ((cx - ew / 2.0) / width, (cy - eh / 2.0) / height, (cx + ew / 2.0) / width, (cy + eh / 2.0) / height)
    if etype == "doodle_underline":
        scale = min(width, height) / 1080.0
        half_h_px = _num_or(el, "stroke_width", 6) * scale / 2.0 + 4.0 * scale
        x = _num_or(el, "x", 0.14)
        y = _num_or(el, "y", 0.40)
        w = _num_or(el, "w", 0.55)
        return (x, y - half_h_px / height, x + w, y + half_h_px / height)
    if etype == "doodle_circle":
        rx_px = _num_or(el, "rx", 0.22) * width
        ry_px = _num_or(el, "ry", 0.06) * height
        # The renderer always draws doodle_circle centered on (x, y) — its
        # anchor is fixed to "center" (see storyboard-schema.md) — so the
        # bounds must ignore any "anchor" value instead of mirroring an
        # override the engine would not honor.
        cx, cy = _num_or(el, "x", 0.45) * width, _num_or(el, "y", 0.50) * height
        return ((cx - rx_px) / width, (cy - ry_px) / height, (cx + rx_px) / width, (cy + ry_px) / height)
    if etype == "doodle_arrow":
        x1 = _num_or(el, "x1", 0.28)
        y1 = _num_or(el, "y1", 0.36)
        x2 = _num_or(el, "x2", 0.48)
        y2 = _num_or(el, "y2", 0.46)
        mx = (x1 + x2) / 2.0 + _num_or(el, "curve", -0.05)
        my = (y1 + y2) / 2.0 + _num_or(el, "curve_y", -0.04)
        pad = 0.012
        return (min(x1, x2, mx) - pad, min(y1, y2, my) - pad, max(x1, x2, mx) + pad, max(y1, y2, my) + pad)
    return None


def _validate_colors(el: dict, theme_colors: dict, sid: str, ei: int, errors: list[dict]) -> None:
    """Reject color values that are neither theme keys, CSS keywords, nor valid hex."""
    for field in COLOR_FIELDS:
        if field in el and el[field] is not None and not is_valid_color_spec(el[field], theme_colors):
            errors.append({
                "rule": "invalid-color",
                "scene": sid,
                "element": ei,
                "detail": f"`{field}` value {el[field]!r} is not a theme key, CSS color keyword, or valid #hex color.",
            })
    for field in COLOR_LIST_FIELDS:
        if field not in el:
            continue
        values = el[field]
        if not isinstance(values, list):
            errors.append({
                "rule": "invalid-color-list",
                "scene": sid,
                "element": ei,
                "detail": f"`{field}` must be a list of colors, got {values!r}.",
            })
            continue
        if not values:
            errors.append({
                "rule": "empty-color-list",
                "scene": sid,
                "element": ei,
                "detail": f"`{field}` must not be empty; the renderer cycles it per line and would divide by zero.",
            })
            continue
        for v in values:
            if not is_valid_color_spec(v, theme_colors):
                errors.append({
                    "rule": "invalid-color",
                    "scene": sid,
                    "element": ei,
                    "detail": f"`{field}` entry {v!r} is not a theme key, CSS color keyword, or valid #hex color.",
                })


def compute_overlap_fraction(
    box_a: tuple[float, float, float, float],
    box_b: tuple[float, float, float, float],
) -> tuple[float, float]:
    """Return (intersection_area, fraction_of_smaller_box) in normalized units."""
    ix1 = max(box_a[0], box_b[0])
    iy1 = max(box_a[1], box_b[1])
    ix2 = min(box_a[2], box_b[2])
    iy2 = min(box_a[3], box_b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0, 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = max(1e-9, (box_a[2] - box_a[0]) * (box_a[3] - box_a[1]))
    area_b = max(1e-9, (box_b[2] - box_b[0]) * (box_b[3] - box_b[1]))
    return inter, inter / min(area_a, area_b)


def _validate_normalized_coords(el: dict, sid: str, ei: int, errors: list[dict]) -> bool:
    """Reject pixel values or out-of-range ratios as schema ERRORs."""
    ok = True
    for pos_field in ("x", "y", "x1", "y1", "x2", "y2"):
        if pos_field in el and el[pos_field] is not None:
            val = _as_number(el[pos_field])
            if val is None:
                errors.append({"rule": "invalid-coordinate-type", "scene": sid, "element": ei,
                               "detail": f"`{pos_field}` must be a normalized float (0.0-1.0), got {el[pos_field]!r}."})
                ok = False
                continue
            if val < -0.25 or val > 1.25:
                hint = " (looks like pixel coordinates; use normalized 0.0-1.0 ratios)" if abs(val) > 2.0 else ""
                errors.append({
                    "rule": "coordinate-out-of-range",
                    "scene": sid,
                    "element": ei,
                    "detail": f"`{pos_field}={val:g}` is outside normalized ratio bounds [-0.25, 1.25]{hint}.",
                })
                ok = False

    for dim_field, max_v in [("w", 1.5), ("h", 1.5), ("radius", 0.5), ("rx", 0.8), ("ry", 0.8), ("font_size", 0.4), ("kicker_size", 0.25)]:
        if dim_field in el and el[dim_field] is not None:
            val = _as_number(el[dim_field])
            if val is None:
                errors.append({"rule": "invalid-dimension-type", "scene": sid, "element": ei,
                               "detail": f"`{dim_field}` must be a positive normalized ratio, got {el[dim_field]!r}."})
                ok = False
                continue
            if val <= 0.0 or val > max_v:
                hint = " (looks like pixel units; use normalized 0.0-1.0 ratios)" if val > 2.0 else ""
                errors.append({
                    "rule": "dimension-out-of-range",
                    "scene": sid,
                    "element": ei,
                    "detail": f"`{dim_field}={val:g}` is outside valid ratio range (0.0, {max_v}]{hint}.",
                })
                ok = False
    return ok


# Numeric fields the coordinate/dimension checks above do not cover, per
# element type. They feed compute_element_bounds() and
# measure_headline_strip_metrics(), where a bare float() cast used to crash
# validation outright on a string/null value (and silently coerced numeric
# strings, which the schema's strict-number policy forbids elsewhere).
FIXED_ANCHOR_DETAILS = {
    "doodle_underline": "`doodle_underline` always renders from its (x, y) start point; its anchor is fixed to \"top-left\" and the renderer ignores any override.",
    "doodle_circle": "`doodle_circle` always renders centered on (x, y); its anchor is fixed to \"center\" and the renderer ignores any override.",
    "doodle_arrow": "`doodle_arrow` is positioned by its explicit endpoints (x1, y1) -> (x2, y2); it has no anchor and the renderer ignores any \"anchor\" value.",
}

SECONDARY_NUMERIC_FIELDS = {
    "doodle_underline": ("stroke_width",),
    "doodle_arrow": ("curve", "curve_y"),
    "headline_strip": ("max_width",),
}


def _validate_secondary_numbers(el: dict, sid: str, ei: int, errors: list[dict]) -> bool:
    """Reject non-numeric secondary fields as schema ERRORs (never crash)."""
    ok = True
    for field in SECONDARY_NUMERIC_FIELDS.get(el.get("type", ""), ()):
        if field in el and el[field] is not None and _as_number(el[field]) is None:
            errors.append({
                "rule": "invalid-numeric-field",
                "scene": sid,
                "element": ei,
                "detail": f"`{field}` must be a number, got {el[field]!r}.",
            })
            ok = False
    return ok


def validate_storyboard(storyboard: dict, storyboard_dir: Path | None = None) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []
    base_dir = storyboard_dir or Path(".")
    themes = load_themes()

    w_num = _as_number(storyboard.get("width", 1080))
    h_num = _as_number(storyboard.get("height", 1920))
    fps_num = _as_number(storyboard.get("fps", 12))
    if w_num is None or h_num is None:
        errors.append({"rule": "invalid-dimensions",
                       "detail": f"Canvas width/height must be numbers, got width={storyboard.get('width')!r}, height={storyboard.get('height')!r}."})
    if fps_num is None:
        errors.append({"rule": "invalid-fps", "detail": f"FPS must be a number, got {storyboard.get('fps')!r}."})
    w = int(w_num) if w_num is not None else 1080
    h = int(h_num) if h_num is not None else 1920
    fps = int(fps_num) if fps_num is not None else 12
    theme = storyboard.get("theme", "kraft-zine")
    is_vertical = h > w
    safezone_profile = "vertical-9x16-hud" if is_vertical else "landscape-3pct-bounds"
    theme_colors = themes.get(theme, {})
    min_readable_px = max(20, int(round(0.017 * h)))

    if w < 128 or h < 128:
        errors.append({"rule": "invalid-dimensions", "detail": f"Canvas {w}x{h} is too small (minimum 128x128)."})
    if fps < 1 or fps > 60:
        errors.append({"rule": "invalid-fps", "detail": f"FPS {fps} out of range (1-60)."})
    if theme not in themes:
        errors.append({"rule": "unknown-theme", "detail": f"Theme '{theme}' not found. Valid: {sorted(themes.keys())}."})

    scenes = storyboard.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        errors.append({"rule": "missing-scenes", "detail": "Storyboard must contain a non-empty 'scenes' array."})
        return {
            "valid": False,
            "version": "1.0.5",
            "safezone_profile": safezone_profile,
            "errors": errors,
            "warnings": warnings,
            "total_duration_s": 0.0,
            "total_frames": 0,
        }

    total_duration = 0.0
    for si, sc in enumerate(scenes):
        sid = sc.get("id", f"scene_{si + 1}")
        dur = _as_number(sc.get("duration", 0.0))
        if dur is None:
            errors.append({"rule": "invalid-duration", "scene": sid, "detail": f"Scene duration must be a number of seconds, got {sc.get('duration')!r}."})
            continue
        if dur <= 0:
            errors.append({"rule": "invalid-duration", "scene": sid, "detail": f"Scene duration ({dur}) must be > 0."})
            continue
        total_duration += dur

        trans = sc.get("transition", "cut")
        if trans not in SUPPORTED_TRANSITIONS:
            errors.append({"rule": "unknown-transition", "scene": sid, "detail": f"Unsupported transition '{trans}'."})

        if sc.get("bg_override") is not None and not is_valid_color_spec(sc["bg_override"], theme_colors):
            errors.append({
                "rule": "invalid-color",
                "scene": sid,
                "detail": f"`bg_override` value {sc['bg_override']!r} is not a theme key, CSS color keyword, or valid #hex color.",
            })

        elements = sc.get("elements", [])
        if not isinstance(elements, list) or not elements:
            # Scenes the author explicitly marks allow_empty (e.g. the
            # silence_intro scene srt_to_storyboard.py generates for a
            # leading voiceover pause) are intentional, not a mistake.
            if not sc.get("allow_empty"):
                warnings.append({"rule": "empty-scene", "scene": sid, "detail": "Scene has no elements."})
            continue

        opaque_boxes: list[tuple[int, str, tuple[float, float, float, float], float, float, bool]] = []

        for ei, el in enumerate(elements):
            etype = el.get("type", "")
            if etype not in SUPPORTED_ELEMENTS:
                errors.append({"rule": "unknown-element", "scene": sid, "element": ei, "detail": f"Unsupported element type '{etype}'."})
                continue

            if "anchor" in el and el["anchor"] not in SUPPORTED_ANCHORS:
                errors.append({
                    "rule": "unknown-anchor",
                    "scene": sid,
                    "element": ei,
                    "detail": f"Unsupported anchor '{el['anchor']}'. Valid: {sorted(SUPPORTED_ANCHORS)}.",
                })

            # The renderer never reads "anchor" for the doodle elements —
            # each has a fixed anchor documented in storyboard-schema.md —
            # so an override is a schema error for all three, not just
            # doodle_circle.
            if etype in FIXED_ANCHOR_DETAILS and "anchor" in el and el["anchor"] != DEFAULT_ANCHOR[etype]:
                errors.append({
                    "rule": "unsupported-anchor-override",
                    "scene": sid,
                    "element": ei,
                    "detail": FIXED_ANCHOR_DETAILS[etype],
                })

            enter = el.get("enter", "pop")
            if enter not in SUPPORTED_ENTERS:
                errors.append({
                    "rule": "unknown-enter-animation",
                    "scene": sid,
                    "element": ei,
                    "detail": f"Unsupported enter animation '{enter}'. Valid: {sorted(SUPPORTED_ENTERS)}.",
                })

            exit_mode = el.get("exit", "none")
            if exit_mode not in SUPPORTED_EXITS:
                errors.append({
                    "rule": "unknown-exit-animation",
                    "scene": sid,
                    "element": ei,
                    "detail": f"Unsupported exit animation '{exit_mode}'. Valid: {sorted(SUPPORTED_EXITS)}.",
                })

            start = _as_number(el.get("start", 0.0))
            if start is None:
                errors.append({"rule": "invalid-element-time", "scene": sid, "element": ei, "detail": f"Element `start` must be a number of seconds, got {el.get('start')!r}."})
                start = 0.0
            end = _as_number(el["end"]) if el.get("end") is not None else dur
            if end is None:
                errors.append({"rule": "invalid-element-time", "scene": sid, "element": ei, "detail": f"Element `end` must be a number of seconds, got {el.get('end')!r}."})
                end = dur
            if start < 0 or start >= dur:
                errors.append({"rule": "start-out-of-bounds", "scene": sid, "element": ei, "detail": f"Element start ({start}s) outside scene duration ({dur}s)."})
            if end <= start:
                errors.append({"rule": "invalid-element-window", "scene": sid, "element": ei, "detail": f"Element end ({end}s) must be > start ({start}s)."})

            if not _validate_normalized_coords(el, sid, ei, errors):
                continue

            if not _validate_secondary_numbers(el, sid, ei, errors):
                continue

            _validate_colors(el, theme_colors, sid, ei, errors)

            if etype == "polaroid" and el.get("photo_aspect") is not None:
                aspect = _as_number(el["photo_aspect"])
                if aspect is None or aspect <= 0:
                    errors.append({
                        "rule": "invalid-photo-aspect",
                        "scene": sid,
                        "element": ei,
                        "detail": f"`photo_aspect` must be a positive number, got {el['photo_aspect']!r}.",
                    })

            if etype == "polaroid" and el.get("image"):
                ip = Path(el["image"])
                if not ip.is_absolute():
                    ip = base_dir / ip
                if not ip.exists():
                    warnings.append({
                        "rule": "missing-image-asset",
                        "scene": sid,
                        "element": ei,
                        "detail": f"Polaroid image '{el['image']}' not found; engine will render fallback risograph art.",
                    })

            if etype == "headline_strip" and el.get("lines"):
                hm = measure_headline_strip_metrics(el, w, h)
                if hm["raw_width_ratio"] > hm["max_width_ratio"]:
                    warnings.append({
                        "rule": "headline-line-too-wide",
                        "scene": sid,
                        "element": ei,
                        "detail": (
                            f"`headline_strip` widest line spans {hm['raw_width_ratio'] * 100:.0f}% of canvas width "
                            f"(limit {hm['max_width_ratio'] * 100:.0f}%); auto-fit shrinks font from "
                            f"{hm['base_font_size_px']}px to {hm['font_size_px']}px."
                        ),
                    })
                if hm["font_size_px"] < min_readable_px:
                    warnings.append({
                        "rule": "unreadable-font-size",
                        "scene": sid,
                        "element": ei,
                        "detail": (
                            f"`headline_strip` effective font size is {hm['font_size_px']}px "
                            f"(< {min_readable_px}px readability floor on {w}x{h}). Split into shorter lines."
                        ),
                    })

            if etype == "torn_card":
                words = len(str(el.get("text", "")).split())
                if words > 24:
                    warnings.append({
                        "rule": "dense-card-text",
                        "scene": sid,
                        "element": ei,
                        "detail": f"`torn_card` has {words} words (keep <= 20 words for crisp stop-motion readability).",
                    })
                layout = measure_torn_card_text_layout(el, w, h)
                if layout["still_overflows"]:
                    warnings.append({
                        "rule": "torn-card-text-overflow",
                        "scene": sid,
                        "element": ei,
                        "detail": f"`torn_card` text overflows card height `h={el.get('h', 0.22)}` even after auto-fit ({layout['eff_size_px']}px). Increase `h` or shorten copy.",
                    })
                elif layout["overflows_base"]:
                    warnings.append({
                        "rule": "torn-card-auto-shrunk",
                        "scene": sid,
                        "element": ei,
                        "detail": f"`torn_card` text exceeded base height and was auto-shrunk from {layout['base_size_px']}px to {layout['eff_size_px']}px.",
                    })
                if layout["eff_size_px"] < min_readable_px:
                    warnings.append({
                        "rule": "unreadable-font-size",
                        "scene": sid,
                        "element": ei,
                        "detail": (
                            f"`torn_card` effective font size is {layout['eff_size_px']}px "
                            f"(< {min_readable_px}px readability floor on {w}x{h}). Increase card `h` or shorten text."
                        ),
                    })

            box = compute_element_bounds(el, w, h)
            if box is not None:
                x1, y1, x2, y2 = box
                if etype in OPAQUE_ELEMENTS:
                    opaque_boxes.append((ei, etype, box, start, end, bool(el.get("allow_overlap", False))))

                if is_vertical:
                    if y2 > SAFEZONE_9_16["y2"] + 0.015:
                        warnings.append({
                            "rule": "safezone-bottom-overlap",
                            "scene": sid,
                            "element": ei,
                            "detail": f"`{etype}` bottom edge reaches y={y2:.2f} (> {SAFEZONE_9_16['y2']:.2f} Reels/Shorts/TikTok bottom HUD limit).",
                        })
                    if y1 < SAFEZONE_9_16["y1"] - 0.015:
                        warnings.append({
                            "rule": "safezone-top-overlap",
                            "scene": sid,
                            "element": ei,
                            "detail": f"`{etype}` top edge starts at y={y1:.2f} (< {SAFEZONE_9_16['y1']:.2f} top HUD limit).",
                        })
                    if x1 < SAFEZONE_9_16["x1"] - 0.015:
                        warnings.append({
                            "rule": "safezone-left-overlap",
                            "scene": sid,
                            "element": ei,
                            "detail": f"`{etype}` left edge starts at x={x1:.2f} (< {SAFEZONE_9_16['x1']:.2f} left safe-zone limit).",
                        })
                    if x2 > SAFEZONE_9_16["x2"] + 0.02 and y2 > 0.42:
                        warnings.append({
                            "rule": "safezone-right-overlap",
                            "scene": sid,
                            "element": ei,
                            "detail": f"`{etype}` right edge extends to x={x2:.2f} (> {SAFEZONE_9_16['x2']:.2f} right action rail).",
                        })
                    elif x2 > 1.0 + 0.015:
                        # Above the action rail the rail check does not
                        # apply, but an element past the canvas edge itself
                        # is cropped on every platform.
                        warnings.append({
                            "rule": "safezone-right-overlap",
                            "scene": sid,
                            "element": ei,
                            "detail": f"`{etype}` right edge extends to x={x2:.2f}, past the canvas edge (1.00); the overflow is cropped everywhere.",
                        })
                else:
                    lb = SAFEZONE_LANDSCAPE
                    if x1 < lb["x1"] or x2 > lb["x2"] or y1 < lb["y1"] or y2 > lb["y2"]:
                        warnings.append({
                            "rule": "canvas-bounds-overflow",
                            "scene": sid,
                            "element": ei,
                            "detail": f"`{etype}` box ({x1:.2f}, {y1:.2f})-({x2:.2f}, {y2:.2f}) crosses {w}x{h} title-safe bounds [0.03..0.97].",
                        })

        for i in range(len(opaque_boxes)):
            idx_a, type_a, box_a, st_a, en_a, allow_a = opaque_boxes[i]
            for j in range(i + 1, len(opaque_boxes)):
                idx_b, type_b, box_b, st_b, en_b, allow_b = opaque_boxes[j]
                if allow_a or allow_b:
                    continue
                if not (st_a < en_b and st_b < en_a):
                    continue
                _, frac = compute_overlap_fraction(box_a, box_b)
                if frac >= 0.03:
                    warnings.append({
                        "rule": "element-overlap",
                        "scene": sid,
                        "elements": [idx_a, idx_b],
                        "detail": (
                            f"`{type_b}` (#{idx_b}) overlaps `{type_a}` (#{idx_a}) by {frac * 100:.0f}% of the smaller element's area "
                            f"during {max(st_a, st_b):.2f}s–{min(en_a, en_b):.2f}s. Adjust positions or set `\"allow_overlap\": true` if intentional."
                        ),
                    })

    return {
        "valid": len(errors) == 0,
        "version": "1.0.5",
        "dimensions": f"{w}x{h}",
        "fps": fps,
        "theme": theme,
        "safezone_profile": safezone_profile,
        "scenes": len(scenes),
        "total_duration_s": round(total_duration, 2),
        "total_frames": int(round(total_duration * fps)),
        "errors": errors,
        "warnings": warnings,
    }


def main():
    parser = argparse.ArgumentParser(description="Validate a Papercut Studio JSON storyboard before rendering.")
    parser.add_argument("storyboard", help="Path to storyboard.json")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if warnings exist too")
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args()

    sb_path = Path(args.storyboard)
    if not sb_path.exists():
        print(f"Error: File not found: {sb_path}", file=sys.stderr)
        sys.exit(2)

    try:
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"Error: Could not parse storyboard JSON in {sb_path}: {exc}", file=sys.stderr)
        sys.exit(2)
    if not isinstance(sb, dict):
        print(f"Error: Storyboard root must be a JSON object, got {type(sb).__name__}: {sb_path}", file=sys.stderr)
        sys.exit(2)
    report = validate_storyboard(sb, storyboard_dir=sb_path.parent)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "VALID" if report["valid"] else "INVALID"
        sz_label = "9:16 mobile safe-zone" if report["safezone_profile"] == "vertical-9x16-hud" else "landscape/square canvas bounds"
        print(f"# Papercut Storyboard Validation: {status}")
        print(f"Canvas: {report['dimensions']} @ {report['fps']}fps | Theme: {report['theme']} | "
              f"Scenes: {report['scenes']} | Duration: {report['total_duration_s']}s ({report['total_frames']} frames)")
        if report["errors"]:
            print("\n## Errors")
            for e in report["errors"]:
                print(f"- [ERROR] `{e['rule']}` ({e.get('scene', 'root')}): {e['detail']}")
        if report["warnings"]:
            print("\n## Warnings")
            for w in report["warnings"]:
                print(f"- [WARN] `{w['rule']}` ({w.get('scene', 'root')}): {w['detail']}")
        if not report["errors"] and not report["warnings"]:
            print(f"All checks passed cleanly (schema, coordinates, animations, element overlaps, readability, and {sz_label}).")

    if not report["valid"] or (args.strict and report["warnings"]):
        sys.exit(1)


if __name__ == "__main__":
    main()
