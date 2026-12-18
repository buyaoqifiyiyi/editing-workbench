"""Cross-workbench bridge between OpenEdit Video Workbench and Retouch Workbench (PS)."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

from craft_rpc import CraftMcpClient, extract_png_bytes
import effectcraft_backend
import runtime_core as core

SCHEMA_VERSION = 'workbench-handoff.v1'
VALID_IMPORT_MODES = ('composition', 'compositionLayerSizes', 'footage')
VALID_EXTRACT_INTENTS = ('cover_poster', 'i2v_keyframe', 'video_frame_retouch')


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _plugins_dir(explicit=None) -> Path:
    if explicit:
        return Path(os.path.expandvars(str(explicit))).expanduser().resolve()
    env = os.environ.get('OPENEDIT_PLUGINS_DIR', '').strip()
    if env:
        return Path(os.path.expandvars(env)).expanduser().resolve()
    return (Path.home() / '.gemini' / 'config' / 'plugins').resolve()


def _find_artcraft_cli(app_name: str, exe_stem: str, env_var: str) -> Path | None:
    """Locate an ArtCraft CLI executable via env var, user/system install dirs, or PATH."""
    explicit = os.environ.get(env_var, '').strip()
    if explicit:
        cand = Path(os.path.expandvars(explicit)).expanduser()
        if cand.is_file():
            return cand.resolve()

    exe_name = f'{exe_stem}.exe' if os.name == 'nt' else exe_stem
    local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
    candidates = [local_app / 'Programs' / 'ArtCraft' / app_name / exe_name]
    if os.name == 'nt':
        pf = Path(os.environ.get('ProgramFiles') or r'C:\Program Files')
        candidates.append(pf / 'ArtCraft' / app_name / exe_name)
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()

    which = shutil.which(exe_stem)
    return Path(which).resolve() if which else None


def _find_retouch_luts() -> list[str]:
    candidates = []
    env_repo = os.environ.get('RETOUCH_WORKBENCH_REPO', '').strip()
    if env_repo:
        candidates.append(Path(os.path.expandvars(env_repo)).expanduser() / 'resources' / 'luts')
    candidates.extend([
        Path.home() / '.agents' / 'skills' / 'retouch-workbench' / 'resources' / 'luts',
        Path('D:/ps/retouch-workbench/resources/luts'),
    ])
    for cand in candidates:
        if cand.is_dir():
            luts = sorted(cand.glob('*.cube'))
            if luts:
                return [str(p.resolve()) for p in luts]
    return []


def bridge_status(plugins_dir=None) -> dict:
    """Inspect local Retouch Workbench plugin, Python venv, ArtCraft CLIs, and LUT presets."""
    plug_root = _plugins_dir(plugins_dir)
    retouch_plugin = plug_root / 'retouch-workbench' / 'plugin.json'
    plugin_ver = None
    if retouch_plugin.is_file():
        try:
            plugin_ver = json.loads(retouch_plugin.read_text(encoding='utf-8')).get('version')
        except (OSError, ValueError):
            plugin_ver = None
    local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
    retouch_py = local_app / 'RetouchTools' / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    pc_cli = _find_artcraft_cli('PhotoCraft', 'photocraft-cli', 'PHOTOCRAFT_CLI')
    lc_cli = _find_artcraft_cli('LightCraft', 'lightcraft-cli', 'LIGHTCRAFT_CLI')
    return {
        'ok': True,
        'retouch_plugin_installed': retouch_plugin.is_file(),
        'retouch_plugin_version': plugin_ver,
        'retouch_python': str(retouch_py) if retouch_py.is_file() else None,
        'photocraft_cli': str(pc_cli) if pc_cli is not None else None,
        'lightcraft_cli': str(lc_cli) if lc_cli is not None else None,
        'cinema_luts': _find_retouch_luts(),
        'ready': bool(retouch_py.is_file() and pc_cli is not None),
    }


def extract_frame_for_retouch(
    video_path: str | Path,
    time_seconds: float,
    out_dir: str | Path,
    *,
    intent: str = 'cover_poster',
    notes: str = '',
) -> dict:
    """Extract a lossless PNG frame from a video and emit a video_to_retouch handoff manifest."""
    if intent not in VALID_EXTRACT_INTENTS:
        raise ValueError(f'Invalid intent: {intent!r}; choose from {VALID_EXTRACT_INTENTS}')
    if time_seconds < 0:
        raise ValueError('time_seconds must be non-negative')

    src = Path(video_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f'Video not found: {src}')

    probe = core.run([
        core.tool('ffprobe'),
        '-v', 'error',
        '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height,r_frame_rate,pix_fmt',
        '-show_entries', 'format=duration',
        '-of', 'json',
        str(src),
    ])
    meta = json.loads(probe.stdout or '{}')
    stream = (meta.get('streams') or [{}])[0]

    out_root = Path(out_dir).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    frame_path = out_root / 'frame_source.png'
    core.run([
        core.tool('ffmpeg'),
        '-y',
        '-ss', f'{float(time_seconds):.6f}',
        '-i', str(src),
        '-frames:v', '1',
        '-pix_fmt', 'rgb24',
        str(frame_path),
    ])
    if not frame_path.is_file():
        raise RuntimeError(f'FFmpeg did not create frame output: {frame_path}')

    handoff_id = f'video-{uuid4().hex[:12]}'
    manifest = {
        'schemaVersion': SCHEMA_VERSION,
        'handoffId': handoff_id,
        'createdAt': _now_iso(),
        'direction': 'video_to_retouch',
        'sourceWorkbench': 'editing-workbench',
        'targetWorkbench': 'retouch-workbench',
        'intent': intent,
        'assets': {
            'primaryImage': str(frame_path),
            'sourceVideo': str(src),
        },
        'metadata': {
            'timeSeconds': float(time_seconds),
            'width': stream.get('width'),
            'height': stream.get('height'),
            'rFrameRate': stream.get('r_frame_rate'),
            'pixFmt': stream.get('pix_fmt'),
            'notes': notes,
        },
    }
    manifest_path = out_root / 'handoff-manifest.json'
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {
        'ok': True,
        'manifest_path': str(manifest_path),
        'frame_path': str(frame_path),
        'manifest': manifest,
    }


def _validate_incoming_manifest(manifest_path: str | Path) -> dict:
    mpath = Path(manifest_path).expanduser().resolve()
    if not mpath.is_file():
        raise FileNotFoundError(f'Manifest not found: {mpath}')
    data = json.loads(mpath.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or data.get('schemaVersion') != SCHEMA_VERSION:
        raise ValueError(f'Expected schemaVersion={SCHEMA_VERSION}')
    assets = data.get('assets')
    if not isinstance(assets, dict) or not assets:
        raise ValueError('Manifest assets must be a non-empty object')
    resolved_assets = {}
    for key, val in assets.items():
        if val is None:
            continue
        p = Path(str(val)).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f'Referenced asset missing ({key}): {p}')
        resolved_assets[key] = str(p)
    if not resolved_assets:
        raise ValueError('Manifest contains no valid assets')
    return {**data, 'assets': resolved_assets}


def _extract_comp_name(imported_res: dict, comp_res: dict, pcraft_path: Path) -> str:
    if isinstance(comp_res, dict) and isinstance(comp_res.get('name'), str) and comp_res['name']:
        return comp_res['name']
    if isinstance(imported_res, dict) and isinstance(imported_res.get('comps'), list) and imported_res['comps']:
        first = imported_res['comps'][0]
        if isinstance(first, dict) and isinstance(first.get('name'), str):
            return first['name']
        if isinstance(first, str):
            return first
    return pcraft_path.stem


def import_handoff(
    manifest_path: str | Path,
    out_dir: str | Path,
    *,
    import_as: str = 'composition',
    render_overlay: bool = False,
    duration: float = 4.0,
    fps: float = 25.0,
) -> dict:
    """Import retouch-workbench handoff assets into EffectCraft/FilmCraft-ready artifacts."""
    if import_as not in VALID_IMPORT_MODES:
        raise ValueError(f'Invalid import_as: {import_as!r}; choose from {VALID_IMPORT_MODES}')

    manifest = _validate_incoming_manifest(manifest_path)
    assets = manifest['assets']
    out_root = Path(out_dir).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    ec_report = None
    overlay_mov = None
    if 'pcraftProject' in assets:
        pcraft_path = Path(assets['pcraftProject'])
        ec_cli = effectcraft_backend.find_cli()
        ecproj_path = out_root / f'{pcraft_path.stem}.ecproj'
        preview_png = out_root / f'{pcraft_path.stem}_preview.png'

        with CraftMcpClient([ec_cli, 'mcp']) as client:
            imported = client.call_tool(
                'execute_command',
                {
                    'command': 'file.import',
                    'params': {'paths': [str(pcraft_path)], 'importAs': import_as, 'newComp': True},
                },
            )
            if isinstance(imported, dict) and imported.get('errors'):
                raise RuntimeError(f'EffectCraft PhotoCraft import errors: {imported["errors"]}')
            comp = client.call_tool('get_comp', {})
            comp_name = _extract_comp_name(imported if isinstance(imported, dict) else {}, comp if isinstance(comp, dict) else {}, pcraft_path)
            preview = client.call_tool('render_preview', {'time': 0})
            preview_png.write_bytes(extract_png_bytes(preview))

            if render_overlay:
                overlay_mov = out_root / f'{pcraft_path.stem}_overlay.mov'
                queued = client.call_tool(
                    'execute_command',
                    {
                        'command': 'renderQueue.add',
                        'params': {
                            'comp': comp_name,
                            'format': 'prores',
                            'output': str(overlay_mov),
                            'timeSpan': 'custom',
                            'start': 0.0,
                            'end': float(duration),
                            'proresProfile': '4444',
                            'audio': 'off',
                            'channels': 'rgba',
                        },
                    },
                )
                rendered = client.call_tool('execute_command', {'command': 'renderQueue.render', 'params': {'wait': True}})
                if isinstance(rendered, dict) and rendered.get('failed'):
                    raise RuntimeError(f'EffectCraft ProRes 4444 render failed: {rendered}')

            client.call_tool('save_project', {'path': str(ecproj_path)})

        if overlay_mov is not None:
            core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(overlay_mov), '-f', 'null', '-'])
            probe = core.run([
                core.tool('ffprobe'),
                '-v', 'error',
                '-select_streams', 'v:0',
                '-show_entries', 'stream=pix_fmt,codec_name,width,height',
                '-of', 'json',
                str(overlay_mov),
            ])
            stream_info = (json.loads(probe.stdout or '{}').get('streams') or [{}])[0]
            if stream_info.get('pix_fmt') != 'yuva444p12le':
                raise RuntimeError(f'Expected yuva444p12le ProRes 4444 alpha stream, got {stream_info}')

        layers = [layer.get('name') for layer in (comp.get('layers') or [])] if isinstance(comp, dict) else []
        ec_report = {
            'ecproj': str(ecproj_path),
            'comp_name': comp_name,
            'import_as': import_as,
            'layers': layers,
            'warnings': imported.get('warnings', []) if isinstance(imported, dict) else [],
            'preview_png': str(preview_png),
            'overlay_mov': str(overlay_mov) if overlay_mov else None,
        }

    snippets: dict = {}
    if overlay_mov is not None:
        snippets['overlay'] = {
            'path': str(overlay_mov),
            'kind': 'prores4444_rgba',
            'start': 0.0,
            'duration': float(duration),
        }
    elif 'subjectRgba' in assets:
        snippets['subject_rgba_overlay'] = {'path': assets['subjectRgba'], 'kind': 'image_rgba'}
    if 'primaryImage' in assets:
        snippets['primary_clip_or_i2v_first_frame'] = {'path': assets['primaryImage']}
    if 'lutCube' in assets:
        snippets['lut'] = {'path': assets['lutCube'], 'intensity': 0.85}

    report = {
        'ok': True,
        'handoffId': manifest['handoffId'],
        'intent': manifest['intent'],
        'assets': assets,
        'effectcraft': ec_report,
        'edit_plan_snippets': snippets,
    }
    report_path = out_root / 'video-import-report.json'
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {**report, 'report_path': str(report_path)}


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_st = sub.add_parser('status', help='Probe Retouch Workbench companion availability and LUT presets')
    p_st.add_argument('--plugins-dir')

    p_ext = sub.add_parser('extract-frame', help='Extract a lossless frame from video and write video_to_retouch manifest')
    p_ext.add_argument('--video', required=True)
    p_ext.add_argument('--time', required=True, type=float)
    p_ext.add_argument('--out-dir', required=True)
    p_ext.add_argument('--intent', default='cover_poster', choices=list(VALID_EXTRACT_INTENTS))
    p_ext.add_argument('--notes', default='')

    p_imp = sub.add_parser('import-handoff', help='Import retouch-workbench handoff manifest into EffectCraft/FilmCraft assets')
    p_imp.add_argument('--manifest', required=True)
    p_imp.add_argument('--out-dir', required=True)
    p_imp.add_argument('--import-as', default='composition', choices=list(VALID_IMPORT_MODES))
    p_imp.add_argument('--render-overlay', action='store_true')
    p_imp.add_argument('--duration', type=float, default=4.0)
    p_imp.add_argument('--fps', type=float, default=25.0)

    args = parser.parse_args(argv)
    if args.subcommand == 'status':
        res = bridge_status(args.plugins_dir)
    elif args.subcommand == 'extract-frame':
        res = extract_frame_for_retouch(args.video, args.time, args.out_dir, intent=args.intent, notes=args.notes)
    else:
        res = import_handoff(
            args.manifest,
            args.out_dir,
            import_as=args.import_as,
            render_overlay=args.render_overlay,
            duration=args.duration,
            fps=args.fps,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
