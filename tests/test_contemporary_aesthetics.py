"""Regression tests for contemporary aesthetics overhaul: fonts, themes, recipes, art direction, and audit lints."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SCRIPTS = SRC / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(SRC), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import audit_project  # noqa: E402
import captions  # noqa: E402
import effectcraft_backend  # noqa: E402
import filmcraft_backend  # noqa: E402
import hyperframes_backend  # noqa: E402
import motion_flow  # noqa: E402
import overlay_recipes  # noqa: E402
import prompt_craft  # noqa: E402
import prompt_guard  # noqa: E402
import runtime_paths  # noqa: E402
import shader_fx  # noqa: E402
import style_profiles  # noqa: E402


class ContemporaryAestheticsTests(unittest.TestCase):
    def test_font_router_prefers_modern_cjk_and_discovers_role_pack(self):
        cjk = runtime_paths.discover_cjk_font_file()
        self.assertIsNotNone(cjk)
        if Path(r'C:\Windows\Fonts\NotoSansSC-VF.ttf').is_file():
            self.assertNotEqual(cjk.name.lower(), 'simhei.ttf')
            self.assertIn('noto', cjk.name.lower())
        pack = runtime_paths.discover_font_pack()
        for role in ('sans', 'serif', 'display', 'brush', 'mono'):
            self.assertIn(role, pack)
            self.assertIsNotNone(pack[role])
            self.assertTrue(Path(pack[role]).is_file())

    def test_eight_synchronized_contemporary_themes(self):
        expected = {
            'editorial_scrapbook',
            'neon_cyber',
            'cinema_clean',
            'swiss_editorial',
            'brutalist_kinetic',
            'film_noir_warm',
            'mixed_media_zine',
            'luxury_minimal',
        }
        self.assertEqual(set(overlay_recipes.STYLE_THEMES), expected)
        self.assertEqual(set(hyperframes_backend.STYLE_THEMES), expected)
        # Ensure legacy Tailwind blue-black box defaults are retired from cinema_clean.
        self.assertNotEqual(overlay_recipes.STYLE_THEMES['cinema_clean']['bg_color'].upper(), '#0F172A')
        self.assertNotEqual(overlay_recipes.STYLE_THEMES['cinema_clean']['accent_color'].upper(), '#38BDF8')
        self.assertNotEqual(hyperframes_backend.STYLE_THEMES['cinema_clean']['bg_color'].upper(), '#0F172A')
        self.assertNotEqual(hyperframes_backend.STYLE_THEMES['cinema_clean']['accent_color'].upper(), '#38BDF8')
        for key in expected:
            self.assertIn('font_role', hyperframes_backend.STYLE_THEMES[key])

    def test_effectcraft_new_contemporary_recipes(self):
        self.assertEqual(len(overlay_recipes.RECIPES), 44)
        self.assertIn('editorial_title', overlay_recipes.RECIPES)
        self.assertIn('kinetic_slam_cut', overlay_recipes.RECIPES)
        self.assertIn('perspective_text_echo', overlay_recipes.RECIPES)
        self.assertIn('freeze_pose_trail', overlay_recipes.RECIPES)
        self.assertIn('twisted_ring_sculpture', overlay_recipes.RECIPES)
        self.assertIn('kinetic_slam_cut', overlay_recipes.HERO_MOTION_BLUR_RECIPES)
        self.assertNotIn('kinetic_slam_cut', overlay_recipes.RECIPE_PATH_PARAMS)
        self.assertNotIn('cutout_jitter_outline', overlay_recipes.HERO_MOTION_BLUR_RECIPES)
        self.assertNotIn('freeze_pose_trail', overlay_recipes.HERO_MOTION_BLUR_RECIPES)

        ed = overlay_recipes.expand_recipe({
            'name': 'ed_t',
            'duration': 2.0,
            'recipe': 'editorial_title',
            'params': {'title': '留白与节奏', 'kicker': 'ISSUE', 'subtitle': '无框当代排印', 'align': 'left'},
        })
        names = [layer['name'] for layer in ed['layers']]
        self.assertIn('editorial_hairline', names)
        self.assertIn('editorial_title_main', names)
        self.assertIn('editorial_kicker', names)
        self.assertIn('editorial_subtitle', names)
        # Zero rounded box backdrop & zero glow effect.
        self.assertFalse(any(layer.get('kind') == 'rounded' for layer in ed['layers']))
        self.assertFalse(any(
            eff.get('name') == 'Glow'
            for layer in ed['layers']
            for eff in (layer.get('effects') or [])
        ))

        sl = overlay_recipes.expand_recipe({
            'name': 'slam',
            'duration': 0.8,
            'recipe': 'kinetic_slam_cut',
            'params': {'text': '破界', 'subtext': 'NEXT', 'bg_opacity': 0.0},
        })
        self.assertTrue(sl.get('motion_blur'))
        snames = [layer['name'] for layer in sl['layers']]
        self.assertNotIn('slam_backdrop', snames)
        self.assertIn('slam_flash', snames)
        self.assertIn('slam_main_text', snames)
        self.assertIn('slam_subtext', snames)

    def test_hyperframes_four_new_recipes_and_hygiene(self):
        self.assertEqual(len(hyperframes_backend.RECIPES), 20)
        new_specs = [
            {
                'name': 'ed_bleed',
                'duration': 2.0,
                'backend': 'hyperframes',
                'recipe': 'editorial_title_bleed',
                'params': {
                    'title': '无框出血主标',
                    'kicker': '特刊封面',
                    'subtitle': '高反差衬线与克制细线',
                    'layout': 'asymmetric',
                    'blend_mode': 'normal',
                },
            },
            {
                'name': 'bk_type',
                'duration': 1.2,
                'backend': 'hyperframes',
                'recipe': 'kinetic_brutalist_type',
                'params': {
                    'lines': ['打破', {'text': '旧模板', 'highlight': True}, {'text': '重塑审美', 'invert': True}],
                    'tag': 'MOTION',
                    'stop_motion_fps': 12,
                },
            },
            {
                'name': 'mm_burst',
                'duration': 2.0,
                'backend': 'hyperframes',
                'recipe': 'mixed_media_cutout_burst',
                'params': {
                    'title': '撕纸拼贴',
                    'callout': '定格笔触',
                    'items': [{'label': '切片 A'}, {'label': '切片 B'}],
                },
            },
            {
                'name': 'mlt_ed',
                'duration': 2.0,
                'backend': 'hyperframes',
                'recipe': 'minimal_lower_third_editorial',
                'params': {'title': '视觉导演', 'subtitle': '极简下三分之一条', 'align': 'left'},
            },
        ]
        for sp in new_specs:
            val = hyperframes_backend.validate_overlay_spec(dict(sp), label=sp['name'])
            files = hyperframes_backend._build_recipe_files(
                val['recipe'], val['params'], width=1280, height=720, fps=30, duration=sp['duration']
            )
            card = files['compositions/card.html']
            self.assertIn(f'window.__timelines["{sp["recipe"]}"] = tl;', card)
            hyg = audit_project.analyze_overlay_typography_hygiene(
                {'overlays': [{'name': sp['name'], 'html': card}]}
            )
            self.assertTrue(hyg['pass_typography_qc'], (sp['name'], hyg))

        # Verify mixed_media_cutout_burst media path mapping (image + video).
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / 'a.png'
            vid = Path(tmp) / 'b.mp4'
            img.write_bytes(b'png')
            vid.write_bytes(b'mp4')
            mm = {
                'recipe': 'mixed_media_cutout_burst',
                'params': {'title': '媒材', 'items': [{'image': str(img)}, {'video': str(vid), 'source_in': 0.5}]},
            }
            urls, staged = hyperframes_backend._recipe_asset_map(mm['recipe'], mm['params'])
            self.assertEqual(set(urls), {'item_0', 'item_1'})
            self.assertEqual(len(staged), 2)
            self.assertEqual(len(list(hyperframes_backend.iter_recipe_media_paths(mm))), 2)

    def test_all_style_profiles_and_prompt_craft_wire_art_direction(self):
        required_keys = {
            'typography', 'palette_mood', 'pacing_signature',
            'visual_signature', 'catalog_queries', 'avoid_cliches',
        }
        self.assertEqual(len(style_profiles.STYLE_PROFILES), 13)
        for name, cfg in style_profiles.STYLE_PROFILES.items():
            self.assertIn(cfg['theme'], hyperframes_backend.STYLE_THEMES, name)
            ad = cfg.get('art_direction')
            self.assertIsInstance(ad, dict, name)
            self.assertTrue(required_keys.issubset(ad), (name, ad))
            self.assertTrue(ad['catalog_queries'], name)
            card = style_profiles.profile_action_card(name)
            self.assertEqual(card['theme'], cfg['theme'])
            self.assertEqual(card['art_direction']['typography'], ad['typography'])

        pc = prompt_craft.build_genre_action_card('hardware_3c')
        self.assertEqual(pc['recommended_theme'], 'luxury_minimal')
        self.assertTrue(pc['catalog_queries'])
        self.assertIsInstance(pc['art_direction'], dict)
        self.assertTrue(pc['preferred_recipes'])

    def test_audit_detects_tailwind_cliche_and_low_pacing_contrast(self):
        # Upgraded default title_card no longer emits Tailwind #0F172A + #38BDF8.
        hyg_default = audit_project.analyze_overlay_typography_hygiene({
            'overlays': [{'name': 'modern_tc', 'recipe': 'title_card', 'params': {'title': '当代'}}],
        })
        self.assertTrue(hyg_default['pass_typography_qc'], hyg_default)

        # Explicit Tailwind palette in recipe OR HTML still triggers tailwind_cliche_palette.
        hyg_recipe = audit_project.analyze_overlay_typography_hygiene({
            'overlays': [{'name': 'old_box', 'recipe': 'title_card', 'params': {'title': '旧模板', 'bg_color': '#0F172A', 'accent_color': '#38BDF8'}}],
        })
        self.assertFalse(hyg_recipe['pass_typography_qc'])
        self.assertEqual(hyg_recipe['web_ui_chrome_issues'][0]['kind'], 'tailwind_cliche_palette')

        hyg_kpi = audit_project.analyze_overlay_typography_hygiene({
            'overlays': [{'name': 'old_kpi', 'recipe': 'kpi_bar_chart', 'params': {'title': '旧表', 'bg_color': '#0B1222', 'accent_color': '#38BDF8'}}],
        })
        self.assertFalse(hyg_kpi['pass_typography_qc'])

        hyg_html = audit_project.analyze_overlay_typography_hygiene({
            'overlays': [{'name': 'old_html', 'html': '<div style="background:#0B1222;color:#38BDF8">旧盒</div>'}],
        })
        self.assertIn('tailwind_cliche_palette', {i['kind'] for i in hyg_html['web_ui_chrome_issues']})

        # Modern editorial title should pass cleanly.
        hyg_ok = audit_project.analyze_overlay_typography_hygiene({
            'overlays': [{'name': 'ed', 'recipe': 'editorial_title', 'params': {'title': '当代'}}],
        })
        self.assertTrue(hyg_ok['pass_typography_qc'])

        # 6 clips with modest variance (0.08 <= cv < 0.15) trigger advisory.
        flat_clips = [{'duration': d} for d in (2.0, 2.2, 2.4, 2.0, 2.3, 2.5)]
        p_flat = audit_project._analyze_pacing_qc(flat_clips)
        self.assertTrue(p_flat['pacing_contrast_advisory'])
        self.assertIn('flat_pacing_low_contrast_consider_burst_and_hold', p_flat['notes'])

        # High-contrast burst + hold should NOT trigger advisory.
        dyn_clips = [{'duration': d} for d in (0.4, 0.5, 0.6, 3.8, 0.45, 4.2)]
        p_dyn = audit_project._analyze_pacing_qc(dyn_clips)
        self.assertFalse(p_dyn['pacing_contrast_advisory'])

    def test_effectcraft_font_roles_and_legacy_recipe_defaults(self):
        for role in ('sans', 'serif', 'display', 'brush', 'mono'):
            self.assertIn(role, effectcraft_backend.FONT_ROLE_CANDIDATES)
            self.assertTrue(effectcraft_backend.FONT_ROLE_CANDIDATES[role])

        class _FakeClient:
            def call_tool(self, name, payload):
                q = payload.get('query', '')
                if q in ('Noto Serif SC', 'Bahnschrift', 'Consolas'):
                    return {'families': [{'family': q}]}
                return {'families': []}

        cache = {}
        self.assertEqual(effectcraft_backend._pick_font_for_role(_FakeClient(), 'serif', cache=cache), 'Noto Serif SC')
        self.assertEqual(effectcraft_backend._pick_font_for_role(_FakeClient(), 'display', cache=cache), 'Bahnschrift')
        self.assertEqual(effectcraft_backend._pick_font_for_role(_FakeClient(), 'mono', cache=cache), 'Consolas')

        legacy_banned = {'#0F172A', '#0B1220', '#1E293B', '#38BDF8', '#FACC15', '#FFD23F'}
        for recipe, params in (
            ('title_card', {'title': '标题'}),
            ('lower_third', {'title': '嘉宾'}),
            ('chapter_opener', {'title': '章节'}),
            ('progress_banner', {'label': '进度'}),
            ('pip_card', {'title': '小窗'}),
            ('wipe_transition', {}),
        ):
            p = overlay_recipes.validate_recipe_spec({'recipe': recipe, 'duration': 2.0, 'params': {**params, 'theme': 'luxury_minimal'}})
            for k, v in p.items():
                if isinstance(v, str) and v.startswith('#'):
                    self.assertNotIn(v.upper(), legacy_banned, (recipe, k, v))
            if recipe in ('title_card', 'chapter_opener'):
                self.assertFalse(p['glow'], recipe)

        tc = overlay_recipes.expand_recipe({'recipe': 'title_card', 'duration': 2.0, 'params': {'title': '标题', 'theme': 'swiss_editorial'}})
        title_layer = next(x for x in tc['layers'] if x['name'] == 'title_main')
        self.assertEqual(title_layer['font_role'], 'serif')

    def test_hyperframes_legacy_recipes_theme_and_role_fonts(self):
        legacy_banned = {'#38BDF8', '#0B1222', '#0B1120', '#0F172A', '#FACC15'}
        samples = [
            ('kpi_bar_chart', {'title': '增长', 'kpi_target': 42, 'bars': [{'label': 'A', 'value': 10}, {'label': 'B', 'value': 25}]}),
            ('kpi_counter_banner', {'metrics': [{'label': 'DAU', 'target': 99}]}),
            ('comparison_table', {'title': '对比', 'rows': [{'label': '速度', 'left': '慢', 'right': '快'}, {'label': '质感', 'left': '旧', 'right': '新'}]}),
            ('milestone_progress', {'title': '进度', 'steps': [{'label': '一', 'value': '50%', 'percent': 50}, {'label': '二', 'value': '100%', 'percent': 100}]}),
            ('editorial_collage_card', {'title': '剪报'}),
            ('spatial_lyrics_3d', {'lines': [{'text': '第一句'}, {'text': '第二句'}]}),
        ]
        for recipe, params in samples:
            val = hyperframes_backend.validate_overlay_spec(
                {'name': recipe, 'backend': 'hyperframes', 'recipe': recipe, 'params': {**params, 'theme': 'luxury_minimal'}},
                label=recipe,
            )
            for k, v in val['params'].items():
                if isinstance(v, str) and v.startswith('#'):
                    self.assertNotIn(v.upper(), legacy_banned, (recipe, k, v))
            files = hyperframes_backend._build_recipe_files(
                recipe, val['params'], width=1280, height=720, fps=30, duration=2.0,
                role_font_urls={'serif': 'fonts/role_serif.ttf', 'display': 'fonts/role_display.ttf', 'mono': 'fonts/role_mono.ttf'},
            )
            self.assertIn('OpenEditSerif', files['index.html'], recipe)
            self.assertIn('OpenEditDisplay', files['index.html'], recipe)
            self.assertIn('vendor/fonts/role_', files['compositions/card.html'], recipe)
            self.assertIn('OpenEditDisplay', files['compositions/card.html'], recipe)

    def test_caption_styles_grading_shaders_luts_and_anti_metronome_scaffold(self):
        self.assertEqual(len(captions.CAPTION_STYLES), 6)
        cues = [{'text': '你好世界', 'start': 0.0, 'duration': 1.5}]
        applied = captions.apply_caption_style(cues, 'luxury_serif')
        self.assertEqual(cues[0]['font'], 'Noto Serif SC')
        self.assertFalse(cues[0]['border'])
        self.assertEqual(applied['accent_color'], '#C8B08A')

        for gp in ('editorial_portra_warm', 'luxury_obsidian_clean', 'brutalist_concrete_punch', 'silver_gelatin_mono'):
            self.assertIn(gp, filmcraft_backend.GRADING_PRESETS)
        for cp in ('editorial_portra_film', 'luxury_obsidian_sheen', 'brutalist_chrome_punch'):
            self.assertIn(cp, shader_fx.CHAIN_PRESETS)
            for step in shader_fx.CHAIN_PRESETS[cp]:
                self.assertIn(step['preset'], shader_fx.ISF_PRESETS)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for lut_name in ('portra_400_editorial', 'obsidian_luxury_clean'):
                self.assertIn(lut_name, motion_flow.LUT_PRESETS)
                lut_file = root / f'{lut_name}.cube'
                motion_flow.generate_cube_lut(lut_name, lut_file, size=17)
                qc = motion_flow.audit_cube_lut(lut_file)
                self.assertTrue(qc['pass_qc'], (lut_name, qc))

            # Anti-metronome scaffold check on 4 generated images.
            from PIL import Image
            imgs = []
            for idx in range(4):
                ip = root / f'img_{idx}.png'
                Image.new('RGB', (320, 180), (40 + idx * 40, 80, 120)).save(ip)
                imgs.append(str(ip))
            out_plan = root / 'starter.json'
            rep = style_profiles.scaffold_plan('product_promo', imgs, out_plan, clip_duration=2.0)
            self.assertTrue(rep['rhythm_contrast'])
            self.assertEqual(rep['theme'], 'luxury_minimal')
            self.assertEqual(rep['caption_style'], 'luxury_serif')
            self.assertEqual(rep['grading_preset'], 'luxury_obsidian_clean')
            import json as _json
            plan_data = _json.loads(out_plan.read_text(encoding='utf-8'))
            durs = [c['duration'] for c in plan_data['clips']]
            self.assertGreater(len(set(durs)), 1, durs)
            self.assertTrue(all(c.get('grading', {}).get('preset') == 'luxury_obsidian_clean' for c in plan_data['clips']))

            out_uni = root / 'uniform.json'
            rep_u = style_profiles.scaffold_plan('product_promo', imgs, out_uni, clip_duration=2.0, rhythm_contrast=False)
            self.assertFalse(rep_u['rhythm_contrast'])
            uni_durs = [c['duration'] for c in _json.loads(out_uni.read_text(encoding='utf-8'))['clips']]
            self.assertEqual(len(set(uni_durs)), 1, uni_durs)

    def test_prompt_guard_ai_visual_cliches_default_on(self):
        slop = prompt_guard.lint_prompt('portrait, 8k ultra detailed, trending on artstation, unreal engine 5')
        self.assertTrue(any('AI visual cliché warning' in w for w in slop), slop)

        neon = prompt_guard.lint_prompt('cyberpunk alley with blue and purple neon glow')
        self.assertTrue(any('AI neon cliché warning' in w for w in neon), neon)

        motivated = prompt_guard.lint_prompt('cyberpunk alley with neon blue reflections and practical light 3200K tungsten signage, 35mm Kodak Vision3')
        self.assertFalse(any('AI neon cliché warning' in w for w in motivated), motivated)
        self.assertFalse(any('AI visual cliché warning' in w for w in motivated), motivated)

    def test_creative_mindset_guide_and_action_card_protocol(self):
        from openedit_engine import api
        guide = api.read_guide('reference/aesthetic-thinking')
        self.assertLess(len(guide.encode('utf-8')), 10000)
        self.assertIn('裸片成立测试', guide)
        self.assertIn('四刀反保守自砍', guide)
        hits = {r['guide'] for r in api.search_knowledge('裸片成立测试 四刀反保守自砍 母题', 5)['results']}
        self.assertIn('reference/aesthetic-thinking', hits)

        self.assertLessEqual(len(api.read_guide('planning').encode('utf-8')), 18000)
        self.assertLessEqual(len(api.read_guide('editing').encode('utf-8')), 14000)

        scard = style_profiles.profile_action_card('product_promo')
        self.assertIn('creative_mindset', scard)
        self.assertEqual(len(scard['creative_mindset']['pre_cut_questions']), 4)
        self.assertEqual(len(scard['creative_mindset']['four_cuts_before_export']), 4)

        pcard = prompt_craft.build_genre_action_card('hardware_3c')
        self.assertIn('creative_mindset', pcard)
        self.assertEqual(len(pcard['creative_mindset']['pre_cut_questions']), 4)
        self.assertIn('配方是死的', pcard['rules'][0])


if __name__ == '__main__':
    unittest.main()
