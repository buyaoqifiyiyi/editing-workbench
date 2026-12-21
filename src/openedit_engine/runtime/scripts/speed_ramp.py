"""Clip-level speed_curve (AE time-remap style speed ramps): validation, presets and offline baking.

A speed_curve maps clip-local output time t (seconds, 0..duration) to a source offset v (seconds after
source_in). Each key's `curve` shapes the segment that ENDS at that key ('linear', 'hold' or any
motion_curves.CURVE_PRESETS name), mirroring AE Graph-Editor time-remap keys.

Presets were distilled from four reference AE projects (2026-11-28):
- freeze     : 7.11 / 7.20 hold-frame time remaps (play, then freeze on the hit frame).
- rush_stop  : frieren "x1.9~3.4 for 0.6~1.3s, then x0.01~0.12 crawl" eased both ends (AE 33% influence).
- burst      : frieren "x1.7 lead -> x10.8 burst ~0.37s -> x0.09 crawl".
- slow_hit   : 5.16 style normal speed that drops into x0.57~0.86 slow motion on the beat.
"""
import math
from pathlib import Path
import subprocess

import motion_curves

PRESETS = ('freeze', 'rush_stop', 'burst', 'slow_hit', 'hitstop')
SEGMENT_CURVES = frozenset({'linear', 'hold', *motion_curves.CURVE_PRESETS})
FRAME_BLENDS = ('auto', 'none')
MAX_OUTPUT_FRAMES = 1800
MAX_SOURCE_SPAN = 120.0

_ALLOWED = frozenset({
    'preset', 'at', 'rush_speed', 'tail_speed', 'lead_speed', 'burst_speed', 'burst_len',
    'slow_speed', 'hold_sec', 'resume_speed', 'curve', 'keys', 'frame_blend',
})


def _num(spec, key, label, low, high, default):
    val = spec.get(key, default)
    if type(val) not in (int, float) or not math.isfinite(val):
        raise ValueError(f'{label}.{key} must be a finite number')
    val = float(val)
    if val < low or val > high:
        raise ValueError(f'{label}.{key} must be within [{low}, {high}]')
    return val


def _curve(spec, label, default):
    curve = spec.get('curve', default)
    if not isinstance(curve, str) or curve not in SEGMENT_CURVES - {'hold'}:
        raise ValueError(f'{label}.curve must be one of {sorted(SEGMENT_CURVES - {"hold"})}')
    return curve


