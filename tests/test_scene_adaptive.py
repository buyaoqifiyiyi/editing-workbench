"""AdaptiveDetector integration for media_prep / shot_search (PySceneDetect 0.7.4)."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import media_prep  # noqa: E402
import runtime_core as core  # noqa: E402
import shot_search  # noqa: E402


def _make_two_scene_clip(path):
    core.run([
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', 'color=c=red:size=320x240:rate=30:duration=1.5',
        '-f', 'lavfi', '-i', 'color=c=blue:size=320x240:rate=30:duration=1.5',
        '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]',
        '-map', '[v]', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(path),
    ], timeout=60)


class AdaptiveSceneTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='oe-adaptive-')
        self.root = Path(self._tmp.name)
        self.clip = self.root / 'two_scenes.mp4'
        _make_two_scene_clip(self.clip)
        try:
            media_prep._load_pyscenedetect()
        except ValueError:
            raise unittest.SkipTest('optional PySceneDetect not installed')

    def tearDown(self):
        self._tmp.cleanup()

    def test_extract_reference_adaptive_detects_cut_and_labels(self):
        rep = media_prep.extract_reference(
            str(self.clip), str(self.root / 'adapt'),
            detector='adaptive', adaptive_threshold=3.0, min_scene_seconds=0.3, max_frames=6,
        )
        self.assertEqual(rep['detector'], 'adaptive')
        self.assertIn('adaptive_threshold', rep['detector_params'])
        self.assertGreaterEqual(rep['cut_count'], 1)
        self.assertTrue(any(1.0 < c < 2.0 for c in rep['cuts']))

    def test_extract_reference_content_still_works(self):
        rep = media_prep.extract_reference(
            str(self.clip), str(self.root / 'content'),
            detector='pyscenedetect', content_threshold=27.0, min_scene_seconds=0.3, max_frames=6,
        )
        self.assertEqual(rep['detector'], 'pyscenedetect')
        self.assertIn('content_threshold', rep['detector_params'])
        self.assertGreaterEqual(rep['cut_count'], 1)

    def test_threshold_params_rejected_across_detectors(self):
        with self.assertRaises(ValueError):
            media_prep.extract_reference(str(self.clip), str(self.root / 'x1'), detector='pyscenedetect', adaptive_threshold=3.0)
        with self.assertRaises(ValueError):
            media_prep.extract_reference(str(self.clip), str(self.root / 'x2'), detector='ffmpeg', adaptive_threshold=3.0)
        with self.assertRaises(ValueError):
            media_prep.extract_reference(str(self.clip), str(self.root / 'x3'), detector='adaptive', content_threshold=27.0)

    def test_shot_search_adaptive_boundaries(self):
        shots, _dur, _fps = shot_search._detect_shots(str(self.clip), detector='adaptive')
        self.assertGreaterEqual(len(shots), 2)
        self.assertTrue(any(1.0 < a < 2.0 for a, _b in shots))

    def test_explicit_adaptive_raises_when_dependency_missing(self):
        with patch.object(media_prep, '_load_pyscenedetect', side_effect=ValueError('PySceneDetect missing')):
            with self.assertRaises(ValueError):
                shot_search._detect_shots(str(self.clip), detector='adaptive')

    def test_explicit_adaptive_raises_on_runtime_failure(self):
        bad_modules = (None, Mock(side_effect=RuntimeError('decode boom')), None, None)
        with patch.object(media_prep, '_load_pyscenedetect', return_value=bad_modules):
            with self.assertRaises(RuntimeError):
                shot_search._detect_shots(str(self.clip), detector='adaptive')

    def test_explicit_pyscenedetect_raises_on_failure(self):
        with patch.object(media_prep, '_load_pyscenedetect', side_effect=ValueError('missing')):
            with self.assertRaises(ValueError):
                shot_search._detect_shots(str(self.clip), detector='pyscenedetect')

    def test_auto_keeps_silent_fallback(self):
        with patch.object(media_prep, '_load_pyscenedetect', side_effect=ValueError('missing')):
            shots, _dur, _fps = shot_search._detect_shots(str(self.clip), detector='auto')
        self.assertGreaterEqual(len(shots), 1)
        self.assertAlmostEqual(shots[0][0], 0.0, places=3)


if __name__ == '__main__':
    unittest.main()
