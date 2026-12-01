"""Make a FilmCraft subsequence and carry its intersecting native captions."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from caption_review import command
from filmcraft_backend import TICKS_PER_SEC


_TIMING = re.compile(r'(?m)^[0-9:.]+ --> [0-9:.]+(?P<settings>[^\n]*)$')
_TRACK_FIELDS = ('name', 'language', 'format', 'enabled', 'locked', 'syncLock')
_CUE_FIELDS = ('text', 'speaker', 'settings')


def _stamp(ticks):
    milliseconds = (ticks * 1000 + TICKS_PER_SEC // 2) // TICKS_PER_SEC
    minutes, msec = divmod(milliseconds, 60_000)
    hours, minute = divmod(minutes, 60)
    second, fraction = divmod(msec, 1000)
    return f'{hours:02}:{minute:02}:{second:02}.{fraction:03}'


def _trim_vtt(path, all_cues, retained):
    # Use FilmCraft's own VTT for cue IDs, speaker markup and STYLE/REGION/NOTE blocks.
    blocks = re.split(r'\n[ \t]*\n', path.read_text(encoding='utf-8-sig').rstrip('\n'))
    modified = []
    index = 0
    for block in blocks:
        first = block.split('\n', 1)[0]
        timing = None if first in ('STYLE', 'REGION', 'NOTE') or first.startswith('NOTE ') else _TIMING.search(block)
        if timing is None:
            modified.append(block)
            continue
        if index >= len(all_cues):
            raise ValueError('FilmCraft exported unexpected subtitle cues')
        cue = all_cues[index]
        index += 1
        if cue['id'] in retained:
            start, end = retained[cue['id']]
            replacement = f'{_stamp(start)} --> {_stamp(end)}{timing.group("settings")}'
            modified.append(block[:timing.start()] + replacement + block[timing.end():])
    if index != len(all_cues):
        raise ValueError('FilmCraft did not export every source subtitle cue')
    path.write_text('\n\n'.join(modified) + '\n\n', encoding='utf-8')


def make_subsequence(client, params):
    if (not isinstance(params, dict) or set(params) != {'name', 'start_frame', 'end_frame'}
            or not isinstance(params.get('name'), str) or not params['name'].strip()):
        raise ValueError('sequence.makeCaptionedSubsequence requires name, start_frame and exclusive end_frame')
    start, end = params['start_frame'], params['end_frame']
    source = client.call_tool('sequence_inspect')
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= source['durationFrames']:
        raise ValueError('The subsequence range must span existing frames in the active sequence')
    if any(mark is not None for mark in source.get('split', {}).values()):
        raise ValueError('Clear separate audio/video In/Out marks before making a captioned subsequence')
    rate = source['settings']['frame_rate']
    frame_ticks = TICKS_PER_SEC * rate['den']

    def ticks(frame):
        return (frame * frame_ticks + rate['num'] // 2) // rate['num']

    first, last = ticks(start), ticks(end)
    tracks = command(client, 'captions.list')['tracks']
    with TemporaryDirectory(prefix='openedit-fc-subsequence-') as temporary:
        pending = []
        for track in tracks:
            kept = {cue['id']: (max(cue['start'], first) - first, min(cue['end'], last) - first)
                    for cue in track['captions'] if cue['end'] > first and cue['start'] < last}
            if not kept:
                continue
            path = Path(temporary) / f'track-{track["id"]}.vtt'
            exported = command(client, 'captions.export', track=track['id'], format='vtt', path=str(path))
            if exported['warnings']:
                raise ValueError(f"FilmCraft could not export source subtitle track {track['id']} cleanly")
            _trim_vtt(path, track['captions'], kept)
            pending.append((track, kept, path))

        command(client, 'markers.clearInOut', target='program')
        command(client, 'markers.markIn', target='program', frame=start)
        command(client, 'markers.markOut', target='program', frame=end - 1)
        child = command(client, 'sequence.makeSubsequence', name=params['name'])
        command(client, 'markers.clearInOut', target='program')
        for field, mark in (('in', 'markers.markIn'), ('out', 'markers.markOut')):
            if source[field] is not None:
                command(client, mark, target='program', time=source[field])
        command(client, 'sequence.open', item=child['sequence'])
        sequence = client.call_tool('sequence_inspect')
        if sequence['id'] != child['sequence'] or sequence['settings']['frame_rate'] != rate:
            raise ValueError('FilmCraft did not open the derived sequence at the original frame rate')
        if command(client, 'captions.list')['tracks']:
            raise ValueError('FilmCraft already copied subtitle tracks into the new sequence')

        # FilmCraft inserts an imported track ahead of the existing tracks.
        imported_ids = []
        for track, kept, path in reversed(pending):
            imported = command(client, 'captions.import', path=str(path), name=track['name'], language=track['language'])
            track_id = imported['track']
            imported_ids.append(track_id)
            command(client, 'captions.setStyle', track=track_id, **track['style'])
            actual, = command(client, 'captions.list', track=track_id)['tracks']
            expected_cues = [[*kept[cue['id']], *(cue[key] for key in _CUE_FIELDS)]
                             for cue in track['captions'] if cue['id'] in kept]
            observed_cues = [[cue['start'], cue['end'], *(cue[key] for key in _CUE_FIELDS)]
                             for cue in actual['captions']]
            if observed_cues != expected_cues or actual['style'] != track['style']:
                raise ValueError(f"FilmCraft did not preserve subtitle timing, text or style on track {track['id']}")
            command(client, 'captions.setTrack', track=track_id, **{key: track[key] for key in _TRACK_FIELDS})
            verified, = command(client, 'captions.list', track=track_id)['tracks']
            if any(verified[key] != track[key] for key in _TRACK_FIELDS):
                raise ValueError(f"FilmCraft did not preserve subtitle track settings on track {track['id']}")
        if [track['id'] for track in command(client, 'captions.list')['tracks']] != imported_ids[::-1]:
            raise ValueError('FilmCraft did not preserve subtitle track order')
