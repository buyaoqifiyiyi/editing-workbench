"""Unit tests for autonomous intent-driven edit decisions, default entry-point wiring, and try-edit."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for _p in (str(ROOT / 'src'), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from openedit_engine import api  # noqa: E402
import canvas_store  # noqa: E402
import edit_decisions  # noqa: E402
import editorial_ops  # noqa: E402
import knowledge_router  # noqa: E402
import open_engine  # noqa: E402
import prompt_craft  # noqa: E402
import runtime_core as core  # noqa: E402


def _make_tiny_video(dst: Path, duration: float = 3.0) -> Path:
    subprocess.run(
        [
            core.tool('ffmpeg'), '-v', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', f'color=c=#1e293b:s=320x180:r=30:d={duration}',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(dst),
        ],
        check=True, capture_output=True,
    )
    return dst


def _make_tiny_audio(dst: Path, duration: float = 4.0) -> Path:
    subprocess.run(
        [
            core.tool('ffmpeg'), '-v', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', f'anoisesrc=color=pink:amplitude=0.15:sample_rate=48000:duration={duration}',
            '-c:a', 'pcm_s16le', str(dst),
        ],
        check=True, capture_output=True,
    )
    return dst


class EditDecisionsRegressionTests(unittest.TestCase):
    def _intents(self, decisions):
        return [d.get('intent') for d in (decisions or []) if isinstance(d, dict)]

    def _by_intent(self, decisions, intent):
        for d in (decisions or []):
            if isinstance(d, dict) and d.get('intent') == intent:
                return d
        return None

    def test_seven_baseline_natural_language_briefs_without_effect_names(self):
        r1 = knowledge_router.route_knowledge(
            brief='这一拳落下去没分量，希望观众跟着一震，下一秒还看得清他的表情', stage='edit',
        )
        self.assertEqual(r1['executable_recipes'], [])
        d1 = self._by_intent(r1.get('edit_decisions'), 'impact_weight')
        self.assertIsNotNone(d1, r1.get('edit_decisions'))
        self.assertEqual(d1['recipe'], 'ink_impact_flash')
        self.assertIn('clip', d1['required_inputs'])
        self.assertIn(d1['state'], ('baseline', 'needs_input'))
        self.assertTrue(any('表情' in txt for txt in (d1['baseline'], d1['choice'], d1['fallback'])))

        r2 = knowledge_router.route_knowledge(
            brief='想让观众同时看清起跳、腾空和落地三个姿势，人在往前跑，之前的动作留在原地', stage='edit',
        )
        self.assertEqual(r2['executable_recipes'], [])
        d2 = self._by_intent(r2.get('edit_decisions'), 'pose_freeze_trail')
        self.assertIsNotNone(d2, r2.get('edit_decisions'))
        self.assertEqual(d2['recipe'], 'freeze_pose_trail')
        self.assertEqual(d2['state'], 'needs_input')
        self.assertNotIn('ghost_clone_echo', json.dumps(d2, ensure_ascii=False))

        r3 = knowledge_router.route_knowledge(
            brief='门还没开就先听见海浪，让观众知道他想起了那年夏天', stage='edit',
        )
        self.assertEqual(r3['executable_recipes'], [])
        d3 = self._by_intent(r3.get('edit_decisions'), 'j_cut_audio_lead')
        self.assertIsNotNone(d3)
        self.assertIsNone(d3['recipe'])

        r4 = knowledge_router.route_knowledge(
            brief='医生访谈要朴实，只剪掉停顿，保留原声，不做特效', stage='edit',
        )
        self.assertEqual(r4['executable_recipes'], [])
        d4 = self._by_intent(r4.get('edit_decisions'), 'clean_dialogue_trim')
        self.assertIsNotNone(d4)
        self.assertEqual(d4['state'], 'baseline')
        self.assertTrue(all(d.get('recipe') is None for d in r4.get('edit_decisions') or []))

        r5 = knowledge_router.route_knowledge(
            brief='片名像散落的碎方块从两边聚成清楚的字', stage='edit',
        )
        self.assertEqual(r5['executable_recipes'], [])
        d5 = self._by_intent(r5.get('edit_decisions'), 'pixel_title_converge')
        self.assertIsNotNone(d5)
        self.assertEqual(d5['recipe'], 'pixel_type_converge')
        self.assertEqual(d5.get('source_fidelity'), 'approximation')
        self.assertNotIn('像素汇聚', json.dumps(d5, ensure_ascii=False))

        r6 = knowledge_router.route_knowledge(
            brief='跑步的人冲出画面，片名留在他身后被肩膀挡住', stage='edit',
        )
        self.assertEqual(r6['executable_recipes'], [])
        d6 = self._by_intent(r6.get('edit_decisions'), 'subject_title_interleave')
        self.assertIsNotNone(d6)
        self.assertEqual(d6['recipe'], 'subject_interleave_stage')
        self.assertEqual(d6['state'], 'needs_input')

        r7 = knowledge_router.route_knowledge(
            brief='两个人一直在吵，等她没接话那一下，观众才知道她已经决定走了', stage='edit',
        )
        self.assertEqual(r7['executable_recipes'], [])
        d7 = self._by_intent(r7.get('edit_decisions'), 'reaction_hold')
        self.assertIsNotNone(d7)
        self.assertEqual(d7['state'], 'baseline')
        self.assertTrue(all(d.get('recipe') is None for d in r7.get('edit_decisions') or []))

    def test_polarity_false_positives_and_audit_review_edge_cases(self):
        # Ordinary jumping without multi-pose stay-in-place MUST NOT trigger freeze_pose_trail
        for q in ('街舞记录，起跳、腾空和落地一气呵成', '他纵身起跳，在空中转体后落地'):
            res = edit_decisions.decide(brief=q)
            self.assertNotIn('pose_freeze_trail', self._intents(res['decisions']), (q, res['decisions']))

        # Two separate shots MUST NOT merge into impact_weight
        res_split = edit_decisions.decide(brief='第一镜拍拳头的特写。第二镜地铁经过，观众跟着一震')
        self.assertNotIn('impact_weight', self._intents(res_split['decisions']), res_split['decisions'])

        # Negated actions must NOT suggest negated effects/cuts
        r_no_pix = edit_decisions.decide(brief='不要让碎方块从两边聚成片名，保持静态')
        self.assertNotIn('pixel_title_converge', self._intents(r_no_pix['decisions']), r_no_pix['decisions'])

        r_no_jcut = edit_decisions.decide(brief='不要先听见海浪再切到海边，要求声画同步')
        self.assertNotIn('j_cut_audio_lead', self._intents(r_no_jcut['decisions']), r_no_jcut['decisions'])

        r_no_react = edit_decisions.decide(brief='女主角沉默，保留停顿，不要切到她的反应')
        self.assertNotIn('reaction_hold', self._intents(r_no_react['decisions']), r_no_react['decisions'])

        r_no_imp = edit_decisions.decide(brief='打击感不用再加了，只有这句对白“更有分量”')
        self.assertEqual(r_no_imp['decisions'], [])

        # J-cut paraphrase with visual hold
        r_train = edit_decisions.decide(brief='先听到列车进站的提示音，画面还留在她手中的车票上')
        self.assertIn('j_cut_audio_lead', self._intents(r_train['decisions']), r_train['decisions'])

        # Explicit pivot & explicit single recipe
        r_piv = edit_decisions.decide(brief='不要黑白闪，只要定格残影拖尾')
        self.assertEqual(self._intents(r_piv['decisions']), ['pose_freeze_trail'])

        r_exp = edit_decisions.decide(brief='只在片名里用像素方块文字汇聚')
        self.assertIn('pixel_title_converge', self._intents(r_exp['decisions']))

        # Interview trimming phrased with "不要保留停顿"
        r_trim = edit_decisions.decide(brief='不要保留停顿，医生访谈去掉口误')
        self.assertIn('clean_dialogue_trim', self._intents(r_trim['decisions']))

        # Global VFX prohibition and audio-only / do-not-touch-picture constraints
        r_ban = edit_decisions.decide(brief='片名从散落的小方块拼出，禁止任何特效')
        self.assertTrue(all(d.get('recipe') is None for d in r_ban['decisions']))

        for aq in (
            '想看清他的脸，只动声音，别动画面，片名从碎方块聚成字',
            '片名像散落的方块拼成字，只换片尾音乐，别动字幕和画面',
        ):
            r_aud = edit_decisions.decide(brief=aq)
            self.assertTrue(all(d.get('recipe') is None and d.get('state') == 'hold' for d in r_aud['decisions']), (aq, r_aud['decisions']))
            self.assertTrue(all('不动' in d['action'] for d in r_aud['decisions']), (aq, r_aud['decisions']))

        # Missing metadata must hold, never masquerade as ready ('try')
        with patch.object(edit_decisions, 'get_recipe_metadata', return_value=None):
            r_nometa = edit_decisions.decide(brief='用多道错开的彩色横条扫过遮满屏幕完成轻快换场')
            d_nm = self._by_intent(r_nometa['decisions'], 'bar_wipe_transition')
            self.assertIsNotNone(d_nm)
            self.assertEqual(d_nm['state'], 'hold')
            self.assertIsNone(d_nm['recipe'])

    def test_all_14_registered_recipes_paraphrases_and_neutral_guards(self):
        self.assertEqual(edit_decisions.mapped_recipe_names(), {b['recipe'] for b in api._EXECUTABLE_RECIPE_BINDINGS})
        samples = [
            ('perspective_text_echo', '片名从远到近冲向镜头，在身后拖出层层立体轮廓'),
            ('ink_impact_flash', '重击砸下不够重，想让观众跟着一震，下一秒看清表情'),
            ('ribbed_glass_refraction', '镜头隔着竖条玻璃产生折光切片扭曲，当作情绪过渡'),
            ('cartoon_bar_wipe', '用多道错开的彩色横条扫过遮满屏幕完成轻快换场'),
            ('cutout_jitter_outline', '抠像人物周围加一圈手绘白边，像贴纸一样低帧率微微跳动'),
            ('freeze_pose_trail', '人往前跑时把起跳和落地几个姿势停在原地定格'),
            ('anime_flame', '在发力边缘叠加二次元分色手绘火焰火舌'),
            ('rgb_card_flip', '标题像翻牌板一样翻面切换成另一行字并带彩边错色'),
            ('suspended_type_strings', '片名每个字像被细线从上面吊起垂落并轻摆'),
            ('pixel_type_converge', '散落的小方块慢慢聚拢拼出清晰的标题字'),
            ('radial_speed_tunnel', '从画面中心向外爆射放射速度线并带环状冲击波'),
            ('twisted_ring_sculpture', '多层发光线环扭缠成旋转立体雕塑作为概念主视觉'),
            ('subject_interleave_stage', '人物跑过画面前方，大字藏在他身后被肩膀挡住'),
            ('text_video_knockout', '动态海浪实景画面只在粗体大字的笔画内部播放'),
        ]
        for expected_recipe, brief in samples:
            with self.subTest(recipe=expected_recipe):
                res = edit_decisions.decide(brief=brief, stage='edit')
                self.assertIn(expected_recipe, [d.get('recipe') for d in res['decisions'] if d.get('recipe')])

        for text in (
            '主角坐在玻璃窗前喝茶，桌上燃着壁炉火焰，手里翻书，戴着银色圆环戒指',
            '人物三视图设定图仅锁定外貌，白色立绘静态持枪',
            r'参考文件 C:\tmp\pixel_type_converge_ink_impact_flash.mov 和 https://example.com/freeze_pose_trail',
            '人物说：“你这一拳没分量，片名像碎方块一样散了。”',
        ):
            res = knowledge_router.route_knowledge(brief=text, stage='edit')
            self.assertEqual([d.get('recipe') for d in (res.get('edit_decisions') or []) if d.get('recipe')], [], text)

    def test_cross_shot_isolation_long_brief_tail_and_research_path(self):
        shots = [
            {'id': 'S1', 'action': '跑步的人冲过街角路口', 'dialogue': '这一拳没分量，片名像碎方块聚起来'},
            {'id': 'S2', 'action': '空旷海面远景，准备叠上极简片名'},
            {'id': 'S3', 'action': '这一拳砸在木桩上没分量，希望观众跟着一震但能看清表情，不做特效'},
        ]
        res_shots = knowledge_router.route_knowledge(shots=shots, stage='edit', include_per_shot=True)
        by_sid = {sr['id']: sr for sr in res_shots.get('shot_reviews') or []}
        self.assertNotIn('subject_title_interleave', self._intents(res_shots.get('edit_decisions')))
        self.assertEqual(by_sid['S1'].get('edit_decisions'), [])
        s3_impact = self._by_intent(by_sid['S3'].get('edit_decisions'), 'impact_weight')
        self.assertIsNotNone(s3_impact)
        self.assertIsNone(s3_impact['recipe'])

        filler = '清晨薄雾慢慢散开，街角面包店刚刚推开木门，路人陆续走过湿润的石板巷口，远处电车缓缓驶离车站。' * 7
        self.assertGreater(len(filler), 260)
        long_res = knowledge_router.route_knowledge(brief=filler + '结尾片名像无数散落的小方块聚拢成清晰的标题字。', stage='edit')
        self.assertIn('pixel_title_converge', self._intents(long_res.get('edit_decisions')))

        r_res = knowledge_router.route_knowledge(brief='这段回忆转场总觉得太平了，想让观众感到一种窒息压迫的晕眩错位感', stage='edit')
        d_res = self._by_intent(r_res.get('edit_decisions'), 'explore_unknown_craft')
        self.assertIsNotNone(d_res)
        self.assertEqual(d_res['state'], 'research')
        self.assertIsNone(d_res['recipe'])
        self.assertNotIn('<关键词>', d_res['action'])

    def test_tags_only_plan_cli_validate_and_structural_editorial_cues(self):
        with tempfile.TemporaryDirectory(prefix='oe-val-tags-') as tmp:
            root = Path(tmp)
            v1 = _make_tiny_video(root / 'v1.mp4', 2.0)
            v2 = _make_tiny_video(root / 'v2.mp4', 2.0)
            plan = {
                'schema_version': 2,
                'name': 'tags_and_editorial',
                'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [
                    {'path': str(v1), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'editorial': {'role': 'action'}},
                    {'path': str(v2), 'start': 2.0, 'duration': 2.0, 'track': 'video', 'editorial': {'role': 'reaction'}},
                ],
                'notes': ['edit_intent = pixel_title_converge', 'edit_intent = j_cut_audio_lead'],
            }
            p_path = root / 'plan.json'
            p_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')

            # Real CLI validate subprocess MUST return non-empty concrete decisions (catches open_engine arg bug)
            env = dict(os.environ)
            env['PYTHONPATH'] = str(ROOT / 'src')
            proc = subprocess.run(
                [sys.executable, '-I', '-B', '-X', 'utf8', '-m', 'openedit_engine', 'validate', '--plan', str(p_path)],
                cwd=str(root), env=env, capture_output=True, text=True, encoding='utf-8', timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            val_out = json.loads(proc.stdout)
            intents = self._intents(val_out.get('edit_decisions'))
            self.assertIn('reaction_hold', intents, val_out.get('edit_decisions'))
            self.assertIn('pixel_title_converge', intents, val_out.get('edit_decisions'))
            self.assertIn('j_cut_audio_lead', intents, val_out.get('edit_decisions'))

            # Non-overlapping clip alpha probe must NOT mark clip[0] freeze_pose_trail as 'try'
            plan_alpha = {
                'schema_version': 2, 'name': 'alpha_window_test', 'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [
                    {'path': str(v1), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'notes': ['edit_intent = pose_freeze_trail']},
                    {'path': str(v2), 'start': 5.0, 'duration': 2.0, 'track': 'overlay_fg'},
                ],
            }
            fake_probes = {str(v1): {'kind': 'video', 'has_alpha': False}, str(v2): {'kind': 'video', 'has_alpha': True}}
            decs_alpha = edit_decisions.for_plan(plan_alpha, fake_probes)
            self.assertEqual(decs_alpha[0]['state'], 'needs_input')

    def test_recommend_workflow_paper_edit_prompt_cleanliness_and_lazy_loading(self):
        with patch.object(api, '_load_overlay_recipes_metadata', side_effect=AssertionError('must stay lazy')):
            dec_only = edit_decisions.decide(brief='门还没开就先听见海浪，让观众知道他想起了那年夏天', stage='edit')
            self.assertEqual(self._intents(dec_only['decisions']), ['j_cut_audio_lead'])

        rt = prompt_craft.recommend_workflow(brief='门还没开就先听见海浪，让观众知道他想起了那年夏天', stage='edit')
        self.assertEqual(rt['genre_status'], 'undetermined')
        self.assertIn('j_cut_audio_lead', self._intents(rt.get('edit_decisions')))

        compiled = prompt_craft.compile_shot_prompt({
            'model': 'veo', 'subject': '一名年轻女性站在窗前', 'action': '缓慢转头看向窗外雨滴',
            'dialogue': '片名像散落的碎方块聚成字，这一拳没分量',
        })
        self.assertNotIn('pixel_type_converge', compiled['prompt'])
        self.assertNotIn('edit_intent', compiled['prompt'])
        self.assertEqual([d.get('recipe') for d in compiled['knowledge_review'].get('edit_decisions') or [] if d.get('recipe')], [])

        pe = prompt_craft.scaffold_paper_edit([
            {'id': 'S1', 'duration': 3.0, 'action': '走廊门还没推开就先听见海浪声，引出夏天回忆'},
            {'id': 'S1', 'duration': 4.0, 'action': '两人争执后她沉默没接话，观众读出她决定离开'},
        ])
        self.assertIn('j_cut_audio_lead', self._intents(pe['timeline_beats'][0]['edit_decisions']))
        self.assertIn('reaction_hold', self._intents(pe['timeline_beats'][1]['edit_decisions']))

    def test_try_edit_ec_overlay_j_l_cut_and_all_strict_guards(self):
        with tempfile.TemporaryDirectory(prefix='oe-try-edit-') as tmp:
            root = Path(tmp)
            v1 = _make_tiny_video(root / 'shot1.mp4', 2.0)
            v2 = _make_tiny_video(root / 'shot2.mp4', 2.5)
            sfx = _make_tiny_audio(root / 'waves.wav', 4.5)
            sfx_early = _make_tiny_audio(root / 'room.wav', 4.5)
            music = _make_tiny_audio(root / 'bgm.wav', 4.5)

            base_plan = {
                'schema_version': 2,
                'name': 'try_edit_base',
                'canvas': {'width': 1280, 'height': 720, 'fps': 30},
                'clips': [
                    {'path': str(v1), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'reason': '走廊等门开'},
                    {'path': str(v2), 'start': 2.0, 'duration': 2.5, 'track': 'video', 'reason': '海边片名开场'},
                ],
                'audio': [
                    {'path': str(sfx), 'start': 2.0, 'duration': 2.0, 'source_in': 1.2, 'track': 'sfx'},
                    {'path': str(sfx_early), 'start': 0.0, 'duration': 2.0, 'source_in': 0.0, 'track': 'ambient'},
                    {'path': str(music), 'start': 0.0, 'duration': 4.0, 'source_in': 0.0, 'track': 'music-bed'},
                ],
                'captions': [{'text': '自定义轨字幕', 'start': 0.2, 'duration': 1.5, 'track': 'sub_main'}],
                'layer_order': ['video', 'sub_main', 'sfx', 'ambient', 'music-bed'],
            }
            plan_path = root / 'edit-plan.json'
            plan_path.write_text(json.dumps(base_plan, ensure_ascii=False, indent=2), encoding='utf-8')
            orig_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()

            def _call(out_name, brief, clip_idx=1, inputs=None, plan_p=None):
                out_p = root / out_name
                res = editorial_ops.run_try_edit(type('A', (), {
                    'plan': str(plan_p or plan_path), 'out': str(out_p), 'brief': brief,
                    'clip_index': clip_idx, 'inputs': json.dumps(inputs, ensure_ascii=False) if isinstance(inputs, dict) else inputs,
                })())
                return res, out_p

            # 1. Advice-only never writes file
            res, p = _call('adv.json', '只要建议，片名像散落的碎方块从两边聚成清楚的字', inputs={'text': '归潮'})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            # 2. Multi-variable competing request (audio + visual) refused
            res, p = _call('multi.json', '门还没开就先听见海浪，同时片名像散落的碎方块聚成字', inputs={'text': '归潮'})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            # 3. EC pixel_type_converge writes clip-scoped notes and puts overlay below custom caption track 'sub_main'
            res, ec_out = _call('cand_pixel.json', '片名像散落的碎方块从两边聚成清楚的字', clip_idx=1, inputs={'text': '归潮'})
            self.assertEqual(res['status'], 'passed', res)
            cand = json.loads(ec_out.read_text(encoding='utf-8'))
            self.assertLess(cand['layer_order'].index(cand['overlays'][0]['track']), cand['layer_order'].index('sub_main'))
            self.assertTrue(any('edit_intent = pixel_title_converge' in n for n in cand['clips'][1]['notes']))
            self.assertTrue(any('try_edit_meta = ec_overlay|' in n for n in cand['clips'][1]['notes']))

            # 4. Real J-cut & Real L-cut both succeed cleanly across cut 2.0s
            res_j, j_out = _call('cand_jcut.json', '门还没开就先听见海浪，让观众知道他想起了那年夏天', clip_idx=1, inputs={'audio_index': 0, 'offset_sec': 0.6})
            self.assertEqual(res_j['status'], 'passed', res_j)
            j_doc = json.loads(j_out.read_text(encoding='utf-8'))
            self.assertAlmostEqual(j_doc['audio'][0]['start'], 1.4, places=3)
            self.assertAlmostEqual(j_doc['audio'][0]['source_in'], 0.6, places=3)
            self.assertTrue(any('try_edit_meta = audio_bridge|audio_index=0|cut=2.000|offset=0.600' in n for n in j_doc['clips'][1]['notes']))

            res_l, l_out = _call('cand_lcut.json', '画面已经切到空站台，上一场环境声继续延续到新画面', clip_idx=0, inputs={'audio_index': 1, 'offset_sec': 0.7})
            self.assertEqual(res_l['status'], 'passed', res_l)
            l_doc = json.loads(l_out.read_text(encoding='utf-8'))
            self.assertAlmostEqual(l_doc['audio'][1]['duration'], 2.7, places=3)

            # 5. Misaligned audio (audio[1] starts at 0.0, not cut 2.0), unknown track 'music-bed', single-clip wipe, flip missing back_text, unaligned impact
            res, p = _call('bad_align.json', '门还没开就先听见海浪，让观众知道他想起了那年夏天', clip_idx=1, inputs={'audio_index': 1, 'offset_sec': 0.5})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            res, p = _call('bad_trk.json', '门还没开就先听见海浪，让观众知道他想起了那年夏天', clip_idx=1, inputs={'audio_index': 2, 'offset_sec': 0.5})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            res, p = _call('bad_wipe.json', '用多道错开的彩色横条扫过遮满屏幕完成轻快换场', clip_idx=0, inputs={'start': 0.0, 'duration': 0.8})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            res, p = _call('bad_flip.json', '标题像翻牌板一样翻面切换成另一行字并带彩边错色', clip_idx=1, inputs={'text': '开篇'})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            res, p = _call('bad_imp.json', '这一拳落下去没分量，希望观众跟着一震，下一秒还看得清他的表情', clip_idx=1, inputs={'duration': 0.4})
            self.assertEqual((res['status'], p.exists()), ('no_change', False))

            # 6. Original plan untouched throughout
            self.assertEqual(hashlib.sha256(plan_path.read_bytes()).hexdigest(), orig_sha)

    def test_canvas_export_writes_compact_edit_intent_tag_only(self):
        with tempfile.TemporaryDirectory(prefix='oe-canvas-intent-') as tmp:
            root = Path(tmp)
            eng_dir = root / 'engine'
            clip_p = _make_tiny_video(root / 'v1.mp4', 2.0)
            proj = canvas_store.create_project('intent_demo', engine_dir=eng_dir)
            pid = proj['project']['id']
            canvas_store.upsert_node(
                pid, 'S1', kind='video', title='镜头 01',
                prompt='两个人一直在吵，等她没接话那一下，观众才知道她已经决定走了',
                file_path=str(clip_p), duration=2.0, engine_dir=eng_dir,
            )
            canvas_store.update_node(pid, 'S1', approved=True, engine_dir=eng_dir)
            out_plan = root / 'exported-plan.json'
            canvas_store.export_edit_plan(pid, out_plan, engine_dir=eng_dir)
            doc = json.loads(out_plan.read_text(encoding='utf-8'))
            self.assertIn('edit_intent = reaction_hold', doc['clips'][0]['notes'])
            self.assertFalse(any('两个人一直在吵' in n for n in doc['clips'][0]['notes']))


if __name__ == '__main__':
    unittest.main()
