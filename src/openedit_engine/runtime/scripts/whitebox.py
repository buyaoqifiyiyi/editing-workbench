#!/usr/bin/env python3
"""Whitebox previs & live-action 3D white-model / red-white mannequin workbench.

Unifies:
- Live-action -> 3D white-model / red-white mannequin pipeline
  (`analyze`, `mannequin-prompt`, `assemble`)
- From-0 / single-photo reverse -> scene.json 3D whitebox previs workbench
  (`photo-grid`, `scaffold`, `probe`, `prompt`, `render`)
"""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image

import file_hash
import hyperframes_backend
import media_prep
import prompt_guard
import runtime_core as core


ASPECT_CANDIDATES = {
    '16:9': 16 / 9,
    '9:16': 9 / 16,
    '1:1': 1.0,
    '4:3': 4 / 3,
    '3:4': 3 / 4,
    '21:9': 21 / 9,
}

ASPECT_SIZES = {
    '16:9': (1920, 1080),
    '9:16': (1080, 1920),
    '1:1': (1080, 1080),
    '4:3': (1440, 1080),
    '3:4': (1080, 1440),
    '21:9': (2560, 1080),
}

REF_SIZES = {
    '16:9': '2560x1440',
    '9:16': '1440x2560',
    '1:1': '2048x2048',
    '4:3': '2048x1536',
    '3:4': '1536x2048',
    '21:9': '2560x1097',
}

PALETTE_HEX = {
    'hero': '#c0392b',
    'second': '#2c6fbb',
    'crowd': '#b9b9bf',
    'env': '#dedede',
    'dark': '#6a6a70',
    'ground': '#8a8a8a',
}

VALID_RIGS = (
    'static', 'pan', 'zoom', 'dolly', 'follow', 'lead',
    'orbit', 'crane', 'drone', 'topdown', 'pov',
)

_SHOWINFO_PTS_RE = re.compile(r'pts_time:(\d+(?:\.\d+)?)')


# ---------------------------------------------------------------------------
# Helpers: math, paths, aspect ratio, deterministic PRNG
# ---------------------------------------------------------------------------

def _detect_standard_ratio(width, height):
    if width <= 0 or height <= 0:
        return '16:9'
    ratio = width / height
    best = min(ASPECT_CANDIDATES, key=lambda k: abs(ASPECT_CANDIDATES[k] - ratio))
    if abs(ASPECT_CANDIDATES[best] - ratio) < 0.08:
        return best
    return f'{width}:{height}'


def _parse_aspect(aspect_str):
    parts = str(aspect_str or '16:9').split(':')
    if len(parts) != 2:
        raise ValueError(f'Invalid aspect format: {aspect_str}')
    aw, ah = float(parts[0]), float(parts[1])
    if aw <= 0 or ah <= 0:
        raise ValueError(f'Invalid aspect numbers: {aspect_str}')
    return aw, ah


def resolve_aspect_size(meta):
    """Resolve consistent (width, height, aspect_ratio) from scene meta."""
    aspect = str(meta.get('aspect') or '16:9').strip()
    aw, ah = _parse_aspect(aspect)
    aspect_ratio = aw / ah
    w = meta.get('width')
    h = meta.get('height')
    if w is not None and h is not None:
        wi, hi = int(w), int(h)
        if wi <= 0 or hi <= 0:
            raise ValueError(f'Invalid meta width/height: {wi}x{hi}')
        if abs((wi / hi) - aspect_ratio) > 0.02:
            raise ValueError(
                f'meta.aspect={aspect} conflicts with width/height={wi}x{hi}; '
                'omit width/height or align them with aspect'
            )
        return wi, hi, aspect_ratio
    dw, dh = ASPECT_SIZES.get(aspect, (1920, max(2, round(1920 / aspect_ratio / 2) * 2)))
    return dw, dh, aspect_ratio


def _write_new_file(out_path, text):
    target = Path(out_path).expanduser().resolve()
    if target.exists() or target.is_symlink():
        raise FileExistsError(f'Output file already exists; choose a new --out path: {target}')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
    return str(target)


def _read_bgr_unicode(path):
    target = Path(path).resolve()
    if not target.is_file():
        raise ValueError(f'Image file missing: {target}')
    raw = np.fromfile(str(target), dtype=np.uint8)
    img = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f'Failed to decode image: {target}')
    return img


def _write_image_unicode(path, img):
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    ext = target.suffix.lower() or '.jpg'
    params = [cv2.IMWRITE_JPEG_QUALITY, 92] if ext in ('.jpg', '.jpeg') else []
    ok, buf = cv2.imencode(ext, img, params)
    if not ok:
        raise ValueError(f'Failed to encode image as {ext}: {target}')
    target.write_bytes(buf.tobytes())
    return str(target)


def _clamp(v, a, b):
    return max(a, min(b, v))


def _lerp(a, b, t):
    return a + (b - a) * t


def _lerp3(a, b, t):
    return [_lerp(a[0], b[0], t), _lerp(a[1], b[1], t), _lerp(a[2], b[2], t)]


def _seg(t, a, b):
    return 1.0 if b == a else _clamp((t - a) / (b - a), 0.0, 1.0)


def _ease(name, t):
    if name == 'linear':
        return t
    if name == 'in':
        return t * t
    if name == 'out':
        return 1.0 - (1.0 - t) * (1.0 - t)
    if name == 'outExpo':
        return 1.0 if t >= 1.0 else 1.0 - math.pow(2.0, -10.0 * t)
    return 2.0 * t * t if t < 0.5 else 1.0 - math.pow(-2.0 * t + 2.0, 2.0) / 2.0


def make_rand(seed=20260817):
    """Deterministic LCG PRNG matching the WebGL renderer."""
    state = [int(seed) & 0xFFFFFFFF]

    def _next():
        state[0] = (state[0] * 1103515245 + 12345) & 0x7FFFFFFF
        return state[0] / 0x7FFFFFFF

    return _next


# ---------------------------------------------------------------------------
# Pure-Python 3D Solver (mirrored 1:1 in the WebGL HTML renderer)
# ---------------------------------------------------------------------------

def mm_to_fov_y(mm):
    return 2.0 * math.atan(24.0 / (2.0 * float(mm))) * 180.0 / math.pi


def fov_y_to_mm(fov_y):
    return 24.0 / (2.0 * math.tan(math.radians(float(fov_y)) / 2.0))


def visible_height_at(dist, fov_y):
    return 2.0 * float(dist) * math.tan(math.radians(float(fov_y)) / 2.0)


def _dir_of(path, idx):
    a, b = path[idx]['p'], path[idx + 1]['p']
    return [b[0] - a[0], b[1] - a[1], b[2] - a[2]]


def sample_path(path, time):
    """Sample position and tangent velocity along waypoint path.

    Before first.t, extrapolates backwards linearly using the first segment
    velocity so `follow` cameras (lagged behind t=0) start behind the hero.
    """
    if not path:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    if len(path) == 1:
        return list(path[0]['p']), [0.0, 0.0, 0.0]
    first, last = path[0], path[-1]
    if time < first['t']:
        b = path[1]
        dt = (b['t'] - first['t']) or 1.0
        k = (time - first['t']) / dt
        p0, p1 = first['p'], b['p']
        return [
            p0[0] + (p1[0] - p0[0]) * k,
            p0[1] + (p1[1] - p0[1]) * k,
            p0[2] + (p1[2] - p0[2]) * k,
        ], _dir_of(path, 0)
    if time == first['t']:
        return list(first['p']), _dir_of(path, 0)
    if time >= last['t']:
        return list(last['p']), _dir_of(path, len(path) - 2)
    for i in range(len(path) - 1):
        a, b = path[i], path[i + 1]
        if a['t'] <= time <= b['t']:
            t = _ease(b.get('ease') or a.get('ease') or 'inOut', _seg(time, a['t'], b['t']))
            return _lerp3(a['p'], b['p'], t), _dir_of(path, i)
    return list(last['p']), [0.0, 0.0, 0.0]


def yaw_along_path(vel):
    """Object3D +Z forward convention: yaw = atan2(dx, dz)."""
    dx, _, dz = vel
    if abs(dx) < 1e-6 and abs(dz) < 1e-6:
        return None
    return math.atan2(dx, dz)


def subject_at(scene, sid, time):
    subj = next((x for x in (scene.get('subjects') or []) if x.get('id') == sid), None)
    if subj is None:
        return None
    p, v = sample_path(subj.get('path') or [], time)
    h = float(subj.get('height') or 1.75)
    if subj.get('faceAlongPath', True) is False:
        yaw = float(subj.get('yaw') or 0.0)
    else:
        y_tan = yaw_along_path(v)
        yaw = y_tan if y_tan is not None else float(subj.get('yaw') or 0.0)
    return {
        'id': sid,
        'height': h,
        'foot': p,
        'center': [p[0], p[1] + h / 2.0, p[2]],
        'head': [p[0], p[1] + h, p[2]],
        'aim': [p[0], p[1] + h * 0.62, p[2]],
        'yaw': yaw,
        'speed': math.hypot(v[0], v[2]),
    }


def _resolve_target(scene, target, time):
    if target is None:
        return [0.0, 1.0, 0.0]
    if isinstance(target, (list, tuple)):
        return [float(target[0]), float(target[1]), float(target[2])]
    if isinstance(target, str):
        s = subject_at(scene, target, time)
        return list(s['aim']) if s else [0.0, 1.0, 0.0]
    if isinstance(target, dict) and target.get('id'):
        s = subject_at(scene, target['id'], time)
        o = target.get('offset') or [0.0, 0.0, 0.0]
        if s:
            return [s['aim'][0] + o[0], s['aim'][1] + o[1], s['aim'][2] + o[2]]
        return [float(o[0]), float(o[1]), float(o[2])]
    return [0.0, 1.0, 0.0]


def shake_offset(time, sh):
    """Deterministic multi-sine camera shake matching WebGL renderer."""
    if not sh:
        return [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
    amp = float(sh.get('amp', 0.02))
    freq = float(sh.get('freq', 1.1))
    ph = float(sh.get('phase', 0.0))

    def _noise(k, m):
        w = time * freq * 2.0 * math.pi * m + ph
        return (
            math.sin(w + k) * 0.6
            + math.sin(w * 2.7 + k * 2.0) * 0.3
            + math.sin(w * 0.41 + k * 3.0) * 0.1
        )

    pos_off = [_noise(0.0, 1.0) * amp, _noise(1.7, 0.83) * amp * 0.7, _noise(3.4, 1.19) * amp]
    aim_off = [_noise(5.1, 0.61) * amp * 1.8, _noise(6.8, 0.77) * amp * 1.4, 0.0]
    return pos_off, aim_off


def _pair(val, default):
    if isinstance(val, (list, tuple)):
        return [float(val[0]), float(val[1])]
    v = float(default if val is None else val)
    return [v, v]


def solve_shot(scene, shot, time):
    t0, t1 = float(shot['t'][0]), float(shot['t'][1])
    raw = _seg(time, t0, t1)
    t01 = _ease(shot.get('ease') or 'inOut', raw)
    lens_spec = shot.get('lens', 35)
    mm = _lerp(float(lens_spec[0]), float(lens_spec[1]), t01) if isinstance(lens_spec, (list, tuple)) else float(lens_spec)
    rig = shot.get('rig') or 'static'
    tgt_spec = shot.get('lookAt', shot.get('target'))

    if rig == 'static':
        pos = [float(x) for x in shot['pos']]
        aim = _resolve_target(scene, tgt_spec, time)
    elif rig == 'pan':
        pos = [float(x) for x in shot['pos']]
        aim = _lerp3(_resolve_target(scene, shot.get('from'), time), _resolve_target(scene, shot.get('to'), time), t01)
    elif rig == 'zoom':
        pos = [float(x) for x in shot['pos']]
        aim = _resolve_target(scene, tgt_spec, time)
    elif rig in ('dolly', 'crane', 'drone'):
        pos = _lerp3(shot['from'], shot['to'], t01)
        aim = _resolve_target(scene, tgt_spec, time)
    elif rig == 'follow':
        tid = shot['target']
        s = subject_at(scene, tid, time)
        back = subject_at(scene, tid, time - float(shot.get('lag', 2.0)))
        h = _pair(shot.get('height'), 1.5)
        side = float(shot.get('side', 0.0))
        pos = [back['foot'][0] + side, _lerp(h[0], h[1], t01), back['foot'][2]]
        aim = list(s['aim'])
    elif rig == 'lead':
        s = subject_at(scene, shot['target'], time)
        d = float(shot.get('lead', 3.0))
        h = _pair(shot.get('height'), 1.4)
        fx, fz = math.sin(s['yaw']), math.cos(s['yaw'])
        pos = [s['foot'][0] + fx * d, _lerp(h[0], h[1], t01), s['foot'][2] + fz * d]
        aim = list(s['aim'])
    elif rig == 'orbit':
        c = _resolve_target(scene, shot.get('center', shot.get('target')), time)
        r = _pair(shot.get('radius'), 6.0)
        h = _pair(shot.get('height'), 1.6)
        ang = _pair(shot.get('angle'), [90.0, 270.0]) if isinstance(shot.get('angle'), (list, tuple)) else [90.0, 270.0]
        a = math.radians(_lerp(ang[0], ang[1], t01))
        rr = _lerp(r[0], r[1], t01)
        pos = [c[0] + math.cos(a) * rr, _lerp(h[0], h[1], t01), c[2] + math.sin(a) * rr]
        aim = _resolve_target(scene, tgt_spec, time)
    elif rig == 'topdown':
        c = _resolve_target(scene, shot.get('center', shot.get('target')), time)
        h = _pair(shot.get('height'), 14.0)
        pos = [c[0], _lerp(h[0], h[1], t01), c[2]]
        aim = [c[0], c[1] if len(c) > 1 else 0.0, c[2]]
    elif rig == 'pov':
        s = subject_at(scene, shot['target'], time)
        eye = float(shot.get('eye', s['height'] * 0.94))
        ahead = float(shot.get('ahead', 0.2))
        pitch = float(shot.get('pitch', 0.0))
        fx, fz = math.sin(s['yaw']), math.cos(s['yaw'])
        pos = [s['foot'][0] + fx * ahead, s['foot'][1] + eye, s['foot'][2] + fz * ahead]
        aim = [pos[0] + fx * 10.0, pos[1] + pitch * 10.0, pos[2] + fz * 10.0]
    else:
        raise ValueError(f'Unknown camera rig: {rig}')

    sh_pos, sh_aim = shake_offset(time, shot.get('shake'))
    pos = [pos[0] + sh_pos[0], pos[1] + sh_pos[1], pos[2] + sh_pos[2]]
    aim = [aim[0] + sh_aim[0], aim[1] + sh_aim[1], aim[2] + sh_aim[2]]
    roll = _lerp(float(shot['roll'][0]), float(shot['roll'][1]), t01) if shot.get('roll') else 0.0
    spin = _lerp(float(shot['spin'][0]), float(shot['spin'][1]), t01) if shot.get('spin') else 0.0
    return {'pos': pos, 'aim': aim, 'fovY': mm_to_fov_y(mm), 'mm': mm, 'roll': roll, 'spin': spin, 'shot': shot}


def shot_at(scene, time):
    shots = scene.get('shots') or []
    for i, s in enumerate(shots):
        a, b = s['t']
        if time >= a and (time < b or (i == len(shots) - 1 and time <= b)):
            return s, i
    return shots[-1], len(shots) - 1


def solve_at(scene, time):
    s, idx = shot_at(scene, time)
    res = solve_shot(scene, s, time)
    res['shotIndex'] = idx
    return res


def _v_sub(a, b):
    return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]


def _v_cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_norm(a):
    length = math.hypot(*a) or 1.0
    return [a[0] / length, a[1] / length, a[2] / length]


def project_point(world_p, cam, aspect):
    fwd = _v_norm(_v_sub(cam['aim'], cam['pos']))
    up = [0.0, 1.0, 0.0]
    if abs(_v_dot(fwd, up)) > 0.999:
        up = [0.0, 0.0, 1.0]
    right = _v_norm(_v_cross(fwd, up))
    true_up = _v_cross(right, fwd)
    d = _v_sub(world_p, cam['pos'])
    z = _v_dot(d, fwd)
    if z <= 0.001:
        return {'x': math.nan, 'y': math.nan, 'z': z, 'behind': True}
    tan_h = math.tan(math.radians(cam['fovY']) / 2.0)
    y = _v_dot(d, true_up) / (z * tan_h)
    x = _v_dot(d, right) / (z * tan_h * aspect)
    return {'x': x, 'y': y, 'z': z, 'behind': False}


