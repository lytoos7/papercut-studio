#!/usr/bin/env python3
"""
papercut_engine.py (v1.0.5): Procedural stop-motion paper collage & risograph
rendering engine built purely on Python 3.10+ and Pillow (zero browser/Node.js).

Performance architecture:
- Caches tiled boiling paper backgrounds per theme/boil bucket.
- Caches settled element cutout + soft-shadow layers per (scene, element, boil_slot).
- Computes soft Gaussian drop shadows at half resolution (~4x faster with identical softness).
"""

import json
import math
import random
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

def _themes_path_candidates() -> list[Path]:
    """Every location themes.json can legitimately live, in lookup order."""
    import site
    import sys

    here = Path(__file__).resolve().parent
    candidates = [
        # In-repo / installed-skill layout: scripts/ sits beside references/.
        here.parent / "references" / "themes.json",
        # pip-installed layout: themes.json is installed as a data file
        # under <sys.prefix>/papercut-studio/ (see pyproject.toml).
        Path(sys.prefix) / "papercut-studio" / "themes.json",
    ]
    # `pip install --user .` puts data files under site.USER_BASE instead
    # of sys.prefix, so that base must be searched too.
    user_base = getattr(site, "USER_BASE", None)
    if user_base:
        candidates.append(Path(user_base) / "papercut-studio" / "themes.json")
    return candidates


def _resolve_themes_path() -> Path:
    candidates = _themes_path_candidates()
    for candidate in candidates:
        if candidate.exists():
            return candidate
    # Nothing found: report the standard install location in error messages.
    return candidates[1]


THEMES_PATH = _resolve_themes_path()

SAFEZONE_9_16 = {"x1": 0.056, "y1": 0.145, "x2": 0.815, "y2": 0.720}
SAFEZONE_LANDSCAPE = {"x1": 0.03, "y1": 0.03, "x2": 0.97, "y2": 0.97}

SUPPORTED_ELEMENTS = {
    "headline_strip",
    "torn_card",
    "polaroid",
    "sticker_badge",
    "highlighter",
    "doodle_underline",
    "doodle_circle",
    "doodle_arrow",
}
OPAQUE_ELEMENTS = {"headline_strip", "torn_card", "polaroid", "sticker_badge"}
SUPPORTED_TRANSITIONS = {"cut", "paper_swipe_left", "paper_swipe_up"}
SUPPORTED_ENTERS = {"pop", "drop", "slide_left", "slide_right", "slide_up", "slide_down", "draw", "none"}
SUPPORTED_EXITS = {"none", "pop", "drop", "slide_left", "slide_right", "slide_up", "slide_down"}
SUPPORTED_ANCHORS = {"center", "top-left"}

DEFAULT_ANCHOR = {
    "headline_strip": "center",
    "torn_card": "center",
    "polaroid": "center",
    "sticker_badge": "center",
    "highlighter": "top-left",
    "doodle_underline": "top-left",
    "doodle_circle": "center",
    "doodle_arrow": "top-left",
}

FONT_CANDIDATES = {
    "sans_bold": [
        "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ],
    "serif_bold": [
        "/usr/share/fonts/opentype/urw-base35/P052-Bold.otf",
        "/usr/share/fonts/opentype/urw-base35/C059-Bold.otf",
        "/usr/share/fonts/opentype/urw-base35/NimbusRoman-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
        "C:/Windows/Fonts/georgiab.ttf",
        "C:/Windows/Fonts/timesbd.ttf",
    ],
    "mono_bold": [
        "/usr/share/fonts/opentype/urw-base35/NimbusMonoPS-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
        "C:/Windows/Fonts/consolab.ttf",
    ],
}

# Standard CSS color keywords (CSS Color Level 4), accepted anywhere a
# storyboard color is expected, in addition to theme keys and #hex strings.
CSS_COLORS = {
    "aliceblue": "#F0F8FF", "antiquewhite": "#FAEBD7", "aqua": "#00FFFF",
    "aquamarine": "#7FFFD4", "azure": "#F0FFFF", "beige": "#F5F5DC",
    "bisque": "#FFE4C4", "black": "#000000", "blanchedalmond": "#FFEBCD",
    "blue": "#0000FF", "blueviolet": "#8A2BE2", "brown": "#A52A2A",
    "burlywood": "#DEB887", "cadetblue": "#5F9EA0", "chartreuse": "#7FFF00",
    "chocolate": "#D2691E", "coral": "#FF7F50", "cornflowerblue": "#6495ED",
    "cornsilk": "#FFF8DC", "crimson": "#DC143C", "cyan": "#00FFFF",
    "darkblue": "#00008B", "darkcyan": "#008B8B", "darkgoldenrod": "#B8860B",
    "darkgray": "#A9A9A9", "darkgreen": "#006400", "darkgrey": "#A9A9A9",
    "darkkhaki": "#BDB76B", "darkmagenta": "#8B008B", "darkolivegreen": "#556B2F",
    "darkorange": "#FF8C00", "darkorchid": "#9932CC", "darkred": "#8B0000",
    "darksalmon": "#E9967A", "darkseagreen": "#8FBC8F", "darkslateblue": "#483D8B",
    "darkslategray": "#2F4F4F", "darkslategrey": "#2F4F4F", "darkturquoise": "#00CED1",
    "darkviolet": "#9400D3", "deeppink": "#FF1493", "deepskyblue": "#00BFFF",
    "dimgray": "#696969", "dimgrey": "#696969", "dodgerblue": "#1E90FF",
    "firebrick": "#B22222", "floralwhite": "#FFFAF0", "forestgreen": "#228B22",
    "fuchsia": "#FF00FF", "gainsboro": "#DCDCDC", "ghostwhite": "#F8F8FF",
    "gold": "#FFD700", "goldenrod": "#DAA520", "gray": "#808080",
    "green": "#008000", "greenyellow": "#ADFF2F", "grey": "#808080",
    "honeydew": "#F0FFF0", "hotpink": "#FF69B4", "indianred": "#CD5C5C",
    "indigo": "#4B0082", "ivory": "#FFFFF0", "khaki": "#F0E68C",
    "lavender": "#E6E6FA", "lavenderblush": "#FFF0F5", "lawngreen": "#7CFC00",
    "lemonchiffon": "#FFFACD", "lightblue": "#ADD8E6", "lightcoral": "#F08080",
    "lightcyan": "#E0FFFF", "lightgoldenrodyellow": "#FAFAD2", "lightgray": "#D3D3D3",
    "lightgreen": "#90EE90", "lightgrey": "#D3D3D3", "lightpink": "#FFB6C1",
    "lightsalmon": "#FFA07A", "lightseagreen": "#20B2AA", "lightskyblue": "#87CEFA",
    "lightslategray": "#778899", "lightslategrey": "#778899", "lightsteelblue": "#B0C4DE",
    "lightyellow": "#FFFFE0", "lime": "#00FF00", "limegreen": "#32CD32",
    "linen": "#FAF0E6", "magenta": "#FF00FF", "maroon": "#800000",
    "mediumaquamarine": "#66CDAA", "mediumblue": "#0000CD", "mediumorchid": "#BA55D3",
    "mediumpurple": "#9370DB", "mediumseagreen": "#3CB371", "mediumslateblue": "#7B68EE",
    "mediumspringgreen": "#00FA9A", "mediumturquoise": "#48D1CC", "mediumvioletred": "#C71585",
    "midnightblue": "#191970", "mintcream": "#F5FFFA", "mistyrose": "#FFE4E1",
    "moccasin": "#FFE4B5", "navajowhite": "#FFDEAD", "navy": "#000080",
    "oldlace": "#FDF5E6", "olive": "#808000", "olivedrab": "#6B8E23",
    "orange": "#FFA500", "orangered": "#FF4500", "orchid": "#DA70D6",
    "palegoldenrod": "#EEE8AA", "palegreen": "#98FB98", "paleturquoise": "#AFEEEE",
    "palevioletred": "#DB7093", "papayawhip": "#FFEFD5", "peachpuff": "#FFDAB9",
    "peru": "#CD853F", "pink": "#FFC0CB", "plum": "#DDA0DD",
    "powderblue": "#B0E0E6", "purple": "#800080", "rebeccapurple": "#663399",
    "red": "#FF0000", "rosybrown": "#BC8F8F", "royalblue": "#4169E1",
    "saddlebrown": "#8B4513", "salmon": "#FA8072", "sandybrown": "#F4A460",
    "seagreen": "#2E8B57", "seashell": "#FFF5EE", "sienna": "#A0522D",
    "silver": "#C0C0C0", "skyblue": "#87CEEB", "slateblue": "#6A5ACD",
    "slategray": "#708090", "slategrey": "#708090", "snow": "#FFFAFA",
    "springgreen": "#00FF7F", "steelblue": "#4682B4", "tan": "#D2B48C",
    "teal": "#008080", "thistle": "#D8BFD8", "tomato": "#FF6347",
    "turquoise": "#40E0D0", "violet": "#EE82EE", "wheat": "#F5DEB3",
    "white": "#FFFFFF", "whitesmoke": "#F5F5F5", "yellow": "#FFFF00",
    "yellowgreen": "#9ACD32",
}

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}
_RESOLVED_FONT_PATHS: dict[str, str | None] = {}


