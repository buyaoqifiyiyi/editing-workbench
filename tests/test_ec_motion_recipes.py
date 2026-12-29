"""Comprehensive tests for AE-derived EffectCraft motion recipes (8 priority + 4 commercial approximations),
genuine alpha/frame guards, backend precompose/layer-ref seam, cache key sensitivity, and knowledge routing."""
import copy
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SCRIPTS = SRC / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(SRC), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from openedit_engine import api  # noqa: E402
from openedit_engine.ec_motion_bindings import EC_MOTION_RECIPE_BINDINGS  # noqa: E402
import effectcraft_backend  # noqa: E402
import knowledge_router  # noqa: E402
import overlay_recipes  # noqa: E402
import runtime_core as core  # noqa: E402


BATCH1_RECIPES = (
    'perspective_text_echo',
    'ink_impact_flash',
    'ribbed_glass_refraction',
    'cartoon_bar_wipe',
    'cutout_jitter_outline',
    'freeze_pose_trail',
    'anime_flame',
    'rgb_card_flip',
)

BATCH2_COMMERCIAL_RECIPES = (
    'suspended_type_strings',
    'pixel_type_converge',
    'radial_speed_tunnel',
    'twisted_ring_sculpture',
)

ALL_NEW_RECIPES = BATCH1_RECIPES + BATCH2_COMMERCIAL_RECIPES


