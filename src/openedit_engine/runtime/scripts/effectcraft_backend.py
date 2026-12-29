"""Headless EffectCraft backend: .ecproj, RGBA previews, and ProRes 4444 alpha overlays."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import time

from PIL import Image

import craft_adaptation
import craft_rpc
import file_hash
import overlay_recipes
import runtime_core as core
import runtime_paths

FONT_ROLE_CANDIDATES = {
    'sans': ('Noto Sans SC', 'DengXian', 'Microsoft YaHei', 'PingFang SC', 'SimHei'),
    'serif': ('Noto Serif SC', 'STZhongsong', 'Songti SC', 'SimSun', 'Georgia'),
    'display': ('Bahnschrift', 'Arial Black', 'Impact', 'Noto Sans SC', 'Microsoft YaHei'),
    'brush': ('Long Cang', 'Zhi Mang Xing', 'STXingkai', 'KaiTi', 'Noto Serif SC'),
    'mono': ('Consolas', 'Cascadia Mono', 'JetBrains Mono', 'Menlo', 'Courier New'),
}
DEFAULT_CJK_FONTS = FONT_ROLE_CANDIDATES['sans']


def find_cli():
    """Locate effectcraft-cli executable without starting the GUI."""
    from openedit_engine.software_detection import find_craft_cli

    return find_craft_cli('effectcraft')


def _pick_font_for_role(client, role='sans', requested=None, cache=None):
    cache_key = (str(role or 'sans').lower(), requested)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    if requested:
        res = client.call_tool('list_fonts', {'query': requested})
        if isinstance(res, dict) and res.get('families'):
            picked = res['families'][0]['family']
            if cache is not None:
                cache[cache_key] = picked
            return picked
    candidates = FONT_ROLE_CANDIDATES.get(cache_key[0], DEFAULT_CJK_FONTS)
    for name in candidates:
        res = client.call_tool('list_fonts', {'query': name})
        if isinstance(res, dict) and res.get('families'):
            picked = res['families'][0]['family']
            if cache is not None:
                cache[cache_key] = picked
            return picked
    picked = requested or candidates[0]
    if cache is not None:
        cache[cache_key] = picked
    return picked


def _pick_cjk_font(client, requested=None):
    return _pick_font_for_role(client, 'sans', requested)


def overlay_cache_dir(explicit=None):
    """Return validated external directory for content-addressed EffectCraft overlay caches."""
    raw = explicit or os.environ.get('OPENEDIT_OVERLAY_CACHE_DIR')
    path = Path(raw).expanduser() if raw else Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditEngine' / 'overlay-cache'
    return runtime_paths.external_directory(path, 'Overlay cache')


def _overlay_cache_key(
    cli_path,
    compiled_spec,
    *,
    width,
    height,
    fps,
    duration,
    render_video,
    preview_time,
    gpu,
    resolution='full',
    quality='best',
):
    cli_file = Path(cli_path)
    if not cli_file.is_file() or compiled_spec.get('script'):
        return None
    resolved_cli = cli_file.resolve()
    cli_stat = resolved_cli.stat()
    footage_hashes = {}
    layers = compiled_spec.get('layers', [])
    for idx, layer in enumerate(layers):
        if isinstance(layer, dict) and layer.get('type') == 'footage' and layer.get('path'):
            fpath = Path(layer['path']).resolve()
            if not fpath.is_file():
                return None
            footage_hashes[f'{idx}:{fpath}'] = file_hash.sha256(fpath)
    payload = {
        'schema': 1,
        'cli': {'path': str(resolved_cli), 'size': cli_stat.st_size, 'mtime_ns': cli_stat.st_mtime_ns},
        'width': int(width),
        'height': int(height),
        'fps': float(fps),
        'duration': float(duration),
        'preview_time': float(preview_time),
        'render_video': bool(render_video),
        'gpu': bool(gpu),
        'resolution': str(resolution),
        'quality': str(quality),
        'motion_blur': compiled_spec.get('motion_blur'),
        'layers': layers,
        'footage_hashes': footage_hashes,
    }
    if any('motion_track' in layer for layer in layers):
        # Older compilers ignored motion_track on the same layer JSON.
        payload['motion_track_version'] = 1
    if any('parent' in layer for layer in layers):
        payload['parent_version'] = 1
    if any('focus_target' in layer for layer in layers):
        payload['focus_target_version'] = 1
    if any('vertices' in mask for layer in layers for mask in layer.get('masks', [])):
        payload['vertex_mask_version'] = 1
    if any({'opacity', 'feather', 'expansion', 'featherFalloff'}.intersection(mask)
           for layer in layers for mask in layer.get('masks', [])):
        payload['mask_edge_version'] = 1
    if any('ease' in key or 'spatial_tangents' in key for layer in layers
           for group in layer.get('keyframes', []) for key in group['keys']):
        payload['key_curve_version'] = 1
    if any('font_role' in layer for layer in layers if isinstance(layer, dict)):
        payload['font_role_version'] = 1
    if any(
        isinstance(layer, dict) and (
            layer.get('type') in ('precompose', 'comp_instance')
            or any(k in layer for k in ('visible', 'freeze_at', 'style_props', 'rotation_x', 'rotation_y', 'rotation_z', 'start_time'))
            or any(isinstance(eff, dict) and 'layer_inputs' in eff for eff in layer.get('effects', []))
        )
        for layer in layers
    ):
        payload['advanced_layers_version'] = 1
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _try_restore_overlay_cache(entry_dir, out, comp_name, *, render_video, width, height, fps, duration, spec, cache_key, cache_root, resolution='full', quality='best'):
    meta_path = entry_dir / 'cache-meta.json'
    if not meta_path.is_file():
        return None
    try:
        meta = core.read_json(meta_path)
    except (ValueError, OSError):
        return None
    if not isinstance(meta, dict) or meta.get('schema') != 1:
        return None
    if (meta.get('width') != int(width) or meta.get('height') != int(height)
            or float(meta.get('fps', -1)) != float(fps) or float(meta.get('duration', -1)) != float(duration)
            or bool(meta.get('render_video')) != bool(render_video)
            or meta.get('resolution', 'full') != resolution or meta.get('quality', 'best') != quality):
        return None
    cached_ecproj = entry_dir / 'overlay.ecproj'
    cached_png = entry_dir / 'preview_rgba.png'
    cached_mov = entry_dir / 'overlay.mov'
    if not cached_ecproj.is_file() or not cached_png.is_file():
        return None
    if file_hash.sha256(cached_ecproj) != meta.get('ecproj_sha256') or file_hash.sha256(cached_png) != meta.get('preview_png_sha256'):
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
        if (meta['overlay_video'].get('codec') != 'prores'
                or meta['overlay_video'].get('pix_fmt') != 'yuva444p12le'):
            return None
        if file_hash.sha256(cached_mov) != meta['overlay_video'].get('sha256'):
            return None

    ecproj = out / f'{comp_name}.ecproj'
    preview_png = out / 'preview_rgba.png'
    shutil.copy2(cached_ecproj, ecproj)
    shutil.copy2(cached_png, preview_png)
    overlay_video = None
    if render_video:
        mov_path = out / f'{comp_name}.mov'
        shutil.copy2(cached_mov, mov_path)
        overlay_video = dict(meta['overlay_video'])
        overlay_video['path'] = str(mov_path)

    result = {
        'status': 'passed',
        'backend': 'effectcraft',
        'comp': comp_name,
        'project': str(ecproj),
        'preview_png': str(preview_png),
        'width': width,
        'height': height,
        'fps': fps,
        'duration': duration,
        'overlay_video': overlay_video,
        'cache': {'hit': True, 'key': cache_key, 'cache_dir': str(cache_root)},
    }
    if 'recipe' in spec:
        result['recipe'] = spec['recipe']
    return result


def _store_overlay_cache(entry_dir, ecproj, preview_png, result, *, render_video):
    entry_dir.parent.mkdir(parents=True, exist_ok=True)
    if entry_dir.is_dir():
        return
    stage = entry_dir.parent / f'.tmp-{entry_dir.name[:8]}-{secrets.token_hex(4)}'
    stage.mkdir(parents=True, exist_ok=False)
    try:
        shutil.copy2(ecproj, stage / 'overlay.ecproj')
        shutil.copy2(preview_png, stage / 'preview_rgba.png')
        ov_meta = None
        if render_video and isinstance(result.get('overlay_video'), dict):
            ov_info = dict(result['overlay_video'])
            shutil.copy2(ov_info['path'], stage / 'overlay.mov')
            ov_meta = {k: v for k, v in ov_info.items() if k != 'path'}
        meta = {
            'schema': 1,
            'width': result['width'],
            'height': result['height'],
            'fps': result['fps'],
            'duration': result['duration'],
            'resolution': result.get('resolution', 'full'),
            'quality': result.get('quality', 'best'),
            'render_video': bool(render_video),
            'ecproj_sha256': file_hash.sha256(ecproj),
            'preview_png_sha256': file_hash.sha256(preview_png),
            'overlay_video': ov_meta,
        }
        core.write_json(stage / 'cache-meta.json', meta)
        try:
            stage.replace(entry_dir)
        except OSError:
            pass
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)


def _hex_to_rgb01(value, default=(1.0, 1.0, 1.0)):
    if not isinstance(value, str) or len(value) not in (7, 9) or not value.startswith('#'):
        return list(default)
    return [round(int(value[i:i + 2], 16) / 255.0, 4) for i in (1, 3, 5)]


def _map_interp(value):
    return {
        'smoothstep': 'easyEase',
        'easeIn': 'easyEaseIn',
        'easeOut': 'easyEaseOut',
        'linear': 'linear',
        'bezier': 'bezier',
        'hold': 'hold',
        'easyEase': 'easyEase',
        'easyEaseIn': 'easyEaseIn',
        'easyEaseOut': 'easyEaseOut',
    }.get(value, 'easyEase')


# Range-selector fields of declarative `text_animators[].selector` -> EffectCraft property sub-paths.
TEXT_SELECTOR_PATHS = {
    'start': 'start', 'end': 'end', 'offset': 'offset',
    'shape': 'advanced/shape', 'based_on': 'advanced/basedOn', 'randomize': 'advanced/randomize',
    'random_seed': 'advanced/randomSeed', 'ease_high': 'advanced/easeHigh', 'ease_low': 'advanced/easeLow',
    'amount': 'advanced/amount', 'smoothness': 'advanced/smoothness',
}


def _apply_text_animators(client, comp_name, layer_id, animators):
    """Add AE-style text animators (properties + one range selector each) as text/animators/#1..#n."""
    for ai, anim in enumerate(animators, start=1):
        props = anim.get('properties') or {}
        client.call_tool('execute_command', {'command': 'layer.addTextAnimator', 'params': {
            'layer': layer_id, 'properties': list(props), 'name': str(anim.get('name') or f'animator{ai}')}})
        base = f'text/animators/#{ai}'
        for pk, pv in props.items():
            client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': f'{base}/properties/{pk}', 'value': pv})
        for sk, sv in (anim.get('selector') or {}).items():
            sub = TEXT_SELECTOR_PATHS.get(sk)
            if sub is None:
                raise ValueError(f'text_animators selector field {sk!r} unsupported; use {sorted(TEXT_SELECTOR_PATHS)}')
            client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': f'{base}/selectors/#1/{sub}', 'value': sv})


