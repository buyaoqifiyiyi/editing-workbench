"""Deterministic editorial thinking & assembly ops: match-cut alignment, multicam sync/switch, pause injection, and pacing reshapers."""
import argparse
import copy
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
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


def _decode_mono_audio(media_path, duration_s, sr=16000):
    """Decode bounded mono float32 PCM at sr Hz via FFmpeg."""
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-t', f'{float(duration_s):.3f}', '-i', str(media_path),
        '-vn', '-sn', '-dn', '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-',
    ]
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
    out_p = Path(out_path).resolve()
    if out_p.exists() or out_p.is_symlink():
        raise ValueError(f'Output plan already exists: {out_p}')
    tmp_p = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', suffix='.json', dir=out_p.parent, delete=False) as fh:
            tmp_p = Path(fh.name)
            json.dump(plan_dict, fh, ensure_ascii=False, indent=2)
        norm_plan, _, warnings = core.validate_plan(tmp_p)
    finally:
        if tmp_p is not None:
            tmp_p.unlink(missing_ok=True)
    core.write_json(out_p, norm_plan)
    return out_p, norm_plan, warnings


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
        else:
            raise ValueError(f'Unknown action: {args.action}')
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
