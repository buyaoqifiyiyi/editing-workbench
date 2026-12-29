#!/usr/bin/env python3
"""Deterministic, frame-accurate, non-destructive FilmCraft timeline editors for all 36 FC recipes.

Shared timeline primitives inspired by OTIO non-destructive trims, Kdenlive track/sync safety,
Pitivi ripple/snap semantics, and auto-editor silence detection — implemented independently in
pure MIT Python over OpenEdit's edit-plan.json v2 schema and FilmCraft 0.21.1 backend.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from typing import Any

from openedit_engine import fc_editorial as fce
import runtime_core as core

_FORBIDDEN_INPUT_KEYS = frozenset({
    'recipe', 'layers', 'script', 'project', 'backend', 'plan',
    'order', 'clip_order', 'edits', 'commands', 'raw_plan',
})


def _num(val: Any, label: str, low: float | None = None, high: float | None = None) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValueError(f'{label} must be a finite number')
    v = float(val)
    if low is not None and v < low:
        raise ValueError(f'{label} must be >= {low}, got {v}')
    if high is not None and v > high:
        raise ValueError(f'{label} must be <= {high}, got {v}')
    return v


def _int(val: Any, label: str, low: int | None = None, high: int | None = None) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f'{label} must be an integer')
    if low is not None and val < low:
        raise ValueError(f'{label} must be >= {low}, got {val}')
    if high is not None and val > high:
        raise ValueError(f'{label} must be <= {high}, got {val}')
    return val


def _bool(val: Any, label: str) -> bool:
    if not isinstance(val, bool):
        raise ValueError(f'{label} must be boolean')
    return val


def _index_list(val: Any, label: str, n: int, *, min_len: int = 1) -> list[int]:
    if not isinstance(val, list) or len(val) < min_len:
        raise ValueError(f'{label} must be an integer list with at least {min_len} item(s)')
    out: list[int] = []
    seen: set[int] = set()
    for i, item in enumerate(val):
        idx = _int(item, f'{label}[{i}]', 0, n - 1)
        if idx in seen:
            raise ValueError(f'{label} contains duplicate index {idx}')
        seen.add(idx)
        out.append(idx)
    return out


def _s2f(sec: float, fps: float) -> int:
    return round(float(sec) * fps)


def _f2us(frame: int, fps: float) -> int:
    return core.us(frame / fps)


def _f2s(frame: int, fps: float) -> float:
    return _f2us(frame, fps) / 1_000_000


def _span_s(f0: int, f1: int, fps: float) -> tuple[float, float]:
    u0, u1 = _f2us(f0, fps), _f2us(f1, fps)
    if u1 <= u0:
        raise ValueError('Computed clip duration is non-positive on frame grid')
    return u0 / 1_000_000, (u1 - u0) / 1_000_000


def _overlaps(a0: float, a1: float, b0: float, b1: float, eps: float = 0.015) -> bool:
    return (a0 < b1 - eps) and (b0 < a1 - eps)


def _probe_for(clip: dict[str, Any], probes: dict[str, Any]) -> dict[str, Any]:
    return probes.get(clip['path']) or core.probe(clip['path'])


def _tail_avail_sec(clip: dict[str, Any], probes: dict[str, Any], *, video_only: bool = False) -> float | None:
    info = _probe_for(clip, probes)
    if info.get('kind') != 'video':
        return None if video_only else 60.0
    src_in = float(clip.get('source_in', 0.0))
    speed = float(clip.get('speed', 1.0))
    dur = float(clip['duration'])
    used_out = src_in + dur * speed
    rem = (float(info['duration']) - used_out - 0.02) / speed
    return max(0.0, rem)


def _head_avail_sec(clip: dict[str, Any], probes: dict[str, Any], *, video_only: bool = False) -> float | None:
    info = _probe_for(clip, probes)
    if info.get('kind') != 'video':
        return None if video_only else 0.0
    src_in = float(clip.get('source_in', 0.0))
    speed = float(clip.get('speed', 1.0))
    return max(0.0, src_in / speed)


def _same_source_range(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if str(Path(a['path']).resolve()).casefold() != str(Path(b['path']).resolve()).casefold():
        return False
    a0 = float(a.get('source_in', 0.0))
    a1 = a0 + float(a['duration']) * float(a.get('speed', 1.0))
    b0 = float(b.get('source_in', 0.0))
    b1 = b0 + float(b['duration']) * float(b.get('speed', 1.0))
    return _overlaps(a0, a1, b0, b1, eps=0.05)


def save_validated_plan_exclusive(plan_dict: dict[str, Any], out_path: str | Path) -> tuple[Path, dict[str, Any], list[str]]:
    """Validate plan_dict via core.validate_plan and atomically create out_path with O_EXCL (never overwrites)."""
    raw_out = Path(out_path)
    if raw_out.exists() or raw_out.is_symlink():
        raise ValueError(f'Output plan already exists: {out_path}')
    out_p = raw_out.resolve()
    if out_p.exists() or out_p.is_symlink():
        raise ValueError(f'Output plan already exists: {out_p}')
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', suffix='.json', dir=out_p.parent, delete=False) as fh:
            tmp_p = Path(fh.name)
            json.dump(plan_dict, fh, ensure_ascii=False, indent=2)
        norm_plan, _, warnings = core.validate_plan(tmp_p)
    finally:
        if tmp_p is not None:
            tmp_p.unlink(missing_ok=True)

    payload = json.dumps(norm_plan, ensure_ascii=False, indent=2)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(str(out_p), flags, 0o644)
    except FileExistsError as exc:
        raise ValueError(f'Output plan already exists: {out_p}') from exc
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(payload)
    except Exception:
        out_p.unlink(missing_ok=True)
        raise
    return out_p, norm_plan, warnings


def _ordered_main(plan: dict[str, Any]) -> tuple[str, list[tuple[int, dict[str, Any]]]]:
    main_track = str(plan.get('main_track') or 'video')
    indexed = [
        (idx, c) for idx, c in enumerate(plan.get('clips') or [])
        if str(c.get('track') or 'video') == main_track
    ]
    indexed.sort(key=lambda pair: (float(pair[1]['start']), pair[0]))
    return main_track, indexed


def _check_composites(plan: dict[str, Any], win_s: float, win_e: float) -> str | None:
    comps = plan.get('composites') or []
    if not comps:
        return None
    for idx, comp in enumerate(comps):
        cs = float(comp.get('start', 0.0))
        cd = comp.get('duration')
        ce = (cs + float(cd)) if cd is not None else 1e9
        if _overlaps(cs, ce, win_s, win_e):
            return f'目标窗口与 composites[{idx}] 重叠，拒绝自动修改时间轴以防嵌套组错位。'
    return None


def _check_clip_editable(clip: dict[str, Any], mode: str, *, allow_transition: bool = False) -> str | None:
    if mode in ('resize', 'split', 'merge', 'trim'):
        if clip.get('speed_curve'):
            return '目标片段含 speed_curve 曲线变速，拒绝盲目重裁/拆分。'
        if clip.get('reverse'):
            return '目标片段含 reverse 倒放，拒绝盲目重裁/拆分。'
        if clip.get('keyframes'):
            return '目标片段含动态关键帧 keyframes，自动重裁可能破坏运动时序。'
    if not allow_transition and clip.get('transition'):
        return '目标片段已挂接边界转场 transition，拒绝盲目改序/重裁以防转场撕裂。'
    return None


def _is_full_bed(item: dict[str, Any], win_s: float, win_e: float) -> bool:
    trk = str(item.get('track') or 'voice').lower()
    if trk not in fce.MUSIC_AUDIO_TRACKS and trk not in fce.INDEPENDENT_AUDIO_TRACKS:
        return False
    s = float(item['start'])
    e = s + float(item['duration'])
    return s <= win_s + 0.02 and e >= win_e - 0.02


def _are_adjacent(clips: list[dict[str, Any]], start_idx: int, end_idx: int, fps: float = 30.0) -> bool:
    max_tol = min(0.015, 0.45 / max(1.0, fps))
    for i in range(start_idx, end_idx):
        a_end = float(clips[i]['start']) + float(clips[i]['duration'])
        b_start = float(clips[i + 1]['start'])
        if abs(b_start - a_end) > max_tol or _s2f(a_end, fps) != _s2f(b_start, fps):
            return False
    return True


def _plan_sig(clips: list[dict[str, Any]], start_idx: int, end_idx: int) -> str:
    parts = []
    for c in clips[start_idx:end_idx + 1]:
        nm = Path(c['path']).stem[:10]
        parts.append(f'{nm}@{float(c.get("source_in", 0.0)):.2f}+{float(c["duration"]):.2f}')
    return ';'.join(parts)[:180]


def _insert_track_between(plan: dict[str, Any], track_name: str, main_track: str) -> None:
    lo = plan.get('layer_order')
    if not isinstance(lo, list) or track_name in lo:
        return
    upper_tracks = {
        str(cap.get('track') or 'captions') for cap in (plan.get('captions') or []) if isinstance(cap, dict)
    } | {
        str(ov.get('track') or 'overlay') for ov in (plan.get('overlays') or []) if isinstance(ov, dict)
    }
    insert_at = None
    for idx, t in enumerate(lo):
        ts = str(t)
        tl = ts.lower()
        if ts in upper_tracks or tl in ('captions', 'caption', 'subtitles', 'subtitle', 'c1', 'overlay') or tl.startswith(('caption', 'sub', 'overlay')):
            insert_at = idx
            break
    if insert_at is not None:
        lo.insert(insert_at, track_name)
    elif main_track in lo:
        lo.insert(lo.index(main_track) + 1, track_name)
    else:
        lo.append(track_name)


def _apply_reorder_window(
    out_plan: dict[str, Any],
    main_track: str,
    indexed_main: list[tuple[int, dict[str, Any]]],
    start_idx: int,
    end_idx: int,
    new_order: list[int],
    fps: float,
    *,
    spoiler_check_pair: tuple[int, int] | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Reorder clips[start_idx..end_idx] cleanly with exact frame grid and strict caption/overlay/audio sync."""
    orig_indices = list(range(start_idx, end_idx + 1))
    if new_order == orig_indices:
        return False, '当前镜头顺序已经符合目标叙事/景别要求，保持原基准不变。', {}
    if sorted(new_order) != orig_indices:
        return False, '内部重排索引集合不一致，拒绝修改。', {}

    main_clips = [c for _, c in indexed_main]
    if not _are_adjacent(main_clips, start_idx, end_idx, fps):
        return False, '目标窗口内存在时间轴空隙，拒绝盲目重排。', {}

    win_s = float(main_clips[start_idx]['start'])
    win_e = float(main_clips[end_idx]['start']) + float(main_clips[end_idx]['duration'])
    comp_err = _check_composites(out_plan, win_s, win_e)
    if comp_err:
        return False, comp_err, {}

    for idx in orig_indices:
        err = _check_clip_editable(main_clips[idx], 'reorder')
        if err:
            return False, f'clip[{idx}]: {err}', {}

    # Compute exact frame durations & old/new frame starts
    old_f_starts = {i: _s2f(main_clips[i]['start'], fps) for i in orig_indices}
    f_durs = {i: max(1, _s2f(float(main_clips[i]['start']) + float(main_clips[i]['duration']), fps) - old_f_starts[i]) for i in orig_indices}
    cur_f = old_f_starts[start_idx]
    new_f_starts: dict[int, int] = {}
    for idx in new_order:
        new_f_starts[idx] = cur_f
        cur_f += f_durs[idx]

    # Check delayed_reveal spoiler guard: no caption/overlay may overlap reaction or span reveal->reaction
    if spoiler_check_pair is not None:
        rev_i, react_i = spoiler_check_pair
        rev_s, rev_e = float(main_clips[rev_i]['start']), float(main_clips[rev_i]['start']) + float(main_clips[rev_i]['duration'])
        r_s, r_e = float(main_clips[react_i]['start']), float(main_clips[react_i]['start']) + float(main_clips[react_i]['duration'])
        for label, group in (('captions', out_plan.get('captions') or []), ('overlays', out_plan.get('overlays') or [])):
            for gi, item in enumerate(group):
                is_s = float(item['start'])
                is_e = is_s + float(item['duration'])
                if _overlaps(is_s, is_e, r_s, r_e) and _overlaps(is_s, is_e, rev_s, rev_e):
                    return False, f'{label}[{gi}] 横跨答案与反应镜头，延迟揭示会导致字幕/叠层提前剧透。', {}

    # Sync-check and compute shifts for captions, overlays, non-main video, and audio
    clip_old_ranges = {
        i: (float(main_clips[i]['start']), float(main_clips[i]['start']) + float(main_clips[i]['duration']))
        for i in orig_indices
    }
    shifts_to_apply: list[tuple[dict[str, Any], float]] = []

    def _check_group(items: list[dict[str, Any]], label: str, *, allow_full_bed: bool = False) -> str | None:
        for gi, item in enumerate(items):
            if label == 'clips' and str(item.get('track') or 'video') == main_track:
                continue
            s = float(item['start'])
            e = s + float(item['duration'])
            if not _overlaps(s, e, win_s, win_e):
                continue
            if allow_full_bed and _is_full_bed(item, win_s, win_e):
                continue
            # Must sit strictly inside exactly one reordered clip
            owner = None
            for i in orig_indices:
                cs, ce = clip_old_ranges[i]
                if s >= cs - 0.02 and e <= ce + 0.02:
                    owner = i
                    break
            if owner is None:
                return f'{label}[{gi}] 横跨重排窗口内的多个镜头或边界，拒绝改序以防声画/字幕脱节。'
            delta_s = _f2s(new_f_starts[owner], fps) - _f2s(old_f_starts[owner], fps)
            shifts_to_apply.append((item, delta_s))
        return None

    for grp_label, allow_bed in (('captions', False), ('overlays', False), ('clips', False), ('audio', True)):
        err = _check_group(out_plan.get(grp_label) or [], grp_label, allow_full_bed=allow_bed)
        if err:
            return False, err, {}

    # Apply shifts
    for item, delta_s in shifts_to_apply:
        item['start'] = max(0.0, core.us(float(item['start']) + delta_s) / 1_000_000)

    # Rebuild window main clips in new order on exact frame grid
    rebuilt_window: list[dict[str, Any]] = []
    for idx in new_order:
        c = copy.deepcopy(main_clips[idx])
        s_sec, d_sec = _span_s(new_f_starts[idx], new_f_starts[idx] + f_durs[idx], fps)
        c['start'] = s_sec
        c['duration'] = d_sec
        rebuilt_window.append(c)

    # Replace only the window main-track items while preserving non-main clips and other main clips
    new_main = [copy.deepcopy(c) for c in main_clips[:start_idx]] + rebuilt_window + [copy.deepcopy(c) for c in main_clips[end_idx + 1:]]
    others = [c for c in (out_plan.get('clips') or []) if str(c.get('track') or 'video') != main_track]
    out_plan['clips'] = new_main + others
    return True, 'ok', {
        'win': [round(win_s, 4), round(win_e, 4)],
        'order': ','.join(str(i) for i in new_order),
        'target_result_idx': start_idx,
    }


