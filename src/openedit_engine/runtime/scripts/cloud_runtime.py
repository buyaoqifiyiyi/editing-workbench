#!/usr/bin/env python3
"""Thin-client Colab + 30TB Drive cloud readiness, manifest checks, kill-switch, and rclone runner."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import configparser
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap_tools
import cloud_tasks
import colab_sr
import file_hash
from openedit_engine import __version__
import runtime_common
import runtime_paths

COMPUTE_MODES = ('local', 'cloud_thin', 'hybrid')

CLOUD_PROFILES = {
    't4-16g': {
        'id': 't4-16g',
        'gpu': 'T4',
        'vram_gb': 16,
        'label': 'T4 16GB (轻量云端)',
    },
    'l4-24g': {
        'id': 'l4-24g',
        'gpu': 'L4',
        'vram_gb': 24,
        'label': 'L4 24GB (轻薄本主力推荐)',
    },
    'a100-80g': {
        'id': 'a100-80g',
        'gpu': 'A100',
        'vram_gb': 80,
        'label': 'A100 80GB (旗舰满血)',
    },
}

MODELS_CACHE_MODES = ('auto', 'hf_only', 'drive_only', 'refresh')
_DRIVE_SUBDIRS = ('projects', 'models', 'linux-tools', 'scratch')
_CLOUD_SETTING_KEYS = (
    'HTTPS_PROXY',
    'HTTP_PROXY',
    'GFLOW_CLI_BROWSER_PROXY',
    'HF_ENDPOINT',
    'OPENEDIT_COMPUTE_MODE',
    'OPENEDIT_CLOUD_PROFILE',
    'OPENEDIT_CLOUD_DRIVE_DIR',
    'OPENEDIT_CLOUD_RCLONE_REMOTE',
    'OPENEDIT_CLOUD_COMMERCIAL_ONLY',
    'OPENEDIT_CLOUD_MODELS_CACHE',
)
_NO_WIN = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
_SAFE_REMOTE_RE = r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$'

CLOUD_CAPABILITIES = {
    'matting': {
        'label': '高精抠像 (2048px FP16)',
        'model_id': 'ZhengPeng7/BiRefNet_HR',
        'min_vram_gb': 8,
        'min_profile': 't4-16g',
        'license': 'MIT',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'cloud',
        'verified_key': 'birefnet_hr',
        'non_commercial_alternatives': 'MatAnyone 2 (NTU S-Lab 1.0, 非商用默认拦截)',
    },
    'sam2': {
        'label': '任意物体点选追踪 (SAM 2.1 Large)',
        'model_id': 'facebook/sam2.1-hiera-large',
        'min_vram_gb': 12,
        'min_profile': 't4-16g',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'sam2',
        'verified_key': 'sam2_large',
        'non_commercial_alternatives': None,
    },
    'music_gen': {
        'label': 'AI 配乐 (ACE-Step 1.5 XL 4B + 4B LM)',
        'model_id': 'ACE-Music/acestep-v15-xl-turbo + acestep-5Hz-lm-4B',
        'min_vram_gb': 16,
        'min_profile': 'l4-24g',
        'license': 'MIT',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'cloud',
        'verified_key': 'acestep_xl',
        'non_commercial_alternatives': None,
    },
    'transcribe': {
        'label': '语音识别与字级对齐 (Whisper large-v3)',
        'model_id': 'openai/whisper-large-v3',
        'min_vram_gb': 8,
        'min_profile': 't4-16g',
        'license': 'MIT',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'cloud',
        'verified_key': 'whisper_large_v3',
        'non_commercial_alternatives': None,
    },
    'separate': {
        'label': '四轨分轨 (Demucs htdemucs_ft 4模型集成)',
        'model_id': 'htdemucs_ft',
        'min_vram_gb': 6,
        'min_profile': 't4-16g',
        'license': 'MIT',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'cloud',
        'verified_key': 'separate',
        'non_commercial_alternatives': 'BS-RoFormer 社区权重（部分非商用，需显式关闭商用门禁）',
    },
    'depth': {
        'label': '深度图与景深分层 (Depth Anything V2 Small)',
        'model_id': 'depth-anything/Depth-Anything-V2-Small-hf',
        'min_vram_gb': 6,
        'min_profile': 't4-16g',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'cloud',
        'verified_key': 'depth_vits',
        'non_commercial_alternatives': 'Depth Anything V2 Large / Video Depth Anything ViT-L (CC-BY-NC-4.0, 默认拦截)',
    },
    'sr': {
        'label': '云端超分 (Real-ESRGAN / SeedVR2 3B/7B)',
        'model_id': 'seedvr2_ema_3b_fp8_e4m3fn / 7b',
        'min_vram_gb': 16,
        'min_profile': 'l4-24g',
        'license': 'Apache-2.0 / BSD-3-Clause',
        'commercial_safe': True,
        'delivery': 'drive_lazy_cache',
        'operation': 'cloud',
        'verified_key': 'seedvr2',
        'non_commercial_alternatives': 'ProPainter / DiffuEraser 去水印 (NTU S-Lab 1.0, 非商用默认拦截)',
    },
    '3d': {
        'label': '带贴图图生 3D (TRELLIS PBR .glb)',
        'model_id': 'microsoft/TRELLIS-image-large (MIT) / TRELLIS.2-4B',
        'min_vram_gb': 16,
        'min_profile': 'l4-24g',
        'license': 'MIT',
        'commercial_safe': True,
        'delivery': 'drive_lazy_cache',
        'operation': 'cloud',
        'verified_key': 'trellis_3d',
        'non_commercial_alternatives': None,
    },
    'blender_render': {
        'label': 'Blender 5.2 Cycles OptiX 云渲染',
        'model_id': 'blender-5.2.6-cycles-optix',
        'min_vram_gb': 8,
        'min_profile': 't4-16g',
        'license': 'GPL-3.0 + CC0 HDRI',
        'commercial_safe': True,
        'delivery': 'drive_cached',
        'operation': 'cloud',
        'verified_key': 'blender_render',
        'non_commercial_alternatives': None,
    },
    'vace': {
        'label': '全能视频重绘/扩图/桥接 (Wan2.1-VACE 1.3B/14B)',
        'model_id': 'Wan-AI/Wan2.1-VACE-1.3B-diffusers / 14B',
        'min_vram_gb': 16,
        'min_profile': 'l4-24g',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'delivery': 'drive_lazy_cache',
        'operation': 'cloud',
        'verified_key': 'wan21_vace',
        'non_commercial_alternatives': 'ProPainter / DiffuEraser (NTU S-Lab 1.0, 非商用默认拦截)',
    },
    'shot_search': {
        'label': '跨语言语义搜镜 (SigLIP 2 SO400M)',
        'model_id': 'google/siglip2-so400m-patch16-384',
        'min_vram_gb': 8,
        'min_profile': 't4-16g',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'delivery': 'hf_on_demand',
        'operation': 'shot-search',
        'verified_key': 'siglip2_so400m',
        'non_commercial_alternatives': None,
    },
    'render_build': {
        'label': '云端双核剪辑合成 (FilmCraft + EffectCraft Linux)',
        'model_id': 'filmcraft-0.21.1 + effectcraft-0.26.0',
        'min_vram_gb': 0,
        'min_profile': 't4-16g',
        'license': 'MIT / Apache-2.0',
        'commercial_safe': True,
        'delivery': 'drive_cached',
        'operation': 'cloud',
        'verified_key': 'render_build',
        'non_commercial_alternatives': None,
    },
    'interpolate': {
        'label': '云端高帧率神经网络插帧 (Practical-RIFE v4.26)',
        'model_id': 'Practical-RIFE v4.26 (MIT)',
        'min_vram_gb': 6,
        'min_profile': 't4-16g',
        'license': 'MIT',
        'commercial_safe': True,
        'delivery': 'drive_lazy_cache',
        'operation': 'cloud',
        'verified_key': 'rife_vfi',
        'non_commercial_alternatives': 'GIMM-VFI (NTU S-Lab 1.0, 非商用默认拦截)',
    },
    'vlm_review': {
        'label': '云端 VLM 导演审片官 (Qwen2.5-VL / Qwen3-VL)',
        'model_id': 'Qwen/Qwen2.5-VL-7B-Instruct / 32B',
        'min_vram_gb': 12,
        'min_profile': 't4-16g',
        'license': 'Apache-2.0',
        'commercial_safe': True,
        'delivery': 'drive_lazy_cache',
        'operation': 'cloud',
        'verified_key': 'qwen_vl_review',
        'non_commercial_alternatives': None,
    },
    'blooper_qc': {
        'label': '云端全维穿帮审查 (VideoScore2 + YuNet/SFace + Grounding DINO + Qwen3-VL)',
        'model_id': 'TIGER-Lab/VideoScore2 + Qwen/Qwen3-VL-8B-Instruct + IDEA-Research/grounding-dino-base',
        'min_vram_gb': 12,
        'min_profile': 't4-16g',
        'license': 'Apache-2.0 / MIT',
        'commercial_safe': True,
        'delivery': 'drive_lazy_cache',
        'operation': 'cloud',
        'verified_key': 'blooper_qc',
        'non_commercial_alternatives': 'InsightFace / VisionReward (非商用拦截); BusterX++ (Gated 非开箱即用拦截)',
    },
}


def _now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _resolve_engine_dir(engine_dir=None):
    return (
        Path(os.path.expandvars(str(engine_dir))).expanduser().resolve()
        if engine_dir is not None else bootstrap_tools.default_engine_dir()
    )


def _resolve_tools_dir(tools_dir=None):
    return (
        Path(os.path.expandvars(str(tools_dir))).expanduser().resolve()
        if tools_dir is not None else bootstrap_tools.default_tools_dir()
    )


def read_cloud_settings(engine_dir=None):
    """Read non-secret proxy and thin-client cloud settings from config.env."""
    eng = _resolve_engine_dir(engine_dir)
    cfg_path = eng / 'config.env'
    values = {}
    if cfg_path.is_file():
        for line in cfg_path.read_text(encoding='utf-8-sig').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            key, sep, val = stripped.partition('=')
            key = key.strip()
            if sep and key in _CLOUD_SETTING_KEYS:
                values[key] = val.strip().strip('"\'').strip()

    compute_mode = (values.get('OPENEDIT_COMPUTE_MODE') or 'local').strip().lower()
    if compute_mode not in COMPUTE_MODES:
        compute_mode = 'local'
    cloud_profile = (values.get('OPENEDIT_CLOUD_PROFILE') or 'l4-24g').strip().lower()
    if cloud_profile not in CLOUD_PROFILES:
        cloud_profile = 'l4-24g'
    raw_comm = (values.get('OPENEDIT_CLOUD_COMMERCIAL_ONLY') or 'true').strip().lower()
    commercial_only = raw_comm not in ('0', 'false', 'no', 'off')
    rclone_remote = (values.get('OPENEDIT_CLOUD_RCLONE_REMOTE') or 'gdrive').strip() or 'gdrive'
    models_cache = (values.get('OPENEDIT_CLOUD_MODELS_CACHE') or 'auto').strip().lower()
    if models_cache not in MODELS_CACHE_MODES:
        models_cache = 'auto'
    proxy = values.get('HTTPS_PROXY') or values.get('HTTP_PROXY') or values.get('GFLOW_CLI_BROWSER_PROXY') or ''
    return {
        'config_env_path': str(cfg_path),
        'proxy': proxy,
        'compute_mode': compute_mode,
        'cloud_profile': cloud_profile,
        'cloud_drive_dir': values.get('OPENEDIT_CLOUD_DRIVE_DIR') or '',
        'cloud_rclone_remote': rclone_remote,
        'commercial_only': commercial_only,
        'models_cache': models_cache,
    }


def _merged_env(engine_dir=None, settings=None):
    env = colab_sr._load_env_overrides()
    cfg = settings if settings is not None else read_cloud_settings(engine_dir)
    proxy = (cfg.get('proxy') or '').strip()
    if proxy:
        env.setdefault('HTTPS_PROXY', proxy)
        env.setdefault('HTTP_PROXY', proxy)
        env.setdefault('https_proxy', proxy)
        env.setdefault('http_proxy', proxy)
    return env


def _probe_colab_auth():
    """Zero-subprocess, zero-secret probe of local google-colab-cli OAuth credential presence."""
    if os.name == 'nt':
        try:
            import ctypes
            from ctypes import wintypes

            advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)

            class CREDENTIAL(ctypes.Structure):
                _fields_ = [
                    ('Flags', wintypes.DWORD),
                    ('Type', wintypes.DWORD),
                    ('TargetName', wintypes.LPWSTR),
                    ('Comment', wintypes.LPWSTR),
                    ('LastWritten', wintypes.FILETIME),
                    ('CredentialBlobSize', wintypes.DWORD),
                    ('CredentialBlob', ctypes.c_void_p),
                    ('Persist', wintypes.DWORD),
                    ('AttributeCount', wintypes.DWORD),
                    ('Attributes', ctypes.c_void_p),
                    ('TargetAlias', wintypes.LPWSTR),
                    ('UserName', wintypes.LPWSTR),
                ]

            for target in ('google-colab-cli', 'oauth_token@google-colab-cli'):
                ptr = ctypes.POINTER(CREDENTIAL)()
                ok = advapi32.CredReadW(target, 1, 0, ctypes.byref(ptr))
                if ok:
                    try:
                        has_blob = bool(ptr.contents.CredentialBlobSize > 0)
                    finally:
                        advapi32.CredFree(ptr)
                    if has_blob:
                        return {'authenticated': True, 'source': 'windows_credential_manager'}
        except Exception:
            pass

    adc_env = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS', '').strip()
    if adc_env and Path(adc_env).expanduser().is_file():
        return {'authenticated': True, 'source': 'adc_env'}

    legacy_creds = Path.home() / '.config' / 'colab-cli' / 'credentials.json'
    if legacy_creds.is_file() and legacy_creds.stat().st_size > 2:
        return {'authenticated': True, 'source': 'legacy_credentials_file'}

    return {'authenticated': False, 'source': 'not_detected'}


def _probe_rclone_conf(conf_path, remote_name):
    """Parse rclone.conf safely and return ONLY non-secret booleans and token expiry timestamp."""
    result = {
        'config_path': str(conf_path),
        'config_exists': bool(conf_path.is_file()),
        'remote_name': remote_name,
        'configured': False,
        'type': None,
        'has_custom_client_id': False,
        'has_token': False,
        'token_expiry': None,
        'error': None,
    }
    if not conf_path.is_file():
        return result

    parser = configparser.RawConfigParser()
    try:
        parser.read(conf_path, encoding='utf-8-sig')
    except Exception as exc:
        result['error'] = f'Failed to parse rclone.conf: {exc}'
        return result

    if not parser.has_section(remote_name):
        return result

    section = dict(parser.items(remote_name))
    rtype = (section.get('type') or '').strip()
    client_id = (section.get('client_id') or '').strip()
    token_raw = (section.get('token') or '').strip()
    expiry = None
    has_token = False
    if token_raw:
        try:
            tok = json.loads(token_raw)
            if isinstance(tok, dict):
                has_token = bool(tok.get('refresh_token') or tok.get('access_token'))
                exp_val = tok.get('expiry')
                if isinstance(exp_val, str) and exp_val.strip():
                    expiry = exp_val.strip()
        except ValueError:
            has_token = len(token_raw) > 2

    result['type'] = rtype or None
    result['has_custom_client_id'] = bool(client_id)
    result['has_token'] = has_token
    result['token_expiry'] = expiry
    result['configured'] = bool(rtype == 'drive' and has_token)
    return result


def probe_layer1(engine_dir=None, tools_dir=None, *, settings=None, drive_dir=None):
    """Layer 1 (<100ms, 0 compute, 0 network): probe local CLI, auth, rclone, proxy, and Drive workspace."""
    eng = _resolve_engine_dir(engine_dir)
    tools_root = _resolve_tools_dir(tools_dir)
    cfg = settings if settings is not None else read_cloud_settings(eng)

    colab_cli = runtime_paths.discover_colab_cli()
    if colab_cli is None:
        exe_name = 'colab.exe' if os.name == 'nt' else 'colab'
        rel = ('Scripts/' + exe_name) if os.name == 'nt' else ('bin/' + exe_name)
        cand = tools_root / 'venvs' / 'google-colab-cli' / rel
        if cand.is_file():
            colab_cli = cand.resolve()

    auth_info = _probe_colab_auth()
    rclone_cli = runtime_paths.discover_rclone_cli()
    conf_path = runtime_paths.discover_rclone_config()
    remote_name = cfg.get('cloud_rclone_remote') or 'gdrive'
    rclone_info = _probe_rclone_conf(conf_path, remote_name)

    drive_path = runtime_paths.discover_cloud_drive_dir(drive_dir, cfg.get('cloud_drive_dir'))
    subdirs = {}
    drive_ok = False
    if drive_path is not None and drive_path.is_dir():
        subdirs = {name: (drive_path / name).is_dir() for name in _DRIVE_SUBDIRS}
        drive_ok = all(subdirs.values())

    colab_cli_ok = colab_cli is not None
    colab_auth_ok = bool(auth_info.get('authenticated'))
    rclone_cli_ok = rclone_cli is not None
    rclone_remote_ok = bool(rclone_info.get('configured'))

    checks = {
        'colab_cli': colab_cli_ok,
        'colab_auth': colab_auth_ok,
        'rclone_cli': rclone_cli_ok,
        'rclone_remote': rclone_remote_ok,
        'drive_workspace': drive_ok,
    }
    return {
        'ready': bool(colab_cli_ok and colab_auth_ok and rclone_cli_ok and rclone_remote_ok),
        'checks': checks,
        'colab_cli': str(colab_cli) if colab_cli else None,
        'colab_auth': auth_info,
        'rclone_cli': str(rclone_cli) if rclone_cli else None,
        'rclone_remote': rclone_info,
        'proxy': cfg.get('proxy') or '',
        'drive_workspace': {
            'mounted': drive_path is not None,
            'ready': drive_ok,
            'path': str(drive_path) if drive_path else None,
            'subdirs': subdirs,
        },
    }


def _cache_manifest_path(engine_dir):
    return _resolve_engine_dir(engine_dir) / 'cloud-manifest-cache.json'


def _manifest_candidates(layer1, engine_dir):
    out = []
    dw_path = (layer1.get('drive_workspace') or {}).get('path')
    if dw_path:
        out.append(('drive', Path(dw_path) / 'cloud-manifest.json'))
    out.append(('cache', _cache_manifest_path(engine_dir)))
    return out


def _read_manifest_file(path):
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        return None, f'Invalid cloud manifest JSON ({path.name}): {exc}'
    if not isinstance(data, dict) or data.get('schemaVersion') != 1:
        return None, f'Unsupported cloud manifest schemaVersion in {path.name}'
    return data, None


def probe_layer2(layer1, engine_dir=None):
    """Layer 2 (0 compute, 0 network): inspect cloud-manifest.json metadata and linux-tools sizes."""
    eng = _resolve_engine_dir(engine_dir)
    manifest = None
    source = None
    manifest_path = None
    errors = []

    for src_kind, cand in _manifest_candidates(layer1, eng):
        parsed, err = _read_manifest_file(cand)
        if err:
            errors.append(err)
            continue
        if parsed is not None:
            manifest = parsed
            source = src_kind
            manifest_path = cand
            break

    dw = layer1.get('drive_workspace') or {}
    dw_root = Path(dw['path']) if dw.get('path') else None
    linux_tools = {}
    if manifest is not None and isinstance(manifest.get('linux_tools'), dict):
        for tool_id, meta in manifest['linux_tools'].items():
            if not isinstance(meta, dict):
                continue
            fname = meta.get('filename')
            expected_size = meta.get('size_bytes')
            entry = {
                'filename': fname,
                'version': meta.get('version'),
                'size_bytes': expected_size,
                'sha256': meta.get('sha256'),
                'present_in_drive': None,
                'size_matches': None,
            }
            if dw_root is not None and isinstance(fname, str) and fname and '/' not in fname and '\\' not in fname:
                fpath = dw_root / 'linux-tools' / fname
                exists = fpath.is_file()
                entry['present_in_drive'] = exists
                if exists and isinstance(expected_size, int):
                    try:
                        entry['size_matches'] = (fpath.stat().st_size == expected_size)
                    except OSError:
                        entry['size_matches'] = False
            linux_tools[tool_id] = entry

    cached_models = {}
    if dw_root is not None:
        models_dir = dw_root / 'models'
        if models_dir.is_dir():
            for ready_p in sorted(models_dir.glob('*/_ready.json')):
                try:
                    cmeta = json.loads(ready_p.read_text(encoding='utf-8-sig'))
                    ckey = cmeta.get('cache_key') or ready_p.parent.name
                    cached_models[ckey] = {
                        'cache_key': ckey,
                        'source_repo': cmeta.get('source_repo'),
                        'total_bytes': cmeta.get('total_bytes'),
                        'file_count': cmeta.get('file_count'),
                        'cached_at': cmeta.get('cached_at'),
                        'present_in_drive': True,
                    }
                except (OSError, json.JSONDecodeError):
                    pass
    if manifest is not None and isinstance(manifest.get('cached_models'), dict):
        for ckey, cmeta in manifest['cached_models'].items():
            if ckey not in cached_models and isinstance(cmeta, dict):
                cached_models[ckey] = {**cmeta, 'present_in_drive': False}

    return {
        'present': manifest is not None,
        'source': source,
        'path': str(manifest_path) if manifest_path else None,
        'schemaVersion': manifest.get('schemaVersion') if manifest else None,
        'active_profile': manifest.get('active_profile') if manifest else None,
        'commercial_only': manifest.get('commercial_only') if manifest else None,
        'linux_tools': linux_tools,
        'cached_models': cached_models,
        'verified_models': (manifest.get('verified_models') or {}) if manifest else {},
        'last_live_check': (manifest.get('last_live_check') or {}) if manifest else {},
        'last_live_verified_at': manifest.get('last_live_verified_at') if manifest else None,
        'updated_at': manifest.get('updated_at') if manifest else None,
        'errors': errors,
    }


def _persist_manifest_live_check(layer1, engine_dir, live_info):
    eng = _resolve_engine_dir(engine_dir)
    cache_path = _cache_manifest_path(eng)
    drive_root = (layer1.get('drive_workspace') or {}).get('path')
    targets = [cache_path]
    if drive_root:
        targets.append(Path(drive_root) / 'cloud-manifest.json')

    for target in targets:
        data, _ = _read_manifest_file(target)
        if data is None:
            if target == cache_path or target.parent.is_dir():
                data = {
                    'schemaVersion': 1,
                    'active_profile': read_cloud_settings(eng)['cloud_profile'],
                    'commercial_only': read_cloud_settings(eng)['commercial_only'],
                    'linux_tools': {},
                    'verified_models': {},
                }
            else:
                continue
        data['last_live_check'] = live_info
        data['updated_at'] = _now_iso()
        runtime_common.write_json_atomic(target, data)


def probe_live(layer1, engine_dir=None, *, timeout=25):
    """Layer 3 (on-demand only, 0 GPU compute units): check live `colab usage` and `rclone about` in parallel."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    env = _merged_env(eng, cfg)
    live = {
        'checked_at': _now_iso(),
        'cached': False,
        'colab_ok': False,
        'balance': None,
        'usage_rate_per_hr': None,
        'active_assignments': None,
        'colab_error': None,
        'rclone_ok': False,
        'drive_total_bytes': None,
        'drive_used_bytes': None,
        'drive_free_bytes': None,
        'rclone_error': None,
    }

    colab_cli = layer1.get('colab_cli')
    rclone_cli = layer1.get('rclone_cli')
    remote_name = (layer1.get('rclone_remote') or {}).get('remote_name') or 'gdrive'
    rclone_configured = bool(rclone_cli and (layer1.get('rclone_remote') or {}).get('configured'))

    def _run_colab_usage():
        if not colab_cli:
            return {'colab_error': 'google-colab-cli not installed'}
        try:
            proc = colab_sr._run_colab(colab_cli, ['usage'], env=env, timeout=timeout)
            parsed = colab_sr.parse_usage(proc.stdout)
            return {
                'balance': parsed.get('balance'),
                'usage_rate_per_hr': parsed.get('usage_rate_per_hr'),
                'active_assignments': parsed.get('active_assignments'),
                'colab_ok': parsed.get('balance') is not None,
            }
        except Exception as exc:
            return {'colab_error': str(exc)}

    def _run_rclone_about():
        if not rclone_configured:
            return {'rclone_error': f'rclone or [{remote_name}] remote not configured'}
        try:
            proc = subprocess.run(
                [str(rclone_cli), 'about', f'{remote_name}:', '--json'],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=timeout,
                env=env,
                creationflags=_NO_WIN,
            )
            if proc.returncode == 0:
                about = json.loads((proc.stdout or '{}').strip() or '{}')
                return {
                    'drive_total_bytes': about.get('total'),
                    'drive_used_bytes': about.get('used'),
                    'drive_free_bytes': about.get('free'),
                    'rclone_ok': True,
                }
            return {'rclone_error': (proc.stderr or proc.stdout or '').strip()[-600:]}
        except Exception as exc:
            return {'rclone_error': str(exc)}

    with ThreadPoolExecutor(max_workers=2) as pool:
        colab_fut = pool.submit(_run_colab_usage)
        rclone_fut = pool.submit(_run_rclone_about)
        live.update(colab_fut.result())
        live.update(rclone_fut.result())

    try:
        _persist_manifest_live_check(layer1, eng, live)
    except OSError:
        pass
    return live


