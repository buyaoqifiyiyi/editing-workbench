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
            'veo', 'omni', 'seedance', 'sora', 'kling', 'wan', 'runway', 'hailuo', 'happywan',
            'vidu', 'luma', 'pixverse', 'omnihuman',
        })
        self.assertEqual(set(cat['models']['image']), {
            'flux', 'midjourney', 'gpt_image', 'seedream', 'nano3', 'qwen_image',
        })
        self.assertEqual(set(cat['workflows']), {
            'motion_first', 'hybrid_precision', 'continuity_first', 'performance_driven',
        })
        self.assertEqual(len(cat['genres']), 10)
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


if __name__ == '__main__':
    unittest.main()
