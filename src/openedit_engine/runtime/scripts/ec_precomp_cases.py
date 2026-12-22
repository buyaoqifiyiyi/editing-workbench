"""Exercise native nesting and compare source graphs, marker times and rendered parent frames."""
import base64
from io import BytesIO
import json

from PIL import Image

from openedit_engine.software_detection import parse_semver
from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


FRAMES = (5, 6, 11, 12, 35, 36, 41, 42)


def _frames(comp, frames=FRAMES):
    return [_tool('render_frame', comp=comp, time=f / 24, transparent=True) for f in frames]


def _rgba(reply):
    with Image.open(BytesIO(extract_png_bytes(reply))) as png:
        return png.convert('RGBA')


def _same(reference, actual):
    return len(reference) == len(actual) and all(a.size == b.size and a.tobytes() == b.tobytes()
                                                 for a, b in zip(reference, actual))


def _live_unpack(call, project, parent, layer):
    def request(tool, arguments):
        return call('craft_session', {'action': 'call', 'session_id': sid, 'tool': tool, 'arguments': arguments})

    def native(tool, **args):
        reply = request(tool, args)
        _require(not reply.is_error, str(reply.content))
        return json.loads(reply.content[0].text)

    def cmd(name, **params):
        return native('execute_command', command=name, params=params)

    def frame():
        reply = request('render_frame', {'comp': parent, 'time': .75, 'transparent': True})
        with Image.open(BytesIO(base64.b64decode(next(x.data for x in reply.content if x.type == 'image')))) as png:
            return png.convert('RGBA')

    opened = call('craft_session', {'action': 'open', 'backend': 'effectcraft', 'project': str(project)})
    _require(not opened.is_error, str(opened.content))
    sid = json.loads(opened.content[0].text)['session_id']
    try:
        baseline = native('get_project')
        graph = cmd('comp.miniFlowchart')['graph']
        _require(graph['activeComp'] == parent and native('get_project') == baseline,
                 'Reading the source graph changed the current comp, undo history, selection or playhead')
        native('set_property', comp=parent, layer=layer, path='transform/opacity', value=60)
        before, state = frame(), native('get_project')
        warnings = cmd('layer.unprecompose', layer=layer, dryRun=True)['warnings']
        denied = request('command_run', {'id': 'layer.unprecompose', 'params': {'layer': layer}})
        _require(warnings and denied.is_error and warnings[0] in str(denied.content)
                 and native('get_project') == state and frame().tobytes() == before.tobytes(),
                 'Default unpack did not preserve the warned-about edit')
        forced = cmd('layer.unprecompose', layer=layer, force=True)
        _require(forced['warnings'] == warnings and before.getchannel('A').getextrema()[1] == 153
                 and frame().getchannel('A').getextrema()[1] == 255, 'Forced unpack did not expose the opacity loss')
        native('undo')
        _require(frame().tobytes() == before.tobytes() and native('get_comp')['layers'][0]['id'] == layer,
                 'Undo did not restore the pre-comp and its opacity')
        cmd('layer.setSwitch', layers=[layer], switch='lock', value=True)
        denied = request('execute_command', {'command': 'layer.unprecompose', 'params': {'layer': layer, 'force': True}})
        _require(denied.is_error and 'locked' in str(denied.content).lower() and frame().tobytes() == before.tobytes(),
                 'Locked pre-comp was expanded')
        return {'warnings': warnings, 'forced_layers': forced['layers'], 'undo_pixel_match': True}
    finally:
        call('craft_session', {'action': 'close', 'session_id': sid})


