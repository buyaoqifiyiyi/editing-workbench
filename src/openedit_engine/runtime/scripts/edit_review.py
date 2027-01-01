#!/usr/bin/env python3
"""Project-scoped edit review generation, sanitized feedback recording, and bounded read-only memory reuse.

Strictly separates evidence levels:
- candidate_only / in_plan / built / export_verified (technical only; requires matched plan + build + export SHA-256)
- agent_visual_check (frame/proxy inspection; never upgrades to user_accepted)
- user_review (explicit user acceptance/rejection under verified export & stated conditions)

Never writes outside the active audit output directory, never modifies original
audit-report.json, refuses to silently overwrite corrupted feedback files, and
safely degrades on read.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
from typing import Any

import runtime_common

EDIT_REVIEW_SCHEMA = 'openedit.edit_review.v1'
EDIT_FEEDBACK_SCHEMA = 'openedit.edit_feedback.v1'

VALID_FEEDBACK_SOURCES = frozenset({'agent_visual_check', 'user_review'})
VALID_FEEDBACK_OUTCOMES = frozenset({'accepted', 'rejected', 'needs_revision', 'observed'})
VALID_EVIDENCE_BASES = frozenset({
    'rendered_frames',
    'contact_sheet',
    'practice_compare',
    'human_watch_listen',
    'audio_waveform',
    'technical_qc',
})
VALID_NEXT_ACTION_CODES = frozenset({
    'keep_current',
    'prefer_baseline',
    'avoid_recipe_in_similar_context',
    'adjust_timing_window',
    'adjust_audio_offset',
    'check_readability',
    'check_edge_matting',
    'shorten_effect',
    'inspect_contrast',
})
VALID_CONDITION_TAGS = frozenset({
    'busy_background', 'clean_background', 'dialogue_scene',
    'action_scene', 'quiet_scene', 'showcase_scene', 'general',
})

_NEXT_ACTION_HINTS: dict[str, str] = {
    'keep_current': '保持当前做法并在新镜头上再次核对素材与节奏条件',
    'prefer_baseline': '同类镜头优先采用朴素基线剪法，不默认叠加该特效',
    'avoid_recipe_in_similar_context': '在相容风格与条件下避免再次尝试该配方，直接用朴素替代方案',
    'adjust_timing_window': '先调整起止时间窗与停留时长，再复查画面衔接',
    'adjust_audio_offset': '重新调整独立音轨的提前/延留秒数并核对淡入淡出与对白清晰度',
    'check_readability': '重点抽帧核对片名/字幕最终字形清晰度与背景反差，确保不盖主体',
    'check_edge_matting': '重点抽帧核对透明前景边缘与前后遮挡关系，边缘不净时先重抠或退回留白',
    'shorten_effect': '缩短效果作用窗口，确保闪帧/强动效后立刻交还清晰主体表情',
    'inspect_contrast': '核对高光峰值与暗部层次，避免效果压脏主体或引发刺眼跳变',
}

_LOCALIZED_QC_HINTS: dict[str, str] = {
    'highlight_blowout_in_window': '复核该时段高光峰值是否盖住主体表情或标题可读性，确认下一秒立刻恢复清晰',
    'near_black_in_window': '复核该时段暗帧是否为有意黑场或叠层吞掉画面细节',
    'luma_shock_in_window': '该时段存在相邻亮度跳变，抽帧确认是有意冲击/转场还是反差突兀',
    'interleave_qc_status': 'subject_interleave_stage 须通过实渲染静帧核验前景与笔画遮挡边缘',
    'frozen_segment_in_window': '该时段检出静止段，核对是刻意停留读字/定格还是动画未正常推进',
}

_AUDIT_DIR_RE = re.compile(r'^audit(?:[-_].+)?$', re.IGNORECASE)
_TRY_META_RE = re.compile(r'^\s*try_edit_meta\s*=\s*(.+)$', re.IGNORECASE)
_MAX_AUDIT_JSON_BYTES = 8 * 1024 * 1024
_MAX_FCPROJ_JSON_BYTES = 16 * 1024 * 1024
_MAX_FEEDBACK_JSON_BYTES = 2 * 1024 * 1024
_MAX_SCAN_DIRS = 12
_TICKS_PER_SEC = 254_016_000_000


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def project_key_for_dir(project_dir: str | Path) -> str:
    norm = str(Path(project_dir).expanduser().resolve()).casefold()
    return hashlib.sha256(norm.encode('utf-8')).hexdigest()[:16]


def plan_content_sha256(plan: dict[str, Any]) -> str:
    raw = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _sanitize_text(text: Any, max_len: int = 160) -> str:
    try:
        import prompt_feedback
        return prompt_feedback._sanitize_case_text(str(text or ''), max_len=max_len)
    except Exception:
        s = re.sub(r'https?://\S+|[A-Za-z]:[\\/][^\s"\'<>|]+|/(?:Users|home|var|opt|tmp)/\S+', '[redacted]', str(text or ''))
        s = re.sub(r'\s+', ' ', s).strip()
        return s[:max_len]


def _safe_is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def _read_bounded_json(path: Path, max_bytes: int, root_dir: Path | None = None) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if root_dir is not None and not _safe_is_within(path, root_dir):
            return None
        if path.stat().st_size > max_bytes:
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _pos_overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    return (min(a_end, b_end) - max(a_start, b_start)) > 1e-3


def _time_in_window(t: float, w_start: float, w_end: float, pad: float = 0.15) -> bool:
    return (w_start - pad) <= t <= (w_end + pad)


def _condition_tag_from_text(text: str | None) -> str:
    try:
        import edit_decisions
        c = edit_decisions.infer_context_condition(text)
        return c if c in VALID_CONDITION_TAGS else 'general'
    except Exception:
        return 'general'


def _canonical_media_path(base_dir: Path | None, raw_path: Any) -> str:
    """Resolve media path canonically for structural comparison without opening or reading the media file."""
    s = str(raw_path or '').strip()
    if not s:
        return ''
    try:
        p = Path(s)
        if not p.is_absolute() and base_dir is not None:
            p = base_dir / p
        return os.path.normcase(os.path.realpath(str(p)))
    except Exception:
        return s.casefold()


def _us_int(val: Any) -> int:
    try:
        return round(float(val) * 1_000_000)
    except (TypeError, ValueError):
        return 0


def _norm_transition(tr: Any) -> Any:
    if isinstance(tr, str):
        return {'name': tr}
    if isinstance(tr, dict):
        return {k: tr[k] for k in sorted(tr)}
    return None


def plan_structure_digest(plan: dict[str, Any], *, plan_dir: Path | None = None) -> dict[str, Any]:
    """Build deterministic structural summary & SHA-256 of effective timeline edits (excludes notes/labels/reasons).

    Produces identical digests for a raw on-disk baseline JSON and its core.validate_plan-normalized counterpart
    without opening external media files.
    """
    canvas = plan.get('canvas') if isinstance(plan.get('canvas'), dict) else {}
    main_track = str(plan.get('main_track') or 'video')

    main_rows: list[dict[str, Any]] = []
    non_main_rows: list[dict[str, Any]] = []
    for c in (plan.get('clips') or []):
        if not isinstance(c, dict):
            continue
        trk = str(c.get('track') or 'video')
        st_u = _us_int(c.get('start', 0.0))
        du_u = _us_int(c.get('duration', 0.0))
        si_u = _us_int(c.get('source_in', 0.0))
        row: dict[str, Any] = {
            'track': trk,
            'path': _canonical_media_path(plan_dir, c.get('path')),
            'start_us': st_u,
            'dur_us': du_u,
            'source_in_us': si_u,
            'speed': round(float(c.get('speed', 1.0)), 6),
            'reverse': bool(c.get('reverse', False)),
            'fit': str(c.get('fit') or 'contain'),
            'transition': _norm_transition(c.get('transition')),
        }
        if c.get('keyframes'):
            row['keyframes'] = [
                {
                    't': _us_int(k.get('time', 0.0)),
                    'p': str(k.get('property') or ''),
                    'v': round(float(k.get('value', 0.0)), 6),
                }
                for k in c['keyframes'] if isinstance(k, dict)
            ]
        if trk == main_track:
            main_rows.append(row)
        else:
            vol = c.get('volume')
            row['muted'] = (vol is not None and float(vol) == 0.0)
            non_main_rows.append(row)

    main_rows.sort(key=lambda r: (r['start_us'], r['path'], r['source_in_us'], r['dur_us']))
    non_main_rows.sort(key=lambda r: (r['track'], r['start_us'], r['path'], r['source_in_us'], r['dur_us']))

    audio_rows: list[dict[str, Any]] = []
    for a in (plan.get('audio') or []):
        if not isinstance(a, dict):
            continue
        kfs = [
            {'t': _us_int(k.get('time', 0.0)), 'v': round(float(k.get('value', 1.0)), 6)}
            for k in (a.get('keyframes') or []) if isinstance(k, dict)
        ]
        audio_rows.append({
            'track': str(a.get('track') or 'voice'),
            'path': _canonical_media_path(plan_dir, a.get('path')),
            'start_us': _us_int(a.get('start', 0.0)),
            'dur_us': _us_int(a.get('duration', 0.0)),
            'source_in_us': _us_int(a.get('source_in', 0.0)),
            'speed': round(float(a.get('speed', 1.0)), 6),
            'volume': round(float(a.get('volume', 1.0)), 6),
            'fade_in_us': _us_int(a.get('fade_in', 0.0)),
            'fade_out_us': _us_int(a.get('fade_out', 0.0)),
            'keyframes': kfs,
        })
    audio_rows.sort(key=lambda r: (r['track'], r['start_us'], r['path'], r['source_in_us'], r['dur_us']))

    cap_rows = sorted(
        (
            {
                'track': str(cp.get('track') or ('C1' if cp.get('kind') == 'subtitle' else 'captions')),
                'start_us': _us_int(cp.get('start', 0.0)),
                'dur_us': _us_int(cp.get('duration', 0.0)),
                'text': str(cp.get('text') or ''),
            }
            for cp in (plan.get('captions') or []) if isinstance(cp, dict)
        ),
        key=lambda r: (r['track'], r['start_us'], r['dur_us'], r['text']),
    )
    ov_rows = sorted(
        (
            {
                'track': str(ov.get('track') or 'overlay'),
                'name': str(ov.get('name') or ''),
                'recipe': str(ov.get('recipe') or ''),
                'start_us': _us_int(ov.get('start', 0.0)),
                'dur_us': _us_int(ov.get('duration', 0.0)),
            }
            for ov in (plan.get('overlays') or []) if isinstance(ov, dict)
        ),
        key=lambda r: (r['track'], r['start_us'], r['dur_us'], r['recipe'], r['name']),
    )
    struct = {
        'canvas': {'w': int(canvas.get('width') or 0), 'h': int(canvas.get('height') or 0), 'fps': round(float(canvas.get('fps') or 30.0), 4)},
        'main_track': main_track,
        'layer_order': list(plan.get('layer_order') or []) if isinstance(plan.get('layer_order'), list) else None,
        'main': main_rows,
        'non_main': non_main_rows,
        'audio': audio_rows,
        'captions': cap_rows,
        'overlays': ov_rows,
    }
    raw = json.dumps(struct, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return {'sha256': hashlib.sha256(raw).hexdigest(), **struct}


def _linear_to_db(vol: float) -> float:
    if vol <= 0.0:
        return -96.0
    return round(20.0 * math.log10(float(vol)), 2)


def _verify_fcproj_in_build_dir(
    bdir: Path,
    brep: dict[str, Any],
    plan: dict[str, Any],
    *,
    plan_dir: Path | None = None,
) -> dict[str, Any]:
    """Read-only verification of build_dir/<plan.name>.fcproj against plan tracks, ticks, full media paths & keyframes."""
    import file_hash
    res: dict[str, Any] = {'fcproj_match': 'unverified', 'audio_keyframed_indices': []}
    try:
        plan_name = str(plan.get('name') or '').strip()
        if not plan_name or '/' in plan_name or '\\' in plan_name or '..' in plan_name:
            return res
        fcproj_path = bdir / f'{plan_name}.fcproj'
        if fcproj_path.is_symlink() or not fcproj_path.is_file() or not _safe_is_within(fcproj_path, bdir):
            return res
        exp_proj_sha = brep.get('project_sha256')
        if not isinstance(exp_proj_sha, str) or len(exp_proj_sha) != 64:
            return res
        if file_hash.sha256(fcproj_path) != exp_proj_sha:
            return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}

        doc = _read_bounded_json(fcproj_path, _MAX_FCPROJ_JSON_BYTES, root_dir=bdir)
        if not isinstance(doc, dict) or doc.get('format') != 'filmcraft.project':
            return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
        proj = doc.get('project') if isinstance(doc.get('project'), dict) else {}
        items_map = proj.get('items') if isinstance(proj.get('items'), dict) else {}
        view = doc.get('view') if isinstance(doc.get('view'), dict) else {}
        act_id = str(view.get('active_sequence') or '')
        seq_node = items_map.get(act_id) if act_id else None
        if not isinstance(seq_node, dict):
            return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
        seq = (seq_node.get('kind') or {}).get('Sequence')
        if not isinstance(seq, dict):
            return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}

        media_paths: dict[int, str] = {}
        for k, node in items_map.items():
            if not isinstance(node, dict):
                continue
            med = ((node.get('kind') or {}).get('Media') or {}).get('media') or {}
            fpath = (med.get('File') or {}).get('path') if isinstance(med.get('File'), dict) else None
            try:
                ki = int(k)
            except (TypeError, ValueError):
                continue
            if fpath:
                media_paths[ki] = _canonical_media_path(bdir, fpath)

        fps = float((plan.get('canvas') or {}).get('fps') or 30.0)
        # Strictly reject a full 1-frame error (<= 0.45 frame, capped at 15ms)
        tol_s = min(0.015, 0.45 / max(1.0, fps))

        import filmcraft_backend
        v_map, a_map = filmcraft_backend._plan_track_mapping(plan, plan.get('overlays') or [])

        v_tracks = seq.get('video_tracks') or []
        a_tracks = seq.get('audio_tracks') or []

        def _path_matches(act_item: dict[str, Any], exp_item: dict[str, Any]) -> bool:
            exp_full = _canonical_media_path(plan_dir, exp_item.get('path'))
            mid = int(act_item.get('item', -1))
            act_full = media_paths.get(mid)
            return bool(act_full and exp_full and act_full == exp_full)

        clips_by_trk: dict[str, list[dict[str, Any]]] = {}
        for c in (plan.get('clips') or []):
            if isinstance(c, dict):
                clips_by_trk.setdefault(str(c.get('track') or 'video'), []).append(c)

        for trk_name, expected_clips in clips_by_trk.items():
            v_code = v_map.get(trk_name)
            if not v_code or not v_code.startswith('V'):
                return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
            ti = int(v_code[1:]) - 1
            if ti < 0 or ti >= len(v_tracks):
                return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
            actual_items = sorted(v_tracks[ti].get('items') or [], key=lambda x: int(x.get('start', 0)))
            exp_sorted = sorted(expected_clips, key=lambda x: float(x.get('start', 0.0)))
            if len(actual_items) != len(exp_sorted):
                return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
            for act, exp in zip(actual_items, exp_sorted):
                a_st = int(act.get('start', 0)) / _TICKS_PER_SEC
                a_dur = int(act.get('duration', 0)) / _TICKS_PER_SEC
                a_sin = int(act.get('source_in', 0)) / _TICKS_PER_SEC
                e_st = float(exp.get('start', 0.0))
                e_dur = float(exp.get('duration', 0.0))
                e_sin = float(exp.get('source_in', 0.0))
                if abs(a_st - e_st) > tol_s or abs(a_dur - e_dur) > tol_s:
                    return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
                if not exp.get('speed_curve') and not exp.get('shader_fx') and not exp.get('sticker'):
                    if abs(a_sin - e_sin) > tol_s:
                        return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
                    if not _path_matches(act, exp):
                        return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}

        aud_by_trk: dict[str, list[tuple[int, dict[str, Any]]]] = {}
        for ai, a in enumerate(plan.get('audio') or []):
            if isinstance(a, dict):
                aud_by_trk.setdefault(str(a.get('track') or 'voice'), []).append((ai, a))

        kf_verified: list[int] = []
        for trk_name, indexed_auds in aud_by_trk.items():
            a_code = a_map.get(trk_name)
            if not a_code or not a_code.startswith('A'):
                return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
            ti = int(a_code[1:]) - 1
            if ti < 0 or ti >= len(a_tracks):
                return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
            actual_items = sorted(a_tracks[ti].get('items') or [], key=lambda x: int(x.get('start', 0)))
            exp_sorted = sorted(indexed_auds, key=lambda p: float(p[1].get('start', 0.0)))
            if len(actual_items) != len(exp_sorted):
                return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
            for act, (plan_ai, exp) in zip(actual_items, exp_sorted):
                a_st = int(act.get('start', 0)) / _TICKS_PER_SEC
                a_dur = int(act.get('duration', 0)) / _TICKS_PER_SEC
                a_sin = int(act.get('source_in', 0)) / _TICKS_PER_SEC
                if abs(a_st - float(exp['start'])) > tol_s or abs(a_dur - float(exp['duration'])) > tol_s or abs(a_sin - float(exp.get('source_in', 0.0))) > tol_s:
                    return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
                if not _path_matches(act, exp):
                    return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}
                if exp.get('keyframes'):
                    vol_eff = next((ef for ef in (act.get('effects') or []) if isinstance(ef, dict) and ef.get('effect') == 'volume'), None)
                    lvl = ((vol_eff or {}).get('params') or {}).get('level') if isinstance(vol_eff, dict) else None
                    raw_kfs = lvl.get('keyframes') if isinstance(lvl, dict) else None
                    if isinstance(raw_kfs, list) and len(raw_kfs) >= 3:
                        parsed_kfs: list[tuple[float, float]] = []
                        for rk in raw_kfs:
                            if not isinstance(rk, dict):
                                continue
                            val_obj = rk.get('value')
                            db_v = val_obj.get('Float') if isinstance(val_obj, dict) else (val_obj if isinstance(val_obj, (int, float)) else None)
                            if db_v is not None and isinstance(rk.get('time'), (int, float)):
                                parsed_kfs.append((int(rk['time']) / _TICKS_PER_SEC, float(db_v)))
                        exp_kfs = [k for k in exp['keyframes'] if isinstance(k, dict)]
                        spd = float(exp.get('speed', 1.0))
                        e_sin = float(exp.get('source_in', 0.0))
                        all_pts_match = bool(parsed_kfs) and all(
                            any(
                                (abs(pt - float(ek['time'])) <= max(tol_s, 0.02) or abs(pt - (e_sin + float(ek['time']) * spd)) <= max(tol_s, 0.02))
                                and abs(pdb - _linear_to_db(float(ek['value']))) <= 1.2
                                for pt, pdb in parsed_kfs
                            )
                            for ek in exp_kfs
                        )
                        dbs = [pdb for _, pdb in parsed_kfs]
                        if all_pts_match and dbs and (max(dbs) - min(dbs) >= 3.0):
                            kf_verified.append(plan_ai)

        return {'fcproj_match': 'matched', 'audio_keyframed_indices': kf_verified}
    except Exception:
        return {'fcproj_match': 'mismatch', 'audio_keyframed_indices': []}


def _verify_fc_timeline_meta(
    meta: dict[str, str],
    intent: str,
    plan: dict[str, Any],
    main_clips: list[dict[str, Any]],
    p_sha: str,
    plan_dir: Path,
    fcproj_info: dict[str, Any],
) -> tuple[bool, tuple[float, float] | None]:
    """Verify try_edit_meta=fc_timeline proves a real structural delta against the on-disk baseline plan."""
    del p_sha
    if meta.get('kind') != 'fc_timeline' or meta.get('intent') != intent:
        return False, None

    b_name = str(meta.get('base_name') or '').strip()
    b_file_sha = str(meta.get('base_file_sha') or '').strip()
    b_struct_meta = str(meta.get('base_struct') or '').strip()
    a_struct_meta = str(meta.get('after_struct') or '').strip()
    if (
        not b_name or '/' in b_name or '\\' in b_name or '..' in b_name
        or len(b_file_sha) != 64 or len(b_struct_meta) != 64 or len(a_struct_meta) != 64
        or b_struct_meta == a_struct_meta
    ):
        return False, None

    cand_base = plan_dir / b_name
    if cand_base.is_symlink() or not cand_base.is_file() or not _safe_is_within(cand_base, plan_dir):
        return False, None
    try:
        if cand_base.stat().st_size > _MAX_AUDIT_JSON_BYTES:
            return False, None
        raw_base_bytes = cand_base.read_bytes()
        if hashlib.sha256(raw_base_bytes).hexdigest() != b_file_sha:
            return False, None
        base_doc = json.loads(raw_base_bytes.decode('utf-8'))
    except Exception:
        return False, None
    if not isinstance(base_doc, dict):
        return False, None

    base_s = plan_structure_digest(base_doc, plan_dir=plan_dir)
    cand_s = plan_structure_digest(plan, plan_dir=plan_dir)
    if base_s['sha256'] != b_struct_meta or cand_s['sha256'] != a_struct_meta or base_s['sha256'] == cand_s['sha256']:
        return False, None

    try:
        proof = json.loads(str(meta.get('proof') or ''))
    except Exception:
        return False, None
    if not isinstance(proof, dict) or not proof or proof.get('op') != intent:
        return False, None
    if meta.get('fc_recipe') and meta.get('fc_recipe') != intent:
        return False, None
    try:
        meta_clip_i = int(meta.get('clip', '-1'))
    except ValueError:
        return False, None
    if meta_clip_i < 0 or meta_clip_i >= len(main_clips):
        return False, None

    win_pair: tuple[float, float] | None = None
    raw_win = str(meta.get('win') or '')
    if '-' in raw_win:
        try:
            a_s, b_s = raw_win.split('-', 1)
            wa, wb = float(a_s), float(b_s)
            if math.isfinite(wa) and math.isfinite(wb) and wa >= 0.0 and wb > wa:
                win_pair = (wa, wb)
        except ValueError:
            pass
    if win_pair is None:
        return False, None

    def _changed_main_spans() -> list[tuple[float, float]]:
        spans: list[tuple[float, float]] = []
        b_m, c_m = base_s['main'], cand_s['main']
        max_len = max(len(b_m), len(c_m))
        for idx_r in range(max_len):
            br = b_m[idx_r] if idx_r < len(b_m) else None
            cr = c_m[idx_r] if idx_r < len(c_m) else None
            if br != cr:
                for row in (br, cr):
                    if row is not None:
                        rs = row['start_us'] / 1_000_000.0
                        spans.append((rs, rs + row['dur_us'] / 1_000_000.0))
        return spans

    audios = [a for a in (plan.get('audio') or []) if isinstance(a, dict)]
    if intent in ('broll_evidence', 'multicam_cut'):
        if base_s['non_main'] == cand_s['non_main']:
            return False, None
        trk = str(proof.get('track') or proof.get('broll_track') or '')
        if not trk or not any(
            str(c.get('track') or '') == trk
            and float(c.get('volume', 1.0)) == 0.0
            and _pos_overlap(float(c['start']), float(c['start']) + float(c['duration']), win_pair[0], win_pair[1])
            for c in (plan.get('clips') or []) if isinstance(c, dict)
        ):
            return False, None
    elif intent in ('pre_climax_pause', 'sound_drop'):
        if base_s['audio'] == cand_s['audio']:
            return False, None
        try:
            ai = int(proof.get('audio', -1))
        except (TypeError, ValueError):
            return False, None
        if ai < 0 or ai >= len(audios):
            return False, None
        kfs = audios[ai].get('keyframes') or []
        vals = [float(k.get('value', 1.0)) for k in kfs if isinstance(k, dict)]
        if len(vals) < 3 or min(vals) >= max(vals) * 0.7:
            return False, None
        if fcproj_info.get('fcproj_match') == 'matched' and ai not in (fcproj_info.get('audio_keyframed_indices') or []):
            return False, None
    elif intent in ('sound_bridge', 'sound_counterpoint', 'roomtone_fill'):
        if base_s['audio'] == cand_s['audio']:
            return False, None
        try:
            ai = int(proof.get('audio', -1))
        except (TypeError, ValueError):
            return False, None
        if ai < 0 or ai >= len(audios):
            return False, None
        from openedit_engine import fc_editorial as _fce_chk
        if str(audios[ai].get('track') or 'voice').lower() not in _fce_chk.INDEPENDENT_AUDIO_TRACKS:
            return False, None
        a_s = float(audios[ai].get('start', 0.0))
        a_e = a_s + float(audios[ai].get('duration', 0.0))
        if not _pos_overlap(a_s, a_e, win_pair[0], win_pair[1]):
            return False, None
    else:
        if base_s['main'] == cand_s['main']:
            return False, None
        changed_spans = _changed_main_spans()
        if not any(_pos_overlap(cs, ce, win_pair[0], win_pair[1]) for cs, ce in changed_spans):
            return False, None

        if intent in ('jump_compress', 'clean_dialogue_trim'):
            if len(cand_s['main']) <= len(base_s['main']) or sum(r['dur_us'] for r in cand_s['main']) >= sum(r['dur_us'] for r in base_s['main']):
                return False, None
            has_split = False
            for ca, cb in zip(main_clips, main_clips[1:]):
                if _canonical_media_path(plan_dir, ca.get('path')) == _canonical_media_path(plan_dir, cb.get('path')):
                    a_out = float(ca.get('source_in', 0.0)) + float(ca.get('duration', 0.0)) * float(ca.get('speed', 1.0))
                    if float(cb.get('source_in', 0.0)) > a_out + 0.05:
                        has_split = True
                        break
            if not has_split:
                return False, None
        elif intent in ('long_take', 'prune_redundancy'):
            if len(cand_s['main']) >= len(base_s['main']):
                return False, None
        elif intent == 'linger_ending':
            if not base_s['main'] or not cand_s['main'] or cand_s['main'][-1]['dur_us'] <= base_s['main'][-1]['dur_us'] + 10_000:
                return False, None
        elif isinstance(proof.get('order'), str) and ',' in proof['order']:
            try:
                ord_idxs = [int(x) for x in proof['order'].split(',') if x.strip()]
            except ValueError:
                return False, None
            if len(ord_idxs) < 2 or max(ord_idxs) >= len(base_s['main']):
                return False, None
            lo_o = min(ord_idxs)
            exp_seq = [(base_s['main'][k]['path'], base_s['main'][k]['source_in_us']) for k in ord_idxs]
            act_seq = [(cand_s['main'][lo_o + j]['path'], cand_s['main'][lo_o + j]['source_in_us']) for j in range(len(ord_idxs)) if lo_o + j < len(cand_s['main'])]
            if exp_seq != act_seq:
                return False, None
        elif 'roll' in proof and intent in ('reaction_hold', 'withhold_beat', 'accent_cut'):
            if len(base_s['main']) != len(cand_s['main']):
                return False, None
            if abs(sum(r['dur_us'] for r in cand_s['main']) - sum(r['dur_us'] for r in base_s['main'])) > 20_000:
                return False, None
        elif intent == 'accelerating_cuts':
            win_durs = [r['dur_us'] for r in cand_s['main'] if _pos_overlap(r['start_us'] / 1e6, (r['start_us'] + r['dur_us']) / 1e6, win_pair[0], win_pair[1])]
            if len(win_durs) < 3 or not all(win_durs[i] > win_durs[i + 1] for i in range(len(win_durs) - 1)):
                return False, None
        elif intent == 'burst_hold':
            win_durs = [r['dur_us'] for r in cand_s['main'] if _pos_overlap(r['start_us'] / 1e6, (r['start_us'] + r['dur_us']) / 1e6, win_pair[0], win_pair[1])]
            if len(win_durs) < 3 or win_durs[-1] < max(win_durs[:-1]) * 1.8:
                return False, None

    return True, win_pair


def _parse_try_edit_meta(notes: list[Any] | None) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for n in (notes or []):
        if not isinstance(n, str):
            continue
        m = _TRY_META_RE.match(n.strip())
        if not m:
            continue
        parts = [p.strip() for p in m.group(1).split('|') if p.strip()]
        if not parts:
            continue
        rec: dict[str, str] = {'kind': parts[0]}
        for kv in parts[1:]:
            if '=' in kv:
                k, v = kv.split('=', 1)
                rec[k.strip()] = v.strip()
        out.append(rec)
    return out


def _extract_localized_qc(
    w_start: float,
    w_end: float,
    *,
    is_audio_only_item: bool,
    recipe: str | None,
    visual_qc: dict[str, Any] | None,
    editorial_qc: dict[str, Any] | None,
    motion_qc: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Collect ONLY time-localized QC matching item modality (never blame visual freezes on audio J/L-cut)."""
    if is_audio_only_item:
        return [], ['核对独立音轨波形在切点前后的实际起止时间、淡入淡出及切后零漂移']

    findings: list[dict[str, Any]] = []
    next_checks: list[str] = []

    if isinstance(visual_qc, dict):
        blow_ts = [
            round(float(fr['time']), 3)
            for fr in (visual_qc.get('blowout_frames') or [])
            if isinstance(fr, dict) and isinstance(fr.get('time'), (int, float))
            and _time_in_window(float(fr['time']), w_start, w_end)
        ]
        if blow_ts:
            findings.append({'code': 'highlight_blowout_in_window', 'times': blow_ts[:6]})
            next_checks.append(_LOCALIZED_QC_HINTS['highlight_blowout_in_window'])

        black_ts = [
            round(float(fr['time']), 3)
            for fr in (visual_qc.get('black_frames') or [])
            if isinstance(fr, dict) and isinstance(fr.get('time'), (int, float))
            and _time_in_window(float(fr['time']), w_start, w_end)
        ]
        if black_ts:
            findings.append({'code': 'near_black_in_window', 'times': black_ts[:6]})
            next_checks.append(_LOCALIZED_QC_HINTS['near_black_in_window'])

    if isinstance(editorial_qc, dict):
        shock_pairs = []
        for sh in (editorial_qc.get('luma_shocks') or []):
            if isinstance(sh, dict) and isinstance(sh.get('time_a'), (int, float)) and isinstance(sh.get('time_b'), (int, float)):
                lo, hi = min(float(sh['time_a']), float(sh['time_b'])), max(float(sh['time_a']), float(sh['time_b']))
                if _pos_overlap(lo - 0.15, hi + 0.15, w_start, w_end):
                    shock_pairs.append([round(lo, 3), round(hi, 3)])
        if shock_pairs:
            findings.append({'code': 'luma_shock_in_window', 'spans': shock_pairs[:4]})
            next_checks.append(_LOCALIZED_QC_HINTS['luma_shock_in_window'])

        if recipe == 'subject_interleave_stage':
            iqc = editorial_qc.get('interleave_qc')
            if isinstance(iqc, dict):
                findings.append({
                    'code': 'interleave_qc_status',
                    'status': str(iqc.get('status') or 'unknown'),
                    'measurement_mode': str(iqc.get('measurement_mode') or 'plan_transform_estimate'),
                })
                if iqc.get('requires_render_review') or iqc.get('status') != 'passed':
                    next_checks.append(_LOCALIZED_QC_HINTS['interleave_qc_status'])

    if isinstance(motion_qc, dict):
        for seg in (motion_qc.get('frozen_segments') or []):
            if isinstance(seg, dict) and isinstance(seg.get('start'), (int, float)) and isinstance(seg.get('end'), (int, float)):
                if _pos_overlap(float(seg['start']), float(seg['end']), w_start, w_end):
                    findings.append({
                        'code': 'frozen_segment_in_window',
                        'span': [round(float(seg['start']), 3), round(float(seg['end']), 3)],
                    })
                    next_checks.append(_LOCALIZED_QC_HINTS['frozen_segment_in_window'])
                    break

    return findings, list(dict.fromkeys(next_checks))


