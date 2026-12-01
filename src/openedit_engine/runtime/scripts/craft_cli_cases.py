"""Real CLI regression cases invoked through the workbench's public MCP jobs."""

import json
import os
from pathlib import Path
import re
from struct import unpack_from
from tempfile import mkdtemp
from zipfile import ZipFile

from PIL import Image, ImageDraw

import file_hash
import runtime_core as core


def _require(condition, message):
    if not condition:
        raise AssertionError(message)


def _call(job, backend, action='discover', args=None, project=None):
    params = {'backend': backend, 'action': action}
    if args:
        params['args'] = [str(arg) for arg in args]
    if project is not None:
        params['project'] = str(project)
    report = job('craft-cli', params)
    _require(isinstance(report, dict) and report.get('status') == 'passed'
             and report.get('backend') == backend and report.get('action') == action,
             f'Unexpected {backend}/{action} receipt: {report}')
    return report


def _commands(job, backend, root, commands, *, project=None, save_as=None):
    script = root / f'{backend}-{len(list(root.glob(f"{backend}-*.json")))}.json'
    core.write_json(script, [{'id': command, 'params': params} for command, params in commands])
    args = {'commands': str(script)}
    if project is not None:
        args['project'] = str(project)
    if save_as is not None:
        args['save_as'] = str(save_as)
    report = job(f'{backend}-exec', args)
    _require(report.get('status') == 'passed', f'{backend} fixture preparation failed: {report}')
    return [row['result'] for row in report['results']]


def _receipt(report, path):
    digest = file_hash.sha256(path)
    _require(report.get('strict_decode') == 'passed' and Path(report['output']) == path
             and report['sha256'] == digest and report['bytes'] == path.stat().st_size > 0,
             f'Strict decode or artifact receipt mismatch for {path}')
    return {'path': str(path), 'sha256': digest, 'bytes': report['bytes'], 'strict_decode': 'passed'}


def _video_streams(path):
    result = core.run([core.tool('ffprobe'), '-v', 'error', '-count_frames', '-show_entries',
                       'stream=codec_type,codec_name,profile,pix_fmt,nb_read_frames,width,height',
                       '-of', 'json', str(path)])
    return json.loads(result.stdout)['streams']


def _first_frame(source, target, mode):
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(source), '-frames:v', '1',
              '-pix_fmt', mode, '-threads:v', '1', str(target)])


def _discover(job, backend, expected):
    report = _call(job, backend)
    _require(set(report['actions']) == set(expected) and report['version'].startswith(f'{backend}-cli '),
             f'{backend} CLI discovery contract differs: {report}')
    pinned = os.environ.get(f'OPENEDIT_{backend.upper()}_CLI')
    if pinned:
        _require(Path(pinned).resolve() == Path(report['cli']).resolve(),
                 f'{backend} used {report["cli"]}; candidate was {pinned}')
    return {'cli': report['cli'], 'version': report['version'], 'actions': report['actions']}


def _filmcraft(job, root):
    media = root / '彩色片段 source.mp4'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error',
              '-f', 'lavfi', '-i', 'color=red:s=160x96:r=24:d=1',
              '-f', 'lavfi', '-i', 'color=blue:s=160x96:r=24:d=1',
              '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=2',
              '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]', '-map', '[v]', '-map', '2:a',
              '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(media)])
    probe = _call(job, 'filmcraft', 'probe', [media])['result']
    v = probe['video']
    _require(probe['name'] == media.name and (v['width'], v['height'], v['frame_rate']) == (
        160, 96, {'num': 24, 'den': 1}) and probe['audio_streams'][0]['sample_rate'] == 48000,
        f'FilmCraft native probe differs from the generated video and audio: {probe}')
    bench = _call(job, 'filmcraft', 'bench-decode', [media, '--frames', '5'])
    _require(bench['benchmark_stream'] == 'stdout' and '5 frames' in bench['result'] and '80x48' in bench['result'],
             f'FilmCraft did not report five decoded frames on stdout: {bench}')
    return media, probe, bench


def _filmcraft_image_sequence(job, root):
    sequence = root / 'frames'
    sequence.mkdir()
    for index in (0, 2, 3):
        Image.new('RGB', (32, 24), (40 + index * 45, 60, 90)).save(sequence / f'still_{index:04d}.png')
    first = sequence / 'still_0000.png'
    result = _call(job, 'filmcraft', 'probe', [first, '--image-sequence'])['result']
    scan = result['imageSequence']
    _require(result['kind'] == 'ImageSequence' and scan['missing'] == [1]
             and (scan['firstNumber'], scan['lastNumber'], scan['frames']) == (0, 3, 4)
             and Path(scan['first']) == first and (result['video']['width'], result['video']['height']) == (32, 24),
             f'FilmCraft did not report image sequence number 1 missing: {result}')
    return {'kind': result['kind'], 'image_sequence': scan}


