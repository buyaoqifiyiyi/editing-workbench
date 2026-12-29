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
                'cinema_trailer', 'motion_showreel', 'theatrical_anime',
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

            # corporate_promo: web-UI typography cliche, caption stroke swallow, and mid-clip (~45%) sampling
            ui_slop_html = (
                '<style>.lbadge{left:72px;top:54px;border-radius:14px;background:rgba(20,14,14,0.62);border:1px solid #fff;}'
                '.rcard{right:72px;top:54px;}.pill{border-radius:999px;background:#C82027;}</style>'
                '<div class="lbadge"><div class="num">03</div><div>直营门店</div></div>'
                '<div class="rcard"><div>SUPPLY CHAIN STRENGTH</div><span class="pill">零加盟费</span></div>'
            )
            borderless_html = (
                '<style>.blk{right:88px;top:60px;}.seal{border:1.5px solid #F3D59B;background:rgba(130,12,18,0.34);}'
                '.hrule{height:1px;background:rgba(38,23,22,0.3);}</style>'
                '<div class="blk"><div class="seal">陳</div><div class="hrule"></div><div>零加盟费</div></div>'
            )
            slop_plan = {
                'schema_version': 2,
                'name': 'corp-ui-slop',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 30},
                'clips': [
                    {'path': str(c1), 'start': 0.0, 'duration': 4.0},
                    {'path': str(c2), 'start': 4.0, 'duration': 4.0},
                    {'path': str(c3), 'start': 8.0, 'duration': 4.0},
                    {'path': str(c4), 'start': 12.0, 'duration': 4.0},
                ],
                'overlays': [{'name': 'ui_card', 'start': 0.5, 'duration': 3.0, 'backend': 'hyperframes', 'html': ui_slop_html}],
                'captions': [{'kind': 'graphic', 'text': '描边吞白芯测试', 'start': 0.5, 'duration': 2.0, 'size': 38, 'stroke_width': 3.0}],
            }
            slop_cap_qc = audit_project._analyze_caption_qc(slop_plan)
            self.assertEqual(len(slop_cap_qc['stroke_swallow_risks']), 1)
            self.assertFalse(slop_cap_qc['pass_qc'])
            slop_pqc = style_profiles.evaluate_plan_against_profile(slop_plan, 'corporate_promo', caption_qc=slop_cap_qc)
            slop_rules = {v['rule'] for v in slop_pqc['violations']}
            self.assertIn('web_ui_typography_cliche', slop_rules)
            self.assertIn('caption_stroke_swallow', slop_rules)

            clean_plan = {
                'schema_version': 2,
                'name': 'corp-clean',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 30},
                'clips': slop_plan['clips'],
                'overlays': [{'name': 'clean_type', 'start': 0.5, 'duration': 3.0, 'backend': 'hyperframes', 'html': borderless_html}],
                'captions': [{'kind': 'graphic', 'text': '清晰粗体字幕', 'start': 0.5, 'duration': 2.0, 'font': 'Microsoft YaHei', 'bold': True, 'size': 42, 'stroke_width': 1.2}],
            }
            clean_cap_qc = audit_project._analyze_caption_qc(clean_plan)
            self.assertEqual(clean_cap_qc['stroke_swallow_risks'], [])
            clean_pqc = style_profiles.evaluate_plan_against_profile(clean_plan, 'corporate_promo', caption_qc=clean_cap_qc)
            self.assertTrue(clean_pqc['pass_profile_qc'], clean_pqc)

            # HyperFrames sub-composition scanning (data-composition-src) across corporate_promo & explainer_horizontal + profile-less audit
            sub_dir = root / 'hf_sub_slop' / 'compositions'
            sub_dir.mkdir(parents=True, exist_ok=True)
            (root / 'hf_sub_slop' / 'index.html').write_text(
                '<div id="slot" data-composition-src="compositions/scene.html"></div>',
                encoding='utf-8',
            )
            (sub_dir / 'scene.html').write_text(
                '<style>.panel{background:rgba(15,11,8,0.84);border:1px solid #C9A86A;border-radius:4px;}'
                '.card{background:rgba(24,18,14,0.94);border-left:4px solid #C9A86A;}</style>'
                '<div class="panel"><div class="card">CHINA AND CAPITALISM · PILOT<br/>结构性困局</div></div>',
                encoding='utf-8',
            )
            sub_slop_plan = {
                'schema_version': 2,
                'name': 'sub-slop',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 30},
                'clips': [
                    {'path': str(c1), 'start': 0.0, 'duration': 2.0},
                    {'path': str(c2), 'start': 2.0, 'duration': 2.0},
                ],
                'overlays': [{'name': 'hf_slop', 'start': 0.5, 'duration': 3.0, 'backend': 'hyperframes', 'html': 'hf_sub_slop/index.html'}],
                'captions': clean_plan['captions'],
            }
            sub_slop_path = root / 'sub_slop_plan.json'
            sub_slop_path.write_text(json.dumps(sub_slop_plan), encoding='utf-8')
            sub_typo = audit_project.analyze_overlay_typography_hygiene(sub_slop_plan, plan_dir=root)
            sub_kinds = {it['kind'] for it in sub_typo['web_ui_chrome_issues']}
            self.assertEqual(sub_kinds, {'rounded_border_box', 'accent_bar_card', 'cliche_eyebrow'})
            for prof in ('corporate_promo', 'explainer_horizontal'):
                pqc = style_profiles.evaluate_plan_against_profile(sub_slop_plan, prof, caption_qc=clean_cap_qc, plan_dir=root)
                self.assertIn('web_ui_typography_cliche', {v['rule'] for v in pqc['violations']})
            audit_rep_noprof = audit_project.run_audit(type('Args', (), {
                'plan': str(sub_slop_path), 'out': str(root / 'audit_sub_slop'), 'export': None, 'build_dir': None,
                'beats': None, 'preset': 'streaming', 'contact_sheet': False, 'visual_qc': False,
                'motion_review': False, 'review_sheets': False, 'review_fps': 12.0, 'inspect_frames': False,
                'dense_step': None, 'inspect_max': 24, 'font_check': None, 'sheet_frames': 16,
                'overlap_tolerance': 0.05, 'profile': None,
            })())
            self.assertEqual(audit_rep_noprof['status'], 'attention')
            self.assertTrue(any('web-UI overlay chrome' in r for r in audit_rep_noprof['attention_reasons']))

            sub_clean_dir = root / 'hf_sub_clean' / 'compositions'
            sub_clean_dir.mkdir(parents=True, exist_ok=True)
            (root / 'hf_sub_clean' / 'index.html').write_text(
                '<div id="slot" data-composition-src="compositions/scene.html"></div>',
                encoding='utf-8',
            )
            (sub_clean_dir / 'scene.html').write_text(
                '<style>.rebuke{border-left:1px solid rgba(201,168,106,0.52);padding-left:28px;}'
                '.rule{width:300px;height:1px;background:rgba(201,168,106,0.44);}</style>'
                '<div class="rebuke">「此议乃维护商人，而非维护国家之利益。」</div><div class="rule"></div>',
                encoding='utf-8',
            )
            sub_clean_plan = dict(sub_slop_plan, overlays=[{
                'name': 'hf_clean', 'start': 0.5, 'duration': 3.0, 'backend': 'hyperframes', 'html': 'hf_sub_clean/index.html',
            }])
            for prof in ('corporate_promo', 'explainer_horizontal'):
                pqc = style_profiles.evaluate_plan_against_profile(sub_clean_plan, prof, caption_qc=clean_cap_qc, plan_dir=root)
                self.assertTrue(pqc['pass_profile_qc'], pqc)

            mid_samples = audit_project._sample_export_times(slop_plan['clips'], 16.0, 12)
            self.assertGreater(mid_samples[0], 1.0)
            self.assertAlmostEqual(mid_samples[0], 1.8, delta=0.1)

            # cinema_trailer: dialogue mid-syllable cutoff gate & 4K MotionTile OOM cap
            import wave
            assert overlay_recipes._cap_motiontile_for_canvas(360, 200, 1920, 1080) == (360, 200)
            cap_220 = overlay_recipes._cap_motiontile_for_canvas(220, 220, 3840, 1600)
            cap_whip = overlay_recipes._cap_motiontile_for_canvas(360, 200, 3840, 1600)
            self.assertLessEqual((3840 * cap_220[0] / 100.0) * (1600 * cap_220[1] / 100.0), 14_950_000)
            self.assertLessEqual((3840 * cap_whip[0] / 100.0) * (1600 * cap_whip[1] / 100.0), 14_950_000)

            bad_wav = root / 'bad_dialogue.wav'
            good_wav = root / 'good_dialogue.wav'
            sr_w = 16000
            t_grid = np.arange(sr_w, dtype=np.float32) / sr_w
            tone = (0.35 * np.sin(2.0 * np.pi * 440.0 * t_grid))
            sil = np.zeros(int(0.15 * sr_w), dtype=np.float32)
            good_wave = np.concatenate([sil, tone[int(0.15 * sr_w):int(0.85 * sr_w)], sil])
            for wp, arr in ((bad_wav, tone), (good_wav, good_wave)):
                pcm16 = (np.clip(arr, -1.0, 1.0) * 32767.0).astype('<i2')
                with wave.open(str(wp), 'wb') as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(sr_w)
                    wf.writeframes(pcm16.tobytes())

            bad_dlg_plan = {
                'schema_version': 2,
                'name': 'trailer-bad-dlg',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 24},
                'clips': slop_plan['clips'],
                'audio': [{'path': str(bad_wav), 'start': 0.5, 'duration': 0.9, 'track': 'dialogue'}],
            }
            bad_dlg_qc = audit_project.analyze_dialogue_boundary_qc(bad_dlg_plan)
            self.assertFalse(bad_dlg_qc['pass_dialogue_boundary_qc'])
            tr_bad = style_profiles.evaluate_plan_against_profile(bad_dlg_plan, 'cinema_trailer', editorial_qc={'dialogue_boundary_qc': bad_dlg_qc})
            self.assertIn('dialogue_mid_syllable_cutoff', {v['rule'] for v in tr_bad['violations']})

            good_dlg_plan = {
                **bad_dlg_plan,
                'audio': [{'path': str(good_wav), 'start': 0.5, 'duration': 1.0, 'track': 'dialogue'}],
            }
            good_dlg_qc = audit_project.analyze_dialogue_boundary_qc(good_dlg_plan)
            self.assertTrue(good_dlg_qc['pass_dialogue_boundary_qc'], good_dlg_qc)
            tr_good = style_profiles.evaluate_plan_against_profile(good_dlg_plan, 'cinema_trailer', editorial_qc={'dialogue_boundary_qc': good_dlg_qc})
            self.assertNotIn('dialogue_mid_syllable_cutoff', {v['rule'] for v in tr_good['violations']})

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
                    if rname == 'text_video_knockout':
                        # c2 fill is #DC2626; applyFill=False on knockout_outline must reveal red video rather than solid white
                        red_mask = (rgba[..., 3] > 200) & (rgba[..., 0] > 160) & (rgba[..., 1] < 90)
                        self.assertGreater(int(red_mask.sum()), 300, 'knockout_outline must stay hollow (applyFill=False)')

                # velocity_cut settle_to_100: zero-pop spin/zoom ends at 100% scale & 0 deg rotation and renders cleanly
                vel_spin_spec = {
                    'name': 'ec_vel_zero_pop', 'duration': 0.34, 'recipe': 'velocity_cut',
                    'params': {'clip_a': str(bg), 'clip_b': str(c2), 'mode': 'spin_cw', 'settle_to_100': True},
                }
                vel_spin_res = effectcraft_backend.build_overlay(
                    vel_spin_spec, root / 'ec_vel_spin', width=320, height=180, fps=30, render_video=True,
                )
                self.assertEqual(vel_spin_res['status'], 'passed')
                self.assertEqual(vel_spin_res['overlay_video']['strict_decode'], 'passed')

            for zmode in ('spin_cw', 'zoom_in', 'zoom_out', 'slide_left'):
                exp_z = overlay_recipes.expand_recipe({
                    'name': f'zp_{zmode}', 'duration': 0.34, 'recipe': 'velocity_cut',
                    'params': {'clip_a': str(bg), 'clip_b': str(c2), 'mode': zmode, 'settle_to_100': True},
                })
                la, lb = exp_z['layers']
                self.assertEqual(la['scale'], [100.0, 100.0], zmode)
                b_scale_keys = next(k['keys'] for k in lb['keyframes'] if k['path'] == 'scale')
                self.assertEqual(b_scale_keys[-1]['value'], [100.0, 100.0], zmode)
                if zmode == 'spin_cw':
                    b_rot_keys = next(k['keys'] for k in lb['keyframes'] if k['path'] == 'rotation')
                    self.assertEqual(b_rot_keys[-1]['value'], 0.0)
                mt_w = la['effects'][0]['values']['outputWidth']
                if zmode in ('zoom_in', 'zoom_out'):
                    self.assertGreaterEqual(mt_w, 230)
                elif zmode == 'spin_cw':
                    self.assertGreaterEqual(mt_w, 185)

            # motion_showreel gates & updated connection_qc bridge recognition
            show_dups_plan = {
                'schema_version': 2, 'name': 'dup_show', 'canvas': {'width': 1920, 'height': 1080, 'fps': 30},
                'clips': [
                    {'path': str(bg), 'start': i * 1.2, 'duration': 1.2 if i < 4 else 2.6, 'track': 'video'}
                    for i in range(9)
                ],
                'overlays': [],
            }
            show_bad = style_profiles.evaluate_plan_against_profile(show_dups_plan, 'motion_showreel')
            bad_rules = {v['rule'] for v in show_bad['violations']}
            self.assertIn('duplicate_source_files', bad_rules)
            self.assertIn('excess_hard_cut_ratio', bad_rules)
            self.assertIn('back_half_pace_collapse', bad_rules)

            unique_srcs = []
            for ui in range(9):
                up = root / f'u_{ui}.mp4'
                _make_clip(up, '#1E293B' if ui % 2 == 0 else '#DC2626', width=320, height=180, duration=1.5)
                unique_srcs.append(up)
            good_show_plan = {
                'schema_version': 2, 'name': 'ok_show', 'canvas': {'width': 1920, 'height': 1080, 'fps': 30},
                'clips': [
                    *[{'path': str(unique_srcs[i]), 'start': round(i * 0.7, 3), 'duration': 0.7, 'track': 'video'} for i in range(9)],
                    {'path': str(bg), 'start': 1.97, 'duration': 0.26, 'track': 'trans_geo'},
                ],
                'overlays': [
                    {'name': 'w1', 'start': 0.55, 'duration': 0.30, 'recipe': 'match_cut_mask_wipe', 'params': {'clip_a': str(unique_srcs[0]), 'clip_b': str(unique_srcs[1])}},
                    {'name': 'w2', 'start': 1.10, 'duration': 0.30, 'recipe': 'progressive_split_reveal', 'params': {'clip_1': str(unique_srcs[2]), 'clip_2': str(unique_srcs[2])}},
                    {'name': 'w3', 'start': 2.65, 'duration': 0.30, 'recipe': 'whip_transition', 'params': {'clip_a': str(unique_srcs[3]), 'clip_b': str(unique_srcs[4])}},
                    {'name': 'w4', 'start': 3.35, 'duration': 0.30, 'recipe': 'velocity_cut', 'params': {'clip_a': str(unique_srcs[4]), 'clip_b': str(unique_srcs[5]), 'settle_to_100': True}},
                    {'name': 'w5', 'start': 4.05, 'duration': 0.30, 'recipe': 'wipe_transition', 'params': {'direction': 'left'}},
                    {'name': 'w6', 'start': 4.75, 'duration': 0.30, 'recipe': 'whip_transition', 'params': {'clip_a': str(unique_srcs[6]), 'clip_b': str(unique_srcs[7])}},
                ],
            }
            v1_good = [c for c in good_show_plan['clips'] if c['track'] == 'video']
            conn_good = audit_project._analyze_connection_qc(good_show_plan, v1_good)
            self.assertLessEqual(conn_good['hard_cut_ratio'], 0.25, conn_good)
            show_ok = style_profiles.evaluate_plan_against_profile(good_show_plan, 'motion_showreel', connection_qc=conn_good)
            self.assertTrue(show_ok['pass_profile_qc'], show_ok)

    def test_api_schema_and_slimmed_doc_contracts(self):
        schemas = operation_schemas()
        self.assertIn('style-profile', schemas)
        self.assertEqual(set(schemas['style-profile']['subcommands']), {'list', 'show', 'scaffold'})
        self.assertIn('chain', schemas['shader-fx']['subcommands'])
        self.assertIn('profile', schemas['audit']['params'])
        self.assertEqual(len(schemas['audit']['params']['profile']['choices']), 13)
        self.assertIn('cinema_trailer', schemas['audit']['params']['profile']['choices'])
        self.assertIn('motion_showreel', schemas['audit']['params']['profile']['choices'])
        self.assertIn('theatrical_anime', schemas['audit']['params']['profile']['choices'])

        # theatrical_anime bipolar dual-track & action_card contract
        ta_card = style_profiles.profile_action_card('theatrical_anime')
        self.assertEqual(ta_card['grading_preset'], 'knk_motivated_noir')
        self.assertTrue(ta_card['key_rules'])
        flat_ta = {
            'schema_version': 2, 'name': 'flat_ta', 'style_profile': 'theatrical_anime',
            'canvas': {'width': 1920, 'height': 1080, 'fps': 24},
            'clips': [{'path': 'c.mp4', 'start': i * 2.5, 'duration': 2.5, 'track': 'video'} for i in range(6)],
            'overlays': [],
        }
        flat_res = style_profiles.evaluate_plan_against_profile(flat_ta, 'theatrical_anime')
        self.assertIn('flat_bipolar_rhythm', {v['rule'] for v in flat_res['violations']})

        dual_ta = {
            'schema_version': 2, 'name': 'dual_ta', 'style_profile': 'theatrical_anime',
            'canvas': {'width': 1920, 'height': 1080, 'fps': 24},
            'clips': [
                {'path': 'q1.mp4', 'start': 0.0, 'duration': 7.5, 'track': 'video', 'editorial': {'track_mode': 'quiet'}},
                {'path': 'q2.mp4', 'start': 7.5, 'duration': 6.5, 'track': 'video', 'editorial': {'track_mode': 'quiet'}},
                {'path': 'a1.mp4', 'start': 14.0, 'duration': 1.4, 'track': 'video', 'editorial': {'track_mode': 'action'}},
                {'path': 'a2.mp4', 'start': 15.4, 'duration': 1.8, 'track': 'video', 'editorial': {'track_mode': 'action'}},
                {'path': 'a3.mp4', 'start': 17.2, 'duration': 1.5, 'track': 'video', 'editorial': {'track_mode': 'action'}},
                {'path': 'q3.mp4', 'start': 18.7, 'duration': 8.0, 'track': 'video', 'editorial': {'track_mode': 'quiet'}},
            ],
            'overlays': [],
        }
        dual_res = style_profiles.evaluate_plan_against_profile(dual_ta, 'theatrical_anime')
        self.assertTrue(dual_res['pass_profile_qc'], dual_res)
        bright_q = style_profiles.evaluate_plan_against_profile(
            dual_ta, 'theatrical_anime', visual_qc={'scope_summary': {'median_p50': 178.0}},
        )
        self.assertIn('washed_out_quiet_drama', {v['rule'] for v in bright_q['violations']})

        for name in (
            'reference/layered-reveal', 'reference/subject-graphic-interleave',
            'reference/text-in-scene', 'reference/technique-combinations',
            'reference/short-drama', 'reference/corporate-promo', 'reference/product-promo',
            'reference/green-screen', 'reference/ae-motion-craft', 'reference/camera-transitions-rhythm',
        ):
            self.assertLess(len(read_guide(name).encode('utf-8')), 5000, f'{name} should stay compact')
        course = read_guide('reference/course-techniques-openedit')
        self.assertNotIn('未在纯开源主干中内置自动管线', course)

    def test_action_burst_alias_uncut_guard_and_audit_attention_surfacing(self):
        with tempfile.TemporaryDirectory(prefix='oe-action-qc-') as tmp:
            root = Path(tmp)
            c1 = root / 'fight.mp4'
            _make_clip(c1, '#334155', width=1280, height=720, duration=6.5)
            plan_path = root / 'plan_uncut_action.json'
            core.write_json(plan_path, {
                'schema_version': 2,
                'name': 'uncut-action-test',
                'style_profile': 'short_drama',
                'canvas': {'width': 1280, 'height': 720, 'fps': 24},
                'clips': [
                    {'path': str(c1), 'start': 0.0, 'duration': 6.0, 'track': 'video', 'editorial': {'track_mode': 'action_burst'}},
                ],
                'emotion_curve': [
                    {'time': 0.0, 'intensity': 2.0},
                    {'time': 2.0, 'intensity': 1.5},
                    {'time': 4.0, 'intensity': 5.0},
                ],
            })
            # 1. action_burst alias works on any profile and catches uncut >4.5s fight take
            pqc = style_profiles.evaluate_plan_against_profile(core.read_json(plan_path), 'short_drama')
            self.assertIn('action_burst_under_cut', {v['rule'] for v in pqc['violations']})
            # 2. audit_project surfaces profile_qc warnings directly into attention_reasons
            rep = audit_project.run_audit(SimpleNamespace(
                plan=str(plan_path), export=None, build_dir=None, beats=None, preset=None,
                profile=None, contact_sheet=False, visual_qc=False, motion_review=False,
                review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_out'),
            ))
            self.assertEqual(rep['status'], 'attention')
            self.assertTrue(any('action_burst clip' in r for r in rep['attention_reasons']), rep['attention_reasons'])
            # 3. theatrical_anime accepts quiet_drama / action_burst aliases identically
            alias_ta = {
                'schema_version': 2, 'name': 'alias_ta', 'style_profile': 'theatrical_anime',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 24},
                'clips': [
                    {'path': 'q1.mp4', 'start': 0.0, 'duration': 7.0, 'track': 'video', 'editorial': {'track_mode': 'quiet_drama'}},
                    {'path': 'a1.mp4', 'start': 7.0, 'duration': 1.5, 'track': 'video', 'editorial': {'track_mode': 'action_burst'}},
                ],
                'overlays': [],
            }
            self.assertTrue(style_profiles.evaluate_plan_against_profile(alias_ta, 'theatrical_anime')['pass_profile_qc'])

    def test_subject_interleave_stage_positioning_and_default_audit_interleave_qc(self):
        with tempfile.TemporaryDirectory(prefix='oe-interleave-qc-') as tmp:
            root = Path(tmp)
            clip = root / 'base.mp4'
            _make_clip(clip, '#1E293B', width=320, height=180, duration=2.0)

            # 1. Validate headline_image_x / headline_image_y bounds & expansion with parallax
            fg_box = root / 'fg_box.png'
            hl_bar = root / 'hl_bar.png'
            fg_im = Image.new('RGBA', (100, 100), (220, 40, 40, 255))
            fg_im.save(fg_box)
            hl_im = Image.new('RGBA', (200, 40), (240, 220, 60, 255))
            hl_im.save(hl_bar)

            for bad_key, bad_val in (('headline_image_x', -0.05), ('headline_image_x', 1.1), ('headline_image_y', -0.1), ('headline_image_y', 1.5)):
                with self.assertRaises(ValueError):
                    overlay_recipes.validate_recipe_spec({
                        'recipe': 'subject_interleave_stage',
                        'duration': 2.0,
                        'params': {'foreground': str(fg_box), 'headline_image': str(hl_bar), bad_key: bad_val},
                    })

            exp_default = overlay_recipes.expand_recipe({
                'name': 'def_pos', 'duration': 2.0, 'width': 320, 'height': 180,
                'recipe': 'subject_interleave_stage',
                'params': {'foreground': str(fg_box), 'headline_image': str(hl_bar), 'ring_count': 0},
            })
            hl_def = next(l for l in exp_default['layers'] if l['name'] == 'interleave_mid_headline_img')
            self.assertEqual(hl_def['position'], [160.0, 90.0])

            exp_pos = overlay_recipes.expand_recipe({
                'name': 'custom_pos', 'duration': 2.0, 'width': 320, 'height': 180,
                'recipe': 'subject_interleave_stage',
                'params': {
                    'foreground': str(fg_box), 'headline_image': str(hl_bar),
                    'headline_image_x': 0.35, 'headline_image_y': 0.25,
                    'parallax_depth': 0.5, 'ring_count': 0,
                },
            })
            hl_custom = next(l for l in exp_pos['layers'] if l['name'] == 'interleave_mid_headline_img')
            self.assertEqual(hl_custom['position'], [112.0, 45.0])
            pos_kfs = next(k['keys'] for k in hl_custom['keyframes'] if k['path'] == 'transform/position')
            self.assertEqual(pos_kfs[0]['value'][1], 45.0)
            self.assertEqual(pos_kfs[1]['value'][1], 45.0)
            self.assertLess(pos_kfs[0]['value'][0], 112.0)
            self.assertGreater(pos_kfs[1]['value'][0], 112.0)

            def _run_default_audit(case_name, overlays):
                plan_path = root / f'plan_{case_name}.json'
                core.write_json(plan_path, {
                    'schema_version': 2,
                    'name': f'interleave-{case_name}',
                    'canvas': {'width': 320, 'height': 180, 'fps': 24},
                    'clips': [{'path': str(clip), 'start': 0.0, 'duration': 2.0, 'track': 'video'}],
                    'overlays': overlays,
                })
                return audit_project.run_audit(SimpleNamespace(
                    plan=str(plan_path), export=None, build_dir=None, beats=None, preset=None,
                    profile=None, contact_sheet=False, visual_qc=False, motion_review=False,
                    review_sheets=False, review_fps=12, inspect_frames=False, dense_step=None,
                    inspect_max=12, font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                    out=str(root / f'audit_{case_name}'),
                ))

            # 2. Unrelated plan: zero interference
            rep_plain = _run_default_audit('plain', [])
            iqc_plain = rep_plain['editorial_qc']['interleave_qc']
            self.assertEqual(iqc_plain['checked_overlays'], 0)
            self.assertEqual(iqc_plain['status'], 'not_applicable')
            self.assertTrue(iqc_plain['pass_interleave_qc'])
            self.assertEqual(rep_plain['status'], 'passed')

            # 3. None overlap (headline far above foreground)
            rep_none = _run_default_audit('none', [{
                'name': 'ov_none', 'start': 0.0, 'duration': 2.0, 'recipe': 'subject_interleave_stage',
                'params': {
                    'foreground': str(fg_box), 'headline_image': str(hl_bar),
                    'headline_image_y': 0.10, 'camera_motion': 'static', 'ring_count': 0,
                },
            }])
            iqc_none = rep_none['editorial_qc']['interleave_qc']
            self.assertFalse(iqc_none['pass_interleave_qc'])
            self.assertEqual(iqc_none['items'][0]['status'], 'none')
            self.assertEqual(iqc_none['items'][0]['mid_overlap_ratio'], 0.0)
            self.assertEqual(iqc_none['items'][0]['measurement_mode'], 'plan_transform_estimate')
            self.assertEqual(rep_none['status'], 'attention')
            self.assertTrue(any('headline_image_y' in w for w in iqc_none['warnings']))

            # 4. Negligible (<1%) grazing overlap: fg_box (100x100 at y=90 -> y in [40,140]),
            #    hl_wide (200x40 centered at y=21 -> y in [1,41] => 1px vertical x 100px = 100 / 8000 = 1.25% -> use 1px on 300x40 => 100/12000 = 0.83%)
            hl_wide = root / 'hl_wide.png'
            Image.new('RGBA', (300, 40), (240, 220, 60, 255)).save(hl_wide)
            rep_neg = _run_default_audit('negligible', [{
                'name': 'ov_neg', 'start': 0.0, 'duration': 2.0, 'recipe': 'subject_interleave_stage',
                'params': {
                    'foreground': str(fg_box), 'headline_image': str(hl_wide),
                    'headline_image_y': 21.0 / 180.0, 'camera_motion': 'static', 'ring_count': 0,
                },
            }])
            iqc_neg = rep_neg['editorial_qc']['interleave_qc']
            self.assertFalse(iqc_neg['pass_interleave_qc'])
            self.assertEqual(iqc_neg['items'][0]['status'], 'negligible')
            self.assertGreater(iqc_neg['items'][0]['mid_overlap_ratio'], 0.0)
            self.assertLess(iqc_neg['items'][0]['mid_overlap_ratio'], audit_project.OCCLUSION_MIN_RATIO)
            self.assertEqual(rep_neg['status'], 'attention')

            # 5. Partial (valid effective interleave, ~50% overlap of 200x40 bar by 100x100 fg)
            rep_partial = _run_default_audit('partial', [{
                'name': 'ov_partial', 'start': 0.0, 'duration': 2.0, 'recipe': 'subject_interleave_stage',
                'params': {
                    'foreground': str(fg_box), 'headline_image': str(hl_bar),
                    'headline_image_y': 0.50, 'parallax_depth': 0.3, 'camera_motion': 'push', 'ring_count': 0,
                },
            }])
            iqc_partial = rep_partial['editorial_qc']['interleave_qc']
            self.assertTrue(iqc_partial['pass_interleave_qc'])
            self.assertEqual(iqc_partial['items'][0]['status'], 'partial')
            self.assertEqual(len(iqc_partial['items'][0]['samples']), 3)
            self.assertGreaterEqual(iqc_partial['items'][0]['mid_overlap_ratio'], audit_project.OCCLUSION_MIN_RATIO)
            self.assertLessEqual(iqc_partial['items'][0]['mid_overlap_ratio'], audit_project.OCCLUSION_FULL_RATIO)
            self.assertEqual(iqc_partial['warnings'], [])

            # 6. Full (>95% occluded: small 60x30 headline completely behind 100x100 fg)
            hl_small = root / 'hl_small.png'
            Image.new('RGBA', (60, 30), (240, 220, 60, 255)).save(hl_small)
            rep_full = _run_default_audit('full', [{
                'name': 'ov_full', 'start': 0.0, 'duration': 2.0, 'recipe': 'subject_interleave_stage',
                'params': {
                    'foreground': str(fg_box), 'headline_image': str(hl_small),
                    'headline_image_y': 0.50, 'camera_motion': 'static', 'ring_count': 0,
                },
            }])
            iqc_full = rep_full['editorial_qc']['interleave_qc']
            self.assertFalse(iqc_full['pass_interleave_qc'])
            self.assertEqual(iqc_full['items'][0]['status'], 'full')
            self.assertGreater(iqc_full['items'][0]['mid_overlap_ratio'], audit_project.OCCLUSION_FULL_RATIO)
            self.assertEqual(rep_full['status'], 'attention')

            # 7. no_base_ink (fully transparent headline_image)
            hl_empty = root / 'hl_empty.png'
            Image.new('RGBA', (120, 40), (0, 0, 0, 0)).save(hl_empty)
            rep_empty = _run_default_audit('no_base_ink', [{
                'name': 'ov_empty', 'start': 0.0, 'duration': 2.0, 'recipe': 'subject_interleave_stage',
                'params': {
                    'foreground': str(fg_box), 'headline_image': str(hl_empty),
                    'camera_motion': 'static', 'ring_count': 0,
                },
            }])
            iqc_empty = rep_empty['editorial_qc']['interleave_qc']
            self.assertFalse(iqc_empty['pass_interleave_qc'])
            self.assertEqual(iqc_empty['items'][0]['status'], 'no_base_ink')

            # 8. Unverifiable cases: RGB without alpha, text-only headline, and video foreground
            fg_rgb = root / 'fg_rgb.png'
            Image.new('RGB', (100, 100), (220, 40, 40)).save(fg_rgb)
            for tag, ov_params in (
                ('no_alpha', {'foreground': str(fg_rgb), 'headline_image': str(hl_bar), 'ring_count': 0}),
                ('text_only', {'foreground': str(fg_box), 'headline': 'BEHIND', 'ring_count': 0}),
                ('video_fg', {'foreground': str(clip), 'headline_image': str(hl_bar), 'ring_count': 0}),
            ):
                with self.subTest(unverifiable=tag):
                    rep_u = _run_default_audit(f'unv_{tag}', [{
                        'name': f'ov_{tag}', 'start': 0.0, 'duration': 2.0,
                        'recipe': 'subject_interleave_stage', 'params': ov_params,
                    }])
                    iqc_u = rep_u['editorial_qc']['interleave_qc']
                    self.assertEqual(iqc_u['status'], 'unverifiable')
                    self.assertIsNone(iqc_u['pass_interleave_qc'])
                    self.assertTrue(iqc_u['requires_render_review'])
                    self.assertEqual(iqc_u['items'][0]['status'], 'unverifiable')


if __name__ == '__main__':
    unittest.main()
