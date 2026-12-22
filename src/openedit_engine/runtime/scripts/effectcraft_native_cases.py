"""Exercise EffectCraft's native MCP tools through an injected same-session runner."""

from io import BytesIO
import json
import math
from pathlib import Path
from shutil import copyfile
from tempfile import mkdtemp

from PIL import Image
from openedit_engine.software_detection import parse_semver

from craft_rpc import extract_png_bytes
import file_hash
import runtime_core as core


COMP = 'Native Check'
LAYER = {'comp': COMP, 'layer': 'Badge'}
POSITION = {**LAYER, 'path': 'transform/position'}
OPACITY = {**LAYER, 'path': 'transform/opacity'}
BLUR = {**LAYER, 'path': 'effects/#1/blurriness'}


def _tool(name, /, **arguments):
    return {'tool': name, 'arguments': arguments}


def _command(command, **params):
    return _tool('execute_command', command=command, params=params)


def _scene():
    return [
        _command('comp.new', name=COMP, width=160, height=96, frameRate=24, duration=1),
        _tool('command_run', id='layer.newShape', params={
            'name': LAYER['layer'], 'kind': 'rect', 'size': [24, 20], 'fill': '#DD4422', 'position': [32, 48],
        }),
    ]


def _motion():
    return _tool('add_keyframe', **POSITION, interpolation='hold', keys=[
        {'time': 0, 'value': [32, 48]}, {'time': 0.5, 'value': [116, 48]},
    ])


def _require(condition, message):
    if not condition:
        raise AssertionError(message)


def _catalog(call, _):
    commands, alias, described, effects, fonts = call([
        _tool('list_commands', filter='comp.new', compact=True),
        _tool('command_list', filter='comp.new', compact=True),
        _tool('describe_command', command='comp.new'),
        _tool('list_effects', filter='Gaussian Blur', compact=True),
        {'tool': 'list_fonts', 'native': True},
    ])
    _require(commands == alias and any(c['id'] == 'comp.new' for c in commands), 'Command listing/alias differs')
    _require(described['id'] == 'comp.new' and 'frameRate' in described['schema']['properties'],
             'comp.new description is missing frameRate')
    _require(any(e['id'] == 'ec.blur.gaussian' for e in effects), 'Gaussian Blur missing from catalog')
    families = fonts['families']
    _require(fonts['count'] == len(families) and all(f['family'] and f['styles'] for f in families),
             'Font count or family/style fields differ')
    return {'font_families': len(families), 'effect': 'ec.blur.gaussian'}


def _document(call, _):
    blank, created, layer, project, comp, state, inspected = call([
        _tool('open_project', new=True), *_scene(), _tool('get_project'), _tool('get_comp', comp=COMP),
        _tool('get_state'), _tool('doc_inspect'),
    ])
    _require(blank['activeComp'] is None and blank['items'] == [], 'New project contains objects')
    _require(project['activeComp'] == created['comp'] == comp['id'] and project['dirty'], 'Active project mismatch')
    _require((comp['name'], comp['width'], comp['height'], comp['frameRate']) == (COMP, 160, 96, 24),
             'Composition geometry or FPS differs')
    _require([(item['id'], item['name'], item['type']) for item in comp['layers']] ==
             [(layer['layer'], LAYER['layer'], 'Shape')], 'Created shape missing from composition')
    _require(inspected['project']['activeComp'] == comp['id'] and inspected['activeComp']['layers'] == comp['layers'],
             'Document inspection diverges from project/comp inspection')
    _require(state['state']['active_comp'] == comp['id'], 'Application state has a different active comp')
    return {'version': state['app']['version'], 'composition_id': comp['id'], 'layer_id': layer['layer']}


def _animation(call, root):
    frame = root / 'frame.png'
    sheet = root / 'contact-sheet.png'
    _, _, layer, opacity, keys, later, image_info, contact = call([
        *_scene(), _tool('get_layer', **LAYER, flat=True),
        {**_tool('set_property', comp=None, layer=None, path='transform/opacity', value=80),
         'bindings': [{'from': [1, 'comp'], 'to': ['comp']}, {'from': [2, 'layer'], 'to': ['layer']}]},
        _motion(), _tool('get_property', **POSITION, time=0.5),
        _tool('render_frame', comp=COMP, time=0, max_side=0, transparent=True, inline=False, path=str(frame)),
        _tool('render_preview', comp=COMP, times=[0, 0.5], columns=2, max_side=160, labels=False, transparent=True),
    ])
    props = {p['path']: p['value'] for p in layer['properties']}
    _require(props['transform/position'][:2] == [32, 48] and opacity['value'] == 80, 'Transform edit differs')
    _require([(k['time'], k['out']) for k in keys['keys']] == [(0, 'Hold'), (0.5, 'Hold')]
             and later['value'][:2] == [116, 48], 'Hold keyframe values or sampling differ')
    _require((image_info['width'], image_info['height']) == (160, 96), 'Single-frame dimensions differ')
    with Image.open(frame) as png:
        _require(png.mode == 'RGBA' and png.size == (160, 96), 'Frame is missing full-size RGBA')
        _require(png.getpixel((32, 48))[3] == 204 and png.getpixel((116, 48))[3] == 0,
                 'Frame pixels do not show the first position and opacity')
    blob = extract_png_bytes(contact)
    _require(blob is not None, 'Multi-time preview did not return an inline PNG')
    with Image.open(BytesIO(blob)) as png:
        _require(png.mode == 'RGBA' and png.size == (320, 96), 'Contact sheet size or alpha differs')
        alpha = [png.getpixel((x, 48))[3] for x in (32, 116, 192, 276)]
        _require(alpha == [204, 0, 0, 204], 'Contact sheet does not show the two positions in order')
    sheet.write_bytes(blob)
    return {'frame_png': str(frame), 'contact_sheet_png': str(sheet), 'contact_sheet_alpha': alpha,
            'bound_opacity': opacity['value']}


