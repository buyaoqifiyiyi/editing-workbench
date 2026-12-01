"""Exercise rolling, sliding and slipping linked audio/video on a saved timeline."""
from io import BytesIO
from pathlib import Path
import subprocess

from PIL import Image, ImageChops

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(job, run, root):
    root.mkdir()
    ffmpeg = core.tool('ffmpeg')
    plate = root / 'moving.mp4'
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=160x96:r=24:d=5',
              '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=5', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', '-shortest', plate])
    tick = TICKS_PER_SEC // 24
    base = root / 'base.fcproj'

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(project):
        return _command('file.saveAs', path=str(project))

    def place(start, source):
        return {**_command('timeline.place', track='V1', item=None, frame=start,
                           sourceIn={'frame': source}, duration={'frame': 24}),
                'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]}

    _, _, first, middle, last, _ = fc([
        _command('file.newSequence', name='Advanced trims', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(plate)]), place(0, 12), place(24, 40), place(48, 72), save(base),
    ])
    clips = [position['clips'] for position in (first, middle, last)]
    left, center, _ = [position[0] for position in clips]
    digest = sha256(base)

    original = [(0, 24, 12, 36), (24, 48, 40, 64), (48, 72, 72, 96)]
    roll = [(0, 29, 12, 41), (29, 48, 45, 64), original[2]]
    slide = [(0, 29, 12, 41), (29, 53, 40, 64), (53, 72, 77, 96)]
    slip = [original[0], (24, 48, 45, 69), original[2]]
    checks = (
        ('roll', 'timeline.roll', {'left': left, 'right': center, 'deltaFrames': 5}, roll, roll),
        ('roll-picture', 'timeline.roll', {'left': left, 'right': center, 'deltaFrames': 5, 'followLinks': False},
         roll, original),
        ('roll-limit', 'timeline.roll', {'left': left, 'right': center, 'deltaFrames': 50},
         [(0, 47, 12, 59), (47, 48, 63, 64), original[2]],
         [(0, 47, 12, 59), (47, 48, 63, 64), original[2]]),
        ('slide', 'timeline.slide', {'clip': center, 'deltaFrames': 5}, slide, slide),
        ('slip', 'timeline.slip', {'clip': center, 'deltaFrames': 5}, slip, slip),
        ('slip-limit', 'timeline.slip', {'clip': center, 'deltaFrames': -50},
         [original[0], (24, 48, 0, 24), original[2]], [original[0], (24, 48, 0, 24), original[2]]),
        ('slip-picture', 'timeline.slip', {'clip': center, 'deltaFrames': 5, 'followLinks': False}, slip, original),
    )
    evidence = {}

    def edit(label, command, params, source=base):
        return job('timeline', {'project': str(source), 'revision': sha256(source), 'out': str(root / label),
                                'edits': [{'id': command, 'params': params}]})

    for name, command, params, picture, sound in checks:
        reply = edit(name, command, params)
        project = Path(reply['project'])
        sequence, = fc([_call('sequence_inspect')], project)
        for index, (kind, expected) in enumerate((('video', picture), ('audio', sound))):
            items = sequence[kind][0]['items']
            ranges = [(c['startFrame'], c['endFrame'], c['sourceIn'] // tick, c['sourceOut'] // tick) for c in items]
            _require(ranges == expected and [c['clip'] for c in items] == [pair[index] for pair in clips],
                     f'{name}: wrong {kind} ranges or clip IDs after reopen: {ranges}')
        _require(sequence['durationFrames'] == 72 and reply['native_commands'] == [command],
                 f'{name}: changed the total duration or omitted the applied edit')
        evidence[name] = {'command': command, 'video': picture, 'audio': sound, 'project': str(project)}

    locked = root / 'locked.fcproj'
    fc([_command('timeline.setTrack', track='A1', locked=True), save(locked)], base)
    try:
        edit('reject-locked', 'timeline.slide', {'clip': center, 'deltaFrames': 5}, locked)
    except RuntimeError as exc:
        _require('locked track' in str(exc) and not (root / 'reject-locked').exists(), f'Unexpected lock error: {exc}')
    else:
        raise ValueError('Slide saved a revision while the linked audio track was locked')

    def pixel_preview(project, frame, name):
        reply, = fc([_call('render_frame', seconds=frame / 24, max_side=160)], project)
        png = extract_png_bytes(reply)
        (root / name).write_bytes(png)
        with Image.open(BytesIO(png)) as image:
            return image.convert('RGB')

    original_frame = pixel_preview(base, 35, 'original-35.png')
    prior_frame = pixel_preview(base, 40, 'original-40.png')
    slipped_frame = pixel_preview(evidence['slip']['project'], 35, 'slipped-35.png')
    _require(ImageChops.difference(original_frame, slipped_frame).getbbox() is not None
             and ImageChops.difference(prior_frame, slipped_frame).getbbox() is None,
             'Slip did not move the source image by five frames')
    movie = root / 'slide.mp4'
    export, = fc([_command('file.exportMedia', path=str(movie), format='h264', wait=True)], evidence['slide']['project'])
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
    raw = subprocess.check_output([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
                                   '-map', '0:v:0', '-vf', 'crop=2:2:80:48', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-'])
    _require(len(raw) == 72 * 12 and export['result']['frames'] == 72 and sha256(base) == digest,
             'Slide did not export 72 frames or changed the original project')
    return {'status': 'passed', 'checks': evidence, 'movie': str(movie), 'strict_decode': 'passed',
            'native_commands': sorted({check['command'] for check in evidence.values()}),
            'source_sha256': digest}
