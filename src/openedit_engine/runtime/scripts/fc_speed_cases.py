"""Check FilmCraft retiming and frame holds on the public timeline and rendered output."""
import json
import random
import subprocess
from array import array
from io import BytesIO

from PIL import Image, ImageChops, ImageStat

from ec_layer_timing_cases import make_color_steps
from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _check_export(path, expected):
    # Average each solid plate down to one RGB pixel. Check every decoded frame including the cut edges.
    data = subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
                           '-an', '-vf', 'scale=1:1:flags=area', '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24',
                           '-f', 'rawvideo', '-'], capture_output=True, check=True).stdout
    colors = {'R': (255, 0, 0), 'G': (0, 255, 0), 'B': (0, 0, 255), 'Y': (255, 255, 0)}
    _require(len(data) == 3 * len(expected), f'{path.name}: expected {len(expected)} frames, got {len(data) // 3}')
    for index, key in enumerate(expected):
        rgb = data[3 * index:3 * index + 3]
        _require(max(abs(a - b) for a, b in zip(rgb, colors[key])) < 20,
                 f'{path.name}: frame {index} expected {key}, got {tuple(rgb)}')


def _seed(run, media, project):
    _, _, placement, _ = run('filmcraft', [
        _command('file.newSequence', name='Timing', fps=24, width=160, height=96, video=1, audio=1),
        _call('media_import', paths=[str(media)]), {**_command('timeline.place', item=None, track='V1', frame=0),
        'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]}, _command('file.saveAs', path=str(project))])
    return placement['clips'][0]


def _interpolation(run, root):
    # A translating, textured patch has a known midpoint. A uniform plate can't distinguish flow from blending.
    size = (160, 96)
    patch = Image.frombytes('RGB', (32, 32), random.Random(42).randbytes(32 * 32 * 3))
    source, project = root / 'motion.mp4', root / 'motion.fcproj'
    frames = []
    for i in range(24):
        im = Image.new('RGB', size, (16, 16, 16))
        im.paste(patch, (10 + 4 * i, 32))
        frames.append(im.tobytes())
    subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '160x96',
                    '-r', '24', '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '12', str(source)],
                   input=b''.join(frames), capture_output=True, check=True)
    cid = _seed(run, source, project)
    errors = {}
    for mode in ('frameSampling', 'frameBlending', 'opticalFlow'):
        video = root / (mode + '.mp4')
        _, _, applied, export = run('filmcraft', [
            _command('clip.speedDuration', clips=[cid], speed=50),
            _command('timeline.select', clips=[cid]), _command('clip.timeInterpolation.' + mode, clips=[cid]),
            _command('file.exportMedia', path=str(video), format='h264', audio=False, hardwareEncoding='off',
                     bitrateMode='crf', crf=14, wait=True)], project)
        _require(applied['mode'] == mode and not export['offlineMedia'], f'{mode}: native edit or export failed')
        raw = subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(video),
                              '-an', '-fps_mode', 'passthrough', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'],
                             capture_output=True, check=True).stdout
        stride = size[0] * size[1] * 3
        _require(len(raw) == 48 * stride, f'{mode}: slow motion did not export 48 frames')
        first, halfway = [Image.frombytes('RGB', size, raw[i * stride:(i + 1) * stride]) for i in (18, 19)]
        expected = Image.new('RGB', size, first.getpixel((0, 0)))
        expected.paste(first.crop((46, 32, 78, 64)), (48, 32))
        halfway.save(root / (mode + '.png'))
        errors[mode] = sum(ImageStat.Stat(ImageChops.difference(expected, halfway)).mean) / 3
    _require(errors['opticalFlow'] < min(errors['frameBlending'], errors['frameSampling']) / 2
             and errors['frameBlending'] < errors['frameSampling'], f'Incorrect interpolated midpoint: {errors}')
    return errors


def _audio_pitch(job, run, root):
    media, project = root / 'tone.mp4', root / 'tone.fcproj'
    subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'color=s=160x96:r=24:d=4',
                    '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=4',
                    '-c:v', 'libx264', '-c:a', 'aac', str(media)], check=True)
    _seed(run, media, project)
    original = job('timeline', {'project': str(project)})
    ids = [c['id'] for track in original['tracks'] for c in track['clips']]
    _require(len(ids) == 2 and original['frames'] == 96, 'Expected four seconds of linked video and audio')
    results = {}
    for label, preserve, frequency in [('shifted', False, 880), ('preserved', True, 440)]:
        directory = root / label
        changed = job('timeline', {'project': str(project), 'revision': original['revision'], 'out': str(directory),
                                   'edits': [{'id': 'clip.speedDuration', 'params': {
                                       'clips': ids, 'speed': 200, 'maintainPitch': preserve}}]})
        reopened = job('timeline', {'project': changed['project']})
        clips = [c for t in reopened['tracks'] for c in t['clips']]
        _require(reopened['frames'] == 48 and len(clips) == 2 and all(
            c['speed_percent'] == 200 and c['maintain_pitch'] == preserve and c['end_frame'] == 48 for c in clips),
            f'{label}: saved speed or pitch setting differs')
        output = directory / 'tone.mp4'
        export, = run('filmcraft', [_command('file.exportMedia', path=str(output), format='h264', audio=True,
                                    hardwareEncoding='off', wait=True)], changed['project'])
        _require(not export['offlineMedia'] and export['result']['frames'] == 48, f'{label}: bad export')
        samples = array('h')
        decoded = subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(output),
                                  '-map', '0:a:0', '-ac', '1', '-ar', '48000', '-f', 's16le', '-'],
                                 check=True, capture_output=True)
        samples.frombytes(decoded.stdout)
        _require(abs(len(samples) - 96000) <= 2048, f'{label}: wrong decoded audio length {len(samples)}')
        # Count upward zero crossings across one second away from AAC padding and stretch transients.
        center = samples[24000:72001]
        hz = sum(a <= 0 < b for a, b in zip(center, center[1:]))
        _require(max(center) > 500 and abs(hz - frequency) <= 5, f'{label}: expected {frequency} Hz, got {hz}')
        results[label] = {'duration_samples_48khz': len(samples), 'measured_hz': hz, 'project': changed['project']}
    return results


