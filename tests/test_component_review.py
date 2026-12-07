import json
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openedit_engine import api

sys.path.insert(0, str(api.RUNTIME / 'scripts'))
import component_review as review


class ComponentReviewTests(unittest.TestCase):
    def test_model_config_is_checked_against_its_git_blob(self):
        content = b'{"mode": "local"}'
        blob = hashlib.sha1(f'blob {len(content)}\0'.encode() + content).hexdigest()
        response = {'sha': 'revision', 'siblings': [{'rfilename': 'config.json', 'blobId': blob}]}
        entry = {'id': 'example', 'files': [{'repo': 'owner/model', 'remote': 'config.json', 'local': 'config.json'}]}
        with tempfile.TemporaryDirectory() as d, patch.object(review.bootstrap, 'default_tools_dir', return_value=Path(d)), \
                patch.object(review, '_response', return_value=json.dumps(response)):
            config = Path(d) / 'config.json'
            config.write_bytes(content)
            self.assertTrue(review._hf_model(entry, 1)[1]['catalog_files']['config.json']['matches_upstream'])
            config.write_bytes(b'{}')
            self.assertFalse(review._hf_model(entry, 1)[1]['catalog_files']['config.json']['matches_upstream'])

    def test_selective_rescan_preserves_decisions_on_partial_failure_and_change(self):
        observations = {
            'hyperframes': ({'revision': 'v1', 'notes': 'first', 'source': 'https://github.com/heygen-com/hyperframes'}, {'installed_version': '1'}),
            'gsap': ({'revision': '1', 'source': 'https://registry.npmjs.org/gsap/latest'}, {}),
        }

        def observe(name, timeout):
            value = observations[name]
            if isinstance(value, OSError):
                raise value
            return value

        with tempfile.TemporaryDirectory() as temp, patch.object(review, '_observe', side_effect=observe):
            first = review.scan(['hyperframes'], temp, 2)
            path = Path(first['ledger'])
            data = json.loads(path.read_text(encoding='utf-8'))
            assessed = data['components']['hyperframes']['history'][0]
            assessed.update(decision='verified', impact='Text overlay', evidence='overlay.json')
            path.write_text(json.dumps(data), encoding='utf-8')
            observations['gsap'] = OSError('offline')
            second = review.scan(['hyperframes'], temp, 2)
            self.assertEqual(second['components']['hyperframes']['evidence'], 'overlay.json')
            self.assertEqual(second['errors'], {'gsap': 'offline'})
            observations['hyperframes'][0]['notes'] = 'revised notes'
            review.scan(['hyperframes'], temp, 2)
            saved = json.loads(path.read_text(encoding='utf-8'))['components']
            self.assertEqual(saved['hyperframes']['history'][0], assessed)
            self.assertEqual(saved['hyperframes']['history'][1]['decision'], 'pending')
            self.assertEqual(saved['gsap']['history'][0]['upstream']['revision'], '1')

    def test_model_revision_distinguishes_repo_additions_from_used_weights(self):
        component = {}
        current = dict(revision='a', files={'model.onnx': {'sha256': 'one'}}, repository_files=['model.onnx'])
        review._record(component, current, {}, 'first')
        next_version = dict(current, revision='b', repository_files=['model.onnx', 'variant.onnx'])
        second = review._record(component, next_version, {}, 'second')
        self.assertEqual(second['changed_catalog_files'], [])
        self.assertEqual(second['added_repository_files'], ['variant.onnx'])
        third = review._record(component, dict(next_version, revision='c', files={'model.onnx': {'sha256': 'two'}}), {}, 'third')
        self.assertEqual(third['changed_catalog_files'], ['model.onnx'])

    def test_schema_and_catalog_cover_model_components(self):
        self.assertEqual(api.arguments_from_params('upstream-check', {'components': ['scenes', 'models']}),
                         ['--components', 'scenes', 'models'])
        untracked = set(review.bootstrap.CATALOG_BY_ID) - review.OPERATIONS.keys()
        self.assertEqual(untracked, {'filmcraft', 'effectcraft', 'pyscenedetect'})
        for operations in review.OPERATIONS.values():
            self.assertFalse(set(operations.split(', ')) - api.operations().keys())

    def test_peripheral_cli_components_observe_and_isolate_from_models(self):
        self.assertEqual(
            api.arguments_from_params(
                'upstream-check',
                {'components': ['ffmpeg', 'hyperframes', 'scenes', 'gflow', 'colab', 'deepfilternet']},
            ),
            ['--components', 'ffmpeg', 'hyperframes', 'scenes', 'gflow', 'colab', 'deepfilternet'],
        )
        releases = {
            'ffroliva/gflow-cli': {'tag_name': 'v0.115.0', 'html_url': 'https://github.com/ffroliva/gflow-cli/releases/tag/v0.115.0', 'body': 'notes'},
            'Rikorose/DeepFilterNet': {'tag_name': 'v0.5.6', 'html_url': 'https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6', 'body': ''},
        }
        cli_outputs = {
            'gflow.exe': 'gflow, version 0.114.0\n',
            'deep-filter.exe': 'deep_filter 0.5.6\n',
            'colab.exe': 'Version: 0.8.0\n',
        }

        class FakeProc:
            def __init__(self, stdout):
                self.returncode = 0
                self.stdout = stdout
                self.stderr = ''

        def fake_run(cmd, **_kwargs):
            return FakeProc(cli_outputs[Path(cmd[0]).name])

        with patch.object(review.guard, '_github_json', side_effect=lambda repo, _ep, timeout=15: releases[repo]), \
                patch.object(review, '_response', return_value=json.dumps({'info': {'version': '0.8.1'}})), \
                patch.object(review.runtime_paths, 'discover_gflow_cli', return_value=Path('C:/bin/gflow.exe')), \
                patch.object(review.runtime_paths, 'discover_deepfilter_cli', return_value=Path('C:/bin/deep-filter.exe')), \
                patch.object(review.runtime_paths, 'discover_colab_cli', return_value=Path('C:/bin/colab.exe')), \
                patch.object(review.subprocess, 'run', side_effect=fake_run):
            gf_up, gf_loc = review._observe('gflow', 5)
            df_up, df_loc = review._observe('deepfilternet', 5)
            cb_up, cb_loc = review._observe('colab', 5)
        self.assertEqual((gf_up['revision'], gf_loc['installed_version']), ('v0.115.0', '0.114.0'))
        self.assertEqual((df_up['revision'], df_loc['installed_version']), ('v0.5.6', '0.5.6'))
        self.assertEqual((cb_up['revision'], cb_loc['installed_version']), ('0.8.1', '0.8.0'))

        with patch.object(review.runtime_paths, 'discover_deepfilter_cli', return_value=None), \
                patch.object(review.guard, '_github_json', return_value=releases['Rikorose/DeepFilterNet']):
            _, df_missing = review._observe('deepfilternet', 5)
        self.assertEqual(df_missing, {'installed': False, 'path': None, 'installed_version': None})

        comp = {}
        review._record(comp, {'revision': '0.8.0', 'source': 'https://pypi.org/project/google-colab-cli/0.8.0/'}, {}, 't1')
        bumped = review._record(comp, {'revision': '0.8.1', 'source': 'https://pypi.org/project/google-colab-cli/0.8.1/'}, {}, 't2')
        self.assertEqual(bumped['compare'], 'https://github.com/googlecolab/google-colab-cli/compare/v0.8.0...v0.8.1')

        seen = []
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(review, '_observe', side_effect=lambda name, _t: (seen.append(name) or ({'revision': 'r', 'source': 'https://example.com'}, {}))):
            review.scan(['models'], temp, 5)
            self.assertFalse({'gflow', 'colab', 'deepfilternet'} & set(seen))
            seen.clear()
            review.scan(['gflow', 'colab', 'deepfilternet'], temp, 5)
            self.assertEqual(seen, ['gflow', 'colab', 'deepfilternet'])