def _filmcraft_project(job, root, media):
    base = root / 'initial.fcproj'
    project = root / '剪辑 工程.fcproj'
    _, _, imported = _commands(job, 'filmcraft', root, [
        ('file.newProject', {'name': 'Native CLI export'}),
        ('file.newSequence', {'name': 'Red then blue', 'width': 160, 'height': 96, 'fps': 24, 'video': 1, 'audio': 1}),
        ('file.import', {'paths': [str(media)]}),
    ], save_as=base)
    _require(len(imported['items']) == 1 and not imported['errors'], f'FilmCraft fixture import failed: {imported}')
    _commands(job, 'filmcraft', root, [('timeline.place', {
        'item': imported['items'][0], 'track': 'V1', 'frame': 0, 'duration': {'frame': 48},
    })], project=base, save_as=project)
    return project, imported['items'][0]


def _filmcraft_export(job, root, project):
    project_hash = file_hash.sha256(project)
    presets = _call(job, 'filmcraft', 'export', ['--list-presets', 'Adaptive High Bitrate'])['result']
    matching = [row for row in presets if row.get('builtin') and row.get('format') == 'h264'
                and 'Adaptive High Bitrate' in row.get('name', '')]
    _require(len(matching) == 1, f'Could not locate the built-in Match Source preset: {presets}')
    out = root / '蓝色范围 output.mp4'
    report = _call(job, 'filmcraft', 'export', [out, '--preset', matching[0]['name'], '--start', '1.25',
                                               '--end', '1.75', '--no-audio', '--gpu-rendering', 'off'], project)
    receipt = _receipt(report, out)
    streams = _video_streams(out)
    _require(len(streams) == 1 and all(streams[0][key] == value for key, value in {
        'codec_type': 'video', 'codec_name': 'h264', 'nb_read_frames': '12', 'width': 160, 'height': 96,
    }.items()), f'FilmCraft preset/range export did not produce 12 H.264 frames: {streams}')
    frame = root / 'fc-first.png'
    _first_frame(out, frame, 'rgb24')
    with Image.open(frame) as png:
        pixel = png.getpixel((80, 48))
    _require(pixel[2] > 200 and max(pixel[:2]) < 30, f'FilmCraft range started on the wrong color: {pixel}')
    _require(not report['result'].get('offlineMedia') and file_hash.sha256(project) == project_hash,
             'Range export went offline or modified the source project')
    return {**receipt, 'preset': matching[0]['name'], 'frames': 12, 'first_frame': str(frame), 'rgb': pixel,
            'project_sha256': project_hash}


def _template_fixture(job, root):
    media = root / 'embedded.png'
    Image.new('RGBA', (32, 24), (236, 72, 35, 255)).save(media)
    base = root / 'badge-base.ecproj'
    project = root / 'badge.ecproj'
    template = root / '标题 模板.ectemplate'
    _, imported = _commands(job, 'effectcraft', root, [
        ('comp.new', {'name': 'Badge', 'width': 160, 'height': 96, 'frameRate': 24, 'duration': 1}),
        ('file.import', {'paths': [str(media)]}),
    ], save_as=base)
    _require(len(imported['items']) == 1 and not imported.get('errors'), f'EffectCraft fixture import failed: {imported}')
    _commands(job, 'effectcraft', root, [('layer.addItem', {'comp': 'Badge', 'item': imported['items'][0]})],
              project=base, save_as=project)
    _commands(job, 'effectcraft', root, [
        ('essential.addProperty', {'comp': 'Badge', 'layer': '#1', 'path': 'transform/opacity', 'name': 'Badge Opacity'}),
        ('essential.exportTemplate', {'comp': 'Badge', 'path': str(template)}),
    ], project=project)
    with ZipFile(template) as archive:
        embedded = [name for name in archive.namelist() if name.startswith('media/') and name.endswith('/embedded.png')]
        _require(len(embedded) == 1 and archive.read(embedded[0]) == media.read_bytes(),
                 'EffectCraft template did not embed the fixture image')
    values = root / '数值.json'
    core.write_json(values, {'Badge Opacity': 35})
    return media, project, template, values


def _alpha_pixels(frame):
    with Image.open(frame) as png:
        _require(png.size == (160, 96) and png.mode == 'RGBA', f'Expected a 160x96 RGBA image: {frame}')
        return png.getpixel((80, 48)), png.getpixel((8, 8))


def _template_frame(job, root, template, values):
    opts = ['--template', template, '--frame', '7', '--transparent']
    before, after = root / 'default.png', root / 'override.png'
    original = _call(job, 'effectcraft', 'render-frame', [*opts, '--out', before])
    changed = _call(job, 'effectcraft', 'render-frame', [*opts, '--values', values, '--out', after])
    center, edge = _alpha_pixels(before)
    override, outside = _alpha_pixels(after)
    _require(center[0] > 180 and center[3] == 255 and edge[3] == outside[3] == 0 and 87 <= override[3] <= 91,
             f'Template values did not alter the opacity on the expected pixels: {center}, {override}, {outside}')
    _require(abs(changed['result']['time'] - 7 / 24) < 1e-6 and Path(changed['result']['path']) == after,
             f'Expected frame 7 and the requested output path: {changed["result"]}')
    return {'default': _receipt(original, before), 'override': _receipt(changed, after),
            'alpha': [center[3], override[3], outside[3]], 'frame': 7}