def _apply_roll_cut(
    out_plan: dict[str, Any],
    probes: dict[str, Any],
    main_track: str,
    indexed_main: list[tuple[int, dict[str, Any]]],
    left_idx: int,
    delta_frames: int,
    fps: float,
) -> tuple[bool, str, dict[str, Any]]:
    """Fixed-total-duration rolling cut between left_idx and left_idx+1."""
    main_clips = [c for _, c in indexed_main]
    right_idx = left_idx + 1
    if left_idx < 0 or right_idx >= len(main_clips):
        return False, '滚动切点需要紧邻的前后两镜。', {}
    if delta_frames == 0:
        return False, '当前切点已在目标帧上，无需滚动。', {}
    if not _are_adjacent(main_clips, left_idx, right_idx, fps):
        return False, f'clip[{left_idx}] 与 clip[{right_idx}] 之间存在空隙，无法执行滚动切。', {}

    left_c, right_c = main_clips[left_idx], main_clips[right_idx]
    win_s = float(left_c['start'])
    old_cut_s = float(right_c['start'])
    win_e = old_cut_s + float(right_c['duration'])

    comp_err = _check_composites(out_plan, win_s, win_e)
    if comp_err:
        return False, comp_err, {}
    for idx_chk, c_chk in ((left_idx, left_c), (right_idx, right_c)):
        err = _check_clip_editable(c_chk, 'resize')
        if err:
            return False, f'clip[{idx_chk}]: {err}', {}

    f_l0 = _s2f(left_c['start'], fps)
    f_cut = _s2f(old_cut_s, fps)
    f_r1 = _s2f(win_e, fps)
    f_new_cut = f_cut + delta_frames
    min_f = max(2, _s2f(float(fce.DEFAULTS['min_clip_sec']), fps))
    if f_new_cut - f_l0 < min_f:
        return False, '滚动后前镜时长低于最短安全下限，拒绝压缩。', {}
    if f_r1 - f_new_cut < min_f:
        return False, '滚动后后镜时长低于最短安全下限，拒绝压缩。', {}

    new_l_start, new_l_dur = _span_s(f_l0, f_new_cut, fps)
    new_r_start, new_r_dur = _span_s(f_new_cut, f_r1, fps)
    delta_s = new_r_start - old_cut_s

    # Verify real video source handles on both sides
    l_info = _probe_for(left_c, probes)
    r_info = _probe_for(right_c, probes)
    l_speed = float(left_c.get('speed', 1.0))
    r_speed = float(right_c.get('speed', 1.0))
    l_src_in = float(left_c.get('source_in', 0.0))
    r_src_in = float(right_c.get('source_in', 0.0))

    if l_info.get('kind') == 'video':
        if l_src_in + new_l_dur * l_speed > float(l_info['duration']) - 0.01:
            return False, '前镜真实视频源尾余量不足，拒绝冻帧强延。', {}
    elif delta_frames > 0:
        return False, '前镜不是视频源（无真实动态源尾），拒绝以静图拉长冒充停留。', {}

    new_r_src_in = core.us(r_src_in + delta_s * r_speed) / 1_000_000
    if r_info.get('kind') == 'video':
        if new_r_src_in < -1e-6:
            return False, f'后镜 source_in={r_src_in:.3f}s 不足前拉 {abs(delta_s * r_speed):.3f}s。', {}
        if new_r_src_in + new_r_dur * r_speed > float(r_info['duration']) - 0.01:
            return False, '后镜滚动后超出源视频总长。', {}
    new_r_src_in = max(0.0, new_r_src_in)

    # Guard captions, overlays, non-main clips, and non-bed audio overlapping the ENTIRE swept cut interval
    sweep_s = min(old_cut_s, new_r_start)
    sweep_e = max(old_cut_s, new_r_start)
    for grp_label, allow_bed in (('captions', False), ('overlays', False), ('clips', False), ('audio', True)):
        for gi, item in enumerate(out_plan.get(grp_label) or []):
            if grp_label == 'clips' and str(item.get('track') or 'video') == main_track:
                continue
            s, e = float(item['start']), float(item['start']) + float(item['duration'])
            if allow_bed and _is_full_bed(item, win_s, win_e):
                continue
            if _overlaps(s, e, sweep_s - 0.005, sweep_e + 0.005, eps=0.0):
                return False, f'{grp_label}[{gi}] 与滚动切点扫过区间 [{sweep_s:.3f}, {sweep_e:.3f}]s 重叠，滚切前请先移开或拆分同步项。', {}

    p_left_idx = indexed_main[left_idx][0]
    p_right_idx = indexed_main[right_idx][0]
    out_plan['clips'][p_left_idx]['start'] = new_l_start
    out_plan['clips'][p_left_idx]['duration'] = new_l_dur
    out_plan['clips'][p_right_idx]['start'] = new_r_start
    out_plan['clips'][p_right_idx]['duration'] = new_r_dur
    if r_info.get('kind') == 'video':
        out_plan['clips'][p_right_idx]['source_in'] = new_r_src_in

    return True, 'ok', {
        'win': [round(win_s, 4), round(win_e, 4)],
        'old_cut': round(old_cut_s, 4),
        'new_cut': round(new_r_start, 4),
        'delta_frames': delta_frames,
        'target_result_idx': left_idx,
    }


