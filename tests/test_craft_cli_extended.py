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


class CraftCliExtendedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.fc = self.root / 'project.fcproj'
        self.ec = self.root / 'project.ecproj'
        self.fc.touch()
        self.ec.touch()

    def test_formats_and_settings_are_routed_to_the_native_switches(self):
        _, options, _, output = craft_cli._selection('filmcraft', 'export', [
            str(self.root / 'captioned' / 'clip.mov'), '--settings',
            '{"format":"h264","audio":{"channels":1},"captionSidecar":"vtt"}',
        ], str(self.fc))
        self.assertEqual(options['--format'], 'h264')
        self.assertIn('--bundle', options)
        self.assertEqual(json.loads(options['--settings']), {
            'multiplexer': 'mov', 'audio': {'channels': 1}, 'captionSidecar': 'vtt',
        })
        self.assertFalse(output.parent.exists())
        _, options, _, _ = craft_cli._selection('effectcraft', 'render', [
            '--out', str(self.root / 'clip.webm'), '--format', 'WebM (VP9 + Opus)', '--webm-codec',
            'av1', '--profile', 'main10', '--keyint', '0', '--audio-bitrate', '48', '--opus-app', 'voice',
        ], str(self.ec))
        self.assertEqual(options['--format'], 'webm')
        self.assertEqual(options['--keyint'], '0')

    def test_ignored_or_incompatible_output_options_fail_before_native(self):
        scenarios = [
            ('filmcraft', 'export', self.fc, [str(self.root / 'clip.mp4'), '--settings', '[]']),
            ('filmcraft', 'export', self.fc, [str(self.root / 'clip.mp4'), '--settings', '{"path":"other.mp4"}']),
            ('filmcraft', 'export', self.fc, [str(self.root / 'clip.mp4'), '--end', '1']),
            ('filmcraft', 'export', self.fc, [str(self.root / 'clip.mp4'), '--format', 'apv']),
            ('effectcraft', 'render', self.ec, ['--queue', '--out', str(self.root / 'batch'), '--start', '0']),
            ('effectcraft', 'render', self.ec, ['--out', str(self.root / 'clip.mp4'), '--webm-codec', 'av1']),
            ('effectcraft', 'render', self.ec, ['--out', str(self.root / 'clip.webm'), '--audio', 'off',
                                               '--audio-bitrate', '64']),
            ('effectcraft', 'render', self.ec, ['--out', str(self.root / 'jpg' / 'still.jpg'), '--quality', 'draft',
                                               '--jpeg-quality', '20']),
            ('effectcraft', 'render', self.ec, ['--out', str(self.root / 'exr' / 'still.exr'), '--exr-depth', '8']),
        ]
        with patch.object(craft_cli, 'find_craft_cli') as find:
            for backend, action, project, args in scenarios:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    craft_cli.execute(backend, action, args, str(project))
        find.assert_not_called()

    def test_gap_in_successful_native_sequence_does_not_publish_any_frame(self):
        delivery = self.root / 'sequence'

        def fake_native(command, _):
            output = Path(next(value.partition('=')[2] for value in command if value.startswith('--out=')))
            first = output.with_name('still_00000.png')
            first.write_bytes(b'fixture 0')
            output.with_name('still_00002.png').write_bytes(b'fixture 2')
            return subprocess.CompletedProcess(command, 0, json.dumps({
                'rendered': [{'output': str(first), 'timing': {'frames': 2}}],
            }), '')

        with patch.object(craft_cli, 'find_craft_cli', return_value='effectcraft-cli'), \
                patch.object(craft_cli, '_native', side_effect=fake_native), \
                patch.object(craft_cli, '_artifact_probe') as probe:
            with self.assertRaisesRegex(RuntimeError, 'consecutive frames'):
                craft_cli.execute('effectcraft', 'render', ['--out', str(delivery / 'still.png')], str(self.ec))
        probe.assert_not_called()
        self.assertFalse(delivery.exists())
        self.assertFalse(list(self.root.glob('.craft-cli-*')))

    def test_sequence_requires_a_decoded_frame_for_every_file(self):
        prefix = self.root / 'shot_[####].png'
        for name in ('shot_0006.png', 'shot_0007.png'):
            (self.root / name).write_bytes(b'fixture')
        with patch.object(craft_cli, '_artifact_probe', return_value={'video_codec': 'png'}), \
                patch.object(craft_cli.core, 'tool', return_value='ffmpeg'), \
                patch.object(craft_cli.core, 'run', return_value=subprocess.CompletedProcess([], 0, 'frame=1\n', '')):
            with self.assertRaisesRegex(RuntimeError, 'did not decode all 2 frames'):
                craft_cli._sequence_receipt(prefix, self.root, 'png', 2, backend='effectcraft')

    def test_existing_queue_delivery_directory_is_preserved(self):
        target = self.root / 'delivery'
        target.mkdir()
        old = target / 'keep.txt'
        old.write_bytes(b'keep')
        with patch.object(craft_cli, 'find_craft_cli') as find, self.assertRaisesRegex(ValueError, 'new directory'):
            craft_cli.execute('effectcraft', 'render', ['--queue', '--out', str(target)], str(self.ec))
        find.assert_not_called()
        self.assertEqual(old.read_bytes(), b'keep')

    def test_replay_stages_relative_files_and_keeps_line_numbers(self):
        media = self.root / 'reference.png'
        media.touch()
        source = self.root / 'journal.jsonl'
        stage = self.root / 'staged.jsonl'
        source.write_text('\n'.join(['# repro', json.dumps({
            'start': {'project': self.ec.name}, 'version': 1, 'allow_errors': True,
        }), json.dumps({
            'command': 'file.import', 'params': {'paths': [media.name]}, 'expect_error': False,
        }), '{"expect_no_error":true}']), encoding='utf-8')
        craft_cli._stage_journal(source, stage)
        blank, head, imp, assertion = stage.read_text(encoding='utf-8').splitlines()
        self.assertEqual(blank, '')
        self.assertEqual(json.loads(head)['start']['project'], str(self.ec))
        self.assertEqual(json.loads(imp)['params']['paths'], [str(media)])
        self.assertEqual(json.loads(assertion), {'expect_no_error': True})
        self.assertIn(self.ec.name, source.read_text(encoding='utf-8'))

    def test_replay_assertions_cannot_turn_writes_or_render_into_queries(self):
        source = self.root / 'journal.jsonl'
        stage = self.root / 'staged.jsonl'
        for command in ('file.saveAs', 'file.runScript', 'renderQueue.render', 'comp.saveFrameAs', 'layer.revealInFinder'):
            for row in ({'command': command}, {'expect': {'query': command}}):
                with self.subTest(row=row), self.assertRaisesRegex(ValueError, 'journal line 2'):
                    source.write_text('{"start":"demo","allow_errors":true}\n' + json.dumps(row), encoding='utf-8')
                    craft_cli._stage_journal(source, stage)
                self.assertFalse(stage.exists())

    def test_gpu_dependency_skip_is_distinct_from_a_failed_job(self):
        def unavailable(*_):
            raise RuntimeError('--gpu: no usable GPU adapter (no Vulkan adapter found)')

        skip = craft_cli_cases._effectcraft_gpu_bench(unavailable)
        self.assertEqual(skip['status'], 'skipped')
        self.assertIn('no Vulkan adapter found', skip['reason'])
        with patch.object(craft_cli_cases, '_commands') as commands:
            self.assertEqual(craft_cli_cases._effectcraft_advanced_3d(unavailable, self.root, skip), skip)
        commands.assert_not_called()

        def failed(*_):
            raise RuntimeError('GPU benchmark exited unexpectedly')

        with self.assertRaisesRegex(RuntimeError, 'exited unexpectedly'):
            craft_cli_cases._effectcraft_gpu_bench(failed)

    def test_software_gpu_is_reported_as_unverified(self):
        def software(operation, params):
            return {
                'status': 'passed', 'backend': 'effectcraft', 'action': 'bench', 'benchmark_stream': 'stderr',
                'result': 'GPU: llvmpipe (Vulkan) — median of 2 runs (ms/frame)',
            }

        report = craft_cli_cases._effectcraft_gpu_bench(software)
        self.assertEqual(report['status'], 'skipped')
        self.assertIn('llvmpipe', report['reason'])


if __name__ == '__main__':
    unittest.main()