def _key_curve_options(key):
    if 'spatial_tangents' in key:
        tangents = key['spatial_tangents']
        core.fields(tangents, {'in', 'out', 'break'}, 'key.spatial_tangents')
        if not {'in', 'out'}.intersection(tangents):
            raise ValueError('key.spatial_tangents requires an in or out vector')
        for side in ('in', 'out'):
            if side in tangents:
                vector = tangents[side]
                if not isinstance(vector, list) or len(vector) not in (2, 3):
                    raise ValueError(f'key.spatial_tangents.{side} requires a 2D or 3D offset')
                for value in vector:
                    core.number(value, 'spatial tangent offset', float('-inf'))
        if 'break' in tangents and type(tangents['break']) is not bool:
            raise ValueError('key.spatial_tangents.break must be boolean')
        yield 'keys.setSpatialTangents', tangents
    if 'ease' in key:
        if not isinstance(key['ease'], list) or not key['ease']:
            raise ValueError('key.ease requires an array of easing handles')
        for handle in key['ease']:
            core.fields(handle, {'side', 'dim', 'speed', 'influence'}, 'key.ease[]', ('side',))
            if handle['side'] not in ('in', 'out') or not {'speed', 'influence'}.intersection(handle):
                raise ValueError('key.ease requires an in or out side and speed or influence')
            if 'speed' in handle:
                core.number(handle['speed'], 'key.ease.speed', float('-inf'))
            if 'influence' in handle:
                core.number(handle['influence'], 'key.ease.influence', 0.1, 100)
            if 'dim' in handle and (type(handle['dim']) is not int or handle['dim'] < 0):
                raise ValueError('key.ease.dim must be a nonnegative dimension index')
            yield 'keys.setEase', handle


