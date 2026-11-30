"""sticker validation, pixel-exact outline / hard shadow geometry on a real ProRes 4444 cutout, and plan wiring."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np

import editor
import sticker

W = H = 540
FPS = 30
CX = CY = 270
R = 100


def make_cutout(path, frames=8):
    """Red opaque disc on a fully transparent background, ProRes 4444 with alpha."""
    yy, xx = np.mgrid[0:H, 0:W]
    disc = ((xx - CX) ** 2 + (yy - CY) ** 2) <= R * R
    rgba = np.zeros((H, W, 4), np.uint8)
    rgba[disc] = (230, 30, 30, 255)
    proc = subprocess.Popen([
        editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-',
        '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p12le', str(path)], stdin=subprocess.PIPE)
    for _ in range(frames):
        proc.stdin.write(rgba.tobytes())
    proc.stdin.close()
    assert proc.wait() == 0


def first_frame(path):
    raw = subprocess.run([editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-i', str(path),
                          '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(H, W, 4)


def near(px, rgba, tol=8):
    return all(abs(int(a) - int(b)) <= tol for a, b in zip(px, rgba))


def expect_error(spec, fragment):
    try:
        sticker.validate_sticker(spec, label='c')
    except ValueError as exc:
        assert fragment in str(exc), (fragment, str(exc))
        return
    raise AssertionError(f'expected rejection containing {fragment!r} for {spec}')


def check(root):
    root.mkdir(parents=True, exist_ok=False)
    checks = []

    expect_error({}, 'non-empty')
    expect_error('nope', 'style must be one of')
    expect_error({'style': 'sticker', 'glow': 1}, 'unsupported field')
    expect_error({'stroke_width': 99}, 'stroke_width must be')
    expect_error({'stroke_color': 'white'}, '#RRGGBB')
    expect_error({'style': 'shadow_only', 'shadow_opacity': 0}, 'nothing to draw')
    cfg = sticker.validate_sticker('paper_cut')
    assert cfg['roughen'] > 0 and cfg['stroke_color'] == '#FFFFFF'
    checks.append('invalid sticker specs are rejected; style names expand to full defaults')

    src = root / '抠像 主体.mov'
    make_cutout(src)
    info = editor.probe(str(src))
    assert info['has_alpha'], info
    # k = 540/1080 = 0.5 -> stroke 10px, shadow 20px down-right (135 deg), hard edge
    cfg = sticker.validate_sticker({'stroke_width': 20, 'shadow_distance': 40, 'shadow_softness': 0,
                                    'shadow_opacity': 1.0, 'shadow_color': '#000000'})
    rep = sticker.bake_clip(src, 0.0, 8 / FPS, cfg, root / 'bake', editor.tool('ffmpeg'), info)
    assert rep['frames'] == 8 and rep['stroke_px'] == 10.0, rep
    f = first_frame(rep['output'])
    assert near(f[CY, CX], (230, 30, 30, 255)), f[CY, CX]
    assert near(f[CY - R - 5, CX], (255, 255, 255, 255)), f[CY - R - 5, CX]  # 5px outside, inside stroke
    assert f[CY - R - 25, CX][3] <= 8, f[CY - R - 25, CX]                    # above: beyond stroke, no shadow
    d = int(118 / 2 ** 0.5)
    assert near(f[CY + d, CX + d], (0, 0, 0, 255)), f[CY + d, CX + d]         # down-right: hard shadow
    assert f[CY - d, CX - d][3] <= 8, f[CY - d, CX - d]                       # up-left: clear
    assert f[2, 2][3] <= 8
    checks.append('outline sits 0..10px outside the cutout in white; hard shadow offset 20px down-right only')

    rough = sticker.validate_sticker({'stroke_width': 30, 'roughen': 1.0, 'shadow_opacity': 0})
    rr = sticker.bake_clip(src, 0.0, 2 / FPS, rough, root / 'rough', editor.tool('ffmpeg'), info)
    fr = first_frame(rr['output'])
    ring = [fr[CY - R - k, CX][3] for k in range(1, 30)] + [fr[CY, CX + R + k][3] for k in range(1, 30)]
    radii = []
    for ang in np.linspace(0, 2 * np.pi, 72, endpoint=False):
        rad = 0
        for k in range(1, 40):
            y, x = int(round(CY + np.sin(ang) * (R + k))), int(round(CX + np.cos(ang) * (R + k)))
            if fr[y, x][3] > 128:
                rad = k
        radii.append(rad)
    assert max(radii) - min(radii) >= 6 and max(ring) > 200, (min(radii), max(radii))
    checks.append('roughen makes the outline width vary around the shape (torn-paper edge)')

    plan_path = root / 'plan.json'
    plan = {'schema_version': 2, 'name': 'stk', 'canvas': {'width': W, 'height': H, 'fps': FPS},
            'clips': [{'path': str(src), 'start': 0, 'duration': 0.2, 'sticker': 'sticker'}]}
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    editor.validate_plan(plan_path)
    opaque = root / 'opaque.mp4'
    subprocess.run([editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    f'color=c=red:s={W}x{H}:r={FPS}:d=0.5', '-pix_fmt', 'yuv420p', str(opaque)], check=True)
    plan['clips'][0]['path'] = str(opaque)
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    try:
        editor.validate_plan(plan_path)
        raise AssertionError('opaque source should be rejected')
    except ValueError as exc:
        assert 'alpha channel' in str(exc), exc
    checks.append('edit-plan validation accepts sticker on alpha cutouts and rejects opaque sources')

    class _Core:
        tool = staticmethod(editor.tool)
        probe = staticmethod(editor.probe)

    class _Hash:
        @staticmethod
        def sha256(p):
            return hashlib.sha256(Path(p).read_bytes()).hexdigest()

    out = root / 'build'
    out.mkdir()
    p2 = {'canvas': {'fps': FPS}, 'clips': [
        {'path': str(src), 'start': 0, 'duration': 0.2, 'source_in': 0.03, 'sticker': {'style': 'white_offset'}},
        {'path': str(opaque), 'start': 0.2, 'duration': 0.2}]}
    new_plan, reports = sticker.prerender(p2, out, {}, _Core, _Hash)
    c0 = new_plan['clips'][0]
    assert 'sticker' not in c0 and c0['source_in'] == 0.0 and editor.probe(c0['path'])['has_alpha']
    assert new_plan['clips'][1] == p2['clips'][1] and 'sticker' in p2['clips'][0] and len(reports) == 1
    checks.append('prerender bakes only sticker clips to ProRes 4444 with alpha and leaves the input plan untouched')
    return {'status': 'passed', 'checks': checks}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    print(json.dumps(check(Path(parser.parse_args().out)), ensure_ascii=False, indent=2))
