"""Declarative, resolution-adaptive EffectCraft motion-graphics recipe registry and compiler."""
import math
from pathlib import Path
import re

import ec_motion_recipes
import motion_curves
import runtime_core as core

VALID_TEXT_PRESETS = frozenset({
    'none',
    'typewriter',
    'fadeUpCharacters',
    'bounceInWords',
    'trackingIn',
    'scramble',
    'blurIn',
    'jitter',
    'dropInLines',
})
VALID_BLEND_MODES = frozenset({'Add', 'Screen', 'Overlay', 'Normal'})
# kinetic_text style -> default reveal seconds (reference AE projects: selector sweeps 0.18 / 0.63-1.74 s)
KINETIC_TEXT_STYLES = {
    'pop_bounce': 0.7, 'tracking_sweep': 0.7, 'random_pop': 1.2,
    'beat_wave': 0.35, 'flash_sweep': 0.18,
    'flicker_in': 1.2, 'flicker_out': 1.2,
}
_HEX_RE = re.compile(r'^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$')
RECIPE_PATH_PARAMS = {
    'whip_transition': ('clip_a', 'clip_b'),
    'velocity_cut': ('clip_a', 'clip_b'),
    'impact_punch': ('clip',),
    'parallax_3d_scene': ('background', 'foreground'),
    'hero_ring_cutout': ('foreground', 'background'),
    'portal_mirror_composite': ('background', 'foreground'),
    'ghost_clone_echo': ('foreground', 'background'),
    'match_cut_mask_wipe': ('clip_a', 'clip_b', 'wiper'),
    'subject_interleave_stage': ('foreground', 'background', 'headline_image'),
    'progressive_split_reveal': ('clip_1', 'clip_2', 'clip_3', 'clip_4'),
    'text_video_knockout': ('video',),
    **ec_motion_recipes.EC_MOTION_PATH_PARAMS,
}
# Keep motion-blur auto-enable scoped to original kinetic Hero recipes (do not blur crisp outline/freeze/displacement recipes).
HERO_MOTION_BLUR_RECIPES = frozenset({
    'whip_transition',
    'velocity_cut',
    'impact_punch',
    'parallax_3d_scene',
    'hero_ring_cutout',
    'portal_mirror_composite',
    'ghost_clone_echo',
    'match_cut_mask_wipe',
    'subject_interleave_stage',
    'progressive_split_reveal',
    'text_video_knockout',
    'kinetic_slam_cut',
})

STYLE_THEMES = {
    'editorial_scrapbook': {
        'accent_color': '#E6392A',
        'secondary_color': '#F59E0B',
        'frame_color': '#F4F0E8',
        'bg_color': '#141218',
        'font_role': 'sans',
    },
    'neon_cyber': {
        'accent_color': '#22D3EE',
        'secondary_color': '#D9FF00',
        'frame_color': '#F1F5F9',
        'bg_color': '#06080D',
        'font_role': 'display',
    },
    'cinema_clean': {
        'accent_color': '#E5A95C',
        'secondary_color': '#D97757',
        'frame_color': '#F4F1EA',
        'bg_color': '#0A0A0C',
        'font_role': 'serif',
    },
    'swiss_editorial': {
        'accent_color': '#E6392A',
        'secondary_color': '#121212',
        'frame_color': '#F4F0E8',
        'bg_color': '#F4F0E8',
        'font_role': 'serif',
    },
    'brutalist_kinetic': {
        'accent_color': '#D9FF00',
        'secondary_color': '#FF3B30',
        'frame_color': '#F5F5F0',
        'bg_color': '#080808',
        'font_role': 'display',
    },
    'film_noir_warm': {
        'accent_color': '#D98A4E',
        'secondary_color': '#B83227',
        'frame_color': '#EDE6D6',
        'bg_color': '#09090B',
        'font_role': 'serif',
    },
    'mixed_media_zine': {
        'accent_color': '#E53E30',
        'secondary_color': '#F7DF4C',
        'frame_color': '#F2E9D8',
        'bg_color': '#171614',
        'font_role': 'display',
    },
    'luxury_minimal': {
        'accent_color': '#C8B08A',
        'secondary_color': '#E8E4DC',
        'frame_color': '#F8F7F4',
        'bg_color': '#0C0C0E',
        'font_role': 'serif',
    },
}


def _check_media_path(value, label):
    if not isinstance(value, str) or not value.strip() or '://' in value or '\0' in value:
        raise ValueError(f'{label} must be a local media file path')
    resolved = Path(value).expanduser().resolve()
    if not resolved.is_file():
        raise ValueError(f'{label} media file does not exist: {resolved}')
    return str(resolved)


def _clamp_monotone_keys(keys, dur):
    """Clamp keyframe timestamps inside [0, dur] and keep strictly increasing order."""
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


def iter_recipe_media_paths(spec):
    """Yield raw local media paths referenced by a recipe-based overlay spec."""
    if not isinstance(spec, dict):
        return
    keys = RECIPE_PATH_PARAMS.get(spec.get('recipe'))
    params = spec.get('params')
    if not keys or not isinstance(params, dict):
        return
    for key in keys:
        val = params.get(key)
        if isinstance(val, str) and val.strip():
            yield val


def resolve_recipe_media_paths(spec, resolver):
    """Resolve media path params inside a recipe-based overlay spec using caller's resolver(raw, key)."""
    if not isinstance(spec, dict):
        return
    keys = RECIPE_PATH_PARAMS.get(spec.get('recipe'))
    params = spec.get('params')
    if not keys or not isinstance(params, dict):
        return
    for key in keys:
        if key in params and isinstance(params[key], str) and params[key].strip():
            params[key] = resolver(params[key], key)


def _check_hex(value, label, allow_alpha=False):
    if not isinstance(value, str) or not _HEX_RE.fullmatch(value):
        raise ValueError(f'{label} must be #RRGGBB' + (' or #RRGGBBAA' if allow_alpha else ''))
    return value[:7] if not allow_alpha else value


def _check_num(value, label, low, high):
    if type(value) not in (int, float) or float(value) != float(value) or float(value) in (float('inf'), float('-inf')):
        raise ValueError(f'{label} must be a finite number')
    val = float(value)
    if val < low or val > high:
        raise ValueError(f'{label} must be in [{low}, {high}]')
    return val


def _check_int(value, label, low, high):
    if type(value) is not int:
        raise ValueError(f'{label} must be an integer')
    if not (low <= value <= high):
        raise ValueError(f'{label} must be an integer in [{low}, {high}]')
    return value


def _resolve_theme_tokens(p):
    theme = p.get('theme')
    if theme is None:
        return None, {}
    name = _check_text(theme, 'params.theme', 32).lower()
    if name not in STYLE_THEMES:
        raise ValueError(f'params.theme must be one of {tuple(STYLE_THEMES)}')
    p['theme'] = name
    return name, STYLE_THEMES[name]


def _check_bool(value, label):
    if type(value) is not bool:
        raise ValueError(f'{label} must be boolean')
    return value


def _check_text(value, label, max_len=200, *, allow_empty=False):
    if not isinstance(value, str) or '\0' in value or len(value) > max_len:
        raise ValueError(f'{label} must be text (<= {max_len} chars)')
    if not allow_empty and not value.strip():
        raise ValueError(f'{label} must be non-empty text')
    return value


def _check_highlights(spans, text, label):
    if not isinstance(spans, list):
        raise ValueError(f'{label} must be an array')
    norm = []
    for idx, sp in enumerate(spans):
        if not isinstance(sp, dict):
            raise ValueError(f'{label}[{idx}] must be an object')
        unknown = set(sp) - {'start', 'end', 'color'}
        if unknown:
            raise ValueError(f'{label}[{idx}] unsupported keys: {", ".join(sorted(unknown))}')
        for req in ('start', 'end', 'color'):
            if req not in sp:
                raise ValueError(f'{label}[{idx}] missing required key: {req}')
        st, en = sp['start'], sp['end']
        if type(st) is not int or type(en) is not int or not (0 <= st < en <= len(text)):
            raise ValueError(f'{label}[{idx}] requires integer 0 <= start < end <= {len(text)}')
        col = _check_hex(sp['color'], f'{label}[{idx}].color')
        norm.append({'start': st, 'end': en, 'color': col})
    norm.sort(key=lambda item: item['start'])
    for a, b in zip(norm, norm[1:]):
        if a['end'] > b['start']:
            raise ValueError(f'{label} highlight spans must not overlap')
    return norm


def _text_visual_units(text):
    """Estimate normalized width units so Chinese fullwidth and Latin glyphs size cards cleanly."""
    total = 0.0
    for ch in text:
        total += 1.0 if ord(ch) > 127 else 0.58
    return max(2.0, total)


def _hex_to_rgb01(value):
    return [round(int(value[i:i + 2], 16) / 255.0, 4) for i in (1, 3, 5)]


def _lerp_hex(hex_a, hex_b, t):
    u = max(0.0, min(1.0, float(t)))
    cols = []
    for i in (1, 3, 5):
        va = int(hex_a[i:i + 2], 16)
        vb = int(hex_b[i:i + 2], 16)
        cols.append(round(va + (vb - va) * u))
    return f'#{cols[0]:02X}{cols[1]:02X}{cols[2]:02X}'


def _fade_out_keys(duration, end_fade, *, start_op=100.0):
    t_out_start = round(max(0.0, duration - end_fade), 4)
    return [{'time': t_out_start, 'value': start_op}, {'time': round(duration, 4), 'value': 0.0}]


