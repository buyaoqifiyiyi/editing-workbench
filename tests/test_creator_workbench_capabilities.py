"""Real headless render, DSP, and regression tests for creator-derived workbench capabilities."""
import json
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import wave

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)
from openedit_engine.api import RUNTIME, operation_schemas  # noqa: E402

SCRIPTS = str(RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import audio_master  # noqa: E402
import audit_project  # noqa: E402
import beat_apply  # noqa: E402
import effectcraft_backend  # noqa: E402
import file_hash  # noqa: E402
import filmcraft_backend  # noqa: E402
import hyperframes_backend  # noqa: E402
import motion_curves  # noqa: E402
import overlay_recipes  # noqa: E402
import runtime_core as core  # noqa: E402
import separate  # noqa: E402
import sfx  # noqa: E402
import shader_fx  # noqa: E402


def _write_wav(path, data, sr=48000):
    arr = np.asarray(data, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    pcm = np.clip(np.round(arr * 32767.0), -32767, 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wf:
        wf.setparams((arr.shape[1], 2, sr, 0, 'NONE', 'not compressed'))
        wf.writeframes(pcm.tobytes())


def _read_wav(path):
    with wave.open(str(path), 'rb') as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype='<i2').astype(np.float64) / 32768.0
    return raw.reshape(-1, ch), sr


def _tone_band_rms(mono, sr, freq_hz):
    n = len(mono)
    spec = np.abs(np.fft.rfft(mono))
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    mask = np.abs(freqs - freq_hz) <= 25.0
    return float(np.sqrt(np.mean(spec[mask] ** 2))) if np.any(mask) else 0.0


class ShaderCreatorPresetsTests(unittest.TestCase):
    def test_new_gl_transitions_and_isf_effects_render_headless(self):
        with tempfile.TemporaryDirectory(prefix='oe-creator-sh-') as tmp:
            root = Path(tmp)
            img_a = root / 'a.png'
            img_b = root / 'b.png'
            depth = root / 'depth.png'
            fg = root / 'fg.png'

            # High-contrast patterned plates so Sobel edge/refraction/parallax diffs are unambiguous
            w, h = 320, 180
            arr_a = np.zeros((h, w, 3), dtype=np.uint8)
            arr_a[:, :w // 2] = [210, 45, 45]
            arr_a[:, w // 2:] = [35, 95, 220]
            arr_a[40:140, 80:240] = [245, 220, 70]
            Image.fromarray(arr_a, 'RGB').save(img_a)

            arr_b = np.zeros((h, w, 3), dtype=np.uint8)
            arr_b[:h // 2, :] = [30, 185, 130]
            arr_b[h // 2:, :] = [160, 70, 210]
            Image.fromarray(arr_b, 'RGB').save(img_b)

            d_arr = np.tile(np.linspace(20, 240, w, dtype=np.uint8), (h, 1))
            Image.fromarray(np.stack([d_arr, d_arr, d_arr], axis=-1), 'RGB').save(depth)

            fg_arr = np.zeros((h, w, 4), dtype=np.uint8)
            fg_arr[35:145, 95:225] = [180, 90, 230, 255]
            Image.fromarray(fg_arr, 'RGBA').save(fg)

            for tr in ('diagonal_slice_shear', 'suction_shake', 'rotating_jaws'):
                with self.subTest(transition=tr):
                    out_dir = root / f'tr_{tr}'
                    rep = shader_fx.run_transition(SimpleNamespace(
                        from_media=str(img_a), to_media=str(img_b), out=str(out_dir),
                        preset=tr, shader=None, duration=0.4, fps=15.0,
                        width=w, height=h, easing='ease_in_out', params=None,
                    ))
                    self.assertEqual(rep['status'], 'passed')
                    self.assertEqual(rep['strict_decode'], 'passed')
                    self.assertTrue(Path(rep['output']).is_file())
                    mid = np.asarray(Image.open(rep['preview_png']))
                    self.assertGreater(float(mid.std()), 5.0)

            for fx_name, in_file, bg_file, alpha in (
                ('glass_swipe', img_a, None, False),
                ('outline_pop', img_a, None, False),
                ('optical_clarity', img_a, None, False),
                ('depth_parallax', img_a, depth, False),
                ('alpha_rim_glow', fg, None, True),
            ):
                with self.subTest(effect=fx_name):
                    out_dir = root / f'fx_{fx_name}'
                    rep = shader_fx.run_effect(SimpleNamespace(
                        input=str(in_file), out=str(out_dir), preset=fx_name, shader=None,
                        duration=0.4, fps=15.0, max_frames=30, params=None,
                        bg=str(bg_file) if bg_file else None, alpha=alpha,
                    ))
                    self.assertEqual(rep['status'], 'passed')
                    self.assertEqual(rep['strict_decode'], 'passed')
                    if alpha:
                        self.assertEqual(rep['pix_fmt'], 'yuva444p12le')
                        rgba = np.asarray(Image.open(rep['preview_png']).convert('RGBA'))
                        # Outer glow expands alpha outside fg box [95:225, 35:145]
                        self.assertGreater(int(rgba[33, 160, 3]), 0)
                        self.assertGreater(int(rgba[90, 160, 3]), 200)
                    if fx_name == 'depth_parallax':
                        self.assertTrue(rep['has_bg'])


class EffectCraftAndHyperFramesCreatorTests(unittest.TestCase):
    def test_effectcraft_recipes_expand_and_render(self):
        if effectcraft_backend.find_cli() is None:
            self.skipTest('effectcraft-cli not installed')
        with tempfile.TemporaryDirectory(prefix='oe-ec-cre-') as tmp:
            root = Path(tmp)
            specs = [
                ('flicker_in', {
                    'name': 'kf_in', 'track': 'overlay', 'start': 0.0, 'duration': 1.2,
                    'recipe': 'kinetic_text', 'params': {'text': 'FLICKER TEST', 'style': 'flicker_in'},
                }),
                ('flicker_out', {
                    'name': 'kf_out', 'track': 'overlay', 'start': 0.0, 'duration': 1.2,
                    'recipe': 'kinetic_text', 'params': {'text': 'EXIT TEST', 'style': 'flicker_out'},
                }),
                ('zone_matte', {
                    'name': 'zm', 'track': 'overlay', 'start': 0.0, 'duration': 1.2,
                    'recipe': 'zone_matte_motion', 'params': {'text': 'LIHUA'},
                }),
                ('fancy_gold', {
                    'name': 'fc_gold', 'track': 'overlay', 'start': 0.0, 'duration': 1.2,
                    'recipe': 'fancy_callout', 'params': {'text': '电影混剪', 'subtitle': '三段式包装', 'style': 'gold_glow'},
                }),
                ('fancy_bevel', {
                    'name': 'fc_bevel', 'track': 'overlay', 'start': 0.0, 'duration': 1.2,
                    'recipe': 'fancy_callout', 'params': {'text': 'NEON', 'style': 'neon_bevel', 'in_anim': 'blur_slide_left'},
                }),
            ]
            for label, raw in specs:
                with self.subTest(recipe=label):
                    exp = overlay_recipes.expand_recipe(raw, width=640, height=360, fps=30.0)
                    self.assertTrue(exp['layers'])
                    out_dir = root / f'ec_{label}'
                    rep = effectcraft_backend.build_overlay(
                        exp, out_dir, width=640, height=360, fps=30.0,
                        render_video=False, preview_time=0.6, use_cache=False,
                    )
                    self.assertEqual(rep['status'], 'passed')
                    png = Path(rep['preview_png'])
                    self.assertTrue(png.is_file())
                    alpha_max = int(np.asarray(Image.open(png).convert('RGBA'))[:, :, 3].max())
                    self.assertGreater(alpha_max, 0)

    def test_hyperframes_chained_camera_recipes_lint_and_render(self):
        self.assertIn('spatial_lyrics_3d', hyperframes_backend.RECIPES)
        self.assertIn('chat_dialogue_stage', hyperframes_backend.RECIPES)
        with tempfile.TemporaryDirectory(prefix='oe-hf-cre-') as tmp:
            root = Path(tmp)
            specs = [
                {
                    'name': 'hf_lyrics', 'backend': 'hyperframes', 'track': 'overlay',
                    'start': 0.0, 'duration': 1.6, 'recipe': 'spatial_lyrics_3d',
                    'params': {
                        'lines': [
                            {'text': 'her', 'time': 0.1},
                            {'text': 'love', 'time': 0.5, 'accent': True},
                            {'text': 'is', 'time': 0.9},
                        ],
                        'bg_opacity': 0.0,
                    },
                },
                {
                    'name': 'hf_chat', 'backend': 'hyperframes', 'track': 'overlay',
                    'start': 0.0, 'duration': 1.8, 'recipe': 'chat_dialogue_stage',
                    'params': {
                        'contact_name': '四维像素',
                        'messages': [
                            {'side': 'left', 'text': '出新特效了', 'time': 0.1},
                            {'side': 'right', 'text': '安排进工作台！', 'time': 0.6},
                        ],
                        'banner_title': '系统提示',
                        'banner_body': '3D运镜已就绪',
                    },
                },
            ]
            for sp in specs:
                norm = hyperframes_backend.validate_overlay_spec(sp)
                self.assertEqual(norm['recipe'], sp['recipe'])
            if hyperframes_backend.find_cli() is None:
                self.skipTest('hyperframes CLI not installed')
            for sp in specs:
                with self.subTest(recipe=sp['recipe']):
                    rep = hyperframes_backend.build_overlay(
                        sp, root / f'out_{sp["recipe"]}', width=640, height=360,
                        fps=24.0, render_video=True, preview_time=0.8, use_cache=False,
                    )
                    self.assertEqual(rep['status'], 'passed')
                    mov_path = Path(rep['overlay_video']['path'])
                    self.assertTrue(mov_path.is_file())
                    self.assertEqual(core.probe(mov_path).get('pix_fmt'), 'yuva444p12le')


class AudioAndSeparateCreatorTests(unittest.TestCase):
    def test_sfx_new_types_reverse_envelopes_and_layer_recipes(self):
        with tempfile.TemporaryDirectory(prefix='oe-sfx-cre-') as tmp:
            root = Path(tmp)
            cues_file = root / 'cues.json'
            cues_file.write_text(json.dumps({
                'cues': [
                    {'type': 'drone', 'variant': 'rhythmic_pulse', 'start': 0.0, 'duration': 2.0, 'gain_db': -4.0},
                    {'type': 'heartbeat', 'bpm': 80, 'start': 0.2, 'duration': 1.8},
                    {'type': 'slowmo_whoosh', 'time': 1.5, 'duration': 1.0,
                     'envelope_keyframes': [[0.0, -6.0], [0.5, 0.0], [1.0, -12.0]]},
                    {'type': 'impact', 'time': 2.5, 'duration': 0.6, 'reverse': True},
                    {'layer_recipe': 'tension_stack', 'time': 3.5, 'duration': 2.0},
                    {'layer_recipe': 'action_impact_stack', 'time': 4.5},
                    {'layer_recipe': 'ethereal_slowmo', 'time': 5.2, 'duration': 1.2},
                ],
            }), encoding='utf-8')
            rep = sfx.generate_sfx(SimpleNamespace(
                cues=str(cues_file), from_structure=None, duration=6.2,
                out=str(root / 'sfx_out'), sample_rate=48000, master_peak_db=-1.5,
                duck_out=None, seed=7,
            ))
            self.assertEqual(rep['status'], 'passed')
            self.assertEqual(rep['cue_count'], 12)
            self.assertEqual(rep['audio_stats']['full_scale_clipped_samples'], 0)
            self.assertGreater(rep['audio_stats']['rms_dbfs'], -35.0)

    def test_audio_master_tail_stop_and_drone_bridge(self):
        with tempfile.TemporaryDirectory(prefix='oe-am-cre-') as tmp:
            root = Path(tmp)
            sr = 48000
            t = np.arange(int(3.0 * sr), dtype=np.float64) / sr
            music = 0.25 * np.sin(2.0 * math.pi * 330.0 * t)
            music_wav = root / 'music.wav'
            _write_wav(music_wav, np.column_stack((music, music)), sr=sr)

            td = np.arange(int(1.6 * sr), dtype=np.float64) / sr
            drone = 0.22 * np.sin(2.0 * math.pi * 65.0 * td)
            drone_wav = root / 'drone.wav'
            _write_wav(drone_wav, np.column_stack((drone, drone)), sr=sr)

            rep = audio_master.run_audio_master(SimpleNamespace(
                input=str(music_wav), out=str(root / 'master_out'),
                preset='streaming', target_lufs=None, true_peak=None, lra=None,
                sample_rate=sr, channels='stereo',
                reverb_ir=None, reverb_wet=0.18,
                sidechain=None, sidechain_threshold=0.05, sidechain_ratio=6.0,
                sidechain_attack=15.0, sidechain_release=220.0,
                tail_stop_at=2.0, tail_note_window=0.35, tail_pad=1.6,
                tail_reverb_ir='cathedral', tail_reverb_wet=0.65,
                drone_bridge=str(drone_wav), drone_solo_ratio=0.40, drone_gain_db=-3.0,
                measure_only=False,
            ))
            self.assertEqual(rep['status'], 'passed')
            self.assertTrue(rep['pass_qc'])
            self.assertIn('tail_stop', rep['fx'])
            self.assertIn('drone_bridge', rep['fx'])
            out_pcm, _ = _read_wav(rep['output_media']['path'])
            self.assertGreater(len(out_pcm) / sr, 3.0)
            self.assertEqual(rep['after']['pcm']['full_scale_clipped_samples'], 0)

    def test_separate_surround_center_fast_path(self):
        with tempfile.TemporaryDirectory(prefix='oe-sep-51-') as tmp:
            root = Path(tmp)
            sr = 44100
            t = np.arange(int(1.5 * sr), dtype=np.float64) / sr
            bgm_l = 0.35 * np.sin(2.0 * math.pi * 1000.0 * t)
            bgm_r = 0.35 * np.cos(2.0 * math.pi * 1000.0 * t)
            center = 0.45 * np.sin(2.0 * math.pi * 440.0 * t)
            zeros = np.zeros_like(t)
            # 6-channel ITU 5.1 layout: FL, FR, FC, LFE, BL, BR
            mix_51 = np.column_stack((bgm_l, bgm_r, center, zeros, bgm_l * 0.4, bgm_r * 0.4))
            src_51 = root / 'movie_51.wav'
            _write_wav(src_51, mix_51, sr=sr)

            rep = separate.run_separation(SimpleNamespace(
                input=str(src_51), out=str(root / 'sep_out'),
                model=None, stems='pair', overlap=0.25, strategy='auto',
                device='cpu', gpu=False, verbose=False,
            ))
            self.assertEqual(rep['status'], 'passed')
            self.assertEqual(rep['strategy'], 'surround-center')
            voc, vsr = _read_wav(root / 'sep_out' / 'vocals.wav')
            acc, asr = _read_wav(root / 'sep_out' / 'accompaniment.wav')
            self.assertGreater(_tone_band_rms(voc[:, 0], vsr, 440.0), _tone_band_rms(voc[:, 0], vsr, 1000.0) * 10.0)
            self.assertGreater(_tone_band_rms(acc[:, 0], asr, 1000.0), _tone_band_rms(acc[:, 0], asr, 440.0) * 10.0)


class BeatMotionGradingAndAuditTests(unittest.TestCase):
    def test_beat_apply_strobe_motion_helpers_grading_and_audit(self):
        with tempfile.TemporaryDirectory(prefix='oe-bmga-') as tmp:
            root = Path(tmp)
            sr = 48000
            t = np.arange(int(4.0 * sr), dtype=np.float64) / sr
            music_wav = root / 'bgm.wav'
            _write_wav(music_wav, np.column_stack((0.25 * np.sin(2.0 * math.pi * 220.0 * t),
                                                   0.25 * np.sin(2.0 * math.pi * 220.0 * t))), sr=sr)
            clip_mp4 = root / 'clip.mp4'
            ffmpeg = core.tool('ffmpeg')
            core.run([
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-y',
                '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=30:duration=4',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(clip_mp4),
            ], timeout=60)

            struct_dir = root / 'struct'
            struct_dir.mkdir()
            core.write_json(struct_dir / 'structure.json', {
                'status': 'passed',
                'operation': 'music-structure',
                'kind': 'music_structure',
                'source': {'path': str(music_wav), 'sha256': file_hash.sha256(music_wav)},
                'start_seconds': 0.0,
                'duration': 4.0,
                'bpm': 120.0,
                'beats': [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5],
                'downbeats': [0.5, 1.5, 2.5, 3.5],
                'drop_points': [],
                'boundaries': [],
            })

            plan_in = root / 'plan_in.json'
            core.write_json(plan_in, {
                'schema_version': 2,
                'name': 'beat-strobe-test',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [
                    {'track': 'video', 'path': str(clip_mp4), 'start': 0.0, 'duration': 2.0, 'source_in': 0.0, 'volume': 0},
                    {'track': 'video', 'path': str(clip_mp4), 'start': 2.0, 'duration': 2.0, 'source_in': 2.0, 'volume': 0},
                ],
                'audio': [{'track': 'music', 'path': str(music_wav), 'start': 0.0, 'duration': 4.0, 'source_in': 0.0}],
            })
            plan_out = root / 'plan_out.json'
            rep = beat_apply.apply(SimpleNamespace(
                plan=plan_in, beats=struct_dir, every=1, use_downbeats=True,
                mark_audio=False, flash_strobe='white', flash_frames=2,
                peak_offsets='{"0": 1.2}', out=plan_out,
            ))
            self.assertEqual(rep['status'], 'candidate_plan_created')
            out_data = core.read_json(plan_out)
            self.assertEqual(len(out_data['overlays']), 1)
            self.assertEqual(out_data['overlays'][0]['recipe'], 'beat_flash')
            self.assertAlmostEqual(out_data['clips'][0]['source_in'], 0.7, places=3)

            step_kfs = motion_curves.compile_beat_step_zoom([0.5, 1.0, 1.5], 2.0)
            self.assertTrue(any(k['property'] == 'uniform_scale' and k['value'] > 1.05 for k in step_kfs))
            reframe_kfs = motion_curves.compile_beat_reframe_jumps([0.5, 1.0], [[0.0, 0.0], [0.12, -0.05]], 2.0)
            self.assertTrue(any(k['property'] == 'position_x' and abs(k['value'] - 0.12) < 1e-4 for k in reframe_kfs))

            # Grading preset validation
            graded_plan = root / 'plan_graded.json'
            core.write_json(graded_plan, {
                'schema_version': 2,
                'name': 'graded',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{
                    'track': 'video', 'path': str(clip_mp4), 'start': 0.0, 'duration': 1.0,
                    'grading': {'preset': 'idol_stage_rosy', 'contrast': 20.0},
                }],
            })
            norm_g, _, _ = core.validate_plan(graded_plan)
            self.assertEqual(norm_g['clips'][0]['grading']['preset'], 'idol_stage_rosy')
            self.assertIn('tone_first_bw_audit', filmcraft_backend.GRADING_PRESETS)

            # Audit scope summary & rhythm monotony telemetry
            mono_plan = root / 'plan_mono.json'
            core.write_json(mono_plan, {
                'schema_version': 2,
                'name': 'mono',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [
                    {'track': 'video', 'path': str(clip_mp4), 'start': round(i * 0.5, 2), 'duration': 0.5, 'source_in': round(i * 0.5, 2)}
                    for i in range(6)
                ],
            })
            aud = audit_project.run_audit(SimpleNamespace(
                plan=str(mono_plan), export=str(clip_mp4), build_dir=None, beats=None,
                preset='streaming', contact_sheet=False, visual_qc=True,
                motion_review=False, review_sheets=False, review_fps=12,
                inspect_frames=False, dense_step=None, inspect_max=12,
                font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_out'),
            ))
            self.assertTrue(aud['pacing_qc']['rhythm_monotony_warning'])
            self.assertIn('scope_summary', aud['visual_qc'])
            self.assertGreater(aud['visual_qc']['scope_summary']['median_p95'],
                               aud['visual_qc']['scope_summary']['median_p05'])

            # API discoverability check
            ops = operation_schemas()
            self.assertIn('diagonal_slice_shear', ops['shader-fx']['subcommands']['transition']['preset']['choices'])
            self.assertIn('alpha_rim_glow', ops['shader-fx']['subcommands']['effect']['preset']['choices'])
            self.assertIn('tail_stop_at', ops['audio-master']['params'])
            self.assertIn('strategy', ops['separate']['params'])
            self.assertIn('flash_strobe', ops['beat-apply']['params'])


if __name__ == '__main__':
    unittest.main()
