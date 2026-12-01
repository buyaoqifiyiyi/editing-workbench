"""Compare native layer style output to the unstyled plate and exercise headless style options."""
from io import BytesIO

from PIL import Image

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import COMP, LAYER, _command, _require, _scene, _tool


def _pixels(result):
    with Image.open(BytesIO(extract_png_bytes(result))) as png:
        return png.convert('RGBA')


def verify(run, root, inspect_template):
    root.mkdir()
    render = _tool('render_frame', comp=COMP, time=0, transparent=True)

    def call(steps, project=None):
        return run('effectcraft', steps, project)

    _, _, source, initial = call([*_scene(), render, _command('layer.style.list')])
    base = _pixels(source)
    base.save(root / 'base.png')
    changed = {}
    for row in initial['available']:
        name = row['style']
        _, _, added, styles, styled, _, cleared, original = call([
            *_scene(), _command('layer.style.' + name), _command('layer.style.list'), render,
            _command('layer.style.removeAll'), _command('layer.style.list'), render])
        style, = styles['styles']
        _require(style['enabled'] and style['style'] == name and style['uid'] == added['styles'][0]['uid']
                 and not cleared['styles'], f'Unexpected layer style state for {name}')
        pixels = _pixels(styled)
        changes = sum(a != b for a, b in zip(base.getdata(), pixels.getdata()))
        _require(pixels.size == base.size and changes and _pixels(original).tobytes() == base.tobytes(),
                 f'{name} did not alter the expected plate or removing it changed the original')
        pixels.save(root / (name + '.png'))
        changed[name] = changes
    _require(changed, 'No layer styles declared')
    props = {**inspect_template, 'arguments': {**inspect_template['arguments'], **LAYER}}
    project = root / 'styled.ecproj'
    path = 'layerStyles/colorOverlay/color'
    _, _, _, options, _, _, lighting, _ = call([
        *_scene(), _command('layer.style.add', style='colorOverlay'), props,
        _tool('set_property', **LAYER, path=path, value=[0, 1, 0, 1]),
        _command('layer.style.globalLight', angle=75, altitude=50), _command('layer.style.globalLight'),
        _tool('save_project', path=str(project))])
    _require(path in {p['path'] for p in options['properties']} and lighting == {'angle': 75., 'altitude': 50.},
             'The native style option or composition light is missing')
    green, value, _, disabled, _, removed, all_styles = call([
        render, _tool('get_property', **LAYER, path=path), _command('layer.style.toggle', layer='Badge',
        style='colorOverlay', value=False), render, _command('layer.style.remove', layer='Badge', style='colorOverlay'),
        _command('layer.style.list', layer='Badge'), _command('layer.style.showAll', layers=['Badge'])], project)
    result = _pixels(green)
    _require(result.getpixel((32, 48)) == (0, 255, 0, 255) and value['value'] == [0, 1, 0, 1]
             and _pixels(disabled).tobytes() == base.tobytes() and not removed['styles']
             and {s['style'] for s in all_styles['styles']} == set(changed),
             'Persisted overlay, disabled appearance or all-styles list disagrees')
    result.save(root / 'green-overlay.png')
    return {'status': 'passed', 'project': str(project), 'changed_pixels': changed, 'preview': str(root / 'green-overlay.png')}
