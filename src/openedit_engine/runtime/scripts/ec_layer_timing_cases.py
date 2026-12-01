"""Verify frame nudges, sequencing, source slips and remapping on real EffectCraft timelines."""
from io import BytesIO

from PIL import Image

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
import runtime_core as core


def _render(frame):
    return _tool('render_frame', time=frame / 24, transparent=True)


def _pixel(reply, xy=(80, 48)):
    with Image.open(BytesIO(extract_png_bytes(reply))) as png:
        return png.convert('RGBA').getpixel(xy)


def make_color_steps(media):
    """Write 12 frames each of red, green, blue and yellow at 24 fps."""
    cmd = [core.tool('ffmpeg'), '-nostdin', '-v', 'error']
    for color in ('red', 'lime', 'blue', 'yellow'):
        cmd += ['-f', 'lavfi', '-i', f'color={color}:s=160x96:r=24:d=0.5']
    core.run(cmd + ['-filter_complex', '[0:v][1:v][2:v][3:v]concat=n=4:v=1:a=0', '-c:v', 'libx264',
                    '-pix_fmt', 'yuv420p', str(media)])


def verify(run_native, root):
    root.mkdir()
    media, cut = root / 'steps.mp4', root / 'trimmed.ecproj'
    make_color_steps(media)
    def run(steps, project=cut):
        return run_native('effectcraft', steps, project)

    _, comp, _, _ = run([_command('file.import', paths=[str(media)], newComp=True), _tool('get_comp'),
                          _command('layer.timing', **{'in': .25, 'out': 1.75}),
                          _tool('save_project', path=str(cut))], None)
    layer = comp['layers'][0]['id']
    references = run([_render(t) for t in (6, 15, 27, 39)])
    colors = {name: _pixel(reply) for name, reply in zip('RGBY', references)}
    _require(len(set(colors.values())) == 4 and all(pixel[3] == 255 for pixel in colors.values()),
             'Imported source lost its distinct color steps')
    colors['-'] = (0, 0, 0, 0)
    tested = {}
    for name, params, frames, expected in [
            ('slip', {'frames': 6}, [6, 15, 27, 36], 'RRGB'),
            ('slipForward', {}, [12, 24, 36], 'RGB'), ('slipBack', {}, [11, 23, 35], 'GBY'),
            ('enableTimeRemap', {'value': True}, [6, 15, 27, 39, 42], 'RGBY-'),
            ('freezeFrame', {}, [6, 15, 27, 39, 42], 'GGGG-'),
            ('timeReverse', {}, [6, 15, 27, 36], 'YBGR'),
            ('freezeOnLastFrame', {}, [6, 15, 27, 36, 45], 'RGBBB')]:
        project = root / (name + '.ecproj')
        setup = [_command('time.set', time=.625)]
        if name == 'freezeOnLastFrame':
            setup.append(_command('layer.timing', layers=[layer], out=1.25))
        _, saved = run([*setup, _command('layer.' + name, layers=[layer], **params),
                        _tool('save_project', path=str(project))])[-2:]
        state, *replies = run([_tool('get_comp'), *[_render(t) for t in frames]], project)
        values = [_pixel(r) for r in replies]
        _require(not saved['dirty'] and values == [colors[k] for k in expected],
                 f'{name} selected unexpected source frames at {frames}: {values}')
        row, = state['layers']
        tested[name] = {'frames': frames, 'colors': expected, 'in': row['in'], 'out': row['out'],
                        'project': str(project)}

    positions = {}
    for name, params, start, end, stretch in [
            ('moveInToStart', {}, 0, 12, 100), ('moveOutToEnd', {}, 36, 48, 100),
            ('moveEarlier', {}, 11, 23, 100), ('moveLater', {}, 13, 25, 100),
            ('moveEarlier10', {}, 2, 14, 100), ('moveLater10', {}, 22, 34, 100),
            ('timeStretch', {'percent': 200, 'hold': 'in'}, 12, 36, 200),
            ('stretchInToTime', {}, 18, 24, 50), ('stretchOutToTime', {}, 12, 18, 50)]:
        _, _, _, state = run([_command('layer.timing', layers=[layer], **{'start': .5, 'in': .5, 'out': 1}),
                               _command('time.set', time=.75), _command('layer.' + name, layers=[layer], **params),
                               _tool('get_comp')])
        row, = state['layers']
        _require((round(row['in'] * 24), round(row['out'] * 24), row['stretch']) == (start, end, stretch),
                 f'{name}: wrong layer range or source rate')
        positions[name] = [start, end, stretch]
    return {'status': 'passed', 'source': str(media), 'sample_colors': colors, 'source_timing': tested,
            'placement_frames': positions}
