"""EffectCraft 0.26.0 layer frame-blending live regression through the public stdio MCP.

Covers ``layer.frameBlending`` (off / frameMix / pixelMotion) on a moving-tile clip sampled at
a fractional frame time: each mode reads back its layer switch and produces a distinct render,
and a saved reopen preserves the chosen mode and pixels. Single-frame behavior; no video is
forced. Source hashes are asserted unchanged.
"""
from pathlib import Path
import tempfile

from PIL import Image

import runtime_core as core
from craft_rpc import extract_png_bytes
from file_hash import sha256
from effectcraft_native_cases import _command, _require, _tool


WIDTH, HEIGHT, FPS, FRAMES = 160, 96, 8, 8
MODES = {'off': 'Off', 'frameMix': 'FrameMix', 'pixelMotion': 'PixelMotion'}


def _png(reply, path):
    payload = extract_png_bytes(reply)
    _require(payload is not None, 'render_frame returned no inline PNG')
    Path(path).write_bytes(payload)
    return path


def _diff(a, b):
    left = Image.open(a).convert('RGBA').tobytes()
    right = Image.open(b).convert('RGBA').tobytes()
    _require(len(left) == len(right), 'Render sizes differ')
    return sum(left[i:i + 4] != right[i:i + 4] for i in range(0, len(left), 4))


def _media(work):
    for index in range(FRAMES):
        image = Image.new('RGB', (WIDTH, HEIGHT), (15, 15, 15))
        image.paste(Image.new('RGB', (20, 20), (240, 240, 240)), (10 + index * 16, 38))
        image.save(work / f'plate{index:03}.png')
    clip = work / 'motion.mp4'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-framerate', str(FPS), '-i', str(work / 'plate%03d.png'),
              '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(clip)])
    return clip


def verify(run, root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='ec-frameblend-'))
    clip = _media(work)
    base = work / 'base.ecproj'
    checks = {}

    def job(calls, proj=None):
        results = run('effectcraft', calls, project=str(proj) if proj is not None else None)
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

    setup = job([
        _tool('open_project', new=True),
        _command('file.import', paths=[str(clip)], importAs='footage', newComp=True),
        _tool('get_comp'),
        _tool('save_project', path=str(base)),
    ])
    layer = setup[2]['layers'][0]['id']
    base_hash, clip_hash = sha256(base), sha256(clip)
    sample_time = 0.5 / FPS

    frames, switches = {}, {}
    for mode in MODES:
        result = job([
            _command('layer.frameBlending', layers=[layer], mode=mode),
            _tool('render_frame', time=sample_time, transparent=True, max_side=0),
            _tool('get_layer', layer=layer, flat=True),
        ], proj=base)
        frames[mode] = _png(result[1], work / f'{mode}.png')
        switches[mode] = result[2]['switches']['frame_blend']

    def frameblend_modes():
        _require(switches == MODES, f'Frame-blending switches not read back: {switches}')
        diffs = {f'{a}/{b}': _diff(frames[a], frames[b])
                 for a, b in (('off', 'frameMix'), ('off', 'pixelMotion'), ('frameMix', 'pixelMotion'))}
        _require(all(value > 0 for value in diffs.values()),
                 f'Frame-blending modes did not produce distinct pixels: {diffs}')
        return {'switches': switches, 'pixel_diffs': diffs, 'sample_time': sample_time,
                'frames': {mode: str(path) for mode, path in frames.items()}}

    revised = work / 'revised.ecproj'
    job([_command('layer.frameBlending', layers=[layer], mode='pixelMotion'),
         _tool('save_project', path=str(revised))], proj=base)
    reopen = job([
        _tool('get_layer', layer=layer, flat=True),
        _tool('render_frame', time=sample_time, transparent=True, max_side=0),
    ], proj=revised)
    reopen_png = _png(reopen[1], work / 'reopen.png')

    def save_reopen():
        _require(reopen[0]['switches']['frame_blend'] == 'PixelMotion'
                 and _diff(frames['pixelMotion'], reopen_png) == 0,
                 'Reopened project lost the frame-blending mode or pixels')
        return {'project': str(revised), 'switch': reopen[0]['switches']['frame_blend'],
                'reopen_pixel_diff': _diff(frames['pixelMotion'], reopen_png)}

    def source_hashes():
        _require(sha256(base) == base_hash and sha256(clip) == clip_hash,
                 'Source project or source media hash changed during frame-blending edits')
        return {'base_project_sha256': base_hash, 'source_media_sha256': clip_hash}

    check('layer.frameBlending', frameblend_modes)
    check('save_reopen', save_reopen, 'layer.frameBlending')
    check('source_hashes', source_hashes)

    passed = all(row['status'] == 'passed' for row in checks.values())
    return {'status': 'passed' if passed else 'failed', 'backend': 'effectcraft',
            'work_dir': str(work), 'project': str(revised), 'checks': checks}