def _template_movie(job, root, template, values):
    out = root / '透明 output.mov'
    report = _call(job, 'effectcraft', 'render', ['--template', template, '--values', values, '--out', out,
                                                 '--channels', 'rgba', '--start', '0.25', '--end', '0.5'])
    streams = _video_streams(out)
    _require(len(streams) == 1 and all(streams[0][key] == value for key, value in {
        'codec_type': 'video', 'codec_name': 'prores', 'profile': '4444', 'pix_fmt': 'yuva444p12le',
        'nb_read_frames': '6',
    }.items()), f'Unexpected alpha MOV streams: {streams}')
    frame = root / 'ec-first.png'
    _first_frame(out, frame, 'rgba')
    center, outside = _alpha_pixels(frame)
    _require(center[0] > 180 and 87 <= center[3] <= 91 and outside[3] == 0,
             f'Decoded MOV lacks the template opacity or clear background: {center}, {outside}')
    return {**_receipt(report, out), 'streams': streams, 'first_frame': str(frame),
            'alpha': [center[3], outside[3]]}


def _effectcraft_bench(job, project):
    report = _call(job, 'effectcraft', 'bench', ['--time', '0.25', '--n', '2', '--play', '3'], project)
    timing = report['result']
    _require(report['benchmark_stream'] == 'stderr' and '2 runs' in timing and '3 frames' in timing,
             f'EffectCraft did not report the requested timing data on stderr: {report}')
    return {'benchmark': timing, 'benchmark_stream': report['benchmark_stream']}


def _effectcraft_gpu_call(job, action, args, project=None):
    try:
        return _call(job, 'effectcraft', action, args, project)
    except (RuntimeError, AssertionError) as exc:
        if 'no usable gpu adapter' not in str(exc).lower():
            raise
        return {'status': 'skipped', 'reason': f'No usable headless GPU adapter: {exc}'}


def _software_gpu(adapter):
    return any(name in adapter.lower() for name in (
        'llvmpipe', 'lavapipe', 'swiftshader', 'software rasterizer', 'software adapter',
        'basic render driver', 'warp',
    ))


def _effectcraft_gpu_bench(job, comp='3D Showcase', project=None):
    # One built-in comp keeps this a short benchmark on candidate runs.
    report = _effectcraft_gpu_call(job, 'bench', ['--gpu', '--comp', comp, '--time', '.08', '--n', '2'], project)
    if report['status'] == 'skipped':
        return report
    output = report['result']
    header = re.search(r'^GPU:\s+(.+?)\s+— median of 2 runs \(ms/frame\)$', output, re.MULTILINE)
    _require(report['benchmark_stream'] == 'stderr' and header, f'GPU adapter or measurement header missing: {output}')
    adapter = header[1]
    if _software_gpu(adapter):
        return {'status': 'skipped', 'reason': f'Software adapter selected: {adapter}', 'benchmark': output}
    rows = {}
    for line in output.splitlines():
        if not line.startswith(comp + ' '):
            continue
        scale, size, cpu_cold, gpu_cold, cpu_warm, gpu_warm, view, _, _, difference, transfer = line[len(comp):].split()
        upload, readback = map(float, transfer.split('/'))
        rows[scale] = {'size': size, 'cpu_cold_ms': float(cpu_cold), 'gpu_cold_ms': float(gpu_cold),
                       'cpu_warm_ms': float(cpu_warm), 'gpu_warm_ms': float(gpu_warm), 'gpu_view_ms': float(view),
                       'difference_pct': float(difference.rstrip('%')), 'upload_megabytes': upload,
                       'readback_megabytes': readback}
    _require(set(rows) == {'Full', 'Half'} and all(
        row['gpu_cold_ms'] > 0 and row['gpu_warm_ms'] > 0 and row['readback_megabytes'] > 0
        and 0 <= row['difference_pct'] <= 100 for row in rows.values()
    ), f'GPU benchmark did not report measurements and device readbacks at both resolutions: {output}')
    return {'adapter': adapter, 'comp': comp, 'compositions': rows, 'benchmark_stream': 'stderr', 'benchmark': output}


def _effectcraft_advanced_3d(job, root, gpu):
    if gpu['status'] == 'skipped':
        return {'status': 'skipped', 'reason': gpu['reason']}
    project = root / 'advanced-3d.ecproj'
    name = 'Headless PBR'
    _, renderer, cube, _, _ = _commands(job, 'effectcraft', root, [
        ('comp.new', {'name': name, 'width': 320, 'height': 180, 'duration': .6, 'frameRate': 24}),
        ('comp.renderer', {'renderer': 'advanced3d'}),
        ('layer.new3dPrimitive', {'kind': 'cube', 'name': 'Cube', 'width': 90, 'height': 90, 'depth': 90,
                                 'position': [160, 90, 0], 'baseColor': '#f04020', 'roughness': 45}),
        ('prop.set', {'layer': 'Cube', 'path': 'transform/rotationX', 'value': 32}),
        ('prop.set', {'layer': 'Cube', 'path': 'transform/rotationY', 'value': 27}),
    ], save_as=project)
    _require(renderer['renderer'] == 'advanced3d' and cube['advanced3d'], f'Wrong 3D fixture: {renderer}, {cube}')
    digest = file_hash.sha256(project)
    bench = _effectcraft_gpu_bench(job, name, project)
    if bench.get('status') == 'skipped':
        return bench
    path = root / 'advanced-3d.mp4'
    report = _effectcraft_gpu_call(job, 'render', ['--out', path, '--gpu', '--end', '.5', '--audio', 'off'], project)
    if report['status'] == 'skipped':
        return report
    timing = report['result']['rendered'][0]['timing']
    _require(timing['renderer'] and timing['frames'] == 12 and file_hash.sha256(project) == digest,
             f'Advanced 3D did not complete twelve frames from the saved fixture: {timing}')
    streams = _video_streams(path)
    _require(len(streams) == 1 and streams[0].get('nb_read_frames') == '12',
             f'Advanced 3D output lacks the twelve decoded video frames: {streams}')
    frame = root / 'advanced-3d-first.png'
    _first_frame(path, frame, 'rgb24')
    with Image.open(frame) as png:
        center, edge = png.getpixel((160, 90)), png.getpixel((5, 5))
    _require(center[0] > 40 and center[0] > max(center[1:]) + 20 and max(edge) < 15,
             f'Advanced 3D render does not show the red primitive over black: {center}, {edge}')
    return {**_receipt(report, path), 'gpu_benchmark': bench, 'timing': timing, 'preview': str(frame),
            'center': center, 'background': edge, 'source_sha256': digest}


