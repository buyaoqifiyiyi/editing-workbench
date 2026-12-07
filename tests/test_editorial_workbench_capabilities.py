"""Real headless render, DSP, multicam, pacing, and editorial QC tests for Batch 2 capabilities."""
import json
import math
from pathlib import Path
import subprocess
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
import captions  # noqa: E402
import ducking  # noqa: E402
import editorial_ops  # noqa: E402
import effectcraft_backend  # noqa: E402
import file_hash  # noqa: E402
import media_prep  # noqa: E402
import music_fit  # noqa: E402
import overlay_recipes  # noqa: E402
import runtime_core as core  # noqa: E402
import sfx  # noqa: E402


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


def _hf_ratio(mono, sr, cutoff_hz=1500.0):
    spec = np.abs(np.fft.rfft(mono))
    freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
    tot = float(np.sum(spec ** 2)) + 1e-12
    hf = float(np.sum(spec[freqs >= cutoff_hz] ** 2))
    return hf / tot


class EditorialOpsTests(unittest.TestCase):
    def test_match_cut_align_multicam_pause_and_plan_pace(self):
        with tempfile.TemporaryDirectory(prefix='oe-ed-ops-') as tmp:
            root = Path(tmp)
            # 1) Match-cut align: two moving striped blocks generated via overlay=x=... over dark plate
            clip_a = root / 'clip_a.mp4'
            clip_b = root / 'clip_b.mp4'
            blk = root / 'blk.png'
            blk_arr = np.zeros((80, 80, 3), dtype=np.uint8)
            for bx in range(0, 80, 8):
                blk_arr[:, bx:bx + 4] = [245, 180, 40]
            blk_arr[20:60, 20:60] = [56, 189, 248]
            Image.fromarray(blk_arr, 'RGB').save(blk)
            subprocess.run([
                'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=#1E293B:s=320x180:r=25:d=2.0',
                '-loop', '1', '-t', '2.0', '-i', str(blk),
                '-filter_complex', "[0:v][1:v]overlay=x='40+t*80':y=50:shortest=1[v]",
                '-map', '[v]', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(clip_a),
            ], check=True)
            subprocess.run([
                'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=#1E293B:s=320x180:r=25:d=2.0',
                '-loop', '1', '-t', '2.0', '-i', str(blk),
                '-filter_complex', "[0:v][1:v]overlay=x='80+t*80':y=50:shortest=1[v]",
                '-map', '[v]', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(clip_b),
            ], check=True)
            mc = editorial_ops.match_cut_align(
                str(clip_a), str(clip_b), out_a=1.0, in_b=0.5, window_frames=8, fps=25.0,
            )
            self.assertEqual(mc['status'], 'passed')
            self.assertGreater(mc['score'], 0.35)
            self.assertIn(mc['winning_channel'], ('motion_vector', 'shape_iou', 'texture_tone'))

            # 2) Multicam sync (known +0.60s clap offset) + FPS drift guard + switch
            sr = 16000
            dur = 6.0
            t = np.arange(int(sr * dur)) / sr
            rng = np.random.default_rng(7)
            noise0 = rng.normal(0, 0.002, len(t))
            noise1 = rng.normal(0, 0.002, len(t))
            clap_sig = (np.sin(2 * np.pi * 680 * t) + 0.6 * np.sin(2 * np.pi * 1350 * t) + 0.4 * rng.normal(0, 0.4, len(t)))
            clap0 = np.exp(-0.5 * ((t - 1.2) / 0.025) ** 2) * clap_sig * 0.65
            clap1 = np.roll(clap0, int(round(0.60 * sr)))
            w0, w1 = root / 'c0.wav', root / 'c1.wav'
            _write_wav(w0, noise0 + clap0, sr=sr)
            _write_wav(w1, noise1 + clap1, sr=sr)
            cam0, cam1 = root / 'camA_25fps.mp4', root / 'camB_24fps.mp4'
            for wav, vid, fps_v in ((w0, cam0, '25'), (w1, cam1, '24')):
                subprocess.run([
                    'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                    '-f', 'lavfi', '-i', f'testsrc=size=320x180:rate={fps_v}:duration={dur}',
                    '-i', str(wav), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(vid),
                ], check=True)
            sync_json = root / 'sync.json'
            srep = editorial_ops.multicam_sync([str(cam0), str(cam1)], camera_ids='camA,camB', out_path=sync_json)
            self.assertEqual(srep['status'], 'passed')
            self.assertIsNotNone(srep['fps_drift_warning'])
            cam_b = [c for c in srep['cameras'] if c['camera_id'] == 'camB'][0]
            self.assertAlmostEqual(cam_b['sync_offset_sec'], 0.60, delta=0.05)

            segs_p = root / 'segs.json'
            core.write_json(segs_p, {
                'segments': [
                    {'start': 0.0, 'end': 2.2, 'speaker': 'A'},
                    {'start': 2.2, 'end': 2.6, 'speaker': 'B'},  # short < min_hold=2.0 -> absorbed
                    {'start': 2.6, 'end': 4.8, 'speaker': 'B'},
                ]
            })
            sw_master = root / 'multicam_master.json'
            sw_rep = editorial_ops.multicam_switch(
                sync_json, segs_p, json.dumps({'A': 'camA', 'B': 'camB'}),
                audio_mode='master_lock', min_hold=2.0, out_path=sw_master,
            )
            self.assertEqual(sw_rep['status'], 'passed')
            p_sw = core.read_json(sw_master)
            self.assertEqual(len(p_sw['clips']), 2)
            self.assertEqual(p_sw['audio'][0]['track'], 'voice')

            sw_afv = root / 'multicam_afv.json'
            editorial_ops.multicam_switch(
                sync_json, segs_p, json.dumps({'A': 'camA', 'B': 'camB'}),
                audio_mode='afv', min_hold=2.0, out_path=sw_afv,
            )
            self.assertEqual(core.read_json(sw_afv)['audio'], [])

            # 3) Plan-pace presets + inject-pause
            vid_src = root / 'vsrc.mp4'
            mus_src = root / 'music.wav'
            _write_wav(mus_src, np.sin(2 * np.pi * 220 * np.arange(48000 * 30) / 48000) * 0.3, sr=48000)
            subprocess.run([
                'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=25:duration=10',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(vid_src),
            ], check=True)
            base_plan = root / 'base_plan.json'
            core.write_json(base_plan, {
                'schema_version': 2,
                'name': 'pace-base',
                'canvas': {'width': 320, 'height': 180, 'fps': 25},
                'clips': [
                    {'track': 'video', 'path': str(vid_src), 'start': i * 1.5, 'duration': 1.5, 'source_in': 0.0, 'volume': 0,
                     'editorial': {'scene_id': ['A', 'B', 'A', 'B', 'B', 'A'][i],
                                   'shot_scale': ['WS', 'CU', 'CU', 'WS', 'MS', 'MS'][i],
                                   'role': ['info', 'transit', 'info', 'emotion', 'emotion', 'finale'][i]}}
                    for i in range(6)
                ],
                'audio': [{'track': 'music', 'path': str(mus_src), 'start': 0.0, 'duration': 20.0, 'source_in': 0.0, 'volume': 1.0}],
            })

            for preset in ('contrast_3s1l', 'decel_to_slowmo', 'trailer_accel_brake', 'prune_dead_process', 'scene_group_order'):
                with self.subTest(preset=preset):
                    out_pp = root / f'pace_{preset}.json'
                    res = editorial_ops.run_plan_pace(SimpleNamespace(
                        plan=str(base_plan), out=str(out_pp), preset=preset, scale_syntax='detail_to_reveal',
                    ))
                    self.assertEqual(res['status'], 'passed')
                    np_data = core.read_json(out_pp)
                    if preset == 'prune_dead_process':
                        self.assertEqual(len(np_data['clips']), 5)
                    if preset == 'decel_to_slowmo':
                        self.assertEqual(np_data['clips'][-1]['speed'], 0.5)
                        self.assertTrue(np_data['audio'][0].get('keyframes'))

            pause_out = root / 'pause_plan.json'
            sfx_wav = root / 'sfx_hit.wav'
            _write_wav(sfx_wav, np.exp(-np.arange(24000) / 3000) * 0.5, sr=48000)
            p_res = editorial_ops.run_inject_pause(SimpleNamespace(
                plan=str(base_plan), out=str(pause_out), at=3.0, mode='section_divider',
                duration=2.5, track='music', masking_sfx=str(sfx_wav),
            ))
            self.assertEqual(p_res['status'], 'passed')
            self.assertEqual(len(core.read_json(pause_out)['audio']), 2)