def _graph(call, grouped, root, parent, child, wrapper):
    logo = root / 'logo.png'
    Image.new('RGBA', (12, 8), '#12abef').save(logo)
    project = root / 'references.ecproj'
    imported, _, _, owner, _, spare, _, _ = call([
        _command('file.import', paths=[str(logo)]),
        {**_command('layer.addItem', item=None), 'bindings': [{'from': [1, 'items', 0], 'to': ['params', 'item']}]},
        _command('layer.addItem', item=child), _command('comp.new', name='Second parent'),
        _command('layer.addItem', item=child), _command('comp.new', name='Unrelated'),
        _command('comp.open', comp=parent), _tool('save_project', path=str(project))], grouped)
    state, full, focused, raw, after = call([
        _tool('get_project'), _command('comp.flowchart'), _tool('command_run', id='comp.miniFlowchart', params={}),
        {**_command('comp.flowchart'), 'native': True}, _tool('get_project')], project)
    tree = full['graph']
    second, orphan, item = owner['comp'], spare['comp'], imported['items'][0]
    expected = sorted([(parent, child), (parent, child), (parent, item), (second, child)])
    _require(state == after and raw == {'frontend': 'comp.flowchart'} and tree['activeComp'] == parent
             and sorted((e['comp'], e['source']) for e in tree['edges']) == expected
             and {n['id'] for n in tree['nodes']} == {parent, child, second, orphan, item}
             and len({e['layer'] for e in tree['edges']}) == 4, 'Project graph omitted an item or repeated reference')
    edge, = (e for e in tree['edges'] if e['layer'] == wrapper)
    _require((edge['startTime'], edge['inPoint'], edge['outPoint']) == (.25, .25, 1.75), 'Wrong nested layer timing')
    _require({n['id'] for n in focused['graph']['nodes']} == {parent, child, item}, 'Mini graph included unrelated items')
    _, view = call([_command('comp.open', comp=child), _command('comp.miniFlowchart')], project)
    _require({e['comp'] for e in view['graph']['edges']} == {parent, second}
             and len(view['graph']['edges']) == 3 and view['graph']['activeComp'] == child,
             'Mini graph missed a parent composition or a repeated use')
    (root / 'sources.json').write_text(json.dumps(tree, indent=2, ensure_ascii=False), encoding='utf-8')
    return {'project': str(project), 'nodes': len(tree['nodes']), 'references': len(tree['edges']),
            'graph': str(root / 'sources.json')}


def _replace_footage(call, root, seed, main):
    path = root / 'logo.png'
    seed_with_logo, kept, swapped = [root / (s + '.ecproj') for s in ('logo-used-twice', 'leave-attributes', 'replaced')]
    image, layer, _, _, other, _, _, _ = call([
        _command('file.import', paths=[str(path)]),
        {**_command('layer.addItem', item=None), 'bindings': [{'from': [1, 'items', 0], 'to': ['params', 'item']}]},
        {**_tool('set_property', comp=main, layer=None, path='transform/position', value=[112, 64]),
         'bindings': [{'from': [2, 'layer'], 'to': ['layer']}]},
        {**_tool('set_property', comp=main, layer=None, path='transform/opacity', value=60),
         'bindings': [{'from': [2, 'layer'], 'to': ['layer']}]},
        _command('comp.new', name='Other placement', width=160, height=96, duration=2, frameRate=24),
        {**_command('layer.addItem', item=None), 'bindings': [{'from': [1, 'items', 0], 'to': ['params', 'item']}]},
        _command('comp.open', comp=main), _tool('save_project', path=str(seed_with_logo))], seed)
    other = other['comp']
    views = _frames(main, [18]) + _frames(other, [18])
    original = list(map(_rgba, call(views, seed_with_logo)))
    _require(original[0].getpixel((112, 64))[3] == 153 and original[1].getpixel((80, 48))[3] == 255,
             'Shared source placement or opacity was lost')
    group, _ = call([_command('layer.precompose', layers=[layer['layer']], name='Logo plate', mode='leave', open=False),
                     _tool('save_project', path=str(kept))], seed_with_logo)
    prop, *frames = call([_tool('get_property', comp=main, layer=group['layer'], path='transform/opacity'), *views], kept)
    _require(group['layer'] == layer['layer'] and prop['value'] == 60 and _same(original, list(map(_rgba, frames))),
             'Leave-attributes mode changed parent layer identity, opacity or program frame')
    replacement, _ = call([_command('file.replaceWithPrecomp', item=image['items'][0]),
                           _tool('save_project', path=str(swapped))], kept)
    graph, *frames = call([_command('comp.flowchart'), *views], swapped)
    uses = {(e['comp'], e['source']) for e in graph['graph']['edges']}
    source = replacement['comp']
    _require(replacement['replaced'] == 2 and uses == {(main, group['comp']), (group['comp'], source),
             (other, source), (source, image['items'][0])} and _same(original, list(map(_rgba, frames))),
             'Replacing shared footage broke a reference or changed the picture')
    _, *frames = call([_tool('set_property', comp=source, layer=replacement['layer'], path='transform/opacity', value=0),
                       *views], swapped)
    hidden = list(map(_rgba, frames))
    _require(hidden[0].getpixel((112, 64))[3] == 0 and hidden[1].getpixel((80, 48))[3] == 0,
             'Editing the replacement did not propagate through both parents')
    return {'project': str(swapped), 'replaced': replacement['replaced'], 'parent_layer': group['layer']}


