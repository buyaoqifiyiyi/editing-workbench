"""Cross-platform Antigravity core plugin, on-demand extension, and AI pack manager."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import html
import http.server
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import tomllib
import urllib.error
from urllib.parse import parse_qs, urlencode, urlparse
import urllib.request
import webbrowser

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap_tools
import cloud_runtime
import component_update
from openedit_engine import __version__, api, software_detection
import runtime_common
import runtime_paths
import workbench_release

CORE_PLUGIN_DIR = 'editing-workbench'
MANAGED_MARKER = '.openedit-managed.json'
ACCOUNTS_CACHE_FILE = 'accounts-cache.json'
WORKBENCH_REPO = 'buyaoqifiyiyi/editing-workbench'
WORKBENCH_ARCHIVE_URL_TEMPLATE = 'https://github.com/{repo}/archive/refs/heads/{ref}.zip'
_SAFE_TOKEN_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,48}$')
_SAFE_VERSION_RE = re.compile(r'^[0-9A-Za-z._+-]{1,40}$')
_SAFE_REF_RE = re.compile(r'^[A-Za-z0-9._/-]{1,64}$')
_RELEASE_ITEM_RE = re.compile(r'release-(v?[0-9]+_[0-9]+_[0-9]+)')
_SETTING_KEYS = (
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
    'OPENEDIT_EGO_AI_SITE',
    'OPENEDIT_EGO_CUSTOM_SITES',
)
_HF_MIRROR_URL = 'https://hf-mirror.com'
LIBTV_MCP_URL = 'https://mcp.liblib.tv/mcp'
LIBTV_HEALTH_URL = 'https://mcp.liblib.tv/health/ready'
LIBTV_WEB_URL = 'https://www.liblib.tv/'
LIBTV_OAUTH_DISCOVERY_URL = 'https://mcp.liblib.tv/.well-known/oauth-authorization-server'
LIBTV_OAUTH_DEFAULT_AUTHORIZE = 'https://mcp.liblib.tv/authorize'
LIBTV_OAUTH_DEFAULT_TOKEN = 'https://mcp.liblib.tv/token'
LIBTV_OAUTH_DEFAULT_REGISTER = 'https://mcp.liblib.tv/register'
LIBTV_OAUTH_DEFAULT_SCOPES = (
    'libtv:account:read libtv:project:read libtv:project:write '
    'libtv:media:write libtv:task:write libtv:export:write'
)
COLAB_WEB_URL = 'https://colab.research.google.com/'
FLOW_WEB_URL = 'https://flow.google.com/'
FLOW_LOGIN_URL = 'https://accounts.google.com/AccountChooser?continue=https%3A%2F%2Fflow.google.com%2F'
EGO_DOWNLOAD_URL = 'https://lite.ego.app/'
AUTH_LOGIN_STATE_FILE = 'auth-login-state.json'
EGO_AI_SITE_PRESETS = (
    {'id': 'flow', 'name': 'Google Flow', 'url': 'https://flow.google.com/', 'hint': 'Nano Banana 3 · Veo / Omni'},
    {'id': 'jimeng', 'name': '即梦 AI', 'url': 'https://jimeng.jianying.com/', 'hint': 'Seedream · Seedance'},
    {'id': 'kling', 'name': '可灵 AI', 'url': 'https://klingai.com/', 'hint': 'Kling 视频与动效'},
    {'id': 'hailuo', 'name': '海螺 AI', 'url': 'https://hailuoai.com/', 'hint': 'MiniMax 海螺视频'},
    {'id': 'vidu', 'name': 'Vidu', 'url': 'https://www.vidu.cn/', 'hint': '多主体一致视频'},
    {'id': 'runway', 'name': 'Runway', 'url': 'https://app.runwayml.com/', 'hint': 'Gen-4.5 · Aleph'},
)

TIER_SPECS = (
    {
        'id': 'core',
        'display_name': '基础档 (Core)',
        'approx_size': '~550 MB',
        'description': 'FilmCraft + EffectCraft + FFmpeg 剪辑核心（本体默认已装）。',
        'kind': 'local',
    },
    {
        'id': 'ai',
        'display_name': '标准 AI 档 (全满血)',
        'approx_size': '~6.0 GB',
        'description': '含基础档 + Whisper large-v3-turbo 字幕、BiRefNet 满血抠像、SigLIP 2 SO400M 中文搜镜、补帧、降噪、分轨、节拍等全套本机满血 AI。',
        'kind': 'local',
    },
    {
        'id': 'full',
        'display_name': '标准完全体 (全满血)',
        'approx_size': '~6.1 GB',
        'description': '含 AI 满血档 + HyperFrames 数据动画 + Blender 3D 技能库（本机能跑的模型全装满血版，或在下方按需单装）。',
        'kind': 'local',
    },
    {
        'id': 'gpu-heavy',
        'display_name': '顶配 GPU 档 (8GB+ 独显)',
        'approx_size': '~18.5 GB',
        'description': '含完全体 + ACE-Step 1.5 本机免费配乐 + MatAnyone 2 精抠 + 时域景深 + 音乐段落分析。',
        'kind': 'local',
    },
    {
        'id': 'cloud-gpu',
        'display_name': '云端高显存档 (Colab 24G/80G)',
        'approx_size': '~20 MB (云端接管 15GB+)',
        'description': '本机仅留 550 MB 剪辑核心，大显存 AI（BiRefNet_HR / SAM 2.1 Large / ACE-Step XL / SeedVR2）全部按需卸载到 Colab + 30TB Drive。',
        'kind': 'cloud',
    },
)
_OPTIONAL_AI_MODULES = (
    'onnxruntime',
    'librosa',
    'faster_whisper',
    'cv2',
    'moderngl',
    'PyOpenColorIO',
    'opentimelineio',
)


def default_plugins_dir():
    """Return Antigravity global plugins directory (~/.gemini/config/plugins or OPENEDIT_PLUGINS_DIR)."""
    override = os.environ.get('OPENEDIT_PLUGINS_DIR', '').strip()
    if override:
        return Path(os.path.expandvars(override)).expanduser().resolve()
    return (Path.home() / '.gemini' / 'config' / 'plugins').resolve()


def _resolve_plugins_dir(plugins_dir=None):
    return (
        Path(os.path.expandvars(str(plugins_dir))).expanduser().resolve()
        if plugins_dir is not None else default_plugins_dir()
    )


def _resolve_tools_dir(tools_dir=None):
    return (
        Path(os.path.expandvars(str(tools_dir))).expanduser().resolve()
        if tools_dir is not None else bootstrap_tools.default_tools_dir()
    )


def _resolve_engine_dir(engine_dir=None):
    return (
        Path(os.path.expandvars(str(engine_dir))).expanduser().resolve()
        if engine_dir is not None else bootstrap_tools.default_engine_dir()
    )


def _validate_token(value, label):
    if not isinstance(value, str) or not _SAFE_TOKEN_RE.fullmatch(value):
        raise ValueError(f'Invalid {label}: {value!r}')
    return value


def _child_dir(parent, name, label):
    _validate_token(name, label)
    root = Path(parent).resolve()
    target = (root / name).resolve()
    if target.parent != root:
        raise ValueError(f'{label} escapes parent directory: {name}')
    return target


def load_registry():
    """Load bundled extensions_registry.json."""
    reg_path = api.RUNTIME / 'extensions_registry.json'
    data = json.loads(reg_path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('extensions'), list):
        raise ValueError('Invalid extensions_registry.json structure')
    return data


def _extension_by_id(ext_id):
    _validate_token(ext_id, 'extension id')
    for entry in load_registry()['extensions']:
        if entry.get('id') == ext_id:
            return entry
    raise ValueError(f'Unknown extension id: {ext_id}')


def _config_env_path(engine_dir):
    return Path(engine_dir).resolve() / 'config.env'


def _validate_clean_setting_text(value, label):
    cleaned = str(value or '').strip()
    if not cleaned:
        return ''
    if any(ord(ch) < 32 or ch in ('\r', '\n', '"', "'", '`') for ch in cleaned):
        raise ValueError(f'{label} must not contain quotes or control characters')
    return cleaned


def read_settings(engine_dir=None):
    """Read non-secret proxy, HF mirror, and thin-client cloud settings from config.env."""
    eng = _resolve_engine_dir(engine_dir)
    cfg_path = _config_env_path(eng)
    values = {}
    if cfg_path.is_file():
        for line in cfg_path.read_text(encoding='utf-8-sig').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            key, sep, val = stripped.partition('=')
            key = key.strip()
            if sep and key in _SETTING_KEYS:
                values[key] = val.strip().strip('"\'').strip()
    proxy = values.get('HTTPS_PROXY') or values.get('HTTP_PROXY') or values.get('GFLOW_CLI_BROWSER_PROXY') or ''
    hf_endpoint = values.get('HF_ENDPOINT') or ''
    compute_mode = (values.get('OPENEDIT_COMPUTE_MODE') or 'local').strip().lower()
    if compute_mode not in cloud_runtime.COMPUTE_MODES:
        compute_mode = 'local'
    cloud_profile = (values.get('OPENEDIT_CLOUD_PROFILE') or 'l4-24g').strip().lower()
    if cloud_profile not in cloud_runtime.CLOUD_PROFILES:
        cloud_profile = 'l4-24g'
    raw_comm = (values.get('OPENEDIT_CLOUD_COMMERCIAL_ONLY') or 'true').strip().lower()
    commercial_only = raw_comm not in ('0', 'false', 'no', 'off')
    models_cache = (values.get('OPENEDIT_CLOUD_MODELS_CACHE') or 'auto').strip().lower()
    if models_cache not in cloud_runtime.MODELS_CACHE_MODES:
        models_cache = 'auto'
    try:
        ego_ai_site = _validate_https_url(values.get('OPENEDIT_EGO_AI_SITE') or '', 'OPENEDIT_EGO_AI_SITE')
    except ValueError:
        ego_ai_site = ''
    ego_custom_sites = _parse_custom_sites(values.get('OPENEDIT_EGO_CUSTOM_SITES') or '', strict=False)
    return {
        'config_env_path': str(cfg_path),
        'proxy': proxy,
        'hf_endpoint': hf_endpoint,
        'hf_mirror': _HF_MIRROR_URL in hf_endpoint.lower(),
        'compute_mode': compute_mode,
        'cloud_profile': cloud_profile,
        'cloud_drive_dir': values.get('OPENEDIT_CLOUD_DRIVE_DIR') or '',
        'cloud_rclone_remote': (values.get('OPENEDIT_CLOUD_RCLONE_REMOTE') or 'gdrive').strip() or 'gdrive',
        'commercial_only': commercial_only,
        'models_cache': models_cache,
        'ego_ai_site': ego_ai_site,
        'ego_custom_sites': ego_custom_sites,
    }


def _validate_https_url(raw, label='url'):
    cleaned = str(raw or '').strip()
    if not cleaned:
        return ''
    if any(ord(ch) < 32 or ch.isspace() or ch in ('"', "'", '`', ';', ',') for ch in cleaned):
        raise ValueError(f'{label} must be a single https:// URL without spaces, commas, or quotes')
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != 'https' or not parsed.netloc:
        raise ValueError(f'{label} must be a valid https:// URL')
    return cleaned


def _parse_custom_sites(raw, *, strict=False):
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        items = str(raw).split(',')
    out = []
    seen = set()
    for item in items:
        text = str(item or '').strip()
        if not text:
            continue
        try:
            url = _validate_https_url(text, 'ego_custom_sites')
        except ValueError:
            if strict:
                raise
            continue
        if url and url not in seen:
            seen.add(url)
            out.append(url)
        if len(out) >= 12:
            break
    return out


def _validate_proxy_url(proxy):
    cleaned = str(proxy or '').strip()
    if not cleaned:
        return ''
    if any(ch.isspace() or ch in ('"', "'", ';', '`') for ch in cleaned):
        raise ValueError('Proxy URL must not contain whitespace or quotes')
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ('http', 'https', 'socks5', 'socks5h') or not parsed.netloc:
        raise ValueError('Proxy URL must look like http://127.0.0.1:7897 or socks5://127.0.0.1:7897')
    return cleaned


def save_settings(
    engine_dir=None,
    *,
    proxy=None,
    hf_mirror=None,
    compute_mode=None,
    cloud_profile=None,
    cloud_drive_dir=None,
    cloud_rclone_remote=None,
    commercial_only=None,
    models_cache=None,
    ego_ai_site=None,
    ego_custom_sites=None,
):
    """Atomically update non-secret workbench settings in config.env while preserving other entries."""
    eng = _resolve_engine_dir(engine_dir)
    cfg_path = _config_env_path(eng)
    updates = {}
    if proxy is not None:
        clean_proxy = _validate_proxy_url(proxy)
        updates['HTTPS_PROXY'] = clean_proxy
        updates['HTTP_PROXY'] = clean_proxy
        updates['GFLOW_CLI_BROWSER_PROXY'] = clean_proxy
    if hf_mirror is not None:
        updates['HF_ENDPOINT'] = _HF_MIRROR_URL if hf_mirror else ''
    if compute_mode is not None:
        mode = str(compute_mode).strip().lower()
        if mode not in cloud_runtime.COMPUTE_MODES:
            raise ValueError(f'Invalid compute_mode: {compute_mode!r}; choose from {cloud_runtime.COMPUTE_MODES}')
        updates['OPENEDIT_COMPUTE_MODE'] = mode
    if cloud_profile is not None:
        prof = str(cloud_profile).strip().lower()
        if prof not in cloud_runtime.CLOUD_PROFILES:
            raise ValueError(f'Invalid cloud_profile: {cloud_profile!r}; choose from {tuple(cloud_runtime.CLOUD_PROFILES)}')
        updates['OPENEDIT_CLOUD_PROFILE'] = prof
    if cloud_drive_dir is not None:
        updates['OPENEDIT_CLOUD_DRIVE_DIR'] = _validate_clean_setting_text(cloud_drive_dir, 'cloud_drive_dir')
    if cloud_rclone_remote is not None:
        clean_remote = _validate_token(str(cloud_rclone_remote).strip(), 'cloud_rclone_remote') if str(cloud_rclone_remote).strip() else ''
        updates['OPENEDIT_CLOUD_RCLONE_REMOTE'] = clean_remote
    if commercial_only is not None:
        updates['OPENEDIT_CLOUD_COMMERCIAL_ONLY'] = 'true' if commercial_only else 'false'
    if models_cache is not None:
        mc = str(models_cache).strip().lower()
        if mc not in cloud_runtime.MODELS_CACHE_MODES:
            raise ValueError(f'Invalid models_cache: {models_cache!r}; choose from {cloud_runtime.MODELS_CACHE_MODES}')
        updates['OPENEDIT_CLOUD_MODELS_CACHE'] = mc
    if ego_ai_site is not None:
        updates['OPENEDIT_EGO_AI_SITE'] = _validate_https_url(ego_ai_site, 'ego_ai_site')
    if ego_custom_sites is not None:
        updates['OPENEDIT_EGO_CUSTOM_SITES'] = ','.join(_parse_custom_sites(ego_custom_sites, strict=True))

    existing_lines = cfg_path.read_text(encoding='utf-8-sig').splitlines() if cfg_path.is_file() else []
    kept = []
    seen = set()
    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            kept.append(line)
            continue
        key, sep, _ = stripped.partition('=')
        k = key.strip()
        if sep and k in updates:
            if updates[k] and k not in seen:
                kept.append(f'{k}={updates[k]}')
                seen.add(k)
            continue
        kept.append(line)
    for k, val in updates.items():
        if val and k not in seen:
            kept.append(f'{k}={val}')

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cfg_path.with_name(f'.{cfg_path.name}.{os.getpid()}.tmp')
    content = ('\n'.join(kept) + '\n') if kept else ''
    try:
        tmp.write_text(content, encoding='utf-8')
        os.replace(tmp, cfg_path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return read_settings(eng)


def _env_with_settings(engine_dir, *, hf_mirror=False):
    env = os.environ.copy()
    settings = read_settings(engine_dir)
    proxy = settings.get('proxy') or ''
    if proxy:
        env.setdefault('HTTPS_PROXY', proxy)
        env.setdefault('HTTP_PROXY', proxy)
        env.setdefault('GFLOW_CLI_BROWSER_PROXY', proxy)
    if hf_mirror or settings.get('hf_mirror'):
        env['HF_ENDPOINT'] = _HF_MIRROR_URL
    elif settings.get('hf_endpoint'):
        env.setdefault('HF_ENDPOINT', settings['hf_endpoint'])
    return env


def _read_managed_marker(plugin_path):
    marker = plugin_path / MANAGED_MARKER
    if not marker.is_file():
        return None
    try:
        data = json.loads(marker.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_managed_marker(stage_dir, ext_id, version):
    runtime_common.write_json_atomic(
        stage_dir / MANAGED_MARKER,
        {
            'managed_by': 'openedit-workbench',
            'id': ext_id,
            'version': version,
            'installed_at': datetime.now(timezone.utc).isoformat(),
        },
    )


def _sync_dir_in_place(src_dir, dst_dir):
    dst_dir.mkdir(parents=True, exist_ok=True)
    src_rels = set()
    for root, dirs, files in os.walk(src_dir):
        rel_root = Path(root).relative_to(src_dir)
        for d in dirs:
            (dst_dir / rel_root / d).mkdir(parents=True, exist_ok=True)
            src_rels.add((rel_root / d).as_posix())
        for f in files:
            rel_f = rel_root / f
            src_rels.add(rel_f.as_posix())
            src_file = Path(root) / f
            dst_file = dst_dir / rel_f
            tmp_file = dst_file.with_name(f'.{dst_file.name}.{os.getpid()}.tmp')
            shutil.copy2(src_file, tmp_file)
            os.replace(tmp_file, dst_file)
    for root, dirs, files in os.walk(dst_dir, topdown=False):
        rel_root = Path(root).relative_to(dst_dir)
        for f in files:
            rel_f = rel_root / f
            if rel_f.as_posix() not in src_rels:
                (dst_dir / rel_f).unlink(missing_ok=True)
        for d in dirs:
            rel_d = rel_root / d
            if rel_d.as_posix() not in src_rels:
                shutil.rmtree(dst_dir / rel_d, ignore_errors=True)


def _swap_staged_dir(stage_dir, target_dir):
    backup = target_dir.with_name(f'.{target_dir.name}.bak.{os.getpid()}')
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)
    if target_dir.exists():
        try:
            target_dir.rename(backup)
        except PermissionError:
            _sync_dir_in_place(stage_dir, target_dir)
            return
    try:
        for attempt in range(5):
            try:
                stage_dir.rename(target_dir)
                break
            except PermissionError:
                if attempt == 4:
                    _sync_dir_in_place(stage_dir, target_dir)
                    break
                time.sleep(0.15)
    except Exception:
        if backup.exists() and not target_dir.exists():
            backup.rename(target_dir)
        raise
    if backup.exists():
        shutil.rmtree(backup, ignore_errors=True)


def _resolve_skill_source(explicit=None):
    if explicit:
        cand = Path(os.path.expandvars(str(explicit))).expanduser().resolve()
        if (cand / 'SKILL.md').is_file():
            return cand
        raise ValueError(f'Skill source missing SKILL.md: {cand}')
    repo_skill = Path(__file__).resolve().parents[4] / 'adapters' / 'skills' / 'editing-workbench'
    if (repo_skill / 'SKILL.md').is_file():
        return repo_skill.resolve()
    packaged = api.RUNTIME / 'plugins' / 'editing-workbench' / 'skills' / 'editing-workbench'
    if (packaged / 'SKILL.md').is_file():
        return packaged.resolve()
    raise FileNotFoundError('Could not locate clean editing-workbench Skill template')


def _deduplicate_legacy_global_mcp(plug_root):
    """Remove duplicate legacy openedit-engine entry from parent mcp_config.json when installing core plugin."""
    if plug_root.name != 'plugins':
        return None
    global_mcp = plug_root.parent / 'mcp_config.json'
    if not global_mcp.is_file():
        return None
    try:
        data = json.loads(global_mcp.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    servers = data.get('mcpServers')
    if not isinstance(servers, dict) or 'openedit-engine' not in servers:
        return None
    entry = servers.get('openedit-engine')
    if not isinstance(entry, dict):
        return None
    args = entry.get('args')
    cmd = str(entry.get('command') or '').lower()
    is_openedit = (
        (isinstance(args, list) and any(str(a) == 'openedit_engine.mcp_server' for a in args))
        or 'openedit' in cmd
    )
    if not is_openedit:
        return None
    servers.pop('openedit-engine', None)
    try:
        runtime_common.write_json_atomic(global_mcp, data)
    except (OSError, ValueError):
        return None
    return str(global_mcp)


def install_core_plugin(
    plugins_dir=None,
    *,
    python_exe=None,
    tools_dir=None,
    engine_dir=None,
    skill_source=None,
    state_dir=None,
):
    """Install or update the core editing-workbench Antigravity plugin atomically."""
    plug_root = _resolve_plugins_dir(plugins_dir)
    plug_root.mkdir(parents=True, exist_ok=True)
    target = _child_dir(plug_root, CORE_PLUGIN_DIR, 'core plugin dir')
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)
    py_path = str(Path(python_exe).resolve() if python_exe else Path(sys.executable).resolve())
    src_skill = _resolve_skill_source(skill_source)
    logo_src = api.RUNTIME / 'plugins' / CORE_PLUGIN_DIR / 'assets' / 'logo.svg'

    with tempfile.TemporaryDirectory(prefix='.stage-core-', dir=plug_root) as tmp:
        stage = Path(tmp) / CORE_PLUGIN_DIR
        stage.mkdir(parents=True, exist_ok=True)

        dst_skill = stage / 'skills' / 'editing-workbench'
        dst_skill.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_skill / 'SKILL.md', dst_skill / 'SKILL.md')
        for sub in ('agents', 'modules'):
            sub_src = src_skill / sub
            if sub_src.is_dir():
                shutil.copytree(sub_src, dst_skill / sub)

        if logo_src.is_file():
            (stage / 'assets').mkdir(parents=True, exist_ok=True)
            shutil.copy2(logo_src, stage / 'assets' / 'logo.svg')

        sidecar_src = api.RUNTIME / 'plugins' / CORE_PLUGIN_DIR / 'sidecars' / 'workbench_ui'
        if sidecar_src.is_dir():
            sidecar_dst = stage / 'sidecars' / 'workbench_ui'
            sidecar_dst.mkdir(parents=True, exist_ok=True)
            for fname in ('main.mjs', 'index.html'):
                src_f = sidecar_src / fname
                if src_f.is_file():
                    shutil.copy2(src_f, sidecar_dst / fname)
            sidecar_env = {
                'OPENEDIT_PYTHON': py_path,
                'DO_NOT_TRACK': '1',
                'OPENEDIT_PLUGINS_DIR': str(plug_root),
            }
            if tools_dir is not None:
                sidecar_env['OPENEDIT_CRAFT_TOOLS_DIR'] = str(tools_root)
            runtime_common.write_json_atomic(
                sidecar_dst / 'sidecar.json',
                {
                    'command': 'node',
                    'args': ['main.mjs'],
                    'env': sidecar_env,
                    'restart_policy': 'always',
                    'display_name': '视频工作台',
                    'description': 'OpenEdit 视频工作台本地控制面板：核心环境体检、按需挂载/下载扩展插件与离线 AI 模型。',
                    'has_web_ui': True,
                    'agent_permissions': {'allows_user_interactions': False},
                    'ui_config': {
                        'display_name': '视频工作台',
                        'views': [
                            {
                                'path': '/',
                                'entrypoint': 'SIDECAR_UI_ENTRYPOINT_AUX_PANE',
                                'title': '视频工作台',
                            },
                            {
                                'path': '/',
                                'entrypoint': 'SIDECAR_UI_ENTRYPOINT_SIDEBAR',
                                'title': '视频工作台',
                            },
                        ],
                    },
                },
            )

        canvas_src = api.RUNTIME / 'plugins' / CORE_PLUGIN_DIR / 'sidecars' / 'canvas_ui'
        if canvas_src.is_dir():
            canvas_dst = stage / 'sidecars' / 'canvas_ui'
            canvas_dst.mkdir(parents=True, exist_ok=True)
            for fname in ('main.mjs', 'index.html'):
                src_f = canvas_src / fname
                if src_f.is_file():
                    shutil.copy2(src_f, canvas_dst / fname)
            canvas_env = {
                'OPENEDIT_PYTHON': py_path,
                'DO_NOT_TRACK': '1',
                'OPENEDIT_PLUGINS_DIR': str(plug_root),
            }
            if tools_dir is not None:
                canvas_env['OPENEDIT_CRAFT_TOOLS_DIR'] = str(tools_root)
            runtime_common.write_json_atomic(
                canvas_dst / 'sidecar.json',
                {
                    'command': 'node',
                    'args': ['main.mjs'],
                    'env': canvas_env,
                    'restart_policy': 'always',
                    'display_name': '制片画布',
                    'description': '轻量多项目 API 制片画布：按项目隔离查看素材、提示词与生成视频，随时增删 API 渠道。',
                    'has_web_ui': True,
                    'agent_permissions': {'allows_user_interactions': False},
                    'ui_config': {
                        'display_name': '制片画布',
                        'views': [
                            {
                                'path': '/',
                                'entrypoint': 'SIDECAR_UI_ENTRYPOINT_AUX_PANE',
                                'title': '制片画布',
                            },
                            {
                                'path': '/',
                                'entrypoint': 'SIDECAR_UI_ENTRYPOINT_SIDEBAR',
                                'title': '制片画布',
                            },
                        ],
                    },
                },
            )

        manifest = {
            'name': 'editing-workbench',
            'displayName': 'OpenEdit Video Workbench',
            'version': __version__,
            'description': 'Pure open-source video editing workbench (FilmCraft + EffectCraft + FFmpeg) with built-in on-demand extension manager.',
            'logo': 'assets/logo.svg',
            'homepage': 'https://github.com/buyaoqifiyiyi/editing-workbench',
            'repository': 'https://github.com/buyaoqifiyiyi/editing-workbench',
            'suggestedPrompts': [
                '打开视频工作台面板查看环境和按需扩展',
                '检查 FilmCraft、EffectCraft 和 FFmpeg 后端是否就绪',
                '按素材与参考视频规划一套纯开源剪辑方案',
            ],
        }
        runtime_common.write_json_atomic(stage / 'plugin.json', manifest)

        env_map = {'DO_NOT_TRACK': '1'}
        if tools_dir is not None:
            env_map['OPENEDIT_CRAFT_TOOLS_DIR'] = str(tools_root)
        if state_dir is not None:
            env_map['OPENEDIT_ENGINE_STATE_DIR'] = str(Path(state_dir).resolve())
        elif engine_dir is not None:
            env_map['OPENEDIT_ENGINE_STATE_DIR'] = str(engine_root / 'jobs')
        mcp_cfg = {
            'mcpServers': {
                'openedit-engine': {
                    'command': py_path,
                    'args': ['-m', 'openedit_engine.mcp_server'],
                    'env': env_map,
                }
            }
        }
        runtime_common.write_json_atomic(stage / 'mcp_config.json', mcp_cfg)
        _write_managed_marker(stage, 'core', __version__)
        _swap_staged_dir(stage, target)

    dedup_path = _deduplicate_legacy_global_mcp(plug_root)
    return {
        'status': 'installed',
        'id': 'core',
        'plugin_dir': str(target),
        'version': __version__,
        'python': py_path,
        'deduplicated_global_mcp': dedup_path,
    }


def _discover_openmotion_dir(explicit=None, tools_root=None):
    if explicit:
        cand = Path(os.path.expandvars(str(explicit))).expanduser()
        if (cand / 'mcp.ts').is_file():
            return cand.resolve()
    env_dir = os.environ.get('OPENEDIT_OPENMOTION_DIR', '').strip()
    if env_dir:
        cand = Path(os.path.expandvars(env_dir)).expanduser()
        if (cand / 'mcp.ts').is_file():
            return cand.resolve()
    managed_root = Path(tools_root).resolve() if tools_root is not None else bootstrap_tools.default_tools_dir()
    managed_cand = managed_root / 'openmotion-app'
    if (managed_cand / 'mcp.ts').is_file() and (managed_cand / 'node_modules').is_dir():
        return managed_cand.resolve()
    candidates = []
    if os.name == 'nt':
        local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        candidates.append(local_app / 'Programs' / 'OpenMotion' / 'openmotion-app')
    else:
        candidates.extend([
            Path.home() / 'Applications' / 'OpenMotion' / 'openmotion-app',
            Path.home() / '.local' / 'share' / 'OpenMotion' / 'openmotion-app',
        ])
    for cand in candidates:
        if (cand / 'mcp.ts').is_file():
            return cand.resolve()
    return None


def _node_version_info():
    node_bin = shutil.which('node')
    if not node_bin:
        return None, None
    try:
        proc = subprocess.run(
            [node_bin, '--version'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=5,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        ver = (proc.stdout or '').strip() if proc.returncode == 0 else None
        return node_bin, ver
    except (OSError, subprocess.SubprocessError):
        return node_bin, None


def _parse_node_version_tuple(ver_str):
    if not ver_str:
        return None
    m = re.match(r'^v?(\d+)\.(\d+)\.(\d+)', str(ver_str).strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _resolve_npm_bin():
    candidates = ('npm.cmd', 'npm') if os.name == 'nt' else ('npm',)
    for name in candidates:
        found = shutil.which(name)
        if found:
            return found
    return None


def _install_openmotion_app(package, pinned_version, tools_root, env):
    node_bin, node_ver = _node_version_info()
    npm_bin = _resolve_npm_bin()
    parsed = _parse_node_version_tuple(node_ver)
    if not node_bin or not npm_bin or parsed is None or parsed < (22, 18, 0):
        raise RuntimeError(
            f'安装 OpenMotion 需要本机已安装 Node.js >= 22.18 与 npm（当前: {node_ver or "未检测到"}），请先安装 Node.js 后重试。'
        )

    app_target = tools_root / 'openmotion-app'
    if (app_target / 'mcp.ts').is_file() and (app_target / 'node_modules').is_dir():
        try:
            pkg_meta = json.loads((app_target / 'package.json').read_text(encoding='utf-8'))
            if not pinned_version or pkg_meta.get('version') == pinned_version:
                return app_target.resolve()
        except (OSError, ValueError):
            pass

    tools_root.mkdir(parents=True, exist_ok=True)
    pkg_dir = tools_root / 'openmotion-pkg'
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg_json = pkg_dir / 'package.json'
    if not pkg_json.is_file():
        runtime_common.write_json_atomic(pkg_json, {'private': True})

    pkg_spec = f'{package}@{pinned_version}' if pinned_version else package
    install_proc = subprocess.run(
        [npm_bin, 'install', '--no-audit', '--no-fund', '--ignore-scripts', pkg_spec],
        cwd=str(pkg_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=300,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if install_proc.returncode != 0:
        err_tail = (install_proc.stderr or install_proc.stdout or '').strip()[-600:]
        raise RuntimeError(f'npm install {pkg_spec} failed (exit {install_proc.returncode}): {err_tail}')

    pkg_parts = package.split('/')
    payload_dir = pkg_dir.joinpath('node_modules', *pkg_parts, 'payload')
    archives = sorted(payload_dir.glob('openmotion-application-*.tar.gz')) if payload_dir.is_dir() else []
    if not archives:
        raise RuntimeError(f'Missing OpenMotion application archive in {payload_dir}')
    archive = archives[-1]

    manifest_path = payload_dir / 'release-npm.json'
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        expected_sha = ((manifest.get('application') or {}).get('sha256') or '').lower()
        if expected_sha:
            actual_sha = hashlib.sha256(archive.read_bytes()).hexdigest().lower()
            if actual_sha != expected_sha:
                raise RuntimeError(f'OpenMotion archive SHA-256 mismatch: expected {expected_sha}, got {actual_sha}')

    with tempfile.TemporaryDirectory(prefix='.stage-openmotion-', dir=tools_root) as tmp:
        stage = Path(tmp) / 'openmotion-app'
        stage.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, 'r:gz') as tf:
            tf.extractall(stage, filter='data')
        if not (stage / 'mcp.ts').is_file():
            raise RuntimeError(f'Extracted OpenMotion archive missing mcp.ts: {archive}')
        ci_proc = subprocess.run(
            [npm_bin, 'ci', '--omit=dev', '--ignore-scripts', '--no-audit', '--no-fund'],
            cwd=str(stage),
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=600,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        if ci_proc.returncode != 0:
            err_tail = (ci_proc.stderr or ci_proc.stdout or '').strip()[-600:]
            raise RuntimeError(f'npm ci for OpenMotion failed (exit {ci_proc.returncode}): {err_tail}')
        _swap_staged_dir(stage, app_target)

    return app_target.resolve()


def _discover_cli_with_venv(discover_fn, tools_root, venv_name, bin_name):
    cli = discover_fn()
    if cli is None and tools_root is not None:
        exe_name = f'{bin_name}.exe' if os.name == 'nt' else bin_name
        rel = ('Scripts/' + exe_name) if os.name == 'nt' else ('bin/' + exe_name)
        cand = Path(tools_root) / 'venvs' / venv_name / rel
        if cand.is_file():
            cli = cand.resolve()
    return cli


def _accounts_cache_path(engine_root):
    return Path(engine_root).resolve() / ACCOUNTS_CACHE_FILE


def _read_accounts_cache(engine_root):
    path = _accounts_cache_path(engine_root)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_accounts_cache(engine_root, data):
    """Persist strictly non-secret account display metadata atomically."""
    if not isinstance(data, dict):
        return
    sanitized = {}
    if isinstance(data.get('colab'), dict):
        c = data['colab']
        sanitized['colab'] = {
            'email': c.get('email'),
            'auth_provider': c.get('auth_provider'),
            'expires_in': c.get('expires_in'),
            'balance': c.get('balance'),
            'usage_rate_per_hr': c.get('usage_rate_per_hr'),
            'active_assignments': c.get('active_assignments'),
            'drive_total_bytes': c.get('drive_total_bytes'),
            'drive_used_bytes': c.get('drive_used_bytes'),
            'drive_free_bytes': c.get('drive_free_bytes'),
            'checked_at': c.get('checked_at'),
            'error': c.get('error'),
        }
    if isinstance(data.get('flow'), dict):
        f = data['flow']
        profiles_clean = []
        for p in (f.get('profiles') or []):
            if not isinstance(p, dict):
                continue
            profiles_clean.append({
                'profile': p.get('profile'),
                'is_default': bool(p.get('is_default')),
                'email': p.get('email'),
                'authenticated': bool(p.get('authenticated')),
                'cookies_present': bool(p.get('cookies_present')),
                'credits': p.get('credits'),
                'subscription_credits': p.get('subscription_credits'),
                'service_tier': p.get('service_tier'),
                'user_paygate_tier': p.get('user_paygate_tier'),
                'status': p.get('status'),
            })
        sanitized['flow'] = {
            'cli_version': f.get('cli_version'),
            'default_profile': f.get('default_profile'),
            'total_credits': f.get('total_credits'),
            'profiles': profiles_clean,
            'checked_at': f.get('checked_at'),
            'error': f.get('error'),
        }
    if isinstance(data.get('libtv'), dict):
        ltv = data['libtv']
        sanitized['libtv'] = {
            'gateway_ready': ltv.get('gateway_ready'),
            'authenticated': bool(ltv.get('authenticated')),
            'nickname': ltv.get('nickname'),
            'member_name': ltv.get('member_name'),
            'member_effective': ltv.get('member_effective'),
            'service_version': ltv.get('service_version'),
            'execution_admission': ltv.get('execution_admission'),
            'checked_at': ltv.get('checked_at'),
            'error': ltv.get('error'),
        }
    sanitized['updated_at'] = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    try:
        eng = Path(engine_root).resolve()
        eng.mkdir(parents=True, exist_ok=True)
        runtime_common.write_json_atomic(_accounts_cache_path(eng), sanitized)
    except OSError:
        pass


def _discover_gflow_data_dir(explicit=None):
    if explicit:
        cand = Path(os.path.expandvars(str(explicit))).expanduser().resolve()
        return cand if cand.is_dir() else None
    env_dir = os.environ.get('GFLOW_CLI_DATA_DIR', '').strip()
    if env_dir:
        cand = Path(os.path.expandvars(env_dir)).expanduser().resolve()
        return cand if cand.is_dir() else None
    cands = []
    if os.name == 'nt':
        local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
        cands.append(local_app / 'ffroliva' / 'gflow-cli')
    elif sys.platform == 'darwin':
        cands.append(Path.home() / 'Library' / 'Application Support' / 'gflow-cli')
    else:
        xdg_data = Path(os.environ.get('XDG_DATA_HOME') or (Path.home() / '.local' / 'share'))
        cands.append(xdg_data / 'gflow-cli')
        cands.append(xdg_data / 'ffroliva' / 'gflow-cli')
    for cand in cands:
        if cand.is_dir():
            return cand.resolve()
    return None


def _probe_gflow_local_profiles(gflow_data_dir=None):
    """Zero-subprocess read of non-secret gflow config.toml and Chromium profile emails/cookies presence."""
    data_dir = _discover_gflow_data_dir(gflow_data_dir)
    if data_dir is None:
        return None, []

    default_profile = None
    cfg_path = data_dir / 'config.toml'
    if cfg_path.is_file():
        try:
            cfg = tomllib.loads(cfg_path.read_text(encoding='utf-8-sig'))
            raw_def = cfg.get('default_profile')
            if isinstance(raw_def, str) and raw_def.strip():
                default_profile = raw_def.strip()
        except (OSError, tomllib.TOMLDecodeError):
            pass

    profiles = []
    for child in sorted(data_dir.glob('profile_*')):
        if not child.is_dir():
            continue
        prof_name = child.name[len('profile_'):]
        if not prof_name:
            continue
        email = None
        pref_path = child / 'Default' / 'Preferences'
        if pref_path.is_file():
            try:
                pref_data = json.loads(pref_path.read_text(encoding='utf-8', errors='replace'))
                accts = pref_data.get('account_info')
                if isinstance(accts, list):
                    for acct in accts:
                        if isinstance(acct, dict) and isinstance(acct.get('email'), str) and '@' in acct['email']:
                            email = acct['email'].strip()
                            break
            except (OSError, ValueError):
                pass
        cookies_present = (
            (child / 'Default' / 'Network' / 'Cookies').is_file()
            or (child / 'Default' / 'Cookies').is_file()
        )
        profiles.append({
            'profile': prof_name,
            'is_default': bool(default_profile and prof_name == default_profile),
            'email': email,
            'authenticated': cookies_present,
            'cookies_present': cookies_present,
            'credits': None,
            'subscription_credits': None,
            'service_tier': None,
            'user_paygate_tier': None,
            'status': 'cached_local' if cookies_present else 'needs_login',
        })
    if default_profile is None and profiles:
        profiles[0]['is_default'] = True
        default_profile = profiles[0]['profile']
    return default_profile, profiles


def _version_tuple(raw):
    nums = [int(part) for part in re.findall(r'\d+', str(raw or ''))]
    return tuple(nums)


def _ego_cookie_file_exists(profile_dir):
    for rel in (('Network', 'Cookies'), ('Cookies',)):
        cand = profile_dir.joinpath(*rel)
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return True
        except OSError:
            continue
    return False


def _probe_ego_local(ego_user_data_dir=None, *, ego_cli=None, ego_app=None):
    """Zero-subprocess non-secret probe of ego lite browser/CLI installation and local session presence."""
    cli_path = ego_cli if ego_cli is not None else runtime_paths.discover_ego_browser_cli()
    app_path = ego_app if ego_app is not None else runtime_paths.discover_ego_app_exe()
    installed = bool(cli_path or app_path)

    version = None
    ver_file = Path.home() / '.local' / 'share' / 'ego' / 'lite_running_version'
    if installed and ver_file.is_file():
        try:
            m = re.search(r'([0-9]+\.[0-9]+(?:\.[0-9A-Za-z._-]*)*)', ver_file.read_text(encoding='utf-8', errors='replace'))
            if m:
                version = m.group(1)
        except OSError:
            pass

    if installed and not version and app_path is not None:
        app_p = Path(app_path)
        if app_p.is_file():
            try:
                ver_dirs = [
                    child.name
                    for child in app_p.parent.iterdir()
                    if child.is_dir() and re.match(r'^\d+\.\d+\.\d+', child.name)
                ]
                if ver_dirs:
                    version = max(ver_dirs, key=_version_tuple)
            except OSError:
                pass
        elif app_p.is_dir():
            plist_path = app_p / 'Contents' / 'Info.plist'
            if plist_path.is_file():
                try:
                    info = plistlib.loads(plist_path.read_bytes())
                    raw_ver = info.get('CFBundleShortVersionString') or info.get('CFBundleVersion')
                    if isinstance(raw_ver, str) and raw_ver.strip():
                        version = raw_ver.strip()
                except Exception:
                    pass

    data_dirs = []
    if ego_user_data_dir:
        cand = Path(os.path.expandvars(str(ego_user_data_dir))).expanduser()
        if cand.is_dir():
            data_dirs.append(cand)
    else:
        if os.name == 'nt':
            local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
            cands = [local_app / 'Citro Labs' / 'ego lite' / 'User Data']
        elif sys.platform == 'darwin':
            app_sup = Path.home() / 'Library' / 'Application Support'
            cands = [app_sup / 'Citro Labs' / 'ego lite', app_sup / 'ego lite']
        else:
            cfg_home = Path(os.environ.get('XDG_CONFIG_HOME') or (Path.home() / '.config'))
            cands = [cfg_home / 'ego lite', cfg_home / 'Citro Labs' / 'ego lite']
        for cand in cands:
            if cand.is_dir():
                data_dirs.append(cand)

    cookies_present = False
    for data_dir in data_dirs:
        if _ego_cookie_file_exists(data_dir):
            cookies_present = True
            break
        check_dirs = [data_dir / 'Default']
        try:
            check_dirs.extend(sorted(data_dir.glob('Profile *')))
        except OSError:
            pass
        for prof_dir in check_dirs:
            if prof_dir.is_dir() and _ego_cookie_file_exists(prof_dir):
                cookies_present = True
                break
        if cookies_present:
            break

    return {
        'installed': installed,
        'cli_installed': bool(cli_path),
        'cli_path': str(cli_path) if cli_path else None,
        'app_path': str(app_path) if app_path else None,
        'version': version,
        'cookies_present': cookies_present,
        'download_url': EGO_DOWNLOAD_URL,
    }


def _parse_colab_whoami(stdout_text):
    out = {'email': None, 'auth_provider': None, 'expires_in': None}
    for line in str(stdout_text or '').splitlines():
        key, sep, val = line.partition(':')
        if not sep:
            continue
        k = key.strip().lower()
        v = val.strip()
        if not v:
            continue
        if k == 'email':
            out['email'] = v
        elif k == 'auth provider':
            out['auth_provider'] = v
        elif k == 'expires in':
            out['expires_in'] = v
    return out


def _clean_cli_output(text, max_len=360):
    lines = [ln.strip() for ln in str(text or '').splitlines() if ln.strip()]
    joined = ' '.join(lines)
    return joined[:max_len]


def _default_mcp_oauth_tokens_path():
    return Path.home() / '.gemini' / 'antigravity' / 'mcp_oauth_tokens.json'


def _mcp_config_has_libtv(cfg_path):
    try:
        data = json.loads(Path(cfg_path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return False
    servers = data.get('mcpServers') if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return False
    for srv in servers.values():
        if not isinstance(srv, dict):
            continue
        raw_url = srv.get('url') or srv.get('serverUrl')
        if isinstance(raw_url, str) and raw_url.strip().rstrip('/') == LIBTV_MCP_URL:
            return True
    return False


def _find_libtv_mcp_config(plug_root):
    root = Path(plug_root)
    plugin_hit = None
    global_hit = None
    other_hit = None
    plugin_cfg = root / 'libtv-workbench' / 'mcp_config.json'
    if plugin_cfg.is_file() and _mcp_config_has_libtv(plugin_cfg):
        plugin_hit = str(plugin_cfg.resolve())
    if root.name == 'plugins':
        global_cfg = root.parent / 'mcp_config.json'
        if global_cfg.is_file() and _mcp_config_has_libtv(global_cfg):
            global_hit = str(global_cfg.resolve())
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name == 'libtv-workbench':
                continue
            cand = child / 'mcp_config.json'
            if cand.is_file() and _mcp_config_has_libtv(cand):
                other_hit = str(cand.resolve())
                break
    source = 'plugin' if plugin_hit else ('global' if global_hit else ('other_plugin' if other_hit else None))
    hit_path = plugin_hit or global_hit or other_hit
    return {
        'configured': bool(hit_path),
        'source': source,
        'path': hit_path,
        'plugin_configured': bool(plugin_hit),
        'global_configured': bool(global_hit),
        'other_plugin_configured': bool(other_hit),
    }


def _parse_iso_timestamp(value):
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str) or not value.strip():
        return None
    text = re.sub(r'(\.\d{6})\d+', r'\1', value.strip())
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _format_expires_in(expiry_ts):
    if expiry_ts is None:
        return None
    delta = int(expiry_ts - time.time())
    if delta <= 0:
        return '已过期'
    if delta < 3600:
        return f'{max(1, delta // 60)}m'
    hours, rem = divmod(delta, 3600)
    mins = rem // 60
    return f'{hours}h {mins}m' if mins else f'{hours}h'


def _auth_login_state_path(engine_dir):
    return _resolve_engine_dir(engine_dir) / AUTH_LOGIN_STATE_FILE


def _write_auth_login_state(engine_dir, payload):
    """Persist strictly non-secret OAuth flow progress for panel polling."""
    allowed = ('provider', 'state', 'started_at', 'updated_at', 'finished_at', 'message', 'error')
    clean = {k: payload.get(k) for k in allowed if k in payload and payload.get(k) is not None}
    now = time.time()
    clean.setdefault('updated_at', now)
    try:
        runtime_common.write_json_atomic(_auth_login_state_path(engine_dir), clean)
    except OSError:
        pass
    return clean


def _read_auth_login_state(engine_dir, *, max_age_seconds=600):
    path = _auth_login_state_path(engine_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ts = max(
        float(data.get('updated_at') or 0),
        float(data.get('started_at') or 0),
        float(data.get('finished_at') or 0),
    )
    if ts <= 0 or (time.time() - ts) > max_age_seconds:
        return None
    allowed = ('provider', 'state', 'started_at', 'updated_at', 'finished_at', 'message', 'error')
    return {k: data.get(k) for k in allowed if k in data}


def _read_libtv_oauth_full(oauth_tokens_path=None):
    """Read LibTV OAuth metadata plus internal secret fields (never return secrets to UI)."""
    tok_path = Path(oauth_tokens_path) if oauth_tokens_path is not None else _default_mcp_oauth_tokens_path()
    empty_meta = {
        'authenticated': False,
        'has_refresh_token': False,
        'expired': False,
        'expires_at': None,
        'expires_in': None,
    }
    empty_secrets = {
        'access_token': None,
        'refresh_token': None,
        'client_id': None,
        'client_secret': None,
        'token_url': None,
        'auth_style': 1,
    }
    if not tok_path.is_file():
        return empty_meta, empty_secrets
    try:
        data = json.loads(tok_path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return empty_meta, empty_secrets
    if not isinstance(data, dict):
        return empty_meta, empty_secrets
    entry = data.get(LIBTV_MCP_URL)
    if not isinstance(entry, dict):
        for k, v in data.items():
            if isinstance(k, str) and k.strip().rstrip('/') == LIBTV_MCP_URL and isinstance(v, dict):
                entry = v
                break
    if not isinstance(entry, dict):
        return empty_meta, empty_secrets
    tok_obj = entry.get('token')
    access_token = None
    refresh_token = None
    expiry_iso = None
    if isinstance(tok_obj, dict):
        raw_acc = tok_obj.get('access_token')
        if isinstance(raw_acc, str) and raw_acc.strip():
            access_token = raw_acc.strip()
        raw_ref = tok_obj.get('refresh_token')
        if isinstance(raw_ref, str) and raw_ref.strip():
            refresh_token = raw_ref.strip()
        expiry_iso = tok_obj.get('expiry') or tok_obj.get('expires_at')
    elif isinstance(tok_obj, str) and tok_obj.strip():
        access_token = tok_obj.strip()
    raw_cid = entry.get('client_id')
    client_id = raw_cid.strip() if isinstance(raw_cid, str) and raw_cid.strip() else None
    raw_csec = entry.get('client_secret')
    client_secret = raw_csec.strip() if isinstance(raw_csec, str) and raw_csec.strip() else None
    raw_turl = entry.get('token_url')
    token_url = raw_turl.strip() if isinstance(raw_turl, str) and raw_turl.strip() else None
    auth_style = entry.get('auth_style') if isinstance(entry.get('auth_style'), int) else 1
    secrets_bundle = {
        'access_token': access_token,
        'refresh_token': refresh_token,
        'client_id': client_id,
        'client_secret': client_secret,
        'token_url': token_url,
        'auth_style': auth_style,
    }
    expiry_ts = _parse_iso_timestamp(expiry_iso)
    expired = bool(expiry_ts is not None and expiry_ts <= time.time())
    has_refresh = bool(refresh_token)
    if not access_token and not has_refresh:
        return empty_meta, secrets_bundle
    return {
        'authenticated': bool((access_token and not expired) or has_refresh),
        'has_refresh_token': has_refresh,
        'expired': bool(expired or not access_token),
        'expires_at': expiry_iso if isinstance(expiry_iso, str) else None,
        'expires_in': _format_expires_in(expiry_ts) if expiry_ts is not None else ('已过期' if not access_token else None),
    }, secrets_bundle


def _read_libtv_oauth_entry(oauth_tokens_path=None):
    """Read LibTV OAuth state without ever returning secrets in metadata."""
    meta, secrets_bundle = _read_libtv_oauth_full(oauth_tokens_path)
    return meta, secrets_bundle['access_token']


def _save_libtv_oauth_entry(entry, oauth_tokens_path=None):
    """Atomically write the LibTV OAuth entry while preserving all sibling MCP server keys."""
    tok_path = Path(oauth_tokens_path) if oauth_tokens_path is not None else _default_mcp_oauth_tokens_path()
    tok_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = tok_path.with_suffix('.lock')
    with runtime_common.file_lock(lock_path, blocking=True, busy_message='OAuth token store is locked'):
        data = {}
        if tok_path.is_file():
            try:
                loaded = json.loads(tok_path.read_text(encoding='utf-8-sig'))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError):
                data = {}
        stale_keys = [k for k in data if isinstance(k, str) and k != LIBTV_MCP_URL and k.strip().rstrip('/') == LIBTV_MCP_URL]
        for k in stale_keys:
            data.pop(k, None)
        data[LIBTV_MCP_URL] = entry
        runtime_common.write_json_atomic(tok_path, data)


def _build_libtv_token_entry(token_payload, *, client_id, token_url, client_secret=None, fallback_refresh_token=None, auth_style=1):
    access_token = str(token_payload.get('access_token') or '').strip()
    if not access_token:
        raise ValueError('OAuth token response missing access_token')
    refresh_token = str(token_payload.get('refresh_token') or fallback_refresh_token or '').strip()
    try:
        expires_in = max(60, int(token_payload.get('expires_in') or 3600))
    except (TypeError, ValueError):
        expires_in = 3600
    expiry_iso = datetime.fromtimestamp(time.time() + expires_in, tz=timezone.utc).isoformat()
    tok_obj = {
        'access_token': access_token,
        'token_type': str(token_payload.get('token_type') or 'Bearer'),
        'expiry': expiry_iso,
        'expires_in': expires_in,
    }
    if refresh_token:
        tok_obj['refresh_token'] = refresh_token
    entry = {
        'client_id': client_id,
        'token': tok_obj,
        'token_url': token_url,
        'auth_style': int(auth_style or 1),
    }
    if client_secret:
        entry['client_secret'] = client_secret
    return entry


def _refresh_libtv_oauth_token(secret_bundle, settings, oauth_tokens_path=None, timeout=10):
    """Renew an expired LibTV OAuth access token using its refresh_token."""
    refresh_token = (secret_bundle or {}).get('refresh_token')
    client_id = (secret_bundle or {}).get('client_id')
    if not refresh_token or not client_id:
        raise ValueError('Missing refresh_token or client_id')
    token_url = (secret_bundle or {}).get('token_url') or LIBTV_OAUTH_DEFAULT_TOKEN
    form = {
        'grant_type': 'refresh_token',
        'refresh_token': refresh_token,
        'client_id': client_id,
        'resource': LIBTV_MCP_URL,
    }
    client_secret = (secret_bundle or {}).get('client_secret')
    if client_secret:
        form['client_secret'] = client_secret
    req = urllib.request.Request(
        token_url,
        data=urlencode(form).encode('utf-8'),
        headers={
            'Content-Type': 'application/x-www-form-urlencoded',
            'Accept': 'application/json',
            'User-Agent': 'openedit-workbench',
        },
        method='POST',
    )
    with _open_libtv_request(req, settings, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode('utf-8', errors='replace'))
    if not isinstance(payload, dict) or not payload.get('access_token'):
        raise ValueError('LibTV token refresh returned invalid payload')
    entry = _build_libtv_token_entry(
        payload,
        client_id=client_id,
        token_url=token_url,
        client_secret=client_secret,
        fallback_refresh_token=refresh_token,
        auth_style=(secret_bundle or {}).get('auth_style') or 1,
    )
    _save_libtv_oauth_entry(entry, oauth_tokens_path=oauth_tokens_path)
    return _read_libtv_oauth_entry(oauth_tokens_path=oauth_tokens_path)


def _probe_libtv_oauth_local(oauth_tokens_path=None):
    meta, _ = _read_libtv_oauth_entry(oauth_tokens_path)
    return meta


def _open_libtv_request(req, settings, *, timeout=10):
    proxy = (settings or {}).get('proxy') or ''
    has_env_proxy = any(os.environ.get(k, '').strip() for k in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy'))
    if not has_env_proxy and isinstance(proxy, str) and proxy.lower().startswith(('http://', 'https://')):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _parse_libtv_mcp_payload(raw_text):
    text = str(raw_text or '').strip()
    if not text:
        return None
    rpc_obj = None
    data_lines = [ln[5:].strip() for ln in text.splitlines() if ln.startswith('data:')]
    for candidate in reversed(data_lines):
        if not candidate or candidate == '[DONE]':
            continue
        try:
            rpc_obj = json.loads(candidate)
            break
        except ValueError:
            continue
    if rpc_obj is None:
        try:
            rpc_obj = json.loads(text)
        except ValueError:
            return None
    if not isinstance(rpc_obj, dict):
        return None
    res = rpc_obj.get('result')
    if not isinstance(res, dict):
        return None
    if isinstance(res.get('structuredContent'), dict):
        return res['structuredContent']
    content = res.get('content')
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and isinstance(item.get('text'), str):
                try:
                    parsed = json.loads(item['text'])
                    if isinstance(parsed, dict):
                        return parsed
                except ValueError:
                    continue
    return None


def _probe_libtv_live(settings, oauth_tokens_path=None, timeout=10):
    oauth_meta, secret_bundle = _read_libtv_oauth_full(oauth_tokens_path)
    access_token = secret_bundle.get('access_token')
    refreshed = False
    out = {
        'gateway_ready': None,
        'authenticated': oauth_meta['authenticated'],
        'has_refresh_token': oauth_meta['has_refresh_token'],
        'expired': oauth_meta['expired'],
        'expires_in': oauth_meta['expires_in'],
        'oauth_refreshed': False,
        'nickname': None,
        'member_name': None,
        'member_effective': None,
        'service_version': None,
        'execution_admission': None,
        'error': None,
    }
    try:
        req = urllib.request.Request(LIBTV_HEALTH_URL, headers={'User-Agent': 'openedit-workbench'})
        with _open_libtv_request(req, settings, timeout=timeout) as resp:
            health = json.loads(resp.read().decode('utf-8', errors='replace'))
        out['gateway_ready'] = bool(isinstance(health, dict) and health.get('ready'))
    except Exception as exc:
        out['gateway_ready'] = False
        out['error'] = f'无法连接 LibTV 网关: {exc}'
        return out

    can_refresh = bool(secret_bundle.get('refresh_token') and secret_bundle.get('client_id'))
    if (oauth_meta.get('expired') or not access_token) and can_refresh:
        try:
            oauth_meta, access_token = _refresh_libtv_oauth_token(
                secret_bundle, settings, oauth_tokens_path=oauth_tokens_path, timeout=timeout,
            )
            refreshed = True
            out['oauth_refreshed'] = True
            out['authenticated'] = oauth_meta['authenticated']
            out['expired'] = oauth_meta['expired']
            out['expires_in'] = oauth_meta['expires_in']
            out['has_refresh_token'] = oauth_meta['has_refresh_token']
        except Exception as exc:
            if not access_token:
                out['authenticated'] = False
                out['expired'] = True
                out['error'] = f'LibTV 令牌自动续期失败，请点击「登录」重新弹出 MCP 授权页（{exc}）。'
                return out

    if not access_token:
        return out

    def _call_mcp(tok, payload, sid=None):
        req_headers = {
            'Authorization': f'Bearer {tok}',
            'Content-Type': 'application/json',
            'Accept': 'application/json, text/event-stream',
            'User-Agent': 'openedit-workbench',
        }
        if sid:
            req_headers['Mcp-Session-Id'] = sid
        req = urllib.request.Request(
            LIBTV_MCP_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers=req_headers,
            method='POST',
        )
        with _open_libtv_request(req, settings, timeout=timeout) as resp:
            return resp.headers.get('Mcp-Session-Id'), resp.read().decode('utf-8', errors='replace')

    for attempt in range(2):
        try:
            sid, _ = _call_mcp(access_token, {
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'initialize',
                'params': {
                    'protocolVersion': '2025-03-26',
                    'capabilities': {},
                    'clientInfo': {'name': 'openedit-workbench', 'version': __version__},
                },
            })
            _, doc_raw = _call_mcp(access_token, {
                'jsonrpc': '2.0',
                'id': 2,
                'method': 'tools/call',
                'params': {'name': 'doctor', 'arguments': {}},
            }, sid=sid)
            doc = _parse_libtv_mcp_payload(doc_raw)
            if not isinstance(doc, dict):
                out['error'] = 'LibTV doctor 返回格式异常，请在 Antigravity 中重新检查连接。'
                return out
            out['authenticated'] = True
            out['expired'] = False
            out['service_version'] = doc.get('serviceVersion')
            if isinstance(doc.get('executionAdmission'), dict):
                out['execution_admission'] = doc['executionAdmission']
            identity = doc.get('identity') if isinstance(doc.get('identity'), dict) else {}
            out['nickname'] = identity.get('nickname')
            active_id = identity.get('activeAccountId')
            accts_wrap = identity.get('accounts') if isinstance(identity.get('accounts'), dict) else {}
            accts = accts_wrap.get('accounts') if isinstance(accts_wrap.get('accounts'), list) else []
            chosen = None
            for item in accts:
                if not isinstance(item, dict):
                    continue
                if active_id is not None and item.get('accountId') == active_id:
                    chosen = item
                    break
                if chosen is None and item.get('isActive'):
                    chosen = item
            if chosen is None and accts and isinstance(accts[0], dict):
                chosen = accts[0]
            member = chosen.get('memberAccount') if isinstance(chosen, dict) and isinstance(chosen.get('memberAccount'), dict) else {}
            if member:
                out['member_name'] = member.get('memberName')
                out['member_effective'] = member.get('effective')
            return out
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and attempt == 0 and not refreshed and can_refresh:
                try:
                    oauth_meta, access_token = _refresh_libtv_oauth_token(
                        secret_bundle, settings, oauth_tokens_path=oauth_tokens_path, timeout=timeout,
                    )
                    refreshed = True
                    out['oauth_refreshed'] = True
                    out['authenticated'] = oauth_meta['authenticated']
                    out['expired'] = oauth_meta['expired']
                    out['expires_in'] = oauth_meta['expires_in']
                    out['has_refresh_token'] = oauth_meta['has_refresh_token']
                    continue
                except Exception:
                    pass
            if exc.code in (401, 403):
                out['authenticated'] = False
                out['expired'] = True
                out['error'] = 'LibTV OAuth 登录态已过期或无效，请点击「登录」重新弹出 MCP 授权页。'
            else:
                out['error'] = f'LibTV 状态检查失败 (HTTP {exc.code})'
            return out
        except Exception as exc:
            out['error'] = f'LibTV 状态检查失败: {exc}'
            return out
    return out


def probe_accounts(
    engine_dir=None,
    tools_dir=None,
    *,
    refresh='none',
    cloud_status=None,
    gflow_data_dir=None,
    ego_user_data_dir=None,
    plugins_dir=None,
    oauth_tokens_path=None,
):
    """Aggregate Colab, Google Flow, and LibTV account details cleanly (0 compute/credits)."""
    refresh_mode = str(refresh or 'none').strip().lower()
    if refresh_mode not in ('none', 'colab', 'flow', 'libtv', 'all'):
        raise ValueError(f'Invalid refresh target: {refresh!r}')

    eng = _resolve_engine_dir(engine_dir)
    tools_root = _resolve_tools_dir(tools_dir)
    plug_root = _resolve_plugins_dir(plugins_dir)
    cache = _read_accounts_cache(eng)
    settings = read_settings(eng)
    c_status = cloud_status if cloud_status is not None else cloud_runtime.probe_cloud_status(
        engine_dir=eng, tools_dir=tools_root, live=False, settings=settings,
    )

    colab_cli = _discover_cli_with_venv(runtime_paths.discover_colab_cli, tools_root, 'google-colab-cli', 'colab')
    gflow_cli = _discover_cli_with_venv(runtime_paths.discover_gflow_cli, tools_root, 'gflow-cli', 'gflow')
    env = _env_with_settings(eng)
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')

    l1 = c_status.get('layer1') or {}
    l1_checks = l1.get('checks') or {}
    l2 = c_status.get('layer2') or {}
    cached_colab = cache.get('colab') if isinstance(cache.get('colab'), dict) else {}
    live_info = c_status.get('live') or l2.get('last_live_check') or {}

    if refresh_mode in ('colab', 'all'):
        whoami_info = {'email': cached_colab.get('email'), 'auth_provider': cached_colab.get('auth_provider'), 'expires_in': None}
        whoami_err = None

        def _fetch_whoami():
            if not colab_cli:
                return None, '未检测到 colab CLI'
            try:
                proc = subprocess.run(
                    [str(colab_cli), 'whoami'],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                    errors='replace',
                    timeout=15,
                    env=env,
                    creationflags=flags,
                )
                if proc.returncode == 0:
                    return _parse_colab_whoami(proc.stdout), None
                return None, _clean_cli_output(proc.stderr or proc.stdout) or f'colab whoami 失败 (exit {proc.returncode})'
            except Exception as exc:
                return None, str(exc)

        with ThreadPoolExecutor(max_workers=2) as pool:
            whoami_fut = pool.submit(_fetch_whoami)
            live_fut = pool.submit(cloud_runtime.probe_live, l1, eng, timeout=25)
            w_res, whoami_err = whoami_fut.result()
            live_res = live_fut.result()

        if isinstance(w_res, dict):
            for k in ('email', 'auth_provider', 'expires_in'):
                if w_res.get(k):
                    whoami_info[k] = w_res[k]
        live_info = live_res
        errors = [err for err in (whoami_err, live_res.get('colab_error'), live_res.get('rclone_error')) if err]
        colab_error = '；'.join(errors) if errors else None
        cached_colab = {
            'email': whoami_info.get('email'),
            'auth_provider': whoami_info.get('auth_provider'),
            'expires_in': whoami_info.get('expires_in'),
            'balance': live_res.get('balance') if live_res.get('balance') is not None else cached_colab.get('balance'),
            'usage_rate_per_hr': live_res.get('usage_rate_per_hr') if live_res.get('usage_rate_per_hr') is not None else cached_colab.get('usage_rate_per_hr'),
            'active_assignments': live_res.get('active_assignments') if live_res.get('active_assignments') is not None else cached_colab.get('active_assignments'),
            'drive_total_bytes': live_res.get('drive_total_bytes') if live_res.get('drive_total_bytes') is not None else cached_colab.get('drive_total_bytes'),
            'drive_used_bytes': live_res.get('drive_used_bytes') if live_res.get('drive_used_bytes') is not None else cached_colab.get('drive_used_bytes'),
            'drive_free_bytes': live_res.get('drive_free_bytes') if live_res.get('drive_free_bytes') is not None else cached_colab.get('drive_free_bytes'),
            'checked_at': now_iso,
            'error': colab_error,
        }
        cache['colab'] = cached_colab
        c_status = cloud_runtime.probe_cloud_status(
            engine_dir=eng, tools_dir=tools_root, live=False, settings=settings,
        )
        c_status['live'] = live_res
        l1 = c_status.get('layer1') or l1
        l1_checks = l1.get('checks') or l1_checks

    colab_account = {
        'cli_installed': bool(colab_cli),
        'cli_path': str(colab_cli) if colab_cli else None,
        'authenticated': bool(l1_checks.get('colab_auth')),
        'auth_source': (l1.get('colab_auth') or {}).get('source'),
        'email': cached_colab.get('email'),
        'auth_provider': cached_colab.get('auth_provider'),
        'expires_in': cached_colab.get('expires_in'),
        'balance': cached_colab.get('balance') if cached_colab.get('balance') is not None else live_info.get('balance'),
        'usage_rate_per_hr': cached_colab.get('usage_rate_per_hr') if cached_colab.get('usage_rate_per_hr') is not None else live_info.get('usage_rate_per_hr'),
        'active_assignments': cached_colab.get('active_assignments') if cached_colab.get('active_assignments') is not None else live_info.get('active_assignments'),
        'drive_mounted': bool((l1.get('drive_workspace') or {}).get('mounted')),
        'drive_ready': bool(l1_checks.get('drive_workspace')),
        'drive_path': (l1.get('drive_workspace') or {}).get('path'),
        'drive_total_bytes': cached_colab.get('drive_total_bytes') if cached_colab.get('drive_total_bytes') is not None else live_info.get('drive_total_bytes'),
        'drive_used_bytes': cached_colab.get('drive_used_bytes') if cached_colab.get('drive_used_bytes') is not None else live_info.get('drive_used_bytes'),
        'drive_free_bytes': cached_colab.get('drive_free_bytes') if cached_colab.get('drive_free_bytes') is not None else live_info.get('drive_free_bytes'),
        'persistent_session': c_status.get('persistent_session'),
        'profile': c_status.get('profile'),
        'compute_mode': c_status.get('compute_mode') or settings.get('compute_mode') or 'local',
        'checked_at': cached_colab.get('checked_at') or live_info.get('checked_at'),
        'error': cached_colab.get('error'),
    }

    ego_info = _probe_ego_local(ego_user_data_dir)
    default_profile, local_profiles = _probe_gflow_local_profiles(gflow_data_dir)
    cached_flow = dict(cache.get('flow')) if isinstance(cache.get('flow'), dict) else {}
    if ego_info.get('installed') and cached_flow.get('error') == '未检测到 gflow CLI':
        cached_flow['error'] = None
    reg_flow = next((e for e in load_registry()['extensions'] if e.get('id') == 'gflow'), {})
    flow_version = cached_flow.get('cli_version') or (reg_flow.get('pinned_version') if gflow_cli else None)

    cached_by_prof = {}
    for p in (cached_flow.get('profiles') or []):
        if isinstance(p, dict) and p.get('profile'):
            cached_by_prof[p['profile']] = p

    merged_profiles = []
    seen_profs = set()
    for lp in local_profiles:
        pname = lp['profile']
        seen_profs.add(pname)
        cp = cached_by_prof.get(pname, {})
        merged_profiles.append({
            **lp,
            'email': lp.get('email') or cp.get('email'),
            'credits': cp.get('credits'),
            'subscription_credits': cp.get('subscription_credits'),
            'service_tier': cp.get('service_tier'),
            'user_paygate_tier': cp.get('user_paygate_tier'),
            'authenticated': bool(cp.get('authenticated', lp.get('authenticated'))),
            'status': cp.get('status') or lp.get('status'),
        })
    for pname, cp in cached_by_prof.items():
        if pname not in seen_profs:
            merged_profiles.append(dict(cp))

    if refresh_mode in ('flow', 'all'):
        flow_error = None
        if not gflow_cli:
            if not ego_info.get('installed'):
                flow_error = '未检测到 ego lite 或 gflow CLI；请先点击「下载 ego」使用网页版，或按需安装 gflow CLI 查询积分。'
            cached_flow = {
                'cli_version': flow_version,
                'default_profile': default_profile or cached_flow.get('default_profile'),
                'total_credits': cached_flow.get('total_credits'),
                'profiles': merged_profiles,
                'checked_at': now_iso if ego_info.get('installed') else cached_flow.get('checked_at'),
                'error': flow_error,
            }
        else:
            def _fetch_gflow_version():
                try:
                    proc = subprocess.run(
                        [str(gflow_cli), '--version'],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        encoding='utf-8',
                        errors='replace',
                        timeout=8,
                        env=env,
                        creationflags=flags,
                    )
                    if proc.returncode == 0:
                        m = re.search(r'([0-9]+\.[0-9]+\.[0-9A-Za-z._-]*)', proc.stdout or '')
                        if m:
                            return m.group(1)
                except Exception:
                    pass
                return None

            def _fetch_gflow_credits():
                try:
                    proc = subprocess.run(
                        [str(gflow_cli), 'credits', 'list', '--json'],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        encoding='utf-8',
                        errors='replace',
                        timeout=70,
                        env=env,
                        creationflags=flags,
                    )
                    raw_out = (proc.stdout or '').strip()
                    err_out = (proc.stderr or '').strip()
                    if 'ProfileLockedError' in raw_out or 'ProfileLockedError' in err_out or 'lease' in err_out.lower():
                        return None, '当前浏览器 profile 正被其他 gflow 生图/视频任务占用，请稍后再刷新积分。'
                    if raw_out:
                        idx = raw_out.find('{')
                        candidate = raw_out[idx:] if idx >= 0 else raw_out
                        try:
                            parsed = json.loads(candidate)
                            if isinstance(parsed, dict) and isinstance(parsed.get('profiles'), list):
                                return parsed, None
                        except ValueError:
                            pass
                    return None, _clean_cli_output(err_out or raw_out) or f'gflow credits list 失败 (exit {proc.returncode})'
                except subprocess.TimeoutExpired:
                    return None, 'gflow 刷新积分超时（网络较慢或正拉起无头浏览器），请稍后重试。'
                except Exception as exc:
                    return None, str(exc)

            with ThreadPoolExecutor(max_workers=2) as pool:
                ver_fut = pool.submit(_fetch_gflow_version)
                cred_fut = pool.submit(_fetch_gflow_credits)
                ver_res = ver_fut.result()
                cred_res, flow_error = cred_fut.result()

            if ver_res:
                flow_version = ver_res
            if isinstance(cred_res, dict):
                local_by_prof = {lp['profile']: lp for lp in local_profiles}
                next_profiles = []
                total = cred_res.get('total_credits')
                calc_total = 0
                has_credit_num = False
                for item in cred_res.get('profiles', []):
                    if not isinstance(item, dict) or not item.get('profile'):
                        continue
                    pname = str(item['profile'])
                    lp = local_by_prof.get(pname, {})
                    credits_val = item.get('credits')
                    if isinstance(credits_val, (int, float)):
                        calc_total += credits_val
                        has_credit_num = True
                    if item.get('is_default'):
                        default_profile = pname
                    next_profiles.append({
                        'profile': pname,
                        'is_default': bool(item.get('is_default') or (default_profile == pname)),
                        'email': item.get('email') or lp.get('email'),
                        'authenticated': bool(item.get('authenticated')),
                        'cookies_present': bool(lp.get('cookies_present', item.get('authenticated'))),
                        'credits': credits_val,
                        'subscription_credits': item.get('subscription_credits'),
                        'service_tier': item.get('service_tier'),
                        'user_paygate_tier': item.get('user_paygate_tier'),
                        'status': item.get('status') or ('ok' if item.get('authenticated') else 'error'),
                    })
                merged_profiles = next_profiles or merged_profiles
                resolved_total = total if isinstance(total, (int, float)) else (calc_total if has_credit_num else None)
                if not merged_profiles and resolved_total == 0:
                    resolved_total = None
                cached_flow = {
                    'cli_version': flow_version,
                    'default_profile': default_profile,
                    'total_credits': resolved_total,
                    'profiles': merged_profiles,
                    'checked_at': now_iso,
                    'error': flow_error,
                }
            else:
                cached_flow = {
                    'cli_version': flow_version,
                    'default_profile': default_profile or cached_flow.get('default_profile'),
                    'total_credits': cached_flow.get('total_credits'),
                    'profiles': merged_profiles,
                    'checked_at': cached_flow.get('checked_at'),
                    'error': flow_error,
                }
        cache['flow'] = cached_flow

    cached_libtv = dict(cache.get('libtv')) if isinstance(cache.get('libtv'), dict) else {}
    libtv_cfg = _find_libtv_mcp_config(plug_root)
    libtv_oauth = _probe_libtv_oauth_local(oauth_tokens_path)
    libtv_plugin_installed = (plug_root / 'libtv-workbench' / 'plugin.json').is_file()

    if refresh_mode in ('libtv', 'all'):
        live_ltv = _probe_libtv_live(settings, oauth_tokens_path=oauth_tokens_path)
        libtv_oauth = _probe_libtv_oauth_local(oauth_tokens_path)
        cached_libtv = {
            'gateway_ready': live_ltv.get('gateway_ready'),
            'authenticated': bool(live_ltv.get('authenticated')),
            'nickname': live_ltv.get('nickname') or cached_libtv.get('nickname'),
            'member_name': live_ltv.get('member_name') or cached_libtv.get('member_name'),
            'member_effective': live_ltv.get('member_effective') if live_ltv.get('member_effective') is not None else cached_libtv.get('member_effective'),
            'service_version': live_ltv.get('service_version') or cached_libtv.get('service_version'),
            'execution_admission': live_ltv.get('execution_admission') or cached_libtv.get('execution_admission'),
            'checked_at': now_iso,
            'error': live_ltv.get('error'),
        }
        if live_ltv.get('expired'):
            libtv_oauth['expired'] = True
            libtv_oauth['authenticated'] = bool(libtv_oauth.get('has_refresh_token'))
        cache['libtv'] = cached_libtv

    libtv_account = {
        'configured': bool(libtv_cfg.get('configured')),
        'config_source': libtv_cfg.get('source'),
        'plugin_installed': libtv_plugin_installed,
        'mcp_url': LIBTV_MCP_URL,
        'login_url': LIBTV_WEB_URL,
        'gateway_ready': cached_libtv.get('gateway_ready'),
        'authenticated': bool(cached_libtv.get('authenticated') if refresh_mode in ('libtv', 'all') and cached_libtv.get('error') is None and not libtv_oauth.get('expired') else (libtv_oauth.get('authenticated') or (cached_libtv.get('authenticated') and not libtv_oauth.get('expired')))),
        'has_refresh_token': bool(libtv_oauth.get('has_refresh_token')),
        'expired': bool(libtv_oauth.get('expired')),
        'expires_in': libtv_oauth.get('expires_in'),
        'nickname': cached_libtv.get('nickname'),
        'member_name': cached_libtv.get('member_name'),
        'member_effective': cached_libtv.get('member_effective'),
        'service_version': cached_libtv.get('service_version'),
        'execution_admission': cached_libtv.get('execution_admission'),
        'checked_at': cached_libtv.get('checked_at'),
        'error': cached_libtv.get('error'),
    }

    if refresh_mode != 'none':
        _write_accounts_cache(eng, cache)

    total_credits = cached_flow.get('total_credits')
    if total_credits is None and merged_profiles:
        nums = [p['credits'] for p in merged_profiles if isinstance(p.get('credits'), (int, float))]
        if nums:
            total_credits = sum(nums)
    if not merged_profiles and total_credits == 0:
        total_credits = None

    flow_account = {
        'cli_installed': bool(gflow_cli),
        'cli_path': str(gflow_cli) if gflow_cli else None,
        'cli_version': flow_version,
        'default_profile': default_profile or cached_flow.get('default_profile'),
        'total_credits': total_credits,
        'profiles': merged_profiles,
        'ego_installed': bool(ego_info.get('installed')),
        'ego_cli_installed': bool(ego_info.get('cli_installed')),
        'ego_version': ego_info.get('version'),
        'ego_cli_path': ego_info.get('cli_path'),
        'ego_app_path': ego_info.get('app_path'),
        'ego_cookies_present': bool(ego_info.get('cookies_present')),
        'ego_download_url': ego_info.get('download_url') or EGO_DOWNLOAD_URL,
        'checked_at': cached_flow.get('checked_at'),
        'error': cached_flow.get('error'),
    }

    return {
        'colab': colab_account,
        'flow': flow_account,
        'libtv': libtv_account,
        '_cloud_status': c_status,
    }


def _probe_extension_runtime(
    entry,
    tools_root,
    engine_root,
    motion_app_dir=None,
    *,
    cloud_status=None,
    node_info=None,
    plug_root=None,
    flow_account=None,
    libtv_account=None,
    oauth_tokens_path=None,
):
    ext_id = entry['id']
    if ext_id == 'gflow':
        cli = _discover_cli_with_venv(runtime_paths.discover_gflow_cli, tools_root, 'gflow-cli', 'gflow')
        if isinstance(flow_account, dict):
            ego_installed = bool(flow_account.get('ego_installed'))
            ego_ver = flow_account.get('ego_version')
            ego_path = flow_account.get('ego_app_path') or flow_account.get('ego_cli_path')
        else:
            ego_info = _probe_ego_local()
            ego_installed = bool(ego_info.get('installed'))
            ego_ver = ego_info.get('version')
            ego_path = ego_info.get('app_path') or ego_info.get('cli_path')
        ver_suffix = f' {ego_ver}' if ego_ver else ''
        if ego_installed and cli is not None:
            detail = f'ego lite{ver_suffix} 网页版就绪 · 已配 gflow CLI 查积分'
        elif ego_installed:
            detail = f'ego lite{ver_suffix} 网页版就绪（可选装 gflow CLI 查积分）'
        elif cli is not None:
            detail = '已装 gflow CLI 查积分（建议下载 ego lite 跑网页版）'
        else:
            detail = '未安装 ego lite（点「下载 ego」装网页版，或按需装查积分 CLI）'
        return {
            'runtime_ready': bool(ego_installed or cli is not None),
            'ego_installed': ego_installed,
            'ego_version': ego_ver,
            'gflow_cli_installed': cli is not None,
            'runtime_path': str(ego_path) if ego_path else (str(cli) if cli else None),
            'runtime_detail': detail,
        }
    if ext_id == 'colab':
        cli = _discover_cli_with_venv(runtime_paths.discover_colab_cli, tools_root, 'google-colab-cli', 'colab')
        c_status = cloud_status if cloud_status is not None else cloud_runtime.probe_cloud_status(
            engine_dir=engine_root, tools_dir=tools_root, live=False,
        )
        detail = c_status['summary_line'] if cli is not None else '未安装（点「一键安装」自动配置）'
        return {
            'runtime_ready': cli is not None,
            'cloud_ready': bool(c_status.get('ready')),
            'runtime_path': str(cli) if cli else None,
            'runtime_detail': detail,
            'cloud_status': {
                'layer1_checks': (c_status.get('layer1') or {}).get('checks'),
                'manifest_present': (c_status.get('layer2') or {}).get('present'),
                'live': c_status.get('live'),
                'warnings': c_status.get('warnings'),
                'persistent_session': c_status.get('persistent_session'),
                'active_assignments': (c_status.get('live') or {}).get('active_assignments'),
            },
        }
    if ext_id == 'hyperframes':
        hf_entry = bootstrap_tools.CATALOG_BY_ID['hyperframes']
        present, found = bootstrap_tools.detect_component(hf_entry, tools_root, engine_root)
        node_bin, node_ver = node_info if node_info is not None else _node_version_info()
        browser = runtime_paths.discover_chromium_browser()
        ready = bool(present and node_bin and browser)
        missing = []
        if not present:
            missing.append('hyperframes npm 套件')
        if not node_bin:
            missing.append('Node.js (>=22.19)')
        if not browser:
            missing.append('Chrome/Edge')
        detail = f'Node {node_ver or "?"} · {found}' if ready else '缺少: ' + ' / '.join(missing)
        return {
            'runtime_ready': ready,
            'runtime_path': found,
            'runtime_detail': detail,
        }
    if ext_id == 'motion':
        app_dir = _discover_openmotion_dir(motion_app_dir, tools_root=tools_root)
        node_bin, node_ver = node_info if node_info is not None else _node_version_info()
        parsed = _parse_node_version_tuple(node_ver)
        node_ok = bool(node_bin and parsed and parsed >= (22, 18, 0))
        ready = bool(app_dir and node_ok)
        if ready:
            detail = f'OpenMotion: {app_dir} (Node {node_ver or "?"})'
        elif not node_ok:
            detail = '需要 Node.js (>=22.18)；安装 Node 后点「一键安装」自动拉取 OpenMotion'
        else:
            detail = '未安装（点「一键安装」自动下载 OpenMotion 并配置 MCP）'
        return {
            'runtime_ready': ready,
            'runtime_path': str(app_dir) if app_dir else None,
            'runtime_detail': detail,
        }
    if ext_id == 'libtv':
        acct = dict(libtv_account) if isinstance(libtv_account, dict) else {}
        cfg = (
            _find_libtv_mcp_config(plug_root)
            if plug_root is not None
            else {'configured': bool(acct.get('configured')), 'source': acct.get('config_source')}
        )
        oauth = _probe_libtv_oauth_local(oauth_tokens_path) if oauth_tokens_path is not None or not acct else {
            'authenticated': bool(acct.get('authenticated')),
            'expired': bool(acct.get('expired')),
        }
        configured = bool(cfg.get('configured') or acct.get('configured'))
        authed = bool((oauth.get('authenticated') or acct.get('authenticated')) and not (oauth.get('expired') or acct.get('expired')))
        ready = bool(configured and authed)
        if ready:
            parts = [p for p in (acct.get('nickname'), acct.get('member_name')) if p]
            detail = ' · '.join(parts) if parts else 'Remote MCP 已授权'
        elif configured and not authed and (oauth.get('has_refresh_token') or acct.get('has_refresh_token')):
            detail = '令牌已过期，点「刷新状态」自动续期或点「登录」弹出 MCP 授权页'
        elif configured:
            detail = 'MCP 已接入，点击「登录」直接弹出 MCP 授权页'
        else:
            detail = '未接入（点「一键安装」自动配置 Remote MCP）'
        return {
            'runtime_ready': ready,
            'configured': configured,
            'authenticated': authed,
            'config_source': cfg.get('source') or acct.get('config_source'),
            'runtime_path': LIBTV_MCP_URL if configured else None,
            'runtime_detail': detail,
        }
    if ext_id == 'modeling':
        ext_dir = (plug_root / entry['plugin_dir']) if plug_root is not None else None
        manifest_ok = bool(ext_dir is not None and (ext_dir / 'plugin.json').is_file())
        skill_ok = bool(ext_dir is not None and (ext_dir / 'skills' / 'modeling-workbench' / 'SKILL.md').is_file())
        scripts_ok = all(
            (api.RUNTIME / 'scripts' / fn).is_file()
            for fn in ('modeling.py', 'modeling_geometry.py', 'modeling_blender.py')
        )
        guide_ok = (api.RUNTIME / 'references' / 'character-modeling.md').is_file()
        numpy_ok = importlib.util.find_spec('numpy') is not None
        if not manifest_ok:
            return {
                'runtime_ready': False,
                'configured': False,
                'runtime_path': None,
                'runtime_detail': '未安装（点「下载安装」启用本地建模流程；Blender 交互装配另经官方 Blender Lab MCP 核验连接）',
            }
        missing = []
        if not skill_ok:
            missing.append('modeling-workbench 技能模板')
        if not scripts_ok:
            missing.append('modeling 校验脚本')
        if not guide_ok:
            missing.append('character-modeling 指南')
        if not numpy_ok:
            missing.append('NumPy')
        ready = not missing
        detail = (
            '本地建模校验与四边笼放样核心已就绪（Blender 场景装配需另核验官方 Blender Lab MCP 连接）'
            if ready else '已安装但缺少组件: ' + ' / '.join(missing) + '（请点「下载/更新」修复）'
        )
        return {
            'runtime_ready': ready,
            'configured': True,
            'runtime_path': str(api.RUNTIME / 'scripts' / 'modeling.py') if scripts_ok else None,
            'runtime_detail': detail,
        }
    return {'runtime_ready': False, 'runtime_path': None, 'runtime_detail': '未知运行态'}


def _run_uv_tool_install(package, env, tools_root=None, pinned_version=None):
    pkg_spec = package
    if pinned_version is not None:
        ver = str(pinned_version).strip()
        if not _SAFE_VERSION_RE.fullmatch(ver):
            raise ValueError(f'Invalid pinned_version for {package}: {pinned_version!r}')
        pkg_spec = f'{package}=={ver}'

    uv_bin = shutil.which('uv')
    if uv_bin:
        uv_args = [uv_bin, 'tool', 'install', '--force' if pinned_version else '--upgrade', pkg_spec]
        proc = subprocess.run(
            uv_args,
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=300,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout or '').strip()[-600:]
            raise RuntimeError(f'uv tool install {pkg_spec} failed (exit {proc.returncode}): {err_tail}')
        return {'status': 'installed', 'installed': True, 'detail': f'已按仓库锁定版本安装 {pkg_spec}'}

    base_tools = tools_root or bootstrap_tools.default_tools_dir()
    venv_dir = base_tools / 'venvs' / package
    py_rel = 'Scripts/python.exe' if os.name == 'nt' else 'bin/python'
    venv_py = venv_dir / py_rel
    if not venv_py.is_file():
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        mk = subprocess.run(
            [sys.executable, '-I', '-m', 'venv', str(venv_dir)],
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=120,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        if mk.returncode != 0:
            err_tail = (mk.stderr or mk.stdout or '').strip()[-600:]
            raise RuntimeError(f'Failed to create venv for {package}: {err_tail}')
    pip_args = [str(venv_py), '-I', '-m', 'pip', 'install']
    if not pinned_version:
        pip_args.append('--upgrade')
    pip_args.append(pkg_spec)
    pip_proc = subprocess.run(
        pip_args,
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=300,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if pip_proc.returncode != 0:
        err_tail = (pip_proc.stderr or pip_proc.stdout or '').strip()[-600:]
        raise RuntimeError(f'pip install {pkg_spec} failed (exit {pip_proc.returncode}): {err_tail}')
    return {'status': 'installed', 'installed': True, 'detail': f'已按仓库锁定版本安装 {pkg_spec} -> {venv_dir}'}


def _discover_character_workbench_mcp():
    """Locate standalone Character Workbench venv python when installed locally (keep venv path un-resolved)."""
    local_app = os.environ.get('LOCALAPPDATA', '').strip()
    if os.name == 'nt' and local_app:
        scripts_dir = Path(local_app) / 'CharacterWorkbench' / 'venv' / 'Scripts'
        py_exe = scripts_dir / 'python.exe'
        mcp_exe = scripts_dir / 'character-mcp.exe'
    else:
        bin_dir = Path.home() / '.character-workbench' / 'venv' / 'bin'
        py_exe = bin_dir / 'python'
        mcp_exe = bin_dir / 'character-mcp'
    if py_exe.is_file() and mcp_exe.is_file():
        return py_exe
    return None


def _write_modeling_mcp_config(stage_dir, python_path):
    cfg = {
        'mcpServers': {
            'character-engine': {
                'command': str(python_path),
                'args': ['-X', 'utf8', '-I', '-B', '-m', 'character_workbench.mcp_server'],
            }
        }
    }
    runtime_common.write_json_atomic(stage_dir / 'mcp_config.json', cfg)


def _write_motion_mcp_config(stage_dir, app_dir, engine_root):
    ffmpeg_status = bootstrap_tools._system_ffmpeg_status()
    settings = read_settings(engine_root)
    env_map = {'OPENMOTION_TELEMETRY': '0'}
    if 'ffmpeg' in ffmpeg_status:
        env_map['FFMPEG_PATH'] = ffmpeg_status['ffmpeg']
    if 'ffprobe' in ffmpeg_status:
        env_map['FFPROBE_PATH'] = ffmpeg_status['ffprobe']
    if settings.get('proxy'):
        env_map['HTTP_PROXY'] = settings['proxy']
        env_map['HTTPS_PROXY'] = settings['proxy']
        env_map['NO_PROXY'] = '127.0.0.1,localhost'
        env_map['NODE_USE_ENV_PROXY'] = '1'
    cfg = {
        'mcpServers': {
            'motion': {
                'command': 'node',
                'args': ['--experimental-strip-types', str((app_dir / 'mcp.ts').resolve())],
                'env': env_map,
            }
        }
    }
    runtime_common.write_json_atomic(stage_dir / 'mcp_config.json', cfg)


def install_extension(
    ext_id,
    plugins_dir=None,
    tools_dir=None,
    engine_dir=None,
    *,
    skip_runtime=False,
    hf_mirror=False,
    motion_app_dir=None,
):
    """Install one on-demand sub-plugin from extensions_registry.json and optionally its runtime."""
    entry = _extension_by_id(ext_id)
    print(f'[OpenEdit] 正在配置扩展 {entry["display_name"]}...', file=sys.stderr, flush=True)
    plug_root = _resolve_plugins_dir(plugins_dir)
    plug_root.mkdir(parents=True, exist_ok=True)
    target = _child_dir(plug_root, entry['plugin_dir'], 'plugin_dir')
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)

    src_template = (api.RUNTIME / entry['template_dir']).resolve()
    if not (src_template / 'plugin.json').is_file():
        raise FileNotFoundError(f'Missing extension template: {src_template}')
    if ext_id == 'modeling' and target.exists():
        existing_marker = _read_managed_marker(target)
        if not existing_marker or existing_marker.get('managed_by') != 'openedit-workbench' or existing_marker.get('id') != ext_id:
            raise ValueError(f'Refusing to overwrite unmanaged plugin directory: {target}')

    runtime_result = {'status': 'skipped' if skip_runtime else 'not_needed', 'installed': False}
    motion_dir = None
    modeling_mcp_python = None
    if ext_id == 'motion' and not skip_runtime:
        motion_dir = _discover_openmotion_dir(motion_app_dir, tools_root=tools_root)
        if motion_dir is None:
            motion_dir = _install_openmotion_app(
                entry['package'],
                entry.get('pinned_version'),
                tools_root,
                _env_with_settings(engine_root, hf_mirror=hf_mirror),
            )

    with tempfile.TemporaryDirectory(prefix=f'.stage-{ext_id}-', dir=plug_root) as tmp:
        stage = Path(tmp) / entry['plugin_dir']
        shutil.copytree(src_template, stage)
        if ext_id == 'motion' and motion_dir is not None:
            _write_motion_mcp_config(stage, motion_dir, engine_root)
            runtime_result = {'status': 'configured', 'installed': True, 'detail': f'OpenMotion 已安装并绑定 MCP: {motion_dir}'}
        elif ext_id == 'modeling' and not skip_runtime:
            modeling_mcp_python = _discover_character_workbench_mcp()
            if modeling_mcp_python is not None:
                _write_modeling_mcp_config(stage, modeling_mcp_python)
        elif ext_id == 'libtv':
            cfg_probe = _find_libtv_mcp_config(plug_root)
            if cfg_probe.get('global_configured') or cfg_probe.get('other_plugin_configured'):
                (stage / 'mcp_config.json').unlink(missing_ok=True)
                if not skip_runtime:
                    runtime_result = {
                        'status': 'configured',
                        'installed': True,
                        'reused_global_mcp': True,
                        'detail': '已复用现有 LibTV MCP 配置（避免重复加载），请确认完成 OAuth 登录。',
                    }
            elif not skip_runtime:
                runtime_result = {
                    'status': 'configured',
                    'installed': True,
                    'reused_global_mcp': False,
                    'detail': f'已写入 LibTV Remote MCP 配置（{LIBTV_MCP_URL}），请刷新 Antigravity 并完成登录。',
                }
        _write_managed_marker(stage, ext_id, entry['version'])
        _swap_staged_dir(stage, target)

    if not skip_runtime:
        installer = entry.get('runtime_installer')
        if installer == 'uv_tool':
            runtime_result = _run_uv_tool_install(
                entry['package'],
                _env_with_settings(engine_root, hf_mirror=hf_mirror),
                tools_root=tools_root,
                pinned_version=entry.get('pinned_version'),
            )
            try:
                component_update.record_managed_tool(
                    tools_root,
                    ext_id,
                    installer='uv_tool',
                    package=entry['package'],
                    version=entry.get('pinned_version'),
                )
            except OSError:
                pass
            if ext_id == 'colab':
                try:
                    rc_path = cloud_runtime.ensure_rclone_installed(tools_dir=tools_root, engine_dir=engine_root)
                    runtime_result['rclone_path'] = str(rc_path)
                except Exception as exc:
                    runtime_result['rclone_warning'] = str(exc)
        elif installer == 'bootstrap_only':
            boot = bootstrap_tools.run_bootstrap(
                tier='full',
                only=[entry['package']],
                tools_dir=tools_root,
                engine_dir=engine_root,
                hf_endpoint=_HF_MIRROR_URL if hf_mirror else None,
            )
            runtime_result = {
                'status': boot['status'],
                'installed': boot['status'] == 'passed',
                'summary': boot['summary'],
            }
        elif installer == 'bundled':
            if ext_id == 'modeling' and modeling_mcp_python is not None:
                runtime_result = {
                    'status': 'configured',
                    'installed': True,
                    'character_mcp_configured': True,
                    'character_mcp_python': str(modeling_mcp_python),
                    'detail': '已安装 3D 角色制作扩展并绑定本机独立角色引擎 MCP（character-engine）。',
                }
            else:
                runtime_result = {
                    'status': 'configured',
                    'installed': True,
                    'character_mcp_configured': False,
                    'detail': '已安装本地 3D 角色基础建模扩展（未检测到本机独立角色引擎，保留基础校验；Blender 交互装配另经官方 Blender Lab MCP 连接）。',
                }

    return {
        'status': 'installed',
        'id': ext_id,
        'plugin_dir': str(target),
        'version': entry['version'],
        'pinned_version': entry.get('pinned_version'),
        'runtime': runtime_result,
    }


def install_component(component_id, tools_dir=None, engine_dir=None, *, hf_mirror=False):
    """Install one optional offline AI/tooling component from bootstrap_tools.CATALOG."""
    _validate_token(component_id, 'component id')
    entry = bootstrap_tools.CATALOG_BY_ID.get(component_id)
    if entry is None or entry['tier'] == 'core':
        raise ValueError(f'Unknown or core-only optional component: {component_id}')
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)
    settings = read_settings(engine_root)
    endpoint = _HF_MIRROR_URL if (hf_mirror or settings.get('hf_mirror')) else (settings.get('hf_endpoint') or None)
    env_backup = os.environ.copy()
    try:
        if settings.get('proxy'):
            os.environ.setdefault('HTTPS_PROXY', settings['proxy'])
            os.environ.setdefault('HTTP_PROXY', settings['proxy'])
        report = bootstrap_tools.run_bootstrap(
            tier=entry['tier'],
            only=[*entry.get('auto_deps', ()), component_id],
            tools_dir=tools_root,
            engine_dir=engine_root,
            hf_endpoint=endpoint,
        )
    finally:
        os.environ.clear()
        os.environ.update(env_backup)
    return report


def recommend_setup(hardware, *, cloud_ready=False):
    """Recommend compute_mode + installation tier based on detected PC hardware and Colab readiness."""
    hw = hardware or {}
    nvidia = bool(hw.get('nvidia'))
    vram_gb = hw.get('vram_gb')
    apple_silicon = bool(hw.get('apple_silicon'))
    ram_gb = hw.get('ram_gb')
    disk_free_gb = hw.get('disk_free_gb')

    constrained = (
        (disk_free_gb is not None and disk_free_gb < 6.0)
        or (ram_gb is not None and ram_gb < 12.0)
    )
    if constrained:
        if cloud_ready:
            return {
                'hardware_class': 'constrained',
                'tier_id': 'cloud-gpu',
                'compute_mode': 'cloud_thin',
                'use_gpu': False,
                'cloud_ready': True,
                'title': '轻薄本云端 + 云端高显存档',
                'reason': '本机磁盘余量或内存偏紧且已配置 Colab，建议仅保留核心引擎，重型 AI 全交云端执行。',
            }
        return {
            'hardware_class': 'constrained',
            'tier_id': 'core',
            'compute_mode': 'local',
            'use_gpu': False,
            'cloud_ready': False,
            'title': '仅本机 + 基础档 (Core)',
            'reason': '本机磁盘余量不足 6 GB 或内存低于 12 GB，先保持轻量化核心剪辑环境最稳妥。',
        }

    high_gpu = (
        nvidia
        and vram_gb is not None
        and vram_gb >= 7.5
        and (disk_free_gb is None or disk_free_gb >= 20.0)
    )
    if high_gpu:
        if cloud_ready:
            return {
                'hardware_class': 'high_gpu',
                'tier_id': 'gpu-heavy',
                'compute_mode': 'hybrid',
                'use_gpu': True,
                'cloud_ready': True,
                'title': '双源混合 + 满血 GPU 档',
                'reason': f'检测到 {vram_gb:.1f} GB 显存 NVIDIA 独显且磁盘充裕，日常全走本机免费加速，24G+ 超重任务自动走云端。',
            }
        return {
            'hardware_class': 'high_gpu',
            'tier_id': 'gpu-heavy',
            'compute_mode': 'local',
            'use_gpu': True,
            'cloud_ready': False,
            'title': '仅本机 + 满血 GPU 档 (CUDA)',
            'reason': f'检测到 {vram_gb:.1f} GB 显存 NVIDIA 独显且磁盘充裕，可直接本机免费跑满精抠、配乐、时域深度等重型 AI。',
        }

    mid_gpu = (
        nvidia
        and (vram_gb is None or vram_gb >= 5.5)
        and (disk_free_gb is None or disk_free_gb >= 8.0)
    )
    capable_apple = (
        apple_silicon
        and (ram_gb is None or ram_gb >= 15.0)
        and (disk_free_gb is None or disk_free_gb >= 8.0)
    )
    if mid_gpu or capable_apple:
        hw_class = 'mid_gpu' if nvidia else 'apple_silicon'
        use_gpu = bool(nvidia)
        low_disk_for_heavy = (
            nvidia and vram_gb is not None and vram_gb >= 7.5
            and disk_free_gb is not None and disk_free_gb < 20.0
        )
        if low_disk_for_heavy:
            reason_prefix = f'虽为 {vram_gb:.1f} GB 独显但工具盘剩余 {disk_free_gb:.1f} GB (< 20 GB)，先装标准完全体（本机满血）或按需单选模型更稳妥；'
        elif nvidia:
            vram_txt = f'{vram_gb:.1f} GB 显存 NVIDIA 独显' if vram_gb is not None else 'NVIDIA 独显'
            reason_prefix = f'检测到 {vram_txt}，标准完全体全部安装本机可跑的满血模型（也支持下方只挑需要的单装）；'
        else:
            ram_txt = f'{ram_gb:.0f} GB 统一内存 ' if ram_gb is not None else ''
            reason_prefix = f'检测到 {ram_txt}Apple Silicon，标准完全体统一使用本机可跑的满血模型（也可下方按需单装）；'

        if cloud_ready:
            return {
                'hardware_class': hw_class,
                'tier_id': 'full',
                'compute_mode': 'hybrid',
                'use_gpu': use_gpu,
                'cloud_ready': True,
                'title': '双源混合 + 标准完全体',
                'reason': reason_prefix + '已接入 Colab，高显存精抠/超分可协同交给云端。',
            }
        return {
            'hardware_class': hw_class,
            'tier_id': 'full',
            'compute_mode': 'local',
            'use_gpu': use_gpu,
            'cloud_ready': False,
            'title': '仅本机 + 标准完全体',
            'reason': reason_prefix + '常用离线剪辑与包装能力均可直接在本机完成。',
        }

    if cloud_ready:
        return {
            'hardware_class': 'light_local',
            'tier_id': 'cloud-gpu',
            'compute_mode': 'cloud_thin',
            'use_gpu': False,
            'cloud_ready': True,
            'title': '轻薄本云端 + 云端高显存档',
            'reason': '本机无高显存独显且已配好 Colab，建议本机仅留核心引擎，AI 算力全部卸载到云端。',
        }
    return {
        'hardware_class': 'light_local',
        'tier_id': 'ai',
        'compute_mode': 'local',
        'use_gpu': False,
        'cloud_ready': False,
        'title': '仅本机 + 标准 AI 档',
        'reason': '当前为核显或入门显存配置，建议安装标准 AI 档或按需单装 Whisper / 降噪 / 分轨等满血模型（无需独显的部分均可流畅跑）。',
    }


def _optional_extra_requirements(extras):
    """Extract pip requirement specs for given extras from installed package metadata."""
    try:
        raw_reqs = importlib.metadata.requires('openedit-engine') or []
    except importlib.metadata.PackageNotFoundError:
        return []
    wanted = set(extras)
    collected = []
    seen = set()
    for req in raw_reqs:
        if ';' not in req:
            continue
        pkg_part, marker_part = req.split(';', 1)
        match = re.search(r'\bextra\s*==\s*["\']([^"\']+)["\']', marker_part)
        if not match or match.group(1) not in wanted:
            continue
        cleaned_marker = re.sub(
            r'\s*\band\s*\bextra\s*==\s*["\'][^"\']+["\']|\bextra\s*==\s*["\'][^"\']+["\']\s*(?:and\b)?',
            '',
            marker_part,
        ).strip()
        if not cleaned_marker or re.fullmatch(r'[()\s]+', cleaned_marker):
            cleaned_marker = ''
        spec = f'{pkg_part.strip()}; {cleaned_marker}' if cleaned_marker else pkg_part.strip()
        if spec and spec not in seen:
            seen.add(spec)
            collected.append(spec)
    return collected


def install_tier(
    tier,
    tools_dir=None,
    engine_dir=None,
    *,
    plugins_dir=None,
    hf_mirror=False,
    gpu=None,
    skip_pip=False,
):
    """One-step tiered installation matching README: Python extras + bootstrap_tools tier or cloud-gpu mode."""
    valid_tiers = (*bootstrap_tools.TIERS, 'cloud-gpu')
    if tier not in valid_tiers:
        raise ValueError(f'Unknown tier: {tier}; choose from {", ".join(valid_tiers)}')
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)
    settings = read_settings(engine_root)
    endpoint = _HF_MIRROR_URL if (hf_mirror or settings.get('hf_mirror')) else (settings.get('hf_endpoint') or None)

    if tier == 'cloud-gpu':
        boot_core = bootstrap_tools.run_bootstrap(
            tier='core',
            tools_dir=tools_root,
            engine_dir=engine_root,
            hf_endpoint=endpoint,
        )
        colab_probe = _probe_extension_runtime(_extension_by_id('colab'), tools_root, engine_root)
        ext_res = None
        if not colab_probe.get('runtime_ready'):
            ext_res = install_extension(
                'colab',
                plugins_dir=plugins_dir,
                tools_dir=tools_root,
                engine_dir=engine_root,
                skip_runtime=skip_pip,
                hf_mirror=hf_mirror,
            )
        updated_settings = save_settings(engine_root, compute_mode='cloud_thin')
        cloud_status = cloud_runtime.probe_cloud_status(
            engine_dir=engine_root, tools_dir=tools_root, live=False, settings=updated_settings,
        )
        drive_path = ((cloud_status.get('layer1') or {}).get('drive_workspace') or {}).get('path')
        manifest_res = None
        if drive_path and not (cloud_status.get('layer2') or {}).get('present'):
            try:
                manifest_res = cloud_runtime.init_manifest(
                    drive_dir=drive_path, engine_dir=engine_root, tools_dir=tools_root, live=False,
                )
            except Exception as exc:
                manifest_res = {'status': 'skipped', 'reason': str(exc)}
        return {
            'status': 'passed' if cloud_status.get('ready') else 'incomplete',
            'tier': 'cloud-gpu',
            'compute_mode': updated_settings['compute_mode'],
            'core_bootstrap': boot_core,
            'colab_extension': ext_res or {'status': 'already_ready'},
            'manifest': manifest_res,
            'cloud': cloud_status,
        }

    use_gpu = (
        (bool(software_detection.detect_gpu().get('nvidia')) if gpu is None else bool(gpu))
        if tier != 'core' else False
    )
    pip_result = {'status': 'skipped'}
    if tier != 'core' and not skip_pip:
        missing_mods = [m for m in _OPTIONAL_AI_MODULES if importlib.util.find_spec(m) is None]
        if missing_mods:
            mode_label = 'CUDA 加速' if use_gpu else '标准版'
            print(f'[OpenEdit] 正在安装 Python AI 依赖（{mode_label}）...', file=sys.stderr, flush=True)
            repo_root = Path(__file__).resolve().parents[4]
            extras = ('all', 'gpu') if use_gpu else ('all',)
            if (repo_root / 'pyproject.toml').is_file():
                pip_targets = ['.[all,gpu]' if use_gpu else '.[all]']
                cwd = str(repo_root)
            else:
                extra_reqs = _optional_extra_requirements(extras)
                if extra_reqs:
                    pip_targets = extra_reqs
                else:
                    extras_tag = 'all,gpu' if use_gpu else 'all'
                    pip_targets = [f'openedit-engine[{extras_tag}] @ {WORKBENCH_ARCHIVE_URL_TEMPLATE.format(repo=WORKBENCH_REPO, ref="main")}']
                cwd = None
            env = _env_with_settings(engine_root, hf_mirror=hf_mirror)
            proc = subprocess.run(
                [sys.executable, '-I', '-m', 'pip', 'install', *pip_targets],
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=600,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            )
            if proc.returncode != 0:
                err_tail = (proc.stderr or proc.stdout or '').strip()[-600:]
                raise RuntimeError(f'pip install {" ".join(pip_targets)} failed (exit {proc.returncode}): {err_tail}')
            pip_result = {'status': 'installed', 'installed_missing': missing_mods, 'gpu': use_gpu}
        else:
            pip_result = {'status': 'already_installed', 'gpu': use_gpu}

    env_backup = os.environ.copy()
    try:
        if settings.get('proxy'):
            os.environ.setdefault('HTTPS_PROXY', settings['proxy'])
            os.environ.setdefault('HTTP_PROXY', settings['proxy'])
        boot = bootstrap_tools.run_bootstrap(
            tier=tier,
            tools_dir=tools_root,
            engine_dir=engine_root,
            hf_endpoint=endpoint,
        )
    finally:
        os.environ.clear()
        os.environ.update(env_backup)

    return {
        'status': boot['status'],
        'tier': tier,
        'gpu': use_gpu,
        'pip': pip_result,
        'bootstrap': boot,
    }


def _is_editable_repo_checkout():
    repo_root = Path(__file__).resolve().parents[4]
    return (repo_root / 'pyproject.toml').is_file() and (repo_root / '.git').exists()


def _clear_release_cache():
    try:
        workbench_release.status_path().unlink(missing_ok=True)
    except OSError:
        pass


def _extract_stable_release_version(full_ref, *, repo=WORKBENCH_REPO):
    if str(repo or '').strip().lower() != WORKBENCH_REPO.lower():
        return None
    if not isinstance(full_ref, str) or not full_ref.startswith('refs/tags/'):
        return None
    tag = full_ref.removeprefix('refs/tags/').strip()
    parsed = software_detection.parse_semver(tag)
    if not parsed or not parsed[3]:
        return None
    return tag.lstrip('vV')


def _is_official_release_direct_url(version_str):
    """Verify pip PEP 610 direct_url.json points to the exact official GitHub release tag archive."""
    from importlib.metadata import PackageNotFoundError, distribution
    from urllib.parse import urlparse

    ver = str(version_str or '').strip().lstrip('vV')
    if not ver:
        return False
    try:
        raw = distribution('openedit-engine').read_text('direct_url.json')
    except (PackageNotFoundError, OSError):
        return False
    if not raw:
        return False
    try:
        data = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(data, dict):
        return False
    url = str(data.get('url') or '').strip()
    if not url:
        return False
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.params or parsed.query or parsed.fragment or parsed.username or parsed.password:
        return False
    host = (parsed.hostname or '').lower()
    if parsed.port is not None:
        return False
    repo_low = WORKBENCH_REPO.lower()
    path_low = parsed.path.lower()
    tag_low = f'v{ver}'.lower()
    return (
        (host == 'github.com' and path_low == f'/{repo_low}/archive/refs/tags/{tag_low}.zip')
        or (host == 'codeload.github.com' and path_low == f'/{repo_low}/zip/refs/tags/{tag_low}')
    )


def _maybe_launch_linked_component_update(
    *,
    plugins_dir,
    tools_dir,
    engine_dir,
    prev_marker,
    prev_version,
    cli_args,
):
    """Trigger detached linked component update only on explicit release upgrade or verified legacy 1.7.1 -> 1.7.2 migration."""
    explicit_target = os.environ.get(component_update.LINKED_UPDATE_ENV, '').strip()
    cur_parsed = software_detection.parse_semver(__version__)
    if not cur_parsed or not cur_parsed[3]:
        return None

    # Only _install_core_plugin_fresh invokes install-core-plugin with --engine-dir and without --python/--skill-source/--state-dir.
    fresh_cli_shape = bool(
        getattr(cli_args, 'engine_dir', None)
        and getattr(cli_args, 'python', None) is None
        and getattr(cli_args, 'skill_source', None) is None
        and getattr(cli_args, 'state_dir', None) is None
    )
    if not fresh_cli_shape:
        return None

    trigger = None
    if explicit_target:
        if explicit_target.lower() == 'disabled':
            return None
        exp_parsed = software_detection.parse_semver(explicit_target)
        if exp_parsed and exp_parsed[3] and explicit_target.lstrip('vV') == __version__:
            trigger = 'linked_release'
    else:
        # Legacy 1.7.1 -> 1.7.2 transition: strictly require matching 1.7.1 managed core marker and official v1.7.2 direct_url.json.
        marker_ver = str(prev_marker.get('version') or '').strip() if isinstance(prev_marker, dict) else ''
        old_managed = bool(
            isinstance(prev_marker, dict)
            and prev_marker.get('managed_by') == 'openedit-workbench'
            and prev_marker.get('id') == 'core'
            and prev_version == '1.7.1'
            and marker_ver == prev_version
        )
        if (
            __version__ == '1.7.2'
            and old_managed
            and not _is_editable_repo_checkout()
            and _is_official_release_direct_url(__version__)
        ):
            trigger = 'legacy_migration'

    if not trigger:
        return None

    try:
        return component_update.launch_background_update(
            plugins_dir=_resolve_plugins_dir(plugins_dir),
            tools_dir=_resolve_tools_dir(tools_dir),
            engine_dir=_resolve_engine_dir(engine_dir),
            target_version=__version__,
            from_version=prev_version,
            trigger=trigger,
        )
    except Exception as exc:
        return {
            'schema_version': 1,
            'workbench_version': __version__,
            'from_version': prev_version,
            'trigger': trigger,
            'status': 'failed',
            'message': f'核心插件已刷新，但未能启动组件联动更新：{component_update._classify_error(exc)}',
            'summary': {'updated': 0, 'skipped': 0, 'failed': 0, 'rolled_back': 0, 'rollback_failed': 0, 'review': 0},
            'items': [],
        }


def _install_core_plugin_fresh(plugins_dir, tools_dir, engine_root, env, *, linked_update_version=None):
    cmd = [
        sys.executable,
        '-I',
        '-m',
        'openedit_engine',
        'extensions',
        'install-core-plugin',
        '--engine-dir',
        str(engine_root),
    ]
    if plugins_dir is not None:
        cmd.extend(['--plugins-dir', str(_resolve_plugins_dir(plugins_dir))])
    if tools_dir is not None:
        cmd.extend(['--tools-dir', str(_resolve_tools_dir(tools_dir))])
    child_env = dict(env) if env is not None else os.environ.copy()
    child_env[component_update.LINKED_UPDATE_ENV] = str(linked_update_version or 'disabled')
    proc = subprocess.run(
        cmd,
        env=child_env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=60,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if proc.returncode == 0:
        try:
            parsed = json.loads((proc.stdout or '').strip())
            if isinstance(parsed, dict) and parsed.get('status') == 'installed':
                return parsed
        except ValueError:
            pass
    return install_core_plugin(
        plugins_dir=plugins_dir,
        python_exe=sys.executable,
        tools_dir=tools_dir,
        engine_dir=engine_root,
    )


def _try_update_editable_git_checkout(repo_root, repo, ref_text, env):
    git_bin = shutil.which('git')
    if not git_bin:
        raise RuntimeError('更新本地源码安装需要 Git，请安装 Git 后重试。')
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

    def _run_git(*args, timeout=60):
        proc = subprocess.run(
            [git_bin, '-C', str(repo_root), *args],
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
            creationflags=flags,
        )
        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout or '').strip()[-600:]
            raise RuntimeError(f'git {" ".join(args)} failed (exit {proc.returncode}): {err_tail}')
        return proc.stdout.strip()

    def _is_dirty():
        return _run_git('status', '--porcelain', '--untracked-files=all', timeout=30)

    dirty = {
        'mode': 'synced_dev',
        'reason': 'dirty_worktree',
        'message': f'本地源码目录 ({repo_root}) 有未提交改动，已同步本地插件配置。',
    }
    if _is_dirty():
        return dirty

    remote_url = f'https://github.com/{repo}.git'
    # Keep the selected revision independent of other fetches in this repository.
    fetched_ref = f'refs/openedit/update/{secrets.token_hex(8)}'
    try:
        _run_git('fetch', '--no-tags', '--no-write-fetch-head', remote_url, f'{ref_text}:{fetched_ref}', timeout=180)
        target = _run_git('rev-parse', f'{fetched_ref}^{{commit}}', timeout=30)
    finally:
        _run_git('update-ref', '-d', fetched_ref, timeout=30)

    if int(_run_git('rev-list', '--count', f'{target}..HEAD', timeout=30)) > 0:
        return {
            'mode': 'synced_dev',
            'reason': 'local_commits_ahead',
            'message': f'检测到本地源码目录 ({repo_root}) 有未推送提交，已仅同步本地插件配置。',
        }

    if _is_dirty():
        return dirty
    _run_git('merge', '--ff-only', '--no-overwrite-ignore', '--no-autostash', target)
    if _run_git('rev-parse', 'HEAD', timeout=30) != target:
        raise RuntimeError('更新期间本地 HEAD 已改变，请核对当前提交后重试。')

    pip_proc = subprocess.run(
        [sys.executable, '-I', '-m', 'pip', 'install', '--no-deps', '--no-build-isolation', '-e', str(repo_root)],
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=180,
        check=False,
        creationflags=flags,
    )
    if pip_proc.returncode != 0:
        pip_proc = subprocess.run(
            [sys.executable, '-I', '-m', 'pip', 'install', '--no-deps', '-e', str(repo_root)],
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=180,
            check=False,
            creationflags=flags,
        )
    if pip_proc.returncode != 0:
        err_tail = (pip_proc.stderr or pip_proc.stdout or '').strip()[-600:]
        raise RuntimeError(f'pip install -e {repo_root} failed (exit {pip_proc.returncode}): {err_tail}')
    return {'mode': 'updated', 'source': f'{remote_url}#{ref_text}'}


def update_workbench(
    plugins_dir=None,
    tools_dir=None,
    engine_dir=None,
    *,
    ref='main',
    repo=WORKBENCH_REPO,
    skip_pip=False,
):
    """Update openedit-engine from the anchored GitHub repository and refresh the core Antigravity plugin."""
    ref_text = str(ref or 'main').strip()
    if not _SAFE_REF_RE.fullmatch(ref_text) or any(
        not part or part.startswith(('.', '-')) or part.endswith(('.', '.lock')) or '..' in part
        for part in ref_text.split('/')
    ):
        raise ValueError(f'Invalid git ref: {ref!r}')
    if ref_text.startswith(('refs/heads/', 'refs/tags/')):
        full_ref = ref_text
    elif ref_text.startswith('refs/'):
        raise ValueError(f'Expected a branch or tag ref: {ref!r}')
    elif software_detection.parse_semver(ref_text):
        full_ref = f'refs/tags/{ref_text}'
    else:
        full_ref = f'refs/heads/{ref_text}'
    engine_root = _resolve_engine_dir(engine_dir)
    env = _env_with_settings(engine_root)

    if skip_pip:
        return {
            'status': 'synced_dev',
            'source': 'local_runtime',
            'message': '已使用当前引擎重新同步工作台插件。',
            'plugin': install_core_plugin(
                plugins_dir=plugins_dir,
                python_exe=sys.executable,
                tools_dir=tools_dir,
                engine_dir=engine_root,
            ),
        }

    if _is_editable_repo_checkout():
        repo_root = Path(__file__).resolve().parents[4]
        git_outcome = _try_update_editable_git_checkout(repo_root, repo, full_ref, env)
        if git_outcome['mode'] == 'synced_dev':
            plugin_res = install_core_plugin(
                plugins_dir=plugins_dir,
                python_exe=sys.executable,
                tools_dir=tools_dir,
                engine_dir=engine_root,
            )
            return {
                'status': 'synced_dev',
                'source': 'local_editable',
                'reason': git_outcome['reason'],
                'repo': repo,
                'ref': ref_text,
                'message': git_outcome['message'],
                'plugin': plugin_res,
            }
        _clear_release_cache()
        linked_target = _extract_stable_release_version(full_ref, repo=repo)
        plugin_res = _install_core_plugin_fresh(
            plugins_dir, tools_dir, engine_root, env, linked_update_version=linked_target,
        )
        comp_upd = plugin_res.get('component_update') if isinstance(plugin_res, dict) else None
        msg = f'已从仓库 {repo} ({ref_text}) 更新代码并刷新插件，请重启 Antigravity 生效。'
        if isinstance(comp_upd, dict):
            msg = f'已从仓库 {repo} ({ref_text}) 更新核心并启动已装组件联动同步（模型仅核对哈希），请刷新查看结果或重启生效。'
        out = {
            'status': 'updated',
            'source': git_outcome['source'],
            'repo': repo,
            'ref': ref_text,
            'message': msg,
            'plugin': plugin_res,
        }
        if isinstance(comp_upd, dict):
            out['component_update'] = comp_upd
        return out

    archive_url = f'https://github.com/{repo}/archive/{full_ref}.zip'
    proc = subprocess.run(
        [sys.executable, '-I', '-m', 'pip', 'install', '--upgrade', '--force-reinstall', '--no-deps', archive_url],
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=600,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or '').strip()[-600:]
        raise RuntimeError(f'pip install --upgrade {archive_url} failed (exit {proc.returncode}): {err_tail}')
    _clear_release_cache()
    linked_target = _extract_stable_release_version(full_ref, repo=repo)
    plugin_res = _install_core_plugin_fresh(
        plugins_dir, tools_dir, engine_root, env, linked_update_version=linked_target,
    )
    comp_upd = plugin_res.get('component_update') if isinstance(plugin_res, dict) else None
    msg = f'已从仓库 {repo} ({ref_text}) 更新工作台并刷新插件，请刷新或重启 Antigravity 生效。'
    if isinstance(comp_upd, dict):
        msg = f'已从仓库 {repo} ({ref_text}) 更新核心并启动已装组件联动同步（模型仅核对哈希），可在面板查看逐项结果。'
    out = {
        'status': 'updated',
        'source': archive_url,
        'repo': repo,
        'ref': ref_text,
        'message': msg,
        'plugin': plugin_res,
    }
    if isinstance(comp_upd, dict):
        out['component_update'] = comp_upd
    return out


def uninstall_extension(ext_id, plugins_dir=None):
    """Remove a managed extension plugin directory after verifying its marker."""
    entry = _extension_by_id(ext_id)
    plug_root = _resolve_plugins_dir(plugins_dir)
    target = _child_dir(plug_root, entry['plugin_dir'], 'plugin_dir')
    if not target.exists():
        return {'status': 'absent', 'id': ext_id, 'plugin_dir': str(target)}
    marker = _read_managed_marker(target)
    if not marker or marker.get('managed_by') != 'openedit-workbench' or marker.get('id') != ext_id:
        raise ValueError(f'Refusing to remove unmanaged plugin directory: {target}')
    shutil.rmtree(target)
    return {'status': 'uninstalled', 'id': ext_id, 'plugin_dir': str(target)}


def _rmtree_force(path):
    def _clear_ro(func, p, _exc_info=None):
        try:
            os.chmod(p, stat.S_IWRITE)
        except OSError:
            pass
        func(p)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_clear_ro)
    else:
        shutil.rmtree(path, onerror=_clear_ro)


def _dir_size_bytes(path):
    if path.is_file():
        return path.stat().st_size
    total = 0
    for item in path.rglob('*'):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                pass
    return total


def purge_local_ai(
    *,
    tools_dir=None,
    engine_dir=None,
    include_full=False,
    prune_old_core=True,
    dry_run=False,
):
    """Remove local heavy AI packs, models, venvs, and superseded core binaries while preserving active Core."""
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)

    targets = []
    heavy_names = ['rife-ncnn-vulkan', 'models', 'vendors', 'venvs', 'deepfilternet']
    if include_full:
        heavy_names.extend(['hyperframes', 'blender-skills'])
    for name in heavy_names:
        cand = tools_root / name
        if cand.exists():
            targets.append((f'tools:{name}', cand))

    kept_core = []
    if prune_old_core and tools_root.is_dir():
        detected = {}
        try:
            detected = software_detection.detect_all()
        except Exception:
            detected = {}
        tools_resolved = tools_root.resolve()
        for app_id in ('filmcraft', 'effectcraft'):
            cands = sorted(
                (p for p in tools_root.iterdir() if p.is_dir() and p.name.startswith(f'{app_id}-')),
                key=lambda p: tuple(int(x) for x in re.findall(r'\d+', p.name)) or (0,),
            )
            if not cands:
                continue
            keep_dir = None
            exe_raw = ((detected.get(app_id) or {}).get('path')) if isinstance(detected, dict) else None
            if exe_raw:
                try:
                    exe_resolved = Path(exe_raw).resolve()
                    if exe_resolved.is_relative_to(tools_resolved):
                        rel_top = exe_resolved.relative_to(tools_resolved).parts[0]
                        cand_active = tools_root / rel_top
                        if cand_active in cands:
                            keep_dir = cand_active
                except Exception:
                    pass
            if keep_dir is None:
                keep_dir = cands[-1]
            kept_core.append({'app': app_id, 'dir': keep_dir.name, 'path': str(keep_dir)})
            for p in cands:
                if p != keep_dir:
                    targets.append((f'old_core:{p.name}', p))

    opt_dir = engine_root / 'optional'
    if include_full and opt_dir.is_dir():
        for p in sorted(opt_dir.iterdir()):
            if p.is_dir() and p.name.startswith('pyscenedetect'):
                targets.append((f'optional:{p.name}', p))

    removed = []
    total_bytes = 0
    for kind, path in targets:
        sz = _dir_size_bytes(path)
        total_bytes += sz
        if not dry_run:
            if path.is_dir():
                _rmtree_force(path)
            elif path.exists():
                os.chmod(path, stat.S_IWRITE)
                path.unlink()
        removed.append({'kind': kind, 'path': str(path), 'bytes': sz})

    return {
        'status': 'dry_run' if dry_run else 'cleaned',
        'tools_dir': str(tools_root),
        'engine_dir': str(engine_root),
        'removed': removed,
        'freed_bytes': total_bytes,
        'kept_core': kept_core,
    }


def list_state(
    plugins_dir=None,
    tools_dir=None,
    engine_dir=None,
    *,
    include_release=True,
    motion_app_dir=None,
    live_cloud=False,
    live_accounts='none',
    gflow_data_dir=None,
    ego_user_data_dir=None,
):
    """Return full status of core workbench, on-demand extensions, AI packs, cloud mode, accounts, and settings."""
    plug_root = _resolve_plugins_dir(plugins_dir)
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)
    settings = read_settings(engine_root)

    if live_cloud:
        cloud_status = cloud_runtime.probe_cloud_status(
            engine_dir=engine_root,
            tools_dir=tools_root,
            live=True,
            settings=settings,
        )
        backend_report = api.backends()
        node_info = _node_version_info()
        hardware_info = software_detection.detect_hardware(tools_dir=tools_root)
    else:
        with ThreadPoolExecutor(max_workers=4) as pool:
            cloud_fut = pool.submit(
                cloud_runtime.probe_cloud_status,
                engine_dir=engine_root,
                tools_dir=tools_root,
                live=False,
                settings=settings,
            )
            backends_fut = pool.submit(api.backends)
            node_fut = pool.submit(_node_version_info)
            hw_fut = pool.submit(software_detection.detect_hardware, tools_dir=tools_root)
            cloud_status = cloud_fut.result()
            backend_report = backends_fut.result()
            node_info = node_fut.result()
            hardware_info = hw_fut.result()

    core_dir = plug_root / CORE_PLUGIN_DIR
    core_manifest = core_dir / 'plugin.json'
    core_plugin_version = _read_core_plugin_version(core_manifest)
    core_marker = _read_managed_marker(core_dir) if core_dir.is_dir() else None
    backends_summary = []
    for item in backend_report['backends']:
        avail = item.get('availability') if isinstance(item.get('availability'), dict) else item
        backends_summary.append({
            'id': item['id'],
            'name': item.get('name') or item['id'],
            'installed': bool(avail.get('installed')),
            'version': avail.get('version'),
            'path': avail.get('path'),
            'warning': avail.get('warning'),
            'reason': avail.get('reason'),
        })
    backend_map = {item['id']: item for item in backends_summary}
    core_ready = all(backend_map[k]['installed'] for k in ('filmcraft', 'effectcraft', 'ffmpeg') if k in backend_map)
    if include_release:
        release_info = workbench_release.status()
        if not workbench_release.fresh(release_info):
            workbench_release.launch()
            release_info = workbench_release.status()
    else:
        release_info = {'status': 'skipped'}

    accounts_bundle = probe_accounts(
        engine_dir=engine_root,
        tools_dir=tools_root,
        refresh=live_accounts,
        cloud_status=cloud_status,
        gflow_data_dir=gflow_data_dir,
        ego_user_data_dir=ego_user_data_dir,
        plugins_dir=plug_root,
    )
    cloud_status = accounts_bundle.pop('_cloud_status', cloud_status)

    extensions_out = []
    for entry in load_registry()['extensions']:
        ext_dir = plug_root / entry['plugin_dir']
        ext_manifest_path = ext_dir / 'plugin.json'
        ext_installed = ext_manifest_path.is_file()
        installed_version = None
        if ext_installed:
            try:
                installed_version = json.loads(ext_manifest_path.read_text(encoding='utf-8')).get('version')
            except (OSError, ValueError):
                installed_version = None
        marker = _read_managed_marker(ext_dir) if ext_dir.is_dir() else None
        probe = _probe_extension_runtime(
            entry,
            tools_root,
            engine_root,
            motion_app_dir=motion_app_dir,
            cloud_status=cloud_status if entry['id'] == 'colab' else None,
            node_info=node_info,
            plug_root=plug_root if entry['id'] in ('libtv', 'modeling') else None,
            flow_account=accounts_bundle.get('flow') if entry['id'] == 'gflow' else None,
            libtv_account=accounts_bundle.get('libtv') if entry['id'] == 'libtv' else None,
        )
        extensions_out.append({
            'id': entry['id'],
            'plugin_dir': entry['plugin_dir'],
            'display_name': entry['display_name'],
            'category': entry['category'],
            'version': entry['version'],
            'pinned_version': entry.get('pinned_version'),
            'description': entry['description'],
            'platforms': entry['platforms'],
            'estimated_mb': entry['estimated_mb'],
            'auth_hint': entry['auth_hint'],
            'docs_url': entry['docs_url'],
            'login_url': entry.get('login_url'),
            'download_url': entry.get('download_url'),
            'installed': ext_installed,
            'managed': bool(marker and marker.get('managed_by') == 'openedit-workbench'),
            'installed_version': installed_version,
            'update_available': bool(ext_installed and installed_version and installed_version != entry['version']),
            'supported_on_current_platform': sys.platform in entry['platforms'],
            'ready': bool(probe['runtime_ready']) if entry['id'] == 'modeling' else bool(ext_installed or probe['runtime_ready']),
            **probe,
        })

    detect_cache = {}
    for entry in bootstrap_tools.CATALOG:
        present, found_path = bootstrap_tools.detect_component(entry, tools_root, engine_root)
        if not present and entry['id'] in backend_map and backend_map[entry['id']]['installed']:
            present = True
            found_path = backend_map[entry['id']].get('path')
        detect_cache[entry['id']] = (present, found_path)

    tiers_out = []
    l1_checks = (cloud_status.get('layer1') or {}).get('checks') or {}
    cloud_ready = bool(cloud_status.get('ready'))
    compute_mode = settings.get('compute_mode') or 'local'
    recommendation = recommend_setup(hardware_info, cloud_ready=cloud_ready)
    for spec in TIER_SPECS:
        is_recommended = spec['id'] == recommendation['tier_id']
        if spec['id'] == 'cloud-gpu':
            cloud_checks = {
                'core': core_ready,
                'colab_cli': bool(l1_checks.get('colab_cli')),
                'colab_auth': bool(l1_checks.get('colab_auth')),
                'rclone_cli': bool(l1_checks.get('rclone_cli')),
                'rclone_remote': bool(l1_checks.get('rclone_remote')),
            }
            missing = [k for k, ok in cloud_checks.items() if not ok]
            installed_cnt = len(cloud_checks) - len(missing)
            is_ready = len(missing) == 0
            tiers_out.append({
                'id': spec['id'],
                'display_name': spec['display_name'],
                'approx_size': spec['approx_size'],
                'description': spec['description'],
                'kind': 'cloud',
                'total_count': len(cloud_checks),
                'installed_count': installed_cnt,
                'ready': is_ready,
                'active': compute_mode == 'cloud_thin',
                'recommended': is_recommended,
                'cloud_covered': is_ready,
                'effective_mode': 'cloud' if is_ready else 'missing',
                'status_label': '当前云端档' if (is_ready and compute_mode == 'cloud_thin') else ('云端就绪' if is_ready else f'{installed_cnt}/{len(cloud_checks)}'),
                'missing_ids': missing,
                'profile': cloud_status.get('profile'),
            })
            continue

        t_entries = bootstrap_tools.select_components(tier=spec['id'])
        missing = [e['id'] for e in t_entries if not detect_cache[e['id']][0]]
        installed_cnt = len(t_entries) - len(missing)
        local_ready = len(missing) == 0
        cloud_covered = bool(spec['id'] != 'core' and cloud_ready and compute_mode in ('cloud_thin', 'hybrid'))
        if local_ready and cloud_covered and compute_mode == 'hybrid':
            eff_mode = 'both'
            status_label = '双源就绪'
        elif compute_mode == 'cloud_thin' and cloud_covered:
            eff_mode = 'cloud'
            status_label = '云端接管 (免本机)'
        elif local_ready:
            eff_mode = 'local'
            status_label = '已装齐'
        elif cloud_covered:
            eff_mode = 'cloud'
            status_label = '云端已接管'
        else:
            eff_mode = 'missing'
            status_label = f'{installed_cnt}/{len(t_entries)}'
        tiers_out.append({
            'id': spec['id'],
            'display_name': spec['display_name'],
            'approx_size': spec['approx_size'],
            'description': spec['description'],
            'kind': 'local',
            'total_count': len(t_entries),
            'installed_count': installed_cnt,
            'ready': local_ready,
            'recommended': is_recommended,
            'cloud_covered': cloud_covered,
            'effective_mode': eff_mode,
            'status_label': status_label,
            'missing_ids': missing,
        })

    def _component_fit(entry):
        hw = hardware_info or {}
        nvidia = bool(hw.get('nvidia'))
        apple = bool(hw.get('apple_silicon'))
        vram = hw.get('vram_gb')
        ram = hw.get('ram_gb')
        min_ram = float(entry.get('min_ram_gb') or 0)
        min_vram = float(entry.get('min_vram_gb') or 0)
        ram_ok = (ram is None) or (float(ram) >= max(0.0, min_ram - 1.0))
        if min_vram <= 0:
            vram_ok = True
        elif nvidia:
            vram_ok = (vram is None) or (float(vram) >= min_vram)
        elif apple:
            vram_ok = (ram is None) or (float(ram) >= max(15.0, min_ram))
        else:
            vram_ok = False
        if ram_ok and vram_ok:
            return 'ok', '本机可跑'
        return 'tight', ('显存偏紧，建议用 Colab' if not vram_ok and min_vram > 0 else '内存偏紧')

    components_out = []
    for entry in bootstrap_tools.CATALOG:
        if entry['tier'] == 'core':
            continue
        present, found_path = detect_cache[entry['id']]
        legacy_path = None if present else bootstrap_tools.detect_legacy_component(entry, tools_root)
        fit_status, fit_label = _component_fit(entry)
        components_out.append({
            'id': entry['id'],
            'tier': entry['tier'],
            'license': entry['license'],
            'size_mb': entry['size_mb'],
            'description': entry['description'],
            'display_name': entry.get('display_name') or entry['id'],
            'hw_req': entry.get('hw_req') or '',
            'plain_func': entry.get('plain_func') or entry['description'],
            'min_ram_gb': entry.get('min_ram_gb', 0),
            'min_vram_gb': entry.get('min_vram_gb', 0),
            'user_facing': entry.get('user_facing', True),
            'installed': present,
            'legacy_present': bool(legacy_path),
            'legacy_path': legacy_path,
            'fit_status': fit_status,
            'fit_label': fit_label,
            'path': found_path,
        })

    return {
        'core': {
            'version': __version__,
            'plugin_version': core_plugin_version,
            'editable_checkout': _is_editable_repo_checkout(),
            'releases_url': workbench_release.RELEASES,
            'platform': sys.platform,
            'python': sys.executable,
            'plugins_dir': str(plug_root),
            'plugin_dir': str(core_dir),
            'plugin_installed': core_manifest.is_file(),
            'plugin_managed': bool(core_marker and core_marker.get('managed_by') == 'openedit-workbench'),
            'ready': core_ready,
            'backends': backends_summary,
            'release': release_info,
            'component_update': component_update.read_receipt(engine_root, current_version=__version__),
        },
        'tiers': tiers_out,
        'hardware': hardware_info,
        'recommendation': recommendation,
        'extensions': extensions_out,
        'components': components_out,
        'cloud_exclusive_models': [dict(item) for item in bootstrap_tools.CLOUD_EXCLUSIVE_MODELS],
        'companions': probe_companion_workbenches(plug_root),
        'cloud': cloud_status,
        'accounts': accounts_bundle,
        'auth_login': _read_auth_login_state(engine_root),
        'ego_web': {
            'installed': bool(accounts_bundle['flow'].get('ego_installed')),
            'cli_installed': bool(accounts_bundle['flow'].get('ego_cli_installed')),
            'version': accounts_bundle['flow'].get('ego_version'),
            'cookies_present': bool(accounts_bundle['flow'].get('ego_cookies_present')),
            'download_url': EGO_DOWNLOAD_URL,
            'preferred_url': settings.get('ego_ai_site') or '',
            'presets': [dict(item) for item in EGO_AI_SITE_PRESETS],
            'custom_sites': list(settings.get('ego_custom_sites') or []),
        },
        'settings': settings,
    }


def _read_core_plugin_version(core_manifest):
    if not core_manifest.is_file():
        return None
    try:
        ver = json.loads(core_manifest.read_text(encoding='utf-8')).get('version')
        return str(ver).strip() if ver else None
    except (OSError, ValueError):
        return None


def check_release(plugins_dir=None):
    """Synchronously check GitHub Releases for the workbench and write the local receipt."""
    plug_root = _resolve_plugins_dir(plugins_dir)
    core_manifest = plug_root / CORE_PLUGIN_DIR / 'plugin.json'
    now = time.time()
    record = {
        'status': 'checking',
        'started_at': now,
        'installed_version': __version__,
        'url': workbench_release.RELEASES,
    }
    try:
        record.update(workbench_release.check_release())
    except Exception as exc:
        record['status'] = 'failed'
        record['error'] = str(exc)
    record['finished_at'] = time.time()
    try:
        runtime_common.write_json_atomic(workbench_release.status_path(), record)
    except OSError:
        pass
    return {
        **record,
        'plugin_version': _read_core_plugin_version(core_manifest),
        'editable_checkout': _is_editable_repo_checkout(),
    }


def _spawn_detached_cli(cmd, env, *, gui=False):
    if os.name == 'nt':
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if gui else subprocess.CREATE_NO_WINDOW
    else:
        flags = 0
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        env=env,
        creationflags=flags,
        start_new_session=os.name != 'nt',
    )
    threading.Thread(target=proc.wait, daemon=True).start()
    return proc


def _launch_ego_url(target_url, env, *, ego_user_data_dir=None):
    ego_info = _probe_ego_local(ego_user_data_dir)
    ego_app = ego_info.get('app_path')
    if ego_app:
        cmd = ['open', '-a', str(ego_app), target_url] if sys.platform == 'darwin' else [str(ego_app), target_url]
        try:
            _spawn_detached_cli(cmd, env, gui=True)
            return True, True
        except Exception:
            pass
    opened = bool(webbrowser.open(target_url, new=2))
    return False, opened


def open_in_ego(url, tools_dir=None, engine_dir=None, *, ego_user_data_dir=None):
    """Open an https:// AI creation website inside ego lite (or fallback browser)."""
    clean_url = _validate_https_url(url, 'url')
    if not clean_url:
        raise ValueError('url must be a valid https:// URL')
    _resolve_tools_dir(tools_dir)
    eng = _resolve_engine_dir(engine_dir)
    env = _env_with_settings(eng)
    used_ego, opened = _launch_ego_url(clean_url, env, ego_user_data_dir=ego_user_data_dir)
    if used_ego:
        return {
            'status': 'launched',
            'method': 'ego_browser',
            'url': clean_url,
            'opened': True,
            'message': f'已在 ego lite 浏览器打开 {clean_url}；登录完成后在对话里告诉我“已登录，接管即可”。',
        }
    return {
        'status': 'launched',
        'method': 'browser',
        'url': clean_url,
        'opened': bool(opened),
        'message': f'本机尚未安装 ego lite，已先在默认浏览器打开 {clean_url}；建议安装 ego lite（https://lite.ego.app/）以便 Agent 直接接管该网页。',
    }


