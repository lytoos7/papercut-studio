# Papercut Studio Storyboard Schema (`v1.0.5`)

Every video is defined by a single JSON file. All spatial coordinates (`x`, `y`, `w`, `h`, `radius`, `rx`, `ry`, `x1`, `y1`, `x2`, `y2`) use **normalized canvas ratios (`0.0` to `1.0`) — NOT pixel values**. Values outside valid ratio ranges are rejected as schema `ERROR`s.

Internal craft details (shadows, tape width, margins, and stop-motion boil) scale automatically from `min(width, height) / 1080` so both `9:16` (`1080x1920`) and `16:9` (`1920x1080`) stay visually proportional.

## Anchor Points (Origin Reference)

| Element Type | Default `anchor` | What `(x, y)` Refers To | Supports `"anchor"` Override? |
|---|---|---|---|
| `headline_strip` | `"center"` | Geometric center of the entire stacked strip block | Yes (`"center"` \| `"top-left"`) |
| `torn_card` | `"center"` | Geometric center of the paper card | Yes (`"center"` \| `"top-left"`) |
| `polaroid` | `"center"` | Geometric center of the full polaroid (photo + chin) | Yes (`"center"` \| `"top-left"`) |
| `sticker_badge` | `"center"` | Geometric center of the scalloped seal | Yes (`"center"` \| `"top-left"`) |
| `highlighter` | `"top-left"` | Top-left corner of the marker stroke (`w` extends right, `h` extends down) | Yes (`"top-left"` \| `"center"`) |
| `doodle_underline` | `"top-left"` | Left starting point of the hand-drawn underline (`w` extends right) | Fixed start-point |
| `doodle_circle` | `"center"` | Center of the hand-drawn ellipse (`rx`, `ry` are radii) | Fixed center |
| `doodle_arrow` | endpoints | Explicit start `(x1, y1)` and arrow tip `(x2, y2)` | Fixed endpoints |

## Top-Level Fields

```json
{
  "title": "My Stop-Motion Reel",
  "width": 1080,
  "height": 1920,
  "fps": 12,
  "boil_every": 2,
  "theme": "kraft-zine",
  "seed": 42,
  "show_progress_tape": true,
  "scenes": [ ... ]
}
```

## Scene Object

```json
{
  "id": "scene_hook",
  "duration": 3.5,
  "transition": "paper_swipe_left",
  "bg_override": null,
  "elements": [ ... ]
}
```

- `transition`: `"cut"` | `"paper_swipe_left"` | `"paper_swipe_up"`.
- `allow_empty`: `true` marks a scene whose `elements` list is intentionally empty, so the validator does not emit an `empty-scene` warning for it. This exists for generated pauses — e.g. the `silence_intro` scene `srt_to_storyboard.py` emits when the voiceover starts after a leading silence. Omit it (or leave it `false`) for normal scenes; an unmarked empty scene still warns.

## Common Element Timing, Motion & Layout Fields

| Field | Type | Default | Valid Values |
|---|---|---|---|
| `start` | `float` | `0.0` | Seconds from scene start |
| `end` | `float \| null` | scene duration | Seconds from scene start |
| `anchor` | `string` | per table above | `"center"`, `"top-left"` |
| `allow_overlap` | `bool` | `false` | Set `true` to silence intentional overlap warnings against another opaque cutout |
| `enter` | `string` | `"pop"` | `pop`, `drop`, `slide_left`, `slide_right`, `slide_up`, `slide_down`, `draw`, `none` |
| `enter_duration` | `float` | `0.28` | Seconds |
| `exit` | `string` | `"none"` | `none`, `pop`, `drop`, `slide_left`, `slide_right`, `slide_up`, `slide_down` |
| `exit_duration` | `float` | `0.22` | Seconds before `end` |
| `angle` | `float` | `0.0` | Degrees (supported by all cutouts including `highlighter`) |
| `boil_px` | `float` | `2.4` | Stop-motion micro-jitter amplitude |
| `auto_fit` | `bool` | `true` | Automatically shrinks `headline_strip` / `torn_card` font if text exceeds bounds |

## Element Types

1. **`headline_strip`**: `x`, `y`, `lines[]`, `colors[]`, `text_colors[]`, `font_size`, `stagger`, `tape`, `max_width` (default `0.78` on 9:16, `0.86` on 16:9).
2. **`torn_card`**: `x`, `y`, `w`, `h`, `kicker`, `text`, `bg`, `kicker_color`, `text_color`, `ruled` (`true`/`false`), `tape` (`"top"` | `"corners"` | `"sides"` | `true` | `false`).
3. **`polaroid`**: `x`, `y`, `w`, `photo_aspect` (default `0.85`), `image` (optional path; falls back to built-in risograph art), `caption`, `tape`.
4. **`sticker_badge`**: `x`, `y`, `radius`, `lobes`, `text`, `bg`, `text_color`.
5. **`highlighter`**: `x`, `y`, `w`, `h`, `color`, `alpha`, `angle` (sweeps left-to-right on `enter: "draw"`).
6. **`doodle_underline`**: `x`, `y`, `w`, `color`, `stroke_width`.
7. **`doodle_circle`**: `x`, `y`, `rx`, `ry`, `color`, `stroke_width`.
8. **`doodle_arrow`**: `x1`, `y1`, `x2`, `y2`, `curve`, `curve_y`, `color`, `stroke_width`.
