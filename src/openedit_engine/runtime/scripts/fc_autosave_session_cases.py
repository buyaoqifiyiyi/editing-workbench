"""Verify isolated FilmCraft checkpoints through the public persistent MCP session."""
import json
from pathlib import Path
from shutil import copyfile

from PIL import Image

from craft_session_cases import _center_rgb, _png, _require, _text_json
from file_hash import sha256


def verify(call, root, state_dir, *, terminate=None):
    root, state_dir = Path(root).resolve(), Path(state_dir).resolve()
    root.mkdir()
    source = root / 'original.fcproj'
    for name, color in [('red', (255, 0, 0)), ('blue', (0, 0, 255))]:
        Image.new('RGB', (320, 180), color).save(root / f'{name}.png')
    opened = set()

    def request(**params):
        return call('craft_session', params)

    def new(**params):
        result = _text_json(request(action='open', backend='filmcraft', **params))
        opened.add(result['session_id'])
        return result

    def native(sid, tool, **arguments):
        return request(action='call', session_id=sid, tool=tool, arguments=arguments)

    def value(sid, tool, **arguments):
        return _text_json(native(sid, tool, **arguments))

    def command(sid, name, /, **params):
        return value(sid, 'command_run', id=name, params=params)

    def close(sid):
        _text_json(request(action='close', session_id=sid))
        opened.remove(sid)

    def snapshot(info, reply):
        sid = info['session_id']
        status = reply.meta['filmcraftAutoSave']
        folder = state_dir / 'craft-recovery' / 'filmcraft' / sid
        target = folder / 'snapshot.fcproj'
        _require(status['enabled'] is True and status['error'] is None and
                 Path(status['folder']).resolve() == folder and
                 Path(status['latestPath']).resolve() == target and target.is_file(),
                 f'No isolated checkpoint for session {sid}: {status}')
        return target

    def media_paths(project):
        data = json.loads(project.read_text(encoding='utf-8'))
        return {item['name']: item['kind']['Media']['media']['File']['path']
                for item in data['project']['items'].values() if 'Media' in item['kind']}

    try:
        blocked = request(action='open', backend='filmcraft', autosave=True, bridge_port=9920)
        _require(blocked.is_error and 'headless session' in blocked.content[0].text,
                 'Autosave was not rejected for a desktop bridge')
        setup = new()
        sid = setup['session_id']
        command(sid, 'file.newProject', name='Autosave original')
        command(sid, 'file.newSequence', name='Recovery cut', width=320, height=180, fps=30, video=1, audio=0)
        imported = value(sid, 'media_import', paths=[str(root / 'red.png'), str(root / 'blue.png')])
        _require(not imported['errors'] and len(imported['items']) == 2, 'Could not import the test plates')
        clips = []
        for index, item in enumerate(imported['items']):
            placed = command(sid, 'timeline.place', item=item, track='V1', frame=index * 30, duration={'frame': 30})
            clips.append(placed['clips'][0])
        command(sid, 'file.saveAs', path=str(source))
        _require(source.is_file(), 'Original project was not saved')
        close(sid)
        source_hash = sha256(source)
        source_paths = media_paths(source)
        _require(all(not Path(path).is_absolute() and (source.parent / path).resolve() == root / name
                     for name, path in source_paths.items()) and set(source_paths) == {'red.png', 'blue.png'},
                 f'Original test media paths are not relative: {source_paths}')

        second_source = root / 'second-original.fcproj'
        copyfile(source, second_source)
        a, b = new(project=str(source), autosave=True), new(project=str(second_source), autosave=True)
        aid, bid = a['session_id'], b['session_id']
        for info in (a, b):
            status = info['autosave']
            folder = state_dir / 'craft-recovery' / 'filmcraft' / info['session_id']
            _require(status['enabled'] is True and status['error'] is None and status['latestPath'] is None
                     and Path(status['folder']).resolve() == folder, f'Unexpected initial autosave status: {status}')
        edited_a = native(aid, 'command_run', id='timeline.trim',
                          params={'clip': clips[0], 'edge': 'end', 'mode': 'ripple', 'deltaFrames': -15})
        _text_json(edited_a)
        checkpoint_a = snapshot(a, edited_a)
        digest_a, mtime_a = sha256(checkpoint_a), checkpoint_a.stat().st_mtime_ns
        saved_paths = media_paths(checkpoint_a)
        # Windows cannot express a media path relative to a different drive or UNC share.
        cross_drive = checkpoint_a.drive.casefold() != root.drive.casefold()
        _require(set(saved_paths) == set(source_paths) and
                 all(Path(path).is_absolute() == cross_drive and (checkpoint_a.parent / path).resolve() == root / name
                     for name, path in saved_paths.items()),
                 f'Checkpoint media paths were not rebased: {saved_paths}')
        edited_b = native(bid, 'command_run', id='timeline.trim',
                          params={'clip': clips[0], 'edge': 'end', 'mode': 'ripple', 'deltaFrames': -5})
        _text_json(edited_b)
        checkpoint_b = snapshot(b, edited_b)
        digest_b, mtime_b = sha256(checkpoint_b), checkpoint_b.stat().st_mtime_ns
        _require(checkpoint_a != checkpoint_b and sha256(checkpoint_a) == digest_a and
                 checkpoint_a.stat().st_mtime_ns == mtime_a, 'Editing the second session changed the first checkpoint')
        for session_id, checkpoint, digest, mtime in ((aid, checkpoint_a, digest_a, mtime_a),
                                                       (bid, checkpoint_b, digest_b, mtime_b)):
            status = value(session_id, 'project_inspect')['autosave']
            value(session_id, 'sequence_inspect')
            _require(status['error'] is None and Path(status['latestPath']).resolve() == checkpoint and
                     sha256(checkpoint) == digest and checkpoint.stat().st_mtime_ns == mtime,
                     'A read-only query changed its checkpoint')
        before = _center_rgb(_png(native(aid, 'render_frame', seconds=20 / 30, max_side=160), root / 'before.png'))
        _require(before[2] > 200 and sha256(source) == source_hash and sha256(second_source) == source_hash and
                 sha256(checkpoint_a) == digest_a and checkpoint_a.stat().st_mtime_ns == mtime_a,
                 'Edit preview or original project differs')
        if terminate is not None:
            terminate(a, checkpoint_a)
        close(aid)
        close(bid)

        recovery = new(autosave=True)
        rid = recovery['session_id']
        records = recovery['autosave']['previousSessions']
        for info, checkpoint in ((a, checkpoint_a), (b, checkpoint_b)):
            matches = [row for row in records if row['session_id'] == info['session_id'] and
                       Path(row['autosave']).resolve() == checkpoint]
            _require(len(matches) == 1, 'A prior checkpoint was not offered to the new session')
        close(rid)
        recovered = new(project=str(checkpoint_a))
        rid = recovered['session_id']
        state = value(rid, 'sequence_inspect')
        spans = [[clip['startFrame'], clip['endFrame']] for clip in state['video'][0]['items']]
        after = _center_rgb(_png(native(rid, 'render_frame', seconds=20 / 30, max_side=160), root / 'recovered.png'))
        _require(spans == [[0, 15], [15, 45]] and after == before and sha256(source) == source_hash and
                 sha256(second_source) == source_hash and
                 sha256(checkpoint_a) == digest_a and sha256(checkpoint_b) == digest_b,
                 f'Recovered timeline, frame or source integrity differs: {spans}, {after}')
        close(rid)
        return {'status': 'passed', 'version': a['version'], 'termination': 'forced' if terminate else 'closed',
                'source_sha256': source_hash, 'checkpoint_sha256': [digest_a, digest_b],
                'recovered_spans': spans, 'recovered_rgb': after, 'session_isolation': True,
                'relative_media_paths_rebased': not cross_drive, 'cross_drive': cross_drive}
    finally:
        for sid in opened.copy():
            close(sid)
