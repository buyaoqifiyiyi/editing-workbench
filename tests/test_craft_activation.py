"""Isolated unit tests for pinned-pair detection and atomic craft activation rollback."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine import api
from openedit_engine import software_detection as detection

SCRIPTS = str(api.RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import craft_activation
import file_hash
import upstream_guard

FC_EXE = 'filmcraft-cli.exe' if os.name == 'nt' else 'filmcraft-cli'
EC_EXE = 'effectcraft-cli.exe' if os.name == 'nt' else 'effectcraft-cli'


def _exe(app_id):
    return FC_EXE if app_id == 'filmcraft' else EC_EXE


def _rel(app_id, version):
    return f'{app_id}-{version}/{_exe(app_id)}'


def _version_from_path(path):
    return detection._PATH_SEMVER_RE.search(str(path)).group(1)


class CraftActivationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.tools_root = self.root / 'OpenEditTools'
        self.state_path = self.tools_root / 'upstream-state.json'
        self.env_patch = patch.dict(os.environ, {
            'LOCALAPPDATA': str(self.root),
            'OPENEDIT_FILMCRAFT_CLI': '',
            'OPENEDIT_FILMCRAFT_ROOT': '',
            'OPENEDIT_EFFECTCRAFT_CLI': '',
            'OPENEDIT_EFFECTCRAFT_ROOT': '',
            'OPENEDIT_FFMPEG': '',
            'OPENEDIT_FFPROBE': '',
            'ProgramFiles': str(self.root / 'pf'),
            'ProgramFiles(x86)': str(self.root / 'pf86'),
        })
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def make_cli(self, app_id, version, payload=None):
        path = self.tools_root / _rel(app_id, version)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload if payload is not None else f'{app_id}-{version}-fixture'.encode('utf-8'))
        return path

    def write_state(self, state):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')

    def read_state(self):
        return json.loads(self.state_path.read_text(encoding='utf-8'))

    def detect(self):
        with patch.object(detection.shutil, 'which', return_value=None), \
                patch.object(detection, '_query_cli_version', side_effect=_version_from_path), \
                patch.object(detection, '_tool_path', return_value=None):
            return detection.detect_backends()

    def build_pair_state(self):
        paths = {
            ('filmcraft', 'old'): self.make_cli('filmcraft', '0.20.1'),
            ('filmcraft', 'new'): self.make_cli('filmcraft', '0.21.0'),
            ('effectcraft', 'old'): self.make_cli('effectcraft', '0.24.1'),
            ('effectcraft', 'new'): self.make_cli('effectcraft', '0.25.1'),
        }
        versions = {'filmcraft': ('0.20.1', '0.21.0'), 'effectcraft': ('0.24.1', '0.25.1')}
        state = {
            'schema_version': 1,
            'checked_at': '2026-11-30T00:00:00Z',
            'last_seen_tags': {'filmcraft': 'v0.21.0', 'effectcraft': 'v0.25.1'},
            'active_pair': {app: _rel(app, new) for app, (_, new) in versions.items()},
            'previous_pair': {app: _rel(app, old) for app, (old, _) in versions.items()},
            'verified_versions': {
                app: {'version': new, 'tag': f'v{new}', 'cli_sha256': file_hash.sha256(paths[(app, 'new')])}
                for app, (_, new) in versions.items()
            },
            'previous_verified_versions': {
                app: {'version': old, 'tag': f'v{old}', 'cli_sha256': file_hash.sha256(paths[(app, 'old')])}
                for app, (old, _) in versions.items()
            },
            'failed_versions': {},
            'custom_audit_field': {'keep': True},
        }
        self.write_state(state)
        return paths, state

    def test_legacy_state_and_missing_state_keep_semver_scan(self):
        self.make_cli('filmcraft', '0.20.1')
        newest = self.make_cli('filmcraft', '0.21.0')
        self.make_cli('effectcraft', '0.24.1')
        self.write_state({'schema_version': 1, 'verified_versions': {'filmcraft': {'version': '0.20.1'}}})
        self.assertEqual(self.detect()['filmcraft']['path'], str(newest.resolve()))
        self.state_path.unlink()
        self.assertEqual(self.detect()['filmcraft']['path'], str(newest.resolve()))

    def test_active_pair_pins_older_version_over_newer(self):
        paths, state = self.build_pair_state()
        state['active_pair'], state['previous_pair'] = state['previous_pair'], state['active_pair']
        self.write_state(state)
        backends = self.detect()
        self.assertEqual(backends['filmcraft']['path'], str(paths[('filmcraft', 'old')].resolve()))
        self.assertEqual(backends['filmcraft']['version'], '0.20.1')
        self.assertEqual(backends['effectcraft']['path'], str(paths[('effectcraft', 'old')].resolve()))
        with patch.object(detection.shutil, 'which', return_value=None):
            self.assertEqual(detection.find_craft_cli('filmcraft'), str(paths[('filmcraft', 'old')].resolve()))

    def test_explicit_cli_and_path_take_priority_over_active_pair(self):
        paths, _ = self.build_pair_state()
        explicit = self.root / 'custom' / FC_EXE
        explicit.parent.mkdir(parents=True, exist_ok=True)
        explicit.write_bytes(b'explicit')
        with patch.dict(os.environ, {'OPENEDIT_FILMCRAFT_CLI': str(explicit)}), \
                patch.object(detection.shutil, 'which', return_value=None), \
                patch.object(detection, '_query_cli_version', side_effect=_version_from_path):
            self.assertEqual(detection.find_craft_cli('filmcraft'), str(explicit.resolve()))
        with patch.object(detection.shutil, 'which', return_value=str(paths[('filmcraft', 'old')])):
            self.assertEqual(detection.find_craft_cli('filmcraft'), str(paths[('filmcraft', 'old')].resolve()))

    def test_invalid_active_pair_blocks_silent_fallback(self):
        paths, state = self.build_pair_state()
        before = self.state_path.read_bytes()
        invalid_values = [
            _rel('filmcraft', '9.9.9'),
            '../outside/' + FC_EXE,
            str(paths[('filmcraft', 'new')]),
            'filmcraft-0.20.1/other.exe',
            'filmcraft-0.20.1/bin/../' + FC_EXE,
            None,
        ]
        for value in invalid_values:
            with self.subTest(value=value):
                broken = json.loads(before.decode('utf-8'))
                broken['active_pair']['filmcraft'] = value
                self.write_state(broken)
                with patch.object(detection.shutil, 'which', return_value=None):
                    with self.assertRaises(ValueError):
                        detection.find_craft_cli('filmcraft')
                info = self.detect()['filmcraft']
                self.assertEqual(info['state'], 'invalid_active_pair')
                self.assertFalse(info['selectable'])
                self.assertIsNone(info['path'])
        self.write_state({**state, 'active_pair': ['not', 'a', 'dict']})
        self.assertEqual(self.detect()['filmcraft']['state'], 'invalid_active_pair')

    def test_empty_active_pair_and_unreadable_state_block_silent_fallback(self):
        self.make_cli('filmcraft', '0.20.1')
        self.make_cli('filmcraft', '0.21.0')
        self.make_cli('effectcraft', '0.24.1')
        for pair in ({}, None, {'filmcraft': _rel('filmcraft', '0.20.1')}):
            with self.subTest(pair=pair):
                self.write_state({'schema_version': 1, 'active_pair': pair})
                info = self.detect()['filmcraft']
                self.assertEqual(info['state'], 'invalid_active_pair')
                self.assertIsNone(info['path'])
        for raw in ('{broken json', '[1, 2, 3]', '"text"'):
            with self.subTest(raw=raw):
                self.state_path.write_text(raw, encoding='utf-8')
                with patch.object(detection.shutil, 'which', return_value=None):
                    with self.assertRaises(ValueError):
                        detection.find_craft_cli('filmcraft')
                self.assertEqual(self.detect()['filmcraft']['state'], 'invalid_active_pair')
        self.state_path.unlink()
        self.assertEqual(self.detect()['filmcraft']['state'], 'available')

    @unittest.skipUnless(os.name == 'nt', 'junction escape check is Windows-specific')
    def test_resolve_pair_rejects_junction_escape_out_of_component_dir(self):
        import _winapi
        _, state = self.build_pair_state()
        outside = self.tools_root / 'elsewhere'
        outside.mkdir(parents=True, exist_ok=True)
        (outside / FC_EXE).write_bytes(b'outside')
        junction = self.tools_root / 'filmcraft-0.20.1' / 'redirect'
        _winapi.CreateJunction(str(outside), str(junction))
        self.addCleanup(junction.unlink)
        pair = {**state['active_pair'], 'filmcraft': f'filmcraft-0.20.1/redirect/{FC_EXE}'}
        with self.assertRaisesRegex(ValueError, '真实目标'):
            detection.resolve_active_pair(self.tools_root, pair)

    def test_resolve_active_pair_interface(self):
        paths, state = self.build_pair_state()
        resolved = detection.resolve_active_pair(self.tools_root, state['active_pair'])
        self.assertEqual(set(resolved), {'filmcraft', 'effectcraft'})
        self.assertEqual(resolved['filmcraft'], paths[('filmcraft', 'new')].resolve())
        self.assertEqual(resolved['effectcraft'], paths[('effectcraft', 'new')].resolve())
        for bad_pair in (
            None,
            {},
            {'filmcraft': state['active_pair']['filmcraft']},
            {**state['active_pair'], 'effectcraft': ''},
            {**state['active_pair'], 'filmcraft': FC_EXE},
            {**state['active_pair'], 'filmcraft': 'effectcraft-0.24.1/' + FC_EXE},
        ):
            with self.subTest(bad_pair=bad_pair):
                with self.assertRaises(ValueError):
                    detection.resolve_active_pair(self.tools_root, bad_pair)

    def test_rollback_swaps_records_tags_and_clears_previous(self):
        paths, state = self.build_pair_state()
        result = craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(result['status'], 'rolled_back')
        self.assertEqual(result['rolled_back'], ['filmcraft', 'effectcraft'])
        self.assertEqual(result['active_pair'], state['previous_pair'])
        self.assertEqual(result['rolled_back_tags'], {'filmcraft': 'v0.21.0', 'effectcraft': 'v0.25.1'})
        saved = self.read_state()
        self.assertEqual(saved['active_pair'], state['previous_pair'])
        self.assertEqual(saved['verified_versions'], state['previous_verified_versions'])
        self.assertEqual(saved['previous_pair'], {})
        self.assertEqual(saved['rolled_back_tags'], {'filmcraft': 'v0.21.0', 'effectcraft': 'v0.25.1'})
        self.assertEqual(saved['last_upgrade_summary']['status'], 'rolled_back')
        self.assertEqual(saved['last_upgrade_summary']['rolled_back'], ['filmcraft', 'effectcraft'])
        self.assertEqual(saved['last_seen_tags'], state['last_seen_tags'])
        self.assertEqual(saved['custom_audit_field'], {'keep': True})
        backends = self.detect()
        self.assertEqual(backends['filmcraft']['path'], str(paths[('filmcraft', 'old')].resolve()))
        self.assertEqual(backends['effectcraft']['path'], str(paths[('effectcraft', 'old')].resolve()))
        after = self.state_path.read_bytes()
        with self.assertRaises(ValueError):
            craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(self.state_path.read_bytes(), after)

    def test_rollback_rejects_hash_mismatch_without_writing(self):
        paths, state = self.build_pair_state()
        before = self.state_path.read_bytes()
        paths[('filmcraft', 'old')].write_bytes(b'tampered-previous')
        with self.assertRaisesRegex(ValueError, 'previous_verified_versions'):
            craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(self.state_path.read_bytes(), before)
        missing_hash = json.loads(before.decode('utf-8'))
        del missing_hash['previous_verified_versions']['filmcraft']['cli_sha256']
        self.write_state(missing_hash)
        before = self.state_path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'cli_sha256'):
            craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(self.state_path.read_bytes(), before)

    def test_rollback_recovers_when_active_corrupt_or_missing(self):
        paths, state = self.build_pair_state()
        paths[('filmcraft', 'new')].write_bytes(b'corrupted-active')
        result = craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(result['status'], 'rolled_back')
        self.assertEqual(result['rolled_back'], ['filmcraft', 'effectcraft'])
        self.assertTrue(result['active_condition']['filmcraft']['path_ok'])
        self.assertFalse(result['active_condition']['filmcraft']['sha256_ok'])
        self.assertTrue(result['active_condition']['effectcraft']['sha256_ok'])
        self.assertEqual(self.read_state()['active_pair'], state['previous_pair'])

        paths, state = self.build_pair_state()
        paths[('effectcraft', 'new')].unlink()
        result = craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(result['rolled_back'], ['filmcraft', 'effectcraft'])
        self.assertFalse(result['active_condition']['effectcraft']['path_ok'])
        self.assertIsNotNone(result['active_condition']['effectcraft']['error'])
        self.assertEqual(result['rolled_back_tags']['effectcraft'], 'v0.25.1')
        self.assertEqual(self.read_state()['active_pair'], state['previous_pair'])

        paths, state = self.build_pair_state()
        del state['verified_versions']
        self.write_state(state)
        result = craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(result['rolled_back_tags'], {'filmcraft': 'v0.21.0', 'effectcraft': 'v0.25.1'})
        self.assertFalse(result['active_condition']['filmcraft']['sha256_ok'])

    def test_rollback_rejects_invalid_paths_and_missing_records(self):
        _, state = self.build_pair_state()
        before = self.state_path.read_bytes()
        broken = json.loads(before.decode('utf-8'))
        broken['previous_pair']['filmcraft'] = _rel('filmcraft', '9.9.9')
        self.write_state(broken)
        broken_before = self.state_path.read_bytes()
        with self.assertRaises(ValueError):
            craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(self.state_path.read_bytes(), broken_before)
        broken = json.loads(before.decode('utf-8'))
        del broken['previous_verified_versions']
        self.write_state(broken)
        with self.assertRaisesRegex(ValueError, 'previous_verified_versions'):
            craft_activation.rollback(self.tools_root, self.state_path)
        broken = json.loads(before.decode('utf-8'))
        broken['previous_pair'] = {}
        self.write_state(broken)
        with self.assertRaisesRegex(ValueError, 'previous_pair'):
            craft_activation.rollback(self.tools_root, self.state_path)
        self.assertNotEqual(self.read_state()['active_pair'], state['previous_pair'])

    def test_rollback_partial_change_only_reports_changed_app(self):
        paths, state = self.build_pair_state()
        same = state['active_pair']['filmcraft']
        state['previous_pair']['filmcraft'] = same
        state['previous_verified_versions']['filmcraft'] = dict(state['verified_versions']['filmcraft'])
        self.write_state(state)
        result = craft_activation.rollback(self.tools_root, self.state_path)
        self.assertEqual(result['rolled_back'], ['effectcraft'])
        self.assertEqual(result['rolled_back_tags'], {'effectcraft': 'v0.25.1'})
        saved = self.read_state()
        self.assertEqual(saved['active_pair']['filmcraft'], same)
        self.assertEqual(saved['active_pair']['effectcraft'], _rel('effectcraft', '0.24.1'))
        identical = self.read_state()
        identical['previous_pair'] = dict(identical['active_pair'])
        identical['previous_verified_versions'] = dict(identical['verified_versions'])
        self.write_state(identical)
        with self.assertRaisesRegex(ValueError, '无需回退'):
            craft_activation.rollback(self.tools_root, self.state_path)

    def test_rollback_readback_detects_inconsistent_write(self):
        _, state = self.build_pair_state()
        original_write = upstream_guard._write_json_atomic

        def corrupt_write(path, payload):
            corrupted = dict(payload)
            corrupted['active_pair'] = dict(state['active_pair'])
            original_write(path, corrupted)

        with patch.object(upstream_guard, '_write_json_atomic', side_effect=corrupt_write):
            with self.assertRaises(RuntimeError):
                craft_activation.rollback(self.tools_root, self.state_path)


if __name__ == '__main__':
    unittest.main()