def _validate_params(recipe_name, raw_params, duration, *, fps=30.0):
    if recipe_name in ec_motion_recipes.EC_MOTION_RECIPES:
        return ec_motion_recipes.validate_ec_motion_params(
            recipe_name, raw_params, duration, fps=fps, style_themes=STYLE_THEMES
        )
    if raw_params is None:
        raw_params = {}
    if not isinstance(raw_params, dict):
        raise ValueError(f'overlay recipe {recipe_name} params must be an object')
    meta = RECIPES[recipe_name]
    allowed = set(meta['params'])
    unknown = set(raw_params) - allowed
    if unknown:
        raise ValueError(f'overlay recipe {recipe_name} unsupported params: {", ".join(sorted(unknown))}')

    p = dict(raw_params)
    _, tkn = _resolve_theme_tokens(p) if 'theme' in allowed else (None, {})
    p['_font_role'] = tkn.get('font_role')
    if recipe_name == 'title_card':
        if 'title' not in p:
            raise ValueError('overlay recipe title_card requires params.title')
        p['title'] = _check_text(p['title'], 'params.title', 200)
        if 'subtitle' in p and p['subtitle'] is not None:
            p['subtitle'] = _check_text(p['subtitle'], 'params.subtitle', 240, allow_empty=True)
        else:
            p['subtitle'] = ''
        p['highlights'] = _check_highlights(p.get('highlights', []), p['title'], 'params.highlights') if 'highlights' in p else []
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('bg_color', '#0A0A0C')), 'params.bg_color')
        p['bg_opacity'] = _check_num(p.get('bg_opacity', 82.0), 'params.bg_opacity', 0.0, 100.0)
        p['stroke_color'] = _check_hex(p.get('stroke_color', '#0A0A0C'), 'params.stroke_color')
        p['glow'] = _check_bool(p.get('glow', False), 'params.glow')
        tp = p.get('text_preset', 'fadeUpCharacters')
        if tp not in VALID_TEXT_PRESETS:
            raise ValueError(f'params.text_preset must be one of {sorted(VALID_TEXT_PRESETS)}')
        p['text_preset'] = tp
        p['position_y'] = _check_num(p.get('position_y', 0.5), 'params.position_y', 0.1, 0.9)
    elif recipe_name == 'lower_third':
        if 'title' not in p:
            raise ValueError('overlay recipe lower_third requires params.title')
        p['title'] = _check_text(p['title'], 'params.title', 120)
        if 'subtitle' in p and p['subtitle'] is not None:
            p['subtitle'] = _check_text(p['subtitle'], 'params.subtitle', 180, allow_empty=True)
        else:
            p['subtitle'] = ''
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('bg_color', '#0A0A0C')), 'params.bg_color')
        p['bg_opacity'] = _check_num(p.get('bg_opacity', 84.0), 'params.bg_opacity', 0.0, 100.0)
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        align = p.get('align', 'left')
        if align not in ('left', 'right'):
            raise ValueError('params.align must be left or right')
        p['align'] = align
        p['position_y'] = _check_num(p.get('position_y', 0.83), 'params.position_y', 0.15, 0.92)
    elif recipe_name == 'keyword_callout':
        if 'text' not in p:
            raise ValueError('overlay recipe keyword_callout requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 160)
        p['highlights'] = _check_highlights(p.get('highlights', []), p['text'], 'params.highlights') if 'highlights' in p else []
        p['color'] = _check_hex(p.get('color', '#F4F1EA'), 'params.color')
        p['stroke_color'] = _check_hex(p.get('stroke_color', '#0A0A0C'), 'params.stroke_color')
        p['stroke_width'] = _check_num(p.get('stroke_width', 3.0), 'params.stroke_width', 0.0, 24.0)
        if 'size' in p:
            p['size'] = _check_num(p['size'], 'params.size', 16.0, 300.0)
        p['glow'] = _check_bool(p.get('glow', False), 'params.glow')
        tp = p.get('text_preset', 'bounceInWords')
        if tp not in VALID_TEXT_PRESETS:
            raise ValueError(f'params.text_preset must be one of {sorted(VALID_TEXT_PRESETS)}')
        p['text_preset'] = tp
        p['position_y'] = _check_num(p.get('position_y', 0.72), 'params.position_y', 0.1, 0.9)
    elif recipe_name == 'kinetic_text':
        if 'text' not in p:
            raise ValueError('overlay recipe kinetic_text requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 120)
        style = p.get('style', 'pop_bounce')
        if style not in KINETIC_TEXT_STYLES:
            raise ValueError(f'params.style must be one of {sorted(KINETIC_TEXT_STYLES)}')
        p['style'] = style
        p['color'] = _check_hex(p.get('color', '#F4F1EA'), 'params.color')
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['stroke_color'] = _check_hex(p.get('stroke_color', '#0A0A0C'), 'params.stroke_color')
        p['stroke_width'] = _check_num(p.get('stroke_width', 3.0), 'params.stroke_width', 0.0, 24.0)
        p['size'] = _check_num(p['size'], 'params.size', 16.0, 300.0) if 'size' in p else None
        p['position_y'] = _check_num(p.get('position_y', 0.5), 'params.position_y', 0.1, 0.9)
        p['start'] = _check_num(p.get('start', 0.0), 'params.start', 0.0, duration)
        p['reveal'] = _check_num(p.get('reveal', KINETIC_TEXT_STYLES[style]), 'params.reveal', 0.05, 10.0)
        p['by_words'] = _check_bool(p.get('by_words', False), 'params.by_words')
        p['seed'] = _check_int(p.get('seed', 7), 'params.seed', 0, 10000)
        p['tracking'] = _check_num(p.get('tracking', -36.0), 'params.tracking', -300.0, 300.0)
        p['fade_out'] = _check_num(p.get('fade_out', 0.0), 'params.fade_out', 0.0, min(3.0, duration))
        p['seed_sweep'] = _check_int(p.get('seed_sweep', 500), 'params.seed_sweep', 50, 2000)
        beats = p.get('beats', [p['start']])
        if not isinstance(beats, list) or not 1 <= len(beats) <= 64:
            raise ValueError('params.beats must be an array of 1..64 local times')
        beats = [_check_num(b, f'params.beats[{i}]', 0.0, duration) for i, b in enumerate(beats)]
        if any(b2 - b1 < 0.02 for b1, b2 in zip(beats, beats[1:])):
            raise ValueError('params.beats must be strictly increasing (>= 0.02s apart)')
        p['beats'] = beats
    elif recipe_name == 'line_draw':
        pts = p.get('points', [[0.15, 0.8], [0.5, 0.72], [0.85, 0.8]])
        if not isinstance(pts, list) or not 2 <= len(pts) <= 32:
            raise ValueError('params.points must be an array of 2..32 [x, y] pairs (0..1 of the frame)')
        clean = []
        for i, pt in enumerate(pts):
            if not isinstance(pt, list) or len(pt) != 2:
                raise ValueError(f'params.points[{i}] must be [x, y]')
            clean.append([_check_num(pt[0], f'params.points[{i}][0]', -0.2, 1.2), _check_num(pt[1], f'params.points[{i}][1]', -0.2, 1.2)])
        p['points'] = clean
        p['color'] = _check_hex(p.get('color', '#FFFFFF'), 'params.color')
        p['width'] = _check_num(p.get('width', 10.0), 'params.width', 1.0, 80.0)
        p['start'] = _check_num(p.get('start', 0.0), 'params.start', 0.0, duration)
        p['draw'] = _check_num(p.get('draw', 0.47), 'params.draw', 0.04, 10.0)
        p['closed'] = _check_bool(p.get('closed', False), 'params.closed')
        p['erase'] = _check_num(p.get('erase', 0.0), 'params.erase', 0.0, duration)
        easing = p.get('easing', 'easeOut')
        if easing not in ('easeOut', 'linear', 'smoothstep', 'easeIn'):
            raise ValueError('params.easing must be easeOut, easeIn, smoothstep or linear')
        p['easing'] = easing
    elif recipe_name == 'beat_flash':
        p['color'] = _check_hex(p.get('color', '#FFFFFF'), 'params.color')
        default_peak = round(duration * 0.35, 3)
        p['peak_time'] = _check_num(p.get('peak_time', default_peak), 'params.peak_time', 0.0, duration)
        p['peak_opacity'] = _check_num(p.get('peak_opacity', 85.0), 'params.peak_opacity', 1.0, 100.0)
        bm = p.get('blend_mode', 'Add')
        if bm not in VALID_BLEND_MODES:
            raise ValueError(f'params.blend_mode must be one of {sorted(VALID_BLEND_MODES)}')
        p['blend_mode'] = bm
        p['glow'] = _check_bool(p.get('glow', True), 'params.glow')
    elif recipe_name == 'cinematic_bars':
        p['bar_ratio'] = _check_num(p.get('bar_ratio', 0.11), 'params.bar_ratio', 0.02, 0.30)
        p['color'] = _check_hex(p.get('color', '#000000'), 'params.color')
        default_in = min(0.4, round(duration * 0.25, 3))
        p['animate_in'] = _check_num(p.get('animate_in', default_in), 'params.animate_in', 0.0, duration)
        p['animate_out'] = _check_num(p.get('animate_out', 0.0), 'params.animate_out', 0.0, duration)
    elif recipe_name == 'progress_banner':
        if 'label' in p and p['label'] is not None:
            p['label'] = _check_text(p['label'], 'params.label', 120, allow_empty=True)
        else:
            p['label'] = ''
        p['progress_start'] = _check_num(p.get('progress_start', 0.0), 'params.progress_start', 0.0, 1.0)
        p['progress_end'] = _check_num(p.get('progress_end', 1.0), 'params.progress_end', 0.0, 1.0)
        p['bar_color'] = _check_hex(p.get('bar_color', tkn.get('accent_color', '#E5A95C')), 'params.bar_color')
        p['track_color'] = _check_hex(p.get('track_color', '#1C1C22'), 'params.track_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        pos = p.get('position', 'bottom')
        if pos not in ('top', 'bottom'):
            raise ValueError('params.position must be top or bottom')
        p['position'] = pos
    elif recipe_name == 'chapter_opener':
        if 'title' not in p:
            raise ValueError('overlay recipe chapter_opener requires params.title')
        p['title'] = _check_text(p['title'], 'params.title', 120)
        p['badge'] = _check_text(p['badge'], 'params.badge', 24) if p.get('badge') is not None else '01'
        p['subtitle'] = _check_text(p['subtitle'], 'params.subtitle', 200, allow_empty=True) if p.get('subtitle') is not None else ''
        p['highlights'] = _check_highlights(p.get('highlights', []), p['title'], 'params.highlights') if 'highlights' in p else []
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('bg_color', '#0A0A0C')), 'params.bg_color')
        p['bg_opacity'] = _check_num(p.get('bg_opacity', 78.0), 'params.bg_opacity', 0.0, 100.0)
        cs = p.get('card_style', 'card')
        if cs not in ('card', 'minimal'):
            raise ValueError('params.card_style must be card or minimal')
        p['card_style'] = cs
        p['glow'] = _check_bool(p.get('glow', False), 'params.glow')
        tp = p.get('text_preset', 'fadeUpCharacters')
        if tp not in VALID_TEXT_PRESETS:
            raise ValueError(f'params.text_preset must be one of {sorted(VALID_TEXT_PRESETS)}')
        p['text_preset'] = tp
        p['position_y'] = _check_num(p.get('position_y', 0.5), 'params.position_y', 0.15, 0.85)
    elif recipe_name == 'pip_card':
        p['title'] = _check_text(p['title'], 'params.title', 80, allow_empty=True) if p.get('title') is not None else ''
        corner = p.get('corner', 'bottom_right')
        if corner not in ('top_left', 'top_right', 'bottom_left', 'bottom_right'):
            raise ValueError('params.corner must be top_left, top_right, bottom_left, or bottom_right')
        p['corner'] = corner
        p['width_ratio'] = _check_num(p.get('width_ratio', 0.32), 'params.width_ratio', 0.18, 0.65)
        p['aspect'] = _check_num(p.get('aspect', 1.7778), 'params.aspect', 0.4, 2.5)
        p['border_color'] = _check_hex(p.get('border_color', tkn.get('accent_color', '#E5A95C')), 'params.border_color')
        p['border_width'] = _check_num(p.get('border_width', 3.0), 'params.border_width', 1.0, 24.0)
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('bg_color', '#0A0A0C')), 'params.bg_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        p['glow'] = _check_bool(p.get('glow', False), 'params.glow')
    elif recipe_name == 'split_screen_frame':
        layout = p.get('layout', 'vertical_2')
        if layout not in ('vertical_2', 'horizontal_2', 'vertical_3'):
            raise ValueError('params.layout must be vertical_2, horizontal_2, or vertical_3')
        p['layout'] = layout
        p['divider_color'] = _check_hex(p.get('divider_color', '#F4F1EA'), 'params.divider_color')
        p['divider_width'] = _check_num(p.get('divider_width', 6.0), 'params.divider_width', 2.0, 32.0)
        expected_panels = 3 if layout == 'vertical_3' else 2
        if 'labels' in p and p['labels'] is not None:
            raw_labels = p['labels']
            if not isinstance(raw_labels, list) or len(raw_labels) != expected_panels:
                raise ValueError(f'params.labels for {layout} must be an array of {expected_panels} strings')
            p['labels'] = [_check_text(item, f'params.labels[{i}]', 40) for i, item in enumerate(raw_labels)]
        else:
            p['labels'] = []
        p['badge_color'] = _check_hex(p.get('badge_color', tkn.get('bg_color', '#0A0A0C')), 'params.badge_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        p['animate_in'] = _check_num(p.get('animate_in', min(0.35, round(duration * 0.25, 3))), 'params.animate_in', 0.0, duration)
    elif recipe_name == 'wipe_transition':
        direction = p.get('direction', 'left')
        if direction not in ('left', 'right', 'up', 'down'):
            raise ValueError('params.direction must be left, right, up, or down')
        p['direction'] = direction
        p['color'] = _check_hex(p.get('color', tkn.get('bg_color', '#0A0A0C')), 'params.color')
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['angle_offset'] = _check_num(p.get('angle_offset', 12.0), 'params.angle_offset', -35.0, 35.0)
        p['feather'] = _check_num(p.get('feather', 16.0), 'params.feather', 0.0, 100.0)
        p['peak_hold'] = _check_num(p.get('peak_hold', 0.12), 'params.peak_hold', 0.0, 0.5)
    elif recipe_name == 'whip_transition':
        for key in ('clip_a', 'clip_b'):
            if key not in p:
                raise ValueError(f'overlay recipe whip_transition requires params.{key}')
            p[key] = _check_media_path(p[key], f'params.{key}')
        direction = p.get('direction', 'left')
        if direction not in ('left', 'right', 'up', 'down'):
            raise ValueError('params.direction must be left, right, up, or down')
        p['direction'] = direction
        p['cut_ratio'] = _check_num(p.get('cut_ratio', 0.35), 'params.cut_ratio', 0.15, 0.85)
        p['scale_kick'] = _check_num(p.get('scale_kick', 118.0), 'params.scale_kick', 100.0, 160.0)
        p['blur_length'] = _check_num(p.get('blur_length', 90.0), 'params.blur_length', 0.0, 200.0)
        p['optics_fov'] = _check_num(p.get('optics_fov', 54.0), 'params.optics_fov', 0.0, 120.0)
        p['chromatic'] = _check_num(p.get('chromatic', 22.0), 'params.chromatic', 0.0, 60.0)
        p['glow'] = _check_bool(p.get('glow', True), 'params.glow')
    elif recipe_name == 'velocity_cut':
        for key in ('clip_a', 'clip_b'):
            if key not in p:
                raise ValueError(f'overlay recipe velocity_cut requires params.{key}')
            p[key] = _check_media_path(p[key], f'params.{key}')
        mode = p.get('mode', 'zoom_in')
        valid_modes = ('zoom_in', 'zoom_out', 'slide_left', 'slide_right', 'slide_up', 'slide_down', 'spin_cw', 'spin_ccw')
        if mode not in valid_modes:
            raise ValueError(f'params.mode must be one of {valid_modes}')
        p['mode'] = mode
        p['cut_ratio'] = _check_num(p.get('cut_ratio', 0.48), 'params.cut_ratio', 0.2, 0.8)
        v_curve = p.get('velocity_curve', 'expo')
        if v_curve not in ('expo', 'snap', 'overshoot'):
            raise ValueError('params.velocity_curve must be expo, snap, or overshoot')
        p['velocity_curve'] = v_curve
        p['strength'] = _check_num(p.get('strength', 1.0), 'params.strength', 0.3, 2.0)
        p['drift_scale'] = _check_num(p.get('drift_scale', 0.05), 'params.drift_scale', 0.0, 0.15)
        p['blur_strength'] = _check_num(p.get('blur_strength', 48.0), 'params.blur_strength', 0.0, 120.0)
        p['optics_fov'] = _check_num(p.get('optics_fov', 52.0), 'params.optics_fov', 0.0, 95.0)
        p['chromatic'] = _check_num(p.get('chromatic', 9.0), 'params.chromatic', 0.0, 28.0)
        p['glow'] = _check_bool(p.get('glow', False), 'params.glow')
        p['time_ramp_boost'] = _check_num(p.get('time_ramp_boost', 1.0), 'params.time_ramp_boost', 1.0, 4.0)
        p['settle_to_100'] = _check_bool(p.get('settle_to_100', False), 'params.settle_to_100')
    elif recipe_name == 'impact_punch':
        if 'clip' not in p:
            raise ValueError('overlay recipe impact_punch requires params.clip')
        p['clip'] = _check_media_path(p['clip'], 'params.clip')
        p['peak_time'] = _check_num(p.get('peak_time', 0.0), 'params.peak_time', 0.0, duration)
        p['scale_kick'] = _check_num(p.get('scale_kick', 136.0), 'params.scale_kick', 100.0, 180.0)
        p['shake_px'] = _check_num(p.get('shake_px', 18.0), 'params.shake_px', 0.0, 80.0)
        p['optics_fov'] = _check_num(p.get('optics_fov', 58.0), 'params.optics_fov', 0.0, 120.0)
        p['radial_blur'] = _check_num(p.get('radial_blur', 18.0), 'params.radial_blur', 0.0, 60.0)
        p['chromatic'] = _check_num(p.get('chromatic', 24.0), 'params.chromatic', 0.0, 60.0)
        p['grain'] = _check_num(p.get('grain', 0.30), 'params.grain', 0.0, 2.0)
        p['glow'] = _check_num(p.get('glow', 0.35), 'params.glow', 0.0, 2.0)
        if 'time_remap_keys' in p and p['time_remap_keys'] is not None:
            raw_rk = p['time_remap_keys']
            if not isinstance(raw_rk, list) or len(raw_rk) < 2:
                raise ValueError('params.time_remap_keys must be an array of at least 2 {time, value} objects')
            norm_rk = []
            prev_t, prev_v = -1.0, -1.0
            for idx, item in enumerate(raw_rk):
                if not isinstance(item, dict) or 'time' not in item or 'value' not in item:
                    raise ValueError(f'params.time_remap_keys[{idx}] requires time and value')
                kt = _check_num(item['time'], f'params.time_remap_keys[{idx}].time', 0.0, duration)
                kv = _check_num(item['value'], f'params.time_remap_keys[{idx}].value', 0.0, 3600.0)
                if kt <= prev_t:
                    raise ValueError('params.time_remap_keys timestamps must strictly increase')
                if kv < prev_v:
                    raise ValueError('params.time_remap_keys source time values must be non-decreasing')
                prev_t, prev_v = kt, kv
                norm_rk.append({'time': kt, 'value': kv})
            p['time_remap_keys'] = norm_rk
        else:
            p['time_remap_keys'] = []
    elif recipe_name == 'parallax_3d_scene':
        for key in ('background', 'foreground'):
            if key not in p:
                raise ValueError(f'overlay recipe parallax_3d_scene requires params.{key}')
            p[key] = _check_media_path(p[key], f'params.{key}')
        p['title'] = _check_text(p['title'], 'params.title', 120, allow_empty=True) if p.get('title') is not None else ''
        p['subtitle'] = _check_text(p['subtitle'], 'params.subtitle', 160, allow_empty=True) if p.get('subtitle') is not None else ''
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['secondary_color'] = _check_hex(p.get('secondary_color', tkn.get('secondary_color', '#D97757')), 'params.secondary_color')
        p['bg_exposure'] = _check_num(p.get('bg_exposure', -0.5), 'params.bg_exposure', -3.0, 3.0)
        p['camera_pan_x'] = _check_num(p.get('camera_pan_x', 90.0), 'params.camera_pan_x', -400.0, 400.0)
        p['camera_zoom_delta'] = _check_num(p.get('camera_zoom_delta', 90.0), 'params.camera_zoom_delta', -400.0, 400.0)
        p['clones'] = _check_bool(p.get('clones', False), 'params.clones')
        p['orbit_rings'] = _check_bool(p.get('orbit_rings', False), 'params.orbit_rings')
    elif recipe_name == 'hero_ring_cutout':
        _, tkn = _resolve_theme_tokens(p)
        if 'foreground' not in p or p['foreground'] is None:
            raise ValueError('overlay recipe hero_ring_cutout requires params.foreground')
        p['foreground'] = _check_media_path(p['foreground'], 'params.foreground')
        if p.get('background') is not None and str(p['background']).strip():
            p['background'] = _check_media_path(p['background'], 'params.background')
        else:
            p['background'] = None
        p['title'] = _check_text(p['title'], 'params.title', 80, allow_empty=True) if p.get('title') is not None else ''
        p['subtitle'] = _check_text(p['subtitle'], 'params.subtitle', 120, allow_empty=True) if p.get('subtitle') is not None else ''
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['secondary_color'] = _check_hex(p.get('secondary_color', tkn.get('secondary_color', '#D97757')), 'params.secondary_color')
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('bg_color', '#0A0A0C')), 'params.bg_color')
        p['ring_count'] = _check_int(p.get('ring_count', 2), 'params.ring_count', 1, 3)
        p['ring_speed'] = _check_num(p.get('ring_speed', 48.0), 'params.ring_speed', -360.0, 360.0)
        p['focus_pull_s'] = _check_num(p.get('focus_pull_s', min(0.35, duration)), 'params.focus_pull_s', 0.0, min(2.0, duration))
        p['focus_pull_blur'] = _check_num(p.get('focus_pull_blur', 18.0), 'params.focus_pull_blur', 0.0, 60.0)
        p['fg_scale'] = _check_num(p.get('fg_scale', 100.0), 'params.fg_scale', 50.0, 160.0)
        p['fg_offset_x'] = _check_num(p.get('fg_offset_x', 0.0), 'params.fg_offset_x', -0.4, 0.4)
        p['fg_offset_y'] = _check_num(p.get('fg_offset_y', 0.0), 'params.fg_offset_y', -0.4, 0.4)
        p['glow'] = _check_bool(p.get('glow', True), 'params.glow')
    elif recipe_name == 'editorial_card':
        _, tkn = _resolve_theme_tokens(p)
        p['panels'] = _check_int(p.get('panels', 3), 'params.panels', 1, 3)
        if 'labels' in p and p['labels'] is not None:
            raw_labels = p['labels']
            if not isinstance(raw_labels, list) or len(raw_labels) != p['panels']:
                raise ValueError(f'params.labels must be an array of {p["panels"]} strings')
            p['labels'] = [_check_text(item, f'params.labels[{i}]', 40) for i, item in enumerate(raw_labels)]
        else:
            p['labels'] = []
        p['header'] = _check_text(p['header'], 'params.header', 80, allow_empty=True) if p.get('header') is not None else ''
        p['border_color'] = _check_hex(p.get('border_color', tkn.get('frame_color', '#F4F1EA')), 'params.border_color')
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['badge_bg'] = _check_hex(p.get('badge_bg', tkn.get('bg_color', '#0A0A0C')), 'params.badge_bg')
        p['border_width'] = _check_num(p.get('border_width', 6.0), 'params.border_width', 2.0, 20.0)
        p['gap_px'] = _check_num(p.get('gap_px', 24.0), 'params.gap_px', 8.0, 80.0)
        p['margin_ratio'] = _check_num(p.get('margin_ratio', 0.08), 'params.margin_ratio', 0.04, 0.20)
        p['animate_in'] = _check_num(p.get('animate_in', min(0.28, round(duration * 0.25, 3))), 'params.animate_in', 0.05, min(1.5, duration))
        p['glow'] = _check_bool(p.get('glow', False), 'params.glow')
    elif recipe_name == 'frosted_glass_tag':
        p['title'] = _check_text(p.get('title'), 'params.title', 80)
        p['kicker'] = _check_text(p['kicker'], 'params.kicker', 60, allow_empty=True) if p.get('kicker') is not None else ''
        p['swatch_color'] = _check_hex(p.get('swatch_color', '#6082A8'), 'params.swatch_color')
        theme_mode = str(p.get('theme_mode', 'light'))
        if theme_mode not in ('light', 'dark'):
            raise ValueError("params.theme_mode must be 'light' or 'dark'")
        p['theme_mode'] = theme_mode
        corner = str(p.get('corner', 'top_left'))
        if corner not in ('top_left', 'top_right', 'bottom_left', 'bottom_right', 'custom'):
            raise ValueError("params.corner must be top_left, top_right, bottom_left, bottom_right, or custom")
        p['corner'] = corner
        if 'position' in p and p['position'] is not None:
            pos = p['position']
            if not isinstance(pos, list) or len(pos) != 2:
                raise ValueError('params.position must be [nx, ny]')
            p['position'] = [
                _check_num(pos[0], 'params.position[0]', 0.08, 0.92),
                _check_num(pos[1], 'params.position[1]', 0.08, 0.92),
            ]
        elif corner == 'custom':
            raise ValueError("params.position is required when params.corner == 'custom'")
        else:
            p['position'] = None
        p['tilt_deg'] = _check_num(p.get('tilt_deg', -1.8), 'params.tilt_deg', -12.0, 12.0)
        p['animate_in'] = _check_num(p.get('animate_in', min(0.26, round(duration * 0.25, 3))), 'params.animate_in', 0.0, min(1.5, duration))
        p['animate_out'] = _check_num(p.get('animate_out', min(0.18, round(duration * 0.20, 3))), 'params.animate_out', 0.0, min(1.5, duration))
    elif recipe_name == 'portal_mirror_composite':
        for key in ('background', 'foreground'):
            if key not in p or p[key] is None:
                raise ValueError(f'overlay recipe portal_mirror_composite requires params.{key}')
            p[key] = _check_media_path(p[key], f'params.{key}')
        default_quad = [[0.22, 0.10], [0.78, 0.10], [0.78, 0.90], [0.22, 0.90]]
        raw_quad = p.get('portal_quad', default_quad)
        if not isinstance(raw_quad, list) or len(raw_quad) < 3 or len(raw_quad) > 12:
            raise ValueError('params.portal_quad must be an array of 3..12 [nx, ny] points in [0, 1]')
        norm_quad = []
        for idx, pt in enumerate(raw_quad):
            if not isinstance(pt, list) or len(pt) != 2:
                raise ValueError(f'params.portal_quad[{idx}] must be [nx, ny]')
            norm_quad.append([
                _check_num(pt[0], f'params.portal_quad[{idx}][0]', 0.0, 1.0),
                _check_num(pt[1], f'params.portal_quad[{idx}][1]', 0.0, 1.0),
            ])
        p['portal_quad'] = norm_quad
        mode = str(p.get('mode', 'enter'))
        if mode not in ('enter', 'exit'):
            raise ValueError("params.mode must be 'enter' or 'exit'")
        p['mode'] = mode
        c_start = _check_num(p.get('cross_start', round(duration * 0.25, 4)), 'params.cross_start', 0.0, duration)
        c_end = _check_num(p.get('cross_end', round(duration * 0.75, 4)), 'params.cross_end', c_start, duration)
        if duration >= 0.1 and c_end <= c_start + 0.02:
            raise ValueError('params.cross_end must exceed params.cross_start by at least 0.02s')
        p['cross_start'] = c_start
        p['cross_end'] = c_end
        p['feather_px'] = _check_num(p.get('feather_px', 14.0), 'params.feather_px', 0.0, 60.0)
        p['glass_tint'] = _check_hex(p.get('glass_tint', '#B8D6E8'), 'params.glass_tint')
        p['glass_tint_amount'] = _check_num(p.get('glass_tint_amount', 22.0), 'params.glass_tint_amount', 0.0, 100.0)
        p['glass_blur'] = _check_num(p.get('glass_blur', 2.5), 'params.glass_blur', 0.0, 30.0)
        p['reflection'] = _check_bool(p.get('reflection', True), 'params.reflection')
        p['sheen'] = _check_bool(p.get('sheen', True), 'params.sheen')
    elif recipe_name == 'ghost_clone_echo':
        if 'foreground' not in p or p['foreground'] is None:
            raise ValueError('overlay recipe ghost_clone_echo requires params.foreground')
        p['foreground'] = _check_media_path(p['foreground'], 'params.foreground')
        if p.get('background') is not None and str(p['background']).strip():
            p['background'] = _check_media_path(p['background'], 'params.background')
        else:
            p['background'] = None
        p['clones'] = _check_int(p.get('clones', 4), 'params.clones', 2, 6)
        p['step_delay'] = _check_num(p.get('step_delay', 0.06), 'params.step_delay', 0.02, 0.30)
        p['spread_x'] = _check_num(p.get('spread_x', 28.0), 'params.spread_x', -220.0, 220.0)
        p['spread_y'] = _check_num(p.get('spread_y', 0.0), 'params.spread_y', -160.0, 160.0)
        p['scale_step'] = _check_num(p.get('scale_step', -3.0), 'params.scale_step', -12.0, 12.0)
        p['tint_color'] = _check_hex(p.get('tint_color', tkn.get('accent_color', '#E5A95C')), 'params.tint_color')
        p['secondary_color'] = _check_hex(p.get('secondary_color', tkn.get('secondary_color', '#E6392A')), 'params.secondary_color')
        bm = p.get('blend_mode', 'Screen')
        if bm not in ('Screen', 'Add', 'Normal'):
            raise ValueError("params.blend_mode must be 'Screen', 'Add', or 'Normal'")
        p['blend_mode'] = bm
        p['peak_opacity'] = _check_num(p.get('peak_opacity', 64.0), 'params.peak_opacity', 15.0, 95.0)
        p['glow'] = _check_bool(p.get('glow', True), 'params.glow')
    elif recipe_name == 'match_cut_mask_wipe':
        for key in ('clip_a', 'clip_b'):
            if key not in p or p[key] is None:
                raise ValueError(f'overlay recipe match_cut_mask_wipe requires params.{key}')
            p[key] = _check_media_path(p[key], f'params.{key}')
        if p.get('wiper') is not None and str(p['wiper']).strip():
            p['wiper'] = _check_media_path(p['wiper'], 'params.wiper')
        else:
            p['wiper'] = None
        direction = str(p.get('direction', 'left_to_right'))
        if direction not in ('left_to_right', 'right_to_left', 'bottom_to_top', 'top_to_bottom'):
            raise ValueError('params.direction must be left_to_right, right_to_left, bottom_to_top, or top_to_bottom')
        p['direction'] = direction
        p['angle_deg'] = _check_num(p.get('angle_deg', 12.0), 'params.angle_deg', -45.0, 45.0)
        p['feather_px'] = _check_num(p.get('feather_px', 28.0), 'params.feather_px', 2.0, 120.0)
        p['edge_glow_color'] = _check_hex(p.get('edge_glow_color', '#FFFFFF'), 'params.edge_glow_color')
        p['edge_glow_opacity'] = _check_num(p.get('edge_glow_opacity', 22.0), 'params.edge_glow_opacity', 0.0, 80.0)
        p['zoom_bridge'] = _check_num(p.get('zoom_bridge', 4.5), 'params.zoom_bridge', 0.0, 18.0)
    elif recipe_name == 'zone_matte_motion':
        if 'text' not in p:
            raise ValueError('overlay recipe zone_matte_motion requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 40)
        p['base_color'] = _check_hex(p.get('base_color', '#EF4444'), 'params.base_color')
        p['zone1_color'] = _check_hex(p.get('zone1_color', '#22C55E'), 'params.zone1_color')
        p['zone2_color'] = _check_hex(p.get('zone2_color', '#FFFFFF'), 'params.zone2_color')
        bs = str(p.get('backdrop_style', 'diamond_stripe'))
        if bs not in ('diamond_stripe', 'vertical_bars', 'diagonal_band'):
            raise ValueError('params.backdrop_style must be diamond_stripe, vertical_bars, or diagonal_band')
        p['backdrop_style'] = bs
        p['zone1_bg'] = _check_hex(p.get('zone1_bg', '#FFFFFF'), 'params.zone1_bg')
        p['zone2_bg'] = _check_hex(p.get('zone2_bg', '#FEF08A'), 'params.zone2_bg')
        md = str(p.get('motion_direction', 'left_to_right'))
        if md not in ('left_to_right', 'right_to_left', 'bottom_to_top'):
            raise ValueError('params.motion_direction must be left_to_right, right_to_left, or bottom_to_top')
        p['motion_direction'] = md
        p['size'] = _check_num(p['size'], 'params.size', 36.0, 460.0) if 'size' in p else None
        p['stroke_width'] = _check_num(p.get('stroke_width', 28.0), 'params.stroke_width', 4.0, 120.0)
    elif recipe_name == 'fancy_callout':
        if 'text' not in p:
            raise ValueError('overlay recipe fancy_callout requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 80)
        if 'subtitle' in p and p['subtitle'] is not None:
            p['subtitle'] = _check_text(p['subtitle'], 'params.subtitle', 120, allow_empty=True)
        else:
            p['subtitle'] = ''
        style = str(p.get('style', 'gold_glow'))
        if style not in ('gold_glow', 'cyan_neon', 'variety_stroke', 'neon_bevel'):
            raise ValueError('params.style must be gold_glow, cyan_neon, variety_stroke, or neon_bevel')
        p['style'] = style
        ia = str(p.get('in_anim', 'slingshot_pop'))
        if ia not in ('slingshot_pop', 'blur_slide_left', 'curtain_open', 'scale_snap'):
            raise ValueError('params.in_anim must be slingshot_pop, blur_slide_left, curtain_open, or scale_snap')
        p['in_anim'] = ia
        la = str(p.get('loop_anim', 'gentle_bounce'))
        if la not in ('none', 'gentle_bounce', 'pulse_glow', 'wave_sway'):
            raise ValueError('params.loop_anim must be none, gentle_bounce, pulse_glow, or wave_sway')
        p['loop_anim'] = la
        oa = str(p.get('out_anim', 'fade_out'))
        if oa not in ('fade_out', 'pop_down', 'slide_out'):
            raise ValueError('params.out_anim must be fade_out, pop_down, or slide_out')
        p['out_anim'] = oa
        p['in_duration'] = _check_num(p.get('in_duration', 0.5), 'params.in_duration', 0.15, min(1.5, duration))
        p['out_duration'] = _check_num(p.get('out_duration', 0.35), 'params.out_duration', 0.1, min(1.2, duration))
        default_tilt = -16.0 if style == 'neon_bevel' else 0.0
        p['tilt_y_deg'] = _check_num(p.get('tilt_y_deg', default_tilt), 'params.tilt_y_deg', -35.0, 35.0)
        p['position_y'] = _check_num(p.get('position_y', 0.55), 'params.position_y', 0.12, 0.88)
        p['size'] = _check_num(p['size'], 'params.size', 20.0, 300.0) if 'size' in p else None
    elif recipe_name == 'two_tier_keyword_callout':
        if 'text' not in p:
            raise ValueError('overlay recipe two_tier_keyword_callout requires params.text')
        p['text'] = _check_text(p['text'], 'params.text', 160)
        for tk in ('tier1_text', 'tier2_text'):
            if tk in p and p[tk] is not None:
                p[tk] = _check_text(p[tk], f'params.{tk}', 80, allow_empty=True)
            else:
                p[tk] = ''
        p['accent_color'] = _check_hex(p.get('accent_color', '#F59E0B'), 'params.accent_color')
        p['underline_color'] = _check_hex(p.get('underline_color', '#EF4444'), 'params.underline_color')
        p['text_color'] = _check_hex(p.get('text_color', '#111827'), 'params.text_color')
        p['shadow_blur'] = _check_num(p.get('shadow_blur', 10.0), 'params.shadow_blur', 3.0, 15.0)
        al = str(p.get('align', 'left'))
        if al not in ('left', 'center'):
            raise ValueError("params.align must be 'left' or 'center'")
        p['align'] = al
        p['position_y'] = _check_num(p.get('position_y', 0.72), 'params.position_y', 0.10, 0.90)
    elif recipe_name == 'vertical_chapter_rail':
        if 'label' not in p:
            raise ValueError('overlay recipe vertical_chapter_rail requires params.label')
        p['label'] = _check_text(p['label'], 'params.label', 24)
        p['progress_start'] = _check_num(p.get('progress_start', 0.0), 'params.progress_start', 0.0, 1.0)
        p['progress_end'] = _check_num(p.get('progress_end', 1.0), 'params.progress_end', 0.0, 1.0)
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['label_color'] = _check_hex(p.get('label_color', tkn.get('secondary_color', '#E6392A')), 'params.label_color')
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('frame_color', '#F4F0E8')), 'params.bg_color')
        p['bg_opacity'] = _check_num(p.get('bg_opacity', 82.0), 'params.bg_opacity', 10.0, 100.0)
        side = str(p.get('side', 'left'))
        if side not in ('left', 'right'):
            raise ValueError("params.side must be 'left' or 'right'")
        p['side'] = side
    elif recipe_name == 'reaction_circle_pip':
        corner = str(p.get('corner', 'top_right'))
        if corner not in ('top_left', 'top_right', 'bottom_left', 'bottom_right'):
            raise ValueError('params.corner must be top_left, top_right, bottom_left, or bottom_right')
        p['corner'] = corner
        p['diameter_ratio'] = _check_num(p.get('diameter_ratio', 0.26), 'params.diameter_ratio', 0.16, 0.45)
        p['border_color'] = _check_hex(p.get('border_color', '#F4F1EA'), 'params.border_color')
        p['border_width'] = _check_num(p.get('border_width', 7.0), 'params.border_width', 2.0, 20.0)
        if 'badge' in p and p['badge'] is not None:
            p['badge'] = _check_text(p['badge'], 'params.badge', 12, allow_empty=True)
        else:
            p['badge'] = ''
        p['badge_color'] = _check_hex(p.get('badge_color', '#E5A95C'), 'params.badge_color')
    elif recipe_name == 'subject_interleave_stage':
        if 'foreground' not in p:
            raise ValueError('overlay recipe subject_interleave_stage requires params.foreground')
        p['foreground'] = _check_media_path(p['foreground'], 'params.foreground')
        p['background'] = _check_media_path(p['background'], 'params.background') if p.get('background') is not None else None
        p['headline_image'] = _check_media_path(p['headline_image'], 'params.headline_image') if p.get('headline_image') is not None else None
        p['headline_image_x'] = _check_num(p.get('headline_image_x', 0.5), 'params.headline_image_x', 0.0, 1.0)
        p['headline_image_y'] = _check_num(p.get('headline_image_y', 0.5), 'params.headline_image_y', 0.0, 1.0)
        p['headline'] = _check_text(p.get('headline', ''), 'params.headline', 80, allow_empty=True)
        p['kicker'] = _check_text(p.get('kicker', ''), 'params.kicker', 60, allow_empty=True)
        p['accent_color'] = _check_hex(p.get('accent_color', tkn.get('accent_color', '#E5A95C')), 'params.accent_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        p['ring_count'] = _check_int(p.get('ring_count', 1), 'params.ring_count', 0, 2)
        p['ring_speed'] = _check_num(p.get('ring_speed', 42.0), 'params.ring_speed', -360.0, 360.0)
        p['interleave_split'] = _check_num(p.get('interleave_split', 0.54), 'params.interleave_split', 0.0, 0.9)
        cm = str(p.get('camera_motion', 'push'))
        if cm not in ('push', 'drift', 'static'):
            raise ValueError('params.camera_motion must be push, drift, or static')
        p['camera_motion'] = cm
        p['rig_scale_start'] = _check_num(p.get('rig_scale_start', 100.0), 'params.rig_scale_start', 70.0, 140.0)
        p['rig_scale_end'] = _check_num(p.get('rig_scale_end', 108.0), 'params.rig_scale_end', 70.0, 160.0)
        p['headline_y'] = _check_num(p.get('headline_y', 0.36), 'params.headline_y', 0.12, 0.85)
        p['fg_scale'] = _check_num(p.get('fg_scale', 100.0), 'params.fg_scale', 40.0, 160.0)
        p['parallax_depth'] = _check_num(p.get('parallax_depth', 0.0), 'params.parallax_depth', 0.0, 1.0)
    elif recipe_name == 'progressive_split_reveal':
        for req in ('clip_1', 'clip_2'):
            if req not in p:
                raise ValueError(f'overlay recipe progressive_split_reveal requires params.{req}')
        p['clip_1'] = _check_media_path(p['clip_1'], 'params.clip_1')
        p['clip_2'] = _check_media_path(p['clip_2'], 'params.clip_2')
        p['clip_3'] = _check_media_path(p['clip_3'], 'params.clip_3') if p.get('clip_3') is not None else None
        p['clip_4'] = _check_media_path(p['clip_4'], 'params.clip_4') if p.get('clip_4') is not None else None
        layout = str(p.get('layout', 'vertical_strips'))
        if layout not in ('vertical_strips', 'horizontal_strips'):
            raise ValueError('params.layout must be vertical_strips or horizontal_strips')
        p['layout'] = layout
        p['stagger'] = _check_num(p.get('stagger', 0.22), 'params.stagger', 0.05, 1.5)
        p['reveal_dur'] = _check_num(p.get('reveal_dur', 0.32), 'params.reveal_dur', 0.08, 1.5)
        p['slide_px'] = _check_num(p.get('slide_px', 72.0), 'params.slide_px', 0.0, 400.0)
        p['divider_color'] = _check_hex(p.get('divider_color', '#FFFFFF'), 'params.divider_color')
        p['divider_width'] = _check_num(p.get('divider_width', 4.0), 'params.divider_width', 0.0, 16.0)
        labels = p.get('labels', [])
        if not isinstance(labels, list) or len(labels) > 4:
            raise ValueError('params.labels must be an array of up to 4 short strings')
        p['labels'] = [_check_text(lbl, f'params.labels[{i}]', 24, allow_empty=True) for i, lbl in enumerate(labels)]
    elif recipe_name == 'text_video_knockout':
        for req in ('video', 'text'):
            if req not in p:
                raise ValueError(f'overlay recipe text_video_knockout requires params.{req}')
        p['video'] = _check_media_path(p['video'], 'params.video')
        p['text'] = _check_text(p['text'], 'params.text', 36)
        p['subtitle'] = _check_text(p.get('subtitle', ''), 'params.subtitle', 80, allow_empty=True)
        p['bg_color'] = _check_hex(p.get('bg_color', tkn.get('bg_color', '#0A0A0C')), 'params.bg_color')
        p['bg_opacity'] = _check_num(p.get('bg_opacity', 92.0), 'params.bg_opacity', 0.0, 100.0)
        p['stroke_color'] = _check_hex(p.get('stroke_color', '#F4F1EA'), 'params.stroke_color')
        p['stroke_width'] = _check_num(p.get('stroke_width', 2.0), 'params.stroke_width', 0.0, 16.0)
        p['subtitle_color'] = _check_hex(p.get('subtitle_color', '#D6D1C7'), 'params.subtitle_color')
        if 'size' in p and p['size'] is not None:
            p['size'] = _check_num(p['size'], 'params.size', 48.0, 420.0)
        else:
            p['size'] = None
        p['zoom_start'] = _check_num(p.get('zoom_start', 100.0), 'params.zoom_start', 80.0, 140.0)
        p['zoom_end'] = _check_num(p.get('zoom_end', 112.0), 'params.zoom_end', 80.0, 180.0)
        p['position_y'] = _check_num(p.get('position_y', 0.5), 'params.position_y', 0.2, 0.8)
    elif recipe_name == 'editorial_title':
        _, tkn = _resolve_theme_tokens(p)
        if not tkn:
            p['theme'] = 'swiss_editorial'
            tkn = STYLE_THEMES['swiss_editorial']
        p['title'] = _check_text(p.get('title'), 'params.title', 120)
        p['kicker'] = _check_text(p.get('kicker', ''), 'params.kicker', 60, allow_empty=True)
        p['subtitle'] = _check_text(p.get('subtitle', ''), 'params.subtitle', 160, allow_empty=True)
        align = str(p.get('align', 'left')).lower()
        if align not in ('left', 'center', 'right'):
            raise ValueError('params.align must be left, center, or right')
        p['align'] = align
        p['text_color'] = _check_hex(p.get('text_color', '#F4F1EA'), 'params.text_color')
        p['accent_color'] = _check_hex(p.get('accent_color', tkn['accent_color']), 'params.accent_color')
        p['position_y'] = _check_num(p.get('position_y', 0.48), 'params.position_y', 0.15, 0.85)
        p['rule_width_ratio'] = _check_num(p.get('rule_width_ratio', 0.42), 'params.rule_width_ratio', 0.12, 0.85)
        p['tracking_expand'] = _check_bool(p.get('tracking_expand', True), 'params.tracking_expand')
        p['_font_role'] = tkn.get('font_role', 'serif')
    elif recipe_name == 'kinetic_slam_cut':
        _, tkn = _resolve_theme_tokens(p)
        if not tkn:
            p['theme'] = 'brutalist_kinetic'
            tkn = STYLE_THEMES['brutalist_kinetic']
        p['text'] = _check_text(p.get('text'), 'params.text', 40)
        p['subtext'] = _check_text(p.get('subtext', ''), 'params.subtext', 48, allow_empty=True)
        p['accent_color'] = _check_hex(p.get('accent_color', tkn['accent_color']), 'params.accent_color')
        p['text_color'] = _check_hex(p.get('text_color', '#F5F5F0'), 'params.text_color')
        p['bg_color'] = _check_hex(p.get('bg_color', tkn['bg_color']), 'params.bg_color')
        p['bg_opacity'] = _check_num(p.get('bg_opacity', 88.0), 'params.bg_opacity', 0.0, 100.0)
        p['invert_flash'] = _check_bool(p.get('invert_flash', True), 'params.invert_flash')
        p['shake_px'] = _check_num(p.get('shake_px', 10.0), 'params.shake_px', 0.0, 40.0)
    return p


def _expand_title_card(p, w, h, dur):
    unit = min(w, h)
    title_sz = round(max(26.0, min(96.0, unit * 0.068)))
    sub_sz = round(max(18.0, title_sz * 0.48))
    has_sub = bool(p['subtitle'])
    title_units = _text_visual_units(p['title'])
    sub_units = _text_visual_units(p['subtitle']) if has_sub else 0.0
    content_w = max(title_units * title_sz, sub_units * sub_sz) + title_sz * 2.2
    card_w = round(min(w * 0.88, max(w * 0.42, content_w)))
    card_h = round((title_sz * 1.9 + sub_sz * 1.65) if has_sub else title_sz * 2.15)
    cx = round(w * 0.5, 2)
    cy = round(h * p['position_y'], 2)
    wipe_in = round(min(0.45, dur * 0.25), 3)
    fade_out = round(min(0.35, dur * 0.2), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.4 else []

    card_layer = {
        'type': 'shape',
        'kind': 'rounded',
        'name': 'title_card_bg',
        'size': [card_w, card_h],
        'position': [cx, cy],
        'fill': p['bg_color'],
        'fillOpacity': p['bg_opacity'],
        'stroke': p['accent_color'],
        'strokeWidth': 1.5,
        'effects': [
            {'name': 'Linear Wipe', 'values': {'completion': 100.0, 'angle': -90.0, 'feather': 28.0}},
        ],
        'keyframes': [
            {'path': 'effects/#1/completion', 'keys': [{'time': 0.0, 'value': 100.0}, {'time': wipe_in, 'value': 0.0}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    }

    accent_w = round(min(card_w * 0.72, max(120.0, card_w * 0.45)))
    accent_layer = {
        'type': 'shape',
        'kind': 'rect',
        'name': 'title_accent_bar',
        'size': [accent_w, max(4, round(unit * 0.0055))],
        'position': [cx, round(cy - card_h * 0.5 + 8.0, 2)],
        'fill': p['accent_color'],
        'fillOpacity': 100.0,
        'strokeWidth': 0.0,
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [0.0, 100.0]}, {'time': wipe_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    }

    title_cy = cy - card_h * 0.14 if has_sub else cy
    title_y = round(title_cy + title_sz * 0.34, 2)
    title_effects = [{'name': 'Glow', 'values': {'threshold': 55.0, 'radius': 22.0, 'intensity': 1.15}}] if p['glow'] else []
    title_kfs = []
    if p['text_preset'] != 'none':
        title_kfs.append({
            'path': 'text/animators/#1/selectors/#1/offset',
            'keys': [{'time': 0.0, 'value': -100.0}, {'time': round(min(0.65, dur * 0.38), 3), 'value': 100.0}],
            'interpolation': 'easyEaseOut',
        })
    if out_keys:
        title_kfs.append({'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'})
    title_layer = {
        'type': 'text',
        'name': 'title_main',
        'text': p['title'],
        'size': title_sz,
        'font_role': p.get('_font_role') or 'serif',
        'color': p['text_color'],
        'stroke_color': p['stroke_color'],
        'stroke_width': max(1.5, round(title_sz * 0.04, 1)),
        'justify': 'center',
        'position': [cx, title_y],
        'styles': ['dropShadow'],
        'effects': title_effects,
        **({'highlights': p['highlights']} if p['highlights'] else {}),
        **({'text_preset': p['text_preset']} if p['text_preset'] != 'none' else {}),
        **({'keyframes': title_kfs} if title_kfs else {}),
    }

    layers = [card_layer, accent_layer, title_layer]
    if has_sub:
        sub_y = round(cy + card_h * 0.22 + sub_sz * 0.34, 2)
        sub_in_end = round(min(dur * 0.55, wipe_in + 0.2), 3)
        sub_kfs = [{'path': 'transform/opacity', 'keys': [{'time': 0.0, 'value': 0.0}, {'time': sub_in_end, 'value': 92.0}, *out_keys], 'interpolation': 'easyEase'}]
        layers.append({
            'type': 'text',
            'name': 'title_sub',
            'text': p['subtitle'],
            'size': sub_sz,
            'color': p['accent_color'],
            'stroke_color': p['stroke_color'],
            'stroke_width': max(1.0, round(sub_sz * 0.04, 1)),
            'justify': 'center',
            'position': [cx, sub_y],
            'styles': ['dropShadow'],
            'keyframes': sub_kfs,
        })
    return layers


def _expand_lower_third(p, w, h, dur):
    unit = min(w, h)
    title_sz = round(max(22.0, min(58.0, unit * 0.042)))
    sub_sz = round(max(16.0, title_sz * 0.58))
    has_sub = bool(p['subtitle'])
    max_units = max(_text_visual_units(p['title']), _text_visual_units(p['subtitle']) * 0.65 if has_sub else 0.0)
    card_w = round(min(w * 0.68, max(w * 0.28, max_units * title_sz + title_sz * 2.2)))
    card_h = round((title_sz * 1.55 + sub_sz * 1.5) if has_sub else title_sz * 1.95)
    margin_x = round(max(48.0, w * 0.055))
    is_left = p['align'] == 'left'
    cx = round((margin_x + card_w * 0.5) if is_left else (w - margin_x - card_w * 0.5), 2)
    cy = round(h * p['position_y'], 2)

    t_in = round(min(0.4, dur * 0.25), 3)
    fade_out = round(min(0.35, dur * 0.2), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.4 else []
    wipe_angle = -90.0 if is_left else 90.0

    panel = {
        'type': 'shape',
        'kind': 'rounded',
        'name': 'lt_panel',
        'size': [card_w, card_h],
        'position': [cx, cy],
        'fill': p['bg_color'],
        'fillOpacity': p['bg_opacity'],
        'stroke': p['accent_color'],
        'strokeWidth': 2.0,
        'effects': [{'name': 'Linear Wipe', 'values': {'completion': 100.0, 'angle': wipe_angle, 'feather': 18.0}}],
        'keyframes': [
            {'path': 'effects/#1/completion', 'keys': [{'time': 0.0, 'value': 100.0}, {'time': t_in, 'value': 0.0}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    }

    pill_w = max(8, round(unit * 0.008))
    pill_x = round((cx - card_w * 0.5 + pill_w * 1.2) if is_left else (cx + card_w * 0.5 - pill_w * 1.2), 2)
    pill = {
        'type': 'shape',
        'kind': 'rounded',
        'name': 'lt_accent',
        'size': [pill_w, round(card_h * 0.72)],
        'position': [pill_x, cy],
        'fill': p['accent_color'],
        'fillOpacity': 100.0,
        'strokeWidth': 0.0,
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [100.0, 0.0]}, {'time': round(t_in * 0.75, 3), 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    }

    pad_in = pill_w * 2.8
    text_x = round((cx - card_w * 0.5 + pad_in) if is_left else (cx + card_w * 0.5 - pad_in), 2)
    slide_dx = -24.0 if is_left else 24.0
    title_cy = cy - card_h * 0.16 if has_sub else cy
    title_y = round(title_cy + title_sz * 0.34, 2)
    title_layer = {
        'type': 'text',
        'name': 'lt_title',
        'text': p['title'],
        'size': title_sz,
        'font_role': p.get('_font_role') or 'sans',
        'color': p['text_color'],
        'stroke_color': '#0A0A0C',
        'stroke_width': 1.5,
        'justify': p['align'],
        'position': [text_x, title_y],
        'styles': ['dropShadow'],
        'keyframes': [
            {'path': 'transform/position', 'keys': [{'time': 0.0, 'value': [text_x + slide_dx, title_y]}, {'time': t_in, 'value': [text_x, title_y]}], 'interpolation': 'easyEaseOut'},
            {'path': 'transform/opacity', 'keys': [{'time': 0.0, 'value': 0.0}, {'time': t_in, 'value': 100.0}, *out_keys], 'interpolation': 'easyEase'},
        ],
    }

    layers = [panel, pill, title_layer]
    if has_sub:
        sub_y = round(cy + card_h * 0.22 + sub_sz * 0.34, 2)
        sub_in = round(min(dur * 0.6, t_in + 0.12), 3)
        layers.append({
            'type': 'text',
            'name': 'lt_sub',
            'text': p['subtitle'],
            'size': sub_sz,
            'color': p['accent_color'],
            'stroke_color': '#0A0A0C',
            'stroke_width': 1.0,
            'justify': p['align'],
            'position': [text_x, sub_y],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': [{'time': 0.0, 'value': 0.0}, {'time': sub_in, 'value': 95.0}, *out_keys], 'interpolation': 'easyEase'},
            ],
        })
    return layers


def _expand_keyword_callout(p, w, h, dur):
    unit = min(w, h)
    sz = round(float(p.get('size', max(30.0, min(110.0, unit * 0.082)))))
    cx = round(w * 0.5, 2)
    cy = round(h * p['position_y'] + sz * 0.34, 2)
    t_in = round(min(0.24, dur * 0.25), 3)
    fade_out = round(min(0.25, dur * 0.2), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.3 else []
    kfs = [
        {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [84.0, 84.0]}, {'time': t_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
    ]
    if p['text_preset'] != 'none':
        kfs.append({
            'path': 'text/animators/#1/selectors/#1/offset',
            'keys': [{'time': 0.0, 'value': -100.0}, {'time': round(min(0.45, dur * 0.35), 3), 'value': 100.0}],
            'interpolation': 'easyEaseOut',
        })
    if out_keys:
        kfs.append({'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'})
    return [{
        'type': 'text',
        'name': 'keyword_callout',
        'text': p['text'],
        'size': sz,
        'color': p['color'],
        'stroke_color': p['stroke_color'],
        'stroke_width': p['stroke_width'],
        'justify': 'center',
        'position': [cx, cy],
        'styles': ['dropShadow'],
        'effects': [{'name': 'Glow', 'values': {'threshold': 50.0, 'radius': 24.0, 'intensity': 1.25}}] if p['glow'] else [],
        'keyframes': kfs,
        **({'highlights': p['highlights']} if p['highlights'] else {}),
        **({'text_preset': p['text_preset']} if p['text_preset'] != 'none' else {}),
    }]


def _expand_beat_flash(p, w, h, dur):
    del w, h
    peak_t = float(p['peak_time'])
    keys = [{'time': 0.0, 'value': 0.0}]
    if 1e-4 < peak_t < dur - 1e-4:
        keys.append({'time': round(peak_t, 4), 'value': p['peak_opacity']})
    elif peak_t <= 1e-4:
        keys[0]['value'] = p['peak_opacity']
    keys.append({'time': round(dur, 4), 'value': 0.0})
    return [{
        'type': 'solid',
        'name': 'beat_flash',
        'color': p['color'],
        'blend_mode': p['blend_mode'],
        'effects': [{'name': 'Glow', 'values': {'threshold': 35.0, 'radius': 36.0, 'intensity': 1.5}}] if p['glow'] else [],
        'keyframes': [{'path': 'transform/opacity', 'keys': keys, 'interpolation': 'easyEaseOut'}],
    }]


def _expand_kinetic_text(p, w, h, dur):
    """Per-character AE text-animator moves distilled from the reference projects (see KINETIC_TEXT_STYLES)."""
    k = min(w, h) / 1080.0
    size = p['size'] or round(h * 0.11, 1)
    cx, cy = round(w * 0.5, 2), round(h * p['position_y'] + size * 0.34, 2)
    st, rv, style = float(p['start']), float(p['reveal']), p['style']
    based = 2 if p['by_words'] else 1  # Words | Characters Excluding Spaces

    def end_t(t):
        return round(min(dur, t), 4)

    sel1 = 'text/animators/#1/selectors/#1'
    anims, kfs = [], []
    if style in ('flicker_in', 'flicker_out'):
        sweep = int(p.get('seed_sweep', 500))
        seed0 = p['seed'] + sweep
        sel = {'based_on': based, 'shape': 0, 'randomize': True, 'random_seed': seed0}
        anims.append({'name': 'flicker', 'properties': {'opacity': 0.0}, 'selector': sel})
        t_end = end_t(st + rv)
        if style == 'flicker_in':
            kfs.append({'path': f'{sel1}/start', 'keys': [{'time': round(st, 4), 'value': 0.0}, {'time': t_end, 'value': 100.0}],
                        'interpolation': 'easeOut'})
        else:
            kfs.append({'path': f'{sel1}/start', 'keys': [{'time': round(st, 4), 'value': 100.0}, {'time': t_end, 'value': 0.0}],
                        'interpolation': 'easeIn'})
        kfs.append({'path': f'{sel1}/advanced/randomSeed',
                    'keys': [{'time': round(st, 4), 'value': seed0}, {'time': t_end, 'value': p['seed']}],
                    'interpolation': 'linear'})
    elif style in ('pop_bounce', 'random_pop'):
        sel = {'based_on': based, 'shape': 0}
        if style == 'random_pop':
            sel.update({'randomize': True, 'random_seed': p['seed']})
        anims.append({'name': 'reveal', 'properties': {'scale': [0.0, 0.0, 100.0], 'opacity': 0.0}, 'selector': sel})
        kfs.append({'path': f'{sel1}/start', 'keys': [{'time': round(st, 4), 'value': 0.0}, {'time': end_t(st + rv), 'value': 100.0}],
                    'interpolation': 'linear'})
        if style == 'pop_bounce':
            # a 30%-wide triangle scale bump trails the reveal front -> each glyph overshoots then settles
            anims.append({'name': 'bump', 'properties': {'scale': [135.0, 135.0, 100.0]},
                          'selector': {'based_on': based, 'shape': 3, 'end': 30.0}})
            kfs.append({'path': 'text/animators/#2/selectors/#1/offset',
                        'keys': [{'time': round(st, 4), 'value': -30.0}, {'time': end_t(st + rv * 1.3), 'value': 100.0}],
                        'interpolation': 'linear'})
    elif style == 'tracking_sweep':
        anims.append({'name': 'sweep', 'properties': {'opacity': 0.0, 'tracking': p['tracking']}, 'selector': {'based_on': based, 'shape': 5}})
        kfs.append({'path': f'{sel1}/start', 'keys': [{'time': round(st, 4), 'value': 0.0}, {'time': end_t(st + rv), 'value': 100.0}],
                    'interpolation': 'easeOut'})
    else:  # beat_wave / flash_sweep: text stays readable, a highlight band runs through on every beat
        band = 35.0 if style == 'beat_wave' else 18.0
        props = {'fillColor': p['accent_color']}
        if style == 'beat_wave':
            props.update({'scale': [122.0, 122.0, 100.0], 'tracking': round(p['tracking'] * 0.5, 2)})
        anims.append({'name': 'wave', 'properties': props, 'selector': {'based_on': based, 'shape': 3, 'end': band, 'offset': -band}})
        keys, beats = [], p['beats']
        for i, b in enumerate(beats):
            stop = b + rv
            if i + 1 < len(beats):
                stop = min(stop, beats[i + 1] - 0.006)
            stop = min(stop, dur)
            if stop - b < 0.01:
                continue
            if keys:
                keys.append({'time': round(b - 0.003, 4), 'value': 100.0})
            keys.append({'time': round(b, 4), 'value': -band})
            keys.append({'time': round(stop, 4), 'value': 100.0})
        if keys:
            kfs.append({'path': f'{sel1}/offset', 'keys': keys, 'interpolation': 'easeOut' if style == 'beat_wave' else 'linear'})
    if p['fade_out'] > 0:
        kfs.append({'path': 'transform/opacity', 'keys': [{'time': round(dur - p['fade_out'], 4), 'value': 100.0},
                                                          {'time': round(dur, 4), 'value': 0.0}], 'interpolation': 'easeIn'})
    sw = round(p['stroke_width'] * k, 2)
    return [{
        'type': 'text', 'name': 'kinetic_text', 'text': p['text'], 'size': size, 'color': p['color'],
        'stroke': sw > 0, 'stroke_color': p['stroke_color'], 'stroke_width': sw, 'justify': 'center',
        'position': [cx, cy], 'styles': ['dropShadow'], 'text_animators': anims, 'keyframes': kfs,
    }]


def _expand_line_draw(p, w, h, dur):
    """Trim-Paths stroke growth (reference projects: Trim End 0->100 in 0.47-0.5s), optional erase at the end."""
    k = min(w, h) / 1080.0
    st = float(p['start'])
    kfs = [{'path': 'contents/trim/end', 'keys': [{'time': round(st, 4), 'value': 0.0},
                                                  {'time': round(min(dur, st + p['draw']), 4), 'value': 100.0}],
            'interpolation': p['easing']}]
    if p['erase'] > 0:
        e0 = max(min(dur, st + p['draw']), dur - p['erase'])
        if dur - e0 > 0.01:
            kfs.append({'path': 'contents/trim/start', 'keys': [{'time': round(e0, 4), 'value': 0.0},
                                                                {'time': round(dur, 4), 'value': 100.0}],
                        'interpolation': 'easeIn'})
    return [{
        'type': 'shape', 'name': 'line_draw', 'path_vertices': [[round(x * w, 2), round(y * h, 2)] for x, y in p['points']],
        'path_closed': p['closed'], 'stroke': p['color'], 'strokeWidth': round(p['width'] * k, 2), 'trim': True, 'keyframes': kfs,
    }]


def _expand_cinematic_bars(p, w, h, dur):
    bar_h = max(8, round(h * p['bar_ratio']))
    t_in = float(p['animate_in'])
    t_out = float(p['animate_out'])
    top_start_y = round(-bar_h * 0.5, 2)
    top_end_y = round(bar_h * 0.5, 2)
    bot_start_y = round(h + bar_h * 0.5, 2)
    bot_end_y = round(h - bar_h * 0.5, 2)
    cx = round(w * 0.5, 2)

    def _bar_keys(y_off, y_on):
        if t_in <= 1e-4 and t_out <= 1e-4:
            return []
        keys = []
        if t_in > 1e-4:
            keys.extend([{'time': 0.0, 'value': [cx, y_off]}, {'time': round(t_in, 4), 'value': [cx, y_on]}])
        else:
            keys.append({'time': 0.0, 'value': [cx, y_on]})
        if t_out > 1e-4 and dur > t_out + 1e-4:
            t_hold = round(max(t_in, dur - t_out), 4)
            if t_hold > keys[-1]['time'] + 1e-4:
                keys.append({'time': t_hold, 'value': [cx, y_on]})
            keys.append({'time': round(dur, 4), 'value': [cx, y_off]})
        return [{'path': 'transform/position', 'keys': keys, 'interpolation': 'easyEase'}]

    return [
        {
            'type': 'shape',
            'kind': 'rect',
            'name': 'cinema_bar_top',
            'size': [w + 4, bar_h],
            'position': [cx, top_end_y],
            'fill': p['color'],
            'fillOpacity': 100.0,
            'strokeWidth': 0.0,
            'keyframes': _bar_keys(top_start_y, top_end_y),
        },
        {
            'type': 'shape',
            'kind': 'rect',
            'name': 'cinema_bar_bottom',
            'size': [w + 4, bar_h],
            'position': [cx, bot_end_y],
            'fill': p['color'],
            'fillOpacity': 100.0,
            'strokeWidth': 0.0,
            'keyframes': _bar_keys(bot_start_y, bot_end_y),
        },
    ]


def _expand_progress_banner(p, w, h, dur):
    bar_w = round(w * 0.84)
    bar_h = max(12, round(h * 0.016))
    cx = round(w * 0.5, 2)
    cy = round(h * (0.065 if p['position'] == 'top' else 0.93), 2)
    comp_start = round((1.0 - p['progress_start']) * 100.0, 2)
    comp_end = round((1.0 - p['progress_end']) * 100.0, 2)

    track = {
        'type': 'shape',
        'kind': 'rounded',
        'name': 'progress_track',
        'size': [bar_w, bar_h],
        'position': [cx, cy],
        'fill': p['track_color'],
        'fillOpacity': 78.0,
        'stroke': '#475569',
        'strokeWidth': 1.5,
    }
    fill = {
        'type': 'shape',
        'kind': 'rounded',
        'name': 'progress_fill',
        'size': [bar_w, bar_h],
        'position': [cx, cy],
        'fill': p['bar_color'],
        'fillOpacity': 100.0,
        'strokeWidth': 0.0,
        'effects': [{'name': 'Linear Wipe', 'values': {'completion': comp_start, 'angle': -90.0, 'feather': 0.0}}],
        'keyframes': [{'path': 'effects/#1/completion', 'keys': [{'time': 0.0, 'value': comp_start}, {'time': round(dur, 4), 'value': comp_end}], 'interpolation': 'linear'}],
    }
    layers = [track, fill]
    if p['label']:
        lbl_sz = round(max(18.0, min(40.0, min(w, h) * 0.03)))
        offset = (bar_h * 0.5 + lbl_sz * 1.15) if p['position'] == 'top' else -(bar_h * 0.5 + lbl_sz * 0.9)
        lbl_x = round(cx - bar_w * 0.5, 2)
        lbl_y = round(cy + offset + lbl_sz * 0.34, 2)
        layers.append({
            'type': 'text',
            'name': 'progress_label',
            'text': p['label'],
            'size': lbl_sz,
            'color': p['text_color'],
            'stroke_color': '#0A0A0C',
            'stroke_width': 1.5,
            'justify': 'left',
            'position': [lbl_x, lbl_y],
            'styles': ['dropShadow'],
        })
    return layers


def _expand_chapter_opener(p, w, h, dur):
    unit = min(w, h)
    title_sz = round(max(28.0, min(92.0, unit * 0.066)))
    sub_sz = round(max(18.0, title_sz * 0.45))
    badge_sz = round(max(16.0, title_sz * 0.34))
    has_sub = bool(p['subtitle'])
    cx = round(w * 0.5, 2)
    cy = round(h * p['position_y'], 2)
    wipe_in = round(min(0.45, dur * 0.25), 3)
    fade_out = round(min(0.35, dur * 0.2), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.4 else []

    title_units = _text_visual_units(p['title'])
    sub_units = _text_visual_units(p['subtitle']) if has_sub else 0.0
    content_w = max(title_units * title_sz, sub_units * sub_sz, badge_sz * 4.0) + title_sz * 2.2
    card_w = round(min(w * 0.90, max(w * 0.46, content_w)))
    card_h = round(badge_sz * 2.3 + title_sz * 1.85 + (sub_sz * 1.65 if has_sub else 0.0))

    layers = []
    if p['card_style'] == 'card':
        layers.append({
            'type': 'shape',
            'kind': 'rounded',
            'name': 'chapter_card_bg',
            'size': [card_w, card_h],
            'position': [cx, cy],
            'fill': p['bg_color'],
            'fillOpacity': p['bg_opacity'],
            'stroke': p['accent_color'],
            'strokeWidth': 2.5,
            'effects': [{'name': 'Linear Wipe', 'values': {'completion': 100.0, 'angle': -90.0, 'feather': 24.0}}],
            'keyframes': [
                {'path': 'effects/#1/completion', 'keys': [{'time': 0.0, 'value': 100.0}, {'time': wipe_in, 'value': 0.0}], 'interpolation': 'easyEaseOut'},
                *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
            ],
        })

    badge_w = round(max(badge_sz * (_text_visual_units(p['badge']) + 1.8), badge_sz * 3.2))
    badge_h = round(badge_sz * 1.75)
    badge_cy = round(cy - card_h * 0.31, 2)
    layers.append({
        'type': 'shape',
        'kind': 'rounded',
        'name': 'chapter_badge_bg',
        'size': [badge_w, badge_h],
        'position': [cx, badge_cy],
        'fill': p['accent_color'],
        'fillOpacity': 96.0,
        'strokeWidth': 0.0,
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [0.0, 0.0]}, {'time': round(min(0.28, dur * 0.2), 3), 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    })
    layers.append({
        'type': 'text',
        'name': 'chapter_badge_text',
        'text': p['badge'],
        'size': badge_sz,
        'font_role': 'mono',
        'color': '#0A0A0C',
        'stroke': False,
        'stroke_width': 0.0,
        'justify': 'center',
        'position': [cx, round(badge_cy + badge_sz * 0.34, 2)],
        **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
    })

    line_w = round(min(card_w * 0.56, max(120.0, card_w * 0.42)))
    line_y = round(badge_cy + badge_h * 0.72, 2)
    layers.append({
        'type': 'shape',
        'kind': 'rect',
        'name': 'chapter_divider',
        'size': [line_w, max(3, round(unit * 0.0045))],
        'position': [cx, line_y],
        'fill': p['accent_color'],
        'fillOpacity': 95.0,
        'strokeWidth': 0.0,
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [0.0, 100.0]}, {'time': wipe_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    })

    title_cy = cy + title_sz * (0.05 if has_sub else 0.16)
    title_kfs = []
    if p['text_preset'] != 'none':
        title_kfs.append({
            'path': 'text/animators/#1/selectors/#1/offset',
            'keys': [{'time': 0.0, 'value': -100.0}, {'time': round(min(0.65, dur * 0.38), 3), 'value': 100.0}],
            'interpolation': 'easyEaseOut',
        })
    if out_keys:
        title_kfs.append({'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'})
    layers.append({
        'type': 'text',
        'name': 'chapter_title',
        'text': p['title'],
        'size': title_sz,
        'font_role': p.get('_font_role') or 'serif',
        'color': p['text_color'],
        'stroke_color': '#0A0A0C',
        'stroke_width': max(1.5, round(title_sz * 0.04, 1)),
        'justify': 'center',
        'position': [cx, round(title_cy + title_sz * 0.34, 2)],
        'styles': ['dropShadow'],
        'effects': [{'name': 'Glow', 'values': {'threshold': 55.0, 'radius': 20.0, 'intensity': 1.1}}] if p['glow'] else [],
        **({'highlights': p['highlights']} if p['highlights'] else {}),
        **({'text_preset': p['text_preset']} if p['text_preset'] != 'none' else {}),
        **({'keyframes': title_kfs} if title_kfs else {}),
    })

    if has_sub:
        sub_cy = title_cy + title_sz * 0.92
        layers.append({
            'type': 'text',
            'name': 'chapter_subtitle',
            'text': p['subtitle'],
            'size': sub_sz,
            'color': p['accent_color'],
            'stroke_color': '#0A0A0C',
            'stroke_width': max(1.0, round(sub_sz * 0.04, 1)),
            'justify': 'center',
            'position': [cx, round(sub_cy + sub_sz * 0.34, 2)],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': [
                    {'time': 0.0, 'value': 0.0},
                    {'time': round(min(0.32, dur * 0.25), 3), 'value': 100.0},
                    *([k for k in out_keys[1:]] if out_keys else []),
                ], 'interpolation': 'easeOut'},
            ],
        })
    return layers


def _expand_pip_card(p, w, h, dur):
    unit = min(w, h)
    margin_x = round(w * 0.055, 2)
    margin_y = round(h * 0.065, 2)
    has_title = bool(p['title'])
    pill_h = round(max(28.0, min(52.0, unit * 0.048))) if has_title else 0
    box_w = round(w * p['width_ratio'])
    box_h = round(min(h * 0.70, max(80.0, box_w / p['aspect'])))

    is_left = p['corner'].endswith('left')
    is_top = p['corner'].startswith('top')
    cx = round(margin_x + box_w * 0.5, 2) if is_left else round(w - margin_x - box_w * 0.5, 2)
    top_guard = margin_y + (pill_h + 6 if is_top and has_title else 0)
    cy = round(top_guard + box_h * 0.5, 2) if is_top else round(h - margin_y - box_h * 0.5, 2)

    fade_out = round(min(0.3, dur * 0.18), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.4 else []
    pop_in = round(min(0.28, dur * 0.22), 3)

    layers = [{
        'type': 'shape',
        'kind': 'rounded',
        'name': 'pip_frame',
        'size': [box_w, box_h],
        'position': [cx, cy],
        'fillType': 'none',
        'fillOpacity': 0.0,
        'stroke': p['border_color'],
        'strokeWidth': p['border_width'],
        'styles': ['dropShadow'],
        'effects': [{'name': 'Glow', 'values': {'threshold': 55.0, 'radius': 18.0, 'intensity': 1.0}}] if p['glow'] else [],
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [92.0, 92.0]}, {'time': pop_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    }]

    if has_title:
        lbl_sz = round(max(16.0, pill_h * 0.52))
        pill_w = round(min(box_w, max(pill_h * 2.5, (_text_visual_units(p['title']) + 1.8) * lbl_sz)))
        pill_cx = round(cx - box_w * 0.5 + pill_w * 0.5, 2) if is_left else round(cx + box_w * 0.5 - pill_w * 0.5, 2)
        pill_cy = round(cy - box_h * 0.5 - pill_h * 0.35, 2)
        layers.append({
            'type': 'shape',
            'kind': 'rounded',
            'name': 'pip_header_bg',
            'size': [pill_w, pill_h],
            'position': [pill_cx, pill_cy],
            'fill': p['bg_color'],
            'fillOpacity': 92.0,
            'stroke': p['border_color'],
            'strokeWidth': max(1.5, round(p['border_width'] * 0.4, 1)),
            **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
        })
        layers.append({
            'type': 'text',
            'name': 'pip_header_text',
            'text': p['title'],
            'size': lbl_sz,
            'color': p['text_color'],
            'stroke': False,
            'stroke_width': 0.0,
            'justify': 'center',
            'position': [pill_cx, round(pill_cy + lbl_sz * 0.34, 2)],
            **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
        })
    return layers


def _expand_split_screen_frame(p, w, h, dur):
    dw = p['divider_width']
    anim = p['animate_in']
    fade_out = round(min(0.28, dur * 0.18), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.4 else []
    layers = []

    if p['layout'] == 'vertical_2':
        bar_specs = [('split_divider_1', [dw, h + 4], [round(w * 0.5, 2), round(h * 0.5, 2)], [100.0, 0.0])]
        anchors = [(round(w * 0.08, 2), round(h * 0.08, 2)), (round(w * 0.58, 2), round(h * 0.08, 2))]
    elif p['layout'] == 'horizontal_2':
        bar_specs = [('split_divider_1', [w + 4, dw], [round(w * 0.5, 2), round(h * 0.5, 2)], [0.0, 100.0])]
        anchors = [(round(w * 0.08, 2), round(h * 0.08, 2)), (round(w * 0.08, 2), round(h * 0.56, 2))]
    else:
        bar_specs = [
            ('split_divider_1', [dw, h + 4], [round(w / 3.0, 2), round(h * 0.5, 2)], [100.0, 0.0]),
            ('split_divider_2', [dw, h + 4], [round(w * 2.0 / 3.0, 2), round(h * 0.5, 2)], [100.0, 0.0]),
        ]
        anchors = [(round(w * 0.06, 2), round(h * 0.08, 2)), (round(w * 0.39, 2), round(h * 0.08, 2)), (round(w * 0.72, 2), round(h * 0.08, 2))]

    for name, size, pos, start_scale in bar_specs:
        kfs = []
        if anim > 0:
            kfs.append({'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': start_scale}, {'time': anim, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'})
        if out_keys:
            kfs.append({'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'})
        layers.append({
            'type': 'shape',
            'kind': 'rect',
            'name': name,
            'size': size,
            'position': pos,
            'fill': p['divider_color'],
            'fillOpacity': 100.0,
            'strokeWidth': 0.0,
            'styles': ['dropShadow'],
            **({'keyframes': kfs} if kfs else {}),
        })

    if p['labels']:
        lbl_sz = round(max(16.0, min(38.0, min(w, h) * 0.032)))
        pill_h = round(lbl_sz * 1.65)
        for idx, (lbl, (ax, ay)) in enumerate(zip(p['labels'], anchors)):
            pill_w = round(max(pill_h * 2.2, (_text_visual_units(lbl) + 1.8) * lbl_sz))
            cx = round(ax + pill_w * 0.5, 2)
            cy = round(ay + pill_h * 0.5, 2)
            layers.append({
                'type': 'shape',
                'kind': 'rounded',
                'name': f'split_label_bg_{idx}',
                'size': [pill_w, pill_h],
                'position': [cx, cy],
                'fill': p['badge_color'],
                'fillOpacity': 84.0,
                'stroke': p['divider_color'],
                'strokeWidth': 1.5,
                **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
            })
            layers.append({
                'type': 'text',
                'name': f'split_label_text_{idx}',
                'text': lbl,
                'size': lbl_sz,
                'color': p['text_color'],
                'stroke': False,
                'stroke_width': 0.0,
                'justify': 'center',
                'position': [cx, round(cy + lbl_sz * 0.34, 2)],
                **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
            })
    return layers


def _expand_wipe_transition(p, w, h, dur):
    del w, h
    base_in = {'left': -90.0, 'right': 90.0, 'up': 180.0, 'down': 0.0}[p['direction']]
    angle_in = round(base_in + p['angle_offset'], 2)
    angle_out = round(angle_in + 180.0, 2)
    hold_half = p['peak_hold'] * 0.5
    t_mid = dur * 0.5
    t_in_end = round(max(0.02, t_mid - dur * hold_half), 4)
    t_out_start = round(min(dur - 0.02, t_mid + dur * hold_half), 4)
    lead_shift = round(min(dur * 0.08, t_in_end * 0.25), 4)

    def _wipe_layer(name, color, in_end, out_start, out_end):
        return {
            'type': 'solid',
            'name': name,
            'color': color,
            'effects': [
                {'name': 'Linear Wipe', 'values': {'completion': 100.0, 'angle': angle_in, 'feather': p['feather']}},
                {'name': 'Linear Wipe', 'values': {'completion': 0.0, 'angle': angle_out, 'feather': p['feather']}},
            ],
            'keyframes': [
                {'path': 'effects/#1/completion', 'keys': [{'time': 0.0, 'value': 100.0}, {'time': in_end, 'value': 0.0}], 'interpolation': 'easeOut'},
                {'path': 'effects/#2/completion', 'keys': [{'time': out_start, 'value': 0.0}, {'time': out_end, 'value': 100.0}], 'interpolation': 'easeIn'},
            ],
        }

    return [
        _wipe_layer('wipe_accent', p['accent_color'], max(0.02, round(t_in_end - lead_shift, 4)), t_out_start, round(dur, 4)),
        _wipe_layer('wipe_main', p['color'], t_in_end, max(t_in_end, round(t_out_start - lead_shift, 4)), max(t_out_start, round(dur - lead_shift, 4))),
    ]


def _cap_motiontile_for_canvas(tile_w, tile_h, comp_w, comp_h, max_pixels=14_950_000):
    """Scale MotionTile percentages down on >1080p canvases to prevent EffectCraft OOM stalls."""
    cur_pixels = (float(comp_w) * float(tile_w) / 100.0) * (float(comp_h) * float(tile_h) / 100.0)
    if cur_pixels <= max_pixels or cur_pixels <= 0.0:
        return int(tile_w), int(tile_h)
    ratio = math.sqrt(float(max_pixels) / cur_pixels)
    return max(120, int(math.floor(tile_w * ratio))), max(116, int(math.floor(tile_h * ratio)))


def _expand_whip_transition(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    mt_w, mt_h = _cap_motiontile_for_canvas(360, 200, w, h)
    t_cut = round(max(0.04, min(dur - 0.04, dur * p['cut_ratio'])), 4)
    direction = p['direction']
    blur_angle = 90.0 if direction in ('left', 'right') else 0.0
    if direction == 'left':
        out_end, in_start, overshoot = [-cx, cy], [w * 1.5, cy], [round(cx - w * 0.026, 2), cy]
    elif direction == 'right':
        out_end, in_start, overshoot = [w * 1.5, cy], [-cx, cy], [round(cx + w * 0.026, 2), cy]
    elif direction == 'up':
        out_end, in_start, overshoot = [cx, -cy], [cx, h * 1.5], [cx, round(cy - h * 0.026, 2)]
    else:
        out_end, in_start, overshoot = [cx, h * 1.5], [cx, -cy], [cx, round(cy + h * 0.026, 2)]

    t_ramp = round(max(0.01, t_cut * 0.25), 4)
    t_mid_a = round(max(t_ramp + 0.01, t_cut * 0.65), 4)
    scale_kick = round(p['scale_kick'], 2)
    blur_len = round(p['blur_length'], 2)
    fov = round(p['optics_fov'], 2)
    chroma = round(p['chromatic'], 2)

    layer_a = {
        'type': 'footage',
        'name': 'whip_out_a',
        'path': p['clip_a'],
        'time': 0.0,
        'out': t_cut,
        'position': [cx, cy],
        'scale': [100.0, 100.0],
        'motion_blur': True,
        'effects': [
            {'name': 'ec.stylize.motiontile', 'values': {'tileCenter': [cx, cy], 'outputWidth': mt_w, 'outputHeight': mt_h, 'mirrorEdges': True}},
            {'name': 'ec.blur.directional', 'values': {'direction': blur_angle, 'length': 0.0}},
            {'name': 'ec.distort.opticscompensation', 'values': {'reverseLensDistortion': True, 'fieldOfView': 0.0}},
            {'name': 'ec.vr.chromaticaberrations', 'values': {'frameLayout': 0, 'aberrationRed': 0.0, 'aberrationGreen': 0.0, 'aberrationBlue': 0.0, 'falloff': 45.0, 'falloffInvert': False}},
        ],
        'keyframes': [
            {'path': 'effects/#1/tileCenter', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
                {'time': t_ramp, 'value': [cx, cy]},
                {'time': t_mid_a, 'value': [round((cx + out_end[0]) * 0.5, 2), round((cy + out_end[1]) * 0.5, 2)]},
                {'time': t_cut, 'value': out_end},
            ], t_cut)},
            {'path': 'scale', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
                {'time': 0.0, 'value': [100.0, 100.0]},
                {'time': t_cut, 'value': [scale_kick, scale_kick]},
            ], t_cut)},
            {'path': 'effects/#2/length', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
                {'time': t_ramp, 'value': 0.0}, {'time': t_cut, 'value': blur_len},
            ], t_cut)},
            {'path': 'effects/#3/fieldOfView', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
                {'time': t_ramp, 'value': 0.0}, {'time': t_cut, 'value': fov},
            ], t_cut)},
            {'path': 'effects/#4/aberrationRed', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
                {'time': t_ramp, 'value': 0.0}, {'time': t_cut, 'value': chroma},
            ], t_cut)},
            {'path': 'effects/#4/aberrationBlue', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
                {'time': t_ramp, 'value': 0.0}, {'time': t_cut, 'value': -chroma},
            ], t_cut)},
        ],
    }

    tail = max(0.08, dur - t_cut)
    t_over = round(t_cut + tail * 0.22, 4)
    t_settle = round(t_cut + tail * 0.42, 4)
    effects_b = [
        {'name': 'ec.stylize.motiontile', 'values': {'tileCenter': [cx, cy], 'outputWidth': mt_w, 'outputHeight': mt_h, 'mirrorEdges': True}},
        {'name': 'ec.blur.directional', 'values': {'direction': blur_angle, 'length': blur_len}},
        {'name': 'ec.distort.opticscompensation', 'values': {'reverseLensDistortion': True, 'fieldOfView': fov}},
        {'name': 'ec.vr.chromaticaberrations', 'values': {'frameLayout': 0, 'aberrationRed': chroma, 'aberrationGreen': 0.0, 'aberrationBlue': -chroma, 'falloff': 45.0, 'falloffInvert': False}},
    ]
    kfs_b = [
        {'path': 'effects/#1/tileCenter', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': in_start},
            {'time': t_over, 'value': overshoot},
            {'time': t_settle, 'value': [cx, cy]},
        ], dur)},
        {'path': 'scale', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': [round(scale_kick + 4.0, 2), round(scale_kick + 4.0, 2)]},
            {'time': t_over, 'value': [98.0, 98.0]},
            {'time': t_settle, 'value': [101.0, 101.0]},
            {'time': round(dur, 4), 'value': [100.0, 100.0]},
        ], dur)},
        {'path': 'effects/#2/length', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': blur_len}, {'time': round(t_cut + tail * 0.35, 4), 'value': 0.0},
        ], dur)},
        {'path': 'effects/#3/fieldOfView', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': fov}, {'time': t_settle, 'value': 0.0},
        ], dur)},
        {'path': 'effects/#4/aberrationRed', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': chroma}, {'time': t_settle, 'value': 0.0},
        ], dur)},
        {'path': 'effects/#4/aberrationBlue', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': -chroma}, {'time': t_settle, 'value': 0.0},
        ], dur)},
    ]
    if p['glow']:
        effects_b.append({'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 74.0, 'radius': 18.0, 'intensity': 0.0}})
        kfs_b.append({'path': 'effects/#5/intensity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': 0.72}, {'time': round(t_cut + tail * 0.30, 4), 'value': 0.0},
        ], dur)})

    layer_b = {
        'type': 'footage',
        'name': 'whip_in_b',
        'path': p['clip_b'],
        'time': t_cut,
        'out': round(dur, 4),
        'position': [cx, cy],
        'scale': [round(scale_kick + 4.0, 2), round(scale_kick + 4.0, 2)],
        'motion_blur': True,
        'effects': effects_b,
        'keyframes': kfs_b,
    }
    return [layer_a, layer_b]


