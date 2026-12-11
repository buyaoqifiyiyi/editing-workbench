"""Regression tests for engine upgrades distilled from the 90s trailer showcase (V1-V13)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SCRIPTS = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(SRC), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import audit_project  # noqa: E402
import colab_sr  # noqa: E402
import hyperframes_backend as hb  # noqa: E402
import overlay_recipes  # noqa: E402
import shader_fx  # noqa: E402


class TrailerEngineUpgradeTests(unittest.TestCase):
    def test_shader_fx_mirror_uv_is_upright_in_diagonal_slice_and_suction_shake(self):
        for preset in ('diagonal_slice_shear', 'suction_shake'):
            glsl = shader_fx.TRANSITION_PRESETS[preset]['glsl']
            self.assertIn('1.0 - abs(mod(p, 2.0) - 1.0)', glsl, preset)
            self.assertNotIn('abs(fract(p * 0.5) * 2.0 - 1.0)', glsl, preset)

        with tempfile.TemporaryDirectory(prefix='oe-shader-upright-') as tmp:
            root = Path(tmp)
            h, w = 128, 160
            # Top half bright red, bottom half bright blue -> catches upside-down flip immediately
            img_a = np.zeros((h, w, 3), dtype=np.uint8)
            img_a[: h // 2, :, :] = (240, 20, 20)
            img_a[h // 2 :, :, :] = (20, 20, 240)
            img_b = np.zeros((h, w, 3), dtype=np.uint8)
            img_b[: h // 2, :, :] = (230, 40, 30)
            img_b[h // 2 :, :, :] = (30, 40, 230)
            pa = root / 'a.png'
            pb = root / 'b.png'
            Image.fromarray(img_a, mode='RGB').save(pa)
            Image.fromarray(img_b, mode='RGB').save(pb)

            for preset in ('diagonal_slice_shear', 'suction_shake'):
                out_dir = root / f'out_{preset}'
                args = type('Args', (), {
                    'from_media': str(pa),
                    'to_media': str(pb),
                    'out': str(out_dir),
                    'preset': preset,
                    'shader': None,
                    'duration': 0.5,
                    'fps': 12.0,
                    'width': w,
                    'height': h,
                    'easing': 'linear',
                    'params': None,
                })()
                rep = shader_fx.run_transition(args)
                frames, _, _, _, _, _ = shader_fx._read_media_frames(Path(rep['output']))
                for f_idx in (0, -1):
                    top_px = frames[f_idx][12, w // 2]
                    bot_px = frames[f_idx][h - 12, w // 2]
                    self.assertGreater(int(top_px[0]), int(top_px[2]) + 80, f'{preset} frame {f_idx} top flipped: {top_px}')
                    self.assertGreater(int(bot_px[2]), int(bot_px[0]) + 80, f'{preset} frame {f_idx} bottom flipped: {bot_px}')

    def test_hyperframes_opaque_rgb_preview_promotes_cleanly_to_rgba(self):
        with tempfile.TemporaryDirectory(prefix='oe-hf-rgb-') as tmp:
            root = Path(tmp)
            png_path = root / 'preview.png'
            Image.new('RGB', (320, 180), (15, 20, 25)).save(png_path)
            # Replicate the exact HyperFrames preview gate branch
            w, h = 320, 180
            converted = None
            with Image.open(png_path) as img:
                self.assertEqual(img.mode, 'RGB')
                if img.size != (w, h):
                    raise RuntimeError('unexpected size')
                if img.mode == 'RGB':
                    converted = img.convert('RGBA')
            if converted is not None:
                converted.save(png_path)
            with Image.open(png_path) as promoted:
                self.assertEqual(promoted.mode, 'RGBA')
                self.assertEqual(promoted.size, (320, 180))

            # Verify through build_overlay when CLI returns an opaque RGB snapshot PNG
            gsap = root / 'gsap.min.js'
            gsap.write_text('//gsap', encoding='utf-8')
            font = root / 'cjk.ttf'
            font.write_bytes(b'\x00\x01\x00\x00')
            snap_out_dir = root / 'out' / 'snapshots'

            class FakeResult:
                def __init__(self, stdout='{}'):
                    self.returncode = 0
                    self.stdout = stdout
                    self.stderr = ''

            def fake_run(args, *, env, timeout=180, check=True):
                if 'snapshot' in args:
                    snap_out_dir.mkdir(parents=True, exist_ok=True)
                    snap_file = snap_out_dir / 'frame-000.png'
                    Image.new('RGB', (320, 180), (12, 16, 22)).save(snap_file)
                    return FakeResult(json.dumps({'files': [str(snap_file)]}))
                return FakeResult('{"ok": true}')

            spec = {
                'name': 'opaque_rgb_card', 'duration': 0.8, 'width': 320, 'height': 180, 'fps': 24,
                'backend': 'hyperframes', 'check': False,
                'html': '<html><body style="background:#0c1016"><h1>Test</h1></body></html>',
            }
            with patch.object(hb, 'find_cli', return_value=str(root / 'cli.mjs')), \
                 patch.object(hb, '_cli_command', return_value=['node', str(root / 'cli.mjs')]), \
                 patch.object(hb, '_subprocess_env', return_value={}), \
                 patch.object(hb, '_run_hf', side_effect=fake_run), \
                 patch.object(hb.runtime_paths, 'discover_hyperframes_gsap', return_value=str(gsap)), \
                 patch.object(hb.runtime_paths, 'discover_cjk_font_file', return_value=str(font)):
                res = hb.build_overlay(spec, str(root / 'out'), draft=True, render_video=False, use_cache=False)
            with Image.open(res['preview_png']) as img_out:
                self.assertEqual(img_out.mode, 'RGBA')
                self.assertEqual(img_out.size, (320, 180))

    def test_colab_sr_env_mirrors_proxies_and_passes_devnull_stdin(self):
        with tempfile.TemporaryDirectory(prefix='oe-colab-env-') as tmp:
            cfg = Path(tmp) / 'config.env'
            cfg.write_text('HTTPS_PROXY=http://127.0.0.1:7897\n', encoding='utf-8')
            clean_env = {k: v for k, v in os.environ.items()
                         if k not in ('HTTPS_PROXY', 'HTTP_PROXY', 'https_proxy', 'http_proxy')}
            with patch.dict(os.environ, clean_env, clear=True), \
                 patch.object(colab_sr.runtime_paths, 'stock_config', return_value=cfg):
                env = colab_sr._load_env_overrides()
            self.assertEqual(env['HTTPS_PROXY'], 'http://127.0.0.1:7897')
            self.assertEqual(env['HTTP_PROXY'], 'http://127.0.0.1:7897')
            self.assertEqual(env['https_proxy'], 'http://127.0.0.1:7897')
            self.assertEqual(env['http_proxy'], 'http://127.0.0.1:7897')

            captured = {}

            def fake_subproc(cmd, **kwargs):
                captured.update(kwargs)
                return type('P', (), {'returncode': 0, 'stdout': 'ok', 'stderr': ''})()

            with patch.object(colab_sr.subprocess, 'run', side_effect=fake_subproc):
                colab_sr._run_colab('colab.exe', ['usage'], env=env)
            self.assertEqual(captured.get('stdin'), subprocess.DEVNULL)

    def test_subject_interleave_stage_headline_image_and_3_plane_parallax(self):
        self.assertIn('headline_image', overlay_recipes.RECIPE_PATH_PARAMS['subject_interleave_stage'])
        with tempfile.TemporaryDirectory(prefix='oe-interleave-') as tmp:
            root = Path(tmp)
            fg = root / 'fg.png'
            bg = root / 'bg.png'
            hl = root / 'hl.png'
            for p in (fg, bg, hl):
                Image.new('RGBA', (64, 64), (255, 255, 255, 255)).save(p)

            base_spec = {
                'name': 'interleave_compat',
                'recipe': 'subject_interleave_stage',
                'width': 1920,
                'height': 1080,
                'fps': 24,
                'duration': 3.0,
                'params': {
                    'foreground': str(fg),
                    'background': str(bg),
                    'headline': '人性的低保',
                },
            }
            compat = overlay_recipes.expand_recipe(base_spec)
            by_name_c = {layer['name']: layer for layer in compat['layers']}
            self.assertNotIn('keyframes', by_name_c['interleave_bg'])
            self.assertNotIn('keyframes', by_name_c['interleave_fg'])

            p3_spec = {
                'name': 'interleave_parallax',
                'recipe': 'subject_interleave_stage',
                'width': 1920,
                'height': 1080,
                'fps': 24,
                'duration': 3.5,
                'params': {
                    'foreground': str(fg),
                    'background': str(bg),
                    'headline_image': str(hl),
                    'parallax_depth': 0.75,
                    'ring_count': 0,
                },
            }
            expanded = overlay_recipes.expand_recipe(p3_spec)
            names = [layer['name'] for layer in expanded['layers']]
            self.assertIn('interleave_mid_headline_img', names)
            self.assertLess(names.index('interleave_bg'), names.index('interleave_mid_headline_img'))
            self.assertLess(names.index('interleave_mid_headline_img'), names.index('interleave_fg'))
            by_name = {layer['name']: layer for layer in expanded['layers']}
            for lname in ('interleave_bg', 'interleave_mid_headline_img', 'interleave_fg'):
                paths = {kf['path'] for kf in by_name[lname]['keyframes']}
                self.assertIn('transform/scale', paths, lname)
                self.assertIn('transform/position', paths, lname)

    def test_audit_duplicate_source_files_and_intentional_overlay_filtering(self):
        with tempfile.TemporaryDirectory(prefix='oe-audit-upg-') as tmp:
            root = Path(tmp)
            a = root / 'clip_a.mp4'
            b = root / 'clip_b.mp4'
            a.write_bytes(b'a')
            b.write_bytes(b'b')
            plan = {
                'main_track': 'video',
                'clips': [
                    {'path': str(a), 'start': 0.0, 'duration': 2.0, 'source_in': 0.0},
                    {'path': str(b), 'start': 2.0, 'duration': 2.0, 'source_in': 0.0},
                    {'path': str(a), 'start': 4.0, 'duration': 1.5, 'source_in': 2.5},
                ],
                'overlays': [
                    {'id': 'auto:flash_01', 'recipe': 'beat_flash', 'start': 5.0, 'duration': 0.12},
                    {'id': 'split_01', 'recipe': 'progressive_split_reveal', 'start': 10.0, 'duration': 2.0},
                ],
            }
            probes = {str(a.resolve()): {'kind': 'video'}, str(b.resolve()): {'kind': 'video'}}
            dups = audit_project._check_duplicate_source_files(plan, probes)
            self.assertEqual(len(dups), 1)
            self.assertEqual(dups[0]['name'], 'clip_a.mp4')
            self.assertEqual(dups[0]['count'], 2)

            qc = {
                'residue_frames': [
                    {'time_s': 5.05, 'score': 1.0},
                    {'time_s': 20.0, 'score': 1.0},
                ],
                'half_black_frames': [
                    {'time_s': 10.2, 'side': 'right'},
                    {'time_s': 30.0, 'side': 'left'},
                ],
            }
            filtered = audit_project._filter_intentional_overlay_residue(qc, plan)
            self.assertEqual([x['time_s'] for x in filtered['residue_frames']], [20.0])
            self.assertEqual([x['time_s'] for x in filtered['half_black_frames']], [30.0])
            self.assertEqual(len(filtered['filtered_intentional_overlays']), 2)


if __name__ == '__main__':
    unittest.main()
