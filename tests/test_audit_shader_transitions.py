"""Unit tests for shader-fx transition recognition and seam mismatch alerts in audit_project."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'src/openedit_engine/runtime/scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import audit_project  # noqa: E402


class ShaderTransitionConnectionQCTests(unittest.TestCase):
    def test_recognizes_shader_fx_transition_bridges_across_entry_and_exit_cuts(self):
        with tempfile.TemporaryDirectory(prefix='oe-audit-shader-') as tmp:
            root = Path(tmp)
            tr_dir = root / 'tr01'
            tr_dir.mkdir()
            tr_mp4 = tr_dir / 'transition.mp4'
            tr_mp4.write_bytes(b'ftyp')
            (tr_dir / 'shader-fx-report.json').write_text(json.dumps({
                'status': 'passed',
                'operation': 'shader-fx',
                'mode': 'transition',
                'preset': 'luma_highlight',
                'output': str(tr_mp4),
            }), encoding='utf-8')

            tr2_dir = root / 'tr02'
            tr2_dir.mkdir()
            tr2_mp4 = tr2_dir / 'transition.mp4'
            tr2_mp4.write_bytes(b'ftyp')
            (tr2_dir / 'shader-fx-report.json').write_text(json.dumps({
                'status': 'passed',
                'operation': 'shader-fx',
                'mode': 'transition',
                'preset': 'organic_diagonal_wipe',
                'output': str(tr2_mp4),
            }), encoding='utf-8')

            v1 = [
                {'path': str(root / 'c01.mp4'), 'start': 0.0, 'duration': 5.0},
                {'path': str(tr_mp4), 'start': 5.0, 'duration': 0.7},
                {'path': str(root / 'c02.mp4'), 'start': 5.7, 'duration': 4.3},
                {'path': str(tr2_mp4), 'start': 10.0, 'duration': 0.8},
                {'path': str(root / 'c03.mp4'), 'start': 10.8, 'duration': 5.2},
                {'path': str(root / 'c04.mp4'), 'start': 16.0, 'duration': 4.0},
                {'path': str(root / 'c05.mp4'), 'start': 20.0, 'duration': 4.0},
                {'path': str(root / 'c06.mp4'), 'start': 24.0, 'duration': 4.0},
            ]
            # Add one more shader bridge to stay below HARD_CUT_RATIO_ALERT
            tr3_dir = root / 'tr03'
            tr3_dir.mkdir()
            tr3_mp4 = tr3_dir / 'transition.mp4'
            tr3_mp4.write_bytes(b'ftyp')
            (tr3_dir / 'shader-fx-report.json').write_text(json.dumps({
                'status': 'passed',
                'operation': 'shader-fx',
                'mode': 'transition',
                'preset': 'burn',
                'output': str(tr3_mp4),
            }), encoding='utf-8')
            v1[5] = {'path': str(tr3_mp4), 'start': 16.0, 'duration': 0.7}
            v1[6] = {'path': str(root / 'c04.mp4'), 'start': 16.7, 'duration': 3.3}

            qc = audit_project._analyze_connection_qc({'clips': v1, 'overlays': []}, v1)

        self.assertEqual(qc['shader_transition_clips'], 3)
        self.assertEqual(qc['shader_seam_mismatches'], [])
        self.assertEqual(qc['connected_by'].get('shader_transition'), 6)
        self.assertEqual(qc['hard_cuts'], 1)
        self.assertEqual(qc['warnings'], [])

    def test_flags_shader_seam_mismatch_when_neighbor_has_camera_motion_or_grading(self):
        with tempfile.TemporaryDirectory(prefix='oe-audit-seam-') as tmp:
            root = Path(tmp)
            tr_dir = root / 'tr01'
            tr_dir.mkdir()
            tr_mp4 = tr_dir / 'transition.mp4'
            tr_mp4.write_bytes(b'ftyp')
            (tr_dir / 'shader-fx-report.json').write_text(json.dumps({
                'operation': 'shader-fx',
                'mode': 'transition',
                'preset': 'crystal_prism_dissolve',
                'output': str(tr_mp4),
            }), encoding='utf-8')

            v1 = [
                {'path': str(root / 'c01.mp4'), 'start': 0.0, 'duration': 5.0,
                 'camera_motion': {'drift_mode': 'drift_push', 'drift': 0.03}},
                {'path': str(tr_mp4), 'start': 5.0, 'duration': 0.7},
                {'path': str(root / 'c02.mp4'), 'start': 5.7, 'duration': 4.3,
                 'grading': {'contrast': 5.0}},
            ]
            qc = audit_project._analyze_connection_qc({'clips': v1, 'overlays': []}, v1)

        self.assertEqual(qc['shader_transition_clips'], 1)
        self.assertEqual(len(qc['shader_seam_mismatches']), 2)
        self.assertEqual(qc['shader_seam_mismatches'][0]['neighbor_fields'], ['camera_motion'])
        self.assertEqual(qc['shader_seam_mismatches'][1]['neighbor_fields'], ['grading'])
        self.assertTrue(any('shader-fx transition seam' in w for w in qc['warnings']))

    def test_ignores_shader_fx_effect_mode_and_mismatched_filename(self):
        with tempfile.TemporaryDirectory(prefix='oe-audit-ignore-') as tmp:
            root = Path(tmp)
            fx_dir = root / 'fx01'
            fx_dir.mkdir()
            fx_mp4 = fx_dir / 'effect.mp4'
            fx_mp4.write_bytes(b'ftyp')
            (fx_dir / 'shader-fx-report.json').write_text(json.dumps({
                'operation': 'shader-fx',
                'mode': 'effect',
                'preset': 'deep_glow',
                'output': str(fx_mp4),
            }), encoding='utf-8')

            tr_dir = root / 'tr_wrong'
            tr_dir.mkdir()
            other_mp4 = tr_dir / 'main_clip.mp4'
            other_mp4.write_bytes(b'ftyp')
            (tr_dir / 'shader-fx-report.json').write_text(json.dumps({
                'operation': 'shader-fx',
                'mode': 'transition',
                'preset': 'burn',
                'output': str(tr_dir / 'transition.mp4'),
            }), encoding='utf-8')

            v1 = [
                {'path': str(fx_mp4), 'start': 0.0, 'duration': 2.0},
                {'path': str(other_mp4), 'start': 2.0, 'duration': 2.0},
            ]
            qc = audit_project._analyze_connection_qc({'clips': v1, 'overlays': []}, v1)

        self.assertEqual(qc['shader_transition_clips'], 0)
        self.assertEqual(qc['hard_cuts'], 1)


if __name__ == '__main__':
    unittest.main()
