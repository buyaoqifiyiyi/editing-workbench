import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine import api
from openedit_engine.runtime.scripts import extensions

ALLOWED_PLUGIN_JSON_KEYS = {
    'name',
    'displayName',
    'version',
    'description',
    'logo',
    'suggestedPrompts',
    'author',
    'homepage',
    'repository',
    'disabled',
}


class ExtensionsTests(unittest.TestCase):
    def test_registry_and_templates_follow_antigravity_schema(self):
        registry = extensions.load_registry()
        ids = [item['id'] for item in registry['extensions']]
        self.assertEqual(ids, ['gflow', 'colab', 'libtv', 'hyperframes', 'motion', 'modeling'])
        for entry in registry['extensions']:
            tpl = api.RUNTIME / entry['template_dir']
            manifest_path = tpl / 'plugin.json'
            self.assertTrue(manifest_path.is_file(), entry['id'])
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            self.assertTrue(set(manifest).issubset(ALLOWED_PLUGIN_JSON_KEYS), entry['id'])
            self.assertFalse(Path(manifest['logo']).is_absolute())
            self.assertTrue((tpl / manifest['logo']).is_file(), entry['id'])
            self.assertEqual(len(manifest.get('suggestedPrompts', [])), 3)

    def test_install_core_plugin_excludes_projects_and_writes_cross_platform_mcp(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-core-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'

            res = extensions.install_core_plugin(
                plugins_dir=plugins_dir,
                python_exe=sys.executable,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
            )
            self.assertEqual(res['status'], 'installed')
            core_dir = plugins_dir / 'editing-workbench'
            manifest = json.loads((core_dir / 'plugin.json').read_text(encoding='utf-8'))
            self.assertTrue(set(manifest).issubset(ALLOWED_PLUGIN_JSON_KEYS))
            self.assertTrue((core_dir / manifest['logo']).is_file())
            self.assertTrue((core_dir / 'skills' / 'editing-workbench' / 'SKILL.md').is_file())
            self.assertFalse((core_dir / 'skills' / 'editing-workbench' / 'projects').exists())

            mcp_cfg = json.loads((core_dir / 'mcp_config.json').read_text(encoding='utf-8'))
            server = mcp_cfg['mcpServers']['openedit-engine']
            self.assertEqual(server['command'], str(Path(sys.executable).resolve()))
            self.assertEqual(server['args'], ['-m', 'openedit_engine.mcp_server'])
            self.assertEqual(server['env']['OPENEDIT_CRAFT_TOOLS_DIR'], str(tools_dir.resolve()))

            sidecar_dir = core_dir / 'sidecars' / 'workbench_ui'
            self.assertTrue((sidecar_dir / 'main.mjs').is_file())
            self.assertTrue((sidecar_dir / 'index.html').is_file())
            sidecar_cfg = json.loads((sidecar_dir / 'sidecar.json').read_text(encoding='utf-8'))
            self.assertTrue(sidecar_cfg['has_web_ui'])
            self.assertEqual(
                [v['entrypoint'] for v in sidecar_cfg['ui_config']['views']],
                ['SIDECAR_UI_ENTRYPOINT_AUX_PANE', 'SIDECAR_UI_ENTRYPOINT_SIDEBAR'],
            )
            self.assertEqual(sidecar_cfg['env']['OPENEDIT_PYTHON'], str(Path(sys.executable).resolve()))

            canvas_dir = core_dir / 'sidecars' / 'canvas_ui'
            self.assertTrue((canvas_dir / 'main.mjs').is_file())
            self.assertTrue((canvas_dir / 'index.html').is_file())
            canvas_cfg = json.loads((canvas_dir / 'sidecar.json').read_text(encoding='utf-8'))
            self.assertTrue(canvas_cfg['has_web_ui'])
            self.assertEqual(canvas_cfg['display_name'], '制片画布')
            self.assertEqual(
                [v['entrypoint'] for v in canvas_cfg['ui_config']['views']],
                ['SIDECAR_UI_ENTRYPOINT_AUX_PANE', 'SIDECAR_UI_ENTRYPOINT_SIDEBAR'],
            )
            self.assertEqual(canvas_cfg['env']['OPENEDIT_PYTHON'], str(Path(sys.executable).resolve()))

    def test_install_core_plugin_deduplicates_legacy_global_mcp(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-dedup-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            global_mcp = root / 'mcp_config.json'
            global_mcp.write_text(
                json.dumps({
                    'mcpServers': {
                        'openedit-engine': {
                            'command': sys.executable,
                            'args': ['-m', 'openedit_engine.mcp_server'],
                        },
                        'photocraft': {
                            'command': 'photocraft-cli',
                            'args': ['mcp'],
                        },
                    }
                }, indent=2),
                encoding='utf-8',
            )

            res = extensions.install_core_plugin(
                plugins_dir=plugins_dir,
                python_exe=sys.executable,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
            )
            self.assertEqual(res['status'], 'installed')
            self.assertEqual(res['deduplicated_global_mcp'], str(global_mcp.resolve()))

            updated = json.loads(global_mcp.read_text(encoding='utf-8'))
            self.assertNotIn('openedit-engine', updated['mcpServers'])
            self.assertIn('photocraft', updated['mcpServers'])

            plugin_mcp = json.loads((plugins_dir / 'editing-workbench' / 'mcp_config.json').read_text(encoding='utf-8'))
            self.assertIn('openedit-engine', plugin_mcp['mcpServers'])

    def test_install_list_uninstall_extensions_and_safety_guards(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-lifecycle-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'

            for ext_id in ('gflow', 'colab', 'libtv', 'hyperframes', 'motion', 'modeling'):
                res = extensions.install_extension(
                    ext_id,
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    skip_runtime=True,
                )
                self.assertEqual(res['status'], 'installed')

            state = extensions.list_state(
                plugins_dir=plugins_dir,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
                include_release=False,
            )
            self.assertTrue(all(item['installed'] and item['managed'] for item in state['extensions']))

            un_res = extensions.uninstall_extension('gflow', plugins_dir=plugins_dir)
            self.assertEqual(un_res['status'], 'uninstalled')
            self.assertFalse((plugins_dir / 'gflow-workbench').exists())

            with self.assertRaises(ValueError):
                extensions.uninstall_extension('../escape', plugins_dir=plugins_dir)

            unmanaged = plugins_dir / 'foreign'
            unmanaged.mkdir(parents=True)
            (plugins_dir / 'colab-workbench' / extensions.MANAGED_MARKER).unlink()
            with self.assertRaises(ValueError):
                extensions.uninstall_extension('colab', plugins_dir=plugins_dir)

    def test_motion_install_writes_cross_platform_mcp_when_app_present(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-motion-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            motion_app = root / 'openmotion-app'
            motion_app.mkdir()
            (motion_app / 'mcp.ts').write_text('// stub\n', encoding='utf-8')

            extensions.save_settings(engine_dir=engine_dir, proxy='http://127.0.0.1:7897', hf_mirror=True)
            res = extensions.install_extension(
                'motion',
                plugins_dir=plugins_dir,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
                skip_runtime=False,
                motion_app_dir=motion_app,
            )
            self.assertEqual(res['runtime']['status'], 'configured')
            mcp_cfg = json.loads((plugins_dir / 'motion-workbench' / 'mcp_config.json').read_text(encoding='utf-8'))
            srv = mcp_cfg['mcpServers']['motion']
            self.assertEqual(srv['command'], 'node')
            self.assertEqual(srv['args'], ['--experimental-strip-types', str((motion_app / 'mcp.ts').resolve())])
            self.assertEqual(srv['env']['HTTPS_PROXY'], 'http://127.0.0.1:7897')

    def test_save_settings_preserves_other_keys_and_validates_proxy(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-cfg-') as tmp:
            engine_dir = Path(tmp) / 'engine'
            engine_dir.mkdir()
            cfg = engine_dir / 'config.env'
            cfg.write_text('# header\nOPENEDIT_CUSTOM=keep_me\n', encoding='utf-8')

            saved = extensions.save_settings(
                engine_dir=engine_dir,
                proxy='http://127.0.0.1:7897',
                hf_mirror=True,
                compute_mode='cloud_thin',
                cloud_profile='l4-24g',
                commercial_only=True,
            )
            self.assertEqual(saved['proxy'], 'http://127.0.0.1:7897')
            self.assertTrue(saved['hf_mirror'])
            self.assertEqual(saved['compute_mode'], 'cloud_thin')
            self.assertEqual(saved['cloud_profile'], 'l4-24g')
            self.assertTrue(saved['commercial_only'])
            text = cfg.read_text(encoding='utf-8')
            self.assertIn('OPENEDIT_CUSTOM=keep_me', text)
            self.assertIn('GFLOW_CLI_BROWSER_PROXY=http://127.0.0.1:7897', text)
            self.assertIn('HF_ENDPOINT=https://hf-mirror.com', text)
            self.assertIn('OPENEDIT_COMPUTE_MODE=cloud_thin', text)

            with self.assertRaises(ValueError):
                extensions.save_settings(engine_dir=engine_dir, compute_mode='invalid-mode')

            cleared = extensions.save_settings(engine_dir=engine_dir, proxy='', hf_mirror=False)
            self.assertEqual(cleared['proxy'], '')
            self.assertFalse(cleared['hf_mirror'])
            self.assertIn('OPENEDIT_CUSTOM=keep_me', cfg.read_text(encoding='utf-8'))

            with self.assertRaises(ValueError):
                extensions.save_settings(engine_dir=engine_dir, proxy='not a url')

    def test_list_state_includes_four_tiers_and_install_tier_delegates(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-tiers-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            state = extensions.list_state(
                plugins_dir=plugins_dir,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
                include_release=False,
            )
            self.assertEqual([t['id'] for t in state['tiers']], ['core', 'ai', 'full', 'gpu-heavy', 'cloud-gpu'])
            self.assertTrue(all(t['total_count'] >= 3 for t in state['tiers']))

            with patch.object(
                extensions.bootstrap_tools,
                'run_bootstrap',
                return_value={'status': 'passed', 'summary': {'installed': 1}},
            ) as mock_boot:
                res = extensions.install_tier(
                    'ai',
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    hf_mirror=True,
                    skip_pip=True,
                )
            self.assertEqual(res['status'], 'passed')
            self.assertEqual(res['tier'], 'ai')
            self.assertEqual(mock_boot.call_args.kwargs['tier'], 'ai')
            self.assertEqual(mock_boot.call_args.kwargs['hf_endpoint'], 'https://hf-mirror.com')

    def test_pinned_addon_versions_and_repo_anchored_workbench_update(self):
        registry = extensions.load_registry()
        by_id = {item['id']: item for item in registry['extensions']}
        self.assertEqual(by_id['gflow'].get('pinned_version'), '0.124.0')
        self.assertEqual(by_id['colab'].get('pinned_version'), '0.8.1')

        with patch('shutil.which', return_value='uv'), patch('subprocess.run') as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = ''
            mock_run.return_value.stderr = ''
            res = extensions._run_uv_tool_install('gflow-cli', {}, pinned_version='0.124.0')
        self.assertTrue(res['installed'])
        cmd = mock_run.call_args.args[0]
        self.assertEqual(cmd, ['uv', 'tool', 'install', '--force', 'gflow-cli==0.124.0'])

        with tempfile.TemporaryDirectory(prefix='openedit-ext-upd-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'

            with patch.object(extensions, '_is_editable_repo_checkout', return_value=True), \
                    patch('shutil.which', return_value='git'), \
                    patch('subprocess.run') as mock_dirty_git:
                mock_dirty_git.return_value.returncode = 0
                mock_dirty_git.return_value.stdout = '?? local-draft.txt\n'
                mock_dirty_git.return_value.stderr = ''
                dev_res = extensions.update_workbench(
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                )
            self.assertEqual(dev_res['status'], 'synced_dev')
            self.assertEqual(dev_res['reason'], 'dirty_worktree')
            self.assertEqual(mock_dirty_git.call_count, 1)
            self.assertIn('--untracked-files=all', mock_dirty_git.call_args.args[0])
            self.assertTrue((plugins_dir / 'editing-workbench' / 'plugin.json').is_file())

            clean_cmds = []

            def fake_clean_git_run(cmd, **_kwargs):
                clean_cmds.append(cmd)
                stdout = ''
                if 'rev-list' in cmd:
                    stdout = '0\n'
                elif 'rev-parse' in cmd:
                    stdout = 'a' * 40 + '\n'
                elif 'install-core-plugin' in cmd:
                    stdout = json.dumps({'status': 'installed', 'id': 'core', 'version': '1.3.3'})
                return type('Proc', (), {'returncode': 0, 'stdout': stdout, 'stderr': ''})()

            with patch.object(extensions, '_is_editable_repo_checkout', return_value=True), \
                    patch.object(extensions, '_clear_release_cache'), \
                    patch('shutil.which', return_value='git'), \
                    patch('subprocess.run', side_effect=fake_clean_git_run):
                git_res = extensions.update_workbench(
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    ref='v1.2.3',
                )
            self.assertEqual(git_res['status'], 'updated')
            self.assertEqual(git_res['source'], 'https://github.com/buyaoqifiyiyi/editing-workbench.git#refs/tags/v1.2.3')
            fetch_cmd = next(cmd for cmd in clean_cmds if 'fetch' in cmd)
            self.assertIn('--no-write-fetch-head', fetch_cmd)
            self.assertTrue(fetch_cmd[-1].startswith('refs/tags/v1.2.3:refs/openedit/update/'))
            self.assertTrue(any('update-ref' in cmd and '-d' in cmd for cmd in clean_cmds))
            merge_cmd = next(cmd for cmd in clean_cmds if 'merge' in cmd)
            self.assertIn('--ff-only', merge_cmd)
            self.assertIn('--no-overwrite-ignore', merge_cmd)
            self.assertEqual(merge_cmd[-1], 'a' * 40)
            self.assertTrue(any('install-core-plugin' in cmd for cmd in clean_cmds))

            with patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
                    patch.object(extensions, '_clear_release_cache'), \
                    patch('subprocess.run') as mock_pip:
                mock_pip.return_value.returncode = 0
                mock_pip.return_value.stdout = ''
                mock_pip.return_value.stderr = ''
                prod_res = extensions.update_workbench(
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    ref='v1.2.3',
                )
            self.assertEqual(prod_res['status'], 'updated')
            pip_cmd = mock_pip.call_args_list[0].args[0]
            self.assertIn('--force-reinstall', pip_cmd)
            self.assertIn('--no-deps', pip_cmd)
            self.assertIn('https://github.com/buyaoqifiyiyi/editing-workbench/archive/refs/tags/v1.2.3.zip', pip_cmd)
            self.assertIn('install-core-plugin', mock_pip.call_args_list[1].args[0])

    def test_workbench_install_ids_route_both_bridges(self):
        for item_id, ref, skip_pip in (
            ('release-v1_2_3', 'v1.2.3', False),
            ('release-1_2_3', '1.2.3', False),
            ('core', 'main', False),
            ('sync', 'main', True),
        ):
            with self.subTest(item_id=item_id), contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(extensions, 'update_workbench', return_value={'status': 'ok'}) as update:
                self.assertEqual(extensions.main(['install', '--kind', 'workbench', '--id', item_id]), 0)
                self.assertEqual(update.call_args.kwargs['ref'], ref)
                self.assertEqual(update.call_args.kwargs['skip_pip'], skip_pip)

        with contextlib.redirect_stdout(io.StringIO()), patch.object(extensions, 'update_workbench') as update:
            self.assertEqual(extensions.main(['install', '--kind', 'workbench', '--id', 'release-bad']), 1)
            update.assert_not_called()

    def test_git_update_rechecks_worktree_after_fetch(self):
        results = ('', '', 'a' * 40, '', '0', ' M local-edit.txt')
        with patch('shutil.which', return_value='git'), patch(
            'subprocess.run',
            side_effect=[subprocess.CompletedProcess([], 0, output, '') for output in results],
        ) as run:
            result = extensions._try_update_editable_git_checkout(Path.cwd(), 'owner/repo', 'refs/tags/v1.2.3', {})
        self.assertEqual(result['reason'], 'dirty_worktree')
        self.assertEqual(run.call_count, len(results))
        self.assertIn('status', run.call_args.args[0])

    def test_motion_auto_installs_from_npm_payload_tarball(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-npm-motion-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'

            # Build a realistic @openmotion/app payload tar.gz + release-npm.json
            src_app = root / 'src_app'
            src_app.mkdir()
            (src_app / 'mcp.ts').write_text('// openmotion mcp\n', encoding='utf-8')
            (src_app / 'package.json').write_text(
                json.dumps({'name': 'codex-motion-plugin', 'version': '0.6.4-test.6'}),
                encoding='utf-8',
            )
            (src_app / 'package-lock.json').write_text('{}', encoding='utf-8')

            tar_buf = root / 'openmotion-application-0.6.4-test.6.tar.gz'
            with tarfile.open(tar_buf, 'w:gz') as tf:
                for fn in ('mcp.ts', 'package.json', 'package-lock.json'):
                    tf.add(src_app / fn, arcname=f'./{fn}')
            tar_sha = hashlib.sha256(tar_buf.read_bytes()).hexdigest()

            def fake_subprocess_run(cmd, **kwargs):
                cwd = Path(kwargs.get('cwd') or root)
                if 'install' in cmd:
                    payload_dir = cwd / 'node_modules' / '@openmotion' / 'app' / 'payload'
                    payload_dir.mkdir(parents=True, exist_ok=True)
                    (payload_dir / tar_buf.name).write_bytes(tar_buf.read_bytes())
                    (payload_dir / 'release-npm.json').write_text(
                        json.dumps({'version': '0.6.4-test.6', 'application': {'sha256': tar_sha}}),
                        encoding='utf-8',
                    )
                elif 'ci' in cmd:
                    (cwd / 'node_modules').mkdir(exist_ok=True)
                proc = type('Proc', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()
                return proc

            with patch.object(extensions, '_discover_openmotion_dir', return_value=None), \
                    patch.object(extensions, '_node_version_info', return_value=('node', 'v22.23.4')), \
                    patch.object(extensions, '_resolve_npm_bin', return_value='npm'), \
                    patch('subprocess.run', side_effect=fake_subprocess_run):
                res = extensions.install_extension(
                    'motion',
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    skip_runtime=False,
                )

            self.assertEqual(res['status'], 'installed')
            self.assertTrue(res['runtime']['installed'])
            installed_app = (tools_dir / 'openmotion-app').resolve()
            self.assertTrue((installed_app / 'mcp.ts').is_file())
            mcp_cfg = json.loads((plugins_dir / 'motion-workbench' / 'mcp_config.json').read_text(encoding='utf-8'))
            self.assertEqual(
                mcp_cfg['mcpServers']['motion']['args'],
                ['--experimental-strip-types', str((installed_app / 'mcp.ts').resolve())],
            )

            with patch.object(extensions, '_discover_openmotion_dir', return_value=None), \
                    patch.object(extensions, '_node_version_info', return_value=(None, None)), \
                    patch.object(extensions, '_resolve_npm_bin', return_value=None):
                with self.assertRaisesRegex(RuntimeError, 'Node.js >= 22.18'):
                    extensions.install_extension(
                        'motion',
                        plugins_dir=plugins_dir,
                        tools_dir=tools_dir / 'empty',
                        engine_dir=engine_dir,
                        skip_runtime=False,
                    )

    def test_probe_gflow_local_profiles_and_colab_whoami_parser(self):
        parsed = extensions._parse_colab_whoami(
            'Auth provider: oauth2\nEmail: demo@example.com\nExpires in: 58m\n'
        )
        self.assertEqual(parsed, {'email': 'demo@example.com', 'auth_provider': 'oauth2', 'expires_in': '58m'})

        with tempfile.TemporaryDirectory(prefix='openedit-ext-gflow-local-') as tmp:
            gdir = Path(tmp)
            (gdir / 'config.toml').write_text('default_profile = "ultra"\n', encoding='utf-8')
            p1 = gdir / 'profile_ultra' / 'Default'
            (p1 / 'Network').mkdir(parents=True)
            (p1 / 'Preferences').write_text(
                json.dumps({'account_info': [{'email': 'ultra@example.com'}]}),
                encoding='utf-8',
            )
            (p1 / 'Network' / 'Cookies').write_bytes(b'sqlite-cookie-stub')

            p2 = gdir / 'profile_alt' / 'Default'
            p2.mkdir(parents=True)
            (p2 / 'Preferences').write_text(
                json.dumps({'account_info': [{'email': 'alt@example.com'}]}),
                encoding='utf-8',
            )

            default_prof, profiles = extensions._probe_gflow_local_profiles(gdir)
            self.assertEqual(default_prof, 'ultra')
            self.assertEqual([p['profile'] for p in profiles], ['alt', 'ultra'])
            by_prof = {p['profile']: p for p in profiles}
            self.assertTrue(by_prof['ultra']['is_default'])
            self.assertTrue(by_prof['ultra']['cookies_present'])
            self.assertEqual(by_prof['ultra']['email'], 'ultra@example.com')
            self.assertFalse(by_prof['alt']['cookies_present'])
            self.assertEqual(by_prof['alt']['status'], 'needs_login')

    def test_probe_accounts_live_refresh_writes_secret_free_cache_and_handles_locks(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-acct-') as tmp:
            root = Path(tmp)
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            plugins_dir = root / 'plugins'
            gdir = root / 'gflow-data'
            (gdir / 'profile_ultra' / 'Default' / 'Network').mkdir(parents=True)
            (gdir / 'config.toml').write_text('default_profile = "ultra"\n', encoding='utf-8')
            (gdir / 'profile_ultra' / 'Default' / 'Preferences').write_text(
                json.dumps({'account_info': [{'email': 'user@example.com'}]}),
                encoding='utf-8',
            )
            (gdir / 'profile_ultra' / 'Default' / 'Network' / 'Cookies').write_bytes(b'cookies')

            fake_live = {
                'checked_at': '2026-12-14T03:00:00Z',
                'cached': False,
                'colab_ok': True,
                'balance': 2718.47,
                'usage_rate_per_hr': 0.0,
                'active_assignments': 0,
                'colab_error': None,
                'rclone_ok': True,
                'drive_total_bytes': 32985348833280,
                'drive_used_bytes': 499373152,
                'drive_free_bytes': 32984843340403,
                'rclone_error': None,
            }

            def fake_run(cmd, **_kwargs):
                joined = ' '.join(str(x) for x in cmd)
                if 'whoami' in joined:
                    return type('Proc', (), {
                        'returncode': 0,
                        'stdout': 'Auth provider: oauth2\nEmail: user@example.com\nExpires in: 59m\n',
                        'stderr': '',
                    })()
                if '--version' in joined:
                    return type('Proc', (), {'returncode': 0, 'stdout': 'gflow, version 0.118.0\n', 'stderr': ''})()
                if 'credits' in joined:
                    return type('Proc', (), {
                        'returncode': 0,
                        'stdout': json.dumps({
                            'status': 'ok',
                            'total_credits': 24658,
                            'profiles': [
                                {'profile': 'ultra', 'is_default': True, 'email': 'user@example.com', 'authenticated': True, 'credits': 24296, 'status': 'ok'},
                                {'profile': 'alt', 'is_default': False, 'email': 'alt@example.com', 'authenticated': True, 'credits': 362, 'status': 'ok'},
                            ],
                        }),
                        'stderr': '',
                    })()
                return type('Proc', (), {'returncode': 1, 'stdout': '', 'stderr': 'unexpected'})()

            with patch.object(extensions.runtime_paths, 'discover_colab_cli', return_value=Path('colab')), \
                    patch.object(extensions.runtime_paths, 'discover_gflow_cli', return_value=Path('gflow')), \
                    patch.object(extensions.cloud_runtime, 'probe_live', return_value=fake_live), \
                    patch.object(extensions, '_probe_libtv_live', return_value={
                        'gateway_ready': True, 'authenticated': False, 'expired': False,
                        'nickname': None, 'member_name': None, 'member_effective': None,
                        'service_version': '0.1.0', 'execution_admission': None, 'error': None,
                    }), \
                    patch('subprocess.run', side_effect=fake_run):
                refreshed = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='all',
                    gflow_data_dir=gdir,
                    plugins_dir=plugins_dir,
                    oauth_tokens_path=root / 'missing-oauth.json',
                )

            self.assertEqual(refreshed['colab']['email'], 'user@example.com')
            self.assertEqual(refreshed['colab']['balance'], 2718.47)
            self.assertEqual(refreshed['colab']['drive_total_bytes'], 32985348833280)
            self.assertEqual(refreshed['flow']['total_credits'], 24658)
            self.assertEqual(refreshed['flow']['cli_version'], '0.118.0')

            cache_file = engine_dir / extensions.ACCOUNTS_CACHE_FILE
            self.assertTrue(cache_file.is_file())
            cache_text = cache_file.read_text(encoding='utf-8')
            for forbidden in ('refresh_token', 'access_token', 'client_secret', 'cookie_value'):
                self.assertNotIn(forbidden, cache_text)

            with patch.object(extensions.workbench_release, 'fresh', return_value=True), \
                    patch.object(extensions.workbench_release, 'status', return_value={'status': 'up_to_date'}), \
                    patch.object(extensions.workbench_release, 'launch') as mock_launch, \
                    patch('subprocess.run', side_effect=AssertionError('should not run subprocess in default refresh=none')), \
                    patch.object(extensions, '_node_version_info', return_value=('node', 'v22.20.0')), \
                    patch.object(extensions.software_detection, 'detect_hardware', return_value={'nvidia': False, 'gpus': [], 'summary': '核显 / CPU 模式'}), \
                    patch.object(extensions.api, 'backends', return_value={'backends': []}):
                state = extensions.list_state(
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    include_release=True,
                    gflow_data_dir=gdir,
                )
            self.assertFalse(mock_launch.called)
            self.assertEqual(state['accounts']['colab']['balance'], 2718.47)
            self.assertEqual(state['accounts']['flow']['total_credits'], 24658)

            with patch.object(extensions.runtime_paths, 'discover_gflow_cli', return_value=Path('gflow')), \
                    patch('subprocess.run', side_effect=lambda *a, **k: type('P', (), {'returncode': 1, 'stdout': '', 'stderr': 'ProfileLockedError: active lease'})()):
                locked = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='flow',
                    gflow_data_dir=gdir,
                )
            self.assertIn('占用', locked['flow']['error'])
            self.assertEqual(locked['flow']['total_credits'], 24658)

    def test_list_state_release_check_is_non_blocking_and_built_html_has_hydration(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-nonblock-') as tmp:
            root = Path(tmp)
            mock_proc = unittest.mock.MagicMock()
            with patch.object(extensions.workbench_release, 'status', return_value={'status': 'not_checked'}), \
                    patch.object(extensions.workbench_release, 'fresh', return_value=False), \
                    patch.object(extensions.workbench_release, 'launch', return_value=mock_proc) as mock_launch, \
                    patch.object(extensions, '_node_version_info', return_value=('node', 'v22.20.0')), \
                    patch.object(extensions.api, 'backends', return_value={'backends': []}):
                state = extensions.list_state(
                    plugins_dir=root / 'plugins',
                    tools_dir=root / 'tools',
                    engine_dir=root / 'engine',
                    include_release=True,
                )
            mock_launch.assert_called_once()
            mock_proc.wait.assert_not_called()
            self.assertIn('accounts', state)

        sidecar_html = (api.RUNTIME / 'plugins' / 'editing-workbench' / 'sidecars' / 'workbench_ui' / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<!--__INITIAL_STATE__-->', sidecar_html)
        self.assertIn('OpenEdit 视频工作台', sidecar_html)
        self.assertIn('/api/cloud/bootstrap', sidecar_html)
        self.assertIn('/api/cloud/cache-clean', sidecar_html)
        self.assertIn('/api/release/check', sidecar_html)
        self.assertIn('/api/open-url', sidecar_html)
        self.assertIn('/api/auth/login', sidecar_html)
        self.assertIn('https://www.liblib.tv/', sidecar_html)
        self.assertIn('https://colab.research.google.com/', sidecar_html)
        self.assertIn('https://flow.google.com/', sidecar_html)
        self.assertIn('onboard-strip', sidecar_html)
        self.assertIn('onboard-steps', sidecar_html)
        self.assertIn('ver-card', sidecar_html)
        self.assertIn('hw-rec-card', sidecar_html)
        self.assertIn('guide-details', sidecar_html)
        self.assertIn('copy-cmd-btn', sidecar_html)

        repo_root = Path(__file__).resolve().parents[1]
        if (repo_root / 'bootstrap' / 'install.ps1').is_file():
            self.assertIn('-PluginOnly', (repo_root / 'bootstrap' / 'install.ps1').read_text(encoding='utf-8'))
            self.assertIn('--plugin-only', (repo_root / 'bootstrap' / 'install.sh').read_text(encoding='utf-8'))

    def test_purge_local_ai_keeps_active_core_and_cleans_heavy_packs(self):
        with tempfile.TemporaryDirectory(prefix='openedit-purge-test-') as tmp:
            root = Path(tmp)
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            (tools_dir / 'filmcraft-0.21.0').mkdir(parents=True)
            (tools_dir / 'filmcraft-0.21.0' / 'old.bin').write_bytes(b'12345')
            (tools_dir / 'filmcraft-0.21.1').mkdir(parents=True)
            (tools_dir / 'filmcraft-0.21.1' / 'filmcraft-cli.exe').write_bytes(b'core')
            (tools_dir / 'effectcraft-0.26.0').mkdir(parents=True)
            (tools_dir / 'effectcraft-0.26.0' / 'effectcraft-cli.exe').write_bytes(b'ec')
            (tools_dir / 'rclone-v1').mkdir(parents=True)
            (tools_dir / 'rclone-v1' / 'rclone.exe').write_bytes(b'rc')
            (tools_dir / 'hyperframes').mkdir(parents=True)
            (tools_dir / 'hyperframes' / 'hf.txt').write_bytes(b'hf')
            for heavy in ('rife-ncnn-vulkan', 'models', 'vendors', 'venvs', 'deepfilternet'):
                d = tools_dir / heavy
                d.mkdir(parents=True)
                (d / 'blob.bin').write_bytes(b'x' * 100)
            (engine_dir / 'optional' / 'pyscenedetect-0.7.4').mkdir(parents=True)
            (engine_dir / 'optional' / 'pyscenedetect-0.7.4' / 'mod.py').write_bytes(b'py')
            (engine_dir / 'config.env').write_text('OPENEDIT_COMPUTE_MODE=cloud_thin\n', encoding='utf-8')

            dry = extensions.purge_local_ai(tools_dir=tools_dir, engine_dir=engine_dir, dry_run=True)
            self.assertEqual(dry['status'], 'dry_run')
            self.assertTrue((tools_dir / 'rife-ncnn-vulkan').exists())

            res = extensions.purge_local_ai(tools_dir=tools_dir, engine_dir=engine_dir, dry_run=False)
            self.assertEqual(res['status'], 'cleaned')
            self.assertEqual(res['freed_bytes'], 505)
            for heavy in ('rife-ncnn-vulkan', 'models', 'vendors', 'venvs', 'deepfilternet', 'filmcraft-0.21.0'):
                self.assertFalse((tools_dir / heavy).exists())
            self.assertTrue((engine_dir / 'optional' / 'pyscenedetect-0.7.4').exists())
            self.assertTrue((tools_dir / 'filmcraft-0.21.1' / 'filmcraft-cli.exe').is_file())
            self.assertTrue((tools_dir / 'effectcraft-0.26.0' / 'effectcraft-cli.exe').is_file())
            self.assertTrue((tools_dir / 'rclone-v1' / 'rclone.exe').is_file())
            self.assertTrue((tools_dir / 'hyperframes' / 'hf.txt').is_file())
            self.assertTrue((engine_dir / 'config.env').is_file())

            res_full = extensions.purge_local_ai(tools_dir=tools_dir, engine_dir=engine_dir, include_full=True, dry_run=False)
            self.assertEqual(res_full['status'], 'cleaned')
            self.assertFalse((engine_dir / 'optional' / 'pyscenedetect-0.7.4').exists())
            self.assertFalse((tools_dir / 'hyperframes').exists())

    def test_recommend_setup_covers_all_hardware_tiers_and_list_state(self):
        cases = [
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': False, 'ram_gb': 16.0, 'disk_free_gb': 4.5}, False, 'constrained', 'core', 'local', False),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': False, 'ram_gb': 16.0, 'disk_free_gb': 4.5}, True, 'constrained', 'cloud-gpu', 'cloud_thin', False),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': False, 'ram_gb': 8.0, 'disk_free_gb': 50.0}, False, 'constrained', 'core', 'local', False),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': False, 'ram_gb': 8.0, 'disk_free_gb': 50.0}, True, 'constrained', 'cloud-gpu', 'cloud_thin', False),
            ({'nvidia': True, 'vram_gb': 8.0, 'apple_silicon': False, 'ram_gb': 32.0, 'disk_free_gb': 40.0}, False, 'high_gpu', 'gpu-heavy', 'local', True),
            ({'nvidia': True, 'vram_gb': 8.0, 'apple_silicon': False, 'ram_gb': 32.0, 'disk_free_gb': 40.0}, True, 'high_gpu', 'gpu-heavy', 'hybrid', True),
            ({'nvidia': True, 'vram_gb': 6.0, 'apple_silicon': False, 'ram_gb': 16.0, 'disk_free_gb': 15.0}, False, 'mid_gpu', 'full', 'local', True),
            ({'nvidia': True, 'vram_gb': 6.0, 'apple_silicon': False, 'ram_gb': 16.0, 'disk_free_gb': 15.0}, True, 'mid_gpu', 'full', 'hybrid', True),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': True, 'ram_gb': 16.0, 'disk_free_gb': 20.0}, False, 'apple_silicon', 'full', 'local', False),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': True, 'ram_gb': 16.0, 'disk_free_gb': 20.0}, True, 'apple_silicon', 'full', 'hybrid', False),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': False, 'ram_gb': 16.0, 'disk_free_gb': 30.0}, False, 'light_local', 'ai', 'local', False),
            ({'nvidia': False, 'vram_gb': None, 'apple_silicon': False, 'ram_gb': 16.0, 'disk_free_gb': 30.0}, True, 'light_local', 'cloud-gpu', 'cloud_thin', False),
        ]
        for hw, cloud_ready, exp_class, exp_tier, exp_mode, exp_gpu in cases:
            with self.subTest(hw_class=exp_class, cloud_ready=cloud_ready):
                rec = extensions.recommend_setup(hw, cloud_ready=cloud_ready)
                self.assertEqual(rec['hardware_class'], exp_class)
                self.assertEqual(rec['tier_id'], exp_tier)
                self.assertEqual(rec['compute_mode'], exp_mode)
                self.assertEqual(rec['use_gpu'], exp_gpu)
                self.assertEqual(rec['cloud_ready'], cloud_ready)

        rec_low_disk = extensions.recommend_setup(
            {'nvidia': True, 'vram_gb': 8.0, 'apple_silicon': False, 'ram_gb': 32.0, 'disk_free_gb': 12.0},
            cloud_ready=False,
        )
        self.assertEqual(rec_low_disk['tier_id'], 'full')
        self.assertEqual(rec_low_disk['compute_mode'], 'local')
        self.assertTrue(rec_low_disk['use_gpu'])
        self.assertIn('20 GB', rec_low_disk['reason'])

        with tempfile.TemporaryDirectory(prefix='openedit-ext-hw-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            (plugins_dir / 'editing-workbench').mkdir(parents=True)
            (plugins_dir / 'editing-workbench' / 'plugin.json').write_text('{"version": "1.4.0"}', encoding='utf-8')
            fake_hw = {
                'platform': 'win32',
                'arch': 'amd64',
                'cpu_count': 16,
                'nvidia': True,
                'apple_silicon': False,
                'gpus': ['RTX 4070, 12282 MiB, 560.0'],
                'gpu_name': 'RTX 4070',
                'vram_gb': 12.0,
                'ram_gb': 32.0,
                'disk_free_gb': 60.0,
                'disk_path': str(root),
                'summary': 'RTX 4070 (12.0 GB 显存) · 32 GB 内存 · 剩余 60.0 GB',
            }
            with patch.object(extensions.software_detection, 'detect_hardware', return_value=fake_hw):
                st = extensions.list_state(
                    plugins_dir=plugins_dir,
                    tools_dir=root / 'tools',
                    engine_dir=root / 'engine',
                    include_release=False,
                )
            self.assertEqual(st['hardware'], fake_hw)
            self.assertEqual(st['recommendation']['tier_id'], 'gpu-heavy')
            self.assertEqual(st['core']['plugin_version'], '1.4.0')
            self.assertIn('editable_checkout', st['core'])
            self.assertIn('releases_url', st['core'])
            rec_tiers = [t['id'] for t in st['tiers'] if t.get('recommended')]
            self.assertEqual(rec_tiers, [st['recommendation']['tier_id']])

    def test_check_release_and_non_editable_auto_gpu_install_tier(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-rel-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            (plugins_dir / 'editing-workbench').mkdir(parents=True)
            (plugins_dir / 'editing-workbench' / 'plugin.json').write_text('{"version": "1.4.0"}', encoding='utf-8')
            receipt = root / 'engine' / 'workbench-release.json'

            with patch.object(extensions.workbench_release, 'status_path', return_value=receipt), \
                    patch.object(extensions.workbench_release, 'check_release', return_value={
                        'status': 'update_available',
                        'latest_tag': 'v1.5.0',
                        'url': 'https://github.com/buyaoqifiyiyi/editing-workbench/releases/tag/v1.5.0',
                    }):
                res_ok = extensions.check_release(plugins_dir=plugins_dir)
            self.assertEqual(res_ok['status'], 'update_available')
            self.assertEqual(res_ok['latest_tag'], 'v1.5.0')
            self.assertEqual(res_ok['plugin_version'], '1.4.0')
            self.assertTrue(receipt.is_file())
            self.assertEqual(json.loads(receipt.read_text(encoding='utf-8'))['latest_tag'], 'v1.5.0')

            with patch.object(extensions.workbench_release, 'status_path', return_value=receipt), \
                    patch.object(extensions.workbench_release, 'check_release', side_effect=OSError('offline')):
                res_err = extensions.check_release(plugins_dir=plugins_dir)
            self.assertEqual(res_err['status'], 'failed')
            self.assertIn('offline', res_err['error'])
            self.assertEqual(res_err['plugin_version'], '1.4.0')

            repo_pyproject = Path(extensions.__file__).resolve().parents[4] / 'pyproject.toml'
            orig_is_file = Path.is_file

            def fake_is_file(self_path):
                if self_path == repo_pyproject:
                    return False
                return orig_is_file(self_path)

            fake_requires = [
                'Pillow==13.0.0',
                'opentimelineio==0.18.1; extra == "all"',
                'onnxruntime-gpu[cuda,cudnn]>=1.31.0; extra == "gpu"',
            ]
            with patch.object(Path, 'is_file', fake_is_file), \
                    patch.object(extensions.importlib.util, 'find_spec', return_value=None), \
                    patch.object(extensions.importlib.metadata, 'requires', return_value=fake_requires), \
                    patch.object(extensions.bootstrap_tools, 'run_bootstrap', return_value={'status': 'passed'}), \
                    patch.object(extensions.software_detection, 'detect_gpu', return_value={'nvidia': True, 'gpus': ['RTX 4060, 8188 MiB, 560']}), \
                    patch('subprocess.run') as mock_run:
                mock_run.return_value.returncode = 0
                mock_run.return_value.stdout = ''
                mock_run.return_value.stderr = ''
                res_gpu = extensions.install_tier('ai', tools_dir=tools_dir, engine_dir=engine_dir, skip_pip=False)
            self.assertTrue(res_gpu['gpu'])
            self.assertTrue(res_gpu['pip']['gpu'])
            gpu_cmd = mock_run.call_args[0][0]
            self.assertNotIn('openedit-engine[all]', ' '.join(gpu_cmd))
            self.assertNotIn('openedit-engine[all,gpu]', ' '.join(gpu_cmd))
            self.assertIn('opentimelineio==0.18.1', gpu_cmd)
            self.assertIn('onnxruntime-gpu[cuda,cudnn]>=1.31.0', gpu_cmd)

            with patch.object(Path, 'is_file', fake_is_file), \
                    patch.object(extensions.importlib.util, 'find_spec', return_value=None), \
                    patch.object(extensions.importlib.metadata, 'requires', return_value=fake_requires), \
                    patch.object(extensions.bootstrap_tools, 'run_bootstrap', return_value={'status': 'passed'}), \
                    patch.object(extensions.software_detection, 'detect_gpu', return_value={'nvidia': False, 'gpus': []}), \
                    patch('subprocess.run') as mock_run:
                mock_run.return_value.returncode = 0
                mock_run.return_value.stdout = ''
                mock_run.return_value.stderr = ''
                res_cpu = extensions.install_tier('ai', tools_dir=tools_dir, engine_dir=engine_dir, skip_pip=False)
            self.assertFalse(res_cpu['gpu'])
            self.assertFalse(res_cpu['pip']['gpu'])
            cpu_cmd = mock_run.call_args[0][0]
            self.assertIn('opentimelineio==0.18.1', cpu_cmd)
            self.assertNotIn('onnxruntime-gpu[cuda,cudnn]>=1.31.0', cpu_cmd)

    def test_libtv_install_dedup_oauth_sse_probe_and_launch_login(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-libtv-') as tmp:
            root = Path(tmp)
            cfg_root = root / 'config'
            plug_dir = cfg_root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            plug_dir.mkdir(parents=True)

            # 1. Fresh install writes libtv-workbench/mcp_config.json when global config is absent
            res_fresh = extensions.install_extension(
                'libtv',
                plugins_dir=plug_dir,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
                skip_runtime=False,
            )
            self.assertEqual(res_fresh['status'], 'installed')
            self.assertFalse(res_fresh['runtime']['reused_global_mcp'])
            ltv_cfg_file = plug_dir / 'libtv-workbench' / 'mcp_config.json'
            self.assertTrue(ltv_cfg_file.is_file())
            self.assertEqual(json.loads(ltv_cfg_file.read_text(encoding='utf-8'))['mcpServers']['LibTV']['url'], extensions.LIBTV_MCP_URL)

            # 2. Global mcp_config.json with LibTV triggers deduplication on plugin reinstall
            global_mcp = cfg_root / 'mcp_config.json'
            global_mcp.write_text(json.dumps({'mcpServers': {'LibTV': {'url': extensions.LIBTV_MCP_URL}}}), encoding='utf-8')
            res_dedup = extensions.install_extension(
                'libtv',
                plugins_dir=plug_dir,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
                skip_runtime=False,
            )
            self.assertTrue(res_dedup['runtime']['reused_global_mcp'])
            self.assertFalse(ltv_cfg_file.exists())

            # 3. OAuth probe + SSE doctor response parsing without leaking secrets
            tok_path = root / 'mcp_oauth_tokens.json'
            tok_path.write_text(json.dumps({
                extensions.LIBTV_MCP_URL: {
                    'client_id': 'secret-client-id',
                    'token': {
                        'access_token': 'secret-libtv-access-token',
                        'refresh_token': 'secret-libtv-refresh-token',
                        'expiry': '2099-01-01T00:00:00.1234567+00:00',
                    },
                },
            }), encoding='utf-8')

            class _FakeHttpResp:
                def __init__(self, body_text, hdrs=None):
                    self._body = body_text.encode('utf-8')
                    self.headers = hdrs or {}

                def read(self):
                    return self._body

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            doctor_payload = {
                'status': 'ready',
                'serviceVersion': '0.1.0',
                'executionAdmission': {'canvasRun': True, 'agentStart': True, 'videoSelection': True},
                'identity': {
                    'userId': 13832801,
                    'nickname': '195****7517',
                    'activeAccountId': 8901374,
                    'accounts': {
                        'accounts': [{
                            'accountId': 8901374,
                            'isActive': True,
                            'memberAccount': {'memberName': '进阶版VIP 连续包月', 'effective': True},
                        }],
                    },
                },
            }
            sse_doctor = 'event: message\ndata: ' + json.dumps({
                'jsonrpc': '2.0',
                'id': 2,
                'result': {'content': [{'type': 'text', 'text': json.dumps(doctor_payload)}]},
            }, ensure_ascii=False) + '\n\n'

            def fake_urlopen(req, timeout=10):
                url = req.full_url
                if url == extensions.LIBTV_HEALTH_URL:
                    return _FakeHttpResp(json.dumps({'ready': True}))
                body = json.loads((req.data or b'{}').decode('utf-8'))
                if body.get('method') == 'initialize':
                    return _FakeHttpResp(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': {}}), {'Mcp-Session-Id': 'sid-1'})
                self.assertEqual(req.headers.get('Authorization'), 'Bearer secret-libtv-access-token')
                return _FakeHttpResp(sse_doctor)

            with patch('urllib.request.urlopen', side_effect=fake_urlopen):
                bundle = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='libtv',
                    plugins_dir=plug_dir,
                    oauth_tokens_path=tok_path,
                )

            ltv = bundle['libtv']
            self.assertTrue(ltv['configured'])
            self.assertEqual(ltv['config_source'], 'global')
            self.assertTrue(ltv['gateway_ready'])
            self.assertTrue(ltv['authenticated'])
            self.assertEqual(ltv['nickname'], '195****7517')
            self.assertEqual(ltv['member_name'], '进阶版VIP 连续包月')
            self.assertTrue(ltv['member_effective'])
            self.assertEqual(ltv['execution_admission'], {'canvasRun': True, 'agentStart': True, 'videoSelection': True})

            raw_cache = (engine_dir / extensions.ACCOUNTS_CACHE_FILE).read_text(encoding='utf-8')
            self.assertNotIn('secret-libtv-access-token', raw_cache)
            self.assertNotIn('secret-libtv-refresh-token', raw_cache)
            self.assertNotIn('secret-client-id', raw_cache)
            self.assertNotIn('secret-libtv-access-token', json.dumps(bundle, ensure_ascii=False))

            # 4. launch_login opens real authorization / interactive login pages for all 3 providers
            gdir = root / 'gflow-data'
            with patch.object(extensions, '_spawn_detached_cli') as mock_spawn:
                r_ltv = extensions.launch_login('libtv', tools_dir=tools_dir, engine_dir=engine_dir, oauth_tokens_path=tok_path)
            self.assertEqual(r_ltv['method'], 'mcp_oauth')
            self.assertEqual(r_ltv['status'], 'launched')
            ltv_cmd = mock_spawn.call_args.args[0]
            self.assertIn('oauth-login', ltv_cmd)
            self.assertIn('--provider', ltv_cmd)
            self.assertIn('libtv', ltv_cmd)
            self.assertTrue(mock_spawn.call_args.kwargs.get('gui'))

            fake_colab_py = root / 'colab-venv' / 'python.exe'
            fake_colab_py.parent.mkdir(parents=True, exist_ok=True)
            fake_colab_py.write_text('stub', encoding='utf-8')
            with patch.object(extensions, '_discover_cli_with_venv', return_value=Path('colab')), \
                    patch.object(extensions, '_discover_colab_python', return_value=fake_colab_py), \
                    patch.object(extensions, '_spawn_detached_cli') as mock_spawn:
                r_colab_oauth = extensions.launch_login('colab', tools_dir=tools_dir, engine_dir=engine_dir)
            self.assertEqual(r_colab_oauth['method'], 'oauth_browser')
            self.assertEqual(r_colab_oauth['status'], 'launched')
            self.assertEqual(mock_spawn.call_args.args[0][0], str(fake_colab_py))
            self.assertTrue(mock_spawn.call_args.kwargs.get('gui'))

            with patch.object(extensions, '_discover_cli_with_venv', return_value=None):
                r_colab_missing = extensions.launch_login('colab', tools_dir=tools_dir, engine_dir=engine_dir)
            self.assertEqual(r_colab_missing['status'], 'needs_install')
            self.assertFalse(r_colab_missing['opened'])

            with patch.object(extensions, '_discover_cli_with_venv', return_value=Path('gflow')), \
                    patch.object(extensions, '_spawn_detached_cli') as mock_spawn:
                r_flow_cli = extensions.launch_login('gflow-cli', tools_dir=tools_dir, engine_dir=engine_dir, gflow_data_dir=gdir)
            self.assertEqual(r_flow_cli['method'], 'cli_oauth')
            self.assertEqual(mock_spawn.call_args.args[0], ['gflow', 'auth', 'login', '--browser', 'chrome'])
            self.assertTrue(mock_spawn.call_args.kwargs.get('gui'))

            with patch.object(extensions, '_discover_cli_with_venv', return_value=None):
                r_flow_cli_missing = extensions.launch_login('gflow-cli', tools_dir=tools_dir, engine_dir=engine_dir, gflow_data_dir=gdir)
            self.assertEqual(r_flow_cli_missing['status'], 'needs_install')

            fake_ego = root / 'ego-bin' / ('ego.exe' if sys.platform == 'win32' else 'ego-lite')
            fake_ego.parent.mkdir(parents=True, exist_ok=True)
            fake_ego.write_text('stub', encoding='utf-8')
            with patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=fake_ego), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=None), \
                    patch.object(extensions, '_spawn_detached_cli') as mock_spawn:
                r_flow_ego = extensions.launch_login('gflow', tools_dir=tools_dir, engine_dir=engine_dir, ego_user_data_dir=root / 'ego-user')
            self.assertEqual(r_flow_ego['method'], 'ego_browser')
            expected_ego_cmd = ['open', '-a', str(fake_ego), extensions.FLOW_LOGIN_URL] if sys.platform == 'darwin' else [str(fake_ego), extensions.FLOW_LOGIN_URL]
            self.assertEqual(mock_spawn.call_args.args[0], expected_ego_cmd)
            self.assertTrue(mock_spawn.call_args.kwargs.get('gui'))

            with patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=None), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=None), \
                    patch.object(extensions.webbrowser, 'open', return_value=True) as mock_open:
                r_flow_web = extensions.launch_login('gflow', tools_dir=tools_dir, engine_dir=engine_dir, ego_user_data_dir=root / 'ego-user')
            self.assertEqual(r_flow_web['method'], 'browser')
            mock_open.assert_called_once_with(extensions.FLOW_LOGIN_URL, new=2)

    def test_flow_ego_probe_credit_preservation_and_login_modes(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-flow-ego-') as tmp:
            root = Path(tmp)
            fake_home = root / 'home'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            plug_dir = root / 'plugins'
            gdir = root / 'gflow-data'
            ego_app_dir = root / 'ego-app'
            ego_exe = ego_app_dir / 'ego.exe'
            (ego_app_dir / '0.9.1.0').mkdir(parents=True)
            (ego_app_dir / '0.9.2.1').mkdir(parents=True)
            ego_exe.write_bytes(b'MZ-stub')
            ego_cli = root / 'ego-browser'
            ego_cli.write_text('#!/bin/sh\n', encoding='utf-8')

            ego_ud = root / 'ego-user-data'
            (ego_ud / 'Profile 1' / 'Network').mkdir(parents=True)
            cookie_file = ego_ud / 'Profile 1' / 'Network' / 'Cookies'
            cookie_file.write_bytes(b'')

            # 1. Empty 0-byte Cookies does not mark session ready; folder version fallback works cleanly
            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=ego_cli), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=ego_exe):
                empty_probe = extensions._probe_ego_local(ego_ud)
            self.assertTrue(empty_probe['installed'])
            self.assertTrue(empty_probe['cli_installed'])
            self.assertEqual(empty_probe['version'], '0.9.2.1')
            self.assertFalse(empty_probe['cookies_present'])

            # 2. lite_running_version + non-empty Cookies without leaking bytes
            ver_file = fake_home / '.local' / 'share' / 'ego' / 'lite_running_version'
            ver_file.parent.mkdir(parents=True)
            ver_file.write_text('0.6.4.23\n', encoding='utf-8')
            cookie_file.write_bytes(b'secret-ego-cookie-sentinel')

            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=ego_cli), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=ego_exe), \
                    patch.object(extensions.runtime_paths, 'discover_gflow_cli', return_value=None):
                ego_only = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='flow',
                    gflow_data_dir=gdir,
                    ego_user_data_dir=ego_ud,
                    plugins_dir=plug_dir,
                )
            flow_ego = ego_only['flow']
            self.assertTrue(flow_ego['ego_installed'])
            self.assertEqual(flow_ego['ego_version'], '0.6.4.23')
            self.assertTrue(flow_ego['ego_cookies_present'])
            self.assertFalse(flow_ego['cli_installed'])
            self.assertIsNone(flow_ego['total_credits'])
            self.assertIsNone(flow_ego['error'])

            raw_cache = (engine_dir / extensions.ACCOUNTS_CACHE_FILE).read_text(encoding='utf-8')
            self.assertNotIn('secret-ego-cookie-sentinel', raw_cache)
            self.assertNotIn('secret-ego-cookie-sentinel', json.dumps(ego_only, ensure_ascii=False))

            # 3. Empty gflow profiles with total_credits=0 suppresses misleading "0 Credits"
            def fake_empty_gflow(cmd, **_kwargs):
                if '--version' in cmd:
                    return type('P', (), {'returncode': 0, 'stdout': 'gflow 0.118.0\n', 'stderr': ''})()
                return type('P', (), {'returncode': 0, 'stdout': json.dumps({'status': 'ok', 'total_credits': 0, 'profiles': []}), 'stderr': ''})()

            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=ego_cli), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=ego_exe), \
                    patch.object(extensions.runtime_paths, 'discover_gflow_cli', return_value=Path('gflow')), \
                    patch('subprocess.run', side_effect=fake_empty_gflow):
                unbound_cli = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='flow',
                    gflow_data_dir=gdir,
                    ego_user_data_dir=ego_ud,
                    plugins_dir=plug_dir,
                )
            self.assertIsNone(unbound_cli['flow']['total_credits'])
            self.assertIsNone(unbound_cli['flow']['error'])

            # 4. Real bound gflow profiles preserve multi-account total_credits alongside ego status
            def fake_multi_gflow(cmd, **_kwargs):
                if '--version' in cmd:
                    return type('P', (), {'returncode': 0, 'stdout': 'gflow 0.118.0\n', 'stderr': ''})()
                return type('P', (), {'returncode': 0, 'stdout': json.dumps({
                    'status': 'ok',
                    'total_credits': 25194,
                    'profiles': [
                        {'profile': 'default', 'is_default': True, 'email': 'a@example.com', 'authenticated': True, 'credits': 24164, 'status': 'ok'},
                        {'profile': 'alt', 'is_default': False, 'email': 'b@example.com', 'authenticated': True, 'credits': 1030, 'status': 'ok'},
                    ],
                }), 'stderr': ''})()

            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=ego_cli), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=ego_exe), \
                    patch.object(extensions.runtime_paths, 'discover_gflow_cli', return_value=Path('gflow')), \
                    patch('subprocess.run', side_effect=fake_multi_gflow):
                multi = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='flow',
                    gflow_data_dir=gdir,
                    ego_user_data_dir=ego_ud,
                    plugins_dir=plug_dir,
                )
            self.assertTrue(multi['flow']['ego_installed'])
            self.assertEqual(multi['flow']['total_credits'], 25194)
            self.assertEqual(len(multi['flow']['profiles']), 2)

            # 5. Built UI HTML includes ego download and Chrome import hints
            panel_html = (api.RUNTIME / 'ui' / 'workbench_panel.html').read_text(encoding='utf-8')
            sidecar_html = (api.RUNTIME / 'plugins' / 'editing-workbench' / 'sidecars' / 'workbench_ui' / 'index.html').read_text(encoding='utf-8')
            for html_text in (panel_html, sidecar_html):
                self.assertIn('https://lite.ego.app/', html_text)
                self.assertIn('ego-browser import --browser chrome', html_text)
                self.assertIn('gflow-cli', html_text)

    def test_ego_custom_sites_settings_open_in_ego_and_list_state(self):
        with tempfile.TemporaryDirectory(prefix='openedit-ext-ego-web-') as tmp:
            root = Path(tmp)
            fake_home = root / 'home'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            plug_dir = root / 'plugins'
            engine_dir.mkdir(parents=True)
            cfg_path = engine_dir / 'config.env'
            cfg_path.write_text('CUSTOM_KEEP=yes\n', encoding='utf-8')

            # 1. save_settings persists preferred + deduplicated custom sites while keeping other keys
            saved = extensions.save_settings(
                engine_dir,
                ego_ai_site='https://klingai.com/',
                ego_custom_sites=[
                    'https://www.midjourney.com/',
                    'https://lovart.ai/',
                    'https://www.midjourney.com/',
                ],
            )
            self.assertEqual(saved['ego_ai_site'], 'https://klingai.com/')
            self.assertEqual(saved['ego_custom_sites'], ['https://www.midjourney.com/', 'https://lovart.ai/'])
            self.assertIn('CUSTOM_KEEP=yes', cfg_path.read_text(encoding='utf-8'))

            for bad_url in (
                'http://insecure.example.com/',
                'javascript:alert(1)',
                'https://bad.example.com/with space',
                'https://bad.example.com/"quote',
                'https://bad.example.com/,comma',
            ):
                with self.assertRaises(ValueError):
                    extensions.save_settings(engine_dir, ego_ai_site=bad_url)
                with self.assertRaises(ValueError):
                    extensions.save_settings(engine_dir, ego_custom_sites=[bad_url])
                with self.assertRaises(ValueError):
                    extensions.open_in_ego(bad_url, tools_dir=tools_dir, engine_dir=engine_dir)

            # 2. open_in_ego launches ego lite when present and falls back when missing
            fake_ego = root / 'ego-app' / ('ego.exe' if sys.platform == 'win32' else 'ego-lite')
            fake_ego.parent.mkdir(parents=True, exist_ok=True)
            fake_ego.write_text('stub', encoding='utf-8')
            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=fake_ego), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=None), \
                    patch.object(extensions, '_spawn_detached_cli') as mock_spawn:
                res_ego = extensions.open_in_ego(
                    'https://jimeng.jianying.com/',
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    ego_user_data_dir=root / 'ego-ud',
                )
            self.assertEqual(res_ego['method'], 'ego_browser')
            expected_cmd = ['open', '-a', str(fake_ego), 'https://jimeng.jianying.com/'] if sys.platform == 'darwin' else [str(fake_ego), 'https://jimeng.jianying.com/']
            self.assertEqual(mock_spawn.call_args.args[0], expected_cmd)
            self.assertTrue(mock_spawn.call_args.kwargs.get('gui'))

            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=None), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=None), \
                    patch.object(extensions.webbrowser, 'open', return_value=True) as mock_open:
                res_web = extensions.open_in_ego(
                    'https://hailuoai.com/',
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    ego_user_data_dir=root / 'ego-ud',
                )
            self.assertEqual(res_web['method'], 'browser')
            mock_open.assert_called_once_with('https://hailuoai.com/', new=2)

            # 3. list_state surfaces ego_web presets, preferred_url, and custom_sites
            with patch('openedit_engine.runtime.scripts.extensions.Path.home', return_value=fake_home), \
                    patch.object(extensions.runtime_paths, 'discover_ego_app_exe', return_value=fake_ego), \
                    patch.object(extensions.runtime_paths, 'discover_ego_browser_cli', return_value=None), \
                    patch.object(extensions.workbench_release, 'fresh', return_value=True), \
                    patch.object(extensions.workbench_release, 'status', return_value={'status': 'up_to_date'}), \
                    patch.object(extensions, '_node_version_info', return_value=('node', 'v22.20.0')), \
                    patch.object(extensions.software_detection, 'detect_hardware', return_value={'nvidia': False, 'gpus': [], 'summary': '核显 / CPU 模式'}), \
                    patch.object(extensions.api, 'backends', return_value={'backends': []}):
                state = extensions.list_state(
                    plugins_dir=plug_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                    include_release=False,
                    ego_user_data_dir=root / 'ego-ud',
                )
            ego_web = state['ego_web']
            self.assertTrue(ego_web['installed'])
            self.assertEqual(ego_web['preferred_url'], 'https://klingai.com/')
            self.assertEqual(ego_web['custom_sites'], ['https://www.midjourney.com/', 'https://lovart.ai/'])
            self.assertEqual([p['id'] for p in ego_web['presets']], ['flow', 'jimeng', 'kling', 'hailuo', 'vidu', 'runway'])

            # Clearing settings removes both entries cleanly
            cleared = extensions.save_settings(engine_dir, ego_ai_site='', ego_custom_sites=[])
            self.assertEqual(cleared['ego_ai_site'], '')
            self.assertEqual(cleared['ego_custom_sites'], [])

            # 4. Built UI bundles & takeover protocol guides contain expected anchors
            panel_html = (api.RUNTIME / 'ui' / 'workbench_panel.html').read_text(encoding='utf-8')
            sidecar_html = (api.RUNTIME / 'plugins' / 'editing-workbench' / 'sidecars' / 'workbench_ui' / 'index.html').read_text(encoding='utf-8')
            self.assertIn('/api/ego/open', sidecar_html)
            for html_text in (panel_html, sidecar_html):
                self.assertIn('ego-strip', html_text)
                self.assertTrue(
                    'ego 网页 AI 接管' in html_text or 'ego \\u7F51\\u9875 AI \\u63A5\\u7BA1' in html_text
                )
                self.assertIn('jimeng.jianying.com', html_text)
                self.assertIn('klingai.com', html_text)
                self.assertIn('hailuoai.com', html_text)

            prod_guide = (api.RUNTIME / 'guides' / 'production.md').read_text(encoding='utf-8')
            self.assertIn('通用 `ego` 网页 AI 接管协议', prod_guide)
            repo_root = Path(__file__).resolve().parents[1]
            for skill_rel in (
                'src/openedit_engine/runtime/plugins/editing-workbench/skills/editing-workbench/SKILL.md',
                'adapters/skills/editing-workbench/SKILL.md',
            ):
                skill_path = repo_root / skill_rel
                if skill_path.is_file():
                    self.assertIn('通用 `ego` 网页 AI 接管协议', skill_path.read_text(encoding='utf-8'))

    def test_full_model_catalog_legacy_cleanup_doctor_and_ui_list(self):
        import numpy as np
        import open_engine
        import shot_search

        boot = extensions.bootstrap_tools
        self.assertIn('large-v3-turbo', boot.CATALOG_BY_ID['whisper']['files'][1]['repo'])
        self.assertEqual(boot.CATALOG_BY_ID['birefnet']['files'][0]['repo'], 'onnx-community/BiRefNet-ONNX')
        self.assertIn('siglip2-so400m', boot.CATALOG_BY_ID['siglip2']['files'][0]['repo'])

        with tempfile.TemporaryDirectory(prefix='openedit-ext-fullmodels-') as tmp:
            root = Path(tmp)
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'
            plug_dir = root / 'plugins'
            (tools_dir / 'models' / 'faster-whisper-base').mkdir(parents=True)
            (tools_dir / 'models' / 'faster-whisper-base' / 'model.bin').write_bytes(b'old-base')
            (tools_dir / 'models' / 'matting').mkdir(parents=True)
            (tools_dir / 'models' / 'matting' / 'birefnet_lite.onnx').write_bytes(b'old-lite')
            (tools_dir / 'models' / 'siglip2').mkdir(parents=True)
            (tools_dir / 'models' / 'siglip2' / 'tokenizer.json').write_text('{}', encoding='utf-8')

            self.assertFalse(boot.detect_component(boot.CATALOG_BY_ID['whisper'], tools_dir, engine_dir)[0])
            self.assertFalse(boot.detect_component(boot.CATALOG_BY_ID['birefnet'], tools_dir, engine_dir)[0])
            self.assertFalse(boot.detect_component(boot.CATALOG_BY_ID['siglip2'], tools_dir, engine_dir)[0])
            self.assertIsNotNone(boot.detect_legacy_component(boot.CATALOG_BY_ID['whisper'], tools_dir))
            self.assertIsNotNone(boot.detect_legacy_component(boot.CATALOG_BY_ID['birefnet'], tools_dir))
            self.assertIsNotNone(boot.detect_legacy_component(boot.CATALOG_BY_ID['siglip2'], tools_dir))

            fake_hw = {
                'platform': 'win32', 'arch': 'amd64', 'cpu_count': 16,
                'nvidia': True, 'apple_silicon': False, 'gpus': ['RTX 3060, 6144 MiB'],
                'gpu_name': 'RTX 3060', 'vram_gb': 6.0, 'ram_gb': 16.0, 'disk_free_gb': 80.0,
                'summary': 'RTX 3060 (6.0 GB) · 16 GB',
            }
            with patch.object(extensions.software_detection, 'detect_hardware', return_value=fake_hw):
                st = extensions.list_state(
                    plugins_dir=plug_dir, tools_dir=tools_dir, engine_dir=engine_dir, include_release=False,
                )
            by_comp = {c['id']: c for c in st['components']}
            self.assertTrue(by_comp['whisper']['legacy_present'])
            self.assertEqual(by_comp['whisper']['fit_status'], 'ok')
            self.assertEqual(by_comp['matanyone2']['fit_status'], 'tight')
            self.assertTrue(by_comp['birefnet']['display_name'])
            self.assertTrue(by_comp['birefnet']['hw_req'])
            self.assertTrue(by_comp['birefnet']['plain_func'])
            self.assertFalse(by_comp['torch_worker']['user_facing'])
            self.assertTrue(len(st['cloud_exclusive_models']) >= 5)

            # Installing full birefnet cleans up legacy lite file
            def fake_dl(url, dest, expected_sha256=None, timeout=120, **_kwargs):
                p = Path(dest)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b'full-model')
                return {'path': str(p), 'bytes': 10, 'sha256': 'stub'}

            with patch.object(boot, 'download_file', side_effect=fake_dl):
                res_bf = boot._install_files(boot.CATALOG_BY_ID['birefnet'], tools_dir, boot.DEFAULT_HF_ENDPOINT)
            self.assertIn('cleaned_legacy', res_bf)
            self.assertFalse((tools_dir / 'models' / 'matting' / 'birefnet_lite.onnx').exists())
            self.assertTrue(boot.detect_component(boot.CATALOG_BY_ID['birefnet'], tools_dir, engine_dir)[0])

            # install_component includes auto_deps
            with patch.object(extensions.bootstrap_tools, 'run_bootstrap', return_value={'status': 'passed'}) as mock_boot:
                extensions.install_component('matanyone2', tools_dir=tools_dir, engine_dir=engine_dir)
            self.assertEqual(mock_boot.call_args.kwargs['only'], ['matanyone2_vendor', 'torch_worker', 'matanyone2'])

            # shot_search adapts dynamically to 384x384 float16
            captured = {}

            class _FakeInput:
                name = 'pixel_values'
                shape = [1, 3, 384, 384]
                type = 'tensor(float16)'

            class _FakeOutput:
                name = 'pooler_output'

            class _FakeSess:
                def get_inputs(self):
                    return [_FakeInput()]

                def get_outputs(self):
                    return [_FakeOutput()]

                def run(self, _names, feed):
                    captured['shape'] = feed['pixel_values'].shape
                    captured['dtype'] = feed['pixel_values'].dtype
                    return [np.ones((1, 8), dtype=np.float16)]

            vec = shot_search._siglip2_image_embedding(np.zeros((720, 1280, 3), dtype=np.uint8), _FakeSess())
            self.assertEqual(captured['shape'], (1, 3, 384, 384))
            self.assertEqual(captured['dtype'], np.float16)
            self.assertEqual(vec.shape, (8,))

            # doctor production_profile builds clear local alternatives when Colab absent
            prof = open_engine._build_production_profile(
                compute_mode='local',
                local_models={
                    'whisper': {'available': True, 'full_strength': False},
                    'matting': {'available': True, 'full_strength': True},
                    'siglip2': {'available': False, 'full_strength': False},
                },
                routing={'sam2': {'preferred': 'none'}},
                cloud_ready=False,
                hyperframes_ok=True,
                blender_ok=True,
                deepfilter_ok=True,
                rife_ok=True,
                sam2_ok=False,
                music_local_ok=False,
                core_ok=True,
            )
            self.assertEqual(prof['profile_id'], 'local_full')
            self.assertTrue(prof['legacy_lite_models'])
            caps = [item['capability'] for item in prof['unavailable_and_alternatives']]
            self.assertTrue(any('SeedVR2' in c for c in caps))
            self.assertTrue(any('ACE-Step' in c for c in caps))

            self.assertTrue(any('SeedVR2' in m['display_name'] for m in st['cloud_exclusive_models']))

            # Built HTML and guides include plain 3-column model selector & adaptive rule
            panel_html = (api.RUNTIME / 'ui' / 'workbench_panel.html').read_text(encoding='utf-8')
            sidecar_html = (api.RUNTIME / 'plugins' / 'editing-workbench' / 'sidecars' / 'workbench_ui' / 'index.html').read_text(encoding='utf-8')
            for html_text in (panel_html, sidecar_html):
                self.assertIn('model-table', html_text)
                self.assertIn('cloud_exclusive_models', html_text)
                self.assertIn('model-col-name', html_text)
                self.assertIn('job-progress-track', html_text)
                self.assertIn('job-log-wrap', html_text)
            self.assertIn('cancel_job', panel_html)
            self.assertIn('/api/job/cancel', sidecar_html)
            self.assertIn('production_profile', (api.RUNTIME / 'guides' / 'production.md').read_text(encoding='utf-8'))

    def test_libtv_oauth_pkce_worker_and_token_store_preservation(self):
        import base64
        import hashlib
        import http.server
        import threading
        import urllib.error
        from urllib.parse import parse_qs, urlparse
        import urllib.request

        captured = {}

        class _MockOAuthHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _fmt, *_args):
                return

            def do_GET(self):
                if self.path == '/.well-known/oauth-authorization-server':
                    base = f'http://127.0.0.1:{self.server.server_address[1]}'
                    body = json.dumps({
                        'authorization_endpoint': f'{base}/authorize',
                        'token_endpoint': f'{base}/token',
                        'registration_endpoint': f'{base}/register',
                        'scopes_supported': ['libtv:account:read', 'libtv:project:read'],
                    }).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or 0)
                raw = self.rfile.read(length).decode('utf-8')
                if self.path == '/register':
                    captured['register'] = json.loads(raw)
                    body = json.dumps({'client_id': 'dyn-client-123'}).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == '/token':
                    form = {k: v[0] for k, v in parse_qs(raw).items()}
                    captured['token'] = form
                    body = json.dumps({
                        'access_token': 'new-pkce-access-token',
                        'refresh_token': 'new-pkce-refresh-token',
                        'token_type': 'Bearer',
                        'expires_in': 3600,
                    }).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

        srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _MockOAuthHandler)
        srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
        srv_thread.start()
        try:
            base = f'http://127.0.0.1:{srv.server_address[1]}'
            with tempfile.TemporaryDirectory(prefix='openedit-libtv-pkce-') as tmp:
                root = Path(tmp)
                engine_dir = root / 'engine'
                tok_path = root / 'mcp_oauth_tokens.json'
                tok_path.write_text(json.dumps({
                    'https://other.example/mcp': {'client_id': 'keep-me', 'token': {'access_token': 'sibling-tok'}},
                }), encoding='utf-8')

                auth_seen = threading.Event()

                def fake_open(url, new=2):
                    captured['auth_url'] = url
                    auth_seen.set()
                    parsed = urlparse(url)
                    qs = parse_qs(parsed.query)
                    redir = qs['redirect_uri'][0]
                    good_state = qs['state'][0]
                    captured['challenge'] = qs['code_challenge'][0]
                    captured['method'] = qs['code_challenge_method'][0]

                    def _send_callbacks():
                        try:
                            urllib.request.urlopen(f'{redir}?code=bad&state=wrong-state', timeout=5)
                        except urllib.error.HTTPError as exc:
                            captured['csrf_status'] = exc.code
                        with urllib.request.urlopen(f'{redir}?code=ok-code-99&state={good_state}', timeout=5) as r:
                            captured['ok_status'] = r.status

                    threading.Thread(target=_send_callbacks, daemon=True).start()
                    return True

                with patch.object(extensions.webbrowser, 'open', side_effect=fake_open):
                    res = extensions.run_libtv_oauth_worker(
                        engine_dir=engine_dir,
                        oauth_tokens_path=tok_path,
                        timeout=15,
                        open_browser=True,
                        discovery_url=f'{base}/.well-known/oauth-authorization-server',
                    )
                self.assertTrue(auth_seen.is_set())
                self.assertEqual(res['status'], 'succeeded')
                self.assertEqual(captured['csrf_status'], 400)
                self.assertEqual(captured['ok_status'], 200)
                self.assertEqual(captured['method'], 'S256')
                verifier = captured['token']['code_verifier']
                expected_challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
                self.assertEqual(captured['challenge'], expected_challenge)

                saved = json.loads(tok_path.read_text(encoding='utf-8'))
                self.assertEqual(saved['https://other.example/mcp']['client_id'], 'keep-me')
                self.assertEqual(saved[extensions.LIBTV_MCP_URL]['client_id'], 'dyn-client-123')
                self.assertEqual(saved[extensions.LIBTV_MCP_URL]['token']['access_token'], 'new-pkce-access-token')
                self.assertEqual(saved[extensions.LIBTV_MCP_URL]['token']['refresh_token'], 'new-pkce-refresh-token')

                state_raw = (engine_dir / extensions.AUTH_LOGIN_STATE_FILE).read_text(encoding='utf-8')
                self.assertNotIn('new-pkce-access-token', state_raw)
                self.assertNotIn('new-pkce-refresh-token', state_raw)
                self.assertNotIn(verifier, state_raw)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_libtv_live_probe_auto_refreshes_expired_and_401_tokens(self):
        import io
        import urllib.error

        class _FakeResp:
            def __init__(self, body, headers=None):
                self._body = body.encode('utf-8')
                self.headers = headers or {}

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        with tempfile.TemporaryDirectory(prefix='openedit-libtv-refresh-') as tmp:
            root = Path(tmp)
            engine_dir = root / 'engine'
            tok_path = root / 'mcp_oauth_tokens.json'
            tok_path.write_text(json.dumps({
                'https://other.example/mcp': {'client_id': 'keep-sibling'},
                extensions.LIBTV_MCP_URL: {
                    'client_id': 'cid-1',
                    'token_url': 'https://mcp.liblib.tv/token',
                    'auth_style': 1,
                    'token': {
                        'access_token': 'expired-tok',
                        'refresh_token': 'refresh-1',
                        'token_type': 'Bearer',
                        'expiry': '2020-01-01T00:00:00+00:00',
                        'expires_in': 3600,
                    },
                },
            }), encoding='utf-8')

            calls = []

            def fake_urlopen(req, _settings, timeout=10):
                url = req.full_url
                calls.append((url, req.get_header('Authorization')))
                if url == extensions.LIBTV_HEALTH_URL:
                    return _FakeResp(json.dumps({'ready': True}))
                if url == 'https://mcp.liblib.tv/token':
                    return _FakeResp(json.dumps({
                        'access_token': 'fresh-tok-2',
                        'refresh_token': 'refresh-2',
                        'token_type': 'Bearer',
                        'expires_in': 3600,
                    }))
                if url == extensions.LIBTV_MCP_URL:
                    payload = json.loads(req.data.decode('utf-8'))
                    if payload['method'] == 'initialize':
                        return _FakeResp('data: {"jsonrpc":"2.0","id":1,"result":{}}\n', {'Mcp-Session-Id': 'sid-1'})
                    return _FakeResp(json.dumps({
                        'jsonrpc': '2.0',
                        'id': 2,
                        'result': {
                            'structuredContent': {
                                'serviceVersion': '2.0',
                                'identity': {'nickname': '195****', 'activeAccountId': 1, 'accounts': {'accounts': [{'accountId': 1, 'isActive': True, 'memberAccount': {'memberName': '进阶版VIP', 'effective': True}}]}},
                            }
                        },
                    }))
                raise AssertionError(url)

            with patch.object(extensions, '_open_libtv_request', side_effect=fake_urlopen):
                acct = extensions.probe_accounts(engine_dir=engine_dir, refresh='libtv', oauth_tokens_path=tok_path)
            self.assertTrue(acct['libtv']['authenticated'])
            self.assertFalse(acct['libtv']['expired'])
            self.assertEqual(acct['libtv']['member_name'], '进阶版VIP')
            self.assertTrue(any(u == 'https://mcp.liblib.tv/token' for u, _ in calls))
            saved = json.loads(tok_path.read_text(encoding='utf-8'))
            self.assertEqual(saved['https://other.example/mcp']['client_id'], 'keep-sibling')
            self.assertEqual(saved[extensions.LIBTV_MCP_URL]['token']['access_token'], 'fresh-tok-2')
            self.assertEqual(saved[extensions.LIBTV_MCP_URL]['token']['refresh_token'], 'refresh-2')

            # Simulate server returning HTTP 401 even though local expiry is in the future
            calls.clear()
            did_401 = {'done': False}

            def fake_401(req, _settings, timeout=10):
                url = req.full_url
                if url == extensions.LIBTV_HEALTH_URL:
                    return _FakeResp(json.dumps({'ready': True}))
                if url == extensions.LIBTV_MCP_URL and not did_401['done']:
                    did_401['done'] = True
                    raise urllib.error.HTTPError(url, 401, 'Unauthorized', {}, io.BytesIO(b''))
                if url == 'https://mcp.liblib.tv/token':
                    return _FakeResp(json.dumps({
                        'access_token': 'fresh-tok-3',
                        'token_type': 'Bearer',
                        'expires_in': 3600,
                    }))
                if url == extensions.LIBTV_MCP_URL:
                    payload = json.loads(req.data.decode('utf-8'))
                    if payload['method'] == 'initialize':
                        return _FakeResp('data: {"jsonrpc":"2.0","id":1,"result":{}}\n', {'Mcp-Session-Id': 'sid-2'})
                    return _FakeResp(json.dumps({'jsonrpc': '2.0', 'id': 2, 'result': {'structuredContent': {'serviceVersion': '2.1', 'identity': {'nickname': '195****'}}}}))
                raise AssertionError(url)

            with patch.object(extensions, '_open_libtv_request', side_effect=fake_401):
                out_401 = extensions._probe_libtv_live({}, oauth_tokens_path=tok_path)
            self.assertTrue(out_401['authenticated'])
            self.assertTrue(out_401['oauth_refreshed'])
            saved2 = json.loads(tok_path.read_text(encoding='utf-8'))
            self.assertEqual(saved2[extensions.LIBTV_MCP_URL]['token']['access_token'], 'fresh-tok-3')
            self.assertEqual(saved2[extensions.LIBTV_MCP_URL]['token']['refresh_token'], 'refresh-2')


if __name__ == '__main__':
    unittest.main()
