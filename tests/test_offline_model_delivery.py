import errno
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from openedit_engine import api

SCRIPTS = str(api.RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import cloud_runtime
import music_structure_worker
import transcribe


class OfflineSubtitleDelivery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        source = self.root / 'speech.wav'
        source.write_bytes(b'mock audio')
        (self.root / 'model.bin').write_bytes(b'mock weights')
        self.args = SimpleNamespace(input=str(source), out=str(self.root / 'out'), model=str(self.root),
                                    language='zh', beam_size=5, compute_type=None, threads=0, no_vad=False,
                                    word_timestamps=False, max_seconds=None, verbose=False)
        self.segment = SimpleNamespace(start=0.2, end=1.05, text=' Segment', avg_logprob=-0.1,
                                       no_speech_prob=0.0, compression_ratio=1.1, words=[])
        info = SimpleNamespace(language='zh', language_probability=1.0, duration=1.0, duration_after_vad=1.0)
        self.model = SimpleNamespace(supported_languages=['en', 'zh'],
                                     transcribe=Mock(return_value=([self.segment], info)))
        for mock in (patch.object(cloud_runtime, 'maybe_route_to_cloud', return_value=None),
                     patch.object(transcribe, 'decode', return_value=np.zeros(transcribe.RATE)),
                     patch.object(transcribe, 'load_model', return_value=(self.model, 0.0))):
            mock.start()
            self.addCleanup(mock.stop)

    def test_translate_bounds_srt_and_labels_target(self):
        self.args.task = 'translate'
        report = transcribe.run_transcription(self.args)
        self.assertEqual(self.model.transcribe.call_args.kwargs['task'], 'translate')
        self.assertEqual(report['info']['language'], 'zh')
        self.assertEqual(report['info']['target_language'], 'en')
        self.assertEqual(report['segments'][0]['end'], 1.0)
        self.assertIn('00:00:00,200 --> 00:00:01,000', (self.root / 'out/字幕.srt').read_text(encoding='utf-8'))

    def test_translation_refuses_word_alignment_and_english_only_models(self):
        self.args.task = 'translate'
        self.args.word_timestamps = True
        with self.assertRaisesRegex(ValueError, 'segment timestamps'):
            transcribe.run_transcription(self.args)
        self.args.word_timestamps = False
        self.model.supported_languages = ['en']
        with self.assertRaisesRegex(ValueError, 'multilingual'):
            transcribe.run_transcription(self.args)
        self.model.transcribe.assert_not_called()
        self.assertFalse((self.root / 'out').exists())

    def test_rough_cut_can_fall_back_without_emitting_invalid_words(self):
        self.args.word_timestamps = True
        self.segment.end = 0.8
        self.segment.words = [SimpleNamespace(word=' Segment', start=0.2, end=0.2, probability=1.0)]
        with self.assertRaisesRegex(ValueError, 'nonpositive duration'):
            transcribe.run_transcription(self.args)
        self.assertFalse((self.root / 'out').exists())

        report = transcribe.run_transcription(self.args, allow_segment_fallback=True)
        self.assertEqual(report['params']['level'], 'segment')
        self.assertFalse(report['params']['word_timestamps'])
        self.assertIn('nonpositive duration', report['word_timing_warning'])
        self.assertNotIn('words', report['segments'][0])
        self.assertNotIn('词级字幕.srt', report['files'])
        self.assertIn('字幕.srt', report['files'])


class OfflineMusicWorker(unittest.TestCase):
    def test_worker_uses_supplied_stems_and_pinned_local_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            snapshot = root / ('1' * 40)
            snapshot.mkdir()
            filenames = {f'harmonix-fold{i}': f'harmonix-fold{i}-fixture.pth' for i in range(8)}
            for filename in filenames.values():
                (snapshot / filename).write_bytes(filename.encode())
            (snapshot / 'other-model.pth').write_bytes(b'unrelated weights')
            stem_dir = root / 'stems'
            stem_dir.mkdir()
            names = ('bass', 'drums', 'other', 'vocals')
            for name in names:
                (stem_dir / f'stem-{name}.wav').write_bytes(name.encode())
            out = root / 'result.json'

            def analyze(**kwargs):
                self.assertEqual(os.environ['HF_HUB_OFFLINE'], '1')
                repo = Path(os.environ['HF_HUB_CACHE']) / 'models--taejunkim--allinone'
                self.assertEqual((repo / 'refs/main').read_text(encoding='ascii'), snapshot.name)
                staged = repo / 'snapshots' / snapshot.name
                self.assertEqual({p.name for p in staged.iterdir()}, set(filenames.values()))
                for filename in filenames.values():
                    self.assertEqual((staged / filename).read_bytes(), filename.encode())
                    self.assertEqual(os.path.samefile(staged / filename, snapshot / filename), link_error is None)
                self.assertNotIn('paths', kwargs)
                self.assertEqual(kwargs['stems_input'], {name: stem_dir / f'stem-{name}.wav' for name in names})
                return SimpleNamespace(beats=[0.5], downbeats=[0.5], bpm=120)

            modules = {
                'torch': SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)),
                'allin1_infer': SimpleNamespace(analyze=analyze),
                'allin1_infer.models.loaders': SimpleNamespace(
                    ENSEMBLE_MODELS={'harmonix-all': list(filenames)}, NAME_TO_FILE=filenames,
                ),
            }
            real_link = os.link
            for link_error in (None, OSError(errno.EXDEV, 'cross-device link')):
                with (self.subTest(cross_device=link_error is not None),
                      patch.dict(sys.modules, modules), patch.dict(os.environ, {'HF_HUB_OFFLINE': '0'}),
                      patch.object(os, 'link', wraps=real_link, side_effect=link_error)):
                    self.assertEqual(music_structure_worker.main([
                        '--stems-dir', str(stem_dir), '--snapshot', str(snapshot), '--out-json', str(out),
                    ]), 0)
                    data = json.loads(out.read_text(encoding='utf-8'))
                    self.assertEqual(data['device'], 'cuda')
                    self.assertEqual(data['beats'], [0.5])
