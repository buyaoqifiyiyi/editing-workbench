"""Check EffectCraft's native mask tracking on a known translated plate."""
from io import BytesIO
import math
from pathlib import Path
import random
import tempfile

from PIL import Image

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256
import runtime_core as core


def verify(run, root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='ec-mask-track-', dir=root))
    rng = random.Random(63)
    tile = Image.frombytes('L', (36, 36), bytes(rng.randrange(30, 256) for _ in range(36 * 36)))
    for i in range(8):
        image = Image.new('RGB', (128, 96), (16, 16, 16))
        image.paste(tile, (24 + i * 3, 25 + i * 2))
        image.save(work / f'plate{i:03}.png')
    clip = work / 'motion.mp4'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-framerate', '8', '-i', str(work / 'plate%03d.png'),
              '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(clip)])
    start, end = 2, 6
    vertices = [[24, 25], [60, 25], [60, 61], [24, 61]]
    initial = [[x + 3 * start, y + 2 * start] for x, y in vertices]
    base = work / 'base.ecproj'
    _, comp, mask, decoy, _ = run('effectcraft', [
        _command('file.import', paths=[str(clip)], newComp=True), _tool('get_comp'),
        _command('mask.new', closed=True, vertices=initial),
        _command('mask.new', closed=True, vertices=[[46, 45], [50, 45], [50, 49], [46, 49]]),
        _tool('save_project', path=str(base))])
    layer = comp['layers'][0]['id']
    original = sha256(base)
    reports = {}
    for mode in ('position', 'positionScaleRotation'):
        tracked = work / f'{mode}.ecproj'
        method, result, live, _ = run('effectcraft', [
            _command('track.maskMethod', method=mode),
            _command('track.mask', layer=layer, mask=mask['mask'], method=mode, direction='forward',
                     start=start / 8, end=end / 8, wait=True),
            _tool('get_property', layer=layer, path='masks/mask/path'), _tool('save_project', path=str(tracked))], base)
        reopened, decoy_path, preview = run('effectcraft', [
            _tool('get_property', layer=layer, path='masks/mask/path'),
            _tool('get_property', layer=layer, path='masks/#2/path'),
            _tool('render_frame', time=end / 8, transparent=True)], tracked)
        _require(decoy['mask'] != mask['mask'] and not decoy_path['animated'] and not decoy_path['keys']
                 and decoy_path['value']['v']['vertices'] == [[46, 45], [50, 45], [50, 49], [46, 49]],
                 'Tracking changed the other mask')
        keys = reopened['keys']
        _require(method == mode and result['method'] == mode and result['mask'] == mask['mask']
                 and result['faceModel'] is None and not result['running']
                 and result['start'] == start / 8 and result['end'] == end / 8
                 and result['frames'] == end - start, 'Native tracking did not finish the requested interval')
        _require(keys == live['keys'] and [k['compTime'] for k in keys] == [i / 8 for i in range(start, end + 1)],
                 'Saved mask keys differ or fall outside the requested interval')
        errors = []
        for frame, key in zip(range(start, end + 1), keys):
            path = key['value']['v']
            _require(path['closed'] and len(path['vertices']) == len(vertices), 'Mask path changed topology')
            errors.extend(math.dist(actual, (x + 3 * frame, y + 2 * frame))
                          for actual, (x, y) in zip(path['vertices'], vertices))
        error = max(errors)
        _require(error < 1, f'Mask tracking deviated by {error:.3f} pixels')
        payload = extract_png_bytes(preview)
        _require(payload is not None, 'No rendered mask preview')
        preview_path = work / f'{mode}.png'
        preview_path.write_bytes(payload)
        with Image.open(BytesIO(payload)) as image:
            alpha = image.convert('RGBA').getchannel('A')
            box = alpha.point(lambda value: 255 if value >= 128 else 0).getbbox()
        expected = (24 + 3 * end, 25 + 2 * end, 60 + 3 * end, 61 + 2 * end)
        _require(box is not None and all(abs(a - b) <= 1 for a, b in zip(box, expected)),
                 f'Rendered mask bounds differ: {box}, expected {expected}')
        reports[mode] = dict(status='passed', project=str(tracked), preview=str(preview_path), method=method,
                    interval=[start / 8, end / 8], keyframes=len(keys), max_vertex_error_px=error,
                    alpha_bounds=box, face_model=result['faceModel'])
    _require(sha256(base) == original, 'Native mask tracking changed the source project')
    return {'status': 'passed', 'modes': reports, 'source_sha256': original,
            'rotation_scale': _geometry(run, work)}

