"""Offline unit tests for optional Manim animation renderer."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import manim_render  # noqa: E402
import runtime_core as core  # noqa: E402


_BASIC_SCENE = '''from manim import *


class VectorDemo(Scene):
    def construct(self):
        t = Text("Demo")
        self.play(Write(t))
'''

_TEX_SCENE = '''from manim import *


class FormulaDemo(Scene):
    def construct(self):
        eq = MathTex(r"a^2 + b^2 = c^2")
        self.play(Write(eq))
'''


class ManimRenderTests(unittest.TestCase):
    def test_status_reports_shape_and_license(self):
        with patch.object(manim_render.runtime_paths, 'discover_manim_cli', return_value=None), \
             patch.object(manim_render.runtime_paths, 'discover_latex_tools', return_value={
                 'available': False, 'latex': None, 'xelatex': None, 'pdflatex': None, 'dvisvgm': None,
             }):
            rep = manim_render.cmd_status(argparse.Namespace())
        self.assertEqual(rep['status'], 'unavailable')
        self.assertFalse(rep['available'])
        self.assertFalse(rep['can_render_tex'])
        self.assertEqual(rep['license'], 'MIT')

    def test_ast_validation_catches_missing_scene_and_detects_tex(self):
        with tempfile.TemporaryDirectory(prefix='oe-manim-ast-') as tmp:
            root = Path(tmp)
            s_ok = root / 'vec.py'
            s_ok.write_text(_BASIC_SCENE, encoding='utf-8')
            meta = manim_render._inspect_scene_script(s_ok, 'VectorDemo')
            self.assertEqual(meta['scene'], 'VectorDemo')
            self.assertFalse(meta['uses_tex'])

            with self.assertRaisesRegex(ValueError, 'MissingScene'):
                manim_render._inspect_scene_script(s_ok, 'MissingScene')

            s_tex = root / 'tex.py'
            s_tex.write_text(_TEX_SCENE, encoding='utf-8')
            tex_meta = manim_render._inspect_scene_script(s_tex, 'FormulaDemo')
            self.assertTrue(tex_meta['uses_tex'])

            bad_ext = root / 'bad.txt'
            bad_ext.write_text('x', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '.py'):
                manim_render._inspect_scene_script(bad_ext, 'VectorDemo')

    def test_dry_run_transparent_and_opaque_plus_validation(self):
        with tempfile.TemporaryDirectory(prefix='oe-manim-dry-') as tmp:
            root = Path(tmp)
            s_ok = root / 'vec.py'
            s_ok.write_text(_BASIC_SCENE, encoding='utf-8')
            s_tex = root / 'tex.py'
            s_tex.write_text(_TEX_SCENE, encoding='utf-8')

            with patch.object(manim_render.runtime_paths, 'discover_manim_cli', return_value=None), \
                 patch.object(manim_render.runtime_paths, 'discover_latex_tools', return_value={
                     'available': False, 'latex': None, 'xelatex': None, 'pdflatex': None, 'dvisvgm': None,
                 }):
                rep_rgba = manim_render.cmd_render(argparse.Namespace(
                    script=str(s_ok), scene='VectorDemo', out=str(root / 'out_rgba'),
                    quality='h', width=None, height=None, fps=30.0,
                    transparent=True, bg_color=None, timeout=120, dry_run=True,
                ))
                self.assertEqual(rep_rgba['status'], 'dry_run')
                self.assertIn('-t', rep_rgba['planned_command'])
                self.assertIn('--format=mov', rep_rgba['planned_command'])
                self.assertTrue(rep_rgba['planned_output'].endswith('VectorDemo_rgba.mov'))
                self.assertEqual(rep_rgba['warnings'], [])

                rep_mp4 = manim_render.cmd_render(argparse.Namespace(
                    script=str(s_ok), scene='VectorDemo', out=str(root / 'out_mp4'),
                    quality='m', width=None, height=None, fps=60.0,
                    transparent=False, bg_color='#0B1120', timeout=120, dry_run=True,
                ))
                self.assertIn('--format=mp4', rep_mp4['planned_command'])
                self.assertIn('--background_color', rep_mp4['planned_command'])
                self.assertTrue(rep_mp4['planned_output'].endswith('VectorDemo.mp4'))

                rep_tex = manim_render.cmd_render(argparse.Namespace(
                    script=str(s_tex), scene='FormulaDemo', out=str(root / 'out_tex'),
                    quality='l', width=None, height=None, fps=30.0,
                    transparent=True, bg_color=None, timeout=120, dry_run=True,
                ))
                self.assertTrue(rep_tex['warnings'])

            # Reject bad scene identifier and bg_color with transparent=True
            with self.assertRaisesRegex(ValueError, 'Invalid scene'):
                manim_render.cmd_render(argparse.Namespace(
                    script=str(s_ok), scene='bad-scene', out=str(root / 'out_bad'),
                    quality='h', width=None, height=None, fps=30.0,
                    transparent=True, bg_color=None, timeout=120, dry_run=True,
                ))
            with self.assertRaisesRegex(ValueError, '--no-transparent'):
                manim_render.cmd_render(argparse.Namespace(
                    script=str(s_ok), scene='VectorDemo', out=str(root / 'out_bad2'),
                    quality='h', width=None, height=None, fps=30.0,
                    transparent=True, bg_color='#000000', timeout=120, dry_run=True,
                ))

    def test_mocked_live_render_transcodes_to_prores4444_and_writes_result(self):
        with tempfile.TemporaryDirectory(prefix='oe-manim-live-') as tmp:
            root = Path(tmp)
            s_ok = root / 'vec.py'
            s_ok.write_text(_BASIC_SCENE, encoding='utf-8')
            fake_cli = root / 'manim.exe'
            fake_cli.write_text('exe', encoding='utf-8')
            out_dir = root / 'out_live'

            class FakeDone:
                returncode = 0
                stdout = 'rendered'
                stderr = ''

            def fake_subprocess_run(cmd, **_kwargs):
                media_dir = Path(cmd[cmd.index('--media_dir') + 1])
                raw = media_dir / 'videos' / 'vec' / '480p15' / 'scene_raw.mov'
                raw.parent.mkdir(parents=True, exist_ok=True)
                raw.write_bytes(b'fake-raw-mov')
                return FakeDone()

            def fake_core_run(cmd, timeout=120, **_kwargs):
                dst = Path(cmd[-1])
                if dst.name == 'VectorDemo_rgba.mov':
                    dst.write_bytes(b'prores4444-rgba')
                elif dst.name == 'preview_mid.png':
                    Image.new('RGBA', (640, 360), (20, 40, 80, 255)).save(dst)
                return FakeDone()

            with patch.object(manim_render.runtime_paths, 'discover_manim_cli', return_value=fake_cli), \
                 patch.object(manim_render.runtime_paths, 'discover_latex_tools', return_value={'available': False}), \
                 patch.object(manim_render.subprocess, 'run', side_effect=fake_subprocess_run), \
                 patch.object(core, 'tool', return_value='ffmpeg'), \
                 patch.object(core, 'run', side_effect=fake_core_run), \
                 patch.object(core, 'probe', return_value={
                     'width': 640, 'height': 360, 'fps': 30.0, 'duration': 2.0,
                     'pix_fmt': 'yuva444p12le', 'has_alpha': True,
                 }):
                rep = manim_render.cmd_render(argparse.Namespace(
                    script=str(s_ok), scene='VectorDemo', out=str(out_dir),
                    quality='l', width=640, height=360, fps=30.0,
                    transparent=True, bg_color=None, timeout=120, dry_run=False,
                ))

            self.assertEqual(rep['status'], 'passed')
            self.assertEqual(rep['pix_fmt'], 'yuva444p12le')
            self.assertTrue(rep['has_alpha'])
            self.assertEqual(rep['strict_decode'], 'passed')
            self.assertTrue((out_dir / 'result.json').is_file())
            self.assertTrue((out_dir / 'preview_mid.png').is_file())
            saved = json.loads((out_dir / 'result.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['sha256'], rep['sha256'])


if __name__ == '__main__':
    unittest.main()
