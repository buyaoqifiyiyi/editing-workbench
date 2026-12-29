"""Independent open-source EffectCraft motion-graphics recipes distilled from AE craft mechanisms.

All recipes here are original, MIT-licensed EffectCraft 0.27.0 declarative implementations
(using EC pixel-space vec2 coordinates, 0-based enums, precompose groups, layer_inputs,
layerStyles/stroke, and layer.freezeFrame) with zero third-party commercial plugin dependencies.
"""
import math
from pathlib import Path
import re
import subprocess

from PIL import Image
import runtime_core as core

_HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}$')
_ALPHA_PIX_TOKENS = ('yuva', 'rgba', 'argb', 'abgr', 'bgra', 'gbrap', 'ya8', 'ya16', 'pal8')
_MEDIA_CHECK_CACHE = {}

EC_MOTION_PATH_PARAMS = {
    'ink_impact_flash': ('clip',),
    'ribbed_glass_refraction': ('clip',),
    'cutout_jitter_outline': ('foreground',),
    'freeze_pose_trail': ('foreground',),
}


def _check_hex(value, label):
    if not isinstance(value, str) or not _HEX_RE.fullmatch(value):
        raise ValueError(f'{label} must be strict 6-digit #RRGGBB')
    return value.upper()


def _hex_to_rgba01(value, alpha=1.0):
    c = value.lstrip('#')
    return [
        round(int(c[0:2], 16) / 255.0, 4),
        round(int(c[2:4], 16) / 255.0, 4),
        round(int(c[4:6], 16) / 255.0, 4),
        round(float(alpha), 4),
    ]


def _check_num(value, label, low, high):
    return float(core.number(value, label, low, high))


def _check_int(value, label, low, high):
    if type(value) is not int:
        raise ValueError(f'{label} must be an integer')
    if value < low or value > high:
        raise ValueError(f'{label} must be in [{low}, {high}], got {value}')
    return value


def _check_bool(value, label):
    if type(value) is not bool:
        raise ValueError(f'{label} must be boolean')
    return value


def _check_text(value, label, max_len=120, *, allow_empty=False):
    if not isinstance(value, str) or '\0' in value:
        raise ValueError(f'{label} must be a valid string')
    cleaned = value.strip()
    if not allow_empty and not cleaned:
        raise ValueError(f'{label} must be non-empty text')
    if len(cleaned) > max_len:
        raise ValueError(f'{label} exceeds {max_len} characters')
    return cleaned


def _check_media_path(value, label):
    if not isinstance(value, str) or not value.strip() or '://' in value or '\0' in value:
        raise ValueError(f'{label} must be a local media file path')
    resolved = Path(value).expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f'{label} media file does not exist: {resolved}')
    return str(resolved)


def _sample_video_alpha_extrema(path, duration, window=None, *, fps=None):
    """Sample representative frames strictly inside the active window and require at least one frame with both transparent bg and visible subject."""
    frame_step = 1.0 / max(1.0, float(fps or 24.0))
    total_dur = max(frame_step, float(duration or 0.0))
    t0 = 0.0 if not window else max(0.0, min(total_dur - frame_step, float(window[0])))
    t1 = total_dur if not window else min(total_dur, float(window[1]))
    span = min(max(frame_step, t1 - t0), max(frame_step, total_dur - t0))
    sw, sh = 160, 90
    if span <= 0.6:
        vf = f'scale={sw}:{sh}:flags=fast_bilinear'
        max_frames = '12'
    else:
        src_rate = max(1.0, float(fps or 24.0))
        sample_fps = min(src_rate, max(0.5, 5.0 / span))
        vf = f'fps={sample_fps:.4f},scale={sw}:{sh}:flags=fast_bilinear'
        max_frames = '8'
    if t0 > 2.0:
        pre = max(0.0, t0 - 1.0)
        seek_args = ['-ss', f'{pre:.4f}', '-i', str(path), '-ss', f'{t0 - pre:.4f}', '-t', f'{span:.4f}']
    else:
        seek_args = ['-i', str(path), '-ss', f'{t0:.4f}', '-t', f'{span:.4f}']
    cmd = [
        core.tool('ffmpeg'), '-v', 'error', '-nostdin',
        *seek_args,
        '-vf', vf,
        '-frames:v', max_frames, '-f', 'rawvideo', '-pix_fmt', 'rgba', '-',
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=30)
    if proc.returncode != 0 or not proc.stdout:
        raise ValueError(f'failed to decode representative alpha frames from {path}')
    frame_bytes = sw * sh * 4
    n_frames = len(proc.stdout) // frame_bytes
    if n_frames <= 0:
        raise ValueError(f'no alpha samples decoded from {path}')
    global_min = 255
    global_max = 0
    has_mixed_frame = False
    for idx in range(n_frames):
        chunk = proc.stdout[idx * frame_bytes:(idx + 1) * frame_bytes]
        alphas = chunk[3::4]
        fmin = int(min(alphas))
        fmax = int(max(alphas))
        if fmin < global_min:
            global_min = fmin
        if fmax > global_max:
            global_max = fmax
        if fmin <= 240 and fmax >= 20:
            has_mixed_frame = True
    return global_min, global_max, has_mixed_frame


def _probe_and_verify_media(path, label, *, require_alpha=False, require_video=False, window=None):
    resolved = _check_media_path(path, label)
    st = Path(resolved).stat()
    win_key = (round(window[0], 4), round(window[1], 4)) if window else None
    cache_key = (resolved, st.st_mtime_ns, st.st_size, bool(require_alpha), bool(require_video), win_key)
    cached = _MEDIA_CHECK_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)

    try:
        info = core.probe(resolved)
    except Exception as exc:
        raise ValueError(f'{label} failed to probe local media: {exc}') from exc
    kind = info.get('kind')
    if kind not in ('image', 'video'):
        raise ValueError(f'{label} must be an image or video file (got kind={kind!r})')
    if require_video and kind != 'video':
        raise ValueError(f'{label} requires a moving video clip (ProRes 4444 RGBA), not a static {kind}')

    pix_fmt = str(info.get('pix_fmt') or '').lower()
    has_alpha = bool(info.get('has_alpha')) and bool(pix_fmt) and any(tok in pix_fmt for tok in _ALPHA_PIX_TOKENS)
    if require_alpha:
        if not has_alpha:
            raise ValueError(
                f'{label} requires genuine Alpha channel media (got pix_fmt={pix_fmt or None!r}); '
                'run openedit matting first'
            )
        if kind == 'image':
            try:
                with Image.open(resolved) as im:
                    rgba = im.convert('RGBA')
                    a_min, a_max = rgba.getchannel('A').getextrema()
            except Exception as exc:
                raise ValueError(f'{label} failed to inspect image alpha channel: {exc}') from exc
            has_mixed = (a_min <= 240 and a_max >= 20)
        else:
            src_d = float(info.get('duration') or 0.0)
            src_fps = float(info.get('fps') or 24.0)
            a_min, a_max, has_mixed = _sample_video_alpha_extrema(resolved, max(0.04, src_d), window=window, fps=src_fps)
        if a_min > 240:
            raise ValueError(
                f'{label} appears fully opaque (min_alpha={a_min}); transparent background is required'
            )
        if a_max < 20:
            raise ValueError(
                f'{label} appears completely blank/transparent (max_alpha={a_max}); visible subject is required'
            )
        if not has_mixed:
            raise ValueError(
                f'{label} has no sampled frame with both transparent background and visible subject in the active window'
            )

    summary = {
        'path': resolved,
        'kind': kind,
        'width': int(info.get('width') or 0),
        'height': int(info.get('height') or 0),
        'duration': float(info.get('duration') or 0.0),
        'fps': float(info.get('fps') or 0.0),
        'has_alpha': has_alpha,
        'pix_fmt': pix_fmt,
    }
    _MEDIA_CHECK_CACHE[cache_key] = summary
    return dict(summary)


def _fit_scale_pct(src_w, src_h, target_w, target_h, *, mode='contain'):
    if not src_w or not src_h or (int(src_w) == int(target_w) and int(src_h) == int(target_h)):
        return None
    rx = float(target_w) / float(src_w)
    ry = float(target_h) / float(src_h)
    factor = max(rx, ry) if mode == 'cover' else min(rx, ry)
    pct = round(factor * 100.0, 3)
    return [pct, pct]


def _clamp_monotone_keys(keys, dur):
    out = []
    last_t = -1.0
    for item in keys:
        t = round(max(0.0, min(float(dur), float(item['time']))), 6)
        if t <= last_t:
            t = round(min(float(dur), last_t + 0.001), 6)
        if t <= last_t:
            continue
        last_t = t
        out.append({'time': t, 'value': item['value']})
    return out


def _text_visual_units(text):
    units = 0.0
    for ch in text:
        units += 1.0 if ord(ch) > 0x2E7F else 0.58
    return max(1.0, units)


def _has_cjk(text):
    return any(ord(ch) > 0x2E7F for ch in str(text or ''))


def _text_font_spec(text, role='sans', weight='Bold'):
    """Avoid Latin-only display fonts (e.g. Bahnschrift) causing mixed-weight CJK fallback."""
    chosen = 'sans' if (role == 'display' and _has_cjk(text)) else role
    out = {'font_role': chosen}
    if chosen in ('sans', 'serif') and weight:
        out['font_style'] = weight
    return out


def _auto_font_size(w, h, units, *, base_1080=260.0, width_ratio=0.72, height_ratio=0.42):
    scale_u = min(w, h) / 1080.0
    width_fit = (w * width_ratio) / max(1.0, units)
    hard_width_cap = (w * 0.88) / max(1.0, units)
    floor_px = min(hard_width_cap, max(16.0, round(36.0 * scale_u, 1)))
    cap_px = min(base_1080 * scale_u, width_fit, h * height_ratio)
    fitted = min(hard_width_cap, max(floor_px, cap_px))
    val = round(fitted, 1)
    if val > hard_width_cap:
        val = math.floor(hard_width_cap * 10.0) / 10.0
    return max(1.0, val)


def _resolve_theme(p, style_themes):
    theme = p.get('theme')
    if theme is None:
        return None, {}
    if not isinstance(theme, str) or theme not in style_themes:
        raise ValueError(f'params.theme must be one of {sorted(style_themes)}')
    return theme, style_themes[theme]


def _check_color_list(raw, label, min_len=2, max_len=4):
    if not isinstance(raw, list) or not (min_len <= len(raw) <= max_len):
        raise ValueError(f'{label} must be an array of {min_len}..{max_len} #RRGGBB colors')
    return [_check_hex(c, f'{label}[{i}]') for i, c in enumerate(raw)]