def load_themes(path: Path = THEMES_PATH) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["themes"]


def resolve_color_hex(color_spec: Any, theme: dict[str, Any]) -> str | None:
    """Resolve a theme key, CSS color keyword, or #hex string to a hex string.

    Returns None when the spec cannot be resolved to a valid hex color.
    """
    if not isinstance(color_spec, str) or not color_spec.strip():
        return None
    resolved = theme.get(color_spec, color_spec)
    if not isinstance(resolved, str):
        return None
    s = resolved.strip()
    if not s.startswith("#") and s.lower() in CSS_COLORS:
        s = CSS_COLORS[s.lower()]
    s = s.lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) not in (6, 8):
        return None
    try:
        int(s, 16)
    except ValueError:
        return None
    return s


def is_valid_color_spec(color_spec: Any, theme: dict[str, Any]) -> bool:
    """True when a storyboard color value resolves to a real color."""
    return resolve_color_hex(color_spec, theme) is not None


def hex_to_rgba(color_spec: str, theme: dict[str, Any], alpha: int = 255) -> tuple[int, int, int, int]:
    """Resolve a theme key, CSS color keyword (e.g. 'tomato'), or #RRGGBB hex string.

    Unresolvable specs fall back to the default ink color instead of raising.
    """
    s = resolve_color_hex(color_spec, theme)
    if s is None:
        return (26, 24, 23, alpha)
    if len(s) == 6:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), alpha)
    return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), int(s[6:8], 16))


