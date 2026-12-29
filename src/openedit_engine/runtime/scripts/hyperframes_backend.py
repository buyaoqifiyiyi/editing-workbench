"""Headless HyperFrames (Apache-2.0) backend: offline data-motion recipes, custom HTML, RGBA PNG, and ProRes 4444 overlays."""
import hashlib
import html as html_lib
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import time

from PIL import Image

import effectcraft_backend
import file_hash
import runtime_core as core
import runtime_paths

RECIPES = (
    'kpi_bar_chart',
    'kpi_counter_banner',
    'comparison_table',
    'milestone_progress',
    'viewfinder_hud',
    'polaroid_grid',
    'filmstrip_reel',
    'text_matte_dissolve',
    'ui_flow_stage',
    'kinetic_ui_title',
    'magic_bento_beam',
    'spotlight_reveal',
    'candlestick_chart',
    'editorial_collage_card',
    'spatial_lyrics_3d',
    'chat_dialogue_stage',
    'editorial_title_bleed',
    'kinetic_brutalist_type',
    'mixed_media_cutout_burst',
    'minimal_lower_third_editorial',
)

STYLE_THEMES = {
    'editorial_scrapbook': {
        'accent_color': '#E6392A',
        'secondary_color': '#F59E0B',
        'highlight_color': '#F7DF4C',
        'bg_color': '#141218',
        'frame_color': '#F4F0E8',
        'ink_color': '#141218',
        'font_role': 'serif',
    },
    'neon_cyber': {
        'accent_color': '#22D3EE',
        'secondary_color': '#D9FF00',
        'highlight_color': '#D9FF00',
        'bg_color': '#06080D',
        'frame_color': '#F1F5F9',
        'ink_color': '#06080D',
        'font_role': 'display',
    },
    'cinema_clean': {
        'accent_color': '#E5A95C',
        'secondary_color': '#D97757',
        'highlight_color': '#F4F1EA',
        'bg_color': '#0A0A0C',
        'frame_color': '#F4F1EA',
        'ink_color': '#0A0A0C',
        'font_role': 'serif',
    },
    'swiss_editorial': {
        'accent_color': '#E6392A',
        'secondary_color': '#121212',
        'highlight_color': '#F4F0E8',
        'bg_color': '#F4F0E8',
        'frame_color': '#F4F0E8',
        'ink_color': '#121212',
        'font_role': 'serif',
    },
    'brutalist_kinetic': {
        'accent_color': '#D9FF00',
        'secondary_color': '#FF3B30',
        'highlight_color': '#D9FF00',
        'bg_color': '#080808',
        'frame_color': '#F5F5F0',
        'ink_color': '#080808',
        'font_role': 'display',
    },
    'film_noir_warm': {
        'accent_color': '#D98A4E',
        'secondary_color': '#B83227',
        'highlight_color': '#EDE6D6',
        'bg_color': '#09090B',
        'frame_color': '#EDE6D6',
        'ink_color': '#09090B',
        'font_role': 'serif',
    },
    'mixed_media_zine': {
        'accent_color': '#E53E30',
        'secondary_color': '#F7DF4C',
        'highlight_color': '#F2E9D8',
        'bg_color': '#171614',
        'frame_color': '#F2E9D8',
        'ink_color': '#171614',
        'font_role': 'sans',
    },
    'luxury_minimal': {
        'accent_color': '#C8B08A',
        'secondary_color': '#E8E4DC',
        'highlight_color': '#F8F7F4',
        'bg_color': '#0C0C0E',
        'frame_color': '#F8F7F4',
        'ink_color': '#0C0C0E',
        'font_role': 'serif',
    },
}

_ALLOWED_IMAGE_EXTS = frozenset({'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'})
_ALLOWED_VIDEO_EXTS = frozenset({'.mp4', '.mov', '.mkv', '.webm', '.m4v', '.avi'})
_ALLOWED_FONT_EXTS = frozenset({'.ttf', '.otf', '.woff2', '.woff'})
_SAFE_FONT_ALIAS_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
_ALLOWED_SAFE_ZONES = frozenset({'tiktok', 'reels', 'shorts', 'standard', 'off'})

HYPERFRAMES_ONLY_KEYS = frozenset({'html', 'variables', 'check', 'safe_zone', 'allow_network', 'font_path', 'fonts'})
EFFECTCRAFT_ONLY_KEYS = frozenset({'layers', 'script', 'effects', 'motion_blur'})

_PROJECT_SUBDIRS = (
    'compositions', 'blocks', 'components', 'assets', 'vendor',
    'fonts', 'styles', 'images', 'scripts', 'shaders', 'lib',
)
_PROJECT_ROOT_EXTS = frozenset({
    '.css', '.js', '.mjs', '.svg', '.png', '.jpg', '.jpeg', '.webp',
    '.woff2', '.ttf', '.otf', '.json', '.html', '.glsl', '.wgsl', '.frag', '.vert',
})
_SAFE_CATALOG_TOKEN_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,80}$')

_HEX_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_EXTERNAL_URL_RE = re.compile(
    r'(?:<(?:script|img|video|audio|source|iframe)\b[^>]*\bsrc\s*=\s*["\']\s*https?://'
    r'|<link\b[^>]*\bhref\s*=\s*["\']\s*https?://'
    r'|@import\s+(?:url\s*\(\s*)?["\']?\s*https?://'
    r'|\burl\s*\(\s*["\']?\s*https?://'
    r'|\bfetch\s*\(\s*["\']\s*https?://)',
    re.IGNORECASE,
)

_PRIVACY_ENV = {
    'HYPERFRAMES_NO_TELEMETRY': '1',
    'DO_NOT_TRACK': '1',
    'HYPERFRAMES_NO_UPDATE_CHECK': '1',
    'HYPERFRAMES_SKIP_SKILLS': '1',
    'NO_COLOR': '1',
    'FORCE_COLOR': '0',
}


def list_recipes():
    """Return supported HyperFrames data-motion recipe names."""
    return list(RECIPES)


def find_cli():
    """Locate HyperFrames CLI executable or .mjs entrypoint without starting any GUI."""
    return runtime_paths.discover_hyperframes_cli()


def _node_executable():
    node = shutil.which('node')
    if not node:
        raise ValueError('Node.js (>=22.19) is required to run HyperFrames; install Node.js and ensure node is on PATH')
    return node


def _cli_command(cli_path):
    """Build executable prefix, preferring direct `node hyperframes.mjs` over .cmd wrappers on Windows."""
    cli = Path(cli_path).resolve()
    if cli.suffix.lower() == '.mjs':
        return [_node_executable(), str(cli)]
    if cli.suffix.lower() in ('.cmd', '.bat'):
        # Avoid cmd.exe quote mangling on JSON --variables by invoking the sibling .mjs directly.
        sibling_mjs = cli.parent.parent / 'hyperframes' / 'bin' / 'hyperframes.mjs'
        if sibling_mjs.is_file():
            return [_node_executable(), str(sibling_mjs.resolve())]
    return [str(cli)]


def _has_cached_headless_shell():
    cache_chrome = Path.home() / '.cache' / 'hyperframes' / 'chrome'
    if not cache_chrome.is_dir():
        return False
    for pattern in ('chrome-headless-shell*', 'chrome.exe', 'chrome'):
        if any(cache_chrome.rglob(pattern)):
            return True
    return False


def _subprocess_env():
    env = dict(os.environ)
    env.update(_PRIVACY_ENV)
    if not env.get('HYPERFRAMES_BROWSER_PATH') and not _has_cached_headless_shell():
        browser = runtime_paths.discover_chromium_browser()
        if browser is not None:
            env['HYPERFRAMES_BROWSER_PATH'] = str(browser)
    return env


def _link_or_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _check_hex(value, label, default=None):
    if value is None:
        return default
    if not isinstance(value, str) or not _HEX_COLOR_RE.fullmatch(value.strip()):
        raise ValueError(f'{label} must be a #RRGGBB hex color')
    return value.strip().upper()


def _check_num(value, label, low, high, default=None):
    if value is None:
        return default
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'{label} must be a finite number')
    val = float(value)
    if val < low or val > high:
        raise ValueError(f'{label} must be within [{low}, {high}]')
    return val


def _check_int(value, label, low, high, default=None):
    if value is None:
        return default
    if type(value) is not int:
        raise ValueError(f'{label} must be an integer')
    if value < low or value > high:
        raise ValueError(f'{label} must be within [{low}, {high}]')
    return value


def _check_bool(value, label, default=False):
    if value is None:
        return default
    if type(value) is not bool:
        raise ValueError(f'{label} must be a boolean')
    return value


def _check_text(value, label, max_len=160, required=False, default=''):
    if value is None:
        if required:
            raise ValueError(f'{label} is required')
        return default
    if not isinstance(value, str):
        raise ValueError(f'{label} must be a string')
    cleaned = value.strip()
    if required and not cleaned:
        raise ValueError(f'{label} must be non-empty')
    if len(cleaned) > max_len:
        raise ValueError(f'{label} exceeds max length {max_len}')
    return cleaned


def _hex_to_rgba_css(hex_color, opacity):
    h = hex_color.lstrip('#')
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f'rgba({r}, {g}, {b}, {round(float(opacity), 3)})'


def _check_offline_html_text(text, label, allow_network):
    if allow_network:
        return
    m = _EXTERNAL_URL_RE.search(text)
    if m:
        raise ValueError(
            f'{label} contains external HTTP(S) asset reference ({m.group(0)[:64]}); '
            'use local relative assets or set allow_network=true explicitly'
        )


def _check_theme(p, label):
    theme_name = p.get('theme')
    if theme_name is None:
        return None, {}
    name = _check_text(theme_name, f'{label}.params.theme', 32, required=True).lower()
    if name not in STYLE_THEMES:
        raise ValueError(f'{label}.params.theme must be one of {tuple(STYLE_THEMES)}')
    return name, STYLE_THEMES[name]


def _check_local_image(raw_path, label, base_dir=None):
    if raw_path is None:
        return None
    if not isinstance(raw_path, str) or not raw_path.strip() or '://' in raw_path or '\0' in raw_path:
        raise ValueError(f'{label} must be a local image file path')
    cand = Path(os.path.expanduser(os.path.expandvars(raw_path.strip())))
    if not cand.is_absolute() and base_dir is not None:
        cand = (Path(base_dir) / cand).resolve()
    else:
        cand = cand.resolve()
    if not cand.is_file() or cand.suffix.lower() not in _ALLOWED_IMAGE_EXTS:
        raise ValueError(f'{label} image file not found or unsupported format: {cand}')
    return str(cand)


def _check_local_video(raw_path, label, base_dir=None):
    if raw_path is None:
        return None
    if not isinstance(raw_path, str) or not raw_path.strip() or '://' in raw_path or '\0' in raw_path:
        raise ValueError(f'{label} must be a local video file path')
    cand = Path(os.path.expanduser(os.path.expandvars(raw_path.strip())))
    if not cand.is_absolute() and base_dir is not None:
        cand = (Path(base_dir) / cand).resolve()
    else:
        cand = cand.resolve()
    if not cand.is_file() or cand.suffix.lower() not in _ALLOWED_VIDEO_EXTS:
        raise ValueError(f'{label} video file not found or unsupported format: {cand}')
    return str(cand)


def _collect_recipe_media(recipe, params):
    if not isinstance(params, dict):
        return []
    found = []
    if recipe in ('polaroid_grid', 'ui_flow_stage'):
        for idx, card in enumerate(params.get('cards') or []):
            if not isinstance(card, dict):
                continue
            vid = card.get('video')
            img = card.get('image')
            if isinstance(vid, str) and vid.strip():
                found.append({
                    'slot': f'card_{idx}', 'path': vid, 'kind': 'video',
                    'source_in': float(card.get('source_in') or 0.0),
                })
            elif isinstance(img, str) and img.strip():
                found.append({'slot': f'card_{idx}', 'path': img, 'kind': 'image', 'source_in': 0.0})
    elif recipe == 'filmstrip_reel':
        for idx, fr in enumerate(params.get('frames') or []):
            if not isinstance(fr, dict):
                continue
            vid = fr.get('video')
            img = fr.get('image')
            if isinstance(vid, str) and vid.strip():
                found.append({
                    'slot': f'frame_{idx}', 'path': vid, 'kind': 'video',
                    'source_in': float(fr.get('source_in') or 0.0),
                })
            elif isinstance(img, str) and img.strip():
                found.append({'slot': f'frame_{idx}', 'path': img, 'kind': 'image', 'source_in': 0.0})
    elif recipe == 'text_matte_dissolve':
        vid = params.get('fill_video')
        img = params.get('fill_image')
        if isinstance(vid, str) and vid.strip():
            found.append({
                'slot': 'fill', 'path': vid, 'kind': 'video',
                'source_in': float(params.get('source_in') or 0.0),
            })
        elif isinstance(img, str) and img.strip():
            found.append({'slot': 'fill', 'path': img, 'kind': 'image', 'source_in': 0.0})
    elif recipe in ('editorial_collage_card', 'mixed_media_cutout_burst'):
        for idx, item in enumerate(params.get('items') or []):
            if not isinstance(item, dict):
                continue
            vid = item.get('video')
            img = item.get('image')
            if isinstance(vid, str) and vid.strip():
                found.append({
                    'slot': f'item_{idx}', 'path': vid, 'kind': 'video',
                    'source_in': float(item.get('source_in') or 0.0),
                })
            elif isinstance(img, str) and img.strip():
                found.append({'slot': f'item_{idx}', 'path': img, 'kind': 'image', 'source_in': 0.0})
    return found


def _collect_recipe_images(recipe, params):
    return [entry['path'] for entry in _collect_recipe_media(recipe, params)]


def iter_recipe_media_paths(spec):
    """Yield local image or video paths referenced by a HyperFrames recipe spec for provenance & cache hashing."""
    if not isinstance(spec, dict):
        return
    yield from _collect_recipe_images(spec.get('recipe'), spec.get('params'))


def _recipe_asset_map(recipe, params):
    entries = _collect_recipe_media(recipe, params)
    slot_urls = {}
    staged = []
    seen_imgs = {}
    counter = 0
    for entry in entries:
        src = entry['path']
        if entry['kind'] == 'image':
            fname = seen_imgs.get(src)
            if fname is None:
                ext = Path(src).suffix.lower() or '.png'
                fname = f'media_{counter}{ext}'
                counter += 1
                seen_imgs[src] = fname
                staged.append({**entry, 'dst_name': fname})
            slot_urls[entry['slot']] = f'../assets/{fname}'
        else:
            fname = f'media_{counter}.mp4'
            counter += 1
            staged.append({**entry, 'dst_name': fname})
            slot_urls[entry['slot']] = f'../assets/{fname}'
    return slot_urls, staged