def _time_navigation(call, root):
    moves = [('start', {}, 0), ('nextFrame', {}, 1), ('forward10', {}, 11), ('previousFrame', {}, 10),
             ('back10', {}, 0), ('step', {'frames': 3}, 3), ('nextKey', {}, 12), ('previousKey', {}, 0)]
    bounds = [('nextInOut', {}, 3), ('layerOut', {}, 20), ('previousInOut', {}, 3),
              ('workAreaEnd', {}, 17), ('layerIn', {}, 3), ('workAreaStart', {}, 6),
              ('end', {}, 23), ('go', {'to': 'workStart'}, 6)]
    def commands(sequence):
        return [_command('time.' + move, **params) for move, params, _ in sequence]

    results = call([*_scene(), _motion(), *commands(moves),
                    _command('layer.timing', **{'in': 0.125, 'out': 0.875}),
                    _command('comp.workArea', start=0.25, end=0.75), *commands(bounds),
                    _tool('get_state')])
    readings = results[3:3 + len(moves)] + results[-len(bounds)-1:-1]
    for (move, _, frame), result in zip(moves + bounds, readings):
        _require(result['frame'] == frame and math.isclose(result['time'], frame / 24),
                 f'time.{move} expected frame {frame}, got {result}')
    comp = results[0]['comp']
    _require(results[-1]['state']['times'][str(comp)] == 254016000000 // 4,
             'The composition playhead did not retain the work area start')
    shot = root / 'next-key.png'
    call([*_scene(), _motion(), _command('time.nextKey'),
          _tool('render_frame', path=str(shot), transparent=True, inline=False)])
    with Image.open(shot) as png:
        _require(png.size == (160, 96) and png.mode == 'RGBA' and png.getpixel((116, 48))[3] == 255
                 and png.getpixel((32, 48))[3] == 0, 'Current-frame preview missed the next keyframe')
    return {'fps': 24, 'frames': {move: result['frame'] for (move, _, _), result in zip(moves + bounds, readings)},
            'next_key_preview': str(shot)}


def _save_reopen(call, root):
    project = root / 'native-edited.ecproj'
    _, _, _, effect, before, saved, blank, reopened, after = call([
        *_scene(), _motion(), _tool('add_effect', **LAYER, effect='ec.blur.gaussian', values={'blurriness': 12}),
        _tool('get_property', **BLUR), _tool('save_project', path=str(project)), _tool('open_project', new=True),
        _tool('open_project', path=str(project)), _tool('get_property', **BLUR),
    ])
    _require(effect['path'] == 'effects/#1' and before['value'] == 12, 'Effect parameter edit differs')
    _require(project.is_file() and not saved['dirty'], 'Save As did not write a clean project')
    _require(blank['items'] == [] and Path(reopened['path']) == project and not reopened['dirty'],
             'Reopening did not restore the saved project')
    _require(after['value'] == 12, 'Effect parameter changed after reopening')
    digest = file_hash.sha256(project)
    position, blur = call([_tool('get_property', **POSITION, time=0.5), _tool('get_property', **BLUR)], project=project)
    _require(position['value'][:2] == [116, 48] and len(position['keys']) == 2 and blur['value'] == 12,
             'New session did not read the saved animation and effect')
    _require(file_hash.sha256(project) == digest, 'Readback changed the saved project')
    return {'project': str(project), 'sha256': digest, 'blur': blur['value'], 'keyframes': len(position['keys'])}


def _undo_history(call, _):
    _, _, edited, undo, previous, redo, restored, history, origin, doc = call([
        *_scene(), _tool('set_property', **OPACITY, value=60),
        _tool('undo'), _tool('get_property', **OPACITY), _tool('redo'), _tool('get_property', **OPACITY),
        _tool('history'), _tool('history', goto=0), _tool('doc_inspect'),
    ])
    _require(edited['value'] == 60 and undo['steps'] == redo['steps'] == 1,
             'Opacity edit or undo/redo operation failed')
    _require((previous['value'], restored['value']) == (100, 60), 'Undo/redo did not restore opacity values')
    _require(any(s['current'] and s['index'] == history['current'] for s in history['states'])
             and history['current'] > 0 and origin['current'] == 0 and doc['activeComp'] is None,
             'History did not navigate back to the empty document')
    return {'undone_opacity': previous['value'], 'redone_opacity': restored['value']}


