#!/usr/bin/env python3
"""Optional Google Colab GPU (google-colab-cli) cloud super-resolution (Real-ESRGAN / SeedVR2) + provenance."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import editor
import file_hash
import media_prep
import runtime_paths

SR_MODELS = {
    'realesrgan_x4': {
        'backend': 'realesrgan',
        'label': 'Real-ESRGAN x4plus (general photoreal/video 4x)',
        'native_scale': 4,
        'default_gpu': 'T4',
        'weight_name': 'RealESRGAN_x4plus.pth',
        'weight_url': 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth',
        'license': 'BSD-3-Clause (xinntao/Real-ESRGAN) + MIT (spandrel)',
    },
    'realesrgan_x2': {
        'backend': 'realesrgan',
        'label': 'Real-ESRGAN x2plus (general photoreal/video 2x, sharp & fast)',
        'native_scale': 2,
        'default_gpu': 'T4',
        'weight_name': 'RealESRGAN_x2plus.pth',
        'weight_url': 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.1/RealESRGAN_x2plus.pth',
        'license': 'BSD-3-Clause (xinntao/Real-ESRGAN) + MIT (spandrel)',
    },
    'realesrgan_general_x4v3': {
        'backend': 'realesrgan',
        'label': 'Real-ESRGAN General x4 v3 (SRVGGNetCompact, fast 1080p->4K video SR on T4)',
        'native_scale': 4,
        'default_gpu': 'T4',
        'weight_name': 'realesr-general-x4v3.pth',
        'weight_url': 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth',
        'license': 'BSD-3-Clause (xinntao/Real-ESRGAN) + MIT (spandrel)',
    },
    'anime_6b': {
        'backend': 'realesrgan',
        'label': 'Real-ESRGAN x4plus Anime 6B (clean anime/illustration 4x)',
        'native_scale': 4,
        'default_gpu': 'T4',
        'weight_name': 'RealESRGAN_x4plus_anime_6B.pth',
        'weight_url': 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth',
        'license': 'BSD-3-Clause (xinntao/Real-ESRGAN) + MIT (spandrel)',
    },
    'anime_video': {
        'backend': 'realesrgan',
        'label': 'Real-ESRGAN AnimeVideo v3 (fast anime video 4x)',
        'native_scale': 4,
        'default_gpu': 'T4',
        'weight_name': 'realesr-animevideov3.pth',
        'weight_url': 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth',
        'license': 'BSD-3-Clause (xinntao/Real-ESRGAN) + MIT (spandrel)',
    },
    'seedvr2_3b': {
        'backend': 'seedvr2',
        'label': 'SeedVR2 3B FP8 (diffusion video/image detail reconstruction)',
        'default_gpu': 'L4',
        'dit_model': 'seedvr2_ema_3b_fp8_e4m3fn.safetensors',
        'default_resolution': 1080,
        'license': 'Apache-2.0 (numz/ComfyUI-SeedVR2_VideoUpscaler)',
    },
    'seedvr2_7b': {
        'backend': 'seedvr2',
        'label': 'SeedVR2 7B FP8 (heavy diffusion reconstruction for severely degraded clips)',
        'default_gpu': 'A100',
        'dit_model': 'seedvr2_ema_7b_fp8_e4m3fn.safetensors',
        'default_resolution': 1080,
        'license': 'Apache-2.0 (numz/ComfyUI-SeedVR2_VideoUpscaler)',
    },
}

DEFAULT_MODEL_FOR_BACKEND = {
    'realesrgan': 'realesrgan_x4',
    'seedvr2': 'seedvr2_3b',
}
COLAB_GPUS = ('T4', 'L4', 'A100', 'H100', 'G4')
DEFAULT_REVIEW_NOTE = (
    'Upscaled from local media on user Google Colab GPU (google-colab-cli); '
    'visual and rights review required before final release'
)
_SAFE_NAME_RE = re.compile(r'[^a-zA-Z0-9_-]+')


def _load_env_overrides():
    """Read optional HTTPS_PROXY / HTTP_PROXY from stock config without exposing secrets."""
    values = {}
    try:
        cfg = runtime_paths.stock_config()
    except ValueError:
        cfg = None
    if cfg and cfg.is_file():
        for line in cfg.read_text(encoding='utf-8-sig').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            key, _, val = stripped.partition('=')
            key = key.strip()
            if key in ('HTTPS_PROXY', 'HTTP_PROXY'):
                values[key] = val.strip().strip('"\'')
    env = os.environ.copy()
    for key in ('HTTPS_PROXY', 'HTTP_PROXY'):
        if not env.get(key) and values.get(key):
            env[key] = values[key]
    if env.get('HTTPS_PROXY') and not env.get('HTTP_PROXY'):
        env['HTTP_PROXY'] = env['HTTPS_PROXY']
    if env.get('HTTPS_PROXY') and not env.get('https_proxy'):
        env['https_proxy'] = env['HTTPS_PROXY']
    if env.get('HTTP_PROXY') and not env.get('http_proxy'):
        env['http_proxy'] = env['HTTP_PROXY']
    env.setdefault('PYTHONUTF8', '1')
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    env.setdefault('NO_COLOR', '1')
    return env


def _run_colab(cli_path, args, *, env, timeout=120, allow_exit_codes=(0,)):
    cmd = [str(cli_path)] + [str(a) for a in args]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if proc.returncode not in allow_exit_codes:
        detail = (proc.stderr or proc.stdout or '').strip()[-2000:]
        raise ValueError(f'colab failed (exit {proc.returncode}): {detail or "no output"}')
    return proc


def _require_cli(explicit=None):
    cli_path = runtime_paths.discover_colab_cli(explicit)
    if cli_path is None:
        raise ValueError(
            'google-colab-cli executable not found; install with `uv tool install google-colab-cli` '
            'or pass --cli / set OPENEDIT_COLAB_CLI'
        )
    return cli_path


def parse_usage(text):
    """Parse compute-unit balance, rate, and active assignments from `colab usage` output."""
    raw = (text or '').strip()
    balance = None
    rate = None
    active = None
    m_bal = re.search(r'Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units', raw, re.IGNORECASE)
    if m_bal:
        balance = float(m_bal.group(1))
    m_rate = re.search(r'Usage rate:\s*([0-9]+(?:\.[0-9]+)?)\s*/hr', raw, re.IGNORECASE)
    if m_rate:
        rate = float(m_rate.group(1))
    m_act = re.search(r'Active assignments:\s*(\d+)', raw, re.IGNORECASE)
    if m_act:
        active = int(m_act.group(1))
    return {
        'balance': balance,
        'usage_rate_per_hr': rate,
        'active_assignments': active,
        'raw': raw,
    }


def _sanitize_stem(name, fallback):
    cleaned = _SAFE_NAME_RE.sub('-', (name or '').strip()).strip('-_')
    return cleaned[:64] if cleaned else fallback


def _place(staged, destination):
    if destination.exists():
        raise FileExistsError(f'Output file already exists; choose a new --name or --out: {destination}')
    staged.rename(destination)


def write_provenance(
    staged,
    destination,
    *,
    expected_kind,
    sr_backend,
    sr_model,
    colab_gpu,
    source_media,
    source_sha256,
    source_range=None,
    scale=None,
    resolution=None,
    normalized_from=None,
    review_note=None,
):
    """Verify media via ffprobe and atomically write a .provenance.json sidecar."""
    destination = Path(destination).resolve()
    staged_path = Path(staged).resolve() if staged is not None else destination
    info = dict(editor.probe(staged_path), path=str(destination))
    if info['kind'] != expected_kind:
        raise ValueError(f'Upscaled media kind {info["kind"]} differs from expected {expected_kind}')
    note = (review_note or '').strip() or DEFAULT_REVIEW_NOTE
    digest = file_hash.sha256(staged_path)
    sidecar_path = destination.with_name(destination.name + '.provenance.json')
    if sidecar_path.exists():
        raise FileExistsError(f'Provenance sidecar already exists: {sidecar_path}')
    if staged is not None and destination.exists():
        raise FileExistsError(f'Output file already exists: {destination}')

    entry = {
        'provider': 'google_colab',
        'generator': 'google-colab-cli',
        'sr_backend': sr_backend,
        'sr_model': sr_model,
        'colab_gpu': colab_gpu,
        'source_media': str(source_media),
        'source_sha256': source_sha256,
        'local_path': str(destination),
        'sha256': digest,
        'media_probe': info,
        'license': 'derived_from_local_media_via_google_colab',
        'license_verification': 'agent_review_recorded',
        'attribution': f'Google Colab SR ({sr_backend}/{sr_model}, {colab_gpu})',
        'review_note': note,
        'reviewed_at': int(time.time()),
        'rights_clearance': 'not_a_legal_guarantee',
    }
    if source_range:
        entry['source_range'] = source_range
    if scale is not None:
        entry['scale'] = scale
    if resolution is not None:
        entry['target_resolution'] = resolution
    if normalized_from:
        entry['normalized_from'] = str(normalized_from)

    temp_sidecar = None
    try:
        with tempfile.NamedTemporaryFile(
            'w', encoding='utf-8', dir=destination.parent, prefix='.colab-prov-', suffix='.tmp', delete=False
        ) as handle:
            temp_sidecar = Path(handle.name)
            json.dump(entry, handle, ensure_ascii=False, indent=2)
        _place(temp_sidecar, sidecar_path)
    finally:
        if temp_sidecar is not None:
            temp_sidecar.unlink(missing_ok=True)

    if staged is not None:
        try:
            _place(staged_path, destination)
        except BaseException:
            sidecar_path.unlink(missing_ok=True)
            raise

    return {
        'media': str(destination),
        'provenance': str(sidecar_path),
        'kind': info['kind'],
        'sha256': digest,
        'probe': info,
    }


def _resolve_model_and_gpu(args):
    backend = getattr(args, 'backend', 'realesrgan') or 'realesrgan'
    model_id = getattr(args, 'model', None) or DEFAULT_MODEL_FOR_BACKEND[backend]
    if model_id not in SR_MODELS:
        raise ValueError(f'Unknown SR model: {model_id}')
    spec = SR_MODELS[model_id]
    if spec['backend'] != backend:
        raise ValueError(f'Model {model_id} belongs to backend {spec["backend"]}, not {backend}')
    gpu = getattr(args, 'gpu', None) or spec['default_gpu']
    return backend, model_id, spec, gpu


def _resolve_fallback_gpu(args, gpu, *, ephemeral):
    if not ephemeral:
        return None
    raw = getattr(args, 'fallback_gpu', None)
    if raw == 'none':
        return None
    if raw:
        return raw if raw != gpu else None
    return 'T4' if gpu != 'T4' else None


def _is_gpu_unavailable_error(detail):
    low = (detail or '').lower()
    return any(tok in low for tok in ('service unavailable', '503', 'unavailable', 'cannot connect to gpu', 'usage limit', 'quota'))


def _build_chunk_ranges(total_dur, base_start, chunk_seconds):
    step = float(chunk_seconds)
    ranges = []
    cur = 0.0
    while cur < total_dur - 1e-6:
        seg = min(step, total_dur - cur)
        if seg < 0.5 and ranges:
            prev_s, prev_d = ranges[-1]
            ranges[-1] = (prev_s, round(prev_d + seg, 6))
            break
        ranges.append((round(base_start + cur, 6), round(seg, 6)))
        cur += seg
    return ranges


def _concat_mp4_segments(segment_paths, out_path, temp_dir):
    concat_file = temp_dir / '_concat_chunks.txt'
    lines = [f"file '{Path(p).as_posix()}'" for p in segment_paths]
    concat_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    editor.run([
        editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'concat', '-safe', '0', '-i', str(concat_file),
        '-c', 'copy', '-movflags', '+faststart', str(out_path),
    ], timeout=300)


def build_realesrgan_script(
    *,
    kind,
    remote_input,
    remote_output,
    weight_name,
    weight_url,
    native_scale,
    requested_scale=None,
    tile=512,
):
    """Generate a pure-ASCII Python runner script for Real-ESRGAN via spandrel on Colab."""
    cfg = {
        'kind': kind,
        'remote_input': remote_input,
        'remote_output': remote_output,
        'weight_name': weight_name,
        'weight_url': weight_url,
        'native_scale': int(native_scale),
        'requested_scale': float(requested_scale) if requested_scale is not None else float(native_scale),
        'tile': int(tile),
    }
    cfg_json = json.dumps(cfg, ensure_ascii=True)
    return f"""import json
