"""Read-only local open-source tool discovery; never starts a GUI application or model."""
import ctypes
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from .api import RUNTIME

VERIFIED_BASELINES = {
    'filmcraft': {'baseline': '0.21.1', 'previous': '0.21.0', 'min_version': '0.20.0', 'max_minor_exclusive': '0.21.0'},
    'effectcraft': {'baseline': '0.27.0', 'previous': '0.26.0', 'min_version': '0.24.0', 'max_minor_exclusive': '0.25.0'},
}
_SEMVER_RE = re.compile(r'^\s*v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?\s*$')
_PATH_SEMVER_RE = re.compile(r'(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)')
_CLI_VERSION_CACHE = {}


def parse_semver(value):
    """Parse SemVer string into a comparable tuple or None."""
    if not isinstance(value, str):
        return None
    match = _SEMVER_RE.fullmatch(value)
    if not match:
        return None
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    pre = match.group(4)
    return (major, minor, patch, 1 if pre is None else 0, pre or '')


def _path_semver_key(path):
    matches = _PATH_SEMVER_RE.findall(str(path))
    parsed = parse_semver(matches[-1]) if matches else None
    if parsed is not None:
        return (1, parsed, str(path))
    return (0, (0, 0, 0, 0, ''), str(path))


def _runtime_verified_version(app_id, cli_path=None, state=None):
    if state is None:
        try:
            state = _read_upstream_state()
        except ValueError:
            return None
    if not isinstance(state, dict):
        return None
    if cli_path is not None and 'active_pair' in state:
        try:
            if resolve_active_pair(_upstream_state_path().parent, state['active_pair'])[app_id] != cli_path:
                return None
        except ValueError:
            return None
    verified = state.get('verified_versions')
    entry = verified.get(app_id) if isinstance(verified, dict) else None
    ver = entry.get('version') if isinstance(entry, dict) and entry.get('release_verified') is not False else None
    return ver if isinstance(ver, str) and ver.strip() else None


def _upstream_state_path():
    override = os.environ.get('OPENEDIT_CRAFT_TOOLS_DIR')
    tools_root = _path(override) if override else None
    if tools_root is None:
        tools_root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools'
    return tools_root / 'upstream-state.json'