def verify(run, root, session_call, inspect_template, *, version=None):
    root.mkdir()
    parsed = parse_semver(version)
    confined_open = parsed is not None and parsed[:3] >= (0, 27, 0)
    seed, grouped, edited, expanded = [root / name for name in ('seed.ecproj', 'grouped.ecproj', 'edit.ecproj', 'expanded.ecproj')]

    def call(steps, project=None):
        return run('effectcraft', steps, project)

    steps = [_command('comp.new', name='Main', width=160, height=96, frameRate=24, duration=2)]
    for name, x, fill, start, end in [('Red', 40, '#ff0000', .25, 1.5), ('Blue', 52, '#0000ff', .5, 1.75)]:
        steps += [_command('layer.newShape', name=name, position=[x, 40], size=[36, 24], fill=fill, kind='rect'),
                  _command('layer.timing', layers=[name], **{'in': start, 'out': end})]
    comp, red, _, blue, _, _ = call([*steps, _tool('save_project', path=str(seed))])
    parent = comp['comp']
    ids = [red['layer'], blue['layer']]
    originals = list(map(_rgba, call(_frames(parent), seed)))
    colors = [p.getpixel((46, 40)) for p in originals]
    _require(colors == [(0, 0, 0, 0), (255, 0, 0, 255), (255, 0, 0, 255), (0, 0, 255, 255),
                        (0, 0, 255, 255), (0, 0, 255, 255), (0, 0, 255, 255), (0, 0, 0, 0)],
             'Reference overlap or trim frames differ')
    group, _ = call([_command('layer.precompose', layers=ids, name='Title', mode='move', open=False, adjustDuration=True),
                     _tool('save_project', path=str(grouped))], seed)
    child, wrapper = group['comp'], group['layer']
    digest = sha256(grouped)
    _require(_same(originals, list(map(_rgba, call(_frames(parent), grouped)))), 'Creating trimmed child changed parent pixels')
    graph = _graph(call, grouped, root, parent, child, wrapper)
    footage = _replace_footage(call, root, seed, parent)
    if confined_open:
        try:
            call([_command('layer.openSource', layer=wrapper)], grouped)
        except RuntimeError as exc:
            _require('confined' in str(exc).lower(), f'Unexpected layer.openSource failure: {exc}')
        else:
            raise AssertionError('Confined headless EffectCraft accepted layer.openSource')
        open_nested = _command('comp.open', comp=child)
    else:
        open_nested = _command('layer.openSource', layer=wrapper)
    opened, info, area, _, _, _, mark, _, _ = call([
        open_nested, _command('comp.info'), _command('comp.workAreaToSelection', layers=[ids[1]]),
        _command('comp.addMarker', time=.25, comment='Beat'),
        _tool('set_property', comp=child, layer=ids[1], path='transform/position', value=[92, 40]),
        _command('comp.close'), _command('markers.nested', layer=wrapper),
        _tool('set_property', comp=parent, layer=wrapper, path='transform/position', value=[90, 48]),
        _tool('save_project', path=str(edited))], grouped)
    _require(opened['comp'] == child and info['duration'] == 1.5 and area == {'start': .25, 'end': 1.5}
             and [(m['comment'], m['nestedTime'], m['time']) for m in mark] == [('Beat', .25, .5)],
             'Trimmed child duration, work area or remapped marker differs')
    preview = list(map(_rgba, call(_frames(parent), edited)))
    _require(preview[3].getpixel((102, 40)) == (0, 0, 255, 255) and preview[3].getpixel((46, 40)) == (255, 0, 0, 255),
             'Child edit or outer translation was lost in the parent render')
    preview[3].save(root / 'edited-parent.png')
    args = inspect_template['arguments']
    inspect = {**inspect_template, 'arguments': {**args, 'params': {**args['params'], 'layer': wrapper}}}
    before, dry, after, unwrapped, _ = call([
        _tool('get_project'), inspect, _tool('get_project'),
        _command('layer.unprecompose', layer=wrapper), _tool('save_project', path=str(expanded))], edited)
    state, *replies = call([_tool('get_comp'), *_frames(parent)], expanded)
    _require(before == after and dry == {'dryRun': True, 'warnings': []} and not unwrapped['warnings']
             and [l['id'] for l in state['layers']] == unwrapped['layers']
             and [(l['name'], l['in'], l['out']) for l in state['layers']] == [('Blue', .5, 1.75), ('Red', .25, 1.5)]
             and _same(preview, list(map(_rgba, replies))), 'Expanded layer order, timing or pixels changed')
    refusal = _live_unpack(session_call, grouped, parent, wrapper)
    _require(sha256(grouped) == digest, 'A live edit or graph inspection wrote to the saved source')
    return {'status': 'passed', 'seed': str(seed), 'grouped': str(grouped), 'expanded': str(expanded), 'preview': str(root / 'edited-parent.png'),
            'marker': mark, 'graph': graph, 'shared_footage': footage, 'frames_verified': list(FRAMES), 'live_unpack': refusal}