import os
import shutil
import subprocess
import sys
import urllib.request

CFG = json.loads({cfg_json!r})

def ensure_pkg(pkg):
    try:
        __import__(pkg)
        return
    except ImportError:
        pass
    if shutil.which("uv"):
        cmd = ["uv", "pip", "install", "--system", "-q", pkg]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "-q", pkg]
    subprocess.check_call(cmd)

ensure_pkg("spandrel")

import numpy as np
from PIL import Image
import torch
import torch.nn.functional as F
from spandrel import ModelLoader

if not torch.cuda.is_available():
    raise RuntimeError("Colab CUDA GPU not available")

cache_dir = "/content/sr_cache"
os.makedirs(cache_dir, exist_ok=True)
weight_path = os.path.join(cache_dir, CFG["weight_name"])
if not os.path.isfile(weight_path):
    print("Downloading weight:", CFG["weight_name"], flush=True)
    urllib.request.urlretrieve(CFG["weight_url"], weight_path)

descriptor = ModelLoader().load_from_file(weight_path)
model = descriptor.model.cuda().eval().half()

def upscale_rgb(arr, tile_size=512, overlap=32, target_hw=None):
    h, w, _ = arr.shape
    scale = CFG["native_scale"]
    tensor = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device="cuda", dtype=torch.float16) / 255.0
    if max(h, w) <= tile_size:
        with torch.no_grad():
            out = model(tensor)
    else:
        out = torch.zeros((1, 3, h * scale, w * scale), device="cuda", dtype=torch.float16)
        for y in range(0, h, tile_size):
            for x in range(0, w, tile_size):
                x0 = max(x - overlap, 0)
                y0 = max(y - overlap, 0)
                x1 = min(x + tile_size + overlap, w)
                y1 = min(y + tile_size + overlap, h)
                patch = tensor[:, :, y0:y1, x0:x1]
                with torch.no_grad():
                    patch_out = model(patch)
                ox0 = (x - x0) * scale
                oy0 = (y - y0) * scale
                ox1 = ox0 + (min(x + tile_size, w) - x) * scale
                oy1 = oy0 + (min(y + tile_size, h) - y) * scale
                out[:, :, y * scale:min(y + tile_size, h) * scale, x * scale:min(x + tile_size, w) * scale] = patch_out[:, :, oy0:oy1, ox0:ox1]
    out = out.float()
    if target_hw is not None and (out.shape[2], out.shape[3]) != target_hw:
        out = F.interpolate(out, size=target_hw, mode="bicubic", align_corners=False, antialias=True)
    res = out.squeeze(0).clamp(0, 1).mul(255.0).add(0.5).to(torch.uint8).permute(1, 2, 0).contiguous().cpu().numpy()
    return res

