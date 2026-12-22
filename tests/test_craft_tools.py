import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from openedit_engine import api

sys.path.insert(0, str(api.RUNTIME / 'scripts'))
import craft_tools


class CatalogPagingTests(unittest.TestCase):
    def test_verified_session_coverage_uses_only_successful_headless_calls(self):
        from craft_agent_cases import _session_case
        from mcp.types import CallToolResult, TextContent

        def reply(tool, params):
            if params['action'] == 'open':
                backend = params['backend']
                mode = 'desktop' if 'bridge_port' in params else 'headless'
                content = dict(session_id=backend + mode, mode=mode, backend=backend)
                return CallToolResult(content=[TextContent(type='text', text=json.dumps(content))])
            return CallToolResult(content=[], isError=params.get('arguments', {}).get('id') == 'rejected')

        def run(call, status):
            def session(**params):
                return call('craft_session', params)
            session(action='open', backend='filmcraft')
            session(action='open', backend='effectcraft')
            session(action='open', backend='filmcraft', bridge_port=1)
            for command in ('kept', 'kept', 'rejected'):
                session(action='call', session_id='filmcraftheadless', tool='command_run', arguments={'id': command})
            session(action='call', session_id='filmcraftdesktop', tool='command_run', arguments={'id': 'simulated'})
            session(action='call', session_id='effectcraftheadless', tool='execute_command', arguments={'command': 'other'})
            return {'status': status}

        _, executed = _session_case(reply, lambda call: run(call, 'passed'))
        self.assertEqual(executed, {'filmcraft': {'kept'}, 'effectcraft': {'other'}})
        self.assertEqual(_session_case(reply, lambda call: run(call, 'failed'))[1], {})

    def test_session_regression_names_backend_and_failed_workflow(self):
        import craft_session_cases
        def unavailable(tool, params):
            raise RuntimeError('native handshake failed')
        with tempfile.TemporaryDirectory() as work:
            report = craft_session_cases.verify(unavailable, work)
        self.assertEqual(report['status'], 'failed')
        self.assertIn('filmcraft.caption_proofread: RuntimeError: native handshake failed', report['error'])
        self.assertIn('effectcraft.save_reopen: RuntimeError: native handshake failed', report['error'])

    def test_suite_returning_failed_evidence_blocks_the_candidate(self):
        from craft_agent_cases import case_result
        result = case_result({'status': 'failed', 'cases': {
            'save_reopen': {'status': 'failed', 'error': 'missing second layer'},
            'catalog': {'status': 'passed'},
        }})
        self.assertEqual(result['status'], 'failed')
        self.assertIn('save_reopen: missing second layer', result['error'])

    def test_discovery_includes_later_native_catalog_pages(self):
        from craft_rpc import CraftMcpClient
        client = CraftMcpClient(['unused'])
        with patch.object(client, 'request', side_effect=[
                {'tools': [{'name': 'a'}], 'nextCursor': 'page-2'}, {'tools': [{'name': 'b'}]}]) as query:
            self.assertEqual(client.list_tools(), [{'name': 'a'}, {'name': 'b'}])
            query.assert_called_with('tools/list', {'cursor': 'page-2'})