def _add_declarative_layer(
    client,
    comp_name,
    layer,
    width,
    height,
    default_font,
    font_cache=None,
    name_to_id=None,
    comp_name_to_id=None,
):
    del width, height
    ltype = layer.get('type', 'text')
    name = layer.get('name')
    has_freeze = 'freeze_at' in layer and layer['freeze_at'] is not None
    if ltype == 'precompose':
        if name_to_id is None or comp_name_to_id is None:
            raise ValueError('precompose layer requires active layer registry')
        src_names = layer.get('sources') or []
        src_ids = []
        for sname in src_names:
            if sname not in name_to_id:
                raise ValueError(f'precompose source layer not found: {sname!r}')
            src_ids.append(name_to_id[sname])
        pre_res = client.call_tool('execute_command', {
            'command': 'layer.precompose',
            'params': {'layers': src_ids, 'name': str(name or 'Precomp'), 'mode': 'move', 'open': False},
        })
        layer_id = pre_res['layer']
        if name:
            comp_name_to_id[name] = pre_res['comp']
        for sname in src_names:
            name_to_id.pop(sname, None)
    elif ltype == 'comp_instance':
        if comp_name_to_id is None:
            raise ValueError('comp_instance layer requires active comp registry')
        sc = layer.get('source_comp')
        if sc not in comp_name_to_id:
            raise ValueError(f'comp_instance source_comp not found: {sc!r}')
        add_params = {'item': comp_name_to_id[sc]}
        timing_keys = ('time', 'anchor') if has_freeze else ('time', 'in', 'out', 'duration', 'anchor')
        for fk in timing_keys:
            if fk in layer and layer[fk] is not None:
                add_params[fk] = layer[fk]
        if 'position' in layer and not layer.get('three_d'):
            add_params['position'] = layer['position']
        add_res = client.call_tool('execute_command', {'command': 'layer.addItem', 'params': add_params})
        layer_id = add_res['layer']
        if name:
            client.call_tool('execute_command', {'command': 'layer.rename', 'params': {'layer': layer_id, 'name': str(name)}})
    elif ltype == 'solid':
        params = {'color': layer.get('color', '#111827')}
        if name:
            params['name'] = name
        res = client.call_tool('execute_command', {'command': 'layer.newSolid', 'params': params})
        layer_id = res['layer']
        if 'width_pct' in layer or 'height_pct' in layer:
            sx = float(layer.get('width_pct', 100.0))
            sy = float(layer.get('height_pct', 100.0))
            client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/scale', 'value': [sx, sy]})
        elif 'scale' in layer and isinstance(layer['scale'], list):
            client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/scale', 'value': layer['scale']})
    elif ltype in ('null', 'adjustment'):
        params = {'name': name} if name else {}
        command = 'layer.newNull' if ltype == 'null' else 'layer.newAdjustment'
        layer_id = client.call_tool('execute_command', {'command': command, 'params': params})['layer']
    elif ltype == 'shape':
        shape_keys = (
            'kind', 'name', 'size', 'fill', 'fillType', 'fillBlend', 'fillOpacity',
            'stroke', 'strokeType', 'strokeBlend', 'strokeOpacity', 'strokeWidth', 'position',
        )
        shape_params = {k: layer[k] for k in shape_keys if k in layer}
        if layer.get('path_vertices'):
            # Free-drawn open/closed path (comp space): empty shape layer + shape.newPath carrying the stroke.
            shape_params = {'kind': 'none', **({'name': name} if name else {})}
        if 'size' in shape_params and 'kind' not in shape_params:
            shape_params['kind'] = 'rounded'
        res = client.call_tool('execute_command', {'command': 'layer.newShape', 'params': shape_params})
        layer_id = res['layer']
        if layer.get('path_vertices'):
            path_params = {'layer': layer_id, 'vertices': layer['path_vertices'], 'closed': bool(layer.get('path_closed', False)),
                           'fill': layer.get('path_fill', False), 'space': 'comp'}
            for pk in ('stroke', 'strokeWidth', 'strokeOpacity'):
                if pk in layer:
                    path_params[pk] = layer[pk]
            client.call_tool('execute_command', {'command': 'shape.newPath', 'params': path_params})
        if layer.get('trim'):
            # Trim Paths operator -> animate contents/trim/start|end|offset (0..100) for line-draw reveals.
            client.call_tool('execute_command', {'command': 'layer.addShapeItem', 'params': {'layer': layer_id, 'kind': 'trim'}})
    elif ltype == 'camera':
        cam_params = {'name': name or 'Camera'}
        if 'camera_type' in layer:
            cam_params['type'] = str(layer['camera_type'])
        elif 'kind' in layer:
            cam_params['type'] = str(layer['kind'])
        for ck in (
            'preset', 'zoom', 'focalLength', 'angleOfView', 'dof',
            'focusDistance', 'aperture', 'fStop', 'blurLevel', 'lockToZoom',
            'position', 'poi',
        ):
            if ck in layer:
                cam_params[ck] = layer[ck]
        res = client.call_tool('execute_command', {'command': 'layer.newCamera', 'params': cam_params})
        layer_id = res['layer']
    elif ltype == 'footage':
        res = client.call_tool('execute_command', {
            'command': 'file.import',
            'params': {'paths': [str(Path(layer['path']).resolve())]},
        })
        if isinstance(res, dict) and res.get('errors'):
            raise RuntimeError(f'EffectCraft file.import failed: {res["errors"]}')
        items = res.get('items') if isinstance(res, dict) else None
        item_id = items[0] if isinstance(items, list) and items else (res.get('item') or res.get('id') if isinstance(res, dict) else None)
        if item_id is None:
            raise RuntimeError(f'EffectCraft file.import returned no item id: {res}')
        add_params = {'item': item_id}
        timing_keys = ('time', 'anchor') if has_freeze else ('time', 'in', 'out', 'duration', 'anchor')
        for fk in timing_keys:
            if fk in layer and layer[fk] is not None:
                add_params[fk] = layer[fk]
        if 'position' in layer and not layer.get('three_d'):
            add_params['position'] = layer['position']
        add_res = client.call_tool('execute_command', {'command': 'layer.addItem', 'params': add_params})
        layer_id = add_res['layer']
        if name:
            client.call_tool('execute_command', {'command': 'layer.rename', 'params': {'layer': layer_id, 'name': str(name)}})
    elif ltype == 'text':
        text_val = layer.get('text', 'Title')
        if layer.get('font') or layer.get('font_role'):
            font_family = _pick_font_for_role(
                client, layer.get('font_role') or 'sans', layer.get('font'), cache=font_cache
            )
        else:
            font_family = default_font
        size = float(layer.get('size', 68))
        fill = layer.get('color', '#FFFFFF')
        stroke_color = layer.get('stroke_color', '#0A0A0C')
        stroke_width = float(layer.get('stroke_width', 3 if layer.get('stroke', True) else 0))
        apply_stroke = bool(layer.get('stroke', stroke_width > 0) and stroke_width > 0)
        apply_fill = bool(layer['apply_fill']) if 'apply_fill' in layer else (float(layer.get('fillOpacity', 100.0)) > 0.0)
        text_params = {
            'text': text_val,
            'font': font_family,
            'size': size,
            'fill': fill[:7] if isinstance(fill, str) else '#FFFFFF',
            'stroke': stroke_color[:7] if isinstance(stroke_color, str) else '#0A0A0C',
            'applyFill': apply_fill,
            'applyStroke': apply_stroke,
            'strokeWidth': stroke_width,
            'strokeOverFill': bool(layer.get('stroke_over_fill', False)),
        }
        if name:
            text_params['name'] = name
        if layer.get('font_style') or layer.get('style'):
            text_params['style'] = str(layer.get('font_style') or layer['style'])
        if 'justify' in layer or 'align' in layer:
            text_params['justify'] = str(layer.get('justify') or layer['align'])
        if 'position' in layer:
            text_params['position'] = layer['position']
        if 'box' in layer:
            text_params['box'] = layer['box']
        if 'tracking' in layer:
            text_params['tracking'] = float(layer['tracking'])
        res = client.call_tool('execute_command', {'command': 'layer.newText', 'params': text_params})
        layer_id = res['layer']

        for span in layer.get('highlights', []):
            set_params = {
                'layer': layer_id,
                'range': [int(span['start']), int(span['end'])],
                'fill': str(span['color'])[:7],
            }
            if 'size' in span:
                set_params['size'] = float(span['size'])
            if 'stroke' in span:
                set_params['stroke'] = str(span['stroke'])[:7]
            client.call_tool('execute_command', {'command': 'layer.setText', 'params': set_params})

        if layer.get('text_animators'):
            # Declared animators come first so they are text/animators/#1..#n for keyframe paths.
            _apply_text_animators(client, comp_name, layer_id, layer['text_animators'])
        if layer.get('text_preset'):
            client.call_tool('execute_command', {
                'command': 'layer.applyTextPreset',
                'params': {'layer': layer_id, 'preset': str(layer['text_preset'])},
            })
    else:
        raise ValueError(f'Unsupported EffectCraft declarative layer type: {ltype}')

    # Enable 3D / motion-blur switches before 3D transforms and Time Remap before timeRemap keys.
    if ltype != 'camera':
        if 'three_d' in layer:
            client.call_tool('execute_command', {
                'command': 'layer.setSwitch',
                'params': {'layers': [layer_id], 'switch': 'threeD', 'value': bool(layer['three_d'])},
            })
        if 'motion_blur' in layer:
            client.call_tool('execute_command', {
                'command': 'layer.setSwitch',
                'params': {'layers': [layer_id], 'switch': 'motionBlur', 'value': bool(layer['motion_blur'])},
            })

    if 'anchor' in layer and ltype not in ('camera', 'footage'):
        client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/anchor', 'value': layer['anchor']})
    if 'position' in layer and ltype != 'camera':
        if ltype not in ('shape', 'text', 'footage') or layer.get('three_d'):
            client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/position', 'value': layer['position']})
    if 'scale' in layer and ltype not in ('solid', 'camera'):
        client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/scale', 'value': layer['scale']})
    if 'opacity' in layer and ltype != 'camera':
        client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/opacity', 'value': float(layer['opacity'])})
    if 'rotation' in layer and ltype != 'camera':
        client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': 'transform/rotation', 'value': float(layer['rotation'])})
    if ltype != 'camera':
        for rk, rpath in (
            ('rotation_x', 'transform/rotationX'),
            ('rotation_y', 'transform/rotationY'),
            ('rotation_z', 'transform/rotation'),
        ):
            if rk in layer:
                client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': rpath, 'value': float(layer[rk])})
    if layer.get('blend_mode') and ltype != 'camera':
        client.call_tool('execute_command', {'command': 'layer.setBlendMode', 'params': {'layers': [layer_id], 'mode': str(layer['blend_mode'])}})

    for st in layer.get('styles', []):
        client.call_tool('execute_command', {'command': f'layer.style.{st}', 'params': {'layers': [layer_id]}})
    for sp_path, sp_val in layer.get('style_props', {}).items():
        if not isinstance(sp_path, str) or not sp_path.startswith('layerStyles/'):
            raise ValueError(f'Unsupported style_props path: {sp_path!r}')
        client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': sp_path, 'value': sp_val})

    for pid in layer.get('builtin_presets', []):
        client.call_tool('execute_command', {'command': 'anim.applyBuiltinPreset', 'params': {'preset': str(pid), 'layers': [layer_id]}})

    for m in layer.get('masks', []):
        mask_params = {'layer': layer_id}
        command = 'mask.new' if 'vertices' in m else 'layer.addMask'
        fields = (('vertices', 'inTangents', 'outTangents', 'closed', 'mode') if command == 'mask.new'
                  else ('shape', 'rect', 'roundness', 'mode'))
        for mk in fields:
            if mk in m:
                mask_params[mk] = m[mk]
        m_res = client.call_tool('execute_command', {'command': command, 'params': mask_params})
        if {'inverted', 'feather', 'opacity', 'expansion', 'featherFalloff'}.isdisjoint(m):
            continue
        target = {'layer': layer_id, 'mask': m_res['mask']}
        if 'inverted' in m:
            client.call_tool('execute_command', {'command': 'layer.setMask', 'params': {
                **target, 'inverted': bool(m['inverted']),
            }})
        for field in ('feather', 'opacity', 'expansion'):
            if field in m:
                client.call_tool('execute_command', {'command': 'layer.mask.set', 'params': {
                    **target, 'field': field, 'value': m[field],
                }})
        if 'featherFalloff' in m:
            client.call_tool('execute_command', {'command': 'layer.mask.featherFalloff', 'params': {
                **target, 'mode': m['featherFalloff'],
            }})

    # Effects must be attached BEFORE keyframes or expressions referencing effects/#N/... are added.
    for eff in layer.get('effects', []):
        eff_name = eff if isinstance(eff, str) else eff['name']
        eff_vals = None if isinstance(eff, str) else (dict(eff['values']) if eff.get('values') else {})
        if isinstance(eff, dict) and eff.get('layer_inputs'):
            if name_to_id is None:
                raise ValueError('effect layer_inputs requires active layer registry')
            for param_id, ref_name in eff['layer_inputs'].items():
                if ref_name not in name_to_id:
                    raise ValueError(f'effect layer_inputs.{param_id} references unknown layer: {ref_name!r}')
                eff_vals[param_id] = name_to_id[ref_name]
        args = {'comp': comp_name, 'layer': layer_id, 'effect': eff_name}
        if eff_vals:
            args['values'] = eff_vals
        client.call_tool('add_effect', args)

    if has_freeze:
        client.call_tool('execute_command', {'command': 'time.set', 'params': {'time': float(layer['freeze_at'])}})
        client.call_tool('execute_command', {'command': 'layer.freezeFrame', 'params': {'layers': [layer_id]}})
        client.call_tool('execute_command', {'command': 'time.set', 'params': {'time': 0.0}})

    if (ltype not in ('footage', 'comp_instance') or has_freeze) and any(k in layer for k in ('in', 'out', 'start_time')):
        t_params = {'layers': [layer_id]}
        if 'start_time' in layer and layer['start_time'] is not None:
            t_params['start'] = float(layer['start_time'])
        if 'in' in layer and layer['in'] is not None:
            t_params['in'] = float(layer['in'])
        if 'out' in layer and layer['out'] is not None:
            t_params['out'] = float(layer['out'])
        if len(t_params) > 1:
            client.call_tool('execute_command', {'command': 'layer.timing', 'params': t_params})

    keyframes = layer.get('keyframes', [])
    wants_time_remap = bool(layer.get('time_remap')) or any(
        isinstance(k, dict) and k.get('path') in ('timeRemap', 'time_remap') for k in keyframes
    )
    if wants_time_remap:
        client.call_tool('execute_command', {
            'command': 'layer.enableTimeRemap',
            'params': {'layers': [layer_id], 'value': True},
        })

    for kf_group in keyframes:
        prop_path = kf_group['path']
        if prop_path == 'time_remap':
            prop_path = 'timeRemap'
        elif prop_path != 'timeRemap' and not prop_path.startswith(('transform/', 'effects/', 'masks/', 'text/', 'cameraOptions/', '@')):
            prop_path = {
                'position': 'transform/position',
                'scale': 'transform/scale',
                'opacity': 'transform/opacity',
                'rotation': 'transform/rotation',
                'anchor': 'transform/anchor',
                'zoom': 'cameraOptions/zoom',
            }.get(prop_path, prop_path)
        property_info = client.call_tool('add_keyframe', {
            'comp': comp_name,
            'layer': layer_id,
            'path': prop_path,
            'keys': [{k: v for k, v in key.items() if k not in ('ease', 'spatial_tangents')} for key in kf_group['keys']],
            'interpolation': _map_interp(kf_group.get('interpolation', 'easyEase')),
        })
        dimensions = None
        for key in kf_group['keys']:
            for command, options in _key_curve_options(key):
                if 'dim' in options:
                    if dimensions is None:
                        target = {'layer': layer_id, 'prop': property_info['uid'], 'time': key['time']}
                        info = client.call_tool('execute_command', {'command': 'keys.info', 'params': {'keys': [target]}})
                        if not info:
                            raise ValueError(f'No easing dimensions for {prop_path} at {key["time"]}')
                        dimensions = info[0]['dims']
                    if options['dim'] >= dimensions:
                        raise ValueError(f'{prop_path} has {dimensions} easing dimensions; got dim={options["dim"]}')
                client.call_tool('execute_command', {'command': command, 'params': {
                    'layer': layer_id, 'path': prop_path, 'time': key['time'], **options,
                }})

    for prop_path, expr in layer.get('expressions', {}).items():
        client.call_tool('set_property', {'comp': comp_name, 'layer': layer_id, 'path': prop_path, 'expression': expr})
    if 'visible' in layer and ltype != 'camera':
        client.call_tool('execute_command', {
            'command': 'layer.setSwitch',
            'params': {'layers': [layer_id], 'switch': 'video', 'value': bool(layer['visible'])},
        })
    return layer_id


