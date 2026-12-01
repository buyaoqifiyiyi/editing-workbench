"""Validate the native trim monitor, dynamic controls and edit boundaries against program pixels."""
from io import BytesIO
from pathlib import Path
import subprocess

from PIL import Image

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _check_png, _command, _require
import runtime_core as core


def verify(run_native, project, root):
    root.mkdir()
    tick = TICKS_PER_SEC // 30
    revision = sha256(project)

    def run(steps, source=project):
        return run_native('filmcraft', steps, source)

    inspect = _call('sequence_inspect')
    seq, = run([inspect])
    left, right = seq['video'][0]['items']
    edge = _command('trim.selectEditPoint', clip=left['clip'], edge='out', kind='roll')
    monitor = _command('trim.monitor')
    saved = root / 'rolled.fcproj'
    selected, first, applied, last, _ = run([edge, monitor, _command('trim.nudge', frames=3),
                                              monitor, _command('file.saveCopy', path=str(saved))])
    _require(first['kind'] == 'roll' and first['editTime'] == 30 * tick and applied['applied'] == [3 * tick]
             and last['editTime'] == 33 * tick and last['inShift'] == last['outShift'] == 3
             and [last[k]['clip'] for k in ('outgoing', 'incoming')] == [left['clip'], right['clip']],
             'Trim monitor or selected roll disagrees with the edit point')
    captures = [_call('render_frame', seconds=last[k]['time'] / TICKS_PER_SEC, max_side=160)
                for k in ('outgoing', 'incoming')]
    moved, outgoing, incoming = run([inspect, *captures], saved)
    _require([(c['startFrame'], c['endFrame']) for c in moved['video'][0]['items']] == [(0, 33), (33, 60)],
             'Rolling edit did not persist')
    _check_png(outgoing, root / 'outgoing.png', 0)
    _check_png(incoming, root / 'incoming.png', 2)

    _, small_back, small_forward, many_back, many_forward, checked = run([
        edge, *[_command('trim.' + name) for name in ('backward', 'forward', 'backwardMany', 'forwardMany')], monitor])
    large = first['largeTrimOffset']
    _require([s['applied'] for s in (small_back, small_forward, many_back, many_forward)]
             == [[n * tick] for n in (-1, 1, -large, large)] and checked['editTime'] == first['editTime'],
             'Single/large trim steps failed to restore the original cut')
    _, _, _, nearest, edited, cycled = run([edge, _command('trim.clear'), _command('playhead.set', frame=30),
                                          _command('trim.selectNearest', kind='roll'), _command('trim.edit'),
                                          _command('trim.toggleType')])
    _require(nearest == edited == selected and cycled['editPoints'][0]['kind'] != 'roll',
             'Nearest edit selection or type cycling failed')

    _, around, playing, stopped, _, progress, _, cancelled, _, committed, final = run([
        edge, _command('trim.playAround', clock=0), _command('trim.tick', clock=.1),
        _command('trim.playAround', clock=.2, toggle=True), _command('trim.shuttle', direction='forward', clock=1),
        _command('trim.tick', clock=1.2), _command('trim.cancelDynamic'), monitor,
        _command('trim.shuttle', direction='forward', clock=2), _command('trim.shuttleStop', clock=2.1), monitor])
    _require(around['start'] < first['editTime'] < around['end'] and playing['playing'] and not stopped['playing']
             and progress['dynamic']['offsetFrames'] == 6 and cancelled['dynamic'] is None
             and cancelled['editTime'] == first['editTime'] and committed['committed']
             and committed['offsetFrames'] == 3 and final['editTime'] == 33 * tick,
             'Play-around, cancelled shuttle or committed dynamic roll differs')

    spans = {}
    for name, frame, expected in (
            ('extendToPlayhead', 35, [(0, 35), (35, 60)]), ('ripplePrevious', 35, [(0, 30), (30, 55)]),
            ('rippleNext', 25, [(0, 25), (25, 55)]), ('previous', 35, [(0, 30), (35, 60)]),
            ('next', 25, [(0, 25), (30, 60)]), ('extendPreviousEdit', 35, [(0, 35), (35, 60)]),
            ('extendNextEdit', 25, [(0, 25), (25, 60)])):
        _, _, _, result = run([edge, _command('playhead.set', frame=frame), _command('trim.' + name), inspect])
        spans[name] = [(c['startFrame'], c['endFrame']) for c in result['video'][0]['items']]
        _require(spans[name] == expected, f'{name} produced unexpected clip boundaries: {spans[name]}')
    _, added, result = run([edge, _command('trim.applyDefaultTransition'), inspect])
    transition, = result['video'][0]['transitions']
    _require(added['transitions'] == [transition['id']] and (transition['from'], transition['to'])
             == (left['clip'], right['clip']) and sha256(project) == revision,
             'Default transition lost its edit or the source project changed')
    return {'status': 'passed', 'rolled_project': str(saved), 'monitor': last, 'spans': spans,
            'outgoing': str(root / 'outgoing.png'), 'incoming': str(root / 'incoming.png'),
            'dynamic': committed, 'transition': transition}


