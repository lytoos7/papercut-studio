<p align="center"><img src="logo.png" alt="Papercut Studio logo" width="220"></p>

# ✂️ Papercut Studio (`v1.0.5`)

> **Zero-browser procedural stop-motion paper collage & risograph video engine.**  
> Turn concise JSON storyboards or `.srt` transcripts into tactile 9:16 Reels/Shorts/TikTok or 16:9 YouTube animations — built with Python + Pillow and optional FFmpeg (no Chromium, no Node.js).

Packaged in the `SKILL.md` agent-skill format for **Gemini**, **Claude**, and **Muse AI**, or runnable directly from the CLI on any CPU-only laptop.

| Stop-Motion Animation Preview (`12 fps`) | Poster Frame (`kraft-zine` theme) |
|---|---|
| ![Papercut Stop-Motion Preview](examples/assets/demo_preview.gif) | ![Papercut Poster Frame](examples/assets/demo_poster.png) |

---

## Why Papercut Studio?

Most code-to-video tools render glossy 60fps HTML/React UIs inside headless Chromium — heavy on RAM and visually uniform. **Papercut Studio** takes a tactile craft approach:

- **Procedural Torn Paper Cutouts:** Deterministic deckled edges, soft layered drop shadows, angled highlighters, and translucent masking/washi tape strips.
- **Authentic Stop-Motion Cadence:** `12 fps` default timing with subtle procedural "boil" (micro edge/position/rotation jitter every N frames), snappy physical entrances, and element `exit` animations.
- **Zero-Browser, Cached & Multi-Core:** Runs on Python 3.10+ and Pillow with settled-cutout/shadow caching, half-res soft shadow blur, and bounded-memory `--workers N` multi-process streaming — piping directly into FFmpeg (`rawvideo -> libx264`) with zero temporary frame files. Compact shared-palette `.gif` and `.png` exports work even without FFmpeg.
- **Strict Pre-Render Validator:** Rejects accidental pixel coordinates (`ERROR`), invalid animation/anchor names (`ERROR`), and flags **element-to-element opaque overlaps**, **unreadable auto-shrunk fonts**, card text overflow, and aspect-ratio-aware safe zones (`9:16` mobile HUD vs `16:9` 3% canvas bounds).
- **Full Narrative Pipeline:** Includes a 35-second 10-scene mini-documentary example (`examples/mini_doc_35s.srt` + `examples/mini_doc_35s.json`), `srt_to_storyboard.py`, a zero-dependency WAV test audio generator (`examples/generate_demo_audio.py`), and staggered SFX cue sheets (`--cue-sheet`).

---

## Included Themes & Primitives

- **4 Built-In Themes (`references/themes.json`):** `kraft-zine`, `cream-editorial`, `dark-risograph`, `newsprint-archive`.
- **8 Tactile Primitives:** `headline_strip`, `torn_card`, `polaroid`, `sticker_badge`, `highlighter`, `doodle_underline`, `doodle_circle`, `doodle_arrow` (with explicit `center` / `top-left` anchor documentation in `references/storyboard-schema.md`).
- **Transitions & Motion:** `cut`, `paper_swipe_left`, `paper_swipe_up`; `enter` (`pop`, `drop`, `slide_*`, `draw`, `none`) and `exit` (`none`, `pop`, `drop`, `slide_*`).

---

## Installation

### 1. Install Python Dependency
From the repository root:
```bash
pip install -r requirements.txt
```
*(Alternatively, `pip install .` installs the four CLI modules plus the `papercut-render`, `papercut-validate`, and `papercut-srt` commands.)*

*(Optional: install `ffmpeg` on your PATH for `.mp4` video encoding and audio muxing — Windows: `winget install ffmpeg`, macOS: `brew install ffmpeg`, Debian/Ubuntu: `sudo apt install ffmpeg`.)*

### 2. Install as an Agent Skill
Copy `skills/papercut-studio/` into your agent's skills directory:
- **Gemini / Gemini CLI:** `.gemini/skills/papercut-studio/` or `~/.gemini/skills/papercut-studio/`
- **Claude Code:** `.claude/skills/papercut-studio/` or `~/.claude/skills/papercut-studio/`
- **Muse AI / Open Agent Standard:** `.agents/skills/papercut-studio/`

Once copied, the commands inside `SKILL.md` are written relative to the skill folder itself (`scripts/...` after `cd`-ing into the copied folder), so they work from any project directory.

---

## Quick Start

> **Windows users:** replace `python3` with `python` in every command below (the standard python.org installer command). All commands are single lines, so they run unchanged in PowerShell and CMD.

### 1. Check dependencies & run tests
```bash
python3 skills/papercut-studio/scripts/render_papercut.py --doctor
python3 -m unittest discover -s tests -v
```

### 2. Validate a storyboard before rendering
```bash
python3 skills/papercut-studio/scripts/validate_storyboard.py examples/mini_doc_35s.json --strict
```

### 3. Generate a storyboard directly from `.srt` subtitles
```bash
python3 skills/papercut-studio/scripts/srt_to_storyboard.py examples/mini_doc_35s.srt --out out/generated_story.json --theme newsprint-archive
```

### 4. Render a fast proxy GIF preview (no FFmpeg required)
```bash
python3 skills/papercut-studio/scripts/render_papercut.py examples/reel_zine_story.json --out out/preview.gif --proxy 0.5 --workers 2
```

### 5. Render the 35-second mini-documentary as 1080×1920 MP4 + audio + SFX cue sheet
```bash
# Optional: generate a local test WAV soundtrack matched to scene transitions
python3 examples/generate_demo_audio.py --storyboard examples/mini_doc_35s.json --out out/doc_audio.wav

# Render multi-core MP4 with safe audio padding
python3 skills/papercut-studio/scripts/render_papercut.py examples/mini_doc_35s.json --out out/mini_doc_35s.mp4 --audio out/doc_audio.wav --audio-fit pad --workers 4 --cue-sheet out/mini_doc_cues.json
```

---

## Performance & Scope Notes

- **CPU Render Speed:** Settled cutout/shadow caching and half-resolution blur significantly reduce per-frame work compared to naive per-frame rasterization; use `--proxy 0.5` while iterating on layout, then `--workers 4` (matching your CPU core count) for full `1080×1920` exports.
- **2D Craft & Collage Engine:** Built for tactile stop-motion paper, zine, and risograph motion graphics — not photorealistic 3D scenes or camera tracking.
- **System Font Discovery:** Searches standard Linux/macOS/Windows bold sans, serif, and monospace fonts, falling back to Pillow's built-in font if absent. Bundle a `.ttf`/`.otf` font and pass `"font_path"` for pixel-identical cross-OS typography.

---

## Changelog & License

See [CHANGELOG.md](CHANGELOG.md). Papercut Studio is proprietary software, licensed under the commercial terms in [LICENSE](LICENSE). Videos and other work products you create with it are fully yours.