def _compile_layers(client, comp_name, layers, width, height, font, duration, fps):
    parents = core.effectcraft_parents(layers)
    focus_targets = core.effectcraft_focus_targets(layers)
    mattes = core.effectcraft_track_mattes(layers)
    tracks = core.effectcraft_motion_tracks(layers, duration, fps)
    refs = core.effectcraft_layer_refs(
        layers, parents=parents, focus_targets=focus_targets, mattes=mattes, tracks=tracks,
    )
    consumed_by = refs['consumed_by']
    font_cache = {('sans', None): font}
    name_to_id = {}
    comp_name_to_id = {}
    layer_ids = [None] * len(layers)
    applied_parents = set()
    applied_focus = set()
    applied_mattes = set()

    def _apply_links(member_filter=None):
        for child, parent, compensate in parents:
            if (child, parent) in applied_parents:
                continue
            if member_filter is not None and not (child in member_filter and parent in member_filter):
                continue
            client.call_tool('execute_command', {'command': 'layer.setParent', 'params': {
                'layers': [layer_ids[child]], 'parent': layer_ids[parent], 'compensate': compensate,
            }})
            applied_parents.add((child, parent))
        for camera, target in focus_targets:
            if (camera, target) in applied_focus:
                continue
            if member_filter is not None and not (camera in member_filter and target in member_filter):
                continue
            client.call_tool('execute_command', {'command': 'camera.linkFocusToLayer', 'params': {
                'camera': layer_ids[camera], 'layer': layer_ids[target],
            }})
            applied_focus.add((camera, target))
        for target, matte, kind in mattes:
            if (target, matte) in applied_mattes:
                continue
            if member_filter is not None and not (target in member_filter and matte in member_filter):
                continue
            client.call_tool('execute_command', {
                'command': 'layer.setTrackMatte',
                'params': {'layer': layer_ids[target], 'matte': layer_ids[matte], 'kind': kind},
            })
            applied_mattes.add((target, matte))

    for idx, layer in enumerate(layers):
        if layer.get('type') == 'precompose':
            group_members = {i for i, owner in consumed_by.items() if owner == idx}
            _apply_links(group_members)

        lid = _add_declarative_layer(
            client, comp_name, layer, width, height, font,
            font_cache=font_cache, name_to_id=name_to_id, comp_name_to_id=comp_name_to_id,
        )
        layer_ids[idx] = lid
        lname = layer.get('name')
        if isinstance(lname, str) and lname.strip():
            name_to_id[lname] = lid

    _apply_links(None)
    for target, source, point, first, last, direction in tracks:
        def command(name, **params):
            return client.call_tool('execute_command', {'command': name, 'params': {'layer': layer_ids[source], **params}})

        tracker = command('track.new', kind='transform', position=True, target=layer_ids[target])['tracker']
        seed_frame = first if direction == 'forward' else last
        command('track.setPoint', tracker=tracker, point=1, time=seed_frame / fps, **point)
        result = command('track.analyze', tracker=tracker, direction=direction, start=first / fps,
                         end=last / fps, wait=True)
        if result['running'] or result['frames'] != last - first:
            raise ValueError(f'Motion tracking did not cover frames {first}..{last}: {result}')
        command('track.apply', tracker=tracker, dimensions='xy')
        prop = client.call_tool('get_property', {'comp': comp_name, 'layer': layer_ids[target], 'path': 'transform/position'})
        times = {round(k['compTime'] * fps) for k in prop.get('keys', [])}
        if not all(frame in times for frame in range(first, last + 1)):
            raise ValueError(f'Missing tracked position keys on layer {layer_ids[target]} in frames {first}..{last}')


