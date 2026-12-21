"""Tests for cinema lighting, optical diffusion shaders, print 3D LUTs, and FilmCraft presets."""
import argparse
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

from openedit_engine import api  # noqa: E402
import filmcraft_backend  # noqa: E402
import motion_flow  # noqa: E402
import shader_fx  # noqa: E402


class CinemaLookdevTests(unittest.TestCase):
    def test_cinema_luts_generate_lift_and_apply_to_still(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            for preset in ('fuji_eterna_air', 'kodak_2383_d65', 'hk_wong_green_amber', 'minidv_2004_ccd', 'oriental_ink_gotham', 'knk_motivated_noir'):
                out_lut = td / f'{preset}.cube'
                info = motion_flow.generate_cube_lut(preset, out_lut, size=17)
                self.assertEqual(info['entries'], 17 ** 3)
                self.assertTrue(out_lut.is_file())
            # Fuji Eterna should lift pure black slightly toward cool cyan-slate without clipping
            arr, sz = motion_flow._load_cube_lut(td / 'fuji_eterna_air.cube')
            self.assertEqual(sz, 17)
            black_out = arr[0, 0, 0]
            self.assertGreater(float(black_out.mean()), 0.02, black_out)
            self.assertGreaterEqual(float(black_out[2]), float(black_out[0]), black_out)

            # Still applicator preserves resolution and applies measurable change
            src_img = td / 'src.png'
            grad = np.zeros((96, 128, 3), dtype=np.uint8)
            grad[:, :, 0] = np.linspace(0, 255, 128, dtype=np.uint8)
            grad[:, :, 1] = np.linspace(20, 220, 128, dtype=np.uint8)
            grad[:, :, 2] = np.linspace(10, 180, 128, dtype=np.uint8)
            Image.fromarray(grad, mode='RGB').save(src_img)
            out_img = td / 'graded.png'
            rep = motion_flow.apply_cube_lut_to_image(src_img, td / 'fuji_eterna_air.cube', out_img, strength=0.9)
            self.assertEqual((rep['width'], rep['height']), (128, 96))
            graded = np.asarray(Image.open(out_img).convert('RGB'), dtype=np.float32)
            self.assertGreater(float(np.abs(graded - grad.astype(np.float32)).mean()), 3.0)

    def test_optical_diffusion_shaders_and_chains_render_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # High-contrast synthetic split frame at 1080px height reference scale: dark left, bright window right
            src = td / 'window.png'
            img = np.zeros((360, 640, 3), dtype=np.uint8)
            img[:, :320] = (12, 14, 16)
            img[:, 320:] = (248, 246, 240)
            Image.fromarray(img, mode='RGB').save(src)

            res = {}
            for preset in ('white_mist', 'black_pro_mist', 'minidv_ccd', 'film_print_grade'):
                out_dir = td / f'fx_{preset}'
                args = argparse.Namespace(
                    input=str(src), out=str(out_dir), preset=preset, shader=None,
                    duration=0.2, fps=30.0, max_frames=1, params=None, bg=None, alpha=False,
                )
                rep = shader_fx.run_effect(args)
                self.assertEqual(rep['status'], 'passed', preset)
                self.assertEqual(rep['strict_decode'], 'passed', preset)
                self.assertEqual((rep['width'], rep['height']), (640, 360))
                res[preset] = np.asarray(Image.open(rep['preview_png']).convert('RGB'), dtype=np.float32)

            # White Mist veiling glare lifts shadows adjacent to bright windows more than Black Pro-Mist (highlight-only scatter)
            wm_adj = float(res['white_mist'][:, 310:320].mean())
            bpm_adj = float(res['black_pro_mist'][:, 310:320].mean())
            self.assertGreater(wm_adj, bpm_adj + 3.0, (wm_adj, bpm_adj))
            self.assertGreaterEqual(float(res['white_mist'][:, :160].mean()), float(res['black_pro_mist'][:, :160].mean()))

            for chain in ('japanese_eterna_air', 'vintage_minidv_memory', 'kodak_2383_cinema', 'hk_neon_melancholy', 'oriental_ink_cinema', 'knk_motivated_noir', 'wushan_hitstop_impact'):
                out_dir = td / f'ch_{chain}'
                args = argparse.Namespace(
                    input=str(src), out=str(out_dir), preset=chain,
                    duration=0.2, fps=30.0, max_frames=1, params=None, bg=None, alpha=False,
                )
                rep = shader_fx.run_chain(args)
                self.assertEqual(rep['status'], 'passed', chain)
                self.assertEqual(rep['strict_decode'], 'passed', chain)
                self.assertTrue(Path(rep['preview_png']).is_file())

    def test_filmcraft_presets_and_knowledge_guide_registered(self):
        for name in ('japanese_eterna_air', 'kodak_2383_cinema', 'hk_neon_melancholy', 'vintage_minidv_2004', 'knk_motivated_noir'):
            self.assertIn(name, filmcraft_backend.GRADING_PRESETS)
        import runtime_core
        runtime_core._validate_grading({'preset': 'knk_motivated_noir'}, 'clips[0]')
        runtime_core._validate_shader_fx(
            [{'preset': 'wushan_hitstop_impact', 'params': {'impact_flash_invert': {'at': 0.125}}}],
            Path('.'), 'clips[0].shader_fx',
        )

        gname = 'reference/cinematography-lighting-filters'
        self.assertIn(gname, api.paths()['guides'])
        text = api.read_guide(gname)
        self.assertLess(len(text.encode('utf-8')), 18000)

        for q in (
            '日系 逆光 白柔 Eterna 滤镜',
            'Black Pro-Mist Glimmerglass Halation 区别',
            '狄金斯 单一动机光源 负补光',
            'fuji_eterna_air 3D LUT',
            '有限色谱 水墨电影 哥谭滤镜 不烤胶片颗粒',
        ):
            with self.subTest(q=q):
                hits = api.search_knowledge(q, 5)['results']
                self.assertIn(gname, {r['guide'] for r in hits}, (q, hits))

    def test_audit_cube_lut_catches_zombie_lip_split_and_passes_film_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            # All 5 official cinema LUT presets should pass skin safety without zombie lip split or fried orange skin
            for preset in ('fuji_eterna_air', 'kodak_2383_d65', 'hk_wong_green_amber', 'minidv_2004_ccd', 'oriental_ink_gotham', 'knk_motivated_noir'):
                out_lut = td / f'{preset}.cube'
                motion_flow.generate_cube_lut(preset, out_lut, size=17)
                rep = motion_flow.audit_cube_lut(out_lut)
                self.assertTrue(rep['pass_qc'], (preset, rep))

            # Build synthetic Sin-City / selective-red horror LUT (desaturate skin to 0.25x, boost high-sat red lips to 1.2x)
            sz = 9
            vals = np.linspace(0.0, 1.0, sz, dtype=np.float32)
            b, g, r = np.meshgrid(vals, vals, vals, indexing='ij')
            grid = np.stack([r.ravel(), g.ravel(), b.ravel()], axis=1)
            lines = ['TITLE "Selective Red Horror Test"', f'LUT_3D_SIZE {sz}']
            orange_lines = ['TITLE "Fried Orange Test"', f'LUT_3D_SIZE {sz}']
            for rv, gv, bv in grid:
                mx, mn = max(rv, gv, bv), min(rv, gv, bv)
                sat = (mx - mn) / max(mx, 1e-6)
                y = 0.2126 * rv + 0.7152 * gv + 0.0722 * bv
                if rv > gv * 1.45 and rv > bv * 1.45 and sat > 0.38:
                    # Keep / boost red lips & crimson band
                    zr, zg, zb = np.clip(rv * 1.08, 0, 1), np.clip(gv * 0.85, 0, 1), np.clip(bv * 0.85, 0, 1)
                else:
                    # Crush human skin/background to corpse grey
                    zr = np.clip(y + (rv - y) * 0.24, 0, 1)
                    zg = np.clip(y + (gv - y) * 0.24, 0, 1)
                    zb = np.clip(y + (bv - y) * 0.24, 0, 1)
                lines.append(f'{zr:.6f} {zg:.6f} {zb:.6f}')
                or_v, og_v, ob_v = np.clip(rv + 0.22, 0, 1), np.clip(gv + 0.05, 0, 1), np.clip(bv - 0.14, 0, 1)
                orange_lines.append(f'{or_v:.6f} {og_v:.6f} {ob_v:.6f}')

            zombie_lut = td / 'zombie.cube'
            zombie_lut.write_text('\n'.join(lines) + '\n', encoding='utf-8')
            z_rep = motion_flow.audit_cube_lut(zombie_lut)
            self.assertFalse(z_rep['pass_qc'], z_rep)
            self.assertTrue(any('zombie_lip_split' in w for w in z_rep['warnings']), z_rep)

            orange_lut = td / 'orange.cube'
            orange_lut.write_text('\n'.join(orange_lines) + '\n', encoding='utf-8')
            o_rep = motion_flow.audit_cube_lut(orange_lut)
            self.assertFalse(o_rep['pass_qc'], o_rep)
            self.assertTrue(any('fried_orange_skin' in w for w in o_rep['warnings']), o_rep)


if __name__ == '__main__':
    unittest.main()
