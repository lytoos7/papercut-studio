---
name: papercut-studio
description: Creates deterministic procedural stop-motion paper collage, zine, and risograph videos (9:16 Reels/Shorts/TikTok or 16:9 YouTube) from concise JSON storyboards or .srt subtitle files using pure Python + Pillow and optional FFmpeg — with zero Chromium or Node.js overhead. Supports torn-edge paper cutouts, masking tape, layered shadows, polaroid frames, angled highlighters, hand-drawn doodles, element-overlap validation, multi-core parallel rendering (--workers), compact GIF/MP4 export, and staggered SFX cue sheets. Use when creating handmade stop-motion explainer videos, paper cutout animations, zine typography reels, or lightweight programmatic videos.
---

# Papercut Studio (Procedural Stop-Motion Paper Collage Engine)

Build tactile, handmade **stop-motion paper collage & risograph videos** from declarative JSON storyboards or `.srt` transcripts — deterministic, low-RAM, and multi-core accelerated without Chromium or Node.js.

## How to Run the Commands Below

All commands are written **relative to this skill folder** (the folder containing this `SKILL.md`). `cd` into this folder first, wherever it was installed (for example `~/.claude/skills/papercut-studio/`, `~/.gemini/skills/papercut-studio/`, or `.agents/skills/papercut-studio/`):

```bash
cd <your-skills-directory>/papercut-studio
```

- **Linux / macOS:** use `python3` exactly as written.
- **Windows:** replace `python3` with `python` (the standard python.org installer command). Every command below is a single line, so it works unchanged in PowerShell and CMD — no line-continuation characters are used.
- Storyboard, subtitle, and output paths in the examples (`storyboard.json`, `narration.srt`, `preview.gif`, ...) are placeholders: point them at files in your own project folder, using absolute paths if you prefer.

## Workflow

1. **Check environment (optional):**
   ```bash
   python3 scripts/render_papercut.py --doctor
   ```
2. **Design or Generate the Storyboard JSON** following `references/storyboard-schema.md` and `references/themes.json`:
   - From scratch: write a concise JSON storyboard (`9:16` `1080x1920` or `16:9` `1920x1080`, `fps: 12`, `boil_every: 2`).
   - From a narration transcript: auto-generate a synced paper-cut storyboard from `.srt`:
     ```bash
     python3 scripts/srt_to_storyboard.py narration.srt --out storyboard.json --theme kraft-zine
     ```
   - All coordinates are **normalized ratios (`0.0` to `1.0`)**, never pixels. Check the anchor table in `references/storyboard-schema.md` (`center` vs `top-left`).
   - Keep `9:16` foreground elements inside the universal mobile safe box (`x: 0.06–0.81`, `y: 0.15–0.72`).
3. **Validate BEFORE Rendering:**
   ```bash
   python3 scripts/validate_storyboard.py storyboard.json --strict
   ```
   The validator rejects pixel coordinates (`ERROR`), invalid animation/anchor names (`ERROR`), and unknown or malformed color values (`ERROR`), and warns on **element-to-element opaque overlaps**, **unreadable auto-shrunk fonts**, card text overflow, and aspect-ratio-appropriate safe zones (`9:16` HUD vs `16:9` 3% margin).
4. **Render Fast Proxy Preview First, Then Multi-Core Final Output:**
   ```bash
   # Compact 50% proxy animated GIF (works without FFmpeg!)
   python3 scripts/render_papercut.py storyboard.json --out preview.gif --proxy 0.5 --workers 2

   # Single hero poster frame with safe-zone guide overlay
   python3 scripts/render_papercut.py storyboard.json --frame 1.5 --show-safezone --out poster_check.png

   # Full-resolution H.264 MP4 with multi-core workers + safe audio padding + staggered SFX cue sheet
   python3 scripts/render_papercut.py storyboard.json --out final_reel.mp4 --audio voiceover.mp3 --audio-fit pad --workers 4 --cue-sheet sfx_cues.json
   ```

## Creative Rules for Authentic Paper-Cut Videos

- **Never let badges cover headline letters:** Run `validate_storyboard.py` to catch opaque element collisions; set `"allow_overlap": true` only when intentionally layering a stamp onto a blank polaroid margin.
- **Vary tilt angles slightly (`-4°` to `+4°`):** Gentle alternating tilts feel hand-placed; `highlighter` also supports `angle` to align with tilted cards.
- **Stagger entrances (`0.20s–0.45s`) & pair with Paper SFX:** `--cue-sheet` emits exact timestamps for every staggered headline strip, card drop, highlighter sweep, and page swipe.
- **Respect Text Brevity:** Use 2–5 punchy words per `headline_strip` line and <= 20 words per `torn_card` so font size stays comfortably readable (`>= 33px` on 1080×1920).
