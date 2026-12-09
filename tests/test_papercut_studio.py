import errno
import json
import site
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "skills/papercut-studio/scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import papercut_engine as engine
import validate_storyboard as validator
import render_papercut as cli
import srt_to_storyboard as srt_conv


class TestPapercutGeometryAndScaling(unittest.TestCase):
    def test_themes_loaded_and_hex_resolved(self):
        themes = engine.load_themes()
        self.assertIn("kraft-zine", themes)
        self.assertIn("dark-risograph", themes)
        rgba = engine.hex_to_rgba("accent_1", themes["kraft-zine"])
        self.assertEqual(len(rgba), 4)
        self.assertEqual(rgba[3], 255)

    def test_torn_polygon_is_deterministic(self):
        p1 = engine.make_torn_rect_polygon(10, 10, 200, 100, seed=99)
        p2 = engine.make_torn_rect_polygon(10, 10, 200, 100, seed=99)
        p3 = engine.make_torn_rect_polygon(10, 10, 200, 100, seed=100)
        self.assertEqual(p1, p2)
        self.assertNotEqual(p1, p3)
        self.assertGreater(len(p1), 20)

    def test_16_9_and_9_16_share_identical_unit_scale(self):
        sb_9_16 = json.loads((ROOT / "examples/reel_zine_story.json").read_text(encoding="utf-8"))
        sb_16_9 = json.loads((ROOT / "examples/wide_explainer.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(engine.PapercutRenderer(sb_9_16).scale, 1.0, places=3)
        self.assertAlmostEqual(engine.PapercutRenderer(sb_16_9).scale, 1.0, places=3)

    def test_anchor_center_vs_top_left(self):
        el_center = {"type": "torn_card", "x": 0.40, "y": 0.50, "w": 0.40, "h": 0.20, "anchor": "center"}
        el_tl = {"type": "torn_card", "x": 0.20, "y": 0.40, "w": 0.40, "h": 0.20, "anchor": "top-left"}
        b1 = validator.compute_element_bounds(el_center, 1080, 1920)
        b2 = validator.compute_element_bounds(el_tl, 1080, 1920)
        for v1, v2 in zip(b1, b2):
            self.assertAlmostEqual(v1, v2, places=4)

    def test_headline_auto_fit_prevents_horizontal_overflow(self):
        el = {
            "type": "headline_strip", "x": 0.44, "y": 0.30,
            "lines": ["INI ADALAH JUDUL SANGAT PANJANG SEKALI YANG MELEWATI BATAS KANVAS"],
            "font_size": 0.055,
        }
        m = engine.measure_headline_strip_metrics(el, 1080, 1920)
        self.assertTrue(m["auto_scaled"])
        self.assertLess(m["font_size_px"], m["base_font_size_px"])
        self.assertLessEqual(m["x2"] - m["x1"], 0.80)

    def test_highlighter_supports_rotation_and_exit(self):
        sb = {
            "width": 540, "height": 960, "fps": 12, "theme": "kraft-zine",
            "scenes": [{
                "id": "s1", "duration": 2.0,
                "elements": [{
                    "type": "highlighter", "x": 0.15, "y": 0.45, "w": 0.55, "h": 0.04,
                    "angle": 8.0, "start": 0.0, "end": 1.2, "enter": "draw", "exit": "slide_right", "exit_duration": 0.3,
                }]
            }]
        }
        r = engine.PapercutRenderer(sb)
        self.assertNotEqual(r.render_frame(6).tobytes(), r.render_frame(18).tobytes())


class TestStoryboardValidatorRegressions(unittest.TestCase):
    def test_all_demo_storyboards_validate_strictly_with_zero_warnings(self):
        for fname in ("examples/reel_zine_story.json", "examples/wide_explainer.json", "examples/mini_doc_35s.json"):
            p = ROOT / fname
            sb = json.loads(p.read_text(encoding="utf-8"))
            rep = validator.validate_storyboard(sb, storyboard_dir=p.parent)
            self.assertTrue(rep["valid"], f"{fname} failed validation: {rep['errors']}")
            self.assertEqual(rep["warnings"], [], f"{fname} has unexpected warnings: {rep['warnings']}")

    def test_validator_catches_element_to_element_opaque_overlap(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "headline_strip", "x": 0.43, "y": 0.28, "lines": ["VIDEO KOLASE", "STOP-MOTION"], "font_size": 0.040},
                {"type": "sticker_badge", "x": 0.72, "y": 0.22, "radius": 0.085, "text": "12 FPS"},
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertIn("element-overlap", [w["rule"] for w in rep["warnings"]])

        sb["scenes"][0]["elements"][1]["allow_overlap"] = True
        rep_allowed = validator.validate_storyboard(sb)
        self.assertNotIn("element-overlap", [w["rule"] for w in rep_allowed["warnings"]])

    def test_validator_ignores_non_overlapping_time_windows(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 4.0, "elements": [
                {"type": "torn_card", "x": 0.44, "y": 0.45, "w": 0.60, "h": 0.20, "text": "First card", "start": 0.0, "end": 1.8},
                {"type": "torn_card", "x": 0.44, "y": 0.45, "w": 0.60, "h": 0.20, "text": "Second card", "start": 2.0, "end": 4.0},
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertNotIn("element-overlap", [w["rule"] for w in rep["warnings"]])

    def test_validator_rejects_pixel_coordinates_as_schema_error(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "torn_card", "x": 60, "y": 1650, "w": 960, "h": 300, "text": "Wrong pixel coords"}
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertFalse(rep["valid"])
        err_rules = {e["rule"] for e in rep["errors"]}
        self.assertIn("coordinate-out-of-range", err_rules)
        self.assertIn("dimension-out-of-range", err_rules)

    def test_landscape_16_9_uses_landscape_profile_not_9x16_safezone(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "validate_storyboard.py"), str(ROOT / "examples/wide_explainer.json")],
            capture_output=True, text=True, check=True,
        )
        self.assertNotIn("9:16 safe-zone", proc.stdout)
        self.assertIn("landscape/square canvas bounds", proc.stdout)

    def test_validator_flags_unreadable_auto_shrunk_font(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "headline_strip", "x": 0.44, "y": 0.35,
                 "lines": ["SATU BARIS JUDUL YANG SUPER PANJANG SEKALI SEHINGGA AUTO FIT HARUS MENGECILKAN FONT SAMPAI TIDAK TERBACA DI LAYAR PONSEL"],
                 "font_size": 0.040}
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertIn("unreadable-font-size", [w["rule"] for w in rep["warnings"]])

    def test_validator_catches_polaroid_bottom_safezone_overflow(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "polaroid", "x": 0.44, "y": 0.65, "w": 0.60, "caption": "Too low"}
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertIn("safezone-bottom-overlap", [w["rule"] for w in rep["warnings"]])

    def test_validator_rejects_unknown_enter_exit_and_anchor(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "torn_card", "x": 0.44, "y": 0.45, "w": 0.6, "h": 0.2, "text": "Hi",
                 "enter": "fade_typo", "exit": "vanish_typo", "anchor": "bottom-right"}
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertFalse(rep["valid"])
        err_rules = {e["rule"] for e in rep["errors"]}
        self.assertIn("unknown-enter-animation", err_rules)
        self.assertIn("unknown-exit-animation", err_rules)
        self.assertIn("unknown-anchor", err_rules)

    def test_demo_storyboards_pass_strictly_with_dejavu_ubuntu_ci_fonts(self):
        """Regression test: Ubuntu/GitHub CI uses DejaVu fonts which have wider glyphs than Palatino/P052."""
        dejavu_sans = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
        dejavu_serif = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf")
        dejavu_mono = Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf")
        if not (dejavu_sans.exists() and dejavu_serif.exists() and dejavu_mono.exists()):
            self.skipTest("DejaVu bold fonts not installed on this host")

        saved_paths = dict(engine._RESOLVED_FONT_PATHS)
        try:
            engine._FONT_CACHE.clear()
            engine._RESOLVED_FONT_PATHS["sans_bold"] = str(dejavu_sans)
            engine._RESOLVED_FONT_PATHS["serif_bold"] = str(dejavu_serif)
            engine._RESOLVED_FONT_PATHS["mono_bold"] = str(dejavu_mono)
            for fname in ("examples/reel_zine_story.json", "examples/wide_explainer.json", "examples/mini_doc_35s.json"):
                p = ROOT / fname
                sb = json.loads(p.read_text(encoding="utf-8"))
                rep = validator.validate_storyboard(sb, storyboard_dir=p.parent)
                self.assertTrue(rep["valid"], f"{fname} invalid with DejaVu: {rep['errors']}")
                self.assertEqual(rep["warnings"], [], f"{fname} has DejaVu warnings: {rep['warnings']}")
        finally:
            engine._FONT_CACHE.clear()
            engine._RESOLVED_FONT_PATHS.clear()
            engine._RESOLVED_FONT_PATHS.update(saved_paths)


class TestRendererParallelCLIAndSRT(unittest.TestCase):
    def test_cue_sheet_emits_staggered_headline_strip_cues(self):
        sb = json.loads((ROOT / "examples/reel_zine_story.json").read_text(encoding="utf-8"))
        r = engine.PapercutRenderer(sb, proxy_scale=0.25)
        cues = r.export_cue_sheet()
        hook_snaps = [c for c in cues if c["scene"] == "hook_cutout" and c["suggested_sfx"] == "paper_strip_snap"]
        self.assertEqual(len(hook_snaps), 3)
        self.assertEqual([c["time_s"] for c in hook_snaps], [0.0, 0.22, 0.44])

    def test_parallel_workers_output_matches_single_worker_bit_for_bit(self):
        sb_path = ROOT / "examples/reel_zine_story.json"
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
        r = engine.PapercutRenderer(sb, storyboard_dir=sb_path.parent, proxy_scale=0.25)
        single = list(cli.iter_rendered_frames_bytes(sb, sb_path.parent, 0.25, False, 1, r))
        parallel = list(cli.iter_rendered_frames_bytes(sb, sb_path.parent, 0.25, False, 2, r))
        self.assertEqual(len(single), len(parallel))
        self.assertEqual(single[0], parallel[0])
        self.assertEqual(single[20], parallel[20])
        self.assertEqual(single[-1], parallel[-1])

    def test_ffmpeg_command_audio_fit_modes(self):
        cmd_pad = cli.build_ffmpeg_pipe_cmd(1080, 1920, 12, Path("out.mp4"), duration_s=5.2, audio_path=Path("vo.mp3"), audio_fit="pad")
        self.assertIn("apad", cmd_pad)
        self.assertIn("5.200", cmd_pad)
        self.assertNotIn("-shortest", cmd_pad)

        cmd_short = cli.build_ffmpeg_pipe_cmd(1080, 1920, 12, Path("out.mp4"), duration_s=5.2, audio_path=Path("vo.mp3"), audio_fit="shortest")
        self.assertIn("-shortest", cmd_short)

    def test_cli_renders_compact_gif_with_workers_and_poster_and_cuesheet(self):
        with tempfile.TemporaryDirectory() as td:
            out_gif = Path(td) / "preview.gif"
            out_png = Path(td) / "poster.png"
            out_cues = Path(td) / "cues.json"

            subprocess.run(
                [
                    sys.executable, str(SCRIPTS_DIR / "render_papercut.py"),
                    str(ROOT / "examples/reel_zine_story.json"),
                    "--out", str(out_gif),
                    "--proxy", "0.25",
                    "--workers", "2",
                    "--cue-sheet", str(out_cues),
                ],
                check=True, capture_output=True, text=True,
            )
            self.assertTrue(out_gif.exists())
            self.assertLess(out_gif.stat().st_size, 1_200_000)
            self.assertTrue(out_cues.exists())
            with Image.open(out_gif) as gim:
                self.assertGreater(getattr(gim, "n_frames", 1), 10)

            subprocess.run(
                [
                    sys.executable, str(SCRIPTS_DIR / "render_papercut.py"),
                    str(ROOT / "examples/reel_zine_story.json"),
                    "--frame", "1.6",
                    "--show-safezone",
                    "--proxy", "0.3",
                    "--out", str(out_png),
                ],
                check=True, capture_output=True, text=True,
            )
            self.assertTrue(out_png.exists())

    def test_css_color_names_resolve_and_invalid_colors_are_rejected(self):
        themes = engine.load_themes()
        theme = themes["kraft-zine"]
        self.assertEqual(engine.hex_to_rgba("yellow", theme), (255, 255, 0, 255))
        self.assertEqual(engine.hex_to_rgba("tomato", theme), (255, 99, 71, 255))
        self.assertEqual(engine.hex_to_rgba("indigo", theme), (75, 0, 130, 255))
        # Unresolvable colors fall back instead of raising ValueError.
        self.assertEqual(engine.hex_to_rgba("not-a-color", theme), (26, 24, 23, 255))

        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "doodle_underline", "x": 0.16, "y": 0.40, "w": 0.48, "color": "salmon"},
            ]}]
        }
        rep = validator.validate_storyboard(sb)
        self.assertTrue(rep["valid"], f"CSS color rejected: {rep['errors']}")

        sb["scenes"][0]["elements"][0]["color"] = "not-a-color"
        rep_bad = validator.validate_storyboard(sb)
        self.assertFalse(rep_bad["valid"])
        self.assertIn("invalid-color", {e["rule"] for e in rep_bad["errors"]})

    def test_srt_keeps_numeric_captions_and_preserves_timeline(self):
        srt = (
            "1\n00:00:01,500 --> 00:00:03,000\n1945\n\n"
            "2\n00:00:05,000 --> 00:00:06,000\nTahun kemerdekaan Indonesia\n"
        )
        cues = srt_conv.parse_srt(srt)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0]["text"], "1945")

        sb = srt_conv.convert_srt_to_storyboard(cues)
        # Leading silence (1.5s) becomes an intro scene; scene 1 runs until
        # the next cue starts (5.0s), so total duration matches the SRT end.
        self.assertEqual(sb["scenes"][0]["id"], "silence_intro")
        self.assertAlmostEqual(sb["scenes"][0]["duration"], 1.5)
        self.assertAlmostEqual(sb["scenes"][1]["duration"], 3.5)
        total = sum(sc["duration"] for sc in sb["scenes"])
        self.assertAlmostEqual(total, 6.0)

        # Long captions are wrapped without dropping any word.
        long_text = " ".join(f"word{i}" for i in range(30))
        lines = srt_conv.split_into_headline_lines(long_text, max_chars_per_line=15)
        self.assertEqual(" ".join(lines).split(), long_text.upper().split())

    def test_srt_to_storyboard_produces_valid_storyboard_for_35s_doc(self):
        for srt_file in ("examples/sample_narration.srt", "examples/mini_doc_35s.srt"):
            cues = srt_conv.parse_srt((ROOT / srt_file).read_text(encoding="utf-8"))
            sb = srt_conv.convert_srt_to_storyboard(cues)
            rep = validator.validate_storyboard(sb)
            self.assertTrue(rep["valid"], f"{srt_file} invalid: {rep['errors']}")
            self.assertEqual(rep["warnings"], [], f"{srt_file} warnings: {rep['warnings']}")

    def test_demo_audio_generator_creates_valid_wav(self):
        with tempfile.TemporaryDirectory() as td:
            wav_path = Path(td) / "demo.wav"
            subprocess.run(
                [
                    sys.executable, str(ROOT / "examples/generate_demo_audio.py"),
                    "--storyboard", str(ROOT / "examples/reel_zine_story.json"),
                    "--out", str(wav_path),
                ],
                check=True, capture_output=True, text=True,
            )
            self.assertTrue(wav_path.exists())
            self.assertGreater(wav_path.stat().st_size, 100_000)

    def test_settled_scene_rgb_cache_and_scene_aligned_chunks(self):
        sb = json.loads((ROOT / "examples/mini_doc_35s.json").read_text(encoding="utf-8"))
        r = engine.PapercutRenderer(sb, storyboard_dir=ROOT / "examples", proxy_scale=0.25)
        f_a = r.render_frame(24)
        f_b = r.render_frame(30)
        self.assertGreater(len(r._settled_scene_rgb_cache), 0)
        self.assertEqual(f_a.size, f_b.size)
        chunks = cli.build_scene_aligned_chunks(r, workers=4)
        flat = [idx for ch in chunks for idx in ch]
        self.assertEqual(flat, list(range(r.total_frames)))


