"""Tests for mixed-media multi-track LK/homography tracking, EC keyframe bridge, occluded compositing, and audit."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'))

from openedit_engine import api  # noqa: E402
import mixed_media  # noqa: E402


def _write_video(frames_bgr, out_path, fps=24):
    from fractions import Fraction
    import av

    h, w = frames_bgr[0].shape[:2]
    with av.open(str(out_path), mode='w') as container:
        stream = container.add_stream('libx264', rate=fps)
        stream.width = w
        stream.height = h
        stream.pix_fmt = 'yuv420p'
        stream.sample_aspect_ratio = Fraction(1, 1)
        stream.options = {'crf': '10'}
        for img in frames_bgr:
            vf = av.VideoFrame.from_ndarray(img, format='bgr24')
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def _make_textured_card(w, h, seed=7):
    rng = np.random.default_rng(seed)
    card = np.full((h, w, 3), 220, dtype=np.uint8)
    for y in range(8, h - 8, 12):
        for x in range(8, w - 8, 12):
            col = tuple(int(v) for v in rng.integers(30, 210, size=3))
            cv2.rectangle(card, (x, y), (x + 6, y + 6), col, -1)
    cv2.rectangle(card, (2, 2), (w - 3, h - 3), (30, 35, 45), 3)
    return card


class MixedMediaTests(unittest.TestCase):
    def test_phone_frame_plane_tracking_occlusion_and_contact_shadow(self):
        """Example 1: Phone-frame planar tracking + warp + contact shadow + behind/front occlusion."""
        w, h = 320, 200
        card = _make_textured_card(110, 130, seed=11)
        frames = []
        gt_quads = []
        for i in range(10):
            bg = np.full((h, w, 3), (28, 32, 38), dtype=np.uint8)
            dx, dy = i * 4.0, i * 1.5
            q = [[90 + dx, 30 + dy], [200 + dx, 34 + dy], [196 + dx, 162 + dy], [86 + dx, 158 + dy]]
            gt_quads.append(q)
            warped = mixed_media.warp_quad_rgba(card, q, (w, h), border_feather=1.2, specular_strength=0.12)
            bg = mixed_media.composite_occluded_layers(bg, front_bgra=warped)
            frames.append(bg)

        with tempfile.TemporaryDirectory(prefix='mm-phone-') as td:
            tdp = Path(td)
            vid = tdp / 'phone.mp4'
            _write_video(frames, vid)
            spec = {
                'input': str(vid),
                'cuts': [],
                'tracks': [{
                    'id': 'phone_screen',
                    'mode': 'plane',
                    'frame_start': 0,
                    'frame_end': 9,
                    'anchors': [
                        {'frame': 0, 'quad': gt_quads[0]},
                        {'frame': 9, 'quad': gt_quads[9]},
                    ],
                }],
            }
            spec_p = tdp / 'spec.json'
            spec_p.write_text(json.dumps(spec), encoding='utf-8')
            out_dir = tdp / 'out'
            res = subprocess.run(
                api.command_for('mixed-media', ['--spec', str(spec_p), '--out', str(out_dir)]),
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            report = json.loads((out_dir / 'mixed_media_tracks.json').read_text(encoding='utf-8'))
            tr = report['tracks']['phone_screen']
            self.assertEqual(tr['status'], 'tracked')
            self.assertEqual(tr['lost_count'], 0)
            self.assertIsNotNone(tr['max_reanchor_drift_px'])
            self.assertLess(tr['max_reanchor_drift_px'], 3.5)

            # Verify contact shadow + person occlusion on phone rim
            base = frames[4].copy()
            person_matte = np.zeros((h, w), dtype=np.float32)
            person_matte[15:45, 130:170] = 1.0  # miniature feet standing on top rim of phone
            shadow = mixed_media.render_contact_shadow_mask(
                (h, w), [gt_quads[4][0], gt_quads[4][1]], radius_px=12.0, offset=(0.0, 2.0), strength=0.5,
            )
            behind = np.zeros((h, w, 4), dtype=np.uint8)
            behind[:, :, :3] = (0, 220, 255)
            behind[:, :, 3] = 255
            comp = mixed_media.composite_occluded_layers(
                base, behind_bgra=behind, person_matte=person_matte, contact_shadow=shadow,
            )
            # Behind layer is occluded where person stands
            self.assertGreater(float(shadow.max()), 0.3)
            self.assertLess(int(comp[25, 150, 2]), 180)
            self.assertGreater(int(comp[10, 10, 2]), 200)

    def test_blade_segment_tracking_and_ec_keyframe_bridge(self):
        """Example 2: Rotating katana blade segment tracking + EffectCraft native keyframe bridge."""
        w, h = 320, 200
        frames = []
        gt_segs = []
        rng = np.random.default_rng(42)
        bg_tex = rng.integers(20, 55, size=(h, w, 3), dtype=np.uint8)
        for i in range(10):
            img = bg_tex.copy()
            ang = math.radians(-20.0 + i * 4.5)
            p0 = [110.0 + i * 2.0, 110.0 - i * 1.0]
            p1 = [p0[0] + 95.0 * math.cos(ang), p0[1] + 95.0 * math.sin(ang)]
            gt_segs.append((p0, p1))
            cv2.line(img, (int(p0[0]), int(p0[1])), (int(p1[0]), int(p1[1])), (235, 240, 250), 6, cv2.LINE_AA)
            cv2.circle(img, (int(p0[0]), int(p0[1])), 9, (40, 50, 220), -1)
            cv2.circle(img, (int(p1[0]), int(p1[1])), 7, (255, 220, 60), -1)
            frames.append(img)

        with tempfile.TemporaryDirectory(prefix='mm-blade-') as td:
            tdp = Path(td)
            vid = tdp / 'blade.mp4'
            _write_video(frames, vid)
            spec = {
                'input': str(vid),
                'cuts': [10],
                'tracks': [{
                    'id': 'katana_blade',
                    'mode': 'segment',
                    'frame_start': 0,
                    'frame_end': 9,
                    'anchors': [
                        {'frame': 0, 'p0': gt_segs[0][0], 'p1': gt_segs[0][1]},
                        {'frame': 9, 'p0': gt_segs[9][0], 'p1': gt_segs[9][1]},
                    ],
                }],
            }
            spec_p = tdp / 'spec.json'
            spec_p.write_text(json.dumps(spec), encoding='utf-8')
            out_dir = tdp / 'out'
            res = subprocess.run(
                api.command_for('mixed-media', ['--spec', str(spec_p), '--out', str(out_dir)]),
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            report = json.loads((out_dir / 'mixed_media_tracks.json').read_text(encoding='utf-8'))
            tr = report['tracks']['katana_blade']
            self.assertEqual(tr['kind'], 'segment')
            self.assertGreater(tr['measured_count'], 0)
            # Angle should evolve positively across the slash
            self.assertGreater(tr['samples'][-1]['angle_deg'], tr['samples'][0]['angle_deg'] + 25.0)

            # Bridge to EffectCraft declarative keyframes
            ec_bridge = mixed_media.build_ec_keyframes_from_track(
                tr, fps=24.0, offset_xy=(5.0, -3.0), include_rotation=True,
            )
            paths = [g['path'] for g in ec_bridge['keyframes']]
            self.assertEqual(paths, ['transform/position', 'transform/rotation'])
            self.assertEqual(ec_bridge['keyframes'][0]['interpolation'], 'linear')
            self.assertEqual(set(ec_bridge['keyframes'][0]['keys'][0].keys()), {'time', 'value'})
            self.assertEqual(len(ec_bridge['keyframes'][0]['keys']), 10)
            self.assertEqual(ec_bridge['meta']['track_id'], 'katana_blade')

    def test_palm_occlusion_loss_reanchor_and_error_guards(self):
        """Example 3: Palm tracking with intentional occlusion loss + re-anchor + security/input guards."""
        w, h = 240, 160
        frames = []
        for i in range(10):
            img = np.full((h, w, 3), 25, dtype=np.uint8)
            if i == 4:
                # Intentional full-black occlusion frame forces LK loss
                frames.append(np.zeros((h, w, 3), dtype=np.uint8))
                continue
            cx, cy = 80 + i * 8, 90 - i * 2
            cv2.circle(img, (cx, cy), 14, (190, 210, 235), -1)
            cv2.rectangle(img, (cx - 6, cy - 6), (cx + 6, cy + 6), (40, 60, 120), 2)
            frames.append(img)

        with tempfile.TemporaryDirectory(prefix='mm-palm-') as td:
            tdp = Path(td)
            vid = tdp / 'palm.mp4'
            _write_video(frames, vid)
            spec = {
                'input': str(vid),
                'cuts': [],
                'tracks': [{
                    'id': 'palm_center',
                    'mode': 'point',
                    'frame_start': 0,
                    'frame_end': 9,
                    'max_fb_error': 1.5,
                    'anchors': [
                        {'frame': 0, 'point': [80, 90]},
                        {'frame': 7, 'point': [136, 76]},
                    ],
                }],
            }
            spec_p = tdp / 'spec.json'
            spec_p.write_text(json.dumps(spec), encoding='utf-8')
            out_dir = tdp / 'out'
            res = subprocess.run(
                api.command_for('mixed-media', ['--spec', str(spec_p), '--out', str(out_dir)]),
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            report = json.loads((out_dir / 'mixed_media_tracks.json').read_text(encoding='utf-8'))
            tr = report['tracks']['palm_center']
            self.assertEqual(tr['status'], 'partial_lost')
            self.assertIn(4, tr['lost_frames'])
            # Lost frame must never pretend to be lk_measured
            s4 = next(s for s in tr['samples'] if s['frame'] == 4)
            self.assertTrue(s4['lost'])
            self.assertEqual(s4['source'], 'lost_interpolated')
            # Re-anchor at frame 7 restores tracking
            s7 = next(s for s in tr['samples'] if s['frame'] == 7)
            self.assertFalse(s7['lost'])
            self.assertEqual(s7['source'], 'anchor')

            # Local bounce light stays confined to person matte
            matte = np.zeros((h, w), dtype=np.float32)
            matte[70:110, 120:155] = 1.0
            ll = mixed_media.render_local_light_tint((h, w), (136, 76), radius_px=45.0, strength=0.35)
            lit = mixed_media.composite_occluded_layers(frames[7], person_matte=matte, local_light=ll)
            self.assertEqual(tuple(lit[10, 10]), tuple(frames[7][10, 10]))
            self.assertGreater(int(lit[80, 136, 2]), int(frames[7][80, 136, 2]))

            # Guard 1: reject crossing source cut
            bad_cut = dict(spec, cuts=[5])
            bad_p = tdp / 'bad_cut.json'
            bad_p.write_text(json.dumps(bad_cut), encoding='utf-8')
            r_cut = subprocess.run(
                api.command_for('mixed-media', ['--spec', str(bad_p), '--out', str(tdp / 'out_cut')]),
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertNotEqual(r_cut.returncode, 0)
            self.assertIn('crosses source cut', r_cut.stdout + r_cut.stderr)

            # Guard 2: reject unsafe track id (path traversal)
            bad_id = {
                'input': str(vid),
                'tracks': [{'id': '../escape', 'mode': 'point', 'frame_start': 0, 'frame_end': 2,
                            'anchors': [{'frame': 0, 'point': [80, 90]}]}],
            }
            bad_id_p = tdp / 'bad_id.json'
            bad_id_p.write_text(json.dumps(bad_id), encoding='utf-8')
            r_id = subprocess.run(
                api.command_for('mixed-media', ['--spec', str(bad_id_p), '--out', str(tdp / 'out_id')]),
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertNotEqual(r_id.returncode, 0)

            # Guard 3: reject degenerate quad / NaN / existing out dir
            self.assertFalse(mixed_media.validate_quad([[0, 0], [10, 0], [10, 0], [0, 0]], w, h))
            self.assertFalse(mixed_media.validate_quad([[float('nan'), 0], [10, 0], [10, 10], [0, 10]], w, h))
            r_exist = subprocess.run(
                api.command_for('mixed-media', ['--spec', str(spec_p), '--out', str(out_dir)]),
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertNotEqual(r_exist.returncode, 0)

    def test_audit_flags_repeat_and_respects_intentional_motif_repeat(self):
        segs_bad = [
            {'collage_form': 'desk_photo', 'camera_motion_family': 'overhead_push'},
            {'collage_form': 'desk_photo', 'camera_motion_family': 'overhead_push'},
        ]
        rep_bad = mixed_media.audit_mixed_media_sequence({}, segments=segs_bad, matte_edge_jitter=0.25)
        self.assertEqual(rep_bad['status'], 'attention')
        codes = {i['code'] for i in rep_bad['issues']}
        self.assertIn('adjacent_visual_form_repeat', codes)
        self.assertIn('matte_edge_jitter_high', codes)
        self.assertEqual(rep_bad['continuous_visual_review'], 'unverified')

        segs_ok = [
            {'collage_form': 'desk_photo', 'camera_motion_family': 'overhead_push'},
            {'collage_form': 'desk_photo', 'camera_motion_family': 'overhead_push', 'intentional_motif_repeat': True},
        ]
        rep_ok = mixed_media.audit_mixed_media_sequence({}, segments=segs_ok, matte_edge_jitter=0.05)
        self.assertEqual(rep_ok['status'], 'passed')


if __name__ == '__main__':
    unittest.main()
