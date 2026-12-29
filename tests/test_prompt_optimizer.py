"""Unit and integration tests for AIGC prompt optimization, semantic verification, media evidence, and case library."""
import json
import os
from pathlib import Path
import sqlite3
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
import media_providers  # noqa: E402
import prompt_craft  # noqa: E402
import prompt_guard  # noqa: E402

try:
    import prompt_optimizer  # noqa: E402
    import prompt_evidence  # noqa: E402
except ImportError:
    prompt_optimizer = None
    prompt_evidence = None


OVERLOADED_5S_R2V_PROMPT = (
    '高工艺日系剧场版手绘二维赛璐璐动画，16:9，雨夜窄巷单镜到底连续跟拍，全程无硬切。'
    '【参考图主责】@Image1 唯一锁定主角正面五官、黑短发、自身左鬓双白交叉发卡、朱红短夹克配黑白漫画格内衬、'
    '黑工装短裤配皮带、黑厚底短靴及右手紧握的宽扁红漆刷（外观锁定，姿态随动作演进，腰后不重复插刷）；'
    '@Image2 仅参考背影红夹克剪裁与短靴轮廓；@Image3 唯一锁定雨夜窄巷纵深结构与左墙铁皮雨棚、右墙湿砖；'
    '@Image4 唯一锁定旧木柄金属箍宽扁分叉红漆刷与湿漆质感。'
    '【空间轴线与视点】追击者全程画外，黑色尖墨弹始终从画面右后斜射向左前，右手持刷不换手不镜像。'
    '【光色与材质分层】右上暖橙钠灯硬轮廓光与左侧冷青霓虹柔补光，红夹克受光朱红与背光暗红偏紫两级，'
    '内衬黑白漫画格保持平面纸感不反光，湿铁皮雨棚呈白色镜面反光，暗部涂黑留边不糊黑。'
    '【5秒分拍动作因果】'
    '0–0.7s：首帧已在雨巷全力冲刺，0.2s 首枚墨弹擦脸轰碎右侧湿砖，碎屑向左前飞散。'
    '0.7–1.2s：左靴急刹犁水，支撑腿深屈膝沉髋，右肘后拉蓄力并定格微停两帧，背景斜雨高速掠过。'
    '1.2–2.2s：后脚蹬地转髋挥刷迎击，1.8s 刷毛压弯成 U 形在接触点咬住两帧，第 3 帧白色星形爆点炸开红黑液体，木柄微颤两帧。'
    '2.2–3.6s：反震直传肩背把她硬顶滑退一步，空左手后甩维持平衡，发丝衣摆惯性超调甩过肩头。'
    '3.6–5.0s：压低重心短促喘息后蹬地再度冲出，第三枚墨弹撕穿左侧湿铁皮雨棚露出锈褐破口。'
    '【声音与画面】纯现场环境拟音：冷雨、犁水、硬碰、铁皮撕裂与急促喘息；无背景音乐，无对白，洁净无字无字幕画面。'
)


