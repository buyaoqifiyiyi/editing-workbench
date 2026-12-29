"""Offline unit tests for 3-layer zero-compute cloud readiness, manifest handling, and rclone runner."""
import ast
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from openedit_engine import api

SCRIPTS = Path(__file__).resolve().parents[1] / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import cloud_runtime  # noqa: E402
import cloud_tasks  # noqa: E402
import extensions  # noqa: E402
import open_engine  # noqa: E402


def _mock_batch_pull(cmd, tasks, *, status='passed', write_outputs=True):
    """Simulate rclone downloading the report for this invocation."""
    batch_id = cmd[2].split('/')[-2]
    payload = {
        'batch_id': batch_id, 'status': status,
        'tasks': [{'id': tid, 'task': task, 'status': result} for tid, task, result in tasks],
    }
    target = Path(cmd[3])
    for entry in payload['tasks']:
        if entry['status'] == 'passed':
            name = cloud_tasks.REVIEW_REPORT_FILES.get(entry['task'], 'result.json')
            entry['outputs'] = [name]
            if write_outputs:
                result = target / entry['id'] / name
                result.parent.mkdir()
                result.write_text('{"fixture": "fresh"}', encoding='utf-8')
    (target / 'batch_report.json').write_text(json.dumps(payload), encoding='utf-8')
    return SimpleNamespace(returncode=0, stdout='', stderr='')


