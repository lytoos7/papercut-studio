#!/usr/bin/env python3
"""
render_papercut.py (v1.0.5): Bounded-memory multi-core CLI renderer for Papercut Studio.
Supports:
- .mp4 export via zero-temp-file FFmpeg rawvideo pipe with --audio-fit (pad|trim|shortest)
- Compact .gif animated export using shared adaptive palette quantization (no FFmpeg required)
- .png single poster frame export (--frame <seconds>)
- PNG frame sequence export (--out frames_dir/)
- --workers N bounded-memory parallel multi-core rendering across CPU cores
- --proxy 0.5 for fast low-RAM iteration on CPU-only laptops
- --cue-sheet cues.json for staggered paper-crinkle/shutter SFX spotting
- --doctor environment check
"""

from __future__ import annotations

import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # Pillow missing: --doctor must still run and report it.
    Image = None

try:
    from papercut_engine import PapercutRenderer
    from validate_storyboard import validate_storyboard
except ImportError:  # Engine imports Pillow at module level; defer the failure.
    PapercutRenderer = None
    validate_storyboard = None

_WORKER_RENDERER: PapercutRenderer | None = None
_WORKER_SAFEZONE: bool = False


def _init_worker(storyboard: dict, storyboard_dir_str: str, proxy_scale: float, show_safezone: bool):
    global _WORKER_RENDERER, _WORKER_SAFEZONE
    _WORKER_RENDERER = PapercutRenderer(storyboard, storyboard_dir=Path(storyboard_dir_str), proxy_scale=proxy_scale)
    _WORKER_SAFEZONE = show_safezone


def _render_chunk_bytes(frame_indices: list[int]) -> list[tuple[int, bytes]]:
    assert _WORKER_RENDERER is not None
    out = []
    for idx in frame_indices:
        img = _WORKER_RENDERER.render_frame(idx, show_safezone=_WORKER_SAFEZONE)
        out.append((idx, img.tobytes()))
    return out


