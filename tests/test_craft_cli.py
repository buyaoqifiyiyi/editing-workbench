import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
sys.path.insert(0, str(SCRIPTS))
import craft_cli
import craft_cli_cases


class CraftCliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.ec = self.root / 'a project.ecproj'
        self.ec.touch()

    def test_unsupported_tokens_fail_before_executable_lookup(self):
        cases = [
            ('filmcraft', 'export', ['--list-presets', '--bridge=1234']),
            ('filmcraft', 'export', ['--list-presets', '--', 'x']),
            ('filmcraft', 'probe', ['movie.mp4', '--image-sequence=true']),
            ('filmcraft', 'export', ['--list-presets', 'exec', 'file.open']),
            ('filmcraft', 'export', ['x.mp4', '--preset=--save-as']),
            ('filmcraft', 'probe', ['movie.mp4', '--help']),
            ('effectcraft', 'bench', ['--gpu', '--bridge', '1234']),
            ('effectcraft', 'bench', ['--comp', '--demo']),
            ('effectcraft', 'render-frame', ['--out=file.png', '--out=other.png']),
            ('effectcraft', 'render-frame', ['--out', '\0']),
            ('effectcraft', 'render-frame', ['--frame', '1.2']),
            ('effectcraft', 'render-frame', ['--time', 'nan']),
            ('effectcraft', 'render', ['--out=foo.mov', '--queue']),
            ('effectcraft', 'script', ['example.jsx']),
        ]
        with patch.object(craft_cli, 'find_craft_cli') as find:
            for backend, action, args in cases:
                with self.subTest(backend=backend, action=action, args=args), self.assertRaises(ValueError):
                    craft_cli.execute(backend, action, args)
        find.assert_not_called()

    def test_raw_json_and_repeated_arg_reach_the_same_tokens(self):
        with patch.object(craft_cli, 'execute', return_value={'status': 'passed'}) as execute:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(craft_cli.main(['--backend', 'filmcraft', '--action', 'export',
                                                '--arg=--list-presets', '--arg', 'a ; b']), 0)
                self.assertEqual(craft_cli.main(['--backend', 'filmcraft', '--action', 'export',
                                                '--args', '["--list-presets", "a ; b"]']), 0)
            for call in execute.call_args_list:
                self.assertEqual(call.args, ('filmcraft', 'export', ['--list-presets', 'a ; b'], None))

    def test_prores_policy_only_for_rgba(self):
        out = self.root / 'standalone.mp4'
        _, rgb, _, _ = craft_cli._selection('effectcraft', 'render', [
            '--out', str(out), '--format', 'h264', '--channels', 'rgb', '--audio', 'on',
        ], self.ec.as_posix())
        self.assertEqual(rgb, {'--format': 'h264', '--channels': 'rgb', '--audio': 'on'})
        with self.assertRaisesRegex(ValueError, 'ProRes 4444'):
            craft_cli.execute('effectcraft', 'render', ['--out', str(out), '--channels', 'rgba'], str(self.ec))
        _, overlay, _, _ = craft_cli._selection('effectcraft', 'render', [
            '--out', str(out.with_suffix('.mov')), '--channels', 'rgba',
        ], str(self.ec))
        self.assertEqual(overlay, craft_cli.EC_MOV_OPTIONS)

    def test_benchmark_streams_and_native_failure(self):
        media = self.root / 'clip.mp4'
        media.touch()
        cases = [
            ('filmcraft', 'bench-decode', [str(media)], None, '5 frames', 'warning', 'stdout'),
            ('effectcraft', 'bench', [], str(self.ec), '', 'bench (no cache)', 'stderr'),
        ]
        for backend, action, args, project, stdout, stderr, expected_stream in cases:
            with self.subTest(backend=backend), patch.object(craft_cli, 'find_craft_cli', return_value=f'{backend}-cli'):
                with patch.object(craft_cli, '_native', return_value=subprocess.CompletedProcess([], 0, stdout, stderr)):
                    report = craft_cli.execute(backend, action, args, project)
                    self.assertEqual(report['benchmark_stream'], expected_stream)
                    self.assertEqual(report['result'], stdout or stderr)
                with patch.object(craft_cli, '_native', return_value=subprocess.CompletedProcess([], 1, stdout, stderr)):
                    report = craft_cli.execute(backend, action, args, project)
                    self.assertEqual((report['status'], report['returncode'], report['error']), ('failed', 1, stderr))

    def test_failed_native_or_invalid_alpha_never_publishes_artifact(self):
        out = self.root / 'new.mov'

        def fake_native(command, _):
            staged = Path(next(token.partition('=')[2] for token in command if token.startswith('--out=')))
            self.assertNotEqual(staged, out)
            staged.write_bytes(b'partial')
            return subprocess.CompletedProcess(command, exit_code, '{"rendered": []}', 'native diagnostic')

        args = ['--out', str(out), '--channels', 'rgba']
        with patch.object(craft_cli, 'find_craft_cli', return_value='effectcraft-cli'), \
                patch.object(craft_cli, '_native', side_effect=fake_native), \
                patch.object(craft_cli.core, 'probe', return_value={'video_codec': 'vp9'}) as probe:
            exit_code = 1
            self.assertEqual(craft_cli.execute('effectcraft', 'render', args, str(self.ec))['returncode'], 1)
            probe.assert_not_called()
            exit_code = 0
            with self.assertRaisesRegex(RuntimeError, 'RGBA media check'):
                craft_cli.execute('effectcraft', 'render', args, str(self.ec))
        self.assertFalse(out.exists())
        self.assertEqual(list(self.root.glob('.craft-cli-*')), [])

    def test_effectcraft_benchmark_modes_reject_ignored_options(self):
        for args in (['--ops', '--roto'], ['--ops', '--layers', '8'], ['--roto', '--frames', '241'],
                     ['--adv3d'], ['--gpu', '--play', '3'], ['--roto', '--clip', str(self.root)]):
            with self.subTest(args=args), patch.object(craft_cli, 'find_craft_cli') as find, self.assertRaises(ValueError):
                craft_cli.execute('effectcraft', 'bench', args)
            find.assert_not_called()
        _, gpu, _, _ = craft_cli._selection('effectcraft', 'bench', ['--gpu', '--adv3d', '--n', '1'], None)
        self.assertEqual(gpu, {'--gpu': None, '--adv3d': None, '--n': '1'})

    def test_effectcraft_ops_and_roto_preserve_json_and_model_diagnostics(self):
        def fake_native(command, _, *, env=None):
            if '--ops' in command:
                temp = Path(env['TEMP'])
                self.assertTrue(temp.is_dir())
                (temp / 'sandbox.ecproj').touch()
                result = {'measures': [{'name': 'save'}]}
            else:
                result = [{'tracker': 'classical'}]
            return subprocess.CompletedProcess(command, 0, json.dumps(result), 'model absent')

        with patch.object(craft_cli, 'find_craft_cli', return_value='effectcraft-cli'), \
                patch.object(craft_cli, '_native', side_effect=fake_native) as native:
            ops = craft_cli.execute('effectcraft', 'bench', ['--ops', '--small'])
            self.assertFalse(Path(native.call_args.kwargs['env']['TEMP']).exists())
            roto = craft_cli.execute('effectcraft', 'bench', ['--roto', '--frames', '4'])
        self.assertEqual(ops['benchmark_stream'], 'stdout')
        self.assertEqual(ops['result'], {'measures': [{'name': 'save'}]})
        self.assertEqual(roto['benchmark_stream'], 'stdout')
        self.assertEqual(roto['result'], [{'tracker': 'classical'}])
        self.assertEqual(roto['stderr'], 'model absent')

    def test_existing_output_and_effectcraft_substitution_are_rejected(self):
        out = self.root / 'existing.mp4'
        out.write_bytes(b'keep')
        substitute = self.root / '[compName]'
        substitute.mkdir()
        with patch.object(craft_cli, 'find_craft_cli') as find:
            with self.assertRaisesRegex(ValueError, 'new file'):
                craft_cli.execute('effectcraft', 'render', ['--out', str(out)], str(self.ec))
            with self.assertRaisesRegex(ValueError, 'substitution'):
                craft_cli.execute('effectcraft', 'render', ['--out', str(substitute / 'result.mp4')], str(self.ec))
        find.assert_not_called()
        self.assertEqual(out.read_bytes(), b'keep')

    def test_replay_checks_commands_and_assertion_queries(self):
        journal = self.root / 'unsafe.jsonl'
        for row in [
            {'start': {'project': 'file.ecproj'}},
            {'command': 'file.runScript', 'params': {'path': 'launch.jsx'}},
            {'expect': {'query': 'file.saveAs', 'params': {'path': 'file.ecproj'}}},
            {'start': 'new', 'allow_errors': True},
        ]:
            journal.write_text(json.dumps(row), encoding='utf-8')
            with self.subTest(row=row), patch.object(craft_cli, 'find_craft_cli', return_value='effectcraft-cli'), \
                    patch.object(craft_cli, '_native') as native, \
                    self.assertRaisesRegex(ValueError, 'journal line 1'):
                craft_cli.execute('effectcraft', 'replay', [str(journal)])
            native.assert_not_called()

    def test_bench_failure_keeps_both_template_cases_runnable(self):
        with patch.object(craft_cli_cases, '_discover', return_value={}), \
                patch.object(craft_cli_cases, '_effectcraft_bench_ops', return_value={}), \
                patch.object(craft_cli_cases, '_effectcraft_bench_roto', return_value={}), \
                patch.object(craft_cli_cases, '_filmcraft', side_effect=RuntimeError('independent fixture')), \
                patch.object(craft_cli_cases, '_template_fixture', return_value=(self.ec,) * 4), \
                patch.object(craft_cli_cases, '_effectcraft_bench', side_effect=RuntimeError('missing benchmark')), \
                patch.object(craft_cli_cases, '_template_frame', return_value={}) as frame, \
                patch.object(craft_cli_cases, '_template_movie', return_value={}) as movie, \
                patch.object(craft_cli_cases, '_invalid_values', return_value={}), \
                patch.object(craft_cli_cases, '_effectcraft_standalone', return_value={}), \
                patch.object(craft_cli_cases, '_replay', return_value={}):
            report = craft_cli_cases.verify(lambda *_: None, self.root)
        self.assertEqual(report['cases']['effectcraft-bench']['status'], 'failed')
        self.assertEqual(report['cases']['effectcraft-template-frame']['status'], 'passed')
        self.assertEqual(report['cases']['effectcraft-template-movie']['status'], 'passed')
        frame.assert_called_once()
        movie.assert_called_once()

    def test_verify_extra_files_prunes_empty_effectcraft_cleanup_dirs_only(self):
        stage = self.root / 'stage'
        delivery = self.root / 'delivery'
        stage.mkdir()
        delivery.mkdir()
        empty = stage / '.effectcraft-cleanup-abc123'
        empty.mkdir()
        self.assertEqual(craft_cli._verify_extra_files(stage, delivery, set(), backend='effectcraft'), [])
        self.assertFalse(empty.exists())

        fc_empty = stage / '.effectcraft-cleanup-fc0001'
        fc_empty.mkdir()
        with self.assertRaisesRegex(RuntimeError, 'Unexpected file produced'):
            craft_cli._verify_extra_files(stage, delivery, set(), backend='filmcraft')
        fc_empty.rmdir()

        nonempty = stage / '.effectcraft-cleanup-def456'
        nonempty.mkdir()
        (nonempty / 'leftover.tmp').write_bytes(b'x')
        with self.assertRaisesRegex(RuntimeError, 'Unexpected file produced'):
            craft_cli._verify_extra_files(stage, delivery, set(), backend='effectcraft')
        self.assertTrue(nonempty.exists())


if __name__ == '__main__':
    unittest.main()
