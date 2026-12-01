"""Reopen two masks, revise one and compare its preview with the encoded alpha."""
from copy import deepcopy
import json

from PIL import Image, ImageChops

from ec_layout_cases import _image
from ec_render_queue_cases import _streams
from effectcraft_native_cases import _command, _require, _tool
import runtime_core as core


def _interpolate(run, root):
    project = root / 'morph.ecproj'
    created, solid, mask, shape, _ = run('effectcraft', [
        _command('comp.new', name='Morph', width=144, height=96, duration=1, frameRate=8),
        _command('layer.newSolid', name='Window'),
        _command('mask.new', closed=True, vertices=[[12,30], [36,30], [36,54], [12,54]]),
        _tool('get_property', layer='Window', path='masks/mask/path'),
        _tool('save_project', path=str(project))], None)
    start = shape['value']
    end = deepcopy(start)
    for vertex in end['v']['vertices']:
        vertex[0] += 80
    target = dict(layer=solid['layer'], mask=mask['mask'])
    prop = dict(layer=solid['layer'], path='masks/mask/path')
    options = dict(keyframeRate=8, linearVertexPaths=True, oneToOne=True)
    revised = root / 'interpolated.ecproj'
    _, config, result, _ = run('effectcraft', [
        _tool('add_keyframe', **prop, keys=[dict(time=0, value=start), dict(time=.75, value=end)],
              interpolation='linear'),
        _command('mask.interpolationOptions', **options),
        _command('mask.interpolate', **target, times=[0,.75], **options),
        _tool('save_project', path=str(revised))], project)
    _require(all(config[k] == v for k,v in options.items()) and result['keys'] == 5,
             'Expected five generated mask keys between the two endpoints')
    native, = run('effectcraft', [_tool('get_property', **prop)], revised)
    keys = native['keys']
    _require(len(keys) == 7 and all(key['compTime'] == i / 8 and key['value']['v']['closed']
             and abs(key['value']['v']['vertices'][0][0] - (12 + 80*i/6)) < .001
             for i, key in enumerate(keys)), 'Saved mask keys differ from the requested path')
    movie = root / 'interpolated.mov'
    run('effectcraft', [_command('renderQueue.add', comp=created['comp'], format='prores',
                                 output=str(movie), proresProfile='4444', channels='rgba', audio='off'),
                        _command('renderQueue.render', wait=True)], revised)
    video, = _streams(movie)
    _require(video['pix_fmt'] == 'yuva444p12le' and video['codec_name'] == 'prores', 'Lost mask alpha')
    raw = root / 'morph.gray'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', movie, '-vf', 'alphaextract',
              '-pix_fmt', 'gray', '-f', 'rawvideo', raw])
    stride = 144 * 96
    pixels = raw.read_bytes()
    _require(len(pixels) == 8 * stride, 'Incorrect morph movie length')
    boxes = []
    for i in range(8):
        alpha = Image.frombytes('L', (144,96), pixels[i*stride:(i+1)*stride])
        box = alpha.point(lambda a: 255 if a >= 128 else 0).getbbox()
        x = 12 + 80 * min(i,6) / 6
        _require(box and abs(box[0]-x) <= 1 and abs(box[2]-x-24) <= 1 and box[1::2] == (30,54),
                 f'Frame {i} mask bounds differ: {box}')
        boxes.append(box)
    return dict(project=str(revised), movie=str(movie), keys=len(keys), bounds=boxes)


