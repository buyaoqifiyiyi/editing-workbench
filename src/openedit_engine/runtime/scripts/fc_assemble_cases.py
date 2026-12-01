"""Verify ordered and marker-based assembly in FilmCraft through public MCP."""
from copy import deepcopy
from io import BytesIO

from PIL import Image

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(run, root, marker_template):
    root.mkdir()
    names = ('blue', 'red', 'green', 'bed')
    assets = [root / f'{name}.png' for name in names]
    for path, color in zip(assets, ('blue', 'red', 'lime', 'white'), strict=True):
        Image.new('RGB', (160, 96), color).save(path)
    originals = [sha256(path) for path in assets]
    base, sequential, by_markers = (root / f'{name}.fcproj' for name in ('base', 'inserted', 'by-markers'))
    tick = TICKS_PER_SEC // 24

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(project):
        return _command('file.saveAs', path=str(project))

    _, imported, bed, *_ = fc([
        _command('file.newSequence', name='Assembly', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(path) for path in assets]),
        {**_command('timeline.place', item=None, track='V1', frame=18, duration={'frame': 18}),
         'bindings': [{'from': [2, 'items', 3], 'to': ['params', 'item']}]},
        *[_command('markers.add', frame=frame, name=name) for frame, name in
          ((0, ''), (9, 'Review'), (12, ''), (24, ''))],
        save(base),
    ])
    before = sha256(base)
    selected = list(reversed(imported['items'][:3]))
    _, inserted, _ = fc([
        _command('playhead.set', frame=0),
        _command('clip.automateToSequence', items=selected, ordering='selection', placement='sequentially',
                 method='insert', stillFrames=8, overlapFrames=2, videoTransition=True, audioTransition=False),
        save(sequential),
    ], base)
    _require(inserted['placed'] == 3 and inserted['starts'] == [0, 6 * tick, 12 * tick]
             and inserted['transitions'] == 2, 'Sequential insertion did not include the requested overlaps')

    at_markers = deepcopy(marker_template)
    at_markers['arguments']['params'].update(items=selected, stillFrames=8)
    placed, _ = fc([at_markers, save(by_markers)], base)
    _require(placed['placed'] == 3 and placed['starts'] == [0, 12 * tick, 24 * tick]
             and placed['transitions'] == 0, 'Marker assembly used a named marker or added an unrequested transition')

    insert_state, = fc([_call('sequence_inspect')], sequential)
    track, = insert_state['video']
    _require([item['clip'] for item in track['items']] == [*inserted['clips'], *bed['clips']]
             and [(item['startFrame'], item['endFrame']) for item in track['items']]
             == [(0, 6), (6, 12), (12, 20), (38, 56)]
             and [(row['effect'], row['duration']) for row in track['transitions']]
             == [('cross_dissolve', 2 * tick)] * 2,
             'Reopened insert lost its clip order, delayed content or transitions')

    movie = root / 'by-markers.mp4'
    frames = (3, 10, 14, 22, 26, 34)
    marker_state, exported, *reviews = fc([
        _call('sequence_inspect'),
        _command('file.exportMedia', path=str(movie), format='h264', wait=True),
        *[_call('render_frame', seconds=frame / 24, max_side=160) for frame in frames],
    ], by_markers)
    spans = [(item['item'], item['startFrame'], item['endFrame']) for item in marker_state['video'][0]['items']]
    green, red, blue = selected
    bed_item = imported['items'][3]
    _require(spans == [(green, 0, 8), (red, 12, 20), (bed_item, 20, 24), (blue, 24, 32), (bed_item, 32, 36)]
             and [(marker['name'], marker['start'] // tick) for marker in marker_state['markers']]
             == [('', 0), ('Review', 9), ('', 12), ('', 24)],
             'Reopened marker overwrite changed the placement or the surrounding marked timeline')
    colors = []
    for frame, review in zip(frames, reviews, strict=True):
        payload = extract_png_bytes(review)
        _require(payload is not None, f'Frame {frame} did not return a PNG')
        (root / f'assembly-{frame}.png').write_bytes(payload)
        with Image.open(BytesIO(payload)) as image:
            colors.append(image.convert('RGB').getpixel((80, 48)))
    signature = [tuple(c > 180 for c in color) for color in colors]
    _require(signature == [(False, True, False), (False, False, False), (True, False, False),
                           (True, True, True), (False, False, True), (True, True, True)]
             and exported['result']['frames'] == 36, 'Assembled output rendered the wrong frames or duration')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
    _require(sha256(base) == before and [sha256(path) for path in assets] == originals,
             'Assembly modified the source project or media')
    return {'status': 'passed', 'insert_starts_frames': [time // tick for time in inserted['starts']],
            'marker_starts_frames': [time // tick for time in placed['starts']], 'transitions': inserted['transitions'],
            'sampled_colors': colors, 'movie_sha256': sha256(movie), 'strict_decode': 'passed'}