def _effect_roundtrip(call, root):
    catalog, = call([_tool('list_effects', compact=True)])
    ids = [item['id'] for item in catalog]
    _require(ids and len(ids) == len(set(ids)), 'Empty or duplicate EffectCraft effect IDs')
    projects = []
    previews = root / 'effect-previews'
    previews.mkdir()
    for start in range(0, len(ids), 24):
        group = ids[start:start + 24]
        project = root / f'effects-{start:04}.ecproj'
        changes = [_tool('add_effect', **LAYER, effect=effect) for effect in group]
        try:
            call([*_scene(), *changes, _tool('save_project', path=str(project))])
            layer, = call([_tool('get_layer', **LAYER)], project=project)
            stack = next(node for node in layer['properties']['children'] if node['match'] == 'effects')
            actual = [node['effect'] for node in stack['children']]
            _require(actual == group, f'Reopened effect IDs differ: {actual}')
            steps = _scene()
            frames = {}
            for index, effect in enumerate(group, start):
                path = previews / f'{index:04}.png'
                frames[effect] = path
                steps.extend([_tool('add_effect', **LAYER, effect=effect),
                              _tool('render_frame', comp=COMP, time=0, max_side=80, transparent=True,
                                    inline=False, path=str(path)), _tool('undo')])
            rendered = call(steps)[2:]
            for index, (effect, path) in enumerate(frames.items()):
                added, frame, undo = rendered[index * 3:index * 3 + 3]
                _require(added['index'] == 1 and undo['steps'] == 1, f'{effect}: previous effect still active')
                with Image.open(path) as image:
                    image.load()
                    _require(image.format == 'PNG' and image.mode in ('RGBA', 'RGB') and image.size == (80, 48)
                             and (frame['width'], frame['height']) == image.size, f'{effect}: invalid render')
        except Exception as exc:
            raise ValueError(f'{project.name} ({", ".join(group)}): {exc}') from exc
        projects.append({'path': str(project), 'sha256': file_hash.sha256(project), 'effects': group,
                         'preview_sha256': {effect: file_hash.sha256(path) for effect, path in frames.items()}})
    return {'effect_count': len(ids), 'preview_dir': str(previews), 'projects': projects}


def _command_batches(call, _):
    _, _, batch, with_swatch, _, undone, sequence, project = call([
        *_scene(), _tool('batch', label='Native atomic edit', steps=[
            {'command': 'layer.newSolid', 'params': {'name': 'Swatch', 'color': '#334455'}},
            {'command': 'layer.setSwitch', 'params': {'layers': ['$1.layer'], 'switch': 'solo', 'value': True}},
        ]), _tool('get_comp', comp=COMP), _tool('undo'), _tool('get_comp', comp=COMP),
        _tool('command_batch', steps=[
            {'id': 'time.set', 'params': {'time': 0.25}}, {'id': 'time.set', 'params': {'time': 0.5}},
        ]), _tool('get_project'),
    ])
    _require(batch['steps'] == 2 and any(
        layer['id'] == batch['results'][0]['layer'] and layer['name'] == 'Swatch' and layer['switches']['solo']
        for layer in with_swatch['layers']
    ), 'Batch could not use the first command result in the second command')
    _require([layer['name'] for layer in undone['layers']] == [LAYER['layer']], 'Batch did not undo as one edit')
    frames = [item['result']['frame'] for item in sequence['results'] if item['ok']]
    _require(sequence['completed'] == 2 and sequence['failed'] == 0 and frames == [6, 12] and project['time'] == 0.5,
             'Sequential command batch did not execute in order')
    return {'ordered_frames': frames, 'atomic_undo': True}


def _mask_edit(call, root):
    project = root / 'edited-mask.ecproj'
    target = {'layer': '$2.layer', 'mask': '$3.mask'}
    steps = [
        _command('comp.new', name=COMP, width=160, height=96),
        _command('layer.newSolid', name='Ink'), _command('mask.new', vertices=[[10, 10], [90, 10], [10, 90]]),
        _command('mask.insertVertex', **target, segment=0, t=0.5),
        _command('mask.setVertex', **target, index=1, point=[20, 5]),
        _command('mask.moveVertices', vertices=[dict(target, index=1)], delta=[5, 2]),
        _command('mask.convertVertex', **target, index=1, smooth=True),
        _command('mask.setClosed', **target, closed=False),
    ]
    batch, _ = call([_tool('batch', steps=[s['arguments'] for s in steps]), _tool('save_project', path=str(project))])
    prop, = call([_tool('get_property', comp=COMP, layer='Ink', path='masks/mask/path')], project=project)
    path = prop['value']['v']
    _require(batch['steps'] == len(steps) and path['vertices'] == [[10, 10], [25, 7], [90, 10], [10, 90]]
             and path['closed'] is False, 'Reopened mask vertices or closure differ')
    incoming, outgoing = path['in_tangents'][1], path['out_tangents'][1]
    _require(incoming[0] < 0 and incoming == [-v for v in outgoing], 'Smoothed mask vertex lost its tangents')
    return {'project': str(project), 'edited_path': path}