def _validate_recipe_params(recipe, raw_params, label, base_dir=None):
    if recipe not in RECIPES:
        raise ValueError(f'{label}.recipe must be one of {RECIPES}')
    if raw_params is None:
        raw_params = {}
    if not isinstance(raw_params, dict):
        raise ValueError(f'{label}.params must be an object')
    p = dict(raw_params)
    theme_name, tkn = _check_theme(p, label)

    if recipe == 'kpi_bar_chart':
        allowed = {
            'theme', 'title', 'subtitle', 'badge', 'period', 'kpi_label', 'kpi_target',
            'kpi_prefix', 'kpi_suffix', 'kpi_decimals', 'pill_text', 'note',
            'bars', 'show_trend', 'position', 'accent_color', 'highlight_color',
            'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for kpi_bar_chart: {sorted(unknown)}')
        title = _check_text(p.get('title'), f'{label}.params.title', 80, required=True)
        subtitle = _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default='')
        badge = _check_text(p.get('badge'), f'{label}.params.badge', 40, default='数据实测')
        period = _check_text(p.get('period'), f'{label}.params.period', 40, default='')
        kpi_label = _check_text(p.get('kpi_label'), f'{label}.params.kpi_label', 48, default='核心指标提升')
        kpi_target = _check_num(p.get('kpi_target'), f'{label}.params.kpi_target', -1e9, 1e9)
        if kpi_target is None:
            raise ValueError(f'{label}.params.kpi_target is required')
        kpi_prefix = _check_text(p.get('kpi_prefix'), f'{label}.params.kpi_prefix', 8, default='+')
        kpi_suffix = _check_text(p.get('kpi_suffix'), f'{label}.params.kpi_suffix', 12, default='%')
        kpi_decimals = _check_int(p.get('kpi_decimals'), f'{label}.params.kpi_decimals', 0, 3, default=0)
        pill_text = _check_text(p.get('pill_text'), f'{label}.params.pill_text', 48, default='')
        note = _check_text(p.get('note'), f'{label}.params.note', 64, default='')
        bars_raw = p.get('bars')
        if not isinstance(bars_raw, list) or not (2 <= len(bars_raw) <= 6):
            raise ValueError(f'{label}.params.bars must contain 2..6 bar objects')
        bars = []
        for idx, b in enumerate(bars_raw):
            if not isinstance(b, dict):
                raise ValueError(f'{label}.params.bars[{idx}] must be an object')
            b_unknown = set(b) - {'label', 'value', 'display', 'highlight'}
            if b_unknown:
                raise ValueError(f'{label}.params.bars[{idx}] unsupported fields: {sorted(b_unknown)}')
            blabel = _check_text(b.get('label'), f'{label}.params.bars[{idx}].label', 24, required=True)
            bval = _check_num(b.get('value'), f'{label}.params.bars[{idx}].value', 0.0001, 1e9)
            if bval is None:
                raise ValueError(f'{label}.params.bars[{idx}].value is required')
            bdisp = _check_text(
                b.get('display'),
                f'{label}.params.bars[{idx}].display',
                24,
                default=f'{int(round(bval))}' if abs(bval - round(bval)) < 1e-6 else f'{bval:.1f}',
            )
            bhl = _check_bool(b.get('highlight'), f'{label}.params.bars[{idx}].highlight', default=False)
            bars.append({'label': blabel, 'value': bval, 'display': bdisp, 'highlight': bhl})
        if not any(item['highlight'] for item in bars):
            bars[-1]['highlight'] = True
        pos = _check_text(p.get('position'), f'{label}.params.position', 16, default='right').lower()
        if pos not in ('right', 'left', 'center'):
            raise ValueError(f'{label}.params.position must be right, left, or center')
        return {
            'theme': theme_name,
            'title': title,
            'subtitle': subtitle,
            'badge': badge,
            'period': period,
            'kpi_label': kpi_label,
            'kpi_target': kpi_target,
            'kpi_prefix': kpi_prefix,
            'kpi_suffix': kpi_suffix,
            'kpi_decimals': kpi_decimals,
            'pill_text': pill_text,
            'note': note,
            'bars': bars,
            'show_trend': _check_bool(p.get('show_trend'), f'{label}.params.show_trend', default=True),
            'position': pos,
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'highlight_color': _check_hex(p.get('highlight_color'), f'{label}.params.highlight_color', tkn.get('secondary_color', '#E6392A')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.4, 1.0, default=0.94),
        }

    if recipe == 'kpi_counter_banner':
        allowed = {
            'theme', 'title', 'badge', 'metrics', 'position', 'accent_color',
            'highlight_color', 'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for kpi_counter_banner: {sorted(unknown)}')
        title = _check_text(p.get('title'), f'{label}.params.title', 80, default='核心业务指标')
        badge = _check_text(p.get('badge'), f'{label}.params.badge', 40, default='实时战报')
        m_raw = p.get('metrics')
        if not isinstance(m_raw, list) or not (1 <= len(m_raw) <= 4):
            raise ValueError(f'{label}.params.metrics must contain 1..4 metric objects')
        metrics = []
        for idx, m in enumerate(m_raw):
            if not isinstance(m, dict):
                raise ValueError(f'{label}.params.metrics[{idx}] must be an object')
            m_unknown = set(m) - {'label', 'target', 'prefix', 'suffix', 'decimals', 'accent'}
            if m_unknown:
                raise ValueError(f'{label}.params.metrics[{idx}] unsupported fields: {sorted(m_unknown)}')
            mlabel = _check_text(m.get('label'), f'{label}.params.metrics[{idx}].label', 32, required=True)
            mtarget = _check_num(m.get('target'), f'{label}.params.metrics[{idx}].target', -1e9, 1e9)
            if mtarget is None:
                raise ValueError(f'{label}.params.metrics[{idx}].target is required')
            metrics.append({
                'label': mlabel,
                'target': mtarget,
                'prefix': _check_text(m.get('prefix'), f'{label}.params.metrics[{idx}].prefix', 8, default=''),
                'suffix': _check_text(m.get('suffix'), f'{label}.params.metrics[{idx}].suffix', 12, default=''),
                'decimals': _check_int(m.get('decimals'), f'{label}.params.metrics[{idx}].decimals', 0, 3, default=0),
                'accent': _check_bool(m.get('accent'), f'{label}.params.metrics[{idx}].accent', default=(idx == 0)),
            })
        pos = _check_text(p.get('position'), f'{label}.params.position', 16, default='bottom').lower()
        if pos not in ('bottom', 'center', 'top'):
            raise ValueError(f'{label}.params.position must be bottom, center, or top')
        return {
            'theme': theme_name,
            'title': title,
            'badge': badge,
            'metrics': metrics,
            'position': pos,
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'highlight_color': _check_hex(p.get('highlight_color'), f'{label}.params.highlight_color', tkn.get('secondary_color', '#E6392A')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.4, 1.0, default=0.94),
        }

    if recipe == 'comparison_table':
        allowed = {
            'theme', 'title', 'subtitle', 'badge', 'left_header', 'right_header', 'rows',
            'position', 'accent_color', 'highlight_color', 'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for comparison_table: {sorted(unknown)}')
        title = _check_text(p.get('title'), f'{label}.params.title', 80, required=True)
        subtitle = _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default='')
        badge = _check_text(p.get('badge'), f'{label}.params.badge', 40, default='方案对比')
        left_header = _check_text(p.get('left_header'), f'{label}.params.left_header', 32, default='传统方案')
        right_header = _check_text(p.get('right_header'), f'{label}.params.right_header', 32, default='升级方案')
        rows_raw = p.get('rows')
        if not isinstance(rows_raw, list) or not (2 <= len(rows_raw) <= 5):
            raise ValueError(f'{label}.params.rows must contain 2..5 row objects')
        rows = []
        for idx, r in enumerate(rows_raw):
            if not isinstance(r, dict):
                raise ValueError(f'{label}.params.rows[{idx}] must be an object')
            r_unknown = set(r) - {'label', 'left', 'right'}
            if r_unknown:
                raise ValueError(f'{label}.params.rows[{idx}] unsupported fields: {sorted(r_unknown)}')
            rows.append({
                'label': _check_text(r.get('label'), f'{label}.params.rows[{idx}].label', 32, required=True),
                'left': _check_text(r.get('left'), f'{label}.params.rows[{idx}].left', 40, required=True),
                'right': _check_text(r.get('right'), f'{label}.params.rows[{idx}].right', 40, required=True),
            })
        pos = _check_text(p.get('position'), f'{label}.params.position', 16, default='center').lower()
        if pos not in ('center', 'right', 'left'):
            raise ValueError(f'{label}.params.position must be center, right, or left')
        return {
            'theme': theme_name,
            'title': title,
            'subtitle': subtitle,
            'badge': badge,
            'left_header': left_header,
            'right_header': right_header,
            'rows': rows,
            'position': pos,
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'highlight_color': _check_hex(p.get('highlight_color'), f'{label}.params.highlight_color', tkn.get('secondary_color', '#34D399')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.4, 1.0, default=0.94),
        }

    if recipe == 'milestone_progress':
        allowed = {
            'theme', 'title', 'badge', 'steps', 'position', 'accent_color',
            'highlight_color', 'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for milestone_progress: {sorted(unknown)}')
        title = _check_text(p.get('title'), f'{label}.params.title', 80, required=True)
        badge = _check_text(p.get('badge'), f'{label}.params.badge', 40, default='阶段达成')
        steps_raw = p.get('steps')
        if not isinstance(steps_raw, list) or not (2 <= len(steps_raw) <= 5):
            raise ValueError(f'{label}.params.steps must contain 2..5 step objects')
        steps = []
        for idx, st in enumerate(steps_raw):
            if not isinstance(st, dict):
                raise ValueError(f'{label}.params.steps[{idx}] must be an object')
            st_unknown = set(st) - {'label', 'value', 'percent'}
            if st_unknown:
                raise ValueError(f'{label}.params.steps[{idx}] unsupported fields: {sorted(st_unknown)}')
            pct = _check_num(st.get('percent'), f'{label}.params.steps[{idx}].percent', 1, 100)
            if pct is None:
                raise ValueError(f'{label}.params.steps[{idx}].percent is required')
            steps.append({
                'label': _check_text(st.get('label'), f'{label}.params.steps[{idx}].label', 32, required=True),
                'value': _check_text(st.get('value'), f'{label}.params.steps[{idx}].value', 24, required=True),
                'percent': pct,
            })
        pos = _check_text(p.get('position'), f'{label}.params.position', 16, default='right').lower()
        if pos not in ('right', 'left', 'center'):
            raise ValueError(f'{label}.params.position must be right, left, or center')
        return {
            'theme': theme_name,
            'title': title,
            'badge': badge,
            'steps': steps,
            'position': pos,
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'highlight_color': _check_hex(p.get('highlight_color'), f'{label}.params.highlight_color', tkn.get('secondary_color', '#E6392A')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.4, 1.0, default=0.94),
        }

    if recipe == 'viewfinder_hud':
        allowed = {
            'theme', 'rec_label', 'show_rec', 'blink_hz', 'timecode_fps', 'start_seconds',
            'top_right', 'bottom_left', 'corner_color', 'rec_color', 'accent_color',
            'pill_opacity', 'show_crosshair', 'margin_px',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for viewfinder_hud: {sorted(unknown)}')
        return {
            'theme': theme_name,
            'rec_label': _check_text(p.get('rec_label'), f'{label}.params.rec_label', 24, default='REC'),
            'show_rec': _check_bool(p.get('show_rec'), f'{label}.params.show_rec', default=True),
            'blink_hz': _check_num(p.get('blink_hz'), f'{label}.params.blink_hz', 0.2, 8.0, default=1.0),
            'timecode_fps': _check_int(p.get('timecode_fps'), f'{label}.params.timecode_fps', 1, 120, default=30),
            'start_seconds': _check_num(p.get('start_seconds'), f'{label}.params.start_seconds', 0.0, 86400.0, default=0.0),
            'top_right': _check_text(p.get('top_right'), f'{label}.params.top_right', 40, default='4:3 · ISO 800'),
            'bottom_left': _check_text(p.get('bottom_left'), f'{label}.params.bottom_left', 40, default='CAM A'),
            'corner_color': _check_hex(p.get('corner_color'), f'{label}.params.corner_color', tkn.get('frame_color', '#F4F1EA')),
            'rec_color': _check_hex(p.get('rec_color'), f'{label}.params.rec_color', '#E6392A'),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'pill_opacity': _check_num(p.get('pill_opacity'), f'{label}.params.pill_opacity', 0.0, 1.0, default=0.68),
            'show_crosshair': _check_bool(p.get('show_crosshair'), f'{label}.params.show_crosshair', default=True),
            'margin_px': _check_int(p.get('margin_px'), f'{label}.params.margin_px', 16, 140, default=42),
        }

    if recipe == 'polaroid_grid':
        allowed = {
            'theme', 'cards', 'highlight_index', 'circle_color', 'frame_color',
            'ink_color', 'accent_color', 'layout', 'stagger',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for polaroid_grid: {sorted(unknown)}')
        cards_raw = p.get('cards')
        if not isinstance(cards_raw, list) or not (2 <= len(cards_raw) <= 4):
            raise ValueError(f'{label}.params.cards must contain 2..4 card objects')
        cards = []
        default_tilts = (-4.5, 3.0, -2.5, 4.0)
        for idx, card in enumerate(cards_raw):
            if not isinstance(card, dict):
                raise ValueError(f'{label}.params.cards[{idx}] must be an object')
            c_unknown = set(card) - {'label', 'sublabel', 'image', 'video', 'source_in', 'tilt_deg'}
            if c_unknown:
                raise ValueError(f'{label}.params.cards[{idx}] unsupported fields: {sorted(c_unknown)}')
            if card.get('image') is not None and card.get('video') is not None:
                raise ValueError(f'{label}.params.cards[{idx}] cannot specify both image and video')
            cards.append({
                'label': _check_text(card.get('label'), f'{label}.params.cards[{idx}].label', 24, required=True),
                'sublabel': _check_text(card.get('sublabel'), f'{label}.params.cards[{idx}].sublabel', 28, default=''),
                'image': _check_local_image(card.get('image'), f'{label}.params.cards[{idx}].image', base_dir=base_dir),
                'video': _check_local_video(card.get('video'), f'{label}.params.cards[{idx}].video', base_dir=base_dir),
                'source_in': _check_num(card.get('source_in'), f'{label}.params.cards[{idx}].source_in', 0.0, 86400.0, default=0.0),
                'tilt_deg': _check_num(card.get('tilt_deg'), f'{label}.params.cards[{idx}].tilt_deg', -18.0, 18.0, default=default_tilts[idx]),
            })
        hl_idx = _check_int(p.get('highlight_index'), f'{label}.params.highlight_index', 0, len(cards) - 1, default=None)
        layout = _check_text(p.get('layout'), f'{label}.params.layout', 16, default='auto').lower()
        if layout not in ('auto', 'row', 'grid_2x2'):
            raise ValueError(f'{label}.params.layout must be auto, row, or grid_2x2')
        return {
            'theme': theme_name,
            'cards': cards,
            'highlight_index': hl_idx,
            'circle_color': _check_hex(p.get('circle_color'), f'{label}.params.circle_color', tkn.get('secondary_color', '#E6392A')),
            'frame_color': _check_hex(p.get('frame_color'), f'{label}.params.frame_color', tkn.get('frame_color', '#F4F0E8')),
            'ink_color': _check_hex(p.get('ink_color'), f'{label}.params.ink_color', tkn.get('ink_color', '#121212')),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'layout': layout,
            'stagger': _check_num(p.get('stagger'), f'{label}.params.stagger', 0.0, 0.6, default=0.14),
        }

    if recipe == 'filmstrip_reel':
        allowed = {
            'theme', 'frames', 'top_code', 'bottom_code', 'accent_color',
            'strip_color', 'height_ratio', 'position_y', 'pulse_beats',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for filmstrip_reel: {sorted(unknown)}')
        frames_raw = p.get('frames')
        if not isinstance(frames_raw, list) or not (2 <= len(frames_raw) <= 8):
            raise ValueError(f'{label}.params.frames must contain 2..8 frame objects')
        frames = []
        for idx, fr in enumerate(frames_raw):
            if not isinstance(fr, dict):
                raise ValueError(f'{label}.params.frames[{idx}] must be an object')
            f_unknown = set(fr) - {'label', 'image', 'video', 'source_in'}
            if f_unknown:
                raise ValueError(f'{label}.params.frames[{idx}] unsupported fields: {sorted(f_unknown)}')
            if fr.get('image') is not None and fr.get('video') is not None:
                raise ValueError(f'{label}.params.frames[{idx}] cannot specify both image and video')
            frames.append({
                'label': _check_text(fr.get('label'), f'{label}.params.frames[{idx}].label', 24, default=f'{idx + 1}A'),
                'image': _check_local_image(fr.get('image'), f'{label}.params.frames[{idx}].image', base_dir=base_dir),
                'video': _check_local_video(fr.get('video'), f'{label}.params.frames[{idx}].video', base_dir=base_dir),
                'source_in': _check_num(fr.get('source_in'), f'{label}.params.frames[{idx}].source_in', 0.0, 86400.0, default=0.0),
            })
        return {
            'theme': theme_name,
            'frames': frames,
            'top_code': _check_text(p.get('top_code'), f'{label}.params.top_code', 48, default='RE:FRAME 400 · 35MM'),
            'bottom_code': _check_text(p.get('bottom_code'), f'{label}.params.bottom_code', 48, default='ARCHIVE REEL'),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'strip_color': _check_hex(p.get('strip_color'), f'{label}.params.strip_color', '#0A0A0C'),
            'height_ratio': _check_num(p.get('height_ratio'), f'{label}.params.height_ratio', 0.30, 0.85, default=0.56),
            'position_y': _check_num(p.get('position_y'), f'{label}.params.position_y', 0.2, 0.8, default=0.5),
            'pulse_beats': _check_int(p.get('pulse_beats'), f'{label}.params.pulse_beats', 1, 16, default=4),
        }

    if recipe == 'text_matte_dissolve':
        allowed = {
            'theme', 'text', 'subtitle', 'fill_image', 'fill_video', 'source_in', 'accent_color', 'secondary_color',
            'text_color', 'glow', 'dissolve_start', 'dissolve_direction',
            'particle_count', 'font_size',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for text_matte_dissolve: {sorted(unknown)}')
        if p.get('fill_image') is not None and p.get('fill_video') is not None:
            raise ValueError(f'{label}.params cannot specify both fill_image and fill_video')
        direction = _check_text(p.get('dissolve_direction'), f'{label}.params.dissolve_direction', 16, default='right').lower()
        if direction not in ('right', 'left', 'up'):
            raise ValueError(f'{label}.params.dissolve_direction must be right, left, or up')
        return {
            'theme': theme_name,
            'text': _check_text(p.get('text'), f'{label}.params.text', 64, required=True),
            'subtitle': _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default=''),
            'fill_image': _check_local_image(p.get('fill_image'), f'{label}.params.fill_image', base_dir=base_dir),
            'fill_video': _check_local_video(p.get('fill_video'), f'{label}.params.fill_video', base_dir=base_dir),
            'source_in': _check_num(p.get('source_in'), f'{label}.params.source_in', 0.0, 86400.0, default=0.0),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'secondary_color': _check_hex(p.get('secondary_color'), f'{label}.params.secondary_color', tkn.get('secondary_color', '#D97757')),
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', tkn.get('highlight_color', '#F4F1EA')),
            'glow': _check_bool(p.get('glow'), f'{label}.params.glow', default=True),
            'dissolve_start': _check_num(p.get('dissolve_start'), f'{label}.params.dissolve_start', 0.1, 0.85, default=0.45),
            'dissolve_direction': direction,
            'particle_count': _check_int(p.get('particle_count'), f'{label}.params.particle_count', 40, 500, default=180),
            'font_size': _check_int(p.get('font_size'), f'{label}.params.font_size', 64, 280, default=168),
        }

    if recipe == 'ui_flow_stage':
        allowed = {
            'theme', 'cards', 'focus_index', 'states', 'spring_stiffness', 'spring_damping',
            'spring_mass', 'camera_pan_x', 'camera_zoom', 'camera_tilt_deg',
            'motion_blur_strength', 'header_label', 'accent_color', 'secondary_color',
            'frame_color', 'ink_color', 'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for ui_flow_stage: {sorted(unknown)}')
        cards_raw = p.get('cards')
        if not isinstance(cards_raw, list) or not (2 <= len(cards_raw) <= 4):
            raise ValueError(f'{label}.params.cards must contain 2..4 card objects')
        cards = []
        for idx, card in enumerate(cards_raw):
            if not isinstance(card, dict):
                raise ValueError(f'{label}.params.cards[{idx}] must be an object')
            c_unknown = set(card) - {'title', 'subtitle', 'tag', 'image', 'video', 'source_in', 'accent_color'}
            if c_unknown:
                raise ValueError(f'{label}.params.cards[{idx}] unsupported fields: {sorted(c_unknown)}')
            if card.get('image') is not None and card.get('video') is not None:
                raise ValueError(f'{label}.params.cards[{idx}] cannot specify both image and video')
            cards.append({
                'title': _check_text(card.get('title'), f'{label}.params.cards[{idx}].title', 48, required=True),
                'subtitle': _check_text(card.get('subtitle'), f'{label}.params.cards[{idx}].subtitle', 72, default=''),
                'tag': _check_text(card.get('tag'), f'{label}.params.cards[{idx}].tag', 24, default=f'0{idx + 1}'),
                'image': _check_local_image(card.get('image'), f'{label}.params.cards[{idx}].image', base_dir=base_dir),
                'video': _check_local_video(card.get('video'), f'{label}.params.cards[{idx}].video', base_dir=base_dir),
                'source_in': _check_num(card.get('source_in'), f'{label}.params.cards[{idx}].source_in', 0.0, 86400.0, default=0.0),
                'accent_color': _check_hex(card.get('accent_color'), f'{label}.params.cards[{idx}].accent_color', tkn.get('accent_color', '#E5A95C')),
            })
        raw_states = p.get('states')
        if raw_states is None:
            states = ['overview', 'focus', 'hero_zoom']
        else:
            if not isinstance(raw_states, list) or not (2 <= len(raw_states) <= 4):
                raise ValueError(f'{label}.params.states must contain 2..4 state names')
            states = []
            for s_idx, st_val in enumerate(raw_states):
                st_name = _check_text(st_val, f'{label}.params.states[{s_idx}]', 24, required=True).lower()
                if st_name not in ('overview', 'focus', 'split', 'hero_zoom'):
                    raise ValueError(f'{label}.params.states[{s_idx}] must be overview, focus, split, or hero_zoom')
                states.append(st_name)
        return {
            'theme': theme_name,
            'cards': cards,
            'focus_index': _check_int(p.get('focus_index'), f'{label}.params.focus_index', 0, len(cards) - 1, default=0),
            'states': states,
            'spring_stiffness': _check_num(p.get('spring_stiffness'), f'{label}.params.spring_stiffness', 40.0, 600.0, default=190.0),
            'spring_damping': _check_num(p.get('spring_damping'), f'{label}.params.spring_damping', 6.0, 60.0, default=20.0),
            'spring_mass': _check_num(p.get('spring_mass'), f'{label}.params.spring_mass', 0.3, 4.0, default=1.0),
            'camera_pan_x': _check_num(p.get('camera_pan_x'), f'{label}.params.camera_pan_x', -300.0, 300.0, default=44.0),
            'camera_zoom': _check_num(p.get('camera_zoom'), f'{label}.params.camera_zoom', 0.8, 1.6, default=1.12),
            'camera_tilt_deg': _check_num(p.get('camera_tilt_deg'), f'{label}.params.camera_tilt_deg', -8.0, 8.0, default=-2.0),
            'motion_blur_strength': _check_num(p.get('motion_blur_strength'), f'{label}.params.motion_blur_strength', 0.0, 2.0, default=0.75),
            'header_label': _check_text(p.get('header_label'), f'{label}.params.header_label', 64, default=''),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'secondary_color': _check_hex(p.get('secondary_color'), f'{label}.params.secondary_color', tkn.get('secondary_color', '#D97757')),
            'frame_color': _check_hex(p.get('frame_color'), f'{label}.params.frame_color', tkn.get('frame_color', '#F4F1EA')),
            'ink_color': _check_hex(p.get('ink_color'), f'{label}.params.ink_color', tkn.get('ink_color', '#121212')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=0.0),
        }

    if recipe == 'kinetic_ui_title':
        allowed = {
            'theme', 'title', 'subtitle', 'badge', 'stagger_ms', 'reveal_style',
            'spring_stiffness', 'spring_damping', 'glass_card', 'position_y', 'align',
            'accent_color', 'text_color', 'bg_color', 'bg_opacity', 'font_size',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for kinetic_ui_title: {sorted(unknown)}')
        rev = _check_text(p.get('reveal_style'), f'{label}.params.reveal_style', 24, default='blur_scale_y').lower()
        if rev not in ('blur_scale_y', 'clip_wipe', 'spring_card'):
            raise ValueError(f'{label}.params.reveal_style must be blur_scale_y, clip_wipe, or spring_card')
        al = _check_text(p.get('align'), f'{label}.params.align', 16, default='center').lower()
        if al not in ('center', 'left'):
            raise ValueError(f'{label}.params.align must be center or left')
        return {
            'theme': theme_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'subtitle': _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default=''),
            'badge': _check_text(p.get('badge'), f'{label}.params.badge', 32, default=''),
            'stagger_ms': _check_num(p.get('stagger_ms'), f'{label}.params.stagger_ms', 10.0, 120.0, default=32.0),
            'reveal_style': rev,
            'spring_stiffness': _check_num(p.get('spring_stiffness'), f'{label}.params.spring_stiffness', 60.0, 500.0, default=220.0),
            'spring_damping': _check_num(p.get('spring_damping'), f'{label}.params.spring_damping', 8.0, 50.0, default=22.0),
            'glass_card': _check_bool(p.get('glass_card'), f'{label}.params.glass_card', default=True),
            'position_y': _check_num(p.get('position_y'), f'{label}.params.position_y', 0.15, 0.85, default=0.52),
            'align': al,
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', tkn.get('highlight_color', '#F4F1EA')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=74.0),
            'font_size': _check_int(p.get('font_size'), f'{label}.params.font_size', 42, 160, default=96),
        }

    if recipe == 'magic_bento_beam':
        allowed = {
            'theme', 'title', 'subtitle', 'badge', 'hub_label', 'hub_badge', 'nodes',
            'beam_color', 'accent_color', 'secondary_color', 'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for magic_bento_beam: {sorted(unknown)}')
        nodes_raw = p.get('nodes')
        if not isinstance(nodes_raw, list) or not (2 <= len(nodes_raw) <= 4):
            raise ValueError(f'{label}.params.nodes must contain 2..4 node objects')
        nodes = []
        for idx, nd in enumerate(nodes_raw):
            if not isinstance(nd, dict):
                raise ValueError(f'{label}.params.nodes[{idx}] must be an object')
            n_unknown = set(nd) - {'label', 'detail', 'tag', 'highlight'}
            if n_unknown:
                raise ValueError(f'{label}.params.nodes[{idx}] unsupported fields: {sorted(n_unknown)}')
            nodes.append({
                'label': _check_text(nd.get('label'), f'{label}.params.nodes[{idx}].label', 40, required=True),
                'detail': _check_text(nd.get('detail'), f'{label}.params.nodes[{idx}].detail', 90, default=''),
                'tag': _check_text(nd.get('tag'), f'{label}.params.nodes[{idx}].tag', 24, default=f'N{idx + 1:02d}'),
                'highlight': _check_bool(nd.get('highlight'), f'{label}.params.nodes[{idx}].highlight', default=False),
            })
        if not any(item['highlight'] for item in nodes):
            nodes[0]['highlight'] = True
        accent = _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C'))
        return {
            'theme': theme_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'subtitle': _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default=''),
            'badge': _check_text(p.get('badge'), f'{label}.params.badge', 32, default='SYSTEM FLOW'),
            'hub_label': _check_text(p.get('hub_label'), f'{label}.params.hub_label', 40, default='CORE ENGINE'),
            'hub_badge': _check_text(p.get('hub_badge'), f'{label}.params.hub_badge', 24, default='ACTIVE'),
            'nodes': nodes,
            'beam_color': _check_hex(p.get('beam_color'), f'{label}.params.beam_color', accent),
            'accent_color': accent,
            'secondary_color': _check_hex(p.get('secondary_color'), f'{label}.params.secondary_color', tkn.get('secondary_color', '#D97757')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=92.0),
        }

    if recipe == 'spotlight_reveal':
        allowed = {
            'theme', 'title', 'subtitle', 'badge', 'swing_deg',
            'beam_color', 'accent_color', 'text_color', 'bg_color', 'bg_opacity', 'font_size',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for spotlight_reveal: {sorted(unknown)}')
        return {
            'theme': theme_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'subtitle': _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default=''),
            'badge': _check_text(p.get('badge'), f'{label}.params.badge', 32, default='SPOTLIGHT'),
            'swing_deg': _check_num(p.get('swing_deg'), f'{label}.params.swing_deg', 5.0, 45.0, default=26.0),
            'beam_color': _check_hex(p.get('beam_color'), f'{label}.params.beam_color', '#F5E6C4'),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', tkn.get('highlight_color', '#F4F1EA')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=88.0),
            'font_size': _check_int(p.get('font_size'), f'{label}.params.font_size', 48, 180, default=108),
        }

    if recipe == 'candlestick_chart':
        allowed = {
            'theme', 'title', 'symbol', 'badge', 'candles',
            'up_color', 'down_color', 'ma_color', 'callout_index', 'callout_label',
            'bg_color', 'bg_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for candlestick_chart: {sorted(unknown)}')
        candles_raw = p.get('candles')
        if not isinstance(candles_raw, list) or not (4 <= len(candles_raw) <= 24):
            raise ValueError(f'{label}.params.candles must contain 4..24 candle objects')
        candles = []
        for idx, cd in enumerate(candles_raw):
            if not isinstance(cd, dict):
                raise ValueError(f'{label}.params.candles[{idx}] must be an object')
            c_unknown = set(cd) - {'label', 'open', 'high', 'low', 'close'}
            if c_unknown:
                raise ValueError(f'{label}.params.candles[{idx}] unsupported fields: {sorted(c_unknown)}')
            o_val = _check_num(cd.get('open'), f'{label}.params.candles[{idx}].open', 0.0001, 1e9)
            h_val = _check_num(cd.get('high'), f'{label}.params.candles[{idx}].high', 0.0001, 1e9)
            l_val = _check_num(cd.get('low'), f'{label}.params.candles[{idx}].low', 0.0001, 1e9)
            c_val = _check_num(cd.get('close'), f'{label}.params.candles[{idx}].close', 0.0001, 1e9)
            if None in (o_val, h_val, l_val, c_val):
                raise ValueError(f'{label}.params.candles[{idx}] requires open, high, low, close')
            if l_val > min(o_val, c_val) + 1e-9 or h_val < max(o_val, c_val) - 1e-9:
                raise ValueError(f'{label}.params.candles[{idx}] has inconsistent OHLC bounds')
            candles.append({
                'label': _check_text(cd.get('label'), f'{label}.params.candles[{idx}].label', 20, default=f'T{idx + 1}'),
                'open': o_val,
                'high': h_val,
                'low': l_val,
                'close': c_val,
            })
        callout_idx = _check_int(p.get('callout_index'), f'{label}.params.callout_index', 0, len(candles) - 1, default=None)
        if callout_idx is None:
            callout_idx = max(range(len(candles)), key=lambda i: candles[i]['close'])
        return {
            'theme': theme_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'symbol': _check_text(p.get('symbol'), f'{label}.params.symbol', 24, default='INDEX'),
            'badge': _check_text(p.get('badge'), f'{label}.params.badge', 32, default='MARKET DATA'),
            'candles': candles,
            'up_color': _check_hex(p.get('up_color'), f'{label}.params.up_color', '#34D399'),
            'down_color': _check_hex(p.get('down_color'), f'{label}.params.down_color', '#E6392A'),
            'ma_color': _check_hex(p.get('ma_color'), f'{label}.params.ma_color', tkn.get('accent_color', '#E5A95C')),
            'callout_index': callout_idx,
            'callout_label': _check_text(p.get('callout_label'), f'{label}.params.callout_label', 40, default='BREAKOUT'),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=92.0),
        }

    if recipe == 'editorial_collage_card':
        allowed = {
            'theme', 'title', 'kicker', 'note', 'items',
            'bg_color', 'paper_color', 'ink_color', 'bg_opacity', 'stop_motion_fps',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for editorial_collage_card: {sorted(unknown)}')
        items_raw = p.get('items')
        if items_raw is None:
            items_raw = [{'caption': 'CUT 01', 'accent': '#EF4444'}, {'caption': 'CUT 02', 'accent': '#2563EB'}]
        if not isinstance(items_raw, list) or not (1 <= len(items_raw) <= 3):
            raise ValueError(f'{label}.params.items must contain 1..3 item objects')
        items = []
        for idx, it in enumerate(items_raw):
            if not isinstance(it, dict):
                raise ValueError(f'{label}.params.items[{idx}] must be an object')
            i_unknown = set(it) - {'caption', 'accent', 'image', 'video', 'source_in'}
            if i_unknown:
                raise ValueError(f'{label}.params.items[{idx}] unsupported fields: {sorted(i_unknown)}')
            if it.get('image') is not None and it.get('video') is not None:
                raise ValueError(f'{label}.params.items[{idx}] cannot specify both image and video')
            items.append({
                'caption': _check_text(it.get('caption'), f'{label}.params.items[{idx}].caption', 48, default=f'EXHIBIT {idx + 1:02d}'),
                'accent': _check_hex(it.get('accent'), f'{label}.params.items[{idx}].accent', ['#EF4444', '#2563EB', '#10B981'][idx % 3]),
                'image': _check_local_image(it.get('image'), f'{label}.params.items[{idx}].image', base_dir=base_dir),
                'video': _check_local_video(it.get('video'), f'{label}.params.items[{idx}].video', base_dir=base_dir),
                'source_in': _check_num(it.get('source_in'), f'{label}.params.items[{idx}].source_in', 0.0, 86400.0, default=0.0),
            })
        return {
            'theme': theme_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'kicker': _check_text(p.get('kicker'), f'{label}.params.kicker', 48, default='EDITORIAL ISSUE'),
            'note': _check_text(p.get('note'), f'{label}.params.note', 120, default=''),
            'items': items,
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('frame_color', '#EDE6D6')),
            'paper_color': _check_hex(p.get('paper_color'), f'{label}.params.paper_color', '#FAF7F0'),
            'ink_color': _check_hex(p.get('ink_color'), f'{label}.params.ink_color', '#121212'),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=100.0),
            'stop_motion_fps': _check_int(p.get('stop_motion_fps'), f'{label}.params.stop_motion_fps', 6, 24, default=12),
        }

    if recipe == 'spatial_lyrics_3d':
        allowed = {
            'theme', 'lines', 'accent_color', 'text_color', 'bg_color',
            'bg_opacity', 'star_count', 'camera_fov', 'font_size',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for spatial_lyrics_3d: {sorted(unknown)}')
        lines_raw = p.get('lines')
        if not isinstance(lines_raw, list) or not (2 <= len(lines_raw) <= 10):
            raise ValueError(f'{label}.params.lines must contain 2..10 items')
        lines = []
        for idx, item in enumerate(lines_raw):
            if not isinstance(item, dict):
                raise ValueError(f'{label}.params.lines[{idx}] must be an object')
            l_unk = set(item) - {'text', 'time', 'x', 'y', 'z', 'accent'}
            if l_unk:
                raise ValueError(f'{label}.params.lines[{idx}] unsupported fields: {sorted(l_unk)}')
            txt = _check_text(item.get('text'), f'{label}.params.lines[{idx}].text', 80, required=True)
            lines.append({
                'text': txt,
                'time': _check_num(item.get('time'), f'{label}.params.lines[{idx}].time', 0.0, 3600.0, default=None),
                'x': _check_num(item.get('x'), f'{label}.params.lines[{idx}].x', -1200.0, 1200.0, default=None),
                'y': _check_num(item.get('y'), f'{label}.params.lines[{idx}].y', -900.0, 900.0, default=None),
                'z': _check_num(item.get('z'), f'{label}.params.lines[{idx}].z', -3200.0, 400.0, default=None),
                'accent': _check_bool(item.get('accent'), f'{label}.params.lines[{idx}].accent', default=False),
            })
        return {
            'theme': theme_name,
            'lines': lines,
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', tkn.get('accent_color', '#E5A95C')),
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', '#F4F1EA'),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=0.0),
            'star_count': _check_int(p.get('star_count'), f'{label}.params.star_count', 0, 120, default=56),
            'camera_fov': _check_num(p.get('camera_fov'), f'{label}.params.camera_fov', 500.0, 2000.0, default=920.0),
            'font_size': _check_num(p.get('font_size'), f'{label}.params.font_size', 36.0, 260.0, default=None),
        }

    if recipe == 'chat_dialogue_stage':
        allowed = {
            'theme', 'contact_name', 'messages', 'banner_title', 'banner_body',
            'bubble_left_bg', 'bubble_right_bg', 'bg_color', 'bg_opacity', 'zoom_scale',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for chat_dialogue_stage: {sorted(unknown)}')
        msgs_raw = p.get('messages')
        if not isinstance(msgs_raw, list) or not (2 <= len(msgs_raw) <= 6):
            raise ValueError(f'{label}.params.messages must contain 2..6 items')
        msgs = []
        for idx, m in enumerate(msgs_raw):
            if not isinstance(m, dict):
                raise ValueError(f'{label}.params.messages[{idx}] must be an object')
            m_unk = set(m) - {'side', 'text', 'time'}
            if m_unk:
                raise ValueError(f'{label}.params.messages[{idx}] unsupported fields: {sorted(m_unk)}')
            side = str(m.get('side', 'left' if idx % 2 == 0 else 'right'))
            if side not in ('left', 'right'):
                raise ValueError(f'{label}.params.messages[{idx}].side must be left or right')
            msgs.append({
                'side': side,
                'text': _check_text(m.get('text'), f'{label}.params.messages[{idx}].text', 120, required=True),
                'time': _check_num(m.get('time'), f'{label}.params.messages[{idx}].time', 0.0, 3600.0, default=None),
            })
        return {
            'theme': theme_name,
            'contact_name': _check_text(p.get('contact_name'), f'{label}.params.contact_name', 40, default='联系人'),
            'messages': msgs,
            'banner_title': _check_text(p.get('banner_title'), f'{label}.params.banner_title', 48, default=''),
            'banner_body': _check_text(p.get('banner_body'), f'{label}.params.banner_body', 96, default=''),
            'bubble_left_bg': _check_hex(p.get('bubble_left_bg'), f'{label}.params.bubble_left_bg', '#F4F1EA'),
            'bubble_right_bg': _check_hex(p.get('bubble_right_bg'), f'{label}.params.bubble_right_bg', tkn.get('accent_color', '#1F2937')),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', tkn.get('bg_color', '#0A0A0C')),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=92.0),
            'zoom_scale': _check_num(p.get('zoom_scale'), f'{label}.params.zoom_scale', 1.15, 1.85, default=1.42),
        }

    if recipe == 'editorial_title_bleed':
        allowed = {
            'theme', 'title', 'subtitle', 'kicker', 'index_label', 'layout',
            'font_role', 'text_color', 'accent_color', 'bg_color', 'bg_opacity',
            'grain', 'blend_mode',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for editorial_title_bleed: {sorted(unknown)}')
        t_name = theme_name or 'swiss_editorial'
        t_tok = tkn or STYLE_THEMES[t_name]
        layout = _check_text(p.get('layout'), f'{label}.params.layout', 16, default='asymmetric').lower()
        if layout not in ('asymmetric', 'split', 'bleed'):
            raise ValueError(f'{label}.params.layout must be asymmetric, split, or bleed')
        font_role = _check_text(p.get('font_role'), f'{label}.params.font_role', 16, default=t_tok.get('font_role', 'serif')).lower()
        if font_role not in ('serif', 'sans', 'display', 'brush'):
            raise ValueError(f'{label}.params.font_role must be serif, sans, display, or brush')
        blend_mode = _check_text(p.get('blend_mode'), f'{label}.params.blend_mode', 16, default='normal').lower()
        if blend_mode not in ('normal', 'difference', 'screen', 'overlay'):
            raise ValueError(f'{label}.params.blend_mode must be normal, difference, screen, or overlay')
        return {
            'theme': t_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'subtitle': _check_text(p.get('subtitle'), f'{label}.params.subtitle', 140, default=''),
            'kicker': _check_text(p.get('kicker'), f'{label}.params.kicker', 40, default=''),
            'index_label': _check_text(p.get('index_label'), f'{label}.params.index_label', 16, default=''),
            'layout': layout,
            'font_role': font_role,
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', '#F4F1EA'),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', t_tok['accent_color']),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', t_tok['bg_color']),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=0.0),
            'grain': _check_num(p.get('grain'), f'{label}.params.grain', 0.0, 0.25, default=0.06),
            'blend_mode': blend_mode,
        }

    if recipe == 'kinetic_brutalist_type':
        allowed = {
            'theme', 'lines', 'tag', 'accent_color', 'text_color', 'bg_color',
            'bg_opacity', 'stop_motion_fps', 'skew_deg',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for kinetic_brutalist_type: {sorted(unknown)}')
        t_name = theme_name or 'brutalist_kinetic'
        t_tok = tkn or STYLE_THEMES[t_name]
        lines_raw = p.get('lines')
        if not isinstance(lines_raw, list) or not (2 <= len(lines_raw) <= 5):
            raise ValueError(f'{label}.params.lines must contain 2..5 items')
        lines = []
        for idx, item in enumerate(lines_raw):
            if isinstance(item, str):
                lines.append({
                    'text': _check_text(item, f'{label}.params.lines[{idx}]', 28, required=True),
                    'highlight': (idx == 1),
                    'invert': False,
                })
            elif isinstance(item, dict):
                l_unk = set(item) - {'text', 'highlight', 'invert'}
                if l_unk:
                    raise ValueError(f'{label}.params.lines[{idx}] unsupported fields: {sorted(l_unk)}')
                lines.append({
                    'text': _check_text(item.get('text'), f'{label}.params.lines[{idx}].text', 28, required=True),
                    'highlight': _check_bool(item.get('highlight'), f'{label}.params.lines[{idx}].highlight', default=False),
                    'invert': _check_bool(item.get('invert'), f'{label}.params.lines[{idx}].invert', default=False),
                })
            else:
                raise ValueError(f'{label}.params.lines[{idx}] must be string or object')
        sm_fps = _check_int(p.get('stop_motion_fps'), f'{label}.params.stop_motion_fps', 0, 24, default=0)
        if sm_fps not in (0, 8, 12, 15, 24):
            raise ValueError(f'{label}.params.stop_motion_fps must be one of 0, 8, 12, 15, 24')
        return {
            'theme': t_name,
            'lines': lines,
            'tag': _check_text(p.get('tag'), f'{label}.params.tag', 32, default=''),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', t_tok['accent_color']),
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', '#F5F5F0'),
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', t_tok['bg_color']),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=0.0),
            'stop_motion_fps': sm_fps,
            'skew_deg': _check_num(p.get('skew_deg'), f'{label}.params.skew_deg', -12.0, 12.0, default=-4.0),
        }

    if recipe == 'mixed_media_cutout_burst':
        allowed = {
            'theme', 'title', 'callout', 'items', 'bg_color', 'paper_color',
            'ink_color', 'accent_color', 'bg_opacity', 'stop_motion_fps',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for mixed_media_cutout_burst: {sorted(unknown)}')
        t_name = theme_name or 'mixed_media_zine'
        t_tok = tkn or STYLE_THEMES[t_name]
        items_raw = p.get('items')
        if not isinstance(items_raw, list) or not (1 <= len(items_raw) <= 3):
            raise ValueError(f'{label}.params.items must contain 1..3 item objects')
        items = []
        for idx, it in enumerate(items_raw):
            if not isinstance(it, dict):
                raise ValueError(f'{label}.params.items[{idx}] must be an object')
            i_unk = set(it) - {'label', 'accent', 'image', 'video', 'source_in'}
            if i_unk:
                raise ValueError(f'{label}.params.items[{idx}] unsupported fields: {sorted(i_unk)}')
            if it.get('image') is not None and it.get('video') is not None:
                raise ValueError(f'{label}.params.items[{idx}] cannot specify both image and video')
            items.append({
                'label': _check_text(it.get('label'), f'{label}.params.items[{idx}].label', 32, default=f'切片 {idx + 1}'),
                'accent': _check_hex(it.get('accent'), f'{label}.params.items[{idx}].accent', ['#E53E30', '#F7DF4C', '#22D3EE'][idx % 3]),
                'image': _check_local_image(it.get('image'), f'{label}.params.items[{idx}].image', base_dir=base_dir),
                'video': _check_local_video(it.get('video'), f'{label}.params.items[{idx}].video', base_dir=base_dir),
                'source_in': _check_num(it.get('source_in'), f'{label}.params.items[{idx}].source_in', 0.0, 86400.0, default=0.0),
            })
        return {
            'theme': t_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 48, required=True),
            'callout': _check_text(p.get('callout'), f'{label}.params.callout', 40, default=''),
            'items': items,
            'bg_color': _check_hex(p.get('bg_color'), f'{label}.params.bg_color', t_tok['bg_color']),
            'paper_color': _check_hex(p.get('paper_color'), f'{label}.params.paper_color', '#F2E9D8'),
            'ink_color': _check_hex(p.get('ink_color'), f'{label}.params.ink_color', '#171614'),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', t_tok['accent_color']),
            'bg_opacity': _check_num(p.get('bg_opacity'), f'{label}.params.bg_opacity', 0.0, 100.0, default=0.0),
            'stop_motion_fps': _check_int(p.get('stop_motion_fps'), f'{label}.params.stop_motion_fps', 6, 24, default=12),
        }

    if recipe == 'minimal_lower_third_editorial':
        allowed = {
            'theme', 'title', 'subtitle', 'index_label', 'align', 'font_role',
            'text_color', 'accent_color', 'scrim_opacity',
        }
        unknown = set(p) - allowed
        if unknown:
            raise ValueError(f'{label}.params unsupported fields for minimal_lower_third_editorial: {sorted(unknown)}')
        t_name = theme_name or 'swiss_editorial'
        t_tok = tkn or STYLE_THEMES[t_name]
        align = _check_text(p.get('align'), f'{label}.params.align', 12, default='left').lower()
        if align not in ('left', 'right'):
            raise ValueError(f'{label}.params.align must be left or right')
        font_role = _check_text(p.get('font_role'), f'{label}.params.font_role', 16, default='serif').lower()
        if font_role not in ('serif', 'sans', 'display'):
            raise ValueError(f'{label}.params.font_role must be serif, sans, or display')
        return {
            'theme': t_name,
            'title': _check_text(p.get('title'), f'{label}.params.title', 80, required=True),
            'subtitle': _check_text(p.get('subtitle'), f'{label}.params.subtitle', 120, default=''),
            'index_label': _check_text(p.get('index_label'), f'{label}.params.index_label', 16, default=''),
            'align': align,
            'font_role': font_role,
            'text_color': _check_hex(p.get('text_color'), f'{label}.params.text_color', '#F4F1EA'),
            'accent_color': _check_hex(p.get('accent_color'), f'{label}.params.accent_color', t_tok['accent_color']),
            'scrim_opacity': _check_num(p.get('scrim_opacity'), f'{label}.params.scrim_opacity', 0.0, 60.0, default=24.0),
        }

    raise ValueError(f'Unsupported HyperFrames recipe: {recipe}')


def validate_overlay_spec(ov, base_dir=None, label='overlay'):
    """Validate and normalize a HyperFrames overlay entry in-place / returning normalized copy."""
    if not isinstance(ov, dict):
        raise ValueError(f'{label} must be an object')
    for bad_key in sorted(EFFECTCRAFT_ONLY_KEYS & set(ov)):
        raise ValueError(f'{label}.{bad_key} is only supported with backend="effectcraft"')
    if 'check' in ov and type(ov['check']) is not bool:
        raise ValueError(f'{label}.check must be boolean')
    if 'safe_zone' in ov and ov['safe_zone'] is not None:
        if not isinstance(ov['safe_zone'], str):
            raise ValueError(f'{label}.safe_zone must be a string')
        normalized_sz = ov['safe_zone'].strip().lower()
        if normalized_sz not in _ALLOWED_SAFE_ZONES:
            raise ValueError(
                f'{label}.safe_zone must be one of {sorted(_ALLOWED_SAFE_ZONES)}: {ov["safe_zone"]!r}'
            )
        ov['safe_zone'] = normalized_sz
    if 'allow_network' in ov and type(ov['allow_network']) is not bool:
        raise ValueError(f'{label}.allow_network must be boolean')
    if 'variables' in ov and not isinstance(ov['variables'], dict):
        raise ValueError(f'{label}.variables must be an object')

    has_recipe = 'recipe' in ov
    has_html = 'html' in ov
    if has_recipe == has_html:
        raise ValueError(f'{label} with backend="hyperframes" must specify exactly one of recipe or html')

    allow_network = bool(ov.get('allow_network', False))
    if 'font_path' in ov:
        raw_font = ov['font_path']
        if not isinstance(raw_font, str) or not raw_font.strip() or '\0' in raw_font:
            raise ValueError(f'{label}.font_path must be a non-empty file path')
        font_cand = Path(raw_font)
        if not font_cand.is_absolute() and base_dir is not None:
            font_cand = (Path(base_dir) / font_cand).resolve()
        else:
            font_cand = font_cand.resolve()
        if not font_cand.is_file():
            raise ValueError(f'{label}.font_path does not exist: {font_cand}')
        ov['font_path'] = str(font_cand)

    if 'fonts' in ov:
        raw_fonts = ov['fonts']
        if not isinstance(raw_fonts, dict) or not (1 <= len(raw_fonts) <= 8):
            raise ValueError(f'{label}.fonts must be a non-empty object of 1..8 font aliases')
        resolved_fonts = {}
        for alias, raw_f in raw_fonts.items():
            if not isinstance(alias, str) or not _SAFE_FONT_ALIAS_RE.fullmatch(alias):
                raise ValueError(f'{label}.fonts key {alias!r} must match {_SAFE_FONT_ALIAS_RE.pattern}')
            if not isinstance(raw_f, str) or not raw_f.strip() or '\0' in raw_f:
                raise ValueError(f'{label}.fonts[{alias!r}] must be a non-empty file path')
            cand = Path(raw_f)
            if not cand.is_absolute() and base_dir is not None:
                cand = (Path(base_dir) / cand).resolve()
            else:
                cand = cand.resolve()
            if not cand.is_file():
                raise ValueError(f'{label}.fonts[{alias!r}] does not exist: {cand}')
            if cand.suffix.lower() not in _ALLOWED_FONT_EXTS:
                raise ValueError(f'{label}.fonts[{alias!r}] must have extension in {sorted(_ALLOWED_FONT_EXTS)}')
            resolved_fonts[alias] = str(cand)
        ov['fonts'] = resolved_fonts

    if has_recipe:
        if 'variables' in ov:
            raise ValueError(f'{label}.variables cannot be combined with recipe; use params instead')
        ov['params'] = _validate_recipe_params(ov['recipe'], ov.get('params'), label, base_dir=base_dir)
        return ov

    raw_html = ov['html']
    if not isinstance(raw_html, str) or not raw_html.strip() or '\0' in raw_html:
        raise ValueError(f'{label}.html must be a non-empty file path or HTML string')
    stripped = raw_html.lstrip()
    if stripped.startswith('<'):
        _check_offline_html_text(stripped, f'{label}.html', allow_network)
    else:
        cand = Path(raw_html)
        if not cand.is_absolute() and base_dir is not None:
            cand = (Path(base_dir) / cand).resolve()
        else:
            cand = cand.resolve()
        if not cand.is_file():
            raise ValueError(f'{label}.html file not found: {cand}')
        ov['html'] = str(cand)
        _check_offline_html_text(cand.read_text(encoding='utf-8'), f'{label}.html', allow_network)
        for sub_name in ('compositions', 'blocks', 'components'):
            sub_dir = cand.parent / sub_name
            if sub_dir.is_dir():
                for sub_html in sorted(sub_dir.rglob('*.html')):
                    _check_offline_html_text(sub_html.read_text(encoding='utf-8'), f'{label}.{sub_html.name}', allow_network)
    return ov


def _logical_viewport(width, height):
    """Scale any canvas so the short side is always 1080 logical px, keeping fonts >= 28px and zero clipping."""
    scale = min(float(width), float(height)) / 1080.0
    lw = round(float(width) / scale, 3)
    lh = round(float(height) / scale, 3)
    return scale, lw, lh, (width < height)


def _shell_html(width, height, fps, duration, *, scale, lw, lh, card_id, role_font_urls=None):
    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={width}, height={height}" />
    <script src="vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
{_role_font_faces_css('vendor', role_font_urls)}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        margin: 0;
        width: {width}px;
        height: {height}px;
        overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #stage-scale {{
        position: relative;
        width: {lw}px;
        height: {lh}px;
        transform: scale({scale:.6f});
        transform-origin: top left;
        background: transparent;
      }}
      .clip {{
        position: absolute;
        inset: 0;
        width: {lw}px;
        height: {lh}px;
      }}
    </style>
  </head>
  <body>
    <div
      id="root"
      data-composition-id="main"
      data-start="0"
      data-duration="{duration}"
      data-width="{width}"
      data-height="{height}"
      data-fps="{fps}"
    >
      <div id="stage-scale">
        <div
          id="{card_id}-slot"
          class="clip"
          data-composition-id="{card_id}"
          data-composition-src="compositions/card.html"
          data-start="0"
          data-duration="{duration}"
          data-track-index="0"
        ></div>
      </div>
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_kpi_bar_chart_card(p, *, lw, lh, portrait, duration):
    bg_rgba = _hex_to_rgba_css(p['bg_color'], p['bg_opacity'])
    accent = p['accent_color']
    highlight = p['highlight_color']
    card_w = min(920, int(lw - 112)) if portrait else 880
    card_h = 900 if portrait else 860
    if portrait or p['position'] == 'center':
        pos_css = f'left: 50%; margin-left: {-card_w // 2}px; top: {max(60, int((lh - card_h) // 2))}px;'
    elif p['position'] == 'left':
        pos_css = f'left: 80px; top: {max(60, int((lh - card_h) // 2))}px;'
    else:
        pos_css = f'right: 80px; top: {max(60, int((lh - card_h) // 2))}px;'

    bars = p['bars']
    max_val = max(b['value'] for b in bars)
    bar_max_h = 168
    svg_w = card_w - 88
    trend_h = 84
    col_step = svg_w / len(bars)
    pts = []
    bars_html = []
    labels_html = []
    for i, b in enumerate(bars):
        bh = max(24, round(bar_max_h * (b['value'] / max_val)))
        hl_cls = ' peak' if b['highlight'] else ''
        bars_html.append(
            f'<div class="bar-col"><div class="bar-inner">'
            f'<span class="bar-val{hl_cls}" id="val-{i + 1}">{html_lib.escape(b["display"])}</span>'
            f'<div class="bar-fill{hl_cls}" id="bar-{i + 1}" style="height:{bh}px;"></div>'
            f'</div></div>'
        )
        labels_html.append(f'<span class="x-label">{html_lib.escape(b["label"])}</span>')
        cx = round(col_step * (i + 0.5), 1)
        cy = round(trend_h - 14 - ((b['value'] / max_val) * (trend_h - 30)), 1)
        pts.append((cx, cy, b['highlight']))

    trend_svg = ''
    if p['show_trend'] and len(pts) >= 2:
        d_cmds = [f'M {pts[0][0]} {pts[0][1]}']
        for (x0, y0, _), (x1, y1, _) in zip(pts, pts[1:]):
            mx = round((x0 + x1) * 0.5, 1)
            d_cmds.append(f'C {mx} {y0}, {mx} {y1}, {x1} {y1}')
        circles = ''.join(
            f'<circle cx="{cx}" cy="{cy}" r="{8 if hl else 6}" '
            f'fill="{highlight if hl else accent}" stroke="#0A0A0C" stroke-width="3" />'
            for cx, cy, hl in pts
        )
        # Trend line sits inside its own dedicated header band above all bar labels: zero label overlap.
        trend_svg = (
            f'<div class="trend-band">'
            f'<svg id="trend-svg" viewBox="0 0 {svg_w} {trend_h}" fill="none">'
            f'<defs><clipPath id="trend-clip"><rect id="trend-clip-rect" x="0" y="0" width="0" height="{trend_h}" /></clipPath>'
            f'<linearGradient id="trend-grad" x1="0%" y1="0%" x2="100%" y2="0%">'
            f'<stop offset="0%" stop-color="{accent}" /><stop offset="100%" stop-color="{highlight}" />'
            f'</linearGradient></defs>'
            f'<g clip-path="url(#trend-clip)">'
            f'<path d="{" ".join(d_cmds)}" stroke="url(#trend-grad)" stroke-width="5" stroke-linecap="round" />'
            f'{circles}</g></svg></div>'
        )

    period_html = f'<span class="period-tag">{html_lib.escape(p["period"])}</span>' if p['period'] else ''
    sub_html = f'<p id="subhead">{html_lib.escape(p["subtitle"])}</p>' if p['subtitle'] else ''
    pill_html = f'<span class="kpi-pill">{html_lib.escape(p["pill_text"])}</span>' if p['pill_text'] else ''
    note_html = f'<span class="kpi-note">{html_lib.escape(p["note"])}</span>' if p['note'] else ''

    settle_t = round(min(duration * 0.58, 2.0), 3)
    counter_dur = round(max(0.25, settle_t - 0.12), 3)
    bar_span = max(0.2, settle_t - 0.55)
    bar_delays = [round(0.15 + (bar_span * i / max(1, len(bars) - 1)), 3) for i in range(len(bars))]
    bar_dur = round(min(0.45, max(0.2, settle_t * 0.28)), 3)
    fade_start = round(max(duration - 0.28, settle_t + 0.1), 3)

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={int(lw)}, height={int(lh)}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        margin: 0; width: {int(lw)}px; height: {int(lh)}px;
        overflow: hidden; background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{ position: relative; width: {int(lw)}px; height: {int(lh)}px; background: transparent; }}
      #card {{
        position: absolute; {pos_css}
        width: {card_w}px; height: {card_h}px; padding: 38px 44px;
        border-radius: 12px; background: {bg_rgba};
        border: 1.5px solid {accent}; box-shadow: 0 20px 44px rgba(0, 0, 0, 0.56);
        display: flex; flex-direction: column; justify-content: space-between;
      }}
      .badge-row {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }}
      .badge {{
        display: inline-flex; align-items: center; gap: 10px; padding: 6px 14px;
        border-radius: 4px; background: rgba(244, 241, 234, 0.08);
        border: 1px solid {accent}; color: #F4F1EA; font-size: 28px; font-weight: 700;
        font-family: "OpenEditMono", "OpenEditCJK", monospace; letter-spacing: 0.1em; text-transform: uppercase;
      }}
      .badge-dot {{ width: 10px; height: 10px; border-radius: 2px; background: {accent}; }}
      .period-tag {{ color: #D6D1C7; font-size: 28px; font-weight: 600; font-family: "OpenEditMono", "OpenEditCJK", monospace; }}
      #headline {{ color: #F4F1EA; font-size: 48px; font-weight: 700; line-height: 1.2; }}
      #subhead {{ color: #D6D1C7; font-size: 28px; margin-top: 8px; line-height: 1.35; }}
      .kpi-panel {{
        display: flex; align-items: center; justify-content: space-between;
        padding: 18px 26px; border-radius: 8px;
        background: rgba(10, 10, 12, 0.94); border: 1px solid rgba(244, 241, 234, 0.18);
      }}
      .kpi-label {{ color: #D6D1C7; font-size: 28px; font-weight: 600; }}
      #kpi-value {{
        color: {highlight}; font-size: 72px; font-weight: 800; line-height: 1.05;
        font-family: "OpenEditDisplay", "OpenEditCJK", sans-serif;
        font-variant-numeric: tabular-nums; margin-top: 4px;
      }}
      .kpi-side {{ display: flex; flex-direction: column; align-items: flex-end; gap: 8px; }}
      .kpi-pill {{
        padding: 6px 16px; border-radius: 10px; background: rgba(34, 197, 94, 0.2);
        border: 1px solid rgba(74, 222, 128, 0.55); color: #86EFAC; font-size: 28px; font-weight: 700;
      }}
      .kpi-note {{ color: #CBD5E1; font-size: 28px; }}
      .chart-area {{ display: flex; flex-direction: column; justify-content: flex-end; }}
      .trend-band {{ width: 100%; height: {trend_h}px; margin-bottom: 6px; }}
      #trend-svg {{ width: 100%; height: {trend_h}px; display: block; }}
      .bars-wrap {{ position: relative; width: 100%; height: 224px; }}
      .grid-lines {{
        position: absolute; inset: 0; display: flex; flex-direction: column; justify-content: space-between; pointer-events: none;
      }}
      .grid-line {{ width: 100%; height: 1px; background: rgba(148, 163, 184, 0.22); }}
      .bars-row {{
        position: relative; z-index: 2; display: flex; align-items: flex-end; justify-content: space-around; height: 224px;
      }}
      .bar-col {{ flex: 1; height: 100%; display: flex; justify-content: center; }}
      .bar-inner {{
        width: 100%; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; gap: 8px;
      }}
      .bar-val {{
        color: #F8FAFC; font-size: 28px; font-weight: 700; font-variant-numeric: tabular-nums; opacity: 0;
      }}
      .bar-val.peak {{ color: {highlight}; font-size: 32px; }}
      .bar-fill {{
        width: 78px; border-radius: 6px 6px 2px 2px;
        background: linear-gradient(180deg, {accent} 0%, rgba(244, 241, 234, 0.25) 100%);
        transform-origin: bottom center; transform: scaleY(0.08);
      }}
      .bar-fill.peak {{
        background: linear-gradient(180deg, {highlight} 0%, {accent} 100%);
      }}
      .x-labels {{ display: flex; justify-content: space-around; padding-top: 12px; }}
      .x-label {{ flex: 1; text-align: center; color: #E2E8F0; font-size: 28px; font-weight: 600; }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="kpi_bar_chart" data-start="0" data-duration="{duration}" data-width="{int(lw)}" data-height="{int(lh)}">
      <div id="card">
        <div class="card-header">
          <div class="badge-row">
            <span class="badge"><span class="badge-dot"></span>{html_lib.escape(p['badge'])}</span>
            {period_html}
          </div>
          <h1 id="headline">{html_lib.escape(p['title'])}</h1>
          {sub_html}
        </div>
        <div class="kpi-panel">
          <div>
            <div class="kpi-label">{html_lib.escape(p['kpi_label'])}</div>
            <div id="kpi-value">{html_lib.escape(p['kpi_prefix'])}0{html_lib.escape(p['kpi_suffix'])}</div>
          </div>
          <div class="kpi-side">{pill_html}{note_html}</div>
        </div>
        <div class="chart-area">
          {trend_svg}
          <div class="bars-wrap">
            <div class="grid-lines"><div class="grid-line"></div><div class="grid-line"></div><div class="grid-line"></div><div class="grid-line"></div></div>
            <div class="bars-row">{''.join(bars_html)}</div>
          </div>
          <div class="x-labels">{''.join(labels_html)}</div>
        </div>
      </div>
    </div>
    <script>
      const kpiEl = document.getElementById("kpi-value");
      const kpiCfg = {json.dumps({'target': p['kpi_target'], 'prefix': p['kpi_prefix'], 'suffix': p['kpi_suffix'], 'decimals': p['kpi_decimals']}, ensure_ascii=False)};
      const state = {{ val: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#card", {{ x: 20, opacity: 0.96 }}, {{ x: 0, opacity: 1, duration: 0.3, ease: "power3.out" }}, 0.0);
      tl.to(state, {{
        val: kpiCfg.target, duration: {counter_dur}, ease: "power2.out",
        onUpdate: () => {{
          const num = kpiCfg.decimals > 0 ? state.val.toFixed(kpiCfg.decimals) : String(Math.round(state.val));
          kpiEl.textContent = kpiCfg.prefix + num + kpiCfg.suffix;
        }},
      }}, 0.12);
      const barDelays = {json.dumps(bar_delays)};
      barDelays.forEach((d, i) => {{
        const idx = i + 1;
        tl.to("#bar-" + idx, {{ scaleY: 1, duration: {bar_dur}, ease: "power3.out" }}, d);
        tl.fromTo("#val-" + idx, {{ y: 8, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.25, ease: "power2.out" }}, d + {round(bar_dur * 0.55, 3)});
      }});
      if (document.getElementById("trend-clip-rect")) {{
        tl.to("#trend-clip-rect", {{ attr: {{ width: {svg_w} }}, duration: {round(max(0.3, settle_t - 0.35), 3)}, ease: "power2.inOut" }}, 0.35);
      }}
      tl.to("#card", {{ opacity: 0.88, duration: 0.22, ease: "power2.in" }}, {fade_start});
      window.__timelines = window.__timelines || {{}};
      window.__timelines["kpi_bar_chart"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_kpi_counter_banner_card(p, *, lw, lh, portrait, duration):
    bg_rgba = _hex_to_rgba_css(p['bg_color'], p['bg_opacity'])
    accent = p['accent_color']
    highlight = p['highlight_color']
    card_w = min(960, int(lw - 96)) if portrait else int(lw - 180)
    if p['position'] == 'top':
        pos_css = f'left: {int((lw - card_w) // 2)}px; top: 72px;'
    elif p['position'] == 'center':
        pos_css = f'left: {int((lw - card_w) // 2)}px; top: 50%; transform: translateY(-50%);'
    else:
        pos_css = f'left: {int((lw - card_w) // 2)}px; bottom: 72px;'

    cards = []
    js_cfgs = []
    for idx, m in enumerate(p['metrics']):
        color = highlight if m['accent'] else '#FFFFFF'
        init_txt = f"{m['prefix']}0{m['suffix']}"
        cards.append(
            f'<div class="metric-box">'
            f'<div class="metric-label">{html_lib.escape(m["label"])}</div>'
            f'<div class="metric-num" id="m-val-{idx}" style="color:{color};">{html_lib.escape(init_txt)}</div>'
            f'</div>'
        )
        js_cfgs.append(m)

    settle_t = round(min(duration * 0.58, 2.0), 3)
    cols_css = 'grid-template-columns: repeat(2, 1fr);' if (portrait and len(p['metrics']) > 2) else f'grid-template-columns: repeat({len(p["metrics"])}, 1fr);'

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={int(lw)}, height={int(lh)}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{ font-family: "OpenEditCJK"; src: url("../vendor/cjk.ttf") format("truetype"); font-weight: 100 900; font-style: normal; }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {int(lw)}px; height: {int(lh)}px; overflow: hidden; background: transparent !important; font-family: "OpenEditCJK", sans-serif; }}
      #card-root {{ position: relative; width: {int(lw)}px; height: {int(lh)}px; background: transparent; }}
      #banner {{
        position: absolute; {pos_css} width: {card_w}px; padding: 34px 44px;
        border-radius: 12px; background: {bg_rgba}; border: 1.5px solid {accent};
        box-shadow: 0 20px 44px rgba(0, 0, 0, 0.56); display: flex; flex-direction: column; gap: 24px;
      }}
      .top-bar {{ display: flex; align-items: center; justify-content: space-between; gap: 20px; }}
      .badge {{ padding: 6px 14px; border-radius: 4px; background: rgba(244,241,234,0.08); border: 1px solid {accent}; color: #F4F1EA; font-size: 28px; font-weight: 700; font-family: "OpenEditMono", "OpenEditCJK", monospace; letter-spacing: 0.1em; text-transform: uppercase; }}
      .title {{ color: #F4F1EA; font-size: 38px; font-weight: 700; }}
      .grid {{ display: grid; {cols_css} gap: 24px; }}
      .metric-box {{ padding: 20px 24px; border-radius: 8px; background: rgba(10, 10, 12, 0.92); border: 1px solid rgba(244,241,234,0.18); }}
      .metric-label {{ color: #D6D1C7; font-size: 28px; font-weight: 600; }}
      .metric-num {{ font-size: 64px; font-weight: 800; line-height: 1.1; margin-top: 8px; font-family: "OpenEditDisplay", "OpenEditCJK", sans-serif; font-variant-numeric: tabular-nums; }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="kpi_counter_banner" data-start="0" data-duration="{duration}" data-width="{int(lw)}" data-height="{int(lh)}">
      <div id="banner">
        <div class="top-bar"><h1 class="title">{html_lib.escape(p['title'])}</h1><span class="badge">{html_lib.escape(p['badge'])}</span></div>
        <div class="grid">{''.join(cards)}</div>
      </div>
    </div>
    <script>
      const cfgs = {json.dumps(js_cfgs, ensure_ascii=False)};
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#banner", {{ y: 18, opacity: 0.95 }}, {{ y: 0, opacity: 1, duration: 0.3, ease: "power3.out" }}, 0.0);
      cfgs.forEach((cfg, i) => {{
        const el = document.getElementById("m-val-" + i);
        const st = {{ v: 0 }};
        tl.to(st, {{
          v: cfg.target, duration: {round(max(0.25, settle_t - 0.1), 3)}, ease: "power2.out",
          onUpdate: () => {{
            const s = cfg.decimals > 0 ? st.v.toFixed(cfg.decimals) : String(Math.round(st.v));
            el.textContent = cfg.prefix + s + cfg.suffix;
          }},
        }}, 0.1);
      }});
      tl.to("#banner", {{ opacity: 0.88, duration: 0.22 }}, {round(max(duration - 0.26, settle_t + 0.1), 3)});
      window.__timelines = window.__timelines || {{}};
      window.__timelines["kpi_counter_banner"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_comparison_table_card(p, *, lw, lh, portrait, duration):
    bg_rgba = _hex_to_rgba_css(p['bg_color'], p['bg_opacity'])
    accent = p['accent_color']
    highlight = p['highlight_color']
    card_w = min(940, int(lw - 96)) if portrait else 1120
    if portrait or p['position'] == 'center':
        pos_css = f'left: {int((lw - card_w) // 2)}px; top: 50%; transform: translateY(-50%);'
    elif p['position'] == 'left':
        pos_css = 'left: 80px; top: 50%; transform: translateY(-50%);'
    else:
        pos_css = 'right: 80px; top: 50%; transform: translateY(-50%);'

    rows_html = []
    for idx, r in enumerate(p['rows']):
        rows_html.append(
            f'<div class="row" id="cmp-row-{idx}">'
            f'<div class="cell label">{html_lib.escape(r["label"])}</div>'
            f'<div class="cell left">{html_lib.escape(r["left"])}</div>'
            f'<div class="cell right">{html_lib.escape(r["right"])}</div>'
            f'</div>'
        )
    sub_html = f'<p class="sub">{html_lib.escape(p["subtitle"])}</p>' if p['subtitle'] else ''
    settle_t = round(min(duration * 0.58, 2.0), 3)
    row_delays = [round(0.15 + (max(0.2, settle_t - 0.35) * i / max(1, len(p['rows']))), 3) for i in range(len(p['rows']))]

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={int(lw)}, height={int(lh)}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{ font-family: "OpenEditCJK"; src: url("../vendor/cjk.ttf") format("truetype"); font-weight: 100 900; font-style: normal; }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {int(lw)}px; height: {int(lh)}px; overflow: hidden; background: transparent !important; font-family: "OpenEditCJK", sans-serif; }}
      #card-root {{ position: relative; width: {int(lw)}px; height: {int(lh)}px; background: transparent; }}
      #card {{
        position: absolute; {pos_css} width: {card_w}px; padding: 40px 44px;
        border-radius: 12px; background: {bg_rgba}; border: 1.5px solid {accent};
        box-shadow: 0 20px 44px rgba(0, 0, 0, 0.56); display: flex; flex-direction: column; gap: 22px;
      }}
      .hdr {{ display: flex; align-items: center; justify-content: space-between; }}
      .badge {{ padding: 6px 14px; border-radius: 4px; background: rgba(244,241,234,0.08); border: 1px solid {accent}; color: #F4F1EA; font-size: 28px; font-weight: 700; font-family: "OpenEditMono", "OpenEditCJK", monospace; letter-spacing: 0.1em; text-transform: uppercase; }}
      .title {{ color: #F4F1EA; font-size: 46px; font-weight: 700; }}
      .sub {{ color: #D6D1C7; font-size: 28px; }}
      .tbl-head, .row {{ display: grid; grid-template-columns: 1.1fr 1fr 1.15fr; gap: 16px; align-items: center; }}
      .tbl-head {{ padding: 14px 20px; border-radius: 6px; background: rgba(10, 10, 12, 0.94); color: #D6D1C7; font-size: 28px; font-weight: 700; }}
      .tbl-head .rh {{ color: {highlight}; }}
      .row {{ padding: 18px 20px; border-radius: 6px; background: rgba(24, 24, 28, 0.78); border: 1px solid rgba(244,241,234,0.14); }}
      .cell {{ font-size: 30px; font-weight: 600; }}
      .cell.label {{ color: #E2E8F0; }}
      .cell.left {{ color: #CBD5E1; }}
      .cell.right {{ color: {highlight}; font-weight: 800; }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="comparison_table" data-start="0" data-duration="{duration}" data-width="{int(lw)}" data-height="{int(lh)}">
      <div id="card">
        <div class="hdr"><h1 class="title">{html_lib.escape(p['title'])}</h1><span class="badge">{html_lib.escape(p['badge'])}</span></div>
        {sub_html}
        <div class="tbl-head"><span>对比维度</span><span>{html_lib.escape(p['left_header'])}</span><span class="rh">{html_lib.escape(p['right_header'])}</span></div>
        {''.join(rows_html)}
      </div>
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#card", {{ y: 16, opacity: 0.95 }}, {{ y: 0, opacity: 1, duration: 0.28, ease: "power3.out" }}, 0.0);
      const delays = {json.dumps(row_delays)};
      delays.forEach((d, i) => {{
        tl.fromTo("#cmp-row-" + i, {{ x: 24, opacity: 0.2 }}, {{ x: 0, opacity: 1, duration: 0.3, ease: "power2.out" }}, d);
      }});
      tl.to("#card", {{ opacity: 0.88, duration: 0.22 }}, {round(max(duration - 0.26, settle_t + 0.1), 3)});
      window.__timelines = window.__timelines || {{}};
      window.__timelines["comparison_table"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_milestone_progress_card(p, *, lw, lh, portrait, duration):
    bg_rgba = _hex_to_rgba_css(p['bg_color'], p['bg_opacity'])
    accent = p['accent_color']
    highlight = p['highlight_color']
    card_w = min(940, int(lw - 96)) if portrait else 880
    if portrait or p['position'] == 'center':
        pos_css = f'left: {int((lw - card_w) // 2)}px; top: 50%; transform: translateY(-50%);'
    elif p['position'] == 'left':
        pos_css = 'left: 80px; top: 50%; transform: translateY(-50%);'
    else:
        pos_css = 'right: 80px; top: 50%; transform: translateY(-50%);'

    steps_html = []
    for idx, st in enumerate(p['steps']):
        is_last = idx == len(p['steps']) - 1
        fill_bg = f'linear-gradient(90deg, {accent}, {highlight})' if is_last else accent
        steps_html.append(
            f'<div class="step">'
            f'<div class="step-top"><span class="step-lbl">{html_lib.escape(st["label"])}</span>'
            f'<span class="step-val" style="color:{highlight if is_last else "#FFFFFF"};">{html_lib.escape(st["value"])}</span></div>'
            f'<div class="track"><div class="fill" id="step-fill-{idx}" style="width:{st["percent"]}%;background:{fill_bg};"></div></div>'
            f'</div>'
        )
    settle_t = round(min(duration * 0.58, 2.0), 3)
    delays = [round(0.15 + (max(0.2, settle_t - 0.45) * i / max(1, len(p['steps']))), 3) for i in range(len(p['steps']))]

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={int(lw)}, height={int(lh)}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{ font-family: "OpenEditCJK"; src: url("../vendor/cjk.ttf") format("truetype"); font-weight: 100 900; font-style: normal; }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: {int(lw)}px; height: {int(lh)}px; overflow: hidden; background: transparent !important; font-family: "OpenEditCJK", sans-serif; }}
      #card-root {{ position: relative; width: {int(lw)}px; height: {int(lh)}px; background: transparent; }}
      #card {{
        position: absolute; {pos_css} width: {card_w}px; padding: 40px 44px;
        border-radius: 12px; background: {bg_rgba}; border: 1.5px solid {accent};
        box-shadow: 0 20px 44px rgba(0, 0, 0, 0.56); display: flex; flex-direction: column; gap: 26px;
      }}
      .hdr {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; }}
      .badge {{ padding: 6px 14px; border-radius: 4px; background: rgba(244,241,234,0.08); border: 1px solid {accent}; color: #F4F1EA; font-size: 28px; font-weight: 700; font-family: "OpenEditMono", "OpenEditCJK", monospace; letter-spacing: 0.1em; text-transform: uppercase; }}
      .title {{ color: #F4F1EA; font-size: 46px; font-weight: 700; }}
      .step {{ display: flex; flex-direction: column; gap: 10px; }}
      .step-top {{ display: flex; justify-content: space-between; align-items: baseline; }}
      .step-lbl {{ color: #E2DFD7; font-size: 30px; font-weight: 600; }}
      .step-val {{ font-size: 32px; font-weight: 800; font-family: "OpenEditMono", "OpenEditCJK", monospace; font-variant-numeric: tabular-nums; }}
      .track {{ width: 100%; height: 14px; border-radius: 3px; background: rgba(28, 28, 34, 0.95); overflow: hidden; }}
      .fill {{ height: 100%; border-radius: 3px; transform-origin: left center; transform: scaleX(0.08); }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="milestone_progress" data-start="0" data-duration="{duration}" data-width="{int(lw)}" data-height="{int(lh)}">
      <div id="card">
        <div class="hdr"><h1 class="title">{html_lib.escape(p['title'])}</h1><span class="badge">{html_lib.escape(p['badge'])}</span></div>
        {''.join(steps_html)}
      </div>
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#card", {{ x: 18, opacity: 0.95 }}, {{ x: 0, opacity: 1, duration: 0.28, ease: "power3.out" }}, 0.0);
      const delays = {json.dumps(delays)};
      delays.forEach((d, i) => {{
        tl.to("#step-fill-" + i, {{ scaleX: 1, duration: 0.45, ease: "power3.out" }}, d);
      }});
      tl.to("#card", {{ opacity: 0.88, duration: 0.22 }}, {round(max(duration - 0.26, settle_t + 0.1), 3)});
      window.__timelines = window.__timelines || {{}};
      window.__timelines["milestone_progress"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_viewfinder_hud_card(p, *, lw, lh, portrait, duration):
    del portrait
    m = p['margin_px']
    w, h = int(lw), int(lh)
    arm = max(32, min(64, round(min(w, h) * 0.045)))
    cc = p['corner_color']
    rc = p['rec_color']
    ac = p['accent_color']
    pill_bg = f'rgba(11, 15, 25, {round(p["pill_opacity"], 3)})'
    cx, cy = w // 2, h // 2
    crosshair_svg = ''
    if p['show_crosshair']:
        g, ln = 16, 26
        crosshair_svg = (
            f'<g stroke="{cc}" stroke-opacity="0.52" stroke-width="2" stroke-linecap="round">'
            f'<line x1="{cx - g - ln}" y1="{cy}" x2="{cx - g}" y2="{cy}" />'
            f'<line x1="{cx + g}" y1="{cy}" x2="{cx + g + ln}" y2="{cy}" />'
            f'<line x1="{cx}" y1="{cy - g - ln}" x2="{cx}" y2="{cy - g}" />'
            f'<line x1="{cx}" y1="{cy + g}" x2="{cx}" y2="{cy + g + ln}" />'
            f'</g>'
        )
    corners_svg = (
        f'<path d="M {m} {m + arm} L {m} {m} L {m + arm} {m}" />'
        f'<path d="M {w - m - arm} {m} L {w - m} {m} L {w - m} {m + arm}" />'
        f'<path d="M {m} {h - m - arm} L {m} {h - m} L {m + arm} {h - m}" />'
        f'<path d="M {w - m - arm} {h - m} L {w - m} {h - m} L {w - m} {h - m - arm}" />'
    )
    rec_pill = ''
    if p['show_rec']:
        rec_pill = (
            f'<div class="hud-pill top-left">'
            f'<span id="rec-dot"></span><span>{html_lib.escape(p["rec_label"])}</span>'
            f'</div>'
        )
    top_right_pill = (
        f'<div class="hud-pill top-right"><span class="accent-bar"></span>'
        f'<span>{html_lib.escape(p["top_right"])}</span></div>'
    ) if p['top_right'] else ''
    bot_left_pill = (
        f'<div class="hud-pill bot-left"><span>{html_lib.escape(p["bottom_left"])}</span></div>'
    ) if p['bottom_left'] else ''
    pad_in = m + 18

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", "Consolas", monospace;
      }}
      #hud-root {{ position: relative; width: {w}px; height: {h}px; background: transparent; }}
      #hud-svg {{
        position: absolute; inset: 0; width: {w}px; height: {h}px; pointer-events: none;
        filter: drop-shadow(0 2px 5px rgba(0, 0, 0, 0.72));
      }}
      .hud-pill {{
        position: absolute; display: inline-flex; align-items: center; gap: 10px;
        padding: 7px 16px; border-radius: 999px; background: {pill_bg};
        border: 1.5px solid rgba(255, 255, 255, 0.24);
        color: #F8FAFC; font-size: 26px; font-weight: 700; letter-spacing: 0.08em;
        font-variant-numeric: tabular-nums;
        box-shadow: 0 4px 14px rgba(0, 0, 0, 0.42);
      }}
      .top-left {{ top: {pad_in}px; left: {pad_in}px; }}
      .top-right {{ top: {pad_in}px; right: {pad_in}px; }}
      .bot-left {{ bottom: {pad_in}px; left: {pad_in}px; }}
      .bot-right {{ bottom: {pad_in}px; right: {pad_in}px; border-color: {ac}; }}
      #rec-dot {{
        width: 14px; height: 14px; border-radius: 50%; background: {rc};
        box-shadow: 0 0 10px {rc};
      }}
      .accent-bar {{ width: 5px; height: 18px; border-radius: 3px; background: {ac}; }}
    </style>
  </head>
  <body>
    <div id="hud-root" data-composition-id="viewfinder_hud" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      <svg id="hud-svg" viewBox="0 0 {w} {h}" fill="none">
        <g stroke="{cc}" stroke-width="4" stroke-linecap="square" stroke-linejoin="miter">{corners_svg}</g>
        {crosshair_svg}
      </svg>
      {rec_pill}
      {top_right_pill}
      {bot_left_pill}
      <div class="hud-pill bot-right"><span id="tc-readout">00:00:00:00</span></div>
    </div>
    <script>
      const tcEl = document.getElementById("tc-readout");
      const dotEl = document.getElementById("rec-dot");
      const cfg = {json.dumps({'start': p['start_seconds'], 'fps': p['timecode_fps'], 'blinkHz': p['blink_hz']})};
      const st = {{ t: 0 }};
      function syncHud() {{
        const abs = cfg.start + st.t;
        const framesTotal = Math.max(0, Math.floor(abs * cfg.fps + 1e-4));
        const ff = framesTotal % cfg.fps;
        const secsTotal = Math.floor(framesTotal / cfg.fps);
        const ss = secsTotal % 60;
        const mm = Math.floor(secsTotal / 60) % 60;
        const hh = Math.floor(secsTotal / 3600);
        const p2 = n => String(n).padStart(2, "0");
        tcEl.textContent = `${{p2(hh)}}:${{p2(mm)}}:${{p2(ss)}}:${{p2(ff)}}`;
        if (dotEl) {{
          const ph = (st.t * cfg.blinkHz) % 1.0;
          dotEl.style.opacity = ph < 0.55 ? "1" : "0.18";
        }}
      }}
      const tl = gsap.timeline({{ paused: true }});
      tl.to(st, {{ t: {duration}, duration: {duration}, ease: "none", onUpdate: syncHud }}, 0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["viewfinder_hud"] = tl;
      syncHud();
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_polaroid_grid_card(p, *, lw, lh, portrait, duration, asset_urls):
    w, h = int(lw), int(lh)
    cards = p['cards']
    count = len(cards)
    use_grid = (p['layout'] == 'grid_2x2') or (p['layout'] == 'auto' and (portrait or count == 4))
    if use_grid:
        cols, rows = 2, (count + 1) // 2
        gap_x, gap_y = (64, 48) if portrait else (112, 62)
        card_h = min(400, int((h - 150 - gap_y * (rows - 1)) / rows))
        card_w = min(400 if portrait else 330, round(card_h / 1.22))
        total_w = cols * card_w + (cols - 1) * gap_x
        total_h = rows * card_h + (rows - 1) * gap_y
        x0 = (w - total_w) * 0.5
        y0 = (h - total_h) * 0.5
        centers = []
        for idx in range(count):
            r, c = divmod(idx, cols)
            centers.append((round(x0 + c * (card_w + gap_x) + card_w * 0.5, 1),
                            round(y0 + r * (card_h + gap_y) + card_h * 0.5, 1)))
    else:
        gap_x = 128 if count <= 3 else 78
        card_w = min(330, int((w - 160 - gap_x * (count - 1)) / count))
        card_h = min(int(h * 0.72), round(card_w * 1.24))
        total_w = count * card_w + (count - 1) * gap_x
        x0 = (w - total_w) * 0.5
        cy = round(h * 0.5, 1)
        centers = [(round(x0 + idx * (card_w + gap_x) + card_w * 0.5, 1), cy) for idx in range(count)]

    cards_html = []
    for idx, (card, (cx, cy)) in enumerate(zip(cards, centers)):
        left_px = round(cx - card_w * 0.5, 1)
        top_px = round(cy - card_h * 0.5, 1)
        rot = card['tilt_deg']
        if card.get('video'):
            src = html_lib.escape(asset_urls[f'card_{idx}'])
            media_html = f'<video id="hf-vid-{idx}" src="{src}" data-start="0" data-duration="{duration}" muted playsinline preload="auto"></video>'
        elif card.get('image'):
            src = html_lib.escape(asset_urls[f'card_{idx}'])
            media_html = f'<img src="{src}" alt="" />'
        else:
            media_html = f'<div class="ph-bg" style="--ac:{p["accent_color"]};"><span>#{idx + 1:02d}</span></div>'
        sub_html = f'<div class="card-sub">{html_lib.escape(card["sublabel"])}</div>' if card['sublabel'] else ''
        cards_html.append(
            f'<div class="polaroid" id="pol-{idx}" '
            f'style="left:{left_px}px;top:{top_px}px;width:{card_w}px;height:{card_h}px;--rot:{rot}deg;">'
            f'<div class="photo-box">{media_html}</div>'
            f'<div class="caption-box"><div class="card-title">{html_lib.escape(card["label"])}</div>{sub_html}</div>'
            f'</div>'
        )

    circle_svg = ''
    hl = p['highlight_index']
    if hl is not None:
        hx, hy = centers[hl]
        rx = round(card_w * 0.72 + 18, 1)
        ry = round(card_h * 0.72 + 18, 1)
        perim = round(2.0 * math.pi * math.sqrt(0.5 * (rx * rx + ry * ry)) + 24.0, 1)
        rot_deg = cards[hl]['tilt_deg']
        circle_svg = (
            f'<svg id="hl-svg" viewBox="0 0 {w} {h}" fill="none">'
            f'<ellipse id="hl-ring-1" cx="{hx}" cy="{hy}" rx="{rx}" ry="{ry}" '
            f'transform="rotate({rot_deg:.1f} {hx} {hy})" '
            f'stroke="{p["circle_color"]}" stroke-width="6.5" stroke-linecap="round" '
            f'stroke-dasharray="{perim}" stroke-dashoffset="{perim}" />'
            f'<ellipse id="hl-ring-2" cx="{round(hx + 3, 1)}" cy="{round(hy - 2, 1)}" rx="{round(rx + 6, 1)}" ry="{round(ry + 6, 1)}" '
            f'transform="rotate({rot_deg - 1.5:.1f} {hx} {hy})" '
            f'stroke="{p["circle_color"]}" stroke-opacity="0.72" stroke-width="3.5" stroke-linecap="round" '
            f'stroke-dasharray="{perim}" stroke-dashoffset="{perim}" />'
            f'</svg>'
        )

    stagger = p['stagger']
    settle_t = round(min(duration * 0.45, 0.32 + stagger * max(0, count - 1) + 0.15), 3)
    fade_t = round(max(settle_t + 0.25, duration - 0.25), 3)

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #stage {{ position: relative; width: {w}px; height: {h}px; background: transparent; }}
      .polaroid {{
        position: absolute; background: {p['frame_color']}; border-radius: 8px;
        padding: 16px 16px 12px 16px;
        box-shadow: 0 18px 42px rgba(2, 6, 23, 0.56);
        display: flex; flex-direction: column;
        transform: rotate(var(--rot));
      }}
      .photo-box {{
        flex: 1; width: 100%; overflow: hidden; border-radius: 4px;
        background: #141224; position: relative;
      }}
      .photo-box img, .photo-box video {{ width: 100%; height: 100%; object-fit: cover; object-position: center 22%; display: block; }}
      .ph-bg {{
        width: 100%; height: 100%;
        background: radial-gradient(circle at 30% 30%, color-mix(in srgb, var(--ac) 34%, #111827), #0B0D14);
        display: flex; align-items: center; justify-content: center;
        color: rgba(255, 255, 255, 0.72); font-size: 40px; font-weight: 800; letter-spacing: 0.1em;
      }}
      .caption-box {{
        height: 74px; padding-top: 10px;
        display: flex; flex-direction: column; justify-content: center; align-items: center; text-align: center;
      }}
      .card-title {{ color: {p['ink_color']}; font-size: 28px; font-weight: 800; line-height: 1.15; }}
      .card-sub {{ color: {p['ink_color']}; opacity: 0.72; font-size: 20px; font-weight: 600; margin-top: 2px; }}
      #hl-svg {{ position: absolute; inset: 0; width: {w}px; height: {h}px; pointer-events: none; filter: drop-shadow(0 0 8px rgba(239, 68, 68, 0.55)); }}
    </style>
  </head>
  <body>
    <div id="stage" data-composition-id="polaroid_grid" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      {''.join(cards_html)}
      {circle_svg}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      const count = {count};
      for (let i = 0; i < count; i++) {{
        tl.fromTo("#pol-" + i,
          {{ y: 36, scale: 0.86, opacity: 0 }},
          {{ y: 0, scale: 1, opacity: 1, duration: 0.34, ease: "back.out(1.4)" }},
          i * {stagger}
        );
      }}
      if (document.getElementById("hl-ring-1")) {{
        const drawStart = Math.min({round(settle_t * 0.78, 3)}, {round(count * stagger, 3)});
        tl.to("#hl-ring-1", {{ strokeDashoffset: 0, duration: 0.42, ease: "power2.out" }}, drawStart);
        tl.to("#hl-ring-2", {{ strokeDashoffset: 0, duration: 0.36, ease: "power2.out" }}, drawStart + 0.08);
      }}
      tl.to("#stage", {{ opacity: 0, duration: 0.22, ease: "power2.in" }}, {fade_t});
      window.__timelines = window.__timelines || {{}};
      window.__timelines["polaroid_grid"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_filmstrip_reel_card(p, *, lw, lh, portrait, duration, asset_urls):
    del portrait
    w, h = int(lw), int(lh)
    strip_h = max(320, int(round(h * p['height_ratio'])))
    strip_top = max(24, min(h - strip_h - 24, int(round(h * p['position_y'] - strip_h * 0.5))))
    band_h = 34
    sprocket_h = 24
    inner_h = max(140, strip_h - 2 * (band_h + sprocket_h + 12))
    frame_w = max(220, int(round(inner_h * 1.42)))
    gap = 18
    frames = p['frames']
    n_frames = len(frames)
    track_w = n_frames * frame_w + (n_frames + 1) * gap
    if n_frames > 0 and track_w < w:
        frame_w = max(frame_w, (w - (n_frames + 1) * gap) // n_frames)
        track_w = n_frames * frame_w + (n_frames + 1) * gap
    shift_x = max(0, track_w - w + 40)

    sp_step = 44
    sp_count = (w // sp_step) + 3
    sprockets = ''.join(
        f'<rect x="{i * sp_step + 14}" y="4" width="22" height="15" rx="3.5" fill="#040508" stroke="rgba(255,255,255,0.22)" stroke-width="1" />'
        for i in range(sp_count)
    )
    sprocket_svg = f'<svg class="sprocket-svg" viewBox="0 0 {w} {sprocket_h}" preserveAspectRatio="none">{sprockets}</svg>'

    frames_html = []
    for idx, fr in enumerate(frames):
        if fr.get('video'):
            src = html_lib.escape(asset_urls[f'frame_{idx}'])
            media = f'<video id="hf-vid-{idx}" src="{src}" data-start="0" data-duration="{duration}" muted playsinline preload="auto"></video>'
        elif fr.get('image'):
            media = f'<img src="{html_lib.escape(asset_urls[f"frame_{idx}"])}" alt="" />'
        else:
            media = f'<div class="cell-ph"><span>FRAME {idx + 1:02d}</span></div>'
        frames_html.append(
            f'<div class="film-cell" style="width:{frame_w}px;height:{inner_h}px;">'
            f'{media}'
            f'<span class="cell-num">{html_lib.escape(fr["label"])}</span>'
            f'</div>'
        )

    play_svg = '<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor"><polygon points="2,1 15,8 2,15" /></svg>'
    scroll_dur = round(max(0.25, duration - 0.35), 3)
    beats = min(max(1, p['pulse_beats']), max(1, n_frames - 1)) if n_frames > 1 else 1

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", "Consolas", monospace;
      }}
      #stage {{ position: relative; width: {w}px; height: {h}px; background: transparent; }}
      #strip {{
        position: absolute; left: 0; top: {strip_top}px; width: {w}px; height: {strip_h}px;
        background: {p['strip_color']};
        border-top: 2px solid rgba(255, 255, 255, 0.20);
        border-bottom: 2px solid rgba(255, 255, 255, 0.20);
        box-shadow: 0 24px 56px rgba(0, 0, 0, 0.72);
        display: flex; flex-direction: column; justify-content: space-between;
        padding: 4px 0;
      }}
      .code-band {{
        height: {band_h}px; padding: 0 36px;
        display: flex; align-items: center; justify-content: space-between;
        color: {p['accent_color']}; font-size: 22px; font-weight: 700; letter-spacing: 0.12em;
      }}
      .reel-badge {{
        display: inline-flex; align-items: center; gap: 10px;
        color: #F8FAFC; background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.22);
        padding: 3px 14px; border-radius: 6px; font-variant-numeric: tabular-nums;
      }}
      .sprocket-rail {{ height: {sprocket_h}px; width: 100%; overflow: hidden; background: rgba(255,255,255,0.03); }}
      .sprocket-svg {{ width: {w}px; height: {sprocket_h}px; display: block; }}
      .reel-window {{ width: {w}px; height: {inner_h}px; overflow: hidden; position: relative; }}
      #reel-track {{
        position: absolute; left: 0; top: 0; height: {inner_h}px;
        display: flex; align-items: center; gap: {gap}px; padding: 0 {gap}px;
      }}
      .film-cell {{
        flex: 0 0 auto; border-radius: 4px; overflow: hidden; position: relative;
        border: 2px solid rgba(255, 255, 255, 0.24); background: #141824;
      }}
      .film-cell img, .film-cell video {{ width: 100%; height: 100%; object-fit: cover; object-position: center 24%; display: block; }}
      .cell-ph {{
        width: 100%; height: 100%;
        background: linear-gradient(135deg, #161829, #24193D);
        display: flex; align-items: center; justify-content: center;
        color: rgba(255, 255, 255, 0.72); font-size: 28px; font-weight: 800; letter-spacing: 0.08em;
      }}
      .cell-num {{
        position: absolute; right: 10px; bottom: 8px;
        padding: 3px 10px; border-radius: 4px;
        background: rgba(5, 8, 17, 0.78); color: #F8FAFC; font-size: 18px; font-weight: 700;
      }}
    </style>
  </head>
  <body>
    <div id="stage" data-composition-id="filmstrip_reel" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      <div id="strip">
        <div class="code-band">
          <span>{html_lib.escape(p['top_code'])}</span>
          <span class="reel-badge">{play_svg}<span id="frame-idx">1 / {n_frames}</span></span>
        </div>
        <div class="sprocket-rail">{sprocket_svg}</div>
        <div class="reel-window"><div id="reel-track">{''.join(frames_html)}</div></div>
        <div class="sprocket-rail">{sprocket_svg}</div>
        <div class="code-band">
          <span>{html_lib.escape(p['bottom_code'])}</span>
          <span style="color:#CBD5E1;">35MM ARCHIVE</span>
        </div>
      </div>
    </div>
    <script>
      const track = document.getElementById("reel-track");
      const idxEl = document.getElementById("frame-idx");
      const nFrames = {n_frames};
      const st = {{ p: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#strip", {{ y: 24, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.22, ease: "power3.out" }}, 0);
      tl.to("#reel-track", {{
        x: -{shift_x}, duration: {scroll_dur},
        ease: {json.dumps(f'steps({beats})') if n_frames > 2 else '"power2.inOut"'},
      }}, 0.12);
      tl.to(st, {{
        p: 1, duration: {scroll_dur}, ease: "none",
        onUpdate: () => {{
          const cur = Math.min(nFrames, Math.max(1, Math.floor(st.p * nFrames) + 1));
          idxEl.textContent = `${{cur}} / ${{nFrames}}`;
        }},
      }}, 0.12);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["filmstrip_reel"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_text_matte_dissolve_card(p, *, lw, lh, portrait, duration, asset_urls):
    w, h = int(lw), int(lh)
    fill_video = bool(p.get('fill_video'))
    fill_url = html_lib.escape(asset_urls['fill']) if (fill_video or p.get('fill_image')) else ''
    if fill_video and fill_url:
        fill_media_tag = (
            f'<video id="fill-vid" src="{fill_url}" data-start="0" data-duration="{duration}" '
            f'muted playsinline preload="auto" '
            f'style="position:absolute;left:0;top:0;width:2px;height:2px;opacity:0.001;pointer-events:none;"></video>'
        )
    elif fill_url:
        fill_media_tag = (
            f'<img id="fill-img" src="{fill_url}" alt="" '
            f'style="position:absolute;width:1px;height:1px;opacity:0;pointer-events:none;" />'
        )
    else:
        fill_media_tag = ''
    font_sz = min(p['font_size'], int(w * (0.20 if portrait else 0.16)))
    cfg = {
        'w': w, 'h': h, 'text': p['text'], 'subtitle': p['subtitle'],
        'accent': p['accent_color'], 'secondary': p['secondary_color'], 'color': p['text_color'],
        'glow': p['glow'], 'dissolveStart': p['dissolve_start'], 'direction': p['dissolve_direction'],
        'particleCount': p['particle_count'], 'fontSize': font_sz,
        'hasFillImage': bool(fill_url and not fill_video), 'hasFillVideo': bool(fill_url and fill_video),
    }

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #cv {{ position: absolute; inset: 0; width: {w}px; height: {h}px; }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="text_matte_dissolve" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}" style="position:relative;width:{w}px;height:{h}px;background:transparent;">
      {fill_media_tag}
      <canvas id="cv" width="{w}" height="{h}"></canvas>
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const cv = document.getElementById("cv");
      const ctx = cv.getContext("2d");
      const fillImg = document.getElementById("fill-img");
      const fillVid = document.getElementById("fill-vid");

      function mulberry32(seed) {{
        let a = seed >>> 0;
        return () => {{
          a |= 0; a = (a + 0x6D2B79F5) | 0;
          let t = Math.imul(a ^ (a >>> 15), 1 | a);
          t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
          return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        }};
      }}
      const rng = mulberry32(0xE4171A);
      const cx = cfg.w * 0.5, cy = cfg.h * 0.48;
      const boxW = Math.min(cfg.w * 0.86, Math.max(cfg.fontSize * 3.0, cfg.text.length * cfg.fontSize * 0.85));
      const boxH = cfg.fontSize * 1.15;
      const particles = Array.from({{ length: cfg.particleCount }}, () => {{
        const rx = rng(), ry = rng();
        return {{
          x: cx - boxW * 0.5 + rx * boxW,
          y: cy - boxH * 0.5 + ry * boxH,
          rx, ry,
          sz: 2.2 + rng() * 4.8,
          vx: 50 + rng() * 140,
          vy: (rng() - 0.62) * 110,
          col: rng() > 0.45 ? cfg.accent : (rng() > 0.5 ? cfg.secondary : cfg.color),
        }};
      }});

      const textBuf = document.createElement("canvas");
      textBuf.width = cfg.w; textBuf.height = cfg.h;
      const tctx = textBuf.getContext("2d");

      function paintTextBuffer() {{
        tctx.clearRect(0, 0, cfg.w, cfg.h);
        tctx.save();
        tctx.font = `900 ${{cfg.fontSize}}px "OpenEditCJK", sans-serif`;
        tctx.textAlign = "center";
        tctx.textBaseline = "middle";
        if (cfg.hasFillVideo && fillVid && fillVid.readyState >= 2 && fillVid.videoWidth > 0) {{
          tctx.fillStyle = "#FFFFFF";
          tctx.fillText(cfg.text, cx, cy);
          tctx.globalCompositeOperation = "source-in";
          const scale = Math.max(cfg.w / fillVid.videoWidth, cfg.h / fillVid.videoHeight);
          const dw = fillVid.videoWidth * scale, dh = fillVid.videoHeight * scale;
          tctx.drawImage(fillVid, (cfg.w - dw) * 0.5, (cfg.h - dh) * 0.5, dw, dh);
          tctx.globalCompositeOperation = "source-over";
        }} else if (cfg.hasFillImage && fillImg && fillImg.complete && fillImg.naturalWidth > 0) {{
          tctx.fillStyle = "#FFFFFF";
          tctx.fillText(cfg.text, cx, cy);
          tctx.globalCompositeOperation = "source-in";
          const scale = Math.max(cfg.w / fillImg.naturalWidth, cfg.h / fillImg.naturalHeight);
          const dw = fillImg.naturalWidth * scale, dh = fillImg.naturalHeight * scale;
          tctx.drawImage(fillImg, (cfg.w - dw) * 0.5, (cfg.h - dh) * 0.5, dw, dh);
          tctx.globalCompositeOperation = "source-over";
        }} else {{
          const grad = tctx.createLinearGradient(cx - boxW * 0.5, cy - boxH * 0.4, cx + boxW * 0.5, cy + boxH * 0.4);
          grad.addColorStop(0, cfg.color);
          grad.addColorStop(0.55, cfg.accent);
          grad.addColorStop(1, cfg.secondary);
          tctx.fillStyle = grad;
          tctx.fillText(cfg.text, cx, cy);
        }}
        if (cfg.glow) {{
          tctx.shadowColor = cfg.accent;
          tctx.shadowBlur = 22;
        }}
        tctx.lineWidth = 3.5;
        tctx.strokeStyle = cfg.color;
        tctx.strokeText(cfg.text, cx, cy);
        tctx.restore();
      }}

      const st = {{ p: 0 }};
      function draw() {{
        paintTextBuffer();
        ctx.clearRect(0, 0, cfg.w, cfg.h);
        const p = Math.max(0, Math.min(1, st.p));
        const inScale = p < 0.14 ? 0.92 + 0.08 * (p / 0.14) : 1.0;
        const wipe = p <= cfg.dissolveStart ? 0 : Math.min(1, (p - cfg.dissolveStart) / Math.max(0.08, 0.96 - cfg.dissolveStart));

        const x0 = cx - boxW * 0.56, x1 = cx + boxW * 0.56;
        const y0 = cy - boxH * 0.65, y1 = cy + boxH * 0.65;

        ctx.save();
        ctx.translate(cx, cy); ctx.scale(inScale, inScale); ctx.translate(-cx, -cy);
        ctx.drawImage(textBuf, 0, 0);
        if (wipe > 0) {{
          ctx.globalCompositeOperation = "destination-out";
          const band = 90;
          let g;
          if (cfg.direction === "left") {{
            const fx = x1 - wipe * (x1 - x0 + band);
            g = ctx.createLinearGradient(fx, 0, fx + band, 0);
            g.addColorStop(0, "rgba(0,0,0,0)"); g.addColorStop(1, "rgba(0,0,0,1)");
          }} else if (cfg.direction === "up") {{
            const fy = y1 - wipe * (y1 - y0 + band);
            g = ctx.createLinearGradient(0, fy, 0, fy + band);
            g.addColorStop(0, "rgba(0,0,0,0)"); g.addColorStop(1, "rgba(0,0,0,1)");
          }} else {{
            const fx = x0 + wipe * (x1 - x0 + band);
            g = ctx.createLinearGradient(fx - band, 0, fx, 0);
            g.addColorStop(0, "rgba(0,0,0,1)"); g.addColorStop(1, "rgba(0,0,0,0)");
          }}
          ctx.fillStyle = g;
          ctx.fillRect(0, 0, cfg.w, cfg.h);
        }}
        ctx.restore();

        if (wipe > 0) {{
          for (const pt of particles) {{
            const posFrac = cfg.direction === "left" ? (1.0 - pt.rx) : (cfg.direction === "up" ? (1.0 - pt.ry) : pt.rx);
            const age = (wipe - posFrac * 0.85) / 0.35;
            if (age <= 0 || age >= 1) continue;
            const alpha = Math.sin(age * Math.PI);
            const dirMul = cfg.direction === "left" ? -1 : 1;
            const px = pt.x + dirMul * pt.vx * age;
            const py = pt.y + (cfg.direction === "up" ? -Math.abs(pt.vy) * 1.4 : pt.vy) * age;
            ctx.save();
            ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
            ctx.fillStyle = pt.col;
            ctx.shadowColor = pt.col; ctx.shadowBlur = 10;
            ctx.beginPath();
            ctx.arc(px, py, pt.sz * (1.0 - 0.5 * age), 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
          }}
        }}

        if (cfg.subtitle && wipe < 0.96) {{
          ctx.save();
          ctx.globalAlpha = wipe <= 0.58 ? 1.0 : Math.max(0, 1.0 - (wipe - 0.58) / 0.38);
          ctx.font = `700 ${{Math.max(28, Math.round(cfg.fontSize * 0.24))}}px "OpenEditCJK", sans-serif`;
          ctx.textAlign = "center";
          ctx.lineJoin = "round";
          ctx.lineWidth = 4;
          ctx.strokeStyle = "rgba(2, 6, 23, 0.92)";
          ctx.strokeText(cfg.subtitle, cx, cy + boxH * 0.72);
          ctx.fillStyle = "#F8FAFC";
          ctx.fillText(cfg.subtitle, cx, cy + boxH * 0.72);
          ctx.restore();
        }}
      }}

      const tl = gsap.timeline({{ paused: true }});
      tl.to(st, {{ p: 1, duration: {duration}, ease: "none", onUpdate: draw }}, 0);
      if (fillImg) fillImg.addEventListener("load", draw);
      if (fillVid) {{
        fillVid.addEventListener("loadeddata", draw);
        fillVid.addEventListener("seeked", draw);
      }}
      if (document.fonts && document.fonts.ready) document.fonts.ready.then(draw);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["text_matte_dissolve"] = tl;
      draw();
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_ui_flow_stage_card(p, *, lw, lh, portrait, duration, asset_urls):
    w, h = int(lw), int(lh)
    cards = p['cards']
    count = len(cards)
    focus_idx = int(p['focus_index'])
    states = p['states']

    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3)) if p['bg_opacity'] > 0.0 else 'transparent'

    # Pre-compute shared-element FLIP target boxes [x, y, cw, ch, radius, opacity, titleScale] per state.
    margin_x = 112 if not portrait else 64
    margin_y = 128 if not portrait else 160
    usable_w = w - 2 * margin_x
    usable_h = h - 2 * margin_y

    def _layout_state(st_name):
        boxes = []
        if st_name == 'overview':
            if portrait and count >= 3:
                cols = 2
                rows = (count + 1) // 2
                gap_x, gap_y = 26, 26
                cw = (usable_w - gap_x * (cols - 1)) / cols
                ch = min(cw * 1.15, (usable_h - gap_y * (rows - 1)) / rows)
                y_start = margin_y + (usable_h - (rows * ch + (rows - 1) * gap_y)) * 0.5
                for i in range(count):
                    r, c = divmod(i, cols)
                    bx = margin_x + c * (cw + gap_x)
                    by = y_start + r * (ch + gap_y)
                    boxes.append({'x': round(bx, 1), 'y': round(by, 1), 'w': round(cw, 1), 'h': round(ch, 1), 'r': 22.0, 'op': 1.0})
            else:
                gap = 28
                cw = (usable_w - gap * (count - 1)) / count
                ch = min(usable_h * 0.84, cw * (1.28 if portrait else 1.22))
                by = (h - ch) * 0.5
                for i in range(count):
                    bx = margin_x + i * (cw + gap)
                    boxes.append({'x': round(bx, 1), 'y': round(by, 1), 'w': round(cw, 1), 'h': round(ch, 1), 'r': 22.0, 'op': 1.0})
        elif st_name == 'split':
            gap = 26
            other = [i for i in range(count) if i != focus_idx]
            pair_b = other[0] if other else focus_idx
            if portrait:
                cw = usable_w
                ch = (usable_h - gap) * 0.48
                y0 = margin_y + (usable_h - (2 * ch + gap)) * 0.5
                for i in range(count):
                    if i == focus_idx:
                        boxes.append({'x': round(margin_x, 1), 'y': round(y0, 1), 'w': round(cw, 1), 'h': round(ch, 1), 'r': 24.0, 'op': 1.0})
                    elif i == pair_b:
                        boxes.append({'x': round(margin_x, 1), 'y': round(y0 + ch + gap, 1), 'w': round(cw, 1), 'h': round(ch, 1), 'r': 24.0, 'op': 1.0})
                    else:
                        boxes.append({'x': round(margin_x + cw * 0.15, 1), 'y': round(h + 90, 1), 'w': round(cw * 0.7, 1), 'h': round(ch * 0.5, 1), 'r': 20.0, 'op': 0.0})
            else:
                cw = (usable_w - gap) * 0.5
                ch = min(usable_h * 0.86, cw * 0.85)
                by = (h - ch) * 0.5
                for i in range(count):
                    if i == focus_idx:
                        boxes.append({'x': round(margin_x, 1), 'y': round(by, 1), 'w': round(cw, 1), 'h': round(ch, 1), 'r': 24.0, 'op': 1.0})
                    elif i == pair_b:
                        boxes.append({'x': round(margin_x + cw + gap, 1), 'y': round(by, 1), 'w': round(cw, 1), 'h': round(ch, 1), 'r': 24.0, 'op': 1.0})
                    else:
                        boxes.append({'x': round(w * 0.5 - cw * 0.25, 1), 'y': round(h + 100, 1), 'w': round(cw * 0.5, 1), 'h': round(ch * 0.5, 1), 'r': 18.0, 'op': 0.0})
        elif st_name == 'focus':
            others = [i for i in range(count) if i != focus_idx]
            if portrait:
                main_h = usable_h * 0.64
                rail_h = usable_h - main_h - 24
                rail_n = max(1, len(others))
                rail_w = (usable_w - 18 * (rail_n - 1)) / rail_n
                for i in range(count):
                    if i == focus_idx:
                        boxes.append({'x': round(margin_x, 1), 'y': round(margin_y, 1), 'w': round(usable_w, 1), 'h': round(main_h, 1), 'r': 26.0, 'op': 1.0})
                    else:
                        k = others.index(i)
                        boxes.append({'x': round(margin_x + k * (rail_w + 18), 1), 'y': round(margin_y + main_h + 24, 1), 'w': round(rail_w, 1), 'h': round(rail_h, 1), 'r': 18.0, 'op': 0.78})
            else:
                main_w = usable_w * 0.68
                rail_w = usable_w - main_w - 28
                rail_n = max(1, len(others))
                rail_h = (usable_h - 20 * (rail_n - 1)) / rail_n
                for i in range(count):
                    if i == focus_idx:
                        boxes.append({'x': round(margin_x, 1), 'y': round(margin_y, 1), 'w': round(main_w, 1), 'h': round(usable_h, 1), 'r': 28.0, 'op': 1.0})
                    else:
                        k = others.index(i)
                        boxes.append({'x': round(margin_x + main_w + 28, 1), 'y': round(margin_y + k * (rail_h + 20), 1), 'w': round(rail_w, 1), 'h': round(rail_h, 1), 'r': 18.0, 'op': 0.78})
        else:  # hero_zoom
            hw = usable_w * (0.94 if portrait else 0.82)
            hh = usable_h * (0.78 if portrait else 0.90)
            hx = (w - hw) * 0.5
            hy = (h - hh) * 0.5
            for i in range(count):
                if i == focus_idx:
                    boxes.append({'x': round(hx, 1), 'y': round(hy, 1), 'w': round(hw, 1), 'h': round(hh, 1), 'r': 30.0, 'op': 1.0})
                else:
                    side = -1.0 if i < focus_idx else 1.0
                    boxes.append({'x': round(hx + side * (hw * 0.92), 1), 'y': round(hy + 60, 1), 'w': round(hw * 0.42, 1), 'h': round(hh * 0.75, 1), 'r': 22.0, 'op': 0.0})
        return boxes

    def _camera_for_state(st_name):
        if st_name == 'overview':
            return {'tx': 0.0, 'ty': 0.0, 'scale': 1.0, 'rot': 0.0}
        if st_name == 'split':
            return {'tx': round(-p['camera_pan_x'] * 0.35, 2), 'ty': -4.0, 'scale': round(1.0 + (p['camera_zoom'] - 1.0) * 0.45, 3), 'rot': round(p['camera_tilt_deg'] * 0.45, 2)}
        if st_name == 'focus':
            return {'tx': 0.0, 'ty': -4.0, 'scale': round(1.0 + (p['camera_zoom'] - 1.0) * 0.35, 3), 'rot': round(p['camera_tilt_deg'] * 0.55, 2)}
        return {'tx': round(p['camera_pan_x'], 2), 'ty': -10.0, 'scale': round(p['camera_zoom'], 3), 'rot': round(p['camera_tilt_deg'], 2)}

    waypoints = [{'state': s, 'boxes': _layout_state(s), 'cam': _camera_for_state(s)} for s in states]

    cards_html = []
    for idx, c in enumerate(cards):
        if c.get('video'):
            src = html_lib.escape(asset_urls[f'card_{idx}'])
            bg_layer = f'<video id="hf-vid-{idx}" class="card-vid" src="{src}" data-start="0" data-duration="{duration}" muted playsinline preload="auto"></video>'
        elif c.get('image'):
            src = html_lib.escape(asset_urls[f'card_{idx}'])
            bg_layer = f'<img class="card-img" src="{src}" alt="" />'
        else:
            bg_layer = (
                f'<div class="card-grad" style="--c1:{c["accent_color"]};--c2:{p["secondary_color"]};">'
                f'<div class="grid-sheen"></div></div>'
            )
        sub_html = f'<div class="card-sub">{html_lib.escape(c["subtitle"])}</div>' if c['subtitle'] else ''
        cards_html.append(
            f'<div class="ui-card" id="ui-card-{idx}" style="--card-accent:{c["accent_color"]};">'
            f'{bg_layer}'
            f'<div class="card-scrim"></div>'
            f'<div class="card-tag">{html_lib.escape(c["tag"])}</div>'
            f'<div class="card-meta"><div class="card-title">{html_lib.escape(c["title"])}</div>{sub_html}</div>'
            f'</div>'
        )

    header_html = (
        f'<div class="stage-header"><span class="dot"></span><span>{html_lib.escape(p["header_label"])}</span></div>'
        if p['header_label'] else ''
    )

    cfg = {
        'w': w, 'h': h, 'duration': float(duration),
        'stiffness': float(p['spring_stiffness']),
        'damping': float(p['spring_damping']),
        'mass': float(p['spring_mass']),
        'blurStrength': float(p['motion_blur_strength']),
        'waypoints': waypoints,
        'count': count,
    }

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: {bg_rgba} !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #camera-world {{
        position: relative;
        width: {w}px; height: {h}px;
        transform-origin: 50% 50%;
        will-change: transform, filter, opacity;
      }}
      .stage-header {{
        position: absolute; top: 44px; left: {margin_x}px;
        display: inline-flex; align-items: center; gap: 10px;
        padding: 8px 16px; border-radius: 999px;
        background: rgba(9, 13, 22, 0.80);
        border: 1px solid rgba(248, 250, 252, 0.18);
        color: #F8FAFC; font-size: 19px; font-weight: 600; letter-spacing: 0.08em;
      }}
      .stage-header .dot {{
        width: 10px; height: 10px; border-radius: 50%;
        background: {p['accent_color']}; box-shadow: 0 0 10px {p['accent_color']};
      }}
      .ui-card {{
        position: absolute; left: 0; top: 0; overflow: hidden;
        border: 1.5px solid rgba(248, 250, 252, 0.28);
        box-shadow: 0 24px 60px rgba(0, 0, 0, 0.42), 0 0 0 1px rgba(15, 23, 42, 0.55);
        background: #0B101D;
        will-change: transform, width, height, border-radius, opacity;
      }}
      .card-img, .card-vid {{
        width: 100%; height: 100%; object-fit: cover; object-position: 50% 28%; display: block;
      }}
      .card-grad {{
        position: absolute; inset: 0;
        background: radial-gradient(circle at 22% 20%, var(--c1), transparent 58%),
                    linear-gradient(135deg, #111827 0%, #1E1B4B 65%, var(--c2) 140%);
      }}
      .grid-sheen {{
        position: absolute; inset: 0;
        background-image: radial-gradient(rgba(255,255,255,0.14) 1px, transparent 1px);
        background-size: 24px 24px; opacity: 0.45;
      }}
      .card-scrim {{
        position: absolute; inset: 0;
        background: linear-gradient(180deg, rgba(9, 13, 22, 0.16) 0%, rgba(9, 13, 22, 0.12) 48%, rgba(9, 13, 22, 0.88) 100%);
      }}
      .card-tag {{
        position: absolute; top: 18px; left: 18px;
        padding: 5px 12px; border-radius: 999px;
        background: rgba(9, 13, 22, 0.82);
        border: 1px solid var(--card-accent);
        color: #F8FAFC; font-size: 15px; font-weight: 700; letter-spacing: 0.08em;
      }}
      .card-meta {{
        position: absolute; left: 22px; right: 22px; bottom: 20px;
      }}
      .card-title {{
        color: #F8FAFC; font-size: 28px; font-weight: 800; line-height: 1.22;
        text-shadow: 0 2px 10px rgba(0, 0, 0, 0.72);
      }}
      .card-sub {{
        margin-top: 6px; color: #CBD5E1; font-size: 17px; font-weight: 500; line-height: 1.3;
        text-shadow: 0 2px 8px rgba(0, 0, 0, 0.65);
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="ui_flow_stage" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}" style="position:relative;width:{w}px;height:{h}px;background:{bg_rgba};">
      <svg width="0" height="0" style="position:absolute;pointer-events:none;">
        <defs>
          <filter id="motion-blur-filter" x="-15%" y="-15%" width="130%" height="130%">
            <feGaussianBlur id="cam-blur" in="SourceGraphic" stdDeviation="0,0" />
          </filter>
        </defs>
      </svg>
      <div id="camera-world">
        {header_html}
        <div id="cards-layer" style="position:absolute;inset:0;will-change:filter;">
          {''.join(cards_html)}
        </div>
      </div>
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const worldEl = document.getElementById("camera-world");
      const cardsLayerEl = document.getElementById("cards-layer");
      const blurNode = document.getElementById("cam-blur");
      const cardEls = Array.from({{length: cfg.count}}, (_, i) => document.getElementById("ui-card-" + i));

      // Deterministic RK4 damped spring step-response table (inspired by motiondivision/motion)
      function buildSpringTable(stiffness, damping, mass, steps = 240, horizon = 1.15) {{
        const dt = horizon / steps;
        const tbl = new Float64Array(steps + 1);
        const vel = new Float64Array(steps + 1);
        let x = 0.0, v = 0.0;
        const accel = (px, pv) => (-stiffness * (px - 1.0) - damping * pv) / mass;
        for (let i = 1; i <= steps; i++) {{
          const k1x = v, k1v = accel(x, v);
          const k2x = v + 0.5 * dt * k1v, k2v = accel(x + 0.5 * dt * k1x, v + 0.5 * dt * k1v);
          const k3x = v + 0.5 * dt * k2v, k3v = accel(x + 0.5 * dt * k2x, v + 0.5 * dt * k2v);
          const k4x = v + dt * k3v, k4v = accel(x + dt * k3x, v + dt * k3v);
          x += (dt / 6.0) * (k1x + 2 * k2x + 2 * k3x + k4x);
          v += (dt / 6.0) * (k1v + 2 * k2v + 2 * k3v + k4v);
          tbl[i] = x;
          vel[i] = v;
        }}
        const endVal = Math.abs(tbl[steps]) > 1e-6 ? tbl[steps] : 1.0;
        for (let i = 0; i <= steps; i++) tbl[i] /= endVal;
        return {{ tbl, vel, steps }};
      }}

      const sp = buildSpringTable(cfg.stiffness, cfg.damping, cfg.mass);
      function evalSpring(u) {{
        const c = Math.max(0.0, Math.min(1.0, u));
        const pos = c * sp.steps;
        const i0 = Math.min(sp.steps - 1, Math.floor(pos));
        const frac = pos - i0;
        return {{
          v: sp.tbl[i0] + (sp.tbl[i0 + 1] - sp.tbl[i0]) * frac,
          dv: sp.vel[i0] + (sp.vel[i0 + 1] - sp.vel[i0]) * frac,
        }};
      }}

      function renderProgress(p) {{
        const nSeg = Math.max(1, cfg.waypoints.length - 1);
        const holdEnd = 0.90;
        const phase = Math.max(0.0, Math.min(1.0, p / holdEnd)) * nSeg;
        const seg = Math.min(nSeg - 1, Math.floor(phase));
        const localT = phase - seg;
        // Dwell ~28% before FLIP and ~26% settled after FLIP so each state reads cleanly
        const moveRatio = Math.max(0.0, Math.min(1.0, (localT - 0.28) / 0.46));
        const s = evalSpring(moveRatio);

        const wa = cfg.waypoints[seg];
        const wb = cfg.waypoints[seg + 1] || wa;

        const enterU = evalSpring(Math.min(1.0, p / 0.14));
        const fadeOut = p > 0.90 ? Math.max(0.0, 1.0 - (p - 0.90) / 0.10) : 1.0;

        const camTx = (wa.cam.tx + (wb.cam.tx - wa.cam.tx) * s.v) * 0.55;
        const camTy = (wa.cam.ty + (wb.cam.ty - wa.cam.ty) * s.v) * 0.55;
        const camSc = (wa.cam.scale + (wb.cam.scale - wa.cam.scale) * s.v) * (0.94 + 0.06 * enterU.v);
        const camRot = wa.cam.rot + (wb.cam.rot - wa.cam.rot) * s.v;
        worldEl.style.transform = `translate3d(${{camTx.toFixed(2)}}px, ${{camTy.toFixed(2)}}px, 0) scale(${{camSc.toFixed(4)}}) rotate(${{camRot.toFixed(2)}}deg)`;
        worldEl.style.opacity = String((Math.min(1.0, p / 0.06) * fadeOut).toFixed(4));

        let maxDx = 0.0, maxDy = 0.0;
        for (let i = 0; i < cfg.count; i++) {{
          const a = wa.boxes[i];
          const b = wb.boxes[i];
          const x = a.x + (b.x - a.x) * s.v;
          const y = a.y + (b.y - a.y) * s.v;
          const w = Math.max(20, a.w + (b.w - a.w) * s.v);
          const h = Math.max(20, a.h + (b.h - a.h) * s.v);
          const r = Math.max(0, a.r + (b.r - a.r) * s.v);
          const op = Math.max(0.0, Math.min(1.0, a.op + (b.op - a.op) * s.v));
          const el = cardEls[i];
          el.style.transform = `translate3d(${{x.toFixed(2)}}px, ${{y.toFixed(2)}}px, 0)`;
          el.style.width = `${{w.toFixed(1)}}px`;
          el.style.height = `${{h.toFixed(1)}}px`;
          el.style.borderRadius = `${{r.toFixed(1)}}px`;
          el.style.opacity = String(op.toFixed(3));
          const vx = Math.abs(b.x - a.x) * Math.abs(s.dv);
          const vy = Math.abs(b.y - a.y) * Math.abs(s.dv);
          if (vx > maxDx) maxDx = vx;
          if (vy > maxDy) maxDy = vy;
        }}

        const blurPx = (val) => Math.min(4.0, val * 0.0040 * cfg.blurStrength);
        const bx = blurPx(maxDx);
        const by = blurPx(maxDy);
        if (bx < 0.15 && by < 0.15) {{
          blurNode.setAttribute("stdDeviation", "0,0");
          cardsLayerEl.style.filter = "none";
        }} else {{
          blurNode.setAttribute("stdDeviation", `${{bx.toFixed(2)}},${{by.toFixed(2)}}`);
          cardsLayerEl.style.filter = "url(#motion-blur-filter)";
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{
        progress: 1,
        duration: cfg.duration,
        ease: "none",
        onUpdate: () => renderProgress(state.progress),
      }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["ui_flow_stage"] = tl;
    </script>
  </body>
</html>
"""


def _render_kinetic_ui_title_card(p, *, lw, lh, portrait, duration):
    w, h = int(lw), int(lh)
    title_str = p['title']
    tokens = []
    buf = []
    for ch in title_str:
        if ord(ch) > 127:
            if buf:
                tokens.append(''.join(buf))
                buf.clear()
            tokens.append(ch)
        elif ch.isspace():
            if buf:
                tokens.append(''.join(buf))
                buf.clear()
            tokens.append(' ')
        else:
            buf.append(ch)
    if buf:
        tokens.append(''.join(buf))

    token_spans = []
    anim_idx = 0
    for tk in tokens:
        if tk == ' ':
            token_spans.append('<span class="tok-space">&nbsp;</span>')
        else:
            token_spans.append(f'<span class="tok" data-tidx="{anim_idx}">{html_lib.escape(tk)}</span>')
            anim_idx += 1

    font_sz = min(p['font_size'], int(w * (0.115 if portrait else 0.088)))
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    align_css = 'flex-start' if p['align'] == 'left' else 'center'
    text_align = 'left' if p['align'] == 'left' else 'center'
    top_px = int(round(h * p['position_y']))

    badge_html = (
        f'<div class="ui-badge" id="ui-badge">{html_lib.escape(p["badge"])}</div>'
        if p['badge'] else ''
    )
    sub_html = (
        f'<div class="ui-sub" id="ui-sub">{html_lib.escape(p["subtitle"])}</div>'
        if p['subtitle'] else ''
    )

    cfg = {
        'duration': float(duration),
        'staggerS': float(p['stagger_ms']) / 1000.0,
        'tokenCount': max(1, anim_idx),
        'revealStyle': p['reveal_style'],
        'stiffness': float(p['spring_stiffness']),
        'damping': float(p['spring_damping']),
        'hasGlass': bool(p['glass_card']),
        'hasBadge': bool(p['badge']),
        'hasSub': bool(p['subtitle']),
    }

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      .wrap {{
        position: absolute; left: {80 if p['align'] == 'left' else 0}px;
        right: {80 if p['align'] == 'left' else 0}px;
        top: {top_px}px; transform: translateY(-50%);
        display: flex; justify-content: {align_css};
      }}
      .glass-panel {{
        display: inline-flex; flex-direction: column; align-items: {align_css};
        text-align: {text_align}; max-width: {int(w * 0.86)}px;
        padding: {('34px 48px' if p['glass_card'] else '12px 18px')};
        border-radius: 26px;
        background: {bg_rgba if p['glass_card'] else 'transparent'};
        border: {('1.5px solid rgba(248, 250, 252, 0.22)' if p['glass_card'] else 'none')};
        box-shadow: {('0 24px 60px rgba(0, 0, 0, 0.45)' if p['glass_card'] else 'none')};
        will-change: transform, clip-path, opacity;
      }}
      .ui-badge {{
        display: inline-flex; align-items: center; gap: 8px;
        padding: 6px 14px; border-radius: 999px; margin-bottom: 14px;
        background: rgba(9, 13, 22, 0.82);
        border: 1px solid {p['accent_color']};
        color: {p['accent_color']}; font-size: 18px; font-weight: 700; letter-spacing: 0.12em;
      }}
      .ui-title {{
        font-size: {font_sz}px; font-weight: 800; line-height: 1.15;
        color: {p['text_color']}; letter-spacing: 0.02em;
        text-shadow: 0 3px 16px rgba(0, 0, 0, 0.55);
      }}
      .tok {{
        display: inline-block;
        will-change: transform, filter, opacity;
      }}
      .tok-space {{ display: inline-block; width: 0.26em; }}
      .accent-rule {{
        width: 84px; height: 4px; border-radius: 99px; margin-top: 16px;
        background: {p['accent_color']};
        transform-origin: {('left center' if p['align'] == 'left' else 'center center')};
      }}
      .ui-sub {{
        margin-top: 12px; font-size: {max(20, int(font_sz * 0.30))}px;
        font-weight: 500; color: #E2E8F0; line-height: 1.35;
        text-shadow: 0 2px 10px rgba(0, 0, 0, 0.65);
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="kinetic_ui_title" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}" style="position:relative;width:{w}px;height:{h}px;background:transparent;">
      <div class="wrap">
        <div class="glass-panel" id="glass-panel">
          {badge_html}
          <div class="ui-title">{''.join(token_spans)}</div>
          <div class="accent-rule" id="accent-rule"></div>
          {sub_html}
        </div>
      </div>
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const panelEl = document.getElementById("glass-panel");
      const ruleEl = document.getElementById("accent-rule");
      const badgeEl = document.getElementById("ui-badge");
      const subEl = document.getElementById("ui-sub");
      const tokEls = Array.from(document.querySelectorAll(".tok"));

      function buildSpring(stiffness, damping, steps = 200, horizon = 0.95) {{
        const dt = horizon / steps;
        const tbl = new Float64Array(steps + 1);
        let x = 0.0, v = 0.0;
        const acc = (px, pv) => -stiffness * (px - 1.0) - damping * pv;
        for (let i = 1; i <= steps; i++) {{
          const k1x = v, k1v = acc(x, v);
          const k2x = v + 0.5 * dt * k1v, k2v = acc(x + 0.5 * dt * k1x, v + 0.5 * dt * k1v);
          const k3x = v + 0.5 * dt * k2v, k3v = acc(x + 0.5 * dt * k2x, v + 0.5 * dt * k2v);
          const k4x = v + dt * k3v, k4v = acc(x + dt * k3x, v + dt * k3v);
          x += (dt / 6.0) * (k1x + 2 * k2x + 2 * k3x + k4x);
          v += (dt / 6.0) * (k1v + 2 * k2v + 2 * k3v + k4v);
          tbl[i] = x;
        }}
        const endVal = Math.abs(tbl[steps]) > 1e-6 ? tbl[steps] : 1.0;
        for (let i = 0; i <= steps; i++) tbl[i] /= endVal;
        return {{ tbl, steps }};
      }}

      const sp = buildSpring(cfg.stiffness, cfg.damping);
      function springVal(t) {{
        const c = Math.max(0.0, Math.min(1.0, t));
        const pos = c * sp.steps;
        const i0 = Math.min(sp.steps - 1, Math.floor(pos));
        return sp.tbl[i0] + (sp.tbl[i0 + 1] - sp.tbl[i0]) * (pos - i0);
      }}

      function renderProgress(p) {{
        const t = p * cfg.duration;
        const fadeOut = p > 0.88 ? Math.max(0.0, 1.0 - (p - 0.88) / 0.12) : 1.0;
        const cardS = springVal(Math.min(1.0, t / 0.42));

        if (cfg.revealStyle === "clip_wipe") {{
          const rightInset = Math.max(0.0, (1.0 - Math.min(1.0, cardS)) * 100.0);
          panelEl.style.clipPath = `inset(0 ${{rightInset.toFixed(1)}}% 0 0 round 26px)`;
          panelEl.style.transform = `translate3d(0, ${{((1.0 - cardS) * 14).toFixed(2)}}px, 0)`;
        }} else if (cfg.revealStyle === "spring_card") {{
          panelEl.style.clipPath = "none";
          panelEl.style.transform = `translate3d(0, ${{((1.0 - cardS) * 28).toFixed(2)}}px, 0) scale(${{(0.86 + 0.14 * cardS).toFixed(4)}})`;
        }} else {{
          panelEl.style.clipPath = "none";
          panelEl.style.transform = `translate3d(0, ${{((1.0 - cardS) * 16).toFixed(2)}}px, 0) scale(${{(0.96 + 0.04 * cardS).toFixed(4)}})`;
        }}
        panelEl.style.opacity = String((Math.min(1.0, t / 0.14) * fadeOut).toFixed(3));

        for (let i = 0; i < tokEls.length; i++) {{
          const delay = 0.04 + i * cfg.staggerS;
          const u = Math.max(0.0, Math.min(1.0, (t - delay) / 0.46));
          const sv = springVal(u);
          const op = Math.min(1.0, u / 0.45);
          const blurPx = Math.max(0.0, (1.0 - Math.min(1.0, u / 0.72)) * 10.0);
          const ty = (1.0 - sv) * 22.0;
          const sc = 0.90 + 0.10 * sv;
          const el = tokEls[i];
          el.style.opacity = String(op.toFixed(3));
          el.style.transform = `translate3d(0, ${{ty.toFixed(2)}}px, 0) scale(${{sc.toFixed(4)}})`;
          el.style.filter = blurPx > 0.25 ? `blur(${{blurPx.toFixed(2)}}px)` : "none";
        }}

        const ruleU = springVal(Math.max(0.0, Math.min(1.0, (t - 0.14) / 0.45)));
        ruleEl.style.transform = `scaleX(${{Math.max(0.0, ruleU).toFixed(4)}})`;

        if (badgeEl) {{
          const bu = springVal(Math.min(1.0, t / 0.34));
          badgeEl.style.opacity = String(Math.min(1.0, t / 0.18).toFixed(3));
          badgeEl.style.transform = `translate3d(0, ${{((1.0 - bu) * -10).toFixed(2)}}px, 0)`;
        }}
        if (subEl) {{
          const su = springVal(Math.max(0.0, Math.min(1.0, (t - 0.18) / 0.48)));
          subEl.style.opacity = String(Math.max(0.0, Math.min(1.0, (t - 0.18) / 0.24)).toFixed(3));
          subEl.style.transform = `translate3d(0, ${{((1.0 - su) * 14).toFixed(2)}}px, 0)`;
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{
        progress: 1,
        duration: cfg.duration,
        ease: "none",
        onUpdate: () => renderProgress(state.progress),
      }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["kinetic_ui_title"] = tl;
    </script>
  </body>
</html>
"""


def _render_magic_bento_beam_card(p, *, lw, lh, portrait, duration):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    accent = p['accent_color']
    beam_c = p['beam_color']
    sec_c = p['secondary_color']
    nodes = p['nodes']
    n_count = len(nodes)

    if portrait:
        pad_x = 64
        hub_w, hub_h = 460, 176
        hub_x, hub_y = (w - hub_w) * 0.5, 420.0
        hub_cx, hub_cy = hub_x + hub_w * 0.5, hub_y + hub_h * 0.5
        cols = 2
        gap_x, gap_y = 36, 42
        node_w = (w - 2 * pad_x - gap_x) * 0.5
        node_h = 260
        start_y = 740.0
        node_boxes = []
        for idx in range(n_count):
            r, c = divmod(idx, cols)
            if n_count == 3 and idx == 2:
                nx = (w - node_w) * 0.5
            else:
                nx = pad_x + c * (node_w + gap_x)
            ny = start_y + r * (node_h + gap_y)
            node_boxes.append((nx, ny, node_w, node_h))
    else:
        hub_w, hub_h = 340, 220
        hub_x, hub_y = (w - hub_w) * 0.5, 310.0 + (h - 310.0 - hub_h) * 0.5
        hub_cx, hub_cy = hub_x + hub_w * 0.5, hub_y + hub_h * 0.5
        left_count = n_count // 2
        right_count = n_count - left_count
        node_w = 470
        node_h = 200 if max(left_count, right_count) >= 2 else 230
        gap_y = 48
        node_boxes = []
        for idx in range(n_count):
            if idx < left_count:
                total_h = left_count * node_h + (left_count - 1) * gap_y
                y0 = 280.0 + ((h - 320.0) - total_h) * 0.5
                nx = 96.0
                ny = y0 + idx * (node_h + gap_y)
            else:
                r_idx = idx - left_count
                total_h = right_count * node_h + (right_count - 1) * gap_y
                y0 = 280.0 + ((h - 320.0) - total_h) * 0.5
                nx = w - 96.0 - node_w
                ny = y0 + r_idx * (node_h + gap_y)
            node_boxes.append((nx, ny, node_w, node_h))

    paths_svg = []
    cards_html = []
    for idx, (nd, (nx, ny, nw, nh)) in enumerate(zip(nodes, node_boxes)):
        ncx, ncy = nx + nw * 0.5, ny + nh * 0.5
        if portrait:
            sx, sy = ncx, ny
            tx, ty = hub_cx, hub_y + hub_h
            c1x, c1y = sx, sy - 70
            c2x, c2y = tx, ty + 70
        elif ncx < hub_cx:
            sx, sy = nx + nw, ncy
            tx, ty = hub_x, hub_cy
            mx = (sx + tx) * 0.5
            c1x, c1y = mx, sy
            c2x, c2y = mx, ty
        else:
            sx, sy = nx, ncy
            tx, ty = hub_x + hub_w, hub_cy
            mx = (sx + tx) * 0.5
            c1x, c1y = mx, sy
            c2x, c2y = mx, ty
        d_str = f'M {sx:.1f} {sy:.1f} C {c1x:.1f} {c1y:.1f}, {c2x:.1f} {c2y:.1f}, {tx:.1f} {ty:.1f}'
        paths_svg.append(
            f'<path d="{d_str}" stroke="rgba(148,163,184,0.22)" stroke-width="3" fill="none" />'
            f'<path id="beam-{idx}" class="beam-pulse" data-idx="{idx}" d="{d_str}" '
            f'stroke="{beam_c if idx % 2 == 0 else sec_c}" stroke-width="4.5" stroke-linecap="round" '
            f'stroke-dasharray="150 1400" fill="none" />'
            f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="6" fill="{accent}" />'
            f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="6" fill="{beam_c}" />'
        )
        hl_cls = ' is-hl' if nd['highlight'] else ''
        det_html = f'<div class="node-detail">{html_lib.escape(nd["detail"])}</div>' if nd['detail'] else ''
        cards_html.append(
            f'<div class="bento-card{hl_cls}" id="node-{idx}" '
            f'style="left:{nx:.1f}px;top:{ny:.1f}px;width:{nw:.1f}px;height:{nh:.1f}px;">'
            f'<div class="border-beam"></div>'
            f'<div class="card-inner">'
            f'<span class="node-tag">{html_lib.escape(nd["tag"])}</span>'
            f'<div class="node-title">{html_lib.escape(nd["label"])}</div>'
            f'{det_html}'
            f'</div></div>'
        )

    sub_html = f'<div class="hdr-sub">{html_lib.escape(p["subtitle"])}</div>' if p['subtitle'] else ''
    cfg = {'duration': float(duration), 'count': n_count}

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{
        position: relative; width: {w}px; height: {h}px;
        background: transparent;
        --beam-angle: 0deg;
      }}
      .stage-backdrop {{
        position: absolute; inset: 0;
        background: {bg_rgba};
        pointer-events: none;
      }}
      .bg-grid {{
        position: absolute; inset: 0;
        background-image: radial-gradient(rgba(148, 163, 184, 0.16) 1px, transparent 1px);
        background-size: 32px 32px;
        opacity: {0.45 if p['bg_opacity'] > 5 else 0.0};
        pointer-events: none;
      }}
      .hdr {{
        position: absolute; top: {64 if portrait else 54}px; left: 80px; right: 80px;
        text-align: center;
      }}
      .hdr-badge {{
        display: inline-block; padding: 5px 14px; border-radius: 4px;
        background: rgba(10, 10, 12, 0.92); border: 1px solid {accent};
        color: {accent}; font-size: 16px; font-weight: 700; letter-spacing: 0.14em;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
      }}
      .hdr-title {{
        margin-top: 14px; color: #F4F1EA; font-size: {56 if portrait else 52}px;
        font-weight: 800; line-height: 1.16;
        text-shadow: 0 4px 20px rgba(0, 0, 0, 0.55);
      }}
      .hdr-sub {{
        margin-top: 10px; color: #D6D1C7; font-size: 24px; font-weight: 500;
      }}
      #beam-svg {{
        position: absolute; inset: 0; width: {w}px; height: {h}px; pointer-events: none;
      }}
      .bento-card, .hub-card {{
        position: absolute; border-radius: 12px; overflow: hidden;
        background: rgba(10, 10, 12, 0.94);
        border: 1px solid rgba(244, 241, 234, 0.22);
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.58);
      }}
      .bento-card.is-hl, .hub-card {{
        border-color: {accent};
      }}
      .border-beam {{
        display: none; position: absolute; inset: -2px; border-radius: 14px; padding: 2px;
        background: conic-gradient(from var(--beam-angle), transparent 0deg, transparent 255deg, {accent} 305deg, {sec_c} 345deg, transparent 360deg);
        -webkit-mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
        -webkit-mask-composite: xor; mask-composite: exclude;
        pointer-events: none;
      }}
      .bento-card.is-hl .border-beam, .hub-card .border-beam {{ display: block; }}
      .card-inner {{
        position: relative; z-index: 2; width: 100%; height: 100%;
        padding: 24px 28px; display: flex; flex-direction: column; justify-content: center;
      }}
      .hub-card .card-inner {{ align-items: center; text-align: center; }}
      .node-tag {{
        display: inline-block; align-self: flex-start; padding: 4px 10px; border-radius: 3px;
        background: rgba(24, 24, 28, 0.95); border: 1px solid rgba(244, 241, 234, 0.24);
        color: {accent}; font-size: 15px; font-weight: 700; letter-spacing: 0.1em;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
      }}
      .hub-card .node-tag {{ align-self: center; background: {accent}; color: #090D16; border-color: {accent}; }}
      .node-title {{
        margin-top: 12px; color: #F8FAFC; font-size: {30 if portrait else 32}px; font-weight: 800; line-height: 1.22;
      }}
      .node-detail {{
        margin-top: 8px; color: #CBD5E1; font-size: 20px; font-weight: 500; line-height: 1.35;
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="magic_bento_beam" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      <div class="stage-backdrop"></div>
      <div class="bg-grid"></div>
      <div class="hdr" id="hdr">
        <div class="hdr-badge">{html_lib.escape(p['badge'])}</div>
        <div class="hdr-title">{html_lib.escape(p['title'])}</div>
        {sub_html}
      </div>
      <svg id="beam-svg" viewBox="0 0 {w} {h}">{''.join(paths_svg)}</svg>
      <div class="hub-card" id="hub-card" style="left:{hub_x:.1f}px;top:{hub_y:.1f}px;width:{hub_w:.1f}px;height:{hub_h:.1f}px;">
        <div class="border-beam"></div>
        <div class="card-inner">
          <span class="node-tag">{html_lib.escape(p['hub_badge'])}</span>
          <div class="node-title">{html_lib.escape(p['hub_label'])}</div>
        </div>
      </div>
      {''.join(cards_html)}
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const rootEl = document.getElementById("card-root");
      const hubEl = document.getElementById("hub-card");
      const hdrEl = document.getElementById("hdr");
      const beams = Array.from(document.querySelectorAll(".beam-pulse"));
      const nodes = Array.from({{ length: cfg.count }}, (_, i) => document.getElementById("node-" + i));

      function easeOutBack(x) {{
        const c1 = 1.70158, c3 = c1 + 1;
        return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
      }}

      function renderProgress(p) {{
        const fadeOut = p > 0.90 ? Math.max(0.0, 1.0 - (p - 0.90) / 0.10) : 1.0;
        rootEl.style.opacity = String(fadeOut.toFixed(3));
        rootEl.style.setProperty("--beam-angle", `${{(p * 720.0).toFixed(1)}}deg`);

        const hIn = Math.min(1.0, p / 0.18);
        hdrEl.style.opacity = String((0.25 + 0.75 * hIn).toFixed(3));
        hdrEl.style.transform = `translate3d(0, ${{(1.0 - hIn) * 14}}px, 0)`;

        const hubIn = Math.min(1.0, p / 0.22);
        const hubScale = 0.88 + 0.12 * easeOutBack(hubIn);
        hubEl.style.opacity = String((0.2 + 0.8 * hubIn).toFixed(3));
        hubEl.style.transform = `scale(${{hubScale.toFixed(4)}})`;

        for (let i = 0; i < nodes.length; i++) {{
          const u = Math.max(0.0, Math.min(1.0, (p - (0.06 + i * 0.06)) / 0.22));
          const sc = 0.90 + 0.10 * easeOutBack(u);
          nodes[i].style.opacity = String((0.12 + 0.88 * u).toFixed(3));
          nodes[i].style.transform = `translate3d(0, ${{(1.0 - u) * 20}}px, 0) scale(${{sc.toFixed(4)}})`;
        }}
        for (let i = 0; i < beams.length; i++) {{
          const offset = 320.0 - ((p * 2.4 + i * 0.18) % 1.0) * 1200.0;
          beams[i].setAttribute("stroke-dashoffset", offset.toFixed(1));
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{ progress: 1, duration: cfg.duration, ease: "none", onUpdate: () => renderProgress(state.progress) }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["magic_bento_beam"] = tl;
    </script>
  </body>
</html>
"""


def _render_spotlight_reveal_card(p, *, lw, lh, portrait, duration):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    beam_c = p['beam_color']
    accent = p['accent_color']
    text_c = p['text_color']
    font_sz = min(p['font_size'], int(w * (0.12 if portrait else 0.088)))
    cx = w * 0.5
    cone_w = w * (0.86 if portrait else 0.56)
    cone_top_w = 46.0
    sub_html = f'<div class="sp-sub" id="sp-sub">{html_lib.escape(p["subtitle"])}</div>' if p['subtitle'] else ''
    badge_html = f'<div class="sp-badge" id="sp-badge">{html_lib.escape(p["badge"])}</div>' if p['badge'] else ''

    cfg = {'duration': float(duration), 'swingDeg': float(p['swing_deg'])}

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{
        position: relative; width: {w}px; height: {h}px;
        background: transparent;
      }}
      .stage-backdrop {{
        position: absolute; inset: 0;
        background: {bg_rgba};
        pointer-events: none;
      }}
      #spot-svg {{
        position: absolute; inset: 0; width: {w}px; height: {h}px; pointer-events: none;
      }}
      .lockup {{
        position: absolute; left: 96px; right: 96px; top: 54%; transform: translateY(-50%);
        display: flex; flex-direction: column; align-items: center; text-align: center;
      }}
      .sp-badge {{
        padding: 6px 16px; border-radius: 4px;
        background: rgba(10, 10, 12, 0.88); border: 1px solid {accent};
        color: {accent}; font-size: 18px; font-weight: 700; letter-spacing: 0.16em;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
      }}
      .sp-title {{
        margin-top: 22px; color: {text_c}; font-size: {font_sz}px; font-weight: 900; line-height: 1.12;
        letter-spacing: -0.01em;
      }}
      .sp-rule {{
        width: 112px; height: 4px; border-radius: 99px; margin-top: 22px;
        background: {accent};
      }}
      .sp-sub {{
        margin-top: 18px; color: #E2E8F0; font-size: {max(24, int(font_sz * 0.30))}px;
        font-weight: 500; line-height: 1.38; max-width: {int(w * 0.72)}px;
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="spotlight_reveal" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      <div class="stage-backdrop"></div>
      <svg id="spot-svg" viewBox="0 0 {w} {h}">
        <defs>
          <linearGradient id="cone-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="{beam_c}" stop-opacity="0.62" />
            <stop offset="58%" stop-color="{beam_c}" stop-opacity="0.24" />
            <stop offset="100%" stop-color="{beam_c}" stop-opacity="0.0" />
          </linearGradient>
          <radialGradient id="floor-glow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="{beam_c}" stop-opacity="0.30" />
            <stop offset="100%" stop-color="{beam_c}" stop-opacity="0.0" />
          </radialGradient>
        </defs>
        <ellipse id="spot-pool" cx="{cx:.1f}" cy="{h * 0.56:.1f}" rx="{cone_w * 0.56:.1f}" ry="190" fill="url(#floor-glow)" />
        <g id="spot-rig" transform="rotate(0 {cx:.1f} 24)">
          <polygon points="{cx - cone_top_w * 0.5:.1f},24 {cx + cone_top_w * 0.5:.1f},24 {cx + cone_w * 0.5:.1f},{h + 80} {cx - cone_w * 0.5:.1f},{h + 80}" fill="url(#cone-grad)" />
          <rect x="{cx - 32:.1f}" y="8" width="64" height="22" rx="10" fill="#1E293B" stroke="{accent}" stroke-width="2" />
        </g>
      </svg>
      <div class="lockup" id="lockup">
        {badge_html}
        <div class="sp-title" id="sp-title">{html_lib.escape(p['title'])}</div>
        <div class="sp-rule" id="sp-rule"></div>
        {sub_html}
      </div>
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const rootEl = document.getElementById("card-root");
      const rigEl = document.getElementById("spot-rig");
      const poolEl = document.getElementById("spot-pool");
      const titleEl = document.getElementById("sp-title");
      const ruleEl = document.getElementById("sp-rule");
      const badgeEl = document.getElementById("sp-badge");
      const subEl = document.getElementById("sp-sub");

      function renderProgress(p) {{
        const fadeOut = p > 0.90 ? Math.max(0.0, 1.0 - (p - 0.90) / 0.10) : 1.0;
        rootEl.style.opacity = String(fadeOut.toFixed(3));

        const settle = Math.min(1.0, p / 0.62);
        const angle = cfg.swingDeg * Math.cos(settle * Math.PI * 2.15) * Math.exp(-settle * 2.5) * (1.0 - Math.pow(settle, 3));
        rigEl.setAttribute("transform", `rotate(${{angle.toFixed(2)}} {cx:.1f} 24)`);
        const poolShift = -Math.sin(angle * Math.PI / 180.0) * {h * 0.45:.1f};
        poolEl.setAttribute("cx", ({cx:.1f} + poolShift).toFixed(1));

        const lit = Math.min(1.0, Math.max(0.18, p / 0.44));
        const glowPx = Math.round(14 + 28 * lit);
        titleEl.style.opacity = String((0.28 + 0.72 * lit).toFixed(3));
        titleEl.style.transform = `translate3d(0, ${{(1.0 - lit) * 14}}px, 0) scale(${{(0.95 + 0.05 * lit).toFixed(4)}})`;
        titleEl.style.textShadow = `0 0 ${{glowPx}}px rgba(250, 204, 21, ${{(0.42 * lit).toFixed(2)}}), 0 6px 24px rgba(0,0,0,0.75)`;
        ruleEl.style.transform = `scaleX(${{Math.min(1.0, Math.max(0.15, (p - 0.12) / 0.35)).toFixed(3)}})`;
        if (badgeEl) badgeEl.style.opacity = String(Math.min(1.0, 0.30 + p / 0.30).toFixed(3));
        if (subEl) {{
          const su = Math.max(0.0, Math.min(1.0, (p - 0.18) / 0.36));
          subEl.style.opacity = String((0.15 + 0.85 * su).toFixed(3));
          subEl.style.transform = `translate3d(0, ${{(1.0 - su) * 12}}px, 0)`;
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{ progress: 1, duration: cfg.duration, ease: "none", onUpdate: () => renderProgress(state.progress) }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["spotlight_reveal"] = tl;
    </script>
  </body>
</html>
"""


def _render_candlestick_chart_card(p, *, lw, lh, portrait, duration):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    candles = p['candles']
    n = len(candles)
    panel_w = w - (96 if portrait else 180)
    panel_h = h - (240 if portrait else 150)
    panel_x = (w - panel_w) * 0.5
    panel_y = (h - panel_h) * 0.5

    plot_w = int(panel_w - 120)
    plot_h = int(panel_h - 240)
    pad_l, pad_r, pad_t, pad_b = 84, 30, 30, 56
    inner_w = max(200, plot_w - pad_l - pad_r)
    inner_h = max(140, plot_h - pad_t - pad_b)

    low_min = min(c['low'] for c in candles)
    high_max = max(c['high'] for c in candles)
    span = max(high_max - low_min, max(1e-4, high_max * 0.05))
    y_min = low_min - span * 0.08
    y_max = high_max + span * 0.08

    def y_px(val):
        return pad_t + (1.0 - (val - y_min) / (y_max - y_min)) * inner_h

    grid_svg = []
    for g in range(5):
        frac = g / 4.0
        gy = pad_t + frac * inner_h
        g_val = y_max - frac * (y_max - y_min)
        grid_svg.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{plot_w - pad_r}" y2="{gy:.1f}" '
            f'stroke="rgba(148,163,184,0.18)" stroke-dasharray="6 6" />'
            f'<text x="{pad_l - 12}" y="{gy + 5:.1f}" text-anchor="end" fill="#94A3B8" font-size="16">{g_val:.2f}</text>'
        )

    step = inner_w / n
    body_w = max(8.0, min(36.0, step * 0.58))
    label_stride = 1 if n <= 10 else (2 if n <= 18 else 3)
    candles_svg = []
    ma_pts = []
    callout_xy = (0.0, 0.0)
    for i, c in enumerate(candles):
        cx = pad_l + step * (i + 0.5)
        is_up = c['close'] >= c['open']
        col = p['up_color'] if is_up else p['down_color']
        y_hi, y_lo = y_px(c['high']), y_px(c['low'])
        y_op, y_cl = y_px(c['open']), y_px(c['close'])
        top_b = min(y_op, y_cl)
        bh = max(4.0, abs(y_op - y_cl))
        candles_svg.append(
            f'<g class="candle" id="candle-{i}">'
            f'<line x1="{cx:.1f}" y1="{y_hi:.1f}" x2="{cx:.1f}" y2="{y_lo:.1f}" stroke="{col}" stroke-width="3" />'
            f'<rect x="{cx - body_w * 0.5:.1f}" y="{top_b:.1f}" width="{body_w:.1f}" height="{bh:.1f}" rx="3" fill="{col}" />'
            f'</g>'
        )
        if i % label_stride == 0 or i == n - 1:
            candles_svg.append(
                f'<text x="{cx:.1f}" y="{plot_h - 14}" text-anchor="middle" fill="#94A3B8" font-size="16">{html_lib.escape(c["label"])}</text>'
            )
        win = candles[max(0, i - 2):i + 1]
        sma = sum(x['close'] for x in win) / len(win)
        ma_pts.append((cx, y_px(sma)))
        if i == p['callout_index']:
            callout_xy = (cx, y_hi)

    ma_path = ' '.join(f'{x:.1f},{y:.1f}' for x, y in ma_pts)
    ma_len = sum(
        math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(ma_pts, ma_pts[1:])
    ) + 20.0
    first_open = candles[0]['open']
    last_close = candles[-1]['close']
    pct = ((last_close - first_open) / first_open) * 100.0
    pct_col = p['up_color'] if pct >= 0 else p['down_color']
    callout_c = candles[p['callout_index']]

    cfg = {
        'duration': float(duration),
        'count': n,
        'maLen': round(ma_len, 1),
        'calloutIdx': int(p['callout_index']),
        'closes': [c['close'] for c in candles],
        'firstOpen': float(first_open),
    }

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{
        position: relative; width: {w}px; height: {h}px;
        background: transparent;
      }}
      .stage-backdrop {{
        position: absolute; inset: 0;
        background: {bg_rgba};
        pointer-events: none;
      }}
      .term-panel {{
        position: absolute; left: {panel_x:.1f}px; top: {panel_y:.1f}px;
        width: {panel_w:.1f}px; height: {panel_h:.1f}px;
        border-radius: 12px; padding: 36px 48px;
        background: rgba(10, 10, 12, 0.96);
        border: 1px solid rgba(244, 241, 234, 0.2);
        box-shadow: 0 28px 72px rgba(0, 0, 0, 0.65);
        display: flex; flex-direction: column; justify-content: space-between;
      }}
      .top-bar {{
        display: flex; justify-content: space-between; align-items: flex-start; gap: 24px;
      }}
      .meta-row {{ display: flex; align-items: center; gap: 12px; }}
      .badge-pill {{
        padding: 5px 12px; border-radius: 4px;
        background: rgba(24, 24, 28, 0.95); border: 1px solid {p['ma_color']};
        color: {p['ma_color']}; font-size: 15px; font-weight: 700; letter-spacing: 0.1em;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
      }}
      .sym-tag {{ color: #D6D1C7; font-size: 18px; font-weight: 700; letter-spacing: 0.08em; font-family: "OpenEditMono", "OpenEditCJK", monospace; }}
      .chart-title {{ margin-top: 10px; color: #F4F1EA; font-size: 40px; font-weight: 800; line-height: 1.15; }}
      .ticker-box {{ text-align: right; }}
      .ticker-val {{ color: #F4F1EA; font-size: 46px; font-weight: 900; font-family: "OpenEditDisplay", "OpenEditCJK", sans-serif; font-variant-numeric: tabular-nums; }}
      .ticker-pct {{ margin-top: 4px; color: {pct_col}; font-size: 20px; font-weight: 800; }}
      .plot-wrap {{ position: relative; width: {plot_w}px; height: {plot_h}px; margin: 0 auto; }}
      .callout-pill {{
        position: absolute; transform: translate(-50%, -115%);
        padding: 6px 12px; border-radius: 4px; white-space: nowrap;
        background: #0A0A0C; border: 1px solid {p['ma_color']};
        color: #F4F1EA; font-size: 16px; font-weight: 700;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
        box-shadow: 0 10px 24px rgba(0, 0, 0, 0.55);
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="candlestick_chart" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      <div class="stage-backdrop"></div>
      <div class="term-panel" id="term-panel">
        <div class="top-bar">
          <div>
            <div class="meta-row">
              <span class="badge-pill">{html_lib.escape(p['badge'])}</span>
              <span class="sym-tag">{html_lib.escape(p['symbol'])}</span>
            </div>
            <div class="chart-title">{html_lib.escape(p['title'])}</div>
          </div>
          <div class="ticker-box">
            <div class="ticker-val" id="ticker-val">{last_close:.2f}</div>
            <div class="ticker-pct" id="ticker-pct">{'+' if pct >= 0 else ''}{pct:.2f}%</div>
          </div>
        </div>
        <div class="plot-wrap">
          <svg width="{plot_w}" height="{plot_h}" viewBox="0 0 {plot_w} {plot_h}">
            {''.join(grid_svg)}
            {''.join(candles_svg)}
            <polyline id="ma-line" points="{ma_path}" fill="none" stroke="{p['ma_color']}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="{ma_len:.1f}" stroke-dashoffset="{ma_len:.1f}" />
          </svg>
          <div class="callout-pill" id="callout-pill" style="left:{callout_xy[0]:.1f}px;top:{max(38.0, callout_xy[1]):.1f}px;">
            {html_lib.escape(p['callout_label'])} · {callout_c['close']:.2f}
          </div>
        </div>
      </div>
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const rootEl = document.getElementById("card-root");
      const panelEl = document.getElementById("term-panel");
      const maEl = document.getElementById("ma-line");
      const calloutEl = document.getElementById("callout-pill");
      const valEl = document.getElementById("ticker-val");
      const pctEl = document.getElementById("ticker-pct");
      const candleEls = Array.from({{ length: cfg.count }}, (_, i) => document.getElementById("candle-" + i));

      function renderProgress(p) {{
        const fadeOut = p > 0.90 ? Math.max(0.0, 1.0 - (p - 0.90) / 0.10) : 1.0;
        rootEl.style.opacity = String(fadeOut.toFixed(3));
        const pIn = Math.min(1.0, p / 0.14);
        panelEl.style.transform = `translate3d(0, ${{(1.0 - pIn) * 16}}px, 0)`;

        const revealFrac = Math.min(1.0, p / 0.68);
        const activeFloat = revealFrac * cfg.count;
        for (let i = 0; i < cfg.count; i++) {{
          const u = Math.max(0.0, Math.min(1.0, activeFloat - i));
          candleEls[i].style.opacity = String((0.14 + 0.86 * u).toFixed(3));
        }}
        maEl.setAttribute("stroke-dashoffset", ((1.0 - revealFrac) * cfg.maLen).toFixed(1));

        const idxNow = Math.min(cfg.count - 1, Math.max(0, Math.floor(revealFrac * (cfg.count - 1))));
        const curClose = cfg.closes[idxNow];
        const curPct = ((curClose - cfg.firstOpen) / cfg.firstOpen) * 100.0;
        valEl.textContent = curClose.toFixed(2);
        pctEl.textContent = `${{curPct >= 0 ? "+" : ""}}${{curPct.toFixed(2)}}%`;

        const cTrigger = (cfg.calloutIdx + 0.6) / cfg.count;
        const cu = Math.max(0.0, Math.min(1.0, (revealFrac - cTrigger) / 0.16));
        calloutEl.style.opacity = String(cu.toFixed(3));
        calloutEl.style.transform = `translate(-50%, -115%) scale(${{(0.75 + 0.25 * cu).toFixed(3)}})`;
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{ progress: 1, duration: cfg.duration, ease: "none", onUpdate: () => renderProgress(state.progress) }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["candlestick_chart"] = tl;
    </script>
  </body>
</html>
"""


def _render_editorial_collage_card(p, *, lw, lh, portrait, duration, asset_urls):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    paper = p['paper_color']
    ink = p['ink_color']
    items = p['items']
    n = len(items)

    if portrait:
        card_w = min(740, w - 160) if n == 1 else (min(520, w - 160) if n == 2 else 430)
        card_h = 540 if n == 1 else (420 if n == 2 else 340)
        start_y = 390.0
        gap_y = 42.0
        boxes = []
        for idx in range(n):
            shift_x = (-32 if idx % 2 == 0 else 32) if n >= 2 else 0
            cx = w * 0.5 + shift_x
            cy = start_y + idx * (card_h + gap_y) + card_h * 0.5
            boxes.append((cx - card_w * 0.5, cy - card_h * 0.5, card_w, card_h, -4.5 if idx % 2 == 0 else 3.8))
    else:
        gap_x = 64.0
        card_w = 620.0 if n == 1 else (520.0 if n == 2 else 440.0)
        card_h = 460.0 if n <= 2 else 420.0
        total_w = n * card_w + (n - 1) * gap_x
        x0 = (w - total_w) * 0.5
        cy = 340.0 + (h - 360.0) * 0.5
        boxes = []
        for idx in range(n):
            rot = (-4.0 if idx % 2 == 0 else 3.5) if n > 1 else -2.0
            dy = (-14.0 if idx % 2 == 0 else 16.0) if n > 1 else 0.0
            boxes.append((x0 + idx * (card_w + gap_x), cy - card_h * 0.5 + dy, card_w, card_h, rot))

    cutouts_html = []
    for idx, (it, (bx, by, bw, bh, rot)) in enumerate(zip(items, boxes)):
        if it.get('video'):
            src = html_lib.escape(asset_urls[f'item_{idx}'])
            media_html = f'<video id="hf-vid-{idx}" src="{src}" data-start="0" data-duration="{duration}" muted playsinline preload="auto"></video>'
        elif it.get('image'):
            src = html_lib.escape(asset_urls[f'item_{idx}'])
            media_html = f'<img src="{src}" alt="" />'
        else:
            media_html = (
                f'<div class="halftone-ph" style="background:{it["accent"]};">'
                f'<span class="ph-num">#{idx + 1:02d}</span>'
                f'</div>'
            )
        cutouts_html.append(
            f'<div class="cutout" id="cutout-{idx}" '
            f'style="left:{bx:.1f}px;top:{by:.1f}px;width:{bw:.1f}px;height:{bh:.1f}px;--rot:{rot}deg;">'
            f'<div class="tape" style="background:{it["accent"]};"></div>'
            f'<div class="cut-media">{media_html}</div>'
            f'<div class="cut-cap">{html_lib.escape(it["caption"])}</div>'
            f'</div>'
        )

    note_html = f'<div class="ed-note">{html_lib.escape(p["note"])}</div>' if p['note'] else ''
    cfg = {'duration': float(duration), 'count': n, 'steps': max(6, int(round(duration * p['stop_motion_fps'])))}

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("../vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
        font-style: normal;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
        font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{
        position: relative; width: {w}px; height: {h}px;
        background: transparent;
      }}
      .stage-backdrop {{
        position: absolute; inset: 0;
        background: {bg_rgba};
        pointer-events: none;
      }}
      .halftone-dots {{
        position: absolute; inset: 0; pointer-events: none;
        background-image: radial-gradient(rgba(17, 24, 39, 0.14) 1.6px, transparent 1.6px);
        background-size: 14px 14px;
      }}
      .masthead {{
        position: absolute; top: {72 if portrait else 58}px; left: 88px; right: 88px;
        display: flex; flex-direction: column; align-items: center; text-align: center;
      }}
      .kicker-pill {{
        padding: 8px 22px; background: {ink}; color: {paper};
        font-size: 18px; font-weight: 900; letter-spacing: 0.16em;
        border: 3px solid {paper}; box-shadow: 5px 5px 0 rgba(17, 24, 39, 0.32);
      }}
      .ed-title {{
        margin-top: 18px; color: {ink}; font-size: {64 if portrait else 58}px;
        font-weight: 900; line-height: 1.12;
        background: {paper}; padding: 10px 26px; border: 4px solid {ink};
        box-shadow: 8px 8px 0 {ink};
      }}
      .ed-note {{
        margin-top: 12px; color: {ink}; font-size: 24px; font-weight: 700;
        background: rgba(255, 253, 245, 0.92); padding: 4px 16px; border-radius: 6px;
      }}
      .cutout {{
        position: absolute; background: {paper}; padding: 18px 18px 14px 18px;
        border: 5px solid {ink};
        box-shadow: 12px 12px 0 rgba(17, 24, 39, 0.90);
        display: flex; flex-direction: column;
        transform: rotate(var(--rot));
      }}
      .tape {{
        position: absolute; top: -16px; left: 50%; width: 112px; height: 28px;
        transform: translateX(-50%) rotate(-2deg);
        border: 3px solid {ink}; opacity: 0.95;
      }}
      .cut-media {{
        flex: 1; width: 100%; overflow: hidden; border: 3px solid {ink}; background: #1E293B;
      }}
      .cut-media img, .cut-media video {{
        width: 100%; height: 100%; object-fit: cover; filter: contrast(1.08) saturate(0.92); display: block;
      }}
      .halftone-ph {{
        width: 100%; height: 100%; display: flex; align-items: center; justify-content: center;
        background-image: radial-gradient(rgba(17, 24, 39, 0.22) 2px, transparent 2px);
        background-size: 12px 12px;
      }}
      .ph-num {{
        padding: 10px 22px; background: {paper}; color: {ink};
        border: 4px solid {ink}; font-size: 42px; font-weight: 900;
      }}
      .cut-cap {{
        padding-top: 12px; color: {ink}; font-size: 26px; font-weight: 900;
        text-align: center; letter-spacing: 0.04em;
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="editorial_collage_card" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      <div class="stage-backdrop"></div>
      <div class="halftone-dots"></div>
      <div class="masthead" id="masthead">
        <div class="kicker-pill">{html_lib.escape(p['kicker'])}</div>
        <div class="ed-title">{html_lib.escape(p['title'])}</div>
        {note_html}
      </div>
      {''.join(cutouts_html)}
    </div>
    <script>
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const rootEl = document.getElementById("card-root");
      const mastEl = document.getElementById("masthead");
      const cutEls = Array.from({{ length: cfg.count }}, (_, i) => document.getElementById("cutout-" + i));

      function renderProgress(p) {{
        const q = Math.floor(p * cfg.steps) / cfg.steps;
        const fadeOut = p > 0.90 ? Math.max(0.0, 1.0 - (p - 0.90) / 0.10) : 1.0;
        rootEl.style.opacity = String(fadeOut.toFixed(3));

        const mIn = Math.min(1.0, q / 0.16);
        mastEl.style.transform = `translate3d(0, ${{(1.0 - mIn) * -18}}px, 0) scale(${{(0.94 + 0.06 * mIn).toFixed(3)}})`;

        for (let i = 0; i < cfg.count; i++) {{
          const start = 0.08 + i * 0.14;
          const u = Math.max(0.0, Math.min(1.0, (q - start) / 0.20));
          const rotMatch = cutEls[i].style.getPropertyValue("--rot") || "0deg";
          const sc = 0.72 + 0.28 * u;
          const ty = (1.0 - u) * 38.0;
          cutEls[i].style.opacity = String((u > 0 ? 1.0 : 0.18).toFixed(2));
          cutEls[i].style.transform = `translate3d(0, ${{ty.toFixed(1)}}px, 0) rotate(${{rotMatch}}) scale(${{sc.toFixed(3)}})`;
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{ progress: 1, duration: cfg.duration, ease: "none", onUpdate: () => renderProgress(state.progress) }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["editorial_collage_card"] = tl;
    </script>
  </body>
</html>
"""


def _chained_camera_js():
    """Shared additive chained-null 3D camera evaluator (overlapping moves eliminate kinks)."""
    return """
      function evalChainedCamera(moves, t) {
        let x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0;
        for (const mv of moves) {
          const span = Math.max(0.05, mv.duration || 0.5);
          const u = Math.max(0.0, Math.min(1.0, (t - mv.start) / span));
          if (u <= 0) continue;
          const e = 1.0 - Math.pow(1.0 - u, 3.6);
          x += (mv.dx || 0) * e;
          y += (mv.dy || 0) * e;
          z += (mv.dz || 0) * e;
          rx += (mv.rx || 0) * e;
          ry += (mv.ry || 0) * e;
          rz += (mv.rz || 0) * e;
        }
        return { x, y, z, rx, ry, rz };
      }
    """


def _render_spatial_lyrics_3d_card(p, *, lw, lh, portrait, duration):
    bg_rgba = _hex_to_rgba_css(p['bg_color'], p['bg_opacity'])
    accent = p['accent_color']
    text_col = p['text_color']
    n = len(p['lines'])
    font_sz = int(round(p['font_size'] or (86 if portrait else 108)))
    step_t = max(0.32, (duration * 0.82) / max(n, 1))

    nodes = []
    for i, item in enumerate(p['lines']):
        t_i = item['time'] if item['time'] is not None else round(0.12 + i * step_t, 4)
        wx = item['x'] if item['x'] is not None else ((i % 2 * 2 - 1) * (130 if portrait else 210) if i > 0 else 0.0)
        wy = item['y'] if item['y'] is not None else (((i % 3) - 1) * 95.0 if i > 0 else 0.0)
        wz = item['z'] if item['z'] is not None else float(-220 * i)
        nodes.append({
            'text': item['text'],
            'time': t_i,
            'x': wx,
            'y': wy,
            'z': wz,
            'accent': bool(item.get('accent')),
        })

    moves = []
    prev_x, prev_y, prev_z = 0.0, 0.0, 0.0
    for i, nd in enumerate(nodes):
        tx, ty, tz = nd['x'], nd['y'], nd['z'] + 80.0
        lead = 0.08 if i > 0 else 0.0
        mv_start = max(0.0, nd['time'] - lead)
        mv_dur = max(0.36, step_t * 1.18)
        moves.append({
            'start': round(mv_start, 4),
            'duration': round(mv_dur, 4),
            'dx': round(tx - prev_x, 2),
            'dy': round(ty - prev_y, 2),
            'dz': round(tz - prev_z, 2),
            'ry': round(((i % 2) * 2 - 1) * 4.5, 2),
            'rz': round(((i % 3) - 1) * 1.8, 2),
        })
        prev_x, prev_y, prev_z = tx, ty, tz

    stars = []
    for k in range(p['star_count']):
        seed = (k + 1) * 2654435761
        sx = ((seed % 1000) / 1000.0 - 0.5) * lw * 1.8
        sy = (((seed // 1000) % 1000) / 1000.0 - 0.5) * lh * 1.8
        sz = -(((seed // 1000000) % 1000) / 1000.0) * 2400.0 - 80.0
        sz_px = 4.0 + ((k * 7) % 10)
        stars.append({'x': round(sx, 1), 'y': round(sy, 1), 'z': round(sz, 1), 'size': sz_px})

    nodes_html = []
    for i, nd in enumerate(nodes):
        col = accent if nd['accent'] else text_col
        nodes_html.append(
            f'<div class="lyric-node" id="lyric-{i}" '
            f'style="color:{col}; font-size:{font_sz}px;">'
            f'{html_lib.escape(nd["text"])}</div>'
        )

    cfg = {
        'duration': duration, 'lw': lw, 'lh': lh, 'fov': p['camera_fov'],
        'nodes': nodes, 'moves': moves, 'stars': stars,
    }
    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <script src="vendor/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "OpenEditCJK";
        src: url("vendor/cjk.ttf") format("truetype");
        font-weight: 100 900;
      }}
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      html, body {{
        width: {lw}px; height: {lh}px; overflow: hidden;
        background: transparent; font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{
        position: relative; width: {lw}px; height: {lh}px;
        background: {bg_rgba}; perspective: {p['camera_fov']}px;
        overflow: hidden;
      }}
      #star-canvas {{
        position: absolute; inset: 0; width: {lw}px; height: {lh}px; pointer-events: none;
      }}
      #cam-world {{
        position: absolute; left: 50%; top: 50%;
        width: 0; height: 0; transform-style: preserve-3d;
      }}
      .lyric-node {{
        position: absolute; left: 0; top: 0;
        transform-style: preserve-3d; white-space: nowrap;
        font-weight: 900; letter-spacing: 0.03em;
        text-shadow: 0 10px 28px rgba(0, 0, 0, 0.72), 0 0 22px rgba(255, 255, 255, 0.35);
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="spatial_lyrics_3d" data-start="0" data-duration="{duration}" data-width="{lw}" data-height="{lh}">
      <canvas id="star-canvas" width="{lw}" height="{lh}"></canvas>
      <div id="cam-world">{''.join(nodes_html)}</div>
    </div>
    <script>
      {_chained_camera_js()}
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const rootEl = document.getElementById("card-root");
      const worldEl = document.getElementById("cam-world");
      const starCanvas = document.getElementById("star-canvas");
      const sctx = starCanvas.getContext("2d");
      const lyricEls = cfg.nodes.map((_, i) => document.getElementById("lyric-" + i));

      function drawStars(cam) {{
        sctx.clearRect(0, 0, cfg.lw, cfg.lh);
        const cx = cfg.lw * 0.5, cy = cfg.lh * 0.5;
        for (const s of cfg.stars) {{
          const dz = cfg.fov - (s.z - cam.z);
          if (dz < 60) continue;
          const sc = cfg.fov / dz;
          const px = cx + (s.x - cam.x) * sc;
          const py = cy + (s.y - cam.y) * sc;
          if (px < -40 || px > cfg.lw + 40 || py < -40 || py > cfg.lh + 40) continue;
          const r = Math.max(1.2, s.size * sc);
          sctx.save();
          sctx.translate(px, py);
          sctx.fillStyle = "rgba(255, 255, 255, 0.78)";
          sctx.beginPath();
          sctx.moveTo(0, -r); sctx.lineTo(r * 0.28, -r * 0.28);
          sctx.lineTo(r, 0); sctx.lineTo(r * 0.28, r * 0.28);
          sctx.lineTo(0, r); sctx.lineTo(-r * 0.28, r * 0.28);
          sctx.lineTo(-r, 0); sctx.lineTo(-r * 0.28, -r * 0.28);
          sctx.closePath(); sctx.fill();
          sctx.restore();
        }}
      }}

      function renderProgress(p) {{
        const t = p * cfg.duration;
        const fadeOut = p > 0.90 ? Math.max(0.0, 1.0 - (p - 0.90) / 0.10) : 1.0;
        rootEl.style.opacity = String(fadeOut.toFixed(3));
        const cam = evalChainedCamera(cfg.moves, t);
        worldEl.style.transform =
          `rotateZ(${{(-cam.rz).toFixed(2)}}deg) rotateY(${{(-cam.ry).toFixed(2)}}deg) ` +
          `translate3d(${{(-cam.x).toFixed(1)}}px, ${{(-cam.y).toFixed(1)}}px, ${{(-cam.z).toFixed(1)}}px)`;
        drawStars(cam);

        for (let i = 0; i < cfg.nodes.length; i++) {{
          const nd = cfg.nodes[i];
          const dt = t - nd.time;
          const u = Math.max(0.0, Math.min(1.0, dt / 0.28));
          const pop = dt < 0 ? 0.0 : (1.0 - Math.pow(1.0 - u, 3.0));
          const sc = 0.72 + 0.28 * pop;
          lyricEls[i].style.opacity = String(pop.toFixed(3));
          lyricEls[i].style.transform =
            `translate3d(${{nd.x}}px, ${{nd.y}}px, ${{nd.z}}px) translate(-50%, -50%) scale(${{sc.toFixed(3)}})`;
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{ progress: 1, duration: cfg.duration, ease: "none", onUpdate: () => renderProgress(state.progress) }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["spatial_lyrics_3d"] = tl;
    </script>
  </body>
</html>
"""


def _render_chat_dialogue_stage_card(p, *, lw, lh, portrait, duration):
    bg_rgba = _hex_to_rgba_css(p['bg_color'], p['bg_opacity'])
    has_banner = bool(p['banner_title'])
    n = len(p['messages'])
    end_msg_frac = 0.72 if has_banner else 0.88
    step_t = max(0.35, (duration * end_msg_frac) / max(n, 1))
    card_w = min(lw - 72, 760 if portrait else 880)
    card_h = min(lh - 80, 1280 if portrait else 860)
    pad_top = 104
    row_h = max(92, min(140, (card_h - pad_top - 48) // max(n, 1)))

    msgs = []
    for i, m in enumerate(p['messages']):
        t_i = m['time'] if m['time'] is not None else round(0.10 + i * step_t, 4)
        cy = pad_top + i * row_h + row_h * 0.5
        cx = (card_w * 0.34) if m['side'] == 'left' else (card_w * 0.66)
        msgs.append({
            'side': m['side'], 'text': m['text'], 'time': t_i,
            'cx': round(cx, 1), 'cy': round(cy, 1),
        })

    # Chained additive camera: zoom & pan onto each bubble, then pull back to 1.0 for banner / overview
    zoom = p['zoom_scale']
    z_dz = round((zoom - 1.0) * 420.0, 1)
    moves = []
    px, py, pz = card_w * 0.5, card_h * 0.5, 0.0
    for i, m in enumerate(msgs):
        lead = 0.08 if i > 0 else 0.0
        moves.append({
            'start': round(max(0.0, m['time'] - lead), 4),
            'duration': round(max(0.34, step_t * 0.92), 4),
            'dx': round(m['cx'] - px, 1),
            'dy': round(m['cy'] - py, 1),
            'dz': round(z_dz - pz, 1),
        })
        px, py, pz = m['cx'], m['cy'], z_dz
    pull_t = round(duration * (0.74 if has_banner else 0.86), 4)
    moves.append({
        'start': pull_t,
        'duration': round(max(0.30, duration - pull_t - 0.10), 4),
        'dx': round(card_w * 0.5 - px, 1),
        'dy': round(card_h * 0.5 - py, 1),
        'dz': round(-pz, 1),
    })

    rows_html = []
    for i, m in enumerate(msgs):
        is_left = m['side'] == 'left'
        cls = 'bubble left' if is_left else 'bubble right'
        bg = p['bubble_left_bg'] if is_left else p['bubble_right_bg']
        fg = '#121212' if is_left else '#F4F1EA'
        orig = 'bottom left' if is_left else 'bottom right'
        rows_html.append(
            f'<div class="msg-row {"row-left" if is_left else "row-right"}" style="height:{row_h}px;">'
            f'<div class="{cls}" id="msg-{i}" style="background:{bg}; color:{fg}; transform-origin:{orig};">'
            f'{html_lib.escape(m["text"])}</div></div>'
        )

    banner_html = ''
    if has_banner:
        banner_html = (
            f'<div class="top-banner" id="top-banner">'
            f'<div class="bn-title">{html_lib.escape(p["banner_title"])}</div>'
            f'<div class="bn-body">{html_lib.escape(p["banner_body"] or "新消息提醒")}</div>'
            f'</div>'
        )

    cfg = {
        'duration': duration, 'card_w': card_w, 'card_h': card_h,
        'msgs': msgs, 'moves': moves, 'has_banner': has_banner, 'pull_t': pull_t,
    }
    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <script src="vendor/gsap.min.js"></script>
    <style>
      * {{ box-sizing: border-box; margin: 0; padding: 0; }}
      html, body {{
        width: {lw}px; height: {lh}px; overflow: hidden;
        background: transparent; font-family: "OpenEditCJK", sans-serif;
      }}
      #card-root {{
        position: relative; width: {lw}px; height: {lh}px;
        background: {bg_rgba}; perspective: 960px;
        display: flex; align-items: center; justify-content: center; overflow: hidden;
      }}
      #phone-stage {{
        position: relative; width: {card_w}px; height: {card_h}px;
        background: #F1F5F9; border-radius: 36px; overflow: hidden;
        box-shadow: 0 28px 60px rgba(0,0,0,0.45);
        transform-style: preserve-3d;
      }}
      .header-bar {{
        height: {pad_top}px; background: #EDE9E0; border-bottom: 1.5px solid #D4CEC2;
        display: flex; align-items: center; justify-content: center;
        font-size: 32px; font-weight: 800; color: #121212;
      }}
      .chat-body {{
        padding: 18px 34px; display: flex; flex-direction: column;
      }}
      .msg-row {{ display: flex; align-items: center; width: 100%; }}
      .row-left {{ justify-content: flex-start; }}
      .row-right {{ justify-content: flex-end; }}
      .bubble {{
        max-width: 74%; padding: 18px 26px; border-radius: 14px;
        font-size: 28px; font-weight: 700; line-height: 1.35;
        box-shadow: 0 8px 20px rgba(0, 0, 0, 0.14);
      }}
      .top-banner {{
        position: absolute; left: 26px; right: 26px; top: 20px;
        padding: 18px 24px; border-radius: 10px; background: #0A0A0C; color: #F4F1EA;
        box-shadow: 0 18px 36px rgba(0, 0, 0, 0.36); z-index: 5;
      }}
      .bn-title {{ font-size: 22px; font-weight: 800; color: #E5A95C; font-family: "OpenEditMono", "OpenEditCJK", monospace; }}
      .bn-body {{ font-size: 24px; font-weight: 600; margin-top: 4px; color: #F4F1EA; }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="chat_dialogue_stage" data-start="0" data-duration="{duration}" data-width="{lw}" data-height="{lh}">
      <div id="phone-stage">
        <div class="header-bar">{html_lib.escape(p['contact_name'])}</div>
        <div class="chat-body">{''.join(rows_html)}</div>
        {banner_html}
      </div>
    </div>
    <script>
      {_chained_camera_js()}
      const cfg = {json.dumps(cfg, ensure_ascii=False)};
      const rootEl = document.getElementById("card-root");
      const stageEl = document.getElementById("phone-stage");
      const msgEls = cfg.msgs.map((_, i) => document.getElementById("msg-" + i));
      const bannerEl = document.getElementById("top-banner");

      function renderProgress(p) {{
        const t = p * cfg.duration;
        const fadeOut = p > 0.92 ? Math.max(0.0, 1.0 - (p - 0.92) / 0.08) : 1.0;
        rootEl.style.opacity = String(fadeOut.toFixed(3));
        const cam = evalChainedCamera(cfg.moves, t);
        const cx = cfg.card_w * 0.5, cy = cfg.card_h * 0.5;
        stageEl.style.transform =
          `translate3d(${{(cx - cam.x).toFixed(1)}}px, ${{(cy - cam.y).toFixed(1)}}px, ${{cam.z.toFixed(1)}}px)`;

        for (let i = 0; i < cfg.msgs.length; i++) {{
          const m = cfg.msgs[i];
          const dt = t - m.time;
          const u = Math.max(0.0, Math.min(1.0, dt / 0.36));
          const pop = dt < 0 ? 0.0 : (1.0 - Math.pow(1.0 - u, 3.4));
          msgEls[i].style.opacity = String(pop.toFixed(3));
          msgEls[i].style.transform = `scale(${{pop.toFixed(3)}})`;
        }}
        if (bannerEl) {{
          const bu = Math.max(0.0, Math.min(1.0, (t - cfg.pull_t) / 0.32));
          const ease = 1.0 - Math.pow(1.0 - bu, 3.0);
          const ty = -180.0 * (1.0 - ease);
          bannerEl.style.opacity = String(ease.toFixed(3));
          bannerEl.style.transform = `translate3d(0, ${{ty.toFixed(1)}}px, 0)`;
        }}
      }}

      const state = {{ progress: 0 }};
      const tl = gsap.timeline({{ paused: true }});
      tl.to(state, {{ progress: 1, duration: cfg.duration, ease: "none", onUpdate: () => renderProgress(state.progress) }}, 0);
      renderProgress(0);
      window.__timelines = window.__timelines || {{}};
      window.__timelines["chat_dialogue_stage"] = tl;
    </script>
  </body>
</html>
"""


def _role_font_faces_css(prefix='../vendor', role_urls=None):
    urls = role_urls or {}

    def _norm(val, fallback):
        raw = str(val or fallback).replace('\\', '/')
        for strip_p in ('../vendor/', 'vendor/'):
            if raw.startswith(strip_p):
                raw = raw[len(strip_p):]
                break
        return raw if raw.startswith(('http://', 'https://', 'data:', '/')) else f'{prefix.rstrip("/")}/{raw}'

    sans_url = _norm(urls.get('sans'), 'cjk.ttf')
    serif_url = _norm(urls.get('serif'), sans_url.split('vendor/')[-1] if 'vendor/' in sans_url else 'cjk.ttf')
    display_url = _norm(urls.get('display'), sans_url.split('vendor/')[-1] if 'vendor/' in sans_url else 'cjk.ttf')
    brush_url = _norm(urls.get('brush'), serif_url.split('vendor/')[-1] if 'vendor/' in serif_url else 'cjk.ttf')
    mono_url = _norm(urls.get('mono'), sans_url.split('vendor/')[-1] if 'vendor/' in sans_url else 'cjk.ttf')

    def _fmt(u):
        lu = str(u).lower()
        if lu.endswith('.otf'):
            return 'opentype'
        if lu.endswith('.woff2'):
            return 'woff2'
        return 'truetype'

    return f"""
      @font-face {{ font-family: "OpenEditCJK"; src: url("{sans_url}") format("{_fmt(sans_url)}"); font-weight: 100 900; font-style: normal; }}
      @font-face {{ font-family: "OpenEditSerif"; src: url("{serif_url}") format("{_fmt(serif_url)}"); font-weight: 100 900; font-style: normal; }}
      @font-face {{ font-family: "OpenEditDisplay"; src: url("{display_url}") format("{_fmt(display_url)}"); font-weight: 100 900; font-style: normal; }}
      @font-face {{ font-family: "OpenEditBrush"; src: url("{brush_url}") format("{_fmt(brush_url)}"); font-weight: 100 900; font-style: normal; }}
      @font-face {{ font-family: "OpenEditMono"; src: url("{mono_url}") format("{_fmt(mono_url)}"); font-weight: 100 900; font-style: normal; }}"""


def _font_family_for_role(role):
    if role == 'serif':
        return '"OpenEditSerif", "OpenEditCJK", serif'
    if role == 'display':
        return '"OpenEditDisplay", "OpenEditCJK", sans-serif'
    if role == 'brush':
        return '"OpenEditBrush", "OpenEditSerif", "OpenEditCJK", serif'
    if role == 'mono':
        return '"OpenEditMono", "OpenEditCJK", monospace'
    return '"OpenEditCJK", sans-serif'


def _resolve_role_font_pack(font_file):
    try:
        fp = Path(font_file) if font_file is not None else None
        if fp is None or not fp.is_file():
            return {}
        return runtime_paths.discover_font_pack(fp)
    except (OSError, TypeError, ValueError):
        return {}


def _role_font_urls_from_pack(pack):
    urls = {}
    for role in ('serif', 'display', 'brush', 'mono'):
        cand = pack.get(role)
        if cand is not None:
            try:
                cp = Path(cand)
                if cp.is_file() and cp.suffix.lower() in ('.ttf', '.otf', '.woff2'):
                    urls[role] = f'../vendor/fonts/role_{role}{cp.suffix.lower()}'
            except (OSError, TypeError):
                continue
    return urls


def _render_editorial_title_bleed_card(p, *, lw, lh, portrait, duration, role_font_urls=None):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    fam = _font_family_for_role(p['font_role'])
    accent = p['accent_color']
    text_color = p['text_color']
    layout = p['layout']
    title_sz = (108 if portrait else 132) if layout == 'bleed' else (88 if portrait else 104)
    if len(p['title']) > 12:
        title_sz = max(56, int(title_sz * 0.72))
    pad_x = 64 if portrait else 96
    align_style = 'left'
    container_css = f'left:{pad_x}px; right:{pad_x}px; top:50%; margin-top:-{int(title_sz * 0.9)}px;'
    if layout == 'split':
        container_css = f'left:{pad_x}px; right:{pad_x}px; bottom:{180 if portrait else 132}px;'
    elif layout == 'bleed':
        align_style = 'center'
        container_css = f'left:0; right:0; top:50%; margin-top:-{int(title_sz * 0.9)}px; padding:0 28px;'

    idx_html = f'<span class="ed-idx">{html_lib.escape(p["index_label"])}</span>' if p['index_label'] else ''
    kicker_html = f'<span class="ed-kicker">{html_lib.escape(p["kicker"])}</span>' if p['kicker'] else ''
    meta_html = f'<div class="ed-meta">{idx_html}{kicker_html}</div>' if (idx_html or kicker_html) else ''
    sub_html = f'<div class="ed-sub-mask"><div class="ed-sub">{html_lib.escape(p["subtitle"])}</div></div>' if p['subtitle'] else ''
    grain_op = round(float(p['grain']), 3)
    blend = p['blend_mode']
    backdrop_html = f'<div class="ed-backdrop" style="background:{bg_rgba};"></div>' if p['bg_opacity'] > 0.5 else ''
    grain_html = (
        f'<svg class="ed-grain" viewBox="0 0 256 256" preserveAspectRatio="none" style="opacity:{grain_op};">'
        f'<filter id="edg"><feTurbulence type="fractalNoise" baseFrequency="0.88" numOctaves="2" stitchTiles="stitch"/></filter>'
        f'<rect width="100%" height="100%" filter="url(#edg)"/></svg>'
        if grain_op > 0.005 else ''
    )

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
{_role_font_faces_css('../vendor', role_font_urls)}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{
        width: {w}px; height: {h}px; overflow: hidden;
        background: transparent !important;
      }}
      #card-root {{
        position: relative; width: {w}px; height: {h}px;
        background: transparent; overflow: hidden;
        mix-blend-mode: {blend};
      }}
      .ed-backdrop {{ position: absolute; inset: 0; }}
      .ed-grain {{ position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }}
      .ed-stage {{
        position: absolute; {container_css}
        text-align: {align_style};
      }}
      .ed-meta {{
        display: flex; align-items: baseline; gap: 18px;
        justify-content: {'center' if align_style == 'center' else 'flex-start'};
        margin-bottom: 18px;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
        font-size: 20px; letter-spacing: 0.22em; color: {accent};
      }}
      .ed-idx {{ opacity: 0.86; }}
      .ed-kicker {{ font-family: "OpenEditCJK", sans-serif; letter-spacing: 0.26em; font-weight: 500; }}
      .ed-rule {{
        height: 1px; width: 100%; background: {accent};
        transform-origin: {'center' if align_style == 'center' else 'left'} center;
        transform: scaleX(0); margin-bottom: 24px; opacity: 0.9;
      }}
      .ed-title-mask {{ overflow: hidden; padding-bottom: 10px; }}
      .ed-title {{
        font-family: {fam}; font-size: {title_sz}px; line-height: 1.06;
        font-weight: 700; color: {text_color};
        letter-spacing: {'-0.02em' if layout == 'bleed' else '0.02em'};
        text-shadow: 0 2px 18px rgba(0, 0, 0, 0.34);
        transform: translateY(112%);
      }}
      .ed-sub-mask {{ overflow: hidden; margin-top: 20px; }}
      .ed-sub {{
        font-family: "OpenEditCJK", sans-serif; font-size: {26 if portrait else 30}px;
        line-height: 1.4; font-weight: 400; letter-spacing: 0.08em;
        color: {text_color}; opacity: 0.86;
        text-shadow: 0 1px 12px rgba(0, 0, 0, 0.38);
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="editorial_title_bleed" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      {backdrop_html}
      {grain_html}
      <div class="ed-stage">
        {meta_html}
        <div class="ed-rule" id="ed-rule"></div>
        <div class="ed-title-mask"><div class="ed-title" id="ed-title">{html_lib.escape(p['title'])}</div></div>
        {sub_html}
      </div>
    </div>
    <script>
      const dur = {float(duration):.4f};
      const inDur = Math.min(0.65, dur * 0.36);
      const outAt = Math.max(inDur + 0.1, dur - Math.min(0.32, dur * 0.2));
      const tl = gsap.timeline({{ paused: true }});
      tl.to("#ed-rule", {{ scaleX: 1, duration: inDur * 0.85, ease: "power4.out" }}, 0);
      tl.to("#ed-title", {{ y: "0%", duration: inDur, ease: "expo.out" }}, 0.06);
      if (document.querySelector(".ed-meta")) {{
        tl.fromTo(".ed-meta", {{ opacity: 0, y: 12 }}, {{ opacity: 1, y: 0, duration: inDur * 0.75, ease: "power3.out" }}, 0.04);
      }}
      if (document.querySelector(".ed-sub")) {{
        tl.fromTo(".ed-sub", {{ y: "110%" }}, {{ y: "0%", duration: inDur * 0.85, ease: "power3.out" }}, 0.18);
      }}
      tl.to("#ed-title", {{ scale: 1.022, transformOrigin: "{'center' if align_style == 'center' else 'left'} center", duration: Math.max(0.2, outAt - inDur), ease: "none" }}, inDur);
      if (dur >= 0.55) {{
        tl.to(".ed-stage", {{ opacity: 0, y: -12, duration: Math.max(0.16, dur - outAt), ease: "power2.in" }}, outAt);
      }}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["editorial_title_bleed"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_kinetic_brutalist_type_card(p, *, lw, lh, portrait, duration, role_font_urls=None):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    accent = p['accent_color']
    text_color = p['text_color']
    bg_color = p['bg_color']
    skew = float(p['skew_deg'])
    lines = p['lines']
    n = len(lines)
    base_sz = int((112 if portrait else 132) * (1.0 if n <= 3 else 0.78))
    backdrop_html = f'<div class="bk-backdrop" style="background:{bg_rgba};"></div>' if p['bg_opacity'] > 0.5 else ''
    tag_html = f'<div class="bk-tag" id="bk-tag">{html_lib.escape(p["tag"])}</div>' if p['tag'] else ''
    rows_html = []
    for idx, ln in enumerate(lines):
        cls = 'bk-line'
        style = f'color:{text_color};'
        if ln['invert']:
            cls += ' bk-invert'
            style = f'background:{text_color}; color:{bg_color};'
        elif ln['highlight']:
            cls += ' bk-highlight'
            style = f'background:{accent}; color:{bg_color};'
        rows_html.append(f'<div class="bk-row"><div class="{cls}" id="bk-ln-{idx}" style="{style}">{html_lib.escape(ln["text"])}</div></div>')

    sm_fps = int(p['stop_motion_fps'])
    ease_expr = f'"steps({max(4, int(round(0.28 * sm_fps)))})"' if sm_fps > 0 else '"expo.out"'

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
{_role_font_faces_css('../vendor', role_font_urls)}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: transparent !important; }}
      #card-root {{
        position: relative; width: {w}px; height: {h}px;
        background: transparent; overflow: hidden;
      }}
      .bk-backdrop {{ position: absolute; inset: 0; }}
      .bk-stack {{
        position: absolute; left: {48 if portrait else 72}px; right: {48 if portrait else 72}px;
        top: 50%; transform: translateY(-50%) skewY({skew:.2f}deg);
        display: flex; flex-direction: column; gap: {14 if portrait else 16}px;
        align-items: flex-start;
      }}
      .bk-tag {{
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
        font-size: 22px; font-weight: 700; letter-spacing: 0.2em;
        color: {accent}; padding-bottom: 6px;
        border-bottom: 2px solid {accent}; margin-bottom: 8px;
      }}
      .bk-row {{ overflow: hidden; max-width: 100%; }}
      .bk-line {{
        display: inline-block;
        font-family: "OpenEditDisplay", "OpenEditCJK", sans-serif;
        font-size: {base_sz}px; line-height: 0.98; font-weight: 900;
        letter-spacing: -0.025em;
        padding: 4px 16px 8px 16px;
        text-shadow: 0 3px 20px rgba(0, 0, 0, 0.42);
        transform-origin: left center;
      }}
      .bk-invert, .bk-highlight {{ text-shadow: none; padding: 6px 22px 10px 22px; }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="kinetic_brutalist_type" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      {backdrop_html}
      <div class="bk-stack" id="bk-stack">
        {tag_html}
        {''.join(rows_html)}
      </div>
    </div>
    <script>
      const dur = {float(duration):.4f};
      const count = {n};
      const stagger = Math.min(0.09, dur * 0.14 / Math.max(1, count));
      const inDur = Math.min(0.28, dur * 0.34);
      const outAt = Math.max(inDur + 0.12, dur - Math.min(0.2, dur * 0.18));
      const tl = gsap.timeline({{ paused: true }});
      if (document.querySelector("#bk-tag")) {{
        tl.fromTo("#bk-tag", {{ x: -40, opacity: 0 }}, {{ x: 0, opacity: 1, duration: inDur * 0.7, ease: {ease_expr} }}, 0);
      }}
      for (let i = 0; i < count; i++) {{
        const dir = i % 2 === 0 ? -90 : 90;
        tl.fromTo("#bk-ln-" + i, {{ x: dir, scale: 1.16, opacity: 0 }}, {{ x: 0, scale: 1, opacity: 1, duration: inDur, ease: {ease_expr} }}, i * stagger);
      }}
      tl.to("#bk-stack", {{ scale: 1.03, duration: Math.max(0.15, outAt - inDur), ease: "none" }}, inDur);
      if (dur >= 0.45) {{
        tl.to("#bk-stack", {{ opacity: 0, x: 36, duration: Math.max(0.12, dur - outAt), ease: "power3.in" }}, outAt);
      }}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["kinetic_brutalist_type"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_mixed_media_cutout_burst_card(p, *, lw, lh, portrait, duration, asset_urls, role_font_urls=None):
    w, h = int(lw), int(lh)
    bg_rgba = _hex_to_rgba_css(p['bg_color'], round(p['bg_opacity'] / 100.0, 3))
    paper = p['paper_color']
    ink = p['ink_color']
    accent = p['accent_color']
    items = p['items']
    n = len(items)
    clips_poly = [
        'polygon(1% 3%, 98% 0%, 100% 96%, 94% 100%, 0% 97%)',
        'polygon(0% 1%, 99% 4%, 97% 99%, 3% 97%, 1% 45%)',
        'polygon(2% 0%, 100% 2%, 98% 98%, 0% 95%)',
    ]

    if portrait:
        cw = min(760, w - 120) if n == 1 else (min(560, w - 140) if n == 2 else 460)
        ch = 500 if n == 1 else (380 if n == 2 else 300)
        y0 = 380
        gap = 42
        boxes = [(w * 0.5 - cw * 0.5 + (-28 if i % 2 == 0 else 28 if n >= 2 else 0), y0 + i * (ch + gap), cw, ch, -3.5 if i % 2 == 0 else 3.2) for i in range(n)]
    else:
        gap = 52
        cw = 680 if n == 1 else (540 if n == 2 else 450)
        ch = 480 if n <= 2 else 410
        x0 = (w - (n * cw + (n - 1) * gap)) * 0.5
        cy = h * 0.55 - ch * 0.5
        boxes = [(x0 + i * (cw + gap), cy + (-18 if i % 2 == 0 else 22), cw, ch, -3.2 if i % 2 == 0 else 2.8) for i in range(n)]

    cut_html = []
    for idx, (it, (bx, by, bw, bh, rot)) in enumerate(zip(items, boxes)):
        if it.get('video'):
            src = html_lib.escape(asset_urls[f'item_{idx}'])
            media = f'<video id="mm-vid-{idx}" src="{src}" data-start="0" data-duration="{duration}" muted playsinline preload="auto"></video>'
        elif it.get('image'):
            src = html_lib.escape(asset_urls[f'item_{idx}'])
            media = f'<img src="{src}" alt="" />'
        else:
            media = f'<div class="mm-ph" style="background:{it["accent"]};"><span>{html_lib.escape(it["label"])}</span></div>'
        cut_html.append(
            f'<div class="mm-cut" id="mm-cut-{idx}" style="left:{bx:.1f}px;top:{by:.1f}px;width:{bw:.1f}px;height:{bh:.1f}px;transform:rotate({rot}deg);">'
            f'<div class="mm-tape" style="background:{it["accent"]};"></div>'
            f'<div class="mm-sheet" style="clip-path:{clips_poly[idx % 3]};">'
            f'<div class="mm-media">{media}</div>'
            f'<div class="mm-label">{html_lib.escape(it["label"])}</div>'
            f'</div></div>'
        )

    backdrop_html = f'<div class="mm-backdrop" style="background:{bg_rgba};"></div>' if p['bg_opacity'] > 0.5 else ''
    callout_html = f'<div class="mm-callout" id="mm-callout">{html_lib.escape(p["callout"])}</div>' if p['callout'] else ''
    steps = max(6, int(round(min(0.5, duration * 0.45) * p['stop_motion_fps'])))

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
{_role_font_faces_css('../vendor', role_font_urls)}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: transparent !important; }}
      #card-root {{ position: relative; width: {w}px; height: {h}px; overflow: hidden; background: transparent; }}
      .mm-backdrop {{ position: absolute; inset: 0; }}
      .mm-dots {{
        position: absolute; inset: 0; pointer-events: none; opacity: 0.22;
        background-image: radial-gradient({accent} 1.4px, transparent 1.4px);
        background-size: 26px 26px;
      }}
      .mm-head {{
        position: absolute; left: {56 if portrait else 84}px; top: {110 if portrait else 74}px;
        z-index: 5;
      }}
      .mm-title {{
        font-family: "OpenEditDisplay", "OpenEditCJK", sans-serif;
        font-size: {68 if portrait else 78}px; font-weight: 900; color: {paper};
        background: {ink}; display: inline-block; padding: 8px 24px 12px 24px;
        letter-spacing: 0.02em; transform: rotate(-1.5deg);
      }}
      .mm-callout {{
        margin-top: 12px; display: inline-block;
        font-family: "OpenEditBrush", "OpenEditCJK", serif;
        font-size: {36 if portrait else 40}px; color: {accent};
        text-shadow: 0 2px 10px rgba(0,0,0,0.45);
      }}
      .mm-scribble {{
        position: absolute; left: {48 if portrait else 76}px; top: {195 if portrait else 160}px;
        width: {360 if portrait else 440}px; height: 28px; pointer-events: none; z-index: 6;
      }}
      .mm-cut {{ position: absolute; z-index: 3; }}
      .mm-tape {{
        position: absolute; left: 50%; top: -18px; width: 112px; height: 30px;
        transform: translateX(-50%) rotate(-4deg); opacity: 0.88; z-index: 5;
      }}
      .mm-sheet {{
        width: 100%; height: 100%; background: {paper}; padding: 14px 14px 48px 14px;
        display: flex; flex-direction: column;
        box-shadow: 10px 14px 0 rgba(0, 0, 0, 0.28);
      }}
      .mm-media {{ width: 100%; flex: 1; overflow: hidden; background: {ink}; }}
      .mm-media img, .mm-media video {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
      .mm-ph {{
        width: 100%; height: 100%; display: flex; align-items: center; justify-content: center;
        font-family: "OpenEditDisplay", "OpenEditCJK", sans-serif; font-size: 36px; font-weight: 900; color: {ink};
      }}
      .mm-label {{
        height: 36px; line-height: 36px; padding-top: 6px;
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
        font-size: 20px; font-weight: 700; color: {ink}; letter-spacing: 0.08em;
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="mixed_media_cutout_burst" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      {backdrop_html}
      <div class="mm-dots"></div>
      <div class="mm-head" id="mm-head">
        <div class="mm-title">{html_lib.escape(p['title'])}</div>
        {callout_html}
      </div>
      <svg class="mm-scribble" viewBox="0 0 440 28" fill="none">
        <path id="mm-stroke" d="M4 18 Q 110 4, 220 16 T 436 10" stroke="{accent}" stroke-width="5" stroke-linecap="round" stroke-dasharray="460" stroke-dashoffset="460"/>
      </svg>
      {''.join(cut_html)}
    </div>
    <script>
      const dur = {float(duration):.4f};
      const count = {n};
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#mm-head", {{ y: -42, opacity: 0 }}, {{ y: 0, opacity: 1, duration: Math.min(0.32, dur * 0.35), ease: "steps({steps})" }}, 0);
      tl.to("#mm-stroke", {{ strokeDashoffset: 0, duration: Math.min(0.45, dur * 0.42), ease: "power2.out" }}, 0.08);
      for (let i = 0; i < count; i++) {{
        tl.fromTo("#mm-cut-" + i, {{ scale: 0.72, y: 54, opacity: 0 }}, {{ scale: 1, y: 0, opacity: 1, duration: Math.min(0.38, dur * 0.4), ease: "steps({steps})" }}, 0.06 + i * 0.09);
      }}
      if (dur >= 0.55) {{
        tl.to("#card-root", {{ opacity: 0, duration: Math.min(0.2, dur * 0.16), ease: "power2.in" }}, Math.max(0.2, dur - Math.min(0.2, dur * 0.16)));
      }}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["mixed_media_cutout_burst"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _render_minimal_lower_third_editorial_card(p, *, lw, lh, portrait, duration, role_font_urls=None):
    w, h = int(lw), int(lh)
    fam = _font_family_for_role(p['font_role'])
    accent = p['accent_color']
    text_color = p['text_color']
    align = p['align']
    scrim_alpha = round(float(p['scrim_opacity']) / 100.0, 3)
    margin_x = 56 if portrait else 84
    bottom_y = 220 if portrait else 108
    side_css = f'left:{margin_x}px; text-align:left;' if align == 'left' else f'right:{margin_x}px; text-align:right;'
    origin_x = 'left' if align == 'left' else 'right'
    scrim_dir = 'to top' if scrim_alpha > 0.005 else ''
    scrim_html = (
        f'<div class="ml-scrim" style="background:linear-gradient({scrim_dir}, rgba(8,8,10,{scrim_alpha}) 0%, rgba(8,8,10,0) 100%);"></div>'
        if scrim_alpha > 0.005 else ''
    )
    idx_html = f'<span class="ml-idx">{html_lib.escape(p["index_label"])}</span>' if p['index_label'] else ''
    sub_html = f'<div class="ml-sub-mask"><div class="ml-sub">{html_lib.escape(p["subtitle"])}</div></div>' if p['subtitle'] else ''

    return f"""<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={w}, height={h}" />
    <script src="../vendor/gsap.min.js"></script>
    <style>
{_role_font_faces_css('../vendor', role_font_urls)}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {w}px; height: {h}px; overflow: hidden; background: transparent !important; }}
      #card-root {{ position: relative; width: {w}px; height: {h}px; overflow: hidden; background: transparent; }}
      .ml-scrim {{ position: absolute; left: 0; right: 0; bottom: 0; height: 34%; pointer-events: none; }}
      .ml-wrap {{ position: absolute; bottom: {bottom_y}px; {side_css} max-width: {int(w * 0.72)}px; }}
      .ml-rule {{
        height: 1px; width: 100%; min-width: {260 if portrait else 340}px; background: {accent};
        transform-origin: {origin_x} center; transform: scaleX(0); margin-bottom: 14px;
      }}
      .ml-title-mask {{ overflow: hidden; padding-bottom: 4px; }}
      .ml-title {{
        display: flex; align-items: baseline; gap: 16px;
        justify-content: {'flex-start' if align == 'left' else 'flex-end'};
        font-family: {fam}; font-size: {44 if portrait else 48}px; line-height: 1.15;
        font-weight: 700; color: {text_color};
        text-shadow: 0 2px 14px rgba(0, 0, 0, 0.45);
        transform: translateY(110%);
      }}
      .ml-idx {{
        font-family: "OpenEditMono", "OpenEditCJK", monospace;
        font-size: 20px; font-weight: 600; color: {accent}; letter-spacing: 0.16em;
      }}
      .ml-sub-mask {{ overflow: hidden; margin-top: 8px; }}
      .ml-sub {{
        font-family: "OpenEditCJK", sans-serif; font-size: {24 if portrait else 26}px;
        font-weight: 400; letter-spacing: 0.1em; color: {text_color}; opacity: 0.86;
        text-shadow: 0 1px 10px rgba(0, 0, 0, 0.48);
      }}
    </style>
  </head>
  <body>
    <div id="card-root" data-composition-id="minimal_lower_third_editorial" data-start="0" data-duration="{duration}" data-width="{w}" data-height="{h}">
      {scrim_html}
      <div class="ml-wrap" id="ml-wrap">
        <div class="ml-rule" id="ml-rule"></div>
        <div class="ml-title-mask"><div class="ml-title" id="ml-title">{idx_html}<span>{html_lib.escape(p['title'])}</span></div></div>
        {sub_html}
      </div>
    </div>
    <script>
      const dur = {float(duration):.4f};
      const inDur = Math.min(0.48, dur * 0.32);
      const outAt = Math.max(inDur + 0.12, dur - Math.min(0.28, dur * 0.2));
      const tl = gsap.timeline({{ paused: true }});
      tl.to("#ml-rule", {{ scaleX: 1, duration: inDur * 0.8, ease: "power4.out" }}, 0);
      tl.to("#ml-title", {{ y: "0%", duration: inDur, ease: "expo.out" }}, 0.05);
      if (document.querySelector(".ml-sub")) {{
        tl.fromTo(".ml-sub", {{ y: "110%" }}, {{ y: "0%", duration: inDur * 0.85, ease: "power3.out" }}, 0.16);
      }}
      if (dur >= 0.5) {{
        tl.to("#ml-wrap", {{ opacity: 0, y: 10, duration: Math.max(0.14, dur - outAt), ease: "power2.in" }}, outAt);
      }}
      window.__timelines = window.__timelines || {{}};
      window.__timelines["minimal_lower_third_editorial"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def _build_recipe_files(recipe, params, *, width, height, fps, duration, role_font_urls=None):
    scale, lw, lh, portrait = _logical_viewport(width, height)
    index_html = _shell_html(
        width, height, fps, duration, scale=scale, lw=lw, lh=lh, card_id=recipe, role_font_urls=role_font_urls
    )
    asset_urls, _ = _recipe_asset_map(recipe, params)
    if recipe == 'kpi_bar_chart':
        card_html = _render_kpi_bar_chart_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'kpi_counter_banner':
        card_html = _render_kpi_counter_banner_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'comparison_table':
        card_html = _render_comparison_table_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'milestone_progress':
        card_html = _render_milestone_progress_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'viewfinder_hud':
        card_html = _render_viewfinder_hud_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'polaroid_grid':
        card_html = _render_polaroid_grid_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, asset_urls=asset_urls)
    elif recipe == 'filmstrip_reel':
        card_html = _render_filmstrip_reel_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, asset_urls=asset_urls)
    elif recipe == 'text_matte_dissolve':
        card_html = _render_text_matte_dissolve_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, asset_urls=asset_urls)
    elif recipe == 'ui_flow_stage':
        card_html = _render_ui_flow_stage_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, asset_urls=asset_urls)
    elif recipe == 'kinetic_ui_title':
        card_html = _render_kinetic_ui_title_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'magic_bento_beam':
        card_html = _render_magic_bento_beam_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'spotlight_reveal':
        card_html = _render_spotlight_reveal_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'candlestick_chart':
        card_html = _render_candlestick_chart_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'editorial_collage_card':
        card_html = _render_editorial_collage_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, asset_urls=asset_urls)
    elif recipe == 'spatial_lyrics_3d':
        card_html = _render_spatial_lyrics_3d_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'chat_dialogue_stage':
        card_html = _render_chat_dialogue_stage_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration)
    elif recipe == 'editorial_title_bleed':
        card_html = _render_editorial_title_bleed_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, role_font_urls=role_font_urls)
    elif recipe == 'kinetic_brutalist_type':
        card_html = _render_kinetic_brutalist_type_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, role_font_urls=role_font_urls)
    elif recipe == 'mixed_media_cutout_burst':
        card_html = _render_mixed_media_cutout_burst_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, asset_urls=asset_urls, role_font_urls=role_font_urls)
    elif recipe == 'minimal_lower_third_editorial':
        card_html = _render_minimal_lower_third_editorial_card(params, lw=lw, lh=lh, portrait=portrait, duration=duration, role_font_urls=role_font_urls)
    else:
        raise ValueError(f'Unsupported HyperFrames recipe: {recipe}')
    if role_font_urls and 'vendor/fonts/role_' not in card_html and '<style>' in card_html:
        card_html = card_html.replace('<style>', f'<style>\n{_role_font_faces_css("../vendor", role_font_urls)}', 1)
    return {'index.html': index_html, 'compositions/card.html': card_html}


def _overlay_cache_key(
    cli_path,
    spec,
    *,
    width,
    height,
    fps,
    duration,
    render_video,
    preview_time,
    gpu,
    quality,
    generated_files,
    font_file,
    gsap_file,
    check_effective=None,
):
    cli_file = Path(cli_path)
    if not cli_file.is_file():
        return None
    resolved_cli = cli_file.resolve()
    cli_stat = resolved_cli.stat()
    asset_hashes = {}
    if font_file is not None and Path(font_file).is_file():
        asset_hashes['font'] = file_hash.sha256(font_file)
        for role, rpath in sorted(_resolve_role_font_pack(font_file).items()):
            if role == 'sans':
                continue
            try:
                rp = Path(rpath)
                if rp.is_file():
                    asset_hashes[f'role_font:{role}'] = file_hash.sha256(rp)
            except (OSError, TypeError):
                continue
    if gsap_file is not None and Path(gsap_file).is_file():
        asset_hashes['gsap'] = file_hash.sha256(gsap_file)
    for alias, fpath in sorted((spec.get('fonts') or {}).items()):
        fp = Path(fpath)
        if not fp.is_file():
            return None
        asset_hashes[f'extra_font:{alias}'] = file_hash.sha256(fp)
    if 'recipe' in spec:
        for idx, img_path in enumerate(_collect_recipe_images(spec['recipe'], spec.get('params'))):
            p_obj = Path(img_path).resolve()
            if not p_obj.is_file():
                return None
            asset_hashes[f'recipe_media:{idx}:{p_obj}'] = file_hash.sha256(p_obj)
    html_entry_name = None
    if 'html' in spec and not spec['html'].lstrip().startswith('<'):
        html_path = Path(spec['html']).resolve()
        if not html_path.is_file():
            return None
        html_entry_name = html_path.name
        asset_hashes['html_entry'] = file_hash.sha256(html_path)
        for sub_name in _PROJECT_SUBDIRS:
            sub_dir = html_path.parent / sub_name
            if sub_dir.is_dir():
                for child in sorted(sub_dir.rglob('*')):
                    if child.is_file():
                        asset_hashes[child.relative_to(html_path.parent).as_posix()] = file_hash.sha256(child)
        for sibling in sorted(html_path.parent.iterdir()):
            if (sibling.is_file()
                    and sibling.resolve() != html_path
                    and sibling.suffix.lower() in _PROJECT_ROOT_EXTS
                    and sibling.stat().st_size <= 32 * 1024 * 1024):
                asset_hashes[sibling.name] = file_hash.sha256(sibling)

    payload = {
        'schema': 1,
        'backend': 'hyperframes',
        'cli': {'path': str(resolved_cli), 'size': cli_stat.st_size, 'mtime_ns': cli_stat.st_mtime_ns},
        'width': int(width),
        'height': int(height),
        'fps': float(fps),
        'duration': float(duration),
        'preview_time': float(preview_time),
        'render_video': bool(render_video),
        'gpu': bool(gpu),
        'quality': str(quality),
        'recipe': spec.get('recipe'),
        'params': spec.get('params'),
        'variables': spec.get('variables'),
        'check': bool(spec.get('check')) if check_effective is None else bool(check_effective),
        'safe_zone': spec.get('safe_zone') if (bool(spec.get('check')) if check_effective is None else bool(check_effective)) else None,
        'generated_files': generated_files,
        'asset_hashes': asset_hashes,
    }
    if html_entry_name is not None:
        payload['html_entry_name'] = html_entry_name
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _try_restore_cache(entry_dir, out, comp_name, *, render_video, width, height, fps, duration, spec, cache_key, cache_root, quality):
    meta_path = entry_dir / 'cache-meta.json'
    if not meta_path.is_file():
        return None
    try:
        meta = core.read_json(meta_path)
    except (ValueError, OSError):
        return None
    if not isinstance(meta, dict) or meta.get('schema') != 1 or meta.get('backend') != 'hyperframes':
        return None
    if (meta.get('width') != int(width) or meta.get('height') != int(height)
            or float(meta.get('fps', -1)) != float(fps) or float(meta.get('duration', -1)) != float(duration)
            or bool(meta.get('render_video')) != bool(render_video) or meta.get('quality') != quality):
        return None
    cached_html = entry_dir / 'index.html'
    cached_png = entry_dir / 'preview_rgba.png'
    cached_mov = entry_dir / 'overlay.mov'
    if not cached_html.is_file() or not cached_png.is_file():
        return None
    if file_hash.sha256(cached_html) != meta.get('index_html_sha256') or file_hash.sha256(cached_png) != meta.get('preview_png_sha256'):
        return None
    try:
        with Image.open(cached_png) as img:
            if img.mode != 'RGBA' or img.size != (width, height):
                return None
    except OSError:
        return None
    if render_video:
        if not cached_mov.is_file() or not isinstance(meta.get('overlay_video'), dict):
            return None
        if file_hash.sha256(cached_mov) != meta['overlay_video'].get('sha256'):
            return None

    proj_dir = out / 'project'
    proj_dir.mkdir(parents=True, exist_ok=True)
    entry_out = proj_dir / 'index.html'
    shutil.copy2(cached_html, entry_out)
    preview_png = out / 'preview_rgba.png'
    shutil.copy2(cached_png, preview_png)
    overlay_video = None
    if render_video:
        mov_path = out / f'{comp_name}.mov'
        shutil.copy2(cached_mov, mov_path)
        overlay_video = dict(meta['overlay_video'])
        overlay_video['path'] = str(mov_path)

    result = {
        'status': 'passed',
        'backend': 'hyperframes',
        'comp': comp_name,
        'project': str(entry_out),
        'preview_png': str(preview_png),
        'width': width,
        'height': height,
        'fps': fps,
        'duration': duration,
        'quality': quality,
        'overlay_video': overlay_video,
        'lint': meta.get('lint'),
        'check': meta.get('check'),
        'cache': {'hit': True, 'key': cache_key, 'cache_dir': str(cache_root)},
    }
    if 'recipe' in spec:
        result['recipe'] = spec['recipe']
    return result


def _store_cache(entry_dir, entry_html, preview_png, result, *, render_video):
    entry_dir.parent.mkdir(parents=True, exist_ok=True)
    if entry_dir.is_dir():
        return
    stage = entry_dir.parent / f'.tmp-{entry_dir.name[:8]}-{secrets.token_hex(4)}'
    stage.mkdir(parents=True, exist_ok=False)
    try:
        shutil.copy2(entry_html, stage / 'index.html')
        shutil.copy2(preview_png, stage / 'preview_rgba.png')
        ov_meta = None
        if render_video and isinstance(result.get('overlay_video'), dict):
            ov_info = dict(result['overlay_video'])
            shutil.copy2(ov_info['path'], stage / 'overlay.mov')
            ov_meta = {k: v for k, v in ov_info.items() if k != 'path'}
        meta = {
            'schema': 1,
            'backend': 'hyperframes',
            'width': result['width'],
            'height': result['height'],
            'fps': result['fps'],
            'duration': result['duration'],
            'quality': result['quality'],
            'render_video': bool(render_video),
            'index_html_sha256': file_hash.sha256(entry_html),
            'preview_png_sha256': file_hash.sha256(preview_png),
            'overlay_video': ov_meta,
            'lint': result.get('lint'),
            'check': result.get('check'),
        }
        core.write_json(stage / 'cache-meta.json', meta)
        try:
            stage.replace(entry_dir)
        except OSError:
            pass
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def _stage_video_asset(src_path, dst_path, *, source_in, duration, fps, max_w, max_h):
    """Trim/loop a local video to fast-seek muted 8-bit CFR H.264 MP4 for HyperFrames live containers."""
    info = core.probe(src_path)
    if not info.get('has_video'):
        raise ValueError(f'Video file has no video stream: {src_path}')
    src_dur = float(info.get('duration') or 0.0)
    eff_in = max(0.0, float(source_in or 0.0))
    if src_dur > 0.05 and eff_in >= src_dur - 0.05:
        raise ValueError(f'Video source_in {eff_in:.2f}s exceeds video duration {src_dur:.2f}s: {src_path}')
    target_dur = round(max(0.25, float(duration) + 0.15), 4)
    fps_val = float(fps)
    fps_str = str(int(fps_val)) if abs(fps_val - round(fps_val)) < 1e-6 else f'{fps_val:.6g}'
    vf = (
        f"scale=w='min({int(max_w)},iw)':h='min({int(max_h)},ih)':"
        f"force_original_aspect_ratio=decrease:force_divisible_by=2,fps={fps_str}"
    )
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y']
    if src_dur > 0.05 and (src_dur - eff_in) < target_dur:
        cmd.extend(['-stream_loop', '-1', '-i', str(src_path)])
        if eff_in > 1e-4:
            cmd.extend(['-ss', f'{eff_in:.4f}'])
    else:
        if eff_in > 1e-4:
            cmd.extend(['-ss', f'{eff_in:.4f}'])
        cmd.extend(['-i', str(src_path)])
    cmd.extend([
        '-t', f'{target_dur:.4f}',
        '-vf', vf,
        '-an',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18', '-g', '15',
        '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
        str(dst_path),
    ])
    core.run(cmd, timeout=180)
    if not dst_path.is_file():
        raise RuntimeError(f'Failed to stage HyperFrames video asset: {dst_path}')


def _stage_extra_fonts(proj_dir, spec):
    for alias, fpath in sorted((spec.get('fonts') or {}).items()):
        dst = proj_dir / 'vendor' / 'fonts' / f'{alias}{Path(fpath).suffix.lower()}'
        if not dst.is_file():
            _link_or_copy(fpath, dst)


def _stage_role_fonts(proj_dir, font_file):
    pack = _resolve_role_font_pack(font_file)
    for role in ('serif', 'display', 'brush', 'mono'):
        cand = pack.get(role)
        if cand is None:
            continue
        try:
            cp = Path(cand)
            if not cp.is_file() or cp.suffix.lower() not in ('.ttf', '.otf', '.woff2'):
                continue
            dst = proj_dir / 'vendor' / 'fonts' / f'role_{role}{cp.suffix.lower()}'
            if not dst.is_file():
                _link_or_copy(cp, dst)
        except (OSError, TypeError):
            continue
    return _role_font_urls_from_pack(pack)


def _stage_project(proj_dir, spec, *, width, height, fps, duration, gsap_file, font_file):
    proj_dir.mkdir(parents=True, exist_ok=True)
    if 'recipe' in spec:
        recipe = spec['recipe']
        role_font_urls = _stage_role_fonts(proj_dir, font_file) if font_file is not None else {}
        files = _build_recipe_files(
            recipe, spec['params'], width=width, height=height, fps=fps, duration=duration,
            role_font_urls=role_font_urls,
        )
        for rel, content in files.items():
            target = proj_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
        _, staged_media = _recipe_asset_map(recipe, spec['params'])
        max_w = min(int(width), 1280 if recipe in ('ui_flow_stage', 'text_matte_dissolve') else 960)
        max_h = min(int(height), 720 if recipe in ('ui_flow_stage', 'text_matte_dissolve') else 540)
        for item in staged_media:
            dst = proj_dir / 'assets' / item['dst_name']
            if item['kind'] == 'video':
                _stage_video_asset(
                    item['path'], dst,
                    source_in=item['source_in'], duration=duration, fps=fps, max_w=max_w, max_h=max_h,
                )
            else:
                _link_or_copy(item['path'], dst)
        _link_or_copy(gsap_file, proj_dir / 'vendor' / 'gsap.min.js')
        _link_or_copy(font_file, proj_dir / 'vendor' / 'cjk.ttf')
        _stage_extra_fonts(proj_dir, spec)
        return proj_dir / 'index.html', files

    raw_html = spec['html']
    if raw_html.lstrip().startswith('<'):
        entry = proj_dir / 'index.html'
        entry.write_text(raw_html, encoding='utf-8')
        if gsap_file is not None:
            _link_or_copy(gsap_file, proj_dir / 'vendor' / 'gsap.min.js')
        if font_file is not None:
            _link_or_copy(font_file, proj_dir / 'vendor' / 'cjk.ttf')
        _stage_extra_fonts(proj_dir, spec)
        return entry, {'index.html': raw_html}

    src_html = Path(raw_html).resolve()
    src_root = src_html.parent
    src_html_text = src_html.read_text(encoding='utf-8', errors='replace')
    for sub_name in _PROJECT_SUBDIRS:
        sub_dir = src_root / sub_name
        if sub_dir.is_dir():
            shutil.copytree(sub_dir, proj_dir / sub_name, dirs_exist_ok=True)
    for child in src_root.iterdir():
        if (child.is_file()
                and child.resolve() != src_html
                and child.suffix.lower() in _PROJECT_ROOT_EXTS
                and child.stat().st_size <= 32 * 1024 * 1024):
            if (child.suffix.lower() in ('.html', '.htm')
                    and child.name not in src_html_text
                    and 'data-composition-id' in child.read_text(encoding='utf-8', errors='replace')):
                continue
            shutil.copy2(child, proj_dir / child.name)
    if gsap_file is not None and not (proj_dir / 'vendor' / 'gsap.min.js').is_file():
        _link_or_copy(gsap_file, proj_dir / 'vendor' / 'gsap.min.js')
    if font_file is not None and not (proj_dir / 'vendor' / 'cjk.ttf').is_file():
        _link_or_copy(font_file, proj_dir / 'vendor' / 'cjk.ttf')
    _stage_extra_fonts(proj_dir, spec)
    entry = proj_dir / 'index.html'
    shutil.copy2(src_html, entry)
    return entry, None


def _parse_json_output(stdout_text, label):
    text = (stdout_text or '').strip()
    if not text:
        return None
    for idx, ch in enumerate(text):
        if ch in '{[':
            try:
                return json.loads(text[idx:])
            except json.JSONDecodeError:
                continue
    raise RuntimeError(f'{label} produced non-JSON output: {text[-300:]}')


def _run_hf(args, *, env, timeout=180, check=True):
    result = subprocess.run(
        [str(x) for x in args],
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if check and result.returncode:
        tail = (result.stdout + '\n' + result.stderr).strip()[-2000:]
        raise RuntimeError(f'{Path(str(args[0])).name} failed: {tail}')
    return result


_CHECK_PASSES = ('lint', 'runtime', 'layout', 'motion', 'contrast', 'craft', 'audio', 'hdr')


def _resolve_check_target(proj_dir, spec):
    """Select a scoped HTML entry inside proj_dir when multi-page or matched *.motion.json sidecars apply."""
    raw_html = spec.get('html')
    if not isinstance(raw_html, str) or raw_html.lstrip().startswith('<'):
        return proj_dir, None
    src_name = Path(raw_html).name
    if not src_name or Path(src_name).name != src_name or Path(src_name).suffix.lower() not in ('.html', '.htm'):
        return proj_dir, None
    motion_files = sorted(
        p.name for p in proj_dir.iterdir()
        if p.is_file() and p.name.lower().endswith('.motion.json')
    )
    if not motion_files:
        return proj_dir, None
    expected_motion = re.sub(r'\.html?$', '.motion.json', src_name, flags=re.IGNORECASE).lower()
    has_matched_motion = any(m.lower() == expected_motion for m in motion_files)
    sibling_htmls = [
        p.name for p in proj_dir.iterdir()
        if p.is_file() and p.suffix.lower() in ('.html', '.htm') and p.name.lower() != 'index.html'
    ]
    src_parent = Path(raw_html).parent
    if src_parent.is_dir():
        sibling_htmls.extend(
            p.name for p in src_parent.iterdir()
            if p.is_file() and p.suffix.lower() in ('.html', '.htm') and p.name.lower() != src_name.lower()
        )
    # Preserve legacy single-page single-arbitrary-sidecar discovery when no ambiguity exists.
    if not has_matched_motion and len(motion_files) == 1 and not sibling_htmls:
        return proj_dir, None
    target_file = proj_dir / src_name
    temp_copy = None
    if src_name.lower() != 'index.html' and not target_file.exists():
        shutil.copy2(proj_dir / 'index.html', target_file)
        temp_copy = target_file
    return target_file, temp_copy


def _summarize_check(payload):
    """Collapse hyperframes check JSON into an actionable headless QC summary."""
    if not isinstance(payload, dict):
        return {'ok': False, 'strict': False, 'browser_skipped': False, 'entry_file': None,
                'ignored_motion_specs': [], 'errors': 0, 'warnings': 0, 'infos': 0,
                'passes': {}, 'layout_samples': 0, 'transition_samples': 0, 'findings': []}
    passes = {}
    findings = []
    ignored_motion_specs = []
    errors = warnings = infos = 0
    for name in _CHECK_PASSES:
        section = payload.get(name)
        if not isinstance(section, dict):
            continue
        err = int(section.get('errorCount', 0) or 0)
        warn = int(section.get('warningCount', 0) or 0)
        info = int(section.get('infoCount', 0) or 0)
        errors += err
        warnings += warn
        infos += info
        passes[name] = {'ok': bool(section.get('ok', True)), 'errors': err, 'warnings': warn, 'infos': info}
        for item in section.get('findings') or []:
            if isinstance(item, dict):
                if name == 'motion' and item.get('code') == 'motion_spec_ignored':
                    ignored_motion_specs.append(item.get('sourceFile') or item.get('message'))
                findings.append({
                    'pass': name,
                    'code': item.get('code'),
                    'severity': item.get('severity'),
                    'message': item.get('message'),
                    'selector': item.get('selector'),
                    'time': item.get('time'),
                })
    layout = payload.get('layout') if isinstance(payload.get('layout'), dict) else {}
    browser_skipped = bool(payload.get('browserSkipped', False))
    entry_file = payload.get('entryFile') if isinstance(payload.get('entryFile'), str) else None
    return {
        'ok': bool(payload.get('ok', False)) and not browser_skipped,
        'strict': bool(payload.get('strict', False)),
        'browser_skipped': browser_skipped,
        'entry_file': entry_file,
        'ignored_motion_specs': ignored_motion_specs,
        'errors': errors,
        'warnings': warnings,
        'infos': infos,
        'passes': passes,
        'layout_samples': len(layout.get('samples') or []),
        'transition_samples': len(layout.get('transitionSamples') or []),
        'findings': findings,
    }


def build_overlay(
    spec,
    out_dir,
    *,
    width=None,
    height=None,
    fps=None,
    render_video=True,
    preview_time=None,
    gpu=False,
    resolution='full',
    quality='best',
    draft=False,
    use_cache=True,
    cache_dir=None,
    base_dir=None,
):
    """Compile a HyperFrames data-motion recipe or offline HTML spec into RGBA PNG and ProRes 4444 .mov."""
    cli = find_cli()
    if cli is None:
        raise ValueError(
            'HyperFrames CLI not found; install into %LOCALAPPDATA%\\OpenEditTools\\hyperframes '
            'or set OPENEDIT_HYPERFRAMES_CLI'
        )
    spec = validate_overlay_spec(dict(spec), base_dir=base_dir, label='overlay')
    if 'duration' not in spec:
        raise ValueError('overlay.duration is required')
    w = int(core.number(spec.get('width', width or 1920), 'overlay.width', 64, 7680))
    h = int(core.number(spec.get('height', height or 1080), 'overlay.height', 64, 4320))
    rate = float(core.number(spec.get('fps', fps or 30), 'overlay.fps', 1, 120))
    duration = float(core.number(spec['duration'], 'overlay.duration', 0.04, 3600))
    pt = round(min(max(0.0, duration * 0.5), max(0.0, duration - 0.05)), 3) if preview_time is None else float(preview_time)
    if resolution not in ('full', 'half', 'third', 'quarter'):
        raise ValueError(f'Unsupported overlay resolution: {resolution}')
    if quality not in ('best', 'draft'):
        raise ValueError(f'Unsupported overlay quality: {quality}')
    hf_quality = 'draft' if (draft or quality == 'draft') else 'looks'
    gpu_flag = bool(spec.get('gpu', gpu))
    comp_name = spec.get('name', 'Overlay')

    gsap_file = runtime_paths.discover_hyperframes_gsap(cli)
    font_file = runtime_paths.discover_cjk_font_file(spec.get('font_path'))
    if 'recipe' in spec:
        if gsap_file is None:
            raise ValueError('Local gsap.min.js not found alongside HyperFrames; install gsap in the HyperFrames tool folder')
        if font_file is None:
            raise ValueError('No local static CJK font file found; pass font_path or set OPENEDIT_CJK_FONT_PATH')
        generated_files = _build_recipe_files(spec['recipe'], spec['params'], width=w, height=h, fps=rate, duration=duration)
    else:
        generated_files = {'index.html': spec['html']} if spec['html'].lstrip().startswith('<') else None

    cache_key = None
    cache_root = None
    entry_dir = None
    if use_cache:
        cache_key = _overlay_cache_key(
            cli, spec, width=w, height=h, fps=rate, duration=duration,
            render_video=render_video, preview_time=pt, gpu=gpu_flag, quality=hf_quality,
            generated_files=generated_files, font_file=font_file, gsap_file=gsap_file,
            check_effective=bool(spec.get('check', False)) and not draft,
        )
        if cache_key is not None:
            cache_root = effectcraft_backend.overlay_cache_dir(cache_dir)
            entry_dir = cache_root / cache_key[:2] / cache_key

    out = core.new_directory(out_dir)
    t0 = time.monotonic()
    if entry_dir is not None:
        cached = _try_restore_cache(
            entry_dir, out, comp_name, render_video=render_video,
            width=w, height=h, fps=rate, duration=duration, spec=spec,
            cache_key=cache_key, cache_root=cache_root, quality=hf_quality,
        )
        if cached is not None:
            cached['elapsed_seconds'] = round(time.monotonic() - t0, 3)
            core.write_json(out / 'overlay-report.json', cached)
            return cached

    proj_dir = out / 'project'
    entry_html, _ = _stage_project(
        proj_dir, spec, width=w, height=h, fps=rate, duration=duration,
        gsap_file=gsap_file, font_file=font_file,
    )
    cli_prefix = _cli_command(cli)
    env = _subprocess_env()

    # Always run static lint first (~0.5s).
    lint_done = _run_hf([*cli_prefix, 'lint', '--json', str(proj_dir)], env=env, timeout=60, check=False)
    lint_payload = _parse_json_output(lint_done.stdout, 'hyperframes lint')
    if lint_done.returncode != 0:
        raise RuntimeError(f'HyperFrames lint failed: {(lint_done.stdout + lint_done.stderr)[-1200:]}')

    check_summary = None
    if spec.get('check') and not draft:
        check_target, temp_check_copy = _resolve_check_target(proj_dir, spec)
        try:
            chk_cmd = [*cli_prefix, 'check', '--json', '--at-transitions']
            if spec.get('safe_zone'):
                chk_cmd.extend(['--safe-zone', str(spec['safe_zone'])])
            chk_cmd.append(str(check_target))
            chk_done = _run_hf(chk_cmd, env=env, timeout=180, check=False)
        finally:
            if temp_check_copy is not None and temp_check_copy.exists():
                temp_check_copy.unlink(missing_ok=True)
        check_summary = _summarize_check(_parse_json_output(chk_done.stdout, 'hyperframes check'))
        if chk_done.returncode != 0 or not check_summary['ok']:
            first_errors = [f for f in check_summary['findings'] if f.get('severity') == 'error'][:5]
            detail = '; '.join(f"{f['pass']}/{f.get('code')}: {f.get('message')}" for f in first_errors)
            if check_summary.get('browser_skipped'):
                skip_note = 'browser audit skipped (browserSkipped=true)'
                detail = f'{skip_note}; {detail}' if detail else skip_note
            raise RuntimeError(
                f'HyperFrames check failed ({check_summary["errors"]} errors): '
                f'{detail or (chk_done.stdout + chk_done.stderr)[-800:]}'
            )
        if spec.get('variables'):
            check_summary['variables_applied'] = False
            check_summary['variables_note'] = (
                'Upstream check has no --variables support; this gate validated the authored '
                'default-variable page, not the rendered variant.'
            )

    variables_arg = []
    if spec.get('variables'):
        vars_path = out / 'variables.json'
        core.write_json(vars_path, spec['variables'])
        variables_arg = ['--variables-file', str(vars_path)]
    preview_png = out / 'preview_rgba.png'
    overlay_video = None

    if render_video:
        mov_path = out / f'{comp_name}.mov'
        fps_str = str(int(rate)) if abs(rate - round(rate)) < 1e-6 else f'{rate:.6g}'
        cmd = [
            *cli_prefix, 'render', str(proj_dir),
            '--format', 'mov',
            '--fps', fps_str,
            '--quality', hf_quality,
            '--no-best-effort',
            '--output', str(mov_path),
            *variables_arg,
        ]
        if gpu_flag:
            cmd.append('--browser-gpu')
        _run_hf(cmd, env=env, timeout=600)
        if not mov_path.is_file():
            raise RuntimeError(f'HyperFrames ProRes 4444 render produced no output: {mov_path}')
        info = core.probe(mov_path)
        if not info.get('has_alpha'):
            raise RuntimeError(f'HyperFrames exported MOV lacks alpha channel (pix_fmt={info.get("pix_fmt")})')
        core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(mov_path), '-f', 'null', '-'], timeout=300)
        # Input seeking selects the first frame at or after the seek time. Seek between
        # the preceding frame and the desired one, including inside the final frame.
        preview_index = math.floor(pt * rate + 1e-9)
        seek = max(0.0, (preview_index - 0.5) / rate)
        core.run([
            core.tool('ffmpeg'), '-y', '-v', 'error',
            '-ss', f'{seek:.9f}', '-i', str(mov_path),
            '-frames:v', '1', '-pix_fmt', 'rgba', str(preview_png),
        ], timeout=120)
        overlay_video = {
            'path': str(mov_path),
            'sha256': file_hash.sha256(mov_path),
            'bytes': mov_path.stat().st_size,
            'pix_fmt': info.get('pix_fmt'),
            'codec': info.get('video_codec'),
            'strict_decode': 'passed',
        }
    else:
        snap_dir = out / 'snapshots'
        cmd = [
            *cli_prefix, 'snapshot', str(proj_dir),
            '--at', f'{pt:.3f}', '--no-end',
            '--output', str(snap_dir), '--json',
        ]
        if gpu_flag:
            cmd.append('--browser-gpu')
        snap_done = _run_hf(cmd, env=env, timeout=180)
        snap_payload = _parse_json_output(snap_done.stdout, 'hyperframes snapshot')
        snap_files = []
        if isinstance(snap_payload, dict):
            for key in ('files', 'snapshots', 'frames'):
                val = snap_payload.get(key)
                if isinstance(val, list) and val:
                    first = val[0]
                    p_str = first.get('path') if isinstance(first, dict) else first
                    if isinstance(p_str, str) and Path(p_str).is_file():
                        snap_files.append(Path(p_str))
                        break
        if not snap_files:
            snap_files = sorted(snap_dir.glob('frame-*.png'))
        if not snap_files:
            raise RuntimeError(f'HyperFrames snapshot produced no PNG in {snap_dir}')
        shutil.copy2(snap_files[0], preview_png)

    converted = None
    with Image.open(preview_png) as img:
        if img.size != (w, h):
            raise RuntimeError(f'HyperFrames PNG preview unexpected mode/size: {img.mode} {img.size}')
        if img.mode == 'RGB':
            converted = img.convert('RGBA')
        elif img.mode != 'RGBA':
            raise RuntimeError(f'HyperFrames PNG preview unexpected mode/size: {img.mode} {img.size}')
    if converted is not None:
        converted.save(preview_png)

    result = {
        'status': 'passed',
        'backend': 'hyperframes',
        'comp': comp_name,
        'project': str(entry_html),
        'preview_png': str(preview_png),
        'width': w,
        'height': h,
        'fps': rate,
        'duration': duration,
        'quality': hf_quality,
        'lint': lint_payload,
        'check': check_summary,
        'overlay_video': overlay_video,
    }
    if 'recipe' in spec:
        result['recipe'] = spec['recipe']

    if entry_dir is not None:
        _store_cache(entry_dir, entry_html, preview_png, result, render_video=render_video)
        result['cache'] = {'hit': False, 'stored': True, 'key': cache_key, 'cache_dir': str(cache_root)}
    elif not use_cache:
        result['cache'] = {'hit': False, 'stored': False, 'reason': 'disabled'}
    else:
        result['cache'] = {'hit': False, 'stored': False, 'reason': 'bypassed'}

    result['elapsed_seconds'] = round(time.monotonic() - t0, 3)
    core.write_json(out / 'overlay-report.json', result)
    return result


def catalog_search(*, query=None, tag=None, item_type=None, limit=40):
    """Search the official HyperFrames catalog (~448 blocks & components) via CLI."""
    cli = find_cli()
    if cli is None:
        raise ValueError(
            'HyperFrames CLI not found; install into %LOCALAPPDATA%\\OpenEditTools\\hyperframes '
            'or set OPENEDIT_HYPERFRAMES_CLI'
        )
    if item_type is not None and item_type not in ('block', 'component'):
        raise ValueError('type must be "block" or "component"')
    limit = _check_int(limit, 'limit', 1, 500, default=40)
    cmd = [*_cli_command(cli), 'catalog', '--json']
    if item_type:
        cmd.extend(['--type', item_type])
    if tag is not None:
        clean_tag = _check_text(tag, 'tag', 80, required=True)
        if clean_tag.startswith('-'):
            raise ValueError('tag must not start with "-"')
        cmd.extend(['--tag', clean_tag])
    if query is not None:
        clean_query = _check_text(query, 'query', 160, required=True)
        if clean_query.startswith('-'):
            raise ValueError('query must not start with "-"')
        cmd.extend(['--query', clean_query])

    done = _run_hf(cmd, env=_subprocess_env(), timeout=60)
    payload = _parse_json_output(done.stdout, 'hyperframes catalog')
    if isinstance(payload, list):
        all_items = payload
        total = len(all_items)
    elif isinstance(payload, dict):
        all_items = payload.get('results') or payload.get('items') or []
        total = int(payload.get('total') or len(all_items))
    else:
        raise RuntimeError('hyperframes catalog returned unexpected JSON payload')
    sliced = all_items[:limit]
    return {
        'status': 'ok',
        'total': total,
        'returned': len(sliced),
        'query': query,
        'tag': tag,
        'type': item_type,
        'items': sliced,
    }


def catalog_add(names, project_dir, *, variables=None, force=False, init_if_missing=True):
    """Install one or more official HyperFrames catalog blocks/components into a project dir."""
    cli = find_cli()
    if cli is None:
        raise ValueError(
            'HyperFrames CLI not found; install into %LOCALAPPDATA%\\OpenEditTools\\hyperframes '
            'or set OPENEDIT_HYPERFRAMES_CLI'
        )
    if isinstance(names, str):
        raw_names = [names]
    elif isinstance(names, (list, tuple)):
        raw_names = list(names)
    else:
        raise ValueError('add names must be a non-empty list of catalog block/component names or tags')
    if not raw_names:
        raise ValueError('add names must be non-empty')
    clean_names = []
    for item in raw_names:
        if not isinstance(item, str) or not _SAFE_CATALOG_TOKEN_RE.fullmatch(item.strip()):
            raise ValueError(f'Invalid catalog item name/tag: {item!r}')
        clean_names.append(item.strip())

    raw_dir = _check_text(project_dir, 'dir', 400, required=True)
    if '\0' in raw_dir:
        raise ValueError('dir must not contain NUL')
    proj = Path(os.path.expanduser(os.path.expandvars(raw_dir))).resolve()
    proj.mkdir(parents=True, exist_ok=True)

    vars_arg = None
    if variables is not None:
        if isinstance(variables, dict):
            vars_arg = json.dumps(variables, ensure_ascii=False, allow_nan=False)
        elif isinstance(variables, str):
            stripped = variables.strip()
            if not stripped or '\0' in stripped:
                raise ValueError('vars must be non-empty JSON or file path')
            cand = Path(stripped)
            if not stripped.startswith('{') and not cand.is_file():
                raise ValueError(f'vars file not found: {cand}')
            vars_arg = str(cand.resolve()) if cand.is_file() else stripped
        else:
            raise ValueError('vars must be a JSON string, file path, or object')

    cli_prefix = _cli_command(cli)
    env = _subprocess_env()
    if init_if_missing and not (proj / 'index.html').is_file():
        _run_hf([*cli_prefix, 'init', str(proj), '--skip-skills', '--non-interactive'], env=env, timeout=60)

    cmd = [*cli_prefix, 'add', '--dir', str(proj), '--no-clipboard', '--json']
    if force:
        cmd.append('--force')
    if vars_arg is not None:
        cmd.extend(['--vars', vars_arg])
    cmd.extend(clean_names)

    done = _run_hf(cmd, env=env, timeout=120)
    payload = _parse_json_output(done.stdout, 'hyperframes add')

    gsap_file = runtime_paths.discover_hyperframes_gsap(cli)
    font_file = runtime_paths.discover_cjk_font_file()
    vendor_gsap = proj / 'vendor' / 'gsap.min.js'
    vendor_font = proj / 'vendor' / 'cjk.ttf'
    if gsap_file is not None and not vendor_gsap.is_file():
        _link_or_copy(gsap_file, vendor_gsap)
    if font_file is not None and not vendor_font.is_file():
        _link_or_copy(font_file, vendor_font)

    return {
        'status': 'ok',
        'project_dir': str(proj),
        'entry_html': str(proj / 'index.html'),
        'installed': clean_names,
        'vendor_gsap': str(vendor_gsap) if vendor_gsap.is_file() else None,
        'vendor_font': str(vendor_font) if vendor_font.is_file() else None,
        'cli_output': payload,
    }
