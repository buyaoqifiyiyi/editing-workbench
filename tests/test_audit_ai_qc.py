"""Real-decode tests for audit AI residue detection, 1:1 inspect PNG export, REV-15 triage, and PCM soundstage QC."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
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
import audit_project  # noqa: E402
import runtime_core as core  # noqa: E402


def _write_wav(path, stereo_samples, sr=48000):
    arr = np.asarray(stereo_samples, dtype=np.float64)
    if arr.ndim == 1:
        channels = 1
        pcm = np.clip(np.round(arr * 32767.0), -32767, 32767).astype('<i2')
    else:
        channels = arr.shape[1]
        pcm = np.clip(np.round(arr * 32767.0), -32767, 32767).astype('<i2')
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


class PcmSoundstageDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='openedit-pcm-qc-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_stereo_width_quiet_ratio_and_hf_spikes(self):
        sr = 48000
        dur = 2.0
        t = np.arange(int(sr * dur), dtype=np.float64) / sr

        mono_sig = 0.25 * np.sin(2.0 * np.pi * 440.0 * t)
        mono_wav = self.root / 'mono.wav'
        _write_wav(mono_wav, mono_sig, sr=sr)
        st_mono = audio_master.measure_pcm_stats(mono_wav)
        self.assertEqual(st_mono['stereo_width'], 0.0)
        self.assertEqual(st_mono['quiet_ratio_pct'], 0.0)
        self.assertEqual(st_mono['hf_transient_spikes'], [])

        wide_wav = self.root / 'wide.wav'
        left = 0.22 * np.sin(2.0 * np.pi * 330.0 * t)
        right = 0.22 * np.sin(2.0 * np.pi * 554.37 * t + 1.1)
        _write_wav(wide_wav, np.column_stack((left, right)), sr=sr)
        st_wide = audio_master.measure_pcm_stats(wide_wav)
        self.assertGreater(st_wide['stereo_width'], 0.15)
        self.assertEqual(st_wide['hf_transient_spikes'], [])

        gap_wav = self.root / 'gap_hf.wav'
        bed = 0.20 * np.sin(2.0 * np.pi * 300.0 * t)
        bed[int(sr * 1.0):] = 0.0
        s0, s1 = int(sr * 0.45), int(sr * 0.53)
        bed[s0:s1] += 0.35 * np.sin(2.0 * np.pi * 6200.0 * t[s0:s1])
        _write_wav(gap_wav, np.column_stack((bed, bed)), sr=sr)
        st_gap = audio_master.measure_pcm_stats(gap_wav)
        self.assertGreaterEqual(st_gap['quiet_ratio_pct'], 40.0)
        self.assertLessEqual(st_gap['quiet_ratio_pct'], 60.0)
        self.assertTrue(st_gap['hf_transient_spikes'])
        self.assertAlmostEqual(st_gap['hf_transient_spikes'][0]['time_s'], 0.5, delta=0.12)


@unittest.skipUnless(core.tool_path('ffmpeg') and core.tool_path('ffprobe'), 'requires FFmpeg and FFprobe')
class AuditAiQcIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='openedit-audit-ai-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def _run_audit(self, args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = audit_project.main([str(x) for x in args])
        return code, json.loads(buf.getvalue())

    def _encode_sequence_with_audio(self, frames_rgb, wav_path, out_mp4, fps=24):
        raw_path = self.root / f'{out_mp4.stem}.rgb24'
        h, w = frames_rgb[0].shape[:2]
        with open(raw_path, 'wb') as f:
            for fr in frames_rgb:
                f.write(fr.tobytes())
        core.run([
            core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', str(raw_path),
            '-i', str(wav_path),
            '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '14', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '128k', '-shortest', str(out_mp4),
        ], timeout=60)
        raw_path.unlink(missing_ok=True)

    def test_audit_auto_exports_1_to_1_inspect_frames_and_triage_on_residue(self):
        w, h, fps = 320, 180, 24
        x_grid = np.tile(np.linspace(20, 180, w, dtype=np.uint8), (h, 1))
        frames = []
        for idx in range(48):
            base = np.roll(x_grid, idx * 4, axis=1)
            fr = np.stack([base, np.full((h, w), 60, dtype=np.uint8), np.full((h, w), 90, dtype=np.uint8)], axis=-1)
            if idx == 20:
                fr[:] = (248, 248, 248)  # 1-frame AI flash glitch
            frames.append(fr)

        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        left = 0.21 * np.sin(2.0 * np.pi * 400.0 * t)
        right = 0.21 * np.sin(2.0 * np.pi * 520.0 * t + 0.7)
        bgm = self.root / 'stereo.wav'
        _write_wav(bgm, np.column_stack((left, right)), sr=sr)

        export_mp4 = self.root / 'glitch_export.mp4'
        self._encode_sequence_with_audio(frames, bgm, export_mp4, fps=fps)

        plan_path = self.root / 'plan.json'
        core.write_json(plan_path, {
            'schema_version': 1,
            'name': 'audit-ai-glitch',
            'canvas': {'width': w, 'height': h, 'fps': fps},
            'clips': [
                {'path': str(export_mp4), 'start': 0.0, 'source_in': 0.0, 'duration': 2.0, 'volume': 1.0},
            ],
        })

        out_dir = self.root / 'audit_out'
        code, report = self._run_audit(['--plan', plan_path, '--out', out_dir, '--export', export_mp4])
        self.assertEqual(code, 0, report)
        self.assertEqual(report['status'], 'attention')
        self.assertEqual(report['ai_residue_qc']['status'], 'attention')
        self.assertTrue(report['ai_residue_qc']['residue_frames'])
        self.assertEqual(report['ai_residue_qc']['residue_frames'][0]['frame'], 20)
        self.assertIsNotNone(report['inspect_frames'])
        self.assertGreaterEqual(report['inspect_frames']['count'], 1)
        first_png = Path(report['inspect_frames']['frames'][0]['path'])
        self.assertTrue(first_png.is_file())
        with Image.open(first_png) as im:
            self.assertEqual(im.size, (w, h))
        self.assertTrue(report['triage']['trim'])
        self.assertIn('trim', report['triage']['recommended_action'])
        self.assertGreater(report['audio_qc']['stereo_width'], 0.15)
        self.assertIn('quiet_ratio_pct', report['audio_qc'])
        self.assertEqual(report['audio_qc']['hf_transient_spikes'], [])

    def test_audit_dense_step_exports_clean_1_to_1_frames_with_passed_status(self):
        w, h, fps = 320, 180, 24
        x_grid = np.tile(np.linspace(30, 190, w, dtype=np.uint8), (h, 1))
        frames = []
        for idx in range(48):
            base = np.roll(x_grid, idx * 4, axis=1)
            frames.append(np.stack([base, np.full((h, w), 70, dtype=np.uint8), np.full((h, w), 110, dtype=np.uint8)], axis=-1))

        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        bgm = self.root / 'clean_stereo.wav'
        _write_wav(bgm, np.column_stack((
            0.21 * np.sin(2.0 * np.pi * 350.0 * t),
            0.21 * np.sin(2.0 * np.pi * 480.0 * t + 0.5),
        )), sr=sr)

        clean_mp4 = self.root / 'clean_export.mp4'
        self._encode_sequence_with_audio(frames, bgm, clean_mp4, fps=fps)

        plan_path = self.root / 'clean_plan.json'
        core.write_json(plan_path, {
            'schema_version': 1,
            'name': 'audit-ai-clean',
            'canvas': {'width': w, 'height': h, 'fps': fps},
            'clips': [
                {'path': str(clean_mp4), 'start': 0.0, 'source_in': 0.0, 'duration': 2.0, 'volume': 1.0},
            ],
        })

        out_dir = self.root / 'audit_dense'
        code, report = self._run_audit([
            '--plan', plan_path, '--out', out_dir, '--export', clean_mp4,
            '--inspect-frames', '--dense-step', '0.5', '--inspect-max', '4',
        ])
        self.assertEqual(code, 0, report)
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['ai_residue_qc']['status'], 'passed')
        self.assertEqual(report['inspect_frames']['count'], 4)
        for item in report['inspect_frames']['frames']:
            with Image.open(item['path']) as im:
                self.assertEqual(im.size, (w, h))
        self.assertEqual(report['triage']['recommended_action'], 'keep')


if __name__ == '__main__':
    unittest.main()
