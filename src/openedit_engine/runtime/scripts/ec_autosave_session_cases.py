"""Verify that acknowledged edits can be recovered from an EffectCraft checkpoint."""
from pathlib import Path

from craft_session_cases import _png, _require, _text_json
from file_hash import sha256


def verify(call, root, profile, *, terminate=None):
    root.mkdir()
    profile = Path(profile).resolve()
    opened = set()

    def request(**params):
        return call('craft_session', params)

    def new(**params):
        info = _text_json(request(action='open', backend='effectcraft', **params))
        opened.add(info['session_id'])
        return info

    def native(sid, tool, **arguments):
        return request(action='call', session_id=sid, tool=tool, arguments=arguments)

    def value(sid, tool, **arguments):
        return _text_json(native(sid, tool, **arguments))

    def close(sid):
        _text_json(request(action='close', session_id=sid))
        opened.remove(sid)

    try:
        blocked = request(action='open', backend='effectcraft', autosave=True, bridge_port=9920)
        _require(blocked.is_error and 'headless session' in blocked.content[0].text,
                 'Autosave was allowed in a desktop bridge session')
        session = new(autosave=True)
        sid, initial = session['session_id'], session['autosave']
        _require(initial['enabled'] is True and initial['error'] is None and initial['latestPath'] is None
                 and Path(initial['folder']).resolve().is_relative_to(profile), 'Wrong isolated autosave status')
        value(sid, 'execute_command', command='comp.new',
              params={'name': 'Recovered', 'width': 160, 'height': 96, 'frameRate': 24, 'duration': 1})
        value(sid, 'execute_command', command='layer.newShape',
              params={'name': 'Badge', 'kind': 'rect', 'size': [20, 16], 'position': [32, 48], 'fill': '#00FF00'})
        edit = native(sid, 'set_property', layer='Badge', path='transform/position', value=[116, 48])
        _text_json(edit)
        autosave = value(sid, 'get_project')['autosave']
        checkpoint = Path(autosave['latestPath']).resolve()
        _require(autosave['error'] is None and checkpoint.is_file()
                 and checkpoint.parent == Path(initial['folder']).resolve()
                 and edit.meta['effectcraftAutoSave']['latestPath'] == str(checkpoint),
                 'Acknowledged edit has no checkpoint in its own session folder')
        digest = sha256(checkpoint)
        expected = _png(native(sid, 'render_frame', time=.5, transparent=True), root / 'before.png')
        _require(value(sid, 'get_project')['autosave']['latestPath'] == str(checkpoint)
                 and sha256(checkpoint) == digest, 'Read-only queries rotated the checkpoint')

        if terminate is not None:
            terminate(session, checkpoint)
        close(sid)

        second = new(autosave=True)
        sid, recovered = second['session_id'], second['autosave']
        sources = [row for row in recovered['previousSessions'] if Path(row['autosave']).resolve() == checkpoint]
        _require(len(sources) == 1 and sources[0]['dirty'] and recovered['latestPath'] is None
                 and recovered['folder'] != initial['folder'],
                 'The new session did not offer the old checkpoint without loading it')
        value(sid, 'open_project', path=str(checkpoint))
        actual = _png(native(sid, 'render_frame', time=.5, transparent=True), root / 'recovered.png')
        _require(expected.convert('RGBA').tobytes() == actual.convert('RGBA').tobytes()
                 and actual.getpixel((32, 48))[3] == 0 and actual.getpixel((116, 48)) == (0, 255, 0, 255),
                 'Recovered preview did not retain the acknowledged edit')
        output = root / 'Recovered.ecproj'
        value(sid, 'save_project', path=str(output))
        close(sid)
        reopened = new(project=str(output))
        sid = reopened['session_id']
        composition = value(sid, 'get_comp')['name']
        position = value(sid, 'get_property', layer='Badge', path='transform/position')['value']
        input_digest = sha256(checkpoint)
        _require('autosave' not in reopened and composition == 'Recovered' and position[:2] == [116, 48]
                 and input_digest == digest,
                 f'Recovery changed on reopen: {composition}, {position}, checkpoint preserved={input_digest == digest}')
        close(sid)
        return {'status': 'passed', 'version': session['version'], 'termination': 'forced' if terminate else 'closed',
                'checkpoint_sha256': digest, 'saved_project_sha256': sha256(output),
                'recovered_position': [116, 48], 'preview_sha256': sha256(root / 'recovered.png')}
    finally:
        for sid in opened.copy():
            close(sid)