req_scale = CFG["requested_scale"]
nat_scale = CFG["native_scale"]

if CFG["kind"] == "image":
    img = Image.open(CFG["remote_input"]).convert("RGB")
    arr = np.asarray(img)
    target_hw = None
    if abs(req_scale - nat_scale) > 1e-3:
        tw = max(1, int(round(img.width * req_scale)))
        th = max(1, int(round(img.height * req_scale)))
        target_hw = (th, tw)
    out_arr = upscale_rgb(arr, tile_size=CFG["tile"], target_hw=target_hw)
    out_img = Image.fromarray(out_arr)
    out_img.save(CFG["remote_output"])
    print("COLAB_SR_DONE:" + json.dumps({{"width": out_img.width, "height": out_img.height}}), flush=True)
else:
    probe_raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate",
        "-of", "json", CFG["remote_input"]
    ], text=True)
    stream = json.loads(probe_raw)["streams"][0]
    w, h = int(stream["width"]), int(stream["height"])
    fps_expr = stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "30/1"
    if fps_expr == "0/0":
        fps_expr = stream.get("r_frame_rate") or "30/1"
    out_w = int(round(w * req_scale))
    out_h = int(round(h * req_scale))
    out_w -= out_w % 2
    out_h -= out_h % 2
    need_resize = abs(req_scale - nat_scale) > 1e-3 or (out_w != w * nat_scale) or (out_h != h * nat_scale)
    target_hw = (out_h, out_w) if need_resize else None
    dec = subprocess.Popen([
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-i", CFG["remote_input"], "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ], stdout=subprocess.PIPE)
    enc = subprocess.Popen([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{{out_w}}x{{out_h}}", "-r", fps_expr, "-i", "-",
        "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", "-movflags", "+faststart", CFG["remote_output"]
    ], stdin=subprocess.PIPE)
    frame_bytes = w * h * 3
    idx = 0
    while True:
        buf = dec.stdout.read(frame_bytes)
        if not buf or len(buf) < frame_bytes:
            break
        arr = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 3))
        out_arr = upscale_rgb(arr, tile_size=CFG["tile"], target_hw=target_hw)
        enc.stdin.write(out_arr.tobytes())
        idx += 1
        if idx % 15 == 0:
            print(f"Processed {{idx}} frames...", flush=True)
    enc.stdin.close()
    dec.wait()
    if dec.returncode != 0 or enc.wait() != 0:
        raise RuntimeError("FFmpeg encode/decode failed on Colab")
    print("COLAB_SR_DONE:" + json.dumps({{"width": out_w, "height": out_h, "frames": idx}}), flush=True)
