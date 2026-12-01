"""Behavior checks for the headless FilmCraft MCP tools, independent of transport."""
from io import BytesIO
from pathlib import Path
import tempfile

from PIL import Image, ImageChops
from openedit_engine.software_detection import parse_semver

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC


GUI_TOOLS = {
    'ui_click': 'Requires a live window and its interactive elements.',
    'ui_control': 'Requires the live desktop control channel.',
    'ui_drag': 'Requires live widget coordinates and pointer events.',
    'ui_elements': 'Returns the live window widget tree.',
    'ui_inspect': 'Reads workspace, panels and playback state from the live window.',
    'ui_key': 'Dispatches keystrokes to a live window.',
    'ui_screenshot': 'Captures a live window or panel. Headless Program pixels are tested separately.',
    'ui_type': 'Types into a focused field in a live window.',
}


def _call(tool, **arguments):
    return {'tool': tool, 'arguments': arguments}


def _step(command_id, **params):
    return {'id': command_id, 'params': params}


def _command(command_id, **params):
    return _call('command_run', **_step(command_id, **params))


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _batch_result(batch, count):
    rows = batch['results']
    _require(batch['completed'] == count and batch['failed'] == 0 and len(rows) == count
             and all(row['ok'] for row in rows), f'Native batch did not complete all {count} commands: {batch}')
    return [row['result'] for row in rows]


def _check_png(result, path, channel):
    payload = extract_png_bytes(result)
    _require(payload is not None, 'Native renderer did not return inline PNG data')
    with Image.open(BytesIO(payload)) as image:
        _require(image.format == 'PNG' and image.size == (160, 90), 'Unexpected PNG format or scaled dimensions')
        pixels = image.convert('RGB')
        rgb = pixels.getpixel((80, 45))
        _require(rgb[channel] > 200 and max(v for i, v in enumerate(rgb) if i != channel) < 50,
                 f'Wrong plate at frame center: {rgb}')
    path.write_bytes(payload)
    return list(rgb), pixels


