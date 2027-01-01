"""Unit tests for cross-genre automatic knowledge routing, action kinetics, and default entry-point wiring."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

from openedit_engine import api  # noqa: E402
import canvas_store  # noqa: E402
import gflow  # noqa: E402
import knowledge_router  # noqa: E402
import media_providers  # noqa: E402
import prompt_craft  # noqa: E402
import prompt_guard  # noqa: E402
import style_profiles  # noqa: E402


A1_SAMPLE_PROMPT = (
    '高工艺日系剧场版二维动画无缝跨画风转高对比美式波普漫画，单镜到底连续运动（锁定24mm广角定焦）。'
    '【19秒单镜主轨与分秒动作因果】'
    '0–3.5s：24mm广角定焦离湿石板仅5cm贴地匀速前推，顺着砖缝中的朱红湿漆追至阿岚黑厚底靴跟，'
    '2.2s触靴瞬间沿小腿急升至她右后斜方1.1m锁骨高度，她右手扣紧宽扁红漆刷，右后肩稳占画幅右1/3。'
    '3.5–7s：巷尾清脆枪响，阿岚猛然沿巷中轴向前起跑；机位故意滞后0.3s再猛追钻回右后背，'
    '她右手反抽木柄刷格开呼啸墨弹迸出细火星，左靴狠蹬前进左侧铁皮雨棚借弹力跃起，蹬棚瞬间机位轻震上弹微倾2°后回正。'
    '7–10s：她在巷道两侧错落雨棚间连续Z字弹跃，机位坚持沿巷中轴匀速前压配合35°甩摇紧咬动作，'
    '9.5–9.7s她压低肩背钻过低矮生锈铁梁。'
    '10–12.5s：机位保持前压动量沿阿岚右侧走一段平滑右弧半圈绕至她正前倒退跟拍。'
    '【声音与画面约束】纯现场环境音（无背景音乐），无对白，洁净无字无字幕画面。'
)

A1_FIXED_ACTION_PROMPT = (
    '高工艺日系剧场版二维动画，单镜连续追逐。'
    '0–1s：开场半截动作已处于全速逃亡，黑色墨刺贴脸钉穿身侧砖墙，碎砖迎面炸开，阿岚猛然缩肩偏头，支撑腿屈膝压低重心急刹，鞋底横向打滑撕开积水。'
    '1–2.5s：第二道墨刺封死前路，她转胯拧腰甩动宽扁红漆刷正面截击，接触瞬间手腕反震发麻、虎口微开，红漆与黑墨向相反方向飞溅。'
    '2.5–4.5s：她借反作用力回拉蓄力，左靴猛砸铁皮雨棚，铁皮瞬间凹陷下压再猛烈回弹，腿部爆发伸直将身体弹射出去，短发与朱红衣摆滞后甩动，摄影机被甩在身后短暂滞后再急追过冲回拉。'
    '4.5–5s：她落地屈膝缓冲踉跄半步撑墙稳住喘息，身后铁棚被墨刺撕穿，纯现场雨声、铁皮凹陷闷响、靴底打滑与急促喘息（无背景音乐），无对白，洁净无字画面。'
)


class KnowledgeRoutingTests(unittest.TestCase):
    def _assert_guides_verified(self, review):
        self.assertIsInstance(review, dict)
        guides = list(review.get('primary_guides') or []) + list(review.get('supporting_excerpts') or [])
        self.assertTrue(guides, review)
        for item in guides:
            gname = item['guide']
            self.assertIn(gname, api._GUIDES, item)
            lines = api.read_guide(gname).splitlines()
            line_no = int(item['line'])
            self.assertGreaterEqual(line_no, 1, item)
            self.assertLessEqual(line_no, len(lines), item)
            self.assertTrue(item.get('section'), item)
            self.assertTrue(item.get('excerpt'), item)
            self.assertNotIn('maintenance', gname)

    def test_action_chain_and_subtype_union(self):
        self.assertEqual(len(knowledge_router.ACTION_KINETIC_CHAIN_11), 11)
        kr = knowledge_router.route_knowledge(
            prompt='雨巷一镜到底追逐，阿岚挥刷格开墨弹并狠蹬雨棚跃起。',
            medium='2d_anime',
            stage='prompt',
        )
        ring_ids = {r['id'] for r in kr.get('action_kinetic_chain') or []}
        self.assertIn('impact_contact_point', ring_ids)
        self.assertIn('sequential_drive', ring_ids)
        self.assertEqual(kr['libtv_recommendations']['primary_query'], '打斗')
        self.assertIn('一镜到底', kr['libtv_recommendations']['complementary_queries'])

        pure_chase = knowledge_router.route_knowledge(
            brief='城市屋顶高速追逐跑酷，翻越通风管道跨越天台。',
            stage='storyboard',
        )
        self.assertEqual(pure_chase['libtv_recommendations']['primary_query'], '追逐')

    def test_all_genres_profiles_roles_and_playbooks_covered(self):
        all_genres = list(prompt_craft.GENRE_WORKFLOW_MATRIX) + list(prompt_craft._EXTRA_GENRE_WORKFLOW_PROFILES)
        for g in all_genres:
            with self.subTest(genre=g):
                res = knowledge_router.route_knowledge(genre=g, stage='storyboard')
                self.assertEqual(res['retrieval_status'], 'ok')
                self.assertTrue(res['active_topics'], g)
                self.assertLessEqual(len(res['primary_guides']), 2)
                self._assert_guides_verified(res)
                self.assertTrue(res['directives'], g)
                self.assertTrue(res['review_questions'], g)
                self.assertTrue(res['human_review_required'])

        for prof in style_profiles.STYLE_PROFILES:
            with self.subTest(style_profile=prof):
                res = knowledge_router.route_knowledge(style_profile=prof, stage='edit')
                self.assertTrue(res['active_topics'], prof)
                self._assert_guides_verified(res)

        for role in prompt_craft.SHOT_ROLES:
            with self.subTest(shot_role=role):
                res = knowledge_router.route_knowledge(shot_role=role, stage='prompt')
                self.assertTrue(res['active_topics'], role)
                self._assert_guides_verified(res)

        playbooks = (
            'mystery_thriller', 'action', 'romance', 'comedy', 'horror',
            'crime', 'sci_fi_fantasy', 'wuxia_martial', 'tabletop_commercial', 'music_video',
        )
        for slug in playbooks:
            with self.subTest(playbook=slug):
                res = knowledge_router.route_knowledge(brief=f'测试题材 {slug}', stage='script')
                self.assertTrue(res['active_topics'], slug)
                self._assert_guides_verified(res)

    def test_no_cross_genre_bleeding_and_accurate_template_selection(self):
        # 1. Quiet theatrical anime must NOT get action_physics_choreography or dialogue_performance
        quiet_anime = prompt_craft.recommend_workflow('theatrical_anime', brief='少女坐在房间里安静翻书，无对白')
        card_qa = quiet_anime['action_card']
        self.assertEqual(card_qa['prompt_blueprint']['recommended_template'], 'drama_script_supervisor')
        self.assertNotIn('action_kinetics', quiet_anime['knowledge_review']['active_topics'])
        self.assertNotIn('dialogue_performance', quiet_anime['knowledge_review']['active_topics'])
        self.assertFalse(any('打戏四铁律' in r for r in card_qa['rules']), card_qa['rules'])

        # 2. Silent short drama must NOT get dialogue_performance, and camera guide must NOT point to wuxia combat
        silent_drama = prompt_craft.recommend_workflow('short_drama', brief='无对白，少女站在窗前独自等待')
        self.assertNotIn('dialogue_performance', silent_drama['knowledge_review']['active_topics'])
        for g in silent_drama['knowledge_review']['primary_guides']:
            self.assertNotIn('武侠打斗', g['section'], g)

        # 3. Automotive brand must NOT bleed into fashion_luxury_texture or product_hardware_3c
        auto = prompt_craft.recommend_workflow('automotive_brand', brief='汽车广告，贴地跟拍车身')
        auto_topics = auto['knowledge_review']['active_topics']
        self.assertIn('automotive_motion', auto_topics)
        self.assertNotIn('fashion_luxury_texture', auto_topics)
        self.assertNotIn('product_hardware_3c', auto_topics)

        # 4. Pure math explainer under explainer_mv_trailer must NOT bleed into music_video_trailer
        math_exp = prompt_craft.recommend_workflow('explainer_mv_trailer', brief='数学科普讲解勾股定理，公式动画')
        exp_topics = math_exp['knowledge_review']['active_topics']
        self.assertIn('explainer_knowledge', exp_topics)
        self.assertNotIn('music_video_trailer', exp_topics)

        # 5. Mixed media must NOT bleed into explainer_knowledge or captions_motion_gfx, and checks physical contact
        mm = prompt_craft.recommend_workflow('mixed_media', brief='人把手伸进海报，抓住相纸里的杯子')
        mm_topics = mm['knowledge_review']['active_topics']
        self.assertIn('mixed_media_interaction', mm_topics)
        self.assertNotIn('explainer_knowledge', mm_topics)
        self.assertNotIn('captions_motion_gfx', mm_topics)
        self.assertTrue(any('Mixed-media contact warning' in w for w in mm['knowledge_review']['warnings']), mm['knowledge_review'])
        mm_fixed = prompt_craft.recommend_workflow('mixed_media', brief='人把手伸进海报，指腹紧握相纸里的杯子并投下清晰接触阴影与纸面轻微形变')
        self.assertFalse(any('Mixed-media contact warning' in w for w in mm_fixed['knowledge_review']['warnings']))

        # 6. Stage-specific supporting guides differentiate script vs review
        sc = knowledge_router.route_knowledge(brief='两人深夜对坐谈判', stage='script')
        rv = knowledge_router.route_knowledge(brief='两人深夜对坐谈判', stage='review')
        sc_guides = {g['guide'] for g in sc['primary_guides'] + sc['supporting_excerpts']}
        rv_guides = {g['guide'] for g in rv['primary_guides'] + rv['supporting_excerpts']}
        self.assertIn('reference/screenwriting-craft', sc_guides)
        self.assertIn('reference/creative-review', rv_guides)

    def test_a1_original_and_short_chase_surface_action_gaps_without_genre(self):
        # 1. Full A1 original prompt without --genre
        res = prompt_craft.cmd_lint(type('Args', (), {
            'prompt': A1_SAMPLE_PROMPT,
            'model': 'seedance-2.6',
            'medium': '2d_anime',
            'is_video': True,
            'duration': 19.0,
            'ref': [f'{i}.jpg' for i in range(1, 7)],
        })())
        kr = res['knowledge_review']
        self.assertIn('action_kinetics', kr['active_topics'])
        self.assertEqual(kr['review_status'], 'needs_review')
        self.assertTrue(kr['human_review_required'])
        self._assert_guides_verified(kr)
        joined = '\n'.join(res['warnings'])
        self.assertIn('3.5', joined, res['warnings'])
        self.assertTrue(any('anticipation' in w.lower() for w in res['warnings']), res['warnings'])
        self.assertTrue(any('reaction' in w.lower() for w in res['warnings']), res['warnings'])
        self.assertTrue(any('uniform' in w.lower() or '匀速' in w for w in res['warnings']), res['warnings'])

        # 2. Route --brief with concrete A1 summary also checks observable gaps
        brief_rt = prompt_craft.recommend_workflow(None, brief=A1_SAMPLE_PROMPT, stage='storyboard')
        self.assertTrue(brief_rt['knowledge_review']['warnings'], brief_rt)

        # 3. Short chase prompt without --genre
        short_res = prompt_craft.cmd_lint(type('Args', (), {
            'prompt': '日漫雨巷一镜到底，阿岚追逐中挥刷格开墨弹，蹬雨棚飞跃。',
            'model': 'seedance-2.6',
            'medium': '2d_anime',
            'is_video': True,
        })())
        self.assertIn('action_kinetics', short_res['knowledge_review']['active_topics'])
        self.assertTrue(short_res['warnings'], short_res)

        # 4. Fixed high-kinetic chase prompt clears observable action gap warnings
        fixed_res = knowledge_router.route_knowledge(
            prompt=A1_FIXED_ACTION_PROMPT, medium='2d_anime', duration=5.0, stage='prompt',
        )
        self.assertIn('action_kinetics', fixed_res['active_topics'])
        self.assertEqual(fixed_res['warnings'], [], fixed_res['warnings'])
        self.assertTrue(fixed_res['human_review_required'])

    def test_negative_guards_spoken_dialogue_and_title_isolation(self):
        # Quiet 2D anime scene
        quiet = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            medium='2d_anime',
            prompt='雨后教室窗边，少女安静翻书抬头望向雨滴，无打斗，无对白，无背景音乐，无字幕。',
            stage='prompt',
        )
        self.assertNotIn('action_kinetics', quiet['active_topics'], quiet)
        self.assertNotIn('dialogue_performance', quiet['active_topics'], quiet)
        self.assertNotIn('captions_motion_gfx', quiet['active_topics'], quiet)

        # Commercial tabletop slow-motion
        tabletop = knowledge_router.route_knowledge(
            genre='beauty_cosmetics',
            prompt='120fps 高速升格微距，精华液滴落玻璃面飞溅慢动作，接触阴影与表面张力清晰可见，产品瓶身反光通透。',
            stage='prompt',
        )
        self.assertNotIn('action_kinetics', tabletop['active_topics'], tabletop)
        self.assertEqual(tabletop['warnings'], [], tabletop['warnings'])

        # Negation + camera-only + live-action meta + static portrait reference must NOT trigger action kinetics
        neg_cam = knowledge_router.route_knowledge(
            prompt='live action, camera tracking action, Action: 禁止打斗，静态持枪设定图，镜头追随人物慢走穿过走廊，摄影机轻微震动，无字幕，无对白。',
            stage='prompt',
        )
        self.assertNotIn('action_kinetics', neg_cam['active_topics'], neg_cam)
        self.assertNotIn('captions_motion_gfx', neg_cam['active_topics'], neg_cam)

        # Shot title + spoken dialogue mentioning "追逐" must NOT trigger action_kinetics; structured dialogue triggers dialogue_performance
        shot_only = knowledge_router.route_knowledge(
            shots=[{'id': 'Q1', 'title': '绝命追逐', 'subject': '咖啡馆窗边男子', 'dialogue': '你来了，别再追逐旧梦了。'}],
            stage='storyboard',
        )
        self.assertNotIn('action_kinetics', shot_only['active_topics'], shot_only)
        self.assertIn('dialogue_performance', shot_only['active_topics'], shot_only)

        # Deliberate slow-burn preference exempts opening-delay warning
        slow_burn = knowledge_router.route_knowledge(
            prompt=(
                '刻意慢热铺垫。0–3.5s：两人雨夜对峙屏息。'
                '3.5–7s：追逐爆发，支撑腿屈膝压低重心猛蹬铁棚，铁皮凹陷回弹，手腕反震发麻，衣摆滞后甩动，落地打滑喘息。'
            ),
            duration=7.0,
            stage='prompt',
        )
        self.assertFalse(any('3.5' in w or 'opening-delay' in w.lower() for w in slow_burn['warnings']), slow_burn['warnings'])

    def test_multi_shot_batch_single_routing_and_non_action_gaps(self):
        shots = [
            {'id': 'S1', 'duration': 5, 'action': '巷内追逐蹬雨棚跃起格开墨弹', 'prompt': '雨巷追逐中阿岚挥刷格开墨弹蹬雨棚飞跃。'},
            {'id': 'S2', 'duration': 6, 'dialogue': '两人争执：“你到底藏了什么？”', 'prompt': '室内两人对坐对话，甲说“你到底藏了什么？”乙在画面中。'},
            {'id': 'S3', 'duration': 4, 'shot_role': 'product_action', 'prompt': '3C 耳机产品功能演示展示降噪卖点。'},
            {'id': 'S4', 'duration': 5, 'action': '纪录片采访穿插历史档案与情景重演', 'prompt': '纪录片访谈穿插1988年历史档案影像与演员情景重演还原当时现场。'},
        ]
        # Verify compile_storyboard routes ONCE for the whole board and never duplicates full knowledge_review per shot
        with patch.object(knowledge_router, 'route_knowledge', wraps=knowledge_router.route_knowledge) as spy:
            compiled = prompt_craft.compile_storyboard(shots, defaults={'model': 'seedance-2.6'}, genre='short_drama')
            self.assertEqual(spy.call_count, 1, f'Expected 1 batch route_knowledge call, got {spy.call_count}')
        for sh in compiled['shots']:
            self.assertNotIn('knowledge_review', sh)
        by_shot = {item['id']: item for item in compiled['knowledge_review']['shot_reviews']}
        self.assertIn('action_kinetics', by_shot['S1']['topics'])
        self.assertIn('dialogue_performance', by_shot['S2']['topics'])
        self.assertIn('product_hardware_3c', by_shot['S3']['topics'])
        self.assertIn('documentary_interview', by_shot['S4']['topics'])
        self.assertTrue(by_shot['S1']['directives'])
        self.assertNotIn('primary_guides', by_shot['S1'])

        # Non-action gap detection + fix verification
        dlg_bad = knowledge_router.route_knowledge(prompt='两人室内对话，甲开口质问“你为什么不说”，乙坐着。', stage='prompt')
        self.assertTrue(any('Dialogue reaction' in w for w in dlg_bad['warnings']), dlg_bad)
        dlg_ok = knowledge_router.route_knowledge(
            prompt='两人室内对话，只有甲开口产生口型，乙保持自然闭口，听见关键词后停顿0.5秒视线微转微微点头回应。',
            stage='prompt',
        )
        self.assertEqual(dlg_ok['warnings'], [], dlg_ok['warnings'])

        prod_bad = knowledge_router.route_knowledge(genre='hardware_3c', prompt='3C 智能手表产品演示，展示屏幕与卖点功能。', stage='prompt')
        self.assertTrue(any('Product demo' in w for w in prod_bad['warnings']), prod_bad)
        prod_ok = knowledge_router.route_knowledge(
            genre='hardware_3c',
            prompt='3C 智能手表稳放深灰石材桌面带清晰接触阴影，手指轻触表冠后屏幕状态由锁屏瞬间点亮并切入心率曲线，呈现可见使用结果。',
            stage='prompt',
        )
        self.assertEqual(prod_ok['warnings'], [], prod_ok['warnings'])

        doc_bad = knowledge_router.route_knowledge(
            style_profile='documentary',
            prompt='纪录片访谈穿插1988年历史档案影像与演员情景重演还原当时现场。',
            stage='prompt',
        )
        self.assertTrue(any('Documentary archive' in w for w in doc_bad['warnings']), doc_bad)
        doc_ok = knowledge_router.route_knowledge(
            style_profile='documentary',
            prompt='纪录片访谈严格将1988年历史档案影像与情景重演视觉分离，并在重演段落显式标注“情景重演”，不冒充史料。',
            stage='prompt',
        )
        self.assertEqual(doc_ok['warnings'], [], doc_ok['warnings'])

        exp_bad = knowledge_router.route_knowledge(
            genre='ecommerce_ugc',
            prompt='科普口播讲解为什么降噪算法原理能提升清晰度并给出结论。',
            stage='prompt',
        )
        self.assertTrue(any('Explainer visual-evidence' in w for w in exp_bad['warnings']), exp_bad)
        exp_ok = knowledge_router.route_knowledge(
            genre='ecommerce_ugc',
            prompt='科普口播讲解降噪算法原理，同步切入波形示意图与实测前后对比实验演示作为可见画面证据。',
            stage='prompt',
        )
        self.assertEqual(exp_ok['warnings'], [], exp_ok['warnings'])

    def test_isolated_dynamic_bm25_discovery_cache_invalidation_and_degradation(self):
        # Use isolated TemporaryDirectory + patched api.RUNTIME / api._GUIDES (never writes to source runtime)
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            ref_dir = rt / 'references'
            ref_dir.mkdir(parents=True)
            fixture = ref_dir / 'fixture.md'
            guide_key = 'reference/underwater_ballet_fixture'
            fixture.write_text(
                '# 水下芭蕾运动力学指南\n\n## 水下浮力控制与气泡节奏\n\n'
                '拍摄水下芭蕾时须先交代脚踝压水支撑与浮力平衡，气泡拖尾晚于肢体伸展形成阻力感。\n',
                encoding='utf-8',
            )
            with patch.object(api, 'RUNTIME', rt), patch.dict(api._GUIDES, {guide_key: 'references/fixture.md'}, clear=True):
                res1 = knowledge_router.route_knowledge(
                    brief='我要拍一段水下芭蕾，重点表现浮力控制和气泡节奏阻力感',
                    stage='storyboard',
                )
                self.assertEqual(res1['retrieval_status'], 'ok')
                self.assertEqual(res1['primary_guides'][0]['guide'], guide_key, res1)

                # Mutate the same file (changing content & length) and confirm corpus cache invalidates cleanly
                fixture.write_text(
                    '# 极地冰潜光影手册\n\n## 冰层折射与寒雾层次\n\n'
                    '冰洞水下摄影须利用冰裂隙透射蓝青顶光与上升冰晶气泡形成纵深层次。\n',
                    encoding='utf-8',
                )
                res2 = knowledge_router.route_knowledge(
                    brief='极地冰潜冰裂隙蓝青顶光与冰晶气泡纵深',
                    stage='storyboard',
                )
                self.assertEqual(res2['primary_guides'][0]['guide'], guide_key, res2)
                self.assertIn('冰层折射', res2['primary_guides'][0]['section'])

            # Empty corpus triggers explicit degraded status
            with patch.object(api, 'RUNTIME', rt), patch.dict(api._GUIDES, {}, clear=True):
                empty_deg = knowledge_router.route_knowledge(brief='雨巷追逐', stage='prompt')
                self.assertEqual(empty_deg['retrieval_status'], 'degraded')
                self.assertEqual(empty_deg['retrieval_error'], 'empty_corpus')

        # Exception during retrieval degrades cleanly without leaking paths or prompt text
        with patch.object(api, '_get_knowledge_corpus', side_effect=RuntimeError('secret /var/private/path')):
            deg = knowledge_router.route_knowledge(brief='雨巷追逐踩踏跃起', stage='prompt')
            self.assertEqual(deg['retrieval_status'], 'degraded')
            self.assertEqual(deg['retrieval_error'], 'RuntimeError')
            self.assertNotIn('/var/private', str(deg))

    def test_wired_across_route_compile_paper_edit_preflight_canvas_gflow_and_audit(self):
        # 1. Brief-only route + validation
        brief_only = prompt_craft.recommend_workflow(None, brief='雨巷追逐一镜到底，挥刷格开墨弹蹬雨棚跃起', stage='storyboard')
        self.assertIsNone(brief_only['genre'])
        self.assertIsNone(brief_only['workflow_mode'])
        self.assertIn('action_kinetics', brief_only['knowledge_review']['active_topics'])
        self.assertEqual(brief_only['libtv_recommendations']['execution_status'], 'recommended_only')
        with self.assertRaises(ValueError):
            prompt_craft.recommend_workflow(None, brief='')
        with self.assertRaises(ValueError):
            prompt_craft.recommend_workflow('not_a_real_genre')

        # 2. Single-shot compile + paper_edit
        single = prompt_craft.compile_shot_prompt({
            'model': 'seedance-2.6', 'medium': '2d_anime', 'camera_move': 'tracking_follow',
            'subject': '阿岚', 'action': '追逐中挥刷格开墨弹并蹬雨棚飞跃', 'environment': '雨夜窄巷',
        })
        self.assertIn('knowledge_review', single)
        self.assertIn('action_kinetics', single['knowledge_review']['active_topics'])

        pe = prompt_craft.scaffold_paper_edit([
            {'id': 'S1', 'duration': 5, 'scale': 'ms', 'action': '雨巷追逐蹬雨棚跃起'},
        ], genre='theatrical_anime')
        self.assertIn('knowledge_review', pe)

        # 3. lint_generation_blockers & media_providers.generation_preflight
        blk = prompt_guard.lint_generation_blockers(
            '日漫雨巷追逐，阿岚挥刷格开墨弹蹬雨棚飞跃，无背景音乐。', is_video=True, model='seedance-2.6',
        )
        self.assertEqual(blk['blockers'], [])
        self.assertIn('knowledge_review', blk)
        self.assertTrue(blk['warnings'])

        offering = {
            'offering_key': 'orbis/seedance-2.6', 'model_id': 'seedance-2.6',
            'invocation_id': 'seedance-2.6', 'protocol': 'openai-video',
            'endpoint': '/v1/tasks', 'pricing': {'unit': 'second', 'amount': 0.21, 'currency': 'CNY'},
        }
        pf = media_providers.generation_preflight(
            offering, kind='video',
            prompt='日漫雨巷追逐，阿岚挥刷格开墨弹蹬雨棚飞跃，无背景音乐。',
            params={'duration': 5}, dry_run=True, idempotency_key='dry-test',
        )
        self.assertIn('knowledge_review', pf['prompt_guard'])

        # 4. gflow lint accepts mixed_media & surfaces knowledge_review
        gf = gflow.cmd_lint(type('Args', (), {
            'prompt': '人把手伸进海报，抓住相纸里的杯子。',
            'is_video': True, 'ref': [], 'strict_richness': False, 'genre': 'mixed_media',
        })())
        self.assertIn('knowledge_review', gf)
        self.assertIn('mixed_media_interaction', gf['knowledge_review']['active_topics'])

        # 5. style_profiles, canvas import/dry_run/panel_action quote, and audit_project
        ac = style_profiles.profile_action_card('theatrical_anime')
        self.assertIn('knowledge_review', ac)

        with tempfile.TemporaryDirectory() as tmp:
            eng_dir = Path(tmp) / 'eng'
            eng_dir.mkdir()
            fake_prov = {
                'id': 'mockp', 'name': 'MockP', 'kind': 'wuwu',
                'base_url': 'https://example.com', 'protocol': 'wuwu-videos',
                'download_auth': 'always', 'api_key': 'k-test',
            }
            fake_model = {'id': 'seedance-2.6', 'modality': 'video'}
            fake_offering = {
                'offering_key': 'mockp/seedance-2.6', 'model_id': 'seedance-2.6',
                'invocation_id': 'seedance-2.6', 'protocol': 'wuwu-videos',
                'capabilities': ['text-to-video'], 'durations': {'min': 4, 'max': 15},
                'resolutions': ['720p'], 'aspects': ['16:9'],
                'pricing': {'unit': 'second', 'amount': 0.21, 'currency': 'CNY'},
            }
            canvas_store.create_project('测试项目', project_id='kr-proj', genre='theatrical_anime', engine_dir=eng_dir)
            shots_file = Path(tmp) / 'board.json'
            shots_file.write_text(json.dumps({
                'genre': 'theatrical_anime',
                'shots': [{
                    'id': 's1', 'duration': 5,
                    'prompt': '日漫雨巷追逐，阿岚挥刷格开墨弹蹬雨棚飞跃，无背景音乐。',
                }],
            }, ensure_ascii=False), encoding='utf-8')
            imp_res = canvas_store.import_storyboard('kr-proj', shots_file, engine_dir=eng_dir)
            self.assertIn('knowledge_review', imp_res)
            with patch.object(canvas_store.media_providers, 'resolve_model_offering', return_value=(fake_prov, fake_model, fake_offering)):
                dry_canvas = canvas_store.generate_to_canvas(
                    'kr-proj', 's1', provider_id='mockp', model_id='seedance-2.6',
                    from_shot=True, duration=5, dry_run=True, engine_dir=eng_dir,
                )
                self.assertIn('knowledge_review', dry_canvas['prompt_guard'])
                self.assertIn('action_kinetics', dry_canvas['prompt_guard']['knowledge_review']['active_topics'])
                q_res = canvas_store.panel_action(
                    {
                        'project': 'kr-proj', 'action': 'quote',
                        'expected_revision': imp_res['revision'],
                        'id': 's1', 'provider': 'mockp', 'model': 'seedance-2.6', 'refs': [],
                    },
                    engine_dir=eng_dir,
                )
                self.assertIn('knowledge_review', q_res)
                self.assertTrue(q_res['warnings'])

            # Audit recovers topics from plan clip notes (including knowledge_topics tags), never media filename
            from PIL import Image
            dummy_img = Path(tmp) / 'chase_fight_filename_ignored.png'
            Image.new('RGB', (320, 180), (20, 30, 40)).save(dummy_img)
            plan_path = Path(tmp) / 'plan.json'
            out_dir = Path(tmp) / 'audit_out'
            plan_doc = {
                'schema_version': 2,
                'name': '静谧回顾',
                'style_profile': 'theatrical_anime',
                'canvas': {'width': 1280, 'height': 720, 'fps': 24},
                'layer_order': ['video'],
                'clips': [{
                    'path': str(dummy_img),
                    'track': 'video', 'start': 0.0, 'duration': 4.0, 'source_in': 0.0,
                    'notes': ['knowledge_topics = action_kinetics mixed_media_interaction'],
                }],
                'audio': [],
            }
            plan_path.write_text(json.dumps(plan_doc, ensure_ascii=False), encoding='utf-8')
            proc = subprocess.run(
                [sys.executable, '-I', '-m', 'openedit_engine', 'audit', '--plan', str(plan_path), '--out', str(out_dir)],
                cwd=tmp, capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, f'{proc.stdout[:600]}\n{proc.stderr}')
            aud = json.loads(proc.stdout)
            self.assertIn('knowledge_review', aud)
            self.assertTrue(aud['knowledge_review']['human_review_required'])
            self.assertIn('action_kinetics', aud['knowledge_review']['active_topics'])

        # 6. CLI & MCP schema alignment + planning.md byte budget
        self.assertLessEqual(len(api.read_guide('planning').encode('utf-8')), 18000)
        route_schema = api.OPERATION_SCHEMAS['prompt-craft']['subcommands']['route']
        self.assertIn('brief', route_schema)
        self.assertIn('stage', route_schema)
        self.assertFalse(route_schema['genre'].get('required', False))
        self.assertIn('mixed_media', route_schema['genre']['choices'])
        lint_schema = api.OPERATION_SCHEMAS['prompt-craft']['subcommands']['lint']
        self.assertIn('seedance-2.6', lint_schema['model']['choices'])

        # 7. Real CLI brief-only route works end-to-end
        proc_cli = subprocess.run(
            [sys.executable, '-I', '-m', 'openedit_engine', 'prompt-craft', 'route',
             '--brief', '日漫雨巷一镜到底追逐，挥刷格开墨弹并蹬雨棚跃起', '--stage', 'storyboard'],
            cwd=str(root), capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc_cli.returncode, 0, f'{proc_cli.stdout[:600]}\n{proc_cli.stderr}')
        cli_out = json.loads(proc_cli.stdout)
        self.assertIsNone(cli_out['genre'])
        self.assertIn('action_kinetics', cli_out['knowledge_review']['active_topics'])
        self.assertIn('required_topics', cli_out['knowledge_review'])
        self.assertIn('coverage', cli_out['knowledge_review'])

    def test_compound_genre_coverage_completeness_and_single_runner_guard(self):
        # Compound sci-fi + action + commercial brief must retain ALL required topics and flag uncovered ones
        brief = (
            '科幻机甲城市雨夜动作商业广告：主角持新品科技能量饮品罐高速追逐格挡激光、反震滑退，'
            '特写镜头拉近展示核心产品卖点、品牌主视觉与冰雾凝珠质感，同步强调悬疑追击节奏、冷暖光影与一镜到底跟拍'
        )
        kr = knowledge_router.route_knowledge(brief=brief, stage='storyboard')
        self.assertIn('required_topics', kr)
        self.assertIn('coverage', kr)
        req = set(kr['required_topics'])
        self.assertTrue({'scifi_fantasy', 'action_kinetics'}.issubset(req), req)
        self.assertTrue(bool(req & {'commercial_showcase', 'tabletop_beauty_food'}), req)
        self.assertGreater(len(kr['required_topics']), 5)
        self.assertTrue(kr['coverage']['truncated_topics'])
        cov = kr['coverage']
        self.assertEqual(cov['required_topics'], kr['required_topics'])
        self.assertTrue(cov['human_review_required'])
        self.assertEqual(cov['status'], 'needs_review')
        self.assertEqual(kr['review_status'], 'needs_review')

        # Single protagonist running must NOT trigger crowd stampede warning; real army retreat STILL triggers
        solo_w = prompt_guard.lint_prompt(
            '雨夜窄巷中阿岚俯身狂奔，首枚墨弹擦过右颊，急刹拧身挥刷格挡',
            is_video=True,
        )
        self.assertFalse(any('Crowd flow direction warning' in w for w in solo_w), solo_w)
        crowd_w = prompt_guard.lint_prompt(
            '敌方大军溃退挤撞狂奔，全军混乱四散',
            is_video=True,
        )
        self.assertTrue(any('Crowd flow direction warning' in w for w in crowd_w), crowd_w)

    def test_anime_workflow_defaults_performance_first_and_preserves_short_drama(self):
        for genre_name in ('theatrical_anime', 'ai_comic_drama'):
            rt = prompt_craft.recommend_workflow(
                genre_name,
                shot_role='complex_vfx',
                brief='少女高速追逐格挡，跨世界切镜转场，无视频参考',
                model='happywan',
                medium='2d_anime',
                is_video=True,
            )
            self.assertEqual(rt['workflow_mode'], 'continuity_first')
            self.assertFalse(rt['same_scene_tail_chain'], genre_name)
            self.assertIsInstance(rt['mode_mix'], dict)
            self.assertTrue(all(isinstance(k, str) and isinstance(v, str) for k, v in rt['mode_mix'].items()))
            self.assertNotIn('%', rt['mode_mix'].get('v2v_motion', ''), rt['mode_mix'])
            self.assertNotIn('@视频', rt['keyframe_policy'])
            self.assertNotIn('优先用白模', ' '.join(rt['anti_stiffness_rules']))
            self.assertNotIn('先出动作白模', rt['shot_role_advice'] or '')
            self.assertNotIn('强制走', rt['workflow_summary'])
            self.assertTrue(
                any(('否定' in r or '废弃' in r) for r in rt['anti_stiffness_rules']),
                rt['anti_stiffness_rules'],
            )
            supp_types = {s['asset_type'] for s in rt['director_brief']['asset_assessment']['recommended_supplements']}
            self.assertNotIn('depth_or_3d_whitebox_video', supp_types)

        # Non-anime short_drama keeps same_scene_tail_chain=True
        sd = prompt_craft.recommend_workflow('short_drama')
        self.assertTrue(sd['same_scene_tail_chain'])

    def test_anime_expression_and_cross_world_transition_observable_gaps(self):
        # 1. Abstract anime performance claim without visible expression -> advisory warning
        expr_bad = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            medium='2d_anime',
            prompt='日漫雨巷中少女格挡黑墨，动作生动、表情丰富有生命力。',
            stage='prompt',
        )
        self.assertTrue(
            any('expression' in w.lower() or 'performance' in w.lower() for w in expr_bad['warnings']),
            expr_bad['warnings'],
        )

        # Concrete gaze-first readable expression -> no expression warning
        expr_ok = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            medium='2d_anime',
            prompt='侧近景露出眉眼，少女听见破空声先偏眼锁敌、压眉咬牙，屈膝支撑发力格挡后手腕回弹、短发滞后甩动。',
            stage='prompt',
        )
        self.assertFalse(
            any('expression' in w.lower() or 'performance' in w.lower() for w in expr_ok['warnings']),
            expr_ok['warnings'],
        )

        # Landscape / back view / product / camera-only must NOT false-positive expression warning
        for safe_prompt, safe_genre in (
            ('雨夜空巷无人空景，积水倒映霓虹招牌，镜头缓慢前移。', 'theatrical_anime'),
            ('远景大背影穿过长街，剪影没入雾气。', 'theatrical_anime'),
            ('纯产品手表微距旋转展示金属倒角与接触阴影。', 'hardware_3c'),
        ):
            safe_res = knowledge_router.route_knowledge(genre=safe_genre, prompt=safe_prompt, stage='prompt')
            self.assertFalse(
                any('expression' in w.lower() or 'performance' in w.lower() for w in safe_res['warnings']),
                (safe_prompt, safe_res['warnings']),
            )

        # 2. Cross-world continuous transition missing concrete mechanism -> warning
        trans_bad = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            prompt='跨世界转场，从赛璐璐雨巷切换到黑白网点漫画街。',
            stage='prompt',
        )
        self.assertIn('mixed_media_interaction', trans_bad['required_topics'])
        self.assertTrue(
            any('transition' in w.lower() or 'cross-world' in w.lower() for w in trans_bad['warnings']),
            trans_bad['warnings'],
        )

        # Full cross-world chain (contact -> enter/break -> reveal -> continuation) -> no transition warning
        trans_ok = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            prompt='跨世界转场，靴底踏中水面，镜头潜入水下，镜面碎裂露出黑白漫画街，她顺势向前冲出且衣发切换网点材质。',
            stage='prompt',
        )
        self.assertFalse(
            any('transition' in w.lower() or 'cross-world' in w.lower() for w in trans_ok['warnings']),
            trans_ok['warnings'],
        )

        # Intentional hard cut / plain cut must NOT trigger cross-world continuous transition warning
        hard_cut = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            prompt='有意硬切：前一秒在雨巷急刹，直接硬切到黑白漫画街全景。',
            stage='prompt',
        )
        self.assertFalse(
            any('transition' in w.lower() or 'cross-world' in w.lower() for w in hard_cut['warnings']),
            hard_cut['warnings'],
        )
        plain_cut = knowledge_router.route_knowledge(
            genre='short_drama',
            prompt='室内对话自然切镜转场至走廊背影。',
            stage='prompt',
        )
        self.assertFalse(
            any('transition' in w.lower() or 'cross-world' in w.lower() for w in plain_cut['warnings']),
            plain_cut['warnings'],
        )

        # 3. Multi-shot per-shot isolation preserves genre context and shot IDs
        multi = knowledge_router.route_knowledge(
            genre='theatrical_anime',
            shots=[
                {'id': 'T1', 'prompt': '少女持刷格挡，表情生动有张力。'},
                {'id': 'T2', 'prompt': '跨世界转场，从日漫雨巷变成波普漫画街。'},
                {'id': 'T3', 'prompt': '雨夜无人空巷积水倒影慢推。'},
            ],
            stage='prompt',
        )
        t1_w = [w for w in multi['warnings'] if w.startswith('T1:')]
        t2_w = [w for w in multi['warnings'] if w.startswith('T2:')]
        t3_w = [w for w in multi['warnings'] if w.startswith('T3:')]
        self.assertTrue(any('expression' in w.lower() or 'performance' in w.lower() for w in t1_w), t1_w)
        self.assertTrue(any('transition' in w.lower() or 'cross-world' in w.lower() for w in t2_w), t2_w)
        self.assertEqual(t3_w, [], t3_w)

    def test_ec_motion_recipe_routing_full_text_negation_catalog_lines_and_negatives(self):
        # 1. All 12 recipes recalled via Chinese alias, source_slug, or recipe ID
        twelve_cases = (
            ('3D 文字拖尾效果', 'perspective_text_echo'),
            ('横向拉丝笔触冲击', 'ink_impact_flash'),
            ('ae-glass-slice-effect 玻璃折射', 'ribbed_glass_refraction'),
            ('加一段卡通转场', 'cartoon_bar_wipe'),
            ('立绘加卡通立绘白边抽帧', 'cutout_jitter_outline'),
            ('ae-time-freeze-trail 动作定格', 'freeze_pose_trail'),
            ('赛璐璐动漫火焰特效', 'anime_flame'),
            ('文字卡片翻转 RGB 描边拖尾', 'rgb_card_flip'),
            ('木偶吊线 文字牵线片头', 'suspended_type_strings'),
            ('pixel_type_converge 像素方块文字汇聚', 'pixel_type_converge'),
            ('流光速度线 冲击波隧道', 'radial_speed_tunnel'),
            ('概念线条 3D 流体雕塑', 'twisted_ring_sculpture'),
        )
        for brief, expected in twelve_cases:
            with self.subTest(brief=brief):
                routed = knowledge_router.route_knowledge(brief=brief, stage='edit')
                self.assertIn(expected, routed.get('executable_recipes') or [], (brief, routed.get('executable_recipes')))
                self.assertLessEqual(len(routed['primary_guides']), 2)
                self._assert_guides_verified(routed)

        # 2. Primary domain priority + multi-intent + exact catalog supporting lines
        combat_multi = knowledge_router.route_knowledge(
            brief='给这段打斗加一个黑白闪冲击帧，再接定格残影拖尾',
            stage='edit',
        )
        self.assertIn('ink_impact_flash', combat_multi['executable_recipes'])
        self.assertIn('freeze_pose_trail', combat_multi['executable_recipes'])
        self.assertLessEqual(len(combat_multi['primary_guides']), 2)
        self.assertEqual(combat_multi['primary_guides'][0]['guide'], 'reference/storyboard-blocking-camera')
        self._assert_guides_verified(combat_multi)
        if 'reference/ec-ae-vfx-catalog' in api._GUIDES:
            cat_supp = [g for g in combat_multi['supporting_excerpts'] if g['guide'] == 'reference/ec-ae-vfx-catalog']
            supp_sections = ' '.join(g['section'] for g in cat_supp)
            self.assertIn('ae-bw-impact-flash', supp_sections, cat_supp)
            self.assertIn('ae-time-freeze-trail', supp_sections, cat_supp)
            for item in cat_supp:
                lines = api.read_guide(item['guide']).splitlines()
                self.assertTrue(lines[item['line'] - 1].strip().startswith(item['excerpt']))

        # 3. Clause-level negation (with pivot termination and full negation)
        neg_pivot = knowledge_router.route_knowledge(
            brief='不要黑白闪，只要定格残影拖尾',
            stage='edit',
        )
        self.assertEqual(neg_pivot['executable_recipes'], ['freeze_pose_trail'])
        self.assertLessEqual(len(neg_pivot['primary_guides']), 2)
        self._assert_guides_verified(neg_pivot)
        if 'reference/ec-ae-vfx-catalog' in api._GUIDES:
            self.assertEqual(neg_pivot['primary_guides'][0]['guide'], 'reference/ec-ae-vfx-catalog')
            self.assertIn('ae-time-freeze-trail', neg_pivot['primary_guides'][0]['section'])
            all_routed_sections = ' '.join(
                g['section'] for g in (neg_pivot['primary_guides'] + neg_pivot['supporting_excerpts'])
            )
            self.assertNotIn('ae-bw-impact-flash', all_routed_sections)

        all_neg = knowledge_router.route_knowledge(
            brief='不要文字拖尾，不用卡通转场',
            stage='edit',
        )
        self.assertEqual(all_neg['executable_recipes'], [])

        # 4. Long brief (>600 chars, beyond 220-char BM25 query cap): middle & tail recalled, head negation respected
        long_brief = (
            '这是一部关于老城历史建筑修复的纪录片，记录匠人修缮木构屋檐，不要文字拖尾。'
            + '镜头缓慢推进穿过安静庭院与木作工坊，保留克制同期声与真实访谈停顿，' * 8
            + '中段转场加入长虹玻璃切片效果衔接档案画面。'
            + '后半段访谈对象回顾四十年街区变迁与手作记忆，注意分离历史档案与当代镜头，' * 8
            + '片尾标题卡使用木偶吊线动画落版。'
        )
        self.assertGreater(len(long_brief), 500)
        long_routed = knowledge_router.route_knowledge(brief=long_brief, stage='edit')
        self.assertIn('ribbed_glass_refraction', long_routed['executable_recipes'])
        self.assertIn('suspended_type_strings', long_routed['executable_recipes'])
        self.assertNotIn('perspective_text_echo', long_routed['executable_recipes'])
        self.assertEqual(long_routed['primary_guides'][0]['guide'], 'reference/styles/documentary')
        self.assertLessEqual(len(long_routed['primary_guides']), 2)
        self._assert_guides_verified(long_routed)

        # 5. Cap executable_recipes at 6 when >6 recipes are requested
        many = knowledge_router.route_knowledge(
            brief='3D 文字拖尾、黑白闪冲击帧、长虹玻璃切片、卡通转场、卡通立绘白边抽帧、定格残影拖尾、赛璐璐动漫火焰、文字卡片翻转',
            stage='edit',
        )
        self.assertEqual(len(many['executable_recipes']), 6)

        # 6. Negative / anti-false-positive briefs must never falsely recall new recipes
        for safe_brief in (
            '纪录片访谈穿插历史档案影像与情景重演，保持克制旁白与同期声。',
            '时尚穿搭商业短片，使用 frosted_glass_tag 毛玻璃穿搭标签卡。',
            '动作转场做普通延迟残影分身 ghost_clone_echo 跟随效果。',
            '少女坐在窗边安静翻书，仿佛时间静止，无打斗，无对白。',
        ):
            with self.subTest(safe_brief=safe_brief):
                safe_routed = knowledge_router.route_knowledge(brief=safe_brief, stage='edit')
                self.assertEqual(safe_routed['executable_recipes'], [], (safe_brief, safe_routed['executable_recipes']))

        # 7. Isolated fixture test for catalog line lookup under both fallback-only and primary-domain modes
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            ref_dir = rt / 'references'
            ref_dir.mkdir(parents=True)
            (ref_dir / 'ec-ae-vfx-catalog.md').write_text(
                '# EC 视效目录\n\n'
                '## 5. 定格残影拖尾 · ae-time-freeze-trail\n\n'
                '- 已实现声明式配方 `freeze_pose_trail`，按时间点冻结透明前景。\n\n'
                '## 11. 黑白闪冲击帧 · ae-bw-impact-flash\n\n'
                '- 已实现声明式配方 `ink_impact_flash`，局部横向拉丝冲击。\n',
                encoding='utf-8',
            )
            (ref_dir / 'storyboard-blocking-camera.md').write_text(
                '# 分镜与调度\n\n## 五、动作预演\n\n动作戏强调支撑蓄力与接触反作用。\n',
                encoding='utf-8',
            )
            guides_patch = {
                'reference/ec-ae-vfx-catalog': 'references/ec-ae-vfx-catalog.md',
                'reference/storyboard-blocking-camera': 'references/storyboard-blocking-camera.md',
            }
            with patch.object(api, 'RUNTIME', rt), patch.dict(api._GUIDES, guides_patch, clear=True):
                fb_only = knowledge_router.route_knowledge(brief='不要黑白闪，只要定格残影拖尾', stage='edit')
                self.assertEqual(fb_only['executable_recipes'], ['freeze_pose_trail'])
                self.assertEqual(fb_only['primary_guides'][0]['guide'], 'reference/ec-ae-vfx-catalog')
                self.assertIn('ae-time-freeze-trail', fb_only['primary_guides'][0]['section'])
                self._assert_guides_verified(fb_only)

                with_domain = knowledge_router.route_knowledge(brief='雨巷打斗中加黑白闪冲击帧与定格残影拖尾', stage='edit')
                self.assertEqual(with_domain['primary_guides'][0]['guide'], 'reference/storyboard-blocking-camera')
                cat_supp = [g for g in with_domain['supporting_excerpts'] if g['guide'] == 'reference/ec-ae-vfx-catalog']
                self.assertEqual(len(cat_supp), 2, cat_supp)
                self._assert_guides_verified(with_domain)

    def test_character_modeling_routing_and_anti_false_positive(self):
        for brief in (
            '3D 角色建模，梳理 AnyHair 并布线绑骨',
            '检查四边面变形笼与 VRM1 人形骨稀疏权重',
        ):
            with self.subTest(brief=brief):
                routed = knowledge_router.route_knowledge(brief=brief, stage='edit')
                self.assertIn('character_modeling', routed['active_topics'], routed)
                self.assertEqual(routed['primary_guides'][0]['guide'], 'reference/character-modeling', routed)
                self._assert_guides_verified(routed)

        for neg_brief in (
            'AE 3D 摄像机 空对象绑骨 光感合成',
            'Live2D 2D 立绘 头发飘动 眨眼 呼吸',
            '3C 产品金属外壳 3D 渲染与棚拍高光',
        ):
            with self.subTest(neg_brief=neg_brief):
                routed = knowledge_router.route_knowledge(brief=neg_brief, stage='edit')
                self.assertNotIn('character_modeling', routed['active_topics'], routed)


if __name__ == '__main__':
    unittest.main()
