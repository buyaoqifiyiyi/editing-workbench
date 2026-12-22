"""Behavior checks for the public craft_session MCP tool on the current FilmCraft/EffectCraft CLIs.

verify(call, work_dir) drives craft_session through call(tool, params), which must
synchronously return the SDK CallToolResult. open/close/list answer with one JSON
TextContent; call passes native content through unchanged, including preview PNGs.
Targets FilmCraft 0.21.0 and EffectCraft 0.26.0; no GUI and no legacy branches.
"""
import base64
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import mkdtemp

from PIL import Image, ImageChops

from openedit_engine.software_detection import parse_semver
from filmcraft_backend import TICKS_PER_SEC


def _require(condition, message):
    if not condition:
        raise AssertionError(message)


def _text_json(result):
    _require(not result.is_error, f'craft_session returned an error: {result.content}')
    texts = [item.text for item in result.content if item.type == 'text']
    _require(len(texts) == 1, 'Expected exactly one JSON TextContent in the craft_session reply')
    return json.loads(texts[0])


@contextmanager
def headless_session(call, backend, project=None, **options):
    if project is not None:
        options['project'] = str(project)
    state = _text_json(call('craft_session', {'action': 'open', 'backend': backend, **options}))
    sid = state['session_id']
    try:
        def native(tool, **arguments):
            return call('craft_session', {'action': 'call', 'session_id': sid, 'tool': tool, 'arguments': arguments})
        yield native
    finally:
        _text_json(call('craft_session', {'action': 'close', 'session_id': sid}))


def _png(result, path):
    _require(not result.is_error, f'Native preview failed: {result.content}')
    image = next((item for item in result.content if item.type == 'image'), None)
    _require(image is not None, 'Native preview did not return inline PNG content')
    payload = base64.b64decode(image.data)
    with Image.open(BytesIO(payload)) as picture:
        _require(picture.format == 'PNG', 'Preview content is not a PNG')
        picture.load()
    path.write_bytes(payload)
    return Image.open(BytesIO(payload))