"""


def build_seedvr2_script(
    *,
    kind,
    remote_input,
    remote_output,
    dit_model,
    resolution=1080,
    batch_size=5,
):
    """Generate a pure-ASCII Python runner script for SeedVR2 (ComfyUI-SeedVR2_VideoUpscaler) on Colab."""
    cfg = {
        'kind': kind,
        'remote_input': remote_input,
        'remote_output': remote_output,
        'dit_model': dit_model,
        'resolution': int(resolution),
        'batch_size': int(batch_size),
    }
    cfg_json = json.dumps(cfg, ensure_ascii=True)
    return f"""import glob
import json
import os
import shutil
import subprocess
import sys

CFG = json.loads({cfg_json!r})
repo_dir = "/content/sr_cache/seedvr2"
os.makedirs("/content/sr_cache", exist_ok=True)
if not os.path.isdir(os.path.join(repo_dir, ".git")):
    subprocess.check_call([
        "git", "clone", "--depth", "1",
        "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git", repo_dir
    ])

marker = os.path.join(repo_dir, ".deps_ready")
if not os.path.isfile(marker):
    req = os.path.join(repo_dir, "requirements.txt")
    if os.path.isfile(req):
        if shutil.which("uv"):
            subprocess.check_call(["uv", "pip", "install", "--system", "-q", "-r", req])
        else:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-r", req])
    open(marker, "w").close()

