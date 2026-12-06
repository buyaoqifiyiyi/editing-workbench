#!/usr/bin/env python3
"""Optional Manim Community (MIT) math/science/algorithm animation renderer -> ProRes 4444 RGBA or CFR MP4."""
import argparse
import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

import file_hash
import runtime_core as core
import runtime_paths

_SCENE_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,127}$')
_HEX_COLOR_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_QUALITY_DIMS = {
    'l': (854, 480),
    'm': (1280, 720),
    'h': (1920, 1080),
    'k': (3840, 2160),
}
_TEX_CALLS = frozenset({'Tex', 'MathTex', 'TexTemplate', 'BulletedList', 'Title'})


def _inspect_scene_script(script_path, scene_name):
    """Parse a Manim Python file safely with AST and verify the requested Scene class exists."""
    target = Path(script_path).resolve()
    if not target.is_file():
        raise ValueError(f'Manim script not found: {target}')
    if target.suffix.lower() != '.py':
        raise ValueError(f'Manim script must be a .py file: {target}')
    source = target.read_text(encoding='utf-8-sig')
    try:
        tree = ast.parse(source, filename=str(target))
    except SyntaxError as exc:
        raise ValueError(f'Manim script has syntax error at line {exc.lineno}: {exc.msg}') from exc

    classes = [node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    if scene_name not in classes:
        found = ', '.join(classes) if classes else 'none'
        raise ValueError(f'Scene class {scene_name!r} not found in {target.name} (found: {found})')

    uses_tex = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else None)
            if name in _TEX_CALLS:
                uses_tex = True
                break
        elif isinstance(node, ast.Name) and node.id in _TEX_CALLS:
            uses_tex = True
            break

    return {
        'script': str(target),
        'scene': scene_name,
        'classes': classes,
        'uses_tex': uses_tex,
    }