def get_font(style: str = "sans_bold", size: int = 42, custom_path: str | None = None):
    size = max(10, int(round(size)))
    key = (custom_path or style, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    font_file = custom_path if (custom_path and Path(custom_path).exists()) else None
    if font_file is None:
        if style not in _RESOLVED_FONT_PATHS:
            found = None
            for cand in FONT_CANDIDATES.get(style, []) + FONT_CANDIDATES["sans_bold"]:
                if Path(cand).exists():
                    found = cand
                    break
            _RESOLVED_FONT_PATHS[style] = found
        font_file = _RESOLVED_FONT_PATHS[style]

    if font_file:
        try:
            fnt = ImageFont.truetype(font_file, size=size)
            _FONT_CACHE[key] = fnt
            return fnt
        except OSError:
            pass

    try:
        fnt = ImageFont.load_default(size=size)
    except TypeError:
        fnt = ImageFont.load_default()
    _FONT_CACHE[key] = fnt
    return fnt


def ease_out_back(t: float) -> float:
    t = max(0.0, min(1.0, t))
    c1 = 1.45
    c3 = c1 + 1.0
    return 1.0 + c3 * ((t - 1.0) ** 3) + c1 * ((t - 1.0) ** 2)


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - ((1.0 - t) ** 3)


def ease_in_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t ** 3


def resolve_anchor_center(
    x_px: float,
    y_px: float,
    box_w_px: float,
    box_h_px: float,
    anchor: str,
) -> tuple[float, float]:
    """Convert (x, y) in pixels to geometric center (cx, cy) according to anchor."""
    if anchor == "top-left":
        return (x_px + box_w_px / 2.0, y_px + box_h_px / 2.0)
    return (x_px, y_px)


def _num_field(el: dict[str, Any], field: str, default: float) -> float:
    """Numeric element field with fallback to its schema default.

    Rendering must never crash on a mistyped value (e.g. when validation
    was skipped with --skip-validate); the validator reports the schema
    error, the engine falls back so a render can still be produced.
    """
    try:
        return float(el.get(field, default))
    except (TypeError, ValueError):
        return default


def _photo_aspect(el: dict[str, Any]) -> float:
    """Photo height/width ratio for a polaroid; non-positive or non-numeric
    values fall back to the default instead of producing a negative box."""
    try:
        aspect = float(el.get("photo_aspect", 0.85))
    except (TypeError, ValueError):
        return 0.85
    return aspect if aspect > 0 else 0.85


def compute_polaroid_box(el: dict[str, Any], width: int, height: int) -> tuple[float, float, float, float]:
    """Return normalized (x1, y1, x2, y2) bounding box of a polaroid element."""
    pw = float(el.get("w", 0.54)) * width
    border = max(10.0, pw * 0.055)
    chin = max(28.0, pw * 0.20)
    img_w = max(10.0, pw - border * 2)
    img_h = img_w * _photo_aspect(el)
    ph = border + img_h + chin
    anchor = el.get("anchor", DEFAULT_ANCHOR["polaroid"])
    cx, cy = resolve_anchor_center(float(el.get("x", 0.45)) * width, float(el.get("y", 0.46)) * height, pw, ph, anchor)
    return (
        (cx - pw / 2.0) / width,
        (cy - ph / 2.0) / height,
        (cx + pw / 2.0) / width,
        (cy + ph / 2.0) / height,
    )


def measure_headline_strip_metrics(el: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Measure exact pixel & normalized geometry of a headline_strip before/during rendering."""
    lines = [str(ln) for ln in el.get("lines", [])]
    if not lines:
        return {
            "x1": 0.0, "y1": 0.0, "x2": 0.0, "y2": 0.0,
            "raw_width_ratio": 0.0, "max_width_ratio": 0.78,
            "font_size_px": 0, "base_font_size_px": 0, "auto_scaled": False,
        }

    base_font_size = max(12, int(round(_num_field(el, "font_size", 0.048) * height)))
    font_style = el.get("font_style", "sans_bold")
    font_path = el.get("font_path")
    auto_fit = bool(el.get("auto_fit", True))
    max_w_ratio = _num_field(el, "max_width", 0.78 if height > width else 0.86)
    max_strip_w = width * max_w_ratio

    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))

    def measure_for_size(fsize: int):
        fnt = get_font(font_style, fsize, font_path)
        pad_x = max(14, int(round(fsize * 0.48)))
        pad_y = max(8, int(round(fsize * 0.26)))
        line_gap = max(6, int(round(fsize * 0.24)))
        dims = []
        max_sw = 0.0
        total_h = 0.0
        for idx, ln in enumerate(lines):
            bb = dummy.textbbox((0, 0), ln, font=fnt)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            sw = tw + pad_x * 2
            sh = th + pad_y * 2
            max_sw = max(max_sw, sw)
            total_h += sh + (line_gap if idx > 0 else 0)
            dims.append((tw, th, bb[0], bb[1], sw, sh))
        return fnt, pad_x, pad_y, line_gap, dims, max_sw, total_h

    fnt, pad_x, pad_y, line_gap, dims, raw_max_sw, total_h = measure_for_size(base_font_size)
    eff_font_size = base_font_size
    auto_scaled = False
    if auto_fit and raw_max_sw > max_strip_w and raw_max_sw > 0:
        ratio = max_strip_w / raw_max_sw
        eff_font_size = max(12, int(math.floor(base_font_size * ratio)))
        fnt, pad_x, pad_y, line_gap, dims, eff_max_sw, total_h = measure_for_size(eff_font_size)
        auto_scaled = True
    else:
        eff_max_sw = raw_max_sw

    anchor = el.get("anchor", DEFAULT_ANCHOR["headline_strip"])
    cx, cy = resolve_anchor_center(float(el.get("x", 0.44)) * width, float(el.get("y", 0.25)) * height, eff_max_sw, total_h, anchor)
    return {
        "cx": cx,
        "cy": cy,
        "x1": (cx - eff_max_sw / 2.0) / width,
        "y1": (cy - total_h / 2.0) / height,
        "x2": (cx + eff_max_sw / 2.0) / width,
        "y2": (cy + total_h / 2.0) / height,
        "raw_width_ratio": raw_max_sw / width,
        "max_width_ratio": max_w_ratio,
        "font": fnt,
        "font_size_px": eff_font_size,
        "base_font_size_px": base_font_size,
        "auto_scaled": auto_scaled,
        "pad_x": pad_x,
        "pad_y": pad_y,
        "line_gap": line_gap,
        "dims": dims,
        "total_h": total_h,
    }


def make_torn_rect_polygon(
    x: float,
    y: float,
    w: float,
    h: float,
    seed: int,
    step: float = 14.0,
    roughness: float = 3.2,
) -> list[tuple[float, float]]:
    """Generate a deterministic deckled/torn-edge paper polygon around (x, y, w, h)."""
    rng = random.Random(seed)
    pts: list[tuple[float, float]] = []

    def add_edge(x0: float, y0: float, x1: float, y1: float, nx: float, ny: float):
        dist = math.hypot(x1 - x0, y1 - y0)
        segs = max(4, int(round(dist / max(4.0, step))))
        for i in range(segs):
            u = i / segs
            px = x0 + (x1 - x0) * u
            py = y0 + (y1 - y0) * u
            if i > 0:
                jitter = rng.uniform(-roughness, roughness)
                if rng.random() < 0.14:
                    jitter *= 1.65
                px += nx * jitter
                py += ny * jitter
            pts.append((px, py))

    add_edge(x, y, x + w, y, 0.0, -1.0)
    add_edge(x + w, y, x + w, y + h, 1.0, 0.0)
    add_edge(x + w, y + h, x, y + h, 0.0, 1.0)
    add_edge(x, y + h, x, y, -1.0, 0.0)
    return pts


def make_scalloped_polygon(
    cx: float,
    cy: float,
    radius: float,
    lobes: int = 18,
    seed: int = 1,
) -> list[tuple[float, float]]:
    """Generate a tactile scalloped risograph sticker seal polygon."""
    rng = random.Random(seed)
    pts = []
    steps = lobes * 4
    for i in range(steps):
        ang = (2.0 * math.pi * i) / steps
        wave = 0.075 * math.sin(lobes * ang)
        r = radius * (1.0 + wave) + rng.uniform(-radius * 0.012, radius * 0.012)
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def create_paper_tile(
    base_rgba: tuple[int, int, int, int],
    grain_strength: int,
    dot_rgba: tuple[int, int, int, int] | None,
    seed: int,
    tile_size: int = 256,
) -> Image.Image:
    """Fast procedural tactile paper texture tile with fiber flecks and subtle print dots."""
    rng = random.Random(seed)
    r0, g0, b0, _ = base_rgba
    tile = Image.new("RGB", (tile_size, tile_size), (r0, g0, b0))
    draw = ImageDraw.Draw(tile)

    if dot_rgba is not None:
        spacing = 24
        dr, dg, db, _ = dot_rgba
        for yy in range(spacing // 2, tile_size, spacing):
            for xx in range(spacing // 2, tile_size, spacing):
                jx = rng.randint(-1, 1)
                jy = rng.randint(-1, 1)
                draw.ellipse([xx + jx - 1, yy + jy - 1, xx + jx + 1, yy + jy + 1], fill=(dr, dg, db))

    n_specks = int((tile_size * tile_size) * 0.045)
    for _ in range(n_specks):
        xx = rng.randrange(tile_size)
        yy = rng.randrange(tile_size)
        delta = rng.randint(-grain_strength, grain_strength)
        c = (
            max(0, min(255, r0 + delta)),
            max(0, min(255, g0 + delta)),
            max(0, min(255, b0 + delta)),
        )
        draw.point((xx, yy), fill=c)

    for _ in range(42):
        xx = rng.randrange(tile_size)
        yy = rng.randrange(tile_size)
        ang = rng.uniform(0, math.pi * 2)
        flen = rng.uniform(4, 14)
        delta = rng.choice([-grain_strength, grain_strength])
        c = (
            max(0, min(255, r0 + delta)),
            max(0, min(255, g0 + delta)),
            max(0, min(255, b0 + delta)),
        )
        draw.line([(xx, yy), (xx + math.cos(ang) * flen, yy + math.sin(ang) * flen)], fill=c, width=1)

    return tile


def build_tiled_background(
    width: int,
    height: int,
    base_rgba: tuple[int, int, int, int],
    grain_strength: int,
    dot_rgba: tuple[int, int, int, int] | None,
    seed: int,
) -> Image.Image:
    tile = create_paper_tile(base_rgba, grain_strength, dot_rgba, seed=seed, tile_size=256)
    canvas = Image.new("RGBA", (width, height), base_rgba)
    for y in range(0, height, 256):
        for x in range(0, width, 256):
            canvas.paste(tile, (x, y))
    vw, vh = max(32, width // 4), max(32, height // 4)
    vignette = Image.new("L", (vw, vh), 0)
    vd = ImageDraw.Draw(vignette)
    pad = max(3, int(min(vw, vh) * 0.04))
    vd.rectangle([pad, pad, vw - pad, vh - pad], fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(radius=max(4, int(min(vw, vh) * 0.08))))
    vignette = vignette.resize((width, height), Image.Resampling.BILINEAR)
    dark = Image.new("RGBA", (width, height), (18, 14, 10, 38))
    canvas.paste(dark, (0, 0), ImageChops.invert(vignette))
    return canvas


def wrap_text_to_width(draw: ImageDraw.ImageDraw, text: str, font, max_w: float) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            test = f"{cur} {w}"
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_w:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def measure_torn_card_text_layout(el: dict[str, Any], width: int, height: int) -> dict[str, Any]:
    """Measure torn_card text fit and compute auto-fit font size when needed."""
    scale = min(width, height) / 1080.0
    cw = int(round(float(el.get("w", 0.72)) * width))
    ch = int(round(float(el.get("h", 0.22)) * height))
    pad_in = max(16, int(round(30 * scale)))
    dummy = ImageDraw.Draw(Image.new("RGBA", (16, 16)))

    used_h = pad_in
    kicker_font = None
    kicker_gap = 0
    if el.get("kicker"):
        kf_size = int(round(float(el.get("kicker_size", 0.018)) * height))
        kicker_font = get_font("mono_bold", kf_size, el.get("font_path"))
        kbb = dummy.textbbox((0, 0), str(el["kicker"]).upper(), font=kicker_font)
        kicker_gap = (kbb[3] - kbb[1]) + max(8, int(round(14 * scale)))
        used_h += kicker_gap

    avail_body_h = max(16.0, ch - used_h - pad_in * 0.75)
    body_text = str(el.get("text", ""))
    base_size = max(12, int(round(float(el.get("font_size", 0.025)) * height)))
    font_style = el.get("font_style", "serif_bold")
    font_path = el.get("font_path")
    auto_fit = bool(el.get("auto_fit", True))

    def layout_at(fsize: int):
        bf = get_font(font_style, fsize, font_path)
        wrapped = wrap_text_to_width(dummy, body_text, bf, max(40.0, cw - pad_in * 2)) if body_text else []
        line_h = int(round(fsize * 1.32))
        needed_h = len(wrapped) * line_h
        return bf, wrapped, line_h, needed_h

    bf, wrapped, line_h, raw_needed_h = layout_at(base_size)
    overflows_base = raw_needed_h > avail_body_h
    eff_size = base_size
    still_overflows = overflows_base

    if overflows_base and auto_fit and body_text:
        min_size = max(12, int(round(base_size * 0.55)))
        for cand in range(base_size - 2, min_size - 1, -2):
            bf, wrapped, line_h, needed_h = layout_at(cand)
            eff_size = cand
            if needed_h <= avail_body_h:
                still_overflows = False
                break

    return {
        "cw": cw,
        "ch": ch,
        "pad_in": pad_in,
        "kicker_font": kicker_font,
        "kicker_gap": kicker_gap,
        "body_font": bf,
        "wrapped_lines": wrapped,
        "line_h": line_h,
        "overflows_base": overflows_base,
        "still_overflows": still_overflows,
        "base_size_px": base_size,
        "eff_size_px": eff_size,
    }


def draw_washi_tape(
    layer: Image.Image,
    cx: float,
    cy: float,
    tape_w: float,
    tape_h: float,
    angle: float,
    tape_rgba: tuple[int, int, int, int],
    seed: int,
):
    """Draw a semi-translucent masking/washi tape strip with serrated torn ends."""
    pad = int(max(tape_w, tape_h) * 0.5 + 16)
    bw = int(tape_w + pad * 2)
    bh = int(tape_h + pad * 2)
    strip = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    d = ImageDraw.Draw(strip)
    ox, oy = pad, pad
    poly = make_torn_rect_polygon(ox, oy, tape_w, tape_h, seed=seed, step=max(5.0, tape_h * 0.28), roughness=max(1.8, tape_h * 0.09))
    r, g, b, _ = tape_rgba
    d.polygon(poly, fill=(r, g, b, 178))
    d.line([(ox + 6, oy + tape_h * 0.35), (ox + tape_w - 6, oy + tape_h * 0.35)], fill=(255, 255, 255, 42), width=1)
    d.polygon(poly, outline=(min(255, r + 15), min(255, g + 15), min(255, b + 15), 95))

    rotated = strip.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    px = int(round(cx - rotated.width / 2))
    py = int(round(cy - rotated.height / 2))
    layer.alpha_composite(rotated, (px, py))


def build_shadow_image(patch: Image.Image, shadow_alpha: int, shadow_blur: int) -> tuple[Image.Image, int]:
    """Compute soft drop shadow at half resolution for ~4x speedup with identical softness."""
    pad = shadow_blur * 2 + 4
    full_w = patch.width + pad * 2
    full_h = patch.height + pad * 2
    alpha_ch = patch.split()[3]

    if full_w >= 120 and full_h >= 120 and shadow_blur >= 4:
        hw, hh = max(16, full_w // 2), max(16, full_h // 2)
        hpad = max(2, pad // 2)
        small_a = alpha_ch.resize((max(4, patch.width // 2), max(4, patch.height // 2)), Image.Resampling.BILINEAR)
        sh_small = Image.new("L", (hw, hh), 0)
        sh_small.paste(small_a, (hpad, hpad))
        sh_small = sh_small.filter(ImageFilter.GaussianBlur(radius=max(1.5, shadow_blur / 2.0)))
        sh_mask = sh_small.resize((full_w, full_h), Image.Resampling.BILINEAR)
    else:
        sh_mask = Image.new("L", (full_w, full_h), 0)
        sh_mask.paste(alpha_ch, (pad, pad))
        sh_mask = sh_mask.filter(ImageFilter.GaussianBlur(radius=shadow_blur))

    scale_f = shadow_alpha / 255.0
    sh_mask = sh_mask.point(lambda a: int(a * scale_f))
    shadow_img = Image.new("RGBA", (full_w, full_h), (16, 12, 10, 0))
    shadow_img.putalpha(sh_mask)
    return shadow_img, pad


def prepare_paper_cutout(
    patch: Image.Image,
    angle: float,
    scale: float,
    shadow_alpha: int,
    shadow_blur: int,
) -> tuple[Image.Image, Image.Image | None, int]:
    if abs(scale - 1.0) > 0.005:
        nw = max(2, int(round(patch.width * scale)))
        nh = max(2, int(round(patch.height * scale)))
        patch = patch.resize((nw, nh), Image.Resampling.BICUBIC)

    if abs(angle) > 0.05:
        patch = patch.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)

    shadow_img = None
    pad = 0
    if shadow_alpha > 0 and shadow_blur > 0:
        shadow_img, pad = build_shadow_image(patch, shadow_alpha, shadow_blur)
    return patch, shadow_img, pad


def composite_prepared_cutout(
    canvas: Image.Image,
    patch: Image.Image,
    shadow_img: Image.Image | None,
    shadow_pad: int,
    cx: float,
    cy: float,
    shadow_offset: tuple[int, int],
):
    px = int(round(cx - patch.width / 2))
    py = int(round(cy - patch.height / 2))
    if shadow_img is not None:
        canvas.alpha_composite(shadow_img, (px - shadow_pad + shadow_offset[0], py - shadow_pad + shadow_offset[1]))
    canvas.alpha_composite(patch, (px, py))


def composite_paper_cutout(
    canvas: Image.Image,
    patch: Image.Image,
    cx: float,
    cy: float,
    angle: float,
    scale: float,
    shadow_alpha: int,
    shadow_offset: tuple[int, int],
    shadow_blur: int,
):
    if scale <= 0.02:
        return
    prep_patch, shadow_img, pad = prepare_paper_cutout(patch, angle, scale, shadow_alpha, shadow_blur)
    composite_prepared_cutout(canvas, prep_patch, shadow_img, pad, cx, cy, shadow_offset)


def draw_fallback_risograph_art(w: int, h: int, theme: dict[str, Any], seed: int) -> Image.Image:
    rng = random.Random(seed)
    img = Image.new("RGBA", (w, h), hex_to_rgba("paper_alt", theme))
    d = ImageDraw.Draw(img)

    c1 = hex_to_rgba("accent_1", theme)
    c2 = hex_to_rgba("accent_2", theme)
    c3 = hex_to_rgba("accent_3", theme)
    ink = hex_to_rgba("ink_primary", theme)

    for y in range(0, int(h * 0.65), max(8, h // 26)):
        d.line([(0, y), (w, y)], fill=(c2[0], c2[1], c2[2], 70), width=max(2, h // 90))

    sr = int(min(w, h) * 0.24)
    scx, scy = int(w * 0.62), int(h * 0.34)
    d.ellipse([scx - sr, scy - sr, scx + sr, scy + sr], fill=c1)

    hill1 = [(0, h), (0, int(h * 0.64)), (int(w * 0.36), int(h * 0.44)), (int(w * 0.72), int(h * 0.68)), (w, int(h * 0.56)), (w, h)]
    d.polygon(hill1, fill=c3)
    hill2 = [(0, h), (0, int(h * 0.78)), (int(w * 0.28), int(h * 0.66)), (int(w * 0.62), int(h * 0.80)), (w, int(h * 0.70)), (w, h)]
    d.polygon(hill2, fill=ink)

    for _ in range(int(w * h * 0.006)):
        d.point((rng.randrange(w), rng.randrange(h)), fill=(255, 255, 255, 70))

    return img


class PapercutRenderer:
    """Deterministic, cached stop-motion paper collage renderer."""

    def __init__(self, storyboard: dict[str, Any], storyboard_dir: Path | None = None, proxy_scale: float = 1.0):
        self.sb = storyboard
        self.storyboard_dir = storyboard_dir or Path(".")
        self.proxy_scale = max(0.2, min(1.0, float(proxy_scale)))
        self.themes = load_themes()

        theme_name = storyboard.get("theme", "kraft-zine")
        if theme_name not in self.themes:
            raise ValueError(f"Unknown theme '{theme_name}'. Available: {list(self.themes.keys())}")
        self.theme = dict(self.themes[theme_name])
        if isinstance(storyboard.get("theme_overrides"), dict):
            self.theme.update(storyboard["theme_overrides"])

        raw_w = int(storyboard.get("width", 1080))
        raw_h = int(storyboard.get("height", 1920))
        self.width = max(128, int(round(raw_w * self.proxy_scale)) // 2 * 2)
        self.height = max(128, int(round(raw_h * self.proxy_scale)) // 2 * 2)
        self.scale = min(self.width, self.height) / 1080.0
        self.fps = max(1, int(storyboard.get("fps", 12)))
        self.boil_every = max(1, int(storyboard.get("boil_every", 2)))
        self.seed = int(storyboard.get("seed", 42))
        self.show_progress_tape = bool(storyboard.get("show_progress_tape", False))

        self.scenes = storyboard.get("scenes", [])
        self.scene_timings: list[tuple[float, float, dict[str, Any]]] = []
        cursor = 0.0
        for sc in self.scenes:
            dur = float(sc.get("duration", 3.0))
            self.scene_timings.append((cursor, cursor + dur, sc))
            cursor += dur
        self.total_duration = cursor
        self.total_frames = max(1, int(round(self.total_duration * self.fps)))

        self._bg_cache: dict[tuple[str, int], Image.Image] = {}
        self._img_cache: dict[str, Image.Image] = {}
        self._raw_patch_cache: dict[tuple[int, int, int, int], Image.Image] = {}
        self._settled_cache: dict[tuple[int, int, int, int], tuple[Image.Image, Image.Image | None, int]] = {}
        self._settled_scene_rgb_cache: dict[tuple[int, int, tuple[bool, ...]], Image.Image] = {}
        self._last_cached_scene: int = -1
        self._metric_cache: dict[tuple[int, int], dict[str, Any]] = {}

    def _get_background(self, bg_hex: str, boil_bucket: int) -> Image.Image:
        slot = boil_bucket % 3
        key = (bg_hex, slot)
        if key not in self._bg_cache:
            base_rgba = hex_to_rgba(bg_hex, self.theme)
            dot_rgba = hex_to_rgba("dot_grid_color", self.theme) if self.theme.get("dot_grid_color") else None
            self._bg_cache[key] = build_tiled_background(
                self.width,
                self.height,
                base_rgba=base_rgba,
                grain_strength=int(self.theme.get("grain_strength", 14)),
                dot_rgba=dot_rgba,
                seed=self.seed + slot * 997,
            )
        return self._bg_cache[key].copy()

    def _load_image_asset(self, rel_path: str) -> Image.Image | None:
        if rel_path in self._img_cache:
            return self._img_cache[rel_path]
        p = Path(rel_path)
        if not p.is_absolute():
            p = self.storyboard_dir / rel_path
        if p.exists():
            im = Image.open(p).convert("RGBA")
            self._img_cache[rel_path] = im
            return im
        return None

    def _compute_motion(self, el: dict[str, Any], local_t: float, scene_dur: float) -> tuple[float, float, float, float, float, bool]:
        start = float(el.get("start", 0.0))
        end = float(el["end"]) if el.get("end") is not None else scene_dur
        if local_t < start or local_t > end:
            return (0.0, 0.0, 0.0, 0.0, 0.0, False)

        dx, dy, sc, rot_d, draw_prog = 0.0, 0.0, 1.0, 0.0, 1.0
        in_motion = False

        enter_dur = max(0.05, float(el.get("enter_duration", 0.28)))
        enter = el.get("enter", "pop")
        if enter != "none" and local_t < start + enter_dur:
            in_motion = True
            p = min(1.0, (local_t - start) / enter_dur)
            if enter == "pop":
                sc = max(0.05, ease_out_back(p))
                rot_d = (1.0 - p) * -6.0
                draw_prog = p
            elif enter == "drop":
                dy = -(1.0 - ease_out_cubic(p)) * self.height * 0.12
                sc = 1.0 + (1.0 - p) * 0.16
                rot_d = (1.0 - p) * 5.0
                draw_prog = p
            elif enter == "slide_left":
                dx = (1.0 - ease_out_cubic(p)) * self.width * 0.45
                rot_d = (1.0 - p) * 3.0
                draw_prog = p
            elif enter == "slide_right":
                dx = -(1.0 - ease_out_cubic(p)) * self.width * 0.45
                rot_d = (1.0 - p) * -3.0
                draw_prog = p
            elif enter == "slide_up":
                dy = (1.0 - ease_out_cubic(p)) * self.height * 0.25
                rot_d = (1.0 - p) * -2.5
                draw_prog = p
            elif enter == "slide_down":
                dy = -(1.0 - ease_out_cubic(p)) * self.height * 0.25
                rot_d = (1.0 - p) * 2.5
                draw_prog = p
            elif enter == "draw":
                draw_prog = ease_out_cubic(p)

        exit_mode = el.get("exit", "none")
        exit_dur = max(0.05, float(el.get("exit_duration", 0.22)))
        if exit_mode != "none" and local_t > end - exit_dur:
            in_motion = True
            q = min(1.0, max(0.0, (local_t - (end - exit_dur)) / exit_dur))
            eq = ease_in_cubic(q)
            if exit_mode == "pop":
                sc *= max(0.0, 1.0 - eq)
                rot_d += eq * 8.0
            elif exit_mode == "drop":
                dy += eq * self.height * 0.25
                sc *= max(0.05, 1.0 - eq * 0.2)
                rot_d += eq * -6.0
            elif exit_mode == "slide_left":
                dx -= eq * self.width * 0.55
                rot_d += eq * -4.0
            elif exit_mode == "slide_right":
                dx += eq * self.width * 0.55
                rot_d += eq * 4.0
            elif exit_mode == "slide_up":
                dy -= eq * self.height * 0.35
            elif exit_mode == "slide_down":
                dy += eq * self.height * 0.35

        return (dx, dy, sc, rot_d, draw_prog, not in_motion)

    def _boil_jitter(self, el_idx: int, boil_slot: int, amp_px: float) -> tuple[float, float, float]:
        rng = random.Random(self.seed + el_idx * 131 + boil_slot * 7919)
        amp = amp_px * self.scale
        dx = rng.uniform(-amp, amp)
        dy = rng.uniform(-amp, amp)
        drot = rng.uniform(-0.7, 0.7)
        return dx, dy, drot

    def _composite_cached(
        self,
        canvas: Image.Image,
        cache_key: tuple[int, int, int, int],
        raw_builder,
        cx: float,
        cy: float,
        angle: float,
        scale: float,
        is_settled: bool,
        shadow_alpha: int,
        shadow_offset: tuple[int, int],
        shadow_blur: int,
    ):
        if is_settled:
            if cache_key not in self._settled_cache:
                if cache_key not in self._raw_patch_cache:
                    self._raw_patch_cache[cache_key] = raw_builder()
                self._settled_cache[cache_key] = prepare_paper_cutout(
                    self._raw_patch_cache[cache_key], angle, 1.0, shadow_alpha, shadow_blur
                )
            prep_patch, shadow_img, pad = self._settled_cache[cache_key]
            composite_prepared_cutout(canvas, prep_patch, shadow_img, pad, cx, cy, shadow_offset)
        else:
            if cache_key not in self._raw_patch_cache:
                self._raw_patch_cache[cache_key] = raw_builder()
            composite_paper_cutout(
                canvas, self._raw_patch_cache[cache_key], cx, cy,
                angle=angle, scale=scale,
                shadow_alpha=shadow_alpha, shadow_offset=shadow_offset, shadow_blur=shadow_blur,
            )

    def _draw_element(
        self,
        canvas: Image.Image,
        scene_idx: int,
        el: dict[str, Any],
        el_idx: int,
        local_t: float,
        scene_dur: float,
        boil_step: int,
    ):
        start = float(el.get("start", 0.0))
        end = float(el["end"]) if el.get("end") is not None else scene_dur
        if local_t < start or local_t > end:
            return

        etype = el.get("type", "")
        shadow_alpha = int(self.theme.get("shadow_alpha", 85))
        shadow_off = (max(3, int(round(10 * self.scale))), max(4, int(round(14 * self.scale))))
        shadow_blur = max(3, int(round(11 * self.scale)))
        base_angle = float(el.get("angle", 0.0))
        boil_px = float(el.get("boil_px", 2.4))
        boil_slot = boil_step % 3
        bjx, bjy, brot = self._boil_jitter(el_idx, boil_slot, boil_px)
        geom_seed = self.seed + scene_idx * 997 + el_idx * 313 + boil_slot * 17

        if etype == "headline_strip":
            lines = el.get("lines", [])
            if not lines:
                return
            mkey = (scene_idx, el_idx)
            if mkey not in self._metric_cache:
                self._metric_cache[mkey] = measure_headline_strip_metrics(el, self.width, self.height)
            metrics = self._metric_cache[mkey]

            cx_base = metrics["cx"]
            cy_base = metrics["cy"]
            # `or` (not a .get default) so an explicit empty list also falls
            # back instead of dividing by zero in the per-line cycle below.
            colors = el.get("colors") or ["paper_light", "accent_2", "accent_1"]
            text_colors = el.get("text_colors") or ["ink_primary"]
            stagger = float(el.get("stagger", 0.20))

            fnt = metrics["font"]
            pad_x = metrics["pad_x"]
            pad_y = metrics["pad_y"]
            line_gap = metrics["line_gap"]
            dims = metrics["dims"]
            cur_y = cy_base - metrics["total_h"] / 2.0

            for li, ln in enumerate(lines):
                sub_el = dict(el, start=start + li * stagger)
                tw, th, bx0, by0, sw, sh = dims[li]
                if local_t < sub_el["start"]:
                    cur_y += sh + line_gap
                    continue
                dx, dy, sc, rot_d, _, is_settled = self._compute_motion(sub_el, local_t, scene_dur)
                if sc <= 0.02:
                    cur_y += sh + line_gap
                    continue

                def make_strip_patch(li=li, ln=ln, bx0=bx0, by0=by0, sw=sw, sh=sh):
                    margin = max(10, int(round(14 * self.scale)))
                    patch = Image.new("RGBA", (int(sw) + margin * 2, int(sh) + margin * 2), (0, 0, 0, 0))
                    pd = ImageDraw.Draw(patch)
                    poly = make_torn_rect_polygon(
                        margin, margin, sw, sh,
                        seed=geom_seed + li * 41,
                        step=max(6.0, 14.0 * self.scale),
                        roughness=max(1.8, 3.6 * self.scale),
                    )
                    bg_c = hex_to_rgba(colors[li % len(colors)], self.theme)
                    txt_c = hex_to_rgba(text_colors[li % len(text_colors)], self.theme)
                    pd.polygon(poly, fill=bg_c)
                    pd.text((margin + pad_x - bx0, margin + pad_y - by0), str(ln), font=fnt, fill=txt_c)
                    if el.get("tape") and li == 0:
                        draw_washi_tape(
                            patch,
                            cx=margin + sw * 0.5,
                            cy=margin + 2,
                            tape_w=max(44, sw * 0.28),
                            tape_h=max(14, sh * 0.28),
                            angle=-3.5,
                            tape_rgba=hex_to_rgba("tape_color", self.theme),
                            seed=geom_seed + 77,
                        )
                    return patch

                alt_tilt = base_angle + (1.4 if li % 2 == 1 else -1.1) + brot + rot_d
                self._composite_cached(
                    canvas,
                    cache_key=(scene_idx, el_idx, li, boil_slot),
                    raw_builder=make_strip_patch,
                    cx=cx_base + dx + bjx + (6 * self.scale if li % 2 else -4 * self.scale),
                    cy=cur_y + sh / 2.0 + dy + bjy,
                    angle=alt_tilt,
                    scale=sc,
                    is_settled=is_settled,
                    shadow_alpha=shadow_alpha,
                    shadow_offset=shadow_off,
                    shadow_blur=shadow_blur,
                )
                cur_y += sh + line_gap
            return

        dx, dy, sc, rot_d, draw_prog, is_settled = self._compute_motion(el, local_t, scene_dur)
        if sc <= 0.02:
            return

        if etype == "torn_card":
            mkey = (scene_idx, el_idx)
            if mkey not in self._metric_cache:
                self._metric_cache[mkey] = measure_torn_card_text_layout(el, self.width, self.height)
            layout = self._metric_cache[mkey]
            cw, ch, pad_in = layout["cw"], layout["ch"], layout["pad_in"]
            anchor = el.get("anchor", DEFAULT_ANCHOR["torn_card"])
            cx, cy = resolve_anchor_center(float(el.get("x", 0.44)) * self.width, float(el.get("y", 0.52)) * self.height, cw, ch, anchor)

            def make_card_patch():
                margin = max(16, int(round(28 * self.scale)))
                patch = Image.new("RGBA", (cw + margin * 2, ch + margin * 2), (0, 0, 0, 0))
                pd = ImageDraw.Draw(patch)
                poly = make_torn_rect_polygon(
                    margin, margin, cw, ch,
                    seed=geom_seed,
                    step=max(7.0, 15.0 * self.scale),
                    roughness=max(2.0, 4.0 * self.scale),
                )
                pd.polygon(poly, fill=hex_to_rgba(el.get("bg", "paper_light"), self.theme))
                if el.get("ruled", True):
                    line_sp = max(16, int(round(36 * self.scale)))
                    for ry in range(margin + line_sp, margin + ch - 10, line_sp):
                        pd.line([(margin + 14, ry), (margin + cw - 14, ry)], fill=(120, 135, 165, 34), width=1)
                text_y = margin + pad_in
                if el.get("kicker") and layout["kicker_font"] is not None:
                    kc = hex_to_rgba(el.get("kicker_color", "accent_1"), self.theme)
                    pd.text((margin + pad_in, text_y), str(el["kicker"]).upper(), font=layout["kicker_font"], fill=kc)
                    text_y += layout["kicker_gap"]
                if layout["wrapped_lines"]:
                    tc = hex_to_rgba(el.get("text_color", "ink_primary"), self.theme)
                    for ln in layout["wrapped_lines"]:
                        if text_y + layout["line_h"] > margin + ch - pad_in * 0.45:
                            break
                        pd.text((margin + pad_in, text_y), ln, font=layout["body_font"], fill=tc)
                        text_y += layout["line_h"]
                tape_mode = el.get("tape", "top")
                tape_rgba = hex_to_rgba("tape_color", self.theme)
                tw = max(48, int(round(cw * 0.24)))
                th = max(16, int(round(34 * self.scale)))
                if tape_mode in (True, "top"):
                    draw_washi_tape(patch, margin + cw * 0.5, margin + 4, tw, th, -3.0, tape_rgba, geom_seed + 5)
                elif tape_mode == "corners":
                    draw_washi_tape(patch, margin + cw * 0.08, margin + 8, tw * 0.72, th, 38.0, tape_rgba, geom_seed + 5)
                    draw_washi_tape(patch, margin + cw * 0.92, margin + 8, tw * 0.72, th, -36.0, tape_rgba, geom_seed + 9)
                elif tape_mode == "sides":
                    draw_washi_tape(patch, margin + 2, margin + ch * 0.5, tw * 0.65, th, 88.0, tape_rgba, geom_seed + 5)
                    draw_washi_tape(patch, margin + cw - 2, margin + ch * 0.5, tw * 0.65, th, -88.0, tape_rgba, geom_seed + 9)
                return patch

            self._composite_cached(
                canvas,
                cache_key=(scene_idx, el_idx, 0, boil_slot),
                raw_builder=make_card_patch,
                cx=cx + dx + bjx,
                cy=cy + dy + bjy,
                angle=base_angle + brot + rot_d,
                scale=sc,
                is_settled=is_settled,
                shadow_alpha=shadow_alpha,
                shadow_offset=shadow_off,
                shadow_blur=shadow_blur,
            )
            return

        if etype == "polaroid":
            pw = int(round(float(el.get("w", 0.54)) * self.width))
            border = max(10, int(round(pw * 0.055)))
            chin = max(28, int(round(pw * 0.20)))
            img_w = max(10, pw - border * 2)
            img_h = max(10, int(round(img_w * _photo_aspect(el))))
            ph = border + img_h + chin
            anchor = el.get("anchor", DEFAULT_ANCHOR["polaroid"])
            cx, cy = resolve_anchor_center(float(el.get("x", 0.45)) * self.width, float(el.get("y", 0.46)) * self.height, pw, ph, anchor)

            def make_polaroid_patch():
                margin = max(18, int(round(32 * self.scale)))
                patch = Image.new("RGBA", (pw + margin * 2, ph + margin * 2), (0, 0, 0, 0))
                pd = ImageDraw.Draw(patch)
                frame_poly = make_torn_rect_polygon(
                    margin, margin, pw, ph,
                    seed=geom_seed,
                    step=max(10.0, 22.0 * self.scale),
                    roughness=max(1.0, 1.8 * self.scale),
                )
                pd.polygon(frame_poly, fill=hex_to_rgba("paper_light", self.theme))
                photo = self._load_image_asset(el["image"]) if el.get("image") else None
                if photo is not None:
                    src_ratio = photo.width / max(1, photo.height)
                    dst_ratio = img_w / max(1, img_h)
                    if src_ratio > dst_ratio:
                        nh = photo.height
                        nw = int(round(nh * dst_ratio))
                    else:
                        nw = photo.width
                        nh = int(round(nw / dst_ratio))
                    x0 = (photo.width - nw) // 2
                    y0 = (photo.height - nh) // 2
                    cropped = photo.crop((x0, y0, x0 + nw, y0 + nh)).resize((img_w, img_h), Image.Resampling.LANCZOS)
                    patch.paste(cropped, (margin + border, margin + border))
                else:
                    art = draw_fallback_risograph_art(img_w, img_h, self.theme, seed=self.seed + scene_idx * 97 + el_idx * 53)
                    patch.paste(art, (margin + border, margin + border))

                pd.rectangle([margin + border, margin + border, margin + border + img_w, margin + border + img_h],
                             outline=(30, 26, 22, 60), width=max(1, int(round(2 * self.scale))))
                if el.get("caption"):
                    cf = get_font("mono_bold", max(12, int(round(chin * 0.34))), el.get("font_path"))
                    cap = str(el["caption"])
                    bb = pd.textbbox((0, 0), cap, font=cf)
                    tw, th = bb[2] - bb[0], bb[3] - bb[1]
                    tx = margin + (pw - tw) / 2.0
                    ty = margin + border + img_h + (chin - th) / 2.0 - bb[1]
                    pd.text((tx, ty), cap, font=cf, fill=hex_to_rgba("ink_secondary", self.theme))
                if el.get("tape", True):
                    draw_washi_tape(
                        patch, margin + pw * 0.5, margin + 4,
                        tape_w=max(46, pw * 0.32), tape_h=max(16, int(round(36 * self.scale))),
                        angle=-4.0, tape_rgba=hex_to_rgba("tape_color", self.theme), seed=geom_seed + 19,
                    )
                return patch

            self._composite_cached(
                canvas,
                cache_key=(scene_idx, el_idx, 0, boil_slot),
                raw_builder=make_polaroid_patch,
                cx=cx + dx + bjx,
                cy=cy + dy + bjy,
                angle=base_angle + brot + rot_d,
                scale=sc,
                is_settled=is_settled,
                shadow_alpha=shadow_alpha,
                shadow_offset=shadow_off,
                shadow_blur=shadow_blur,
            )
            return

        if etype == "sticker_badge":
            rad = max(20, int(round(float(el.get("radius", 0.095)) * min(self.width, self.height))))
            anchor = el.get("anchor", DEFAULT_ANCHOR["sticker_badge"])
            cx, cy = resolve_anchor_center(float(el.get("x", 0.70)) * self.width, float(el.get("y", 0.22)) * self.height, rad * 2, rad * 2, anchor)

            def make_badge_patch():
                sz = rad * 2 + max(20, int(round(24 * self.scale)))
                patch = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
                pd = ImageDraw.Draw(patch)
                poly = make_scalloped_polygon(sz / 2.0, sz / 2.0, rad, lobes=int(el.get("lobes", 18)), seed=geom_seed)
                bg_c = hex_to_rgba(el.get("bg", "accent_1"), self.theme)
                txt_c = hex_to_rgba(el.get("text_color", "#FFFFFF"), self.theme)
                pd.polygon(poly, fill=bg_c)
                ir = rad * 0.80
                pd.ellipse([sz / 2 - ir, sz / 2 - ir, sz / 2 + ir, sz / 2 + ir],
                           outline=(txt_c[0], txt_c[1], txt_c[2], 170), width=max(1, int(round(2.5 * self.scale))))
                label = str(el.get("text", "NEW"))
                lines = label.split("\n")
                fsize = max(11, int(round(rad * (0.34 if len(lines) > 1 else 0.44))))
                fnt = get_font("sans_bold", fsize, el.get("font_path"))
                line_h = int(round(fsize * 1.15))
                total_h = line_h * len(lines)
                ty = (sz - total_h) / 2.0
                for ln in lines:
                    bb = pd.textbbox((0, 0), ln, font=fnt)
                    tw = bb[2] - bb[0]
                    pd.text(((sz - tw) / 2.0 - bb[0], ty - bb[1] * 0.5), ln, font=fnt, fill=txt_c)
                    ty += line_h
                return patch

            self._composite_cached(
                canvas,
                cache_key=(scene_idx, el_idx, 0, boil_slot),
                raw_builder=make_badge_patch,
                cx=cx + dx + bjx,
                cy=cy + dy + bjy,
                angle=base_angle + brot + rot_d,
                scale=sc,
                is_settled=is_settled,
                shadow_alpha=shadow_alpha,
                shadow_offset=(shadow_off[0] // 2, shadow_off[1] // 2),
                shadow_blur=max(2, shadow_blur // 2),
            )
            return

        if etype == "highlighter":
            full_w = max(10.0, float(el.get("w", 0.58)) * self.width)
            hh = max(8.0, float(el.get("h", 0.038)) * self.height)
            anchor = el.get("anchor", DEFAULT_ANCHOR["highlighter"])
            cx, cy = resolve_anchor_center(float(el.get("x", 0.14)) * self.width, float(el.get("y", 0.48)) * self.height, full_w, hh, anchor)
            drawn_w = max(2.0, full_w * max(0.01, draw_prog))
            margin = max(8, int(round(12 * self.scale)))

            def make_hl_patch(w_draw=drawn_w):
                patch = Image.new("RGBA", (int(round(full_w)) + margin * 2, int(round(hh)) + margin * 2), (0, 0, 0, 0))
                pd = ImageDraw.Draw(patch)
                col = hex_to_rgba(el.get("color", "accent_2"), self.theme, alpha=int(el.get("alpha", 135)))
                poly = make_torn_rect_polygon(
                    margin, margin, w_draw, hh,
                    seed=geom_seed,
                    step=max(8.0, 18.0 * self.scale),
                    roughness=max(1.5, 3.0 * self.scale),
                )
                pd.polygon(poly, fill=col)
                return patch

            if is_settled:
                self._composite_cached(
                    canvas,
                    cache_key=(scene_idx, el_idx, 0, boil_slot),
                    raw_builder=lambda: make_hl_patch(full_w),
                    cx=cx + dx + bjx,
                    cy=cy + dy + bjy,
                    angle=base_angle + brot * 0.6 + rot_d,
                    scale=1.0,
                    is_settled=True,
                    shadow_alpha=0,
                    shadow_offset=(0, 0),
                    shadow_blur=0,
                )
            else:
                composite_paper_cutout(
                    canvas, make_hl_patch(drawn_w), cx + dx + bjx, cy + dy + bjy,
                    angle=base_angle + brot * 0.6 + rot_d, scale=sc,
                    shadow_alpha=0, shadow_offset=(0, 0), shadow_blur=0,
                )
            return

        if etype in ("doodle_underline", "doodle_circle", "doodle_arrow"):
            layer = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            col = hex_to_rgba(el.get("color", "accent_1"), self.theme, alpha=235)
            sw = max(2, int(round(_num_field(el, "stroke_width", 6) * self.scale)))
            rng = random.Random(geom_seed)

            if etype == "doodle_underline":
                x1 = float(el.get("x", 0.14)) * self.width + dx
                y1 = float(el.get("y", 0.40)) * self.height + dy
                w_len = float(el.get("w", 0.55)) * self.width * max(0.02, draw_prog)
                segs = 18
                pts = []
                for s in range(segs + 1):
                    u = s / segs
                    px = x1 + w_len * u + bjx
                    py = y1 + math.sin(u * math.pi * 2.5) * (3.5 * self.scale) + rng.uniform(-1.5, 1.5) * self.scale + bjy
                    pts.append((px, py))
                ld.line(pts, fill=col, width=sw, joint="curve")

            elif etype == "doodle_circle":
                cx = float(el.get("x", 0.45)) * self.width + dx + bjx
                cy = float(el.get("y", 0.50)) * self.height + dy + bjy
                rx = float(el.get("rx", 0.22)) * self.width * sc
                ry = float(el.get("ry", 0.06)) * self.height * sc
                steps = 40
                n_draw = max(2, int(round(steps * draw_prog)))
                pts = []
                for s in range(n_draw + 1):
                    ang = -math.pi * 0.65 + (2.08 * math.pi * s) / steps
                    px = cx + (rx + rng.uniform(-3.0, 3.0) * self.scale) * math.cos(ang)
                    py = cy + (ry + rng.uniform(-2.5, 2.5) * self.scale) * math.sin(ang)
                    pts.append((px, py))
                ld.line(pts, fill=col, width=sw, joint="curve")

            elif etype == "doodle_arrow":
                x1 = float(el.get("x1", 0.28)) * self.width + dx + bjx
                y1 = float(el.get("y1", 0.36)) * self.height + dy + bjy
                x2 = float(el.get("x2", 0.48)) * self.width + dx + bjx
                y2 = float(el.get("y2", 0.46)) * self.height + dy + bjy
                mx = (x1 + x2) / 2.0 + _num_field(el, "curve", -0.05) * self.width
                my = (y1 + y2) / 2.0 + _num_field(el, "curve_y", -0.04) * self.height
                steps = 20
                n_draw = max(2, int(round(steps * draw_prog)))
                pts = []
                for s in range(n_draw + 1):
                    t = s / steps
                    px = (1 - t) ** 2 * x1 + 2 * (1 - t) * t * mx + t ** 2 * x2 + rng.uniform(-1.5, 1.5) * self.scale
                    py = (1 - t) ** 2 * y1 + 2 * (1 - t) * t * my + t ** 2 * y2 + rng.uniform(-1.5, 1.5) * self.scale
                    pts.append((px, py))
                ld.line(pts, fill=col, width=sw, joint="curve")
                if draw_prog >= 0.85 and len(pts) >= 2:
                    tx, ty = pts[-1]
                    px_prev, py_prev = pts[-2]
                    ang = math.atan2(ty - py_prev, tx - px_prev)
                    head = max(12, int(round(24 * self.scale)))
                    a1 = (tx - head * math.cos(ang - 0.55), ty - head * math.sin(ang - 0.55))
                    a2 = (tx - head * math.cos(ang + 0.55), ty - head * math.sin(ang + 0.55))
                    ld.line([a1, (tx, ty), a2], fill=col, width=sw, joint="curve")

            canvas.alpha_composite(layer)

    def _render_scene_frame(self, scene_idx: int, scene: dict[str, Any], local_t: float, boil_step: int) -> Image.Image:
        bg_hex = scene.get("bg_override") or self.theme["bg_color"]
        canvas = self._get_background(bg_hex, boil_step)
        scene_dur = float(scene.get("duration", 3.0))
        for idx, el in enumerate(scene.get("elements", [])):
            self._draw_element(canvas, scene_idx, el, idx, local_t, scene_dur, boil_step)
        return canvas

    def _evict_old_scene_caches(self, active_idx: int):
        """Keep only the active scene (and immediate previous scene for transitions) in memory."""
        if self._last_cached_scene == active_idx:
            return
        keep_scenes = {active_idx, active_idx - 1}
        self._raw_patch_cache = {k: v for k, v in self._raw_patch_cache.items() if k[0] in keep_scenes}
        self._settled_cache = {k: v for k, v in self._settled_cache.items() if k[0] in keep_scenes}
        self._settled_scene_rgb_cache = {k: v for k, v in self._settled_scene_rgb_cache.items() if k[0] == active_idx}
        self._last_cached_scene = active_idx

    def _scene_settled_vis_mask(self, scene: dict[str, Any], local_t: float) -> tuple[bool, ...] | None:
        """Return a visibility bitmask if EVERY element in scene is currently settled (or hidden), else None."""
        scene_dur = float(scene.get("duration", 3.0))
        vis: list[bool] = []
        for el in scene.get("elements", []):
            start = float(el.get("start", 0.0))
            end = float(el["end"]) if el.get("end") is not None else scene_dur
            if local_t < start or local_t > end:
                vis.append(False)
                continue
            enter_mode = el.get("enter", "pop")
            enter_dur = max(0.05, float(el.get("enter_duration", 0.28)))
            exit_mode = el.get("exit", "none")
            exit_dur = max(0.05, float(el.get("exit_duration", 0.22)))

            if el.get("type") == "headline_strip" and el.get("lines"):
                stagger = float(el.get("stagger", 0.20))
                last_line_start = start + (len(el["lines"]) - 1) * stagger
                if enter_mode != "none" and local_t < last_line_start + enter_dur:
                    return None
                if local_t < last_line_start:
                    return None
            else:
                if enter_mode != "none" and local_t < start + enter_dur:
                    return None

            if exit_mode != "none" and local_t > end - exit_dur:
                return None
            vis.append(True)
        return tuple(vis)

    def _draw_progress_tape(self, canvas: Image.Image, t: float):
        progress = min(1.0, max(0.0, t / max(0.01, self.total_duration)))
        is_vertical = self.height > self.width
        y0 = int(round((0.132 if is_vertical else 0.04) * self.height))
        x0 = int(round(0.07 * self.width))
        full_w = int(round((0.73 if is_vertical else 0.86) * self.width))
        bar_h = max(4, int(round(8 * self.scale)))
        fill_w = int(round(full_w * progress))
        acc = hex_to_rgba("accent_1", self.theme, 220)
        d = ImageDraw.Draw(canvas, "RGBA") if canvas.mode == "RGB" else ImageDraw.Draw(canvas)
        d.rectangle([x0, y0, x0 + full_w, y0 + bar_h], fill=(20, 18, 16, 55))
        if fill_w > 0:
            d.rectangle([x0, y0, x0 + fill_w, y0 + bar_h], fill=acc)

    def _draw_safezone_overlay(self, canvas: Image.Image):
        ov = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        if self.height > self.width:
            sb = SAFEZONE_9_16
            sx1, sy1 = int(sb["x1"] * self.width), int(sb["y1"] * self.height)
            sx2, sy2 = int(sb["x2"] * self.width), int(sb["y2"] * self.height)
            d.rectangle([0, 0, self.width, sy1], fill=(220, 38, 38, 45))
            d.rectangle([0, sy2, self.width, self.height], fill=(220, 38, 38, 45))
            d.rectangle([sx2, sy1, self.width, sy2], fill=(220, 38, 38, 45))
            d.rectangle([sx1, sy1, sx2, sy2], outline=(34, 197, 94, 235), width=max(2, int(round(4 * self.scale))))
            fnt = get_font("mono_bold", max(12, int(round(20 * self.scale))))
            d.text((sx1 + 10, sy1 + 8), "SAFE ZONE (REELS + SHORTS + TIKTOK)", fill=(34, 197, 94, 240), font=fnt)
        else:
            sb = SAFEZONE_LANDSCAPE
            sx1, sy1 = int(sb["x1"] * self.width), int(sb["y1"] * self.height)
            sx2, sy2 = int(sb["x2"] * self.width), int(sb["y2"] * self.height)
            d.rectangle([sx1, sy1, sx2, sy2], outline=(34, 197, 94, 235), width=max(2, int(round(4 * self.scale))))
            fnt = get_font("mono_bold", max(12, int(round(20 * self.scale))))
            d.text((sx1 + 10, sy1 + 8), "TITLE-SAFE CANVAS BOUNDS (16:9)", fill=(34, 197, 94, 240), font=fnt)
        canvas.alpha_composite(ov)

    def render_frame(self, frame_idx: int, show_safezone: bool = False) -> Image.Image:
        t = min(self.total_duration - 1e-6, max(0.0, frame_idx / self.fps))
        boil_step = frame_idx // self.boil_every
        boil_slot = boil_step % 3

        active_idx = len(self.scene_timings) - 1
        for i, (s_start, s_end, _) in enumerate(self.scene_timings):
            if s_start <= t < s_end:
                active_idx = i
                break

        self._evict_old_scene_caches(active_idx)
        s_start, s_end, scene = self.scene_timings[active_idx]
        local_t = t - s_start
        trans = scene.get("transition", "cut")
        trans_dur = 0.35
        in_transition = active_idx > 0 and trans in ("paper_swipe_left", "paper_swipe_up") and local_t < trans_dur

        # Fast path: reuse settled RGB frame across the 3-slot stop-motion boil cycle
        if not in_transition:
            vis_mask = self._scene_settled_vis_mask(scene, local_t)
            if vis_mask is not None:
                scene_key = (active_idx, boil_slot, vis_mask)
                if scene_key not in self._settled_scene_rgb_cache:
                    rgba = self._render_scene_frame(active_idx, scene, local_t, boil_step)
                    self._settled_scene_rgb_cache[scene_key] = rgba.convert("RGB")
                rgb = self._settled_scene_rgb_cache[scene_key].copy()
                if self.show_progress_tape:
                    self._draw_progress_tape(rgb, t)
                if show_safezone:
                    rgba_out = rgb.convert("RGBA")
                    self._draw_safezone_overlay(rgba_out)
                    return rgba_out.convert("RGB")
                return rgb

        canvas = self._render_scene_frame(active_idx, scene, local_t, boil_step)

        if in_transition:
            prev_start, prev_end, prev_scene = self.scene_timings[active_idx - 1]
            prev_canvas = self._render_scene_frame(active_idx - 1, prev_scene, prev_end - prev_start - 0.01, boil_step)
            p = ease_out_cubic(local_t / trans_dur)
            composed = prev_canvas.copy()
            if trans == "paper_swipe_left":
                ox = int(round((1.0 - p) * self.width))
                sh = Image.new("RGBA", (max(12, int(24 * self.scale)), self.height), (15, 10, 8, 90))
                composed.alpha_composite(sh, (max(0, ox - sh.width), 0))
                composed.paste(canvas, (ox, 0))
            elif trans == "paper_swipe_up":
                oy = int(round((1.0 - p) * self.height))
                sh = Image.new("RGBA", (self.width, max(12, int(24 * self.scale))), (15, 10, 8, 90))
                composed.alpha_composite(sh, (0, max(0, oy - sh.height)))
                composed.paste(canvas, (0, oy))
            canvas = composed

        if self.show_progress_tape:
            self._draw_progress_tape(canvas, t)

        if show_safezone:
            self._draw_safezone_overlay(canvas)

        return canvas.convert("RGB")

    def export_cue_sheet(self) -> list[dict[str, Any]]:
        """Generate timestamped SFX cue sheet including staggered headline_strip drops."""
        cues = []
        sfx_map = {
            "headline_strip": "paper_strip_snap",
            "torn_card": "paper_card_drop",
            "polaroid": "polaroid_shutter_drop",
            "sticker_badge": "stamp_pop",
            "highlighter": "marker_highlight_sweep",
            "doodle_underline": "pen_scribble_short",
            "doodle_circle": "pen_circle_draw",
            "doodle_arrow": "pen_flick_arrow",
        }
        for idx, (s_start, s_end, scene) in enumerate(self.scene_timings):
            scene_id = scene.get("id", f"scene_{idx + 1}")
            scene_dur = s_end - s_start
            if idx > 0 and scene.get("transition", "cut") != "cut":
                cues.append({
                    "time_s": round(s_start, 3),
                    "frame": int(round(s_start * self.fps)),
                    "scene": scene_id,
                    "suggested_sfx": "paper_page_swipe",
                    "detail": f"Transition '{scene.get('transition')}' into scene.",
                })
            for el in scene.get("elements", []):
                etype = el.get("type", "unknown")
                el_start = float(el.get("start", 0.0))
                if etype == "headline_strip" and el.get("lines"):
                    stagger = float(el.get("stagger", 0.20))
                    for li, ln in enumerate(el["lines"]):
                        local_t = el_start + li * stagger
                        if local_t >= scene_dur:
                            break
                        t_abs = s_start + local_t
                        cues.append({
                            "time_s": round(t_abs, 3),
                            "frame": int(round(t_abs * self.fps)),
                            "scene": scene_id,
                            "element_type": etype,
                            "line_index": li,
                            "line_text": str(ln),
                            "suggested_sfx": sfx_map[etype],
                        })
                else:
                    t_abs = s_start + el_start
                    cues.append({
                        "time_s": round(t_abs, 3),
                        "frame": int(round(t_abs * self.fps)),
                        "scene": scene_id,
                        "element_type": etype,
                        "suggested_sfx": sfx_map.get(etype, "paper_rustle"),
                    })
        cues.sort(key=lambda c: c["time_s"])
        return cues
