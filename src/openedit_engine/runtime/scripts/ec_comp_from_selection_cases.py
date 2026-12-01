"""Verify EC compositions built from selected media and their direct dependencies."""
from PIL import Image

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


def verify(run, root):
    root.mkdir()
    names = ('red.png', 'green.png', 'blue.png')
    for name, color in zip(names, ('#ff0000', '#00ff00', '#0000ff'), strict=True):
        Image.new('RGB', (160, 96), color).save(root / name)
    hashes = {name: sha256(root / name) for name in names}
    base = root / 'media.ecproj'
    imported, saved = run('effectcraft', [
        _command('file.import', paths=[str(root / name) for name in names]),
        _tool('save_project', path=str(base)),
    ])
    items = imported['items']
    _require(len(items) == 3 and not imported['errors'] and not saved['dirty'], 'Media import failed')
    base_hash = sha256(base)
    modes = {}
    for mode, options, times, starts in (
            ('sequence', {'single': True, 'sequence': True, 'duration': 1}, (.3, 1.3, 2.3), (0, 1.001, 2.002)),
            ('overlap', {'single': True, 'sequence': True, 'overlap': True,
                         'overlapDuration': .4, 'duration': 1}, (.3, 1.1, 1.7), (0, .601, 1.202))):
        project = root / f'{mode}.ecproj'
        selected, made, saved = run('effectcraft', [
            _command('project.select', items=items), _command('file.newCompFromSelection', **options),
            _tool('save_project', path=str(project)),
        ], base)
        _require(selected == items and len(made['comps']) == 1 and not saved['dirty'], f'{mode}: creation failed')
        comp_id = made['comps'][0]
        comp, state, *replies = run('effectcraft', [
            _tool('get_comp', comp=comp_id), _tool('get_state'),
            *[_command('project.usedIn', item=item) for item in items],
            *[_tool('render_frame', comp=comp_id, time=time, transparent=True) for time in times],
        ], project)
        layers, dependencies, frames = comp['layers'], replies[:3], replies[3:]
        _require([row['name'] for row in layers] == list(names) and
                 all(row['type'] == 'Footage' for row in layers) and
                 all(abs(row['in'] - start) < .002 for row, start in zip(layers, starts, strict=True)),
                 f'{mode}: layer order or placement differs: {layers}')
        _require(all(dep['item'] == item and dep['count'] == 1 and
                     dep['comps'] == [{'id': comp_id, 'name': comp['name'], 'layers': 1}]
                     for dep, item in zip(dependencies, items, strict=True)), f'{mode}: wrong dependencies')
        pixels = []
        for name, reply in zip(names, frames, strict=True):
            image = _rgba(reply)
            image.save(root / f'{mode}-{name}')
            pixels.append(image.getpixel((80, 48)))
        _require(pixels == [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255)],
                 f'{mode}: reopened frames differ: {pixels}')
        modes[mode] = {'comp': comp_id, 'frame_rate': comp['frameRate'], 'duration': comp['duration'],
                       'layers': [{'id': row['id'], 'name': row['name'], 'in': row['in'], 'out': row['out']}
                                  for row in layers], 'sample_times': times, 'pixels': pixels,
                       'dependencies': dependencies}
        if mode == 'overlap':
            overlap_times = (.8, 1.4)
            overlap_frames = run('effectcraft', [
                _tool('render_frame', comp=comp_id, time=time, transparent=True) for time in overlap_times
            ], project)
            overlap_pixels = []
            for index, reply in enumerate(overlap_frames):
                image = _rgba(reply)
                image.save(root / f'overlap-mixed-{index}.png')
                overlap_pixels.append(image.getpixel((80, 48)))
            _require(overlap_pixels == [(255, 0, 0, 255), (0, 255, 0, 255)],
                     f'Overlap compositing order differs: {overlap_pixels}')
            modes[mode]['overlap_times'] = overlap_times
            modes[mode]['overlap_pixels'] = overlap_pixels
        if mode == 'sequence':
            sequence_id, green_layer = comp_id, layers[1]['id']
            version = state['app']['version']

    # A later edit must persist as an ordinary editable layer; a parent comp is a direct user of the sequence.
    edited = root / 'edited.ecproj'
    _, parent, _, saved = run('effectcraft', [
        _tool('set_property', comp=sequence_id, layer=green_layer, path='transform/opacity', value=50),
        _command('comp.new', name='Parent', width=160, height=96, frameRate=24, duration=3),
        _command('layer.addItem', item=sequence_id), _tool('save_project', path=str(edited)),
    ], root / 'sequence.ecproj')
    prop, nested, source, preview = run('effectcraft', [
        _tool('get_property', comp=sequence_id, layer=green_layer, path='transform/opacity'),
        _command('project.usedIn', item=sequence_id), _command('project.usedIn', item=items[1]),
        _tool('render_frame', comp=sequence_id, time=1.3, transparent=True),
    ], edited)
    image = _rgba(preview)
    image.save(root / 'editable-green.png')
    _require(not saved['dirty'] and prop['value'] == 50 and image.getpixel((80, 48)) == (0, 255, 0, 128) and
             nested['count'] == 1 and nested['comps'] == [{'id': parent['comp'], 'name': 'Parent', 'layers': 1}] and
             source['count'] == 1 and source['comps'][0]['id'] == sequence_id,
             'Editable layer or direct nested dependency did not survive reopening')

    multiple = root / 'multiple.ecproj'
    selected, created, saved = run('effectcraft', [
        _command('project.select', items=items), _command('file.newCompFromSelection', duration=1),
        _tool('save_project', path=str(multiple)),
    ], base)
    ids = created['comps']
    _require(selected == items and len(ids) == 3 and not saved['dirty'], 'Separate composition creation failed')
    results = run('effectcraft', [*[_tool('get_comp', comp=cid) for cid in ids],
                                  *[_command('project.usedIn', item=item) for item in items],
                                  *[_tool('render_frame', comp=cid, time=.3, transparent=True) for cid in ids]], multiple)
    comps, dependencies, frames = results[:3], results[3:6], results[6:]
    _require(all(len(comp['layers']) == 1 and comp['layers'][0]['name'] == name and
                 comp['layers'][0]['type'] == 'Footage' and dep['count'] == 1 and
                 dep['comps'][0]['id'] == cid
                 for comp, name, dep, cid in zip(comps, names, dependencies, ids, strict=True)),
             'Separate compositions or dependencies differ after reopening')
    pixels = [_rgba(reply).getpixel((80, 48)) for reply in frames]
    _require(pixels == modes['sequence']['pixels'], f'Separate composition frames differ: {pixels}')
    _require(sha256(base) == base_hash and all(sha256(root / name) == digest for name, digest in hashes.items()),
             'Source project or media changed')
    return {'status': 'passed', 'version': version, 'modes': modes,
            'multiple': {'comps': ids, 'pixels': pixels, 'dependencies': dependencies},
            'editable_opacity': prop['value'], 'nested_dependency': nested,
            'source_sha256': hashes, 'base_sha256': base_hash}
