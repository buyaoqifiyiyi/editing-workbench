"""Independent FFmpeg QC unit and encoded-media regressions."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np

from openedit_engine.api import RUNTIME

SCRIPTS = str(RUNTIME / 'scripts')
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import media_qc


class MediaQCTests(unittest.TestCase):
    def test_primary_ignores_attached_pictures_and_prefers_default(self):
        streams = [
            {'index': 0, 'codec_type': 'video', 'disposition': {'default': 1, 'attached_pic': 1}},
            {'index': 1, 'codec_type': 'video'},
            {'index': 2, 'codec_type': 'video', 'disposition': {'default': 1}},
        ]
        self.assertEqual(media_qc._primary_stream(streams, 'video'), 2)
        self.assertIsNone(media_qc._primary_stream(streams, 'audio'))

    def test_invalid_input_and_nonfinite_threshold_fail_before_decode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'source.mkv'
            path.touch()
            for args in (['--input', str(path), '--min-black', 'nan'], ['--input', 'https://example.invalid/a.mp4']):
                with self.subTest(args=args), contextlib.redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(media_qc.main(args), 1)
                    self.assertEqual(json.loads(stdout.getvalue())['status'], 'failed')


@unittest.skipUnless(media_qc.core.tool_path('ffmpeg') and media_qc.core.tool_path('ffprobe'), 'requires FFmpeg and FFprobe')
class MediaQCDecodeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='openedit-media-qc-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def encode(self, name, *args):
        target = self.root / name
        media_qc.core.run([media_qc.core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-n', *args, target], timeout=30)
        return target

    def assert_spans(self, report, kind, expected):
        found = report['checks'][kind]['intervals']
        self.assertEqual(len(found), len(expected), report)
        for span, (start, end, eof) in zip(found, expected):
            self.assertAlmostEqual(span['start_s'], start, delta=0.025)
            self.assertAlmostEqual(span['end_s'], end, delta=0.025)
            self.assertAlmostEqual(span['duration_s'], end - start, delta=0.035)
            self.assertEqual(span['end_at_eof'], eof)

    def test_interior_black_and_silence_with_terminal_freeze_and_longer_audio(self):
        video = ('testsrc2=s=128x72:r=25:d=1[a];color=black:s=128x72:r=25:d=0.64[b];'
                 'testsrc2=s=128x72:r=25:d=0.56[c];color=blue:s=128x72:r=25:d=1.24[d];'
                 '[a][b][c][d]concat=n=4:v=1:a=0')
        audio = ('sine=f=440:r=48000:d=1[a];anullsrc=cl=mono:r=48000:d=1.12[b];'
                 'sine=f=440:r=48000:d=0.88[c];anullsrc=cl=mono:r=48000:d=1.2[d];'
                 '[a][b][c][d]concat=n=4:v=0:a=1')
        target = self.encode('问题样本.mkv', '-f', 'lavfi', '-i', video, '-f', 'lavfi', '-i', audio,
                             '-map', '0:v', '-map', '1:a', '-c:v', 'ffv1', '-c:a', 'pcm_s16le')
        before = target.read_bytes()
        report = media_qc.scan_media(target, min_freeze=1)
        self.assertEqual(report['status'], 'attention')
        self.assert_spans(report, 'black', [(1, 1.64, False)])
        self.assert_spans(report, 'freeze', [(2.2, 3.44, True)])
        self.assert_spans(report, 'silence', [(1, 2.12, False), (3, 4.2, True)])
        self.assertEqual(report['checks']['freeze']['stream_end_s'], 3.44)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [target])

    def test_terminal_black_uses_last_frame_duration_and_no_audio_is_reported(self):
        target = self.encode('black.mkv', '-f', 'lavfi', '-i', 'color=black:s=128x72:r=25:d=0.52', '-c:v', 'ffv1')
        report = media_qc.scan_media(target)
        self.assert_spans(report, 'black', [(0, 0.52, True)])
        self.assertEqual(report['checks']['silence']['status'], 'not_applicable')
        self.assertEqual(media_qc.scan_media(target, min_black=0.53)['status'], 'passed')

    def test_variable_frame_timestamps_preserve_terminal_black_endpoint(self):
        target = self.encode('variable.mkv', '-f', 'lavfi', '-i', 'color=black:s=128x72:r=25:d=1.32',
                             '-vf', "select='not(eq(mod(n,3),1))'", '-fps_mode', 'passthrough', '-c:v', 'ffv1')
        self.assert_spans(media_qc.scan_media(target), 'black', [(0, 1.32, True)])

    def test_delayed_default_audio_keeps_media_timeline_offset(self):
        target = self.encode('tracks.mka', '-f', 'lavfi', '-i', 'sine=r=48000:d=2.5',
                             '-itsoffset', '0.4', '-f', 'lavfi', '-i', 'anullsrc=cl=mono:r=48000:d=1.4',
                             '-map', '0:a', '-map', '1:a', '-c:a', 'pcm_s16le',
                             '-disposition:a:0', '0', '-disposition:a:1', 'default')
        report = media_qc.scan_media(target)
        self.assertEqual(report['checks']['black']['status'], 'not_applicable')
        self.assertEqual(report['checks']['silence']['stream_index'], 1)
        self.assert_spans(report, 'silence', [(0.4, 1.8, True)])

    def _encode_rgb_video(self, frames, name='sample.mkv', fps=24):
        raw_path = self.root / f'{Path(name).stem}.rgb24'
        target = self.root / name
        h, w = frames[0].shape[:2]
        with open(raw_path, 'wb') as f:
            for fr in frames:
                f.write(fr.tobytes())
        media_qc.core.run([
            media_qc.core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin', '-y',
            '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{w}x{h}', '-r', str(fps), '-i', str(raw_path),
            '-c:v', 'ffv1', str(target),
        ], timeout=30)
        raw_path.unlink(missing_ok=True)
        return target

    def test_ai_residue_detects_single_double_flash_blend_half_black_and_freezes(self):
        w, h = 160, 90
        grad_a = np.tile(np.linspace(25, 195, w, dtype=np.uint8), (h, 1))
        scene_a = np.stack([grad_a, np.full((h, w), 70, dtype=np.uint8), np.full((h, w), 95, dtype=np.uint8)], axis=-1)
        scene_b = np.full((h, w, 3), (35, 175, 225), dtype=np.uint8)
        frames = []
        for idx in range(56):
            if idx < 6:
                fr = scene_a.copy()  # 6-frame head freeze
            elif idx < 28:
                fr = np.roll(scene_a, (idx - 5) * 3, axis=1)
            elif idx == 28:
                # Exact 50/50 AI internal cut blend frame between scene_a and scene_b
                prev_a = np.roll(scene_a, 22 * 3, axis=1)
                fr = ((prev_a.astype(np.float32) + scene_b.astype(np.float32)) * 0.5).astype(np.uint8)
            elif idx < 50:
                fr = scene_b.copy()
                fr[:, (idx * 5) % w:(idx * 5) % w + 10] = (230, 210, 40)
            else:
                fr = scene_b.copy()  # 6-frame tail freeze
            frames.append(fr)

        # Inject 1-frame flash at 12, 2-frame repeated residue at 18..19, and half-black bad frame at 38
        frames[12][:] = (250, 250, 250)
        frames[18][:] = (245, 245, 245)
        frames[19][:] = (245, 245, 245)
        frames[38][:, w // 2:] = 0

        target = self._encode_rgb_video(frames, 'ai_anomalies.mkv', fps=24)
        res = media_qc.scan_ai_residue(target)
        self.assertEqual(res['status'], 'attention')
        spans = {item['frame']: item['span_frames'] for item in res['residue_frames']}
        self.assertEqual(spans.get(12), 1)
        self.assertEqual(spans.get(18), 2)
        self.assertIn(28, [item['frame'] for item in res['blend_cut_frames']])
        self.assertIn((38, 'right'), [(item['frame'], item['side']) for item in res['half_black_frames']])
        self.assertGreaterEqual(res['head_freeze_frames'], 6)
        self.assertGreaterEqual(res['tail_freeze_frames'], 6)
        self.assertGreater(res['safe_in_s'], 0.2)
        self.assertLess(res['safe_out_s'], 52 / 24.0)

        full = media_qc.scan_media(target, ai_residue=True)
        self.assertEqual(full['status'], 'attention')
        self.assertEqual(full['checks']['ai_residue']['status'], 'attention')

    def test_ai_residue_clean_motion_has_zero_false_positives(self):
        w, h = 160, 90
        grad = np.tile(np.linspace(30, 210, w, dtype=np.uint8), (h, 1))
        base = np.stack([grad, np.full((h, w), 80, dtype=np.uint8), np.full((h, w), 120, dtype=np.uint8)], axis=-1)
        frames = [np.roll(base, idx * 3, axis=1) for idx in range(36)]
        target = self._encode_rgb_video(frames, 'clean_motion.mkv', fps=24)
        res = media_qc.scan_ai_residue(target)
        self.assertEqual(res['status'], 'passed')
        self.assertEqual(res['residue_frames'], [])
        self.assertEqual(res['blend_cut_frames'], [])
        self.assertEqual(res['half_black_frames'], [])


if __name__ == '__main__':
    unittest.main()
