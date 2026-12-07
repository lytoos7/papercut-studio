import json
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


if __name__ == "__main__":
    unittest.main()
