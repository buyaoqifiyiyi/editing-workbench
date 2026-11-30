"""Clip-level `sticker` look for alpha (cutout) clips: solid outline + hard drop shadow + optional roughened edge.

Defaults come from four reference AE projects (2026-11-28, static params of 140 Drop Shadow / 108 Fill /
18 Roughen Edges instances): the 'white sticker border' there is a white Fill/Drop Shadow plate behind the
cutout; shadows are hard (softness 2), 8-12 px away at 1080p, 65-100% opacity, angled ~100-230 deg.
All pixel sizes are given at a 1080p reference and scaled by min(width, height) / 1080.
"""
import math
from pathlib import Path
import re
import subprocess

STYLES = {
    # white sticker border + hard dark shadow (most common in the references)
    'sticker': {'stroke_width': 10.0, 'stroke_color': '#FFFFFF', 'shadow_opacity': 0.65, 'shadow_distance': 10.0,
                'shadow_angle': 135.0, 'shadow_softness': 2.0, 'shadow_color': '#000000', 'roughen': 0.0},
    # torn-paper cutout: thicker rough white edge
    'paper_cut': {'stroke_width': 16.0, 'stroke_color': '#FFFFFF', 'shadow_opacity': 0.55, 'shadow_distance': 8.0,
                  'shadow_angle': 135.0, 'shadow_softness': 3.0, 'shadow_color': '#000000', 'roughen': 0.6},
    # no outline, only a hard offset shadow
    'shadow_only': {'stroke_width': 0.0, 'stroke_color': '#FFFFFF', 'shadow_opacity': 0.8, 'shadow_distance': 12.0,
                    'shadow_angle': 135.0, 'shadow_softness': 2.0, 'shadow_color': '#000000', 'roughen': 0.0},
    # white offset 'shadow' used as a print-misregistration sticker plate
    'white_offset': {'stroke_width': 0.0, 'stroke_color': '#FFFFFF', 'shadow_opacity': 1.0, 'shadow_distance': 10.0,
                     'shadow_angle': 135.0, 'shadow_softness': 0.0, 'shadow_color': '#FFFFFF', 'roughen': 0.0},
}
_RANGES = {
    'stroke_width': (0.0, 60.0), 'shadow_opacity': (0.0, 1.0), 'shadow_distance': (0.0, 80.0),
    'shadow_angle': (0.0, 360.0), 'shadow_softness': (0.0, 40.0), 'roughen': (0.0, 1.0),
    'roughen_scale': (2.0, 200.0),
}
_COLORS = ('stroke_color', 'shadow_color')
_ALLOWED = frozenset({'style', *_RANGES, *_COLORS})
MAX_FRAMES = 900
_HEX = re.compile(r'^#[0-9A-Fa-f]{6}$')


def validate_sticker(spec, label='clip'):
    """Validate clip.sticker (string style name or object) and return the full normalized parameter dict."""
    slabel = f'{label}.sticker'
    if isinstance(spec, str):
        spec = {'style': spec}
    if not isinstance(spec, dict) or not spec:
        raise ValueError(f'{slabel} must be a style name or a non-empty object')
    unknown = set(spec) - _ALLOWED
    if unknown:
        raise ValueError(f'{slabel} unsupported field(s): {", ".join(sorted(unknown))}')
    style = spec.get('style', 'sticker')
    if style not in STYLES:
        raise ValueError(f'{slabel}.style must be one of {sorted(STYLES)}')
    cfg = {'style': style, 'roughen_scale': 24.0, **STYLES[style]}
    for key, (low, high) in _RANGES.items():
        if key in spec:
            val = spec[key]
            if type(val) not in (int, float) or not math.isfinite(val) or not (low <= val <= high):
                raise ValueError(f'{slabel}.{key} must be a number within [{low}, {high}]')
            cfg[key] = float(val)
    for key in _COLORS:
        if key in spec:
            if not isinstance(spec[key], str) or not _HEX.match(spec[key]):
                raise ValueError(f'{slabel}.{key} must be #RRGGBB')
            cfg[key] = spec[key].upper()
    if cfg['stroke_width'] <= 0 and (cfg['shadow_opacity'] <= 0 or cfg['shadow_distance'] <= 0 and cfg['shadow_softness'] <= 0):
        raise ValueError(f'{slabel} has nothing to draw: give stroke_width > 0 or a visible shadow')
    return cfg


