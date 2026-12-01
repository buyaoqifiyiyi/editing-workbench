"""Verify EC's native content fill modes through the public MCP runner."""
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw

from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


def verify(run, root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='ec-content-fill-', dir=root))
    cases = {}
    for name, methods in (('solid', ('edgeBlend', 'object', 'surface')),
                          ('gradient', ('edgeBlend', 'object', 'surface'))):
        case = work / name
        case.mkdir()
        cases[name] = _verify_plate(run, case, name, methods)
    return {'status': 'passed', 'work_dir': str(work), 'cases': cases}


def _color(name, x, y):
    return (60, 160, 90, 255) if name == 'solid' else (30 + x, 60 + y, 90, 255)


def _verify_plate(run, work, name, methods):
    source, base = work / 'hole.png', work / 'base.ecproj'
    image = Image.new('RGBA', (96, 64))
    image.putdata([_color(name, x, y) for y in range(64) for x in range(96)])
    ImageDraw.Draw(image).rectangle((40, 24, 55, 39), fill=(0, 0, 0, 0))
    image.save(source)

    before = work / 'before.png'
    _, imported, comp, _, _, _ = run('effectcraft', [
        _tool('open_project', new=True),
        _command('file.import', paths=[str(source)], newComp=True),
        _tool('get_comp'),
        _command('comp.workArea', start=0, end=0.1),
        _tool('render_frame', time=0, transparent=True, max_side=0, inline=False, path=str(before)),
        _tool('save_project', path=str(base)),
    ])
    _require(not imported['errors'] and len(comp['layers']) == 1, 'Could not import the hole fixture')
    with Image.open(before) as png:
        alpha = png.convert('RGBA').getchannel('A')
        _require(alpha.size == (96, 64), 'Imported plate dimensions changed')
        for y in range(64):
            for x in range(96):
                expected = 0 if 40 <= x <= 55 and 24 <= y <= 39 else 255
                _require(alpha.getpixel((x, y)) == expected,
                         f'Imported hole alpha differs at {(x, y)}')
    layer = comp['layers'][0]['id']
    original_hash, source_hash = sha256(base), sha256(source)
    results = {}
    for method in methods:
        results[method] = _verify_method(run, work, base, comp, layer, name, method)
    _require(sha256(base) == original_hash and sha256(source) == source_hash,
             'Fill modified the original project or source image')
    return {'status': 'passed', 'source_project_sha256': original_hash,
            'source_image_sha256': source_hash, 'methods': results}


def _verify_method(run, work, base, comp, layer, name, method):
    output = work / method
    filled = work / f'{method}.ecproj'
    settings, generated, after, _ = run('effectcraft', [
        _command('contentFill.set', method=method, range='workArea', alphaExpansion=0),
        _command('contentFill.generate', layer=layer, outputDir=str(output), wait=True),
        _tool('get_comp'),
        _tool('save_project', path=str(filled)),
    ], project=str(base))
    _require(settings['method'] == method and settings['range'] == 'workArea',
             f'Fill settings were not applied: {settings}')
    frames = sorted(output.glob('*.png'))
    _require(len(frames) == 3 and generated['frames'] == len(frames)
             and {Path(path).resolve() for path in generated['files']} == {frame.resolve() for frame in frames},
             f'Fill output did not match the isolated PNG sequence: {generated}')
    hole_errors = []
    for frame in frames:
        with Image.open(frame) as png:
            rgba = png.convert('RGBA')
            _require(rgba.size == (96, 64), f'Unexpected frame size: {frame}')
            for index, pixel in enumerate(rgba.getdata()):
                x, y = index % 96, index // 96
                color = _color(name, x, y)
                errors = [abs(a - b) for a, b in zip(pixel[:3], color[:3])]
                hole = 40 <= x <= 55 and 24 <= y <= 39
                tolerance = 12 if hole and name == 'gradient' and method != 'edgeBlend' else (2 if name == 'solid' else 4)
                _require(pixel[3] == 255 and max(errors) <= tolerance,
                         f'Wrong filled pixel at {(x, y)} in {frame.name}: {pixel}')
                if hole:
                    hole_errors.extend(errors)
    mean_error = sum(hole_errors) / len(hole_errors)
    _require(mean_error <= 3, f'{method} mean hole RGB error is {mean_error:.2f}')
    previews = [work / f'{method}-reopened-{index:05}.png' for index in range(len(frames))]
    reopened, *renders = run('effectcraft', [
        _tool('get_comp'),
        *[_tool('render_frame', time=index / comp['frameRate'], transparent=True,
                max_side=0, inline=False, path=str(path)) for index, path in enumerate(previews)],
    ], project=str(filled))
    _require(len(after['layers']) > len(comp['layers']) and after['layers'] == reopened['layers'],
             'Fill layer was not preserved on reopening the saved project')
    for frame, preview in zip(frames, previews):
        with Image.open(frame) as expected, Image.open(preview) as actual:
            _require(expected.convert('RGBA').tobytes() == actual.convert('RGBA').tobytes(),
                     f'Reopened project render differs from fill frame: {preview.name}')
    return {'status': 'passed', 'project': str(filled), 'frames_verified': len(frames),
            'reopened_frames_verified': len(renders),
            'hole_mean_rgb_error': mean_error, 'hole_max_rgb_error': max(hole_errors),
            'fill': generated, 'output_dir': str(output)}
