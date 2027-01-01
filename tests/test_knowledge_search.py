"""Exercise the bundled pure open-source knowledge library through CLI and MCP interfaces."""
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import Client, StdioServerParameters

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'src'))
from openedit_engine import api  # noqa: E402
from openedit_engine.mcp_server import create_server  # noqa: E402

GUIDES = (
    'reference/creative-knowledge',
    'reference/creative-knowledge-story',
    'reference/creative-knowledge-techniques',
    'reference/creative-knowledge-audio',
    'reference/creative-knowledge-workflows',
    'reference/creative-knowledge-sources',
)


class KnowledgeInterfaceTests(unittest.TestCase):
    def test_fresh_guide_registry_resolves_all_knowledge_resources(self):
        for name in GUIDES:
            with self.subTest(name=name):
                self.assertIn(name, api.paths()['guides'])
                self.assertTrue(api.read_guide(name).strip())
        with self.assertRaises(ValueError):
            api.read_guide('../../unrelated-private-file')

    def test_cli_reads_the_candidate_from_an_unrelated_directory(self):
        code = ('import sys;sys.path.insert(0,sys.argv[1]);'
                'from openedit_engine.cli import main;'
                'raise SystemExit(main(["guide","reference/creative-knowledge"]))')
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-c', code,
                                     str(root / 'src')], cwd=directory,
                                    capture_output=True, text=True, encoding='utf8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('剪辑创作知识库', result.stdout)

    def test_search_routes_realistic_questions_and_returns_valid_source_lines(self):
        cases = [
            ('剧情不清人物目标与代价', {'reference/creative-knowledge-story', 'reference/general-editing'}),
            ('声音先入画面后入', {'reference/creative-knowledge-audio', 'reference/general-editing', 'planning'}),
            ('画中画重复如何全画幅接管', {'reference/creative-knowledge-techniques', 'reference/technique-combinations'}),
            ('对白含音乐如何分离人声', {'reference/creative-knowledge-audio', 'reference/styles/anime-mix'}),
            ('J-cut', {'reference/creative-knowledge-audio', 'reference/creative-knowledge-techniques'}),
            ('音画对不上', {'reference/creative-knowledge-audio', 'reference/creative-knowledge-techniques'}),
        ]
        for query, expected in cases:
            with self.subTest(query=query):
                result = api.search_knowledge(query, 3)
                self.assertTrue(expected.intersection(item['guide'] for item in result['results']))
                for item in result['results']:
                    lines = api.read_guide(item['guide']).splitlines()
                    self.assertTrue(lines[item['line'] - 1].strip().startswith(item['excerpt']))
        self.assertEqual(api.search_knowledge('火山岩浆地质年代')['results'], [])

    def test_search_rejects_invalid_input_and_never_reads_an_outside_path(self):
        for query, limit in (('', 5), ('x' * 257, 5), ('剧情', True), ('剧情', 21)):
            with self.assertRaises(ValueError):
                api.search_knowledge(query, limit)
        with tempfile.TemporaryDirectory() as directory:
            secret = Path(directory) / 'fixture.md'
            secret.write_text('# 火山岩浆地质年代\n测试私有内容', encoding='utf8')
            with patch.dict(api._GUIDES, {'reference/outside-fixture': str(secret)}):
                self.assertEqual(api.search_knowledge('火山岩浆地质年代')['results'], [])

    def test_single_tool_names_and_concrete_methods_are_retrievable(self):
        for query in ('Whisper', 'Demucs', 'FilmCraft', 'EffectCraft', '绿幕'):
            with self.subTest(query=query):
                self.assertTrue(api.search_knowledge(query, 3)['results'], query)

    def test_usage_command_does_not_outrank_the_requested_story_method(self):
        first = api.search_knowledge('剧情不清 人物目标与代价', 1)['results'][0]
        self.assertNotEqual((first['guide'], first['section']),
                            ('reference/creative-knowledge', '如何调用'))
        self.assertIn(first['guide'], {'reference/creative-knowledge-story',
                                      'reference/general-editing'})

    def test_named_backend_and_sound_method_rank_useful_guides_first(self):
        self.assertEqual(api.search_knowledge('EffectCraft', 1)['results'][0]['guide'],
                         'reference/openedit')
        self.assertNotEqual(api.search_knowledge('J-cut', 1)['results'][0]['guide'],
                            'reference/creative-knowledge-sources')

    def test_plain_text_templates_are_searchable(self):
        results = api.search_knowledge('前镜 后镜 接管', 3)['results']
        self.assertIn('reference/creative-knowledge-workflows', {x['guide'] for x in results})

    def test_registered_operational_guides_are_also_searchable(self):
        results = api.search_knowledge('素材路径迁移', 5)['results']
        self.assertIn('migration', {x['guide'] for x in results})
        self.assertEqual(api.search_knowledge('开源剪辑步骤', 1)['results'][0]['guide'], 'editing')

    def test_cli_search_uses_same_local_api(self):
        code = ('import sys;sys.path.insert(0,sys.argv[1]);'
                'from openedit_engine.cli import main;'
                'raise SystemExit(main(["knowledge","剧情不清人物目标与代价","--limit","3"]))')
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, '-I', '-c', code,
                                     str(root / 'src')], cwd=directory,
                                    capture_output=True, text=True, encoding='utf8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['results'])

    def test_capability_anchors_and_search_hints(self):
        text = api.read_guide('capabilities')
        self.assertLess(len(text), 131072)
        expected_anchors = (
            'filmcraft-editing', 'effectcraft-overlays', 'hyperframes-data-motion',
            'filmcraft-grading', 'filmcraft-blend',
            'text-highlights', 'media-prep', 'transcription', 'separation', 'auto-cut',
            'ai-matting', 'auto-reframe', 'rough-cut', 'audio-master', 'music-structure',
            'sfx-design', 'sfx-search', 'motion-flow', 'interpolate', 'depth-parallax',
            'shot-search', 'shader-fx', 'ducking', 'offline-denoise', 'beat-editing',
            'offline-tracking', 'mixed-media', 'project-audit', 'mesh-avatar', 'gflow-media', 'prompt-craft', 'whitebox-previs', 'colab-sr', 'colab-3d', 'blender-3d', 'character-modeling', 'manim-animation', 'sam2-segmentation', 'music-gen',
        )
        self.assertEqual(len(expected_anchors), 39)
        for anchor_id in expected_anchors:
            self.assertIn(f'<a id="{anchor_id}"></a>', text)
        for q in (
            'Beat This 乐段结构',
            'CLAP 本地音效搜索',
            'RIFE 补帧慢动作',
            'OpenColorIO AgX ACES LUT',
            'Video Depth Anything 景深视差',
            'SigLIP 2 语义搜镜',
            'ModernGL GL-Transitions ISF',
            'openedit audit',
            'whip_transition',
            'parallax_3d_scene',
            'HyperFrames 数据动画',
            'kpi_bar_chart',
            'Live2D 眨眼 发丝飘动',
        ):
            self.assertTrue(api.search_knowledge(q, 5)['results'], q)
        l2d = api.search_knowledge('Live2D 眨眼 发丝飘动', 5)['results']
        l2d_guides = {r['guide'] for r in l2d}
        self.assertTrue({'capabilities', 'reference/mesh-avatar'}.intersection(l2d_guides), l2d_guides)
        l2d_hints = [h['anchor'] for r in l2d for h in r.get('capability_hints', [])]
        self.assertIn('mesh-avatar', l2d_hints)
        gf = api.search_knowledge('Google Flow AI补镜头', 5)['results']
        gf_guides = {r['guide'] for r in gf}
        self.assertTrue({'capabilities', 'reference/gflow'}.intersection(gf_guides), gf_guides)
        gf_hints = [h['anchor'] for r in gf for h in r.get('capability_hints', [])]
        self.assertIn('gflow-media', gf_hints)
        pc = api.search_knowledge('电影运镜 提示词编译 prompt-craft', 5)['results']
        pc_guides = {r['guide'] for r in pc}
        self.assertTrue({'capabilities', 'reference/storyboard-blocking-camera', 'reference/prompt-compilation-craft'}.intersection(pc_guides), pc_guides)
        pc_hints = [h['anchor'] for r in pc for h in r.get('capability_hints', [])]
        self.assertIn('prompt-craft', pc_hints)
        wb_guide = api.read_guide('reference/whitebox-mannequin')
        self.assertLess(len(wb_guide.encode('utf-8')), 20000)
        for wb_q in ('实拍转白模 红白模 球关节 whitebox', '照片反解白模 scene.json 渲染前体检 probe'):
            wb_hits = api.search_knowledge(wb_q, 5)['results']
            self.assertIn('reference/whitebox-mannequin', {r['guide'] for r in wb_hits}, (wb_q, wb_hits))
            self.assertIn('whitebox-previs', [h['anchor'] for r in wb_hits for h in r.get('capability_hints', [])], wb_q)
        cs = api.search_knowledge('Colab 视频超分 SeedVR2', 5)['results']
        cs_guides = {r['guide'] for r in cs}
        self.assertTrue({'capabilities', 'reference/colab-sr'}.intersection(cs_guides), cs_guides)
        cs_hints = [h['anchor'] for r in cs for h in r.get('capability_hints', [])]
        self.assertIn('colab-sr', cs_hints)
        c3d = api.search_knowledge('Hunyuan3D Blender HDRI 3D渲染', 5)['results']
        c3d_guides = {r['guide'] for r in c3d}
        self.assertTrue({'capabilities', 'reference/colab-3d'}.intersection(c3d_guides), c3d_guides)
        c3d_hints = [h['anchor'] for r in c3d for h in r.get('capability_hints', [])]
        self.assertIn('colab-3d', c3d_hints)
        prod = api.search_knowledge('从零做产品片全链路视频制作', 5)['results']
        prod_guides = {r['guide'] for r in prod}
        self.assertTrue({'production', 'reference/product-promo'}.intersection(prod_guides), prod_guides)
        cp = api.search_knowledge('企业宣传片全流程制作', 5)['results']
        cp_guides = {r['guide'] for r in cp}
        self.assertIn('reference/corporate-promo', cp_guides)
        cp_typo = api.search_knowledge('企业宣传片 无框排版 防AI味 描边吞白芯', 5)['results']
        self.assertIn('reference/corporate-promo', {r['guide'] for r in cp_typo})
        tr_hits = api.search_knowledge('院线电影预告 冷钩子 字中画 断音', 5)['results']
        self.assertTrue({'reference/genre-playbooks', 'reference/cases/creative-cases'}.intersection({r['guide'] for r in tr_hits}), tr_hits)
        pp = api.search_knowledge('产品宣传片 3C硬件广告', 5)['results']
        pp_guides = {r['guide'] for r in pp}
        self.assertIn('reference/product-promo', pp_guides)
        sd = api.search_knowledge('短剧全流程 竖屏短剧剪辑', 5)['results']
        sd_guides = {r['guide'] for r in sd}
        self.assertIn('reference/short-drama', sd_guides)
        sd_ai = api.search_knowledge('AI短剧 付费卡点 正反打', 5)['results']
        sd_ai_guides = {r['guide'] for r in sd_ai}
        self.assertIn('reference/short-drama', sd_ai_guides)
        self.assertIn('短剧全流程实战', api.read_guide('reference/short-drama'))
        ap = api.search_knowledge('Seedance 提示词 防穿帮 多手 遮挡', 5)['results']
        self.assertIn('reference/ai-video-prompting-and-appeal', {r['guide'] for r in ap})
        ap_appeal = api.search_knowledge('成片吸引力 真实声场 MMAudio ACE-Step 夹帧救片', 5)['results']
        self.assertIn('reference/ai-video-prompting-and-appeal', {r['guide'] for r in ap_appeal})
        self.assertIn('AI 视频提示词防穿帮', api.read_guide('reference/ai-video-prompting-and-appeal'))
        manim_hits = api.search_knowledge('manim 数学公式动画', 5)['results']
        self.assertTrue({'capabilities', 'reference/manim'}.intersection({r['guide'] for r in manim_hits}), manim_hits)
        self.assertIn('manim-animation', [h['anchor'] for r in manim_hits for h in r.get('capability_hints', [])])
        bl_hits = api.search_knowledge('blender-skills 本机3D render-glb', 5)['results']
        self.assertTrue({'capabilities', 'reference/blender'}.intersection({r['guide'] for r in bl_hits}), bl_hits)
        self.assertIn('blender-3d', [h['anchor'] for r in bl_hits for h in r.get('capability_hints', [])])
        cm_guide = api.read_guide('reference/character-modeling')
        self.assertLess(len(cm_guide.encode('utf-8')), 20000)
        cm_hits = api.search_knowledge('角色建模 AnyHair 四边面变形笼 布线绑骨', 5)['results']
        self.assertIn('reference/character-modeling', {r['guide'] for r in cm_hits}, cm_hits)
        self.assertIn('character-modeling', [h['anchor'] for r in cm_hits for h in r.get('capability_hints', [])])
        collage_hits = api.search_knowledge('报纸拼贴 三闸门 collage-broll', 5)['results']
        self.assertTrue({'reference/collage-broll', 'reference/recipes', 'reference/gflow'}.intersection({r['guide'] for r in collage_hits}), collage_hits)
        for q, expected_guide in (
            ('Magic UI Bento Animated Beam', 'reference/launch-choreography'),
            ('聚光灯 spotlight_reveal', 'reference/recipes'),
            ('K线 candlestick_chart', 'reference/recipes'),
            ('发布片编排 hyperframes-launches', 'reference/launch-choreography'),
            ('网感口播 证据型 B-roll 两两对比', 'reference/styles/explainer'),
        ):
            hits = api.search_knowledge(q, 5)['results']
            self.assertIn(expected_guide, {r['guide'] for r in hits}, (q, hits))
        self.assertNotIn('character_live25d', json.dumps(l2d, ensure_ascii=False))
        cap_lines = text.splitlines()
        hints = [h for item in api.search_knowledge('ProRes 透明通道动效', 5)['results']
                 for h in item.get('capability_hints', [])]
        for hint in hints:
            self.assertEqual(hint['guide'], 'capabilities')
            self.assertIn(f'<a id="{hint["anchor"]}"></a>', '\n'.join(cap_lines[max(0, hint['line'] - 3):hint['line']]))

    def test_all_runtime_markdown_links_and_anchors_resolve(self):
        runtime_root = root / 'src' / 'openedit_engine' / 'runtime'
        md_files = sorted(runtime_root.rglob('*.md'))

        def _slug(head):
            s = head.strip().lower()
            s = re.sub(r'[^\w\u4e00-\u9fff\s-]', '', s)
            return re.sub(r'\s+', '-', s).strip('-')

        anchors = {}
        for md in md_files:
            ids = set()
            text = md.read_text(encoding='utf-8')
            ids.update(re.findall(r'<a\s+id=["\']([^"\']+)["\']', text))
            for line in text.splitlines():
                m = re.match(r'^#{1,6}\s+(.+?)\s*$', line)
                if m:
                    ids.add(_slug(m.group(1)))
            anchors[md.resolve()] = ids

        dead = []
        for md in md_files:
            rel = md.relative_to(runtime_root)
            for lineno, line in enumerate(md.read_text(encoding='utf-8').splitlines(), 1):
                for m in re.finditer(r'\[([^\]]+)\]\(([^)]+)\)', line):
                    href = m.group(2).strip()
                    if href.startswith(('http://', 'https://', 'mailto:', '#')):
                        continue
                    target_part, _, frag = href.partition('#')
                    target = (md.parent / target_part).resolve()
                    if not target.is_file():
                        dead.append(f'{rel}:{lineno} -> {href} (missing file)')
                    elif frag and frag not in anchors.get(target, set()) and _slug(frag) not in anchors.get(target, set()):
                        dead.append(f'{rel}:{lineno} -> {href} (missing anchor)')
        self.assertEqual(dead, [])

    def test_recipes_guide_is_discoverable_with_capability_hints(self):
        res_recipe = api.search_knowledge('标题卡 动效配方', 5)['results']
        self.assertIn('reference/recipes', {r['guide'] for r in res_recipe})
        hints = [h['anchor'] for r in res_recipe for h in r.get('capability_hints', [])]
        self.assertIn('effectcraft-overlays', hints)

        res_chroma = api.search_knowledge('绿幕抠像 ultra_key', 5)['results']
        self.assertTrue({'reference/green-screen', 'reference/recipes'}.intersection(r['guide'] for r in res_chroma))

    def test_openedit_course_manual_is_registered_untruncated_and_searchable(self):
        self.assertIn('reference/course-techniques-openedit', api.paths()['guides'])
        manual_text = api.read_guide('reference/course-techniques-openedit')
        self.assertLess(len(manual_text), 131072)
        self.assertIn('已学课程实战总手册', manual_text)

        queries = [
            ('动漫排版 人物重影', {'reference/course-techniques-openedit'}, 'ai-matting'),
            ('超燃卡点 四角小窗', {'reference/course-techniques-openedit'}, None),
            ('关键帧曲线 缓动 挤压拉伸', {'reference/course-techniques-openedit'}, None),
            ('字中视频 局部调色 三色轮', {'reference/course-techniques-openedit'}, 'filmcraft-grading'),
            ('横转竖 人脸跟拍', {'reference/course-techniques-openedit', 'reference/tutorial-library', 'capabilities'}, None),
            ('口播一键粗剪 字幕', {'reference/course-techniques-openedit', 'reference/general-editing', 'capabilities'}, None),
            ('响度母带 EBU R128', {'reference/course-techniques-openedit', 'reference/creative-knowledge-workflows', 'capabilities'}, None),
            ('非绿幕 AI 抠像', {'reference/course-techniques-openedit', 'reference/green-screen', 'reference/layered-reveal', 'capabilities'}, None),
            ('运镜 冲击力 光学补偿', {'reference/camera-transitions-rhythm'}, None),
            ('快对快 慢对慢 变速转场', {'reference/camera-transitions-rhythm'}, None),
            ('节奏突变 呼吸感 鼓点分轨', {'reference/camera-transitions-rhythm'}, None),
        ]
        for query, expected_guides, expected_hint in queries:
            with self.subTest(query=query):
                res = api.search_knowledge(query, 5)['results']
                self.assertTrue(expected_guides.intersection(r['guide'] for r in res), f'{query}: {res}')
                if expected_hint is not None:
                    hints = {h['anchor'] for r in res for h in r.get('capability_hints', [])}
                    self.assertIn(expected_hint, hints, f'{query}: {hints}')

    def test_no_obsolete_jianying_or_stale_capability_phrases_in_runtime_docs(self):
        runtime_root = root / 'src' / 'openedit_engine' / 'runtime'
        stale_phrases = (
            'preview-sequence',
            '会员效果已授权',
            '红色HSL/三点L曲线',
            '非绿幕自动轮廓抠像当前未内置',
            'EffectCraft 6 套声明式配方',
            '内置 6 个分辨率自适应配方',
            '没有可靠的原生动态压低接口',
            '已有登记但封面异常',
            'resolve-workflow.md',
            'adobe-workflow.md',
            'native-preview.md',
            'EffectCraft 10 套声明式配方',
            '内置 10 个分辨率自适应配方',
        )
        hits = []
        for md in sorted(runtime_root.rglob('*.md')):
            rel = md.relative_to(runtime_root).as_posix()
            text = md.read_text(encoding='utf-8-sig')
            for phrase in stale_phrases:
                if phrase in text:
                    hits.append(f'{rel}: {phrase}')
        self.assertEqual(hits, [])

    def test_planning_decision_layer_and_track_reuse_are_complete_and_searchable(self):
        planning_text = api.read_guide('planning')
        self.assertLess(len(planning_text), 131072)
        for heading in (
            '分流（唯一维护位置）',
            '每版同时设计剧情与剪辑',
            '剪辑前先看同款作品',
            '创作判断流程',
            '从连续素材确认事件',
            '在关键连接处作选择',
            '把技巧变成适量且可执行的表现',
            '用短段结果回看决定',
            '给用户的方向与交接',
            '交付与两类验收分离',
        ):
            self.assertIn(heading, planning_text)

        self.assertIn('planning', {r['guide'] for r in api.search_knowledge('剪辑前先看同款作品', 5)['results']})
        self.assertIn('planning', {r['guide'] for r in api.search_knowledge('分流 只有素材 方向建议', 5)['results']})
        self.assertIn('plan-format', {r['guide'] for r in api.search_knowledge('安全轨道复用 layout-tracks', 5)['results']})
        audit_res = api.search_knowledge('openedit audit 质检 联系表', 5)['results']
        audit_hints = {h['anchor'] for r in audit_res for h in r.get('capability_hints', [])}
        self.assertIn('project-audit', audit_hints)

    def test_editing_guide_is_lean_and_craft_cookbook_is_searchable(self):
        self.assertLess(len(api.read_guide('editing')), 16000)
        self.assertIn('reference/craft-native-cookbook', api.paths()['guides'])
        cookbook = api.read_guide('reference/craft-native-cookbook')
        self.assertIn('让透明图层弯曲和随动', cookbook)
        for query in ('puppet.addPin', 'camera.stereoRig'):
            results = api.search_knowledge(query, 3)['results']
            self.assertIn('reference/craft-native-cookbook', {r['guide'] for r in results}, query)

    def test_editorial_talking_head_and_plan_pitfalls_are_searchable(self):
        explainer_text = api.read_guide('reference/styles/explainer')
        self.assertIn('杂志风竖屏精品口播实战纪律', explainer_text)
        self.assertIn('reference/styles/explainer', {
            r['guide'] for r in api.search_knowledge('竖屏精品口播 画中画 UI 转场 水印发暗', 5)['results']
        })
        self.assertIn('plan-format', {
            r['guide'] for r in api.search_knowledge('Lumetri saturation 中性值 100 饱和度', 5)['results']
        })

    def test_keynote_commercial_and_aac_headroom_knowledge_are_searchable(self):
        self.assertIn('reference/styles/explainer', {
            r['guide'] for r in api.search_knowledge('横屏发布会口播 遮盖硬字幕 光学转场 camera_motion', 5)['results']
        })
        self.assertIn('reference/styles/commercial', {
            r['guide'] for r in api.search_knowledge('纯 UI 产品发布 OpenMotion WebGL --browser-gpu visual_qc', 5)['results']
        })
        self.assertIn('reference/creative-knowledge-audio', {
            r['guide'] for r in api.search_knowledge('AAC 真峰值 余量 -1.8 dBTP 过冲', 5)['results']
        })
        self.assertIn('plan-format', {
            r['guide'] for r in api.search_knowledge('Cross Dissolve dissolve 转场名 WinError 183', 5)['results']
        })

    def test_slimmed_guides_stay_within_lean_budgets_and_cases_are_searchable(self):
        byte_budgets = {
            'planning': 18000,
            'editing': 14000,
            'production': 10000,
            'reference/product-promo': 16000,
            'reference/corporate-promo': 17000,
            'reference/styles/anime-mix': 20000,
        }
        for name, max_bytes in byte_budgets.items():
            with self.subTest(guide=name):
                size = len(api.read_guide(name).encode('utf-8'))
                self.assertLessEqual(size, max_bytes, f'{name} exceeded lean budget: {size} > {max_bytes}')

        for query, expected_guide in (
            ('古井贡酒 SONIQ X1 玄金游龙 商业片基线', 'reference/cases/commercial-cases'),
            ('北极裁员危机 放映机 银幕反打', 'reference/cases/commercial-cases'),
            ('来伊份 陈四姨 罗曼 智能工厂 企业宣传片基线', 'reference/cases/corporate-cases'),
            ('Departures 抒情MV 拉片复盘', 'reference/cases/creative-cases'),
            ('复盘 三层消化 代码与门禁', 'maintenance'),
            ('镜面穿镜 双区玻璃融合 毛玻璃标签', 'reference/styles/commercial'),
            ('frosted_glass_tag 毛玻璃穿搭', 'reference/recipes'),
            ('冬日试衣镜 穿镜变装 4K', 'reference/cases/commercial-cases'),
            ('简单抽卡 复杂手搓 portal_mirror_composite', 'planning'),
            ('残影分身 ghost_clone_echo match_cut_mask_wipe', 'reference/recipes'),
            ('丁达尔光束 长虹玻璃 折射 anamorphic_whip', 'capabilities'),
            ('AE 图表编辑器 速度曲线 过冲 滞空感', 'reference/ae-motion-craft'),
            ('EffectCraft 表达式 wiggle valueAtTime loopOut 轨道遮罩', 'reference/ae-motion-craft'),
            ('3D 摄像机 空对象绑骨 光感合成 投影紧贴', 'reference/ae-motion-craft'),
            ('DeepFilterNet 神经降噪', 'capabilities'),
            ('SAM 2 任意物体蒙版 追踪', 'reference/sam2'),
            ('ACE-Step 1.5 原创配乐', 'reference/music-gen'),
            ('WhisperX 强制对齐 说话人分离', 'capabilities'),
            ('LibTV 免费策划 autoGenerate 独立判断 不可照搬', 'production'),
            ('严禁 本机 机械 TTS 旁白 呼吸气口 LibTV', 'production'),
            ('LibTV 资产 Skill 三步清洗 去私货 正向化去污', 'reference/prompt-compilation-craft'),
            ('从零制片 人物 场景 环境 资产 用户确认 正式做片', 'production'),
            ('HappyWan 21:9 拆段 头纱 1:1 裁额头', 'reference/ai-video-prompting-and-appeal'),
            ('阿马尔菲日落 婚礼微电影 HappyWan 双版本 谈单', 'reference/cases/commercial-cases'),
            ('emotion_curve 谷底 静默 情绪曲线 审片', 'reference/creative-review'),
            ('时代锚点 水磨石 绿墙裙 搪瓷 海魂衫', 'reference/prompt-compilation-craft'),
            ('参考图 服装时代转译 身份锚点 古装剪裁 现代马甲', 'reference/prompt-compilation-craft'),
            ('反抄袭隔离单 单调单一收尾 二次聚标', 'reference/creative-review'),
            ('settle_to_100 gbrp motion_showreel 零跳变', 'reference/camera-transitions-rhythm'),
            ('华升工作室 66镜零重复 双V 58转场', 'reference/cases/creative-cases'),
        ):
            hits = api.search_knowledge(query, 5)['results']
            self.assertIn(expected_guide, {r['guide'] for r in hits}, (query, hits))

    def test_screenwriting_genre_storyboard_and_prompt_compilation_guides_are_searchable(self):
        new_guides = (
            'reference/screenwriting-craft',
            'reference/genre-playbooks',
            'reference/storyboard-blocking-camera',
            'reference/prompt-compilation-craft',
        )
        registered = api.paths()['guides']
        for name in new_guides:
            with self.subTest(guide=name):
                self.assertIn(name, registered)
                text = api.read_guide(name)
                self.assertTrue(text.strip())
                self.assertLess(len(text.encode('utf-8')), 20000, f'{name} exceeded 20KB budget')

        for query, expected_guide in (
            ('剧本 潜台词 遮名测试 互换测试 可失败门', 'reference/screenwriting-craft'),
            ('纪录片 来源事实门 重现边界 商业事实', 'reference/screenwriting-craft'),
            ('悬疑 喜剧 恐怖 犯罪 类型承诺 导演风格差异', 'reference/genre-playbooks'),
            ('分镜 14步路由 场面调度 180度轴线 合法越轴 姿态继承', 'reference/storyboard-blocking-camera'),
            ('2D动画 绘制媒介 等效表达 停格 smear 竖屏构图', 'reference/storyboard-blocking-camera'),
            ('提示词编译 Source Carries State MiniMax H3 Midjourney GPT Image 审美判据', 'reference/prompt-compilation-craft'),
            ('起承转合 故事圈 四角对抗 双栏 AV Script PAS BAB Video Essay', 'reference/screenwriting-craft'),
            ('科幻 冰山法则 武侠 探针镜头 高速升格 双倍速对口型 MV', 'reference/genre-playbooks'),
            ('视觉故事 对比亲和 三角形机位 Short-siding BBC五镜头 Ekonte 一拍二', 'reference/storyboard-blocking-camera'),
            ('Veo 3.1 对白字数预算 FLUX 无负向词 Midjourney oref 伦勃朗光 CineStill 800T', 'reference/prompt-compilation-craft'),
            ('静音哑剧测试 过度文艺 冷暖对撞 audit_narrative 道具单调性', 'reference/screenwriting-craft'),
            ('blooper-qc vlm-review 1s/12帧 review_sheets 穿帮审查', 'editing'),
            ('blooper-qc vlm-review 1s/12帧 云端审片 flagged_review_sheets', 'production'),
            ('全网爆款 viral_gate 黑场开场 节奏方差', 'reference/screenwriting-craft'),
            ('去AI光滑 无背景音乐 viral_discipline', 'reference/aigc-production-workflows'),
            ('LibTV 42部 22份画布 爆款中位数', 'reference/cases/creative-cases'),
        ):
            with self.subTest(query=query):
                hits = api.search_knowledge(query, 5)['results']
                self.assertIn(expected_guide, {r['guide'] for r in hits}, (query, hits))

    def test_aigc_production_workflows_guide_is_registered_lean_and_searchable(self):
        self.assertIn('reference/aigc-production-workflows', api.paths()['guides'])
        wf_text = api.read_guide('reference/aigc-production-workflows')
        self.assertTrue(wf_text.strip())
        self.assertLess(len(wf_text.encode('utf-8')), 18000)
        for query in (
            '美妆 化妆品 死板 不用关键帧 R2V T2V',
            'Vidu Q4 Luma Ray 3 PixVerse V7 OmniHuman',
            'Wan VACE Aleph 产品替换 重打光 动势优先',
            'Sora 2 停服 Qwen Image 3.0 Seedream 5.5',
            '角色多视图 无人空景 asset_modular keyframe_anchored 三脚架',
        ):
            with self.subTest(query=query):
                hits = api.search_knowledge(query, 5)['results']
                self.assertIn('reference/aigc-production-workflows', {r['guide'] for r in hits}, (query, hits))

    def test_libtv_canvas_workflows_guide_is_registered_lean_and_searchable(self):
        self.assertIn('reference/libtv-canvas-workflows', api.paths()['guides'])
        txt = api.read_guide('reference/libtv-canvas-workflows')
        self.assertTrue(txt.strip())
        self.assertLess(len(txt.encode('utf-8')), 18000)
        for q, expected in (
            ('LibTV 创作精选 画布工作流 九宫格拆帧 音色锚定', 'reference/libtv-canvas-workflows'),
            ('断链引用 BGM冲突 辅助板泄漏', 'reference/libtv-canvas-workflows'),
            ('LibTV 6011部 340份画布', 'reference/cases/creative-cases'),
        ):
            with self.subTest(query=q):
                hits = api.search_knowledge(q, 5)['results']
                self.assertIn(expected, {r['guide'] for r in hits}, (q, hits))

    def test_triad_preproduction_gate_guide_is_searchable(self):
        hits = api.search_knowledge('三脑门禁 纸面粗剪 triad-gate 编剧 导演 剪辑', 5)['results']
        self.assertIn('reference/screenwriting-craft', {r['guide'] for r in hits}, hits)
        hints = [h['anchor'] for r in hits for h in r.get('capability_hints', [])]
        self.assertIn('prompt-craft', hints, hits)

    def test_theatrical_anime_and_default_wiring_rule_searchable(self):
        hits_ta = api.search_knowledge('剧场版双极 空之境界 雾山五行 wushan_hitstop_impact', 5)['results']
        self.assertIn('reference/styles/anime-mix', {r['guide'] for r in hits_ta}, hits_ta)
        hits_knk = api.search_knowledge('knk_motivated_noir 单一动机光源 空之境界', 5)['results']
        self.assertIn('reference/cinematography-lighting-filters', {r['guide'] for r in hits_knk}, hits_knk)
        hits_rule = api.search_knowledge('默认生效 必经路口 开工行动卡 防学了不用', 5)['results']
        self.assertIn('maintenance', {r['guide'] for r in hits_rule}, hits_rule)

    def test_midjourney_guide_registered_lean_and_searchable(self):
        self.assertIn('reference/midjourney', api.paths()['guides'])
        mj_text = api.read_guide('reference/midjourney')
        self.assertTrue(mj_text.strip())
        self.assertLess(len(mj_text.encode('utf-8')), 6000)
        for q in (
            'Midjourney ego-browser Niji 艺术总监 灵魂初脸',
            '--sref --oref --raw midjourney.com',
            '现代高审美选角 V9 写实人像 审核',
        ):
            with self.subTest(query=q):
                hits = api.search_knowledge(q, 5)['results']
                self.assertIn('reference/midjourney', {r['guide'] for r in hits}, (q, hits))

    def test_dual_skill_and_live_action_combat_rules_searchable(self):
        for q, expected in (
            ('双 Skill 光影 autoGenerate', {'production', 'planning'}),
            ('真人动作戏 第三名拳手 1× 极速', {'reference/storyboard-blocking-camera'}),
        ):
            with self.subTest(query=q):
                hits = api.search_knowledge(q, 6)['results']
                self.assertTrue(expected.intersection(r['guide'] for r in hits), (q, hits))

    def test_director_prompt_architecture_guide_and_search(self):
        self.assertIn('reference/director-prompt-architecture', api.paths()['guides'])
        txt = api.read_guide('reference/director-prompt-architecture')
        self.assertTrue(txt.strip())
        self.assertLess(len(txt.encode('utf-8')), 12000)
        for q, expected in (
            ('空间坐标系 道具账本 SPEAKER LOCK', {'reference/director-prompt-architecture'}),
            ('俯视 多角度分镜 破站桩', {'reference/director-prompt-architecture', 'reference/storyboard-blocking-camera'}),
            ('微距补镜 局部重拍 草稿短镜', {'reference/director-prompt-architecture', 'reference/libtv-canvas-workflows'}),
            ('立意反差 反轮流摆姿势', {'reference/director-prompt-architecture', 'reference/screenwriting-craft'}),
        ):
            with self.subTest(query=q):
                hits = api.search_knowledge(q, 6)['results']
                self.assertTrue(expected.intersection(r['guide'] for r in hits), (q, hits))
                hints = [h['anchor'] for r in hits for h in r.get('capability_hints', [])]
                self.assertIn('prompt-craft', hints, (q, hits))

    def test_search_knowledge_returns_executable_recipes_only_for_matching_topics(self):
        interleave = api.search_knowledge('主体穿插 标题遮挡', 2)
        self.assertTrue(interleave['results'])
        self.assertTrue(interleave['executable_recipes'])
        first = interleave['results'][0]
        self.assertIn('executable_recipes', first)
        rec = first['executable_recipes'][0]
        self.assertEqual(rec['status'], 'executable')
        self.assertEqual(rec['recipe'], 'subject_interleave_stage')
        self.assertIn('foreground', rec['required_inputs'])
        self.assertIn('headline_image_y', rec['key_params'])
        self.assertIn('headline_image_x', rec['key_params'])
        self.assertEqual(rec['overlay_template']['recipe'], 'subject_interleave_stage')
        self.assertIn('headline_image_y', rec['overlay_template']['params'])
        self.assertTrue(rec['verification'])
        self.assertTrue(rec['limitations'])
        self.assertEqual(rec['guide'], 'reference/subject-graphic-interleave')

        knockout = api.search_knowledge('字内视频 镂空 文字遮罩', 2)
        self.assertTrue(knockout['results'])
        self.assertTrue(knockout['executable_recipes'])
        ko_first = knockout['results'][0]
        self.assertIn('executable_recipes', ko_first)
        ko_rec = ko_first['executable_recipes'][0]
        self.assertEqual(ko_rec['status'], 'executable')
        self.assertEqual(ko_rec['recipe'], 'text_video_knockout')
        self.assertIn('video', ko_rec['required_inputs'])
        self.assertIn('text', ko_rec['required_inputs'])
        self.assertTrue(ko_rec['verification'])
        self.assertTrue(ko_rec['limitations'])
        self.assertEqual(ko_rec['guide'], 'reference/text-in-scene')

        plain = api.search_knowledge('剧情不清人物目标与代价', 3)
        self.assertEqual(plain['executable_recipes'], [])
        for item in plain['results']:
            self.assertNotIn('executable_recipes', item)

    def test_maintenance_dual_workbench_rules_and_routing_present(self):
        maint = api.read_guide('maintenance')
        for marker in (
            'executable', 'approximation', 'reference',
            '技术可运行', '本次有可见实物成效', '人工审美认可',
            '默认字库排字不算改字', '不等于真实主体穿插', 'interleave_qc',
        ):
            self.assertIn(marker, maint, marker)
        interleave_doc = api.read_guide('reference/subject-graphic-interleave')
        self.assertIn('headline_image_y', interleave_doc)
        self.assertIn('interleave_qc', interleave_doc)
        adapter_guide = (root / 'adapters' / 'skills' / 'editing-workbench' / 'modules' / 'maintenance' / 'GUIDE.md').read_text(encoding='utf-8')
        plugin_guide = (root / 'src' / 'openedit_engine' / 'runtime' / 'plugins' / 'editing-workbench' / 'skills' / 'editing-workbench' / 'modules' / 'maintenance' / 'GUIDE.md').read_text(encoding='utf-8')
        self.assertEqual(adapter_guide, plugin_guide)
        for marker in ('executable', 'approximation', 'reference', '技术可运行', '人工审美认可'):
            self.assertIn(marker, adapter_guide)

    def test_ec_motion_bindings_lazy_import_and_schema_integrity(self):
        from openedit_engine.ec_motion_bindings import EC_MOTION_RECIPE_BINDINGS
        self.assertEqual(len(EC_MOTION_RECIPE_BINDINGS), 12)
        by_recipe = {b['recipe']: b for b in EC_MOTION_RECIPE_BINDINGS}
        approx_expected = {
            'freeze_pose_trail', 'suspended_type_strings', 'pixel_type_converge',
            'radial_speed_tunnel', 'twisted_ring_sculpture',
        }
        approx_actual = {r for r, b in by_recipe.items() if b['source_fidelity'] == 'approximation'}
        native_actual = {r for r, b in by_recipe.items() if b['source_fidelity'] == 'native_equivalent'}
        self.assertEqual(approx_actual, approx_expected)
        self.assertEqual(len(native_actual), 7)
        self.assertTrue(by_recipe['ink_impact_flash']['overlay_template']['params'].get('invert_peak'))

        code = (
            'import json, sys; sys.path.insert(0, sys.argv[1]); '
            'from openedit_engine import api; '
            'after_import = {m: (m in sys.modules) for m in ("overlay_recipes", "ec_motion_recipes", "runtime_core")}; '
            'api.search_knowledge("剧情不清人物目标与代价", 3); '
            'after_plain = {m: (m in sys.modules) for m in ("overlay_recipes", "ec_motion_recipes", "runtime_core")}; '
            'print(json.dumps({"after_import": after_import, "after_plain": after_plain}))'
        )
        proc = subprocess.run(
            [sys.executable, '-I', '-c', code, str(root / 'src')],
            capture_output=True, text=True, encoding='utf-8',
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertFalse(any(payload['after_import'].values()), payload)
        self.assertFalse(any(payload['after_plain'].values()), payload)

    def test_search_knowledge_ec_motion_recipes_triggers_negations_and_exact_section_mounting(self):
        recipe_queries = (
            ('perspective_text_echo', 'ae-text-trail', 'native_equivalent', ('3D 文字拖尾', '3d文字拖尾')),
            ('ink_impact_flash', 'ae-bw-impact-flash', 'native_equivalent', ('黑白闪冲击帧', '横向拉丝笔触')),
            ('ribbed_glass_refraction', 'ae-glass-slice-effect', 'native_equivalent', ('长虹玻璃切片', '长虹玻璃')),
            ('cartoon_bar_wipe', 'ae-cartoon-transition', 'native_equivalent', ('卡通转场', 'card wipe转场')),
            ('cutout_jitter_outline', 'ae-cartoon-card-character', 'native_equivalent', ('卡通立绘白边抽帧', '白边抽帧')),
            ('freeze_pose_trail', 'ae-time-freeze-trail', 'approximation', ('定格残影拖尾', '时间静止拖尾')),
            ('anime_flame', 'ae-anime-fire', 'native_equivalent', ('赛璐璐动漫火焰', '动漫火焰')),
            ('rgb_card_flip', 'ae-text-flip-anim', 'native_equivalent', ('文字卡片翻转', 'RGB 描边拖尾', 'rgb描边拖尾')),
            ('suspended_type_strings', 'ae-text-string-connect', 'approximation', ('木偶吊线', '文字牵线')),
            ('pixel_type_converge', 'ae-mc-text-converge', 'approximation', ('像素方块文字汇聚', '像素汇字')),
            ('radial_speed_tunnel', 'ae-glowing-speed-lines', 'approximation', ('流光速度线', '冲击波隧道')),
            ('twisted_ring_sculpture', 'ae-concept-line-motion', 'approximation', ('概念线条', '3D 流体雕塑', '3d流体雕塑')),
        )
        for recipe_id, slug, fidelity, aliases in recipe_queries:
            for query in (recipe_id, slug, *aliases):
                with self.subTest(recipe=recipe_id, query=query):
                    res = api.search_knowledge(query, 5)
                    by_name = {r['recipe']: r for r in res.get('executable_recipes', [])}
                    self.assertIn(recipe_id, by_name, (query, list(by_name)))
                    rec = by_name[recipe_id]
                    self.assertEqual(rec['status'], 'executable')
                    self.assertEqual(rec['source_slug'], slug)
                    self.assertEqual(rec['source_fidelity'], fidelity)
                    self.assertIn('required_inputs', rec)
                    self.assertIn('path_inputs', rec)
                    self.assertTrue(rec['key_params'])
                    self.assertEqual(rec['overlay_template']['recipe'], recipe_id)
                    self.assertTrue(rec['verification'])
                    self.assertTrue(rec['limitations'])
                    self.assertEqual(rec['guide'], 'reference/ec-ae-vfx-catalog')
                    if recipe_id == 'ink_impact_flash':
                        self.assertTrue(rec['overlay_template']['params'].get('invert_peak'))

        # Multi-intent and clause-level negation with pivot termination
        multi = api.search_knowledge('黑白闪冲击帧接定格残影拖尾', 5)
        multi_names = [r['recipe'] for r in multi['executable_recipes']]
        self.assertIn('ink_impact_flash', multi_names)
        self.assertIn('freeze_pose_trail', multi_names)

        for neg_q in (
            '不要黑白闪，只要定格残影拖尾',
            '不要黑白闪改用定格残影拖尾',
            'without ink_impact_flash, only freeze_pose_trail',
        ):
            with self.subTest(neg_q=neg_q):
                neg_res = api.search_knowledge(neg_q, 5)
                neg_names = [r['recipe'] for r in neg_res['executable_recipes']]
                self.assertEqual(neg_names, ['freeze_pose_trail'], (neg_q, neg_names))
                for item in neg_res['results']:
                    attached = [r['recipe'] for r in item.get('executable_recipes', [])]
                    self.assertNotIn('ink_impact_flash', attached, (neg_q, item))

        both_neg = api.search_knowledge('不要文字拖尾，不用卡通转场', 5)
        self.assertEqual(both_neg['executable_recipes'], [])
        for item in both_neg['results']:
            self.assertNotIn('executable_recipes', item)

        # Negative / anti-false-positive queries must never falsely trigger new recipes
        for safe_q in (
            '纪录片访谈 历史档案 情景重演',
            'frosted_glass_tag 毛玻璃穿搭',
            '残影分身 ghost_clone_echo',
            'card wipe 字幕',
            'cc blobbylize 水滴',
        ):
            with self.subTest(safe_q=safe_q):
                safe_res = api.search_knowledge(safe_q, 5)
                self.assertEqual(safe_res['executable_recipes'], [], (safe_q, safe_res['executable_recipes']))
                for item in safe_res['results']:
                    self.assertNotIn('executable_recipes', item, (safe_q, item))

        # Legacy 2 bindings stay compatible and do not leak source_slug
        legacy_int = api.search_knowledge('主体穿插 标题遮挡', 2)
        self.assertEqual([r['recipe'] for r in legacy_int['executable_recipes']], ['subject_interleave_stage'])
        self.assertNotIn('source_slug', legacy_int['executable_recipes'][0])
        self.assertEqual(api.search_knowledge('不要主体穿插', 2)['executable_recipes'], [])
        legacy_ko = api.search_knowledge('字内视频 镂空 文字遮罩', 2)
        self.assertEqual([r['recipe'] for r in legacy_ko['executable_recipes']], ['text_video_knockout'])
        self.assertNotIn('source_slug', legacy_ko['executable_recipes'][0])

        # Isolated fixture test for exact section mounting (never mounts onto unrelated sections in the same guide)
        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp)
            ref_dir = rt / 'references'
            ref_dir.mkdir(parents=True)
            cat_file = ref_dir / 'ec-ae-vfx-catalog.md'
            cat_file.write_text(
                '# EC 视效目录\n\n'
                '## 1. 无关水波纹 · ae-water-ripple\n\n'
                '- 通用冲击与拖尾参考说明，不绑定任何声明式配方。\n\n'
                '## 5. 定格残影拖尾 · ae-time-freeze-trail\n\n'
                '- 状态：executable，已实现配方 `freeze_pose_trail`，适用于动作残影。\n\n'
                '## 11. 黑白闪冲击帧 · ae-bw-impact-flash\n\n'
                '- 状态：executable，已实现配方 `ink_impact_flash`，适用于黑白冲击与拉丝。\n',
                encoding='utf-8',
            )
            with patch.object(api, 'RUNTIME', rt), patch.dict(
                api._GUIDES, {'reference/ec-ae-vfx-catalog': 'references/ec-ae-vfx-catalog.md'}, clear=True
            ):
                one = api.search_knowledge('黑白闪冲击帧', 5)
                self.assertEqual(one['results'][0]['section'], '11. 黑白闪冲击帧 · ae-bw-impact-flash')
                self.assertEqual([r['recipe'] for r in one['results'][0].get('executable_recipes', [])], ['ink_impact_flash'])
                for item in one['results'][1:]:
                    self.assertNotIn('executable_recipes', item)
                for item in one['results']:
                    lines = api.read_guide(item['guide']).splitlines()
                    self.assertTrue(lines[item['line'] - 1].strip().startswith(item['excerpt']))

                both = api.search_knowledge('黑白闪冲击帧接定格残影拖尾', 5)
                by_sec = {item['section']: [r['recipe'] for r in item.get('executable_recipes', [])] for item in both['results']}
                self.assertEqual(by_sec.get('11. 黑白闪冲击帧 · ae-bw-impact-flash'), ['ink_impact_flash'])
                self.assertEqual(by_sec.get('5. 定格残影拖尾 · ae-time-freeze-trail'), ['freeze_pose_trail'])
                self.assertFalse(by_sec.get('1. 无关水波纹 · ae-water-ripple'))

        # If bundled reference/ec-ae-vfx-catalog exists, verify live exact section mounting and readable line numbers
        if 'reference/ec-ae-vfx-catalog' in api.paths()['guides']:
            live_multi = api.search_knowledge('黑白闪冲击帧接定格残影拖尾', 5)
            cat_items = [it for it in live_multi['results'] if it['guide'] == 'reference/ec-ae-vfx-catalog']
            self.assertTrue(cat_items)
            for it in cat_items:
                lines = api.read_guide(it['guide']).splitlines()
                self.assertTrue(lines[it['line'] - 1].strip().startswith(it['excerpt']))
                attached = [r['recipe'] for r in it.get('executable_recipes', [])]
                if 'ae-bw-impact-flash' in it['section']:
                    self.assertEqual(attached, ['ink_impact_flash'])
                elif 'ae-time-freeze-trail' in it['section']:
                    self.assertEqual(attached, ['freeze_pose_trail'])
                else:
                    self.assertEqual(attached, [])


class KnowledgeMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_retrieves_knowledge_and_explains_endpoints(self):
        with tempfile.TemporaryDirectory() as state:
            async with Client(create_server(state, check_releases=False)) as client:
                self.assertIn('FilmCraft', client.instructions)
                self.assertIn('planning', client.instructions)
                self.assertIn('reference/screenwriting-craft', client.instructions)
                self.assertIn('reference/prompt-compilation-craft', client.instructions)
                info = (await client.call_tool('describe_operations', {})).structured_content
                self.assertIn('reference/creative-knowledge', info['guides'])
                self.assertIn('reference/course-techniques-openedit', info['guides'])
                self.assertIn('multimodal', info['operations']['music-edit'])
                for name in GUIDES + ('planning', 'editing', 'plan-format', 'reference/course-techniques-openedit'):
                    result = (await client.call_tool('read_guide', {'name': name})).structured_content
                    self.assertFalse(result.get('truncated'), name)
                    self.assertTrue(result['text'].strip(), name)
                capability = (await client.call_tool('read_guide', {'name': 'capabilities'})).structured_content
                self.assertFalse(capability['truncated'])
                self.assertIn('<a id="effectcraft-overlays"></a>', capability['text'])
                denied = (await client.call_tool('read_guide', {'name': '../../private'})).structured_content
                self.assertIn('error', denied)

    async def test_fresh_stdio_mcp_can_discover_and_read_knowledge(self):
        with tempfile.TemporaryDirectory() as state:
            env = {k: os.environ[k] for k in ('PATH', 'SYSTEMROOT', 'LOCALAPPDATA',
                                             'USERPROFILE', 'TEMP', 'TMP') if k in os.environ}
            env['PYTHONPATH'] = str(root / 'src')
            params = StdioServerParameters(command=sys.executable,
                args=['-m', 'openedit_engine.mcp_server', '--no-release-check', '--state-dir', state], env=env)
            async with Client(params) as client:
                self.assertIn('FilmCraft', client.instructions)
                self.assertIn('planning', client.instructions)
                info = (await client.call_tool('describe_operations', {})).structured_content
                self.assertIn('reference/creative-knowledge', info['guides'])
                planning_guide = (await client.call_tool('read_guide', {'name': 'planning'})).structured_content
                self.assertFalse(planning_guide['truncated'])
                self.assertIn('每版同时设计剧情与剪辑', planning_guide['text'])
                guide = (await client.call_tool('read_guide',
                         {'name': 'reference/creative-knowledge-story'})).structured_content
                self.assertFalse(guide['truncated'])
                self.assertIn('剧情', guide['text'])
                found = (await client.call_tool('search_knowledge',
                         {'query': '画中画重复如何全画幅接管', 'limit': 3})).structured_content
                self.assertTrue(found['results'])
                self.assertIn('reference/creative-knowledge-techniques',
                              {item['guide'] for item in found['results']})


if __name__ == '__main__':
    unittest.main()
