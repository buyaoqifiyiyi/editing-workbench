"""Verify EC work-area preview and current-frame PNG exports through Craft MCP."""
from pathlib import Path

from PIL import Image

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool


def verify(run, root):
    root.mkdir()
    project = root / 'preview.ecproj'
    _, _, _, _, saved = run('effectcraft', [
        _command('comp.new', name='Preview', width=160, height=96, frameRate=24, duration=1),
        _command('layer.newShape', name='Badge', kind='rect', size=[24, 20], fill='#00ff00', position=[32, 48]),
        _tool('add_keyframe', layer='Badge', path='transform/position', interpolation='hold', keys=[
            {'time': 0, 'value': [32, 48]}, {'time': .5, 'value': [116, 48]}]),
        _command('comp.workArea', start=.25, end=.75), _tool('save_project', path=str(project)),
    ])
    _require(not saved['dirty'], 'Could not save preview composition')
    frame_paths = {name: root / (name + '.png') for name in ('early', 'late', 'scaled', 'opaque', 'explicit', 'native')}
    sequence_paths = [root / 'workarea-a.png', root / 'workarea-b.png']
    results = run('effectcraft', [
        _tool('get_state'), _command('time.set', time=.25),
        _command('render.saveCurrentPreview', path=str(sequence_paths[0])),
        _command('comp.saveFrameAs', path=str(frame_paths['early'])),
        _tool('render_frame', transparent=True),
        _command('time.set', time=.75),
        _command('render.saveCurrentPreview', path=str(sequence_paths[1])),
        _command('comp.saveFrameAs', path=str(frame_paths['late'])),
        _command('comp.saveFrameAs', path=str(frame_paths['scaled']), scale=.5),
        _command('comp.saveFrameAs', path=str(frame_paths['opaque']), transparent=False),
        _command('comp.saveFrameAs', path=str(frame_paths['explicit']), time=.25),
        _tool('render_frame', time=.75, transparent=True, inline=False, path=str(frame_paths['native'])),
    ], project)
    state, cti_a, work_a, early, inline, cti_b, work_b, late, scaled, opaque, explicit, native = results
    _require((cti_a['frame'], cti_b['frame']) == (6, 18), 'Unexpected CTI positions')
    _require(all(row['frames'] == 12 and (row['width'], row['height']) == (160, 96)
                 for row in (work_a, work_b)), 'Work-area preview is not a 12-frame PNG sequence')
    sequence = {}
    for prefix, row in (('workarea-a', work_a), ('workarea-b', work_b)):
        files = sorted(root.glob(prefix + '_*.png'))
        _require(len(files) == 12 and Path(row['path']).name == files[0].name and
                 [path.name for path in files] == [f'{prefix}_{frame:05d}.png' for frame in range(6, 18)],
                 f'{prefix}: unexpected output names: {files}')
        pixels = []
        for index in (0, 6):
            with Image.open(files[index]) as image:
                _require(image.mode == 'RGB' and image.size == (160, 96), 'Expected opaque RGB preview frames')
                pixels.append([image.getpixel(point) for point in ((0, 0), (32, 48), (116, 48))])
        _require(pixels == [[(0, 0, 0), (0, 255, 0), (0, 0, 0)],
                            [(0, 0, 0), (0, 0, 0), (0, 255, 0)]],
                 f'{prefix}: work-area frames differ: {pixels}')
        sequence[prefix] = {'frames': row['frames'], 'first_file': files[0].name, 'sample_pixels': pixels}
    for name, row, size, time in (('early', early, (160, 96), .25), ('late', late, (160, 96), .75),
                                  ('scaled', scaled, (80, 48), .75), ('opaque', opaque, (160, 96), .75),
                                  ('explicit', explicit, (160, 96), .25)):
        with Image.open(frame_paths[name]) as image:
            _require(image.format == 'PNG' and image.size == size and
                     (row['width'], row['height'], row['time']) == (*size, time), f'{name}: wrong PNG or time')
    def read(name):
        with Image.open(frame_paths[name]) as image:
            return image.convert('RGBA')
    a, b, half, bg, forced_time, native_frame = [read(name) for name in ('early', 'late', 'scaled', 'opaque', 'explicit', 'native')]
    _require(a.getpixel((0, 0))[3] == b.getpixel((0, 0))[3] == half.getpixel((0, 0))[3] == 0 and
             a.getpixel((32, 48)) == (0, 255, 0, 255) and a.getpixel((116, 48))[3] == 0 and
             b.getpixel((116, 48)) == (0, 255, 0, 255) and b.getpixel((32, 48))[3] == 0 and
             half.getpixel((58, 24)) == (0, 255, 0, 255) and bg.getpixel((0, 0))[3] == 255 and
             forced_time.tobytes() == a.tobytes() and _rgba(inline).tobytes() == a.tobytes() and
             native_frame.tobytes() == b.tobytes(), 'Current-frame pixels, transparency or time differ')
    return {'status': 'passed', 'version': state['app']['version'], 'work_area': [.25, .75],
            'preview_sequences': sequence, 'cti_frames': [6, 18],
            'current_frame_sizes': {'full': [160, 96], 'half': [80, 48]},
            'transparent_background_alpha': 0, 'opaque_background_alpha': 255,
            'inline_equals_current': True, 'native_file_equals_current': True,
            'explicit_time_overrides_cti': True}
