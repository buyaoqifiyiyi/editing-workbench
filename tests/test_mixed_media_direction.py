"""Tests for mixed-media creative direction guide, planning updates, prompt_craft mixed-media fields, and BM25 retrieval."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Args
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SCRIPTS = SRC / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(SRC), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from openedit_engine import api  # noqa: E402
import prompt_craft  # noqa: E402


INTERNAL_MM_KEYS = (
    'prep_action', 'interaction_anchor', 'contact_zone', 'physical_feedback',
    'motion_in', 'motion_out', 'clean_margin', 'transition_bridge',
    'collage_form', 'composition_mode', 'camera_motion_family',
    'intentional_motif_repeat',
)
TOOL_LEAK_TERMS = ('blender', 'effectcraft', 'filmcraft', 'sam2', 'prores', 'openedit', 'json')


class MixedMediaDirectionTests(unittest.TestCase):
    def test_mixed_media_guide_readable_bounded_and_grounded(self):
        text = api.read_guide('reference/mixed-media-direction')
        raw_bytes = text.encode('utf-8')
        self.assertGreater(len(raw_bytes), 4000)
        self.assertLess(len(raw_bytes), 262144)

        # Must not leak private local workspace or drive paths.
        for forbidden in ('D:\\', 'C:\\Users\\', 'taoagou-study', '逐条拆解.md'):
            self.assertNotIn(forbidden, text)

        # Core method sections & three-stage pure open-source chain.
        for expected in (
            '实物桌面', '漫画分镜', '微缩场景', '界面拼贴', '立体空间',
            '材质拼贴', '动态海报', '多重时间', '镜面拼贴', '实景破框',
            '尺度变化', '空间破界', '材质与功能转化', '物理/重力变化',
            '媒介转换', '控制反转', '叙事回收',
            '拔刀变装', '掌心接物', '接触阴影', '环境反射', '光包裹',
            '2D 平面单应追踪', 'Blender 原生 3D Camera Solver',
            'EffectCraft', '.ecproj', 'FilmCraft', '.fcproj', 'ProRes 4444 RGBA',
            '裸片成立测试', '动态小样',
        ):
            self.assertIn(expected, text, expected)

        # Representative verified reference URLs from the case study.
        for vid_id in (
            '7061611791909948685',  # #003
            '7701279256633969956',  # #008
            '7683191197351606248',  # #010
            '7666837119595236608',  # #015
            '7653872050708253962',  # #020
            '7651353960132922639',  # #021
            '7620099616037424425',  # #033
            '7463569125885922598',  # #071
            '7462432396273585423',  # #073
            '7403687949323291944',  # #081
            '7399189590298414363',  # #084
            '7381522940170472744',  # #087
            '7230450175792270650',  # #129
            '7078561780884196639',  # #204
        ):
            self.assertIn(f'https://www.douyin.com/video/{vid_id}', text)

    def test_planning_guide_routes_mixed_media_and_stylized_frame_exception(self):
        planning = api.read_guide('planning')
        self.assertLessEqual(len(planning.encode('utf-8')), 18000)
        self.assertIn('reference/mixed-media-direction', planning)
        self.assertIn('风格化叙事边框', planning)
        self.assertIn('漫画分镜跨格', planning)
        self.assertIn('.ecproj', planning)
        self.assertIn('.fcproj', planning)
        self.assertIn('Blender', planning)

    def test_prompt_craft_mixed_media_compile_no_internal_leakage(self):
        # Chinese compilation
        zh_res = prompt_craft.compile_shot_prompt({
            'model': 'veo',
            'medium': 'live_action',
            'lang': 'zh',
            'scale': 'mcu',
            'camera_move': 'dolly_in',
            'subject': '黑短发少女单手抬起',
            'action': '接住空中坠落的物件',
            'environment': '纯白极简影棚',
            'lighting': 'soft_natural',
            'prep_action': '提前张开右手并抬眼仰视上方',
            'interaction_anchor': '右手掌心中央',
            'contact_zone': '指腹与掌心凹槽',
            'physical_feedback': '接住瞬间手腕微沉、重心轻压且发丝顺势微扬',
            'motion_in': '画面上方',
            'motion_out': '画面左下角',
            'clean_margin': '右侧三分之一区域',
            'transition_bridge': '旋腕擦过镜头形成自然遮挡',
            'collage_form': '实景破框',
            'composition_mode': '偏轴留白',
            'camera_motion_family': 'push_in',
            'duration': 5,
        })
        self.assertEqual(zh_res['status'], 'passed')
        self.assertEqual(zh_res['warnings'], [], zh_res['warnings'])
        self.assertIn('提前张开右手并抬眼仰视上方', zh_res['prompt'])
        self.assertIn('右手掌心中央', zh_res['prompt'])
        self.assertIn('手腕微沉', zh_res['prompt'])
        self.assertIn('右侧三分之一区域', zh_res['prompt'])
        lower_zh = zh_res['prompt'].lower()
        for key in INTERNAL_MM_KEYS:
            self.assertNotIn(key, lower_zh)
        for tool in TOOL_LEAK_TERMS:
            self.assertNotIn(tool, lower_zh)
        self.assertNotIn('实景破框', zh_res['prompt'])
        self.assertNotIn('push_in', lower_zh)
        self.assertIn('mixed_media_spec', zh_res)

        # English compilation
        en_res = prompt_craft.compile_shot_prompt({
            'model': 'seedance',
            'medium': 'live_action',
            'lang': 'en',
            'scale': 'ms',
            'camera_move': 'static_hold',
            'subject': 'a dancer in a white shirt',
            'action': 'catches a falling object',
            'environment': 'sunlit studio floor',
            'lighting': 'soft_natural',
            'prep_action': 'raising her open palm and looking upward',
            'interaction_anchor': 'center of her right palm',
            'physical_feedback': 'a subtle wrist dip and shoulder recoil',
            'motion_in': 'top frame',
            'motion_out': 'lower right',
            'clean_margin': 'left third of the frame',
            'transition_bridge': 'a sweeping sleeve wipe across frame',
            'collage_form': 'frame_break',
            'composition_mode': 'asymmetric_margin',
            'camera_motion_family': 'locked_static',
            'duration': 5,
        })
        self.assertEqual(en_res['status'], 'passed')
        lower_en = en_res['prompt'].lower()
        self.assertIn('raising her open palm', lower_en)
        self.assertIn('center of her right palm', lower_en)
        self.assertIn('subtle wrist dip', lower_en)
        self.assertIn('left third of the frame', lower_en)
        for key in INTERNAL_MM_KEYS:
            self.assertNotIn(key, lower_en)
        for tool in TOOL_LEAK_TERMS:
            self.assertNotIn(tool, lower_en)

    def test_prompt_craft_missing_interaction_feedback_and_prep_warnings(self):
        missing_both = prompt_craft.compile_shot_prompt({
            'model': 'veo',
            'medium': 'live_action',
            'lang': 'zh',
            'camera_move': 'static_hold',
            'subject': '少女伸手站在纯白棚内',
            'interaction_anchor': '掌心中央',
            'duration': 4,
        })
        self.assertTrue(
            any('without physical_feedback' in w for w in missing_both['warnings']),
            missing_both['warnings'],
        )
        self.assertTrue(
            any('without prep_action' in w for w in missing_both['warnings']),
            missing_both['warnings'],
        )

        missing_anchor = prompt_craft.compile_shot_prompt({
            'model': 'veo',
            'medium': 'live_action',
            'lang': 'zh',
            'camera_move': 'static_hold',
            'subject': '少女微蹲',
            'physical_feedback': '双膝微屈承重下沉',
            'duration': 4,
        })
        self.assertTrue(
            any('without interaction_anchor/contact_zone' in w for w in missing_anchor['warnings']),
            missing_anchor['warnings'],
        )

        missing_dir = prompt_craft.compile_shot_prompt({
            'model': 'veo',
            'medium': 'live_action',
            'lang': 'zh',
            'camera_move': 'static_hold',
            'subject': '少女挥袖',
            'transition_bridge': '宽袖横向擦屏过渡',
            'duration': 4,
        })
        self.assertTrue(
            any('without motion_in/motion_out' in w for w in missing_dir['warnings']),
            missing_dir['warnings'],
        )

    def test_mixed_media_diversity_repetition_and_motif_exemption(self):
        repeated_shots = [
            {
                'id': 'M1',
                'model': 'veo',
                'camera_move': 'dolly_in',
                'subject': '少女低头看手机',
                'prep_action': '指尖轻点屏幕',
                'interaction_anchor': '手机屏幕中央',
                'physical_feedback': '眼神骤然放大并肩部微震',
                'collage_form': 'ui_container',
                'composition_mode': 'centered_frame',
                'camera_motion_family': 'push_in',
                'duration': 4,
            },
            {
                'id': 'M2',
                'model': 'veo',
                'camera_move': 'dolly_in',
                'subject': '少女站在地图地标之间',
                'prep_action': '侧身抬手指向高楼',
                'interaction_anchor': '前景楼宇边缘',
                'physical_feedback': '衣摆随高空风势轻扬',
                'collage_form': 'ui_container',
                'composition_mode': 'centered_frame',
                'camera_motion_family': 'push_in',
                'duration': 4,
            },
        ]
        res_rep = prompt_craft.compile_storyboard(repeated_shots, genre='mixed-media', quick=True)
        self.assertIn('mixed_media_audit', res_rep)
        mm_audit = res_rep['mixed_media_audit']
        self.assertTrue(mm_audit['active'])
        repeated_fields = {item['field'] for item in mm_audit['diversity_repeats']}
        self.assertEqual(repeated_fields, {'collage_form', 'composition_mode', 'camera_motion_family'})
        self.assertTrue(any('Mixed-media diversity warning' in w for w in res_rep['warnings']))

        # Setting intentional_motif_repeat=True on M2 exempts adjacent repeats.
        exempt_shots = [dict(repeated_shots[0]), {**repeated_shots[1], 'intentional_motif_repeat': True}]
        res_ex = prompt_craft.compile_storyboard(exempt_shots, genre='mixed-media', quick=True)
        mm_ex = res_ex['mixed_media_audit']
        self.assertEqual(mm_ex['diversity_repeats'], [])
        self.assertEqual(len(mm_ex['exempted_repeats']), 3)
        self.assertFalse(any('Mixed-media diversity warning' in w for w in res_ex['warnings']))

        # Also verify CLI cmd_lint path on shots JSON.
        with tempfile.TemporaryDirectory() as tmp:
            shots_path = Path(tmp) / 'mm_shots.json'
            shots_path.write_text(json.dumps({'genre': 'mixed-media', 'shots': repeated_shots}, ensure_ascii=False), encoding='utf-8')
            lint_res = prompt_craft.cmd_lint(Args(
                prompt=None, model=None, submodel=None, medium=None, duration=None, aspect=None,
                has_initial_frame=False, has_end_frame=False, is_video=False, strict_camera=False,
                strict_richness=False, viral_discipline=False, ref=[], reference_strategy=None,
                back_to_front_reveal=False, cast_bible=None, shots=str(shots_path),
                audit_narrative=False, viral_gate=False, triad_gate=False, paper_edit_out=None,
                workflow_mode=None, genre=None, quick=True,
            ))
            self.assertIn('mixed_media_audit', lint_res)
            self.assertTrue(any('Mixed-media diversity warning' in w for w in lint_res['warnings']))
            self.assertIn('reference/mixed-media-direction', lint_res['action_card']['must_read_guides'])

    def test_non_mixed_media_storyboard_zero_interference_and_workflow_route(self):
        # Catalog count stays backwards-compatible (11 canonical genres).
        self.assertEqual(len(prompt_craft.list_catalog('all')['genres']), 11)

        # Ordinary storyboard receives zero mixed-media interference.
        plain_shots = [
            {
                'id': 'S1', 'scene_id': 'cafe', 'lighting': 'soft_natural', 'model': 'veo',
                'camera_move': 'dolly_in', 'subject': '女孩端起陶瓷杯轻啜咖啡', 'duration': 4,
            },
            {
                'id': 'S2', 'scene_id': 'cafe', 'lighting': 'soft_natural', 'model': 'veo',
                'start_frame_from': 's1_tail.png', 'camera_move': 'dolly_in',
                'subject': '窗外雨滴滑落玻璃表面', 'duration': 4,
            },
        ]
        plain_res = prompt_craft.compile_storyboard(plain_shots, genre='corporate_promo', quick=True)
        self.assertEqual(plain_res['status'], 'passed')
        self.assertNotIn('mixed_media_audit', plain_res)
        self.assertFalse(any('Mixed-media' in w for w in plain_res['warnings']))
        for s in plain_res['shots']:
            self.assertNotIn('mixed_media_spec', s)

        # recommend_workflow safely supports mixed-media and mixed_media.
        for alias in ('mixed-media', 'mixed_media'):
            route = prompt_craft.recommend_workflow(alias, shot_role='complex_vfx')
            self.assertEqual(route['status'], 'passed')
            self.assertEqual(route['genre'], 'mixed_media')
            self.assertEqual(route['workflow_mode'], 'hybrid_precision')
            self.assertIn('reference/mixed-media-direction', route['action_card']['must_read_guides'])
            self.assertIn('EffectCraft', route['shot_role_advice'])
            rules = route['action_card']['rules']
            self.assertTrue(any('主道具移除测试' in r for r in rules), rules)
            for expected_rule in route['anti_stiffness_rules']:
                self.assertIn(expected_rule, rules)

    def test_mixed_media_consequence_reminder_edges_and_suppression(self):
        base_two_shots = [
            {
                'id': 'C1',
                'model': 'veo',
                'camera_move': 'dolly_in',
                'subject': '女孩停在雨夜玻璃橱窗前',
                'action': '伸手掀开橱窗上的湿纸海报',
                'prep_action': '先抬眼盯住海报卷边再伸出右手',
                'interaction_anchor': '右手食指与湿纸卷边',
                'physical_feedback': '指尖发力微绷且腕部向后轻拉',
                'collage_form': 'material_collage',
                'composition_mode': 'asymmetric_margin',
                'camera_motion_family': 'push_in',
                'duration': 4,
            },
            {
                'id': 'C2',
                'model': 'veo',
                'camera_move': 'static_hold',
                'subject': '女孩低头站在暖光室内地板上',
                'action': '抬手举起掌中物体观察',
                'prep_action': '先收步稳住重心再抬手平视',
                'contact_zone': '左手掌心凹槽',
                'physical_feedback': '掌心微沉且视线锁定手中物件',
                'collage_form': 'frame_break',
                'composition_mode': 'centered_frame',
                'camera_motion_family': 'locked_static',
                'duration': 4,
            },
        ]

        # 1) Two distinct interactive shots with full physical_feedback but no consequence -> exactly ONE reminder, non-blocking, zero leakage.
        res = prompt_craft.compile_storyboard(base_two_shots, genre='mixed-media', quick=True)
        self.assertEqual(res['status'], 'passed')
        self.assertEqual(res['errors'], [])
        conseq_warnings = [w for w in res['warnings'] if 'Mixed-media consequence warning' in w]
        self.assertEqual(len(conseq_warnings), 1, res['warnings'])
        self.assertIn('C1', conseq_warnings[0])
        self.assertIn('C2', conseq_warnings[0])
        for shot_out in res['shots']:
            lower_p = shot_out['prompt'].lower()
            for leaked in ('beat_change', 'state_after', 'delete_loss', 'dramatic_event', 'narrative_beat', 'consequence'):
                self.assertNotIn(leaked, lower_p)

        # Default (non-quick) compile_storyboard and cmd_lint also pass through the single reminder without blocking.
        res_default = prompt_craft.compile_storyboard(base_two_shots, genre='mixed-media')
        self.assertEqual(res_default['status'], 'passed')
        self.assertEqual(
            len([w for w in res_default['warnings'] if 'Mixed-media consequence warning' in w]),
            1,
            res_default['warnings'],
        )
        with tempfile.TemporaryDirectory() as tmp:
            shots_path = Path(tmp) / 'mm_conseq.json'
            shots_path.write_text(
                json.dumps({'genre': 'mixed-media', 'shots': base_two_shots}, ensure_ascii=False),
                encoding='utf-8',
            )
            lint_default = prompt_craft.cmd_lint(Args(
                prompt=None, model=None, submodel=None, medium=None, duration=None, aspect=None,
                has_initial_frame=False, has_end_frame=False, is_video=False, strict_camera=False,
                strict_richness=False, viral_discipline=False, ref=[], reference_strategy=None,
                back_to_front_reveal=False, cast_bible=None, shots=str(shots_path),
                audit_narrative=False, viral_gate=False, triad_gate=False, paper_edit_out=None,
                workflow_mode=None, genre=None, quick=False,
            ))
            self.assertEqual(lint_default['status'], 'passed')
            self.assertEqual(
                len([w for w in lint_default['warnings'] if 'Mixed-media consequence warning' in w]),
                1,
                lint_default['warnings'],
            )

        # 2) Whitespace/None consequence fields AND a non-interactive shot's beat_change must NOT mask missing interactive consequence.
        blank_and_non_interactive = [
            {
                'id': 'C0',
                'model': 'veo',
                'camera_move': 'static_hold',
                'subject': '空街雨滴落入水洼',
                'beat_change': '路灯闪烁预示夜雨转急',
                'duration': 3,
            },
            {**base_two_shots[0], 'beat_change': '   ', 'state_after': '\t\n', 'delete_loss': None},
            dict(base_two_shots[1]),
        ]
        res_blank = prompt_craft.compile_storyboard(blank_and_non_interactive, genre='mixed-media', quick=True)
        self.assertEqual(
            len([w for w in res_blank['warnings'] if 'Mixed-media consequence warning' in w]),
            1,
            res_blank['warnings'],
        )

        # 3) Declaring ANY supported consequence field on ONE key interactive shot clears the reminder (and never leaks into prompt).
        for field_name in ('beat_change', 'state_after', 'delete_loss', 'dramatic_event', 'narrative_beat'):
            solved = [{**base_two_shots[0], field_name: '扯下海报露出干爽室内入口，女孩顺势跨入且手里留有街景纸角'}, dict(base_two_shots[1])]
            res_ok = prompt_craft.compile_storyboard(solved, genre='mixed-media', quick=True)
            self.assertFalse(
                any('Mixed-media consequence warning' in w for w in res_ok['warnings']),
                (field_name, res_ok['warnings']),
            )
            self.assertNotIn(field_name, res_ok['shots'][0]['prompt'].lower())

        # 4) Pure decorative / no-anchor mixed-media storyboard, non-mixed-media storyboard, and standalone compile_shot_prompt stay unaffected.
        decorative_only = [
            {
                'id': 'D1', 'model': 'veo', 'camera_move': 'dolly_in',
                'subject': '女孩站在湖畔微笑转身', 'clean_margin': '右侧留白放风车点缀',
                'collage_form': 'physical_tabletop', 'composition_mode': 'asymmetric_margin',
                'camera_motion_family': 'push_in', 'duration': 4,
            },
        ]
        res_deco = prompt_craft.compile_storyboard(decorative_only, genre='mixed-media', quick=True)
        self.assertFalse(any('Mixed-media consequence warning' in w for w in res_deco['warnings']))

        res_non_mm = prompt_craft.compile_storyboard(base_two_shots, genre='corporate_promo', quick=True)
        self.assertFalse(any('Mixed-media consequence warning' in w for w in res_non_mm['warnings']))

        single_res = prompt_craft.compile_shot_prompt(base_two_shots[0])
        self.assertFalse(any('Mixed-media consequence warning' in w for w in single_res['warnings']))

    def test_search_knowledge_hits_mixed_media_queries(self):
        for query in (
            '拔刀变装',
            '掌心接物',
            '机位配准',
            '虚实合成',
            '动作匹配 遮挡转场 拼贴',
            '主道具移除测试',
        ):
            results = api.search_knowledge(query, 5)['results']
            guides = [r['guide'] for r in results]
            self.assertIn('reference/mixed-media-direction', guides, (query, guides))
            self.assertEqual(guides[0], 'reference/mixed-media-direction', (query, guides))


if __name__ == '__main__':
    unittest.main()