class BeatAudioAuditEditorialTests(unittest.TestCase):
    def test_beat_apply_strides_withhold_and_groove(self):
        with tempfile.TemporaryDirectory(prefix='oe-ed-beat-') as tmp:
            root = Path(tmp)
            clip_mp4 = root / 'clip.mp4'
            mus_wav = root / 'music.wav'
            _write_wav(mus_wav, np.sin(2 * np.pi * 220 * np.arange(48000 * 14) / 48000) * 0.2, sr=48000)
            subprocess.run([
                'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'testsrc=size=320x180:rate=30:duration=2',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(clip_mp4),
            ], check=True)
            s_dir = root / 'struct'
            s_dir.mkdir()
            beats = [round(i * 0.5, 3) for i in range(1, 25)]
            core.write_json(s_dir / 'structure.json', {
                'status': 'passed',
                'operation': 'music-structure',
                'source': {'path': str(mus_wav), 'sha256': file_hash.sha256(mus_wav)},
                'start_seconds': 0.0,
                'duration': 14.0,
                'bpm': 120.0,
                'beats': beats,
                'downbeats': beats[::4],
                'drop_points': [{'time': 6.0, 'type': 'drop'}],
                'segments': [],
                'boundaries': [],
            })
            plan_in = root / 'in.json'
            core.write_json(plan_in, {
                'schema_version': 2,
                'name': 'beat-groove',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [
                    {'track': 'video', 'path': str(clip_mp4), 'start': i * 1.0, 'duration': 1.0, 'source_in': 0.0, 'volume': 0}
                    for i in range(5)
                ],
                'audio': [{'track': 'music', 'path': str(mus_wav), 'start': 0.0, 'duration': 13.0, 'source_in': 0.0}],
            })
            out_stride = root / 'out_stride.json'
            rep_s = beat_apply.apply(SimpleNamespace(
                plan=plan_in, beats=s_dir, every=1, use_downbeats=False, mark_audio=False,
                stride_pattern='2,1,0.5,0.5,2', withhold_before_drop=1.5, groove_mode='strict',
                flash_strobe='none', flash_frames=2, peak_offsets=None, out=out_stride,
            ))
            self.assertEqual(rep_s['stride_pattern'], [2.0, 1.0, 0.5, 0.5, 2.0])
            self.assertEqual(rep_s['withhold_before_drop'], 1.5)

            out_loose = root / 'out_loose.json'
            rep_l = beat_apply.apply(SimpleNamespace(
                plan=plan_in, beats=s_dir, every=1, use_downbeats=False, mark_audio=False,
                stride_pattern=None, withhold_before_drop=0.0, groove_mode='tight_loose',
                flash_strobe='none', flash_frames=2, peak_offsets=None, out=out_loose,
            ))
            # 4th boundary jumps +1 extra beat (strict: 0.5,1.0,1.5,2.0 -> tight_loose: 0.5,1.0,1.5,2.5)
            self.assertAlmostEqual(rep_l['boundaries_us'][4] / 1e6, 2.5, delta=0.05)

    def test_audio_master_sfx_and_ducking_pause_swell(self):
        with tempfile.TemporaryDirectory(prefix='oe-ed-aud-') as tmp:
            root = Path(tmp)
            sr = 48000
            t4 = np.arange(sr * 4) / sr
            track_a = np.column_stack([np.sin(2 * np.pi * 440 * t4) * 0.25 + np.sin(2 * np.pi * 3200 * t4) * 0.18] * 2)
            track_b = np.column_stack([np.sin(2 * np.pi * 660 * t4) * 0.25] * 2)
            wa, wb = root / 'ta.wav', root / 'tb.wav'
            _write_wav(wa, track_a, sr=sr)
            _write_wav(wb, track_b, sr=sr)

            # sfx hinge_splice_hit + jcut_pre_lap
            cues_p = root / 'cues.json'
            core.write_json(cues_p, {
                'cues': [
                    {'layer_recipe': 'hinge_splice_hit', 'time': 2.0, 'gain_db': 0.0},
                    {'type': 'whoosh', 'time': 1.2, 'duration': 0.4, 'jcut_pre_lap': 0.6},
                ],
            })
            sfx_out = root / 'sfx_out'
            sfx_rep = sfx.generate_sfx(SimpleNamespace(
                cues=str(cues_p), from_structure=None, duration=4.0, out=str(sfx_out),
                sample_rate=sr, master_peak_db=-1.5, duck_out=None, seed=42,
            ))
            self.assertEqual(sfx_rep['status'], 'passed')
            self.assertEqual(sfx_rep['audio_stats']['full_scale_clipped_samples'], 0)
            hinge_wav = Path(sfx_rep['output_wav']['path'])

            # audio-master --delayed-bgm-start + --muffle-span
            m_del = root / 'am_delay'
            rep_del = audio_master.run_audio_master(SimpleNamespace(
                input=str(wa), out=str(m_del), preset='streaming',
                target_lufs=None, true_peak=None, lra=None, sample_rate=sr, channels='stereo',
                reverb_ir=None, reverb_wet=0.18, sidechain=None, sidechain_threshold=0.05,
                sidechain_ratio=6.0, sidechain_attack=15.0, sidechain_release=220.0,
                tail_stop_at=None, tail_note_window=0.4, tail_pad=2.0, tail_reverb_ir='cathedral',
                tail_reverb_wet=0.62, drone_bridge=None, drone_solo_ratio=0.4, drone_gain_db=-3.0,
                sfx_hinge_splice=None, splice_at=None, hinge_sfx=None, splice_gap=0.15,
                muffle_span='2.5:3.5', muffle_hz=600.0, muffle_db=-5.0,
                delayed_bgm_start=1.2, bgm_fade_in=0.25, measure_only=False,
            ))
            self.assertTrue(rep_del['pass_qc'])
            pcm_del, _ = _read_wav(rep_del['output_media']['path'])
            lead_rms = float(np.sqrt(np.mean(pcm_del[:int(0.8 * sr)] ** 2)))
            self.assertLess(lead_rms, 1e-4)
            # Check muffle span HF rolloff vs unmuffled delayed span [1.6s..2.2s]
            hf_clean = _hf_ratio(pcm_del[int(1.6 * sr):int(2.2 * sr), 0], sr)
            hf_muf = _hf_ratio(pcm_del[int(2.7 * sr):int(3.3 * sr), 0], sr)
            self.assertLess(hf_muf, hf_clean * 0.25)

            # audio-master --sfx-hinge-splice
            m_sp = root / 'am_splice'
            rep_sp = audio_master.run_audio_master(SimpleNamespace(
                input=str(wa), out=str(m_sp), preset='streaming',
                target_lufs=None, true_peak=None, lra=None, sample_rate=sr, channels='stereo',
                reverb_ir=None, reverb_wet=0.18, sidechain=None, sidechain_threshold=0.05,
                sidechain_ratio=6.0, sidechain_attack=15.0, sidechain_release=220.0,
                tail_stop_at=None, tail_note_window=0.4, tail_pad=2.0, tail_reverb_ir='cathedral',
                tail_reverb_wet=0.62, drone_bridge=None, drone_solo_ratio=0.4, drone_gain_db=-3.0,
                sfx_hinge_splice=str(wb), splice_at=2.0, hinge_sfx=str(hinge_wav), splice_gap=0.12,
                muffle_span=None, muffle_hz=600.0, muffle_db=-5.0,
                delayed_bgm_start=None, bgm_fade_in=0.25, measure_only=False,
            ))
            self.assertTrue(rep_sp['pass_qc'])
            self.assertIn('sfx_hinge_splice', rep_sp['fx'])

            # ducking --pause-swell-db
            item = {'duration': 8.0, 'volume': 0.5, 'source_in': 0.0, 'speed': 1.0}
            keys = ducking.ducking_keys([[0.5, 2.0], [5.0, 7.0]], item, duck_db=-12.0, pause_swell_db=3.5, min_swell_gap=0.8)
            vals = [k['value'] for k in keys]
            self.assertGreater(max(vals), 0.70)
            self.assertLess(min(vals), 0.16)

    def test_reference_inspect_music_fit_audit_overlays_and_captions(self):
        with tempfile.TemporaryDirectory(prefix='oe-ed-ref-') as tmp:
            root = Path(tmp)
            # Build 4-shot video with delayed music entry (silence 0..1.5s, tone 1.5..6s) + accelerating cuts
            sr = 48000
            t6 = np.arange(sr * 6) / sr
            sig = np.where(t6 >= 1.5, np.sin(2 * np.pi * 440 * t6) * 0.3, 0.0)
            au_wav = root / 'bgm_delayed.wav'
            _write_wav(au_wav, np.column_stack([sig, sig]), sr=sr)
            ref_mp4 = root / 'ref.mp4'
            subprocess.run([
                'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=black:s=320x180:r=25:d=2.2',
                '-f', 'lavfi', '-i', 'color=c=white:s=320x180:r=25:d=2.0',
                '-f', 'lavfi', '-i', 'color=c=red:s=320x180:r=25:d=0.4',
                '-f', 'lavfi', '-i', 'color=c=blue:s=320x180:r=25:d=1.4',
                '-i', str(au_wav),
                '-filter_complex', '[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0[v]',
                '-map', '[v]', '-map', '4:a', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(ref_mp4),
            ], check=True)
            ref_rep = media_prep.extract_reference(ref_mp4, root / 'ref_out', detector='ffmpeg', threshold=0.25, max_frames=8)
            er = ref_rep['editing_rhythm']
            self.assertIn('tercile_asl_s', er)
            self.assertIn('final_hold_ratio', er)
            self.assertIsNotNone(er['bgm_pause_profile'])
            self.assertGreaterEqual(er['bgm_pause_profile']['first_music_entry_s'], 1.2)

            # Inspect folder FPS drift + framing corners
            v24 = root / 'v24.mp4'
            subprocess.run([
                'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                '-f', 'lavfi', '-i', 'color=c=green:s=320x180:r=24:d=1.0',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(v24),
            ], check=True)
            insp_dir = root / 'insp_pool'
            insp_dir.mkdir()
            (insp_dir / 'a.mp4').write_bytes(ref_mp4.read_bytes())
            (insp_dir / 'b.mp4').write_bytes(v24.read_bytes())
            insp_rep = media_prep.inspect_media(insp_dir, root / 'insp_out', frames=1, analyze_framing=True)
            self.assertIsNotNone(insp_rep['fps_drift_warning'])
            self.assertIn('face_safe_corners', insp_rep['items'][0]['framing'])

            # Music-fit groove_fit check
            gf = music_fit._groove_fit([0.5, 1.0, 1.5, 2.0, 2.5], [0.5, 1.0, 1.5, 2.0, 2.5], [{'time': 3.5}], 0.05)
            self.assertTrue(gf['metronome_fatigue'])

            # Audit editorial_qc catching orphan bounce, unglued burst, comprehension load, fps drift, sfx spam, wall-of-sound
            long_wav = root / 'long_mus.wav'
            _write_wav(long_wav, np.sin(2 * np.pi * 220 * np.arange(sr * 45) / sr) * 0.2, sr=sr)
            sfx_one = root / 'sfx1.wav'
            _write_wav(sfx_one, np.sin(2 * np.pi * 880 * np.arange(int(sr * 0.3)) / sr) * 0.2, sr=sr)
            aud_plan = root / 'aud_plan.json'
            core.write_json(aud_plan, {
                'schema_version': 2,
                'name': 'ed-qc',
                'canvas': {'width': 320, 'height': 180, 'fps': 25},
                'clips': [
                    {'track': 'video', 'path': str(ref_mp4), 'start': 0.0, 'duration': 0.5, 'source_in': 0.0,
                     'editorial': {'scene_id': 'A', 'shot_scale': 'WS'}},
                    {'track': 'video', 'path': str(v24), 'start': 0.5, 'duration': 0.5, 'source_in': 0.0,
                     'editorial': {'scene_id': 'B', 'shot_scale': 'ECU'}},
                    {'track': 'video', 'path': str(ref_mp4), 'start': 1.0, 'duration': 0.5, 'source_in': 0.5,
                     'editorial': {'scene_id': 'A', 'shot_scale': 'WS'}},
                    {'track': 'video', 'path': str(ref_mp4), 'start': 1.5, 'duration': 3.0, 'source_in': 1.0,
                     'editorial': {'role': 'info'}},
                ],
                'audio': [
                    {'track': 'music', 'path': str(long_wav), 'start': 0.0, 'duration': 44.0, 'source_in': 0.0, 'volume': 1.0},
                    *[{'track': 'sfx', 'path': str(sfx_one), 'start': 10.0 + k * 1.0, 'duration': 0.3, 'source_in': 0.0} for k in range(5)],
                ],
                'captions': [
                    {'text': 't1', 'start': 0.0, 'duration': 1.0, 'track': 'captions'},
                    {'text': 't2', 'start': 0.0, 'duration': 1.0, 'track': 'c2'},
                    {'text': 't3', 'start': 0.0, 'duration': 1.0, 'track': 'c3'},
                ],
            })
            aud_rep = audit_project.run_audit(SimpleNamespace(
                plan=str(aud_plan), export=None, build_dir=None, beats=None,
                preset='streaming', contact_sheet=False, visual_qc=False,
                motion_review=False, review_sheets=False, review_fps=12,
                inspect_frames=False, dense_step=None, inspect_max=12,
                font_check=None, overlap_tolerance=0.05, sheet_frames=4,
                out=str(root / 'audit_ed_out'),
            ))
            eqc = aud_rep['editorial_qc']
            self.assertTrue(eqc['fps_drift_risks'])
            self.assertTrue(eqc['sfx_density']['unglued_fast_bursts'])
            self.assertTrue(eqc['sfx_density']['sfx_spam_warning'])
            self.assertGreaterEqual(eqc['comprehension_load']['max_concurrent_text'], 3)
            self.assertTrue(eqc['shot_group_and_scale']['orphan_scene_bounces'])
            self.assertTrue(eqc['shot_group_and_scale']['extreme_scale_jumps'])
            self.assertTrue(eqc['shot_group_and_scale']['info_overlength'])
            self.assertTrue(eqc['wall_of_sound_warning'])

            # Captions 4-tier RMS stress classification + pause split
            sp_wav = root / 'speech.wav'
            amp = np.zeros(sr * 5)
            amp[int(0.2 * sr):int(0.9 * sr)] = 0.05
            amp[int(1.2 * sr):int(1.9 * sr)] = 0.25
            amp[int(2.2 * sr):int(2.9 * sr)] = 0.85
            _write_wav(sp_wav, amp * np.sin(2 * np.pi * 240 * np.arange(len(amp)) / sr), sr=sr)
            raw_cues = [
                {'text': '轻声铺垫', 'start': 0.2, 'duration': 0.7},
                {'text': '中等表达', 'start': 1.2, 'duration': 0.7},
                {'text': '重音强调', 'start': 2.2, 'duration': 0.7},
            ]
            stress_rep = captions.classify_caption_stress(raw_cues, sp_wav)
            self.assertEqual([r['tier'] for r in stress_rep][0], 'normal')
            self.assertIn([r['tier'] for r in stress_rep][-1], ('bold', 'accent'))
            self.assertGreater(raw_cues[2]['size'], raw_cues[0]['size'])
            grouped = captions._group_cues_by_pause([
                {'text': '第一', 'start': 0.0, 'duration': 0.2},
                {'text': '重点', 'start': 0.25, 'duration': 0.2},
                {'text': '停顿后', 'start': 1.0, 'duration': 0.3},
            ], pause_split_s=0.18)
            self.assertEqual(len(grouped), 2)

            # 3 new EffectCraft overlay recipes headless render
            if effectcraft_backend.find_cli() is not None:
                specs = [
                    ('two_tier_keyword_callout', (720, 1280), {
                        'name': 'ec_kw2', 'duration': 1.2, 'recipe': 'two_tier_keyword_callout',
                        'params': {'text': '100元护肤很重要', 'tier1_text': '护肤', 'tier2_text': '很重要'},
                    }),
                    ('vertical_chapter_rail', (720, 1280), {
                        'name': 'ec_vr', 'duration': 1.2, 'recipe': 'vertical_chapter_rail',
                        'params': {'label': '理解成本', 'progress_start': 0.1, 'progress_end': 0.9},
                    }),
                    ('reaction_circle_pip', (1280, 720), {
                        'name': 'ec_rp', 'duration': 1.2, 'recipe': 'reaction_circle_pip',
                        'params': {'corner': 'top_right', 'badge': '!!!'},
                    }),
                ]
                for idx, (rname, (w, h), spec) in enumerate(specs):
                    res = effectcraft_backend.build_overlay(
                        spec, root / f'ec_{idx}_{rname}', width=w, height=h, fps=30, render_video=False,
                    )
                    self.assertEqual(res['status'], 'passed')
                    rgba = np.asarray(Image.open(res['preview_png']).convert('RGBA'))
                    self.assertEqual(int(rgba[0, 0, 3]), 0)
                    self.assertGreater(int((rgba[..., 3] > 20).sum()), 120)

            # API schema discovery check
            ops = operation_schemas()
            self.assertIn('editorial-ops', ops)
            self.assertIn('match-cut-align', ops['editorial-ops']['subcommands'])
            self.assertIn('stride_pattern', ops['beat-apply']['params'])
            self.assertIn('sfx_hinge_splice', ops['audio-master']['params'])
            self.assertIn('pause_swell_db', ops['ducking']['params'])
            self.assertIn('stress_audio', ops['captions']['params'])


if __name__ == '__main__':
    unittest.main()
