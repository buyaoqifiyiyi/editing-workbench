"""Exercise FilmCraft's catalog transitions through the public headless tools."""
import json
from pathlib import Path
from tempfile import mkdtemp
import wave

import numpy as np
from PIL import Image

from file_hash import sha256
import runtime_core as core


FPS = 24
WIDTH, HEIGHT = 160, 90
SOURCE_SECONDS = 2
CLIP_FRAMES = 12
SOURCE_IN = 12
TRANSITION_FRAMES = 8
HALF = TRANSITION_FRAMES // 2
FRAME_TICKS = core.TICKS_PER_SEC // FPS
BATCH_SIZE = 12
SAMPLE_RATE = 48000
TONES = (440, 1000)


def _tool(tool, **arguments):
    return {'tool': tool, 'arguments': arguments}


def _command(command_id, **params):
    return _tool('command_run', id=command_id, params=params)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _ffmpeg(*args):
    return core.run([core.tool('ffmpeg'), '-hide_banner', '-nostdin', '-v', 'error', '-xerror', *args])


def _sources(work, kind):
    if kind == 'Video':
        patterns = (
            'color=0xed3027,drawbox=x=8:y=8:w=60:h=25:color=yellow:t=fill,'
            'drawbox=x=105:y=56:w=20:h=22:color=black:t=fill',
            'color=0x2058e5,drawbox=x=93:y=48:w=59:h=33:color=cyan:t=fill,'
            'drawbox=x=30:y=15:w=32:h=15:color=white:t=fill',
        )
        paths = [work / 'outgoing.mp4', work / 'incoming.mp4']
        for pattern, path in zip(patterns, paths):
            color, boxes = pattern.split(',', 1)
            recipe = f'{color}:s={WIDTH}x{HEIGHT}:r={FPS}:d={SOURCE_SECONDS},{boxes}'
            _ffmpeg('-f', 'lavfi', '-i', recipe, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-threads', 1, path)
    else:
        paths = [work / 'outgoing.wav', work / 'incoming.wav']
        for frequency, path in zip(TONES, paths):
            recipe = f'sine=frequency={frequency}:sample_rate={SAMPLE_RATE}:duration={SOURCE_SECONDS}'
            _ffmpeg('-f', 'lavfi', '-i', recipe, path)
    return paths


def _export(path, kind, count):
    first = CLIP_FRAMES - HALF
    last = (2 * count - 1) * CLIP_FRAMES + HALF
    video = kind == 'Video'
    return _command('file.exportMedia', path=str(path), format='h264' if video else 'wav',
                    range='custom', startSeconds=first / FPS, endSeconds=last / FPS,
                    wait=True, audio=not video, crf=12, hardwareEncoding='off')


def _decode(path, receipt, kind, count):
    video = kind == 'Video'
    frames = 2 * (count - 1) * CLIP_FRAMES + TRANSITION_FRAMES
    samples = frames * SAMPLE_RATE // FPS
    _require(receipt['result']['frames'] == (frames if video else samples) and not receipt['offlineMedia']
             and Path(receipt['result']['path']).resolve() == path and path.stat().st_size > 0,
             f'Unexpected native export receipt: {receipt}')
    if video:
        raw = path.with_suffix('.rgb')
        try:
            _ffmpeg('-i', path, '-map', '0:v:0', '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24',
                    '-threads', 1, '-f', 'rawvideo', raw)
            pixels = np.fromfile(raw, dtype=np.uint8)
        finally:
            raw.unlink(missing_ok=True)
        _require(pixels.size == frames * HEIGHT * WIDTH * 3, f'Wrong decoded video frame count in {path.name}')
        return pixels.reshape(frames, HEIGHT, WIDTH, 3)

    _ffmpeg('-i', path, '-map', '0:a:0', '-f', 'null', '-')
    with wave.open(str(path), 'rb') as stream:
        _require((stream.getnchannels(), stream.getsampwidth(), stream.getframerate(), stream.getnframes())
                 == (2, 2, SAMPLE_RATE, samples), f'Wrong decoded WAV layout in {path.name}: {stream.getparams()}')
        audio = np.frombuffer(stream.readframes(samples), dtype='<i2')
    _require(audio.size == samples * 2, f'Truncated PCM payload in {path.name}')
    return audio.reshape(samples, 2)


def _video_evidence(frames, hard_cut, preview):
    # Compare every transition frame with the corresponding frame of the hard cut.
    delta = np.abs(frames.astype(np.int16) - hard_cut).mean(axis=(1, 2, 3))
    preview_frames = (1, HALF, TRANSITION_FRAMES - 2)
    Image.fromarray(np.concatenate([frames[i] for i in preview_frames], axis=1)).save(preview)
    _require(delta.max() > 3, f'Rendered video matches a hard cut (largest RGB MAE {delta.max():.3f})')
    return {'preview_png': str(preview), 'preview_frame_offsets': list(preview_frames),
            'hard_cut_rgb_mae': delta.round(3).tolist()}


def _audio_evidence(samples):
    per_frame = SAMPLE_RATE // FPS
    windows = samples[:, 0].reshape(TRANSITION_FRAMES, per_frame)
    phases = 2j * np.pi * np.outer(np.arange(per_frame) / SAMPLE_RATE, TONES)
    gains = np.abs(windows @ np.exp(-phases)) * (2 / per_frame)
    _require(gains[0, 0] > 2 * gains[0, 1] and gains[-1, 1] > 2 * gains[-1, 0]
             and np.any(np.min(gains[1:-1], axis=1) > 250),
             f'Render did not crossfade the outgoing and incoming tones: {gains.round().tolist()}')
    return {'sample_rate': SAMPLE_RATE, 'samples': len(samples), 'tone_hz': list(TONES),
            'tone_amplitudes_by_frame': gains.round(1).tolist()}


def _verify_transition(track, native_id, instance, clip_ids, items, cut):
    first, second = (track['items'][i] for i in range(cut // CLIP_FRAMES - 1, cut // CLIP_FRAMES + 1))
    _require([first['clip'], second['clip']] == clip_ids and [first['item'], second['item']] == items
             and first['startFrame'] == cut - CLIP_FRAMES and second['endFrame'] == cut + CLIP_FRAMES
             and first['endFrame'] == second['startFrame'] == cut,
             f'Reopened clips do not meet at frame {cut}')
    handles = [SOURCE_SECONDS * core.TICKS_PER_SEC - first['sourceOut'], second['sourceIn']]
    _require(min(handles) >= HALF * FRAME_TICKS, f'Insufficient source handles at frame {cut}: {handles}')
    matches = [row for row in track['transitions'] if row['id'] == instance]
    _require(len(matches) == 1, f'Reopened timeline lost transition instance {instance}')
    transition, = matches
    _require(transition['effect'] == native_id and [transition['from'], transition['to']] == clip_ids
             and transition['align'] == 'center' and transition['start'] == (cut - HALF) * FRAME_TICKS
             and transition['duration'] == TRANSITION_FRAMES * FRAME_TICKS,
             f'Reopened transition did not match {native_id} at frame {cut}: {transition}')
    return {'transition': transition, 'clip_ids': clip_ids, 'cut_frame': cut,
            'source_handle_ticks': handles, 'transition_frames': [cut - HALF, cut + HALF]}


def verify(run, work_dir, catalog):
    """Save, reopen and render each native transition, returning evidence keyed by its catalog ID."""
    root = Path(work_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(dir=root, prefix='fc-transitions-'))
    cases, renders = {}, {}

    def call(*calls, project=None):
        results = run('filmcraft', list(calls), project=str(project) if project is not None else None)
        _require(isinstance(results, list) and len(results) == len(calls),
                 'Native runner must return one ordered result per call')
        return results

    def check_kind(kind, ids):
        video = kind == 'Video'
        prefix = kind.lower()
        seed = work / f'{prefix}-media.fcproj'
        track = 'V1' if video else 'A1'

        def place(count, base):
            placements = [_command('timeline.place', item=items[i % 2], track=track, frame=i * CLIP_FRAMES,
                                   sourceIn={'frame': SOURCE_IN}, duration={'frame': CLIP_FRAMES},
                                   insert=False, video=video, audio=not video)
                          for i in range(2 * count)]
            *results, _ = call(*placements, _command('file.saveAs', path=str(base)), project=seed)
            _require(base.is_file() and all(len(row['clips']) == 1 for row in results),
                     'Failed to save one clip per fixture placement')
            return [row['clips'][0] for row in results]

        def check_batch(group, offset):
            name = f'{prefix}-{offset + 1:03d}-{len(group):02d}'
            base = work / f'{name}-cut.fcproj'
            edited = work / f'{name}.fcproj'
            output = work / (f'{name}.mp4' if video else f'{name}.wav')
            stage = 'place'
            try:
                clips = place(len(group), base)
                stage = 'apply/save'
                edits = [_command(f'sequence.apply{kind}Transition', clip=clips[2 * i + 1], effect=native_id,
                                  frames=TRANSITION_FRAMES, edge='in', align='center')
                         for i, native_id in enumerate(group)]
                *applied, _ = call(*edits, _command('file.saveAs', path=str(edited)), project=base)
                _require(edited.is_file(), 'Transition project was not saved')
                stage = 'reopen/render'
                seq, receipt = call(_tool('sequence_inspect'), _export(output, kind, len(group)), project=edited)
                saved_track, = seq[prefix]
                _require(seq['id'] == sequence['sequence'], 'Reopened the wrong sequence')
                stage = 'decode'
                decoded = _decode(output, receipt, kind, len(group))
                renders[name] = {'path': str(output), 'sha256': sha256(output), 'strict_decode': 'passed',
                                 'project': str(edited), 'hard_cut_project': str(base),
                                 'timeline_start_frame': CLIP_FRAMES - HALF}
            except Exception as exc:
                # A failed call aborts craft-tools. Rebuild in smaller groups to isolate its exact ID.
                if len(group) > 1:
                    middle = len(group) // 2
                    check_batch(group[:middle], offset)
                    check_batch(group[middle:], offset + middle)
                else:
                    cases[group[0]] = {'status': 'failed', 'stage': stage,
                                       'error': f'{type(exc).__name__}: {exc}'}
                return

            for i, native_id in enumerate(group):
                cut = (2 * i + 1) * CLIP_FRAMES
                start = i * 2 * CLIP_FRAMES
                row = {'kind': kind + 'Transition', 'render': name, 'output_start_frame': start}
                stage = 'reopen'
                try:
                    row.update(_verify_transition(saved_track, native_id, applied[i]['transition'],
                                                  clips[2 * i:2 * i + 2], items, cut))
                    stage = 'output'
                    if video:
                        preview = work / f'{name}-{i + 1:02d}.png'
                        row.update(_video_evidence(decoded[start:start + TRANSITION_FRAMES], hard_cut, preview))
                    else:
                        per_frame = SAMPLE_RATE // FPS
                        row.update(_audio_evidence(decoded[start * per_frame:(start + TRANSITION_FRAMES) * per_frame]))
                    row['status'] = 'passed'
                except Exception as exc:
                    row.update(status='failed', stage=stage, error=f'{type(exc).__name__}: {exc}')
                cases[native_id] = row

        try:
            paths = _sources(work, kind)
            _, sequence, media, _ = call(
                _command('file.newProject', name=f'{kind} transition fixtures'),
                _command('file.newSequence', name=f'{kind} transitions', width=WIDTH, height=HEIGHT,
                         fps=FPS, video=1, audio=1),
                _tool('media_import', paths=[str(path) for path in paths]),
                _command('file.saveAs', path=str(seed)),
            )
            items = media['items']
            _require(not media['errors'] and len(set(items)) == 2 and seed.is_file(),
                     f'Fixture media did not import and save: {media}')
            if video:
                reference = work / 'hard-cut.fcproj'
                path = work / 'hard-cut.mp4'
                place(1, reference)
                receipt, = call(_export(path, kind, 1), project=reference)
                hard_cut = _decode(path, receipt, kind, 1).astype(np.int16)
                _require(np.abs(hard_cut[0] - hard_cut[-1]).mean() > 50,
                         'Hard-cut reference did not show the two different plates')
                renders['hard-cut'] = {'path': str(path), 'project': str(reference),
                                       'sha256': sha256(path), 'strict_decode': 'passed'}
        except Exception as exc:
            for native_id in ids:
                cases[native_id] = {'status': 'failed', 'stage': 'fixture',
                                    'error': f'{type(exc).__name__}: {exc}'}
            return

        for offset in range(0, len(ids), BATCH_SIZE):
            check_batch(ids[offset:offset + BATCH_SIZE], offset)

    for kind in ('Video', 'Audio'):
        ids = [row['id'] for row in catalog if row['kind'] == kind + 'Transition']
        if ids:
            check_kind(kind, ids)

    path = work / 'report.json'
    report = {'status': 'passed' if cases and all(row['status'] == 'passed' for row in cases.values()) else 'failed',
              'cases': cases, 'renders': renders, 'report_path': str(path)}
    if not cases:
        report['error'] = 'FilmCraft catalog contains no video or audio transitions'
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report
