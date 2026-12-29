"""Unit tests for strict audit edit_review provenance, review-edit guards, and condition-scoped project reuse."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / 'src' / 'openedit_engine' / 'runtime' / 'scripts'
for _p in (str(ROOT / 'src'), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import audit_project  # noqa: E402
import edit_review  # noqa: E402
import editorial_ops  # noqa: E402
import knowledge_router  # noqa: E402
import prompt_craft  # noqa: E402
import runtime_core as core  # noqa: E402


def _make_video(dst: Path, duration: float = 2.5) -> Path:
    subprocess.run(
        [
            core.tool('ffmpeg'), '-v', 'error', '-nostdin', '-y',
            '-f', 'lavfi', '-i', f'color=c=#334155:s=320x180:r=30:d={duration}',
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(dst),
        ],
        check=True, capture_output=True,
    )
    return dst


def _create_verified_build_dir(bdir: Path, norm_plan: dict, export_path: Path, ov_name: str, recipe: str) -> str:
    bdir.mkdir(parents=True, exist_ok=True)
    ov_dir = bdir / 'overlays' / f'00_{ov_name}'
    ov_dir.mkdir(parents=True, exist_ok=True)
    mov_p = ov_dir / f'{ov_name}.mov'
    mov_p.write_bytes(b'synthetic-verified-overlay-test-double')
    mov_sha = hashlib.sha256(mov_p.read_bytes()).hexdigest()
    exp_sha = hashlib.sha256(export_path.read_bytes()).hexdigest()
    (bdir / 'build-report.json').write_text(
        json.dumps({
            'status': 'passed',
            'plan_sha256': edit_review.plan_content_sha256(norm_plan),
            'export': {'sha256': exp_sha},
            'overlays': [{
                'comp': ov_name,
                'recipe': recipe,
                'status': 'passed',
                'overlay_video': {'strict_decode': 'passed', 'sha256': mov_sha},
            }],
        }, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    return f'overlays/00_{ov_name}/{ov_name}.mov'


def _write_audit_fixture(
    proj_dir: Path,
    audit_name: str,
    *,
    plan_path: Path,
    plan: dict,
    export_path: Path,
    style_profile: str | None = 'commercial',
    build_dir: Path | None = None,
    ov_strict_key: str | None = None,
    blowout_times: list[float] | None = None,
) -> Path:
    exp_sha = hashlib.sha256(export_path.read_bytes()).hexdigest()
    sd = {'export': 'passed'}
    if ov_strict_key:
        sd[ov_strict_key] = 'passed'
    er = edit_review.build_edit_review(
        plan=plan,
        probes={},
        plan_path=plan_path,
        build_dir=build_dir,
        export_probe={'sha256': exp_sha},
        strict_decode=sd,
        editorial_qc={'luma_shocks': [{'time_a': 0.5, 'time_b': 0.75}]},
        visual_qc={'blowout_frames': [{'time': t, 'is_blowout': True} for t in (blowout_times or [])], 'black_frames': []},
        audio_qc={'pass_qc': False, 'warnings': ['silent test clip']},
        motion_qc={'frozen_segments': []},
        profile_name=style_profile,
    )
    audit_dir = proj_dir / audit_name
    audit_dir.mkdir(parents=True, exist_ok=True)
    report_path = audit_dir / 'audit-report.json'
    report_path.write_text(
        json.dumps({
            'status': 'attention',
            'operation': 'audit',
            'effective_profile': style_profile,
            'export_probe': {'sha256': exp_sha},
            'strict_decode': sd,
            'edit_review': er,
            'continuous_audiovisual_review': 'unverified',
        }, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    return report_path


class EditReviewAndMemoryTests(unittest.TestCase):
    def test_no_fake_export_verified_without_build_or_for_pure_editorial_or_voice(self):
        with tempfile.TemporaryDirectory(prefix='oe-er-strict-') as tmp:
            proj = Path(tmp)
            vid = _make_video(proj / 'bg.mp4', 2.0)
            p_path = proj / 'plan.json'

            # 1. Pure editorial reason (doctor interview) MUST NOT become export_verified even with export hash
            plan_doc = {
                'schema_version': 2, 'name': 'doc', 'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': str(vid), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'reason': '医生访谈要朴实，只剪掉停顿，保留原声，不做特效'}],
            }
            er_doc = edit_review.build_edit_review(
                plan=plan_doc, probes={}, plan_path=p_path,
                export_probe={'sha256': 'a' * 64}, strict_decode={'export': 'passed'},
            )
            self.assertEqual(er_doc['items'][0]['implementation_status'], 'candidate_only')

            # 2. Structural editorial.role=reaction -> at most in_plan (never export_verified)
            plan_react = {
                'schema_version': 2, 'name': 'react', 'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': str(vid), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'editorial': {'role': 'reaction'}}],
            }
            er_react = edit_review.build_edit_review(
                plan=plan_react, probes={}, plan_path=p_path,
                export_probe={'sha256': 'a' * 64}, strict_decode={'export': 'passed'},
            )
            self.assertEqual(er_react['items'][0]['implementation_status'], 'in_plan')

            # 3. Whole-film voice track spanning a cut MUST NOT be misclassified as J-cut
            plan_voice = {
                'schema_version': 2, 'name': 'voice_span', 'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [
                    {'path': str(vid), 'start': 0.0, 'duration': 2.0, 'track': 'video'},
                    {'path': str(vid), 'start': 2.0, 'duration': 2.0, 'track': 'video', 'reason': '门还没开就先听见海浪，让观众知道他想起了那年夏天'},
                ],
                'audio': [{'path': str(vid), 'start': 0.0, 'duration': 4.0, 'track': 'voice'}],
            }
            er_voice = edit_review.build_edit_review(
                plan=plan_voice, probes={}, plan_path=p_path,
                export_probe={'sha256': 'a' * 64}, strict_decode={'export': 'passed'},
                motion_qc={'frozen_segments': [{'start': 0.0, 'end': 2.0}]},
            )
            j_item = next(it for it in er_voice['items'] if it['intent'] == 'j_cut_audio_lead')
            self.assertEqual(j_item['implementation_status'], 'candidate_only')
            # Audio item MUST NOT get unrelated visual frozen_segment QC
            self.assertEqual(j_item['localized_qc'], [])

    def test_overlay_provenance_sha_verification_and_localized_qc(self):
        with tempfile.TemporaryDirectory(prefix='oe-er-ov-') as tmp:
            proj = Path(tmp) / 'proj_ov'
            proj.mkdir()
            vid = _make_video(proj / 'bg.mp4', 2.5)
            export_mp4 = _make_video(proj / 'out.mp4', 2.5)
            plan = {
                'schema_version': 2, 'name': 'legacy_demo', 'style_profile': 'commercial',
                'canvas': {'width': 1280, 'height': 720, 'fps': 30},
                'clips': [{'path': str(vid), 'start': 0.0, 'duration': 2.5, 'track': 'video'}],
                'overlays': [{
                    'name': 'try_pixel', 'track': 'overlay', 'start': 0.0, 'duration': 2.0,
                    'recipe': 'pixel_type_converge', 'params': {'text': '归潮'},
                }],
            }
            plan_path = proj / 'edit-plan.json'
            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
            norm_plan, _, _ = core.validate_plan(plan_path)
            bdir = proj / 'build-v1'
            ov_key = _create_verified_build_dir(bdir, norm_plan, export_mp4, 'try_pixel', 'pixel_type_converge')

            audit_p = _write_audit_fixture(
                proj, 'audit-v1', plan_path=plan_path, plan=norm_plan, export_path=export_mp4,
                build_dir=bdir, ov_strict_key=ov_key, blowout_times=[0.8, 2.4],
            )
            er = json.loads(audit_p.read_text(encoding='utf-8'))['edit_review']
            self.assertEqual(er['items'][0]['implementation_status'], 'export_verified')
            blow = [q for q in er['items'][0]['localized_qc'] if q['code'] == 'highlight_blowout_in_window']
            self.assertEqual(blow[0]['times'], [0.8])
            self.assertTrue(any('全局音频' in n for n in er['global_qc_notes']))

            # Tampering overlay .mov bytes breaks SHA match -> downgrades to in_plan
            (bdir / 'overlays' / '00_try_pixel' / 'try_pixel.mov').write_bytes(b'tampered')
            er_bad = edit_review.build_edit_review(
                plan=norm_plan, probes={}, plan_path=plan_path, build_dir=bdir,
                export_probe={'sha256': hashlib.sha256(export_mp4.read_bytes()).hexdigest()},
                strict_decode={'export': 'passed', ov_key: 'passed'},
            )
            self.assertEqual(er_bad['items'][0]['implementation_status'], 'in_plan')

    def test_condition_scoped_reuse_conflict_detection_and_corruption_guards(self):
        with tempfile.TemporaryDirectory(prefix='oe-er-cond-') as tmp:
            root = Path(tmp)
            proj_a = root / 'project_alpha'
            proj_b = root / 'project_beta'
            proj_a.mkdir()
            proj_b.mkdir()
            vid = _make_video(proj_a / 'bg.mp4', 2.5)
            export_mp4 = _make_video(proj_a / 'final.mp4', 2.5)
            wrong_mp4 = _make_video(proj_a / 'other.mp4', 1.0)

            plan = {
                'schema_version': 2, 'name': 'alpha_v1', 'style_profile': 'commercial',
                'canvas': {'width': 1280, 'height': 720, 'fps': 30},
                'clips': [{'path': str(vid), 'start': 0.0, 'duration': 2.5, 'track': 'video'}],
                'overlays': [{
                    'name': 'try_pixel', 'track': 'overlay', 'start': 0.0, 'duration': 2.0,
                    'recipe': 'pixel_type_converge', 'params': {'text': '归潮'},
                }],
            }
            plan_path = proj_a / 'edit-plan.json'
            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
            norm_plan, _, _ = core.validate_plan(plan_path)
            bdir = proj_a / 'build-v1'
            ov_key = _create_verified_build_dir(bdir, norm_plan, export_mp4, 'try_pixel', 'pixel_type_converge')
            audit_p = _write_audit_fixture(
                proj_a, 'audit-v1', plan_path=plan_path, plan=norm_plan, export_path=export_mp4,
                style_profile='commercial', build_dir=bdir, ov_strict_key=ov_key, blowout_times=[0.9],
            )
            audit_orig_sha = hashlib.sha256(audit_p.read_bytes()).hexdigest()
            item_id = json.loads(audit_p.read_text(encoding='utf-8'))['edit_review']['items'][0]['item_id']

            # Guard: item_id + mismatched window or intent rejected
            with self.assertRaises(ValueError):
                edit_review.record_edit_feedback(audit_p, {
                    'item_id': item_id, 'window': [2.2, 2.5], 'source': 'agent_visual_check',
                    'outcome': 'observed', 'evidence_basis': ['rendered_frames'],
                    'condition': '暗色干净底', 'observation': '窗口外', 'next_action_code': 'check_readability',
                })
            with self.assertRaises(ValueError):
                edit_review.record_edit_feedback(audit_p, {
                    'item_id': item_id, 'source': 'agent_visual_check', 'outcome': 'accepted',
                    'evidence_basis': ['rendered_frames'], 'condition': '暗色干净底',
                    'observation': '代理不可标接受', 'next_action_code': 'keep_current',
                })
            with self.assertRaises(ValueError):
                edit_review.record_edit_feedback(audit_p, {
                    'item_id': item_id, 'source': 'user_review', 'outcome': 'accepted',
                    'evidence_basis': ['technical_qc'], 'condition': '暗色干净底',
                    'observation': '纯技术不可标接受', 'next_action_code': 'keep_current',
                })
            with self.assertRaises(ValueError):
                edit_review.record_edit_feedback(audit_p, {
                    'item_id': item_id, 'source': 'agent_visual_check', 'outcome': 'observed',
                    'evidence_basis': ['rendered_frames'], 'condition': '暗色干净底',
                    'observation': '错哈希', 'next_action_code': 'check_readability',
                }, export_path=wrong_mp4)

            # Valid Agent observation with sanitization & dedup
            obs = {
                'item_id': item_id, 'source': 'agent_visual_check', 'outcome': 'observed',
                'evidence_basis': ['rendered_frames', 'practice_compare'],
                'condition': r'暗色干净底 C:\secret\client.mp4 sk-1234567890abcdef',
                'observation': '末尾字形清楚，但“机密台词”及 https://private.local/x 不应落盘',
                'next_action_code': 'check_readability',
            }
            r1 = editorial_ops.run_review_edit(type('A', (), {
                'audit': str(audit_p), 'feedback': json.dumps(obs, ensure_ascii=False), 'export': str(export_mp4),
            })())
            self.assertEqual((r1['status'], r1['deduplicated']), ('passed', False))
            self.assertEqual(hashlib.sha256(audit_p.read_bytes()).hexdigest(), audit_orig_sha)
            fb_raw = (audit_p.parent / 'edit-feedback.json').read_text(encoding='utf-8')
            for leaked in ('sk-1234567890abcdef', 'private.local', '机密台词', 'client.mp4'):
                self.assertNotIn(leaked, fb_raw)
            self.assertTrue(edit_review.record_edit_feedback(audit_p, obs, export_path=export_mp4)['deduplicated'])

            # User rejects under busy_background AND accepts under clean_background -> distinct conditions, NOT a conflict!
            edit_review.record_edit_feedback(audit_p, {
                'item_id': item_id, 'source': 'user_review', 'outcome': 'rejected',
                'evidence_basis': ['human_watch_listen', 'practice_compare'],
                'condition': '背景纹理较杂时碎块太乱',
                'observation': '杂乱背景下方块聚字发糊，改回无框静态片名',
                'next_action_code': 'prefer_baseline',
            }, export_path=export_mp4)
            edit_review.record_edit_feedback(audit_p, {
                'item_id': item_id, 'source': 'user_review', 'outcome': 'accepted',
                'evidence_basis': ['human_watch_listen'],
                'condition': '暗色干净底景下',
                'observation': '在暗色干净底上聚字清楚成立',
                'next_action_code': 'keep_current',
            }, export_path=export_mp4)

            # 1) Same project + commercial + busy_background -> flips back to baseline
            r_busy = prompt_craft.recommend_workflow(
                genre='fashion_luxury',
                brief='背景纹理较杂，片名像散落的碎方块从两边聚成清楚的字',
                stage='edit', project_dir=proj_a,
            )
            d_busy = next(d for d in r_busy['knowledge_review']['edit_decisions'] if d['intent'] == 'pixel_title_converge')
            self.assertEqual((d_busy['state'], d_busy['recipe']), ('baseline', None))
            self.assertFalse(d_busy['project_memory']['user_feedback_summary']['conflict'])

            # 2) Same project + commercial + clean_background -> keeps recipe with accepted record, NOT conflict
            r_clean = prompt_craft.recommend_workflow(
                genre='fashion_luxury',
                brief='暗色干净底景，片名像散落的碎方块从两边聚成清楚的字',
                stage='edit', project_dir=proj_a,
            )
            d_clean = next(d for d in r_clean['knowledge_review']['edit_decisions'] if d['intent'] == 'pixel_title_converge')
            self.assertEqual(d_clean['recipe'], 'pixel_type_converge')
            self.assertEqual(d_clean['project_memory']['user_feedback_summary']['matched_accepted_count'], 1)
            self.assertFalse(d_clean['project_memory']['user_feedback_summary']['conflict'])

            # 3) Same project + commercial + unspecified condition -> only warns, does NOT blindly revert
            r_unspec = knowledge_router.route_knowledge(
                style_profile='commercial', brief='片名像散落的碎方块从两边聚成清楚的字', stage='edit', project_dir=proj_a,
            )
            d_unspec = next(d for d in r_unspec['edit_decisions'] if d['intent'] == 'pixel_title_converge')
            self.assertEqual(d_unspec['recipe'], 'pixel_type_converge')
            self.assertGreater(d_unspec['project_memory']['user_feedback_summary']['other_condition_count'], 0)

            # 4) Unknown style_profile=None does NOT inherit commercial rejection blindly
            r_nostyle = knowledge_router.route_knowledge(
                brief='背景纹理较杂，片名像散落的碎方块从两边聚成清楚的字', stage='edit', project_dir=proj_a,
            )
            d_ns = next(d for d in r_nostyle['edit_decisions'] if d['intent'] == 'pixel_title_converge')
            self.assertEqual(d_ns['recipe'], 'pixel_type_converge')

            # 5) Explicit user naming overrides busy_background rejection
            r_exp = knowledge_router.route_knowledge(
                style_profile='commercial',
                brief='背景纹理较杂，但还是明确用 pixel_type_converge 做像素方块文字汇聚',
                stage='edit', project_dir=proj_a,
            )
            d_exp = next(d for d in r_exp['edit_decisions'] if d['intent'] == 'pixel_title_converge')
            self.assertEqual(d_exp['recipe'], 'pixel_type_converge')

            # 6) Different project stays completely isolated and untouched
            r_other = knowledge_router.route_knowledge(
                style_profile='commercial', brief='背景纹理较杂，片名像散落的碎方块从两边聚成清楚的字', stage='edit', project_dir=proj_b,
            )
            self.assertNotIn('project_memory', next(d for d in r_other['edit_decisions'] if d['intent'] == 'pixel_title_converge'))
            self.assertEqual(list(proj_b.iterdir()), [])

            # 7) Same condition BOTH rejected and accepted -> marks conflict=True
            edit_review.record_edit_feedback(audit_p, {
                'item_id': item_id, 'source': 'user_review', 'outcome': 'accepted',
                'evidence_basis': ['human_watch_listen'],
                'condition': '背景纹理较杂但加了压暗层',
                'observation': '压暗后在杂乱底上又成立了',
                'next_action_code': 'keep_current',
            }, export_path=export_mp4)
            r_conf = knowledge_router.route_knowledge(
                style_profile='commercial', brief='背景纹理较杂，片名像散落的碎方块从两边聚成清楚的字', stage='edit', project_dir=proj_a,
            )
            d_conf = next(d for d in r_conf['edit_decisions'] if d['intent'] == 'pixel_title_converge')
            self.assertTrue(d_conf['project_memory']['user_feedback_summary']['conflict'])
            self.assertEqual(d_conf['recipe'], 'pixel_type_converge')

            # 8) Corrupted edit-feedback.json refuses silent overwrite on write, degrades cleanly on read
            (audit_p.parent / 'edit-feedback.json').write_text('{corrupt', encoding='utf-8')
            with self.assertRaises(ValueError):
                edit_review.record_edit_feedback(audit_p, obs, export_path=export_mp4)
            mem_after = edit_review.load_project_memory(proj_a)
            self.assertEqual(mem_after['feedback_entries'], [])

    def test_real_audit_project_emits_neutral_edit_review(self):
        with tempfile.TemporaryDirectory(prefix='oe-audit-live-') as tmp:
            proj = Path(tmp)
            vid = _make_video(proj / 'bg.mp4', 2.0)
            plan = {
                'schema_version': 2, 'name': 'live_audit_demo', 'canvas': {'width': 320, 'height': 180, 'fps': 30},
                'clips': [{'path': str(vid), 'start': 0.0, 'duration': 2.0, 'track': 'video', 'reason': '医生访谈朴实保留原声不做特效'}],
            }
            plan_path = proj / 'edit-plan.json'
            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
            out_dir = proj / 'audit-live'
            rc = audit_project.main(['--plan', str(plan_path), '--export', str(vid), '--out', str(out_dir)])
            self.assertEqual(rc, 0)
            rep = json.loads((out_dir / 'audit-report.json').read_text(encoding='utf-8'))
            self.assertEqual(rep['edit_review']['schema'], 'openedit.edit_review.v1')
            self.assertEqual(rep['continuous_audiovisual_review'], 'unverified')
            doc_item = next(it for it in rep['edit_review']['items'] if it['intent'] == 'clean_dialogue_trim')
            self.assertEqual(doc_item['implementation_status'], 'candidate_only')


if __name__ == '__main__':
    unittest.main()