def expand_placements(spec, rand_fn):
    layout = spec.get('layout')
    base = [float(v) for v in (spec.get('pos') or [0.0, 0.0, 0.0])]
    if not layout:
        return [{'pos': base, 'rot': float(spec.get('rotY') or 0.0) * math.pi / 180.0}]
    out = []
    ltype = layout.get('type')
    count = int(layout.get('count', 1))
    jitter = float(layout.get('jitter', 0.0))

    def _jt():
        return (rand_fn() - 0.5) * 2.0 * jitter

    for i in range(count):
        if ltype == 'ring':
            a0 = float(layout.get('from', 0.0))
            a1 = float(layout.get('to', 360.0))
            a = math.radians(a0 + (a1 - a0) * (i / max(1, count)))
            r = float(layout.get('radius', 5.0)) + _jt()
            out.append({'pos': [base[0] + math.cos(a) * r, base[1], base[2] + math.sin(a) * r], 'rot': -a + math.pi / 2.0})
        elif ltype == 'grid':
            cols = int(layout.get('cols') or math.ceil(math.sqrt(count)))
            sp = layout.get('spacing') or [2.0, 2.0]
            rows = math.ceil(count / cols)
            x = (i % cols) - (cols - 1) / 2.0
            z = (i // cols) - (rows - 1) / 2.0
            out.append({'pos': [base[0] + x * sp[0] + _jt(), base[1], base[2] + z * sp[1] + _jt()], 'rot': float(layout.get('rotY', 0.0))})
        elif ltype == 'line':
            t = 0.0 if count <= 1 else i / (count - 1)
            p_from, p_to = layout['from'], layout['to']
            out.append({
                'pos': [_lerp(p_from[0], p_to[0], t) + _jt(), _lerp(p_from[1], p_to[1], t), _lerp(p_from[2], p_to[2], t) + _jt()],
                'rot': float(layout.get('rotY', 0.0)),
            })
        elif ltype == 'scatter':
            area = layout.get('area') or [30.0, 30.0]
            x = (rand_fn() - 0.5) * area[0]
            z = (rand_fn() - 0.5) * area[1]
            if layout.get('corridor'):
                corr = float(layout['corridor'])
                side = 1.0 if rand_fn() > 0.5 else -1.0
                x = side * (corr + rand_fn() * max(0.0, area[0] / 2.0 - corr))
            out.append({'pos': [base[0] + x, base[1], base[2] + z], 'rot': rand_fn() * math.pi * 2.0})
    return out


# ---------------------------------------------------------------------------
# Subcommand 1: analyze (Live-action video -> cuts, short-shot routing, frames)
# ---------------------------------------------------------------------------

def _detect_shots_pyscenedetect(target, info, *, detector, content_threshold, adaptive_threshold, min_scene_seconds):
    scenedetect, open_video, SceneManager, ContentDetector = media_prep._load_pyscenedetect()
    fps = float(info.get('fps') or 30.0)
    duration = float(info['duration'])
    video = open_video(str(target))
    try:
        if getattr(video, 'frame_rate', None):
            fps = float(video.frame_rate)
        min_len = max(1, round(min_scene_seconds * fps))
        mgr = SceneManager()
        if detector == 'adaptive':
            from scenedetect import AdaptiveDetector
            mgr.add_detector(AdaptiveDetector(adaptive_threshold=adaptive_threshold, min_scene_len=min_len))
        else:
            mgr.add_detector(ContentDetector(threshold=content_threshold, min_scene_len=min_len))
        mgr.detect_scenes(video)
        raw = mgr.get_scene_list(start_in_scene=True)
    finally:
        cap = getattr(video, 'capture', None)
        if cap is not None:
            cap.release()

    shots = []
    for tc_s, tc_e in raw:
        s = max(0.0, min(duration, float(tc_s.seconds)))
        e = max(s, min(duration, float(tc_e.seconds)))
        if e - s >= 0.02:
            shots.append((round(s, 3), round(e, 3)))
    if not shots:
        shots = [(0.0, round(duration, 3))]
    return shots, ('adaptive' if detector == 'adaptive' else 'pyscenedetect')


def _detect_shots_ffmpeg(target, duration, *, threshold, min_scene_seconds):
    res = core.run([
        core.tool('ffmpeg'), '-hide_banner', '-nostdin', '-i', str(target),
        '-vf', f"select='gt(scene,{threshold})',showinfo", '-f', 'null', '-',
    ], timeout=180)
    cuts = []
    for line in (res.stderr or '').splitlines():
        if 'pts_time:' not in line:
            continue
        m = _SHOWINFO_PTS_RE.search(line)
        if not m:
            continue
        ts = float(m.group(1))
        if ts < min_scene_seconds or (duration - ts) < min_scene_seconds:
            continue
        if cuts and (ts - cuts[-1]) < min_scene_seconds:
            continue
        cuts.append(round(ts, 3))
    bounds = [0.0, *cuts, round(duration, 3)]
    shots = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] >= 0.02]
    return shots or [(0.0, round(duration, 3))], 'ffmpeg'


def analyze_video(
    input_path,
    out_dir,
    *,
    detector='auto',
    content_threshold=27.0,
    adaptive_threshold=3.0,
    threshold=0.35,
    min_scene_seconds=0.3,
    short_shot_threshold=1.5,
    contact_fps=None,
    extract_clips=False,
):
    target = Path(input_path).resolve()
    info = core.probe(target)
    if info['kind'] != 'video':
        raise ValueError(f'analyze requires a video file: {target}')
    duration = float(info['duration'])
    if duration <= 0:
        raise ValueError(f'Video has non-positive duration: {target}')
    width, height = int(info['width']), int(info['height'])
    fps = float(info.get('fps') or 30.0)
    aspect_ratio = _detect_standard_ratio(width, height)
    short_shot_threshold = float(core.number(short_shot_threshold, 'short_shot_threshold', 0.1, 10.0))
    min_scene_seconds = float(core.number(min_scene_seconds, 'min_scene_seconds', 0.04, 30.0))

    if detector == 'none':
        raw_shots, used_detector = [(0.0, round(duration, 3))], 'none'
    elif detector == 'auto':
        try:
            raw_shots, used_detector = _detect_shots_pyscenedetect(
                target, info, detector='pyscenedetect',
                content_threshold=content_threshold, adaptive_threshold=adaptive_threshold,
                min_scene_seconds=min_scene_seconds,
            )
        except ValueError:
            raw_shots, used_detector = _detect_shots_ffmpeg(
                target, duration, threshold=threshold, min_scene_seconds=min_scene_seconds,
            )
    elif detector in ('pyscenedetect', 'adaptive'):
        raw_shots, used_detector = _detect_shots_pyscenedetect(
            target, info, detector=detector,
            content_threshold=content_threshold, adaptive_threshold=adaptive_threshold,
            min_scene_seconds=min_scene_seconds,
        )
    elif detector == 'ffmpeg':
        raw_shots, used_detector = _detect_shots_ffmpeg(
            target, duration, threshold=threshold, min_scene_seconds=min_scene_seconds,
        )
    else:
        raise ValueError(f'Unsupported detector: {detector}')

    out = core.new_directory(out_dir)
    shots_dir = out / 'shots'
    shots_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = core.tool('ffmpeg')

    shots_meta = []
    short_indices = []
    for idx, (s, e) in enumerate(raw_shots, start=1):
        dur = round(e - s, 3)
        route = 'keyframe_i2v' if dur < short_shot_threshold else 'video_edit'
        if route == 'keyframe_i2v':
            short_indices.append(idx)
            reason = (
                f'Duration {dur:.2f}s < {short_shot_threshold:.2f}s threshold: full-video edit risks '
                'dropping brief cuts or hallucinating extra figures; extract start/end white-model anchor frames, '
                'generate via start+end keyframes (i2v), then retime in assemble.'
            )
        else:
            reason = (
                f'Duration {dur:.2f}s >= {short_shot_threshold:.2f}s: route through reference-video edit '
                'with 1-2 clean white-model anchor frames.'
            )

        t_start = round(min(max(0.0, s + min(0.05, dur * 0.1)), max(0.0, duration - 0.02)), 3)
        t_mid = round(min(max(0.0, (s + e) / 2.0), max(0.0, duration - 0.02)), 3)
        t_end = round(min(max(s, e - min(0.05, dur * 0.1)), max(0.0, duration - 0.02)), 3)
        frame_paths = {}
        for label, ts in (('start', t_start), ('mid', t_mid), ('end', t_end)):
            fp = shots_dir / f'shot_{idx:02d}_{label}.png'
            core.run([ffmpeg, '-v', 'error', '-nostdin', '-n', '-ss', f'{ts:.3f}', '-i', str(target), '-frames:v', '1', str(fp)], timeout=60)
            frame_paths[label] = str(fp)

        clip_path = None
        if extract_clips:
            cp = shots_dir / f'shot_{idx:02d}.mp4'
            core.run([
                ffmpeg, '-v', 'error', '-nostdin', '-n',
                '-ss', f'{s:.3f}', '-t', f'{dur:.3f}', '-i', str(target),
                '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
                '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(cp),
            ], timeout=120)
            clip_path = str(cp)

        shots_meta.append({
            'index': idx,
            'start': s,
            'end': e,
            'duration': dur,
            'recommended_target_duration_sec': max(4, math.ceil(dur)),
            'route': route,
            'route_reason': reason,
            'frames': frame_paths,
            'clip': clip_path,
        })

    sample_fps = float(contact_fps) if contact_fps else (2.0 if duration <= 12.0 else 1.0)
    total_samples = max(1, math.ceil(duration * sample_fps))
    cols = min(5, total_samples)
    rows = math.ceil(total_samples / cols)
    tile_w = 240 if width < height else 320
    contact_path = out / 'contact_sheet.jpg'
    core.run([
        ffmpeg, '-v', 'error', '-nostdin', '-n', '-i', str(target),
        '-vf', f'fps={sample_fps},scale={tile_w}:-2,tile={cols}x{rows}',
        '-frames:v', '1', '-q:v', '3', str(contact_path),
    ], timeout=120)

    target_dur = max(4, math.ceil(duration))
    report = {
        'status': 'passed',
        'input': str(target),
        'sha256': file_hash.sha256(target),
        'width': width,
        'height': height,
        'aspect_ratio': aspect_ratio,
        'fps': round(fps, 3),
        'duration': round(duration, 3),
        'recommended_target_duration_sec': target_dur,
        'tail_hold_window': f'{duration:.2f}-{target_dur:.2f}s' if target_dur > duration else 'exact',
        'has_audio': bool(info['has_audio']),
        'audio_codec': info.get('audio_codec'),
        'detector_used': used_detector,
        'short_shot_threshold': short_shot_threshold,
        'shot_count': len(shots_meta),
        'short_shot_indices': short_indices,
        'shots': shots_meta,
        'contact_sheet': str(contact_path),
        'platform_notes': [
            'Google Flow: enable return-silent-videos (返回无声视频) before video edit to avoid 99% audio synthesis failure.',
            f'Ceil Duration Rule: request {target_dur}s and hold tail cleanly rather than truncating decimal seconds.',
            'Mux original audio losslessly back after silent white-model generation via `openedit whitebox assemble`.',
        ],
    }
    core.write_json(out / 'analysis.json', report)
    return report


# ---------------------------------------------------------------------------
# Subcommand 2: mannequin-prompt (Stage 1 & Stage 2 prompt templates)
# ---------------------------------------------------------------------------

def _gender_label(gender):
    g = str(gender or '').strip().lower()
    mapping = {
        'young_female': ('年轻女性', '严格忠实保留原片年轻女性的真实头身比与立体曲线（纤细肩颈、自然立体胸型、明显收腰、圆润臀胯与修长双腿），穿着合身收腰剪裁、衣褶分明的哑光圆领短袖T恤与高腰修身全长长裤、简约平底鞋，呈现女性柔和鹅蛋脸与下颌骨相。'),
        'young_male': ('年轻男性', '严格忠实保留原片男性的挺拔比例与骨骼轮廓（宽肩、清晰胸背体块、利落腰腹与修长双腿），穿着合身剪裁、衣褶分明的哑光圆领短袖T恤与修身全长长裤、简约平底鞋，呈现男性利落面部骨相。'),
        'mixed': ('对应原片性别', '按原片各角色真实性别分别保留头身比、肩腰臀胯比例与对应性别面部骨相，统一穿着合身剪裁哑光圆领短袖T恤、修身全长长裤与平底鞋。'),
    }
    if g in mapping:
        return mapping[g]
    custom = str(gender or '对应原片性别').strip()
    return custom, f'按原片{custom}真实比例与身形曲线重绘，统一穿着合身剪裁、衣褶清晰的哑光圆领短袖T恤与修身全长长裤、简约平底鞋。'


def _load_timeline_entries(timeline_json_path):
    data = core.read_json(Path(timeline_json_path).resolve())
    if isinstance(data, dict) and isinstance(data.get('shots'), list):
        return [
            {
                't': f"{s['start']:.2f}-{s['end']:.2f}s",
                'desc': f"镜头{s['index']}（路线 {s.get('route', 'video_edit')}，按参考视频保持动作与机位构图）",
            }
            for s in data['shots']
        ]
    if isinstance(data, list):
        return [{'t': str(item.get('t', '')), 'desc': str(item.get('desc', ''))} for item in data]
    raise ValueError('timeline-json must be an analysis.json object or list of {t, desc} objects')


