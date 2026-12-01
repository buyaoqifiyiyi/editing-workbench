"""Check Lottie interchange through native import, export and transparent preview."""
from io import BytesIO
import json

from PIL import Image

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


def _motion_sample():
    def static(value):
        return {'a': 0, 'k': value}

    start, end = [20, 32, 0], [76, 32, 0]
    position = {'a': 1, 'k': [
        {'t': 0, 's': start, 'e': end, 'i': {'x': 1, 'y': 1}, 'o': {'x': 0, 'y': 0}},
        {'t': 24, 's': end},
    ]}
    layer = dict(ind=1, ty=4, nm='Moving tile', sr=1, st=0, ip=0, op=36,
                 ks=dict(o=static(100), r=static(0), p=position, a=static([0, 0, 0]), s=static([100, 100, 100])),
                 shapes=[
                     dict(ty='rc', p=static([0, 0]), s=static([16, 16]), r=static(0), d=1),
                     dict(ty='fl', c=static([1, .25, 0, 1]), o=static(100), r=1),
                 ])
    return dict(v='5.7.4', fr=24, ip=0, op=36, w=96, h=64, nm='Motion test', ddd=0, assets=[], layers=[layer])


def verify(run, root):
    root.mkdir()
    source = root / 'motion.json'
    source.write_text(json.dumps(_motion_sample()), encoding='utf-8')
    revision = sha256(source)
    project = root / 'motion.ecproj'
    imported, inspected, _ = run('effectcraft', [
        _command('file.importLottie', path=str(source)), _tool('get_comp'), _tool('save_project', path=str(project)),
    ])
    _require(not imported['warnings'] and inspected['id'] == imported['comp'], 'Lottie import did not activate the composition')
    samples = (0, .5, 1)
    frames = [_tool('render_frame', time=time, transparent=True) for time in samples]

    def check_frames(comp, replies):
        layer, = comp['layers']
        _require((comp['width'], comp['height'], comp['frameRate'], comp['duration'], layer['type'], layer['name'])
                 == (96, 64, 24, 1.5, 'Shape', 'Moving tile'), 'Lottie composition or shape metadata changed')
        images = []
        for x, reply in zip((20, 48, 76), replies, strict=True):
            payload = extract_png_bytes(reply)
            with Image.open(BytesIO(payload)) as png:
                rgba = png.convert('RGBA')
            _require(rgba.size == (96, 64) and rgba.getbbox() == (x - 8, 24, x + 8, 40)
                     and rgba.getpixel((x, 32)) == (255, 64, 0, 255), 'Lottie tile pixels differ from the authored path')
            images.append(payload)
        return images

    reopened, *previews = run('effectcraft', [_tool('get_comp'), *frames], project)
    reference = check_frames(reopened, previews)
    for index, payload in enumerate(reference):
        (root / f'motion-{index}.png').write_bytes(payload)

    variants = {}
    for suffix in ('.json', '.lottie'):
        output = root / ('roundtrip' + suffix)
        exported, = run('effectcraft', [_command('file.exportLottie', comp=reopened['id'], path=str(output))], project)
        _require(not exported['warnings'] and output.stat().st_size == exported['bytes'],
                 f'Incomplete Lottie export: {exported}')
        if suffix == '.json':
            payload = json.loads(output.read_text(encoding='utf-8'))
            keys = payload['layers'][0]['ks']['p']['k']
            _require([(key['t'], key['s'][:2]) for key in keys] == [(0, [20, 32]), (24, [76, 32])],
                     'Exported Lottie position keys changed')
        again, comp, *previews = run('effectcraft', [
            _command('file.importLottie', path=str(output)), _tool('get_comp'), *frames,
        ])
        result = check_frames(comp, previews)
        _require(not again['warnings'] and all(_pixels(a) == _pixels(b) for a, b in zip(result, reference, strict=True)),
                 f'{suffix} changed rendered RGBA pixels')
        variants[suffix] = {'path': str(output), 'bytes': exported['bytes'], 'pixel_match': True}
    _require(sha256(source) == revision, 'Lottie roundtrip changed the source file')
    return {'status': 'passed', 'project': str(project), 'samples': list(samples), 'formats': variants}


def _pixels(payload):
    with Image.open(BytesIO(payload)) as png:
        return png.convert('RGBA').tobytes()