def _safe_time_remap_keys(path, t0, t1, *, boost, accel_in=True):
    """Build monotonic source timeRemap keys safely clamped within the source video length."""
    try:
        info = core.probe(path)
    except Exception:
        return None
    if info.get('kind') != 'video':
        return None
    src_dur = float(info.get('duration') or 0.0)
    span = max(0.04, float(t1) - float(t0))
    if src_dur <= 0.08:
        return None
    target_span = min(src_dur - 0.02, span * max(1.0, float(boost)))
    if target_span <= 0.04:
        return None
    curve = 'expo_in' if accel_in else 'expo_out'
    pts = motion_curves.sample_curve_values(t0, t1, 0.0, target_span, curve=curve, steps=6, round_digits=4)
    return [{'time': round(t, 4), 'value': round(v, 4)} for t, v in pts]


def _expand_velocity_cut(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    t_cut = round(max(0.06, min(dur - 0.06, dur * p['cut_ratio'])), 4)
    tail = max(0.08, dur - t_cut)
    mode = p['mode']
    amp = p['strength']
    drift_pct = round(p['drift_scale'] * 100.0, 2)
    out_curve = 'snap_in' if p['velocity_curve'] == 'snap' else 'expo_in'
    in_curve = 'snap_out' if p['velocity_curve'] == 'snap' else ('overshoot' if p['velocity_curve'] == 'overshoot' else 'expo_out')

    t_ramp_a = round(max(0.02, t_cut * 0.35), 4)
    t_settle_b = round(min(dur, t_cut + tail * 0.48), 4)
    t_blur_b = round(min(dur, t_cut + tail * 0.32), 4)

    blur_s = round(p['blur_strength'], 2)
    fov = round(p['optics_fov'], 2)
    chroma = round(p['chromatic'], 2)
    is_slide = mode.startswith('slide_')
    zero_pop = bool(p.get('settle_to_100', False))

    # Axis deltas matched in direction & momentum across the cut boundary.
    tile_a_end = [cx, cy]
    tile_b_start = [cx, cy]
    rot_a_end = 0.0
    rot_b_start = 0.0
    scale_a_start = 100.0
    scale_a_end = 100.0
    scale_b_start = 100.0
    scale_b_rest = 100.0

    if mode == 'zoom_in':
        if zero_pop:
            scale_a_start, scale_a_end = 100.0, round(100.0 + 44.0 * amp, 2)
            scale_b_start, scale_b_rest = round(max(55.0, 100.0 - 38.0 * amp), 2), 100.0
        else:
            scale_a_start, scale_a_end = 100.0, round(100.0 + 36.0 * amp, 2)
            # Keep d(scale)/dt strictly positive across both clips without dipping below 100%.
            scale_b_start, scale_b_rest = 100.0, round(100.0 + 22.0 * amp, 2)
    elif mode == 'zoom_out':
        if zero_pop:
            scale_a_start, scale_a_end = 100.0, round(max(55.0, 100.0 - 38.0 * amp), 2)
            scale_b_start, scale_b_rest = round(100.0 + 44.0 * amp, 2), 100.0
        else:
            scale_a_start, scale_a_end = round(100.0 + 30.0 * amp, 2), 100.0
            scale_b_start, scale_b_rest = round(100.0 + 26.0 * amp, 2), 100.0
    elif mode in ('spin_cw', 'spin_ccw'):
        sgn = 1.0 if mode == 'spin_cw' else -1.0
        if zero_pop:
            rot_a_end = round(sgn * 28.0 * amp, 2)
            rot_b_start = round(-sgn * 30.0 * amp, 2)
            scale_a_start, scale_a_end = 100.0, round(100.0 + 34.0 * amp, 2)
            scale_b_start, scale_b_rest = round(100.0 + 38.0 * amp, 2), 100.0
        else:
            rot_a_end = round(sgn * 14.0 * amp, 2)
            rot_b_start = round(-sgn * 16.0 * amp, 2)
            scale_a_start, scale_a_end = 106.0, round(106.0 + 18.0 * amp, 2)
            scale_b_start, scale_b_rest = round(118.0 + 10.0 * amp, 2), 106.0
    else:
        shift_x = round(w * 0.42 * amp, 2)
        shift_y = round(h * 0.42 * amp, 2)
        if mode == 'slide_left':
            tile_a_end, tile_b_start = [round(cx - shift_x, 2), cy], [round(cx + shift_x, 2), cy]
        elif mode == 'slide_right':
            tile_a_end, tile_b_start = [round(cx + shift_x, 2), cy], [round(cx - shift_x, 2), cy]
        elif mode == 'slide_up':
            tile_a_end, tile_b_start = [cx, round(cy - shift_y, 2)], [cx, round(cy + shift_y, 2)]
        else:
            tile_a_end, tile_b_start = [cx, round(cy + shift_y, 2)], [cx, round(cy - shift_y, 2)]
        if zero_pop:
            scale_a_start, scale_a_end = 100.0, round(104.0 + 10.0 * amp, 2)
            scale_b_start, scale_b_rest = round(108.0 + 8.0 * amp, 2), 100.0
        else:
            scale_a_start, scale_a_end = 102.0, round(104.0 + 10.0 * amp, 2)
            scale_b_start, scale_b_rest = round(108.0 + 8.0 * amp, 2), 101.0

    scale_b_end = 100.0 if zero_pop else round(scale_b_rest + (drift_pct if mode != 'zoom_out' else -min(drift_pct, 0.0)), 2)

    blur_eff_a = (
        {'name': 'ec.blur.directional', 'values': {'direction': 90.0 if mode in ('slide_left', 'slide_right') else 0.0, 'length': 0.0}}
        if is_slide else
        {'name': 'ec.blur.ccradialfast', 'values': {'center': [0.5, 0.5], 'amount': 0.0, 'zoom': 0}}
    )
    blur_param = 'length' if is_slide else 'amount'
    blur_eff_b = dict(blur_eff_a, values={**blur_eff_a['values'], blur_param: blur_s})

    # Layer A: gentle breathing push then exponential velocity launch into cut.
    a_ramp_start = scale_a_start if zero_pop else round(scale_a_start + 1.5, 2)
    a_scale_ramp = motion_curves.sample_curve_values(t_ramp_a, t_cut, a_ramp_start, scale_a_end, curve=out_curve, steps=6, round_digits=2)
    a_scale_keys = [{'time': 0.0, 'value': [scale_a_start, scale_a_start]}] + [
        {'time': t, 'value': [v, v]} for t, v in a_scale_ramp
    ]
    a_blur_keys = [
        {'time': t, 'value': v}
        for t, v in motion_curves.sample_curve_values(t_ramp_a, t_cut, 0.0, blur_s, curve=out_curve, steps=5, round_digits=2)
    ]
    a_fov_keys = [
        {'time': t, 'value': v}
        for t, v in motion_curves.sample_curve_values(t_ramp_a, t_cut, 0.0, fov, curve=out_curve, steps=5, round_digits=2)
    ]
    kfs_a = [
        {'path': 'scale', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(a_scale_keys, t_cut)},
        {'path': f'effects/#2/{blur_param}', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(a_blur_keys, t_cut)},
        {'path': 'effects/#3/fieldOfView', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(a_fov_keys, t_cut)},
        {'path': 'effects/#4/aberrationRed', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
            {'time': t_ramp_a, 'value': 0.0}, {'time': t_cut, 'value': chroma},
        ], t_cut)},
        {'path': 'effects/#4/aberrationBlue', 'interpolation': 'easeIn', 'keys': _clamp_monotone_keys([
            {'time': t_ramp_a, 'value': 0.0}, {'time': t_cut, 'value': -chroma},
        ], t_cut)},
    ]
    if is_slide:
        tx_pts = motion_curves.sample_curve_values(t_ramp_a, t_cut, cx, tile_a_end[0], curve=out_curve, steps=6, round_digits=2)
        ty_pts = motion_curves.sample_curve_values(t_ramp_a, t_cut, cy, tile_a_end[1], curve=out_curve, steps=6, round_digits=2)
        kfs_a.append({'path': 'effects/#1/tileCenter', 'interpolation': 'linear', 'keys': _clamp_monotone_keys([
            {'time': tx_pts[i][0], 'value': [tx_pts[i][1], ty_pts[i][1]]} for i in range(len(tx_pts))
        ], t_cut)})
    if abs(rot_a_end) > 1e-3:
        r_pts = motion_curves.sample_curve_values(t_ramp_a, t_cut, 0.0, rot_a_end, curve=out_curve, steps=6, round_digits=2)
        kfs_a.append({'path': 'rotation', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(
            [{'time': 0.0, 'value': 0.0}] + [{'time': t, 'value': v} for t, v in r_pts], t_cut
        )})

    if zero_pop and mode in ('zoom_in', 'zoom_out'):
        mt_w, mt_h = _cap_motiontile_for_canvas(230, 230, w, h)
    elif zero_pop and mode in ('spin_cw', 'spin_ccw'):
        mt_w, mt_h = _cap_motiontile_for_canvas(185, 185, w, h)
    else:
        raw_mt_w = 210 if mode in ('slide_left', 'slide_right') else (140 if mode in ('slide_up', 'slide_down') else 150)
        raw_mt_h = 210 if mode in ('slide_up', 'slide_down') else (140 if mode in ('slide_left', 'slide_right') else 150)
        mt_w, mt_h = _cap_motiontile_for_canvas(raw_mt_w, raw_mt_h, w, h)
    effects_a = [
        {'name': 'ec.stylize.motiontile', 'values': {'tileCenter': [cx, cy], 'outputWidth': mt_w, 'outputHeight': mt_h, 'mirrorEdges': True}},
        blur_eff_a,
        {'name': 'ec.distort.opticscompensation', 'values': {'reverseLensDistortion': True, 'fieldOfView': 0.0}},
        {'name': 'ec.vr.chromaticaberrations', 'values': {'frameLayout': 0, 'aberrationRed': 0.0, 'aberrationGreen': 0.0, 'aberrationBlue': 0.0, 'falloff': 48.0, 'falloffInvert': False}},
    ]
    tr_a = _safe_time_remap_keys(p['clip_a'], 0.0, t_cut, boost=p['time_ramp_boost'], accel_in=True) if p['time_ramp_boost'] > 1.02 else None
    if tr_a:
        kfs_a.append({'path': 'timeRemap', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(tr_a, t_cut)})

    layer_a = {
        'type': 'footage',
        'name': 'vel_cut_a',
        'path': p['clip_a'],
        'time': 0.0,
        'out': t_cut,
        'position': [cx, cy],
        'scale': [scale_a_start, scale_a_start],
        'motion_blur': True,
        **({'time_remap': True} if tr_a else {}),
        'effects': effects_a,
        'keyframes': kfs_a,
    }

    # Layer B: exponential-out velocity inheritance from cut -> continuous drift settle to dur.
    b_scale_settle = motion_curves.sample_curve_values(t_cut, t_settle_b, scale_b_start, scale_b_rest, curve=in_curve, steps=8, round_digits=2)
    b_scale_keys = [{'time': t, 'value': [v, v]} for t, v in b_scale_settle]
    if (zero_pop or abs(scale_b_end - scale_b_rest) > 0.05) and dur > t_settle_b + 0.02:
        b_scale_keys.append({'time': round(dur, 4), 'value': [scale_b_end, scale_b_end]})
    b_blur_keys = [
        {'time': t, 'value': round(max(0.0, v), 2)}
        for t, v in motion_curves.sample_curve_values(t_cut, t_blur_b, blur_s, 0.0, curve='expo_out', steps=6, round_digits=2)
    ]
    b_fov_keys = [
        {'time': t, 'value': round(max(0.0, v), 2)}
        for t, v in motion_curves.sample_curve_values(t_cut, t_settle_b, fov, 0.0, curve='expo_out', steps=6, round_digits=2)
    ]
    effects_b = [
        {'name': 'ec.stylize.motiontile', 'values': {'tileCenter': [cx, cy], 'outputWidth': mt_w, 'outputHeight': mt_h, 'mirrorEdges': True}},
        blur_eff_b,
        {'name': 'ec.distort.opticscompensation', 'values': {'reverseLensDistortion': True, 'fieldOfView': fov}},
        {'name': 'ec.vr.chromaticaberrations', 'values': {'frameLayout': 0, 'aberrationRed': chroma, 'aberrationGreen': 0.0, 'aberrationBlue': -chroma, 'falloff': 48.0, 'falloffInvert': False}},
    ]
    kfs_b = [
        {'path': 'scale', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(b_scale_keys, dur)},
        {'path': f'effects/#2/{blur_param}', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(b_blur_keys, dur)},
        {'path': 'effects/#3/fieldOfView', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(b_fov_keys, dur)},
        {'path': 'effects/#4/aberrationRed', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': chroma}, {'time': t_settle_b, 'value': 0.0},
        ], dur)},
        {'path': 'effects/#4/aberrationBlue', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': -chroma}, {'time': t_settle_b, 'value': 0.0},
        ], dur)},
    ]
    if is_slide:
        tx_pts = motion_curves.sample_curve_values(t_cut, t_settle_b, tile_b_start[0], cx, curve=in_curve, steps=8, round_digits=2)
        ty_pts = motion_curves.sample_curve_values(t_cut, t_settle_b, tile_b_start[1], cy, curve=in_curve, steps=8, round_digits=2)
        kfs_b.append({'path': 'effects/#1/tileCenter', 'interpolation': 'linear', 'keys': _clamp_monotone_keys([
            {'time': tx_pts[i][0], 'value': [tx_pts[i][1], ty_pts[i][1]]} for i in range(len(tx_pts))
        ], dur)})
    if abs(rot_b_start) > 1e-3:
        r_pts = motion_curves.sample_curve_values(t_cut, t_settle_b, rot_b_start, 0.0, curve=in_curve, steps=8, round_digits=2)
        kfs_b.append({'path': 'rotation', 'interpolation': 'linear', 'keys': _clamp_monotone_keys([
            {'time': t, 'value': v} for t, v in r_pts
        ], dur)})
    if p['glow']:
        effects_b.append({'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 88.0, 'radius': 14.0, 'intensity': 0.20}})
        kfs_b.append({'path': 'effects/#5/intensity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': t_cut, 'value': 0.20}, {'time': min(dur, round(t_cut + tail * 0.28, 4)), 'value': 0.0},
        ], dur)})
    tr_b = _safe_time_remap_keys(p['clip_b'], t_cut, dur, boost=p['time_ramp_boost'], accel_in=False) if p['time_ramp_boost'] > 1.02 else None
    if tr_b:
        kfs_b.append({'path': 'timeRemap', 'interpolation': 'linear', 'keys': _clamp_monotone_keys(tr_b, dur)})

    layer_b = {
        'type': 'footage',
        'name': 'vel_cut_b',
        'path': p['clip_b'],
        'time': t_cut,
        'out': round(dur, 4),
        'position': [cx, cy],
        'scale': [scale_b_start, scale_b_start],
        'motion_blur': True,
        **({'time_remap': True} if tr_b else {}),
        'effects': effects_b,
        'keyframes': kfs_b,
    }
    return [layer_a, layer_b]