def build_mannequin_prompt(
    *,
    stage='stage1',
    preset='blank_joint',
    platform='flow',
    background='auto',
    subject_count=None,
    gender=None,
    source_duration=None,
    aspect=None,
    hero_desc=None,
    scene_desc=None,
    keep_prop=None,
    clean_artifacts=True,
    timeline_entries=None,
):
    if stage not in ('stage1', 'stage2'):
        raise ValueError(f'Unsupported stage: {stage}')
    if preset not in ('blank_joint', 'single_clay', 'multi_redwhite', 'multi_white'):
        raise ValueError(f'Unsupported preset: {preset}')
    if platform not in ('flow', 'seedance', 'generic'):
        raise ValueError(f'Unsupported platform: {platform}')
    if background == 'auto':
        if preset == 'blank_joint' and platform == 'flow':
            bg_resolved = 'keep_geometry_clay'
        elif preset in ('blank_joint', 'multi_white'):
            bg_resolved = 'studio_grey'
        else:
            bg_resolved = 'chroma_green'
    else:
        bg_resolved = background

    vid_ref = '参考视频' if platform == 'flow' else '@视频1'
    target_dur = max(4, math.ceil(float(source_duration))) if source_duration else None
    count_int = int(subject_count) if subject_count is not None else (1 if preset == 'single_clay' else None)

    lines = []
    if stage == 'stage1':
        if preset == 'blank_joint':
            cnt_clause = f'画面中精确保持 {count_int} 名人物，' if count_int else ''
            lines.append(
                f'以{vid_ref}为唯一动作、节奏与镜头运动来源，将画面人物转换成3D基础哑光浅灰白球关节素体人偶。'
                f'{cnt_clause}全片角色统一采用无性别差异的极简绘画素体模型：纯光滑空白蛋形头部，'
                '无五官轮廓、无头发、无服装褶皱与布料纹理、无真实皮肤肌理，仅保留清晰的球形肩肘腕髋膝关节与简洁肢体结构。'
            )
            if bg_resolved == 'keep_geometry_clay':
                lines.append(
                    '场景建筑、车体、门框与大件陈设同步简化为干净的浅灰/off-white 硬表面几何素模，'
                    '采用柔和均匀的棚拍漫反射主光与细腻环境遮蔽（AO）；保持原始机位构图、透视关系与景别节奏不变。'
                )
            elif bg_resolved == 'chroma_green':
                lines.append('原始环境整体替换为均匀平整、无杂物、无反光、无绿溢的哑光绿幕无缝影棚背景，保留人物接地阴影与空间透视。')
            else:
                lines.append('原始环境整体替换为干净柔和、均匀过渡的浅灰白色无缝影棚背景，采用柔和均匀的棚拍漫反射打光与细腻环境遮蔽（AO）。')
        else:
            g_label, g_body = _gender_label(gender)
            cnt_text = f'{count_int}名' if count_int else ('1名' if preset == 'single_clay' else '多名')
            if preset == 'multi_redwhite':
                hero_t = hero_desc or 'C位主角'
                lines.append(
                    f'参考 {vid_ref}，将原视频中的{cnt_text}{g_label}人物重渲染为3D写实比例哑光石膏/黏土素体模型：'
                    f'将{hero_t}重绘为全身纯净哑光红色石膏素体，其余配角重绘为全身纯净哑光白色石膏素体，各角色颜色、身份锚点与运动轨迹全程锁定。'
                )
            elif preset == 'multi_white':
                lines.append(f'参考 {vid_ref}，将原视频中的{cnt_text}{g_label}人物统一重渲染为全身纯净哑光白色3D写实比例石膏/黏土素体模型，按队列站位锁定各自轨迹。')
            else:
                lines.append(f'参考 {vid_ref}，将原视频中的单人{g_label}主体重渲染为1名3D写实比例纯白色哑光石膏/黏土素体模型。')

            lines.append(
                f'人物比例与神态规范：光滑连续3D素体，光头无发，无彩妆与真实肤色；{g_body}'
                '双眼始终清晰自然地睁大并保留白色眼白、深灰黑瞳孔虹膜与利落上眼睑结构，精准复刻原视频的眼神聚焦方向、自然眨眼与面部微表情变化。'
            )
            if preset == 'multi_redwhite':
                lines.append('分批入画守卫：若有角色在后续时刻才滑入画面，初始阶段该红模完全不可见，不在前排白模背后提前露出红色边缘。')
            if bg_resolved == 'chroma_green':
                lines.append('背景替换为均匀平整、无反光、无绿溢的标准哑光绿幕无缝影棚背景，配合柔和棚拍漫反射主光与细腻 AO。')
            elif bg_resolved == 'keep_geometry_clay':
                lines.append('环境与结构道具同步转为干净的浅灰白硬表面哑光素模，保持原机位构图与空间尺度一致。')
            else:
                lines.append('背景替换为干净柔和的浅灰白色无缝影棚背景，配合棚拍漫反射主光与细腻 AO。')

        if keep_prop:
            lines.append(f'核心互动道具（{keep_prop}）按原片真实尺寸与附着位置转为对应单色哑光素模，保持原有握持比例不变；其余细碎发饰、蕾丝与飘带彻底消除。')
        elif clean_artifacts:
            lines.append('彻底消除飘带、丝带、发饰、蕾丝、冗余装饰、画面叠加字符与角落角标，画面纯净整洁，无背景音乐。')

        if count_int:
            lines.append(f'人数与边界锁定：画面精确保持 {count_int} 名素体角色，远景门洞、走廊或留白空间保持空置，不额外新增背景人物剪影。')

        if timeline_entries:
            lines.append('分时节奏与动作对齐：')
            for item in timeline_entries:
                lines.append(f"- {item['t']}：{item['desc']}")
        if source_duration and target_dur:
            tail = (
                f'- {float(source_duration):.2f}-{target_dur:.2f}s：完整播完原片末尾动作后平稳保持结尾定格姿态与自然呼吸收尾，避免提前截断。'
                if target_dur > float(source_duration)
                else f'- 全片严格匹配 {target_dur:.2f}s 原片节奏与结尾定格姿态。'
            )
            lines.append(tail)
    else:
        # Stage 2: Whitebox / mannequin master -> character & scene restyle
        scene_text = scene_desc or '目标实拍/影视级场景（自然环境光与真实材质反射）'
        hero_text = hero_desc or '目标主角角色（保留设定图五官、发型、体型与服化道）'
        if preset == 'multi_redwhite':
            lines.append(
                f'参考 {vid_ref}，将视频中的纯红色C位素体替换为 @图1（{hero_text}），其余纯白色素体按队形从左至右依次对应 @图2~@图N 的配角造型，'
                f'并将纯色影棚背景替换为 {scene_text}。'
            )
            lines.append('防串人锁定：红色素体全程唯一绑定 @图1，白色素体各自锁定初始身份锚点，交叉遮挡与转身时不互换身份、不增减人数。')
        elif preset == 'multi_white':
            lines.append(
                f'参考 {vid_ref}，将视频中的多名纯白色素体按队形站位从左至右依次绑定替换为 @图1~@图N 目标角色，'
                f'并将纯色影棚背景替换为 {scene_text}。'
            )
        else:
            lines.append(
                f'参考 {vid_ref}，将视频中的纯白色素体人物完整替换为 @图1（{hero_text}），'
                f'并将纯色影棚背景替换为 {scene_text}。'
            )

        lines.append(
            f'定向引用分工（继承与不继承）：\n'
            f'- 仅从 {vid_ref} 继承：人物数量、入画时序、肢体动作轨迹、站位透视、景别变化、机位运镜与完整时间节奏。\n'
            f'- 不从 {vid_ref} 继承：白模/红白模的石膏或球关节材质、纯色影棚背景与无表情单色质感。\n'
            f'- 仅从 @图1~@图N 继承：目标角色的五官骨相、发型、体型比例与服化材质；不从参考图继承静态站姿、拼图分割线与原图背景。'
        )
        lines.append('物理与光影融合：发丝、衣摆随动作轨迹自然惯性摆动，人物受光方向、地面接触阴影（Contact Shadow）与新场景色温高度统一，画面干净流畅。')

    if aspect:
        lines.append(f'画幅比例保持 {aspect}。')

    prompt_text = '\n'.join(lines)
    warnings = prompt_guard.lint_prompt(
        prompt_text,
        is_video=True,
        model='seedance' if platform == 'seedance' else None,
        duration=target_dur,
        aspect=aspect,
    )
    platform_tips = []
    if platform == 'flow':
        platform_tips = [
            '在 Flow 网页提交前务必确认开启「返回无声视频（return-silent-videos）」开关。',
            '原片存在 <1.5s 超短切镜时，先用 `openedit whitebox analyze` 拆出并用首尾帧白模锚点走 `gflow video i2v`。',
            '高频率网页端自动操作易触发异常活动风控；批量参考视频建议人工节拍提交或分批队列执行。',
        ]
    elif platform == 'seedance':
        platform_tips = [
            '建议使用 `audioGeneration: false` 静音生成（duration 向上取整至 ceil 整数秒），成片后用 `openedit whitebox assemble` 无损合回原音轨。',
        ]
    return {
        'status': 'passed',
        'stage': stage,
        'preset': preset,
        'platform': platform,
        'background': bg_resolved,
        'recommended_target_duration_sec': target_dur,
        'prompt': prompt_text,
        'warnings': warnings,
        'platform_tips': platform_tips,
    }


def cmd_mannequin_prompt(args):
    timeline_entries = _load_timeline_entries(args.timeline_json) if args.timeline_json else None
    result = build_mannequin_prompt(
        stage=args.stage,
        preset=args.preset,
        platform=args.platform,
        background=args.background,
        subject_count=args.subject_count,
        gender=args.gender,
        source_duration=args.source_duration,
        aspect=args.aspect,
        hero_desc=args.hero_desc,
        scene_desc=args.scene_desc,
        keep_prop=args.keep_prop,
        clean_artifacts=not args.no_clean_artifacts,
        timeline_entries=timeline_entries,
    )
    if args.out:
        out_path = _write_new_file(args.out, result['prompt'] + '\n')
        result['output'] = out_path
    return result


# ---------------------------------------------------------------------------
# Subcommand 3: assemble (Retime, splice, lossless audio remux, compare QA)
# ---------------------------------------------------------------------------

def assemble_clips(
    clips,
    source_path,
    out_dir,
    *,
    durations=None,
    fps=None,
    width=None,
    height=None,
    no_audio=False,
    compare=False,
    contact_sheet=False,
):
    if not clips:
        raise ValueError('--clips requires at least one video path')
    clip_infos = [core.probe(c) for c in clips]
    for ci in clip_infos:
        if ci['kind'] != 'video' or ci['duration'] <= 0:
            raise ValueError(f'Invalid input video clip: {ci["path"]}')
    src_info = core.probe(source_path)
    if src_info['kind'] != 'video':
        raise ValueError(f'--source must be a video file: {source_path}')

    if durations is not None:
        if len(durations) != len(clips):
            raise ValueError(f'--durations length ({len(durations)}) must match --clips length ({len(clips)})')
        target_durs = [float(core.number(d, 'duration', 0.04, 3600.0)) for d in durations]
    else:
        target_durs = [float(ci['duration']) for ci in clip_infos]

    out = core.new_directory(out_dir)
    ffmpeg = core.tool('ffmpeg')
    master_path = out / 'whitemodel_master.mp4'
    want_audio = (not no_audio) and bool(src_info['has_audio'])
    fast_copy = (
        len(clip_infos) == 1
        and durations is None
        and width is None
        and height is None
        and fps is None
    )

    if fast_copy:
        single_src = clip_infos[0]['path']
        if not want_audio:
            core.run([ffmpeg, '-v', 'error', '-nostdin', '-n', '-i', single_src, '-c:v', 'copy', '-an', '-movflags', '+faststart', str(master_path)], timeout=180)
        else:
            try:
                core.run([
                    ffmpeg, '-v', 'error', '-nostdin', '-n',
                    '-i', single_src, '-i', src_info['path'],
                    '-map', '0:v:0', '-map', '1:a:0',
                    '-c:v', 'copy', '-c:a', 'copy', '-shortest',
                    '-movflags', '+faststart', str(master_path),
                ], timeout=180)
            except ValueError:
                if master_path.exists():
                    master_path.unlink()
                core.run([
                    ffmpeg, '-v', 'error', '-nostdin', '-n',
                    '-i', single_src, '-i', src_info['path'],
                    '-map', '0:v:0', '-map', '1:a:0',
                    '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-shortest',
                    '-movflags', '+faststart', str(master_path),
                ], timeout=180)
    else:
        base_fps = float(fps) if fps else (float(clip_infos[0].get('fps') or 24.0))
        tw = int(width) if width else int(clip_infos[0]['width'])
        th = int(height) if height else int(clip_infos[0]['height'])
        tw += tw % 2
        th += th % 2
        filters = []
        inputs = []
        total_dur = sum(target_durs)
        for i, (ci, td) in enumerate(zip(clip_infos, target_durs)):
            inputs.extend(['-i', ci['path']])
            scale_factor = td / max(0.01, float(ci['duration']))
            filters.append(
                f'[{i}:v:0]fps={base_fps:.6g},'
                f'scale={tw}:{th}:force_original_aspect_ratio=decrease,'
                f'pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:color=0x202020,setsar=1,'
                f'setpts=({scale_factor:.9f})*(PTS-STARTPTS),'
                f'trim=duration={td:.6f},setpts=PTS-STARTPTS[v{i}]'
            )
        concat_inputs = ''.join(f'[v{i}]' for i in range(len(clip_infos)))
        filters.append(f'{concat_inputs}concat=n={len(clip_infos)}:v=1:a=0[vout]')
        cmd = [ffmpeg, '-v', 'error', '-nostdin', '-n', *inputs]
        if want_audio:
            audio_idx = len(clip_infos)
            cmd.extend(['-i', src_info['path']])
        cmd.extend(['-filter_complex', ';'.join(filters), '-map', '[vout]'])
        if want_audio:
            cmd.extend(['-map', f'{audio_idx}:a:0', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-t', f'{total_dur:.6f}'])
        else:
            cmd.append('-an')
        cmd.extend([
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
            '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(master_path),
        ])
        core.run(cmd, timeout=300)

    core.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(master_path), '-f', 'null', '-'], timeout=180)
    master_info = core.probe(master_path)

    compare_path = None
    if compare:
        compare_path = out / 'compare_side_by_side.mp4'
        sh = int(src_info['height']) + (int(src_info['height']) % 2)
        cmp_fps = float(src_info.get('fps') or 30.0)
        cmp_filter = (
            f'[0:v:0]fps={cmp_fps:.6g},scale=-2:{sh},setsar=1[left];'
            f'[1:v:0]fps={cmp_fps:.6g},scale=-2:{sh},setsar=1[right];'
            '[left][right]hstack=inputs=2,pad=ceil(iw/2)*2:ceil(ih/2)*2[v]'
        )
        cmp_cmd = [
            ffmpeg, '-v', 'error', '-nostdin', '-n',
            '-i', src_info['path'], '-i', str(master_path),
            '-filter_complex', cmp_filter, '-map', '[v]',
        ]
        if want_audio:
            cmp_cmd.extend(['-map', '0:a:0', '-c:a', 'aac', '-b:a', '160k', '-ar', '48000', '-shortest'])
        else:
            cmp_cmd.append('-an')
        cmp_cmd.extend([
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '19',
            '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(compare_path),
        ])
        core.run(cmp_cmd, timeout=300)
        core.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(compare_path), '-f', 'null', '-'], timeout=180)

    sheet_path = None
    if contact_sheet:
        sheet_path = out / 'contact_sheet.jpg'
        mdur = max(0.5, float(master_info['duration']))
        sample_fps = 16.0 / mdur
        core.run([
            ffmpeg, '-v', 'error', '-nostdin', '-n', '-i', str(master_path),
            '-vf', f'fps={sample_fps:.6f},scale=320:-2,tile=4x4',
            '-frames:v', '1', '-q:v', '3', str(sheet_path),
        ], timeout=120)

    report = {
        'status': 'passed',
        'master': str(master_path),
        'master_sha256': file_hash.sha256(master_path),
        'width': master_info['width'],
        'height': master_info['height'],
        'fps': master_info['fps'],
        'duration': master_info['duration'],
        'has_audio': master_info['has_audio'],
        'strict_decode': 'passed',
        'clips_count': len(clip_infos),
        'target_durations': target_durs,
        'compare_video': str(compare_path) if compare_path else None,
        'compare_sha256': file_hash.sha256(compare_path) if compare_path else None,
        'contact_sheet': str(sheet_path) if sheet_path else None,
    }
    core.write_json(out / 'assemble_report.json', report)
    return report


# ---------------------------------------------------------------------------
# Subcommand 4: photo-grid (Single-photo perspective calibration overlay)
# ---------------------------------------------------------------------------