def verify(job, run, root):
    root.mkdir()
    spec = dict(name='Badge', width=128, height=96, duration=.5, fps=8, layers=[{
        'type': 'solid', 'name': 'Ink', 'color': '#ff5533', 'masks': [
            {'shape': 'rect', 'rect': [4, 4, 12, 12]},
            {'shape': 'rect', 'rect': [28, 24, 64, 48], 'feather': 8, 'opacity': 60,
             'expansion': 4, 'featherFalloff': 'linear'}]}])
    source = root / 'overlay.json'
    source.write_text(json.dumps(spec), encoding='utf8')
    built = job('render-overlay', dict(spec=str(source), out=str(root / 'overlay'), no_cache=True))
    movie = built['overlay_video']
    _require(movie['strict_decode'] == 'passed' and movie['pix_fmt'] == 'yuva444p12le', 'Invalid overlay encoding')
    with Image.open(built['preview_png']) as frame:
        expected = frame.getchannel('A')
    samples = [expected.getpixel((x, 48)) for x in (12, 20, 24, 28, 60)]
    _require(samples[0] == 0 < samples[1] < samples[2] < samples[3] == samples[4] == 153
             and expected.getpixel((9, 9)) == 255, f'Wrong mask opacity or falloff: {samples}')
    raw = root / 'alpha.gray'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', movie['path'], '-vf', 'alphaextract',
              '-pix_fmt', 'gray', '-f', 'rawvideo', raw])
    pixels = raw.read_bytes()
    stride = expected.width * expected.height
    _require(len(pixels) == 4 * stride, 'Incorrect mask movie length')
    for start in range(0, len(pixels), stride):
        alpha = Image.frombytes('L', expected.size, pixels[start:start + stride])
        _require(ImageChops.difference(alpha, expected).getextrema()[1] <= 2, 'Encoded mask differs from preview')

    def edit(steps, project=built['project']):
        return run('effectcraft', steps, project)

    layer, = edit([_tool('get_layer', layer='Ink')])
    first, second = next(g['children'] for g in layer['properties']['children'] if g['match'] == 'masks')
    settings = [{p['match']: p['value'] for p in group['children']} for group in (first, second)]
    _require([(p['feather'], p['opacity'], p['expansion']) for p in settings] ==
             [([0, 0], 100, 0), ([8, 8], 60, 4)], 'Mask settings were lost or applied to the wrong mask')
    target = {'layer': layer['id'], 'mask': second['uid']}
    def command(name, **params):
        return _command(name, **target, **params)

    revised = root / 'local-feather.ecproj'
    frame = _tool('render_frame', time=0, transparent=True)
    added, _, _ = edit([command('mask.featherPoint.add', segment=0, t=.5, radius=18, tension=40),
                        command('mask.featherPoint.set', index=0, radius=24), _tool('save_project', path=str(revised))])
    listed, rendered, _, cleared, restored = edit([
        command('mask.featherPoint.list'), frame, command('mask.featherPoint.remove', index=0),
        command('mask.featherPoint.list'), frame], revised)
    _require(added['index'] == 0 and listed['points'] == [dict(segment=0, t=.5, radius=24, tension=40)]
             and not cleared['points'], 'Local feather controls did not persist or clear')
    localized = _image(rendered).getchannel('A')
    delta = ImageChops.difference(expected, localized)
    _require(delta.getextrema()[1] > 8 and delta.getpixel((9, 9)) == 0
             and _image(restored).getchannel('A').tobytes() == expected.tobytes(),
             'Local feather revision or restoration did not match pixels')
    _, _, _, expanded, _, inverted, _, removed = edit([
        command('layer.mask.set', field='opacity', value=100),
        command('layer.mask.featherFalloff', mode='smooth'),
        command('layer.mask.shape', shape='ellipse', rect=[40, 28, 40, 36]), frame,
        command('layer.mask.invert', value=True), frame, command('mask.remove'), frame])
    states = [[_image(r).getpixel(point)[3] for point in [(9, 9), (60, 46), (110, 80)]]
              for r in (expanded, inverted, removed)]
    _require(states == [[255,255,0], [255,0,255], [255,0,0]], f'Wrong shape, inversion or deletion: {states}')
    return dict(status='passed', project=built['project'], revised=str(revised), movie=movie['path'],
                alpha=samples, frames=4, local_feather_change=delta.getextrema()[1], edit_alpha=states,
                interpolation=_interpolate(run, root))