def _preset_keys(spec, duration, label):
    preset = spec['preset']
    d = float(duration)
    if preset == 'freeze':
        at = _num(spec, 'at', label, 0.0, d, 0.0)
        if at <= 1e-6:
            return [(0.0, 0.0, 'linear'), (d, 0.0, 'hold')]
        keys = [(0.0, 0.0, 'linear'), (at, at, 'linear')]
        if d - at > 1e-6:
            keys.append((d, at, 'hold'))
        return keys
    if preset == 'rush_stop':
        at = _num(spec, 'at', label, 0.05, d, round(d * 0.4, 6))
        rush = _num(spec, 'rush_speed', label, 0.5, 12.0, 3.0)
        tail = _num(spec, 'tail_speed', label, 0.0, 1.0, 0.05)
        curve = _curve(spec, label, 'smooth_io')
        v1 = rush * at
        keys = [(0.0, 0.0, 'linear'), (at, v1, curve)]
        if d - at > 1e-6:
            keys.append((d, v1 + tail * (d - at), 'linear' if tail > 0 else 'hold'))
        return keys
    if preset == 'burst':
        at = _num(spec, 'at', label, 0.0, d, round(d * 0.45, 6))
        blen = _num(spec, 'burst_len', label, 0.05, d, round(min(d * 0.2, max(0.05, d - at)), 6))
        if at + blen > d + 1e-6:
            raise ValueError(f'{label}: at + burst_len must not exceed clip duration {d:.3f}s')
        lead = _num(spec, 'lead_speed', label, 0.1, 4.0, 1.7)
        burst = _num(spec, 'burst_speed', label, 2.0, 20.0, 10.0)
        tail = _num(spec, 'tail_speed', label, 0.0, 1.0, 0.1)
        keys = [(0.0, 0.0, 'linear')]
        v = 0.0
        if at > 1e-6:
            v = lead * at
            keys.append((at, v, 'linear'))
        v += burst * blen
        # smooth_io: speed eases 0 -> ~1.6x burst_speed -> 0, so the burst gathers and stops without a seam snap
        keys.append((at + blen, v, 'smooth_io'))
        rest = d - at - blen
        if rest > 1e-6:
            keys.append((d, v + tail * rest, 'linear' if tail > 0 else 'hold'))
        return keys
    if preset == 'slow_hit':
        at = _num(spec, 'at', label, 0.0, d, round(d * 0.35, 6))
        slow = _num(spec, 'slow_speed', label, 0.05, 1.0, 0.3)
        keys = [(0.0, 0.0, 'linear')]
        if at > 1e-6:
            keys.append((at, at, 'linear'))
        if d - at > 1e-6:
            keys.append((d, at + slow * (d - at), 'linear'))
        return keys
    if preset == 'hitstop':
        at = _num(spec, 'at', label, 0.0, d, round(d * 0.35, 6))
        hold_sec = _num(spec, 'hold_sec', label, 0.04, 0.50, 0.125)
        resume_speed = _num(spec, 'resume_speed', label, 0.5, 4.0, 1.0)
        if at + hold_sec > d + 1e-6:
            raise ValueError(f'{label}: at + hold_sec must not exceed clip duration {d:.3f}s')
        keys = [(0.0, 0.0, 'linear')]
        if at > 1e-6:
            keys.append((at, at, 'linear'))
        keys.append((at + hold_sec, at, 'hold'))
        rest = d - at - hold_sec
        if rest > 1e-6:
            keys.append((d, at + resume_speed * rest, 'linear'))
        return keys
    raise ValueError(f'{label}.preset must be one of {list(PRESETS)}')


def _custom_keys(raw, duration, label):
    if not isinstance(raw, list) or len(raw) < 2 or len(raw) > 64:
        raise ValueError(f'{label}.keys must be an array of 2..64 {{t, v[, curve]}} objects')
    keys = []
    for i, k in enumerate(raw):
        klabel = f'{label}.keys[{i}]'
        if not isinstance(k, dict) or set(k) - {'t', 'v', 'curve'} or not {'t', 'v'} <= set(k):
            raise ValueError(f'{klabel} must be an object with t, v and optional curve')
        t = _num(k, 't', klabel, 0.0, float(duration) + 1e-6, None)
        v = _num(k, 'v', klabel, 0.0, MAX_SOURCE_SPAN, None)
        curve = k.get('curve', 'linear')
        if not isinstance(curve, str) or curve not in SEGMENT_CURVES:
            raise ValueError(f'{klabel}.curve must be one of {sorted(SEGMENT_CURVES)}')
        if keys and t <= keys[-1][0] + 1e-6:
            raise ValueError(f'{label}.keys times must be strictly increasing')
        keys.append((min(t, float(duration)), v, curve))
    if keys[0][0] > 1e-6:
        raise ValueError(f'{label}.keys[0].t must be 0')
    if abs(keys[-1][0] - float(duration)) > 1e-3:
        raise ValueError(f'{label}.keys must end at the clip duration ({float(duration):.3f}s)')
    return keys