def _expand_impact_punch(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    peak_t = round(p['peak_time'], 4)
    kick = round(p['scale_kick'], 2)
    shake = round(p['shake_px'] * min(w, h) / 1080.0, 2)
    fov = round(p['optics_fov'], 2)
    rblur = round(p['radial_blur'], 2)
    chroma = round(p['chromatic'], 2)
    glow_peak = round(p['glow'], 3)
    tail = max(0.06, dur - peak_t)
    mt_w, mt_h = _cap_motiontile_for_canvas(220, 220, w, h)

    effects = [
        {'name': 'ec.stylize.motiontile', 'values': {'outputWidth': mt_w, 'outputHeight': mt_h, 'mirrorEdges': True}},
        {'name': 'ec.distort.opticscompensation', 'values': {'reverseLensDistortion': True, 'fieldOfView': fov if peak_t <= 0.04 else 0.0}},
        {'name': 'ec.blur.ccradialfast', 'values': {'center': [0.5, 0.5], 'amount': rblur if peak_t <= 0.04 else 0.0, 'zoom': 0}},
        {'name': 'ec.vr.chromaticaberrations', 'values': {'frameLayout': 0, 'aberrationRed': chroma if peak_t <= 0.04 else 0.0, 'aberrationGreen': 0.0, 'aberrationBlue': -chroma if peak_t <= 0.04 else 0.0, 'falloff': 48.0, 'falloffInvert': False}},
    ]
    if glow_peak > 0:
        effects.append({'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 72.0, 'radius': 18.0, 'intensity': glow_peak if peak_t <= 0.04 else 0.0}})
    if p['grain'] > 0:
        effects.append({'name': 'ec.noise.addgrain', 'values': {'viewingMode': 2, 'preset': 1, 'tweaking/intensity': p['grain'], 'tweaking/size': 1.0, 'color/monochromatic': True}})

    kfs = []
    if p['time_remap_keys']:
        kfs.append({'path': 'timeRemap', 'interpolation': 'bezier', 'keys': p['time_remap_keys']})

    if peak_t <= 0.04:
        kfs.append({'path': 'scale', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': 0.0, 'value': [kick, kick]},
            {'time': min(dur, 0.22), 'value': [97.0, 97.0]},
            {'time': min(dur, 0.40), 'value': [103.0, 103.0]},
            {'time': dur, 'value': [106.0, 106.0]},
        ], dur)})
        t_start = 0.0
    else:
        kfs.append({'path': 'scale', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': 0.0, 'value': [104.0, 104.0]},
            {'time': peak_t * 0.88, 'value': [round(104.0 + (kick - 104.0) * 0.45, 2), round(104.0 + (kick - 104.0) * 0.45, 2)]},
            {'time': peak_t, 'value': [kick, kick]},
            {'time': min(dur, peak_t + tail * 0.35), 'value': [102.0, 102.0]},
            {'time': dur, 'value': [106.0, 106.0]},
        ], dur)})
        t_start = max(0.0, peak_t - 0.04)

    if shake > 0:
        kfs.append({'path': 'position', 'interpolation': 'linear', 'keys': _clamp_monotone_keys([
            {'time': t_start, 'value': [cx, cy]},
            {'time': min(dur, peak_t + 0.04), 'value': [round(cx + shake, 2), round(cy - shake * 0.78, 2)]},
            {'time': min(dur, peak_t + 0.10), 'value': [round(cx - shake * 0.88, 2), round(cy + shake * 0.72, 2)]},
            {'time': min(dur, peak_t + 0.17), 'value': [round(cx + shake * 0.55, 2), round(cy - shake * 0.35, 2)]},
            {'time': min(dur, peak_t + 0.26), 'value': [cx, cy]},
        ], dur)})

    t_rise = max(0.0, peak_t - 0.06)
    t_decay = min(dur, peak_t + max(0.08, tail * 0.34))
    if peak_t <= 0.04:
        kfs.extend([
            {'path': 'effects/#2/fieldOfView', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': fov}, {'time': t_decay, 'value': 0.0}], dur)},
            {'path': 'effects/#3/amount', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': rblur}, {'time': min(dur, t_decay * 0.75), 'value': 0.0}], dur)},
            {'path': 'effects/#4/aberrationRed', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': chroma}, {'time': t_decay, 'value': 0.0}], dur)},
            {'path': 'effects/#4/aberrationBlue', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': -chroma}, {'time': t_decay, 'value': 0.0}], dur)},
        ])
        if glow_peak > 0:
            kfs.append({'path': 'effects/#5/intensity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': glow_peak}, {'time': t_decay, 'value': 0.04}], dur)})
    else:
        kfs.extend([
            {'path': 'effects/#2/fieldOfView', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': t_rise, 'value': 0.0}, {'time': peak_t, 'value': fov}, {'time': t_decay, 'value': 0.0}], dur)},
            {'path': 'effects/#3/amount', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': t_rise, 'value': 0.0}, {'time': peak_t, 'value': rblur}, {'time': t_decay, 'value': 0.0}], dur)},
            {'path': 'effects/#4/aberrationRed', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': t_rise, 'value': 0.0}, {'time': peak_t, 'value': chroma}, {'time': t_decay, 'value': 0.0}], dur)},
            {'path': 'effects/#4/aberrationBlue', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': t_rise, 'value': 0.0}, {'time': peak_t, 'value': -chroma}, {'time': t_decay, 'value': 0.0}], dur)},
        ])
        if glow_peak > 0:
            kfs.append({'path': 'effects/#5/intensity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([{'time': t_rise, 'value': 0.0}, {'time': peak_t, 'value': glow_peak}, {'time': t_decay, 'value': 0.08}], dur)})

    return [{
        'type': 'footage',
        'name': 'impact_punch_main',
        'path': p['clip'],
        'time': 0.0,
        'out': round(dur, 4),
        'position': [cx, cy],
        'scale': [kick if peak_t <= 0.04 else 104.0, kick if peak_t <= 0.04 else 104.0],
        'motion_blur': True,
        **({'time_remap': True} if p['time_remap_keys'] else {}),
        'effects': effects,
        'keyframes': kfs,
    }]


def _expand_parallax_3d_scene(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = w / 1920.0
    z_bg = round(320.0 * scale_u, 2)
    z_ring = round(110.0 * scale_u, 2)
    z_clone = round(60.0 * scale_u, 2)
    z_front = round(-85.0 * scale_u, 2)
    zoom0 = round(1867.0 * scale_u, 2)
    pan_half = round(p['camera_pan_x'] * 0.5 * scale_u, 2)
    zoom_delta = round(p['camera_zoom_delta'] * scale_u, 2)
    layers = [
        {
            'type': 'footage',
            'name': 'bg_3d',
            'path': p['background'],
            'time': 0.0,
            'out': round(dur, 4),
            'three_d': True,
            'motion_blur': True,
            'position': [cx, cy, z_bg],
            'scale': [146.0, 146.0],
            'effects': [
                {'name': 'ec.stylize.motiontile', 'values': {'outputWidth': 150, 'outputHeight': 150, 'mirrorEdges': True}},
                {'name': 'ec.color.exposure', 'values': {'master/exposure': round(p['bg_exposure'], 3)}},
            ],
        }
    ]

    if p['orbit_rings']:
        fade_end = round(dur, 4)
        fade_in = round(min(0.18, dur * 0.15), 4)
        fade_out = round(max(fade_in + 0.05, dur * 0.86), 4)
        for name, color, sw, size_h in (
            ('orbit_back_secondary_3d', p['secondary_color'], round(7.0 * scale_u, 2), round(460.0 * (h / 1080.0), 2)),
            ('orbit_back_accent_3d', p['accent_color'], round(11.0 * scale_u, 2), round(420.0 * (h / 1080.0), 2)),
        ):
            layers.append({
                'type': 'shape',
                'kind': 'ellipse',
                'name': name,
                'three_d': True,
                'motion_blur': True,
                'size': [round(w * 1.08, 2), size_h],
                'position': [cx, round(h * 0.685, 2), z_ring],
                'rotation': 10.0,
                'fillType': 'none',
                'fillOpacity': 0.0,
                'stroke': color,
                'strokeWidth': max(1.5, sw),
                'effects': [{'name': 'Glow', 'values': {'threshold': 28.0, 'radius': 24.0, 'intensity': 1.4}}],
                'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': 0.0},
                    {'time': fade_in, 'value': 90.0},
                    {'time': fade_out, 'value': 90.0},
                    {'time': fade_end, 'value': 0.0},
                ], dur)}],
            })

    if p['subtitle']:
        sub_sz = round(max(14.0, min(36.0, min(w, h) * 0.026)))
        layers.append({
            'type': 'text',
            'name': 'parallax_subtitle',
            'motion_blur': True,
            'text': p['subtitle'],
            'size': sub_sz,
            'color': '#E0F2FE',
            'stroke_color': '#020617',
            'stroke_width': max(2.0, round(5.0 * scale_u, 1)),
            'justify': 'left',
            'position': [round(w * 0.046, 2), round(h * 0.165, 2)],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'position', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': [round(w * 0.046, 2), round(h * 0.165, 2)]},
                    {'time': dur, 'value': [round(w * 0.058, 2), round(h * 0.165, 2)]},
                ], dur)},
                {'path': 'opacity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': 0.0},
                    {'time': min(dur * 0.25, 0.10), 'value': 98.0},
                    {'time': max(dur * 0.5, dur - 0.22), 'value': 98.0},
                    {'time': dur, 'value': 0.0},
                ], dur)},
            ],
        })

    if p['title']:
        title_sz = round(max(22.0, min(84.0, min(w, h) * 0.065)))
        layers.append({
            'type': 'text',
            'name': 'parallax_title',
            'motion_blur': True,
            'text': p['title'],
            'size': title_sz,
            'color': '#F8FAFC',
            'stroke_color': '#020617',
            'stroke_width': max(2.0, round(6.0 * scale_u, 1)),
            'justify': 'left',
            'position': [round(w * 0.045, 2), round(h * 0.237, 2)],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'position', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': [round(w * 0.045, 2), round(h * 0.237, 2)]},
                    {'time': dur, 'value': [round(w * 0.057, 2), round(h * 0.237, 2)]},
                ], dur)},
                {'path': 'opacity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': 0.0},
                    {'time': min(dur * 0.25, 0.10), 'value': 100.0},
                    {'time': max(dur * 0.5, dur - 0.22), 'value': 100.0},
                    {'time': dur, 'value': 0.0},
                ], dur)},
            ],
        })

    if p['clones']:
        clone_dur = round(min(dur, 0.666667), 4)
        burst_t = round(clone_dur * 0.27, 4)
        for cname, col, shift_x in (
            ('clone_left_3d', p['accent_color'], round(-140.0 * scale_u, 2)),
            ('clone_right_3d', p['secondary_color'], round(90.0 * scale_u, 2)),
        ):
            r, g, b = [round(int(col[i:i + 2], 16) / 255.0, 3) for i in (1, 3, 5)]
            layers.append({
                'type': 'footage',
                'name': cname,
                'path': p['foreground'],
                'time': 0.0,
                'out': clone_dur,
                'three_d': True,
                'motion_blur': True,
                'position': [cx, cy, z_clone],
                'scale': [92.0, 92.0],
                'effects': [
                    {'name': 'ec.color.tint', 'values': {'black': [round(r * 0.25, 3), round(g * 0.25, 3), round(b * 0.35, 3), 1.0], 'white': [r, g, b, 1.0], 'amount': 92.0}},
                    {'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 42.0, 'radius': 20.0, 'intensity': 1.15}},
                ],
                'keyframes': [
                    {'path': 'position', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': [cx, cy, z_clone]},
                        {'time': burst_t, 'value': [round(cx + shift_x, 2), cy, z_clone]},
                        {'time': clone_dur, 'value': [cx, cy, z_clone]},
                    ], clone_dur)},
                    {'path': 'opacity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                        {'time': 0.0, 'value': 78.0},
                        {'time': clone_dur, 'value': 0.0},
                    ], clone_dur)},
                ],
            })

    layers.append({
        'type': 'footage',
        'name': 'fg_3d',
        'path': p['foreground'],
        'time': 0.0,
        'out': round(dur, 4),
        'three_d': True,
        'motion_blur': True,
        'position': [cx, cy, 0.0],
        'scale': [104.0, 104.0],
    })

    if p['orbit_rings']:
        fade_in = round(min(0.18, dur * 0.15), 4)
        fade_out = round(max(fade_in + 0.05, dur * 0.86), 4)
        layers.append({
            'type': 'shape',
            'kind': 'ellipse',
            'name': 'orbit_front_accent_3d',
            'three_d': True,
            'motion_blur': True,
            'size': [round(w * 1.02, 2), round(390.0 * (h / 1080.0), 2)],
            'position': [cx, round(h * 0.692, 2), z_front],
            'rotation': 10.0,
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': p['accent_color'],
            'strokeWidth': max(1.5, round(10.0 * scale_u, 2)),
            'masks': [{'shape': 'rect', 'rect': [round(-w * 0.625, 2), round(h * 0.055, 2), round(w * 1.25, 2), round(h * 0.39, 2)], 'mode': 'add'}],
            'effects': [{'name': 'Glow', 'values': {'threshold': 24.0, 'radius': 26.0, 'intensity': 1.55}}],
            'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                {'time': 0.0, 'value': 0.0},
                {'time': fade_in, 'value': 92.0},
                {'time': fade_out, 'value': 92.0},
                {'time': round(dur, 4), 'value': 0.0},
            ], dur)}],
        })

    layers.append({
        'type': 'camera',
        'name': 'cam_3d',
        'camera_type': 'twoNode',
        'preset': '35mm',
        'position': [round(cx - pan_half, 2), round(cy + 10.0 * (h / 1080.0), 2), -zoom0],
        'poi': [cx, cy, 0.0],
        'keyframes': [
            {'path': 'transform/position', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                {'time': 0.0, 'value': [round(cx - pan_half, 2), round(cy + 10.0 * (h / 1080.0), 2), -zoom0]},
                {'time': round(dur * 0.42, 4), 'value': [cx, cy, round(-zoom0 + zoom_delta * 0.5, 2)]},
                {'time': round(dur, 4), 'value': [round(cx + pan_half, 2), round(cy - 10.0 * (h / 1080.0), 2), round(-zoom0 + zoom_delta, 2)]},
            ], dur)},
            {'path': 'cameraOptions/zoom', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                {'time': 0.0, 'value': zoom0},
                {'time': round(dur, 4), 'value': round(zoom0 + zoom_delta, 2)},
            ], dur)},
        ],
    })
    return layers