def _build_capabilities_view(profile_id, commercial_only, cloud_ready, verified_models):
    profile = CLOUD_PROFILES[profile_id]
    vram_gb = profile['vram_gb']
    out = {}
    for cap_id, spec in CLOUD_CAPABILITIES.items():
        fits_vram = vram_gb >= spec['min_vram_gb']
        allowed = bool((not commercial_only) or spec['commercial_safe'])
        vkey = spec.get('verified_key')
        verified_entry = verified_models.get(vkey) if isinstance(verified_models, dict) and vkey else None
        out[cap_id] = {
            'label': spec['label'],
            'model_id': spec['model_id'],
            'min_vram_gb': spec['min_vram_gb'],
            'min_profile': spec['min_profile'],
            'license': spec['license'],
            'commercial_safe': spec['commercial_safe'],
            'delivery': spec['delivery'],
            'operation': spec['operation'],
            'fits_active_profile': fits_vram,
            'commercial_allowed': allowed,
            'cloud_ready': bool(cloud_ready and fits_vram and allowed),
            'manifest_verified': bool(verified_entry),
            'verified_meta': verified_entry,
            'non_commercial_alternatives': spec['non_commercial_alternatives'],
        }
    return out


def _format_summary_line(layer1, live_info, persistent_session=None):
    checks = layer1['checks']
    parts = [
        f"Colab {'✓' if checks['colab_cli'] else '✗'}",
        f"凭据 {'✓' if checks['colab_auth'] else '✗'}",
        f"rclone {'✓' if checks['rclone_cli'] and checks['rclone_remote'] else '✗'}",
        f"Drive {'✓' if checks['drive_workspace'] else '按需'}",
    ]
    bal = live_info.get('balance') if isinstance(live_info, dict) else None
    act = live_info.get('active_assignments') if isinstance(live_info, dict) else None
    if persistent_session:
        parts.append(f"常驻 {persistent_session.get('gpu') or 'GPU'}")
    if bal is not None:
        parts.append(f'余额 {bal:.2f}')
    if act is not None:
        parts.append(f'实例 {act}')
    return ' · '.join(parts)


DEFAULT_WORK_SESSION = 'oe-work'
_SESSION_NAME_RE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,23}$')


def _validate_session_name(name):
    text = str(name or '').strip()
    if not _SESSION_NAME_RE.fullmatch(text):
        raise ValueError(f'Invalid Colab session name: {name!r}')
    return text


def _session_state_path(engine_dir):
    return Path(engine_dir) / 'cloud-session.json'


def _read_persistent_session(engine_dir):
    p = _session_state_path(engine_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding='utf-8-sig'))
        if isinstance(data, dict) and data.get('session_name'):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return None


def _write_persistent_session(engine_dir, payload):
    runtime_common.write_json_atomic(_session_state_path(engine_dir), payload)


def _clear_persistent_session(engine_dir):
    _session_state_path(engine_dir).unlink(missing_ok=True)


def _server_has_session(colab_cli, session_name, env):
    if not colab_cli or not session_name:
        return False
    proc = colab_sr._run_colab(colab_cli, ['sessions'], env=env, timeout=30)
    return f'[{session_name}]' in (proc.stdout or '')


def _allocate_gpu_session(colab_cli, session_name, gpu_chain, env):
    last_gpu_err = None
    alloc_env = {
        **env,
        'COLAB_CLI_ASSIGN_RETRIES': env.get('COLAB_CLI_ASSIGN_RETRIES', '1' if len(gpu_chain) > 1 else '2'),
        'COLAB_CLI_RETRY_BACKOFF': env.get('COLAB_CLI_RETRY_BACKOFF', '5'),
    }
    for cand_gpu in gpu_chain:
        try:
            _log_progress(f'allocating Colab {cand_gpu} runtime ({session_name})...')
            colab_sr._run_colab(colab_cli, ['new', '-s', session_name, '--gpu', cand_gpu], env=alloc_env, timeout=150)
            _log_progress(f'allocated {cand_gpu} runtime ({session_name})')
            return cand_gpu
        except Exception as exc:
            last_gpu_err = exc
            if isinstance(exc, subprocess.TimeoutExpired) or 'timed out' in str(exc).lower():
                try:
                    colab_sr._run_colab(colab_cli, ['stop', '-s', session_name], env=env, timeout=30, allow_exit_codes=(0, 1, 2))
                except Exception:
                    pass
                _log_progress(f'{cand_gpu} timed out during allocation, trying next GPU in fallback chain...')
                continue
            if colab_sr._is_gpu_unavailable_error(str(exc)):
                _log_progress(f'{cand_gpu} unavailable, trying next GPU in fallback chain...')
                continue
            raise
    raise ValueError(f'All GPUs in {gpu_chain} unavailable: {last_gpu_err}')