def _apply_ripple_window(
    out_plan: dict[str, Any],
    main_track: str,
    indexed_main: list[tuple[int, dict[str, Any]]],
    start_idx: int,
    end_idx: int,
    replacement_clips: list[dict[str, Any]],
    fps: float,
    *,
    allow_transition_idx: set[int] | None = None,
    surviving_shift_map: dict[int, float] | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Replace main_clips[start_idx..end_idx] with replacement_clips and safely ripple downstream."""
    main_clips = [c for _, c in indexed_main]
    if not replacement_clips:
        return False, '替换后主轨窗口为空，拒绝清空时间轴。', {}
    if not _are_adjacent(main_clips, start_idx, end_idx, fps):
        return False, '目标窗口内存在时间轴空隙，拒绝自动涟漪调整。', {}

    win_s = float(main_clips[start_idx]['start'])
    win_e = float(main_clips[end_idx]['start']) + float(main_clips[end_idx]['duration'])
    tl_end = max(float(c['start']) + float(c['duration']) for c in main_clips)
    f_win_s = _s2f(win_s, fps)
    f_win_e = _s2f(win_e, fps)

    comp_err = _check_composites(out_plan, win_s, tl_end + 1.0)
    if comp_err:
        return False, comp_err, {}

    allow_tr = allow_transition_idx or set()
    for i in range(start_idx, end_idx + 1):
        err = _check_clip_editable(main_clips[i], 'resize', allow_transition=(i in allow_tr))
        if err:
            return False, f'clip[{i}]: {err}', {}

    # Place replacement_clips contiguously on exact frame grid from f_win_s
    cur_f = f_win_s
    placed_repl: list[dict[str, Any]] = []
    for rc in replacement_clips:
        df = max(1, _s2f(rc['duration'], fps))
        s_sec, d_sec = _span_s(cur_f, cur_f + df, fps)
        nc = copy.deepcopy(rc)
        nc['start'] = s_sec
        nc['duration'] = d_sec
        placed_repl.append(nc)
        cur_f += df

    f_new_win_e = cur_f
    delta_f = f_new_win_e - f_win_e
    delta_s = (_f2us(f_new_win_e, fps) - _f2us(f_win_e, fps)) / 1_000_000

    # Sync-check non-main tracks, captions, overlays, and audio
    shifts: list[tuple[dict[str, Any], float]] = []
    clip_old_ranges = {
        i: (float(main_clips[i]['start']), float(main_clips[i]['start']) + float(main_clips[i]['duration']))
        for i in range(start_idx, end_idx + 1)
    }

    def _check_ripple_group(items: list[dict[str, Any]], label: str, *, allow_bed: bool = False) -> str | None:
        for gi, item in enumerate(items):
            if label == 'clips' and str(item.get('track') or 'video') == main_track:
                continue
            s = float(item['start'])
            e = s + float(item['duration'])
            if e <= win_s + 0.02:
                continue
            if s >= win_e - 0.02:
                if delta_f != 0:
                    shifts.append((item, delta_s))
                continue
            if allow_bed and _is_full_bed(item, win_s, win_e):
                continue
            # Inside window: only allow if strictly inside a surviving mapped clip
            if surviving_shift_map:
                matched_owner = None
                for oi, sh in surviving_shift_map.items():
                    cs, ce = clip_old_ranges[oi]
                    if s >= cs - 0.02 and e <= ce + 0.02:
                        matched_owner = (oi, sh)
                        break
                if matched_owner is not None:
                    shifts.append((item, matched_owner[1]))
                    continue
            return f'{label}[{gi}] 与待修改/裁剪窗口 [{win_s:.3f}, {win_e:.3f}]s 重叠，拒绝自动改动以防字幕/对白/叠层脱节。'
        return None

    for grp_label, allow_bed in (('captions', False), ('overlays', False), ('clips', False), ('audio', True)):
        err = _check_ripple_group(out_plan.get(grp_label) or [], grp_label, allow_bed=allow_bed)
        if err:
            return False, err, {}

    for item, sh in shifts:
        item['start'] = max(0.0, core.us(float(item['start']) + sh) / 1_000_000)

    tail_clips: list[dict[str, Any]] = []
    for c in main_clips[end_idx + 1:]:
        tc = copy.deepcopy(c)
        if delta_f != 0:
            old_f0 = _s2f(tc['start'], fps)
            old_f1 = _s2f(float(tc['start']) + float(tc['duration']), fps)
            s_sec, d_sec = _span_s(old_f0 + delta_f, old_f1 + delta_f, fps)
            tc['start'] = s_sec
            tc['duration'] = d_sec
        tail_clips.append(tc)

    new_main = [copy.deepcopy(c) for c in main_clips[:start_idx]] + placed_repl + tail_clips
    others = [c for c in (out_plan.get('clips') or []) if str(c.get('track') or 'video') != main_track]
    out_plan['clips'] = new_main + others
    return True, 'ok', {
        'win': [round(win_s, 4), round(_f2s(f_new_win_e, fps), 4)],
        'delta_frames': delta_f,
        'delta_sec': round(delta_s, 4),
        'target_result_idx': start_idx,
    }


def _find_beat_times(plan: dict[str, Any], audio_index: int | None = None) -> list[float]:
    audios = plan.get('audio') or []
    indices = [audio_index] if audio_index is not None else list(range(len(audios)))
    beats: list[float] = []
    for i in indices:
        if i < 0 or i >= len(audios):
            continue
        a = audios[i]
        marks = a.get('beat_marks') or []
        if not marks:
            continue
        a_start = float(a['start'])
        a_src_in = float(a.get('source_in', 0.0))
        a_spd = float(a.get('speed', 1.0))
        a_end = a_start + float(a['duration'])
        for m in marks:
            t_tl = a_start + (float(m) - a_src_in) / a_spd
            if a_start - 0.02 <= t_tl <= a_end + 0.02:
                beats.append(round(t_tl, 6))
    return sorted(set(beats))


def _resolve_scale_map(
    main_clips: list[dict[str, Any]],
    start_idx: int,
    end_idx: int,
    inputs: dict[str, Any],
) -> tuple[dict[int, int] | None, str | None]:
    raw_map = inputs.get('clip_scales')
    scale_ranks: dict[int, int] = {}
    if raw_map is not None:
        if not isinstance(raw_map, dict):
            return None, 'inputs.clip_scales 必须是 {主轨索引: 景别枚举} 对象。'
        for k, v in raw_map.items():
            try:
                ki = int(k)
            except (TypeError, ValueError):
                return None, f'clip_scales 键 {k!r} 不是有效整数索引。'
            sv = str(v or '').strip().upper()
            if sv not in fce.SCALE_ORDER:
                return None, f'clip_scales[{ki}] 景别 {v!r} 无效，允许值：{sorted(fce.SCALE_ORDER)}。'
            scale_ranks[ki] = fce.SCALE_ORDER[sv]

    for i in range(start_idx, end_idx + 1):
        if i not in scale_ranks:
            ed = main_clips[i].get('editorial') if isinstance(main_clips[i].get('editorial'), dict) else {}
            sc = str(ed.get('shot_scale') or '').strip().upper()
            if sc in fce.SCALE_ORDER:
                scale_ranks[i] = fce.SCALE_ORDER[sc]
    missing = [i for i in range(start_idx, end_idx + 1) if i not in scale_ranks]
    if missing:
        return None, f'镜头 {missing} 缺少真实景别（editorial.shot_scale 或 inputs.clip_scales），拒绝瞎猜景别排序。'

    scenes = {
        str((main_clips[i].get('editorial') or {}).get('scene_id') or '').strip()
        for i in range(start_idx, end_idx + 1)
    }
    scenes.discard('')
    if len(scenes) > 1:
        return None, f'窗口跨多个不同 scene_id ({sorted(scenes)})，景别排序仅限同场景窗口内执行。'
    return scale_ranks, None


def _search_cut_match(
    clip_a: dict[str, Any],
    clip_b: dict[str, Any],
    probes: dict[str, Any],
    *,
    mode: str,
    window_frames: int,
    fps: float,
    min_shape_iou: float = 0.10,
    min_cos_sim: float = 0.45,
) -> tuple[float | None, float | None, dict[str, Any] | None, str | None]:
    """Channel-specialized frame alignment using editorial_ops._decode_rgb_window/_frame_features."""
    import numpy as np
    import editorial_ops

    info_a, info_b = _probe_for(clip_a, probes), _probe_for(clip_b, probes)
    if info_a.get('kind') != 'video' or info_b.get('kind') != 'video':
        return None, None, None, '视觉帧对齐需要相邻两镜均为真实视频素材。'

    out_a0 = float(clip_a.get('source_in', 0.0)) + float(clip_a['duration']) * float(clip_a.get('speed', 1.0))
    in_b0 = float(clip_b.get('source_in', 0.0))
    wf = _int(window_frames, 'inputs.window_frames', 2, 30)
    half_s = (wf + 1) / fps

    if mode == 'action':
        res = editorial_ops.match_cut_align(
            clip_a['path'], clip_b['path'],
            out_a=out_a0, in_b=in_b0, window_frames=wf, fps=fps,
        )
        return float(res['best_out_a']), float(res['best_in_b']), res, None

    arr_a, times_a = editorial_ops._decode_rgb_window(clip_a['path'], out_a0, half_s, fps)
    arr_b, times_b = editorial_ops._decode_rgb_window(clip_b['path'], in_b0, half_s, fps)

    if mode == 'occlusion':
        # Search for genuine high-occlusion (very low spatial edge density + low pixel variance) frame
        def _occ_score(frames_rgb):
            scores = []
            for f in frames_rgb:
                gray = f.astype(np.float32).mean(axis=2)
                gx = np.abs(np.diff(gray, axis=1)).mean()
                gy = np.abs(np.diff(gray, axis=0)).mean()
                std = float(gray.std())
                scores.append(1.0 / (1.0 + 0.15 * (gx + gy) + 0.08 * std))
            return scores

        sa = _occ_score(arr_a)
        sb = _occ_score(arr_b)
        ia = int(np.argmax(sa))
        ib = int(np.argmax(sb))
        # Require BOTH clips to show a genuine brief occlusion wipe (high peak + clear temporal contrast)
        if sa[ia] < 0.45 or sb[ib] < 0.45 or (sa[ia] - min(sa)) < 0.15 or (sb[ib] - min(sb)) < 0.15:
            return None, None, None, '切点两侧未同时检出真实短时全遮挡变化帧（拒绝恒色或单侧遮挡），请提供核实的 wipe_out_source/wipe_in_source 或改用硬切。'
        return times_a[ia], times_b[ib], {'occ_a': round(sa[ia], 4), 'occ_b': round(sb[ib], 4)}, None

    edges_a, hists_a, flows_a = editorial_ops._frame_features(arr_a)
    edges_b, hists_b, flows_b = editorial_ops._frame_features(arr_b)
    idx_a0 = min(range(len(times_a)), key=lambda i: abs(times_a[i] - out_a0))
    idx_b0 = min(range(len(times_b)), key=lambda i: abs(times_b[i] - in_b0))

    best = None
    for ia in range(len(times_a)):
        for ib in range(len(times_b)):
            if mode == 'graphic':
                ea, eb = edges_a[ia], edges_b[ib]
                union = int(np.count_nonzero(ea | eb))
                s_shape = float(np.count_nonzero(ea & eb) / union) if union > 0 else 0.0
                s_tex = float(np.clip(np.dot(hists_a[ia], hists_b[ib]), 0.0, 1.0))
                score = 0.72 * s_shape + 0.28 * s_tex
                if s_shape < min_shape_iou:
                    continue
                metrics = {'shape_iou': round(s_shape, 4), 'texture_tone': round(s_tex, 4), 'score': round(score, 4)}
            else:  # motion_match: strictly require directional optical-flow alignment, reject opposing/static
                va = flows_a[ia]
                vb = flows_b[min(len(flows_b) - 1, ib + 1)]
                na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
                min_mag = float(fce.DEFAULTS['motion_match_min_mag'])
                if na < min_mag or nb < min_mag:
                    continue
                cos_sim = float(np.dot(va, vb) / (na * nb))
                if cos_sim < min_cos_sim:
                    continue
                mag_sim = min(na, nb) / max(na, nb)
                score = 0.75 * cos_sim + 0.25 * mag_sim
                metrics = {'cos_sim': round(cos_sim, 4), 'mag_sim': round(mag_sim, 4), 'score': round(score, 4)}

            rank = score - 0.0005 * (abs(ia - idx_a0) + abs(ib - idx_b0))
            if best is None or rank > best[0]:
                best = (rank, times_a[ia], times_b[ib], metrics)

    if best is None:
        if mode == 'graphic':
            return None, None, None, f'切点窗口轮廓重合度低于 {min_shape_iou}，无足够构图/形状匹配依据。'
        return None, None, None, '相邻两镜缺少同向明显运动（静态或方向对冲），拒绝动势匹配切剪。'
    return float(best[1]), float(best[2]), best[3], None


def _apply_cut_source_anchors(
    out_plan: dict[str, Any],
    probes: dict[str, Any],
    main_track: str,
    indexed_main: list[tuple[int, dict[str, Any]]],
    clip_index: int,
    out_a_src: float,
    in_b_src: float,
    fps: float,
) -> tuple[bool, str, dict[str, Any]]:
    """Trim clip[clip_index] out to out_a_src and clip[clip_index+1] source_in to in_b_src cleanly."""
    main_clips = [c for _, c in indexed_main]
    ca, cb = main_clips[clip_index], main_clips[clip_index + 1]
    info_a, info_b = _probe_for(ca, probes), _probe_for(cb, probes)
    if info_a.get('kind') != 'video' or info_b.get('kind') != 'video':
        return False, '切点源帧对齐需要相邻两镜均为真实视频。', {}

    sa_in, sa_spd = float(ca.get('source_in', 0.0)), float(ca.get('speed', 1.0))
    sb_in, sb_spd = float(cb.get('source_in', 0.0)), float(cb.get('speed', 1.0))
    old_out_a = sa_in + float(ca['duration']) * sa_spd
    min_dur = float(fce.DEFAULTS['min_clip_sec'])

    new_dur_a = (out_a_src - sa_in) / sa_spd
    if new_dur_a < min_dur or out_a_src > float(info_a['duration']) - 0.01:
        return False, f'前镜目标源出点 {out_a_src:.3f}s 超出可用范围或导致前镜过短。', {}

    # Preserve cb's original source_out when possible, otherwise keep original duration within source tail
    orig_b_out = sb_in + float(cb['duration']) * sb_spd
    new_dur_b = (orig_b_out - in_b_src) / sb_spd
    if new_dur_b < min_dur:
        new_dur_b = float(cb['duration'])
    if in_b_src < -1e-6 or in_b_src + new_dur_b * sb_spd > float(info_b['duration']) - 0.01:
        return False, f'后镜目标源入点 {in_b_src:.3f}s 超出可用源范围，无法保住动作结果。', {}

    # Snap and check actual change (> 0.5 frame)
    if abs(out_a_src - old_out_a) * fps < 0.5 and abs(in_b_src - sb_in) * fps < 0.5:
        return False, '当前切点已在最佳匹配帧 1 帧以内，无需重复修剪。', {}

    na = copy.deepcopy(ca)
    nb = copy.deepcopy(cb)
    na['duration'] = round(new_dur_a, 6)
    nb['source_in'] = max(0.0, core.us(in_b_src) / 1_000_000)
    nb['duration'] = round(new_dur_b, 6)
    ok, msg, extra = _apply_ripple_window(out_plan, main_track, indexed_main, clip_index, clip_index + 1, [na, nb], fps)
    if not ok:
        return False, msg, {}
    _, post_indexed = _ordered_main(out_plan)
    post_a = post_indexed[clip_index][1]
    post_b = post_indexed[clip_index + 1][1]
    actual_out_a = float(post_a.get('source_in', 0.0)) + float(post_a['duration']) * float(post_a.get('speed', 1.0))
    actual_in_b = float(post_b.get('source_in', 0.0))
    extra['out_a_src'] = round(actual_out_a, 6)
    extra['in_b_src'] = round(actual_in_b, 6)
    return True, 'ok', extra


def apply_fc_recipe(
    *,
    intent: str,
    norm_plan: dict[str, Any],
    probes: dict[str, Any],
    src_plan_path: Path,
    out_path: Path,
    clip_index: int,
    inputs: dict[str, Any],
    inputs_base: Path | None,
    chosen_decision: dict[str, Any],
) -> dict[str, Any]:
    """Apply one verified, deterministic FilmCraft editorial recipe onto a copy of norm_plan."""
    import edit_review
    import editorial_ops

    spec = fce.get_fc_recipe(intent)
    if not spec:
        raise ValueError(f'Unknown FC editorial recipe intent: {intent!r}')

    bad_keys = sorted(k for k in inputs if k in _FORBIDDEN_INPUT_KEYS)
    if bad_keys:
        raise ValueError(f'--inputs may not inject forbidden keys: {", ".join(bad_keys)}')
    allowed_keys = set((spec.get('allowed_inputs') or {}).keys())
    unknown = sorted(k for k in inputs if k not in allowed_keys)
    if unknown:
        raise ValueError(f'Unknown --inputs keys for {intent}: {", ".join(unknown)}')

    main_track, indexed_main = _ordered_main(norm_plan)
    main_clips = [c for _, c in indexed_main]
    n_main = len(main_clips)
    fps = float((norm_plan.get('canvas') or {}).get('fps') or 30.0)
    target_clip = main_clips[clip_index]
    clip_start = float(target_clip['start'])
    clip_dur = float(target_clip['duration'])
    clip_end = round(clip_start + clip_dur, 6)

    def _no_change(state: str, reason: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        res = {
            'status': 'no_change',
            'action': 'try-edit',
            'mode': 'fc_editorial',
            'intent': intent,
            'fc_recipe': spec['fc_recipe'],
            'clip_index': clip_index,
            'clip_window': [clip_start, clip_end],
            'decision_state': state,
            'reason': reason,
            'decision': chosen_decision,
            'output_written': False,
        }
        if extra:
            res.update(extra)
        return res

    if n_main < int(spec.get('min_clips', 1)):
        return _no_change('needs_input', f'{spec["name_zh"]} 至少需要 {spec["min_clips"]} 个主轨镜头（当前 {n_main} 个）。')

    end_index = _int(inputs['end_index'], 'inputs.end_index', clip_index, n_main - 1) if inputs.get('end_index') is not None else (n_main - 1)
    out_plan = copy.deepcopy(norm_plan)
    base_name = src_plan_path.name
    base_dir = inputs_base or src_plan_path.parent
    win_start_i = clip_index
    win_end_i = end_index
    before_sig = _plan_sig(main_clips, win_start_i, min(win_end_i, n_main - 1))

    op_kind = intent
    proof_kv = ''
    change_summary = ''
    target_res_idx = clip_index
    res_win = [clip_start, clip_end]

    # ==================== 1. NARRATIVE ====================
    if intent == 'result_first':
        if inputs.get('result_index') is not None:
            r_idx = _int(inputs['result_index'], 'inputs.result_index', win_start_i, win_end_i)
        else:
            cands = [
                i for i in range(win_start_i + 1, win_end_i + 1)
                if str((main_clips[i].get('editorial') or {}).get('role') or '').lower() in ('finale', 'hook')
            ]
            if len(cands) != 1:
                return _no_change('needs_input', '请标注唯一结果镜（editorial.role=finale/hook 或 inputs.result_index）。')
            r_idx = cands[0]
        if r_idx == win_start_i:
            return _no_change('baseline', '结果镜已在窗口首位，无需重复倒叙。')
        if _same_source_range(main_clips[r_idx], main_clips[win_start_i]):
            return _no_change('hold', '结果镜与首镜使用相同源区间，拒绝伪倒叙。')
        new_order = [r_idx] + [i for i in range(win_start_i, win_end_i + 1) if i != r_idx]
        ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'order={info["order"]}|result={r_idx}'
        change_summary = f'倒叙前置 clip[{r_idx}] 至首位，原因链保持顺叙：{new_order}'

    elif intent == 'flashback_insert':
        trig_i = _int(inputs['trigger_index'], 'inputs.trigger_index', win_start_i, win_end_i) if inputs.get('trigger_index') is not None else clip_index
        if inputs.get('past_indices') is not None:
            past = sorted(_index_list(inputs['past_indices'], 'inputs.past_indices', n_main, min_len=1))
            if past[0] < win_start_i or past[-1] > win_end_i:
                return _no_change('needs_input', 'past_indices 必须落在当前窗口 [clip_index..end_index] 内。')
        else:
            past = [
                i for i in range(win_start_i, win_end_i + 1)
                if str((main_clips[i].get('editorial') or {}).get('state_group') or '').lower() in ('past', 'flashback', 'memory')
            ]
            if not past:
                return _no_change('needs_input', '未找到明确的过去片段（editorial.state_group=past/flashback 或 inputs.past_indices）。')
        if trig_i in past:
            return _no_change('needs_input', 'trigger_index 不能同时属于 past_indices。')
        present = [i for i in range(win_start_i, win_end_i + 1) if i not in past]
        pos_in_present = present.index(trig_i)
        present_after = present[pos_in_present + 1:]
        if not present_after:
            return _no_change('needs_input', '触发镜后缺少当下回归镜头，无法构成「当下 → 过去 → 回到当下」插叙闭环。')
        new_order = present[:pos_in_present + 1] + past + present_after
        ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'order={info["order"]}|trigger={trig_i}|past={",".join(map(str, past))}'
        change_summary = f'在当下触发镜 clip[{trig_i}] 后插入过去片段 {past} 并返回当下 {present_after}'

    elif intent == 'cross_cut':
        if inputs.get('line_a_indices') is not None or inputs.get('line_b_indices') is not None:
            if not (inputs.get('line_a_indices') and inputs.get('line_b_indices')):
                return _no_change('needs_input', '显式交叉剪辑需同时提供 line_a_indices 与 line_b_indices（每组 >=2 镜）。')
            la = _index_list(inputs['line_a_indices'], 'inputs.line_a_indices', n_main, min_len=2)
            lb = _index_list(inputs['line_b_indices'], 'inputs.line_b_indices', n_main, min_len=2)
            if set(la) & set(lb):
                return _no_change('needs_input', 'line_a_indices 与 line_b_indices 不能重叠。')
            all_sel = sorted(la + lb)
            if all_sel[0] < win_start_i or all_sel[-1] > win_end_i:
                return _no_change('needs_input', f'line_a/line_b 索引必须落在当前窗口 [{win_start_i}..{win_end_i}] 内。')
            if all_sel != list(range(all_sel[0], all_sel[-1] + 1)):
                return _no_change('needs_input', 'line_a 与 line_b 并集需构成连续主轨窗口。')
            win_start_i, win_end_i = all_sel[0], all_sel[-1]
        else:
            by_scene: dict[str, list[int]] = {}
            for i in range(win_start_i, win_end_i + 1):
                sid = str((main_clips[i].get('editorial') or {}).get('scene_id') or '').strip()
                if sid:
                    by_scene.setdefault(sid, []).append(i)
            valid_lines = [idxs for idxs in by_scene.values() if len(idxs) >= 2]
            if len(valid_lines) != 2 or sum(len(x) for x in valid_lines) != (win_end_i - win_start_i + 1):
                return _no_change('needs_input', '交叉剪辑需要窗口内恰好存在两条 distinct scene_id（各 >=2 镜）或显式 line_a_indices/line_b_indices。')
            la, lb = valid_lines[0], valid_lines[1]
        la_s, lb_s = sorted(la), sorted(lb)
        interleaved: list[int] = []
        for k in range(max(len(la_s), len(lb_s))):
            if k < len(la_s):
                interleaved.append(la_s[k])
            if k < len(lb_s):
                interleaved.append(lb_s[k])
        ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, interleaved, fps)
        if not ok:
            return _no_change('needs_input', msg)
        before_sig = _plan_sig(main_clips, win_start_i, win_end_i)
        res_win = info['win']
        proof_kv = f'order={info["order"]}|a={len(la_s)}|b={len(lb_s)}'
        change_summary = f'双线交叉交替重组（保各自内部时序）：{interleaved}'

    elif intent == 'parallel_montage':
        match_dur = _bool(inputs['match_phase_duration'], 'inputs.match_phase_duration') if inputs.get('match_phase_duration') is not None else False
        if inputs.get('group_a_indices') is not None or inputs.get('group_b_indices') is not None:
            if not (inputs.get('group_a_indices') and inputs.get('group_b_indices')):
                return _no_change('needs_input', '平行蒙太奇需提供 group_a_indices 与 group_b_indices（各 >=2 镜）。')
            ga = sorted(_index_list(inputs['group_a_indices'], 'inputs.group_a_indices', n_main, min_len=2))
            gb = sorted(_index_list(inputs['group_b_indices'], 'inputs.group_b_indices', n_main, min_len=2))
            if set(ga) & set(gb):
                return _no_change('needs_input', 'group_a_indices 与 group_b_indices 不能重叠。')
            all_sel = sorted(ga + gb)
            if all_sel[0] < win_start_i or all_sel[-1] > win_end_i:
                return _no_change('needs_input', f'group_a/group_b 索引必须落在当前窗口 [{win_start_i}..{win_end_i}] 内。')
            if all_sel != list(range(all_sel[0], all_sel[-1] + 1)):
                return _no_change('needs_input', '两组索引并集需构成连续主轨窗口。')
            win_start_i, win_end_i = all_sel[0], all_sel[-1]
        else:
            by_grp: dict[str, list[int]] = {}
            for i in range(win_start_i, win_end_i + 1):
                sg = str((main_clips[i].get('editorial') or {}).get('state_group') or '').strip()
                if sg:
                    by_grp.setdefault(sg, []).append(i)
            valid = [v for v in by_grp.values() if len(v) >= 2]
            if len(valid) != 2 or sum(len(x) for x in valid) != (win_end_i - win_start_i + 1):
                return _no_change('needs_input', '平行蒙太奇需要窗口内存在 2 个按主题区分的 editorial.state_group（各 >=2 镜）或显式 group_a_indices/group_b_indices。')
            ga, gb = sorted(valid[0]), sorted(valid[1])
        # Refuse if both groups declare the exact same scene_id (that belongs to continuity/cross_cut)
        sc_a = {str((main_clips[i].get('editorial') or {}).get('scene_id') or '') for i in ga} - {''}
        sc_b = {str((main_clips[i].get('editorial') or {}).get('scene_id') or '') for i in gb} - {''}
        if sc_a and sc_a == sc_b:
            return _no_change('hold', '两组素材同属同一 scene_id，不属于不同时空主题对照的平行蒙太奇。')
        paired: list[int] = []
        for k in range(max(len(ga), len(gb))):
            if k < len(ga):
                paired.append(ga[k])
            if k < len(gb):
                paired.append(gb[k])
        before_sig = _plan_sig(main_clips, win_start_i, win_end_i)
        if not match_dur:
            ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, paired, fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'order={info["order"]}|paired={len(ga)}x{len(gb)}'
        else:
            repl: list[dict[str, Any]] = []
            for k in range(max(len(ga), len(gb))):
                if k < len(ga) and k < len(gb):
                    ca, cb = copy.deepcopy(main_clips[ga[k]]), copy.deepcopy(main_clips[gb[k]])
                    d_min = max(float(fce.DEFAULTS['min_clip_sec']), min(float(ca['duration']), float(cb['duration'])))
                    ca['duration'] = round(d_min, 6)
                    cb['duration'] = round(d_min, 6)
                    repl.extend([ca, cb])
                elif k < len(ga):
                    repl.append(copy.deepcopy(main_clips[ga[k]]))
                else:
                    repl.append(copy.deepcopy(main_clips[gb[k]]))
            ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, repl, fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'order={",".join(map(str, paired))}|phase_eq=1'
        change_summary = f'按主题阶段成对并置两组非同时线索：{paired}'

    elif intent == 'delayed_reveal':
        if inputs.get('reveal_index') is not None and inputs.get('reaction_index') is not None:
            rev_i = _int(inputs['reveal_index'], 'inputs.reveal_index', win_start_i, win_end_i)
            react_i = _int(inputs['reaction_index'], 'inputs.reaction_index', win_start_i, win_end_i)
        else:
            revs = [
                i for i in range(win_start_i, win_end_i + 1)
                if str((main_clips[i].get('editorial') or {}).get('role') or '').lower() in ('info', 'action')
                or str((main_clips[i].get('editorial') or {}).get('info_weight') or '').lower() == 'high'
            ]
            reacts = [
                i for i in range(win_start_i, win_end_i + 1)
                if str((main_clips[i].get('editorial') or {}).get('role') or '').lower() in ('reaction', 'emotion')
            ]
            rev_i = _int(inputs['reveal_index'], 'inputs.reveal_index', win_start_i, win_end_i) if inputs.get('reveal_index') is not None else (revs[0] if len(revs) == 1 else -1)
            react_i = _int(inputs['reaction_index'], 'inputs.reaction_index', win_start_i, win_end_i) if inputs.get('reaction_index') is not None else (reacts[0] if len(reacts) == 1 else -1)
            if rev_i < 0 or react_i < 0:
                return _no_change('needs_input', '延迟揭示需明确答案镜（role=info/high 或 reveal_index）与反应镜（role=reaction 或 reaction_index）。')
        if rev_i == react_i:
            return _no_change('needs_input', 'reveal_index 与 reaction_index 必须是两个不同镜头。')
        if react_i < rev_i:
            return _no_change('baseline', '人物反应已在答案揭示之前，当前顺序已满足延迟揭示。')
        new_order = list(range(win_start_i, win_end_i + 1))
        # Move reaction immediately before reveal (swap/lift reaction ahead of reveal)
        new_order.remove(react_i)
        new_order.insert(new_order.index(rev_i), react_i)
        ok, msg, info = _apply_reorder_window(
            out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps,
            spoiler_check_pair=(rev_i, react_i),
        )
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'order={info["order"]}|react={react_i}->rev={rev_i}'
        change_summary = f'先反应 clip[{react_i}] 后揭示答案 clip[{rev_i}]：{new_order}'

    elif intent == 'motif_callback':
        open_i = _int(inputs['opening_index'], 'inputs.opening_index', win_start_i, win_end_i) if inputs.get('opening_index') is not None else win_start_i
        if inputs.get('callback_index') is not None:
            cb_i = _int(inputs['callback_index'], 'inputs.callback_index', win_start_i, win_end_i)
        else:
            open_sg = str((main_clips[open_i].get('editorial') or {}).get('state_group') or '').strip()
            cands = [
                i for i in range(win_start_i, win_end_i + 1)
                if i != open_i and open_sg
                and str((main_clips[i].get('editorial') or {}).get('state_group') or '').strip() == open_sg
            ]
            if len(cands) != 1:
                return _no_change('needs_input', '请标注与开场同母题的唯一回应镜（同 editorial.state_group 或 inputs.callback_index）。')
            cb_i = cands[0]
        if cb_i == open_i or _same_source_range(main_clips[open_i], main_clips[cb_i]):
            return _no_change('hold', '回应镜与开场镜使用相同或重叠源区间，严禁重放首镜冒充首尾呼应。')
        if cb_i == win_end_i:
            return _no_change('baseline', '母题回应镜已在结尾位置，无需重复移动。')
        new_order = [i for i in range(win_start_i, win_end_i + 1) if i != cb_i] + [cb_i]
        ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'order={info["order"]}|open={open_i}|cb={cb_i}'
        change_summary = f'将非重复母题回应镜 clip[{cb_i}] 移至尾镜呼应开场 clip[{open_i}]'

    # ==================== 2. EMOTION ====================
    elif intent == 'reaction_hold':
        hold_sec = _num(inputs.get('hold_sec', fce.DEFAULTS['reaction_hold_sec']), 'inputs.hold_sec', 0.15, 4.0)
        ripple = _bool(inputs['ripple'], 'inputs.ripple') if inputs.get('ripple') is not None else False
        hold_f = max(1, _s2f(hold_sec, fps))
        if not ripple and clip_index < n_main - 1:
            ok, msg, info = _apply_roll_cut(out_plan, probes, main_track, indexed_main, clip_index, hold_f, fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'roll={info["old_cut"]:.3f}->{info["new_cut"]:.3f}|df={hold_f}'
            change_summary = f'保总长滚动延长反应镜 clip[{clip_index}] 切点 {info["old_cut"]:.3f}s->{info["new_cut"]:.3f}s'
        else:
            tail = _tail_avail_sec(target_clip, probes, video_only=True)
            if tail is None or tail < hold_sec - 0.01:
                return _no_change('needs_input', f'clip[{clip_index}] 真实视频源尾余量不足（仅剩 {tail or 0.0:.2f}s），拒绝冻帧强延。')
            nc = copy.deepcopy(target_clip)
            nc['duration'] = round(clip_dur + hold_sec, 6)
            ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, clip_index, clip_index, [nc], fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'extend={clip_dur:.3f}->{nc["duration"]:.3f}|ripple=1'
            change_summary = f'顺延扩展反应镜 clip[{clip_index}] 时长 {clip_dur:.3f}s->{nc["duration"]:.3f}s'

    elif intent == 'emotional_space':
        if inputs.get('pillow_path') is not None:
            p_path = core.local_media_path(str(inputs['pillow_path']), base_dir, 'inputs.pillow_path')
            p_info = core.probe(p_path)
            if p_info.get('kind') != 'video':
                return _no_change('needs_input', '情绪留白空镜需为真实动态视频素材，拒绝以静图冻帧充数。')
            s_sec = _num(inputs.get('space_sec', fce.DEFAULTS['emotional_space_sec']), 'inputs.space_sec', 0.25, 5.0)
            s_in = _num(inputs.get('source_in', 0.0), 'inputs.source_in', 0.0, 86400.0)
            if s_in + s_sec > float(p_info['duration']) - 0.01:
                return _no_change('needs_input', f'空镜源余量不足以切出 {s_sec}s。')
            if clip_index >= n_main - 1:
                return _no_change('needs_input', '请在两段情绪节点的前镜 clip_index（< 末镜）处插入留白空镜。')
            pillow = {
                'path': p_path, 'start': 0.0, 'duration': round(s_sec, 6), 'source_in': round(s_in, 6),
                'speed': 1.0, 'volume': 0.0, 'track': main_track, 'fit': target_clip.get('fit', 'contain'),
                'editorial': {'role': 'emotion'},
            }
            repl = [copy.deepcopy(main_clips[clip_index]), pillow, copy.deepcopy(main_clips[clip_index + 1])]
            ok, msg, info = _apply_ripple_window(
                out_plan, main_track, indexed_main, clip_index, clip_index + 1, repl, fps,
                surviving_shift_map={clip_index: 0.0, clip_index + 1: s_sec},
            )
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'insert_pillow={s_sec:.3f}s'
            change_summary = f'在 clip[{clip_index}] 与 clip[{clip_index+1}] 间插入 {s_sec:.2f}s 真实留白空镜'
        elif inputs.get('space_index') is not None:
            sp_i = _int(inputs['space_index'], 'inputs.space_index', win_start_i, win_end_i)
            if sp_i in (clip_index, clip_index + 1) or clip_index >= win_end_i:
                return _no_change('needs_input', 'space_index 必须是窗口内独立空镜且尚未位于目标切点之间。')
            ws, we = min(clip_index, sp_i), max(clip_index + 1, sp_i)
            win_start_i, win_end_i = ws, we
            new_order = [i for i in range(ws, we + 1) if i != sp_i]
            new_order.insert(new_order.index(clip_index) + 1, sp_i)
            ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, ws, we, new_order, fps)
            if not ok:
                return _no_change('needs_input', msg)
            before_sig = _plan_sig(main_clips, ws, we)
            res_win = info['win']
            target_res_idx = ws
            proof_kv = f'order={info["order"]}|space={sp_i}'
            change_summary = f'将空镜 clip[{sp_i}] 移入 clip[{clip_index}] 后留出呼吸间隔'
        else:
            if clip_index >= n_main - 1:
                return _no_change('needs_input', '双向放宽呼吸余量需要相邻前后两镜。')
            pad_out = _num(inputs.get('pad_out_sec', 0.4), 'inputs.pad_out_sec', 0.0, 3.0)
            pad_in = _num(inputs.get('pad_in_sec', 0.3), 'inputs.pad_in_sec', 0.0, 3.0)
            if pad_out <= 0.01 and pad_in <= 0.01:
                return _no_change('needs_input', '请提供正数 pad_out_sec/pad_in_sec 或真实空镜 pillow_path。')
            ca, cb = main_clips[clip_index], main_clips[clip_index + 1]
            ta = _tail_avail_sec(ca, probes, video_only=True)
            hb = _head_avail_sec(cb, probes, video_only=True)
            if pad_out > 0 and (ta is None or ta < pad_out - 0.01):
                return _no_change('needs_input', f'前镜视频源尾余量不足（剩 {ta or 0.0:.2f}s），无法放宽 {pad_out}s。')
            if pad_in > 0 and (hb is None or hb < pad_in - 0.01):
                return _no_change('needs_input', f'后镜视频源头余量不足（source_in 可回拉 {hb or 0.0:.2f}s），无法放宽 {pad_in}s。')
            na, nb = copy.deepcopy(ca), copy.deepcopy(cb)
            na['duration'] = round(float(ca['duration']) + pad_out, 6)
            nb['source_in'] = max(0.0, core.us(float(cb.get('source_in', 0.0)) - pad_in * float(cb.get('speed', 1.0))) / 1_000_000)
            nb['duration'] = round(float(cb['duration']) + pad_in, 6)
            ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, clip_index, clip_index + 1, [na, nb], fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'pad_out={pad_out:.3f}|pad_in={pad_in:.3f}'
            change_summary = f'释放切点前后真实源余量（前+{pad_out:.2f}s，后+{pad_in:.2f}s）打开情绪呼吸'

    elif intent == 'build_release':
        if win_end_i - win_start_i + 1 < 3:
            return _no_change('needs_input', '欲扬先抑/蓄力释放需要至少 3 镜窗口。')
        def _pick_role(key_name: str, roles: tuple[str, ...]) -> int | None:
            if inputs.get(key_name) is not None:
                return _int(inputs[key_name], f'inputs.{key_name}', win_start_i, win_end_i)
            found = [i for i in range(win_start_i, win_end_i + 1) if str((main_clips[i].get('editorial') or {}).get('role') or '').lower() in roles]
            return found[0] if len(found) == 1 else None
        p_i = _pick_role('prep_index', ('prep', 'emotion'))
        a_i = _pick_role('action_index', ('action',))
        r_i = _pick_role('release_index', ('reaction', 'finale'))
        if p_i is None or a_i is None or r_i is None or len({p_i, a_i, r_i}) != 3:
            if win_end_i - win_start_i + 1 == 3 and all(inputs.get(k) is None for k in ('prep_index', 'action_index', 'release_index')):
                p_i, a_i, r_i = win_start_i, win_start_i + 1, win_start_i + 2
            else:
                return _no_change('needs_input', '请标明蓄力/发力/释放三拍（editorial.role=prep/action/reaction 或显式索引）。')
        # Order: prep -> action -> release (keep any other clips in original relative positions after)
        seq_ids = [p_i, a_i, r_i] + [i for i in range(win_start_i, win_end_i + 1) if i not in (p_i, a_i, r_i)]
        cp, ca, cr = copy.deepcopy(main_clips[p_i]), copy.deepcopy(main_clips[a_i]), copy.deepcopy(main_clips[r_i])
        d_sup = _num(inputs.get('suppress_sec', max(float(cp['duration']), 1.4)), 'inputs.suppress_sec', 0.4, 10.0)
        d_act = _num(inputs.get('action_sec', min(float(ca['duration']), 0.65)), 'inputs.action_sec', 0.25, 4.0)
        d_rel = _num(inputs.get('release_sec', max(float(cr['duration']), 1.8)), 'inputs.release_sec', 0.5, 10.0)
        for c_obj, tgt, lbl in ((cp, d_sup, 'suppress'), (ca, d_act, 'action'), (cr, d_rel, 'release')):
            avail_extra = _tail_avail_sec(c_obj, probes, video_only=False) or 0.0
            max_dur = float(c_obj['duration']) + avail_extra
            if tgt > max_dur + 0.01:
                return _no_change('needs_input', f'{lbl} 镜可用源长仅 {max_dur:.2f}s，不足目标 {tgt:.2f}s。')
            c_obj['duration'] = round(tgt, 6)
        if not (cp['duration'] > ca['duration'] + 0.15 and cr['duration'] > ca['duration'] + 0.15):
            return _no_change('needs_input', '三拍时长未形成「先压 → 紧收 → 后放」明显势能反差。')
        repl = [cp, ca, cr] + [copy.deepcopy(main_clips[i]) for i in seq_ids[3:]]
        old_durs = [round(float(main_clips[i]['duration']), 3) for i in range(win_start_i, win_end_i + 1)]
        new_durs = [round(float(c['duration']), 3) for c in repl]
        if seq_ids == list(range(win_start_i, win_end_i + 1)) and old_durs == new_durs:
            return _no_change('baseline', '当前三拍顺序与势能时长已到位，无需重复修改。')
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, repl, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'arc={p_i},{a_i},{r_i}|durs={cp["duration"]:.2f},{ca["duration"]:.2f},{cr["duration"]:.2f}'
        change_summary = f'按欲扬先抑校准三拍 [{p_i}->{a_i}->{r_i}] 时长为 {cp["duration"]:.2f}s / {ca["duration"]:.2f}s / {cr["duration"]:.2f}s'

    elif intent == 'pre_climax_pause':
        audios = out_plan.get('audio') or []
        if inputs.get('audio_index') is not None:
            a_idx = _int(inputs['audio_index'], 'inputs.audio_index', 0, max(0, len(audios) - 1))
            if not audios:
                return _no_change('needs_input', '计划无独立配乐轨，无法执行高潮前配乐抽空。')
        else:
            cands = [i for i, a in enumerate(audios) if str(a.get('track') or 'voice').lower() in fce.MUSIC_AUDIO_TRACKS]
            if len(cands) != 1:
                return _no_change('needs_input', '请提供计划中已有的唯一 music/bgm 音轨（或指定 audio_index）；不擅改对白轨，也不生成配乐。')
            a_idx = cands[0]
        a_item = audios[a_idx]
        trk = str(a_item.get('track') or 'voice').lower()
        if trk not in fce.MUSIC_AUDIO_TRACKS:
            return _no_change('hold', f'audio[{a_idx}] 位于非配乐轨 {trk!r}，pre_climax_pause 仅允许作用于已有 music/bgm 轨，绝不动对白/未知轨。')
        climax_t = _num(inputs.get('climax_time', clip_start if clip_index > 0 else clip_end), 'inputs.climax_time', 0.0, 86400.0)
        pause_s = _num(inputs.get('pause_sec', fce.DEFAULTS['pre_climax_pause_sec']), 'inputs.pause_sec', 0.25, 2.5)
        duck_db = _num(inputs.get('duck_db', fce.DEFAULTS['pre_climax_duck_db']), 'inputs.duck_db', -36.0, -12.0)
        win_a, win_b = max(0.0, climax_t - pause_s), climax_t
        if win_b - win_a < 0.2:
            return _no_change('needs_input', '高潮落点过近片头，无法在其前留出有效配乐静默窗。')
        old_kf = copy.deepcopy(a_item.get('keyframes'))
        changed = editorial_ops._merge_gain_window_keyframes(a_item, win_a, win_b, duck_db)
        if not changed or a_item.get('keyframes') == old_kf:
            return _no_change('needs_input', f'music 轨 audio[{a_idx}] 未覆盖高潮前窗口 [{win_a:.3f}, {win_b:.3f}]s。')
        before_sig = f'audio[{a_idx}]({trk}):kf={len(old_kf or [])}'
        res_win = [round(win_a, 4), round(win_b, 4)]
        proof_kv = f'audio={a_idx}|track={trk}|win={win_a:.3f}-{win_b:.3f}|duck={duck_db:.1f}dB'
        change_summary = f'在落点 {climax_t:.3f}s 前对配乐轨 audio[{a_idx}] 抽空 {pause_s:.2f}s ({duck_db:.1f}dB)，保留原声与环境轨'

    elif intent == 'linger_ending':
        if clip_index != n_main - 1:
            return _no_change('needs_input', f'余韵收尾仅作用于主轨真正末镜（clip_index={n_main - 1}，当前传 {clip_index}）。')
        ext_s = _num(inputs.get('extend_sec', fce.DEFAULTS['linger_extend_sec']), 'inputs.extend_sec', 0.2, 5.0)
        tail = _tail_avail_sec(target_clip, probes, video_only=True)
        if tail is None or tail < ext_s - 0.01:
            return _no_change('needs_input', f'末镜不是视频或真实源尾余量不足（仅剩 {tail or 0.0:.2f}s < {ext_s:.2f}s），严禁冻帧强拖。')
        nc = copy.deepcopy(target_clip)
        nc['duration'] = round(clip_dur + ext_s, 6)
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, clip_index, clip_index, [nc], fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'end_dur={clip_dur:.3f}->{nc["duration"]:.3f}'
        change_summary = f'释放末镜真实源尾延长 {ext_s:.2f}s（{clip_dur:.3f}s->{nc["duration"]:.3f}s）留足收尾余韵'

    elif intent == 'emotional_contrast':
        if str(norm_plan.get('style_profile') or '').lower() == 'documentary':
            return _no_change('hold', '纪实片模式不自动删切中间镜强造情绪反差，避免捏造虚假因果。')
        if inputs.get('clip_a_index') is not None and inputs.get('clip_b_index') is not None:
            ia = _int(inputs['clip_a_index'], 'inputs.clip_a_index', win_start_i, win_end_i)
            ib = _int(inputs['clip_b_index'], 'inputs.clip_b_index', win_start_i, win_end_i)
        else:
            # Find two clips with distinct state_group/track_mode separated by low-info transit/prep
            ia = clip_index
            ib = -1
            sg_a = str((main_clips[ia].get('editorial') or {}).get('state_group') or '')
            tm_a = str((main_clips[ia].get('editorial') or {}).get('track_mode') or '')
            for j in range(ia + 2, min(win_end_i + 1, n_main)):
                ed_j = main_clips[j].get('editorial') or {}
                if (sg_a and ed_j.get('state_group') and ed_j.get('state_group') != sg_a) or (
                    tm_a and ed_j.get('track_mode') and ed_j.get('track_mode') != tm_a
                ):
                    ib = j
                    break
            if ib < 0:
                return _no_change('needs_input', '请明确反差两镜（不同 editorial.state_group/track_mode 或 inputs.clip_a_index/clip_b_index）。')
        if ia >= ib:
            return _no_change('needs_input', 'clip_a_index 必须小于 clip_b_index。')
        middle = list(range(ia + 1, ib))
        if not middle and not main_clips[ib].get('transition'):
            return _no_change('baseline', '两段反差镜已直接硬切相邻，无需额外删减。')
        for mi in middle:
            ed_m = main_clips[mi].get('editorial') or {}
            if str(ed_m.get('info_weight') or '').lower() == 'high' or str(ed_m.get('role') or '').lower() in ('info', 'reaction', 'finale'):
                return _no_change('hold', f'中间镜 clip[{mi}] 含高信息或核心情绪锚点，拒绝删掉以保因果。')
        ca, cb = copy.deepcopy(main_clips[ia]), copy.deepcopy(main_clips[ib])
        cb.pop('transition', None)
        surv = {ia: 0.0}
        if middle:
            dropped_s = sum(float(main_clips[m]['duration']) for m in middle)
            surv[ib] = -dropped_s
        ok, msg, info = _apply_ripple_window(
            out_plan, main_track, indexed_main, ia, ib, [ca, cb], fps,
            allow_transition_idx={ib}, surviving_shift_map=surv,
        )
        if not ok:
            return _no_change('needs_input', msg)
        before_sig = _plan_sig(main_clips, ia, ib)
        win_start_i, win_end_i = ia, ib
        res_win = info['win']
        target_res_idx = ia
        proof_kv = f'dropped={",".join(map(str, middle)) or "dissolve"}|pair={ia},{ib}'
        change_summary = f'剔除中间缓冲镜 {middle} 与软叠化，让 clip[{ia}] 与 clip[{ib}] 直接硬切反差碰撞'

    # ==================== 3. TRANSITION / CONNECTION ====================
    elif intent in ('action_match_cut', 'graphic_match', 'motion_match', 'occlusion_cut'):
        if clip_index >= n_main - 1:
            return _no_change('needs_input', f'{spec["name_zh"]} 需要相邻前后两镜（clip_index < 末镜）。')
        win_start_i, win_end_i = clip_index, clip_index + 1
        before_sig = _plan_sig(main_clips, win_start_i, win_end_i)
        if intent == 'occlusion_cut':
            oa_in, ib_in = inputs.get('wipe_out_source'), inputs.get('wipe_in_source')
        else:
            oa_in, ib_in = inputs.get('out_a_source'), inputs.get('in_b_source')
        wf = _int(inputs.get('window_frames', fce.DEFAULTS['match_window_frames']), 'inputs.window_frames', 2, 30)
        metrics: dict[str, Any] = {}
        if oa_in is not None and ib_in is not None:
            out_a_src = _num(oa_in, 'out_a_source', 0.0, 86400.0)
            in_b_src = _num(ib_in, 'in_b_source', 0.0, 86400.0)
            metrics = {'source': 'explicit_anchors'}
        else:
            mode_map = {'action_match_cut': 'action', 'graphic_match': 'graphic', 'motion_match': 'motion', 'occlusion_cut': 'occlusion'}
            out_a_src, in_b_src, m_res, err = _search_cut_match(
                main_clips[clip_index], main_clips[clip_index + 1], probes,
                mode=mode_map[intent], window_frames=wf, fps=fps,
                min_shape_iou=_num(inputs.get('min_shape_iou', fce.DEFAULTS['graphic_match_min_iou']), 'inputs.min_shape_iou', 0.02, 0.95),
                min_cos_sim=_num(inputs.get('min_cos_sim', fce.DEFAULTS['motion_match_min_cos']), 'inputs.min_cos_sim', 0.15, 0.99),
            )
            if err or out_a_src is None or in_b_src is None:
                return _no_change('needs_input', err or '未找到满足条件的匹配帧对。')
            # Auto-searched out_a_src is the matched visible frame's timestamp; advance by 1 frame to exclusive out boundary
            info_a_src = _probe_for(main_clips[clip_index], probes)
            out_a_src = min(float(info_a_src['duration']) - 0.015, float(out_a_src) + 1.0 / max(1.0, fps))
            metrics = m_res or {}
        ok, msg, info = _apply_cut_source_anchors(out_plan, probes, main_track, indexed_main, clip_index, out_a_src, in_b_src, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'out_a={info["out_a_src"]:.6f}|in_b={info["in_b_src"]:.6f}|mode={intent}'
        change_summary = f'{spec["name_zh"]} 对齐切点源帧（前镜出 {info["out_a_src"]:.6f}s -> 后镜入 {info["in_b_src"]:.6f}s，指标 {metrics}）'

    elif intent == 'eyeline_match':
        look_i = _int(inputs['looker_index'], 'inputs.looker_index', win_start_i, win_end_i) if inputs.get('looker_index') is not None else clip_index
        if inputs.get('object_index') is None:
            return _no_change('needs_input', '视线匹配必须显式提供已核实的被看对象镜 object_index（绝不靠像素均值猜眼神）。')
        obj_i = _int(inputs['object_index'], 'inputs.object_index', win_start_i, win_end_i)
        if obj_i == look_i:
            return _no_change('needs_input', 'looker_index 与 object_index 不能相同。')
        glance_out = _num(inputs['glance_source_out'], 'inputs.glance_source_out', 0.0, 86400.0) if inputs.get('glance_source_out') is not None else None
        eye_dir = str(inputs.get('eyeline_dir') or '').strip()
        if eye_dir and eye_dir not in ('left', 'right', 'up', 'down', 'offscreen'):
            raise ValueError('inputs.eyeline_dir must be left|right|up|down|offscreen')

        ws, we = min(win_start_i, look_i, obj_i), max(win_end_i, look_i, obj_i)
        win_start_i, win_end_i = ws, we
        before_sig = _plan_sig(main_clips, ws, we)
        did_reorder = (obj_i != look_i + 1)
        if did_reorder:
            new_order = [i for i in range(ws, we + 1) if i != obj_i]
            new_order.insert(new_order.index(look_i) + 1, obj_i)
            ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, ws, we, new_order, fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'order={info["order"]}|look={look_i}->obj={obj_i}'
            target_res_idx = new_order.index(look_i) + ws
            if glance_out is not None:
                # Re-index after reorder and trim looker out-point
                _, idx_after = _ordered_main(out_plan)
                lk_clip = idx_after[target_res_idx][1]
                lk_dur = (glance_out - float(lk_clip.get('source_in', 0.0))) / float(lk_clip.get('speed', 1.0))
                if lk_dur >= float(fce.DEFAULTS['min_clip_sec']):
                    nc = copy.deepcopy(lk_clip)
                    nc['duration'] = round(lk_dur, 6)
                    ok2, msg2, info2 = _apply_ripple_window(out_plan, main_track, idx_after, target_res_idx, target_res_idx, [nc], fps)
                    if not ok2:
                        return _no_change('needs_input', msg2)
                    proof_kv += f'|glance={glance_out:.3f}'
        elif glance_out is not None:
            lk_clip = main_clips[look_i]
            lk_info = _probe_for(lk_clip, probes)
            if lk_info.get('kind') != 'video' or glance_out > float(lk_info['duration']) - 0.01:
                return _no_change('needs_input', 'glance_source_out 超出看者视频有效范围。')
            lk_dur = (glance_out - float(lk_clip.get('source_in', 0.0))) / float(lk_clip.get('speed', 1.0))
            if lk_dur < float(fce.DEFAULTS['min_clip_sec']) or abs(lk_dur - float(lk_clip['duration'])) * fps < 0.5:
                return _no_change('baseline', '看者眼神切点已在目标帧上或过短。')
            nc = copy.deepcopy(lk_clip)
            nc['duration'] = round(lk_dur, 6)
            ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, look_i, look_i, [nc], fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'look={look_i}->obj={obj_i}|glance={glance_out:.3f}'
        else:
            return _no_change('baseline', '被看对象镜已紧接在看者镜之后且无眼神剪点微调。')
        change_summary = f'按视线匹配接剪：看者 clip[{look_i}] -> 对象 clip[{obj_i}]' + (f'（方向 {eye_dir}）' if eye_dir else '')

    elif intent in ('scale_progression', 'detail_first'):
        # detail_first also supports explicit detail_index + wide_index
        if intent == 'detail_first' and inputs.get('detail_index') is not None and inputs.get('wide_index') is not None:
            di = _int(inputs['detail_index'], 'inputs.detail_index', win_start_i, win_end_i)
            wi = _int(inputs['wide_index'], 'inputs.wide_index', win_start_i, win_end_i)
            if di == wi:
                return _no_change('needs_input', 'detail_index 与 wide_index 不能相同。')
            if di < wi:
                return _no_change('baseline', '特写镜头已在全貌镜头之前。')
            new_order = list(range(win_start_i, win_end_i + 1))
            new_order.remove(di)
            new_order.insert(new_order.index(wi), di)
            ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps)
            if not ok:
                return _no_change('needs_input', msg)
            res_win = info['win']
            proof_kv = f'order={info["order"]}|detail={di}->wide={wi}'
            change_summary = f'细节先行：将特写 clip[{di}] 置于全貌 clip[{wi}] 之前'
        else:
            ranks, err = _resolve_scale_map(main_clips, win_start_i, win_end_i, inputs)
            if err or not ranks:
                return _no_change('needs_input', err or '缺少景别标注。')
            orig = list(range(win_start_i, win_end_i + 1))
            # scale_progression: wide->close (descending rank 6..0); detail_first: close->wide (ascending 0..6)
            reverse_sort = (intent == 'scale_progression')
            new_order = sorted(orig, key=lambda i: (-ranks[i] if reverse_sort else ranks[i], i))
            ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps)
            if not ok:
                return _no_change('baseline' if '已经符合' in msg else 'needs_input', msg)
            res_win = info['win']
            proof_kv = f'order={info["order"]}|dir={"wide_to_close" if reverse_sort else "close_to_wide"}'
            change_summary = f'{"景别递进（宽->紧）" if reverse_sort else "细节先行（紧->宽）"}重排窗口：{new_order}'

    # ==================== 4. RHYTHM ====================
    elif intent == 'accelerating_cuts':
        k = win_end_i - win_start_i + 1
        if k < 3:
            return _no_change('needs_input', '渐进加速需要至少 3 镜窗口。')
        decay = _num(inputs.get('decay', fce.DEFAULTS['accel_decay']), 'inputs.decay', 0.50, 0.94)
        min_d = _num(inputs.get('min_dur_sec', fce.DEFAULTS['accel_min_dur_sec']), 'inputs.min_dur_sec', 0.25, 3.0)
        preserve = _bool(inputs['preserve_total'], 'inputs.preserve_total') if inputs.get('preserve_total') is not None else True
        old_durs = [float(main_clips[i]['duration']) for i in range(win_start_i, win_end_i + 1)]
        # Check if already strictly accelerating
        if all(old_durs[j + 1] <= old_durs[j] * (decay + 0.05) for j in range(k - 1)):
            return _no_change('baseline', '目标窗口镜长已呈渐进收紧状态，无需重复加速。')
        total_orig = sum(old_durs)
        weights = [decay ** j for j in range(k)]
        w_sum = sum(weights)
        raw_targets = [max(min_d, (total_orig * w / w_sum) if preserve else (old_durs[0] * w)) for w in weights]
        # Cap each by real available duration & enforce strict decreasing frames
        repl: list[dict[str, Any]] = []
        prev_f = 10**9
        min_f = max(2, _s2f(min_d, fps))
        for j, idx in enumerate(range(win_start_i, win_end_i + 1)):
            c = copy.deepcopy(main_clips[idx])
            avail = float(c['duration']) + (_tail_avail_sec(c, probes, video_only=False) or 0.0)
            tgt = min(raw_targets[j], avail)
            tf = _s2f(tgt, fps)
            if tf >= prev_f:
                tf = prev_f - max(1, round(fps * 0.08))
            if tf < min_f:
                return _no_change('needs_input', f'clip[{idx}] 源长或窗口时长不足以排出严格递减的加速序列（下限 {min_d:.2f}s）。')
            prev_f = tf
            c['duration'] = _f2s(tf, fps)
            repl.append(c)
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, repl, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'durs={",".join(f"{c["duration"]:.2f}" for c in repl)}'
        change_summary = f'渐进加速重塑 {k} 镜时长为 {[round(c["duration"], 2) for c in repl]}s'

    elif intent == 'burst_hold':
        k = win_end_i - win_start_i + 1
        if k < 3:
            return _no_change('needs_input', '快慢反差（急切后急停）需要至少 3 镜窗口。')
        burst_s = _num(inputs.get('burst_sec', fce.DEFAULTS['burst_sec']), 'inputs.burst_sec', 0.2, 1.0)
        hold_s = _num(inputs.get('hold_sec', fce.DEFAULTS['burst_hold_sec']), 'inputs.hold_sec', 1.0, 8.0)
        if hold_s < burst_s * 2.0:
            return _no_change('needs_input', '末镜急停时长必须至少达到急切短镜的 2 倍以上。')
        last_c = main_clips[win_end_i]
        last_avail = float(last_c['duration']) + (_tail_avail_sec(last_c, probes, video_only=False) or 0.0)
        if last_avail < hold_s - 0.01:
            return _no_change('needs_input', f'末镜 clip[{win_end_i}] 可用源长仅 {last_avail:.2f}s，无法撑起 {hold_s:.2f}s 急停停留。')
        old_burst_max = max(float(main_clips[i]['duration']) for i in range(win_start_i, win_end_i))
        if old_burst_max <= burst_s + 0.05 and float(last_c['duration']) >= hold_s - 0.05:
            return _no_change('baseline', '窗口已具备急切后急停反差，无需重复修改。')
        repl = []
        for idx in range(win_start_i, win_end_i):
            c = copy.deepcopy(main_clips[idx])
            avail = float(c['duration']) + (_tail_avail_sec(c, probes, video_only=False) or 0.0)
            c['duration'] = round(min(burst_s, avail), 6)
            repl.append(c)
        hl = copy.deepcopy(last_c)
        hl['duration'] = round(hold_s, 6)
        repl.append(hl)
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, repl, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'burst={burst_s:.2f}x{k-1}|hold={hold_s:.2f}'
        change_summary = f'快慢反差：前 {k-1} 镜急切 {burst_s:.2f}s 后，末镜 clip[{win_end_i}] 急停停留 {hold_s:.2f}s'

    elif intent in ('withhold_beat', 'accent_cut'):
        if clip_index >= n_main - 1:
            return _no_change('needs_input', f'{spec["name_zh"]} 需要相邻前后两镜切点。')
        cut_s = float(main_clips[clip_index + 1]['start'])
        a_idx_opt = _int(inputs['audio_index'], 'inputs.audio_index', 0, max(0, len(out_plan.get('audio') or []) - 1)) if inputs.get('audio_index') is not None else None
        if intent == 'withhold_beat':
            delay_s = _num(inputs.get('delay_sec', fce.DEFAULTS['withhold_delay_sec']), 'inputs.delay_sec', 0.1, 2.0)
            if inputs.get('beat_time') is not None:
                beat_t = _num(inputs['beat_time'], 'inputs.beat_time', 0.0, 86400.0)
            else:
                beats = _find_beat_times(out_plan, a_idx_opt)
                near = [b for b in beats if abs(b - cut_s) <= 0.6]
                if not near:
                    return _no_change('needs_input', '请提供预期拍点 beat_time 或带 audio[].beat_marks 的音轨。')
                beat_t = min(near, key=lambda b: abs(b - cut_s))
            target_cut = beat_t + delay_s
            delta_f = _s2f(target_cut, fps) - _s2f(cut_s, fps)
            if delta_f <= 0:
                return _no_change('baseline', '当前切点已经晚于预期拍点目标位置。')
        else:
            max_sh = _num(inputs.get('max_shift_sec', fce.DEFAULTS['accent_max_shift_sec']), 'inputs.max_shift_sec', 0.08, 2.5)
            if inputs.get('accent_time') is not None:
                target_cut = _num(inputs['accent_time'], 'inputs.accent_time', 0.0, 86400.0)
            else:
                beats = _find_beat_times(out_plan, a_idx_opt)
                near = [b for b in beats if abs(b - cut_s) <= max_sh]
                if not near:
                    return _no_change('needs_input', f'切点 {cut_s:.3f}s ±{max_sh:.2f}s 内未找到重音拍点，请提供 accent_time 或 audio[].beat_marks。')
                target_cut = min(near, key=lambda b: abs(b - cut_s))
            if abs(target_cut - cut_s) > max_sh + 1e-4:
                return _no_change('needs_input', f'目标重音 {target_cut:.3f}s 距切点超过 max_shift_sec={max_sh}s。')
            delta_f = _s2f(target_cut, fps) - _s2f(cut_s, fps)
            if delta_f == 0:
                return _no_change('baseline', '切点已精确落在目标重音帧上，无需滚动。')
        ok, msg, info = _apply_roll_cut(out_plan, probes, main_track, indexed_main, clip_index, delta_f, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'roll={info["old_cut"]:.3f}->{info["new_cut"]:.3f}|music_locked=1'
        change_summary = f'{spec["name_zh"]}：锁定音乐不动，将画面切点从 {info["old_cut"]:.3f}s 滚至 {info["new_cut"]:.3f}s'

    elif intent == 'jump_compress':
        t_info = _probe_for(target_clip, probes)
        if t_info.get('kind') != 'video':
            return _no_change('needs_input', '跳切压缩仅适用于动态视频镜头，不适用于静态图。')
        if inputs.get('cut_start') is None or inputs.get('cut_end') is None:
            return _no_change('needs_input', '跳切压缩需提供镜头本地待掐除区间 inputs.cut_start 与 inputs.cut_end。')
        c0 = _num(inputs['cut_start'], 'inputs.cut_start', 0.05, clip_dur - 0.1)
        c1 = _num(inputs['cut_end'], 'inputs.cut_end', c0 + 0.1, clip_dur - 0.05)
        min_d = float(fce.DEFAULTS['min_clip_sec'])
        if c0 < min_d or (clip_dur - c1) < min_d:
            return _no_change('needs_input', f'掐除 [{c0:.2f}, {c1:.2f}]s 后首尾保留段低于 {min_d:.2f}s 下限。')
        p1 = copy.deepcopy(target_clip)
        p2 = copy.deepcopy(target_clip)
        spd = float(target_clip.get('speed', 1.0))
        src0 = float(target_clip.get('source_in', 0.0))
        p1['duration'] = round(c0, 6)
        p2['source_in'] = round(core.us(src0 + c1 * spd) / 1_000_000, 6)
        p2['duration'] = round(clip_dur - c1, 6)
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, clip_index, clip_index, [p1, p2], fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'split={c0:.3f}..{c1:.3f}|s2={p2["source_in"]:.3f}'
        change_summary = f'同源跳切压缩 clip[{clip_index}]：掐除中段 [{c0:.2f}, {c1:.2f}]s，拆为两段不连续 source_in 紧邻片段'

    elif intent == 'long_take':
        k = win_end_i - win_start_i + 1
        if k < 2:
            return _no_change('needs_input', '还原连续长镜需要至少 2 段紧邻的同源片段。')
        base_c = main_clips[win_start_i]
        b_info = _probe_for(base_c, probes)
        if b_info.get('kind') != 'video':
            return _no_change('needs_input', '还原连续长镜仅适用于真实视频素材，严禁合并静图充数。')
        b_path = str(Path(base_c['path']).resolve()).casefold()
        b_spd = float(base_c.get('speed', 1.0))
        b_fit = base_c.get('fit', 'contain')
        prev_src_out = float(base_c.get('source_in', 0.0)) + float(base_c['duration']) * b_spd
        for idx in range(win_start_i + 1, win_end_i + 1):
            c = main_clips[idx]
            if str(Path(c['path']).resolve()).casefold() != b_path:
                return _no_change('hold', f'clip[{idx}] 与首段不是同一源文件，拒绝强合长镜。')
            if abs(float(c.get('speed', 1.0)) - b_spd) > 1e-4 or c.get('fit', 'contain') != b_fit:
                return _no_change('hold', f'clip[{idx}] 变速或构图适配与前段不一致，拒绝强合。')
            c_sin = float(c.get('source_in', 0.0))
            if c_sin < prev_src_out - 0.05:
                return _no_change('hold', f'clip[{idx}] source_in={c_sin:.3f}s 倒退于前段尾 {prev_src_out:.3f}s，非顺承单镜。')
            prev_src_out = c_sin + float(c['duration']) * b_spd
        merged_src_in = float(base_c.get('source_in', 0.0))
        merged_dur = (prev_src_out - merged_src_in) / b_spd
        if prev_src_out > float(b_info['duration']) - 0.01 or merged_dur <= 0:
            return _no_change('needs_input', '还原连续长镜超出源视频真实总长。')
        merged = copy.deepcopy(base_c)
        merged['duration'] = round(merged_dur, 6)
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, [merged], fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'merged={k}->1|src={merged_src_in:.3f}..{prev_src_out:.3f}'
        change_summary = f'将 {k} 段同源顺承片段还原为单段连续长镜（{merged_dur:.2f}s，零循环零冻帧）'

    # ==================== 5. AUDIOVISUAL (non-J/L) ====================
    elif intent == 'sound_bridge':
        if clip_index >= n_main - 1 or not _are_adjacent(main_clips, clip_index, clip_index + 1, fps):
            return _no_change('needs_input', '声音桥需要相邻两镜之间的真实切点（clip_index < 末镜）。')
        cut_t = float(main_clips[clip_index + 1]['start'])
        pre_s = _num(inputs.get('pre_sec', fce.DEFAULTS['audio_bridge_pre_sec']), 'inputs.pre_sec', 0.1, 4.0)
        post_s = _num(inputs.get('post_sec', fce.DEFAULTS['audio_bridge_post_sec']), 'inputs.post_sec', 0.1, 4.0)
        anchor_s = _num(inputs.get('anchor_source_sec', pre_s), 'inputs.anchor_source_sec', 0.0, 86400.0)
        new_start = round(cut_t - pre_s, 6)
        new_dur = round(pre_s + post_s, 6)
        if new_start < float(main_clips[clip_index]['start']) - 1e-4 or new_start + new_dur > float(main_clips[clip_index + 1]['start']) + float(main_clips[clip_index + 1]['duration']) + 1e-4:
            return _no_change('needs_input', '声音桥跨切区间超出前后两镜覆盖范围。')
        audios = out_plan.setdefault('audio', [])
        if inputs.get('sound_path') is not None:
            sp = core.local_media_path(str(inputs['sound_path']), base_dir, 'inputs.sound_path')
            s_info = core.probe(sp)
            if not s_info.get('has_audio'):
                return _no_change('needs_input', 'sound_path 无有效音频流。')
            trk = str(inputs.get('track') or 'sfx').strip().lower()
            if trk not in fce.INDEPENDENT_AUDIO_TRACKS:
                return _no_change('hold', f'声音桥轨道 {trk!r} 不在白名单独立音效/环境轨范围内。')
            s_in = round(anchor_s - pre_s, 6)
            if s_in < -1e-6 or s_in + new_dur > float(s_info['duration']) + 0.01:
                return _no_change('needs_input', '桥梁声源在锚点前后余量不足。')
            if any(str(a.get('track') or 'voice').lower() == trk and _overlaps(float(a['start']), float(a['start']) + float(a['duration']), new_start, new_start + new_dur, eps=1e-4) for a in audios):
                return _no_change('hold', f'目标独立轨 {trk!r} 在跨切时段已有音频重叠。')
            vol = _num(inputs.get('volume', 0.9), 'inputs.volume', 0.05, 2.0)
            a_new = {
                'path': sp, 'track': trk, 'start': max(0.0, new_start), 'duration': new_dur,
                'source_in': max(0.0, s_in), 'volume': vol,
                'fade_in': round(min(0.2, pre_s * 0.4), 3), 'fade_out': round(min(0.2, post_s * 0.4), 3),
            }
            audios.append(a_new)
            a_idx_used = len(audios) - 1
            if isinstance(out_plan.get('layer_order'), list) and trk not in out_plan['layer_order']:
                out_plan['layer_order'].append(trk)
        elif inputs.get('audio_index') is not None:
            a_idx_used = _int(inputs['audio_index'], 'inputs.audio_index', 0, max(0, len(audios) - 1))
            if not audios:
                return _no_change('needs_input', '原计划没有可用独立音轨。')
            a_cur = audios[a_idx_used]
            trk = str(a_cur.get('track') or 'voice').lower()
            if trk not in fce.INDEPENDENT_AUDIO_TRACKS or a_cur.get('keyframes') or a_cur.get('beat_marks'):
                return _no_change('hold', f'audio[{a_idx_used}] 位于非独立白名单轨 {trk!r} 或带关键帧/拍点，拒绝移动。')
            s_info = _probe_for(a_cur, probes)
            spd = float(a_cur.get('speed', 1.0))
            s_in = round(anchor_s - pre_s * spd, 6)
            if s_in < -1e-6 or s_in + new_dur * spd > float(s_info['duration']) + 0.01:
                return _no_change('needs_input', '选定音轨锚点前后源余量不足。')
            for j, other in enumerate(audios):
                if j != a_idx_used and str(other.get('track') or 'voice').lower() == trk:
                    if _overlaps(float(other['start']), float(other['start']) + float(other['duration']), new_start, new_start + new_dur, eps=1e-4):
                        return _no_change('hold', f'声音桥与同轨 audio[{j}] 重叠。')
            a_cur['start'] = max(0.0, new_start)
            a_cur['source_in'] = max(0.0, s_in)
            a_cur['duration'] = new_dur
            a_cur.setdefault('fade_in', round(min(0.2, pre_s * 0.4), 3))
            a_cur.setdefault('fade_out', round(min(0.2, post_s * 0.4), 3))
        else:
            return _no_change('needs_input', '声音桥需要提供独立桥梁声源 inputs.sound_path 或白名单 audio_index。')
        before_sig = f'audio_count={len(norm_plan.get("audio") or [])}|cut={cut_t:.3f}'
        res_win = [round(new_start, 4), round(new_start + new_dur, 4)]
        proof_kv = f'audio={a_idx_used}|cut={cut_t:.3f}|pre={pre_s:.2f}|post={post_s:.2f}'
        change_summary = f'搭建声音桥 audio[{a_idx_used}] 跨切点 {cut_t:.3f}s（前 {pre_s:.2f}s + 后 {post_s:.2f}s，源锚点 {anchor_s:.2f}s）'

    elif intent == 'sound_counterpoint':
        audios = out_plan.setdefault('audio', [])
        fade_s = _num(inputs.get('fade_sec', 0.2), 'inputs.fade_sec', 0.0, min(1.0, clip_dur * 0.4))
        vol = _num(inputs.get('volume', 0.85), 'inputs.volume', 0.05, 2.0)
        if inputs.get('sound_path') is not None:
            sp = core.local_media_path(str(inputs['sound_path']), base_dir, 'inputs.sound_path')
            s_info = core.probe(sp)
            if not s_info.get('has_audio'):
                return _no_change('needs_input', '反差声源 sound_path 无有效音频流。')
            trk = str(inputs.get('track') or 'ambient').strip().lower()
            if trk not in fce.INDEPENDENT_AUDIO_TRACKS:
                return _no_change('hold', f'声画对位仅限白名单独立轨，拒绝写入 {trk!r}。')
            s_in = _num(inputs.get('source_in', 0.0), 'inputs.source_in', 0.0, 86400.0)
            dur_use = min(clip_dur, float(s_info['duration']) - s_in - 0.02)
            if dur_use < 0.25:
                return _no_change('needs_input', '反差声源可用时长不足。')
            if any(str(a.get('track') or 'voice').lower() == trk and _overlaps(float(a['start']), float(a['start']) + float(a['duration']), clip_start, clip_start + dur_use, eps=1e-4) for a in audios):
                return _no_change('hold', f'独立轨 {trk!r} 在目标窗口已有音频重叠。')
            audios.append({
                'path': sp, 'track': trk, 'start': clip_start, 'duration': round(dur_use, 6),
                'source_in': round(s_in, 6), 'volume': vol, 'fade_in': round(fade_s, 3), 'fade_out': round(fade_s, 3),
            })
            a_idx_used = len(audios) - 1
            if isinstance(out_plan.get('layer_order'), list) and trk not in out_plan['layer_order']:
                out_plan['layer_order'].append(trk)
        elif inputs.get('audio_index') is not None:
            a_idx_used = _int(inputs['audio_index'], 'inputs.audio_index', 0, max(0, len(audios) - 1))
            if not audios:
                return _no_change('needs_input', '原计划无可用独立音轨。')
            a_cur = audios[a_idx_used]
            trk = str(a_cur.get('track') or 'voice').lower()
            if trk not in fce.INDEPENDENT_AUDIO_TRACKS or a_cur.get('keyframes') or a_cur.get('beat_marks'):
                return _no_change('hold', f'audio[{a_idx_used}] 位于受保护轨 {trk!r}，拒绝挪用做声画对位。')
            if abs(float(a_cur['start']) - clip_start) <= 0.03:
                return _no_change('baseline', f'audio[{a_idx_used}] 已对准目标画面起点，无需重复移动。')
            dur_use = min(float(a_cur['duration']), clip_dur)
            for j, other in enumerate(audios):
                if j != a_idx_used and str(other.get('track') or 'voice').lower() == trk:
                    if _overlaps(float(other['start']), float(other['start']) + float(other['duration']), clip_start, clip_start + dur_use, eps=1e-4):
                        return _no_change('hold', f'移动后将与同轨 audio[{j}] 重叠。')
            a_cur['start'] = clip_start
            a_cur['duration'] = round(dur_use, 6)
            a_cur['volume'] = vol
        else:
            return _no_change('needs_input', '声画对位必须显式提供已确认反差的 sound_path 或独立 audio_index（绝不猜语义）。')
        before_sig = f'audio_count={len(norm_plan.get("audio") or [])}|clip={clip_index}'
        res_win = [clip_start, round(clip_start + float(audios[a_idx_used]['duration']), 4)]
        proof_kv = f'audio={a_idx_used}|track={audios[a_idx_used]["track"]}|start={clip_start:.3f}'
        change_summary = f'将已确认反差声源 audio[{a_idx_used}] 对位并置到 clip[{clip_index}] 画面窗 [{res_win[0]:.2f}, {res_win[1]:.2f}]s'

    elif intent == 'sound_drop':
        audios = out_plan.get('audio') or []
        if inputs.get('audio_index') is not None:
            a_idx = _int(inputs['audio_index'], 'inputs.audio_index', 0, max(0, len(audios) - 1))
            if not audios:
                return _no_change('needs_input', '计划无可用独立非对白音轨。')
        else:
            cands = [
                i for i, a in enumerate(audios)
                if str(a.get('track') or 'voice').lower() in (fce.MUSIC_AUDIO_TRACKS | fce.INDEPENDENT_AUDIO_TRACKS)
            ]
            if len(cands) != 1:
                return _no_change('needs_input', '请通过 audio_index 明确指定要做落点短抽声的非对白音轨（绝不碰 voice 轨）。')
            a_idx = cands[0]
        a_item = audios[a_idx]
        trk = str(a_item.get('track') or 'voice').lower()
        if trk in fce.PROTECTED_AUDIO_TRACKS or trk not in (fce.MUSIC_AUDIO_TRACKS | fce.INDEPENDENT_AUDIO_TRACKS):
            return _no_change('hold', f'audio[{a_idx}] 位于受保护轨 {trk!r}，落点短抽声禁止触碰对白/未知轨。')
        drop_t = _num(inputs.get('drop_time', clip_start), 'inputs.drop_time', 0.0, 86400.0)
        drop_s = _num(inputs.get('drop_sec', fce.DEFAULTS['sound_drop_sec']), 'inputs.drop_sec', 0.2, 3.0)
        duck_db = _num(inputs.get('duck_db', fce.DEFAULTS['sound_drop_duck_db']), 'inputs.duck_db', -36.0, -12.0)
        old_kf = copy.deepcopy(a_item.get('keyframes'))
        changed = editorial_ops._merge_gain_window_keyframes(a_item, drop_t, drop_t + drop_s, duck_db, attack=0.02, release=0.06)
        if not changed or a_item.get('keyframes') == old_kf:
            return _no_change('needs_input', f'audio[{a_idx}] 未覆盖落点后抽声窗 [{drop_t:.3f}, {drop_t + drop_s:.3f}]s。')
        before_sig = f'audio[{a_idx}]({trk}):kf={len(old_kf or [])}'
        res_win = [round(drop_t, 4), round(drop_t + drop_s, 4)]
        proof_kv = f'audio={a_idx}|track={trk}|drop={drop_t:.3f}+{drop_s:.2f}|duck={duck_db:.1f}dB'
        change_summary = f'在落点 {drop_t:.3f}s 后对 {trk} 轨 audio[{a_idx}] 短抽声 {drop_s:.2f}s ({duck_db:.1f}dB) 再平滑回升'

    elif intent == 'roomtone_fill':
        audios = out_plan.get('audio') or []
        amb_idxs = [
            i for i, a in enumerate(audios)
            if str(a.get('track') or 'voice').lower() in fce.INDEPENDENT_AUDIO_TRACKS
            and not a.get('keyframes') and not a.get('beat_marks')
        ]
        if not amb_idxs:
            return _no_change('needs_input', '原计划没有白名单独立环境/底噪轨，拒绝拉伸对白冒充底噪。')
        if inputs.get('audio_index') is not None:
            a_idx = _int(inputs['audio_index'], 'inputs.audio_index', 0, len(audios) - 1)
            if a_idx not in amb_idxs:
                return _no_change('hold', f'audio[{a_idx}] 不是可安全的独立环境底噪轨。')
        else:
            # Find first ambient clip followed by a genuine gap on the same track
            a_idx = -1
            for cand_i in amb_idxs:
                trk_c = str(audios[cand_i].get('track')).lower()
                c_end = float(audios[cand_i]['start']) + float(audios[cand_i]['duration'])
                same_trk_after = sorted(
                    [float(audios[j]['start']) for j in amb_idxs if j != cand_i and str(audios[j].get('track')).lower() == trk_c and float(audios[j]['start']) > c_end + 0.04]
                )
                if same_trk_after:
                    a_idx = cand_i
                    break
            if a_idx < 0:
                if len(amb_idxs) == 1:
                    a_idx = amb_idxs[0]
                else:
                    return _no_change('needs_input', '未检出明确同轨底噪断口，请指定 audio_index 与 gap_end_sec。')
        a_cur = audios[a_idx]
        trk = str(a_cur.get('track')).lower()
        cur_s = float(a_cur['start'])
        cur_dur = float(a_cur['duration'])
        cur_end = round(cur_s + cur_dur, 6)
        next_same = sorted(
            [(j, float(audios[j]['start'])) for j in range(len(audios)) if j != a_idx and str(audios[j].get('track') or 'voice').lower() == trk and float(audios[j]['start']) >= cur_end - 0.02],
            key=lambda p: p[1],
        )
        if inputs.get('gap_end_sec') is not None:
            target_end = _num(inputs['gap_end_sec'], 'inputs.gap_end_sec', cur_end + 0.05, 86400.0)
        elif next_same and next_same[0][1] > cur_end + 0.04:
            target_end = next_same[0][1]
        else:
            tl_end = max(float(c['start']) + float(c['duration']) for c in main_clips)
            if tl_end > cur_end + 0.04:
                target_end = tl_end
            else:
                return _no_change('baseline', '独立环境底噪轨已覆盖到末尾且无明显断口。')
        if next_same and target_end > next_same[0][1] + 1e-4:
            return _no_change('hold', f'目标填补尾点 {target_end:.3f}s 会与同轨后续 audio[{next_same[0][0]}] 重叠。')

        # Prefer real source tail of a_cur; else borrow real source head of next_same[0] (never loop!)
        gap_len = round(target_end - cur_end, 6)
        a_info = _probe_for(a_cur, probes)
        spd = float(a_cur.get('speed', 1.0))
        s_in = float(a_cur.get('source_in', 0.0))
        if s_in + (cur_dur + gap_len) * spd <= float(a_info['duration']) - 0.01:
            a_cur['duration'] = round(cur_dur + gap_len, 6)
            proof_kv = f'audio={a_idx}|fill_tail={cur_end:.3f}->{target_end:.3f}'
            change_summary = f'利用同空间底噪 audio[{a_idx}] 真实源尾填平断口 [{cur_end:.3f}, {target_end:.3f}]s'
        elif next_same and abs(next_same[0][1] - target_end) <= 0.04:
            nj = next_same[0][0]
            na = audios[nj]
            nspd = float(na.get('speed', 1.0))
            nsin = float(na.get('source_in', 0.0))
            if nsin >= gap_len * nspd + 0.01:
                na['start'] = cur_end
                na['source_in'] = round(nsin - gap_len * nspd, 6)
                na['duration'] = round(float(na['duration']) + gap_len, 6)
                proof_kv = f'audio={nj}|fill_head={cur_end:.3f}->{target_end:.3f}'
                change_summary = f'回拉后续同空间底噪 audio[{nj}] 真实源头填平断口 [{cur_end:.3f}, {target_end:.3f}]s'
            else:
                return _no_change('needs_input', f'断口两侧底噪均无足够真实源余量（需 {gap_len:.2f}s），严禁硬循环短音频或拉伸对白。')
        else:
            return _no_change('needs_input', f'audio[{a_idx}] 剩余真实源尾不足以填补 {gap_len:.2f}s 断口，严禁硬循环。')
        before_sig = f'audio[{a_idx}]:end={cur_end:.3f}'
        res_win = [round(cur_end, 4), round(target_end, 4)]

    # ==================== 6. INFORMATION ====================
    elif intent == 'broll_evidence':
        if inputs.get('broll_path') is None:
            return _no_change('needs_input', 'B-roll 叠证必须通过 inputs.broll_path 提供真实本地证据素材路径。')
        bp = core.local_media_path(str(inputs['broll_path']), base_dir, 'inputs.broll_path')
        b_info = core.probe(bp)
        if b_info.get('kind') not in ('video', 'image'):
            return _no_change('needs_input', 'broll_path 必须是有效本地视频或图片。')
        b_start = _num(inputs.get('start', clip_start), 'inputs.start', 0.0, 86400.0)
        b_dur = _num(inputs.get('duration', min(clip_dur, float(b_info.get('duration') or clip_dur))), 'inputs.duration', 0.25, 3600.0)
        b_sin = _num(inputs.get('source_in', 0.0), 'inputs.source_in', 0.0, 86400.0)
        if b_start < clip_start - 0.02 or b_start + b_dur > clip_end + 0.02:
            return _no_change('needs_input', f'B-roll 时段 [{b_start:.3f}, {b_start + b_dur:.3f}]s 超出目标讲话镜 [{clip_start:.3f}, {clip_end:.3f}]s。')
        if b_info.get('kind') == 'video' and b_sin + b_dur > float(b_info['duration']) - 0.01:
            return _no_change('needs_input', 'B-roll 证据视频源长不足。')
        b_trk = str(inputs.get('track') or 'broll').strip() or 'broll'
        if b_trk == main_track:
            return _no_change('hold', 'B-roll 必须置于独立上层补镜轨，禁止覆盖主轨。')
        idx_t = 1
        while any(
            str(c.get('track') or 'video') == b_trk and _overlaps(float(c['start']), float(c['start']) + float(c['duration']), b_start, b_start + b_dur, eps=1e-4)
            for c in (out_plan.get('clips') or [])
        ):
            if inputs.get('track'):
                return _no_change('hold', f'指定补镜轨 {b_trk!r} 在该时段已有片段重叠。')
            b_trk = f'broll_try_{idx_t}'
            idx_t += 1
        s_sec, d_sec = _span_s(_s2f(b_start, fps), _s2f(b_start + b_dur, fps), fps)
        b_clip = {
            'path': bp, 'start': s_sec, 'duration': d_sec, 'source_in': round(b_sin, 6),
            'speed': 1.0, 'volume': 0.0, 'track': b_trk, 'fit': 'cover',
            'reason': 'B-roll 可见证据叠证（静音保原声）',
        }
        out_plan['clips'].append(b_clip)
        _insert_track_between(out_plan, b_trk, main_track)
        before_sig = f'clips={len(norm_plan.get("clips") or [])}|track_none'
        res_win = [round(s_sec, 4), round(s_sec + d_sec, 4)]
        proof_kv = f'broll_track={b_trk}|win={s_sec:.3f}-{s_sec+d_sec:.3f}|vol=0'
        change_summary = f'在主轨上方、字幕下方新增静音 B-roll 证据轨 {b_trk!r}（[{s_sec:.2f}, {s_sec+d_sec:.2f}]s），底层对白与字幕完整保留'

    elif intent == 'multicam_cut':
        sw_s = _num(inputs.get('switch_start', clip_start + clip_dur * 0.25), 'inputs.switch_start', clip_start, clip_end - 0.1)
        sw_e = _num(inputs.get('switch_end', min(clip_end, sw_s + max(0.5, clip_dur * 0.5))), 'inputs.switch_end', sw_s + 0.2, clip_end)
        f_sw0, f_sw1 = _s2f(sw_s, fps), _s2f(sw_e, fps)
        s_sec, d_sec = _span_s(f_sw0, f_sw1, fps)
        alt_path = None
        alt_src_in = None
        alt_cam_id = str(inputs.get('camera_id') or 'cam_b').strip()

        if inputs.get('alt_camera_path') is not None:
            alt_path = core.local_media_path(str(inputs['alt_camera_path']), base_dir, 'inputs.alt_camera_path')
            if inputs.get('sync_offset_sec') is not None:
                offset_s = _num(inputs['sync_offset_sec'], 'inputs.sync_offset_sec', -3600.0, 3600.0)
            elif inputs.get('sync_json') is not None:
                sj_p = core.local_media_path(str(inputs['sync_json']), base_dir, 'inputs.sync_json')
                sj = core.read_json(sj_p)
                cam_rows = [r for r in (sj.get('cameras') or []) if isinstance(r, dict) and str(Path(r.get('path', '')).resolve()).casefold() == str(Path(alt_path).resolve()).casefold()]
                if not cam_rows or cam_rows[0].get('offset_sec') is None:
                    return _no_change('needs_input', 'sync_json 中未找到 alt_camera_path 对应的已测偏移 offset_sec。')
                offset_s = float(cam_rows[0]['offset_sec'])
            else:
                return _no_change('needs_input', '多机位切换必须提供已测 sync_offset_sec 或 sync_json（严禁凭文件名猜测同步）。')
            rel_t = (s_sec - clip_start) * float(target_clip.get('speed', 1.0))
            alt_src_in = float(target_clip.get('source_in', 0.0)) + rel_t + offset_s
        else:
            # Look for an existing synced alternate camera clip on another track with different editorial.camera_id
            cur_cam = str((target_clip.get('editorial') or {}).get('camera_id') or '')
            cands = [
                c for c in (out_plan.get('clips') or [])
                if str(c.get('track') or 'video') != main_track
                and isinstance(c.get('editorial'), dict) and c['editorial'].get('camera_id')
                and str(c['editorial']['camera_id']) != cur_cam
                and (not inputs.get('camera_id') or str(c['editorial']['camera_id']) == alt_cam_id)
                and float(c['start']) <= s_sec + 0.02 and float(c['start']) + float(c['duration']) >= s_sec + d_sec - 0.02
            ]
            if len(cands) != 1:
                return _no_change('needs_input', '未找到覆盖目标时段的唯一已同步备机位（不同 editorial.camera_id），请提供 alt_camera_path + sync_offset_sec/sync_json。')
            ac = cands[0]
            alt_path = ac['path']
            alt_cam_id = str(ac['editorial']['camera_id'])
            alt_src_in = float(ac.get('source_in', 0.0)) + (s_sec - float(ac['start'])) * float(ac.get('speed', 1.0))

        a_info = _probe_for({'path': alt_path}, probes)
        if a_info.get('kind') != 'video' or alt_src_in is None or alt_src_in < -1e-6 or alt_src_in + d_sec > float(a_info['duration']) - 0.01:
            return _no_change('needs_input', f'同步备机位源范围 [{alt_src_in or 0:.3f}, {(alt_src_in or 0) + d_sec:.3f}]s 超出可用长度。')
        mc_trk = 'cam_switch'
        idx_t = 1
        while any(
            str(c.get('track') or 'video') == mc_trk and _overlaps(float(c['start']), float(c['start']) + float(c['duration']), s_sec, s_sec + d_sec, eps=1e-4)
            for c in (out_plan.get('clips') or [])
        ):
            mc_trk = f'cam_switch_{idx_t}'
            idx_t += 1
        out_plan['clips'].append({
            'path': alt_path, 'start': s_sec, 'duration': d_sec,
            'source_in': max(0.0, core.us(alt_src_in) / 1_000_000),
            'speed': 1.0, 'volume': 0.0, 'track': mc_trk, 'fit': target_clip.get('fit', 'contain'),
            'editorial': {'camera_id': alt_cam_id},
        })
        _insert_track_between(out_plan, mc_trk, main_track)
        before_sig = f'clips={len(norm_plan.get("clips") or [])}|cam_single'
        res_win = [round(s_sec, 4), round(s_sec + d_sec, 4)]
        proof_kv = f'cam={alt_cam_id}|track={mc_trk}|src_in={alt_src_in:.3f}|master_audio_locked=1'
        change_summary = f'锁定主声不中断，在 [{s_sec:.2f}, {s_sec+d_sec:.2f}]s 切换至已同步备机位 {alt_cam_id}（{mc_trk}）'

    elif intent == 'comparison_cut':
        if inputs.get('clip_a_index') is not None and inputs.get('clip_b_index') is not None:
            ia = _int(inputs['clip_a_index'], 'inputs.clip_a_index', win_start_i, win_end_i)
            ib = _int(inputs['clip_b_index'], 'inputs.clip_b_index', win_start_i, win_end_i)
        else:
            # Find pair with matching editorial.state_group
            sg_map: dict[str, list[int]] = {}
            for i in range(win_start_i, win_end_i + 1):
                sg = str((main_clips[i].get('editorial') or {}).get('state_group') or '').strip()
                if sg:
                    sg_map.setdefault(sg, []).append(i)
            pairs = [v for v in sg_map.values() if len(v) == 2]
            if len(pairs) != 1:
                return _no_change('needs_input', '对比展示需提供明确配对的两镜（同 editorial.state_group 或 inputs.clip_a_index/clip_b_index）。')
            ia, ib = pairs[0][0], pairs[0][1]
        if ia == ib:
            return _no_change('needs_input', 'clip_a_index 与 clip_b_index 不能相同。')
        if ia > ib:
            ia, ib = ib, ia
        ca, cb = copy.deepcopy(main_clips[ia]), copy.deepcopy(main_clips[ib])
        avail_a = float(ca['duration']) + (_tail_avail_sec(ca, probes, video_only=False) or 0.0)
        avail_b = float(cb['duration']) + (_tail_avail_sec(cb, probes, video_only=False) or 0.0)
        default_cmp = min(float(ca['duration']), float(cb['duration']))
        cmp_s = _num(inputs.get('compare_sec', default_cmp), 'inputs.compare_sec', float(fce.DEFAULTS['min_clip_sec']), min(avail_a, avail_b))
        already_adj = (ib == ia + 1)
        already_eq = abs(float(ca['duration']) - cmp_s) * fps < 0.5 and abs(float(cb['duration']) - cmp_s) * fps < 0.5 and ca.get('fit') == cb.get('fit')
        if already_adj and already_eq:
            return _no_change('baseline', '对比两镜已紧邻且时长与构图尺度一致，无需重复调整。')
        ca['duration'] = round(cmp_s, 6)
        cb['duration'] = round(cmp_s, 6)
        cb['fit'] = ca.get('fit', 'contain')
        # Place [ca, cb] followed by any intervening clips originally between ia and ib
        repl = [ca, cb] + [copy.deepcopy(main_clips[m]) for m in range(ia + 1, ib)]
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, ia, ib, repl, fps)
        if not ok:
            return _no_change('needs_input', msg)
        before_sig = _plan_sig(main_clips, ia, ib)
        win_start_i, win_end_i = ia, ib
        res_win = info['win']
        target_res_idx = ia
        proof_kv = f'pair={ia},{ib}|eq_dur={cmp_s:.3f}|fit={cb["fit"]}'
        change_summary = f'将对比两镜 clip[{ia}] 与 clip[{ib}] 紧邻并排并统一可比时长 {cmp_s:.2f}s（零虚构贴标）'

    elif intent == 'progressive_info':
        min_read = _num(inputs.get('min_read_sec', fce.DEFAULTS['progressive_min_read_sec']), 'inputs.min_read_sec', 0.6, 8.0)
        stage_rank_map = {'question': 0, 'hook': 0, 'prep': 0, 'evidence': 1, 'info': 1, 'demo': 2, 'action': 2, 'conclusion': 3, 'finale': 3, 'reaction': 3}
        ranks: dict[int, int] = {}
        high_set: set[int] = set()
        raw_sm = inputs.get('stage_map')
        if raw_sm is not None:
            if not isinstance(raw_sm, dict):
                raise ValueError('inputs.stage_map must be an object mapping index -> question|evidence|demo|conclusion')
            for k, v in raw_sm.items():
                ki = int(k)
                sv = str(v or '').strip().lower()
                if sv not in stage_rank_map:
                    raise ValueError(f'Invalid stage_map[{ki}]={v!r}')
                ranks[ki] = stage_rank_map[sv]
                if sv in ('evidence', 'info', 'conclusion'):
                    high_set.add(ki)
        for i in range(win_start_i, win_end_i + 1):
            ed = main_clips[i].get('editorial') or {}
            if i not in ranks:
                role = str(ed.get('role') or '').lower()
                iw = str(ed.get('info_weight') or '').lower()
                if role in stage_rank_map:
                    ranks[i] = stage_rank_map[role]
                elif iw in ('low', 'medium', 'high'):
                    ranks[i] = {'low': 0, 'medium': 1, 'high': 2}[iw]
            if str(ed.get('info_weight') or '').lower() == 'high' or str(ed.get('role') or '').lower() in ('info', 'finale'):
                high_set.add(i)
        missing = [i for i in range(win_start_i, win_end_i + 1) if i not in ranks]
        if missing:
            return _no_change('needs_input', f'镜头 {missing} 缺少信息层级（editorial.role/info_weight 或 inputs.stage_map）。')
        orig = list(range(win_start_i, win_end_i + 1))
        new_order = sorted(orig, key=lambda i: (ranks[i], i))
        repl: list[dict[str, Any]] = []
        extended_any = False
        for i in new_order:
            c = copy.deepcopy(main_clips[i])
            if i in high_set and float(c['duration']) < min_read - 0.05:
                tail = _tail_avail_sec(c, probes, video_only=False) or 0.0
                if float(c['duration']) + tail >= min_read - 0.01:
                    c['duration'] = round(min_read, 6)
                    extended_any = True
            repl.append(c)
        if new_order == orig and not extended_any:
            return _no_change('baseline', '窗口已按问题->证据->结论递进且核心信息认读时长充足。')
        if not extended_any:
            ok, msg, info = _apply_reorder_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, new_order, fps)
        else:
            ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, repl, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'order={",".join(map(str, new_order))}|ext={int(extended_any)}'
        change_summary = f'按信息递进重排窗口 {new_order}' + ('并扩展核心信息认读时长' if extended_any else '')

    elif intent == 'prune_redundancy':
        if inputs.get('remove_indices') is not None:
            rem = sorted(_index_list(inputs['remove_indices'], 'inputs.remove_indices', n_main, min_len=1))
            if rem[0] < win_start_i or rem[-1] > win_end_i:
                return _no_change('needs_input', 'remove_indices 必须位于目标窗口内。')
        else:
            rem = [
                i for i in range(win_start_i + 1, win_end_i)
                if str((main_clips[i].get('editorial') or {}).get('role') or '').lower() in ('transit', 'prep')
                or str((main_clips[i].get('editorial') or {}).get('info_weight') or '').lower() == 'low'
            ]
        if not rem:
            return _no_change('needs_input', '未检出明确可删的低信息中间冗余镜（editorial.role=transit/prep 或 info_weight=low 或 inputs.remove_indices）。')
        # Protect window endpoints, causal anchors, and clips with active original audio
        for ri in rem:
            if ri == win_start_i or ri == win_end_i:
                return _no_change('hold', f'clip[{ri}] 为窗口起止端点镜，冗余删减不删除头尾锚点。')
            ed = main_clips[ri].get('editorial') or {}
            if str(ed.get('info_weight') or '').lower() == 'high' or str(ed.get('role') or '').lower() in ('reaction', 'finale', 'hook'):
                return _no_change('hold', f'clip[{ri}] 属高信息或关键因果/反应锚点，拒绝删除。')
            ri_info = _probe_for(main_clips[ri], probes)
            if ri_info.get('has_audio') and float(main_clips[ri].get('volume', 0.0)) > 0.0:
                return _no_change('hold', f'clip[{ri}] 含有效同期原声，拒绝作为静默冗余过场直接删除。')
        kept_ids = [i for i in range(win_start_i, win_end_i + 1) if i not in set(rem)]
        if not kept_ids:
            return _no_change('hold', '禁止删光窗口内所有镜头。')
        # Compute per-surviving-clip shifts
        surv_shift: dict[int, float] = {}
        removed_so_far = 0.0
        for i in range(win_start_i, win_end_i + 1):
            if i in rem:
                removed_so_far += float(main_clips[i]['duration'])
            else:
                surv_shift[i] = -removed_so_far
        repl = [copy.deepcopy(main_clips[i]) for i in kept_ids]
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, win_start_i, win_end_i, repl, fps, surviving_shift_map=surv_shift)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'pruned={",".join(map(str, rem))}|kept={len(kept_ids)}'
        change_summary = f'剔除低信息冗余镜 {rem}，保留关键因果骨架 {kept_ids}'

    elif intent == 'clean_dialogue_trim':
        import auto_cut
        t_info = _probe_for(target_clip, probes)
        if t_info.get('kind') != 'video' or not t_info.get('has_audio') or float(target_clip.get('volume', 0.0)) <= 0.0:
            return _no_change('needs_input', '对白气口精简需要带有效同期原声的视频片段。')
        th_db = _num(inputs.get('threshold_db', fce.DEFAULTS['dialogue_threshold_db']), 'inputs.threshold_db', -60.0, -10.0)
        min_sil = _num(inputs.get('min_silence_sec', fce.DEFAULTS['dialogue_min_silence_sec']), 'inputs.min_silence_sec', 0.25, 3.0)
        pad_s = _num(inputs.get('pad_sec', fce.DEFAULTS['dialogue_breath_pad_sec']), 'inputs.pad_sec', 0.06, 0.25)

        src_in = float(target_clip.get('source_in', 0.0))
        spd = float(target_clip.get('speed', 1.0))
        if abs(spd - 1.0) > 1e-4:
            return _no_change('hold', '目标对白片段含变速，拒绝自动静音裁剪。')
        src_out = src_in + clip_dur
        raw_spans = auto_cut.detect_speech_ffmpeg(
            target_clip['path'], float(t_info['duration']), threshold_db=th_db, min_silence=min_sil,
        )
        # Keep ALL positive speech spans (never drop short utterances!) and excise ONLY internal long silence gaps
        # with >= pad_s breath margin and inward frame-grid rounding to strictly protect speech edges.
        speech: list[tuple[float, float]] = []
        for s0, s1 in sorted(raw_spans):
            a, b = max(src_in, float(s0)), min(src_out, float(s1))
            if b > a + 0.01:
                if speech and a <= speech[-1][1] + 0.02:
                    speech[-1] = (speech[-1][0], max(speech[-1][1], b))
                else:
                    speech.append((a, b))
        if len(speech) < 2:
            return _no_change('baseline', 'FFmpeg silencedetect 在目标对白段内未检出可安全裁剪的句中长停顿，保持原段不动。')

        cut_gaps: list[tuple[float, float]] = []
        min_gap_needed = max(min_sil, 2.0 * pad_s + max(0.15, 2.0 / fps))
        for (_, sp_end), (nxt_start, _) in zip(speech, speech[1:]):
            if (nxt_start - sp_end) < min_gap_needed:
                continue
            # Round strictly INWARD into silence so voice onset/release is never clipped
            cut_a = math.ceil((sp_end + pad_s) * fps) / fps
            cut_b = math.floor((nxt_start - pad_s) * fps) / fps
            if cut_b - cut_a >= max(0.15, 2.0 / fps):
                cut_gaps.append((cut_a, cut_b))
        if not cut_gaps:
            return _no_change('baseline', '实测句中停顿不足以在保住双侧呼吸气口的前提下裁剪，保持原段不动。')

        # Build kept source segments preserving exact outer [src_in, src_out] boundaries
        kept_segs: list[tuple[float, float]] = []
        cur_pos = src_in
        min_seg = float(fce.DEFAULTS['min_clip_sec'])
        for g0, g1 in cut_gaps:
            if (g0 - cur_pos) >= min_seg and (src_out - g1) >= min_seg:
                kept_segs.append((cur_pos, g0))
                cur_pos = g1
        kept_segs.append((cur_pos, src_out))
        if len(kept_segs) < 2:
            return _no_change('baseline', '裁剪后无法保证各段达到最短安全时长，保持原段不动。')

        kept_total = sum(b - a for a, b in kept_segs)
        if clip_dur - kept_total < 0.20:
            return _no_change('baseline', '实测可删静音过短（<0.20s），为保语流自然保持原段不动。')
        repl = []
        for s0, s1 in kept_segs:
            seg = copy.deepcopy(target_clip)
            seg['source_in'] = round(core.us(s0) / 1_000_000, 6)
            seg['duration'] = round(s1 - s0, 6)
            repl.append(seg)
        ok, msg, info = _apply_ripple_window(out_plan, main_track, indexed_main, clip_index, clip_index, repl, fps)
        if not ok:
            return _no_change('needs_input', msg)
        res_win = info['win']
        proof_kv = f'segs={len(repl)}|saved={clip_dur - kept_total:.3f}s|pad={pad_s:.2f}s'
        change_summary = f'按 FFmpeg 实测静音剔除句中无效长停顿（共省 {clip_dur - kept_total:.2f}s，拆为 {len(repl)} 段并双侧留 {pad_s:.2f}s 自然气口，零特效）'

    else:
        return _no_change('hold', f'未实现的 FC 执行分支：{intent}')

    # Validate structural normalization first (without notes), then bind real deterministic structural digest & JSON proof
    base_file_sha = hashlib.sha256(src_plan_path.read_bytes()).hexdigest()
    base_struct = edit_review.plan_structure_digest(norm_plan, plan_dir=src_plan_path.parent)['sha256']

    tmp_val = None
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', suffix='.json', dir=out_path.parent, delete=False) as fh:
            tmp_val = Path(fh.name)
            json.dump(out_plan, fh, ensure_ascii=False, indent=2)
        norm_cand, _, _ = core.validate_plan(tmp_val)
    finally:
        if tmp_val is not None:
            tmp_val.unlink(missing_ok=True)

    after_struct = edit_review.plan_structure_digest(norm_cand, plan_dir=out_path.parent)['sha256']
    if base_struct == after_struct:
        return _no_change('baseline', '候选计划有效时间轴结构与基准完全一致，拒绝写伪标签。')

    _, new_indexed_main = _ordered_main(norm_cand)
    new_main_clips = [c for _, c in new_indexed_main]
    t_res_i = max(0, min(target_res_idx, len(new_main_clips) - 1))
    after_sig = _plan_sig(new_main_clips, t_res_i, min(len(new_main_clips) - 1, t_res_i + max(0, win_end_i - win_start_i)))
    if intent in ('pre_climax_pause', 'sound_drop'):
        a_u = norm_cand['audio'][a_idx]
        after_sig = f'audio[{a_idx}]({a_u.get("track")}):kf={len(a_u.get("keyframes") or [])}'
    elif intent in ('sound_bridge', 'sound_counterpoint', 'roomtone_fill', 'broll_evidence', 'multicam_cut'):
        after_sig = proof_kv

    proof_dict: dict[str, Any] = {'op': op_kind}
    for kv in proof_kv.split('|'):
        if '=' in kv:
            pk, pv = kv.split('=', 1)
            pk = pk.strip()
            pv_s = pv.strip().replace('|', '/')
            if pk in ('audio', 'result', 'trigger', 'open', 'cb', 'segs', 'df'):
                try:
                    proof_dict[pk] = int(pv_s)
                    continue
                except ValueError:
                    pass
            proof_dict[pk] = pv_s
    if intent == 'broll_evidence' and 'broll_track' in proof_dict and 'track' not in proof_dict:
        proof_dict['track'] = proof_dict['broll_track']
    proof_json = json.dumps(proof_dict, sort_keys=True, separators=(',', ':'), ensure_ascii=True)

    t_plan_i = new_indexed_main[t_res_i][0]
    t_clip = norm_cand['clips'][t_plan_i]
    t_clip.setdefault('notes', [])
    if f'edit_intent = {intent}' not in t_clip['notes']:
        t_clip['notes'].append(f'edit_intent = {intent}')
    t_clip['notes'].append(
        f'try_edit_meta = fc_timeline|intent={intent}|fc_recipe={spec["fc_recipe"]}|op={op_kind}'
        f'|clip={t_res_i}|base_name={base_name}|base_file_sha={base_file_sha}'
        f'|base_struct={base_struct}|after_struct={after_struct}'
        f'|win={res_win[0]:.3f}-{res_win[1]:.3f}|proof={proof_json}'
    )

    out_saved, _, warnings = save_validated_plan_exclusive(norm_cand, out_path)
    return {
        'status': 'passed',
        'action': 'try-edit',
        'mode': 'fc_editorial',
        'intent': intent,
        'fc_recipe': spec['fc_recipe'],
        'family': spec['family'],
        'clip_index': clip_index,
        'window': res_win,
        'change': change_summary,
        'before': before_sig,
        'after': after_sig,
        'base_struct': base_struct,
        'after_struct': after_struct,
        'proof': proof_dict,
        'decision': chosen_decision,
        'verify': list(spec.get('verify') or ()),
        'fallback': spec.get('fallback'),
        'plan': str(out_saved),
        'warnings': warnings,
        'output_written': True,
    }
