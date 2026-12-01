"""Revise one title layer through timeline and compare its sibling and rendered text."""
from io import BytesIO
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageChops

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(job, run, root):
    root.mkdir()
    seed = root / 'titles.fcproj'
    _, title, _ = run('filmcraft', [
        _command('file.newSequence', name='Two titles', width=640, height=300, fps=24, video=1, audio=1),
        _command('graphics.newText', text='KEEP', position=[465, 50], size=34, newClip=True),
        _command('file.saveAs', path=str(seed))])
    clip = title['clip']
    base = root / 'base.fcproj'
    run('filmcraft', [_command('graphics.newText', clip=clip, text='First\nSecond', position=[25, 35],
                               box=[365, 210], size=42),
                      _command('graphics.selectLayer', clip=clip, layers=[0]),
                      _command('file.saveAs', path=str(base))], seed)
    source_hash = sha256(base)
    invoked = set()
    project = base

    def inspect():
        listing, frame = run('filmcraft', [_command('graphics.list', clip=clip),
                                           _call('render_frame', seconds=0, max_side=640)], project)
        with Image.open(BytesIO(extract_png_bytes(frame))) as png:
            return listing['layers'], png.convert('RGB')

    def edit(label, edits):
        nonlocal project
        reply = job('timeline', dict(project=str(project), revision=sha256(project), out=str(root / label),
                                     edits=[{'id': 'graphics.' + command, 'params': {'clip': clip, **params}}
                                            for command, params in edits]))
        invoked.update(reply['native_commands'])
        project = Path(reply['project'])

    original, before = inspect()
    _require([row['text'] for row in original] == ['KEEP', 'First\nSecond'], 'Incorrect title fixture')
    sibling_area = (458, 0, 640, 300)
    sibling = before.crop(sibling_area)
    _require(sibling.getbbox() is not None, 'Fixture does not show the sibling title')
    text = '进站通知\n第二行'
    edit('copy', [
        ('setText', dict(layer=1, text=text)),
        ('setCharStyle', dict(layer=1, start=0, end=2, style={'bold': True, 'color': '#ffcc00', 'size': 50})),
    ])
    layers, picture = inspect()
    style, = layers[1]['styles']
    _require(layers[1]['text'] == text and (style['start'], style['end'], style['size']) == (0, 2, 50)
             and style['fauxBold'] and np.allclose(style['fill'], [1, .8, 0, 1]),
             'Reopened title did not retain the text and character style')
    diffs = {}
    for command in ('fontSizeUp', 'fontSizeDown', 'fontSizeUp5', 'fontSizeDown5', 'leadingUp', 'leadingDown',
                    'leadingUp5', 'leadingDown5', 'alignTextCenter', 'alignTextRight', 'alignTextLeft'):
        previous = picture
        edit(command, [(command, {'layer': 1})])
        layers, picture = inspect()
        difference = ImageChops.difference(picture, previous).getbbox()
        _require(difference and layers[0]['text'] == 'KEEP' and picture.crop(sibling_area).tobytes() == sibling.tobytes(),
                 f'{command} did not change the title alone: {difference}')
        diffs[command] = difference
    edit('point', [('setTextType', dict(layer=1, type='point'))])
    layers, preview = inspect()
    _require(layers[1]['textType'] == 'point' and layers[1]['styles'] == [style], 'Text type conversion lost styles')
    preview.save(root / 'revised.png')
    revised = project
    movie = root / 'titles.mp4'
    shortened, exported = run('filmcraft', [
        _command('graphics.resetDuration', clip=clip, seconds=.5),
        _command('file.exportMedia', path=str(movie), format='h264', wait=True)], project)
    _require(shortened['clip'] == clip and exported['result']['frames'] == 12, 'Incorrect graphic duration')
    raw = subprocess.check_output([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
                                   '-map', '0:v:0', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
    frames = np.frombuffer(raw, dtype=np.uint8).reshape((-1, 300, 640, 3))
    _require(len(frames) == 12 and core.probe(movie)['video_codec'] == 'h264', 'Incorrect decoded title delivery')
    reference = np.asarray(preview, dtype=np.int16)
    def yellow_ink(rgb):
        return (rgb[:, :, 0] > 180) & (rgb[:, :, 1] > 140) & (rgb[:, :, 2] < 70)

    yellow = yellow_ink(reference)
    _require(yellow.sum() > 100, 'Missing highlighted characters in the preview')
    for frame in frames:
        mask = yellow_ink(frame)
        _require((yellow & mask).sum() / (yellow | mask).sum() > .88
                 and np.abs(reference - frame).mean() < 3, 'Encoded graphic differs from the project preview')
    edit('remove', [('deleteLayer', {'layer': 1})])
    remaining, canvas = inspect()
    _require(len(remaining) == 1 and remaining[0]['text'] == 'KEEP' and canvas.crop(sibling_area).tobytes() == sibling.tobytes()
             and not canvas.crop((0, 0, 430, 300)).getbbox() and sha256(base) == source_hash,
             'Removing the revised title changed the source or its sibling')
    return {'status': 'passed', 'native_commands': sorted(invoked), 'project': str(revised), 'movie': str(movie),
            'decoded_frames': len(frames), 'preview': str(root / 'revised.png'),
            'changed_bounds': diffs, 'source_sha256': source_hash}
