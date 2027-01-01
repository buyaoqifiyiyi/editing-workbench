"""Deterministic editorial thinking & assembly ops: match-cut alignment, multicam sync/switch, pause injection, and pacing reshapers."""
import argparse
import copy
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

import runtime_core as core

SCALE_ORDER = {'ECU': 0, 'CU': 1, 'MCU': 2, 'MS': 3, 'FS': 4, 'WS': 5, 'EWS': 6}
PAUSE_DEFAULTS = {
    'section_divider': (3.0, -36.0),
    'punchline': (2.8, -36.0),
    'pre_climax': (5.0, -36.0),
    'micro_breather': (2.0, -4.5),
    'sfx_masked_stop': (2.8, -36.0),
    'audio_vacuum': (0.7, -24.0),
}


def _db_to_lin(db):
    return float(10.0 ** (float(db) / 20.0))


def _decode_rgb_window(media_path, center_s, half_span_s, fps, width=160, height=90):
    """Decode bounded RGB frames around center_s at fps into (N, H, W, 3) array and timestamps."""
    info = core.probe(media_path)
    if not info.get('has_video'):
        raise ValueError(f'Clip has no video stream: {media_path}')
    dur = max(0.05, float(info.get('duration') or 1.0))
    win_start = max(0.0, float(center_s) - float(half_span_s))
    win_end = min(dur, float(center_s) + float(half_span_s))
    span = max(1.0 / fps, win_end - win_start)
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-ss', f'{win_start:.6f}', '-t', f'{span:.6f}', '-i', str(media_path),
        '-vf', f'fps={fps:g},scale={width}:{height}',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-',
    ]
    proc = subprocess.run(
        cmd, capture_output=True, timeout=60, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    frame_bytes = width * height * 3
    raw = proc.stdout or b''
    count = len(raw) // frame_bytes
    if count < 2:
        raise ValueError(f'Insufficient frames decoded around {center_s:.3f}s in {Path(media_path).name}')
    arr = np.frombuffer(raw[:count * frame_bytes], dtype=np.uint8).reshape(count, height, width, 3)
    times = [round(win_start + idx / fps, 6) for idx in range(count)]
    return arr, times


def _frame_features(frames_rgb):
    """Extract optical flow vectors, dilated Canny edges, and normalized histograms."""
    import cv2
    grays = [cv2.cvtColor(f, cv2.COLOR_RGB2GRAY) for f in frames_rgb]
    edges = [cv2.dilate(cv2.Canny(g, 60, 140), np.ones((3, 3), np.uint8), iterations=1) > 0 for g in grays]
    hists = []
    for f in frames_rgb:
        h = cv2.calcHist([f], [0, 1, 2], None, [8, 8, 8], [0, 256, 0, 256, 0, 256]).flatten()
        norm = float(np.linalg.norm(h))
        hists.append(h / norm if norm > 1e-8 else h)
    flows = []
    for idx in range(len(grays)):
        if idx == 0:
            a, b = grays[0], grays[min(1, len(grays) - 1)]
        else:
            a, b = grays[idx - 1], grays[idx]
        fl = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 2, 11, 2, 5, 1.1, 0)
        flows.append(np.array([float(fl[..., 0].mean()), float(fl[..., 1].mean())], dtype=np.float64))
    return edges, hists, flows


def match_cut_align(clip_a, clip_b, *, out_a, in_b, window_frames=12, fps=25.0, out_json=None):
    """Search +-window_frames around (out_a, in_b) maximizing motion_vector, shape_iou, and texture continuity."""
    pa, pb = Path(clip_a).resolve(), Path(clip_b).resolve()
    wf = int(core.number(window_frames, 'window_frames', 2, 30))
    fps_val = float(core.number(fps, 'fps', 1.0, 120.0))
    half_s = (wf + 1) / fps_val

    arr_a, times_a = _decode_rgb_window(pa, out_a, half_s, fps_val)
    arr_b, times_b = _decode_rgb_window(pb, in_b, half_s, fps_val)
    edges_a, hists_a, flows_a = _frame_features(arr_a)
    edges_b, hists_b, flows_b = _frame_features(arr_b)

    idx_a0 = min(range(len(times_a)), key=lambda i: abs(times_a[i] - float(out_a)))
    idx_b0 = min(range(len(times_b)), key=lambda i: abs(times_b[i] - float(in_b)))

    best = None
    for ia in range(len(times_a)):
        va = flows_a[ia]
        na = float(np.linalg.norm(va))
        ea, ha = edges_a[ia], hists_a[ia]
        for ib in range(len(times_b)):
            vb = flows_b[min(len(flows_b) - 1, ib + 1)]
            nb = float(np.linalg.norm(vb))
            if na > 0.15 and nb > 0.15:
                cos_sim = max(0.0, float(np.dot(va, vb) / (na * nb)))
                mag_sim = min(na, nb) / max(na, nb)
                s_motion = 0.7 * cos_sim + 0.3 * mag_sim
            else:
                s_motion = 0.0
            union = int(np.count_nonzero(ea | edges_b[ib]))
            s_shape = float(np.count_nonzero(ea & edges_b[ib]) / union) if union > 0 else 0.0
            s_tex = float(np.clip(np.dot(ha, hists_b[ib]), 0.0, 1.0))
            total = 0.42 * s_motion + 0.36 * s_shape + 0.22 * s_tex
            # Slight center preference breaks exact ties deterministically.
            dist_pen = 0.0005 * (abs(ia - idx_a0) + abs(ib - idx_b0))
            rank_score = total - dist_pen
            if best is None or rank_score > best['_rank']:
                channels = {'motion_vector': round(s_motion, 4), 'shape_iou': round(s_shape, 4), 'texture_tone': round(s_tex, 4)}
                winning = max(channels, key=lambda k: channels[k])
                best = {
                    '_rank': rank_score,
                    'status': 'passed',
                    'action': 'match-cut-align',
                    'clip_a': str(pa),
                    'clip_b': str(pb),
                    'best_out_a': round(times_a[ia], 4),
                    'best_in_b': round(times_b[ib], 4),
                    'shift_a_frames': int(ia - idx_a0),
                    'shift_b_frames': int(ib - idx_b0),
                    'winning_channel': winning,
                    'score': round(total, 4),
                    'channel_scores': channels,
                }
    best.pop('_rank', None)
    if out_json is not None:
        out_p = Path(out_json).resolve()
        if out_p.exists() or out_p.is_symlink():
            raise ValueError(f'Output file already exists: {out_p}')
        core.write_json(out_p, best)
    return best


