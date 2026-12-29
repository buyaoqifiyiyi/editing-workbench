"""Standalone unit tests for prompt_direction (zero dependency on private local databases)."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for _p in (str(ROOT / 'src'), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import knowledge_router  # noqa: E402
import prompt_direction  # noqa: E402


class PromptDirectionDomainsAndBriefTests(unittest.TestCase):
    def test_no_circular_call_to_route_knowledge(self):
        with patch.object(
            knowledge_router,
            'route_knowledge',
            side_effect=AssertionError('prompt_direction must never call knowledge_router.route_knowledge'),
        ):
            brief = prompt_direction.director_brief(
                '雨夜窄巷高速追逐打斗，主角急刹反击，要求动力链传导与惯性超调清晰可见。',
                model='seedance-2.6',
                duration=5.0,
                include_corpus=False,
                include_feedback=False,
            )
            self.assertIn('action_combat', brief['detected_domains'])
            self.assertIn('action_kinetic_rings', brief)
            self.assertTrue(brief['action_kinetic_rings'])

    def test_covers_all_ten_creative_domains(self):
        cases = [
            ('action_combat', '雨夜街头高速格斗追逐，挥棒格挡反击并跃上铁皮棚。', 'seedance-2.6', True),
            ('emotion_drama', '咖啡馆重逢文戏对话，两人压抑情绪、潜台词暗涌、对视停顿。', 'veo', True),
            ('suspense_thriller', '暗巷潜行悬疑惊悚镜头，门缝后传来异常线索与逼近压迫感。', 'seedance-2.5', True),
            ('commercial_ad', '旗舰智能手机商业广告演示，桌面微距展示金属边框与屏显点亮卖点。', 'veo', True),
            ('fashion_portrait', '高定时装模特棚拍时尚人像，丝绸长裙垂坠摆动与自然毛孔肤质。', 'seedance-2.5', True),
            ('scifi_fantasy', '赛博星际巨构科幻世界，机甲能量场照亮雨夜废墟与前景微小人类。', 'kling-v4-5', True),
            ('anime_comic_drama', '日系剧场版二维动画漫剧打斗，跨画风破框虚实互动。', 'seedance-2.6', True),
            ('documentary', '人物纪录片访谈实录，真实观察视角穿插历史档案与情景重演。', 'veo', True),
            ('music_video', '抒情 MV 音乐视觉段落，副歌乐句踩点配合色彩情绪递进与视觉母题。', 'omni-1.2-flash', True),
            ('image_gen_edit', '局部改图：仅将桌上红色杯子改为青瓷杯，其余构图人物光线完全不变。', 'nano3', False),
        ]
        for expected_domain, prompt_text, model_name, is_vid in cases:
            with self.subTest(domain=expected_domain):
                res = prompt_direction.director_brief(
                    prompt_text,
                    model=model_name,
                    is_video=is_vid,
                    include_corpus=False,
                    include_feedback=False,
                )
                self.assertIn(expected_domain, res['detected_domains'])
                self.assertTrue(res['director_questions'])
                self.assertTrue(res['bundled_curated_examples'])
                self.assertFalse(res['role_split']['is_llm_rewriter'])
                self.assertTrue(res['writing_scaffold']['do_not_inject_verbatim'])

    def test_compound_genre_scifi_action_commercial_activates_all_three(self):
        text = (
            '科幻赛博巨构都市的商业广告：主角穿机甲在雨夜屋顶高速追逐格斗并凌空蹬墙跃起，'
            '末拍特写展示品牌旗舰智能手表金属表盘材质反光与屏显点亮卖点。'
        )
        brief = prompt_direction.director_brief(
            text,
            model='seedance-2.6',
            duration=6.0,
            include_corpus=False,
            include_feedback=False,
        )
        for dom in ('scifi_fantasy', 'action_combat', 'commercial_ad'):
            self.assertIn(dom, brief['detected_domains'])
        self.assertTrue(brief['is_compound_genre'])

        q_domains = {q['domain'] for q in brief['director_questions']}
        for dom in ('scifi_fantasy', 'action_combat', 'commercial_ad'):
            self.assertIn(dom, q_domains)

        self.assertEqual(brief['model_genre_strategy']['genre_bucket'], 'compound_action_commercial')
        self.assertTrue(brief['model_genre_strategy']['camera_and_pacing_policy']['protect_speed_contrast'])

    def test_jargon_translation_and_compile_template_hints(self):
        text = (
            '雨夜追逐打斗强调动力链传导、惯性超调与动量过冲，'
            '轮廓光提亮一档增强压迫感与高级感。'
        )
        brief = prompt_direction.director_brief(
            text,
            model='seedance-2.6',
            duration=5.0,
            include_corpus=False,
            include_feedback=False,
        )
        matched_terms = {
            item['term']
            for item in brief['jargon_to_visible_translations']
            if item['matched_in_text']
        }
        for term in ('动力链传导', '惯性超调', '轮廓光提亮一档', '压迫感', '高级感'):
            self.assertIn(term, matched_terms)

        hints = brief['compile_template_hints']
        self.assertEqual(hints['recommended_template'], 'action_physics_choreography')
        self.assertIn('spatial_map', hints['priority_fields'])
        self.assertIn('combat_physics', hints['priority_fields'])
        self.assertIn('reference_authority', hints['priority_fields'])

        drama_brief = prompt_direction.director_brief(
            '室内双人情感文戏对白，潜台词克制。',
            model='veo',
            duration=8.0,
            include_corpus=False,
            include_feedback=False,
        )
        self.assertEqual(drama_brief['compile_template_hints']['recommended_template'], 'drama_script_supervisor')

        img_brief = prompt_direction.director_brief(
            '仅将人物外套改为藏青色，其余全部不变。',
            model='nano3',
            refs=[{'role': 'character', 'desc': '原图'}],
            is_video=False,
            include_corpus=False,
            include_feedback=False,
        )
        self.assertIsNone(img_brief['compile_template_hints']['recommended_template'])
        self.assertIn('edit_instruction', img_brief['compile_template_hints']['priority_fields'])

    def test_bundled_curated_examples_completeness_and_honesty(self):
        all_titles = ' '.join(ex['title'] for ex in prompt_direction.BUNDLED_CURATED_EXAMPLES)
        for required_name in ('身在其中', '长安惊雷篇', '末世之下·非神非人', '妲己·缘起', '白鸟'):
            self.assertIn(required_name, all_titles)

        all_domains = set()
        for ex in prompt_direction.BUNDLED_CURATED_EXAMPLES:
            all_domains.update(ex['domains'])
            for field in ('evidence_status', 'source', 'model_context', 'transferable', 'not_applicable_when'):
                self.assertTrue(ex.get(field), f'Missing {field} in {ex["id"]}')
            # Never label public canvas patterns as live-verified success
            if '公开' in ex['source']:
                self.assertNotIn('verified_success', ex['evidence_status'])
                self.assertIn('unverified', ex['evidence_status'])

        for dom in (
            'action_combat', 'emotion_drama', 'suspense_thriller', 'commercial_ad',
            'fashion_portrait', 'scifi_fantasy', 'documentary', 'music_video', 'image_gen_edit',
        ):
            self.assertIn(dom, all_domains)

    def test_graceful_degradation_without_private_corpus_or_feedback(self):
        with patch.dict(sys.modules, {'prompt_corpus': None, 'prompt_feedback': None}):
            brief = prompt_direction.director_brief(
                '古装武侠竹林对峙与高速拆招。',
                model='seedance-2.5',
                include_corpus=True,
                include_feedback=True,
            )
            self.assertEqual(brief['corpus_status'], 'unavailable')
            self.assertEqual(brief['local_corpus_matches'], [])
            self.assertEqual(brief['feedback_status'], 'unavailable')
            self.assertEqual(brief['feedback_cases'], [])
            self.assertTrue(brief['bundled_curated_examples'])

    def test_empty_temp_engine_dir_degrades_cleanly_without_creating_dbs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            brief = prompt_direction.director_brief(
                '雨夜追逐格斗与高空蹬墙腾跃。',
                model='seedance-2.6',
                engine_dir=tmpdir,
                include_corpus=True,
                include_feedback=True,
            )
            self.assertIn(brief['corpus_status'], ('missing', 'empty', 'unavailable'))
            self.assertEqual(brief['local_corpus_matches'], [])
            self.assertIn(brief['feedback_status'], ('empty', 'unavailable'))
            self.assertEqual(brief['feedback_cases'], [])
            self.assertTrue(brief['bundled_curated_examples'])
            self.assertEqual(list(Path(tmpdir).iterdir()), [])

    def test_mocked_local_corpus_and_feedback_keep_separation_and_review_levels(self):
        fake_corpus = types.ModuleType('prompt_corpus')
        fake_corpus.search_examples = lambda text='', limit=3, **kwargs: {
            'status': 'ready',
            'matches': [
                {'id': 'local_001', 'title': '私有雨巷实验', 'source': 'local_private_index', 'score': 0.92}
            ],
        }

        fake_feedback = types.ModuleType('prompt_feedback')
        fake_feedback.query_cases = lambda model=None, limit=3, **kwargs: [
            {
                'id': 'fb_fail_1',
                'outcome': 'failed',
                'verification_level': 'failed_experiment',
                'summary': '5s 内硬塞 4 段微停帧导致人物僵硬',
            },
            {
                'id': 'fb_unverified_2',
                'outcome': 'improved',
                'verification_level': 'observed_unverified',
                'summary': '尚未连续播片复核的草稿记录',
            },
            {
                'id': 'fb_verified_3',
                'outcome': 'improved',
                'verification_level': 'verified_after_generation',
                'summary': '已实拍播片复核的急刹反震动作',
            },
        ]

        with patch.dict(sys.modules, {'prompt_corpus': fake_corpus, 'prompt_feedback': fake_feedback}):
            brief = prompt_direction.director_brief(
                '雨夜窄巷高速追逐格斗。',
                model='seedance-2.6',
                include_corpus=True,
                include_feedback=True,
            )
            self.assertEqual(brief['corpus_status'], 'ok')
            self.assertEqual(len(brief['local_corpus_matches']), 1)
            self.assertEqual(brief['local_corpus_matches'][0]['id'], 'local_001')
            # Bundled examples stay cleanly separate from local corpus matches
            bundled_ids = {x['id'] for x in brief['bundled_curated_examples']}
            self.assertNotIn('local_001', bundled_ids)

            self.assertEqual(brief['feedback_status'], 'ok')
            fb_by_id = {c['id']: c for c in brief['feedback_cases']}
            self.assertEqual(fb_by_id['fb_fail_1']['outcome'], 'failed')
            self.assertEqual(fb_by_id['fb_fail_1']['verification_level'], 'failed_experiment')
            self.assertFalse(fb_by_id['fb_fail_1']['is_verified_success'])
            self.assertIn('caution_note', fb_by_id['fb_fail_1'])

            self.assertEqual(fb_by_id['fb_unverified_2']['verification_level'], 'observed_unverified')
            self.assertFalse(fb_by_id['fb_unverified_2']['is_verified_success'])
            self.assertIn('caution_note', fb_by_id['fb_unverified_2'])

            self.assertEqual(fb_by_id['fb_verified_3']['verification_level'], 'verified_after_generation')
            self.assertTrue(fb_by_id['fb_verified_3']['is_verified_success'])


class ModelGenreStrategyTests(unittest.TestCase):
    def test_high_impact_action_protects_speed_contrast_and_rejects_flattening(self):
        strat_26 = prompt_direction.build_model_genre_strategy(
            model='seedance-2.6',
            generation_mode='r2v',
            genre='action',
            duration=5.0,
        )
        self.assertEqual(strat_26['profile_key'], 'seedance-2.6')
        self.assertEqual(strat_26['genre_bucket'], 'high_impact_action')
        self.assertEqual(strat_26['evidence_level'], 'approximation')
        self.assertIn('2.5', strat_26['evidence_note'])
        self.assertIsNotNone(strat_26['cross_version_warning'])

        policy = strat_26['camera_and_pacing_policy']
        self.assertTrue(policy['protect_speed_contrast'])
        self.assertTrue(policy['allow_controlled_imbalance'])
        self.assertFalse(policy['steady_camera_preferred'])
        self.assertIn('平稳推进', policy['forbidden_flattening_terms'])
        self.assertIn('沉稳', policy['forbidden_flattening_terms'])
        self.assertIn('平顺', policy['forbidden_flattening_terms'])

    def test_commercial_still_life_and_drama_prefer_steady_control(self):
        comm = prompt_direction.build_model_genre_strategy(
            model='veo',
            generation_mode='r2v',
            genre='commercial',
            duration=5.0,
        )
        self.assertEqual(comm['genre_bucket'], 'commercial_still_life')
        self.assertFalse(comm['camera_and_pacing_policy']['protect_speed_contrast'])
        self.assertTrue(comm['camera_and_pacing_policy']['steady_camera_preferred'])

        drama = prompt_direction.build_model_genre_strategy(
            model='seedance-2.5',
            generation_mode='r2v',
            genre='short_drama',
            duration=8.0,
        )
        self.assertEqual(drama['genre_bucket'], 'emotion_dialogue')
        self.assertFalse(drama['camera_and_pacing_policy']['protect_speed_contrast'])
        self.assertTrue(drama['camera_and_pacing_policy']['steady_camera_preferred'])

    def test_all_model_families_and_unknown_neutral_fallback(self):
        for model_name, expected_key in (
            ('seedance-2.6', 'seedance-2.6'),
            ('seedance-2.5', 'seedance-2.5'),
            ('veo-3', 'veo'),
            ('omni-1.2-flash', 'omni-1.2-flash'),
            ('kling-v4-5', 'kling-v4-5'),
            ('wan-2.6', 'wan'),
            ('nano3', 'nano3'),
            ('midjourney', 'midjourney'),
            ('flux-pro', 'flux'),
            ('doubao-seedream-5-5', 'seedream'),
            ('brand-new-unknown-model-x', 'neutral'),
            (None, 'neutral'),
        ):
            with self.subTest(model=model_name):
                res = prompt_direction.build_model_genre_strategy(model=model_name)
                self.assertEqual(res['profile_key'], expected_key)
                self.assertIn(res['evidence_level'], ('executable', 'approximation', 'reference'))

        mj = prompt_direction.build_model_genre_strategy(model='midjourney', generation_mode='t2i')
        self.assertEqual(mj['genre_bucket'], 'image_gen_edit')
        self.assertTrue(any('--ar' in d for d in mj['dos']))

        nano_i2i = prompt_direction.build_model_genre_strategy(model='nano3', generation_mode='i2i')
        self.assertEqual(nano_i2i['genre_bucket'], 'image_gen_edit')
        self.assertTrue(any('未改' in d or '不变' in d for d in nano_i2i['dos']))


class ReferenceAssetAssessmentTests(unittest.TestCase):
    def test_never_guesses_roles_from_filenames(self):
        res = prompt_direction.assess_reference_assets(
            '室内双人平淡交谈，无动作戏。',
            model='seedance-2.6',
            refs=['hero_kick_pose_4k.png', 'clean_cafe_environment_bg.jpg'],
        )
        self.assertEqual(res['inspection_status'], 'metadata_only_unverified')
        self.assertTrue(res['filename_inference_disabled'])
        self.assertEqual(res['declared_roles'], [])
        for r in res['parsed_refs']:
            self.assertIsNone(r['declared_role'])
            self.assertEqual(r['role_source'], 'undeclared')
        self.assertFalse(res['keyframe_recommended'])

    def test_uses_explicit_metadata_and_slot_declarations_without_forcing_keyframes(self):
        res = prompt_direction.assess_reference_assets(
            '@Image1 锁定主角正面与背面三视图；@Image2 锁定干净咖啡馆空景。主角抬头轻声开口说话。',
            model='seedance-2.6',
            refs=[
                {'path': 'a.png', 'role': 'character_multiview', 'desc': '主角三视图'},
                {'path': 'b.png', 'role': 'environment', 'desc': '干净空景'},
            ],
        )
        self.assertEqual(res['inspection_status'], 'metadata_only_unverified')
        self.assertIn('character_multiview', res['declared_roles'])
        self.assertIn('environment', res['declared_roles'])
        self.assertFalse(res['keyframe_recommended'])
        self.assertTrue(res['multiview_plus_env_sufficient'])

    def test_conflict_metadata_triggers_high_priority_cleanup_and_complex_action_suggests_supplements(self):
        res = prompt_direction.assess_reference_assets(
            '雨夜高楼多人围攻高速跑酷打斗，极端透视大仰拍配合一镜到底穿门绕拍。',
            model='seedance-2.6',
            refs=[
                {
                    'path': 'char_dirty.png',
                    'role': 'character_multiview',
                    'desc': '主角设定图',
                    'conflict': '设定图背景杂乱且右手持错武器',
                },
                {'path': 'env.png', 'role': 'environment', 'desc': '雨夜楼顶空景'},
            ],
        )
        high_cleanups = [c for c in res['asset_cleanup_actions'] if c['priority'] == 'high']
        self.assertTrue(high_cleanups)
        self.assertIn('右手持错武器', high_cleanups[0]['reason'])

        supp_types = {s['asset_type'] for s in res['recommended_supplements']}
        self.assertIn('action_pose_ref', supp_types)
        self.assertIn('composition_camera_ref', supp_types)
        self.assertIn('spatial_topdown_sketch', supp_types)
        self.assertIn('depth_or_3d_whitebox_video', supp_types)
        # Still respects default policy: no unrequested keyframe when strong anchor wasn't requested
        self.assertFalse(res['keyframe_recommended'])

    def test_strong_anchor_shot_allows_selective_keyframe(self):
        res = prompt_direction.assess_reference_assets(
            '精准接戏，用尾帧接续完成同位匹配剪辑至下一场景。',
            model='seedance-2.6',
            refs=[{'path': 'a.png', 'role': 'character_multiview'}],
        )
        self.assertTrue(res['keyframe_recommended'])
        supp_types = {s['asset_type'] for s in res['recommended_supplements']}
        self.assertIn('selective_keyframe', supp_types)

    def test_anime_performance_first_skips_auto_whitebox_and_honors_explicit_opt_in_or_negation(self):
        static_refs = [
            {'path': 'char_sheet.png', 'role': 'character_multiview', 'desc': '主角赛璐璐多视图'},
            {'path': 'env_alley.png', 'role': 'environment', 'desc': '雨巷空景'},
        ]
        # 1. theatrical_anime & ai_comic_drama with complex camera + high-speed action must NOT auto-recommend whitebox
        for genre_name in ('theatrical_anime', 'ai_comic_drama'):
            res = prompt_direction.assess_reference_assets(
                '少女雨巷高速追逐格挡，一镜到底绕拍，表情变化清晰，无视频参考。',
                model='happywan',
                genre=genre_name,
                medium='2d_anime',
                refs=static_refs,
                is_video=True,
            )
            supp_types = {s['asset_type'] for s in res['recommended_supplements']}
            self.assertNotIn('depth_or_3d_whitebox_video', supp_types, (genre_name, res['recommended_supplements']))
            self.assertFalse(res['keyframe_recommended'])

        # 2. Negating whitebox/video ref in prompt never triggers whitebox (even with typo 白膜 or non-anime)
        neg_non_anime = prompt_direction.assess_reference_assets(
            '实拍一镜到底高速追逐，不用白膜，无视频参考，仅用静态环境图。',
            model='happywan',
            refs=[{'path': 'env.png', 'role': 'environment', 'desc': '实景空景'}],
            is_video=True,
        )
        self.assertNotIn('depth_or_3d_whitebox_video', {s['asset_type'] for s in neg_non_anime['recommended_supplements']})

        # 3. Requesting real-action video must not quietly substitute 3D whitebox
        real_action_vid = prompt_direction.assess_reference_assets(
            '剧场版动画打斗，要求参考真实动作视频切片对齐招式节拍。',
            model='happywan',
            genre='theatrical_anime',
            medium='2d_anime',
            refs=static_refs,
            is_video=True,
        )
        self.assertNotIn('depth_or_3d_whitebox_video', {s['asset_type'] for s in real_action_vid['recommended_supplements']})

        # 4. Explicit request for whitebox camera/trajectory lock IS allowed with stiffness/expression risk note
        opt_in = prompt_direction.assess_reference_assets(
            '剧场版动画一镜到底，明确要求用3D白模视频精确复刻运镜轨迹。',
            model='happywan',
            genre='theatrical_anime',
            medium='2d_anime',
            refs=static_refs,
            is_video=True,
        )
        wb_items = [s for s in opt_in['recommended_supplements'] if s['asset_type'] == 'depth_or_3d_whitebox_video']
        self.assertEqual(len(wb_items), 1, opt_in['recommended_supplements'])
        wb_text = f"{wb_items[0].get('reason', '')} {wb_items[0].get('decoupling_rule', '')}"
        self.assertTrue('僵硬' in wb_text and ('表情' in wb_text or '面部' in wb_text), wb_items[0])

        # 5. Already declared depth_or_whitebox ref is preserved, not re-suggested, and surfaces risk in policy_note
        declared_wb = prompt_direction.assess_reference_assets(
            '剧场版动画一镜到底，明确用白模视频锁运镜轨迹。',
            model='happywan',
            genre='theatrical_anime',
            medium='2d_anime',
            refs=static_refs + [{'path': 'previz.mp4', 'role': 'depth_or_whitebox', 'desc': '3D白模运镜视频'}],
            is_video=True,
            has_initial_frame=True,
        )
        self.assertIn('depth_or_whitebox', declared_wb['declared_roles'])
        self.assertNotIn('depth_or_3d_whitebox_video', {s['asset_type'] for s in declared_wb['recommended_supplements']})
        self.assertEqual(declared_wb['ref_count'], 3)
        self.assertTrue('僵硬' in declared_wb['policy_note'] and ('表情' in declared_wb['policy_note'] or '面部' in declared_wb['policy_note']), declared_wb['policy_note'])

        # 6. Anime director_brief questions/scaffold surface gaze-first expression and pacing discipline
        brief = prompt_direction.director_brief(
            '日漫雨巷追逐格挡并跨世界转场至黑白漫画街',
            model='happywan',
            genre='theatrical_anime',
            medium='2d_anime',
            is_video=True,
        )
        q_blob = ' '.join(
            (q.get('question') or str(q)) if isinstance(q, dict) else str(q)
            for q in (brief.get('director_questions') or [])
        )
        s_blob = ' '.join(
            str(s) for s in (brief.get('writing_scaffold') or [])
        )
        self.assertTrue('眼神' in q_blob or '眼神' in s_blob, (q_blob, s_blob))
        self.assertTrue('遮挡' in q_blob or '看清' in q_blob or '露出' in q_blob or '眉眼' in s_blob, (q_blob, s_blob))


class KnowledgeCoverageTests(unittest.TestCase):
    def test_truncated_guides_missing_core_topic_must_report_needs_review(self):
        truncated_kr = {
            'retrieval_status': 'ok',
            'review_status': 'ready_for_human_review',
            'insufficient_context': False,
            'active_topics': ['camera_blocking_oner', 'lighting_atmosphere', 'action_kinetics'],
            'required_topics': ['camera_blocking_oner', 'lighting_atmosphere', 'action_kinetics', 'dialogue_performance'],
            'primary_guides': [
                {
                    'guide': 'reference/storyboard-blocking-camera',
                    'section': '四、空间场面调度',
                    'line': 120,
                    'why': '运镜调度、空间轴线与一镜到底',
                },
                {
                    'guide': 'reference/cinematography-lighting-filters',
                    'section': '主光与色温',
                    'line': 40,
                    'why': '光影布光、色温与材质反光',
                },
            ],
            'supporting_excerpts': [],
            'warnings': [],
        }
        cov = prompt_direction.check_knowledge_coverage(truncated_kr)
        self.assertEqual(cov['status'], 'needs_review')
        self.assertTrue(cov['human_review_required'])
        self.assertFalse(cov['degraded'])
        # Never truncated to top 2!
        self.assertEqual(
            cov['required_topics'],
            ['camera_blocking_oner', 'lighting_atmosphere', 'action_kinetics', 'dialogue_performance'],
        )
        # Wrong section of storyboard-blocking-camera must NOT falsely cover action_kinetics
        self.assertIn('action_kinetics', cov['uncovered_topics'])
        self.assertIn('dialogue_performance', cov['uncovered_topics'])
        self.assertIn('camera_blocking_oner', cov['covered_topics'])
        self.assertIn('lighting_atmosphere', cov['covered_topics'])
        self.assertEqual(len(cov['per_topic_tasks']), 4)

    def test_degraded_or_missing_knowledge_review_reports_needs_review(self):
        degraded_kr = {
            'retrieval_status': 'degraded',
            'review_status': 'needs_review',
            'insufficient_context': False,
            'active_topics': ['action_kinetics'],
            'primary_guides': [],
            'supporting_excerpts': [],
            'warnings': [],
        }
        cov_deg = prompt_direction.check_knowledge_coverage(degraded_kr)
        self.assertTrue(cov_deg['degraded'])
        self.assertEqual(cov_deg['status'], 'needs_review')
        self.assertTrue(cov_deg['human_review_required'])
        self.assertEqual(cov_deg['uncovered_topics'], ['action_kinetics'])

        cov_none = prompt_direction.check_knowledge_coverage(None, brief_topics=['suspense_thriller'])
        self.assertTrue(cov_none['degraded'])
        self.assertEqual(cov_none['status'], 'needs_review')
        self.assertEqual(cov_none['uncovered_topics'], ['suspense_thriller'])
        self.assertTrue(cov_none['human_review_required'])

    def test_fully_covered_knowledge_review_is_ready_for_agent_review(self):
        full_kr = {
            'retrieval_status': 'ok',
            'review_status': 'ready_for_human_review',
            'insufficient_context': False,
            'active_topics': ['action_kinetics', 'lighting_atmosphere'],
            'primary_guides': [
                {
                    'guide': 'reference/storyboard-blocking-camera',
                    'section': '五、动作预演',
                    'line': 200,
                    'why': '动作动力学与追逐打击感',
                },
                {
                    'guide': 'reference/cinematography-lighting-filters',
                    'section': '光影布光',
                    'line': 20,
                    'why': '光影布光、色温与材质反光',
                },
            ],
            'supporting_excerpts': [],
            'warnings': [],
            'libtv_recommendations': {'execution_status': 'recommended_only'},
        }
        cov = prompt_direction.check_knowledge_coverage(full_kr)
        self.assertEqual(cov['status'], 'ready_for_agent_review')
        self.assertTrue(cov['human_review_required'])
        self.assertFalse(cov['degraded'])
        self.assertEqual(cov['uncovered_topics'], [])
        self.assertEqual(cov['covered_topics'], ['action_kinetics', 'lighting_atmosphere'])
        self.assertEqual(cov['libtv_execution_status'], 'recommended_only')


if __name__ == '__main__':
    unittest.main()
