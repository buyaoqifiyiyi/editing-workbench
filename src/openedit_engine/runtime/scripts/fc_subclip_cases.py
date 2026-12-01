"""Verify creation, restricted edits and delivery of FilmCraft subclips."""
from io import BytesIO
from pathlib import Path
import subprocess

from PIL import Image

from craft_rpc import extract_png_bytes
from ec_layer_timing_cases import make_color_steps
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(job, run, root):
    root.mkdir()
    tick = TICKS_PER_SEC // 24
    media = root / 'steps.mp4'
    base = root / 'base.fcproj'
    library = root / 'subclips.fcproj'
    make_color_steps(media)
    source_hash = sha256(media)

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(project):
        return _command('file.saveAs', path=str(project))

    _, imported, placed, _ = fc([
        _command('file.newSequence', name='Selects', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(media)]),
        {**_command('timeline.place', item=None, track='V1', frame=0, sourceIn={'frame': 3}, duration={'frame': 6}),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        save(base),
    ])
    source, = imported['items']
    clip, = placed['clips']
    base_hash = sha256(base)
    selected, from_timeline = fc([
        _command('clip.makeSubclip', item=source, name='Range select', startFrame=12, endFrame=24, restrictTrims=True),
        _command('clip.makeSubclip', clip=clip, name='From timeline'), save(library),
    ], base)[:2]
    restrict, timeline = selected['item'], from_timeline['item']
    prepared = root / 'prepared.fcproj'
    _, cut, _, _, ranged, _, converted, _, master, _ = fc([
        _command('source.open', item=timeline, focus=False), _command('source.inspect'),
        _command('clip.editSubclip', item=restrict, startFrame=12, endFrame=36),
        _command('source.open', item=restrict, focus=False), _command('source.inspect'),
        _command('timeline.place', item=restrict, track='V1', frame=12, duration={'frame': 12}),
        _command('clip.editSubclip', item=timeline, convertToMaster=True),
        _command('source.open', item=timeline, focus=False), _command('source.inspect'), save(prepared),
    ], library)
    _require(cut['media'] == source and cut['subclip'] == {'start': 3 * tick, 'end': 9 * tick, 'restrictTrims': True}
             and ranged['media'] == source and ranged['subclip'] == {'start': 12 * tick, 'end': 36 * tick, 'restrictTrims': True},
             'Subclip lost the intended root media or source range')
    _require(converted['converted'] and master['media'] == timeline and master['subclip'] is None
             and (master['markIn'], master['markOut'], master['end']) == (3 * tick, 8 * tick, 48 * tick),
             'Convert to Master did not retain source marks and expose the full media')

    inspected, = fc([_call('sequence_inspect')], prepared)
    old, segment = inspected['video'][0]['items']
    before = sha256(prepared)
    revised = job('timeline', {'project': str(prepared), 'revision': before, 'out': str(root / 'revised'),
                               'edits': [
                                   {'id': 'timeline.trim', 'params': {
                                       'clip': segment['clip'], 'edge': 'out', 'mode': 'regular', 'deltaFrames': 20}},
                                   {'id': 'clip.replaceFromBin', 'params': {
                                       'clips': [old['clip']], 'item': restrict, 'keepSourceIn': True}},
                               ]})
    output = Path(revised['project'])
    times = (3, 8, 17, 29)
    seq, *images = fc([_call('sequence_inspect'), *[
        _call('render_frame', seconds=f / 24, max_side=160) for f in times]], output)
    changes, = revised['replacements']
    items = seq['video'][0]['items']
    spans = [(item['item'], item['startFrame'], item['endFrame'], item['sourceIn'] // tick, item['sourceOut'] // tick)
             for item in items]
    _require(changes['sourceInClamped'] == [clip] and not changes['short']
             and spans == [(restrict, 0, 6, 12, 18), (restrict, 12, 36, 12, 36)],
             'Restricted trim or replacement did not preserve the correct source bounds')
    colors = []
    for frame, reply in zip(times, images, strict=True):
        payload = extract_png_bytes(reply)
        _require(payload is not None, 'Missing subclip preview')
        (root / f'frame-{frame}.png').write_bytes(payload)
        with Image.open(BytesIO(payload)) as png:
            colors.append(png.convert('RGB').getpixel((80, 48)))
    _require(colors[0][1] > 210 and max(colors[1]) < 15 and colors[2][1] > 210 and colors[3][2] > 210,
             f'Reopened subclip picked the wrong frames: {colors}')

    movie = root / 'subclips.mp4'
    rendered, = fc([_command('file.exportMedia', path=str(movie), format='h264', wait=True)], output)
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
    raw = subprocess.check_output([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
                                   '-vf', 'crop=2:2:80:48', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
    _require(rendered['result']['frames'] == 36 and len(raw) == 36 * 12
             and sha256(base) == base_hash and sha256(prepared) == before and sha256(media) == source_hash,
             'Subclip export changed duration or an input changed')
    return {'status': 'passed', 'project': str(output), 'spans': spans, 'preview_pixels': dict(zip(times, colors)),
            'source_in_clamped': changes['sourceInClamped'], 'rendered_frames': 36,
            'strict_decode': 'passed', 'movie_sha256': sha256(movie)}