def _read_upstream_state(state_path=None):
    state_path = _upstream_state_path() if state_path is None else state_path
    try:
        data = json.loads(state_path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ValueError(f'upstream-state.json 无法读取有效 JSON，拒绝改选其他版本: {exc}')
    if not isinstance(data, dict):
        raise ValueError('upstream-state.json 不是 JSON 对象，拒绝改选其他版本')
    return data


def _verified_range(spec):
    return f">={spec['min_version']},<{spec['max_minor_exclusive']} || =={spec['previous']} || =={spec['baseline']}"


def check_version_baseline(app_id, version, *, check_runtime_state=True, cli_path=None, state=None):
    """Compare detected or upstream Craft version against verified engine baselines."""
    spec = VERIFIED_BASELINES.get(app_id)
    if spec is None:
        return {'verified_baseline': None, 'verified_range': None, 'version_status': 'unknown', 'warning': None}
    baseline = spec['baseline']
    v_range = _verified_range(spec)
    parsed = parse_semver(version)
    min_v = parse_semver(spec['min_version'])
    max_excl = parse_semver(spec['max_minor_exclusive'])
    title = 'FilmCraft' if app_id == 'filmcraft' else 'EffectCraft'
    if parsed is None:
        return {
            'verified_baseline': baseline,
            'verified_range': v_range,
            'version_status': 'unknown',
            'warning': f'未能解析 {title} 版本号 ({version!r})，已验证基线范围为 {v_range}（基线 {baseline}）；建议运行 openedit contract-check 复验契约。',
        }
    core_ver = parsed[:3]
    if core_ver < min_v[:3]:
        return {
            'verified_baseline': baseline,
            'verified_range': v_range,
            'version_status': 'older_than_baseline',
            'warning': f'{title} 当前版本 {version} 低于已验证基线 {baseline}（要求 {v_range}），部分命令或参数可能缺失；建议升级到基线版本并运行 openedit contract-check。',
        }
    if parsed not in (parse_semver(baseline), parse_semver(spec['previous'])) and (core_ver >= max_excl[:3] or not parsed[3]):
        if check_runtime_state:
            runtime_ver = _runtime_verified_version(app_id, cli_path, state)
            runtime_parsed = parse_semver(runtime_ver)
            if runtime_parsed is not None and runtime_parsed == parsed:
                return {
                    'verified_baseline': baseline,
                    'verified_range': v_range,
                    'version_status': 'verified_runtime',
                    'warning': None,
                    'runtime_verified_version': runtime_ver,
                }
        return {
            'verified_baseline': baseline,
            'verified_range': v_range,
            'version_status': 'unverified_newer',
            'warning': f'{title} 当前版本 {version} 位于已验证范围 {v_range} 之外，建议运行 openedit contract-check 复验契约。',
        }
    return {
        'verified_baseline': baseline,
        'verified_range': v_range,
        'version_status': 'verified',
        'warning': None,
    }


def _path(value):
    if not isinstance(value, str) or not value.strip():
        return None
    path = Path(os.path.expandvars(value)).expanduser()
    return path if path.is_absolute() else None


def _tool_path(name):
    override = os.environ.get('OPENEDIT_' + name.upper())
    if override:
        path = _path(override)
        return path if path and path.is_file() else None
    located = shutil.which(name)
    if located and Path(located).is_file():
        return Path(located)
    candidate = RUNTIME / 'tools/bin' / (name + ('.exe' if os.name == 'nt' else ''))
    return candidate if candidate.is_file() else None


def _exe_suffix():
    return '.exe' if os.name == 'nt' else ''


def _resolve_pair_cli(tools_root, app_id, value):
    if app_id not in ('filmcraft', 'effectcraft'):
        raise ValueError(f'Unsupported Craft backend: {app_id}')
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{app_id} 固定 CLI 路径缺失或为空')
    relative = Path(value)
    if relative.is_absolute() or relative.drive or '..' in relative.parts:
        raise ValueError(f'{app_id} 固定 CLI 路径必须是 tools_root 内的安全相对路径: {value!r}')
    root = Path(tools_root).resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f'{app_id} 固定 CLI 路径越出 tools_root: {value!r}')
    real_relative = target.relative_to(root)
    if len(real_relative.parts) < 2 or not real_relative.parts[0].startswith(f'{app_id}-'):
        raise ValueError(f'{app_id} 固定 CLI 的真实目标必须位于 {app_id}-* 版本目录内: {target}')
    if target.name != f'{app_id}-cli{_exe_suffix()}':
        raise ValueError(f'{app_id} 固定 CLI 文件名必须是 {app_id}-cli{_exe_suffix()}: {value!r}')
    if not target.is_file():
        raise ValueError(f'{app_id} 固定 CLI 不存在: {target}')
    return target


def resolve_active_pair(tools_root, pair):
    """Validate a pinned {'filmcraft': rel, 'effectcraft': rel} pair against tools_root.

    Returns {app_id: resolved Path}. Each entry must be a safe relative path
    inside the component's own version directory with the exact CLI name, and
    the file must exist. Raises ValueError on any invalid entry.
    """
    if not isinstance(pair, dict):
        raise ValueError(f'固定版本对必须是对象: {pair!r}')
    return {
        app_id: _resolve_pair_cli(tools_root, app_id, pair.get(app_id))
        for app_id in ('filmcraft', 'effectcraft')
    }


def _workbench_craft_dir(tools_root, app_id):
    return tools_root / f'{app_id}-workbench'


def _legacy_craft_candidates(tools_root, app_id):
    cli_name = f'{app_id}-cli{_exe_suffix()}'
    workbench = _workbench_craft_dir(tools_root, app_id)
    matches = (path for folder in tools_root.glob(f'{app_id}-*') if folder != workbench
               for path in folder.rglob(cli_name))
    yield from sorted(matches, key=lambda path: _path_semver_key(path.relative_to(tools_root)), reverse=True)


