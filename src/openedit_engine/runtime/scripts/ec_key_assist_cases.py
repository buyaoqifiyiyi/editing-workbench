"""Exercise EffectCraft's scale, wiggle, smoothing, layer offset and camera import assistants."""
import math

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool


def _select(prop, times):
    return _command('keys.select', keys=[dict(prop, time=t) for t in times], selectProperties=True)


def _scale(run, root, project):
    prop = {'layer': 'Badge', 'path': 'transform/scale'}
    saved = root / 'zoom.ecproj'
    toggled, _, _, applied, _ = run('effectcraft', [
        _command('keys.toggleTransform', layers=['Badge'], prop='scale'),
        _tool('add_keyframe', **prop, keys=[{'time': 1, 'value': [400, 400, 100]}]), _select(prop, [0, 1]),
        _command('keys.exponentialScale'), _tool('save_project', path=str(saved))], project)
    scale, frame = run('effectcraft', [_tool('get_property', **prop, time=.5),
                       _tool('render_frame', time=.5, transparent=True)], saved)
    _require(toggled[0]['key'] and applied['properties'] == 1 and len(scale['keys']) == 9
             and all(k['time'] == i/8 and all(math.isclose(x, 100 * 4**(i/8)) for x in k['value'][:2])
                     and k['value'][2] == 100 for i, k in enumerate(scale['keys'])), 'Wrong exponential zoom keys')
    box = _rgba(frame).getchannel('A').getbbox()
    _require(box == (52, 10, 68, 26), 'Reopened midpoint zoom is not twice the original size')
    return {'key_count': 9, 'midpoint_scale': scale['value'], 'midpoint_bounds': box}


def _wiggle_smooth(run, root, project):
    prop = {'layer': 'Badge', 'path': 'transform/opacity'}
    saved, smoothed = root / 'wiggle.ecproj', root / 'smooth.ecproj'
    _, added, _ = run('effectcraft', [_select(prop, [0, 1.25]), _command('keys.wiggle', apply='temporal',
                        frequency=8, magnitude=15, seed=88), _tool('save_project', path=str(saved))], project)
    sample = [_tool('get_property', **prop, time=.5), _tool('render_frame', time=.5, transparent=True)]
    noisy, before, _, reduced, _ = run('effectcraft', [*sample, _select(prop, [i/8 for i in range(11)]),
        _command('keys.smooth', tolerance=18), _tool('save_project', path=str(smoothed))], saved)
    clean, after = run('effectcraft', sample, smoothed)
    _require(added == {'before': 2, 'after': 11} and reduced == {'before': 11, 'after': 2}
             and [k['time'] for k in noisy['keys']] == [i/8 for i in range(11)]
             and [(k['time'], k['value']) for k in clean['keys']] == [(0, 0), (1.25, 80)],
             'Wiggle or simplification did not preserve the intended range')
    alphas = [_rgba(f).getchannel('A').getextrema()[1] for f in (before, after)]
    _require(alphas[0] != alphas[1] and all(abs(a - v['value']*2.55) <= 1 for a, v in zip(alphas, (noisy, clean))),
             'Rendered opacity does not follow the revised curves')
    return {'wiggle_keys': len(noisy['keys']), 'smoothed_keys': len(clean['keys']), 'midpoint_alpha': alphas}


def _offset(run, root, project):
    prop = {'path': 'transform/opacity'}
    props = [dict(prop, layer=layer) for layer in ('Badge', 'Shadow')]
    saved = root / 'stagger.ecproj'
    _, _, _, result, _ = run('effectcraft', [
        _command('layer.newShape', name='Shadow', kind='rect', size=[16, 16], position=[120, 70]),
        _tool('add_keyframe', **props[1], keys=[{'time': 0, 'value': 0}, {'time': 1, 'value': 100}]),
        _command('keys.select', keys=[dict(p, time=0) for p in props], selectProperties=True),
        _command('keys.quickOffset', delta=.25), _tool('save_project', path=str(saved))], project)
    first, last, frame = run('effectcraft', [_tool('get_property', **p, time=.625) for p in props] +
                             [_tool('render_frame', time=.625, transparent=True)], saved)
    _require(result['keys'] == 2 and [k['time'] for k in first['keys']] == [0, 1.25]
             and [k['time'] for k in last['keys']] == [.25, 1]
             and last['value'] == 50 and abs(_rgba(frame).getpixel((120, 70))[3] - 127.5) <= 1,
             'Staggered layer did not reach half opacity at the new midpoint')
    return {'first_start': 0, 'second_start': .25, 'second_midpoint_opacity': last['value']}


def _camera(run, root, inspect_position):
    source, saved = root / 'camera.csv', root / 'camera.ecproj'
    source.write_text('time,x,y,z\n0,80,48,-200\n1,110,48,-200\n', encoding='utf-8')
    _, _, _, camera, _ = run('effectcraft', [
        _command('comp.new', name='Camera CSV', width=160, height=96, frameRate=8, duration=2),
        _command('layer.newShape', name='Dot', kind='rect', size=[8, 8], position=[100, 48]),
        _command('layer.setSwitch', layers=['Dot'], switch='threeD', value=True),
        _command('keys.rpfCameraImport', path=str(source)), _tool('save_project', path=str(saved))])
    inspect = {**inspect_position, 'arguments': {**inspect_position['arguments'], 'layer': camera['layer'], 'time': .5}}
    position, *frames = run('effectcraft', [inspect, *[_tool('render_frame', time=t, transparent=True)
                                                     for t in (0, .5, 1)]], saved)
    _require(camera['keyframes'] == 2 and [(k['time'], k['value']) for k in position['keys']] ==
             [(0, [80, 48, -200]), (1, [110, 48, -200])] and position['value'] == [95, 48, -200],
             'Camera imported from CSV differs after reopening')
    boxes = [_rgba(f).getchannel('A').getbbox() for f in frames]
    _require(all(box and box[1] == 43 and box[3] == 53 for box in boxes)
             and all(15 <= a[0]-b[0] <= 18 for a, b in zip(boxes, boxes[1:])), '3D projection did not track camera X')
    return {'imported_keys': 2, 'camera_midpoint': position['value'], 'projected_bounds': boxes}


def verify(run, root, project, inspect_position):
    root.mkdir()
    return {'status': 'passed', 'zoom': _scale(run, root, project), 'wiggle': _wiggle_smooth(run, root, project),
            'offset': _offset(run, root, project), 'camera': _camera(run, root, inspect_position)}