def probe_cloud_status(engine_dir=None, tools_dir=None, *, live=False, settings=None, drive_dir=None):
    """Unified 3-layer zero-compute completeness probe (optional Layer 3 live refresh)."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = settings if settings is not None else read_cloud_settings(eng)
    profile_id = cfg.get('cloud_profile') or 'l4-24g'
    if profile_id not in CLOUD_PROFILES:
        profile_id = 'l4-24g'
    commercial_only = bool(cfg.get('commercial_only', True))

    layer1 = probe_layer1(eng, tools_dir, settings=cfg, drive_dir=drive_dir)
    layer2 = probe_layer2(layer1, eng)
    if live:
        live_info = probe_live(layer1, eng)
    else:
        cached = layer2.get('last_live_check') if isinstance(layer2.get('last_live_check'), dict) else {}
        live_info = {**cached, 'cached': True} if cached else {'cached': True, 'checked_at': None}

    p_sess = _read_persistent_session(eng)
    act = live_info.get('active_assignments')
    if live and isinstance(act, int) and act == 0 and p_sess is not None:
        _clear_persistent_session(eng)
        p_sess = None

    warnings = []
    rc_info = layer1.get('rclone_remote') or {}
    if rc_info.get('config_exists') and rc_info.get('configured') and not rc_info.get('has_custom_client_id'):
        warnings.append('rclone 当前未使用私人 client_id，高并发可能触发公共限流。')
    if p_sess:
        warnings.append(
            f"常驻工作会话 {p_sess.get('session_name') or DEFAULT_WORK_SESSION} "
            f"({p_sess.get('gpu') or 'GPU'}) 运行中，多次修改无需重拉权重；"
            "收工后请点「关机停表」或运行 openedit cloud stop。"
        )
    elif isinstance(act, int) and act > 0:
        warnings.append(f'检测到 {act} 个正在计费的 Colab 实例，不用时请点「全停止损」或运行 openedit cloud stop-all。')
    if layer1['ready'] and not layer2['present']:
        warnings.append('尚未生成 OpenEditCloud/cloud-manifest.json（可运行 openedit cloud init-manifest 初始化）。')
    if live and live_info.get('colab_error'):
        warnings.append(f"Colab 在线核验失败: {live_info['colab_error']}")
    if live and live_info.get('rclone_error'):
        warnings.append(f"rclone 在线核验失败: {live_info['rclone_error']}")

    caps = _build_capabilities_view(
        profile_id,
        commercial_only,
        layer1['ready'],
        layer2.get('verified_models') or {},
    )
    return {
        'compute_mode': cfg.get('compute_mode') or 'local',
        'profile': CLOUD_PROFILES[profile_id],
        'commercial_only': commercial_only,
        'ready': layer1['ready'],
        'summary_line': _format_summary_line(layer1, live_info, persistent_session=p_sess),
        'warnings': warnings,
        'persistent_session': p_sess,
        'layer1': layer1,
        'layer2': layer2,
        'live': live_info,
        'capabilities': caps,
    }


def _import_smoke_verified_models(smoke_report_path):
    verified = {}
    if not smoke_report_path:
        return verified
    rp = Path(smoke_report_path).expanduser().resolve()
    if not rp.is_file():
        raise FileNotFoundError(f'Smoke report not found: {rp}')
    data = json.loads(rp.read_text(encoding='utf-8-sig'))
    p2 = data.get('pillar2_render') or {}
    if p2.get('build_rc') == 0 and p2.get('strict_decode_rc') == 0:
        verified['render_build'] = {
            'status': 'verified',
            'gpu': 'NVIDIA L4',
            'build_seconds': p2.get('build_seconds'),
            'strict_decode': 'passed',
            'verified_at': _now_iso(),
        }
    p3 = data.get('pillar3_birefnet_hr') or {}
    bench = p3.get('benchmark') or {}
    if p3.get('ok'):
        verified['birefnet_hr'] = {
            'status': 'verified',
            'model_id': 'ZhengPeng7/BiRefNet_HR',
            'gpu': bench.get('cuda_device') or 'NVIDIA L4',
            'avg_ms_2048': bench.get('avg_ms_2048'),
            'peak_vram_gb': bench.get('peak_vram_gb'),
            'verified_at': _now_iso(),
        }
    return verified


_SAFE_MODEL_KEY_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')


def _rclone_run(rclone_cli, args, *, env=None, timeout=60):
    return subprocess.run(
        [str(rclone_cli), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
        env=env,
        creationflags=_NO_WIN,
    )


def _rclone_lsjson(rclone_cli, remote_target, *, env=None, recursive=False, files_only=False, timeout=45):
    args = ['lsjson', remote_target]
    if recursive:
        args.append('--recursive')
    if files_only:
        args.append('--files-only')
    proc = _rclone_run(rclone_cli, args, env=env, timeout=timeout)
    if proc.returncode != 0:
        return []
    try:
        parsed = json.loads(proc.stdout or '[]')
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        return []


def _rclone_cat(rclone_cli, remote_file, *, env=None, timeout=30):
    proc = _rclone_run(rclone_cli, ['cat', remote_file], env=env, timeout=timeout)
    if proc.returncode != 0:
        return None
    return proc.stdout


def _rclone_copyto(rclone_cli, local_file, remote_file, *, env=None, timeout=600):
    proc = _rclone_run(
        rclone_cli,
        ['copyto', str(local_file), remote_file, '--retries', '5', '--low-level-retries', '10', '--retries-sleep', '3s'],
        env=env,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f'rclone copyto {remote_file} failed: {(proc.stderr or proc.stdout or "").strip()[-400:]}')


def ensure_rclone_installed(tools_dir=None, engine_dir=None, *, timeout=120):
    """Ensure rclone CLI is installed, downloading official portable rclone if missing."""
    existing = runtime_paths.discover_rclone_cli()
    if existing is not None and existing.is_file():
        return existing

    eng = _resolve_engine_dir(engine_dir)
    tools_root = _resolve_tools_dir(tools_dir)
    env = _merged_env(eng)
    os_tag = 'windows' if os.name == 'nt' else ('osx' if sys.platform == 'darwin' else 'linux')
    mach = platform.machine().lower()
    arch_tag = 'arm64' if mach in ('arm64', 'aarch64') else 'amd64'
    exe_name = 'rclone.exe' if os.name == 'nt' else 'rclone'
    url = f'https://downloads.rclone.org/rclone-current-{os_tag}-{arch_tag}.zip'

    proxies = {}
    for scheme in ('https', 'http'):
        pval = env.get(scheme.upper() + '_PROXY') or env.get(scheme + '_proxy')
        if pval:
            proxies[scheme] = pval
    opener = urllib.request.build_opener(urllib.request.ProxyHandler(proxies)) if proxies else urllib.request.build_opener()
    req = urllib.request.Request(url, headers={'User-Agent': 'openedit-engine/1.0'})

    install_dir = (tools_root / 'rclone').resolve()
    install_dir.mkdir(parents=True, exist_ok=True)
    target_bin = (install_dir / exe_name).resolve()

    with tempfile.TemporaryDirectory(prefix='oe-rclone-', dir=tools_root) as tmp:
        tmp_dir = Path(tmp)
        zip_path = tmp_dir / 'rclone.zip'
        with opener.open(req, timeout=int(timeout)) as resp, zip_path.open('wb') as out:
            shutil.copyfileobj(resp, out, 262144)
        staged_bin = tmp_dir / exe_name
        found_member = False
        with zipfile.ZipFile(zip_path, 'r') as zf:
            for info in zf.infolist():
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise RuntimeError(f'rclone archive contains symlink: {info.filename}')
                if not info.filename or info.filename.startswith(('/', '\\')) or Path(info.filename).drive:
                    raise RuntimeError(f'rclone archive contains unsafe path: {info.filename}')
                if Path(info.filename).name == exe_name and not info.is_dir():
                    with zf.open(info, 'r') as src, staged_bin.open('wb') as dst:
                        shutil.copyfileobj(src, dst)
                    found_member = True
                    break
        if not found_member or not staged_bin.is_file():
            raise RuntimeError(f'rclone binary {exe_name} not found inside downloaded archive {url}')
        if os.name != 'nt':
            os.chmod(staged_bin, 0o755)
        os.replace(staged_bin, target_bin)
    return target_bin


def _classify_linux_tool_entry(name, size_bytes, sha256=None):
    name_low = str(name or '').lower()
    key = Path(name).stem
    if name_low.startswith('filmcraft-'):
        key = 'filmcraft'
    elif name_low.startswith('effectcraft-'):
        key = 'effectcraft'
    elif name_low.startswith('blender-'):
        key = 'blender'
    ver = name.split('-')[1] if '-' in name else None
    entry = {'filename': name, 'version': ver, 'size_bytes': int(size_bytes) if size_bytes is not None else None}
    if sha256:
        entry['sha256'] = sha256
    return key, entry


def init_manifest(
    *,
    drive_dir=None,
    engine_dir=None,
    tools_dir=None,
    smoke_report=None,
    verify_sha256=False,
    live=False,
):
    """Initialize or refresh OpenEditCloud/cloud-manifest.json + local cache (supports Drive mount OR pure rclone)."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    layer1 = probe_layer1(eng, tools_dir, settings=cfg, drive_dir=drive_dir)
    dw_path = (layer1.get('drive_workspace') or {}).get('path')
    rclone_cli = layer1.get('rclone_cli')
    rclone_info = layer1.get('rclone_remote') or {}
    remote_name = rclone_info.get('remote_name') or 'gdrive'
    can_rclone = bool(rclone_cli and rclone_info.get('configured'))
    if not dw_path and not can_rclone:
        raise ValueError('OpenEditCloud Drive directory not found and rclone remote is not configured; mount Drive or run rclone config first')

    env = _merged_env(eng, cfg)
    linux_tools = {}
    cached_models = {}
    existing = None
    drive_manifest = None

    if dw_path:
        dw_root = Path(dw_path)
        for sub in _DRIVE_SUBDIRS:
            (dw_root / sub).mkdir(parents=True, exist_ok=True)
        lt_dir = dw_root / 'linux-tools'
        if lt_dir.is_dir():
            for f in sorted([*lt_dir.glob('*.tar.gz'), *lt_dir.glob('*.tar.xz')]):
                if not f.is_file():
                    continue
                sha = None
                if verify_sha256:
                    import file_hash
                    sha = file_hash.sha256(f)
                key, entry = _classify_linux_tool_entry(f.name, f.stat().st_size, sha256=sha)
                linux_tools[key] = entry
        models_dir = dw_root / 'models'
        if models_dir.is_dir():
            for ready_p in sorted(models_dir.glob('*/_ready.json')):
                try:
                    cmeta = json.loads(ready_p.read_text(encoding='utf-8-sig'))
                    ckey = cmeta.get('cache_key') or ready_p.parent.name
                    cached_models[ckey] = {
                        'cache_key': ckey,
                        'source_repo': cmeta.get('source_repo'),
                        'total_bytes': cmeta.get('total_bytes'),
                        'file_count': cmeta.get('file_count'),
                        'cached_at': cmeta.get('cached_at'),
                    }
                except (OSError, json.JSONDecodeError):
                    pass
        drive_manifest = dw_root / 'cloud-manifest.json'
        existing, _ = _read_manifest_file(drive_manifest)
    else:
        for sub in ('', *_DRIVE_SUBDIRS):
            tgt = f'{remote_name}:OpenEditCloud/{sub}' if sub else f'{remote_name}:OpenEditCloud'
            proc = _rclone_run(rclone_cli, ['mkdir', tgt], env=env, timeout=30)
            if proc.returncode != 0:
                raise RuntimeError(f'rclone mkdir {tgt} failed: {(proc.stderr or proc.stdout or "").strip()[-300:]}')
        for item in _rclone_lsjson(rclone_cli, f'{remote_name}:OpenEditCloud/linux-tools', env=env, files_only=True):
            fname = str(item.get('Name') or '')
            if fname.endswith(('.tar.gz', '.tar.xz')):
                key, entry = _classify_linux_tool_entry(fname, item.get('Size'))
                linux_tools[key] = entry
        for item in _rclone_lsjson(rclone_cli, f'{remote_name}:OpenEditCloud/models', env=env, recursive=True, files_only=True):
            rel = str(item.get('Path') or '')
            if rel.endswith('/_ready.json') or item.get('Name') == '_ready.json':
                raw_meta = _rclone_cat(rclone_cli, f'{remote_name}:OpenEditCloud/models/{rel}', env=env)
                if raw_meta:
                    try:
                        cmeta = json.loads(raw_meta)
                        ckey = cmeta.get('cache_key') or Path(rel).parent.name
                        cached_models[ckey] = {
                            'cache_key': ckey,
                            'source_repo': cmeta.get('source_repo'),
                            'total_bytes': cmeta.get('total_bytes'),
                            'file_count': cmeta.get('file_count'),
                            'cached_at': cmeta.get('cached_at'),
                        }
                    except ValueError:
                        pass
        raw_existing = _rclone_cat(rclone_cli, f'{remote_name}:OpenEditCloud/cloud-manifest.json', env=env)
        if raw_existing:
            try:
                parsed = json.loads(raw_existing)
                if isinstance(parsed, dict) and parsed.get('schemaVersion') == 1:
                    existing = parsed
            except ValueError:
                pass

    verified_models = dict((existing or {}).get('verified_models') or {})
    if smoke_report:
        verified_models.update(_import_smoke_verified_models(smoke_report))

    merged_cached = dict((existing or {}).get('cached_models') or {})
    merged_cached.update(cached_models)

    last_live = dict((existing or {}).get('last_live_check') or {})
    if live:
        last_live = probe_live(layer1, eng)

    manifest = {
        'schemaVersion': 1,
        'engine_version': __version__,
        'active_profile': cfg['cloud_profile'],
        'commercial_only': cfg['commercial_only'],
        'linux_tools': linux_tools,
        'cached_models': merged_cached,
        'verified_models': verified_models,
        'last_live_check': last_live,
        'last_live_verified_at': _now_iso() if smoke_report else (existing or {}).get('last_live_verified_at'),
        'updated_at': _now_iso(),
    }
    cache_path = _cache_manifest_path(eng)
    runtime_common.write_json_atomic(cache_path, manifest)
    manifest_loc = f'{remote_name}:OpenEditCloud/cloud-manifest.json'
    if drive_manifest is not None:
        runtime_common.write_json_atomic(drive_manifest, manifest)
        manifest_loc = str(drive_manifest)
    if can_rclone and drive_manifest is None:
        _rclone_copyto(rclone_cli, cache_path, f'{remote_name}:OpenEditCloud/cloud-manifest.json', env=env)
    return {
        'status': 'initialized',
        'mode': 'local_drive' if drive_manifest is not None else 'rclone',
        'manifest_path': manifest_loc,
        'cache_path': str(cache_path),
        'manifest': manifest,
    }