def _craft_candidates(app_id, state=None):
    cli_name = f'{app_id}-cli{_exe_suffix()}'
    env_key = f'OPENEDIT_{app_id.upper()}_CLI'
    explicit = os.environ.get(env_key)
    if explicit:
        target = _path(explicit)
        if target:
            yield target
        return

    root_env = os.environ.get(f'OPENEDIT_{app_id.upper()}_ROOT')
    if root_env:
        root = _path(root_env)
        if root:
            yield root / cli_name

    tools_root = _upstream_state_path().parent
    if state is None:
        try:
            state = _read_upstream_state(tools_root / 'upstream-state.json')
        except ValueError as exc:
            state = exc
    if isinstance(state, ValueError):
        raise state

    # The release installer claims the default selection. Legacy developer
    # state retains its existing PATH precedence.
    if state.get('workbench_release') is True:
        yield resolve_active_pair(tools_root, state.get('active_pair'))[app_id]
        return

    located = shutil.which(cli_name)
    if located:
        yield Path(located)

    if 'active_pair' in state:
        resolved = resolve_active_pair(tools_root, state['active_pair'])
        yield resolved[app_id]
        return

    local = Path(os.environ.get('LOCALAPPDATA', Path.home()))
    title = 'FilmCraft' if app_id == 'filmcraft' else 'EffectCraft'
    yield from _legacy_craft_candidates(tools_root, app_id)
    for program_dir in (
        local / 'Programs' / 'ArtCraft' / title / cli_name,
        Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'ArtCraft' / title / cli_name,
        Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'ArtCraft' / title / cli_name,
    ):
        yield program_dir