def build_edit_review(
    *,
    plan: dict[str, Any],
    probes: dict[str, Any] | None,
    plan_path: str | Path,
    build_dir: str | Path | None = None,
    export_probe: dict[str, Any] | None = None,
    strict_decode: dict[str, Any] | None = None,
    editorial_qc: dict[str, Any] | None = None,
    visual_qc: dict[str, Any] | None = None,
    audio_qc: dict[str, Any] | None = None,
    motion_qc: dict[str, Any] | None = None,
    review_gate: dict[str, Any] | None = None,
    profile_name: str | None = None,
    knowledge_review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble neutral, evidence-strict edit review inside audit-report.json without altering audit gates."""
    del review_gate, knowledge_review
    import edit_decisions
    import file_hash

    resolved_plan = Path(plan_path).expanduser().resolve()
    pkey = project_key_for_dir(resolved_plan.parent)
    p_sha = plan_content_sha256(plan)
    exp_sha = str((export_probe or {}).get('sha256') or '') or None
    sd_map = strict_decode if isinstance(strict_decode, dict) else {}

    build_plan_match = 'unverified'
    build_export_match = 'unverified'
    build_is_draft = False
    build_export_scale = None
    build_dir_str = None
    plan_file_sha = file_hash.sha256(resolved_plan) if (resolved_plan.is_file() and not resolved_plan.is_symlink()) else None
    build_report_sha = None
    verified_proj_sha = None
    fcproj_info: dict[str, Any] = {'fcproj_match': 'unverified', 'audio_keyframed_indices': []}
    verified_overlays_by_idx: dict[int, dict[str, Any]] = {}

    overlays = [ov for ov in (plan.get('overlays') or []) if isinstance(ov, dict)]
    audios = [a for a in (plan.get('audio') or []) if isinstance(a, dict)]

    if build_dir is not None:
        bdir = Path(build_dir).expanduser().resolve()
        build_dir_str = str(bdir)
        brep_path = bdir / 'build-report.json'
        if brep_path.is_file() and not brep_path.is_symlink() and _safe_is_within(brep_path, bdir):
            try:
                build_report_sha = file_hash.sha256(brep_path)
            except OSError:
                build_report_sha = None
        brep = _read_bounded_json(brep_path, _MAX_AUDIT_JSON_BYTES, root_dir=bdir)
        if brep is not None and brep.get('status') == 'passed':
            build_is_draft = bool(brep.get('draft') or ((brep.get('export') or {}).get('draft') if isinstance(brep.get('export'), dict) else False))
            if isinstance(brep.get('export'), dict) and brep['export'].get('scale') is not None:
                build_export_scale = float(brep['export']['scale'])
            b_plan_sha = brep.get('plan_sha256')
            if isinstance(b_plan_sha, str) and len(b_plan_sha) == 64:
                build_plan_match = 'matched' if b_plan_sha == p_sha else 'mismatch'
            else:
                snap_plan = _read_bounded_json(bdir / 'edit-plan.json', _MAX_AUDIT_JSON_BYTES, root_dir=bdir)
                if snap_plan is not None:
                    build_plan_match = 'matched' if plan_content_sha256(snap_plan) == p_sha else 'mismatch'

            b_exp_sha = (brep.get('export') or {}).get('sha256') if isinstance(brep.get('export'), dict) else None
            if exp_sha and isinstance(b_exp_sha, str) and len(b_exp_sha) == 64:
                build_export_match = 'matched' if b_exp_sha == exp_sha else 'mismatch'

            if build_plan_match == 'matched':
                fcproj_info = _verify_fcproj_in_build_dir(bdir, brep, plan, plan_dir=resolved_plan.parent)
                if fcproj_info.get('fcproj_match') == 'matched':
                    verified_proj_sha = brep.get('project_sha256')
                ov_reports = brep.get('overlays') or []
                for idx, ov in enumerate(overlays):
                    if str(ov.get('backend', 'effectcraft')) != 'effectcraft':
                        continue
                    if idx >= len(ov_reports) or not isinstance(ov_reports[idx], dict):
                        continue
                    ov_rep = ov_reports[idx]
                    ov_name = str(ov.get('name') or '')
                    rname = str(ov.get('recipe') or '')
                    if not ov_name or ov_rep.get('status') != 'passed':
                        continue
                    if ov_rep.get('comp') != ov_name or ov_rep.get('recipe') != rname:
                        continue
                    ov_vid = ov_rep.get('overlay_video') if isinstance(ov_rep.get('overlay_video'), dict) else {}
                    rep_sha = str(ov_vid.get('sha256') or '')
                    if ov_vid.get('strict_decode') != 'passed' or len(rep_sha) != 64:
                        continue
                    # Derive safe path strictly from validated index & name (never follow arbitrary report paths)
                    rel_mov = f'overlays/{idx:02d}_{ov_name}/{ov_name}.mov'
                    mov_path = bdir / 'overlays' / f'{idx:02d}_{ov_name}' / f'{ov_name}.mov'
                    if mov_path.is_symlink() or not mov_path.is_file() or not _safe_is_within(mov_path, bdir):
                        continue
                    if sd_map.get(rel_mov) != 'passed':
                        continue
                    try:
                        if file_hash.sha256(mov_path) != rep_sha:
                            continue
                    except OSError:
                        continue
                    verified_overlays_by_idx[idx] = {
                        'name': ov_name,
                        'recipe': rname,
                        'sha256': rep_sha,
                    }

    # Strict technical verification gate: requires BOTH plan_match and export_match == 'matched'
    verified_export_ok = (
        build_plan_match == 'matched'
        and build_export_match == 'matched'
        and sd_map.get('export') == 'passed'
        and bool(exp_sha)
    )

    main_track = str(plan.get('main_track') or 'video')
    main_clips = sorted(
        [c for c in (plan.get('clips') or []) if isinstance(c, dict) and str(c.get('track') or 'video') == main_track],
        key=lambda c: float(c.get('start', 0.0)),
    )
    adjacent_cuts = [
        round(float(main_clips[i]['start']), 4)
        for i in range(1, len(main_clips))
        if abs((float(main_clips[i - 1]['start']) + float(main_clips[i - 1]['duration'])) - float(main_clips[i]['start'])) <= 0.05
    ]

    # Collect per-clip try_edit_meta markers & editorial structural markers
    clip_meta_map: dict[int, list[dict[str, str]]] = {}
    for c_idx, c in enumerate(main_clips):
        clip_meta_map[c_idx] = _parse_try_edit_meta(c.get('notes'))

    # Neutral decision extraction (never passes plan_path or project_dir!)
    plan_decisions = edit_decisions.for_plan(
        plan, probes, style_profile=profile_name, max_decisions=24,
    )

    items: list[dict[str, Any]] = []
    used_overlay_indices: set[int] = set()

    def _claim_matching_overlay(recipe_name: str, w_start: float, w_end: float, meta_name: str | None = None):
        for idx, ov in enumerate(overlays):
            if idx in used_overlay_indices:
                continue
            if str(ov.get('backend', 'effectcraft')) != 'effectcraft':
                continue
            if ov.get('recipe') != recipe_name:
                continue
            if meta_name and ov.get('name') != meta_name:
                continue
            ov_s = float(ov.get('start', 0.0))
            ov_e = round(ov_s + float(ov.get('duration', 0.0)), 4)
            if _pos_overlap(ov_s, ov_e, w_start, w_end):
                used_overlay_indices.add(idx)
                return idx, ov
        return None, None

    def _match_independent_audio_bridge(intent: str, clip_idx: int | None):
        # First verify explicit try_edit_meta audio_bridge bound to target clip (and baseline diff if present)
        if clip_idx is not None and 0 <= clip_idx < len(main_clips):
            expected_cut = (
                round(float(main_clips[clip_idx]['start']), 4)
                if intent == 'j_cut_audio_lead'
                else round(float(main_clips[clip_idx]['start']) + float(main_clips[clip_idx]['duration']), 4)
            )
            for meta in clip_meta_map.get(clip_idx, ()):
                if meta.get('kind') != 'audio_bridge':
                    continue
                if meta.get('intent') and meta.get('intent') != intent:
                    continue
                try:
                    a_idx = int(meta['audio_index'])
                    cut_t = float(meta['cut'])
                except (KeyError, ValueError):
                    continue
                if abs(cut_t - expected_cut) > 0.06:
                    continue
                if 0 <= a_idx < len(audios):
                    a = audios[a_idx]
                    trk = str(a.get('track') or 'voice').lower()
                    if trk in edit_decisions.INDEPENDENT_AUDIO_TRACKS:
                        a_s = float(a.get('start', 0.0))
                        a_e = round(a_s + float(a.get('duration', 0.0)), 4)
                        if not (a_s < cut_t - 0.04 and a_e > cut_t + 0.04):
                            continue
                        # STRICT baseline binding required for export_verified (legacy meta without binding caps at in_plan)
                        b_name = str(meta.get('base_name') or '').strip()
                        b_fsha = str(meta.get('base_file_sha') or '').strip()
                        b_st = str(meta.get('base_struct') or '').strip()
                        a_st = str(meta.get('after_struct') or '').strip()
                        if not (
                            b_name and '/' not in b_name and '\\' not in b_name and '..' not in b_name
                            and len(b_fsha) == 64 and len(b_st) == 64 and len(a_st) == 64 and b_st != a_st
                        ):
                            return a_idx, a, False
                        cand_base = resolved_plan.parent / b_name
                        if cand_base.is_symlink() or not cand_base.is_file() or not _safe_is_within(cand_base, resolved_plan.parent):
                            return a_idx, a, False
                        try:
                            if cand_base.stat().st_size > _MAX_AUDIT_JSON_BYTES:
                                return a_idx, a, False
                            raw_b = cand_base.read_bytes()
                            if hashlib.sha256(raw_b).hexdigest() != b_fsha:
                                return a_idx, a, False
                            b_doc = json.loads(raw_b.decode('utf-8'))
                            bs = plan_structure_digest(b_doc, plan_dir=resolved_plan.parent)
                            cs = plan_structure_digest(plan, plan_dir=resolved_plan.parent)
                            if bs['sha256'] != b_st or cs['sha256'] != a_st or bs['main'] != cs['main'] or bs['audio'] == cs['audio']:
                                return a_idx, a, False
                            b_auds = b_doc.get('audio') if isinstance(b_doc.get('audio'), list) else []
                            if a_idx >= len(b_auds) or not isinstance(b_auds[a_idx], dict):
                                return a_idx, a, False
                            ba = b_auds[a_idx]
                            if _canonical_media_path(resolved_plan.parent, ba.get('path')) != _canonical_media_path(resolved_plan.parent, a.get('path')):
                                return a_idx, a, False
                            if str(ba.get('track') or 'voice').lower() != trk:
                                return a_idx, a, False
                            ba_s = float(ba.get('start', 0.0))
                            ba_e = ba_s + float(ba.get('duration', 0.0))
                            ba_sin = float(ba.get('source_in', 0.0))
                            ca_sin = float(a.get('source_in', 0.0))
                            if intent == 'j_cut_audio_lead':
                                if not (a_s < ba_s - 0.04 and ca_sin < ba_sin - 0.04 and abs(a_e - ba_e) <= 0.05):
                                    return a_idx, a, False
                            else:
                                if not (a_e > ba_e + 0.04 and abs(a_s - ba_s) <= 0.05 and abs(ca_sin - ba_sin) <= 0.05):
                                    return a_idx, a, False
                        except Exception:
                            return a_idx, a, False
                        return a_idx, a, True

        # Fallback without verifiable audio_bridge meta: caps at in_plan (never export_verified!)
        total_end = round(max((float(c['start']) + float(c['duration']) for c in main_clips), default=0.0), 4)
        target_cuts = adjacent_cuts
        if clip_idx is not None and 0 <= clip_idx < len(main_clips):
            if intent == 'j_cut_audio_lead':
                c_cut = round(float(main_clips[clip_idx]['start']), 4)
                target_cuts = [cp for cp in adjacent_cuts if abs(cp - c_cut) <= 0.06]
            elif intent == 'l_cut_audio_carry':
                c_cut = round(float(main_clips[clip_idx]['start']) + float(main_clips[clip_idx]['duration']), 4)
                target_cuts = [cp for cp in adjacent_cuts if abs(cp - c_cut) <= 0.06]
        for idx, a in enumerate(audios):
            trk = str(a.get('track') or 'voice').lower()
            if trk not in edit_decisions.INDEPENDENT_AUDIO_TRACKS:
                continue
            a_s = float(a.get('start', 0.0))
            a_e = round(a_s + float(a.get('duration', 0.0)), 4)
            if a_s <= 0.05 and total_end > 0 and a_e >= total_end - 0.05:
                continue
            for cp in target_cuts:
                if a_s < cp - 0.04 and a_e > cp + 0.04:
                    if intent == 'j_cut_audio_lead' and (cp - a_s) <= 2.5:
                        return idx, a, False
                    if intent == 'l_cut_audio_carry' and (a_e - cp) <= 2.5:
                        return idx, a, False
        return None, None, False

    from openedit_engine import fc_editorial as _fce
    export_has_audio = bool((export_probe or {}).get('has_audio', False))
    fcproj_matched = (fcproj_info.get('fcproj_match') == 'matched')

    for d_idx, dec in enumerate(plan_decisions):
        intent = str(dec.get('intent') or '')
        recipe = dec.get('recipe')
        fc_recipe = dec.get('fc_recipe')
        sc = dec.get('scope') or {}
        c_idx = sc.get('clip_index') if isinstance(sc.get('clip_index'), int) else None
        w_start = float(sc['start']) if isinstance(sc.get('start'), (int, float)) else 0.0
        w_end = float(sc['end']) if isinstance(sc.get('end'), (int, float)) else (
            round(float(main_clips[-1]['start']) + float(main_clips[-1]['duration']), 4) if main_clips else 0.0
        )

        impl_status = 'candidate_only'
        evidence_level = 'observed_hypothesis'
        item_id = f'dec_{d_idx}:{intent}'
        used_recipe = None
        cand_recipe = recipe
        used_fc_recipe = None
        cand_fc_recipe = fc_recipe
        is_audio_only = intent in edit_decisions._AUDIO_FC_INTENTS

        if recipe:
            meta_name = None
            if c_idx is not None:
                for m in clip_meta_map.get(c_idx, ()):
                    if m.get('kind') == 'ec_overlay' and m.get('recipe') == recipe and m.get('name'):
                        meta_name = m['name']
                        break
            ov_idx, ov = _claim_matching_overlay(recipe, w_start, w_end, meta_name=meta_name)
            if ov is not None:
                ov_s = round(float(ov['start']), 4)
                ov_e = round(ov_s + float(ov['duration']), 4)
                w_start, w_end = ov_s, ov_e
                item_id = f'ov_{ov_idx}:{intent}:{recipe}'
                used_recipe = recipe
                cand_recipe = None
                impl_status = 'in_plan'
                if ov_idx in verified_overlays_by_idx:
                    impl_status = 'built'
                    if verified_export_ok:
                        impl_status = 'export_verified'
                        evidence_level = 'technical_verified'
        elif intent in ('j_cut_audio_lead', 'l_cut_audio_carry'):
            is_audio_only = True
            a_idx, a_item, meta_verified = _match_independent_audio_bridge(intent, c_idx)
            if a_item is not None:
                w_start = round(float(a_item['start']), 4)
                w_end = round(w_start + float(a_item['duration']), 4)
                item_id = f'audio_{a_idx}:{intent}'
                used_fc_recipe = intent
                cand_fc_recipe = None
                impl_status = 'in_plan'
                if meta_verified and build_plan_match == 'matched' and fcproj_matched:
                    impl_status = 'built'
                    if verified_export_ok and export_has_audio:
                        impl_status = 'export_verified'
                        evidence_level = 'technical_verified'
        elif _fce.is_fc_intent(intent):
            matched_fc_meta = None
            matched_win = None
            search_indices = [c_idx] if (c_idx is not None and 0 <= c_idx < len(main_clips)) else list(range(len(main_clips)))
            for si in search_indices:
                for m in clip_meta_map.get(si, ()):
                    ok_fc, m_win = _verify_fc_timeline_meta(m, intent, plan, main_clips, p_sha, resolved_plan.parent, fcproj_info)
                    if ok_fc:
                        matched_fc_meta = (si, m)
                        matched_win = m_win
                        break
                if matched_fc_meta is not None:
                    break

            if matched_fc_meta is not None:
                si, _m = matched_fc_meta
                if matched_win is not None:
                    w_start, w_end = matched_win
                item_id = f'fc_{si}:{intent}:{fc_recipe or intent}'
                used_fc_recipe = fc_recipe or intent
                cand_fc_recipe = None
                impl_status = 'in_plan'
                if build_plan_match == 'matched' and fcproj_matched:
                    impl_status = 'built'
                    needs_audio_stream = is_audio_only or intent == 'clean_dialogue_trim'
                    audio_ok = (not needs_audio_stream) or export_has_audio
                    if verified_export_ok and audio_ok:
                        impl_status = 'export_verified'
                        evidence_level = 'technical_verified'
            else:
                has_structural_evidence = False
                if c_idx is not None and 0 <= c_idx < len(main_clips):
                    ed = main_clips[c_idx].get('editorial')
                    if isinstance(ed, dict) and ed.get('role') in ('reaction', 'action', 'emotion'):
                        has_structural_evidence = True
                item_id = f'edit_{d_idx}:{intent}'
                impl_status = 'in_plan' if has_structural_evidence else 'candidate_only'

        loc_qc, checks = _extract_localized_qc(
            w_start, w_end,
            is_audio_only_item=is_audio_only,
            recipe=used_recipe,
            visual_qc=visual_qc, editorial_qc=editorial_qc, motion_qc=motion_qc,
        )
        if not checks:
            checks = list(dec.get('verify') or ())[:2]
        item_row: dict[str, Any] = {
            'item_id': item_id,
            'intent': intent,
            'recipe': used_recipe,
            'candidate_recipe': cand_recipe,
            'window': [round(w_start, 4), round(w_end, 4)],
            'implementation_status': impl_status,
            'evidence_level': evidence_level,
            'localized_qc': loc_qc,
            'next_checks': checks[:3],
            'keep_or_change_prompt': '保留已成立部分；若下版调整，请只改单一变量并用 practice-compare 或抽帧证伪。',
        }
        if used_fc_recipe or cand_fc_recipe:
            item_row['fc_recipe'] = used_fc_recipe
            item_row['candidate_fc_recipe'] = cand_fc_recipe
        items.append(item_row)

    # Reverse-map any remaining registered EC overlays in legacy plans without edit_intent notes
    for idx, ov in enumerate(overlays):
        if idx in used_overlay_indices or str(ov.get('backend', 'effectcraft')) != 'effectcraft':
            continue
        rname = str(ov.get('recipe') or '')
        if rname not in edit_decisions.RECIPE_NAME_TO_INTENT:
            continue
        intent = edit_decisions.RECIPE_NAME_TO_INTENT[rname]
        ov_s = round(float(ov.get('start', 0.0)), 4)
        ov_e = round(ov_s + float(ov.get('duration', 0.0)), 4)
        impl_status = 'in_plan'
        evidence_level = 'observed_hypothesis'
        if idx in verified_overlays_by_idx:
            impl_status = 'built'
            if verified_export_ok:
                impl_status = 'export_verified'
                evidence_level = 'technical_verified'
        loc_qc, checks = _extract_localized_qc(
            ov_s, ov_e,
            is_audio_only_item=False,
            recipe=rname,
            visual_qc=visual_qc, editorial_qc=editorial_qc, motion_qc=motion_qc,
        )
        if not checks:
            checks = ['抽帧复核该透明叠层起止状态、边缘干净度与最终文字/主体可读性']
        items.append({
            'item_id': f'ov_{idx}:{intent}:{rname}',
            'intent': intent,
            'recipe': rname,
            'candidate_recipe': None,
            'window': [ov_s, ov_e],
            'implementation_status': impl_status,
            'evidence_level': evidence_level,
            'localized_qc': loc_qc,
            'next_checks': checks[:3],
            'keep_or_change_prompt': '该叠层来自旧工程或显式配方；技术解码通过不等同审美认可，需结合静帧/观片再决定保留或撤回。',
        })

    global_qc_notes: list[str] = []
    if isinstance(audio_qc, dict) and audio_qc.get('pass_qc') is False:
        global_qc_notes.append('全局音频响度或真峰值触发提醒（不单独归因于局部视觉配方）')
    if build_plan_match != 'matched' and build_dir is not None:
        global_qc_notes.append(f'build_dir 计划哈希状态为 {build_plan_match}，相关条目保持未核实')
    if build_export_match != 'matched' and build_dir is not None and exp_sha:
        global_qc_notes.append(f'build_dir 导出哈希状态为 {build_export_match}，相关条目保持未核实')

    return {
        'schema': EDIT_REVIEW_SCHEMA,
        'created_at': _utc_now_iso(),
        'project_key': pkey,
        'style_profile': profile_name or plan.get('style_profile') or None,
        'plan_sha256': p_sha,
        'export_sha256': exp_sha,
        'build_verification': {
            'plan_match': build_plan_match,
            'export_match': build_export_match,
            'fcproj_match': fcproj_info.get('fcproj_match', 'unverified'),
            'export_strict_decode': sd_map.get('export') or 'not_run',
            'is_draft': build_is_draft,
            'export_scale': build_export_scale,
            'plan_file_sha256': plan_file_sha,
            'build_dir': build_dir_str,
            'build_report_sha256': build_report_sha,
            'project_sha256': verified_proj_sha,
        },
        'evidence_boundaries': {
            'technical_verified_only': True,
            'agent_reviewed': False,
            'user_feedback': 'none',
            'continuous_audiovisual_review': 'unverified',
            'note': '自动审片只核实计划/构建/导出哈希与时段级指标，绝不代替真实连续播片与人工审美判定。',
        },
        'items': items,
        'global_qc_notes': global_qc_notes,
        'how_to_record_feedback': (
            '实际看图/试听或收到用户反馈后，可用 openedit editorial-ops review-edit '
            '--audit <audit-report.json> --export <导出.mp4> --feedback <feedback.json> 记入 edit-feedback.json（原报告不修改）。'
        ),
    }


# ---------------------------------------------------------------------------
# Sanitized feedback recording (editorial-ops review-edit)
# ---------------------------------------------------------------------------
def _evidence_basis_rejection_reason(
    source: str,
    outcome: str,
    basis_list: list[str],
    observation: str | None = None,
) -> str | None:
    """Shared anti-fake-evidence guard used on both feedback write and project memory reload."""
    if source == 'agent_visual_check' and outcome == 'accepted':
        return 'agent_visual_check cannot record outcome="accepted"; only explicit user_review may mark accepted'
    if source == 'agent_visual_check' and 'human_watch_listen' in basis_list:
        return 'agent_visual_check cannot claim evidence_basis="human_watch_listen"'
    if source == 'user_review' and outcome in ('accepted', 'rejected') and set(basis_list).issubset({'technical_qc', 'audio_waveform'}):
        return 'Cannot record user_review accepted/rejected from technical_qc/audio_waveform alone without viewing/listening evidence'
    if isinstance(observation, str) and observation.strip():
        import revision_review
        visual_bases = {'rendered_frames', 'contact_sheet', 'practice_compare'}
        if source == 'agent_visual_check' and (set(basis_list) & visual_bases):
            bin_err = revision_review.contradictory_evidence_reason(observation, binary_only_only=True)
            if bin_err:
                return bin_err
        if outcome == 'accepted' or 'human_watch_listen' in basis_list:
            contra_err = revision_review.contradictory_evidence_reason(observation, binary_only_only=False)
            if contra_err:
                return contra_err
    return None


def record_edit_feedback(
    audit_report_path: str | Path,
    feedback_input: dict[str, Any] | str | Path,
    *,
    export_path: str | Path | None = None,
) -> dict[str, Any]:
    """Validate and atomically append a deduplicated feedback entry into <audit_dir>/edit-feedback.json."""
    import file_hash

    raw_audit = Path(audit_report_path)
    if raw_audit.is_symlink() or not raw_audit.is_file():
        raise ValueError(f'Audit report file does not exist: {audit_report_path}')
    audit_p = raw_audit.expanduser().resolve()
    audit_dir = audit_p.parent
    audit_doc = _read_bounded_json(audit_p, _MAX_AUDIT_JSON_BYTES, root_dir=audit_dir)
    if audit_doc is None:
        raise ValueError(f'Invalid or unreadable audit report JSON: {audit_p}')
    er = audit_doc.get('edit_review')
    if not isinstance(er, dict) or er.get('schema') != EDIT_REVIEW_SCHEMA:
        raise ValueError('Audit report does not contain a valid openedit.edit_review.v1 section')

    audit_exp_sha = er.get('export_sha256') or ((audit_doc.get('export_probe') or {}).get('sha256'))
    bv = er.get('build_verification') if isinstance(er.get('build_verification'), dict) else {}

    if export_path is not None:
        exp_p = Path(export_path).expanduser().resolve()
        if not exp_p.is_file():
            raise ValueError(f'--export file does not exist: {exp_p}')
        real_sha = file_hash.sha256(exp_p)
        if not audit_exp_sha or real_sha != audit_exp_sha:
            raise ValueError('Provided --export SHA-256 does not match the audited export; refusing to record feedback')

    if isinstance(feedback_input, dict):
        fb = dict(feedback_input)
    else:
        raw_str = str(feedback_input or '').strip()
        if raw_str.startswith('{'):
            fb = json.loads(raw_str)
        else:
            cand = Path(raw_str)
            if cand.is_file():
                fb = json.loads(cand.read_text(encoding='utf-8'))
            else:
                fb = json.loads(raw_str)
    if not isinstance(fb, dict):
        raise ValueError('--feedback must be a JSON object or path to a JSON object file')

    source = str(fb.get('source') or '').strip()
    if source not in VALID_FEEDBACK_SOURCES:
        raise ValueError(f'feedback.source must be one of {sorted(VALID_FEEDBACK_SOURCES)}, got {source!r}')

    outcome = str(fb.get('outcome') or '').strip()
    if outcome not in VALID_FEEDBACK_OUTCOMES:
        raise ValueError(f'feedback.outcome must be one of {sorted(VALID_FEEDBACK_OUTCOMES)}, got {outcome!r}')

    raw_basis = fb.get('evidence_basis')
    if isinstance(raw_basis, str):
        basis_list = [raw_basis.strip()]
    elif isinstance(raw_basis, list):
        basis_list = [str(x).strip() for x in raw_basis if str(x).strip()]
    else:
        basis_list = []
    if not basis_list or any(b not in VALID_EVIDENCE_BASES for b in basis_list):
        raise ValueError(f'feedback.evidence_basis must be non-empty subset of {sorted(VALID_EVIDENCE_BASES)}')
    basis_list = list(dict.fromkeys(basis_list))

    basis_err = _evidence_basis_rejection_reason(source, outcome, basis_list)
    if basis_err:
        raise ValueError(basis_err)

    next_code = str(fb.get('next_action_code') or '').strip()
    if next_code not in VALID_NEXT_ACTION_CODES:
        raise ValueError(f'feedback.next_action_code must be one of {sorted(VALID_NEXT_ACTION_CODES)}, got {next_code!r}')

    condition = _sanitize_text(fb.get('condition'), max_len=140)
    observation = _sanitize_text(fb.get('observation'), max_len=180)
    if not condition or not observation:
        raise ValueError('feedback.condition and feedback.observation must be non-empty text')
    obs_err = _evidence_basis_rejection_reason(source, outcome, basis_list, observation=observation)
    if obs_err:
        raise ValueError(obs_err)
    next_note = _sanitize_text(fb.get('next_note') or '', max_len=140)

    raw_cond_tag = str(fb.get('condition_tag') or '').strip()
    if raw_cond_tag:
        if raw_cond_tag not in VALID_CONDITION_TAGS:
            raise ValueError(f'feedback.condition_tag must be one of {sorted(VALID_CONDITION_TAGS)}')
        condition_tag = raw_cond_tag
    else:
        condition_tag = _condition_tag_from_text(condition)

    review_items = [it for it in (er.get('items') or []) if isinstance(it, dict)]
    req_item_id = str(fb.get('item_id') or '').strip()
    req_intent = str(fb.get('intent') or '').strip()
    req_recipe = fb.get('recipe')
    req_window = fb.get('window')

    # Validate optional window format upfront
    parsed_win: tuple[float, float] | None = None
    if req_window is not None:
        if not isinstance(req_window, list) or len(req_window) != 2:
            raise ValueError('feedback.window must be a 2-number array [start, end]')
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in req_window):
            raise ValueError('feedback.window entries must be finite numbers')
        ws, we = float(req_window[0]), float(req_window[1])
        if we <= ws:
            raise ValueError('feedback.window must have end > start')
        parsed_win = (ws, we)

    matched_item = None
    if req_item_id:
        matched_item = next((it for it in review_items if it.get('item_id') == req_item_id), None)
    elif req_intent:
        cands = [it for it in review_items if it.get('intent') == req_intent]
        if req_recipe is not None:
            cands = [it for it in cands if (it.get('recipe') or it.get('candidate_recipe')) == req_recipe]
        if parsed_win is not None:
            cands = [
                it for it in cands
                if isinstance(it.get('window'), list) and len(it['window']) == 2
                and _pos_overlap(float(it['window'][0]), float(it['window'][1]), parsed_win[0], parsed_win[1])
            ]
        if len(cands) == 1:
            matched_item = cands[0]
        elif len(cands) > 1:
            raise ValueError('Multiple review items match feedback intent; specify exact item_id')

    if matched_item is None:
        raise ValueError('Feedback does not match any reviewed item/window in the supplied audit-report.json')

    # Cross-check ALL supplied fields even when item_id was provided
    if req_intent and matched_item.get('intent') != req_intent:
        raise ValueError(f'feedback.intent {req_intent!r} does not match audited item intent {matched_item.get("intent")!r}')
    if req_recipe is not None and matched_item.get('recipe') != req_recipe and matched_item.get('candidate_recipe') != req_recipe:
        raise ValueError(f'feedback.recipe {req_recipe!r} does not match audited item recipe {matched_item.get("recipe")!r}')
    if parsed_win is not None:
        iw = matched_item.get('window')
        if not (isinstance(iw, list) and len(iw) == 2 and parsed_win[0] >= float(iw[0]) - 0.05 and parsed_win[1] <= float(iw[1]) + 0.05):
            raise ValueError(f'feedback.window {list(parsed_win)} lies outside audited item window {iw}')

    impl_status = str(matched_item.get('implementation_status') or 'candidate_only')
    if source == 'user_review' and outcome in ('accepted', 'rejected'):
        if impl_status != 'export_verified':
            raise ValueError(
                f'user_review {outcome!r} requires implementation_status="export_verified" (got {impl_status!r})'
            )
        if bv.get('plan_match') != 'matched' or bv.get('export_match') != 'matched' or not audit_exp_sha:
            raise ValueError(
                'user_review accepted/rejected requires matched plan_sha256 and export_sha256 in audit build_verification'
            )

    item_intent = str(matched_item['intent'])
    item_recipe = matched_item.get('recipe') or matched_item.get('candidate_recipe')
    item_fc_recipe = matched_item.get('fc_recipe') or matched_item.get('candidate_fc_recipe')
    item_window = matched_item.get('window')

    req_fc_recipe = fb.get('fc_recipe')
    if req_fc_recipe is not None and item_fc_recipe != req_fc_recipe:
        raise ValueError(f'feedback.fc_recipe {req_fc_recipe!r} does not match audited item fc_recipe {item_fc_recipe!r}')

    fp_raw = '|'.join([
        str(er.get('project_key') or ''),
        str(audit_exp_sha or ''),
        str(matched_item['item_id']),
        item_intent,
        str(item_recipe or item_fc_recipe or ''),
        source,
        outcome,
        next_code,
        condition_tag,
        condition,
    ])
    fingerprint = hashlib.sha256(fp_raw.encode('utf-8')).hexdigest()[:20]

    entry = {
        'fingerprint': fingerprint,
        'recorded_at': _utc_now_iso(),
        'project_key': er.get('project_key'),
        'style_profile': er.get('style_profile'),
        'plan_sha256': er.get('plan_sha256'),
        'export_sha256': audit_exp_sha,
        'audit_file': audit_p.name,
        'item_id': matched_item['item_id'],
        'intent': item_intent,
        'recipe': item_recipe,
        **({'fc_recipe': item_fc_recipe} if item_fc_recipe else {}),
        'window': item_window,
        'implementation_status': impl_status,
        'source': source,
        'outcome': outcome,
        'evidence_basis': basis_list,
        'condition_tag': condition_tag,
        'condition': condition,
        'observation': observation,
        'next_action_code': next_code,
        'next_note': next_note,
    }

    fb_path = audit_dir / 'edit-feedback.json'
    lock_path = audit_dir / '.edit-feedback.lock'
    lock_stream = runtime_common.acquire_file_lock(lock_path, blocking=True, pad_empty=True)
    try:
        entries: list[dict[str, Any]] = []
        if fb_path.exists() or fb_path.is_symlink():
            if fb_path.is_symlink() or not fb_path.is_file() or not _safe_is_within(fb_path, audit_dir):
                raise ValueError(f'Refusing to overwrite unsafe edit-feedback.json path: {fb_path}')
            try:
                existing = json.loads(fb_path.read_text(encoding='utf-8'))
            except Exception as exc:
                raise ValueError(f'Existing edit-feedback.json is corrupted; refusing to overwrite: {exc}') from exc
            if (
                not isinstance(existing, dict)
                or existing.get('schema') != EDIT_FEEDBACK_SCHEMA
                or existing.get('project_key') != er.get('project_key')
                or not isinstance(existing.get('entries'), list)
            ):
                raise ValueError('Existing edit-feedback.json has invalid schema or mismatched project_key; refusing to overwrite')
            entries = list(existing['entries'])

        deduped = False
        for i, old in enumerate(entries):
            if isinstance(old, dict) and old.get('fingerprint') == fingerprint:
                entries[i] = entry
                deduped = True
                break
        if not deduped:
            entries.append(entry)

        payload = {
            'schema': EDIT_FEEDBACK_SCHEMA,
            'project_key': er.get('project_key'),
            'export_sha256': audit_exp_sha,
            'audit_file': audit_p.name,
            'entries': entries,
        }
        runtime_common.write_json_atomic(fb_path, payload)
    finally:
        runtime_common.release_file_lock(lock_stream)
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass

    return {
        'status': 'passed',
        'action': 'review-edit',
        'deduplicated': deduped,
        'feedback_file': str(fb_path),
        'entry': entry,
        'total_entries': len(payload['entries']),
    }


# ---------------------------------------------------------------------------
# Bounded read-only project memory discovery & conditional reuse
# ---------------------------------------------------------------------------
def _style_compatible_for_override(mem_style: str | None, cur_style: str | None) -> bool:
    """Strict style compatibility for changing default recommendations (unknown cur_style never inherits styled rejections)."""
    if not mem_style:
        return True
    if not cur_style:
        return False
    return str(mem_style).strip().lower() == str(cur_style).strip().lower()


def _style_compatible_for_hint(mem_style: str | None, cur_style: str | None) -> bool:
    if not mem_style or not cur_style:
        return True
    return str(mem_style).strip().lower() == str(cur_style).strip().lower()


def _condition_compatible_for_override(mem_tag: str, cur_cond: str) -> bool:
    if mem_tag == 'general':
        return True
    if cur_cond in VALID_CONDITION_TAGS and cur_cond != 'general':
        return mem_tag == cur_cond
    return False


def load_project_memory(project_dir: str | Path) -> dict[str, Any]:
    """Read-only bounded scan of direct <project_dir>/audit* child directories (never creates files)."""
    empty = {
        'status': 'empty',
        'project_key': None,
        'technical_items': [],
        'feedback_entries': [],
        'scanned_dirs': 0,
    }
    try:
        root = Path(project_dir).expanduser().resolve()
        if not root.is_dir():
            return empty
    except Exception:
        return empty

    expected_key = project_key_for_dir(root)
    candidates: list[tuple[float, Path]] = []
    try:
        for child in root.iterdir():
            if not _AUDIT_DIR_RE.match(child.name):
                continue
            if child.is_symlink() or not child.is_dir():
                continue
            if not _safe_is_within(child, root):
                continue
            try:
                mtime = child.stat().st_mtime
            except OSError:
                mtime = 0.0
            candidates.append((mtime, child))
    except OSError:
        return empty

    if not candidates:
        return {**empty, 'project_key': expected_key}

    candidates.sort(key=lambda item: item[0], reverse=True)
    selected = [p for _, p in candidates[:_MAX_SCAN_DIRS]]

    technical_items: list[dict[str, Any]] = []
    feedback_entries: list[dict[str, Any]] = []
    seen_tech_keys: set[tuple[Any, ...]] = set()
    seen_fb_fps: set[str] = set()

    for adir in selected:
        audit_doc = _read_bounded_json(adir / 'audit-report.json', _MAX_AUDIT_JSON_BYTES, root_dir=adir)
        if audit_doc is None:
            continue
        er = audit_doc.get('edit_review')
        if not isinstance(er, dict) or er.get('schema') != EDIT_REVIEW_SCHEMA:
            continue
        if er.get('project_key') != expected_key:
            continue
        er_style = er.get('style_profile')
        er_exp_sha = er.get('export_sha256')
        er_plan_sha = er.get('plan_sha256')
        bv = er.get('build_verification') if isinstance(er.get('build_verification'), dict) else {}
        er_items_by_id = {
            str(it.get('item_id')): it
            for it in (er.get('items') or [])
            if isinstance(it, dict) and it.get('item_id')
        }

        for it in er_items_by_id.values():
            intent = str(it.get('intent') or '')
            if not intent:
                continue
            recipe = it.get('recipe')
            win = it.get('window')
            win_key = tuple(win) if isinstance(win, list) and len(win) == 2 else ()
            tkey = (er_plan_sha, er_exp_sha, intent, recipe, win_key)
            if tkey in seen_tech_keys:
                continue
            seen_tech_keys.add(tkey)
            loc_codes = sorted({
                str(q.get('code') or '')
                for q in (it.get('localized_qc') or ())
                if isinstance(q, dict) and str(q.get('code') or '') in _LOCALIZED_QC_HINTS
            })
            technical_items.append({
                'style_profile': er_style,
                'intent': intent,
                'recipe': recipe,
                'implementation_status': str(it.get('implementation_status') or 'candidate_only'),
                'localized_qc_codes': loc_codes,
            })

        fb_doc = _read_bounded_json(adir / 'edit-feedback.json', _MAX_FEEDBACK_JSON_BYTES, root_dir=adir)
        if fb_doc is None or fb_doc.get('schema') != EDIT_FEEDBACK_SCHEMA or fb_doc.get('project_key') != expected_key:
            continue
        for ent in (fb_doc.get('entries') or []):
            if not isinstance(ent, dict):
                continue
            if ent.get('project_key') != expected_key:
                continue
            if er_plan_sha and ent.get('plan_sha256') != er_plan_sha:
                continue
            if er_exp_sha and ent.get('export_sha256') != er_exp_sha:
                continue
            iid = str(ent.get('item_id') or '')
            ref_item = er_items_by_id.get(iid)
            if ref_item is None or str(ref_item.get('intent') or '') != str(ent.get('intent') or ''):
                continue
            src = str(ent.get('source') or '')
            outc = str(ent.get('outcome') or '')
            ncode = str(ent.get('next_action_code') or '')
            ctag = str(ent.get('condition_tag') or _condition_tag_from_text(ent.get('condition')))
            basis = [b for b in (ent.get('evidence_basis') or ()) if b in VALID_EVIDENCE_BASES]
            if (
                src not in VALID_FEEDBACK_SOURCES
                or outc not in VALID_FEEDBACK_OUTCOMES
                or ncode not in VALID_NEXT_ACTION_CODES
                or ctag not in VALID_CONDITION_TAGS
                or not basis
            ):
                continue
            if _evidence_basis_rejection_reason(src, outc, basis, observation=str(ent.get('observation') or '')) is not None:
                continue
            if src == 'user_review' and outc in ('accepted', 'rejected'):
                if ref_item.get('implementation_status') != 'export_verified' or bv.get('plan_match') != 'matched' or bv.get('export_match') != 'matched':
                    continue
            fp = str(ent.get('fingerprint') or '')
            if not fp or fp in seen_fb_fps:
                continue
            seen_fb_fps.add(fp)
            feedback_entries.append({
                'recorded_at': str(ent.get('recorded_at') or ''),
                'style_profile': ent.get('style_profile') or er_style,
                'intent': str(ent.get('intent') or ''),
                'recipe': ent.get('recipe'),
                'fc_recipe': ent.get('fc_recipe') or ref_item.get('fc_recipe') or ref_item.get('candidate_fc_recipe'),
                'source': src,
                'outcome': outc,
                'evidence_basis': basis,
                'condition_tag': ctag,
                'condition': _sanitize_text(ent.get('condition'), 120),
                'observation': _sanitize_text(ent.get('observation'), 140),
                'next_action_code': ncode,
                'next_hint': _NEXT_ACTION_HINTS[ncode],
            })

    status = 'ok' if (technical_items or feedback_entries) else 'empty'
    return {
        'status': status,
        'project_key': expected_key,
        'technical_items': technical_items,
        'feedback_entries': feedback_entries,
        'scanned_dirs': len(selected),
    }


def apply_memory_to_decisions(
    decisions: list[dict[str, Any]],
    *,
    project_dir: str | Path | None = None,
    memory: dict[str, Any] | None = None,
    style_profile: str | None = None,
    explicit_recipes: set[str] | None = None,
    explicit_fc_recipes: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Apply same-project technical cautions and condition-matched feedback to candidate EC and FC decisions."""
    mem = memory if memory is not None else (load_project_memory(project_dir) if project_dir else None)
    if not mem or mem.get('status') != 'ok':
        return decisions

    explicit_set = explicit_recipes or set()
    explicit_fc_set = explicit_fc_recipes or set()
    tech_items = mem['technical_items']
    fb_entries = mem['feedback_entries']
    updated: list[dict[str, Any]] = []

    for orig in decisions:
        dec = dict(orig)
        intent = str(dec.get('intent') or '')
        recipe = dec.get('recipe')
        fc_recipe = dec.get('fc_recipe')
        cur_cond = str(dec.get('context_condition') or 'unspecified')
        if not intent:
            updated.append(dec)
            continue

        rel_tech = [
            t for t in tech_items
            if t['intent'] == intent
            and (recipe is None or t['recipe'] in (None, recipe))
            and _style_compatible_for_hint(t.get('style_profile'), style_profile)
        ]
        rel_fb = [
            f for f in fb_entries
            if f['intent'] == intent
            and (recipe is None or f['recipe'] in (None, recipe))
            and (fc_recipe is None or f.get('fc_recipe') in (None, fc_recipe))
            and _style_compatible_for_hint(f.get('style_profile'), style_profile)
        ]
        if not rel_tech and not rel_fb:
            updated.append(dec)
            continue

        tech_cautions: list[str] = []
        extra_verify: list[str] = list(dec.get('verify') or ())
        for t in rel_tech[:3]:
            for code in t.get('localized_qc_codes') or ():
                hint = _LOCALIZED_QC_HINTS.get(code)
                caution = f'同项目历史技术审片曾检出 {code}（仅技术提醒，不作审美判定）'
                if caution not in tech_cautions:
                    tech_cautions.append(caution)
                if hint and hint not in extra_verify:
                    extra_verify.append(hint)

        agent_obs = [f for f in rel_fb if f['source'] == 'agent_visual_check']
        for ao in agent_obs[:2]:
            hint = f'[上次静帧观察] {ao["next_hint"]}'
            if hint not in extra_verify:
                extra_verify.append(hint)

        user_fb_all = [f for f in rel_fb if f['source'] == 'user_review']
        # Strictly filter user feedback that actually matches BOTH style_profile and condition_tag
        user_fb_matched = [
            f for f in user_fb_all
            if _style_compatible_for_override(f.get('style_profile'), style_profile)
            and _condition_compatible_for_override(f['condition_tag'], cur_cond)
        ]
        matched_rej = [f for f in user_fb_matched if f['outcome'] == 'rejected']
        matched_acc = [f for f in user_fb_matched if f['outcome'] == 'accepted']
        conflict = bool(matched_rej and matched_acc)

        unmatched_user_notes = [
            f'同项目在条件({f["condition_tag"]})下有用户{("否决" if f["outcome"] == "rejected" else "认可")}记录，请先核实当前镜头条件再决定'
            for f in user_fb_all
            if f not in user_fb_matched
        ]
        for note in list(dict.fromkeys(unmatched_user_notes))[:2]:
            if note not in extra_verify:
                extra_verify.append(note)

        mem_note: dict[str, Any] = {
            'scope': 'same_project_only',
            'current_condition': cur_cond,
            'technical_runs_found': len(rel_tech),
            'technical_cautions': tech_cautions[:3],
            'agent_observations': [
                {
                    'outcome': a['outcome'],
                    'condition_tag': a['condition_tag'],
                    'next_action_code': a['next_action_code'],
                    'observation': a['observation'],
                }
                for a in agent_obs[:2]
            ],
            'user_feedback_summary': {
                'matched_accepted_count': len(matched_acc),
                'matched_rejected_count': len(matched_rej),
                'other_condition_count': len(user_fb_all) - len(user_fb_matched),
                'conflict': conflict,
            },
        }

        if matched_rej and not conflict and recipe and recipe not in explicit_set:
            if dec.get('state') != 'hold':
                latest_rej = matched_rej[0]
                if latest_rej['next_action_code'] in ('prefer_baseline', 'avoid_recipe_in_similar_context'):
                    mem_note['applied_effect'] = f'因同项目在相容风格与条件({latest_rej["condition_tag"]})下已否决 {recipe}，本次默认退回朴素基线'
                    mem_note['rejected_recipe'] = recipe
                    dec['recipe'] = None
                    dec['state'] = 'baseline'
                    dec['choice'] = f'优先采用朴素基线（同项目在相似条件下曾否决 {recipe}：{latest_rej["next_hint"]}）'
                    dec['action'] = dec.get('baseline') or dec.get('fallback') or dec.get('action')
        elif matched_rej and not conflict and not recipe and fc_recipe and fc_recipe not in explicit_fc_set:
            if dec.get('state') != 'hold':
                latest_rej = matched_rej[0]
                if latest_rej['next_action_code'] in ('prefer_baseline', 'avoid_recipe_in_similar_context'):
                    mem_note['applied_effect'] = f'因同项目在相容风格与条件({latest_rej["condition_tag"]})下已否决 FC 剪法 {fc_recipe}，本次禁用自动试剪并退回朴素基线'
                    mem_note['rejected_fc_recipe'] = fc_recipe
                    dec['fc_recipe'] = None
                    dec['state'] = 'hold'
                    dec['choice'] = f'暂缓自动应用 {fc_recipe}（同项目在相似条件下曾否决：{latest_rej["next_hint"]}）'
                    dec['action'] = dec.get('baseline') or dec.get('fallback') or dec.get('action')
        elif matched_acc and not conflict:
            mem_note['applied_effect'] = f'同项目在相容条件({matched_acc[0]["condition_tag"]})下有用户认可记录，仍需核对本镜头素材条件'
        elif conflict:
            mem_note['applied_effect'] = '同项目同条件下存在正反矛盾的用户反馈，维持候选待核实，不自动偏向任一端'
        elif unmatched_user_notes:
            mem_note['applied_effect'] = '同项目仅存在不同风格或条件下的历史反馈，已追加为复核提醒但不自动改选'

        dec['verify'] = extra_verify[:6]
        dec['project_memory'] = mem_note
        updated.append(dec)

    return updated