def _effectcraft_bench_ops(job):
    report = _call(job, 'effectcraft', 'bench', ['--ops', '--small', '--layers', '16', '--comps', '3', '--footage', '2'])
    result = report['result']
    measures = {row['name']: row for row in result['measures']}
    expected = {'generate', 'save', 'open', 'smallUndoRedo', 'autosaveSync', 'startupToFirstFrame',
                'timelineScrollFrame', 'projectPanelFrame'}
    _require(report['benchmark_stream'] == 'stdout' and expected <= measures.keys()
             and all(measures[name]['ms'] >= 0 for name in expected)
             and all(part in result['spec'] for part in ('comps: 3,', 'main_layers: 16,', 'footage: 2,'))
             and measures['save']['note'].endswith(' bytes') and 'active comp Some' in measures['open']['note'],
             f'EffectCraft operations benchmark omitted measurements or used a different fixture: {result}')
    return {'benchmark_stream': report['benchmark_stream'], **result}


def _effectcraft_bench_roto(job, root):
    frames, masks = root / 'roto_clip', root / 'roto_truth'
    frames.mkdir()
    masks.mkdir()
    size = (96, 64)
    for index in range(4):
        image = Image.new('RGB', size, (30, 60, 90))
        mask = Image.new('L', size)
        draw = ImageDraw.Draw(image)
        for x in range(0, size[0], 8):
            draw.line((x, 0, x, size[1]), fill=(35, 70, 100))
        left = 22 + index * 2
        bounds = (left, 18, left + 27, 45)
        draw.ellipse(bounds, fill=(230, 90, 28))
        draw.rectangle((left + 11, 27, left + 17, 36), fill=(250, 136, 53))
        ImageDraw.Draw(mask).ellipse(bounds, fill=255)
        image.save(frames / f'{index:02d}.png')
        mask.save(masks / f'{index:02d}.png')
    report = _call(job, 'effectcraft', 'bench', ['--roto', '--frames', '4', '--clip', frames, '--truth', masks])
    classical = next(row for row in report['result'] if row['tracker'] == 'classical')
    iou = classical['per_frame']
    _require(report['benchmark_stream'] == 'stdout' and classical['scenario'] == 'roto_clip'
             and len(iou) == 4 and all(0 <= score <= 1 for score in iou) and classical['mean_iou'] > 0.5,
             f'EffectCraft Roto benchmark did not track the four moving masks: {classical}')
    return {'benchmark_stream': report['benchmark_stream'], 'frames': str(frames), 'masks': str(masks),
            'benchmarks': report['result'], 'diagnostics': report.get('stderr', '')}


def _effectcraft_audio_project(job, root, project):
    source = root / 'tone.wav'
    with_audio = root / 'badge-audio.ecproj'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
              'sine=frequency=440:sample_rate=48000:duration=1', str(source)])
    imported_project = root / 'badge-imported-audio.ecproj'
    imported, = _commands(job, 'effectcraft', root, [('file.import', {'paths': [str(source)]})],
                          project=project, save_as=imported_project)
    _require(len(imported['items']) == 1 and not imported.get('errors'), f'Audio fixture import failed: {imported}')
    _commands(job, 'effectcraft', root, [('layer.addItem', {'comp': 'Badge', 'item': imported['items'][0]})],
              project=imported_project, save_as=with_audio)
    return with_audio


def _effectcraft_standalone(job, root, project):
    delivery = root / 'standalone-rgb.mp4'
    report = _call(job, 'effectcraft', 'render', ['--comp', 'Badge', '--out', delivery, '--format', 'h264',
                                                 '--channels', 'rgb', '--audio', 'on'], project)
    streams = _video_streams(delivery)
    _require(len(streams) == 2 and {(s['codec_type'], s['codec_name']) for s in streams} == {
        ('video', 'h264'), ('audio', 'aac'),
    } and any(s.get('nb_read_frames') == '24' and s.get('pix_fmt') == 'yuv420p' for s in streams),
             f'Unexpected standalone MP4 streams: {streams}')
    frame = root / 'ec-standalone-first.png'
    _first_frame(delivery, frame, 'rgb24')
    with Image.open(frame) as png:
        center, background = png.getpixel((80, 48)), png.getpixel((8, 8))
    _require(center[0] > 180 and background[0] < 100, f'Standalone MP4 image differs: {center}, {background}')
    volume = core.run([core.tool('ffmpeg'), '-nostdin', '-i', str(delivery), '-vn', '-af', 'volumedetect',
                       '-f', 'null', '-']).stderr
    peak = next(float(line.split('max_volume: ')[1].split()[0]) for line in volume.splitlines() if 'max_volume: ' in line)
    _require(-35 < peak < -5, f'Expected the generated tone, got peak {peak} dB')
    return {**_receipt(report, delivery), 'streams': streams, 'first_frame': str(frame), 'rgb': center, 'peak_db': peak}


