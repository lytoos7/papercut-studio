#!/usr/bin/env python3
"""
srt_to_storyboard.py (v1.0.5): Convert a narration .srt subtitle file directly
into a safe-zone-compliant, overlap-free Papercut Studio JSON storyboard.
"""

import argparse
import json
import re
import site
import sys
from pathlib import Path


def _themes_path_candidates() -> list[Path]:
    """Every location themes.json can legitimately live, in lookup order.

    Mirrors papercut_engine._themes_path_candidates (kept stdlib-only here
    so SRT conversion never needs Pillow just to check a theme name).
    """
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "references" / "themes.json",
        Path(sys.prefix) / "papercut-studio" / "themes.json",
    ]
    # `pip install --user .` puts data files under site.USER_BASE instead
    # of sys.prefix, so that base must be searched too.
    user_base = getattr(site, "USER_BASE", None)
    if user_base:
        candidates.append(Path(user_base) / "papercut-studio" / "themes.json")
    return candidates


def parse_srt_time(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_srt(raw: str) -> list[dict]:
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    cues = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        tline = next((ln for ln in lines if "-->" in ln), None)
        if not tline:
            continue
        m = re.search(r"(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3})", tline)
        if not m:
            continue
        # Caption text is everything after the timing line. Only the SRT
        # index line (before the timing line) is dropped, so a caption that
        # is purely numeric (e.g. "1945") is preserved.
        text_lines = lines[lines.index(tline) + 1:]
        text = " ".join(re.sub(r"<[^>]+>", "", ln) for ln in text_lines).strip()
        if text:
            cues.append({"start": parse_srt_time(m.group(1)), "end": parse_srt_time(m.group(2)), "text": text})
    return cues


def split_into_headline_lines(text: str, max_chars_per_line: int = 15) -> list[str]:
    """Wrap text into headline lines at the given width, keeping every word.

    Long captions simply produce more lines; words are never dropped.
    """
    words = text.upper().split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if cur and len(cand) > max_chars_per_line:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines


def convert_srt_to_storyboard(
    cues: list[dict],
    title: str = "SRT Stop-Motion Cutout",
    theme: str = "kraft-zine",
    fps: int = 12,
    width: int = 1080,
    height: int = 1920,
) -> dict:
    if not cues:
        raise ValueError("No valid subtitle cues found in SRT.")

    scenes = []
    transitions = ["cut", "paper_swipe_left", "paper_swipe_up"]
    tilts = [-2.2, 1.8, -1.6, 2.1]

    # Preserve the voiceover timeline exactly. Scenes play sequentially,
    # so a running cursor tracks where each scene actually starts on the
    # output timeline: a leading silence becomes an empty intro scene
    # (flagged allow_empty so the validator accepts the generator's own
    # output), each scene lasts until the next cue starts (filling gaps),
    # and when cues overlap the previous scene already covers the next
    # cue's head, so its duration is measured from the cursor — the total
    # never drifts past the last cue's end.
    cursor = 0.0
    if cues[0]["start"] > 0.01:
        intro_dur = round(cues[0]["start"], 2)
        scenes.append({
            "id": "silence_intro",
            "duration": intro_dur,
            "transition": "cut",
            "allow_empty": True,
            "elements": [],
        })
        cursor = intro_dur

    for idx, cue in enumerate(cues):
        if idx + 1 < len(cues):
            scene_end = max(cue["end"], cues[idx + 1]["start"])
        else:
            scene_end = cue["end"]
        scene_start = max(cursor, cue["start"])
        dur = round(max(0.1, scene_end - scene_start), 2)
        cursor = scene_start + dur
        words = cue["text"].split()

        elements = []
        if len(words) <= 8:
            elements.append({
                "type": "headline_strip",
                "x": 0.44,
                "y": 0.42,
                "lines": split_into_headline_lines(cue["text"], max_chars_per_line=15 if height > width else 22),
                "colors": ["paper_light", "accent_2", "accent_1"],
                "text_colors": ["ink_primary", "ink_primary", "#FFFFFF"],
                "font_size": 0.033 if height > width else 0.056,
                "stagger": min(0.18, dur * 0.15),
                "angle": tilts[idx % len(tilts)],
                "tape": True,
                "start": 0.0,
                "enter": "drop",
            })
        else:
            elements.append({
                "type": "torn_card",
                "x": 0.44,
                "y": 0.44,
                "w": 0.68 if height > width else 0.62,
                "h": 0.25 if height > width else 0.34,
                "kicker": f"PART {idx + 1:02d}",
                "text": cue["text"],
                "bg": "paper_light",
                "kicker_color": "accent_1",
                "text_color": "ink_primary",
                "tape": "corners" if idx % 2 == 0 else "top",
                "angle": tilts[idx % len(tilts)],
                "start": 0.0,
                "enter": "slide_up",
            })
            elements.append({
                "type": "doodle_underline",
                "x": 0.16,
                "y": 0.60 if height > width else 0.65,
                "w": 0.48,
                "color": "accent_1",
                "stroke_width": 6,
                "start": min(0.35, dur * 0.35),
                "enter": "draw",
            })

        scenes.append({
            "id": f"cue_{idx + 1:02d}",
            "duration": dur,
            "transition": "cut" if idx == 0 else transitions[idx % len(transitions)],
            "elements": elements,
        })

    return {
        "title": title,
        "width": width,
        "height": height,
        "fps": fps,
        "boil_every": 2,
        "theme": theme,
        "seed": 42,
        "show_progress_tape": True,
        "scenes": scenes,
    }


def main():
    parser = argparse.ArgumentParser(description="Convert an .srt subtitle file into a Papercut Studio JSON storyboard.")
    parser.add_argument("srt", help="Input .srt subtitle file")
    parser.add_argument("--out", "-o", required=True, help="Output storyboard .json path")
    parser.add_argument("--theme", default="kraft-zine", help="Theme name (default: kraft-zine)")
    parser.add_argument("--fps", type=int, default=12, help="Frames per second (default: 12)")
    parser.add_argument("--format", choices=["9:16", "16:9"], default="9:16", help="Canvas aspect ratio (default: 9:16)")
    args = parser.parse_args()

    srt_path = Path(args.srt)
    if not srt_path.exists():
        print(f"Error: File not found: {srt_path}", file=sys.stderr)
        sys.exit(2)

    themes_path = next((p for p in _themes_path_candidates() if p.exists()), None)
    if themes_path is not None:
        valid_themes = sorted(json.loads(themes_path.read_text(encoding="utf-8"))["themes"].keys())
        if args.theme not in valid_themes:
            print(f"Error: Unknown theme '{args.theme}'. Valid themes: {', '.join(valid_themes)}.", file=sys.stderr)
            sys.exit(2)

    try:
        raw_srt = srt_path.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError as exc:
        print(f"Error: Could not read {srt_path}: {exc}", file=sys.stderr)
        sys.exit(2)

    cues = parse_srt(raw_srt)
    w, h = (1080, 1920) if args.format == "9:16" else (1920, 1080)
    try:
        sb = convert_srt_to_storyboard(cues, title=srt_path.stem, theme=args.theme, fps=args.fps, width=w, height=h)
    except ValueError as exc:
        print(f"Error: {exc} The file may be empty or not a valid SRT subtitle file.", file=sys.stderr)
        sys.exit(2)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(sb, indent=2) + "\n", encoding="utf-8")
    print(f"Generated storyboard ({len(sb['scenes'])} scenes, {w}x{h} @ {args.fps}fps) -> {out_path}")


if __name__ == "__main__":
    main()
