"""Unit tests for prompt_compare.py (cross-genre A/B prompt variant comparison engine)."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import prompt_compare  # noqa: E402

ACTION_BASE_PROMPT = (
    '高工艺日系剧场版二维动画，16:9，雨夜窄巷单镜到底连续跟拍，全程无硬切。'
    '@Image1 锁定主角正面外观与右手紧握红漆刷，@Image2 锁定雨夜窄巷纵深。'
    '黑色尖墨弹始终从右向左斜射，右手持刷不换手。'
    '0-2.0s：主角雨巷急刹沉髋蓄力迎击。2.0-5.0s：挥刷格开墨弹后受力滑退一步再冲出。'
    '纯现场环境拟音，无背景音乐，无对白，洁净无字无字幕。'
)


class PromptCompareTests(unittest.TestCase):
    def test_text_only_comparison_detects_timeline_inversion_slot_diff_and_equivalence(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            payload = {
                'experiment_id': 'exp-action-text-01',
                'title': '雨巷动作分拍文本对照',
                'genre': 'theatrical_anime',
                'medium': '2d_anime',
                'base_prompt': ACTION_BASE_PROMPT,
                'baseline_config': {
                    'model': 'seedance-2.6',
                    'duration': 5,
                    'aspect': '16:9',
                    'is_video': True,
                    'refs': ['hero.png', 'alley.png'],
                    'variable_under_test': 'prompt',
                },
                'variants': [
                    {
                        'id': 'v_base_copy',
                        'label': '基线等价稿',
                        'prompt': ACTION_BASE_PROMPT,
                    },
                    {
                        'id': 'v_inverted_and_zh_slot',
                        'label': '时间倒置+槽位改中文',
                        'prompt': (
                            '高工艺日系剧场版二维动画，16:9，雨夜窄巷单镜到底连续跟拍，全程无硬切。'
                            '@图片1 锁定主角正面外观与左手紧握红漆刷，@Image2 锁定雨夜窄巷纵深。'
                            '黑色尖墨弹从左向右斜射。'
                            '3.0-5.0s：挥刷格开墨弹后受力滑退一步。0.5-2.0s：主角雨巷急刹沉髋蓄力。'
                            '纯现场环境拟音，无背景音乐，无对白，洁净无字无字幕。'
                        ),
                    },
                    {
                        'id': 'v_dup_copy',
                        'label': '重复基线稿',
                        'prompt': '  ' + ACTION_BASE_PROMPT + '  ',
                    },
                ],
            }

            res = prompt_compare.compare_variants(payload, engine_dir=td)
            # Strictly read-only: never creates prompt_cases.sqlite3
            self.assertFalse(db_path.exists())
            self.assertEqual(res['comparability'], 'comparable')

            # Text-only must NEVER declare quality winner
            verdict = res['verdict']
            self.assertEqual(verdict['verdict_scope'], 'text_and_constraint_only')
            self.assertIsNone(verdict['winner'])
            self.assertFalse(verdict['can_declare_quality_winner'])
            self.assertTrue(verdict['human_review_required'])
            self.assertFalse(verdict['auto_generation_triggered'])
            self.assertFalse(verdict['auto_recorded_to_case_library'])

            by_id = {v['id']: v for v in res['variants']}
            # Verbatim equivalence detected against base_prompt and peer variant
            self.assertTrue(by_id['v_base_copy']['text_metrics']['equivalent_to_base'])
            self.assertIn('base_prompt', by_id['v_base_copy']['text_metrics']['equivalent_to'])
            self.assertIn('v_dup_copy', by_id['v_base_copy']['text_metrics']['equivalent_to'])
            self.assertIn('v_base_copy', by_id['v_dup_copy']['text_metrics']['equivalent_to'])

            # Timeline inversion, slot style diff, handedness & direction drift all detected
            bad = by_id['v_inverted_and_zh_slot']
            self.assertTrue(bad['timeline_check']['has_inversion'])
            self.assertTrue(bad['slot_diff']['mixed_slot_styles'])
            self.assertTrue(bad['slot_diff']['slot_style_changed_vs_base'])
            self.assertIn('@Image1', bad['slot_diff']['missing_slots'])
            self.assertIn('@图片1', bad['slot_diff']['added_slots'])
            self.assertFalse(bad['constraints']['passed'])
            v_codes = set(bad['constraints']['violation_codes'])
            self.assertIn('timeline_inversion', v_codes)
            self.assertIn('missing_ref_slot', v_codes)
            self.assertIn('handedness_drift', v_codes)
            self.assertIn('direction_drift', v_codes)

    def test_config_mismatch_blocks_winner_even_with_runs(self):
        payload = {
            'experiment_id': 'exp-mismatch-01',
            'genre': 'commercial_ad',
            'medium': 'live_action',
            'base_prompt': '高级护肤精华瓶微距产品广告，柔光箱控光，旋转展示透明滴管，无字幕。',
            'baseline_config': {
                'model': 'veo',
                'duration': 5,
                'aspect': '16:9',
                'is_video': True,
                'refs': ['bottle.png'],
                'variable_under_test': 'prompt',
            },
            'variants': [
                {
                    'id': 'v_a',
                    'label': '基线5秒单参考',
                    'prompt': '高级护肤精华瓶微距产品广告，柔光箱控光，旋转展示透明滴管，无字幕。',
                    'runs': [
                        {'run_id': 'a1', 'seed': 101, 'usable': False, 'cost': 1.0, 'manual_scores': {'selling_point_clarity': 3, 'material_lighting': 3}},
                        {'run_id': 'a2', 'seed': 102, 'usable': False, 'cost': 1.0, 'manual_scores': {'selling_point_clarity': 3, 'material_lighting': 3}},
                    ],
                },
                {
                    'id': 'v_b',
                    'label': '偷改时长与参考图数',
                    'prompt': '高级护肤精华瓶微距产品广告，柔光箱侧逆光勾边，液体挂壁光泽清晰，无字幕。',
                    'duration': 8,
                    'refs': ['bottle.png', 'light_ref.png'],
                    'runs': [
                        {'run_id': 'b1', 'seed': 101, 'usable': True, 'cost': 1.5, 'manual_scores': {'selling_point_clarity': 5, 'material_lighting': 5}},
                        {'run_id': 'b2', 'seed': 102, 'usable': True, 'cost': 1.5, 'manual_scores': {'selling_point_clarity': 5, 'material_lighting': 5}},
                    ],
                },
            ],
        }
        res = prompt_compare.compare_variants(payload)
        self.assertEqual(res['comparability'], 'not_comparable_config_mismatch')
        mismatch_fields = {m['field'] for m in res['mismatch_reasons']}
        self.assertIn('duration', mismatch_fields)
        self.assertIn('refs', mismatch_fields)
        self.assertIn('multi_variable_drift', mismatch_fields)

        self.assertEqual(res['verdict']['verdict_scope'], 'blocked_config_mismatch')
        self.assertFalse(res['verdict']['can_declare_quality_winner'])
        self.assertIsNone(res['verdict']['winner'])
        self.assertEqual(res['verdict']['empirical_ranking'], [])

    def test_unequal_samples_and_incomplete_seed_pairing_block_winner(self):
        # 1. Unequal sample sizes (2 runs vs 1 run)
        payload_unequal = {
            'experiment_id': 'exp-drama-unequal',
            'genre': 'drama',
            'medium': 'live_action',
            'base_prompt': '咖啡馆靠窗双人对话文戏，中近景缓慢推进，克制微表情变化，自然环境音，无字幕。',
            'baseline_config': {
                'model': 'kling-v4-5',
                'duration': 5,
                'aspect': '16:9',
                'is_video': True,
                'refs': ['actor.png'],
                'variable_under_test': 'prompt',
            },
            'variants': [
                {
                    'id': 'v_a',
                    'label': '文戏A',
                    'prompt': '咖啡馆靠窗双人对话文戏，中近景缓慢推进，女主垂眸停顿后轻抬视线，自然环境音，无字幕。',
                    'runs': [
                        {'run_id': 'a1', 'seed': 7, 'usable': True, 'cost': 0.8, 'manual_scores': {'micro_expression': 4.5, 'pacing': 4.0}},
                        {'run_id': 'a2', 'seed': 8, 'usable': True, 'cost': 0.8, 'manual_scores': {'micro_expression': 4.2, 'pacing': 4.3}},
                    ],
                },
                {
                    'id': 'v_b',
                    'label': '文戏B',
                    'prompt': '咖啡馆靠窗双人对话文戏，中近景稳推，女主指尖轻扣杯沿压抑情绪，自然环境音，无字幕。',
                    'runs': [
                        {'run_id': 'b1', 'seed': 7, 'usable': False, 'cost': 0.8, 'manual_scores': {'micro_expression': 3.0, 'pacing': 3.2}},
                    ],
                },
            ],
        }
        res_unequal = prompt_compare.compare_variants(payload_unequal)
        self.assertEqual(res_unequal['comparability'], 'comparable')
        self.assertEqual(res_unequal['verdict']['verdict_scope'], 'empirical_incomplete')
        self.assertFalse(res_unequal['verdict']['can_declare_quality_winner'])
        self.assertIsNone(res_unequal['verdict']['winner'])
        self.assertIn('unequal_sample_sizes', res_unequal['verdict']['blocking_reasons'])

        # 2. Equal count (2 vs 2) but mismatched seeds (incomplete pairing)
        payload_unpaired = {
            **payload_unequal,
            'variants': [
                payload_unequal['variants'][0],
                {
                    'id': 'v_b',
                    'label': '文戏B',
                    'prompt': payload_unequal['variants'][1]['prompt'],
                    'runs': [
                        {'run_id': 'b1', 'seed': 7, 'usable': False, 'cost': 0.8, 'manual_scores': {'micro_expression': 3.0, 'pacing': 3.2}},
                        {'run_id': 'b2', 'seed': 99, 'usable': True, 'cost': 0.8, 'manual_scores': {'micro_expression': 4.0, 'pacing': 4.0}},
                    ],
                },
            ],
        }
        res_unpaired = prompt_compare.compare_variants(payload_unpaired)
        self.assertLess(res_unpaired['pairing_summary']['paired_seed_coverage'], 1.0)
        self.assertFalse(res_unpaired['verdict']['can_declare_quality_winner'])
        self.assertIsNone(res_unpaired['verdict']['winner'])
        self.assertIn('incomplete_seed_pairing', res_unpaired['verdict']['blocking_reasons'])

    def test_complete_paired_empirical_ranking_cost_and_missing_media_safety(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            payload = {
                'experiment_id': 'exp-action-paired-01',
                'title': '动作镜 A/B 实拍配对评测',
                'genre': 'action',
                'medium': '2d_anime',
                'inspect_media': True,
                'base_prompt': ACTION_BASE_PROMPT,
                'baseline_config': {
                    'model': 'seedance-2.6',
                    'duration': 5,
                    'aspect': '16:9',
                    'is_video': True,
                    'refs': ['hero.png', 'alley.png'],
                    'variable_under_test': 'prompt',
                },
                'variants': [
                    {
                        'id': 'v_dense',
                        'label': '高密度原稿',
                        'prompt': ACTION_BASE_PROMPT,
                        'runs': [
                            {
                                'run_id': 'd1', 'seed': 101, 'media': 'C:/nonexistent_path/d1.mp4',
                                'usable': False, 'cost': 2.0,
                                'manual_scores': {'tension': 3.0, 'impact_physics': 2.5, 'continuity': 2.0, 'identity': 4.0},
                            },
                            {
                                'run_id': 'd2', 'seed': 102, 'media': None,
                                'usable': False, 'cost': 2.0,
                                'manual_scores': {'tension': 3.2, 'impact_physics': 2.8, 'continuity': 2.2, 'identity': 4.0},
                            },
                            {
                                'run_id': 'd3', 'seed': 103, 'media': 'https://remote.example/d3.mp4',
                                'usable': True, 'cost': 2.0,
                                'manual_scores': {'tension': 4.0, 'impact_physics': 3.5, 'continuity': 3.5, 'identity': 4.2},
                            },
                        ],
                    },
                    {
                        'id': 'v_streamlined',
                        'label': '两段连续动作弧精简稿',
                        'prompt': (
                            '高工艺日系剧场版二维动画，16:9，雨夜窄巷单镜到底连续跟拍，全程无硬切。'
                            '@Image1 锁定主角外观与右手紧握红漆刷，@Image2 锁定雨夜窄巷。'
                            '黑色尖墨弹始终从右向左斜射，右手持刷不换手。'
                            '0-2.2s：左靴急刹沉髋拉肘蓄力；2.2-5.0s：转髋挥刷格开墨弹后受力滑退半步再发力冲出。'
                            '纯现场环境拟音，无背景音乐，无对白，洁净无字无字幕。'
                        ),
                        'runs': [
                            {
                                'run_id': 's1', 'seed': 101, 'media': '',
                                'usable': True, 'cost': 2.0,
                                'manual_scores': {'tension': 4.6, 'impact_physics': 4.5, 'continuity': 4.7, 'identity': 4.6},
                            },
                            {
                                'run_id': 's2', 'seed': 102, 'media': '',
                                'usable': True, 'cost': 2.0,
                                'manual_scores': {'tension': 4.8, 'impact_physics': 4.6, 'continuity': 4.8, 'identity': 4.7},
                            },
                            {
                                'run_id': 's3', 'seed': 103, 'media': '',
                                'usable': False, 'cost': 2.0,
                                'manual_scores': {'tension': 3.8, 'impact_physics': 3.6, 'continuity': 3.4, 'identity': 4.4},
                            },
                        ],
                    },
                ],
            }

            res = prompt_compare.compare_variants(payload, engine_dir=td)
            self.assertFalse(db_path.exists())
            self.assertEqual(res['comparability'], 'comparable')
            self.assertEqual(res['pairing_summary']['paired_seed_coverage'], 1.0)
            self.assertTrue(res['pairing_summary']['paired_complete'])

            by_id = {v['id']: v for v in res['variants']}
            # Missing / remote media must not crash and must be labeled not_checked
            d_ev = by_id['v_dense']['empirical']['media_evidence']
            self.assertEqual(d_ev[0]['status'], 'not_checked')
            self.assertEqual(d_ev[0]['reason'], 'media_file_missing')
            self.assertEqual(d_ev[2]['status'], 'not_checked')
            self.assertEqual(d_ev[2]['reason'], 'remote_url_not_inspected')

            # Usable rate & cost per usable shot
            self.assertAlmostEqual(by_id['v_dense']['empirical']['usable_rate'], 1 / 3, places=3)
            self.assertAlmostEqual(by_id['v_dense']['empirical']['cost_per_usable_shot'], 6.0, places=3)
            self.assertAlmostEqual(by_id['v_streamlined']['empirical']['usable_rate'], 2 / 3, places=3)
            self.assertAlmostEqual(by_id['v_streamlined']['empirical']['cost_per_usable_shot'], 3.0, places=3)

            verdict = res['verdict']
            self.assertEqual(verdict['verdict_scope'], 'empirical_paired_comparison')
            self.assertTrue(verdict['can_declare_quality_winner'])
            self.assertEqual(verdict['winner'], 'v_streamlined')
            self.assertTrue(verdict['human_review_required'])
            self.assertFalse(verdict['auto_recorded_to_case_library'])
            self.assertEqual([r['variant_id'] for r in verdict['empirical_ranking']], ['v_streamlined', 'v_dense'])

    def test_still_image_genre_and_zero_usable_cost_none(self):
        payload = {
            'experiment_id': 'exp-t2i-poster-01',
            'genre': 'poster',
            'medium': 'illustration',
            'base_prompt': '赛博朋克雨夜电影海报，霓虹主视觉居中，画内精确标题 "NEON RAIN"，干净排版 --ar 2:3 --v 6.1',
            'baseline_config': {
                'model': 'midjourney',
                'aspect': '2:3',
                'is_video': False,
                'refs': [],
                'variable_under_test': 'prompt',
            },
            'variants': [
                {
                    'id': 'img_a',
                    'label': '保留flags与标题',
                    'prompt': '赛博朋克雨夜电影海报，霓虹蓝橙主光分离，画内精确标题 "NEON RAIN" --ar 2:3 --v 6.1',
                    'runs': [
                        {'run_id': 'i1', 'seed': 11, 'usable': False, 'cost': 0.2, 'manual_scores': {'composition': 3.5, 'text_accuracy': 2.0}},
                        {'run_id': 'i2', 'seed': 12, 'usable': False, 'cost': 0.2, 'manual_scores': {'composition': 3.2, 'text_accuracy': 2.0}},
                    ],
                },
                {
                    'id': 'img_b',
                    'label': '丢弃MJ参数且口号堆砌',
                    'prompt': '超高清 8K 顶级画质 赛博朋克雨夜电影海报，画内精确标题 "NEON RAIN"',
                    'runs': [
                        {'run_id': 'j1', 'seed': 11, 'usable': True, 'cost': 0.2, 'manual_scores': {'composition': 4.4, 'text_accuracy': 4.5}},
                        {'run_id': 'j2', 'seed': 12, 'usable': True, 'cost': 0.2, 'manual_scores': {'composition': 4.6, 'text_accuracy': 4.5}},
                    ],
                },
            ],
        }
        res = prompt_compare.compare_variants(payload)
        self.assertEqual(res['rubric_category'], 'image')
        by_id = {v['id']: v for v in res['variants']}
        # Zero usable shots => cost_per_usable_shot MUST be None (not division by zero)
        self.assertIsNone(by_id['img_a']['empirical']['cost_per_usable_shot'])
        self.assertAlmostEqual(by_id['img_b']['empirical']['cost_per_usable_shot'], 0.2, places=3)
        # Image-only risk & MJ flag constraint checks work properly
        self.assertIn('image_buzzword_clutter', by_id['img_b']['analysis']['risk_codes'])
        self.assertIn('missing_mj_flag', by_id['img_b']['constraints']['violation_codes'])

    def test_declared_single_variable_model_switch_is_comparable_and_local_image_evidence_safe(self):
        with tempfile.TemporaryDirectory() as td:
            sample_png = Path(td) / 'sample.png'
            from PIL import Image
            Image.new('RGB', (64, 64), color=(30, 80, 140)).save(sample_png)

            payload = {
                'experiment_id': 'exp-model-ab-01',
                'genre': 'commercial_ad',
                'medium': 'live_action',
                'inspect_media': True,
                'base_prompt': '极简咖啡杯桌面静物广告，侧逆光突出拉丝不锈钢材质，无字幕。',
                'baseline_config': {
                    'model': 'seedance-2.5',
                    'duration': 5,
                    'aspect': '16:9',
                    'is_video': True,
                    'refs': ['cup.png'],
                    'variable_under_test': 'model',
                },
                'variants': [
                    {
                        'id': 'm_25',
                        'label': 'Seedance 2.5',
                        'model': 'seedance-2.5',
                        'prompt': '极简咖啡杯桌面静物广告，侧逆光突出拉丝不锈钢材质，无字幕。',
                        'runs': [
                            {'run_id': 'r1', 'seed': 1, 'media': str(sample_png), 'usable': True, 'cost': 1.0, 'manual_scores': {'material_lighting': 4.0}},
                            {'run_id': 'r2', 'seed': 2, 'media': str(sample_png), 'usable': False, 'cost': 1.0, 'manual_scores': {'material_lighting': 3.5}},
                        ],
                    },
                    {
                        'id': 'm_26',
                        'label': 'Seedance 2.6',
                        'model': 'seedance-2.6',
                        'prompt': '极简咖啡杯桌面静物广告，侧逆光突出拉丝不锈钢材质，无字幕。',
                        'runs': [
                            {'run_id': 'r3', 'seed': 1, 'media': str(sample_png), 'usable': True, 'cost': 1.2, 'manual_scores': {'material_lighting': 4.7}},
                            {'run_id': 'r4', 'seed': 2, 'media': str(sample_png), 'usable': True, 'cost': 1.2, 'manual_scores': {'material_lighting': 4.6}},
                        ],
                    },
                ],
            }
            res = prompt_compare.compare_variants(payload, engine_dir=td)
            self.assertEqual(res['comparability'], 'comparable')
            self.assertEqual(res['verdict']['winner'], 'm_26')
            by_id = {v['id']: v for v in res['variants']}
            self.assertEqual(by_id['m_26']['empirical']['media_evidence'][0]['status'], 'inspected')
            self.assertEqual(by_id['m_26']['empirical']['media_evidence'][0]['capability_level'], 'approximation')

    def test_duplicate_or_missing_seed_rejected_and_timeline_check_consistent_with_constraints(self):
        # Missing/duplicate seed in runs must NOT be treated as paired_complete
        payload = {
            'experiment_id': 'exp-seed-dup-missing',
            'genre': 'theatrical_anime',
            'medium': '2d_anime',
            'base_prompt': '0-2.2s：主角雨巷急奔。2.2-5.0s：挥刷格挡滑退，无背景音乐，无字幕。',
            'baseline_config': {
                'model': 'seedance-2.6', 'duration': 5, 'aspect': '16:9',
                'is_video': True, 'refs': ['a.jpg'], 'variable_under_test': 'prompt_text',
            },
            'variants': [
                {
                    'id': 'v_ok',
                    'prompt': '0-2.2s：主角雨巷急奔。2.2-5.0s：挥刷格挡滑退，无背景音乐，无字幕。',
                    'runs': [
                        {'run_id': 'r1', 'seed': 10, 'usable': True, 'cost': 1.0, 'manual_scores': {'tension': 4.0}},
                        {'run_id': 'r2', 'seed': 20, 'usable': True, 'cost': 1.0, 'manual_scores': {'tension': 4.1}},
                    ],
                },
                {
                    'id': 'v_dup_seed',
                    'prompt': '0-2.4s：主角雨巷急奔。2.4-5.0s：1.8s 挥刷格挡滑退，无背景音乐，无字幕。',
                    'runs': [
                        {'run_id': 'r3', 'seed': 10, 'usable': True, 'cost': 1.0, 'manual_scores': {'tension': 4.8}},
                        {'run_id': 'r4', 'seed': 10, 'usable': True, 'cost': 1.0, 'manual_scores': {'tension': 4.9}},
                    ],
                },
            ],
        }
        res = prompt_compare.compare_variants(payload)
        self.assertFalse(res['pairing_summary']['paired_complete'])
        self.assertFalse(res['verdict']['can_declare_quality_winner'])
        self.assertIsNone(res['verdict']['winner'])
        self.assertIn('incomplete_seed_pairing', res['verdict']['blocking_reasons'])
        by_id = {v['id']: v for v in res['variants']}
        self.assertTrue(by_id['v_dup_seed']['timeline_check']['has_inversion'])
        self.assertIn('timeline_inversion', by_id['v_dup_seed']['constraints']['violation_codes'])


if __name__ == '__main__':
    unittest.main()