class _FakeStdin:
    def __init__(self, exc=None):
        self.exc = exc
        self.closed = False

    def write(self, data):
        if self.exc is not None:
            raise self.exc
        return len(data)

    def close(self):
        self.closed = True


class _FakeStderr:
    def __init__(self, chunks=(b"ffmpeg boom",)):
        self._chunks = list(chunks)
        self.closed = False

    def read(self, _n):
        return self._chunks.pop(0) if self._chunks else b""

    def close(self):
        self.closed = True


class _FakeProc:
    """Minimal subprocess.Popen stand-in for stream_frames_to_ffmpeg tests."""

    def __init__(self, stdin_exc=None, ret=1):
        self.stdin = _FakeStdin(stdin_exc)
        self.stderr = _FakeStderr()
        self._ret = ret
        self._exited = False
        self.terminated = False
        self.waited = False

    def poll(self):
        return self._ret if (self._exited or self.terminated) else None

    def terminate(self):
        self.terminated = True

    def wait(self):
        self.waited = True
        self._exited = True
        return self._ret


class TestAuditRound2Regressions(unittest.TestCase):
    # M2: the SRT generator must pass its own strict validation, and
    # overlapping cues must not drift the total past the last cue's end.
    def test_srt_leading_silence_and_overlap_pass_strict_validation(self):
        cues = [
            {"start": 1.0, "end": 5.0, "text": "satu dua tiga"},
            {"start": 4.0, "end": 7.0, "text": "empat lima enam"},
            {"start": 6.0, "end": 8.0, "text": "tujuh delapan"},
        ]
        sb = srt_conv.convert_srt_to_storyboard(cues)
        self.assertEqual(sb["scenes"][0]["id"], "silence_intro")
        self.assertTrue(sb["scenes"][0]["allow_empty"])
        total = sum(sc["duration"] for sc in sb["scenes"])
        self.assertAlmostEqual(total, 8.0)

        rep = validator.validate_storyboard(sb)
        self.assertTrue(rep["valid"], f"generated storyboard invalid: {rep['errors']}")
        self.assertEqual(rep["warnings"], [], f"generated storyboard warnings: {rep['warnings']}")

        # The documented CLI flow (generate, then validate --strict) agrees.
        with tempfile.TemporaryDirectory() as td:
            sb_path = Path(td) / "storyboard.json"
            sb_path.write_text(json.dumps(sb), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "validate_storyboard.py"), str(sb_path), "--strict"],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_unmarked_empty_scene_still_warns(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 1.0, "elements": []}],
        }
        rep = validator.validate_storyboard(sb)
        self.assertIn("empty-scene", [w["rule"] for w in rep["warnings"]])

    # M3: pip install --user . places data files under site.USER_BASE, so
    # that base must be part of the themes.json search chain.
    def test_themes_candidates_include_user_base(self):
        user_candidate = Path(site.USER_BASE) / "papercut-studio" / "themes.json"
        self.assertIn(user_candidate, engine._themes_path_candidates())
        self.assertIn(user_candidate, srt_conv._themes_path_candidates())
        self.assertTrue(engine._resolve_themes_path().exists())

    # M4a: empty / non-list color lists are rejected by the validator and
    # survived by the engine instead of raising ZeroDivisionError.
    def test_validator_rejects_empty_and_nonlist_color_lists(self):
        base_el = {"type": "headline_strip", "x": 0.44, "y": 0.35, "lines": ["HALO"], "font_size": 0.04}

        def rep_for(el):
            sb = {"width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [el]}]}
            return validator.validate_storyboard(sb)

        rep_empty = rep_for(dict(base_el, colors=[]))
        self.assertFalse(rep_empty["valid"])
        self.assertIn("empty-color-list", {e["rule"] for e in rep_empty["errors"]})

        rep_str = rep_for(dict(base_el, text_colors="ink_primary"))
        self.assertFalse(rep_str["valid"])
        self.assertIn("invalid-color-list", {e["rule"] for e in rep_str["errors"]})

    def test_engine_renders_headline_with_empty_color_lists(self):
        sb = {
            "width": 540, "height": 960, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 1.0, "elements": [
                {"type": "headline_strip", "x": 0.44, "y": 0.35, "lines": ["HALO"],
                 "font_size": 0.04, "colors": [], "text_colors": []},
            ]}],
        }
        frame = engine.PapercutRenderer(sb).render_frame(0)
        self.assertEqual(frame.size, (540, 960))

    # M4b: the 9:16 safe-zone check covers the left edge and the upper
    # right (above the action rail), not only bottom/top/right-rail.
    def test_validator_flags_safezone_left_and_upper_right(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "torn_card", "x": 0.02, "y": 0.45, "w": 0.60, "h": 0.20, "text": "Too far left"},
                {"type": "sticker_badge", "x": 0.98, "y": 0.20, "radius": 0.095, "text": "OFF"},
            ]}],
        }
        rep = validator.validate_storyboard(sb)
        rules = [w["rule"] for w in rep["warnings"]]
        self.assertIn("safezone-left-overlap", rules)
        self.assertIn("safezone-right-overlap", rules)

    # M4c: photo_aspect must be positive; tiny polaroids must not crash.
    def test_photo_aspect_validated_and_engine_guards_polaroid_box(self):
        sb = {
            "width": 1080, "height": 1920, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 2.0, "elements": [
                {"type": "polaroid", "x": 0.44, "y": 0.40, "w": 0.40, "photo_aspect": 0},
            ]}],
        }
        rep = validator.validate_storyboard(sb)
        self.assertFalse(rep["valid"])
        self.assertIn("invalid-photo-aspect", {e["rule"] for e in rep["errors"]})

        box = engine.compute_polaroid_box({"photo_aspect": -2.0, "w": 0.02}, 1080, 1920)
        self.assertLess(box[1], box[3])

        tiny = {
            "width": 540, "height": 960, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 1.0, "elements": [
                {"type": "polaroid", "x": 0.44, "y": 0.40, "w": 0.02, "photo_aspect": 0},
            ]}],
        }
        frame = engine.PapercutRenderer(tiny).render_frame(0)
        self.assertEqual(frame.size, (540, 960))

    # M5: Windows EINVAL and POSIX EPIPE on the FFmpeg pipe are both
    # treated as "FFmpeg exited early", surfacing its stderr and code.
    def test_ffmpeg_stream_treats_einval_and_epipe_as_early_exit(self):
        for exc in (OSError(errno.EINVAL, "Invalid argument"), BrokenPipeError(errno.EPIPE, "Broken pipe")):
            proc = _FakeProc(stdin_exc=exc, ret=1)
            ret, stderr_out = cli.stream_frames_to_ffmpeg(proc, iter([(0, b"frame")]))
            self.assertEqual(ret, 1)
            self.assertIn("ffmpeg boom", stderr_out)
            self.assertTrue(proc.stdin.closed)
            self.assertTrue(proc.waited)

    def test_ffmpeg_stream_normal_completion(self):
        proc = _FakeProc(ret=0)
        ret, _ = cli.stream_frames_to_ffmpeg(proc, iter([(0, b"a"), (1, b"b")]))
        self.assertEqual(ret, 0)
        self.assertFalse(proc.terminated)
        self.assertTrue(proc.stderr.closed)

    # M5: if frame generation itself blows up mid-render, FFmpeg is
    # terminated and waited on instead of being left orphaned.
    def test_ffmpeg_stream_cleans_up_when_frame_generator_raises(self):
        proc = _FakeProc(ret=0)

        def exploding_frames():
            yield 0, b"frame"
            raise RuntimeError("render blew up")

        with self.assertRaises(RuntimeError):
            cli.stream_frames_to_ffmpeg(proc, exploding_frames())
        self.assertTrue(proc.stdin.closed)
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.waited)
        self.assertTrue(proc.stderr.closed)


