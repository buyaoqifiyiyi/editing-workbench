"""Regression tests for 7-pass revision review, density/still conflicts, AV clear-window alignment,
export-observed cuts, ambience waveform loop QC, history isolation, and anti-fake-evidence guards.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_project
import canvas_store
import creative_review
import edit_review
import file_hash
import open_engine
import prompt_craft
import revision_review
import runtime_core as core


def _write_wav(path: Path, samples: np.ndarray, sr: int = 16000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim == 1:
        arr = np.column_stack((arr, arr))
    pcm = np.clip(arr * 32767.0, -32768, 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(arr.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def _make_png(path: Path, rgb: tuple[int, int, int], size: tuple[int, int] = (320, 180)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, rgb).save(path)
    return path


def _make_video(path: Path, *, duration: float = 2.0, color: str = '#224466', fps: int = 24,
                size: str = '320x180', with_audio: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'color=c={color}:s={size}:r={fps}:d={duration}',
    ]
    if with_audio:
        cmd += ['-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={duration}']
    cmd += ['-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p']
    if with_audio:
        cmd += ['-c:a', 'aac', '-b:a', '96k', '-shortest']
    else:
        cmd += ['-an']
    cmd.append(str(path))
    core.run(cmd, timeout=30)
    return path


def _make_two_shot_cut_video(path: Path, *, dur_a: float = 1.5, dur_b: float = 1.5, fps: int = 24) -> Path:
    """Create a single MP4 containing a sharp internal scene cut at t=dur_a."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'color=c=#101828:s=320x180:r={fps}:d={dur_a}',
        '-f', 'lavfi', '-i', f'color=c=#F4E8D1:s=320x180:r={fps}:d={dur_b}',
        '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]',
        '-map', '[v]', '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p',
        '-an', str(path),
    ]
    core.run(cmd, timeout=30)
    return path


class RevisionReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='openedit-rev-review-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_still_action_beat_hard_blocker_body_stills_and_long_holds(self):
        still_a = _make_png(self.root / 'body_still.png', (120, 80, 50))
        still_end = _make_png(self.root / 'endcard.png', (240, 235, 225))
        still_note = _make_png(self.root / 'corner_note.png', (10, 10, 10))
        vid_long_info = _make_video(self.root / 'pour_long.mp4', duration=8.0, color='#335577')
        vid_long_react = _make_video(self.root / 'react_long.mp4', duration=8.0, color='#553344')

        # 1. Explicit action_beat on still image WITH camera_motion => hard blocker!
        plan_bad = {
            'schema_version': 2,
            'name': 'still-action-bad',
            'style_profile': 'product_promo',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {
                    'path': str(still_a), 'start': 0.0, 'duration': 3.0, 'track': 'video', 'volume': 0.0,
                    'camera_motion': {'preset': 'drift_push', 'intensity': 0.5},
                    'editorial': {'shot_id': 'S01', 'role': 'action', 'action_beat': '工人挥臂拉绳并欢呼'},
                },
                {
                    'path': str(still_a), 'start': 3.0, 'duration': 2.5, 'track': 'video', 'volume': 0.0,
                    'editorial': {'shot_id': 'S02', 'role': 'info'},
                },
                {
                    'path': str(vid_long_info), 'start': 5.5, 'duration': 7.5, 'track': 'video', 'volume': 0.0,
                    'editorial': {'shot_id': 'S03', 'role': 'info'},
                },
                {
                    'path': str(vid_long_react), 'start': 13.0, 'duration': 7.5, 'track': 'video', 'volume': 0.0,
                    'editorial': {'shot_id': 'S04', 'role': 'reaction'},
                },
                {
                    'path': str(still_end), 'start': 20.5, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                    'editorial': {'shot_id': 'S-end', 'role': 'finale'},
                },
                # Non-main track note overlay still must NOT be flagged as body still!
                {
                    'path': str(still_note), 'start': 0.0, 'duration': 5.0, 'track': 'note', 'volume': 0.0,
                },
            ],
        }
        plan_p = self.root / 'plan_bad.json'
        plan_p.write_text(json.dumps(plan_bad, ensure_ascii=False), encoding='utf-8')
        norm, probes, _ = core.validate_plan(plan_p)
        cr = creative_review.build_creative_review(norm, probes, plan_path=plan_p, profile_name='product_promo')
        rr = cr['revision_review']
        sd = rr['shot_density_motion']
        self.assertEqual(sd['status'], 'blocked')
        self.assertEqual(len(sd['action_beat_still_conflicts']), 1)
        self.assertEqual(sd['action_beat_still_conflicts'][0]['shot'], 'S01')
        self.assertTrue(sd['action_beat_still_conflicts'][0]['has_camera_motion'])
        # S02 is commercial body still; S-end (finale) and note (non-main) are NOT flagged
        self.assertEqual(sd['body_still_count'], 1)
        self.assertEqual(sd['body_still_clips'][0]['shot'], 'S02')
        self.assertAlmostEqual(sd['body_still_total_s'], 2.5, places=2)
        # S03 (7.5s info) flagged, S04 (7.5s reaction) NOT flagged!
        self.assertEqual([x['shot'] for x in sd['long_hold_density_risks']], ['S03'])
        self.assertEqual(cr['release_stage'], 'blocked')
        self.assertTrue(any('action_beat' in hb for hb in cr['hard_blockers']))

        # 2. Non-commercial genre (explainer) or intentional static showcase is NOT blanket-flagged
        plan_exp = {
            'schema_version': 2,
            'name': 'explainer-still-ok',
            'style_profile': 'explainer_horizontal',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(still_a), 'start': 0.0, 'duration': 3.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'E1', 'role': 'info'}},
                {'path': str(still_end), 'start': 3.0, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'E2', 'role': 'finale'}},
            ],
        }
        ep = self.root / 'plan_exp.json'
        ep.write_text(json.dumps(plan_exp, ensure_ascii=False), encoding='utf-8')
        norm_e, probes_e, _ = core.validate_plan(ep)
        sd_e = revision_review.analyze_shot_density_and_motion(
            norm_e, [c for c in norm_e['clips'] if c['track'] == 'video'], probes_e, profile_name='explainer_horizontal',
        )
        self.assertEqual(sd_e['status'], 'ok')
        self.assertEqual(sd_e['body_still_count'], 0)

        # Commercial intentional static showcase is also respected
        plan_static_ok = {
            'schema_version': 2,
            'name': 'commercial-intentional-still',
            'style_profile': 'commercial',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(still_a), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'C1', 'role': 'info', 'cut_motivation': '静态展示产品参数海报'}},
                {'path': str(still_end), 'start': 2.0, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'C2', 'role': 'finale'}},
            ],
        }
        sp = self.root / 'plan_static_ok.json'
        sp.write_text(json.dumps(plan_static_ok, ensure_ascii=False), encoding='utf-8')
        norm_s, probes_s, _ = core.validate_plan(sp)
        sd_s = revision_review.analyze_shot_density_and_motion(
            norm_s, [c for c in norm_s['clips'] if c['track'] == 'video'], probes_s, profile_name='commercial',
        )
        self.assertEqual(sd_s['body_still_count'], 0)

    def test_finalize_live_blocks_tampered_still_action_beat(self):
        still_a = _make_png(self.root / 'still_live.png', (80, 90, 100))
        plan_p = self.root / 'live_still_plan.json'
        plan_p.write_text(json.dumps({
            'schema_version': 2, 'name': 'live-still',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(still_a), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'S1', 'action_beat': '液体倾倒动作'}},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        bdir = self.root / 'build_live'
        exp_p = bdir / 'out.mp4'
        open_engine.build(plan_p, bdir, export_path=exp_p)
        adir = self.root / 'audit_live'
        rc = audit_project.main(['--plan', str(plan_p), '--build-dir', str(bdir), '--export', str(exp_p), '--out', str(adir)])
        self.assertEqual(rc, 0)
        audit_json = adir / 'audit-report.json'
        doc = json.loads(audit_json.read_text(encoding='utf-8'))
        # Strip hard_blockers on disk — finalize_delivery MUST still live-block!
        doc['creative_review']['hard_blockers'] = []
        doc['creative_review'].pop('revision_review', None)
        audit_json.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        rev = {
            'export_sha256': file_hash.sha256(exp_p),
            'reviewer_actor': 'user',
            'continuous_audiovisual_review': {
                'verdict': 'approved', 'watched_full_duration': True, 'listened_full_audio': True,
                'notes': '已从头到尾播放检查完整画面和节奏确认正常。',
            },
            'user_final_acceptance': {'accepted': True, 'statement': '已亲自看完确认同意作为正式终版交付。'},
            'role_reviews': {
                'director': {'verdict': 'approved', 'notes': '叙事主线清晰节奏平稳。'},
                'cinematographer': {'verdict': 'approved', 'notes': '画质曝光与构图稳定连贯。'},
                'editor': {'verdict': 'approved', 'notes': '切点衔接平整无突兀跳变。'},
                'art_director': {'verdict': 'not_applicable', 'notes': '无图文叠层需要评审。'},
                'sound_director': {'verdict': 'not_applicable', 'notes': '本片无音轨流不适用。'},
                'audience': {'verdict': 'approved', 'notes': '观众视角观感清楚顺畅。'},
            },
            'resolved_attentions': [
                {'attention_index': i, 'verdict': 'approved', 'resolution': '已逐条核对确认对应问题已核处。'}
                for i in range(len(doc.get('attention_reasons') or []))
            ],
        }
        with self.assertRaisesRegex(ValueError, '动态动作与静图硬阻断'):
            creative_review.finalize_delivery(audit_json, exp_p, rev, self.root / 'receipt_still.json')

    def test_on_screen_cue_clear_window_transcript_proxy_and_ambiguity(self):
        v1 = _make_video(self.root / 'a.mp4', duration=6.0)
        v2 = _make_video(self.root / 'b.mp4', duration=6.0)
        exp_sha = file_hash.sha256(v1)

        # Transition on clip[1]: 12f center at 5.0s (24fps => clear_start = 5.25s)
        plan_early = {
            'schema_version': 2, 'name': 'av-early',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(v1), 'start': 0.0, 'duration': 5.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'H1', 'scene_id': 'archival'}},
                {'path': str(v2), 'start': 5.0, 'duration': 4.0, 'track': 'video', 'volume': 0.0,
                 'transition': {'name': 'blur_dissolve', 'frames': 12, 'edge': 'in', 'align': 'center'},
                 'editorial': {'shot_id': 'M1', 'scene_id': 'table', 'on_screen_cue': '让我们共同举杯'}},
            ],
            'captions': [
                {'kind': 'graphic', 'text': '让我们共同举杯', 'start': 4.6, 'duration': 1.5, 'font': 'Microsoft YaHei', 'size': 28},
            ],
        }
        # Caption proxy detects early onset (4.6s < clear_start 5.25s) and marks listening_verified=False
        av_early = revision_review.analyze_av_alignment(plan_early, plan_early['clips'])
        chk = av_early['on_screen_cue_checks'][0]
        self.assertEqual(chk['status'], 'misaligned_early_caption_proxy')
        self.assertEqual(chk['evidence_source'], 'caption_proxy')
        self.assertFalse(chk['listening_verified'])
        self.assertAlmostEqual(chk['clear_window'][0], 5.25, places=3)
        self.assertEqual(chk['actual_scene_at_cue'], 'archival')

        # Bound transcript with word-level timestamp inside clear window (5.50s >= 5.25s) => aligned!
        tr_json = self.root / 'tr_bound.json'
        tr_json.write_text(json.dumps({
            'audio_sha256': exp_sha,
            'segments': [{
                'start': 4.5, 'end': 6.8,
                'text': '好，让我们共同举杯',
                'words': [
                    {'word': '好', 'start': 4.5, 'end': 4.8},
                    {'word': '让我们共同举杯', 'start': 5.5, 'end': 6.8},
                ],
            }],
        }, ensure_ascii=False), encoding='utf-8')
        tr_info = creative_review._load_verified_transcript(tr_json, export_probe={'sha256': exp_sha})
        av_ok = revision_review.analyze_av_alignment(plan_early, plan_early['clips'], verified_transcript=tr_info)
        self.assertEqual(av_ok['on_screen_cue_checks'][0]['status'], 'timing_aligned_transcript')

        # Mid-segment WITHOUT word timestamps must NOT falsely pass as aligned!
        tr_no_words = self.root / 'tr_nowords.json'
        tr_no_words.write_text(json.dumps({
            'audio_sha256': exp_sha,
            'segments': [{'start': 5.3, 'end': 7.0, 'text': '前奏说明后，让我们共同举杯'}],
        }, ensure_ascii=False), encoding='utf-8')
        tr_nw_info = creative_review._load_verified_transcript(tr_no_words, export_probe={'sha256': exp_sha})
        av_nw = revision_review.analyze_av_alignment(plan_early, plan_early['clips'], verified_transcript=tr_nw_info)
        self.assertEqual(av_nw['on_screen_cue_checks'][0]['status'], 'segment_not_leading_word')

        # Duplicate cue on timeline stays ambiguous/unverified
        plan_dup = json.loads(json.dumps(plan_early))
        plan_dup['captions'].append({'kind': 'graphic', 'text': '让我们共同举杯', 'start': 7.0, 'duration': 1.0, 'font': 'Microsoft YaHei', 'size': 28})
        av_dup = revision_review.analyze_av_alignment(plan_dup, plan_dup['clips'])
        self.assertEqual(av_dup['on_screen_cue_checks'][0]['status'], 'ambiguous_duplicate_cue')

        # Pure voiceover with required_speech (no on_screen_cue) is NOT treated as misaligned on-screen cue
        plan_vo = {
            'schema_version': 2, 'name': 'vo-jcut',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(v1), 'start': 0.0, 'duration': 5.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'V1', 'scene_id': 's1', 'required_speech': ['品牌故事']}},
            ],
            'captions': [{'kind': 'graphic', 'text': '品牌故事', 'start': 0.5, 'duration': 1.5, 'font': 'Microsoft YaHei', 'size': 28}],
        }
        av_vo = revision_review.analyze_av_alignment(plan_vo, plan_vo['clips'])
        self.assertEqual(av_vo['on_screen_cue_checks'], [])
        self.assertEqual(av_vo['warnings'], [])

    def test_export_observed_cuts_inside_clip_and_carried_element_unmasked(self):
        cut_vid = _make_two_shot_cut_video(self.root / 'two_shot.mp4', dur_a=1.5, dur_b=1.5, fps=24)
        note_png = _make_png(self.root / 'note.png', (20, 20, 20))

        # Case A: Unsplit clip with internal cut at 1.5s => flagged as inside_clip
        plan_a = self.root / 'plan_inside.json'
        plan_a.write_text(json.dumps({
            'schema_version': 2, 'name': 'inside-cut',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(cut_vid), 'start': 0.0, 'duration': 3.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'RAW1'}},
            ],
        }), encoding='utf-8')
        out_a = self.root / 'audit_inside'
        rc_a = audit_project.main(['--plan', str(plan_a), '--export', str(cut_vid), '--out', str(out_a)])
        self.assertEqual(rc_a, 0)
        rep_a = json.loads((out_a / 'audit-report.json').read_text(encoding='utf-8'))
        eoc_a = rep_a['connection_qc']['export_observed_cuts']
        self.assertEqual(eoc_a['status'], 'attention')
        self.assertTrue(eoc_a['inside_clip_cuts'])
        self.assertTrue(eoc_a['untransitioned_review_cuts'])
        self.assertIn(1, rep_a['review_gate']['flagged_seconds'])
        self.assertTrue(any(it.get('kind') == 'untransitioned_export_cut' for it in rep_a['triage']['post_fix']))
        # Ensure warning does NOT contain legacy substrings skipped by finalize_delivery L1860
        cut_warns = eoc_a['warnings']
        self.assertTrue(cut_warns)
        for w in cut_warns:
            self.assertNotIn('hard cut', w.lower())
            self.assertNotIn('cut-boundary', w.lower())
            self.assertNotIn('cut_jump', w.lower())

        # Case B: Same-source timeline split at 1.5s masked by note carried_element => STILL flagged!
        plan_b = self.root / 'plan_masked.json'
        plan_b.write_text(json.dumps({
            'schema_version': 2, 'name': 'masked-cut',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': str(cut_vid), 'start': 0.0, 'source_in': 0.0, 'duration': 1.5, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'D1'}},
                {'path': str(cut_vid), 'start': 1.5, 'source_in': 1.5, 'duration': 1.5, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'D2'}},
                {'path': str(note_png), 'start': 0.2, 'duration': 2.0, 'track': 'note', 'volume': 0.0},
            ],
        }), encoding='utf-8')
        out_b = self.root / 'audit_masked'
        rc_b = audit_project.main(['--plan', str(plan_b), '--export', str(cut_vid), '--out', str(out_b)])
        self.assertEqual(rc_b, 0)
        rep_b = json.loads((out_b / 'audit-report.json').read_text(encoding='utf-8'))
        eoc_b = rep_b['connection_qc']['export_observed_cuts']
        self.assertEqual(eoc_b['status'], 'attention')
        self.assertTrue(any(c.get('masked_by_carried_element') and c.get('same_source_file') for c in eoc_b['timeline_boundary_cuts']))

        # Case C: Plan-only audit (no export) reports export_observed_cuts as not_run
        out_c = self.root / 'audit_noexp'
        rc_c = audit_project.main(['--plan', str(plan_b), '--out', str(out_c)])
        self.assertEqual(rc_c, 0)
        rep_c = json.loads((out_c / 'audit-report.json').read_text(encoding='utf-8'))
        self.assertEqual(rep_c['connection_qc']['export_observed_cuts']['status'], 'not_run')
        self.assertEqual(rep_c['creative_review']['revision_review']['export_observed_cuts_summary']['status'], 'not_run')

    def test_ambience_loop_qc_periods_speed_offset_and_negative_controls(self):
        sr = 8000
        rng = np.random.default_rng(42)

        # 1. Tiled 2.40s noisy ambience (not 3.25s!) with 1.0s unique prefix -> test source_in & speed=2.0
        prefix = rng.normal(0.0, 0.05, int(1.0 * sr))
        unit_24 = rng.normal(0.0, 0.12, int(2.40 * sr))
        # Modulate slightly so envelope varies like real crowd/ambience
        t_u = np.arange(len(unit_24)) / sr
        unit_24 *= (0.4 + 0.6 * np.abs(np.sin(2.0 * np.pi * 0.9 * t_u)))
        tiled_24 = np.concatenate([prefix, np.tile(unit_24, 5)])
        wav_loop = _write_wav(self.root / 'amb_loop_24.wav', tiled_24, sr=sr)

        # 2. Non-periodic random ambience
        wav_rand = _write_wav(self.root / 'amb_rand.wav', rng.normal(0.0, 0.08, int(12.0 * sr)), sr=sr)
        # 3. Pure sine tone (stationary)
        t_sin = np.arange(int(10.0 * sr)) / sr
        wav_sine = _write_wav(self.root / 'amb_sine.wav', 0.15 * np.sin(2.0 * np.pi * 220.0 * t_sin), sr=sr)
        # 4. Near-silent
        wav_silent = _write_wav(self.root / 'amb_silent.wav', np.zeros(int(6.0 * sr)), sr=sr)
        # 5. Short (<2.2s)
        wav_short = _write_wav(self.root / 'amb_short.wav', rng.normal(0.0, 0.1, int(1.5 * sr)), sr=sr)
        # 6. Music track (tiled, MUST be excluded from ambience loop scan!)
        wav_music = _write_wav(self.root / 'music_loop.wav', np.tile(unit_24, 4), sr=sr)

        plan = {
            'audio': [
                {'path': str(wav_loop), 'track': 'ambience_main', 'start': 2.0, 'source_in': 1.0, 'duration': 6.0, 'speed': 2.0, 'volume': 0.8},
                {'path': str(wav_rand), 'track': 'ambience_clean', 'start': 0.0, 'duration': 10.0, 'volume': 0.8},
                {'path': str(wav_sine), 'track': 'room_tone', 'start': 0.0, 'duration': 10.0, 'volume': 0.8},
                {'path': str(wav_silent), 'track': 'atmo_quiet', 'start': 0.0, 'duration': 6.0, 'volume': 0.8},
                {'path': str(wav_short), 'track': 'ambience_short', 'start': 0.0, 'duration': 1.5, 'volume': 0.8},
                {'path': str(wav_music), 'track': 'music', 'start': 0.0, 'duration': 9.0, 'volume': 0.7},
            ],
        }
        res = revision_review.analyze_ambience_loop_qc(plan, {})
        self.assertEqual(res['status'], 'attention')
        self.assertEqual(res['checked_tracks'], 5)  # music excluded!
        self.assertEqual(len(res['flagged_tracks']), 1)
        fl = res['flagged_tracks'][0]
        self.assertEqual(fl['track'], 'ambience_main')
        # Source period = 2.40s, speed = 2.0 => timeline period = 1.20s!
        self.assertAlmostEqual(fl['source_period_s'], 2.40, delta=0.05)
        self.assertAlmostEqual(fl['period_s'], 1.20, delta=0.05)
        self.assertGreaterEqual(fl['cycles_observed'], 3)
        by_tr = {t['track']: t['status'] for t in res['tracks']}
        self.assertEqual(by_tr['ambience_clean'], 'ok')
        self.assertEqual(by_tr['room_tone'], 'stationary_tone_skipped')
        self.assertEqual(by_tr['atmo_quiet'], 'near_silent_skipped')
        self.assertEqual(by_tr['ambience_short'], 'too_short')

        # Unreadable ambience file => unverified_decode_error (NEVER ok!)
        bad_wav = self.root / 'broken.wav'
        bad_wav.write_bytes(b'not-a-valid-wav')
        res_err = revision_review.analyze_ambience_loop_qc(
            {'audio': [{'path': str(bad_wav), 'track': 'ambience', 'start': 0.0, 'duration': 5.0, 'volume': 0.8}]}, {},
        )
        self.assertEqual(res_err['status'], 'unverified_error')
        self.assertTrue(res_err['warnings'])

        # Disabled export audio => not_applicable
        res_noa = revision_review.analyze_ambience_loop_qc({'export': {'audio': False}, 'audio': plan['audio']}, {})
        self.assertEqual(res_noa['status'], 'not_applicable')

    def test_revision_checks_history_isolation_anti_fake_evidence_and_hash_compat(self):
        v1 = _make_video(self.root / 'clip.mp4', duration=2.0)

        # 1. Old plan without new fields must NOT gain default keys (preserves plan_content_sha256!)
        old_plan_p = self.root / 'old_plan.json'
        old_plan_p.write_text(json.dumps({
            'schema_version': 2, 'name': 'compat-hash',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [{'path': str(v1), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                       'editorial': {'shot_id': 'S1', 'role': 'hook'}}],
        }), encoding='utf-8')
        norm_old, _, _ = core.validate_plan(old_plan_p)
        self.assertNotIn('revision_checks', norm_old)
        self.assertNotIn('action_beat', norm_old['clips'][0]['editorial'])
        self.assertNotIn('on_screen_cue', norm_old['clips'][0]['editorial'])
        self.assertNotIn('voice_direction', norm_old['clips'][0]['editorial'])

        # 2. revision_checks rejects placeholders, empty arrays, and overly long chat pastes
        with self.assertRaises(ValueError):
            revision_review.validate_revision_checks([])
        with self.assertRaises(ValueError):
            revision_review.validate_revision_checks(['通过'])
        with self.assertRaises(ValueError):
            revision_review.validate_revision_checks(['很长' * 120])
        valid_rc = revision_review.validate_revision_checks(['核对开场回彩时机', '核对开场回彩时机', '核查环境声无循环'])
        self.assertEqual(valid_rc, ['核对开场回彩时机', '核查环境声无循环'])

        # 3. Same-dir prior memory loads ONLY rejected/needs_revision, ignores accepted, and never leaks across sibling dirs!
        proj_a = self.root / 'proj_a'
        proj_b = self.root / 'proj_b'
        proj_a.mkdir()
        proj_b.mkdir()
        plan_a = proj_a / 'edit-plan.json'
        plan_a.write_text(json.dumps({
            'schema_version': 2, 'name': 'proj-a',
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [{'path': str(v1), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'volume': 0.0,
                       'editorial': {'shot_id': 'A1', 'role': 'reaction'}}],
            'overlays': [{'name': 'try_pixel', 'track': 'ov', 'start': 0.1, 'duration': 1.5,
                          'recipe': 'pixel_type_converge', 'params': {'text': '归潮'}}],
        }), encoding='utf-8')
        bdir_a = proj_a / 'build'
        exp_a = bdir_a / 'out.mp4'
        open_engine.build(plan_a, bdir_a, export_path=exp_a)
        adir_a = proj_a / 'audit-v1'
        self.assertEqual(
            audit_project.main(['--plan', str(plan_a), '--build-dir', str(bdir_a), '--export', str(exp_a), '--out', str(adir_a)]),
            0,
        )
        audit_a = adir_a / 'audit-report.json'
        ad_doc = json.loads(audit_a.read_text(encoding='utf-8'))
        # Pick the export_verified overlay review item to test strict user_review rejected/accepted
        item0 = next(it for it in ad_doc['edit_review']['items'] if it.get('implementation_status') == 'export_verified')
        # Record one rejected issue and one accepted feedback
        edit_review.record_edit_feedback(audit_a, {
            'item_id': item0['item_id'],
            'source': 'user_review',
            'outcome': 'rejected',
            'evidence_basis': ['human_watch_listen'],
            'condition': '对话段',
            'observation': '背景环境声循环重复明显需要替换',
            'next_action_code': 'adjust_audio_offset',
        })
        edit_review.record_edit_feedback(audit_a, {
            'item_id': item0['item_id'],
            'source': 'user_review',
            'outcome': 'accepted',
            'evidence_basis': ['human_watch_listen'],
            'condition': '片头段',
            'observation': '这段色调舒服可以保留',
            'next_action_code': 'keep_current',
        })
        # Binary-only observation claiming visual check MUST be rejected!
        with self.assertRaises(ValueError):
            edit_review.record_edit_feedback(audit_a, {
                'item_id': item0['item_id'],
                'source': 'agent_visual_check',
                'outcome': 'observed',
                'evidence_basis': ['rendered_frames'],
                'condition': '片头段',
                'observation': 'Showing binary file of type image/jpeg 已目视确认清晰',
                'next_action_code': 'keep_current',
            })
        # Same binary-only phrase also rejected by creative_review._is_substantive_text
        self.assertFalse(creative_review._is_substantive_text('Showing binary file of type image/png，已确认瓶标文字正确。'))
        self.assertTrue(creative_review._is_substantive_text('已实看高清渲染帧并完整试听，配音自然无循环。'))

        hist_a = revision_review.collect_revision_history(None, project_dir=proj_a)
        self.assertEqual(len(hist_a['same_dir_prior_issues']), 1)
        self.assertIn('背景环境声循环', hist_a['same_dir_prior_issues'][0]['observation'])
        # Sibling project B must NOT see proj_a's issues!
        hist_b = revision_review.collect_revision_history(None, project_dir=proj_b)
        self.assertEqual(hist_b['same_dir_prior_issues'], [])

        # 4. prompt-craft route --stage edit surfaces revision_review; storyboard stays clean
        rt_edit = prompt_craft.recommend_workflow(
            None,
            brief='补镜要真实动作提高信息密度，举杯开口画面要对位，去掉循环笑声和硬切',
            stage='edit',
            project_dir=proj_a,
        )
        self.assertIn('revision_review', rt_edit)
        domains = {c['domain'] for c in rt_edit['revision_review']['brief_derived_checks']}
        self.assertTrue({'shot_density_motion', 'av_alignment', 'cuts_transitions', 'audio_voice_mix'}.issubset(domains))
        self.assertEqual(len(rt_edit['revision_review']['prior_project_feedback']), 1)

        rt_sb = prompt_craft.recommend_workflow(None, brief='普通静物展示镜头', stage='storyboard')
        self.assertNotIn('revision_review', rt_sb)

        # 5. canvas_store episode isolation for revision_checks + editorial carry
        eng_dir = self.root / 'eng_canvas'
        proj = canvas_store.create_project('RevIso', engine_dir=eng_dir)
        pid = proj['project']['id']
        rev0 = proj['canvas']['revision']
        b1 = self.root / 'board_ep1.json'
        b1.write_text(json.dumps({
            'episode': 'ep1',
            'revision_checks': ['复查第一集开头口号对位'],
            'shots': [{'id': 'S1', 'duration': 2.0, 'action_beat': '工人挥手', 'on_screen_cue': '开场白', 'voice_direction': '现场真诚口吻'}],
        }, ensure_ascii=False), encoding='utf-8')
        imp1 = canvas_store.import_storyboard(pid, b1, expected_revision=rev0, engine_dir=eng_dir)
        b2 = self.root / 'board_ep2.json'
        b2.write_text(json.dumps({
            'episode': 'ep2',
            'shots': [{'id': 'S2', 'duration': 2.0}],
        }, ensure_ascii=False), encoding='utf-8')
        imp2 = canvas_store.import_storyboard(pid, b2, expected_revision=imp1['revision'], engine_dir=eng_dir)
        # Attach approved videos to both shots and export each episode separately
        rev_cur = imp2['revision']
        for sid in ('S1', 'S2'):
            up = canvas_store.upsert_node(
                pid, node_id=sid, kind='video', file_path=str(v1), approved=True,
                expected_revision=rev_cur, engine_dir=eng_dir,
            )
            rev_cur = up['revision']
        ep1_out = self.root / 'ep1_plan.json'
        ep2_out = self.root / 'ep2_plan.json'
        canvas_store.export_edit_plan(pid, ep1_out, episode='ep1', engine_dir=eng_dir)
        canvas_store.export_edit_plan(pid, ep2_out, episode='ep2', engine_dir=eng_dir)
        p1 = json.loads(ep1_out.read_text(encoding='utf-8'))
        p2 = json.loads(ep2_out.read_text(encoding='utf-8'))
        self.assertEqual(p1.get('revision_checks'), ['复查第一集开头口号对位'])
        self.assertEqual(p1['clips'][0]['editorial']['action_beat'], '工人挥手')
        self.assertEqual(p1['clips'][0]['editorial']['on_screen_cue'], '开场白')
        self.assertEqual(p1['clips'][0]['editorial']['voice_direction'], '现场真诚口吻')
        self.assertNotIn('revision_checks', p2)

    def test_review_edge_cases_generic_signals_full_map_words_evidence_and_precision(self):
        # 1. Generic signals: bare action word '举杯' alone does NOT trigger av_alignment brief or on-camera heuristic
        rt_action_only = revision_review.build_route_revision_review('举杯后放下玻璃杯')
        self.assertNotIn('av_alignment', {c['domain'] for c in rt_action_only['brief_derived_checks']})
        v1_generic = [
            {'path': 'a.mp4', 'start': 0.0, 'duration': 5.0, 'editorial': {'shot_id': 'S1', 'scene_id': 'A', 'cut_motivation': '人物动作过渡'}},
            {'path': 'b.mp4', 'start': 5.0, 'duration': 4.0, 'editorial': {'shot_id': 'S2', 'scene_id': 'B', 'cut_motivation': '人物举杯起身致敬'}},
        ]
        av_bare = revision_review.analyze_av_alignment(
            {'captions': [{'start': 4.2, 'duration': 1.0, 'text': '第一句'}]}, v1_generic,
        )
        self.assertEqual(av_bare['cross_scene_lead_advisories'], [])

        # 2. Full >40 dialogue_cue_scene_map output, gap handling, uncertain transition next_clear_s=None,
        #    and unannotated cues still checked even when another clip declares on_screen_cue
        rows = [{'start': i + 0.25, 'duration': 0.5, 'text': f'字幕{i:02d}'} for i in range(41)]
        rows.append({'start': 45.5, 'duration': 0.5, 'text': '空档外字幕'})
        v1_long = [
            {'path': 'a.mp4', 'start': 0.0, 'duration': 41.0,
             'editorial': {'shot_id': 'L1', 'scene_id': 'A', 'on_screen_cue': '字幕00', 'cut_motivation': '尾句声先入'}},
            {'path': 'b.mp4', 'start': 41.0, 'duration': 2.0,
             'transition': {'name': 'blur_dissolve', 'edge': 'in'},
             'editorial': {'shot_id': 'L2', 'scene_id': 'B', 'cut_motivation': '正面口型接续'}},
        ]
        av_long = revision_review.analyze_av_alignment({'captions': rows}, v1_long)
        self.assertEqual(av_long['dialogue_cue_scene_map_count'], 42)
        self.assertIn('dialogue_cue_scene_map', av_long)
        self.assertEqual(len(av_long['dialogue_cue_scene_map']), 42)
        row40 = av_long['dialogue_cue_scene_map'][40]
        self.assertEqual(row40['time_s'], 40.25)
        self.assertEqual(row40['shot'], 'L1')
        self.assertEqual(row40['evidence_source'], 'caption_proxy')
        self.assertEqual(row40['next_shot'], 'L2')
        self.assertEqual(row40['next_scene'], 'B')
        self.assertEqual(row40['next_cut_s'], 41.0)
        self.assertIsNone(row40['next_clear_s'])
        gap_row = av_long['dialogue_cue_scene_map'][41]
        self.assertIsNone(gap_row['shot'])
        self.assertIsNone(gap_row['scene_id'])
        # Cue #40 (40.25s) must STILL trigger cross-scene lead advisory even though L1 has on_screen_cue='字幕00'
        self.assertTrue(any(abs(a['time_s'] - 40.25) < 1e-3 for a in av_long['cross_scene_lead_advisories']))

        # 3. Word-level matching: missing target word timestamp MUST NOT borrow previous word start;
        #    duplicate occurrence within same segment MUST be ambiguous; bound transcript must not re-read disk JSON.
        m_missing_ts = revision_review._match_cue_in_items(
            '开场',
            [{'start': 4.0, 'end': 6.0, 'text': '这里是开场', 'words': [{'word': '这里是', 'start': 4.0}, {'word': '开场'}]}],
        )
        self.assertEqual(len(m_missing_ts), 1)
        self.assertFalse(m_missing_ts[0]['leading_word_verified'])

        m_dup_same = revision_review._match_cue_in_items(
            '开场',
            [{'start': 4.0, 'end': 7.0, 'text': '开场之后再说开场', 'words': [
                {'word': '开场', 'start': 4.0}, {'word': '之后再说', 'start': 4.8}, {'word': '开场', 'start': 6.0},
            ]}],
        )
        self.assertGreaterEqual(len(m_dup_same), 2)

        tr_p = self.root / 'tr_mem_only.json'
        fake_sha = 'a' * 64
        tr_p.write_text(json.dumps({
            'audio_sha256': fake_sha,
            'segments': [{
                'start': 4.0, 'end': 6.5, 'text': '好，开始说话',
                'words': [{'word': '好', 'start': 4.0}, {'word': '开始说话', 'start': 5.4}],
            }],
        }, ensure_ascii=False), encoding='utf-8')
        tr_bound = creative_review._load_verified_transcript(tr_p, export_probe={'sha256': fake_sha})
        # Mutate disk file after verified load — analyze_av_alignment must use already-verified in-memory words!
        tr_p.write_text('{"corrupted": true}', encoding='utf-8')
        plan_mem = {
            'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'clips': [
                {'path': 'a.mp4', 'start': 0.0, 'duration': 5.0, 'editorial': {'shot_id': 'H1', 'scene_id': 'A'}},
                {'path': 'b.mp4', 'start': 5.0, 'duration': 4.0,
                 'transition': {'name': 'blur_dissolve', 'frames': 12, 'edge': 'in', 'align': 'center'},
                 'editorial': {'shot_id': 'M1', 'scene_id': 'B', 'on_screen_cue': '开始说话'}},
            ],
        }
        av_mem = revision_review.analyze_av_alignment(plan_mem, plan_mem['clips'], verified_transcript=tr_bound)
        self.assertEqual(av_mem['on_screen_cue_checks'][0]['status'], 'timing_aligned_transcript')

        # 4. Anti-fake-evidence: bare MIME, 只看波形, 只跑ASR rejected; genuine observations & honest technical_qc allowed
        for bad_txt in (
            'image/png',
            '  image/jpeg。 ',
            '只返回了 image/png 确认无误',
            '只看波形就确认配音没问题',
            '只跑ASR就能确认原声情绪合适',
            '仅凭退出码判断成片质量合格',
        ):
            self.assertIsNotNone(revision_review.contradictory_evidence_reason(bad_txt), bad_txt)
            self.assertFalse(creative_review._is_substantive_text(bad_txt), bad_txt)

        for ok_txt in (
            '看到 image/png 文件后实看样张，文字边缘完整无锯齿。',
            '不仅看了波形还实际听完并确认声音自然贴合角色。',
        ):
            self.assertIsNone(revision_review.contradictory_evidence_reason(ok_txt), ok_txt)
            self.assertTrue(creative_review._is_substantive_text(ok_txt), ok_txt)

        # Honest technical_qc / audio_waveform observation (not claiming accepted/human_watch_listen) stays allowed
        self.assertIsNone(edit_review._evidence_basis_rejection_reason(
            'agent_visual_check', 'needs_revision', ['audio_waveform', 'technical_qc'],
            observation='仅跑了波形周期检测发现 3.25s 循环风险，待人工实听确认。',
        ))

        # 5. Video GIF (probe.kind='video') is NOT misclassified as still; raw sum avoids rounding drift;
        #    explicit info role on final clip in commercial is NOT silently exempted as tail endcard
        sd_gif = revision_review.analyze_shot_density_and_motion(
            {'style_profile': 'commercial'},
            [{'path': 'act.gif', 'start': 0.0, 'duration': 3.0, 'editorial': {'shot_id': 'G1', 'action_beat': '液体倾倒'}}],
            {'act.gif': {'kind': 'video'}},
            profile_name='commercial',
        )
        self.assertEqual(sd_gif['hard_blockers'], [])
        self.assertEqual(sd_gif['body_still_count'], 0)

        frac_clips = [
            {'path': f'st_{i}.png', 'start': i * (25.25 / 12), 'duration': 25.25 / 12,
             'editorial': {'shot_id': f'ST{i}', 'role': 'info'}}
            for i in range(12)
        ]
        sd_frac = revision_review.analyze_shot_density_and_motion(
            {'style_profile': 'commercial'}, frac_clips, {}, profile_name='commercial',
        )
        # All 12 clips have role='info' (none is finale/endcard), and raw sum is exactly 25.25 (not 25.251)
        self.assertEqual(sd_frac['body_still_count'], 12)
        self.assertAlmostEqual(sd_frac['body_still_total_s'], 25.25, places=3)


if __name__ == '__main__':
    unittest.main()
