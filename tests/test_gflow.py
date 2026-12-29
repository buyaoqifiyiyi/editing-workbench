"""Unit tests for optional Google Flow (gflow-cli) integration."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import gflow  # noqa: E402
import gflow_self_check  # noqa: E402
import prompt_guard  # noqa: E402
import runtime_paths  # noqa: E402


class GflowTests(unittest.TestCase):
    def test_discover_gflow_cli_explicit_env_and_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / ('gflow.exe' if os.name == 'nt' else 'gflow')
            fake.write_text('stub', encoding='utf-8')
            self.assertEqual(runtime_paths.discover_gflow_cli(str(fake)), fake.resolve())
            with self.assertRaises(ValueError):
                runtime_paths.discover_gflow_cli('relative-gflow')
            with self.assertRaises(ValueError):
                runtime_paths.discover_gflow_cli(str(Path(directory) / 'missing-gflow'))
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': str(fake)}):
                self.assertEqual(runtime_paths.discover_gflow_cli(), fake.resolve())
            with patch.dict(os.environ, {'OPENEDIT_GFLOW_CLI': ''}), \
                    patch.object(runtime_paths.shutil, 'which', return_value=str(fake)):
                self.assertEqual(runtime_paths.discover_gflow_cli(), fake.resolve())

    def test_gflow_offline_self_check_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            outcome = gflow_self_check.check(Path(directory) / 'out')
            self.assertEqual(outcome['status'], 'passed')
            self.assertTrue(len(outcome['checks']) >= 6)

    def test_retiring_model_advisory_and_dry_run_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / 'out'
            res = gflow.cmd_video(type('Args', (), {
                'prompt': 'sunset ocean waves',
                'out': str(out_dir),
                'mode': 'auto',
                'name': None,
                'initial_frame': None,
                'end_frame': None,
                'ref': [],
                'model': 'omni-flash',
                'aspect': '16:9',
                'duration': 6,
                'resolution': '720p',
                'count': 1,
                'max_credits': 30,
                'project': None,
                'profile': None,
                'browser_visibility': 'headless',
                'normalize': True,
                'target_fps': 30,
                'review_note': None,
                'dry_run': True,
                'cli': None,
            })())
            self.assertEqual(res['status'], 'dry_run')
            self.assertIn('--out-dir', res['command'])
            self.assertIn('--max-credits', res['command'])
            self.assertTrue(any('2026-12-07' in w for w in res['warnings']))

    def test_image_nano3_dry_run_flags(self):
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / 'out'
            for model in ('nano3', 'nano-3'):
                res = gflow.cmd_image(type('Args', (), {
                    'prompt': 'minimalist studio product shot',
                    'out': str(out_dir),
                    'name': None,
                    'ref': [],
                    'model': model,
                    'aspect': '16:9',
                    'count': 1,
                    'project': None,
                    'profile': None,
                    'browser_visibility': 'headless',
                    'review_note': None,
                    'dry_run': True,
                    'cli': None,
                })())
                self.assertEqual(res['status'], 'dry_run')
                self.assertEqual(res['model'], model)
                idx = res['command'].index('--model')
                self.assertEqual(res['command'][idx + 1], model)

    def test_image_v0118_retiring_nano_pro_and_expanded_aspects(self):
        self.assertIn('nano-pro', gflow.RETIRING_MODELS)
        self.assertEqual(len(gflow.IMAGE_ASPECTS), 14)
        with tempfile.TemporaryDirectory() as directory:
            out_dir = Path(directory) / 'out'
            res = gflow.cmd_image(type('Args', (), {
                'prompt': 'ultrawide cinema banner',
                'out': str(out_dir),
                'name': None,
                'ref': [],
                'model': 'nano-pro',
                'aspect': '21:9',
                'count': 1,
                'project': None,
                'profile': None,
                'browser_visibility': 'headless',
                'review_note': None,
                'dry_run': True,
                'cli': None,
            })())
            self.assertEqual(res['status'], 'dry_run')
            self.assertTrue(any('2026-12-22' in w for w in res['warnings']))
            idx = res['command'].index('--aspect')
            self.assertEqual(res['command'][idx + 1], '21:9')

    def test_video_input_frame_quality_warns_on_low_res_and_aspect_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root_dir = Path(directory)
            low_img = root_dir / 'low_1024x576.png'
            vert_img = root_dir / 'vert_576x1024.png'
            hd_img = root_dir / 'hd_2720x1530.png'
            gflow_self_check._make_png(low_img, size=(1024, 576))
            gflow_self_check._make_png(vert_img, size=(576, 1024))
            gflow_self_check._make_png(hd_img, size=(2720, 1530))

            base_kwargs = dict(
                prompt='slow push in', out=str(root_dir / 'out'), mode='auto',
                name=None, end_frame=None, ref=[], model='omni-1.2', aspect='16:9',
                duration=5, resolution='720p', count=1, max_credits=30,
                project=None, profile=None, browser_visibility='headless',
                normalize=True, target_fps=30, review_note=None, dry_run=True, cli=None,
            )
            res_low = gflow.cmd_video(type('Args', (), {**base_kwargs, 'initial_frame': str(low_img)})())
            self.assertTrue(res_low['input_frame_qc'][0]['low_res'])
            self.assertFalse(res_low['input_frame_qc'][0]['aspect_mismatch'])
            self.assertTrue(any('nano3' in w and '1024x576' in w for w in res_low['warnings']))

            res_vert = gflow.cmd_video(type('Args', (), {**base_kwargs, 'initial_frame': str(vert_img)})())
            self.assertTrue(res_vert['input_frame_qc'][0]['low_res'])
            self.assertTrue(res_vert['input_frame_qc'][0]['aspect_mismatch'])
            self.assertTrue(any('mismatches target aspect 16:9' in w for w in res_vert['warnings']))

            res_hd = gflow.cmd_video(type('Args', (), {**base_kwargs, 'initial_frame': str(hd_img)})())
            self.assertFalse(res_hd['input_frame_qc'][0]['low_res'])
            self.assertFalse(res_hd['input_frame_qc'][0]['aspect_mismatch'])
            self.assertFalse(any('below 1280x720' in w or 'mismatches target aspect' in w for w in res_hd['warnings']))

    def test_image_period_costume_translation_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            root_dir = Path(directory)
            ref_img = root_dir / 'tashu_ref.png'
            gflow_self_check._make_png(ref_img, size=(512, 512))
            base = dict(
                out=str(root_dir / 'out'), name=None, model='nano3', aspect='9:16', count=1,
                project=None, profile=None, browser_visibility='headless', review_note=None, dry_run=True, cli=None,
            )

            # Literal copy phrasing in ancient Three Kingdoms i2i should warn
            res_copy = gflow.cmd_image(type('Args', (), {
                **base, 'ref': [str(ref_img)],
                'prompt': '三国古风军师水獭，保留参考图的蓝米色服装和圆框眼镜，手持白羽扇',
            })())
            self.assertTrue(any('costume' in w.lower() or '服装' in w or '交领' in w for w in res_copy['warnings']))

            # Missing explicit period garment structure in ancient i2i should warn
            res_vague = gflow.cmd_image(type('Args', (), {
                **base, 'ref': [str(ref_img)],
                'prompt': '古风军师水獭站在城墙上，圆框眼镜，手持白羽扇',
            })())
            self.assertTrue(any('Reference-to-period costume warning' in w for w in res_vague['warnings']))

            # Translated period tailoring should pass cleanly
            res_ok = gflow.cmd_image(type('Args', (), {
                **base, 'ref': [str(ref_img)],
                'prompt': '三国古风军师水獭，保留圆框眼镜与蓝米海浪配色，身穿交领右衽宽袖古风鹤氅配贝壳盘扣，手持白羽扇',
            })())
            self.assertFalse(any('Reference-to-period costume warning' in w for w in res_ok['warnings']))

            # Explicit time-travel crossover, modern setting, or t2i without ref should not warn
            for kw in (
                {'ref': [str(ref_img)], 'prompt': '主角穿越回三国，穿着现代卫衣站在城墙上'},
                {'ref': [str(ref_img)], 'prompt': '现代办公室水獭，保留参考图马甲'},
                {'ref': [], 'prompt': '三国古风城墙场景空镜'},
            ):
                res_exempt = gflow.cmd_image(type('Args', (), {**base, **kw})())
                self.assertFalse(any('Reference-to-period costume warning' in w for w in res_exempt['warnings']))

    def test_video_crowd_species_and_flow_direction_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            root_dir = Path(directory)
            base_vid = dict(
                out=str(root_dir / 'out'), name=None, mode='t2v', initial_frame=None, end_frame=None, ref=[],
                model='veo31-fast', aspect='9:16', duration=8, resolution='720p', count=1, max_credits=30,
                project=None, profile=None, browser_visibility='headless',
                normalize=True, target_fps=30, review_note=None, dry_run=True, cli=None,
            )

            # Vague crab army retreat with human limb verb should emit all 3 warnings
            res_bad = gflow.cmd_video(type('Args', (), {
                **base_vid,
                'prompt': '蟹将军叉腰大喊，身后黑甲蟹大军慌乱多米诺挤撞撤退',
            })())
            self.assertTrue(any('Non-human crowd species warning' in w for w in res_bad['warnings']))
            self.assertTrue(any('Non-human anatomy warning' in w for w in res_bad['warnings']))
            self.assertTrue(any('Crowd flow direction warning' in w for w in res_bad['warnings']))

            # Explicit non-human crowd anatomy + negative guard + creature limbs + unified flow vector stays clean
            res_good = gflow.cmd_video(type('Args', (), {
                **base_vid,
                'prompt': '蟹将军高举双蟹螯大喊，身后所有小兵均为非人类蟹脸、双黑眼柄与小蟹钳（严禁肉色人脸），全军统一从左向右同向狂奔撤退，擦肩顺路把蟹将军挤转过去',
            })())
            self.assertFalse(any('Non-human crowd species warning' in w for w in res_good['warnings']))
            self.assertFalse(any('Non-human anatomy warning' in w for w in res_good['warnings']))
            self.assertFalse(any('Crowd flow direction warning' in w for w in res_good['warnings']))

    def test_prompt_guard_pink_elephant_bleeding_and_cast_blocking(self):
        # Pink-elephant negative bans in positive prompt
        pink_w = prompt_guard.lint_prompt('晴朗日光前线，严禁肉色人脸，不要黑夜，绝无圆形头盔', is_video=True)
        self.assertTrue(any('Pink-elephant prompt pollution warning' in w for w in pink_w))

        # Unanchored 3+ subject roles -> attribute bleeding warning
        bleed_w = prompt_guard.lint_prompt('蟹将军站在前方，传令兵急报，娜娜在城头张望，大军准备冲锋', is_video=True)
        self.assertTrue(any('Attribute-bleeding warning' in w for w in bleed_w))

        # Cast-bible & spatial/lighting blocking gates
        bad_bible = {
            'series': 'tashu',
            'era': 'three_kingdoms',
            'characters': [
                {'id': 'crab_general', 'role': 'lead', 'ref_path': 'ref_crab.jpg', 'period_tailoring': '玄黑鎏金甲'},
                {'id': 'crab_crowd', 'role': 'crowd', 'ref_path': ''},
            ],
        }
        bad_shots = [
            {
                'id': 'S1', 'scene_id': 'frontline', 'lighting': 'night', 'cast': ['crab_general'],
                'blocking_type': 'siege', 'has_gate': True,
            },
            {
                'id': 'S2', 'scene_id': 'frontline', 'lighting': 'sunny_day', 'cast': ['crab_general', 'crab_crowd'],
                'blocking_type': 'stampede',
            },
        ]
        bad_res = prompt_guard.validate_cast_and_blocking(bad_bible, bad_shots)
        self.assertEqual(bad_res['status'], 'failed')
        joined_err = '\n'.join(bad_res['errors'])
        self.assertIn('missing dedicated ref image', joined_err)
        self.assertIn('Same-scene lighting shock', joined_err)
        self.assertIn('must chain from previous shot tail frame', joined_err)
        self.assertIn('requires explicit camera_side', joined_err)
        self.assertIn('requires explicit flow_direction', joined_err)

        good_bible = {
            'series': 'tashu',
            'era': 'three_kingdoms',
            'characters': [
                {'id': 'crab_general', 'role': 'lead', 'ref_path': 'ref_crab.jpg', 'period_tailoring': '玄黑鎏金甲'},
                {'id': 'crab_crowd', 'role': 'crowd', 'ref_path': 'ref_crowd.jpg', 'period_tailoring': '暗青灰蟹壳黑甲'},
            ],
        }
        good_shots = [
            {
                'id': 'S1', 'scene_id': 'frontline', 'lighting': 'sunny_day', 'cast': ['crab_general'],
                'blocking_type': 'siege', 'camera_side': 'wall_top_looking_out', 'has_gate': True, 'gate_state': 'closed',
            },
            {
                'id': 'S2', 'scene_id': 'frontline', 'lighting': 'sunny_day', 'cast': ['crab_general', 'crab_crowd'],
                'start_frame_from': 'S1_tail.jpg', 'blocking_type': 'stampede', 'flow_direction': 'L->R',
            },
        ]
        with tempfile.TemporaryDirectory() as directory:
            root_dir = Path(directory)
            cb_path = root_dir / 'cast-bible.json'
            sh_path = root_dir / 'shots.json'
            cb_path.write_text(json.dumps(good_bible, ensure_ascii=False), encoding='utf-8')
            sh_path.write_text(json.dumps(good_shots, ensure_ascii=False), encoding='utf-8')
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res_lint = gflow.cmd_lint(type('Args', (), {
                    'prompt': '晴朗白昼前线，暗青灰蟹壳小兵从左向右狂奔',
                    'ref': [], 'is_video': True,
                    'cast_bible': str(cb_path), 'shots': str(sh_path),
                })())
            self.assertEqual(res_lint['status'], 'passed', res_lint)
            self.assertEqual(res_lint['errors'], [])

    def test_video_generation_blocks_hard_prompt_bugs_unless_forced(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_prompt = '纯现场环境音，无背景音乐；高潮时刻鼓点骤停爆发。'
            base_ns = dict(
                mode='t2v', initial_frame=None, end_frame=None, ref=[],
                model='veo-lite', aspect='16:9', duration=4, resolution='720p',
                count=1, max_credits=None, normalize=False, target_fps=30,
                project=None, profile=None, browser_visibility='auto',
                review_note=None, name='test', cli=None, out=tmp, prompt=bad_prompt,
            )
            with self.assertRaises(ValueError) as ctx:
                gflow.cmd_video(type('Args', (), {**base_ns, 'dry_run': False, 'force': False})())
            self.assertIn('Blocked gflow video generation', str(ctx.exception))
            dry = gflow.cmd_video(type('Args', (), {**base_ns, 'dry_run': True, 'force': False})())
            self.assertEqual(dry['prompt_guard']['status'], 'blocked')
            self.assertTrue(dry['prompt_guard']['blockers'])

    def test_credits_command_flags_compatible_with_0124(self):
        seen = []

        class FakeProc:
            returncode = 0
            stdout = json.dumps({'credits': 1200})
            stderr = ''

        def fake_run(_cli, sub_args, **_kwargs):
            seen.append(list(sub_args))
            return FakeProc()

        with tempfile.TemporaryDirectory() as tmp:
            fake_cli = Path(tmp) / ('gflow.exe' if os.name == 'nt' else 'gflow')
            fake_cli.write_text('stub', encoding='utf-8')
            with patch.object(gflow, '_run_gflow', side_effect=fake_run):
                r_user = gflow.cmd_credits(type('Args', (), {
                    'cli': str(fake_cli), 'all': False, 'profile': 'work', 'refresh': True,
                })())
                r_list = gflow.cmd_credits(type('Args', (), {
                    'cli': str(fake_cli), 'all': True, 'profile': 'work', 'refresh': True,
                })())
        self.assertEqual(r_user['status'], 'ok')
        self.assertEqual(r_list['status'], 'ok')
        self.assertEqual(seen[0], ['credits', 'user', '--json', '--profile', 'work', '--refresh'])
        self.assertEqual(seen[1], ['credits', 'list', '--json', '--refresh'])


if __name__ == '__main__':
    unittest.main()