def _invalid_values(job, root, template):
    values, out = root / 'unknown-control.json', root / 'invalid.png'
    core.write_json(values, {'Does Not Exist': 42})
    try:
        report = job('craft-cli', {'backend': 'effectcraft', 'action': 'render-frame', 'args': [
            '--template', str(template), '--values', str(values), '--out', str(out),
        ]})
    except RuntimeError as exc:
        failure = str(exc)
    else:
        _require(report.get('status') == 'failed', f'Invalid control unexpectedly passed: {report}')
        failure = report['error']
    _require('Does Not Exist' in failure and not out.exists(), f'Invalid template input was not refused cleanly: {failure}')
    return {'native_error': failure}


def _replay(job, root):
    journal = root / 'in-memory.jsonl'
    rows = [
        {'start': 'new'},
        {'command': 'comp.new', 'params': {'name': 'Replay', 'width': 160, 'height': 96, 'frameRate': 24}},
        {'command': 'layer.newShape', 'params': {'name': 'Badge', 'kind': 'rect', 'size': [32, 24]}},
        {'expect': {'query': 'comp.info', 'pointer': '/frameRate', 'equals': 24}},
        {'expect': {'query': 'comp.info', 'pointer': '/layers/0/name', 'equals': 'Badge'}},
    ]
    journal.write_text('\n'.join(map(json.dumps, rows)) + '\n', encoding='utf-8')
    first = _call(job, 'effectcraft', 'replay', [journal])['result']
    again = _call(job, 'effectcraft', 'replay', [journal, '--keep-going'])['result']
    _require(first['ok'] and again['ok'] and not first['panicked'] and not again['panicked']
             and first['steps'] == again['steps'] and len(first['steps']) == len(rows),
             f'EffectCraft replay did not produce matching successful reports: {first}, {again}')
    return {'journal': str(journal), 'sha256': file_hash.sha256(journal), 'steps': first['steps'], 'runs': 2}


def _sequence_evidence(report, first, last, frames, codec):
    row = report['artifacts'][0]
    _require(row['kind'] == 'sequence' and row['frames'] == frames and row['strict_decode'] == 'passed'
             and row['probe']['video_codec'] == codec and Path(row['first']).name == first
             and Path(row['last']).name == last and Path(row['first']).is_file() and Path(row['last']).is_file(),
             f'Wrong delivered sequence: {row}')
    return row


def _filmcraft_stills(job, root, project, extension, codec):
    directory = root / f'fc-{extension}'
    queued = extension == 'tiff'
    report = _call(job, 'filmcraft', 'export', [directory / f'shot.{extension}', '--start', '1.25', '--end', '1.375',
                                               '--gpu-rendering', 'off', *(['--queue'] if queued else [])], project)
    row = _sequence_evidence(report, f'shot000.{extension}', f'shot002.{extension}', 3, codec)
    if queued:
        result = report['result']
        _require(len(result['added']) == 1 and result['items'][0]['status'] == 'done', f'Native FilmCraft queue failed: {result}')
    if extension in {'png', 'tiff', 'bmp'}:
        with Image.open(row['first']) as image:
            red, green, blue = image.convert('RGB').getpixel((80, 48))
        _require(blue > 200 and max(red, green) < 30, f'Wrong FilmCraft first frame: {(red, green, blue)}')
    return {**row, 'queue': queued}


def _filmcraft_bundle(job, root, project):
    captions = root / 'captions.fcproj'
    _commands(job, 'filmcraft', root, [
        ('captions.newTrack', {'format': 'Subtitle', 'name': 'Example'}),
        ('captions.add', {'track': 'C1', 'text': 'Headless caption', 'seconds': 0, 'durationSeconds': 0.1}),
    ], project=project, save_as=captions)
    digest = file_hash.sha256(captions)
    out = root / 'fc-professional' / 'delivery.mov'
    settings = {'multiplexer': 'mov', 'format': 'h264', 'frameSize': [96, 64], 'h264Profile': 'high',
                'hardwareEncoding': 'off', 'bitrateMode': 'crf', 'crf': 20, 'keyframeDistance': 2,
                'audio': {'sampleRate': 48000, 'channels': 1}, 'captionSidecar': 'vtt'}
    report = _call(job, 'filmcraft', 'export', [out, '--settings', json.dumps(settings), '--start', '0', '--end', '0.125',
                                               '--gpu-rendering', 'off', '--queue'], captions)
    film, sidecar = report['artifacts']
    _receipt(film, out)
    vtt = out.with_suffix('.vtt')
    _require(Path(sidecar['output']) == vtt and 'Headless caption' in vtt.read_text(encoding='utf-8-sig')
             and film['probe']['channels'] == 1 and film['probe']['sample_rate'] == 48000
             and file_hash.sha256(captions) == digest, f'Wrong caption, audio or source receipt: {report}')
    streams = _video_streams(out)
    video = next(s for s in streams if s['codec_type'] == 'video')
    _require((video['codec_name'], video['profile'], video['width'], video['height'], video['nb_read_frames'])
             == ('h264', 'High', 96, 64, '3'), f'FilmCraft settings were not reflected in the MOV: {streams}')
    return {'artifacts': report['artifacts'], 'streams': streams, 'project_sha256': digest}