def _rgb(hexstr):
    return [int(hexstr[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]


class Renderer:
    """Per-frame RGBA (uint8, straight alpha) -> RGBA sticker composite."""

    def __init__(self, cfg, width, height, seed=7):
        import cv2
        import numpy as np
        self.cv2, self.np = cv2, np
        k = min(width, height) / 1080.0
        self.k = k
        self.sw = cfg['stroke_width'] * k
        self.sc = np.array(_rgb(cfg['stroke_color']), np.float32)
        self.shc = np.array(_rgb(cfg['shadow_color']), np.float32)
        self.sh_op = cfg['shadow_opacity']
        dist = cfg['shadow_distance'] * k
        ang = math.radians(cfg['shadow_angle'])  # AE convention: 0 = up, clockwise
        self.dx, self.dy = math.sin(ang) * dist, -math.cos(ang) * dist
        self.soft = cfg['shadow_softness'] * k
        self.noise = None
        if cfg['roughen'] > 0 and self.sw > 0:
            rng = np.random.default_rng(seed)
            cell = max(2.0, cfg['roughen_scale'] * k)
            gw, gh = max(2, int(width / cell) + 2), max(2, int(height / cell) + 2)
            grid = rng.uniform(-1.0, 1.0, (gh, gw)).astype(np.float32)
            field = cv2.resize(grid, (width, height), interpolation=cv2.INTER_CUBIC)
            self.noise = np.clip(field, -1.0, 1.0) * cfg['roughen'] * self.sw

    def __call__(self, rgba):
        np, cv2 = self.np, self.cv2
        h, w = rgba.shape[:2]
        a = rgba[..., 3].astype(np.float32) / 255.0
        fg = rgba[..., :3].astype(np.float32) / 255.0
        prem = fg * a[..., None]
        out_a = a
        if self.sw > 0:
            outside = (a <= 0.5).astype(np.uint8)
            dist = cv2.distanceTransform(outside, cv2.DIST_L2, 5)
            if self.noise is not None:
                dist = dist + self.noise
            sa = np.clip(self.sw - dist + 0.5, 0.0, 1.0)
            sa = np.maximum(sa, a)
            prem = prem + self.sc[None, None, :] * (sa * (1.0 - a))[..., None]
            out_a = a + sa * (1.0 - a)
        if self.sh_op > 0 and (abs(self.dx) + abs(self.dy) > 0.01 or self.soft > 0.01):
            m = np.float32([[1, 0, self.dx], [0, 1, self.dy]])
            sh = cv2.warpAffine(out_a, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
            if self.soft > 0.3:
                sh = cv2.GaussianBlur(sh, (0, 0), self.soft * 0.5)
            sh = sh * self.sh_op
            prem = prem + self.shc[None, None, :] * (sh * (1.0 - out_a))[..., None]
            out_a = out_a + sh * (1.0 - out_a)
        safe = np.where(out_a > 1e-4, out_a, 1.0)[..., None]
        rgb = np.clip(prem / safe, 0.0, 1.0)
        res = np.empty((h, w, 4), np.uint8)
        res[..., :3] = np.round(rgb * 255.0)
        res[..., 3] = np.round(np.clip(out_a, 0.0, 1.0) * 255.0)
        return res


def bake_clip(src, source_in, span, cfg, work, ffmpeg, info):
    """Render the used source range of an alpha clip with the sticker look into ProRes 4444 sticker.mov."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    w, h = int(info['width']), int(info['height'])
    fps = float(info.get('fps') or 30.0)
    kind = info.get('kind')
    if kind == 'image':
        dec_in = ['-loop', '1', '-framerate', f'{fps:.6f}', '-t', f'{span:.6f}', '-i', str(src)]
    else:
        dec_in = ['-ss', f'{float(source_in):.6f}', '-i', str(src), '-t', f'{span:.6f}']
    n_est = int(math.ceil(span * fps)) + 1
    if n_est > MAX_FRAMES:
        raise ValueError(f'sticker clip needs ~{n_est} frames (> {MAX_FRAMES}); split the clip')
    dec = subprocess.Popen([ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', *dec_in,
                            '-map', '0:v:0', '-f', 'rawvideo', '-pix_fmt', 'rgba', '-'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_path = work / 'sticker.mov'
    enc = subprocess.Popen([ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                            '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{w}x{h}', '-r', f'{fps:.6f}', '-i', '-',
                            '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p12le', str(out_path)],
                           stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    import numpy as np
    render = Renderer(cfg, w, h)
    size = w * h * 4
    frames = 0
    try:
        while True:
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            frame = np.frombuffer(buf, np.uint8).reshape(h, w, 4)
            enc.stdin.write(render(frame).tobytes())
            frames += 1
        enc.stdin.close()
        enc_err = enc.stderr.read().decode('utf-8', 'replace')
        if enc.wait(timeout=900) != 0:
            raise RuntimeError(f'sticker encode failed: {enc_err[-400:]}')
        dec_err = dec.stderr.read().decode('utf-8', 'replace')
        if dec.wait(timeout=60) != 0:
            raise RuntimeError(f'sticker decode failed: {dec_err[-400:]}')
    finally:
        for p in (dec, enc):
            if p.poll() is None:
                p.kill()
    if frames == 0:
        raise RuntimeError('sticker: no frames decoded from source range')
    return {'output': str(out_path), 'frames': frames, 'style': cfg['style'],
            'stroke_px': round(cfg['stroke_width'] * min(w, h) / 1080.0, 2)}


def prerender(plan, out, probe_map, core, file_hash):
    """Bake every clip that has `sticker`; repoint it at the baked ProRes 4444 (source_in=0, speed kept)."""
    jobs = [i for i, c in enumerate(plan['clips']) if c.get('sticker')]
    if not jobs:
        return plan, []
    root = Path(out) / 'sticker'
    root.mkdir()
    ffmpeg = core.tool('ffmpeg')
    clips = [dict(c) for c in plan['clips']]
    reports = []
    for idx in jobs:
        clip = clips[idx]
        src = str(Path(clip['path']).resolve())
        info = probe_map.get(src) or core.probe(src)
        cfg = clip['sticker']
        if not (isinstance(cfg, dict) and 'shadow_angle' in cfg and 'roughen_scale' in cfg):
            cfg = validate_sticker(cfg, label=f'clips[{idx}]')
        span = float(clip['duration']) * float(clip.get('speed', 1.0))
        rep = bake_clip(src, clip.get('source_in', 0.0), span, cfg, root / f'clip{idx:03d}', ffmpeg, info)
        baked = str(Path(rep['output']).resolve())
        probe_map[baked] = core.probe(baked)
        clip.pop('sticker', None)
        clip.update({'path': baked, 'source_in': 0.0, 'volume': 0.0})
        reports.append({'clip': idx, 'source': src, 'baked': baked, **rep, 'sha256': file_hash.sha256(baked)})
    return {**plan, 'clips': clips}, reports
