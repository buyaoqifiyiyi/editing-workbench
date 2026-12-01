"""Verify native alpha and luma mattes while replacing EffectCraft footage."""
from PIL import Image

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


def verify(run, root):
    root.mkdir()
    red, green, matte = (root / f'{name}.png' for name in ('red', 'green', 'matte'))
    size = (64, 32)
    Image.new('RGBA', size, (255, 0, 0, 255)).save(red)
    Image.new('RGBA', size, (0, 255, 0, 255)).save(green)
    with Image.new('RGBA', size, (0, 0, 0, 255)) as image:
        image.paste((255, 255, 255, 128), (32, 0, 64, 32))
        image.save(matte)
    assets = (red, green, matte)
    source_hashes = {path.name: sha256(path) for path in assets}

    def ec(calls, project=None):
        return run('effectcraft', calls, project)

    def save(path):
        return _tool('save_project', path=str(path))

    def layer_from_import(index):
        return {**_command('layer.addItem', item=None),
                'bindings': [{'from': [2, 'items', index], 'to': ['params', 'item']}]}

    original, replaced, cleared = (root / name for name in ('original.ecproj', 'replaced.ecproj', 'cleared.ecproj'))
    _, imported, target, plate, *_ = ec([
        _command('comp.new', name='Track matte', width=160, height=96, frameRate=8, duration=2),
        _command('file.import', paths=[str(path) for path in assets]),
        layer_from_import(0), layer_from_import(2),
        _command('layer.timing', layers=['red.png'], **{'in': .25, 'out': 1.25}),
        _tool('set_property', layer='red.png', path='transform/opacity', value=75), save(original),
    ])
    overlay, matte_layer = target['layer'], plate['layer']
    before = sha256(original)

    def track_matte(matte, **params):
        return _command('layer.setTrackMatte', layer=overlay, matte=matte, **params)

    def render(time=.5):
        return _tool('render_frame', time=time, transparent=True)

    def pixels(reply, name):
        image = _rgba(reply)
        image.save(root / f'{name}.png')
        return [image.getpixel((x, 48)) for x in (56, 102, 130)]

    modes = {'alpha': [191, 96, 0], 'alphaInverted': [0, 95, 0],
             'luma': [0, 96, 0], 'lumaInverted': [191, 95, 0]}
    results = ec([call for mode in modes for call in (track_matte(matte_layer, kind=mode), render())], original)
    for (mode, expected), reply in zip(modes.items(), results[1::2], strict=True):
        rgba = pixels(reply, mode)
        _require([p[3] for p in rgba] == expected and all(p[:3] == (255, 0, 0) for p in rgba if p[3]),
                 f'{mode} did not apply the expected matte weights: {rgba}')

    new_item = imported['items'][1]
    _, replacement, _ = ec([
        track_matte(matte_layer, kind='alpha'),
        _command('layer.replaceSource', layer=overlay, item=new_item), save(replaced),
    ], original)
    _require(replacement['item'] == new_item and replacement['layers'] == [overlay],
             'Source replacement targeted the wrong item or layer')
    composition, image, early, _clear, _saved = ec([
        _tool('get_comp'), render(), render(0), track_matte(None), save(cleared),
    ], replaced)
    layer, = (row for row in composition['layers'] if row['id'] == overlay)
    actual = pixels(image, 'replaced')
    _require(layer['name'] == 'red.png' and (layer['in'], layer['out']) == (.25, 1.25)
             and layer['trackMatte'] == {'kind': 'Alpha Matte', 'layer': matte_layer}
             and actual == [(0, 255, 0, 191), (0, 255, 0, 96), (0, 0, 0, 0)]
             and not _rgba(early).getbbox(),
             'Replacing the source lost matte, timing, opacity or layer identity after reopening')
    composition, image = ec([_tool('get_comp'), render()], cleared)
    layer, = (row for row in composition['layers'] if row['id'] == overlay)
    cleared_pixels = pixels(image, 'cleared')
    _require(layer['trackMatte'] is None
             and cleared_pixels == [(0, 255, 0, 191), (0, 255, 0, 191), (0, 0, 0, 0)]
             and sha256(original) == before and source_hashes == {path.name: sha256(path) for path in assets},
             'Clearing the matte did not persist, or an input was changed')
    return {'status': 'passed', 'mode_alpha': modes, 'replaced_pixels': actual, 'cleared_pixels': cleared_pixels,
            'source_sha256': source_hashes, 'replacement_project_sha256': sha256(replaced)}