def _expand_hero_ring_cutout(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    unit = min(w, h)
    scale_u = unit / 1080.0
    layers = []

    if p['background']:
        layers.append({
            'type': 'footage',
            'name': 'cutout_bg_plate',
            'path': p['background'],
            'time': 0.0,
            'out': round(dur, 4),
            'motion_blur': True,
            'position': [cx, cy],
            'effects': [
                {'name': 'ec.color.exposure', 'values': {'master/exposure': -0.65}},
            ],
            'keyframes': [{'path': 'transform/scale', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
                {'time': 0.0, 'value': [102.0, 102.0]},
                {'time': round(dur, 4), 'value': [108.0, 108.0]},
            ], dur)}],
        })

    ring_cx = round(w * (0.5 + p['fg_offset_x'] * 0.5), 2)
    ring_cy = round(h * (0.52 + p['fg_offset_y'] * 0.5), 2)
    base_d = round(unit * 0.72, 1)
    ring_specs = [
        ('ring_outer', base_d, round(base_d * 0.88, 1), p['accent_color'], 8.0, 1.0),
        ('ring_mid', round(base_d * 0.80, 1), round(base_d * 0.72, 1), p['secondary_color'], 5.5, -1.25),
        ('ring_inner', round(base_d * 0.62, 1), round(base_d * 0.56, 1), '#F8FAFC', 3.5, 1.65),
    ]
    fade_out = round(min(0.24, dur * 0.16), 3)
    out_keys = _fade_out_keys(dur, fade_out, start_op=92.0) if dur >= 0.4 else []
    for idx in range(p['ring_count']):
        rname, rw, rh, col, sw, dir_mul = ring_specs[idx]
        rot_end = round(p['ring_speed'] * dir_mul * dur, 2)
        kfs = [{'path': 'transform/rotation', 'interpolation': 'linear', 'keys': _clamp_monotone_keys([
            {'time': 0.0, 'value': round(idx * 22.0, 1)},
            {'time': round(dur, 4), 'value': round(idx * 22.0 + rot_end, 2)},
        ], dur)}]
        if out_keys:
            kfs.append({'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': out_keys})
        layers.append({
            'type': 'shape',
            'kind': 'ellipse',
            'name': rname,
            'motion_blur': True,
            'size': [rw, rh],
            'position': [ring_cx, ring_cy],
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': col,
            'strokeWidth': max(1.5, round(sw * scale_u, 2)),
            'effects': [{'name': 'Glow', 'values': {'threshold': 32.0, 'radius': 20.0, 'intensity': 1.25}}] if p['glow'] else [],
            'keyframes': kfs,
        })

    fg_fx = []
    fg_kfs = []
    if p['focus_pull_s'] > 0.04 and p['focus_pull_blur'] > 0.5:
        fg_fx.append({'name': 'ec.blur.gaussian', 'values': {'blurriness': p['focus_pull_blur'], 'dimensions': 0, 'repeatEdge': False}})
        fg_kfs.append({'path': 'effects/#1/blurriness', 'interpolation': 'easeOut', 'keys': _clamp_monotone_keys([
            {'time': 0.0, 'value': p['focus_pull_blur']},
            {'time': round(min(dur, p['focus_pull_s']), 4), 'value': 0.0},
        ], dur)})
    fg_cx = round(w * (0.5 + p['fg_offset_x']), 2)
    fg_cy = round(h * (0.5 + p['fg_offset_y']), 2)
    layers.append({
        'type': 'footage',
        'name': 'hero_foreground',
        'path': p['foreground'],
        'time': 0.0,
        'out': round(dur, 4),
        'motion_blur': True,
        'position': [fg_cx, fg_cy],
        'scale': [p['fg_scale'], p['fg_scale']],
        'effects': fg_fx,
        **({'keyframes': fg_kfs} if fg_kfs else {}),
    })

    if p['ring_count'] >= 2:
        front_d = round(base_d * 0.90, 1)
        layers.append({
            'type': 'shape',
            'kind': 'ellipse',
            'name': 'ring_front_arc',
            'motion_blur': True,
            'size': [front_d, round(front_d * 0.38, 1)],
            'position': [ring_cx, round(min(h * 0.86, ring_cy + unit * 0.19), 2)],
            'rotation': -8.0,
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': p['accent_color'],
            'strokeWidth': max(1.5, round(6.5 * scale_u, 2)),
            'masks': [{'shape': 'rect', 'rect': [round(-front_d * 0.6, 1), 0.0, round(front_d * 1.2, 1), round(front_d * 0.35, 1)], 'mode': 'add'}],
            'effects': [{'name': 'Glow', 'values': {'threshold': 28.0, 'radius': 22.0, 'intensity': 1.35}}] if p['glow'] else [],
            **({'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': out_keys}]} if out_keys else {}),
        })

    if p['title'] or p['subtitle']:
        t_sz = round(max(24.0, min(58.0, unit * 0.048)))
        s_sz = round(max(16.0, min(32.0, unit * 0.026)))
        has_t = bool(p['title'])
        has_s = bool(p['subtitle'])
        max_u = max(_text_visual_units(p['title']) * t_sz if has_t else 0.0, _text_visual_units(p['subtitle']) * s_sz if has_s else 0.0)
        box_w = round(min(w * 0.44, max(unit * 0.24, max_u + t_sz * 1.4)), 1)
        box_h = round((t_sz * 1.55 if has_t else 0.0) + (s_sz * 1.6 if has_s else 0.0) + 26.0, 1)
        bx = round(w * 0.055 + box_w * 0.5, 2)
        by = round(h * 0.11 + box_h * 0.5, 2)
        layers.append({
            'type': 'shape',
            'kind': 'rounded',
            'name': 'hero_badge_bg',
            'size': [box_w, box_h],
            'position': [bx, by],
            'fill': p['bg_color'],
            'fillOpacity': 84.0,
            'stroke': p['accent_color'],
            'strokeWidth': 2.0,
            'styles': ['dropShadow'],
            **({'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': out_keys}]} if out_keys else {}),
        })
        if has_t:
            ty = round(by - (s_sz * 0.55 if has_s else 0.0) + t_sz * 0.22, 2)
            layers.append({
                'type': 'text',
                'name': 'hero_title',
                'text': p['title'],
                'size': t_sz,
                'color': '#F8FAFC',
                'stroke_color': '#020617',
                'stroke_width': max(1.5, round(t_sz * 0.05, 1)),
                'justify': 'center',
                'position': [bx, ty],
                **({'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': out_keys}]} if out_keys else {}),
            })
        if has_s:
            sy = round(by + (t_sz * 0.65 if has_t else 0.0) + s_sz * 0.25, 2)
            layers.append({
                'type': 'text',
                'name': 'hero_subtitle',
                'text': p['subtitle'],
                'size': s_sz,
                'color': p['accent_color'],
                'stroke': False,
                'stroke_width': 0.0,
                'justify': 'center',
                'position': [bx, sy],
                **({'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easeOut', 'keys': out_keys}]} if out_keys else {}),
            })
    return layers


def _expand_editorial_card(p, w, h, dur):
    unit = min(w, h)
    panels = p['panels']
    margin_x = w * p['margin_ratio']
    margin_y = h * p['margin_ratio']
    has_header = bool(p['header'])
    hdr_h = round(max(36.0, min(64.0, unit * 0.056)), 1) if has_header else 0.0
    gap = p['gap_px']
    avail_w = max(120.0, w - 2.0 * margin_x - gap * (panels - 1))
    panel_w = round(avail_w / panels, 2)
    top_y = margin_y + (hdr_h + 18.0 if has_header else 0.0)
    panel_h = round(max(80.0, h - top_y - margin_y), 2)
    cy = round(top_y + panel_h * 0.5, 2)

    fade_out = round(min(0.26, dur * 0.16), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.4 else []
    anim = p['animate_in']
    layers = []

    if has_header:
        h_sz = round(max(18.0, hdr_h * 0.54))
        h_pw = round(min(w * 0.84, max(hdr_h * 2.8, (_text_visual_units(p['header']) + 2.0) * h_sz)), 1)
        h_cx = round(w * 0.5, 2)
        h_cy = round(margin_y + hdr_h * 0.5, 2)
        layers.append({
            'type': 'shape',
            'kind': 'rounded',
            'name': 'ed_header_bg',
            'size': [h_pw, hdr_h],
            'position': [h_cx, h_cy],
            'fill': p['badge_bg'],
            'fillOpacity': 88.0,
            'stroke': p['accent_color'],
            'strokeWidth': 2.0,
            'styles': ['dropShadow'],
            **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
        })
        layers.append({
            'type': 'text',
            'name': 'ed_header_text',
            'text': p['header'],
            'size': h_sz,
            'color': '#F8FAFC',
            'stroke': False,
            'stroke_width': 0.0,
            'justify': 'center',
            'position': [h_cx, round(h_cy + h_sz * 0.34, 2)],
            **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
        })

    for idx in range(panels):
        px = round(margin_x + panel_w * 0.5 + idx * (panel_w + gap), 2)
        stagger_t = round(min(dur * 0.35, idx * min(0.06, anim * 0.25)), 4)
        kfs = [{
            'path': 'transform/scale',
            'interpolation': 'easyEaseOut',
            'keys': _clamp_monotone_keys([
                {'time': stagger_t, 'value': [92.0, 92.0]},
                {'time': min(dur, round(stagger_t + anim, 4)), 'value': [100.0, 100.0]},
            ], dur),
        }]
        if out_keys:
            kfs.append({'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'})
        layers.append({
            'type': 'shape',
            'kind': 'rounded',
            'name': f'ed_panel_frame_{idx}',
            'size': [panel_w, panel_h],
            'position': [px, cy],
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': p['border_color'],
            'strokeWidth': p['border_width'],
            'styles': ['dropShadow'],
            'effects': [{'name': 'Glow', 'values': {'threshold': 55.0, 'radius': 18.0, 'intensity': 1.0}}] if p['glow'] else [],
            'keyframes': kfs,
        })
        if idx < len(p['labels']):
            lbl = p['labels'][idx]
            lbl_sz = round(max(15.0, min(30.0, unit * 0.026)))
            pill_h = round(lbl_sz * 1.7, 1)
            pill_w = round(min(panel_w * 0.86, max(pill_h * 2.0, (_text_visual_units(lbl) + 1.6) * lbl_sz)), 1)
            badge_cx = round(px - panel_w * 0.5 + pill_w * 0.5 + p['border_width'] + 10.0, 2)
            badge_cy = round(cy + panel_h * 0.5 - pill_h * 0.5 - p['border_width'] - 10.0, 2)
            layers.append({
                'type': 'shape',
                'kind': 'rounded',
                'name': f'ed_label_bg_{idx}',
                'size': [pill_w, pill_h],
                'position': [badge_cx, badge_cy],
                'fill': p['badge_bg'],
                'fillOpacity': 88.0,
                'stroke': p['accent_color'],
                'strokeWidth': 1.5,
                **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
            })
            layers.append({
                'type': 'text',
                'name': f'ed_label_text_{idx}',
                'text': lbl,
                'size': lbl_sz,
                'color': '#F8FAFC',
                'stroke': False,
                'stroke_width': 0.0,
                'justify': 'center',
                'position': [badge_cx, round(badge_cy + lbl_sz * 0.34, 2)],
                **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
            })
    return layers


def _rot_pt(cx, cy, dx, dy, deg):
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    return [round(cx + dx * c - dy * s, 2), round(cy + dx * s + dy * c, 2)]


def _expand_frosted_glass_tag(p, w, h, dur):
    unit = min(w, h)
    has_kicker = bool(p['kicker'])
    t_sz = round(max(18.0, min(72.0, unit * (0.0255 if has_kicker else 0.0235))))
    k_sz = round(max(12.0, t_sz * 0.64))
    dot_d = round(max(8.0, t_sz * 0.50), 1)
    dot_lead = round(dot_d * 2.1, 1)
    txt_left_off = round(dot_d * 3.4, 1)

    text_w = max(
        _text_visual_units(p['title']) * t_sz,
        (_text_visual_units(p['kicker']) * k_sz) if has_kicker else 0.0,
    )
    box_w = round(min(w * 0.72, max(unit * 0.20, txt_left_off + text_w + t_sz * 1.25)), 1)
    box_h = round((t_sz * 2.30 + k_sz * 1.55) if has_kicker else (t_sz * 2.55), 1)

    corner = p['corner']
    if corner == 'custom' and p['position']:
        cx, cy = w * p['position'][0], h * p['position'][1]
    elif corner == 'top_left':
        cx = max(box_w * 0.5 + w * 0.05, w * 0.21)
        cy = max(box_h * 0.5 + h * 0.08, h * 0.125)
    elif corner == 'top_right':
        cx = min(w - box_w * 0.5 - w * 0.05, w * 0.79)
        cy = max(box_h * 0.5 + h * 0.08, h * 0.125)
    elif corner == 'bottom_left':
        cx = max(box_w * 0.5 + w * 0.05, w * 0.22)
        cy = min(h - box_h * 0.5 - h * 0.12, h * 0.78)
    else:
        cx = min(w - box_w * 0.5 - w * 0.05, w * 0.78)
        cy = min(h - box_h * 0.5 - h * 0.12, h * 0.78)
    cx, cy = round(cx, 2), round(cy, 2)

    dark = p['theme_mode'] == 'dark'
    bg_fill = '#16181E' if dark else '#FFFFFF'
    bg_op = 66.0 if dark else 74.0
    rim_col = '#FFFFFF'
    rim_op = 48.0 if dark else 92.0
    outer_col = '#94A3B8' if dark else '#64748B'
    outer_op = 22.0 if dark else 28.0
    title_col = '#F8FAFC' if dark else '#18202C'
    kicker_col = '#CBD5E1' if dark else '#475569'
    tilt = p['tilt_deg']

    ain = p['animate_in']
    aout = p['animate_out']
    op_keys = []
    if ain > 0.01 and dur > ain + 0.05:
        op_keys.extend([{'time': 0.0, 'value': 0.0}, {'time': ain, 'value': 100.0}])
    else:
        op_keys.append({'time': 0.0, 'value': 100.0})
    if aout > 0.01 and dur > ain + aout + 0.05:
        op_keys.extend([{'time': round(dur - aout, 4), 'value': 100.0}, {'time': round(dur, 4), 'value': 0.0}])
    op_keys = _clamp_monotone_keys(op_keys, dur)

    dy_float = round(max(8.0, unit * 0.011), 1)

    def _motion_kfs(px, py):
        kfs = [{'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'}]
        if ain > 0.01 and dur > ain + 0.05:
            pos_keys = [{'time': 0.0, 'value': [px, round(py + dy_float, 2)]}, {'time': ain, 'value': [px, py]}]
            if aout > 0.01 and dur > ain + aout + 0.05:
                pos_keys.extend([
                    {'time': round(dur - aout, 4), 'value': [px, py]},
                    {'time': round(dur, 4), 'value': [px, round(py - dy_float * 0.55, 2)]},
                ])
            kfs.append({'path': 'transform/position', 'keys': _clamp_monotone_keys(pos_keys, dur), 'interpolation': 'easyEaseOut'})
        return kfs

    left_edge = -box_w * 0.5
    dot_pos = _rot_pt(cx, cy, left_edge + dot_lead, 0.0, tilt)
    kicker_pos = _rot_pt(cx, cy, left_edge + txt_left_off, round(-t_sz * 0.34, 2), tilt)
    title_dy = round(t_sz * 0.68, 2) if has_kicker else round(t_sz * 0.34, 2)
    title_pos = _rot_pt(cx, cy, left_edge + txt_left_off, title_dy, tilt)
    rim_w = max(1.5, round(unit * 0.0015, 2))

    layers = [
        {
            'type': 'shape',
            'kind': 'rounded',
            'name': 'fg_glass_outer_rim',
            'size': [round(box_w + 2.0, 1), round(box_h + 2.0, 1)],
            'position': [cx, cy],
            'rotation': tilt,
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': outer_col,
            'strokeOpacity': outer_op,
            'strokeWidth': max(1.5, rim_w),
            'styles': ['dropShadow'],
            'keyframes': _motion_kfs(cx, cy),
        },
        {
            'type': 'shape',
            'kind': 'rounded',
            'name': 'fg_glass_bg',
            'size': [box_w, box_h],
            'position': [cx, cy],
            'rotation': tilt,
            'fill': bg_fill,
            'fillOpacity': bg_op,
            'stroke': rim_col,
            'strokeOpacity': rim_op,
            'strokeWidth': rim_w,
            'keyframes': _motion_kfs(cx, cy),
        },
        {
            'type': 'shape',
            'kind': 'ellipse',
            'name': 'fg_glass_dot',
            'size': [dot_d, dot_d],
            'position': dot_pos,
            'rotation': tilt,
            'fill': p['swatch_color'],
            'fillOpacity': 95.0,
            'stroke': '#FFFFFF',
            'strokeOpacity': 82.0,
            'strokeWidth': max(1.0, round(unit * 0.001, 2)),
            'keyframes': _motion_kfs(dot_pos[0], dot_pos[1]),
        },
    ]
    if has_kicker:
        layers.append({
            'type': 'text',
            'name': 'fg_glass_kicker',
            'text': p['kicker'],
            'size': k_sz,
            'color': kicker_col,
            'stroke': False,
            'stroke_width': 0.0,
            'justify': 'left',
            'position': kicker_pos,
            'rotation': tilt,
            'keyframes': _motion_kfs(kicker_pos[0], kicker_pos[1]),
        })
    layers.append({
        'type': 'text',
        'name': 'fg_glass_title',
        'text': p['title'],
        'size': t_sz,
        'color': title_col,
        'stroke': False,
        'stroke_width': 0.0,
        'justify': 'left',
        'position': title_pos,
        'rotation': tilt,
        'keyframes': _motion_kfs(title_pos[0], title_pos[1]),
    })
    return layers


def _expand_portal_mirror_composite(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    poly_px = [[round(nx * w, 2), round(ny * h, 2)] for nx, ny in p['portal_quad']]
    fpx = round(p['feather_px'] * scale_u, 2)
    is_enter = p['mode'] == 'enter'
    t0 = round(p['cross_start'], 4)
    t1 = round(p['cross_end'], 4)
    tr, tg, tb = _hex_to_rgb01(p['glass_tint'])
    dur_r = round(dur, 4)

    def _matte(name):
        return {
            'type': 'solid',
            'name': name,
            'color': '#FFFFFF',
            'masks': [{'vertices': poly_px, 'closed': True, 'mode': 'add', 'feather': fpx, 'featherFalloff': 'smooth'}],
        }

    layers = [
        {
            'type': 'footage',
            'name': 'portal_bg_plate',
            'path': p['background'],
            'time': 0.0,
            'out': dur_r,
            'position': [cx, cy],
        }
    ]

    if p['reflection']:
        refl_op = (
            [{'time': 0.0, 'value': 28.0}, {'time': t0, 'value': 26.0}, {'time': t1, 'value': 10.0}, {'time': dur_r, 'value': 6.0}]
            if is_enter
            else [{'time': 0.0, 'value': 6.0}, {'time': t0, 'value': 12.0}, {'time': t1, 'value': 28.0}, {'time': dur_r, 'value': 22.0}]
        )
        layers.append({
            'type': 'footage',
            'name': 'portal_reflection',
            'path': p['foreground'],
            'time': 0.0,
            'out': dur_r,
            'position': [cx, cy],
            'scale': [-96.0, 96.0],
            'blend_mode': 'Screen',
            'effects': [
                {'name': 'ec.color.tint', 'values': {
                    'black': [round(tr * 0.25, 4), round(tg * 0.25, 4), round(tb * 0.25, 4), 1.0],
                    'white': [tr, tg, tb, 1.0],
                    'amount': 35.0,
                }},
            ],
            'track_matte': {'layer': 'portal_matte_refl', 'kind': 'alpha'},
            'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys(refl_op, dur_r)}],
        })
        layers.append(_matte('portal_matte_refl'))

    in_fx = [
        {'name': 'ec.color.tint', 'values': {
            'black': [round(tr * 0.15, 4), round(tg * 0.15, 4), round(tb * 0.15, 4), 1.0],
            'white': [tr, tg, tb, 1.0],
            'amount': round(p['glass_tint_amount'], 2),
        }},
    ]
    if p['glass_blur'] > 0.1:
        in_fx.append({'name': 'ec.blur.gaussian', 'values': {'blurriness': round(p['glass_blur'], 2), 'dimensions': 0, 'repeatEdge': False}})
    in_op = (
        [{'time': 0.0, 'value': 92.0}, {'time': t0, 'value': 88.0}, {'time': t1, 'value': 0.0}]
        if is_enter
        else [{'time': 0.0, 'value': 0.0}, {'time': t0, 'value': 22.0}, {'time': t1, 'value': 92.0}]
    )
    in_sc = (
        [{'time': 0.0, 'value': [100.0, 100.0]}, {'time': t1, 'value': [93.0, 93.0]}]
        if is_enter
        else [{'time': t0, 'value': [93.0, 93.0]}, {'time': dur_r, 'value': [100.0, 100.0]}]
    )
    layers.append({
        'type': 'footage',
        'name': 'portal_actor_inside',
        'path': p['foreground'],
        'time': 0.0,
        'out': dur_r,
        'position': [cx, cy],
        'motion_blur': True,
        'effects': in_fx,
        'track_matte': {'layer': 'portal_matte_in', 'kind': 'alpha'},
        'keyframes': [
            {'path': 'transform/opacity', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys(in_op, dur_r)},
            {'path': 'transform/scale', 'interpolation': 'easyEaseOut', 'keys': _clamp_monotone_keys(in_sc, dur_r)},
        ],
    })
    layers.append(_matte('portal_matte_in'))

    out_op = (
        [{'time': 0.0, 'value': 100.0}, {'time': t0, 'value': 98.0}, {'time': t1, 'value': 0.0}]
        if is_enter
        else [{'time': 0.0, 'value': 0.0}, {'time': t0, 'value': 18.0}, {'time': t1, 'value': 100.0}]
    )
    layers.append({
        'type': 'footage',
        'name': 'portal_actor_outside',
        'path': p['foreground'],
        'time': 0.0,
        'out': dur_r,
        'position': [cx, cy],
        'motion_blur': True,
        'track_matte': {'layer': 'portal_matte_out', 'kind': 'alphaInverted'},
        'keyframes': [{'path': 'transform/opacity', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys(out_op, dur_r)}],
    })
    layers.append(_matte('portal_matte_out'))

    if p['sheen']:
        t_mid = round((t0 + t1) * 0.5, 4)
        sheen_op = _clamp_monotone_keys([
            {'time': t0, 'value': 0.0},
            {'time': t_mid, 'value': 26.0},
            {'time': t1, 'value': 0.0},
        ], dur_r)
        layers.append({
            'type': 'solid',
            'name': 'portal_glass_sheen',
            'color': '#E6F4FF',
            'blend_mode': 'Screen',
            'effects': [{'name': 'Linear Wipe', 'values': {'completion': 100.0, 'angle': -35.0, 'feather': round(60.0 * scale_u, 1)}}],
            'track_matte': {'layer': 'portal_matte_sheen', 'kind': 'alpha'},
            'keyframes': [
                {'path': 'effects/#1/completion', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys([
                    {'time': t0, 'value': 100.0},
                    {'time': t1, 'value': 0.0},
                ], dur_r)},
                {'path': 'transform/opacity', 'interpolation': 'easyEase', 'keys': sheen_op},
            ],
        })
        layers.append(_matte('portal_matte_sheen'))

    return layers


def _expand_ghost_clone_echo(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    dur_r = round(dur, 4)
    layers = []
    if p['background']:
        layers.append({
            'type': 'footage',
            'name': 'echo_bg_plate',
            'path': p['background'],
            'time': 0.0,
            'out': dur_r,
            'position': [cx, cy],
        })

    n = p['clones']
    for k in range(n, 0, -1):
        t_start = round(min(max(0.0, dur_r - 0.05), k * p['step_delay']), 4)
        col = _lerp_hex(p['tint_color'], p['secondary_color'], (k - 1) / max(1, n - 1))
        tr, tg, tb = _hex_to_rgb01(col)
        op = round(max(8.0, p['peak_opacity'] * (0.72 ** (k - 1))), 2)
        sc = round(max(40.0, min(180.0, 100.0 + k * p['scale_step'])), 2)
        dx = round(k * p['spread_x'] * scale_u, 2)
        dy = round(k * p['spread_y'] * scale_u, 2)
        fan_t = round(min(dur_r, t_start + min(0.24, dur_r * 0.28)), 4)
        hold_t = round(min(dur_r - 0.02, max(fan_t + 0.02, dur_r * 0.80)), 4)
        fx = [
            {'name': 'ec.color.tint', 'values': {
                'black': [round(tr * 0.22, 4), round(tg * 0.22, 4), round(tb * 0.28, 4), 1.0],
                'white': [tr, tg, tb, 1.0],
                'amount': 82.0,
            }},
            {'name': 'ec.blur.gaussian', 'values': {'blurriness': round(k * 1.4, 2), 'dimensions': 0, 'repeatEdge': False}},
        ]
        if p['glow']:
            fx.append({'name': 'ec.stylize.glow', 'values': {'based': 1, 'threshold': 45.0, 'radius': 18.0, 'intensity': 0.95}})
        op_keys = _clamp_monotone_keys([
            {'time': 0.0, 'value': 0.0},
            {'time': max(0.005, round(t_start + 0.03, 4)), 'value': op},
            {'time': hold_t, 'value': round(op * 0.85, 2)},
            {'time': dur_r, 'value': 0.0},
        ], dur_r)
        layers.append({
            'type': 'footage',
            'name': f'echo_clone_{k}',
            'path': p['foreground'],
            'time': t_start,
            'in': t_start,
            'out': dur_r,
            'position': [cx, cy],
            'scale': [sc, sc],
            'blend_mode': p['blend_mode'],
            'motion_blur': True,
            'effects': fx,
            'keyframes': [
                {'path': 'transform/position', 'interpolation': 'easyEaseOut', 'keys': _clamp_monotone_keys([
                    {'time': t_start, 'value': [cx, cy]},
                    {'time': fan_t, 'value': [round(cx + dx, 2), round(cy + dy, 2)]},
                ], dur_r)},
                {'path': 'transform/opacity', 'interpolation': 'easyEase', 'keys': op_keys},
            ],
        })

    layers.append({
        'type': 'footage',
        'name': 'echo_hero_fg',
        'path': p['foreground'],
        'time': 0.0,
        'out': dur_r,
        'position': [cx, cy],
        'scale': [100.0, 100.0],
        'opacity': 100.0,
        'motion_blur': True,
    })
    return layers


def _expand_match_cut_mask_wipe(p, w, h, dur):
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    scale_u = min(w, h) / 1080.0
    dur_r = round(dur, 4)
    base_map = {'left_to_right': -90.0, 'right_to_left': 90.0, 'bottom_to_top': 0.0, 'top_to_bottom': 180.0}
    wipe_angle = round(base_map[p['direction']] + p['angle_deg'], 2)
    feather = round(p['feather_px'] * scale_u, 2)
    zb = round(100.0 + p['zoom_bridge'], 2)

    sweep_pts = {
        'left_to_right': ([round(-w * 0.12, 2), cy], [round(w * 1.12, 2), cy]),
        'right_to_left': ([round(w * 1.12, 2), cy], [round(-w * 0.12, 2), cy]),
        'bottom_to_top': ([cx, round(h * 1.12, 2)], [cx, round(-h * 0.12, 2)]),
        'top_to_bottom': ([cx, round(-h * 0.12, 2)], [cx, round(h * 1.12, 2)]),
    }
    start_pt, end_pt = sweep_pts[p['direction']]

    layers = [
        {
            'type': 'footage',
            'name': 'wipe_clip_a',
            'path': p['clip_a'],
            'time': 0.0,
            'out': dur_r,
            'position': [cx, cy],
            'motion_blur': True,
            'keyframes': [
                {'path': 'transform/scale', 'interpolation': 'easyEaseIn', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': [100.0, 100.0]},
                    {'time': dur_r, 'value': [zb, zb]},
                ], dur_r)},
            ],
        },
        {
            'type': 'footage',
            'name': 'wipe_clip_b',
            'path': p['clip_b'],
            'time': 0.0,
            'out': dur_r,
            'position': [cx, cy],
            'motion_blur': True,
            'effects': [{'name': 'Linear Wipe', 'values': {'completion': 100.0, 'angle': wipe_angle, 'feather': feather}}],
            'keyframes': [
                {'path': 'effects/#1/completion', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': 100.0},
                    {'time': dur_r, 'value': 0.0},
                ], dur_r)},
                {'path': 'transform/scale', 'interpolation': 'easyEaseOut', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': [zb, zb]},
                    {'time': dur_r, 'value': [100.0, 100.0]},
                ], dur_r)},
            ],
        },
    ]

    if p['edge_glow_opacity'] > 0.5:
        seam_rot = round(p['angle_deg'] + (0.0 if p['direction'] in ('left_to_right', 'right_to_left') else 90.0), 2)
        t_mid = round(dur_r * 0.5, 4)
        layers.append({
            'type': 'shape',
            'kind': 'rect',
            'name': 'wipe_seam_sheen',
            'size': [max(16.0, round(48.0 * scale_u, 1)), round(max(w, h) * 1.5, 1)],
            'position': start_pt,
            'rotation': seam_rot,
            'fill': p['edge_glow_color'],
            'fillOpacity': 85.0,
            'blend_mode': 'Screen',
            'effects': [{'name': 'ec.blur.gaussian', 'values': {'blurriness': 22.0, 'dimensions': 0, 'repeatEdge': False}}],
            'keyframes': [
                {'path': 'transform/position', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': start_pt},
                    {'time': dur_r, 'value': end_pt},
                ], dur_r)},
                {'path': 'transform/opacity', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': 0.0},
                    {'time': t_mid, 'value': round(p['edge_glow_opacity'], 2)},
                    {'time': dur_r, 'value': 0.0},
                ], dur_r)},
            ],
        })

    if p['wiper']:
        layers.append({
            'type': 'footage',
            'name': 'wipe_foreground_wiper',
            'path': p['wiper'],
            'time': 0.0,
            'out': dur_r,
            'position': start_pt,
            'motion_blur': True,
            'keyframes': [
                {'path': 'transform/position', 'interpolation': 'easyEase', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': start_pt},
                    {'time': dur_r, 'value': end_pt},
                ], dur_r)},
            ],
        })

    return layers


