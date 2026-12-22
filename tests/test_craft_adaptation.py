from contextlib import nullcontext
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine import api

sys.path.insert(0, str(api.RUNTIME / 'scripts'))
import craft_adaptation
from craft_rpc import CraftMcpClient
import craft_tools
import effectcraft_backend
import upstream_guard


def tool(name, fields, *, required=()):
    return {'name': name, 'inputSchema': {'type': 'object', 'properties': {
        key: {'type': kind} for key, kind in fields.items()
    }, 'required': list(required), 'additionalProperties': False}}


RUN = tool('command_run', {'id': 'string', 'params': 'object'}, required=('id',))
LIST = tool('command_list', craft_adaptation.CATALOG_FIELDS)
EXECUTE = tool('execute_command', {'command': 'string', 'id': 'string', 'params': 'object'})
LEGACY_LIST = {**LIST, 'name': 'list_commands'}


class CatalogDriftClient(CraftMcpClient):
    """Remove legacy entries from the declaration and forward all actual calls."""

    def __init__(self, command):
        super().__init__(command)
        self.wire_calls = []

    def request(self, method, params=None):
        if method == 'tools/call':
            self.wire_calls.append(params)
        result = super().request(method, params)
        if method == 'tools/list':
            return {**result, 'tools': [
                entry for entry in result['tools'] if entry['name'] not in ('list_commands', 'execute_command')
            ]}
        return result