out_dir = "/content/sr_seedvr2_out_" + os.path.basename(CFG["remote_output"]).split(".")[0]
shutil.rmtree(out_dir, ignore_errors=True)
os.makedirs(out_dir, exist_ok=True)
out_fmt = "png" if CFG["kind"] == "image" else "mp4"
cmd = [
    sys.executable, os.path.join(repo_dir, "inference_cli.py"),
    CFG["remote_input"],
    "--output", out_dir,
    "--output_format", out_fmt,
    "--dit_model", CFG["dit_model"],
    "--resolution", str(CFG["resolution"]),
    "--batch_size", str(CFG["batch_size"]),
    "--vae_encode_tiled",
    "--vae_decode_tiled",
    "--color_correction", "lab",
]
subprocess.check_call(cmd, cwd=repo_dir)
candidates = sorted(glob.glob(os.path.join(out_dir, "**", f"*.{{out_fmt}}"), recursive=True))
if not candidates:
    raise RuntimeError("SeedVR2 produced no output file")
shutil.move(candidates[0], CFG["remote_output"])
print("COLAB_SR_DONE:" + json.dumps({{"output": CFG["remote_output"]}}), flush=True)
"""


def cmd_status(args):
    env = _load_env_overrides()
    cli_path = runtime_paths.discover_colab_cli(getattr(args, 'cli', None))
    result = {
        'installed': cli_path is not None,
        'cli_path': str(cli_path) if cli_path else None,
        'version': None,
        'https_proxy_configured': bool((env.get('HTTPS_PROXY') or '').strip()),
        'warnings': [],
    }
    if cli_path is None:
        result['warnings'].append('google-colab-cli is not installed; run `uv tool install google-colab-cli`.')
        return result

    ver_proc = _run_colab(cli_path, ['version'], env=env, timeout=30)
    result['version'] = (ver_proc.stdout or ver_proc.stderr).strip()

    if getattr(args, 'live', False):
        usage_proc = _run_colab(cli_path, ['usage'], env=env, timeout=60)
        result['usage'] = parse_usage(usage_proc.stdout)
        sess_proc = _run_colab(cli_path, ['sessions'], env=env, timeout=60)
        result['sessions'] = (sess_proc.stdout or sess_proc.stderr).strip()
    return result


def cmd_usage(args):
    env = _load_env_overrides()
    cli_path = _require_cli(getattr(args, 'cli', None))
    proc = _run_colab(cli_path, ['usage'], env=env, timeout=60)
    return {
        'status': 'ok',
        'cli_path': str(cli_path),
        **parse_usage(proc.stdout),
    }


def cmd_models(_args):
    return {
        'status': 'ok',
        'models': SR_MODELS,
        'gpus': list(COLAB_GPUS),
        'guidance': {
            'realesrgan': 'Fast & credit-saving on T4; best for general photos/videos (realesrgan_x2/x4) and anime (anime_6b/anime_video).',
            'seedvr2': 'Diffusion video/image detail restoration on L4/A100; best for severely blurry footage or low-res AI video.',
        },
    }


def _prepare_upload_clip(src_path, info, temp_dir, *, start=None, duration=None, clip_name='in_video_only.mp4'):
    kind = info['kind']
    if kind == 'image':
        staged = temp_dir / f'in{src_path.suffix.lower() or ".png"}'
        shutil.copy2(src_path, staged)
        return staged, None

    src_dur = float(info['duration'])
    if start is not None:
        start = float(editor.number(start, '--start', 0, src_dur))
    if duration is not None:
        duration = float(editor.number(duration, '--duration', 0.05, src_dur))
    if start is not None and duration is not None and start + duration > src_dur + 1e-6:
        raise ValueError(f'--start ({start}) + --duration ({duration}) exceeds input duration ({src_dur:.3f}s)')

    staged = temp_dir / clip_name
    can_stream_copy = (
        start is None
        and duration is None
        and src_path.suffix.lower() == '.mp4'
        and info.get('video_codec') == 'h264'
        and not info.get('vfr')
    )
    cmd = [editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y']
    if start is not None:
        cmd.extend(['-ss', f'{start:.6f}'])
    if duration is not None:
        cmd.extend(['-t', f'{duration:.6f}'])
    cmd.extend(['-i', str(src_path), '-an'])
    if can_stream_copy:
        cmd.extend(['-c:v', 'copy'])
    else:
        cmd.extend(['-c:v', 'libx264', '-preset', 'fast', '-crf', '14', '-pix_fmt', 'yuv420p'])
    cmd.extend(['-movflags', '+faststart', str(staged)])
    editor.run(cmd, timeout=300)
    source_range = {'start': start or 0.0, 'duration': duration if duration is not None else max(0.0, src_dur - (start or 0.0))}
    return staged, source_range


def _remux_local_audio(upscaled_vid, orig_vid, output_vid, *, start=None, duration=None):
    cmd = [editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-i', str(upscaled_vid)]
    if start is not None:
        cmd.extend(['-ss', f'{start:.6f}'])
    if duration is not None:
        cmd.extend(['-t', f'{duration:.6f}'])
    cmd.extend([
        '-i', str(orig_vid),
        '-map', '0:v:0', '-map', '1:a:0',
        '-c:v', 'copy', '-c:a', 'aac', '-ar', '48000', '-ac', '2', '-b:a', '192k',
        '-shortest', '-movflags', '+faststart', str(output_vid),
    ])
    editor.run(cmd, timeout=300)


def cmd_upscale(args):
    out_dir = runtime_paths.external_directory(args.out, '--out')
    src_path = Path(args.input).expanduser().resolve()
    info = editor.probe(src_path)
    kind = info.get('kind')
    if kind not in ('image', 'video'):
        raise ValueError(f'colab-sr supports image or video inputs, got {kind}: {src_path}')

    start = getattr(args, 'start', None)
    duration = getattr(args, 'duration', None)
    if kind == 'image' and (start is not None or duration is not None):
        raise ValueError('--start and --duration are only supported for video inputs')

    backend, model_id, spec, gpu = _resolve_model_and_gpu(args)
    scale = getattr(args, 'scale', None)
    resolution = getattr(args, 'resolution', None)
    if backend == 'realesrgan':
        if scale is not None:
            scale = float(editor.number(scale, '--scale', 1.0, 4.0))
        else:
            scale = float(spec['native_scale'])
    else:
        resolution = int(editor.number(resolution if resolution is not None else spec['default_resolution'], '--resolution', 360, 4320))

    max_upload_mb = int(editor.number(getattr(args, 'max_upload_mb', 48) or 48, '--max-upload-mb', 1, 512))
    chunk_seconds = getattr(args, 'chunk_seconds', None)
    if chunk_seconds is not None:
        chunk_seconds = float(editor.number(chunk_seconds, '--chunk-seconds', 2.0, 600.0))
        if kind != 'video':
            raise ValueError('--chunk-seconds is only supported for video inputs')

    ephemeral = not bool(getattr(args, 'session', None))
    requested_gpu = gpu
    fallback_gpu = _resolve_fallback_gpu(args, gpu, ephemeral=ephemeral)

    stem = _sanitize_stem(getattr(args, 'name', None), f'{src_path.stem}-{model_id}')
    out_ext = '.png' if kind == 'image' else '.mp4'
    final_path = out_dir / f'{stem}{out_ext}'
    sidecar_path = final_path.with_name(final_path.name + '.provenance.json')
    if final_path.exists() or sidecar_path.exists():
        raise FileExistsError(f'Target output or provenance already exists: {final_path}')

    env = _load_env_overrides()
    cli_path = runtime_paths.discover_colab_cli(getattr(args, 'cli', None))

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.colab-sr-', dir=out_dir) as temp:
        temp_dir = Path(temp)
        limit_bytes = max_upload_mb * 1024 * 1024
        tag = f'{int(time.time())}_{os.getpid()}'

        src_dur = float(info.get('duration') or 0.0) if kind == 'video' else 0.0
        base_start = float(start or 0.0)
        total_dur = float(duration) if duration is not None else max(0.0, src_dur - base_start)
        chunk_ranges = None
        if kind == 'video' and chunk_seconds is not None and total_dur > chunk_seconds + 1e-6:
            chunk_ranges = _build_chunk_ranges(total_dur, base_start, chunk_seconds)

        jobs = []
        if chunk_ranges:
            source_range = {'start': base_start, 'duration': total_dur}
            for ci, (c_start, c_dur) in enumerate(chunk_ranges):
                ufile, _ = _prepare_upload_clip(src_path, info, temp_dir, start=c_start, duration=c_dur, clip_name=f'in_chunk_{ci:03d}.mp4')
                if ufile.stat().st_size > limit_bytes:
                    raise ValueError(
                        f'Prepared upload chunk {ci} ({ufile.stat().st_size / (1024 * 1024):.1f} MiB) exceeds --max-upload-mb ({max_upload_mb} MiB); '
                        'lower --chunk-seconds or raise --max-upload-mb.'
                    )
                jobs.append((ufile, f'content/sr_in_{tag}_{ci:03d}{ufile.suffix.lower()}', f'content/sr_out_{tag}_{ci:03d}{out_ext}', temp_dir / f'dl_{ci:03d}{out_ext}'))
        else:
            upload_file, source_range = _prepare_upload_clip(src_path, info, temp_dir, start=start, duration=duration)
            if upload_file.stat().st_size > limit_bytes:
                raise ValueError(
                    f'Prepared upload clip ({upload_file.stat().st_size / (1024 * 1024):.1f} MiB) exceeds --max-upload-mb ({max_upload_mb} MiB); '
                    'trim a shorter segment with --start/--duration, set --chunk-seconds, or raise --max-upload-mb.'
                )
            jobs.append((upload_file, f'content/sr_in_{tag}{upload_file.suffix.lower()}', f'content/sr_out_{tag}{out_ext}', temp_dir / f'dl{out_ext}'))

        upload_bytes = sum(j[0].stat().st_size for j in jobs)
        session_name = getattr(args, 'session', None) or f'sr-{tag}'
        if getattr(args, 'dry_run', False):
            return {
                'status': 'dry_run',
                'cli_path': str(cli_path) if cli_path else None,
                'session': session_name,
                'ephemeral_session': ephemeral,
                'gpu': gpu,
                'fallback_gpu': fallback_gpu,
                'backend': backend,
                'model': model_id,
                'scale': scale if backend == 'realesrgan' else None,
                'resolution': resolution if backend == 'seedvr2' else None,
                'chunk_seconds': chunk_seconds,
                'chunks': len(jobs),
                'upload_bytes': upload_bytes,
                'source_range': source_range,
                'planned_output': str(final_path),
                'normalize': bool(getattr(args, 'normalize', False)),
            }

        cli_path = _require_cli(getattr(args, 'cli', None))
        warnings = []
        if ephemeral:
            new_args = ['new', '-s', session_name, '--gpu', gpu]
            if getattr(args, 'high_mem', False):
                new_args.append('--high-mem')
            try:
                _run_colab(cli_path, new_args, env=env, timeout=180)
            except ValueError as exc:
                if fallback_gpu and _is_gpu_unavailable_error(str(exc)):
                    fb_args = ['new', '-s', session_name, '--gpu', fallback_gpu]
                    if getattr(args, 'high_mem', False):
                        fb_args.append('--high-mem')
                    _run_colab(cli_path, fb_args, env=env, timeout=180)
                    warnings.append(f'Requested GPU {gpu} unavailable; fell back to {fallback_gpu}.')
                    gpu = fallback_gpu
                else:
                    raise

        stop_warning = None
        dl_parts = []
        try:
            for idx, (ufile, r_in_rel, r_out_rel, dl_part) in enumerate(jobs):
                r_in_abs = f'/{r_in_rel}'
                r_out_abs = f'/{r_out_rel}'
                if backend == 'realesrgan':
                    script_text = build_realesrgan_script(
                        kind=kind,
                        remote_input=r_in_abs,
                        remote_output=r_out_abs,
                        weight_name=spec['weight_name'],
                        weight_url=spec['weight_url'],
                        native_scale=spec['native_scale'],
                        requested_scale=scale,
                        tile=int(getattr(args, 'tile', 512) or 512),
                    )
                else:
                    script_text = build_seedvr2_script(
                        kind=kind,
                        remote_input=r_in_abs,
                        remote_output=r_out_abs,
                        dit_model=spec['dit_model'],
                        resolution=resolution,
                        batch_size=int(getattr(args, 'batch_size', 5) or 5),
                    )
                script_path = temp_dir / f'run_sr_{idx:03d}.py'
                script_path.write_text(script_text, encoding='ascii')

                _run_colab(cli_path, ['upload', '-s', session_name, str(ufile), r_in_rel], env=env, timeout=600)
                exec_proc = _run_colab(
                    cli_path,
                    ['exec', '-s', session_name, '--timeout', '1800', '-f', str(script_path)],
                    env=env,
                    timeout=1860,
                )
                if 'COLAB_SR_DONE:' not in (exec_proc.stdout or ''):
                    detail = ((exec_proc.stderr or '') + '\n' + (exec_proc.stdout or '')).strip()[-2000:]
                    raise ValueError(f'Colab SR script did not finish cleanly: {detail}')
                _run_colab(cli_path, ['download', '-s', session_name, r_out_rel, str(dl_part)], env=env, timeout=600)
                if not dl_part.is_file() or dl_part.stat().st_size == 0:
                    raise ValueError(f'Downloaded Colab SR output is missing or empty: {dl_part}')
                dl_parts.append(dl_part)
        finally:
            if ephemeral and not getattr(args, 'keep_session', False):
                try:
                    _run_colab(cli_path, ['stop', '-s', session_name], env=env, timeout=90)
                except Exception as exc:
                    stop_warning = f'Failed to stop ephemeral Colab session {session_name}: {exc}'

        if len(dl_parts) == 1:
            dl_path = dl_parts[0]
        else:
            dl_path = temp_dir / f'dl_merged{out_ext}'
            _concat_mp4_segments(dl_parts, dl_path, temp_dir)

        staged_final = temp_dir / f'final{out_ext}'
        if kind == 'video' and info.get('has_audio'):
            _remux_local_audio(dl_path, src_path, staged_final, start=start, duration=duration)
        else:
            dl_path.replace(staged_final)

        if kind == 'video':
            editor.run([editor.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', str(staged_final), '-f', 'null', '-'], timeout=180)

        source_digest = file_hash.sha256(src_path)
        rec = write_provenance(
            staged_final,
            final_path,
            expected_kind=kind,
            sr_backend=backend,
            sr_model=model_id,
            colab_gpu=gpu,
            source_media=src_path,
            source_sha256=source_digest,
            source_range=source_range,
            scale=scale if backend == 'realesrgan' else None,
            resolution=resolution if backend == 'seedvr2' else None,
            review_note=getattr(args, 'review_note', None),
        )

        if kind == 'video' and getattr(args, 'normalize', False):
            target_fps = int(getattr(args, 'target_fps', 30) or 30)
            norm_path = out_dir / 'normalized' / f'{final_path.stem}-cfr{target_fps}fps.mp4'
            norm_res = media_prep.normalize_media(rec['media'], norm_path, fps=target_fps)
            rec['normalized'] = write_provenance(
                None,
                norm_res['output'],
                expected_kind='video',
                sr_backend=backend,
                sr_model=model_id,
                colab_gpu=gpu,
                source_media=src_path,
                source_sha256=source_digest,
                source_range=source_range,
                scale=scale if backend == 'realesrgan' else None,
                resolution=resolution if backend == 'seedvr2' else None,
                normalized_from=rec['media'],
                review_note=getattr(args, 'review_note', None),
            )

    if stop_warning:
        warnings.append(stop_warning)
    return {
        'status': 'passed',
        'session': session_name,
        'ephemeral_stopped': bool(ephemeral and not getattr(args, 'keep_session', False) and not stop_warning),
        'requested_gpu': requested_gpu,
        'gpu': gpu,
        'chunks': len(jobs),
        'backend': backend,
        'model': model_id,
        'output': rec,
        'warnings': warnings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_status = sub.add_parser('status', help='Check google-colab-cli discovery, version, and optional live usage')
    p_status.add_argument('--cli')
    p_status.add_argument('--live', action='store_true')

    p_usage = sub.add_parser('usage', help='Query Colab compute-unit balance and active sessions')
    p_usage.add_argument('--cli')

    sub.add_parser('models', help='List supported Real-ESRGAN and SeedVR2 presets')

    p_up = sub.add_parser('upscale', help='Upscale a local image or clipped video segment on Colab GPU')
    p_up.add_argument('--input', required=True)
    p_up.add_argument('--out', required=True)
    p_up.add_argument('--name')
    p_up.add_argument('--backend', choices=('realesrgan', 'seedvr2'), default='realesrgan')
    p_up.add_argument('--model', choices=tuple(SR_MODELS))
    p_up.add_argument('--scale', type=float)
    p_up.add_argument('--resolution', type=int)
    p_up.add_argument('--gpu', choices=COLAB_GPUS)
    p_up.add_argument('--fallback-gpu', choices=COLAB_GPUS + ('none',))
    p_up.add_argument('--high-mem', action='store_true')
    p_up.add_argument('--start', type=float)
    p_up.add_argument('--duration', type=float)
    p_up.add_argument('--chunk-seconds', type=float)
    p_up.add_argument('--max-upload-mb', type=int, default=48)
    p_up.add_argument('--tile', type=int, default=512)
    p_up.add_argument('--batch-size', type=int, default=5)
    p_up.add_argument('--normalize', action='store_true')
    p_up.add_argument('--target-fps', type=int, default=30)
    p_up.add_argument('--session')
    p_up.add_argument('--keep-session', action='store_true')
    p_up.add_argument('--review-note')
    p_up.add_argument('--dry-run', action='store_true')
    p_up.add_argument('--cli')

    args = parser.parse_args()
    try:
        dispatch = {
            'status': cmd_status,
            'usage': cmd_usage,
            'models': cmd_models,
            'upscale': cmd_upscale,
        }
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