def _run_jsx_script(cli, script_code, *, in_project=None, out_project, timeout=180):
    target = Path(out_project).resolve()
    with tempfile.TemporaryDirectory(prefix='openedit-ec-script-') as tmp:
        jsx = Path(tmp) / 'script.jsx'
        jsx.write_text(script_code, encoding='utf-8')
        staged = Path(tmp) / 'out.ecproj'
        cmd = [cli]
        if in_project is not None:
            cmd.extend(['--project', str(Path(in_project).resolve())])
        else:
            cmd.append('--empty')
        cmd.extend(['--save-as', str(staged), '--json', 'script', str(jsx)])
        proc = subprocess.run(
            [str(x) for x in cmd],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        payload = None
        if proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
            except ValueError:
                payload = None
        if proc.returncode != 0 or not isinstance(payload, dict) or not payload.get('ok'):
            detail = payload if payload is not None else (proc.stderr or proc.stdout).strip()
            raise RuntimeError(f'EffectCraft script failed: {detail}')
        if not staged.is_file():
            raise RuntimeError(f'EffectCraft script did not save output project: {payload}')
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.ecproj', delete=False) as slot:
            pending = Path(slot.name)
        try:
            shutil.copyfile(staged, pending)
            os.replace(pending, target)
        finally:
            pending.unlink(missing_ok=True)
        return payload


def _preview_point(frame, time, duration, rate):
    if frame is not None:
        if time is not None:
            raise ValueError('overlay.preview_frame and preview_time are mutually exclusive')
        if frame / rate >= duration:
            raise ValueError('overlay.preview_frame must be within the overlay, starting at frame 0')
        return frame / rate
    if time is None:
        return duration * 0.5
    time = core.number(time, 'preview_time', 0, duration)
    if time >= duration:
        raise ValueError('preview_time must be before the end of the overlay')
    return time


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
    """Compile or reopen an EffectCraft composition and deliver its project, PNG and optional alpha MOV."""
    cli = find_cli()
    source = core.resolve_effectcraft_project(spec, base_dir or Path.cwd())
    if 'recipe' in spec:
        if 'script' in spec or ('layers' in spec and (not isinstance(spec['layers'], list) or not spec['layers'])):
            raise ValueError('overlay cannot mix recipe with layers or script')
    if 'layers' in spec and not isinstance(spec['layers'], list):
        raise ValueError('overlay.layers must be an array')
    if spec.get('script') and any('focus_target' in layer for layer in spec.get('layers', [])):
        raise ValueError('overlay.layers focus_target cannot be combined with script')
    if spec.get('script') and any('parent' in layer for layer in spec.get('layers', [])):
        raise ValueError('overlay.layers parent cannot be combined with script')
    for i, layer in enumerate(spec.get('layers', [])):
        core.validate_effectcraft_masks(layer, f'overlay.layers[{i}]')
    if spec.get('script') and any('track_matte' in layer for layer in spec.get('layers', [])):
        raise ValueError('overlay.layers track_matte cannot be combined with script')
    if spec.get('script') and any('motion_track' in layer for layer in spec.get('layers', [])):
        raise ValueError('overlay.layers motion_track cannot be combined with script')
    if spec.get('script') and any(
        layer.get('type') in ('precompose', 'comp_instance')
        or any(isinstance(eff, dict) and 'layer_inputs' in eff for eff in layer.get('effects', []))
        for layer in spec.get('layers', [])
    ):
        raise ValueError('overlay.layers precompose/layer_inputs cannot be combined with script')
    if draft:
        if resolution == 'full':
            resolution = 'half'
        if quality == 'best':
            quality = 'draft'
    if resolution not in ('full', 'half', 'third', 'quarter'):
        raise ValueError(f'Unsupported overlay resolution: {resolution}')
    if quality not in ('best', 'draft'):
        raise ValueError(f'Unsupported overlay quality: {quality}')
    gpu_flag = bool(spec.get('gpu', gpu))
    preview_frame = spec.get('preview_frame')
    source_receipt = {}
    cache_key = None
    cache_root = None
    entry_dir = None
    t0 = time.monotonic()
    with ExitStack() as stack:
        if source:
            selector = spec.get('comp')
            client = stack.enter_context(craft_rpc.CraftMcpClient([cli, '--project', source, 'mcp']))
            comp_info = client.call_tool('get_comp', {} if selector is None else {'comp': selector})
            comp_name = comp_info['name']
            comp_ref = comp_info['id']
            w, h, rate = comp_info['width'], comp_info['height'], comp_info['frameRate']
            source_duration = comp_info['duration']
            duration = core.number(spec.get('duration', source_duration), 'overlay.duration', 0.000001)
            if duration > source_duration + 0.000001:
                raise ValueError('overlay.duration exceeds the source composition duration')
            duration = min(duration, source_duration)
            pt = _preview_point(preview_frame, preview_time, duration, rate)
            # A user's comp name can contain path separators. The editable copy names are fixed.
            output_name = 'overlay'
            source_receipt = {
                'source_project': source, 'source_project_sha256': file_hash.sha256(source),
                'source_duration': source_duration, 'comp_id': comp_ref, 'preview_time': pt,
            }
            if preview_frame is not None:
                source_receipt['preview_frame'] = preview_frame
        else:
            w = int(spec.get('width', width or 1920))
            h = int(spec.get('height', height or 1080))
            rate = float(spec.get('fps', fps or 30))
            if 'recipe' in spec:
                if 'script' in spec:
                    raise ValueError('overlay cannot mix recipe with layers or script')
                has_layers = 'layers' in spec
                provided_layers = spec['layers'] if has_layers else None
                if has_layers and (not isinstance(provided_layers, list) or not provided_layers):
                    raise ValueError('overlay cannot mix recipe with layers or script')
                spec_for_expand = dict(spec)
                spec_for_expand.pop('layers', None)
                if isinstance(spec.get('params'), dict):
                    spec_for_expand['params'] = dict(spec['params'])
                if base_dir is not None:
                    overlay_recipes.resolve_recipe_media_paths(
                        spec_for_expand,
                        lambda raw, key: core.local_media_path(raw, base_dir, f'overlay.params.{key}'),
                    )
                compiled_spec = overlay_recipes.expand_recipe(spec_for_expand, width=w, height=h, fps=rate)
                if has_layers and provided_layers != compiled_spec['layers']:
                    raise ValueError('overlay cannot mix recipe with layers or script')
            else:
                compiled_spec = spec
            if base_dir is not None and 'layers' in compiled_spec and not compiled_spec.get('script'):
                layers = [
                    {**layer, 'path': core.local_media_path(layer['path'], base_dir, f'overlay.layers[{index}].path')}
                    if layer.get('type') == 'footage' and 'path' in layer else layer
                    for index, layer in enumerate(compiled_spec['layers'])
                ]
                compiled_spec = {**compiled_spec, 'layers': layers}
            comp_name = output_name = compiled_spec.get('name', 'Overlay')
            duration = float(compiled_spec['duration'])
            pt = round(duration * 0.5, 3) if preview_time is None else float(preview_time)
            if use_cache:
                cache_key = _overlay_cache_key(
                    cli, compiled_spec, width=w, height=h, fps=rate, duration=duration,
                    render_video=render_video, preview_time=pt, gpu=gpu_flag,
                    resolution=resolution, quality=quality,
                )
                if cache_key is not None:
                    cache_root = overlay_cache_dir(cache_dir)
                    entry_dir = cache_root / cache_key[:2] / cache_key

        out = core.new_directory(out_dir)
        if entry_dir is not None:
            cached = _try_restore_overlay_cache(
                entry_dir, out, comp_name, render_video=render_video,
                width=w, height=h, fps=rate, duration=duration, spec=spec,
                cache_key=cache_key, cache_root=cache_root,
                resolution=resolution, quality=quality,
            )
            if cached is not None:
                cached['resolution'] = resolution
                cached['quality'] = quality
                cached['elapsed_seconds'] = round(time.monotonic() - t0, 3)
                core.write_json(out / 'overlay-report.json', cached)
                return cached

        ecproj = out / f'{output_name}.ecproj'
        preview_png = out / 'preview_rgba.png'
        if not source:
            if compiled_spec.get('script'):
                _run_jsx_script(cli, compiled_spec['script'], out_project=ecproj)
                client = stack.enter_context(craft_rpc.CraftMcpClient([cli, '--project', str(ecproj), 'mcp']))
                state = client.call_tool('get_state')
                actual = client.call_tool('get_comp')
                comp_name = state.get('activeComp') or actual['name']
                if ((actual['width'], actual['height']) != (w, h)
                        or abs(actual['frameRate'] - rate) > 0.001
                        or abs(actual['duration'] - duration) * rate > 0.5):
                    raise ValueError(f'JSX composition does not match planned {w}x{h} @ {rate} fps, {duration}s')
            else:
                client = stack.enter_context(craft_rpc.CraftMcpClient([cli, 'mcp']))
                default_font = _pick_cjk_font(client)
                client.call_tool('execute_command', {
                    'command': 'comp.new',
                    'params': {'name': comp_name, 'width': w, 'height': h, 'frameRate': rate, 'duration': duration},
                })
                if 'motion_blur' in compiled_spec:
                    client.call_tool('execute_command', {
                        'command': 'comp.setSwitch',
                        'params': {'switch': 'motionBlur', 'value': bool(compiled_spec['motion_blur'])},
                    })
                _compile_layers(client, comp_name, compiled_spec.get('layers', []), w, h, default_font, duration, rate)
            comp_ref = comp_name
        client.call_tool('save_project', {'path': str(ecproj)})
        if preview_frame is None:
            client.call_tool('render_frame', {
                'comp': comp_ref,
                'time': pt,
                'max_side': 0,
                'transparent': True,
                'inline': False,
                'path': str(preview_png),
            })

    if preview_frame is not None:
        core.run([cli, '--project', str(ecproj), 'render-frame', '--comp', str(comp_ref),
                  '--frame', str(preview_frame), '--max-side', '0', '--transparent', '--out', str(preview_png)])

    if not ecproj.is_file() or not preview_png.is_file():
        raise RuntimeError('EffectCraft failed to produce .ecproj or transparent PNG')

    with Image.open(preview_png) as img:
        if img.mode not in ('RGBA', 'RGB') or img.size != (w, h):
            raise RuntimeError(f'EffectCraft PNG preview unexpected mode/size: {img.mode} {img.size}')
        if img.mode == 'RGB':
            # EffectCraft trims redundant all-255 alpha byte on full-frame opaque transitions; normalize to RGBA.
            img.convert('RGBA').save(preview_png)

    result = {
        'status': 'passed',
        'backend': 'effectcraft',
        'comp': comp_name,
        'project': str(ecproj),
        'preview_png': str(preview_png),
        'width': w,
        'height': h,
        'fps': rate,
        'duration': duration,
        'resolution': resolution,
        'quality': quality,
        'overlay_video': None,
        **source_receipt,
    }
    if 'recipe' in spec:
        result['recipe'] = spec['recipe']

    if render_video:
        mov_stem = output_name if source else comp_name
        mov_path = out / f'{mov_stem}.mov'
        cmd = [cli]
        if gpu_flag:
            cmd.append('--gpu')
        cmd.extend([
            '--project', str(ecproj),
            'render', '--comp', str(comp_ref),
            '--out', str(mov_path),
            '--format', 'prores', '--prores', '4444',
            '--channels', 'rgba', '--audio', 'off',
            '--resolution', resolution, '--quality', quality,
        ])
        if source and duration < source_duration:
            cmd.extend(['--start', '0', '--end', str(duration)])
        core.run(cmd, timeout=600)
        if not mov_path.is_file():
            raise RuntimeError(f'EffectCraft ProRes 4444 render produced no output: {mov_path}')
        info = core.probe(mov_path)
        if not info.get('has_alpha'):
            raise RuntimeError(f'Exported overlay lacks alpha channel (pix_fmt={info.get("pix_fmt")})')
        if info.get('video_codec') != 'prores' or info.get('pix_fmt') != 'yuva444p12le':
            raise RuntimeError(f'Expected ProRes 4444 RGBA, got {info.get("video_codec")} / {info.get("pix_fmt")}')
        if abs(info['fps'] - rate) > 0.001 or abs(info['duration'] - duration) * rate >= 1:
            raise RuntimeError(f'Overlay timing mismatch: expected {duration}s @ {rate} fps, '
                               f"got {info['duration']}s @ {info['fps']} fps")
        core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(mov_path), '-f', 'null', '-'], timeout=300)
        result['overlay_video'] = {
            'path': str(mov_path),
            'sha256': file_hash.sha256(mov_path),
            'bytes': mov_path.stat().st_size,
            'pix_fmt': info.get('pix_fmt'),
            'codec': info.get('video_codec'),
            'strict_decode': 'passed',
        }

    if entry_dir is not None:
        _store_overlay_cache(entry_dir, ecproj, preview_png, result, render_video=render_video)
        result['cache'] = {'hit': False, 'stored': True, 'key': cache_key, 'cache_dir': str(cache_root)}
    elif not use_cache:
        result['cache'] = {'hit': False, 'stored': False, 'reason': 'disabled'}
    elif source:
        result['cache'] = {'hit': False, 'stored': False, 'reason': 'linked-project-media'}
    else:
        result['cache'] = {'hit': False, 'stored': False, 'reason': 'bypassed'}

    result['elapsed_seconds'] = round(time.monotonic() - t0, 3)
    core.write_json(out / 'overlay-report.json', result)
    return result


