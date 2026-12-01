"""Compare editable tracking keys and the exported alpha channel to a known eight-frame translation."""
from io import BytesIO
import json
import math
import random

import numpy as np
from PIL import Image, ImageFilter

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256
import runtime_core as core


def verify(job, run, root):
    root.mkdir()
    width, height, fps = 128, 96, 8
    random_bytes = random.Random(63)
    tile = Image.frombytes('L', (18, 18), bytes(random_bytes.randrange(40, 256) for _ in range(18 * 18)))
    expected = [(41 + i * 3, 34 + i * 2) for i in range(8)]
    for i, (x, y) in enumerate(expected):
        image = Image.new('RGB', (width, height), (16, 16, 16))
        image.paste(tile, (x - 9, y - 9))
        image.save(root / f'plate{i:03}.png')
    movie = root / 'motion.mp4'
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-v', 'error', '-framerate', str(fps), '-i', root / 'plate%03d.png', '-c:v', 'libx264',
              '-crf', '10', '-pix_fmt', 'yuv420p', movie])
    track = {'layer': 'Plate', 'center': list(expected[0]), 'feature_size': [16, 16], 'search_size': [38, 38]}
    spec = {'name': 'Follow', 'width': width, 'height': height, 'duration': 1, 'fps': fps, 'layers': [
        {'type': 'footage', 'name': 'Plate', 'path': str(movie), 'opacity': 0},
        {'type': 'shape', 'name': 'Follower', 'kind': 'rect', 'size': [8, 8], 'fill': '#ff0033', 'motion_track': track},
    ]}
    evidence = {}
    for name, start, end in [('full', 0, 7), ('interval', 2, 6)]:
        if name == 'interval':
            track.update(center=list(expected[end]), start_frame=start, end_frame=end, direction='backward')
        spec_path = root / f'{name}.json'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        output = job('render-overlay', {'spec': str(spec_path), 'out': str(root / name), 'no_cache': True,
                                        'preview_time': end / fps, 'no_video': name == 'interval'})
        prop, = run('effectcraft', [{'tool': 'get_property', 'arguments': {
            'comp': 'Follow', 'layer': 'Follower', 'path': 'transform/position',
        }}], project=output['project'])
        keys = prop['keys']
        frames = list(range(start, end + 1))
        if [k['compTime'] for k in keys] != [frame / fps for frame in frames]:
            raise ValueError(f'{name}: missing or misplaced position keyframes')
        error = max(math.dist(k['value'][:2], expected[frame]) for k, frame in zip(keys, frames))
        if error > 0.6:
            raise ValueError(f'{name}: reopened tracking keys deviate by {error} pixels')
        with Image.open(output['preview_png']) as im:
            x, y = expected[end]
            if im.getpixel((x, y)) != (255, 0, 51, 255) or im.getpixel((0, 0))[3] != 0:
                raise ValueError(f'{name}: preview lost the tracked shape or transparent background')
        evidence[name] = {'frames': frames, 'max_error_px': error, 'project': output['project'], 'preview': output['preview_png']}
        if name == 'full':
            mov = output['overlay_video']
            if mov['strict_decode'] != 'passed' or mov['pix_fmt'] != 'yuva444p12le':
                raise ValueError('Motion overlay did not pass strict ProRes RGBA verification')
            raw = root / 'alpha.gray'
            core.run([ffmpeg, '-v', 'error', '-xerror', '-i', mov['path'], '-vf', 'alphaextract', '-pix_fmt', 'gray',
                      '-f', 'rawvideo', raw])
            pixels = raw.read_bytes()
            stride = width * height
            if len(pixels) != stride * len(expected):
                raise ValueError('Motion overlay alpha frame count differs')
            for frame, (x, y) in enumerate(expected):
                alpha = Image.frombytes('L', (width, height), pixels[frame * stride:(frame + 1) * stride])
                if alpha.point(lambda value: 255 if value >= 128 else 0).getbbox() != (x - 4, y - 4, x + 4, y + 4):
                    raise ValueError(f'Encoded overlay alpha is misplaced at frame {frame}')
            evidence[name]['movie'] = mov
    evidence['stabilize'] = _stabilize(run, root, evidence['full']['project'], expected, fps)
    evidence['warp_stabilizer'] = verify_warp(run, root / 'warp-stabilizer')
    return {'status': 'passed', **evidence}


