#!/usr/bin/env python3
"""Optional local Blender (>=5.2) headless renderer, GLB studio renderer, and EL4CTEO/blender-skills runner."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from PIL import Image

import effectcraft_backend
import file_hash
import runtime_core as core
import runtime_paths

BLENDER_MARK = '@@JSON@@'
BLENDER_ONLY_KEYS = frozenset({
    'blend', 'glb', 'engine', 'samples', 'backdrop', 'hdri', 'mode', 'material',
    'rot', 'camera', 'transparent', 'frame_start', 'frame_end',
    'skill', 'skill_script', 'script_args',
})
_FOREIGN_OVERLAY_KEYS = frozenset({
    'layers', 'project', 'comp', 'recipe', 'html', 'variables',
    'check', 'safe_zone', 'allow_network', 'font_path', 'fonts',
    'motion_blur', 'preview_frame',
})

HDRI_PRESETS = runtime_paths.HDRI_PRESETS
MATERIAL_PRESETS = ('keep', 'ceramic_white', 'matte_dark', 'brushed_metal')
BACKDROPS = ('transparent', 'dark', 'white')
GLB_MODES = ('preview', 'turntable', 'orbit')
ENGINES = ('auto', 'cycles', 'eevee')

_SAFE_SKILL_NAME_RE = re.compile(r'^blender-[a-z0-9-]+$')
_SAFE_REL_TOKEN_RE = re.compile(r'^[A-Za-z0-9._-]+$')
_BLEND_EXTS = frozenset({'.blend'})
_GLB_EXTS = frozenset({'.glb', '.gltf'})
_SCRIPT_EXTS = frozenset({'.py'})
_HDRI_EXTS = frozenset({'.hdr', '.exr'})
_VERSION_RE = re.compile(r'Blender\s+(\d+)\.(\d+)(?:\.(\d+))?', re.IGNORECASE)
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


def _check_int(value, label, low, high):
    if type(value) is not int or value < low or value > high:
        raise ValueError(f'{label} must be an integer between {low} and {high}')
    return value


def _parse_version_tuple(text):
    m = _VERSION_RE.search(text or '')
    if not m:
        return None
    return tuple(int(part or 0) for part in m.groups())


def _probe_blender_version(exe):
    if exe is None:
        return None, None
    try:
        done = subprocess.run(
            [str(exe), '--version'],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=15, creationflags=_NO_WINDOW,
        )
        raw = (done.stdout or done.stderr or '').strip()
        first = raw.splitlines()[0].strip() if raw else None
        return first, _parse_version_tuple(raw)
    except Exception:
        return None, None


def _probe_cycles_devices(exe):
    if exe is None:
        return []
    expr = (
        'import json, bpy\n'
        'prefs = bpy.context.preferences.addons["cycles"].preferences\n'
        'devs = []\n'
        'for b in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):\n'
        '    try:\n'
        '        prefs.compute_device_type = b\n'
        '        prefs.refresh_devices()\n'
        '        names = sorted({d.name for d in prefs.devices if d.type == b})\n'
        '        if names:\n'
        '            devs.append({"backend": b, "devices": names})\n'
        '    except Exception:\n'
        '        pass\n'
        'print("@@DEVICES@@" + json.dumps(devs))\n'
    )
    try:
        done = subprocess.run(
            [str(exe), '-b', '--factory-startup', '--python-expr', expr],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=30, creationflags=_NO_WINDOW,
        )
        for line in (done.stdout or '').splitlines():
            if line.startswith('@@DEVICES@@'):
                return json.loads(line[len('@@DEVICES@@'):])
    except Exception:
        pass
    return []


def _parse_skill_frontmatter(text):
    if not text.startswith('---'):
        return {}, text
    end = text.find('\n---', 3)
    if end < 0:
        return {}, text
    meta = {}
    for line in text[3:end].splitlines():
        m = re.match(r'^([A-Za-z0-9_-]+):\s*(.*)$', line)
        if m:
            meta[m.group(1)] = m.group(2).strip().strip('"\'')
    return meta, text[end + 4:].lstrip('\n')


def _scan_skills(skills_dir):
    if skills_dir is None or not Path(skills_dir).is_dir():
        return []
    items = []
    for folder in sorted(Path(skills_dir).iterdir()):
        if not folder.is_dir() or not _SAFE_SKILL_NAME_RE.fullmatch(folder.name):
            continue
        skill_md = folder / 'SKILL.md'
        if not skill_md.is_file():
            continue
        meta, _ = _parse_skill_frontmatter(skill_md.read_text(encoding='utf-8', errors='replace'))
        scripts_dir = folder / 'scripts'
        refs_dir = folder / 'references'
        scripts = sorted(
            p.name for p in scripts_dir.glob('*.py') if p.is_file() and p.name != '_bpyx.py'
        ) if scripts_dir.is_dir() else []
        refs = sorted(
            p.stem for p in refs_dir.glob('*.md') if p.is_file()
        ) if refs_dir.is_dir() else []
        items.append({
            'name': meta.get('name') or folder.name,
            'description': meta.get('description', ''),
            'path': str(folder),
            'scripts': scripts,
            'references': refs,
        })
    return items


def probe_status(*, probe_gpu=False):
    """Inspect local Blender (>=5.2) executable, optional GPU devices, and isolated blender-skills."""
    exe = runtime_paths.discover_blender_exe()
    version_str, version_tuple = _probe_blender_version(exe)
    compat = bool(version_tuple is not None and version_tuple >= (5, 2, 0))
    skills_dir = runtime_paths.discover_blender_skills_dir()
    skills = _scan_skills(skills_dir)
    devices = _probe_cycles_devices(exe) if (probe_gpu and exe is not None) else None

    if exe is not None and compat:
        state = 'ready'
    elif exe is not None:
        state = 'degraded'
    else:
        state = 'unavailable'

    return {
        'status': state,
        'available': exe is not None,
        'compatible_5_2_plus': compat,
        'blender_exe': str(exe) if exe else None,
        'version': version_str,
        'version_tuple': list(version_tuple) if version_tuple else None,
        'cycles_devices': devices,
        'skills_available': bool(skills),
        'skills_dir': str(skills_dir) if skills_dir else None,
        'skills_count': len(skills),
        'hdri_presets': {k: v['label'] for k, v in HDRI_PRESETS.items()},
        'license': 'GPL-3.0-or-later (Blender) + MIT (EL4CTEO/blender-skills)',
        'install_hint': (
            'Install Blender 5.2 LTS+ (set OPENEDIT_BLENDER_EXE, BLENDER_EXE, or BLENDER_PATH) and clone '
            'https://github.com/EL4CTEO/blender-skills into %LOCALAPPDATA%\\OpenEditTools\\blender-skills'
        ),
    }


def _resolve_local_file(raw_path, base_dir, label, allowed_exts=None):
    if not isinstance(raw_path, str) or not raw_path.strip() or '\0' in raw_path:
        raise ValueError(f'{label} must be a non-empty file path')
    cand = Path(os.path.expandvars(raw_path.strip())).expanduser()
    if not cand.is_absolute() and base_dir is not None:
        cand = (Path(base_dir) / cand).resolve()
    else:
        cand = cand.resolve()
    if not cand.is_file():
        raise ValueError(f'{label} file not found: {cand}')
    if allowed_exts and cand.suffix.lower() not in allowed_exts:
        raise ValueError(f'{label} must have extension in {sorted(allowed_exts)}: {cand.name}')
    return str(cand)


def _resolve_skill_script(skill_name, script_name, *, skills_dir=None):
    if not isinstance(skill_name, str) or not _SAFE_SKILL_NAME_RE.fullmatch(skill_name.strip()):
        raise ValueError(f'Invalid skill name: {skill_name!r}')
    if not isinstance(script_name, str) or not _SAFE_REL_TOKEN_RE.fullmatch(script_name.strip()):
        raise ValueError(f'Invalid skill script name: {script_name!r}')
    root = runtime_paths.discover_blender_skills_dir(skills_dir)
    if root is None:
        raise ValueError(
            'EL4CTEO/blender-skills not found; clone into %LOCALAPPDATA%\\OpenEditTools\\blender-skills '
            'or set OPENEDIT_BLENDER_SKILLS_DIR'
        )
    filename = script_name.strip()
    if not filename.endswith('.py'):
        filename += '.py'
    target = (root / skill_name.strip() / 'scripts' / filename).resolve()
    if not target.is_file():
        raise ValueError(f'Skill script not found: {skill_name}/{filename}')
    return target


def _normalize_script_args(raw_args, label='script_args'):
    if raw_args is None:
        return []
    if isinstance(raw_args, list):
        out = []
        for idx, item in enumerate(raw_args):
            if not isinstance(item, (str, int, float, bool)) or '\0' in str(item):
                raise ValueError(f'{label}[{idx}] must be a safe scalar')
            out.append(str(item))
        return out
    if isinstance(raw_args, dict):
        out = []
        for k, v in raw_args.items():
            if not isinstance(k, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', k):
                raise ValueError(f'{label} key {k!r} is invalid')
            flag = k if k.startswith('--') else f'--{k.replace("_", "-")}'
            if isinstance(v, bool):
                if v:
                    out.append(flag)
            elif isinstance(v, (list, tuple)):
                out.append(flag)
                for elem in v:
                    if not isinstance(elem, (str, int, float)) or '\0' in str(elem):
                        raise ValueError(f'{label}.{k} elements must be safe scalars')
                    out.append(str(elem))
            elif isinstance(v, (str, int, float)):
                if '\0' in str(v):
                    raise ValueError(f'{label}.{k} must not contain NUL')
                out.extend([flag, str(v)])
            else:
                raise ValueError(f'{label}.{k} has unsupported type')
        return out
    raise ValueError(f'{label} must be a list of tokens or an argument object')


def _validate_hdri_value(raw_hdri, base_dir, label):
    if raw_hdri is None:
        return 'studio_small_09'
    if not isinstance(raw_hdri, str) or not raw_hdri.strip() or '\0' in raw_hdri:
        raise ValueError(f'{label}.hdri must be a preset name, "none", or local .hdr/.exr path')
    val = raw_hdri.strip()
    if val.lower() == 'none':
        return 'none'
    if val in HDRI_PRESETS:
        return val
    return _resolve_local_file(val, base_dir, f'{label}.hdri', _HDRI_EXTS)


def validate_overlay_spec(ov, *, base_dir=None, label='overlay'):
    """Validate an overlay entry with backend='blender' without executing Blender."""
    if not isinstance(ov, dict):
        raise ValueError(f'{label} must be an object')
    for bad in sorted(_FOREIGN_OVERLAY_KEYS & set(ov)):
        raise ValueError(f'{label}.{bad} is not supported with backend="blender"')

    has_blend = 'blend' in ov
    has_glb = 'glb' in ov
    has_script = 'script' in ov
    has_skill = 'skill' in ov or 'skill_script' in ov
    if has_skill and not ('skill' in ov and 'skill_script' in ov):
        raise ValueError(f'{label}.skill and {label}.skill_script must be provided together')
    if int(has_blend) + int(has_glb) + int(has_script) + int(has_skill) != 1:
        raise ValueError(
            f'{label} with backend="blender" must specify exactly one of blend, glb, script, or skill+skill_script'
        )

    if has_blend:
        ov['blend'] = _resolve_local_file(ov['blend'], base_dir, f'{label}.blend', _BLEND_EXTS)
    elif has_glb:
        ov['glb'] = _resolve_local_file(ov['glb'], base_dir, f'{label}.glb', _GLB_EXTS)
    elif has_script:
        ov['script'] = _resolve_local_file(ov['script'], base_dir, f'{label}.script', _SCRIPT_EXTS)
    else:
        resolved = _resolve_skill_script(ov['skill'], ov['skill_script'])
        ov['skill_script'] = resolved.name

    engine = ov.get('engine', 'auto')
    if engine not in ENGINES:
        raise ValueError(f'{label}.engine must be one of {ENGINES}')
    ov['engine'] = engine

    if 'samples' in ov:
        ov['samples'] = _check_int(ov['samples'], f'{label}.samples', 1, 4096)

    backdrop = ov.get('backdrop', 'transparent')
    if backdrop not in BACKDROPS:
        raise ValueError(f'{label}.backdrop must be one of {BACKDROPS}')
    ov['backdrop'] = backdrop

    if 'transparent' in ov:
        if type(ov['transparent']) is not bool:
            raise ValueError(f'{label}.transparent must be boolean')
    else:
        ov['transparent'] = (backdrop == 'transparent')

    if 'gpu' in ov and type(ov['gpu']) is not bool:
        raise ValueError(f'{label}.gpu must be boolean')

    mode = ov.get('mode', 'turntable')
    if mode not in GLB_MODES:
        raise ValueError(f'{label}.mode must be one of {GLB_MODES}')
    ov['mode'] = mode

    material = ov.get('material', 'keep')
    if material not in MATERIAL_PRESETS:
        raise ValueError(f'{label}.material must be one of {MATERIAL_PRESETS}')
    ov['material'] = material

    if 'hdri' in ov:
        ov['hdri'] = _validate_hdri_value(ov['hdri'], base_dir, label)

    if 'rot' in ov:
        rot = ov['rot']
        if not isinstance(rot, list) or len(rot) != 3:
            raise ValueError(f'{label}.rot must be a 3-number [rx, ry, rz] array')
        ov['rot'] = [float(core.number(v, f'{label}.rot[{i}]', -3600, 3600)) for i, v in enumerate(rot)]

    if 'camera' in ov:
        cam = ov['camera']
        if not isinstance(cam, dict):
            raise ValueError(f'{label}.camera must be an object')
        core.fields(cam, {'distance', 'elevation', 'lens', 'fov'}, f'{label}.camera')
        if 'distance' in cam:
            cam['distance'] = float(core.number(cam['distance'], f'{label}.camera.distance', 0.2, 200))
        if 'elevation' in cam:
            cam['elevation'] = float(core.number(cam['elevation'], f'{label}.camera.elevation', -50, 50))
        if 'lens' in cam:
            cam['lens'] = float(core.number(cam['lens'], f'{label}.camera.lens', 10, 300))
        if 'fov' in cam:
            cam['fov'] = float(core.number(cam['fov'], f'{label}.camera.fov', 5, 160))

    if 'frame_start' in ov:
        ov['frame_start'] = _check_int(ov['frame_start'], f'{label}.frame_start', 0, 1000000)
    if 'frame_end' in ov:
        ov['frame_end'] = _check_int(ov['frame_end'], f'{label}.frame_end', 0, 1000000)
    if 'frame_start' in ov and 'frame_end' in ov and ov['frame_end'] < ov['frame_start']:
        raise ValueError(f'{label}.frame_end must be >= frame_start')

    if 'params' in ov and not isinstance(ov['params'], dict):
        raise ValueError(f'{label}.params must be an object')
    if 'script_args' in ov:
        _normalize_script_args(ov['script_args'], f'{label}.script_args')
    return ov


def iter_overlay_media_paths(ov):
    """Yield local file paths referenced by a backend='blender' overlay for provenance checks."""
    if not isinstance(ov, dict):
        return
    for key in ('blend', 'glb', 'script'):
        val = ov.get(key)
        if isinstance(val, str) and val:
            yield val
    hdri = ov.get('hdri')
    if isinstance(hdri, str) and hdri not in ('none', *HDRI_PRESETS):
        yield hdri


def _hdri_cache_dir():
    raw = os.environ.get('OPENEDIT_HDRI_CACHE_DIR', '').strip()
    base = Path(raw).expanduser() if raw else (
        Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools' / 'cache' / 'hdri'
    )
    return runtime_paths.external_directory(base, 'HDRI cache')


def _resolve_hdri_file(hdri_spec):
    if hdri_spec == 'none':
        return None
    if hdri_spec not in HDRI_PRESETS:
        return Path(hdri_spec).resolve()
    preset = HDRI_PRESETS[hdri_spec]
    cache_dir = _hdri_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = (cache_dir / f'{hdri_spec}.hdr').resolve()
    if target.is_file() and target.stat().st_size > 0:
        return target
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            'wb', dir=cache_dir, prefix=f'.{hdri_spec}-', suffix='.tmp', delete=False
        ) as handle:
            tmp_path = Path(handle.name)
            req = urllib.request.Request(preset['url'], headers={'User-Agent': 'OpenEditEngine-Blender'})
            with urllib.request.urlopen(req, timeout=60) as resp:
                shutil.copyfileobj(resp, handle)
        if tmp_path.stat().st_size == 0:
            raise RuntimeError(f'Downloaded empty HDRI file for {hdri_spec}')
        os.replace(tmp_path, target)
        return target
    except Exception as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f'Failed to download Poly Haven HDRI {hdri_spec!r}: {exc}. '
            'Pass a local .hdr/.exr path or --hdri none for offline three-point studio lighting.'
        ) from exc


def _require_blender_exe():
    exe = runtime_paths.discover_blender_exe()
    if exe is None:
        raise ValueError(
            'Blender (>=5.2) executable not found; install Blender 5.2 LTS+ or set OPENEDIT_BLENDER_EXE / BLENDER_EXE / BLENDER_PATH'
        )
    return exe


def _run_blender(cmd, *, timeout=600, cwd=None, env=None):
    merged_env = os.environ.copy()
    merged_env.setdefault('PYTHONUTF8', '1')
    merged_env.setdefault('PYTHONIOENCODING', 'utf-8')
    if env:
        merged_env.update(env)
    return subprocess.run(
        [str(x) for x in cmd],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        timeout=timeout, cwd=str(cwd) if cwd else None, env=merged_env,
        creationflags=_NO_WINDOW,
    )


def _extract_json_lines(stdout_text):
    items = []
    for line in (stdout_text or '').splitlines():
        if line.startswith(BLENDER_MARK):
            items.append(json.loads(line[len(BLENDER_MARK):]))
    return items


def _blender_driver_common_source():
    """Shared Python helper snippet embedded into headless Blender driver scripts (5.2+ safe)."""
    return r'''
import json, math, os, sys
import bpy
from mathutils import Euler, Vector

def _configure_render(scene, *, engine, samples, width, height, fps, transparent, use_gpu):
    ver = getattr(bpy.app, "version", (5, 2, 0))
    eevee_id = "BLENDER_EEVEE" if ver >= (5, 0, 0) else "BLENDER_EEVEE_NEXT"
    chosen = "CYCLES" if engine == "cycles" else eevee_id
    if engine == "auto":
        # Prefer Cycles GPU if available, else EEVEE for fast local preview/animation.
        chosen = eevee_id
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            for b in ("OPTIX", "CUDA"):
                prefs.compute_device_type = b
                prefs.refresh_devices()
                if any(d.type == b for d in prefs.devices):
                    chosen = "CYCLES"
                    break
        except Exception:
            pass
    scene.render.engine = chosen
    if chosen == "CYCLES":
        device_set = False
        if use_gpu:
            try:
                prefs = bpy.context.preferences.addons["cycles"].preferences
                for candidate in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
                    try:
                        prefs.compute_device_type = candidate
                        prefs.refresh_devices()
                        gpus = [d for d in prefs.devices if d.type == candidate]
                        if gpus:
                            for d in prefs.devices:
                                d.use = (d.type == candidate)
                            scene.cycles.device = "GPU"
                            device_set = True
                            break
                    except Exception:
                        continue
            except Exception:
                pass
        if not device_set:
            scene.cycles.device = "CPU"
        scene.cycles.samples = int(samples)
        scene.cycles.use_denoising = True
    else:
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = max(8, int(samples))

    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.render.resolution_percentage = 100
    scene.render.fps = max(1, int(round(fps)))
    scene.render.fps_base = float(scene.render.fps) / float(fps) if fps > 0 else 1.0
    scene.render.film_transparent = bool(transparent)
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA" if transparent else "RGB"
    scene.render.image_settings.color_depth = "8"
    try:
        scene.view_settings.view_transform = "AgX"
    except Exception:
        pass
    return chosen
'''


def _build_scene_driver_script(cfg):
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    return _blender_driver_common_source() + f'''
CFG = json.loads({json.dumps(cfg_json)})

if CFG.get("script"):
    script_path = CFG["script"]
    sys.path.insert(0, os.path.dirname(script_path))
    ns = {{"__file__": script_path, "__name__": "__main__"}}
    old_argv = sys.argv
    sys.argv = [script_path, "--", *CFG.get("script_args", [])]
    try:
        with open(script_path, "r", encoding="utf-8") as fh:
            exec(compile(fh.read(), script_path, "exec"), ns)
    finally:
        sys.argv = old_argv

scene = bpy.context.scene
chosen = _configure_render(
    scene,
    engine=CFG["engine"],
    samples=CFG["samples"],
    width=CFG["width"],
    height=CFG["height"],
    fps=CFG["fps"],
    transparent=CFG["transparent"],
    use_gpu=CFG["use_gpu"],
)

if CFG.get("preview_only"):
    scene.frame_set(int(CFG["preview_frame"]))
    scene.render.filepath = CFG["preview_png"]
    bpy.ops.render.render(write_still=True)
else:
    fdir = CFG["frames_dir"]
    os.makedirs(fdir, exist_ok=True)
    f0 = int(CFG["frame_start"])
    f1 = int(CFG["frame_end"])
    for idx, frame_no in enumerate(range(f0, f1 + 1), start=1):
        scene.frame_set(frame_no)
        scene.render.filepath = os.path.join(fdir, f"frame_{{idx:04d}}.png")
        bpy.ops.render.render(write_still=True)

print("{BLENDER_MARK}" + json.dumps({{"ok": True, "engine_used": chosen}}))
'''


def _build_glb_driver_script(cfg):
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    return _blender_driver_common_source() + f'''
CFG = json.loads({json.dumps(cfg_json)})
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
chosen = _configure_render(
    scene,
    engine=CFG["engine"],
    samples=CFG["samples"],
    width=CFG["width"],
    height=CFG["height"],
    fps=CFG["fps"],
    transparent=CFG["transparent"],
    use_gpu=CFG["use_gpu"],
)

world = bpy.data.worlds.new("OpenEditStudioWorld")
scene.world = world
if getattr(world, "node_tree", None) is None:
    world.use_nodes = True
wnt = world.node_tree
wnt.nodes.clear()
wout = wnt.nodes.new("ShaderNodeOutputWorld")
wmix = wnt.nodes.new("ShaderNodeMixShader")
wlp = wnt.nodes.new("ShaderNodeLightPath")
wb_env = wnt.nodes.new("ShaderNodeBackground")
wb_cam = wnt.nodes.new("ShaderNodeBackground")

if CFG.get("hdri_path"):
    wb_env.inputs["Strength"].default_value = 1.35
    wenv = wnt.nodes.new("ShaderNodeTexEnvironment")
    wenv.image = bpy.data.images.load(CFG["hdri_path"])
    wtc = wnt.nodes.new("ShaderNodeTexCoord")
    wmp = wnt.nodes.new("ShaderNodeMapping")
    wmp.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(-35.0))
    wnt.links.new(wtc.outputs["Generated"], wmp.inputs["Vector"])
    wnt.links.new(wmp.outputs["Vector"], wenv.inputs["Vector"])
    wnt.links.new(wenv.outputs["Color"], wb_env.inputs["Color"])
else:
    wb_env.inputs["Color"].default_value = (0.04, 0.045, 0.055, 1.0)
    wb_env.inputs["Strength"].default_value = 0.8

backdrop = CFG["backdrop"]
if backdrop == "white":
    wb_cam.inputs["Color"].default_value = (0.935, 0.929, 0.941, 1.0)
elif backdrop == "dark":
    wb_cam.inputs["Color"].default_value = (0.012, 0.014, 0.020, 1.0)
else:
    wb_cam.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
wb_cam.inputs["Strength"].default_value = 1.0

wnt.links.new(wlp.outputs["Is Camera Ray"], wmix.inputs["Fac"])
wnt.links.new(wb_env.outputs["Background"], wmix.inputs[1])
wnt.links.new(wb_cam.outputs["Background"], wmix.inputs[2])
wnt.links.new(wmix.outputs["Shader"], wout.inputs["Surface"])

if not CFG.get("hdri_path"):
    for name, loc, energy, size in (
        ("KeyLight", (3.8, -3.8, 3.6), 320.0, 3.2),
        ("FillLight", (-4.2, -2.5, 1.6), 110.0, 4.2),
        ("RimLight", (0.2, 4.4, 2.8), 240.0, 2.6),
    ):
        ldata = bpy.data.lights.new(name=name, type="AREA")
        ldata.energy = energy
        ldata.size = size
        lobj = bpy.data.objects.new(name, ldata)
        lobj.location = loc
        direction = Vector((0.0, 0.0, 0.0)) - Vector(loc)
        lobj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lobj)

bpy.ops.import_scene.gltf(filepath=CFG["mesh"])
meshes = [o for o in scene.objects if o.type == "MESH"]
if not meshes:
    raise RuntimeError("No mesh objects imported from GLB/GLTF")

# Create a pivot parent so normalize/rotate preserves multi-part transforms & materials.
pivot = bpy.data.objects.new("HeroPivot", None)
scene.collection.objects.link(pivot)
root_objs = [o for o in scene.objects if o.parent is None and o != pivot and o.type in ("MESH", "EMPTY", "ARMATURE")]
bpy.context.view_layer.update()

rot_x, rot_y, rot_z = [math.radians(a) for a in CFG["rot"]]
min_v = Vector((1e18, 1e18, 1e18))
max_v = Vector((-1e18, -1e18, -1e18))
for m in meshes:
    for corner in m.bound_box:
        wc = m.matrix_world @ Vector(corner)
        for i in range(3):
            min_v[i] = min(min_v[i], wc[i])
            max_v[i] = max(max_v[i], wc[i])

center = 0.5 * (min_v + max_v)
span = max(1e-4, max(max_v.x - min_v.x, max_v.y - min_v.y, max_v.z - min_v.z))
scale_factor = 2.25 / span

asset_group = bpy.data.objects.new("HeroAssetGroup", None)
scene.collection.objects.link(asset_group)
asset_group.parent = pivot
for ro in root_objs:
    if ro != asset_group:
        ro.parent = asset_group
        ro.location = ro.location - center

asset_group.scale = (scale_factor, scale_factor, scale_factor)
asset_group.rotation_euler = Euler((rot_x, rot_y, rot_z), "XYZ")

if CFG.get("smooth"):
    for m in meshes:
        for poly in m.data.polygons:
            poly.use_smooth = True

mat_mode = CFG["material"]
if mat_mode != "keep":
    mat = bpy.data.materials.new("OpenEditStudioMat")
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        if mat_mode == "ceramic_white":
            bsdf.inputs["Base Color"].default_value = (0.915, 0.918, 0.930, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.12
            if "Coat Weight" in bsdf.inputs:
                bsdf.inputs["Coat Weight"].default_value = 0.9
        elif mat_mode == "matte_dark":
            bsdf.inputs["Base Color"].default_value = (0.08, 0.085, 0.095, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.58
        elif mat_mode == "brushed_metal":
            bsdf.inputs["Base Color"].default_value = (0.72, 0.74, 0.78, 1.0)
            bsdf.inputs["Metallic"].default_value = 0.92
            bsdf.inputs["Roughness"].default_value = 0.24
    for m in meshes:
        m.data.materials.clear()
        m.data.materials.append(mat)

cam_cfg = CFG.get("camera") or {{}}
cam_dist = float(cam_cfg.get("distance", 6.2))
cam_elev = float(cam_cfg.get("elevation", 0.75))
cam_lens = float(cam_cfg.get("lens", 52.0))

target = bpy.data.objects.new("CamTarget", None)
scene.collection.objects.link(target)
cam_rig = bpy.data.objects.new("CamRig", None)
scene.collection.objects.link(cam_rig)

cam_data = bpy.data.cameras.new("MainCamera")
cam_data.lens = cam_lens
if "fov" in cam_cfg:
    cam_data.angle = math.radians(float(cam_cfg["fov"]))
cam_data.clip_start = 0.05
cam_data.clip_end = 250.0
cam = bpy.data.objects.new("MainCamera", cam_data)
cam.parent = cam_rig
cam.location = (0.0, -cam_dist, cam_elev)
scene.collection.objects.link(cam)
scene.camera = cam

tt = cam.constraints.new("TRACK_TO")
tt.target = target
tt.track_axis = "TRACK_NEGATIVE_Z"
tt.up_axis = "UP_Y"

mode = CFG["mode"]
if mode == "preview":
    scene.render.filepath = CFG["preview_png"]
    bpy.ops.render.render(write_still=True)
else:
    fdir = CFG["frames_dir"]
    os.makedirs(fdir, exist_ok=True)
    nframes = max(1, int(CFG["frames"]))
    for f in range(nframes):
        angle = 2.0 * math.pi * (float(f) / float(nframes))
        if mode == "orbit":
            cam_rig.rotation_euler = (0.0, 0.0, angle)
        else:
            pivot.rotation_euler = (0.0, 0.0, angle)
        scene.render.filepath = os.path.join(fdir, f"frame_{{f + 1:04d}}.png")
        bpy.ops.render.render(write_still=True)

print("{BLENDER_MARK}" + json.dumps({{"ok": True, "engine_used": chosen, "mesh_count": len(meshes)}}))
'''


def _encode_sequence_and_verify(frames_dir, out_video, *, fps, transparent, preview_png, preview_index, timeout=300):
    ffmpeg = core.tool('ffmpeg')
    fps_str = str(int(round(fps))) if abs(fps - round(fps)) < 1e-6 else f'{fps:.6g}'
    pattern = str(Path(frames_dir) / 'frame_%04d.png')
    if transparent:
        core.run([
            ffmpeg, '-y', '-v', 'error',
            '-framerate', fps_str, '-i', pattern,
            '-an', '-c:v', 'prores_ks', '-profile:v', '4444',
            '-pix_fmt', 'yuva444p12le', '-vendor', 'apl0',
            str(out_video),
        ], timeout=timeout)
    else:
        core.run([
            ffmpeg, '-y', '-v', 'error',
            '-framerate', fps_str, '-i', pattern,
            '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18',
            str(out_video),
        ], timeout=timeout)

    info = core.probe(out_video)
    if transparent and not info.get('has_alpha'):
        raise RuntimeError(f'Blender output lacks alpha channel (pix_fmt={info.get("pix_fmt")})')
    core.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(out_video), '-f', 'null', '-'], timeout=300)

    pngs = sorted(Path(frames_dir).glob('frame_*.png'))
    if not pngs:
        raise RuntimeError(f'No PNG frames found in {frames_dir}')
    idx = min(max(0, int(preview_index)), len(pngs) - 1)
    shutil.copy2(pngs[idx], preview_png)
    return info


def _verify_preview_png(preview_png, width, height, *, transparent):
    expected_mode = 'RGBA' if transparent else 'RGB'
    with Image.open(preview_png) as img:
        if img.size != (width, height):
            raise RuntimeError(f'Blender preview PNG size mismatch: {img.size} != {(width, height)}')
        if transparent and img.mode != 'RGBA':
            raise RuntimeError(f'Blender transparent preview expected RGBA, got {img.mode}')
        if not transparent and img.mode not in ('RGB', 'RGBA'):
            raise RuntimeError(f'Blender preview expected {expected_mode}, got {img.mode}')


def _overlay_cache_key(exe, spec, *, width, height, fps, duration, render_video, preview_time, samples, draft, gpu):
    ver_str, _ = _probe_blender_version(exe)
    file_hashes = {}
    for p_str in iter_overlay_media_paths(spec):
        fpath = Path(p_str)
        if not fpath.is_file():
            return None
        file_hashes[str(fpath)] = file_hash.sha256(fpath)
    payload = {
        'schema': 1,
        'blender_exe': str(exe),
        'blender_version': ver_str or '',
        'spec': spec,
        'files': file_hashes,
        'width': int(width),
        'height': int(height),
        'fps': float(fps),
        'duration': float(duration),
        'samples': int(samples),
        'draft': bool(draft),
        'gpu': bool(gpu),
        'render_video': bool(render_video),
        'preview_time': round(float(preview_time), 3) if not render_video else None,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _try_restore_overlay_cache(entry_dir, out, comp_name, *, render_video, width, height, fps, duration, cache_key, cache_root):
    meta_file = entry_dir / 'meta.json'
    cached_png = entry_dir / 'preview.png'
    cached_mov = entry_dir / 'overlay.mov'
    if not (meta_file.is_file() and cached_png.is_file()):
        return None
    if render_video and not cached_mov.is_file():
        return None
    try:
        meta = core.read_json(meta_file)
    except Exception:
        return None

    preview_png = out / 'preview_rgba.png'
    shutil.copy2(cached_png, preview_png)
    overlay_video = None
    if render_video:
        mov_path = out / f'{comp_name}.mov'
        shutil.copy2(cached_mov, mov_path)
        overlay_video = dict(meta.get('overlay_video') or {})
        overlay_video['path'] = str(mov_path)

    return {
        'status': 'passed',
        'backend': 'blender',
        'comp': comp_name,
        'project': meta.get('project'),
        'preview_png': str(preview_png),
        'width': width,
        'height': height,
        'fps': fps,
        'duration': duration,
        'engine_used': meta.get('engine_used'),
        'overlay_video': overlay_video,
        'cache': {'hit': True, 'stored': False, 'key': cache_key, 'cache_dir': str(cache_root)},
    }


def _store_overlay_cache(entry_dir, preview_png, mov_path, report):
    stage = entry_dir.parent / f'.tmp-{entry_dir.name}-{os.getpid()}'
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(preview_png, stage / 'preview.png')
        if mov_path is not None and Path(mov_path).is_file():
            shutil.copy2(mov_path, stage / 'overlay.mov')
        core.write_json(stage / 'meta.json', {
            'project': report.get('project'),
            'engine_used': report.get('engine_used'),
            'overlay_video': report.get('overlay_video'),
        })
        if entry_dir.exists():
            shutil.rmtree(stage, ignore_errors=True)
            return
        os.replace(stage, entry_dir)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)


def _scale_dimensions(w, h, resolution):
    div = {'full': 1, 'half': 2, 'third': 3, 'quarter': 4}.get(resolution)
    if div is None:
        raise ValueError(f'Unsupported overlay resolution: {resolution}')
    sw = max(64, int(round(w / div)) // 2 * 2)
    sh = max(64, int(round(h / div)) // 2 * 2)
    return sw, sh


def build_overlay(
    spec,
    out_dir,
    *,
    width=None,
    height=None,
    fps=None,
    render_video=True,
    preview_time=None,
    gpu=True,
    resolution='full',
    quality=None,
    draft=False,
    use_cache=True,
    cache_dir=None,
    base_dir=None,
):
    """Compile a backend='blender' overlay (.blend/.glb/.py/skill script) into RGBA PNG + ProRes 4444 .mov."""
    exe = _require_blender_exe()
    spec = validate_overlay_spec(dict(spec), base_dir=base_dir, label='overlay')
    if 'duration' not in spec:
        raise ValueError('overlay.duration is required')

    raw_w = int(core.number(spec.get('width', width or 1920), 'overlay.width', 64, 7680))
    raw_h = int(core.number(spec.get('height', height or 1080), 'overlay.height', 64, 4320))
    eff_res = 'half' if (draft and resolution == 'full') else resolution
    w, h = _scale_dimensions(raw_w, raw_h, eff_res)
    rate = float(core.number(spec.get('fps', fps or 30), 'overlay.fps', 1, 120))
    duration = float(core.number(spec['duration'], 'overlay.duration', 0.04, 3600))
    pt = round(min(max(0.0, duration * 0.5), max(0.0, duration - 0.05)), 3) if preview_time is None else float(preview_time)

    base_samples = int(spec.get('samples', 32))
    eff_samples = min(base_samples, 16) if (draft or quality == 'draft') else base_samples
    gpu_flag = bool(spec.get('gpu', gpu))
    comp_name = spec.get('name', 'BlenderOverlay')
    transparent = bool(spec.get('transparent', True))

    cache_key = None
    cache_root = None
    entry_dir = None
    if use_cache:
        cache_key = _overlay_cache_key(
            exe, spec, width=w, height=h, fps=rate, duration=duration,
            render_video=render_video, preview_time=pt, samples=eff_samples, draft=draft, gpu=gpu_flag,
        )
        if cache_key is not None:
            cache_root = effectcraft_backend.overlay_cache_dir(cache_dir) / 'blender'
            entry_dir = cache_root / cache_key[:2] / cache_key

    out = core.new_directory(out_dir)
    t0 = time.monotonic()
    if entry_dir is not None:
        cached = _try_restore_overlay_cache(
            entry_dir, out, comp_name, render_video=render_video,
            width=w, height=h, fps=rate, duration=duration,
            cache_key=cache_key, cache_root=cache_root,
        )
        if cached is not None:
            cached['elapsed_seconds'] = round(time.monotonic() - t0, 3)
            core.write_json(out / 'overlay-report.json', cached)
            return cached

    nframes = max(1, int(round(duration * rate)))
    f0 = int(spec.get('frame_start', 1))
    f1 = int(spec.get('frame_end', f0 + nframes - 1))
    preview_idx = min(max(0, math.floor(pt * rate + 1e-9)), max(0, f1 - f0))

    preview_png = out / 'preview_rgba.png'
    frames_dir = out / 'frames'
    driver_path = out / '_blender_overlay_driver.py'

    env_inject = {}
    if 'params' in spec:
        env_inject['OPENEDIT_BLENDER_PARAMS_JSON'] = json.dumps(spec['params'], ensure_ascii=False)

    if 'glb' in spec:
        hdri_path = _resolve_hdri_file(spec.get('hdri', 'studio_small_09'))
        cfg = {
            'mesh': spec['glb'],
            'hdri_path': str(hdri_path) if hdri_path else None,
            'backdrop': 'transparent' if transparent else spec.get('backdrop', 'dark'),
            'transparent': transparent,
            'material': spec.get('material', 'keep'),
            'smooth': True,
            'engine': spec.get('engine', 'auto'),
            'samples': eff_samples,
            'width': w,
            'height': h,
            'fps': rate,
            'mode': 'preview' if not render_video else spec.get('mode', 'turntable'),
            'frames': max(1, f1 - f0 + 1),
            'rot': spec.get('rot', [0.0, 0.0, 0.0]),
            'camera': spec.get('camera', {}),
            'use_gpu': gpu_flag,
            'preview_png': str(preview_png),
            'frames_dir': str(frames_dir),
        }
        driver_path.write_text(_build_glb_driver_script(cfg), encoding='utf-8')
        project_ref = spec['glb']
        cmd = [str(exe), '-b', '--factory-startup', '--python-exit-code', '1', '-P', str(driver_path)]
    else:
        script_path = None
        if 'script' in spec:
            script_path = spec['script']
            project_ref = script_path
        elif 'skill' in spec:
            script_path = str(_resolve_skill_script(spec['skill'], spec['skill_script']))
            project_ref = script_path
        else:
            project_ref = spec['blend']

        cfg = {
            'script': script_path,
            'script_args': _normalize_script_args(spec.get('script_args')),
            'engine': spec.get('engine', 'auto'),
            'samples': eff_samples,
            'width': w,
            'height': h,
            'fps': rate,
            'transparent': transparent,
            'use_gpu': gpu_flag,
            'preview_only': not render_video,
            'preview_frame': f0 + preview_idx,
            'frame_start': f0,
            'frame_end': f1,
            'preview_png': str(preview_png),
            'frames_dir': str(frames_dir),
        }
        driver_path.write_text(_build_scene_driver_script(cfg), encoding='utf-8')
        cmd = [str(exe), '-b', '--factory-startup']
        if 'blend' in spec:
            cmd.append(spec['blend'])
        cmd.extend(['--python-exit-code', '1', '-P', str(driver_path)])

    done = _run_blender(cmd, timeout=900, cwd=out, env=env_inject)
    if done.returncode != 0:
        tail = '\n'.join((done.stderr or done.stdout).splitlines()[-20:])
        raise RuntimeError(f'Blender overlay render failed (exit {done.returncode}): {tail}')
    markers = _extract_json_lines(done.stdout)
    engine_used = markers[-1].get('engine_used') if markers else None

    overlay_video = None
    mov_path = None
    if render_video:
        mov_path = out / f'{comp_name}.mov'
        info = _encode_sequence_and_verify(
            frames_dir, mov_path, fps=rate, transparent=transparent,
            preview_png=preview_png, preview_index=preview_idx,
        )
        overlay_video = {
            'path': str(mov_path),
            'sha256': file_hash.sha256(mov_path),
            'bytes': mov_path.stat().st_size,
            'pix_fmt': info.get('pix_fmt'),
            'codec': info.get('video_codec'),
            'strict_decode': 'passed',
        }
    elif not preview_png.is_file():
        raise RuntimeError(f'Blender preview render produced no PNG at {preview_png}')

    _verify_preview_png(preview_png, w, h, transparent=transparent)
    result = {
        'status': 'passed',
        'backend': 'blender',
        'comp': comp_name,
        'project': project_ref,
        'preview_png': str(preview_png),
        'width': w,
        'height': h,
        'fps': rate,
        'duration': duration,
        'engine_used': engine_used,
        'overlay_video': overlay_video,
    }
    if entry_dir is not None:
        _store_overlay_cache(entry_dir, preview_png, mov_path, result)
        result['cache'] = {'hit': False, 'stored': True, 'key': cache_key, 'cache_dir': str(cache_root)}
    else:
        result['cache'] = {'hit': False, 'stored': False, 'reason': 'disabled' if not use_cache else 'uncacheable'}
    result['elapsed_seconds'] = round(time.monotonic() - t0, 3)
    core.write_json(out / 'overlay-report.json', result)
    return result


def cmd_status(args):
    return probe_status(probe_gpu=bool(getattr(args, 'probe_gpu', False)))


def cmd_skills(args):
    skills_dir = runtime_paths.discover_blender_skills_dir()
    if skills_dir is None:
        return {
            'status': 'unavailable',
            'skills_dir': None,
            'total': 0,
            'returned': 0,
            'skills': [],
            'install_hint': 'Clone EL4CTEO/blender-skills into %LOCALAPPDATA%\\OpenEditTools\\blender-skills',
        }
    all_skills = _scan_skills(skills_dir)
    q = (args.query or '').strip().lower()
    if q:
        terms = [t for t in q.split() if t]
        filtered = []
        for s in all_skills:
            hay = ' '.join([s['name'], s['description'], *s['scripts'], *s['references']]).lower()
            if all(t in hay for t in terms):
                filtered.append(s)
    else:
        filtered = all_skills
    limit = _check_int(args.limit, 'limit', 1, 100)
    sliced = filtered[:limit]
    return {
        'status': 'ok',
        'skills_dir': str(skills_dir),
        'total': len(filtered),
        'returned': len(sliced),
        'query': args.query,
        'skills': sliced,
    }


def cmd_read_skill(args):
    name = (args.name or '').strip()
    if not _SAFE_SKILL_NAME_RE.fullmatch(name):
        raise ValueError(f'Invalid skill name (expected blender-*): {args.name!r}')
    skills_dir = runtime_paths.discover_blender_skills_dir()
    if skills_dir is None:
        raise ValueError('EL4CTEO/blender-skills directory not found')
    skill_dir = (skills_dir / name).resolve()
    if not skill_dir.is_dir() or not (skill_dir / 'SKILL.md').is_file():
        raise ValueError(f'Skill not found: {name}')

    if args.reference:
        ref_tok = args.reference.strip()
        if not _SAFE_REL_TOKEN_RE.fullmatch(ref_tok):
            raise ValueError(f'Invalid reference name: {args.reference!r}')
        ref_file = ref_tok if ref_tok.endswith('.md') else f'{ref_tok}.md'
        target = (skill_dir / 'references' / ref_file).resolve()
        if not target.is_file():
            raise ValueError(f'Reference not found in {name}: {ref_file}')
    else:
        target = (skill_dir / 'SKILL.md').resolve()

    raw_text = target.read_text(encoding='utf-8', errors='replace')
    max_chars = _check_int(args.max_chars, 'max_chars', 500, 100000)
    truncated = len(raw_text) > max_chars
    text = raw_text[:max_chars] if truncated else raw_text

    scripts_dir = skill_dir / 'scripts'
    refs_dir = skill_dir / 'references'
    scripts = {
        p.name: str(p.resolve())
        for p in sorted(scripts_dir.glob('*.py'))
        if p.is_file() and p.name != '_bpyx.py'
    } if scripts_dir.is_dir() else {}
    refs = sorted(p.stem for p in refs_dir.glob('*.md') if p.is_file()) if refs_dir.is_dir() else []

    return {
        'status': 'ok',
        'name': name,
        'source': str(target),
        'truncated': truncated,
        'total_chars': len(raw_text),
        'text': text,
        'references': refs,
        'scripts': scripts,
    }


def cmd_exec(args):
    if args.skill and not args.script:
        raise ValueError('--script is required when using --skill')
    if not args.script:
        raise ValueError('Provide --script <path.py> or --skill <blender-xxx> --script <name.py>')

    if args.skill:
        script_path = _resolve_skill_script(args.skill, args.script)
    else:
        script_path = Path(_resolve_local_file(args.script, Path.cwd(), 'script', _SCRIPT_EXTS))

    blend_path = _resolve_local_file(args.blend, Path.cwd(), 'blend', _BLEND_EXTS) if args.blend else None
    extra_args = []
    if args.args_json:
        try:
            parsed = json.loads(args.args_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Invalid --args-json: {exc}') from exc
        extra_args.extend(_normalize_script_args(parsed, 'args_json'))
    if args.save:
        if '\0' in args.save:
            raise ValueError('--save must not contain NUL')
        save_path = str(Path(os.path.expandvars(args.save)).expanduser().resolve())
        if '--save' not in extra_args:
            extra_args.extend(['--save', save_path])

    exe = runtime_paths.discover_blender_exe()
    exe_str = str(exe) if exe else 'blender'
    cmd = [exe_str, '-b', '--factory-startup']
    if blend_path:
        cmd.append(blend_path)
    cmd.extend(['--python-exit-code', '1', '-P', str(script_path)])
    if extra_args:
        cmd.extend(['--', *extra_args])

    if args.dry_run:
        return {
            'status': 'dry_run',
            'blender_available': exe is not None,
            'blender_exe': str(exe) if exe else None,
            'script': str(script_path),
            'blend': blend_path,
            'planned_command': cmd,
        }

    if exe is None:
        raise ValueError('Blender (>=5.2) executable not found')
    timeout = _check_int(args.timeout, 'timeout', 10, 7200)
    t0 = time.monotonic()
    done = _run_blender(cmd, timeout=timeout)
    results = _extract_json_lines(done.stdout)
    tail = '\n'.join((done.stderr or done.stdout).splitlines()[-20:])
    if done.returncode != 0:
        raise RuntimeError(f'Blender script failed (exit {done.returncode}): {tail}')
    return {
        'status': 'passed',
        'blender_exe': str(exe),
        'script': str(script_path),
        'blend': blend_path,
        'results': results,
        'result': results[-1] if len(results) == 1 else None,
        'elapsed_seconds': round(time.monotonic() - t0, 3),
    }


def _resolve_frame_budget(args, fps):
    if args.frames is not None:
        nframes = _check_int(args.frames, 'frames', 1, 100000)
        duration = round(nframes / fps, 4)
    else:
        duration = float(core.number(args.duration if args.duration is not None else 3.0, 'duration', 0.04, 3600))
        nframes = max(1, int(round(duration * fps)))
    return nframes, duration


def cmd_render(args):
    if not args.blend and not args.script:
        raise ValueError('Provide --blend <file.blend> or --script <scene.py>')
    blend_path = _resolve_local_file(args.blend, Path.cwd(), 'blend', _BLEND_EXTS) if args.blend else None
    script_path = _resolve_local_file(args.script, Path.cwd(), 'script', _SCRIPT_EXTS) if args.script else None
    w = _check_int(args.width, 'width', 64, 7680)
    h = _check_int(args.height, 'height', 64, 4320)
    if args.draft:
        w, h = _scale_dimensions(w, h, 'half')
    fps = float(core.number(args.fps, 'fps', 1, 120))
    nframes, _ = _resolve_frame_budget(args, fps)
    f0 = _check_int(args.frame_start, 'frame_start', 0, 1000000)
    f1 = f0 + nframes - 1
    samples = min(_check_int(args.samples, 'samples', 1, 4096), 16 if args.draft else 4096)
    pframe = _check_int(args.preview_frame, 'preview_frame', f0, f1) if args.preview_frame is not None else (f0 + nframes // 2)
    params = {}
    if args.params_json:
        try:
            params = json.loads(args.params_json)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Invalid --params-json: {exc}') from exc
        if not isinstance(params, dict):
            raise ValueError('--params-json must be a JSON object')

    out_resolved = runtime_paths.external_directory(args.out, 'out')
    if not args.dry_run and out_resolved.exists():
        raise ValueError(f'Output directory already exists (pass a new directory): {out_resolved}')

    exe = runtime_paths.discover_blender_exe()
    out_video = None if args.preview_only else (out_resolved / ('render_rgba.mov' if args.transparent else 'render.mp4'))
    preview_png = out_resolved / 'preview.png'

    if args.dry_run:
        return {
            'status': 'dry_run',
            'blender_available': exe is not None,
            'blender_exe': str(exe) if exe else None,
            'blend': blend_path,
            'script': script_path,
            'engine': args.engine,
            'samples': samples,
            'width': w,
            'height': h,
            'fps': fps,
            'frame_start': f0,
            'frame_end': f1,
            'transparent': bool(args.transparent),
            'preview_only': bool(args.preview_only),
            'planned_output': str(out_video or preview_png),
        }

    if exe is None:
        raise ValueError('Blender (>=5.2) executable not found')
    out = core.new_directory(out_resolved)
    driver = out / '_blender_render_driver.py'
    cfg = {
        'script': script_path,
        'script_args': [],
        'engine': args.engine,
        'samples': samples,
        'width': w,
        'height': h,
        'fps': fps,
        'transparent': bool(args.transparent),
        'use_gpu': True,
        'preview_only': bool(args.preview_only),
        'preview_frame': pframe,
        'frame_start': f0,
        'frame_end': f1,
        'preview_png': str(preview_png),
        'frames_dir': str(out / 'frames'),
    }
    driver.write_text(_build_scene_driver_script(cfg), encoding='utf-8')

    cmd = [str(exe), '-b', '--factory-startup']
    if blend_path:
        cmd.append(blend_path)
    cmd.extend(['--python-exit-code', '1', '-P', str(driver)])

    env = {'OPENEDIT_BLENDER_PARAMS_JSON': json.dumps(params, ensure_ascii=False)} if params else None
    t0 = time.monotonic()
    done = _run_blender(cmd, timeout=_check_int(args.timeout, 'timeout', 10, 7200), cwd=out, env=env)
    if done.returncode != 0:
        tail = '\n'.join((done.stderr or done.stdout).splitlines()[-20:])
        raise RuntimeError(f'Blender render failed (exit {done.returncode}): {tail}')
    markers = _extract_json_lines(done.stdout)
    engine_used = markers[-1].get('engine_used') if markers else None

    probe_info = None
    if not args.preview_only:
        probe_info = _encode_sequence_and_verify(
            out / 'frames', out_video, fps=fps, transparent=bool(args.transparent),
            preview_png=preview_png, preview_index=pframe - f0,
        )
    elif not preview_png.is_file():
        raise RuntimeError(f'Blender preview produced no PNG: {preview_png}')
    _verify_preview_png(preview_png, w, h, transparent=bool(args.transparent))

    result = {
        'status': 'passed',
        'blender_exe': str(exe),
        'engine_used': engine_used,
        'blend': blend_path,
        'script': script_path,
        'transparent': bool(args.transparent),
        'output': str(out_video or preview_png),
        'preview_png': str(preview_png),
        'width': w,
        'height': h,
        'fps': fps,
        'frames': 1 if args.preview_only else nframes,
        'pix_fmt': probe_info.get('pix_fmt') if probe_info else None,
        'has_alpha': bool(probe_info.get('has_alpha')) if probe_info else bool(args.transparent),
        'strict_decode': 'passed' if probe_info else 'preview_png_verified',
        'sha256': file_hash.sha256(out_video or preview_png),
        'elapsed_seconds': round(time.monotonic() - t0, 3),
    }
    core.write_json(out / 'result.json', result)
    return result


def cmd_render_glb(args):
    mesh_path = _resolve_local_file(args.mesh, Path.cwd(), 'mesh', _GLB_EXTS)
    hdri_spec = _validate_hdri_value(args.hdri, Path.cwd(), 'render-glb')
    w = _check_int(args.width, 'width', 64, 7680)
    h = _check_int(args.height, 'height', 64, 4320)
    if args.draft:
        w, h = _scale_dimensions(w, h, 'half')
    fps = float(core.number(args.fps, 'fps', 1, 120))
    nframes, _ = _resolve_frame_budget(args, fps)
    samples = min(_check_int(args.samples, 'samples', 1, 4096), 16 if args.draft else 4096)
    transparent = (args.backdrop == 'transparent')

    out_resolved = runtime_paths.external_directory(args.out, 'out')
    if not args.dry_run and out_resolved.exists():
        raise ValueError(f'Output directory already exists (pass a new directory): {out_resolved}')

    exe = runtime_paths.discover_blender_exe()
    if args.mode == 'preview':
        out_file = out_resolved / 'preview.png'
    else:
        out_file = out_resolved / ('turntable_rgba.mov' if transparent else 'turntable.mp4')

    if args.dry_run:
        return {
            'status': 'dry_run',
            'blender_available': exe is not None,
            'blender_exe': str(exe) if exe else None,
            'mesh': mesh_path,
            'mode': args.mode,
            'backdrop': args.backdrop,
            'hdri': hdri_spec,
            'material': args.material,
            'engine': args.engine,
            'samples': samples,
            'width': w,
            'height': h,
            'fps': fps,
            'frames': 1 if args.mode == 'preview' else nframes,
            'planned_output': str(out_file),
        }

    if exe is None:
        raise ValueError('Blender (>=5.2) executable not found')
    hdri_path = _resolve_hdri_file(hdri_spec)
    out = core.new_directory(out_resolved)
    preview_png = out / 'preview.png'
    driver = out / '_blender_glb_driver.py'
    cfg = {
        'mesh': mesh_path,
        'hdri_path': str(hdri_path) if hdri_path else None,
        'backdrop': args.backdrop,
        'transparent': transparent,
        'material': args.material,
        'smooth': bool(args.smooth),
        'engine': args.engine,
        'samples': samples,
        'width': w,
        'height': h,
        'fps': fps,
        'mode': args.mode,
        'frames': nframes,
        'rot': [float(args.rot_x), float(args.rot_y), float(args.rot_z)],
        'camera': {
            'distance': float(args.camera_distance),
            'elevation': float(args.camera_elevation),
            'lens': float(args.lens),
        },
        'use_gpu': True,
        'preview_png': str(preview_png),
        'frames_dir': str(out / 'frames'),
    }
    driver.write_text(_build_glb_driver_script(cfg), encoding='utf-8')

    t0 = time.monotonic()
    done = _run_blender(
        [str(exe), '-b', '--factory-startup', '--python-exit-code', '1', '-P', str(driver)],
        timeout=_check_int(args.timeout, 'timeout', 10, 7200), cwd=out,
    )
    if done.returncode != 0:
        tail = '\n'.join((done.stderr or done.stdout).splitlines()[-20:])
        raise RuntimeError(f'Blender render-glb failed (exit {done.returncode}): {tail}')
    markers = _extract_json_lines(done.stdout)
    engine_used = markers[-1].get('engine_used') if markers else None

    probe_info = None
    if args.mode != 'preview':
        probe_info = _encode_sequence_and_verify(
            out / 'frames', out_file, fps=fps, transparent=transparent,
            preview_png=preview_png, preview_index=nframes // 2,
        )
    elif not preview_png.is_file():
        raise RuntimeError(f'Blender render-glb produced no PNG: {preview_png}')
    _verify_preview_png(preview_png, w, h, transparent=transparent)

    prov_entry = {
        'provider': 'local_blender',
        'generator': f'blender-local ({engine_used or args.engine})',
        'pipeline': 'openedit-blender-render-glb',
        'render_mode': args.mode,
        'hdri': hdri_spec,
        'backdrop': args.backdrop,
        'material': args.material,
        'source_mesh': mesh_path,
        'source_mesh_sha256': file_hash.sha256(mesh_path),
        'local_path': str(out_file),
        'sha256': file_hash.sha256(out_file),
        'media_probe': dict(core.probe(out_file), path=str(out_file)),
        'license': (
            f'self_created_with_{HDRI_PRESETS[hdri_spec]["license"]}'
            if hdri_spec in HDRI_PRESETS else 'self_created_local_blender'
        ),
        'license_verification': 'agent_review_recorded',
        'rights_clearance': 'self_created_cc0' if hdri_spec in HDRI_PRESETS else 'self_created_local',
        'reviewed_at': int(time.time()),
    }
    prov_path = out_file.with_name(out_file.name + '.provenance.json')
    core.write_json(prov_path, prov_entry)

    result = {
        'status': 'passed',
        'blender_exe': str(exe),
        'engine_used': engine_used,
        'mesh': mesh_path,
        'mode': args.mode,
        'backdrop': args.backdrop,
        'hdri': hdri_spec,
        'material': args.material,
        'transparent': transparent,
        'output': str(out_file),
        'preview_png': str(preview_png),
        'provenance': str(prov_path),
        'width': w,
        'height': h,
        'fps': fps,
        'frames': 1 if args.mode == 'preview' else nframes,
        'pix_fmt': probe_info.get('pix_fmt') if probe_info else None,
        'has_alpha': bool(probe_info.get('has_alpha')) if probe_info else transparent,
        'strict_decode': 'passed' if probe_info else 'preview_png_verified',
        'sha256': prov_entry['sha256'],
        'elapsed_seconds': round(time.monotonic() - t0, 3),
    }
    core.write_json(out / 'result.json', result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_st = sub.add_parser('status', help='Check local Blender (>=5.2) and EL4CTEO/blender-skills availability')
    p_st.add_argument('--probe-gpu', action='store_true', help='Run Cycles GPU probe inside Blender')

    p_sk = sub.add_parser('skills', help='List or search isolated EL4CTEO/blender-skills')
    p_sk.add_argument('--query', help='Space-separated search keywords')
    p_sk.add_argument('--limit', type=int, default=30)

    p_rd = sub.add_parser('read-skill', help='Read one Blender skill SKILL.md or reference doc on demand')
    p_rd.add_argument('--name', required=True, help='Skill name (e.g. blender-lighting-lookdev)')
    p_rd.add_argument('--reference', help='Optional reference doc stem under references/')
    p_rd.add_argument('--max-chars', type=int, default=24000)

    p_ex = sub.add_parser('exec', help='Execute a Blender Python script or blender-skills script headlessly')
    p_ex.add_argument('--skill', help='Skill directory name (e.g. blender-core)')
    p_ex.add_argument('--script', required=True, help='Script filename in skill or local .py path')
    p_ex.add_argument('--blend', help='Optional input .blend file')
    p_ex.add_argument('--save', help='Optional output .blend file passed via --save')
    p_ex.add_argument('--args-json', help='JSON array or object of script CLI arguments')
    p_ex.add_argument('--timeout', type=int, default=300)
    p_ex.add_argument('--dry-run', action='store_true')

    p_rn = sub.add_parser('render', help='Render a .blend or .py scene to ProRes 4444 RGBA .mov or CFR MP4')
    p_rn.add_argument('--blend', help='Input .blend scene file')
    p_rn.add_argument('--script', help='Input Blender Python scene script (.py)')
    p_rn.add_argument('--out', required=True, help='New output directory outside engine/Skills')
    p_rn.add_argument('--width', type=int, default=1920)
    p_rn.add_argument('--height', type=int, default=1080)
    p_rn.add_argument('--fps', type=float, default=30.0)
    p_rn.add_argument('--duration', type=float)
    p_rn.add_argument('--frames', type=int)
    p_rn.add_argument('--frame-start', type=int, default=1)
    p_rn.add_argument('--engine', choices=ENGINES, default='auto')
    p_rn.add_argument('--samples', type=int, default=32)
    p_rn.add_argument('--transparent', action=argparse.BooleanOptionalAction, default=True)
    p_rn.add_argument('--preview-frame', type=int)
    p_rn.add_argument('--preview-only', action='store_true')
    p_rn.add_argument('--draft', action='store_true')
    p_rn.add_argument('--params-json', help='JSON object passed via OPENEDIT_BLENDER_PARAMS_JSON')
    p_rn.add_argument('--timeout', type=int, default=600)
    p_rn.add_argument('--dry-run', action='store_true')

    p_gb = sub.add_parser('render-glb', help='Render a .glb/.gltf (e.g. from colab-3d) with studio HDRI or transparent backdrop')
    p_gb.add_argument('--mesh', required=True, help='Path to .glb/.gltf mesh')
    p_gb.add_argument('--out', required=True, help='New output directory outside engine/Skills')
    p_gb.add_argument('--mode', choices=GLB_MODES, default='preview')
    p_gb.add_argument('--backdrop', choices=BACKDROPS, default='transparent')
    p_gb.add_argument('--hdri', default='studio_small_09', help='HDRI preset name, "none", or local .hdr/.exr path')
    p_gb.add_argument('--material', choices=MATERIAL_PRESETS, default='keep')
    p_gb.add_argument('--smooth', action=argparse.BooleanOptionalAction, default=True)
    p_gb.add_argument('--engine', choices=ENGINES, default='auto')
    p_gb.add_argument('--samples', type=int, default=32)
    p_gb.add_argument('--width', type=int, default=1920)
    p_gb.add_argument('--height', type=int, default=1080)
    p_gb.add_argument('--fps', type=float, default=30.0)
    p_gb.add_argument('--duration', type=float)
    p_gb.add_argument('--frames', type=int)
    p_gb.add_argument('--rot-x', type=float, default=0.0)
    p_gb.add_argument('--rot-y', type=float, default=0.0)
    p_gb.add_argument('--rot-z', type=float, default=0.0)
    p_gb.add_argument('--camera-distance', type=float, default=6.2)
    p_gb.add_argument('--camera-elevation', type=float, default=0.75)
    p_gb.add_argument('--lens', type=float, default=52.0)
    p_gb.add_argument('--draft', action='store_true')
    p_gb.add_argument('--timeout', type=int, default=600)
    p_gb.add_argument('--dry-run', action='store_true')

    args = parser.parse_args(argv)
    dispatch = {
        'status': cmd_status,
        'skills': cmd_skills,
        'read-skill': cmd_read_skill,
        'exec': cmd_exec,
        'render': cmd_render,
        'render-glb': cmd_render_glb,
    }
    core.emit(dispatch[args.command](args))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
