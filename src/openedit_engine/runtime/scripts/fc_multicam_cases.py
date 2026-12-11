"""Verify native camera editing, audio sync, program output and the public angle preview."""
import subprocess
import json
import wave
from io import BytesIO

import numpy as np
from PIL import Image

from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


COLORS = ('red', 'blue', 'lime', 'cyan', 'magenta', 'yellow', 'white', 'orange', 'purple')
FPS = 24


def _ffmpeg(*args):
    return subprocess.run([core.tool_path('ffmpeg'), '-nostdin', '-v', 'error', *map(str, args)],
                          stdout=subprocess.PIPE, check=True).stdout


def _camera_sources(root):
    paths = []
    for i, color in enumerate(COLORS, 1):
        path = root / (color + '.mp4')
        _ffmpeg('-f', 'lavfi', '-i', f'color={color}:s=160x96:r={FPS}:d=2', '-f', 'lavfi', '-i',
                f'sine=frequency={440*i}:sample_rate=48000:duration=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                '-c:a', 'aac', '-shortest', path)
        paths.append(str(path))
    return paths


def _sync(run, root, paths):
    signal = np.zeros(96000)
    rng = np.random.default_rng(543)
    for start, length in [(8000, 2800), (25000, 5100), (39000, 2400), (58000, 7600), (70000, 3000)]:
        signal[start:start + length] = rng.uniform(-.7, .7, length) * np.hanning(length)
    sources = []
    for i, offset in enumerate((0, 12000)):
        wav = root / f'sync-{i}.wav'
        with wave.open(str(wav), 'wb') as out:
            out.setparams((1, 2, 48000, 0, 'NONE', ''))
            out.writeframes((np.roll(signal, offset) * 30000).astype('<i2').tobytes())
        src = root / f'sync-{i}.mov'
        _ffmpeg('-i', paths[i], '-i', wav, '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'pcm_s16le', src)
        sources.append(str(src))
    _, group = run([_call('media_import', paths=sources),
                    {**_command('clip.createMulticam', items=None, method='audio', reference=None),
                     'bindings': [{'from': [1, 'items'], 'to': ['params', 'items']},
                                  {'from': [1, 'items', 0], 'to': ['params', 'reference']}]}])
    a, b = group['clips']
    _require([a['startFrame'], b['startFrame']] == [6, 0] and b['audio']['reliable']
             and b['audio']['lagSamples'] == -12000, 'Shared audio transient did not align both cameras')
    return {'offset_frames': [a['startFrame'], b['startFrame']], 'audio': b['audio']}


def _check_monitor_controls(run, project):
    names = ('selectionTopDown', 'showPreviewMonitor', 'autoAdjustQuality', 'transmitView')
    options = [_command('multicam.' + name, enabled=True) for name in names]
    _, next_page, page1, prev_page, last, *rest = run([
        _command('multicam.gridLayout', layout='2x2'), _command('multicam.nextPage'), _command('multicam.grid'),
        _command('multicam.prevPage'), _command('multicam.page', page=2), *options,
        _command('multicam.grid', playing=True, cellPixels=80, playbackScale=.5),
    ], project)
    _require([next_page['page'], prev_page['page'], last['page']] == [1, 0, 2]
             and [c['camera'] for c in page1['cells']] == [5, 6, 7, 8], 'Camera grid paging disagrees')
    grid = rest[-1]
    _require(all(r['enabled'] for r in rest[:-1]) and grid['cellScale'] == .25
             and all(grid['view'][key] for key in ('topDown', 'showPreview', 'autoQuality', 'transmit'))
             and [c['camera'] for c in grid['cells']] == [9], 'Monitor controls did not update grid state')
    steps = [_command('multicam.gridLayout', layout='3x3')]
    for prefix in ('selectCamera', 'cutToCamera'):
        for camera in range(1, 10):
            steps.extend([_command('playhead.set', frame=4 * camera),
                          _command(f'multicam.{prefix}{camera}', videoOnly=True), _command('multicam.inspect')])
    result = run(steps, project)
    _require([r['angle'] for r in result[3::3]] == list(range(9)) * 2,
             'A select/cut camera shortcut chose the wrong angle')


def _program_samples(path):
    samples = []
    for t in (.5, 1.5):
        args = ('-ss', t, '-i', path)
        rgb = list(_ffmpeg(*args, '-vf', 'scale=1:1', '-frames:v', 1, '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'))
        signal = np.frombuffer(_ffmpeg(*args, '-t', .2, '-ac', 1, '-ar', 8000, '-f', 'f32le', '-'), '<f4')
        _require(len(signal) == 1600 and np.max(np.abs(signal)) > .05, 'Missing program audio')
        hz = int(np.argmax(np.abs(np.fft.rfft(signal))) * 8000 / len(signal))
        samples.append({'seconds': t, 'rgb': rgb, 'tone_hz': hz})
    _require(samples[0]['rgb'][0] > 245 and max(samples[0]['rgb'][1:]) < 10 and samples[1]['rgb'][2] > 245
             and max(samples[1]['rgb'][:2]) < 10 and [r['tone_hz'] for r in samples] == [440, 880],
             f'Encoded program did not switch picture and audio together: {samples}')
    return samples


def _live_preview(call, preview, project, root):
    def request(**params):
        reply = call('craft_session', params)
        _require(not reply.is_error, f"Live camera edit failed: {reply.content}")
        return json.loads(reply.content[0].text)

    sid = request(action='open', backend='filmcraft', project=str(project))['session_id']

    def native(tool, **arguments):
        return request(action='call', session_id=sid, tool=tool, arguments=arguments)

    def cmd(name, **params):
        return native('command_run', id=name, params=params)

    try:
        cmd('playhead.set', frame=36)
        before = cmd('multicam.inspect')
        cmd('multicam.switchAngle', clips=[before['clip']], angle=2, videoOnly=True)
        dirty = native('project_inspect')
        timeline = native('sequence_inspect')
        report, png = preview({'session_id': sid, 'frame': 37, 'layout': '2x2', 'out': str(root / 'live'),
                               'cell_side': 160})
        _require(report['source_session'] == sid and report['project'] is None and report['active_angle'] == 2
                 and report['audio_angle'] == 1, 'Live preview did not capture unsaved angle or independent audio')
        with Image.open(BytesIO(png)) as image:
            cell = next(c for c in report['cells'] if c['active'])
            x, y, right, bottom = cell['bounds']
            rgb = image.getpixel(((x + right) // 2, (y + bottom) // 2))
            _require(rgb[1] > 245 and max(rgb[0], rgb[2]) < 10, 'Unsaved camera is not the green plate')
        _require(dirty['dirty'] and native('project_inspect') == dirty and native('sequence_inspect') == timeline,
                 'Preview changed the active project, playhead or selection')
        cmd('edit.undo')
        _require(cmd('multicam.inspect')['angle'] == before['angle'], 'Preview disturbed the undo history')
        return {'preview': report['preview'], 'angle': 2, 'audio_angle': 1, 'rgb': rgb, 'undo_restored': True}
    finally:
        request(action='close', session_id=sid)


def _offline_preview(preview, cut, root, blue_id):
    project = root / 'missing-blue.fcproj'
    fixture = json.loads(cut.read_text(encoding='utf-8'))
    fixture['project']['items'][str(blue_id)]['kind']['Media']['media']['File']['path'] = 'absent-blue.mp4'
    saved_paths = fixture['project'].get('saved_media_paths')
    if isinstance(saved_paths, dict):
        saved_paths.pop(str(blue_id), None)
    core.write_json(project, fixture)
    views = []
    for page, warnings in [(0, [2]), (2, [])]:
        report, data = preview({'project': str(project), 'frame': 36, 'layout': '2x2', 'page': page,
                                'out': str(root / f'offline-page-{page}'), 'cell_side': 160})
        flagged = [cell['camera'] for cell in report['cells'] if cell['offline_warning']]
        _require([item['item'] for item in report['missing_media']] == [blue_id] and flagged == warnings,
                 f'Wrong offline camera on page {page}: {flagged}')
        with Image.open(BytesIO(data)) as image:
            _require(image.size == (320, 232), 'Offline sheet changed dimensions')
            if page == 0:
                red, green = image.getpixel((80, 48)), image.getpixel((80, 164))
                _require(red[0] > 245 and max(red[1:]) < 10 and green[1] > 245 and max(green[::2]) < 10,
                         'An online camera lost its picture alongside missing media')
        views.append({'preview': report['preview'], 'offline_cameras': flagged})
    return views


def verify(job, run_native, preview, root, session_call):
    root.mkdir(parents=True)

    def run(steps, project=None):
        return run_native('filmcraft', steps, project)

    paths = _camera_sources(root)
    sync = _sync(run, root, paths)
    seed, cut = root / 'group.fcproj', root / 'recorded.fcproj'
    _, imported, group, placed, _ = run([
        _command('file.newSequence', name='Program', width=160, height=96, fps=FPS, video=1, audio=1),
        _call('media_import', paths=paths),
        {**_command('clip.createMulticam', items=None, name='Angles', method='in', audio='switch', cameraNames='clip'),
         'bindings': [{'from': [2, 'items'], 'to': ['params', 'items']}]},
        {**_command('timeline.place', item=None, track='V1', frame=0, duration={'frame': 48}),
         'bindings': [{'from': [3, 'sequence'], 'to': ['params', 'item']}]},
        _command('file.saveAs', path=str(seed))])
    _require(len(group['cameras']) == 9 and len(placed['clips']) == 2, 'Camera source or linked track missing')
    _check_monitor_controls(run, seed)
    steps = [_command('multicam.editCameras', sequence=group['sequence'],
                      cameras=[{'angle': i, 'name': f'Angle {i+1}'} for i in range(9)], audio='switch'),
             _command('multicam.audioFollowsVideo', enabled=True),
             _command('multicam.switchAngle', clips=placed['clips'], angle=2),
             _command('multicam.cutToCamera', camera=1, time=0),
             _command('multicam.recordStart', time=0), _command('multicam.cut', camera=1, time=0),
             _command('multicam.cut', camera=2, time=TICKS_PER_SEC),
             _command('multicam.recordStop', time=2 * TICKS_PER_SEC), _command('file.saveAs', path=str(cut))]
    recorded = run(steps, seed)[-2]
    _require(recorded['cuts'] == 2 and not recorded['recording'], 'Recorded switch list did not finish')
    a, b, seq = run([_command('multicam.inspect', time=TICKS_PER_SEC // 2),
                     _command('multicam.inspect', time=3 * TICKS_PER_SEC // 2), _call('sequence_inspect')], cut)
    _require([(r['angle'], r['audioAngle']) for r in (a, b)] == [(0, 0), (1, 1)]
             and b['cameras'][1]['name'] == 'Angle 2', 'Saved program lost camera or audio assignments')
    clips = [r['clip'] for kind in ('video', 'audio') for r in seq[kind][0]['items']]
    off, on, flat, result = run([_command('clip.multicamEnable', clips=clips, enabled=False),
                                 _command('clip.multicamEnable', clips=clips, enabled=True),
                                 _command('clip.multicamFlatten', clips=clips), _call('sequence_inspect')], cut)
    _require(not off['enabled'] and on['enabled'] and flat['flattened'] == 4, 'Flattening did not replace linked clips')
    for kind in ('video', 'audio'):
        items = result[kind][0]['items']
        _require([r['item'] for r in items] == imported['items'][:2]
                 and [(r['startFrame'], r['endFrame']) for r in items] == [(0, 24), (24, 48)],
                 'Flattened tracks lost the cut or source media')
    digest = sha256(cut)
    views = []
    for page, expected in [(0, [1, 2, 3, 4]), (2, [9])]:
        report, data = preview({'project': str(cut), 'frame': 36, 'out': str(root / f'page-{page}'),
                                'layout': '2x2', 'page': page, 'cell_side': 160})
        _require(report['active_angle'] == 1 and report['pages'] == 3 and report['revision'] == digest
                 and [c['camera'] for c in report['cells']] == expected, 'Angle preview returned the wrong page')
        with Image.open(BytesIO(data)) as image:
            _require(image.size == (320, 232) and image.format == 'PNG', 'Unexpected camera sheet')
            pixels = []
            for cell in report['cells']:
                x, y, right, bottom = cell['bounds']
                rgb = image.getpixel(((x + right) // 2, (y + bottom) // 2))
                src = paths[cell['angle']]
                ref = _ffmpeg('-ss', 1.5, '-i', src, '-vf', 'scale=1:1', '-frames:v', 1,
                              '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-')
                _require(max(abs(a - b) for a, b in zip(rgb, ref)) < 8, f'Camera sheet cell differs for {src}')
                pixels.append(rgb)
        views.append({'page': page, 'colors': pixels, 'preview': report['preview']})
    live = _live_preview(session_call, preview, cut, root)
    offline = _offline_preview(preview, cut, root, imported['items'][1])
    _require(sha256(cut) == digest, 'Preview changed the saved cut')
    hidden = root / 'hidden-first.fcproj'
    run([_command('multicam.editCameras', sequence=group['sequence'], cameras=[{'angle': 0, 'enabled': False}]),
         _command('file.saveCopy', path=str(hidden))], cut)
    hidden_view, data = preview({'project': str(hidden), 'frame': 36, 'out': str(root / 'hidden-grid'),
                                 'layout': '2x2', 'cell_side': 160})
    first = hidden_view['cells'][0]
    with Image.open(BytesIO(data)) as image:
        rgb = image.getpixel((80, 48))
    _require(first['active'] and (first['camera'], first['angle'], first['name']) == (1, 1, 'Angle 2')
             and rgb[2] > 245 and max(rgb[:2]) < 10, 'Hidden angle confused camera number with source angle')
    rejected = root / 'missing-page'
    try:
        preview({'project': str(cut), 'frame': 36, 'page': 3, 'layout': '2x2', 'out': str(rejected)})
    except (ValueError, RuntimeError) as exc:
        _require('available pages' in str(exc) and not rejected.exists(), 'Invalid camera page was not rejected cleanly')
    else:
        raise AssertionError('Out-of-range page silently returned a different camera grid')
    output = root / 'program.mp4'
    exported = job('craft-cli', {'backend': 'filmcraft', 'action': 'export', 'project': str(cut), 'args': [str(output)]})
    _require(exported['strict_decode'] == 'passed', 'Program export failed strict decode')
    return {'status': 'passed', 'project': str(cut), 'source_count': len(paths), 'recorded': recorded, 'sync': sync,
            'previews': views, 'live': live, 'offline': offline, 'renumbered_camera': first, 'program': str(output),
            'program_samples': _program_samples(output), 'strict_decode': 'passed'}
