"""Read the active timeline or apply an ordered, version-checked batch to a new project."""
import argparse
import json
from pathlib import Path
import sys

import craft_rpc
from caption_review import caption_index
import file_hash
import filmcraft_backend as film
import runtime_core as core


def summary(client):
    seq = client.call_tool('sequence_inspect')
    tracks = []
    for kind in ('video', 'audio'):
        for track in seq[kind]:
            clips = [dict(id=c['clip'], item=c['item'], name=c['name'], start_frame=c['startFrame'],
                          end_frame=c['endFrame'], gain_db=c.get('gainDb'), link=c.get('link'),
                          speed_percent=c['speed'] * 100 if c.get('speed') is not None else None,
                          reverse=c.get('reverse'), maintain_pitch=c.get('maintainPitch'),
                          source_in_ticks=c.get('sourceIn'), source_out_ticks=c.get('sourceOut'))
                     for c in track['items']]
            tracks.append(dict(kind=kind, id=track['id'], name=track['name'], locked=track['locked'], clips=clips))
    cues = [dict(c, start=c['start'] / film.TICKS_PER_SEC,
                 end=c['end'] / film.TICKS_PER_SEC) for c in caption_index(client, seq)]
    rate = seq['settings']['frame_rate']
    ticks = film.TICKS_PER_SEC * rate['den']

    def frame_at(time):
        return (time * rate['num'] + ticks // 2) // ticks

    markers = [dict(m, start_frame=frame_at(m['start']), end_frame=frame_at(m['start'] + m['duration']))
               for m in seq['markers']]
    return dict(sequence=seq['id'], name=seq['name'], frames=seq['durationFrames'],
                rate=rate, tracks=tracks, captions=cues, markers=markers)


_CLIP_COMPARE_FIELDS = (
    'item', 'name', 'gain_db', 'speed_percent', 'reverse', 'maintain_pitch', 'source_in_ticks', 'source_out_ticks',
)


def diff_summary(before, after):
    """Compare two timeline summaries to verify localized edits did not drift unrelated tracks or spans."""
    def index_clips(state):
        return {
            clip['id']: (track['id'], track['kind'], clip)
            for track in state['tracks']
            for clip in track['clips']
        }

    b_clips = index_clips(before)
    a_clips = index_clips(after)
    added = sorted(
        [{'id': cid, 'track': t, 'kind': k, 'item': c['item'],
          'start_frame': c['start_frame'], 'end_frame': c['end_frame']}
         for cid, (t, k, c) in a_clips.items() if cid not in b_clips],
        key=lambda row: (row['track'], row['start_frame'], row['id']),
    )
    removed = sorted(
        [{'id': cid, 'track': t, 'kind': k, 'item': c['item'],
          'start_frame': c['start_frame'], 'end_frame': c['end_frame']}
         for cid, (t, k, c) in b_clips.items() if cid not in a_clips],
        key=lambda row: (row['track'], row['start_frame'], row['id']),
    )
    shifted, modified, unchanged_count = [], [], 0
    for cid in b_clips.keys() & a_clips.keys():
        bt, _, bc = b_clips[cid]
        at, ak, ac = a_clips[cid]
        if (bt, bc['start_frame'], bc['end_frame']) != (at, ac['start_frame'], ac['end_frame']):
            entry = {
                'id': cid, 'track': at, 'kind': ak,
                'before': [bc['start_frame'], bc['end_frame']],
                'after': [ac['start_frame'], ac['end_frame']],
                'delta_start': ac['start_frame'] - bc['start_frame'],
                'delta_end': ac['end_frame'] - bc['end_frame'],
            }
            if bt != at:
                entry['before_track'] = bt
            shifted.append(entry)
        else:
            changed = [field for field in _CLIP_COMPARE_FIELDS if bc.get(field) != ac.get(field)]
            if changed:
                modified.append({'id': cid, 'track': at, 'kind': ak, 'fields': changed})
            else:
                unchanged_count += 1
    shifted.sort(key=lambda row: (row['track'], row['id']))
    modified.sort(key=lambda row: (row['track'], row['id']))
    all_tracks = {t['id'] for t in before['tracks']} | {t['id'] for t in after['tracks']}
    affected = ({row['track'] for row in (*added, *removed, *shifted, *modified)}
                | {row['before_track'] for row in shifted if 'before_track' in row})
    sequence_changed = before['sequence'] != after['sequence']
    duration_delta = after['frames'] - before['frames']
    captions_changed = before['captions'] != after['captions']
    markers_changed = before['markers'] != after['markers']
    return {
        'sequence_changed': sequence_changed,
        'before_frames': before['frames'],
        'after_frames': after['frames'],
        'duration_delta_frames': duration_delta,
        'clips': {
            'added': added,
            'removed': removed,
            'shifted': shifted,
            'modified': modified,
            'unchanged_count': unchanged_count,
        },
        'tracks_affected': sorted(affected),
        'tracks_unchanged': sorted(all_tracks - affected),
        'captions_changed': captions_changed,
        'captions_delta': len(after['captions']) - len(before['captions']),
        'markers_changed': markers_changed,
        'markers_delta': len(after['markers']) - len(before['markers']),
        'timeline_drift': bool(sequence_changed or duration_delta != 0 or shifted or captions_changed),
    }


# Explicit targets avoid selection-dependent edits and prevent file commands inside a batch.
TEXT_SHORTCUTS = tuple(
    'graphics.' + name for name in (
        'fontSizeUp', 'fontSizeDown', 'fontSizeUp5', 'fontSizeDown5',
        'leadingUp', 'leadingDown', 'leadingUp5', 'leadingDown5',
        'alignTextLeft', 'alignTextCenter', 'alignTextRight')
)

REPLACEMENT_PARAMS = {
    'clip.replaceFromBin': {'item', 'keepSourceIn'},
    'clip.replaceFromSource': {'item'},
    'clip.replaceFromSourceMatchFrame': {'item', 'sourceFrame', 'programFrame'},
}

COMMANDS = {
    **{name: ('clip', {'layer'}) for name in TEXT_SHORTCUTS},
    'graphics.setText': ('clip', {'layer', 'text'}),
    'graphics.setCharStyle': ('clip', {'layer', 'start', 'end', 'style', 'clear'}),
    'graphics.setTextType': ('clip', {'layer', 'type'}),
    'graphics.deleteLayer': ('clip', {'layer'}),
    'timeline.trim': ('clip', {'edge', 'mode', 'delta', 'deltaFrames', 'linked'}),
    'timeline.razor': ('clip', {'time'}),
    'timeline.delete': ('clip', {'ripple'}),
    'timeline.move': ('moves', {'insert', 'linked', 'copy', 'captions'}),
    'timeline.roll': ('cut_pair', {'delta', 'deltaFrames', 'followLinks'}),
    'timeline.slide': ('clip', {'delta', 'deltaFrames', 'followLinks'}),
    'timeline.slip': ('clip', {'delta', 'deltaFrames', 'followLinks'}),
    'clip.audioGain': ('clips', {'mode', 'db', 'relative'}),
    **{name: ('clips', keys) for name, keys in REPLACEMENT_PARAMS.items()},
    'clip.speedDuration': ('clips', {'speed', 'reverse', 'ripple', 'maintainPitch', 'interpolation'}),
    'timeline.rateStretch': ('clip', {'edge', 'delta', 'deltaFrames', 'linked'}),
    'clip.frameHoldOptions': ('clips', {'enabled', 'holdOn', 'frame', 'time', 'timecode', 'holdFilters'}),
    'clip.frameHold': ('clips', {'frame', 'time'}),
    'clip.insertFrameHoldSegment': ('clip', {'frame', 'time', 'seconds'}),
    'clip.setTimeInterpolation': ('clips', {'mode'}),
    'lumetri.applyPreset': ('clips', {'name'}),
    'lumetri.applyMatch': ('clip', {'referenceFrame', 'faceDetection'}),
    'lumetri.setInputLut': ('clip', {'lut', 'path'}),
    'lumetri.setLook': ('clip', {'lut', 'path'}),
    'lumetri.setSection': ('clip', {'section', 'on'}),
    'masks.track': ('clip', {'effect', 'mask', 'startFrame', 'endFrame', 'method'}),
    'essentialSound.setType': ('clips', {'type'}),
    'essentialSound.clearType': ('clips', set()),
    'essentialSound.applyPreset': ('clips', {'preset', 'type'}),
    'essentialSound.set': ('clips', {'key', 'value', 'values'}),
    'essentialSound.autoMatch': ('clips', {'target'}),
    'essentialSound.generateDucking': ('clips', set()),
}

_MARKER_FIELDS = {'name', 'comment', 'color', 'author', 'frame'}
MARKER_EDITS = {
    'markers.add': _MARKER_FIELDS | {'durationFrames'},
    'markers.addRange': _MARKER_FIELDS | {'durationFrames'},
    'markers.addChapter': _MARKER_FIELDS,
    'markers.addFlashCue': _MARKER_FIELDS,
    'markers.edit': _MARKER_FIELDS | {'marker', 'durationFrames', 'url', 'kind'},
    'markers.delete': {'marker'},
}

SEQUENCE_EDITS = {
    'sequence.addEdit': {'frame', 'tracks'},
    'sequence.addEditAllTracks': {'frame'},
    'sequence.closeGap': {'track', 'frame'},
    'sequence.joinThroughEdits': {'cut'},
}


def edit_sequence(client, name, params):
    required = SEQUENCE_EDITS[name]
    if not isinstance(params, dict) or set(params) != required:
        raise ValueError(f'{name} requires {", ".join(sorted(required))}')
    seq = client.call_tool('sequence_inspect')
    tracks = [t for kind in ('video', 'audio') for t in seq[kind] if not t['locked']]

    def run(command, **values):
        return client.call_tool('command_run', {'id': command, 'params': values})

    if 'frame' in required:
        frame = params['frame']
        if type(frame) is not int or not 0 <= frame < seq['durationFrames']:
            raise ValueError(f'{name} requires a frame inside the active sequence')
        rate = seq['settings']['frame_rate']
        native = {'time': (frame * film.TICKS_PER_SEC * rate['den'] + rate['num'] // 2) // rate['num']}
        if name == 'sequence.closeGap':
            track_id = params['track']
            track = next((t for t in tracks if t['id'] == track_id), None)
            if type(track_id) is not int or track is None:
                raise ValueError(f'{name} requires an unlocked track ID from the active sequence')
            native['track'] = track_id
        if name == 'sequence.addEdit':
            targets = params['tracks']
            if (not isinstance(targets, list) or not targets
                    or any(type(track) is not int for track in targets)
                    or not set(targets) <= {t['id'] for t in tracks}):
                raise ValueError(f'{name} requires a nonempty list of unlocked video or audio track IDs')
            clips = [clip['clip'] for track in tracks if track['id'] in targets for clip in track['items']
                     if clip['start'] < native['time'] < clip['end']]
            if not clips:
                raise ValueError(f'{name} found no clip crossing the requested frame on those tracks')
            selection = run('state.inspect')['selection']
            run('timeline.select', clips=clips, linked=False)
    else:
        cut = params['cut']
        if not isinstance(cut, list) or len(cut) != 2 or any(type(i) is not int or i <= 0 for i in cut):
            raise ValueError(f'{name} requires a pair of clip IDs in left-to-right order')
        if not any([left['clip'], right['clip']] == cut and left['endFrame'] == right['startFrame']
                   for track in tracks for left, right in zip(track['items'], track['items'][1:])):
            raise ValueError(f'{name} requires adjacent clips on the same unlocked track')
        native = params
    result = run(name, **native)
    if name == 'sequence.addEdit':
        run('timeline.select', clips=selection, linked=False)
    if name.startswith('sequence.addEdit') and not result['cuts']:
        raise ValueError(f'{name} found no eligible clip or caption crossing the requested frame')
    if name == 'sequence.joinThroughEdits' and not result['joined']:
        raise ValueError(f'{name} found no continuous through edit at the requested cut')


def edit_marker(client, name, params):
    if not isinstance(params, dict) or set(params) - MARKER_EDITS[name]:
        raise ValueError(f'{name} accepts {sorted(MARKER_EDITS[name])}')
    if name in ('markers.edit', 'markers.delete'):
        marker = params.get('marker')
        if type(marker) is not int or marker not in {m['id'] for m in client.call_tool('sequence_inspect')['markers']}:
            raise ValueError(f'{name} requires a marker ID from the active sequence')
        if name == 'markers.edit' and len(params) < 2:
            raise ValueError('markers.edit requires a field to change')
    elif 'frame' not in params:
        raise ValueError(f'{name} requires an explicit sequence frame')
    for key in ('frame', 'durationFrames'):
        if key in params and (type(params[key]) is not int or params[key] < 0):
            raise ValueError(f'{name}.{key} must be a nonnegative integer')
    client.call_tool('command_run', {'id': name, 'params': {**params, 'target': 'program'}})


def edit_range(client, name, params):
    if not isinstance(params, dict) or set(params) != {'start_frame', 'end_frame'}:
        raise ValueError(f'{name} requires start_frame and exclusive end_frame')
    start, end = params['start_frame'], params['end_frame']
    seq = client.call_tool('sequence_inspect')
    if type(start) != int or type(end) != int or not 0 <= start < end <= seq['durationFrames']:
        raise ValueError('The range must span existing frames in the active sequence')
    if any(v is not None for v in seq.get('split', {}).values()):
        raise ValueError('Separate audio/video In/Out marks are active; clear them before editing a common range')

    def run(name, **values):
        return client.call_tool('command_run', {'id': name, 'params': values})

    run('markers.clearInOut', target='program')
    run('markers.markIn', target='program', frame=start)
    run('markers.markOut', target='program', frame=end - 1)
    lift = name == 'sequence.liftRange'
    command = 'sequence.lift' if lift else 'sequence.extract'
    result = run(command)
    if not result or not result.get('copied'):
        raise ValueError('No targeted media in the selected range')
    if lift:
        # Native Lift keeps the temporary marks, while Extract clears them.
        run('markers.clearInOut', target='program')
    rate = seq['settings']['frame_rate']
    ticks = film.TICKS_PER_SEC * rate['den']
    a, b = round(start * ticks / rate['num']), round(end * ticks / rate['num'])
    for field, name in [('in', 'markers.markIn'), ('out', 'markers.markOut')]:
        old = seq[field]
        if old is not None:
            run(name, target='program', time=old if lift else old - max(0, min(old, b) - a))
    return command


def replace_clips(client, name, params, current, editable):
    item = params.get('item')
    if type(item) is not int or item <= 0:
        raise ValueError(f'{name} requires an explicit project item ID')

    def run(command, **values):
        return client.call_tool('command_run', {'id': command, 'params': values})

    if name == 'clip.replaceFromBin':
        result = run(name, **params)
    else:
        match_frame = name == 'clip.replaceFromSourceMatchFrame'
        if match_frame:
            source_frame, program_frame = params.get('sourceFrame'), params.get('programFrame')
            if type(source_frame) is not int or source_frame < 0:
                raise ValueError(f'{name} requires a nonnegative sourceFrame in the source media')
            if type(program_frame) is not int or not 0 <= program_frame < current['durationFrames']:
                raise ValueError(f'{name} requires programFrame inside the active sequence')
            targets = [clip for kind in ('video', 'audio') for track in current[kind] for clip in track['items']
                       if clip['clip'] in params['clips']]
            if any(not clip['startFrame'] <= program_frame < clip['endFrame'] for clip in targets):
                raise ValueError(f'{name} requires programFrame within every requested clip')
        run('source.open', item=item, focus=False)
        source = run('source.inspect')
        if source['item'] != item:
            raise ValueError(f'{name} could not open the requested project item')
        if match_frame:
            source_playhead = run('source.setPlayhead', frame=source_frame)
            actual_frame = round(source_playhead['time'] * source['fps'] / film.TICKS_PER_SEC)
            if actual_frame != source_frame:
                raise ValueError(f'{name} sourceFrame is outside the source monitor range')
            run('playhead.set', frame=program_frame)
        result = run(name, clips=params['clips'])
        if match_frame:
            run('playhead.set', time=current.get('playhead') or 0)
            result = {**result, 'sourcePlayheadTicks': source_playhead['time']}
    if result['item'] != item:
        raise ValueError(f'{name} did not use the requested project item')
    changed = set(result['clips'])
    if changed - editable:
        raise ValueError(f'{name} would replace a linked clip on a locked track')
    if set(params['clips']) - changed:
        raise ValueError(f'{name} replacement media does not support every requested clip')
    return {'id': name, 'requestedClips': params['clips'], **result}


def edit_trim(client, name, params, current, editable):
    delta = [key for key in ('delta', 'deltaFrames') if key in params]
    if len(delta) != 1 or type(params[delta[0]]) is not int or type(params.get('followLinks', True)) is not bool:
        raise ValueError(f'{name} requires one integer delta or deltaFrames and an optional boolean followLinks')

    def run(command, **values):
        return client.call_tool('command_run', {'id': command, 'params': values})

    if name == 'timeline.roll':
        run(name, **params)
        return
    native = {key: value for key, value in params.items() if key != 'followLinks'}
    linked = run('state.inspect')['linked_selection']
    follow = params.get('followLinks', linked)
    if follow:
        clips = [clip for kind in ('video', 'audio') for track in current[kind] for clip in track['items']]
        link = next(clip.get('link') for clip in clips if clip['clip'] == params['clip'])
        if link is not None and any(clip.get('link') == link and clip['clip'] not in editable for clip in clips):
            raise ValueError(f'{name} linked clip is on a locked track')
    if linked != follow:
        run('sequence.linkedSelection', on=follow)
    run(name, **native)
    if linked != follow:
        run('sequence.linkedSelection', on=linked)


def apply(client, edits, *, audio_analysis=None, replacements=None, embedded_captions=None):
    if not isinstance(edits, list) or not edits:
        raise ValueError('Provide a nonempty array of {id, params} edits')
    commands = []
    for index, step in enumerate(edits, 1):
        if isinstance(step, dict) and isinstance(step.get('id'), str) and step['id'] in MARKER_EDITS:
            edit_marker(client, step['id'], step.get('params'))
            commands.append(step['id'])
            continue
        if isinstance(step, dict) and step.get('id') in ('sequence.cutRange', 'sequence.liftRange'):
            commands.append(edit_range(client, step['id'], step.get('params')))
            continue
        if isinstance(step, dict) and isinstance(step.get('id'), str) and step['id'] in SEQUENCE_EDITS:
            edit_sequence(client, step['id'], step.get('params'))
            commands.append(step['id'])
            continue
        if isinstance(step, dict) and step.get('id') == 'transcript.importWords':
            import fc_transcript
            fc_transcript.import_words(client, step.get('params'))
            continue
        if isinstance(step, dict) and step.get('id') == 'captions.restoreEmbedded':
            import fc_embedded_captions
            restored = fc_embedded_captions.restore(client, step.get('params'))
            if embedded_captions is not None:
                embedded_captions.append(restored)
            continue
        if isinstance(step, dict) and step.get('id') == 'sequence.makeCaptionedSubsequence':
            import fc_captioned_subsequence
            fc_captioned_subsequence.make_subsequence(client, step.get('params'))
            commands.append('sequence.makeSubsequence')
            continue
        if isinstance(step, dict) and step.get('id') == 'audio.placeFile':
            params = step.get('params')
            if not isinstance(params, dict) or set(params) != {'path', 'track', 'frame'}:
                raise ValueError(f'Edit {index}: audio.placeFile requires path, track ID and start frame')
            track_id, frame = params['track'], params['frame']
            tracks = client.call_tool('sequence_inspect')['audio']
            if type(track_id) is not int or not any(t['id'] == track_id and not t['locked'] for t in tracks):
                raise ValueError(f'Edit {index}: missing or locked audio track')
            if type(frame) is not int or frame < 0 or not isinstance(params['path'], str):
                raise ValueError(f'Edit {index}: expected local path and nonnegative start frame')
            path = Path(params['path']).resolve(strict=True)
            if not core.probe(path)['has_audio']:
                raise ValueError(f'Edit {index}: media has no audio stream')
            imported = client.call_tool('media_import', {'paths': [str(path)]})
            if imported.get('errors') or len(imported['items']) != 1:
                raise ValueError(f'Edit {index}: audio import failed: {imported}')
            client.call_tool('command_run', {'id': 'timeline.place', 'params': dict(item=imported['items'][0],
                             track=track_id, frame=frame, insert=False, video=False, audio=True)})
            continue
        if not isinstance(step, dict) or not isinstance(step.get('id'), str) or step['id'] not in COMMANDS:
            raise ValueError(f'Edit {index}: supported commands: transcript.importWords, captions.restoreEmbedded, sequence.makeCaptionedSubsequence, sequence.cutRange, sequence.liftRange, audio.placeFile, {", ".join((*COMMANDS, *MARKER_EDITS, *SEQUENCE_EDITS))}')
        name, params = step['id'], step.get('params')
        target, optional = COMMANDS[name]
        required = {'left', 'right'} if target == 'cut_pair' else {target}
        if not isinstance(params, dict) or not required <= params.keys() or set(params) - required - optional:
            raise ValueError(f'Edit {index}: {name} requires {", ".join(sorted(required))}; optional keys: {sorted(optional)}')
        ids = [params['left'], params['right']] if target == 'cut_pair' else params[target]
        if target == 'clip':
            ids = [ids]
        elif target == 'moves' and isinstance(ids, list):
            ids = [m.get('clip') if isinstance(m, dict) else None for m in ids]
        if not isinstance(ids, list) or not ids or any(type(i) is not int or i <= 0 for i in ids):
            raise ValueError(f'Edit {index}: supply explicit positive clip IDs')
        current = client.call_tool('sequence_inspect')
        editable = {c['clip'] for kind in ('video', 'audio') for t in current[kind]
                    if not t['locked'] for c in t['items']}
        if not set(ids) <= editable:
            raise ValueError(f'Edit {index}: missing or locked clip')
        if name in ('timeline.roll', 'timeline.slide', 'timeline.slip'):
            edit_trim(client, name, params, current, editable)
            commands.append(name)
            continue
        if name in REPLACEMENT_PARAMS:
            replaced = replace_clips(client, name, params, current, editable)
            if replacements is not None:
                replacements.append(replaced)
            commands.append(name)
            continue
        if name.startswith('graphics.'):
            edit_graphic(client, name, params)
            commands.append(name)
            continue
        if name == 'masks.track':
            track_mask(client, current, params)
            commands.append(name)
            continue
        if name.startswith('essentialSound.'):
            audio = {c['clip'] for track in current['audio'] for c in track['items']}
            if not set(ids) <= audio:
                raise ValueError(f'Edit {index}: Essential Sound requires audio clip IDs')
        if name.startswith('lumetri.'):
            video = {c['clip']: c for t in current['video'] for c in t['items']}
            if not set(ids) <= video.keys():
                raise ValueError(f'Edit {index}: grading requires a video clip')
            if name == 'lumetri.applyPreset' and not (isinstance(params.get('name'), str) and params['name'].strip()):
                raise ValueError(f'Edit {index}: provide a name from lumetri.presets')
            if name == 'lumetri.applyMatch':
                ref, clip = params.get('referenceFrame'), video[ids[0]]
                if (type(ref) is not int or not 0 <= ref < current['durationFrames'] or
                        clip['startFrame'] <= ref < clip['endFrame'] or
                        not any(c['startFrame'] <= ref < c['endFrame'] for c in video.values())):
                    raise ValueError(f'Edit {index}: referenceFrame must be a sequence frame in another shot')
            if name in ('lumetri.setLook', 'lumetri.setInputLut') and ('lut' in params) == ('path' in params):
                raise ValueError(f'Edit {index}: specify one LUT path or reference; use lut="" to clear')
        if name == 'timeline.rateStretch':
            delta = [k for k in ('delta', 'deltaFrames') if k in params]
            if (params.get('edge') not in ('in', 'out') or len(delta) != 1 or type(params[delta[0]]) is not int
                    or type(params.get('linked', True)) is not bool):
                raise ValueError(f'Edit {index}: rateStretch requires edge in/out and one integer delta or deltaFrames')
            if params.get('linked', True):
                clips = [c for kind in ('video', 'audio') for t in current[kind] for c in t['items']]
                link = next(c.get('link') for c in clips if c['clip'] == ids[0])
                if link is not None and any(c.get('link') == link and c['clip'] not in editable for c in clips):
                    raise ValueError(f'Edit {index}: linked clip is on a locked track')
        if name in ('clip.frameHoldOptions', 'clip.frameHold', 'clip.insertFrameHoldSegment') and 'frame' in params:
            frame = params['frame']
            if type(frame) is not int or frame < 0 or 'time' in params or 'timecode' in params:
                raise ValueError(f'Edit {index}: give a nonnegative sequence frame or a native time, once')
            rate = current['settings']['frame_rate']
            params = {k: v for k, v in params.items() if k != 'frame'}
            if name == 'clip.frameHoldOptions':
                if params.get('holdOn', 'sequenceTime') != 'sequenceTime':
                    raise ValueError(f'Edit {index}: frame specifies a sequenceTime hold')
                params['holdOn'] = 'sequenceTime'
            params['time'] = (frame * film.TICKS_PER_SEC * rate['den'] + rate['num'] // 2) // rate['num']
        result = client.call_tool('command_run', {'id': name, 'params': params})
        if name in ('essentialSound.autoMatch', 'essentialSound.generateDucking'):
            rows = result['clips']
            if {row['clip'] for row in rows} != set(ids) or any(row.get('error') for row in rows):
                raise ValueError(f'Edit {index}: {name} did not process the requested audio clips: {rows}')
            if audio_analysis is not None:
                audio_analysis.append({'id': name, 'clips': rows})
        commands.append(name)
    return commands


def edit_graphic(client, name, params):
    clip, index = params['clip'], params.get('layer')
    if type(index) is not int or index < 0:
        raise ValueError('Use an explicit zero-based layer index from graphics.list')

    def run(command, arguments):
        return client.call_tool('command_run', {'id': command, 'params': arguments})

    listing = run('graphics.list', {'clip': clip})
    layer = next((row for row in listing['layers'] if row['layer'] == index), None)
    if listing.get('clip') != clip or layer is None:
        raise ValueError('Missing graphics layer on the requested clip')
    if name != 'graphics.deleteLayer' and layer['kind'] != 'text':
        raise ValueError('Select a text layer for this edit')
    if name in TEXT_SHORTCUTS:
        run('graphics.selectLayer', {'clip': clip, 'layers': [index]})
        result = run(name, {'clip': clip})
        if result['layers'] != 1:
            raise ValueError(f'{name} expected to change one text layer, changed {result["layers"]}')
        return
    if name == 'graphics.setText' and not isinstance(params.get('text'), str):
        raise ValueError('graphics.setText requires text')
    if name == 'graphics.setTextType' and params.get('type') not in ('point', 'paragraph'):
        raise ValueError('Text type must be point or paragraph')
    if name == 'graphics.setCharStyle':
        length = len(layer['text'])
        start, end = params.get('start', 0), params.get('end', length)
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= length:
            raise ValueError('Character range must lie within the selected text')
        if not (params.get('clear') is True or (isinstance(params.get('style'), dict) and params['style'])):
            raise ValueError('Supply a character style or clear=true')
    run(name, params)


def track_mask(client, sequence, params):
    clip = next((row for track in sequence['video'] for row in track['items'] if row['clip'] == params['clip']), None)
    start, end = params.get('startFrame'), params.get('endFrame')
    if (clip is None or type(start) is not int or type(end) is not int or start == end
            or min(start, end) < clip['startFrame'] or max(start, end) >= clip['endFrame']):
        raise ValueError('masks.track requires two distinct sequence frames inside the target video clip')
    index, effect = params.get('mask'), params.get('effect')
    if type(index) is not int or index < 0 or type(effect) not in (int, str):
        raise ValueError('Select an explicit effect and mask index from masks.list')
    method = params.get('method', 'position')
    if method not in ('position', 'positionRotation', 'positionScaleRotation'):
        raise ValueError('Use mask tracking method position, positionRotation or positionScaleRotation')

    def run(command, **options):
        return client.call_tool('command_run', {'id': command, 'params': options})

    found = [m for m in run('masks.list', clip=clip['clip'])['masks']
             if m['mask'] == index and effect in (m['effect'], m['effectId'])]
    if len(found) != 1:
        raise ValueError('Expected one matching mask; use its numeric effect and mask indices from masks.list')
    frames = abs(end - start)
    run('playhead.set', frame=start)
    tracked = run('masks.track', clip=clip['clip'], effect=found[0]['effect'], mask=index,
                  direction='forward' if end > start else 'backward', frames=frames,
                  method=method, wait=True)
    status = tracked.get('status') or {}
    if not status.get('finished') or (status.get('result') or {}).get('frames') != frames:
        raise ValueError(f'Mask tracking did not finish the requested {frames} frames: {status}')
    run('playhead.set', time=sequence['playhead'] or 0)


def execute(args):
    project = Path(args.project).resolve(strict=True)
    if project.suffix.lower() != '.fcproj':
        raise ValueError('Expected a FilmCraft project')
    editing = args.edits is not None
    if editing != bool(args.out) or editing != bool(args.revision):
        raise ValueError('Pass --edits, --out and --revision together')
    revision = file_hash.sha256(project)
    if args.undo or args.redo is not None:
        if editing:
            raise ValueError('Navigate history or submit edits in a single request')
        directory = project.parent if args.undo else Path(args.redo).resolve(strict=True)
        record = core.read_json(directory / 'revision.json')
        child = directory / 'revised.fcproj'
        parent = Path(record['source']).resolve(strict=True)
        if (Path(record['project']).resolve() != child or project != (child if args.undo else parent)
                or not file_hash.matches(child, record['revision'])
                or not file_hash.matches(parent, record['source_revision'])):
            raise ValueError('History does not match these project versions')
        project = parent if args.undo else child
        revision = record['source_revision'] if args.undo else record['revision']
    if editing and revision != args.revision:
        raise ValueError('Source project changed. Read its timeline again.')
    with craft_rpc.CraftMcpClient([film.find_cli(), '--project', project, 'mcp']) as client:
        before = summary(client) if editing else None
        if editing:
            edits = (json.loads(args.edits) if args.edits.lstrip().startswith('[')
                     else core.read_json(args.edits, unique_keys=True))
            audio_analysis, replacements, embedded_captions = [], [], []
            commands = apply(client, edits, audio_analysis=audio_analysis, replacements=replacements,
                             embedded_captions=embedded_captions)
        result = summary(client)
        if file_hash.sha256(project) != revision:
            raise ValueError('Source project changed while reading. Read its timeline again.')
        result.update(project=str(project), revision=revision)
        if editing:
            out = core.new_directory(args.out)
            revised = out / 'revised.fcproj'
            client.call_tool('command_run', {'id': 'file.saveAs', 'params': {'path': str(revised)}})
            result.update(project=str(revised), revision=file_hash.sha256(revised), source=str(project),
                          source_revision=revision, edits_applied=len(edits), native_commands=commands,
                          native_clip_commands=[name for name in commands if name in COMMANDS],
                          diff=diff_summary(before, result))
            if audio_analysis:
                result['audio_analysis'] = audio_analysis
            if replacements:
                result['replacements'] = replacements
            if embedded_captions:
                result['embedded_captions'] = embedded_captions
            core.write_json(out / 'revision.json', result)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('project', 'revision', 'edits', 'out'):
        parser.add_argument('--' + name, required=name == 'project')
    history = parser.add_mutually_exclusive_group()
    history.add_argument('--undo', action='store_true')
    history.add_argument('--redo', metavar='REVISION_DIR')
    try:
        core.emit(execute(parser.parse_args()))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        core.emit({'error': str(exc)})
        return 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    raise SystemExit(main())
