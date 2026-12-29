"""Tests for SansanYe 91-work reference case integration, BM25 search, action_card case_guidance, and non-blocking manual_review."""
import re
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'
SCRIPTS = SRC / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(SRC), str(SCRIPTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from openedit_engine import api  # noqa: E402
import prompt_craft  # noqa: E402
import style_profiles  # noqa: E402


DOUYIN_URL_RE = re.compile(r'https://www\.douyin\.com/(video|note)/(\d+)')


class SansanYeDirectionTests(unittest.TestCase):
    def test_creative_cases_contains_91_unique_douyin_sources_and_honest_boundaries(self):
        text = api.read_guide('reference/cases/creative-cases')
        raw_bytes = text.encode('utf-8')
        self.assertLess(len(raw_bytes), 262144)

        # Must not leak private local machine paths or local workspace folders.
        for forbidden in ('C:\\Users\\', 'D:\\', 'sansanye-study', 'knowledge.json', 'query_study.py'):
            self.assertNotIn(forbidden, text)

        # Honest method tier & sampling boundary declarations.
        self.assertIn('SansanYe', text)
        self.assertIn('reference', text)
        self.assertIn('静音', text)

        # Verify all 91 unique Douyin links (87 video + 4 note) are archived cleanly.
        matches = DOUYIN_URL_RE.findall(text)
        unique_pairs = set(matches)
        unique_ids = {item_id for _, item_id in unique_pairs}
        video_ids = {item_id for kind, item_id in unique_pairs if kind == 'video'}
        note_ids = {item_id for kind, item_id in unique_pairs if kind == 'note'}
        self.assertEqual(len(unique_ids), 91, f'Expected 91 unique IDs, got {len(unique_ids)}')
        self.assertEqual(len(video_ids), 87, f'Expected 87 unique videos, got {len(video_ids)}')
        self.assertEqual(len(note_ids), 4, f'Expected 4 unique notes, got {len(note_ids)}')

    def test_bm25_search_hits_sansanye_cases_for_key_creative_questions(self):
        queries = (
            'SansanYe 玉佩匹配剪辑',
            'SansanYe 霓虹肤色',
            'SansanYe 真人感 直闪定格',
            'SansanYe 低质场景图 多机位空景',
            'SansanYe 灰度深度视频 运镜滚转',
            'SansanYe 手绘分镜 白模站位',
        )
        for query in queries:
            with self.subTest(query=query):
                res = api.search_knowledge(query, 5)['results']
                self.assertTrue(res, f'No results for {query}')
                self.assertEqual(
                    res[0]['guide'],
                    'reference/cases/creative-cases',
                    f'Top hit for {query!r} was {res[0]["guide"]} ({res[0]["section"]})',
                )
                self.assertIn('SansanYe', res[0]['section'] + res[0]['context'])

    def test_planning_and_creative_review_guides_link_cases_within_budget(self):
        planning = api.read_guide('planning')
        self.assertLessEqual(len(planning.encode('utf-8')), 18000)
        self.assertIn('cases/creative-cases.md', planning)
        self.assertIn('SansanYe', planning)
        self.assertIn('北极裁员危机', planning)
        self.assertIn('reference/mixed-media-direction', planning)

        review = api.read_guide('reference/creative-review')
        self.assertIn('cases/creative-cases.md', review)

    def test_genre_action_card_case_guidance_targeted_and_non_polluting(self):
        applicable_genres = (
            'short_drama',
            'explainer_mv_trailer',
            'ecommerce_ugc',
            'fashion_luxury',
            'beauty_cosmetics',
            'corporate_promo',
        )
        for genre in applicable_genres:
            with self.subTest(genre=genre):
                routed = prompt_craft.recommend_workflow(genre)
                card = routed['action_card']
                self.assertIn('case_guidance', card)
                cg = card['case_guidance']
                self.assertEqual(cg['level'], 'reference')
                self.assertEqual(cg['guide'], 'reference/cases/creative-cases')
                self.assertIn('SansanYe', cg['query'])
                self.assertTrue(cg['planning'].strip())
                self.assertTrue(cg['review'].strip())

        mv_cg = prompt_craft.recommend_workflow('explainer_mv_trailer')['action_card']['case_guidance']
        self.assertIn('MV', mv_cg['planning'])

        # Unrelated genres must NOT be polluted by generic case_guidance.
        for unrelated in ('hardware_3c', 'theatrical_anime', 'mixed_media', 'food_beverage', 'automotive_brand'):
            with self.subTest(unrelated=unrelated):
                card = prompt_craft.recommend_workflow(unrelated)['action_card']
                self.assertNotIn('case_guidance', card)

    def test_profile_action_card_scaffold_and_non_blocking_manual_review(self):
        applicable_profiles = ('short_drama', 'lyrical_mv', 'cinema_trailer', 'vlog', 'commercial')
        for prof in applicable_profiles:
            with self.subTest(profile=prof):
                card = style_profiles.profile_action_card(prof)
                self.assertIn('case_guidance', card)
                self.assertEqual(card['case_guidance']['level'], 'reference')
                self.assertEqual(card['case_guidance']['guide'], 'reference/cases/creative-cases')

        for unrelated in ('anime_mix', 'theatrical_anime', 'product_promo', 'explainer_horizontal', 'motion_showreel'):
            with self.subTest(unrelated=unrelated):
                card = style_profiles.profile_action_card(unrelated)
                self.assertNotIn('case_guidance', card)

        # Scaffold and evaluate_plan_against_profile: manual_review must be present for applicable profile
        # and MUST NOT alter pass_profile_qc, warnings, or violations.
        with tempfile.TemporaryDirectory() as td:
            # Minimal valid 1x1 PNG so core.probe() succeeds cleanly with no external fixtures.
            tiny_png = (
                b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
                b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0'
                b'\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82'
            )
            img1 = Path(td) / 'a.png'
            img2 = Path(td) / 'b.png'
            img1.write_bytes(tiny_png)
            img2.write_bytes(tiny_png)
            out_path = Path(td) / 'edit-plan.json'
            scaffolded = style_profiles.scaffold_plan('short_drama', [str(img1), str(img2)], str(out_path))
            self.assertIn('case_guidance', scaffolded['action_card'])

            plan = {
                'style_profile': 'commercial',
                'canvas': {'width': 1920, 'height': 1080, 'fps': 30},
                'main_track': 'video',
                'clips': [
                    {'id': 'c1', 'source': str(img1), 'start': 0.0, 'duration': 2.0, 'track': 'video'},
                    {'id': 'c2', 'source': str(img2), 'start': 2.0, 'duration': 2.0, 'track': 'video'},
                ],
                'overlays': [],
            }
            eval_res = style_profiles.evaluate_plan_against_profile(plan, 'commercial')
            self.assertTrue(eval_res['pass_profile_qc'], eval_res)
            self.assertEqual(eval_res['violations'], [])
            self.assertEqual(eval_res['warnings'], [])
            self.assertIn('manual_review', eval_res)
            mr = eval_res['manual_review']
            self.assertEqual(mr['level'], 'reference')
            self.assertFalse(mr['blocking'])
            self.assertEqual(mr['guide'], 'reference/cases/creative-cases')
            self.assertTrue(mr['checklist'])

            # Also verify short_drama attaches manual_review without adding violations/warnings beyond profile policy.
            eval_sd = style_profiles.evaluate_plan_against_profile(plan, 'short_drama')
            self.assertIn('manual_review', eval_sd)
            self.assertFalse(eval_sd['manual_review']['blocking'])

            # Unrelated profile should have no SansanYe manual_review attached.
            eval_other = style_profiles.evaluate_plan_against_profile(plan, 'anime_mix')
            self.assertNotIn('manual_review', eval_other)

    def test_compile_and_lint_do_not_leak_case_names_into_prompts(self):
        shots = [
            {
                'shot_id': 's1',
                'model': 'seedance',
                'medium': 'live_action',
                'lang': 'zh',
                'scale': 'mcu',
                'camera_move': 'static_hold',
                'subject': '古装青年武将低头拾起泥地白玉佩',
                'action': '手指收紧握住玉佩后缓慢起身',
                'environment': '阴雨湿石板古战场边缘',
                'lighting': 'soft_natural',
                'duration': 4,
            }
        ]
        res = prompt_craft.compile_storyboard(shots, genre='short_drama', quick=True)
        self.assertIn('action_card', res)
        self.assertIn('case_guidance', res['action_card'])
        for compiled in res['shots']:
            txt = compiled['prompt']
            self.assertNotIn('SansanYe', txt)
            self.assertNotIn('creative-cases', txt)
            self.assertNotIn('douyin.com', txt)


if __name__ == '__main__':
    unittest.main()