def validate_speed_curve(spec, duration, label='clip'):
    """Validate and normalize clip.speed_curve into explicit time-remap keys."""
    clabel = f'{label}.speed_curve'
    if not isinstance(spec, dict) or not spec:
        raise ValueError(f'{clabel} must be a non-empty object')
    unknown = set(spec) - _ALLOWED
    if unknown:
        raise ValueError(f'{clabel} unsupported field(s): {", ".join(sorted(unknown))}')
    has_preset, has_keys = 'preset' in spec, 'keys' in spec
    if has_preset == has_keys:
        raise ValueError(f'{clabel} needs exactly one of preset or keys')
    blend = spec.get('frame_blend', 'auto')
    if blend not in FRAME_BLENDS:
        raise ValueError(f'{clabel}.frame_blend must be one of {list(FRAME_BLENDS)}')
    if has_preset:
        if spec['preset'] not in PRESETS:
            raise ValueError(f'{clabel}.preset must be one of {list(PRESETS)}')
        extra = set(spec) - {'preset', 'frame_blend', *_PRESET_FIELDS[spec['preset']]}
        if extra:
            raise ValueError(f'{clabel}: field(s) {", ".join(sorted(extra))} do not apply to preset {spec["preset"]}')
        keys = _preset_keys(spec, duration, clabel)
    else:
        extra = set(spec) - {'keys', 'frame_blend'}
        if extra:
            raise ValueError(f'{clabel}: field(s) {", ".join(sorted(extra))} only apply to presets')
        keys = _custom_keys(spec['keys'], duration, clabel)
    norm = [{'t': round(t, 6), 'v': round(v, 6), 'curve': c} for t, v, c in keys]
    max_source = max(source_offset(norm, x / 200.0 * float(duration)) for x in range(201))
    max_source = max(max_source, max(k['v'] for k in norm))
    if max_source > MAX_SOURCE_SPAN:
        raise ValueError(f'{clabel}: needs {max_source:.2f}s of source (> {MAX_SOURCE_SPAN:.0f}s)')
    return {
        'preset': spec.get('preset', 'custom'),
        'keys': norm,
        'frame_blend': blend,
        'max_source': round(max_source, 6),
    }


_PRESET_FIELDS = {
    'freeze': ('at',),
    'rush_stop': ('at', 'rush_speed', 'tail_speed', 'curve'),
    'burst': ('at', 'burst_len', 'lead_speed', 'burst_speed', 'tail_speed'),
    'slow_hit': ('at', 'slow_speed'),
    'hitstop': ('at', 'hold_sec', 'resume_speed'),
}


def _progress(u, curve):
    if curve == 'linear':
        return u
    return motion_curves.eval_curve(u, curve=curve)


def source_offset(keys, t):
    """Source offset (seconds after source_in) shown at clip-local time t."""
    if t <= keys[0]['t']:
        return keys[0]['v']
    for a, b in zip(keys, keys[1:]):
        if t <= b['t']:
            if b['curve'] == 'hold':
                return a['v']
            span = b['t'] - a['t']
            u = (t - a['t']) / span if span > 1e-9 else 1.0
            return max(0.0, a['v'] + (b['v'] - a['v']) * _progress(u, b['curve']))
    return keys[-1]['v']


class _FrameReader:
    """Mostly-sequential frame access with a small cache; seeks only when jumping backwards/far ahead."""

    def __init__(self, cv2, path):
        self.cv2 = cv2
        self.cap = cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            raise RuntimeError(f'cannot open {path}')
        self.pos = 0
        self.cache = {}
        self.last = None
        self.end = None

    def get(self, idx):
        idx = max(0, int(idx))
        if self.end is not None and idx >= self.end:
            idx = self.end - 1
        if idx in self.cache:
            return self.cache[idx]
        if idx < self.pos or idx > self.pos + 120:
            self.cap.set(self.cv2.CAP_PROP_POS_FRAMES, idx)
            self.pos = idx
        while self.pos <= idx:
            ok, frame = self.cap.read()
            if not ok:
                self.end = self.pos
                break
            self.cache[self.pos] = frame
            self.last = frame
            self.pos += 1
            if len(self.cache) > 48:
                del self.cache[min(self.cache)]
        if idx in self.cache:
            return self.cache[idx]
        if self.last is None:
            raise RuntimeError('source has no decodable frames')
        return self.last

    def close(self):
        self.cap.release()


def _render_frame(reader, np, f, step, blend):
    if blend == 'none':
        return reader.get(round(f))
    if step > 1.5:
        n = min(7, max(2, int(round(step))))
        acc = None
        for j in range(n):
            g = f - step / 2.0 + step * (j + 0.5) / n
            fr = reader.get(round(max(0.0, g))).astype(np.float32)
            acc = fr if acc is None else acc + fr
        return np.clip(acc / n + 0.5, 0, 255).astype(np.uint8)
    lo = math.floor(f)
    frac = f - lo
    if step < 0.95 and 0.08 < frac < 0.92:
        a = reader.get(lo).astype(np.float32)
        b = reader.get(lo + 1).astype(np.float32)
        return np.clip(a * (1.0 - frac) + b * frac + 0.5, 0, 255).astype(np.uint8)
    return reader.get(round(f))