def sync_linux_tools_to_drive(
    *,
    engine_dir=None,
    tools_dir=None,
    drive_dir=None,
    apps=('filmcraft', 'effectcraft'),
    target_tags=None,
    timeout=180,
):
    """Fetch verified Linux x86_64 Craft tarballs from GitHub Releases into OpenEditCloud/linux-tools/."""
    import upstream_guard

    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    layer1 = probe_layer1(eng, tools_dir, settings=cfg, drive_dir=drive_dir)
    dw_path = (layer1.get('drive_workspace') or {}).get('path')
    rclone_cli = layer1.get('rclone_cli')
    rclone_info = layer1.get('rclone_remote') or {}
    remote_name = rclone_info.get('remote_name') or 'gdrive'
    can_rclone = bool(rclone_cli and rclone_info.get('configured'))
    if not dw_path and not can_rclone:
        return {'status': 'skipped', 'reason': 'No local Drive mount or configured rclone remote', 'synced': {}, 'skipped': {}, 'errors': {}}

    env = _merged_env(eng, cfg)
    existing_sizes = {}
    if dw_path:
        lt_dir = Path(dw_path) / 'linux-tools'
        lt_dir.mkdir(parents=True, exist_ok=True)
        for p in lt_dir.glob('*.tar.gz'):
            if p.is_file():
                existing_sizes[p.name] = p.stat().st_size
    elif can_rclone:
        for item in _rclone_lsjson(rclone_cli, f'{remote_name}:OpenEditCloud/linux-tools', env=env, files_only=True):
            existing_sizes[str(item.get('Name') or '')] = int(item.get('Size') or 0)

    repo_map = dict(upstream_guard.TRACKED_REPOS)
    wanted = [a for a in (apps or tuple(repo_map)) if a in repo_map]
    synced = {}
    skipped = {}
    errors = {}
    with tempfile.TemporaryDirectory(prefix='oe-linux-tools-') as tmp:
        tmp_dir = Path(tmp)
        for app_id in wanted:
            repo = repo_map[app_id]
            try:
                pinned_tag = (target_tags or {}).get(app_id)
                if pinned_tag:
                    rel = upstream_guard._fetch_github_release_by_tag(repo, pinned_tag, timeout=min(int(timeout), 30))
                else:
                    rel = upstream_guard._fetch_github_latest_release(repo, timeout=min(int(timeout), 30))
                tag = str(rel.get('tag_name') or '').lstrip('vV')
                asset, sums_asset = upstream_guard._select_linux_asset(app_id, tag, rel.get('assets'))
                if not asset or not asset.get('download_url'):
                    errors[app_id] = f'Release {rel.get("tag_name")} missing linux-x86_64.tar.gz'
                    continue
                fname = asset['name']
                expected_size = asset.get('size')
                if fname in existing_sizes and (expected_size is None or existing_sizes[fname] == expected_size):
                    skipped[app_id] = {'filename': fname, 'version': tag, 'reason': 'already_present'}
                    continue
                expected_sha = upstream_guard._expected_sha256(asset, sums_asset, repo, timeout=min(int(timeout), 30))
                local_pkg = tmp_dir / fname
                actual_sha = upstream_guard._download_verified_zip(
                    asset['download_url'], local_pkg, expected_sha, repo, timeout=int(timeout),
                )
                if dw_path:
                    shutil.copy2(local_pkg, Path(dw_path) / 'linux-tools' / fname)
                if can_rclone and not dw_path:
                    _rclone_copyto(rclone_cli, local_pkg, f'{remote_name}:OpenEditCloud/linux-tools/{fname}', env=env, timeout=int(timeout))
                synced[app_id] = {'filename': fname, 'version': tag, 'size_bytes': local_pkg.stat().st_size, 'sha256': actual_sha}
            except Exception as exc:
                errors[app_id] = str(exc)

    return {
        'status': 'failed' if (errors and not synced and not skipped) else ('partial' if errors else 'passed'),
        'synced': synced,
        'skipped': skipped,
        'errors': errors,
    }


def bootstrap_cloud(
    *,
    engine_dir=None,
    tools_dir=None,
    drive_dir=None,
    sync_linux_tools=True,
    enable_thin_mode=False,
    live=True,
):
    """Idempotent new-user cloud onboarding: ensure colab CLI + rclone, init Drive workspace, sync Linux tools, and emit next steps."""
    eng = _resolve_engine_dir(engine_dir)
    tools_root = _resolve_tools_dir(tools_dir)
    cfg = read_cloud_settings(eng)
    steps = []
    next_actions = []

    layer1 = probe_layer1(eng, tools_root, settings=cfg, drive_dir=drive_dir)
    if not layer1['checks']['colab_cli']:
        import extensions
        res = extensions.install_extension('colab', tools_dir=tools_root, engine_dir=eng)
        steps.append({'step': 'install_colab_cli', 'status': 'done', 'detail': res.get('runtime', {})})
    else:
        steps.append({'step': 'install_colab_cli', 'status': 'already_ready', 'path': layer1['colab_cli']})

    if not layer1['checks']['rclone_cli']:
        try:
            rc_bin = ensure_rclone_installed(tools_dir=tools_root, engine_dir=eng)
            steps.append({'step': 'install_rclone', 'status': 'done', 'path': str(rc_bin)})
        except Exception as exc:
            steps.append({'step': 'install_rclone', 'status': 'failed', 'error': str(exc)})
            next_actions.append(f'自动下载 rclone 失败（{exc}），请配置代理或手动安装 rclone 并加入 PATH。')
    else:
        steps.append({'step': 'install_rclone', 'status': 'already_ready', 'path': layer1['rclone_cli']})

    layer1 = probe_layer1(eng, tools_root, settings=cfg, drive_dir=drive_dir)
    if not layer1['checks']['colab_auth']:
        steps.append({'step': 'colab_auth', 'status': 'needs_user'})
        colab_cmd = f'"{layer1["colab_cli"]}" usage' if layer1['colab_cli'] else 'colab usage'
        next_actions.append(f'在终端运行 `{colab_cmd}` 完成 Google Colab OAuth 授权。')
    else:
        steps.append({'step': 'colab_auth', 'status': 'ready', 'source': layer1['colab_auth'].get('source')})

    rc_remote = layer1.get('rclone_remote') or {}
    remote_name = rc_remote.get('remote_name') or 'gdrive'
    if not layer1['checks']['rclone_remote']:
        steps.append({'step': 'rclone_remote', 'status': 'needs_user', 'remote': remote_name})
        next_actions.append(
            f'在终端运行 `rclone config create {remote_name} drive scope=drive` 绑定 Google Drive（强烈建议顺带填写你自己在 Google Cloud Console 创建的桌面应用 OAuth client_id/client_secret，可避免 rclone 公共客户端触发 Google 403 rate_limit_exceeded 限流）。'
        )
    else:
        steps.append({'step': 'rclone_remote', 'status': 'ready', 'remote': remote_name, 'has_custom_client_id': rc_remote.get('has_custom_client_id')})

    linux_sync = None
    manifest_res = None
    if layer1['drive_workspace']['mounted'] or layer1['checks']['rclone_remote']:
        if sync_linux_tools:
            linux_sync = sync_linux_tools_to_drive(engine_dir=eng, tools_dir=tools_root, drive_dir=drive_dir)
            steps.append({'step': 'sync_linux_tools', 'status': linux_sync['status'], 'detail': linux_sync})
        manifest_res = init_manifest(drive_dir=drive_dir, engine_dir=eng, tools_dir=tools_root, live=live)
        steps.append({'step': 'init_manifest', 'status': manifest_res['status'], 'mode': manifest_res['mode'], 'path': manifest_res['manifest_path']})

    if enable_thin_mode:
        import extensions
        extensions.save_settings(eng, compute_mode='cloud_thin')
        steps.append({'step': 'enable_cloud_thin', 'status': 'done'})

    final_status = probe_cloud_status(engine_dir=eng, tools_dir=tools_root, live=False, drive_dir=drive_dir)
    return {
        'status': 'ready' if final_status['ready'] else 'needs_auth',
        'ready': final_status['ready'],
        'steps': steps,
        'next_actions': next_actions,
        'linux_sync': linux_sync,
        'manifest': (manifest_res or {}).get('manifest'),
        'cloud_status': final_status,
    }


def clean_cached_models(
    *,
    keys=None,
    all_models=False,
    engine_dir=None,
    tools_dir=None,
    drive_dir=None,
):
    """Delete lazy-cached model directories from OpenEditCloud/models/ and refresh manifest."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    layer1 = probe_layer1(eng, tools_dir, settings=cfg, drive_dir=drive_dir)
    layer2 = probe_layer2(layer1, eng)
    existing_map = dict(layer2.get('cached_models') or {})

    target_keys = list(existing_map.keys()) if all_models else list(keys or [])
    if not target_keys:
        raise ValueError('Specify --keys <model_key,...> or --all')
    for k in target_keys:
        if not _SAFE_MODEL_KEY_RE.fullmatch(str(k or '')):
            raise ValueError(f'Invalid cached model key: {k!r}')

    dw_path = (layer1.get('drive_workspace') or {}).get('path')
    rclone_cli = layer1.get('rclone_cli')
    rclone_info = layer1.get('rclone_remote') or {}
    remote_name = rclone_info.get('remote_name') or 'gdrive'
    can_rclone = bool(rclone_cli and rclone_info.get('configured'))
    env = _merged_env(eng, cfg)

    removed = []
    freed_bytes = 0
    for k in target_keys:
        meta = existing_map.get(k) or {}
        if isinstance(meta.get('total_bytes'), int):
            freed_bytes += meta['total_bytes']
        deleted = False
        if dw_path:
            local_dir = Path(dw_path) / 'models' / k
            if local_dir.is_dir():
                shutil.rmtree(local_dir)
                deleted = True
        if can_rclone and not dw_path:
            proc = _rclone_run(rclone_cli, ['purge', f'{remote_name}:OpenEditCloud/models/{k}'], env=env, timeout=120)
            if proc.returncode == 0:
                deleted = True
        if deleted or k in existing_map:
            removed.append(k)

    # Also prune stale entries from local cache + Drive manifest before re-scanning
    cache_path = _cache_manifest_path(eng)
    manifest_targets = [cache_path]
    if dw_path:
        manifest_targets.append(Path(dw_path) / 'cloud-manifest.json')
    for mpath in manifest_targets:
        parsed, _ = _read_manifest_file(mpath)
        if parsed and isinstance(parsed.get('cached_models'), dict):
            for k in removed:
                parsed['cached_models'].pop(k, None)
            runtime_common.write_json_atomic(mpath, parsed)
    if can_rclone and not dw_path:
        raw = _rclone_cat(rclone_cli, f'{remote_name}:OpenEditCloud/cloud-manifest.json', env=env)
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and isinstance(parsed.get('cached_models'), dict):
                    for k in removed:
                        parsed['cached_models'].pop(k, None)
                    runtime_common.write_json_atomic(cache_path, parsed)
                    _rclone_copyto(rclone_cli, cache_path, f'{remote_name}:OpenEditCloud/cloud-manifest.json', env=env)
            except ValueError:
                pass

    refreshed = init_manifest(drive_dir=drive_dir, engine_dir=eng, tools_dir=tools_dir, live=False)
    remaining = (refreshed.get('manifest') or {}).get('cached_models') or {}
    return {
        'status': 'cleaned',
        'removed': removed,
        'freed_bytes': freed_bytes,
        'remaining': remaining,
    }


_LOCAL_OP_TO_CLOUD_TASK = {
    'matting': 'matting-hr',
    'transcribe': 'transcribe',
    'separate': 'separate',
    'depth': 'depth',
    'shot-search': 'shot-search',
    'interpolate': 'rife-vfi',
}


def _is_local_op_ready(operation, *, require_full=False):
    op = str(operation or '').strip().lower()
    if op == 'interpolate':
        return runtime_paths.discover_rife_cli() is not None
    local_models = runtime_paths.discover_local_models()
    if op == 'matting':
        m = local_models.get('matting') or {}
        m_ok = bool(m.get('available') and (not require_full or runtime_paths.is_full_strength_local_model('matting', m.get('path'))))
        return bool(
            m_ok
            or (local_models.get('rvm') or {}).get('available')
            or (local_models.get('matanyone2') or {}).get('available')
        )
    if op == 'transcribe':
        w = local_models.get('whisper') or {}
        w_ok = bool(w.get('available') and (not require_full or runtime_paths.is_full_strength_local_model('whisper', w.get('path'))))
        return bool(w_ok or runtime_paths.discover_whisperx_python())
    if op == 'separate':
        return bool((local_models.get('demucs') or {}).get('available'))
    if op == 'depth':
        return bool((local_models.get('depth') or {}).get('available') or (local_models.get('depth_video') or {}).get('available'))
    if op == 'shot-search':
        s = local_models.get('siglip2') or {}
        return bool(s.get('available') and (not require_full or runtime_paths.is_full_strength_local_model('siglip2', s.get('path'))))
    return False


def maybe_route_to_cloud(
    operation,
    *,
    input_path,
    out_dir,
    params=None,
    model=None,
    local_ready=None,
    force_local=False,
    engine_dir=None,
    tools_dir=None,
):
    """Transparently dispatch supported local AI operations to Colab when OPENEDIT_COMPUTE_MODE requires cloud execution."""
    task_name = _LOCAL_OP_TO_CLOUD_TASK.get(str(operation or '').strip().lower())
    if not task_name:
        return None

    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    mode = cfg.get('compute_mode') or 'local'
    if mode == 'local':
        return None

    wants_local = bool(
        force_local or os.environ.get('OPENEDIT_FORCE_LOCAL', '').strip().lower() in ('1', 'true', 'yes')
    )
    if wants_local:
        allow_override = os.environ.get('OPENEDIT_ALLOW_THIN_LOCAL_OVERRIDE', '').strip().lower() in ('1', 'true', 'yes')
        if mode == 'cloud_thin' and not allow_override:
            raise RuntimeError(
                f'当前为轻薄本云端模式 (cloud_thin)，已禁止通过 --local-only 在本机运行残血/重算力 AI 模型 ({operation})。'
                '请去掉 --local-only 自动走 Colab 云端满血模型（多段素材请合入同一批 `openedit cloud batch`，支持 `input_from_task` 原位串联）；'
                '如确需临时强制本机调试，请显式设置环境变量 OPENEDIT_ALLOW_THIN_LOCAL_OVERRIDE=1 或切换算力模式为 hybrid/local。'
            )
        return None

    if local_ready is None:
        is_local_any = _is_local_op_ready(operation, require_full=False)
        is_local_full = _is_local_op_ready(operation, require_full=True)
    else:
        is_local_any = bool(local_ready)
        is_local_full = bool(local_ready)
    if mode == 'hybrid' and is_local_full:
        return None

    layer1 = probe_layer1(eng, tools_dir, settings=cfg)
    if not layer1['ready']:
        if is_local_any:
            return None
        hint = (
            '请运行 `openedit cloud bootstrap --live` 完成初始化，或切换为 hybrid/local 模式。'
            if mode == 'cloud_thin'
            else '请运行 `openedit cloud bootstrap --live` 完成初始化，或附加 `--local-only` 仅走本机。'
        )
        raise RuntimeError(f'当前算力模式为 {mode}，本地未安装 {operation} 模型且云端 Colab/Drive 尚未就绪。{hint}')

    out_root = Path(out_dir).expanduser().resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    spec = {
        'id': 't1',
        'task': task_name,
        'input': str(Path(input_path).expanduser().resolve()),
        'params': dict(params or {}),
    }
    if model and str(model).lower() not in ('auto', 'default'):
        spec['model'] = str(model)
    report = run_cloud_batch([spec], out_dir=out_root, engine_dir=eng, tools_dir=tools_dir)
    if report['status'] != 'passed':
        raise RuntimeError(f"Cloud {task_name} failed. See {report['batch_report']}")
    task_dir = Path(report['out_dir']) / 't1'
    if task_dir.is_dir():
        for artifact in task_dir.iterdir():
            dst = out_root / artifact.name
            if artifact.is_file():
                shutil.copy2(artifact, dst)
            elif artifact.is_dir():
                shutil.copytree(artifact, dst, dirs_exist_ok=True)
    first_res = (report.get('results') or [{}])[0]
    return {
        'status': 'ok',
        'routed_to': 'colab',
        'compute_mode': mode,
        'operation': operation,
        'cloud_task': task_name,
        'gpu': report.get('gpu'),
        'out_dir': str(out_root),
        'model_id': first_res.get('model_id') or report.get('tasks', [{}])[0].get('model'),
        'outputs': first_res.get('outputs') or [],
        'batch_id': report.get('batch_id'),
        'elapsed_sec': first_res.get('elapsed_sec'),
    }


def stop_all(engine_dir=None, tools_dir=None, *, timeout=60):
    """Stop all active Colab assignments (`colab stop --all`), prune stale sessions, and verify active == 0."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    layer1 = probe_layer1(eng, tools_dir, settings=cfg)
    colab_cli = layer1.get('colab_cli')
    if not colab_cli:
        raise ValueError('google-colab-cli not found; install `colab` extension first')
    env = _merged_env(eng, cfg)

    stop_proc = colab_sr._run_colab(colab_cli, ['stop', '--all'], env=env, timeout=timeout, allow_exit_codes=(0, 1, 2))
    colab_sr._run_colab(colab_cli, ['sessions'], env=env, timeout=30, allow_exit_codes=(0, 1))
    live_info = probe_live(layer1, eng)
    active = live_info.get('active_assignments')
    if active == 0:
        _clear_persistent_session(eng)
    return {
        'status': 'stopped' if active == 0 else 'warning',
        'stop_rc': stop_proc.returncode,
        'stop_output': (stop_proc.stdout or stop_proc.stderr or '').strip()[-600:],
        'active_assignments': active,
        'balance': live_info.get('balance'),
        'live': live_info,
    }