def _center_rgb(image):
    rgb = image.convert('RGB').getpixel((image.width // 2, image.height // 2))
    _require(max(rgb) > 200 and sorted(rgb)[1] < 50, f'Frame center is not a saturated plate: {rgb}')
    return list(rgb)


def _scene(io, backend, work):
    sid = io['open'](backend)
    if backend == 'filmcraft':
        io['value'](sid, 'command_run', id='file.newProject', params={'name': 'Craft session regression'})
        seq = io['value'](sid, 'command_run', id='file.newSequence',
                          params={'name': 'Session cut', 'width': 320, 'height': 180, 'fps': 30, 'video': 1, 'audio': 1})
        imported = io['value'](sid, 'media_import', paths=[str(work / 'red.png'), str(work / 'blue.png')])
        _require(not imported['errors'] and len(imported['items']) == 2, f'Media import failed: {imported}')
        clips = []
        for index, item in enumerate(imported['items']):
            placed = io['value'](sid, 'command_run', id='timeline.place',
                                 params={'item': item, 'track': 'V1', 'frame': index * 30, 'duration': {'frame': 30}})
            clips.append(placed['clips'][0])
        return sid, {'sequence': seq['sequence'], 'clips': clips}
    io['value'](sid, 'execute_command', command='comp.new',
                params={'name': 'Session Comp', 'width': 160, 'height': 96, 'frameRate': 24, 'duration': 1})
    layer = io['value'](sid, 'execute_command', command='layer.newShape',
                        params={'name': 'Badge', 'kind': 'rect', 'size': [24, 20], 'fill': '#DD4422', 'position': [32, 48]})
    return sid, {'layer': layer['layer']}


def _open_list(io, backend, work):
    sid = io['open'](backend)
    tools = io['payload'](io['request'](action='list', session_id=sid))['tools']
    names = {row['name'] if isinstance(row, dict) else row for row in tools}
    entry = 'command_run' if backend == 'filmcraft' else 'execute_command'
    _require(entry in names and 'render_preview' in names, f'{backend} session catalog is missing tools: {sorted(names)}')
    return {'tool_count': len(names), 'entry_tool': entry}


def _edit_preview(io, backend, work):
    sid, scene = _scene(io, backend, work)
    if backend == 'filmcraft':
        io['value'](sid, 'command_run', id='playhead.set', params={'frame': 0})
        before = _center_rgb(_png(io['native'](sid, 'render_frame', max_side=160), work / f'{backend}-before.png'))
        io['value'](sid, 'command_run', id='timeline.trim',
                  params={'clip': scene['clips'][0], 'edge': 'end', 'mode': 'ripple', 'deltaFrames': -15})
        io['value'](sid, 'command_run', id='playhead.set', params={'frame': 20})
        after = _center_rgb(_png(io['native'](sid, 'render_frame', max_side=160), work / f'{backend}-after.png'))
        _require(before[0] > 200 and after[2] > 200, f'Trim did not move the blue plate under the playhead: {before} -> {after}')
        return {'before_rgb': before, 'after_rgb': after}
    params = {'comp': 'Session Comp', 'times': [0, 0.5], 'columns': 2, 'max_side': 160, 'labels': False, 'transparent': True}
    before = _png(io['native'](sid, 'render_preview', **params), work / f'{backend}-before.png')
    first = [before.getpixel((x, 48))[3] for x in (32, 116, 192, 276)]
    io['value'](sid, 'add_keyframe', comp='Session Comp', layer='Badge', path='transform/position',
              interpolation='hold', keys=[{'time': 0, 'value': [32, 48]}, {'time': 0.5, 'value': [116, 48]}])
    after = _png(io['native'](sid, 'render_preview', **params), work / f'{backend}-after.png')
    second = [after.getpixel((x, 48))[3] for x in (32, 116, 192, 276)]
    _require(before.size == after.size == (320, 96) and first == [255, 0, 255, 0] and second == [255, 0, 0, 255],
             f'Cross-request preview did not follow the hold keyframes: {first} -> {second}')
    return {'before_alpha': first, 'after_alpha': second}


def _readback_edit(io, backend, work):
    sid, scene = _scene(io, backend, work)
    if backend == 'filmcraft':
        state = io['value'](sid, 'sequence_inspect')
        spans = [[clip['startFrame'], clip['endFrame']] for clip in state['video'][0]['items']]
        _require(state['durationFrames'] == 60 and spans == [[0, 30], [30, 60]], f'Unexpected fresh timeline: {spans}')
        delta = -(spans[0][1] - spans[0][0]) // 2
        io['value'](sid, 'command_run', id='timeline.trim',
                  params={'clip': scene['clips'][0], 'edge': 'end', 'mode': 'ripple', 'deltaFrames': delta})
        edited = io['value'](sid, 'sequence_inspect')
        _require(edited['durationFrames'] == 45, f'Readback-derived trim did not shorten the timeline: {edited["durationFrames"]}')
        return {'read_spans': spans, 'trim_delta': delta, 'duration_frames': edited['durationFrames']}
    opacity = io['value'](sid, 'get_property', comp='Session Comp', layer='Badge', path='transform/opacity')['value']
    target = opacity / 2
    io['value'](sid, 'set_property', comp='Session Comp', layer='Badge', path='transform/opacity', value=target)
    read = io['value'](sid, 'get_property', comp='Session Comp', layer='Badge', path='transform/opacity')['value']
    _require(read == target, f'Readback-derived opacity edit differs: {read} != {target}')
    return {'read_opacity': opacity, 'edited_opacity': read}


def _undo_or_selection(io, backend, work):
    sid, scene = _scene(io, backend, work)
    if backend == 'filmcraft':
        io['value'](sid, 'command_run', id='timeline.trim',
                  params={'clip': scene['clips'][0], 'edge': 'end', 'mode': 'ripple', 'deltaFrames': -15})
        io['value'](sid, 'command_run', id='timeline.select', params={'clips': [scene['clips'][1]]})
        io['value'](sid, 'command_run', id='playhead.selectedClipStart')
        state = io['value'](sid, 'sequence_inspect')
        _require(state['playhead'] == 15 * (TICKS_PER_SEC // 30),
                 f'Selection did not cue the trimmed cut: {state["playhead"]} ticks')
        return {'selected_clip': scene['clips'][1], 'playhead_ticks': state['playhead']}
    io['value'](sid, 'set_property', comp='Session Comp', layer='Badge', path='transform/opacity', value=60)
    undone = io['value'](sid, 'undo')
    read = io['value'](sid, 'get_property', comp='Session Comp', layer='Badge', path='transform/opacity')['value']
    _require(undone['steps'] == 1 and read == 100, f'Undo did not restore the opacity: {undone}, {read}')
    return {'undone_steps': undone['steps'], 'restored_opacity': read}


def _save_reopen(io, backend, work):
    sid, scene = _scene(io, backend, work)
    project = work / f'{backend}-saved.{"fcproj" if backend == "filmcraft" else "ecproj"}'
    if backend == 'filmcraft':
        io['value'](sid, 'command_run', id='timeline.trim',
                  params={'clip': scene['clips'][0], 'edge': 'end', 'mode': 'ripple', 'deltaFrames': -15})
        io['value'](sid, 'command_run', id='file.saveAs', params={'path': str(project)})
    else:
        io['value'](sid, 'add_keyframe', comp='Session Comp', layer='Badge', path='transform/position',
                  interpolation='hold', keys=[{'time': 0, 'value': [32, 48]}, {'time': 0.5, 'value': [116, 48]}])
        io['value'](sid, 'save_project', path=str(project))
    _require(project.is_file(), 'Save did not write the project file')
    io['close'](sid)
    reopened = io['open'](backend, project=project)
    if backend == 'filmcraft':
        state = io['value'](reopened, 'sequence_inspect')
        spans = [[clip['startFrame'], clip['endFrame']] for clip in state['video'][0]['items']]
        _require(state['durationFrames'] == 45 and spans == [[0, 15], [15, 45]], f'Reopened timeline differs: {spans}')
        io['value'](reopened, 'command_run', id='playhead.set', params={'frame': 20})
        rgb = _center_rgb(_png(io['native'](reopened, 'render_frame', max_side=160), work / f'{backend}-reopened.png'))
        _require(rgb[2] > 200, f'Reopened session preview differs: {rgb}')
        return {'project': str(project), 'spans': spans, 'preview_rgb': rgb}
    position = io['value'](reopened, 'get_property', comp='Session Comp', layer='Badge', path='transform/position', time=0.5)
    comp = io['value'](reopened, 'get_comp', comp='Session Comp')
    _require(position['value'][:2] == [116, 48] and len(position['keys']) == 2
             and [layer['name'] for layer in comp['layers']] == ['Badge'],
             f'Reopened composition lost its animation: {position}, {comp}')
    return {'project': str(project), 'position': position['value'], 'keyframes': len(position['keys'])}


def _closed_id(io, backend, work):
    sid = io['open'](backend)
    io['close'](sid)
    probe = 'project_inspect' if backend == 'filmcraft' else 'get_project'
    call_reply = io['request'](action='call', session_id=sid, tool=probe, arguments={})
    list_reply = io['request'](action='list', session_id=sid)
    _require(call_reply.is_error and list_reply.is_error, 'A closed session id was not rejected')
    return {'call_rejected': True, 'list_rejected': True}


def _caption_proofread(io, backend, work):
    sid, _ = _scene(io, backend, work)

    def command(name, /, **params):
        return io['value'](sid, 'command_run', id=name, params=params)

    def preview(label):
        reply = io['native'](sid, 'render_frame', max_side=320)
        return _png(reply, work / f'caption-{label}.png').convert('RGB')

    track = command('captions.newTrack', name='审校', language='zh')['track']
    for seconds in (0, 0.5):
        command('captions.add', track='C1', text='原句', seconds=seconds, durationSeconds=0.4)
    command('captions.setStyle', track=track, size=108)
    cues = command('captions.list', track=track)['tracks'][0]['captions']
    _require([c['text'] for c in cues] == ['原句', '原句'], 'Expected two occurrences of the same subtitle')
    target = cues[1]['id']
    position = command('captions.goTo', caption=target)
    _require(position['time'] == TICKS_PER_SEC // 2, 'Second subtitle did not cue to frame 15')
    before = preview('before')
    command('captions.setText', caption=target, text='复核后的字幕')
    edited = preview('edited')
    changed = ImageChops.difference(before, edited).getbbox()
    revised = command('captions.list', track=track)['tracks'][0]['captions']
    _require(changed and revised[0] == cues[0] and revised[1]['id'] == target
             and revised[1]['text'] == '复核后的字幕', 'Caption pixels or edited occurrence differ')
    command('edit.undo')
    restored = preview('undo')
    _require(command('captions.list', track=track)['tracks'][0]['captions'] == cues
             and ImageChops.difference(before, restored).getbbox() is None, 'Undo did not restore the text and frame')
    return {'frame': 15, 'edited_caption': target, 'changed_pixel_bounds': changed, 'undo_pixels_identical': True}


def _isolation(io, backend, work):
    first = io['open'](backend)
    second = io['open'](backend)
    if backend == 'filmcraft':
        io['value'](first, 'command_run', id='file.newProject', params={'name': 'Isolation A'})
        seq = io['value'](first, 'command_run', id='file.newSequence',
                          params={'name': 'Only A', 'width': 320, 'height': 180, 'fps': 30, 'video': 1, 'audio': 1})['sequence']
        blank = io['value'](second, 'project_inspect')
        _require(blank['activeSequence'] is None, f'Session B saw session A content: {blank}')
        io['value'](second, 'command_run', id='file.newProject', params={'name': 'Isolation B'})
        other = io['value'](second, 'command_run', id='file.newSequence',
                            params={'name': 'Only B', 'width': 320, 'height': 180, 'fps': 30, 'video': 1, 'audio': 1})['sequence']
        intact = io['value'](first, 'project_inspect')
        other_tree = io['value'](second, 'project_inspect')
        _require(intact['activeSequence'] == seq and intact['name'] == 'Isolation A'
                 and other_tree['activeSequence'] == other and other_tree['name'] == 'Isolation B',
                 'Active sessions leaked edits into each other')
        return {'first_project': intact['name'], 'second_project': other_tree['name']}
    io['value'](first, 'execute_command', command='comp.new', params={'name': 'Only A', 'width': 160, 'height': 96})
    blank = io['value'](second, 'get_project')
    _require(blank['items'] == [], f'Session B saw session A content: {blank}')
    io['value'](second, 'execute_command', command='comp.new', params={'name': 'Only B', 'width': 160, 'height': 96})
    a_items = io['value'](first, 'get_project')['items']
    b_items = io['value'](second, 'get_project')['items']
    _require([item['name'] for item in a_items] == ['Only A'] and [item['name'] for item in b_items] == ['Only B'],
             f'Active sessions leaked edits into each other: {a_items}, {b_items}')
    return {'first_items': ['Only A'], 'second_items': ['Only B']}


def _filmcraft_queue(io, backend, work):
    profile = work / 'queue-profile'
    sid = io['open'](backend, data_dir=profile)

    def command(sid, name, /, **params):
        return io['value'](sid, 'command_run', id=name, params=params)

    sequence = command(sid, 'file.newSequence', name='Queue', width=640, height=360, fps=24, video=1, audio=0)
    item = command(sid, 'file.import', paths=[str(work / 'red.png')])['items'][0]
    command(sid, 'timeline.place', track='V1', item=item, frame=0, duration={'frame': 1440})
    preset = 'Workbench queue test'
    command(sid, 'export.presets.save', name=preset, format='h264', width=640, height=360)
    ids = []
    for name in ('first', 'second'):
        added = command(sid, 'export.queue.add', sequences=[sequence['sequence']], path=str(work / (name + '.mp4')),
                        format='h264', start=False)
        ids.extend(added['added'])
    started = command(sid, 'export.queue.start', wait=False)
    stopped = command(sid, 'export.queue.stop')
    command(sid, 'export.queue.cancel', id=ids[0], wait=True)
    after = command(sid, 'export.queue.list')
    _require(started['running'] and started['items'][0]['status'] == 'encoding' and not stopped['running']
             and [r['status'] for r in stopped['items']] == ['encoding', 'ready']
             and [(r['id'], r['status']) for r in after['items']] == list(zip(ids, ('cancelled', 'ready'))),
             'Stopping the queue or cancelling the active item changed the wrong job')
    io['close'](sid)
    for directory in (profile, work / 'other-profile'):
        other = io['open'](backend, data_dir=directory)
        names = {p['name'] for p in command(other, 'export.presets.list')['presets']}
        _require((preset in names) == (directory == profile) and not command(other, 'export.queue.list')['items'],
                 'Persisted preset or session-local queue escaped its scope')
        io['close'](other)
    return {'cancelled': ids[0], 'ready': ids[1], 'shared_profile': str(profile)}


def _stop_queue(io, backend, work):
    import time

    sid = io['open'](backend)

    def command(name, /, **params):
        return io['value'](sid, 'execute_command', command=name, params=params)

    command('comp.new', name='Queue stop', width=1280, height=720, frameRate=24, duration=10)
    command('layer.newSolid', name='Plate', color='#224466')
    output = work / 'stopped.mp4'
    queued = command('renderQueue.add', comp='Queue stop', format='h264', output=str(output))
    started = command('renderQueue.render', wait=False)
    stopped = command('renderQueue.stop')
    _require(started['rendering'] and stopped['stopped'], 'Native queue did not accept cancellation')
    deadline = time.monotonic() + 15
    while True:
        row, = command('renderQueue.list')['items']
        if row['status'] != 'Rendering' or time.monotonic() >= deadline:
            break
        time.sleep(.05)
    _require(row['id'] == queued['id'] and row['status'] == 'UserStopped' and not row['last_output'],
             f"Cancelled render did not finish as UserStopped: {row['status']}")
    return {'item': row['id'], 'final_status': row['status'], 'file_exists': output.exists()}


def _script_error(io, backend, work):
    sid = io['open'](backend)
    reply = io['request'](action='call', session_id=sid, tool='run_script',
                          arguments={'code': "throw new Error('layout failed')"})
    version = (io.get('engines') or {}).get(backend, {}).get('version')
    parsed = parse_semver(version)
    if backend == 'effectcraft' and parsed is not None and parsed[:3] >= (0, 27, 0):
        _require(reply.is_error and 'confined' in reply.content[0].text.lower(),
                 'Expected confined headless EffectCraft to refuse run_script')
        state = io['value'](sid, 'get_project')
        _require(isinstance(state.get('items'), list), 'Session did not remain usable after run_script refusal')
        return {'confined': True, 'error': reply.content[0].text, 'continued': True}
    _require(reply.is_error and 'layout failed' in reply.content[0].text, 'Script failure arrived as MCP success')
    details = json.loads(reply.content[0].text)['error']
    success = io['value'](sid, 'run_script', code='false')
    _require(details['line'] == 1 and success['ok'] and success['result'] is False,
             'Script error lost its source location or the session could not continue')
    return {'error': details, 'continued': success['result']}


def verify(call, work_dir):
    """Run the craft_session checks for both backends, returning per-case evidence."""
    root = Path(work_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix='craft-session-', dir=root))
    Image.new('RGB', (320, 180), (255, 0, 0)).save(work / 'red.png')
    Image.new('RGB', (320, 180), (0, 0, 255)).save(work / 'blue.png')
    opened = set()
    engines = {}

    def request(**params):
        return call('craft_session', params)

    def open_session(backend, project=None, data_dir=None):
        params = {'action': 'open', 'backend': backend}
        if project is not None:
            params['project'] = str(project)
        if data_dir is not None:
            params['data_dir'] = str(data_dir)
        info = _text_json(request(**params))
        sid = info.get('session_id')
        _require(isinstance(sid, str) and sid and sid not in opened, f'open returned an invalid session id: {info}')
        opened.add(sid)
        expected = os.environ.get('OPENEDIT_' + backend.upper() + '_CLI')
        _require(info.get('backend') == backend and info.get('version') and Path(info['cli']).is_file(),
                 f'Invalid backend identity in open: {info}')
        if expected:
            _require(Path(info['cli']).resolve() == Path(expected).resolve(), f'Unexpected candidate: {info}')
        engines[backend] = {'cli': info['cli'], 'version': info['version']}
        return sid

    def close_session(sid):
        info = _text_json(request(action='close', session_id=sid))
        opened.discard(sid)
        return info

    def native(sid, tool, **arguments):
        result = request(action='call', session_id=sid, tool=tool, arguments=arguments)
        _require(not result.is_error, f'{tool} failed in session {sid}: {result.content}')
        return result

    def value(sid, tool, **arguments):
        result = native(sid, tool, **arguments)
        texts = [item.text for item in result.content if item.type == 'text']
        _require(len(texts) == 1, f'{tool} did not return a single JSON text payload')
        return json.loads(texts[0])

    io = {'request': request, 'payload': _text_json, 'open': open_session, 'close': close_session,
          'native': native, 'value': value, 'engines': engines}
    cases = (_open_list, _edit_preview, _readback_edit, _undo_or_selection, _save_reopen, _closed_id, _isolation)
    backends = {}
    for backend in ('filmcraft', 'effectcraft'):
        checks = {}
        for case in cases + ((_caption_proofread, _filmcraft_queue) if backend == 'filmcraft' else (_stop_queue, _script_error)):
            tracked = set(opened)
            name = case.__name__[1:]
            try:
                checks[name] = {'status': 'passed', **case(io, backend, work)}
            except Exception as exc:
                checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            finally:
                for sid in sorted(opened - tracked):
                    try:
                        close_session(sid)
                    except Exception as exc:
                        opened.discard(sid)
                        checks[name]['status'] = 'failed'
                        checks[name].setdefault('cleanup_errors', []).append(str(exc))
        backends[backend] = {'status': 'passed' if all(row['status'] == 'passed' for row in checks.values()) else 'failed',
                             'engine': engines.get(backend), 'cases': checks}
    errors = [f"{backend}.{name}: {row.get('error') or row.get('cleanup_errors')}"
              for backend, suite in backends.items() for name, row in suite['cases'].items()
              if row['status'] == 'failed']
    report = {'status': 'failed' if errors else 'passed', 'work_dir': str(work), 'backends': backends}
    if errors:
        report['error'] = '\n'.join(errors)
    return report