def verify(run, work_dir, *, version=None):
    """Run the FilmCraft checks via run(backend, calls, project=None), returning per-tool evidence."""
    root = Path(work_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='filmcraft-native-'))
    red = work / 'red.png'
    blue = work / 'blue.png'
    blank = work / 'base.fcproj'
    with_media = work / 'with-media.fcproj'
    before = work / 'before-edit.fcproj'
    after = work / 'after-edit.fcproj'
    marker = '原生回归切点'
    checks = {}

    def job(calls, project=None):
        results = run('filmcraft', calls, project=str(project) if project is not None else None)
        _require(isinstance(results, list) and len(results) == len(calls),
                 'Native runner must return one ordered result per call')
        return results

    def check(name, action, *dependencies):
        blocked_by = [key for key in dependencies if checks[key]['status'] != 'passed']
        if blocked_by:
            checks[name] = {'status': 'blocked', 'blocked_by': blocked_by}
            return None
        try:
            evidence = action()
        except Exception as exc:
            checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            return None
        checks[name] = {'status': 'passed', **evidence}
        return evidence

    def create_project():
        new, seq, _ = job([
            _command('file.newProject', name='FilmCraft native regression'),
            _command('file.newSequence', name='Native cut', width=320, height=180, fps=30, video=1, audio=1),
            _command('file.saveAs', path=str(blank)),
        ])
        _require(new['name'] == 'FilmCraft native regression' and blank.is_file(), 'Native project creation/save failed')
        return {'sequence_id': seq['sequence'], 'project': str(blank)}

    def command_filter():
        command_id = 'captions.setStyle'
        query = _call('command_list', filter=command_id, enabled_only=True)
        all_rows, disabled, _, enabled = job([
            _call('command_list', filter=command_id), query,
            _command('captions.newTrack', format='Subtitle', name='字幕'), query,
        ], blank)
        _require([(row['id'], row['enabled']) for row in all_rows] == [(command_id, False)] and disabled == []
                 and [(row['id'], row['enabled']) for row in enabled] == [(command_id, True)],
                 'The filtered command list did not react to a caption track added in the same session')
        return {'became_enabled': command_id}

    def import_media():
        Image.new('RGB', (320, 180), (255, 0, 0)).save(red)
        Image.new('RGB', (320, 180), (0, 0, 255)).save(blue)
        imported, _ = job([
            _call('media_import', paths=[str(red), str(blue)]),
            _command('file.saveAs', path=str(with_media)),
        ], blank)
        item_ids = imported['items']
        _require(not imported['errors'] and len(item_ids) == len(set(item_ids)) == 2 and with_media.is_file(),
                 f'Native import did not save both stills: {imported}')
        return {'item_ids': item_ids, 'project': str(with_media)}

    def inspect_project():
        tree, = job([_call('project_inspect')], with_media)
        items = {item.get('item'): item for item in tree['root']['children']}
        names = [items[item_id]['name'] for item_id in imported['item_ids']]
        _require(tree['activeSequence'] == created['sequence_id'] and names == [red.name, blue.name],
                 'The reopened project tree lost its sequence or imported media')
        return {'sequence_id': tree['activeSequence'], 'media_names': names}

    def inspect_document():
        doc, = job([_call('doc_inspect')], with_media)
        tree, seq = doc['project'], doc['sequence']
        _require(tree['activeSequence'] == seq['id'] == created['sequence_id'] and seq['name'] == 'Native cut'
                 and seq['settings']['frame_rate'] == {'num': 30, 'den': 1},
                 'Combined document inspection disagrees with the saved sequence')
        return {'sequence_id': seq['id'], 'sequence_name': seq['name']}

    def place_and_trim():
        placed, = job([_call('command_batch', steps=[
            _step('timeline.place', item=imported['item_ids'][0], track='V1', frame=0, duration={'frame': 30}),
            _step('timeline.place', item=imported['item_ids'][1], track='V1', frame=30, duration={'frame': 30}),
            _step('file.saveAs', path=str(before)),
        ])], with_media)
        first, second, _ = _batch_result(placed, 3)
        clip_ids = [first['clips'][0], second['clips'][0]]
        prior_hash = sha256(before)
        edited, = job([_call('command_batch', steps=[
            _step('timeline.trim', clip=clip_ids[0], edge='end', mode='ripple', deltaFrames=-15),
            _step('markers.add', frame=15, name=marker),
            _step('file.saveAs', path=str(after)),
        ])], before)
        trim, mark, _ = _batch_result(edited, 3)
        _require(trim['delta'] == -TICKS_PER_SEC // 2 and after.is_file() and sha256(before) == prior_hash,
                 'Batch trim or versioned save did not preserve the expected edit/source')
        return {'clip_ids': clip_ids, 'marker_id': mark['marker'], 'trim_ticks': trim['delta'],
                'original_project': str(before), 'saved_project': str(after)}

    def reopen_cut():
        original, = job([_call('sequence_inspect')], before)
        edited, = job([_call('sequence_inspect')], after)
        original_spans = [[clip['startFrame'], clip['endFrame']] for clip in original['video'][0]['items']]
        clips = edited['video'][0]['items']
        spans = [[clip['startFrame'], clip['endFrame']] for clip in clips]
        _require(original['durationFrames'] == 60 and original_spans == [[0, 30], [30, 60]]
                 and edited['durationFrames'] == 45 and spans == [[0, 15], [15, 45]]
                 and [clip['clip'] for clip in clips] == trim['clip_ids'],
                 f'Reopened ripple trim has incorrect spans: {original_spans} -> {spans}')
        _require(any(row['id'] == trim['marker_id'] and row['name'] == marker and row['start'] == TICKS_PER_SEC // 2
                     for row in edited['markers']), 'The saved revision lost the marker at the revised cut')
        return {'before_spans': original_spans, 'after_spans': spans, 'duration_frames': edited['durationFrames'],
                'marker': marker}

    def navigate_cut():
        # The saved sequence has two clips at frames [0, 15) and [15, 45).
        moves = [('set', {'frame': 9}, 9), ('start', {}, 0), ('stepForward', {}, 1),
                 ('stepForward5', {}, 6), ('stepBack', {}, 5), ('stepBack5', {}, 0),
                 ('step', {'frames': 8}, 8), ('nextEdit', {}, 15), ('nextEditAnyTrack', {}, 45),
                 ('prevEdit', {}, 15), ('prevEditAnyTrack', {}, 0), ('end', {}, 45),
                 ('selectedClipStart', {}, 15), ('selectedClipEnd', {}, 44)]
        steps = [_command('timeline.select', clips=trim['clip_ids'][1:])]
        for move, args, _ in moves:
            steps.extend((_command('playhead.' + move, **args), _call('sequence_inspect')))
        states = job(steps, after)[2::2]
        for (move, _, frame), state in zip(moves, states):
            _require(state['playhead'] == frame * (TICKS_PER_SEC // 30),
                     f'playhead.{move} did not land on frame {frame}: {state["playhead"]} ticks')
        _, previous, _, current = job([_command('playhead.set', frame=14), _call('render_frame', max_side=160),
                                       _command('playhead.nextEdit'), _call('render_frame', max_side=160)], after)
        prev_rgb, _ = _check_png(previous, work / 'playhead-before-cut.png', 0)
        next_rgb, _ = _check_png(current, work / 'playhead-at-cut.png', 2)
        return {'fps': 30, 'frames': {move: frame for move, _, frame in moves},
                'cut_preview_rgb': [prev_rgb, next_rgb]}

    def render_cut(tool):
        call = _call(tool, seconds=0.75, max_side=160)
        original, = job([call], before)
        edited, = job([call], after)
        original_path, edited_path = work / f'{tool}-before.png', work / f'{tool}-after.png'
        original_rgb, _ = _check_png(original, original_path, 0)
        edited_rgb, pixels = _check_png(edited, edited_path, 2)
        if tool == 'render_preview' and checks['render_frame']['status'] == 'passed':
            with Image.open(work / 'render_frame-after.png') as frame:
                _require(ImageChops.difference(pixels, frame.convert('RGB')).getbbox() is None,
                         'Headless preview pixels differ from render_frame at the same time and scale')
        evidence = {'seconds': 0.75, 'size': [160, 90], 'before_rgb': original_rgb, 'after_rgb': edited_rgb,
                    'before_png': str(original_path), 'after_png': str(edited_path)}
        if tool == 'render_preview':
            scopes = ['waveform', 'parade', 'histogram', 'vectorscopeYuv', 'vectorscopeHls']
            read = _command('scopes.read', seconds=0.75, scopes=scopes, columns=4, bins=False)
            for path, rgb in ((before, original_rgb), (after, edited_rgb)):
                sample, = job([read], path)
                peaks = sample['histogram']['peakBin']
                _require([peaks[c] for c in 'rgb'] == rgb, 'Scope histogram differs from the preview pixel')
                for scope in ('waveform', 'parade'):
                    for channel, value in zip('RGB', rgb):
                        trace = sample[scope]['traces'][channel]
                        _require(len(trace) == 4 and all(abs(v['mean'] - value * 100 / 255) < 1 for v in trace),
                                 f'{scope} {channel} differs from the uniform plate')
                _require(all(sample[s]['peaks'] and sample[s]['samples'] == sample['histogram']['samples']
                             for s in ('vectorscopeYuv', 'vectorscopeHls')), 'Missing vectorscope samples')
            evidence['scopes'] = scopes
        return evidence

    def slip_preview():
        clip = trim['clip_ids'][0]
        sequence = _call('sequence_inspect')
        original, prediction, unchanged, _, committed = job([
            sequence, _command('timeline.slipPreview', clip=clip, deltaFrames=2), sequence,
            _command('timeline.slip', clip=clip, deltaFrames=2), sequence,
        ], before)
        _require(unchanged == original, 'Slip preview modified the sequence')
        projected = prediction['clips'][0]
        actual = committed['video'][0]['items'][0]
        _require(actual['clip'] == projected['clip'] == clip and prediction['offsetFrames'] == 2
                 and all(actual[key] == projected[key] for key in ('sourceIn', 'sourceOut'))
                 and actual['sourceIn'] == 2 * TICKS_PER_SEC // 30 and actual['startFrame'] == 0,
                 'Committed slip differs from the preview or displaced the cut')
        return {'clip': clip, 'offset_frames': 2, 'source_in': actual['sourceIn']}

    def script_cue():
        current = before

        def save_step(name, command):
            nonlocal current
            output = work / f'script-{name}.fcproj'
            result, _ = job([command, _command('file.saveAs', path=str(output))], current)
            current = output
            return result

        text = ['穿过站台', '列车进站']
        script = save_step('text', _command('script.importText', name='分镜对白', text='\n'.join(text)))['item']
        inspected, = job([_command('script.inspect', item=script)], current)
        lines = inspected['document']['lines']
        _require([line['text'] for line in lines] == text, 'Script text changed after reopening')
        slate = save_step('slate', _command('script.addSlate', item=script, name='第二场'))['slate']
        source = imported['item_ids'][0]
        take = save_step('take', _command('script.addTake', item=script, slate=slate, source=source,
                                          startLine=lines[0]['id'], endLine=lines[1]['id']))['take']
        point = TICKS_PER_SEC // 2
        mark = save_step('mark', _command('script.addMark', item=script, take=take, line=lines[1]['id'],
                                          sourceTime=point))['mark']
        restored, cue = job([_command('script.inspect', item=script),
                             _command('script.cueMark', item=script, take=take, mark=mark)], current)
        saved = restored['document']['slates'][0]['takes'][0]
        _require(saved['source'] == cue['item'] == source and saved['id'] == take
                 and any(m['id'] == mark and m['line'] == lines[1]['id'] and m['source_time'] == point
                         for m in saved['marks']) and abs(cue['time'] - point) <= TICKS_PER_SEC // 24,
                 'Saved script mark did not cue its bound source frame')
        return {'project': str(current), 'item': script, 'take': take, 'lines': text,
                'mark': mark, 'source_ticks': cue['time']}

    def relink_marked_source():
        source = imported['item_ids'][0]
        params = {'item': source, 'path': str(blue), 'force': True, 'relinkOthers': False}
        try:
            job([_command('media.relink', **params)], script['project'])
        except RuntimeError as exc:
            _require('confirmScriptSameFootage' in str(exc), f'Unexpected relink refusal: {exc}')
        else:
            raise AssertionError('A different plate replaced a marked script source without review')
        # Both plates were generated by this fixture. Exercise the explicit review branch on its own copy.
        saved = work / 'reviewed-relink.fcproj'
        changed, _ = job([_command('media.relink', **params, confirmScriptSameFootage=True),
                          _command('file.saveAs', path=str(saved))], script['project'])
        _, source_state, cue, image = job([
            _command('source.open', item=source, focus=False), _command('source.inspect'),
            _command('script.cueMark', item=script['item'], take=script['take'], mark=script['mark']),
            _call('render_frame', seconds=0.25, max_side=160),
        ], saved)
        _require(changed['relinked'] == [{'item': source, 'path': str(blue)}]
                 and source_state['item'] == cue['item'] == source and cue['time'] == script['source_ticks'],
                 'Reopened source or script cue changed after reviewed relink')
        preview = work / 'reviewed-relink.png'
        _check_png(image, preview, 2)
        return {'project': str(saved), 'preview': str(preview), 'script_mark': script['mark'],
                'explicit_review_required': True, 'cued_source': source, 'source_ticks': cue['time']}

    def graphic_multi_edit():
        seed = work / 'graphics-seed.fcproj'
        saved = work / 'graphics-edited.fcproj'
        first, second, _ = job([
            _command('graphics.newText', text='Alpha', size=60, track=0, newClip=True, time=0),
            _command('graphics.newText', text='Beta', size=78, track=0, newClip=True, time=6 * TICKS_PER_SEC),
            _command('file.saveAs', path=str(seed)),
        ], blank)
        clips = [first['clip'], second['clip']]
        inspect = [_command('graphics.list', clip=clip) for clip in clips]
        edit = _command('graphics.set', clips=clips, layer=0, props={'size': 34})
        original = job(inspect, seed)
        _, a, b, _, u, v = job([edit, *inspect, _command('edit.undo'), *inspect], seed)
        _require([u, v] == original and all(new['layers'][0]['localBounds'] != old['layers'][0]['localBounds']
                 for old, new in zip(original, (a, b))), 'One undo did not restore both original text layers')
        job([edit, _command('file.saveAs', path=str(saved))], seed)
        _require(job(inspect, saved) == [a, b], 'Multi-clip text edit changed after reopening')
        return {'project': str(saved), 'clips': clips, 'size': 34, 'single_undo': True}

    created = check('command_run', create_project)
    check('command_list', command_filter, 'command_run')
    imported = check('media_import', import_media, 'command_run')
    check('project_inspect', inspect_project, 'media_import')
    check('doc_inspect', inspect_document, 'media_import')
    trim = check('command_batch', place_and_trim, 'media_import')
    from filmcraft_caption_cases import verify as verify_captions
    check('captions.editing', lambda: verify_captions(job, work, before), 'command_batch')
    check('sequence_inspect', reopen_cut, 'command_batch')
    check('playhead.navigation', navigate_cut, 'command_batch')
    check('render_frame', lambda: render_cut('render_frame'), 'command_batch')
    check('render_preview', lambda: render_cut('render_preview'), 'command_batch')
    parsed = parse_semver(version)
    legacy = parsed is not None and parsed[:3] < (0, 21, 0)
    if not legacy:
        from filmcraft_bin_cases import verify as verify_bins
        from filmcraft_script_cases import verify as verify_script_edits
        check('project.bins', lambda: verify_bins(job, work, with_media, imported['item_ids']), 'media_import')
        check('script.editing', lambda: verify_script_edits(job, work, with_media, imported['item_ids']), 'media_import')
        check('timeline.slipPreview', slip_preview, 'command_batch')
        script = check('script.cueMark', script_cue, 'command_batch')
        check('media.relink', relink_marked_source, 'script.cueMark')
        check('graphics.set', graphic_multi_edit, 'command_run')

    failed = any(row['status'] != 'passed' for row in checks.values())
    if legacy:
        for name in ('timeline.slipPreview', 'script.cueMark', 'script.editing', 'media.relink', 'graphics.set'):
            checks[name] = {'status': 'skipped', 'reason': 'Introduced in FilmCraft 0.21.0'}
    checks.update({name: {'status': 'skipped', 'reason': reason} for name, reason in GUI_TOOLS.items()})
    return {'status': 'failed' if failed else 'passed', 'backend': 'filmcraft', 'work_dir': str(work), 'tools': checks}
