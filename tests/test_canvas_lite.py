import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine.runtime.scripts import canvas_store, media_providers


class CanvasLiteTests(unittest.TestCase):
    def test_multi_project_isolation_upsert_update_and_delete(self):
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-lite-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            ext_dir = root / 'external-proj'
            ext_dir.mkdir(parents=True)
            sentinel = ext_dir / 'keep.txt'
            sentinel.write_text('keep me', encoding='utf-8')

            p1 = canvas_store.create_project('赛博短片', engine_dir=eng)
            p2 = canvas_store.create_project('口播广告', project_id='ad-demo', project_dir=ext_dir, engine_dir=eng)
            pid1 = p1['project']['id']
            pid2 = p2['project']['id']
            self.assertNotEqual(pid1, pid2)
            self.assertTrue(pid1.startswith('proj-'))

            img1 = Path(p1['project']['dir']) / 'assets' / 'hero.png'
            img1.write_bytes(b'\x89PNG\r\n\x1a\n')
            img2 = Path(p1['project']['dir']) / 'assets' / 'hero_v2.png'
            img2.write_bytes(b'\x89PNG\r\n\x1a\nv2')
            vid1 = Path(p1['project']['dir']) / 'assets' / 'shot1.mp4'
            vid1.write_bytes(b'\x00\x00\x00\x18ftypmp42')

            canvas_store.upsert_node(pid1, 'hero', kind='asset', title='主角定妆', source='MJ 网页', file_path=str(img1), engine_dir=eng)
            canvas_store.upsert_node(pid1, 'hero', kind='asset', title='主角定妆', source='Flow', file_path=str(img2), engine_dir=eng)
            canvas_store.upsert_node(pid1, 'pr1', kind='prompt', title='镜头1提示词', prompt='雨夜霓虹缓推', model='wan4', connect_from=['hero'], edge_label='参考', engine_dir=eng)
            canvas_store.upsert_node(pid1, 'shot1', kind='video', title='镜头 01', source='Wuwu', file_path=str(vid1), duration=5.0, resolution='720p', cfr=True, connect_from=['hero', 'pr1'], engine_dir=eng)

            c1 = canvas_store.load_canvas(pid1, engine_dir=eng)['canvas']
            c2 = canvas_store.load_canvas(pid2, engine_dir=eng)['canvas']
            self.assertEqual(len(c1['nodes']), 3)
            self.assertEqual(len(c1['edges']), 3)
            self.assertEqual(len(c2['nodes']), 0)

            hero = next(n for n in c1['nodes'] if n['id'] == 'hero')
            self.assertEqual(len(hero['takes']), 2)
            self.assertEqual(hero['active_take'], 1)
            self.assertTrue(all(t['exists'] for t in hero['takes']))

            # Layered columns don't overlap
            pr1 = next(n for n in c1['nodes'] if n['id'] == 'pr1')
            shot1 = next(n for n in c1['nodes'] if n['id'] == 'shot1')
            self.assertLess(hero['position']['x'], pr1['position']['x'])
            self.assertLess(pr1['position']['x'], shot1['position']['x'])

            # Approve, switch take, move node
            upd = canvas_store.update_node(pid1, 'shot1', approved=True, x=1120, y=95, engine_dir=eng)['node']
            self.assertTrue(upd['approved'])
            self.assertEqual(upd['position'], {'x': 1120.0, 'y': 95.0})
            upd_hero = canvas_store.update_node(pid1, 'hero', active_take=0, engine_dir=eng)['node']
            self.assertEqual(upd_hero['active_take'], 0)

            # Export edit-plan.json
            plan_out = root / 'plan.json'
            exp = canvas_store.export_edit_plan(pid1, plan_out, engine_dir=eng)
            self.assertEqual(exp['clip_count'], 1)
            plan = json.loads(plan_out.read_text(encoding='utf-8'))
            self.assertEqual(len(plan['sources']), 1)
            self.assertEqual(plan['timeline'][0]['out'], 5.0)

            # Listing summaries
            listed = canvas_store.list_projects(engine_dir=eng)
            self.assertEqual(len(listed['projects']), 2)
            s1 = next(p for p in listed['projects'] if p['id'] == pid1)
            self.assertEqual(s1['approved_count'], 1)
            self.assertEqual(s1['video_count'], 1)
            self.assertEqual(s1['total_duration'], 5.0)

            # Deleting external project never removes external directory even with purge_files=True
            del_res = canvas_store.delete_project(pid2, purge_files=True, engine_dir=eng)
            self.assertFalse(del_res['removed_files'])
            self.assertTrue(sentinel.is_file())

    def test_authorized_media_guard_blocks_traversal_and_bad_ext(self):
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-sec-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            p = canvas_store.create_project('安全测试', project_id='sec-test', engine_dir=eng)
            pdir = Path(p['project']['dir'])
            ok_img = pdir / 'assets' / 'ok.png'
            ok_img.write_bytes(b'png')
            bad_txt = pdir / 'assets' / 'secret.txt'
            bad_txt.write_text('no', encoding='utf-8')
            outside_img = root / 'outside.png'
            outside_img.write_bytes(b'png')

            self.assertEqual(canvas_store.resolve_authorized_media_path('sec-test', ok_img, engine_dir=eng), ok_img.resolve())
            with self.assertRaises(PermissionError):
                canvas_store.resolve_authorized_media_path('sec-test', bad_txt, engine_dir=eng)
            with self.assertRaises(PermissionError):
                canvas_store.resolve_authorized_media_path('sec-test', outside_img, engine_dir=eng)

            # Once explicitly recorded on canvas, external image path is authorized
            canvas_store.upsert_node('sec-test', 'ext', kind='asset', file_path=str(outside_img), engine_dir=eng)
            self.assertEqual(canvas_store.resolve_authorized_media_path('sec-test', outside_img, engine_dir=eng), outside_img.resolve())

    def test_generate_to_canvas_dry_run_and_mocked_execution(self):
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-gen-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            fake_prov = {
                'id': 'wuwu',
                'name': 'Wuwu 测试',
                'kind': 'wuwu',
                'base_url': 'https://wuwu055.top',
                'protocol': 'wuwu-videos',
                'download_auth': 'always',
                'api_key': 'wwu_secret',
            }
            fake_model = {'id': 'wan4-prime', 'modality': 'video'}
            fake_offering = {
                'offering_key': 'default',
                'invocation_id': 'wan4-prime',
                'protocol': 'wuwu-videos',
                'capabilities': ['text-to-video'],
                'durations': {'min': 4, 'max': 15},
                'resolutions': ['720p'],
                'aspects': ['16:9'],
                'pricing': {'mode': 'fixed_request', 'unit_credits': 60, 'summary': '60 积分/次'},
            }

            def _fake_exec(prov, off, *, out_dir, **kwargs):
                out_file = Path(out_dir) / 'shot_gen.mp4'
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(b'\x00\x00\x00\x18ftypmp42')
                return {
                    'primary_path': str(out_file),
                    'remote_url': 'https://wuwu055.top/v1/videos/1/content',
                    'cost_estimate': {'summary': '60 积分/次'},
                }

            with patch.object(canvas_store.media_providers, 'resolve_model_offering', return_value=(fake_prov, fake_model, fake_offering)):
                dry = canvas_store.generate_to_canvas(
                    'gen-demo',
                    'shot1',
                    provider_id='wuwu',
                    model_id='wan4-prime',
                    prompt='海边日出',
                    duration=5,
                    aspect_ratio='16:9',
                    dry_run=True,
                    engine_dir=eng,
                )
                self.assertTrue(dry['dry_run'])
                self.assertEqual(canvas_store.list_projects(engine_dir=eng)['projects'], [])

                with patch.object(canvas_store.media_providers, 'execute_generation', side_effect=_fake_exec):
                    res = canvas_store.generate_to_canvas(
                        'gen-demo',
                        'shot1',
                        provider_id='wuwu',
                        model_id='wan4-prime',
                        title='海边日出镜头',
                        prompt='海边日出',
                        duration=5,
                        resolution='720p',
                        aspect_ratio='16:9',
                        connect_from=['hero'],
                        engine_dir=eng,
                    )
                self.assertEqual(res['node']['status'], 'ready')
                self.assertEqual(len(res['node']['takes']), 1)
                self.assertTrue(Path(res['node']['takes'][0]['local_path']).is_file())
                self.assertEqual(res['node']['takes'][0]['cost'], '60 积分/次')

    def test_provider_update_cli_reads_stdin_and_masks_keys(self):
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-prov-') as tmp:
            eng = Path(tmp) / 'engine'
            add_payload = {
                'providers': [{
                    'id': 'demoapi',
                    'name': 'Demo API',
                    'kind': 'custom',
                    'base_url': 'https://api.example.com',
                    'protocol': 'openai-tasks',
                    'api_key': 'sk_test_1234567890abcd',
                }]
            }
            proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine.runtime.scripts.canvas_store', 'provider-update', '--engine-dir', str(eng)],
                input=json.dumps(add_payload),
                text=True,
                encoding='utf-8',
                capture_output=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(len(out['providers']), 1)
            self.assertNotIn('sk_test_1234567890abcd', proc.stdout)
            self.assertTrue(out['providers'][0]['has_api_key'])

            rm_proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine.runtime.scripts.canvas_store', 'provider-update', '--engine-dir', str(eng)],
                input=json.dumps({'remove_ids': ['demoapi']}),
                text=True,
                encoding='utf-8',
                capture_output=True,
                check=False,
            )
            self.assertEqual(rm_proc.returncode, 0, rm_proc.stderr)
            self.assertEqual(json.loads(rm_proc.stdout)['providers'], [])


if __name__ == '__main__':
    unittest.main()
