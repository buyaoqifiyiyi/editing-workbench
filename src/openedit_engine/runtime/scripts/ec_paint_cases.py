"""Reopen editable paint strokes and compare retouched pixels across a rendered frame range."""
from PIL import Image, ImageDraw

from ec_render_queue_cases import _streams
from effectcraft_native_cases import _command, _require, _tool
import runtime_core as core


def verify(run, root):
    root.mkdir()
    plate = root / 'plate.png'
    size = (120, 80)
    blue, green, red = (0, 51, 102), (0, 221, 51), (255, 0, 0)
    image = Image.new('RGB', size, blue)
    ImageDraw.Draw(image).rectangle((10, 10, 29, 29), fill=green)
    image.save(plate)
    base = root / 'plate.ecproj'
    _, comp, presets, _ = run('effectcraft', [
        _command('file.import', paths=[str(plate)], newComp=True), _tool('get_comp'), _command('paint.presets'),
        _tool('save_project', path=str(base))])
    layer = comp['layers'][0]['id']
    fps = comp['frameRate']
    preset = next(p for p in presets if p['diameter'] == 3 and p['hardness'] == 100)

    def stroke(kind, points, **opts):
        return _command('paint.stroke', layer=layer, kind=kind, points=points, diameter=10,
                        hardness=100, opacity=100, flow=100, **opts)

    project = root / 'retouch.ecproj'
    selected, settings, sampled, brushed, cloned, erased, timed, _ = run('effectcraft', [
        _command('paint.brushPreset', preset=preset['name']), _command('paint.options', opacity=80),
        _command('paint.setCloneSource', layer=layer, point=[20, 20]),
        stroke('brush', [[40, 40], [90, 40]], color=[1, 0, 0, 1]),
        stroke('clone', [[85, 55], [90, 55]], cloneSource=layer, clonePosition=[20, 20]),
        stroke('eraser', [[55, 38], [55, 42]], eraseMode='paintOnly'),
        stroke('eraser', [[15, 18], [25, 22]], frame=3, durationMode='singleFrame', eraseMode='layerSourceAndPaint'),
        _tool('save_project', path=str(project))], base)
    _require(selected['preset'] == preset['index'] and (settings['diameter'], settings['opacity']) == (3, 80)
             and sampled == {'layer': layer, 'point': [20, 20]}, 'Brush preset, options or clone sampling differs')
    _require(len({p['stroke'] for p in (brushed, cloned, erased, timed)}) == 4, 'Missing editable stroke IDs')
    movie = root / 'retouch.mov'
    queued, _, _, _ = run('effectcraft', [
        _command('renderQueue.add', comp=comp['id'], format='prores', output=str(movie), timeSpan='custom',
                 start=0, end=8 / fps, proresProfile='4444', channels='rgba', audio='off'),
        _command('renderQueue.render', wait=True), _command('paint.removeStroke', layer=layer, stroke=erased['stroke']),
        _tool('render_frame', time=0, transparent=True, inline=False, path=str(root / 'restored.png'))], project)
    with Image.open(root / 'restored.png') as still:
        pixels = still.convert('RGB')
        _require(pixels.getpixel((55, 40)) == red and pixels.getpixel((85, 55)) == green,
                 'Removing the eraser did not restore the brush while preserving the clone')
    stream, = _streams(movie)
    _require(stream['codec_name'] == 'prores' and stream['pix_fmt'] == 'yuva444p12le'
             and int(stream['nb_read_frames']) == queued['frames'] == 8, 'Incorrect paint movie format or duration')
    raw = root / 'frames.rgba'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', movie,
              '-pix_fmt', 'rgba', '-f', 'rawvideo', raw])
    data = raw.read_bytes()
    stride = size[0] * size[1] * 4
    _require(len(data) == 8 * stride, 'Incomplete decoded paint movie')
    alpha = []
    for start in range(0, len(data), stride):
        im = Image.frombytes('RGBA', size, data[start:start + stride])
        for xy, rgb in [((55, 40), blue), ((80, 40), red), ((85, 55), green)]:
            pixel = im.getpixel(xy)
            _require(max(abs(a-b) for a, b in zip(pixel[:3], rgb)) < 8 and pixel[3] == 255,
                     f'Paint/erase/clone differs at frame {start // stride}, {xy}: {pixel}')
        alpha.append(im.getpixel((20, 20))[3])
    _require(alpha == [255, 255, 255, 0, 255, 255, 255, 255], f'Single-frame eraser timing differs: {alpha}')
    return {'status': 'passed', 'project': str(project), 'movie': str(movie), 'strict_decode': 'passed',
            'source_alpha': alpha, 'frames': len(alpha)}