def _discover_libtv_oauth_metadata(settings, timeout=10, *, discovery_url=None):
    url = discovery_url or LIBTV_OAUTH_DISCOVERY_URL
    meta = {
        'authorization_endpoint': LIBTV_OAUTH_DEFAULT_AUTHORIZE,
        'token_endpoint': LIBTV_OAUTH_DEFAULT_TOKEN,
        'registration_endpoint': LIBTV_OAUTH_DEFAULT_REGISTER,
        'scope': LIBTV_OAUTH_DEFAULT_SCOPES,
    }
    try:
        req = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'openedit-workbench'})
        with _open_libtv_request(req, settings, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode('utf-8', errors='replace'))
        if isinstance(doc, dict):
            for key in ('authorization_endpoint', 'token_endpoint', 'registration_endpoint'):
                val = doc.get(key)
                if isinstance(val, str) and val.strip():
                    meta[key] = val.strip()
            scopes = doc.get('scopes_supported')
            if isinstance(scopes, list) and scopes:
                clean_scopes = [str(s).strip() for s in scopes if str(s).strip()]
                if clean_scopes:
                    meta['scope'] = ' '.join(clean_scopes)
    except Exception:
        pass
    return meta


def _oauth_callback_html(title, body, *, ok=True):
    accent = '#16a34a' if ok else '#dc2626'
    safe_title = html.escape(title)
    safe_body = html.escape(body)
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        f'<title>{safe_title}</title>'
        '<style>body{font-family:system-ui,-apple-system,sans-serif;display:flex;align-items:center;'
        'justify-content:center;min-height:92vh;margin:0;background:#f8fafc;color:#0f172a}'
        '.card{max-width:440px;padding:28px 32px;background:#fff;border:1px solid #e2e8f0;'
        f'border-radius:12px;box-shadow:0 8px 28px rgba(15,23,42,.08)}}h1{{font-size:18px;margin:0 0 10px;color:{accent}}}'
        'p{font-size:14px;line-height:1.6;margin:0;color:#475569}</style></head>'
        f'<body><div class="card"><h1>{safe_title}</h1><p>{safe_body}</p></div></body></html>'
    ).encode('utf-8')