def _geometry(run, work):
    from PIL import ImageFilter
    rng = random.Random(201)
    width, height = 160, 128
    plate = Image.frombytes('L', (width, height), bytes(rng.randrange(256) for _ in range(width * height))).filter(ImageFilter.GaussianBlur(.6))
    cx, cy = 80, 64
    vertices = [[50, 40], [110, 40], [110, 88], [50, 88]]
    def point(x, y, i):
        angle = math.radians(2 * i)
        scale = 1 + .02 * i
        c, s = math.cos(angle) * scale, math.sin(angle) * scale
        return [cx + i * 2 + c * (x - cx) - s * (y - cy), cy + i + s * (x - cx) + c * (y - cy)]
    for i in range(6):
        angle = math.radians(2 * i)
        scale = 1 + .02 * i
        c, s = math.cos(angle) / scale, math.sin(angle) / scale
        tx, ty = cx + i * 2, cy + i
        inverse = (c, s, cx - c * tx - s * ty, -s, c, cy + s * tx - c * ty)
        plate.transform((width, height), Image.Transform.AFFINE, inverse, resample=Image.Resampling.BICUBIC).convert('RGB').save(work / f'geometry{i:03}.png')
    clip = work / 'geometry.mp4'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-framerate', '8', '-i', str(work / 'geometry%03d.png'),
              '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(clip)])
    base = work / 'geometry-base.ecproj'
    _, comp, mask, decoy_layer, _, _ = run('effectcraft', [_command('file.import', paths=[str(clip)], newComp=True), _tool('get_comp'),
          _command('mask.new', closed=True, vertices=vertices),
          _command('layer.newSolid', name='Other layer'),
          _command('mask.new', closed=True, vertices=[[20, 20], [30, 20], [30, 30], [20, 30]]),
          _tool('save_project', path=str(base))])
    layer = comp['layers'][0]['id']
    tracked = work / 'geometry-tracked.ecproj'
    result, _ = run('effectcraft', [_command('track.mask', layer=layer, mask=mask['mask'],
          method='positionScaleRotation', start=0, end=5/8, direction='forward', wait=True),
          _tool('save_project', path=str(tracked))], base)
    prop, other = run('effectcraft', [
        _tool('get_property', layer=layer, path='masks/mask/path'),
        _tool('get_property', layer=decoy_layer['layer'], path='masks/mask/path')], tracked)
    _require(not other['animated'] and not other['keys']
             and other['value']['v']['vertices'] == [[20, 20], [30, 20], [30, 30], [20, 30]],
             'Tracking changed the other layer')
    errors = [math.dist(actual, point(x,y,i)) for i, key in enumerate(prop['keys'])
              for actual, (x,y) in zip(key['value']['v']['vertices'], vertices)]
    times = [key['compTime'] for key in prop['keys']]
    _require(result['method'] == 'positionScaleRotation' and result['mask'] == mask['mask']
             and result['faceModel'] is None and not result['running'] and result['frames'] == 5
             and result['start'] == 0 and result['end'] == 5 / 8
             and times == [i / 8 for i in range(6)], 'Geometry tracking did not complete the requested range')
    _require(all(key['value']['v']['closed'] and len(key['value']['v']['vertices']) == 4 for key in prop['keys']),
             'Geometry tracking changed mask topology')
    error = max(errors)
    _require(error < 1, f'Rotated and scaled mask deviated by {error:.3f} pixels')
    return dict(status='passed', project=str(tracked), keyframes=len(times), max_vertex_error_px=error,
                final_rotation_degrees=10, final_scale=1.1)