def validate_ec_motion_params(recipe_name, raw_params, duration, *, fps=30.0, style_themes=None):
    """Validate and normalize parameters for the 12 AE-derived EffectCraft motion recipes."""
    if raw_params is None:
        raw_params = {}
    if not isinstance(raw_params, dict):
        raise ValueError(f'overlay recipe {recipe_name} params must be an object')
    meta = EC_MOTION_RECIPES[recipe_name]
    allowed = set(meta['params'])
    unknown = set(raw_params) - allowed
    if unknown:
        raise ValueError(f'overlay recipe {recipe_name} unsupported params: {", ".join(sorted(unknown))}')

    p = dict(raw_params)
    themes = style_themes or {}
    _, tkn = _resolve_theme(p, themes) if 'theme' in allowed else (None, {})
    p['_fps'] = float(fps)
    p['_font_role'] = tkn.get('font_role')

    if recipe_name == 'perspective_text_echo':
        if 'text' not in p:
            raise ValueError('overlay recipe perspective_text_echo requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 32)
        p['fill_color'] = _check_hex(p.get('fill_color', '#FFFFFF'), 'params.fill_color')
        p['stroke_color'] = _check_hex(p.get('stroke_color', tkn.get('accent_color', '#3B82F6')), 'params.stroke_color')
        p['stroke_width'] = _check_num(p.get('stroke_width', 6.5), 'params.stroke_width', 0.0, 28.0)
        p['size'] = _check_num(p['size'], 'params.size', 24.0, 460.0) if p.get('size') is not None else None
        p['echoes'] = _check_int(p.get('echoes', 6), 'params.echoes', 2, 12)
        default_step = -round(max(2.0 / p['_fps'], min(0.22, (duration * 0.48) / max(2, p['echoes']))), 4)
        p['echo_step_sec'] = _check_num(p.get('echo_step_sec', default_step), 'params.echo_step_sec', -1.5, -0.01)
        p['decay'] = _check_num(p.get('decay', 0.84), 'params.decay', 0.45, 1.0)
        fp = str(p.get('focal_preset', '24mm'))
        if fp not in ('15mm', '20mm', '24mm', '28mm', '35mm', '50mm'):
            raise ValueError('params.focal_preset must be one of 15mm, 20mm, 24mm, 28mm, 35mm, 50mm')
        p['focal_preset'] = fp
        p['vanishing_offset_x'] = _check_num(p.get('vanishing_offset_x', 0.14), 'params.vanishing_offset_x', -0.35, 0.35)
        p['start_z'] = _check_num(p.get('start_z', 980.0), 'params.start_z', 150.0, 2200.0)
        p['end_z'] = _check_num(p.get('end_z', -140.0), 'params.end_z', -900.0, 140.0)
        fr = str(p.get('font_role', tkn.get('font_role') or 'sans'))
        if fr not in ('display', 'sans', 'serif', 'mono', 'brush'):
            raise ValueError('params.font_role must be display, sans, serif, mono, or brush')
        p['font_role'] = fr

    elif recipe_name == 'ink_impact_flash':
        if 'clip' not in p:
            raise ValueError('overlay recipe ink_impact_flash requires params.clip')
        minfo = _probe_and_verify_media(p['clip'], 'params.clip')
        p['clip'] = minfo['path']
        p['_src_size'] = (minfo['width'], minfo['height'])
        p['blend_original'] = _check_num(p.get('blend_original', 38.0), 'params.blend_original', 0.0, 85.0)
        p['threshold'] = _check_int(p.get('threshold', 127), 'params.threshold', 20, 235)
        p['extract_white'] = _check_int(p.get('extract_white', 72), 'params.extract_white', 8, 220)
        p['streak_px'] = _check_num(p.get('streak_px', 76.0), 'params.streak_px', 0.0, 260.0)
        p['impact_time'] = _check_num(p.get('impact_time', round(duration * 0.25, 4)), 'params.impact_time', 0.0, duration)
        band = str(p.get('streak_band', 'center')).lower()
        if band not in ('center', 'upper', 'lower', 'full'):
            raise ValueError('params.streak_band must be center, upper, lower, or full')
        p['streak_band'] = band
        p['invert_peak'] = _check_bool(p.get('invert_peak', False), 'params.invert_peak')
        if p['invert_peak']:
            t_imp = round(p['impact_time'], 4)
            dur_r = round(duration, 4)
            total_frames = max(1, int(math.floor(duration * p['_fps'] + 1e-6)))
            last_frame_t = round((total_frames - 1) / p['_fps'], 4)
            inv_out = round(min(dur_r, t_imp + max(2.0 / p['_fps'], 0.06)), 4)
            if t_imp > last_frame_t + 1e-6 or inv_out <= t_imp:
                raise ValueError(
                    f'overlay recipe ink_impact_flash with invert_peak=True requires params.impact_time '
                    f'<= last valid frame ({last_frame_t:.4f}s) and strictly before duration ({dur_r:.4f}s)'
                )
        p['stripe_width'] = _check_num(p.get('stripe_width', 920.0), 'params.stripe_width', 200.0, 3200.0)
        p['stripe_height'] = _check_num(p.get('stripe_height', 7.0), 'params.stripe_height', 2.0, 40.0)

    elif recipe_name == 'ribbed_glass_refraction':
        if 'clip' not in p:
            raise ValueError('overlay recipe ribbed_glass_refraction requires params.clip')
        minfo = _probe_and_verify_media(p['clip'], 'params.clip')
        p['clip'] = minfo['path']
        p['_src_size'] = (minfo['width'], minfo['height'])
        p['flutes'] = _check_int(p.get('flutes', 16), 'params.flutes', 6, 64)
        p['softness'] = _check_num(p.get('softness', 24.0), 'params.softness', 1.0, 40.0)
        p['cut_away'] = _check_num(p.get('cut_away', 0.2), 'params.cut_away', 0.0, 25.0)
        p['jitter_amount'] = _check_num(p.get('jitter_amount', 0.85), 'params.jitter_amount', 0.0, 8.0)
        p['jitter_speed'] = _check_num(p.get('jitter_speed', 1.6), 'params.jitter_speed', 0.0, 10.0)
        p['sheen_opacity'] = _check_num(p.get('sheen_opacity', 18.0), 'params.sheen_opacity', 0.0, 65.0)
        p['refraction_enabled'] = _check_bool(p.get('refraction_enabled', True), 'params.refraction_enabled')

    elif recipe_name == 'cartoon_bar_wipe':
        if duration < 0.12:
            raise ValueError('overlay recipe cartoon_bar_wipe requires duration >= 0.12s')
        default_cols = [
            '#FFFFFF',
            tkn.get('accent_color', '#FF7373'),
            tkn.get('secondary_color', '#6D90EE'),
        ]
        p['colors'] = _check_color_list(p.get('colors', default_cols), 'params.colors', 1, 4)
        p['rows'] = _check_int(p.get('rows', 7), 'params.rows', 3, 24)
        p['stagger_frames'] = _check_int(p.get('stagger_frames', 3), 'params.stagger_frames', 1, 10)
        p['stretch_x'] = _check_num(p.get('stretch_x', 106.0), 'params.stretch_x', 100.0, 280.0)
        p['peak_hold'] = _check_num(p.get('peak_hold', min(0.14, duration * 0.18)), 'params.peak_hold', 0.0, duration * 0.45)
        fps_v = p['_fps']
        core_min = max(0.16, 4.0 / fps_v)
        n_colors = len(p['colors'])
        if n_colors == 1:
            if duration < core_min + (1.5 / fps_v) - 1e-6:
                raise ValueError(
                    f'overlay recipe cartoon_bar_wipe duration={duration:.3f}s @ {fps_v:.2f}fps '
                    f'is too short for core wipe span (requires >= {core_min + 1.5 / fps_v:.3f}s)'
                )
        else:
            budget = int(math.floor((duration - core_min) * fps_v - 1.5 + 1e-6))
            max_stagger = budget // (n_colors - 1)
            if max_stagger < 1:
                min_req = core_min + ((n_colors - 1) + 1.5) / fps_v
                raise ValueError(
                    f'overlay recipe cartoon_bar_wipe duration={duration:.3f}s @ {fps_v:.2f}fps '
                    f'is too short for {n_colors} staggered color ribbons (requires >= {min_req:.3f}s)'
                )
            if p['stagger_frames'] > max_stagger:
                p['stagger_frames'] = max_stagger

    elif recipe_name == 'cutout_jitter_outline':
        if 'foreground' not in p:
            raise ValueError('overlay recipe cutout_jitter_outline requires params.foreground')
        minfo = _probe_and_verify_media(p['foreground'], 'params.foreground', require_alpha=True, window=(0.0, duration))
        p['foreground'] = minfo['path']
        p['_src_size'] = (minfo['width'], minfo['height'])
        p['outline_color'] = _check_hex(p.get('outline_color', '#FFFFFF'), 'params.outline_color')
        p['outline_px'] = _check_num(p.get('outline_px', 28.0), 'params.outline_px', 4.0, 95.0)
        p['jitter_fps'] = _check_num(p.get('jitter_fps', 5.0), 'params.jitter_fps', 1.0, 15.0)
        p['roughen_border'] = _check_num(p.get('roughen_border', 40.0), 'params.roughen_border', 4.0, 90.0)
        p['roughen_scale'] = _check_num(p.get('roughen_scale', 115.0), 'params.roughen_scale', 20.0, 350.0)
        p['edge_sharpness'] = _check_num(p.get('edge_sharpness', 10.0), 'params.edge_sharpness', 1.0, 10.0)
        p['shadow_offset'] = _check_num(p.get('shadow_offset', 0.0), 'params.shadow_offset', 0.0, 48.0)

    elif recipe_name == 'freeze_pose_trail':
        if 'foreground' not in p:
            raise ValueError('overlay recipe freeze_pose_trail requires params.foreground')
        minfo = _probe_and_verify_media(p['foreground'], 'params.foreground', require_alpha=False, require_video=True)
        if not minfo['has_alpha']:
            raise ValueError(
                f'params.foreground requires genuine Alpha channel media (got pix_fmt={minfo["pix_fmt"] or None!r}); '
                'run openedit matting first'
            )
        p['foreground'] = minfo['path']
        p['_src_size'] = (minfo['width'], minfo['height'])
        src_dur = minfo['duration'] if minfo['duration'] > 0.0 else duration
        src_fps = minfo['fps'] if minfo['fps'] > 0.0 else p['_fps']
        comp_fps = p['_fps']
        eff_fps = min(src_fps, comp_fps)
        p['_src_dur'] = src_dur
        p['snapshots'] = _check_int(p.get('snapshots', 6), 'params.snapshots', 2, 12)
        usable_dur = min(duration, src_dur)
        avail_frames = int(math.floor(usable_dur * eff_fps + 1e-6))
        if avail_frames < p['snapshots']:
            raise ValueError(
                f'freeze_pose_trail requires at least {p["snapshots"]} distinct frames in usable duration '
                f'({usable_dur:.3f}s @ min_fps={eff_fps:.2f})'
            )
        max_f = max(0, avail_frames - 1)
        max_sample_t = round(max_f / eff_fps, 6)
        slack_t = max(0.0, (avail_frames - p['snapshots']) / eff_fps)
        default_start = min(0.08, max_sample_t * 0.15, slack_t)
        p['start_time'] = _check_num(p.get('start_time', default_start), 'params.start_time', 0.0, max_sample_t)
        default_end = min(max_sample_t, max(p['start_time'] + ((p['snapshots'] - 1) / eff_fps), max_sample_t * 0.88))
        p['end_time'] = _check_num(p.get('end_time', default_end), 'params.end_time', 0.0, max_sample_t)
        if p['end_time'] <= p['start_time'] + 0.005:
            raise ValueError('params.end_time must be strictly greater than params.start_time within video duration')
        # Discretize onto frame grid and guarantee every snapshot maps to a strictly distinct frame on BOTH source & comp fps
        n_snaps = p['snapshots']
        start_f = int(round(p['start_time'] * eff_fps))
        end_f = min(int(round(p['end_time'] * eff_fps)), max_f)
        if (end_f - start_f + 1) < n_snaps:
            raise ValueError(
                f'freeze_pose_trail window [{p["start_time"]:.3f}s, {p["end_time"]:.3f}s] has fewer than '
                f'{n_snaps} distinct frames at effective {eff_fps:.2f} fps'
            )
        snap_times = []
        src_idx_set = set()
        comp_idx_set = set()
        for k in range(n_snaps):
            fk = int(round(start_f + (end_f - start_f) * (k / max(1, n_snaps - 1))))
            tk = round(min(max_sample_t, fk / eff_fps), 6)
            snap_times.append(tk)
            src_idx_set.add(int(round(tk * src_fps)))
            comp_idx_set.add(int(round(tk * comp_fps)))
        if len(src_idx_set) < n_snaps or len(comp_idx_set) < n_snaps:
            raise ValueError(
                f'freeze_pose_trail cannot place {n_snaps} distinct non-duplicate snapshots in '
                f'[{p["start_time"]:.3f}s, {p["end_time"]:.3f}s]'
            )
        alpha_win = (snap_times[0], min(src_dur, snap_times[-1] + (1.0 / max(1.0, src_fps))))
        _probe_and_verify_media(p['foreground'], 'params.foreground', require_alpha=True, require_video=True, window=alpha_win)
        p['_snap_times'] = snap_times
        p['trail_opacity'] = _check_num(p.get('trail_opacity', 84.0), 'params.trail_opacity', 15.0, 100.0)
        p['fade_out'] = _check_bool(p.get('fade_out', True), 'params.fade_out')
        p['tint_color'] = _check_hex(p['tint_color'], 'params.tint_color') if p.get('tint_color') is not None else None
        p['live_hero'] = _check_bool(p.get('live_hero', True), 'params.live_hero')

    elif recipe_name == 'anime_flame':
        p['core_color'] = _check_hex(p.get('core_color', '#0F7353'), 'params.core_color')
        p['mid_color'] = _check_hex(p.get('mid_color', '#525252'), 'params.mid_color')
        p['rim_color'] = _check_hex(p.get('rim_color', '#FEC955'), 'params.rim_color')
        p['flow_speed'] = _check_num(p.get('flow_speed', 1.0), 'params.flow_speed', 0.3, 3.0)
        p['stagger_frames'] = _check_int(p.get('stagger_frames', 4), 'params.stagger_frames', 1, 8)
        p['glow_intensity'] = _check_num(p.get('glow_intensity', 0.75), 'params.glow_intensity', 0.0, 2.0)
        p['scale'] = _check_num(p.get('scale', 100.0), 'params.scale', 45.0, 160.0)

    elif recipe_name == 'rgb_card_flip':
        if 'text' not in p:
            raise ValueError('overlay recipe rgb_card_flip requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 24)
        p['back_text'] = _check_text(p.get('back_text', p['text']), 'params.back_text', 24)
        p['front_colors'] = _check_color_list(p.get('front_colors', ['#F472B6', '#FB7185']), 'params.front_colors', 2, 2)
        p['back_colors'] = _check_color_list(p.get('back_colors', ['#38BDF8', '#14B8A6']), 'params.back_colors', 2, 2)
        p['rows'] = _check_int(p.get('rows', 6), 'params.rows', 4, 30)
        p['columns'] = _check_int(p.get('columns', 10), 'params.columns', 6, 44)
        p['stagger_frames'] = _check_int(p.get('stagger_frames', 3), 'params.stagger_frames', 1, 8)
        min_flip_dur = max(0.28, (2 * p['stagger_frames'] + 4) / p['_fps'])
        if duration < min_flip_dur:
            raise ValueError(
                f'overlay recipe rgb_card_flip requires duration >= {min_flip_dur:.2f}s for '
                f'stagger_frames={p["stagger_frames"]} @ {p["_fps"]:.1f} fps'
            )
        p['size'] = _check_num(p['size'], 'params.size', 24.0, 380.0) if p.get('size') is not None else None
        p['stroke_px'] = _check_num(p.get('stroke_px', 3.5), 'params.stroke_px', 1.0, 12.0)

    elif recipe_name == 'suspended_type_strings':
        if 'text' not in p:
            raise ValueError('overlay recipe suspended_type_strings requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 12)
        chars = [ch for ch in p['text'] if not ch.isspace()]
        if not (1 <= len(chars) <= 10):
            raise ValueError('params.text must contain 1..10 visible characters for per-glyph string rigging')
        p['_chars'] = chars
        p['text_color'] = _check_hex(p.get('text_color', '#F8FAFC'), 'params.text_color')
        p['string_color'] = _check_hex(p.get('string_color', '#E2E8F0'), 'params.string_color')
        p['string_thickness'] = _check_num(p.get('string_thickness', 2.8), 'params.string_thickness', 1.0, 8.0)
        p['drop_px'] = _check_num(p.get('drop_px', 230.0), 'params.drop_px', 60.0, 460.0)
        p['swing_deg'] = _check_num(p.get('swing_deg', 16.0), 'params.swing_deg', 0.0, 35.0)
        p['size'] = _check_num(p['size'], 'params.size', 24.0, 280.0) if p.get('size') is not None else None

    elif recipe_name == 'pixel_type_converge':
        if 'text' not in p:
            raise ValueError('overlay recipe pixel_type_converge requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 24)
        p['text_color'] = _check_hex(p.get('text_color', '#F8FAFC'), 'params.text_color')
        p['glow_color'] = _check_hex(p.get('glow_color', tkn.get('accent_color', '#38BDF8')), 'params.glow_color')
        p['cols'] = _check_int(p.get('cols', 56), 'params.cols', 18, 88)
        p['rows'] = _check_int(p.get('rows', 28), 'params.rows', 10, 48)
        p['scatter_strength'] = _check_num(p.get('scatter_strength', 1.8), 'params.scatter_strength', 0.5, 4.0)
        p['wipe_angle'] = _check_num(p.get('wipe_angle', -48.0), 'params.wipe_angle', -90.0, 90.0)
        p['size'] = _check_num(p['size'], 'params.size', 24.0, 380.0) if p.get('size') is not None else None

    elif recipe_name == 'radial_speed_tunnel':
        p['line_color'] = _check_hex(p.get('line_color', '#8BCCFF'), 'params.line_color')
        p['accent_color'] = _check_hex(p.get('accent_color', '#FCE98C'), 'params.accent_color')
        p['ring_color'] = _check_hex(p.get('ring_color', '#3EF190'), 'params.ring_color')
        p['rays'] = _check_int(p.get('rays', 24), 'params.rays', 12, 36)
        p['shockwaves'] = _check_int(p.get('shockwaves', 4), 'params.shockwaves', 2, 6)
        p['speed'] = _check_num(p.get('speed', 1.0), 'params.speed', 0.4, 2.5)
        p['center_clear_ratio'] = _check_num(p.get('center_clear_ratio', 0.22), 'params.center_clear_ratio', 0.12, 0.38)

    elif recipe_name == 'twisted_ring_sculpture':
        p['outer_color'] = _check_hex(p.get('outer_color', '#F8FAFC'), 'params.outer_color')
        p['inner_color'] = _check_hex(p.get('inner_color', tkn.get('accent_color', '#38BDF8')), 'params.inner_color')
        p['rings'] = _check_int(p.get('rings', 20), 'params.rings', 10, 32)
        p['twist_deg'] = _check_num(p.get('twist_deg', 135.0), 'params.twist_deg', 30.0, 260.0)
        p['stroke_px'] = _check_num(p.get('stroke_px', 3.0), 'params.stroke_px', 1.5, 8.0)
        p['camera_orbit_deg'] = _check_num(p.get('camera_orbit_deg', 22.0), 'params.camera_orbit_deg', 0.0, 45.0)

    return p


# ---------------------------------------------------------------------------
# Batch 1: 8 Priority Recipes (7 Native Equivalents + 1 Freeze-Pose Trail)
# ---------------------------------------------------------------------------

def _expand_perspective_text_echo(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    units = _text_visual_units(p['text'])
    size = p['size'] if p['size'] is not None else _auto_font_size(w, h, units, base_1080=230.0, width_ratio=0.58, height_ratio=0.38)
    # Advance diagonally from upper-left deep space toward centered lower-right foreground so receding Echo copies fan out cleanly behind hero text without clipping frame edges.
    text_y0 = round(cy + size * 0.39 - h * 0.14, 2)
    text_y1 = round(cy + size * 0.39 + h * 0.06, 2)
    text_x0 = round(cx - w * p['vanishing_offset_x'], 2)
    text_x1 = round(cx + w * p['vanishing_offset_x'] * 0.42, 2)
    z0 = round(p['start_z'] * scale_u, 2)
    z1 = round(p['end_z'] * scale_u, 2)
    t_end = round(dur * 0.92, 4)

    layers = [
        {
            'type': 'text',
            'name': 'echo_3d_text',
            'text': p['text'],
            **_text_font_spec(p['text'], p['font_role'], 'Heavy'),
            'size': size,
            'color': p['fill_color'],
            'stroke': p['stroke_width'] > 0,
            'stroke_color': p['stroke_color'],
            'stroke_width': round(p['stroke_width'] * scale_u, 2),
            'stroke_over_fill': False,
            'justify': 'center',
            'three_d': True,
            'position': [text_x0, text_y0, z0],
            'keyframes': [
                {
                    'path': 'transform/position',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': [text_x0, text_y0, z0]},
                        {'time': t_end, 'value': [text_x1, text_y1, z1]},
                    ], dur),
                },
            ],
        },
        {
            'type': 'camera',
            'name': 'echo_wide_cam',
            'camera_type': 'twoNode',
            'preset': p['focal_preset'],
            'position': [round(cx + w * p['vanishing_offset_x'] * 0.15, 2), cy, round(-1140.0 * scale_u, 2)],
            'poi': [cx, cy, 0.0],
        },
        {
            'type': 'precompose',
            'name': 'echo_text_scene',
            'sources': ['echo_3d_text', 'echo_wide_cam'],
            'effects': [
                {
                    'name': 'ec.time.echo',
                    'values': {
                        'echoTime': round(p['echo_step_sec'], 4),
                        'numberOfEchoes': float(p['echoes']),
                        'startingIntensity': 1.0,
                        'decay': round(p['decay'], 3),
                        # EC 0.27.0 0-based enum: 5 = Composite In Front (AE 6 = Blend in EC!)
                        'echoOperator': 5,
                    },
                },
            ],
        },
    ]
    return layers


def _expand_ink_impact_flash(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    fps = p['_fps']
    sx = w / 1920.0
    sy = h / 1080.0
    src_w, src_h = p.get('_src_size') or (w, h)
    cover_sc = _fit_scale_pct(src_w, src_h, w, h, mode='cover')
    peak_h = round(p['streak_px'] * sx, 2)
    t_imp = round(p['impact_time'], 4)
    t_pre = round(max(0.0, t_imp - max(1.0 / fps, dur * 0.06)), 4)
    t_hold = round(min(dur, t_imp + max(2.0 / fps, dur * 0.14)), 4)
    t_tail = round(min(dur, max(t_hold + 0.02, dur * 0.88)), 4)

    disp_keys = _clamp_monotone_keys([
        {'time': 0.0, 'value': round(peak_h * 0.28, 2)},
        {'time': t_pre, 'value': round(peak_h * 0.42, 2)},
        {'time': t_imp, 'value': peak_h},
        {'time': t_hold, 'value': round(peak_h * 0.72, 2)},
        {'time': t_tail, 'value': round(peak_h * 0.18, 2)},
        {'time': round(dur, 4), 'value': 0.0},
    ], dur)

    streak_layer = {
        'type': 'footage',
        'name': 'ink_streak_src',
        'path': p['clip'],
        'time': 0.0,
        'out': round(dur, 4),
        'position': [cx, cy],
        'effects': [
            {'name': 'ec.color.tint', 'values': {'black': [0.0, 0.0, 0.0, 1.0], 'white': [1.0, 1.0, 1.0, 1.0], 'amount': 100.0}},
            {'name': 'ec.stylize.threshold', 'values': {'level': float(p['threshold'])}},
            {'name': 'ec.key.extract', 'values': {
                'channel': 0, 'blackPoint': 0.0, 'whitePoint': float(p['extract_white']),
                'blackSoftness': 0.0, 'whiteSoftness': 0.0, 'invert': False,
            }},
        ],
    }
    if cover_sc:
        streak_layer['scale'] = cover_sc
    if p['streak_band'] != 'full':
        y_bands = {'center': (0.28, 0.72), 'upper': (0.08, 0.52), 'lower': (0.48, 0.92)}
        y0r, y1r = y_bands[p['streak_band']]
        mw = float(src_w or w)
        mh = float(src_h or h)
        streak_layer['masks'] = [{
            'shape': 'rect',
            'rect': [0.0, round(mh * y0r, 2), mw, round(mh * (y1r - y0r), 2)],
            'mode': 'add',
            'feather': round(28.0 * min(mw / 1920.0, mh / 1080.0), 2),
        }]

    layers = [
        {
            'type': 'solid',
            'name': 'ink_stripe_src',
            'color': '#808080',
            'effects': [
                {
                    'name': 'ec.noise.fractal',
                    'values': {
                        'fractalType': 0,
                        'noiseType': 2,
                        'contrast': 302.0,
                        'brightness': -37.0,
                        'transform/uniformScaling': False,
                        'transform/scaleWidth': round(max(60.0, p['stripe_width'] * sx), 2),
                        'transform/scaleHeight': round(max(2.5, p['stripe_height'] * sy), 2),
                        'complexity': 6.0,
                    },
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/evolution',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': round(dur, 4), 'value': round(280.0 * dur, 2)},
                    ], dur),
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'ink_stripe_map',
            'sources': ['ink_stripe_src'],
            'visible': False,
        },
        {
            'type': 'footage',
            'name': 'ink_base_bw',
            'path': p['clip'],
            'time': 0.0,
            'out': round(dur, 4),
            'position': [cx, cy],
            **({'scale': cover_sc} if cover_sc else {}),
            'effects': [
                {'name': 'ec.color.tint', 'values': {'black': [0.0, 0.0, 0.0, 1.0], 'white': [1.0, 1.0, 1.0, 1.0], 'amount': 100.0}},
                {'name': 'ec.stylize.ccthreshold', 'values': {
                    'threshold': float(p['threshold']),
                    'channel': 0,
                    'invert': False,
                    'blend': round(p['blend_original'], 2),
                }},
            ],
        },
        streak_layer,
        {
            'type': 'precompose',
            'name': 'ink_streak_layer',
            'sources': ['ink_streak_src'],
            'effects': [
                {
                    'name': 'ec.distort.displacementmap',
                    'values': {
                        'useForHorizontal': 0,
                        'maxHorizontal': peak_h,
                        'useForVertical': 1,
                        'maxVertical': 0.0,
                        'displacementMapBehavior': 0,
                        'expandOutput': True,
                    },
                    'layer_inputs': {'displacementMapLayer': 'ink_stripe_map'},
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/maxHorizontal',
                    'interpolation': 'easyEaseOut',
                    'keys': disp_keys,
                },
            ],
        },
    ]

    if p['invert_peak']:
        inv_out = round(min(dur, t_imp + max(2.0 / fps, 0.06)), 4)
        layers.append({
            'type': 'adjustment',
            'name': 'ink_invert_flash',
            'in': t_imp,
            'out': inv_out,
            'effects': [{'name': 'ec.channel.invert'}],
        })
    return layers


def _expand_ribbed_glass_refraction(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    flutes = p['flutes']
    tiled_layer = {
        'type': 'precompose',
        'name': 'glass_tiled_pre',
        'sources': ['glass_ramp_src'],
    }
    if p['jitter_amount'] > 0.0:
        tiled_layer['effects'] = [
            {
                'name': 'ec.transition.cardwipe',
                'values': {
                    'completion': 0.0,
                    'rowsAndColumns': 0,
                    'rows': 1.0,
                    'columns': float(flutes),
                    'backSelf': False,
                    'positionJitter/xJitterAmount': round(p['jitter_amount'], 3),
                    'positionJitter/jitterSpeed': round(p['jitter_speed'], 3),
                    'positionJitter/yJitterAmount': 0.0,
                    'positionJitter/zJitterAmount': 0.0,
                },
            },
        ]

    src_w, src_h = p.get('_src_size') or (w, h)
    cover_sc = _fit_scale_pct(src_w, src_h, w, h, mode='cover')
    footage_layer = {
        'type': 'footage',
        'name': 'glass_subject',
        'path': p['clip'],
        'time': 0.0,
        'out': round(dur, 4),
        'position': [cx, cy],
        **({'scale': cover_sc} if cover_sc else {}),
    }
    if p['refraction_enabled']:
        footage_layer['effects'] = [
            {
                'name': 'ec.distort.ccblobbylize',
                'values': {
                    # EC 0.27.0 0-based enum: 6 = Lightness (5 = Hue!)
                    'property': 6,
                    'softness': round(p['softness'], 2),
                    'cutAway': round(p['cut_away'], 2),
                },
                'layer_inputs': {'blobLayer': 'glass_jitter_map'},
            },
        ]

    backdrop_layer = {
        'type': 'footage',
        'name': 'glass_backdrop_base',
        'path': p['clip'],
        'time': 0.0,
        'out': round(dur, 4),
        'position': [cx, cy],
        **({'scale': cover_sc} if cover_sc else {}),
    }
    layers = [
        {
            'type': 'solid',
            'name': 'glass_black_pad',
            'color': '#0A0A0A',
        },
        {
            'type': 'solid',
            'name': 'glass_ramp_src',
            'color': '#0A0A0A',
            'effects': [
                {
                    'name': 'ec.generate.gradientramp',
                    'values': {
                        'start': [0.0, cy],
                        'startColor': [1.0, 1.0, 1.0, 1.0],
                        'end': [float(w), cy],
                        'endColor': [0.04, 0.04, 0.04, 1.0],
                        'shape': 0,
                    },
                },
                {
                    'name': 'ec.distort.cctiler',
                    'values': {
                        'scale': round(100.0 / flutes, 4),
                        'center': [cx, cy],
                        'blendWithOriginal': 0.0,
                    },
                },
            ],
        },
        tiled_layer,
        {
            'type': 'precompose',
            'name': 'glass_jitter_map',
            'sources': ['glass_black_pad', 'glass_tiled_pre'],
            'visible': False,
        },
        backdrop_layer,
        footage_layer,
    ]
    if p['sheen_opacity'] > 0.0 and p['refraction_enabled']:
        layers.append({
            'type': 'comp_instance',
            'name': 'glass_sheen_overlay',
            'source_comp': 'glass_jitter_map',
            'time': 0.0,
            'in': 0.0,
            'out': round(dur, 4),
            'blend_mode': 'Overlay',
            'opacity': round(p['sheen_opacity'], 2),
        })
    return layers


def _expand_cartoon_bar_wipe(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    fps = p['_fps']
    colors = p['colors']
    stagger_sec = p['stagger_frames'] / fps
    total_stagger = max(0.0, (len(colors) - 1) * stagger_sec)
    # Keep entire multi-layer wipe cleanly transparent at t=0 and last frame, and 100% opaque at midpoint!
    core_span = max(0.16, dur - total_stagger - (1.5 / fps))
    mid_core = core_span * 0.5
    half_hold = min(core_span * 0.16, max(1.0 / fps, p['peak_hold'] * 0.45 + total_stagger * 0.25))
    t_peak_in = round(max(0.06, mid_core - half_hold), 4)
    t_peak_out = round(min(core_span - 0.06, mid_core + half_hold), 4)

    cw_keys = _clamp_monotone_keys([
        {'time': 0.0, 'value': 72.0},
        {'time': t_peak_in, 'value': 0.0},
        {'time': t_peak_out, 'value': 0.0},
        {'time': round(core_span, 4), 'value': 72.0},
    ], dur)

    layers = [
        {
            'type': 'solid',
            'name': 'cw_grad_src',
            'color': '#000000',
            'effects': [
                {
                    'name': 'ec.generate.gradientramp',
                    'values': {
                        # Smooth vertical gradient drives coordinated single-direction top-to-bottom full-width horizontal bars
                        'start': [cx, 0.0],
                        'startColor': [1.0, 1.0, 1.0, 1.0],
                        'end': [cx, float(h)],
                        'endColor': [0.0, 0.0, 0.0, 1.0],
                        'shape': 0,
                    },
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'cw_grad_map',
            'sources': ['cw_grad_src'],
            'visible': False,
        },
        {
            'type': 'solid',
            'name': 'cw_card_src',
            'color': '#FFFFFF',
            'effects': [
                {
                    'name': 'ec.transition.cardwipe',
                    'values': {
                        'completion': 72.0,
                        'transitionWidth': 72.0,
                        'rowsAndColumns': 0,
                        'rows': float(p['rows']),
                        'columns': 1.0,
                        'cardScale': 1.0,
                        'flipAxis': 0,      # X axis full-width bar flip (zero center seam / zero corner shear)
                        'flipDirection': 0,  # Positive
                        'flipOrder': 8,      # Gradient
                        'backSelf': False,
                    },
                    'layer_inputs': {'gradientLayer': 'cw_grad_map'},
                },
                {
                    'name': 'ec.generate.fill',
                    'values': {'color': [1.0, 1.0, 1.0, 1.0], 'opacity': 100.0},
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/completion',
                    'interpolation': 'linear',
                    'keys': cw_keys,
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'cw_core_comp',
            'sources': ['cw_grad_map', 'cw_card_src'],
            'visible': False,
        },
    ]

    for idx, hex_col in enumerate(colors):
        offset_t = round(idx * stagger_sec, 4)
        layers.append({
            'type': 'comp_instance',
            'name': f'cw_ribbon_{idx + 1}',
            'source_comp': 'cw_core_comp',
            'time': offset_t,
            'in': offset_t,
            'out': round(dur, 4),
            'position': [cx, cy],
            'scale': [round(p['stretch_x'], 2), 100.0],
            'effects': [
                {
                    'name': 'ec.generate.fill',
                    'values': {'color': _hex_to_rgba01(hex_col), 'opacity': 100.0},
                },
            ],
        })
    return layers


def _expand_cutout_jitter_outline(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    src_w, src_h = p.get('_src_size') or (w, h)
    fit_sc = _fit_scale_pct(src_w, src_h, w, h, mode='contain')
    choke_mag = round(min(100.0, max(2.0, p['outline_px'] * scale_u)), 2)
    border_px = round(max(2.0, p['roughen_border'] * scale_u), 2)
    r_scale = round(max(12.0, p['roughen_scale'] * scale_u), 2)
    j_expr = f'Math.floor(time * {round(p["jitter_fps"], 3)})'

    layers = [
        {
            'type': 'footage',
            'name': 'outline_src_fg',
            'path': p['foreground'],
            'time': 0.0,
            'out': round(dur, 4),
            'position': [cx, cy],
            **({'scale': fit_sc} if fit_sc else {}),
            'effects': [
                {
                    'name': 'ec.matte.simplechoker',
                    # EC 0.27.0 0-based enum: 1 = Matte (AE ExtendScript 2)
                    'values': {'view': 1, 'chokeMatte': -choke_mag},
                },
                {
                    'name': 'ec.key.extract',
                    'values': {
                        'channel': 0,
                        'blackPoint': 100.0,
                        'whitePoint': 255.0,
                        'blackSoftness': 0.0,
                        'whiteSoftness': 0.0,
                        'invert': False,
                    },
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'outline_jitter_plate',
            'sources': ['outline_src_fg'],
            'effects': [
                {
                    'name': 'ec.generate.fill',
                    'values': {'color': _hex_to_rgba01(p['outline_color']), 'opacity': 100.0},
                },
                {
                    'name': 'ec.stylize.roughenedges',
                    'values': {
                        # EC 0.27.0 0-based enum: 2 = Cut
                        'edgeType': 2,
                        'border': border_px,
                        'edgeSharpness': round(p['edge_sharpness'], 2),
                        'fractalInfluence': 1.0,
                        'scale': r_scale,
                        'stretch': 0.0,
                        'complexity': 3.0,
                    },
                },
            ],
            'expressions': {
                'effects/#2/evolutionOptions/randomSeed': j_expr,
            },
        },
    ]

    if p['shadow_offset'] > 0.0:
        sh = round(p['shadow_offset'] * scale_u, 2)
        layers.insert(
            2,
            {
                'type': 'comp_instance',
                'name': 'outline_drop_shadow',
                'source_comp': 'outline_jitter_plate',
                'time': 0.0,
                'in': 0.0,
                'out': round(dur, 4),
                'position': [round(cx + sh, 2), round(cy + sh, 2)],
                'opacity': 48.0,
                'effects': [
                    {'name': 'ec.generate.fill', 'values': {'color': [0.05, 0.06, 0.09, 1.0], 'opacity': 100.0}},
                ],
            },
        )

    layers.append({
        'type': 'footage',
        'name': 'outline_hero_fg',
        'path': p['foreground'],
        'time': 0.0,
        'out': round(dur, 4),
        'position': [cx, cy],
        **({'scale': fit_sc} if fit_sc else {}),
        'opacity': 100.0,
    })
    return layers


def _expand_freeze_pose_trail(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    src_w, src_h = p.get('_src_size') or (w, h)
    fit_sc = _fit_scale_pct(src_w, src_h, w, h, mode='contain')
    snap_times = p.get('_snap_times')
    n = p['snapshots']
    if not snap_times:
        t0, t1 = p['start_time'], p['end_time']
        snap_times = [round(t0 + (t1 - t0) * (k / max(1, n - 1)), 4) for k in range(n)]
    dur_r = round(dur, 4)

    layers = []
    for k, t_snap in enumerate(snap_times):
        frac = k / max(1, len(snap_times) - 1)
        base_op = round(p['trail_opacity'] * (0.40 + 0.44 * frac), 2)
        snap_layer = {
            'type': 'footage',
            'name': f'freeze_pose_{k + 1}',
            'path': p['foreground'],
            'time': 0.0,
            'freeze_at': t_snap,
            'in': t_snap,
            'out': dur_r,
            'position': [cx, cy],
            **({'scale': fit_sc} if fit_sc else {}),
            'opacity': base_op,
        }
        if p['tint_color']:
            rgb = _hex_to_rgba01(p['tint_color'])
            snap_layer['effects'] = [
                {
                    'name': 'ec.color.tint',
                    'values': {
                        'black': [round(rgb[0] * 0.25, 4), round(rgb[1] * 0.25, 4), round(rgb[2] * 0.25, 4), 1.0],
                        'white': rgb,
                        'amount': 38.0,
                    },
                },
            ]
        if p['fade_out'] and dur_r - t_snap > 0.12:
            snap_layer['keyframes'] = [
                {
                    'path': 'transform/opacity',
                    'interpolation': 'easyEaseOut',
                    'keys': _clamp_monotone_keys([
                        {'time': t_snap, 'value': base_op},
                        {'time': dur_r, 'value': round(base_op * 0.42, 2)},
                    ], dur_r),
                },
            ]
        layers.append(snap_layer)

    if p['live_hero']:
        layers.append({
            'type': 'footage',
            'name': 'freeze_live_hero',
            'path': p['foreground'],
            'time': 0.0,
            'in': 0.0,
            'out': dur_r,
            'position': [cx, cy],
            **({'scale': fit_sc} if fit_sc else {}),
            'opacity': 100.0,
        })
    return layers


def _expand_anime_flame(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = (min(w, h) / 1080.0) * (p['scale'] / 100.0)
    fps = p['_fps']
    spd = p['flow_speed']
    stagger_sec = round(min(p['stagger_frames'] / fps, max(0.0, dur * 0.35)), 4)

    # Sinuous cel-shaded 3-lick anime flame silhouette: broad rounded base tapering to sharp S-curved upward tips
    flame_pts = [
        [round(cx - 155 * scale_u, 2), round(cy + 275 * scale_u, 2)],
        [round(cx - 225 * scale_u, 2), round(cy + 145 * scale_u, 2)],
        [round(cx - 205 * scale_u, 2), round(cy - 15 * scale_u, 2)],
        [round(cx - 155 * scale_u, 2), round(cy - 210 * scale_u, 2)],
        [round(cx - 115 * scale_u, 2), round(cy - 45 * scale_u, 2)],
        [round(cx - 65 * scale_u, 2), round(cy - 215 * scale_u, 2)],
        [round(cx + 15 * scale_u, 2), round(cy - 370 * scale_u, 2)],
        [round(cx + 62 * scale_u, 2), round(cy - 175 * scale_u, 2)],
        [round(cx + 115 * scale_u, 2), round(cy - 95 * scale_u, 2)],
        [round(cx + 175 * scale_u, 2), round(cy - 255 * scale_u, 2)],
        [round(cx + 215 * scale_u, 2), round(cy - 30 * scale_u, 2)],
        [round(cx + 210 * scale_u, 2), round(cy + 155 * scale_u, 2)],
        [round(cx + 145 * scale_u, 2), round(cy + 280 * scale_u, 2)],
        [round(cx, 2), round(cy + 320 * scale_u, 2)],
    ]

    layers = [
        {
            'type': 'shape',
            'name': 'flame_shape_base',
            'path_vertices': flame_pts,
            'path_closed': True,
            'path_fill': '#D8D8D8',
            'strokeWidth': 0.0,
            'track_matte': {'layer': 'flame_hole_matte', 'kind': 'luma'},
            'effects': [
                {
                    'name': 'ec.stylize.roughenedges',
                    'values': {
                        'edgeType': 2,  # Cut: sharp hard cel edge
                        'border': round(32.0 * scale_u, 2),
                        'edgeSharpness': 10.0,
                        'fractalInfluence': 1.0,
                        'scale': round(115.0 * scale_u, 2),
                        'complexity': 2.0,
                        'evolution': 180.0,
                    },
                },
                {
                    'name': 'ec.distort.turbulentdisplace',
                    'values': {
                        'displacement': 0,
                        'amount': round(54.0 * scale_u, 2),
                        'size': round(72.0 * scale_u, 2),
                        'complexity': 1.0,
                        'pinning': 0,
                        'offset': [cx, cy],
                    },
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#2/offset',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': [round(cx + 40 * scale_u, 2), round(cy + 160 * scale_u, 2)]},
                        {'time': round(dur, 4), 'value': [round(cx - 120 * spd * scale_u, 2), round(cy - 360 * spd * scale_u, 2)]},
                    ], dur),
                },
            ],
        },
        {
            'type': 'solid',
            'name': 'flame_hole_matte',
            'color': '#FFFFFF',
            'effects': [
                {
                    'name': 'ec.noise.fractal',
                    'values': {
                        'fractalType': 0,
                        'noiseType': 2,
                        'contrast': 360.0,
                        'brightness': 125.0,
                        'transform/scale': round(86.0 * scale_u, 2),
                        'complexity': 1.0,
                        'transform/offset': [cx, cy],
                    },
                },
                {'name': 'ec.stylize.threshold', 'values': {'level': 118.0}},
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/evolution',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': round(dur, 4), 'value': round(240.0 * dur * spd, 2)},
                    ], dur),
                },
                {
                    'path': 'effects/#1/transform/offset',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': [cx, round(cy + 90 * scale_u, 2)]},
                        {'time': round(dur, 4), 'value': [round(cx - 80 * spd * scale_u, 2), round(cy - 320 * spd * scale_u, 2)]},
                    ], dur),
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'flame_base_cutout',
            'sources': ['flame_shape_base', 'flame_hole_matte'],
            'visible': False,
        },
        {
            'type': 'solid',
            'name': 'flame_disp_src',
            'color': '#808080',
            'effects': [
                {
                    'name': 'ec.noise.fractal',
                    'values': {
                        'fractalType': 0,
                        'noiseType': 2,
                        'contrast': 195.0,
                        'brightness': 8.0,
                        'transform/uniformScaling': False,
                        'transform/scaleWidth': round(150.0 * scale_u, 2),
                        'transform/scaleHeight': round(320.0 * scale_u, 2),
                        'complexity': 4.0,
                        'transform/offset': [cx, cy],
                    },
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/transform/offset',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': [cx, cy]},
                        {'time': round(dur, 4), 'value': [round(cx - 180 * spd * scale_u, 2), round(cy - 400 * spd * scale_u, 2)]},
                    ], dur),
                },
                {
                    'path': 'effects/#1/evolution',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': round(dur, 4), 'value': round(180.0 * dur * spd, 2)},
                    ], dur),
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'flame_disp_map',
            'sources': ['flame_disp_src'],
            'visible': False,
        },
    ]

    # 4 crisp hard-edged cel passes: outer rim -> staggered shadow mid -> main core -> bright inner heart
    passes = [
        ('flame_rim_pass', p['rim_color'], 0.0, [cx, cy], [110.0, 108.0], 56.0, 96.0, True),
        ('flame_mid_pass', p['mid_color'], stagger_sec, [cx, round(cy + 10 * scale_u, 2)], [100.0, 98.0], 48.0, 82.0, False),
        ('flame_core_pass', p['core_color'], 0.0, [cx, round(cy + 26 * scale_u, 2)], [86.0, 84.0], 40.0, 68.0, False),
        ('flame_hot_heart', p['rim_color'], 0.0, [cx, round(cy + 82 * scale_u, 2)], [48.0, 48.0], 26.0, 46.0, True),
    ]
    for pname, hex_c, t_shift, pos_xy, sc, dh, dv, add_glow in passes:
        fxs = [
            {
                'name': 'ec.distort.displacementmap',
                'values': {
                    'useForHorizontal': 0,
                    'maxHorizontal': round(dh * scale_u, 2),
                    'useForVertical': 1,
                    'maxVertical': round(dv * scale_u, 2),
                    'displacementMapBehavior': 0,
                    'expandOutput': True,
                },
                'layer_inputs': {'displacementMapLayer': 'flame_disp_map'},
            },
            {
                'name': 'ec.generate.fill',
                'values': {'color': _hex_to_rgba01(hex_c), 'opacity': 100.0},
            },
        ]
        if add_glow and p['glow_intensity'] > 0.0:
            fxs.append({
                'name': 'ec.stylize.glow',
                'values': {
                    'based': 1,
                    'threshold': 48.0,
                    'radius': round(18.0 * scale_u, 2),
                    'intensity': round(0.38 * p['glow_intensity'], 3),
                    'glowOperation': 3,  # Screen
                },
            })
        layers.append({
            'type': 'comp_instance',
            'name': pname,
            'source_comp': 'flame_base_cutout',
            'time': t_shift,
            'in': t_shift,
            'out': round(dur, 4),
            'position': pos_xy,
            'scale': sc,
            'effects': fxs,
        })
    return layers


def _expand_rgb_card_flip(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    fps = p['_fps']
    max_units = max(_text_visual_units(p['text']), _text_visual_units(p['back_text']))
    size = p['size'] if p['size'] is not None else _auto_font_size(w, h, max_units, base_1080=250.0, width_ratio=0.70, height_ratio=0.40)
    text_y = round(cy + size * 0.39, 2)
    # Match font family & weight strictly between front and back text
    unified_font = _text_font_spec(p['text'] + p['back_text'], 'sans', 'Heavy')

    dt = round(p['stagger_frames'] / fps, 4)
    t_flip_start = round(min(0.12, dur * 0.08), 4)
    t_flip_end = round(max(t_flip_start + 0.25, min(dur - 2.5 * dt - 0.22, dur * 0.66)), 4)
    t_flip_mid = round((t_flip_start + t_flip_end) * 0.5, 4)

    layers = [
        {
            'type': 'solid',
            'name': 'rgb_flip_noise_src',
            'color': '#FFFFFF',
            'effects': [
                {
                    'name': 'ec.noise.fractal',
                    'values': {
                        'fractalType': 0,
                        'noiseType': 2,
                        'contrast': 320.0,
                        'brightness': -25.0,
                        'transform/uniformScaling': True,
                        'transform/scale': round(max(24.0, 88.0 * scale_u), 2),
                        'complexity': 4.0,
                    },
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'rgb_flip_noise',
            'sources': ['rgb_flip_noise_src'],
            'visible': False,
        },
        {
            'type': 'text',
            'name': 'rgb_flip_back_txt',
            'text': p['back_text'],
            **unified_font,
            'size': size,
            'color': '#FFFFFF',
            'stroke': False,
            'justify': 'center',
            'position': [cx, text_y],
            'effects': [
                {
                    'name': 'ec.generate.gradientramp',
                    'values': {
                        'start': [cx, round(cy - h * 0.16, 2)],
                        'startColor': _hex_to_rgba01(p['back_colors'][0]),
                        'end': [cx, round(cy + h * 0.16, 2)],
                        'endColor': _hex_to_rgba01(p['back_colors'][1]),
                        'shape': 0,
                    },
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'rgb_flip_back',
            'sources': ['rgb_flip_back_txt'],
            'visible': False,
        },
        {
            'type': 'text',
            'name': 'rgb_flip_front_txt',
            'text': p['text'],
            **unified_font,
            'size': size,
            'color': '#FFFFFF',
            'stroke': False,
            'justify': 'center',
            'position': [cx, text_y],
            'effects': [
                {
                    'name': 'ec.generate.gradientramp',
                    'values': {
                        'start': [cx, round(cy - h * 0.16, 2)],
                        'startColor': _hex_to_rgba01(p['front_colors'][0]),
                        'end': [cx, round(cy + h * 0.16, 2)],
                        'endColor': _hex_to_rgba01(p['front_colors'][1]),
                        'shape': 0,
                    },
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'rgb_flip_front',
            'sources': ['rgb_flip_front_txt'],
            'effects': [
                {
                    'name': 'ec.transition.cardwipe',
                    'values': {
                        'completion': 0.0,
                        'transitionWidth': 34.0,
                        'rowsAndColumns': 0,
                        'rows': float(p['rows']),
                        'columns': float(p['columns']),
                        'cardScale': 1.0,
                        'flipAxis': 0,       # X axis 3D card flip
                        'flipDirection': 0,  # Cohesive positive card flip
                        'flipOrder': 8,      # Gradient
                        'backSelf': False,
                        'positionJitter/jitterSpeed': 0.35,
                        'positionJitter/yJitterSpeed': 0.35,
                        'positionJitter/zJitterSpeed': 0.35,
                    },
                    'layer_inputs': {
                        'backLayer': 'rgb_flip_back',
                        'gradientLayer': 'rgb_flip_noise',
                    },
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/completion',
                    'interpolation': 'easyEase',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': t_flip_start, 'value': 0.0},
                        {'time': t_flip_end, 'value': 100.0},
                    ], dur),
                },
                {
                    'path': 'effects/#1/positionJitter/xJitterAmount',
                    'interpolation': 'easyEase',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': t_flip_start, 'value': 0.0},
                        {'time': t_flip_mid, 'value': 0.20},
                        {'time': t_flip_end, 'value': 0.0},
                    ], dur),
                },
                {
                    'path': 'effects/#1/positionJitter/yJitterAmount',
                    'interpolation': 'easyEase',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': t_flip_start, 'value': 0.0},
                        {'time': t_flip_mid, 'value': 0.30},
                        {'time': t_flip_end, 'value': 0.0},
                    ], dur),
                },
                {
                    'path': 'effects/#1/positionJitter/zJitterAmount',
                    'interpolation': 'easyEase',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': t_flip_start, 'value': 0.0},
                        {'time': t_flip_mid, 'value': 1.4},
                        {'time': t_flip_end, 'value': 0.0},
                    ], dur),
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'rgb_flip_core',
            'sources': ['rgb_flip_noise', 'rgb_flip_back', 'rgb_flip_front'],
            'visible': False,
        },
    ]

    # Bottom-to-top: Red (+0), Green (+dt), Blue (+2*dt) outline trails fading out on convergence -> Hero on top
    # Note: EC add_keyframe timestamps on shifted comp_instance layers are in layer-local time (compTime = t_off + layerTime).
    stroke_sz = round(max(1.5, p['stroke_px'] * scale_u), 2)
    trail_specs = [
        ('rgb_trail_red', [1.0, 0.12, 0.18, 1.0], 0.0),
        ('rgb_trail_green', [0.0, 0.96, 0.25, 1.0], dt),
        ('rgb_trail_blue', [0.11, 0.55, 1.0, 1.0], round(2.0 * dt, 4)),
    ]
    max_comp_end = max(t_flip_start + 0.16, dur - (2.0 / fps))
    for tname, rgba, t_off in trail_specs:
        avail_layer_dur = max(0.08, max_comp_end - t_off)
        lt_in = min(avail_layer_dur * 0.25, max(0.01, t_flip_start))
        lt_hold = min(avail_layer_dur * 0.78, max(lt_in + 0.04, t_flip_end))
        lt_out = min(avail_layer_dur, max(lt_hold + 0.04, t_flip_end + 0.10))
        layers.append({
            'type': 'comp_instance',
            'name': tname,
            'source_comp': 'rgb_flip_core',
            'time': t_off,
            'in': t_off,
            'out': round(dur, 4),
            'position': [cx, cy],
            'effects': [
                {'name': 'ec.generate.fill', 'values': {'color': [0.0, 0.0, 0.0, 1.0], 'opacity': 100.0}},
            ],
            'styles': ['stroke'],
            'style_props': {
                'layerStyles/stroke/color': rgba,
                'layerStyles/stroke/size': stroke_sz,
                'layerStyles/stroke/opacity': 100.0,
            },
            'keyframes': [
                {
                    'path': 'transform/opacity',
                    'interpolation': 'easyEaseOut',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': lt_in, 'value': 95.0},
                        {'time': lt_hold, 'value': 90.0},
                        {'time': lt_out, 'value': 0.0},
                    ], avail_layer_dur),
                },
            ],
        })

    layers.append({
        'type': 'comp_instance',
        'name': 'rgb_flip_hero',
        'source_comp': 'rgb_flip_core',
        'time': 0.0,
        'in': 0.0,
        'out': round(dur, 4),
        'position': [cx, cy],
    })
    return layers


# ---------------------------------------------------------------------------
# Batch 2: 4 Representative Commercial-Plugin Open-Source EC Approximations
# ---------------------------------------------------------------------------

def _expand_suspended_type_strings(p, w, h, dur):
    chars = p['_chars']
    n = len(chars)
    scale_u = min(w, h) / 1080.0
    size = p['size'] if p['size'] is not None else _auto_font_size(w, h, max(1, n), base_1080=195.0, width_ratio=0.64, height_ratio=0.28)
    unified_font = _text_font_spec(p['text'], 'sans', 'Bold')
    # Hang cleanly from top frame edge with ceiling mount pin; EC baseline sits 0.85*size below glyph top!
    top_y = 0.0
    pin_y = round(max(4.0, h * 0.02), 2)
    rest_y = round(h * 0.66, 2)
    drop_px = round(min(h * 0.34, p['drop_px'] * scale_u), 2)
    glyph_attach_dy = round(size * 0.85, 2)
    start_y = round(max(pin_y + glyph_attach_dy + 14.0 * scale_u, rest_y - drop_px), 2)
    thick = round(max(1.5, p['string_thickness'] * scale_u), 2)
    s_rgba = _hex_to_rgba01(p['string_color'])

    span_x = w * (0.16 if n == 1 else min(0.68, 0.14 * n))
    x0 = w * 0.5 - span_x * 0.5
    step_x = span_x / max(1, n - 1) if n > 1 else 0.0

    stagger = min(0.11, (dur * 0.35) / max(1, n))
    drop_t = min(0.42, max(0.18, dur * 0.24))
    layers = []

    for i, ch in enumerate(chars):
        xi = round(w * 0.5 if n == 1 else x0 + i * step_x, 2)
        t_go = round(i * stagger, 4)
        t_hit = round(min(dur - 0.12, t_go + drop_t), 4)
        t_up = round(min(dur - 0.06, t_hit + drop_t * 0.38), 4)
        t_set = round(min(dur, t_up + drop_t * 0.32), 4)

        y_ov = round(rest_y + drop_px * 0.12, 2)
        y_reb = round(rest_y - drop_px * 0.05, 2)
        swing = round(p['swing_deg'] * (1.0 if i % 2 == 0 else -1.0), 2)
        raw_states = [
            (0.0, start_y, swing),
            (t_go, start_y, swing),
            (t_hit, y_ov, round(-swing * 0.45, 2)),
            (t_up, y_reb, round(swing * 0.18, 2)),
            (t_set, rest_y, 0.0),
        ]
        pos_keys = _clamp_monotone_keys([{'time': t, 'value': [xi, y]} for t, y, _ in raw_states], dur)
        rot_keys = _clamp_monotone_keys([{'time': t, 'value': deg} for t, _, deg in raw_states], dur)
        # Rotate attachment point around baseline pivot so string tip stays glued to glyph top edge even while tilted!
        beam_end_keys = []
        for pos_k, rot_k in zip(pos_keys, rot_keys):
            rad = math.radians(float(rot_k['value']))
            ax = round(pos_k['value'][0] + glyph_attach_dy * math.sin(rad), 2)
            ay = round(pos_k['value'][1] - glyph_attach_dy * math.cos(rad), 2)
            beam_end_keys.append({'time': pos_k['time'], 'value': [ax, ay]})

        # Puppet string (ec.generate.beam pinned at top edge [xi, top_y] -> exact glyph top anchor)
        layers.append({
            'type': 'solid',
            'name': f'string_beam_{i + 1}',
            'color': '#000000',
            'effects': [
                {
                    'name': 'ec.generate.beam',
                    'values': {
                        'startPoint': [xi, top_y],
                        'endPoint': beam_end_keys[0]['value'],
                        'length': 100.0,
                        'time': 50.0,
                        'startThickness': thick,
                        'endThickness': thick,
                        'softness': 10.0,
                        'insideColor': s_rgba,
                        'outsideColor': s_rgba,
                        'compositeOnOriginal': False,
                    },
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/endPoint',
                    'interpolation': 'easyEase',
                    'keys': beam_end_keys,
                },
            ],
        })
        # Top fixed suspension pin dot
        layers.append({
            'type': 'shape',
            'name': f'string_pin_{i + 1}',
            'kind': 'ellipse',
            'size': [round(10.0 * scale_u, 2), round(10.0 * scale_u, 2)],
            'fill': p['string_color'],
            'strokeWidth': 0.0,
            'position': [xi, pin_y],
        })
        # Hanging character glyph (uniform CJK bold weight)
        layers.append({
            'type': 'text',
            'name': f'string_glyph_{i + 1}',
            'text': ch,
            **unified_font,
            'size': size,
            'color': p['text_color'],
            'stroke': False,
            'justify': 'center',
            'position': [xi, start_y],
            'keyframes': [
                {'path': 'transform/position', 'interpolation': 'easyEase', 'keys': pos_keys},
                {'path': 'transform/rotation', 'interpolation': 'easyEase', 'keys': rot_keys},
            ],
        })
    return layers


def _expand_pixel_type_converge(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    units = _text_visual_units(p['text'])
    size = p['size'] if p['size'] is not None else _auto_font_size(w, h, units, base_1080=260.0, width_ratio=0.74, height_ratio=0.40)
    text_y = round(cy + size * 0.39, 2)
    t_wipe_start = round(min(0.08, dur * 0.05), 4)
    t_converge = round(max(t_wipe_start + 0.25, dur * 0.80), 4)
    sc = p['scatter_strength']
    glow_rgba = _hex_to_rgba01(p['glow_color'])

    layers = [
        {
            'type': 'solid',
            'name': 'pix_noise_bg',
            'color': '#808080',
            'effects': [
                {
                    'name': 'ec.noise.fractal',
                    'values': {
                        'fractalType': 0,
                        'noiseType': 0,  # Block
                        'contrast': 280.0,
                        'brightness': 12.0,
                        'transform/scale': round(max(8.0, 22.0 * scale_u), 2),
                        'complexity': 2.0,
                    },
                },
                {
                    'name': 'ec.color.colorama',
                    'values': {'outputCycle/usePresetPalette': 0},
                },
                {
                    'name': 'ec.stylize.mosaic',
                    'values': {
                        'horizontal': float(p['cols']),
                        'vertical': float(p['rows']),
                        'sharpColors': True,
                    },
                },
            ],
        },
        {
            'type': 'solid',
            'name': 'pix_black_wipe',
            'color': '#000000',
            'effects': [
                {
                    'name': 'ec.transition.linearwipe',
                    'values': {
                        'completion': 100.0,
                        'angle': round(p['wipe_angle'], 2),
                        'feather': round(220.0 * scale_u, 2),
                    },
                },
            ],
            'keyframes': [
                {
                    'path': 'effects/#1/completion',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 100.0},
                        {'time': t_wipe_start, 'value': 100.0},
                        {'time': t_converge, 'value': 0.0},
                    ], dur),
                },
            ],
        },
        {
            'type': 'precompose',
            'name': 'pix_driver_pre',
            'sources': ['pix_noise_bg', 'pix_black_wipe'],
            'visible': False,
        },
        {
            'type': 'text',
            'name': 'pix_text_src',
            'text': p['text'],
            **_text_font_spec(p['text'], 'sans', 'Heavy'),
            'size': size,
            'color': p['text_color'],
            'stroke': False,
            'justify': 'center',
            'position': [cx, text_y],
            # Card Dance splits the text into cols*rows 3D tiles while scattered and restores crisp text as the wipe completes.
        },
        {
            'type': 'precompose',
            'name': 'pix_converge_hero',
            'sources': ['pix_text_src'],
            'effects': [
                {
                    'name': 'ec.sim.carddance',
                    'values': {
                        'rowsColumns': 0,
                        'rows': float(p['rows']),
                        'columns': float(p['cols']),
                        'xPosition/xPosSource': 2,  # Red 1
                        'xPosition/xPosMultiplier': round(4.2 * sc, 3),
                        'xPosition/xPosOffset': 0.0,
                        'yPosition/yPosSource': 3,  # Green 1
                        'yPosition/yPosMultiplier': round(-3.4 * sc, 3),
                        'yPosition/yPosOffset': 0.0,
                        'zPosition/zPosSource': 4,  # Blue 1
                        'zPosition/zPosMultiplier': round(5.0 * sc, 3),
                        'zPosition/zPosOffset': 0.0,
                        'xRotation/xRotSource': 1,
                        'xRotation/xRotMultiplier': round(1.2 * sc, 3),
                        'yRotation/yRotSource': 2,
                        'yRotation/yRotMultiplier': round(1.2 * sc, 3),
                    },
                    'layer_inputs': {'gradientLayer1': 'pix_driver_pre'},
                },
                {
                    'name': 'ec.stylize.glow',
                    'values': {
                        'based': 1,
                        'threshold': 48.0,
                        'radius': round(14.0 * scale_u, 2),
                        'intensity': 0.55,
                        'colors': 1,  # A & B Colors
                        'colorA': [1.0, 1.0, 1.0, 1.0],
                        'colorB': glow_rgba,
                        'glowOperation': 3,  # Screen
                    },
                },
                {
                    'name': 'ec.stylize.glow',
                    'values': {
                        'based': 1,
                        'threshold': 42.0,
                        'radius': round(54.0 * scale_u, 2),
                        'intensity': 0.28,
                        'colors': 1,
                        'colorA': glow_rgba,
                        'colorB': [0.0, 0.0, 0.0, 1.0],
                        'glowOperation': 3,
                    },
                },
            ],
        },
    ]
    return layers


def _expand_radial_speed_tunnel(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    r_inner = max(48.0 * scale_u, min(w, h) * 0.5 * p['center_clear_ratio'])
    r_outer = math.hypot(w * 0.5, h * 0.5) * 1.15
    spd = p['speed']
    rays = p['rays']
    shockwaves = p['shockwaves']
    layers = []

    # 1. Evenly spaced outward shockwave rings (Add blend, clean transparent center)
    ring_period = max(0.32, (dur / max(2, shockwaves)) / spd)
    ring_base_diam = round(min(w, h) * 0.42, 2)
    ring_start_scale = round(max(52.0, p['center_clear_ratio'] * 265.0), 2)
    for k in range(shockwaves):
        t0 = round((k / max(1, shockwaves)) * max(0.2, dur * 0.86), 4)
        t1 = round(min(dur, t0 + max(0.38, ring_period * 1.45)), 4)
        if t1 <= t0 + 0.05:
            t1 = round(dur, 4)
        t_mid = round(t0 + (t1 - t0) * 0.35, 4)
        layers.append({
            'type': 'shape',
            'name': f'tunnel_shockwave_{k + 1}',
            'kind': 'ellipse',
            'size': [ring_base_diam, ring_base_diam],
            'fillOpacity': 0.0,
            'stroke': p['ring_color'],
            'strokeWidth': round(max(4.0, 14.0 * scale_u), 2),
            'position': [cx, cy],
            'blend_mode': 'Add',
            'effects': [
                {'name': 'ec.blur.gaussian', 'values': {'blurriness': round(8.0 * scale_u, 2), 'dimensions': 0}},
                {'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 25.0, 'radius': round(28.0 * scale_u, 2), 'intensity': 1.05}},
            ],
            'keyframes': [
                {
                    'path': 'transform/scale',
                    'interpolation': 'easyEaseIn',
                    'keys': _clamp_monotone_keys([
                        {'time': t0, 'value': [ring_start_scale, ring_start_scale]},
                        {'time': t1, 'value': [340.0, 340.0]},
                    ], dur),
                },
                {
                    'path': 'transform/opacity',
                    'interpolation': 'easyEase',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 0.0},
                        {'time': max(0.005, t0), 'value': 0.0},
                        {'time': t_mid, 'value': 78.0},
                        {'time': t1, 'value': 0.0},
                    ], dur),
                },
            ],
        })

    # 2. Deterministic periodic staggered tapered laser speed streaks radiating outward continuously
    travel_dur = max(0.24, min(dur * 0.52, 0.56 / spd))
    cycle_gap = 0.05
    cycle_period = travel_dur + cycle_gap
    for i in range(rays):
        angle_deg = (360.0 * i / rays) + ((i * 37) % 11 - 5) * 0.7
        rad = math.radians(angle_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        nx, ny = -sa, ca
        col = p['accent_color'] if (i % 3 == 0) else p['line_color']
        half_len = round((85.0 + (i % 4) * 32.0) * scale_u, 2)
        half_w = round((3.2 + (i % 3) * 1.4) * scale_u, 2)
        verts = [
            [round(cx - ca * half_len, 2), round(cy - sa * half_len, 2)],
            [round(cx + nx * half_w, 2), round(cy + ny * half_w, 2)],
            [round(cx + ca * half_len, 2), round(cy + sa * half_len, 2)],
            [round(cx - nx * half_w, 2), round(cy - ny * half_w, 2)],
        ]
        r_start = r_inner + half_len * 1.10
        # EC shape.newPath(space='comp') centers layer at [cx, cy]; add [cx, cy] so rays radiate outward from comp center!
        x0, y0 = round(cx + ca * r_start, 2), round(cy + sa * r_start, 2)
        x1, y1 = round(cx + ca * r_outer, 2), round(cy + sa * r_outer, 2)

        phase = ((i * 7) % rays) / float(rays)
        t_cur = round(phase * cycle_period, 4)
        pos_keys = []
        op_keys = [{'time': 0.0, 'value': 0.0}] if t_cur > 0.008 else []
        while t_cur < dur - 0.04:
            t_exit = round(min(dur, t_cur + travel_dur), 4)
            frac = min(1.0, (t_exit - t_cur) / max(0.01, travel_dur))
            ex = round(x0 + (x1 - x0) * frac, 2)
            ey = round(y0 + (y1 - y0) * frac, 2)
            t_peak = round(t_cur + (t_exit - t_cur) * 0.45, 4)
            pos_keys.append({'time': t_cur, 'value': [x0, y0]})
            pos_keys.append({'time': t_exit, 'value': [ex, ey]})
            op_keys.append({'time': t_cur, 'value': 0.0})
            op_keys.append({'time': t_peak, 'value': 96.0})
            op_keys.append({'time': t_exit, 'value': 0.0})
            t_cur = round(t_cur + cycle_period, 4)
        if not pos_keys:
            pos_keys = [{'time': 0.0, 'value': [x0, y0]}, {'time': round(dur, 4), 'value': [x1, y1]}]
            op_keys = [{'time': 0.0, 'value': 0.0}, {'time': round(dur * 0.5, 4), 'value': 96.0}, {'time': round(dur, 4), 'value': 0.0}]

        layers.append({
            'type': 'shape',
            'name': f'tunnel_ray_{i + 1}',
            'path_vertices': verts,
            'path_closed': True,
            'path_fill': col,
            'strokeWidth': 0.0,
            'position': [x0, y0],
            'blend_mode': 'Add',
            'effects': [
                {'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 20.0, 'radius': round(18.0 * scale_u, 2), 'intensity': 0.9}},
            ],
            'keyframes': [
                {
                    'path': 'transform/position',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys(pos_keys, dur),
                },
                {
                    'path': 'transform/opacity',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys(op_keys, dur),
                },
            ],
        })
    return layers


def _expand_twisted_ring_sculpture(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    n_outer = p['rings']
    n_inner = max(6, n_outer // 2)
    twist = p['twist_deg']
    stroke_w = round(max(1.8, p['stroke_px'] * scale_u), 2)
    # Sized to stay comfortably inside vertical safe margin across full 3D orbit (zero top/bottom clipping!)
    base_d = round(min(w, h) * 0.44, 2)
    z_span = round(250.0 * scale_u, 2)

    cam_z = round(-1280.0 * scale_u, 2)
    orbit_rad = math.radians(p['camera_orbit_deg'])
    orbit_x = round(abs(cam_z) * math.sin(orbit_rad) * 0.58, 2)
    orbit_y = round(abs(cam_z) * math.sin(orbit_rad) * 0.20, 2)

    layers = []
    scene_sources = []
    # Outer 3D twisted ribbon rings (linear shape-order progression; keep glow on unified precomp)
    for i in range(n_outer):
        u = i / max(1, n_outer - 1)
        z = round((u - 0.5) * 2.0 * z_span, 2)
        rx0 = round(18.0 + u * twist * 0.85, 2)
        ry0 = round(-25.0 + u * twist * 0.60, 2)
        rz0 = round(u * 42.0, 2)
        sx = round(88.0 + 30.0 * u, 2)
        sy = round(106.0 - 28.0 * u, 2)
        op = round(50.0 + 50.0 * (1.0 - abs(u - 0.5) * 1.1), 2)
        lname = f'sculpt_outer_{i + 1}'
        scene_sources.append(lname)
        layers.append({
            'type': 'shape',
            'name': lname,
            'kind': 'ellipse',
            'size': [base_d, round(base_d * 0.72, 2)],
            'fillOpacity': 0.0,
            'stroke': p['outer_color'],
            'strokeWidth': stroke_w,
            'three_d': True,
            'position': [cx, cy, z],
            'scale': [sx, sy, 100.0],
            'rotation_x': rx0,
            'rotation_y': ry0,
            'rotation_z': rz0,
            'opacity': op,
            'keyframes': [
                {
                    'path': 'transform/rotationX',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': rx0},
                        {'time': round(dur, 4), 'value': round(rx0 + 48.0, 2)},
                    ], dur),
                },
                {
                    'path': 'transform/rotationY',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': ry0},
                        {'time': round(dur, 4), 'value': round(ry0 + 72.0, 2)},
                    ], dur),
                },
            ],
        })

    # Inner counter-twisted nested sculpture inside the same 3D precomp
    inner_d = round(base_d * 0.46, 2)
    for j in range(n_inner):
        u = j / max(1, n_inner - 1)
        z = round((u - 0.5) * 1.3 * z_span, 2)
        rx0 = round(-22.0 - u * twist * 0.75, 2)
        ry0 = round(35.0 + u * twist * 0.55, 2)
        rz0 = round(-u * 35.0, 2)
        lname = f'sculpt_inner_{j + 1}'
        scene_sources.append(lname)
        layers.append({
            'type': 'shape',
            'name': lname,
            'kind': 'ellipse',
            'size': [inner_d, round(inner_d * 0.78, 2)],
            'fillOpacity': 0.0,
            'stroke': p['inner_color'],
            'strokeWidth': round(stroke_w * 0.95, 2),
            'three_d': True,
            'position': [cx, cy, z],
            'rotation_x': rx0,
            'rotation_y': ry0,
            'rotation_z': rz0,
            'opacity': 92.0,
            'keyframes': [
                {
                    'path': 'transform/rotationY',
                    'interpolation': 'linear',
                    'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': ry0},
                        {'time': round(dur, 4), 'value': round(ry0 - 85.0, 2)},
                    ], dur),
                },
            ],
        })

    # Orbiting 35mm two-node 3D camera + unified post-3D subtle glow on precomp
    scene_sources.append('sculpt_cam_35mm')
    layers.append({
        'type': 'camera',
        'name': 'sculpt_cam_35mm',
        'camera_type': 'twoNode',
        'preset': '35mm',
        'position': [round(cx - orbit_x, 2), round(cy - orbit_y, 2), cam_z],
        'poi': [cx, cy, 0.0],
        'keyframes': [
            {
                'path': 'transform/position',
                'interpolation': 'easyEase',
                'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': [round(cx - orbit_x, 2), round(cy - orbit_y, 2), cam_z]},
                    {'time': round(dur, 4), 'value': [round(cx + orbit_x, 2), round(cy + orbit_y, 2), round(cam_z * 0.94, 2)]},
                ], dur),
            },
        ],
    })
    layers.append({
        'type': 'precompose',
        'name': 'sculpt_3d_scene',
        'sources': scene_sources,
        'effects': [
            {'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 42.0, 'radius': round(14.0 * scale_u, 2), 'intensity': 0.42, 'glowOperation': 3}},
        ],
    })
    return layers


# ---------------------------------------------------------------------------
# Single-source recipe registry (retrieval bindings live in openedit_engine.ec_motion_bindings)
# ---------------------------------------------------------------------------

EC_MOTION_RECIPES = {
    'perspective_text_echo': {
        'description': '3D wide-angle stroked text advancing along Z with precomposed Composite-In-Front Echo trail (AE #13 native equivalent).',
        'params': {
            'text': 'required display text string (<=32 chars)',
            'theme': 'optional contemporary theme token',
            'fill_color': 'hex text fill (default #FFFFFF)',
            'stroke_color': 'hex text stroke (default theme accent or #3B82F6)',
            'stroke_width': '0..28 px stroke width at 1080p (default 6.5)',
            'size': 'optional 24..460 font size px',
            'echoes': '2..12 echo copies (default 6)',
            'echo_step_sec': '-1.5..-0.01 negative echo interval seconds (default auto-scaled)',
            'decay': '0.45..1.0 echo intensity decay (default 0.84)',
            'focal_preset': '15mm|20mm|24mm|28mm|35mm|50mm camera lens (default 24mm)',
            'vanishing_offset_x': '-0.35..0.35 horizontal off-axis vanishing point ratio (default 0.14)',
            'start_z': '150..2200 starting Z depth (default 980)',
            'end_z': '-900..140 ending Z depth (default -140)',
            'font_role': 'display|sans|serif|mono|brush (default sans; CJK falls back from Latin-only display to sans Bold/Heavy)',
        },
        'builder': _expand_perspective_text_echo,
    },
    'ink_impact_flash': {
        'description': 'Dual-layer manga impact frame: grayscale-preserving Channel Threshold base + localized horizontal fractal streak displacement (AE #11 native equivalent).',
        'params': {
            'clip': 'required local image or video path',
            'theme': 'optional contemporary theme token',
            'blend_original': '0..85 Channel Threshold blend with original % (default 38)',
            'threshold': '20..235 integer threshold level (default 127)',
            'extract_white': '8..220 Extract white point isolating black ink chunks (default 72)',
            'streak_px': '0..260 max horizontal displacement pixels at 1080p (default 76)',
            'impact_time': '0..duration seconds of peak impact streak (default duration*0.25)',
            'streak_band': 'center|upper|lower|full localized streak band (default center)',
            'invert_peak': 'bool add short peak impact inversion flash (max(2/fps, 0.06s), clamped to duration; default false)',
            'stripe_width': '200..3200 fractal stripe horizontal scale (default 920)',
            'stripe_height': '2..40 fractal stripe vertical thickness (default 7)',
        },
        'builder': _expand_ink_impact_flash,
    },
    'ribbed_glass_refraction': {
        'description': 'Fluted/reeded architectural glass slice refraction using CC Tiler sawtooth stripes + Card Wipe X-jitter + CC Blobbylize (AE #10 native equivalent).',
        'params': {
            'clip': 'required local image or video path',
            'theme': 'optional contemporary theme token',
            'flutes': '6..64 vertical glass flute count (default 16)',
            'softness': '1..40 CC Blobbylize softness (default 24)',
            'cut_away': '0..25 CC Blobbylize cutAway (default 0.2)',
            'jitter_amount': '0..8 horizontal Card Wipe strip jitter amplitude (default 0.85)',
            'jitter_speed': '0..10 horizontal strip jitter speed (default 1.6)',
            'sheen_opacity': '0..65 Overlay specular ridge opacity % (default 18)',
            'refraction_enabled': 'bool enable CC Blobbylize refraction (default true)',
        },
        'builder': _expand_ribbed_glass_refraction,
    },
    'cartoon_bar_wipe': {
        'description': 'Top-to-bottom single-column multi-bar cartoon Card Wipe transition driven by a vertical gradient, with flat fills, staggered color ribbons, and cut-point full coverage (AE #9 native equivalent).',
        'params': {
            'theme': 'optional contemporary theme token',
            'colors': '1..4 hex ribbon colors (default [#FFFFFF, #FF7373, #6D90EE])',
            'rows': '3..24 bar row count (default 7)',
            'stagger_frames': '1..10 frame stagger between color ribbons (default 3)',
            'stretch_x': '100..280 horizontal overscan % (default 106)',
            'peak_hold': '0..duration*0.45 full-opaque hold seconds at cut point',
        },
        'builder': _expand_cartoon_bar_wipe,
    },
    'cutout_jitter_outline': {
        'description': 'Stepped stop-motion sticker outline behind transparent cutout foreground using Simple Choker Matte + Extract + Cut Roughen Edges with Math.floor seed (AE #12 native equivalent).',
        'params': {
            'foreground': 'required local transparent RGBA cutout image or video path',
            'theme': 'optional contemporary theme token',
            'outline_color': 'hex sticker border color (default #FFFFFF)',
            'outline_px': '4..95 outline expansion px at 1080p, clamped to EC -100 limit (default 28)',
            'jitter_fps': '1..15 stepped edge jumps per second (default 5)',
            'roughen_border': '4..90 Cut Roughen Edges border (default 40)',
            'roughen_scale': '20..350 Cut Roughen Edges scale (default 115)',
            'edge_sharpness': '1..10 edge sharpness (default 10)',
            'shadow_offset': '0..48 optional drop silhouette offset px (default 0)',
        },
        'builder': _expand_cutout_jitter_outline,
    },
    'freeze_pose_trail': {
        'description': 'True time-frozen pose snapshot trail on moving RGBA foreground video via EC layer.freezeFrame, keeping each historical pose locked in place (AE #5 Particular approximation).',
        'params': {
            'foreground': 'required local transparent RGBA moving video path (ProRes 4444)',
            'theme': 'optional contemporary theme token',
            'snapshots': '2..12 frozen pose snapshots (default 6)',
            'start_time': '0..duration first snapshot time seconds',
            'end_time': 'start_time..duration last snapshot time seconds',
            'trail_opacity': '15..100 peak snapshot opacity % (default 84)',
            'fade_out': 'bool gently fade snapshots toward end (default true)',
            'tint_color': 'optional hex tint color (default None keeps original colors)',
            'live_hero': 'bool keep live moving foreground on top (default true)',
        },
        'builder': _expand_freeze_pose_trail,
    },
    'anime_flame': {
        'description': 'Procedural cel-shaded transparent anime flame with upward turbulent flow, flickering matte modulation, flowing displacement, 4 layered cel color passes, and restrained glow (AE #2 native equivalent).',
        'params': {
            'theme': 'optional contemporary theme token',
            'core_color': 'hex core flame color (default #0F7353)',
            'mid_color': 'hex staggered shadow pass color (default #525252)',
            'rim_color': 'hex outer bright rim color (default #FEC955)',
            'flow_speed': '0.3..3.0 upward flow multiplier (default 1.0)',
            'stagger_frames': '1..8 frame delay for mid pass (default 4)',
            'glow_intensity': '0..2.0 restrained native glow intensity (default 0.75)',
            'scale': '45..160 overall flame scale % (default 100)',
        },
        'builder': _expand_anime_flame,
    },
    'rgb_card_flip': {
        'description': 'Noise-driven Card Wipe 3D card-flip title with staggered Red/Green/Blue native layerStyles/stroke trails converging cleanly onto final text (AE #64 native equivalent).',
        'params': {
            'text': 'required front text string (<=24 chars)',
            'back_text': 'optional back text string revealed after flip (default same as text)',
            'theme': 'optional contemporary theme token',
            'front_colors': '2-color hex vertical gradient for front text (default [#F472B6, #FB7185])',
            'back_colors': '2-color hex vertical gradient for back text (default [#38BDF8, #14B8A6])',
            'rows': '4..30 card flip rows (default 6)',
            'columns': '6..44 card flip columns (default 10)',
            'stagger_frames': '1..8 frame stagger between RGB stroke trails (default 3)',
            'size': 'optional 24..380 font size px',
            'stroke_px': '1..12 RGB outline stroke width px at 1080p (default 3.5)',
        },
        'builder': _expand_rgb_card_flip,
    },
    'suspended_type_strings': {
        'description': 'Marionette suspended kinetic typography with fixed upper pins and synchronized EC Beam strings attached to elastic-dropping glyphs (AE #4 Plexus approximation).',
        'params': {
            'text': 'required 1..10 visible character string',
            'theme': 'optional contemporary theme token',
            'text_color': 'hex glyph color (default #F8FAFC)',
            'string_color': 'hex suspension string color (default #E2E8F0)',
            'string_thickness': '1..8 string thickness px at 1080p (default 2.8)',
            'drop_px': '60..460 vertical drop travel px at 1080p (default 230)',
            'swing_deg': '0..35 damped initial glyph tilt degrees (default 16)',
            'size': 'optional 24..280 glyph size px',
        },
        'builder': _expand_suspended_type_strings,
    },
    'pixel_type_converge': {
        'description': 'Diagonal feathered pixel-block text convergence driven by blocky RGB noise covered by a -48deg Linear Wipe into EC Card Dance + dual Glow (AE #7 Form approximation).',
        'params': {
            'text': 'required display text string (<=24 chars)',
            'theme': 'optional contemporary theme token',
            'text_color': 'hex text fill (default #F8FAFC)',
            'glow_color': 'hex secondary glow hue (default theme accent or #38BDF8)',
            'cols': '18..88 mosaic/card columns (default 56)',
            'rows': '10..48 mosaic/card rows (default 28)',
            'scatter_strength': '0.5..4.0 initial 3D scatter multiplier (default 1.8)',
            'wipe_angle': '-90..90 diagonal convergence front angle deg (default -48)',
            'size': 'optional 24..380 font size px',
        },
        'builder': _expand_pixel_type_converge,
    },
    'radial_speed_tunnel': {
        'description': 'Transparent radial tapered speed-line tunnel with staggered outward laser beams and evenly spaced glowing shockwave rings keeping center clear (AE #24 Particular approximation).',
        'params': {
            'theme': 'optional contemporary theme token',
            'line_color': 'hex primary speed-line color (default #8BCCFF)',
            'accent_color': 'hex secondary speed-line accent (default #FCE98C)',
            'ring_color': 'hex shockwave ring color (default #3EF190)',
            'rays': '12..36 radial tapered beams (default 24)',
            'shockwaves': '2..6 evenly spaced expanding shockwave rings (default 4)',
            'speed': '0.4..2.5 outward travel speed multiplier (default 1.0)',
            'center_clear_ratio': '0.12..0.38 clear transparent inner zone ratio (default 0.22)',
        },
        'builder': _expand_radial_speed_tunnel,
    },
    'twisted_ring_sculpture': {
        'description': 'True 3D nested twisted ring ribbon sculpture with linear shape-order progression and orbiting 35mm camera (AE #6 Element 3D approximation).',
        'params': {
            'theme': 'optional contemporary theme token',
            'outer_color': 'hex outer ribbon stroke color (default #F8FAFC)',
            'inner_color': 'hex inner counter-twisted accent color (default theme accent or #38BDF8)',
            'rings': '10..32 outer 3D ring count (default 20)',
            'twist_deg': '30..260 total linear twist degrees across rings (default 135)',
            'stroke_px': '1.5..8.0 ring stroke thickness px at 1080p (default 3.0)',
            'camera_orbit_deg': '0..45 camera orbit sweep degrees (default 22)',
        },
        'builder': _expand_twisted_ring_sculpture,
    },
}