def run_libtv_oauth_worker(
    engine_dir=None,
    oauth_tokens_path=None,
    timeout=300,
    open_browser=True,
    *,
    discovery_url=None,
):
    """Run RFC 8414 / PKCE S256 OAuth 2.1 login against LibTV MCP and save tokens atomically."""
    eng = _resolve_engine_dir(engine_dir)
    settings = read_settings(eng)
    started_at = time.time()
    server = None
    _write_auth_login_state(eng, {
        'provider': 'libtv',
        'state': 'starting',
        'started_at': started_at,
        'message': '正在向 LibTV MCP 申请授权地址...',
    })
    try:
        meta = _discover_libtv_oauth_metadata(settings, timeout=10, discovery_url=discovery_url)
        callback_event = threading.Event()
        callback_result = {}
        expected_state = secrets.token_urlsafe(24)

        class _CallbackHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, _format, *_args):
                return

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path != '/callback':
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = parse_qs(parsed.query)
                got_state = (qs.get('state') or [''])[0]
                if not got_state or not secrets.compare_digest(got_state, expected_state):
                    body = _oauth_callback_html('授权校验失败', 'state 参数不匹配，请回到视频工作台重新点击「登录」。', ok=False)
                    self.send_response(400)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                err = (qs.get('error') or [''])[0]
                err_desc = (qs.get('error_description') or [''])[0]
                code = (qs.get('code') or [''])[0]
                if err or not code:
                    msg = err_desc or err or '未收到授权码'
                    callback_result['error'] = msg
                    body = _oauth_callback_html('LibTV MCP 授权未完成', f'原因：{msg}', ok=False)
                    self.send_response(400)
                else:
                    callback_result['code'] = code
                    body = _oauth_callback_html('LibTV MCP 授权成功', 'LibTV MCP 授权成功！可以关闭此标签页并返回视频工作台。', ok=True)
                    self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                callback_event.set()

        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _CallbackHandler)
        server.timeout = 0.5
        port = server.server_address[1]
        redirect_uri = f'http://127.0.0.1:{port}/callback'

        reg_payload = json.dumps({
            'client_name': 'OpenEdit Video Workbench',
            'redirect_uris': [redirect_uri],
            'grant_types': ['authorization_code', 'refresh_token'],
            'response_types': ['code'],
            'token_endpoint_auth_method': 'none',
        }).encode('utf-8')
        reg_req = urllib.request.Request(
            meta['registration_endpoint'],
            data=reg_payload,
            headers={
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'User-Agent': 'openedit-workbench',
            },
            method='POST',
        )
        with _open_libtv_request(reg_req, settings, timeout=15) as resp:
            reg_doc = json.loads(resp.read().decode('utf-8', errors='replace'))
        client_id = str((reg_doc or {}).get('client_id') or '').strip()
        if not client_id:
            raise ValueError('LibTV 动态客户端注册未返回 client_id')
        client_secret = str((reg_doc or {}).get('client_secret') or '').strip() or None

        code_verifier = secrets.token_urlsafe(48)
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(code_verifier.encode('ascii')).digest()
        ).rstrip(b'=').decode('ascii')

        auth_params = {
            'response_type': 'code',
            'client_id': client_id,
            'redirect_uri': redirect_uri,
            'scope': meta['scope'],
            'state': expected_state,
            'code_challenge': code_challenge,
            'code_challenge_method': 'S256',
            'resource': LIBTV_MCP_URL,
        }
        auth_url = f'{meta["authorization_endpoint"]}?{urlencode(auth_params)}'
        parsed_auth = urlparse(auth_url)
        if parsed_auth.scheme not in ('https', 'http') or (parsed_auth.scheme == 'http' and parsed_auth.hostname not in ('127.0.0.1', 'localhost')):
            raise ValueError('Rejected unexpected OAuth authorization URL')

        opened = webbrowser.open(auth_url, new=2) if open_browser else False
        _write_auth_login_state(eng, {
            'provider': 'libtv',
            'state': 'awaiting_callback',
            'started_at': started_at,
            'message': '已直接弹出 LibTV MCP OAuth 授权登录页，请在浏览器完成授权。',
        })

        deadline = time.monotonic() + max(5, int(timeout or 300))
        while not callback_event.is_set() and time.monotonic() < deadline:
            server.handle_request()

        if not callback_event.is_set():
            raise TimeoutError('等待 LibTV 浏览器授权超时（5 分钟），请重试。')
        if callback_result.get('error'):
            raise RuntimeError(f'LibTV 授权失败：{callback_result["error"]}')

        token_form = {
            'grant_type': 'authorization_code',
            'code': callback_result['code'],
            'redirect_uri': redirect_uri,
            'client_id': client_id,
            'code_verifier': code_verifier,
            'resource': LIBTV_MCP_URL,
        }
        if client_secret:
            token_form['client_secret'] = client_secret
        tok_req = urllib.request.Request(
            meta['token_endpoint'],
            data=urlencode(token_form).encode('utf-8'),
            headers={
                'Content-Type': 'application/x-www-form-urlencoded',
                'Accept': 'application/json',
                'User-Agent': 'openedit-workbench',
            },
            method='POST',
        )
        with _open_libtv_request(tok_req, settings, timeout=15) as resp:
            tok_doc = json.loads(resp.read().decode('utf-8', errors='replace'))
        entry = _build_libtv_token_entry(
            tok_doc,
            client_id=client_id,
            token_url=meta['token_endpoint'],
            client_secret=client_secret,
            auth_style=1,
        )
        _save_libtv_oauth_entry(entry, oauth_tokens_path=oauth_tokens_path)
        finished = _write_auth_login_state(eng, {
            'provider': 'libtv',
            'state': 'succeeded',
            'started_at': started_at,
            'finished_at': time.time(),
            'message': 'LibTV MCP 授权成功，正在同步会员与网关状态。',
        })
        return {
            'status': 'succeeded',
            'provider': 'libtv',
            'method': 'mcp_oauth',
            'opened': bool(opened),
            'auth_login': finished,
        }
    except Exception as exc:
        err_text = str(exc)[:300]
        _write_auth_login_state(eng, {
            'provider': 'libtv',
            'state': 'failed',
            'started_at': started_at,
            'finished_at': time.time(),
            'error': err_text,
            'message': f'LibTV MCP 授权失败：{err_text}',
        })
        return {
            'status': 'failed',
            'provider': 'libtv',
            'method': 'mcp_oauth',
            'error': err_text,
        }
    finally:
        if server is not None:
            try:
                server.server_close()
            except Exception:
                pass


