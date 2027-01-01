import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import Client, StdioServerParameters
from openedit_engine.mcp_server import create_server


class StdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_sdk_lifespan_reaps_active_job(self):
        with tempfile.TemporaryDirectory(prefix='openedit-engine-lifespan-test-') as state:
            server = create_server(state, check_releases=False)
            async with Client(server) as client:
                with patch('openedit_engine.jobs.command_for',
                           return_value=[sys.executable, '-c', 'import time;time.sleep(60)']):
                    started = await client.call_tool('start_job', {'operation': 'doctor', 'arguments': []})
                job_id = started.structured_content['job_id']
                self.assertTrue(job_id)
            result = json.loads((Path(state) / job_id / 'result.json').read_text(encoding='utf-8'))
            self.assertEqual(result['state'], 'cancelled')
            self.assertIsNotNone(result['returncode'])

    async def test_real_stdio_discovery_doctor_and_rejection(self):
        for module_name in ('openedit_engine.mcp_server',):
            with self.subTest(module_name=module_name), tempfile.TemporaryDirectory(prefix='openedit-mcp-') as state:
                environment = {name: os.environ[name] for name in
                               ('PATH', 'SYSTEMROOT', 'LOCALAPPDATA', 'USERPROFILE', 'TEMP', 'TMP') if name in os.environ}
                environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
                environment['OPENEDIT_ENGINE_DIR'] = str(Path(state) / 'isolated')
                parameters = StdioServerParameters(command=sys.executable,
                                                  args=['-m', module_name, '--no-release-check', '--state-dir', state],
                                                  env=environment)
                async with Client(parameters) as client:
                    self.assertIsNotNone(client.server_info)
                    self.assertTrue(client.protocol_version)
                    async def rpc(method, **payload):
                        return (await client.call_tool('wb_canvas_rpc', {'action': method, 'payload': payload})).structured_content
                    data = await rpc('create_project', title='Production')
                    pid = data['project']['id']
                    request = dict(project=pid, expected_revision=data['canvas']['revision'],
                                   board={'shots': [{'id': 'A', 'script': '风', 'duration': 2}]})
                    imported = await rpc('production', action='import', **request)
                    self.assertEqual(imported['changed'], ['A'])
                    conflict = await rpc('update_node', project=pid, expected_revision=request['expected_revision'],
                                         id='A', locked=True)
                    self.assertIn('revision', conflict['error'])
                    self.assertEqual((await rpc('canvas', project=pid))['canvas']['revision'], imported['revision'])
                    tools = await client.list_tools()
                    self.assertEqual({t.name for t in tools.tools},
                                     {'describe_operations', 'read_guide', 'search_knowledge',
                                      'start_job', 'job_status', 'read_job_output', 'cancel_job', 'craft_session', 'preview_frame', 'multicam_preview', 'effectcraft_layout', 'desktop_screenshot', 'caption_review',
                                      'workbench_panel', 'wb_state', 'wb_install', 'wb_uninstall', 'wb_settings', 'wb_check_release', 'wb_login', 'wb_open_ego',
                                      'workbench_canvas', 'wb_canvas_rpc'})
                    discovered = await client.call_tool('describe_operations', {})
                    self.assertFalse(discovered.is_error)
                    for op in ('doctor', 'validate', 'build', 'render-overlay', 'filmcraft-exec', 'effectcraft-exec'):
                        self.assertIn(op, discovered.structured_content['operations'])
                    invalid_guide = await client.call_tool('read_guide', {'name': '../../secrets'})
                    self.assertIn('error', invalid_guide.structured_content)
                    denied = await client.call_tool('start_job', {'operation': 'powershell', 'arguments': ['-Command', 'whoami']})
                    self.assertEqual(denied.structured_content['state'], 'rejected')
                    started = await client.call_tool('start_job', {'operation': 'doctor', 'arguments': [], 'timeout_seconds': 30})
                    job_id = started.structured_content['job_id']
                    self.assertTrue(job_id)
                    for _ in range(150):
                        status = (await client.call_tool('job_status', {'job_id': job_id})).structured_content
                        if status['finished'] is not None:
                            break
                        await asyncio.sleep(.1)
                    self.assertEqual((status['state'], status['returncode']), ('succeeded', 0), status)
                    self.assertTrue(Path(status['stdout_log']).is_file())
                    self.assertIn('ready', status['stdout_tail'])

                    missing_plan = Path(state) / 'absent.json'
                    rejected = (await client.call_tool('start_job', {'operation': 'validate',
                        'arguments': ['--plan', str(missing_plan)]})).structured_content
                    for _ in range(150):
                        failed = (await client.call_tool('job_status', {'job_id': rejected['job_id']})).structured_content
                        if failed['finished'] is not None:
                            break
                        await asyncio.sleep(.1)
                    self.assertEqual((failed['state'], failed['returncode']), ('failed', 1), failed)

                    pages, offset = [], 0
                    while True:
                        page = (await client.call_tool('read_job_output',
                                {'job_id': job_id, 'offset': offset, 'limit': 113})).structured_content
                        self.assertFalse(page['truncated'])
                        pages.append(page['text'])
                        if page['next_offset'] is None:
                            break
                        offset = page['next_offset']
                    self.assertIn('ready', json.loads(''.join(pages)))
                    bad_stream = (await client.call_tool('read_job_output',
                                  {'job_id': job_id, 'stream': '../stdout.log'})).structured_content
                    self.assertEqual(bad_stream['state'], 'rejected')
                    bad_offset = await client.call_tool('read_job_output', {'job_id': job_id, 'offset': True})
                    self.assertTrue(bad_offset.is_error)
                    stderr_page = (await client.call_tool('read_job_output',
                                   {'job_id': job_id, 'stream': 'stderr'})).structured_content
                    self.assertEqual(stderr_page['stream'], 'stderr')

    async def test_structured_params_and_schema_discovery(self):
        with tempfile.TemporaryDirectory(prefix='openedit-params-test-') as state:
            async with Client(create_server(state, check_releases=False)) as client:
                tools = await client.list_tools()
                self.assertEqual(
                    {t.name for t in tools.tools},
                    {'describe_operations', 'read_guide', 'search_knowledge',
                     'start_job', 'job_status', 'read_job_output', 'cancel_job', 'craft_session', 'preview_frame', 'multicam_preview', 'effectcraft_layout', 'desktop_screenshot', 'caption_review',
                     'workbench_panel', 'wb_state', 'wb_install', 'wb_uninstall', 'wb_settings', 'wb_check_release', 'wb_login', 'wb_open_ego',
                     'workbench_canvas', 'wb_canvas_rpc'},
                )
                described = (await client.call_tool('describe_operations', {})).structured_content
                self.assertIn('validate', described['operation_schemas'])
                self.assertEqual(described['job_limits'], {
                    'concurrent_limit': 2,
                    'retained_terminal_limit': 128,
                    'eviction': 'lru_terminal_only',
                    'logs_persisted_on_disk': True,
                })
                self.assertNotIn('backends', described)
                with_backends = (await client.call_tool('describe_operations', {'include_backends': True})).structured_content
                self.assertEqual({b['id'] for b in with_backends['backends']['backends']},
                                 {'filmcraft', 'effectcraft', 'ffmpeg'})
                self.assertTrue(with_backends['backends']['roles'])
                focused = (await client.call_tool('describe_operations', {'operation': 'validate'})).structured_content
                self.assertTrue(focused['schema']['params']['plan']['required'])
                bad_op = (await client.call_tool('describe_operations', {'operation': '../nope'})).structured_content
                self.assertIn('error', bad_op)

                both = (await client.call_tool('start_job', {
                    'operation': 'doctor', 'arguments': [], 'params': {},
                })).structured_content
                self.assertEqual(both['state'], 'rejected')

                bad_params = (await client.call_tool('start_job', {
                    'operation': 'validate', 'params': {'unknown': 'x'},
                })).structured_content
                self.assertEqual(bad_params['state'], 'rejected')

                started = (await client.call_tool('start_job', {
                    'operation': 'doctor', 'params': {}, 'timeout_seconds': 30,
                })).structured_content
                self.assertTrue(started['job_id'])
                for _ in range(150):
                    status = (await client.call_tool('job_status', {'job_id': started['job_id']})).structured_content
                    if status['finished'] is not None:
                        break
                    await asyncio.sleep(.1)
                self.assertEqual((status['state'], status['returncode']), ('succeeded', 0), status)

    async def test_workbench_mcp_app_resource_and_tools(self):
        with tempfile.TemporaryDirectory(prefix='openedit-mcp-app-') as tmp:
            root = Path(tmp)
            state_dir = root / 'jobs'
            plugins_dir = root / 'plugins'
            environment = {name: os.environ[name] for name in
                           ('PATH', 'SYSTEMROOT', 'LOCALAPPDATA', 'USERPROFILE', 'TEMP', 'TMP') if name in os.environ}
            environment['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
            environment['OPENEDIT_PLUGINS_DIR'] = str(plugins_dir)
            parameters = StdioServerParameters(
                command=sys.executable,
                args=['-m', 'openedit_engine.mcp_server', '--no-release-check', '--state-dir', str(state_dir)],
                env=environment,
            )
            async with Client(parameters) as client:
                tools = {t.name: t for t in (await client.list_tools()).tools}
                panel_tool = tools['workbench_panel']
                self.assertEqual(panel_tool.meta['ui']['resourceUri'], 'ui://openedit/workbench.html')
                self.assertNotIn('com.google.antigravity/ui', panel_tool.meta)
                for app_tool_name in (
                    'wb_state',
                    'wb_install',
                    'wb_uninstall',
                    'wb_settings',
                    'wb_check_release',
                ):
                    self.assertEqual(tools[app_tool_name].meta['ui']['visibility'], ['app'])

                resources = await client.list_resources()
                ui_res = [r for r in resources.resources if str(r.uri) == 'ui://openedit/workbench.html']
                self.assertEqual(len(ui_res), 1)
                self.assertEqual(ui_res[0].mime_type, 'text/html;profile=mcp-app')
                res_content = await client.read_resource('ui://openedit/workbench.html')
                html = res_content.contents[0].text
                self.assertIn('OpenEdit 视频工作台', html)
                self.assertIn('ui/initialize', html)

                panel_res = (await client.call_tool('workbench_panel', {})).structured_content
                self.assertIn('core', panel_res)
                self.assertEqual(Path(panel_res['core']['plugins_dir']), plugins_dir.resolve())
                state_res = (await client.call_tool('wb_state', {})).structured_content
                self.assertEqual({e['id'] for e in state_res['extensions']}, {'gflow', 'colab', 'libtv', 'hyperframes', 'motion', 'modeling'})
                mod_ext = next(e for e in state_res['extensions'] if e['id'] == 'modeling')
                self.assertFalse(mod_ext['installed'])
                self.assertFalse(mod_ext['runtime_ready'])

                mod_desc = (await client.call_tool('describe_operations', {'operation': 'modeling', 'include_backends': True})).structured_content
                self.assertIn('workflow', mod_desc['schema']['subcommands'])
                self.assertIn('backends', mod_desc)
                mod_guide = (await client.call_tool('read_guide', {'name': 'reference/character-modeling'})).structured_content
                self.assertIn('角色建模流程与交付边界', mod_guide['text'])
                mod_search = (await client.call_tool('search_knowledge', {'query': '角色建模 AnyHair 四边面变形笼 布线绑骨'})).structured_content
                self.assertIn('reference/character-modeling', {r['guide'] for r in mod_search['results']})
                mod_job = (await client.call_tool('start_job', {
                    'operation': 'modeling', 'params': {'subcommand': 'workflow'}, 'timeout_seconds': 30,
                })).structured_content
                self.assertTrue(mod_job.get('job_id'), mod_job)
                for _ in range(150):
                    mstat = (await client.call_tool('job_status', {'job_id': mod_job['job_id']})).structured_content
                    if mstat['finished'] is not None:
                        break
                    await asyncio.sleep(.1)
                self.assertEqual((mstat['state'], mstat['returncode']), ('succeeded', 0), mstat)

                canvas_tool = tools['workbench_canvas']
                self.assertEqual(canvas_tool.meta['ui']['resourceUri'], 'ui://openedit/canvas.html')
                for tool in (panel_tool, canvas_tool):
                    self.assertNotIn('openai/ui', tool.meta)
                self.assertNotIn('com.google.antigravity/ui', canvas_tool.meta)
                self.assertEqual(tools['wb_canvas_rpc'].meta['ui']['visibility'], ['app'])
                canvas_res = await client.read_resource('ui://openedit/canvas.html')
                canvas_html = canvas_res.contents[0].text
                self.assertIn('制片画布', canvas_html)
                self.assertIn('ui/initialize', canvas_html)

                rpc_bad = (await client.call_tool('wb_canvas_rpc', {'action': 'read_media', 'payload': {'project': 'nope', 'path': '../../etc/passwd'}})).structured_content
                self.assertEqual(rpc_bad['status'], 'failed')

    async def test_codex_sidebar(self):
        with tempfile.TemporaryDirectory(prefix='openedit-panels-') as state:
            params = StdioServerParameters(command=sys.executable, args=[
                '-m', 'openedit_engine.mcp_server', '--codex-panels', '--state-dir', state],
                env={'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src'),
                     'OPENEDIT_ENGINE_DIR': state, 'OPENEDIT_PLUGINS_DIR': str(Path(state) / 'plugins')})
            async with Client(params) as client:
                tools = {t.name: t for t in (await client.list_tools()).tools}
                self.assertTrue({'start_job', 'job_status', 'cancel_job', 'wb_state', 'wb_canvas_rpc'} <= tools.keys())
                self.assertNotIn('craft_session', tools)
                for tool in tools.values():
                    self.assertEqual(tool.meta['ui']['visibility'], ['app'])
                entries = {name for name, tool in tools.items() if 'openai/ui' in tool.meta}
                self.assertEqual(entries, {'workbench_panel', 'workbench_canvas'})
                for name, title, key in [('workbench_panel', '视频工作台', 'core'),
                                         ('workbench_canvas', '制片画布', 'projects')]:
                    tool = tools[name]
                    self.assertEqual(tool.title, title)
                    self.assertTrue(tool.icons)
                    self.assertEqual(tool.meta['openai/ui']['entrypoints'],
                                     [{'type': 'global'}, {'type': 'thread'}])
                    resource = await client.read_resource(tool.meta['ui']['resourceUri'])
                    self.assertIn(title, resource.contents[0].text)
                    self.assertIn(key, (await client.call_tool(name, {})).structured_content)
                blocked = await client.call_tool('start_job', {'operation': 'doctor'})
                self.assertEqual(blocked.structured_content['state'], 'rejected')

    async def test_workbench_canvas_rpc_fresh_disk(self):
        with tempfile.TemporaryDirectory(prefix='openedit-mcp-canvas-') as state:
            eng = Path(state) / 'eng'
            with patch.dict(os.environ, {'OPENEDIT_ENGINE_DIR': str(eng)}):
                async with Client(create_server(state, check_releases=False)) as client:
                    boot = (await client.call_tool('workbench_canvas', {})).structured_content
                    self.assertIn('projects', boot)
                    self.assertIn('providers', boot)
                    self.assertIn('active_canvas', boot)
                    created = (await client.call_tool('wb_canvas_rpc', {'action': 'create_project', 'payload': {'title': '测试画布'}})).structured_content
                    pid = created['project']['id']
                    projs = (await client.call_tool('wb_canvas_rpc', {'action': 'projects'})).structured_content
                    self.assertEqual([p['id'] for p in projs['projects']], [pid])
                    saved = (await client.call_tool('wb_canvas_rpc', {
                        'action': 'save_providers',
                        'payload': {'providers': [{'id': 'tmp', 'name': 'Tmp', 'kind': 'custom', 'base_url': 'https://api.example.com', 'protocol': 'openai-tasks', 'api_key': 'sk_1234567890'}]},
                    })).structured_content
                    self.assertEqual([p['id'] for p in saved['providers']], ['tmp'])
                    self.assertNotIn('sk_1234567890', json.dumps(saved))
                    removed = (await client.call_tool('wb_canvas_rpc', {'action': 'save_providers', 'payload': {'remove_ids': ['tmp']}})).structured_content
                    self.assertEqual(removed['providers'], [])

    async def test_active_job_discovery_and_wb_install_reattach(self):
        with tempfile.TemporaryDirectory(prefix='openedit-mcp-reattach-') as state:
            async with Client(create_server(state, check_releases=False)) as client:
                fake_state = {'core': {'version': '1.5.6', 'ready': True}, 'extensions': [], 'settings': {}}
                with patch('openedit_engine.jobs.command_for', return_value=[sys.executable, '-c', 'import time;time.sleep(30)']), \
                        patch('openedit_engine.mcp_server.extensions.list_state', return_value=fake_state):
                    first = (await client.call_tool('wb_install', {'kind': 'tier', 'item_id': 'full'})).structured_content
                    job_id = first['job_id']
                    try:
                        self.assertTrue(job_id)
                        self.assertEqual(first['label'], '标准完全体 (全满血)')
                        st1 = (await client.call_tool('wb_state', {})).structured_content
                        self.assertIsNotNone(st1['active_job'])
                        self.assertEqual(st1['active_job']['job_id'], job_id)
                        self.assertEqual(st1['active_job']['state'], 'running')

                        second = (await client.call_tool('wb_install', {'kind': 'component', 'item_id': 'whisper'})).structured_content
                        self.assertTrue(second['attached'])
                        self.assertEqual(second['job_id'], job_id)
                    finally:
                        cancelled = (await client.call_tool('cancel_job', {'job_id': job_id})).structured_content
                        self.assertEqual(cancelled['state'], 'cancelled')
                    st2 = (await client.call_tool('wb_state', {})).structured_content
                    self.assertIsNone(st2['active_job'])

    async def test_wb_login_and_wb_open_ego_tools(self):
        with tempfile.TemporaryDirectory(prefix='openedit-mcp-login-') as state:
            async with Client(create_server(state, check_releases=False)) as client:
                with patch('openedit_engine.mcp_server.extensions.launch_login', return_value={'status': 'launched', 'provider': 'libtv', 'method': 'mcp_oauth', 'opened': True}) as mock_login:
                    res = (await client.call_tool('wb_login', {'provider': 'libtv'})).structured_content
                self.assertEqual(res['method'], 'mcp_oauth')
                mock_login.assert_called_once_with('libtv')

                bad = (await client.call_tool('wb_login', {'provider': 'unknown'})).structured_content
                self.assertEqual(bad['status'], 'rejected')

                with patch('openedit_engine.mcp_server.extensions.open_in_ego', return_value={'status': 'launched', 'method': 'ego_browser', 'url': 'https://flow.google.com/'}) as mock_ego:
                    ego_res = (await client.call_tool('wb_open_ego', {'url': 'https://flow.google.com/'})).structured_content
                self.assertEqual(ego_res['status'], 'launched')
                mock_ego.assert_called_once_with('https://flow.google.com/')


if __name__ == '__main__':
    unittest.main()
