"""Voiceover validation, atomic delivery and cleanup through unittest; real Piper synthesis is opt-in."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import voiceover  # noqa: E402


def make_voice(root):
    model = root / 'voice.onnx'
    model.write_bytes(b'fake-onnx-weights')
    Path(str(model) + '.json').write_text(
        json.dumps({'espeak': {'voice': 'zh'}, 'sample_rate': 22050}), encoding='utf-8')
    return model


def write_wav(path, *, channels=1, width=2, rate=22050, frames=2205):
    with wave.open(str(path), 'wb') as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(b'\x00' * frames * width * channels)


def fake_synthesis(command, text, timeout):
    write_wav(Path(command[-1]))
    return subprocess.CompletedProcess(command, 0, '', '')


def args_for(root, **overrides):
    values = {'text': '你好，这是一段旁白。', 'model': str(root / 'voice.onnx'),
              'out': str(root / 'out' / 'narration.wav'), 'piper': str(root / 'piper.exe'), 'timeout': 60.0}
    values.update(overrides)
    return argparse.Namespace(**values)


class VoiceoverDelivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='oe-voiceover-test-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = make_voice(self.root)
        (self.root / 'piper.exe').write_bytes(b'fake')
        (self.root / 'out').mkdir()

    def test_success_delivers_wav_and_report(self):
        with patch('voiceover.run_piper', side_effect=fake_synthesis) as runner:
            report = voiceover.run_voiceover(args_for(self.root))
        out = self.root / 'out' / 'narration.wav'
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['out'], str(out.resolve()))
        self.assertEqual(report['audio']['sample_rate'], 22050)
        self.assertEqual(report['audio']['seconds'], 0.1)
        self.assertEqual(report['model']['sha256'], voiceover.file_hash.sha256(self.model))
        self.assertTrue(out.is_file())
        self.assertEqual(sorted(path.name for path in (self.root / 'out').iterdir()), ['narration.wav'])
        command, text, timeout = runner.call_args[0]
        self.assertIn('--model', command)
        self.assertIn('--output_file', command)
        self.assertEqual(text, '你好，这是一段旁白。\n')
        self.assertEqual(timeout, 60.0)

    def test_existing_output_rejected_before_synthesis(self):
        out = self.root / 'out' / 'narration.wav'
        write_wav(out)
        before = out.read_bytes()
        with patch('voiceover.run_piper', side_effect=AssertionError('must not run')):
            with self.assertRaisesRegex(ValueError, 'already exists'):
                voiceover.run_voiceover(args_for(self.root))
        self.assertEqual(out.read_bytes(), before)

    def test_failure_leaves_no_half_file(self):
        with patch('voiceover.run_piper', side_effect=ValueError('piper failed: boom')):
            with self.assertRaisesRegex(ValueError, 'piper failed'):
                voiceover.run_voiceover(args_for(self.root))
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_timeout_leaves_no_half_file(self):
        with patch('voiceover.run_piper', side_effect=subprocess.TimeoutExpired('piper', 60)):
            with self.assertRaises(subprocess.TimeoutExpired):
                voiceover.run_voiceover(args_for(self.root))
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_invalid_wav_written_by_piper_is_cleaned(self):
        def truncated(command, text, timeout):
            Path(command[-1]).write_bytes(b'RIFFxxxxWAVE')
            return subprocess.CompletedProcess(command, 0, '', '')
        with patch('voiceover.run_piper', side_effect=truncated):
            with self.assertRaises(Exception):
                voiceover.run_voiceover(args_for(self.root))
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_stereo_wav_rejected(self):
        def stereo(command, text, timeout):
            write_wav(Path(command[-1]), channels=2)
            return subprocess.CompletedProcess(command, 0, '', '')
        with patch('voiceover.run_piper', side_effect=stereo):
            with self.assertRaisesRegex(ValueError, 'mono 16-bit'):
                voiceover.run_voiceover(args_for(self.root))
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_empty_wav_rejected(self):
        def empty(command, text, timeout):
            write_wav(Path(command[-1]), frames=0)
            return subprocess.CompletedProcess(command, 0, '', '')
        with patch('voiceover.run_piper', side_effect=empty):
            with self.assertRaisesRegex(ValueError, 'empty or truncated'):
                voiceover.run_voiceover(args_for(self.root))
        self.assertEqual(list((self.root / 'out').iterdir()), [])

    def test_empty_text_rejected(self):
        with self.assertRaisesRegex(ValueError, 'nonempty'):
            voiceover.run_voiceover(args_for(self.root, text='   '))

    def test_missing_model_rejected(self):
        with self.assertRaisesRegex(ValueError, 'not a file'):
            voiceover.run_voiceover(args_for(self.root, model=str(self.root / 'absent.onnx')))

    def test_missing_config_rejected(self):
        Path(str(self.model) + '.json').unlink()
        with self.assertRaisesRegex(ValueError, 'config missing'):
            voiceover.run_voiceover(args_for(self.root))

    def test_out_must_be_wav(self):
        with self.assertRaisesRegex(ValueError, r'\.wav'):
            voiceover.run_voiceover(args_for(self.root, out=str(self.root / 'out' / 'narration.mp3')))

    def test_missing_output_dir_rejected(self):
        with self.assertRaisesRegex(ValueError, 'directory does not exist'):
            voiceover.run_voiceover(args_for(self.root, out=str(self.root / 'absent' / 'narration.wav')))

    def test_bad_timeout_rejected(self):
        with self.assertRaises(ValueError):
            voiceover.run_voiceover(args_for(self.root, timeout=0))

    def test_main_failure_json_contract(self):
        buffer = io.StringIO()
        argv = ['--text', '你好', '--model', str(self.model), '--out', str(self.root / 'out' / 'x.wav')]
        with patch('voiceover.run_voiceover', side_effect=ValueError('bad')), contextlib.redirect_stdout(buffer):
            code = voiceover.main(argv)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(buffer.getvalue())['status'], 'failed')


class PiperResolution(unittest.TestCase):
    def test_explicit_missing_executable_rejected(self):
        with self.assertRaisesRegex(ValueError, 'not a file'):
            voiceover.resolve_piper('Z:/definitely/missing/piper.exe')

    def test_env_override_used(self):
        with tempfile.TemporaryDirectory(prefix='oe-voiceover-env-') as folder:
            exe = Path(folder) / 'piper.exe'
            exe.write_bytes(b'fake')
            with patch.dict(os.environ, {'OPENEDIT_PIPER': str(exe)}):
                self.assertEqual(voiceover.resolve_piper(None), [str(exe.resolve())])

    def test_module_fallback(self):
        with patch('voiceover.editor.tool_path', return_value=None), \
                patch('voiceover.importlib.util.find_spec', return_value=object()):
            command = voiceover.resolve_piper(None)
        self.assertEqual(command[1:], ['-m', 'piper'])

    def test_no_backend_available(self):
        with patch('voiceover.editor.tool_path', return_value=None), \
                patch('voiceover.importlib.util.find_spec', return_value=None):
            with self.assertRaisesRegex(ValueError, 'piper-tts'):
                voiceover.resolve_piper(None)


@unittest.skipUnless(os.environ.get('OPENEDIT_VOICEOVER_E2E_PIPER') and os.environ.get('OPENEDIT_VOICEOVER_E2E_MODEL'),
                     'set OPENEDIT_VOICEOVER_E2E_PIPER and OPENEDIT_VOICEOVER_E2E_MODEL to run real synthesis')
class RealPiperSynthesis(unittest.TestCase):
    def test_chinese_voiceover(self):
        with tempfile.TemporaryDirectory(prefix='oe-voiceover-e2e-') as folder:
            out = Path(folder) / 'narration.wav'
            args = argparse.Namespace(
                text='今天天气很好，我们一起去公园散步。',
                model=os.environ['OPENEDIT_VOICEOVER_E2E_MODEL'],
                out=str(out),
                piper=os.environ['OPENEDIT_VOICEOVER_E2E_PIPER'],
                timeout=300.0)
            report = voiceover.run_voiceover(args)
            self.assertEqual(report['status'], 'passed')
            self.assertGreater(report['audio']['seconds'], 1.0)
            self.assertTrue(out.is_file())
            with wave.open(str(out), 'rb') as handle:
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getsampwidth(), 2)
                self.assertGreater(handle.getnframes(), 0)


if __name__ == '__main__':
    unittest.main()