def start_persistent_session(
    *,
    profile=None,
    session_name=None,
    dry_run=False,
    engine_dir=None,
    tools_dir=None,
):
    """Allocate (or reuse) a warm persistent Colab GPU session for iterative workflows."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    prof_id = (profile or cfg.get('cloud_profile') or 'l4-24g').lower()
    if prof_id not in CLOUD_PROFILES:
        raise ValueError(f'Unknown cloud profile: {prof_id}')
    primary_gpu = CLOUD_PROFILES[prof_id]['gpu']
    gpu_chain = _gpu_fallback_chain(primary_gpu)
    sname = _validate_session_name(session_name or DEFAULT_WORK_SESSION)

    layer1 = probe_layer1(eng, tools_dir, settings=cfg)
    if dry_run:
        return {
            'status': 'dry_run',
            'session_name': sname,
            'profile': prof_id,
            'gpu': primary_gpu,
            'gpu_fallback_chain': list(gpu_chain),
            'layer1_ready': layer1['ready'],
        }

    checks = layer1.get('checks') or {}
    if not (checks.get('colab_cli') and checks.get('colab_auth')):
        raise ValueError('Colab CLI or authentication not ready (check colab install and credentials)')
    colab_cli = layer1['colab_cli']
    env = _merged_env(eng, cfg)

    now = _now_iso()
    if _server_has_session(colab_cli, sname, env):
        existing = _read_persistent_session(eng) or {}
        live_info = probe_live(layer1, eng)
        state = {
            'session_name': sname,
            'gpu': existing.get('gpu') or primary_gpu,
            'profile': existing.get('profile') or prof_id,
            'started_at': existing.get('started_at') or now,
            'last_used_at': now,
            'usage_rate_per_hr': live_info.get('usage_rate_per_hr'),
        }
        _write_persistent_session(eng, state)
        return {
            'status': 'already_running',
            'reused': True,
            'session_name': sname,
            'gpu': state['gpu'],
            'profile': state['profile'],
            'active_assignments': live_info.get('active_assignments'),
            'balance': live_info.get('balance'),
            'usage_rate_per_hr': live_info.get('usage_rate_per_hr'),
            'live': live_info,
        }

    chosen_gpu = _allocate_gpu_session(colab_cli, sname, gpu_chain, env)
    live_info = probe_live(layer1, eng)
    state = {
        'session_name': sname,
        'gpu': chosen_gpu,
        'profile': prof_id,
        'started_at': now,
        'last_used_at': now,
        'usage_rate_per_hr': live_info.get('usage_rate_per_hr'),
    }
    _write_persistent_session(eng, state)
    return {
        'status': 'started',
        'reused': False,
        'session_name': sname,
        'gpu': chosen_gpu,
        'profile': prof_id,
        'active_assignments': live_info.get('active_assignments'),
        'balance': live_info.get('balance'),
        'usage_rate_per_hr': live_info.get('usage_rate_per_hr'),
        'live': live_info,
    }


def stop_persistent_session(
    *,
    session_name=None,
    engine_dir=None,
    tools_dir=None,
    timeout=60,
):
    """Stop the active persistent Colab GPU session and clear its local marker."""
    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    layer1 = probe_layer1(eng, tools_dir, settings=cfg)
    colab_cli = layer1.get('colab_cli')
    if not colab_cli:
        raise ValueError('google-colab-cli not found; install `colab` extension first')
    saved = _read_persistent_session(eng)
    target = _validate_session_name(session_name) if session_name else ((saved or {}).get('session_name') or DEFAULT_WORK_SESSION)
    env = _merged_env(eng, cfg)

    stop_proc = colab_sr._run_colab(colab_cli, ['stop', '-s', target], env=env, timeout=timeout, allow_exit_codes=(0, 1, 2))
    colab_sr._run_colab(colab_cli, ['sessions'], env=env, timeout=30, allow_exit_codes=(0, 1))
    live_info = probe_live(layer1, eng)
    active = live_info.get('active_assignments')
    if active == 0 and saved and saved.get('session_name') == target:
        _clear_persistent_session(eng)
    return {
        'status': 'stopped' if active == 0 else 'warning',
        'session_name': target,
        'stop_rc': stop_proc.returncode,
        'active_assignments': active,
        'balance': live_info.get('balance'),
        'live': live_info,
    }


_PRESHRINK_MIN_BYTES = 2 * 1024 * 1024
_PARALLEL_SPLIT_MIN_BYTES = 20 * 1024 * 1024
_IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}


def _sha256_full(local_path):
    return file_hash.sha256(local_path)


def _sha256_prefix(local_path, length=16):
    return _sha256_full(local_path)[:length]


def _parse_drive_uri(raw_input):
    """Parse drive://[OpenEditCloud/]<rel_path> URI into normalized OpenEditCloud-relative POSIX path."""
    raw = str(raw_input or '').strip()
    if not raw.lower().startswith('drive://'):
        return None
    rel = raw[8:].replace('\\', '/').strip('/')
    if rel.lower().startswith('openeditcloud/'):
        rel = rel[len('openeditcloud/'):]
    elif rel.lower() == 'openeditcloud':
        rel = ''
    parts = [p for p in rel.split('/') if p]
    if not parts or any(p in ('.', '..') for p in parts):
        raise ValueError(f'Invalid Drive input URI: {raw_input!r}')
    return '/'.join(parts)


def _remote_file_size(rclone_cli, remote_name, rel_path, env):
    """Query exact file size in OpenEditCloud/<rel_path> via rclone lsf, returning None if absent."""
    if not rclone_cli:
        return None
    norm_rel = str(rel_path).replace('\\', '/').strip('/')
    proc = subprocess.run(
        [
            str(rclone_cli), 'lsf', '--format', 's', f'{remote_name}:OpenEditCloud/{norm_rel}',
            '--contimeout', '15s', '--timeout', '30s', '--retries', '2',
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=45,
        env=env,
        creationflags=_NO_WIN,
    )
    if proc.returncode != 0:
        return None
    for line in (proc.stdout or '').splitlines():
        s = line.strip()
        if s.isdigit():
            return int(s)
    return None


def _prepare_smart_upload(task_name, src_path, params, tmp_dir):
    """Losslessly strip audio or build light analysis proxy for non-visual tasks; visual tasks stay byte-identical."""
    src = Path(src_path)
    p = params or {}
    if task_name not in ('transcribe', 'separate', 'vlm-review', 'blooper-qc', 'shot-search') or p.get('no_preshrink'):
        return src, None
    try:
        orig_sz = src.stat().st_size
    except OSError:
        return src, None
    if orig_sz < _PRESHRINK_MIN_BYTES:
        return src, None

    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        return src, None

    suf = src.suffix.lower()
    out_file = None
    cmd = None
    tag = None
    if task_name == 'transcribe':
        if suf == '.flac':
            return src, None
        out_file = Path(tmp_dir) / f'{src.stem}_asr16k.flac'
        cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src), '-vn', '-ar', '16000', '-ac', '1', '-c:a', 'flac', str(out_file)]
        tag = '16kHz mono FLAC'
    elif task_name == 'separate':
        if suf == '.flac':
            return src, None
        out_file = Path(tmp_dir) / f'{src.stem}_sep44k.flac'
        cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src), '-vn', '-ar', '44100', '-ac', '2', '-c:a', 'flac', str(out_file)]
        tag = '44.1kHz stereo FLAC'
    elif task_name == 'vlm-review':
        if suf in _IMAGE_EXTS:
            return src, None
        out_file = Path(tmp_dir) / f'{src.stem}_vlmproxy.mp4'
        cmd = [
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src),
            '-an', '-vf', "scale='min(960,iw)':-2:flags=lanczos", '-r', '4',
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '26', '-pix_fmt', 'yuv420p', str(out_file),
        ]
        tag = '960p/4fps analysis proxy'
    elif task_name == 'blooper-qc':
        if suf in _IMAGE_EXTS:
            return src, None
        out_file = Path(tmp_dir) / f'{src.stem}_qcproxy.mp4'
        cmd = [
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src),
            '-an', '-vf', "scale='min(1280,iw)':-2:flags=lanczos", '-r', '8',
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p', str(out_file),
        ]
        tag = '1280p/8fps QC proxy'
    elif task_name == 'shot-search':
        if suf in _IMAGE_EXTS:
            return src, None
        try:
            pfps = max(2.0, min(8.0, float(p.get('sample_fps') or 1.0)))
        except (TypeError, ValueError):
            pfps = 2.0
        out_file = Path(tmp_dir) / f'{src.stem}_searchproxy.mp4'
        cmd = [
            ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src),
            '-an', '-vf', "scale='min(768,iw)':-2:flags=lanczos", '-r', f'{pfps:.3f}',
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '24', '-pix_fmt', 'yuv420p', str(out_file),
        ]
        tag = f'768p/{pfps:.1f}fps search proxy'

    if not cmd or out_file is None:
        return src, None
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=_NO_WIN,
    )
    if proc.returncode == 0 and out_file.is_file():
        new_sz = out_file.stat().st_size
        if 0 < new_sz < orig_sz:
            _log_progress(
                f'smart pre-shrink ({task_name} -> {tag}): '
                f'{orig_sz / (1024*1024):.1f} MB -> {new_sz / (1024*1024):.1f} MB'
            )
            return out_file, {'mode': tag, 'orig_bytes': orig_sz, 'shrunk_bytes': new_sz}
    return src, None


