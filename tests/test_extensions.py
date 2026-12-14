import hashlib
import json
from pathlib import Path
import sys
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
        self.assertEqual(ids, ['gflow', 'colab', 'hyperframes', 'motion'])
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
            self.assertEqual(sidecar_cfg['ui_config']['views'][0]['entrypoint'], 'SIDECAR_UI_ENTRYPOINT_AUX_PANE')
            self.assertEqual(sidecar_cfg['env']['OPENEDIT_PYTHON'], str(Path(sys.executable).resolve()))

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

            for ext_id in ('gflow', 'colab', 'hyperframes', 'motion'):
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
        self.assertEqual(by_id['gflow'].get('pinned_version'), '0.118.0')
        self.assertEqual(by_id['colab'].get('pinned_version'), '0.8.1')

        with patch('shutil.which', return_value='uv'), patch('subprocess.run') as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = ''
            mock_run.return_value.stderr = ''
            res = extensions._run_uv_tool_install('gflow-cli', {}, pinned_version='0.118.0')
        self.assertTrue(res['installed'])
        cmd = mock_run.call_args.args[0]
        self.assertEqual(cmd, ['uv', 'tool', 'install', '--force', 'gflow-cli==0.118.0'])

        with tempfile.TemporaryDirectory(prefix='openedit-ext-upd-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'

            with patch.object(extensions, '_is_editable_repo_checkout', return_value=True), \
                    patch('shutil.which', return_value='git'), \
                    patch('subprocess.run') as mock_dirty_git:
                mock_dirty_git.return_value.returncode = 0
                mock_dirty_git.return_value.stdout = ' M src/openedit_engine/__init__.py\n'
                mock_dirty_git.return_value.stderr = ''
                dev_res = extensions.update_workbench(
                    plugins_dir=plugins_dir,
                    tools_dir=tools_dir,
                    engine_dir=engine_dir,
                )
            self.assertEqual(dev_res['status'], 'synced_dev')
            self.assertEqual(dev_res['reason'], 'dirty_worktree')
            self.assertTrue((plugins_dir / 'editing-workbench' / 'plugin.json').is_file())

            clean_cmds = []

            def fake_clean_git_run(cmd, **_kwargs):
                clean_cmds.append(cmd)
                stdout = ''
                if 'rev-list' in cmd:
                    stdout = '0\n'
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
                )
            self.assertEqual(git_res['status'], 'updated')
            self.assertEqual(git_res['source'], 'https://github.com/buyaoqifiyiyi/editing-workbench.git#main')
            self.assertTrue(any('merge' in cmd and '--ff-only' in cmd for cmd in clean_cmds))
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
                )
            self.assertEqual(prod_res['status'], 'updated')
            pip_cmd = mock_pip.call_args_list[0].args[0]
            self.assertIn('--force-reinstall', pip_cmd)
            self.assertIn('--no-deps', pip_cmd)
            self.assertIn('https://github.com/buyaoqifiyiyi/editing-workbench/archive/refs/heads/main.zip', pip_cmd)
            self.assertIn('install-core-plugin', mock_pip.call_args_list[1].args[0])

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
                    patch('subprocess.run', side_effect=fake_run):
                refreshed = extensions.probe_accounts(
                    engine_dir=engine_dir,
                    tools_dir=tools_dir,
                    refresh='all',
                    gflow_data_dir=gdir,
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
        self.assertIn('onboard-strip', sidecar_html)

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
            (engine_dir / 'optional' / 'pyscenedetect-0.7.3').mkdir(parents=True)
            (engine_dir / 'optional' / 'pyscenedetect-0.7.3' / 'mod.py').write_bytes(b'py')
            (engine_dir / 'config.env').write_text('OPENEDIT_COMPUTE_MODE=cloud_thin\n', encoding='utf-8')

            dry = extensions.purge_local_ai(tools_dir=tools_dir, engine_dir=engine_dir, dry_run=True)
            self.assertEqual(dry['status'], 'dry_run')
            self.assertTrue((tools_dir / 'rife-ncnn-vulkan').exists())

            res = extensions.purge_local_ai(tools_dir=tools_dir, engine_dir=engine_dir, dry_run=False)
            self.assertEqual(res['status'], 'cleaned')
            self.assertEqual(res['freed_bytes'], 505)
            for heavy in ('rife-ncnn-vulkan', 'models', 'vendors', 'venvs', 'deepfilternet', 'filmcraft-0.21.0'):
                self.assertFalse((tools_dir / heavy).exists())
            self.assertTrue((engine_dir / 'optional' / 'pyscenedetect-0.7.3').exists())
            self.assertTrue((tools_dir / 'filmcraft-0.21.1' / 'filmcraft-cli.exe').is_file())
            self.assertTrue((tools_dir / 'effectcraft-0.26.0' / 'effectcraft-cli.exe').is_file())
            self.assertTrue((tools_dir / 'rclone-v1' / 'rclone.exe').is_file())
            self.assertTrue((tools_dir / 'hyperframes' / 'hf.txt').is_file())
            self.assertTrue((engine_dir / 'config.env').is_file())

            res_full = extensions.purge_local_ai(tools_dir=tools_dir, engine_dir=engine_dir, include_full=True, dry_run=False)
            self.assertEqual(res_full['status'], 'cleaned')
            self.assertFalse((engine_dir / 'optional' / 'pyscenedetect-0.7.3').exists())
            self.assertFalse((tools_dir / 'hyperframes').exists())


if __name__ == '__main__':
    unittest.main()
