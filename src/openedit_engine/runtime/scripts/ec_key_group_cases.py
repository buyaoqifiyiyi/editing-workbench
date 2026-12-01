"""Verify label-group edits against reopened keys, transparent previews and exported alpha."""
from copy import deepcopy
import json
import subprocess

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256
import runtime_core as core


def verify(run, project, root, templates):
    root.mkdir()
    original = sha256(project)
    opacity = {'layer': 'Badge', 'path': 'transform/opacity'}
    position = {'layer': 'Badge', 'path': 'transform/position'}
    read, = run('effectcraft', [_tool('get_property', **opacity)], project)
    prop = {'layer': read['layer'], 'prop': read['uid']}
    inspect = templates['inspect_selection']

    def seed(time):
        step = deepcopy(templates['select_seed'])
        step['arguments']['params']['keys'][0].update(prop, time=time)
        return step

    def cmd(name, **args):
        return _command('keys.' + name, **args)

    def frame(time):
        return _tool('render_frame', time=time, transparent=True)

    def times(keys):
        _require(all(k['prop'] == prop['prop'] and k['layer'] == prop['layer'] for k in keys),
                 'Selection spilled into a different property')
        return sorted(k['time'] for k in keys)

    muted = root / 'muted.ecproj'
    _, _, equal, group, label, _, matched, red, _, forward, _, back, _, moved, muted_count, _ = run('effectcraft', [
        _tool('add_keyframe', **opacity, keys=[{'time': .5, 'value': 80}]), seed(1.25),
        cmd('selectEqual'), inspect, cmd('setLabel', label='Red'), seed(.5),
        cmd('selectLabelGroup', scope='all'), inspect, cmd('nudgeForward10'), inspect, cmd('nudgeBackward10'), inspect,
        cmd('move', delta=.125), inspect, cmd('setMuted', muted=True), _tool('save_project', path=str(muted))], project)
    _require(equal == matched['keys'] == muted_count == 2 and label == {'keys': 2, 'label': 'Red'}
             and times(group) == times(red) == times(back) == [.5, 1.25]
             and times(forward) == [1.75, 2.5] and times(moved) == [.625, 1.375],
             'Label group or selected times differ after nudging ten frames and shifting one frame')

    shaped = root / 'shaped.ecproj'
    silent, _, restored, _, visible, _, linear, _, eased_in, _, eased_out, _, custom, _, _, _, _, prev, _, all_keys, _ = run(
        'effectcraft', [frame(.625), seed(.625), cmd('selectLabelGroup', scope='all'), cmd('setMuted', muted=False),
        frame(.625), cmd('interpolation', interpolation='linear'), inspect, cmd('easyEaseIn'), inspect,
        cmd('easyEaseOut'), inspect, cmd('setEase', **prop, time=.625, side='in', speed=0, influence=65), inspect,
        cmd('setSpatialTangents', **position, time=0, out=[0, 0], **{'break': True}),
        cmd('setSpatialTangents', **position, time=1, **{'in': [0, 0], 'break': True}),
        seed(1.375), cmd('selectPrevious'), inspect, cmd('selectAll', visible=[prop]), inspect,
        _tool('save_project', path=str(shaped))], muted)
    _require(restored['keys'] == 2 and _rgba(silent).getchannel('A').getextrema() == (0, 0)
             and _rgba(visible).getchannel('A').getextrema() == (0, 204), 'Muting or restoring saved keys changed alpha')
    _require(times(prev) == times(all_keys) == [0, .625, 1.375] and
             all((k['in'], k['out']) == ('linear', 'linear') for k in linear) and
             all((k['in'], k['out']) == ('bezier', 'linear') for k in eased_in) and
             all((k['in'], k['out']) == ('bezier', 'bezier') for k in eased_out) and
             next(k for k in custom if k['time'] == .625)['inEase'] == [{'speed': 0, 'influence': 65}],
             'Selected keys or directional ease handles differ')

    movie = root / 'shaped.mov'
    pos, keys, key_info, half, peak, queued, rendered = run('effectcraft', [
        _tool('get_property', **position, time=.5), _tool('get_property', **opacity),
        cmd('info', keys=[dict(prop, time=.625)]), frame(.5), frame(.625),
        _command('renderQueue.add', comp='Curves', format='prores', output=str(movie),
                 proresProfile='4444', audio='off', channels='rgba'), _command('renderQueue.render', wait=True)], shaped)
    _require(pos['value'][:2] == [60, 48] and [(k['time'], k['value']) for k in keys['keys']] ==
             [(0, 0), (.625, 80), (1.375, 80)] and key_info[0]['inEase'] == [{'speed': 0, 'influence': 65}]
             and _rgba(half).getchannel('A').getbbox() == (56, 44, 64, 52), 'Reopened animation differs')
    _require(queued['frames'] == 16 and not rendered['failed'], 'Expected 16 queued RGBA frames')
    probe = core.run([core.tool('ffprobe'), '-v', 'error', '-show_entries', 'stream=codec_name,profile,pix_fmt',
                      '-of', 'json', movie])
    _require(json.loads(probe.stdout)['streams'] == [{'codec_name': 'prores', 'profile': '4444',
                                                      'pix_fmt': 'yuva444p12le'}], 'Wrong transparent export format')
    raw = subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(movie), '-vf', 'alphaextract',
                          '-pix_fmt', 'gray', '-f', 'rawvideo', '-'], check=True, capture_output=True).stdout
    stride = 160 * 96
    _require(len(raw) == 16 * stride and sha256(project) == original, 'Wrong frame count or altered source project')
    for n, reply in [(4, half), (5, peak)]:
        image = _rgba(reply)
        alpha = image.getchannel('A').tobytes()
        _require(max(abs(a-b) for a, b in zip(raw[n*stride:(n+1)*stride], alpha, strict=True)) <= 1,
                 f'Exported alpha differs at frame {n}')
        image.save(root / f'frame-{n}.png')
    return {'status': 'passed', 'selection_times': times(red), 'revised_times': times(all_keys),
            'muted_alpha_peak': 0, 'restored_alpha_peak': 204, 'influence': 65, 'midpoint': pos['value'],
            'project': str(shaped), 'video': str(movie), 'strict_decode': 'passed', 'frames': 16}
