"""Unit tests for offline real-work public canvas prompt corpus indexer and retriever."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import prompt_corpus  # noqa: E402


def _make_canvas(
    *,
    uuid: str,
    title: str = '测试作品',
    author: str = 'owner_001',
    nickname: str = '作者昵称',
    nodes: list,
    edges: list | None = None,
    as_string_snapshot: bool = True,
    tag_ids: list | None = None,
) -> dict:
    snap = {'nodes': nodes, 'edges': edges or []}
    return {
        'code': 0,
        'data': {
            'detail': {
                'templateUuid': uuid,
                'name': title,
                'ownerUuid': author,
                'nickname': nickname,
                'sourceTagIds': tag_ids or [1200],
                'snapshotData': json.dumps(snap, ensure_ascii=False) if as_string_snapshot else snap,
            }
        },
    }


def _video_node(
    nid: str,
    *,
    prompt: str,
    model: str = 'star-video2.5',
    mode_type: str = 'mixed2video',
    rm_items=None,
    settings_dur=None,
    legacy_dur=None,
    mixed_list=None,
    data_url: str | None = 'https://cdn.example.com/out.mp4?sig=TOPSECRET999',
    action: str = 'video_generate',
    rm_on_data: bool = False,
) -> dict:
    params: dict = {'model': model, 'prompt': prompt, 'modeType': mode_type}
    if settings_dur is not None:
        params['settings'] = {'duration': settings_dur}
    if legacy_dur is not None:
        params['duration'] = legacy_dur
    if mixed_list is not None:
        params['mixedList'] = mixed_list
    data: dict = {'action': action, 'name': f'镜头_{nid}', 'params': params}
    if data_url is not None:
        data['url'] = data_url
    node: dict = {'id': nid, 'type': 'video', 'data': data}
    if rm_items is not None:
        rm = {'items': rm_items}
        if rm_on_data:
            data['resourceMeta'] = rm
        else:
            node['resourceMeta'] = rm
    return node


def _img_node(nid: str, name: str) -> dict:
    return {'id': nid, 'type': 'image', 'data': {'name': name, 'action': 'image_generate', 'params': {}}}


class PromptCorpusTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix='prompt_corpus_test_')
        self.tmp_dir = Path(self._tmp.name)
        self.engine_dir = self.tmp_dir / 'engine'
        self.source_dir = self.tmp_dir / 'study'
        (self.source_dir / 'canvases').mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_canvas(self, filename: str, payload: dict) -> Path:
        fp = self.source_dir / 'canvases' / filename
        fp.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        return fp

    def test_default_corpus_db_path_resolution(self) -> None:
        p1 = prompt_corpus.default_corpus_db_path(self.engine_dir)
        self.assertEqual(p1.name, 'prompt_corpus.sqlite3')
        self.assertEqual(p1.parent, self.engine_dir.resolve())
        self.assertNotEqual(p1.name, 'prompt_cases.sqlite3')

        with patch.dict(os.environ, {'OPENEDIT_ENGINE_DIR': str(self.engine_dir)}):
            p2 = prompt_corpus.default_corpus_db_path()
            self.assertEqual(p2, p1)

    def test_missing_and_corrupt_db_readonly_degradation(self) -> None:
        # Missing DB: must NOT create file or directory
        db_path = prompt_corpus.default_corpus_db_path(self.engine_dir)
        self.assertFalse(db_path.exists())
        st = prompt_corpus.index_status(engine_dir=self.engine_dir)
        self.assertEqual(st['status'], 'missing')
        self.assertFalse(st['index_db_present'])
        self.assertFalse(db_path.exists())
        self.assertFalse(self.engine_dir.exists())

        res = prompt_corpus.search_examples('雨夜追逐动作戏', model='seedance-2.6', engine_dir=self.engine_dir)
        self.assertEqual(res['status'], 'missing')
        self.assertFalse(res['index_db_present'])
        self.assertEqual(res['matches'], [])
        self.assertEqual(res['stats'], {})
        self.assertFalse(db_path.exists())

        # Corrupt DB: must degrade cleanly without exception
        self.engine_dir.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b'NOT A VALID SQLITE FILE !!!')
        st_bad = prompt_corpus.index_status(engine_dir=self.engine_dir)
        self.assertEqual(st_bad['status'], 'corrupt')
        self.assertTrue(st_bad['index_db_present'])

        res_bad = prompt_corpus.search_examples('雨夜追逐动作戏', model='seedance-2.6', engine_dir=self.engine_dir)
        self.assertEqual(res_bad['status'], 'corrupt')
        self.assertTrue(res_bad['index_db_present'])
        self.assertEqual(res_bad['matches'], [])
        self.assertEqual(res_bad['stats'], {})

    def test_duration_priority_list_and_dict_rm_ambiguity_and_exclusions(self) -> None:
        # Catalog file with safe category metadata
        catalog = [{'templateUuid': 'work_a', 'name': '动作样片', 'sourceTagIds': [1300]}]
        (self.source_dir / 'catalog_all.json').write_text(json.dumps(catalog, ensure_ascii=False), encoding='utf-8')

        img1 = _img_node('i1', '主角定妆三视图')
        img2 = _img_node('i2', '雨夜窄巷场景')
        nodes = [
            img1,
            img2,
            # 1. Valid resourceMeta (list) with 15.04s overriding polluted legacy_dur=5 and settings_dur=10
            _video_node(
                'v_rm_list',
                prompt='2D日漫雨夜窄巷高速追逐，@Image1 锁定角色造型，@Image2 锁定环境场景，屈膝蓄力后蹬地腾跃，铁皮凹陷回弹，衣摆滞后甩动，倒退跟拍，无背景音乐，无字幕。',
                model='star-video2.5',
                rm_items=[{'kind': 'video', 'durationSec': 15.04, 'byteSize': 2048}],
                settings_dur=10,
                legacy_dur=5,
                mixed_list=[
                    {'nodeId': 'i1', 'mediaType': 'image', 'label': '角色设定图'},
                    {'nodeId': 'i2', 'mediaType': 'image', 'label': '雨巷背景'},
                ],
            ),
            # 2. Valid resourceMeta (dict form) on data.resourceMeta with 5.05s
            _video_node(
                'v_rm_dict',
                prompt='2D手绘赛璐璐动作追逐，0-2s急刹屈膝沉髋，2-5s狠蹬雨棚跃起格开袭击，木柄反震，头发滞后甩动，纯现场拟音，无BGM，洁净无字。',
                model='star-video2.5',
                rm_items={'item0': {'kind': 'video', 'durationSec': 5.05, 'byteSize': 1024}},
                legacy_dur=5,
                rm_on_data=True,
            ),
            # 3. Ambiguous multi-candidate resourceMeta (5s vs 15s conflict -> low confidence!)
            _video_node(
                'v_ambig',
                prompt='雨夜追逐冲刺，翻越障碍跃起落地打滑缓冲，手持跟拍，无背景音乐。',
                model='star-video2.5',
                rm_items=[{'durationSec': 5.0}, {'durationSec': 15.0}],
            ),
            # 4. Legacy default 5s ONLY (no resourceMeta, no settings.duration -> low confidence, must NOT pollute stats!)
            _video_node(
                'v_legacy',
                prompt='雨巷狂奔逃亡，急刹转身格挡反击，溅起水花，无字幕。',
                model='star-video2.5',
                rm_items=None,
                settings_dur=None,
                legacy_dur=5,
                data_url='https://cdn.example.com/legacy.mp4',
            ),
            # 5. Upscaler node -> MUST be excluded
            _video_node(
                'v_upscale',
                prompt='超分放大清晰度',
                model='topaz-video-upscaler',
                rm_items=[{'durationSec': 5.0}],
            ),
            # 6. No output resource -> MUST be excluded
            _video_node(
                'v_no_out',
                prompt='未生成完成的追逐动作草稿',
                model='star-video2.5',
                rm_items=None,
                data_url=None,
            ),
            # 7. Empty prompt -> MUST be excluded
            _video_node(
                'v_empty',
                prompt='   ',
                model='star-video2.5',
                rm_items=[{'durationSec': 5.0}],
            ),
            # 8. Duplicate normalized prompt within same work (draft variant) -> MUST be deduped
            _video_node(
                'v_rm_dict_dup',
                prompt='2D手绘赛璐璐动作追逐，0-2s急刹屈膝沉髋，2-5s狠蹬雨棚跃起格开袭击，木柄反震，头发滞后甩动，纯现场拟音，无BGM，洁净无字。  ',
                model='star-video2.5-draft',
                rm_items=None,
                legacy_dur=5,
            ),
        ]
        edges = [
            {'source': 'i1', 'target': 'v_rm_list'},
            {'source': 'i2', 'target': 'v_rm_list'},
            {'source': 'i1', 'target': 'v_rm_dict'},
            {'source': 'i2', 'target': 'v_rm_dict'},
        ]
        self._write_canvas('work_a.json', _make_canvas(
            uuid='work_a', title='雨夜动作测试', author='author_a', nodes=nodes, edges=edges, as_string_snapshot=True,
        ))

        built = prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)
        self.assertEqual(built['status'], 'ready')
        self.assertEqual(built['entry_count'], 4)  # v_rm_list, v_rm_dict, v_ambig, v_legacy
        self.assertEqual(built['skipped_upscaler'], 1)
        self.assertEqual(built['skipped_no_output'], 1)
        self.assertEqual(built['skipped_no_prompt'], 1)
        self.assertEqual(built['deduped_removed'], 1)
        self.assertEqual(built['duration_source_distribution']['resource_meta'], 2)
        self.assertEqual(built['duration_source_distribution']['ambiguous'], 1)
        self.assertEqual(built['duration_source_distribution']['legacy_default'], 1)
        self.assertEqual(built['duration_conflicts']['legacy_vs_resource_meta'], 1)
        self.assertEqual(built['duration_conflicts']['settings_vs_resource_meta'], 1)
        self.assertEqual(built['duration_conflicts']['multi_resource_ambiguous'], 1)

        # Query seedance-2.6 5s R2V action -> must get cross-version note & comparable_count == 1 (only 5.05s resource_meta!)
        res = prompt_corpus.search_examples(
            '日漫2D雨夜窄巷追逐动作，屈膝蓄力蹬地跃起格开袭击，5秒R2V',
            model='seedance-2.6',
            medium='2d_anime',
            duration=5.0,
            generation_mode='r2v',
            refs=['char.png', 'alley.png'],
            engine_dir=self.engine_dir,
            limit=3,
        )
        self.assertEqual(res['status'], 'ready')
        self.assertTrue(res['index_db_present'])
        self.assertEqual(len(res['matches']), 1)  # capped to 1 per work_id
        m = res['matches'][0]
        self.assertEqual(m['node_id'], 'v_rm_dict')
        self.assertEqual(m['model'], 'star-video2.5')
        self.assertEqual(m['model_family'], 'seedance')
        self.assertEqual(m['model_match'], 'cross_version')
        self.assertIn('跨版本参考（2.5 类比 2.6），不可直接当作 2.6 真值', m['cross_model_note'])
        self.assertEqual(m['duration_sec'], 5.05)
        self.assertEqual(m['duration_source'], 'resource_meta')
        self.assertEqual(m['duration_confidence'], 'high')
        self.assertEqual(m['evidence_status'], 'unverified_public_canvas_node')
        self.assertEqual(m['ref_summary']['image_count'], 2)
        self.assertIn('角色造型', m['ref_summary']['role_tags'])
        self.assertIn('环境场景', m['ref_summary']['role_tags'])
        self.assertTrue(1 <= len(m['transferable']) <= 3)

        # Comparable stats MUST exclude 15.04s (out of 5s band), ambiguous, AND legacy_default 5s!
        stats = res['stats']
        self.assertEqual(stats['comparable_count'], 1)
        self.assertIsNotNone(stats['char_count_median'])
        self.assertIsNotNone(stats['chars_per_sec_median'])
        self.assertIn('resource_meta_only', stats['duration_basis'])
        self.assertIn('2.5', stats['limitation_note'])

    def test_author_dominance_capping_and_work_dedup(self) -> None:
        # 3 different works by the SAME author + 2 works by other authors
        for i in range(1, 4):
            self._write_canvas(f'spam_{i}.json', _make_canvas(
                uuid=f'spam_{i}',
                title=f'霸榜作者作品{i}',
                author='same_author_xyz',
                nodes=[_video_node(
                    f'n{i}',
                    prompt=f'2D雨夜追逐动作戏，屈膝蓄力狠蹬雨棚跃起格开袭击，铁皮凹陷回弹，衣摆滞后甩动，倒退跟拍，第{i}变体，无背景音乐，无字幕。',
                    model='star-video2.5',
                    rm_items=[{'durationSec': 5.0}],
                )],
            ))
        for idx, auth in enumerate(('author_other_1', 'author_other_2'), 1):
            self._write_canvas(f'other_{idx}.json', _make_canvas(
                uuid=f'other_{idx}',
                title=f'独立作者动作{idx}',
                author=auth,
                nodes=[_video_node(
                    f'o{idx}',
                    prompt=f'日漫巷战追逐冲刺，支撑腿发力腾跃，水花飞溅，手持跟拍，独立样本{idx}。',
                    model='star-video2.5',
                    rm_items=[{'durationSec': 5.2}],
                )],
            ))

        prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)
        res = prompt_corpus.search_examples(
            '雨夜追逐动作戏，蹬地跃起格挡反击',
            model='seedance-2.6',
            duration=5.0,
            engine_dir=self.engine_dir,
            limit=3,
        )
        self.assertEqual(len(res['matches']), 3)
        work_ids = [m['work_id'] for m in res['matches']]
        # Only 1 of the 3 spam_* works can appear because all 3 share author_hash
        spam_hits = [w for w in work_ids if w.startswith('spam_')]
        self.assertEqual(len(spam_hits), 1)
        self.assertEqual(len(set(work_ids)), 3)

    def test_negation_sfx_and_dialogue_quote_false_positive_guards(self) -> None:
        self._write_canvas('quiet_dlg.json', _make_canvas(
            uuid='quiet_dlg',
            title='深夜咖啡馆文戏',
            author='auth_dlg',
            as_string_snapshot=False,
            nodes=[_video_node(
                'dlg1',
                prompt=(
                    '实拍电影质感，昏暗咖啡馆双人正反打文戏对坐，严禁打斗和追逐，无任何动作戏。'
                    '背景音效：<远处枪声与打斗声>；环境音：远处隐约传来奔跑脚步声与撞击声。'
                    '女主角眼含泪光停顿两秒，轻声说道：「你别跑了，再逼我我就打死你。」男主角沉默低头闭口倾听。'
                ),
                model='kling-v4-5',
                mode_type='singleImage2video',
                rm_items=[{'durationSec': 8.0}],
            )],
        ))

        prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)

        # Should NOT be recalled for an action chase query
        act_res = prompt_corpus.search_examples(
            '雨夜跑酷追逐，屈膝蓄力跃起格开袭击',
            model='kling-v4-5',
            duration=8.0,
            engine_dir=self.engine_dir,
            limit=3,
        )
        self.assertEqual(act_res['matches'], [])

        # SHOULD be recalled for a dialogue scene query, and must NOT have action_kinetics topic
        dlg_res = prompt_corpus.search_examples(
            '咖啡馆双人对手戏文戏对白，微表情停顿倾听',
            model='kling-v4-5',
            duration=8.0,
            engine_dir=self.engine_dir,
            limit=3,
        )
        self.assertEqual(len(dlg_res['matches']), 1)
        m = dlg_res['matches'][0]
        self.assertIn('dialogue_performance', m['topics'])
        self.assertNotIn('action_kinetics', m['topics'])
        self.assertNotIn('wuxia_martial', m['topics'])
        self.assertEqual(m['model_match'], 'exact')
        self.assertEqual(m['cross_model_note'], '')

    def test_relevance_gate_blocks_unrelated_topic_despite_exact_model_mode_duration(self) -> None:
        self._write_canvas('only_action.json', _make_canvas(
            uuid='only_action',
            title='纯武打测试',
            author='auth_act',
            nodes=[_video_node(
                'a1',
                prompt='古装竹林武侠对打，挥剑劈砍格挡反震，逆光轮廓光，高速跟拍，无背景音乐。',
                model='star-video2.5',
                mode_type='mixed2video',
                rm_items=[{'durationSec': 5.0}],
            )],
        ))
        prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)

        # Commercial product ad query with exact same model, mode, duration, and lighting -> MUST NOT recall wuxia fight!
        res = prompt_corpus.search_examples(
            '高端美妆精华液瓶身商业产品广告，逆光轮廓光，探针微距水滴拉丝',
            model='star-video2.5',
            genre='beauty_cosmetics',
            duration=5.0,
            generation_mode='r2v',
            engine_dir=self.engine_dir,
            limit=3,
        )
        self.assertEqual(res['status'], 'ready')
        self.assertEqual(res['matches'], [])

    def test_atomic_build_failure_keeps_existing_db_intact(self) -> None:
        self._write_canvas('good.json', _make_canvas(
            uuid='good_1',
            title='正常商业产品片',
            author='auth_good',
            nodes=[_video_node(
                'p1',
                prompt='商业产品广告，旗舰护肤精华液瓶身桌面微距展示，水滴滑落折射柔光，无字幕，无背景音乐。',
                model='star-video2.5',
                rm_items=[{'durationSec': 6.0}],
            )],
        ))
        first = prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)
        self.assertEqual(first['entry_count'], 1)
        db_path = prompt_corpus.default_corpus_db_path(self.engine_dir)
        before_bytes = db_path.read_bytes()

        # 1. Empty directory fails cleanly and preserves existing DB
        empty_dir = self.tmp_dir / 'empty_src'
        empty_dir.mkdir()
        with self.assertRaises(ValueError):
            prompt_corpus.build_index(empty_dir, engine_dir=self.engine_dir)
        self.assertEqual(db_path.read_bytes(), before_bytes)

        # 2. Directory containing only invalid/no-output JSON fails cleanly and preserves existing DB
        bad_dir = self.tmp_dir / 'bad_src'
        bad_dir.mkdir()
        (bad_dir / 'broken.json').write_text(json.dumps(_make_canvas(
            uuid='bad_1',
            nodes=[_video_node('x1', prompt='', model='topaz-video-upscaler', data_url=None)],
        )), encoding='utf-8')
        with self.assertRaises(ValueError):
            prompt_corpus.build_index(bad_dir, engine_dir=self.engine_dir)
        self.assertEqual(db_path.read_bytes(), before_bytes)
        self.assertEqual(prompt_corpus.index_status(engine_dir=self.engine_dir)['entry_count'], 1)

    def test_privacy_sanitization_no_raw_prompt_url_secret_path_or_author_in_db(self) -> None:
        unique_secret_phrase = 'UNIQUE_STORY_CHARACTER_ZHAO_XIAOMING_998877'
        signed_url = 'https://private-bucket.example.com/clip.mp4?sig=ABCDEF123456&token=SECRET_TOK_99'
        local_path = r'C:\Users\SecretAlice\Documents\private_script.txt'
        real_author = 'RealAuthor_ZhangSan_VIP'
        real_email = 'alice.secret@example.com'
        real_phone = '13987654321'

        self._write_canvas('privacy.json', _make_canvas(
            uuid='priv_001',
            title=f'商业广告 {signed_url} {real_email} {real_phone} {local_path}',
            author=real_author,
            nickname=real_author,
            nodes=[_video_node(
                'priv_n1',
                prompt=(
                    f'商业产品广告特写，{unique_secret_phrase} 拿着护肤精华液瓶身展示，'
                    f'参考路径 {local_path} 与链接 {signed_url}，探针微距水珠飞溅，无字幕无BGM。'
                ),
                model='star-video2.5',
                rm_items=[{'durationSec': 5.0, 'sourceUrl': signed_url}],
                data_url=signed_url,
            )],
        ))

        prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)
        db_path = prompt_corpus.default_corpus_db_path(self.engine_dir)
        raw_db_text = db_path.read_bytes().decode('latin1', errors='ignore')
        for forbidden in (
            unique_secret_phrase,
            'private-bucket.example.com',
            'ABCDEF123456',
            'SECRET_TOK_99',
            'SecretAlice',
            real_author,
            real_email,
            real_phone,
        ):
            self.assertNotIn(forbidden, raw_db_text, f'Forbidden string leaked into SQLite DB: {forbidden}')

        # Also verify search output has zero leaks
        res = prompt_corpus.search_examples(
            '护肤精华液商业产品广告微距展示',
            model='star-video2.5',
            duration=5.0,
            engine_dir=self.engine_dir,
            limit=3,
        )
        self.assertEqual(len(res['matches']), 1)
        out_json = json.dumps(res, ensure_ascii=False)
        for forbidden in (
            unique_secret_phrase,
            'private-bucket.example.com',
            'ABCDEF123456',
            'SecretAlice',
            real_author,
            real_email,
            real_phone,
        ):
            self.assertNotIn(forbidden, out_json)

        # Also verify non-video query returns clean empty response
        img_res = prompt_corpus.search_examples(
            '护肤品海报',
            is_video=False,
            engine_dir=self.engine_dir,
        )
        self.assertEqual(img_res['status'], 'ready')
        self.assertEqual(img_res['matches'], [])

    def test_template_braces_do_not_trigger_dialogue_and_duration_band_ranks_closer_higher(self) -> None:
        self._write_canvas('short_5s.json', _make_canvas(
            uuid='short_5s',
            title='短动作5秒样本',
            author='auth_s1',
            nodes=[_video_node(
                's5',
                prompt='2D日漫雨巷追逐，{{Mixed1}} 锁定角色，{{Mixed2}} 锁定场景，屈膝蓄力蹬地跃起，铁皮凹陷回弹，无背景音乐。',
                model='star-video2.5',
                rm_items=[{'durationSec': 5.1}],
            )],
        ))
        self._write_canvas('long_30s.json', _make_canvas(
            uuid='long_30s',
            title='长动作30秒样本',
            author='auth_s2',
            nodes=[_video_node(
                's30',
                prompt='2D日漫雨巷追逐打斗，{{Mixed1}} 锁定角色，屈膝蓄力狠蹬腾跃格挡劈砍，铁皮凹陷回弹，衣摆滞后甩动，喘息缓冲，无字幕无BGM。',
                model='star-video2.5',
                rm_items=[{'durationSec': 30.0}],
            )],
        ))
        prompt_corpus.build_index(self.source_dir, engine_dir=self.engine_dir)
        res = prompt_corpus.search_examples(
            '2D日漫雨夜追逐动作，屈膝蓄力跃起格开袭击',
            model='seedance-2.6',
            medium='2d_anime',
            duration=5.0,
            generation_mode='r2v',
            engine_dir=self.engine_dir,
            limit=2,
        )
        self.assertEqual(len(res['matches']), 2)
        # 5.1s sample MUST rank ahead of 30.0s sample for a 5.0s query
        self.assertEqual(res['matches'][0]['work_id'], 'short_5s')
        # {{Mixed1}} / {{Mixed2}} MUST NOT falsely trigger dialogue_performance
        self.assertNotIn('dialogue_performance', res['matches'][0]['topics'])


if __name__ == '__main__':
    unittest.main()
