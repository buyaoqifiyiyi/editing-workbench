import concurrent.futures
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request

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
            with patch('runtime_core.probe', return_value={'kind': 'video', 'duration': 5, 'has_audio': False}):
                exp = canvas_store.export_edit_plan(pid1, plan_out, engine_dir=eng)
            self.assertEqual(exp['clip_count'], 1)
            plan = json.loads(plan_out.read_text(encoding='utf-8'))
            self.assertEqual(len(plan['clips']), 1)
            self.assertEqual(plan['clips'][0]['duration'], 5.0)
            self.assertEqual(plan['canvas']['fps'], 24)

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
                self.assertEqual(res['prompt_guard']['status'], 'passed')

                # Genre attaches style_profile + emits action_card + exports into starter plan
                tp = canvas_store.create_project('空之境界测试', project_id='ta-proj', genre='theatrical_anime', engine_dir=eng)
                self.assertEqual(tp['project']['style_profile'], 'theatrical_anime')
                self.assertEqual(tp['action_card']['style_profile'], 'theatrical_anime')
                plan_out = Path(tmp) / 'ta_plan.json'
                canvas_store.upsert_node('ta-proj', 'shot', kind='video', approved=True,
                                         file_path=res['node']['takes'][0]['local_path'], engine_dir=eng)
                with patch('runtime_core.probe', return_value={'kind': 'video', 'duration': 5, 'has_audio': False}):
                    canvas_store.export_edit_plan('ta-proj', plan_out, engine_dir=eng)
                exported = json.loads(plan_out.read_text(encoding='utf-8'))
                self.assertEqual(exported['style_profile'], 'theatrical_anime')
                self.assertEqual(exported['canvas']['fps'], 24)

                # Deterministic hard blocker (BGM conflict) blocks paid generation by default unless force=True
                bad_prompt = '全程纯现场环境音，禁止背景音乐；突然鼓点骤停冲锋。'
                with self.assertRaises(ValueError) as ctx:
                    canvas_store.generate_to_canvas(
                        'ta-proj', 'bad-shot', provider_id='wuwu', model_id='wan4-prime',
                        prompt=bad_prompt, duration=5, engine_dir=eng,
                    )
                self.assertIn('Blocked generation', str(ctx.exception))
                with patch.object(canvas_store.media_providers, 'execute_generation', side_effect=_fake_exec):
                    forced = canvas_store.generate_to_canvas(
                        'ta-proj', 'bad-shot', provider_id='wuwu', model_id='wan4-prime',
                        prompt=bad_prompt, duration=5, force=True, engine_dir=eng,
                    )
                self.assertTrue(forced['prompt_guard']['forced'])
                self.assertTrue(forced['prompt_guard']['blockers'])

    def test_generate_to_canvas_auto_stages_local_ref_media(self):
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-stage-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            local_png = root / 'hero.png'
            local_png.write_bytes(b'\x89PNG\r\n\x1a\n')
            remote_png = 'https://cdn.example/already-public.png'
            fake_prov = {
                'id': 'wuwu',
                'name': 'Wuwu 测试',
                'kind': 'wuwu',
                'base_url': 'https://wuwu055.top',
                'protocol': 'wuwu-videos',
                'download_auth': 'always',
                'api_key': 'wwu_secret',
            }
            fake_model = {'id': 'seedance-2.6', 'modality': 'video'}
            fake_offering = {
                'offering_key': 'default',
                'invocation_id': 'seedance-2.6',
                'protocol': 'wuwu-videos',
                'capabilities': ['reference-to-video'],
                'max_ref_images': 4,
                'durations': {'min': 4, 'max': 15},
                'resolutions': ['720p'],
                'aspects': ['16:9'],
                'pricing': {'mode': 'fixed_request', 'unit_credits': 30, 'summary': '30 积分/次'},
            }
            captured = {}

            def _fake_exec(prov, off, *, out_dir, **kwargs):
                captured.update(kwargs['stage']())
                out_file = Path(out_dir) / 'shot_staged.mp4'
                out_file.parent.mkdir(parents=True, exist_ok=True)
                out_file.write_bytes(b'\x00\x00\x00\x18ftypmp42')
                return {
                    'primary_path': str(out_file),
                    'remote_url': 'https://wuwu055.top/v1/videos/2/content',
                    'cost_estimate': {'summary': '30 积分/次'},
                }

            with patch.object(canvas_store.media_providers, 'resolve_model_offering', return_value=(fake_prov, fake_model, fake_offering)), \
                    patch.object(canvas_store.media_providers, 'stage_reference_media', return_value={'url': 'https://cdn.example/staged.png', 'source': 'cached_upload'}) as stage_mock, \
                    patch.object(canvas_store.media_providers, 'execute_generation', side_effect=_fake_exec):
                dry = canvas_store.generate_to_canvas(
                    'stage-demo', 'shot1',
                    provider_id='wuwu', model_id='seedance-2.6',
                    prompt='雨夜茶肆对峙', duration=12, aspect_ratio='16:9',
                    ref_images=[str(local_png), remote_png],
                    first_frame=str(local_png),
                    dry_run=True, engine_dir=eng,
                )
                self.assertTrue(dry['dry_run'])
                stage_mock.assert_not_called()

                res = canvas_store.generate_to_canvas(
                    'stage-demo', 'shot1',
                    provider_id='wuwu', model_id='seedance-2.6',
                    title='雨夜开篇', prompt='雨夜茶肆对峙',
                    duration=12, resolution='720p', aspect_ratio='16:9',
                    ref_images=[str(local_png), remote_png],
                    first_frame=str(local_png),
                    engine_dir=eng,
                )
                self.assertEqual(res['node']['status'], 'ready')
                self.assertEqual(stage_mock.call_count, 2)
                self.assertEqual(captured['ref_images'], ['https://cdn.example/staged.png', remote_png])
                self.assertEqual(captured['first_frame'], 'https://cdn.example/staged.png')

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

    def test_cli_generate_auto_cfr_defaults_true_and_opt_out(self):
        captured = {}

        def _fake_gen(*args, **kwargs):
            captured['auto_cfr'] = kwargs.get('auto_cfr')
            captured['fps'] = kwargs.get('fps')
            return {'dry_run': True}

        with patch.object(canvas_store, 'generate_to_canvas', side_effect=_fake_gen):
            canvas_store.main([
                'generate', '--project', 'p', '--id', 's1',
                '--provider', 'wuwu', '--model', 'm', '--prompt', 'test', '--dry-run',
            ])
            self.assertTrue(captured['auto_cfr'])
            self.assertIsNone(captured['fps'])  # resolved from the project inside generate_to_canvas
            canvas_store.main([
                'generate', '--project', 'p', '--id', 's1',
                '--provider', 'wuwu', '--model', 'm', '--prompt', 'test', '--dry-run', '--no-auto-cfr',
            ])
            self.assertFalse(captured['auto_cfr'])

    def test_generate_guard_forwarding_default_24fps_and_extract_helpers(self):
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-ext-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            proj = canvas_store.create_project('提取测试', project_id='ext-demo', engine_dir=eng)
            pdir = Path(proj['project']['dir'])

            # 1. No unapproved fallback
            plan_out = root / 'starter_plan.json'
            with self.assertRaisesRegex(ValueError, 'No approved'):
                canvas_store.export_edit_plan('ext-demo', plan_out, engine_dir=eng)
            self.assertFalse(plan_out.exists())

            # 2. generate_to_canvas forwards duration & refs to lint_generation_blockers
            fake_prov = {
                'id': 'wuwu', 'name': 'Wuwu', 'kind': 'wuwu', 'base_url': 'https://wuwu055.top',
                'protocol': 'wuwu-videos', 'download_auth': 'always', 'api_key': 'wwu_secret',
            }
            fake_model = {'id': 'seedance-2.6', 'modality': 'video'}
            fake_off = {
                'offering_key': 'default', 'invocation_id': 'seedance-2.6', 'protocol': 'wuwu-videos',
                'capabilities': ['reference-to-video'], 'max_ref_images': 10,
                'durations': {'min': 4, 'max': 30}, 'resolutions': ['720p'], 'aspects': ['16:9'],
                'pricing': {'mode': 'fixed_request', 'unit_credits': 30, 'summary': '30 积分/次'},
            }
            with patch.object(canvas_store.media_providers, 'resolve_model_offering', return_value=(fake_prov, fake_model, fake_off)):
                dry = canvas_store.generate_to_canvas(
                    'ext-demo', 's_warn', provider_id='wuwu', model_id='seedance-2.6',
                    prompt='[00:00-00:08]甲看乙；[00:08-00:20]沉默。',
                    duration=20, ref_images=[f'https://cdn.example/{i}.png' for i in range(7)],
                    dry_run=True, engine_dir=eng,
                )
            warn_txt = '\n'.join(dry['prompt_guard']['warnings'])
            self.assertIn('Reference overload warning', warn_txt)
            self.assertIn('Director spatial-coordinate warning', warn_txt)

            # 3. FFmpeg extract-frame & extract-voice end-to-end onto canvas (real FFmpeg locally; mocked fallback on minimal CI runners)
            sample_mp4 = pdir / 'assets' / 'clip_src.mp4'
            sample_mp4.parent.mkdir(parents=True, exist_ok=True)
            if shutil.which('ffmpeg'):
                subprocess.run([
                    'ffmpeg', '-hide_banner', '-v', 'error', '-nostdin', '-y',
                    '-f', 'lavfi', '-i', 'color=c=#334155:s=320x180:r=24:d=2.0',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=2.0',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(sample_mp4),
                ], check=True)
                canvas_store.upsert_node(
                    'ext-demo', 'clip1', kind='video', title='源镜头',
                    file_path=str(sample_mp4), duration=2.0, engine_dir=eng,
                )
                ef = canvas_store.extract_frame_to_canvas('ext-demo', 'clip1', 'clip1_tail', engine_dir=eng)
                ev = canvas_store.extract_voice_to_canvas('ext-demo', 'clip1', 'voice_a', start=0.2, duration=1.0, engine_dir=eng)
            else:
                import runtime_core as _rc

                sample_mp4.write_bytes(b'\x00\x00\x00\x18ftypmp42')
                canvas_store.upsert_node(
                    'ext-demo', 'clip1', kind='video', title='源镜头',
                    file_path=str(sample_mp4), duration=2.0, engine_dir=eng,
                )

                def _fake_ffmpeg(cmd, **kwargs):
                    out = Path(cmd[-1])
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(b'\x89PNG\r\n\x1a\n' if out.suffix.lower() == '.png' else b'RIFF\x00\x00\x00\x00WAVE')
                    return subprocess.CompletedProcess(cmd, 0, '', '')

                with patch.object(_rc, 'tool', return_value='ffmpeg'), \
                        patch.object(_rc, 'probe', return_value={'duration': 2.0, 'has_audio': True}), \
                        patch('subprocess.run', side_effect=_fake_ffmpeg):
                    ef = canvas_store.extract_frame_to_canvas('ext-demo', 'clip1', 'clip1_tail', engine_dir=eng)
                    ev = canvas_store.extract_voice_to_canvas('ext-demo', 'clip1', 'voice_a', start=0.2, duration=1.0, engine_dir=eng)

            self.assertTrue(Path(ef['output_path']).is_file())
            self.assertEqual(ef['node']['kind'], 'image')
            self.assertTrue(Path(ev['output_path']).is_file())
            self.assertEqual(ev['node']['kind'], 'asset')
            canvas_doc = canvas_store.load_canvas('ext-demo', engine_dir=eng)['canvas']
            edge_labels = {(e['source'], e['target']): e['label'] for e in canvas_doc['edges']}
            self.assertEqual(edge_labels.get(('clip1', 'clip1_tail')), '截帧')
            self.assertEqual(edge_labels.get(('clip1', 'voice_a')), '音色锚')

    def test_sidecar_media_range_chunk_cap_and_concurrent_canvas_switch(self):
        sidecar_script = (
            Path(__file__).resolve().parents[1]
            / 'src' / 'openedit_engine' / 'runtime' / 'plugins'
            / 'editing-workbench' / 'sidecars' / 'canvas_ui' / 'main.mjs'
        )
        self.assertTrue(sidecar_script.is_file())
        with tempfile.TemporaryDirectory(prefix='openedit-canvas-http-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            p1 = canvas_store.create_project('项目一', project_id='proj-one', engine_dir=eng)
            p2 = canvas_store.create_project('项目二', project_id='proj-two', engine_dir=eng)
            mp4_path = Path(p1['project']['dir']) / 'assets' / 'clip_big.mp4'
            png_path = Path(p1['project']['dir']) / 'assets' / 'still.png'
            mp4_path.parent.mkdir(parents=True, exist_ok=True)
            mp4_bytes = bytes((i * 31 + 7) & 0xFF for i in range(3 * 1024 * 1024))
            png_bytes = b'\x89PNG\r\n\x1a\n' + (b'PNGDATA' * 32)
            mp4_path.write_bytes(mp4_bytes)
            png_path.write_bytes(png_bytes)
            canvas_store.upsert_node('proj-one', 'v1', kind='video', title='V1', file_path=str(mp4_path), duration=10.0, engine_dir=eng)
            canvas_store.upsert_node('proj-one', 'i1', kind='asset', title='I1', file_path=str(png_path), engine_dir=eng)
            canvas_store.upsert_node('proj-two', 'p1', kind='prompt', title='P1', prompt='hello', engine_dir=eng)

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('127.0.0.1', 0))
                port = s.getsockname()[1]

            env = dict(os.environ)
            env['ANTIGRAVITY_SIDECAR_WEB_PORT'] = str(port)
            # Match PORT so main.mjs skips binding the secondary media listener and never touches live canvas-media-port.json
            env['OPENEDIT_CANVAS_MEDIA_PORT'] = str(port)
            env['OPENEDIT_ENGINE_DIR'] = str(eng)
            env['OPENEDIT_PYTHON'] = sys.executable
            env['ANTIGRAVITY_SIDECAR_UI_TOKEN'] = ''
            repo_src = str(Path(__file__).resolve().parents[1] / 'src')
            env['PYTHONPATH'] = f"{repo_src}{os.pathsep}{env['PYTHONPATH']}" if env.get('PYTHONPATH') else repo_src

            proc = subprocess.Popen(
                ['node', str(sidecar_script)],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding='utf-8',
            )
            base = f'http://127.0.0.1:{port}'
            try:
                ready = False
                for _ in range(50):
                    if proc.poll() is not None:
                        break
                    try:
                        with urllib.request.urlopen(f'{base}/api/projects', timeout=1.0) as resp:
                            if resp.status == 200:
                                ready = True
                                break
                    except Exception:
                        time.sleep(0.1)
                self.assertTrue(ready, 'canvas_ui sidecar failed to start')

                total = len(mp4_bytes)
                q_mp4 = urllib.parse.quote(str(mp4_path), safe='')
                q_png = urllib.parse.quote(str(png_path), safe='')

                def _fetch(url, headers=None):
                    req = urllib.request.Request(url, headers=headers or {})
                    with urllib.request.urlopen(req, timeout=10.0) as resp:
                        return resp.status, dict(resp.headers.items()), resp.read()

                # 1. Initial open-ended probe capped at 512 KiB
                st, hdrs, body = _fetch(f'{base}/api/media?project=proj-one&path={q_mp4}', {'Range': 'bytes=0-'})
                self.assertEqual(st, 206)
                self.assertEqual(int(hdrs['Content-Length']), 512 * 1024)
                self.assertEqual(hdrs['Content-Range'], f'bytes 0-{512 * 1024 - 1}/{total}')
                self.assertEqual(body, mp4_bytes[:512 * 1024])

                # 2. Subsequent open-ended range capped at 1 MiB
                st, hdrs, body = _fetch(f'{base}/api/media?project=proj-one&path={q_mp4}', {'Range': f'bytes={512 * 1024}-'})
                self.assertEqual(st, 206)
                self.assertEqual(int(hdrs['Content-Length']), 1024 * 1024)
                self.assertEqual(hdrs['Content-Range'], f'bytes {512 * 1024}-{512 * 1024 + 1024 * 1024 - 1}/{total}')
                self.assertEqual(body, mp4_bytes[512 * 1024:512 * 1024 + 1024 * 1024])

                # 3. Suffix range
                st, hdrs, body = _fetch(f'{base}/api/media?project=proj-one&path={q_mp4}', {'Range': 'bytes=-4096'})
                self.assertEqual(st, 206)
                self.assertEqual(int(hdrs['Content-Length']), 4096)
                self.assertEqual(hdrs['Content-Range'], f'bytes {total - 4096}-{total - 1}/{total}')
                self.assertEqual(body, mp4_bytes[-4096:])

                # 4. PNG returns full 200
                st, hdrs, body = _fetch(f'{base}/api/media?project=proj-one&path={q_png}')
                self.assertEqual(st, 200)
                self.assertEqual(body, png_bytes)

                # 5. Concurrent video probes + canvas/projects switching never starve
                with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
                    futs = [
                        ex.submit(_fetch, f'{base}/api/media?project=proj-one&path={q_mp4}', {'Range': 'bytes=0-'})
                        for _ in range(8)
                    ]
                    futs.append(ex.submit(_fetch, f'{base}/api/canvas?project=proj-two'))
                    futs.append(ex.submit(_fetch, f'{base}/api/projects'))
                    results = [f.result(timeout=15.0) for f in futs]
                for idx in range(8):
                    self.assertEqual(results[idx][0], 206)
                    self.assertEqual(len(results[idx][2]), 512 * 1024)
                self.assertEqual(results[8][0], 200)
                self.assertEqual(json.loads(results[8][2].decode('utf-8'))['canvas']['project_id'], 'proj-two')
                self.assertEqual(results[9][0], 200)
                self.assertEqual(len(json.loads(results[9][2].decode('utf-8'))['projects']), 2)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5.0)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()


if __name__ == '__main__':
    unittest.main()
