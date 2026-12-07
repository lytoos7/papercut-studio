# Changelog

All notable changes to `papercut-studio` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed
- **License:** Replaced the MIT license with the Papercut Studio Commercial License (see `LICENSE`) and aligned `pyproject.toml` / `README.md` accordingly.
- **Agent Skill Commands (`SKILL.md`):** Commands now resolve relative to the skill folder itself and are documented as single-line, cross-platform commands (Windows uses `python`).
- **FFmpeg Pipe (`render_papercut.py`):** stderr is drained concurrently with `-loglevel error -nostats`, `BrokenPipeError` is handled, and audio inputs are pinned with `-map 0:v:0 -map 1:a:0` so MP3 cover art can no longer hijack stream selection.
- **`--doctor` (`render_papercut.py`):** No longer crashes when Pillow is missing; it reports the missing dependency instead.
- **Packaging (`pyproject.toml`):** Added `[build-system]`, module discovery for the four CLI modules, and `papercut-render` / `papercut-validate` / `papercut-srt` entry points so `pip install .` works.
- **Colors (`papercut_engine.py`, `validate_storyboard.py`):** CSS color keywords (e.g. `yellow`, `tomato`, `indigo`) now resolve in `hex_to_rgba`, unresolvable colors fall back instead of raising `ValueError`, and the validator rejects invalid color values.
- **Fonts (`papercut_engine.py`):** Corrected the macOS Georgia Bold path to `Supplemental/`, replaced `.ttc` candidates with bold `.ttf` files, removed a non-standard font path, and raised the Pillow floor to `>=10.1.0`.
- **SRT Conversion (`srt_to_storyboard.py`):** Storyboard timing now preserves the voiceover timeline (leading silence, gaps, overlaps), numeric-only captions are kept, headline wrapping never drops words, and `--theme` is validated against `themes.json`.
- **Safe Zones:** Landscape title-safe margin is 3% everywhere (code and docs now agree), and doodle elements are included in bounds/safe-zone validation.
- **GIF Export (`render_papercut.py`):** Full-resolution GIF export streams frames through a disk spool instead of holding every frame in RAM.

## [1.0.3] - 2026-12-04

### Fixed
- **Cross-Font Validation Consistency (`examples/mini_doc_35s.json`, `tests/test_papercut_studio.py`):** Expanded card height headroom in `sc02_cai_lun` and `sc07_gutenberg` (`h: 0.22`) so all example storyboards pass `--strict` validation with zero warnings on wider system fonts (`DejaVuSerif-Bold.ttf`, `DejaVuSans-Bold.ttf`) as well as `P052-Bold` and `LiberationSerif-Bold`. Added an explicit cross-font regression test in `tests/test_papercut_studio.py`.

### Performance
- **Settled-Scene RGB Frame Cache + Automatic Per-Scene Cache Eviction (`papercut_engine.py`):** Unified background and cutout stop-motion boil to a 3-slot cycle, cached finished settled RGB frames per scene (evicting previous scenes automatically), and drew the progress tape directly onto RGB — cutting settled-frame render cost dramatically while keeping RAM flat on long 35s–60s videos.
- **Scene-Aligned Low-RAM Worker Chunking (`render_papercut.py`):** Partitioned parallel worker chunks along scene boundaries with a byte-budgeted frame cap (~36 MB/chunk at 1080×1920) so multi-core renders stay fast and memory-safe even on low-memory machines.

## [1.0.2] - 2026-12-04

### Added
- **Element-to-Element Overlap Detection (`validate_storyboard.py`):** Detects overlapping opaque/text cutouts (`headline_strip`, `torn_card`, `polaroid`, `sticker_badge`) whose active time windows intersect (while allowing decorative overlays like `highlighter` and doodles, or explicit `"allow_overlap": true`).
- **Strict Normalized Coordinate Validation (`validate_storyboard.py`):** Rejects out-of-range pixel coordinates (e.g. `x: 60, y: 1650, w: 960`) as schema `ERROR`s instead of silent warnings.
- **Readability Floor Warning (`validate_storyboard.py`):** Flags `unreadable-font-size` whenever auto-fit shrinks `headline_strip` or `torn_card` text below mobile legibility thresholds (`< 1.7%` of canvas height or `< 20px`).
- **Explicit Anchor System (`papercut_engine.py`, `storyboard-schema.md`):** Documented exact anchor origin (`center` vs `top-left`) for every primitive and added optional `"anchor": "center" | "top-left"` override with schema validation.
- **Fast Caching + Bounded-Memory Multi-Core Rendering (`papercut_engine.py`, `render_papercut.py`):**
  - Added settled-cutout & shadow caching per boil state + half-resolution soft shadow blur for substantially faster full-HD 1080×1920 rendering.
  - Added `--workers N` bounded-window multi-process parallel frame streaming in `render_papercut.py`.
- **Full 35-Second Narrative Demo & CI Render Smoke Tests:**
  - Added `examples/mini_doc_35s.srt`, `examples/mini_doc_35s.json` (35s multi-scene stop-motion mini-documentary), and `examples/generate_demo_audio.py` (zero-dependency WAV test audio generator).
  - Upgraded `.github/workflows/ci.yml` to run real render smoke tests (PNG, GIF, SRT conversion, and FFmpeg MP4 + WAV audio muxing) on every push and PR.

### Fixed
- **Demo Sticker Collision (`examples/reel_zine_story.json`):** Repositioned `sticker_badge` and `headline_strip` in scene 1 so the badge never overlaps the `"VIDEO KOLASE"` headline.
- **Aspect-Ratio-Aware Validation Output (`validate_storyboard.py`):** Landscape/square (`16:9`) storyboards now validate against a clean 3% title-safe margin and report `"landscape/square canvas bounds"` instead of mislabeling output as `"9:16 safe-zone"`.

## [1.0.1] - 2026-12-04

### Fixed & Added
- Normalized 16:9 / 9:16 pixel scale to `min(width, height) / 1080.0`.
- Computed real bounding boxes for `polaroid`, `headline_strip`, `torn_card`, and `highlighter`, plus `enter`/`exit` animation validation, `auto_fit` text protection, highlighter rotation, staggered cue-sheet timestamps, compact shared-palette GIF export, `--audio-fit` modes, and `srt_to_storyboard.py`.

## [1.0.0] - 2026-12-04

### Added
- Initial release of the zero-browser procedural stop-motion paper collage engine (`papercut_engine.py`), storyboard validator, CLI renderer, 4 risograph themes, 8 tactile primitives, `SKILL.md`, and unit tests.
