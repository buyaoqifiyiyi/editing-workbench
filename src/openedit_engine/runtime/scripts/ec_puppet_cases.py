"""Round-trip puppet pins, recorded motion and the alpha of the rendered animation."""
from PIL import Image, ImageDraw

from ec_render_queue_cases import _streams
from effectcraft_native_cases import _command, _require, _tool
import runtime_core as core


def _pins(info):
    mesh, = info['meshes']
    return {round(pin['rest'][0]): pin for pin in mesh['pins']}


def _height(alpha, x):
    strip = alpha.crop((x - 10, 0, x + 10, alpha.height))
    weights = [sum(strip.crop((0, y, strip.width, y + 1)).getdata()) for y in range(strip.height)]
    _require(sum(weights) > 0, f'Puppet disappeared at x={x}')
    return sum(y * w for y, w in enumerate(weights)) / sum(weights)


def verify(run, root):
    root.mkdir()
    source = root / 'figure.png'
    image = Image.new('RGBA', (200, 160))
    draw = ImageDraw.Draw(image)
    draw.rectangle((30, 70, 169, 89), fill='#e67e22')
    draw.rectangle((30, 50, 49, 109), fill='#27ae60')
    image.save(source)
    project = root / 'puppet.ecproj'
    save = _tool('save_project', path=str(project))
    layer = source.name

    def cmd(action, **params):
        return _command('puppet.' + action, layer=layer, **params)

    kinds = {40: 'position', 100: 'position', 160: 'position', 130: 'advanced',
             70: 'bend', 90: 'starch', 110: 'overlap'}
    _, comp, empty, *created = run('effectcraft', [
        _command('file.import', paths=[str(source)], newComp=True), _tool('get_comp'), cmd('info'),
        *[cmd('addPin', position=[x, 80], kind=kind) for x, kind in kinds.items()], cmd('info'), save])
    info = created[-2]
    pins = _pins(info)
    _require(empty['meshes'] == [] and {x: p['kind'] for x, p in pins.items()} == kinds, 'Wrong pin kinds')
    tip, mid, adv, bend, starch, overlap = [pins[x]['pin'] for x in (160, 100, 130, 70, 90, 110)]

    def prop(index, field):
        return _tool('get_property', layer=layer, path=f'effects/#1/mesh/deform/pin#{index}/{field}', time=.5)

    _, _, _, _, _, mesh, *settings = run('effectcraft', [
        cmd('movePin', pin=tip, position=[160, 30], time=.5),
        cmd('setPin', pin=adv, rotation=25, scale=110, time=.5),
        cmd('setPin', pin=starch, amount=60, extent=20), cmd('setPin', pin=overlap, inFront=75),
        cmd('mesh', density=80, expansion=3), cmd('info'),
        prop(4, 'rotation'), prop(4, 'scale'), prop(6, 'amount'), prop(6, 'extent'), prop(7, 'in_front'), save], project)
    _require([p['value'] for p in settings[:-1]] == [25, 110, 60, 20, 75], 'Wrong pin property values')
    _require(mesh['meshes'][0]['triangles'] != info['meshes'][0]['triangles'], 'Mesh density did not change')
    _, _, selected, _, remaining, _, _, options, _ = run('effectcraft', [
        cmd('selectPins', pins=[bend]), cmd('removePin'), cmd('info'),
        cmd('removePin', pins=[starch, overlap]), cmd('info'),
        cmd('follow', leader=tip, pins=[mid], delay=.1, amount=100),
        cmd('recordPin', pin=adv, samples=[[0, 130, 80], [.2, 130, 60]], start=.6),
        _command('puppet.recordOptions', speed=50, smoothing=40, useDraftDeformation=False), save], project)
    _require(set(_pins(selected)) == set(kinds) - {70} and set(_pins(remaining)) == {40, 100, 130, 160},
             'Selection or batch removal changed the wrong pins')
    _require((options['speed'], options['smoothing'], options['useDraftDeformation']) == (50, 40, False),
             'Recording options differ')
    movie = root / 'puppet.mov'
    fps = comp['frameRate']
    peak_frame = round(.5 * fps)
    preview = root / 'peak.png'
    first, follow, peak, recorded, rotation, _, queued, _ = run('effectcraft', [
        *[cmd('info', time=t) for t in (0, .3, .5, .7)], prop(4, 'rotation'),
        _tool('render_frame', time=peak_frame / fps, transparent=True, inline=False, path=str(preview)),
        _command('renderQueue.add', comp=comp['id'], format='prores', output=str(movie), timeSpan='custom',
                 start=0, end=.8, proresProfile='4444', audio='off', channels='rgba'),
        _command('renderQueue.render', wait=True)], project)
    _require(_pins(first)[160]['position'] == [160, 80] and _pins(peak)[160]['position'] == [160, 30]
             and abs(_pins(follow)[100]['position'][1] - 60) < 1
             and _pins(recorded)[130]['position'] == [130, 70] and rotation['value'] == 25,
             'Reopened project lost pin motion, follow timing or rotation')
    stream, = _streams(movie)
    raw = root / 'alpha.gray'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-vf', 'alphaextract',
              '-pix_fmt', 'gray', '-f', 'rawvideo', raw])
    data = raw.read_bytes()
    stride = image.width * image.height
    frame_count = int(stream['nb_read_frames'])
    _require(stream['codec_name'] == 'prores' and stream['pix_fmt'] == 'yuva444p12le'
             and len(data) == stride * frame_count and frame_count == queued['frames'], 'Wrong RGBA movie')
    frames = [Image.frombytes('L', image.size, data[i:i + stride]) for i in range(0, len(data), stride)]
    travel = [_height(alpha, 160) for alpha in frames]
    anchor = [_height(alpha, 40) for alpha in frames]
    with Image.open(preview) as still:
        reference = still.getchannel('A')
    _require(all(abs(_height(reference, x) - _height(frames[peak_frame], x)) < 1 for x in (40, 160)),
             'Movie deformation differs from the reopened composition preview')
    _require(abs(travel[0] - 80) < 3 and travel[0] - travel[peak_frame] > 35
             and max(anchor) - min(anchor) < (travel[0] - travel[peak_frame]) / 3
             and all(a.getpixel((0, 0)) < 5 for a in frames),
             f'Encoded puppet trajectory or alpha differs: tip={travel}, base={anchor}')
    return {'status': 'passed', 'project': str(project), 'movie': str(movie), 'frames': frame_count,
            'tip_y': travel, 'anchor_y': anchor, 'strict_decode': 'passed'}
