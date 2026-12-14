"""Offline unit & integration tests for whitebox (live-action mannequin + scene.json previs)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import runtime_core as core  # noqa: E402
import whitebox  # noqa: E402
import whitebox_self_check  # noqa: E402


class WhiteboxTests(unittest.TestCase):
    def test_solver_math_determinism_and_follow_extrapolation(self):
        path = [
            {'t': 0, 'p': [0.0, 0.0, 10.0], 'ease': 'linear'},
            {'t': 5, 'p': [0.0, 0.0, 0.0], 'ease': 'linear'},
        ]
        p_neg, v_neg = whitebox.sample_path(path, -2.0)
        self.assertAlmostEqual(p_neg[2], 14.0, places=5)
        self.assertAlmostEqual(v_neg[2], -10.0, places=5)
        self.assertAlmostEqual(whitebox.yaw_along_path([0.0, 0.0, 5.0]), 0.0, places=6)
        self.assertAlmostEqual(whitebox.yaw_along_path([5.0, 0.0, 0.0]), whitebox.math.pi / 2.0, places=6)
        self.assertAlmostEqual(whitebox.fov_y_to_mm(whitebox.mm_to_fov_y(35.0)), 35.0, places=5)

        sh1 = whitebox.shake_offset(1.25, {'amp': 0.03, 'freq': 1.5, 'phase': 0.7})
        sh2 = whitebox.shake_offset(1.25, {'amp': 0.03, 'freq': 1.5, 'phase': 0.7})
        self.assertEqual(sh1, sh2)

    def test_scaffold_and_probe_zero_red(self):
        with tempfile.TemporaryDirectory(prefix='wb_tpl_') as tmp:
            for tpl in ('multicam', 'topdown_formation', 'photo_corridor'):
                out_json = Path(tmp) / f'{tpl}.json'
                res = whitebox.scaffold_scene(tpl, out_json)
                self.assertEqual(res['status'], 'passed')
                probe = whitebox.probe_scene(core.read_json(out_json), label=tpl, verbose=True)
                self.assertEqual(probe['red_count'], 0, (tpl, probe['issues']))
                self.assertEqual(probe['status'], 'passed')

    def test_probe_catches_geometric_failures(self):
        base = {
            'meta': {'duration': 4, 'fps': 30, 'aspect': '16:9', 'hero': 'hero', 'formationRadius': 8.0},
            'world': {
                'ground': {'type': 'plane', 'size': 50, 'color': 'ground'},
                'props': [{'shape': 'box', 'size': [4, 4, 4], 'pos': [0, 0, 5], 'color': 'env'}],
            },
            'subjects': [
                {'id': 'hero', 'shape': 'human', 'height': 1.75, 'color': 'hero', 'path': [{'t': 0, 'p': [0, 0, 0]}, {'t': 4, 'p': [0, 0, 0]}]},
                {'id': 'ally', 'shape': 'human', 'height': 1.75, 'color': 'second', 'path': [{'t': 0, 'p': [0, 0, 0.1]}, {'t': 4, 'p': [0, 0, 0.1]}]},
            ],
            'shots': [
                {'t': [0, 2], 'rig': 'static', 'pos': [0, 1.5, 5], 'lookAt': 'hero', 'lens': 35},
                {'t': [2, 4], 'rig': 'topdown', 'center': 'hero', 'height': 10, 'lens': 50},
            ],
        }
        pr = whitebox.probe_scene(base, label='broken')
        self.assertEqual(pr['status'], 'failed')
        msgs = '\n'.join(i['msg'] for i in pr['issues'])
        self.assertIn('钻进实体内部', msgs)
        self.assertIn('死时间', msgs)
        self.assertIn('重叠', msgs)
        self.assertIn('队形半径', msgs)

        # Non-integer frames & conflicting aspect vs width/height
        bad_meta = {
            'meta': {'duration': 2.5, 'fps': 25, 'aspect': '16:9', 'width': 1080, 'height': 1920, 'hero': 'hero'},
            'world': {},
            'subjects': [{'id': 'hero', 'shape': 'human', 'height': 1.75, 'path': [{'t': 0, 'p': [0, 0, 0]}, {'t': 2.5, 'p': [0, 0, -5]}]}],
            'shots': [{'t': [0, 2.5], 'rig': 'static', 'pos': [0, 1.5, 5], 'lookAt': 'hero', 'lens': 35}],
        }
        pr2 = whitebox.probe_scene(bad_meta, label='bad_meta')
        self.assertEqual(pr2['status'], 'failed')
        msgs2 = '\n'.join(i['msg'] for i in pr2['issues'])
        self.assertIn('conflicts with width/height', msgs2)
        self.assertIn('不是整数帧', msgs2)

    def test_compile_scene_prompt_and_moving_platform_warning(self):
        with tempfile.TemporaryDirectory(prefix='wb_prm_') as tmp:
            sc_path = Path(tmp) / 'mc.json'
            whitebox.scaffold_scene('multicam', sc_path)
            sc = core.read_json(sc_path)
            res = whitebox.compile_scene_prompt(sc, platform='seedance')
            self.assertEqual(res['status'], 'passed')
            self.assertIn('参考 @白模1 的：', res['video_prompt'])
            self.assertIn('不从 @白模1 继承：', res['video_prompt'])
            self.assertIn('不从 @图片1 继承：', res['video_prompt'])
            self.assertEqual(res['cuts'], [4.0, 7.5, 10.0])

            # Moving platform >4.5 m/s warning
            sc['subjects'][0]['path'] = [{'t': 0, 'p': [0, 0, 0]}, {'t': 12, 'p': [0, 0, -100]}]
            res2 = whitebox.compile_scene_prompt(sc, platform='flow')
            self.assertIsNotNone(res2['moving_platform_warning'])
            self.assertIn('移动平台', res2['moving_platform_warning'])

    def test_photo_grid_unicode_path(self):
        with tempfile.TemporaryDirectory(prefix='wb_pg_') as tmp:
            src = Path(tmp) / '走廊原图.png'
            out = Path(tmp) / '走廊网格输出.jpg'
            img = np.full((360, 640, 3), 200, dtype=np.uint8)
            cv2.line(img, (0, 360), (320, 180), (20, 20, 20), 2)
            whitebox._write_image_unicode(src, img)
            res = whitebox.render_photo_grid(src, out)
            self.assertEqual(res['status'], 'passed')
            self.assertTrue(out.is_file())
            self.assertGreater(res['diagonal_lines_drawn'], 0)

    def test_mannequin_prompt_presets_and_lint(self):
        for preset in ('blank_joint', 'single_clay', 'multi_redwhite', 'multi_white'):
            res = whitebox.build_mannequin_prompt(
                stage='stage1',
                preset=preset,
                platform='flow' if preset == 'blank_joint' else 'seedance',
                subject_count=2 if 'multi' in preset else 1,
                gender='young_female',
                source_duration=14.25,
                aspect='16:9',
                keep_prop='雨伞' if preset == 'blank_joint' else None,
            )
            self.assertEqual(res['status'], 'passed', preset)
            self.assertEqual(res['recommended_target_duration_sec'], 15)
            self.assertEqual(res['warnings'], [], (preset, res['warnings']))

        st2 = whitebox.build_mannequin_prompt(
            stage='stage2', preset='multi_redwhite', platform='seedance', hero_desc='红衣领舞',
        )
        self.assertIn('不从 @视频1 继承', st2['prompt'])
        self.assertEqual(st2['warnings'], [], st2['warnings'])

    def test_analyze_assemble_and_build_self_check(self):
        with tempfile.TemporaryDirectory(prefix='wb_self_') as tmp:
            res = whitebox_self_check.check(Path(tmp) / 'sc')
            self.assertEqual(res['status'], 'passed')
            self.assertEqual(len(res['checks']), 6)

    def test_cli_dispatch(self):
        with tempfile.TemporaryDirectory(prefix='wb_cli_') as tmp:
            sc_path = Path(tmp) / 'sc.json'
            self.assertEqual(whitebox.main(['scaffold', '--template', 'photo_corridor', '--out', str(sc_path)]), 0)
            self.assertEqual(whitebox.main(['probe', '--scene', str(sc_path)]), 0)
            out_md = Path(tmp) / 'prompt.md'
            self.assertEqual(whitebox.main(['prompt', '--scene', str(sc_path), '--out', str(out_md)]), 0)
            self.assertTrue(out_md.is_file())


if __name__ == '__main__':
    unittest.main()
