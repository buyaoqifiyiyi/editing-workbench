"""Locate black, frozen and silent intervals in a finished local media file."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import numpy as np

import runtime_core as core


DEFAULT_THRESHOLDS = {'min_black': 0.5, 'min_freeze': 2.0, 'min_silence': 0.75, 'silence_db': -50.0}
EVENTS = {'black': 'black', 'freeze': 'freezedetect.freeze', 'silence': 'silence'}


def _primary_stream(streams, kind):
    candidates = [stream for stream in streams if stream.get('codec_type') == kind
                  and not stream.get('disposition', {}).get('attached_pic')
                  and not stream.get('disposition', {}).get('timed_thumbnails')]
    if not candidates:
        return None
    return min(candidates, key=lambda stream: (not stream.get('disposition', {}).get('default'), stream['index']))['index']


def _intervals(log, kind, minimum, stream_end):
    key = f'lavfi.{EVENTS[kind]}'
    start = None
    spans = []

    def add(end, *, end_at_eof):
        duration = end - start
        if duration + 0.000001 >= minimum:
            spans.append({'start_s': round(start, 6), 'end_s': round(end, 6), 'duration_s': round(duration, 6),
                          'end_at_eof': end_at_eof})

    for line in log.splitlines():
        name, _, value = line.partition('=')
        if name not in (f'{key}_start', f'{key}_end'):
            continue
        timestamp = float(value)
        if not math.isfinite(timestamp):
            raise ValueError(f'Invalid {kind} timestamp: {value}')
        timestamp = max(0.0, min(timestamp, stream_end))
        if name.endswith('_start'):
            if start is not None:
                raise ValueError(f'{kind} detector emitted a second start before the previous interval ended')
            start = timestamp
        elif start is not None:
            add(timestamp, end_at_eof=False)
            start = None
    if start is not None:
        add(stream_end, end_at_eof=True)
    return spans


def _scan(ffmpeg, target, stream_index, media_type, filters, minimums):
    if stream_index is None:
        return {kind: {'status': 'not_applicable', 'stream_index': None, 'stream_end_s': None, 'intervals': []}
                for kind in minimums}

    is_video = media_type == 'video'
    printer = 'metadata' if is_video else 'ametadata'
    for kind in minimums:
        for edge in ('start', 'end'):
            # A separate pipe from -progress keeps frame metadata and timing summaries independent.
            filters.append(f"{printer}=mode=print:key=lavfi.{EVENTS[kind]}_{edge}:file='pipe\\:2':direct=1")
    filter_args = ['-vf' if is_video else '-af', ','.join(filters)]
    if is_video:
        filter_args.extend(['-fps_mode', 'passthrough', '-enc_time_base:v', 'filter'])
    scanned = core.run([
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-nostats', '-xerror', '-progress', 'pipe:1',
        '-protocol_whitelist', 'file', '-i', target, '-map', f'0:{stream_index}', *filter_args, '-f', 'null', '-',
    ], timeout=1800)
    progress = dict(line.split('=', 1) for line in scanned.stdout.splitlines() if '=' in line)
    end_us = progress.get('out_time_us', '')
    if progress.get('progress') != 'end' or not end_us.isdecimal() or int(end_us) <= 0:
        raise ValueError(f'FFmpeg returned no decoded end time for {media_type} stream {stream_index}')
    stream_end = int(end_us) / 1_000_000
    result = {}
    for kind, minimum in minimums.items():
        intervals = _intervals(scanned.stderr, kind, minimum, stream_end)
        result[kind] = {'status': 'attention' if intervals else 'passed', 'stream_index': stream_index,
                        'stream_end_s': stream_end, 'intervals': intervals}
    return result


def _parse_fps_str(rate_text):
    if not rate_text or '/' not in str(rate_text):
        try:
            val = float(rate_text)
            return val if math.isfinite(val) and val > 0 else 0.0
        except (TypeError, ValueError):
            return 0.0
    num, den = str(rate_text).split('/', 1)
    try:
        n_val, d_val = float(num), float(den)
        return n_val / d_val if d_val > 0 and n_val > 0 else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def scan_ai_residue(input_path, *, max_frames=3600):
    """Scan a local video at native FPS (capped by max_frames) for 1-2f AI residue, blend cuts, half-black edges, and freezes."""
    target = core.local_media_path(str(input_path), Path.cwd(), 'AI residue scan input')
    max_frames = int(core.number(max_frames, 'max_frames', 30, 36000))
    probed = core.run([
        core.tool('ffprobe'), '-v', 'error', '-protocol_whitelist', 'file', '-show_entries',
        'format=duration:stream=index,codec_type,r_frame_rate,avg_frame_rate,duration:stream_disposition=default,attached_pic,timed_thumbnails',
        '-of', 'json', target,
    ])
    pdata = json.loads(probed.stdout or '{}')
    streams = pdata.get('streams', [])
    v_idx = _primary_stream(streams, 'video')
    if v_idx is None:
        return {
            'status': 'not_applicable',
            'native_fps': None,
            'scan_fps': None,
            'sampled_at_native_fps': False,
            'scanned_frames': 0,
            'residue_frames': [],
            'blend_cut_frames': [],
            'half_black_frames': [],
            'internal_cuts': [],
            'head_freeze_frames': 0,
            'tail_freeze_frames': 0,
            'safe_in_s': 0.0,
            'safe_out_s': 0.0,
            'advisory_notes': [],
        }

    v_stream = next(s for s in streams if s['index'] == v_idx)
    native_fps = _parse_fps_str(v_stream.get('avg_frame_rate')) or _parse_fps_str(v_stream.get('r_frame_rate')) or 24.0
    raw_dur = v_stream.get('duration') or (pdata.get('format') or {}).get('duration')
    try:
        dur_s = float(raw_dur) if raw_dur is not None else 0.0
    except (TypeError, ValueError):
        dur_s = 0.0

    sampled_native = True
    scan_fps = native_fps
    if dur_s > 0.0 and dur_s * native_fps > max_frames:
        scan_fps = max(1.0, max_frames / dur_s)
        sampled_native = False

    ffmpeg = core.tool('ffmpeg')
    vf = 'scale=160:90,format=gray' if sampled_native else f'fps={scan_fps:.6f},scale=160:90,format=gray'
    cmd = [
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-protocol_whitelist', 'file',
        '-i', target, '-map', f'0:{v_idx}', '-vf', vf, '-f', 'rawvideo', '-pix_fmt', 'gray', '-',
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        timeout=300,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    frame_bytes = 160 * 90
    raw = proc.stdout or b''
    n_frames = len(raw) // frame_bytes
    if n_frames < 3:
        dur_est = round(n_frames / scan_fps, 3) if n_frames else 0.0
        return {
            'status': 'passed',
            'native_fps': round(native_fps, 3),
            'scan_fps': round(scan_fps, 3),
            'sampled_at_native_fps': sampled_native,
            'scanned_frames': int(n_frames),
            'residue_frames': [],
            'blend_cut_frames': [],
            'half_black_frames': [],
            'internal_cuts': [],
            'head_freeze_frames': 0,
            'tail_freeze_frames': 0,
            'safe_in_s': 0.0,
            'safe_out_s': dur_est,
            'advisory_notes': [],
        }

    frames_u8 = np.frombuffer(raw[:n_frames * frame_bytes], dtype=np.uint8).reshape(n_frames, 90, 160)
    frames = frames_u8.astype(np.float32)
    d1 = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2))
    d2 = np.mean(np.abs(frames[2:] - frames[:-2]), axis=(1, 2))
    d3 = np.mean(np.abs(frames[3:] - frames[:-3]), axis=(1, 2)) if n_frames >= 4 else np.empty(0, dtype=np.float32)

    med = float(np.median(d1))
    p75 = float(np.percentile(d1, 75))
    spike_thresh = max(18.0, med * 4.5, p75 * 2.5)
    cut_thresh = max(24.0, med * 5.0, p75 * 3.0)

    head_pairs = 0
    for val in d1:
        if float(val) < 0.45:
            head_pairs += 1
        else:
            break
    head_freeze = (head_pairs + 1) if head_pairs > 0 else 0

    tail_pairs = 0
    for val in d1[::-1]:
        if float(val) < 0.45:
            tail_pairs += 1
        else:
            break
    tail_freeze = (tail_pairs + 1) if tail_pairs > 0 else 0

    if head_freeze >= n_frames:
        safe_in_s = 0.0
        safe_out_s = round(n_frames / scan_fps, 3)
    else:
        in_f = head_freeze + 1 if head_freeze > 0 else 0
        out_f = (n_frames - tail_freeze - 1) if tail_freeze > 0 else n_frames
        if in_f >= out_f:
            in_f = min(head_freeze, n_frames - 1)
            out_f = max(in_f, n_frames - tail_freeze)
        safe_in_s = round(in_f / scan_fps, 3)
        safe_out_s = round(max(safe_in_s, out_f / scan_fps), 3)

    residue_frames = []
    residue_indices = set()
    for i in range(1, n_frames - 1):
        di_in = float(d1[i - 1])
        di_out = float(d1[i])
        span = float(d2[i - 1])
        if di_in >= spike_thresh and di_out >= spike_thresh and span <= 0.45 * min(di_in, di_out):
            residue_frames.append({
                'frame': i,
                'span_frames': 1,
                'time_s': round(i / scan_fps, 3),
                'diff_in': round(di_in, 2),
                'diff_out': round(di_out, 2),
            })
            residue_indices.add(i)

    for i in range(1, n_frames - 2):
        if i in residue_indices or (i + 1) in residue_indices:
            continue
        di_in = float(d1[i - 1])
        di_mid = float(d1[i])
        di_out = float(d1[i + 1])
        span3 = float(d3[i - 1])
        edge_min = min(di_in, di_out)
        if di_in >= spike_thresh and di_out >= spike_thresh and span3 <= 0.45 * edge_min and di_mid <= 0.5 * edge_min:
            residue_frames.append({
                'frame': i,
                'span_frames': 2,
                'time_s': round(i / scan_fps, 3),
                'diff_in': round(di_in, 2),
                'diff_out': round(di_out, 2),
            })
            residue_indices.update((i, i + 1))

    residue_frames.sort(key=lambda item: item['frame'])

    blend_candidates = []
    for i in range(1, n_frames - 1):
        if i in residue_indices:
            continue
        di_in = float(d1[i - 1])
        di_out = float(d1[i])
        cross = float(d2[i - 1])
        if cross >= cut_thresh and di_in >= 8.0 and di_out >= 8.0:
            blend_err = float(np.mean(np.abs(frames[i] - 0.5 * (frames[i - 1] + frames[i + 1]))))
            if blend_err <= 0.55 * min(di_in, di_out):
                blend_candidates.append({
                    'frame': i,
                    'time_s': round(i / scan_fps, 3),
                    'blend_error': round(blend_err, 2),
                    'cross_diff': round(cross, 2),
                })

    # Suppress runs of >= 3 consecutive candidate frames so intentional cross-dissolves are not flagged.
    blend_cut_frames = []
    run = []
    for item in blend_candidates:
        if not run or item['frame'] == run[-1]['frame'] + 1:
            run.append(item)
        else:
            if len(run) <= 2:
                blend_cut_frames.extend(run)
            run = [item]
    if run and len(run) <= 2:
        blend_cut_frames.extend(run)
    blend_indices = {item['frame'] for item in blend_cut_frames}

    half_candidates = {'left': [], 'right': [], 'top': [], 'bottom': []}
    slices = {
        'left': (slice(None), slice(0, 80)),
        'right': (slice(None), slice(80, 160)),
        'top': (slice(0, 45), slice(None)),
        'bottom': (slice(45, 90), slice(None)),
    }
    opposite = {'left': 'right', 'right': 'left', 'top': 'bottom', 'bottom': 'top'}
    for i in range(n_frames):
        fr = frames[i]
        for side, (ys, xs) in slices.items():
            sub = fr[ys, xs]
            if float(np.mean(sub)) < 6.0 and float(np.percentile(sub, 90)) < 12.0:
                oys, oxs = slices[opposite[side]]
                opp = fr[oys, oxs]
                opp_mean = float(np.mean(opp))
                if opp_mean > 40.0:
                    half_candidates[side].append({
                        'frame': i,
                        'time_s': round(i / scan_fps, 3),
                        'side': side,
                        'opposite_mean': round(opp_mean, 1),
                    })
    half_black_frames = []
    for side, items in half_candidates.items():
        if items and len(items) < 0.25 * n_frames:
            half_black_frames.extend(items)
    half_black_frames.sort(key=lambda item: (item['frame'], item['side']))

    internal_cuts = []
    for i in range(n_frames - 1):
        fr_idx = i + 1
        if fr_idx in residue_indices or i in residue_indices or fr_idx in blend_indices or i in blend_indices:
            continue
        di = float(d1[i])
        if di >= cut_thresh and (i + 2 >= n_frames or float(d2[i]) >= 0.65 * di):
            internal_cuts.append({
                'frame': fr_idx,
                'time_s': round(fr_idx / scan_fps, 3),
                'diff': round(di, 2),
            })

    advisory_notes = []
    if head_freeze >= 4:
        advisory_notes.append('head_freeze_over_3_frames')
    if tail_freeze >= 4:
        advisory_notes.append('tail_freeze_over_3_frames')
    if internal_cuts:
        advisory_notes.append('internal_cuts_detected')

    attention = bool(residue_frames or blend_cut_frames or half_black_frames)
    return {
        'status': 'attention' if attention else 'passed',
        'native_fps': round(native_fps, 3),
        'scan_fps': round(scan_fps, 3),
        'sampled_at_native_fps': sampled_native,
        'scanned_frames': int(n_frames),
        'residue_frames': residue_frames,
        'blend_cut_frames': blend_cut_frames,
        'half_black_frames': half_black_frames,
        'internal_cuts': internal_cuts,
        'head_freeze_frames': int(head_freeze),
        'tail_freeze_frames': int(tail_freeze),
        'safe_in_s': safe_in_s,
        'safe_out_s': safe_out_s,
        'advisory_notes': advisory_notes,
    }


def scan_media(input_path, *, min_black=DEFAULT_THRESHOLDS['min_black'], min_freeze=DEFAULT_THRESHOLDS['min_freeze'],
               min_silence=DEFAULT_THRESHOLDS['min_silence'], silence_db=DEFAULT_THRESHOLDS['silence_db'],
               ai_residue=False):
    """Scan the default (or first) real video and audio streams on the same media timeline."""
    target = core.local_media_path(str(input_path), Path.cwd(), 'media QC input')
    min_black = core.number(min_black, 'min_black', 0.000001)
    min_freeze = core.number(min_freeze, 'min_freeze', 0.000001)
    min_silence = core.number(min_silence, 'min_silence', 0.000001)
    silence_db = core.number(silence_db, 'silence_db', -120, 0)
    probed = core.run([
        core.tool('ffprobe'), '-v', 'error', '-protocol_whitelist', 'file', '-show_entries',
        'stream=index,codec_type:stream_disposition=default,attached_pic,timed_thumbnails', '-of', 'json', target,
    ])
    streams = json.loads(probed.stdout).get('streams', [])
    video = _primary_stream(streams, 'video')
    audio = _primary_stream(streams, 'audio')
    if video is None and audio is None:
        raise ValueError('Media QC requires a video or audio stream')

    ffmpeg = core.tool('ffmpeg')
    checks = _scan(ffmpeg, target, video, 'video', [
        'blackdetect=d=0:pic_th=0.98:pix_th=0.10', f'freezedetect=n=-60dB:d={min_freeze:.6f}',
    ], {'black': min_black, 'freeze': min_freeze})
    checks.update(_scan(ffmpeg, target, audio, 'audio', [f'silencedetect=n={silence_db:.6f}dB:d={min_silence:.6f}'],
                        {'silence': min_silence}))
    if ai_residue:
        checks['ai_residue'] = scan_ai_residue(target)
    attention = any(result['status'] == 'attention' for result in checks.values())
    return {'status': 'attention' if attention else 'passed', 'operation': 'media-qc', 'input': target,
            'thresholds': {'min_black': min_black, 'min_freeze': min_freeze, 'min_silence': min_silence,
                           'silence_db': silence_db}, 'checks': checks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='Local audio or video file to scan')
    for name, default in DEFAULT_THRESHOLDS.items():
        parser.add_argument('--' + name.replace('_', '-'), type=float, default=default,
                            help=f'Detection threshold (default {default})')
    parser.add_argument('--ai-residue', action='store_true',
                        help='Scan native frames for 1-2f AI residue, blend cuts, half-black frames, and head/tail freezes')
    args = parser.parse_args(argv)
    try:
        core.emit(scan_media(args.input, min_black=args.min_black, min_freeze=args.min_freeze,
                             min_silence=args.min_silence, silence_db=args.silence_db,
                             ai_residue=args.ai_residue))
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        core.emit({'status': 'failed', 'operation': 'media-qc', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