def verify_ranges(job, run, project, root):
    root.mkdir()
    tick = TICKS_PER_SEC // 30
    marked = root / 'marked.fcproj'
    run('filmcraft', [
        _command('markers.markIn', target='program', frame=8),
        _command('markers.markOut', target='program', frame=57),
        _command('file.saveAs', path=str(marked)),
    ], project)
    revision = sha256(marked)
    evidence = {'status': 'passed', 'native_commands': []}
    for mode, edit, command, spans, marks in (
            ('lift', 'sequence.liftRange', 'sequence.lift', [(0, 18), (42, 60)], (8, 57)),
            ('extract', 'sequence.cutRange', 'sequence.extract', [(0, 18), (18, 36)], (8, 33))):
        changed = job('timeline', dict(project=str(marked), revision=revision, out=str(root / mode), edits=[
            {'id': edit, 'params': {'start_frame': 18, 'end_frame': 42}},
        ]))
        revised = Path(changed['project'])
        inspect, = run('filmcraft', [_call('sequence_inspect')], revised)
        left, right = inspect['video'][0]['items']
        actual = [(row['startFrame'], row['endFrame']) for row in (left, right)]
        _require(changed['native_commands'] == [command] and actual == spans
                 and inspect['durationFrames'] == spans[-1][1]
                 and right['sourceIn'] == 12 * tick
                 and (inspect['in'], inspect['out']) == tuple(frame * tick for frame in marks)
                 and sha256(marked) == revision, f'{mode}: unexpected range, source offset or restored marks')
        evidence['native_commands'].extend(changed['native_commands'])
        evidence[mode] = {'project': str(revised), 'spans': actual, 'marks': list(marks), 'frames': inspect['durationFrames']}

    lifted = evidence['lift']['project']
    frames = (17, 18, 41, 42)
    shots = run('filmcraft', [_call('render_frame', seconds=frame / 30, max_side=160) for frame in frames], lifted)
    colors = []
    for frame, shot in zip(frames, shots, strict=True):
        png = extract_png_bytes(shot)
        with Image.open(BytesIO(png)) as image:
            colors.append(image.convert('RGB').getpixel((80, 45)))
        (root / f'lift-{frame}.png').write_bytes(png)
    expected_colors = [(255, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 255)]
    _require(colors == expected_colors, f'Lift boundaries render as {colors}')

    unmarked = root / 'unmarked.fcproj'
    run('filmcraft', [_command('markers.clearInOut', target='program'),
                      _command('file.saveAs', path=str(unmarked))], lifted)
    movie = root / 'lift.mp4'
    run('filmcraft', [_command('file.exportMedia', path=str(movie), format='h264', wait=True)], unmarked)
    raw = subprocess.check_output([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
                                   '-vf', 'crop=2:2:160:90', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
    _require(len(raw) == 60 * 12, 'Lift export does not contain 60 decodable frames')
    for frame in range(60):
        expected = expected_colors[0 if frame < 18 else 1 if frame < 42 else 3]
        actual = raw[frame * 12:frame * 12 + 3]
        _require(all(abs(a - b) <= 8 for a, b in zip(actual, expected)), f'Lift export color at frame {frame}: {list(actual)}')
    evidence['lift'].update(movie=str(movie), decoded_frames=60, preview_pixels=dict(zip(frames, colors)))
    return evidence


def verify_sequence_edits(job, run, root):
    root.mkdir()
    red, blue = root / 'red.png', root / 'blue.png'
    Image.new('RGB', (320, 180), 'red').save(red)
    Image.new('RGB', (320, 180), 'blue').save(blue)
    project = root / 'base.fcproj'

    def fc(calls, source=None):
        return run('filmcraft', calls, source)

    def place(index, track, start, length):
        return {**_command('timeline.place', item=None, track=track, frame=start, duration={'frame': length}),
                'bindings': [{'from': [2, 'items', index], 'to': ['params', 'item']}]}

    fc([_command('file.newSequence', name='Cuts and gaps', width=320, height=180, fps=24, video=2, audio=1),
        _call('media_import', paths=[str(red), str(blue)]), place(0, 'V1', 0, 12), place(1, 'V1', 20, 12),
        place(0, 'V2', 4, 32), _command('timeline.setTrack', track='V2', enabled=False),
        _command('file.saveAs', path=str(project))])
    digest = sha256(project)
    used = []

    def timeline(source):
        return job('timeline', {'project': str(source)})

    def edit(label, command, params, source=project):
        result = job('timeline', {'project': str(source), 'revision': sha256(source), 'out': str(root / label),
                                  'edits': [{'id': command, 'params': params}]})
        _require(result['native_commands'] == [command], f'Unexpected receipt for {command}')
        used.extend(result['native_commands'])
        return Path(result['project'])

    def reject(label, command, params, message, source=project):
        try:
            edit(label, command, params, source)
        except RuntimeError as exc:
            _require(message in str(exc) and not (root / label).exists(), f'{label}: unexpected error {exc}')
        else:
            raise ValueError(f'{label}: operation unexpectedly saved a revision')

    def tracks(source):
        return [t for t in timeline(source)['tracks'] if t['kind'] == 'video']

    def spans(rows):
        return [[(c['start_frame'], c['end_frame']) for c in t['clips']] for t in rows]

    base = tracks(project)
    track = base[0]['id']
    reject('sync-locked', 'sequence.closeGap', {'track': track, 'frame': 16}, 'sync-locked')
    unlocked = root / 'unlocked-sync.fcproj'
    fc([_command('timeline.setTrack', track='V2', syncLock=False), _command('file.saveAs', path=str(unlocked))], project)
    closed = edit('close', 'sequence.closeGap', {'track': track, 'frame': 16}, unlocked)
    closed_spans = spans(tracks(closed))
    _require(closed_spans == [[(0, 12), (12, 24)], [(4, 36)]], 'Gap close moved the wrong tracks or clips')
    frames = [_call('render_frame', seconds=i / 24, max_side=160) for i in (11, 12)]
    prior, after = fc(frames, closed)
    _check_png(prior, root / 'before-cut.png', 0)
    _check_png(after, root / 'after-cut.png', 2)
    reject('between-sources', 'sequence.joinThroughEdits',
           {'cut': [c['id'] for c in tracks(closed)[0]['clips']]}, 'through edit', closed)

    targeted = edit('targeted', 'sequence.addEdit', {'frame': 6, 'tracks': [track]})
    target_tracks = tracks(targeted)
    _require(spans(target_tracks) == [[(0, 6), (6, 12), (20, 32)], [(4, 36)]],
             'Add Edit ignored the sequence track targets')
    pair = [clip['id'] for clip in target_tracks[0]['clips'][:2]]
    joined = edit('join', 'sequence.joinThroughEdits', {'cut': pair}, targeted)
    _require(tracks(joined) == base, 'Joining a through edit did not restore time, source range and clip identity')

    all_tracks = edit('all', 'sequence.addEditAllTracks', {'frame': 6})
    all_spans = spans(tracks(all_tracks))
    _require(all_spans == [[(0, 6), (6, 12), (20, 32)], [(4, 6), (6, 36)]]
             and sha256(project) == digest, 'All-tracks cut missed a track or changed the original')
    return {'status': 'passed', 'native_commands': sorted(set(used)), 'closed_spans': closed_spans,
            'targeted_spans': spans(target_tracks), 'all_track_spans': all_spans, 'source_sha256': digest}