def _expand_zone_matte_motion(p, w, h, dur):
    """Pixel-locked moving text switching colors across static graphic zones via Null rig & Alpha Track Mattes."""
    k = min(w, h) / 1080.0
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    font_sz = p['size'] or round(min(w, h) * 0.24, 1)
    sw = round(p['stroke_width'] * k, 2)
    text_cy = round(cy + font_sz * 0.34, 2)
    span_x = round(w * 0.36, 2)
    span_y = round(h * 0.30, 2)

    if p['motion_direction'] == 'left_to_right':
        p0, p1 = [round(cx - span_x, 2), cy], [round(cx + span_x, 2), cy]
    elif p['motion_direction'] == 'right_to_left':
        p0, p1 = [round(cx + span_x, 2), cy], [round(cx - span_x, 2), cy]
    else:
        p0, p1 = [cx, round(cy + span_y, 2)], [cx, round(cy - span_y, 2)]

    rig_kfs = [{
        'path': 'transform/position',
        'keys': [
            {'time': 0.0, 'value': p0, 'ease': [{'side': 'out', 'speed': 0.0, 'influence': 72.0}]},
            {'time': round(dur, 4), 'value': p1, 'ease': [{'side': 'in', 'speed': 0.0, 'influence': 72.0}]},
        ],
        'interpolation': 'easyEase',
    }]

    def _zone_shapes(suffix):
        if p['backdrop_style'] == 'diamond_stripe':
            diam_sz = round(min(w, h) * 0.68, 1)
            bar_w = round(max(44.0, 96.0 * k), 1)
            z1 = {
                'type': 'shape', 'kind': 'rect', 'name': f'zm_zone1_{suffix}',
                'size': [diam_sz, diam_sz], 'position': [cx, cy], 'rotation': 45.0,
                'fillType': 'none', 'fillOpacity': 0.0, 'stroke': p['zone1_bg'],
                'strokeOpacity': 100.0, 'strokeWidth': sw,
            }
            z2 = {
                'type': 'shape', 'kind': 'rect', 'name': f'zm_zone2_{suffix}',
                'size': [bar_w, round(h * 0.96, 1)], 'position': [round(cx + w * 0.14, 2), cy],
                'fill': p['zone2_bg'], 'fillOpacity': 100.0, 'strokeWidth': 0.0,
            }
        elif p['backdrop_style'] == 'vertical_bars':
            bw = round(w * 0.16, 1)
            z1 = {
                'type': 'shape', 'kind': 'rect', 'name': f'zm_zone1_{suffix}',
                'size': [bw, round(h * 0.94, 1)], 'position': [round(cx - w * 0.14, 2), cy],
                'fill': p['zone1_bg'], 'fillOpacity': 100.0, 'strokeWidth': 0.0,
            }
            z2 = {
                'type': 'shape', 'kind': 'rect', 'name': f'zm_zone2_{suffix}',
                'size': [bw, round(h * 0.94, 1)], 'position': [round(cx + w * 0.14, 2), cy],
                'fill': p['zone2_bg'], 'fillOpacity': 100.0, 'strokeWidth': 0.0,
            }
        else:
            band_w = round(max(70.0, 140.0 * k), 1)
            z1 = {
                'type': 'shape', 'kind': 'rect', 'name': f'zm_zone1_{suffix}',
                'size': [band_w, round(h * 1.45, 1)], 'position': [round(cx - w * 0.10, 2), cy],
                'rotation': 28.0, 'fill': p['zone1_bg'], 'fillOpacity': 100.0, 'strokeWidth': 0.0,
            }
            z2 = {
                'type': 'shape', 'kind': 'rect', 'name': f'zm_zone2_{suffix}',
                'size': [band_w, round(h * 1.45, 1)], 'position': [round(cx + w * 0.12, 2), cy],
                'rotation': 28.0, 'fill': p['zone2_bg'], 'fillOpacity': 100.0, 'strokeWidth': 0.0,
            }
        return z1, z2

    z1_matte, z2_matte = _zone_shapes('matte')
    z1_vis, z2_vis = _zone_shapes('vis')

    def _text_copy(name, color, matte_name=None):
        layer = {
            'type': 'text', 'name': name, 'text': p['text'], 'size': font_sz,
            'color': color, 'stroke': False, 'stroke_width': 0.0, 'justify': 'center',
            'position': [cx, text_cy], 'parent': {'layer': 'MotionRig', 'compensate': True},
        }
        if matte_name:
            layer['track_matte'] = {'layer': matte_name, 'kind': 'alpha'}
        return layer

    return [
        {'type': 'null', 'name': 'MotionRig', 'position': [cx, cy], 'keyframes': rig_kfs},
        z2_matte,
        _text_copy('zm_text_zone2', p['zone2_color'], z2_matte['name']),
        z1_matte,
        _text_copy('zm_text_zone1', p['zone1_color'], z1_matte['name']),
        _text_copy('zm_text_base', p['base_color'], None),
        z1_vis,
        z2_vis,
    ]


def _expand_fancy_callout(p, w, h, dur):
    """3-phase variety/neon callout packaging (In -> Loop -> Out) with curated high-contrast styles."""
    k = min(w, h) / 1080.0
    unit = min(w, h)
    font_sz = p['size'] or round(max(34.0, min(118.0, unit * 0.078)), 1)
    cx, cy = round(w * 0.5, 2), round(h * p['position_y'] + font_sz * 0.34, 2)
    t_in = min(float(p['in_duration']), dur * 0.55)
    t_out = min(float(p['out_duration']), max(0.08, dur - t_in - 0.04))
    t_out0 = round(max(t_in + 0.02, dur - t_out), 4)

    presets = {
        'gold_glow': {
            'color': '#FDE047', 'stroke_color': '#92400E', 'stroke_width': 6.0,
            'glow': {'based': 1, 'threshold': 46.0, 'radius': 24.0, 'intensity': 0.90},
        },
        'cyan_neon': {
            'color': '#FFFFFF', 'stroke_color': '#06B6D4', 'stroke_width': 5.0,
            'glow': {'based': 1, 'threshold': 38.0, 'radius': 28.0, 'intensity': 1.25},
        },
        'variety_stroke': {
            'color': '#E5A95C', 'stroke_color': '#E6392A', 'stroke_width': 9.0,
            'glow': {'based': 1, 'threshold': 60.0, 'radius': 16.0, 'intensity': 0.55},
        },
        'neon_bevel': {
            'color': '#FFFFFF', 'stroke_color': '#3B82F6', 'stroke_width': 5.5,
            'glow': {'based': 1, 'threshold': 36.0, 'radius': 34.0, 'intensity': 1.35},
        },
    }
    st = presets[p['style']]
    kfs = []
    anims = []
    use_3d = abs(p['tilt_y_deg']) > 0.1

    if p['in_anim'] == 'slingshot_pop':
        kfs.append({'path': 'transform/scale', 'keys': [
            {'time': 0.0, 'value': [0.0, 0.0, 100.0]},
            {'time': round(t_in * 0.62, 4), 'value': [116.0, 116.0, 100.0]},
            {'time': round(t_in, 4), 'value': [100.0, 100.0, 100.0]},
        ], 'interpolation': 'easyEaseOut'})
        kfs.append({'path': 'transform/opacity', 'keys': [
            {'time': 0.0, 'value': 0.0},
            {'time': round(min(t_in * 0.35, 0.12), 4), 'value': 100.0},
        ], 'interpolation': 'easeOut'})
    elif p['in_anim'] == 'blur_slide_left':
        dx = round(w * 0.16, 2)
        p_start = [round(cx + dx, 2), cy, 0.0] if use_3d else [round(cx + dx, 2), cy]
        p_rest = [cx, cy, 0.0] if use_3d else [cx, cy]
        kfs.append({'path': 'transform/position', 'keys': [
            {'time': 0.0, 'value': p_start, 'ease': [{'side': 'out', 'speed': 0.0, 'influence': 85.0}]},
            {'time': round(t_in, 4), 'value': p_rest, 'ease': [{'side': 'in', 'speed': 0.0, 'influence': 85.0}]},
        ], 'interpolation': 'easyEase'})
        kfs.append({'path': 'transform/opacity', 'keys': [
            {'time': 0.0, 'value': 0.0}, {'time': round(t_in * 0.5, 4), 'value': 100.0},
        ], 'interpolation': 'easeOut'})
    elif p['in_anim'] == 'curtain_open':
        anims.append({'name': 'curtain', 'properties': {'opacity': 0.0, 'tracking': -42.0}, 'selector': {'based_on': 1, 'shape': 5}})
        kfs.append({'path': 'text/animators/#1/selectors/#1/start',
                    'keys': [{'time': 0.0, 'value': 0.0}, {'time': round(t_in, 4), 'value': 100.0}],
                    'interpolation': 'easeOut'})
    else:
        kfs.append({'path': 'transform/scale', 'keys': [
            {'time': 0.0, 'value': [165.0, 165.0, 100.0], 'ease': [{'side': 'out', 'speed': 0.0, 'influence': 88.0}]},
            {'time': round(t_in, 4), 'value': [100.0, 100.0, 100.0], 'ease': [{'side': 'in', 'speed': 0.0, 'influence': 88.0}]},
        ], 'interpolation': 'easyEase'})

    exprs = {}
    if p['loop_anim'] == 'gentle_bounce':
        exprs['transform/position'] = (
            f'var u = Math.max(0, time - {t_in:.3f}); '
            f'value + [0, Math.sin(u * Math.PI * 2.0) * {round(5.0 * k, 2):.2f}'
            + (', 0]' if use_3d else ']')
        )
    elif p['loop_anim'] == 'wave_sway':
        exprs['transform/rotation'] = 'value + Math.sin(time * 4.2) * 2.4'
    elif p['loop_anim'] == 'pulse_glow':
        exprs['effects/#1/intensity'] = 'value + Math.sin(time * 6.0) * 0.25'

    if p['out_anim'] == 'pop_down':
        kfs.append({'path': 'transform/scale', 'keys': [
            {'time': t_out0, 'value': [100.0, 100.0, 100.0]},
            {'time': round(dur, 4), 'value': [72.0, 72.0, 100.0]},
        ], 'interpolation': 'easeIn'})
    elif p['out_anim'] == 'slide_out' and p['in_anim'] != 'blur_slide_left':
        p_rest = [cx, cy, 0.0] if use_3d else [cx, cy]
        p_exit = [round(cx - w * 0.14, 2), cy, 0.0] if use_3d else [round(cx - w * 0.14, 2), cy]
        kfs.append({'path': 'transform/position', 'keys': [
            {'time': t_out0, 'value': p_rest}, {'time': round(dur, 4), 'value': p_exit},
        ], 'interpolation': 'easeIn'})

    has_op = any(kf['path'] == 'transform/opacity' for kf in kfs)
    if has_op:
        for kf in kfs:
            if kf['path'] == 'transform/opacity':
                if t_out0 > kf['keys'][-1]['time'] + 0.01:
                    kf['keys'].append({'time': t_out0, 'value': 100.0})
                kf['keys'].append({'time': round(dur, 4), 'value': 0.0})
    else:
        kfs.append({'path': 'transform/opacity', 'keys': [
            {'time': t_out0, 'value': 100.0}, {'time': round(dur, 4), 'value': 0.0},
        ], 'interpolation': 'easeIn'})

    if use_3d:
        kfs.append({'path': 'transform/rotationY', 'keys': [
            {'time': 0.0, 'value': float(p['tilt_y_deg'])},
        ], 'interpolation': 'linear'})

    main_layer = {
        'type': 'text',
        'name': 'fc_callout_title',
        'text': p['text'],
        'size': font_sz,
        'color': st['color'],
        'stroke': True,
        'stroke_color': st['stroke_color'],
        'stroke_width': round(st['stroke_width'] * k, 2),
        'stroke_over_fill': False,
        'justify': 'center',
        'position': [cx, cy, 0.0] if use_3d else [cx, cy],
        'three_d': use_3d,
        'motion_blur': (p['in_anim'] == 'blur_slide_left' or use_3d),
        'styles': ['dropShadow'],
        'effects': [{'name': 'ec.stylize.glow', 'values': st['glow']}],
        'text_animators': anims,
        'keyframes': kfs,
        'expressions': exprs,
    }
    layers = [main_layer]
    if p['subtitle']:
        sub_sz = round(max(18.0, font_sz * 0.42), 1)
        sub_y = round(cy + font_sz * 0.72, 2)
        layers.append({
            'type': 'text',
            'name': 'fc_callout_sub',
            'text': p['subtitle'],
            'size': sub_sz,
            'color': '#F4F1EA',
            'stroke': True,
            'stroke_color': '#0A0A0C',
            'stroke_width': round(max(2.0, 3.0 * k), 2),
            'justify': 'center',
            'position': [cx, sub_y],
            'styles': ['dropShadow'],
            'keyframes': [{'path': 'transform/opacity', 'keys': _fade_out_keys(dur, min(0.3, dur * 0.2)), 'interpolation': 'easeIn'}],
        })
    return layers


def _expand_two_tier_keyword_callout(p, w, h, dur):
    """Single-rail two-tier editorial phrase: Tier-1 solid highlight pill + Tier-2 dashed underline."""
    unit = min(w, h)
    font_sz = round(max(28.0, min(86.0, unit * 0.056)), 1)
    text = p['text']
    total_units = max(1.0, _text_visual_units(text))
    total_w = min(w * 0.86, total_units * font_sz)
    is_left = (p['align'] == 'left')
    margin_x = round(w * 0.08, 2)
    cy = round(h * p['position_y'], 2)
    text_x = margin_x if is_left else round(w * 0.5, 2)
    left_edge = margin_x if is_left else (w * 0.5 - total_w * 0.5)
    t_in = round(min(0.24, dur * 0.22), 3)
    out_keys = _fade_out_keys(dur, min(0.25, dur * 0.18)) if dur >= 0.4 else []
    op_keys = [{'time': 0.0, 'value': 0.0}, {'time': t_in, 'value': 100.0}, *out_keys]

    layers = [{
        'type': 'shape', 'kind': 'rounded', 'name': 'kw2_backdrop',
        'size': [round(total_w + font_sz * 1.1, 1), round(font_sz * 1.75, 1)],
        'position': [round(left_edge + total_w * 0.5, 2), cy],
        'fill': '#F8FAFC', 'fillOpacity': 92.0, 'stroke': '#E2E8F0', 'strokeWidth': 2.0,
        'keyframes': [{'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'}],
    }]

    def _span_box(sub):
        if not sub:
            return None
        pos = text.find(sub)
        if pos < 0:
            return None
        frac0 = _text_visual_units(text[:pos]) / total_units
        frac_w = max(0.08, _text_visual_units(sub) / total_units)
        return round(left_edge + total_w * (frac0 + frac_w * 0.5), 2), round(max(font_sz, total_w * frac_w + font_sz * 0.3), 1)

    t1 = _span_box(p['tier1_text'])
    if t1 is not None:
        cx1, w1 = t1
        layers.append({
            'type': 'shape', 'kind': 'rounded', 'name': 'kw2_tier1_pill',
            'size': [w1, round(font_sz * 1.18, 1)],
            'position': [cx1, cy],
            'fill': p['accent_color'], 'fillOpacity': 88.0, 'strokeWidth': 0.0,
            'keyframes': [
                {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [0.0, 100.0]}, {'time': t_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
                {'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'},
            ],
        })

    t2 = _span_box(p['tier2_text'])
    if t2 is not None:
        cx2, w2 = t2
        n_dash = max(3, min(8, round(w2 / max(12.0, font_sz * 0.45))))
        seg_w = round((w2 / n_dash) * 0.65, 1)
        dash_y = round(cy + font_sz * 0.66, 2)
        x_start = cx2 - w2 * 0.5 + seg_w * 0.5
        step = w2 / n_dash
        for di in range(n_dash):
            layers.append({
                'type': 'shape', 'kind': 'rect', 'name': f'kw2_tier2_dash_{di + 1}',
                'size': [seg_w, max(4.0, round(font_sz * 0.11, 1))],
                'position': [round(x_start + di * step, 2), dash_y],
                'fill': p['underline_color'], 'fillOpacity': 95.0, 'strokeWidth': 0.0,
                'keyframes': [{'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'}],
            })

    highlights = []
    for m in re.finditer(r'(\d+(?:\.\d+)?)(年|月|日|元|%|°C|万|亿|s|x)?', text):
        s_i, e_i = m.span(1)
        if e_i > s_i:
            highlights.append({'start': s_i, 'end': e_i, 'color': p['underline_color']})

    blur_glow = round(float(p['shadow_blur']), 1)
    layers.append({
        'type': 'text', 'name': 'kw2_text', 'text': text,
        'size': font_sz, 'color': p['text_color'],
        'stroke': False, 'stroke_width': 0.0,
        'justify': p['align'], 'position': [text_x, round(cy + font_sz * 0.34, 2)],
        'styles': ['dropShadow'],
        'effects': [{'name': 'ec.stylize.glow', 'values': {'threshold': 85.0, 'radius': blur_glow, 'intensity': 0.25}}],
        'keyframes': [{'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'}],
        **({'highlights': highlights} if highlights else {}),
    })
    return layers


def _expand_vertical_chapter_rail(p, w, h, dur):
    """Top-side vertical frosted progress rail with animated fill and chapter label."""
    rail_w = max(14, round(min(w, h) * 0.022))
    rail_h = round(h * 0.22)
    margin_x = round(w * 0.045, 2)
    margin_y = round(h * 0.08, 2)
    is_left = (p['side'] == 'left')
    cx = round(margin_x + rail_w * 0.5, 2) if is_left else round(w - margin_x - rail_w * 0.5, 2)
    cy = round(margin_y + rail_h * 0.5, 2)
    comp_start = round((1.0 - p['progress_start']) * 100.0, 2)
    comp_end = round((1.0 - p['progress_end']) * 100.0, 2)
    out_keys = _fade_out_keys(dur, min(0.25, dur * 0.16)) if dur >= 0.4 else []

    layers = [
        {
            'type': 'shape', 'kind': 'rounded', 'name': 'vrail_track',
            'size': [rail_w, rail_h], 'position': [cx, cy],
            'fill': p['bg_color'], 'fillOpacity': p['bg_opacity'],
            'stroke': '#CBD5E1', 'strokeWidth': 1.5,
            **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
        },
        {
            'type': 'shape', 'kind': 'rounded', 'name': 'vrail_fill',
            'size': [rail_w, rail_h], 'position': [cx, cy],
            'fill': p['accent_color'], 'fillOpacity': 95.0, 'strokeWidth': 0.0,
            'effects': [{'name': 'Linear Wipe', 'values': {'completion': comp_start, 'angle': 180.0, 'feather': 0.0}}],
            'keyframes': [
                {'path': 'effects/#1/completion', 'keys': [{'time': 0.0, 'value': comp_start}, {'time': round(dur, 4), 'value': comp_end}], 'interpolation': 'linear'},
                *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
            ],
        },
    ]
    lbl_sz = round(max(18.0, min(38.0, min(w, h) * 0.028)), 1)
    lbl_x = round((cx + rail_w * 0.9) if is_left else (cx - rail_w * 0.9), 2)
    layers.append({
        'type': 'text', 'name': 'vrail_label', 'text': p['label'],
        'size': lbl_sz, 'color': p['label_color'],
        'stroke': True, 'stroke_color': '#FFFFFF', 'stroke_width': 2.0,
        'justify': 'left' if is_left else 'right',
        'position': [lbl_x, round(margin_y + lbl_sz * 1.05, 2)],
        'styles': ['dropShadow'],
        **({'keyframes': [{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}]} if out_keys else {}),
    })
    return layers


def _expand_reaction_circle_pip(p, w, h, dur):
    """Transparent-center circular white-bordered reaction ring with optional comic badge."""
    unit = min(w, h)
    diam = round(unit * p['diameter_ratio'])
    mx, my = round(w * 0.055, 2), round(h * 0.065, 2)
    is_left = p['corner'].endswith('left')
    is_top = p['corner'].startswith('top')
    cx = round(mx + diam * 0.5, 2) if is_left else round(w - mx - diam * 0.5, 2)
    cy = round(my + diam * 0.5, 2) if is_top else round(h - my - diam * 0.5, 2)
    pop_in = round(min(0.24, dur * 0.2), 3)
    out_keys = _fade_out_keys(dur, min(0.26, dur * 0.18)) if dur >= 0.4 else []

    layers = [{
        'type': 'shape', 'kind': 'ellipse', 'name': 'reaction_ring',
        'size': [diam, diam], 'position': [cx, cy],
        'fillType': 'none', 'fillOpacity': 0.0,
        'stroke': p['border_color'], 'strokeWidth': p['border_width'],
        'styles': ['dropShadow'],
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [72.0, 72.0]}, {'time': pop_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    }]
    if p['badge']:
        b_sz = round(max(20.0, min(52.0, diam * 0.22)), 1)
        bx = round(cx + diam * 0.36, 2)
        by = round(cy - diam * 0.36, 2)
        layers.append({
            'type': 'text', 'name': 'reaction_badge', 'text': p['badge'],
            'size': b_sz, 'color': p['badge_color'],
            'stroke': True, 'stroke_color': '#0A0A0C', 'stroke_width': max(2.0, round(b_sz * 0.1, 1)),
            'justify': 'center', 'position': [bx, round(by + b_sz * 0.34, 2)],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [0.0, 0.0]}, {'time': pop_in, 'value': [115.0, 115.0]}, {'time': round(min(dur, pop_in + 0.08), 3), 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
                *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
            ],
        })
    return layers


