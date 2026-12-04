#!/usr/bin/env python3
"""
Zero-dependency WAV test audio generator for Papercut Studio.
Generates a clean 16-bit mono 44.1kHz ambient rhythmic pulse track with subtle
soft paper-drop percussive ticks at scene boundaries so you can test MP4 + audio
muxing locally or in CI without external media downloads.
"""

import argparse
import json
import math
import struct
import wave
from pathlib import Path


def generate_wav(out_path: Path, duration_s: float = 5.2, beat_times: list[float] | None = None, sample_rate: int = 44100):
    n_samples = max(1, int(round(duration_s * sample_rate)))
    beats = beat_times or []

    buf = bytearray(n_samples * 2)
    for i in range(n_samples):
        t = i / sample_rate
        env = min(1.0, t / 0.25) * min(1.0, max(0.0, (duration_s - t) / 0.35))
        pad = (
            0.09 * math.sin(2.0 * math.pi * 130.81 * t)
            + 0.06 * math.sin(2.0 * math.pi * 196.00 * t)
            + 0.04 * math.sin(2.0 * math.pi * 293.66 * t)
        ) * env

        tap = 0.0
        for bt in beats:
            dt = t - bt
            if 0.0 <= dt < 0.045:
                tap += 0.22 * math.exp(-dt * 75.0) * math.sin(2.0 * math.pi * (420.0 - dt * 4000.0) * dt)

        val = max(-0.92, min(0.92, pad + tap))
        struct.pack_into("<h", buf, i * 2, int(val * 32767))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(buf)


def main():
    parser = argparse.ArgumentParser(description="Generate a zero-dependency WAV test audio track for a storyboard.")
    parser.add_argument("--storyboard", help="Optional storyboard.json to match duration and scene transition beats")
    parser.add_argument("--duration", type=float, default=5.2, help="Audio duration in seconds (ignored if --storyboard is given)")
    parser.add_argument("--out", "-o", required=True, help="Output .wav path")
    args = parser.parse_args()

    dur = args.duration
    beats = []
    if args.storyboard:
        sb = json.loads(Path(args.storyboard).read_text(encoding="utf-8"))
        cursor = 0.0
        for sc in sb.get("scenes", []):
            beats.append(cursor)
            cursor += float(sc.get("duration", 3.0))
        dur = cursor

    generate_wav(Path(args.out), duration_s=dur, beat_times=beats)
    print(f"Generated WAV audio ({dur:.2f}s, {len(beats)} beat markers) -> {args.out}")


if __name__ == "__main__":
    main()