def verify_parenting(job, run, root):
    root.mkdir()
    layers = [
        {'type': 'shape', 'name': 'Badge', 'kind': 'rect', 'size': [8, 8], 'position': [38, 40],
         'fill': '#ff2222', 'parent': {'layer': 'Arm'}},
        {'type': 'null', 'name': 'Arm', 'anchor': [0, 0], 'position': [10, 8],
         'parent': {'layer': 'Pivot', 'compensate': False}},
        {'type': 'null', 'name': 'Pivot', 'anchor': [0, 0], 'keyframes': [
            {'path': 'position', 'interpolation': 'hold', 'keys': [
                {'time': 0, 'value': [20, 32]}, {'time': 0.5, 'value': [80, 32]}]}]},
    ]
    spec = root / 'rig.json'
    spec.write_text(json.dumps(dict(name='Rig', width=160, height=96, fps=8, duration=1, layers=layers)), encoding='utf-8')
    overlay = job('render-overlay', {'spec': str(spec), 'out': str(root / 'overlay'), 'no_cache': True})
    project = overlay['project']
    comp, = run('effectcraft', [_tool('get_comp', comp='Rig')], project=project)
    by_name = {row['name']: row for row in comp['layers']}
    _require(by_name['Badge']['parent'] == by_name['Arm']['id']
             and by_name['Arm']['parent'] == by_name['Pivot']['id'], 'Reopened parenting hierarchy differs')
    frames = job('preview', {'project': project, 'out': str(root / 'frames'), 'times': [0, 0.5]})['frames']
    bounds = []
    for frame in frames:
        with Image.open(frame['path']) as image:
            bounds.append(image.getchannel('A').getbbox())
    _require(bounds == [(34, 36, 42, 44), (94, 36, 102, 44)], f'Child did not follow the parent: {bounds}')
    return {'status': 'passed', 'project': project, 'child_bounds': bounds, 'movie': overlay['overlay_video']}


def verify_key_curves(job, run, root):
    root.mkdir()
    layer = {'type': 'shape', 'kind': 'rect', 'name': 'Badge', 'size': [8, 8], 'fill': '#ff2222', 'keyframes': [
        {'path': 'position', 'interpolation': 'linear', 'keys': [
            {'time': 0, 'value': [20, 48], 'spatial_tangents': {'out': [0, -40], 'break': True}},
            {'time': 1, 'value': [100, 48], 'spatial_tangents': {'in': [0, -40], 'break': True}}]},
        {'path': 'opacity', 'interpolation': 'linear', 'keys': [
            {'time': 0, 'value': 0, 'ease': [{'side': 'out', 'dim': 0, 'speed': 0, 'influence': 75}]},
            {'time': 1, 'value': 100}]},
    ]}
    spec = root / 'curves.json'
    spec.write_text(json.dumps(dict(name='Curves', width=160, height=96, fps=8, duration=2, layers=[layer])), encoding='utf-8')
    output = job('render-overlay', {'spec': str(spec), 'out': str(root / 'overlay'), 'preview_time': 0.5, 'no_cache': True})
    project = output['project']
    pos, opacity = run('effectcraft', [_tool('get_property', layer='Badge', path='transform/' + path, time=0.5)
                                       for path in ('position', 'opacity')], project=project)
    _require(math.dist(pos['value'][:2], [60, 18]) < 0.1 and 0 < opacity['value'] < 50,
             f"Reopened motion curve or opacity easing differs: {pos['value']}, {opacity['value']}")
    with Image.open(output['preview_png']) as image:
        alpha = image.getchannel('A')
        _require(alpha.getbbox() == (56, 14, 64, 22) and abs(alpha.getpixel((60, 18)) - opacity['value']*2.55) <= 1,
                 'Rendered pixels differ from the sampled spatial and temporal curves')
    prop = {'layer': opacity['layer'], 'prop': opacity['uid']}
    initial, final = [dict(prop, time=t) for t in (0, 1)]
    revised = root / 'retimed.ecproj'
    def cmd(name, **args):
        return _command('keys.' + name, **args)

    steps = [cmd('info', keys=[initial]), cmd('select', keys=[final]), cmd('nudgeForward'), cmd('info'),
             cmd('nudgeBackward'), cmd('copy'), cmd('paste', layers=[prop['layer']], path='transform/opacity', time=1.5),
             cmd('info'), cmd('delete'), cmd('set', **prop, time=1, newTime=1.25, value=80),
             cmd('deselectAll'), cmd('info'), _tool('save_project', path=str(revised))]
    handles, selected, _, later, _, copied, pasted, duplicate, deleted, moved, _, selection, _ = run(
        'effectcraft', steps, project=project)
    _require(handles[0]['outEase'] == [{'influence': 75, 'speed': 0}] and later[0]['time'] == 1.125
             and selected == copied == pasted == deleted == 1 and duplicate[0]['time'] == 1.5
             and moved['time'] == 1.25 and not selection, 'Key selection, easing or retiming differs')
    read, = run('effectcraft', [_tool('get_property', layer='Badge', path='transform/opacity', time=0.5)], project=revised)
    _require([(k['time'], k['value']) for k in read['keys']] == [(0, 0), (1.25, 80)], 'Retimed keys failed to persist')
    group_edit = _reverse_opacity(run, revised, prop)
    # Check the retimed project as it will appear on a FilmCraft video track.
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=160x96:r=8:d=2',
              '-c:v', 'libx264', '-pix_fmt', 'yuv420p', root / 'blue.mp4'])
    plan = {'schema_version': 2, 'name': 'Animated badge', 'canvas': {'width': 160, 'height': 96, 'fps': 8},
            'clips': [{'path': 'blue.mp4', 'start': 0, 'duration': 2}],
            'overlays': [{'project': revised.name, 'comp': 'Curves', 'start': 0, 'duration': 2}]}
    plan_path = root / 'plan.json'
    plan_path.write_text(json.dumps(plan), encoding='utf-8')
    final = root / 'badge.mp4'
    built = job('build', {'plan': str(plan_path), 'out': str(root / 'cut'), 'export': str(final)})
    samples = root / 'frames.rgb'
    core.run([ffmpeg, '-v', 'error', '-xerror', '-i', final, '-map', '0:v:0', '-pix_fmt', 'rgb24',
              '-f', 'rawvideo', samples])
    rgb = samples.read_bytes()
    stride = 160*96*3
    _require(built['export']['strict_decode'] == 'passed' and len(rgb) == 16*stride, 'Unexpected final cut frame count')
    mov = built['overlays'][0]['overlay_video']
    _require(mov['pix_fmt'] == 'yuva444p12le' and mov['strict_decode'] == 'passed', 'Invalid transparent curve overlay')
    alpha_path = root / 'alpha.gray'
    core.run([ffmpeg, '-v', 'error', '-xerror', '-i', mov['path'], '-vf', 'alphaextract', '-pix_fmt', 'gray',
              '-f', 'rawvideo', alpha_path])
    alpha_bytes = alpha_path.read_bytes()
    _require(len(alpha_bytes) == 16*160*96, 'Missing alpha frames')
    sampled = []
    for frame, x, y, expected in [(0, 20, 48, 0), (4, 60, 18, read['value']), (10, 100, 48, 80)]:
        pixel = frame*160*96 + y*160 + x
        _require(abs(alpha_bytes[pixel] - expected*2.55) <= 1, f'Encoded alpha differs at frame {frame}')
        offset = pixel*3
        sampled.append(list(rgb[offset:offset+3]))
    _require(sampled[0][0] < 10 and sampled[0][2] > 240 and 10 < sampled[1][0] < 128
             and sampled[2][0] > 180 and 40 < sampled[2][2] < sampled[2][0],
             f'FilmCraft composite differs at the start, midpoint or retimed key: {sampled}')
    return {'status': 'passed', 'project': project, 'revised': str(revised), 'preview': output['preview_png'],
            'midpoint': pos['value'], 'midpoint_opacity': opacity['value'], 'retimed_key': moved['time'],
            'final_cut': str(final), 'sample_rgb': sampled, 'reversed_opacity': group_edit}