class AdaptationTests(unittest.TestCase):
    def test_effectcraft_composition_graph_and_missing_footage(self):
        ticks = craft_adaptation.TICKS_PER_SECOND
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            present = root / 'present.png'
            present.write_bytes(b'ok')
            missing = root / 'missing.png'
            snapshot = root / 'snap.ecproj'
            snapshot.write_text(json.dumps({
                'activeComp': 2,
                'items': {
                    '1': {'id': 1, 'name': 'Child', 'kind': {'type': 'Comp', 'layers': []}},
                    '2': {'id': 2, 'name': 'Parent', 'kind': {'type': 'Comp', 'layers': [
                        {'id': 10, 'name': 'Shape', 'source': {'type': 'Shape'},
                         'in_point': 0, 'out_point': ticks, 'start_time': 0, 'stretch': 100.0},
                        {'id': 11, 'name': 'Child', 'source': {'type': 'Comp', 'item': 1},
                         'in_point': ticks // 4, 'out_point': ticks * 3 // 4, 'start_time': ticks // 4, 'stretch': 100.0},
                        {'id': 12, 'name': 'Logo', 'source': {'type': 'Footage', 'item': 3},
                         'in_point': 0, 'out_point': ticks, 'start_time': 0, 'stretch': 100.0},
                    ]}},
                    '3': {'id': 3, 'name': 'present.png', 'kind': {'type': 'Footage', 'kind': 'Still', 'path': str(present)}},
                    '4': {'id': 4, 'name': 'missing.png', 'kind': {'type': 'Footage', 'kind': 'Still', 'path': str(missing)}},
                    '5': {'id': 5, 'name': 'Solids', 'kind': {'type': 'Folder'}},
                    '6': {'id': 6, 'name': 'Bg', 'kind': {'type': 'Solid'}},
                    '7': {'id': 7, 'name': 'Unrelated', 'kind': {'type': 'Comp', 'layers': []}},
                    '8': {'id': 8, 'name': 'Placeholder', 'kind': {'type': 'Footage', 'kind': 'Placeholder', 'path': str(missing)}},
                },
            }), encoding='utf-8')
            full = craft_adaptation.effectcraft_composition_graph(snapshot, local=False)
            self.assertEqual(full['scope'], 'project')
            self.assertEqual(full['activeComp'], 2)
            self.assertEqual({n['id'] for n in full['nodes']}, {1, 2, 3, 4, 6, 7, 8})
            self.assertEqual(len(full['edges']), 2)
            child_edge = next(e for e in full['edges'] if e['layer'] == 11)
            self.assertEqual((child_edge['comp'], child_edge['source'], child_edge['index'],
                              child_edge['inPoint'], child_edge['outPoint'], child_edge['startTime']),
                             (2, 1, 2, 0.25, 0.75, 0.25))
            local = craft_adaptation.effectcraft_composition_graph(snapshot, local=True)
            self.assertEqual(local['scope'], 'active')
            self.assertEqual({n['id'] for n in local['nodes']}, {1, 2, 3})
            self.assertEqual(craft_adaptation.effectcraft_missing_footage(snapshot), [4])

    def test_single_template_override_never_expands_a_literal_selector_to_all(self):
        op = 'essential.revert'
        def args(control):
            return {'id': op, 'params': {'layer': 11, 'control': control}}

        self.assertEqual(craft_adaptation.essential_lookup('effectcraft', 'command_run', args('图案')), {'layer': 11})
        controls = {'controls': [{'control': 9, 'name': '图案'}]}
        self.assertEqual(craft_adaptation.essential_named_args(args('图案'), controls), args(9))
        for rows in ([], controls['controls'] * 2):
            with self.assertRaisesRegex(ValueError, 'Expected one'):
                craft_adaptation.essential_named_args(args('图案'), {'controls': rows})
        for selector in (None, False, -1, 2**64, 1.2, ''):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                craft_adaptation.essential_lookup('effectcraft', 'command_run', args(selector))
        self.assertIsNone(craft_adaptation.essential_lookup('effectcraft', 'command_run', {'id': op, 'params': {'layer': 11}}))
        for name in ('batch', 'command_batch'):
            with self.assertRaises(ValueError):
                craft_adaptation.essential_lookup('effectcraft', name, {'steps': [args('图案')]})
            with self.assertRaises(ValueError):
                craft_adaptation.essential_lookup('effectcraft', name, {
                    'steps': [{'command': 'essential.setName'}, args('$1.name')]})
            self.assertIsNone(craft_adaptation.essential_lookup('effectcraft', name, {
                'steps': [{'command': 'essential.instance'}, args('$1.controls.0.control')]}))

    def test_effect_constraint_gate_accepts_wider_ranges_and_preserves_numeric_choice_meaning(self):
        def effect(low, high, labels, choices):
            return {'paramInfo': [{'id': 'gain', 'type': 'float', 'min': low, 'max': high},
                                  {'id': 'blend', 'type': 'choice', 'options': labels},
                                  {'id': 'mode', 'type': 'enum', 'options': [{'value': v} for v in choices]}]}
        original = effect(0, 10, ['A', 'B'], [1, 2])
        wider = effect(-5, 12, ['A', 'B', 'C'], [2, 1, 3])
        narrower = effect(1, 8, ['B', 'A'], [2])
        self.assertEqual(upstream_guard._narrowed_effect_parameters(original, wider), {})
        self.assertEqual(upstream_guard._narrowed_effect_parameters(original, narrower),
                         {'gain': ['min', 'max'], 'blend': ['choice_indices'], 'mode': ['choice_values']})

    def test_command_schema_change_distinguishes_optional_addition_from_broken_existing_calls(self):
        before = {'schema': {'properties': {'amount': {}, 'oldPivot': {}}, 'required': ['amount']}}
        extended = {'schema': {'properties': {'amount': {}, 'oldPivot': {}, 'point': {}}, 'required': ['amount']}}
        replaced = {'schema': {'properties': {'amount': {}, 'point': {}}, 'required': ['amount', 'point']}}
        self.assertEqual(upstream_guard._breaking_inputs(before['schema'], extended['schema']), {})
        self.assertEqual(upstream_guard._breaking_inputs(before['schema'], replaced['schema']),
                         {'removed': ['oldPivot'], 'new_required': ['point']})
        self.assertEqual(upstream_guard._breaking_inputs(before['schema'], None), {'missing_declaration': ['$']})

    def test_input_constraints_follow_native_rename_and_nested_array_fields(self):
        def schema(key, number, minimum, choices):
            return {'type': 'object', 'required': [key], 'properties': {key: {'type': 'string'}, 'params': {'type': 'object'}, 'steps': {'items': {
                'properties': {'amount': {'type': number, 'minimum': minimum, 'maximum': 9},
                               'mode': {'enum': choices}}}}}}
        old = {'command_run': schema('id', 'integer', 0, ['A', 'B'])}
        route = {'command_run': {'native_tool': 'execute_command', 'parameter_map': {'id': 'command'}}}
        new = {'execute_command': schema('command', 'number', -1, ['B', 'C', 'A'])}
        self.assertEqual(upstream_guard._tool_input_changes('effectcraft', old, new, route), {})
        new = {'execute_command': schema('command', 'string', 2, ['B'])}
        self.assertEqual(upstream_guard._tool_input_changes('effectcraft', old, new, route), {
            'command_run': {'type': ['steps[].amount'], 'minimum': ['steps[].amount'], 'enum': ['steps[].mode']}})

    def wire_fixture(self, tools, *, backend='effectcraft', call_error=None, result='{"ok": true}', effects=None):
        client = CraftMcpClient(['unused'])
        client._server_name = backend
        calls = []

        def request(method, params=None):
            if method == 'tools/list':
                return {'tools': tools}
            self.assertEqual(method, 'tools/call')
            calls.append(params)
            if params['name'] == 'list_effects':
                self.assertEqual(params['arguments'], {})
                return {'content': [{'type': 'text', 'text': json.dumps(effects)}]}
            if call_error:
                raise RuntimeError(call_error)
            return {'content': [{'type': 'text', 'text': result}]}

        client.request = request
        return client, calls

    def test_aliases_preserve_native_catalog_and_map_one_wire_call(self):
        fresh_tool = tool('future_native_tool', {})
        declarations = [RUN, LIST, fresh_tool]
        client, calls = self.wire_fixture(declarations)
        self.assertEqual(client.list_native_tools(), declarations)
        visible = {entry['name']: entry for entry in client.list_tools()}
        self.assertEqual(visible[fresh_tool['name']], fresh_tool)
        self.assertEqual(visible['command_run'], RUN)
        self.assertEqual(visible['execute_command']['inputSchema']['required'], ['command'])
        self.assertEqual(client.compatibility['execute_command']['parameter_map'], {'command': 'id'})
        self.assertEqual(client.compatibility['list_commands']['native_tool'], 'command_list')
        original = {'command': 'comp.new', 'params': {'name': 'Demo'}}
        with self.assertLogs('craft_rpc') as logs:
            self.assertEqual(client.call_tool('execute_command', original), {'ok': True})
        self.assertEqual(calls, [{'name': 'command_run', 'arguments': {'id': 'comp.new', 'params': {'name': 'Demo'}}}])
        self.assertIn('"native_tool": "command_run"', logs.output[0])
        self.assertNotIn('comp.new', logs.output[0])
        self.assertEqual(original, {'command': 'comp.new', 'params': {'name': 'Demo'}})

    def test_same_name_parameter_drift_uses_live_schema(self):
        upgraded = tool('execute_command', {'id': 'string', 'params': 'object'}, required=('id',))
        client, calls = self.wire_fixture([upgraded, RUN, LIST, LEGACY_LIST])
        self.assertEqual(client.list_tools()[0], upgraded)
        with self.assertLogs('craft_rpc'):
            client.call_tool('execute_command', {'command': 'comp.new'})
        self.assertEqual(calls, [{'name': 'execute_command', 'arguments': {'id': 'comp.new'}}])

    def test_reverse_aliases_and_native_error_are_not_retried(self):
        client, calls = self.wire_fixture([EXECUTE, LEGACY_LIST], call_error='unknown outcome')
        with self.assertLogs('craft_rpc'), self.assertRaisesRegex(RuntimeError, 'unknown outcome'):
            client.call_tool('command_run', {'id': 'comp.new'})
        self.assertEqual(calls, [{'name': 'execute_command', 'arguments': {'id': 'comp.new'}}])
        self.assertEqual(client.compatibility['command_list']['native_tool'], 'list_commands')

    def test_incompatible_schema_and_ambiguous_arguments_are_rejected_before_call(self):
        numeric_id = tool('command_run', {'id': 'integer', 'params': 'object'}, required=('id',))
        client, calls = self.wire_fixture([numeric_id, LIST, tool('batch', {})])
        self.assertNotIn('execute_command', {entry['name'] for entry in client.list_tools()})
        self.assertNotIn('command_batch', {entry['name'] for entry in client.list_tools()})
        with self.assertRaisesRegex(ValueError, 'no compatible declared'):
            client.call_tool('execute_command', {'command': 'comp.new'})
        self.assertEqual(calls, [])

        with patch.object(craft_tools.craft_rpc, 'CraftMcpClient', return_value=nullcontext(client)), \
             patch.object(effectcraft_backend, 'find_cli', return_value='candidate-cli'):
            step = {'tool': 'command_run', 'native': True, 'arguments': {'id': 23}}
            self.assertEqual(craft_tools.execute('effectcraft', [step])['results'], [{'ok': True}])
        self.assertEqual(calls, [{'name': 'command_run', 'arguments': {'id': 23}}])

        client, calls = self.wire_fixture([RUN, LIST])
        for args in ({'command': 'comp.new', 'id': 'file.newProject'},
                     {'command': 'comp.new', 'unexpected': True}, {'command': 'comp.new', 'params': []}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                client.call_tool('execute_command', args)
        self.assertEqual(calls, [])

    def test_other_mcp_servers_keep_the_native_protocol(self):
        for backend in ('filmcraft', 'openedit-engine', None):
            with self.subTest(backend=backend):
                client, calls = self.wire_fixture([RUN, LIST], backend=backend)
                self.assertEqual(client.list_tools(), [RUN, LIST])
                self.assertEqual(client.compatibility, {})
                client.call_tool('command_run', {'id': 'clip.nest'})
                self.assertEqual(calls, [{'name': 'command_run', 'arguments': {'id': 'clip.nest'}}])

    def test_upgrade_comparison_keeps_native_removal_and_compatibility_decision(self):
        def session(command):
            path = command[0]
            backend = 'filmcraft' if path == 'filmcraft-cli' else 'effectcraft'
            tools = [RUN, LIST]
            if path == 'installed-cli':
                tools.extend([EXECUTE, LEGACY_LIST])
            client, _ = self.wire_fixture(tools, backend=backend, result='[{"id": "comp.new"}]')
            return nullcontext(client)

        with (
            patch.object(upstream_guard.craft_rpc, 'CraftMcpClient', side_effect=session),
            patch.object(upstream_guard, 'FILMCRAFT_REQUIRED_TOOLS', ('command_list',)),
            patch.object(upstream_guard, 'FILMCRAFT_REQUIRED_COMMANDS', ()),
            patch.object(upstream_guard, 'EFFECTCRAFT_REQUIRED_TOOLS', ('execute_command', 'list_commands')),
            patch.object(upstream_guard, 'EFFECTCRAFT_REQUIRED_COMMANDS', ('comp.new',)),
            patch.object(upstream_guard.filmcraft_backend, 'find_cli', return_value='filmcraft-cli'),
            patch.object(effectcraft_backend, 'find_cli',
                         side_effect=lambda: os.environ.get('OPENEDIT_EFFECTCRAFT_CLI', 'installed-cli')),
            patch.object(upstream_guard.software_detection, 'detect_backends',
                         return_value={'filmcraft': {}, 'effectcraft': {}, 'ffmpeg': {}}),
            self.assertLogs('craft_rpc'),
        ):
            report = upstream_guard.contract_check(effectcraft_cli='candidate-cli', skip_e2e=True, inventory=True)
        candidate = report['effectcraft']
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(candidate['inventory']['tools'], ['command_list', 'command_run'])
        self.assertEqual(candidate['changes_from_installed']['tool_schemas']['removed'],
                         ['execute_command', 'list_commands'])
        self.assertEqual(candidate['compatibility_from_installed']['installed'], {})
        self.assertEqual(candidate['compatibility_from_installed']['candidate'], candidate['compatibility'])

    def test_effectcraft_upgrade_reports_effect_id_and_metadata_drift_when_both_catalogs_exist(self):
        installed = [
            {'id': 'ec.lost', 'name': 'Old effect', 'category': 'Keying'},
            {'id': 'ec.renamed', 'name': 'Old name', 'category': 'Blur', 'params': [{'id': 'radius'}]},
            {'id': 'ec.moved', 'name': 'Same name', 'category': 'Utility'},
            {'id': 'ec.same', 'name': 'Same effect', 'category': 'Other', 'gpu': False},
        ]
        candidate = [
            {'id': 'ec.new', 'name': 'New effect', 'category': 'Keying'},
            {'id': 'ec.renamed', 'name': 'New name', 'category': 'Blur'},
            {'id': 'ec.moved', 'name': 'Same name', 'category': 'Distort'},
            {'id': 'ec.same', 'name': 'Same effect', 'category': 'Other', 'gpu': True},
        ]
        list_effects = tool('list_effects', {'compact': 'boolean'})
        candidate_rows = candidate

        def session(command):
            path = command[0]
            backend = 'filmcraft' if path == 'filmcraft-cli' else 'effectcraft'
            tools = [RUN, LIST] if backend == 'filmcraft' else [RUN, LIST, EXECUTE, LEGACY_LIST, list_effects]
            client, _ = self.wire_fixture(
                tools, backend=backend, result='[{"id": "comp.new"}]',
                effects=installed if path == 'installed-cli' else candidate_rows,
            )
            return nullcontext(client)

        with (
            patch.object(upstream_guard.craft_rpc, 'CraftMcpClient', side_effect=session),
            patch.object(upstream_guard, 'FILMCRAFT_REQUIRED_TOOLS', ('command_list',)),
            patch.object(upstream_guard, 'FILMCRAFT_REQUIRED_COMMANDS', ()),
            patch.object(upstream_guard, 'EFFECTCRAFT_REQUIRED_TOOLS', ('list_effects',)),
            patch.object(upstream_guard, 'EFFECTCRAFT_REQUIRED_COMMANDS', ()),
            patch.object(upstream_guard.filmcraft_backend, 'find_cli', return_value='filmcraft-cli'),
            patch.object(effectcraft_backend, 'find_cli',
                         side_effect=lambda: os.environ.get('OPENEDIT_EFFECTCRAFT_CLI', 'installed-cli')),
            patch.object(upstream_guard.software_detection, 'detect_backends',
                         return_value={'filmcraft': {}, 'effectcraft': {}, 'ffmpeg': {}}),
        ):
            report = upstream_guard.contract_check(effectcraft_cli='candidate-cli', skip_e2e=True, inventory=True)
            self.assertEqual(report['status'], 'failed')
            self.assertEqual(report['effectcraft']['requires_adaptation'], {
                'effects': ['ec.lost'], 'effect_parameters': {'ec.renamed': ['radius']},
            })
            diff = report['effectcraft']['changes_from_installed']['effects']
            self.assertEqual(diff['added'], ['ec.new'])
            self.assertEqual(diff['removed'], ['ec.lost'])
            self.assertEqual(diff['changed'], ['ec.moved', 'ec.renamed'])
            self.assertEqual(diff['details']['ec.lost'],
                             {'installed': {'name': 'Old effect', 'category': 'Keying'}, 'candidate': None})
            self.assertEqual(diff['details']['ec.moved']['candidate']['category'], 'Distort')
            self.assertEqual(diff['details']['ec.renamed']['candidate']['name'], 'New name')

            candidate_rows = []
            report = upstream_guard.contract_check(effectcraft_cli='candidate-cli', skip_e2e=True, inventory=True)
            self.assertEqual(report['status'], 'failed')
            self.assertEqual(report['effectcraft']['requires_adaptation'], {'catalogs': ['list_effects']})
            self.assertNotIn('effects', report['effectcraft']['changes_from_installed'])
            self.assertNotIn('effects', report['effectcraft']['inventory'])

    @unittest.skipUnless(os.environ.get('OPENEDIT_TEST_REAL_CRAFT') == '1', 'requires the installed EffectCraft CLI')
    def test_real_binary_behind_drift_fixture_through_workbench_and_upgrade_probe(self):
        executable = effectcraft_backend.find_cli()
        steps = [
            {'tool': 'list_commands', 'arguments': {'filter': 'comp.new', 'compact': True}},
            {'tool': 'execute_command', 'arguments': {
                'command': 'comp.new', 'params': {'name': 'Adaptation Fixture', 'width': 160, 'height': 96},
            }},
            {'tool': 'get_comp'},
        ]
        invocation = CatalogDriftClient([executable, 'mcp'])
        with patch.object(craft_tools.craft_rpc, 'CraftMcpClient', return_value=invocation):
            with self.assertLogs('craft_rpc') as logs:
                result = craft_tools.execute('effectcraft', steps)
        self.assertEqual(result['status'], 'passed')
        self.assertEqual([command['id'] for command in result['results'][0]], ['comp.new'])
        self.assertEqual(result['results'][2]['name'], 'Adaptation Fixture')
        self.assertEqual(result['results'][2]['width'], 160)
        self.assertEqual([row['name'] for row in invocation.wire_calls], ['command_list', 'command_run', 'get_comp'])
        self.assertIn('"command": "id"', logs.output[-1])

        with patch.object(upstream_guard.craft_rpc, 'CraftMcpClient', CatalogDriftClient):
            with self.assertLogs('craft_rpc'):
                gate = upstream_guard._probe_craft_contract(
                    'effectcraft', lambda: executable, {},
                    upstream_guard.EFFECTCRAFT_REQUIRED_TOOLS, 'list_commands',
                    upstream_guard.EFFECTCRAFT_REQUIRED_COMMANDS, True,
                )
        self.assertTrue(gate['contract_ok'], gate.get('error'))
        self.assertNotIn('execute_command', gate['inventory']['tools'])
        self.assertNotIn('list_commands', gate['inventory']['tools'])
        self.assertEqual(gate['compatibility']['execute_command']['native_tool'], 'command_run')
        self.assertEqual(gate['compatibility']['list_commands']['native_tool'], 'command_list')


if __name__ == '__main__':
    unittest.main()