def _discover_colab_python(colab_cli):
    candidates = []
    if colab_cli:
        cli_path = Path(colab_cli).resolve()
        for name in ('python.exe', 'python3', 'python'):
            candidates.append(cli_path.parent / name)
    uv_tool_dir = os.environ.get('UV_TOOL_DIR')
    if uv_tool_dir:
        base = Path(uv_tool_dir) / 'google-colab-cli'
        candidates.extend([base / 'Scripts' / 'python.exe', base / 'bin' / 'python'])
    for env_key in ('APPDATA', 'LOCALAPPDATA'):
        root = os.environ.get(env_key)
        if root:
            candidates.append(Path(root) / 'uv' / 'tools' / 'google-colab-cli' / 'Scripts' / 'python.exe')
    home = Path.home()
    candidates.extend([
        home / 'AppData' / 'Roaming' / 'uv' / 'tools' / 'google-colab-cli' / 'Scripts' / 'python.exe',
        home / '.local' / 'share' / 'uv' / 'tools' / 'google-colab-cli' / 'bin' / 'python',
        home / 'Library' / 'Application Support' / 'uv' / 'tools' / 'google-colab-cli' / 'bin' / 'python',
    ])
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


_COLAB_OAUTH_HELPER_SCRIPT = """
import json, os, sys, time
from importlib import resources
from pathlib import Path
from colab_cli import auth as colab_auth
from google_auth_oauthlib.flow import InstalledAppFlow

status_path = Path(sys.argv[1])
started = time.time()

def write_status(state, message='', error=''):
    payload = {'provider': 'colab', 'state': state, 'started_at': started, 'updated_at': time.time(), 'finished_at': time.time()}
    if message:
        payload['message'] = message
    if error:
        payload['error'] = str(error)[:300]
    tmp = status_path.with_suffix('.tmp')
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, status_path)

try:
    cfg_path = Path.home() / '.colab-cli-oauth-config.json'
    if cfg_path.is_file():
        client_config = json.loads(cfg_path.read_text(encoding='utf-8'))
    else:
        res = resources.files('colab_cli').joinpath('oauth_config.json')
        client_config = json.loads(res.read_text(encoding='utf-8'))
    flow = InstalledAppFlow.from_client_config(client_config, colab_auth.PUBLIC_SCOPES)
    creds = flow.run_local_server(
        host='localhost',
        port=0,
        open_browser=True,
        authorization_prompt_message='',
        success_message='Google Colab OAuth 授权成功！可以关闭此页面并返回视频工作台。',
        prompt='select_account consent',
        access_type='offline',
        timeout_seconds=300,
    )
    colab_auth._save_token_to_keyring(creds.to_json())
    colab_auth._remove_legacy_token()
    write_status('succeeded', message='Google Colab OAuth 授权成功，正在同步余额。')
except Exception as exc:
    write_status('failed', message=f'Google Colab 授权失败：{exc}', error=str(exc))
    raise SystemExit(1)
"""


