"""Edit mask geometry, track a known moving patch and measure the exported mask on every frame."""
import random
import subprocess
from pathlib import Path

from PIL import Image

from fc_color_cases import _preview
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _plate(path):
    patch = Image.frombytes('RGB', (32, 32), random.Random(4).randbytes(32 * 32 * 3))
    frames = []
    for i in range(16):
        image = Image.new('RGB', (160, 96), (210, 190, 170))
        image.paste(patch, (32 + 2 * i, 32))
        frames.append(image.tobytes())
    subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'rawvideo', '-s', '160x96',
                    '-pix_fmt', 'rgb24', '-r', '24', '-i', '-', '-c:v', 'libx264', '-crf', '10',
                    '-pix_fmt', 'yuv420p', str(path)], input=b''.join(frames), check=True)


def _bounds(image):
    return image.convert('L').point(lambda v: 255 if v > 50 else 0).getbbox()


def verify(job, run, root):
    root.mkdir()
    plate, base = root / 'motion.mp4', root / 'source.fcproj'
    _plate(plate)

    def fc(steps, project=None):
        return run('filmcraft', steps, project)

    def save(project):
        return _command('file.saveAs', path=str(project))

    _, _, placed, _ = fc([_command('file.newSequence', name='Mask motion', fps=24, width=160, height=96,
                                    video=1, audio=1), _call('media_import', paths=[str(plate)]),
        {**_command('timeline.place', track='V1', item=None, frame=4),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]}, save(base)])
    clip = placed['clips'][0]
    original = sha256(base)
    receipts = {}
    for direction, start, end, x in [('forward', 4, 12, 48), ('backward', 12, 4, 64)]:
        parent = root / (direction + '.fcproj')
        added, _ = fc([_command('masks.add', clip=clip, shape='rectangle', effect='opacity', center=[x, 48],
                                size=[32, 32]), save(parent)], base)
        target = {key: added[key] for key in ('clip', 'effect', 'mask')}

        def mask(name, /, **params):
            return _command('masks.' + name, **target, **params)

        staged = root / (direction + '-ready.fcproj')
        fc([mask('set', name='Tracked window', feather=0), _command('playhead.set', frame=9), save(staged)], parent)
        edit = {'id': 'masks.track', 'params': {**target, 'startFrame': start, 'endFrame': end}}
        before = sha256(staged)
        result = job('timeline', {'project': str(staged), 'revision': before, 'out': str(root / (direction + '-edit')),
                                  'edits': [edit]})
        tracked = Path(result['project'])
        seq, *states = fc([_call('sequence_inspect'), *[
            _command('masks.list', clip=clip, time=i * TICKS_PER_SEC // 24) for i in range(4, 13)]], tracked)
        _require(seq['playhead'] == 9 * TICKS_PER_SEC // 24 and result['native_commands'] == ['masks.track']
                 and sha256(staged) == before, 'Mask edit changed the source or did not restore the playhead')
        for i, state in enumerate(states):
            row, = state['masks']
            position = row['path']['vertices'][0]['p']
            _require(row['pathKeyframes'] == [j * TICKS_PER_SEC // 24 for j in range(9)]
                     and abs(position[0] - (32 + 2 * i)) < 1 and abs(position[1] - 32) < 1,
                     f'{direction}: wrong tracked mask or key times at sequence frame {4+i}: {position}')
        movie = root / (direction + '.mp4')
        fc([_command('file.exportMedia', path=str(movie), format='h264', audio=False, wait=True,
                     hardwareEncoding='off', bitrateMode='crf', crf=12)], tracked)
        data = subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
                               '-an', '-fps_mode', 'passthrough', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'],
                              capture_output=True, check=True).stdout
        stride = 160 * 96
        _require(len(data) == 20 * stride, 'Mask video length differs')
        bounds = [_bounds(Image.frombytes('L', (160, 96), data[i:i + stride])) for i in range(0, len(data), stride)]
        _require(bounds[:4] == [None] * 4, f'{direction}: pre-roll is not empty')
        for i, actual in enumerate(bounds[4:]):
            left = 32 + 2 * min(i, 8)
            expected = (left, 32, left + 32, 64)
            _require(actual and max(abs(a-b) for a,b in zip(actual, expected)) <= 2,
                     f'{direction}: frame {i+4} exported {actual}, expected {expected}')
        preview, = _preview(run, tracked, 12)
        preview.save(root / (direction + '.png'))
        _require(_bounds(preview) == bounds[12], 'Exported mask and preview bounds differ')
        receipts[direction] = {'project': str(tracked), 'movie': str(movie), 'bounds': bounds, 'strict_decode': 'passed'}

    geometry = root / 'geometry.fcproj'
    selected, state, _, clear, _, _, _, _, smooth, rounded, corners, _, _, _ = fc([
        mask('select'), _command('masks.list', clip=clip), _command('masks.select', none=True),
        _command('masks.list', clip=clip), mask('translate', delta=[8, 0]), mask('addVertex', after=0, at=[72, 26]),
        mask('moveVertex', vertex=1, to=[72, 20]), mask('toggleVertexSmooth', vertex=1),
        _command('masks.list', clip=clip), mask('roundCorners', radius=3, vertices=[3]),
        _command('masks.list', clip=clip), mask('removeVertex', vertex=1),
        mask('set', inverted=True, feather=0), save(geometry)], staged)
    vertices = smooth['masks'][0]['path']['vertices']
    _require(state['masks'][0]['selected'] and not clear['masks'][0]['selected'] and len(vertices) == 5
             and vertices[0]['p'] == [56, 32] and vertices[1]['p'] == [72, 20] and vertices[1]['in'][0] < 0
             and vertices[1]['out'][0] > 0 and rounded['corners'] == 1
             and len(corners['masks'][0]['path']['vertices']) == 6, 'Vertex or selection edit differs')
    saved, _, removed = fc([_command('masks.list', clip=clip), mask('remove'), _command('masks.list', clip=clip)], geometry)
    row, = saved['masks']
    view, = _preview(run, geometry, 12)
    _require(row['inverted'] and len(row['path']['vertices']) == 5 and not removed['masks']
             and max(view.getpixel((66, 46))) < 8 and min(view.getpixel((8, 8))) > 100 and sha256(base) == original,
             'Reopened inverted polygon does not cut out its interior, or removal failed')
    return {'status': 'passed', **receipts, 'geometry': str(geometry), 'native_commands': result['native_commands']}
