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
                          end_frame=c['endFrame'], gain_db=c.get('gainDb'), link=c.get('link'))
                     for c in track['items']]
            tracks.append(dict(kind=kind, id=track['id'], name=track['name'], locked=track['locked'], clips=clips))
    cues = [dict(c, start=c['start'] / film.TICKS_PER_SEC,
                 end=c['end'] / film.TICKS_PER_SEC) for c in caption_index(client, seq)]
    return dict(sequence=seq['id'], name=seq['name'], frames=seq['durationFrames'],
                rate=seq['settings']['frame_rate'], tracks=tracks, captions=cues)


# Explicit targets avoid selection-dependent edits and prevent file commands inside a batch.
COMMANDS = {
    'timeline.trim': ('clip', {'edge', 'mode', 'delta', 'deltaFrames', 'linked'}),
    'timeline.razor': ('clip', {'time'}),
    'timeline.delete': ('clip', {'ripple'}),
    'timeline.move': ('moves', {'insert', 'linked', 'copy', 'captions'}),
    'clip.audioGain': ('clips', {'mode', 'db', 'relative'}),
    'clip.replaceFromBin': ('clips', {'item', 'keepSourceIn'}),
    'clip.speedDuration': ('clips', {'speed', 'reverse', 'ripple', 'maintainPitch', 'interpolation'}),
}


def cut_range(client, params):
    if not isinstance(params, dict) or set(params) != {'start_frame', 'end_frame'}:
        raise ValueError('sequence.cutRange requires start_frame and exclusive end_frame')
    start, end = params['start_frame'], params['end_frame']
    seq = client.call_tool('sequence_inspect')
    if type(start) != int or type(end) != int or not 0 <= start < end <= seq['durationFrames']:
        raise ValueError('Cut range must span existing frames in the active sequence')
    if any(v is not None for v in seq.get('split', {}).values()):
        raise ValueError('Separate audio/video In/Out marks are active; clear them before a common range cut')

    def run(name, **values):
        return client.call_tool('command_run', {'id': name, 'params': values})

    run('markers.clearInOut', target='program')
    run('markers.markIn', target='program', frame=start)
    run('markers.markOut', target='program', frame=end - 1)
    result = run('sequence.extract')
    if not result or not result.get('copied'):
        raise ValueError('No targeted media in the selected range')
    rate = seq['settings']['frame_rate']
    ticks = film.TICKS_PER_SEC * rate['den']
    a, b = round(start * ticks / rate['num']), round(end * ticks / rate['num'])
    for field, name in [('in', 'markers.markIn'), ('out', 'markers.markOut')]:
        old = seq[field]
        if old is not None:
            run(name, target='program', time=old - max(0, min(old, b) - a))


def apply(client, edits):
    if not isinstance(edits, list) or not edits:
        raise ValueError('Provide a nonempty array of {id, params} edits')
    for index, step in enumerate(edits, 1):
        if isinstance(step, dict) and step.get('id') == 'sequence.cutRange':
            cut_range(client, step.get('params'))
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
            raise ValueError(f'Edit {index}: supported commands: sequence.cutRange, audio.placeFile, {", ".join(COMMANDS)}')
        name, params = step['id'], step.get('params')
        target, optional = COMMANDS[name]
        if not isinstance(params, dict) or target not in params or set(params) - {target} - optional:
            raise ValueError(f'Edit {index}: {name} requires {target}; optional keys: {sorted(optional)}')
        ids = params[target]
        if target == 'clip':
            ids = [ids]
        elif target == 'moves' and isinstance(ids, list):
            ids = [m.get('clip') if isinstance(m, dict) else None for m in ids]
        if not isinstance(ids, list) or not ids or any(type(i) is not int or i <= 0 for i in ids):
            raise ValueError(f'Edit {index}: supply explicit positive clip IDs')
        if name == 'clip.replaceFromBin' and type(params.get('item')) is not int:
            raise ValueError(f'Edit {index}: pass the replacement item ID')
        current = client.call_tool('sequence_inspect')
        editable = {c['clip'] for kind in ('video', 'audio') for t in current[kind]
                    if not t['locked'] for c in t['items']}
        if not set(ids) <= editable:
            raise ValueError(f'Edit {index}: missing or locked clip')
        client.call_tool('command_run', {'id': name, 'params': params})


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
        if editing:
            edits = (json.loads(args.edits) if args.edits.lstrip().startswith('[')
                     else core.read_json(args.edits, unique_keys=True))
            apply(client, edits)
        result = summary(client)
        if file_hash.sha256(project) != revision:
            raise ValueError('Source project changed while reading. Read its timeline again.')
        result.update(project=str(project), revision=revision)
        if editing:
            out = core.new_directory(args.out)
            revised = out / 'revised.fcproj'
            client.call_tool('command_run', {'id': 'file.saveAs', 'params': {'path': str(revised)}})
            result.update(project=str(revised), revision=file_hash.sha256(revised), source=str(project),
                          source_revision=revision, edits_applied=len(edits))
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
