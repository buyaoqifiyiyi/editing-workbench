"""FilmCraft 0.21.0 export queue live regression through the public stdio MCP.

Every FilmCraft call goes through ``run('filmcraft', calls, project=..., data_dir=...)`` with
an explicit isolated headless profile directory, so neither the render queue nor user export
presets ever touch the production data directory. Exercises ``export.queue.*`` plus the
feasible ``export.formats`` / ``export.resolve`` / ``export.quick`` / ``file.exportMedia`` and
the full ``export.presets.*`` lifecycle (including export/import). Each produced video is
fully decoded with ``-xerror``, its decoded frame count is counted with ``ffprobe
-count_frames``, and its first-frame pixels are checked against the Program frame.
"""
from pathlib import Path
import tempfile

from PIL import Image

import runtime_core as core
from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require


WIDTH, HEIGHT, FPS, FRAMES = 160, 96, 30, 30


def _strict_video(path, frames):
    """Probe, fully decode, count decoded frames, and check first-frame center pixels."""
    path = Path(path)
    _require(path.is_file(), f'Export did not produce a file: {path}')
    info = core.probe(path)
    _require(info['video_codec'] and info['width'] == WIDTH and info['height'] == HEIGHT,
             f'Wrong exported video geometry/codec: {info}')
    core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
              '-i', str(path), '-map', '0:v:0', '-f', 'null', '-'])
    counted = core.run([core.tool('ffprobe'), '-v', 'error', '-count_frames', '-select_streams', 'v:0',
                        '-show_entries', 'stream=nb_read_frames', '-of', 'default=nw=1:nk=1', str(path)])
    decoded = int(counted.stdout.strip())
    _require(decoded == frames, f'Decoded frame count {decoded} != expected {frames}')
    frame = path.with_suffix('.first.png')
    core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
              '-i', str(path), '-frames:v', '1', str(frame)])
    with Image.open(frame).convert('RGB') as image:
        rgb = image.getpixel((WIDTH // 2, HEIGHT // 2))
    _require(rgb[0] > 180 and rgb[1] < 80 and rgb[2] < 80,
             f'Exported first frame center is not the red plate: {rgb}')
    return {'path': str(path), 'sha256': sha256(path), 'strict_decode': 'passed',
            'codec': info['video_codec'], 'frames': frames, 'decoded_frames': decoded,
            'bytes': path.stat().st_size, 'first_frame_png': str(frame), 'center_rgb': list(rgb)}


def verify(run, root):
    """Run via run(backend, calls, project=None, data_dir=...); return per-command evidence."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='fc-export-queue-'))
    data_dir = work / 'filmcraft-data'
    data_dir.mkdir()
    red = work / 'red.png'
    Image.new('RGB', (WIDTH, HEIGHT), (220, 40, 40)).save(red)
    project = work / 'queue.fcproj'
    checks = {}

    def job(calls, proj=None):
        results = run('filmcraft', calls, project=str(proj) if proj is not None else None,
                      data_dir=str(data_dir))
        _require(isinstance(results, list) and len(results) == len(calls),
                 'Native runner must return one ordered result per call')
        return results

    def check(name, action, *dependencies):
        blocked = [key for key in dependencies if checks[key]['status'] != 'passed']
        if blocked:
            checks[name] = {'status': 'blocked', 'blocked_by': blocked}
            return None
        try:
            evidence = action()
        except Exception as exc:
            checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            return None
        checks[name] = {'status': 'passed', **evidence}
        return evidence

    built = job([
        _command('file.newProject', name='FC export queue regression'),
        _command('file.newSequence', name='Q', width=WIDTH, height=HEIGHT, fps=FPS, video=1, audio=0),
        _call('media_import', paths=[str(red)]),
        {**_command('timeline.place', item=None, track='V1', frame=0, duration={'frame': FRAMES}),
         'bindings': [{'from': [3, 'items', 0], 'to': ['params', 'item']}]},
        _command('file.saveAs', path=str(project)),
    ])
    sequence = built[1]['sequence']
    _require(built[2]['items'] and project.is_file(), 'Project build failed')

    def formats():
        rows, = job([_command('export.formats')])
        by_id = {row['id']: row for row in rows}
        _require({'h264', 'png', 'prores'} <= set(by_id) and by_id['h264']['available'],
                 f'Format catalog incomplete: {sorted(by_id)}')
        return {'available': sorted(k for k, v in by_id.items() if v['available']),
                'declared': sorted(by_id)}

    def queue_lifecycle():
        out = work / 'queued.mp4'
        added, listed, started, done, retried, cleared, empty = job([
            _command('export.queue.add', path=str(out), format='h264', sequences=[sequence],
                     start=False, wait=False),
            _command('export.queue.list'),
            _command('export.queue.start', wait=True),
            _command('export.queue.list'),
            _command('export.queue.retry', id=1, start=True, wait=True),
            _command('export.queue.clear', all=True),
            _command('export.queue.list'),
        ], project)
        item = added['items'][0]
        _require(added['added'] == [item['id']] and item['status'] == 'ready',
                 f'Queue add did not register a ready item: {added}')
        _require(listed['items'][0]['status'] == 'ready' and not listed['running'],
                 'Queue list lost the ready item')
        finished = started['items'][0]
        _require(finished['status'] == 'done' and finished['progress'] == 1.0
                 and finished['result']['frames'] == FRAMES,
                 f'Queue start did not finish the item: {started}')
        _require(done['items'][0]['status'] == 'done', 'Done status not readable after start')
        _require(retried['items'][0]['status'] == 'done', 'Retry did not re-render to done')
        _require(cleared['items'] == [] and empty['items'] == [] and not empty['running'],
                 'Clear did not empty the queue')
        evidence = _strict_video(out, FRAMES)
        evidence.update({'item_id': item['id'], 'render_fps': finished['result']['render_fps'],
                         'statuses': [item['status'], finished['status'], retried['items'][0]['status']]})
        return evidence

    def queue_management():
        first, second = work / 'mgmt-a.mp4', work / 'mgmt-b.mp4'
        added1, added2, listed, moved, order, cancelled, after_cancel, removed, after_remove, stopped = job([
            _command('export.queue.add', path=str(first), format='h264', sequences=[sequence], start=False),
            _command('export.queue.add', path=str(second), format='h264', sequences=[sequence], start=False),
            _command('export.queue.list'),
            _command('export.queue.move', id=2, to=0),
            _command('export.queue.list'),
            _command('export.queue.cancel', id=1),
            _command('export.queue.list'),
            _command('export.queue.remove', id=2),
            _command('export.queue.list'),
            _command('export.queue.stop'),
        ], project)
        ids = [row['id'] for row in listed['items']]
        _require(added1['added'] == [1] and added2['added'] == [2] and len(ids) == 2,
                 f'Two adds did not yield two items: {listed}')
        moved_ids = [row['id'] for row in order['items']]
        _require(moved_ids[0] == 2 and moved_ids != ids,
                 f'Move did not reorder the queue: {ids} -> {moved_ids}')
        cancel_status = next(row['status'] for row in after_cancel['items'] if row['id'] == 1)
        _require(cancel_status == 'cancelled', f'Cancel did not mark item cancelled: {cancel_status}')
        remaining = [row['id'] for row in after_remove['items']]
        _require(2 not in remaining, f'Remove did not delete item 2: {after_remove}')
        _require(not stopped['running'], 'Stop left the queue running')
        return {'added_ids': ids, 'moved_ids': moved_ids, 'cancel_status': cancel_status,
                'remaining_after_remove': remaining, 'running_after_stop': stopped['running']}

    def queue_cancel_retry():
        out = work / 'cancel-retry.mp4'
        added, cancelled, listed, retried, done = job([
            _command('export.queue.add', path=str(out), format='h264', sequences=[sequence], start=False),
            _command('export.queue.cancel', id=1),
            _command('export.queue.list'),
            _command('export.queue.retry', id=1, start=True, wait=True),
            _command('export.queue.list'),
        ], project)
        _require(cancelled['items'][0]['status'] == 'cancelled'
                 and listed['items'][0]['status'] == 'cancelled',
                 f'Cancel did not persist cancelled status: {cancelled}')
        revived = retried['items'][0]
        _require(revived['status'] == 'done' and revived['result']['frames'] == FRAMES
                 and done['items'][0]['status'] == 'done',
                 f'Retry after cancel did not render to done: {retried}')
        evidence = _strict_video(out, FRAMES)
        evidence['cancel_then_retry'] = ['cancelled', 'done']
        return evidence

    def resolve():
        resolved, = job([_command('export.resolve', format='h264', path=str(work / 'resolved.mp4'))], project)
        _require(resolved['frames'] == FRAMES and resolved['output']['width'] == WIDTH
                 and resolved['output']['height'] == HEIGHT and resolved['range']['seconds'] == 1.0,
                 f'Resolve did not preview the sequence settings: {resolved}')
        return {'frames': resolved['frames'], 'output': resolved['output'],
                'range_seconds': resolved['range']['seconds'], 'target_kbps': resolved['output']['targetKbps']}

    def quick():
        out = work / 'quick.mp4'
        result, = job([_command('export.quick', path=str(out), format='h264', wait=True)], project)
        _require(result['path'] == str(out) and not result['warnings'],
                 f'Quick export returned warnings or wrong path: {result}')
        evidence = _strict_video(out, FRAMES)
        evidence['preset'] = result['preset']
        return evidence

    def direct_export():
        out = work / 'direct.mp4'
        result, = job([_command('file.exportMedia', path=str(out), format='h264', wait=True)], project)
        _require(result['result']['frames'] == FRAMES and not result['offlineMedia'],
                 f'Direct export not online/complete: {result}')
        evidence = _strict_video(out, FRAMES)
        preview, = job([_call('render_frame', seconds=0, max_side=0)], project)
        payload = extract_png_bytes(preview)
        _require(payload is not None, 'render_frame returned no inline PNG')
        preview_path = work / 'program-frame.png'
        preview_path.write_bytes(payload)
        with Image.open(preview_path).convert('RGB') as image:
            center = image.getpixel((WIDTH // 2, HEIGHT // 2))
        _require(center[0] > 180 and center[1] < 80 and center[2] < 80,
                 f'Program frame center differs from red plate: {center}')
        evidence['program_frame_png'] = str(preview_path)
        evidence['program_center_rgb'] = list(center)
        return evidence

    def presets_readonly():
        listed, = job([_command('export.presets.list')], project)
        names = [row['name'] for row in listed['presets']]
        _require(listed['default'] in names and any(row['builtin'] for row in listed['presets']),
                 f'Built-in preset catalog missing: {listed}')
        got, = job([_command('export.presets.get', name=listed['default'])], project)
        _require(got['builtin'] and got['name'] == listed['default'], 'Preset get differs from list')
        return {'default': listed['default'], 'count': len(names), 'builtin_read': got['name']}

    def presets_lifecycle():
        name = 'v29-isolated-probe'
        export_path = work / 'presets-export.json'
        saved, got, favorited, got_fav, exported, deleted, imported, got_imported, favorites = job([
            _command('export.presets.save', name=name, format='h264', width=WIDTH, height=HEIGHT),
            _command('export.presets.get', name=name),
            _command('export.presets.favorite', name=name, favorite=True),
            _command('export.presets.get', name=name),
            _command('export.presets.export', path=str(export_path), names=[name]),
            _command('export.presets.delete', name=name),
            _command('export.presets.import', path=str(export_path)),
            _command('export.presets.get', name=name),
            _command('export.presets.list', favorites=True),
        ], project)
        _require(saved['name'] == name and got['name'] == name and not got['builtin']
                 and got['frameSize'] == [WIDTH, HEIGHT], f'Preset save/get differ: {got}')
        _require(favorited['favorite'] is True and got_fav['favorite'] is True,
                 f'Favorite not asserted true: {favorited} / {got_fav}')
        _require(exported['presets'] == 1 and export_path.is_file()
                 and name in export_path.read_text(encoding='utf-8'),
                 f'Preset export did not write the named preset: {exported}')
        _require(deleted['deleted'] == name, 'Preset delete failed')
        _require(imported['imported'] == [name] and got_imported['name'] == name
                 and got_imported['frameSize'] == [WIDTH, HEIGHT],
                 f'Preset import did not restore the preset: {imported} / {got_imported}')
        favorite_names = [row['name'] for row in favorites['presets']]
        _require(name not in favorite_names,
                 f'Imported preset unexpectedly retained favorite: {favorite_names}')
        store = data_dir / 'export-presets.json'
        _require(store.is_file(), 'Isolated profile store was not created')
        return {'preset': name, 'frame_size': got['frameSize'], 'favorite_asserted': True,
                'exported_count': exported['presets'], 'imported': imported['imported'],
                'export_file': str(export_path), 'isolated_data_dir': str(data_dir),
                'store_sha256': sha256(store)}

    check('export.formats', formats)
    check('export.queue.lifecycle', queue_lifecycle)
    check('export.queue.management', queue_management)
    check('export.queue.cancel_retry', queue_cancel_retry)
    check('export.resolve', resolve)
    check('export.quick', quick, 'export.formats')
    check('file.exportMedia', direct_export, 'export.formats')
    check('export.presets.readonly', presets_readonly)
    check('export.presets.lifecycle', presets_lifecycle)

    passed = all(row['status'] == 'passed' for row in checks.values())
    return {'status': 'passed' if passed else 'failed', 'backend': 'filmcraft',
            'work_dir': str(work), 'project': str(project),
            'sequence': sequence, 'data_dir': str(data_dir), 'checks': checks}
