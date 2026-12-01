"""Verify both directions of frame matching and saved poster frames through public MCP."""
from contextlib import contextmanager

from craft_session_cases import _center_rgb, _png, _text_json, headless_session
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _require
import runtime_core as core


def verify(call, root):
    root.mkdir()
    video = root / 'source.mp4'
    rate = 10
    frame_ticks = TICKS_PER_SEC // rate
    inputs = [arg for color in ('red', 'lime', 'blue') for arg in
              ('-f', 'lavfi', '-i', f'color={color}:s=320x180:r={rate}:d=1')]
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', *inputs, '-filter_complex',
              '[0:v][1:v][2:v]concat=n=3:v=1:a=0', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', video])

    @contextmanager
    def opened(project=None):
        with headless_session(call, 'filmcraft', project, data_dir=str(root / 'profile')) as native:
            def command(name, /, **params):
                return _text_json(native('command_run', id=name, params=params))

            yield native, command

    saved = root / 'poster-set.fcproj'
    cleared = root / 'poster-cleared.fcproj'
    with opened() as (native, command):
        command('file.newSequence', name='Frame matching', width=320, height=180, fps=rate)
        item, = _text_json(native('media_import', paths=[str(video)]))['items']
        clip, = command('timeline.place', item=item, track='V1', frame=10, duration={'frame': 20})['clips']
        command('playhead.set', frame=15)
        selected = command('timeline.selectClipAtPlayhead')
        red = _center_rgb(_png(native('render_frame', max_side=160), root / 'program-red.png'))
        found = command('sequence.matchFrame')
        source = command('source.inspect')
        _require(selected['selection'] == [clip] and found['item'] == source['item'] == item
                 and source['playhead'] == 5 * frame_ticks and red[0] > 200,
                 f'Program frame 15 did not match source frame 5: {source}, {red}')
        command('source.setPlayhead', frame=12)
        reverse = command('sequence.reverseMatchFrame')
        green = _center_rgb(_png(native('render_frame', max_side=160), root / 'program-green.png'))
        sequence = _text_json(native('sequence_inspect'))
        _require(reverse['clip'] == clip and reverse['time'] == sequence['playhead'] == 22 * frame_ticks
                 and green[1] > 200, f'Source frame 12 did not find green program frame 22: {reverse}, {green}')
        poster = command('clip.setPosterFrame', item=item, time=10 * frame_ticks)
        _require(poster['posterFrame'] == 10 * frame_ticks, 'FilmCraft selected the wrong poster frame')
        command('file.saveAs', path=str(saved))

    def metadata(command, name):
        copy = root / name
        command('file.saveCopy', path=str(copy))
        return core.read_json(copy)['project']['items'][str(item)].get('metadata', {})

    with opened(saved) as (native, command):
        reopened = _text_json(native('sequence_inspect'))
        _require(reopened['playhead'] == 22 * frame_ticks, 'The matched program playhead was lost on reopening')
        before = metadata(command, 'poster-set-copy.fcproj')
        _require(before.get('Poster Frame') == str(10 * frame_ticks), f'Poster frame did not survive reopening: {before}')
        removed = command('clip.clearPosterFrame', item=item)
        _require(removed['posterFrame'] is None, 'FilmCraft did not clear the poster frame')
        command('file.saveAs', path=str(cleared))
    with opened(cleared) as (_, command):
        after = metadata(command, 'poster-cleared-copy.fcproj')
        _require('Poster Frame' not in after, f'The cleared poster frame reappeared on reopening: {after}')

    return {'status': 'passed', 'clip': clip, 'item': item, 'matched_source_frame': 5,
            'matched_program_frame': 22, 'saved_poster': before, 'cleared_poster': after,
            'red_rgb': red, 'green_rgb': green}