class TestAuditRound3Regressions(unittest.TestCase):
    """Round-3 external audit minors: clean SRT CLI errors, strict numeric
    schema types, doodle_circle anchor consistency, explicit output formats."""

    # Item 3: an empty .srt must fail with a clean "Error:" message and a
    # non-zero exit code — not a raw ValueError traceback.
    def test_srt_cli_empty_file_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "empty.srt"
            empty.write_text("", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "srt_to_storyboard.py"), str(empty), "-o", str(Path(td) / "out.json")],
                capture_output=True, text=True,
            )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Error:", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_srt_cli_garbage_file_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            junk = Path(td) / "junk.srt"
            junk.write_text("this is not a subtitle file\njust some prose\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "srt_to_storyboard.py"), str(junk), "-o", str(Path(td) / "out.json")],
                capture_output=True, text=True,
            )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Error:", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    # Item 4a: numeric-looking strings and booleans must be rejected as
    # schema errors instead of being silently coerced by float()/int().
    def test_validator_rejects_string_and_bool_numbers(self):
        def rules_for(sb):
            report = validator.validate_storyboard(sb)
            return {e["rule"] for e in report["errors"]}, report["valid"]

        base_scene = {"id": "s1", "duration": 2.0, "elements": []}

        rules, valid = rules_for({"width": "1080", "height": 1920, "fps": 12, "scenes": [base_scene]})
        self.assertFalse(valid)
        self.assertIn("invalid-dimensions", rules)

        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": "12", "scenes": [base_scene]})
        self.assertFalse(valid)
        self.assertIn("invalid-fps", rules)

        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": 12,
                                  "scenes": [{"id": "s1", "duration": "2.0", "elements": []}]})
        self.assertFalse(valid)
        self.assertIn("invalid-duration", rules)

        # A non-numeric duration must be a schema error, not a crash.
        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": 12,
                                  "scenes": [{"id": "s1", "duration": "abc", "elements": []}]})
        self.assertFalse(valid)
        self.assertIn("invalid-duration", rules)

        el = {"type": "torn_card", "x": "0.44", "y": 0.5, "w": 0.6, "h": 0.25, "text": "Halo dunia"}
        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": 12,
                                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [el]}]})
        self.assertFalse(valid)
        self.assertIn("invalid-coordinate-type", rules)

        el_bool = {"type": "torn_card", "x": True, "y": 0.5, "w": 0.6, "h": 0.25, "text": "Halo dunia"}
        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": 12,
                                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [el_bool]}]})
        self.assertFalse(valid)
        self.assertIn("invalid-coordinate-type", rules)

        el_time = {"type": "torn_card", "x": 0.44, "y": 0.5, "w": 0.6, "h": 0.25, "text": "Halo dunia", "start": "0.5"}
        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": 12,
                                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [el_time]}]})
        self.assertFalse(valid)
        self.assertIn("invalid-element-time", rules)

        el_aspect = {"type": "polaroid", "x": 0.44, "y": 0.5, "w": 0.5, "photo_aspect": "1.25"}
        rules, valid = rules_for({"width": 1080, "height": 1920, "fps": 12,
                                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [el_aspect]}]})
        self.assertFalse(valid)
        self.assertIn("invalid-photo-aspect", rules)

    # Item 4b: doodle_circle's anchor is fixed to "center" in the renderer,
    # so the validator must compute centered bounds regardless of any
    # "anchor" value and reject a non-center override as a schema error.
    def test_doodle_circle_anchor_is_fixed_center(self):
        el_plain = {"type": "doodle_circle", "x": 0.45, "y": 0.50, "rx": 0.20, "ry": 0.06}
        el_tl = dict(el_plain, anchor="top-left")
        b_plain = validator.compute_element_bounds(el_plain, 1080, 1920)
        b_tl = validator.compute_element_bounds(el_tl, 1080, 1920)
        self.assertEqual(b_plain, b_tl)
        # Centered: (x - rx, y - ry) .. (x + rx, y + ry)
        for got, want in zip(b_plain, (0.25, 0.44, 0.65, 0.56)):
            self.assertAlmostEqual(got, want, places=6)

        sb = {"width": 1080, "height": 1920, "fps": 12,
              "scenes": [{"id": "s1", "duration": 2.0, "elements": [el_tl]}]}
        report = validator.validate_storyboard(sb)
        self.assertFalse(report["valid"])
        self.assertIn("unsupported-anchor-override", {e["rule"] for e in report["errors"]})

        sb_ok = {"width": 1080, "height": 1920, "fps": 12,
                 "scenes": [{"id": "s1", "duration": 2.0, "elements": [dict(el_plain, anchor="center")]}]}
        self.assertTrue(validator.validate_storyboard(sb_ok)["valid"])

    # Item 5: an unknown output extension must fail loudly with an error
    # naming the supported formats, not silently become a PNG sequence dir.
    def test_render_cli_rejects_unknown_output_extension(self):
        sb = {
            "width": 270, "height": 480, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 0.5, "elements": [
                {"type": "headline_strip", "x": 0.44, "y": 0.42, "lines": ["HALO"], "font_size": 0.05},
            ]}],
        }
        with tempfile.TemporaryDirectory() as td:
            sb_path = Path(td) / "sb.json"
            sb_path.write_text(json.dumps(sb), encoding="utf-8")
            out = Path(td) / "movie.webm"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "render_papercut.py"), str(sb_path), "-o", str(out)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("Unsupported output extension", proc.stderr)
            self.assertIn(".mp4", proc.stderr)
            self.assertFalse(out.exists())


