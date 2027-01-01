"""Isolated unit tests for asset-change detection, canvas dependency invalidation, creative review, and finalize gate."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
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
import asset_change  # noqa: E402
import audit_project  # noqa: E402
import canvas_store as canvas  # noqa: E402
import creative_review  # noqa: E402
import edit_review  # noqa: E402
import editorial_ops  # noqa: E402
import file_hash  # noqa: E402
import knowledge_router  # noqa: E402
import prompt_craft  # noqa: E402
import runtime_core as core  # noqa: E402


def _make_wav(path: Path, dur: float = 2.0, sr: int = 16000) -> Path:
    n = int(sr * dur)
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        # Mild non-silent deterministic tone
        import math
        import struct
        samples = [int(4000 * math.sin(2 * math.pi * 220 * i / sr)) for i in range(n)]
        wf.writeframes(struct.pack(f'<{n}h', *samples))
    return path


def _make_png(path: Path, color=(40, 50, 60), size=(320, 180)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', size, color).save(path, format='PNG')
    return path


def _make_video(dst: Path, duration: float = 2.0, *, color: str = '#334155', size: str = '320x180', with_audio: bool = True) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        core.tool('ffmpeg'), '-v', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', f'color=c={color}:s={size}:r=24:d={duration}',
    ]
    if with_audio:
        cmd += ['-f', 'lavfi', '-i', f'sine=frequency=220:sample_rate=48000:duration={duration}']
        cmd += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(dst)]
    else:
        cmd += ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-an', str(dst)]
    subprocess.run(cmd, check=True, capture_output=True)
    return dst


class AssetChangeDetectionTests(unittest.TestCase):
    def test_colloquial_chinese_and_english_asset_changes(self):
        cases = [
            ('要不改成烧烤店里吧 这个大屏幕应该是路边那种放广告的', 'environment', 1),
            ('不是在店里看户外广告屏 应该是店里有个电视这样的', 'environment', 1),
            ('把夜市换成烧烤店里，改成看店内电视', 'environment', 1),
            ('夜市换成室内，重做环境图', 'environment', 1),
            ('把女主换个演员，衣服也重做一套', 'character', 1),
            ('换酒瓶包装，重做产品图', 'prop_product', 1),
            ('推翻重来，整个故事大改', 'story_script', 0),
            ('Please replace the location with an indoor diner', 'environment', 1),
        ]
        for brief, expected_type, expected_stage in cases:
            with self.subTest(brief=brief):
                res = asset_change.detect_asset_change(brief)
                self.assertTrue(res['detected'], res)
                self.assertIn(expected_type, res['change_types'], res)
                self.assertEqual(res['rollback_stage'], expected_stage, res)
                if expected_stage == 1:
                    self.assertTrue(res['requires_asset_redesign'])
                    self.assertTrue(res['requires_user_asset_signoff'])

    def test_negated_audio_post_and_quoted_dialogue_do_not_false_trigger(self):
        non_triggers = [
            '不要换场景，原场景不动，只改字幕和调色',
            '别重做环境，只加个转场和环境音',
            '把背景音乐换一下，人声再清亮一点',
            '角色台词里说「我要换成去烧烤店吃串」，原场景不动，只改字幕位置',
            '19.33s 加个柔和转场，片尾配色去掉黑金边框',
        ]
        for brief in non_triggers:
            with self.subTest(brief=brief):
                res = asset_change.detect_asset_change(brief)
                self.assertFalse(res['detected'], (brief, res))
                self.assertFalse(res['requires_asset_redesign'], (brief, res))
                self.assertIsNone(res['rollback_stage'])

    def test_advice_only_and_scoped_canvas_lookup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / 'proj'
            (proj / 'canvas').mkdir(parents=True)
            canvas_doc = {
                'project_id': 'demo',
                'revision': 5,
                'nodes': [
                    {'id': 'E01', 'kind': 'image', 'title': '夜市主机位', 'approved_take': 0, 'takes': [{'local_path': str(root / 'e1.jpg')}]},
                    {'id': 'E02', 'kind': 'image', 'title': '夜市反打机位', 'approved_take': 0, 'takes': [{'local_path': str(root / 'e2.jpg')}]},
                    {'id': 'E04', 'kind': 'image', 'title': '传统烧锅车间', 'approved_take': 0, 'takes': [{'local_path': str(root / 'e4.jpg')}]},
                    {'id': 'A-open', 'kind': 'video', 'title': '开场', 'approved_take': 0, 'takes': [{'local_path': str(root / 'a.mp4')}], 'shot': {'order': 1}},
                    {'id': 'B-factory', 'kind': 'video', 'title': '酒厂', 'approved_take': 0, 'takes': [{'local_path': str(root / 'b.mp4')}], 'shot': {'order': 2}},
                    {'id': 'C-guests', 'kind': 'video', 'title': '来客', 'approved_take': 0, 'takes': [{'local_path': str(root / 'c.mp4')}], 'shot': {'order': 3}},
                ],
                'edges': [
                    {'id': 'E01->A-open', 'source': 'E01', 'target': 'A-open'},
                    {'id': 'E02->A-open', 'source': 'E02', 'target': 'A-open'},
                    {'id': 'E04->B-factory', 'source': 'E04', 'target': 'B-factory'},
                    {'id': 'E02->C-guests', 'source': 'E02', 'target': 'C-guests'},
                ],
            }
            (proj / 'canvas' / 'canvas.json').write_text(json.dumps(canvas_doc, ensure_ascii=False), encoding='utf-8')

            # Matched via title keyword "夜市" -> finds BOTH A-open and C-guests, NOT B-factory
            res = asset_change.detect_asset_change('把夜市换成烧烤店里', project_dir=proj)
            self.assertTrue(res['detected'])
            self.assertEqual(res['canvas_lookup']['status'], 'found')
            self.assertFalse(res['canvas_lookup']['needs_manual_disambiguation'])
            aff_ids = [s['id'] for s in res['canvas_lookup']['affected_shots']]
            self.assertEqual(aff_ids, ['A-open', 'C-guests'])
            self.assertIn('B-factory', res['canvas_lookup']['unaffected_shots'])

            # Ambiguous phrase with no matching ID/title -> asks for manual disambiguation, never guesses
            amb = asset_change.detect_asset_change('要不改成店里有个电视吧', project_dir=proj)
            self.assertTrue(amb['detected'])
            self.assertTrue(amb['canvas_lookup']['needs_manual_disambiguation'])
            self.assertEqual(amb['canvas_lookup']['affected_shots'], [])
            self.assertGreaterEqual(len(amb['canvas_lookup']['candidate_assets']), 3)

            # Advice-only
            adv = asset_change.detect_asset_change('仅咨询一下如果把夜市换成室内怎么改，先不动工程', project_dir=proj)
            self.assertTrue(adv['detected'])
            self.assertTrue(adv['advice_only'])
            self.assertFalse(adv['requires_asset_redesign'])

            # Scoped lookup must NOT climb into parent or sibling directories
            sub_dir = proj / 'subdir'
            sub_dir.mkdir()
            no_c = asset_change.detect_asset_change('把夜市换成烧烤店', project_dir=sub_dir)
            self.assertEqual(no_c['canvas_lookup']['status'], 'not_found')
            self.assertIn('impact-asset', no_c['canvas_lookup']['manual_check_hint'])

            # Prompt-craft route with and without genre exposes asset_change at top level
            r_no_g = prompt_craft.recommend_workflow(brief='把夜市换成烧烤店里', stage='edit', project_dir=proj)
            self.assertTrue(r_no_g['asset_change']['detected'])
            self.assertEqual([s['id'] for s in r_no_g['asset_change']['canvas_lookup']['affected_shots']], ['A-open', 'C-guests'])
            r_with_g = prompt_craft.recommend_workflow(genre='food_beverage', brief='把夜市换成烧烤店里', stage='edit', project_dir=proj)
            self.assertTrue(r_with_g['asset_change']['detected'])
            self.assertEqual(r_with_g['asset_change']['rollback_stage'], 1)

    def test_storyboard_redesign_guard_rejects_character_or_flashback_only_refs(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / 'board'
            base.mkdir()
            bible = {
                'characters': [{'id': 'C01', 'ref_path': '../lookdev-v1/C01_boss.jpg'}],
                'environments': [
                    {'id': 'E03_hist', 'role': 'historical_insert', 'empty_plate_path': '../lookdev-v1/E03_1959.jpg'},
                    {'id': 'E01_bbq', 'name': '烧烤店室内', 'empty_plate_path': '../lookdev-v2/E01_bbq.jpg'},
                    {'id': 'E04_factory', 'name': '酒厂车间', 'empty_plate_path': '../lookdev-v1/E04_factory.jpg'},
                ],
                'props': [{'id': 'P01', 'ref_path': '../lookdev-v1/P01_bottle.jpg'}],
            }
            # 1. Missing new main BBQ plate: only character + 1959 historical flashback -> failed
            bad_shots = [{
                'id': 'A-bbq-v2',
                'title': '烧烤店室内开场与老板娘重拍',
                'duration': 10,
                'environment_id': 'E01_bbq',
                'script': '从夜市改成烧烤店室内看墙上电视',
                'prompt': '烧烤店室内暖黄吊灯下食客看墙上壁挂电视。',
                'refs': ['../lookdev-v1/C01_boss.jpg', '../lookdev-v1/E03_1959.jpg'],
            }]
            res_bad = asset_change.check_storyboard_asset_redesign(bad_shots, cast_bible=bible, base_dir=base)
            self.assertEqual(res_bad['status'], 'failed')

            # 2. Unregistered filename-only hint (no explicit role, not in cast_bible) MUST NOT pass
            hint_only = [{**bad_shots[0], 'environment_id': '', 'refs': ['../lookdev-v2/E99_random_env.jpg']}]
            res_hint = asset_change.check_storyboard_asset_redesign(hint_only, cast_bible=bible, base_dir=base)
            self.assertEqual(res_hint['status'], 'failed')
            self.assertTrue(res_hint['warnings'])

            # 3. Wrong environment (E04_factory when target environment_id=E01_bbq) MUST NOT pass
            wrong_env = [{**bad_shots[0], 'refs': ['../lookdev-v1/E04_factory.jpg']}]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(wrong_env, cast_bible=bible, base_dir=base)['status'], 'failed')

            # 4. Known character mislabeled as role='environment' MUST be rejected (cannot wash known character!)
            washed = [{**bad_shots[0], 'environment_id': '', 'refs': [{'path': '../lookdev-v1/C01_boss.jpg', 'role': 'environment'}]}]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(washed, cast_bible=bible, base_dir=base)['status'], 'failed')

            # 5. Character redesign with ONLY shot.cast=['C01'] and NO character ref in refs MUST fail
            char_no_ref = [{'id': 'C-red', 'asset_change': ['character'], 'cast': ['C01'], 'refs': []}]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(char_no_ref, cast_bible=bible, base_dir=base)['status'], 'failed')

            # 6. Registered target environment plate (resolved via base_dir) OR explicit role dict passes!
            good_shots = [{
                **bad_shots[0],
                'refs': ['../lookdev-v1/C01_boss.jpg', '../lookdev-v2/E01_bbq.jpg', '../lookdev-v1/E03_1959.jpg'],
            }]
            res_good = asset_change.check_storyboard_asset_redesign(good_shots, cast_bible=bible, base_dir=base)
            self.assertEqual(res_good['status'], 'passed', res_good)
            explicit_role_shot = [{
                **bad_shots[0], 'environment_id': '',
                'refs': [{'path': '../lookdev-v2/new_bbq_plate.jpg', 'role': 'environment'}],
            }]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(explicit_role_shot, cast_bible=bible, base_dir=base)['status'], 'passed')

            # 7. Board-level asset_change scoped to episode 01 must NOT leak onto episode 02 shots
            ep_board = {'episode': '01', 'asset_change': ['environment']}
            ep2_shot = [{'id': 'EP2-S1', 'episode': '02', 'refs': []}]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(ep2_shot, board_meta=ep_board)['status'], 'passed')

            # 8. Pure T2V without refs passes; T2V with old refs/replaces_assets does NOT bypass!
            t2v_pure = [{**bad_shots[0], 'generation_mode': 't2v', 'refs': []}]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(t2v_pure)['status'], 'passed')
            t2v_with_refs = [{**bad_shots[0], 'generation_mode': 't2v'}]
            self.assertEqual(asset_change.check_storyboard_asset_redesign(t2v_with_refs, cast_bible=bible, base_dir=base)['status'], 'failed')


class CanvasAssetDependencyAndGateTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = canvas.create_project('依赖测试', project_id='ad', engine_dir=self.root)['project']
        self.e1 = _make_png(self.root / 'e1.png', (10, 20, 30))
        self.e2 = _make_png(self.root / 'e2.png', (30, 40, 50))
        self.e4 = _make_png(self.root / 'e4.png', (50, 60, 70))
        self.e2_v2 = _make_png(self.root / 'e2_v2.png', (90, 80, 70))
        self.v_a = self.root / 'a.mp4'
        self.v_b = self.root / 'b.mp4'
        self.v_c = self.root / 'c.mp4'
        for vp, tag in ((self.v_a, b'vid-a'), (self.v_b, b'vid-b'), (self.v_c, b'vid-c')):
            vp.write_bytes(tag)

        canvas.upsert_node('ad', 'E01', kind='image', title='夜市主机位', file_path=str(self.e1), approved=True, engine_dir=self.root)
        canvas.upsert_node('ad', 'E02', kind='image', title='夜市反打机位', file_path=str(self.e2), approved=True, engine_dir=self.root)
        canvas.upsert_node('ad', 'E04', kind='image', title='酒厂车间', file_path=str(self.e4), approved=True, engine_dir=self.root)

        board_path = self.root / 'shots.json'
        board_path.write_text(json.dumps({
            'episode': '01',
            'shots': [
                {'id': 'S-open', 'order': 1, 'duration': 4, 'scene_id': 'bbq', 'asset_nodes': ['E01', 'E02'], 'audio_bridge': '掌声衔接入酒厂蒸汽声'},
                {'id': 'S-factory', 'order': 2, 'duration': 4, 'scene_id': 'factory', 'asset_nodes': ['E04']},
                {'id': 'S-guests', 'order': 3, 'duration': 4, 'scene_id': 'bbq', 'asset_nodes': ['E02']},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        canvas.import_storyboard('ad', board_path, engine_dir=self.root)
        canvas.upsert_node('ad', 'S-open', kind='video', file_path=str(self.v_a), connect_from=['E01', 'E02'], approved=True, engine_dir=self.root)
        canvas.upsert_node('ad', 'S-factory', kind='video', file_path=str(self.v_b), connect_from=['E04'], approved=True, engine_dir=self.root)
        canvas.upsert_node('ad', 'S-guests', kind='video', file_path=str(self.v_c), connect_from=['E02'], approved=True, engine_dir=self.root)

    def test_impact_asset_cross_non_adjacent_shots_and_excludes_unrelated(self):
        prog = canvas.production_progress('ad', impact_assets=['E02'], engine_dir=self.root)
        self.assertEqual(sorted(prog['ready']), ['S-factory', 'S-guests', 'S-open'])
        impact = prog['asset_impact']
        aff_ids = [s['id'] for s in impact['affected_shots']]
        self.assertEqual(aff_ids, ['S-open', 'S-guests'])
        self.assertEqual(impact['unaffected_shots'], ['S-factory'])

    def test_same_id_and_new_id_replaces_persistently_invalidate_and_respect_locks(self):
        # Lock S-guests to verify locks are NEVER silently removed
        canvas.update_node('ad', 'S-guests', locked=True, engine_dir=self.root)
        base_rev = canvas.load_canvas('ad', engine_dir=self.root)['canvas']['revision']

        # Unapproved candidate take on E02 must NOT invalidate shots
        cand = _make_png(self.root / 'e2_draft.png', (12, 34, 56))
        canvas.upsert_node('ad', 'E02', kind='image', file_path=str(cand), engine_dir=self.root)
        prog_unapproved = canvas.production_progress('ad', engine_dir=self.root)
        self.assertEqual(sorted(prog_unapproved['ready']), ['S-factory', 'S-guests', 'S-open'])

        # Validation of --replaces rejects invalid targets and cycles
        with self.assertRaises(ValueError):
            canvas.upsert_node('ad', 'bad-vid', kind='video', replaces=['E02'], engine_dir=self.root)
        with self.assertRaises(ValueError):
            canvas.upsert_node('ad', 'E02', kind='image', replaces=['E02'], engine_dir=self.root)

        # Unapproved E02-v2 --replaces E02 must NOT invalidate yet
        canvas.upsert_node('ad', 'E02-v2', kind='image', title='烧烤店反打', file_path=str(self.e2_v2), replaces=['E02'], engine_dir=self.root)
        self.assertEqual(sorted(canvas.production_progress('ad', engine_dir=self.root)['ready']), ['S-factory', 'S-guests', 'S-open'])

        # Cycle check: E02 cannot replace E02-v2
        with self.assertRaisesRegex(ValueError, 'cycle'):
            canvas.upsert_node('ad', 'E02', kind='image', replaces=['E02-v2'], engine_dir=self.root)

        # Approving E02-v2 persistently invalidates BOTH S-open and S-guests (without needing --since), leaves S-factory ready!
        canvas.update_node('ad', 'E02-v2', approved=True, engine_dir=self.root)
        prog = canvas.production_progress('ad', since=base_rev, engine_dir=self.root)
        self.assertEqual(prog['ready'], ['S-factory'])
        self.assertEqual(sorted(prog['changed']), ['S-guests', 'S-open'])
        pend_map = {p['id']: p for p in prog['pending']}
        self.assertEqual(pend_map['S-open']['action'], 'review_assets')
        self.assertEqual(pend_map['S-guests']['action'], 'review_assets')
        self.assertTrue(pend_map['S-guests']['locked'])
        # Confirm lock was preserved on disk
        doc = canvas.load_canvas('ad', engine_dir=self.root)['canvas']
        self.assertTrue(next(n for n in doc['nodes'] if n['id'] == 'S-guests')['locked'])

        # export_edit_plan refuses stale shots
        with patch.object(core, 'probe', return_value={'kind': 'video', 'duration': 5, 'has_audio': True}):
            with self.assertRaisesRegex(ValueError, '依赖视觉资产已变更'):
                canvas.export_edit_plan('ad', self.root / 'plan.json', engine_dir=self.root)

        # Repair path 1: switching back to old take or re-approving stale take WITHOUT --confirm-assets is rejected
        with self.assertRaisesRegex(ValueError, 'confirm-assets'):
            canvas.update_node('ad', 'S-open', active_take=0, approved=True, engine_dir=self.root)
        # Explicit --confirm-assets after review succeeds for S-open and binds live snapshot
        canvas.update_node('ad', 'S-open', approved=True, confirm_assets=True, engine_dir=self.root)
        self.assertIn('S-open', canvas.production_progress('ad', engine_dir=self.root)['ready'])

        # Repair path 2: unlock S-guests, attach new take generated with E02-v2, update shot asset_nodes, approve -> ready
        canvas.update_node('ad', 'S-guests', locked=False, engine_dir=self.root)
        board2 = self.root / 'shots2.json'
        board2.write_text(json.dumps({'episode': '01', 'shots': [{'id': 'S-guests', 'asset_nodes': ['E02-v2']}]}), encoding='utf-8')
        canvas.import_storyboard('ad', board2, engine_dir=self.root)
        v_c2 = self.root / 'c_v2.mp4'
        v_c2.write_bytes(b'vid-c-v2')
        snap_v2 = {'E02-v2': asset_change.snapshot_visual_asset(canvas.load_canvas('ad', engine_dir=self.root)['canvas'], 'E02-v2')}
        canvas.upsert_node('ad', 'S-guests', kind='video', file_path=str(v_c2),
                           used_ref_nodes=['E02-v2'], used_ref_snapshots=snap_v2, approved=True, engine_dir=self.root)
        self.assertEqual(sorted(canvas.production_progress('ad', engine_dir=self.root)['ready']), ['S-factory', 'S-guests', 'S-open'])

        # Switching back to old take 0 of S-guests MUST NOT wash away stale status!
        with self.assertRaisesRegex(ValueError, 'confirm-assets'):
            canvas.update_node('ad', 'S-guests', active_take=0, approved=True, engine_dir=self.root)

    def test_disk_tamper_and_unapprove_invalidate_and_block_approval(self):
        # Disk modification on approved E04 invalidates S-factory
        _make_png(self.e4, (200, 10, 10))
        prog = canvas.production_progress('ad', engine_dir=self.root)
        self.assertNotIn('S-factory', prog['ready'])
        self.assertEqual(next(p for p in prog['pending'] if p['id'] == 'S-factory')['action'], 'review_assets')
        # Unapproving E01 invalidates S-open and blocks even --confirm-assets because dependency is unavailable
        canvas.update_node('ad', 'E01', approved=False, engine_dir=self.root)
        with self.assertRaisesRegex(ValueError, '批准前所有依赖视觉资产必须'):
            canvas.update_node('ad', 'S-open', approved=True, confirm_assets=True, engine_dir=self.root)

    def test_pre_generation_gate_blocks_superseded_or_missing_assets_even_with_force_and_tracks_inflight(self):
        canvas.upsert_node('ad', 'E02-v2', kind='image', title='烧烤店反打', file_path=str(self.e2_v2),
                           replaces=['E02'], approved=True, engine_dir=self.root)
        media = canvas.media_providers
        provider = {'id': 'mock', 'base_url': 'https://example.test', 'api_key': 'test'}
        offering = {'offering_key': 'test', 'invocation_id': 'demo', 'protocol': 'wuwu-videos',
                    'max_ref_images': 5, 'capabilities': ['reference-to-video'],
                    'durations': {'min': 1, 'max': 10, 'default': 4}, 'duration_field': 'duration',
                    'pricing': {'base': 2, 'currency': 'credits', 'mode': 'per_second'}}
        self.enterContext(patch.object(media, 'resolve_model_offering', return_value=(provider, {'id': 'demo'}, offering)))
        stage = self.enterContext(patch.object(media, 'stage_reference_media', return_value={'url': 'https://example.test/ref.png'}))
        submit = self.enterContext(patch.object(media, '_http_json', return_value={'status': 'completed', 'url': 'https://example.test/out.mp4'}))

        # 1. Passing superseded E02 (even with force=True) is blocked BEFORE upload/network!
        dry = canvas.generate_to_canvas(
            'ad', 'S-guests', provider_id='mock', model_id='demo', kind='video',
            prompt='烧烤店室内来客说话', duration=4, ref_nodes=['E02'], dry_run=True, engine_dir=self.root,
        )
        self.assertTrue(dry['prompt_guard']['blockers'])
        with self.assertRaisesRegex(ValueError, 'asset gate'):
            canvas.generate_to_canvas(
                'ad', 'S-guests', provider_id='mock', model_id='demo', kind='video',
                prompt='烧烤店室内来客说话', duration=4, ref_nodes=['E02'], force=True, engine_dir=self.root,
            )
        # 2. Only connecting via connect_from without passing E02-v2 in ref_nodes is ALSO blocked!
        with self.assertRaisesRegex(ValueError, 'asset gate'):
            canvas.generate_to_canvas(
                'ad', 'S-guests', provider_id='mock', model_id='demo', kind='video',
                prompt='烧烤店室内来客说话', duration=4, connect_from=['E02-v2'], force=True, engine_dir=self.root,
            )
        stage.assert_not_called()
        submit.assert_not_called()

        # 3. Update shot.asset_nodes to E02-v2, pass E02-v2, and mutate E02-v2 IN-FLIGHT during execute_generation
        b_upd = self.root / 'shots_upd.json'
        b_upd.write_text(json.dumps({'episode': '01', 'shots': [{'id': 'S-guests', 'asset_nodes': ['E02-v2']}]}), encoding='utf-8')
        canvas.import_storyboard('ad', b_upd, engine_dir=self.root)
        e2_v3 = _make_png(self.root / 'e2_v3.png', (150, 150, 150))

        def _fake_exec(*args, **kwargs):
            # Asset changes WHILE generation job is in flight!
            canvas.upsert_node('ad', 'E02-v2', kind='image', file_path=str(e2_v3), approved=True, engine_dir=self.root)
            out_file = self.root / 'generated_inflight.mp4'
            out_file.write_bytes(b'inflight-video')
            return {'primary_path': str(out_file), 'job_id': 'job-inflight', 'cost_estimate': {'amount': 8, 'currency': 'credits'}}

        with patch.object(media, 'execute_generation', side_effect=_fake_exec):
            canvas.generate_to_canvas(
                'ad', 'S-guests', provider_id='mock', model_id='demo', kind='video',
                prompt='烧烤店室内来客说话', duration=4, ref_nodes=['E02-v2'], auto_cfr=False, engine_dir=self.root,
            )
        # Approving that take without --confirm-assets MUST fail because E02-v2 changed while job was in flight!
        with self.assertRaisesRegex(ValueError, 'confirm-assets'):
            canvas.update_node('ad', 'S-guests', approved=True, engine_dir=self.root)

    def test_single_call_edge_approve_transitive_chain_confirm_rechange_and_empty_snapshot(self):
        # 1. Single-call upsert_node with connect_from + approved=True binds first snapshot immediately!
        v_edge = self.root / 'edge_only.mp4'
        v_edge.write_bytes(b'edge-vid')
        canvas.upsert_node('ad', 'S-edge', kind='video', file_path=str(v_edge), connect_from=['E01'], approved=True, engine_dir=self.root)
        # Same-ID update on E01 MUST immediately invalidate S-edge
        e1_new = _make_png(self.root / 'e1_new.png', (111, 222, 33))
        canvas.upsert_node('ad', 'E01', kind='image', file_path=str(e1_new), approved=True, engine_dir=self.root)
        self.assertNotIn('S-edge', canvas.production_progress('ad', engine_dir=self.root)['ready'])

        # 2. Transitive replacement chain E02 -> E02-v2 -> E02-v3 AND post-confirm mutation on E02-v2
        canvas.upsert_node('ad', 'E02-v2', kind='image', title='烧烤店v2', file_path=str(self.e2_v2),
                           replaces=['E02'], approved=True, engine_dir=self.root)
        # Confirm keeping S-guests against E02-v2
        canvas.update_node('ad', 'S-guests', approved=True, confirm_assets=True, engine_dir=self.root)
        self.assertIn('S-guests', canvas.production_progress('ad', engine_dir=self.root)['ready'])
        # Now update E02-v2 same-ID -> MUST re-invalidate S-guests!
        e2_v2b = _make_png(self.root / 'e2_v2b.png', (77, 88, 99))
        canvas.upsert_node('ad', 'E02-v2', kind='image', file_path=str(e2_v2b), approved=True, engine_dir=self.root)
        self.assertNotIn('S-guests', canvas.production_progress('ad', engine_dir=self.root)['ready'])
        canvas.update_node('ad', 'S-guests', approved=True, confirm_assets=True, engine_dir=self.root)
        self.assertIn('S-guests', canvas.production_progress('ad', engine_dir=self.root)['ready'])
        # Now add E02-v3 replacing E02-v2 -> transitive A->B->C MUST re-invalidate S-guests!
        e2_v3 = _make_png(self.root / 'e2_v3.png', (44, 55, 66))
        canvas.upsert_node('ad', 'E02-v3', kind='image', title='烧烤店v3', file_path=str(e2_v3),
                           replaces=['E02-v2'], approved=True, engine_dir=self.root)
        prog_chain = canvas.production_progress('ad', engine_dir=self.root)
        self.assertNotIn('S-guests', prog_chain['ready'])
        self.assertIn('E02-v3', prog_chain['asset_dependencies']['E02']['effective_replacements'])
        # Unapproving E02-v3 after confirming against it MUST also catch non-empty -> empty shift
        canvas.update_node('ad', 'S-guests', approved=True, confirm_assets=True, engine_dir=self.root)
        canvas.update_node('ad', 'E02-v3', approved=False, engine_dir=self.root)
        self.assertNotIn('S-guests', canvas.production_progress('ad', engine_dir=self.root)['ready'])

        # 3. Empty snapshot {} (approved with 0 visual deps) vs untouched legacy: adding asset_nodes invalidates!
        v_plain = self.root / 'plain.mp4'
        v_plain.write_bytes(b'plain-vid')
        canvas.upsert_node('ad', 'S-plain', kind='video', file_path=str(v_plain), approved=True, engine_dir=self.root)
        self.assertIn('S-plain', canvas.production_progress('ad', engine_dir=self.root)['ready'])
        b_bind = self.root / 'bind_plain.json'
        b_bind.write_text(json.dumps({'episode': '02', 'shots': [{'id': 'S-plain', 'asset_nodes': ['E04']}]}), encoding='utf-8')
        canvas.import_storyboard('ad', b_bind, episode='02', engine_dir=self.root)
        self.assertNotIn('S-plain', canvas.production_progress('ad', episode='02', engine_dir=self.root)['ready'])

    def test_pre_generation_rejects_old_new_mix_copied_old_unknown_role_and_isolates_ledger_jobs(self):
        canvas.upsert_node('ad', 'E02-v2', kind='image', title='烧烤店反打', file_path=str(self.e2_v2),
                           replaces=['E02'], approved=True, engine_dir=self.root)
        doc = canvas.load_canvas('ad', engine_dir=self.root)['canvas']
        # 1. Mixing old E02 + new E02-v2 MUST be blocked!
        b_mix = asset_change.check_canvas_generation_asset_blockers(
            doc, 'S-guests', kind='video', ref_nodes=['E02', 'E02-v2'],
        )
        self.assertTrue(any('禁止新旧混传' in b for b in b_mix), b_mix)
        # 2. Passing copied file of superseded E02 via ref_images MUST be blocked!
        e2_copy = self.root / 'copy_of_old.png'
        shutil.copy2(self.e2, e2_copy)
        b_copy = asset_change.check_canvas_generation_asset_blockers(
            doc, 'S-guests', kind='video', ref_images=[str(e2_copy)],
        )
        self.assertTrue(any('取代的旧资产' in b for b in b_copy), b_copy)
        # 3. Unknown visual node must NOT default to 'environment' when prompt explicitly asks to swap scene!
        unk_img = _make_png(self.root / 'mystery.png', (15, 25, 35))
        canvas.upsert_node('ad', 'N99', kind='image', title='未分类参考', file_path=str(unk_img), approved=True, engine_dir=self.root)
        doc2 = canvas.load_canvas('ad', engine_dir=self.root)['canvas']
        b_unk = asset_change.check_canvas_generation_asset_blockers(
            doc2, 'S-new', kind='video', prompt='把夜市换成烧烤店室内重新拍', ref_nodes=['N99'],
        )
        self.assertTrue(any('环境场景重做' in b for b in b_unk), b_unk)
        # Normal visual description mentioning BBQ interior without swap verb must NOT false-trigger!
        b_norm = asset_change.check_canvas_generation_asset_blockers(
            doc2, 'S-new', kind='video', prompt='烧烤店室内暖黄吊灯下食客举杯欢笑。', ref_nodes=['N99'],
        )
        self.assertEqual(b_norm, [])

        # 4. Two interleaved jobs in GenerationLedger preserve distinct per-job canvas_refs on resume!
        from generation_ledger import GenerationLedger
        ledger = GenerationLedger(self.root)
        snap_v1 = {'E04': asset_change.snapshot_visual_asset(doc2, 'E04')}
        e4_v2 = _make_png(self.root / 'e4_v2.png', (180, 120, 60))
        canvas.upsert_node('ad', 'E04', kind='image', file_path=str(e4_v2), approved=True, engine_dir=self.root)
        doc3 = canvas.load_canvas('ad', engine_dir=self.root)['canvas']
        snap_v2 = {'E04': asset_change.snapshot_visual_asset(doc3, 'E04')}
        j1_out = self.root / 'j1.mp4'
        j2_out = self.root / 'j2.mp4'
        j1_out.write_bytes(b'j1-video')
        j2_out.write_bytes(b'j2-video')
        ledger.reserve('k1', {
            'id': 'job-old', 'project_id': 'ad', 'node_id': 'S-factory', 'provider_id': 'mock',
            'kind': 'video', 'status': 'completed', 'local_paths': [str(j1_out)], 'primary_path': str(j1_out),
            'cost': {'amount': 4, 'currency': 'credits'}, 'budget': None, 'project_budget': None,
            'canvas_refs': {'used_ref_nodes': ['E04'], 'used_ref_snapshots': snap_v1},
        })
        ledger.reserve('k2', {
            'id': 'job-new', 'project_id': 'ad', 'node_id': 'S-factory', 'provider_id': 'mock',
            'kind': 'video', 'status': 'completed', 'local_paths': [str(j2_out)], 'primary_path': str(j2_out),
            'cost': {'amount': 4, 'currency': 'credits'}, 'budget': None, 'project_budget': None,
            'canvas_refs': {'used_ref_nodes': ['E04'], 'used_ref_snapshots': snap_v2},
        })
        # Public jobs listing MUST NOT leak canvas_refs
        self.assertNotIn('canvas_refs', canvas.media_providers.generation_jobs('ad', engine_dir=self.root)[0])
        # Resuming job-old attaches snap_v1 -> approving without --confirm-assets fails because E04 is now v2!
        with patch.object(canvas.media_providers, 'resume_generation', return_value={'primary_path': str(j1_out), 'job_id': 'job-old'}):
            canvas.resume_to_canvas('ad', 'job-old', auto_cfr=False, engine_dir=self.root)
        with self.assertRaisesRegex(ValueError, 'confirm-assets'):
            canvas.update_node('ad', 'S-factory', approved=True, engine_dir=self.root)
        # Resuming job-new attaches snap_v2 -> approving succeeds cleanly!
        with patch.object(canvas.media_providers, 'resume_generation', return_value={'primary_path': str(j2_out), 'job_id': 'job-new'}):
            canvas.resume_to_canvas('ad', 'job-new', auto_cfr=False, engine_dir=self.root)
        canvas.update_node('ad', 'S-factory', approved=True, engine_dir=self.root)
        self.assertIn('S-factory', canvas.production_progress('ad', engine_dir=self.root)['ready'])

    def test_api_arguments_from_params_covers_new_canvas_and_finalize_flags(self):
        a_up = api.arguments_from_params('canvas', {'subcommand': 'upsert', 'project': 'ad', 'id': 'E02-v2', 'kind': 'image', 'replaces': ['E02', 'E01']})
        self.assertEqual(a_up.count('--replaces'), 2)
        a_upd = api.arguments_from_params('canvas', {'subcommand': 'update-node', 'project': 'ad', 'id': 'S1', 'approved': 'true', 'confirm_assets': True})
        self.assertIn('--confirm-assets', a_upd)
        a_prog = api.arguments_from_params('canvas', {'subcommand': 'progress', 'project': 'ad', 'impact_asset': ['E01', 'E02']})
        self.assertEqual(a_prog.count('--impact-asset'), 2)
        a_fin = api.arguments_from_params('editorial-ops', {
            'subcommand': 'finalize', 'audit': 'a.json', 'export': 'm.mp4', 'review': 'r.json', 'out': 'out.json',
        })
        self.assertEqual(a_fin[:2], ['finalize', '--audit'])
        self.assertIn('--review', a_fin)
        self.assertIn('--out', a_fin)

    def test_import_storyboard_scopes_board_redesign_resolves_relative_refs_and_blocks_old_takes(self):
        bdir = self.root / 'sub_board'
        bdir.mkdir()
        bbq_plate = _make_png(self.root / 'bbq_new_plate.png', (120, 80, 40))
        hist_plate = _make_png(self.root / 'E03_1959_hist.png', (60, 60, 60))
        unapproved_plate = _make_png(self.root / 'bbq_draft.png', (10, 10, 10))

        # Board-level asset_change scoped ONLY to S-bbq (using route's affected_shots object format)
        board_file = bdir / 'redesign_board.json'
        board_file.write_text(json.dumps({
            'episode': '01',
            'asset_change': {'types': ['environment'], 'affected_shots': [{'id': 'S-bbq'}]},
            'cast_bible': {
                'environments': [
                    {'id': 'E_BBQ', 'name': '烧烤店新空景', 'empty_plate_path': '../bbq_new_plate.png'},
                    {'id': 'E_HIST', 'role': 'historical_insert', 'empty_plate_path': '../E03_1959_hist.png'},
                ],
            },
            'shots': [
                {'id': 'S-bbq', 'order': 10, 'duration': 4, 'environment_id': 'E_BBQ',
                 'refs': [{'path': '../bbq_new_plate.png', 'role': 'environment'}]},
                {'id': 'S-other', 'order': 11, 'duration': 4, 'refs': []},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        canvas.import_storyboard('ad', board_file, episode='01', engine_dir=self.root)
        # Upload E_BBQ with take 0 (unapproved draft) and E_HIST (approved historical insert)
        canvas.upsert_node('ad', 'E_BBQ', kind='image', title='烧烤店新空景', file_path=str(unapproved_plate), engine_dir=self.root)
        canvas.upsert_node('ad', 'E_HIST', kind='image', title='1959历史井场', file_path=str(hist_plate), approved=True, engine_dir=self.root)
        doc = canvas.load_canvas('ad', engine_dir=self.root)['canvas']
        s_bbq = next(n for n in doc['nodes'] if n['id'] == 'S-bbq')
        s_other = next(n for n in doc['nodes'] if n['id'] == 'S-other')
        self.assertEqual(s_bbq['shot'].get('asset_change'), ['environment'])
        self.assertNotIn('asset_change', s_other['shot'])

        # 1. Passing unapproved raw path or historical insert MUST fail for S-bbq; S-other stays unaffected!
        self.assertTrue(asset_change.check_canvas_generation_asset_blockers(
            doc, 'S-bbq', kind='video', ref_images=[str(bbq_plate)],
        ))
        self.assertTrue(asset_change.check_canvas_generation_asset_blockers(
            doc, 'S-bbq', kind='video', ref_nodes=['E_HIST'],
        ))
        self.assertEqual(asset_change.check_canvas_generation_asset_blockers(doc, 'S-other', kind='video'), [])

        # 2. Approve take 1 (bbq_plate) on E_BBQ: passing old take 0 path or mixing old+new MUST fail; approved E_BBQ passes!
        canvas.upsert_node('ad', 'E_BBQ', kind='image', title='烧烤店新空景', file_path=str(bbq_plate), approved=True, engine_dir=self.root)
        doc2 = canvas.load_canvas('ad', engine_dir=self.root)['canvas']
        b_old_take = asset_change.check_canvas_generation_asset_blockers(
            doc2, 'S-bbq', kind='video', ref_nodes=['E_BBQ'], ref_images=[str(unapproved_plate)],
        )
        self.assertTrue(any('旧版/未采用版本' in b for b in b_old_take), b_old_take)
        self.assertEqual(
            asset_change.check_canvas_generation_asset_blockers(doc2, 'S-bbq', kind='video', ref_nodes=['E_BBQ']),
            [],
        )


class CreativeReviewAndFinalizeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.c1 = self.root / 'c1.mp4'
        self.c2 = self.root / 'c2.mp4'
        self.c1.write_bytes(b'clip1')
        self.c2.write_bytes(b'clip2')
        self.end_png = _make_png(self.root / 'endcard.png', (240, 235, 225))
        self.mix_wav = _make_wav(self.root / 'full_mix.wav', 10.0)
        self.bridge_wav = _make_wav(self.root / 'room_bridge.wav', 1.2)
        self.vo_wav = _make_wav(self.root / 'lab_vo.wav', 2.0)

    def _base_probes(self):
        return {
            str(self.c1.resolve()): {'kind': 'video', 'duration': 6.0, 'has_audio': True, 'has_video': True},
            str(self.c2.resolve()): {'kind': 'video', 'duration': 6.0, 'has_audio': False, 'has_video': True},
            str(self.end_png.resolve()): {'kind': 'image', 'duration': 0.0, 'has_audio': False, 'has_video': True},
            str(self.mix_wav.resolve()): {'kind': 'audio', 'duration': 10.0, 'has_audio': True},
            str(self.bridge_wav.resolve()): {'kind': 'audio', 'duration': 1.2, 'has_audio': True},
            str(self.vo_wav.resolve()): {'kind': 'audio', 'duration': 2.0, 'has_audio': True},
        }

    def test_validate_plan_new_editorial_and_art_direction_and_ignored_font_path(self):
        font_stub = self.root / 'dummy.ttf'
        font_stub.write_bytes(b'TTF')
        plan = {
            'schema_version': 2,
            'name': 'demo',
            'canvas': {'width': 1280, 'height': 720, 'fps': 24},
            'art_direction': {
                'motif': '东北工业印记与暖纸印刷',
                'palette': {'primary': '#8B2E22', 'background': '#F2EDE1', 'text': '#2A2522'},
                'typography': {'title_font': 'Noto Serif SC', 'subtitle_font': 'Microsoft YaHei'},
                'layout_margins': '底部留白 10%，无框排印',
                'motion_logic': '7-13 帧克制溶解',
            },
            'clips': [
                {
                    'path': str(self.c1), 'start': 0.0, 'duration': 4.0, 'track': 'video',
                    'editorial': {
                        'shot_id': 'S1', 'scene_id': 'bbq',
                        'entry_bridge': '烧烤店炭火声入场',
                        'audio_bridge': '掌声渐退入酒厂蒸汽声',
                        'bridge_track': 'room_bridge',
                        'required_speech': ['大庆的第一口油井'],
                        'voice_source': 'native_video_audio',
                    },
                },
                {
                    'path': str(self.c2), 'start': 4.0, 'duration': 4.0, 'track': 'video', 'volume': 0.0,
                    'editorial': {'shot_id': 'S2', 'scene_id': 'distillery', 'required_speech': ['用色谱仪把关'], 'voice_source': 'live_recording'},
                },
            ],
            'audio': [{'path': str(self.mix_wav), 'start': 0.0, 'duration': 8.0, 'track': 'mix'}],
            'captions': [{'kind': 'graphic', 'text': '大庆的第一口油井', 'start': 0.5, 'duration': 2.0, 'font_path': str(font_stub)}],
        }
        p_file = self.root / 'plan.json'
        p_file.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        with patch.object(core, 'probe', side_effect=lambda p: self._base_probes()[str(Path(p).resolve())]):
            val_plan, probes, warnings = core.validate_plan(p_file)
        self.assertTrue(any('font_path without font=' in w for w in warnings), warnings)

        # Invalid voice_source is rejected
        bad_plan = json.loads(json.dumps(plan))
        bad_plan['clips'][0]['editorial']['voice_source'] = 'magic_robot'
        bad_file = self.root / 'bad_plan.json'
        bad_file.write_text(json.dumps(bad_plan, ensure_ascii=False), encoding='utf-8')
        with patch.object(core, 'probe', side_effect=lambda p: self._base_probes()[str(Path(p).resolve())]):
            with self.assertRaisesRegex(ValueError, 'voice_source'):
                core.validate_plan(bad_file)

    def test_sound_bridge_full_mix_dissolve_only_and_dedicated_track(self):
        probes = self._base_probes()
        # 1. Declared audio_bridge + ONLY visual dissolve + full-length mix -> MUST still flag missing_audio_bridge!
        plan_no_bridge = {
            'schema_version': 2, 'name': 'bridge-check', 'canvas': {'width': 1280, 'height': 720, 'fps': 24},
            'clips': [
                {'path': str(self.c1.resolve()), 'start': 0.0, 'duration': 4.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'S1', 'scene_id': 'bbq', 'audio_bridge': '掌声渐退入酒厂蒸汽声'}},
                {'path': str(self.c2.resolve()), 'start': 4.0, 'duration': 4.0, 'track': 'video', 'volume': 0.0,
                 'transition': {'name': 'blur_dissolve', 'frames': 12},
                 'editorial': {'shot_id': 'S2', 'scene_id': 'distillery'}},
            ],
            'audio': [{'path': str(self.mix_wav.resolve()), 'start': 0.0, 'duration': 8.0, 'track': 'mix', 'volume': 1.0}],
            'captions': [], 'overlays': [],
        }
        cr1 = creative_review.build_creative_review(plan_no_bridge, probes)
        cut0 = cr1['editorial_design']['cut_table'][0]
        self.assertEqual(cut0['status'], 'missing_audio_bridge')
        self.assertTrue(cut0['actual_audio_bridge']['premixed_unverifiable'])
        self.assertFalse(cut0['actual_audio_bridge']['verified'])

        # 2. Explicit bridge_track='mix' / 'bgm' MUST STILL be rejected as non-dedicated!
        plan_mix_named = json.loads(json.dumps(plan_no_bridge))
        plan_mix_named['clips'][0]['editorial']['bridge_track'] = 'mix'
        cr_mix = creative_review.build_creative_review(plan_mix_named, probes)
        self.assertEqual(cr_mix['editorial_design']['cut_table'][0]['status'], 'missing_audio_bridge')
        self.assertFalse(cr_mix['editorial_design']['cut_table'][0]['actual_audio_bridge']['verified'])

        # 3. Dedicated audible bridge track spanning across 4.0s (3.5s -> 4.6s) -> verified & implemented!
        plan_with_bridge = json.loads(json.dumps(plan_no_bridge))
        plan_with_bridge['audio'].append({
            'path': str(self.bridge_wav.resolve()), 'start': 3.5, 'duration': 1.1, 'track': 'room_bridge', 'volume': 0.8,
        })
        cr2 = creative_review.build_creative_review(plan_with_bridge, probes)
        cut_ok = cr2['editorial_design']['cut_table'][0]
        self.assertEqual(cut_ok['status'], 'implemented')
        self.assertTrue(cut_ok['actual_audio_bridge']['verified'])
        self.assertIn('room_bridge', cut_ok['actual_audio_bridge']['dedicated_tracks'])

        # 4. Visual transition promise is NOT satisfied by an audio bridge alone; negated audio_bridge does NOT false-trigger!
        plan_vis_only = json.loads(json.dumps(plan_with_bridge))
        plan_vis_only['clips'][0]['editorial']['audio_bridge'] = '无声桥'
        plan_vis_only['clips'][1].pop('transition', None)
        plan_vis_only['clips'][1]['editorial']['entry_bridge'] = '蒸汽柔焦叠化切入'
        cr_vis = creative_review.build_creative_review(plan_vis_only, probes)
        self.assertEqual(cr_vis['editorial_design']['cut_table'][0]['status'], 'missing_visual_transition')

        # 5. Structured editorial.audio_bridge like '掌声转入蒸汽声' counts as a commitment even without specific keywords!
        plan_phrase = json.loads(json.dumps(plan_no_bridge))
        plan_phrase['clips'][0]['editorial']['audio_bridge'] = '掌声转入蒸汽声'
        cr_phrase = creative_review.build_creative_review(plan_phrase, probes)
        self.assertEqual(cr_phrase['editorial_design']['cut_table'][0]['status'], 'missing_audio_bridge')

    def test_speech_completeness_silent_forbidden_tts_and_transcript_binding(self):
        probes = self._base_probes()
        exp_file = self.root / 'export.mp4'
        exp_file.write_bytes(b'fake-export-bytes')
        exp_sha = file_hash.sha256(exp_file)

        # Silent clip with captions only MUST fail speech completeness
        silent_plan = {
            'schema_version': 2, 'name': 'vo-check', 'canvas': {'width': 1280, 'height': 720, 'fps': 24},
            'clips': [
                {'path': str(self.c2.resolve()), 'start': 0.0, 'duration': 3.0, 'track': 'video', 'volume': 0.0,
                 'editorial': {'shot_id': 'S-lab', 'required_speech': ['用色谱仪把关'], 'voice_source': 'live_recording'}},
            ],
            'audio': [],
            'captions': [{'kind': 'graphic', 'text': '用色谱仪把关', 'start': 0.2, 'duration': 2.0, 'font': 'Microsoft YaHei'}],
            'overlays': [],
        }
        cr_silent = creative_review.build_creative_review(silent_plan, probes)
        self.assertFalse(cr_silent['sound_completeness']['pass_sound_completeness'])
        self.assertEqual(cr_silent['sound_completeness']['clips'][0]['status'], 'silent_missing_speech')

        # Forbidden preview/edge TTS voice_source MUST be hard-blocked
        tts_plan = json.loads(json.dumps(silent_plan))
        tts_plan['clips'][0]['editorial']['voice_source'] = 'patched_with_preview_tts'
        tts_plan['audio'] = [{'path': str(self.vo_wav.resolve()), 'start': 0.1, 'duration': 2.0, 'track': 'lab_voice', 'volume': 1.0}]
        cr_tts = creative_review.build_creative_review(tts_plan, probes)
        self.assertFalse(cr_tts['sound_completeness']['pass_sound_completeness'])
        self.assertTrue(cr_tts['sound_completeness']['forbidden_tts_hits'])

        # Transcript with mismatched export SHA-256 MUST be rejected!
        live_plan = json.loads(json.dumps(tts_plan))
        live_plan['clips'][0]['editorial']['voice_source'] = 'live_recording'
        tr_bad = self.root / 'transcript_bad.json'
        tr_bad.write_text(json.dumps({
            'audio_sha256': '0' * 64,
            'segments': [{'start': 0.2, 'end': 2.0, 'text': '用色谱仪把关'}],
        }, ensure_ascii=False), encoding='utf-8')
        cr_bad_tr = creative_review.build_creative_review(
            live_plan, probes, transcript_path=tr_bad, export_probe={'sha256': exp_sha, 'has_audio': True},
        )
        self.assertEqual(cr_bad_tr['sound_completeness']['transcript_binding'], 'sha256_mismatch')
        self.assertFalse(cr_bad_tr['sound_completeness']['pass_sound_completeness'])

        # Unhashed transcript MUST NOT auto-verify!
        tr_unhashed = self.root / 'transcript_unhashed.json'
        tr_unhashed.write_text(json.dumps({
            'segments': [{'start': 0.2, 'end': 2.0, 'text': '用色谱仪把关'}],
        }, ensure_ascii=False), encoding='utf-8')
        cr_unh = creative_review.build_creative_review(
            live_plan, probes, transcript_path=tr_unhashed, export_probe={'sha256': exp_sha, 'has_audio': True},
        )
        self.assertEqual(cr_unh['sound_completeness']['transcript_binding'], 'unverified_unhashed')
        self.assertEqual(cr_unh['sound_completeness']['clips'][0]['status'], 'audio_present_speech_unverified')

        # Matched transcript SHA-256 passes exact window phrase check, while neighbor-only cue outside [0, 3] fails!
        tr_neighbor = self.root / 'transcript_neighbor.json'
        tr_neighbor.write_text(json.dumps({
            'audio_sha256': exp_sha,
            'segments': [{'start': 3.1, 'end': 4.5, 'text': '用色谱仪把关'}],
        }, ensure_ascii=False), encoding='utf-8')
        cr_nb = creative_review.build_creative_review(
            live_plan, probes, transcript_path=tr_neighbor, export_probe={'sha256': exp_sha, 'has_audio': True},
        )
        self.assertEqual(cr_nb['sound_completeness']['clips'][0]['status'], 'missing_required_speech')
        self.assertFalse(cr_nb['sound_completeness']['pass_sound_completeness'])

        # Sibling transcript-report.json with matching files[name] & segments binds cleanly; tampered transcript fails!
        sib_dir = self.root / 'tr_sib'
        sib_dir.mkdir()
        sib_segs = [{'start': 0.2, 'end': 2.0, 'text': '用色谱仪把关，用ERP管生产。'}]
        sib_json = sib_dir / 'transcript.json'
        sib_json.write_text(json.dumps({'segments': sib_segs, 'textAll': sib_segs[0]['text']}, ensure_ascii=False), encoding='utf-8')
        (sib_dir / 'transcript-report.json').write_text(json.dumps({
            'audio': {'sha256': exp_sha.upper()},
            'segments': sib_segs,
            'files': {'transcript.json': sib_json.stat().st_size},
        }, ensure_ascii=False), encoding='utf-8')
        cr_sib = creative_review.build_creative_review(
            live_plan, probes, transcript_path=sib_json, export_probe={'sha256': exp_sha, 'has_audio': True},
        )
        self.assertEqual(cr_sib['sound_completeness']['transcript_binding'], 'matched_export_sha256')
        self.assertEqual(cr_sib['sound_completeness']['clips'][0]['status'], 'transcript_verified')
        # Tamper transcript.json without updating report -> report_mismatch hard blocker!
        sib_json.write_text(json.dumps({'segments': [{'start': 0.2, 'end': 2.0, 'text': '篡改内容'}]}, ensure_ascii=False), encoding='utf-8')
        cr_tamper = creative_review.build_creative_review(
            live_plan, probes, transcript_path=sib_json, export_probe={'sha256': exp_sha, 'has_audio': True},
        )
        self.assertEqual(cr_tamper['sound_completeness']['transcript_binding'], 'report_mismatch')
        self.assertFalse(cr_tamper['sound_completeness']['pass_sound_completeness'])

    def test_finalize_delivery_accepts_complete_verified_review_and_rejects_every_shortcut(self):
        # Synthetic test fixture: FFmpeg color-bar clips + test tone + hand-built .fcproj + simulated review JSON (not real user signoff)
        c1_real = _make_video(self.root / 'real_c1.mp4', duration=2.0, color='#334155', size='320x180', with_audio=True)
        end_real = _make_png(self.root / 'real_end.png', (240, 235, 225), size=(320, 180))
        bridge_real = _make_wav(self.root / 'real_bridge.wav', 1.2)
        exp = _make_video(self.root / 'movie.mp4', duration=3.0, color='#223344', size='320x180', with_audio=True)
        alt_vid = _make_video(self.root / 'audit_dir' / 'comparisons' / 'alt_hardcut.mp4', duration=3.0, color='#442233', size='320x180', with_audio=True)
        exp_sha = file_hash.sha256(exp)
        alt_sha = file_hash.sha256(alt_vid)

        bdir = self.root / 'build'
        pv_dir = bdir / 'previews'
        pv_dir.mkdir(parents=True)
        pv_sub = _make_png(pv_dir / 'frame-0.png', (20, 20, 20), size=(320, 180))
        pv_end = _make_png(pv_dir / 'frame-1.png', (240, 235, 225), size=(320, 180))
        pv_sub_sha = file_hash.sha256(pv_sub)
        pv_end_sha = file_hash.sha256(pv_end)

        plan_raw = {
            'schema_version': 2, 'name': 'final-test', 'canvas': {'width': 320, 'height': 180, 'fps': 24},
            'art_direction': {
                'motif': '工业印刷',
                'palette': {'primary': '#8B2E22', 'background': '#F2EDE1', 'text': '#2A2522'},
                'typography': '思源宋体+雅黑',
                'layout_margins': '底部安全区留白 10%，无框排印',
                'motion_logic': '7 帧克制叠化',
                'sample_times': [1.0],
            },
            'clips': [
                {'path': str(c1_real), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'volume': 1.0,
                 'editorial': {'shot_id': 'S1', 'scene_id': 'bbq', 'audio_bridge': '掌声入片尾',
                               'required_speech': ['大庆老味道'], 'voice_source': 'native_video_audio'}},
                {'path': str(end_real), 'start': 2.0, 'duration': 1.0, 'track': 'video', 'volume': 0.0,
                 'transition': {'name': 'Cross Dissolve', 'frames': 7},
                 'editorial': {'shot_id': 'S-end', 'scene_id': 'endcard'}},
            ],
            'audio': [{'path': str(bridge_real), 'start': 1.5, 'duration': 1.0, 'track': 'room_bridge', 'volume': 0.7}],
            'captions': [{'kind': 'graphic', 'text': '品牌标题', 'start': 0.4, 'duration': 1.2, 'font': 'Microsoft YaHei', 'size': 28}],
            'overlays': [],
        }
        plan_p = self.root / 'edit-plan.json'
        plan_p.write_text(json.dumps(plan_raw, ensure_ascii=False, indent=1), encoding='utf-8')
        norm_plan, real_probes, _ = core.validate_plan(plan_p)
        norm_plan_sha = edit_review.plan_content_sha256(norm_plan)
        (bdir / 'edit-plan.json').write_text(json.dumps(norm_plan, ensure_ascii=False, indent=1), encoding='utf-8')

        # Build authentic matching .fcproj verified by edit_review._verify_fcproj_in_build_dir
        ticks = edit_review._TICKS_PER_SEC
        fcproj_doc = {
            'format': 'filmcraft.project',
            'project': {
                'items': {
                    '6': {
                        'id': 6, 'name': 'Main', 'kind': {
                            'Sequence': {
                                'video_tracks': [{
                                    'id': 1, 'kind': 'Video', 'name': 'V1',
                                    'items': [
                                        {'id': 10, 'item': 7, 'name': c1_real.name, 'start': 0, 'duration': round(2.0 * ticks), 'source_in': 0},
                                        {'id': 11, 'item': 8, 'name': end_real.name, 'start': round(2.0 * ticks), 'duration': round(1.0 * ticks), 'source_in': 0},
                                    ],
                                }],
                                'audio_tracks': [
                                    {'id': 2, 'kind': 'Audio', 'name': 'A1', 'items': []},
                                    {
                                        'id': 3, 'kind': 'Audio', 'name': 'A2',
                                        'items': [
                                            {'id': 12, 'item': 9, 'name': bridge_real.name, 'start': round(1.5 * ticks), 'duration': round(1.0 * ticks), 'source_in': 0},
                                        ],
                                    },
                                ],
                            }
                        },
                    },
                    '7': {'id': 7, 'name': c1_real.name, 'kind': {'Media': {'media': {'File': {'path': str(c1_real.resolve())}}}}},
                    '8': {'id': 8, 'name': end_real.name, 'kind': {'Media': {'media': {'File': {'path': str(end_real.resolve())}}}}},
                    '9': {'id': 9, 'name': bridge_real.name, 'kind': {'Media': {'media': {'File': {'path': str(bridge_real.resolve())}}}}},
                },
            },
            'view': {'active_sequence': 6},
        }
        fcproj_p = bdir / 'final-test.fcproj'
        fcproj_p.write_text(json.dumps(fcproj_doc, ensure_ascii=False), encoding='utf-8')
        proj_sha = file_hash.sha256(fcproj_p)
        brep_p = bdir / 'build-report.json'
        brep_doc = {
            'status': 'passed',
            'draft': False,
            'plan_sha256': norm_plan_sha,
            'project_sha256': proj_sha,
            'export': {'path': str(exp), 'sha256': exp_sha, 'scale': 1.0, 'draft': False, 'strict_decode': 'passed'},
            'previews': [
                {'time': 1.0, 'path': str(pv_sub), 'sha256': pv_sub_sha},
                {'time': 2.5, 'path': str(pv_end), 'sha256': pv_end_sha},
            ],
            'overlays': [],
        }
        brep_p.write_text(json.dumps(brep_doc, ensure_ascii=False), encoding='utf-8')

        er_live = edit_review.build_edit_review(
            plan=norm_plan, probes=real_probes, plan_path=plan_p, build_dir=bdir,
            export_probe={'sha256': exp_sha, 'has_audio': True}, strict_decode={'export': 'passed'},
        )
        self.assertEqual(er_live['build_verification']['fcproj_match'], 'matched')

        cr = creative_review.build_creative_review(
            norm_plan, real_probes, plan_path=plan_p, build_dir=bdir,
            export_probe={'sha256': exp_sha, 'has_audio': True},
            strict_decode={'export': 'passed'},
        )
        self.assertTrue(cr['visual_typography_design']['samples_ready'])
        self.assertEqual(cr['hard_blockers'], [])
        # Verify art_direction.sample_times[0]=1.0 was added to required_samples and matched!
        req_cats = [s['category'] for s in cr['visual_typography_design']['required_samples']]
        self.assertIn('art_direction_sample_0', req_cats)

        audit_dir = self.root / 'audit_dir'
        audit_dir.mkdir(exist_ok=True)
        audit_doc = {
            'operation': 'audit',
            'status': 'passed',
            'delivery_ready': False,
            'plan': str(plan_p),
            'plan_file_sha256': file_hash.sha256(plan_p),
            'build_dir': str(bdir),
            'build_report_sha256': file_hash.sha256(brep_p),
            'source_overlaps_count': 0,
            'strict_decode': {'export': 'passed'},
            'export_probe': {'sha256': exp_sha, 'has_audio': True, 'width': 320, 'height': 180},
            'review_gate': {'pass_gate': True, 'warnings': []},
            'audio_qc': {'pass_qc': True},
            'visual_qc': {'pass_qc': True},
            'caption_qc': {'pass_qc': True, 'frame_collisions': [], 'ignored_font_path_indices': [], 'stroke_swallow_risks': []},
            'editorial_qc': {'typography_qc': {'pass_typography_qc': True}, 'interleave_qc': {'pass_interleave_qc': True}},
            'attention_reasons': [],
            'edit_review': er_live,
            'creative_review': cr,
        }
        audit_p = audit_dir / 'audit-report.json'
        audit_raw = json.dumps(audit_doc, ensure_ascii=False, indent=1)
        audit_p.write_text(audit_raw, encoding='utf-8')

        good_review = {
            'export_sha256': exp_sha,
            'reviewer_actor': 'user',
            'continuous_audiovisual_review': {
                'verdict': 'approved', 'watched_full_duration': True, 'listened_full_audio': True,
                'notes': '已完整从头到尾播放检查音画同步、过渡节奏与字幕清晰度。',
            },
            'user_final_acceptance': {
                'accepted': True, 'statement': '已亲自看完听完确认符合商业交付标准，同意作为正式终版。',
            },
            'role_reviews': {
                'director': {'verdict': 'approved', 'notes': '叙事起承转合完整，情绪收口自然。'},
                'cinematographer': {'verdict': 'approved', 'notes': '光影色温连贯，构图稳定无穿帮。'},
                'editor': {'verdict': 'approved', 'notes': '切点与 7 帧溶解节奏舒服，声桥顺滑。'},
                'art_director': {'verdict': 'approved', 'notes': '字幕雅黑清晰、片尾纸感印刷版式克制统一。'},
                'sound_director': {'verdict': 'approved', 'notes': '人声清晰、声桥过渡自然无爆音。'},
                'audience': {'verdict': 'approved', 'notes': '信息一目了然，看完能记住品牌与电话。'},
            },
            'speech_reviews': [
                {'shot': 'S1', 'window': [0.0, 2.0], 'heard_phrases': ['大庆老味道'],
                 'verdict': 'approved', 'notes': '已实听确认该时段清楚播报大庆老味道无机械感。'},
            ],
            'visual_sample_reviews': [
                {'category': 'subtitle_sample', 'time_s': 1.0, 'sha256': pv_sub_sha, 'verdict': 'approved', 'notes': '字幕位置与字号清晰不挡脸。'},
                {'category': 'endcard_sample', 'time_s': 2.5, 'sha256': pv_end_sha, 'verdict': 'approved', 'notes': '片尾配色克制、文字层次清楚。'},
                {'category': 'art_direction_sample_0', 'time_s': 1.0, 'sha256': pv_sub_sha, 'verdict': 'approved', 'notes': '指定抽查时码版式符合视觉规范。'},
            ],
        }

        # Positive finalize -> writes brand-new receipt, leaves audit-report.json untouched
        out_ok = self.root / 'final-receipt.json'
        receipt = creative_review.finalize_delivery(audit_p, exp, good_review, out_ok)
        self.assertTrue(receipt['delivery_ready'])
        self.assertEqual(receipt['release_stage'], 'final_accepted')
        self.assertTrue(receipt['live_reverification']['fcproj_matched'])
        self.assertTrue(out_ok.is_file())
        self.assertEqual(audit_p.read_text(encoding='utf-8'), audit_raw)
        with self.assertRaises(FileExistsError):
            creative_review.finalize_delivery(audit_p, exp, good_review, out_ok)

        # Negative cases: every shortcut MUST raise ValueError AND write NO output file
        neg_cases = []
        r_agent = json.loads(json.dumps(good_review)); r_agent['reviewer_actor'] = 'agent'
        neg_cases.append(('agent_actor', audit_doc, r_agent))
        r_stale = json.loads(json.dumps(good_review)); r_stale['export_sha256'] = 'f' * 64
        neg_cases.append(('wrong_sha', audit_doc, r_stale))
        r_placeholder = json.loads(json.dumps(good_review)); r_placeholder['role_reviews']['editor']['notes'] = 'ok'
        neg_cases.append(('placeholder_note', audit_doc, r_placeholder))
        r_skip_art = json.loads(json.dumps(good_review)); r_skip_art['role_reviews']['art_director'] = {'verdict': 'not_applicable', 'notes': '想跳过美术'}
        neg_cases.append(('skip_applicable_role', audit_doc, r_skip_art))
        r_no_speech = json.loads(json.dumps(good_review)); r_no_speech['speech_reviews'] = []
        neg_cases.append(('missing_speech_review', audit_doc, r_no_speech))
        r_wrong_pv_sha = json.loads(json.dumps(good_review)); r_wrong_pv_sha['visual_sample_reviews'][0]['sha256'] = '0' * 64
        neg_cases.append(('wrong_sample_sha', audit_doc, r_wrong_pv_sha))
        a_draft = json.loads(json.dumps(audit_doc)); a_draft['edit_review']['build_verification']['is_draft'] = True
        neg_cases.append(('draft_build', a_draft, good_review))
        a_rg = json.loads(json.dumps(audit_doc)); a_rg['review_gate']['pass_gate'] = False
        neg_cases.append(('review_gate_fail', a_rg, good_review))
        a_no_rg = json.loads(json.dumps(audit_doc)); a_no_rg.pop('review_gate', None)
        neg_cases.append(('missing_review_gate', a_no_rg, good_review))
        a_bad_time = json.loads(json.dumps(audit_doc))
        a_bad_time['creative_review']['visual_typography_design']['verified_samples'][0]['preview']['time'] = 1.95
        neg_cases.append(('out_of_window_sample_time', a_bad_time, good_review))
        a_deg = json.loads(json.dumps(audit_doc)); a_deg['creative_review']['status'] = 'degraded'
        neg_cases.append(('degraded_cr', a_deg, good_review))
        a_noad = json.loads(json.dumps(audit_doc)); a_noad['creative_review']['visual_typography_design']['missing_design_fields'] = ['layout_margins']
        neg_cases.append(('missing_art_direction', a_noad, good_review))
        a_hard = json.loads(json.dumps(audit_doc)); a_hard['caption_qc']['pass_qc'] = False; a_hard['creative_review']['hard_blockers'] = ['17 条图形字幕仅设 font_path 未设 font=']
        neg_cases.append(('hard_blocker', a_hard, good_review))
        a_att = json.loads(json.dumps(audit_doc)); a_att['attention_reasons'] = ['Some concrete timing drift warning at 2.0s']
        r_1char = json.loads(json.dumps(good_review)); r_1char['resolved_attentions'] = [{'attention': 'a', 'verdict': 'approved', 'resolution': '单字符企图通配所有提醒项'}]
        neg_cases.append(('one_char_attention_bypass', a_att, r_1char))
        # Unresolved major cut without comparison clip, AND with same-as-export clip
        a_cut = json.loads(json.dumps(audit_doc))
        a_cut['creative_review']['editorial_design']['cut_table'][0]['status'] = 'needs_comparison_or_bridge'
        neg_cases.append(('missing_cut_comparison', a_cut, good_review))
        r_no_alt = json.loads(json.dumps(good_review))
        r_no_alt['major_cut_comparisons'] = [{
            'time_s': 2.0, 'compared_options': ['hard_cut', 'dissolve'], 'chosen': 'dissolve',
            'evidence': '仅写了两句主观对比理由但没有真实对照片段。', 'verdict': 'approved',
        }]
        neg_cases.append(('cut_comparison_without_clip', a_cut, r_no_alt))
        # Unfulfilled sound bridge with zero audio cannot be waved away by comparison
        a_zero_ab = json.loads(json.dumps(audit_doc))
        a_zero_ab['creative_review']['editorial_design']['cut_table'][0]['status'] = 'missing_audio_bridge'
        a_zero_ab['creative_review']['editorial_design']['cut_table'][0]['actual_audio_bridge']['premixed_unverifiable'] = False
        r_with_alt = json.loads(json.dumps(good_review))
        r_with_alt['major_cut_comparisons'] = [{
            'time_s': 2.0, 'compared_options': ['hard_cut', 'dissolve+bridge'], 'chosen': 'dissolve+bridge',
            'evidence': '对比播放硬切版与当前叠化加声桥版，当前版本衔接更顺滑。',
            'alternative_path': 'alt_hardcut.mp4', 'alternative_sha256': alt_sha, 'verdict': 'approved',
        }]
        neg_cases.append(('zero_audio_bridge_cannot_compare_away', a_zero_ab, r_with_alt))

        for label, adoc, rdoc in neg_cases:
            with self.subTest(case=label):
                ap = audit_dir / f'audit_{label}.json'
                op = self.root / f'receipt_{label}.json'
                ap.write_text(json.dumps(adoc, ensure_ascii=False), encoding='utf-8')
                with self.assertRaises(ValueError):
                    creative_review.finalize_delivery(ap, exp, rdoc, op)
                self.assertFalse(op.exists())

        # Providing valid real alternative clip inside audit_dir/comparisons resolves needs_comparison_or_bridge!
        ap_cut = audit_dir / 'audit_missing_cut_comparison.json'
        op_cut_ok = self.root / 'receipt_cut_ok.json'
        rec_cut = creative_review.finalize_delivery(ap_cut, exp, r_with_alt, op_cut_ok)
        self.assertTrue(rec_cut['delivery_ready'])

        # Revision attention mentioning 'hard cut' MUST NOT be auto-bypassed even when major_cut_comparisons passed!
        a_rev_hc = json.loads(json.dumps(a_cut))
        a_rev_hc['attention_reasons'] = ['历史/返工必查项待复核：复查开场 hard cut 衔接是否自然']
        ap_rev_hc = audit_dir / 'audit_rev_hardcut.json'
        op_rev_hc = self.root / 'receipt_rev_hardcut.json'
        ap_rev_hc.write_text(json.dumps(a_rev_hc, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'resolved_attentions'):
            creative_review.finalize_delivery(ap_rev_hc, exp, r_with_alt, op_rev_hc)
        self.assertFalse(op_rev_hc.exists())

        # Live plan with revision_checks missing from audit attention_reasons MUST be rejected!
        plan_rc_orig = plan_p.read_text(encoding='utf-8')
        try:
            plan_rc_doc = json.loads(plan_rc_orig)
            plan_rc_doc['revision_checks'] = ['复查开场 hard cut 衔接与配音情绪']
            plan_p.write_text(json.dumps(plan_rc_doc, ensure_ascii=False), encoding='utf-8')
            norm_rc, _, _ = core.validate_plan(plan_p)
            a_missing_rc = json.loads(json.dumps(audit_doc))
            a_missing_rc['plan_file_sha256'] = file_hash.sha256(plan_p)
            a_missing_rc['edit_review']['plan_sha256'] = edit_review.plan_content_sha256(norm_rc)
            a_missing_rc['attention_reasons'] = []
            ap_missing_rc = audit_dir / 'audit_missing_rc.json'
            op_missing_rc = self.root / 'receipt_missing_rc.json'
            ap_missing_rc.write_text(json.dumps(a_missing_rc, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'revision_checks'):
                creative_review.finalize_delivery(ap_missing_rc, exp, good_review, op_missing_rc)
            self.assertFalse(op_missing_rc.exists())
        finally:
            plan_p.write_text(plan_rc_orig, encoding='utf-8')

        # Live tamper tests: tampering PNG sample or plan file on disk after audit MUST reject!
        orig_plan_text = plan_p.read_text(encoding='utf-8')
        try:
            plan_p.write_text(orig_plan_text + '\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'plan_file_sha256'):
                creative_review.finalize_delivery(audit_p, exp, good_review, self.root / 'rec_tamper_plan.json')
        finally:
            plan_p.write_text(orig_plan_text, encoding='utf-8')

        orig_png = pv_sub.read_bytes()
        try:
            pv_sub.write_bytes(b'not-a-real-png')
            with self.assertRaisesRegex(ValueError, '图文样张'):
                creative_review.finalize_delivery(audit_p, exp, good_review, self.root / 'rec_tamper_png.json')
        finally:
            pv_sub.write_bytes(orig_png)

        # Emptying build-report.json previews manifest (even with matching sha updated) MUST reject!
        orig_brep = brep_p.read_text(encoding='utf-8')
        try:
            brep_empty_pv = json.loads(orig_brep)
            brep_empty_pv['previews'] = []
            brep_p.write_text(json.dumps(brep_empty_pv, ensure_ascii=False), encoding='utf-8')
            a_empty_pv = json.loads(json.dumps(audit_doc))
            a_empty_pv['build_report_sha256'] = file_hash.sha256(brep_p)
            a_empty_pv['edit_review']['build_verification']['build_report_sha256'] = a_empty_pv['build_report_sha256']
            ap_epv = audit_dir / 'audit_empty_previews.json'
            ap_epv.write_text(json.dumps(a_empty_pv, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '清单'):
                creative_review.finalize_delivery(ap_epv, exp, good_review, self.root / 'rec_empty_pv.json')
        finally:
            brep_p.write_text(orig_brep, encoding='utf-8')

        # Tampering .fcproj on disk MUST reject!
        orig_fc = fcproj_p.read_text(encoding='utf-8')
        try:
            fcproj_p.write_text(orig_fc + ' ', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'fcproj'):
                creative_review.finalize_delivery(audit_p, exp, good_review, self.root / 'rec_tamper_fc.json')
        finally:
            fcproj_p.write_text(orig_fc, encoding='utf-8')

        # Swapping build-report.json without re-running audit MUST reject!
        try:
            brep_p.write_text(orig_brep + ' ', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'build-report.json'):
                creative_review.finalize_delivery(audit_p, exp, good_review, self.root / 'rec_swap_brep.json')
        finally:
            brep_p.write_text(orig_brep, encoding='utf-8')

        # CLI round-trip for editorial-ops finalize
        rev_json = self.root / 'review_cli.json'
        rev_json.write_text(json.dumps(good_review, ensure_ascii=False), encoding='utf-8')
        cli_out = self.root / 'cli_receipt.json'
        rc = editorial_ops.main(['finalize', '--audit', str(audit_p), '--export', str(exp), '--review', str(rev_json), '--out', str(cli_out)])
        self.assertEqual(rc, 0)
        self.assertTrue(cli_out.is_file())

        # open_engine._safe_creative_review returns degraded/blocked dict on error instead of None
        import open_engine
        with patch.object(creative_review, 'build_creative_review', side_effect=RuntimeError('boom')):
            deg = open_engine._safe_creative_review(norm_plan, real_probes, plan_p)
        self.assertIsInstance(deg, dict)
        self.assertEqual(deg['status'], 'degraded')
        self.assertEqual(deg['release_stage'], 'blocked')
        self.assertFalse(deg['delivery_ready'])

    def test_paper_edit_import_export_preserves_editorial_transition_art_direction_and_produce_review_stage(self):
        eng_dir = self.root / 'eng'
        canvas.create_project('转场透传测试', project_id='tx', engine_dir=eng_dir)
        board = {
            'episode': '01',
            'art_direction': {
                'motif': '胶片工业印刷',
                'palette': {'primary': '#8B2E22', 'background': '#F2EDE1'},
                'typography': '思源宋体+微软雅黑',
            },
            'shots': [
                {
                    'id': 'S1', 'order': 1, 'duration': 2.0, 'scene_id': 'bbq',
                    'audio_bridge': '掌声渐退入车间蒸汽声', 'required_speech': ['大庆的第一口油井'],
                    'voice_source': 'native_video_audio',
                },
                {
                    'id': 'S2', 'order': 2, 'duration': 2.0, 'scene_id': 'factory',
                    'entry_bridge': '蒸汽柔焦叠化进入',
                    'transition': {'name': 'blur_dissolve', 'frames': 12, 'edge': 'in', 'align': 'start'},
                    'required_speech': ['用色谱仪把关'], 'voice_source': 'live_recording',
                },
            ],
        }
        pe = prompt_craft.scaffold_paper_edit(board['shots'], genre='food_beverage', board_meta=board)
        self.assertEqual(pe['art_direction']['motif'], '胶片工业印刷')
        self.assertEqual(pe['timeline_beats'][1]['transition']['name'], 'blur_dissolve')
        self.assertEqual(pe['timeline_beats'][0]['scene_id'], 'bbq')
        pe_path = self.root / 'paper.json'
        pe_path.write_text(json.dumps(pe, ensure_ascii=False), encoding='utf-8')
        canvas.import_storyboard('tx', pe_path, episode='01', engine_dir=eng_dir)
        canvas.upsert_node('tx', 'S1', kind='video', file_path=str(self.c1), approved=True, engine_dir=eng_dir)
        canvas.upsert_node('tx', 'S2', kind='video', file_path=str(self.c2), approved=True, engine_dir=eng_dir)

        plan_out = self.root / 'exported_plan.json'
        with patch.object(core, 'probe', side_effect=lambda p: self._base_probes()[str(Path(p).resolve())]):
            canvas.export_edit_plan('tx', plan_out, episode='01', engine_dir=eng_dir)
        exported = json.loads(plan_out.read_text(encoding='utf-8'))
        self.assertEqual(exported['art_direction']['motif'], '胶片工业印刷')
        self.assertEqual(exported['clips'][0]['editorial']['scene_id'], 'bbq')
        self.assertEqual(exported['clips'][0]['editorial']['audio_bridge'], '掌声渐退入车间蒸汽声')
        self.assertEqual(exported['clips'][0]['editorial']['required_speech'], ['大庆的第一口油井'])
        self.assertEqual(exported['clips'][1]['transition']['name'], 'blur_dissolve')

        # produce() with incremental=True must fall back cleanly on transitions & emit review.mp4 (delivery_ready=False)
        out_dir = self.root / 'prod_out'
        fake_sha = 'b' * 64

        def _fake_build(plan_path, bdir, *, export_path=None, preview_times=None, draft=False):
            Path(bdir).mkdir(parents=True, exist_ok=True)
            self.assertIsNotNone(export_path)
            self.assertEqual(Path(export_path).name, 'review.mp4')
            Path(export_path).write_bytes(b'review-mp4')
            real_sha = file_hash.sha256(export_path)
            return {
                'status': 'passed', 'project': str(Path(bdir) / 'demo.fcproj'),
                'export': {'path': str(export_path), 'sha256': real_sha, 'strict_decode': 'passed', 'scale': 1.0, 'draft': False},
            }

        def _fake_run(cmd, timeout=3600):
            qc_idx = cmd.index('--out') + 1
            exp_idx = cmd.index('--export') + 1
            qdir = Path(cmd[qc_idx])
            qdir.mkdir(parents=True, exist_ok=True)
            real_sha = file_hash.sha256(cmd[exp_idx])
            (qdir / 'audit-report.json').write_text(json.dumps({
                'status': 'passed', 'attention_reasons': [],
                'export_probe': {'sha256': real_sha},
                'creative_review': {'hard_blockers': [], 'release_stage': 'review_only'},
                'triage': {},
            }), encoding='utf-8')

        import open_engine
        with patch.object(core, 'probe', side_effect=lambda p: self._base_probes()[str(Path(p).resolve())]), \
             patch.object(open_engine, 'build', side_effect=_fake_build), \
             patch.object(core, 'run', side_effect=_fake_run):
            rep = canvas.produce('tx', out_dir, episode='01', incremental=True, engine_dir=eng_dir)
        self.assertFalse(rep['delivery_ready'])
        self.assertEqual(rep['release_stage'], 'review_only')
        self.assertFalse(rep['incremental'])
        self.assertIn('增量分段仅支持硬切', rep['incremental_fallback_reason'])
        self.assertEqual(Path(rep['export']['path']).name, 'review.mp4')
        self.assertEqual(rep['human_audiovisual_review'], 'unverified')


if __name__ == '__main__':
    unittest.main()
