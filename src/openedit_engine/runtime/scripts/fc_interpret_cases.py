"""Verify FilmCraft source color and pixel-aspect overrides, reset, and export."""
from io import BytesIO

from PIL import Image

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(run, root):
    root.mkdir()
    media = root / 'aspect.mp4'
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
              'color=black:s=160x96:r=24:d=1,drawbox=x=60:y=28:w=40:h=40:color=#EE4020:t=fill',
              '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
              '-colorspace', 'bt709', '-color_trc', 'bt709', '-color_primaries', 'bt709', media])
    media_hash = sha256(media)
    source, wide, reset = (root / f'{name}.fcproj' for name in ('source', 'wide', 'reset'))

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(project):
        return _command('file.saveAs', path=str(project))

    _, imported, _, _ = fc([
        _command('file.newSequence', name='Interpret', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(media)]),
        {**_command('timeline.place', item=None, track='V1', frame=0, duration={'frame': 24}),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        save(source),
    ])
    item, = imported['items']
    source_hash = sha256(source)
    read = _command('media.colorInfo', item=item)
    render = _call('render_frame', seconds=.25, max_side=160)
    spaces, original, before, changed, _ = fc([
        _command('color.spaces'), read, render,
        _command('clip.interpretFootage', items=[item], colorSpace='rec2020', pixelAspect=[2, 1]),
        save(wide),
    ], source)
    _require({'rec709', 'rec2020'} <= {row['id'] for row in spaces['colorSpaces']}
             and original['effective'] == original['detected'] == 'rec709'
             and changed['items'] == [item] and changed['pixelAspect'] == [2, 1],
             'Color directory or override did not match the source')
    movie = root / 'wide.mp4'
    info, after, exported, reverted, _ = fc([
        read, render, _command('file.exportMedia', path=str(movie), format='h264', wait=True),
        _command('clip.interpretFootage', items=[item], colorSpace='auto', pixelAspect='file'), save(reset),
    ], wide)
    reset_info, last = fc([read, render], reset)
    _require(info['detected'] == 'rec709' and info['effective'] == info['override'] == 'rec2020'
             and info['metadata'] == original['metadata'] and reset_info == original
             and reverted['pixelAspect'] == [1, 1] and exported['result']['frames'] == 24,
             'Color and aspect override or reset changed source metadata or export length')

    def positions(image):
        return [image.getpixel(point) for point in ((50, 48), (80, 48), (4, 4))]

    frames = {}
    for key, response in (('before', before), ('interpreted', after), ('reset', last)):
        data = extract_png_bytes(response)
        _require(data is not None, 'FilmCraft preview did not return PNG data')
        (root / f'interpret-{key}.png').write_bytes(data)
        with Image.open(BytesIO(data)) as png:
            frames[key] = png.convert('RGB')
    _require(max(positions(frames['before'])[0]) < 20 and positions(frames['interpreted'])[0][0] > 210
             and positions(frames['before'])[1] != positions(frames['interpreted'])[1]
             and frames['before'].tobytes() == frames['reset'].tobytes(),
             'Aspect and color interpretation did not change or reset the composited pixels')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
    decoded = root / 'interpret-encoded.png'
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-ss', '0.25', '-i', movie,
              '-frames:v', '1', '-pix_fmt', 'rgb24', '-threads:v', '1', decoded])
    with Image.open(decoded) as png:
        edge, _, outside = positions(png)
        _require(edge[0] > 205 and max(outside) < 20, 'Encoded output did not retain the widened plate')
    _require(sha256(source) == source_hash and sha256(media) == media_hash, 'Interpretation modified its inputs')
    return {'status': 'passed', 'detected': original['detected'], 'override': info['effective'],
            'aspect': changed['pixelAspect'], 'pixels': {name: positions(img) for name, img in frames.items()},
            'encoded_edge_rgb': edge, 'frames': 24, 'source_sha256': media_hash,
            'movie_sha256': sha256(movie), 'strict_decode': 'passed'}
