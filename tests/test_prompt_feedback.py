"""Unit tests for prompt_feedback.py (model-specific real-generation feedback library)."""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

root = Path(__file__).resolve().parents[1]
scripts_dir = root / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for p in (str(root / 'src'), str(scripts_dir)):
    if p not in sys.path:
        sys.path.insert(0, p)

import prompt_feedback  # noqa: E402


def _create_legacy_prompt_cases_db(db_path: Path) -> None:
    """Create a pre-upgrade 12-column prompt_cases SQLite DB with legacy rows."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            '''
            CREATE TABLE prompt_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                model_version TEXT NOT NULL,
                model_family TEXT NOT NULL,
                generation_mode TEXT NOT NULL,
                medium TEXT NOT NULL,
                genre TEXT NOT NULL,
                outcome TEXT NOT NULL,
                topics_json TEXT NOT NULL,
                issue_codes_json TEXT NOT NULL,
                verified_actions_json TEXT NOT NULL,
                source_summary TEXT NOT NULL
            )
            '''
        )
        conn.execute(
            '''
            INSERT INTO prompt_cases (
                fingerprint, created_at, model_version, model_family, generation_mode,
                medium, genre, outcome, topics_json, issue_codes_json, verified_actions_json, source_summary
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                'legacyfp0001',
                '2026-10-01T00:00:00+00:00',
                'seedance-2.6',
                'seedance',
                'r2v',
                '2d_anime',
                'theatrical_anime',
                'success',
                json.dumps(['action_kinetics'], ensure_ascii=False),
                json.dumps(['freeze_stall'], ensure_ascii=False),
                json.dumps(['删除逐帧定格字眼改为连续动作'], ensure_ascii=False),
                'human_review',
            ),
        )
        conn.execute(
            '''
            INSERT INTO prompt_cases (
                fingerprint, created_at, model_version, model_family, generation_mode,
                medium, genre, outcome, topics_json, issue_codes_json, verified_actions_json, source_summary
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                'legacyfp0002',
                '2026-10-02T00:00:00+00:00',
                'seedance-2.6',
                'seedance',
                'r2v',
                '2d_anime',
                'theatrical_anime',
                'failure',
                json.dumps(['action_kinetics'], ensure_ascii=False),
                json.dumps(['hard_cut'], ensure_ascii=False),
                json.dumps(['叠加五段快速分拍'], ensure_ascii=False),
                'human_review',
            ),
        )
        conn.commit()
    finally:
        conn.close()


class PromptFeedbackTests(unittest.TestCase):
    def test_readonly_query_never_creates_db(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            res = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                topics=['action_kinetics'],
                engine_dir=td,
            )
            self.assertEqual(res, [])
            self.assertFalse(db_path.exists())

    def test_legacy_table_readonly_and_lossless_migration(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            _create_legacy_prompt_cases_db(db_path)

            # 1. Read-only query on legacy table before migration: never promotes legacy rows to verified
            before = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                topics=['action_kinetics'],
                engine_dir=td,
                limit=5,
            )
            self.assertEqual(len(before), 2)
            for item in before:
                self.assertEqual(item['verification_level'], 'legacy_unverified')
                self.assertEqual(item['verified_success_actions'], [])
                self.assertEqual(item['verified_actions'], [])
                self.assertIn('legacy_unverified', item['recommendation_guard'])

            # include_unverified=False must exclude legacy_unverified rows
            verified_only_before = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                topics=['action_kinetics'],
                engine_dir=td,
                include_unverified=False,
            )
            self.assertEqual(verified_only_before, [])

            # 2. Recording a new case triggers lossless ALTER TABLE migration keeping old rows intact
            rec = prompt_feedback.record_case(
                prompt='rain alley action chase',
                model='seedance-2.6',
                submodel='seedance_26_pro',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={
                    'outcome': 'success',
                    'generation_verified': True,
                    'issues': [{'code': 'no_recoil_slide'}],
                    'verified_actions': ['补充落地反震滑退与重心压低动作'],
                },
                engine_dir=td,
            )
            self.assertTrue(rec['recorded'])
            self.assertEqual(rec['verification_level'], 'verified_after_generation')
            self.assertFalse(rec['demoted_unverified_actions'])

            conn = sqlite3.connect(str(db_path))
            try:
                cols = {r[1] for r in conn.execute('PRAGMA table_info(prompt_cases)').fetchall()}
                self.assertTrue({'submodel', 'verification_level', 'verified_success_actions_json', 'unverified_hypotheses_json', 'failed_actions_json'}.issubset(cols))
                total_rows = conn.execute('SELECT COUNT(*) FROM prompt_cases').fetchone()[0]
                self.assertEqual(total_rows, 3)
                legacy_row = conn.execute(
                    "SELECT verification_level, verified_success_actions_json, unverified_hypotheses_json FROM prompt_cases WHERE fingerprint = 'legacyfp0001'"
                ).fetchone()
                self.assertEqual(legacy_row[0], 'legacy_unverified')
                self.assertEqual(json.loads(legacy_row[1]), [])
                self.assertEqual(json.loads(legacy_row[2]), ['删除逐帧定格字眼改为连续动作'])
                legacy_fail = conn.execute(
                    "SELECT verification_level, verified_success_actions_json, failed_actions_json FROM prompt_cases WHERE fingerprint = 'legacyfp0002'"
                ).fetchone()
                self.assertEqual(legacy_fail[0], 'legacy_unverified')
                self.assertEqual(json.loads(legacy_fail[1]), [])
                self.assertEqual(json.loads(legacy_fail[2]), ['叠加五段快速分拍'])
            finally:
                conn.close()

            # include_unverified=False now returns ONLY the newly verified row
            verified_only_after = prompt_feedback.query_cases(
                model='seedance-2.6',
                submodel='seedance_26_pro',
                generation_mode='r2v',
                topics=['action_kinetics'],
                engine_dir=td,
                include_unverified=False,
            )
            self.assertEqual(len(verified_only_after), 1)
            self.assertEqual(verified_only_after[0]['verification_level'], 'verified_after_generation')
            self.assertEqual(verified_only_after[0]['verified_success_actions'], ['补充落地反震滑退与重心压低动作'])

    def test_demotion_of_unverified_mixed_and_failed_actions(self):
        with tempfile.TemporaryDirectory() as td:
            # 1. outcome='mixed' with verified_actions must demote to unverified_hypotheses (compat with old test)
            rec_mixed = prompt_feedback.record_case(
                prompt='mixed clip',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={
                    'outcome': 'mixed',
                    'issues': [{'code': 'freeze_stall'}, {'code': 'duplicate_prop_asset'}],
                    'verified_actions': ['删除定格两帧字眼改为连续动作'],
                },
                engine_dir=td,
            )
            self.assertTrue(rec_mixed['recorded'])
            self.assertEqual(rec_mixed['outcome'], 'mixed')
            self.assertEqual(rec_mixed['verification_level'], 'observed_unverified')
            self.assertTrue(rec_mixed['demoted_unverified_actions'])
            self.assertEqual(rec_mixed['verified_success_actions'], [])
            self.assertEqual(rec_mixed['unverified_hypotheses'], ['删除定格两帧字眼改为连续动作'])

            # Dedupe identical mixed case
            rec_mixed_dup = prompt_feedback.record_case(
                prompt='different raw prompt text should not break dedupe',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={
                    'outcome': 'mixed',
                    'issues': [{'code': 'freeze_stall'}, {'code': 'duplicate_prop_asset'}],
                    'verified_actions': ['删除定格两帧字眼改为连续动作'],
                },
                engine_dir=td,
            )
            self.assertFalse(rec_mixed_dup['recorded'])
            self.assertTrue(rec_mixed_dup['deduped'])

            # 2. outcome='success' WITHOUT generation_verified / evidence must ALSO demote!
            rec_unproved_success = prompt_feedback.record_case(
                prompt='unproved success',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['lighting_craft'],
                review={
                    'outcome': 'success',
                    'verified_actions': ['纸上谈兵的未实拍改法'],
                },
                engine_dir=td,
            )
            self.assertTrue(rec_unproved_success['recorded'])
            self.assertEqual(rec_unproved_success['verification_level'], 'observed_unverified')
            self.assertTrue(rec_unproved_success['demoted_unverified_actions'])
            self.assertEqual(rec_unproved_success['verified_success_actions'], [])
            self.assertEqual(rec_unproved_success['unverified_hypotheses'], ['纸上谈兵的未实拍改法'])

            # 3. outcome='failure' moves actions into failed_actions and marks failed_experiment
            rec_fail = prompt_feedback.record_case(
                prompt='failed shot',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['camera_motion'],
                review={
                    'outcome': 'failure',
                    'issues': [{'code': 'trajectory_conflict'}, {'code': 'unknown_weird_code_$$$'}],
                    'verified_actions': ['同时要求固定机位和高速甩摇'],
                },
                engine_dir=td,
            )
            self.assertEqual(rec_fail['verification_level'], 'failed_experiment')
            self.assertTrue(rec_fail['demoted_unverified_actions'])
            self.assertEqual(rec_fail['verified_success_actions'], [])
            self.assertEqual(rec_fail['failed_actions'], ['同时要求固定机位和高速甩摇'])
            self.assertIn('trajectory_conflict', rec_fail['observed_issues'])
            self.assertIn('other_issue', rec_fail['observed_issues'])

            # 4. outcome='success' WITH local media evidence IS accepted as verified_after_generation
            rec_ev = prompt_feedback.record_case(
                prompt='verified with local evidence',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={
                    'outcome': 'success',
                    'verified_actions': ['压缩为两段连续发力弧并核验实拍成片'],
                },
                evidence={'media': 'C:\\Users\\alice\\private\\shot_01.mp4', 'kind': 'video'},
                engine_dir=td,
            )
            self.assertEqual(rec_ev['verification_level'], 'verified_after_generation')
            self.assertFalse(rec_ev['demoted_unverified_actions'])
            self.assertEqual(rec_ev['verified_success_actions'], ['压缩为两段连续发力弧并核验实拍成片'])

            found = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                topics=['action_kinetics'],
                engine_dir=td,
                limit=5,
            )
            self.assertEqual(len(found), 2)
            # Verified case ranks above unverified mixed case
            self.assertEqual(found[0]['verification_level'], 'verified_after_generation')
            self.assertEqual(found[1]['outcome'], 'mixed')
            self.assertEqual(found[1]['verified_success_actions'], [])
            self.assertEqual(found[1]['unverified_hypotheses'], ['删除定格两帧字眼改为连续动作'])

    def test_privacy_sanitization_strips_secrets_paths_urls_emails_quotes_and_raw_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            prompt_feedback.record_case(
                prompt='RAW_PROMPT_MUST_NEVER_BE_STORED_99999 "机密对白内容"',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='live_action',
                genre='commercial_ad',
                topics=['product_ad'],
                review={
                    'outcome': 'success',
                    'generation_verified': True,
                    'issues': [{'code': 'lighting_mismatch'}, {'code': 'https://evil.com/secret?token=abc'}],
                    'verified_actions': [
                        '调整主光参考 https://miting.me/media/a.png?sig=secret999&api_key=xyz123',
                        '删除 C:\\Users\\alice\\secret_project\\shot.mp4 与 /Users/bob/private/ref.png',
                        '避免泄露 sk-proj1234567890abcdef Bearer eyJhbGciOiJIUzI1NiJ9 password=hunter2 alice@corp.example "不可落库台词"',
                    ],
                },
                evidence={'media': 'C:\\Users\\alice\\secret_project\\render.mp4', 'kind': 'video'},
                engine_dir=td,
            )
            conn = sqlite3.connect(str(db_path))
            try:
                raw_dump = json.dumps(conn.execute('SELECT * FROM prompt_cases').fetchall(), ensure_ascii=False)
            finally:
                conn.close()

            for forbidden in (
                'RAW_PROMPT_MUST_NEVER_BE_STORED_99999',
                '机密对白内容',
                'miting.me',
                'sig=secret999',
                'api_key=xyz123',
                'secret_project',
                '/Users/bob/private',
                'sk-proj1234567890abcdef',
                'eyJhbGciOiJIUzI1NiJ9',
                'hunter2',
                'alice@corp.example',
                '不可落库台词',
                'evil.com',
            ):
                self.assertNotIn(forbidden, raw_dump)

    def test_corrupt_db_and_malformed_json_degrade_safely(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            # 1. Corrupt non-sqlite file
            db_path.write_bytes(b'not a valid sqlite database payload !!!')
            res = prompt_feedback.query_cases(model='seedance-2.6', engine_dir=td)
            self.assertEqual(res, [])

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / 'prompt_cases.sqlite3'
            prompt_feedback.record_case(
                prompt='valid row',
                model='seedance-2.6',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={'outcome': 'success', 'generation_verified': True, 'verified_actions': ['保持单一运动轨迹']},
                engine_dir=td,
            )
            # Corrupt JSON columns inside SQLite row
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute(
                    "UPDATE prompt_cases SET issue_codes_json = '{bad_json', verified_success_actions_json = '[[broken', evidence_summary_json = 'not_json'"
                )
                conn.commit()
            finally:
                conn.close()

            res = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                topics=['action_kinetics'],
                engine_dir=td,
            )
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]['observed_issues'], [])
            self.assertEqual(res[0]['verified_success_actions'], [])
            self.assertEqual(res[0]['evidence_summary'], {})

    def test_irrelevant_rejection_and_cross_version_labeling(self):
        with tempfile.TemporaryDirectory() as td:
            # Record action anime case on seedance-2.5 and seedance-2.6 (with submodel)
            prompt_feedback.record_case(
                prompt='anime action 2.5',
                model='seedance-2.5',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={
                    'outcome': 'success',
                    'generation_verified': True,
                    'verified_actions': ['保持单镜连续动作'],
                },
                engine_dir=td,
            )
            prompt_feedback.record_case(
                prompt='anime action 2.6 pro',
                model='seedance-2.6',
                submodel='pro_v1',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                review={
                    'outcome': 'success',
                    'generation_verified': True,
                    'verified_actions': ['保留2段主动作弧'],
                },
                engine_dir=td,
            )

            # 1. Irrelevant topic + genre on the SAME model & mode MUST be rejected
            irrelevant = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                medium='live_action',
                genre='commercial_ad',
                topics=['product_macro'],
                engine_dir=td,
            )
            self.assertEqual(irrelevant, [])

            # Even without medium, querying unrelated topic alone on same model+mode must be rejected
            irrelevant_topic_only = prompt_feedback.query_cases(
                model='seedance-2.6',
                generation_mode='r2v',
                topics=['skincare_tvc'],
                engine_dir=td,
            )
            self.assertEqual(irrelevant_topic_only, [])

            # 2. Exact version + submodel outranks cross-version; cross-version is explicitly flagged
            matches = prompt_feedback.query_cases(
                model='seedance-2.6',
                submodel='pro_v1',
                generation_mode='r2v',
                medium='2d_anime',
                genre='theatrical_anime',
                topics=['action_kinetics'],
                engine_dir=td,
                limit=5,
            )
            self.assertEqual(len(matches), 2)
            self.assertEqual(matches[0]['model_version'], 'seedance-2.6')
            self.assertEqual(matches[0]['version_match'], 'exact_submodel')
            self.assertIsNone(matches[0]['version_warning'])
            self.assertEqual(matches[0]['medium_match'], 'exact')

            self.assertEqual(matches[1]['model_version'], 'seedance-2.5')
            self.assertEqual(matches[1]['version_match'], 'cross_version')
            self.assertIsNotNone(matches[1]['version_warning'])
            self.assertIn('Cross-version', matches[1]['version_warning'])


if __name__ == '__main__':
    unittest.main()