def bake_clip(src, source_in, cfg, duration, fps, work, ffmpeg, src_fps):
    """Render one speed-ramped clip to work/ramped.mp4 (video only) and return a report dict."""
    import cv2
    import numpy as np

    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    keys = cfg['keys']
    n_out = max(1, int(round(float(duration) * float(fps))))
    if n_out > MAX_OUTPUT_FRAMES:
        raise ValueError(f'speed_curve clip needs {n_out} output frames (> {MAX_OUTPUT_FRAMES}); split the clip')
    span = cfg['max_source'] + 3.0 / float(src_fps)
    trimmed = work / 'source.mp4'
    subprocess.run([
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-ss', f'{float(source_in):.6f}', '-i', str(src), '-t', f'{span:.6f}',
        '-map', '0:v:0', '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '10',
        '-pix_fmt', 'yuv420p', str(trimmed),
    ], check=True, capture_output=True, timeout=900)
    reader = _FrameReader(cv2, trimmed)
    out_path = work / 'ramped.mp4'
    first = reader.get(0)
    h, w = first.shape[:2]
    proc = subprocess.Popen([
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{w}x{h}', '-r', f'{float(fps):.6f}', '-i', '-',
        '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', '-c:v', 'libx264', '-preset', 'medium', '-crf', '12',
        '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out_path),
    ], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    dt = 1.0 / float(fps)
    speeds = []
    try:
        for i in range(n_out):
            t = i * dt
            s = source_offset(keys, t)
            s_next = source_offset(keys, min(float(duration), t + dt))
            step = abs(s_next - s) * float(src_fps)
            speeds.append(abs(s_next - s) / dt)
            frame = _render_frame(reader, np, s * float(src_fps), step, cfg['frame_blend'])
            proc.stdin.write(np.ascontiguousarray(frame).tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode('utf-8', 'replace')
        if proc.wait(timeout=900) != 0:
            raise RuntimeError(f'ffmpeg encode failed: {err[-400:]}')
    finally:
        reader.close()
        if proc.poll() is None:
            proc.kill()
    trimmed.unlink(missing_ok=True)
    return {
        'output': str(out_path),
        'frames': n_out,
        'preset': cfg['preset'],
        'frame_blend': cfg['frame_blend'],
        'source_used': round(cfg['max_source'], 4),
        'speed_min': round(min(speeds), 3),
        'speed_max': round(max(speeds), 3),
    }


def prerender(plan, out, probe_map, core, file_hash):
    """Bake every clip with speed_curve into new media; returns (plan_copy, reports).

    Baked clips get source_in=0, speed=1 and no audio (time-remapped audio is not reproduced).
    """
    jobs = [i for i, c in enumerate(plan['clips']) if c.get('speed_curve')]
    if not jobs:
        return plan, []
    root = Path(out) / 'speed_curve'
    root.mkdir()
    ffmpeg = core.tool('ffmpeg')
    fps = float(plan['canvas']['fps'])
    clips = [dict(c) for c in plan['clips']]
    reports = []
    for idx in jobs:
        clip = clips[idx]
        src = str(Path(clip['path']).resolve())
        info = probe_map.get(src) or core.probe(src)
        cfg = clip['speed_curve']
        if 'max_source' not in cfg:
            cfg = validate_speed_curve(cfg, clip['duration'], label=f'clips[{idx}]')
        rep = bake_clip(src, clip.get('source_in', 0.0), cfg, clip['duration'], fps,
                        root / f'clip{idx:03d}', ffmpeg, float(info.get('fps') or fps))
        baked = str(Path(rep['output']).resolve())
        probe_map[baked] = core.probe(baked)
        clip.pop('speed_curve', None)
        clip.update({'path': baked, 'source_in': 0.0, 'speed': 1.0, 'volume': 0.0})
        reports.append({'clip': idx, 'source': src, 'baked': baked, **rep, 'sha256': file_hash.sha256(baked)})
    return {**plan, 'clips': clips}, reports
