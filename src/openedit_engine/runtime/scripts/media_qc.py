"""Locate black, frozen and silent intervals in a finished local media file."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys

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


def scan_media(input_path, *, min_black=DEFAULT_THRESHOLDS['min_black'], min_freeze=DEFAULT_THRESHOLDS['min_freeze'],
               min_silence=DEFAULT_THRESHOLDS['min_silence'], silence_db=DEFAULT_THRESHOLDS['silence_db']):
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
    args = parser.parse_args(argv)
    try:
        core.emit(scan_media(args.input, min_black=args.min_black, min_freeze=args.min_freeze,
                             min_silence=args.min_silence, silence_db=args.silence_db))
        return 0
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        core.emit({'status': 'failed', 'operation': 'media-qc', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
