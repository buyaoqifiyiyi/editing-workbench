"""Synthetic regression tests for production preflight, LibTV receipt gating, reshoot lock, speech retime, and evidence integrity."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from openedit_engine import api  # noqa: E402
import audit_project  # noqa: E402
import canvas_store as canvas  # noqa: E402
import creative_review  # noqa: E402
import edit_review  # noqa: E402
import file_hash  # noqa: E402
import open_engine  # noqa: E402
import production_preflight  # noqa: E402
import prompt_craft  # noqa: E402
import prompt_guard  # noqa: E402
import runtime_core as core  # noqa: E402


def _make_wav(path: Path, dur: float = 2.0, sr: int = 16000, *, amp: int = 6000, fade_edges: bool = False) -> Path:
    n = int(sr * dur)
    samples = []
    fade_n = int(0.1 * sr) if fade_edges else 0
    for i in range(n):
        scale = 1.0
        if fade_n > 0:
            if i < fade_n:
                scale = i / fade_n
            elif i >= n - fade_n:
                scale = max(0.0, (n - 1 - i) / fade_n)
        samples.append(int(amp * scale * math.sin(2 * math.pi * 240 * i / sr)))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f'<{n}h', *samples))
    return path


def _make_video(dst: Path, duration: float = 2.0, *, color: str = '#223344', with_audio: bool = True) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        core.tool('ffmpeg'), '-v', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'color=c={color}:s=320x180:r=24:d={duration}',
    ]
    if with_audio:
        cmd += ['-f', 'lavfi', '-i', f'sine=frequency=240:sample_rate=48000:duration={duration}']
        cmd += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(dst)]
    else:
        cmd += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', str(dst)]
    subprocess.run(cmd, check=True, capture_output=True)
    return dst


def _write_valid_receipts(
    base: Path,
    *,
    project_id: str = 'proj-synth-01',
    dir_run: str = 'run-dir-01',
    lit_run: str = 'run-lit-01',
    dir_tpl: str = 'tpl-director-a',
    lit_tpl: str = 'tpl-lighting-b',
    use_summary_doc: bool = False,
) -> dict:
    rdir = base / '_work'
    rdir.mkdir(parents=True, exist_ok=True)
    dir_rec = {
        'round': 1,
        'role': 'director',
        'projectId': project_id,
        'runId': dir_run,
        'autoGenerate': False,
        'skill': {'templateUuid': dir_tpl, 'name': '导演模板'},
        'status': 'completed',
        'isTerminal': True,
        'totalPower': 0,
        'artifactCount': 0,
        'editorUrl': 'https://example.invalid/private?token=secret123',
        'response_text': '建议第一幕用声音和视线建立自然因果链，避免突兀全屏硬切，保持背景错时活动。',
    }
    lit_rec = {
        'round': 2,
        'role': 'lighting',
        'projectId': project_id,
        'runId': lit_run,
        'autoGenerate': False,
        'skill': {'templateUuid': lit_tpl, 'name': '光影模板'},
        'status': 'completed',
        'isTerminal': True,
        'totalPower': 0,
        'artifactCount': 0,
        'editorUrl': 'https://example.invalid/private2?token=secret456',
        'response_text': '建议保持暖主光与冷辅光边缘分离，统一跨场曝光基准避免跳变，产品标牌避免正反光。',
    }
    (rdir / f'{dir_run}.json').write_text(json.dumps(dir_rec, ensure_ascii=False), encoding='utf-8')
    (rdir / f'{lit_run}.json').write_text(json.dumps(lit_rec, ensure_ascii=False), encoding='utf-8')
    if use_summary_doc:
        (base / 'review_summary.md').write_text(
            '# 双评审留档\n\n'
            f'| 第1轮（导演） | `{dir_run}` | `_work/{dir_run}.json` |\n'
            f'| 第2轮（光影） | `{lit_run}` | `_work/{lit_run}.json` |\n\n'
            '## 采纳与取舍\n采纳四拍因果调度与三层光色锁定，拒绝无动机切镜与过曝高光。\n',
            encoding='utf-8',
        )
        return {
            'project_id': project_id,
            'director_run_id': dir_run,
            'lighting_run_id': lit_run,
            'summary_doc': 'review_summary.md',
        }
    return {
        'project_id': project_id,
        'director_run_id': dir_run,
        'lighting_run_id': lit_run,
        'director_receipt': f'_work/{dir_run}.json',
        'lighting_receipt': f'_work/{lit_run}.json',
        'adoption': '采纳四拍因果与三层统一光色，拒绝莫名全屏硬切并保留现场底声。',
    }


class ProductionPreflightUnitTests(unittest.TestCase):
    def test_route_brief_capacity_conflict_and_dynamic_options(self):
        for genre in (None, 'food_beverage'):
            with self.subTest(genre=genre):
                res = prompt_craft.recommend_workflow(
                    genre=genre,
                    brief='45秒广告，300字台词必须保留，片尾名片5秒，先跑导演和光影',
                )
                self.assertEqual(res['status'], 'attention')
                self.assertTrue(res['needs_review'])
                pf = res['production_preflight']
                sb = pf['speech_budget']
                self.assertEqual(sb['target_duration_sec'], 45.0)
                self.assertEqual(sb['reserved_sec'], 5.0)
                self.assertEqual(sb['available_speech_sec'], 40.0)
                self.assertGreater(sb['shortfall_sec'], 25.0)
                self.assertIsNone(sb['planned_footage_sec'])
                self.assertTrue(any('45s' in opt for opt in sb['resolution_options']))
                self.assertFalse(any('素材镜头计划总长 0s' in w for w in pf['warnings']))
                self.assertIn('不等同于实测', sb['estimate_note'])

    def test_acronym_units_dedup_timed_read_and_endcard_non_double_deduction(self):
        shots = [
            {
                'id': 'S1', 'duration': 20,
                'dialogue': '这套ERP系统（画外音）让产线稳定高效。',
                'vo': '这套ERP系统（画外音）让产线稳定高效。',
                'script': '超长画面脚本描述不应重复计入台词字数' * 5,
                'prompt': '超长提示词描述不应重复计入台词字数' * 5,
            },
            {
                'id': 'S2', 'duration': 20,
                'required_speech': ['纯音乐', '欢迎到店品尝手工新茶'],
            },
            {
                'id': 'END', 'role': 'finale', 'title': '片尾名片', 'duration': 4,
                'dialogue': '无台词',
            },
        ]
        res = production_preflight.check(shots, {'target_duration_sec': 30, 'director_intent': '成片30秒，片尾名片4秒'})
        sb = res['speech_budget']
        # '这套ERP系统让产线稳定高效' -> 11 CJK + 3 acronym letters = 14 units; '欢迎到店品尝手工新茶' -> 10 CJK => 24 total
        self.assertEqual(sb['total_spoken_units'], 24)
        self.assertEqual(sb['total_spoken_characters'], 24)
        # Endcard 4s merged once (not 4+4=8)
        self.assertEqual(sb['reserved_sec'], 4.0)
        self.assertEqual(sb['available_speech_sec'], 26.0)
        self.assertEqual(sb['shortfall_sec'], 0.0)

        # Timed read resolves conflict cleanly
        long_shots = [
            {'id': 'L1', 'duration': 15, 'dialogue': '这是一段很长的口播台词' * 8, 'speech_duration_sec': 12.0},
            {'id': 'L2', 'duration': 15, 'dialogue': '这是第二段很长的口播台词' * 8, 'speech_duration_sec': 12.0},
        ]
        resolved = production_preflight.check(long_shots, {'target_duration_sec': 30, 'reserved_sec': 4})
        self.assertEqual(resolved['speech_budget']['estimate_basis'], 'timed_read')
        self.assertEqual(resolved['speech_budget']['shortfall_sec'], 0.0)
        self.assertEqual(resolved['speech_budget']['blockers'], [])

        # Invalid numeric metadata rejected
        for bad_meta in (
            {'target_duration_sec': True},
            {'target_duration_sec': -5},
            {'reserved_sec': -1},
            {'active_shot_allowlist': []},
        ):
            with self.assertRaises(ValueError):
                production_preflight.check(shots, bad_meta)

    def test_direction_causal_and_contact_vocalization_precision(self):
        bad_shot = {
            'id': 'B1', 'duration': 10,
            'action': '镜头突然切到特写，全场瞬间安静齐转头。道具礼袋凭空消失。',
            'dialogue': '订购请拨销售电话，幺三八零零零零一一一一。',
        }
        res = production_preflight.check([bad_shot], {})
        joined = '\n'.join(res['warnings'])
        self.assertIn('因果与现场反应提示', joined)
        self.assertIn('切镜动机提示', joined)
        self.assertIn('道具交接因果提示', joined)
        self.assertIn('联系方式口播提示', joined)
        self.assertNotIn('幺三八零零零零一一一一', joined)

        # Negations, quoted speech, intentional silence, and causal triggers must NOT false-trigger
        safe_shot = {
            'id': 'G1', 'duration': 10, 'trigger': '听到广播声', 'cut_motivation': '循声转头', 'contact_zone': '双手稳放桌沿',
            'action': '绝不再写“全场安静”，不做硬切。主角说「大家突然安静吧」。有意静默片刻后把礼袋稳放桌面。',
            'dialogue': '好酒值得慢慢品尝。',
        }
        res_safe = production_preflight.check([safe_shot], {})
        self.assertEqual(res_safe['director_warnings'], [])
        self.assertEqual(res_safe['warnings'], [])

        # Bare video prompt advisories: on-screen business card text does NOT false-trigger vocalization warning
        card_warns = production_preflight.lint_video_prompt_advisories('片尾静态名片显示“销售电话 4008001234”，画面平稳停留。')
        self.assertEqual(card_warns, [])
        spoken_warns = production_preflight.lint_video_prompt_advisories('角色微笑说道「欢迎拨打销售电话 4008001234」。')
        self.assertTrue(any('联系方式口播提示' in w for w in spoken_warns))
        # Image prompt never triggers video advisories
        img_guard = prompt_guard.lint_generation_blockers('全场突然安静，角色说「销售电话 4008001234」', is_video=False)
        self.assertFalse(any('联系方式口播提示' in w or '因果与现场反应提示' in w for w in img_guard['warnings']))

    def test_libtv_receipt_validation_path_safety_and_persistent_stale_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / 'board'
            base.mkdir()
            outside = Path(tmp) / 'outside.json'
            outside.write_text('{}', encoding='utf-8')
            shots = [
                {'id': 'S1', 'duration': 10, 'dialogue': '第一句开场白。', 'prompt': '夜市开场'},
                {'id': 'S2', 'duration': 10, 'dialogue': '第二句收束语。', 'prompt': '展台特写'},
            ]

            # 1. Missing receipts on new_film blocks
            miss = production_preflight.check(shots, {'production_scope': 'new_film'}, base_dir=base)
            self.assertEqual(miss['libtv_review']['status'], 'missing')
            self.assertEqual(miss['status'], 'blocked')

            # 2. Forged status='passed' or missing exception reason blocks
            forged = production_preflight.check(shots, {'production_scope': 'new_film', 'libtv_reviews': {'status': 'passed'}}, base_dir=base)
            self.assertEqual(forged['libtv_review']['status'], 'invalid')
            self.assertEqual(forged['status'], 'blocked')
            bad_exc = production_preflight.check(shots, {'production_scope': 'new_film', 'libtv_reviews': {'status': 'unavailable', 'reason': '无'}}, base_dir=base)
            self.assertEqual(bad_exc['libtv_review']['status'], 'invalid')

            # 3. Valid exception passes with warning
            ok_exc = production_preflight.check(
                shots,
                {'production_scope': 'new_film', 'libtv_reviews': {'status': 'user_skipped', 'reason': '用户本轮明确跳过云端双评审，由主执行人本地复核'}},
                base_dir=base,
            )
            self.assertEqual(ok_exc['libtv_review']['status'], 'user_skipped')
            self.assertEqual(ok_exc['blockers'], [])

            # 4. Unsafe paths (parent traversal, absolute, UNC) rejected
            for bad_path in ('../outside.json', str(outside), r'\\server\share\x.json'):
                bad = production_preflight.check(
                    shots,
                    {
                        'production_scope': 'new_film',
                        'libtv_reviews': {
                            'project_id': 'p1', 'director_run_id': 'r1', 'lighting_run_id': 'r2',
                            'director_receipt': bad_path, 'lighting_receipt': bad_path, 'adoption': '详细采纳说明十二字以上',
                        },
                    },
                    base_dir=base,
                )
                self.assertEqual(bad['libtv_review']['status'], 'invalid', bad_path)

            # 5. Summary doc + valid local receipts verify and sanitize URLs
            meta_ok = {'production_scope': 'new_film', 'libtv_reviews': _write_valid_receipts(base, use_summary_doc=True)}
            v1 = production_preflight.check(shots, meta_ok, base_dir=base)
            self.assertEqual(v1['libtv_review']['status'], 'verified', v1)
            self.assertEqual(v1['libtv_review']['total_power'], 0.0)
            self.assertNotIn('secret123', json.dumps(v1, ensure_ascii=False))

            # 6. CRITICAL regression: rewrite script -> stale -> repeated read with SAME receipts MUST STAY stale!
            edited_shots = [{**shots[0], 'dialogue': '彻底改写后的新剧本台词！'}, shots[1]]
            portable_meta = production_preflight.extract_portable_board_meta(meta_ok, base)
            prev_rec = {'libtv': v1['libtv_review'], 'board_meta': portable_meta}
            st1 = production_preflight.check(edited_shots, portable_meta, previous_record=prev_rec)
            self.assertEqual(st1['libtv_review']['status'], 'stale')
            self.assertEqual(st1['status'], 'blocked')

            # Second read with stale previous_record and same receipts must NOT re-bind as verified!
            st2 = production_preflight.check(edited_shots, portable_meta, previous_record={'libtv': st1['libtv_review'], 'board_meta': portable_meta})
            self.assertEqual(st2['libtv_review']['status'], 'stale')
            self.assertEqual(st2['status'], 'blocked')

            # Replacing only ONE round's runId still stays stale!
            half_new = {'production_scope': 'new_film', 'libtv_reviews': _write_valid_receipts(base, dir_run='run-dir-02', lit_run='run-lit-01')}
            st3 = production_preflight.check(edited_shots, half_new, base_dir=base, previous_record={'libtv': st2['libtv_review']})
            self.assertEqual(st3['libtv_review']['status'], 'stale')

            # Intermediate invalid receipt followed by old receipts still stays stale!
            bad_mid = production_preflight.check(edited_shots, {'production_scope': 'new_film', 'libtv_reviews': {'status': 'passed'}}, previous_record={'libtv': st2['libtv_review']})
            self.assertEqual(bad_mid['libtv_review']['status'], 'invalid')
            st4 = production_preflight.check(edited_shots, portable_meta, previous_record={'libtv': bad_mid['libtv_review']})
            self.assertEqual(st4['libtv_review']['status'], 'stale')

            # Non-story local patch on original script keeps verified!
            patched_orig = [{**shots[0], 'handles_sec': 1.5, 'source_in': 0.2}, shots[1]]
            still_ok = production_preflight.check(patched_orig, portable_meta, previous_record={'libtv': v1['libtv_review']})
            self.assertEqual(still_ok['libtv_review']['status'], 'verified')

            # Reverting back to original reviewed script restores verified!
            reverted = production_preflight.check(shots, {'production_scope': 'new_film'}, previous_record={'libtv': st2['libtv_review'], 'board_meta': portable_meta})
            self.assertEqual(reverted['libtv_review']['status'], 'verified')

            # Both runs brand new on edited script -> verified with new binding!
            both_new = {'production_scope': 'new_film', 'libtv_reviews': _write_valid_receipts(base, dir_run='run-dir-02', lit_run='run-lit-02')}
            v2 = production_preflight.check(edited_shots, both_new, base_dir=base, previous_record={'libtv': st2['libtv_review']})
            self.assertEqual(v2['libtv_review']['status'], 'verified')
            self.assertEqual(v2['blockers'], [])


class CanvasGateReshootAndRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.proj = canvas.create_project('预检回归', project_id='demo', engine_dir=self.root)['project']

    def _mock_provider(self):
        media = canvas.media_providers
        provider = {'id': 'mock', 'base_url': 'https://example.test', 'api_key': 'test'}
        offering = {
            'offering_key': 'test', 'invocation_id': 'demo', 'protocol': 'wuwu-videos',
            'max_ref_videos': 2, 'capabilities': ['text-to-video'],
            'durations': {'min': 1, 'max': 30, 'default': 5}, 'duration_field': 'duration',
            'pricing': {'base': 2, 'currency': 'credits', 'mode': 'per_second'},
        }
        self.enterContext(patch.object(media, 'resolve_model_offering', return_value=(provider, {'id': 'demo'}, offering)))
        stage = self.enterContext(patch.object(media, 'stage_reference_media', return_value={'url': 'https://example.test/ref.mp4'}))
        submit = self.enterContext(patch.object(media, '_http_json', return_value={'status': 'completed', 'url': 'https://example.test/v.mp4'}))
        return stage, submit

    def test_canvas_spend_gate_zero_calls_allowlist_and_episode_isolation(self):
        stage, submit = self._mock_provider()
        board_dir = self.root / 'b1'
        board_dir.mkdir()
        # Import episode 01 with missing LibTV + capacity conflict + deprecated shot outside allowlist
        bpath = board_dir / 'shots.json'
        bpath.write_text(json.dumps({
            'episode': '01',
            'production_scope': 'new_film',
            'director_intent': '精剪为10秒成片',
            'active_shot_allowlist': ['S1', 'S2'],
            'shots': [
                {'id': 'OLD0', 'duration': 10, 'dialogue': '废弃旧镜不计入', 'prompt': '废弃旧镜画面'},
                {'id': 'S1', 'duration': 10, 'dialogue': '这是一段很长的中文口播内容需要很多秒钟才能自然说完' * 3, 'prompt': '夜市全景开场'},
                {'id': 'S2', 'duration': 10, 'dialogue': '第二段同样不短的自然语速台词内容。', 'prompt': '人物举杯特写'},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        imp = canvas.import_storyboard('demo', bpath, engine_dir=self.root)
        self.assertEqual(imp['production_preflight']['status'], 'blocked')

        # 1. dry_run & panel quote report blocked; real generate (from_shot, manual prompt, AND force=True) raises with ZERO stage/submit calls
        dry = canvas.generate_to_canvas('demo', 'S1', provider_id='mock', model_id='demo', from_shot=True, dry_run=True, engine_dir=self.root)
        self.assertEqual(dry['prompt_guard']['status'], 'blocked')
        self.assertTrue(dry['prompt_guard']['blockers'])

        quote = canvas.panel_action({
            'project': 'demo', 'action': 'quote', 'id': 'S1', 'provider': 'mock', 'model': 'demo',
            'expected_revision': imp['revision'],
        }, engine_dir=self.root)
        self.assertEqual(quote['prompt_guard_status'], 'blocked')
        self.assertTrue(quote['blockers'])

        for kwargs in (
            {'from_shot': True, 'force': False},
            {'from_shot': True, 'force': True},
            {'from_shot': False, 'prompt': '手动覆盖提示词也不能绕过预检', 'force': True},
        ):
            with self.assertRaisesRegex(ValueError, 'production preflight'):
                canvas.generate_to_canvas('demo', 'S1', provider_id='mock', model_id='demo', engine_dir=self.root, **kwargs)
        stage.assert_not_called()
        submit.assert_not_called()

        # 2. Separate simple episode 02 without intent must NOT inherit episode 01's project director_intent
        b2 = board_dir / 'ep2.json'
        b2.write_text(json.dumps({'episode': '02', 'shots': [{'id': 'E2-S1', 'duration': 4, 'prompt': '静物特写'}]}), encoding='utf-8')
        canvas.import_storyboard('demo', b2, engine_dir=self.root)
        dry_ep2 = canvas.generate_to_canvas('demo', 'E2-S1', provider_id='mock', model_id='demo', from_shot=True, dry_run=True, engine_dir=self.root)
        self.assertEqual(dry_ep2['prompt_guard']['status'], 'passed', dry_ep2)

        # 3. Resolve capacity + supply verified receipts for episode 01 -> S1 unblocked, but OLD0 still blocked & excluded from progress/export!
        v1_vid = _make_video(self.root / 's1.mp4', duration=2.0)
        old_vid = _make_video(self.root / 'old0.mp4', duration=2.0)
        canvas.upsert_node('demo', 'OLD0', kind='video', file_path=str(old_vid), approved=True, engine_dir=self.root)
        canvas.upsert_node('demo', 'S1', kind='video', file_path=str(v1_vid), approved=True, engine_dir=self.root)

        bpath.write_text(json.dumps({
            'episode': '01',
            'production_scope': 'new_film',
            'target_duration_sec': 60,
            'active_shot_allowlist': ['S1', 'S2'],
            'libtv_reviews': _write_valid_receipts(board_dir),
            'shots': [
                {'id': 'S1', 'duration': 2, 'dialogue': '第一句短台词。', 'speech_duration_sec': 1.5, 'prompt': '夜市全景开场'},
                {'id': 'S2', 'duration': 2, 'dialogue': '第二句短台词。', 'prompt': '人物举杯特写'},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        canvas.import_storyboard('demo', bpath, engine_dir=self.root)
        dry_ok = canvas.generate_to_canvas('demo', 'S1', provider_id='mock', model_id='demo', from_shot=True, dry_run=True, engine_dir=self.root)
        self.assertEqual(dry_ok['prompt_guard']['status'], 'passed', dry_ok)
        dry_old = canvas.generate_to_canvas('demo', 'OLD0', provider_id='mock', model_id='demo', from_shot=True, dry_run=True, engine_dir=self.root)
        self.assertEqual(dry_old['prompt_guard']['status'], 'blocked')

        prog = canvas.production_progress('demo', episode='01', engine_dir=self.root)
        self.assertIn('OLD0', prog['inactive_shots'])
        self.assertNotIn('OLD0', prog['ready'])
        exp = canvas.export_edit_plan('demo', self.root / 'cut.json', episode='01', engine_dir=self.root)
        self.assertEqual(exp['shots'], ['S1'])

        # 4. Rewriting dialogue without passing speech_duration_sec clears stale timed-read measurement
        bpath.write_text(json.dumps({
            'episode': '01',
            'shots': [{'id': 'S1', 'dialogue': '改写后的全新长台词内容'}],
        }, ensure_ascii=False), encoding='utf-8')
        canvas.import_storyboard('demo', bpath, engine_dir=self.root)
        s1_node = next(n for n in canvas.load_canvas('demo', engine_dir=self.root)['canvas']['nodes'] if n['id'] == 'S1')
        self.assertNotIn('speech_duration_sec', s1_node['shot'])

    def test_reshoot_disposition_lock_protection_and_job_recovery(self):
        v1 = _make_video(self.root / 'take1.mp4', duration=2.0, color='#223344')
        v1_copy = self.root / 'take1_copy.mp4'
        v1_copy.write_bytes(v1.read_bytes())
        v2 = _make_video(self.root / 'take2.mp4', duration=2.0, color='#447799')
        bpath = self.root / 'b.json'
        bpath.write_text(json.dumps({'shots': [{'id': 'S1', 'duration': 2}]}), encoding='utf-8')
        canvas.import_storyboard('demo', bpath, engine_dir=self.root)
        canvas.upsert_node('demo', 'S1', kind='video', file_path=str(v1), approved=True, engine_dir=self.root)

        # Ordinary comment does NOT revoke approval
        canvas.update_node('demo', 'S1', comment='仅记录光影观察', time_sec=0.5, engine_dir=self.root)
        n = next(x for x in canvas.load_canvas('demo', engine_dir=self.root)['canvas']['nodes'] if x['id'] == 'S1')
        self.assertTrue(n['approved'])

        # Locked shot refuses reshoot until unlocked
        canvas.update_node('demo', 'S1', locked=True, engine_dir=self.root)
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            canvas.update_node('demo', 'S1', review_action='reshoot', comment='群演僵直', time_sec=1.0, engine_dir=self.root)
        canvas.update_node('demo', 'S1', locked=False, engine_dir=self.root)

        # Mark take 0 reshoot -> revokes approval, blocks re-approval / confirm_assets / post_fix overwrite / re-upsert identical file
        canvas.update_node('demo', 'S1', review_action='reshoot', comment='群演突然静止且礼袋消失', time_sec=1.2, engine_dir=self.root)
        prog = canvas.production_progress('demo', engine_dir=self.root)
        self.assertEqual(prog['pending'][0]['action'], 'reshoot')
        with self.assertRaisesRegex(ValueError, '结构性穿帮'):
            canvas.update_node('demo', 'S1', approved=True, confirm_assets=True, engine_dir=self.root)
        with self.assertRaisesRegex(ValueError, 'post_fix'):
            canvas.update_node('demo', 'S1', review_action='post_fix', comment='试图洗掉', time_sec=1.2, engine_dir=self.root)
        with self.assertRaisesRegex(ValueError, '结构性穿帮'):
            canvas.upsert_node('demo', 'S1', kind='video', file_path=str(v1_copy), approved=True, engine_dir=self.root)

        # Brand-new reshot file can be approved cleanly while V1 reshoot history stays preserved
        canvas.upsert_node('demo', 'S1', kind='video', file_path=str(v2), approved=True, engine_dir=self.root)
        n2 = next(x for x in canvas.load_canvas('demo', engine_dir=self.root)['canvas']['nodes'] if x['id'] == 'S1')
        self.assertEqual(n2['approved_take'], len(n2['takes']) - 1)
        self.assertEqual(n2['takes'][0]['review_disposition']['action'], 'reshoot')

        # API schema exposes --review-action
        cli_args = api.arguments_from_params('canvas', {
            'subcommand': 'update-node', 'project': 'demo', 'id': 'S1',
            'review_action': 'reshoot', 'comment': '测试原因', 'time_sec': 1.0,
        })
        self.assertIn('--review-action', cli_args)
        self.assertIn('reshoot', cli_args)

        # Job recovery guidance: newest-first streak reset + billing-safe triage + secret sanitization
        jobs = [
            {'id': 'j4', 'node_id': 'S1', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'failed', 'error': 'HTTP 500 https://secret.host/x?api_key=abc bearer=xyz user@example.com'},
            {'id': 'j3', 'node_id': 'S1', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'failed', 'error': 'timeout'},
            {'id': 'j2', 'node_id': 'S2', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'submitted', 'task_id': 'task-99'},
            {'id': 'j1', 'node_id': 'S3', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'submission_unknown', 'error': 'socket reset'},
        ]
        rec = canvas._build_job_recovery_guidance('demo', jobs)
        self.assertTrue(rec['escalate_to_lead'])
        by_id = {x['job_id']: x for x in rec['pending_or_failed_jobs']}
        self.assertEqual(by_id['j2']['recovery_action'], 'resume')
        self.assertEqual(by_id['j1']['recovery_action'], 'verify_billing_hold')
        self.assertEqual(by_id['j4']['recovery_action'], 'retry_or_switch_authorized_web')
        self.assertNotIn('secret.host', by_id['j4']['error'])
        self.assertNotIn('user@example.com', by_id['j4']['error'])

        # Intervening completed job resets streak
        jobs_reset = [
            {'id': 'j5', 'node_id': 'S1', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'failed', 'error': 'err'},
            {'id': 'j4', 'node_id': 'S1', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'completed'},
            {'id': 'j3', 'node_id': 'S1', 'provider_id': 'p1', 'model_id': 'm1', 'status': 'failed', 'error': 'err'},
        ]
        rec2 = canvas._build_job_recovery_guidance('demo', jobs_reset)
        self.assertFalse(rec2['escalate_to_lead'])


class SpeechRetimeBoundaryPaceAndEvidenceTests(unittest.TestCase):
    def test_speech_retime_validation_v2_track_and_authorized_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vid = _make_video(root / 'v.mp4', duration=4.0, with_audio=True)
            wav = _make_wav(root / 'voice.wav', dur=4.0)
            bgm = _make_wav(root / 'bgm.wav', dur=4.0)

            # Invalid boolean string in speech_retime rejected
            bad_plan = root / 'bad.json'
            bad_plan.write_text(json.dumps({
                'schema_version': 2, 'name': 'bad-sr',
                'canvas': {'width': 320, 'height': 180, 'fps': 24},
                'clips': [{'path': str(vid), 'start': 0, 'duration': 2}],
                'audio': [{'path': str(wav), 'track': 'voice', 'start': 0, 'duration': 2, 'speed': 1.2,
                           'speech_retime': {'user_authorized': 'false'}}],
            }), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'boolean'):
                core.validate_plan(bad_plan)

            # Unauthorized 1.02x on voice + unauthorized slow-down on V2 dialogue clip blocked; BGM speed & silent_intentional ignored
            p_unauth = root / 'unauth.json'
            p_unauth.write_text(json.dumps({
                'schema_version': 2, 'name': 'unauth',
                'canvas': {'width': 320, 'height': 180, 'fps': 24},
                'clips': [
                    {'path': str(vid), 'track': 'video', 'start': 0, 'duration': 2, 'speed': 1.5, 'volume': 1.0,
                     'editorial': {'voice_source': 'silent_intentional'}},
                    {'path': str(vid), 'track': 'V2', 'start': 0, 'duration': 2, 'speed': 0.85, 'volume': 1.0,
                     'editorial': {'required_speech': ['原声对白']}},
                ],
                'audio': [
                    {'path': str(wav), 'track': 'voice', 'start': 0, 'duration': 2, 'speed': 1.02},
                    {'path': str(bgm), 'track': 'music', 'start': 0, 'duration': 2, 'speed': 1.5},
                ],
            }), encoding='utf-8')
            norm, probes, warns = core.validate_plan(p_unauth)
            self.assertGreaterEqual(len(warns), 2, warns)
            cr = creative_review.build_creative_review(norm, probes)
            self.assertEqual(cr['speech_retime_qc']['status'], 'blocked_unauthorized_retime')
            self.assertEqual(len(cr['speech_retime_qc']['unauthorized_items']), 2)
            self.assertEqual(cr['release_stage'], 'blocked')

            # Authorized baked_speed passes without hard blocker
            p_auth = root / 'auth.json'
            p_auth.write_text(json.dumps({
                'schema_version': 2, 'name': 'auth',
                'canvas': {'width': 320, 'height': 180, 'fps': 24},
                'clips': [{'path': str(vid), 'start': 0, 'duration': 2, 'volume': 0.0}],
                'audio': [{
                    'path': str(wav), 'track': 'voice', 'start': 0, 'duration': 2, 'speed': 1.0,
                    'speech_retime': {'baked_speed': 1.15, 'user_authorized': True, 'reason': '用户明确书面同意 1.15 倍紧凑节奏'},
                }],
            }), encoding='utf-8')
            norm_a, probes_a, warns_a = core.validate_plan(p_auth)
            self.assertFalse(any('retimed' in w for w in warns_a))
            cr_a = creative_review.build_creative_review(norm_a, probes_a)
            self.assertEqual(cr_a['speech_retime_qc']['status'], 'authorized_retime')
            self.assertEqual(cr_a['speech_retime_qc']['hard_blockers'], [])

    def test_long_wav_boundary_qc_coverage_and_speech_pace_qc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_bad = _make_wav(root / 'long_bad.wav', dur=24.0, sr=8000, fade_edges=False)
            long_ok = _make_wav(root / 'long_ok.wav', dur=24.0, sr=8000, fade_edges=True)

            # 24s WAV (previously skipped >20s!) is checked cleanly
            qc_bad = audit_project.analyze_dialogue_boundary_qc({
                'audio': [{'path': str(long_bad), 'track': 'voice', 'start': 0, 'duration': 24.0}],
            })
            self.assertEqual(qc_bad['eligible_cues'], 1)
            self.assertEqual(qc_bad['checked_cues'], 1)
            self.assertFalse(qc_bad['pass_dialogue_boundary_qc'])

            qc_ok = audit_project.analyze_dialogue_boundary_qc({
                'audio': [{'path': str(long_ok), 'track': 'voice', 'start': 0, 'duration': 24.0}],
            })
            self.assertEqual(qc_ok['status'], 'passed')
            self.assertTrue(qc_ok['pass_dialogue_boundary_qc'])

            # No dialogue -> not_applicable (None, not True)
            qc_none = audit_project.analyze_dialogue_boundary_qc({'audio': [{'path': str(long_ok), 'track': 'music', 'duration': 5.0}]})
            self.assertEqual(qc_none['status'], 'not_applicable')
            self.assertIsNone(qc_none['pass_dialogue_boundary_qc'])

            # 0 checked out of 1 eligible (missing file) -> unverified, False (never True!)
            qc_miss = audit_project.analyze_dialogue_boundary_qc({'audio': [{'path': str(root / 'nope.wav'), 'track': 'voice', 'duration': 5.0}]})
            self.assertEqual(qc_miss['status'], 'unverified')
            self.assertFalse(qc_miss['pass_dialogue_boundary_qc'])

            # Speech pace QC: verified transcript fast vs normal vs mismatched SHA vs caption-only reading warning vs silent export
            exp_sha = hashlib.sha256(b'export-demo').hexdigest()
            exp_probe = {'sha256': exp_sha, 'has_audio': True}
            tr_fast = root / 'fast.json'
            tr_fast.write_text(json.dumps({
                'audio_sha256': exp_sha,
                'segments': [
                    {'start': 0.0, 'end': 2.0, 'text': '这是一段语速非常快的十六字句子呀'},
                    {'start': 2.1, 'end': 4.1, 'text': '紧接着又是十六个字的高密度口播啊'},
                    {'start': 4.2, 'end': 6.2, 'text': '第三句依然维持极高语速十六个字呢'},
                    {'start': 6.3, 'end': 8.3, 'text': '第四句还是十六个字让人喘不过气来'},
                ],
            }, ensure_ascii=False), encoding='utf-8')
            base_plan = {
                'audio': [{'track': 'voice', 'start': 0.0, 'duration': 10.0, 'volume': 1.0}],
                'captions': [],
            }
            sp_fast = audit_project._analyze_speech_pace_qc(base_plan, export_probe=exp_probe, transcript_path=tr_fast)
            self.assertEqual(sp_fast['status'], 'attention_transcript')
            self.assertTrue(sp_fast['transcript_density_available'])
            self.assertFalse(sp_fast['retime_verified'])
            self.assertTrue(sp_fast['rushed_delivery_risk'])
            self.assertNotIn('sample', json.dumps(sp_fast, ensure_ascii=False))

            # Mismatched transcript SHA rejected
            sp_wrong = audit_project._analyze_speech_pace_qc(base_plan, export_probe={'sha256': '0' * 64, 'has_audio': True}, transcript_path=tr_fast)
            self.assertEqual(sp_wrong['transcript_binding'], 'sha256_mismatch')
            self.assertFalse(sp_wrong['transcript_density_available'])

            # Normal ASR + rushed captions -> caption_reading_risk only (not inferred voice speed-up)
            tr_norm = root / 'norm.json'
            tr_norm.write_text(json.dumps({
                'audio_sha256': exp_sha,
                'segments': [
                    {'start': 0.0, 'end': 2.0, 'text': '自然语速八个字啊'},
                    {'start': 2.5, 'end': 4.5, 'text': '平稳说话八个字呀'},
                    {'start': 5.0, 'end': 7.0, 'text': '从容表达八个字呢'},
                    {'start': 7.5, 'end': 9.5, 'text': '慢慢收尾八个字吧'},
                ],
            }, ensure_ascii=False), encoding='utf-8')
            dense_cap_plan = {
                'audio': [{'track': 'voice', 'start': 0.0, 'duration': 10.0, 'volume': 1.0}],
                'captions': [
                    {'kind': 'graphic', 'start': i * 2.0, 'duration': 1.8, 'text': '这行字幕塞了十六个汉字很密呀呀呀'}
                    for i in range(4)
                ],
            }
            sp_cap = audit_project._analyze_speech_pace_qc(dense_cap_plan, export_probe=exp_probe, transcript_path=tr_norm)
            self.assertEqual(sp_cap['status'], 'attention_caption_only')
            self.assertTrue(sp_cap['caption_reading_risk'])
            self.assertFalse(sp_cap['rushed_delivery_risk'])

            # Silent export -> not_applicable (no false positive from captions)
            sp_silent = audit_project._analyze_speech_pace_qc(dense_cap_plan, export_probe={'sha256': exp_sha, 'has_audio': False})
            self.assertEqual(sp_silent['status'], 'not_applicable')

    def test_edit_review_anti_fake_evidence_and_finalize_contradiction_guard(self):
        # 1. edit_review shared anti-fake-evidence guard
        self.assertIsNotNone(edit_review._evidence_basis_rejection_reason('agent_visual_check', 'observed', ['human_watch_listen']))
        self.assertIsNotNone(edit_review._evidence_basis_rejection_reason('user_review', 'accepted', ['technical_qc', 'audio_waveform']))
        self.assertIsNone(edit_review._evidence_basis_rejection_reason('user_review', 'accepted', ['rendered_frames']))

        # 2. creative_review contradictory notes & provisional acceptance rejected
        self.assertFalse(creative_review._is_substantive_text('仅跑了 ASR 转写，未实际听音确认。'))
        self.assertFalse(creative_review._is_substantive_text('工具只返回了 binary 文件类型，已确认画面正常。'))
        self.assertFalse(creative_review._is_substantive_text('这版先暂定这样吧，后面再看。', reject_provisional=True))
        self.assertTrue(creative_review._is_substantive_text('全程原速完整观看并听音，口播自然清晰，同意作为终版交付。', reject_provisional=True))

        # 3. End-to-end finalize_delivery live-blocks unauthorized speech retime even if audit-report.json stripped speech_retime_qc!
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vid = _make_video(root / 'v.mp4', duration=2.0, with_audio=False)
            wav = _make_wav(root / 'v.wav', dur=4.0, fade_edges=True)
            plan_p = root / 'plan.json'
            plan_p.write_text(json.dumps({
                'schema_version': 2, 'name': 'live-retime',
                'canvas': {'width': 320, 'height': 180, 'fps': 24},
                'clips': [{'path': str(vid), 'start': 0, 'duration': 2, 'volume': 0.0}],
                'audio': [{'path': str(wav), 'track': 'voice', 'start': 0, 'duration': 2, 'speed': 1.5}],
            }), encoding='utf-8')
            build_dir = root / 'build'
            exp_p = build_dir / 'out.mp4'
            open_engine.build(plan_p, build_dir, export_path=exp_p)
            audit_dir = root / 'audit'
            proc_aud = subprocess.run(
                [sys.executable, '-X', 'utf8', '-I', '-m', 'openedit_engine', 'audit',
                 '--plan', str(plan_p), '--build-dir', str(build_dir), '--export', str(exp_p), '--out', str(audit_dir)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_aud.returncode, 0, proc_aud.stderr)
            rep = json.loads((audit_dir / 'audit-report.json').read_text(encoding='utf-8'))
            self.assertEqual(rep['status'], 'attention')
            self.assertEqual(rep['evidence_summary']['technical_checks']['visual_qc'], 'not_run')
            self.assertEqual(rep['evidence_summary']['technical_checks']['caption_qc'], 'not_applicable')
            self.assertEqual(rep['evidence_summary']['human_audio_listening'], 'unverified')

            # Tamper audit-report.json to strip hard_blockers & speech_retime_qc — finalize MUST still live-block!
            audit_json = audit_dir / 'audit-report.json'
            tampered = json.loads(audit_json.read_text(encoding='utf-8'))
            tampered['creative_review']['hard_blockers'] = []
            tampered['creative_review'].pop('speech_retime_qc', None)
            audit_json.write_text(json.dumps(tampered, ensure_ascii=False), encoding='utf-8')

            review_ok = {
                'reviewer_actor': 'user',
                'continuous_audiovisual_review': {
                    'verdict': 'approved', 'watched_full_duration': True, 'listened_full_audio': True,
                    'notes': '完整观看并实听整片，画质与节奏符合预期。',
                },
                'user_final_acceptance': {'accepted': True, 'statement': '本人已完整观看并确认同意作为正式终版交付。'},
                'role_reviews': {
                    'director': {'verdict': 'approved', 'notes': '叙事清晰，人物反应自然合理。'},
                    'cinematographer': {'verdict': 'approved', 'notes': '画面曝光与构图稳定连贯。'},
                    'editor': {'verdict': 'approved', 'notes': '切点节奏平稳无明显跳帧。'},
                    'art_director': {'verdict': 'not_applicable', 'notes': '本片无图文与动效包装层。'},
                    'sound_director': {'verdict': 'approved', 'notes': '实听声音响度正常无爆音。'},
                    'audience': {'verdict': 'approved', 'notes': '整体观感流畅易懂。'},
                },
                'resolved_attentions': [
                    {'attention_index': i, 'verdict': 'approved', 'resolution': '已逐项核对确认本条提示已处理完毕。'}
                    for i in range(len(tampered.get('attention_reasons') or []))
                ],
            }
            with self.assertRaisesRegex(ValueError, '原速硬阻断'):
                creative_review.finalize_delivery(audit_json, exp_p, review_ok, root / 'receipt.json')


if __name__ == '__main__':
    unittest.main()