def launch_login(
    provider,
    tools_dir=None,
    engine_dir=None,
    *,
    gflow_data_dir=None,
    ego_user_data_dir=None,
    oauth_tokens_path=None,
):
    """Launch each provider's real authorization or interactive sign-in page."""
    target = str(provider or '').strip().lower()
    if target not in ('colab', 'gflow', 'gflow-cli', 'libtv'):
        raise ValueError(f'Unsupported login provider: {provider!r}')

    tools_root = _resolve_tools_dir(tools_dir)
    eng = _resolve_engine_dir(engine_dir)
    env = _env_with_settings(eng)

    if target == 'libtv':
        started_at = time.time()
        _write_auth_login_state(eng, {
            'provider': 'libtv',
            'state': 'starting',
            'started_at': started_at,
            'message': '正在拉起 LibTV MCP OAuth 授权登录页...',
        })
        cmd = [
            sys.executable,
            str(Path(__file__).resolve()),
            'oauth-login',
            '--provider',
            'libtv',
            '--engine-dir',
            str(eng),
        ]
        if oauth_tokens_path is not None:
            cmd.extend(['--oauth-tokens-path', str(oauth_tokens_path)])
        try:
            _spawn_detached_cli(cmd, env, gui=True)
        except Exception as exc:
            err = str(exc)[:300]
            _write_auth_login_state(eng, {
                'provider': 'libtv',
                'state': 'failed',
                'started_at': started_at,
                'finished_at': time.time(),
                'error': err,
                'message': f'拉起 LibTV MCP 授权页失败：{err}',
            })
            return {
                'status': 'failed',
                'provider': 'libtv',
                'method': 'mcp_oauth',
                'opened': False,
                'error': err,
                'message': f'拉起 LibTV MCP 授权页失败：{err}',
            }

        deadline = time.monotonic() + 6.0
        cur_state = None
        while time.monotonic() < deadline:
            cur = _read_auth_login_state(eng)
            if cur and cur.get('provider') == 'libtv' and float(cur.get('started_at') or 0) >= started_at - 1.0:
                cur_state = cur
                if cur.get('state') in ('awaiting_callback', 'succeeded', 'failed'):
                    break
            time.sleep(0.15)
        if cur_state and cur_state.get('state') == 'failed':
            err = cur_state.get('error') or '未知错误'
            return {
                'status': 'failed',
                'provider': 'libtv',
                'method': 'mcp_oauth',
                'opened': False,
                'error': err,
                'message': f'拉起 LibTV MCP 授权页失败：{err}',
            }
        return {
            'status': 'launched',
            'provider': 'libtv',
            'method': 'mcp_oauth',
            'url': LIBTV_OAUTH_DEFAULT_AUTHORIZE,
            'opened': True,
            'message': '已直接弹出 LibTV MCP OAuth 授权登录页，请在浏览器完成授权，授权后工作台将自动同步状态。',
        }

    if target == 'colab':
        colab_cli = _discover_cli_with_venv(runtime_paths.discover_colab_cli, tools_root, 'google-colab-cli', 'colab')
        colab_py = _discover_colab_python(colab_cli) if colab_cli else None
        if not colab_cli or not colab_py:
            return {
                'status': 'needs_install',
                'provider': 'colab',
                'method': 'needs_install',
                'url': COLAB_WEB_URL,
                'opened': False,
                'message': '尚未安装 Colab CLI，请先点击「下载安装」，安装完成后点「登录」即可直接弹出 Google OAuth 授权页。',
            }
        started_at = time.time()
        status_path = _auth_login_state_path(eng)
        _write_auth_login_state(eng, {
            'provider': 'colab',
            'state': 'awaiting_callback',
            'started_at': started_at,
            'message': '已直接弹出 Google Colab OAuth 授权登录页，请在浏览器完成授权。',
        })
        try:
            _spawn_detached_cli([str(colab_py), '-c', _COLAB_OAUTH_HELPER_SCRIPT, str(status_path)], env, gui=True)
            return {
                'status': 'launched',
                'provider': 'colab',
                'method': 'oauth_browser',
                'url': 'https://accounts.google.com/o/oauth2/auth',
                'opened': True,
                'message': '已直接弹出 Google Colab OAuth 授权登录页，请在浏览器选择账号并点击允许，授权完成后工作台会自动同步余额。',
            }
        except Exception as exc:
            err = str(exc)[:300]
            _write_auth_login_state(eng, {
                'provider': 'colab',
                'state': 'failed',
                'started_at': started_at,
                'finished_at': time.time(),
                'error': err,
                'message': f'拉起 Google Colab OAuth 授权页失败：{err}',
            })
            return {
                'status': 'failed',
                'provider': 'colab',
                'method': 'oauth_browser',
                'opened': False,
                'error': err,
                'message': f'拉起 Google Colab OAuth 授权页失败：{err}',
            }

    if target == 'gflow-cli':
        gflow_cli = _discover_cli_with_venv(runtime_paths.discover_gflow_cli, tools_root, 'gflow-cli', 'gflow')
        if not gflow_cli:
            return {
                'status': 'needs_install',
                'provider': 'gflow-cli',
                'method': 'needs_install',
                'url': FLOW_LOGIN_URL,
                'opened': False,
                'message': '未检测到 gflow CLI，请先点击「装查积分 CLI」后再绑定账号查询积分。',
            }
        try:
            _spawn_detached_cli([str(gflow_cli), 'auth', 'login', '--browser', 'chrome'], env, gui=True)
            return {
                'status': 'launched',
                'provider': 'gflow-cli',
                'method': 'cli_oauth',
                'url': FLOW_LOGIN_URL,
                'opened': True,
                'message': '已拉起 Chrome 弹出 Google Flow 授权登录页，完成后点击「刷新积分」即可同步多账号余额。',
            }
        except Exception as exc:
            err = str(exc)[:300]
            return {
                'status': 'failed',
                'provider': 'gflow-cli',
                'method': 'cli_oauth',
                'opened': False,
                'error': err,
                'message': f'拉起 gflow CLI 登录失败：{err}',
            }

    used_ego, opened = _launch_ego_url(FLOW_LOGIN_URL, env, ego_user_data_dir=ego_user_data_dir)
    if used_ego:
        return {
            'status': 'launched',
            'provider': 'gflow',
            'method': 'ego_browser',
            'url': FLOW_LOGIN_URL,
            'opened': True,
            'message': '已在 ego lite 浏览器弹出 Google 账号授权登录页，登录后自动跳转 Google Flow（也可运行 ego-browser import --browser chrome 一键导入）。',
        }

    return {
        'status': 'launched',
        'provider': 'gflow',
        'method': 'browser',
        'url': FLOW_LOGIN_URL,
        'opened': bool(opened),
        'message': '已在默认浏览器弹出 Google 账号授权登录页（登录后自动跳转 Flow）；建议先点击「下载 ego」安装 ego lite（https://lite.ego.app/）。',
    }