def _probe_timecode_seconds(media_path, fps):
    """Read SMPTE timecode tag from stream or format metadata and convert to seconds."""
    res = core.run([core.tool('ffprobe'), '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(media_path)])
    data = json.loads(res.stdout or '{}')
    tc_raw = (data.get('format') or {}).get('tags', {}).get('timecode')
    if not tc_raw:
        for st in data.get('streams', []):
            tc_raw = (st.get('tags') or {}).get('timecode')
            if tc_raw:
                break
    if not tc_raw or not isinstance(tc_raw, str):
        return None, None
    parts = tc_raw.strip().replace(';', ':').split(':')
    if len(parts) != 4:
        return tc_raw, None
    try:
        hh, mm, ss, ff = (int(x) for x in parts)
        denom = max(1.0, float(round(fps or 25.0)))
        return tc_raw.strip(), round(hh * 3600.0 + mm * 60.0 + ss + ff / denom, 6)
    except ValueError:
        return tc_raw, None


def _decode_mono_audio(media_path, duration_s, sr=16000, *, start_s=0.0):
    """Decode bounded mono float32 PCM at sr Hz via FFmpeg (local file protocol only)."""
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-protocol_whitelist', 'file',
    ]
    if float(start_s or 0.0) > 0.0:
        cmd.extend(['-ss', f'{float(start_s):.6f}'])
    cmd.extend([
        '-t', f'{float(duration_s):.3f}', '-i', str(media_path),
        '-vn', '-sn', '-dn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-',
    ])
    proc = subprocess.run(
        cmd, capture_output=True, timeout=60, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    arr = np.frombuffer(proc.stdout or b'', dtype='<f4').astype(np.float64)
    return arr


def _gcc_phat_offset(sig_ref, sig_cam, sr=16000):
    """Compute lag in seconds so event at t_ref matches event at t_ref + offset in sig_cam."""
    n = int(2 ** math.ceil(math.log2(max(1024, len(sig_ref) + len(sig_cam)))))
    x0 = np.fft.rfft(sig_ref, n=n)
    x1 = np.fft.rfft(sig_cam, n=n)
    cross = x1 * np.conj(x0)
    abs_cross = np.abs(cross)
    reg = float(np.mean(abs_cross)) * 0.05 + 1e-10
    cc = np.fft.irfft(cross / (abs_cross + reg), n=n)
    peak_idx = int(np.argmax(np.abs(cc)))
    max_shift = n // 2
    lag_samples = peak_idx if peak_idx <= max_shift else peak_idx - n
    noise_floor = float(np.median(np.abs(cc))) + 1e-9
    confidence = round(float(min(1.0, abs(cc[peak_idx]) / (noise_floor * 25.0))), 3)
    return round(lag_samples / float(sr), 4), confidence


def multicam_sync(inputs, *, camera_ids=None, max_search_sec=30.0, out_path=None):
    """Synchronize >=2 camera streams via SMPTE timecode first, then GCC-PHAT audio cross-correlation."""
    paths = [Path(p).resolve() for p in inputs]
    if len(paths) < 2:
        raise ValueError('multicam-sync requires at least 2 input media files')
    max_s = float(core.number(max_search_sec, 'max_search_sec', 1.0, 600.0))
    if camera_ids:
        cam_ids = [c.strip() for c in str(camera_ids).split(',') if c.strip()]
        if len(cam_ids) != len(paths):
            raise ValueError(f'--camera-ids count ({len(cam_ids)}) must match --inputs count ({len(paths)})')
    else:
        cam_ids = [f'cam_{chr(65 + i)}' if i < 26 else f'cam_{i + 1}' for i in range(len(paths))]

    probed = []
    for p, cid in zip(paths, cam_ids):
        info = core.probe(p)
        fps = float(info.get('fps') or 0.0)
        tc_raw, tc_sec = _probe_timecode_seconds(p, fps)
        probed.append({'camera_id': cid, 'path': str(p), 'info': info, 'fps': round(fps, 3), 'timecode': tc_raw, '_tc_sec': tc_sec})

    video_fps = [item['fps'] for item in probed if item['fps'] > 0]
    fps_drift_warning = None
    if len(video_fps) >= 2 and (max(video_fps) - min(video_fps)) >= 0.5:
        fps_drift_warning = (
            f'Mixed camera frame rates detected ({min(video_fps):g} vs {max(video_fps):g} fps); '
            f'cumulative ~{abs(max(video_fps) - min(video_fps)):.2f} frames/sec drift risk unless conformed via normalize-media.'
        )

    use_tc = all(item['_tc_sec'] is not None for item in probed)
    ref = probed[0]
    ref_audio = None if use_tc else _decode_mono_audio(ref['path'], min(max_s, float(ref['info'].get('duration') or max_s)))

    cameras = []
    for idx, item in enumerate(probed):
        if idx == 0:
            offset, method, conf = 0.0, 'reference', 1.0
        elif use_tc:
            offset = round(float(ref['_tc_sec']) - float(item['_tc_sec']), 4)
            method, conf = 'timecode', 1.0
        else:
            if not item['info'].get('has_audio') or not ref['info'].get('has_audio'):
                raise ValueError(f'Audio sync requires audio streams when SMPTE timecode is absent: {Path(item["path"]).name}')
            cam_audio = _decode_mono_audio(item['path'], min(max_s, float(item['info'].get('duration') or max_s)))
            offset, conf = _gcc_phat_offset(ref_audio, cam_audio)
            method = 'audio_gcc_phat'
        cameras.append({
            'camera_id': item['camera_id'],
            'path': item['path'],
            'fps': item['fps'],
            'duration': item['info'].get('duration'),
            'has_audio': bool(item['info'].get('has_audio')),
            'timecode': item['timecode'],
            'sync_offset_sec': offset,
            'sync_method': method,
            'confidence': conf,
        })

    report = {
        'status': 'passed',
        'action': 'multicam-sync',
        'reference_camera': ref['camera_id'],
        'fps_drift_warning': fps_drift_warning,
        'cameras': cameras,
    }
    if out_path is not None:
        out_p = Path(out_path).resolve()
        if out_p.exists() or out_p.is_symlink():
            raise ValueError(f'Output file already exists: {out_p}')
        core.write_json(out_p, report)
    return report


def multicam_switch(sync_json, segments_json, speaker_map, *, audio_mode='master_lock', min_hold=2.0,
                    master_audio=None, width=1920, height=1080, fps=25.0, name=None, out_path):
    """Build a synchronized multicam edit-plan.json from speaker segments with hysteresis and AFV/master routing."""
    sync_data = core.read_json(Path(sync_json).resolve())
    cam_by_id = {c['camera_id']: c for c in sync_data.get('cameras', [])}
    if not cam_by_id:
        raise ValueError('sync-json contains no cameras')

    raw_seg = core.read_json(Path(segments_json).resolve())
    segments = raw_seg.get('segments', raw_seg) if isinstance(raw_seg, dict) else raw_seg
    if not isinstance(segments, list) or not segments:
        raise ValueError('segments-json must contain a non-empty list of segments')

    sp_map = json.loads(speaker_map) if isinstance(speaker_map, str) and speaker_map.lstrip().startswith('{') else core.read_json(Path(speaker_map).resolve())
    if audio_mode not in ('afv', 'master_lock'):
        raise ValueError(f'audio_mode must be afv|master_lock, got {audio_mode!r}')
    hold_s = float(core.number(min_hold, 'min_hold', 0.2, 60.0))

    # Resolve raw segments -> target cameras and merge consecutive same-camera / short ping-pong turns.
    turns = []
    for seg in sorted(segments, key=lambda s: float(s['start'])):
        a, b = float(seg['start']), float(seg['end'])
        if b <= a:
            continue
        spk = str(seg.get('speaker') or '')
        cam_id = sp_map.get(spk) or sync_data.get('reference_camera') or next(iter(cam_by_id))
        if cam_id not in cam_by_id:
            raise ValueError(f'Speaker {spk!r} mapped to unknown camera_id {cam_id!r}')
        if turns and turns[-1]['camera_id'] == cam_id and abs(a - turns[-1]['end']) <= 0.05:
            turns[-1]['end'] = max(turns[-1]['end'], b)
        else:
            turns.append({'start': a, 'end': b, 'camera_id': cam_id})

    merged = []
    for idx, turn in enumerate(turns):
        dur = turn['end'] - turn['start']
        if merged and dur < hold_s and idx < len(turns) - 1:
            merged[-1]['end'] = turn['end']
        elif merged and merged[-1]['camera_id'] == turn['camera_id']:
            merged[-1]['end'] = max(merged[-1]['end'], turn['end'])
        else:
            merged.append(turn)

    clips = []
    cursor = 0.0
    for turn in merged:
        cam = cam_by_id[turn['camera_id']]
        src_dur = float(cam.get('duration') or 0.0)
        offset = float(cam.get('sync_offset_sec') or 0.0)
        raw_dur = turn['end'] - turn['start']
        src_in = max(0.0, turn['start'] + offset)
        if src_dur > 0 and src_in >= src_dur - 0.05:
            continue
        dur = min(raw_dur, src_dur - src_in) if src_dur > 0 else raw_dur
        if dur < 0.04:
            continue
        clips.append({
            'path': cam['path'],
            'track': 'video',
            'start': round(cursor, 6),
            'duration': round(dur, 6),
            'source_in': round(src_in, 6),
            'volume': 1.0 if (audio_mode == 'afv' and cam.get('has_audio', True)) else 0.0,
            'editorial': {'camera_id': turn['camera_id']},
        })
        cursor = round(cursor + dur, 6)

    if not clips:
        raise ValueError('No valid multicam clips remained within camera source durations')

    audio_items = []
    if audio_mode == 'master_lock':
        ref_cam = cam_by_id[sync_data.get('reference_camera') or next(iter(cam_by_id))]
        master_p = str(Path(master_audio).resolve()) if master_audio else ref_cam['path']
        m_info = core.probe(master_p)
        m_dur = min(cursor, float(m_info.get('duration') or cursor))
        audio_items.append({
            'path': master_p,
            'track': 'voice',
            'start': 0.0,
            'duration': round(max(0.05, m_dur), 6),
            'source_in': 0.0,
            'volume': 1.0,
        })

    out_p = Path(out_path).resolve()
    if out_p.exists() or out_p.is_symlink():
        raise ValueError(f'Output plan already exists: {out_p}')
    plan = {
        'schema_version': 2,
        'name': name or f'multicam_{audio_mode}',
        'canvas': {'width': int(width), 'height': int(height), 'fps': float(fps)},
        'layer_order': ['video', 'voice'] if audio_items else ['video'],
        'clips': clips,
        'audio': audio_items,
        'notes': [f'Generated by editorial-ops multicam-switch (audio_mode={audio_mode}, min_hold={hold_s}s).'],
    }
    tmp_p = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', suffix='.json', dir=out_p.parent, delete=False) as fh:
            tmp_p = Path(fh.name)
            json.dump(plan, fh, ensure_ascii=False, indent=2)
        norm_plan, _, warnings = core.validate_plan(tmp_p)
    finally:
        if tmp_p is not None:
            tmp_p.unlink(missing_ok=True)
    core.write_json(out_p, norm_plan)
    return {
        'status': 'passed',
        'action': 'multicam-switch',
        'audio_mode': audio_mode,
        'clip_count': len(norm_plan['clips']),
        'duration': round(cursor, 4),
        'plan': str(out_p),
        'warnings': warnings,
    }


def _merge_gain_window_keyframes(item, win_start_tl, win_end_tl, duck_db, *, attack=0.03, release=0.05):
    """Insert a gain dip window [win_start_tl, win_end_tl] cleanly into clip-local volume keyframes."""
    tl_start = float(item['start'])
    dur = float(item['duration'])
    tl_end = tl_start + dur
    source_in = float(item.get('source_in', 0.0))
    speed = float(item.get('speed', 1.0))
    base_vol = float(item.get('volume', 1.0))
    if win_end_tl <= tl_start or win_start_tl >= tl_end:
        return False

    la = max(0.0, win_start_tl - tl_start)
    lb = min(dur - 0.005, win_end_tl - tl_start)
    if lb <= la + 0.02:
        return False

    dip_vol = round(base_vol * _db_to_lin(duck_db), 6)
    existing = list(item.get('keyframes') or [])
    if not existing:
        existing = [{'time': 0.0, 'value': round(base_vol, 6)}]

    def val_at(t_q):
        pts = sorted((float(k['time']), float(k['value'])) for k in existing)
        if t_q <= pts[0][0]:
            return pts[0][1]
        if t_q >= pts[-1][0]:
            return pts[-1][1]
        for (ta, va), (tb, vb) in zip(pts, pts[1:]):
            if ta <= t_q <= tb:
                frac = (t_q - ta) / max(1e-6, tb - ta)
                return va + (vb - va) * frac
        return base_vol

    eps = 0.002 / min(1.0, speed)
    kept = [(float(k['time']), float(k['value'])) for k in existing if not (la - attack <= float(k['time']) <= lb + release)]
    cand = list(kept)
    if la > eps:
        t_pre = max(0.0, la - attack)
        if t_pre == 0.0:
            cand.append((0.0, dip_vol))
        else:
            cand.append((t_pre, val_at(t_pre)))
            cand.append((la, dip_vol))
    else:
        cand = [(t, v) for t, v in cand if t > eps]
        cand.append((0.0, dip_vol))

    t_hold_end = max(la + eps * 2, min(dur - eps * 2, lb))
    cand.append((t_hold_end, dip_vol))
    t_rel = min(dur - eps, t_hold_end + release)
    if t_rel > t_hold_end + eps:
        cand.append((t_rel, base_vol))

    cand.sort(key=lambda pair: pair[0])
    if not cand or cand[0][0] > 1e-6:
        cand.insert(0, (0.0, base_vol))
    final_keys, last_u, last_su = [], -1, -1
    for t, v in cand:
        if t < 0.0 or t >= dur - 0.0001:
            continue
        u = core.us(t)
        su = core.us(source_in + t * speed)
        if u <= last_u or su <= last_su:
            continue
        final_keys.append({'time': round(t, 6), 'value': round(max(0.0, min(10.0, v)), 6)})
        last_u, last_su = u, su

    core.validate_parameter_keys(final_keys, dur, 'pause_duck', 0, 10, source_in, speed)
    item['keyframes'] = final_keys
    return True


def inject_pause_on_plan(plan, *, at, mode, duration=None, track='music', masking_sfx=None):
    """Mutate a deep-copied plan dict to inject a BGM pause/breather/vacuum at timestamp `at`."""
    if mode not in PAUSE_DEFAULTS:
        raise ValueError(f'mode must be one of {tuple(PAUSE_DEFAULTS)}, got {mode!r}')
    def_dur, duck_db = PAUSE_DEFAULTS[mode]
    dur_s = float(def_dur if duration is None else core.number(duration, 'duration', 0.1, 30.0))
    at_s = float(core.number(at, 'at', 0.0, 86400.0))

    if mode == 'audio_vacuum':
        win_a, win_b = max(0.0, at_s - dur_s), at_s
    else:
        win_a, win_b = at_s, at_s + dur_s

    touched = 0
    for item in plan.get('audio', []):
        if item.get('track', 'voice') != track:
            continue
        if _merge_gain_window_keyframes(item, win_a, win_b, duck_db):
            touched += 1

    if masking_sfx:
        sfx_p = str(Path(masking_sfx).resolve())
        sfx_info = core.probe(sfx_p)
        if not sfx_info.get('has_audio'):
            raise ValueError(f'masking-sfx has no audio stream: {sfx_p}')
        sfx_dur = min(2.0, float(sfx_info.get('duration') or 0.5))
        plan.setdefault('audio', []).append({
            'path': sfx_p,
            'track': 'sfx',
            'start': round(max(0.0, win_a - 0.05), 6),
            'duration': round(max(0.05, sfx_dur), 6),
            'source_in': 0.0,
            'volume': 1.0,
        })
        if isinstance(plan.get('layer_order'), list) and 'sfx' not in plan['layer_order']:
            plan['layer_order'].append('sfx')

    return touched, [round(win_a, 4), round(win_b, 4)], duck_db


def _safe_clip_dur(clip, probes, target_dur, min_dur=0.12):
    info = probes.get(clip['path']) or core.probe(clip['path'])
    if info['kind'] == 'image':
        return round(max(min_dur, target_dur), 6)
    avail = max(min_dur, (float(info['duration']) - float(clip.get('source_in', 0.0)) - 0.02) / float(clip.get('speed', 1.0)))
    return round(max(min_dur, min(target_dur, avail)), 6)


def _save_validated_plan(plan_dict, out_path):
    import fc_edits
    return fc_edits.save_validated_plan_exclusive(plan_dict, out_path)


_TRY_EDIT_FORBIDDEN_KEYS = frozenset({'recipe', 'layers', 'script', 'project', 'backend', 'plan'})
_TRY_EDIT_DEMO_VALUES = frozenset({'破界', '像素汇聚', '开场', '破局', '悬丝落字', '<DISPLAY TEXT>'})


def _reject_nonfinite_or_bool_num(val, label):
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValueError(f'{label} must be a finite number')
    return float(val)


def _load_try_edit_inputs(raw_inputs):
    if raw_inputs is None or not str(raw_inputs).strip():
        return {}, None
    raw_s = str(raw_inputs).strip()
    if raw_s.startswith('{'):
        data = json.loads(raw_s, parse_constant=core.reject_constant)
        base_dir = Path.cwd()
    else:
        cand = Path(raw_s)
        if cand.is_file():
            data = core.read_json(cand)
            base_dir = cand.resolve().parent
        else:
            data = json.loads(raw_s, parse_constant=core.reject_constant)
            base_dir = Path.cwd()
    if not isinstance(data, dict):
        raise ValueError('--inputs must be a JSON object or path to a JSON object file')
    bad = sorted(k for k in data if k in _TRY_EDIT_FORBIDDEN_KEYS)
    if bad:
        raise ValueError(f'--inputs may not inject raw execution keys: {", ".join(bad)}')
    return data, base_dir


def _ranges_overlap(a_start, a_dur, b_start, b_dur, eps=1e-4):
    a_end = float(a_start) + float(a_dur)
    b_end = float(b_start) + float(b_dur)
    return (float(a_start) < b_end - eps) and (float(b_start) < a_end - eps)


def _insert_overlay_track_in_layer_order(plan_dict, track_name, main_track):
    lo = plan_dict.get('layer_order')
    if not isinstance(lo, list) or track_name in lo:
        return
    caption_tracks = {
        str(cap.get('track') or 'captions')
        for cap in (plan_dict.get('captions') or [])
        if isinstance(cap, dict)
    }
    caption_idx = None
    for idx, t in enumerate(lo):
        ts = str(t)
        tl = ts.lower()
        if ts in caption_tracks or tl in ('captions', 'caption', 'subtitles', 'subtitle', 'c1') or tl.startswith('caption') or tl.startswith('sub'):
            caption_idx = idx
            break
    if caption_idx is not None:
        lo.insert(caption_idx, track_name)
    elif main_track in lo:
        lo.insert(lo.index(main_track) + 1, track_name)
    else:
        lo.append(track_name)


def run_try_edit(args):
    import edit_decisions
    import overlay_recipes

    raw_out = Path(args.out)
    if raw_out.exists() or raw_out.is_symlink():
        raise ValueError(f'Output plan already exists: {args.out}')
    out_p = raw_out.resolve()
    if out_p.exists() or out_p.is_symlink():
        raise ValueError(f'Output plan already exists: {out_p}')

    src_p = Path(args.plan).resolve()
    norm_plan, probes, _ = core.validate_plan(src_p)
    main_track = str(norm_plan.get('main_track') or 'video')
    indexed_main = [
        (plan_i, c)
        for plan_i, c in enumerate(norm_plan.get('clips', []))
        if str(c.get('track') or 'video') == main_track
    ]
    indexed_main.sort(key=lambda pair: float(pair[1]['start']))
    if not indexed_main:
        raise ValueError(f'Plan has no clips on main_track {main_track!r}')

    clip_index = int(args.clip_index)
    if clip_index < 0 or clip_index >= len(indexed_main):
        raise ValueError(f'--clip-index {clip_index} out of range (0..{len(indexed_main) - 1})')

    target_plan_clip_idx, target_clip = indexed_main[clip_index]
    main_clips = [c for _, c in indexed_main]
    clip_start = float(target_clip['start'])
    clip_dur = float(target_clip['duration'])
    clip_end = round(clip_start + clip_dur, 6)

    inputs, inputs_base = _load_try_edit_inputs(getattr(args, 'inputs', None))
    brief_text = str(args.brief or '').strip()
    if not brief_text:
        raise ValueError('--brief cannot be empty for try-edit')

    def _no_change(state, reason, dec=None, extra=None):
        res = {
            'status': 'no_change',
            'action': 'try-edit',
            'clip_index': clip_index,
            'clip_window': [clip_start, clip_end],
            'decision_state': state,
            'reason': reason,
            'decision': dec,
            'output_written': False,
        }
        if extra:
            res.update(extra)
        return res

    # Decide strictly from current brief (never let stale plan notes inject unrelated intents)
    brief_c = edit_decisions._extract_constraints(edit_decisions._strip_for_intent_scan(brief_text))
    if brief_c.get('advice_only'):
        return _no_change('hold', '当前需求明确仅要建议/不落盘改动，不写出候选计划文件。')

    scoped_shot = {
        'id': f'clip[{clip_index}]',
        'action': brief_text,
        'start_sec': clip_start,
        'duration': clip_dur,
    }
    bundle = edit_decisions.decide(
        shots=[scoped_shot],
        style_profile=norm_plan.get('style_profile'),
        stage='edit',
        project_dir=src_p.parent,
    )
    clip_decs = list(bundle.get('per_shot', {}).get(f'0:clip[{clip_index}]') or [])
    if not clip_decs:
        # Proactive structural fallback when user gives a clear viewer goal (e.g., "不够悬疑"/"太拖") without naming a method
        end_opt = inputs.get('end_index') if isinstance(inputs.get('end_index'), int) and not isinstance(inputs.get('end_index'), bool) else None
        clip_decs = edit_decisions.proactive_try_candidates(
            norm_plan, probes,
            brief=brief_text, clip_index=clip_index, end_index=end_opt,
            project_dir=src_p.parent, style_profile=norm_plan.get('style_profile'),
        )
    if not clip_decs:
        return _no_change('baseline', '当前需求未命中可自动落盘的单一试剪变更，保留原基准计划。')

    from openedit_engine import fc_editorial as fce

    # Single-variable guard across ALL actionable candidates (EC visual + FC timeline/audio combined).
    # NEVER bypass fc_recipe=None / recipe=None via intent name alone!
    actionable = [
        d for d in clip_decs
        if (d.get('recipe') or d.get('fc_recipe'))
        and d.get('state') not in ('hold', 'research')
    ]
    if len(actionable) > 1:
        return _no_change(
            'needs_input',
            '同一镜头同时命中多个可操作候选（视觉或剪辑），请每次只改动一个变量分轮试剪。',
            dec=actionable[0],
            extra={'candidates': [d.get('intent') for d in actionable]},
        )

    chosen = actionable[0] if len(actionable) == 1 else clip_decs[0]
    intent = chosen.get('intent')
    state = chosen.get('state')
    if state in ('hold', 'research'):
        return _no_change(state, chosen.get('choice') or chosen.get('fallback') or '当前条件不适合自动试剪。', dec=chosen)
    if not chosen.get('recipe') and not chosen.get('fc_recipe'):
        return _no_change(state or 'baseline', chosen.get('choice') or '当前为非可执行基线/限制条件，保留原基准计划。', dec=chosen)

    # Bound proactive window cleanly if the proactive suggestion scoped an exact end_index
    chosen_scope = chosen.get('scope') if isinstance(chosen.get('scope'), dict) else {}
    if inputs.get('end_index') is None and isinstance(chosen_scope.get('end_index'), int):
        inputs = dict(inputs)
        inputs['end_index'] = chosen_scope['end_index']

    # Route B: Safe J-cut / L-cut on an explicitly whitelisted independent audio track at a real adjacent cut
    if chosen.get('fc_recipe') in ('j_cut_audio_lead', 'l_cut_audio_carry') and intent in ('j_cut_audio_lead', 'l_cut_audio_carry'):
        allowed_audio_keys = {'audio_index', 'offset_sec', 'fade_sec'}
        unknown_keys = sorted(k for k in inputs if k not in allowed_audio_keys)
        if unknown_keys:
            raise ValueError(f'Unknown --inputs keys for {intent}: {", ".join(unknown_keys)}')
        audio_list = norm_plan.get('audio') or []
        if not audio_list:
            return _no_change('needs_input', '原计划没有可调整的独立环境/音效轨，请先添加 sfx/ambient 音轨再做 J/L-cut。', dec=chosen)
        if inputs.get('offset_sec') is None:
            return _no_change('needs_input', '请通过 --inputs 提供正数 offset_sec（建议 0.4–1.5s）明确声桥偏移量。', dec=chosen)
        offset_sec = float(core.number(_reject_nonfinite_or_bool_num(inputs['offset_sec'], 'inputs.offset_sec'), 'inputs.offset_sec', 0.05, 5.0))

        if 'audio_index' in inputs and inputs['audio_index'] is not None:
            if isinstance(inputs['audio_index'], bool) or not isinstance(inputs['audio_index'], int):
                raise ValueError('inputs.audio_index must be an integer')
            a_idx = inputs['audio_index']
            if a_idx < 0 or a_idx >= len(audio_list):
                raise ValueError(f'inputs.audio_index {a_idx} out of range (0..{len(audio_list) - 1})')
        else:
            eligible = [
                i for i, a in enumerate(audio_list)
                if str(a.get('track') or 'voice').lower() in edit_decisions.INDEPENDENT_AUDIO_TRACKS
                and not a.get('keyframes') and not a.get('beat_marks')
            ]
            if len(eligible) != 1:
                return _no_change(
                    'needs_input',
                    '请通过 --inputs 明确指定 audio_index（仅限独立 sfx/ambient 轨，不自动猜测多轨或受保护轨道）。',
                    dec=chosen,
                )
            a_idx = eligible[0]

        target_audio = audio_list[a_idx]
        a_track = str(target_audio.get('track') or 'voice')
        if a_track.lower() not in edit_decisions.INDEPENDENT_AUDIO_TRACKS or target_audio.get('keyframes') or target_audio.get('beat_marks'):
            return _no_change(
                'hold',
                f'audio[{a_idx}] 位于非独立白名单轨道 {a_track!r} 或带有关键帧/节拍标记，try-edit 不擅改音乐/对白/未知轨道。',
                dec=chosen,
            )

        a_probe = probes.get(target_audio['path']) or core.probe(target_audio['path'])
        if not a_probe.get('has_audio'):
            return _no_change('needs_input', f'audio[{a_idx}] 源文件无有效音频流。', dec=chosen)
        a_speed = float(target_audio.get('speed', 1.0))
        a_start = float(target_audio['start'])
        a_dur = float(target_audio['duration'])
        a_end = round(a_start + a_dur, 6)
        a_src_in = float(target_audio.get('source_in', 0.0))
        a_total = float(a_probe.get('duration') or 0.0)

        out_plan = copy.deepcopy(norm_plan)
        upd = out_plan['audio'][a_idx]
        fade_in_req = None
        if inputs.get('fade_sec') is not None:
            fade_in_req = float(core.number(_reject_nonfinite_or_bool_num(inputs['fade_sec'], 'inputs.fade_sec'), 'inputs.fade_sec', 0.0, offset_sec))

        if intent == 'j_cut_audio_lead':
            if clip_index == 0:
                return _no_change('needs_input', '目标镜头是第一镜（无前序切点），请对切入镜头（clip_index>=1）做 J-cut。', dec=chosen)
            prev_clip = main_clips[clip_index - 1]
            prev_start = float(prev_clip['start'])
            prev_end = round(prev_start + float(prev_clip['duration']), 6)
            if abs(prev_end - clip_start) > 0.05:
                return _no_change('needs_input', f'clip[{clip_index}] 与前镜间不存在紧邻切点（前镜尾 {prev_end:.3f}s vs 入点 {clip_start:.3f}s）。', dec=chosen)
            if abs(a_start - clip_start) > 0.08:
                return _no_change('needs_input', f'audio[{a_idx}] 起点 {a_start:.3f}s 未对齐当前切点 {clip_start:.3f}s，拒绝误改无关时段音轨。', dec=chosen)
            new_start = round(a_start - offset_sec, 6)
            new_src_in = round(a_src_in - offset_sec * a_speed, 6)
            new_dur = round(a_dur + offset_sec, 6)
            if new_start < prev_start - 1e-6 or new_start < -1e-6:
                return _no_change('needs_input', f'提前量 {offset_sec}s 超出前镜覆盖范围 [{prev_start:.3f}, {prev_end:.3f}]s。', dec=chosen)
            if new_src_in < -1e-6:
                return _no_change('needs_input', f'audio[{a_idx}] source_in={a_src_in:.3f}s 不足回拉 {offset_sec * a_speed:.3f}s，无法保住切后同步。', dec=chosen)
            for j, other in enumerate(audio_list):
                if j == a_idx or str(other.get('track') or 'voice') != a_track:
                    continue
                if _ranges_overlap(new_start, new_dur, other['start'], other['duration']):
                    return _no_change('hold', f'提前后将与同轨 audio[{j}] 重叠，取消自动修改。', dec=chosen)
            upd['start'] = max(0.0, new_start)
            upd['source_in'] = max(0.0, new_src_in)
            upd['duration'] = new_dur
            if 'fade_in' not in upd:
                fade_v = fade_in_req if fade_in_req is not None else min(0.25, offset_sec * 0.5)
                upd['fade_in'] = round(max(0.0, min(fade_v, offset_sec)), 3)
            cut_t = clip_start
            change_summary = (
                f'J-cut audio[{a_idx}] on {a_track}: start {a_start:.3f}s->{upd["start"]:.3f}s, '
                f'source_in {a_src_in:.3f}s->{upd["source_in"]:.3f}s, duration {a_dur:.3f}s->{upd["duration"]:.3f}s'
            )
        else:
            if clip_index >= len(main_clips) - 1:
                return _no_change('needs_input', '目标镜头已是最后一镜（无后序切点），不执行 L-cut。', dec=chosen)
            next_clip = main_clips[clip_index + 1]
            next_start = float(next_clip['start'])
            next_end = round(next_start + float(next_clip['duration']), 6)
            if abs(next_start - clip_end) > 0.05:
                return _no_change('needs_input', f'clip[{clip_index}] 与后镜间不存在紧邻切点（出点 {clip_end:.3f}s vs 后镜入点 {next_start:.3f}s）。', dec=chosen)
            if abs(a_end - clip_end) > 0.08:
                return _no_change('needs_input', f'audio[{a_idx}] 尾点 {a_end:.3f}s 未对齐当前切点 {clip_end:.3f}s，拒绝误改无关时段音轨。', dec=chosen)
            new_dur = round(a_dur + offset_sec, 6)
            if a_start + new_dur > next_end + 1e-6:
                return _no_change('needs_input', f'延留量 {offset_sec}s 超出后镜覆盖范围 [{next_start:.3f}, {next_end:.3f}]s。', dec=chosen)
            if a_total > 0 and a_src_in + new_dur * a_speed > a_total + 0.01:
                return _no_change('needs_input', f'audio[{a_idx}] 源音频尾余量不足（总长 {a_total:.3f}s），无法延留 {offset_sec}s。', dec=chosen)
            for j, other in enumerate(audio_list):
                if j == a_idx or str(other.get('track') or 'voice') != a_track:
                    continue
                if _ranges_overlap(a_start, new_dur, other['start'], other['duration']):
                    return _no_change('hold', f'延留后将与同轨 audio[{j}] 重叠，取消自动修改。', dec=chosen)
            upd['duration'] = new_dur
            if 'fade_out' not in upd:
                fade_v = fade_in_req if fade_in_req is not None else min(0.25, offset_sec * 0.5)
                upd['fade_out'] = round(max(0.0, min(fade_v, offset_sec)), 3)
            cut_t = clip_end
            change_summary = f'L-cut audio[{a_idx}] on {a_track}: duration {a_dur:.3f}s->{upd["duration"]:.3f}s'

        import hashlib
        import edit_review
        base_file_sha = hashlib.sha256(src_p.read_bytes()).hexdigest()
        base_struct = edit_review.plan_structure_digest(norm_plan, plan_dir=src_p.parent)['sha256']
        after_struct = edit_review.plan_structure_digest(out_plan, plan_dir=out_p.parent)['sha256']
        if base_struct == after_struct:
            return _no_change('baseline', '候选音轨结构与基准一致，不写伪标签。', dec=chosen)

        t_clip = out_plan['clips'][target_plan_clip_idx]
        t_clip.setdefault('notes', [])
        if f'edit_intent = {intent}' not in t_clip['notes']:
            t_clip['notes'].append(f'edit_intent = {intent}')
        t_clip['notes'].append(
            f'try_edit_meta = audio_bridge|audio_index={a_idx}|cut={cut_t:.3f}|offset={offset_sec:.3f}|track={a_track}'
            f'|intent={intent}|base_name={src_p.name}|base_file_sha={base_file_sha}'
            f'|base_struct={base_struct}|after_struct={after_struct}'
        )
        out_saved, _, warnings = _save_validated_plan(out_plan, out_p)
        return {
            'status': 'passed',
            'action': 'try-edit',
            'mode': 'audio_bridge',
            'intent': intent,
            'fc_recipe': intent,
            'clip_index': clip_index,
            'audio_index': a_idx,
            'change': change_summary,
            'decision': chosen,
            'plan': str(out_saved),
            'warnings': warnings,
            'output_written': True,
        }

    # Route C: Deterministic FilmCraft editorial timeline recipes (34 non-J/L FC recipes + clean_dialogue_trim)
    if chosen.get('fc_recipe') and fce.is_fc_intent(intent) and intent not in ('j_cut_audio_lead', 'l_cut_audio_carry') and not chosen.get('recipe'):
        import fc_edits
        return fc_edits.apply_fc_recipe(
            intent=intent,
            norm_plan=norm_plan,
            probes=probes,
            src_plan_path=src_p,
            out_path=out_p,
            clip_index=clip_index,
            inputs=inputs,
            inputs_base=inputs_base,
            chosen_decision=chosen,
        )

    # Pure editorial intents without executable handler stay manual
    rname = chosen.get('recipe')
    if not rname:
        return _no_change(state or 'baseline', chosen.get('choice') or '该剪辑目标需按画面表演与停顿手工定切点，不自动强加特效。', dec=chosen)

    # Documentary / interview style guard for impact flash
    if intent == 'impact_weight' and (
        str(norm_plan.get('style_profile') or '').lower() == 'documentary'
        or '访谈' in brief_text or '纪实' in brief_text
    ):
        return _no_change('hold', '纪实/访谈风格不自动添加黑白冲击闪，请改用接触点切剪与声音处理。', dec=chosen)

    meta = edit_decisions.get_recipe_metadata(rname)
    rmeta = overlay_recipes.list_recipes().get(rname)
    if not meta or not rmeta:
        return _no_change('hold', f'未找到已注册配方 {rname!r} 的权威元数据，拒绝盲试。', dec=chosen)

    allowed_param_keys = set((rmeta.get('params') or {}).keys())
    allowed_ctrl_keys = {'start', 'duration', 'track', 'name'}
    unknown_keys = sorted(k for k in inputs if k not in allowed_param_keys and k not in allowed_ctrl_keys)
    if unknown_keys:
        raise ValueError(f'Unknown --inputs keys for {rname}: {", ".join(unknown_keys)}')

    tpl = copy.deepcopy(meta.get('overlay_template') or {})
    params = {}
    for k, v in (tpl.get('params') or {}).items():
        if isinstance(v, str) and (v in _TRY_EDIT_DEMO_VALUES or (v.startswith('<') and v.endswith('>'))):
            continue
        params[k] = v
    for k, v in inputs.items():
        if k in allowed_param_keys:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and not math.isfinite(float(v)):
                raise ValueError(f'inputs.{k} must be a finite number')
            params[k] = v

    # Compute window first (validated with core.number)
    ov_start = (
        float(core.number(_reject_nonfinite_or_bool_num(inputs['start'], 'inputs.start'), 'inputs.start', 0.0, 86400.0))
        if inputs.get('start') is not None else clip_start
    )
    default_dur = min(clip_dur, float(tpl.get('duration') or clip_dur))
    ov_dur = (
        float(core.number(_reject_nonfinite_or_bool_num(inputs['duration'], 'inputs.duration'), 'inputs.duration', 0.12, 3600.0))
        if inputs.get('duration') is not None else default_dur
    )
    ov_end = round(ov_start + ov_dur, 6)

    # cartoon_bar_wipe MUST straddle a real adjacent cut between two clips
    if rname == 'cartoon_bar_wipe':
        adj_cuts = [
            round(float(main_clips[i]['start']), 6)
            for i in range(1, len(main_clips))
            if abs((float(main_clips[i - 1]['start']) + float(main_clips[i - 1]['duration'])) - float(main_clips[i]['start'])) <= 0.05
        ]
        if not adj_cuts:
            return _no_change('needs_input', 'cartoon_bar_wipe 仅用于两镜切点遮挡换场，单镜计划不自动放置。', dec=chosen)
        straddled = [ct for ct in adj_cuts if ov_start <= ct - 0.15 and ov_end >= ct + 0.15]
        if not straddled:
            return _no_change('needs_input', '请将 cartoon_bar_wipe 的 start/duration 对准真实两镜切点且两侧各留 >=0.15s，勿放在单镜开头。', dec=chosen)
    else:
        if ov_start < clip_start - 1e-6 or ov_end > clip_end + 1e-6:
            return _no_change(
                'needs_input',
                f'候选叠层时段 [{ov_start:.3f}, {ov_end:.3f}]s 超出目标镜头范围 [{clip_start:.3f}, {clip_end:.3f}]s。',
                dec=chosen,
            )

    # ink_impact_flash: MUST have explicit impact_time + frame-aligned clip
    if rname == 'ink_impact_flash':
        if inputs.get('impact_time') is None:
            return _no_change('needs_input', '短试 ink_impact_flash 必须通过 --inputs 明确提供接触帧 impact_time，绝不盲猜闪帧时刻。', dec=chosen)
        _reject_nonfinite_or_bool_num(inputs['impact_time'], 'inputs.impact_time')
        if not params.get('clip'):
            clip_aligned = (
                abs(float(target_clip.get('source_in', 0.0))) <= 1e-6
                and abs(float(target_clip.get('speed', 1.0)) - 1.0) <= 1e-6
                and not target_clip.get('reverse')
                and not target_clip.get('speed_curve')
                and not target_clip.get('shader_fx')
                and abs(ov_start - clip_start) <= 1e-4
            )
            if not clip_aligned:
                return _no_change(
                    'needs_input',
                    '目标镜头含 source_in/变速/子窗口偏移或滤镜，自动复用原素材首帧会错帧；请提供已裁切对齐的底片 clip 或退回切点+声音方案。',
                    dec=chosen,
                )
            params['clip'] = target_clip['path']

    # rgb_card_flip: require real back_text when brief asks to flip to another line
    if rname == 'rgb_card_flip' and re.search(r'(?:另一行|另一句|背面|变成另一|切到另一|换字)', brief_text):
        bt = str(params.get('back_text') or '').strip()
        if not bt or bt in _TRY_EDIT_DEMO_VALUES:
            return _no_change('needs_input', '翻面切换另一行字须通过 --inputs 提供真实 back_text（勿用演示占位字）。', dec=chosen)

    path_inputs = set(meta.get('path_inputs') or ())
    required_inputs = list(meta.get('required_inputs') or ())
    base_for_paths = inputs_base or src_p.parent
    for pk in path_inputs:
        if pk not in params or params[pk] is None or not str(params[pk]).strip():
            continue
        resolved_media = core.local_media_path(str(params[pk]), base_for_paths, f'inputs.{pk}')
        minfo = core.probe(resolved_media)
        if rname == 'freeze_pose_trail' and pk == 'foreground':
            if minfo.get('kind') != 'video' or not minfo.get('has_alpha'):
                return _no_change('needs_input', 'freeze_pose_trail 强要求带真实透明 Alpha 通道的动态视频前景（ProRes 4444 .mov）。', dec=chosen)
        if rname in ('cutout_jitter_outline', 'subject_interleave_stage') and pk == 'foreground':
            if minfo.get('kind') not in ('video', 'image') or not minfo.get('has_alpha'):
                return _no_change('needs_input', f'{rname} 强要求带真实透明 Alpha 的抠像前景 foreground。', dec=chosen)
        if rname == 'text_video_knockout' and pk == 'video':
            if minfo.get('kind') != 'video':
                return _no_change('needs_input', 'text_video_knockout 需要真实本地视频作为 video 参数。', dec=chosen)
        params[pk] = resolved_media

    missing_req = [
        rk for rk in required_inputs
        if params.get(rk) is None or (isinstance(params.get(rk), str) and not str(params.get(rk)).strip())
    ]
    if rname == 'subject_interleave_stage' and not (params.get('headline') or params.get('headline_image')):
        missing_req.append('headline_or_headline_image')
    if missing_req:
        return _no_change(
            'needs_input',
            f'缺少试剪 {rname} 必需的真实输入：{", ".join(missing_req)}（绝不拿模板占位字或假路径充数）。',
            dec=chosen,
            extra={'missing_inputs': missing_req},
        )

    existing_overlays = norm_plan.get('overlays') or []
    for ov in existing_overlays:
        if ov.get('recipe') == rname and _ranges_overlap(ov['start'], ov['duration'], ov_start, ov_dur):
            return _no_change(
                'hold',
                f'原计划在 [{ov["start"]}, {round(float(ov["start"]) + float(ov["duration"]), 3)}]s 已包含同配方 {rname}，避免重复叠加。',
                dec=chosen,
            )

    used_names = {str(ov.get('name') or '') for ov in existing_overlays}
    base_name = str(inputs.get('name') or f'try_{rname}').strip() or f'try_{rname}'
    ov_name = base_name
    suffix = 2
    while ov_name in used_names:
        ov_name = f'{base_name}_{suffix}'
        suffix += 1

    requested_track = str(inputs.get('track') or '').strip()
    if requested_track:
        ov_track = requested_track
        if any(
            str(ov.get('track') or 'overlay') == ov_track and _ranges_overlap(ov['start'], ov['duration'], ov_start, ov_dur)
            for ov in existing_overlays
        ):
            return _no_change('hold', f'指定叠层轨 {ov_track!r} 在该时间窗已有其他叠层重叠。', dec=chosen)
    else:
        ov_track = 'overlay'
        idx_t = 1
        while any(
            str(ov.get('track') or 'overlay') == ov_track and _ranges_overlap(ov['start'], ov['duration'], ov_start, ov_dur)
            for ov in existing_overlays
        ):
            ov_track = f'overlay_try_{idx_t}'
            idx_t += 1

    canvas_fps = float((norm_plan.get('canvas') or {}).get('fps', 30.0))
    ov_spec = {
        'name': ov_name,
        'track': ov_track,
        'start': round(ov_start, 6),
        'duration': round(ov_dur, 6),
        'recipe': rname,
        'params': params,
    }
    overlay_recipes.validate_recipe_spec({**ov_spec, 'fps': canvas_fps})

    out_plan = copy.deepcopy(norm_plan)
    out_plan.setdefault('overlays', []).append(ov_spec)
    _insert_overlay_track_in_layer_order(out_plan, ov_track, main_track)
    t_clip = out_plan['clips'][target_plan_clip_idx]
    t_clip.setdefault('notes', [])
    if f'edit_intent = {intent}' not in t_clip['notes']:
        t_clip['notes'].append(f'edit_intent = {intent}')
    t_clip['notes'].append(
        f'try_edit_meta = ec_overlay|name={ov_name}|recipe={rname}|start={ov_spec["start"]:.3f}|end={round(ov_spec["start"] + ov_spec["duration"], 3):.3f}'
    )

    out_saved, _, warnings = _save_validated_plan(out_plan, out_p)
    return {
        'status': 'passed',
        'action': 'try-edit',
        'mode': 'ec_recipe_overlay',
        'intent': intent,
        'recipe': rname,
        'clip_index': clip_index,
        'overlay': ov_spec,
        'decision': chosen,
        'plan': str(out_saved),
        'warnings': warnings,
        'output_written': True,
    }


def run_review_edit(args):
    import edit_review
    return edit_review.record_edit_feedback(
        args.audit,
        args.feedback,
        export_path=getattr(args, 'export', None),
    )


def run_finalize(args):
    import creative_review
    return creative_review.finalize_delivery(
        args.audit,
        args.export,
        args.review,
        args.out,
    )


def run_list_fc_recipes(args):
    from openedit_engine import fc_editorial
    return fc_editorial.catalog_payload(family=getattr(args, 'family', None))


def run_inject_pause(args):
    src_p = Path(args.plan).resolve()
    plan, _, _ = core.validate_plan(src_p)
    out_plan = copy.deepcopy(plan)
    touched, window, duck_db = inject_pause_on_plan(
        out_plan,
        at=args.at,
        mode=args.mode,
        duration=args.duration,
        track=args.track,
        masking_sfx=args.masking_sfx,
    )
    out_p, norm_plan, warnings = _save_validated_plan(out_plan, args.out)
    return {
        'status': 'passed',
        'action': 'inject-pause',
        'mode': args.mode,
        'window': window,
        'duck_db': duck_db,
        'audio_items_updated': touched,
        'plan': str(out_p),
        'warnings': warnings,
    }


def run_plan_pace(args):
    src_p = Path(args.plan).resolve()
    plan, probes, _ = core.validate_plan(src_p)
    preset = args.preset
    out_plan = copy.deepcopy(plan)
    main_track = str(out_plan.get('main_track') or 'video')
    fps = float((out_plan.get('canvas') or {}).get('fps') or 25.0)
    all_clips = out_plan['clips']
    v1_indices = [i for i, c in enumerate(all_clips) if c.get('track', 'video') == main_track]
    v1 = [all_clips[i] for i in v1_indices]
    if len(v1) < 2:
        raise ValueError(f'plan-pace requires at least 2 clips on main track {main_track!r}')

    if preset == 'contrast_3s1l':
        pattern = [0.35, 0.35, 0.35, 2.0]
        cursor = float(v1[0]['start'])
        for idx, clip in enumerate(v1):
            dur = _safe_clip_dur(clip, probes, pattern[idx % len(pattern)])
            clip['start'] = round(cursor, 6)
            clip['duration'] = dur
            cursor = round(cursor + dur, 6)

    elif preset == 'decel_to_slowmo':
        if len(v1) < 5:
            raise ValueError('decel_to_slowmo requires at least 5 main-track clips (4 ramp shots + slow-mo hold)')
        ramp_frames = [12, 15, 17, 21]
        ramp_start_idx = len(v1) - 5
        cursor = float(v1[0]['start'])
        for idx, clip in enumerate(v1):
            if ramp_start_idx <= idx < len(v1) - 1:
                target = ramp_frames[idx - ramp_start_idx] / fps
                dur = _safe_clip_dur(clip, probes, target, min_dur=0.1)
            elif idx == len(v1) - 1:
                clip['speed'] = 0.5
                dur = _safe_clip_dur(clip, probes, max(2.4, float(clip['duration']) * 2.0))
            else:
                dur = float(clip['duration'])
            clip['start'] = round(cursor, 6)
            clip['duration'] = dur
            cursor = round(cursor + dur, 6)
        inject_pause_on_plan(out_plan, at=float(v1[-1]['start']), mode='audio_vacuum', duration=0.7)

    elif preset == 'trailer_accel_brake':
        cursor = float(v1[0]['start'])
        base_dur = max(0.8, float(v1[0]['duration']))
        for idx, clip in enumerate(v1[:-1]):
            target = max(0.28, base_dur * (0.78 ** idx))
            dur = _safe_clip_dur(clip, probes, target)
            clip['start'] = round(cursor, 6)
            clip['duration'] = dur
            cursor = round(cursor + dur, 6)
        blackout_s = 0.45
        drop_at = cursor
        cursor = round(cursor + blackout_s, 6)
        v1[-1]['start'] = cursor
        v1[-1]['duration'] = _safe_clip_dur(v1[-1], probes, max(2.8, float(v1[-1]['duration'])))
        inject_pause_on_plan(out_plan, at=drop_at, mode='audio_vacuum', duration=blackout_s)
        # Keep the silence pocket covering the blackout gap cleanly up to finale entrance.
        for item in out_plan.get('audio', []):
            if item.get('track', 'voice') == 'music':
                _merge_gain_window_keyframes(item, drop_at, cursor, -36.0)

    elif preset == 'prune_dead_process':
        kept = []
        pruned_gaps = set()
        saw_pruned = False
        for idx, clip in enumerate(v1):
            ed = clip.get('editorial') or {}
            role = ed.get('role')
            is_middle = 0 < idx < len(v1) - 1
            if is_middle and role in ('transit', 'prep'):
                saw_pruned = True
                continue
            if role == 'info':
                clip['duration'] = _safe_clip_dur(clip, probes, min(2.0, float(clip['duration'])))
            if saw_pruned:
                pruned_gaps.add(len(kept))
                saw_pruned = False
            kept.append(clip)
        if not kept:
            raise ValueError('prune_dead_process removed all clips')
        cursor = float(v1[0]['start'])
        for k_idx, clip in enumerate(kept):
            clip['start'] = round(cursor, 6)
            dur = float(clip['duration'])
            if k_idx in pruned_gaps and k_idx > 0 and dur >= 0.8 and float(kept[k_idx - 1]['duration']) >= 0.8 and 'transition' not in clip:
                clip['transition'] = {'name': 'Cross Dissolve', 'duration': 0.5, 'edge': 'in'}
            cursor = round(cursor + dur, 6)
        others = [c for i, c in enumerate(all_clips) if i not in set(v1_indices)]
        out_plan['clips'] = kept + others

    elif preset == 'scene_group_order':
        groups = []
        group_map = {}
        for idx, clip in enumerate(v1):
            ed = clip.get('editorial') or {}
            sid = ed.get('scene_id') or f'__untagged_{idx}'
            if sid not in group_map:
                group_map[sid] = []
                groups.append(group_map[sid])
            group_map[sid].append(clip)
        reverse_scale = (args.scale_syntax == 'establish_to_detail')
        reordered = []
        for grp in groups:
            grp_sorted = sorted(
                grp,
                key=lambda c: SCALE_ORDER.get((c.get('editorial') or {}).get('shot_scale', ''), 3),
                reverse=reverse_scale,
            )
            reordered.extend(grp_sorted)
        cursor = float(v1[0]['start'])
        for clip in reordered:
            clip['start'] = round(cursor, 6)
            cursor = round(cursor + float(clip['duration']), 6)
        others = [c for i, c in enumerate(all_clips) if i not in set(v1_indices)]
        out_plan['clips'] = reordered + others
    else:
        raise ValueError(f'Unsupported preset: {preset}')

    out_plan.setdefault('notes', []).append(f'Pacing transformed via editorial-ops plan-pace ({preset}).')
    out_p, norm_plan, warnings = _save_validated_plan(out_plan, args.out)
    return {
        'status': 'passed',
        'action': 'plan-pace',
        'preset': preset,
        'clip_count': len([c for c in norm_plan['clips'] if c.get('track', 'video') == main_track]),
        'plan': str(out_p),
        'warnings': warnings,
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='action', required=True)

    p_mc = sub.add_parser('match-cut-align', help='Find best match-cut frame alignment across motion, shape IoU, and tone')
    p_mc.add_argument('--clip-a', required=True)
    p_mc.add_argument('--clip-b', required=True)
    p_mc.add_argument('--out-a', type=float, required=True)
    p_mc.add_argument('--in-b', type=float, required=True)
    p_mc.add_argument('--window-frames', type=int, default=12)
    p_mc.add_argument('--fps', type=float, default=25.0)
    p_mc.add_argument('--out', default=None)

    p_ms = sub.add_parser('multicam-sync', help='Sync multiple cameras via SMPTE timecode or GCC-PHAT audio cross-correlation')
    p_ms.add_argument('--inputs', nargs='+', required=True)
    p_ms.add_argument('--camera-ids', default=None)
    p_ms.add_argument('--max-search-sec', type=float, default=30.0)
    p_ms.add_argument('--out', required=True)

    p_sw = sub.add_parser('multicam-switch', help='Assemble multicam edit-plan.json from speaker segments and sync offsets')
    p_sw.add_argument('--sync-json', required=True)
    p_sw.add_argument('--segments-json', required=True)
    p_sw.add_argument('--speaker-map', required=True)
    p_sw.add_argument('--audio-mode', choices=('afv', 'master_lock'), default='master_lock')
    p_sw.add_argument('--min-hold', type=float, default=2.0)
    p_sw.add_argument('--master-audio', default=None)
    p_sw.add_argument('--width', type=int, default=1920)
    p_sw.add_argument('--height', type=int, default=1080)
    p_sw.add_argument('--fps', type=float, default=25.0)
    p_sw.add_argument('--name', default=None)
    p_sw.add_argument('--out', required=True)

    p_ip = sub.add_parser('inject-pause', help='Inject rhythmic BGM dropout/breather/vacuum keyframes into a new edit plan')
    p_ip.add_argument('--plan', required=True)
    p_ip.add_argument('--out', required=True)
    p_ip.add_argument('--at', type=float, required=True)
    p_ip.add_argument('--mode', choices=tuple(PAUSE_DEFAULTS), required=True)
    p_ip.add_argument('--duration', type=float, default=None)
    p_ip.add_argument('--track', default='music')
    p_ip.add_argument('--masking-sfx', default=None)

    p_pp = sub.add_parser('plan-pace', help='Reshape main-track timeline pacing/order via proven editorial formulas')
    p_pp.add_argument('--plan', required=True)
    p_pp.add_argument('--out', required=True)
    p_pp.add_argument('--preset', choices=('contrast_3s1l', 'decel_to_slowmo', 'trailer_accel_brake', 'prune_dead_process', 'scene_group_order'), required=True)
    p_pp.add_argument('--scale-syntax', choices=('detail_to_reveal', 'establish_to_detail'), default='detail_to_reveal')

    p_te = sub.add_parser('try-edit', help='Generate a validated non-destructive candidate edit plan from a natural-language viewer goal')
    p_te.add_argument('--plan', required=True)
    p_te.add_argument('--out', required=True)
    p_te.add_argument('--brief', required=True)
    p_te.add_argument('--clip-index', type=int, default=0)
    p_te.add_argument('--inputs', default=None)

    p_re = sub.add_parser('review-edit', help='Record verified Agent visual observation or explicit user feedback into an audit directory')
    p_re.add_argument('--audit', required=True)
    p_re.add_argument('--feedback', required=True)
    p_re.add_argument('--export', default=None)

    p_fin = sub.add_parser('finalize', help='Verify technical/creative integrity plus 6-role human review and emit a new delivery receipt')
    p_fin.add_argument('--audit', required=True)
    p_fin.add_argument('--export', required=True)
    p_fin.add_argument('--review', required=True)
    p_fin.add_argument('--out', required=True)

    p_lfc = sub.add_parser('list-fc-recipes', help='List the 36 executable FilmCraft editorial recipes by family with preconditions and input schemas')
    p_lfc.add_argument('--family', choices=('narrative', 'emotion', 'transition', 'rhythm', 'audiovisual', 'information'), default=None)

    args = parser.parse_args(argv)
    try:
        if args.action == 'match-cut-align':
            rep = match_cut_align(
                args.clip_a, args.clip_b,
                out_a=args.out_a, in_b=args.in_b,
                window_frames=args.window_frames, fps=args.fps, out_json=args.out,
            )
        elif args.action == 'multicam-sync':
            rep = multicam_sync(
                args.inputs, camera_ids=args.camera_ids,
                max_search_sec=args.max_search_sec, out_path=args.out,
            )
        elif args.action == 'multicam-switch':
            rep = multicam_switch(
                args.sync_json, args.segments_json, args.speaker_map,
                audio_mode=args.audio_mode, min_hold=args.min_hold,
                master_audio=args.master_audio, width=args.width, height=args.height,
                fps=args.fps, name=args.name, out_path=args.out,
            )
        elif args.action == 'inject-pause':
            rep = run_inject_pause(args)
        elif args.action == 'plan-pace':
            rep = run_plan_pace(args)
        elif args.action == 'try-edit':
            rep = run_try_edit(args)
        elif args.action == 'review-edit':
            rep = run_review_edit(args)
        elif args.action == 'finalize':
            rep = run_finalize(args)
        elif args.action == 'list-fc-recipes':
            rep = run_list_fc_recipes(args)
        else:
            raise ValueError(f'Unknown action: {args.action}')
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