def _reverse_opacity(run, project, prop):
    """Reverse both opacity keys, compress time, set velocity and move the hold by two frames."""
    def cmd(name, **args):
        return _command('keys.' + name, **args)

    steps = [cmd('select', keys=[dict(prop, time=0)], selectProperties=True), cmd('selectFollowing'),
             cmd('timeReverse'), cmd('transform', timeScale=0.5, timeAnchor=0), cmd('easyEase'),
             cmd('velocity', inSpeed=10, inInfluence=40, outSpeed=30, outInfluence=60), cmd('info'),
             cmd('toggleHold'), cmd('nudge', frames=2), cmd('info'),
             _tool('get_property', layer='Badge', path='transform/opacity', time=0.5)]
    _, following, reverse, scale, ease, velocity, handles, hold, nudged, keys, sample = run(
        'effectcraft', steps, project=project)
    _require(following == reverse == scale['keys'] == ease == velocity == hold == nudged == 2
             and handles[0]['outEase'] == [{'influence': 60, 'speed': 30}]
             and handles[1]['inEase'] == [{'influence': 40, 'speed': 10}], 'Grouped velocity edits differ')
    _require([(k['time'], k['value'], k['out']) for k in keys] == [(0.25, 80, 'hold'), (0.875, 0, 'hold')]
             and sample['value'] == 80, 'Reversing, compressing or shifting the hold changed its sampled opacity')
    return {'times': [k['time'] for k in keys], 'sample': sample['value']}


def verify_camera_focus_target(job, run, root):
    root.mkdir()
    target = '主角 "A"'
    spec = {'name': 'Focus', 'width': 192, 'height': 108, 'fps': 8, 'duration': 1, 'layers': [
        {'type': 'camera', 'name': '摄影机', 'position': [96, 54, -300], 'poi': [96, 54, 0],
         'dof': True, 'focus_target': target},
        {'type': 'shape', 'name': target, 'three_d': True, 'kind': 'rect', 'size': [64, 36],
         'fill': '#ffaa11', 'keyframes': [{'path': 'position', 'interpolation': 'linear', 'keys': [
             {'time': 0, 'value': [96, 54, 0]}, {'time': .75, 'value': [96, 54, 150]}]}]}]}
    spec_path = root / 'focus.json'
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf8')
    output = job('render-overlay', {'spec': str(spec_path), 'out': str(root / 'render'), 'no_cache': True})
    times = [0, .375, .75]
    samples = run('effectcraft', [_tool('get_property', layer='摄影机', path='cameraOptions/focusDistance', time=t)
                                  for t in times], output['project'])
    distances = [row['evaluated'] for row in samples]
    _require(distances == [300, 375, 450] and all(row.get('expression') for row in samples),
             'Camera focus did not follow the animated target after reopening the project')
    movie = output['overlay_video']
    _require(movie['pix_fmt'] == 'yuva444p12le' and movie['strict_decode'] == 'passed',
             'Focus-target overlay failed alpha export')
    return {'status': 'passed', 'project': output['project'], 'movie': movie['path'], 'times': times,
            'evaluated_focus': distances}


