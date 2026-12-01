"""Verify stereo amplitude analysis, expression-driven visual output and editable baked keys."""
import math
import struct
import wave

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool


def verify(run, root, inspector):
    root.mkdir()
    source, project = root / 'stereo.wav', root / 'beat.ecproj'
    channels = ((0, 0), (18000, 0), (0, 9000), (14000, 14000))
    with wave.open(str(source), 'wb') as wav:
        wav.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        samples = bytearray()
        for i in range(48000):
            tone = math.sin(2 * math.pi * 400 * i / 48000)
            left, right = channels[i // 12000]
            samples.extend(struct.pack('<hh', int(left * tone), int(right * tone)))
        wav.writeframes(samples)
    _, _, _, converted, controller, _ = run('effectcraft', [
        _command('comp.new', name='Beat', width=160, height=96, duration=1, frameRate=24),
        _command('file.import', paths=[str(source)]), {**_command('layer.addItem', item=None),
        'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]}, _command('keys.audioToKeyframes'),
        {**inspector, 'bindings': [{'from': [4, 'layer'], 'to': ['layer']}]}, _tool('save_project', path=str(project))])
    _require(controller['id'] == converted['layer'] and converted['frames'] == 24, 'Wrong audio controller')
    group = next(p for p in controller['properties']['children'] if p['match'] == 'effects')
    sliders = {effect['name']: effect['children'][0]['path'] for effect in group['children']}
    labels = ('Left Channel', 'Right Channel', 'Both Channels')
    selection = (2, 8, 15, 20)
    readings = run('effectcraft', [_tool('get_property', layer=controller['id'], path=sliders[name])
                                   for name in labels], project)
    for reading in readings:
        _require(len(reading['keys']) == 24 and all(abs(k['compTime'] - i / 24) < 1e-7
                 for i, k in enumerate(reading['keys'])), 'Amplitude key times differ from comp frames')
    lvals, rvals, both = [[row['keys'][i]['value'] for i in selection] for row in readings]
    _require(lvals[0] == rvals[0] == rvals[1] == lvals[2] == 0 and lvals[1] > rvals[2] > 0
             and lvals[3] == rvals[3] > 0 and all(abs((l + r) / 2 - b) < .02 for l, r, b in zip(lvals, rvals, both)),
             'Controller did not distinguish silence, left, right and stereo')
    opacity = {'layer': 'Light', 'path': 'transform/opacity'}
    expression = f'thisComp.layer("{controller["name"]}").effect("Both Channels")("Slider") * 3'
    renders = [_tool('render_frame', time=i / 24, transparent=True) for i in selection]
    baked = root / 'baked.ecproj'
    result = run('effectcraft', [
        _command('layer.newShape', name='Light', kind='rect', size=[24, 20], position=[80, 48]),
        _command('prop.setExpression', **opacity, expression=expression), _command('expr.errors', time=8/24),
        *renders, _command('prop.convertExpressionToKeyframes', **opacity), _tool('save_project', path=str(baked))], project)
    key_state, *reopened = run('effectcraft', [_tool('get_property', **opacity), *renders], baked)
    _require(result[2]['count'] == 0 and result[-2] == len(key_state['keys']) == 24, 'Expression bake failed')
    before = [_rgba(frame) for frame in result[3:-2]]
    after = [_rgba(frame) for frame in reopened]
    alpha = [frame.getpixel((80, 48))[3] for frame in before]
    _require(all(abs(a - min(255, b * 3 * 255 / 100)) < 1.1 for a, b in zip(alpha, both))
             and all(a.tobytes() == b.tobytes() for a, b in zip(before, after)), 'Audio-driven frames changed on bake')
    _, *edited = run('effectcraft', [_tool('add_keyframe', **opacity, keys=[{'time': 8/24, 'value': 100}]),
                                     *renders], baked)
    changed = [_rgba(frame).getpixel((80, 48))[3] for frame in edited]
    _require(changed == [alpha[0], 255, alpha[2], alpha[3]], 'Changing a baked key did not edit the target frame')
    return {'status': 'passed', 'controller': controller['id'], 'channels': dict(zip(labels, (lvals, rvals, both))),
            'frames': list(selection), 'alpha': alpha, 'edited_alpha': changed,
            'baked_keys': len(key_state['keys']), 'project': str(baked)}
