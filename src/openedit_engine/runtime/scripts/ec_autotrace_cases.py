"""EffectCraft 0.26.0 auto-trace live regression through the public stdio MCP.

Covers ``layer.autoTrace`` (luminance, current frame, apply to a new layer) on a high-contrast
disc clip: the command reports a traced mask on a new solid layer, and with the source footage
hidden the rendered mask geometry matches the disc (opaque inside, transparent outside). A
saved reopen preserves the traced layer, the hidden source and the pixels. Source hashes are
asserted unchanged.
"""
from pathlib import Path
import tempfile

from PIL import Image, ImageDraw

import runtime_core as core
from craft_rpc import extract_png_bytes
from file_hash import sha256
from effectcraft_native_cases import _command, _require, _tool


WIDTH, HEIGHT, FPS, FRAMES = 160, 96, 8, 4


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
        image = Image.new('RGB', (WIDTH, HEIGHT), (0, 0, 0))
        ImageDraw.Draw(image).ellipse([50 + index * 4, 28, 110 + index * 4, 68], fill=(255, 255, 255))
        image.save(work / f'plate{index:03}.png')
    clip = work / 'disc.mp4'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-framerate', str(FPS), '-i', str(work / 'plate%03d.png'),
              '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(clip)])
    return clip


def verify(run, root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='ec-autotrace-'))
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
    source = setup[2]['layers'][0]['id']
    base_hash, clip_hash = sha256(base), sha256(clip)

    traced = work / 'traced.ecproj'
    session = job([
        _command('layer.autoTrace', layer=source, timeSpan='currentFrame', channel='luminance',
                 threshold=50, applyToNewLayer=True),
        _tool('get_comp'),
        _tool('set_property', layer=source, path='transform/opacity', value=0),
        _tool('render_frame', time=0, transparent=True, max_side=0),
        _tool('save_project', path=str(traced)),
    ], proj=base)
    traced_png = _png(session[3], work / 'traced.png')

    def auto_trace():
        result = session[0]
        new_layer = result['layer']
        solids = [row for row in session[1]['layers'] if row['id'] == new_layer and row['type'] == 'Solid']
        _require(result['masks'] >= 1 and result['frames'] == 1 and new_layer != source and solids,
                 f'autoTrace did not create a masked solid layer: {result} / {session[1]["layers"]}')
        return {'traced_layer': new_layer, 'masks': result['masks'], 'frames': result['frames'],
                'layer_name': solids[0]['name']}

    def trace_pixels():
        with Image.open(traced_png) as image:
            rgba = image.convert('RGBA')
            inside = rgba.getpixel((80, 48))
            outside = rgba.getpixel((5, 5))
        _require(inside[3] == 255 and outside[3] == 0,
                 f'Traced mask geometry differs from the disc: inside={inside} outside={outside}')
        return {'inside_pixel': inside, 'outside_pixel': outside, 'traced_png': str(traced_png)}

    reopen = job([
        _tool('get_comp'),
        _tool('get_property', layer=source, path='transform/opacity'),
        _tool('render_frame', time=0, transparent=True, max_side=0),
    ], proj=traced)
    reopen_png = _png(reopen[2], work / 'reopen.png')

    def save_reopen():
        new_layer = session[0]['layer']
        present = any(row['id'] == new_layer for row in reopen[0]['layers'])
        _require(present and reopen[1]['value'] == 0 and _diff(traced_png, reopen_png) == 0,
                 'Reopened project lost the traced layer, hidden source or pixels')
        return {'project': str(traced), 'traced_layer_present': present,
                'source_opacity': reopen[1]['value'], 'reopen_pixel_diff': _diff(traced_png, reopen_png)}

    def source_hashes():
        _require(sha256(base) == base_hash and sha256(clip) == clip_hash,
                 'Source project or source media hash changed during auto-trace')
        return {'base_project_sha256': base_hash, 'source_media_sha256': clip_hash}

    check('layer.autoTrace', auto_trace)
    check('trace_pixels', trace_pixels, 'layer.autoTrace')
    check('save_reopen', save_reopen, 'layer.autoTrace')
    check('source_hashes', source_hashes)

    passed = all(row['status'] == 'passed' for row in checks.values())
    return {'status': 'passed' if passed else 'failed', 'backend': 'effectcraft',
            'work_dir': str(work), 'project': str(traced), 'checks': checks}
