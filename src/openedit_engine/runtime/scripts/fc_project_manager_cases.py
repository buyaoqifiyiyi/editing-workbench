"""Verify collected and consolidated FilmCraft deliveries after moving both packages."""
from pathlib import Path
import subprocess

import numpy as np

from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _check_png, _command, _require
import runtime_core as core


def verify(run, root):
    root.mkdir()
    ffmpeg = core.tool('ffmpeg')
    paths = []
    for parent, color, hz in (('camera1', 'red', 440), ('camera2', 'blue', 880), ('unused', 'lime', 233)):
        path = root / parent / 'take.mp4'
        path.parent.mkdir()
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', f'color={color}:s=320x180:r=24:d=2',
                  '-f', 'lavfi', '-i', f'sine=f={hz}:r=48000:d=2', '-c:v', 'libx264', '-c:a', 'aac',
                  '-pix_fmt', 'yuv420p', '-shortest', path])
        paths.append(path)
    originals = [sha256(path) for path in paths]
    tick = TICKS_PER_SEC // 24
    source = root / 'source.fcproj'

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def place(index, frame):
        return {**_command('timeline.place', item=None, track='V1', frame=frame,
                           sourceIn={'frame': 12}, duration={'frame': 12}),
                'bindings': [{'from': [2, 'items', index], 'to': ['params', 'item']}]}

    sequence, imported, *_ = fc([
        _command('file.newSequence', name='Handoff', width=320, height=180, fps=24, video=1, audio=1),
        _call('media_import', paths=list(map(str, paths))), place(0, 0), place(1, 12),
        _command('file.saveAs', path=str(source)),
    ])
    revision = sha256(source)
    receipts = {}
    for mode in ('collect', 'consolidate'):
        destination = root / mode
        params = dict(mode=mode, destination=str(destination), sequences=[sequence['sequence']],
                      projectName='Handoff', excludeUnused=True, includeProxies=False, wait=True)
        if mode == 'consolidate':
            params.update(handles=3, preset='prores_lt')
        plan, = fc([_command('file.projectManager', **params, dryRun=True)], source)
        _require(not destination.exists(), f'{mode} dry run wrote files')
        finished, = fc([_command('file.projectManager', **params)], source)
        files = finished['files']
        _require(finished['mode'] == mode and finished['excluded'] == 1 and files == plan['files']
                 and [row['item'] for row in files] == imported['items'][:2]
                 and {Path(row['to']).stem for row in files} == {'take', 'take 2'}
                 and Path(finished['project']).parent == destination,
                 f'{mode} dropped used media, included unused media or collided with a same-name file')
        digests = []
        for index, row in enumerate(files):
            path = Path(row['to'])
            digest = sha256(path)
            digests.append(digest)
            if mode == 'collect':
                _require(row['trim'] is None and digest == originals[index], 'Collected original differs')
            else:
                _require(row['trim'] == {'start': 9 * tick, 'end': 27 * tick} and core.probe(path)['video_codec'] == 'prores',
                         'Consolidated media differs from the requested handles or codec')
                core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path, '-f', 'null', '-'])
        receipts[mode] = {'project': Path(finished['project']), 'files': files, 'hashes': digests}

    for path in paths:
        hidden = path.with_suffix('.original')
        path.rename(hidden)
    for mode, receipt in receipts.items():
        moved = root / f'portable-{mode}'
        receipt['project'].parent.rename(moved)
        reopened = moved / receipt['project'].name
        missing, media, seq, red, blue = fc([
            _command('media.findMissing'), _command('media.status'), _call('sequence_inspect'),
            _call('render_frame', seconds=.25, max_side=160), _call('render_frame', seconds=.75, max_side=160),
        ], reopened)
        _require(not missing['missing'] and len(media) == 2
                 and all(row['status'] == 'online' and Path(row['path']).parent == moved for row in media),
                 f'{mode}: package depended on an original or the initial destination')
        in_frame = 12 if mode == 'collect' else 3
        for kind in ('video', 'audio'):
            spans = [(c['startFrame'], c['endFrame'], c['sourceIn'])
                     for t in seq[kind] for c in t['items']]
            _require(spans == [(0, 12, in_frame * tick), (12, 24, in_frame * tick)],
                     f'{mode}: reopened package lost {kind} source ranges: {spans}')
        _check_png(red, root / f'{mode}-red.png', 0)
        _check_png(blue, root / f'{mode}-blue.png', 2)
        movie = root / f'{mode}.mp4'
        rendered, = fc([_command('file.exportMedia', path=str(movie), format='h264', wait=True)], reopened)
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
        pcm = subprocess.check_output([ffmpeg, '-nostdin', '-v', 'error', '-i', str(movie), '-vn',
                                      '-ac', '1', '-ar', '48000', '-c:a', 'pcm_s16le', '-f', 's16le', '-'])
        samples = np.frombuffer(pcm, dtype='<i2')
        audio_hz = [float(np.argmax(np.abs(np.fft.rfft(x))) * 48000 / len(x))
                    for x in (samples[4800:19200], samples[28800:43200])]
        _require(rendered['result']['frames'] == 24 and all(abs(f - expected) <= 4 for f, expected in zip(audio_hz, (440, 880))),
                 f'{mode}: export lost the requested frames or linked audio: {audio_hz}')
        receipt.update(project=str(reopened), movie=str(movie), audio_hz=audio_hz, strict_decode='passed')
    _require(sha256(source) == revision and [sha256(path.with_suffix('.original')) for path in paths] == originals,
             'Project Manager modified the original project or footage')
    return {'status': 'passed', 'native_commands': ['file.projectManager'], 'source_sha256': revision, 'packages': receipts}