def build_scene_aligned_chunks(renderer: PapercutRenderer, workers: int, max_chunk_frames: int | None = None) -> list[list[int]]:
    """
    Partition frames contiguously along scene boundaries while capping IPC memory
    per chunk (<= 6 frames at 1080p ~36 MB/chunk, <= 16 frames at proxy resolution).
    """
    if max_chunk_frames is None:
        frame_bytes = renderer.width * renderer.height * 3
        max_chunk_frames = max(4, min(16, int((38 * 1024 * 1024) // max(1, frame_bytes))))

    total = renderer.total_frames
    scene_buckets: list[list[int]] = [[] for _ in range(len(renderer.scene_timings))]
    for fidx in range(total):
        t = min(renderer.total_duration - 1e-6, max(0.0, fidx / renderer.fps))
        s_idx = len(renderer.scene_timings) - 1
        for i, (s_start, s_end, _) in enumerate(renderer.scene_timings):
            if s_start <= t < s_end:
                s_idx = i
                break
        scene_buckets[s_idx].append(fidx)

    chunks: list[list[int]] = []
    target_cap = max_chunk_frames
    if len(scene_buckets) < workers and total > workers * 4:
        target_cap = max(4, min(max_chunk_frames, (total + workers - 1) // workers))

    for bucket in scene_buckets:
        if not bucket:
            continue
        for start in range(0, len(bucket), target_cap):
            chunks.append(bucket[start:start + target_cap])
    return chunks


def iter_rendered_frames_bytes(
    storyboard: dict,
    storyboard_dir: Path,
    proxy_scale: float,
    show_safezone: bool,
    workers: int,
    renderer: PapercutRenderer,
):
    """
    Yield (frame_idx, rgb24_bytes) in strict frame order using 1 or N CPU worker processes.
    Uses scene-aligned contiguous chunks and a tight in-flight window (n_workers chunks)
    so peak RAM stays strictly bounded even on constrained VMs and 1080x1920 renders.
    """
    total = renderer.total_frames
    if workers <= 1 or total < 16:
        for i in range(total):
            yield i, renderer.render_frame(i, show_safezone=show_safezone).tobytes()
        return

    chunks = build_scene_aligned_chunks(renderer, workers=workers)
    n_workers = min(workers, len(chunks))
    if n_workers <= 1:
        for i in range(total):
            yield i, renderer.render_frame(i, show_safezone=show_safezone).tobytes()
        return

    max_in_flight = n_workers

    with ProcessPoolExecutor(
        max_workers=n_workers,
        initializer=_init_worker,
        initargs=(storyboard, str(storyboard_dir), proxy_scale, show_safezone),
    ) as pool:
        pending = deque()
        chunk_iter = iter(chunks)

        for _ in range(min(max_in_flight, len(chunks))):
            pending.append(pool.submit(_render_chunk_bytes, next(chunk_iter)))

        while pending:
            fut = pending.popleft()
            chunk_result = fut.result()
            try:
                nxt_chunk = next(chunk_iter)
                pending.append(pool.submit(_render_chunk_bytes, nxt_chunk))
            except StopIteration:
                pass
            for idx, raw_bytes in chunk_result:
                yield idx, raw_bytes


def stream_frames_to_ffmpeg(proc, frames) -> tuple[int, str]:
    """Write rendered frames to FFmpeg's stdin while draining its stderr.

    Returns (returncode, stderr_text). A pipe error that means FFmpeg has
    already exited — EPIPE on POSIX, EINVAL on Windows — stops the write
    loop so FFmpeg's own stderr can be reported by the caller. Any other
    failure, including the frame generator raising mid-render, still runs
    the cleanup in `finally` (close stdin, terminate if still running,
    wait, join the drain thread, close stderr) before propagating, so no
    orphaned FFmpeg process is left behind.
    """
    stderr_chunks: list[bytes] = []

    def _drain_stderr():
        # Drain stderr concurrently so FFmpeg can never block on a full
        # pipe buffer while frames are still being written to stdin.
        while True:
            chunk = proc.stderr.read(65536)
            if not chunk:
                break
            stderr_chunks.append(chunk)

    drain = threading.Thread(target=_drain_stderr, daemon=True)
    drain.start()
    completed = False
    ret = 0
    try:
        for _, raw in frames:
            try:
                proc.stdin.write(raw)
            except OSError as exc:
                if isinstance(exc, BrokenPipeError) or exc.errno in (errno.EPIPE, errno.EINVAL):
                    break
                raise
        completed = True
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        if not completed and proc.poll() is None:
            proc.terminate()
        ret = proc.wait()
        drain.join(timeout=10)
        try:
            proc.stderr.close()
        except (OSError, ValueError):
            pass
    return ret, b"".join(stderr_chunks).decode("utf-8", errors="ignore")


def run_doctor() -> dict:
    try:
        import PIL
        pil_ver = PIL.__version__
    except ImportError:
        pil_ver = None

    ffmpeg = shutil.which("ffmpeg")
    return {
        "version": "1.0.5",
        "python": sys.version.split()[0],
        "cpu_cores": os.cpu_count() or 1,
        "pillow": pil_ver or "missing (required: `pip install Pillow`)",
        "ffmpeg": ffmpeg or "missing (optional: required for .mp4 export; .gif and .png work without FFmpeg)",
        "ready_for_gif_and_png": pil_ver is not None,
        "ready_for_mp4": bool(pil_ver and ffmpeg),
    }


def build_ffmpeg_pipe_cmd(
    width: int,
    height: int,
    fps: int,
    out_path: Path,
    duration_s: float | None = None,
    audio_path: Path | None = None,
    audio_fit: str = "pad",
    crf: int = 18,
) -> list[str]:
    """Build FFmpeg rawvideo pipe command with safe audio duration handling."""
    cmd = [
        "ffmpeg", "-y",
        "-loglevel", "error",
        "-nostats",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "-",
    ]
    if audio_path is not None:
        cmd.extend(["-i", str(audio_path)])
        # Pin stream selection so an MP3's embedded cover art (a video
        # stream) can never be picked up instead of the piped video.
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])

    cmd.extend([
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", str(crf),
        "-pix_fmt", "yuv420p",
    ])

    if audio_path is not None:
        if audio_fit == "pad":
            cmd.extend(["-af", "apad", "-c:a", "aac", "-b:a", "192k"])
            if duration_s is not None and duration_s > 0:
                cmd.extend(["-t", f"{duration_s:.3f}"])
            else:
                cmd.append("-shortest")
        elif audio_fit == "trim":
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
            if duration_s is not None and duration_s > 0:
                cmd.extend(["-t", f"{duration_s:.3f}"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])

    cmd.extend(["-movflags", "+faststart", str(out_path)])
    return cmd


def save_compact_gif(frame_iter, out_path: Path, fps: int, colors: int = 64, dither: bool = False,
                     size: tuple[int, int] | None = None, total_frames: int | None = None):
    """Save a compact animated GIF with a shared adaptive palette, streaming frames.

    Accepts an iterator of (frame_idx, rgb24_bytes) as produced by
    iter_rendered_frames_bytes(). Frames are spooled to a temporary file on
    disk and quantized one at a time, so peak RAM stays bounded (a handful
    of palette-sample frames plus one working frame) at any resolution.
    """
    if Image is None:
        raise RuntimeError("Pillow is required for GIF export.")
    colors = max(16, min(256, int(colors)))

    if isinstance(frame_iter, list) and frame_iter and hasattr(frame_iter[0], "tobytes"):
        size = frame_iter[0].size
        total_frames = len(frame_iter)
        frame_iter = ((i, fr.tobytes()) for i, fr in enumerate(frame_iter))
    if size is None:
        raise ValueError("save_compact_gif requires the frame size when streaming frames.")
    w, h = size
    frame_len = w * h * 3

    if total_frames:
        sample_indices = {min(total_frames - 1, int(round(i * (total_frames - 1) / max(1, min(3, total_frames - 1)))))
                          for i in range(min(4, total_frames))}
    else:
        sample_indices = set()
    samples: dict[int, bytes] = {}
    count = 0

    with tempfile.TemporaryFile() as spool:
        for idx, raw in frame_iter:
            if len(raw) != frame_len:
                raise ValueError(f"Frame {idx} has {len(raw)} bytes, expected {frame_len} for {w}x{h} RGB.")
            spool.write(raw)
            if idx in sample_indices or count == 0:
                samples[idx] = raw
            count += 1
        if count == 0:
            raise ValueError("Cannot save GIF with zero frames.")

        atlas = Image.new("RGB", (w * len(samples), h))
        for k, idx in enumerate(sorted(samples)):
            atlas.paste(Image.frombytes("RGB", (w, h), samples[idx]), (k * w, 0))
        shared_palette = atlas.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
        dither_mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE

        def quantized_frames():
            spool.seek(0)
            for _ in range(count):
                raw = spool.read(frame_len)
                yield Image.frombytes("RGB", (w, h), raw).quantize(palette=shared_palette, dither=dither_mode)

        gen = quantized_frames()
        first = next(gen)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        frame_ms = max(20, int(round(1000 / max(1, fps))))
        first.save(
            out_path,
            save_all=True,
            append_images=gen,
            duration=frame_ms,
            loop=0,
            optimize=True,
        )


def main():
    parser = argparse.ArgumentParser(description="Render a Papercut Studio stop-motion paper collage video.")
    parser.add_argument("storyboard", nargs="?", help="Path to storyboard JSON file")
    parser.add_argument("--out", "-o", help="Output path: .mp4, .gif, .png (with --frame), or directory for PNG sequence")
    parser.add_argument("--proxy", type=float, default=1.0, help="Resolution scale factor, e.g., 0.5 for fast preview (default: 1.0)")
    parser.add_argument("--workers", "-j", type=int, default=1, help="Number of parallel CPU worker processes (default: 1; try 2-4 for long videos)")
    parser.add_argument("--frame", type=float, default=None, help="Render a single frame at timestamp (seconds) as PNG")
    parser.add_argument("--audio", help="Optional audio file (.mp3/.wav/.aac) to mux into .mp4 output")
    parser.add_argument("--audio-fit", choices=["pad", "trim", "shortest"], default="pad",
                        help="How to align audio duration to video length: pad (default), trim, or shortest")
    parser.add_argument("--gif-colors", type=int, default=64, help="Shared palette size for compact .gif export (16-256, default: 64)")
    parser.add_argument("--gif-dither", action="store_true", help="Enable Floyd-Steinberg dithering for .gif export (larger files)")
    parser.add_argument("--crf", type=int, default=18, help="FFmpeg H.264 CRF quality (default: 18)")
    parser.add_argument("--show-safezone", action="store_true", help="Overlay safe-zone / canvas-bounds guide")
    parser.add_argument("--cue-sheet", metavar="OUT_JSON", help="Export timestamped SFX spotting cue sheet JSON")
    parser.add_argument("--skip-validate", action="store_true", help="Skip pre-render validation checks")
    parser.add_argument("--doctor", action="store_true", help="Check local dependencies (Python, Pillow, FFmpeg)")
    args = parser.parse_args()

    if args.doctor:
        info = run_doctor()
        print("# Papercut Studio Doctor")
        for k, v in info.items():
            print(f"- **{k}**: {v}")
        return

    if PapercutRenderer is None or Image is None:
        print("Error: Pillow is not installed. Run `pip install -r requirements.txt` first, "
              "then re-run with --doctor to verify your environment.", file=sys.stderr)
        sys.exit(2)

    if not args.storyboard or not args.out:
        parser.error("Provide <storyboard.json> and --out <output.mp4|.gif|.png|dir> (or run --doctor).")

    sb_path = Path(args.storyboard)
    if not sb_path.exists():
        print(f"Error: Storyboard not found: {sb_path}", file=sys.stderr)
        sys.exit(2)

    try:
        storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"Error: Could not parse storyboard JSON in {sb_path}: {exc}", file=sys.stderr)
        sys.exit(2)
    if not isinstance(storyboard, dict):
        print(f"Error: Storyboard root must be a JSON object, got {type(storyboard).__name__}: {sb_path}", file=sys.stderr)
        sys.exit(2)

    if not args.skip_validate:
        val = validate_storyboard(storyboard, storyboard_dir=sb_path.parent)
        if not val["valid"]:
            print("Storyboard validation failed with errors:", file=sys.stderr)
            for e in val["errors"]:
                print(f" - [{e['rule']}] {e['detail']}", file=sys.stderr)
            sys.exit(1)
        if val["warnings"]:
            print(f"Validation warnings ({len(val['warnings'])}):")
            for w in val["warnings"]:
                print(f" - [WARN] {w['rule']}: {w['detail']}")

    out_path = Path(args.out)
    out_suffix = out_path.suffix.lower()
    # Validate the output target before rendering anything: the single-frame
    # branch below used to run before the unsupported-extension check, so
    # `--out poster.webm --frame 1` reached Pillow and died with a raw
    # "unknown file extension" ValueError instead of this clean error.
    if args.frame is not None and out_suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        print(f"Error: --frame renders a single still image, so --out must be an image file "
              f"(.png, .jpg, .jpeg, .webp); got '{out_path.suffix or '(no extension)'}'. "
              "Drop --frame for video, GIF, or PNG-sequence output.", file=sys.stderr)
        sys.exit(2)
    if out_suffix and out_suffix not in {".mp4", ".mov", ".mkv", ".gif", ".png", ".jpg", ".jpeg", ".webp"}:
        print(f"Error: Unsupported output extension '{out_path.suffix}'. Supported outputs: "
              ".mp4, .mov, .mkv (video), .gif (animation), .png/.jpg/.jpeg/.webp (single frame, see --frame), "
              "or a path without an extension for a PNG frame sequence directory.", file=sys.stderr)
        sys.exit(2)

    t0 = time.time()
    renderer = PapercutRenderer(storyboard, storyboard_dir=sb_path.parent, proxy_scale=args.proxy)
    workers = max(1, int(args.workers))

    if args.cue_sheet:
        cs_path = Path(args.cue_sheet)
        cs_path.parent.mkdir(parents=True, exist_ok=True)
        cues = renderer.export_cue_sheet()
        cs_path.write_text(json.dumps({"fps": renderer.fps, "duration_s": renderer.total_duration, "cues": cues}, indent=2), encoding="utf-8")
        print(f"SFX cue sheet exported ({len(cues)} cues): {cs_path}")

    if args.frame is not None or out_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        ts = args.frame if args.frame is not None else min(1.0, renderer.total_duration * 0.5)
        fidx = max(0, min(renderer.total_frames - 1, int(round(ts * renderer.fps))))
        img = renderer.render_frame(fidx, show_safezone=args.show_safezone)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path)
        print(f"Rendered frame #{fidx} (t={ts:.2f}s) -> {out_path} ({renderer.width}x{renderer.height}) in {time.time() - t0:.2f}s")
        return

    if out_path.suffix.lower() == ".gif":
        save_compact_gif(
            iter_rendered_frames_bytes(storyboard, sb_path.parent, args.proxy, args.show_safezone, workers, renderer),
            out_path, fps=renderer.fps, colors=args.gif_colors, dither=args.gif_dither,
            size=(renderer.width, renderer.height), total_frames=renderer.total_frames,
        )
        size_kb = out_path.stat().st_size / 1024.0
        print(f"Rendered compact GIF ({renderer.total_frames} frames @ {renderer.fps}fps, {renderer.width}x{renderer.height}, "
              f"workers={workers}, {size_kb:.1f} KB) -> {out_path} in {time.time() - t0:.2f}s")
        return

    if out_path.suffix.lower() in {".mp4", ".mov", ".mkv"}:
        if not shutil.which("ffmpeg"):
            print("Error: FFmpeg is not installed on PATH. Install FFmpeg for .mp4 export, or render to .gif / PNG sequence.", file=sys.stderr)
            sys.exit(2)
        audio_p = Path(args.audio) if args.audio else None
        if audio_p and not audio_p.exists():
            print(f"Error: Audio file not found: {audio_p}", file=sys.stderr)
            sys.exit(2)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = build_ffmpeg_pipe_cmd(
            renderer.width, renderer.height, renderer.fps, out_path,
            duration_s=renderer.total_duration, audio_path=audio_p, audio_fit=args.audio_fit, crf=args.crf,
        )
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        assert proc.stderr is not None
        ret, stderr_out = stream_frames_to_ffmpeg(
            proc,
            iter_rendered_frames_bytes(storyboard, sb_path.parent, args.proxy, args.show_safezone, workers, renderer),
        )
        if ret != 0:
            print(f"FFmpeg failed (exit {ret}):\n{stderr_out[-800:]}", file=sys.stderr)
            sys.exit(ret)
        print(f"Rendered MP4 ({renderer.total_frames} frames @ {renderer.fps}fps, {renderer.width}x{renderer.height}, "
              f"workers={workers}) -> {out_path} in {time.time() - t0:.2f}s")
        return

    if out_path.suffix:
        # Anything reaching here has an extension that is not a supported
        # single-file format (.mp4/.mov/.mkv/.gif/image). Refuse loudly
        # instead of silently treating e.g. "out.webm" as a PNG sequence
        # directory name.
        print(f"Error: Unsupported output extension '{out_path.suffix}'. Supported outputs: "
              ".mp4, .mov, .mkv (video), .gif (animation), .png/.jpg/.jpeg/.webp (single frame, see --frame), "
              "or a path without an extension for a PNG frame sequence directory.", file=sys.stderr)
        sys.exit(2)

    out_path.mkdir(parents=True, exist_ok=True)
    for idx, raw in iter_rendered_frames_bytes(storyboard, sb_path.parent, args.proxy, args.show_safezone, workers, renderer):
        Image.frombytes("RGB", (renderer.width, renderer.height), raw).save(out_path / f"frame_{idx:05d}.png")
    print(f"Rendered {renderer.total_frames} PNG frames (workers={workers}) -> {out_path}/ ({renderer.width}x{renderer.height}) in {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
