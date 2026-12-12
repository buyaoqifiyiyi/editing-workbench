"""End-to-end tests for style_profiles, shader-fx chains, composite EffectCraft recipes, and slimmed routing docs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)
from openedit_engine.api import RUNTIME, operation_schemas, read_guide  # noqa: E402

SCRIPTS = str(RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import audit_project  # noqa: E402
import effectcraft_backend  # noqa: E402
import motion_curves  # noqa: E402
import overlay_recipes  # noqa: E402
import runtime_core as core  # noqa: E402
import shader_fx  # noqa: E402
import style_profiles  # noqa: E402


def _make_clip(path, color_hex='#2563EB', width=320, height=180, duration=1.5, fps=25):
    subprocess.run([
        'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'color=c={color_hex}:s={width}x{height}:r={fps}:d={duration}',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path),
    ], check=True)


def _make_wav(path, duration=3.0, sr=48000):
    subprocess.run([
        'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate={sr}:duration={duration}',
        '-ac', '2', '-c:a', 'pcm_s16le', str(path),
    ], check=True)


def _make_rgba_cutout(path, w=640, h=360):
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    # Centered opaque teal column representing a subject silhouette
    x0, x1 = w // 2 - w // 10, w // 2 + w // 10
    y0, y1 = h // 6, h - h // 10
    arr[y0:y1, x0:x1] = [56, 189, 248, 255]
    Image.fromarray(arr, 'RGBA').save(path)


class KnowledgeCodeCapabilitiesTests(unittest.TestCase):
    def test_style_profiles_scaffold_and_audit_qc(self):
        profiles = style_profiles.list_profiles()
        self.assertEqual(
            set(profiles),
            {
                'anime_mix', 'lyrical_mv', 'vlog', 'explainer_vertical', 'explainer_horizontal',
                'commercial', 'product_promo', 'corporate_promo', 'short_drama', 'documentary',
            },
        )
        cfg = style_profiles.get_profile('lyrical_mv')
        self.assertIn('filmstrip_reel', cfg['forbidden_recipes'])
        with tempfile.TemporaryDirectory(prefix='oe-style-') as tmp:
            root = Path(tmp)
            c1 = root / 'c1.mp4'
            c2 = root / 'c2.mp4'
            c3 = root / 'c3.mp4'
            bgm = root / 'bgm.wav'
            _make_clip(c1, '#EF4444', width=720, height=1280, duration=2.5)
            _make_clip(c2, '#10B981', width=720, height=1280, duration=2.5)
            _make_clip(c3, '#3B82F6', width=720, height=1280, duration=2.5)
            _make_wav(bgm, duration=9.0)

            vlog_plan_path = root / 'vlog_plan.json'
            sc = style_profiles.scaffold_plan('vlog', [c1, c2, c3], vlog_plan_path, audio=bgm, clip_duration=2.0)
            self.assertEqual(sc['status'], 'passed')
            self.assertEqual(sc['profile'], 'vlog')

            rep_vlog_ok = audit_project.run_audit(SimpleNamespace(
                plan=str(vlog_plan_path), export=None, build_dir=None, beats=None, preset='podcast',
                profile='vlog', contact_sheet=False, visual_qc=False, motion_review=False,
                review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_vlog_ok'),
            ))
            pqc_ok = rep_vlog_ok['editorial_qc']['profile_qc']
            self.assertTrue(pqc_ok['pass_profile_qc'], pqc_ok)

            # Force a vlog violation (0s loud music open) and a lyrical_mv forbidden recipe violation
            bad_plan = core.read_json(vlog_plan_path)
            bad_plan['audio'][0]['start'] = 0.0
            bad_vlog_path = root / 'bad_vlog.json'
            core.write_json(bad_vlog_path, bad_plan)
            rep_vlog_bad = audit_project.run_audit(SimpleNamespace(
                plan=str(bad_vlog_path), export=None, build_dir=None, beats=None, preset=None,
                profile='vlog', contact_sheet=False, visual_qc=False, motion_review=False,
                review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_vlog_bad'),
            ))
            self.assertFalse(rep_vlog_bad['editorial_qc']['profile_qc']['pass_profile_qc'])
            rules = {v['rule'] for v in rep_vlog_bad['editorial_qc']['profile_qc']['violations']}
            self.assertIn('delayed_bgm_open', rules)

            lyrical_bad = core.read_json(vlog_plan_path)
            lyrical_bad.pop('layer_order', None)
            lyrical_bad['overlays'] = [{
                'name': 'bad_title',
                'start': 0.0,
                'duration': 1.2,
                'recipe': 'title_card',
                'params': {'title': '不应出现的标题卡'},
            }]
            lyrical_bad['clips'] = [
                {'path': str(c1), 'start': 0.0, 'duration': 0.8},
                {'path': str(c2), 'start': 0.8, 'duration': 0.8},
                {'path': str(c3), 'start': 1.6, 'duration': 0.8},
            ]
            lyrical_bad['audio'][0]['start'] = 0.0
            lyrical_bad_path = root / 'lyrical_bad.json'
            core.write_json(lyrical_bad_path, lyrical_bad)
            rep_lyrical = audit_project.run_audit(SimpleNamespace(
                plan=str(lyrical_bad_path), export=None, build_dir=None, beats=None, preset=None,
                profile='lyrical_mv', contact_sheet=False, visual_qc=False, motion_review=False,
                review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_lyrical_bad'),
            ))
            lyrical_rules = {v['rule'] for v in rep_lyrical['editorial_qc']['profile_qc']['violations']}
            self.assertEqual(lyrical_rules, {'forbidden_recipes', 'min_climax_hold_s'})

            # short_drama: catches slow opening cut + 9:16 bottom UI deadzone, passes safe-zone cut
            sd_plan_path = root / 'sd_bad.json'
            _make_clip(root / 'c_long.mp4', '#F59E0B', width=720, height=1280, duration=4.5)
            core.write_json(sd_plan_path, {
                'schema_version': 2,
                'name': 'sd-bad',
                'canvas': {'width': 1080, 'height': 1920, 'fps': 30},
                'clips': [
                    {'path': str(root / 'c_long.mp4'), 'start': 0.0, 'duration': 4.2},
                    {'path': str(c2), 'start': 4.2, 'duration': 1.2},
                ],
                'captions': [{'text': '底栏挡住了', 'start': 0.2, 'duration': 1.0, 'y': -0.82}],
                'emotion_curve': [
                    {'time': 0.0, 'intensity': 3.5, 'beat': '开场'},
                    {'time': 2.0, 'intensity': 1.5, 'beat': '低谷'},
                    {'time': 4.5, 'intensity': 4.5, 'beat': '峰值'},
                ],
            })
            rep_sd = audit_project.run_audit(SimpleNamespace(
                plan=str(sd_plan_path), export=None, build_dir=None, beats=None, preset=None,
                profile='short_drama', contact_sheet=False, visual_qc=False, motion_review=False,
                review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_sd_bad'),
            ))
            sd_rules = {v['rule'] for v in rep_sd['editorial_qc']['profile_qc']['violations']}
            self.assertEqual(sd_rules, {'slow_opening_hook', 'platform_safe_zone'})

            # emotion_curve profile discipline checks
            bgm_wav = root / 'bgm_curve.wav'
            _make_wav(bgm_wav, duration=8.0)
            sd_base = {
                'schema_version': 2,
                'name': 'sd-emotion',
                'canvas': {'width': 1080, 'height': 1920, 'fps': 30},
                'clips': [
                    {'path': str(c1), 'start': 0.0, 'duration': 2.0},
                    {'path': str(c2), 'start': 2.0, 'duration': 6.0},
                ],
            }
            missing_qc = style_profiles.evaluate_plan_against_profile(sd_base, 'short_drama')
            self.assertIn('missing_emotion_curve', {v['rule'] for v in missing_qc['violations']})
            self.assertTrue(any('emotion_curve' in w for w in missing_qc['warnings']))

            flat_qc = style_profiles.evaluate_plan_against_profile({
                **sd_base,
                'emotion_curve': [
                    {'time': 0.0, 'intensity': 3.0},
                    {'time': 3.0, 'intensity': 4.0},
                    {'time': 6.0, 'intensity': 3.5},
                ],
            }, 'short_drama')
            self.assertIn('flat_emotion_curve', {v['rule'] for v in flat_qc['violations']})

            no_low_qc = style_profiles.evaluate_plan_against_profile({
                **sd_base,
                'emotion_curve': [
                    {'time': 0.0, 'intensity': 4.0},
                    {'time': 2.5, 'intensity': 5.0},
                    {'time': 6.0, 'intensity': 1.5},
                ],
            }, 'short_drama')
            self.assertIn('peak_without_preceding_low', {v['rule'] for v in no_low_qc['violations']})

            no_silence_qc = style_profiles.evaluate_plan_against_profile({
                **sd_base,
                'audio': [{'path': str(bgm_wav), 'track': 'bgm', 'start': 0.0, 'duration': 8.0}],
                'emotion_curve': [
                    {'time': 0.0, 'intensity': 3.5},
                    {'time': 4.0, 'intensity': 1.0, 'beat': '谷底'},
                    {'time': 7.0, 'intensity': 4.5, 'beat': '峰值'},
                ],
            }, 'short_drama')
            self.assertIn('no_silence_near_trough', {v['rule'] for v in no_silence_qc['violations']})

            good_curve_qc = style_profiles.evaluate_plan_against_profile({
                **sd_base,
                'audio': [
                    {'path': str(bgm_wav), 'track': 'music', 'start': 0.0, 'duration': 3.4},
                    {'path': str(bgm_wav), 'track': 'music', 'start': 4.6, 'duration': 3.4},
                ],
                'emotion_curve': [
                    {'time': 0.0, 'intensity': 3.5},
                    {'time': 4.0, 'intensity': 1.0, 'beat': '谷底静默'},
                    {'time': 7.0, 'intensity': 4.8, 'beat': '互递峰值'},
                ],
            }, 'short_drama')
            self.assertTrue(good_curve_qc['pass_profile_qc'], good_curve_qc)

            # corporate_promo (<85% hard cuts) & product_promo (uniform flat clip rhythm)
            c4 = root / 'c4.mp4'
            _make_clip(c4, '#8B5CF6', width=320, height=180, duration=2.5)
            corp_plan = {
                'schema_version': 2,
                'name': 'corp-bad',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 25},
                'clips': [
                    {'path': str(c1), 'start': 0.0, 'duration': 2.0, 'transition': {'name': 'Cross Dissolve', 'duration': 0.4}},
                    {'path': str(c2), 'start': 2.0, 'duration': 2.0, 'transition': {'name': 'Cross Dissolve', 'duration': 0.4}},
                    {'path': str(c3), 'start': 4.0, 'duration': 2.0},
                    {'path': str(c4), 'start': 6.0, 'duration': 2.0},
                ],
            }
            corp_path = root / 'corp_bad.json'
            core.write_json(corp_path, corp_plan)
            rep_corp = audit_project.run_audit(SimpleNamespace(
                plan=str(corp_path), export=None, build_dir=None, beats=None, preset=None,
                profile='corporate_promo', contact_sheet=False, visual_qc=False, motion_review=False,
                review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_corp_bad'),
            ))
            self.assertIn('low_hard_cut_ratio', {v['rule'] for v in rep_corp['editorial_qc']['profile_qc']['violations']})

            prod_qc = style_profiles.evaluate_plan_against_profile(corp_plan, 'product_promo')
            self.assertIn('flat_rhythm_contrast', {v['rule'] for v in prod_qc['violations']})

            # motion_curves: hover_hold curve & AE verified expressions
            self.assertIn('hover_hold', motion_curves.CURVE_PRESETS)
            self.assertAlmostEqual(motion_curves.eval_curve(0.5, curve='hover_hold'), 0.5, places=2)
            self.assertIn('Math.sin(time * 3.2) * 8', motion_curves.get_ae_expression('hover_float', amp=8.0))
            self.assertIn('Math.floor(linear(', motion_curves.get_ae_expression('counter_floor', v1=250.0))

            # motion_curves: tilt_drift_up|down, handheld_micro, focus_point, and opposing hand-off QC
            for dm in ('tilt_drift_up', 'tilt_drift_down', 'handheld_micro'):
                kfs_dm = motion_curves.compile_camera_motion({'drift_mode': dm, 'drift': 0.06}, 1.5)
                scales_dm = [k['value'] for k in kfs_dm if k['property'] == 'uniform_scale']
                self.assertTrue(scales_dm and all(s >= 1.0 for s in scales_dm), (dm, scales_dm))

            focus_kfs = motion_curves.compile_camera_motion(
                {'drift_mode': 'drift_push', 'drift': 0.12, 'focus_point': [0.3, 0.2]},
                1.2,
            )
            px_vals = [k['value'] for k in focus_kfs if k['property'] == 'position_x']
            py_vals = [k['value'] for k in focus_kfs if k['property'] == 'position_y']
            self.assertTrue(px_vals and px_vals[-1] < 0.0, px_vals)
            self.assertTrue(py_vals and py_vals[-1] < 0.0, py_vals)

            clash_v1 = [
                {'path': str(c1), 'start': 0.0, 'duration': 1.2, 'camera_motion': {'out_preset': 'whip_out_right'}},
                {'path': str(c2), 'start': 1.2, 'duration': 1.2, 'camera_motion': {'in_preset': 'whip_in_left', 'out_preset': 'zoom_in_launch'}},
                {'path': str(c3), 'start': 2.4, 'duration': 1.2, 'camera_motion': {'in_preset': 'zoom_snap_out'}},
            ]
            clash_qc = audit_project._analyze_connection_qc({'clips': clash_v1, 'overlays': []}, clash_v1)
            self.assertEqual(len(clash_qc['motion_direction_clashes']), 2, clash_qc)
            self.assertTrue(any('opposing camera_motion' in w for w in clash_qc['warnings']))

    def test_shader_fx_chain_presets_and_color_separation(self):
        with tempfile.TemporaryDirectory(prefix='oe-chain-') as tmp:
            root = Path(tmp)
            src = root / 'neutral.mp4'
            _make_clip(src, '#7C8594', width=320, height=180, duration=0.8, fps=25)
            means = {}
            for preset in ('warm_cinematic', 'neon_night', 'action_impact'):
                rep = shader_fx.run_chain(SimpleNamespace(
                    input=str(src), out=str(root / f'chain_{preset}'), preset=preset,
                    duration=0.8, fps=25.0, max_frames=60, params=None, bg=None, alpha=False,
                ))
                self.assertEqual(rep['status'], 'passed')
                self.assertEqual(rep['mode'], 'chain')
                self.assertEqual(len(rep['steps']), 3)
                self.assertTrue(Path(rep['output']).is_file())
                rgb = np.asarray(Image.open(rep['preview_png']).convert('RGB'), dtype=np.float64)
                means[preset] = rgb.mean(axis=(0, 1))
            # warm_cinematic should carry higher red-blue delta than neon_night
            warm_rb = float(means['warm_cinematic'][0] - means['warm_cinematic'][2])
            neon_rb = float(means['neon_night'][0] - means['neon_night'][2])
            self.assertGreater(warm_rb, neon_rb)

    def test_composite_effectcraft_recipes_validation_and_headless_render(self):
        with tempfile.TemporaryDirectory(prefix='oe-rec-comp-') as tmp:
            root = Path(tmp)
            fg = root / 'fg.png'
            bg = root / 'bg.mp4'
            c2 = root / 'c2.mp4'
            _make_rgba_cutout(fg, w=640, h=360)
            _make_clip(bg, '#1E293B', width=640, height=360, duration=1.5)
            _make_clip(c2, '#DC2626', width=640, height=360, duration=1.5)

            for bad_recipe, bad_params in (
                ('subject_interleave_stage', {}),
                ('progressive_split_reveal', {'clip_1': str(bg)}),
                ('text_video_knockout', {'video': str(bg), 'text': '   '}),
            ):
                with self.assertRaises(ValueError):
                    overlay_recipes.validate_recipe_spec({'recipe': bad_recipe, 'duration': 1.5, 'params': bad_params})

            if effectcraft_backend.find_cli() is not None:
                specs = [
                    ('subject_interleave_stage', (1280, 720), {
                        'name': 'ec_interleave', 'duration': 1.2, 'recipe': 'subject_interleave_stage',
                        'params': {
                            'foreground': str(fg), 'headline': 'BEHIND', 'kicker': 'FRONT',
                            'ring_count': 1, 'camera_motion': 'push',
                        },
                    }),
                    ('progressive_split_reveal', (1280, 720), {
                        'name': 'ec_split', 'duration': 1.4, 'recipe': 'progressive_split_reveal',
                        'params': {
                            'clip_1': str(bg), 'clip_2': str(c2), 'clip_3': str(bg),
                            'layout': 'vertical_strips', 'labels': ['01', '02', '03'],
                        },
                    }),
                    ('text_video_knockout', (1280, 720), {
                        'name': 'ec_knockout', 'duration': 1.2, 'recipe': 'text_video_knockout',
                        'params': {'video': str(c2), 'text': 'OPENEDIT', 'bg_opacity': 0.0, 'stroke_width': 2.0},
                    }),
                ]
                for idx, (rname, (w, h), spec) in enumerate(specs):
                    res = effectcraft_backend.build_overlay(
                        spec, root / f'ec_{idx}_{rname}', width=w, height=h, fps=30, render_video=False,
                    )
                    self.assertEqual(res['status'], 'passed', rname)
                    rgba = np.asarray(Image.open(res['preview_png']).convert('RGBA'))
                    self.assertGreater(int((rgba[..., 3] > 20).sum()), 300, rname)
                    if rname in ('subject_interleave_stage', 'text_video_knockout'):
                        self.assertEqual(int(rgba[0, 0, 3]), 0, f'{rname} top-left corner should stay transparent')

    def test_api_schema_and_slimmed_doc_contracts(self):
        schemas = operation_schemas()
        self.assertIn('style-profile', schemas)
        self.assertEqual(set(schemas['style-profile']['subcommands']), {'list', 'show', 'scaffold'})
        self.assertIn('chain', schemas['shader-fx']['subcommands'])
        self.assertIn('profile', schemas['audit']['params'])
        self.assertEqual(len(schemas['audit']['params']['profile']['choices']), 10)

        for name in (
            'reference/layered-reveal', 'reference/subject-graphic-interleave',
            'reference/text-in-scene', 'reference/technique-combinations',
            'reference/short-drama', 'reference/corporate-promo', 'reference/product-promo',
            'reference/green-screen', 'reference/ae-motion-craft', 'reference/camera-transitions-rhythm',
        ):
            self.assertLess(len(read_guide(name).encode('utf-8')), 5000, f'{name} should stay compact')
        course = read_guide('reference/course-techniques-openedit')
        self.assertNotIn('未在纯开源主干中内置自动管线', course)


if __name__ == '__main__':
    unittest.main()