def _query_cli_version(cli_path):
    try:
        proc = subprocess.run(
            [str(cli_path), '--version'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        text = (proc.stdout + ' ' + proc.stderr).strip()
        match = re.search(r'(\d+\.\d+\.\d+)', text)
        if match:
            return match.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    match = re.search(r'(\d+\.\d+\.\d+)', str(cli_path))
    return match.group(1) if match else 'unknown'


def _cached_cli_version(cli_path):
    try:
        path = Path(cli_path).resolve()
        if not path.is_file():
            return None
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _CLI_VERSION_CACHE:
        _CLI_VERSION_CACHE[key] = _query_cli_version(path)
    return _CLI_VERSION_CACHE[key]


def _effectcraft_automation_roots(extra_paths=()):
    if os.name != 'nt':
        return ['/']
    roots = []
    seen = set()
    drives = os.listdrives() if hasattr(os, 'listdrives') else ('C:\\',)
    kernel32 = getattr(ctypes, 'windll', None)
    get_drive_type = kernel32.kernel32.GetDriveTypeW if kernel32 is not None else None
    for drive in drives:
        if not os.path.isdir(drive):
            continue
        if get_drive_type is not None and get_drive_type(drive) not in (2, 3, 6):
            continue
        key = drive.casefold()
        if key not in seen:
            seen.add(key)
            roots.append(drive)
    for raw in extra_paths:
        if not raw:
            continue
        try:
            anchor = Path(raw).resolve().anchor
        except OSError:
            continue
        if anchor and os.path.isdir(anchor) and anchor.casefold() not in seen:
            seen.add(anchor.casefold())
            roots.append(anchor)
    return roots or ['C:\\']


def effectcraft_headless_mcp_args(cli_path, *, autosave=False, extra_paths=()):
    """Return EffectCraft headless MCP tail arguments compatible with the target CLI version."""
    version = _cached_cli_version(cli_path)
    parsed = parse_semver(version)
    if parsed is not None and parsed[:3] >= (0, 27, 0):
        args = ['mcp', '--headless']
        if autosave:
            args.append('--autosave')
        for root in _effectcraft_automation_roots(extra_paths):
            args.extend(['--automation-write-root', root])
        return args
    return ['mcp', '--autosave'] if autosave else ['mcp']


class CraftCliNotInstalled(ValueError):
    """Discovery completed without finding an installed Craft executable."""


def find_craft_cli(app_id):
    """Locate filmcraft-cli or effectcraft-cli executable without starting the GUI."""
    if app_id not in ('filmcraft', 'effectcraft'):
        raise ValueError(f'Unsupported Craft backend: {app_id}')
    title = 'FilmCraft' if app_id == 'filmcraft' else 'EffectCraft'
    env_key = f'OPENEDIT_{app_id.upper()}_CLI'
    explicit = os.environ.get(env_key)
    if explicit:
        target = _path(explicit)
        if target and target.is_file():
            return str(target.resolve())
        raise ValueError(f'Configured {env_key} not found: {explicit}')
    for candidate in _craft_candidates(app_id):
        if candidate and candidate.is_file():
            return str(candidate.resolve())
    raise CraftCliNotInstalled(f'{app_id}-cli not found; install ArtCraft {title} or set {env_key}')


def _detect_craft(app_id, state=None):
    title = 'FilmCraft' if app_id == 'filmcraft' else 'EffectCraft'
    gui_name = f'{app_id}{_exe_suffix()}'
    spec = VERIFIED_BASELINES[app_id]
    verified_range = _verified_range(spec)
    try:
        for candidate in _craft_candidates(app_id, state):
            if candidate and candidate.is_file():
                resolved = candidate.resolve()
                gui = resolved.with_name(gui_name)
                version = _query_cli_version(resolved)
                baseline_info = check_version_baseline(app_id, version, cli_path=resolved, state=state)
                return {
                    'id': app_id,
                    'installed': True,
                    'compatible': True,
                    'selectable': True,
                    'state': 'available',
                    'label': '可用',
                    'reason': f'已检测到开源 {title} ({version})，CLI/MCP 与明文工程就绪。',
                    'version': version,
                    'path': str(resolved),
                    'gui_path': str(gui) if gui.is_file() else None,
                    **baseline_info,
                }
    except ValueError as exc:
        return {
            'id': app_id,
            'installed': False,
            'compatible': False,
            'selectable': False,
            'state': 'invalid_active_pair',
            'label': '固定版本无效',
            'reason': f'{title} 固定版本对解析失败，已拒绝改选其他版本：{exc}',
            'version': None,
            'path': None,
            'gui_path': None,
            'verified_baseline': spec['baseline'],
            'verified_range': verified_range,
            'version_status': 'invalid_active_pair',
            'warning': str(exc),
        }
    return {
        'id': app_id,
        'installed': False,
        'compatible': False,
        'selectable': False,
        'state': 'missing',
        'label': '未安装',
        'reason': f'未检测到 {app_id}-cli；可从 GitHub storytold/{app_id} 下载便携版或设置 OPENEDIT_{app_id.upper()}_CLI。',
        'version': None,
        'path': None,
        'gui_path': None,
        'verified_baseline': spec['baseline'],
        'verified_range': verified_range,
        'version_status': 'missing',
        'warning': None,
    }


def _detect_ffmpeg():
    ffmpeg = _tool_path('ffmpeg')
    ffprobe = _tool_path('ffprobe')
    ready = bool(ffmpeg and ffprobe)
    version = None
    if ffmpeg:
        try:
            proc = subprocess.run(
                [str(ffmpeg), '-version'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            )
            first = proc.stdout.splitlines()[0] if proc.stdout else ''
            match = re.search(r'ffmpeg version (\S+)', first)
            version = match.group(1) if match else None
        except (OSError, subprocess.SubprocessError):
            pass
    return {
        'id': 'ffmpeg',
        'installed': ready,
        'compatible': ready,
        'selectable': ready,
        'state': 'available' if ready else 'missing',
        'label': '可用' if ready else '缺失',
        'reason': 'FFmpeg/FFprobe 就绪，可用于媒体探测、VFR 标准化与严格解码验收。' if ready else '缺少 ffmpeg 或 ffprobe 可执行文件。',
        'version': version,
        'path': str(ffmpeg) if ffmpeg else None,
        'ffprobe': str(ffprobe) if ffprobe else None,
    }


def detect_gpu():
    smi = shutil.which('nvidia-smi')
    if not smi:
        return {'nvidia': False, 'gpus': []}
    try:
        proc = subprocess.run(
            [smi, '--query-gpu=name,memory.total,driver_version', '--format=csv,noheader'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            gpus = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            return {'nvidia': bool(gpus), 'gpus': gpus}
    except (OSError, subprocess.SubprocessError):
        pass
    return {'nvidia': False, 'gpus': []}


def _parse_nvidia_gpu_entry(line):
    parts = [part.strip() for part in str(line or '').split(',')]
    name = parts[0] if parts and parts[0] else None
    vram_gb = None
    if len(parts) > 1:
        match = re.search(r'(\d+(?:\.\d+)?)\s*(MiB|MB|GiB|GB)\b', ','.join(parts[1:]), re.I)
        if match:
            val = float(match.group(1))
            unit = match.group(2).lower()
            vram_gb = round(val / 1024.0, 1) if unit in ('mib', 'mb') else round(val, 1)
    return name, vram_gb


def _detect_ram_gb():
    try:
        if os.name == 'nt':
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ('dwLength', ctypes.c_ulong),
                    ('dwMemoryLoad', ctypes.c_ulong),
                    ('ullTotalPhys', ctypes.c_ulonglong),
                    ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong),
                    ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong),
                    ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 1)
            return None
        if sys.platform == 'darwin':
            proc = subprocess.run(
                ['sysctl', '-n', 'hw.memsize'],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip().isdigit():
                return round(int(proc.stdout.strip()) / (1024 ** 3), 1)
            return None
        meminfo = Path('/proc/meminfo')
        if meminfo.is_file():
            for line in meminfo.read_text(encoding='utf-8', errors='replace').splitlines():
                if line.startswith('MemTotal:'):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return round(int(parts[1]) / (1024 ** 2), 1)
        if hasattr(os, 'sysconf'):
            page_size = os.sysconf('SC_PAGE_SIZE')
            phys_pages = os.sysconf('SC_PHYS_PAGES')
            if page_size > 0 and phys_pages > 0:
                return round((page_size * phys_pages) / (1024 ** 3), 1)
    except Exception:
        pass
    return None


def _detect_apple_chip():
    try:
        proc = subprocess.run(
            ['sysctl', '-n', 'machdep.cpu.brand_string'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=2,
            check=False,
        )
        brand = (proc.stdout or '').strip()
        if proc.returncode == 0 and brand:
            return brand
    except (OSError, subprocess.SubprocessError):
        pass
    return 'Apple Silicon'


def _detect_disk_free_gb(tools_dir=None):
    if tools_dir is not None:
        target = Path(os.path.expandvars(str(tools_dir))).expanduser()
    else:
        override = os.environ.get('OPENEDIT_CRAFT_TOOLS_DIR', '').strip()
        if override:
            target = Path(os.path.expandvars(override)).expanduser()
        else:
            target = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'OpenEditTools'
    probe = Path(os.path.abspath(str(target)))
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    if not probe.exists():
        probe = Path.home()
    try:
        return round(shutil.disk_usage(probe).free / (1024 ** 3), 1), str(probe)
    except OSError:
        return None, str(probe)


def detect_hardware(tools_dir=None):
    """Detect local GPU/VRAM, Apple Silicon, system RAM, and free disk space for setup guidance."""
    gpu_info = detect_gpu()
    gpus = list(gpu_info.get('gpus') or [])
    nvidia = bool(gpu_info.get('nvidia'))
    gpu_name = None
    vram_gb = None
    parsed_gpus = [_parse_nvidia_gpu_entry(line) for line in gpus]
    with_vram = [item for item in parsed_gpus if item[1] is not None]
    if with_vram:
        gpu_name, vram_gb = max(with_vram, key=lambda item: item[1])
    elif parsed_gpus:
        gpu_name, vram_gb = parsed_gpus[0]

    arch = (platform.machine() or '').lower()
    apple_silicon = sys.platform == 'darwin' and arch in ('arm64', 'aarch64')
    cpu_count = os.cpu_count() or 1
    ram_gb = _detect_ram_gb()
    disk_free_gb, disk_path = _detect_disk_free_gb(tools_dir=tools_dir)
    if apple_silicon and not gpu_name:
        gpu_name = _detect_apple_chip()

    parts = []
    if nvidia:
        label = gpu_name or 'NVIDIA 独显'
        parts.append(f'{label} ({vram_gb:.1f} GB 显存)' if vram_gb is not None else label)
    elif apple_silicon:
        label = gpu_name or 'Apple Silicon'
        parts.append(f'{label} (统一内存 {ram_gb:.0f} GB)' if ram_gb is not None else label)
    else:
        parts.append('核显 / CPU 模式')
    if ram_gb is not None and not apple_silicon:
        parts.append(f'{ram_gb:.0f} GB 内存')
    if disk_free_gb is not None:
        parts.append(f'剩余 {disk_free_gb:.1f} GB')

    return {
        'platform': sys.platform,
        'arch': arch,
        'cpu_count': cpu_count,
        'nvidia': nvidia,
        'apple_silicon': apple_silicon,
        'gpus': gpus,
        'gpu_name': gpu_name,
        'vram_gb': vram_gb,
        'ram_gb': ram_gb,
        'disk_free_gb': disk_free_gb,
        'disk_path': disk_path,
        'summary': ' · '.join(parts),
    }


def detect_backends():
    """Read-only availability inventory of open-source backends on this machine."""
    try:
        state = _read_upstream_state()
    except ValueError as exc:
        state = exc
    return {
        'filmcraft': _detect_craft('filmcraft', state),
        'effectcraft': _detect_craft('effectcraft', state),
        'ffmpeg': _detect_ffmpeg(),
    }
