"""Unit tests for prompt_craft taxonomy, model-native compilation, and enhanced prompt_guard linting."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import prompt_craft  # noqa: E402
import prompt_craft_self_check  # noqa: E402
import prompt_guard  # noqa: E402


class PromptCraftTests(unittest.TestCase):
    def test_catalog_completeness_and_categories(self):
        cat = prompt_craft.list_catalog('all')
        self.assertEqual(cat['status'], 'passed')
        self.assertEqual(len(cat['camera']), 22)
        self.assertEqual(set(cat['phase']), {'preemptive', 'sync', 'delayed', 'refuse_follow'})
        self.assertEqual(len(cat['scale']), 12)
        self.assertEqual(len(cat['lens']), 6)
        self.assertEqual(len(cat['lighting']), 7)
        self.assertEqual(len(cat['film_stock']), 5)
        self.assertEqual(set(cat['models']['video']), {
            'veo', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
        })
        self.assertEqual(set(cat['models']['image']), {
            'flux', 'midjourney', 'gpt_image', 'seedream', 'nano3',
        })
        for move_id, info in cat['camera'].items():
            self.assertTrue(info['en'] and info['zh'], move_id)
            self.assertTrue(info['anime_2d_en'] and info['anime_2d_zh'], move_id)
            self.assertTrue(info['post_fallback'], move_id)
        with self.assertRaises(ValueError):
            prompt_craft.list_catalog('unknown_cat')

    def test_compile_across_video_and_image_models(self):
        base = {
            'scale': 'mcu',
            'lens': '35mm',
            'camera_move': 'dolly_in',
            'phase': 'preemptive',
            'trigger': 'glass clinks',
            'end_state': 'her eyes locking onto the letter',
            'subject': 'a courier in a trench coat',
            'action': 'reaches slowly across the table',
            'environment': 'rain-lit cafe booth',
            'lighting': 'rembrandt',
            'film_stock': 'vision3_500t',
            'sfx': 'porcelain cup clink',
            'duration': 6,
        }
        for model in ('veo', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan'):
            for lang in ('zh', 'en'):
                with self.subTest(model=model, lang=lang):
                    res = prompt_craft.compile_shot_prompt({**base, 'model': model, 'lang': lang})
                    self.assertEqual(res['status'], 'passed', res)
                    self.assertTrue(res['prompt'])
                    self.assertEqual(res['warnings'], [], (model, lang, res['warnings']))
                    if model == 'runway':
                        self.assertEqual(res['negative_prompt'], '')
                    if model == 'hailuo':
                        self.assertIn('N/A', res['prompt'])
                    if model == 'veo':
                        self.assertIn('SFX:', res['prompt'])

        # Wan static hold includes anti-drift lock
        wan_lock = prompt_craft.compile_shot_prompt({
            'model': 'wan', 'lang': 'en', 'camera_move': 'static_hold',
            'subject': 'bronze incense burner', 'environment': 'quiet temple altar',
        })
        self.assertIn('unmoving shot, camera remains fixed and steady', wan_lock['prompt'])
        self.assertEqual(wan_lock['warnings'], [])

        # HappyWan 21:9 close-up adds headroom safeguard automatically
        hw_21_9 = prompt_craft.compile_shot_prompt({
            'model': 'happywan', 'lang': 'zh', 'scale': 'cu', 'aspect': '21:9',
            'camera_move': 'static_hold', 'subject': '新娘手持捧花微笑',
        })
        self.assertIn('头顶留白', hw_21_9['prompt'])
        self.assertEqual(hw_21_9['warnings'], [])

        # Image models: flux has no negative_prompt; midjourney appends --ar
        flux_res = prompt_craft.compile_shot_prompt({
            'model': 'flux', 'lang': 'en', 'scale': 'ws', 'lens': '24mm',
            'camera_move': 'static_hold', 'subject': 'empty cobbled alley at dawn',
            'lighting': 'soft_natural',
        })
        self.assertEqual(flux_res['negative_prompt'], '')
        self.assertEqual(flux_res['warnings'], [])

        mj_res = prompt_craft.compile_shot_prompt({
            'model': 'midjourney', 'lang': 'en', 'scale': 'ms', 'lens': '50mm',
            'camera_move': 'static_hold', 'subject': 'watchmaker workbench',
            'aspect': '16:9',
        })
        self.assertIn('--ar 16:9', mj_res['prompt'])

    def test_medium_safeguards_2d_anime_and_3d_animation(self):
        anime = prompt_craft.compile_shot_prompt({
            'model': 'veo', 'medium': '2d_anime', 'lang': 'en',
            'scale': 'cu', 'lens': '85mm', 'camera_move': 'rack_focus',
            'lighting': 'chiaroscuro', 'film_stock': 'vision3_500t',
            'subject': 'a young swordsman turns slowly', 'duration': 4,
        })
        low = anime['prompt'].lower()
        for banned in ('85mm', 'shallow depth of field', 'bokeh', 'film grain', 'steadicam', 'gimbal', 'dolly'):
            self.assertNotIn(banned, low, anime['prompt'])
        self.assertEqual(anime['warnings'], [], anime['warnings'])

        anim3d = prompt_craft.compile_shot_prompt({
            'model': 'sora', 'medium': '3d_animation', 'lang': 'en',
            'scale': 'ms', 'camera_move': 'crane_up_reveal',
            'film_stock': 'portra_400', 'subject': 'a clay-textured crab general raises his pincer',
        })
        self.assertIn('stylized 3D animated', anim3d['prompt'])
        self.assertNotIn('photorealistic', anim3d['prompt'].lower())
        self.assertEqual(anim3d['warnings'], [], anim3d['warnings'])

    def test_enhanced_prompt_guard_linters_and_axis_check(self):
        # Vague buzzwords without physical anchors
        self.assertTrue(any('Vague buzzword warning' in w for w in prompt_guard.lint_prompt(
            '电影感高级感震撼大片感画面', is_video=True
        )))
        # With concrete lens + lighting + camera move -> clean
        self.assertEqual(prompt_guard.lint_prompt(
            '35mm 缓推推镜，伦勃朗光配青蓝阴影，电影感克制表达', is_video=True
        ), [])

        # Multi-axis conflict + Kling stricter 2-axis cap
        self.assertTrue(any('Multi-axis camera conflict' in w for w in prompt_guard.lint_prompt(
            'pan left while tilting up and dolly in', is_video=True
        )))
        self.assertTrue(any('Multi-axis camera conflict' in w for w in prompt_guard.lint_prompt(
            'pan left while tilting up', model='kling', is_video=True
        )))

        # High-risk AI camera fallback guidance
        hr = prompt_guard.lint_prompt('镜头完成镜面穿镜变装再做360度环绕', is_video=True)
        self.assertTrue(any('High-risk AI camera warning' in w and 'portal_mirror_composite' in w for w in hr))

        # 2D optical leakage & 3D realism leakage
        self.assertTrue(any('2D medium optical-leakage' in w for w in prompt_guard.lint_prompt(
            '85mm shallow depth of field with film grain', medium='2d_anime'
        )))
        self.assertTrue(any('3D medium realism-leakage' in w for w in prompt_guard.lint_prompt(
            'stylized 3D animated crab with photorealistic pores', medium='3d_animation'
        )))

        # Literal metaphor, Veo dialogue budget, FLUX/Runway negative bans, Seedance int seconds, 21:9 headroom
        self.assertTrue(any('Literal-metaphor hazard' in w for w in prompt_guard.lint_prompt(
            'She glides like a mermaid across the floor', is_video=True
        )))
        self.assertTrue(any('Veo dialogue budget' in w for w in prompt_guard.lint_prompt(
            'Say "one two three four five six seven eight nine ten"', model='veo', duration=4, is_video=True
        )))
        self.assertTrue(any('Model negative-prompt' in w for w in prompt_guard.lint_prompt(
            'empty street --no cars', model='flux'
        )))
        self.assertTrue(any('Model negative-prompt' in w for w in prompt_guard.lint_prompt(
            'slow push in, without blur', model='runway'
        )))
        self.assertTrue(any('Seedance duration' in w for w in prompt_guard.lint_prompt(
            'slow dolly in', model='seedance', duration=4.5, is_video=True
        )))
        self.assertTrue(any('21:9 headroom' in w for w in prompt_guard.lint_prompt(
            '近景特写手持仙女棒微笑', model='happywan', aspect='21:9', is_video=True
        )))

        # 180-degree axis jump warning & unknown camera_move error in validate_cast_and_blocking
        res_bad = prompt_guard.validate_cast_and_blocking({}, [
            {'id': 'S1', 'scene_id': 'cafe', 'lighting': 'day', 'camera_axis': 'left_side', 'camera_move': 'dolly_in'},
            {'id': 'S2', 'scene_id': 'cafe', 'lighting': 'day', 'start_frame_from': 's1.png',
             'camera_axis': 'right_side', 'camera_move': 'bogus_move'},
        ])
        self.assertEqual(res_bad['status'], 'failed')
        self.assertTrue(any('unknown camera_move' in e for e in res_bad['errors']))
        self.assertTrue(any('180-degree axis jump' in w for w in res_bad['warnings']))

    def test_cli_end_to_end_and_self_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            out_json = tmp_dir / 'compiled.json'
            proc = subprocess.run(
                [
                    sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'compile',
                    '--model', 'veo', '--lang', 'zh', '--camera-move', 'dolly_in',
                    '--scale', 'mcu', '--lens', '35mm', '--subject', '主角推门而入',
                    '--duration', '4', '--out', str(out_json),
                ],
                cwd=tmp_dir, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload['status'], 'passed')
            self.assertTrue(out_json.is_file())

            # Existing --out refusal
            proc_dup = subprocess.run(
                [
                    sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'compile',
                    '--model', 'veo', '--camera-move', 'static_hold', '--out', str(out_json),
                ],
                cwd=tmp_dir, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_dup.returncode, 2)

            # Self-check runner
            sc = prompt_craft_self_check.check(tmp_dir / 'self_check')
            self.assertEqual(sc['status'], 'passed')


if __name__ == '__main__':
    unittest.main()
