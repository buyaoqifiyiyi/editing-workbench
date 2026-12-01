"""Verify EffectCraft footage replacement, refreshed pixels and placeholders via public MCP."""
from PIL import Image

from craft_session_cases import _png, _text_json, headless_session
from effectcraft_native_cases import _require
from file_hash import sha256


def verify(call, run, root):
    root.mkdir()
    red = root / 'original.png'
    green = root / 'replacement.png'
    original = root / 'original.ecproj'
    changed = root / 'changed.ecproj'
    placeholder = root / 'placeholder.ecproj'
    Image.new('RGB', (160, 96), 'red').save(red)
    Image.new('RGB', (160, 96), 'lime').save(green)
    original_media_hash = sha256(red)

    def command(native, name, /, **params):
        return _text_json(native('execute_command', command=name, params=params))

    def save(native, path):
        _require(not _text_json(native('save_project', path=str(path)))['dirty'], f'Could not save {path.name}')

    def readout(native, name):
        comp_state = _text_json(native('get_comp', comp=comp))
        row, = comp_state['layers']
        _require(row['id'] == layer, 'Footage edit changed the timeline layer identity')
        position = _text_json(native('get_property', comp=comp, layer=layer, path='transform/position'))['value']
        with _png(native('render_frame', comp=comp, time=1, transparent=True), root / f'{name}.png') as image:
            pixel = image.convert('RGBA').getpixel((70, 45))
        return {'span': [row[k] for k in ('in', 'out', 'start', 'stretch')], 'position': position, 'rgba': list(pixel)}

    with headless_session(call, 'effectcraft') as native:
        comp = command(native, 'comp.new', name='Footage replacement', width=160, height=96,
                       frameRate=24, duration=3)['comp']
        item, = command(native, 'file.import', paths=[str(red)])['items']
        layer = command(native, 'layer.addItem', comp=comp, item=item)['layer']
        _text_json(native('set_property', comp=comp, layer=layer, path='transform/position', value=[70, 45]))
        save(native, original)
    original_hash = sha256(original)

    with headless_session(call, 'effectcraft', original) as native:
        before = readout(native, 'before')
        _require(before['rgba'] == [255, 0, 0, 255], f'Wrong source fixture: {before}')
        command(native, 'file.replaceFootage', item=item, path=str(green))
        replaced = readout(native, 'replaced')
        _require(replaced == {**before, 'rgba': [0, 255, 0, 255]}, f'Replacement lost layer settings: {replaced}')
        Image.new('RGB', (160, 96), 'blue').save(green)
        refreshed = command(native, 'file.reloadFootage', item=item)
        reloaded = readout(native, 'reloaded')
        _require(refreshed['reloaded'] == 1 and reloaded == {**before, 'rgba': [0, 0, 255, 255]},
                 f'Refresh did not load the new pixels or changed layer settings: {reloaded}')
        save(native, changed)
    with headless_session(call, 'effectcraft', changed) as native:
        reopened = readout(native, 'reopened')
        _require(reopened == reloaded, f'Reopened project changed refreshed footage: {reopened}')
        _require(not command(native, 'file.findMissing', what='footage')['items'], 'Linked project reported missing footage')

    moved = root / 'replacement-moved.png'
    green.rename(moved)
    from effectcraft_native_cases import _command
    batch, = run('effectcraft', [_command('file.findMissing', what='footage')], changed)
    _require(batch['items'] == [item], f'Batch workbench did not detect the missing file: {batch}')
    with headless_session(call, 'effectcraft', changed) as native:
        absent = readout(native, 'missing')
        missing = command(native, 'file.findMissing', what='footage')['items']
        state = _text_json(native('get_project'))
        footage, = (row for row in state['items'] if row['id'] == item)
        _require(missing == [item] and absent['rgba'] == [0, 0, 0, 0] and not state['dirty'],
                 f'Expected a read-only missing-footage result after moving the linked file: {missing}, {footage}, {absent}')
        command(native, 'file.replaceWithPlaceholder', item=item, width=160, height=96, frameRate=24, duration=3)
        replaced_with_placeholder = readout(native, 'placeholder')
        _require(replaced_with_placeholder == {**before, 'rgba': [0, 0, 0, 0]},
                 f'Placeholder was not transparent or changed layer settings: {replaced_with_placeholder}')
        save(native, placeholder)
    with headless_session(call, 'effectcraft', placeholder) as native:
        _require(readout(native, 'placeholder-reopened') == replaced_with_placeholder,
                 'Reopened placeholder did not preserve timeline settings and transparency')
    _require(sha256(original) == original_hash and sha256(red) == original_media_hash,
             'Replacing footage changed an original project or asset')
    return {'status': 'passed', 'item': item, 'layer': layer, 'before': before, 'replaced': replaced,
            'reloaded': reloaded, 'reopened': reopened, 'missing_items': missing,
            'placeholder': replaced_with_placeholder, 'original_hash': original_hash, 'media_hash': original_media_hash}