def _stabilize(run, root, source_project, expected, fps):
    comp, = run('effectcraft', [{'tool': 'get_comp'}], project=source_project)
    source, = [row['id'] for row in comp['layers'] if row['type'] == 'Footage']

    def command(name, **params):
        return {'tool': 'execute_command', 'arguments': {'command': 'track.' + name, 'params': {'layer': source, **params}}}

    def save(path):
        return {'tool': 'save_project', 'arguments': {'path': str(path)}}

    staged = root / 'stabilizer.ecproj'
    status, created, _ = run('effectcraft', [command('status'), command('stabilize'), save(staged)], project=source_project)
    original, tracker = status['tracker']['uid'], created['tracker']
    end = (len(expected) - 1) / fps
    saved = root / 'stabilized.ecproj'
    _, _, analyzed, applied, _ = run('effectcraft', [
        command('options', tracker=tracker, subpixel=False),
        command('setPoint', tracker=tracker, point=1, time=end, center=list(expected[-1]), featureSize=[16, 16], searchSize=[38, 38]),
        command('analyze', tracker=tracker, direction='backward', start=0, end=end, wait=True),
        command('apply', tracker=tracker), save(saved),
    ], project=staged)
    anchor, _, reset, resized, _, selected, final = run('effectcraft', [
        {'tool': 'get_property', 'arguments': {'layer': source, 'path': 'transform/anchor'}},
        command('reset', tracker=tracker), command('status', tracker=tracker),
        command('setType', tracker=tracker, kind='transform', rotation=True, scale=True),
        command('delete', tracker=tracker), command('select', tracker=original), command('status', tracker=original),
    ], project=saved)
    keys = anchor['keys']
    if (analyzed['start'] != end or analyzed['end'] != 0 or applied['frames'] != len(expected)
            or len(keys) != len(expected) or any(key['compTime'] != i / fps or key['value'][:2] != list(point)
                for i, (key, point) in enumerate(zip(keys, expected)))):
        raise ValueError('Stabilizer did not persist the measured anchor coordinates')
    if (reset['tracker']['points'][0]['keys'] != 0 or resized['points'] != 2 or selected['tracker'] != original
            or [t['uid'] for t in final['trackers']] != [original] or final['tracker']['points'][0]['keys'] != len(expected)):
        raise ValueError('Reset, reconfiguration or removal damaged the other tracker')
    return {'project': str(saved), 'anchor_keys': len(keys), 'analysis_start': end, 'analysis_end': 0}


def verify_warp(run, root):
    root.mkdir()
    width, height, fps, frames = 320, 180, 12, 16
    plate_size = (width + 32, height + 32)
    rng = random.Random(789)
    plate = Image.frombytes('L', plate_size, bytes(rng.randrange(256) for _ in range(math.prod(plate_size))))
    plate = plate.filter(ImageFilter.GaussianBlur(1.5))
    jitter = [(0, -3, 0), (4, 1, .6), (-2, 4, -.7), (3, 0, 1)]
    for frame in range(frames):
        dx, dy, angle = jitter[frame % len(jitter)]
        shaken = plate.rotate(angle, Image.Resampling.BICUBIC)
        shaken.crop((16 + dx, 16 + dy, 16 + dx + width, 16 + dy + height)).save(root / f'shake{frame:02}.png')
    source = root / 'shake.mp4'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-framerate', str(fps), '-i', root / 'shake%02d.png',
              '-c:v', 'libx264', '-crf', '8', '-pix_fmt', 'yuv420p', source])

    original = root / 'shaken.ecproj'
    edited = root / 'stabilized.ecproj'
    _, comp, _ = run('effectcraft', [
        _command('file.import', paths=[str(source)], newComp=True),
        _tool('get_comp'), _tool('save_project', path=str(original)),
    ])
    revision = sha256(original)
    layer, = comp['layers']
    native_layer = {'layer': layer['id']}
    added, changed, analyzed, _ = run('effectcraft', [
        _command('track.warpStabilizer', **native_layer, wait=True),
        _tool('set_property', **native_layer, path='effects/#1/stabilization/result', value=1),
        _command('warp.analyze', **native_layer, wait=True),
        _tool('save_project', path=str(edited)),
    ], original)
    status, = run('effectcraft', [_command('warp.status', **native_layer, effect=added['effect'])], edited)
    _require(changed['value'] == 1 and added['frames'] == analyzed['frames'] == status['frames'] == frames
             and not status['running'] and status['analyzed'] and sha256(original) == revision,
             'Warp Stabilizer analysis or No Motion mode did not persist')

    requests = [_tool('render_frame', time=index / fps, transparent=True) for index in range(frames)]

    def luminance_error(project, label):
        values = []
        for index, reply in enumerate(run('effectcraft', requests, project)):
            payload = extract_png_bytes(reply)
            with Image.open(BytesIO(payload)) as image:
                values.append(np.asarray(image.convert('L').crop((45, 35, 275, 145)), dtype=np.float32))
            if index in (0, 2):
                (root / f'{label}-{index}.png').write_bytes(payload)
        _require(len(values) == frames, 'Warp Stabilizer did not return every preview frame')
        return float(np.abs(np.array(values[1:]) - values[0]).mean())

    before, after = luminance_error(original, 'shaken'), luminance_error(edited, 'stabilized')
    _require(before > 5 and after < before / 2, f'Warp stabilization did not reduce frame differences: {before} → {after}')
    return {'project': str(edited), 'frames': frames, 'mode': 'No Motion',
            'mean_luminance_error_before': before, 'mean_luminance_error_after': after}