def _make_png(path: Path, size=(128, 72), *, mode='RGBA', fill=(20, 120, 220, 255), draw_transparent_bg=False):
    if mode == 'RGB':
        im = Image.new('RGB', size, fill[:3])
    elif draw_transparent_bg:
        im = Image.new('RGBA', size, (0, 0, 0, 0))
        w, h = size
        for y in range(h // 4, 3 * h // 4):
            for x in range(w // 4, 3 * w // 4):
                im.putpixel((x, y), fill)
    else:
        im = Image.new('RGBA', size, fill)
    im.save(path)
    return path


def _make_mov(
    path: Path, *, alpha=True, opaque_alpha=False, blank_alpha=False,
    opaque_first_n=0, split_opaque_blank=False, fps=24, frames=12, size=(128, 72),
):
    tmp_seq = path.parent / f'_seq_{path.stem}'
    tmp_seq.mkdir(parents=True, exist_ok=True)
    w, h = size
    for i in range(frames):
        if not alpha:
            im = Image.new('RGB', size, (20 + i * 5, 40, 80))
        elif split_opaque_blank:
            im = Image.new('RGBA', size, (40, 120, 200, 255) if (i % 2 == 0) else (0, 0, 0, 0))
        elif blank_alpha:
            im = Image.new('RGBA', size, (0, 0, 0, 0))
        elif opaque_alpha or i < opaque_first_n:
            im = Image.new('RGBA', size, (40, 120, 200, 255))
        else:
            im = Image.new('RGBA', size, (0, 0, 0, 0))
            cx = int(w * (0.2 + 0.6 * i / max(1, frames - 1)))
            for y in range(h // 3, 2 * h // 3):
                for x in range(max(0, cx - 10), min(w, cx + 10)):
                    im.putpixel((x, y), (240, 160, 40, 255))
        im.save(tmp_seq / f'f_{i:04d}.png')
    pix_fmt = 'yuva444p10le' if alpha else 'yuv420p'
    codec_args = ['-c:v', 'prores_ks', '-profile:v', '4444'] if alpha else ['-c:v', 'libx264', '-preset', 'ultrafast']
    subprocess.run([
        core.tool('ffmpeg'), '-y', '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-framerate', str(fps), '-i', str(tmp_seq / 'f_%04d.png'),
        *codec_args, '-pix_fmt', pix_fmt, '-an', str(path),
    ], check=True)
    for f in tmp_seq.glob('*.png'):
        f.unlink()
    tmp_seq.rmdir()
    return path


class EcMotionRecipeRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix='openedit-ec-motion-test-')
        cls.td = Path(cls._tmp.name)
        cls.rgb_plate = _make_png(cls.td / 'plate_rgb.png', (320, 180), mode='RGB')
        cls.rgba_cutout = _make_png(cls.td / 'cutout_rgba.png', (320, 180), mode='RGBA', draw_transparent_bg=True)
        cls.fake_opaque_rgba = _make_png(cls.td / 'fake_opaque.png', (128, 72), mode='RGBA', fill=(80, 90, 100, 255))
        cls.blank_rgba = _make_png(cls.td / 'blank.png', (128, 72), mode='RGBA', fill=(0, 0, 0, 0))
        cls.alpha_mov = _make_mov(cls.td / 'orb_alpha.mov', alpha=True, fps=24, frames=24)
        cls.short_alpha_mov = _make_mov(cls.td / 'short_alpha.mov', alpha=True, fps=24, frames=3)
        cls.opaque_mov = _make_mov(cls.td / 'opaque.mp4', alpha=False, fps=24, frames=12)
        cls.fake_opaque_mov = _make_mov(cls.td / 'fake_opaque_alpha.mov', alpha=True, opaque_alpha=True, fps=24, frames=8)
        cls.blank_mov = _make_mov(cls.td / 'blank_alpha.mov', alpha=True, blank_alpha=True, fps=24, frames=8)
        cls.head_opaque_tail_alpha_mov = _make_mov(
            cls.td / 'head_opaque_tail_alpha.mov', alpha=True, opaque_first_n=12, fps=24, frames=24,
        )
        cls.split_opaque_blank_mov = _make_mov(
            cls.td / 'split_opaque_blank.mov', alpha=True, split_opaque_blank=True, fps=24, frames=8,
        )

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_all_twelve_recipes_registered_and_motion_blur_list_preserved(self):
        recipes = overlay_recipes.list_recipes()
        self.assertEqual(len(recipes), 44)
        for name in ALL_NEW_RECIPES:
            with self.subTest(recipe=name):
                self.assertIn(name, recipes)
                self.assertTrue(recipes[name]['description'])
                self.assertIsInstance(recipes[name]['params'], dict)
                self.assertNotIn(name, overlay_recipes.HERO_MOTION_BLUR_RECIPES)

    def test_expand_all_twelve_and_verify_scaling_and_portrait_sizing(self):
        # Portrait 360x640 with long text must not force oversized floor font size
        exp_echo = overlay_recipes.expand_recipe({
            'name': 't_echo', 'duration': 2.0, 'recipe': 'perspective_text_echo',
            'params': {'text': '超长竖屏测试标题文字十个字'},
        }, width=360, height=640, fps=24.0)
        txt_layer = next(l for l in exp_echo['layers'] if l['name'] == 'echo_3d_text')
        self.assertLessEqual(txt_layer['size'], 36.0)
        self.assertEqual(txt_layer['font_role'], 'sans')  # CJK avoids Latin-only display font
        self.assertFalse(exp_echo.get('motion_blur'))

        # Media scaling adapts when source 320x180 != target 1920x1080
        exp_ink = overlay_recipes.expand_recipe({
            'name': 't_ink', 'duration': 1.5, 'recipe': 'ink_impact_flash',
            'params': {'clip': str(self.rgb_plate), 'invert_peak': True},
        }, width=1920, height=1080, fps=30.0)
        base_bw = next(l for l in exp_ink['layers'] if l['name'] == 'ink_base_bw')
        self.assertEqual(base_bw.get('scale'), [600.0, 600.0])

        # Freeze pose trail keeps identical contain scale on poses and live hero & distinct frame timestamps
        exp_frz = overlay_recipes.expand_recipe({
            'name': 't_frz', 'duration': 1.0, 'recipe': 'freeze_pose_trail',
            'params': {'foreground': str(self.alpha_mov), 'snapshots': 5},
        }, width=640, height=360, fps=24.0)
        poses = [l for l in exp_frz['layers'] if l['name'].startswith('freeze_pose_')]
        hero = next(l for l in exp_frz['layers'] if l['name'] == 'freeze_live_hero')
        self.assertEqual(len(poses), 5)
        self.assertEqual(len({l['freeze_at'] for l in poses}), 5)
        for pl in poses:
            self.assertEqual(pl.get('scale'), hero.get('scale'))

    def test_strict_validation_rejects_bad_hex_nan_bool_unknown_and_fake_alpha(self):
        # 8-digit hex rejected (no silent truncation)
        with self.assertRaisesRegex(ValueError, 'strict 6-digit #RRGGBB'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'perspective_text_echo', 'duration': 2.0,
                'params': {'text': '测试', 'stroke_color': '#3B82F680'},
            })
        # Bool masquerading as number/int & NaN/Inf & unknown key rejected
        for bad_params in (
            {'text': '测试', 'echoes': True},
            {'text': '测试', 'decay': float('nan')},
            {'text': '测试', 'decay': float('inf')},
            {'text': '测试', 'unknown_knob': 1},
            {'text': '测试\0坏'},
        ):
            with self.subTest(bad=bad_params):
                with self.assertRaises(ValueError):
                    overlay_recipes.validate_recipe_spec({
                        'recipe': 'perspective_text_echo', 'duration': 2.0, 'params': bad_params,
                    })
        # cutout_jitter_outline rejects RGB, fake-opaque RGBA, and blank RGBA
        for bad_fg, rx in (
            (self.rgb_plate, 'Alpha'),
            (self.fake_opaque_rgba, 'opaque'),
            (self.blank_rgba, 'blank'),
        ):
            with self.subTest(fg=bad_fg.name):
                with self.assertRaisesRegex(ValueError, rx):
                    overlay_recipes.validate_recipe_spec({
                        'recipe': 'cutout_jitter_outline', 'duration': 1.5,
                        'params': {'foreground': str(bad_fg)},
                    })
        # freeze_pose_trail rejects static image, opaque video, fake-opaque RGBA video, blank video, insufficient frames
        for bad_fg, extra, rx in (
            (self.rgba_cutout, {}, 'moving video'),
            (self.opaque_mov, {}, 'Alpha'),
            (self.fake_opaque_mov, {}, 'opaque'),
            (self.blank_mov, {}, 'blank'),
            (self.short_alpha_mov, {'snapshots': 6}, 'distinct frames'),
        ):
            with self.subTest(freeze_fg=bad_fg.name):
                with self.assertRaisesRegex(ValueError, rx):
                    overlay_recipes.validate_recipe_spec({
                        'recipe': 'freeze_pose_trail', 'duration': 1.0, 'fps': 24.0,
                        'params': {'foreground': str(bad_fg), **extra},
                    })
        # rgb_card_flip rejects duration too short for stagger_frames at low fps
        with self.assertRaisesRegex(ValueError, 'requires duration >='):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'rgb_card_flip', 'duration': 0.25, 'fps': 12.0,
                'params': {'text': 'A', 'stagger_frames': 4},
            })

    def test_effectcraft_layer_refs_enforces_same_precompose_group_and_valid_refs(self):
        # Cross-group parent (child inside precomp, parent in root) must fail
        layers_cross_parent = [
            {'type': 'solid', 'name': 's1', 'color': '#000000', 'parent': {'layer': 'root_null'}},
            {'type': 'precompose', 'name': 'p1', 'sources': ['s1']},
            {'type': 'null', 'name': 'root_null'},
        ]
        parents = core.effectcraft_parents(layers_cross_parent)
        with self.assertRaisesRegex(ValueError, 'different precompose groups'):
            core.effectcraft_layer_refs(layers_cross_parent, parents=parents)

        # Cross-group track_matte must fail
        layers_cross_matte = [
            {'type': 'solid', 'name': 'target', 'color': '#FFFFFF', 'track_matte': {'layer': 'm_root', 'kind': 'luma'}},
            {'type': 'precompose', 'name': 'p1', 'sources': ['target']},
            {'type': 'solid', 'name': 'm_root', 'color': '#FFFFFF'},
        ]
        mattes = core.effectcraft_track_mattes(layers_cross_matte)
        with self.assertRaisesRegex(ValueError, 'different precompose groups'):
            core.effectcraft_layer_refs(layers_cross_matte, mattes=mattes)

        # Same-group track_matte inside precomp passes cleanly
        layers_same_group = [
            {'type': 'solid', 'name': 'target', 'color': '#FFFFFF', 'track_matte': {'layer': 'm_in', 'kind': 'luma'}},
            {'type': 'solid', 'name': 'm_in', 'color': '#FFFFFF'},
            {'type': 'precompose', 'name': 'p1', 'sources': ['target', 'm_in']},
        ]
        mattes_ok = core.effectcraft_track_mattes(layers_same_group)
        refs = core.effectcraft_layer_refs(layers_same_group, mattes=mattes_ok)
        self.assertIn('p1', refs['precomp_names'])

        # Self/forward/unknown layer_inputs & invalid in>=out rejected
        for bad_layers in (
            [{'type': 'solid', 'name': 'a', 'effects': [{'name': 'ec.distort.displacementmap', 'layer_inputs': {'displacementMapLayer': 'a'}}]}],
            [{'type': 'solid', 'name': 'a', 'effects': [{'name': 'ec.distort.displacementmap', 'layer_inputs': {'displacementMapLayer': 'later'}}]}, {'type': 'solid', 'name': 'later'}],
            [{'type': 'comp_instance', 'name': 'ci', 'source_comp': 'missing_comp'}],
            [{'type': 'solid', 'name': 'bad_t', 'in': 1.0, 'out': 0.5}],
        ):
            with self.assertRaises(ValueError):
                core.effectcraft_layer_refs(bad_layers)

        # Legacy unreferenced duplicate layer names must remain unaffected
        legacy_dups = [{'type': 'solid', 'name': 'bg'}, {'type': 'solid', 'name': 'bg'}]
        self.assertEqual(core.effectcraft_layer_refs(legacy_dups)['precomp_names'], set())

    def test_standalone_build_overlay_rejects_mix_and_resolves_relative_without_mutating_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch('effectcraft_backend.find_cli', return_value='fake-ec-cli'):
                with self.assertRaisesRegex(ValueError, 'cannot mix recipe'):
                    effectcraft_backend.build_overlay(
                        {'name': 'bad_mix', 'duration': 1.5, 'recipe': 'cartoon_bar_wipe', 'layers': []},
                        Path(tmp) / 'out1',
                        render_video=False,
                    )
                with self.assertRaisesRegex(ValueError, 'cannot mix recipe'):
                    effectcraft_backend.build_overlay(
                        {'name': 'bad_mix2', 'duration': 1.5, 'recipe': 'cartoon_bar_wipe', 'script': '1+1'},
                        Path(tmp) / 'out2',
                        render_video=False,
                    )
                with self.assertRaisesRegex(ValueError, 'cannot mix recipe'):
                    effectcraft_backend.build_overlay(
                        {'name': 'bad_mix_none', 'duration': 1.5, 'recipe': 'cartoon_bar_wipe', 'layers': None},
                        Path(tmp) / 'out2b',
                        render_video=False,
                    )
                # Forged _expanded_from_recipe flag with tampered layers must be rejected before creating out_dir
                exp_wipe = overlay_recipes.expand_recipe(
                    {'name': 'wipe_ok', 'duration': 1.2, 'recipe': 'cartoon_bar_wipe', 'params': {'rows': 7}},
                    width=640, height=360, fps=24.0,
                )
                self.assertNotIn('_expanded_from_recipe', exp_wipe)
                tampered = copy.deepcopy(exp_wipe)
                tampered['_expanded_from_recipe'] = True
                tampered['layers'][0]['color'] = '#123456'
                with patch('runtime_core.new_directory', side_effect=AssertionError('must reject before creating out_dir')):
                    with self.assertRaisesRegex(ValueError, 'cannot mix recipe'):
                        effectcraft_backend.build_overlay(
                            tampered, Path(tmp) / 'out_tampered', width=640, height=360, fps=24.0, render_video=False,
                        )
                # Relative path resolves against base_dir without mutating caller's spec dict
                raw_spec = {
                    'name': 'rel_check', 'duration': 1.5, 'recipe': 'ink_impact_flash',
                    'params': {'clip': 'plate_rgb.png'},
                }
                orig_clip = raw_spec['params']['clip']
                seen = {}

                def _capture_expand(s, **kw):
                    seen['clip'] = s['params']['clip']
                    raise RuntimeError('stop-after-resolve')

                with patch('overlay_recipes.expand_recipe', side_effect=_capture_expand):
                    with self.assertRaisesRegex(RuntimeError, 'stop-after-resolve'):
                        effectcraft_backend.build_overlay(
                            raw_spec, Path(tmp) / 'out3', render_video=False, base_dir=self.td,
                        )
                self.assertEqual(raw_spec['params']['clip'], orig_clip)
                self.assertEqual(Path(seen['clip']).resolve(), self.rgb_plate.resolve())

    def test_overlay_cache_key_sensitive_to_advanced_layer_fields(self):
        fake_cli = self.td / 'fake_ec.exe'
        fake_cli.write_bytes(b'ec')
        base = {
            'name': 'c1', 'duration': 1.0,
            'layers': [
                {'type': 'solid', 'name': 's1', 'color': '#000000'},
                {'type': 'precompose', 'name': 'p1', 'sources': ['s1'], 'visible': False},
            ],
        }
        changed = json.loads(json.dumps(base))
        changed['layers'][1]['visible'] = True
        k1 = effectcraft_backend._overlay_cache_key(
            str(fake_cli), base, width=640, height=360, fps=24, duration=1.0,
            render_video=False, preview_time=0.5, gpu=False,
        )
        k2 = effectcraft_backend._overlay_cache_key(
            str(fake_cli), changed, width=640, height=360, fps=24, duration=1.0,
            render_video=False, preview_time=0.5, gpu=False,
        )
        self.assertIsNotNone(k1)
        self.assertNotEqual(k1, k2)

    def test_search_knowledge_returns_executable_recipes_for_new_topics(self):
        cases = (
            ('3D 文字拖尾', 'perspective_text_echo'),
            ('黑白闪冲击帧 横向拉丝笔触', 'ink_impact_flash'),
            ('定格残影拖尾', 'freeze_pose_trail'),
            ('长虹玻璃切片', 'ribbed_glass_refraction'),
            ('卡通转场 卡通横条转场', 'cartoon_bar_wipe'),
            ('卡通立绘白边抽帧', 'cutout_jitter_outline'),
            ('赛璐璐动漫火焰', 'anime_flame'),
            ('文字卡片翻转 RGB 描边拖尾', 'rgb_card_flip'),
            ('木偶吊线 文字牵线', 'suspended_type_strings'),
            ('像素方块文字汇聚', 'pixel_type_converge'),
            ('流光速度线 冲击波隧道', 'radial_speed_tunnel'),
            ('概念线条 3D 流体雕塑', 'twisted_ring_sculpture'),
        )
        for query, expected_recipe in cases:
            with self.subTest(query=query):
                res = api.search_knowledge(query, limit=5)
                found_names = [r['recipe'] for r in res.get('executable_recipes', [])]
                self.assertIn(expected_recipe, found_names, (query, found_names))

    def test_route_knowledge_surfaces_recipes_and_respects_negations(self):
        routed = knowledge_router.route_knowledge(
            brief='给这段打斗加一个黑白闪冲击帧，再接定格残影拖尾',
            stage='edit',
        )
        recs = routed.get('executable_recipes') or []
        self.assertIn('ink_impact_flash', recs)
        self.assertIn('freeze_pose_trail', recs)

        negated = knowledge_router.route_knowledge(
            brief='不要黑白闪，只要定格残影拖尾',
            stage='edit',
        )
        nrecs = negated.get('executable_recipes') or []
        self.assertIn('freeze_pose_trail', nrecs)
        self.assertNotIn('ink_impact_flash', nrecs)

    def test_all_twelve_binding_templates_expand_validate_and_match_defaults(self):
        self.assertEqual(len(EC_MOTION_RECIPE_BINDINGS), 12)
        recipes = overlay_recipes.list_recipes()
        self.assertEqual(len(recipes), 44)
        by_recipe = {b['recipe']: b for b in EC_MOTION_RECIPE_BINDINGS}
        self.assertEqual(set(by_recipe), set(ALL_NEW_RECIPES))
        self.assertEqual(sum(1 for b in EC_MOTION_RECIPE_BINDINGS if b['source_fidelity'] == 'native_equivalent'), 7)
        self.assertEqual(sum(1 for b in EC_MOTION_RECIPE_BINDINGS if b['source_fidelity'] == 'approximation'), 5)
        self.assertEqual(by_recipe['perspective_text_echo']['overlay_template']['params']['echoes'], 6)
        self.assertEqual(by_recipe['ribbed_glass_refraction']['overlay_template']['params']['flutes'], 16)
        self.assertEqual(by_recipe['ribbed_glass_refraction']['overlay_template']['params']['softness'], 24.0)
        self.assertEqual(by_recipe['cutout_jitter_outline']['overlay_template']['params']['outline_px'], 28.0)
        self.assertEqual(by_recipe['rgb_card_flip']['overlay_template']['params']['rows'], 6)
        self.assertEqual(by_recipe['rgb_card_flip']['overlay_template']['params']['columns'], 10)
        self.assertTrue(by_recipe['ink_impact_flash']['overlay_template']['params']['invert_peak'])

        for binding in EC_MOTION_RECIPE_BINDINGS:
            rname = binding['recipe']
            tmpl = copy.deepcopy(binding['overlay_template'])
            params = tmpl.setdefault('params', {})
            if 'clip' in params:
                params['clip'] = str(self.rgb_plate)
            if 'foreground' in params:
                params['foreground'] = str(self.alpha_mov if rname == 'freeze_pose_trail' else self.rgba_cutout)
            if rname == 'freeze_pose_trail':
                tmpl['duration'] = 1.0
                tmpl['fps'] = 24.0
            with self.subTest(binding_recipe=rname):
                exp = overlay_recipes.expand_recipe(tmpl, width=1280, height=720, fps=tmpl.get('fps', 24.0))
                exp_again = overlay_recipes.expand_recipe(copy.deepcopy(tmpl), width=1280, height=720, fps=tmpl.get('fps', 24.0))
                self.assertNotIn('_expanded_from_recipe', exp)
                self.assertEqual(exp['layers'], exp_again['layers'])
                self.assertTrue(exp['layers'])
                parents = core.effectcraft_parents(exp['layers'])
                focus_targets = core.effectcraft_focus_targets(exp['layers'])
                mattes = core.effectcraft_track_mattes(exp['layers'])
                core.effectcraft_layer_refs(
                    exp['layers'], parents=parents, focus_targets=focus_targets, mattes=mattes,
                )

    def test_layer_inputs_cross_precompose_group_rejected(self):
        # Consumer moved into precompose while referenced source stays in root -> reject
        layers_consumer_moved = [
            {'type': 'solid', 'name': 'src_map', 'color': '#808080'},
            {'type': 'solid', 'name': 'consumer', 'color': '#FFFFFF', 'effects': [
                {'name': 'ec.distort.displacementmap', 'layer_inputs': {'displacementMapLayer': 'src_map'}},
            ]},
            {'type': 'precompose', 'name': 'p_consumer', 'sources': ['consumer']},
        ]
        with self.assertRaisesRegex(ValueError, 'different precompose groups'):
            core.effectcraft_layer_refs(layers_consumer_moved)

        # Referenced source moved into precompose while consumer stays in root -> reject
        layers_source_moved = [
            {'type': 'solid', 'name': 'src_map', 'color': '#808080'},
            {'type': 'solid', 'name': 'consumer', 'color': '#FFFFFF', 'effects': [
                {'name': 'ec.distort.displacementmap', 'layer_inputs': {'displacementMapLayer': 'src_map'}},
            ]},
            {'type': 'precompose', 'name': 'p_src', 'sources': ['src_map']},
        ]
        with self.assertRaisesRegex(ValueError, 'different precompose groups'):
            core.effectcraft_layer_refs(layers_source_moved)

        # Both moved into the SAME precompose -> allowed
        layers_same_precomp = [
            {'type': 'solid', 'name': 'src_map', 'color': '#808080'},
            {'type': 'solid', 'name': 'consumer', 'color': '#FFFFFF', 'effects': [
                {'name': 'ec.distort.displacementmap', 'layer_inputs': {'displacementMapLayer': 'src_map'}},
            ]},
            {'type': 'precompose', 'name': 'p_both', 'sources': ['src_map', 'consumer']},
        ]
        self.assertIn('p_both', core.effectcraft_layer_refs(layers_same_precomp)['precomp_names'])

    def test_short_duration_and_boundary_guards_for_wipe_ink_freeze_alpha_and_font(self):
        # cartoon_bar_wipe: impossible short duration @ low fps with 3 colors must fail early in validation
        with self.assertRaisesRegex(ValueError, 'too short|duration'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'cartoon_bar_wipe', 'duration': 0.12, 'fps': 12.0,
                'params': {'colors': ['#FFFFFF', '#FF7373', '#6D90EE']},
            })
        # Sufficient short wipe clamps stagger cleanly and produces valid in < out layers
        exp_short_wipe = overlay_recipes.expand_recipe({
            'name': 'sw', 'recipe': 'cartoon_bar_wipe', 'duration': 0.5, 'fps': 24.0,
            'params': {'colors': ['#FFFFFF', '#FF7373', '#6D90EE'], 'stagger_frames': 8},
        }, width=640, height=360, fps=24.0)
        core.effectcraft_layer_refs(exp_short_wipe['layers'])

        # ink_impact_flash: invert_peak=True rejects impact_time at/after duration, allows last valid frame
        with self.assertRaisesRegex(ValueError, 'impact_time|invert_peak'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'ink_impact_flash', 'duration': 1.0, 'fps': 24.0,
                'params': {'clip': str(self.rgb_plate), 'impact_time': 1.0, 'invert_peak': True},
            })
        last_valid_24 = round(23 / 24.0, 4)
        exp_last_ink = overlay_recipes.expand_recipe({
            'name': 'ink_last', 'recipe': 'ink_impact_flash', 'duration': 1.0, 'fps': 24.0,
            'params': {'clip': str(self.rgb_plate), 'impact_time': last_valid_24, 'invert_peak': True},
        }, width=640, height=360, fps=24.0)
        core.effectcraft_layer_refs(exp_last_ink['layers'])

        # freeze_pose_trail: exact 6 frames (0.25s @ 24fps) and exact 3 frames (0.125s @ 24fps) must succeed
        exp_exact6 = overlay_recipes.expand_recipe({
            'name': 'frz6', 'recipe': 'freeze_pose_trail', 'duration': 0.25, 'fps': 24.0,
            'params': {'foreground': str(self.alpha_mov), 'snapshots': 6},
        }, width=640, height=360, fps=24.0)
        snaps6 = [round(l['freeze_at'] * 24.0) for l in exp_exact6['layers'] if l['name'].startswith('freeze_pose_')]
        self.assertEqual(snaps6, [0, 1, 2, 3, 4, 5])
        exp_exact3 = overlay_recipes.expand_recipe({
            'name': 'frz3', 'recipe': 'freeze_pose_trail', 'duration': 0.125, 'fps': 24.0,
            'params': {'foreground': str(self.short_alpha_mov), 'snapshots': 3},
        }, width=640, height=360, fps=24.0)
        snaps3 = [round(l['freeze_at'] * 24.0) for l in exp_exact3['layers'] if l['name'].startswith('freeze_pose_')]
        self.assertEqual(snaps3, [0, 1, 2])
        # Explicit infeasible start_time on exact 6-frame clip must NOT be silently shifted
        with self.assertRaisesRegex(ValueError, 'distinct frames'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'freeze_pose_trail', 'duration': 0.25, 'fps': 24.0,
                'params': {'foreground': str(self.alpha_mov), 'snapshots': 6, 'start_time': 0.08},
            })

        # Windowed alpha verification: opaque first 0.5s + transparent tail 0.5s
        with self.assertRaisesRegex(ValueError, 'opaque'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'cutout_jitter_outline', 'duration': 0.4, 'fps': 24.0,
                'params': {'foreground': str(self.head_opaque_tail_alpha_mov)},
            })
        with self.assertRaisesRegex(ValueError, 'opaque'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'freeze_pose_trail', 'duration': 1.0, 'fps': 24.0,
                'params': {'foreground': str(self.head_opaque_tail_alpha_mov), 'snapshots': 3, 'start_time': 0.0, 'end_time': 0.4},
            })
        # Selecting the transparent tail window succeeds
        exp_tail = overlay_recipes.expand_recipe({
            'name': 'frz_tail', 'recipe': 'freeze_pose_trail', 'duration': 1.0, 'fps': 24.0,
            'params': {'foreground': str(self.head_opaque_tail_alpha_mov), 'snapshots': 3, 'start_time': 0.55, 'end_time': 0.9},
        }, width=640, height=360, fps=24.0)
        self.assertEqual(len([l for l in exp_tail['layers'] if l['name'].startswith('freeze_pose_')]), 3)
        # Alternating all-opaque / all-blank frames must be rejected (no single frame has both transparent bg and subject)
        with self.assertRaisesRegex(ValueError, 'transparent|opaque|blank'):
            overlay_recipes.validate_recipe_spec({
                'recipe': 'cutout_jitter_outline', 'duration': 0.3, 'fps': 24.0,
                'params': {'foreground': str(self.split_opaque_blank_mov)},
            })

        # _auto_font_size respects hard_width_cap on narrow canvas with 32 CJK chars (no forced 12px overflow)
        exp_narrow = overlay_recipes.expand_recipe({
            'name': 'narrow_echo', 'recipe': 'perspective_text_echo', 'duration': 2.0, 'fps': 24.0,
            'params': {'text': '字' * 32},
        }, width=320, height=180, fps=24.0)
        narrow_txt = next(l for l in exp_narrow['layers'] if l['name'] == 'echo_3d_text')
        self.assertLessEqual(narrow_txt['size'], (320 * 0.88) / 32.0 + 1e-6)
        self.assertGreaterEqual(narrow_txt['size'], 1.0)


if __name__ == '__main__':
    unittest.main()