def verify_vertex_masks(job, root):
    root.mkdir()
    results = {}
    for name, expected in [('triangle', [255, 0, 0]), ('curved', [255, 255, 0]), ('inverted', [0, 0, 255])]:
        mask = {'vertices': [[12, 40], [92, 40], [12, 90]], 'closed': True}
        if name != 'triangle':
            mask.update(inTangents=[[0, 0], [0, -40], [0, 0]], outTangents=[[0, -40], [0, 0], [0, 0]])
        if name == 'inverted':
            mask['inverted'] = True
        spec = {'name': 'Ink', 'width': 160, 'height': 96, 'fps': 8, 'duration': 0.5,
                'layers': [{'type': 'solid', 'name': 'Ink layer', 'color': '#ee1111', 'masks': [mask]}]}
        spec_path = root / f'{name}.json'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        output = job('render-overlay', {'spec': str(spec_path), 'out': str(root / name), 'no_cache': True,
                                        'no_video': name != 'curved'})
        with Image.open(output['preview_png']) as preview:
            alpha = [preview.getpixel(p)[3] for p in [(18, 48), (52, 20), (110, 40)]]
        _require(alpha == expected, f'{name} mask preview alpha differs: {alpha}')
        results[name] = {'alpha': alpha, 'project': output['project'], 'preview': output['preview_png']}
        if name == 'curved':
            movie = output['overlay_video']
            _require(movie['strict_decode'] == 'passed' and movie['pix_fmt'] == 'yuva444p12le',
                     'Curved mask transparent movie failed validation')
            results[name]['movie'] = movie
            plan = {'schema_version': 2, 'name': 'Masked ink', 'canvas': {'width': 160, 'height': 96, 'fps': 8},
                    'clips': [{'path': 'blue.mp4', 'start': 0, 'duration': 0.5}], 'overlays': [dict(spec, start=0)]}
            ffmpeg = core.tool('ffmpeg')
            core.run([ffmpeg, '-v', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=160x96:r=8:d=0.5',
                      '-c:v', 'libx264', '-pix_fmt', 'yuv420p', root / 'blue.mp4'])
            plan_path = root / 'plan.json'
            plan_path.write_text(json.dumps(plan), encoding='utf-8')
            final = root / 'masked.mp4'
            job('build', {'plan': str(plan_path), 'out': str(root / 'cut'), 'export': str(final),
                          'no_overlay_cache': True})
            raw = root / 'decoded.rgb'
            core.run([ffmpeg, '-v', 'error', '-xerror', '-i', final, '-map', '0:v:0', '-pix_fmt', 'rgb24',
                      '-f', 'rawvideo', raw])
            data = raw.read_bytes()
            stride = 160 * 96 * 3
            _require(len(data) == 4 * stride, 'Masked cut frame count differs')
            for start in range(0, len(data), stride):
                frame = Image.frombytes('RGB', (160, 96), data[start:start + stride])
                for point in ((18, 48), (52, 20)):
                    red, _, blue = frame.getpixel(point)
                    _require(red > 200 and blue < 40, f'Masked ink missing in the final cut at {point}')
                red, _, blue = frame.getpixel((110, 40))
                _require(blue > 200 and red < 40, 'Mask obscures the blue background outside the contour')
            results[name]['final_cut'] = {'path': str(final), 'frames_verified': len(data) // stride}
    return {'status': 'passed', 'masks': results}


def verify_adjustment(job, run, root):
    root.mkdir()
    spec = root / 'grade.json'
    layers = [
        {'type': 'solid', 'name': 'Base', 'color': '#d02010'},
        {'type': 'adjustment', 'name': 'Grade', 'effects': ['ec.channel.invert']},
        {'type': 'shape', 'name': 'Badge', 'kind': 'rect', 'size': [20, 20], 'fill': '#20c040'},
    ]
    spec.write_text(json.dumps(dict(name='Stage', width=128, height=96, fps=8, duration=1, layers=layers)), encoding='utf-8')
    output = job('render-overlay', {'spec': str(spec), 'out': str(root / 'overlay'), 'no_cache': True})
    project = output['project']
    comp, = run('effectcraft', [_tool('get_comp', comp='Stage')], project=project)
    top, grade, base = comp['layers']
    _require([top['name'], grade['name'], base['name']] == ['Badge', 'Grade', 'Base'] and grade['switches']['adjustment'],
             'Adjustment layer or stacking order changed after reopening')
    grouped = root / 'precomposed.ecproj'
    precomp, _ = run('effectcraft', [
        _command('layer.precompose', layers=[base['id'], grade['id']], name='Plate', mode='move', open=False),
        _tool('save_project', path=str(grouped)),
    ], project=project)
    outer, inner = run('effectcraft', [_tool('get_comp', comp='Stage'), _tool('get_comp', comp='Plate')], project=grouped)
    _require(inner['id'] == precomp['comp'] and outer['layers'][1]['id'] == precomp['layer']
             and [l['name'] for l in inner['layers']] == ['Grade', 'Base'], 'Precomposition changed layer membership')
    preview = job('preview', {'project': str(grouped), 'comp': 'Stage', 'times': [0], 'out': str(root / 'preview')})
    with Image.open(output['preview_png']) as before, Image.open(preview['frames'][0]['path']) as after:
        _require(before.size == after.size == (128, 96) and before.mode == 'RGBA'
                 and before.tobytes() == after.convert('RGBA').tobytes(), 'Precomposing changed the rendered frame')
        _require(before.getpixel((10, 10)) == (47, 223, 239, 255) and before.getpixel((64, 48)) == (32, 192, 64, 255),
                 'Adjustment failed to invert just the layers underneath it')
    return {'status': 'passed', 'project': project, 'precomposition': str(grouped), 'preview': output['preview_png']}


def _render_queue(call, root):
    movie = root / 'queued.mov'
    first_frame = root / 'queued-first-frame.png'
    _, _, _, queued, rendered = call([
        *_scene(), _motion(), _command('renderQueue.add', comp=COMP, format='prores', output=str(movie),
                                       timeSpan='custom', start=0.5, end=0.75,
                                       proresProfile='4444', audio='off', channels='rgba'),
        _command('renderQueue.render', wait=True),
    ])
    _require(queued['frames'] == 6 and rendered['failed'] == 0 and rendered['items'][0]['status'] == 'Done',
             'Native queue did not render the requested six-frame interval')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(movie), '-f', 'null', '-'])
    probe = core.run([core.tool('ffprobe'), '-v', 'error', '-count_frames', '-show_entries',
                      'stream=codec_name,profile,pix_fmt,nb_read_frames', '-of', 'json', str(movie)])
    streams = json.loads(probe.stdout)['streams']
    _require(len(streams) == 1 and streams[0] == {
        'codec_name': 'prores', 'profile': '4444', 'pix_fmt': 'yuva444p12le', 'nb_read_frames': '6',
    }, 'Decoded native queue output differs from six ProRes 4444 RGBA frames')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(movie), '-frames:v', '1',
              '-pix_fmt', 'rgba', '-threads:v', '1', str(first_frame)])
    with Image.open(first_frame) as png:
        _require(png.getpixel((32, 48))[3] == 0 and png.getpixel((116, 48))[3] == 255,
                 'Decoded queue output does not start at the second keyframe')
    return {'movie': str(movie), 'sha256': file_hash.sha256(movie), 'strict_decode': 'passed', 'frames': 6,
            'first_frame_png': str(first_frame)}