def verify(job, run, root):
    root.mkdir()
    media, seed = root / 'colors.mp4', root / 'seed.fcproj'
    make_color_steps(media)
    _seed(run, media, seed)
    initial = job('timeline', {'project': str(seed)})
    clip, = initial['tracks'][0]['clips']
    cid = clip['id']
    _require(clip['speed_percent'] == 100 and not clip['reverse'] and clip['source_in_ticks'] == 0
             and clip['source_out_ticks'] > 0 and initial['frames'] == 48, 'Wrong initial source timing')
    cases = {}
    invoked = set()
    rgb = 'R' * 12 + 'G' * 12 + 'B' * 12 + 'Y' * 12
    for label, command, params, expected, spans in [
            ('double', 'clip.speedDuration', dict(clips=[cid], speed=200), rgb[::2], [(0, 24)]),
            ('reverse', 'clip.speedDuration', dict(clips=[cid], speed=100, reverse=True), rgb[::-1], [(0, 48)]),
            ('stretch', 'timeline.rateStretch', dict(clip=cid, edge='out', deltaFrames=48, linked=False),
             ''.join(k * 2 for k in rgb), [(0, 96)]),
            ('whole-hold', 'clip.frameHoldOptions', dict(clips=[cid], frame=16), 'G' * 48, [(0, 48)]),
            ('tail-hold', 'clip.frameHold', dict(clips=[cid], frame=16), rgb[:16] + 'G' * 32, [(0, 16), (16, 48)]),
            ('insert-hold', 'clip.insertFrameHoldSegment', dict(clip=cid, frame=16, seconds=.5),
             rgb[:16] + 'G' * 12 + rgb[16:], [(0, 16), (16, 28), (28, 60)])]:
        directory = root / label
        changed = job('timeline', {'project': str(seed), 'revision': initial['revision'], 'out': str(directory),
                                   'edits': [{'id': command, 'params': params}]})
        copy = changed['project']
        _require(changed['native_clip_commands'] == [command], f'{label}: edit command was not confirmed')
        invoked.update(changed['native_clip_commands'])
        reread = job('timeline', {'project': copy})
        rows = reread['tracks'][0]['clips']
        _require(reread['frames'] == len(expected) and reread['tracks'] == changed['tracks']
                 and [(r['start_frame'], r['end_frame']) for r in rows] == spans, f'{label}: saved timing differs')
        if label in ('double', 'reverse', 'stretch'):
            _require(rows[0]['speed_percent'] == {'double': 200, 'reverse': 100, 'stretch': 50}[label]
                     and rows[0]['reverse'] == (label == 'reverse'), f'{label}: speed or direction differs')
        video = directory / 'frames.mp4'
        export, = run('filmcraft', [_command('file.exportMedia', path=str(video), format='h264', audio=False,
                                    hardwareEncoding='off', bitrateMode='crf', crf=18, wait=True)], copy)
        _require(not export['offlineMedia'] and export['result']['frames'] == len(expected), f'{label}: bad export')
        _check_export(video, expected)
        cases[label] = {'project': copy, 'video': str(video), 'frames': len(expected), 'strict_decode': 'passed'}
    slow = cases['stretch']['project']
    blend = job('timeline', {'project': slow, 'revision': sha256(slow), 'out': str(root / 'blend'),
                            'edits': json.dumps([{'id': 'clip.setTimeInterpolation',
                                                  'params': {'clips': [cid], 'mode': 'frameBlending'}}])})
    _require(blend['native_clip_commands'] == ['clip.setTimeInterpolation'], 'Interpolation edit not confirmed')
    invoked.update(blend['native_clip_commands'])
    half, = run('filmcraft', [_call('render_frame', seconds=23/24, max_side=160)], blend['project'])
    with Image.open(BytesIO(extract_png_bytes(half))) as sample:
        red, green, blue = sample.convert('RGB').getpixel((80, 48))
        _require(red > 100 and green > 100 and blue < 20, 'Saved blend mode did not mix the boundary frames')
    restored = job('timeline', {'project': cases['insert-hold']['project'], 'undo': True})
    _require(restored['tracks'] == initial['tracks'] and sha256(seed) == restored['revision'] == initial['revision'],
             'Undo did not return the original timeline')
    return {'status': 'passed', 'cases': cases, 'original': str(seed), 'undo_restored': True,
            'interpolation_midpoint_error': _interpolation(run, root), 'audio_pitch': _audio_pitch(job, run, root),
            'native_clip_commands': sorted(invoked)}
