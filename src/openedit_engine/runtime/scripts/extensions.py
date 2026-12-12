"""Cross-platform Antigravity core plugin, on-demand extension, and AI pack manager."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlparse

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap_tools
from openedit_engine import __version__, api
import runtime_common
import runtime_paths
import workbench_release

CORE_PLUGIN_DIR = 'editing-workbench'
MANAGED_MARKER = '.openedit-managed.json'
WORKBENCH_REPO = 'buyaoqifiyiyi/editing-workbench'
WORKBENCH_ARCHIVE_URL_TEMPLATE = 'https://github.com/{repo}/archive/refs/heads/{ref}.zip'
_SAFE_TOKEN_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,48}$')
_SAFE_VERSION_RE = re.compile(r'^[0-9A-Za-z._+-]{1,40}$')
_SAFE_REF_RE = re.compile(r'^[A-Za-z0-9._/-]{1,64}$')
_SETTING_KEYS = ('HTTPS_PROXY', 'HTTP_PROXY', 'GFLOW_CLI_BROWSER_PROXY', 'HF_ENDPOINT')
_HF_MIRROR_URL = 'https://hf-mirror.com'

TIER_SPECS = (
    {
        'id': 'core',
        'display_name': '基础档 (Core)',
        'approx_size': '~550 MB',
        'description': 'FilmCraft + EffectCraft + FFmpeg 剪辑核心（本体默认已装）。',
    },
    {
        'id': 'ai',
        'display_name': '标准 AI 档 (推荐日常)',
        'approx_size': '~2.7 GB',
        'description': '含基础档 + 补帧、降噪、抠像、字幕、分轨、节拍、搜镜等常用离线 AI。',
    },
    {
        'id': 'full',
        'display_name': '标准完全体 (推荐团队)',
        'approx_size': '~2.9 GB',
        'description': '含 AI 档 + HyperFrames 数据动画 + 28 套 Blender 3D 技能库。',
    },
    {
        'id': 'gpu-heavy',
        'display_name': '满血 GPU 档 (6GB+ 独显)',
        'approx_size': '~15.4 GB',
        'description': '含完全体 + ACE-Step 1.5 本机免费配乐 + MatAnyone 2 精抠 + 时域深度 + allin1。',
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


def read_settings(engine_dir=None):
    """Read non-secret proxy and HF mirror settings from config.env."""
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
    return {
        'config_env_path': str(cfg_path),
        'proxy': proxy,
        'hf_endpoint': hf_endpoint,
        'hf_mirror': _HF_MIRROR_URL in hf_endpoint.lower(),
    }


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


def save_settings(engine_dir=None, *, proxy=None, hf_mirror=None):
    """Atomically update proxy and HF_ENDPOINT keys in config.env while preserving other entries."""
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
                            }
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

    return {
        'status': 'installed',
        'id': 'core',
        'plugin_dir': str(target),
        'version': __version__,
        'python': py_path,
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


def _probe_extension_runtime(entry, tools_root, engine_root, motion_app_dir=None):
    ext_id = entry['id']
    if ext_id == 'gflow':
        cli = runtime_paths.discover_gflow_cli()
        if cli is None:
            exe_name = 'gflow.exe' if os.name == 'nt' else 'gflow'
            rel = ('Scripts/' + exe_name) if os.name == 'nt' else ('bin/' + exe_name)
            cand = tools_root / 'venvs' / 'gflow-cli' / rel
            if cand.is_file():
                cli = cand.resolve()
        return {
            'runtime_ready': cli is not None,
            'runtime_path': str(cli) if cli else None,
            'runtime_detail': f'已安装: {cli}' if cli else '未安装（点「一键安装」自动配置）',
        }
    if ext_id == 'colab':
        cli = runtime_paths.discover_colab_cli()
        if cli is None:
            exe_name = 'colab.exe' if os.name == 'nt' else 'colab'
            rel = ('Scripts/' + exe_name) if os.name == 'nt' else ('bin/' + exe_name)
            cand = tools_root / 'venvs' / 'google-colab-cli' / rel
            if cand.is_file():
                cli = cand.resolve()
        return {
            'runtime_ready': cli is not None,
            'runtime_path': str(cli) if cli else None,
            'runtime_detail': f'已安装: {cli}' if cli else '未安装（点「一键安装」自动配置）',
        }
    if ext_id == 'hyperframes':
        hf_entry = bootstrap_tools.CATALOG_BY_ID['hyperframes']
        present, found = bootstrap_tools.detect_component(hf_entry, tools_root, engine_root)
        node_bin, node_ver = _node_version_info()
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
        node_bin, node_ver = _node_version_info()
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
    plug_root = _resolve_plugins_dir(plugins_dir)
    plug_root.mkdir(parents=True, exist_ok=True)
    target = _child_dir(plug_root, entry['plugin_dir'], 'plugin_dir')
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)

    src_template = (api.RUNTIME / entry['template_dir']).resolve()
    if not (src_template / 'plugin.json').is_file():
        raise FileNotFoundError(f'Missing extension template: {src_template}')

    runtime_result = {'status': 'skipped' if skip_runtime else 'not_needed', 'installed': False}
    motion_dir = None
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
            only=[component_id],
            tools_dir=tools_root,
            engine_dir=engine_root,
            hf_endpoint=endpoint,
        )
    finally:
        os.environ.clear()
        os.environ.update(env_backup)
    return report


def install_tier(tier, tools_dir=None, engine_dir=None, *, hf_mirror=False, gpu=False, skip_pip=False):
    """One-step tiered installation matching README: Python extras + bootstrap_tools tier."""
    if tier not in bootstrap_tools.TIERS:
        raise ValueError(f'Unknown tier: {tier}; choose from {", ".join(bootstrap_tools.TIERS)}')
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)
    settings = read_settings(engine_root)
    endpoint = _HF_MIRROR_URL if (hf_mirror or settings.get('hf_mirror')) else (settings.get('hf_endpoint') or None)

    pip_result = {'status': 'skipped'}
    if tier != 'core' and not skip_pip:
        missing_mods = [m for m in _OPTIONAL_AI_MODULES if importlib.util.find_spec(m) is None]
        if missing_mods:
            repo_root = Path(__file__).resolve().parents[4]
            extras = '.[all,gpu]' if gpu else '.[all]'
            target_spec = extras if (repo_root / 'pyproject.toml').is_file() else ('openedit-engine[all,gpu]' if gpu else 'openedit-engine[all]')
            cwd = str(repo_root) if (repo_root / 'pyproject.toml').is_file() else None
            env = _env_with_settings(engine_root, hf_mirror=hf_mirror)
            proc = subprocess.run(
                [sys.executable, '-I', '-m', 'pip', 'install', target_spec],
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
                raise RuntimeError(f'pip install {target_spec} failed (exit {proc.returncode}): {err_tail}')
            pip_result = {'status': 'installed', 'installed_missing': missing_mods}
        else:
            pip_result = {'status': 'already_installed'}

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


def _install_core_plugin_fresh(plugins_dir, tools_dir, engine_root, env):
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
    proc = subprocess.run(
        cmd,
        env=env,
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
        return None
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

    def _run_git(*args, timeout=60):
        return subprocess.run(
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

    status_proc = _run_git('status', '--porcelain', '--untracked-files=no', timeout=30)
    if status_proc.returncode != 0:
        return None
    if (status_proc.stdout or '').strip():
        return {
            'mode': 'synced_dev',
            'reason': 'dirty_worktree',
            'message': f'检测到本地源码目录 ({repo_root}) 有未提交改动，已仅同步本地插件配置（未覆盖源码）。',
        }

    remote_url = f'https://github.com/{repo}.git'
    fetch_proc = _run_git('fetch', remote_url, ref_text, timeout=180)
    if fetch_proc.returncode != 0:
        err_tail = (fetch_proc.stderr or fetch_proc.stdout or '').strip()[-600:]
        raise RuntimeError(f'git fetch {remote_url} {ref_text} failed (exit {fetch_proc.returncode}): {err_tail}')

    ahead_proc = _run_git('rev-list', '--count', 'FETCH_HEAD..HEAD', timeout=30)
    if ahead_proc.returncode == 0 and int((ahead_proc.stdout or '0').strip() or '0') > 0:
        return {
            'mode': 'synced_dev',
            'reason': 'local_commits_ahead',
            'message': f'检测到本地源码目录 ({repo_root}) 有未推送提交，已仅同步本地插件配置。',
        }

    branch_proc = _run_git('symbolic-ref', '-q', 'HEAD', timeout=30)
    if branch_proc.returncode == 0:
        upd_proc = _run_git('merge', '--ff-only', 'FETCH_HEAD', timeout=60)
        if upd_proc.returncode != 0:
            err_tail = (upd_proc.stderr or upd_proc.stdout or '').strip()[-600:]
            raise RuntimeError(f'git merge --ff-only FETCH_HEAD failed (exit {upd_proc.returncode}): {err_tail}')
    else:
        upd_proc = _run_git('checkout', '--detach', 'FETCH_HEAD', timeout=60)
        if upd_proc.returncode != 0:
            err_tail = (upd_proc.stderr or upd_proc.stdout or '').strip()[-600:]
            raise RuntimeError(f'git checkout --detach FETCH_HEAD failed (exit {upd_proc.returncode}): {err_tail}')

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
        subprocess.run(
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
    if not _SAFE_REF_RE.fullmatch(ref_text) or '..' in ref_text or ref_text.startswith('/'):
        raise ValueError(f'Invalid git ref: {ref!r}')
    engine_root = _resolve_engine_dir(engine_dir)
    env = _env_with_settings(engine_root)

    if _is_editable_repo_checkout() and not skip_pip:
        repo_root = Path(__file__).resolve().parents[4]
        git_outcome = _try_update_editable_git_checkout(repo_root, repo, ref_text, env)
        if git_outcome and git_outcome['mode'] == 'synced_dev':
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
        if git_outcome and git_outcome['mode'] == 'updated':
            _clear_release_cache()
            plugin_res = _install_core_plugin_fresh(plugins_dir, tools_dir, engine_root, env)
            return {
                'status': 'updated',
                'source': git_outcome['source'],
                'repo': repo,
                'ref': ref_text,
                'message': f'已从仓库 {repo} ({ref_text}) 拉取最新代码并刷新插件，请重启 Antigravity 生效。',
                'plugin': plugin_res,
            }

    archive_url = WORKBENCH_ARCHIVE_URL_TEMPLATE.format(repo=repo, ref=ref_text)
    if not skip_pip:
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
        plugin_res = _install_core_plugin_fresh(plugins_dir, tools_dir, engine_root, env)
    else:
        plugin_res = install_core_plugin(
            plugins_dir=plugins_dir,
            python_exe=sys.executable,
            tools_dir=tools_dir,
            engine_dir=engine_root,
        )
    return {
        'status': 'updated',
        'source': archive_url,
        'repo': repo,
        'ref': ref_text,
        'message': f'已从仓库 {repo} ({ref_text}) 更新工作台并刷新插件，请刷新或重启 Antigravity 生效。',
        'plugin': plugin_res,
    }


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


def list_state(plugins_dir=None, tools_dir=None, engine_dir=None, *, include_release=True, motion_app_dir=None):
    """Return full status of core workbench, on-demand extensions, optional AI packs, and settings."""
    plug_root = _resolve_plugins_dir(plugins_dir)
    tools_root = _resolve_tools_dir(tools_dir)
    engine_root = _resolve_engine_dir(engine_dir)

    core_dir = plug_root / CORE_PLUGIN_DIR
    core_manifest = core_dir / 'plugin.json'
    core_marker = _read_managed_marker(core_dir) if core_dir.is_dir() else None
    backend_report = api.backends()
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
            proc = workbench_release.launch()
            if proc is not None:
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    pass
            release_info = workbench_release.status()
    else:
        release_info = {'status': 'skipped'}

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
        probe = _probe_extension_runtime(entry, tools_root, engine_root, motion_app_dir=motion_app_dir)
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
            'installed': ext_installed,
            'managed': bool(marker and marker.get('managed_by') == 'openedit-workbench'),
            'installed_version': installed_version,
            'update_available': bool(ext_installed and installed_version and installed_version != entry['version']),
            'supported_on_current_platform': sys.platform in entry['platforms'],
            'ready': bool(ext_installed or probe['runtime_ready']),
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
    for spec in TIER_SPECS:
        t_entries = bootstrap_tools.select_components(tier=spec['id'])
        missing = [e['id'] for e in t_entries if not detect_cache[e['id']][0]]
        installed_cnt = len(t_entries) - len(missing)
        tiers_out.append({
            'id': spec['id'],
            'display_name': spec['display_name'],
            'approx_size': spec['approx_size'],
            'description': spec['description'],
            'total_count': len(t_entries),
            'installed_count': installed_cnt,
            'ready': len(missing) == 0,
            'missing_ids': missing,
        })

    components_out = []
    for entry in bootstrap_tools.CATALOG:
        if entry['tier'] == 'core':
            continue
        present, found_path = detect_cache[entry['id']]
        components_out.append({
            'id': entry['id'],
            'tier': entry['tier'],
            'license': entry['license'],
            'size_mb': entry['size_mb'],
            'description': entry['description'],
            'installed': present,
            'path': found_path,
        })

    return {
        'core': {
            'version': __version__,
            'platform': sys.platform,
            'python': sys.executable,
            'plugins_dir': str(plug_root),
            'plugin_dir': str(core_dir),
            'plugin_installed': core_manifest.is_file(),
            'plugin_managed': bool(core_marker and core_marker.get('managed_by') == 'openedit-workbench'),
            'ready': core_ready,
            'backends': backends_summary,
            'release': release_info,
        },
        'tiers': tiers_out,
        'extensions': extensions_out,
        'components': components_out,
        'settings': read_settings(engine_root),
    }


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

    p_install = subparsers.add_parser('install', help='Install workbench, a tier, an on-demand extension, or an AI pack')
    p_install.add_argument('--kind', choices=('workbench', 'tier', 'extension', 'component'), default='extension')
    p_install.add_argument('--id', required=True)
    p_install.add_argument('--plugins-dir')
    p_install.add_argument('--tools-dir')
    p_install.add_argument('--engine-dir')
    p_install.add_argument('--skip-runtime', action='store_true')
    p_install.add_argument('--skip-pip', action='store_true')
    p_install.add_argument('--gpu', action='store_true')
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

    p_set = subparsers.add_parser('save-settings', help='Save proxy and HF mirror settings to config.env')
    p_set.add_argument('--engine-dir')
    p_set.add_argument('--proxy', default=None)
    p_set.add_argument('--hf-mirror', choices=('true', 'false'), default=None)

    args = parser.parse_args(argv)
    try:
        if args.subcommand == 'list':
            result = list_state(
                plugins_dir=args.plugins_dir,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                include_release=not args.no_release,
            )
        elif args.subcommand == 'install':
            if args.kind == 'workbench':
                result = update_workbench(
                    plugins_dir=args.plugins_dir,
                    tools_dir=args.tools_dir,
                    engine_dir=args.engine_dir,
                    skip_pip=args.skip_pip,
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
            result = install_core_plugin(
                plugins_dir=args.plugins_dir,
                python_exe=args.python,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                skill_source=args.skill_source,
                state_dir=args.state_dir,
            )
        elif args.subcommand == 'save-settings':
            hf_val = None if args.hf_mirror is None else (args.hf_mirror == 'true')
            result = save_settings(args.engine_dir, proxy=args.proxy, hf_mirror=hf_val)
        elif args.subcommand == 'update-workbench':
            result = update_workbench(
                plugins_dir=args.plugins_dir,
                tools_dir=args.tools_dir,
                engine_dir=args.engine_dir,
                ref=args.ref,
                skip_pip=args.skip_pip,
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