def _script_ui(call, _):
    def ui(action, **args):
        return _tool('script_ui', action=action, **args)

    script = ("var w=new Window('palette','Review');"
              "var e=w.add('edittext',undefined,'初稿',{name:'caption'});"
              "var b=w.add('button',undefined,'校对',{name:'review'});"
              "b.onClick=function(){e.text=e.text+' 完成'}; w.show();")
    empty, created, opened, _, _, tree, closed, remaining = call([
        ui('list'), _tool('run_script', code=script), ui('list'),
        ui('set', window='Review', widget='caption', value='新字幕'),
        ui('click', window='Review', widget='review'), ui('get', window='Review'),
        ui('close', window='Review'), ui('list'),
    ])
    _require(empty == remaining == [] and created['ok'] and closed['ok']
             and [w['title'] for w in opened] == ['Review'], 'ScriptUI palette lifecycle differs')
    control = next(c for c in tree['root']['children'] if c['name'] == 'caption')
    _require(control['text'] == '新字幕 完成', 'ScriptUI edit or click handler did not update the caption')
    return {'actions': ['list', 'set', 'click', 'get', 'close'], 'text': control['text']}


def _photocraft_import(call, root):
    source = root / 'two-layers.pcraft'
    copyfile(Path(__file__).resolve().parents[1] / 'fixtures' / source.name, source)
    expected = Image.new('RGB', (32, 24), (180, 30, 30))
    expected.paste((32, 192, 64), (8, 6, 18, 14))
    results = {}
    for mode in ('footage', 'composition', 'compositionLayerSizes'):
        project = root / f'{mode}.ecproj'
        imported, _ = call([
            _command('file.import', paths=[str(source)], importAs=mode, newComp=True),
            _tool('save_project', path=str(project)),
        ])
        _require(not imported['errors'], f'{mode}: PhotoCraft import errors: {imported["errors"]}')
        comp, preview = call([_tool('get_comp'), _tool('render_preview', time=0)], project=project)
        layers = [layer['name'] for layer in comp['layers']]
        _require(layers == ([source.name] if mode == 'footage' else ['Badge', 'Background']),
                 f'{mode}: reopened layer order differs: {layers}')
        png = extract_png_bytes(preview)
        with Image.open(BytesIO(png)) as image:
            _require(image.size == expected.size and image.convert('RGB').tobytes() == expected.tobytes(),
                     f'{mode}: reopened composite differs from the original two-color plate')
        path = root / f'{mode}.png'
        path.write_bytes(png)
        results[mode] = {'project': str(project), 'layers': layers, 'warnings': imported.get('warnings', []),
                         'preview': str(path), 'sha256': file_hash.sha256(path)}
    return results


def _camera_pivot(call, root):
    point, start, camera = [30, 20, 0], [80, 48, -200], 'Shot Camera'
    params = {'comp': COMP, 'layer': camera, 'path': 'transform/position'}
    project = root / 'camera-pivot.ecproj'
    _, _, created, orbit, pan, dolly, _ = call([
        *_scene(), _command('layer.newCamera', name=camera, position=start, poi=[80, 48, 0]),
        _command('camera.orbit', yaw=10, pitch=5, mode='aroundCursor', point=point),
        _command('camera.pan', dx=2, dy=3, mode='underCursor', point=point),
        _command('camera.dolly', amount=4, mode='towardsCursor', point=point),
        _tool('save_project', path=str(project)),
    ])
    for move in (orbit, pan, dolly):
        _require(move['layer'] == created['layer'] and move['pivot'] == point, 'Wrong camera or pivot')
    _require(orbit['position'] != start and math.isclose(math.dist(start, point), math.dist(orbit['position'], point)),
             'Orbit did not preserve radius around the pivot')
    offset = [p - o for p, o in zip(pan['position'], orbit['position'])]
    _require(math.dist(pan['position'], orbit['position']) > 0 and
             all(math.isclose(delta, p - o) for delta, p, o in zip(offset, pan['poi'], orbit['poi'])),
             'Pan did not translate the camera and point of interest together')
    _require(math.isclose(math.dist(pan['position'], point) - math.dist(dolly['position'], point), 4),
             'Dolly did not close the requested distance to the pivot')
    reopened, = call([_tool('get_property', **params)], project=project)
    _require(math.dist(reopened['value'], dolly['position']) < 1e-6, 'Reopened camera position differs')
    return {'project': str(project), 'pivot': point, 'position': reopened['value']}


