import json
from pathlib import Path
import sys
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

            saved = extensions.save_settings(engine_dir=engine_dir, proxy='http://127.0.0.1:7897', hf_mirror=True)
            self.assertEqual(saved['proxy'], 'http://127.0.0.1:7897')
            self.assertTrue(saved['hf_mirror'])
            text = cfg.read_text(encoding='utf-8')
            self.assertIn('OPENEDIT_CUSTOM=keep_me', text)
            self.assertIn('GFLOW_CLI_BROWSER_PROXY=http://127.0.0.1:7897', text)
            self.assertIn('HF_ENDPOINT=https://hf-mirror.com', text)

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
            self.assertEqual([t['id'] for t in state['tiers']], ['core', 'ai', 'full', 'gpu-heavy'])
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
        self.assertEqual(by_id['gflow'].get('pinned_version'), '0.117.0')
        self.assertEqual(by_id['colab'].get('pinned_version'), '0.8.1')

        with patch('shutil.which', return_value='uv'), patch('subprocess.run') as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = ''
            mock_run.return_value.stderr = ''
            res = extensions._run_uv_tool_install('gflow-cli', {}, pinned_version='0.117.0')
        self.assertTrue(res['installed'])
        cmd = mock_run.call_args.args[0]
        self.assertEqual(cmd, ['uv', 'tool', 'install', '--force', 'gflow-cli==0.117.0'])

        with tempfile.TemporaryDirectory(prefix='openedit-ext-upd-') as tmp:
            root = Path(tmp)
            plugins_dir = root / 'plugins'
            tools_dir = root / 'tools'
            engine_dir = root / 'engine'

            dev_res = extensions.update_workbench(
                plugins_dir=plugins_dir,
                tools_dir=tools_dir,
                engine_dir=engine_dir,
            )
            self.assertEqual(dev_res['status'], 'synced_dev')
            self.assertTrue((plugins_dir / 'editing-workbench' / 'plugin.json').is_file())

            with patch.object(extensions, '_is_editable_repo_checkout', return_value=False), \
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
            pip_cmd = mock_pip.call_args.args[0]
            self.assertIn('https://github.com/buyaoqifiyiyi/editing-workbench/archive/refs/heads/main.zip', pip_cmd)


if __name__ == '__main__':
    unittest.main()
