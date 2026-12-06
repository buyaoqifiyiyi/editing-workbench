#!/usr/bin/env python3
"""Meta SAM 2 (Apache-2.0) arbitrary-object video segmentation, ProRes 4444 matte & centroid tracking."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import cv2
import numpy as np
from PIL import Image

import editor
import file_hash
import runtime_core as core
import runtime_paths

_NO_WIN = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
_WORKER_SCRIPT = Path(__file__).resolve().with_name('sam2_worker.py')

MODEL_CONFIGS = {
    'tiny': 'configs/sam2.1/sam2.1_hiera_t.yaml',
    'small': 'configs/sam2.1/sam2.1_hiera_s.yaml',
    'base_plus': 'configs/sam2.1/sam2.1_hiera_b+.yaml',
    'large': 'configs/sam2.1/sam2.1_hiera_l.yaml',
}


def _infer_model_size(ckpt_path, requested_size):
    if requested_size:
        return requested_size
    name = Path(ckpt_path).name.lower() if ckpt_path else ''
    for tag, key in (('large', 'large'), ('_l.', 'large'), ('base_plus', 'base_plus'), ('_b+.', 'base_plus'),
                     ('small', 'small'), ('_s.', 'small'), ('tiny', 'tiny'), ('_t.', 'tiny')):
        if tag in name:
            return key
    return 'tiny'


def _parse_points(raw_points, width, height):
    if not raw_points:
        return None
    text = str(raw_points).strip()
    if not text:
        return None
    parsed = []
    if text.startswith('['):
        arr = json.loads(text)
        if not isinstance(arr, list) or not arr:
            raise ValueError('--points JSON must be a non-empty array of [x, y, label]')
        for item in arr:
            if not isinstance(item, (list, tuple)) or len(item) not in (2, 3):
                raise ValueError('Each point must be [x, y] or [x, y, label]')
            x, y = float(item[0]), float(item[1])
            lbl = int(item[2]) if len(item) == 3 else 1
            parsed.append((x, y, lbl))
    else:
        for chunk in text.split(';'):
            part = chunk.strip()
            if not part:
                continue
            if ':' in part:
                xy_part, lbl_part = part.split(':', 1)
                lbl = int(lbl_part.strip())
            else:
                xy_part, lbl = part, 1
            coords = [c.strip() for c in xy_part.split(',')]
            if len(coords) != 2:
                raise ValueError(f'Invalid --points segment {part!r}; expected x,y[:label]')
            parsed.append((float(coords[0]), float(coords[1]), lbl))
    if not parsed:
        raise ValueError('--points must contain at least one point')
    out = []
    for x, y, lbl in parsed:
        if not (math.isfinite(x) and math.isfinite(y)) or lbl not in (0, 1):
            raise ValueError('Point coordinates must be finite and labels must be 0 (bg) or 1 (fg)')
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f'Point ({x}, {y}) is outside video bounds {width}x{height}')
        out.append([round(x, 2), round(y, 2), lbl])
    return out


def _parse_box(raw_box, width, height):
    if raw_box is None:
        return None
    if len(raw_box) != 4:
        raise ValueError('--box requires 4 integers: X Y W H')
    x, y, w, h = [int(v) for v in raw_box]
    if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > width or y + h > height:
        raise ValueError(f'--box [{x}, {y}, {w}, {h}] must fit inside video bounds {width}x{height}')
    return [x, y, x + w, y + h], [x, y, w, h]


def _resolve_checkpoint(explicit=None):
    if explicit:
        cand = Path(os.path.expanduser(os.path.expandvars(str(explicit)))).resolve()
        if not cand.is_file():
            raise ValueError(f'SAM 2 checkpoint not found: {cand}')
        return cand
    found = runtime_paths.discover_model('sam2')
    if found is not None and found.is_file():
        return found
    raise ValueError(
        'SAM 2 checkpoint (.pt) not found; pass --model PATH, set OPENEDIT_SAM2_MODEL, '
        'or place sam2.1_hiera_tiny.pt under %LOCALAPPDATA%\\OpenEditTools\\models\\sam2\\.'
    )


def _run_worker(cmd):
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding='utf-8', errors='replace',
        timeout=1800, creationflags=_NO_WIN,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or '').strip()[-1500:]
        raise RuntimeError(f'SAM 2 worker failed (exit {proc.returncode}): {detail}')
    lines = [ln.strip() for ln in (proc.stdout or '').splitlines() if ln.strip()]
    for ln in reversed(lines):
        if ln.startswith('{'):
            return json.loads(ln)
    return {'status': 'passed'}


def _refine_mask(mask_u8, erode_px, dilate_px, feather_px):
    arr = np.asarray(mask_u8, dtype=np.uint8)
    if dilate_px > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate_px + 1, 2 * dilate_px + 1))
        arr = cv2.dilate(arr, k, iterations=1)
    if erode_px > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * erode_px + 1, 2 * erode_px + 1))
        arr = cv2.erode(arr, k, iterations=1)
    if feather_px > 0.0:
        ksize = int(math.ceil(feather_px * 3.0)) * 2 + 1
        arr = cv2.GaussianBlur(arr, (ksize, ksize), sigmaX=feather_px, sigmaY=feather_px)
    return arr


def _strict_decode(media_path):
    res = subprocess.run(
        [core.tool('ffmpeg'), '-hide_banner', '-v', 'error', '-xerror', '-i', str(media_path), '-f', 'null', '-'],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180, creationflags=_NO_WIN,
    )
    return 'passed' if res.returncode == 0 else 'failed', (res.stderr or '').strip()


def cmd_status(_args):
    py = runtime_paths.discover_sam2_python()
    ckpt = runtime_paths.discover_model('sam2')
    ckpt_ok = bool(ckpt is not None and ckpt.is_file())
    return {
        'status': 'ready' if (py and ckpt_ok) else 'unavailable',
        'available': bool(py and ckpt_ok),
        'worker_python': str(py) if py else None,
        'checkpoint': str(ckpt) if ckpt_ok else None,
        'checkpoint_bytes': ckpt.stat().st_size if ckpt_ok else None,
        'model_size': _infer_model_size(ckpt, None) if ckpt_ok else None,
        'license': 'Apache-2.0 (facebookresearch/sam2)',
        'install_hint': (
            'uv venv "%LOCALAPPDATA%\\OpenEditTools\\venvs\\sam2" --python 3.12 && '
            'uv pip install --python "%LOCALAPPDATA%\\OpenEditTools\\venvs\\sam2\\Scripts\\python.exe" '
            'torch torchvision --index-url https://download.pytorch.org/whl/cu128 && '
            'uv pip install --python "%LOCALAPPDATA%\\OpenEditTools\\venvs\\sam2\\Scripts\\python.exe" '
            '"git+https://github.com/facebookresearch/sam2.git"'
        ),
        'weights_hint': (
            'Place sam2.1_hiera_tiny.pt (or _small/_base_plus/_large.pt) under '
            '%LOCALAPPDATA%\\OpenEditTools\\models\\sam2\\'
        ),
    }


def cmd_segment(args):
    source = Path(os.path.expanduser(os.path.expandvars(str(args.input)))).resolve()
    if not source.is_file():
        raise ValueError(f'Input media not found: {source}')
    info = core.probe(source)
    if not info.get('has_video'):
        raise ValueError(f'Input has no video stream: {source}')
    width = int(info['width'])
    height = int(info['height'])
    fps = float(info.get('fps') or 30.0)
    src_dur = float(info.get('duration') or 0.0)
    if src_dur <= 0:
        raise ValueError(f'Invalid video duration for {source}: {src_dur}')

    start = core.number(args.start, 'start', 0.0, max(0.0, src_dur - 0.02))
    max_dur = max(0.02, src_dur - start)
    duration = core.number(args.duration, 'duration', 0.04, max_dur) if args.duration is not None else max_dur
    frame_idx = int(args.frame_idx)
    if frame_idx < 0:
        raise ValueError(f'--frame-idx must be >= 0, got {frame_idx}')

    points = _parse_points(args.points, width, height)
    box_info = _parse_box(args.box, width, height)
    if points is None and box_info is None:
        raise ValueError('SAM 2 segmentation requires at least one of --points or --box')
    box_xyxy, box_xywh = box_info if box_info is not None else (None, None)

    feather = core.number(args.feather, 'feather', 0.0, 32.0)
    dilate_px = int(core.number(args.dilate, 'dilate', 0, 32))
    erode_px = int(core.number(args.erode, 'erode', 0, 32))

    out_resolved = runtime_paths.external_directory(args.out, 'out')
    if not args.dry_run and out_resolved.exists():
        raise ValueError(f'Output directory already exists; choose a new directory: {out_resolved}')

    worker_py = runtime_paths.discover_sam2_python()
    ckpt = runtime_paths.discover_model('sam2') if not args.model else Path(os.path.expanduser(os.path.expandvars(str(args.model)))).resolve()
    model_size = _infer_model_size(ckpt, args.model_size)
    model_cfg = MODEL_CONFIGS[model_size]

    if args.dry_run:
        return {
            'status': 'passed',
            'dry_run': True,
            'operation': 'sam2',
            'input': str(source),
            'out': str(out_resolved),
            'start': round(start, 4),
            'duration': round(duration, 4),
            'frame_idx': frame_idx,
            'points': points,
            'box_xywh': box_xywh,
            'model_size': model_size,
            'model_cfg': model_cfg,
            'checkpoint': str(ckpt) if ckpt else None,
            'worker_python': str(worker_py) if worker_py else None,
            'planned_outputs': {
                'foreground_mov': str(out_resolved / 'foreground.mov'),
                'mask_mp4': str(out_resolved / 'mask.mp4'),
                'preview_overlay': str(out_resolved / 'preview_overlay.png'),
                'preview_alpha': str(out_resolved / 'preview_alpha.png'),
                'tracking_json': str(out_resolved / 'tracking.json') if args.export_tracking else None,
            },
            'license': 'Apache-2.0 (facebookresearch/sam2)',
        }

    if worker_py is None:
        raise ValueError(
            'Isolated SAM 2 Python environment was not found; install sam2 under '
            '%LOCALAPPDATA%\\OpenEditTools\\venvs\\sam2 or set OPENEDIT_SAM2_PYTHON.'
        )
    ckpt = _resolve_checkpoint(args.model)
    source_hash = file_hash.sha256(source)

    out_resolved.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='openedit-sam2-', dir=out_resolved.parent) as tmp_dir:
        tmp = Path(tmp_dir)
        frames_dir = tmp / 'frames'
        masks_dir = tmp / 'masks'
        stage = tmp / 'stage'
        frames_dir.mkdir()
        masks_dir.mkdir()
        stage.mkdir()

        ffmpeg = core.tool('ffmpeg')
        core.run([
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
            '-ss', f'{start:.6f}', '-t', f'{duration:.6f}', '-i', str(source),
            '-fps_mode', 'cfr', '-q:v', '2', str(frames_dir / '%05d.jpg'),
        ], timeout=300)
        # Ensure 0-based file names (`00000.jpg`..) expected by SAM 2
        extracted = sorted(frames_dir.glob('*.jpg'))
        if not extracted:
            raise RuntimeError('FFmpeg extracted zero video frames for SAM 2')
        if extracted[0].name == '00001.jpg':
            for old_p in extracted:
                num = int(old_p.stem) - 1
                old_p.rename(frames_dir / f'{num:05d}.jpg')
            extracted = sorted(frames_dir.glob('*.jpg'))

        if frame_idx >= len(extracted):
            raise ValueError(f'--frame-idx {frame_idx} exceeds extracted frame count {len(extracted)}')

        cmd = [
            str(worker_py), str(_WORKER_SCRIPT),
            '--frames-dir', str(frames_dir),
            '--model', str(ckpt),
            '--model-cfg', model_cfg,
            '--out-masks-dir', str(masks_dir),
            '--frame-idx', str(frame_idx),
            '--device', args.device,
        ]
        if points is not None:
            cmd.extend(['--points-json', json.dumps(points)])
        if box_xyxy is not None:
            cmd.extend(['--box-json', json.dumps(box_xyxy)])
        worker_meta = _run_worker(cmd)

        fg_mov = stage / 'foreground.mov'
        mask_mp4 = stage / 'mask.mp4'
        fps_str = f'{fps:.6g}'

        rgba_proc = subprocess.Popen(
            [
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-f', 'rawvideo', '-pix_fmt', 'rgba', '-s', f'{width}x{height}', '-r', fps_str, '-i', '-',
                '-c:v', 'prores_ks', '-profile:v', '4444', '-pix_fmt', 'yuva444p12le',
                str(fg_mov),
            ],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WIN,
        )
        mask_proc = subprocess.Popen(
            [
                ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
                '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{width}x{height}', '-r', fps_str, '-i', '-',
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p',
                str(mask_mp4),
            ],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WIN,
        )

        samples = []
        preview_written = False
        try:
            for idx, frame_path in enumerate(extracted):
                with Image.open(frame_path) as im:
                    rgb = np.asarray(im.convert('RGB'), dtype=np.uint8)
                m_path = masks_dir / f'{idx:05d}.png'
                if m_path.is_file():
                    with Image.open(m_path) as mim:
                        raw_m = np.asarray(mim.convert('L').resize((width, height), Image.NEAREST), dtype=np.uint8)
                else:
                    raw_m = np.zeros((height, width), dtype=np.uint8)
                alpha = _refine_mask(raw_m, erode_px, dilate_px, feather)

                rgba = np.dstack((rgb, alpha))
                rgba_proc.stdin.write(rgba.tobytes())
                mask_proc.stdin.write(alpha.tobytes())

                ys, xs = np.nonzero(alpha >= 128)
                t_sec = round(idx / fps, 6)
                if xs.size > 0:
                    x0, x1 = int(xs.min()), int(xs.max())
                    y0, y1 = int(ys.min()), int(ys.max())
                    bw, bh = (x1 - x0 + 1), (y1 - y0 + 1)
                    cx = round(float(xs.mean()), 2)
                    cy = round(float(ys.mean()), 2)
                    samples.append({
                        'time': t_sec,
                        'box': [x0, y0, bw, bh],
                        'center': [cx, cy],
                        'area_ratio': round(float(xs.size) / float(width * height), 5),
                    })

                if idx == frame_idx and not preview_written:
                    ov = rgb.astype(np.float32)
                    fg_bool = alpha >= 128
                    ov[fg_bool] = ov[fg_bool] * 0.65 + np.array([0.0, 210.0, 255.0], dtype=np.float32) * 0.35
                    ov_u8 = np.clip(ov, 0, 255).astype(np.uint8)
                    if box_xyxy is not None:
                        cv2.rectangle(ov_u8, (box_xyxy[0], box_xyxy[1]), (box_xyxy[2], box_xyxy[3]), (255, 220, 40), 2)
                    if points is not None:
                        for px, py, pl in points:
                            color = (60, 255, 110) if pl == 1 else (255, 70, 70)
                            cv2.circle(ov_u8, (int(round(px)), int(round(py))), 6, color, -1)
                    Image.fromarray(ov_u8, mode='RGB').save(stage / 'preview_overlay.png')
                    Image.fromarray(alpha, mode='L').save(stage / 'preview_alpha.png')
                    preview_written = True
        finally:
            for p in (rgba_proc, mask_proc):
                try:
                    if p.stdin:
                        p.stdin.close()
                except Exception:
                    pass
            _, err_fg = rgba_proc.communicate(timeout=300)
            _, err_mk = mask_proc.communicate(timeout=300)
            if rgba_proc.returncode != 0:
                raise RuntimeError(f'ProRes 4444 encode failed: {(err_fg or b"").decode("utf-8", "replace")}')
            if mask_proc.returncode != 0:
                raise RuntimeError(f'mask.mp4 encode failed: {(err_mk or b"").decode("utf-8", "replace")}')

        dec_fg, err_fg = _strict_decode(fg_mov)
        dec_mk, err_mk = _strict_decode(mask_mp4)
        if dec_fg != 'passed' or dec_mk != 'passed':
            raise RuntimeError(f'Strict decode failed: fg={err_fg}; mask={err_mk}')

        tracking_path = None
        if args.export_tracking:
            cov_start = samples[0]['time'] if samples else 0.0
            cov_end = round(len(extracted) / fps, 6)
            tracking_doc = {
                'schema_version': 1,
                'status': 'tracked' if samples else 'lost',
                'method': 'sam2_mask_centroid',
                'source': {
                    'path': str(source),
                    'sha256': source_hash,
                    'bytes': source.stat().st_size,
                    'width': width,
                    'height': height,
                },
                'samples': samples,
                'coverage_start': cov_start,
                'coverage_end': cov_end,
                'lost_at': None if samples else 0.0,
            }
            tracking_path = stage / 'tracking.json'
            editor.write_json(tracking_path, tracking_doc)

        shutil.copytree(stage, out_resolved)

    report = {
        'status': 'passed',
        'operation': 'sam2',
        'input': str(source),
        'source_sha256': source_hash,
        'out': str(out_resolved),
        'frames_processed': len(extracted),
        'tracked_samples': len(samples),
        'model_size': model_size,
        'model_cfg': model_cfg,
        'checkpoint': str(ckpt),
        'worker': worker_meta,
        'strict_decode': {'foreground_mov': dec_fg, 'mask_mp4': dec_mk},
        'artifacts': {
            'foreground_mov': str(out_resolved / 'foreground.mov'),
            'mask_mp4': str(out_resolved / 'mask.mp4'),
            'preview_overlay': str(out_resolved / 'preview_overlay.png'),
            'preview_alpha': str(out_resolved / 'preview_alpha.png'),
            'tracking_json': str(out_resolved / 'tracking.json') if args.export_tracking else None,
        },
        'license': 'Apache-2.0 (facebookresearch/sam2)',
    }
    editor.write_json(out_resolved / 'sam2-report.json', report)
    return report


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_st = sub.add_parser('status', help='Probe isolated SAM 2 environment and local checkpoints')
    p_st.set_defaults(func=cmd_status)

    p_seg = sub.add_parser('segment', help='Segment & track an arbitrary object -> ProRes 4444 matte + tracking.json')
    p_seg.add_argument('--input', required=True)
    p_seg.add_argument('--out', required=True)
    p_seg.add_argument('--points', default=None, help='Prompt points "x,y:1;x2,y2:0" or JSON [[x,y,1],...]')
    p_seg.add_argument('--box', type=int, nargs=4, default=None, metavar=('X', 'Y', 'W', 'H'))
    p_seg.add_argument('--frame-idx', type=int, default=0)
    p_seg.add_argument('--start', type=float, default=0.0)
    p_seg.add_argument('--duration', type=float, default=None)
    p_seg.add_argument('--model', default=None, help='Path to sam2.1_hiera_*.pt checkpoint')
    p_seg.add_argument('--model-size', choices=tuple(MODEL_CONFIGS), default=None)
    p_seg.add_argument('--feather', type=float, default=1.0)
    p_seg.add_argument('--dilate', type=int, default=0)
    p_seg.add_argument('--erode', type=int, default=0)
    p_seg.add_argument('--export-tracking', action=argparse.BooleanOptionalAction, default=True)
    p_seg.add_argument('--device', choices=('auto', 'cuda', 'cpu'), default='auto')
    p_seg.add_argument('--dry-run', action='store_true')
    p_seg.set_defaults(func=cmd_segment)

    args = parser.parse_args(argv)
    try:
        res = args.func(args)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=1))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