def _script_results(call, root):
    sentinel = root / 'after-failed-script.ecproj'
    js = root / 'rename-layer.jsx'
    js.write_text("app.project.activeItem.layer('Badge').name = 'Editorial';", encoding='utf-8')
    _, _, run, alias, renamed, state = call([
        *_scene(), _command('script.run', code='false'),
        _tool('command_run', id='script.run', params={'code': '2 + 3'}),
        _command('file.runScript', path=str(js)), _tool('get_comp')])
    _require(run['ok'] and run['result'] is False and alias['ok'] and alias['result'] == 5 and renamed['ok']
             and state['layers'][0]['name'] == 'Editorial', 'Successful script results or JSX edits changed')
    errors = {}
    for step in (_tool('run_script', code="throw new Error('layout failed')"),
                 _command('script.run', code="throw new Error('layout failed')")):
        try:
            call([*_scene(), step, _tool('save_project', path=str(sentinel))])
        except RuntimeError as exc:
            _require('layout failed' in str(exc) and not sentinel.exists(), 'Script error was lost or published a project')
            errors[step['tool']] = 'stopped before save'
        else:
            raise ValueError('Public job accepted an unsuccessful script')
    return {'false_result': run['result'], 'renamed_layer': state['layers'][0]['name'], 'script_errors': errors}


def _text_editing(call, root):
    import effectcraft_text_cases
    return effectcraft_text_cases.verify(call, root / 'text-editing')


def _queue_management(call, root):
    import ec_render_queue_cases
    return ec_render_queue_cases.verify(call, root / 'queue-management')


def _confined_headless(call, root):
    folders, = call([_tool('agent_folders')])
    _require(bool(folders.get('read_folder')) and bool(folders.get('write_folder')),
             f'Confined headless EffectCraft did not report automation folders: {folders}')
    sentinel = root / 'after-confined-script.ecproj'
    js = root / 'confined-rename.jsx'
    js.write_text("app.project.activeItem.layer('Badge').name = 'Forbidden';", encoding='utf-8')
    refusals = {}
    cases = (
        ('script_ui', _tool('script_ui', action='list')),
        ('run_script', _tool('run_script', code='false')),
        ('script.run', _command('script.run', code='false')),
        ('file.runScript', _command('file.runScript', path=str(js))),
    )
    for name, step in cases:
        try:
            call([*_scene(), step, _tool('save_project', path=str(sentinel))])
        except RuntimeError as exc:
            _require('confined' in str(exc).lower() and not sentinel.exists(),
                     f'{name} failed unexpectedly or wrote a project: {exc}')
            refusals[name] = 'refused (confined)'
        else:
            raise AssertionError(f'Confined headless EffectCraft accepted {name}')
    return {'agent_folders': folders, 'refusals': refusals}


def verify(run, work_dir, *, version=None) -> dict:
    """Return case-level status from jobs returning ordered, decoded native tool results."""
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    root = Path(mkdtemp(prefix='effectcraft-native-', dir=work_dir))
    cases = {}
    checks = [_catalog, _document, _animation, _time_navigation, _save_reopen, _undo_history, _command_batches,
              _mask_edit, _render_queue, _effect_roundtrip]
    skipped = {}
    parsed = parse_semver(version)
    if parsed is not None and parsed[:3] >= (0, 27, 0):
        checks.extend((_camera_pivot, _photocraft_import, _text_editing, _queue_management, _confined_headless))
        skipped['script_ui'] = 'Headless MCP is confined in EffectCraft 0.27.0+; scripts use CLI script mode'
        skipped['script_results'] = 'Headless MCP is confined in EffectCraft 0.27.0+; verified via effectcraft-script-cli'
    elif parsed is None or parsed[:3] >= (0, 26, 0):
        checks.extend((_script_ui, _camera_pivot, _photocraft_import, _text_editing, _queue_management, _script_results))
    else:
        checks.append(_script_ui)
        skipped['camera_pivot'] = 'Explicit camera pivot introduced in EffectCraft 0.26.0'
        skipped['photocraft_import'] = 'Layered PhotoCraft import introduced in EffectCraft 0.26.0'
    for check in checks:
        tools = []

        def call(calls, project=None):
            tools.extend(step['tool'] for step in calls)
            results = run('effectcraft', calls, project=str(project) if project is not None else None)
            _require(isinstance(results, list) and len(results) == len(calls), 'Native result count differs from calls')
            return results

        try:
            result = {'status': 'passed', 'evidence': check(call, root)}
        except Exception as exc:
            result = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
        cases[check.__name__[1:]] = {**result, 'tools': sorted(set(tools))}

    return {
        'status': 'passed' if all(case['status'] == 'passed' for case in cases.values()) else 'failed',
        'backend': 'effectcraft', 'work_dir': str(root), 'cases': cases,
        'passed_tools': sorted({tool for case in cases.values() if case['status'] == 'passed' for tool in case['tools']}),
        'skipped': skipped,
    }