def _eval_ease_out_pair(keys, fallback, t):
    if not keys or len(keys) < 2:
        return [float(fallback[0]), float(fallback[1])]
    t0, t1 = float(keys[0]['time']), float(keys[-1]['time'])
    v0, v1 = keys[0]['value'], keys[-1]['value']
    if t1 <= t0 + 1e-9 or t <= t0:
        u = 0.0
    elif t >= t1:
        u = 1.0
    else:
        raw_u = (float(t) - t0) / (t1 - t0)
        u = 1.0 - (1.0 - raw_u) ** 3
    return [
        float(v0[0]) + (float(v1[0]) - float(v0[0])) * u,
        float(v0[1]) + (float(v1[1]) - float(v0[1])) * u,
    ]


def subject_interleave_plane_transforms(p, w, h, dur):
    """Shared static and parallax keyframe transforms for subject_interleave_stage expansion and audit."""
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    dur_r = round(float(dur), 4)
    depth = float(p.get('parallax_depth', 0.0))
    use_parallax = depth > 1e-4 and dur_r >= 0.05

    cam_motion = str(p.get('camera_motion', 'push'))
    s0 = round(float(p.get('rig_scale_start', 100.0)), 2)
    s1 = round(float(p.get('rig_scale_end', 108.0)), 2)
    rig_has_scale = cam_motion != 'static' and abs(s1 - s0) >= 0.05
    rig_has_drift = cam_motion == 'drift'
    rig_dx = round(w * 0.015, 2) if rig_has_drift else 0.0
    rig_dy = round(h * 0.012, 2) if rig_has_drift else 0.0

    rig = {
        'position': [cx, cy],
        'position_keys': (
            [
                {'time': 0.0, 'value': [round(cx - rig_dx, 2), round(cy + rig_dy, 2)]},
                {'time': dur_r, 'value': [round(cx + rig_dx, 2), round(cy - rig_dy, 2)]},
            ]
            if rig_has_drift else None
        ),
        'scale': [s0, s0] if rig_has_scale else [100.0, 100.0],
        'scale_keys': (
            [{'time': 0.0, 'value': [s0, s0]}, {'time': dur_r, 'value': [s1, s1]}]
            if rig_has_scale else None
        ),
    }

    bg_s1 = round(100.0 + 3.0 * depth, 2)
    bg_dx = round(w * 0.008 * depth, 2)
    background = {
        'position': [cx, cy],
        'position_keys': (
            [
                {'time': 0.0, 'value': [round(cx + bg_dx, 2), cy]},
                {'time': dur_r, 'value': [round(cx - bg_dx, 2), cy]},
            ]
            if use_parallax else None
        ),
        'scale': [100.0, 100.0],
        'scale_keys': (
            [{'time': 0.0, 'value': [100.0, 100.0]}, {'time': dur_r, 'value': [bg_s1, bg_s1]}]
            if use_parallax else None
        ),
    }

    mid_s1 = round(100.0 + 6.5 * depth, 2)
    mid_dx = round(w * 0.022 * depth, 2)
    hx = round(w * float(p.get('headline_image_x', 0.5)), 2)
    hy_img = round(h * float(p.get('headline_image_y', 0.5)), 2)
    headline_image = {
        'position': [hx, hy_img],
        'position_keys': (
            [
                {'time': 0.0, 'value': [round(hx - mid_dx, 2), hy_img]},
                {'time': dur_r, 'value': [round(hx + mid_dx, 2), hy_img]},
            ]
            if use_parallax else None
        ),
        'scale': [100.0, 100.0],
        'scale_keys': (
            [{'time': 0.0, 'value': [100.0, 100.0]}, {'time': dur_r, 'value': [mid_s1, mid_s1]}]
            if use_parallax else None
        ),
    }

    fg_sc = round(float(p.get('fg_scale', 100.0)), 2)
    fg_s1 = round(fg_sc * (1.0 + 0.095 * depth), 2)
    fg_dx = round(w * 0.012 * depth, 2)
    foreground = {
        'position': [cx, cy],
        'position_keys': (
            [
                {'time': 0.0, 'value': [cx, cy]},
                {'time': dur_r, 'value': [round(cx - fg_dx, 2), cy]},
            ]
            if use_parallax else None
        ),
        'scale': [fg_sc, fg_sc],
        'scale_keys': (
            [{'time': 0.0, 'value': [fg_sc, fg_sc]}, {'time': dur_r, 'value': [fg_s1, fg_s1]}]
            if use_parallax else None
        ),
    }

    return {
        'width': w,
        'height': h,
        'duration': dur_r,
        'center': [cx, cy],
        'use_parallax': use_parallax,
        'mid_s1': mid_s1,
        'mid_dx': mid_dx,
        'rig': rig,
        'background': background,
        'headline_image': headline_image,
        'foreground': foreground,
    }


def eval_subject_interleave_plane(transforms, plane_name, t):
    """Evaluate composition-space [px, py] and [sx, sy] (%) for a plane at time t under interleave_rig."""
    plane = transforms[plane_name]
    rig = transforms['rig']
    rig_pos0 = _eval_ease_out_pair(rig['position_keys'], rig['position'], 0.0)
    rig_pos_t = _eval_ease_out_pair(rig['position_keys'], rig['position'], t)
    rig_sc0 = _eval_ease_out_pair(rig['scale_keys'], rig['scale'], 0.0)
    rig_sc_t = _eval_ease_out_pair(rig['scale_keys'], rig['scale'], t)
    r_sx = rig_sc_t[0] / rig_sc0[0] if abs(rig_sc0[0]) > 1e-6 else 1.0
    r_sy = rig_sc_t[1] / rig_sc0[1] if abs(rig_sc0[1]) > 1e-6 else 1.0

    loc_pos_t = _eval_ease_out_pair(plane['position_keys'], plane['position'], t)
    loc_sc_t = _eval_ease_out_pair(plane['scale_keys'], plane['scale'], t)
    return {
        'position': [
            round(rig_pos_t[0] + (loc_pos_t[0] - rig_pos0[0]) * r_sx, 4),
            round(rig_pos_t[1] + (loc_pos_t[1] - rig_pos0[1]) * r_sy, 4),
        ],
        'scale': [
            round(loc_sc_t[0] * r_sx, 4),
            round(loc_sc_t[1] * r_sy, 4),
        ],
    }


def _expand_subject_interleave_stage(p, w, h, dur):
    """Master-rigged subject cutout + behind-subject headline/ring + front-torso ring interleave & kicker."""
    planes = subject_interleave_plane_transforms(p, w, h, dur)
    cx, cy = planes['center']
    unit = min(w, h)
    dur_r = planes['duration']
    use_parallax = planes['use_parallax']

    rig_kfs = []
    if planes['rig']['scale_keys']:
        rig_kfs.append({
            'path': 'transform/scale',
            'keys': planes['rig']['scale_keys'],
            'interpolation': 'easeOut',
        })
    if planes['rig']['position_keys']:
        rig_kfs.append({
            'path': 'transform/position',
            'keys': planes['rig']['position_keys'],
            'interpolation': 'easeOut',
        })

    layers = [{
        'type': 'null',
        'name': 'interleave_rig',
        'position': planes['rig']['position'],
        **({'keyframes': rig_kfs} if rig_kfs else {}),
    }]

    if p['background']:
        bg_tf = planes['background']
        bg_layer = {
            'type': 'footage',
            'name': 'interleave_bg',
            'path': p['background'],
            'time': 0.0,
            'out': dur_r,
            'position': bg_tf['position'],
            'parent': {'layer': 'interleave_rig'},
        }
        if use_parallax:
            bg_layer['keyframes'] = [
                {'path': 'transform/scale', 'keys': bg_tf['scale_keys'], 'interpolation': 'easeOut'},
                {'path': 'transform/position', 'keys': bg_tf['position_keys'], 'interpolation': 'easeOut'},
            ]
        layers.append(bg_layer)

    ring_cx = cx
    ring_cy = round(h * 0.46, 2)
    ring_d = round(unit * 0.64, 1)
    ring_rot_kfs = []
    if abs(p['ring_speed']) >= 0.1:
        ring_rot_kfs.append({
            'path': 'transform/rotation',
            'keys': [{'time': 0.0, 'value': 0.0}, {'time': dur_r, 'value': round(p['ring_speed'] * dur, 2)}],
        })

    if p['ring_count'] >= 1:
        layers.append({
            'type': 'shape',
            'kind': 'ellipse',
            'name': 'interleave_back_ring',
            'size': [ring_d, ring_d],
            'position': [ring_cx, ring_cy],
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': p['accent_color'],
            'strokeWidth': max(4.0, round(unit * 0.008, 1)),
            'dash': [max(16.0, round(unit * 0.04, 1)), max(10.0, round(unit * 0.025, 1))],
            'parent': {'layer': 'interleave_rig'},
            'styles': ['outerGlow'],
            **({'keyframes': ring_rot_kfs} if ring_rot_kfs else {}),
        })

    h_in = round(min(0.28, dur * 0.2), 3)
    h_out = _fade_out_keys(dur, min(0.26, dur * 0.16)) if dur >= 0.5 else []

    if p['headline']:
        h_sz = round(max(44.0, min(180.0, unit * 0.13)), 1)
        hy = round(h * p['headline_y'] + h_sz * 0.34, 2)
        hl_kfs = [
            {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': h_in, 'value': 100.0}, *h_out], dur_r), 'interpolation': 'easeOut'},
        ]
        if use_parallax:
            mid_s1 = planes['mid_s1']
            mid_dx = planes['mid_dx']
            hl_kfs.extend([
                {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [100.0, 100.0]}, {'time': dur_r, 'value': [mid_s1, mid_s1]}], 'interpolation': 'easeOut'},
                {'path': 'transform/position', 'keys': [{'time': 0.0, 'value': [round(cx - mid_dx, 2), hy]}, {'time': dur_r, 'value': [round(cx + mid_dx, 2), hy]}], 'interpolation': 'easeOut'},
            ])
        layers.append({
            'type': 'text',
            'name': 'interleave_mid_headline',
            'text': p['headline'],
            'size': h_sz,
            'color': p['text_color'],
            'justify': 'center',
            'position': [cx, hy],
            'parent': {'layer': 'interleave_rig'},
            'styles': ['dropShadow'],
            'keyframes': hl_kfs,
        })

    if p.get('headline_image'):
        hl_img_tf = planes['headline_image']
        img_kfs = [
            {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': h_in, 'value': 100.0}, *h_out], dur_r), 'interpolation': 'easeOut'},
        ]
        if use_parallax:
            img_kfs.extend([
                {'path': 'transform/scale', 'keys': hl_img_tf['scale_keys'], 'interpolation': 'easeOut'},
                {'path': 'transform/position', 'keys': hl_img_tf['position_keys'], 'interpolation': 'easeOut'},
            ])
        layers.append({
            'type': 'footage',
            'name': 'interleave_mid_headline_img',
            'path': p['headline_image'],
            'time': 0.0,
            'out': dur_r,
            'position': hl_img_tf['position'],
            'parent': {'layer': 'interleave_rig'},
            'keyframes': img_kfs,
        })

    fg_tf = planes['foreground']
    fg_layer = {
        'type': 'footage',
        'name': 'interleave_fg',
        'path': p['foreground'],
        'time': 0.0,
        'out': dur_r,
        'position': fg_tf['position'],
        'scale': fg_tf['scale'],
        'parent': {'layer': 'interleave_rig'},
    }
    if use_parallax:
        fg_layer['keyframes'] = [
            {'path': 'transform/scale', 'keys': fg_tf['scale_keys'], 'interpolation': 'easeOut'},
            {'path': 'transform/position', 'keys': fg_tf['position_keys'], 'interpolation': 'easeOut'},
        ]
    layers.append(fg_layer)

    if p['ring_count'] >= 2 or (p['ring_count'] == 1 and p['interleave_split'] > 0.05):
        split_y = round(h * p['interleave_split'], 2)
        layers.append({
            'type': 'shape',
            'kind': 'ellipse',
            'name': 'interleave_front_ring',
            'size': [ring_d, ring_d],
            'position': [ring_cx, ring_cy],
            'fillType': 'none',
            'fillOpacity': 0.0,
            'stroke': p['accent_color'],
            'strokeWidth': max(4.0, round(unit * 0.008, 1)),
            'dash': [max(16.0, round(unit * 0.04, 1)), max(10.0, round(unit * 0.025, 1))],
            'parent': {'layer': 'interleave_rig'},
            'styles': ['outerGlow'],
            'track_matte': {'layer': 'interleave_front_matte', 'kind': 'alpha'},
            **({'keyframes': ring_rot_kfs} if ring_rot_kfs else {}),
        })
        layers.append({
            'type': 'solid',
            'name': 'interleave_front_matte',
            'color': '#FFFFFF',
            'parent': {'layer': 'interleave_rig'},
            'masks': [{
                'vertices': [[0.0, split_y], [float(w), split_y], [float(w), float(h)], [0.0, float(h)]],
                'closed': True,
                'mode': 'add',
                'feather': 6.0,
            }],
        })

    if p['kicker']:
        k_sz = round(max(20.0, min(64.0, unit * 0.042)), 1)
        ky = round(h * 0.80, 2)
        bw = round(min(w * 0.78, max(200.0, len(p['kicker']) * k_sz * 0.92 + k_sz * 2.0)), 1)
        bh = round(k_sz * 2.05, 1)
        layers.append({
            'type': 'shape',
            'kind': 'rounded',
            'name': 'interleave_kicker_pill',
            'size': [bw, bh],
            'cornerRadius': round(bh * 0.5, 1),
            'position': [cx, ky],
            'fill': '#0A0A0C',
            'fillOpacity': 84.0,
            'stroke': p['accent_color'],
            'strokeWidth': 2.5,
            'parent': {'layer': 'interleave_rig'},
            'styles': ['dropShadow'],
        })
        layers.append({
            'type': 'text',
            'name': 'interleave_kicker_text',
            'text': p['kicker'],
            'size': k_sz,
            'color': p['text_color'],
            'justify': 'center',
            'position': [cx, round(ky + k_sz * 0.34, 2)],
            'parent': {'layer': 'interleave_rig'},
        })
    return layers


def _expand_progressive_split_reveal(p, w, h, dur):
    """Progressive N-panel vertical/horizontal split-screen reveal using composition-space solid mattes."""
    clips = [p['clip_1'], p['clip_2']]
    if p['clip_3']:
        clips.append(p['clip_3'])
    if p['clip_4']:
        clips.append(p['clip_4'])
    n = len(clips)
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    dur_r = round(dur, 4)
    is_vert = p['layout'] == 'vertical_strips'
    labels = p['labels']
    layers = []

    for idx, clip_path in enumerate(clips):
        t0 = round(min(max(0.0, dur - 0.12), idx * p['stagger']), 4)
        t1 = round(min(dur_r, t0 + p['reveal_dur']), 4)
        if t1 <= t0:
            t1 = round(min(dur_r, t0 + 0.05), 4)

        if is_vert:
            x0 = round(w * (idx / n), 2)
            x1 = round(w * ((idx + 1) / n), 2)
            y0, y1 = 0.0, float(h)
            start_pos = [cx, round(cy + p['slide_px'] * (1 if idx % 2 == 0 else -1), 2)]
        else:
            x0, x1 = 0.0, float(w)
            y0 = round(h * (idx / n), 2)
            y1 = round(h * ((idx + 1) / n), 2)
            start_pos = [round(cx + p['slide_px'] * (1 if idx % 2 == 0 else -1), 2), cy]

        op_keys = _clamp_monotone_keys(
            ([{'time': 0.0, 'value': 0.0}, {'time': t0, 'value': 0.0}, {'time': t1, 'value': 100.0}]
             if t0 > 0.01 else [{'time': 0.0, 'value': 0.0}, {'time': t1, 'value': 100.0}]),
            dur_r,
        )
        pos_keys = _clamp_monotone_keys(
            ([{'time': t0, 'value': start_pos}, {'time': t1, 'value': [cx, cy]}]
             if p['slide_px'] > 0.5 else [{'time': 0.0, 'value': [cx, cy]}]),
            dur_r,
        )
        matte_name = f'split_matte_{idx + 1}'
        layers.append({
            'type': 'footage',
            'name': f'split_clip_{idx + 1}',
            'path': clip_path,
            'time': 0.0,
            'out': dur_r,
            'position': [cx, cy],
            'track_matte': {'layer': matte_name, 'kind': 'alpha'},
            'keyframes': [
                {'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'},
                *([{'path': 'transform/position', 'keys': pos_keys, 'interpolation': 'easyEaseOut'}] if p['slide_px'] > 0.5 else []),
            ],
        })
        layers.append({
            'type': 'solid',
            'name': matte_name,
            'color': '#FFFFFF',
            'masks': [{'vertices': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], 'closed': True, 'mode': 'add', 'feather': 0.0}],
        })

        if idx < len(labels) and labels[idx]:
            lsz = round(max(20.0, min(46.0, min(w, h) * 0.036)), 1)
            lx = round((x0 + x1) * 0.5, 2)
            ly = round(y1 - lsz * 1.4, 2) if is_vert else round((y0 + y1) * 0.5 + lsz * 0.34, 2)
            layers.append({
                'type': 'text',
                'name': f'split_label_{idx + 1}',
                'text': labels[idx],
                'size': lsz,
                'color': '#F4F1EA',
                'stroke': True,
                'stroke_color': '#0A0A0C',
                'stroke_width': max(2.0, round(lsz * 0.1, 1)),
                'justify': 'center',
                'position': [lx, ly],
                'styles': ['dropShadow'],
                'keyframes': [{'path': 'transform/opacity', 'keys': op_keys, 'interpolation': 'easeOut'}],
            })

    if p['divider_width'] > 0.2:
        for idx in range(1, n):
            t0 = round(min(max(0.0, dur - 0.12), idx * p['stagger']), 4)
            t1 = round(min(dur_r, t0 + p['reveal_dur'] * 0.7), 4)
            if t1 <= t0:
                t1 = round(min(dur_r, t0 + 0.04), 4)
            div_op = _clamp_monotone_keys(
                ([{'time': 0.0, 'value': 0.0}, {'time': t0, 'value': 0.0}, {'time': t1, 'value': 100.0}]
                 if t0 > 0.01 else [{'time': 0.0, 'value': 0.0}, {'time': t1, 'value': 100.0}]),
                dur_r,
            )
            if is_vert:
                dx = round(w * (idx / n), 2)
                dsize, dpos = [p['divider_width'], float(h)], [dx, cy]
            else:
                dy = round(h * (idx / n), 2)
                dsize, dpos = [float(w), p['divider_width']], [cx, dy]
            layers.append({
                'type': 'shape',
                'kind': 'rect',
                'name': f'split_divider_{idx}',
                'size': dsize,
                'position': dpos,
                'fill': p['divider_color'],
                'strokeWidth': 0.0,
                'keyframes': [{'path': 'transform/opacity', 'keys': div_op, 'interpolation': 'easeOut'}],
            })
    return layers


def _expand_text_video_knockout(p, w, h, dur):
    """Display text alpha track-matte filled with live video, optional poster backdrop and outline."""
    cx, cy = round(w * 0.5, 2), round(h * p['position_y'], 2)
    unit = min(w, h)
    dur_r = round(dur, 4)
    sz = p['size'] if p['size'] is not None else round(max(64.0, min(320.0, unit * 0.24)), 1)
    text_y = round(cy + sz * 0.34, 2)
    fade_in = round(min(0.28, dur * 0.18), 3)
    out_keys = _fade_out_keys(dur, min(0.28, dur * 0.18)) if dur >= 0.5 else []

    layers = []
    if p['bg_opacity'] > 0.5:
        layers.append({
            'type': 'solid',
            'name': 'knockout_backdrop',
            'color': p['bg_color'],
            'opacity': p['bg_opacity'],
        })

    z0, z1 = round(p['zoom_start'], 2), round(p['zoom_end'], 2)
    fill_kfs = [
        {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': fade_in, 'value': 100.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
    ]
    if abs(z1 - z0) >= 0.05:
        fill_kfs.append({
            'path': 'transform/scale',
            'keys': [{'time': 0.0, 'value': [z0, z0]}, {'time': dur_r, 'value': [z1, z1]}],
            'interpolation': 'easeOut',
        })
    layers.append({
        'type': 'footage',
        'name': 'knockout_fill_video',
        'path': p['video'],
        'time': 0.0,
        'out': dur_r,
        'position': [round(w * 0.5, 2), round(h * 0.5, 2)],
        'track_matte': {'layer': 'knockout_matte_text', 'kind': 'alpha'},
        'keyframes': fill_kfs,
    })
    layers.append({
        'type': 'text',
        'name': 'knockout_matte_text',
        'text': p['text'],
        'size': sz,
        'color': '#FFFFFF',
        'justify': 'center',
        'position': [cx, text_y],
    })
    if p['stroke_width'] > 0.2:
        layers.append({
            'type': 'text',
            'name': 'knockout_outline',
            'text': p['text'],
            'size': sz,
            'color': '#FFFFFF',
            'fillOpacity': 0.0,
            'stroke': True,
            'stroke_color': p['stroke_color'],
            'stroke_width': p['stroke_width'],
            'justify': 'center',
            'position': [cx, text_y],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': fade_in, 'value': 100.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
            ],
        })
    if p['subtitle']:
        sub_sz = round(max(20.0, min(56.0, sz * 0.24)), 1)
        layers.append({
            'type': 'text',
            'name': 'knockout_subtitle',
            'text': p['subtitle'],
            'size': sub_sz,
            'color': p['subtitle_color'],
            'justify': 'center',
            'position': [cx, round(cy + sz * 0.85, 2)],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': fade_in, 'value': 100.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
            ],
        })
    return layers


def _expand_editorial_title(p, w, h, dur):
    """Borderless contemporary magazine/cinema title: hairline rule, kicker, oversized display text, no box/glow."""
    unit = min(w, h)
    dur_r = round(dur, 4)
    title_sz = round(max(36.0, min(124.0, unit * 0.088)), 1)
    kicker_sz = round(max(16.0, min(28.0, unit * 0.022)), 1)
    sub_sz = round(max(18.0, min(36.0, title_sz * 0.34)), 1)
    margin_x = round(max(64.0, w * 0.075), 2)
    align = p['align']
    if align == 'left':
        anchor_x = margin_x
    elif align == 'right':
        anchor_x = round(w - margin_x, 2)
    else:
        anchor_x = round(w * 0.5, 2)

    cy = round(h * p['position_y'], 2)
    t_in = round(min(0.45, dur * 0.28), 3)
    fade_out = round(min(0.32, dur * 0.18), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.5 else []

    rule_w = round(w * p['rule_width_ratio'], 2)
    if align == 'left':
        rule_x = round(anchor_x + rule_w * 0.5, 2)
    elif align == 'right':
        rule_x = round(anchor_x - rule_w * 0.5, 2)
    else:
        rule_x = anchor_x

    layers = []
    # Hairline rule (no card box, no border, no neon glow)
    rule_y = round(cy - title_sz * 0.92, 2)
    layers.append({
        'type': 'shape',
        'kind': 'rect',
        'name': 'editorial_hairline',
        'size': [rule_w, 2.0],
        'position': [rule_x, rule_y],
        'fill': p['accent_color'],
        'fillOpacity': 100.0,
        'strokeWidth': 0.0,
        'keyframes': [
            {'path': 'transform/scale', 'keys': [{'time': 0.0, 'value': [0.0, 100.0]}, {'time': t_in, 'value': [100.0, 100.0]}], 'interpolation': 'easyEaseOut'},
            *([{'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'}] if out_keys else []),
        ],
    })

    if p['kicker']:
        layers.append({
            'type': 'text',
            'name': 'editorial_kicker',
            'text': p['kicker'],
            'size': kicker_sz,
            'font_role': 'mono',
            'color': p['accent_color'],
            'justify': align,
            'position': [anchor_x, round(rule_y - kicker_sz * 0.65, 2)],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': round(t_in * 0.85, 3), 'value': 95.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
            ],
        })

    title_preset = 'trackingIn' if p['tracking_expand'] else 'fadeUpCharacters'
    title_kfs = [
        {
            'path': 'text/animators/#1/selectors/#1/offset',
            'keys': [{'time': 0.0, 'value': -100.0}, {'time': round(min(0.7, dur * 0.42), 3), 'value': 100.0}],
            'interpolation': 'easyEaseOut',
        },
        {'path': 'transform/position', 'keys': [{'time': 0.0, 'value': [anchor_x, round(cy + 26.0, 2)]}, {'time': t_in, 'value': [anchor_x, cy]}], 'interpolation': 'easyEaseOut'},
    ]
    if out_keys:
        title_kfs.append({'path': 'transform/opacity', 'keys': out_keys, 'interpolation': 'easeOut'})
    layers.append({
        'type': 'text',
        'name': 'editorial_title_main',
        'text': p['title'],
        'size': title_sz,
        'font_role': p.get('_font_role') or 'serif',
        'color': p['text_color'],
        'justify': align,
        'position': [anchor_x, cy],
        'styles': ['dropShadow'],
        'text_preset': title_preset,
        'keyframes': title_kfs,
    })

    if p['subtitle']:
        sub_y = round(cy + title_sz * 0.68, 2)
        sub_in = round(min(dur * 0.55, t_in + 0.16), 3)
        layers.append({
            'type': 'text',
            'name': 'editorial_subtitle',
            'text': p['subtitle'],
            'size': sub_sz,
            'color': p['text_color'],
            'justify': align,
            'position': [anchor_x, sub_y],
            'styles': ['dropShadow'],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': sub_in, 'value': 84.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
            ],
        })
    return layers