def _manim_version(cli_path):
    if not cli_path:
        return None
    try:
        done = subprocess.run(
            [str(cli_path), '--version'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        text = (done.stdout or done.stderr or '').strip()
        return text.splitlines()[0] if text else None
    except Exception:
        return None


def cmd_status(_args):
    """Report Manim CLI and LaTeX availability plus isolated install hint."""
    cli = runtime_paths.discover_manim_cli()
    latex = runtime_paths.discover_latex_tools()
    can_tex = bool(latex['available'])
    return {
        'status': 'ready' if cli else 'unavailable',
        'available': cli is not None,
        'manim_cli': str(cli) if cli else None,
        'version': _manim_version(cli),
        'latex': latex,
        'can_render_tex': can_tex,
        'non_tex_note': 'Text, VGroup, Axes, NumberPlane, Graph, and Transform animations run without LaTeX.',
        'install_hint': (
            'python -m venv "%LOCALAPPDATA%\\OpenEditTools\\venvs\\manim" && '
            '"%LOCALAPPDATA%\\OpenEditTools\\venvs\\manim\\Scripts\\python.exe" -m pip install manim'
        ),
        'license': 'MIT',
    }


def _find_rendered_video(media_dir, preferred_exts):
    videos_dir = Path(media_dir) / 'videos'
    candidates = []
    search_root = videos_dir if videos_dir.is_dir() else Path(media_dir)
    for ext in preferred_exts:
        for path in sorted(search_root.rglob(f'*{ext}')):
            if path.is_file() and 'partial_movie_files' not in path.parts:
                candidates.append(path)
    if not candidates:
        raise RuntimeError(f'Manim finished without producing a video under {search_root}')
    return max(candidates, key=lambda p: p.stat().st_mtime)


def cmd_render(args):
    """Validate script, run Manim headless render (or dry-run), transcode, and verify strict decode."""
    if not _SCENE_NAME_RE.match(args.scene or ''):
        raise ValueError(f'Invalid scene class identifier: {args.scene!r}')
    if args.bg_color is not None:
        if not _HEX_COLOR_RE.match(args.bg_color):
            raise ValueError(f'--bg-color must be #RRGGBB, got: {args.bg_color!r}')
        if args.transparent:
            raise ValueError('--bg-color requires --no-transparent')

    w, h = _QUALITY_DIMS[args.quality]
    if args.width is not None:
        w = int(core.number(args.width, 'width', 64, 7680))
    if args.height is not None:
        h = int(core.number(args.height, 'height', 64, 4320))
    fps = float(core.number(args.fps, 'fps', 1, 120))
    timeout = int(core.number(args.timeout, 'timeout', 10, 3600))

    meta = _inspect_scene_script(args.script, args.scene)
    latex = runtime_paths.discover_latex_tools()
    warnings = []
    if meta['uses_tex'] and not latex['available']:
        warnings.append(
            'Script references Tex/MathTex, but LaTeX/dvisvgm were not found on PATH; '
            'install MiKTeX/TinyTeX or replace Tex/MathTex with Text/Unicode.'
        )

    out_resolved = runtime_paths.external_directory(args.out, 'out')
    if not args.dry_run and out_resolved.exists():
        raise ValueError(f'Output directory already exists (pass a new directory): {out_resolved}')

    cli = runtime_paths.discover_manim_cli()
    cli_bin = str(cli) if cli else 'manim'
    fps_str = str(int(round(fps))) if abs(fps - round(fps)) < 1e-6 else f'{fps:.6g}'
    media_dir = out_resolved / 'manim_media'
    manim_cmd = [
        cli_bin, 'render',
        '--disable_caching',
        '--fps', fps_str,
        '-r', f'{w},{h}',
        '--media_dir', str(media_dir),
        '--output_file', 'scene_raw',
    ]
    if args.transparent:
        manim_cmd.extend(['-t', '--format=mov'])
    else:
        manim_cmd.extend(['--format=mp4'])
        if args.bg_color:
            manim_cmd.extend(['--background_color', args.bg_color])
    manim_cmd.extend([meta['script'], args.scene])

    final_name = f'{args.scene}_rgba.mov' if args.transparent else f'{args.scene}.mp4'
    final_path = out_resolved / final_name

    if args.dry_run:
        return {
            'status': 'dry_run',
            'manim_available': cli is not None,
            'manim_cli': str(cli) if cli else None,
            'latex': latex,
            'script': meta['script'],
            'scene': args.scene,
            'uses_tex': meta['uses_tex'],
            'width': w,
            'height': h,
            'fps': fps,
            'transparent': bool(args.transparent),
            'bg_color': args.bg_color,
            'planned_command': manim_cmd,
            'planned_output': str(final_path),
            'warnings': warnings,
            'license': 'MIT',
        }

    if cli is None:
        raise ValueError(
            'Manim CLI not found; install into %LOCALAPPDATA%\\OpenEditTools\\venvs\\manim '
            '(pip install manim) or set OPENEDIT_MANIM_CLI'
        )
    if meta['uses_tex'] and not latex['available']:
        raise ValueError(
            'Script uses Tex/MathTex, which requires latex + dvisvgm on PATH; '
            'install MiKTeX/TinyTeX or rewrite labels with Manim Text().'
        )

    out = core.new_directory(out_resolved)
    t0 = time.monotonic()
    env = os.environ.copy()
    env.setdefault('PYTHONUTF8', '1')
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    done = subprocess.run(
        manim_cmd,
        capture_output=True, text=True, encoding='utf-8', errors='replace',
        timeout=timeout, env=env, cwd=str(out),
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if done.returncode != 0:
        raise RuntimeError(f'Manim render failed (exit {done.returncode}): {(done.stderr or done.stdout)[-2000:]}')

    preferred_exts = ('.mov', '.mp4', '.webm') if args.transparent else ('.mp4', '.mov')
    raw_video = _find_rendered_video(media_dir, preferred_exts)
    ffmpeg = core.tool('ffmpeg')

    if args.transparent:
        core.run([
            ffmpeg, '-y', '-v', 'error', '-i', str(raw_video),
            '-an', '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p12le',
            '-r', fps_str, str(final_path),
        ], timeout=timeout)
    else:
        core.run([
            ffmpeg, '-y', '-v', 'error', '-i', str(raw_video),
            '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18',
            '-r', fps_str, str(final_path),
        ], timeout=timeout)

    info = core.probe(final_path)
    if args.transparent and not info.get('has_alpha'):
        raise RuntimeError(f'Transcoded Manim output lacks alpha channel (pix_fmt={info.get("pix_fmt")})')
    core.run([ffmpeg, '-v', 'error', '-xerror', '-i', str(final_path), '-f', 'null', '-'], timeout=300)

    preview_png = out / 'preview_mid.png'
    dur = float(info.get('duration') or 0.0)
    seek = max(0.0, dur * 0.5)
    core.run([
        ffmpeg, '-y', '-v', 'error', '-ss', f'{seek:.3f}', '-i', str(final_path),
        '-frames:v', '1', '-pix_fmt', 'rgba', str(preview_png),
    ], timeout=120)

    result = {
        'status': 'passed',
        'script': meta['script'],
        'scene': args.scene,
        'transparent': bool(args.transparent),
        'raw_video': str(raw_video),
        'output': str(final_path),
        'preview_png': str(preview_png),
        'width': info.get('width'),
        'height': info.get('height'),
        'fps': info.get('fps'),
        'duration': dur,
        'pix_fmt': info.get('pix_fmt'),
        'has_alpha': bool(info.get('has_alpha')),
        'strict_decode': 'passed',
        'sha256': file_hash.sha256(final_path),
        'warnings': warnings,
        'elapsed_seconds': round(time.monotonic() - t0, 3),
        'license': 'MIT',
    }
    core.write_json(out / 'result.json', result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    sub.add_parser('status', help='Check local Manim CLI and LaTeX availability')

    p_render = sub.add_parser('render', help='Render a Manim Scene class to ProRes 4444 RGBA .mov or CFR MP4')
    p_render.add_argument('--script', required=True, help='Path to Python script containing a Manim Scene class')
    p_render.add_argument('--scene', required=True, help='Name of Scene class inside --script')
    p_render.add_argument('--out', required=True, help='New output directory outside engine/Skills')
    p_render.add_argument('--quality', choices=('l', 'm', 'h', 'k'), default='h')
    p_render.add_argument('--width', type=int)
    p_render.add_argument('--height', type=int)
    p_render.add_argument('--fps', type=float, default=30.0)
    p_render.add_argument('--transparent', action=argparse.BooleanOptionalAction, default=True)
    p_render.add_argument('--bg-color', help='Optional #RRGGBB background color (only with --no-transparent)')
    p_render.add_argument('--timeout', type=int, default=600)
    p_render.add_argument('--dry-run', action='store_true')

    args = parser.parse_args(argv)
    dispatch = {'status': cmd_status, 'render': cmd_render}
    result = dispatch[args.command](args)
    core.emit(result)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
