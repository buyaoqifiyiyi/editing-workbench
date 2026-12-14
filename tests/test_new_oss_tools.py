"""Tests for DeepFilterNet denoise, SAM 2 segmentation, ACE-Step 1.5 music-gen, and WhisperX align/diarize."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image

root = Path(__file__).resolve().parents[1]
SRC = str(root / 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)
from openedit_engine.api import RUNTIME  # noqa: E402

SCRIPTS = str(RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import audio_master  # noqa: E402
import cloud_runtime  # noqa: E402
import music_gen  # noqa: E402
import offline_denoise  # noqa: E402
import runtime_core as core  # noqa: E402
import runtime_paths  # noqa: E402
import sam2_mask  # noqa: E402
import transcribe  # noqa: E402


def _write_wav(path, data, sr=48000):
    arr = np.asarray(data, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    pcm = np.clip(np.round(arr * 32767.0), -32767, 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wf:
        wf.setparams((arr.shape[1], 2, sr, 0, 'NONE', 'not compressed'))
        wf.writeframes(pcm.tobytes())


def _read_pcm(path):
    with wave.open(str(path), 'rb') as wf:
        ch = wf.getnchannels()
        arr = np.frombuffer(wf.readframes(wf.getnframes()), dtype='<i2').reshape(-1, ch)
    return arr.astype(np.float64) / 32768.0


class DeepFilterNetTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix='openedit-df-test-')
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    @unittest.skipUnless(
        runtime_paths.discover_deepfilter_cli() is not None and core.tool_path('ffmpeg'),
        'requires deep-filter.exe and FFmpeg',
    )
    def test_live_deepfilternet_denoise_at_48k_and_44k(self):
        for rate, ch in ((48000, 2), (44100, 1)):
            with self.subTest(rate=rate, ch=ch):
                dur = 2.0
                t = np.arange(int(rate * dur), dtype=np.float64) / rate
                env = ((t >= 0.6) & (t < 1.6)).astype(np.float64)
                clean = np.column_stack([0.22 * env * np.sin(2.0 * np.pi * 440.0 * t) for _ in range(ch)])
                noise = np.random.default_rng(123).normal(0.0, 0.025, clean.shape)
                wav_in = self.root / f'noisy_{rate}_{ch}.wav'
                _write_wav(wav_in, clean + noise, sr=rate)

                out_dir = self.root / f'out_{rate}_{ch}'
                rep = offline_denoise.execute(SimpleNamespace(
                    input=str(wav_in), start=0.0, duration=dur,
                    backend='deepfilternet', noise_floor=None, reduction=None,
                    post_filter=True, atten_lim_db=90.0, out=str(out_dir),
                ))
                self.assertEqual(rep['status'], 'passed')
                self.assertEqual(rep['params']['method'], 'deepfilternet')
                self.assertEqual(rep['denoised']['frames'], int(rate * dur))
                self.assertEqual(rep['denoised']['channels'], ch)
                dry = _read_pcm(rep['comparison_media'])
                wet = _read_pcm(rep['output_media'])
                self.assertEqual(dry.shape, wet.shape)
                quiet = slice(int(rate * 0.1), int(rate * 0.4))
                dry_rms = float(np.sqrt(np.mean(dry[quiet] ** 2)))
                wet_rms = float(np.sqrt(np.mean(wet[quiet] ** 2)))
                self.assertLess(wet_rms, dry_rms * 0.5)

    @unittest.skipUnless(core.tool_path('ffmpeg') and core.tool_path('ffprobe'), 'requires FFmpeg')
    def test_explicit_noise_floor_and_reduction_preserves_fft_backend(self):
        sr = 48000
        t = np.arange(sr, dtype=np.float64) / sr
        wav_in = self.root / 'fft_in.wav'
        _write_wav(wav_in, 0.2 * np.sin(2.0 * np.pi * 440.0 * t) + np.random.default_rng(1).normal(0, 0.01, sr), sr=sr)
        rep = offline_denoise.execute(SimpleNamespace(
            input=str(wav_in), start=0.0, duration=1.0,
            noise_floor=-40.0, reduction=12.0, out=str(self.root / 'fft_out'),
        ))
        self.assertEqual(rep['params']['method'], 'ffmpeg_afftdn')


class Sam2Tests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix='openedit-sam2-test-')
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def _run_cli(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = sam2_mask.main([str(x) for x in argv])
        return code, json.loads(buf.getvalue())

    def test_sam2_status_validation_dry_run_and_mocked_segment(self):
        code, st = self._run_cli(['status'])
        self.assertEqual(code, 0)
        self.assertIn('Apache-2.0', st['license'])

        if not (core.tool_path('ffmpeg') and core.tool_path('ffprobe')):
            self.skipTest('requires FFmpeg and FFprobe')

        vid = self.root / 'clip.mp4'
        core.run([
            core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=12:d=1.0',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', str(vid),
        ], timeout=30)

        bad_code, bad_rep = self._run_cli([
            'segment', '--input', str(vid), '--out', str(self.root / 'bad'), '--points', '300,50:1', '--dry-run',
        ])
        self.assertEqual(bad_code, 1)
        self.assertIn('outside video bounds', bad_rep['error'])

        dry_code, dry_rep = self._run_cli([
            'segment', '--input', str(vid), '--out', str(self.root / 'dry'), '--points', '80,45:1', '--dry-run',
        ])
        self.assertEqual(dry_code, 0)
        self.assertTrue(dry_rep['dry_run'])

        fake_py = self.root / 'python.exe'
        fake_py.write_bytes(b'stub')
        fake_ckpt = self.root / 'sam2.1_hiera_tiny.pt'
        fake_ckpt.write_bytes(b'stub')

        def _fake_worker(cmd):
            frames_dir = Path(cmd[cmd.index('--frames-dir') + 1])
            masks_dir = Path(cmd[cmd.index('--out-masks-dir') + 1])
            frames = sorted(frames_dir.glob('*.jpg'))
            for i, _ in enumerate(frames):
                arr = np.zeros((90, 160), dtype=np.uint8)
                arr[20:70, 40 + i:100 + i] = 255
                Image.fromarray(arr, mode='L').save(masks_dir / f'{i:05d}.png')
            return {'status': 'passed', 'device': 'cpu', 'frames': len(frames)}

        with patch.object(sam2_mask.runtime_paths, 'discover_sam2_python', return_value=fake_py), \
             patch.object(sam2_mask.runtime_paths, 'discover_model', return_value=fake_ckpt), \
             patch.object(sam2_mask, '_run_worker', side_effect=_fake_worker):
            ok_code, ok_rep = self._run_cli([
                'segment', '--input', str(vid), '--out', str(self.root / 'seg_out'),
                '--points', '70,45:1', '--box', '40', '20', '60', '50',
            ])
        self.assertEqual(ok_code, 0, ok_rep)
        self.assertEqual(ok_rep['strict_decode']['foreground_mov'], 'passed')
        self.assertEqual(core.probe(ok_rep['artifacts']['foreground_mov'])['pix_fmt'], 'yuva444p12le')
        tr = core.read_json(ok_rep['artifacts']['tracking_json'])
        self.assertEqual(tr['method'], 'sam2_mask_centroid')
        self.assertEqual(len(tr['samples']), ok_rep['frames_processed'])


class MusicGenTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix='openedit-musicgen-test-')
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def _run_cli(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = music_gen.main([str(x) for x in argv])
        return code, json.loads(buf.getvalue())

    def test_status_presets_dry_run_and_mocked_generate(self):
        code, st = self._run_cli(['status'])
        self.assertEqual(code, 0)
        self.assertIn('MIT', st['license'])

        p_code, p_rep = self._run_cli(['presets'])
        self.assertEqual(p_code, 0)
        self.assertIn('luxury_cinematic', p_rep['presets'])

        bad_code, _ = self._run_cli(['generate', '--out', str(self.root / 'bad'), '--dry-run'])
        self.assertEqual(bad_code, 1)

        dry_code, dry_rep = self._run_cli([
            'generate', '--preset', 'tech_launch', '--bpm', '128', '--duration', '20',
            '--backend', 'colab', '--out', str(self.root / 'dry'), '--dry-run',
        ])
        self.assertEqual(dry_code, 0)
        self.assertEqual(dry_rep['backend'], 'colab')
        self.assertIn('128 bpm', dry_rep['spec']['caption'])

        if not (core.tool_path('ffmpeg') and core.tool_path('ffprobe')):
            self.skipTest('requires FFmpeg and FFprobe')

        fake_py = self.root / 'acestep_py.exe'
        fake_py.write_bytes(b'stub')

        def _fake_local(_py, _spec, raw_wav, _timeout):
            sr = 44100
            t = np.arange(sr * 2, dtype=np.float64) / sr
            _write_wav(raw_wav, np.column_stack((0.22 * np.sin(2 * np.pi * 220 * t), 0.22 * np.sin(2 * np.pi * 330 * t))), sr=sr)
            return {'backend': 'local', 'python': str(fake_py)}

        with patch.object(music_gen.runtime_paths, 'discover_acestep_python', return_value=fake_py), \
             patch.object(music_gen, '_run_local_generation', side_effect=_fake_local):
            ok_code, ok_rep = self._run_cli([
                'generate', '--preset', 'upbeat_promo', '--duration', '15',
                '--backend', 'local', '--master', 'streaming_aac', '--out', str(self.root / 'mg_ok'),
            ])
        self.assertEqual(ok_code, 0, ok_rep)
        self.assertEqual(ok_rep['strict_decode'], 'passed')
        self.assertEqual(ok_rep['sample_rate'], 48000)
        self.assertTrue(Path(ok_rep['music_wav']).is_file())
        prov = core.read_json(ok_rep['provenance'])
        self.assertEqual(prov['license'], 'MIT')
        self.assertEqual(prov['sha256'], ok_rep['sha256'])

    def test_narrative_presets_and_score_planner(self):
        p_code, p_rep = self._run_cli(['presets'])
        self.assertEqual(p_code, 0)
        for key in (
            'guofeng_comedy', 'epic_ancient_battle', 'warm_nostalgia',
            'short_drama_tension', 'emotional_reversal', 'quirky_stinger',
        ):
            self.assertIn(key, p_rep['presets'])

        plan_path = self.root / 'plan.json'
        plan_path.write_text(json.dumps({
            'clips': [{'start': 0.0, 'duration': 40.0}],
            'emotion_curve': [
                {'time': 0.0, 'intensity': 3.8, 'beat': '开场冲突'},
                {'time': 12.0, 'intensity': 1.5, 'beat': '三虾兵冷场'},
                {'time': 28.0, 'intensity': 4.8, 'beat': '多米诺反转'},
            ],
        }, ensure_ascii=False), encoding='utf-8')
        out_score = self.root / 'score.json'
        s_code, s_rep = self._run_cli([
            'score', '--plan', str(plan_path), '--genre', 'guofeng_comedy', '--out', str(out_score),
        ])
        self.assertEqual(s_code, 0, s_rep)
        self.assertEqual(s_rep['cue_count'], 3)
        self.assertTrue(s_rep['recommended_silence_windows'])
        self.assertTrue(out_score.is_file())

    def test_colab_generation_uses_real_colab_v081_commands_and_lm_flags(self):
        dry_code, dry_rep = self._run_cli([
            'generate', '--preset', 'epic_ancient_battle', '--dit-model', 'acestep-v15-xl-turbo',
            '--lm-model', 'acestep-5Hz-lm-4B', '--thinking', '--backend', 'colab', '--gpu', 'A100',
            '--out', str(self.root / 'dry_xl'), '--dry-run',
        ])
        self.assertEqual(dry_code, 0)
        self.assertEqual(dry_rep['spec']['dit_model'], 'acestep-v15-xl-turbo')
        self.assertEqual(dry_rep['spec']['lm_model'], 'acestep-5Hz-lm-4B')
        self.assertTrue(dry_rep['spec']['thinking'])

        seen_cmds = []

        def _fake_colab(cli_path, args, **_kw):
            seen_cmds.append(list(args))
            if args[0] == 'download':
                Path(args[-1]).write_bytes(b'RIFFdemo')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        with patch.object(music_gen.colab_sr, '_run_colab', side_effect=_fake_colab):
            res = music_gen._run_colab_generation(Path('colab.exe'), dry_rep['spec'], self.root / 'out.wav', 'A100', 300)
        self.assertEqual(res['gpu'], 'A100')
        verbs = [c[0] for c in seen_cmds]
        self.assertEqual(verbs, ['new', 'upload', 'exec', 'download', 'stop', 'sessions'])
        self.assertEqual(seen_cmds[0][:2], ['new', '-s'])
        self.assertIn('--gpu', seen_cmds[0])
        self.assertEqual(seen_cmds[0][seen_cmds[0].index('--gpu') + 1], 'A100')


class WhisperXAlignmentTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix='openedit-wx-test-')
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def test_reconcile_aligned_words_reconstructs_exact_text_and_monotonic_timing(self):
        raw = [
            {'word': '你好', 'start': 0.12, 'end': 0.45, 'score': 0.91},
            {'word': '世界', 'start': 0.44, 'end': 0.85, 'score': 0.95},
        ]
        rebuilt = transcribe._reconcile_aligned_words('你好，世界！', raw, 0.10, 1.00, None)
        self.assertEqual(''.join(w['word'] for w in rebuilt), '你好，世界！')
        self.assertGreater(rebuilt[0]['end'], rebuilt[0]['start'])
        self.assertGreaterEqual(rebuilt[1]['start'], rebuilt[0]['end'])
        self.assertGreater(rebuilt[1]['end'], rebuilt[1]['start'])

    @unittest.skipUnless(core.tool_path('ffmpeg') and core.tool_path('ffprobe'), 'requires FFmpeg')
    def test_transcribe_align_and_diarize_validations_and_mocked_worker(self):
        wav = self.root / 'speech.wav'
        sr = 16000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        _write_wav(wav, 0.2 * np.sin(2.0 * np.pi * 250.0 * t), sr=sr)

        fake_model_dir = self.root / 'fw_model'
        fake_model_dir.mkdir()
        (fake_model_dir / 'model.bin').write_bytes(b'bin')

        fake_wx_py = self.root / 'wx_py.exe'
        fake_wx_py.write_bytes(b'py')

        # 1. translate + align rejected
        with patch.object(cloud_runtime, 'maybe_route_to_cloud', return_value=None):
            with self.assertRaisesRegex(ValueError, 'Omit --word-timestamps, --align'):
                transcribe.run_transcription(SimpleNamespace(
                    input=str(wav), out=str(self.root / 'tr_bad1'), model=str(fake_model_dir),
                    language='zh', task='translate', beam_size=5, device='cpu', gpu=False,
                    compute_type=None, threads=0, no_vad=True, word_timestamps=False,
                    align=True, diarize=False, align_model=None, hf_token_env='HF_TOKEN',
                    max_seconds=None, verbose=False,
                ))

        # 2. missing HF token for diarize rejected
        with patch.object(cloud_runtime, 'maybe_route_to_cloud', return_value=None), \
             patch.object(transcribe.runtime_paths, 'discover_whisperx_python', return_value=fake_wx_py), \
             patch.dict(os.environ, {'OPENEDIT_TEST_EMPTY_TOKEN': ''}, clear=False):
            with self.assertRaisesRegex(ValueError, 'HuggingFace read token'):
                transcribe.run_transcription(SimpleNamespace(
                    input=str(wav), out=str(self.root / 'tr_bad2'), model=str(fake_model_dir),
                    language='zh', task='transcribe', beam_size=5, device='cpu', gpu=False,
                    compute_type=None, threads=0, no_vad=True, word_timestamps=False,
                    align=True, diarize=True, align_model=None, hf_token_env='OPENEDIT_TEST_EMPTY_TOKEN',
                    max_seconds=None, verbose=False,
                ))

        # 3. mocked whisperx worker produces exact aligned word_cues + speakers.json
        fake_seg = SimpleNamespace(
            start=0.1, end=1.8, text='测试对齐，效果。',
            avg_logprob=-0.2, no_speech_prob=0.01, compression_ratio=1.0,
            words=[
                SimpleNamespace(word='测试', start=0.1, end=0.5, probability=0.8),
                SimpleNamespace(word='对齐，效果。', start=0.5, end=1.8, probability=0.8),
            ],
        )
        fake_info = SimpleNamespace(language='zh', language_probability=0.99, duration=2.0, duration_after_vad=2.0)

        class _FakeModel:
            supported_languages = ['zh', 'en']

            def transcribe(self, *_args, **_kwargs):
                return iter([fake_seg]), fake_info

        def _fake_wx(*_args, **_kwargs):
            return {
                'segments': [{
                    'start': 0.1, 'end': 1.8, 'text': '测试对齐，效果。', 'speaker': 'SPEAKER_00',
                    'words': [
                        {'word': '测试', 'start': 0.14, 'end': 0.52, 'score': 0.93, 'speaker': 'SPEAKER_00'},
                        {'word': '对齐', 'start': 0.55, 'end': 0.98, 'score': 0.96, 'speaker': 'SPEAKER_00'},
                        {'word': '效果', 'start': 1.05, 'end': 1.68, 'score': 0.94, 'speaker': 'SPEAKER_00'},
                    ],
                }],
            }

        out_wx = self.root / 'wx_ok'
        with patch.object(cloud_runtime, 'maybe_route_to_cloud', return_value=None), \
             patch.object(transcribe.runtime_paths, 'discover_whisperx_python', return_value=fake_wx_py), \
             patch.object(transcribe, 'load_model', return_value=(_FakeModel(), 0.05)), \
             patch.object(transcribe, '_run_whisperx_worker', side_effect=_fake_wx), \
             patch.dict(os.environ, {'OPENEDIT_TEST_HF_TOKEN': 'hf_dummy'}, clear=False):
            rep = transcribe.run_transcription(SimpleNamespace(
                input=str(wav), out=str(out_wx), model=str(fake_model_dir),
                language='zh', task='transcribe', beam_size=5, device='cpu', gpu=False,
                compute_type=None, threads=0, no_vad=True, word_timestamps=False,
                align=True, diarize=True, align_model=None, hf_token_env='OPENEDIT_TEST_HF_TOKEN',
                max_seconds=None, verbose=False,
            ))
        self.assertEqual(rep['status'], 'passed')
        self.assertEqual(rep['params']['alignment_mode'], 'whisperx_forced_alignment')
        self.assertEqual(rep['stats']['speaker_count'], 1)
        self.assertTrue((out_wx / 'speakers.json').is_file())
        self.assertTrue((out_wx / '词级字幕.srt').is_file())
        self.assertIn('[SPEAKER_00]', (out_wx / 'transcript.txt').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