def _filmcraft_opatom(job, root, project):
    directory = root / 'fc-mxf'
    report = _call(job, 'filmcraft', 'export', [directory / 'edit.mxf', '--format', 'opatom', '--start', '0', '--end', '.125',
                                               '--gpu-rendering', 'off'], project)
    picture, *audio = report['artifacts']
    _require(picture['probe']['video_codec'] == 'dnxhd' and not picture['probe']['has_audio']
             and len(audio) == 2 and all(row['probe']['channels'] == 1 for row in audio),
             f'Unexpected OP-Atom deliverables: {report}')
    return {'artifacts': report['artifacts']}


def _failed_job(job, backend, action, args, project):
    try:
        report = job('craft-cli', {'backend': backend, 'action': action, 'args': list(map(str, args)),
                                   'project': str(project)})
    except RuntimeError as exc:
        return str(exc)
    _require(report['status'] == 'failed', f'{backend}/{action} unexpectedly passed: {report}')
    return report['error']


def _filmcraft_offline(job, root, project, item):
    offline = root / 'offline.fcproj'
    _commands(job, 'filmcraft', root, [('media.makeOffline', {'items': [item], 'deleteFiles': False})],
              project=project, save_as=offline)
    digest = file_hash.sha256(offline)
    out = root / 'offline-frame.png'
    args = ['--out', out, '--seconds', '.125']
    failure = _failed_job(job, 'filmcraft', 'render', args, offline)
    _require('placeholder' in failure and not out.exists(), f'Offline render failure published a frame: {failure}')
    frame = _call(job, 'filmcraft', 'render', [*args, '--allow-offline'], offline)
    movie = root / 'offline.gif'
    report = _call(job, 'filmcraft', 'export', [movie, '--allow-offline', '--start', '0', '--end', '.125',
                                               '--gpu-rendering', 'off'], offline)
    _require(report['result']['offlineMedia'] and 'placeholder' in frame['stderr']
             and file_hash.sha256(offline) == digest, 'Offline export lost its evidence or changed the project')
    return {'frame': _receipt(frame, out), 'movie': _receipt(report, movie),
            'offline_media': report['result']['offlineMedia'], 'default_error': failure}


def _effectcraft_stills(job, root, project, extension, codec):
    directory = root / f'ec-{extension}'
    options = {
        'jpeg': ['--format', 'JPEG Sequence', '--jpeg-quality', '66'],
        'exr': ['--format', 'OpenEXR Sequence', '--exr-depth', 'half', '--exr-compression', 'piz', '--channels', 'rgba'],
    }.get(extension, ['--channels', 'rgba'])
    report = _call(job, 'effectcraft', 'render', ['--out', directory / f'shot_[####].{extension}', '--start', '.25',
                                                 '--end', '.375', *options], project)
    native_ext = {'jpeg': 'jpg', 'tiff': 'tif'}.get(extension, extension)
    row = _sequence_evidence(report, f'shot_0006.{native_ext}', f'shot_0008.{native_ext}', 3, codec)
    if extension == 'png':
        center, outside = _alpha_pixels(row['first'])
        _require((center[3], outside[3]) == (255, 0), f'PNG sequence alpha changed: {center}, {outside}')
    if extension != 'jpeg':
        _require(row['probe']['has_alpha'], f'{extension} lost its alpha channel')
    return row


def _exr_attributes(path):
    with Path(path).open('rb') as stream:
        header = stream.read(65536)
    _require(header.startswith(b'\x76\x2f\x31\x01'), f'Unexpected OpenEXR header: {path}')
    offset = 8
    attributes = {}
    while header[offset]:
        name_end = header.index(b'\0', offset)
        type_end = header.index(b'\0', name_end + 1)
        length, = unpack_from('<I', header, type_end + 1)
        start = type_end + 5
        attributes[header[offset:name_end]] = header[start:start + length]
        offset = start + length
    channels = {}
    data = attributes[b'channels']
    offset = 0
    while data[offset]:
        end = data.index(b'\0', offset)
        channels[data[offset:end].decode('ascii')], = unpack_from('<I', data, end + 1)
        offset = end + 17
    return attributes[b'compression'][0], channels


def _exr_encoding(job, root, project, compression, index, depth):
    directory = root / f'exr-{compression}-{depth}'
    report = _call(job, 'effectcraft', 'render', ['--out', directory / 'shot.exr', '--end', '.09',
                                                 '--channels', 'rgba', '--exr-compression', compression,
                                                 '--exr-depth', depth], project)
    row = _sequence_evidence(report, 'shot_00000.exr', 'shot_00002.exr', 3, 'exr')
    actual, channels = _exr_attributes(row['first'])
    _require(actual == index and channels == dict.fromkeys('RGBA', 1 if depth == 'half' else 2),
             f'OpenEXR header differs from {compression}/{depth}: {actual}, {channels}')
    return {**row, 'compression': compression, 'depth': depth, 'channels': channels}