class TestAuditRound5Regressions(unittest.TestCase):
    """Round-5 external audit minors: secondary numeric fields, fixed
    anchors for all doodles, --frame extension guard, clean JSON errors."""

    # Item 2: secondary numeric fields (stroke_width, curve/curve_y,
    # max_width) must be schema errors — never a validator crash, and
    # never a silent float() coercion of a numeric string.
    def test_validator_rejects_secondary_numeric_fields(self):
        def rules_for(el):
            sb = {"width": 1080, "height": 1920, "fps": 12,
                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [el]}]}
            report = validator.validate_storyboard(sb)
            return {e["rule"] for e in report["errors"]}, report["valid"]

        underline = {"type": "doodle_underline", "x": 0.14, "y": 0.40, "w": 0.55}
        for bad in ("6", "abc", True):
            rules, valid = rules_for(dict(underline, stroke_width=bad))
            self.assertFalse(valid, f"stroke_width={bad!r}")
            self.assertIn("invalid-numeric-field", rules)
        rules, valid = rules_for(dict(underline, stroke_width=8))
        self.assertTrue(valid)
        # Explicit null means "use the default", as elsewhere in the
        # schema (end, bg_override) — it must not crash and is not an error.
        rules, valid = rules_for(dict(underline, stroke_width=None))
        self.assertTrue(valid)

        arrow = {"type": "doodle_arrow", "x1": 0.28, "y1": 0.36, "x2": 0.48, "y2": 0.46}
        for field in ("curve", "curve_y"):
            rules, valid = rules_for(dict(arrow, **{field: "x"}))
            self.assertFalse(valid, f"{field}='x'")
            self.assertIn("invalid-numeric-field", rules)
            rules, valid = rules_for(dict(arrow, **{field: None}))
            self.assertTrue(valid, f"{field}=None")
        rules, valid = rules_for(dict(arrow, curve=-0.03, curve_y=0.02))
        self.assertTrue(valid)

        headline = {"type": "headline_strip", "x": 0.44, "y": 0.25, "lines": ["HALO"]}
        rules, valid = rules_for(dict(headline, max_width="wide"))
        self.assertFalse(valid)
        self.assertIn("invalid-numeric-field", rules)
        rules, valid = rules_for(dict(headline, max_width=0.7))
        self.assertTrue(valid)
        rules, valid = rules_for(dict(headline, max_width=None))
        self.assertTrue(valid)

    def test_bounds_and_metrics_fall_back_instead_of_crashing(self):
        # compute_element_bounds must not raise on mistyped secondary
        # fields; it falls back to the documented defaults.
        bad_underline = {"type": "doodle_underline", "x": 0.14, "y": 0.40, "w": 0.55, "stroke_width": None}
        good_underline = {"type": "doodle_underline", "x": 0.14, "y": 0.40, "w": 0.55}
        self.assertEqual(
            validator.compute_element_bounds(bad_underline, 1080, 1920),
            validator.compute_element_bounds(good_underline, 1080, 1920),
        )
        bad_arrow = {"type": "doodle_arrow", "x1": 0.28, "y1": 0.36, "x2": 0.48, "y2": 0.46, "curve": "x", "curve_y": None}
        good_arrow = {"type": "doodle_arrow", "x1": 0.28, "y1": 0.36, "x2": 0.48, "y2": 0.46}
        self.assertEqual(
            validator.compute_element_bounds(bad_arrow, 1080, 1920),
            validator.compute_element_bounds(good_arrow, 1080, 1920),
        )
        # The engine metrics path (used by the renderer, incl. with
        # --skip-validate) falls back the same way.
        bad_headline = {"type": "headline_strip", "lines": ["HALO"], "max_width": "wide", "font_size": None}
        good_headline = {"type": "headline_strip", "lines": ["HALO"]}
        m_bad = engine.measure_headline_strip_metrics(bad_headline, 1080, 1920)
        m_good = engine.measure_headline_strip_metrics(good_headline, 1080, 1920)
        self.assertEqual(m_bad["max_width_ratio"], m_good["max_width_ratio"])
        self.assertEqual(m_bad["font_size_px"], m_good["font_size_px"])

    # Item 3: doodle_underline and doodle_arrow anchors are fixed too —
    # bounds ignore any override and a non-default override is an error.
    def test_doodle_underline_and_arrow_anchor_fixed(self):
        underline = {"type": "doodle_underline", "x": 0.14, "y": 0.40, "w": 0.55}
        arrow = {"type": "doodle_arrow", "x1": 0.28, "y1": 0.36, "x2": 0.48, "y2": 0.46}
        for base in (underline, arrow):
            plain = validator.compute_element_bounds(base, 1080, 1920)
            overridden = validator.compute_element_bounds(dict(base, anchor="center"), 1080, 1920)
            self.assertEqual(plain, overridden)

            sb = {"width": 1080, "height": 1920, "fps": 12,
                  "scenes": [{"id": "s1", "duration": 2.0, "elements": [dict(base, anchor="center")]}]}
            report = validator.validate_storyboard(sb)
            self.assertFalse(report["valid"])
            self.assertIn("unsupported-anchor-override", {e["rule"] for e in report["errors"]})

            sb_ok = {"width": 1080, "height": 1920, "fps": 12,
                     "scenes": [{"id": "s1", "duration": 2.0, "elements": [dict(base, anchor="top-left")]}]}
            self.assertTrue(validator.validate_storyboard(sb_ok)["valid"])

    # Item 4: --frame must not bypass the output-extension guard.
    def test_render_cli_frame_rejects_non_image_extension(self):
        sb = {
            "width": 270, "height": 480, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 0.5, "elements": [
                {"type": "headline_strip", "x": 0.44, "y": 0.42, "lines": ["HALO"], "font_size": 0.05},
            ]}],
        }
        with tempfile.TemporaryDirectory() as td:
            sb_path = Path(td) / "sb.json"
            sb_path.write_text(json.dumps(sb), encoding="utf-8")
            for out_name in ("poster.webm", "movie.mp4"):
                out = Path(td) / out_name
                proc = subprocess.run(
                    [sys.executable, str(SCRIPTS_DIR / "render_papercut.py"), str(sb_path),
                     "-o", str(out), "--frame", "0.1"],
                    capture_output=True, text=True,
                )
                self.assertEqual(proc.returncode, 2, out_name)
                self.assertIn("Error:", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertFalse(out.exists())

    # Round-6 closing audit: the validator accepts explicit null on the
    # secondary doodle fields ("use the default"), so the renderer must
    # honour the same contract — _draw_element reads them via _num_field,
    # never a raw float(el.get(...)) that crashes on None.
    def test_render_frame_accepts_null_doodle_secondary_fields(self):
        sb = {
            "width": 270, "height": 480, "fps": 12, "theme": "kraft-zine",
            "scenes": [{"id": "s1", "duration": 0.5, "elements": [
                {"type": "doodle_arrow", "x1": 0.66, "y1": 0.54, "x2": 0.54, "y2": 0.45,
                 "color": "accent_2", "stroke_width": None, "curve": None, "curve_y": None,
                 "start": 0.0, "enter": "draw"},
                {"type": "doodle_underline", "x": 0.18, "y": 0.685, "w": 0.5,
                 "color": "accent_1", "stroke_width": None, "start": 0.0, "enter": "draw"},
            ]}],
        }
        with tempfile.TemporaryDirectory() as td:
            sb_path = Path(td) / "sb.json"
            sb_path.write_text(json.dumps(sb), encoding="utf-8")
            out = Path(td) / "frame.png"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "render_papercut.py"), str(sb_path),
                 "-o", str(out), "--frame", "0.1"],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertTrue(out.exists())

    # Item 5: malformed storyboard JSON (and a non-object root) must fail
    # cleanly with Error + exit 2 in both CLIs, like the SRT path.
    def test_clis_reject_malformed_storyboard_json_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad.json"
            bad.write_text("{not valid json", encoding="utf-8")
            non_dict = Path(td) / "list.json"
            non_dict.write_text("[1, 2, 3]", encoding="utf-8")
            out = Path(td) / "out.png"
            for target in (bad, non_dict):
                for cmd in (
                    [sys.executable, str(SCRIPTS_DIR / "validate_storyboard.py"), str(target)],
                    [sys.executable, str(SCRIPTS_DIR / "render_papercut.py"), str(target), "-o", str(out)],
                ):
                    proc = subprocess.run(cmd, capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 2, cmd)
                    self.assertIn("Error:", proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