class NativeToolTests(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.client.list_tools.return_value = [
            {'name': 'command_batch', 'inputSchema': {'type': 'object'}},
            {'name': 'ui_click', 'description': 'Live app: click a control.', 'inputSchema': {'type': 'object'}},
        ]
        self.session = self.enterContext(patch.object(craft_tools.craft_rpc, 'CraftMcpClient'))
        self.session.return_value.__enter__.return_value = self.client
        self.enterContext(patch.object(craft_tools.filmcraft_backend, 'find_cli', return_value='filmcraft-cli'))

    def test_discovery_keeps_live_schema_and_marks_desktop(self):
        tools = craft_tools.execute('filmcraft')['tools']
        self.assertEqual(tools[0]['inputSchema'], {'type': 'object'})
        self.assertFalse(tools[0]['requires_desktop'])
        self.assertTrue(tools[1]['requires_desktop'])
        self.client.call_tool.assert_not_called()

    def test_headless_filmcraft_profile_is_explicit(self):
        with tempfile.TemporaryDirectory() as parent:
            profile = Path(parent) / 'export presets'
            craft_tools.execute('filmcraft', data_dir=profile)
            self.session.assert_called_once_with(['filmcraft-cli', '--data-dir', str(profile.resolve()), 'mcp'])
            for backend, port in [('filmcraft', 9999), ('effectcraft', None)]:
                with self.assertRaisesRegex(ValueError, 'headless FilmCraft'):
                    craft_tools.execute(backend, bridge_port=port, data_dir=profile)

    def test_effect_filter_finds_native_parameters_and_correct_graphics_entrypoint(self):
        definition = {'id': 'graphic_text', 'name': 'Text', 'kind': 'Video', 'category': ['Graphics'],
                      'paramInfo': [{'id': 'text', 'type': 'text'}]}
        self.client.call_tool.return_value = [definition]
        result = craft_tools.execute('filmcraft', effect_filter='GRAPHICS')
        self.assertEqual(result['effects'], [{**definition, 'entrypoint': {
            'tool': 'command_run', 'command': 'graphics.newText',
        }}])
        self.client.call_tool.assert_called_once_with('command_run', {'id': 'effects.list', 'params': {'detail': True}})
        with self.assertRaisesRegex(ValueError, 'without calls'):
            craft_tools.execute('filmcraft', calls=[{'tool': 'ui_click'}], effect_filter='*')

    def test_effect_pages_count_matches_after_filtering(self):
        self.client.call_tool.return_value = [
            {'id': key, 'name': key, 'kind': kind} for key, kind in
            [('a', 'Audio'), ('v', 'Video'), ('b', 'Audio'), ('c', 'Audio')]
        ]
        first = craft_tools.execute('filmcraft', effect_filter='audio', limit=2)
        last = craft_tools.execute('filmcraft', effect_filter='audio', limit=2, offset=first['next_offset'])
        self.assertEqual((first['total'], first['next_offset'], last['next_offset']), (3, 2, None))
        self.assertEqual([row['id'] for row in first['effects'] + last['effects']], ['a', 'b', 'c'])

    def test_command_catalog_preserves_disabled_state_and_native_inputs(self):
        row = {'id': 'captions.setStyle', 'params': 'style', 'enabled': False}
        self.client.call_tool.return_value = {'commands': [row]}
        result = craft_tools.execute('filmcraft', command_filter='captions')
        self.client.call_tool.assert_called_once_with('command_list', {'filter': 'captions'})
        self.assertEqual(result['commands'], [{**row, 'call': {'tool': 'command_run', 'arguments': {
            'id': row['id'], 'params': {}}}}])
        with self.assertRaisesRegex(ValueError, 'one catalog filter'):
            craft_tools.execute('filmcraft', command_filter='*', effect_filter='*')

    def test_rejects_unavailable_steps_before_running_earlier_edits(self):
        for bad in ({'tool': 'removed'}, {'tool': 'ui_click'}, {'tool': 'command_batch', 'arguments': []}):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'step 2'):
                craft_tools.execute('filmcraft', [{'tool': 'command_batch'}, bad])
        self.client.call_tool.assert_not_called()

    def test_native_partial_batch_failure_surfaces_with_step(self):
        self.client.call_tool.return_value = {'completed': 1, 'failed': 1, 'results': []}
        with self.assertRaisesRegex(RuntimeError, 'step 1 .*command_batch'):
            craft_tools.execute('filmcraft', [{'tool': 'command_batch'}])

    def test_unhandled_headless_batch_action_is_not_reported_as_success(self):
        self.client.call_tool.return_value = {'completed': 2, 'failed': 0, 'results': [
            {'ok': True, 'result': {'clip': 13}},
            {'ok': True, 'result': {'frontend': 'window.panel'}},
        ]}
        with self.assertRaisesRegex(RuntimeError, 'Batch step 2.*window.panel.*bridge_port'):
            craft_tools.execute('filmcraft', [{'tool': 'command_batch'}])
        self.client.call_tool.assert_called_once()

    def test_bindings_copy_typed_values_and_preserve_raw_arguments(self):
        prior = {'rows': [{'id': 7}]}
        self.client.call_tool.return_value = prior
        args = {'ids': [None], 'prior': None, 'literal': '$1.layer'}
        craft_tools.execute('filmcraft', [{'tool': 'command_batch'}, {
            'tool': 'command_batch', 'native': True, 'arguments': args, 'bindings': [
                {'from': [1, 'rows', 0, 'id'], 'to': ['ids', 0]},
                {'from': [1], 'to': ['prior']},
            ]}])
        self.client.call_native_tool.assert_called_once_with('command_batch', {
            'ids': [7], 'prior': prior, 'literal': '$1.layer'})
        self.assertEqual(args, {'ids': [None], 'prior': None, 'literal': '$1.layer'})

    def test_invalid_bindings_block_all_edits(self):
        valid = {'from': [1], 'to': ['slots', 0]}
        for bindings in ([valid, valid], [{'from': [2], 'to': ['slots', 0]}],
                         [{'from': [True], 'to': ['slots', 0]}],
                         [{'from': [1], 'to': ['slots', 1]}], [{'from': [1], 'to': ['slots']}],
                         [{'from': [1], 'to': []}], [{'from': [1], 'to': ['slots', False]}]):
            with self.subTest(bindings=bindings), self.assertRaisesRegex(ValueError, 'step 2'):
                craft_tools.execute('filmcraft', [{'tool': 'command_batch'}, {
                    'tool': 'command_batch', 'arguments': {'slots': [None]}, 'bindings': bindings}])
        self.client.call_tool.assert_not_called()

    def test_flowchart_only_adapts_a_headless_frontend_marker(self):
        self.enterContext(patch.object(craft_tools.effectcraft_backend, 'find_cli', return_value='ec-cli'))
        name, args = 'execute_command', {'command': 'comp.flowchart'}
        step = {'tool': name, 'arguments': args}
        marker = {'frontend': 'comp.flowchart'}
        self.client.list_tools.return_value = [{'name': name}]
        expected_graph = {
            **marker,
            'graph': {
                'scope': 'project', 'activeComp': 1,
                'nodes': [{'id': 1, 'name': 'Main', 'type': 'Composition'}],
                'edges': [],
            },
        }
        snapshot_payload = json.dumps({
            'activeComp': 1,
            'items': {'1': {'id': 1, 'name': 'Main', 'kind': {'type': 'Comp', 'layers': []}}},
        })

        def headless_call(tool_name, tool_args):
            if tool_args.get('command') == 'file.saveCopy':
                Path(tool_args['params']['path']).write_text(snapshot_payload, encoding='utf-8')
                return {'bytes': len(snapshot_payload)}
            return marker

        for native, port, expected in [(True, None, marker), (False, 9234, marker), (False, None, expected_graph)]:
            with self.subTest(native=native, bridge=port, expected=expected):
                self.client.reset_mock()
                invoke = self.client.call_native_tool if native else self.client.call_tool
                if not native and port is None:
                    invoke.side_effect = headless_call
                else:
                    invoke.side_effect = None
                    invoke.return_value = expected
                result = craft_tools.execute('effectcraft', [{**step, 'native': native}], bridge_port=port)
                self.assertEqual(result['results'], [expected])
                if not native and port is None:
                    self.assertEqual(invoke.call_args_list[0].args, (name, args))
                    self.assertEqual(invoke.call_args_list[1].args[1]['command'], 'file.saveCopy')
                else:
                    invoke.assert_called_once_with(name, args)
                if native:
                    self.client.call_tool.assert_not_called()
        self.client.call_tool.side_effect = [marker, RuntimeError('save failed')]
        with self.assertRaisesRegex(RuntimeError, 'step 1 .*save failed'):
            craft_tools.execute('effectcraft', [step, step])

    def test_missing_result_field_stops_before_dependent_step(self):
        self.client.call_tool.return_value = {'items': []}
        with self.assertRaisesRegex(RuntimeError, 'step 2 .*command_batch.*step 1'):
            craft_tools.execute('filmcraft', [{'tool': 'command_batch'}, {
                'tool': 'command_batch', 'arguments': {'item': None},
                'bindings': [{'from': [1, 'items', 0], 'to': ['item']}]}, {'tool': 'command_batch'}])
        self.client.call_tool.assert_called_once_with('command_batch', {})

    def test_desktop_selection_is_explicit_local_and_uses_the_open_project(self):
        self.client.call_tool.return_value = {'clicked': True}
        report = craft_tools.execute('filmcraft', [{'tool': 'ui_click'}], bridge_port=9886)
        self.session.assert_called_once_with(['filmcraft-cli', 'mcp', '--bridge', '127.0.0.1:9886'])
        self.assertEqual(report['mode'], 'bridge')
        for port in (0, -1, 65536, True, 'localhost:9886'):
            with self.assertRaises(ValueError):
                craft_tools.execute('filmcraft', bridge_port=port)
        with self.assertRaisesRegex(ValueError, 'open project'):
            craft_tools.execute('filmcraft', project='demo.fcproj', bridge_port=9886)
        self.assertEqual(self.session.call_count, 1)

    def test_project_session_and_output_file_preserve_native_result(self):
        self.client.call_tool.return_value = {'failed': 0, 'completed': 2}
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'test.fcproj'
            project.touch()
            output = Path(tmp) / 'output.json'
            args = api.arguments_from_params('craft-tools', {
                'backend': 'filmcraft', 'project': str(project), 'out': str(output),
                'calls': [{'tool': 'command_batch', 'arguments': {'steps': []}}],
            })
            with patch.object(sys, 'argv', ['craft-tools', *args]), patch.object(craft_tools.core, 'emit'):
                self.assertEqual(craft_tools.main(), 0)
                self.assertEqual(craft_tools.main(), 1)
            self.session.assert_called_once_with(['filmcraft-cli', '--project', str(project.resolve()), 'mcp'])
            self.client.call_tool.assert_called_once_with('command_batch', {'steps': []})
            self.assertEqual(json.loads(output.read_text())['results'], [self.client.call_tool.return_value])
