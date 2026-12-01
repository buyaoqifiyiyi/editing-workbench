"""Extract a selected source subtitle stream into editable FilmCraft captions."""
from fractions import Fraction
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from caption_review import command
from captions import parse_srt
from filmcraft_backend import TICKS_PER_SEC
import runtime_core as core


def _source_media(client, sequence, clip):
    # sequence_inspect omits frame holds and source footage frame-rate overrides.
    with TemporaryDirectory(prefix='openedit-fc-source-captions-') as tmp:
        snapshot = Path(tmp) / 'source.fcproj'
        command(client, 'file.saveCopy', path=str(snapshot))
        items = core.read_json(snapshot)['project']['items']
    raw = items[str(sequence['id'])]['kind']['Sequence']
    placement = next(c for group in ('video_tracks', 'audio_tracks') for track in raw[group]
                     for c in track['items'] if c['id'] == clip['clip'])
    effect = next((e for e in clip['effects'] if e['effect'] == 'time_remap' and e['enabled']), {})
    speed = effect.get('params', {}).get('speed', {})
    if speed and (speed['keyframes'] or speed['value'] != 'Float(100.0)'):
        raise ValueError('Embedded subtitle restoration requires a clip with constant playback')
    item = clip['item']
    visited = set()
    kind = items[str(item)]['kind']
    while 'Subclip' in kind:
        if item in visited:
            raise ValueError('The source subclip ancestry is invalid')
        visited.add(item)
        item = kind['Subclip']['parent']
        kind = items[str(item)]['kind']
    asset = kind.get('Media', {})
    if 'File' not in asset.get('media', {}):
        raise ValueError('Choose a clip or subclip from a media file')
    if asset.get('interpret', {}).get('frame_rate') is not None:
        raise ValueError('Embedded subtitle restoration requires the original source frame rate')
    sources = command(client, 'media.status', item=item)
    if len(sources) != 1 or sources[0]['status'] != 'online':
        raise ValueError('The selected clip has no online original media file')
    return Path(sources[0]['path']).resolve(strict=True), placement.get('frame_hold')


def _extract(source, index):
    fields = ('stream=index,codec_type,codec_name,start_time:stream_tags=language,title:'
              'stream_disposition=attached_pic:format=start_time')
    metadata = json.loads(core.run([core.tool('ffprobe'), '-v', 'error', '-show_entries', fields,
                                    '-of', 'json', source]).stdout)
    streams = metadata['streams']
    subtitles = [row for row in streams if row['codec_type'] == 'subtitle']
    if index is None and len(subtitles) > 1:
        raise ValueError(f"Choose a subtitle stream index from {[row['index'] for row in subtitles]}")
    selected = next((row for row in subtitles if index is None or row['index'] == index), None)
    if selected is None:
        raise ValueError('The source has no matching embedded subtitle stream')
    picture = next((row for row in streams if row['codec_type'] == 'video'
                    and not row.get('disposition', {}).get('attached_pic')), None)
    primary = picture or next((row for row in streams if row['codec_type'] == 'audio'), {})
    zero = next((Fraction(value) for value in (primary.get('start_time'), metadata['format'].get('start_time'))
                 if value not in (None, 'N/A')), Fraction(0))
    try:
        encoded = core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-copyts', '-i', source,
                            '-map', f"0:{selected['index']}", '-c:s', 'srt', '-f', 'srt', '-']).stdout
    except ValueError as exc:
        raise ValueError(f"Cannot decode subtitle stream {selected['index']} ({selected['codec_name']}) as text: {exc}") from exc
    return selected, zero, parse_srt(encoded, allow_styling=True)


def _project_cues(cues, origin, clip, rate, hold=None):
    frame_ticks = Fraction(TICKS_PER_SEC * rate['den'], rate['num'])
    speed = Fraction(str(clip['speed']))
    first, last = clip['sourceIn'], clip['sourceOut']

    def frame_at(offset):
        return min(clip['endFrame'], int((clip['start'] + offset / speed) / frame_ticks + Fraction(1, 2)))

    projected = []
    for cue in cues:
        start = (Fraction(str(cue['start'])) - origin) * TICKS_PER_SEC
        end = (Fraction(str(cue['end'])) - origin) * TICKS_PER_SEC
        if hold is not None:
            if start <= hold < end:
                projected.append((clip['startFrame'], clip['endFrame'], cue['text']))
            continue
        start, end = max(first, start), min(last, end)
        if start >= end:
            continue
        a, b = (last - end, last - start) if clip['reverse'] else (start - first, end - first)
        start_frame, end_frame = frame_at(a), frame_at(b)
        if start_frame < end_frame:
            projected.append((start_frame, end_frame, cue['text']))
    projected.sort()
    if not projected:
        raise ValueError('No embedded subtitle cue covers a frame of the selected clip')
    if any(left[1] > right[0] for left, right in zip(projected, projected[1:])):
        raise ValueError('Overlapping embedded subtitle cues cannot share one FilmCraft caption track')
    return [(round(a * frame_ticks), round(b * frame_ticks), text) for a, b, text in projected]


def restore(client, params):
    if not isinstance(params, dict) or set(params) - {'clip', 'stream', 'name'}:
        raise ValueError('captions.restoreEmbedded requires clip, with optional stream and name')
    clip_id, stream, name = params.get('clip'), params.get('stream'), params.get('name')
    if (type(clip_id) is not int or clip_id <= 0 or ('stream' in params and (type(stream) is not int or stream < 0))
            or ('name' in params and (not isinstance(name, str) or not name.strip()))):
        raise ValueError('Choose a clip ID, optional nonnegative subtitle stream index and optional new track name')
    sequence = client.call_tool('sequence_inspect')
    clip = next((c for group in ('video', 'audio') for t in sequence[group] for c in t['items']
                 if c['clip'] == clip_id), None)
    if clip is None:
        raise ValueError('Choose a clip in the active sequence')
    media, hold = _source_media(client, sequence, clip)
    selected, origin, cues = _extract(media, stream)
    mapped = _project_cues(cues, origin, clip, sequence['settings']['frame_rate'], hold)
    tags = selected.get('tags', {})
    language = tags.get('language') or 'und'
    track = command(client, 'captions.newTrack', name=name or tags.get('title') or 'Embedded subtitles',
                    format='Subtitle', language=language)['track']
    for start, end, text in mapped:
        command(client, 'captions.add', track=track, text=text, time=start,
                durationSeconds=(end - start) / TICKS_PER_SEC)
    verified = next(row for row in command(client, 'captions.list')['tracks'] if row['id'] == track)
    if [(row['start'], row['end'], row['text']) for row in verified['captions']] != mapped:
        raise ValueError('FilmCraft did not preserve the restored caption text or frame ranges')
    return {'clip': clip_id, 'track': track, 'stream': selected['index'], 'codec': selected['codec_name'],
            'language': language, 'cues': len(mapped)}