def preview_project(project_path, out_dir, times, *, max_side=0, comp=None):
    """Render transparent review frames from a saved composition without exporting a movie."""
    project = Path(project_path).resolve(strict=True)
    if not times or len(times) > 64:
        raise ValueError('Provide 1..64 preview timestamps in seconds')
    core.number(max_side, 'max_side', 0)
    with craft_rpc.CraftMcpClient([find_cli(), '--project', str(project), 'mcp']) as client:
        info = client.call_tool('get_comp', {'comp': comp} if comp is not None else {})
        points = [_preview_point(None, t, info['duration'], info['frameRate']) for t in times]
        out = core.new_directory(out_dir)
        frames = []
        for index, t in enumerate(points):
            png = out / f'frame-{index}.png'
            client.call_tool('render_frame', {'comp': info['id'], 'time': t, 'max_side': max_side,
                                              'transparent': True, 'inline': False, 'path': str(png)})
            frames.append({'time': t, 'path': str(png), 'sha256': file_hash.sha256(png)})
    report = {'status': 'passed', 'project': str(project), 'comp': info['name'], 'comp_id': info['id'], 'frames': frames}
    core.write_json(out / 'preview.json', report)
    return report


def exec_commands(commands=(), *, project=None, save_as=None, script=None, inspect_comp=None):
    """Advanced escape hatch directly executing EffectCraft MCP commands or JSX scripts."""
    cli = find_cli()
    proj = None
    if project:
        proj = Path(project).resolve()
        if not proj.is_file():
            raise ValueError(f'Project file not found: {proj}')
    target_save = Path(save_as).resolve() if save_as else None

    results = []
    if not script:
        args = [cli]
        if proj:
            args.extend(['--project', str(proj)])
        args.append('mcp')
        with craft_rpc.CraftMcpClient(args) as client:
            for step in commands:
                cid = step.get('command') or step.get('id')
                arguments = {'command': cid, 'params': step.get('params', {})}
                native = client.call_tool('execute_command', arguments)
                applied = craft_adaptation.finish_headless('effectcraft', 'execute_command', arguments, native, client.call_tool)
                results.append({'command': cid, 'result': applied})
            if target_save:
                client.call_tool('save_project', {'path': str(target_save)})
            comp_state = client.call_tool('get_comp', {'comp': inspect_comp} if inspect_comp else {})
            return {
                'status': 'passed',
                'commands_executed': len(results),
                'results': results,
                'script_result': None,
                'comp': comp_state,
                'saved_project': str(target_save) if target_save else None,
            }

    with tempfile.TemporaryDirectory(prefix='openedit-ec-exec-') as tmp:
        pre = proj
        if commands:
            args = [cli]
            if proj:
                args.extend(['--project', str(proj)])
            args.append('mcp')
            with craft_rpc.CraftMcpClient(args) as client:
                for step in commands:
                    cid = step.get('command') or step.get('id')
                    arguments = {'command': cid, 'params': step.get('params', {})}
                    native = client.call_tool('execute_command', arguments)
                    applied = craft_adaptation.finish_headless('effectcraft', 'execute_command', arguments, native, client.call_tool)
                    results.append({'command': cid, 'result': applied})
                pre = Path(tmp) / 'pre.ecproj'
                client.call_tool('save_project', {'path': str(pre)})
        out_proj = target_save if target_save else Path(tmp) / 'post.ecproj'
        script_res = _run_jsx_script(cli, script, in_project=pre, out_project=out_proj)
        with craft_rpc.CraftMcpClient([cli, '--project', str(out_proj), 'mcp']) as client:
            comp_state = client.call_tool('get_comp', {'comp': inspect_comp} if inspect_comp else {})
    return {
        'status': 'passed',
        'commands_executed': len(results),
        'results': results,
        'script_result': script_res,
        'comp': comp_state,
        'saved_project': str(target_save) if target_save else None,
    }