def _effectcraft_encoding(job, root, project, name, codec, audio, options, pix=None):
    path = root / name
    report = _call(job, 'effectcraft', 'render', ['--out', path, '--end', '.125', *options], project)
    streams = _video_streams(path)
    video = next((row for row in streams if row['codec_type'] == 'video'), {})
    track = next((row for row in streams if row['codec_type'] == 'audio'), {})
    _require(video.get('codec_name') == codec and track.get('codec_name') == audio
             and (codec is None or video.get('nb_read_frames') == '3')
             and (pix is None or video.get('pix_fmt') == pix), f'Unexpected encoded media: {streams}')
    return {**_receipt(report, path), 'streams': streams, 'native_timing': report['result']['rendered'][0]['timing']}


def _effectcraft_queue(job, root, project):
    saved = root / 'queued.ecproj'
    original = root / 'original-output'
    original.mkdir()
    never_replace = original / 'delivery.mp4'
    never_replace.write_bytes(b'preserve existing output')
    _commands(job, 'effectcraft', root, [
        ('renderQueue.add', {'format': 'png', 'output': str(original / '[compName]_[####].png'),
                             'timeSpan': 'custom', 'start': .25, 'end': .375, 'channels': 'rgba'}),
        ('render.addOutputModule', {'format': 'h264', 'output': str(never_replace), 'audio': 'on'}),
        ('renderQueue.add', {'format': 'aiff', 'output': str(original / 'sound.aif'),
                             'timeSpan': 'custom', 'start': 0, 'end': .125}),
        ('renderQueue.add', {'format': 'wav', 'output': str(original / 'disabled.wav')}),
        ('renderQueue.setRender', {'index': 3, 'render': False}),
    ], project=project, save_as=saved)
    digest = file_hash.sha256(saved)
    output = root / 'queue-delivery'
    report = _call(job, 'effectcraft', 'render', ['--queue', '--out', output, '--progress'], saved)
    stills = _sequence_evidence(report, 'Badge_0006.png', 'Badge_0008.png', 3, 'png')
    movie, sound = report['artifacts'][1:]
    center, outside = _alpha_pixels(stills['first'])
    _require((center[3], outside[3]) == (255, 0) and [stills['module'], movie['module'], sound['module']] == [1, 2, 1]
             and movie['probe']['video_codec'] == 'h264' and movie['probe']['audio_codec'] == 'aac'
             and sound['probe']['audio_codec'].startswith('pcm') and not sound['probe']['has_video']
             and file_hash.sha256(saved) == digest and list(original.iterdir()) == [never_replace]
             and never_replace.read_bytes() == b'preserve existing output', f'Wrong native queue outputs: {report}')
    return {'artifacts': report['artifacts'], 'project_sha256': digest}


def _effectcraft_replay_project(job, root, project):
    journal = root / 'project-replay.jsonl'
    journal.write_text('\n'.join(map(json.dumps, [
        {'start': {'project': project.name}, 'version': 1, 'allow_errors': True, 'app': 'EffectCraft 0.26.0'},
        {'comment': 'Read project then edit in memory'},
        {'command': 'layer.rename', 'params': {'comp': 'Badge', 'layer': '#1', 'name': 'Replay layer'}},
        {'expect_no_error': True},
        {'command': 'prop.get', 'params': {'layer': 'absent', 'path': 'transform/opacity'}, 'expect_error': True},
        {'expect': {'query': 'comp.info', 'pointer': '/layers/0/name', 'equals': 'Replay layer'}},
    ])), encoding='utf-8')
    digest = file_hash.sha256(project)
    report = _call(job, 'effectcraft', 'replay', [journal, '--keep-going'])
    _require(report['result']['ok'] and not report['result']['panicked'] and file_hash.sha256(project) == digest,
             f'Replay could not read the relative start project or preserve it: {report}')
    return {'journal': str(journal), 'project_sha256': digest, 'steps': report['result']['steps']}