class CloudRuntimeTests(unittest.TestCase):
    def test_layer1_and_layer2_redacts_secrets_and_reads_manifest(self):
        with tempfile.TemporaryDirectory(prefix='openedit-cloud-test-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            tools_dir = root / 'tools'
            drive_dir = root / 'OpenEditCloud'
            for sub in ('projects', 'models', 'linux-tools', 'scratch'):
                (drive_dir / sub).mkdir(parents=True, exist_ok=True)

            dummy_tar = drive_dir / 'linux-tools' / 'filmcraft-0.21.1-linux-x86_64.tar.gz'
            dummy_tar.write_bytes(b'fc-tar-bytes')
            smoke = root / 'smoke.json'
            smoke.write_text(json.dumps({
                'pillar2_render': {'build_rc': 0, 'strict_decode_rc': 0, 'build_seconds': 10.84},
                'pillar3_birefnet_hr': {'ok': True, 'benchmark': {'cuda_device': 'NVIDIA L4', 'avg_ms_2048': 722.5, 'peak_vram_gb': 5.01}},
            }), encoding='utf-8')

            colab_exe = root / ('colab.exe' if sys.platform == 'win32' else 'colab')
            colab_exe.write_text('stub', encoding='utf-8')
            rclone_exe = root / ('rclone.exe' if sys.platform == 'win32' else 'rclone')
            rclone_exe.write_text('stub', encoding='utf-8')
            rclone_conf = root / 'rclone.conf'
            secret_sentinel = 'SUPER_SECRET_REFRESH_TOKEN_DO_NOT_LEAK'
            client_secret_sentinel = 'SUPER_SECRET_CLIENT_SECRET_DO_NOT_LEAK'
            rclone_conf.write_text(
                '[gdrive]\n'
                'type = drive\n'
                'scope = drive\n'
                'client_id = test-client-id.apps.googleusercontent.com\n'
                f'client_secret = {client_secret_sentinel}\n'
                f'token = {{"access_token":"abc","refresh_token":"{secret_sentinel}","expiry":"2026-12-14T12:00:00Z"}}\n',
                encoding='utf-8',
            )

            extensions.save_settings(
                engine_dir=engine_dir,
                compute_mode='cloud_thin',
                cloud_profile='l4-24g',
                cloud_drive_dir=str(drive_dir),
                commercial_only=True,
            )

            with patch.object(cloud_runtime.runtime_paths, 'discover_colab_cli', return_value=colab_exe), \
                    patch.object(cloud_runtime, '_probe_colab_auth', return_value={'authenticated': True, 'source': 'test'}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_cli', return_value=rclone_exe), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_config', return_value=rclone_conf):
                init_res = cloud_runtime.init_manifest(
                    drive_dir=drive_dir, engine_dir=engine_dir, tools_dir=tools_dir, smoke_report=smoke, live=False,
                )
                self.assertEqual(init_res['status'], 'initialized')
                status = cloud_runtime.probe_cloud_status(engine_dir=engine_dir, tools_dir=tools_dir, live=False)

            serialized = json.dumps(status, ensure_ascii=False)
            self.assertNotIn(secret_sentinel, serialized)
            self.assertNotIn(client_secret_sentinel, serialized)
            self.assertTrue(status['ready'])
            self.assertEqual(status['compute_mode'], 'cloud_thin')
            self.assertEqual(status['profile']['id'], 'l4-24g')
            self.assertTrue(status['layer1']['rclone_remote']['has_custom_client_id'])
            self.assertEqual(status['layer1']['rclone_remote']['token_expiry'], '2026-12-14T12:00:00Z')
            self.assertTrue(status['layer2']['present'])
            self.assertTrue(status['layer2']['linux_tools']['filmcraft']['size_matches'])
            self.assertTrue(status['capabilities']['matting']['manifest_verified'])
            self.assertTrue(status['capabilities']['matting']['cloud_ready'])

    def test_live_probe_and_stop_all_with_mocks(self):
        with tempfile.TemporaryDirectory(prefix='openedit-cloud-live-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            tools_dir = root / 'tools'
            colab_exe = root / 'colab.exe'
            colab_exe.write_text('stub', encoding='utf-8')
            rclone_exe = root / 'rclone.exe'
            rclone_exe.write_text('stub', encoding='utf-8')
            rclone_conf = root / 'rclone.conf'
            rclone_conf.write_text('[gdrive]\ntype = drive\nclient_id = cid\ntoken = {"refresh_token":"tok"}\n', encoding='utf-8')

            class _Proc:
                def __init__(self, rc, out, err=''):
                    self.returncode = rc
                    self.stdout = out
                    self.stderr = err

            def _fake_colab(_cli, args, **_kwargs):
                if args == ['stop', '--all']:
                    return _Proc(1, '', 'Not Found')
                if args == ['sessions']:
                    return _Proc(0, '[]')
                if args == ['usage']:
                    return _Proc(0, 'Current balance: 2719.99 compute units\nUsage rate: 0.00/hr\nActive assignments: 0\n')
                raise AssertionError(f'Unexpected colab args: {args}')

            def _fake_rclone(cmd, **_kwargs):
                self.assertIn('about', cmd)
                return _Proc(0, json.dumps({'total': 33751799234560, 'used': 66270000, 'free': 33751732964560}))

            with patch.object(cloud_runtime.runtime_paths, 'discover_colab_cli', return_value=colab_exe), \
                    patch.object(cloud_runtime, '_probe_colab_auth', return_value={'authenticated': True, 'source': 'test'}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_cli', return_value=rclone_exe), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_config', return_value=rclone_conf), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_cloud_drive_dir', return_value=None), \
                    patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_colab), \
                    patch.object(cloud_runtime.subprocess, 'run', side_effect=_fake_rclone):
                res = cloud_runtime.stop_all(engine_dir=engine_dir, tools_dir=tools_dir)

            self.assertEqual(res['status'], 'stopped')
            self.assertEqual(res['active_assignments'], 0)
            self.assertEqual(res['balance'], 2719.99)
            self.assertTrue(res['live']['rclone_ok'])
            self.assertGreater(res['live']['drive_free_bytes'], 30 * 1024**4)

    def test_stop_preserves_marker_until_zero_assignments_are_confirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            eng = Path(tmp)
            cloud_runtime._write_persistent_session(eng, {'session_name': 'oe-work'})
            colab_ok = SimpleNamespace(returncode=0, stdout='', stderr='')
            with patch.object(cloud_runtime, 'probe_layer1', return_value={'colab_cli': 'mock'}), \
                 patch.object(cloud_runtime.colab_sr, '_run_colab', return_value=colab_ok), \
                 patch.object(cloud_runtime, 'probe_live') as live:
                for active in (None, 1):
                    live.return_value = {'active_assignments': active}
                    for stop in (cloud_runtime.stop_all, cloud_runtime.stop_persistent_session):
                        with self.subTest(active=active, stop=stop.__name__):
                            self.assertEqual(stop(engine_dir=eng)['status'], 'warning')
                            self.assertEqual(cloud_runtime._read_persistent_session(eng)['session_name'], 'oe-work')
                live.return_value = {'active_assignments': 0}
                cloud_runtime.stop_persistent_session(engine_dir=eng, session_name='other')
                self.assertIsNotNone(cloud_runtime._read_persistent_session(eng))
                self.assertEqual(cloud_runtime.stop_all(engine_dir=eng)['status'], 'stopped')
                self.assertIsNone(cloud_runtime._read_persistent_session(eng))

    def test_batch_rejects_missing_or_stale_report_and_returns_nonzero_for_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'out'
            out.mkdir()
            clip = root / 'cut.mp4'
            clip.write_bytes(b'original cut')
            tasks = [{'id': 'review', 'task': 'vlm-review', 'input': str(clip)},
                     {'id': 'depth', 'task': 'depth', 'input': str(clip)}]
            spec = root / 'batch.json'
            spec.write_text(json.dumps(tasks), encoding='utf-8')
            old = out / 'batch_report.json'
            old.write_text(json.dumps({'batch_id': 'old', 'status': 'passed', 'tasks': tasks}), encoding='utf-8')
            old_task = out / 'review'
            old_task.mkdir()
            (old_task / 'vlm_review.json').write_text('{}', encoding='utf-8')
            layer1 = {
                'ready': True, 'colab_cli': 'mock-colab', 'rclone_cli': 'mock-rclone',
                'rclone_remote': {'remote_name': 'gdrive', 'config_path': str(root / 'unused')},
            }

            def fake_shrink(task, src, params, dst):
                if task != 'vlm-review':
                    return src, None
                proxy = dst / 'cut_proxy.mp4'
                proxy.write_bytes(b'proxy')
                return proxy, {'mode': 'proxy'}

            def fake_worker(_cli, _session, script, **kwargs):
                tree = ast.parse(script.read_text(encoding='utf-8'))
                manifest_node = next(n for n in tree.body if isinstance(n, ast.Assign)
                                     and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'TASKS_MANIFEST')
                review_item = json.loads(ast.literal_eval(manifest_node.value))[0]
                self.assertEqual(review_item['source_sha256'], cloud_runtime._sha256_full(clip))
                proxy = root / review_item['input_filename']
                proxy.write_bytes(b'proxy')
                self.assertEqual(review_item['staged_sha256'], cloud_runtime._sha256_full(proxy))

                helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                           and n.name in ('_resolve_input_file', '_review_provenance')]
                import hashlib
                ns = {'hashlib': hashlib}
                exec(compile(ast.Module(body=helpers, type_ignores=[]), '<offline-worker-helpers>', 'exec'), ns)
                provenance = ns['_review_provenance'](review_item, proxy)
                self.assertEqual(provenance['report_type'], 'vlm-review')
                self.assertNotEqual(provenance['source_sha256'], provenance['reviewed_sha256'])
                proxy.write_bytes(b'stale')
                with self.assertRaisesRegex(RuntimeError, 'SHA-256 mismatch'):
                    ns['_review_provenance'](review_item, proxy)
                with self.assertRaisesRegex(RuntimeError, 'did not pass'):
                    ns['_resolve_input_file']({'id': 'next', 'input_from_task': 'review'}, root,
                                              [{'id': 'review', 'status': 'failed'}])
                return {'rc': cloud_tasks.PARTIAL_BATCH_EXIT}

            with patch.object(cloud_runtime, 'probe_layer1', return_value=layer1), \
                 patch.object(cloud_runtime, '_extract_drive_oauth_payload', return_value={}), \
                 patch.object(cloud_runtime, '_allocate_gpu_session', return_value='L4'), \
                 patch.object(cloud_runtime, '_stage_to_drive'), \
                 patch.object(cloud_runtime, '_prepare_smart_upload', side_effect=fake_shrink), \
                 patch.object(cloud_runtime, '_exec_detached_and_stream', side_effect=fake_worker), \
                 patch.object(cloud_runtime.colab_sr, '_run_colab',
                              return_value=SimpleNamespace(returncode=0, stdout='Active assignments: 0', stderr='')), \
                 patch.object(cloud_runtime.subprocess, 'run') as pull:
                def run_batch():
                    return cloud_runtime.run_cloud_batch(tasks, out_dir=out, engine_dir=root / 'engine')

                pull.return_value = SimpleNamespace(returncode=0)
                with self.assertRaisesRegex(ValueError, 'did not return batch_report'):
                    run_batch()

                def stale_pull(cmd, **kwargs):
                    (Path(cmd[3]) / old.name).write_bytes(old.read_bytes())
                    return SimpleNamespace(returncode=0)

                pull.side_effect = stale_pull
                with self.assertRaisesRegex(ValueError, 'does not match'):
                    run_batch()

                pull.side_effect = lambda cmd, **kw: _mock_batch_pull(
                    cmd, [('review', 'vlm-review', 'passed'), ('depth', 'depth', 'failed')],
                    status='partial_or_failed', write_outputs=False,
                )
                with self.assertRaisesRegex(ValueError, 'missing downloaded output vlm_review.json'):
                    run_batch()

                pull.side_effect = lambda cmd, **kw: _mock_batch_pull(
                    cmd, [('review', 'vlm-review', 'passed'), ('depth', 'depth', 'failed')],
                    status='partial_or_failed',
                )
                res = run_batch()
                self.assertEqual(res['status'], 'partial_or_failed')
                self.assertEqual(Path(res['out_dir']).parent, out)
                new = Path(res['out_dir']) / 'review' / 'vlm_review.json'
                self.assertEqual(json.loads(new.read_text(encoding='utf-8'))['fixture'], 'fresh')
                self.assertEqual(json.loads(old.read_text(encoding='utf-8'))['batch_id'], 'old')
                self.assertEqual(cloud_runtime.main([
                    'batch', '--spec', str(spec), '--out', str(out), '--engine-dir', str(root / 'engine'),
                ]), 1)

    def test_dry_run_cloud_task_and_doctor_thin_routing(self):
        with tempfile.TemporaryDirectory(prefix='openedit-cloud-dry-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            extensions.save_settings(engine_dir=engine_dir, compute_mode='cloud_thin', cloud_profile='l4-24g', commercial_only=True)
            dry = cloud_runtime.run_cloud_task(task='matting-hr', dry_run=True, engine_dir=engine_dir)
            self.assertEqual(dry['status'], 'dry_run')
            self.assertEqual(dry['gpu'], 'L4')
            self.assertTrue(dry['commercial_safe'])
            self.assertEqual(dry['model_id'], 'ZhengPeng7/BiRefNet_HR')

            routing = open_engine._build_capability_routing(
                compute_mode='cloud_thin',
                local_models={},
                sam2_ok=False,
                music_local_ok=False,
                whisperx_ok=False,
                blender_ok=False,
                core_ok=True,
                cloud_status={
                    'profile': {'id': 'l4-24g'},
                    'capabilities': {
                        'matting': {'cloud_ready': True, 'model_id': 'ZhengPeng7/BiRefNet_HR', 'license': 'MIT', 'commercial_safe': True, 'manifest_verified': True},
                        'render_build': {'cloud_ready': True, 'model_id': 'fc+ec', 'license': 'MIT', 'commercial_safe': True, 'manifest_verified': True},
                    },
                },
            )
            self.assertEqual(routing['matting']['preferred'], 'cloud')
            self.assertEqual(routing['render_build']['preferred'], 'local')

            tokens = api.arguments_from_params('cloud', {'subcommand': 'run', 'task': 'matting-hr', 'dry_run': True})
            self.assertEqual(tokens, ['run', '--task', 'matting-hr', '--dry-run'])

    def test_remote_cloud_scripts_parse_cleanly(self):
        for task_name in tuple(cloud_tasks.CLOUD_TASK_CATALOG):
            src = cloud_runtime._build_remote_cloud_script(task_name, 'gdrive', 'scratch/test-job', {})
            ast.parse(src)
            self.assertIn('/content/oe_drive_auth.json', src)
            self.assertIn('googleapis.com/drive/v3/files', src)
            self.assertNotIn('rclone.org/install.sh', src)
            self.assertNotIn('rclone', src.lower())

        batch_tasks = [
            cloud_tasks.validate_task_spec({'id': 'bgm', 'task': 'music-gen-xl', 'params': {'prompt': 'cinematic'}}, idx=0),
            cloud_tasks.validate_task_spec({'id': 'sep', 'task': 'separate', 'input_from_task': 'bgm'}, idx=1),
            cloud_tasks.validate_task_spec({'id': 'asr', 'task': 'transcribe', 'input': 'a.wav'}, idx=2),
            cloud_tasks.validate_task_spec({'id': 'sam', 'task': 'sam2', 'input': 'v.mp4', 'params': {'points': ['10,10:1']}}, idx=3),
            cloud_tasks.validate_task_spec({'id': 'dep', 'task': 'depth', 'input': 'v.mp4'}, idx=4),
            cloud_tasks.validate_task_spec({'id': 'srch', 'task': 'shot-search', 'input': 'v.mp4', 'params': {'queries': ['hero']}}, idx=5),
            cloud_tasks.validate_task_spec({'id': 'mat', 'task': 'matting-hr', 'input': 'f.png'}, idx=6),
            cloud_tasks.validate_task_spec({'id': 'bld', 'task': 'render-build', 'input': 'p.json'}, idx=7),
        ]
        batch_src = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/batch-job', batch_tasks)
        ast.parse(batch_src)
        for token in (
            'transformers>=4.56.0,<4.58.0', 'ACESTEP_CHECKPOINTS_DIR', 'demucs_infer',
            'AutoModelForSpeechSeq2Seq', 'input_points', 'diffusers>=0.37.0', 'find_spec',
            '_request_with_retry', 'bytes */{total_size}', '.part',
        ):
            self.assertIn(token, batch_src)
        self.assertNotIn('rclone', batch_src.lower())

    def test_extract_drive_oauth_payload(self):
        with tempfile.TemporaryDirectory(prefix='openedit-oauth-extract-') as tmp:
            conf = Path(tmp) / 'rclone.conf'
            conf.write_text(
                "[gdrive]\n"
                "type = drive\n"
                "client_id = cid-123\n"
                "client_secret = sec-456\n"
                'token = {"access_token":"acc-1","refresh_token":"ref-999","token_type":"Bearer"}\n',
                encoding='utf-8',
            )
            payload = cloud_runtime._extract_drive_oauth_payload(conf, 'gdrive')
            self.assertEqual(payload['client_id'], 'cid-123')
            self.assertEqual(payload['client_secret'], 'sec-456')
            self.assertEqual(payload['refresh_token'], 'ref-999')
            self.assertEqual(payload['access_token'], 'acc-1')

    def test_exec_detached_and_stream_survives_poll_blip(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix='openedit-poll-test-') as tmp:
            script = Path(tmp) / 'remote.py'
            script.write_text("print('ok')\n", encoding='utf-8')
            calls = []
            poll_num = {'n': 0}

            def _fake_colab(_cli, args, **_kw):
                calls.append(list(args))
                if args[0] == 'upload':
                    self.assertEqual(args[4], 'content/oe_batch_default_task.py')
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                exec_file = Path(args[args.index('-f') + 1]).name
                if exec_file == 'launch.py':
                    return SimpleNamespace(returncode=0, stdout='OE_LAUNCHED:1234\n', stderr='')
                poll_num['n'] += 1
                if poll_num['n'] == 1:
                    return SimpleNamespace(
                        returncode=0,
                        stdout='OE_POLL:' + json.dumps({'next': 12, 'chunk': 'line 1\n', 'done': False, 'rc': None, 'alive': True}) + '\n',
                        stderr='',
                    )
                if poll_num['n'] == 2:
                    raise ValueError('colab failed (exit 1): RuntimeError: Connection was lost.')
                if poll_num['n'] == 3:
                    return SimpleNamespace(returncode=0, stdout='truncated-no-marker', stderr='')
                return SimpleNamespace(
                    returncode=0,
                    stdout='OE_POLL:' + json.dumps({'next': 24, 'chunk': 'line 2 done\n', 'done': True, 'rc': 0, 'alive': False}) + '\n',
                    stderr='',
                )

            with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_colab), patch.object(cloud_runtime.time, 'sleep'):
                res = cloud_runtime._exec_detached_and_stream(
                    Path('colab.exe'), 'oe-test', script, env={}, timeout=120, poll_interval=0.01, max_poll_errors=5,
                )
            self.assertEqual(res, {'cursor': 24, 'rc': 0})
            self.assertEqual(calls[0][0], 'upload')
            self.assertEqual(poll_num['n'], 4)

            # Remote rc=1 fails immediately without retrying poll loop
            fatal_calls = {'n': 0}
            worker_rc = 1

            def _fake_fatal(_cli, args, **_kw):
                if args[0] == 'upload':
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                exec_file = Path(args[args.index('-f') + 1]).name
                if exec_file == 'launch.py':
                    return SimpleNamespace(returncode=0, stdout='OE_LAUNCHED:1234\n', stderr='')
                fatal_calls['n'] += 1
                return SimpleNamespace(
                    returncode=0,
                    stdout='OE_POLL:' + json.dumps({'next': 0, 'chunk': 'boom\n', 'done': True, 'rc': worker_rc, 'alive': False}) + '\n',
                    stderr='',
                )

            with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_fatal), patch.object(cloud_runtime.time, 'sleep'):
                with self.assertRaises(cloud_runtime._RemoteBatchFatalError):
                    cloud_runtime._exec_detached_and_stream(
                        Path('colab.exe'), 'oe-test', script, env={}, timeout=120, poll_interval=0.01, max_poll_errors=5,
                    )
            self.assertEqual(fatal_calls['n'], 1)

            worker_rc = cloud_tasks.PARTIAL_BATCH_EXIT
            with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_fatal), patch.object(cloud_runtime.time, 'sleep'):
                res = cloud_runtime._exec_detached_and_stream(
                    Path('colab.exe'), 'oe-test', script, env={}, timeout=120, poll_interval=0.01,
                )
            self.assertEqual(res['rc'], cloud_tasks.PARTIAL_BATCH_EXIT)

    def test_stage_to_drive_prefers_sync_rclone_with_dynamic_timeout_even_when_drive_mounted(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix='openedit-stage-sync-') as tmp:
            root = Path(tmp)
            src = root / 'big_clip.mp4'
            src.write_bytes(b'0' * (2 * 1024 * 1024))
            drive_root = root / 'GDrive'
            drive_root.mkdir()
            seen = {}

            def _fake_run(cmd, **kw):
                seen['cmd'] = cmd
                seen['timeout'] = kw.get('timeout')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(cloud_runtime.subprocess, 'run', side_effect=_fake_run):
                dst = cloud_runtime._stage_to_drive(src, 'scratch/job/in/t1', Path('rclone.exe'), 'gdrive', drive_root, {})

            self.assertEqual(dst, 'gdrive:OpenEditCloud/scratch/job/in/t1/big_clip.mp4')
            self.assertIn('--retries', seen['cmd'])
            self.assertIn('--size-only', seen['cmd'])
            self.assertIn('--timeout', seen['cmd'])
            self.assertIn('--drive-chunk-size', seen['cmd'])
            self.assertEqual(seen['cmd'][seen['cmd'].index('--drive-chunk-size') + 1], '8M')
            self.assertIn('--drive-upload-cutoff', seen['cmd'])
            self.assertGreaterEqual(seen['timeout'], 600)
            self.assertFalse((drive_root / 'scratch' / 'job' / 'in' / 't1' / 'big_clip.mp4').exists())

    def test_commercial_license_guard_and_batch_dry_run(self):
        with self.assertRaisesRegex(ValueError, 'commercial_only license guard'):
            cloud_tasks.validate_task_spec(
                {'task': 'depth', 'model': 'depth-anything/Depth-Anything-V2-Large-hf', 'input': 'v.mp4'},
                commercial_only=True,
            )
        with self.assertRaisesRegex(ValueError, 'commercial_only license guard'):
            cloud_tasks.validate_task_spec(
                {'task': 'separate', 'model': 'bs-roformer', 'input': 'a.wav'},
                commercial_only=True,
            )
        allowed = cloud_tasks.validate_task_spec(
            {'task': 'depth', 'model': 'depth-anything/Depth-Anything-V2-Large-hf', 'input': 'v.mp4'},
            commercial_only=False,
        )
        self.assertFalse(allowed['commercial_safe'])

        with tempfile.TemporaryDirectory(prefix='openedit-batch-dry-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            extensions.save_settings(engine_dir=engine_dir, compute_mode='cloud_thin', cloud_profile='a100-80g', commercial_only=True)
            dry = cloud_runtime.run_cloud_batch(
                [
                    {'id': 'bgm', 'task': 'music-gen-xl', 'params': {'prompt': 'trailer'}},
                    {'id': 'sep', 'task': 'separate', 'input_from_task': 'bgm'},
                ],
                profile='a100-80g',
                dry_run=True,
                engine_dir=engine_dir,
                require_inputs=False,
            )
            self.assertEqual(dry['status'], 'dry_run')
            self.assertEqual(dry['gpu'], 'A100')
            self.assertEqual(dry['gpu_fallback_chain'], ['A100', 'L4', 'T4'])
            self.assertEqual(dry['task_count'], 2)

            b_tokens = api.arguments_from_params('cloud', {'subcommand': 'batch', 'spec': 's.json', 'profile': 'a100-80g', 'dry_run': True})
            self.assertEqual(b_tokens, ['batch', '--spec', 's.json', '--profile', 'a100-80g', '--dry-run'])

            # Test manifest update from batch_report without leaking secrets
            drive_dir = root / 'OpenEditCloud'
            for sub in ('projects', 'models', 'linux-tools', 'scratch'):
                (drive_dir / sub).mkdir(parents=True, exist_ok=True)
            merged = cloud_runtime._merge_batch_verified_models(
                engine_dir,
                {'drive_workspace': {'path': str(drive_dir)}},
                {
                    'gpu': 'NVIDIA A100-SXM4-80GB',
                    'tasks': [
                        {'status': 'passed', 'verified_key': 'acestep_xl', 'model_id': 'acestep-v15-xl-turbo', 'elapsed_sec': 12.3, 'peak_vram_gb': 24.5, 'license': 'MIT'},
                        {'status': 'failed', 'verified_key': 'sam2_large', 'error': 'boom'},
                    ],
                },
            )
            self.assertIn('acestep_xl', merged)
            self.assertNotIn('sam2_large', merged)
            manifest = json.loads((drive_dir / 'cloud-manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['verified_models']['acestep_xl']['peak_vram_gb'], 24.5)

    def test_persistent_session_start_reuse_and_stop_lifecycle(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix='openedit-persist-test-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            tools_dir = root / 'tools'
            drive_dir = root / 'OpenEditCloud'
            for sub in ('projects', 'models', 'linux-tools', 'scratch'):
                (drive_dir / sub).mkdir(parents=True, exist_ok=True)
            in_file = root / 'clip.mp4'
            in_file.write_bytes(b'clip-bytes')
            colab_exe = root / ('colab.exe' if sys.platform == 'win32' else 'colab')
            colab_exe.write_text('stub', encoding='utf-8')
            rclone_exe = root / ('rclone.exe' if sys.platform == 'win32' else 'rclone')
            rclone_exe.write_text('stub', encoding='utf-8')
            rclone_conf = root / 'rclone.conf'
            rclone_conf.write_text(
                "[gdrive]\ntype = drive\nclient_id = cid\nclient_secret = sec\n"
                'token = {"access_token":"a","refresh_token":"r","expiry":"2099-01-01T00:00:00Z"}\n',
                encoding='utf-8',
            )
            extensions.save_settings(
                engine_dir=engine_dir,
                compute_mode='cloud_thin',
                cloud_profile='l4-24g',
                cloud_drive_dir=str(drive_dir),
            )
            cloud_runtime.init_manifest(drive_dir=drive_dir, engine_dir=engine_dir, tools_dir=tools_dir, live=False)

            active_sessions = set()
            seen_colab = []

            def _fake_colab(_cli, args, **_kw):
                seen_colab.append(list(args))
                verb = args[0]
                if verb == 'sessions':
                    lines = '\n'.join(f'[{s}] ep | Hardware: L4 | Variant: GPU' for s in sorted(active_sessions))
                    return SimpleNamespace(returncode=0, stdout=lines or '[colab] No active sessions found on server.', stderr='')
                if verb == 'usage':
                    return SimpleNamespace(
                        returncode=0,
                        stdout=f'Current balance: 2718.00 compute units\nUsage rate: {5.4 if active_sessions else 0.0:.2f}/hr\nActive assignments: {len(active_sessions)}\n',
                        stderr='',
                    )
                if verb == 'new':
                    active_sessions.add(args[args.index('-s') + 1])
                    return SimpleNamespace(returncode=0, stdout='created', stderr='')
                if verb == 'stop':
                    if '--all' in args:
                        active_sessions.clear()
                    elif '-s' in args:
                        active_sessions.discard(args[args.index('-s') + 1])
                    return SimpleNamespace(returncode=0, stdout='stopped', stderr='')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            def _fake_subproc(cmd, **_kw):
                if Path(cmd[0]).name.startswith('rclone'):
                    if len(cmd) >= 2 and cmd[1] == 'about':
                        return SimpleNamespace(returncode=0, stdout=json.dumps({'total': 1000, 'used': 10, 'free': 990}), stderr='')
                    if cmd[1] == 'copy' and str(cmd[2]).endswith('/out'):
                        return _mock_batch_pull(cmd, [('dep', 'depth', 'passed')])
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with (
                patch.object(cloud_runtime.runtime_paths, 'discover_colab_cli', return_value=colab_exe),
                patch.object(cloud_runtime, '_probe_colab_auth', return_value={'authenticated': True, 'source': 'test'}),
                patch.object(cloud_runtime.runtime_paths, 'discover_rclone_cli', return_value=rclone_exe),
                patch.object(cloud_runtime.runtime_paths, 'discover_rclone_config', return_value=rclone_conf),
                patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_colab),
                patch.object(cloud_runtime.subprocess, 'run', side_effect=_fake_subproc),
                patch.object(cloud_runtime, '_exec_detached_and_stream', return_value={'cursor': 10, 'rc': 0}),
            ):
                # 1. Start persistent session
                st1 = cloud_runtime.start_persistent_session(engine_dir=engine_dir, tools_dir=tools_dir)
                self.assertEqual(st1['status'], 'started')
                self.assertEqual(st1['session_name'], 'oe-work')
                self.assertEqual(st1['gpu'], 'L4')
                self.assertEqual(st1['active_assignments'], 1)
                self.assertTrue((engine_dir / 'cloud-session.json').is_file())

                # 2. Second start reuses without calling colab new
                new_before = sum(1 for c in seen_colab if c[0] == 'new')
                st2 = cloud_runtime.start_persistent_session(engine_dir=engine_dir, tools_dir=tools_dir)
                self.assertEqual(st2['status'], 'already_running')
                self.assertTrue(st2['reused'])
                self.assertEqual(sum(1 for c in seen_colab if c[0] == 'new'), new_before)

                # 3. Probe status exposes persistent_session
                status = cloud_runtime.probe_cloud_status(engine_dir=engine_dir, tools_dir=tools_dir, live=False)
                self.assertEqual(status['persistent_session']['session_name'], 'oe-work')
                self.assertIn('常驻 L4', status['summary_line'])

                # 4. Sequential batches auto-reuse oe-work without new or stop
                stop_before = sum(1 for c in seen_colab if c[0] == 'stop')
                out1 = root / 'out1'
                res1 = cloud_runtime.run_cloud_batch(
                    [{'id': 'dep', 'task': 'depth', 'input': str(in_file)}],
                    out_dir=out1, engine_dir=engine_dir, tools_dir=tools_dir,
                )
                self.assertTrue(res1['persistent'])
                self.assertTrue(res1['reused_session'])
                self.assertEqual(res1['session_name'], 'oe-work')
                self.assertEqual(sum(1 for c in seen_colab if c[0] == 'new'), new_before)
                self.assertEqual(sum(1 for c in seen_colab if c[0] == 'stop'), stop_before)

                # 5. Forced --ephemeral batch creates & stops its own session, preserving oe-work
                out2 = root / 'out2'
                res2 = cloud_runtime.run_cloud_batch(
                    [{'id': 'dep', 'task': 'depth', 'input': str(in_file)}],
                    out_dir=out2, engine_dir=engine_dir, tools_dir=tools_dir, ephemeral=True,
                )
                self.assertFalse(res2['persistent'])
                self.assertFalse(res2['reused_session'])
                self.assertIn('oe-work', active_sessions)
                self.assertEqual(sum(1 for c in seen_colab if c[0] == 'stop'), stop_before + 1)

                # 6. Stale cloud-session.json (server gone) auto-recovers to ephemeral
                active_sessions.discard('oe-work')
                out3 = root / 'out3'
                res3 = cloud_runtime.run_cloud_batch(
                    [{'id': 'dep', 'task': 'depth', 'input': str(in_file)}],
                    out_dir=out3, engine_dir=engine_dir, tools_dir=tools_dir,
                )
                self.assertFalse(res3['persistent'])
                self.assertIsNone(cloud_runtime._read_persistent_session(engine_dir))
                self.assertEqual(len(active_sessions), 0)

                # 7. Start & explicit stop clears local marker cleanly
                cloud_runtime.start_persistent_session(engine_dir=engine_dir, tools_dir=tools_dir)
                stopped = cloud_runtime.stop_persistent_session(engine_dir=engine_dir, tools_dir=tools_dir)
                self.assertEqual(stopped['status'], 'stopped')
                self.assertEqual(stopped['active_assignments'], 0)
                self.assertIsNone(cloud_runtime._read_persistent_session(engine_dir))

            # Verify API schema tokens
            self.assertEqual(api.arguments_from_params('cloud', {'subcommand': 'start', 'dry_run': True}), ['start', '--dry-run'])
            self.assertEqual(api.arguments_from_params('cloud', {'subcommand': 'stop', 'session': 'oe-work'}), ['stop', '--session', 'oe-work'])
            self.assertEqual(
                api.arguments_from_params('cloud', {'subcommand': 'batch', 'spec': 's.json', 'keep_session': True, 'session': 'oe-work'}),
                ['batch', '--spec', 's.json', '--session', 'oe-work', '--keep-session'],
            )

    def test_tier1_tasks_validation_cache_probe_and_script_ast(self):
        with tempfile.TemporaryDirectory(prefix='openedit-tier1-test-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            tools_dir = root / 'tools'
            drive_dir = root / 'OpenEditCloud'
            for sub in ('projects', 'models', 'linux-tools', 'scratch'):
                (drive_dir / sub).mkdir(parents=True, exist_ok=True)
            model_cache_dir = drive_dir / 'models' / 'seedvr2_3b'
            model_cache_dir.mkdir(parents=True, exist_ok=True)
            (model_cache_dir / '_ready.json').write_text(json.dumps({
                'cache_key': 'seedvr2_3b',
                'source_repo': 'Comfy-Org/SeedVR2',
                'total_bytes': 123456,
                'file_count': 2,
                'cached_at': '2026-12-14T10:00:00Z',
                'files': [{'path': 'a.safetensors', 'size': 123456}],
            }), encoding='utf-8')

            colab_exe = root / ('colab.exe' if sys.platform == 'win32' else 'colab')
            colab_exe.write_text('stub', encoding='utf-8')
            rclone_exe = root / ('rclone.exe' if sys.platform == 'win32' else 'rclone')
            rclone_exe.write_text('stub', encoding='utf-8')
            rclone_conf = root / 'rclone.conf'
            rclone_conf.write_text('[gdrive]\ntype = drive\nclient_id = cid\nclient_secret = sec\ntoken = {"refresh_token":"tok"}\n', encoding='utf-8')

            frame_a = root / 'a.png'
            frame_b = root / 'b.png'
            hero = root / 'hero.png'
            clip = root / 'clip.mp4'
            for fp in (frame_a, frame_b, hero, clip):
                fp.write_bytes(b'test')

            extensions.save_settings(
                engine_dir=engine_dir,
                compute_mode='cloud_thin',
                cloud_profile='l4-24g',
                cloud_drive_dir=str(drive_dir),
                commercial_only=True,
            )

            with self.assertRaises(ValueError):
                cloud_tasks.validate_task_spec(
                    {'task': 'vace', 'input': str(clip), 'model': 'propainter', 'params': {'mode': 'inpaint', 'prompt': 'clean', 'box': [0, 0, 10, 10]}},
                    commercial_only=True,
                )

            vace_spec = cloud_tasks.validate_task_spec(
                {'id': 'v1', 'task': 'vace', 'model': '14b', 'input': str(frame_a), 'params': {'end_frame': str(frame_b), 'prompt': 'bridge motion'}},
                commercial_only=True,
            )
            self.assertEqual(vace_spec['model'], 'Wan-AI/Wan2.1-VACE-14B-diffusers')
            self.assertEqual(vace_spec['params']['mode'], 'flf2v')
            self.assertEqual(vace_spec['extra_inputs']['end_frame'], str(frame_b))

            tasks = [
                {'id': 'sr1', 'task': 'sr-upscale', 'model': 'seedvr2_3b', 'input': str(clip), 'params': {'resolution': 720}},
                {'id': 'vace1', 'task': 'vace', 'model': '1.3b', 'input': str(frame_a), 'params': {'end_frame': str(frame_b), 'prompt': 'smooth morph'}},
                {'id': 't3d', 'task': 'trellis-3d', 'input': str(hero), 'params': {'texture_size': 1024}},
                {'id': 'brend', 'task': 'blender-render', 'input_from_task': 't3d', 'params': {'mode': 'preview', 'material_mode': 'auto'}},
            ]

            hf_sentinel = 'hf_SUPER_SECRET_TOKEN_NEVER_LEAK'
            with patch.dict('os.environ', {'HF_TOKEN': hf_sentinel}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_colab_cli', return_value=colab_exe), \
                    patch.object(cloud_runtime, '_probe_colab_auth', return_value={'authenticated': True, 'source': 'test'}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_cli', return_value=rclone_exe), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_config', return_value=rclone_conf):
                plan = cloud_runtime.run_cloud_batch(
                    tasks, profile='l4-24g', models_cache='drive_only', dry_run=True, engine_dir=engine_dir, tools_dir=tools_dir,
                )
                status = cloud_runtime.probe_cloud_status(engine_dir=engine_dir, tools_dir=tools_dir, live=False)

            self.assertEqual(plan['models_cache'], 'drive_only')
            self.assertEqual(plan['task_count'], 4)
            self.assertNotIn(hf_sentinel, json.dumps(plan))
            self.assertNotIn(hf_sentinel, json.dumps(status))
            self.assertIn('seedvr2_3b', status['layer2']['cached_models'])
            self.assertTrue(status['layer2']['cached_models']['seedvr2_3b']['present_in_drive'])

            norm = [cloud_tasks.validate_task_spec(t, idx=i) for i, t in enumerate(tasks)]
            script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/test', norm, models_cache_mode='auto')
            ast.parse(script)
            for sym in ('class _ModelCache:', 'def _run_vace(', 'def _run_sr_upscale(', 'def _run_trellis_3d(', 'def _run_blender_render('):
                self.assertIn(sym, script)

            api_choices = tuple(api.OPERATION_SCHEMAS['cloud']['subcommands']['run']['task']['choices'])
            self.assertEqual(set(api_choices), set(cloud_tasks.CLOUD_TASK_CATALOG))

    def test_pure_rclone_init_manifest_bootstrap_and_cache_clean(self):
        with tempfile.TemporaryDirectory(prefix='openedit-cloud-rclone-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            tools_dir = root / 'tools'
            drive_dir = root / 'OpenEditCloud'
            colab_exe = root / ('colab.exe' if sys.platform == 'win32' else 'colab')
            colab_exe.write_text('stub', encoding='utf-8')
            rclone_exe = root / ('rclone.exe' if sys.platform == 'win32' else 'rclone')
            rclone_exe.write_text('stub', encoding='utf-8')
            rclone_conf = root / 'rclone.conf'
            rclone_conf.write_text('[gdrive]\ntype = drive\nclient_id = cid\nclient_secret = sec\ntoken = {"refresh_token":"tok"}\n', encoding='utf-8')
            extensions.save_settings(engine_dir=engine_dir, compute_mode='cloud_thin', models_cache='drive_only')
            self.assertEqual(extensions.read_settings(engine_dir)['models_cache'], 'drive_only')

            # Pure rclone init_manifest works when no Drive Desktop folder exists
            from types import SimpleNamespace
            rclone_calls = []

            def _fake_rclone(_rc, args, **_kw):
                rclone_calls.append(list(args))
                verb = args[0]
                if verb == 'lsjson' and 'linux-tools' in args[1]:
                    return SimpleNamespace(returncode=0, stdout=json.dumps([{'Name': 'filmcraft-0.21.1-linux-x86_64.tar.gz', 'Size': 1234}]), stderr='')
                if verb == 'lsjson' and 'models' in args[1]:
                    return SimpleNamespace(returncode=0, stdout=json.dumps([{'Name': '_ready.json', 'Path': 'seedvr2_3b/_ready.json', 'Size': 90}]), stderr='')
                if verb == 'cat' and '_ready.json' in args[1]:
                    return SimpleNamespace(returncode=0, stdout=json.dumps({'cache_key': 'seedvr2_3b', 'source_repo': 'Comfy-Org/SeedVR2', 'total_bytes': 999, 'file_count': 2, 'cached_at': '2026-12-14T00:00:00Z'}), stderr='')
                if verb == 'cat' and 'cloud-manifest.json' in args[1]:
                    return SimpleNamespace(returncode=1, stdout='', stderr='not found')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(cloud_runtime.runtime_paths, 'discover_colab_cli', return_value=colab_exe), \
                    patch.object(cloud_runtime, '_probe_colab_auth', return_value={'authenticated': True, 'source': 'test'}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_cli', return_value=rclone_exe), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_rclone_config', return_value=rclone_conf), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_cloud_drive_dir', return_value=None), \
                    patch.object(cloud_runtime, '_rclone_run', side_effect=_fake_rclone):
                res = cloud_runtime.init_manifest(engine_dir=engine_dir, tools_dir=tools_dir, live=False)
                self.assertEqual(res['mode'], 'rclone')
                self.assertIn('filmcraft', res['manifest']['linux_tools'])
                self.assertIn('seedvr2_3b', res['manifest']['cached_models'])
                self.assertTrue(any(c[0] == 'copyto' and 'cloud-manifest.json' in c[2] for c in rclone_calls))

            # Clean cached models rejects unsafe traversal keys and removes valid mounted model dir
            for sub in ('projects', 'models', 'linux-tools', 'scratch'):
                (drive_dir / sub).mkdir(parents=True, exist_ok=True)
            m_dir = drive_dir / 'models' / 'seedvr2_3b'
            m_dir.mkdir(parents=True)
            (m_dir / 'weights.safetensors').write_bytes(b'w' * 32)
            (m_dir / '_ready.json').write_text(json.dumps({
                'cache_key': 'seedvr2_3b', 'source_repo': 'Comfy-Org/SeedVR2', 'total_bytes': 32, 'file_count': 1, 'cached_at': '2026-12-14T00:00:00Z',
            }), encoding='utf-8')
            cloud_runtime.init_manifest(drive_dir=drive_dir, engine_dir=engine_dir, tools_dir=tools_dir, live=False)
            with self.assertRaises(ValueError):
                cloud_runtime.clean_cached_models(keys=['../etc'], drive_dir=drive_dir, engine_dir=engine_dir, tools_dir=tools_dir)
            cleaned = cloud_runtime.clean_cached_models(keys=['seedvr2_3b'], drive_dir=drive_dir, engine_dir=engine_dir, tools_dir=tools_dir)
            self.assertEqual(cleaned['removed'], ['seedvr2_3b'])
            self.assertEqual(cleaned['freed_bytes'], 32)
            self.assertFalse(m_dir.exists())

    def test_cloud_thin_routing_pinned_repos_and_new_capabilities_ast(self):
        import component_review
        import os
        import re
        import upstream_guard

        # All pinned repos must have 40-hex commit SHAs and compiled remote script must contain zero unpinned git clones
        for key, (url, sha) in cloud_tasks.PINNED_CLOUD_REPOS.items():
            self.assertTrue(url.startswith('https://github.com/'), key)
            self.assertRegex(sha, r'^[0-9a-f]{40}$', key)

        with self.assertRaises(ValueError):
            cloud_tasks.validate_task_spec({'task': 'rife-vfi', 'model': 'gimm-vfi', 'input': 'clip.mp4'}, commercial_only=True)

        vlm_spec = cloud_tasks.validate_task_spec({'id': 'vr1', 'task': 'vlm-review', 'model': 'qwen3-8b', 'input': 'clip.mp4'})
        self.assertEqual(vlm_spec['model'], 'Qwen/Qwen3-VL-8B-Instruct')
        rife_spec = cloud_tasks.validate_task_spec({'id': 'rf1', 'task': 'rife-vfi', 'input': 'clip.mp4', 'params': {'multiplier': 2}})
        asr_spec = cloud_tasks.validate_task_spec({'id': 'as1', 'task': 'transcribe', 'input': 'clip.mp4', 'params': {'word_align': True}})
        script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/test', [vlm_spec, rife_spec, asr_spec])
        ast.parse(script)
        self.assertIn("os.environ['MPLBACKEND'] = 'Agg'", script)
        for fn in ('def _git_clone_pinned(', 'def _ensure_h264_and_remux(', 'def _run_rife_vfi(', 'def _run_vlm_review(', 'def _run_transcribe('):
            self.assertIn(fn, script)
        for line in script.splitlines():
            self.assertIsNone(re.search(r"['\"]git['\"]\s*,\s*['\"]clone['\"]\s*,\s*['\"]--depth['\"]", line), line)

        # upstream_guard linux asset selection & component_review cloud group
        chosen, sums = upstream_guard._select_linux_asset('filmcraft', '0.21.1', [
            {'name': 'filmcraft-0.21.1-windows-x64-portable.zip'},
            {'name': 'filmcraft-0.21.1-linux-x86_64.tar.gz'},
            {'name': 'SHA256SUMS.txt'},
        ])
        self.assertEqual(chosen['name'], 'filmcraft-0.21.1-linux-x86_64.tar.gz')
        self.assertEqual(sums['name'], 'SHA256SUMS.txt')
        seen = []
        with tempfile.TemporaryDirectory() as td, \
                patch.object(component_review, '_observe', side_effect=lambda n, _t: (seen.append(n) or ({'revision': 'r', 'source': 'https://example.com'}, {}))):
            component_review.scan(['cloud'], td, 5)
        self.assertEqual(set(seen), set(component_review.CLOUD_GROUP_ITEMS))

        # cloud_thin transparent auto-route mirrors output to local out_dir & honors force_local
        with tempfile.TemporaryDirectory(prefix='openedit-route-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            src = root / 'clip.mp4'
            src.write_bytes(b'clip')
            out_dir = root / 'out_interp'
            extensions.save_settings(engine_dir=engine_dir, compute_mode='cloud_thin')
            with self.assertRaises(RuntimeError) as ctx:
                cloud_runtime.maybe_route_to_cloud(
                    'interpolate', input_path=src, out_dir=out_dir, force_local=True, engine_dir=engine_dir,
                )
            self.assertIn('cloud_thin', str(ctx.exception))
            with patch.dict(os.environ, {'OPENEDIT_ALLOW_THIN_LOCAL_OVERRIDE': '1'}):
                self.assertIsNone(cloud_runtime.maybe_route_to_cloud(
                    'interpolate', input_path=src, out_dir=out_dir, force_local=True, engine_dir=engine_dir,
                ))
            extensions.save_settings(engine_dir=engine_dir, compute_mode='hybrid')
            self.assertIsNone(cloud_runtime.maybe_route_to_cloud(
                'interpolate', input_path=src, out_dir=out_dir, force_local=True, engine_dir=engine_dir,
            ))
            extensions.save_settings(engine_dir=engine_dir, compute_mode='cloud_thin')

            def _fake_batch(specs, *, out_dir, **_kw):
                tdir = Path(out_dir) / specs[0]['id']
                tdir.mkdir(parents=True, exist_ok=True)
                (tdir / 'interpolated.mp4').write_bytes(b'fake-mp4')
                return {'status': 'passed', 'out_dir': out_dir, 'batch_id': 'b1', 'gpu': 'L4', 'tasks': specs, 'results': [{'model_id': 'rife-v4.26', 'elapsed_sec': 1.2, 'outputs': ['interpolated.mp4']}]}

            with patch.object(cloud_runtime, 'probe_layer1', return_value={'ready': True}), \
                    patch.object(cloud_runtime, 'run_cloud_batch', side_effect=_fake_batch):
                routed = cloud_runtime.maybe_route_to_cloud(
                    'interpolate', input_path=src, out_dir=out_dir, params={'multiplier': 2}, engine_dir=engine_dir,
                )
            self.assertEqual(routed['routed_to'], 'colab')
            self.assertTrue((out_dir / 'interpolated.mp4').is_file())

    def test_practical_rife_pin_and_pair_decision_ast_behavior(self):
        import textwrap

        expected_sha = '0ad9b77d61b63121219e605f0c00649ad05aeab0'
        self.assertEqual(cloud_tasks.PINNED_CLOUD_REPOS['practical_rife'][1], expected_sha)
        rife_spec = cloud_tasks.validate_task_spec({'id': 'rf1', 'task': 'rife-vfi', 'input': 'clip.mp4', 'params': {'multiplier': 2}})
        script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/test', [rife_spec])
        tree = ast.parse(script)
        self.assertIn(expected_sha, script)
        self.assertIn("Practical-RIFE-{rife_repo_sha[:12]}", script)
        self.assertIn("'frame_gate_enabled': True", script)
        self.assertIn("'skipped_duplicates': skipped_duplicates", script)

        outer = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_run_rife_vfi')
        inner = next(n for n in ast.walk(outer) if isinstance(n, ast.FunctionDef) and n.name == '_pair_decision')
        pd_src = textwrap.dedent(ast.get_source_segment(script, inner))

        class _FakeScalar:
            def __init__(self, val):
                self._val = float(val)

            def item(self):
                return self._val

        class _FakeTensor:
            def __init__(self, val):
                self._val = float(val)

            def __sub__(self, other):
                return _FakeTensor(self._val - other._val)

            def abs(self):
                return _FakeTensor(abs(self._val))

            def mean(self):
                return _FakeScalar(self._val)

        def eval_pd(gate_action, diff_val, *, explicit_scene_thresh=False, scene_thresh=0.32):
            ns = {
                '_gate_classify': lambda _a, _b: {'action': gate_action},
                'explicit_scene_thresh': explicit_scene_thresh,
                'scene_thresh': scene_thresh,
            }
            exec(compile(pd_src, '<test_pair_decision>', 'exec'), ns)
            return ns['_pair_decision'](None, None, _FakeTensor(0.0), _FakeTensor(diff_val))

        self.assertEqual(eval_pd('exact_duplicate', 0.0), 'duplicate')
        self.assertEqual(eval_pd('exact_duplicate', 0.0, explicit_scene_thresh=True, scene_thresh=0.95), 'duplicate')
        self.assertEqual(eval_pd('confirmed_cut_candidate', 0.10), 'cut')
        self.assertEqual(eval_pd('interpolate', 0.05), 'interpolate')
        self.assertEqual(eval_pd('interpolate', 0.50), 'cut')
        self.assertEqual(eval_pd('confirmed_cut_candidate', 0.45, explicit_scene_thresh=True, scene_thresh=0.95), 'interpolate')
        self.assertEqual(eval_pd('interpolate', 0.02, explicit_scene_thresh=True, scene_thresh=0.0), 'cut')

    def test_remote_batch_paths_are_isolated_by_batch_id(self):
        from types import SimpleNamespace

        rife_spec = cloud_tasks.validate_task_spec({'id': 'rf1', 'task': 'rife-vfi', 'input': 'clip.mp4'})
        script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/oe-batch-1234abcd', [rife_spec])
        ast.parse(script)
        self.assertIn("work = Path('/tmp/oe_cloud_batch') / _batch_slug", script)
        self.assertIn("shutil.rmtree(work, ignore_errors=True)", script)

        with tempfile.TemporaryDirectory(prefix='openedit-iso-test-') as tmp:
            script_path = Path(tmp) / 'remote.py'
            script_path.write_text("print('ok')\n", encoding='utf-8')
            seen_uploads = []
            seen_code = []

            def _fake_colab(_cli, args, **_kw):
                if args[0] == 'upload':
                    seen_uploads.append(args[4])
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                exec_file = Path(args[args.index('-f') + 1])
                code = exec_file.read_text(encoding='utf-8')
                ast.parse(code)
                seen_code.append((exec_file.name, code))
                if exec_file.name == 'launch.py':
                    return SimpleNamespace(returncode=0, stdout='OE_LAUNCHED:1234\n', stderr='')
                return SimpleNamespace(
                    returncode=0,
                    stdout='OE_POLL:' + json.dumps({'next': 0, 'chunk': '', 'done': True, 'rc': 0, 'alive': False}) + '\n',
                    stderr='',
                )

            with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_colab), patch.object(cloud_runtime.time, 'sleep'):
                cloud_runtime._exec_detached_and_stream(
                    Path('colab.exe'), 'oe-work', script_path, env={}, timeout=60, poll_interval=0.01, batch_id='oe-batch-1234abcd',
                )
            self.assertEqual(seen_uploads, ['content/oe_batch_oe-batch-1234abcd_task.py'])
            launch_src = dict(seen_code)['launch.py']
            poll_src = dict(seen_code)['poll.py']
            self.assertIn('/tmp/oe_batch_oe-batch-1234abcd.log', launch_src)
            self.assertIn('/content/oe_batch_oe-batch-1234abcd_wrapper.py', launch_src)
            self.assertIn('/tmp/oe_batch_oe-batch-1234abcd.log', poll_src)

    def test_batch_dedups_inputs_by_sha256_and_uses_colab_input_cache(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix='openedit-dedup-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            eng.mkdir()
            extensions.save_settings(engine_dir=eng, compute_mode='cloud_thin', cloud_profile='l4-24g')
            clip = root / 'shared.mp4'
            clip.write_bytes(b'hello-shared-video-bytes')
            out_dir = root / 'out'
            staged_calls = []
            compiled_scripts = []

            def _fake_stage(local_p, remote_rel, *_a, **_kw):
                staged_calls.append((Path(local_p).name, remote_rel))
                return f'gdrive:OpenEditCloud/{remote_rel}/{Path(local_p).name}'

            def _fake_stream(_cli, _sess, script_path, **_kw):
                compiled_scripts.append(Path(script_path).read_text(encoding='utf-8'))
                return {'cursor': 0, 'rc': 0}

            layer1 = {
                'ready': True,
                'colab_cli': 'colab.exe',
                'rclone_cli': 'rclone.exe',
                'rclone_remote': {'remote_name': 'gdrive', 'config_path': str(root / 'rclone.conf')},
                'drive_workspace': {'path': None},
            }
            fake_oauth = {'client_id': 'cid', 'client_secret': 'csec', 'refresh_token': 'rtok', 'access_token': 'atok'}
            with patch.object(cloud_runtime, 'probe_layer1', return_value=layer1), \
                 patch.object(cloud_runtime, '_extract_drive_oauth_payload', return_value=fake_oauth), \
                 patch.object(cloud_runtime, '_allocate_gpu_session', return_value='L4'), \
                 patch.object(cloud_runtime, '_stage_to_drive', side_effect=_fake_stage), \
                 patch.object(cloud_runtime, '_exec_detached_and_stream', side_effect=_fake_stream), \
                 patch.object(cloud_runtime.colab_sr, '_run_colab', return_value=SimpleNamespace(returncode=0, stdout='Usage rate: 0.0/hr\nActive assignments: 0\n', stderr='')), \
                 patch('subprocess.run', side_effect=lambda cmd, **kw: _mock_batch_pull(
                     cmd, [('t1', 'rife-vfi', 'passed'), ('t2', 'depth', 'passed')],
                 )):
                res = cloud_runtime.run_cloud_batch(
                    [
                        {'id': 't1', 'task': 'rife-vfi', 'input': str(clip)},
                        {'id': 't2', 'task': 'depth', 'input': str(clip)},
                    ],
                    out_dir=out_dir,
                    engine_dir=eng,
                    ephemeral=True,
                )
            self.assertEqual(res['task_count'], 2)
            self.assertEqual(len(staged_calls), 1)
            expected_digest = cloud_runtime._sha256_prefix(clip, 16)
            self.assertEqual(staged_calls[0], ('shared.mp4', f'inputs/{expected_digest}'))
            self.assertEqual(len(compiled_scripts), 1)
            ast.parse(compiled_scripts[0])
            self.assertIn(f'inputs/{expected_digest}/shared.mp4', compiled_scripts[0])
            self.assertIn('/tmp/oe_input_cache', compiled_scripts[0])
            self.assertIn('_drive.download_file', compiled_scripts[0])

    def test_smart_preshrink_drive_passthrough_and_striped_reassembly(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix='openedit-accel-') as tmp:
            root = Path(tmp)
            # 1. Smart pre-shrink only touches analysis/audio tasks; visual tasks stay byte-identical
            big_vid = root / 'chapter.mp4'
            big_vid.write_bytes(b'V' * (3 * 1024 * 1024))
            shrink_dir = root / 'shrink'
            shrink_dir.mkdir()

            def _fake_ff(cmd, **_kw):
                Path(cmd[-1]).write_bytes(b'F' * 1024)
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(cloud_runtime.shutil, 'which', return_value='ffmpeg.exe'), \
                 patch.object(cloud_runtime.subprocess, 'run', side_effect=_fake_ff) as mock_ff:
                for vis in ('sr-upscale', 'rife-vfi', 'vace', 'matting-hr', 'depth'):
                    out_p, meta = cloud_runtime._prepare_smart_upload(vis, big_vid, {}, shrink_dir)
                    self.assertEqual(out_p, big_vid)
                    self.assertIsNone(meta)
                mock_ff.assert_not_called()

                out_tr, m_tr = cloud_runtime._prepare_smart_upload('transcribe', big_vid, {}, shrink_dir)
                self.assertEqual(out_tr.suffix, '.flac')
                self.assertIsNotNone(m_tr)
                out_sep, _ = cloud_runtime._prepare_smart_upload('separate', big_vid, {}, shrink_dir)
                self.assertEqual(out_sep.suffix, '.flac')
                out_vlm, _ = cloud_runtime._prepare_smart_upload('vlm-review', big_vid, {}, shrink_dir)
                self.assertEqual(out_vlm.suffix, '.mp4')

            # 2. Direct drive:// URI & synced drive_root zero-upload pass-through
            self.assertEqual(cloud_runtime._parse_drive_uri('drive://OpenEditCloud/projects/a/ch04.mp4'), 'projects/a/ch04.mp4')
            with self.assertRaises(ValueError):
                cloud_runtime._parse_drive_uri('drive://../secret.mp4')

            eng = root / 'engine'
            eng.mkdir()
            extensions.save_settings(engine_dir=eng, compute_mode='cloud_thin', cloud_profile='l4-24g')
            gdrive = root / 'GDrive'
            synced = gdrive / 'projects' / 'a' / 'synced.mp4'
            synced.parent.mkdir(parents=True)
            synced.write_bytes(b'SYNCED' * 100)
            compiled_scripts = []
            layer1 = {
                'ready': True,
                'colab_cli': 'colab.exe',
                'rclone_cli': 'rclone.exe',
                'rclone_remote': {'remote_name': 'gdrive', 'config_path': str(root / 'rclone.conf')},
                'drive_workspace': {'path': str(gdrive)},
            }
            fake_oauth = {'client_id': 'cid', 'client_secret': 'csec', 'refresh_token': 'rtok', 'access_token': 'atok'}
            with patch.object(cloud_runtime, 'probe_layer1', return_value=layer1), \
                 patch.object(cloud_runtime, '_extract_drive_oauth_payload', return_value=fake_oauth), \
                 patch.object(cloud_runtime, '_allocate_gpu_session', return_value='L4'), \
                 patch.object(cloud_runtime, '_remote_file_size', side_effect=[12345, synced.stat().st_size]), \
                 patch.object(cloud_runtime, '_stage_to_drive', side_effect=AssertionError('should not upload')), \
                 patch.object(cloud_runtime, '_exec_detached_and_stream', side_effect=lambda _c, _s, sp, **_kw: compiled_scripts.append(Path(sp).read_text(encoding='utf-8')) or {'cursor': 0, 'rc': 0}), \
                 patch.object(cloud_runtime.colab_sr, '_run_colab', return_value=SimpleNamespace(returncode=0, stdout='Usage rate: 0.0/hr\nActive assignments: 0\n', stderr='')), \
                 patch('subprocess.run', side_effect=lambda cmd, **kw: _mock_batch_pull(
                     cmd, [('d1', 'rife-vfi', 'passed'), ('d2', 'rife-vfi', 'passed')],
                 )):
                res = cloud_runtime.run_cloud_batch(
                    [
                        {'id': 'd1', 'task': 'rife-vfi', 'input': 'drive://projects/a/ch04.mp4'},
                        {'id': 'd2', 'task': 'rife-vfi', 'input': str(synced)},
                    ],
                    out_dir=root / 'out_drive',
                    engine_dir=eng,
                    ephemeral=True,
                )
            self.assertEqual(res['task_count'], 2)
            self.assertIn('projects/a/ch04.mp4', compiled_scripts[0])
            self.assertIn('projects/a/synced.mp4', compiled_scripts[0])

            # 3. Striped byte split -> upload -> cache hit -> exact SHA-256 reassembly
            big_blob = (b'0123456789ABCDEF' * 1024 * 800)[:13 * 1024 * 1024]
            big_file = root / 'stripe_test.mp4'
            big_file.write_bytes(big_blob)
            uploaded_parts = {}
            uploaded_manifest = {}

            def _fake_subproc(cmd, **_kw):
                if cmd[1] == 'copy':
                    src_dir = Path(cmd[2])
                    self.assertIn('--transfers', cmd)
                    self.assertNotIn('manifest.json', [p.name for p in src_dir.iterdir()])
                    for pf in src_dir.iterdir():
                        uploaded_parts[pf.name] = pf.read_bytes()
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                if cmd[1] == 'copyto':
                    uploaded_manifest['raw'] = Path(cmd[2]).read_text(encoding='utf-8')
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                raise AssertionError(cmd)

            with patch.object(cloud_runtime, '_remote_file_size', return_value=None), \
                 patch.object(cloud_runtime.subprocess, 'run', side_effect=_fake_subproc):
                rel_dir = cloud_runtime._stage_striped_to_drive(big_file, Path('rclone.exe'), 'gdrive', {}, num_parts=4)
            manifest_obj = json.loads(uploaded_manifest['raw'])
            self.assertEqual(len(manifest_obj['parts']), 3)  # ceil(13MB / 6MB) = 3 parts
            reassembled = b''.join(uploaded_parts[p['name']] for p in manifest_obj['parts'])
            self.assertEqual(reassembled, big_blob)
            self.assertEqual(manifest_obj['sha256'], cloud_runtime._sha256_full(big_file))

            # Second call hits manifest cache without uploading
            with patch.object(cloud_runtime, '_remote_file_size', return_value=len(uploaded_manifest['raw'])), \
                 patch.object(cloud_runtime.subprocess, 'run', side_effect=AssertionError('cache hit should skip')):
                rel_dir2 = cloud_runtime._stage_striped_to_drive(big_file, Path('rclone.exe'), 'gdrive', {}, num_parts=4)
            self.assertEqual(rel_dir2, rel_dir)

            # Remote script compiles cleanly with striped task spec
            script_src = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/x', [{
                'id': 's1', 'task': 'rife-vfi', 'model': 'rife-v4.26', 'license': 'MIT',
                'commercial_safe': True, 'input': None, 'input_filename': 'stripe_test.mp4',
                'drive_input_striped': rel_dir, 'extra_inputs': {}, 'params': {},
            }])
            ast.parse(script_src)
            self.assertIn('def _fetch_striped_input(', script_src)

    def _exec_remote_helpers_prefix(self):
        from types import SimpleNamespace
        helpers = cloud_tasks._REMOTE_HELPERS
        cut = helpers.index('\ndef _encode_pngs_to_prores_alpha(')
        prefix = helpers[:cut].replace("_drive = _DriveV3('/content/oe_drive_auth.json')", '_drive = None')
        fake_torch = SimpleNamespace(
            cuda=SimpleNamespace(
                is_available=lambda: True,
                get_device_name=lambda _idx=0: 'Tesla T4',
                get_device_properties=lambda _idx=0: SimpleNamespace(total_memory=16 * (1024 ** 3)),
            ),
            __version__='2.5.1+cu124',
        )
        ns = {
            '__builtins__': __builtins__,
            'MODELS_CACHE_MODE': 'auto',
            'REMOTE_SCRATCH': 'scratch/test',
        }
        with patch.dict(sys.modules, {'torch': fake_torch}):
            exec(prefix, ns)
        return ns

    def test_p0_p1_p2_helpers_range_uv_hf_transfer_and_nvenc(self):
        import io, os
        from types import SimpleNamespace

        ns = self._exec_remote_helpers_prefix()
        DriveV3 = ns['_DriveV3']

        # Instantiate _DriveV3 without network calls by stubbing _refresh
        with tempfile.TemporaryDirectory(prefix='oe-p0-test-') as tmp:
            root = Path(tmp)
            auth = root / 'auth.json'
            auth.write_text(json.dumps({
                'client_id': 'cid', 'client_secret': 'csec', 'refresh_token': 'rtok',
            }), encoding='utf-8')
            with patch.object(DriveV3, '_refresh', lambda self, prev_token=None: setattr(self, 'access_token', 'tok') or setattr(self, 'expires_at', 999999999.0)):
                drv = DriveV3(str(auth))
            self.assertFalse(auth.exists())

            # Parallel HTTP 206 Range download over a 65 MB synthetic payload
            payload = (b'OPENEDIT01234567' * ((65 * 1024 * 1024) // 16))
            total_sz = len(payload)
            seen_ranges = []

            class _FakeResp:
                def __init__(self, status_code, body=b'', json_data=None):
                    self.status_code = status_code
                    self.ok = 200 <= status_code < 300
                    self._body = body
                    self._json = json_data
                    self.text = ''
                    self.headers = {}

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def iter_content(self, chunk_size=1048576):
                    bio = io.BytesIO(self._body)
                    while True:
                        blk = bio.read(chunk_size)
                        if not blk:
                            break
                        yield blk

                def json(self):
                    return self._json

            def _fake_get(url, headers=None, params=None, stream=False, timeout=None):
                rng = (headers or {}).get('Range')
                if rng and rng.startswith('bytes='):
                    s, e = rng[6:].split('-')
                    seen_ranges.append((int(s), int(e)))
                    return _FakeResp(206, payload[int(s):int(e) + 1])
                return _FakeResp(200, payload)

            dst_range = root / 'model.safetensors'
            with patch.object(drv.session, 'get', side_effect=_fake_get):
                drv._download_item_to('fid-1', 'model.safetensors', total_sz, dst_range, range_workers=4)
            self.assertGreaterEqual(len(seen_ranges), 2)
            self.assertEqual(dst_range.stat().st_size, total_sz)
            self.assertEqual(dst_range.read_bytes()[:64], payload[:64])
            self.assertEqual(dst_range.read_bytes()[-64:], payload[-64:])

            # Fallback to single stream when server ignores Range (returns 200)
            dst_fallback = root / 'fallback.safetensors'
            with patch.object(drv.session, 'get', side_effect=lambda *a, **kw: _FakeResp(200, payload)):
                drv._download_item_to('fid-2', 'fallback.safetensors', total_sz, dst_fallback, range_workers=4)
            self.assertEqual(dst_fallback.stat().st_size, total_sz)

            # upload_dir respects skip_exts for P3 intermediate video skip
            up_dir = root / 'up'
            up_dir.mkdir()
            (up_dir / 'upscaled.mp4').write_bytes(b'video')
            (up_dir / 'preview_mid.png').write_bytes(b'png')
            (up_dir / 'cloud_report.json').write_text('{}', encoding='utf-8')
            uploaded_names = []
            with patch.object(drv, 'ensure_folder', return_value='fld-1'), \
                 patch.object(drv, 'upload_file', side_effect=lambda lp, *_a, **_kw: uploaded_names.append(Path(lp).name)):
                drv.upload_dir(up_dir, 'scratch/x/out/sr1', skip_exts={'.mp4', '.mov'})
            self.assertEqual(sorted(uploaded_names), ['cloud_report.json', 'preview_mid.png'])

        # P0: _enable_hf_transfer never sets env var when hf_transfer cannot be imported
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('HF_HUB_ENABLE_HF_TRANSFER', None)
            os.environ.pop('OPENEDIT_DISABLE_HF_TRANSFER', None)
            with patch.object(ns['importlib'].util, 'find_spec', return_value=None), \
                 patch.object(ns['subprocess'], 'run', return_value=SimpleNamespace(returncode=1, stdout='', stderr='no net')):
                self.assertFalse(ns['_enable_hf_transfer']())
            self.assertNotIn('HF_HUB_ENABLE_HF_TRANSFER', os.environ)
            with patch.object(ns['importlib'].util, 'find_spec', return_value=object()):
                self.assertTrue(ns['_enable_hf_transfer']())
            self.assertEqual(os.environ.get('HF_HUB_ENABLE_HF_TRANSFER'), '1')
            os.environ.pop('HF_HUB_ENABLE_HF_TRANSFER', None)

        # P1: _pip_install prefers `uv pip install --system` and falls back to `pip install`
        ns['_UV_BIN'] = '/usr/local/bin/uv'
        calls = []
        def _fake_pip_subproc(cmd, **_kw):
            calls.append(cmd)
            if 'uv' in cmd[0]:
                return SimpleNamespace(returncode=1, stdout='', stderr='uv error')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        with patch.object(ns['Path'], 'is_file', return_value=True), \
             patch.object(ns['subprocess'], 'run', side_effect=_fake_pip_subproc):
            ns['_pip_install']('transformers', 'spandrel')
        self.assertIn('--system', calls[0])
        self.assertIn('transformers>=4.56.0,<4.58.0', calls[0])
        self.assertEqual(calls[1][1:3], ['-m', 'pip'])

        # P2: _h264_encode_args chooses NVENC <=4096 when probe succeeds, and libx264 >4096 or without NVENC
        ns['_NVENC_AVAILABLE'] = None
        with patch.object(ns['subprocess'], 'run', return_value=SimpleNamespace(returncode=0, stdout='', stderr='')):
            self.assertTrue(ns['_has_h264_nvenc']())
        self.assertEqual(ns['_h264_encode_args'](crf=16, width=1920, height=1080)[1], 'h264_nvenc')
        self.assertEqual(ns['_h264_encode_args'](crf=16, width=4320, height=2160)[1], 'libx264')
        ns['_NVENC_AVAILABLE'] = False
        self.assertEqual(ns['_h264_encode_args'](crf=16, width=1920, height=1080)[1], 'libx264')

    def test_p3_chained_intermediate_skip_adaptive_polling_and_rclone_multithread(self):
        from types import SimpleNamespace

        # 1. Schema preserves keep_intermediate, compiled script skips & salvages intermediate video
        sr_spec = cloud_tasks.validate_task_spec({'id': 'sr1', 'task': 'sr-upscale', 'input': 'clip.mp4'})
        rf_spec = cloud_tasks.validate_task_spec({'id': 'rf1', 'task': 'rife-vfi', 'input_from_task': 'sr1'})
        tr_spec = cloud_tasks.validate_task_spec({'id': 'tr1', 'task': 'transcribe', 'input': 'clip.mp4'})
        self.assertFalse(sr_spec['keep_intermediate'])
        sr_keep = cloud_tasks.validate_task_spec({'id': 'srk', 'task': 'sr-upscale', 'input': 'clip.mp4', 'keep_intermediate': True})
        self.assertTrue(sr_keep['keep_intermediate'])

        script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/p3', [sr_spec, rf_spec, tr_spec])
        ast.parse(script)
        self.assertIn('_consumed_upstream', script)
        self.assertIn('skip_exts=_INTERMEDIATE_VIDEO_EXTS', script)
        self.assertIn('salvage-uploading', script)
        self.assertIn("wx_env.pop('HF_HUB_ENABLE_HF_TRANSFER', None)", script)
        self.assertIn('site_packages.tar', script)
        self.assertIn('wx_models.tar', script)
        self.assertIn("with torch.autocast('cuda', dtype=torch.float16):", script)
        self.assertIn('_start_async_raw_pipe', script)
        # No hardcoded bare libx264 inside task handlers anymore (only inside _h264_encode_args helper)
        self.assertEqual(script.count("'-c:v', 'libx264'"), 1)

        # 2. Adaptive polling intervals (2s -> 4s -> 8s) when poll_interval=None
        with tempfile.TemporaryDirectory(prefix='oe-poll-adapt-') as tmp:
            sp = Path(tmp) / 'batch.py'
            sp.write_text('print(1)\n', encoding='utf-8')
            sleeps = []
            ticks = iter([0.0, 5.0, 5.0, 45.0, 45.0, 130.0, 130.0])  # t_start, (cond, elapsed) x3

            def _fake_colab(_cli, args, **_kw):
                if args[0] == 'upload':
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                ef = Path(args[args.index('-f') + 1])
                if ef.name == 'launch.py':
                    return SimpleNamespace(returncode=0, stdout='OE_LAUNCHED:1\n', stderr='')
                done = len(sleeps) >= 3
                return SimpleNamespace(
                    returncode=0,
                    stdout='OE_POLL:' + json.dumps({'next': 0, 'chunk': '', 'done': done, 'rc': 0, 'alive': True}) + '\n',
                    stderr='',
                )

            with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_fake_colab), \
                 patch.object(cloud_runtime.time, 'monotonic', side_effect=lambda: next(ticks, 150.0)), \
                 patch.object(cloud_runtime.time, 'sleep', side_effect=lambda s: sleeps.append(s)):
                cloud_runtime._exec_detached_and_stream(
                    Path('colab.exe'), 'oe-work', sp, env={}, timeout=600, batch_id='adapt',
                )
            self.assertEqual(sleeps, [2.0, 4.0, 8.0])

        # 3. rclone output pull stays parallel and uses a fresh destination.
        with tempfile.TemporaryDirectory(prefix='oe-pull-mt-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            eng.mkdir()
            extensions.save_settings(engine_dir=eng, compute_mode='cloud_thin', cloud_profile='l4-24g')
            clip = root / 'clip.mp4'
            clip.write_bytes(b'clip-bytes')
            rclone_cmds = []
            layer1 = {
                'ready': True, 'colab_cli': 'colab.exe', 'rclone_cli': 'rclone.exe',
                'rclone_remote': {'remote_name': 'gdrive', 'config_path': str(root / 'rclone.conf')},
                'drive_workspace': {'path': None},
            }
            fake_oauth = {'client_id': 'cid', 'client_secret': 'csec', 'refresh_token': 'rtok'}

            def _rec_sub(cmd, **_kw):
                rclone_cmds.append(cmd)
                return _mock_batch_pull(cmd, [('r1', 'rife-vfi', 'passed')])

            with patch.object(cloud_runtime, 'probe_layer1', return_value=layer1), \
                 patch.object(cloud_runtime, '_extract_drive_oauth_payload', return_value=fake_oauth), \
                 patch.object(cloud_runtime, '_allocate_gpu_session', return_value='L4'), \
                 patch.object(cloud_runtime, '_stage_to_drive', return_value='gdrive:OpenEditCloud/inputs/x/clip.mp4'), \
                 patch.object(cloud_runtime, '_exec_detached_and_stream', return_value={'cursor': 0, 'rc': 0}), \
                 patch.object(cloud_runtime.colab_sr, '_run_colab', return_value=SimpleNamespace(returncode=0, stdout='Usage rate: 0.0/hr\nActive assignments: 0\n', stderr='')), \
                 patch.object(cloud_runtime.subprocess, 'run', side_effect=_rec_sub):
                cloud_runtime.run_cloud_batch(
                    [{'id': 'r1', 'task': 'rife-vfi', 'input': str(clip)}],
                    out_dir=root / 'out',
                    engine_dir=eng,
                    ephemeral=True,
                )
            pull_cmd = [c for c in rclone_cmds if len(c) > 2 and c[1] == 'copy' and '/out' in c[2]][0]
            self.assertIn('--multi-thread-streams', pull_cmd)
            self.assertIn('--multi-thread-cutoff', pull_cmd)
            self.assertIn('--transfers', pull_cmd)
            self.assertNotIn('--size-only', pull_cmd)
            self.assertNotEqual(Path(pull_cmd[3]), root / 'out')

    def test_colab_upload_launch_and_stop_retry_on_proxy_blip(self):
        from types import SimpleNamespace
        import subprocess as _subproc

        attempts = {'count': 0}

        def _flaky_colab(_cli, _args, **_kw):
            attempts['count'] += 1
            if attempts['count'] == 1:
                raise ValueError('ProxyError: RemoteDisconnected')
            if attempts['count'] == 2:
                raise _subproc.TimeoutExpired('colab.exe', 90)
            return SimpleNamespace(returncode=0, stdout='ok', stderr='')

        with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_flaky_colab), \
             patch.object(cloud_runtime.time, 'sleep'):
            res = cloud_runtime._run_colab_with_retry(
                Path('colab.exe'), ['upload', '-s', 's1'], env={}, timeout=60, attempts=3, label='test',
            )
        self.assertEqual(res.stdout, 'ok')
        self.assertEqual(attempts['count'], 3)

        # Verify _exec_detached_and_stream emits idempotent PID guard in launch.py
        with tempfile.TemporaryDirectory(prefix='oe-launch-idem-') as tmp:
            sp = Path(tmp) / 'task.py'
            sp.write_text('print(1)\n', encoding='utf-8')
            launch_srcs = []

            def _rec_colab(_cli, args, **_kw):
                if args[0] == 'upload':
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                ef = Path(args[args.index('-f') + 1])
                src = ef.read_text(encoding='utf-8')
                ast.parse(src)
                if ef.name == 'launch.py':
                    launch_srcs.append(src)
                    return SimpleNamespace(returncode=0, stdout='OE_LAUNCHED:42\n', stderr='')
                return SimpleNamespace(
                    returncode=0,
                    stdout='OE_POLL:' + json.dumps({'next': 0, 'chunk': '', 'done': True, 'rc': 0, 'alive': True}) + '\n',
                    stderr='',
                )

            with patch.object(cloud_runtime.colab_sr, '_run_colab', side_effect=_rec_colab), \
                 patch.object(cloud_runtime.time, 'sleep'):
                cloud_runtime._exec_detached_and_stream(
                    Path('colab.exe'), 'oe-work', sp, env={}, timeout=60, poll_interval=0.01, batch_id='idem',
                )
            self.assertEqual(len(launch_srcs), 1)
            self.assertIn('os.kill(old_pid, 0)', launch_srcs[0])
            self.assertIn('if pid_p.is_file() and not done_p.is_file():', launch_srcs[0])

    def test_sync_linux_tools_pins_exact_tag_and_cloud_review_includes_trellis2_qwen3vl(self):
        import component_review
        import upstream_guard

        # 1. component_review covers cloud_trellis2, cloud_qwen3_vl & blooper-qc models (18 cloud items total)
        self.assertIn('cloud_trellis2', component_review.CLOUD_GROUP_ITEMS)
        self.assertIn('cloud_qwen3_vl', component_review.CLOUD_GROUP_ITEMS)
        for bk in ('cloud_videoscore2', 'cloud_grounding_dino', 'cloud_opencv_yunet', 'cloud_opencv_sface'):
            self.assertIn(bk, component_review.CLOUD_GROUP_ITEMS)
        self.assertEqual(len(component_review.CLOUD_GROUP_ITEMS), 18)
        self.assertEqual(component_review._CLOUD_PINNED_MAP.get('cloud_trellis2'), 'trellis2')
        self.assertEqual(component_review._CLOUD_HF_TARGETS.get('cloud_qwen3_vl'), 'Qwen/Qwen3-VL-8B-Instruct')

        with patch.object(component_review.guard, '_github_json', return_value=[{
            'sha': 'abc123', 'html_url': 'https://github.com/microsoft/TRELLIS.2/commit/abc123', 'commit': {'message': 'msg'},
        }]):
            up_t2, loc_t2 = component_review._observe('cloud_trellis2', 5)
        self.assertEqual(up_t2['revision'], 'abc123')
        self.assertIn('pinned_revision', loc_t2)

        with patch.object(component_review, '_response', return_value=json.dumps({
            'sha': 'hf999', 'siblings': [{'rfilename': 'config.json'}],
        })):
            up_q3, loc_q3 = component_review._observe('cloud_qwen3_vl', 5)
        self.assertEqual(up_q3['revision'], 'hf999')
        self.assertEqual(loc_q3['repo'], 'Qwen/Qwen3-VL-8B-Instruct')

        # 2. sync_linux_tools_to_drive uses _fetch_github_release_by_tag when target_tags provided
        with tempfile.TemporaryDirectory(prefix='oe-pin-tag-') as tmp:
            root = Path(tmp)
            eng = root / 'engine'
            eng.mkdir()
            drive = root / 'drive'
            (drive / 'linux-tools').mkdir(parents=True)
            layer1 = {
                'ready': True,
                'colab_cli': None,
                'rclone_cli': None,
                'rclone_remote': {},
                'drive_workspace': {'path': str(drive)},
            }
            fake_rel = {
                'tag_name': 'v0.21.1',
                'assets': [
                    {'name': 'filmcraft-0.21.1-linux-x86_64.tar.gz', 'size': 4, 'download_url': 'https://example.com/fc.tar.gz'},
                    {'name': 'SHA256SUMS.txt', 'size': 10, 'download_url': 'https://example.com/SHA256SUMS.txt'},
                ],
            }
            with patch.object(cloud_runtime, 'probe_layer1', return_value=layer1), \
                 patch.object(upstream_guard, '_fetch_github_latest_release', side_effect=AssertionError('must not use latest')) as mock_latest, \
                 patch.object(upstream_guard, '_fetch_github_release_by_tag', return_value=fake_rel) as mock_by_tag, \
                 patch.object(upstream_guard, '_expected_sha256', return_value='0' * 64), \
                 patch.object(upstream_guard, '_download_verified_zip', side_effect=lambda _u, p, *_a, **_kw: Path(p).write_bytes(b'data') or ('0' * 64)):
                res = cloud_runtime.sync_linux_tools_to_drive(
                    engine_dir=eng, drive_dir=drive, apps=('filmcraft',), target_tags={'filmcraft': 'v0.21.1'},
                )
            mock_latest.assert_not_called()
            mock_by_tag.assert_called_once_with('storytold/filmcraft', 'v0.21.1', timeout=30)
            self.assertIn('filmcraft', res['synced'])
            self.assertTrue((drive / 'linux-tools' / 'filmcraft-0.21.1-linux-x86_64.tar.gz').is_file())

        # 3. sync_cloud_linux_tools forwards target_tags
        with patch.object(cloud_runtime, 'sync_linux_tools_to_drive', return_value={'synced': {'filmcraft': {}}, 'skipped': {}}) as mock_sync, \
             patch.object(cloud_runtime, 'init_manifest', return_value={}):
            upstream_guard.sync_cloud_linux_tools(['filmcraft'], target_tags={'filmcraft': 'v0.21.1'}, timeout=45)
        mock_sync.assert_called_once_with(apps=('filmcraft',), target_tags={'filmcraft': 'v0.21.1'}, timeout=45)

    def test_blooper_qc_validation_oob_guard_smart_upload_and_remote_ast(self):
        from types import SimpleNamespace

        # 1. Default validation & aliases & preset deduplication
        spec = cloud_tasks.validate_task_spec({
            'id': 'bq1',
            'task': 'blooper-qc',
            'input': 'cut.mp4',
            'params': {
                'preset': 'ancient_china',
                'forbidden_objects': ['Wristwatch', 'modern tripod'],
                'reference_images': ['ref_hero.jpg'],
            },
        })
        self.assertEqual(spec['model'], 'Qwen/Qwen3-VL-8B-Instruct')
        self.assertEqual(spec['params']['vlm_model'], 'Qwen/Qwen3-VL-8B-Instruct')
        self.assertEqual(spec['params']['physics_model'], 'TIGER-Lab/VideoScore2')
        self.assertEqual(spec['params']['detector_model'], 'IDEA-Research/grounding-dino-base')
        self.assertEqual(spec['params']['stages'], ['physics', 'face', 'objects', 'continuity'])
        self.assertEqual(spec['extra_inputs']['reference_images'], ['ref_hero.jpg'])
        resolved_objs = spec['params']['resolved_forbidden_objects']
        self.assertEqual([o.lower() for o in resolved_objs].count('wristwatch'), 1)
        self.assertIn('modern tripod', resolved_objs)

        spec_override = cloud_tasks.validate_task_spec({
            'id': 'bq2',
            'task': 'blooper-qc',
            'input': 'cut.mp4',
            'params': {'vlm_model': '7b', 'detector_model': 'gdino-tiny', 'stages': ['physics', 'continuity']},
        })
        self.assertEqual(spec_override['model'], 'Qwen/Qwen2.5-VL-7B-Instruct')
        self.assertEqual(spec_override['params']['detector_model'], 'IDEA-Research/grounding-dino-tiny')
        self.assertEqual(spec_override['params']['stages'], ['physics', 'continuity'])

        with self.assertRaises(ValueError):
            cloud_tasks.validate_task_spec({'task': 'blooper-qc', 'input': 'cut.mp4', 'params': {'stages': ['unknown']}})
        with self.assertRaises(ValueError):
            cloud_tasks.validate_task_spec({'task': 'blooper-qc', 'input': 'cut.mp4', 'params': {'preset': 'sci_fi_invalid'}})

        # 2. Unconditional rejection of gated / non-OOB models (even with commercial_only=False)
        for bad_model in ('l8cv/BusterX-plusplus', 'busterx'):
            for comm_flag in (True, False):
                with self.assertRaises(ValueError):
                    cloud_tasks.validate_task_spec(
                        {'task': 'blooper-qc', 'model': bad_model, 'input': 'cut.mp4'},
                        commercial_only=comm_flag,
                    )
                with self.assertRaises(ValueError):
                    cloud_tasks.validate_task_spec(
                        {'task': 'blooper-qc', 'input': 'cut.mp4', 'params': {'physics_model': bad_model}},
                        commercial_only=comm_flag,
                    )

        # 3. Commercial guard rejects insightface / visionreward when commercial_only=True
        for nc_key, nc_val in (('model', 'zai-org/VisionReward-Video'), ('detector_model', 'insightface')):
            p_kw = {'vlm_model': nc_val} if nc_key == 'model' else {nc_key: nc_val}
            with self.assertRaises(ValueError):
                cloud_tasks.validate_task_spec(
                    {'task': 'blooper-qc', 'input': 'cut.mp4', 'params': p_kw},
                    commercial_only=True,
                )

        # 4. Compiled remote script AST & required stages & zero rclone
        script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/test-blooper', [spec])
        ast.parse(script)
        for sym in (
            'def _run_blooper_qc(',
            'visual quality:',
            'FaceDetectorYN',
            'FaceRecognizerSF',
            'AutoModelForZeroShotObjectDetection',
            'vace_fix_suggestions.json',
            'cut_pairs.jpg',
            'suspect_crops.jpg',
        ):
            self.assertIn(sym, script)
        self.assertNotIn('rclone', script.lower())

        # 5. Smart upload 1280p/8fps proxy & no_preshrink honoring + dry-run + api schema
        with tempfile.TemporaryDirectory(prefix='oe-blooper-test-') as tmp:
            root = Path(tmp)
            big_vid = root / 'cut.mp4'
            big_vid.write_bytes(b'X' * (12 * 1024 * 1024))
            ref_img = root / 'ref.jpg'
            ref_img.write_bytes(b'IMG')
            shrink_dir = root / 'shrink'
            shrink_dir.mkdir()
            ff_cmds = []

            def _fake_ff(cmd, **_kw):
                ff_cmds.append(list(cmd))
                Path(cmd[-1]).write_bytes(b'P' * 1024)
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(cloud_runtime.shutil, 'which', return_value='ffmpeg.exe'), \
                 patch.object(cloud_runtime.subprocess, 'run', side_effect=_fake_ff):
                out_proxy, meta_proxy = cloud_runtime._prepare_smart_upload('blooper-qc', big_vid, {}, shrink_dir)
                self.assertEqual(out_proxy.suffix, '.mp4')
                self.assertIn('1280p/8fps', meta_proxy['mode'])
                self.assertTrue(any("scale='min(1280,iw)':-2:flags=lanczos" in c for c in ff_cmds))
                out_raw, meta_raw = cloud_runtime._prepare_smart_upload('blooper-qc', big_vid, {'no_preshrink': True}, shrink_dir)
                self.assertEqual(out_raw, big_vid)
                self.assertIsNone(meta_raw)

            eng = root / 'engine'
            eng.mkdir()
            extensions.save_settings(engine_dir=eng, compute_mode='cloud_thin', cloud_profile='l4-24g')
            fake_l1 = {'ready': True, 'colab_cli': 'colab.exe', 'rclone_cli': 'rclone.exe', 'rclone_remote': {'remote_name': 'gdrive'}, 'drive_workspace': {'path': str(root / 'drive')}}
            with patch.object(cloud_runtime, 'probe_layer1', return_value=fake_l1):
                dry = cloud_runtime.run_cloud_task(
                    task='blooper-qc',
                    input_path=str(big_vid),
                    params={'preset': 'ancient_china', 'reference_images': [str(ref_img)]},
                    dry_run=True,
                    engine_dir=eng,
                )
            self.assertEqual(dry['status'], 'dry_run')
            self.assertEqual(dry['task'], 'blooper-qc')
            self.assertEqual(dry['model_id'], 'Qwen/Qwen3-VL-8B-Instruct')

        tokens = api.arguments_from_params('cloud', {'subcommand': 'run', 'task': 'blooper-qc', 'dry_run': True})
        self.assertEqual(tokens, ['run', '--task', 'blooper-qc', '--dry-run'])

    def test_blooper_qc_vs2_score_parser_modes_and_cut_times(self):
        # 1. VideoScore2 score parsing across real Colab em-dash outputs and official format
        real_s1 = (
            "<think>\nGround-truth scores: Visual Quality 3; Text-to-Video Alignment 4; Physical Consistency 4.\n</think>\n\n"
            "(1) visual quality \u2013 clarity, smoothness, artifacts: 3\n"
            "(2) text-to-video alignment \u2013 fidelity to the prompt: 4\n"
            "(3) physical/common-sense consistency \u2013 naturalness and physics plausibility: 4"
        )
        real_s3 = (
            "<think>\nGround-truth scores: Visual Quality 3; Text-to-Video Alignment 4; Physical Consistency 3.\n</think>\n\n"
            "(1) visual quality \u2013 clarity, smoothness, artifacts: 3\n"
            "(2) text-to-video alignment \u2013 fidelity to the prompt: 4\n"
            "(3) physical/common-sense consistency \u2013 naturalness and physics plausibility: 3"
        )
        real_s4 = (
            "<think>\n...\n</think>\n\n"
            "(1) visual quality \u2013 clarity, smoothness, artifacts: 3\n"
            "(2) text-to-video alignment: 4\n"
            "(3) physical/common-sense consistency: 3"
        )
        official_fmt = "visual quality: 2; text-to-video alignment: 5, physical/common-sense consistency: 1"
        self.assertEqual(cloud_tasks.parse_videoscore2_scores(real_s1), (3, 4, 4))
        self.assertEqual(cloud_tasks.parse_videoscore2_scores(real_s3), (3, 4, 3))
        self.assertEqual(cloud_tasks.parse_videoscore2_scores(real_s4), (3, 4, 3))
        self.assertEqual(cloud_tasks.parse_videoscore2_scores(official_fmt), (2, 5, 1))

        # 2. Mode & cut_times validation
        raw_spec = cloud_tasks.validate_task_spec({
            'id': 'braw', 'task': 'blooper-qc', 'input': 'raw.mp4',
            'params': {'mode': 'raw_clip'},
        })
        self.assertEqual(raw_spec['params']['mode'], 'raw_clip')
        self.assertTrue(raw_spec['params']['single_shot'])
        self.assertEqual(raw_spec['params']['cut_times'], [])

        montage_spec = cloud_tasks.validate_task_spec({
            'id': 'bmont', 'task': 'blooper-qc', 'input': 'rough.mp4',
            'params': {'mode': 'commercial_montage', 'cut_times': [13.5, 3.2, 13.5]},
        })
        self.assertEqual(montage_spec['params']['mode'], 'commercial_montage')
        self.assertFalse(montage_spec['params']['single_shot'])
        self.assertEqual(montage_spec['params']['cut_times'], [3.2, 13.5])

        drama_spec = cloud_tasks.validate_task_spec({
            'id': 'bdrama', 'task': 'blooper-qc', 'input': 'drama.mp4',
            'params': {'mode': 'continuity_drama'},
        })
        self.assertEqual(drama_spec['params']['mode'], 'continuity_drama')

        with self.assertRaises(ValueError):
            cloud_tasks.validate_task_spec({'task': 'blooper-qc', 'input': 'a.mp4', 'params': {'mode': 'invalid_mode'}})
        with self.assertRaises(ValueError):
            cloud_tasks.validate_task_spec({'task': 'blooper-qc', 'input': 'a.mp4', 'params': {'single_shot': True, 'cut_times': [2.0]}})
        with self.assertRaises(ValueError):
            cloud_tasks.validate_task_spec({'task': 'blooper-qc', 'input': 'a.mp4', 'params': {'mode': 'raw_clip', 'cut_times': [2.0]}})

        # 3. Remote script AST & anti-false-positive/mode tokens & zero rclone
        script = cloud_tasks.build_batch_remote_script('gdrive', 'scratch/test-opt', [montage_spec])
        ast.parse(script)
        for tok in ('def _parse_vs2_scores(', 'CANDIDATES ONLY', 'cut_source', 'cross_shot_changes'):
            self.assertIn(tok, script)
        self.assertNotIn('rclone', script.lower())

    def test_hybrid_mode_escalates_legacy_lite_weights_to_colab(self):
        with tempfile.TemporaryDirectory(prefix='openedit-hybrid-full-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            src = root / 'clip.mp4'
            src.write_bytes(b'clip')
            out_dir = root / 'out_tx'
            extensions.save_settings(engine_dir=engine_dir, compute_mode='hybrid')

            legacy_whisper_path = str(root / 'models' / 'faster-whisper-base')
            full_whisper_path = str(root / 'models' / 'faster-whisper-large-v3-turbo')

            def _fake_batch(specs, *, out_dir, **_kw):
                tdir = Path(out_dir) / specs[0]['id']
                tdir.mkdir(parents=True, exist_ok=True)
                (tdir / 'transcript.json').write_text('{}', encoding='utf-8')
                return {'status': 'passed', 'out_dir': out_dir, 'batch_id': 'b-full', 'gpu': 'L4', 'tasks': specs, 'results': [{'model_id': 'whisper-large-v3', 'elapsed_sec': 1.0, 'outputs': ['transcript.json']}]}

            # 1. Legacy base model + Colab ready in hybrid mode -> auto-routes to Colab full-strength
            with patch.object(cloud_runtime.runtime_paths, 'discover_local_models', return_value={'whisper': {'available': True, 'path': legacy_whisper_path}}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_whisperx_python', return_value=None), \
                    patch.object(cloud_runtime, 'probe_layer1', return_value={'ready': True}), \
                    patch.object(cloud_runtime, 'run_cloud_batch', side_effect=_fake_batch):
                routed = cloud_runtime.maybe_route_to_cloud(
                    'transcribe', input_path=src, out_dir=out_dir, engine_dir=engine_dir,
                )
            self.assertIsNotNone(routed)
            self.assertEqual(routed['routed_to'], 'colab')

            # 2. Legacy base model + Colab NOT ready -> falls back cleanly to local without error
            with patch.object(cloud_runtime.runtime_paths, 'discover_local_models', return_value={'whisper': {'available': True, 'path': legacy_whisper_path}}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_whisperx_python', return_value=None), \
                    patch.object(cloud_runtime, 'probe_layer1', return_value={'ready': False}):
                fallback = cloud_runtime.maybe_route_to_cloud(
                    'transcribe', input_path=src, out_dir=root / 'out_fb', engine_dir=engine_dir,
                )
            self.assertIsNone(fallback)

            # 3. Full-strength local Whisper + hybrid mode -> stays local at zero cloud cost
            with patch.object(cloud_runtime.runtime_paths, 'discover_local_models', return_value={'whisper': {'available': True, 'path': full_whisper_path}}), \
                    patch.object(cloud_runtime.runtime_paths, 'discover_whisperx_python', return_value=None):
                stayed_local = cloud_runtime.maybe_route_to_cloud(
                    'transcribe', input_path=src, out_dir=root / 'out_local', engine_dir=engine_dir,
                )
            self.assertIsNone(stayed_local)


if __name__ == '__main__':
    unittest.main()