class PromptOptimizerTests(unittest.TestCase):
    def setUp(self):
        if prompt_optimizer is None or prompt_evidence is None:
            self.fail('prompt_optimizer and prompt_evidence modules are not implemented yet')

    def test_analyze_detects_r2v_overload_freeze_and_static_redescription(self):
        res = prompt_optimizer.analyze_prompt(
            OVERLOADED_5S_R2V_PROMPT,
            model='seedance-2.6',
            medium='2d_anime',
            genre='theatrical_anime',
            duration=5,
            aspect='16:9',
            is_video=True,
            refs=['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'],
        )
        self.assertEqual(res['model_version'], 'seedance-2.6')
        self.assertEqual(res['generation_mode'], 'r2v')
        risk_codes = {r['code'] for r in res['risks']}
        self.assertIn('short_duration_beat_overload', risk_codes)
        self.assertIn('micro_freeze_stall_risk', risk_codes)
        self.assertIn('reference_static_overdescription', risk_codes)
        self.assertIn('model_version_profile', res)

    def test_optimize_r2v_short_action_simplifies_and_preserves_constraints(self):
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                OVERLOADED_5S_R2V_PROMPT,
                model='zc-seedance26/seedance-2.6',
                medium='2d_anime',
                genre='theatrical_anime',
                duration=5,
                aspect='16:9',
                is_video=True,
                refs=['01_front.jpg', '02_back.jpg', '03_alley.jpg', '04_brush.jpg'],
                engine_dir=td,
            )
        self.assertEqual(res['status'], 'passed')
        self.assertFalse(res['generation_executed'])
        self.assertTrue(res['human_review_required'])
        self.assertEqual(res['model_version'], 'zc-seedance26/seedance-2.6')
        self.assertEqual(res['generation_mode'], 'r2v')
        self.assertNotEqual(res['optimized_prompt'], OVERLOADED_5S_R2V_PROMPT)
        self.assertLess(len(res['optimized_prompt']), len(OVERLOADED_5S_R2V_PROMPT))
        for tok in ('@Image1', '@Image2', '@Image3', '@Image4'):
            self.assertIn(tok, res['optimized_prompt'])
        self.assertNotIn('定格微停两帧', res['optimized_prompt'])
        self.assertNotIn('咬住两帧', res['optimized_prompt'])
        self.assertTrue(res['constraint_verification']['passed'], res['constraint_verification'])
        self.assertEqual(res['final_guard']['status'], 'passed')
        self.assertEqual(res['final_guard']['blockers'], [])

    def test_negative_controls_stop_motion_dialogue_and_clean_prompt_idempotent(self):
        stop_motion = (
            '手绘黏土定格动画，8秒，小狐狸在木桌上缓慢推开茶杯，刻意停顿一秒倾听窗外雨声，'
            '台词："停顿两帧也别动。"纯现场环境音（无背景音乐），洁净无字无字幕画面。'
        )
        an = prompt_optimizer.analyze_prompt(
            stop_motion, model='veo', medium='3d_animation', duration=8, is_video=True,
        )
        codes = {r['code'] for r in an['risks']}
        self.assertNotIn('micro_freeze_stall_risk', codes)
        self.assertNotIn('short_duration_beat_overload', codes)

        clean_prompt = (
            '中景平稳跟拍，清晨薄雾里一位陶艺师在木桌旁缓慢修坯，湿陶泥表面沿转盘压出清晰水痕，'
            '侧窗自然柔光照亮指节与陶壁，纯现场环境音（无背景音乐），无对白，洁净无字无字幕画面。'
        )
        with tempfile.TemporaryDirectory() as td:
            opt = prompt_optimizer.optimize_prompt(
                clean_prompt, model='omni-1.2-flash', medium='live_action', duration=6, is_video=True, engine_dir=td,
            )
        self.assertEqual(opt['optimized_prompt'], clean_prompt)
        self.assertEqual(opt['changes'], [])

    def test_t2i_and_i2i_preserve_mj_flags_exact_text_and_skip_video_rules(self):
        t2i = (
            '超高清 8K 电影大片质感，极简商业棚拍静物：磨砂玻璃香水瓶置于湿润黑曜石台面，'
            '瓶身正面清晰印有精确文字 "NOCTURNE 07"，侧逆软箱勾勒冷白边缘光，留白构图，'
            '背景干净无多余杂物 --ar 4:5 --raw --sref 123456 --v 7'
        )
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                t2i, model='midjourney', aspect='4:5', is_video=False, engine_dir=td,
            )
        self.assertEqual(res['generation_mode'], 't2i')
        self.assertIn('--ar 4:5', res['optimized_prompt'])
        self.assertIn('--raw', res['optimized_prompt'])
        self.assertIn('--sref 123456', res['optimized_prompt'])
        self.assertIn('"NOCTURNE 07"', res['optimized_prompt'])
        self.assertNotIn('无背景音乐', res['optimized_prompt'])
        self.assertTrue(res['constraint_verification']['passed'])

        i2i = (
            '保留参考图中的人物脸型、发型与雨巷背景不变，仅将角色腰后多余的漆刷移除，'
            '同时把右手刷毛上的颜料改为更鲜明的朱红色，其余画面区域保持完全一致。'
        )
        with tempfile.TemporaryDirectory() as td:
            res_i2i = prompt_optimizer.optimize_prompt(
                i2i, model='nano3', refs=['02_back.jpg'], is_video=False,
                feedback='把背景冷光稍微压暗一档，不要动人物脸部',
                engine_dir=td,
            )
        self.assertEqual(res_i2i['generation_mode'], 'i2i')
        self.assertTrue(res_i2i['constraint_verification']['passed'])
        self.assertTrue(any('局部编辑' in c or '反馈' in c for c in res_i2i['changes']) or res_i2i['unresolved_feedback'])

    def test_candidate_verification_rejects_constraint_reversal_and_dangling_refs(self):
        orig = (
            '@Image1 主角右手紧握红漆刷，在雨巷中从左向右冲刺，@Image2 锁定雨巷空景。'
            '保持无背景音乐，洁净无字无字幕画面，台词："快走！"'
        )
        bad_candidate = (
            '@Image1 主角左手握红漆刷，在雨巷中从右向左散步，@Image9 锁定夜景，'
            '配燃炸背景音乐和醒目字幕。'
        )
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                orig,
                model='seedance-2.6',
                medium='2d_anime',
                duration=5,
                is_video=True,
                refs=['a.jpg', 'b.jpg'],
                candidate=bad_candidate,
                engine_dir=td,
            )
        self.assertEqual(res['status'], 'rejected')
        self.assertFalse(res['constraint_verification']['passed'])
        v_codes = {v['code'] for v in res['constraint_verification']['violations']}
        self.assertIn('missing_ref_slot', v_codes)
        self.assertIn('polarity_reversal', v_codes)
        self.assertIn('handedness_drift', v_codes)
        self.assertIn('direction_drift', v_codes)
        self.assertIn('missing_quoted_text', v_codes)
        self.assertEqual(res['optimized_prompt'], orig)
        self.assertTrue(res['final_guard']['blockers'] or not res['candidate_accepted'])

    def test_structured_review_feedback_and_asset_conflict_distinction(self):
        review = {
            'outcome': 'mixed',
            'issues': [
                {'code': 'freeze_stall', 'start_s': 1.5, 'end_s': 2.04, 'detail': '急刹后人物冻结0.5s'},
                {'code': 'hard_cut', 'start_s': 3.33, 'end_s': 3.38, 'detail': '3.38s突兀硬切吞掉反震'},
                {'code': 'no_recoil_slide', 'start_s': 2.7, 'end_s': 3.3, 'detail': '撞击后双脚焊死零滑退'},
                {'code': 'duplicate_prop_asset', 'ref_index': 2, 'detail': '@Image2背面图腰后本身带第二把刷子'},
                {'code': 'handedness_flip', 'start_s': 2.71, 'end_s': 2.79, 'detail': '撞击瞬间换手穿帮'},
                {'code': 'trajectory_conflict', 'detail': '首弹左到右、后两弹右到左方向矛盾'},
            ],
            'keep': ['自身左鬓双白交叉发卡', '无背景音乐'],
            'edits': [
                {'before': '第三枚墨弹撕穿左侧湿铁皮雨棚露出锈褐破口', 'after': '余波震碎身侧积水与雨帘，顺势脱险冲出'},
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                OVERLOADED_5S_R2V_PROMPT,
                model='seedance-2.6',
                medium='2d_anime',
                genre='theatrical_anime',
                duration=5,
                is_video=True,
                refs=['01_front.jpg', '02_back.jpg', '03_alley.jpg', '04_brush.jpg'],
                review=review,
                engine_dir=td,
            )
        self.assertEqual(res['status'], 'passed')
        self.assertIn('自身左鬓双白交叉发卡', res['optimized_prompt'])
        self.assertIn('无背景音乐', res['optimized_prompt'])
        self.assertIn('余波震碎身侧积水与雨帘，顺势脱险冲出', res['optimized_prompt'])
        self.assertTrue(any(a['ref_index'] == 2 for a in res['asset_actions']), res['asset_actions'])
        self.assertTrue(res['constraint_verification']['passed'])

    def test_ambiguous_multi_shot_global_feedback_rejected(self):
        shots_doc = {
            'genre': 'theatrical_anime',
            'medium': '2d_anime',
            'model': 'seedance-2.6',
            'shots': [
                {'id': 's1', 'duration': 5, 'prompt': OVERLOADED_5S_R2V_PROMPT},
                {'id': 's2', 'duration': 5, 'prompt': OVERLOADED_5S_R2V_PROMPT},
            ],
        }
        with self.assertRaises(ValueError):
            prompt_optimizer.optimize_storyboard(shots_doc, feedback='把滑退改明显一点')

    def test_case_library_explicit_record_privacy_dedupe_and_isolation(self):
        with tempfile.TemporaryDirectory() as td:
            # Reading when DB does not exist must not create the DB file
            db_path = Path(td) / 'prompt_cases.sqlite3'
            matches = prompt_optimizer.query_cases(
                model='seedance-2.6', generation_mode='r2v', topics=['action_kinetics'], engine_dir=td,
            )
            self.assertEqual(matches, [])
            self.assertFalse(db_path.exists())

            review = {
                'outcome': 'mixed',
                'issues': [
                    {'code': 'freeze_stall', 'detail': '多处0.5s冻结'},
                    {'code': 'duplicate_prop_asset', 'ref_index': 2, 'detail': '背面图自带多余道具'},
                ],
                'verified_actions': ['删除定格两帧字眼改为连续动作', '更换或清理背面参考图多余道具'],
            }
            rec1 = prompt_optimizer.record_case(
                prompt=OVERLOADED_5S_R2V_PROMPT + ' https://miting.me/openedit-media/secret?sig=abc123 "绝密台词不能落库"',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics', 'theatrical_anime_craft'],
                review=review,
                engine_dir=td,
            )
            self.assertTrue(rec1['recorded'])
            self.assertTrue(db_path.exists())
            # Dedupe on identical case
            rec2 = prompt_optimizer.record_case(
                prompt=OVERLOADED_5S_R2V_PROMPT,
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics', 'theatrical_anime_craft'],
                review=review,
                engine_dir=td,
            )
            self.assertTrue(rec2['deduped'])

            # Privacy check: no raw URL, secret token, file path, or full quoted dialogue stored in sqlite
            conn = sqlite3.connect(str(db_path))
            raw_dump = json.dumps(conn.execute('SELECT * FROM prompt_cases').fetchall(), ensure_ascii=False)
            conn.close()
            self.assertNotIn('miting.me', raw_dump)
            self.assertNotIn('sig=abc123', raw_dump)
            self.assertNotIn('绝密台词不能落库', raw_dump)

            found = prompt_optimizer.query_cases(
                model='seedance-2.6', generation_mode='r2v', topics=['action_kinetics'], engine_dir=td,
            )
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]['outcome'], 'mixed')

    def test_evidence_missing_model_and_bad_media_handling(self):
        with self.assertRaises(ValueError):
            prompt_evidence.analyze_video_motion('C:/does_not_exist_999999.mp4')
        with patch.object(prompt_evidence.runtime_paths, 'discover_model', return_value=None):
            with tempfile.TemporaryDirectory() as td:
                img = Path(td) / 'sample.png'
                from PIL import Image
                Image.new('RGB', (64, 64), (200, 30, 30)).save(img)
                ev = prompt_evidence.inspect_reference_images(
                    [str(img)],
                    checks=[{'ref_index': 1, 'expected': 'red jacket', 'conflict': 'blue coat'}],
                )
        self.assertEqual(ev['vision_status'], 'unavailable')
        self.assertTrue(ev['human_review_required'])

    def test_top_level_medium_inherited_in_lint_shots_and_no_live_gloss_on_2d_anime(self):
        with tempfile.TemporaryDirectory() as td:
            shots_path = Path(td) / 'shots.json'
            shots_path.write_text(json.dumps({
                'title': '2D 动画单镜测试',
                'genre': 'theatrical_anime',
                'medium': '2d_anime',
                'model': 'seedance-2.6',
                'shots': [{
                    'id': 's1',
                    'duration': 5,
                    'camera_move': 'tracking_follow',
                    'prompt': OVERLOADED_5S_R2V_PROMPT,
                    'refs': ['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'],
                }],
            }, ensure_ascii=False), encoding='utf-8')
            args = type('Args', (), {
                'prompt': None, 'model': None, 'submodel': None, 'medium': None,
                'duration': None, 'aspect': None, 'has_initial_frame': False, 'has_end_frame': False,
                'is_video': False, 'strict_camera': False, 'strict_richness': False, 'viral_discipline': False,
                'ref': None, 'reference_strategy': None, 'back_to_front_reveal': False,
                'cast_bible': None, 'shots': str(shots_path), 'audit_narrative': False,
                'viral_gate': False, 'triad_gate': False, 'paper_edit_out': None,
                'workflow_mode': None, 'genre': None, 'quick': False,
            })()
            res = prompt_craft.cmd_lint(args)
        self.assertEqual(res['status'], 'passed')
        self.assertFalse(any('anti-AI-gloss' in w for w in res['warnings']), res['warnings'])
        self.assertIn('prompt_optimization', res)
        self.assertTrue(any('short_duration_beat_overload' in str(x) or '停顿' in str(x) or '过载' in str(x) for x in res['warnings']), res['warnings'])

    def test_api_schema_and_preflight_wiring(self):
        subs = api.OPERATION_SCHEMAS['prompt-craft']['subcommands']
        self.assertIn('optimize', subs)
        opt_schema = subs['optimize']
        for key in ('prompt', 'shots', 'model', 'feedback', 'review', 'media', 'candidate', 'record_case', 'out'):
            self.assertIn(key, opt_schema)

        offering = {
            'provider_id': 'mockp',
            'model_id': 'seedance-2.6',
            'invocation_id': 'zc-seedance26/seedance-2.6',
            'kind': 'video',
            'protocol': 'orbis_async',
            'endpoint': '/v1/videos/generations',
            'duration_field': 'duration',
            'durations': {'default': 5, 'min': 4, 'max': 30, 'integer_only': True},
            'aspect_field': 'aspect_ratio',
            'max_ref_images': 6,
            'ref_images_field': 'input_images',
            'pricing': {'unit': 'second', 'amount': 0.21333328, 'currency': 'CNY'},
        }
        pre = media_providers.generation_preflight(
            offering,
            kind='video',
            prompt=OVERLOADED_5S_R2V_PROMPT,
            params={'duration': 5, 'aspect_ratio': '16:9'},
            dry_run=True,
            ref_images=['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'],
            medium='2d_anime',
            genre='theatrical_anime',
        )
        self.assertIn('prompt_optimization', pre['prompt_guard'])
        self.assertFalse(any('anti-AI-gloss' in w for w in pre['prompt_guard']['warnings']))

        # Knowledge search discovers new reference/prompt-optimization doc
        kn = api.search_knowledge('提示词优化 反馈修订 语义反向验证 案例库', 5)
        guides = {item['guide'] for item in kn.get('results') or []}
        self.assertIn('reference/prompt-optimization', guides, guides)

    def test_i2v_t2v_unknown_model_and_gflow_canvas_integration(self):
        an_i2v = prompt_optimizer.analyze_prompt(
            OVERLOADED_5S_R2V_PROMPT,
            model='future-video-9.9',
            is_video=True,
            duration=5,
            has_initial_frame=True,
        )
        self.assertEqual(an_i2v['generation_mode'], 'i2v')
        self.assertEqual(an_i2v['model_family'], 'unknown')
        self.assertEqual(an_i2v['model_version'], 'future-video-9.9')

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / 'gf_out'
            img_args = type('Args', (), {
                'out': str(out_dir), 'ref': [], 'prompt': '超高清 8K 电影大片质感，瓷瓶静物棚拍',
                'model': 'nano3', 'aspect': '1:1', 'count': 1, 'dry_run': True, 'cli': None,
            })()
            img_res = gflow.cmd_image(img_args)
            self.assertIn('prompt_optimization', img_res)
            self.assertIn('image_buzzword_clutter', img_res['prompt_optimization']['risk_codes'])

            vid_args = type('Args', (), {
                'out': str(out_dir), 'mode': 't2v', 'initial_frame': None, 'end_frame': None, 'ref': [],
                'prompt': OVERLOADED_5S_R2V_PROMPT, 'model': 'omni-1.2-flash', 'aspect': '16:9',
                'duration': 5, 'resolution': '720p', 'count': 1, 'dry_run': True, 'force': False,
                'normalize': False, 'cli': None, 'max_credits': None,
            })()
            vid_res = gflow.cmd_video(vid_args)
            self.assertIn('prompt_optimization', vid_res['prompt_guard'])
            self.assertIn('micro_freeze_stall_risk', vid_res['prompt_guard']['prompt_optimization']['risk_codes'])

            # Canvas quote passes prompt_optimization
            cdir = Path(td) / 'engine'
            cdir.mkdir()
            canvas_store.create_project('PO', project_id='po-proj', engine_dir=cdir)
            sb = Path(td) / 'sb.json'
            sb.write_text(json.dumps({
                'genre': 'theatrical_anime', 'medium': '2d_anime',
                'shots': [{'id': 's1', 'duration': 5, 'prompt': OVERLOADED_5S_R2V_PROMPT}],
            }, ensure_ascii=False), encoding='utf-8')
            imp = canvas_store.import_storyboard('po-proj', str(sb), engine_dir=cdir)
            mock_off = {
                'provider_id': 'mockp', 'model_id': 'seedance-2.6', 'offering_key': 'zc-seedance26/seedance-2.6',
                'invocation_id': 'zc-seedance26/seedance-2.6',
                'kind': 'video', 'protocol': 'orbis_async', 'endpoint': '/v1/videos/generations',
                'duration_field': 'duration', 'durations': {'default': 5, 'min': 4, 'max': 30, 'integer_only': True},
                'aspect_field': 'aspect_ratio', 'max_ref_images': 6, 'ref_images_field': 'input_images',
                'pricing': {'unit': 'second', 'amount': 0.21333328, 'currency': 'CNY'},
            }
            with patch.object(media_providers, 'resolve_model_offering', return_value=({'id': 'mockp'}, {'id': 'seedance-2.6'}, mock_off)):
                q = canvas_store.panel_action(
                    {'project': 'po-proj', 'action': 'quote', 'expected_revision': imp['revision'],
                     'id': 's1', 'provider': 'mockp', 'model': 'seedance-2.6', 'refs': []},
                    engine_dir=cdir,
                )
            self.assertIn('prompt_optimization', q)
            self.assertIn('micro_freeze_stall_risk', q['prompt_optimization']['risk_codes'])

    def test_cli_prompt_craft_optimize_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            out_json = Path(td) / 'opt.json'
            proc = subprocess.run(
                [
                    sys.executable, '-I', '-m', 'openedit_engine', 'prompt-craft', 'optimize',
                    '--prompt', OVERLOADED_5S_R2V_PROMPT,
                    '--model', 'seedance-2.6', '--medium', '2d_anime', '--genre', 'theatrical_anime',
                    '--duration', '5', '--aspect', '16:9', '--is-video',
                    '--ref', 'a.jpg', '--ref', 'b.jpg', '--ref', 'c.jpg', '--ref', 'd.jpg',
                    '--out', str(out_json),
                ],
                capture_output=True, text=True, encoding='utf-8',
                env={**os.environ, 'OPENEDIT_ENGINE_DIR': td},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
            data = json.loads(proc.stdout)
            self.assertEqual(data['status'], 'passed')
            self.assertTrue(out_json.is_file())
            self.assertFalse(data['generation_executed'])
            self.assertLess(len(data['optimized_prompt']), len(OVERLOADED_5S_R2V_PROMPT))

    def test_c1_1442_real_prompt_timeline_brackets_and_no_contradictory_tail(self):
        c1_real = (
            '高工艺日系剧场版手绘二维赛璐璐动画，16:9，雨夜窄巷单镜到底连续跟拍，全程无硬切。'
            '【参考图主责】@Image1 唯一锁定阿岚正面五官、黑短发、自身左鬓双白交叉发卡、朱红短夹克配黑白漫画格内衬、'
            '黑工装短裤配皮带、黑厚底短靴及右手始终紧握的红漆刷（外观锁定，姿态与运动完全按本段连贯演进，腰后不重复插刷）；'
            '@Image2 仅参考阿岚背影红夹克剪裁与短靴轮廓；'
            '@Image3 唯一锁定雨夜窄巷纵深结构、前进方向左墙波纹铁皮雨棚、右墙湿砖与反光湿石板；'
            '@Image4 唯一锁定阿岚右手紧握的旧木柄金属箍宽扁分叉红漆刷与湿漆质感。'
            '【空间轴线与视点】追击者全程画外，黑色尖墨弹始终沿固定弹道自画面右后斜射向画面左前，碎屑均向左前爆散；'
            '观察视点全程锁定阿岚右侧半球面不越中轴，由右后低位弧移至右前三分之四近中景，紧跟躯干，'
            '人物急刹与再冲刺时背景斜雨与巷壁相对人物反向滑移半步再拉回锁紧，呈现跟随滞后与动量过冲，'
            '始终保持阿岚左手为空、右手紧握宽扁红漆刷不换手不镜像。'
            '【光色与材质分层】光源全片锁定画面方位：右上窄束暖橙钠灯硬轮廓光与左侧冷青霓虹柔补光形成强冷暖反差，'
            '右后扇区逆光勾亮密集斜雨；暗部躯干与黑靴严格涂黑留边（右后不间断暖橙窄边、左缘细冷青反光边、暗部两档明暗层次不糊黑），'
            '腰带一道横向冷青反光带交代躯干扭转；朱红短夹克分受光朱红与背光暗红偏紫两级、内衬黑白漫画格保持平面纸感不反光，'
            '朱红为全片唯一高饱和色；朱红湿漆实心带窄白高光条不发光，墨弹为极深蓝黑配冷青细边保暗巷可读，'
            '仅湿铁皮雨棚呈硬边白色镜面反光，湿石板水脊顶带暖橙细亮线与冷青半透明脊体。'
            '【5秒分拍动作因果】'
            '0–0.7s：首帧阿岚已在雨巷中俯身全力前冲（零站桩），0.2s 首枚极深蓝黑尖墨弹贴近她右颊掠过，轰碎前方右侧湿砖墙，'
            '哑光灰褐碎砖与冷青水雾向左前爆散，破鸣与气浪逼得她本能缩肩偏头反射回望右后。'
            '0.7–1.2s：左靴猛楔入积水急刹犁出冷青涟漪亮线，支撑腿深屈膝沉髋压低重心，右肘向后拉满蓄力并在接触前定格微停两帧'
            '（身体绷紧蓄势而背景斜雨照常高速掠过，拉出静动反差），视点因惯性先相对人物前滑半步再猛拉回锁紧。'
            '1.2–2.2s：后脚狠蹬湿石板依次发力传至转髋、拧腰、转肩、大臂、小臂，右手腕全力挥出宽扁红漆刷迎截；'
            '1.8s 第二枚尖墨弹在脸前硬撞宽刷面，宽扁刷毛瞬间压弯成 U 形，墨弹头与刷毛共用加粗黑实线轮廓在接触点咬住两帧'
            '（此时右上暖橙轮廓光加粗提亮一档勾亮右颊、右肩与金属箍，左侧冷青退暗一档，右后斜雨抽紧为短促亮白斜线），'
            '第 3 帧接触点仅绽开一枚手绘白色星形爆点衬出硬朗剪影，随即轰然炸开，实心朱红湿漆滴与深蓝黑墨液沿刷面两侧对称爆甩，'
            '木柄末梢高频微颤两帧，视点随撞击微震位移一帧即稳。'
            '2.2–3.6s：巨大冲击反震沿手腕与手肘直传肩背，将阿岚整个人沿原逃跑方向硬顶滑退一步，'
            '双黑厚底靴死死抵地挤起两道飞溅积水脊，空左手向后甩开维持平衡不撑地，上身受迫前倾、双膝深屈卸力缓冲，'
            '黑短发与朱红短夹克下摆惯性超调甩过肩头。'
            '3.6–5.0s：她压低重心急促喘息半拍、前脚狠蹬湿石板再度爆发前冲；第三枚墨弹紧追撕穿她刚离开身侧的左墙湿铁皮雨棚，'
            '铁皮瞬间凹陷破洞露出哑光锈褐内层与冷青亮边，震飞整片雨帘与水雾，视点滞后半拍急追冲出，留下清晰破口。'
            '【声音与画面】纯现场环境拟音：冷雨猛敲铁皮、厚靴急刹犁水摩擦、木柄刷面硬碰脆裂爆响、铁皮撕裂闷响与阿岚短促急促喘息；'
            '无背景音乐，无对白，洁净无字无字幕画面，无时间码或水印。'
        )
        self.assertEqual(len(c1_real), 1442)
        review = {
            'outcome': 'mixed',
            'issues': [
                {'code': 'freeze_stall', 'start_s': 1.5, 'end_s': 2.04, 'detail': '急刹后人物停滞'},
                {'code': 'hard_cut', 'start_s': 3.33, 'end_s': 3.38, 'detail': '3.38s突兀硬切'},
                {'code': 'no_recoil_slide', 'start_s': 2.7, 'end_s': 3.3, 'detail': '撞击后双脚无明显滑退'},
                {'code': 'duplicate_prop_asset', 'ref_index': 2, 'detail': '@Image2背面图腰后自带多余道具'},
                {'code': 'handedness_flip', 'start_s': 2.71, 'end_s': 2.79, 'detail': '撞击瞬间换手'},
                {'code': 'trajectory_conflict', 'detail': '弹道来向矛盾'},
            ],
            'keep': ['自身左鬓双白交叉发卡', '无背景音乐'],
        }
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                c1_real,
                model='seedance-2.6',
                medium='2d_anime',
                genre='theatrical_anime',
                duration=5,
                aspect='16:9',
                is_video=True,
                refs=['01.jpg', '02.jpg', '03.jpg', '04.jpg'],
                review=review,
                engine_dir=td,
            )
        opt = res['optimized_prompt']
        self.assertEqual(res['status'], 'passed')
        self.assertIn('【5秒分拍动作因果】', opt)
        self.assertNotIn('0–2.4s', opt)
        self.assertNotIn('2.4–5s', opt)
        self.assertIn('0–2.2s：', opt)
        self.assertIn('2.2–5.0s：', opt)
        self.assertIn('0.2s', opt)
        self.assertIn('1.8s', opt)
        # 1.8s must stay before 2.2–5.0s
        self.assertLess(opt.index('1.8s'), opt.index('2.2–5.0s：'))
        # No contradictory tail posture or sample-specific boilerplate injection
        self.assertNotIn('上身重心后仰', opt)
        self.assertNotIn('双靴明显向后犁水滑退半步', opt)
        # Separate before_risks & after_risks, backward-compatible risks
        self.assertIn('before_risks', res)
        self.assertIn('after_risks', res)
        self.assertEqual(res['risks'], res['before_risks'])
        after_codes = {r['code'] for r in res['after_risks']}
        self.assertNotIn('short_duration_beat_overload', after_codes)
        self.assertNotIn('micro_freeze_stall_risk', after_codes)
        self.assertNotIn('timeline_inversion', after_codes)
        # Choreography issues handed to director_revision_tasks, asset conflict to asset_actions
        self.assertTrue(res.get('director_revision_tasks'))
        self.assertTrue(any(a['ref_index'] == 2 for a in res['asset_actions']))
        self.assertIn('director', res)

    def test_timeline_parsing_validation_and_non_monotonic_preservation(self):
        # 1. Non-zero start time preserved & Chinese/English formats parsed cleanly
        nonzero_prompt = (
            '单镜连续跟拍，1.0至2.5秒：舞者从左向右助跑起跳，1.6秒腾空转身。'
            '2.5–4.5s：稳稳落地滑步收势，3.8s 定住重心。无背景音乐，洁净无字画面。'
        )
        an_ok = prompt_optimizer.analyze_prompt(
            nonzero_prompt, model='seedance-2.6', duration=5, is_video=True, include_cases=False,
        )
        ok_codes = {r['code'] for r in an_ok['risks']}
        self.assertNotIn('timeline_inversion', ok_codes)
        self.assertNotIn('timeline_overlap', ok_codes)
        self.assertNotIn('timeline_out_of_bounds', ok_codes)

        # 2. Internal time inversion (2.4–5s containing 1.8s) detected in analyze & verify
        inverted_prompt = (
            '单镜跟拍，0–2.4s：角色俯身冲刺。2.4–5s：1.8s 格挡反击并跃出。无背景音乐。'
        )
        an_inv = prompt_optimizer.analyze_prompt(
            inverted_prompt, model='seedance-2.6', duration=5, is_video=True, include_cases=False,
        )
        self.assertIn('timeline_inversion', {r['code'] for r in an_inv['risks']})

        # 3. Overlap and out-of-bounds detected
        bad_range = '单镜跟拍，0–3.0s：冲刺。2.0–6.5s：跃过障碍。无背景音乐。'
        an_bad = prompt_optimizer.analyze_prompt(
            bad_range, model='seedance-2.6', duration=5, is_video=True, include_cases=False,
        )
        bad_codes = {r['code'] for r in an_bad['risks']}
        self.assertIn('timeline_overlap', bad_codes)
        self.assertIn('timeline_out_of_bounds', bad_codes)

        # 4. If 4+ beats already have non-monotonic internal anchor, do NOT retime; keep untouched + flag director task
        broken_beats = (
            '单镜跟拍。'
            '0–0.7s：角色起跑冲刺。'
            '0.7–1.2s：急刹变向。'
            '1.2–2.2s：2.9s 挥臂迎击。'
            '2.2–3.6s：反震滑退。'
            '3.6–5.0s：再度跃出。无背景音乐，洁净无字。'
        )
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                broken_beats, model='seedance-2.6', duration=5, is_video=True, engine_dir=td,
            )
        self.assertIn('0–0.7s：', res['optimized_prompt'])
        self.assertIn('1.2–2.2s：', res['optimized_prompt'])
        self.assertTrue(any('timeline' in str(t.get('code', '')) for t in (res.get('director_revision_tasks') or [])))

    def test_candidate_mode_extracts_asset_actions_and_review_edits_edge_cases(self):
        orig = '单镜跟拍，@Image1 锁定主角，@Image2 锁定背景。主角右手持剑从左向右冲刺，冲刺后跃起。无背景音乐，无字幕。'
        good_cand = '单镜跟拍，@Image1 锁定主角外观，@Image2 锁定背景。主角右手持剑从左向右持续冲刺并跃起。无背景音乐，无字幕。'
        review = {
            'issues': [{'code': 'duplicate_prop_asset', 'ref_index': 2, 'detail': '@Image2含多余道具'}],
        }
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                orig, model='seedance-2.6', duration=5, is_video=True,
                refs=['a.jpg', 'b.jpg'], candidate=good_cand, review=review, engine_dir=td,
            )
        self.assertEqual(res['status'], 'passed')
        self.assertTrue(any(a['ref_index'] == 2 for a in res['asset_actions']), res['asset_actions'])

        # Ambiguous / missing review.edits must not blindly mutate and must record unresolved_feedback
        review_edits = {
            'edits': [
                {'before': '冲刺', 'after': '疾跑'},  # appears twice -> ambiguous
                {'before': '不存在的句子', 'after': '新句子'},  # missing
            ],
        }
        with tempfile.TemporaryDirectory() as td:
            res_ed = prompt_optimizer.optimize_prompt(
                orig, model='seedance-2.6', duration=5, is_video=True,
                refs=['a.jpg', 'b.jpg'], review=review_edits, engine_dir=td,
            )
        self.assertNotIn('疾跑', res_ed['optimized_prompt'])
        self.assertGreaterEqual(len(res_ed['unresolved_feedback']), 2)

    def test_risk_calibration_heuristics_and_fx_impact_frame_protection(self):
        # 1. Objective wording (no single-sample 0.4-0.6s causal assertion) + heuristic basis
        an = prompt_optimizer.analyze_prompt(
            OVERLOADED_5S_R2V_PROMPT, model='seedance-2.6', duration=5, is_video=True,
            refs=['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'], include_cases=False,
        )
        for r in an['risks']:
            self.assertNotIn('0.4–0.6s', r['message'])
            self.assertNotIn('视频扩散模型常将其拉长为', r['message'])
            if r['code'] in ('short_duration_beat_overload', 'micro_freeze_stall_risk', 'reference_static_overdescription'):
                self.assertEqual(r.get('basis'), 'heuristic')

        # 2. Protect FX impact frames ("1–2帧黑白高反差冲击帧") and explicit rhythm
        fx_prompt = (
            '日系手绘动画，5秒单镜跟拍，明确节奏卡点：剑客从左向右挥刃迎击，'
            '撞击瞬间插入 1–2帧黑白高反差冲击帧突出剪影，随后气浪炸开继续推进。'
            '纯现场拟音，无背景音乐，洁净无字。'
        )
        an_fx = prompt_optimizer.analyze_prompt(
            fx_prompt, model='seedance-2.6', duration=5, is_video=True, include_cases=False,
        )
        self.assertNotIn('micro_freeze_stall_risk', {r['code'] for r in an_fx['risks']})
        with tempfile.TemporaryDirectory() as td:
            opt_fx = prompt_optimizer.optimize_prompt(
                fx_prompt, model='seedance-2.6', duration=5, is_video=True, engine_dir=td,
            )
        self.assertIn('1–2帧黑白高反差冲击帧', opt_fx['optimized_prompt'])

        # 3. Long but action/spatial/causal rich prompt must not be mechanically chopped
        rich_prompt = (
            '单镜低位连续跟拍，无硬切。摄影机始终锁定武者右侧不越轴，从右后低位弧移至右前近中景。'
            '0–2.5s：武者低重心自左向右疾步贴地切入，前脚蹬踏湿石板借反作用力转髋拧腰，'
            '右肩带动手臂斜向上格开迎面袭来的木棍，木屑与水花沿受力切线向右前方飞溅，'
            '手腕顺势卸力偏转，步伐不停滞地切进对手内侧空当。'
            '2.5–5.0s：对方借反震后撤半步稳住下盘，武者紧跟贴身压低肩线连续变向追击，'
            '镜头随加速略微滞后半拍再拉回锁紧躯干，裙摆与水雾因惯性滞后甩过肩头，'
            '纯现场环境拟音：脚步蹬踏湿石板、木棍碰撞脆响与急促呼吸，无背景音乐，无对白，洁净无字。'
        )
        with tempfile.TemporaryDirectory() as td:
            opt_rich = prompt_optimizer.optimize_prompt(
                rich_prompt, model='seedance-2.6', duration=5, is_video=True, engine_dir=td,
            )
        self.assertEqual(opt_rich['optimized_prompt'], rich_prompt)

    def test_verify_semantic_constraints_hardened_boundaries_and_negation_trap(self):
        # 1. @Image1 vs @Image10 boundary & Chinese @图片1
        orig_slots = '@Image1 锁定主角，@图片2 锁定街道。主角右手持伞从左向右步行，携带三枚铜币，no music, textless.'
        cand_image10 = '@Image10 锁定主角，@图片2 锁定街道。主角右手持伞从左向右步行，携带三枚铜币，no music, textless.'
        v1 = prompt_optimizer.verify_semantic_constraints(orig_slots, cand_image10, is_video=True)
        self.assertFalse(v1['passed'])
        codes1 = {v['code'] for v in v1['violations']}
        self.assertIn('missing_ref_slot', codes1)
        self.assertIn('unexpected_ref_slot', codes1)

        cand_drop_zh = '@Image1 锁定主角，锁定街道。主角右手持伞从左向右步行，携带三枚铜币，no music, textless.'
        v2 = prompt_optimizer.verify_semantic_constraints(orig_slots, cand_drop_zh, is_video=True)
        self.assertFalse(v2['passed'])
        self.assertIn('missing_ref_slot', {v['code'] for v in v2['violations']})

        # 2. Handedness & direction omission AND conflicting dual addition
        cand_omit = '@Image1 锁定主角，@图片2 锁定街道。主角步行，携带三枚铜币，no music, textless.'
        v_omit = prompt_optimizer.verify_semantic_constraints(orig_slots, cand_omit, is_video=True)
        self.assertFalse(v_omit['passed'])
        omit_codes = {v['code'] for v in v_omit['violations']}
        self.assertIn('handedness_drift', omit_codes)
        self.assertIn('direction_drift', omit_codes)

        cand_both = (
            '@Image1 锁定主角，@图片2 锁定街道。主角右手持伞同时左手握伞，从左向右又从右向左步行，'
            '携带三枚铜币，no music, textless.'
        )
        v_both = prompt_optimizer.verify_semantic_constraints(orig_slots, cand_both, is_video=True)
        self.assertFalse(v_both['passed'])
        both_codes = {v['code'] for v in v_both['violations']}
        self.assertIn('handedness_drift', both_codes)
        self.assertIn('direction_drift', both_codes)

        # 3. Count lock mutation & English polarity drop
        cand_count_pol = '@Image1 锁定主角，@图片2 锁定街道。主角右手持伞从左向右步行，携带五枚铜币，with upbeat music.'
        v_cp = prompt_optimizer.verify_semantic_constraints(orig_slots, cand_count_pol, is_video=True)
        self.assertFalse(v_cp['passed'])
        cp_codes = {v['code'] for v in v_cp['violations']}
        self.assertIn('count_lock_drift', cp_codes)
        self.assertIn('polarity_reversal', cp_codes)

        # 4. Feedback negation trap: "不要换手，别改方向" must NOT authorize flip!
        flipped_cand = '@Image1 锁定主角，@图片2 锁定街道。主角左手持伞从右向左步行，携带三枚铜币，no music, textless.'
        with tempfile.TemporaryDirectory() as td:
            res_trap = prompt_optimizer.optimize_prompt(
                orig_slots, model='seedance-2.6', is_video=True,
                refs=['a.jpg', 'b.jpg'],
                candidate=flipped_cand,
                feedback='不要换手，别改方向，禁止反向',
                engine_dir=td,
            )
        self.assertEqual(res_trap['status'], 'rejected')
        trap_codes = {v['code'] for v in res_trap['constraint_verification']['violations']}
        self.assertIn('handedness_drift', trap_codes)
        self.assertIn('direction_drift', trap_codes)

        # Explicit positive authorization DOES allow the flip
        with tempfile.TemporaryDirectory() as td:
            res_auth = prompt_optimizer.optimize_prompt(
                orig_slots, model='seedance-2.6', is_video=True,
                refs=['a.jpg', 'b.jpg'],
                candidate=flipped_cand,
                feedback='请改为左手持伞，方向改为从右向左',
                engine_dir=td,
            )
        self.assertEqual(res_auth['status'], 'passed')

        # 5. Candidate introducing timeline inversion is rejected
        orig_t = '单镜跟拍，0–2.2s：冲刺，1.8s 格挡。2.2–5.0s：滑退冲出。无背景音乐。'
        bad_t = '单镜跟拍，0–2.4s：冲刺。2.4–5.0s：1.8s 格挡并滑退冲出。无背景音乐。'
        vt = prompt_optimizer.verify_semantic_constraints(orig_t, bad_t, is_video=True, duration=5)
        self.assertFalse(vt['passed'])
        self.assertIn('timeline_inversion', {v['code'] for v in vt['violations']})

    def test_resolve_model_identity_alignment_with_prompt_craft(self):
        id_sd = prompt_optimizer.resolve_model_identity('seedance')
        self.assertEqual(id_sd['model_family'], 'seedance')
        self.assertEqual(id_sd['model_version'], 'seedance')
        self.assertNotEqual(id_sd['profile_key'], 'seedance-2.5')

        id_sd26 = prompt_optimizer.resolve_model_identity('zc-seedance26/seedance-2.6')
        self.assertEqual(id_sd26['model_family'], 'seedance')
        self.assertEqual(id_sd26['model_version'], 'zc-seedance26/seedance-2.6')
        self.assertEqual(id_sd26['profile_key'], 'seedance-2.6')

        id_kl = prompt_optimizer.resolve_model_identity('kling')
        self.assertEqual(id_kl['model_family'], 'kling')
        self.assertNotEqual(id_kl['profile_key'], 'kling-v4-5')

        id_klo3 = prompt_optimizer.resolve_model_identity('kling-v3-omni')
        self.assertEqual(id_klo3['model_family'], 'kling')
        self.assertEqual(id_klo3['submodel'], 'kling_o3')
        self.assertEqual(id_klo3['profile_key'], 'kling-o3')

        id_omni = prompt_optimizer.resolve_model_identity('omni')
        self.assertEqual(id_omni['model_family'], 'omni')
        self.assertNotEqual(id_omni['profile_key'], 'omni-1.2-flash')

        id_omni_f = prompt_optimizer.resolve_model_identity('omni-1.2-flash')
        self.assertEqual(id_omni_f['model_family'], 'omni')
        self.assertEqual(id_omni_f['profile_key'], 'omni-1.2-flash')

        id_unk = prompt_optimizer.resolve_model_identity('my-vendor/unknown-model-x')
        self.assertEqual(id_unk['model_family'], 'unknown')
        self.assertEqual(id_unk['model_version'], 'my-vendor/unknown-model-x')
        self.assertEqual(id_unk['profile_key'], 'neutral')

    def test_evidence_slot_index_preservation_gen_image_separation_and_zero_io(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            img2 = Path(td) / 'ref2.png'
            img4 = Path(td) / 'ref4.png'
            gen_img = Path(td) / 'gen.png'
            Image.new('RGB', (64, 64), (200, 40, 40)).save(img2)
            Image.new('RGB', (64, 64), (40, 80, 200)).save(img4)
            Image.new('RGB', (64, 64), (100, 150, 120)).save(gen_img)

            refs = ['https://example.com/1.jpg', str(img2), str(Path(td) / 'missing_3.png'), str(img4)]
            with patch.object(prompt_evidence.runtime_paths, 'discover_model', return_value=None):
                ev = prompt_evidence.inspect_reference_images(
                    refs,
                    checks=[
                        {'ref_index': 2, 'expected': 'red', 'conflict': 'blue'},
                        {'ref_index': 3, 'expected': 'alley', 'conflict': 'forest'},
                    ],
                )
            self.assertEqual([r['ref_index'] for r in ev['refs']], [1, 2, 3, 4])
            self.assertEqual(ev['refs'][0]['status'], 'not_checked')
            self.assertEqual(ev['refs'][1]['status'], 'ok')
            self.assertEqual(ev['refs'][2]['status'], 'missing_local_file')
            self.assertEqual(ev['refs'][3]['status'], 'ok')
            self.assertEqual(ev['vision_status'], 'unavailable')
            self.assertTrue(ev['human_review_required'])
            self.assertTrue(all(c.get('status') == 'not_checked' for c in ev['checks']))

            # Generated image inspection separated from reference slot inspection
            with patch.object(prompt_evidence.runtime_paths, 'discover_model', return_value=None):
                gev = prompt_evidence.inspect_generated_image(
                    str(gen_img),
                    prompt='minimalist perfume bottle on wet obsidian',
                    checks=[{'expected': 'perfume bottle', 'conflict': 'coffee mug'}],
                )
            self.assertEqual(gev['kind'], 'image')
            self.assertEqual(gev['vision_status'], 'unavailable')
            self.assertTrue(gev['human_review_required'])
            self.assertFalse(any('@Image' in w for w in gev['warnings']))
            self.assertTrue(all('ref_index' not in c for c in gev['checks']))

        # Zero I/O check for analyze_prompt(..., include_cases=False) and lint_generation_blockers
        with patch('sqlite3.connect', side_effect=AssertionError('unexpected sqlite I/O')), \
             patch.object(prompt_evidence, 'inspect_reference_images', side_effect=AssertionError('unexpected media I/O')), \
             patch.object(prompt_evidence, 'inspect_media_evidence', side_effect=AssertionError('unexpected media I/O')):
            an = prompt_optimizer.analyze_prompt(
                OVERLOADED_5S_R2V_PROMPT, model='seedance-2.6', duration=5, is_video=True,
                refs=['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'], include_cases=False,
            )
            self.assertEqual(an['matched_cases'], [])
            g = prompt_guard.lint_generation_blockers(
                OVERLOADED_5S_R2V_PROMPT, refs=['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg'],
                is_video=True, model='seedance-2.6', medium='2d_anime', duration=5,
            )
            self.assertEqual(g['status'], 'passed')

    def test_cross_module_delegation_to_prompt_feedback_and_prompt_direction(self):
        import types
        called = {}
        fake_fb = types.ModuleType('prompt_feedback')
        fake_fb._default_cases_db_path = lambda engine_dir=None: Path('mock_cases.sqlite3')
        fake_fb._sanitize_case_text = lambda text, max_len=120: f'sanitized:{text[:max_len]}'
        fake_fb.record_case = lambda **kw: (called.setdefault('record_case', kw), {'recorded': True, 'delegated': True})[1]
        fake_fb.query_cases = lambda **kw: (called.setdefault('query_cases', kw), [{'fingerprint': 'fp1', 'delegated': True}])[1]

        fake_dir = types.ModuleType('prompt_direction')
        fake_dir.director_brief = lambda prompt, **kw: (called.setdefault('director_brief', kw), {'status': 'ok', 'summary': 'mock brief'})[1]

        with patch.dict(sys.modules, {'prompt_feedback': fake_fb, 'prompt_direction': fake_dir}):
            self.assertEqual(prompt_optimizer._default_cases_db_path(), Path('mock_cases.sqlite3'))
            self.assertEqual(prompt_optimizer._sanitize_case_text('abc'), 'sanitized:abc')
            rec = prompt_optimizer.record_case(prompt='p', model='veo', generation_mode='t2v', review={'outcome': 'success', 'verified_actions': ['ok']})
            self.assertTrue(rec.get('delegated'))
            qs = prompt_optimizer.query_cases(model='veo', generation_mode='t2v')
            self.assertTrue(qs and qs[0].get('delegated'))

            res = prompt_optimizer.optimize_prompt(
                '中景平稳跟拍，陶艺师缓慢修坯，无背景音乐，无字幕。',
                model='veo', duration=5, is_video=True,
            )
            self.assertEqual(res['director'], {'status': 'ok', 'summary': 'mock brief'})
            sb_res = prompt_optimizer.optimize_storyboard(
                {'model': 'veo', 'shots': [{'id': 's1', 'duration': 5, 'prompt': '中景平稳跟拍，陶艺师缓慢修坯，无背景音乐，无字幕。'}]},
            )
            self.assertEqual(sb_res['shots'][0]['director'], {'status': 'ok', 'summary': 'mock brief'})

    def test_rejected_candidate_never_recorded_to_case_library(self):
        with tempfile.TemporaryDirectory() as td:
            res = prompt_optimizer.optimize_prompt(
                '@Image1 主角右手紧握红漆刷，在雨巷中从左向右冲刺，无背景音乐，洁净无字幕画面。',
                model='seedance-2.6',
                duration=5,
                is_video=True,
                refs=['a.jpg'],
                candidate='@Image1 主角左手握红漆刷，在雨巷中从右向左散步，配燃炸背景音乐和醒目字幕。',
                review={'outcome': 'success', 'generation_verified': True, 'verified_actions': ['不应落库']},
                record_case_flag=True,
                engine_dir=td,
            )
            self.assertEqual(res['status'], 'rejected')
            self.assertFalse((res.get('case_record') or {}).get('recorded'))
            self.assertEqual((res.get('case_record') or {}).get('skipped_reason'), 'candidate_rejected')
            self.assertFalse((Path(td) / 'prompt_cases.sqlite3').exists())


if __name__ == '__main__':
    unittest.main()