def verify(job, work_dir) -> dict:
    """Run both CLI workflows; each row records success or the specific failure."""
    root = Path(mkdtemp(prefix='fixtures-', dir=Path(work_dir).resolve()))
    cases = {}

    def check(name, case):
        try:
            cases[name] = {'status': 'passed', **case()}
        except Exception as exc:
            cases[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}

    check('filmcraft-discover', lambda: _discover(job, 'filmcraft', ('probe', 'bench-decode', 'render', 'export')))
    check('filmcraft-image-sequence', lambda: _filmcraft_image_sequence(job, root))
    check('effectcraft-discover', lambda: _discover(job, 'effectcraft', ('render-frame', 'render', 'bench', 'replay')))
    check('effectcraft-bench-ops', lambda: _effectcraft_bench_ops(job))
    check('effectcraft-bench-roto', lambda: _effectcraft_bench_roto(job, root))
    check('effectcraft-bench-gpu', lambda: _effectcraft_gpu_bench(job))
    check('effectcraft-advanced-3d-gpu', lambda: _effectcraft_advanced_3d(job, root, cases['effectcraft-bench-gpu']))

    def filmcraft():
        media, probe, benchmark = _filmcraft(job, root)
        project, item = _filmcraft_project(job, root, media)
        digest = file_hash.sha256(project)
        check('filmcraft-preset-range', lambda: _filmcraft_export(job, root, project))
        for ext, codec in (('png', 'png'), ('tiff', 'tiff'), ('bmp', 'bmp'), ('jpg', 'mjpeg'),
                           ('tga', 'targa'), ('dpx', 'dpx'), ('exr', 'exr')):
            check(f'filmcraft-export-{ext}', lambda: _filmcraft_stills(job, root, project, ext, codec))
        check('filmcraft-settings-and-caption-sidecar', lambda: _filmcraft_bundle(job, root, project))
        check('filmcraft-mxf-opatom', lambda: _filmcraft_opatom(job, root, project))
        check('filmcraft-offline-policy', lambda: _filmcraft_offline(job, root, project, item))
        _require(file_hash.sha256(project) == digest, 'FilmCraft CLI changed the source project')
        return {'media': str(media), 'probe': probe, 'benchmark': benchmark}

    check('filmcraft-probe-bench', filmcraft)

    try:
        media, project, template, values = _template_fixture(job, root)
    except Exception as exc:
        cases['effectcraft-fixture'] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
    else:
        hashes = {p: file_hash.sha256(p) for p in (media, project, template, values)}
        check('effectcraft-bench', lambda: _effectcraft_bench(job, project))
        check('effectcraft-template-frame', lambda: _template_frame(job, root, template, values))
        check('effectcraft-template-movie', lambda: _template_movie(job, root, template, values))
        check('effectcraft-template-invalid-values', lambda: _invalid_values(job, root, template))
        for ext, codec in (('png', 'png'), ('jpeg', 'mjpeg'), ('tiff', 'tiff'), ('exr', 'exr'), ('tga', 'targa')):
            check(f'effectcraft-sequence-{ext}', lambda: _effectcraft_stills(job, root, project, ext, codec))
        for index, compression in enumerate(('none', 'rle', 'zips', 'zip', 'piz', 'pxr24', 'b44', 'b44a', 'dwaa', 'dwab')):
            for depth in ('half', 'float'):
                check(f'effectcraft-exr-{compression}-{depth}', lambda: _exr_encoding(
                    job, root, project, compression, index, depth))
        check('effectcraft-project-replay', lambda: _effectcraft_replay_project(job, root, project))

        def effectcraft_audio():
            audio_project = _effectcraft_audio_project(job, root, project)
            digest = file_hash.sha256(audio_project)
            check('effectcraft-standalone-mp4', lambda: _effectcraft_standalone(job, root, audio_project))
            check('effectcraft-render-queue', lambda: _effectcraft_queue(job, root, audio_project))
            for name, video, audio, options, pix in (
                ('hevc.mp4', 'hevc', 'aac', [
                    '--format', 'HEVC (H.265)', '--profile', 'main10', '--level', '4.1',
                    '--rate-control', 'quality', '--video-quality', '57', '--keyint', '2', '--audio', 'on',
                ], 'yuv420p10le'),
                ('av1.mp4', 'av1', None, [
                    '--format', 'av01', '--profile', 'main10', '--rate-control', 'bitrate',
                    '--bitrate', '500', '--keyint', '2', '--audio', 'off',
                ], 'yuv420p10le'),
                ('vp9.webm', 'vp9', 'opus', [
                    '--format', 'WebM (VP9 + Opus)', '--webm-codec', 'vp9', '--video-quality', '61',
                    '--audio-bitrate', '48', '--opus-app', 'voice', '--audio', 'on',
                ], 'yuv420p'),
                ('av1.webm', 'av1', 'opus', [
                    '--webm-codec', 'av1', '--profile', 'main', '--audio', 'on',
                ], 'yuv420p'),
                ('raw.mov', 'rawvideo', None, ['--format', 'QuickTime (Uncompressed)', '--audio', 'off'], 'rgb24'),
                ('short.gif', 'gif', None, [], None),
                ('short.wav', None, 'pcm_s16le', [], None),
                ('short.aiff', None, 'pcm_s16be', [], None),
            ):
                check(f'effectcraft-encoding-{name}', lambda: _effectcraft_encoding(
                    job, root, audio_project, name, video, audio, options, pix))
            _require(file_hash.sha256(audio_project) == digest, 'EffectCraft CLI changed the audio source project')
            return {'project_sha256': digest}

        check('effectcraft-audio-fixture', effectcraft_audio)

        def source_integrity():
            _require(all(file_hash.sha256(p) == digest for p, digest in hashes.items())
                     and not (root / f'{template.stem} Media').exists() and not list(root.glob('.craft-cli-*')),
                     'Rendering changed source inputs or left extracted/temporary files')
            return {'source_sha256': {p.name: digest for p, digest in hashes.items()}}

        check('effectcraft-source-integrity', source_integrity)
    check('effectcraft-replay', lambda: _replay(job, root))
    return {'status': 'failed' if any(row['status'] == 'failed' for row in cases.values()) else 'passed',
            'cases': cases}