def _stage_striped_to_drive(local_path, rclone_cli, remote_name, env, *, num_parts=4):
    """Split a large file byte-for-byte into parallel parts for multi-stream Drive upload with atomic manifest."""
    src = Path(local_path).resolve()
    total_bytes = src.stat().st_size
    full_sha = _sha256_full(src)
    digest = full_sha[:16]
    remote_rel_dir = f'inputs/{digest}_parts'
    if _remote_file_size(rclone_cli, remote_name, f'{remote_rel_dir}/manifest.json', env) is not None:
        _log_progress(f'Drive striped input cache HIT for {src.name} (OpenEditCloud/{remote_rel_dir})')
        return remote_rel_dir

    n = max(2, min(int(num_parts), math.ceil(total_bytes / (6 * 1024 * 1024))))
    part_size = math.ceil(total_bytes / n)
    _log_progress(
        f'striped upload {src.name} ({total_bytes / (1024*1024):.1f} MB) -> {n} parallel parts to OpenEditCloud/{remote_rel_dir}...'
    )
    with tempfile.TemporaryDirectory(prefix='oe-stripe-') as td:
        td_p = Path(td)
        parts_dir = td_p / 'parts'
        parts_dir.mkdir(parents=True, exist_ok=True)
        parts_meta = []
        with open(src, 'rb') as fh:
            for idx in range(n):
                remaining = part_size
                pname = f'part_{idx:03d}.bin'
                pfile = parts_dir / pname
                written = 0
                with open(pfile, 'wb') as pf:
                    while remaining > 0:
                        blk = fh.read(min(1024 * 1024, remaining))
                        if not blk:
                            break
                        pf.write(blk)
                        written += len(blk)
                        remaining -= len(blk)
                if written > 0:
                    parts_meta.append({'name': pname, 'bytes': written})
                else:
                    pfile.unlink(missing_ok=True)

        up_timeout = min(7200, max(600, int((total_bytes / (1024 * 1024)) * 2.5) + 300))
        proc = subprocess.run(
            [
                str(rclone_cli), 'copy', str(parts_dir), f'{remote_name}:OpenEditCloud/{remote_rel_dir}',
                '--transfers', str(len(parts_meta)), '--checkers', str(len(parts_meta)),
                '--size-only', '--retries', '8', '--low-level-retries', '15', '--retries-sleep', '2s',
                '--contimeout', '20s', '--timeout', '60s', '--expect-continue-timeout', '5s',
                '--drive-chunk-size', '8M', '--drive-upload-cutoff', '8M',
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=up_timeout,
            env=env,
            creationflags=_NO_WIN,
        )
        if proc.returncode != 0:
            raise RuntimeError(f'rclone striped upload failed: {(proc.stderr or proc.stdout or "").strip()[-600:]}')

        manifest_file = td_p / 'manifest.json'
        manifest_file.write_text(json.dumps({
            'filename': src.name,
            'total_bytes': total_bytes,
            'sha256': full_sha,
            'parts': parts_meta,
        }, ensure_ascii=False, indent=2), encoding='utf-8')
        mproc = subprocess.run(
            [
                str(rclone_cli), 'copyto', str(manifest_file), f'{remote_name}:OpenEditCloud/{remote_rel_dir}/manifest.json',
                '--retries', '5', '--low-level-retries', '10', '--contimeout', '20s', '--timeout', '45s',
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=120,
            env=env,
            creationflags=_NO_WIN,
        )
        if mproc.returncode != 0:
            raise RuntimeError(f'rclone manifest upload failed: {(mproc.stderr or mproc.stdout or "").strip()[-400:]}')
    return remote_rel_dir


def _stage_to_drive(local_path, remote_dir, rclone_cli, remote_name, drive_root, env):
    src = Path(local_path).resolve()
    size_mb = src.stat().st_size / (1024 * 1024) if src.is_file() else 0.0
    if rclone_cli:
        up_timeout = min(7200, max(600, int(size_mb * 2.5) + 300))
        _log_progress(f'uploading {src.name} ({size_mb:.1f} MB) via rclone to OpenEditCloud/{remote_dir}...')
        proc = subprocess.run(
            [
                str(rclone_cli), 'copy', str(src), f'{remote_name}:OpenEditCloud/{remote_dir}',
                '--size-only', '-v',
                '--retries', '8', '--low-level-retries', '15', '--retries-sleep', '2s',
                '--contimeout', '20s', '--timeout', '60s', '--expect-continue-timeout', '5s',
                '--drive-chunk-size', '8M', '--drive-upload-cutoff', '8M',
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=up_timeout,
            env=env,
            creationflags=_NO_WIN,
        )
        if proc.returncode != 0:
            raise RuntimeError(f'rclone copy upload failed: {(proc.stderr or proc.stdout or "").strip()[-600:]}')
        err_txt = (proc.stderr or '') + '\n' + (proc.stdout or '')
        if 'Skipped copy' in err_txt or 'There was nothing to transfer' in err_txt:
            _log_progress(f'Drive input cache HIT for {src.name} (OpenEditCloud/{remote_dir}, skipped re-upload)')
        return f'{remote_name}:OpenEditCloud/{remote_dir}/{src.name}'
    if drive_root is not None:
        dst_dir = Path(drive_root) / remote_dir
        dst_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst_dir / src.name)
        return f'{remote_name}:OpenEditCloud/{remote_dir}/{src.name}'
    raise RuntimeError('Neither rclone CLI nor local Drive folder is available to stage inputs')


def _build_remote_cloud_script(task, remote_name, remote_scratch_dir, spec):
    """Compile single-task remote script via unified cloud_tasks batch compiler."""
    item = cloud_tasks.validate_task_spec(
        {'id': 't1', 'task': task, **(spec or {})},
        idx=0,
        commercial_only=False,
        require_inputs=False,
    )
    return cloud_tasks.build_batch_remote_script(remote_name, remote_scratch_dir, [item])


def _merge_batch_verified_models(engine_dir, layer1, batch_report):
    """Update cloud-manifest.json and local cache with newly verified models from a batch run."""
    verified_updates = {}
    gpu = batch_report.get('gpu')
    for t in batch_report.get('tasks') or []:
        if t.get('status') != 'passed':
            continue
        vkey = t.get('verified_key')
        if not vkey:
            continue
        verified_updates[vkey] = {
            'status': 'verified',
            'model_id': t.get('model_id'),
            'gpu': t.get('gpu') or gpu,
            'elapsed_sec': t.get('elapsed_sec'),
            'peak_vram_gb': t.get('peak_vram_gb'),
            'license': t.get('license'),
            'verified_at': _now_iso(),
        }
    cached_updates = {}
    for cm in batch_report.get('cached_models') or []:
        if isinstance(cm, dict) and cm.get('cache_key'):
            cached_updates[cm['cache_key']] = {
                'cache_key': cm['cache_key'],
                'source_repo': cm.get('source_repo'),
                'cache_status': cm.get('cache_status'),
                'total_bytes': cm.get('total_bytes'),
                'file_count': cm.get('file_count'),
                'cached_at': cm.get('cached_at'),
            }
    if not verified_updates and not cached_updates:
        return {}

    eng = _resolve_engine_dir(engine_dir)
    cache_path = _cache_manifest_path(eng)
    drive_root = (layer1.get('drive_workspace') or {}).get('path')
    targets = [cache_path]
    if drive_root:
        targets.append(Path(drive_root) / 'cloud-manifest.json')
    for target in targets:
        data, _ = _read_manifest_file(target)
        if data is None:
            if target == cache_path or target.parent.is_dir():
                cfg = read_cloud_settings(eng)
                data = {
                    'schemaVersion': 1,
                    'engine_version': __version__,
                    'active_profile': cfg['cloud_profile'],
                    'commercial_only': cfg['commercial_only'],
                    'linux_tools': {},
                    'cached_models': {},
                    'verified_models': {},
                }
            else:
                continue
        if verified_updates:
            vm = dict(data.get('verified_models') or {})
            vm.update(verified_updates)
            data['verified_models'] = vm
            data['last_live_verified_at'] = _now_iso()
        if cached_updates:
            cm_map = dict(data.get('cached_models') or {})
            cm_map.update(cached_updates)
            data['cached_models'] = cm_map
        data['updated_at'] = _now_iso()
        runtime_common.write_json_atomic(target, data)
    return verified_updates


def _gpu_fallback_chain(primary_gpu):
    if primary_gpu == 'A100':
        return ('A100', 'L4', 'T4')
    if primary_gpu == 'L4':
        return ('L4', 'T4')
    return (primary_gpu,)


def _log_progress(msg):
    sys.stderr.write(f'[openedit-cloud] {msg}\n')
    sys.stderr.flush()


def _read_optional_hf_token(engine_dir):
    tok = (os.environ.get('HF_TOKEN') or os.environ.get('OPENEDIT_HF_TOKEN') or '').strip()
    if tok:
        return tok
    cfg_path = Path(engine_dir) / 'config.env'
    if cfg_path.is_file():
        for line in cfg_path.read_text(encoding='utf-8-sig').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            key, _, val = stripped.partition('=')
            if key.strip() in ('HF_TOKEN', 'OPENEDIT_HF_TOKEN'):
                v = val.strip().strip('"\'').strip()
                if v:
                    return v
    return ''


def _extract_drive_oauth_payload(conf_path, remote_name, *, hf_token=''):
    """Extract Drive OAuth credentials from local rclone.conf without invoking rclone on Colab."""
    cp = configparser.ConfigParser()
    cp.read(str(conf_path), encoding='utf-8-sig')
    if remote_name not in cp:
        raise ValueError(f'Remote section [{remote_name}] not found in {conf_path}')
    sec = cp[remote_name]
    tok = json.loads(sec.get('token') or '{}')
    refresh_token = tok.get('refresh_token')
    client_id = sec.get('client_id') or ''
    client_secret = sec.get('client_secret') or ''
    if not refresh_token or not client_id or not client_secret:
        raise ValueError(f'Incomplete OAuth credentials in [{remote_name}] of {conf_path}')
    payload = {
        'client_id': client_id,
        'client_secret': client_secret,
        'refresh_token': refresh_token,
        'access_token': tok.get('access_token'),
    }
    if hf_token:
        payload['hf_token'] = hf_token
    return payload


class _RemoteBatchFatalError(RuntimeError):
    """Non-retryable remote batch failure (non-zero process exit or unexpected worker death)."""


def _run_colab_with_retry(
    colab_cli,
    args,
    *,
    env,
    timeout=120,
    attempts=3,
    allow_exit_codes=(0,),
    label='colab',
):
    """Retry transient proxy/network errors when talking to Colab runtime gateway."""
    last_exc = None
    max_tries = max(1, int(attempts))
    for attempt in range(max_tries):
        try:
            return colab_sr._run_colab(
                colab_cli,
                args,
                env=env,
                timeout=timeout,
                allow_exit_codes=allow_exit_codes,
            )
        except (ValueError, subprocess.TimeoutExpired, OSError) as exc:
            last_exc = exc
            if attempt + 1 >= max_tries:
                raise
            _log_progress(f'{label} blip ({attempt + 1}/{max_tries}): {exc}')
            time.sleep(min(8.0, 2.0 * (attempt + 1)))
    raise last_exc


def _exec_detached_and_stream(
    colab_cli,
    session_name,
    remote_script_path,
    *,
    env,
    timeout,
    poll_interval=None,
    max_poll_errors=15,
    batch_id='default',
):
    """Run batch script detached inside Colab runtime and stream per-batch log via short polls."""
    run_tag = re.sub(r'[^A-Za-z0-9_-]', '_', str(batch_id or 'default'))[:40] or 'default'
    remote_task_rel = f'content/oe_batch_{run_tag}_task.py'
    remote_task_abs = f'/{remote_task_rel}'
    remote_wrapper_abs = f'/content/oe_batch_{run_tag}_wrapper.py'
    remote_log_abs = f'/tmp/oe_batch_{run_tag}.log'
    remote_done_abs = f'/tmp/oe_batch_{run_tag}.done'
    remote_pid_abs = f'/tmp/oe_batch_{run_tag}.pid'
    _run_colab_with_retry(
        colab_cli,
        ['upload', '-s', session_name, str(remote_script_path), remote_task_rel],
        env=env,
        timeout=120,
        attempts=3,
        label='colab upload task',
    )
    launch_code = (
        "from pathlib import Path\n"
        "import os, subprocess, sys\n"
        f"pid_p = Path({remote_pid_abs!r})\n"
        f"done_p = Path({remote_done_abs!r})\n"
        "if pid_p.is_file() and not done_p.is_file():\n"
        "    try:\n"
        "        old_pid = int(pid_p.read_text(encoding='utf-8').strip())\n"
        "        os.kill(old_pid, 0)\n"
        f"        cmdline_p = Path(f'/proc/{{old_pid}}/cmdline')\n"
        f"        if not cmdline_p.is_file() or {remote_wrapper_abs!r} in cmdline_p.read_bytes().decode('utf-8', 'ignore'):\n"
        "            print(f'OE_LAUNCHED:{old_pid}', flush=True)\n"
        "            sys.exit(0)\n"
        "    except Exception:\n"
        "        pass\n"
        "wrapper = (\n"
        "    'import subprocess, sys\\n'\n"
        "    'from pathlib import Path\\n'\n"
        f"    \"Path({remote_done_abs!r}).unlink(missing_ok=True)\\n\"\n"
        f"    \"with open({remote_log_abs!r}, 'wb') as _lf:\\n\"\n"
        f"    \"    _p = subprocess.run([sys.executable, '-u', {remote_task_abs!r}], stdout=_lf, stderr=subprocess.STDOUT)\\n\"\n"
        f"    \"Path({remote_done_abs!r}).write_text(str(_p.returncode), encoding='utf-8')\\n\"\n"
        ")\n"
        f"Path({remote_wrapper_abs!r}).write_text(wrapper, encoding='utf-8')\n"
        f"Path({remote_log_abs!r}).write_bytes(b'')\n"
        "done_p.unlink(missing_ok=True)\n"
        "proc = subprocess.Popen(\n"
        f"    [sys.executable, '-u', {remote_wrapper_abs!r}],\n"
        "    start_new_session=True,\n"
        "    stdin=subprocess.DEVNULL,\n"
        "    stdout=subprocess.DEVNULL,\n"
        "    stderr=subprocess.DEVNULL,\n"
        ")\n"
        "pid_p.write_text(str(proc.pid), encoding='utf-8')\n"
        "print(f'OE_LAUNCHED:{proc.pid}', flush=True)\n"
    )
    with tempfile.TemporaryDirectory(prefix='oe-cloud-poll-') as tmp:
        tmp_dir = Path(tmp)
        launch_py = tmp_dir / 'launch.py'
        launch_py.write_text(launch_code, encoding='utf-8')
        _run_colab_with_retry(
            colab_cli,
            ['exec', '-s', session_name, '--timeout', '60', '-f', str(launch_py)],
            env=env,
            timeout=90,
            attempts=2,
            label='colab launch',
        )

        cursor = 0
        consec_err = 0
        tail_buf = []
        t_start = time.monotonic()
        deadline = t_start + float(timeout)
        poll_py = tmp_dir / 'poll.py'
        while time.monotonic() < deadline:
            if poll_interval is not None:
                sleep_sec = float(poll_interval)
            else:
                elapsed = time.monotonic() - t_start
                sleep_sec = 2.0 if elapsed < 30.0 else (4.0 if elapsed < 120.0 else 8.0)
            time.sleep(sleep_sec)
            poll_code = (
                "import json, os\n"
                "from pathlib import Path\n"
                f"cur = {cursor}\n"
                f"log_p = Path({remote_log_abs!r})\n"
                "data = b''\n"
                "if log_p.is_file():\n"
                "    with open(log_p, 'rb') as f:\n"
                "        f.seek(cur)\n"
                "        data = f.read(65536)\n"
                "    next_cur = cur + len(data)\n"
                "else:\n"
                "    next_cur = cur\n"
                f"done_p = Path({remote_done_abs!r})\n"
                "done = done_p.is_file()\n"
                "rc = int(done_p.read_text(encoding='utf-8').strip()) if done else None\n"
                "alive = False\n"
                f"pid_p = Path({remote_pid_abs!r})\n"
                "if pid_p.is_file():\n"
                "    try:\n"
                "        pid = int(pid_p.read_text(encoding='utf-8').strip())\n"
                "        os.kill(pid, 0)\n"
                "        alive = True\n"
                "    except Exception:\n"
                "        alive = False\n"
                "print('OE_POLL:' + json.dumps({'next': next_cur, 'chunk': data.decode('utf-8', 'replace'), 'done': done, 'rc': rc, 'alive': alive}, ensure_ascii=False))\n"
            )
            poll_py.write_text(poll_code, encoding='utf-8')
            try:
                proc = colab_sr._run_colab(
                    colab_cli,
                    ['exec', '-s', session_name, '--timeout', '60', '-f', str(poll_py)],
                    env=env,
                    timeout=90,
                )
                payload = None
                for line in reversed((proc.stdout or '').splitlines()):
                    if line.startswith('OE_POLL:'):
                        payload = json.loads(line[len('OE_POLL:'):])
                        break
                if payload is None:
                    raise ValueError('Missing OE_POLL marker in colab poll output')
                consec_err = 0
                cursor = int(payload.get('next', cursor))
                chunk = payload.get('chunk') or ''
                if chunk:
                    sys.stderr.write(chunk)
                    if not chunk.endswith('\n'):
                        sys.stderr.write('\n')
                    sys.stderr.flush()
                    tail_buf.extend(chunk.splitlines())
                    if len(tail_buf) > 40:
                        tail_buf = tail_buf[-40:]
                if payload.get('done'):
                    rc = payload.get('rc')
                    if rc not in (0, cloud_tasks.PARTIAL_BATCH_EXIT):
                        raise _RemoteBatchFatalError(f'Remote batch failed (exit {rc}): ' + '\n'.join(tail_buf[-15:]))
                    return {'cursor': cursor, 'rc': rc}
                if not payload.get('alive'):
                    raise _RemoteBatchFatalError('Remote batch worker exited unexpectedly without done marker: ' + '\n'.join(tail_buf[-15:]))
            except _RemoteBatchFatalError:
                raise
            except Exception as exc:
                consec_err += 1
                _log_progress(f'poll blip ({consec_err}/{max_poll_errors}): {exc}')
                if consec_err >= int(max_poll_errors):
                    raise RuntimeError(f'Remote batch poll failed after {consec_err} consecutive errors: {exc}') from exc
                time.sleep(min(15.0, 3.0 + consec_err))
        raise TimeoutError(f'Remote batch exceeded timeout ({timeout}s); tail: ' + '\n'.join(tail_buf[-15:]))


def _fetch_batch_outputs(rclone_cli, remote_name, remote_scratch, drive_root, out_path, env, tasks):
    # Download into a new directory even when the caller reuses --out.
    with tempfile.TemporaryDirectory(prefix='.oe-pull-', dir=out_path) as tmp:
        fresh = Path(tmp) / 'rclone'
        fresh.mkdir()
        pull = subprocess.run(
            [
                str(rclone_cli), 'copy', f'{remote_name}:OpenEditCloud/{remote_scratch}/out', str(fresh),
                '--transfers', '4', '--multi-thread-streams', '4', '--multi-thread-cutoff', '16M',
                '--retries', '8', '--low-level-retries', '15', '--retries-sleep', '2s',
                '--contimeout', '20s', '--timeout', '60s',
            ],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1800,
            env=env, creationflags=_NO_WIN,
        )
        if pull.returncode:
            local_out = Path(drive_root) / remote_scratch / 'out' if drive_root else None
            if local_out is None or not local_out.is_dir():
                detail = (pull.stderr or pull.stdout or '').strip()[-1000:]
                raise ValueError(f'rclone copy outputs failed (exit {pull.returncode}): {detail}')
            # Never combine a partial download with the fallback copy.
            fresh = Path(tmp) / 'drive'
            shutil.copytree(local_out, fresh)

        report_path = fresh / 'batch_report.json'
        if not report_path.is_file():
            raise ValueError('Cloud batch did not return batch_report.json')
        report = json.loads(report_path.read_text(encoding='utf-8-sig'))
        batch_id = Path(remote_scratch).name
        expected = {(item['id'], item['task']) for item in tasks}
        results = report.get('tasks') if isinstance(report, dict) else None
        if (
            not isinstance(results, list) or len(results) != len(expected)
            or report.get('batch_id') != batch_id
            or report.get('status') not in ('passed', 'partial_or_failed')
            or any(not isinstance(t, dict) or not isinstance(t.get('id'), str)
                   or not isinstance(t.get('task'), str)
                   or t.get('status') not in ('passed', 'failed') for t in results)
            or {(t['id'], t['task']) for t in results} != expected
        ):
            raise ValueError('Cloud batch report does not match the requested batch and task results')

        for task in results:
            if task['status'] != 'passed':
                continue
            outputs = task.get('outputs')
            if not isinstance(outputs, list) or not outputs:
                raise ValueError(f"Cloud task {task['id']} has no reported outputs")
            for name in outputs:
                if not isinstance(name, str) or not name or Path(name).name != name or name in ('.', '..'):
                    raise ValueError(f"Cloud task {task['id']} has an invalid output name")
                if task.get('intermediate_media_skipped') is True and Path(name).suffix.lower() in cloud_tasks.INTERMEDIATE_VIDEO_EXTS:
                    continue
                if not (fresh / task['id'] / name).exists():
                    raise ValueError(f"Cloud task {task['id']} is missing downloaded output {name}")

        entries = [p for p in fresh.iterdir() if p != report_path]
        lock = out_path / '.oe-publish'
        try:
            lock.mkdir()
            owns_lock = True
        except FileExistsError:
            owns_lock = False
        try:
            names = {tid for tid, _ in expected} | {p.name for p in [*entries, report_path]}
            if not owns_lock or any((out_path / name).exists() for name in names):
                out_path /= batch_id
                out_path.mkdir()
            for entry in entries:
                entry.rename(out_path / entry.name)
            report_path.rename(out_path / report_path.name)
        finally:
            if owns_lock:
                lock.rmdir()
        return out_path, report


def run_cloud_batch(
    tasks,
    *,
    out_dir=None,
    profile=None,
    models_cache=None,
    dry_run=False,
    allow_non_commercial=False,
    engine_dir=None,
    tools_dir=None,
    timeout=3600,
    require_inputs=True,
    session=None,
    keep_session=False,
    ephemeral=False,
):
    """Run (or dry-run) multiple high-VRAM tasks inside ONE Colab GPU session (ephemeral or persistent)."""
    if not isinstance(tasks, list) or not tasks:
        raise ValueError('Batch requires a non-empty list of tasks')

    eng = _resolve_engine_dir(engine_dir)
    cfg = read_cloud_settings(eng)
    prof_id = (profile or cfg.get('cloud_profile') or 'l4-24g').lower()
    if prof_id not in CLOUD_PROFILES:
        raise ValueError(f'Unknown cloud profile: {prof_id}')
    cache_mode = (models_cache or cfg.get('models_cache') or 'auto').lower()
    if cache_mode not in MODELS_CACHE_MODES:
        raise ValueError(f'Unknown models_cache mode: {cache_mode!r}; expected {MODELS_CACHE_MODES}')
    commercial_only = bool(cfg.get('commercial_only', True) and not allow_non_commercial)
    explicit_session = _validate_session_name(session) if session else None
    saved_persistent = _read_persistent_session(eng)
    planned_mode = 'ephemeral' if ephemeral else ('persistent' if (explicit_session or keep_session or saved_persistent) else 'ephemeral')

    normalized = []
    seen_ids = set()
    extra_stage_jobs = []
    for idx, raw_t in enumerate(tasks):
        item = cloud_tasks.validate_task_spec(
            raw_t, idx=idx, commercial_only=commercial_only, require_inputs=require_inputs,
        )
        if item['id'] in seen_ids:
            raise ValueError(f"Duplicate task id in batch: {item['id']!r}")
        if item.get('input_from_task') and item['input_from_task'] not in seen_ids:
            raise ValueError(f"Task {item['id']!r} references unknown or future input_from_task={item['input_from_task']!r}")
        seen_ids.add(item['id'])
        if item.get('input'):
            d_rel = _parse_drive_uri(item['input'])
            if d_rel is not None:
                item['drive_input_rel'] = d_rel
                item['input_filename'] = Path(d_rel).name
                item['input'] = None
            else:
                src = Path(item['input']).expanduser().resolve()
                if require_inputs and not src.is_file():
                    raise FileNotFoundError(f"Input file for task {item['id']!r} not found: {src}")
                item['input'] = str(src)
                item['input_filename'] = src.name
        if item.get('extra_inputs'):
            staged_extra = {}
            for slot, val in item['extra_inputs'].items():
                if isinstance(val, list):
                    rel_list = []
                    for e_idx, ep in enumerate(val):
                        d_ex = _parse_drive_uri(ep)
                        if d_ex is not None:
                            rel_p = f"extra/{slot}/{e_idx}/{Path(d_ex).name}"
                            rel_list.append(rel_p)
                            item.setdefault('drive_extra_inputs', {})[rel_p] = d_ex
                        else:
                            ep_src = Path(ep).expanduser()
                            if require_inputs:
                                ep_src = ep_src.resolve()
                                if not ep_src.is_file():
                                    raise FileNotFoundError(f"Extra input {slot}[{e_idx}] for task {item['id']!r} not found: {ep_src}")
                            rel_p = f"extra/{slot}/{e_idx}/{ep_src.name}"
                            rel_list.append(rel_p)
                            extra_stage_jobs.append((item['id'], f"extra/{slot}/{e_idx}", ep_src))
                    staged_extra[slot] = rel_list
                else:
                    d_ex = _parse_drive_uri(val)
                    if d_ex is not None:
                        rel_p = f"extra/{slot}/{Path(d_ex).name}"
                        staged_extra[slot] = rel_p
                        item.setdefault('drive_extra_inputs', {})[rel_p] = d_ex
                    else:
                        ep_src = Path(val).expanduser()
                        if require_inputs:
                            ep_src = ep_src.resolve()
                            if not ep_src.is_file():
                                raise FileNotFoundError(f"Extra input {slot} for task {item['id']!r} not found: {ep_src}")
                        rel_p = f"extra/{slot}/{ep_src.name}"
                        staged_extra[slot] = rel_p
                        extra_stage_jobs.append((item['id'], f"extra/{slot}", ep_src))
            item['staged_extra_inputs'] = staged_extra
        normalized.append(item)

    if not normalized:
        raise ValueError('Cloud batch requires at least one task')
    layer1 = probe_layer1(eng, tools_dir, settings=cfg)
    remote_name = (layer1.get('rclone_remote') or {}).get('remote_name') or 'gdrive'
    batch_id = f'oe-batch-{uuid.uuid4().hex[:8]}'
    remote_scratch = f'scratch/{batch_id}'
    primary_gpu = CLOUD_PROFILES[prof_id]['gpu']
    gpu_chain = _gpu_fallback_chain(primary_gpu)

    plan = {
        'status': 'dry_run' if dry_run else 'planned',
        'batch_id': batch_id,
        'profile': prof_id,
        'models_cache': cache_mode,
        'gpu': primary_gpu,
        'gpu_fallback_chain': list(gpu_chain),
        'session_mode': planned_mode,
        'commercial_only': commercial_only,
        'task_count': len(normalized),
        'tasks': [
            {
                'id': t['id'],
                'task': t['task'],
                'model': t['model'],
                'license': t['license'],
                'commercial_safe': t['commercial_safe'],
                'input': t['input'],
                'input_from_task': t['input_from_task'],
                'keep_intermediate': bool(t.get('keep_intermediate', False)),
                'extra_inputs': t.get('extra_inputs') or {},
            }
            for t in normalized
        ],
        'rclone_remote': remote_name,
        'remote_exchange': f'{remote_name}:OpenEditCloud/{remote_scratch}',
        'layer1_ready': layer1['ready'],
    }
    if dry_run:
        return plan

    if not layer1['ready']:
        raise ValueError('Cloud pipeline not ready (check colab, auth, rclone cli, and rclone.conf)')
    if not out_dir:
        raise ValueError('--out is required when executing a cloud batch')
    out_path = Path(out_dir).expanduser().resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    env = _merged_env(eng, cfg)
    colab_cli = layer1['colab_cli']
    rclone_cli = layer1['rclone_cli']
    conf_path = Path(layer1['rclone_remote']['config_path'])
    drive_root = (layer1.get('drive_workspace') or {}).get('path')

    with tempfile.TemporaryDirectory(prefix='oe-preshrink-') as shrink_tmp:
        shrink_dir = Path(shrink_tmp)
        by_id = {it['id']: it for it in normalized}
        drive_root_res = Path(drive_root).resolve() if drive_root else None

        # Verify explicit drive:// URIs before allocating any Colab GPU
        if require_inputs:
            checked_drive = set()
            for item in normalized:
                refs = ([item['drive_input_rel']] if item.get('drive_input_rel') else []) + list((item.get('drive_extra_inputs') or {}).values())
                for d_rel in refs:
                    if d_rel in checked_drive:
                        continue
                    ok_remote = (_remote_file_size(rclone_cli, remote_name, d_rel, env) is not None) if rclone_cli else (
                        bool(drive_root_res and (drive_root_res / d_rel).is_file())
                    )
                    if not ok_remote:
                        raise FileNotFoundError(f'Drive input not found: OpenEditCloud/{d_rel}')
                    checked_drive.add(d_rel)

        upload_jobs = {}
        small_jobs = []
        striped_jobs = []

        def _queue_local_file(src_path, target_item, *, extra_rel_key=None, allow_preshrink=False):
            src_p = Path(src_path).resolve()
            _shrink_meta = None
            bind_review = extra_rel_key is None and target_item['task'] in cloud_tasks.REVIEW_REPORT_FILES
            original_sha = _sha256_full(src_p) if bind_review else None
            if bind_review:
                target_item['source_sha256'] = original_sha
                target_item['staged_sha256'] = original_sha
            if drive_root_res is not None:
                try:
                    if src_p.is_relative_to(drive_root_res):
                        rel_in_drive = src_p.relative_to(drive_root_res).as_posix()
                        rem_sz = _remote_file_size(rclone_cli, remote_name, rel_in_drive, env)
                        if rem_sz is not None and rem_sz == src_p.stat().st_size:
                            _log_progress(f'Drive zero-upload pass-through HIT ({rel_in_drive})')
                            if extra_rel_key is not None:
                                target_item.setdefault('drive_extra_inputs', {})[extra_rel_key] = rel_in_drive
                            else:
                                target_item['drive_input_rel'] = rel_in_drive
                            return
                except OSError:
                    pass

            if allow_preshrink:
                proxy_dir = shrink_dir / target_item['id']
                proxy_dir.mkdir()
                original = src_p
                src_p, _shrink_meta = _prepare_smart_upload(target_item['task'], src_p, target_item.get('params'), proxy_dir)
                if _shrink_meta and extra_rel_key is None:
                    target_item['input_filename'] = src_p.name
                    if bind_review and _sha256_full(original) != original_sha:
                        raise ValueError(f'Review source changed during upload preparation: {original}')

            full_sha = original_sha if bind_review and not _shrink_meta else _sha256_full(src_p)
            if bind_review:
                target_item['staged_sha256'] = full_sha
            digest = full_sha[:16]
            size_b = src_p.stat().st_size
            use_striped = bool(rclone_cli and size_b >= _PARALLEL_SPLIT_MIN_BYTES and extra_rel_key is None)
            key = (full_sha, src_p.name, use_striped)
            if key not in upload_jobs:
                if use_striped:
                    rem_dir = f'inputs/{digest}_parts'
                    upload_jobs[key] = ('striped', rem_dir)
                    striped_jobs.append((src_p, rem_dir))
                else:
                    rem_dir = f'inputs/{digest}'
                    rem_file = f'{rem_dir}/{src_p.name}'
                    upload_jobs[key] = ('single', rem_file)
                    small_jobs.append((target_item['id'], src_p, rem_dir))
            else:
                _log_progress(f"reusing queued upload for {target_item['id']} ({src_p.name})...")

            kind_j, ref_val = upload_jobs[key]
            if extra_rel_key is not None:
                target_item.setdefault('drive_extra_inputs', {})[extra_rel_key] = ref_val
            elif kind_j == 'striped':
                target_item['drive_input_striped'] = ref_val
            else:
                target_item['drive_input_rel'] = ref_val

        for item in normalized:
            if item.get('input'):
                _queue_local_file(item['input'], item, allow_preshrink=True)
        for tid_ex, sub_rel, ep_src in extra_stage_jobs:
            _queue_local_file(ep_src, by_id[tid_ex], extra_rel_key=f'{sub_rel}/{Path(ep_src).name}', allow_preshrink=False)

        for src_p, _rem_dir in striped_jobs:
            _stage_striped_to_drive(str(src_p), rclone_cli, remote_name, env)

        if small_jobs:
            if len(small_jobs) == 1:
                _tid_s, _sp_s, _rd_s = small_jobs[0]
                _stage_to_drive(str(_sp_s), _rd_s, rclone_cli, remote_name, drive_root, env)
            else:
                with ThreadPoolExecutor(max_workers=min(3, len(small_jobs))) as pool:
                    futs = [
                        pool.submit(_stage_to_drive, str(_sp_s), _rd_s, rclone_cli, remote_name, drive_root, env)
                        for _tid_s, _sp_s, _rd_s in small_jobs
                    ]
                    for fut in futs:
                        fut.result()

    should_keep = False
    reused_session = False
    if ephemeral:
        session_name = batch_id[:24]
    elif explicit_session:
        session_name = explicit_session
        should_keep = True
        reused_session = _server_has_session(colab_cli, session_name, env)
    elif keep_session:
        session_name = (saved_persistent or {}).get('session_name') or DEFAULT_WORK_SESSION
        should_keep = True
        reused_session = _server_has_session(colab_cli, session_name, env)
    elif saved_persistent:
        cand_name = saved_persistent.get('session_name') or DEFAULT_WORK_SESSION
        if _server_has_session(colab_cli, cand_name, env):
            session_name = cand_name
            should_keep = True
            reused_session = True
        else:
            _clear_persistent_session(eng)
            saved_persistent = None
            session_name = batch_id[:24]
    else:
        session_name = batch_id[:24]

    if reused_session:
        chosen_gpu = (saved_persistent or {}).get('gpu') or primary_gpu
        _log_progress(f'reusing warm persistent Colab session {session_name} ({chosen_gpu})...')
    else:
        chosen_gpu = _allocate_gpu_session(colab_cli, session_name, gpu_chain, env)
        if should_keep:
            _write_persistent_session(eng, {
                'session_name': session_name,
                'gpu': chosen_gpu,
                'profile': prof_id,
                'started_at': _now_iso(),
                'last_used_at': _now_iso(),
            })

    try:
        oauth_payload = _extract_drive_oauth_payload(conf_path, remote_name, hf_token=_read_optional_hf_token(eng))
        remote_script = cloud_tasks.build_batch_remote_script(
            remote_name, remote_scratch, normalized, models_cache_mode=cache_mode,
        )
        with tempfile.TemporaryDirectory(prefix='oe-cloud-batch-') as tmp:
            tmp_dir = Path(tmp)
            auth_json = tmp_dir / 'oe_drive_auth.json'
            auth_json.write_text(json.dumps(oauth_payload, ensure_ascii=False), encoding='utf-8')
            _log_progress('uploading Drive OAuth credentials (official Drive REST API, zero rclone on Colab)...')
            _run_colab_with_retry(
                colab_cli,
                ['upload', '-s', session_name, str(auth_json), 'content/oe_drive_auth.json'],
                env=env,
                timeout=120,
                attempts=3,
                label='colab upload auth',
            )
            batch_py = tmp_dir / 'batch_task.py'
            batch_py.write_text(remote_script, encoding='utf-8')
            _log_progress(f'starting detached batch worker ({len(normalized)} task(s), timeout={timeout}s)...')
            remote_run = _exec_detached_and_stream(
                colab_cli,
                session_name,
                batch_py,
                env=env,
                timeout=int(timeout),
                batch_id=batch_id,
            )
    finally:
        if should_keep:
            existing_state = _read_persistent_session(eng) or {'session_name': session_name, 'gpu': chosen_gpu, 'profile': prof_id, 'started_at': _now_iso()}
            existing_state['last_used_at'] = _now_iso()
            existing_state['gpu'] = existing_state.get('gpu') or chosen_gpu
            _write_persistent_session(eng, existing_state)
            _log_progress(f'keeping persistent Colab session {session_name} alive (stop with: openedit cloud stop)')
        else:
            _log_progress(f'stopping Colab session {session_name}...')
            try:
                _run_colab_with_retry(
                    colab_cli,
                    ['stop', '-s', session_name],
                    env=env,
                    timeout=60,
                    attempts=3,
                    allow_exit_codes=(0, 1, 2),
                    label='colab stop',
                )
            finally:
                colab_sr._run_colab(colab_cli, ['sessions'], env=env, timeout=30, allow_exit_codes=(0, 1))

    _log_progress('fetching batch outputs directly from Drive via rclone...')
    out_path, batch_report = _fetch_batch_outputs(
        rclone_cli, remote_name, remote_scratch, drive_root, out_path, env, normalized,
    )
    results = batch_report['tasks']
    passed = (
        remote_run['rc'] == 0 and batch_report['status'] == 'passed'
        and all(t['status'] == 'passed' for t in results)
    )
    _merge_batch_verified_models(eng, layer1, batch_report)

    usage = colab_sr.parse_usage(colab_sr._run_colab(colab_cli, ['usage'], env=env, timeout=30).stdout)
    return {
        **plan,
        'gpu': chosen_gpu,
        'session_name': session_name,
        'persistent': should_keep,
        'reused_session': reused_session,
        'status': 'passed' if passed else 'partial_or_failed',
        'out_dir': str(out_path),
        'batch_report': str(out_path / 'batch_report.json'),
        'results': results,
        'active_assignments': usage.get('active_assignments'),
        'balance': usage.get('balance'),
    }


def run_cloud_task(
    *,
    task,
    input_path=None,
    out_dir=None,
    profile=None,
    models_cache=None,
    params=None,
    dry_run=False,
    allow_non_commercial=False,
    engine_dir=None,
    tools_dir=None,
    timeout=2400,
    session=None,
    keep_session=False,
    ephemeral=False,
):
    """Run (or dry-run) a single rclone-backed Colab GPU task via run_cloud_batch."""
    task_spec = {'id': 't1', 'task': task, 'input': input_path, 'params': dict(params or {})}
    batch_res = run_cloud_batch(
        [task_spec],
        out_dir=out_dir,
        profile=profile,
        models_cache=models_cache,
        dry_run=dry_run,
        allow_non_commercial=allow_non_commercial,
        engine_dir=engine_dir,
        tools_dir=tools_dir,
        timeout=timeout,
        require_inputs=not dry_run,
        session=session,
        keep_session=keep_session,
        ephemeral=ephemeral,
    )
    return {
        'status': batch_res['status'],
        'task': task,
        'job_id': batch_res['batch_id'],
        'gpu': batch_res['gpu'],
        'profile': batch_res['profile'],
        'models_cache': batch_res['models_cache'],
        'session_mode': batch_res['session_mode'],
        'model_id': batch_res['tasks'][0]['model'],
        'license': batch_res['tasks'][0]['license'],
        'commercial_safe': batch_res['tasks'][0]['commercial_safe'],
        'rclone_remote': batch_res['rclone_remote'],
        'remote_exchange': batch_res['remote_exchange'],
        'layer1_ready': batch_res['layer1_ready'],
        **({} if dry_run else {
            'out_dir': batch_res['out_dir'],
            'batch_report': batch_res['batch_report'],
            'session_name': batch_res['session_name'],
            'persistent': batch_res['persistent'],
            'reused_session': batch_res['reused_session'],
            'results': batch_res['results'],
            'active_assignments': batch_res['active_assignments'],
            'balance': batch_res['balance'],
        }),
    }


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='subcommand', required=True)

    p_st = subparsers.add_parser('status', help='Probe 3-layer zero-compute Colab + Drive completeness')
    p_st.add_argument('--live', action='store_true', help='Also query live colab usage & rclone about (0 GPU units)')
    p_st.add_argument('--engine-dir')
    p_st.add_argument('--tools-dir')
    p_st.add_argument('--drive-dir')

    p_init = subparsers.add_parser('init-manifest', help='Create or refresh OpenEditCloud/cloud-manifest.json')
    p_init.add_argument('--drive-dir')
    p_init.add_argument('--engine-dir')
    p_init.add_argument('--tools-dir')
    p_init.add_argument('--smoke-report')
    p_init.add_argument('--verify-sha256', action='store_true')
    p_init.add_argument('--live', action='store_true')

    p_start = subparsers.add_parser('start', help='Start (or reuse) a warm persistent Colab GPU work session')
    p_start.add_argument('--profile', choices=tuple(CLOUD_PROFILES))
    p_start.add_argument('--session', default=DEFAULT_WORK_SESSION)
    p_start.add_argument('--dry-run', action='store_true')
    p_start.add_argument('--engine-dir')
    p_start.add_argument('--tools-dir')

    p_stop = subparsers.add_parser('stop', help='Stop the active persistent Colab GPU work session')
    p_stop.add_argument('--session')
    p_stop.add_argument('--engine-dir')
    p_stop.add_argument('--tools-dir')

    p_stop_all = subparsers.add_parser('stop-all', help='Emergency kill-switch: stop all active Colab assignments')
    p_stop_all.add_argument('--engine-dir')
    p_stop_all.add_argument('--tools-dir')

    subparsers.add_parser('profiles', help='List supported Colab cloud GPU profiles and commercial-safe capabilities')

    p_boot = subparsers.add_parser('bootstrap', help='Auto-configure Colab CLI + rclone, init Drive workspace, and sync Linux tools')
    p_boot.add_argument('--drive-dir')
    p_boot.add_argument('--engine-dir')
    p_boot.add_argument('--tools-dir')
    p_boot.add_argument('--skip-linux-tools', action='store_true')
    p_boot.add_argument('--enable-thin-mode', action='store_true')
    p_boot.add_argument('--live', action='store_true')

    p_sync = subparsers.add_parser('sync-linux-tools', help='Sync latest verified Linux FilmCraft/EffectCraft tarballs to Drive')
    p_sync.add_argument('--drive-dir')
    p_sync.add_argument('--engine-dir')
    p_sync.add_argument('--tools-dir')
    p_sync.add_argument('--apps', nargs='*', default=['filmcraft', 'effectcraft'])
    p_sync.add_argument('--timeout', type=int, default=180)

    p_clean = subparsers.add_parser('cache-clean', help='Remove lazy-cached models from OpenEditCloud/models/')
    p_clean.add_argument('--keys', help='Comma-separated model cache keys to delete')
    p_clean.add_argument('--all', action='store_true', help='Remove all cached models on Drive')
    p_clean.add_argument('--drive-dir')
    p_clean.add_argument('--engine-dir')
    p_clean.add_argument('--tools-dir')

    p_run = subparsers.add_parser('run', help='Run (or --dry-run) an rclone-backed high-VRAM cloud task')
    p_run.add_argument('--task', required=True, choices=tuple(cloud_tasks.CLOUD_TASK_CATALOG))
    p_run.add_argument('--input')
    p_run.add_argument('--out')
    p_run.add_argument('--profile', choices=tuple(CLOUD_PROFILES))
    p_run.add_argument('--models-cache', choices=MODELS_CACHE_MODES)
    p_run.add_argument('--params', help='Optional JSON object of task parameters')
    p_run.add_argument('--allow-non-commercial', action='store_true')
    p_run.add_argument('--timeout', type=int, default=2400)
    p_run.add_argument('--session')
    p_run.add_argument('--keep-session', action='store_true')
    p_run.add_argument('--ephemeral', action='store_true')
    p_run.add_argument('--dry-run', action='store_true')
    p_run.add_argument('--engine-dir')
    p_run.add_argument('--tools-dir')

    p_batch = subparsers.add_parser('batch', help='Run multiple high-VRAM cloud tasks in ONE Colab session')
    p_batch.add_argument('--spec', required=True, help='JSON file containing {"tasks": [...]} or a list of tasks')
    p_batch.add_argument('--out')
    p_batch.add_argument('--profile', choices=tuple(CLOUD_PROFILES))
    p_batch.add_argument('--models-cache', choices=MODELS_CACHE_MODES)
    p_batch.add_argument('--allow-non-commercial', action='store_true')
    p_batch.add_argument('--timeout', type=int, default=3600)
    p_batch.add_argument('--session')
    p_batch.add_argument('--keep-session', action='store_true')
    p_batch.add_argument('--ephemeral', action='store_true')
    p_batch.add_argument('--dry-run', action='store_true')
    p_batch.add_argument('--engine-dir')
    p_batch.add_argument('--tools-dir')

    args = parser.parse_args(argv)
    try:
        if args.subcommand == 'status':
            result = probe_cloud_status(
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                live=args.live,
                drive_dir=args.drive_dir,
            )
        elif args.subcommand == 'init-manifest':
            result = init_manifest(
                drive_dir=args.drive_dir,
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                smoke_report=args.smoke_report,
                verify_sha256=args.verify_sha256,
                live=args.live,
            )
        elif args.subcommand == 'start':
            result = start_persistent_session(
                profile=args.profile,
                session_name=args.session,
                dry_run=args.dry_run,
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
            )
        elif args.subcommand == 'stop':
            result = stop_persistent_session(
                session_name=args.session,
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
            )
        elif args.subcommand == 'stop-all':
            result = stop_all(engine_dir=args.engine_dir, tools_dir=args.tools_dir)
        elif args.subcommand == 'profiles':
            result = {
                'compute_modes': list(COMPUTE_MODES),
                'profiles': CLOUD_PROFILES,
                'capabilities': CLOUD_CAPABILITIES,
                'tasks': cloud_tasks.CLOUD_TASK_CATALOG,
            }
        elif args.subcommand == 'bootstrap':
            result = bootstrap_cloud(
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                drive_dir=args.drive_dir,
                sync_linux_tools=not args.skip_linux_tools,
                enable_thin_mode=args.enable_thin_mode,
                live=args.live,
            )
        elif args.subcommand == 'sync-linux-tools':
            result = sync_linux_tools_to_drive(
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                drive_dir=args.drive_dir,
                apps=tuple(args.apps or ('filmcraft', 'effectcraft')),
                timeout=args.timeout,
            )
        elif args.subcommand == 'cache-clean':
            key_list = [k.strip() for k in (args.keys or '').split(',') if k.strip()]
            result = clean_cached_models(
                keys=key_list,
                all_models=args.all,
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                drive_dir=args.drive_dir,
            )
        elif args.subcommand == 'run':
            extra_params = json.loads(args.params) if args.params else {}
            if not isinstance(extra_params, dict):
                raise ValueError('--params must be a JSON object')
            result = run_cloud_task(
                task=args.task,
                input_path=args.input,
                out_dir=args.out,
                profile=args.profile,
                models_cache=args.models_cache,
                params=extra_params,
                dry_run=args.dry_run,
                allow_non_commercial=args.allow_non_commercial,
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                timeout=args.timeout,
                session=args.session,
                keep_session=args.keep_session,
                ephemeral=args.ephemeral,
            )
        elif args.subcommand == 'batch':
            raw_spec = json.loads(Path(args.spec).expanduser().read_text(encoding='utf-8-sig'))
            task_list = raw_spec['tasks'] if isinstance(raw_spec, dict) else raw_spec
            result = run_cloud_batch(
                task_list,
                out_dir=args.out,
                profile=args.profile,
                models_cache=args.models_cache,
                dry_run=args.dry_run,
                allow_non_commercial=args.allow_non_commercial,
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                timeout=args.timeout,
                require_inputs=not args.dry_run,
                session=args.session,
                keep_session=args.keep_session,
                ephemeral=args.ephemeral,
            )
        else:
            raise ValueError(f'Unsupported subcommand: {args.subcommand}')
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.subcommand in ('run', 'batch'):
        return 0 if result['status'] in ('passed', 'dry_run') else 1
    if args.subcommand in ('stop', 'stop-all'):
        return 0 if result['status'] == 'stopped' else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