def probe_companion_workbenches(plugins_dir=None):
    """Detect peer Antigravity workbenches (such as retouch-workbench) for cross-workbench collaboration."""
    import retouch_bridge

    plug_root = _resolve_plugins_dir(plugins_dir)
    retouch_dir = plug_root / 'retouch-workbench'
    retouch_manifest = retouch_dir / 'plugin.json'
    retouch_ver = None
    if retouch_manifest.is_file():
        try:
            retouch_ver = json.loads(retouch_manifest.read_text(encoding='utf-8')).get('version')
        except (OSError, ValueError):
            retouch_ver = None

    local_app = Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local'))
    retouch_py = local_app / 'RetouchTools' / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    pc_cli = retouch_bridge._find_artcraft_cli('PhotoCraft', 'photocraft-cli', 'PHOTOCRAFT_CLI')
    lc_cli = retouch_bridge._find_artcraft_cli('LightCraft', 'lightcraft-cli', 'LIGHTCRAFT_CLI')
    ready = bool(retouch_manifest.is_file() and retouch_py.is_file() and pc_cli is not None)
    return [
        {
            'id': 'retouch-workbench',
            'display_name': 'PS 修图工作台 (Retouch Workbench)',
            'installed': retouch_manifest.is_file(),
            'ready': ready,
            'version': retouch_ver,
            'plugin_dir': str(retouch_dir),
            'photocraft_installed': pc_cli is not None,
            'lightcraft_installed': lc_cli is not None,
            'capabilities': ['pcraft_layered_export', 'beauty_first_keyframe', 'cinema_luts', 'shared_config_env'],
        }
    ]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')

    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest='subcommand', required=True)

    p_list = subparsers.add_parser('list', help='List core workbench, extension plugins, and AI pack status')
    p_list.add_argument('--plugins-dir')
    p_list.add_argument('--tools-dir')
    p_list.add_argument('--engine-dir')
    p_list.add_argument('--no-release', action='store_true')
    p_list.add_argument('--live-cloud', action='store_true')
    p_list.add_argument('--live-accounts', choices=('none', 'colab', 'flow', 'libtv', 'all'), default='none')

    p_acct = subparsers.add_parser('accounts', help='Inspect or refresh Colab, Google Flow, and LibTV account details')
    p_acct.add_argument('--refresh', choices=('none', 'colab', 'flow', 'libtv', 'all'), default='none')
    p_acct.add_argument('--engine-dir')
    p_acct.add_argument('--tools-dir')
    p_acct.add_argument('--gflow-data-dir')

    p_login = subparsers.add_parser('login', help='Open real OAuth authorization or interactive sign-in page')
    p_login.add_argument('--provider', required=True, choices=('colab', 'gflow', 'gflow-cli', 'libtv'))
    p_login.add_argument('--tools-dir')
    p_login.add_argument('--engine-dir')

    p_oauth = subparsers.add_parser('oauth-login', help='Internal worker for direct OAuth 2.1 PKCE login')
    p_oauth.add_argument('--provider', required=True, choices=('libtv',))
    p_oauth.add_argument('--engine-dir')
    p_oauth.add_argument('--oauth-tokens-path')
    p_oauth.add_argument('--timeout', type=int, default=300)

    p_install = subparsers.add_parser('install', help='Install workbench, a tier, an on-demand extension, or an AI pack')
    p_install.add_argument('--kind', choices=('workbench', 'tier', 'extension', 'component'), default='extension')
    p_install.add_argument('--id', required=True)
    p_install.add_argument('--plugins-dir')
    p_install.add_argument('--tools-dir')
    p_install.add_argument('--engine-dir')
    p_install.add_argument('--skip-runtime', action='store_true')
    p_install.add_argument('--skip-pip', action='store_true')
    p_install.add_argument('--gpu', action='store_true', default=None)
    p_install.add_argument('--no-gpu', action='store_false', dest='gpu')
    p_install.add_argument('--hf-mirror', action='store_true')
    p_install.add_argument('--motion-app-dir')

    p_upd = subparsers.add_parser('update-workbench', help='Update workbench from anchored GitHub repository and refresh core plugin')
    p_upd.add_argument('--plugins-dir')
    p_upd.add_argument('--tools-dir')
    p_upd.add_argument('--engine-dir')
    p_upd.add_argument('--ref', default='main')
    p_upd.add_argument('--skip-pip', action='store_true')

    p_un = subparsers.add_parser('uninstall', help='Uninstall a managed on-demand extension plugin')
    p_un.add_argument('--id', required=True)
    p_un.add_argument('--plugins-dir')

    p_core = subparsers.add_parser('install-core-plugin', help='Install or update the core editing-workbench Antigravity plugin')
    p_core.add_argument('--plugins-dir')
    p_core.add_argument('--python')
    p_core.add_argument('--tools-dir')
    p_core.add_argument('--engine-dir')
    p_core.add_argument('--skill-source')
    p_core.add_argument('--state-dir')

    p_set = subparsers.add_parser('save-settings', help='Save proxy, HF mirror, and thin-client cloud settings to config.env')
    p_set.add_argument('--engine-dir')
    p_set.add_argument('--proxy', default=None)
    p_set.add_argument('--hf-mirror', choices=('true', 'false'), default=None)
    p_set.add_argument('--compute-mode', choices=cloud_runtime.COMPUTE_MODES, default=None)
    p_set.add_argument('--cloud-profile', choices=tuple(cloud_runtime.CLOUD_PROFILES), default=None)
    p_set.add_argument('--cloud-drive-dir', default=None)
    p_set.add_argument('--commercial-only', choices=('true', 'false'), default=None)
    p_set.add_argument('--models-cache', choices=cloud_runtime.MODELS_CACHE_MODES, default=None)
    p_set.add_argument('--ego-ai-site', default=None)
    p_set.add_argument('--ego-custom-sites', default=None)

    p_ego = subparsers.add_parser('open-ego', help='Open an https:// AI creation website in ego lite browser')
    p_ego.add_argument('--url', required=True)
    p_ego.add_argument('--tools-dir')
    p_ego.add_argument('--engine-dir')

    p_purge = subparsers.add_parser('purge-local-ai', help='Purge local heavy AI packs/venvs while preserving active Core binaries')
    p_purge.add_argument('--tools-dir')
    p_purge.add_argument('--engine-dir')
    p_purge.add_argument('--include-full', action='store_true')
    p_purge.add_argument('--no-prune-old-core', action='store_true')
    p_purge.add_argument('--dry-run', action='store_true')

    p_chk = subparsers.add_parser('check-release', help='Check GitHub Releases for the workbench synchronously')
    p_chk.add_argument('--plugins-dir')

    args = parser.parse_args(argv)
    try:
        if args.subcommand == 'list':
            result = list_state(
                plugins_dir=args.plugins_dir,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                include_release=not args.no_release,
                live_cloud=args.live_cloud,
                live_accounts=args.live_accounts,
            )
        elif args.subcommand == 'accounts':
            acct_bundle = probe_accounts(
                engine_dir=args.engine_dir,
                tools_dir=args.tools_dir,
                refresh=args.refresh,
                gflow_data_dir=args.gflow_data_dir,
            )
            c_status = acct_bundle.pop('_cloud_status', None)
            result = {'accounts': acct_bundle}
            if args.refresh in ('colab', 'all') and c_status is not None:
                result['cloud'] = c_status
        elif args.subcommand == 'install':
            if args.kind == 'workbench':
                release = _RELEASE_ITEM_RE.fullmatch(args.id)
                if not release and args.id not in ('core', 'sync'):
                    raise ValueError(f'Invalid workbench install ID: {args.id!r}')
                result = update_workbench(
                    plugins_dir=args.plugins_dir,
                    tools_dir=args.tools_dir,
                    engine_dir=args.engine_dir,
                    ref=release[1].replace('_', '.') if release else 'main',
                    skip_pip=args.skip_pip or args.id == 'sync',
                )
            elif args.kind == 'tier':
                result = install_tier(
                    args.id,
                    tools_dir=args.tools_dir,
                    engine_dir=args.engine_dir,
                    hf_mirror=args.hf_mirror,
                    gpu=args.gpu,
                    skip_pip=args.skip_pip,
                )
            elif args.kind == 'component':
                result = install_component(
                    args.id,
                    tools_dir=args.tools_dir,
                    engine_dir=args.engine_dir,
                    hf_mirror=args.hf_mirror,
                )
            else:
                result = install_extension(
                    args.id,
                    plugins_dir=args.plugins_dir,
                    tools_dir=args.tools_dir,
                    engine_dir=args.engine_dir,
                    skip_runtime=args.skip_runtime,
                    hf_mirror=args.hf_mirror,
                    motion_app_dir=args.motion_app_dir,
                )
        elif args.subcommand == 'uninstall':
            result = uninstall_extension(args.id, plugins_dir=args.plugins_dir)
        elif args.subcommand == 'install-core-plugin':
            prev_core_dir = _resolve_plugins_dir(args.plugins_dir) / CORE_PLUGIN_DIR
            prev_marker = _read_managed_marker(prev_core_dir) if prev_core_dir.is_dir() else None
            prev_version = _read_core_plugin_version(prev_core_dir / 'plugin.json')
            result = install_core_plugin(
                plugins_dir=args.plugins_dir,
                python_exe=args.python,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                skill_source=args.skill_source,
                state_dir=args.state_dir,
            )
            linked = _maybe_launch_linked_component_update(
                plugins_dir=args.plugins_dir,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                prev_marker=prev_marker,
                prev_version=prev_version,
                cli_args=args,
            )
            if linked is not None:
                result['component_update'] = linked
        elif args.subcommand == 'save-settings':
            hf_val = None if args.hf_mirror is None else (args.hf_mirror == 'true')
            comm_val = None if args.commercial_only is None else (args.commercial_only == 'true')
            result = save_settings(
                args.engine_dir,
                proxy=args.proxy,
                hf_mirror=hf_val,
                compute_mode=args.compute_mode,
                cloud_profile=args.cloud_profile,
                cloud_drive_dir=args.cloud_drive_dir,
                commercial_only=comm_val,
                models_cache=args.models_cache,
                ego_ai_site=args.ego_ai_site,
                ego_custom_sites=args.ego_custom_sites,
            )
        elif args.subcommand == 'open-ego':
            result = open_in_ego(
                args.url,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
            )
        elif args.subcommand == 'update-workbench':
            result = update_workbench(
                plugins_dir=args.plugins_dir,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                ref=args.ref,
                skip_pip=args.skip_pip,
            )
        elif args.subcommand == 'purge-local-ai':
            result = purge_local_ai(
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                include_full=args.include_full,
                prune_old_core=not args.no_prune_old_core,
                dry_run=args.dry_run,
            )
        elif args.subcommand == 'check-release':
            result = check_release(plugins_dir=args.plugins_dir)
        elif args.subcommand == 'login':
            result = launch_login(
                args.provider,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
            )
        elif args.subcommand == 'oauth-login':
            result = run_libtv_oauth_worker(
                engine_dir=args.engine_dir,
                oauth_tokens_path=args.oauth_tokens_path,
                timeout=args.timeout,
            )
        else:
            raise ValueError(f'Unsupported subcommand: {args.subcommand}')
    except Exception as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(result, ensure_ascii=False, indent=2))
    if isinstance(result, dict) and result.get('status') == 'failed':
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
