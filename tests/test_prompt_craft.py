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
        self.assertEqual(len(cat['lighting']), 14)
        self.assertEqual(len(cat['film_stock']), 11)
        self.assertEqual(len(cat['optical_filter']), 6)
        self.assertEqual(set(cat['models']['video']), {
            'veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
            'vidu', 'luma', 'pixverse', 'omnihuman',
        })
        self.assertEqual(set(cat['models']['image']), {
            'flux', 'midjourney', 'gpt_image', 'seedream', 'nano3', 'qwen_image',
        })
        self.assertEqual(set(cat['workflows']), {
            'motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven',
        })
        self.assertEqual(len(cat['genres']), 11)
        self.assertEqual(cat['model_profiles']['sora']['status'], 'discontinued_2026_09')
        self.assertEqual(prompt_craft.list_catalog('genres')['category'], 'genres')
        self.assertEqual(prompt_craft.list_catalog('workflows')['category'], 'workflows')
        self.assertEqual(prompt_craft.list_catalog('model_profiles')['category'], 'model_profiles')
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
        for model in ('veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
                      'vidu', 'luma', 'pixverse', 'omnihuman'):
            for lang in ('zh', 'en'):
                with self.subTest(model=model, lang=lang):
                    res = prompt_craft.compile_shot_prompt({**base, 'model': model, 'lang': lang})
                    self.assertEqual(res['status'], 'passed', res)
                    self.assertTrue(res['prompt'])
                    self.assertEqual(res['warnings'], [], (model, lang, res['warnings']))
                    if model in ('runway', 'luma', 'omni', 'happywan'):
                        self.assertEqual(res['negative_prompt'], '')
                    if model == 'sora':
                        self.assertEqual(res['model_status'], 'discontinued_2026_09')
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

        qw_res = prompt_craft.compile_shot_prompt({
            'model': 'qwen_image', 'lang': 'zh', 'scale': 'cu',
            'camera_move': 'static_hold', 'subject': '玻璃精华瓶身中文标签特写',
        })
        self.assertEqual(qw_res['status'], 'passed')
        self.assertEqual(qw_res['warnings'], [])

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

        # Workflow mode differentiation: short_drama enforces tail_chain, beauty_cosmetics releases tail_chain & warns on stiff I2V overlock
        sd_missing_tail = prompt_guard.validate_cast_and_blocking({}, [
            {'id': 'D1', 'scene_id': 'living_room', 'lighting': 'warm_night'},
            {'id': 'D2', 'scene_id': 'living_room', 'lighting': 'warm_night'},
        ], genre='short_drama')
        self.assertEqual(sd_missing_tail['status'], 'failed')
        self.assertEqual(sd_missing_tail['workflow_mode'], 'continuity_first')
        self.assertTrue(any('must chain from previous shot tail frame' in e for e in sd_missing_tail['errors']))

        cosmetics_free = prompt_guard.validate_cast_and_blocking({}, [
            {'id': 'C1', 'scene_id': 'studio', 'lighting': 'soft_day', 'shot_role': 'sensory_broll', 'generation_mode': 't2v'},
            {'id': 'C2', 'scene_id': 'studio', 'lighting': 'soft_day', 'shot_role': 'product_action', 'generation_mode': 'r2v', 'refs': ['serum_packshot.png']},
            {'id': 'C3', 'scene_id': 'studio', 'lighting': 'soft_day', 'shot_role': 'hero_packshot', 'initial_frame': 'hero_2k.png'},
        ], genre='beauty_cosmetics')
        self.assertEqual(cosmetics_free['status'], 'passed', cosmetics_free)
        self.assertEqual(cosmetics_free['workflow_mode'], 'motion_first')
        self.assertEqual(cosmetics_free['warnings'], [], cosmetics_free)

        cosmetics_stiff = prompt_guard.validate_cast_and_blocking({}, [
            {'id': 'C1', 'scene_id': 'studio', 'lighting': 'soft_day', 'shot_role': 'sensory_broll', 'initial_frame': 'kf1.png'},
            {'id': 'C2', 'scene_id': 'studio', 'lighting': 'soft_day', 'shot_role': 'product_action', 'initial_frame': 'kf2.png'},
            {'id': 'C3', 'scene_id': 'studio', 'lighting': 'soft_day', 'shot_role': 'hero_packshot', 'initial_frame': 'kf3.png'},
        ], genre='beauty_cosmetics')
        self.assertEqual(cosmetics_stiff['status'], 'passed')
        joined_w = '\n'.join(cosmetics_stiff['warnings'])
        self.assertIn('Stiff I2V risk', joined_w)
        self.assertIn('Stiff I2V overlock warning', joined_w)

        # recommend_workflow coverage
        r_cos = prompt_craft.recommend_workflow('beauty_cosmetics', shot_role='sensory_broll')
        self.assertEqual(r_cos['workflow_mode'], 'motion_first')
        self.assertIn('T2V', r_cos['shot_role_advice'])
        r_sd = prompt_craft.recommend_workflow('short_drama', shot_role='dialogue_continuity')
        self.assertEqual(r_sd['workflow_mode'], 'continuity_first')
        self.assertIn('cast-bible', r_sd['shot_role_advice'])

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

            # Route CLI check
            proc_route = subprocess.run(
                [
                    sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'route',
                    '--genre', 'beauty_cosmetics', '--shot-role', 'product_action',
                ],
                cwd=tmp_dir, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_route.returncode, 0, proc_route.stderr)
            route_payload = json.loads(proc_route.stdout)
            self.assertEqual(route_payload['workflow_mode'], 'motion_first')
            self.assertIn('R2V', route_payload['shot_role_advice'])

            # Self-check runner
            sc = prompt_craft_self_check.check(tmp_dir / 'self_check')
            self.assertEqual(sc['status'], 'passed')

    def test_skill_template_cleanup_and_inline_not_guards(self):
        raw_skill = (
            'CHARACTER: 夏目穗, NOT influencer makeup, NOT Korean retouch, NOT digital HDR.\n'
            'Use {{S1定脸母版}} as reference.\n'
            '[+正向质感块 + 光影块A + 胶片grade模块]\n'
            'NEG: [资产图负面框 + 角色专属负面框]'
        )
        raw_warnings = prompt_guard.lint_prompt(raw_skill)
        self.assertTrue(any('Pink-elephant prompt pollution' in w for w in raw_warnings), raw_warnings)
        self.assertTrue(any('Skill-template residue warning' in w for w in raw_warnings), raw_warnings)
        self.assertTrue(any('Model negative-prompt' in w for w in prompt_guard.lint_prompt(
            'soft daylight portrait, NOT overexposed, NOT HDR', model='flux'
        )))

        cleaned_c = (
            'Analog 35mm Japanese film character reference portrait, 50mm prime lens f/2.2, '
            'soft even diffused natural upper-front window daylight (5200K), '
            'fine natural lip lines and subtle matte muted cherry-pink finish, '
            'not only clear catchlight on iris but also visible limbal ring.'
        )
        self.assertEqual(prompt_guard.lint_prompt(cleaned_c, model='flux'), [])
        self.assertEqual(prompt_guard.lint_prompt('使用 {{Node 12}} 生成日系定妆照'), [])

    def test_video_prompt_richness_gate_and_cinematography_guards(self):
        # Dry prompt & negative-padded prompt must fail strict_richness
        dry_short = '海豹在城墙上挥手大喊，镜头慢慢拉远。'
        padded_neg = (
            '严禁出现现代物品，不要出现熟蟹红壳，绝不允许人类五指手掌，'
            '海豹在城墙上喊话，镜头缓慢推近，不要背景音乐。'
        )
        for cand in (dry_short, padded_neg):
            rep = prompt_guard.score_video_prompt_richness(cand)
            self.assertFalse(rep['passed'], rep)
            warns = prompt_guard.lint_prompt(
                cand, is_video=True, model='seedance', medium='3d_animation',
                strict_camera=True, strict_richness=True,
            )
            self.assertTrue(any('Sparse video prompt warning' in w for w in warns), warns)
            # Without strict_richness, legacy callers stay backward-compatible (no Sparse warning)
            legacy_warns = prompt_guard.lint_prompt(cand, is_video=True, strict_camera=True)
            self.assertFalse(any('Sparse video prompt warning' in w for w in legacy_warns), legacy_warns)

        # Updated guards: '撑腰' triggers crab limb warning, and Chinese camera verbs satisfy strict_camera
        crab_limb_warns = prompt_guard.lint_prompt(
            '蟹将军举着双钳撑腰俯拍喊话', refs=['ref_crab.jpg'], is_video=True, strict_camera=True,
        )
        self.assertTrue(any('Non-human anatomy warning' in w for w in crab_limb_warns), crab_limb_warns)
        self.assertFalse(any('Missing camera anchor' in w for w in crab_limb_warns), crab_limb_warns)

        # Purified rich 6-dimension prompt passes strict_camera + strict_richness with 0 warnings
        rich_prompt = (
            '风格化 3D 喜剧动画（stylized 3D animated feature film look），9:16 竖屏，'
            '参考：娜娜（{{Image 1}}）、蟹将军（{{Image 2}}）。\n'
            '景别机位：0.0–1.2s 近景平视 35mm 轻微手持震感；1.2–3.0s 镜头快速后拉升镜转为大全景俯瞰。\n'
            '纵深层次：前景为穿交领金纹古风锦袍、湿亮绒毛的娜娜（头顶戴歪细金冠）；中景为落尘石城墙垛；'
            '后景为黄土沙地上列阵、身披玄黑鎏金铠甲的暗青灰硬壳黑眼柄蟹兵海洋与斜插战旗。\n'
            '主光材质：左上 5600K 冷白日光；绒毛呈哑光漫反，铠甲呈冷金属反光，蟹钳尖跳出点状高光。\n'
            '动作因果与支撑：0.0s 战鼓震响落尘；0.4s 娜娜腹部贴墙、双前鳍抠住砖缝稳住重心惊颤；'
            '1.2s 后拉升起；2.0s 蟹兵六足抓地举钳咔咔开合。\n'
            '声音时间线：0–3.0s 急促战鼓与蟹钳咔咔响，1.3–2.8s 娜娜奶音急喊：“獭叔！十万螃蟹打过来啦！”，无背景配乐。'
        )
        rich_rep = prompt_guard.score_video_prompt_richness(rich_prompt, medium='3d_animation')
        self.assertTrue(rich_rep['passed'], rich_rep)
        self.assertEqual(rich_rep['score'], 6, rich_rep)

        # Real CLI check: lint returns richness + sparse warning on dry prompt and passes on rich prompt
        proc_dry = subprocess.run(
            [
                sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint',
                '--prompt', dry_short, '--model', 'seedance', '--medium', '3d_animation',
                '--is-video', '--strict-camera', '--strict-richness',
            ],
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc_dry.returncode, 0, proc_dry.stderr)
        dry_json = json.loads(proc_dry.stdout)
        self.assertFalse(dry_json['richness']['passed'])
        self.assertTrue(any('Sparse video prompt warning' in w for w in dry_json['warnings']))

        proc_rich = subprocess.run(
            [
                sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint',
                '--prompt', rich_prompt, '--model', 'seedance', '--medium', '3d_animation',
                '--is-video', '--strict-camera', '--strict-richness', '--ref', 'ref_a.jpg', '--ref', 'ref_b.jpg',
            ],
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc_rich.returncode, 0, proc_rich.stderr)
        rich_json = json.loads(proc_rich.stdout)
        self.assertTrue(rich_json['richness']['passed'])
        self.assertEqual(rich_json['warnings'], [])

    def test_deep_research_models_omni_seedance_happywan_kling(self):
        # 1. Google Flow Omni 1.2 Flash: alias, prose, auto-cut lock, quoted text, delta edit, timeline
        omni_zh = prompt_craft.compile_shot_prompt({
            'model': 'omni-1.2', 'lang': 'zh', 'scale': 'mcu', 'camera_move': 'dolly_in',
            'subject': '咖啡师手冲挂耳咖啡', 'environment': '木质吧台晨光',
            'on_screen_text': '晨间手冲', 'duration': 6,
        })
        self.assertEqual(omni_zh['model'], 'omni')
        self.assertEqual(omni_zh['negative_prompt'], '')
        self.assertIn('单镜头一镜到底持续拍摄（无切镜）', omni_zh['prompt'])
        self.assertIn('"晨间手冲"', omni_zh['prompt'])
        self.assertEqual(omni_zh['warnings'], [], omni_zh['warnings'])

        omni_en = prompt_craft.compile_shot_prompt({
            'model': 'omni', 'lang': 'en', 'scale': 'ms', 'camera_move': 'tracking_follow',
            'subject': 'a trail runner moving steadily', 'environment': 'coastal gravel path at dawn',
            'on_screen_text': 'SUMMER RUN', 'duration': 8,
        })
        self.assertEqual(omni_en['negative_prompt'], '')
        self.assertIn('one continuous unbroken take (no cuts)', omni_en['prompt'])
        self.assertIn('"SUMMER RUN"', omni_en['prompt'])
        self.assertEqual(omni_en['warnings'], [], omni_en['warnings'])

        omni_edit = prompt_craft.compile_shot_prompt({
            'model': 'omni', 'lang': 'en', 'edit_instruction': 'swap the mug color to matte blue',
        })
        self.assertIn('Keep everything else identical', omni_edit['prompt'])
        self.assertEqual(omni_edit['negative_prompt'], '')
        self.assertEqual(omni_edit['warnings'], [], omni_edit['warnings'])

        omni_tl = prompt_craft.compile_shot_prompt({
            'model': 'omni', 'lang': 'en', 'duration': 8,
            'shots_timeline': [
                {'time': '0:00-0:03', 'camera': 'Locked wide shot', 'subject': 'barista', 'action': 'opens jar'},
                {'time': '0:03-0:06', 'camera': 'Close-up', 'subject': 'steam', 'action': 'rises', 'sfx': 'kettle hiss'},
            ],
        })
        self.assertIn('Hard cut.', omni_tl['prompt'])
        self.assertEqual(omni_tl['warnings'], [], omni_tl['warnings'])

        # Omni 1.2 lint traps
        self.assertTrue(any('Omni 1.2 end-frame duration limit' in w for w in prompt_guard.lint_prompt(
            'slow push in, one continuous take', model='omni', duration=12, has_end_frame=True, is_video=True,
        )))
        self.assertTrue(any('Omni 1.2 duration warning' in w for w in prompt_guard.lint_prompt(
            'slow push in', model='omni', duration=4.5, is_video=True,
        )))
        self.assertTrue(any('Omni 1.2 reference cap' in w for w in prompt_guard.lint_prompt(
            'slow push in', model='omni', refs=[f'r{i}.png' for i in range(8)], is_video=True,
        )))
        self.assertTrue(any('Model negative-prompt' in w for w in prompt_guard.lint_prompt(
            'slow push in, without glare', model='omni', is_video=True,
        )))

        # 2. Seedance 2.6 / 2.5: timeline, delta edit, audio tags, subtitle echo trap
        sd_tl = prompt_craft.compile_shot_prompt({
            'model': 'seedance-2.6', 'lang': 'zh', 'duration': 10, 'refs': ['hero.png', 'scene.png'],
            'shots_timeline': [
                {'time': '0-4s', 'camera': '中景前推', 'subject': '@图片1', 'action': '抬手轻触杯沿', 'sfx': '瓷杯轻响'},
                {'time': '4-10s', 'camera': '特写定机位', 'subject': '热气', 'action': '缓慢升起', 'dialogue': '这一杯正好'},
            ],
        })
        self.assertEqual(sd_tl['model'], 'seedance')
        self.assertIn('<音效：瓷杯轻响>', sd_tl['prompt'])
        self.assertIn('{对白：「这一杯正好」}' if '「' in sd_tl['prompt'] else '{对白："这一杯正好"}', sd_tl['prompt'])
        self.assertEqual(sd_tl['warnings'], [], sd_tl['warnings'])

        sd_edit = prompt_craft.compile_shot_prompt({
            'model': 'seedance', 'lang': 'en', 'edit_instruction': 'change jacket from grey to navy wool',
        })
        self.assertIn('delta edit:', sd_edit['prompt'])
        self.assertEqual(sd_edit['warnings'], [], sd_edit['warnings'])

        self.assertTrue(any('Seedance subtitle-leak' in w for w in prompt_guard.lint_prompt(
            '她微笑说：“今晚月色真好”，字幕打出今晚月色真好', model='seedance', duration=6, is_video=True,
        )))

        # 3. HappyWan: timeline, 3d_animation, negative_prompt=='', lint traps
        hw_tl = prompt_craft.compile_shot_prompt({
            'model': 'happywan', 'lang': 'zh', 'duration': 20, 'refs': ['actor.png'],
            'shots_timeline': [
                {'time': '00:00–00:08', 'camera': '黎明全景', 'subject': '@图1', 'action': '沿着阶梯上行', 'sfx': '海风'},
                {'time': '00:08–00:20', 'camera': '中近景缓推', 'subject': '@图1', 'action': '轻声开口', 'dialogue': '天快亮了'},
            ],
        })
        self.assertEqual(hw_tl['negative_prompt'], '')
        self.assertIn('「天快亮了」', hw_tl['prompt'])
        self.assertEqual(hw_tl['warnings'], [], hw_tl['warnings'])

        self.assertTrue(any('HappyWan duration warning' in w for w in prompt_guard.lint_prompt(
            '缓慢推镜', model='happywan', duration=50, is_video=True,
        )))
        self.assertTrue(any('HappyWan frame/reference conflict' in w for w in prompt_guard.lint_prompt(
            '缓慢推镜', model='happywan', has_initial_frame=True, refs=['char.png'], is_video=True,
        )))
        self.assertTrue(any('HappyWan long-form drift' in w for w in prompt_guard.lint_prompt(
            '主角在街道里慢慢走着看夜景', model='happywan', duration=25, is_video=True,
        )))
        self.assertFalse(any('HappyWan long-form drift' in w for w in prompt_guard.lint_prompt(
            '一镜到底连续拍摄：主角在街道里慢慢走着看夜景', model='happywan', duration=25, is_video=True,
        )))

        # 4. Kling 4.5 / 4.0 / O3 / Motion Control
        kling_vid = prompt_craft.compile_shot_prompt({
            'model': 'kling-motion', 'lang': 'zh', 'character_orientation': 'video',
            'camera_move': 'orbit_arc', 'subject': '黑衣舞者', 'environment': '暗调舞台烟雾',
        })
        self.assertEqual(kling_vid['model'], 'kling')
        self.assertNotIn('环绕', kling_vid['prompt'])
        self.assertIn('镜像驱动视频', kling_vid['prompt'])
        self.assertEqual(kling_vid['warnings'], [], kling_vid['warnings'])

        kling_img = prompt_craft.compile_shot_prompt({
            'model': 'kling', 'submodel': 'kling_motion', 'lang': 'en',
            'character_orientation': 'image', 'camera_move': 'dolly_in',
            'subject': 'a street musician', 'environment': 'neon alley at night',
        })
        self.assertIn('dolly-in', kling_img['prompt'])
        self.assertIn('static-camera driving video', kling_img['prompt'])
        self.assertEqual(kling_img['warnings'], [], kling_img['warnings'])

        kling_tl = prompt_craft.compile_shot_prompt({
            'model': 'kling-o3', 'lang': 'en', 'duration': 10, 'refs': ['hero.png', 'bottle.png'],
            'shots_timeline': [
                {'time': '0-4s', 'camera': 'Macro wide shot', 'subject': '@Element2', 'action': 'sits on wet stone'},
                {'time': '4-10s', 'camera': 'Medium push-in', 'subject': '@Element1', 'action': 'picks up @Element2'},
            ],
        })
        self.assertIn('@Element1', kling_tl['prompt'])
        self.assertIn('Shot 1 (0-4s):', kling_tl['prompt'])
        self.assertIn('Hard cut.', kling_tl['prompt'])
        self.assertEqual(kling_tl['warnings'], [], kling_tl['warnings'])

        self.assertTrue(any('Kling O3 / Motion Control prompt length' in w for w in prompt_guard.lint_prompt(
            'A' * 2050, model='kling', submodel='kling_o3', is_video=True,
        )))
        self.assertTrue(any('Kling O3 duration warning' in w for w in prompt_guard.lint_prompt(
            'slow dolly in', model='kling', submodel='kling_o3', duration=20, is_video=True,
        )))
        self.assertFalse(any('Attribute-bleeding' in w for w in prompt_guard.lint_prompt(
            '@Element1 蟹将军站在城头，@Element2 传令兵急报，@Element3 大军集结', model='kling', is_video=True,
        )))

    def test_cinema_lighting_and_optical_filter_presets_and_guards(self):
        jp = prompt_craft.compile_shot_prompt({
            'model': 'veo', 'medium': 'live_action', 'lang': 'en',
            'scale': 'mcu', 'lens': '50mm', 'camera_move': 'static_hold',
            'subject': 'a young woman standing beside a frosted window',
            'lighting': 'japanese_backlight_air',
            'film_stock': 'fuji_eterna_250d',
            'optical_filter': 'white_mist_1_4',
            'duration': 6,
        })
        self.assertEqual(jp['status'], 'passed')
        self.assertEqual(jp['warnings'], [])
        self.assertIn('White Mist', jp['prompt'])
        self.assertIn('Eterna', jp['prompt'])
        self.assertIn('cyan-slate', jp['prompt'])

        anime_safe = prompt_craft.compile_shot_prompt({
            'model': 'veo', 'medium': '2d_anime', 'lang': 'zh',
            'scale': 'cu', 'camera_move': 'dolly_in',
            'subject': '少女靠在窗边',
            'lighting': 'japanese_backlight_air',
            'film_stock': 'fuji_eterna_250d',
            'optical_filter': 'white_mist_1_4',
            'duration': 4,
        })
        self.assertEqual(anime_safe['warnings'], [])
        self.assertNotIn('白柔', anime_safe['prompt'])

        self.assertTrue(any('2D medium optical-leakage' in w for w in prompt_guard.lint_prompt(
            '白柔 1/4 White Mist 柔光镜效果', medium='2d_anime',
        )))
        self.assertTrue(any('Lighting contradiction' in w for w in prompt_guard.lint_prompt(
            'plain seamless light-gray plaster wall with strong side-backlight chiaroscuro 4:1 contrast',
            medium='live_action',
        )))
        self.assertTrue(any('Lighting contrast contradiction' in w for w in prompt_guard.lint_prompt(
            'Fujifilm Eterna 250D with 1/4 White Mist and heavy teal and orange crushed black shadows',
            medium='live_action',
        )))

    def test_reference_asset_routes_and_camera_gear_guards(self):
        # 1. Dirty mix: character-bearing keyframe + character portrait triggers collision warning
        col = prompt_guard.lint_prompt(
            'slow push in along crossing',
            refs=['look_spring_crossing.png', 'ref_yuma_front.png'],
            model='seedance-2.6', is_video=True,
        )
        self.assertTrue(any('Reference role collision' in w for w in col), col)

        # Back-to-front reveal exception clears collision warning (still needs env lighting handoff if backlit)
        b2f = prompt_guard.lint_prompt(
            'character turns around gently',
            refs=['look_spring_crossing.png', 'ref_yuma_front.png'],
            model='seedance-2.6', is_video=True, back_to_front_reveal=True,
        )
        self.assertFalse(any('Reference role collision' in w for w in b2f), b2f)

        # 2. Composite turnaround sheet straight into R2V warns
        sheet = prompt_guard.lint_prompt(
            'character walks forward',
            refs=['char_turnaround_sheet.png'],
            model='seedance-2.5', is_video=True,
        )
        self.assertTrue(any('Composite turnaround-sheet warning' in w for w in sheet), sheet)
        sheet_zh = prompt_guard.lint_prompt(
            '人物向前走', refs=['角色三视图.png'], model='seedance-2.5', is_video=True,
        )
        self.assertTrue(any('Composite turnaround-sheet warning' in w for w in sheet_zh), sheet_zh)

        # 3. Neutral studio turnaround ref into backlit scene warns without lighting handoff
        bleed = prompt_guard.lint_prompt(
            '强烈逆光中青年微笑',
            refs=['ref_yuma_front.png', 'env_crossing_empty.png'],
            model='seedance-2.6', is_video=True, ref_strategy='asset_modular',
        )
        self.assertTrue(any('Studio-flat turnaround lighting bleed warning' in w for w in bleed), bleed)

        # Compiler auto-injects environmental lighting handoff under asset_modular + directional lighting
        compiled_mod = prompt_craft.compile_shot_prompt({
            'model': 'seedance-2.6', 'medium': 'live_action', 'lang': 'zh',
            'scale': 'ms', 'camera_move': 'static_hold',
            'subject': '青年立于道口', 'environment': '樱花道口',
            'lighting': 'japanese_backlight_air',
            'reference_strategy': 'asset_modular',
            'refs': ['ref_yuma_front.png', 'env_crossing_empty.png'],
            'duration': 6,
        })
        self.assertEqual(compiled_mod['status'], 'passed')
        self.assertEqual(compiled_mod['reference_strategy'], 'asset_modular')
        self.assertIn('舍弃参考图棚拍平光', compiled_mod['prompt'])
        self.assertFalse(any('Studio-flat turnaround' in w for w in compiled_mod['warnings']), compiled_mod['warnings'])
        self.assertFalse(any('Reference role collision' in w for w in compiled_mod['warnings']), compiled_mod['warnings'])

        # 4. Camera gear noun leakage warns; compiled static_hold (EN) no longer emits 'tripod'
        self.assertTrue(any('Camera-gear noun leakage' in w for w in prompt_guard.lint_prompt(
            '三脚架固定广角全景，破晓雪站', model='seedance-2.5', is_video=True,
        )))
        self.assertTrue(any('Camera-gear noun leakage' in w for w in prompt_guard.lint_prompt(
            'static tripod hold watching the snowy station', model='veo', is_video=True,
        )))
        self.assertFalse(any('Camera-gear noun leakage' in w for w in prompt_guard.lint_prompt(
            '幕后片场记录，画面里有一个三脚架', model='veo', is_video=True,
        )))
        static_en = prompt_craft.compile_shot_prompt({
            'model': 'veo', 'medium': 'live_action', 'lang': 'en',
            'scale': 'ws', 'camera_move': 'static_hold', 'subject': 'empty snowy station', 'duration': 6,
        })
        self.assertNotIn('tripod', static_en['prompt'].lower())
        self.assertEqual(static_en['warnings'], [], static_en['warnings'])

        # 5. validate_cast_and_blocking: environments/props + no blind char injection into keyframe_anchored I2V
        bible = {
            'characters': [{'id': 'yuma', 'role': 'lead', 'ref_views': {'front': 'ref_yuma_front.png'}}],
            'environments': [
                {'id': 'crossing_clean', 'empty_plate_path': 'env_crossing_empty.png'},
                {'id': 'crossing_dirty', 'empty_plate_path': 'look_spring_crossing.png'},
            ],
            'props': [{'id': 'minidv', 'ref_path': 'prop_minidv.png'}],
        }
        kf_res = prompt_guard.validate_cast_and_blocking(bible, [{
            'id': 'S25', 'scene_id': 'station', 'generation_mode': 'i2v',
            'initial_frame': 'look_winter_kodak2383.png', 'cast': ['yuma'],
            'prompt': '固定机位缓慢前推，男子举起摄影机。',
        }], genre='short_drama')
        self.assertEqual(kf_res['status'], 'passed', kf_res)
        self.assertFalse(any('Reference role collision' in w for w in kf_res['warnings']), kf_res['warnings'])

        dirty_env = prompt_guard.validate_cast_and_blocking(bible, [{
            'id': 'S05', 'scene_id': 'crossing', 'generation_mode': 'r2v',
            'environment_id': 'crossing_dirty', 'cast': ['yuma'], 'prop_ids': ['minidv'],
            'prompt': '手持微晃跟拍，人物完全受环境空景主光照明舍弃棚拍平光。',
        }], genre='short_drama')
        self.assertTrue(any('looks like a character-bearing keyframe' in w for w in dirty_env['warnings']), dirty_env['warnings'])

        clean_mod = prompt_guard.validate_cast_and_blocking(bible, [{
            'id': 'S05', 'scene_id': 'crossing', 'generation_mode': 'r2v',
            'environment_id': 'crossing_clean', 'cast': ['yuma'], 'prop_ids': ['minidv'],
            'prompt': '手持微晃跟拍，强烈逆光下人物完全受环境空景主光照明舍弃棚拍平光。',
        }], genre='short_drama')
        self.assertEqual(clean_mod['status'], 'passed', clean_mod)
        self.assertEqual(clean_mod['warnings'], [], clean_mod['warnings'])

        # 6. recommend_workflow exposes structured Phase 1 asset_pack_checklist and reference_routes
        r_sd = prompt_craft.recommend_workflow('short_drama')
        self.assertIn('asset_pack_checklist', r_sd)
        self.assertIn('reference_routes', r_sd)
        self.assertEqual(set(r_sd['reference_routes']), {'asset_modular', 'keyframe_anchored', 'pure_t2v'})
        self.assertEqual(prompt_craft.list_catalog('reference_strategies')['category'], 'reference_strategies')

    def test_pov_camera_paradox_and_narrative_storyboard_audit(self):
        # 1. POV camera paradox catches camcorder visible in selfie/first-person POV, allows mirror framing
        paradox_warns = prompt_guard.lint_prompt(
            '2000年代早期4:3复古MiniDV自拍近景视角，银色MiniDV摆在桌上对准自己，温柔浅笑。',
            is_video=True, model='seedance',
        )
        self.assertTrue(any('POV camera paradox' in w for w in paradox_warns), paradox_warns)
        mirror_warns = prompt_guard.lint_prompt(
            '复古MiniDV自拍视角，镜中倒影里女孩手持MiniDV轻笑。',
            is_video=True, model='seedance',
        )
        self.assertFalse(any('POV camera paradox' in w for w in mirror_warns), mirror_warns)

        # 2. Storyboard narrative audit flags passive opening, high scenery density, prop regression, and flat lighting
        bad_shots = [
            {'id': 'S1', 'duration': 6, 'prop_ids': ['tape_04'], 'prompt': '冷蓝冬晨空景，原木书桌与四卷静止磁带。'},
            {'id': 'S2', 'duration': 14, 'prop_ids': ['tape_04'], 'prompt': '冷灰海面风景空镜，微风飘落。'},
            {'id': 'S3', 'duration': 6, 'prop_ids': ['tape_04'], 'prompt': '冷灰清晨撕开塑封，把04磁带装入机身。'},
            {'id': 'S4', 'duration': 6, 'prop_ids': ['tape_04'], 'prompt': '冷灰空景斜影静止。'},
            {'id': 'S5', 'duration': 6, 'prop_ids': ['tape_04'], 'prompt': '冷灰桌面未拆封裹着塑封的04磁带盒静物。'},
        ]
        bad_res = prompt_guard.audit_storyboard_narrative(bad_shots, genre='short_drama')
        self.assertEqual(bad_res['status'], 'attention', bad_res)
        joined = '\n'.join(bad_res['warnings'])
        self.assertIn('Opening clarity note', joined)
        self.assertIn('Passive-scenery density note', joined)
        self.assertIn('Prop state monotonicity warning', joined)
        self.assertIn('Tonal variety note', joined)

        # 3. Linear audio-visual Chinese period drama (calm dialogue opening + gradual lighting shift, no 12s spoiler / ping-pong) passes cleanly
        linear_period_shots = [
            {'id': 'Z1', 'duration': 8, 'lighting': 'motivated_practical', 'prompt': '案前少年低声执刀细雕青玉梅簪，轻声说道{来年梅开还给你}。'},
            {'id': 'Z2', 'duration': 10, 'lighting': 'soft_natural', 'prompt': '庭院清朗日光下长辈召他入堂商议婚书，两人执礼静坐。'},
            {'id': 'Z3', 'duration': 10, 'lighting': 'deakins_motivated_single', 'prompt': '祠堂侧窗斜照，家主推过朱砂契书问道{你当真肯退}。'},
            {'id': 'Z4', 'duration': 10, 'lighting': 'blue_hour_melancholy', 'prompt': '檐下暮色里少年按住衣袖转身离去，背影隐入回廊。'},
            {'id': 'Z5', 'duration': 12, 'lighting': 'overcast_translucent', 'prompt': '庭院灰白阴天她垂眸合上木匣，低唤他姓名告别。'},
        ]
        linear_res = prompt_guard.audit_storyboard_narrative(linear_period_shots, genre='short_drama')
        self.assertEqual(linear_res['status'], 'passed', linear_res)
        self.assertEqual(linear_res['warnings'], [], linear_res)

        # 4. Flashback exempts sealed prop state & strong cold/warm + hook passes cleanly
        good_shots = [
            {'id': 'S1', 'duration': 5, 'prop_ids': ['tape_04'], 'prompt': '冷蓝急诊室外他崩溃撕开塑封取出04磁带。'},
            {'id': 'S2', 'duration': 5, 'flashback': True, 'prop_ids': ['tape_04'], 'prompt': '暖金琥珀樱花下她笑着递出未拆封裹塑封的04磁带。'},
            {'id': 'S3', 'duration': 5, 'prompt': '暴雨暗夜他冲过长桥推开重门。'},
            {'id': 'S4', 'duration': 5, 'prompt': '暖烛窗下两人相拥而笑。'},
            {'id': 'S5', 'duration': 5, 'prompt': '冷雪空院他攥紧断玉跪地落泪。'},
        ]
        good_res = prompt_guard.audit_storyboard_narrative(good_shots, genre='short_drama')
        self.assertEqual(good_res['status'], 'passed', good_res)
        self.assertEqual(good_res['warnings'], [], good_res)

        # 5. CLI --audit-narrative integration
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / 'shots.json'
            bp = Path(tmp) / 'bible.json'
            bp.write_text(json.dumps({'props': [{'id': 'tape_04', 'ref_path': 'tape04.png'}]}, ensure_ascii=False), encoding='utf-8')
            sp.write_text(json.dumps({'genre': 'short_drama', 'shots': bad_shots}, ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint', '--shots', str(sp), '--cast-bible', str(bp), '--audit-narrative'],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIn('narrative_audit', payload)
            self.assertEqual(payload['narrative_audit']['status'], 'attention')

        # 6. Video grain bake warning catches baked grain requests and exempts clean/MiniDV prompts
        grain_warns = prompt_guard.lint_prompt(
            '50mm 固定机位，细腻银盐胶片颗粒，冷灰雨巷灯光。',
            is_video=True, model='seedance',
        )
        self.assertTrue(any('Video grain bake warning' in w for w in grain_warns), grain_warns)
        clean_warns = prompt_guard.lint_prompt(
            '50mm 固定机位，画面锐利清晰，无胶片颗粒，冷灰雨巷灯光。',
            is_video=True, model='seedance',
        )
        self.assertFalse(any('Video grain bake warning' in w for w in clean_warns), clean_warns)
        dv_warns = prompt_guard.lint_prompt(
            'MiniDV 3CCD 手持质感，细微胶片颗粒，窗光柔和。',
            is_video=True, model='seedance',
        )
        self.assertFalse(any('Video grain bake warning' in w for w in dv_warns), dv_warns)

    def test_viral_discipline_and_viral_narrative_gate(self):
        # 1. lint_viral_video_discipline warns when missing 3 pillars, passes with affirmative phrasing (zero pink-elephant clash)
        dry_warns = prompt_guard.lint_prompt(
            '中景少女站在窗边转头看窗外。',
            is_video=True, model='seedance-2.6', medium='live_action', viral_discipline=True,
        )
        joined_dry = '\n'.join(dry_warns)
        self.assertIn('Viral clean-audio discipline', joined_dry)
        self.assertIn('Viral clean-frame discipline', joined_dry)
        self.assertIn('Viral anti-AI-gloss discipline', joined_dry)

        clean_prompt = '中近景35mm轻微手持呼吸感、前景门框遮挡、自然光实拍质感，少女拍下契书，洁净无字无字幕画面，纯现场环境音（无背景音乐）。'
        ok_warns = prompt_guard.lint_prompt(
            clean_prompt,
            is_video=True, model='seedance-2.6', medium='live_action', viral_discipline=True,
        )
        self.assertEqual(ok_warns, [], ok_warns)

        # MV intent exempts no-BGM lock
        mv_warns = prompt_guard.lint_prompt(
            'MV 歌曲高潮，50mm手持跟拍演唱，洁净无字无字幕画面。',
            is_video=True, model='seedance-2.6', medium='live_action', viral_discipline=True,
        )
        self.assertFalse(any('clean-audio' in w for w in mv_warns), mv_warns)

        # 2. audit_storyboard_narrative(..., viral_gate=True) catches all 5 empirical failure modes
        bad_board = [
            {'id': 'B1', 'duration': 6.0, 'prompt': '纯黑屏淡入片名卡，无动作。'},
            {'id': 'B2', 'duration': 6.0, 'prompt': '冷灰空景斜影静止。'},
            {'id': 'B3', 'duration': 6.0, 'prompt': '黑场转场后远景静止。'},
            {'id': 'B4', 'duration': 6.0, 'prompt': '两人沉默对视后结束。'},
        ]
        bad_res = prompt_guard.audit_storyboard_narrative(bad_board, genre='short_drama', viral_gate=True)
        bad_joined = '\n'.join(bad_res['warnings'])
        self.assertIn('Viral opening black-card warning', bad_joined)
        self.assertIn('Viral mid-film black-reset warning', bad_joined)
        self.assertIn('Viral opening hook pacing warning', bad_joined)
        self.assertIn('Viral rhythm monotony warning', bad_joined)
        self.assertIn('Viral concrete-anchor warning', bad_joined)
        self.assertTrue(bad_res['metrics']['starts_black_card_risk'])
        self.assertEqual(bad_res['metrics']['mid_black_card_shots'], ['B3'])
        self.assertEqual(bad_res['metrics']['concrete_anchor_count'], 0)

        # 3. High-hook concrete storyboard passes cleanly
        good_board = [
            {'id': 'G1', 'duration': 2.0, 'lighting': 'deakins_motivated_single', 'prompt': '冷青当铺35mm轻微手持，血指印拍上典契{只剩四个月阳寿}，片名浮在动态画面上，洁净无字无字幕画面，纯现场环境音（无背景音乐）。'},
            {'id': 'G2', 'duration': 1.5, 'lighting': 'deakins_motivated_single', 'prompt': '特写掌柜算盘推过三百二十块旧钞问道{真签吗}，手持呼吸感，洁净无字无字幕画面，纯现场环境音（无背景音乐）。'},
            {'id': 'G3', 'duration': 5.0, 'lighting': 'motivated_practical', 'prompt': '暖金油灯下她拆开十年前旧契发现母亲签名，50mm实拍前景遮挡，洁净无字无字幕画面，纯现场环境音（无背景音乐）。'},
            {'id': 'G4', 'duration': 7.5, 'lighting': 'japanese_backlight_air', 'prompt': '破晓菜市暖光下她捧起一碗热葱油面低声道{够你活到白头}，自然光手持实拍，洁净无字无字幕画面，纯现场环境音（无背景音乐）。'},
        ]
        good_res = prompt_guard.audit_storyboard_narrative(good_board, genre='short_drama', viral_gate=True)
        self.assertEqual(good_res['status'], 'passed', good_res)
        self.assertEqual(good_res['warnings'], [], good_res)
        self.assertGreaterEqual(good_res['metrics']['concrete_anchor_count'], 3)
        self.assertGreaterEqual(good_res['metrics']['shot_duration_cv'], 0.35)

        # 4. CLI integration for --viral-gate --viral-discipline
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / 'shots.json'
            sp.write_text(json.dumps({'genre': 'short_drama', 'shots': good_board}, ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint', '--shots', str(sp), '--audit-narrative', '--viral-gate', '--viral-discipline', '--quick'],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload['status'], 'passed', payload)
            self.assertEqual(payload['warnings'], [], payload)
            self.assertEqual(payload['narrative_audit']['status'], 'passed')

    def test_libtv_canvas_blueprints_and_empirical_lint_guards(self):
        # 1. Blueprints catalog & route integration
        bp_cat = prompt_craft.list_catalog('blueprints')
        self.assertEqual(bp_cat['category'], 'blueprints')
        expected_bps = {
            'voice_anchored_drama', 'commercial_grid_tvc', 'draft_to_upscale_funnel',
            'non_ai_asset_sheet_stitch', 'kling45_packed_multishot',
            'table_driven_30s_vlog', 'minimal_high_remix_flow',
        }
        self.assertEqual(set(bp_cat['blueprints']), expected_bps)

        r_beauty = prompt_craft.recommend_workflow('beauty_cosmetics')
        beauty_ids = [b['id'] for b in r_beauty['recommended_canvas_blueprints']]
        self.assertIn('commercial_grid_tvc', beauty_ids)
        r_drama = prompt_craft.recommend_workflow('short_drama')
        drama_ids = [b['id'] for b in r_drama['recommended_canvas_blueprints']]
        self.assertIn('voice_anchored_drama', drama_ids)

        # 2. Dangling reference phrases & out-of-bounds slots (and zero false positives on normal Chinese prose)
        dang_warns = prompt_guard.lint_prompt(
            '环境参考 ，动作严格参考 中的动作，{{Mixed 5}}转身推门。',
            refs=['ref_a.png', 'ref_b.png'], is_video=True, model='seedance-2.5',
        )
        dang_txt = '\n'.join(dang_warns)
        self.assertIn('Dangling reference phrase warning', dang_txt)
        self.assertIn('Reference slot out-of-bounds warning', dang_txt)
        ok_prose = prompt_guard.lint_dangling_ref_slots('仅供参考，构图2/3比例，主体居中。', refs=['ref_a.png'])
        self.assertEqual(ok_prose, [], ok_prose)

        # 3. BGM directive conflict guard (and clean negative-prefix exemptions)
        bgm_bad = prompt_guard.lint_prompt('无BGM，镜头急推时鼓点骤停。', is_video=True, model='kling-v4-5')
        self.assertTrue(any('BGM directive conflict warning' in w for w in bgm_bad), bgm_bad)
        bgm_ok1 = prompt_guard.lint_prompt('无BGM，镜头急推时风声骤停。', is_video=True, model='kling-v4-5')
        self.assertFalse(any('BGM directive conflict warning' in w for w in bgm_ok1), bgm_ok1)
        bgm_ok2 = prompt_guard.lint_prompt('无BGM、无鼓点，纯现场风声。', is_video=True, model='kling-v4-5')
        self.assertFalse(any('BGM directive conflict warning' in w for w in bgm_ok2), bgm_ok2)

        # 4. Reference-board leak guard (grid / height chart / annotated board)
        board_bad = prompt_guard.lint_prompt(
            '依据四宫格开始演出，主角推门而入。',
            refs=['grid_board.png'], is_video=True, model='kling-v4-5',
        )
        self.assertTrue(any('Reference-board leak warning' in w for w in board_bad), board_bad)
        board_ok = prompt_guard.lint_prompt(
            '四宫格仅作参考，不继承边框与灰底，主角推门而入。',
            refs=['grid_board.png'], is_video=True, model='kling-v4-5',
        )
        self.assertFalse(any('Reference-board leak warning' in w for w in board_ok), board_ok)

    def test_model_tiered_multiview_sheet_policy(self):
        # 1. Seedance 2.5/2.6 & HappyWan accept character multi-view sheets WITH explicit non-inheritance guard
        for mod in ('seedance-2.5', 'seedance-2.6', 'happywan', 'magi-2'):
            warns_ok = prompt_guard.lint_prompt(
                '仅取角色外貌与服装，不继承分栏边框与浅灰底，融入环境光照明，角色缓步走向街角。',
                refs=['角色三视图.png', 'env_street_empty.png'], is_video=True, model=mod,
            )
            self.assertFalse(any('Composite turnaround-sheet warning' in w for w in warns_ok), (mod, warns_ok))
            # Missing non-inheritance guard still warns
            warns_miss = prompt_guard.lint_prompt(
                '角色缓步走向街角。',
                refs=['角色三视图.png', 'env_street_empty.png'], is_video=True, model=mod,
            )
            self.assertTrue(any('Composite turnaround-sheet warning' in w for w in warns_miss), (mod, warns_miss))

        # 2. Veo / Omni / Kling / I2V keyframe_anchored / has_initial_frame still warn even WITH guard
        for mod, kwargs in (
            ('veo', {}),
            ('omni-1.2-flash', {}),
            ('kling-v4-5', {}),
            ('kling-v3-omni', {}),
            ('seedance-2.5', {'has_initial_frame': True}),
            ('seedance-2.5', {'ref_strategy': 'keyframe_anchored'}),
        ):
            warns_block = prompt_guard.lint_prompt(
                '仅取角色外貌与服装，不继承分栏边框与浅灰底，角色缓步走向街角。',
                refs=['char_turnaround_sheet.png'], is_video=True, model=mod, **kwargs,
            )
            self.assertTrue(any('Composite turnaround-sheet warning' in w for w in warns_block), (mod, kwargs, warns_block))

        # 3. Storyboard grids (九宫格/四宫格) still warn even on Seedance 2.5 with non-inheritance guard
        warns_grid = prompt_guard.lint_prompt(
            '九宫格仅作参考，不继承边框与灰底，角色推门。',
            refs=['九宫格分镜.png'], is_video=True, model='seedance-2.5',
        )
        self.assertTrue(any('Composite turnaround-sheet warning' in w for w in warns_grid), warns_grid)

    def test_triad_gate_and_paper_edit_scaffold(self):
        # 1. Weak storyboard triggers Screenwriter + Director + Editor warnings together
        weak_board = [
            {'id': 'T1', 'scene_id': 's1', 'duration': 4.0, 'scale': 'ms', 'emotion_level': 3,
             'dialogue': '这是一段远远超出四秒镜头时长上限而且信息量极其冗长的说明书式中文独白台词', 'prompt': '中景两人对话'},
            {'id': 'T2', 'scene_id': 's1', 'duration': 4.0, 'scale': 'ms', 'emotion_level': 3,
             'dialogue': '第二句同样很长的说明台词', 'prompt': '中景两人对话'},
            {'id': 'T3', 'scene_id': 's1', 'duration': 4.0, 'scale': 'ms', 'emotion_level': 3,
             'prompt': '中景空景静止'},
            {'id': 'T4', 'scene_id': 's1', 'duration': 4.0, 'scale': 'ms', 'emotion_level': 3,
             'prompt': '中景冷灰静止', 'handles_sec': 0.2},
            {'id': 'T5', 'scene_id': 's1', 'duration': 4.0, 'scale': 'ms', 'emotion_level': 3,
             'prompt': '中景结尾'},
        ]
        bad = prompt_guard.audit_triad_storyboard(weak_board, genre='short_drama')
        self.assertEqual(bad['status'], 'attention', bad)
        self.assertEqual(bad['screenwriter']['status'], 'attention', bad['screenwriter'])
        self.assertEqual(bad['director']['status'], 'attention', bad['director'])
        self.assertEqual(bad['editor_paper_edit']['status'], 'attention', bad['editor_paper_edit'])
        joined = '\n'.join(bad['warnings'])
        self.assertIn('[Screenwriter] Dialogue-budget overflow warning', joined)
        self.assertIn('[Screenwriter] Flat emotion-curve warning', joined)
        self.assertIn('[Director] Shot-scale monotony warning', joined)
        self.assertIn('[Director] 30-degree jump-cut warning', joined)
        self.assertIn('[Director] Visual-variety warning', joined)
        self.assertIn('[Editor] Paper-edit rhythm monotony warning', joined)
        self.assertIn('[Editor] Missing cut-motivation design warning', joined)
        self.assertIn('[Editor] Insufficient trim handles warning', joined)

        # 2. Well-crafted triad storyboard passes all three brains cleanly
        strong_board = [
            {'id': 'S1', 'scene_id': 'pawn', 'duration': 2.0, 'handles_sec': 1.0, 'scale': 'cu',
             'camera_angle': 'high', 'camera_move': 'dolly_in', 'beat_change': '立下四个月抵押契约',
             'emotion_level': 6, 'dialogue': '签吧', 'audio_bridge': 'j_cut',
             'prompt': '特写俯拍前推，冷青当铺血指印拍上典契{签吧}，声音先入。'},
            {'id': 'S2', 'scene_id': 'pawn', 'duration': 5.0, 'handles_sec': 1.0, 'scale': 'ws',
             'camera_angle': 'eye', 'camera_move': 'static_hold', 'beat_change': '揭示账本与人群压力',
             'emotion_level': 3, 'cut_motivation': 'reveal_space', 'entry_bridge': 'j_cut', 'tail_chain': True,
             'prompt': '全景固定机位，掌柜推过算盘与三百二十块旧钞，暖灯与冷门对冲。'},
            {'id': 'S3', 'scene_id': 'alley', 'duration': 3.0, 'handles_sec': 1.0, 'scale': 'mcu',
             'camera_angle': 'low', 'camera_move': 'tracking_follow', 'beat_change': '女主抢走退婚书转身离开',
             'emotion_level': 8, 'cut_motivation': 'action_match', 'entry_bridge': 'action_cut',
             'prompt': '中近景仰拍跟拍，破晓雨巷她收起退婚书快步穿行。'},
            {'id': 'S4', 'scene_id': 'noodle', 'duration': 6.5, 'handles_sec': 1.0, 'scale': 'ms',
             'camera_angle': 'ots', 'camera_move': 'static_hold', 'beat_change': '和解并留下暖意余韵',
             'emotion_level': 5, 'cut_motivation': 'emotional_valley', 'entry_bridge': 'l_cut',
             'prompt': '中景过肩静默留白，暖金晨光里热汤面冒起白气。'},
        ]
        good = prompt_guard.audit_triad_storyboard(strong_board, genre='short_drama')
        self.assertEqual(good['status'], 'passed', good)
        self.assertEqual(good['warnings'], [], good['warnings'])

        # 3. CLI --triad-gate --paper-edit-out writes valid openedit.paper_edit.v1 skeleton
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / 'shots.json'
            pe_out = Path(tmp) / 'paper_edit.json'
            sp.write_text(json.dumps({'title': '样片', 'genre': 'short_drama', 'shots': strong_board}, ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint',
                 '--shots', str(sp), '--triad-gate', '--paper-edit-out', str(pe_out)],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload['triad_audit']['status'], 'passed')
            self.assertTrue(pe_out.is_file())
            pe = json.loads(pe_out.read_text(encoding='utf-8'))
            self.assertEqual(pe['schema'], 'openedit.paper_edit.v1')
            self.assertEqual(pe['title'], '样片')
            self.assertEqual(pe['summary']['total_shots'], 4)
            self.assertEqual(pe['timeline_beats'][0]['recommended_gen_duration_sec'], 4.0)
            self.assertEqual(pe['timeline_beats'][3]['end_sec'], 16.5)

    def test_default_gates_action_card_and_generation_blockers(self):
        # 1. route returns action_card & theatrical_anime blueprints
        rt = prompt_craft.recommend_workflow('theatrical_anime')
        self.assertEqual(rt['style_profile'], 'theatrical_anime')
        self.assertEqual(rt['action_card']['presets']['grading_preset'], 'knk_motivated_noir')
        self.assertEqual(rt['action_card']['presets']['shader_chain'], 'wushan_hitstop_impact')
        self.assertIn('non_ai_asset_sheet_stitch', rt['action_card']['blueprints'])

        # 2. lint --shots runs triad/richness/viral checks & emits action_card BY DEFAULT (no --triad-gate flag!)
        weak_ta = [
            {'id': 'A1', 'scene_id': 's1', 'duration': 3.0, 'scale': 'ms', 'prompt': '中景两人对话'},
            {'id': 'A2', 'scene_id': 's2', 'duration': 3.0, 'scale': 'ms', 'prompt': '中景两人对话'},
            {'id': 'A3', 'scene_id': 's3', 'duration': 3.0, 'scale': 'ms', 'prompt': '中景静止'},
            {'id': 'A4', 'scene_id': 's4', 'duration': 3.0, 'scale': 'ms', 'prompt': '中景静止'},
            {'id': 'A5', 'scene_id': 's5', 'duration': 3.0, 'scale': 'ms', 'prompt': '中景结尾'},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / 'ta_shots.json'
            sp.write_text(json.dumps({'genre': 'theatrical_anime', 'shots': weak_ta}, ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint', '--shots', str(sp)],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIn('triad_audit', payload)
            self.assertEqual(payload['action_card']['genre'], 'theatrical_anime')
            self.assertTrue(any('bipolar rhythm warning' in w for w in payload['triad_audit']['warnings']), payload['triad_audit'])

            # --quick explicitly skips default triad audit
            proc_q = subprocess.run(
                [sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint', '--shots', str(sp), '--quick'],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_q.returncode, 0, proc_q.stderr)
            payload_q = json.loads(proc_q.stdout)
            self.assertNotIn('triad_audit', payload_q)

        # 3. compile_storyboard attaches triad_audit and action_card by default
        comp = prompt_craft.compile_storyboard(
            weak_ta, defaults={'model': 'veo', 'medium': '2d_anime'}, genre='theatrical_anime',
        )
        self.assertIn('triad_audit', comp)
        self.assertEqual(comp['action_card']['genre'], 'theatrical_anime')

        # 4. lint_generation_blockers catches deterministic spend bugs as blockers
        blk = prompt_guard.lint_generation_blockers(
            '纯现场环境音，无背景音乐；高潮时刻鼓点骤停。', is_video=True, model='seedance',
        )
        self.assertEqual(blk['status'], 'blocked')
        self.assertTrue(blk['blockers'])
        ok = prompt_guard.lint_generation_blockers(
            '50mm 固定机位，雨夜冷蓝走廊门缝透出暖光，主角缓缓抬头，纯现场雨声与呼吸声（无背景音乐），洁净无字画面。',
            is_video=True, model='veo',
        )
        self.assertEqual(ok['status'], 'passed')
        self.assertEqual(ok['blockers'], [])

    def test_midjourney_compiler_guard_and_action_card_pipeline(self):
        # 1. Niji 2D anime compile with sref/sw/oref/ow/no_terms
        niji_res = prompt_craft.compile_shot_prompt({
            'model': 'midjourney', 'submodel': 'niji', 'medium': '2d_anime',
            'lang': 'en', 'scale': 'ws', 'camera_move': 'static_hold',
            'subject': 'empty rain-slicked concrete pedestrian underpass at midnight',
            'environment': 'single cold cyan-green overhead fluorescent tube',
            'aspect': '16:9',
            'sref': '123456', 'sw': 300,
            'oref': 'https://example.com/char.png', 'ow': 200,
            'no_terms': 'people, text, watermark',
        })
        self.assertEqual(niji_res['warnings'], [], niji_res)
        for token in ('--ar 16:9', '--niji 6', '--sref 123456', '--sw 300', '--oref https://example.com/char.png', '--ow 200', '--no people, text, watermark'):
            self.assertIn(token, niji_res['prompt'], niji_res['prompt'])
        self.assertNotIn('--raw', niji_res['prompt'])

        # 2. Live-action MJ compile emits --raw and --ar
        raw_res = prompt_craft.compile_shot_prompt({
            'model': 'midjourney', 'medium': 'live_action', 'lang': 'en',
            'scale': 'ms', 'lens': '50mm', 'camera_move': 'static_hold',
            'subject': 'minimalist concrete lobby', 'aspect': '16:9',
        })
        self.assertIn('--ar 16:9', raw_res['prompt'])
        self.assertIn('--raw', raw_res['prompt'])
        self.assertEqual(raw_res['warnings'], [], raw_res)

        # 3. MJ lint warns on prose negatives and long Chinese paragraphs, passes clean English + --no
        mj_bad_neg = prompt_guard.lint_prompt(
            'rainy alley without watermark, avoid text, 不要字幕',
            model='midjourney',
        )
        self.assertTrue(any('Midjourney negative-clause warning' in w for w in mj_bad_neg), mj_bad_neg)
        mj_bad_cjk = prompt_guard.lint_prompt('暴雨深夜' * 35, model='midjourney')
        self.assertTrue(any('Midjourney prompt-language/length warning' in w for w in mj_bad_cjk), mj_bad_cjk)
        mj_clean = prompt_guard.lint_prompt(
            'rainy concrete underpass, cold cyan-green fluorescent light --ar 16:9 --niji 6 --no text, watermark',
            model='midjourney',
        )
        self.assertFalse(any('Midjourney negative-clause warning' in w for w in mj_clean), mj_clean)
        self.assertFalse(any('Midjourney prompt-language/length warning' in w for w in mj_clean), mj_clean)

        # 4. Action card automatically surfaces MJ Art-Director pipeline and reference/midjourney
        card = prompt_craft.recommend_workflow('theatrical_anime')['action_card']
        self.assertIn('reference/midjourney', card['must_read_guides'])
        self.assertIn('Midjourney', card['image_pipeline']['art_director'])

    def test_dual_skill_action_combat_and_modern_casting_default_guards(self):
        # 1. short_drama action card exposes libtv_dual_skill, audit_command, and action/casting rules
        card = prompt_craft.recommend_workflow('short_drama')['action_card']
        self.assertIn('film_skill_query', card['libtv_dual_skill'])
        self.assertEqual(card['libtv_dual_skill']['lighting_skill_query'], '光影')
        self.assertIn('--motion-review', card['audit_command'])
        self.assertTrue(any('双 Skill' in r for r in card['rules']), card['rules'])
        self.assertTrue(any('打戏四铁律' in r for r in card['rules']), card['rules'])

        # 2. Default lint_prompt catches combat slow-mo risk, 1-plate stationary lock, and distant camera
        bad_fight = prompt_guard.lint_prompt(
            '中景武打劈砍对决，木屑与水雾爆散，[00:00-00:04]挥刀，[00:04-00:10]对砍。',
            refs=['assets/env_teahouse_empty.png', 'assets/char_a.png'],
            is_video=True,
            model='seedance',
            duration=12,
        )
        self.assertTrue(any('Action speed warning' in w for w in bad_fight), bad_fight)
        self.assertTrue(any('Action blocking warning' in w for w in bad_fight), bad_fight)
        self.assertTrue(any('Action camera warning' in w for w in bad_fight), bad_fight)

        good_fight = prompt_guard.lint_prompt(
            '35mm低角贴身手持跟冲，全程1×真实极速搏杀、无慢动作升格；[00:00-00:04]从酒桌撞进双柱窄道过柱前景遮挡，木屑爆散；[00:04-00:10]过肩急甩砸进后堂柜台震镜。',
            refs=['assets/env_z1.png', 'assets/env_z2.png', 'assets/char_a.png'],
            is_video=True,
            model='seedance',
            duration=10,
        )
        self.assertFalse(any(w.startswith('Action ') for w in good_fight), good_fight)

        # 3. Default lint_prompt catches aged/grungy cliché unless script explicitly requires elderly/gritty
        bad_cast = prompt_guard.lint_prompt(
            '35mm真人古装武侠青年剑客，满脸胡茬、破烂草蓑衣。',
            model='midjourney',
            medium='live_action',
        )
        self.assertTrue(any('Modern casting aesthetic warning' in w for w in bad_cast), bad_cast)
        ok_elder = prompt_guard.lint_prompt(
            '35mm真人古装老者乞丐，满脸胡茬、破烂草蓑衣。',
            model='midjourney',
            medium='live_action',
        )
        self.assertFalse(any('Modern casting aesthetic warning' in w for w in ok_elder), ok_elder)

    def test_director_prompt_architecture_templates_and_default_guards(self):
        # 1. Catalog exposes all 3 director-bible templates
        cat = prompt_craft.list_catalog('prompt_blueprints')
        self.assertEqual(cat['category'], 'prompt_blueprints')
        self.assertEqual(set(cat['prompt_blueprints']), {
            'drama_script_supervisor', 'action_physics_choreography', 'micro_insert_bridge',
        })

        # 2. All 3 templates compile cleanly across major video models with 0 warnings (strict_camera + strict_richness + viral_discipline)
        drama_tl = [
            {'time': '00:00-00:06', 'scale': '四人全景', 'fov': '63° FOV', 'camera': '固定机位',
             'subject': '父母与两名外星人', 'action': '外星人甲认真发问', 'dialogue': '假如您儿子遇到了问题'},
            {'time': '00:06-00:12', 'scale': '近景', 'fov': '29° FOV', 'camera': '轻柔横移',
             'subject': '父亲', 'action': '理所当然的神情停顿了一下', 'restraint': '眼神轻微变化，嘴微张', 'pause_sec': 0.5},
            {'time': '00:12-00:20', 'scale': '近景', 'fov': '29° FOV', 'camera': '固定机位',
             'subject': '外星人甲', 'action': '平静汇报调查结果', 'dialogue': '他说他挺好的', 'pause_sec': 0.5},
        ]
        for model, dur in (('seedance', 20), ('happywan', 20), ('omni', 15)):
            with self.subTest(tpl='drama_script_supervisor', model=model):
                res = prompt_craft.compile_shot_prompt({
                    'model': model, 'lang': 'zh', 'duration': dur,
                    'prompt_template': 'drama_script_supervisor',
                    'refs': ['char_a.png', 'char_b.png', 'env_room.png'],
                    'subject': '客厅四人对话', 'environment': '北方县城傍晚客厅',
                    'shots_timeline': drama_tl, 'lighting': 'deakins_motivated_single',
                })
                self.assertEqual(res['status'], 'passed', res)
                warns = prompt_guard.lint_prompt(
                    res['prompt'], refs=['char_a.png', 'char_b.png', 'env_room.png'],
                    is_video=True, model=model, duration=dur,
                    strict_camera=True, strict_richness=True, viral_discipline=True,
                )
                self.assertEqual(warns, [], (model, warns, res['prompt']))
                if model in ('happywan', 'omni'):
                    self.assertEqual(res['negative_prompt'], '')

        action_tl = [
            {'time': '00:00-00:04', 'scale': '低角超广角', 'camera': '贴背手持跟冲',
             'subject': '两人', 'action': '开场一秒内掀桌劈砍冲入双柱窄道', 'speed_device': '动态拖影', 'damage_state': '酒坛碎裂'},
            {'time': '00:04-00:10', 'scale': '过肩近景', 'camera': '过柱前景遮挡急甩',
             'subject': '两人', 'action': '撞进后堂柜台肘击夺刀震镜', 'speed_device': '甩镜模糊', 'damage_state': '柜台垮塌'},
        ]
        for model in ('seedance', 'kling'):
            with self.subTest(tpl='action_physics_choreography', model=model):
                res = prompt_craft.compile_shot_prompt({
                    'model': model, 'lang': 'zh', 'duration': 15,
                    'prompt_template': 'action_physics_choreography',
                    'refs': ['env_z1.png', 'env_z2.png', 'char_a.png'],
                    'subject': '两人雨夜茶肆搏杀', 'environment': '入口酒桌→双柱窄道→后堂柜台',
                    'shots_timeline': action_tl, 'lighting': 'chiaroscuro',
                })
                self.assertEqual(res['status'], 'passed', res)
                warns = prompt_guard.lint_prompt(
                    res['prompt'], refs=['env_z1.png', 'env_z2.png', 'char_a.png'],
                    is_video=True, model=model, duration=15,
                    strict_camera=True, strict_richness=True, viral_discipline=True,
                )
                self.assertEqual(warns, [], (model, warns, res['prompt']))

        micro_res = prompt_craft.compile_shot_prompt({
            'model': 'seedance', 'lang': 'zh', 'duration': 4,
            'prompt_template': 'micro_insert_bridge',
            'refs': ['prev_tail.png'],
            'subject': '手指轻压旧茶盏沿口', 'action': '指腹压停半秒茶水泛微纹',
            'lighting': 'motivated_practical',
        })
        micro_warns = prompt_guard.lint_prompt(
            micro_res['prompt'], refs=['prev_tail.png'],
            is_video=True, model='seedance', duration=4,
            strict_camera=True, strict_richness=True, viral_discipline=True,
        )
        self.assertEqual(micro_warns, [], (micro_warns, micro_res['prompt']))

        # 3. Default lint_prompt catches all 4 director architecture gaps + extended combat physics gap
        bare_long = (
            '镜头1 [00:00-00:06] 两人聊天，母亲拿起油瓶问{你还好吗}。\n'
            '镜头2 [00:06-00:12] 父亲回答{还行}。\n'
            '镜头3 [00:12-00:20] 众人沉默看着茶杯。'
        )
        gap_warns = prompt_guard.lint_prompt(
            bare_long, refs=['a.png', 'b.png', 'c.png'], is_video=True, model='seedance', duration=20,
        )
        gap_joined = '\n'.join(gap_warns)
        self.assertIn('Director spatial-coordinate warning', gap_joined)
        self.assertIn('Prop-ledger continuity warning', gap_joined)
        self.assertIn('Speaker-lock warning', gap_joined)
        self.assertIn('Reference-authority warning', gap_joined)

        bad_ext_fight = (
            '35mm低角贴身手持跟冲，全程1×真实极速搏杀；'
            '[00:00-00:04] 从门口撞进双柱窄道；[00:04-00:09] 过柱挥刀；[00:09-00:15] 柜台对砍震镜。'
        )
        ext_fight_warns = prompt_guard.lint_prompt(
            bad_ext_fight, refs=['env_1.png', 'env_2.png', 'c1.png'],
            is_video=True, model='seedance', duration=15,
        )
        self.assertTrue(any('Action physics-discipline warning' in w for w in ext_fight_warns), ext_fight_warns)

        # 4. Default triad audit catches premise_contrast, single-angle blocking lock, and missing short/micro-insert beats
        flat_long_shots = [
            {'id': 'L1', 'scene_id': 'room', 'duration': 10.0, 'scale': 'ms', 'camera_angle': 'front',
             'beat_change': '进门坐下', 'dialogue': '你好', 'cut_motivation': 'enter', 'prompt': '中景两人对话'},
            {'id': 'L2', 'scene_id': 'room', 'duration': 12.0, 'scale': 'ws', 'camera_angle': 'front',
             'beat_change': '倒茶聊天', 'tail_chain': True, 'cut_motivation': 'talk', 'prompt': '全景两人坐着'},
            {'id': 'L3', 'scene_id': 'room', 'duration': 10.0, 'scale': 'mcu', 'camera_angle': 'front',
             'beat_change': '点头告别', 'tail_chain': True, 'cut_motivation': 'leave', 'prompt': '近景点头'},
            {'id': 'L4', 'scene_id': 'hall', 'duration': 9.0, 'scale': 'ms', 'camera_angle': 'side',
             'beat_change': '出门走开', 'cut_motivation': 'exit', 'prompt': '中景走出走廊'},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / 'flat_long.json'
            pe_out = Path(tmp) / 'paper_edit_iter.json'
            sp.write_text(json.dumps({'genre': 'short_drama', 'shots': flat_long_shots}, ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-m', 'openedit_engine', 'prompt-craft', 'lint',
                 '--shots', str(sp), '--paper-edit-out', str(pe_out)],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            t_joined = '\n'.join(payload['triad_audit']['warnings'])
            self.assertIn('[Screenwriter] Premise-contrast warning', t_joined)
            self.assertIn('[Director] Single-angle blocking lock warning', t_joined)
            self.assertIn('[Editor] Missing short/micro-insert beats warning', t_joined)

            pe = json.loads(pe_out.read_text(encoding='utf-8'))
            self.assertIn('iteration_protocol', pe)
            self.assertTrue(pe['iteration_protocol']['draft_probe_first'])
            self.assertGreaterEqual(len(pe['iteration_protocol']['recommended_micro_inserts']), 1)
            self.assertEqual(pe['timeline_beats'][1]['production_tier'], 'draft_then_flagship_multishot')

        # 5. route action card exposes all 4 new director/low-budget fields
        card = prompt_craft.recommend_workflow('short_drama')['action_card']
        for key in ('prompt_blueprint', 'blocking_breakout', 'low_budget_iteration', 'premise_contrast_gate'):
            self.assertIn(key, card, card)
        self.assertIn('reference/director-prompt-architecture', card['must_read_guides'])
        self.assertIn('extract-voice', card['low_budget_iteration'])
        self.assertIn('extract-frame', card['low_budget_iteration'])

        # 6. Reference overload (>=7 refs), AI-cliche dialogue, and lint_generation_blockers duration forwarding
        overload_w = prompt_guard.lint_reference_overload(refs=[f'r{i}.png' for i in range(7)], is_video=True)
        self.assertTrue(any('Reference overload warning' in w for w in overload_w), overload_w)
        self.assertEqual(prompt_guard.lint_reference_overload(refs=[f'r{i}.png' for i in range(6)], is_video=True), [])

        slop_dlg_w = prompt_guard.lint_ai_cliche_dialogue('她看着窗外轻声说：“命运的齿轮开始转动了。”', is_video=True)
        self.assertTrue(any('AI-cliche dialogue warning' in w for w in slop_dlg_w), slop_dlg_w)
        self.assertEqual(prompt_guard.lint_ai_cliche_dialogue('她低下头说：“……今天。”', is_video=True), [])

        blk_fwd = prompt_guard.lint_generation_blockers(
            '中景两人对坐，[00:00-00:06]甲说话，[00:06-00:12]乙点头，[00:12-00:20]沉默。',
            refs=[f'r{i}.png' for i in range(7)], is_video=True, model='seedance', duration=20,
        )
        fwd_joined = '\n'.join(blk_fwd['warnings'])
        self.assertIn('Reference overload warning', fwd_joined)
        self.assertIn('Director spatial-coordinate warning', fwd_joined)

    def test_multishot_compile_and_lint_preserve_per_shot_director_briefs(self):
        shots = [
            {
                'id': 'S1_action',
                'model': 'seedance-2.6',
                'medium': '2d_anime',
                'duration': 5,
                'scale': 'mcu',
                'camera_move': 'tracking_follow',
                'refs': ['front.jpg', 'back.jpg', 'alley.jpg', 'brush.jpg'],
                'subject': '@Image1 阿岚雨巷疾奔急刹挥刷格挡墨弹反震滑退',
                'action': '高速冲刺后急刹挥刷迎击并滑退卸力',
                'environment': '@Image3 雨夜窄巷湿石板与左墙铁皮雨棚',
                'sfx': '急刹犁水与刷面撞击，无背景音乐，无对白，洁净无字无字幕画面',
            },
            {
                'id': 'S2_still_i2i',
                'model': 'nano3',
                'medium': 'live_action',
                'is_video': False,
                'refs': ['bottle.png'],
                'subject': '磨砂玻璃香水瓶静物特写',
                'action': '仅调整瓶身侧逆冷光，其余区域保持完全一致',
                'environment': '深黑湿石台面',
            },
        ]
        res = prompt_craft.compile_storyboard(shots, genre='theatrical_anime', quick=True)
        db = res['director_brief']
        self.assertEqual(db['mode'], 'multi_shot')
        self.assertEqual(db['shot_count'], 2)
        self.assertEqual(len(db['per_shot']), 2)
        by_id = {x['id']: x for x in db['per_shot']}
        self.assertEqual(by_id['S1_action']['model_identity']['model_family'], 'seedance')
        self.assertEqual(by_id['S2_still_i2i']['model_identity']['model_family'], 'nano3')
        self.assertFalse(by_id['S2_still_i2i']['model_identity']['is_video'])
        self.assertEqual(res['shots'][1]['director_brief']['model_identity']['model_family'], 'nano3')


if __name__ == '__main__':
    unittest.main()
