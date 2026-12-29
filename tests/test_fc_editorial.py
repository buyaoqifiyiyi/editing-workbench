"""Comprehensive unit and deterministic timeline-execution tests for all 36 FC editorial recipes + clean_dialogue_trim."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for _p in (str(ROOT / 'src'), str(SCRIPTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from openedit_engine import api, fc_editorial  # noqa: E402
import edit_decisions  # noqa: E402
import edit_review  # noqa: E402
import editorial_ops  # noqa: E402
import knowledge_router  # noqa: E402
import runtime_core as core  # noqa: E402


def _run_ff(args: list[str]) -> None:
    proc = subprocess.run(
        [core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', *args],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f'ffmpeg failed: {proc.stderr}')


def _make_color_vid(path: Path, dur: float, color: str = '#224466', fps: int = 30, size: str = '320x180') -> Path:
    _run_ff([
        '-f', 'lavfi', '-i', f'color=c={color}:s={size}:r={fps}:d={dur:.3f}',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-t', f'{dur:.3f}', str(path),
    ])
    return path


def _make_moving_vid(
    path: Path, dur: float, direction: int = 1, *, ramp: str = 'up', fps: int = 30, size: str = '320x180',
) -> Path:
    """Textured 2D random checkerboard scrolling smoothly without wrap-around so Farneback optical flow is genuine."""
    import numpy as np
    from PIL import Image
    w, h = (int(x) for x in size.split('x'))
    tex_w = w + 640
    tex_p = path.with_suffix('.tex.png')
    rng = np.random.default_rng(42 + abs(direction) + (0 if ramp == 'up' else 7))
    grid = (rng.integers(0, 2, size=(h // 10, tex_w // 10)) * 200 + 25).astype(np.uint8)
    tex = np.repeat(np.repeat(grid, 10, axis=0), 10, axis=1)[:h, :tex_w]
    rgb = np.stack([tex, np.roll(tex, 4, axis=1), np.roll(tex, 4, axis=0)], axis=2)
    Image.fromarray(rgb).save(tex_p)
    if direction == 0:
        expr = '180'
    elif direction > 0:
        # Strictly rightward motion (crop x decreases): 'up' accelerates with t, 'down' decelerates with t
        disp = '22*t+24*t*t' if ramp == 'up' else '165*t-18*t*t'
        expr = f'clip(600-({disp})\\,0\\,iw-{w})'
    else:
        # Strictly leftward motion (crop x increases)
        expr = f'clip(20+(90*t)\\,0\\,iw-{w})'
    _run_ff([
        '-loop', '1', '-r', str(fps), '-t', f'{dur:.3f}', '-i', str(tex_p),
        '-vf', f'crop=w={w}:h={h}:x={expr}:y=0',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-t', f'{dur:.3f}', str(path),
    ])
    return path


def _make_occlusion_vid(path: Path, dur: float, occ_t: float, fps: int = 30, size: str = '320x180') -> Path:
    # Textured testsrc2 except a full-frame dark foreground wipe covering [occ_t-0.12, occ_t+0.12]
    _run_ff([
        '-f', 'lavfi', '-i',
        f"testsrc2=s={size}:r={fps}:d={dur:.3f},drawbox=x=0:y=0:w=iw:h=ih:color=black@1:t=fill:enable='between(t,{occ_t-0.12:.3f},{occ_t+0.12:.3f})'",
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-t', f'{dur:.3f}', str(path),
    ])
    return path


def _make_shape_vid(path: Path, dur: float, match_t: float, off_xy: tuple[int, int] = (10, 10), fps: int = 30, size: str = '320x180') -> Path:
    # White centered box appears sharply around match_t (high shape_iou target); distinct disjoint corner box elsewhere
    ox, oy = off_xy
    _run_ff([
        '-f', 'lavfi', '-i',
        f"color=c=#101820:s={size}:r={fps}:d={dur:.3f},"
        f"drawbox=x=110:y=45:w=100:h=90:color=white:t=fill:enable='between(t,{match_t-0.15:.3f},{match_t+0.15:.3f})',"
        f"drawbox=x={ox}:y={oy}:w=30:h=30:color=white:t=fill:enable='not(between(t,{match_t-0.15:.3f},{match_t+0.15:.3f}))'",
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-t', f'{dur:.3f}', str(path),
    ])
    return path


def _make_wav(path: Path, dur: float, freq: float = 320.0, amp: float = 0.25, sr: int = 48000) -> Path:
    n = int(round(dur * sr))
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(32767 * amp * math.sin(2.0 * math.pi * freq * i / sr))
            frames.extend(struct.pack('<h', v))
        wf.writeframes(bytes(frames))
    return path


def _make_speech_pause_vid(path: Path, sr: int = 48000) -> Path:
    """Synthetic speech-like tone [0.1..1.1s] + dead silence [1.1..2.3s] + tone [2.3..3.4s] (not real semantics)."""
    wav_p = path.with_suffix('.wav')
    dur = 3.6
    n = int(round(dur * sr))
    with wave.open(str(wav_p), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            t = i / sr
            active = (0.10 <= t <= 1.05) or (2.35 <= t <= 3.40)
            v = int(32767 * 0.35 * math.sin(2.0 * math.pi * 240.0 * t)) if active else 0
            frames.extend(struct.pack('<h', v))
        wf.writeframes(bytes(frames))
    _run_ff([
        '-f', 'lavfi', '-i', f'color=c=#334455:s=320x180:r=30:d={dur:.3f}',
        '-i', str(wav_p),
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-shortest', str(path),
    ])
    return path


class FCEditorialSuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._td = tempfile.TemporaryDirectory(prefix='oe-fc36-assets-')
        cls.root = Path(cls._td.name)
        cls.v_a = _make_color_vid(cls.root / 'clip_a.mp4', 5.0, '#aa3333')
        cls.v_b = _make_color_vid(cls.root / 'clip_b.mp4', 5.0, '#33aa55')
        cls.v_c = _make_color_vid(cls.root / 'clip_c.mp4', 5.0, '#3355aa')
        cls.v_d = _make_color_vid(cls.root / 'clip_d.mp4', 5.0, '#aa8833')
        cls.v_e = _make_color_vid(cls.root / 'clip_e.mp4', 5.0, '#8833aa')
        cls.v_move_r1 = _make_moving_vid(cls.root / 'move_r1.mp4', 4.0, direction=1, ramp='up')
        cls.v_move_r2 = _make_moving_vid(cls.root / 'move_r2.mp4', 4.0, direction=1, ramp='down')
        cls.v_move_l = _make_moving_vid(cls.root / 'move_l.mp4', 4.0, direction=-1)
        cls.v_static_tex = _make_moving_vid(cls.root / 'static_tex.mp4', 4.0, direction=0)
        cls.v_occ_a = _make_occlusion_vid(cls.root / 'occ_a.mp4', 3.5, occ_t=2.2)
        cls.v_occ_b = _make_occlusion_vid(cls.root / 'occ_b.mp4', 3.5, occ_t=0.8)
        cls.v_shape_a = _make_shape_vid(cls.root / 'shape_a.mp4', 3.5, match_t=2.25, off_xy=(10, 10))
        cls.v_shape_b = _make_shape_vid(cls.root / 'shape_b.mp4', 3.5, match_t=0.75, off_xy=(275, 135))
        cls.v_dlg = _make_speech_pause_vid(cls.root / 'interview_pauses.mp4')
        cls.img_still = cls.root / 'still.png'
        _run_ff(['-f', 'lavfi', '-i', 'color=c=#223344:s=320x180:d=0.1', '-frames:v', '1', str(cls.img_still)])
        cls.a_sfx = _make_wav(cls.root / 'sfx_wave.wav', 6.0, 260.0)
        cls.a_amb = _make_wav(cls.root / 'room_amb.wav', 6.0, 140.0, 0.15)
        cls.a_bgm = _make_wav(cls.root / 'music_bed.wav', 8.0, 420.0, 0.25)
        cls.a_alt = _make_wav(cls.root / 'counter_sfx.wav', 5.0, 620.0, 0.20)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._td.cleanup()

    def _run_try(self, work: Path, name: str, plan: dict, brief: str, clip_idx: int = 0, inputs: dict | None = None):
        plan_p = work / f'{name}_base.json'
        out_p = work / f'{name}_cand.json'
        plan_p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding='utf-8')
        orig_sha = hashlib.sha256(plan_p.read_bytes()).hexdigest()
        res = editorial_ops.run_try_edit(type('A', (), {
            'plan': str(plan_p),
            'out': str(out_p),
            'brief': brief,
            'clip_index': clip_idx,
            'inputs': json.dumps(inputs, ensure_ascii=False) if inputs is not None else None,
        })())
        self.assertEqual(hashlib.sha256(plan_p.read_bytes()).hexdigest(), orig_sha, f'{name} mutated baseline plan')
        doc = json.loads(out_p.read_text(encoding='utf-8')) if out_p.is_file() else None
        return res, doc, plan_p, out_p

    def _base_plan(self, clips: list[dict], *, audio: list[dict] | None = None, captions: list[dict] | None = None,
                   layer_order: list[str] | None = None, style_profile: str | None = None, fps: int = 30) -> dict:
        p: dict = {
            'schema_version': 2,
            'name': 'fc_test_plan',
            'canvas': {'width': 320, 'height': 180, 'fps': fps},
            'clips': clips,
        }
        if audio is not None:
            p['audio'] = audio
        if captions is not None:
            p['captions'] = captions
        if layer_order is not None:
            p['layer_order'] = layer_order
        if style_profile is not None:
            p['style_profile'] = style_profile
        return p

    # 1. Catalog & API schema & 5 baseline natural-language prompts
    def test_catalog_schema_knowledge_and_five_baseline_prompts(self):
        self.assertEqual(len(fc_editorial.FC_FAMILIES), 6)
        self.assertEqual(len(fc_editorial.FC_RECIPES), 36)
        for fam in fc_editorial.FC_FAMILIES:
            self.assertEqual(len(fc_editorial.list_fc_recipes(family=fam)), 6)

        subs = api.OPERATION_SCHEMAS['editorial-ops']['subcommands']
        self.assertIn('list-fc-recipes', subs)
        self.assertEqual(tuple(subs['list-fc-recipes']['family']['choices']), fc_editorial.FC_FAMILIES)

        # Five pre-edit verified baseline natural-language prompts (NO recipe IDs!)
        cases = [
            ('先让观众看到她的表情，晚一点再看到手机里写的答案', 'delayed_reveal'),
            ('先给钥匙的特写再让人看清整间屋子', 'detail_first'),
            ('先越剪越快，最后突然停在他脸上', 'burst_hold'),
            ('这场争执结束了，给听的人多留一点反应时间', 'reaction_hold'),
            ('医生访谈保留原声，把句子中间多余的停顿剪掉', 'clean_dialogue_trim'),
        ]
        for brief, expected in cases:
            with self.subTest(brief=brief):
                r = knowledge_router.route_knowledge(brief=brief, stage='edit')
                self.assertEqual(r['executable_recipes'], [], brief)
                intents = [d.get('intent') for d in (r.get('edit_decisions') or [])]
                self.assertIn(expected, intents, (brief, r.get('edit_decisions')))
                self.assertTrue(any(item['intent'] == expected for item in (r.get('fc_recipes') or [])), r.get('fc_recipes'))

        # Search knowledge consistency across all 5 natural-language prompts, J-cut, negation, and advice-only
        for brief, expected in cases:
            with self.subTest(search_brief=brief):
                sk_b = api.search_knowledge(brief, limit=5)
                self.assertEqual(sk_b['executable_recipes'], [], brief)
                self.assertEqual([r['intent'] for r in sk_b.get('fc_recipes') or []], [expected], (brief, sk_b.get('fc_recipes')))
                self.assertIn('reference/fc-editorial', {h['guide'] for h in sk_b['results']})

        sk_jc = api.search_knowledge('J-cut', limit=3)
        self.assertIn('reference/fc-editorial', {h['guide'] for h in sk_jc['results']})
        self.assertTrue({'reference/creative-knowledge-audio', 'reference/creative-knowledge-techniques'}.intersection(
            h['guide'] for h in sk_jc['results']
        ), sk_jc['results'])
        self.assertEqual(api.search_knowledge('不要把配乐抽空', limit=5)['fc_recipes'], [])
        self.assertEqual(
            [r['intent'] for r in api.search_knowledge('只要建议，先让观众看到她的表情，晚一点再看到手机里写的答案', limit=5)['fc_recipes']],
            ['delayed_reveal'],
        )

    # 2. All 6 Narrative recipes via real natural-language try-edit
    def test_all_6_narrative_recipes_execute_distinct_timeline_edits(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-nar-') as tmp:
            w = Path(tmp)
            # 1) result_first (auto-inferred via editorial.role=finale, ZERO inputs!)
            p1 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'prep'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'role': 'action'}},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5, 'editorial': {'role': 'finale'}},
            ])
            r, doc, _, _ = self._run_try(w, 'result_first', p1, '开头先给结果再交代前面的原因')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_c.mp4', 'clip_a.mp4', 'clip_b.mp4'])
            self.assertEqual(doc.get('overlays') or [], [])

            # 2) flashback_insert (auto-inferred via state_group=past, ZERO inputs!)
            p2 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'state_group': 'present'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'state_group': 'present'}},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5, 'editorial': {'state_group': 'past'}},
            ])
            r, doc, _, _ = self._run_try(w, 'flashback', p2, '听到声音后切入一段过去回忆，再回到当下继续')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4', 'clip_b.mp4'])

            # 3) cross_cut (auto-inferred via 2 distinct scene_ids, ZERO inputs!)
            p3 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.0, 'editorial': {'scene_id': 's_door'}},
                {'path': str(self.v_b), 'start': 1.0, 'duration': 1.0, 'editorial': {'scene_id': 's_door'}},
                {'path': str(self.v_c), 'start': 2.0, 'duration': 1.0, 'editorial': {'scene_id': 's_roof'}},
                {'path': str(self.v_d), 'start': 3.0, 'duration': 1.0, 'editorial': {'scene_id': 's_roof'}},
            ])
            r, doc, _, _ = self._run_try(w, 'crosscut', p3, '把两条同时进行的线索交替切剪推进')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4', 'clip_b.mp4', 'clip_d.mp4'])

            # 4) parallel_montage (auto-inferred via 2 state_groups, non-simultaneous)
            p4 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'state_group': 'rich', 'scene_id': 'sc1'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.0, 'editorial': {'state_group': 'rich', 'scene_id': 'sc2'}},
                {'path': str(self.v_c), 'start': 2.5, 'duration': 1.2, 'editorial': {'state_group': 'poor', 'scene_id': 'sc3'}},
                {'path': str(self.v_d), 'start': 3.7, 'duration': 1.4, 'editorial': {'state_group': 'poor', 'scene_id': 'sc4'}},
            ])
            r, doc, _, _ = self._run_try(w, 'parallel', p4, '不同时空的两条命运分阶段成对并置对照')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4', 'clip_b.mp4', 'clip_d.mp4'])

            # 5) delayed_reveal (auto-inferred info -> reaction, ZERO inputs!)
            p5 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'info', 'info_weight': 'high'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'role': 'reaction'}},
            ])
            r, doc, _, _ = self._run_try(w, 'delayed', p5, '先让观众看到她的表情，晚一点再看到手机里写的答案')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_b.mp4', 'clip_a.mp4'])

            # 6) motif_callback (different source clip matching opening state_group)
            p6 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'state_group': 'key_motif'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'state_group': 'key_motif'}},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5, 'editorial': {'state_group': 'mid'}},
            ])
            r, doc, _, _ = self._run_try(w, 'motif', p6, '让结尾尾镜回扣开头母题形成呼应')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4', 'clip_b.mp4'])

            # Anti-duplicate motif_callback guard: same source range MUST hold
            p6_dup = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'source_in': 0.0, 'editorial': {'state_group': 'key_motif'}},
                {'path': str(self.v_a), 'start': 1.5, 'duration': 1.5, 'source_in': 0.0, 'editorial': {'state_group': 'key_motif'}},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5},
            ])
            r_dup, _, _, out_dup = self._run_try(w, 'motif_dup', p6_dup, '让结尾尾镜回扣开头母题形成呼应')
            self.assertEqual((r_dup['status'], out_dup.exists()), ('no_change', False))

    # 3. All 6 Emotion recipes
    def test_all_6_emotion_recipes_execute_distinct_timeline_edits(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-emo-') as tmp:
            w = Path(tmp)
            # 7) reaction_hold (fixed-total rolling cut)
            p7 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'source_in': 0.0, 'editorial': {'role': 'reaction'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 2.0, 'source_in': 0.0},
            ])
            r, doc, _, _ = self._run_try(w, 'react', p7, '这场争执结束了，给听的人多留一点反应时间', clip_idx=0, inputs={'hold_sec': 0.6})
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['clips'][0]['duration'], 2.1, places=2)
            self.assertAlmostEqual(doc['clips'][1]['start'], 2.1, places=2)
            self.assertAlmostEqual(doc['clips'][1]['source_in'], 0.6, places=2)
            self.assertAlmostEqual(doc['clips'][1]['start'] + doc['clips'][1]['duration'], 3.5, places=2)

            # 8) emotional_space (real pillow clip insertion + handle breathing)
            p8 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'source_in': 0.0},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'source_in': 1.0},
            ])
            r, doc, _, _ = self._run_try(w, 'space', p8, '切点放宽呼吸留白，给观众喘口气', clip_idx=0, inputs={'pad_out_sec': 0.4, 'pad_in_sec': 0.3})
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['clips'][0]['duration'], 1.9, places=2)
            self.assertAlmostEqual(doc['clips'][1]['source_in'], 0.7, places=2)
            self.assertAlmostEqual(doc['clips'][1]['duration'], 1.8, places=2)

            # 9) build_release (3-beat arc)
            p9 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.2, 'editorial': {'role': 'action'}},
                {'path': str(self.v_b), 'start': 1.2, 'duration': 1.2, 'editorial': {'role': 'prep'}},
                {'path': str(self.v_c), 'start': 2.4, 'duration': 1.2, 'editorial': {'role': 'reaction'}},
            ])
            r, doc, _, _ = self._run_try(w, 'build_rel', p9, '用欲扬先抑先压住再痛快释放')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_b.mp4', 'clip_a.mp4', 'clip_c.mp4'])
            self.assertGreater(doc['clips'][0]['duration'], doc['clips'][1]['duration'])
            self.assertGreater(doc['clips'][2]['duration'], doc['clips'][1]['duration'])

            # 10) pre_climax_pause (music track gain dip, voice untouched)
            p10 = self._base_plan(
                [
                    {'path': str(self.v_a), 'start': 0.0, 'duration': 2.0},
                    {'path': str(self.v_b), 'start': 2.0, 'duration': 2.0},
                ],
                audio=[
                    {'path': str(self.a_bgm), 'start': 0.0, 'duration': 4.0, 'track': 'music'},
                    {'path': str(self.a_amb), 'start': 0.0, 'duration': 4.0, 'track': 'voice'},
                ],
            )
            r, doc, _, _ = self._run_try(w, 'pre_climax', p10, '高潮前把配乐抽空静默一下', clip_idx=1, inputs={'pause_sec': 0.7})
            self.assertEqual(r['status'], 'passed', r)
            kfs = doc['audio'][0]['keyframes']
            self.assertTrue(any(k['value'] < 0.2 for k in kfs), kfs)
            self.assertNotIn('keyframes', doc['audio'][1])

            # 11) linger_ending (real video tail only on final clip)
            p11 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5},
            ])
            r, doc, _, _ = self._run_try(w, 'linger', p11, '结尾尾镜多留一点余韵别急着切', clip_idx=1, inputs={'extend_sec': 1.0})
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['clips'][1]['duration'], 2.5, places=2)

            # 12) emotional_contrast (drop middle transit buffer + dissolve)
            p12 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'state_group': 'warm'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.0, 'editorial': {'role': 'transit', 'info_weight': 'low'}},
                {'path': str(self.v_c), 'start': 2.5, 'duration': 1.5, 'editorial': {'state_group': 'cold'}, 'transition': {'name': 'Cross Dissolve', 'duration': 0.4}},
            ])
            r, doc, _, _ = self._run_try(w, 'contrast', p12, '去掉中间缓冲直接硬切形成情绪反差并置')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4'])
            self.assertNotIn('transition', doc['clips'][1])

    # 4. All 6 Transition / Connection recipes
    def test_all_6_transition_recipes_execute_and_reject_invalid_motion(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-tr-') as tmp:
            w = Path(tmp)
            # 13) action_match_cut (exact 30fps integer-frame quantization & honest reported anchor)
            p13 = self._base_plan([
                {'path': str(self.v_move_r1), 'start': 0.0, 'duration': 1.8, 'source_in': 0.2},
                {'path': str(self.v_move_r2), 'start': 1.8, 'duration': 1.8, 'source_in': 0.8},
            ])
            r, doc, _, _ = self._run_try(w, 'action_mc', p13, '上一镜动作直接顺着同一发力接进下一镜', clip_idx=0, inputs={'out_a_source': 2.25, 'in_b_source': 0.55})
            self.assertEqual(r['status'], 'passed', r)
            d0 = doc['clips'][0]['duration']
            self.assertLess(abs(d0 * 30 - round(d0 * 30)), 0.00004, d0)
            self.assertLessEqual(abs(d0 - 2.05), 0.5 / 30.0 + 1e-6, d0)
            self.assertAlmostEqual(doc['clips'][1]['start'], d0, places=6)
            self.assertAlmostEqual(doc['clips'][1]['source_in'], 0.55, places=6)
            self.assertAlmostEqual(float(r['proof']['out_a']), doc['clips'][0]['source_in'] + d0, places=5)

            # 14) eyeline_match (requires explicit object_index, never guesses gaze)
            p14 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5},
            ])
            r_miss, _, _, out_m = self._run_try(w, 'eye_miss', p14, '顺着眼神切到他看的对象', clip_idx=0)
            self.assertEqual((r_miss['status'], out_m.exists()), ('no_change', False))
            r, doc, _, _ = self._run_try(w, 'eye', p14, '顺着眼神切到他看的对象', clip_idx=0, inputs={'looker_index': 0, 'object_index': 2, 'eyeline_dir': 'right'})
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4', 'clip_b.mp4'])

            # 15) graphic_match (real frame shape_iou search finds centered white box at 2.25s & 0.75s!)
            p15 = self._base_plan([
                {'path': str(self.v_shape_a), 'start': 0.0, 'duration': 1.9, 'source_in': 0.0},
                {'path': str(self.v_shape_b), 'start': 1.9, 'duration': 1.5, 'source_in': 1.1},
            ])
            r, doc, _, _ = self._run_try(w, 'graphic', p15, '按两镜几何形状一致做图形匹配切', clip_idx=0, inputs={'window_frames': 15})
            self.assertEqual(r['status'], 'passed', r)
            self.assertGreater(doc['clips'][0]['duration'], 2.05)
            self.assertLess(doc['clips'][1]['source_in'], 0.95)

            # 16) motion_match (real optical flow accepts same-direction, REJECTS opposing direction!)
            p16_ok = self._base_plan([
                {'path': str(self.v_move_r1), 'start': 0.0, 'duration': 1.5, 'source_in': 0.2},
                {'path': str(self.v_move_r2), 'start': 1.5, 'duration': 1.5, 'source_in': 0.8},
            ])
            r, doc, _, _ = self._run_try(w, 'motion_ok', p16_ok, '顺着运动方向接力做动势匹配切', clip_idx=0, inputs={'window_frames': 8})
            self.assertEqual(r['status'], 'passed', r)

            p16_opp = self._base_plan([
                {'path': str(self.v_move_r1), 'start': 0.0, 'duration': 1.5, 'source_in': 0.2},
                {'path': str(self.v_move_l), 'start': 1.5, 'duration': 1.5, 'source_in': 0.8},
            ])
            r_opp, _, _, out_opp = self._run_try(w, 'motion_opp', p16_opp, '顺着运动方向接力做动势匹配切', clip_idx=0, inputs={'window_frames': 8})
            self.assertEqual((r_opp['status'], out_opp.exists()), ('no_change', False))

            p16_stat = self._base_plan([
                {'path': str(self.v_move_r1), 'start': 0.0, 'duration': 1.5, 'source_in': 0.2},
                {'path': str(self.v_static_tex), 'start': 1.5, 'duration': 1.5, 'source_in': 0.8},
            ])
            r_stat, _, _, out_stat = self._run_try(w, 'motion_stat', p16_stat, '顺着运动方向接力做动势匹配切', clip_idx=0, inputs={'window_frames': 8})
            self.assertEqual((r_stat['status'], out_stat.exists()), ('no_change', False))

            # 17) occlusion_cut (auto-detects dual-sided dark wipe, rejects flat color / single-sided wipe!)
            p17 = self._base_plan([
                {'path': str(self.v_occ_a), 'start': 0.0, 'duration': 1.9, 'source_in': 0.0},
                {'path': str(self.v_occ_b), 'start': 1.9, 'duration': 1.5, 'source_in': 1.1},
            ])
            r, doc, _, _ = self._run_try(w, 'occ', p17, '前景物体扫过遮满镜头时藏切点换场', clip_idx=0, inputs={'window_frames': 14})
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual(doc.get('overlays') or [], [])
            self.assertGreater(doc['clips'][0]['duration'], 2.05)

            p17_flat = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.9, 'source_in': 0.0},
                {'path': str(self.v_b), 'start': 1.9, 'duration': 1.5, 'source_in': 1.1},
            ])
            r_fl, _, _, out_fl = self._run_try(w, 'occ_flat', p17_flat, '前景物体扫过遮满镜头时藏切点换场', clip_idx=0, inputs={'window_frames': 10})
            self.assertEqual((r_fl['status'], out_fl.exists()), ('no_change', False))

            p17_one = self._base_plan([
                {'path': str(self.v_occ_a), 'start': 0.0, 'duration': 1.9, 'source_in': 0.0},
                {'path': str(self.v_static_tex), 'start': 1.9, 'duration': 1.5, 'source_in': 1.1},
            ])
            r_one, _, _, out_one = self._run_try(w, 'occ_one', p17_one, '前景物体扫过遮满镜头时藏切点换场', clip_idx=0, inputs={'window_frames': 10})
            self.assertEqual((r_one['status'], out_one.exists()), ('no_change', False))

            # 18) scale_progression (wide -> close, opposite of detail_first)
            p18 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'scene_id': 's1', 'shot_scale': 'CU'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'scene_id': 's1', 'shot_scale': 'WS'}},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5, 'editorial': {'scene_id': 's1', 'shot_scale': 'MS'}},
            ])
            r, doc, _, _ = self._run_try(w, 'scale_prog', p18, '从全景逐步递进到近景特写')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([c['editorial']['shot_scale'] for c in doc['clips']], ['WS', 'MS', 'CU'])

    # 5. All 6 Rhythm recipes
    def test_all_6_rhythm_recipes_execute_distinct_timeline_edits(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-rhy-') as tmp:
            w = Path(tmp)
            # 19) accelerating_cuts
            p19 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.2},
                {'path': str(self.v_b), 'start': 1.2, 'duration': 1.2},
                {'path': str(self.v_c), 'start': 2.4, 'duration': 1.2},
                {'path': str(self.v_d), 'start': 3.6, 'duration': 1.2},
            ])
            r, doc, _, _ = self._run_try(w, 'accel', p19, '这段镜头越剪越快，节奏越收越紧')
            self.assertEqual(r['status'], 'passed', r)
            durs = [c['duration'] for c in doc['clips']]
            self.assertTrue(all(durs[i] > durs[i + 1] for i in range(len(durs) - 1)), durs)

            # 20) burst_hold
            r, doc, _, _ = self._run_try(w, 'burst', p19, '先越剪越快，最后突然停在他脸上')
            self.assertEqual(r['status'], 'passed', r)
            durs = [c['duration'] for c in doc['clips']]
            self.assertLessEqual(max(durs[:3]), 0.5)
            self.assertGreaterEqual(durs[3], 1.95)

            # 21) withhold_beat (music stays locked, cut rolls AFTER beat)
            p21 = self._base_plan(
                [
                    {'path': str(self.v_a), 'start': 0.0, 'duration': 2.0, 'source_in': 0.0},
                    {'path': str(self.v_b), 'start': 2.0, 'duration': 2.0, 'source_in': 0.0},
                ],
                audio=[{'path': str(self.a_bgm), 'start': 0.0, 'duration': 4.0, 'track': 'music', 'beat_marks': [1.0, 2.0, 3.0]}],
            )
            r, doc, _, _ = self._run_try(w, 'withhold', p21, '故意晚半拍切镜打破机械卡点', clip_idx=0, inputs={'delay_sec': 0.35})
            self.assertEqual(r['status'], 'passed', r)
            c1_st = doc['clips'][1]['start']
            self.assertLess(abs(c1_st * 30 - round(c1_st * 30)), 0.00004, c1_st)
            self.assertLessEqual(abs(c1_st - 2.35), 0.5 / 30.0 + 1e-6, c1_st)
            self.assertAlmostEqual(doc['clips'][0]['duration'], c1_st, places=6)
            self.assertAlmostEqual(doc['clips'][1]['source_in'], c1_st - 2.0, places=6)
            self.assertAlmostEqual(doc['audio'][0]['start'], 0.0, places=3)
            self.assertEqual(doc['audio'][0]['beat_marks'], [1.0, 2.0, 3.0])

            # 22) accent_cut (music stays locked, cut rolls ONTO beat 2.3s)
            p22 = self._base_plan(
                [
                    {'path': str(self.v_a), 'start': 0.0, 'duration': 2.0, 'source_in': 0.0},
                    {'path': str(self.v_b), 'start': 2.0, 'duration': 2.0, 'source_in': 0.0},
                ],
                audio=[{'path': str(self.a_bgm), 'start': 0.0, 'duration': 4.0, 'track': 'music', 'beat_marks': [1.0, 2.3, 3.2]}],
            )
            r, doc, _, _ = self._run_try(w, 'accent', p22, '把画面切点对准实测重音鼓点切', clip_idx=0)
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['clips'][1]['start'], 2.3, places=2)
            self.assertAlmostEqual(doc['audio'][0]['start'], 0.0, places=3)

            # 23) jump_compress (single clip split into 2 discontinuous source_in segments)
            p23 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 3.0, 'source_in': 0.0},
                {'path': str(self.v_b), 'start': 3.0, 'duration': 1.5},
            ])
            r, doc, _, _ = self._run_try(w, 'jump', p23, '同一个镜头中间掐掉重复过程做跳切压缩', clip_idx=0, inputs={'cut_start': 0.9, 'cut_end': 1.8})
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual(len(doc['clips']), 3)
            self.assertAlmostEqual(doc['clips'][0]['duration'], 0.9, places=2)
            self.assertAlmostEqual(doc['clips'][1]['source_in'], 1.8, places=2)
            self.assertAlmostEqual(doc['clips'][2]['start'], 2.1, places=2)

            # 24) long_take (merge 2 contiguous same-source clips into 1 uninterrupted take)
            p24 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.2, 'source_in': 0.0},
                {'path': str(self.v_a), 'start': 1.2, 'duration': 1.3, 'source_in': 1.5},
            ])
            r, doc, _, _ = self._run_try(w, 'long_take', p24, '不要拆碎，还原成完整连续长镜头')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual(len(doc['clips']), 1)
            self.assertAlmostEqual(doc['clips'][0]['duration'], 2.8, places=2)

    # 6. All 6 Audiovisual recipes (J-cut, L-cut, sound_bridge, sound_counterpoint, sound_drop, roomtone_fill)
    def test_all_6_audiovisual_recipes_execute_and_protect_voice(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-av-') as tmp:
            w = Path(tmp)
            # 25 & 26) J-cut & L-cut
            p_jl = self._base_plan(
                [
                    {'path': str(self.v_a), 'start': 0.0, 'duration': 2.0},
                    {'path': str(self.v_b), 'start': 2.0, 'duration': 2.0},
                ],
                audio=[
                    {'path': str(self.a_sfx), 'start': 2.0, 'duration': 2.0, 'source_in': 1.2, 'track': 'sfx'},
                    {'path': str(self.a_amb), 'start': 0.0, 'duration': 2.0, 'source_in': 0.0, 'track': 'ambient'},
                ],
            )
            rj, doc_j, _, _ = self._run_try(w, 'jcut', p_jl, '门还没开就先听见海浪，让观众知道他想起了那年夏天', clip_idx=1, inputs={'audio_index': 0, 'offset_sec': 0.6})
            self.assertEqual(rj['status'], 'passed', rj)
            self.assertAlmostEqual(doc_j['audio'][0]['start'], 1.4, places=2)
            self.assertAlmostEqual(doc_j['audio'][0]['source_in'], 0.6, places=2)

            rl, doc_l, _, _ = self._run_try(w, 'lcut', p_jl, '画面已经切到空站台，上一场环境声继续延续到新画面', clip_idx=0, inputs={'audio_index': 1, 'offset_sec': 0.7})
            self.assertEqual(rl['status'], 'passed', rl)
            self.assertAlmostEqual(doc_l['audio'][1]['duration'], 2.7, places=2)

            # 27) sound_bridge (spans BOTH sides of cut 2.0 with anchor_source_sec aligned to cut)
            p27 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 2.0},
                {'path': str(self.v_b), 'start': 2.0, 'duration': 2.0},
            ])
            r, doc, _, _ = self._run_try(w, 'sbridge', p27, '用同一段声音桥横跨切点连起两个场景', clip_idx=0, inputs={
                'sound_path': str(self.a_sfx), 'pre_sec': 0.5, 'post_sec': 0.6, 'anchor_source_sec': 1.0,
            })
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['audio'][0]['start'], 1.5, places=2)
            self.assertAlmostEqual(doc['audio'][0]['duration'], 1.1, places=2)
            self.assertAlmostEqual(doc['audio'][0]['source_in'], 0.5, places=2)

            # 28) sound_counterpoint (explicit contrasting sound positioned onto target visual clip)
            r, doc, _, _ = self._run_try(w, 'scounter', p27, '用声画对位把反差声音和这段画面并置', clip_idx=1, inputs={'sound_path': str(self.a_alt), 'volume': 0.75})
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['audio'][0]['start'], 2.0, places=2)
            self.assertEqual(doc['audio'][0]['track'], 'ambient')

            # 29) sound_drop (post-event dip on ambient/music, REFUSES voice!)
            p29 = self._base_plan(
                [{'path': str(self.v_a), 'start': 0.0, 'duration': 4.0}],
                audio=[
                    {'path': str(self.a_amb), 'start': 0.0, 'duration': 4.0, 'track': 'ambient'},
                    {'path': str(self.a_sfx), 'start': 0.0, 'duration': 4.0, 'track': 'voice'},
                ],
            )
            r_bad, _, _, out_bad = self._run_try(w, 'sdrop_voice', p29, '消息出现后突然抽掉背景声', clip_idx=0, inputs={'audio_index': 1, 'drop_time': 1.2})
            self.assertEqual((r_bad['status'], out_bad.exists()), ('no_change', False))
            r, doc, _, _ = self._run_try(w, 'sdrop_ok', p29, '消息出现后突然抽掉背景声', clip_idx=0, inputs={'audio_index': 0, 'drop_time': 1.2, 'drop_sec': 0.8})
            self.assertEqual(r['status'], 'passed', r)
            self.assertTrue(any(k['value'] < 0.15 for k in doc['audio'][0]['keyframes']))

            # 30) roomtone_fill (real source tail fills genuine gap on ambient track)
            p30 = self._base_plan(
                [{'path': str(self.v_a), 'start': 0.0, 'duration': 4.0}],
                audio=[
                    {'path': str(self.a_amb), 'start': 0.0, 'duration': 1.5, 'source_in': 0.0, 'track': 'ambient'},
                    {'path': str(self.a_amb), 'start': 2.2, 'duration': 1.8, 'source_in': 2.2, 'track': 'ambient'},
                ],
            )
            r, doc, _, _ = self._run_try(w, 'roomtone', p30, '用环境底噪填平声床断口消除死静音', clip_idx=0)
            self.assertEqual(r['status'], 'passed', r)
            self.assertAlmostEqual(doc['audio'][0]['duration'], 2.2, places=2)

    # 7. All 6 Information recipes + clean_dialogue_trim
    def test_all_6_information_recipes_and_clean_dialogue_trim(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-info-') as tmp:
            w = Path(tmp)
            # 31) broll_evidence (muted overlay above video, strictly below captions!)
            p31 = self._base_plan(
                [{'path': str(self.v_a), 'start': 0.0, 'duration': 3.0}],
                captions=[{'text': '关键说明字幕', 'start': 0.2, 'duration': 2.0, 'track': 'sub_main'}],
                layer_order=['video', 'sub_main'],
            )
            r, doc, _, _ = self._run_try(w, 'broll', p31, '讲到关键处叠出可见证据画面，盖画面保原声', clip_idx=0, inputs={'broll_path': str(self.v_b), 'duration': 1.6})
            self.assertEqual(r['status'], 'passed', r)
            b_clip = next(c for c in doc['clips'] if c['track'] == 'broll')
            self.assertEqual(b_clip['volume'], 0.0)
            self.assertLess(doc['layer_order'].index('video'), doc['layer_order'].index('broll'))
            self.assertLess(doc['layer_order'].index('broll'), doc['layer_order'].index('sub_main'))

            # 32) detail_first (close -> wide, opposite of scale_progression)
            p32 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'scene_id': 'room', 'shot_scale': 'WS'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'scene_id': 'room', 'shot_scale': 'ECU'}},
            ])
            r, doc, _, _ = self._run_try(w, 'detail_first', p32, '先给钥匙的特写再让人看清整间屋子')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([c['editorial']['shot_scale'] for c in doc['clips']], ['ECU', 'WS'])

            # 33) multicam_cut (requires verified sync offset, refuses filename guessing!)
            p33 = self._base_plan([{'path': str(self.v_a), 'start': 0.0, 'duration': 3.0}])
            r_no, _, _, out_no = self._run_try(w, 'mc_nosync', p33, '锁死主声切到备机位视角', clip_idx=0, inputs={'alt_camera_path': str(self.v_b)})
            self.assertEqual((r_no['status'], out_no.exists()), ('no_change', False))
            r, doc, _, _ = self._run_try(w, 'mc_ok', p33, '锁死主声切到备机位视角', clip_idx=0, inputs={
                'alt_camera_path': str(self.v_b), 'sync_offset_sec': 0.5, 'switch_start': 0.8, 'switch_end': 2.0, 'camera_id': 'camB',
            })
            self.assertEqual(r['status'], 'passed', r)
            cam_b = next(c for c in doc['clips'] if c['track'].startswith('cam_switch'))
            self.assertEqual(cam_b['volume'], 0.0)
            self.assertAlmostEqual(cam_b['source_in'], 1.3, places=2)

            # 34) comparison_cut (adjacent equalized duration, zero fake labels)
            p34 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 2.0, 'editorial': {'state_group': 'ab_pair'}},
                {'path': str(self.v_c), 'start': 2.0, 'duration': 1.0},
                {'path': str(self.v_b), 'start': 3.0, 'duration': 1.4, 'editorial': {'state_group': 'ab_pair'}},
            ])
            r, doc, _, _ = self._run_try(w, 'cmp', p34, '把前后两版紧挨并排做同尺度对比展示')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips'][:2]], ['clip_a.mp4', 'clip_b.mp4'])
            self.assertAlmostEqual(doc['clips'][0]['duration'], doc['clips'][1]['duration'], places=2)
            self.assertEqual(doc.get('captions') or [], [])

            # 35) progressive_info (question -> evidence -> conclusion + readability extension)
            p35 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.2, 'editorial': {'role': 'finale'}},
                {'path': str(self.v_b), 'start': 1.2, 'duration': 1.0, 'editorial': {'role': 'info', 'info_weight': 'high'}},
                {'path': str(self.v_c), 'start': 2.2, 'duration': 1.2, 'editorial': {'role': 'hook'}},
            ])
            r, doc, _, _ = self._run_try(w, 'prog_info', p35, '按问题、证据、结论理顺讲解顺序做信息递进')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([c['editorial']['role'] for c in doc['clips']], ['hook', 'info', 'finale'])
            self.assertGreaterEqual(doc['clips'][1]['duration'], 1.75)

            # 36) prune_redundancy (deletes low-info middle transit, preserves causal bookends)
            p36 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'hook'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.2, 'editorial': {'role': 'transit', 'info_weight': 'low'}},
                {'path': str(self.v_c), 'start': 2.7, 'duration': 1.5, 'editorial': {'role': 'finale'}},
            ])
            r, doc, _, _ = self._run_try(w, 'prune', p36, '删掉多余过场镜头精简冗余')
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual([Path(c['path']).name for c in doc['clips']], ['clip_a.mp4', 'clip_c.mp4'])

            # 36b) clean_dialogue_trim (real FFmpeg silencedetect splits internal dead silence, preserves breath & audio)
            p_dlg = self._base_plan([{'path': str(self.v_dlg), 'start': 0.0, 'duration': 3.5, 'volume': 1.0}])
            r, doc, _, _ = self._run_try(w, 'dlg_trim', p_dlg, '医生访谈保留原声，把句子中间多余的停顿剪掉', clip_idx=0)
            self.assertEqual(r['status'], 'passed', r)
            self.assertEqual(len(doc['clips']), 2)
            self.assertLess(sum(c['duration'] for c in doc['clips']), 2.9)
            self.assertGreater(doc['clips'][1]['source_in'], doc['clips'][0]['source_in'] + doc['clips'][0]['duration'] + 0.5)
            self.assertEqual(doc.get('overlays') or [], [])

    # 8. Strict guards: negation, conflict, straddling sync, forbidden inputs, late clip (>40), thinking options, cv2-absent
    def test_guards_sync_protection_proactive_thinking_and_late_clip(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-guard-') as tmp:
            w = Path(tmp)
            # Negation + pivot + order lock
            r_piv = edit_decisions.decide(brief='不要倒叙，只要先让观众看到她的表情，晚一点再看到手机里写的答案')
            self.assertEqual([d['intent'] for d in r_piv['decisions']], ['delayed_reveal'])

            r_lock = edit_decisions.decide(brief='保持原顺序，先让观众看到她的表情，晚一点再看到手机里写的答案')
            self.assertEqual(r_lock['decisions'][0]['state'], 'hold')
            self.assertIsNone(r_lock['decisions'][0]['fc_recipe'])

            # Raw footage ambiguous mood -> returns 6 counterfactual emotional options without forcing VFX
            r_open = edit_decisions.decide(brief='男主收到一条消息，看了一眼手机，坐在沙发上，没有说话，这段素材怎么剪出不同情绪')
            self.assertEqual(r_open['decisions'][0]['state'], 'research')
            self.assertEqual(len(r_open['decisions'][0].get('thinking_options') or []), 6)

            # Proactive structural thinking on vague brief ('更悬疑' / '太拖') through real run_try_edit!
            plan_susp = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'info', 'info_weight': 'high'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'role': 'reaction'}},
            ])
            p_decs = edit_decisions.for_plan(plan_susp, brief='这段剪得不够悬疑')
            self.assertIn('delayed_reveal', [d['intent'] for d in p_decs])
            r_pro_s, doc_pro_s, _, _ = self._run_try(w, 'pro_susp', plan_susp, '这段剪得不够悬疑', clip_idx=0)
            self.assertEqual(r_pro_s['status'], 'passed', r_pro_s)
            self.assertEqual(r_pro_s['fc_recipe'], 'delayed_reveal')
            self.assertEqual([Path(c['path']).name for c in doc_pro_s['clips']], ['clip_b.mp4', 'clip_a.mp4'])

            plan_drag = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'hook'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.2, 'editorial': {'role': 'transit', 'info_weight': 'low'}},
                {'path': str(self.v_c), 'start': 2.7, 'duration': 1.5, 'editorial': {'role': 'finale'}},
            ])
            r_pro_d, doc_pro_d, _, _ = self._run_try(w, 'pro_drag', plan_drag, '这段太拖', clip_idx=0)
            self.assertEqual(r_pro_d['status'], 'passed', r_pro_d)
            self.assertEqual(r_pro_d['fc_recipe'], 'prune_redundancy')
            self.assertEqual([Path(c['path']).name for c in doc_pro_d['clips']], ['clip_a.mp4', 'clip_c.mp4'])

            # Uniform durations without a dead-weight interior clip MUST NOT blindly auto-burst-cut in try-edit
            plan_unif = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5},
            ])
            r_unif, _, _, out_unif = self._run_try(w, 'pro_unif', plan_unif, '这段太拖', clip_idx=0)
            self.assertEqual((r_unif['status'], out_unif.exists()), ('no_change', False))

            # Non-executable baseline & channel conflicts MUST NOT execute or write files
            p_dlg = self._base_plan([{'path': str(self.v_dlg), 'start': 0.0, 'duration': 3.5, 'volume': 1.0}])
            for tag, q_no in (
                ('keep_only', '医生访谈保留原声，不做特效'),
                ('flub_only', '医生访谈去掉口误'),
                ('vis_only_dlg', '不动声音，剪掉句子中间的多余停顿'),
                ('aud_only_react', '只动声音，给听者多留一点反应时间'),
                ('advice_only', '只要建议，先让观众看到她的表情，晚一点再看到手机里写的答案'),
            ):
                base_use = plan_susp if tag in ('aud_only_react', 'advice_only') else p_dlg
                r_nc, _, _, out_nc = self._run_try(w, tag, base_use, q_no, clip_idx=0)
                self.assertEqual((r_nc['status'], out_nc.exists()), ('no_change', False), (tag, r_nc))

            # Swept-interval caption guard on rolling cut (caption sits between old cut 1.5s and new cut 2.1s!)
            p_sweep = self._base_plan(
                [
                    {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'reaction'}},
                    {'path': str(self.v_b), 'start': 1.5, 'duration': 2.0},
                ],
                captions=[{'text': '刚好落在扫过区间内', 'start': 1.65, 'duration': 0.3, 'track': 'captions'}],
            )
            r_sw, _, _, out_sw = self._run_try(w, 'sweep_guard', p_sweep, '这场争执结束了，给听的人多留一点反应时间', clip_idx=0, inputs={'hold_sec': 0.6})
            self.assertEqual((r_sw['status'], out_sw.exists()), ('no_change', False))

            # 1-frame gap rejected by exact frame-grid adjacency (24fps & 29.97fps)
            p_gap24 = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.0, 'editorial': {'role': 'info'}},
                {'path': str(self.v_b), 'start': round(1.0 + 1.0 / 24.0, 6), 'duration': 1.0, 'editorial': {'role': 'reaction'}},
            ], fps=24)
            r_g24, _, _, out_g24 = self._run_try(w, 'gap24', p_gap24, '先让观众看到她的表情，晚一点再看到手机里写的答案')
            self.assertEqual((r_g24['status'], out_g24.exists()), ('no_change', False))

            # Audio-only MUST ALLOW pure-audio FC intents (J-cut, sound_bridge) while blocking video/clean_dialogue_trim
            d_jc_aud = edit_decisions.decide(brief='只动声音，门还没开就先听见海浪')['decisions']
            self.assertEqual([(d['intent'], d['fc_recipe']) for d in d_jc_aud], [('j_cut_audio_lead', 'j_cut_audio_lead')], d_jc_aud)
            d_sb_aud = edit_decisions.decide(brief='只动声音，用同一段声音跨过切点缝合两场做声音桥')['decisions']
            self.assertEqual([(d['intent'], d['fc_recipe']) for d in d_sb_aud], [('sound_bridge', 'sound_bridge')], d_sb_aud)

            # Temporal audio drop vs pre_climax_pause disambiguation & negation
            d_after = edit_decisions.decide(brief='消息出现后把配乐抽空')['decisions']
            self.assertEqual([d['intent'] for d in d_after], ['sound_drop'], d_after)
            d_neg_pc = edit_decisions.decide(brief='别把配乐抽空，消息落下那一下突然抽掉背景声再慢慢恢复')['decisions']
            self.assertEqual([d['intent'] for d in d_neg_pc], ['sound_drop'], d_neg_pc)

            # Proactive goal prohibitions ("不要改变顺序" / "别删镜头") block writes cleanly
            r_no_ord, _, _, out_no_ord = self._run_try(w, 'pro_no_ord', plan_susp, '这里不够悬疑，不要改变顺序', clip_idx=0)
            self.assertEqual((r_no_ord['status'], out_no_ord.exists()), ('no_change', False))
            r_no_del, _, _, out_no_del = self._run_try(w, 'pro_no_del', plan_drag, '这段太拖，别删镜头', clip_idx=0)
            self.assertEqual((r_no_del['status'], out_no_del.exists()), ('no_change', False))

            # 29.97fps & out-of-order multi-track plan (non-main clip listed first, main clips unsorted in JSON)
            p_2997 = {
                'schema_version': 2, 'name': 'fc_2997_multi',
                'canvas': {'width': 320, 'height': 180, 'fps': 29.97},
                'clips': [
                    {'path': str(self.v_c), 'start': 0.0, 'duration': 0.5, 'track': 'broll_early', 'volume': 0.0},
                    {'path': str(self.v_b), 'start': round(45 / 29.97, 6), 'duration': round(45 / 29.97, 6), 'track': 'video', 'editorial': {'role': 'reaction'}},
                    {'path': str(self.v_a), 'start': 0.0, 'duration': round(45 / 29.97, 6), 'track': 'video', 'editorial': {'role': 'info', 'info_weight': 'high'}},
                ],
                'layer_order': ['video', 'broll_early'],
            }
            r_29, doc_29, _, _ = self._run_try(w, 'ntsc_multi', p_2997, '先让观众看到她的表情，晚一点再看到手机里写的答案', clip_idx=0, inputs={'end_index': 1})
            self.assertEqual(r_29['status'], 'passed', r_29)
            main_29 = sorted([c for c in doc_29['clips'] if c['track'] == 'video'], key=lambda c: c['start'])
            self.assertEqual([Path(c['path']).name for c in main_29], ['clip_b.mp4', 'clip_a.mp4'])

            # prune_redundancy refuses removing window endpoints or clips carrying active audio
            p_pr_aud = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'hook'}},
                {'path': str(self.v_dlg), 'start': 1.5, 'duration': 1.5, 'volume': 1.0, 'editorial': {'role': 'transit', 'info_weight': 'low'}},
                {'path': str(self.v_c), 'start': 3.0, 'duration': 1.5, 'editorial': {'role': 'finale'}},
            ])
            r_pa, _, _, out_pa = self._run_try(w, 'pr_aud', p_pr_aud, '删掉多余过场镜头精简冗余')
            self.assertEqual((r_pa['status'], out_pa.exists()), ('no_change', False))
            r_pe, _, _, out_pe = self._run_try(w, 'pr_end', plan_drag, '删掉多余过场镜头精简冗余', inputs={'remove_indices': [0]})
            self.assertEqual((r_pe['status'], out_pe.exists()), ('no_change', False))

            # Straddling caption blocks reorder (delayed_reveal spoiler guard)
            p_spoil = self._base_plan(
                [
                    {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'info'}},
                    {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'role': 'reaction'}},
                ],
                captions=[{'text': '手机里写着分手', 'start': 0.5, 'duration': 2.0, 'track': 'captions'}],
            )
            r_sp, _, _, out_sp = self._run_try(w, 'spoil', p_spoil, '先让观众看到她的表情，晚一点再看到手机里写的答案')
            self.assertEqual((r_sp['status'], out_sp.exists()), ('no_change', False))

            # Forbidden input key ('order'), unknown key, bool/NaN rejected
            p_two = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'info'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'role': 'reaction'}},
            ])
            with self.assertRaises(ValueError):
                self._run_try(w, 'bad_forb', p_two, '先让观众看到她的表情，晚一点再看到手机里写的答案', inputs={'order': [1, 0]})
            with self.assertRaises(ValueError):
                self._run_try(w, 'bad_bool', p_two, '这场争执结束了，给听的人多留一点反应时间', inputs={'hold_sec': True})

            # Still image rejected for linger_ending / reaction_hold (no freeze-frame cheating!)
            p_still = self._base_plan([{'path': str(self.img_still), 'start': 0.0, 'duration': 2.0}])
            r_st, _, _, out_st = self._run_try(w, 'still_linger', p_still, '结尾尾镜多留一点余韵别急着切', clip_idx=0)
            self.assertEqual((r_st['status'], out_st.exists()), ('no_change', False))

            # Late clip index > 40 MUST NOT be truncated out of for_plan
            many_clips = [{'path': str(self.v_a), 'start': round(i * 0.5, 3), 'duration': 0.5} for i in range(45)]
            many_clips[43]['notes'] = ['edit_intent = delayed_reveal']
            late_decs = edit_decisions.for_plan(self._base_plan(many_clips))
            self.assertTrue(any(d['intent'] == 'delayed_reveal' and d['scope']['clip_index'] == 43 for d in late_decs), late_decs)

            # list-fc-recipes works even when optional cv2 is absent
            with patch.dict(sys.modules, {'cv2': None}):
                rep = editorial_ops.run_list_fc_recipes(type('A', (), {'family': 'narrative'})())
                self.assertEqual(rep['count'], 6)

    # 9. Anti-forgery .fcproj verification & project-scoped FC memory rejection disabling auto-try
    def test_fcproj_verification_anti_forgery_and_project_memory_fc_override(self):
        with tempfile.TemporaryDirectory(prefix='oe-fc-rev-') as tmp:
            root = Path(tmp)
            proj_a = root / 'proj_a'
            proj_b = root / 'proj_b'
            proj_a.mkdir()
            proj_b.mkdir()

            base_p = self._base_plan([
                {'path': str(self.v_a), 'start': 0.0, 'duration': 1.5, 'editorial': {'role': 'info', 'info_weight': 'high'}},
                {'path': str(self.v_b), 'start': 1.5, 'duration': 1.5, 'editorial': {'role': 'reaction'}},
            ], style_profile='short_drama')
            r, cand_doc, base_path, cand_path = self._run_try(proj_a, 'dr', base_p, '先让观众看到她的表情，晚一点再看到手机里写的答案')
            self.assertEqual(r['status'], 'passed', r)
            norm_cand, _, _ = core.validate_plan(cand_path)
            cand_sha = edit_review.plan_content_sha256(norm_cand)

            # Build fake export & authentic .fcproj fixture matching FilmCraft 0.21.1 JSON format
            exp_mp4 = proj_a / 'export.mp4'
            exp_mp4.write_bytes(self.v_a.read_bytes())
            exp_sha = hashlib.sha256(exp_mp4.read_bytes()).hexdigest()
            bdir = proj_a / 'build-v1'
            bdir.mkdir()
            fcproj_p = bdir / f'{norm_cand["name"]}.fcproj'
            ticks = core.TICKS_PER_SEC
            fcproj_doc = {
                'format': 'filmcraft.project',
                'schema_version': 19,
                'project': {
                    'items': {
                        '6': {
                            'id': 6,
                            'kind': {
                                'Sequence': {
                                    'video_tracks': [{
                                        'id': 1, 'kind': 'Video', 'name': 'Video 1',
                                        'items': [
                                            {'id': 10, 'item': 7, 'name': 'clip_b.mp4', 'start': 0, 'duration': round(1.5 * ticks), 'source_in': 0},
                                            {'id': 11, 'item': 8, 'name': 'clip_a.mp4', 'start': round(1.5 * ticks), 'duration': round(1.5 * ticks), 'source_in': 0},
                                        ],
                                    }],
                                    'audio_tracks': [],
                                }
                            },
                        },
                        '7': {'id': 7, 'name': 'clip_b.mp4', 'kind': {'Media': {'media': {'File': {'path': str(self.v_b)}}}}},
                        '8': {'id': 8, 'name': 'clip_a.mp4', 'kind': {'Media': {'media': {'File': {'path': str(self.v_a)}}}}},
                    }
                },
                'view': {'active_sequence': 6},
            }
            fcproj_p.write_text(json.dumps(fcproj_doc, ensure_ascii=False), encoding='utf-8')
            proj_sha = hashlib.sha256(fcproj_p.read_bytes()).hexdigest()
            (bdir / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': cand_sha, 'project_sha256': proj_sha,
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')

            # 0) Structural digest matches identically for raw on-disk baseline vs normalized baseline
            raw_base_doc = json.loads(base_path.read_text(encoding='utf-8'))
            norm_base_doc, _, _ = core.validate_plan(base_path)
            self.assertEqual(
                edit_review.plan_structure_digest(raw_base_doc, plan_dir=proj_a)['sha256'],
                edit_review.plan_structure_digest(norm_base_doc, plan_dir=proj_a)['sha256'],
            )

            # 1) Authentic .fcproj + matched hashes + intact baseline on disk -> export_verified
            er = edit_review.build_edit_review(
                plan=norm_cand, probes={}, plan_path=cand_path, build_dir=bdir,
                export_probe={'sha256': exp_sha, 'has_audio': False},
                strict_decode={'export': 'passed'}, profile_name='short_drama',
            )
            self.assertEqual(er['build_verification']['fcproj_match'], 'matched')
            dr_item = next(it for it in er['items'] if it['intent'] == 'delayed_reveal')
            self.assertEqual(dr_item['implementation_status'], 'export_verified')

            # 2) Tampered .fcproj WITH RECOMPUTED project_sha256 (1-frame tick error & wrong full path!) -> mismatch!
            bad_fc_tick = json.loads(json.dumps(fcproj_doc))
            bad_fc_tick['project']['items']['6']['kind']['Sequence']['video_tracks'][0]['items'][0]['duration'] = round((1.5 + 1.0 / 30.0) * ticks)
            fcproj_p.write_text(json.dumps(bad_fc_tick), encoding='utf-8')
            (bdir / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': cand_sha,
                'project_sha256': hashlib.sha256(fcproj_p.read_bytes()).hexdigest(),
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')
            er_tick = edit_review.build_edit_review(
                plan=norm_cand, probes={}, plan_path=cand_path, build_dir=bdir,
                export_probe={'sha256': exp_sha}, strict_decode={'export': 'passed'}, profile_name='short_drama',
            )
            self.assertEqual(er_tick['build_verification']['fcproj_match'], 'mismatch')
            self.assertEqual(next(it for it in er_tick['items'] if it['intent'] == 'delayed_reveal')['implementation_status'], 'in_plan')

            # Wrong full directory path even with identical basename -> mismatch!
            bad_fc_path = json.loads(json.dumps(fcproj_doc))
            bad_fc_path['project']['items']['7']['kind']['Media']['media']['File']['path'] = str(proj_b / 'clip_b.mp4')
            fcproj_p.write_text(json.dumps(bad_fc_path), encoding='utf-8')
            (bdir / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': cand_sha,
                'project_sha256': hashlib.sha256(fcproj_p.read_bytes()).hexdigest(),
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')
            er_path = edit_review.build_edit_review(
                plan=norm_cand, probes={}, plan_path=cand_path, build_dir=bdir,
                export_probe={'sha256': exp_sha}, strict_decode={'export': 'passed'}, profile_name='short_drama',
            )
            self.assertEqual(er_path['build_verification']['fcproj_match'], 'mismatch')

            # Missing active_sequence in .fcproj MUST return mismatch (no silent fallback to arbitrary sequence!)
            bad_fc_seq = json.loads(json.dumps(fcproj_doc))
            bad_fc_seq['view']['active_sequence'] = 999
            fcproj_p.write_text(json.dumps(bad_fc_seq), encoding='utf-8')
            (bdir / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': cand_sha,
                'project_sha256': hashlib.sha256(fcproj_p.read_bytes()).hexdigest(),
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')
            er_badseq = edit_review.build_edit_review(
                plan=norm_cand, probes={}, plan_path=cand_path, build_dir=bdir,
                export_probe={'sha256': exp_sha}, strict_decode={'export': 'passed'}, profile_name='short_drama',
            )
            self.assertEqual(er_badseq['build_verification']['fcproj_match'], 'mismatch')

            # Forged non-overlapping window in try_edit_meta MUST be rejected (never export_verified!)
            fcproj_p.write_text(json.dumps(fcproj_doc, ensure_ascii=False), encoding='utf-8')
            (bdir / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': cand_sha, 'project_sha256': proj_sha,
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')
            forged_win_cand = json.loads(json.dumps(norm_cand))
            forged_win_cand['clips'][0]['notes'] = [
                n.replace('win=0.000-3.000', 'win=50.000-53.000') if isinstance(n, str) else n
                for n in forged_win_cand['clips'][0]['notes']
            ]
            er_fwin = edit_review.build_edit_review(
                plan=forged_win_cand, probes={}, plan_path=cand_path, build_dir=bdir,
                export_probe={'sha256': exp_sha}, strict_decode={'export': 'passed'}, profile_name='short_drama',
            )
            self.assertNotEqual(next(it for it in er_fwin['items'] if it['intent'] == 'delayed_reveal')['implementation_status'], 'export_verified')

            # Restore authentic .fcproj & build-report, verify missing/modified baseline file downgrades!
            fcproj_p.write_text(json.dumps(fcproj_doc, ensure_ascii=False), encoding='utf-8')
            (bdir / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': cand_sha, 'project_sha256': proj_sha,
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')
            orig_base_bytes = base_path.read_bytes()
            base_path.write_text(json.dumps({'mutated': True}), encoding='utf-8')
            er_stale = edit_review.build_edit_review(
                plan=norm_cand, probes={}, plan_path=cand_path, build_dir=bdir,
                export_probe={'sha256': exp_sha}, strict_decode={'export': 'passed'}, profile_name='short_drama',
            )
            self.assertNotEqual(next(it for it in er_stale['items'] if it['intent'] == 'delayed_reveal')['implementation_status'], 'export_verified')
            base_path.write_bytes(orig_base_bytes)

            # Audio keyframe verification in .fcproj & export_has_audio=False guard
            p_pcp = self._base_plan(
                [{'path': str(self.v_a), 'start': 0.0, 'duration': 2.0}, {'path': str(self.v_b), 'start': 2.0, 'duration': 2.0}],
                audio=[{'path': str(self.a_bgm), 'start': 0.0, 'duration': 4.0, 'track': 'music'}],
            )
            r_pcp, cand_pcp, _, cand_pcp_p = self._run_try(proj_a, 'pcp_rev', p_pcp, '高潮前把配乐抽空静默一下', clip_idx=1, inputs={'pause_sec': 0.6})
            self.assertEqual(r_pcp['status'], 'passed', r_pcp)
            norm_pcp, _, _ = core.validate_plan(cand_pcp_p)
            bdir_pcp = proj_a / 'build-pcp'
            bdir_pcp.mkdir()
            kfs_fc = [
                {'time': round(float(k['time']) * ticks), 'value': {'Float': edit_review._linear_to_db(float(k['value']))}, 'interp': 'Linear'}
                for k in norm_pcp['audio'][0]['keyframes']
            ]
            fc_pcp = {
                'format': 'filmcraft.project', 'schema_version': 19,
                'project': {'items': {
                    '6': {'id': 6, 'kind': {'Sequence': {
                        'video_tracks': [{'id': 1, 'kind': 'Video', 'name': 'Video 1', 'items': [
                            {'id': 10, 'item': 7, 'start': 0, 'duration': round(2.0 * ticks), 'source_in': 0},
                            {'id': 11, 'item': 8, 'start': round(2.0 * ticks), 'duration': round(2.0 * ticks), 'source_in': 0},
                        ]}],
                        'audio_tracks': [{'id': 2, 'kind': 'Audio', 'name': 'Audio 1', 'items': [
                            {'id': 12, 'item': 9, 'start': 0, 'duration': round(4.0 * ticks), 'source_in': 0,
                             'effects': [{'effect': 'volume', 'enabled': True, 'params': {'level': {'value': {'Float': 0.0}, 'keyframes': kfs_fc}}}]},
                        ]}],
                    }}},
                    '7': {'id': 7, 'kind': {'Media': {'media': {'File': {'path': str(self.v_a)}}}}},
                    '8': {'id': 8, 'kind': {'Media': {'media': {'File': {'path': str(self.v_b)}}}}},
                    '9': {'id': 9, 'kind': {'Media': {'media': {'File': {'path': str(self.a_bgm)}}}}},
                }},
                'view': {'active_sequence': 6},
            }
            fc_pcp_p = bdir_pcp / f'{norm_pcp["name"]}.fcproj'
            fc_pcp_p.write_text(json.dumps(fc_pcp), encoding='utf-8')
            (bdir_pcp / 'build-report.json').write_text(json.dumps({
                'status': 'passed', 'plan_sha256': edit_review.plan_content_sha256(norm_pcp),
                'project_sha256': hashlib.sha256(fc_pcp_p.read_bytes()).hexdigest(),
                'export': {'sha256': exp_sha}, 'overlays': [],
            }), encoding='utf-8')
            # Without export has_audio -> built, NOT export_verified!
            er_no_aud = edit_review.build_edit_review(
                plan=norm_pcp, probes={}, plan_path=cand_pcp_p, build_dir=bdir_pcp,
                export_probe={'sha256': exp_sha}, strict_decode={'export': 'passed'},
            )
            self.assertEqual(next(it for it in er_no_aud['items'] if it['intent'] == 'pre_climax_pause')['implementation_status'], 'built')
            # With export has_audio=True -> export_verified!
            er_with_aud = edit_review.build_edit_review(
                plan=norm_pcp, probes={}, plan_path=cand_pcp_p, build_dir=bdir_pcp,
                export_probe={'sha256': exp_sha, 'has_audio': True}, strict_decode={'export': 'passed'},
            )
            self.assertEqual(next(it for it in er_with_aud['items'] if it['intent'] == 'pre_climax_pause')['implementation_status'], 'export_verified')

            # Restore authentic .fcproj, write audit-v1, record user_review rejection in quiet_scene
            fcproj_p.write_text(json.dumps(fcproj_doc, ensure_ascii=False), encoding='utf-8')
            audit_dir = proj_a / 'audit-v1'
            audit_dir.mkdir()
            audit_p = audit_dir / 'audit-report.json'
            audit_p.write_text(json.dumps({
                'status': 'passed', 'operation': 'audit', 'effective_profile': 'short_drama',
                'export_probe': {'sha256': exp_sha}, 'strict_decode': {'export': 'passed'},
                'edit_review': er,
            }, ensure_ascii=False, indent=2), encoding='utf-8')

            # Agent visual check MUST NOT mark accepted
            with self.assertRaises(ValueError):
                edit_review.record_edit_feedback(audit_p, {
                    'item_id': dr_item['item_id'], 'source': 'agent_visual_check', 'outcome': 'accepted',
                    'evidence_basis': ['rendered_frames'], 'condition': '沉默离别戏',
                    'observation': '看着不错', 'next_action_code': 'keep_current',
                }, export_path=exp_mp4)

            # Explicit user_review rejection under quiet_scene
            rec_fb = edit_review.record_edit_feedback(audit_p, {
                'item_id': dr_item['item_id'], 'source': 'user_review', 'outcome': 'rejected',
                'evidence_basis': ['human_watch_listen'], 'condition': '沉默离别戏下先给反应让人摸不着头脑',
                'condition_tag': 'quiet_scene',
                'observation': '这里先给表情反而看不懂在难过什么，还是先给手机消息更好',
                'next_action_code': 'prefer_baseline',
            }, export_path=exp_mp4)
            self.assertEqual(rec_fb['status'], 'passed')

            # Same project + same quiet_scene + compatible style -> auto-disables delayed_reveal (state='hold')!
            dec_same = edit_decisions.decide(
                brief='沉默离别戏，先让观众看到她的表情，晚一点再看到手机里写的答案',
                style_profile='short_drama', project_dir=proj_a,
            )
            d_same = dec_same['decisions'][0]
            self.assertEqual(d_same['state'], 'hold')
            self.assertIsNone(d_same['fc_recipe'])

            # Different condition (action_scene) -> NOT overridden!
            dec_other_cond = edit_decisions.decide(
                brief='动作追逐戏，先让观众看到她的表情，晚一点再看到手机里写的答案',
                style_profile='short_drama', project_dir=proj_a,
            )
            self.assertEqual(dec_other_cond['decisions'][0]['fc_recipe'], 'delayed_reveal')

            # Isolated project B -> NEVER inherits project A rejection!
            dec_proj_b = edit_decisions.decide(
                brief='沉默离别戏，先让观众看到她的表情，晚一点再看到手机里写的答案',
                style_profile='short_drama', project_dir=proj_b,
            )
            self.assertEqual(dec_proj_b['decisions'][0]['fc_recipe'], 'delayed_reveal')

            # Same project + same quiet_scene + compatible style -> blocks proactive run_try_edit too!
            r_pro_rej, _, _, out_pro_rej = self._run_try(proj_a, 'dr_pro_rej', base_p, '沉默离别戏，这段剪得不够悬疑')
            self.assertEqual((r_pro_rej['status'], out_pro_rej.exists()), ('no_change', False))

            # Same project + same quiet_scene + compatible style -> natural daily paraphrase does NOT bypass rejection!
            r_nat_rej, _, _, out_nat_rej = self._run_try(proj_a, 'dr_nat_rej', base_p, '沉默离别戏，晚点再看答案，先看反应再给答案')
            self.assertEqual((r_nat_rej['status'], out_nat_rej.exists()), ('no_change', False))

            # Explicit user naming overrides historical rejection!
            dec_exp = edit_decisions.decide(
                brief='沉默离别戏，这里必须用延迟揭示',
                style_profile='short_drama', project_dir=proj_a,
            )
            self.assertEqual(dec_exp['decisions'][0]['fc_recipe'], 'delayed_reveal')


if __name__ == '__main__':
    unittest.main()