def render_photo_grid(input_path, out_path, *, draw_lines=True):
    src = Path(input_path).resolve()
    img = _read_bgr_unicode(src)
    h, w = img.shape[:2]
    vis = img.copy()

    diag_count = 0
    if draw_lines:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 60, 180, apertureSize=3)
        segs = cv2.HoughLinesP(
            edges, 1, np.pi / 180.0, threshold=90,
            minLineLength=max(20, int(min(h, w) * 0.18)), maxLineGap=14,
        )
        if segs is not None:
            for x1, y1, x2, y2 in np.asarray(segs).reshape(-1, 4):
                ang = abs(math.degrees(math.atan2(y2 - y1, x2 - x1)))
                if (8.0 < ang < 82.0) or (98.0 < ang < 172.0):
                    cv2.line(vis, (int(x1), int(y1)), (int(x2), int(y2)), (90, 200, 255), 1, cv2.LINE_AA)
                    diag_count += 1

    for i in range(1, 10):
        color = (255, 255, 255) if i != 5 else (0, 255, 255)
        thick = 1 if i != 5 else 2
        cv2.line(vis, (int(w * i / 10), 0), (int(w * i / 10), h), color, thick, cv2.LINE_AA)
        cv2.line(vis, (0, int(h * i / 10)), (w, int(h * i / 10)), color, thick, cv2.LINE_AA)
    for i in (1, 2):
        cv2.line(vis, (int(w * i / 3), 0), (int(w * i / 3), h), (0, 255, 0), 1, cv2.LINE_AA)
        cv2.line(vis, (0, int(h * i / 3)), (w, int(h * i / 3)), (0, 255, 0), 1, cv2.LINE_AA)
    scale_font = max(0.35, min(h, w) / 1400.0)
    for i in range(1, 10):
        cv2.putText(vis, f'{i/10:.1f}', (6, max(18, int(h * i / 10) - 6)), cv2.FONT_HERSHEY_SIMPLEX, scale_font, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(vis, f'{i/10:.1f}', (int(w * i / 10) + 6, 26), cv2.FONT_HERSHEY_SIMPLEX, scale_font, (255, 255, 255), 1, cv2.LINE_AA)

    written = _write_image_unicode(out_path, vis)
    return {
        'status': 'passed',
        'input': str(src),
        'out': written,
        'width': w,
        'height': h,
        'diagonal_lines_drawn': diag_count,
        'reading_guide': [
            '1. Extend wall/ceiling edge lines (cyan=0.5 center, yellow lines are texture-sensitive reference only) to read vanishing-point y: y=0.50 level, y<0.50 low-angle tilt-up, y>0.50 high-angle.',
            '2. Horizon line y passes through standing subjects at exact camera height (waist=1.0m, eyes=1.6m).',
            '3. Calibrate real meters with known objects (human 1.7m, door 2.1m, car 1.5m, story 3.0m).',
            '4. Start with lens guess (interior 24-35mm, street 28-50mm, portrait 50-85mm) and converge in 2-3 `render --mode preview` iterations.',
        ],
    }


# ---------------------------------------------------------------------------
# Subcommand 5: scaffold (Starter scene.json templates, all 0-red verified)
# ---------------------------------------------------------------------------

def _template_multicam():
    return {
        'meta': {
            'name': '多机位切换 · 巷战/追逐示范',
            'duration': 12,
            'fps': 30,
            'aspect': '16:9',
            'hero': 'hero',
            'seed': 20260817,
            'heroRole': '穿黑色风衣的侦探',
            'propMap': '浅灰大方块对应两侧砖墙楼房，细柱对应路灯',
            'sceneDesc': '阴雨黄昏的老城区窄巷，湿润青石地面反光，两侧三层红砖建筑与街灯排列',
            'style': '《银翼杀手2049》冷暖对比光效，ARRI Alexa 35mm',
        },
        'world': {
            'background': '0x1a1c20',
            'fog': [14, 58],
            'ground': {'type': 'plane', 'size': 400, 'color': 'ground'},
            'light': {'pos': [-14, 24, 10], 'intensity': 2.2, 'ambient': 0.9, 'shadowRange': 45},
            'props': [
                {'shape': 'box', 'size': [6, 12, 8], 'color': 'env', 'layout': {'type': 'scatter', 'count': 12, 'area': [28, 42], 'corridor': 5.5}},
                {'shape': 'cylinder', 'r': 0.18, 'h': 4.5, 'color': 'dark', 'layout': {'type': 'line', 'count': 6, 'from': [-4.2, 0, 10], 'to': [-4.2, 0, -20]}},
            ],
        },
        'subjects': [{
            'id': 'hero', 'shape': 'human', 'height': 1.78, 'color': 'hero', 'faceAlongPath': True,
            'path': [
                {'t': 0, 'p': [0.3, 0, 9], 'ease': 'out'},
                {'t': 5, 'p': [0.1, 0, 1], 'ease': 'linear'},
                {'t': 12, 'p': [-0.2, 0, -14], 'ease': 'inOut'},
            ],
        }],
        'shots': [
            {'t': [0, 4], 'rig': 'follow', 'target': 'hero', 'lag': 2.1, 'height': 1.5, 'lens': 28, 'shake': {'amp': 0.02, 'freq': 1.1}, 'action': '侦探在雨中快步沿窄巷深入，风衣下摆随步伐摆动'},
            {'t': [4, 7.5], 'rig': 'lead', 'target': 'hero', 'lead': 3.4, 'height': [1.4, 1.2], 'lens': 35, 'action': '他警觉抬头望向巷子深处，脚步保持节奏未停'},
            {'t': [7.5, 10], 'rig': 'orbit', 'target': 'hero', 'radius': [4.2, 3.4], 'height': [1.6, 2.0], 'angle': [210, 320], 'lens': 50, 'ease': 'linear', 'action': '他放慢脚步，侧身回头确认巷口动静'},
            {'t': [10, 12], 'rig': 'crane', 'from': [3.5, 2.4, -7], 'to': [0.5, 12, 3], 'lookAt': 'hero', 'lens': 24, 'action': '他继续向深巷推进，整条窄巷的纵深随升降机位展开'},
        ],
    }


def _template_topdown_formation():
    return {
        'meta': {
            'name': '俯拍队形 · topdown 示范',
            'duration': 8,
            'fps': 30,
            'aspect': '16:9',
            'hero': 'd1',
            'formationRadius': 6.2,
            'seed': 424242,
            'heroRole': '居中领舞的红衣主角',
            'propMap': '外围灰柱对应围观群演圈层',
            'sceneDesc': '圆形开放石质舞台广场，顶光与柔和环境补光照亮环形队列',
            'style': '《爱乐之城》经典歌舞片调度，ARRI Alexa',
        },
        'world': {
            'background': '0x141519',
            'ground': {'type': 'disc', 'size': 14, 'color': 'ground'},
            'light': {'pos': [0, 30, 6], 'intensity': 2.5, 'ambient': 1.0, 'shadowRange': 24},
            'props': [
                {'shape': 'cylinder', 'r': 0.45, 'h': 1.7, 'color': 'crowd', 'layout': {'type': 'ring', 'count': 18, 'radius': 5.8}},
                {'shape': 'box', 'size': [1.2, 0.3, 8], 'color': 'env', 'pos': [8.0, 0, 0]},
            ],
        },
        'subjects': [{
            'id': 'd1', 'shape': 'human', 'height': 1.72, 'color': 'hero', 'skirt': 0.72, 'faceAlongPath': False, 'yaw': 0,
            'path': [{'t': 0, 'p': [0, 0, 0]}, {'t': 8, 'p': [0, 0, 0]}],
        }],
        'shots': [{
            't': [0, 8], 'rig': 'topdown', 'center': 'd1', 'height': [15, 20], 'spin': [0, 120], 'lens': 24, 'ease': 'linear',
            'action': '领舞者位于圆心旋转亮相，机位垂直俯拍同步缓缓升起并逆时针旋转展开整圈队形',
        }],
    }


def _template_photo_corridor():
    return {
        'meta': {
            'name': '照片反解 · 走廊示范',
            'duration': 10,
            'fps': 30,
            'aspect': '16:9',
            'hero': 'boy',
            'seed': 20260817,
            'sourcePhoto': 'corridor.jpg',
            'solvedFrom': '网格读数：灭点 y≈0.51 → 水平机位；地平线穿下半幅 → 机位高 1.0m；两侧墙脚底边出画 + 走廊宽 3.2m → 焦距 28mm',
            'heroRole': '走向走廊深处的少年',
            'propMap': '两侧白墙与门框、壁灯球体对应酒店长廊结构',
            'sceneDesc': '对称酒店长廊，暖色壁灯沿墙规律排列，深色房门嵌于两侧墙体',
            'style': '《闪灵》一点透视对称走廊，ARRI Alexa 28mm',
        },
        'world': {
            'background': '0x1a1c20',
            'fog': [12, 42],
            'ground': {'type': 'plane', 'size': 120, 'color': 'ground'},
            'light': {'pos': [-6, 12, 6], 'intensity': 1.9, 'ambient': 1.0, 'shadowRange': 28},
            'props': [
                {'shape': 'box', 'size': [0.3, 3.0, 30], 'pos': [-1.75, 0, -13], 'color': 'env'},
                {'shape': 'box', 'size': [0.3, 3.0, 30], 'pos': [1.75, 0, -13], 'color': 'env'},
                {'shape': 'box', 'size': [3.5, 0.14, 30], 'pos': [0, 3.0, -13], 'color': 'env'},
                {'shape': 'box', 'size': [3.5, 3.0, 0.3], 'pos': [0, 0, -28], 'color': 'dark'},
                {'shape': 'box', 'size': [0.1, 2.1, 1.0], 'color': 'dark', 'layout': {'type': 'line', 'count': 7, 'from': [-1.58, 0, -1], 'to': [-1.58, 0, -25]}},
                {'shape': 'box', 'size': [0.1, 2.1, 1.0], 'color': 'dark', 'layout': {'type': 'line', 'count': 7, 'from': [1.58, 0, -1], 'to': [1.58, 0, -25]}},
                {'shape': 'sphere', 'r': 0.17, 'color': 'env', 'layout': {'type': 'line', 'count': 7, 'from': [-1.5, 1.73, -3], 'to': [-1.5, 1.73, -27]}},
                {'shape': 'sphere', 'r': 0.17, 'color': 'env', 'layout': {'type': 'line', 'count': 7, 'from': [1.5, 1.73, -3], 'to': [1.5, 1.73, -27]}},
            ],
        },
        'subjects': [{
            'id': 'boy', 'shape': 'human', 'height': 1.35, 'color': 'hero', 'faceAlongPath': True,
            'path': [{'t': 0, 'p': [0, 0, -3], 'ease': 'linear'}, {'t': 10, 'p': [0, 0, -21], 'ease': 'linear'}],
        }],
        'shots': [{
            't': [0, 10], 'rig': 'static', 'pos': [0, 1.0, 2], 'lookAt': [0, 1.05, -20], 'lens': 28,
            'action': '少年匀速沿着长廊中轴线向远端房门走去，背影随透视逐渐缩小',
        }],
    }


def scaffold_scene(template, out_path):
    templates = {
        'multicam': _template_multicam,
        'topdown_formation': _template_topdown_formation,
        'photo_corridor': _template_photo_corridor,
    }
    if template not in templates:
        raise ValueError(f'Unknown template: {template}')
    scene = templates[template]()
    written = _write_new_file(out_path, json.dumps(scene, ensure_ascii=False, indent=2) + '\n')
    return {'status': 'passed', 'template': template, 'out': written, 'meta': scene['meta']}


# ---------------------------------------------------------------------------
# Subcommand 6: probe (Pre-render mathematical & geometric gate)
# ---------------------------------------------------------------------------

def _to_ranges(frames, fps):
    if not frames:
        return ''
    out = []
    s = p = frames[0]
    for f in frames[1:]:
        if f == p + 1:
            p = f
            continue
        out.append((s, p))
        s = p = f
    out.append((s, p))
    return '、'.join(f'{a / fps:.2f}–{b / fps:.2f}s' for a, b in out)


def _in_shot(row, shot, idx, total_shots):
    t = row['time']
    t0, t1 = shot['t']
    return t >= t0 and (t <= t1 if idx == total_shots - 1 else t < t1)


def _visible_height_at_pt(pt, cam):
    d = math.hypot(pt[0] - cam['pos'][0], pt[1] - cam['pos'][1], pt[2] - cam['pos'][2])
    return 2.0 * d * math.tan(math.radians(cam['fovY']) / 2.0)


def probe_scene(scene, *, label='scene.json', verbose=False):
    meta = scene.get('meta') or {}
    dur = float(meta['duration'])
    fps = float(meta.get('fps') or 30)
    hero_id = meta.get('hero') or ((scene.get('subjects') or [{}])[0].get('id'))

    issues = []
    notes = []

    def bad(msg):
        issues.append({'level': 'red', 'icon': '🔴', 'msg': msg})

    def warn(msg):
        issues.append({'level': 'yellow', 'icon': '🟡', 'msg': msg})

    try:
        _, _, aspect = resolve_aspect_size(meta)
    except ValueError as exc:
        bad(str(exc))
        aw, ah = _parse_aspect(meta.get('aspect') or '16:9')
        aspect = aw / ah

    if abs((dur * fps) - round(dur * fps)) > 1e-6:
        bad(f'duration×fps = {dur * fps} 不是整数帧，请调整 duration 或 fps')
    shots = scene.get('shots') or []
    if not shots:
        bad('没有 shots，白模不知道相机在哪')
    for i, s in enumerate(shots):
        if s['t'][1] <= s['t'][0]:
            bad(f'shot#{i + 1} 时间区间非法 {s["t"]}')
        if s.get('rig', 'static') not in VALID_RIGS:
            bad(f'shot#{i + 1} 使用未知 rig: {s.get("rig")}')
        if i > 0 and abs(s['t'][0] - shots[i - 1]['t'][1]) > 1e-6:
            warn(f'shot#{i} 结束 {shots[i - 1]["t"][1]}s 与 shot#{i + 1} 开始 {s["t"][0]}s 不接续')
    if shots and abs(shots[-1]['t'][1] - dur) > 1e-6:
        warn(f'最后一个 shot 在 {shots[-1]["t"][1]}s 结束，但全片 {dur}s')
    if shots and shots[0]['t'][0] != 0:
        warn(f'第一个 shot 从 {shots[0]["t"][0]}s 才开始')

    if any(i['level'] == 'red' for i in issues) and not shots:
        return {
            'status': 'failed', 'red_count': sum(1 for x in issues if x['level'] == 'red'),
            'yellow_count': sum(1 for x in issues if x['level'] == 'yellow'),
            'issues': issues, 'notes': notes, 'shots_table': [], 'cuts': [],
            'markdown': '\n'.join(f"- {x['icon']} {x['msg']}" for x in issues),
        }

    n_frames = max(1, round(dur * fps))
    rows = []
    for f in range(n_frames + 1):
        t = f / fps
        ct = min(t, dur)
        cam = solve_at(scene, ct)
        hero = subject_at(scene, hero_id, ct) if hero_id else None
        p_cen = p_foot = p_head = None
        dist = height_frac = in_frame = None
        if hero:
            p_foot = project_point(hero['foot'], cam, aspect)
            p_head = project_point(hero['head'], cam, aspect)
            p_cen = project_point(hero['center'], cam, aspect)
            dist = math.hypot(
                hero['center'][0] - cam['pos'][0],
                hero['center'][1] - cam['pos'][1],
                hero['center'][2] - cam['pos'][2],
            )
            w = hero['height'] * 0.26
            vis = []
            for dx in (-w / 2.0, w / 2.0):
                for dz in (-w / 2.0, w / 2.0):
                    for dy in (0.0, hero['height']):
                        pt = project_point([hero['foot'][0] + dx, hero['foot'][1] + dy, hero['foot'][2] + dz], cam, aspect)
                        if not pt['behind']:
                            vis.append(pt)
            if vis:
                dy_s = max(c['y'] for c in vis) - min(c['y'] for c in vis)
                dx_s = max(c['x'] for c in vis) - min(c['x'] for c in vis)
                height_frac = max(dy_s, dx_s) / 2.0
            else:
                height_frac = 0.0
            in_frame = (not p_cen['behind']) and abs(p_cen['x']) <= 1.0 and abs(p_cen['y']) <= 1.0
        rows.append({
            'f': f, 'time': t, 'cam': cam, 'hero': hero,
            'pCen': p_cen, 'pFoot': p_foot, 'pHead': p_head,
            'dist': dist, 'heightFrac': height_frac, 'inFrame': in_frame,
            'rig': cam['shot'].get('rig') or 'static',
        })

    # 1. Hero out of frame
    if hero_id:
        out_rows = [r for r in rows if not r['inFrame'] and r['rig'] not in ('pov', 'pan')]
        pan_out = [r for r in rows if not r['inFrame'] and r['rig'] == 'pan']
        if pan_out:
            notes.append(f'摇摄段 {_to_ranges([r["f"] for r in pan_out], fps)} 主体不在画内（若是有意空镜起手则正常）')
        if out_rows:
            pct = len(out_rows) / len(rows)
            msg = f'主体「{hero_id}」有 {pct * 100:.1f}% 的时间在画外：{_to_ranges([r["f"] for r in out_rows], fps)}'
            (bad if pct > 0.05 else warn)(msg)

    # 2. Hero too small + no move
    if hero_id:
        for i, s in enumerate(shots):
            if s.get('rig') == 'pov':
                continue
            rs = [r for r in rows if _in_shot(r, s, i, len(shots)) and r['hero']]
            if not rs:
                continue
            avg_h = sum(r['heightFrac'] for r in rs) / len(rs)
            p0, p1 = rs[0]['hero']['foot'], rs[-1]['hero']['foot']
            move = math.hypot(p1[0] - p0[0], p1[2] - p0[2]) / max(0.1, rs[0]['hero']['height'])
            formation_shot = (s.get('rig') == 'topdown') and bool(meta.get('formationRadius'))
            if avg_h < 0.10 and move < 0.5 and not formation_shot:
                bad(f'shot#{i + 1} ({s["t"][0]}-{s["t"][1]}s)：主体仅占画高 {avg_h * 100:.1f}%、位移 {move:.2f} 身高 —— AI 极易丢掉主体')
            elif formation_shot and avg_h < 0.10:
                notes.append(f'shot#{i + 1} 俯拍队形单体占高 {avg_h * 100:.1f}%（需确认队形整体信号清晰）')
            elif avg_h < 0.10:
                warn(f'shot#{i + 1}：主体平均仅占画高 {avg_h * 100:.1f}%（<10%），建议拉近')

    # 2b. Secondary actors out-of-frame or screen overlap
    actors = [s for s in (scene.get('subjects') or []) if s.get('shape', 'human') == 'human' and s.get('id') != hero_id]
    for a in actors:
        out_f, ov_f = [], []
        for r in rows:
            if not r['hero']:
                continue
            other = subject_at(scene, a['id'], min(r['time'], dur))
            p = project_point(other['center'], r['cam'], aspect)
            if p['behind'] or abs(p['x']) > 1.0 or abs(p['y']) > 1.0:
                out_f.append(r['f'])
                continue
            d_pix = abs(p['x'] - r['pCen']['x']) / 2.0 * (aspect if aspect > 1.0 else 1.0)
            body_frac = (other['height'] * 0.26) / max(0.01, _visible_height_at_pt(other['center'], r['cam']))
            if not r['pCen']['behind'] and d_pix < body_frac * 0.9:
                ov_f.append(r['f'])
        if out_f:
            pct = len(out_f) / len(rows)
            edge = any((f / fps < 0.5 or f / fps > dur - 0.5) for f in out_f)
            msg = f'配角「{a["id"]}」有 {pct * 100:.1f}% 时间在画外：{_to_ranges(out_f, fps)}' + ('（落在首尾 0.5s 关键帧）' if edge else '')
            (bad if (pct > 0.05 or edge) else warn)(msg)
        if len(ov_f) > len(rows) * 0.06:
            bad(f'「{a["id"]}」与主体在画面上重叠：{_to_ranges(ov_f, fps)} —— 相机落在两人连线方向上，建议错开环绕角或对角站位')
        elif ov_f:
            notes.append(f'「{a["id"]}」与主体短暂重叠：{_to_ranges(ov_f, fps)}')

    # 3 & 3b. Camera floor / proximity / inside solid box
    low_cam = [r['f'] for r in rows if r['cam']['pos'][1] < 0.35]
    too_close = [r['f'] for r in rows if r['dist'] is not None and r['dist'] < 0.8 and r['rig'] != 'pov']
    if low_cam:
        warn(f'相机高度低于 0.35m：{_to_ranges(low_cam, fps)} —— 易拍出「地面洞」，建议 >=1.2m')
    if too_close:
        bad(f'相机距主体 <0.8m：{_to_ranges(too_close, fps)} —— 会穿模或糊成一片')

    boxes = []
    rand_fn = make_rand(meta.get('seed', 20260817))
    for spec in ((scene.get('world') or {}).get('props') or []):
        if spec.get('shape') != 'box' or not spec.get('size'):
            continue
        sx, sy, sz = spec['size']
        for pl in expand_placements(spec, rand_fn):
            p = pl['pos']
            boxes.append((p[0] - sx / 2.0, p[0] + sx / 2.0, p[1], p[1] + sy, p[2] - sz / 2.0, p[2] + sz / 2.0))
    inside_f = [
        r['f'] for r in rows
        if any(b[0] < r['cam']['pos'][0] < b[1] and b[2] < r['cam']['pos'][1] < b[3] and b[4] < r['cam']['pos'][2] < b[5] for b in boxes)
    ]
    if inside_f:
        bad(f'相机钻进实体内部：{_to_ranges(inside_f, fps)} —— 画面会被遮挡穿墙')

    # 4 & 5. Dead time & easing tail collapse
    shots_table = []
    for i, s in enumerate(shots):
        rs = [r for r in rows if _in_shot(r, s, i, len(shots))]
        cam_move = 0.0
        hero_move = 0.0
        for k in range(1, len(rs)):
            a, b = rs[k - 1]['cam']['pos'], rs[k]['cam']['pos']
            cam_move += math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
            if hero_id and rs[k]['hero'] and rs[k - 1]['hero']:
                ha, hb = rs[k - 1]['hero']['foot'], rs[k]['hero']['foot']
                hero_move += math.hypot(hb[0] - ha[0], hb[2] - ha[2])
        fov_change = abs(rs[-1]['cam']['mm'] - rs[0]['cam']['mm']) if rs else 0.0
        sdur = float(s['t'][1] - s['t'][0])
        cam_still = (cam_move / sdur < 0.15) and (fov_change < 3.0)
        hero_still = bool(hero_id) and (hero_move / sdur < 0.15)
        if cam_still and hero_still:
            bad(f'shot#{i + 1} ({s["t"][0]}-{s["t"][1]}s) 是死时间：相机仅走 {cam_move:.2f}m、主体仅走 {hero_move:.2f}m，等于没给 AI 运动信号')
        elif cam_still and s.get('rig', 'static') not in ('static', 'zoom', 'pan'):
            notes.append(f'shot#{i + 1} 相机基本不动（{cam_move:.2f}m/{sdur:.1f}s），主体有位移则成立')

        if len(rs) >= 10:
            q = []
            for k in range(5):
                ra = rs[math.floor((len(rs) - 1) * k / 5)]
                rb = rs[math.floor((len(rs) - 1) * (k + 1) / 5)]
                q.append(math.hypot(rb['cam']['pos'][0] - ra['cam']['pos'][0], rb['cam']['pos'][1] - ra['cam']['pos'][1], rb['cam']['pos'][2] - ra['cam']['pos'][2]))
            q_sum = sum(q)
            if q_sum >= 0.3:
                pcts = [v / q_sum * 100.0 for v in q]
                if pcts[4] < 8.0:
                    warn(f'shot#{i + 1} 相机末段几乎停滞（五等分贡献 {"/".join(f"{p:.0f}" for p in pcts)}%）—— 缓动吃掉尾巴，建议调终点')
                if verbose:
                    notes.append(f'shot#{i + 1} 相机速度五等分：{" / ".join(f"{p:.1f}" for p in pcts)}%')

        avg_frac = f"{(sum(r['heightFrac'] for r in rs) / len(rs) * 100):.1f}%" if (hero_id and rs) else '—'
        mm_str = f'{s["lens"][0]}→{s["lens"][1]}mm' if isinstance(s.get('lens'), (list, tuple)) else f'{s.get("lens", 35)}mm'
        shots_table.append({
            'index': i + 1, 't': s['t'], 'rig': s.get('rig', 'static'),
            'lens': mm_str, 'hero_height_pct': avg_frac, 'cam_move_m': round(cam_move, 2),
        })

    # 6. Topdown formation coverage
    if meta.get('formationRadius'):
        rad = float(meta['formationRadius'])
        for i, s in enumerate(shots):
            if s.get('rig') != 'topdown':
                continue
            rs = [r for r in rows if _in_shot(r, s, i, len(shots))]
            cropped = False
            for r in rs:
                half_v = visible_height_at(r['cam']['pos'][1], r['cam']['fovY']) / 2.0
                half_h = half_v * aspect
                if min(half_v, half_h) < rad:
                    cropped = True
                    break
            if cropped:
                bad(f'topdown shot#{i + 1} ({s["t"][0]}-{s["t"][1]}s)：队形半径 {rad}m 超出画面覆盖，请抬高机位或换更广焦段')

    cuts = [round(float(s['t'][0]), 3) for s in shots[1:]]
    reds = sum(1 for x in issues if x['level'] == 'red')
    yellows = sum(1 for x in issues if x['level'] == 'yellow')
    md = [
        f'# 白模体检 · {meta.get("name", label)}',
        '',
        f'时长 {dur}s / {int(fps)}fps / {n_frames} 帧 · 画幅 {meta.get("aspect", "16:9")} · 主体「{hero_id or "无"}」',
        f'镜头 {len(shots)} 个' + (f' · 硬切点 {" / ".join(f"{c:.3f}s" for c in cuts)}' if cuts else '（一镜到底）'),
        '',
        '| # | 时间 | rig | 焦距 | 主体占画高 | 相机位移 |',
        '|---|---|---|---|---|---|',
    ]
    for row in shots_table:
        md.append(f'| {row["index"]} | {row["t"][0]}–{row["t"][1]}s | {row["rig"]} | {row["lens"]} | {row["hero_height_pct"]} | {row["cam_move_m"]:.1f}m |')
    if issues:
        md.extend(['', '## 问题', ''])
        md.extend(f'- {x["icon"]} {x["msg"]}' for x in issues)
    if notes:
        md.extend(['', '## 备注', ''])
        md.extend(f'- {n}' for n in notes)
    md.extend(['', f'**{reds} 个 🔴 必须修掉再渲。**' if reds else '**无 🔴。可以渲染，渲完仍需抽帧目视核验。**'])

    return {
        'status': 'failed' if reds else 'passed',
        'red_count': reds,
        'yellow_count': yellows,
        'issues': issues,
        'notes': notes,
        'shots_table': shots_table,
        'cuts': cuts,
        'markdown': '\n'.join(md),
    }


# ---------------------------------------------------------------------------
# Subcommand 7: prompt (Compile scene.json measured camera facts + prompt)
# ---------------------------------------------------------------------------

def _shot_size(frac):
    if frac >= 1.3:
        return '特写'
    if frac >= 1.0:
        return '近景'
    if frac >= 0.7:
        return '中近景'
    if frac >= 0.45:
        return '中景'
    if frac >= 0.2:
        return '全景'
    if frac >= 0.08:
        return '远景'
    return '大远景'


def _lens_word(mm):
    if mm <= 20:
        return '超广角'
    if mm <= 30:
        return '广角'
    if mm <= 45:
        return '标准'
    if mm <= 70:
        return '中长焦'
    if mm <= 105:
        return '长焦'
    return '超长焦'


def compile_scene_prompt(scene, *, platform='seedance'):
    meta = scene.get('meta') or {}
    dur = float(meta['duration'])
    fps = float(meta.get('fps') or 30)
    aspect_str = meta.get('aspect') or '16:9'
    _, _, aspect = resolve_aspect_size(meta)
    hero_id = meta.get('hero') or ((scene.get('subjects') or [{}])[0].get('id'))

    def _measure(time):
        cam = solve_at(scene, time)
        hero = subject_at(scene, hero_id, time) if hero_id else None
        dist = pitch = None
        frac = 0.0
        if hero:
            dx = hero['aim'][0] - cam['pos'][0]
            dy = hero['aim'][1] - cam['pos'][1]
            dz = hero['aim'][2] - cam['pos'][2]
            dist = math.hypot(dx, dy, dz)
            flat = math.hypot(dx, dz)
            pitch = math.degrees(math.atan2(cam['pos'][1] - hero['aim'][1], flat))
            w = hero['height'] * 0.26
            vis = []
            for ox in (-w / 2.0, w / 2.0):
                for oz in (-w / 2.0, w / 2.0):
                    for oy in (0.0, hero['height']):
                        pt = project_point([hero['foot'][0] + ox, hero['foot'][1] + oy, hero['foot'][2] + oz], cam, aspect)
                        if not pt['behind']:
                            vis.append(pt)
            if vis:
                frac = max(max(c['y'] for c in vis) - min(c['y'] for c in vis), max(c['x'] for c in vis) - min(c['x'] for c in vis)) / 2.0
        return {'cam': cam, 'hero': hero, 'dist': dist, 'frac': frac, 'pitch': pitch, 'mm': cam['mm'], 'height': cam['pos'][1]}

    def _describe(s, a, b):
        d0, d1 = a['dist'], b['dist']
        near = lambda x: '?' if x is None else f'{x:.1f}'
        dh = b['height'] - a['height']
        rig = s.get('rig', 'static')
        parts = []
        if rig == 'static':
            parts.append(f'机位固定不动（离地 {near(a["height"])} 米），构图不变，主体在画面内运动')
        elif rig == 'pan':
            parts.append('机位不动，镜头从一侧摇向主体，摇摄过程中主体进入画内')
        elif rig == 'zoom':
            parts.append(f'机位不动，焦距从 {a["mm"]:.0f}mm {"推到" if b["mm"] > a["mm"] else "拉到"} {b["mm"]:.0f}mm（原地变焦，透视关系保持不变）')
        elif rig == 'dolly':
            parts.append(f'镜头沿直线{"向主体推进" if (d1 or 0) < (d0 or 0) else "后撤拉开"}，距主体从 {near(d0)} 米变为 {near(d1)} 米，焦距固定 {a["mm"]:.0f}mm')
        elif rig == 'follow':
            parts.append(f'镜头在主体身后约 {near(d0)} 米处贴身跟随，与主体同速前进')
            if d0 is not None and d1 is not None and abs(d1 - d0) > 0.6:
                parts.append(f'跟随距离从 {near(d0)} 米{"拉开到" if d1 > d0 else "缩短到"} {near(d1)} 米')
            if abs(dh) > 0.3:
                parts.append(f'机位从离地 {near(a["height"])} 米{"升到" if dh > 0 else "降到"} {near(b["height"])} 米')
        elif rig == 'lead':
            parts.append(f'镜头在主体前方约 {near(d0)} 米处倒退跟拍，主体正面朝向镜头')
        elif rig == 'orbit':
            ang = s.get('angle', [90, 270]) if isinstance(s.get('angle'), (list, tuple)) else [90, 270]
            sweep = abs(ang[1] - ang[0])
            direction = '顺时针' if ang[1] > ang[0] else '逆时针'
            parts.append(f'镜头以 {near(d0)} 米半径绕主体{direction}环绕 {sweep:.0f} 度，角速度恒定')
            if d0 is not None and d1 is not None and abs(d1 - d0) > 0.5:
                parts.append(f'环绕半径同时{"收到" if d1 < d0 else "放到"} {near(d1)} 米')
        elif rig == 'crane':
            parts.append(f'镜头从离地 {near(a["height"])} 米{"升到" if dh > 0 else "降到"} {near(b["height"])} 米，俯角从 {a["pitch"]:.0f}° 变为 {b["pitch"]:.0f}°，全程锁定主体')
        elif rig == 'drone':
            parts.append(f'高空镜头从 {near(a["height"])} 米{"爬升到" if dh > 0 else "下降到"} {near(b["height"])} 米，主体居中')
        elif rig == 'topdown':
            parts.append(f'严格垂直俯瞰（90° 正上方），机位从 {near(a["height"])} 米{"升到" if dh > 0 else "降到"} {near(b["height"])} 米')
            if s.get('spin'):
                parts.append(f'画面绕中心{"顺向" if s["spin"][1] > s["spin"][0] else "反向"}自转 {abs(s["spin"][1] - s["spin"][0])} 度')
        elif rig == 'pov':
            parts.append('主观视角，镜头架在主体视线高度随其一同前进')
        if s.get('shake'):
            parts.append('带轻微手持晃动')
        if s.get('roll'):
            parts.append(f'画面横滚 {abs(s["roll"][1] - s["roll"][0])} 度')
        return '，'.join(parts)

    shots = scene.get('shots') or []
    facts = []
    eps = 1.0 / fps
    for i, s in enumerate(shots):
        a = _measure(s['t'][0])
        b = _measure(max(s['t'][0], s['t'][1] - eps))
        h0 = subject_at(scene, hero_id, s['t'][0]) if hero_id else None
        h1 = subject_at(scene, hero_id, s['t'][1]) if hero_id else None
        move = math.hypot(h1['foot'][0] - h0['foot'][0], h1['foot'][2] - h0['foot'][2]) if (h0 and h1) else 0.0
        facts.append({
            'index': i + 1, 't': s['t'], 'rig': s.get('rig', 'static'),
            'size_a': _shot_size(a['frac']), 'size_b': _shot_size(b['frac']),
            'mm_a': round(a['mm'], 1), 'mm_b': round(b['mm'], 1),
            'dist_a': None if a['dist'] is None else round(a['dist'], 2),
            'dist_b': None if b['dist'] is None else round(b['dist'], 2),
            'height_a': round(a['height'], 2), 'height_b': round(b['height'], 2),
            'pitch_a': None if a['pitch'] is None else round(a['pitch'], 1),
            'pitch_b': None if b['pitch'] is None else round(b['pitch'], 1),
            'desc': _describe(s, a, b),
            'move_m': round(move, 2),
            'action': s.get('action'),
        })

    cuts = [float(s['t'][0]) for s in shots[1:]]
    one_take = len(cuts) == 0
    total_move = sum(f['move_m'] for f in facts)
    avg_speed = total_move / max(0.01, dur)
    moving_platform_warn = None
    if avg_speed > 4.5:
        moving_platform_warn = (
            f'主体平均速度 {avg_speed:.1f} m/s (>4.5 m/s) —— 这是移动平台场景（车/船/传送带），'
            '请在 prompt 中补充平台运动方向及沿途掠过景物。'
        )

    inherit_items = ['机位高度与运动路径', '与主体的距离变化', '主体的运动轨迹与时间节奏']
    rigs_used = {f['rig'] for f in facts}
    if 'orbit' in rigs_used:
        inherit_items.append('环绕角速度与累计转角')
    if rigs_used & {'crane', 'drone'}:
        inherit_items.append('抬升时机与幅度')
    if 'zoom' in rigs_used:
        inherit_items.append('焦距变化时机')
    if 'topdown' in rigs_used:
        inherit_items.append('垂直俯瞰角度与画面自转')
    if rigs_used & {'follow', 'lead'}:
        inherit_items.append('跟随速度与滞后距离')
    if not one_take:
        inherit_items.append('硬切时间点与各机位景别关系')

    wm_ref = '参考白模视频' if platform == 'flow' else '@白模1'
    img_ref = '材质参考图' if platform == 'flow' else '@图片1'
    hero_role = meta.get('heroRole') or '[主角是谁：一句话外形描述]'
    prop_map = meta.get('propMap') or '[白灰色几何体分别对应什么]'
    scene_desc = meta.get('sceneDesc') or '[场景定位：地点、时代、天气、光源、有没有别人]'
    style_desc = meta.get('style') or '[真实片名锚点 + 器材规格，如 ARRI Alexa / Kodak Vision3]'

    vp_lines = [
        f'成片严格保持 {dur:g} 秒，{aspect_str}，{"单镜头一镜到底，全程无剪切" if one_take else f"{len(shots)} 个机位 {len(cuts)} 次硬切，切点与 {wm_ref} 完全对齐"}。',
        '',
        f'以 {wm_ref} 为空间与运镜骨架：',
        f'参考 {wm_ref} 的：{"、".join(inherit_items)}；',
        f'不从 {wm_ref} 继承：材质、光线、色彩、几何体简陋造型、声音。',
        f'{wm_ref} 中的红色人形对应本片中的{hero_role}，{prop_map}。',
        '',
        f'参考 {img_ref} 的：材质质感、光比、色温、景深关系；',
        f'不从 {img_ref} 继承：构图、机位、任何物件的画面位置。',
        '',
        f'场景：{scene_desc}',
        '',
    ]
    for f in facts:
        cut_prefix = f'{f["t"][0]}s 硬切。' if (f['index'] > 1 and not one_take) else ''
        act = f['action'] or '[主体在这一段的具体动作]'
        vp_lines.append(f'{cut_prefix}{f["t"][0]}-{f["t"][1]}s：{f["desc"]}。{act}')
    vp_lines.extend([
        '',
        f'保持一致：保持{hero_role}的服装、体型与身份全片稳定；{"全程无剪切" if one_take else "硬切干脆利落，切点之外全程无剪切"}。',
        f'音效：{meta.get("sfx", "<主体动作声>，<环境底噪>")}。{meta.get("music", "无背景音乐。")}',
        f'画质：{style_desc}，无数字修饰，不做慢动作；避免白模塑料感，不做教学拆解，无箭头标签。',
    ])
    video_prompt = '\n'.join(vp_lines)

    r_cfg = meta.get('refImage') or {}
    r_size = REF_SIZES.get(aspect_str, '2560x1440')
    ref_lines = [
        f'{style_desc}。',
        f'{scene_desc}。',
        f'画面里{hero_role}，{r_cfg.get("scale", "[尺度参照物：门框/路灯/车辆高度]")}。',
        f'{r_cfg.get("atmosphere", "[大气介质：体积光柱 / 雨雾 / 悬浮尘埃]")}。',
        f'{r_cfg.get("lighting", "[戏剧性布光：低角度侧逆光 / 大光比 / 暖冷对比]")}。',
        f'{r_cfg.get("imperfection", "[实拍瑕疵：水渍 / 划痕 / 轻微镜头眩光]")}。',
        f'实拍照片质感（非CG渲染与概念插画），Kodak Vision3 胶片颗粒，高动态范围，完整填满 {aspect_str} 画幅无黑边。',
    ]
    ref_prompt = '\n'.join(ref_lines)

    md_lines = [
        f'# {meta.get("name", "白模")} · 运镜事实表与提示词草稿',
        '',
        '| # | 时间 | 景别 | 焦距 | 与主体距离 | 机位高度 | 俯角 | 运镜 |',
        '|---|---|---|---|---|---|---|---|',
    ]
    for f in facts:
        sz = f['size_a'] if f['size_a'] == f['size_b'] else f'{f["size_a"]}→{f["size_b"]}'
        mm = f'{f["mm_a"]:.0f}→{f["mm_b"]:.0f}mm' if abs(f['mm_b'] - f['mm_a']) > 1 else f'{f["mm_a"]:.0f}mm（{_lens_word(f["mm_a"])}）'
        da = '—' if f['dist_a'] is None else (f'{f["dist_a"]:.1f}→{f["dist_b"]:.1f}m' if abs(f['dist_b'] - f['dist_a']) > 0.4 else f'{f["dist_a"]:.1f}m')
        ha = f'{f["height_a"]:.1f}→{f["height_b"]:.1f}m' if abs(f['height_b'] - f['height_a']) > 0.3 else f'{f["height_a"]:.1f}m'
        pa = '—' if f['pitch_a'] is None else (f'{f["pitch_a"]:.0f}°→{f["pitch_b"]:.0f}°' if abs(f['pitch_b'] - f['pitch_a']) > 3 else f'{f["pitch_a"]:.0f}°')
        md_lines.append(f'| {f["index"]} | {f["t"][0]}–{f["t"][1]}s | {sz} | {mm} | {da} | {ha} | {pa} | {f["desc"]} |')
    if moving_platform_warn:
        md_lines.extend(['', f'⚠️ {moving_platform_warn}'])
    md_lines.extend(['', '## 视频提示词', '', '```text', video_prompt, '```', '', f'## 参考图提示词（建议尺寸 {r_size}）', '', '```text', ref_prompt, '```'])

    return {
        'status': 'passed',
        'platform': platform,
        'duration': dur,
        'aspect': aspect_str,
        'cuts': cuts,
        'total_hero_move_m': round(total_move, 2),
        'moving_platform_warning': moving_platform_warn,
        'facts_table': facts,
        'video_prompt': video_prompt,
        'ref_image_prompt': ref_prompt,
        'recommended_ref_size': r_size,
        'prompt_warnings': prompt_guard.lint_prompt(video_prompt, is_video=True),
        'markdown': '\n'.join(md_lines),
    }


# ---------------------------------------------------------------------------
# Subcommand 8: render (Offline WebGL HTML + HyperFrames snapshot / video + f0 fix)
# ---------------------------------------------------------------------------

def _to_hex_color(val, default_hex):
    if val is None:
        val = default_hex
    if isinstance(val, int):
        return f'0x{val:06x}'
    s = str(val).strip()
    if s.startswith('#'):
        return '0x' + s[1:]
    if s.lower().startswith('0x'):
        return '0x' + s[2:]
    return default_hex


_WEBGL_SOLVER_JS = r"""
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
const lerp3 = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
const seg = (t, a, b) => (b === a ? 1 : clamp((t - a) / (b - a), 0, 1));
const EASE = {
  linear: (t) => t,
  in: (t) => t * t,
  out: (t) => 1 - (1 - t) * (1 - t),
  inOut: (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2),
  outExpo: (t) => (t >= 1 ? 1 : 1 - Math.pow(2, -10 * t)),
};
const ease = (name, t) => (EASE[name] || EASE.inOut)(t);
function makeRand(seed = 20260817) {
  let s = seed >>> 0;
  return () => { s = (s * 1103515245 + 12345) & 0x7fffffff; return s / 0x7fffffff; };
}
const mmToFovY = (mm) => (2 * Math.atan(24 / (2 * mm)) * 180) / Math.PI;
function dirOf(path, i) {
  const a = path[i].p, b = path[i + 1].p;
  return [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
}
function samplePath(path, time) {
  if (!path || path.length === 0) return { p: [0, 0, 0], v: [0, 0, 0] };
  if (path.length === 1) return { p: path[0].p.slice(), v: [0, 0, 0] };
  const first = path[0], last = path[path.length - 1];
  if (time < first.t) {
    const b = path[1] ?? first;
    const dt = (b.t - first.t) || 1;
    const k = (time - first.t) / dt;
    return { p: [first.p[0] + (b.p[0] - first.p[0]) * k, first.p[1] + (b.p[1] - first.p[1]) * k, first.p[2] + (b.p[2] - first.p[2]) * k], v: dirOf(path, 0) };
  }
  if (time === first.t) return { p: first.p.slice(), v: dirOf(path, 0) };
  if (time >= last.t) return { p: last.p.slice(), v: dirOf(path, path.length - 2) };
  for (let i = 0; i < path.length - 1; i++) {
    const a = path[i], b = path[i + 1];
    if (time >= a.t && time <= b.t) {
      const t = ease(b.ease || a.ease || "inOut", seg(time, a.t, b.t));
      return { p: lerp3(a.p, b.p, t), v: dirOf(path, i) };
    }
  }
  return { p: last.p.slice(), v: [0, 0, 0] };
}
function yawAlongPath(v) {
  const [dx, , dz] = v;
  if (Math.abs(dx) < 1e-6 && Math.abs(dz) < 1e-6) return null;
  return Math.atan2(dx, dz);
}
function subjectAt(scene, id, time) {
  const s = (scene.subjects || []).find((x) => x.id === id);
  if (!s) return null;
  const { p, v } = samplePath(s.path, time);
  const h = s.height ?? 1.75;
  return {
    id, height: h, foot: p,
    center: [p[0], p[1] + h / 2, p[2]],
    head: [p[0], p[1] + h, p[2]],
    aim: [p[0], p[1] + h * 0.62, p[2]],
    yaw: s.faceAlongPath === false ? (s.yaw ?? 0) : (yawAlongPath(v) ?? s.yaw ?? 0),
  };
}
function resolveTarget(scene, target, time) {
  if (!target) return [0, 1, 0];
  if (Array.isArray(target)) return target;
  if (typeof target === "string") {
    const s = subjectAt(scene, target, time);
    return s ? s.aim : [0, 1, 0];
  }
  if (target.id) {
    const s = subjectAt(scene, target.id, time);
    const o = target.offset || [0, 0, 0];
    return s ? [s.aim[0] + o[0], s.aim[1] + o[1], s.aim[2] + o[2]] : o;
  }
  return [0, 1, 0];
}
function shakeOffset(time, sh) {
  if (!sh) return { pos: [0, 0, 0], aim: [0, 0, 0] };
  const a = sh.amp ?? 0.02, f = sh.freq ?? 1.1, ph = sh.phase ?? 0;
  const n = (k, m) => Math.sin(time * f * 2 * Math.PI * m + ph + k) * 0.6
                    + Math.sin(time * f * 2 * Math.PI * m * 2.7 + ph + k * 2) * 0.3
                    + Math.sin(time * f * 2 * Math.PI * m * 0.41 + ph + k * 3) * 0.1;
  return {
    pos: [n(0, 1) * a, n(1.7, 0.83) * a * 0.7, n(3.4, 1.19) * a],
    aim: [n(5.1, 0.61) * a * 1.8, n(6.8, 0.77) * a * 1.4, 0],
  };
}
function solveShot(scene, shot, time) {
  const [t0, t1] = shot.t;
  const t01 = ease(shot.ease || "inOut", seg(time, t0, t1));
  const lensAt = (l) => (Array.isArray(l) ? lerp(l[0], l[1], t01) : l);
  const pair = (v, d) => (Array.isArray(v) ? v : [v ?? d, v ?? d]);
  let pos, aim;
  const rig = shot.rig || "static";
  const tgt = () => resolveTarget(scene, shot.lookAt ?? shot.target, time);
  const mm = lensAt(shot.lens ?? 35);
  switch (rig) {
    case "static": case "zoom": pos = shot.pos.slice(); aim = tgt(); break;
    case "pan": pos = shot.pos.slice(); aim = lerp3(resolveTarget(scene, shot.from, time), resolveTarget(scene, shot.to, time), t01); break;
    case "dolly": case "crane": case "drone": pos = lerp3(shot.from, shot.to, t01); aim = tgt(); break;
    case "follow": {
      const s = subjectAt(scene, shot.target, time);
      const back = subjectAt(scene, shot.target, time - (shot.lag ?? 2));
      const h = pair(shot.height, 1.5);
      pos = [back.foot[0] + (shot.side ?? 0), lerp(h[0], h[1], t01), back.foot[2]];
      aim = s.aim.slice();
      break;
    }
    case "lead": {
      const s = subjectAt(scene, shot.target, time);
      const d = shot.lead ?? 3, h = pair(shot.height, 1.4);
      const fx = Math.sin(s.yaw), fz = Math.cos(s.yaw);
      pos = [s.foot[0] + fx * d, lerp(h[0], h[1], t01), s.foot[2] + fz * d];
      aim = s.aim.slice();
      break;
    }
    case "orbit": {
      const c = resolveTarget(scene, shot.center ?? shot.target, time);
      const r = pair(shot.radius, 6), h = pair(shot.height, 1.6), ang = pair(shot.angle, [90, 270]);
      const a = (lerp(ang[0], ang[1], t01) * Math.PI) / 180, rr = lerp(r[0], r[1], t01);
      pos = [c[0] + Math.cos(a) * rr, lerp(h[0], h[1], t01), c[2] + Math.sin(a) * rr];
      aim = tgt();
      break;
    }
    case "topdown": {
      const c = resolveTarget(scene, shot.center ?? shot.target, time);
      const h = pair(shot.height, 14);
      pos = [c[0], lerp(h[0], h[1], t01), c[2]];
      aim = [c[0], c[1] ?? 0, c[2]];
      break;
    }
    case "pov": {
      const s = subjectAt(scene, shot.target, time);
      const eye = shot.eye ?? s.height * 0.94, fx = Math.sin(s.yaw), fz = Math.cos(s.yaw);
      pos = [s.foot[0] + fx * (shot.ahead ?? 0.2), s.foot[1] + eye, s.foot[2] + fz * (shot.ahead ?? 0.2)];
      aim = [pos[0] + fx * 10, pos[1] + (shot.pitch ?? 0) * 10, pos[2] + fz * 10];
      break;
    }
  }
  const sh = shakeOffset(time, shot.shake);
  pos = [pos[0] + sh.pos[0], pos[1] + sh.pos[1], pos[2] + sh.pos[2]];
  aim = [aim[0] + sh.aim[0], aim[1] + sh.aim[1], aim[2] + sh.aim[2]];
  const roll = shot.roll ? lerp(shot.roll[0], shot.roll[1], t01) : 0;
  const spin = shot.spin ? lerp(shot.spin[0], shot.spin[1], t01) : 0;
  return { pos, aim, fovY: mmToFovY(mm), mm, roll, spin, shot };
}
function solveAt(scene, time) {
  const shots = scene.shots || [];
  for (let i = 0; i < shots.length; i++) {
    const [a, b] = shots[i].t;
    if (time >= a && (time < b || (i === shots.length - 1 && time <= b))) return solveShot(scene, shots[i], time);
  }
  return solveShot(scene, shots[shots.length - 1], time);
}
"""

_WEBGL_ENGINE_JS = r"""
const W = SCENE.meta.width ?? 1920, H = SCENE.meta.height ?? 1080;
const DUR = SCENE.meta.duration;
const canvas = document.getElementById("three-layer");
const gl = canvas.getContext("webgl", { antialias: true, preserveDrawingBuffer: true })
        || canvas.getContext("experimental-webgl", { antialias: true, preserveDrawingBuffer: true });
if (!gl) throw new Error("WebGL context unavailable");

function parseColorVec(v, dHex) {
  let n = dHex;
  if (typeof v === "number") n = v;
  else if (typeof v === "string") n = parseInt(v.replace(/^#|^0x/i, ""), 16);
  if (!Number.isFinite(n)) n = dHex;
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}
const PALETTE = {
  hero:   parseColorVec(0xc0392b),
  second: parseColorVec(0x2c6fbb),
  crowd:  parseColorVec(0xb9b9bf),
  env:    parseColorVec(0xdedede),
  dark:   parseColorVec(0x6a6a70),
  ground: parseColorVec(0x8a8a8a),
};
const colorOf = (name) => PALETTE[name] || PALETTE.env;
const bgVec = parseColorVec(SCENE.world?.background, 0x1a1c20);
const lg = SCENE.world?.light ?? {};
const lightPos = lg.pos ?? [-14, 26, 10];
const lightLen = Math.hypot(lightPos[0], lightPos[1], lightPos[2]) || 1;
const lightDir = [lightPos[0] / lightLen, lightPos[1] / lightLen, lightPos[2] / lightLen];
const lightIntensity = lg.intensity ?? 2.4;
const ambientLevel = lg.ambient ?? 0.9;
const groundFill = parseColorVec(lg.groundColor, 0x6e6e78);
const fogSpec = SCENE.world?.fog ?? [500, 1000];

const VS = `
attribute vec3 aPos;
attribute vec3 aNorm;
uniform mat4 uProj;
uniform mat4 uView;
uniform mat4 uModel;
uniform mat3 uNormMat;
varying vec3 vNorm;
varying vec3 vWorldPos;
void main() {
  vec4 wp = uModel * vec4(aPos, 1.0);
  vWorldPos = wp.xyz;
  vNorm = normalize(uNormMat * aNorm);
  gl_Position = uProj * uView * wp;
}`;
const FS = `
precision mediump float;
varying vec3 vNorm;
varying vec3 vWorldPos;
uniform vec3 uColor;
uniform vec3 uCamPos;
uniform vec3 uLightDir;
uniform float uLightInt;
uniform float uAmbient;
uniform vec3 uGroundFill;
uniform vec3 uBg;
uniform vec2 uFog;
uniform float uIsShadow;
void main() {
  if (uIsShadow > 0.5) {
    float dist = length(vWorldPos - uCamPos);
    float ff = clamp((dist - uFog.x) / max(0.001, uFog.y - uFog.x), 0.0, 1.0);
    vec3 col = mix(vec3(0.07, 0.075, 0.085), uBg, ff);
    gl_FragColor = vec4(col, 1.0);
    return;
  }
  vec3 n = normalize(vNorm);
  float diff = max(dot(n, normalize(uLightDir)), 0.0);
  float hemi = 0.5 + 0.5 * n.y;
  vec3 ambCol = mix(uGroundFill, vec3(1.0), hemi) * (0.58 * uAmbient);
  vec3 directCol = vec3(1.0) * (diff * 0.42 * uLightInt);
  vec3 lit = clamp(uColor * (ambCol + directCol), 0.0, 1.0);
  float dist = length(vWorldPos - uCamPos);
  float ff = clamp((dist - uFog.x) / max(0.001, uFog.y - uFog.x), 0.0, 1.0);
  gl_FragColor = vec4(mix(lit, uBg, ff), 1.0);
}`;
function compileSh(type, src) {
  const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, compileSh(gl.VERTEX_SHADER, VS));
gl.attachShader(prog, compileSh(gl.FRAGMENT_SHADER, FS));
gl.linkProgram(prog);
if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
gl.useProgram(prog);

const loc = {
  aPos: gl.getAttribLocation(prog, "aPos"),
  aNorm: gl.getAttribLocation(prog, "aNorm"),
  uProj: gl.getUniformLocation(prog, "uProj"),
  uView: gl.getUniformLocation(prog, "uView"),
  uModel: gl.getUniformLocation(prog, "uModel"),
  uNormMat: gl.getUniformLocation(prog, "uNormMat"),
  uColor: gl.getUniformLocation(prog, "uColor"),
  uCamPos: gl.getUniformLocation(prog, "uCamPos"),
  uLightDir: gl.getUniformLocation(prog, "uLightDir"),
  uLightInt: gl.getUniformLocation(prog, "uLightInt"),
  uAmbient: gl.getUniformLocation(prog, "uAmbient"),
  uGroundFill: gl.getUniformLocation(prog, "uGroundFill"),
  uBg: gl.getUniformLocation(prog, "uBg"),
  uFog: gl.getUniformLocation(prog, "uFog"),
  uIsShadow: gl.getUniformLocation(prog, "uIsShadow"),
};

function makePersp(fovDeg, aspect, near, far) {
  const f = 1.0 / Math.tan((fovDeg * Math.PI) / 360);
  const nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, (2 * far * near) * nf, 0]);
}
function makeLookAt(eye, target, up) {
  let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
  let len = Math.hypot(zx, zy, zz) || 1; zx /= len; zy /= len; zz /= len;
  let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
  len = Math.hypot(xx, xy, xz) || 1; xx /= len; xy /= len; xz /= len;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]), 1,
  ]);
}
function makeModelY(x, y, z, yawRad) {
  const c = Math.cos(yawRad), s = Math.sin(yawRad);
  return new Float32Array([c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, x, y, z, 1]);
}
function makeShadowMat(groundY, ld, model) {
  const ly = Math.max(0.25, ld[1]);
  const sx = -ld[0] / ly, sz = -ld[2] / ly;
  const p = [1, 0, 0, 0,  sx, 0, sz, 0,  0, 0, 1, 0,  -sx * groundY, groundY + 0.008, -sz * groundY, 1];
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      out[col * 4 + row] =
        p[0 * 4 + row] * model[col * 4 + 0] +
        p[1 * 4 + row] * model[col * 4 + 1] +
        p[2 * 4 + row] * model[col * 4 + 2] +
        p[3 * 4 + row] * model[col * 4 + 3];
    }
  }
  return out;
}
function buildPart(posList, normList, idxList) {
  const pb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, pb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(posList), gl.STATIC_DRAW);
  const nb = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, nb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(normList), gl.STATIC_DRAW);
  const ib = gl.createBuffer(); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ib); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(idxList), gl.STATIC_DRAW);
  return { pb, nb, ib, count: idxList.length };
}
function mergeParts(parts) {
  const P = [], N = [], I = [];
  for (const pt of parts) {
    const base = P.length / 3;
    for (let i = 0; i < pt.P.length; i++) { P.push(pt.P[i]); N.push(pt.N[i]); }
    for (let i = 0; i < pt.I.length; i++) I.push(pt.I[i] + base);
  }
  return buildPart(P, N, I);
}
function geoBox(sx, sy, sz, ox = 0, oy = 0, oz = 0) {
  const hx = sx / 2, hz = sz / 2, y0 = oy, y1 = oy + sy;
  const faces = [
    [[ox - hx, y0, oz + hz], [ox + hx, y0, oz + hz], [ox + hx, y1, oz + hz], [ox - hx, y1, oz + hz], [0, 0, 1]],
    [[ox + hx, y0, oz - hz], [ox - hx, y0, oz - hz], [ox - hx, y1, oz - hz], [ox + hx, y1, oz - hz], [0, 0, -1]],
    [[ox - hx, y1, oz + hz], [ox + hx, y1, oz + hz], [ox + hx, y1, oz - hz], [ox - hx, y1, oz - hz], [0, 1, 0]],
    [[ox - hx, y0, oz - hz], [ox + hx, y0, oz - hz], [ox + hx, y0, oz + hz], [ox - hx, y0, oz + hz], [0, -1, 0]],
    [[ox + hx, y0, oz + hz], [ox + hx, y0, oz - hz], [ox + hx, y1, oz - hz], [ox + hx, y1, oz + hz], [1, 0, 0]],
    [[ox - hx, y0, oz - hz], [ox - hx, y0, oz + hz], [ox - hx, y1, oz + hz], [ox - hx, y1, oz - hz], [-1, 0, 0]],
  ];
  const P = [], N = [], I = [];
  faces.forEach((f, fi) => {
    for (let i = 0; i < 4; i++) { P.push(...f[i]); N.push(...f[4]); }
    const b = fi * 4; I.push(b, b + 1, b + 2, b, b + 2, b + 3);
  });
  return { P, N, I };
}
function geoCyl(rb, rt, h, segs = 18, ox = 0, oy = 0, oz = 0) {
  const P = [], N = [], I = [];
  const slope = (rb - rt) / Math.max(1e-4, h);
  for (let i = 0; i <= segs; i++) {
    const a = (i / segs) * Math.PI * 2, ca = Math.cos(a), sa = Math.sin(a);
    const nLen = Math.hypot(ca, slope, sa) || 1;
    P.push(ox + ca * rb, oy, oz + sa * rb, ox + ca * rt, oy + h, oz + sa * rt);
    N.push(ca / nLen, slope / nLen, sa / nLen, ca / nLen, slope / nLen, sa / nLen);
  }
  for (let i = 0; i < segs; i++) {
    const b = i * 2; I.push(b, b + 2, b + 1, b + 1, b + 2, b + 3);
  }
  const topC = P.length / 3; P.push(ox, oy + h, oz); N.push(0, 1, 0);
  for (let i = 0; i <= segs; i++) { const a = (i / segs) * Math.PI * 2; P.push(ox + Math.cos(a) * rt, oy + h, oz + Math.sin(a) * rt); N.push(0, 1, 0); }
  for (let i = 0; i < segs; i++) I.push(topC, topC + 1 + i + 1, topC + 1 + i);
  const botC = P.length / 3; P.push(ox, oy, oz); N.push(0, -1, 0);
  for (let i = 0; i <= segs; i++) { const a = (i / segs) * Math.PI * 2; P.push(ox + Math.cos(a) * rb, oy, oz + Math.sin(a) * rb); N.push(0, -1, 0); }
  for (let i = 0; i < segs; i++) I.push(botC, botC + 1 + i, botC + 1 + i + 1);
  return { P, N, I };
}
function geoSphere(r, rings = 12, segs = 18, ox = 0, cy = 0, oz = 0) {
  const P = [], N = [], I = [];
  for (let y = 0; y <= rings; y++) {
    const v = y / rings, phi = v * Math.PI, sp = Math.sin(phi), cp = Math.cos(phi);
    for (let x = 0; x <= segs; x++) {
      const u = x / segs, th = u * Math.PI * 2, ct = Math.cos(th), st = Math.sin(th);
      const nx = ct * sp, ny = cp, nz = st * sp;
      P.push(ox + r * nx, cy + r * ny, oz + r * nz); N.push(nx, ny, nz);
    }
  }
  for (let y = 0; y < rings; y++) for (let x = 0; x < segs; x++) {
    const a = y * (segs + 1) + x, b = a + segs + 1;
    I.push(a, b, a + 1, b, b + 1, a + 1);
  }
  return { P, N, I };
}
function geoPlane(sx, sz, oy = 0) {
  const hx = sx / 2, hz = sz / 2;
  return { P: [-hx, oy, hz, hx, oy, hz, hx, oy, -hz, -hx, oy, -hz], N: [0,1,0, 0,1,0, 0,1,0, 0,1,0], I: [0, 1, 2, 0, 2, 3] };
}
function geoDisc(r, segs = 48, oy = 0) {
  const P = [0, oy, 0], N = [0, 1, 0], I = [];
  for (let i = 0; i <= segs; i++) { const a = (i / segs) * Math.PI * 2; P.push(Math.cos(a) * r, oy, Math.sin(a) * r); N.push(0, 1, 0); }
  for (let i = 0; i < segs; i++) I.push(0, 1 + i + 1, 1 + i);
  return { P, N, I };
}
function geoTorus(R, tube, rSeg = 28, tSeg = 10, oy = 0) {
  const P = [], N = [], I = [];
  for (let i = 0; i <= rSeg; i++) {
    const u = (i / rSeg) * Math.PI * 2, cu = Math.cos(u), su = Math.sin(u);
    for (let j = 0; j <= tSeg; j++) {
      const v = (j / tSeg) * Math.PI * 2, cv = Math.cos(v), sv = Math.sin(v);
      const nx = cv * cu, ny = sv, nz = cv * su;
      P.push((R + tube * cv) * cu, oy + tube * sv, (R + tube * cv) * su); N.push(nx, ny, nz);
    }
  }
  for (let i = 0; i < rSeg; i++) for (let j = 0; j < tSeg; j++) {
    const a = i * (tSeg + 1) + j, b = a + tSeg + 1;
    I.push(a, b, a + 1, b, b + 1, a + 1);
  }
  return { P, N, I };
}
function geoNoseCone(r, h, zOff, yOff) {
  const raw = geoCyl(r, 0.001, h, 10, 0, 0, 0);
  const P = [], N = [];
  for (let i = 0; i < raw.P.length; i += 3) {
    const x = raw.P[i], y = raw.P[i + 1], z = raw.P[i + 2];
    const nx = raw.N[i], ny = raw.N[i + 1], nz = raw.N[i + 2];
    P.push(x, yOff - z, zOff + y);
    N.push(nx, -nz, ny);
  }
  return { P, N, I: raw.I };
}
function makeMeshSpec(spec) {
  const shape = spec.shape || "human";
  if (shape === "human") {
    const h = spec.height ?? 1.75;
    const parts = [
      geoCyl(h * 0.115, h * 0.125, h * 0.74, 14, 0, 0, 0),
      geoSphere(h * 0.095, 10, 14, 0, h * 0.90, 0),
      geoNoseCone(h * 0.036, h * 0.10, h * 0.08, h * 0.90),
      geoBox(h * 0.17, h * 0.16, h * 0.035, 0, h * 0.52, h * 0.12),
    ];
    if (spec.skirt) parts.push(geoCyl(spec.skirt, h * 0.13, h * 0.34, 18, 0, h * 0.08, 0));
    return mergeParts(parts);
  }
  const s = spec.size ?? [1, 1, 1];
  if (shape === "box") return mergeParts([geoBox(s[0], s[1], s[2])]);
  if (shape === "cone") return mergeParts([geoCyl(spec.r ?? 1, 0.002, spec.h ?? 3, 20)]);
  if (shape === "cylinder") return mergeParts([geoCyl(spec.r ?? 0.4, spec.r2 ?? spec.r ?? 0.4, spec.h ?? 2, 18)]);
  if (shape === "sphere") { const r = spec.r ?? 1; return mergeParts([geoSphere(r, 12, 18, 0, r, 0)]); }
  if (shape === "torus") return mergeParts([geoTorus(spec.r ?? 3, spec.tube ?? 0.3, 28, 10, spec.y ?? (spec.tube ?? 0.3))]);
  if (shape === "plane") return mergeParts([geoPlane(s[0], s[1])]);
  return mergeParts([geoBox(1, 1, 1)]);
}
function placements(spec, rand) {
  const L = spec.layout, base = spec.pos ?? [0, 0, 0];
  if (!L) return [{ pos: base, rot: ((spec.rotY ?? 0) * Math.PI) / 180 }];
  const out = [], j = L.jitter ?? 0, jt = () => (rand() - 0.5) * 2 * j;
  for (let i = 0; i < L.count; i++) {
    if (L.type === "ring") {
      const a = ((L.from ?? 0) + ((L.to ?? 360) - (L.from ?? 0)) * (i / L.count)) * Math.PI / 180;
      const r = (L.radius ?? 5) + jt();
      out.push({ pos: [base[0] + Math.cos(a) * r, base[1], base[2] + Math.sin(a) * r], rot: -a + Math.PI / 2 });
    } else if (L.type === "grid") {
      const cols = L.cols ?? Math.ceil(Math.sqrt(L.count)), sp = L.spacing ?? [2, 2], rows = Math.ceil(L.count / cols);
      const x = (i % cols) - (cols - 1) / 2, z = Math.floor(i / cols) - (rows - 1) / 2;
      out.push({ pos: [base[0] + x * sp[0] + jt(), base[1], base[2] + z * sp[1] + jt()], rot: L.rotY ?? 0 });
    } else if (L.type === "line") {
      const t = L.count <= 1 ? 0 : i / (L.count - 1);
      out.push({ pos: [lerp(L.from[0], L.to[0], t) + jt(), lerp(L.from[1], L.to[1], t), lerp(L.from[2], L.to[2], t) + jt()], rot: L.rotY ?? 0 });
    } else if (L.type === "scatter") {
      const a = L.area ?? [30, 30];
      let x = (rand() - 0.5) * a[0], z = (rand() - 0.5) * a[1];
      if (L.corridor) { const side = rand() > 0.5 ? 1 : -1; x = side * (L.corridor + rand() * Math.max(0, a[0] / 2 - L.corridor)); }
      out.push({ pos: [base[0] + x, base[1], base[2] + z], rot: rand() * Math.PI * 2 });
    }
  }
  return out;
}

const rand = makeRand(SCENE.meta.seed ?? 20260817);
const gcfg = SCENE.world?.ground ?? { type: "plane", size: 400 };
const groundMesh = gcfg.type === "none" ? null : mergeParts([
  gcfg.type === "disc" ? geoDisc(gcfg.size ?? 20, 48, gcfg.y ?? 0) : geoPlane(gcfg.size ?? 400, gcfg.size ?? 400, gcfg.y ?? 0)
]);
const groundColor = colorOf(gcfg.color ?? "ground");
const groundY = gcfg.y ?? 0;

const staticItems = [];
for (const spec of SCENE.world?.props ?? []) {
  const mesh = makeMeshSpec(spec);
  const col = colorOf(spec.color ?? "env");
  for (const pl of placements(spec, rand)) {
    const ry = spec.rotY !== undefined ? (spec.rotY * Math.PI) / 180 : pl.rot;
    staticItems.push({ mesh, col, model: makeModelY(pl.pos[0], pl.pos[1], pl.pos[2], ry), castShadow: spec.shape !== "plane" });
  }
}
const dynamicItems = (SCENE.subjects ?? []).map((s) => ({
  id: s.id, mesh: makeMeshSpec({ ...s, shape: s.shape || "human" }), col: colorOf(s.color ?? "crowd"),
}));

function drawMesh(mesh, model, col, isShadow) {
  gl.uniformMatrix4fv(loc.uModel, false, model);
  const nm = new Float32Array([model[0], model[1], model[2], model[4], model[5], model[6], model[8], model[9], model[10]]);
  gl.uniformMatrix3fv(loc.uNormMat, false, nm);
  gl.uniform3fv(loc.uColor, col);
  gl.uniform1f(loc.uIsShadow, isShadow ? 1.0 : 0.0);
  gl.bindBuffer(gl.ARRAY_BUFFER, mesh.pb);
  gl.enableVertexAttribArray(loc.aPos);
  gl.vertexAttribPointer(loc.aPos, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, mesh.nb);
  gl.enableVertexAttribArray(loc.aNorm);
  gl.vertexAttribPointer(loc.aNorm, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mesh.ib);
  gl.drawElements(gl.TRIANGLES, mesh.count, gl.UNSIGNED_SHORT, 0);
}

function renderAt(timeRaw) {
  const time = clamp(timeRaw, 0, DUR);
  const c = solveAt(SCENE, time);
  const ang = ((c.spin ?? 0) + (c.roll ?? 0)) * Math.PI / 180;
  let up = [Math.sin(ang), Math.cos(ang), 0];
  if (Math.abs(c.pos[0] - c.aim[0]) < 1e-4 && Math.abs(c.pos[2] - c.aim[2]) < 1e-4) {
    up = [Math.sin(ang), 0, -Math.cos(ang)];
  }
  gl.viewport(0, 0, W, H);
  gl.clearColor(bgVec[0], bgVec[1], bgVec[2], 1.0);
  gl.enable(gl.DEPTH_TEST);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.uniformMatrix4fv(loc.uProj, false, makePersp(c.fovY, W / H, 0.1, 600));
  gl.uniformMatrix4fv(loc.uView, false, makeLookAt(c.pos, c.aim, up));
  gl.uniform3fv(loc.uCamPos, c.pos);
  gl.uniform3fv(loc.uLightDir, lightDir);
  gl.uniform1f(loc.uLightInt, lightIntensity);
  gl.uniform1f(loc.uAmbient, ambientLevel);
  gl.uniform3fv(loc.uGroundFill, groundFill);
  gl.uniform3fv(loc.uBg, bgVec);
  gl.uniform2f(loc.uFog, fogSpec[0], fogSpec[1]);

  if (groundMesh) drawMesh(groundMesh, makeModelY(0, 0, 0, 0), groundColor, false);

  const dynModels = dynamicItems.map((d) => {
    const st = subjectAt(SCENE, d.id, time);
    return { item: d, model: makeModelY(st.foot[0], st.foot[1], st.foot[2], st.yaw) };
  });

  if (groundMesh) {
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(-1, -1);
    for (const s of staticItems) if (s.castShadow) drawMesh(s.mesh, makeShadowMat(groundY, lightDir, s.model), s.col, true);
    for (const dm of dynModels) drawMesh(dm.item.mesh, makeShadowMat(groundY, lightDir, dm.model), dm.item.col, true);
    gl.disable(gl.POLYGON_OFFSET_FILL);
  }

  for (const s of staticItems) drawMesh(s.mesh, s.model, s.col, false);
  for (const dm of dynModels) drawMesh(dm.item.mesh, dm.model, dm.item.col, false);
}

window.addEventListener("hf-seek", (e) => renderAt(e.detail.time));
renderAt(window.__hfThreeTime || 0);
"""


def _build_renderer_html(scene):
    meta = dict(scene.get('meta') or {})
    w, h, _ = resolve_aspect_size(meta)
    meta['width'] = w
    meta['height'] = h
    dur = float(meta['duration'])
    fps = int(round(float(meta.get('fps') or 30)))
    patched_scene = {**scene, 'meta': meta}
    scene_json = json.dumps(patched_scene, ensure_ascii=False)
    html = f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {w}px; height: {h}px; overflow: hidden; background: #0a0a0c; }}
      #three-layer {{ width: 100%; height: 100%; display: block; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-no-timeline data-start="0" data-duration="{dur:g}" data-width="{w}" data-height="{h}" data-fps="{fps}">
      <canvas id="three-layer" width="{w}" height="{h}"></canvas>
    </div>
    <script>
      const SCENE = {scene_json};
      {_WEBGL_SOLVER_JS}
      {_WEBGL_ENGINE_JS}
    </script>
  </body>
</html>
"""
    hyperframes_backend._check_offline_html_text(html, 'whitebox index.html', allow_network=False)
    return html, w, h, dur, fps


def _camera_facts(scene, t, aspect):
    cam = solve_at(scene, t)
    hero_id = (scene.get('meta') or {}).get('hero') or ((scene.get('subjects') or [{}])[0].get('id'))
    hero = subject_at(scene, hero_id, t) if hero_id else None
    facts = {
        't': round(t, 3),
        'rig': cam['shot'].get('rig', 'static'),
        'mm': round(cam['mm'], 1),
        'cam_pos': [round(v, 2) for v in cam['pos']],
    }
    if hero:
        facts['dist_m'] = round(math.hypot(hero['center'][0] - cam['pos'][0], hero['center'][1] - cam['pos'][1], hero['center'][2] - cam['pos'][2]), 2)
        pf, ph = project_point(hero['foot'], cam, aspect), project_point(hero['head'], cam, aspect)
        if not pf['behind'] and not ph['behind']:
            facts['hero_height_pct'] = round(abs(ph['y'] - pf['y']) / 2.0 * 100.0, 1)
        else:
            facts['hero_height_pct'] = None
    return facts


def _check_and_fix_f0(mp4_path, *, fix=True):
    """Idempotently detect and fix first-frame render unsettle glitch."""
    ffmpeg = core.tool('ffmpeg')
    with tempfile.TemporaryDirectory(prefix='wb_f0_') as tmp:
        tmp_dir = Path(tmp)
        core.run([ffmpeg, '-v', 'error', '-nostdin', '-i', str(mp4_path), '-frames:v', '3', str(tmp_dir / 'f_%d.png')], timeout=60)
        imgs = [np.asarray(Image.open(tmp_dir / f'f_{i}.png').convert('RGB'), dtype=np.float32) for i in (1, 2, 3) if (tmp_dir / f'f_{i}.png').is_file()]
        if len(imgs) < 3:
            return {'checked': False, 'fixed': False, 'ratio': None}
        d01 = float(np.mean(np.abs(imgs[0] - imgs[1])))
        d12 = float(np.mean(np.abs(imgs[1] - imgs[2])))
        ratio = d01 / max(1e-4, d12)
        if not (fix and ratio > 2.0 and d01 > 2.0):
            return {'checked': True, 'fixed': False, 'ratio': round(ratio, 3)}
        info = core.probe(mp4_path)
        frame_dur = 1.0 / max(1.0, float(info.get('fps') or 30.0))
        fixed_tmp = mp4_path.with_name(mp4_path.stem + '.f0fix.mp4')
        core.run([
            ffmpeg, '-v', 'error', '-nostdin', '-y', '-i', str(mp4_path),
            '-vf', f"select='gte(n,1)',tpad=stop_mode=clone:stop_duration={frame_dur:.6f},setpts=N/FRAME_RATE/TB",
            '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
            str(fixed_tmp),
        ], timeout=180)
        fixed_tmp.replace(mp4_path)
        core.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(mp4_path), '-f', 'null', '-'], timeout=120)
        return {'checked': True, 'fixed': True, 'ratio': round(ratio, 3)}


def _pick_review_times(scene, dur, fps):
    times = set()
    for s in (scene.get('shots') or []):
        a, b = float(s['t'][0]), float(s['t'][1])
        for t in (a, max(a, b - 1.0 / fps), a + (b - a) / 3.0, a + (b - a) * 2.0 / 3.0):
            times.add(round(max(0.0, min(dur, t)), 3))
    for s in (scene.get('shots') or [])[1:]:
        c = float(s['t'][0])
        for t in (c - 2.0 / fps, c + 2.0 / fps):
            times.add(round(max(0.0, min(dur, t)), 3))
    return sorted(times)


def render_whitebox(
    scene_path,
    out_dir,
    *,
    mode='video',
    times_arg=None,
    quality='draft',
    skip_probe=False,
    fix_f0=True,
    browser_gpu=False,
):
    scene = core.read_json(Path(scene_path).resolve())
    probe_res = probe_scene(scene, label=str(scene_path))
    if mode == 'video' and probe_res['red_count'] > 0 and not skip_probe:
        raise ValueError(f'Pre-render probe reported {probe_res["red_count"]} red issue(s); fix scene.json or pass --skip-probe:\n{probe_res["markdown"]}')

    html, w, h, dur, fps = _build_renderer_html(scene)
    out = core.new_directory(out_dir)
    html_path = out / 'index.html'
    html_path.write_text(html, encoding='utf-8')
    _, _, aspect = resolve_aspect_size(scene.get('meta') or {})

    if mode == 'build':
        report = {
            'status': 'passed',
            'mode': 'build',
            'html': str(html_path),
            'width': w,
            'height': h,
            'duration': dur,
            'fps': fps,
            'probe': probe_res,
        }
        core.write_json(out / 'render_report.json', report)
        return report

    cli_path = hyperframes_backend.find_cli()
    if not cli_path:
        raise ValueError('HyperFrames CLI unavailable; run `openedit doctor` to inspect installation')
    cli_prefix = hyperframes_backend._cli_command(cli_path)
    env = hyperframes_backend._subprocess_env()
    gpu_flag = '--browser-gpu' if browser_gpu else '--no-browser-gpu'

    if mode == 'preview':
        if times_arg:
            times = [float(x.strip()) for x in str(times_arg).split(',') if x.strip()]
        else:
            times = [0.0, round(dur / 2.0, 2), max(0.0, round(dur - 0.1, 2))]
        times = [max(0.0, min(dur, t)) for t in times]
        snap_dir = out / 'preview'
        snap_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            *cli_prefix, 'snapshot', str(out),
            '--at', ','.join(f'{t:.3f}' for t in times),
            '--no-end', '--output', str(snap_dir), '--json', gpu_flag,
        ]
        done = hyperframes_backend._run_hf(cmd, env=env, timeout=180)
        payload = hyperframes_backend._parse_json_output(done.stdout, 'hyperframes snapshot') or {}
        pngs = []
        for key in ('files', 'snapshots', 'frames'):
            val = payload.get(key)
            if isinstance(val, list):
                for item in val:
                    p = Path(item['path'] if isinstance(item, dict) else item)
                    if p.is_file():
                        pngs.append(str(p))
                if pngs:
                    break
        if not pngs:
            pngs = [str(p) for p in sorted(snap_dir.glob('*.png'))]
        facts = [_camera_facts(scene, t, aspect) for t in times]
        report = {
            'status': 'passed',
            'mode': 'preview',
            'html': str(html_path),
            'images': pngs,
            'facts': facts,
            'probe': probe_res,
        }
        core.write_json(out / 'render_report.json', report)
        return report

    if mode == 'video':
        mp4_path = out / 'whitemodel.mp4'
        hf_quality = 'standard' if quality == 'delivery' else quality
        cmd = [
            *cli_prefix, 'render', str(out),
            '--format', 'mp4', '--fps', str(fps), '--quality', hf_quality,
            '--no-best-effort', '--output', str(mp4_path), gpu_flag,
        ]
        hyperframes_backend._run_hf(cmd, env=env, timeout=600)
        if not mp4_path.is_file():
            raise RuntimeError(f'HyperFrames render produced no output: {mp4_path}')
        ffmpeg = core.tool('ffmpeg')
        core.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(mp4_path), '-f', 'null', '-'], timeout=180)
        f0_res = _check_and_fix_f0(mp4_path, fix=fix_f0)
        info = core.probe(mp4_path)

        frames_dir = out / 'frames'
        frames_dir.mkdir(parents=True, exist_ok=True)
        review_times = _pick_review_times(scene, dur, fps)
        frame_files = []
        for idx, t in enumerate(review_times, start=1):
            fp = frames_dir / f'{idx:02d}_t{t:.2f}s.png'
            core.run([ffmpeg, '-v', 'error', '-nostdin', '-n', '-ss', f'{t:.3f}', '-i', str(mp4_path), '-frames:v', '1', str(fp)], timeout=60)
            if fp.is_file():
                frame_files.append(str(fp))
        sheet_path = None
        if len(frame_files) > 1:
            sheet_path = out / 'contact_sheet.jpg'
            cols = min(3, len(frame_files))
            rows_n = math.ceil(len(frame_files) / cols)
            fc = (
                ';'.join(f'[{i}:v]scale=640:-2[s{i}]' for i in range(len(frame_files)))
                + ';' + ''.join(f'[s{i}]' for i in range(len(frame_files)))
                + f'concat=n={len(frame_files)}:v=1:a=0,tile={cols}x{rows_n}'
            )
            in_args = []
            for ff in frame_files:
                in_args.extend(['-i', ff])
            core.run([ffmpeg, '-v', 'error', '-nostdin', '-n', *in_args, '-filter_complex', fc, '-frames:v', '1', '-q:v', '3', str(sheet_path)], timeout=120)

        report = {
            'status': 'passed',
            'mode': 'video',
            'html': str(html_path),
            'video': str(mp4_path),
            'video_sha256': file_hash.sha256(mp4_path),
            'width': info['width'],
            'height': info['height'],
            'fps': info['fps'],
            'duration': info['duration'],
            'strict_decode': 'passed',
            'f0_check': f0_res,
            'frames': frame_files,
            'contact_sheet': str(sheet_path) if sheet_path else None,
            'probe': probe_res,
        }
        core.write_json(out / 'render_report.json', report)
        return report

    raise ValueError(f'Unknown render mode: {mode}')


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_an = sub.add_parser('analyze', help='Detect cuts, route <1.5s short shots to keyframe i2v, compute ceil duration, and extract contact sheet + frames')
    p_an.add_argument('--input', required=True)
    p_an.add_argument('--out', required=True)
    p_an.add_argument('--detector', choices=('auto', 'pyscenedetect', 'adaptive', 'ffmpeg', 'none'), default='auto')
    p_an.add_argument('--content-threshold', type=float, default=27.0)
    p_an.add_argument('--adaptive-threshold', type=float, default=3.0)
    p_an.add_argument('--threshold', type=float, default=0.35)
    p_an.add_argument('--min-scene-seconds', type=float, default=0.3)
    p_an.add_argument('--short-shot-threshold', type=float, default=1.5)
    p_an.add_argument('--contact-fps', type=float)
    p_an.add_argument('--extract-clips', action='store_true')

    p_mp = sub.add_parser('mannequin-prompt', help='Build Stage-1 (video -> mannequin) or Stage-2 (mannequin -> character/scene) prompts')
    p_mp.add_argument('--stage', choices=('stage1', 'stage2'), default='stage1')
    p_mp.add_argument('--preset', choices=('blank_joint', 'single_clay', 'multi_redwhite', 'multi_white'), default='blank_joint')
    p_mp.add_argument('--platform', choices=('flow', 'seedance', 'generic'), default='flow')
    p_mp.add_argument('--background', choices=('auto', 'studio_grey', 'chroma_green', 'keep_geometry_clay'), default='auto')
    p_mp.add_argument('--subject-count', type=int)
    p_mp.add_argument('--gender')
    p_mp.add_argument('--source-duration', type=float)
    p_mp.add_argument('--aspect')
    p_mp.add_argument('--hero-desc')
    p_mp.add_argument('--scene-desc')
    p_mp.add_argument('--keep-prop')
    p_mp.add_argument('--no-clean-artifacts', action='store_true')
    p_mp.add_argument('--timeline-json')
    p_mp.add_argument('--out')

    p_as = sub.add_parser('assemble', help='Retime/splice generated white-model clips, losslessly remux original audio, and build comparison QA')
    p_as.add_argument('--clips', nargs='+', required=True)
    p_as.add_argument('--source', required=True)
    p_as.add_argument('--durations', nargs='+', type=float)
    p_as.add_argument('--fps', type=float)
    p_as.add_argument('--width', type=int)
    p_as.add_argument('--height', type=int)
    p_as.add_argument('--no-audio', action='store_true')
    p_as.add_argument('--compare', action='store_true')
    p_as.add_argument('--contact-sheet', action='store_true')
    p_as.add_argument('--out', required=True)

    p_pg = sub.add_parser('photo-grid', help='Overlay calibrated 10x10 grid and Hough reference lines for single-photo perspective reading')
    p_pg.add_argument('--input', required=True)
    p_pg.add_argument('--out', required=True)
    p_pg.add_argument('--no-lines', action='store_true')

    p_sc = sub.add_parser('scaffold', help='Write a starter scene.json template (multicam, topdown_formation, or photo_corridor)')
    p_sc.add_argument('--template', choices=('multicam', 'topdown_formation', 'photo_corridor'), default='multicam')
    p_sc.add_argument('--out', required=True)

    p_pr = sub.add_parser('probe', help='Run pure-math geometric pre-render checks on scene.json (0 red gate)')
    p_pr.add_argument('--scene', required=True)
    p_pr.add_argument('--verbose', action='store_true')
    p_pr.add_argument('--out')

    p_pt = sub.add_parser('prompt', help='Measure camera/subject facts from scene.json and emit Seedance/Flow prompts')
    p_pt.add_argument('--scene', required=True)
    p_pt.add_argument('--platform', choices=('seedance', 'flow', 'generic'), default='seedance')
    p_pt.add_argument('--out')

    p_rd = sub.add_parser('render', help='Build 100%-offline WebGL whitebox HTML and render preview PNGs or MP4 via HyperFrames')
    p_rd.add_argument('--scene', required=True)
    p_rd.add_argument('--out', required=True)
    p_rd.add_argument('--mode', choices=('build', 'preview', 'video'), default='video')
    p_rd.add_argument('--times')
    p_rd.add_argument('--quality', choices=('draft', 'looks', 'delivery'), default='draft')
    p_rd.add_argument('--skip-probe', action='store_true')
    p_rd.add_argument('--no-fix-f0', action='store_true')
    p_rd.add_argument('--browser-gpu', action='store_true')

    args = parser.parse_args(argv)
    try:
        if args.command == 'analyze':
            res = analyze_video(
                args.input, args.out,
                detector=args.detector,
                content_threshold=args.content_threshold,
                adaptive_threshold=args.adaptive_threshold,
                threshold=args.threshold,
                min_scene_seconds=args.min_scene_seconds,
                short_shot_threshold=args.short_shot_threshold,
                contact_fps=args.contact_fps,
                extract_clips=args.extract_clips,
            )
        elif args.command == 'mannequin-prompt':
            res = cmd_mannequin_prompt(args)
        elif args.command == 'assemble':
            res = assemble_clips(
                args.clips, args.source, args.out,
                durations=args.durations, fps=args.fps, width=args.width, height=args.height,
                no_audio=args.no_audio, compare=args.compare, contact_sheet=args.contact_sheet,
            )
        elif args.command == 'photo-grid':
            res = render_photo_grid(args.input, args.out, draw_lines=not args.no_lines)
        elif args.command == 'scaffold':
            res = scaffold_scene(args.template, args.out)
        elif args.command == 'probe':
            res = probe_scene(core.read_json(Path(args.scene).resolve()), label=args.scene, verbose=args.verbose)
            if args.out:
                res['output'] = _write_new_file(args.out, json.dumps(res, ensure_ascii=False, indent=2) + '\n')
        elif args.command == 'prompt':
            res = compile_scene_prompt(core.read_json(Path(args.scene).resolve()), platform=args.platform)
            if args.out:
                content = res['markdown'] if str(args.out).lower().endswith('.md') else (json.dumps(res, ensure_ascii=False, indent=2) + '\n')
                res['output'] = _write_new_file(args.out, content)
        elif args.command == 'render':
            res = render_whitebox(
                args.scene, args.out,
                mode=args.mode, times_arg=args.times, quality=args.quality,
                skip_probe=args.skip_probe, fix_f0=not args.no_fix_f0, browser_gpu=args.browser_gpu,
            )
        else:
            raise ValueError(f'Unknown command: {args.command}')

        core.emit(res)
        return 1 if isinstance(res, dict) and res.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