def _expand_kinetic_slam_cut(p, w, h, dur):
    """High-impact typographic slam / flash-cut bridge with overshoot, subtle shake, and zero dead-stop."""
    unit = min(w, h)
    dur_r = round(dur, 4)
    cx, cy = round(w * 0.5, 2), round(h * 0.5, 2)
    sz = round(max(64.0, min(280.0, unit * 0.165)), 1)
    t_slam = round(min(0.14, dur * 0.24), 3)
    t_flash = round(min(0.06, dur * 0.12), 3)
    t_flash_end = round(min(dur_r, t_flash + 0.12), 3)
    fade_out = round(min(0.18, dur * 0.22), 3)
    out_keys = _fade_out_keys(dur, fade_out) if dur >= 0.35 else []

    layers = []
    if p['bg_opacity'] > 0.5:
        layers.append({
            'type': 'solid',
            'name': 'slam_backdrop',
            'color': p['bg_color'],
            'opacity': p['bg_opacity'],
            **({'keyframes': [{'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': p['bg_opacity']}, {'time': max(0.01, dur_r - fade_out), 'value': p['bg_opacity']}, {'time': dur_r, 'value': 0.0}], dur_r), 'interpolation': 'easeOut'}]} if out_keys else {}),
        })

    if p['invert_flash']:
        layers.append({
            'type': 'solid',
            'name': 'slam_flash',
            'color': p['accent_color'],
            'opacity': 0.0,
            'blend_mode': 'Screen',
            'keyframes': [
                {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([
                    {'time': 0.0, 'value': 0.0},
                    {'time': t_flash, 'value': 72.0},
                    {'time': t_flash_end, 'value': 0.0},
                ], dur_r), 'interpolation': 'easeOut'},
            ],
        })

    sh = float(p['shake_px'])
    pos_keys = _clamp_monotone_keys([
        {'time': 0.0, 'value': [cx, round(cy + sz * 0.26, 2)]},
        {'time': t_slam, 'value': [round(cx + sh, 2), round(cy + sz * 0.34 - sh * 0.7, 2)]},
        {'time': round(min(dur_r, t_slam + 0.05), 3), 'value': [round(cx - sh * 0.6, 2), round(cy + sz * 0.34 + sh * 0.45, 2)]},
        {'time': round(min(dur_r, t_slam + 0.11), 3), 'value': [cx, round(cy + sz * 0.34, 2)]},
    ], dur_r)
    scale_keys = _clamp_monotone_keys([
        {'time': 0.0, 'value': [148.0, 148.0]},
        {'time': t_slam, 'value': [100.0, 100.0]},
        {'time': dur_r, 'value': [104.0, 104.0]},
    ], dur_r)
    main_kfs = [
        {'path': 'transform/scale', 'keys': scale_keys, 'interpolation': 'easyEaseOut'},
        {'path': 'transform/position', 'keys': pos_keys, 'interpolation': 'easeOut'},
        {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': round(min(0.05, dur_r * 0.1), 3), 'value': 100.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
    ]
    layers.append({
        'type': 'text',
        'name': 'slam_main_text',
        'text': p['text'],
        'size': sz,
        'font_role': 'display',
        'color': p['text_color'],
        'justify': 'center',
        'position': [cx, round(cy + sz * 0.34, 2)],
        'keyframes': main_kfs,
    })

    if p['subtext']:
        sub_sz = round(max(18.0, min(42.0, sz * 0.24)), 1)
        layers.append({
            'type': 'text',
            'name': 'slam_subtext',
            'text': p['subtext'],
            'size': sub_sz,
            'font_role': 'mono',
            'color': p['accent_color'],
            'justify': 'center',
            'position': [cx, round(cy + sz * 0.78, 2)],
            'keyframes': [
                {'path': 'transform/opacity', 'keys': _clamp_monotone_keys([{'time': 0.0, 'value': 0.0}, {'time': t_slam, 'value': 100.0}, *out_keys], dur_r), 'interpolation': 'easeOut'},
            ],
        })
    return layers


RECIPES = {
    'title_card': {
        'description': 'Centered rounded backdrop + accent line + main/subtitle text with wipe reveal, highlights, and drop shadow.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'title': 'required str (<=200)',
            'subtitle': 'optional str (<=240)',
            'highlights': 'optional [{start, end, color}] within title',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'text_color': 'hex color (default #F4F1EA)',
            'bg_color': 'hex color (default theme or #0A0A0C)',
            'bg_opacity': '0..100 (default 82)',
            'stroke_color': 'hex color (default #0A0A0C)',
            'glow': 'bool (default false)',
            'text_preset': 'text preset or none (default fadeUpCharacters)',
            'position_y': '0.1..0.9 normalized vertical center (default 0.5)',
        },
        'builder': _expand_title_card,
    },
    'lower_third': {
        'description': 'Broadcast speaker/topic lower-third bar with accent pill, directional wipe reveal, and text slide.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'title': 'required str (<=120)',
            'subtitle': 'optional str (<=180)',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'bg_color': 'hex color (default theme or #0A0A0C)',
            'bg_opacity': '0..100 (default 84)',
            'text_color': 'hex color (default #F4F1EA)',
            'align': 'left | right (default left)',
            'position_y': '0.15..0.92 normalized vertical center (default 0.83)',
        },
        'builder': _expand_lower_third,
    },
    'keyword_callout': {
        'description': 'High-contrast punchy kinetic word callout with multi-color highlights, text preset, shadow, and optional glow.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'text': 'required str (<=160)',
            'highlights': 'optional [{start, end, color}] within text',
            'color': 'hex color (default #F4F1EA)',
            'stroke_color': 'hex color (default #0A0A0C)',
            'stroke_width': '0..24 px (default 3)',
            'size': 'optional 16..300 px (default resolution-scaled)',
            'glow': 'bool (default false)',
            'text_preset': 'text preset or none (default bounceInWords)',
            'position_y': '0.1..0.9 normalized vertical center (default 0.72)',
        },
        'builder': _expand_keyword_callout,
    },
    'beat_flash': {
        'description': 'Beat-synced full-frame additive flash envelope peaking cleanly at cut/beat boundaries.',
        'params': {
            'color': 'hex color (default #FFFFFF)',
            'peak_time': '0..duration local seconds (default duration * 0.35)',
            'peak_opacity': '1..100 percent (default 85)',
            'blend_mode': 'Add | Screen | Overlay | Normal (default Add)',
            'glow': 'bool (default true)',
        },
        'builder': _expand_beat_flash,
    },
    'kinetic_text': {
        'description': 'Per-character kinetic title from the reference AE projects: pop_bounce (scale-in + overshoot), tracking_sweep (squeezed fade-in), random_pop (random order), beat_wave / flash_sweep (highlight band on every beat).',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'text': 'title text (required, <= 120 chars)',
            'style': 'pop_bounce | tracking_sweep | random_pop | beat_wave | flash_sweep | flicker_in | flicker_out (default pop_bounce)',
            'reveal': 'seconds of the reveal / sweep (defaults: pop 0.7, tracking 0.7, random/flicker 1.2, wave 0.35, flash 0.18)',
            'start': 'local seconds the reveal starts (default 0)',
            'beats': 'beat_wave / flash_sweep: local times of each sweep (default [start])',
            'by_words': 'bool, animate per word instead of per character (default false)',
            'size': '16..300 px (default 11% of height)', 'position_y': '0.1..0.9 (default 0.5)',
            'color': 'hex (default #F4F1EA)', 'accent_color': 'hex highlight for wave/flash (default theme or #E5A95C)',
            'stroke_color': 'hex (default #0A0A0C)', 'stroke_width': '0..24 px at 1080p (default 3)',
            'tracking': '-300..300 squeeze for tracking_sweep / beat_wave (default -36, reference value)',
            'seed': 'random_pop / flicker order seed (default 7)',
            'seed_sweep': '50..2000 randomSeed sweep delta for flicker_in / flicker_out (default 500)',
            'fade_out': '0..3 s fade at the end (default 0)',
        },
        'builder': _expand_kinetic_text,
    },
    'line_draw': {
        'description': 'Stroke that draws itself along a path (Trim Paths), optionally erasing at the end; reference timing 0.47 s.',
        'params': {
            'points': '2..32 [x, y] pairs in 0..1 frame units (default a gentle underline)',
            'color': 'hex (default #FFFFFF)', 'width': '1..80 px at 1080p (default 10)',
            'start': 'local seconds (default 0)', 'draw': '0.04..10 s (default 0.47)',
            'closed': 'bool (default false)', 'erase': 'seconds of trailing erase at the end (default 0)',
            'easing': 'easeOut | easeIn | smoothstep | linear (default easeOut)',
        },
        'builder': _expand_line_draw,
    },
    'cinematic_bars': {
        'description': 'Smooth animated top and bottom cinema letterbox bars inside transparent overlay comp.',
        'params': {
            'bar_ratio': '0.02..0.30 height fraction per bar (default 0.11)',
            'color': 'hex color (default #000000)',
            'animate_in': '0..duration seconds (default min(0.4, duration * 0.25))',
            'animate_out': '0..duration seconds (default 0.0)',
        },
        'builder': _expand_cinematic_bars,
    },
    'progress_banner': {
        'description': 'Chapter/step progress bar track with linear-wiped fill indicator and optional label.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'label': 'optional str (<=120)',
            'progress_start': '0..1 fraction (default 0.0)',
            'progress_end': '0..1 fraction (default 1.0)',
            'bar_color': 'hex color (default theme or #E5A95C)',
            'track_color': 'hex color (default #1C1C22)',
            'text_color': 'hex color (default #F4F1EA)',
            'position': 'top | bottom (default bottom)',
        },
        'builder': _expand_progress_banner,
    },
    'chapter_opener': {
        'description': 'Full-featured chapter opener with top number badge, animated divider, bold title, optional subtitle, and drop shadow.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'title': 'required str (<=120)',
            'badge': 'optional str (<=24, default 01)',
            'subtitle': 'optional str (<=200)',
            'highlights': 'optional [{start, end, color}] within title',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'text_color': 'hex color (default #F4F1EA)',
            'bg_color': 'hex color (default theme or #0A0A0C)',
            'bg_opacity': '0..100 (default 78)',
            'card_style': 'card | minimal (default card)',
            'glow': 'bool (default false)',
            'text_preset': 'text preset or none (default fadeUpCharacters)',
            'position_y': '0.15..0.85 normalized vertical center (default 0.5)',
        },
        'builder': _expand_chapter_opener,
    },
    'pip_card': {
        'description': 'Transparent-interior rounded picture-in-picture border frame with optional attached corner header pill.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'title': 'optional str (<=80)',
            'corner': 'top_left | top_right | bottom_left | bottom_right (default bottom_right)',
            'width_ratio': '0.18..0.65 frame width fraction (default 0.32)',
            'aspect': '0.4..2.5 width/height aspect ratio (default 1.7778)',
            'border_color': 'hex color (default theme or #E5A95C)',
            'border_width': '1..24 px (default 3)',
            'bg_color': 'hex color (default theme or #0A0A0C)',
            'text_color': 'hex color (default #F4F1EA)',
            'glow': 'bool (default false)',
        },
        'builder': _expand_pip_card,
    },
    'split_screen_frame': {
        'description': 'Animated 2- or 3-panel split-screen divider overlay with optional panel corner labels and transparent interiors.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'layout': 'vertical_2 | horizontal_2 | vertical_3 (default vertical_2)',
            'divider_color': 'hex color (default #F4F1EA)',
            'divider_width': '2..32 px (default 6)',
            'labels': 'optional list of 2 (or 3 for vertical_3) panel strings',
            'badge_color': 'hex color (default theme or #0A0A0C)',
            'text_color': 'hex color (default #F4F1EA)',
            'animate_in': '0..duration seconds (default min(0.35, duration*0.25))',
        },
        'builder': _expand_split_screen_frame,
    },
    'wipe_transition': {
        'description': 'Two-tone angled directional wipe transition sweeping cleanly from transparent -> full coverage -> transparent.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'direction': 'left | right | up | down (default left)',
            'color': 'hex color (default theme or #0A0A0C)',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'angle_offset': '-35..35 degrees (default 12)',
            'feather': '0..100 px (default 16)',
            'peak_hold': '0..0.5 midpoint hold fraction (default 0.12)',
        },
        'builder': _expand_wipe_transition,
    },
    'whip_transition': {
        'description': 'Cross-cut optical-flow whip transition (MotionTile + Directional Blur + Optics Compensation + RGB split + overshoot bounce).',
        'params': {
            'clip_a': 'required local video/image path for outgoing A segment',
            'clip_b': 'required local video/image path for incoming B segment',
            'direction': 'left | right | up | down (default left)',
            'cut_ratio': '0.15..0.85 whip cut point inside duration (default 0.35)',
            'scale_kick': '100..160 percent zoom kick at cut (default 118)',
            'blur_length': '0..200 directional blur peak px (default 90)',
            'optics_fov': '0..120 optics compensation peak FoV (default 54)',
            'chromatic': '0..60 RGB aberration peak (default 22)',
            'glow': 'bool impact flash on B entry (default true)',
        },
        'builder': _expand_whip_transition,
    },
    'velocity_cut': {
        'description': 'AE Graph-Editor cross-cut velocity bridge matching exit/entry speed across clips with mirror motiontile, optics punch, blur, chromatic split, continuous drift, and optional speed ramp.',
        'params': {
            'clip_a': 'required local outgoing clip path',
            'clip_b': 'required local incoming clip path',
            'mode': 'zoom_in | zoom_out | slide_left | slide_right | slide_up | slide_down | spin_cw | spin_ccw (default zoom_in)',
            'cut_ratio': '0.2..0.8 normalized cut timing inside overlay duration (default 0.48)',
            'velocity_curve': 'expo | snap | overshoot Graph-Editor velocity profile (default expo)',
            'strength': '0.3..2.0 curve displacement/zoom strength multiplier (default 1.0)',
            'drift_scale': '0.0..0.15 post-settle continuous drift ratio (default 0.05)',
            'blur_strength': '0..120 directional/radial motion blur amount (default 48)',
            'optics_fov': '0..95 lens optics warp FoV at cut (default 52)',
            'chromatic': '0..28 RGB aberration split at cut (default 9)',
            'glow': 'bool subtle entry flash decay on B (default false)',
            'time_ramp_boost': '1.0..4.0 optional monotonic timeRemap speed-ramp multiplier (default 1.0)',
            'settle_to_100': 'bool force exact 100% scale & 0 deg rotation at both 0 and duration to prevent V1 overlay seam pops (default false)',
        },
        'builder': _expand_velocity_cut,
    },
    'impact_punch': {
        'description': 'Beat-drop or punch impact bridge with camera shake, radial blur, optics punch, RGB split, grain, and optional bezier timeRemap ramp.',
        'params': {
            'clip': 'required local video/image path',
            'peak_time': '0..duration impact peak seconds (default 0.0)',
            'scale_kick': '100..180 percent scale punch peak (default 136)',
            'shake_px': '0..80 damped position shake pixels at 1080p (default 18)',
            'optics_fov': '0..120 optics compensation peak FoV (default 58)',
            'radial_blur': '0..60 CC Radial Fast Blur peak amount (default 18)',
            'chromatic': '0..60 RGB aberration peak (default 24)',
            'grain': '0..2.0 film grain intensity (default 0.30)',
            'glow': '0..2.0 glow peak intensity (default 0.35)',
            'time_remap_keys': 'optional [{time, value}] monotonic source timeRemap curve',
        },
        'builder': _expand_impact_punch,
    },
    'parallax_3d_scene': {
        'description': 'True two-node 3D camera + Z-depth foreground/background parallax scene with optional title, burst clones, and orbit energy rings.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'background': 'required local background plate path (placed at z=+320)',
            'foreground': 'required local RGBA/ProRes 4444 foreground path (placed at z=0)',
            'title': 'optional hero title text (<=120)',
            'subtitle': 'optional hero subtitle text (<=160)',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'secondary_color': 'hex color (default theme or #D97757)',
            'bg_exposure': '-3..3 EV background darkening (default -0.5)',
            'camera_pan_x': '-400..400 px horizontal camera pan span (default 90)',
            'camera_zoom_delta': '-400..400 px camera zoom push delta (default 90)',
            'clones': 'bool tinted foreground burst clones at z=+60 (default false)',
            'orbit_rings': 'bool glowing front/back 3D energy orbit rings (default false)',
        },
        'builder': _expand_parallax_3d_scene,
    },
    'hero_ring_cutout': {
        'description': 'AI matte cutout foreground with counter-rotating orbital glow rings, initial focus pull, and optional editorial badge.',
        'params': {
            'foreground': 'required local RGBA/ProRes 4444 cutout path',
            'background': 'optional local background plate path (omit for transparent V1 composite)',
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'title': 'optional archival headline text (<=80)',
            'subtitle': 'optional secondary subtitle text (<=120)',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'secondary_color': 'hex color (default theme or #D97757)',
            'bg_color': 'hex color for badge backing (default theme or #0A0A0C)',
            'ring_count': '1..3 rotating orbital rings (default 2)',
            'ring_speed': '-360..360 deg/s rotation speed (default 48.0)',
            'focus_pull_s': '0..2.0 seconds initial Gaussian focus pull (default 0.35)',
            'focus_pull_blur': '0..60 initial blurriness radius (default 18.0)',
            'fg_scale': '50..160 percent foreground scale (default 100.0)',
            'fg_offset_x': '-0.4..0.4 horizontal offset fraction (default 0.0)',
            'fg_offset_y': '-0.4..0.4 vertical offset fraction (default 0.0)',
            'glow': 'bool ring glow (default true)',
        },
        'builder': _expand_hero_ring_cutout,
    },
    'editorial_card': {
        'description': 'Transparent-interior multi-panel scrapbook / split editorial frames with snap-in scale, optional header, and dark-backed tags.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'panels': '1..3 transparent framed windows (default 3)',
            'labels': 'optional array of panel badge strings matching panels count',
            'header': 'optional top editorial header pill (<=80)',
            'border_color': 'hex color (default theme or #F4F1EA)',
            'accent_color': 'hex color (default theme or #E5A95C)',
            'badge_bg': 'hex color for tag pills (default theme or #0A0A0C)',
            'border_width': '2..20 px border thickness (default 6)',
            'gap_px': '8..80 px inter-panel gap (default 24)',
            'margin_ratio': '0.04..0.20 outer stage margin fraction (default 0.08)',
            'animate_in': '0.05..1.5 seconds panel snap-in duration',
            'glow': 'bool outer border glow (default false)',
        },
        'builder': _expand_editorial_card,
    },
    'frosted_glass_tag': {
        'description': 'Restrained editorial frosted-glass outfit/topic pill with quiet-luxury color swatch dot, thin specular rim, auto width anti-clipping, and light/dark modes.',
        'params': {
            'title': 'required str (<=80)',
            'kicker': 'optional str uppercase/code kicker (<=60)',
            'swatch_color': 'hex color outfit dot (default #6082A8)',
            'theme_mode': 'light | dark (default light)',
            'corner': 'top_left | top_right | bottom_left | bottom_right | custom (default top_left)',
            'position': 'optional [nx, ny] normalized coords in [0.08..0.92] when corner=custom',
            'tilt_deg': '-12..12 tilt degrees (default -1.8)',
            'animate_in': '0..1.5 fade+slide enter seconds (default 0.26)',
            'animate_out': '0..1.5 fade+lift exit seconds (default 0.18)',
        },
        'builder': _expand_frosted_glass_tag,
    },
    'portal_mirror_composite': {
        'description': 'Two-zone mirror/doorway portal composite splitting interior cool glass fusion from clean exterior subject with synced reflection and glass sheen.',
        'params': {
            'background': 'required local clean plate video/image path',
            'foreground': 'required local RGBA/ProRes 4444 subject cutout path',
            'portal_quad': 'optional 3..12 [nx, ny] normalized coords in [0, 1] defining the glass opening polygon',
            'mode': 'enter | exit (default enter)',
            'cross_start': '0..duration local crossfade start seconds (default 0.25*duration)',
            'cross_end': 'cross_start..duration local crossfade end seconds (default 0.75*duration)',
            'feather_px': '0..60 boundary feather px at 1080p (default 14)',
            'glass_tint': 'hex tint for interior glass fusion (default #B8D6E8)',
            'glass_tint_amount': '0..100 tint mix strength (default 22)',
            'glass_blur': '0..30 subtle glass diffusion blur (default 2.5)',
            'reflection': 'bool synced horizontal-flipped mirror reflection (default true)',
            'sheen': 'bool sweeping specular glass sheen across portal opening (default true)',
        },
        'builder': _expand_portal_mirror_composite,
    },
    'ghost_clone_echo': {
        'description': 'Stepped chromatic time/motion echo clones fanning out behind a crisp RGBA hero subject cutout.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'foreground': 'required local RGBA/ProRes 4444 subject cutout path',
            'background': 'optional local background plate path',
            'clones': '2..6 trailing echo copies (default 4)',
            'step_delay': '0.02..0.30 seconds offset per echo step (default 0.06)',
            'spread_x': '-220..220 horizontal offset px at 1080p per clone (default 28)',
            'spread_y': '-160..160 vertical offset px at 1080p per clone (default 0)',
            'scale_step': '-12..12 percent scale delta per clone (default -3)',
            'tint_color': 'hex color for first echo trail (default theme or #E5A95C)',
            'secondary_color': 'hex color blended toward trailing clone (default theme or #E6392A)',
            'blend_mode': 'Screen | Add | Normal (default Screen)',
            'peak_opacity': '15..95 opacity percent for nearest clone (default 64)',
            'glow': 'bool subtle bloom on echo trails (default true)',
        },
        'builder': _expand_ghost_clone_echo,
    },
    'match_cut_mask_wipe': {
        'description': 'Directional diagonal wipe with matched subtle zoom bridge, soft glowing seam sheen, and optional foreground wiper pass-through.',
        'params': {
            'clip_a': 'required local outgoing clip/image path',
            'clip_b': 'required local incoming clip/image path',
            'wiper': 'optional local RGBA/ProRes 4444 passing foreground subject/pillar path',
            'direction': 'left_to_right | right_to_left | bottom_to_top | top_to_bottom (default left_to_right)',
            'angle_deg': '-45..45 diagonal edge tilt degrees (default 12)',
            'feather_px': '2..120 wipe edge feather px at 1080p (default 28)',
            'edge_glow_color': 'hex optical seam sheen color (default #FFFFFF)',
            'edge_glow_opacity': '0..80 seam sheen peak opacity (default 22)',
            'zoom_bridge': '0..18 percent subtle continuous scale bridge (default 4.5)',
        },
        'builder': _expand_match_cut_mask_wipe,
    },
    'zone_matte_motion': {
        'description': 'Pixel-locked moving text switching colors cleanly across static graphic Alpha Track Matte zones via a shared Null rig.',
        'params': {
            'text': 'required display text (<= 40 chars)',
            'base_color': 'hex color outside matte zones (default #EF4444)',
            'zone1_color': 'hex text color inside zone 1 (default #22C55E)',
            'zone2_color': 'hex text color inside zone 2 (default #FFFFFF)',
            'backdrop_style': 'diamond_stripe | vertical_bars | diagonal_band (default diamond_stripe)',
            'zone1_bg': 'hex graphic zone 1 color (default #FFFFFF)',
            'zone2_bg': 'hex graphic zone 2 color (default #FEF08A)',
            'motion_direction': 'left_to_right | right_to_left | bottom_to_top (default left_to_right)',
            'size': '36..460 px (default 24% of short edge)',
            'stroke_width': '4..120 px diamond stroke width at 1080p (default 28)',
        },
        'builder': _expand_zone_matte_motion,
    },
    'fancy_callout': {
        'description': '3-phase (In -> Loop -> Out) high-contrast variety & 3D neon-bevel callout text packaging.',
        'params': {
            'text': 'required callout headline (<= 80 chars)',
            'subtitle': 'optional subline (<= 120 chars)',
            'style': 'gold_glow | cyan_neon | variety_stroke | neon_bevel (default gold_glow)',
            'in_anim': 'slingshot_pop | blur_slide_left | curtain_open | scale_snap (default slingshot_pop)',
            'loop_anim': 'none | gentle_bounce | pulse_glow | wave_sway (default gentle_bounce)',
            'out_anim': 'fade_out | pop_down | slide_out (default fade_out)',
            'in_duration': '0.15..1.5 seconds entry duration (default 0.5)',
            'out_duration': '0.1..1.2 seconds exit duration (default 0.35)',
            'tilt_y_deg': '-35..35 3D Y-axis tilt degrees (default 0; -16 for neon_bevel)',
            'position_y': '0.12..0.88 vertical center fraction (default 0.55)',
            'size': '20..300 px headline font size',
        },
        'builder': _expand_fancy_callout,
    },
    'two_tier_keyword_callout': {
        'description': 'Single-rail two-tier keyword phrase with Tier-1 highlight pill, Tier-2 dashed underline, numeric boost, and soft shadow.',
        'params': {
            'text': 'required display text (<=160 chars)',
            'tier1_text': 'optional substring emphasized with solid Tier-1 highlight block',
            'tier2_text': 'optional substring underlined with Tier-2 dashed accent segments',
            'accent_color': 'hex color for Tier-1 highlight pill (default #F59E0B)',
            'underline_color': 'hex color for Tier-2 dashes and numeric accent (default #EF4444)',
            'text_color': 'hex color for text (default #111827)',
            'shadow_blur': '3..15 shadow/halo blur radius (default 10)',
            'align': 'left | center single-rail alignment (default left)',
            'position_y': '0.10..0.90 vertical position fraction (default 0.72)',
        },
        'builder': _expand_two_tier_keyword_callout,
    },
    'vertical_chapter_rail': {
        'description': 'Top-side vertical frosted progress rail with animated vertical fill and chapter label.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'label': 'required short section label (<=24 chars)',
            'progress_start': '0..1 initial progress fill fraction (default 0.0)',
            'progress_end': '0..1 final progress fill fraction (default 1.0)',
            'accent_color': 'hex color for fill bar (default theme or #E5A95C)',
            'label_color': 'hex color for chapter text (default theme or #E6392A)',
            'bg_color': 'hex color for rail track (default theme or #F4F0E8)',
            'bg_opacity': '10..100 rail background opacity (default 82)',
            'side': 'left | right placement side (default left)',
        },
        'builder': _expand_vertical_chapter_rail,
    },
    'reaction_circle_pip': {
        'description': 'Transparent-center circular white-bordered PiP reaction ring with optional pop-in comic badge.',
        'params': {
            'corner': 'top_left | top_right | bottom_left | bottom_right (default top_right)',
            'diameter_ratio': '0.16..0.45 ring diameter relative to frame short edge (default 0.26)',
            'border_color': 'hex ring stroke color (default #F4F1EA)',
            'border_width': '2..20 px ring stroke thickness (default 7)',
            'badge': 'optional comic accent tag e.g. "!!!" (<=12 chars)',
            'badge_color': 'hex color for badge text (default #E5A95C)',
        },
        'builder': _expand_reaction_circle_pip,
    },
    'subject_interleave_stage': {
        'description': 'Master-rigged subject foreground/midground/background interleave with behind-subject headline, split ring wrap, and front kicker.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'foreground': 'required local RGBA/ProRes4444 cutout video or image',
            'background': 'optional local background video/image (omit for transparent stage)',
            'headline_image': 'optional local RGBA graphic/typography plate composited behind foreground (supports 3D parallax)',
            'headline_image_x': '0.0..1.0 normalized horizontal center of headline_image (default 0.5)',
            'headline_image_y': '0.0..1.0 normalized vertical center of headline_image (default 0.5)',
            'headline': 'optional giant behind-subject headline (<=80)',
            'kicker': 'optional foreground pill kicker (<=60)',
            'accent_color': 'hex ring/pill border color (default theme or #E5A95C)',
            'text_color': 'hex text color (default #F4F1EA)',
            'ring_count': '0..2 interleaved geometric rings (default 1)',
            'ring_speed': '-360..360 deg/s rotation (default 42)',
            'interleave_split': '0.0..0.9 normalized torso front-wrap boundary (default 0.54)',
            'camera_motion': 'push | drift | static (default push)',
            'rig_scale_start': '70..140 initial master rig scale (default 100)',
            'rig_scale_end': '70..160 ending master rig scale (default 108)',
            'headline_y': '0.12..0.85 normalized vertical anchor (default 0.36)',
            'fg_scale': '40..160 foreground cutout scale percent (default 100)',
            'parallax_depth': '0.0..1.0 independent 3-plane parallax strength across BG / headline / FG (default 0.0)',
        },
        'builder': _expand_subject_interleave_stage,
    },
    'progressive_split_reveal': {
        'description': 'Progressive 2-4 strip split-screen reveal using composition-space solid alpha mattes and optional dividers/labels.',
        'params': {
            'clip_1': 'required local video/image for strip 1',
            'clip_2': 'required local video/image for strip 2',
            'clip_3': 'optional local video/image for strip 3',
            'clip_4': 'optional local video/image for strip 4',
            'layout': 'vertical_strips | horizontal_strips (default vertical_strips)',
            'stagger': '0.05..1.5s delay between strip reveals (default 0.22)',
            'reveal_dur': '0.08..1.5s reveal duration per strip (default 0.32)',
            'slide_px': '0..400 px entry slide offset (default 72)',
            'divider_color': 'hex divider bar color (default #FFFFFF)',
            'divider_width': '0..16 px divider thickness (default 4)',
            'labels': 'optional array of up to 4 short strip labels (<=24 chars each)',
        },
        'builder': _expand_progressive_split_reveal,
    },
    'text_video_knockout': {
        'description': 'Display text alpha track-matte filled with live moving video, subtle zoom, optional backdrop and outline.',
        'params': {
            'theme': f'optional theme ({", ".join(STYLE_THEMES)})',
            'video': 'required local video/image filling the text silhouette',
            'text': 'required display text (<=36 chars)',
            'subtitle': 'optional subtitle beneath display text (<=80)',
            'bg_color': 'hex poster backdrop color (default theme or #0A0A0C)',
            'bg_opacity': '0..100 backdrop opacity, 0 omits opaque poster background (default 92)',
            'stroke_color': 'hex optional glyph outline color (default #F4F1EA)',
            'stroke_width': '0..16 px glyph outline width (default 2)',
            'subtitle_color': 'hex subtitle color (default #D6D1C7)',
            'size': 'optional 48..420 px font size',
            'zoom_start': '80..140 initial fill video scale (default 100)',
            'zoom_end': '80..180 ending fill video scale (default 112)',
            'position_y': '0.2..0.8 normalized text center (default 0.5)',
        },
        'builder': _expand_text_video_knockout,
    },
    'editorial_title': {
        'description': 'Borderless contemporary magazine/cinema title with animated hairline rule, kicker, oversized display typography, and zero card box or neon glow.',
        'params': {
            'title': 'required str (<=120)',
            'kicker': 'optional str (<=60)',
            'subtitle': 'optional str (<=160)',
            'theme': f'optional theme ({", ".join(STYLE_THEMES)}) (default swiss_editorial)',
            'align': 'left | center | right (default left)',
            'text_color': 'hex color (default #F4F1EA)',
            'accent_color': 'hex color (default theme accent)',
            'position_y': '0.15..0.85 normalized vertical center (default 0.48)',
            'rule_width_ratio': '0.12..0.85 hairline width ratio (default 0.42)',
            'tracking_expand': 'bool (default true, uses trackingIn vs fadeUpCharacters)',
        },
        'builder': _expand_editorial_title,
    },
    'kinetic_slam_cut': {
        'description': 'High-impact full-frame typographic slam / flash-cut bridge with overshoot, micro-shake, and continuous drift.',
        'params': {
            'text': 'required str (<=40)',
            'subtext': 'optional str (<=48)',
            'theme': f'optional theme ({", ".join(STYLE_THEMES)}) (default brutalist_kinetic)',
            'accent_color': 'hex color (default theme accent)',
            'text_color': 'hex color (default #F5F5F0)',
            'bg_color': 'hex color (default theme bg_color)',
            'bg_opacity': '0..100 backdrop opacity, 0 omits backdrop (default 88)',
            'invert_flash': 'bool (default true)',
            'shake_px': '0..40 impact shake amplitude px (default 10)',
        },
        'builder': _expand_kinetic_slam_cut,
    },
    **ec_motion_recipes.EC_MOTION_RECIPES,
}


def list_recipes():
    """Return discoverable metadata summary for all bundled EffectCraft recipes."""
    return {
        name: {'description': meta['description'], 'params': dict(meta['params'])}
        for name, meta in RECIPES.items()
    }


def validate_recipe_spec(spec):
    """Validate an EffectCraft overlay recipe name and parameter payload before execution."""
    recipe = spec.get('recipe')
    if not isinstance(recipe, str) or recipe not in RECIPES:
        raise ValueError(f'Unknown overlay recipe: {recipe!r}; choose from {", ".join(sorted(RECIPES))}')
    duration = _check_num(spec.get('duration'), 'overlay.duration', 0.04, 3600.0)
    fps = _check_num(spec.get('fps', 30.0), 'overlay.fps', 1.0, 120.0)
    return _validate_params(recipe, spec.get('params'), duration, fps=fps)


def expand_recipe(spec, *, width=1920, height=1080, fps=30.0):
    """Expand an overlay recipe spec into concrete declarative EffectCraft layers."""
    spec_with_fps = dict(spec)
    spec_with_fps.setdefault('fps', fps)
    params = validate_recipe_spec(spec_with_fps)
    w = int(spec.get('width', width))
    h = int(spec.get('height', height))
    rate = float(spec.get('fps', fps))
    dur = float(spec['duration'])
    layers = RECIPES[spec['recipe']]['builder'](params, w, h, dur)
    expanded = dict(spec)
    expanded['width'] = w
    expanded['height'] = h
    expanded['fps'] = rate
    expanded['layers'] = layers
    if spec['recipe'] in HERO_MOTION_BLUR_RECIPES:
        expanded.setdefault('motion_blur', True)
    return expanded
