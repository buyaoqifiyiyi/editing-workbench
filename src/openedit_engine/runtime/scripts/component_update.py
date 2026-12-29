"""Linked component update worker and receipt store for OpenEdit workbench upgrades.

Upgrades ONLY already-installed, workbench-managed plugins and peripheral tools to the
exact verified versions bundled with the new OpenEdit release, with staging, post-switch
verification, automatic rollback on failure, read-only offline model hash checks, and
strict isolation from cloud caches, credentials, and user customizations.
"""
import argparse
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from uuid import uuid4

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = _SCRIPTS_DIR.parents[2]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap_tools
import file_hash
from openedit_engine import __version__, api, software_detection
import runtime_common

RECEIPT_FILENAME = 'component-update.json'
LAUNCH_LOCK_NAME = 'component-update.launch.lock'
WORKER_LOCK_NAME = 'component-update.worker.lock'
MANAGED_TOOLS_FILE = '.managed-tools.json'
LINKED_UPDATE_ENV = 'OPENEDIT_LINKED_UPDATE'

_STARTUP_GRACE_SECONDS = 25.0
_MAX_RUN_SECONDS = 1800.0
_MAX_ITEMS = 40
_MAX_TEXT = 180
_WIN_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

_KNOWN_OFFICIAL_BLENDER_SKILLS_SHAS = frozenset({
    'd26a1324ab74b5e1b952b1f7d5e776231d3aae8e',  # v2.1.3
    '04fbfe6f4e93a9c9df623144e4ba64e43645a58b',  # v2.1.2
    '164b01d081a3a45920402b527c0dddb4b02a3b14',  # v2.1.1
})
_PRESERVED_PLUGIN_FILES = frozenset({
    'mcp_config.json',
    '.openedit-managed.json',
})
_PRESERVED_PLUGIN_DIRS = frozenset({
    '.magpie-library',
})
_VALID_ITEM_STATUSES = frozenset({
    'updated',
    'skipped',
    'failed',
    'rolled_back',
    'rollback_failed',
    'review',
})
_SEMVER_RE = re.compile(r'^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$')
_VERSION_IN_TEXT_RE = re.compile(r'v?(\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.-]+)?)')


def receipt_path(engine_dir):
    return Path(engine_dir).resolve() / RECEIPT_FILENAME


def _worker_lock_path(engine_dir):
    return Path(engine_dir).resolve() / WORKER_LOCK_NAME


def _launch_lock_path(engine_dir):
    return Path(engine_dir).resolve() / LAUNCH_LOCK_NAME


def _managed_tools_path(tools_dir):
    return Path(tools_dir).resolve() / MANAGED_TOOLS_FILE


def record_managed_tool(tools_dir, tool_id, *, installer, package, version=None):
    """Record minimal non-secret ownership metadata for a workbench-installed CLI tool."""
    path = _managed_tools_path(tools_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, ValueError):
            data = {}
    tools = data.get('tools') if isinstance(data.get('tools'), dict) else {}
    tools[str(tool_id)] = {
        'managed_by': 'openedit-workbench',
        'installer': str(installer),
        'package': str(package),
        'version': str(version) if version else None,
        'updated_at': round(time.time(), 3),
    }
    data['schema_version'] = 1
    data['tools'] = tools
    runtime_common.write_json_atomic(path, data)


def _read_managed_tools(tools_dir):
    path = _managed_tools_path(tools_dir)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        tools = data.get('tools') if isinstance(data, dict) else None
        return tools if isinstance(tools, dict) else {}
    except (OSError, ValueError):
        return {}


def _trim(value, limit=_MAX_TEXT):
    if value is None:
        return None
    text = str(value).strip().replace('\r', ' ').replace('\n', ' ')
    return text[:limit] if len(text) > limit else text


def parse_version_key(raw):
    """Parse semver-like versions into a comparable tuple (major, minor, patch, is_stable, prerelease)."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    parsed = software_detection.parse_semver(cleaned)
    if parsed is not None:
        return parsed
    m = _SEMVER_RE.fullmatch(cleaned)
    if not m:
        return None
    major = int(m.group(1))
    minor = int(m.group(2) or 0)
    patch = int(m.group(3) or 0)
    pre = m.group(4) or ''
    if not pre:
        return (major, minor, patch, 1, ())
    parts = tuple((0, int(tok)) if tok.isdigit() else (1, tok) for tok in pre.split('.'))
    return (major, minor, patch, 0, parts)


def compare_versions(current, target):
    """Return -1 if current < target, 0 if equal, 1 if current > target, None if incomparable."""
    cur_k = parse_version_key(current)
    tgt_k = parse_version_key(target)
    if cur_k is None or tgt_k is None:
        return None
    if cur_k < tgt_k:
        return -1
    if cur_k > tgt_k:
        return 1
    return 0


def _is_within(path, root):
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def _is_link_or_junction(path):
    p = Path(path)
    try:
        return bool(p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()))
    except OSError:
        return False


def _has_link_in_chain(path, stop_root):
    """Return True if path or any parent up to (excluding) stop_root is a symlink/junction."""
    cur = Path(path)
    root = Path(stop_root)
    try:
        rel = cur.relative_to(root)
    except ValueError:
        return _is_link_or_junction(cur)
    probe = root
    for part in rel.parts:
        probe = probe / part
        if _is_link_or_junction(probe):
            return True
    return False


def _is_external_link(path, allowed_root):
    p = Path(path)
    if _has_link_in_chain(p, allowed_root):
        return True
    return not _is_within(p, allowed_root)


def _unique_sibling_path(target, label, run_id):
    t = Path(target)
    prefix = f'.{t.name}.{label}.{str(run_id or "")[:8]}'
    for _ in range(16):
        cand = t.with_name(f'{prefix}.{uuid4().hex[:8]}')
        if not cand.exists() and not _is_link_or_junction(cand):
            return cand
    raise OSError(f'Unable to allocate unique sibling path for {t.name}')


def _normalize_git_repo_url(url):
    text = str(url or '').strip()
    if not text:
        return ''
    if text.startswith('git@github.com:'):
        text = 'https://github.com/' + text[len('git@github.com:'):]
    elif text.startswith('ssh://git@github.com/'):
        text = 'https://github.com/' + text[len('ssh://git@github.com/'):]
    low = text.replace('\\', '/').rstrip('/')
    if low.lower().endswith('.git'):
        low = low[:-4]
    if low.lower().startswith(('http://', 'https://')):
        return low.lower()
    try:
        return os.path.normcase(str(Path(text).resolve())).replace('\\', '/').rstrip('/')
    except OSError:
        return low.lower()


def _classify_error(exc):
    """Map exceptions to short, safe Chinese reason strings without leaking secrets or private paths."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return '执行超时，已保留原版本'
    msg = str(exc or '')
    low = msg.lower()
    if 'mismatch' in low or 'sha-256' in low or 'sha256' in low or 'checksum' in low:
        return '校验和不匹配，已保留原版本'
    if 'not found in path' in low or 'filenotfounderror' in low:
        return '缺少所需安装工具（npm / git / uv），已跳过'
    if 'ssl' in low or 'tls' in low or 'eof' in low or 'connection' in low or 'timed out' in low or 'network' in low:
        return '网络连接异常，已保留原版本'
    if 'permission' in low or 'access is denied' in low or 'winerror 5' in low or 'winerror 32' in low:
        return '目标目录正被占用或无写入权限，已保留原版本'
    if 'busy' in low or 'lock' in low:
        return '另一项安装或更新任务正在运行，请稍后重试'
    return '升级过程发生异常，已保留原版本'


def _make_item(
    item_id,
    label,
    category,
    status,
    reason,
    *,
    from_version=None,
    to_version=None,
    download_bytes=None,
):
    if status not in _VALID_ITEM_STATUSES:
        raise ValueError(f'Invalid item status: {status}')
    dl_mb = round(download_bytes / (1024 * 1024), 1) if isinstance(download_bytes, int) and download_bytes > 0 else None
    return {
        'id': _trim(item_id, 64),
        'label': _trim(label, 80),
        'category': _trim(category, 32),
        'from_version': _trim(from_version, 64),
        'to_version': _trim(to_version, 64),
        'status': status,
        'reason': _trim(reason, _MAX_TEXT),
        'download_bytes': int(download_bytes) if isinstance(download_bytes, int) and download_bytes > 0 else None,
        'download_mb': dl_mb,
    }


def _summarize_items(items):
    counts = {k: 0 for k in ('updated', 'skipped', 'failed', 'rolled_back', 'rollback_failed', 'review')}
    for item in items:
        st = item.get('status')
        if st in counts:
            counts[st] += 1
    return counts


def _overall_status(summary):
    if summary['rollback_failed'] > 0:
        return 'failed'
    if summary['failed'] > 0 or summary['rolled_back'] > 0 or summary['review'] > 0:
        return 'partial'
    return 'completed'


def _build_summary_message(status, summary):
    if status == 'running':
        return '正在核对并更新已安装的受管插件与外围工具...'
    parts = []
    if summary['updated']:
        parts.append(f'已更新 {summary["updated"]} 项')
    if summary['skipped']:
        parts.append(f'跳过 {summary["skipped"]} 项')
    if summary['review']:
        parts.append(f'待核对 {summary["review"]} 项')
    if summary['rolled_back']:
        parts.append(f'失败回退 {summary["rolled_back"]} 项')
    if summary['failed']:
        parts.append(f'失败保留旧版 {summary["failed"]} 项')
    if summary['rollback_failed']:
        parts.append(f'回退异常 {summary["rollback_failed"]} 项（已保留备份）')
    joined = '，'.join(parts) if parts else '无需更新的已装组件'
    if status == 'completed':
        return f'组件联动同步完成：{joined}。'
    if status == 'partial':
        return f'组件联动同步部分完成：{joined}。'
    return f'组件联动同步未完全成功：{joined}。'


def _sanitize_receipt(raw):
    if not isinstance(raw, dict):
        return None
    items_in = raw.get('items') if isinstance(raw.get('items'), list) else []
    items = []
    for entry in items_in[:_MAX_ITEMS]:
        if not isinstance(entry, dict):
            continue
        st = entry.get('status')
        if st not in _VALID_ITEM_STATUSES:
            continue
        dl_b = entry.get('download_bytes')
        dl_b = int(dl_b) if isinstance(dl_b, int) and dl_b > 0 else None
        dl_m = entry.get('download_mb')
        if dl_m is None and dl_b is not None:
            dl_m = round(dl_b / (1024 * 1024), 1)
        items.append({
            'id': _trim(entry.get('id'), 64) or 'unknown',
            'label': _trim(entry.get('label'), 80) or '组件',
            'category': _trim(entry.get('category'), 32) or 'tool',
            'from_version': _trim(entry.get('from_version'), 64),
            'to_version': _trim(entry.get('to_version'), 64),
            'status': st,
            'reason': _trim(entry.get('reason'), _MAX_TEXT) or '',
            'download_bytes': dl_b,
            'download_mb': dl_m if isinstance(dl_m, (int, float)) else None,
        })
    summary = _summarize_items(items)
    status = raw.get('status')
    if status not in ('running', 'completed', 'partial', 'failed'):
        status = 'failed'
    return {
        'schema_version': 1,
        'run_id': _trim(raw.get('run_id'), 64),
        'workbench_version': _trim(raw.get('workbench_version'), 40),
        'from_version': _trim(raw.get('from_version'), 40),
        'trigger': _trim(raw.get('trigger'), 32),
        'status': status,
        'started_at': raw.get('started_at') if isinstance(raw.get('started_at'), (int, float)) else None,
        'updated_at': raw.get('updated_at') if isinstance(raw.get('updated_at'), (int, float)) else None,
        'finished_at': raw.get('finished_at') if isinstance(raw.get('finished_at'), (int, float)) else None,
        'message': _trim(raw.get('message'), _MAX_TEXT) or _build_summary_message(status, summary),
        'summary': summary,
        'items': items,
    }


def read_receipt(engine_dir, *, current_version=None):
    """Read and sanitize the latest persisted component-update receipt; recover stale running state."""
    path = receipt_path(engine_dir)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    sanitized = _sanitize_receipt(raw)
    if sanitized is None:
        return None
    if sanitized['status'] == 'running':
        now = time.time()
        updated_at = sanitized.get('updated_at') or sanitized.get('started_at') or 0.0
        worker_busy = runtime_common.is_file_locked(_worker_lock_path(engine_dir))
        in_grace = (now - updated_at) <= _STARTUP_GRACE_SECONDS
        if not worker_busy and not in_grace:
            rec_ver = sanitized.get('workbench_version')
            ver_cmp = compare_versions(rec_ver, current_version) if (current_version and rec_ver) else None
            version_stale = bool(ver_cmp == -1)
            timed_out = (now - updated_at) > _MAX_RUN_SECONDS
            crashed = True
            if version_stale or timed_out or crashed:
                sanitized['status'] = 'failed'
                sanitized['finished_at'] = now
                sanitized['updated_at'] = now
                sanitized['message'] = (
                    '检测到旧版本的未完成联动记录，已标记结束。'
                    if version_stale else '上次组件联动更新未正常结束（进程中断或超时），已保留已完成项与旧版备份。'
                )
                try:
                    runtime_common.write_json_atomic(path, sanitized)
                except OSError:
                    pass
    return sanitized


def _write_receipt_if_owned(engine_dir, payload, expected_run_id):
    path = receipt_path(engine_dir)
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(existing, dict) and existing.get('run_id') and existing.get('run_id') != expected_run_id:
                return False
        except (OSError, ValueError):
            pass
    runtime_common.write_json_atomic(path, _sanitize_receipt(payload))
    return True


def _transactional_dir_swap(stage_dir, target_dir, verify_fn, *, run_id):
    """Atomically replace target_dir with stage_dir, verify in place, and rollback on any failure.

    Returns tuple (outcome, reason) where outcome is one of:
    'updated', 'failed', 'rolled_back', 'rollback_failed'.
    """
    stage = Path(stage_dir)
    target = Path(target_dir)
    try:
        backup = _unique_sibling_path(target, 'rollback', run_id)
    except OSError as exc:
        return 'failed', _classify_error(exc)

    had_target = target.exists()
    if had_target:
        try:
            target.rename(backup)
        except OSError as exc:
            return 'failed', _classify_error(exc)

    try:
        stage.rename(target)
    except OSError as exc:
        if had_target and backup.exists() and not target.exists():
            try:
                backup.rename(target)
                return 'failed', _classify_error(exc)
            except OSError:
                return 'rollback_failed', '切换失败且恢复旧版目录失败，旧版备份已保留'
        return 'failed', _classify_error(exc)

    try:
        verify_fn(target)
    except Exception:
        try:
            failed_copy = _unique_sibling_path(target, 'failed', run_id)
            target.rename(failed_copy)
            if had_target and backup.exists():
                backup.rename(target)
                try:
                    bootstrap_tools._rmtree_force(failed_copy)
                except OSError:
                    pass
                return 'rolled_back', '新版本切换后自检未通过，已自动回退至旧版'
            try:
                bootstrap_tools._rmtree_force(failed_copy)
            except OSError:
                pass
            return 'failed', '新版本切换后自检未通过'
        except OSError:
            return 'rollback_failed', '新版本自检未通过且自动回退失败，旧版备份已保留'

    if backup.exists():
        try:
            bootstrap_tools._rmtree_force(backup)
        except OSError:
            pass
    return 'updated', '已升级并通过自检'


def _copy_preserved_extras(src_dir, dst_dir, managed_names):
    """Preserve user-added files/directories in src_dir that are not part of managed_names."""
    for child in Path(src_dir).iterdir():
        if child.name in managed_names:
            continue
        dest = Path(dst_dir) / child.name
        if dest.exists():
            continue
        if child.is_dir():
            shutil.copytree(child, dest, symlinks=True)
        else:
            shutil.copy2(child, dest)


def _extract_version_from_cli(cmd, *, env=None, timeout=15):
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
            check=False,
            creationflags=_WIN_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    out = (proc.stdout or proc.stderr or '').strip()
    for line in out.splitlines():
        m = _VERSION_IN_TEXT_RE.search(line)
        if m:
            return m.group(1)
    return None


def _update_managed_extension_template(entry, plugins_root, run_id):
    """Update only managed template files of an already-installed extension, preserving configs/secrets."""
    import extensions

    ext_id = entry['id']
    label = f"{entry.get('display_name') or ext_id}（插件模板）"
    target = plugins_root / entry['plugin_dir']
    manifest_path = target / 'plugin.json'
    if not target.is_dir() or not manifest_path.is_file():
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', '未安装，保持原状', to_version=entry.get('version'))
    if _is_external_link(target, plugins_root):
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', '指向外部目录，已跳过', to_version=entry.get('version'))
    marker = extensions._read_managed_marker(target)
    if not marker or marker.get('managed_by') != 'openedit-workbench' or marker.get('id') != ext_id:
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', '非工作台托管目录，已跳过', to_version=entry.get('version'))

    try:
        cur_ver = str(json.loads(manifest_path.read_text(encoding='utf-8')).get('version') or '').strip()
    except (OSError, ValueError):
        cur_ver = ''
    target_ver = str(entry.get('version') or '').strip()
    cmp_val = compare_versions(cur_ver, target_ver)
    if cmp_val is None:
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', '无法识别当前插件版本，已跳过', from_version=cur_ver or None, to_version=target_ver)
    if cmp_val >= 0:
        reason = '已是目标版本' if cmp_val == 0 else '本机版本高于目标基线，已跳过'
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', reason, from_version=cur_ver, to_version=target_ver)

    src_template = (api.RUNTIME / entry['template_dir']).resolve()
    if not (src_template / 'plugin.json').is_file():
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'failed', '缺少内置插件模板，已保留旧版', from_version=cur_ver, to_version=target_ver)

    stage_root = Path(tempfile.mkdtemp(prefix=f'.stage-ext-{ext_id}-', dir=str(plugins_root)))
    try:
        stage = stage_root / entry['plugin_dir']
        shutil.copytree(target, stage, symlinks=True)
        for root_str, dirs, files in os.walk(src_template):
            rel_root = Path(root_str).relative_to(src_template)
            if rel_root.parts and rel_root.parts[0] in _PRESERVED_PLUGIN_DIRS:
                continue
            dst_root = stage / rel_root
            if _has_link_in_chain(dst_root, stage):
                return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', '插件内部存在符号链接，已跳过保护外部文件', from_version=cur_ver, to_version=target_ver)
            dst_root.mkdir(parents=True, exist_ok=True)
            for fname in files:
                if rel_root == Path('.') and fname in _PRESERVED_PLUGIN_FILES:
                    continue
                dst_file = dst_root / fname
                if _is_link_or_junction(dst_file):
                    return _make_item(f'ext:{ext_id}', label, 'plugin', 'skipped', '插件内部存在符号链接，已跳过保护外部文件', from_version=cur_ver, to_version=target_ver)
                shutil.copy2(Path(root_str) / fname, dst_file)
        extensions._write_managed_marker(stage, ext_id, target_ver)

        def _verify_plugin(active_dir):
            meta = json.loads((active_dir / 'plugin.json').read_text(encoding='utf-8'))
            if str(meta.get('version') or '').strip() != target_ver:
                raise RuntimeError('Plugin version mismatch after swap')
            m = extensions._read_managed_marker(active_dir)
            if not m or m.get('id') != ext_id:
                raise RuntimeError('Managed marker missing after swap')

        outcome, reason = _transactional_dir_swap(stage, target, _verify_plugin, run_id=run_id)
        return _make_item(f'ext:{ext_id}', label, 'plugin', outcome, reason, from_version=cur_ver, to_version=target_ver)
    except Exception as exc:
        return _make_item(f'ext:{ext_id}', label, 'plugin', 'failed', _classify_error(exc), from_version=cur_ver, to_version=target_ver)
    finally:
        if stage_root.exists():
            bootstrap_tools._rmtree_force(stage_root)


def _update_hyperframes(tools_root, env, run_id):
    entry = bootstrap_tools.CATALOG_BY_ID['hyperframes']
    label = entry.get('display_name') or 'HyperFrames'
    hf_pkg_spec, gsap_pkg_spec = entry['packages'][0], entry['packages'][1]
    target_hf = hf_pkg_spec.split('@')[-1]
    target_gsap = gsap_pkg_spec.split('@')[-1]
    target_label = f'{target_hf} / GSAP {target_gsap}'

    if os.environ.get('OPENEDIT_HYPERFRAMES_CLI', '').strip():
        return _make_item('hyperframes', label, 'tool', 'skipped', '检测到外部环境变量覆盖，已跳过', to_version=target_label)
    target = tools_root / 'hyperframes'
    hf_pkg_json = target / 'node_modules' / 'hyperframes' / 'package.json'
    gsap_pkg_json = target / 'node_modules' / 'gsap' / 'package.json'
    hf_mjs = target / 'node_modules' / 'hyperframes' / 'bin' / 'hyperframes.mjs'
    gsap_min = target / 'node_modules' / 'gsap' / 'dist' / 'gsap.min.js'
    if not (target.is_dir() and hf_pkg_json.is_file() and gsap_pkg_json.is_file() and hf_mjs.is_file() and gsap_min.is_file()):
        return _make_item('hyperframes', label, 'tool', 'skipped', '未在托管目录安装，保持原状', to_version=target_label)
    if _is_external_link(target, tools_root):
        return _make_item('hyperframes', label, 'tool', 'skipped', '指向外部目录，已跳过', to_version=target_label)

    try:
        cur_hf = str(json.loads(hf_pkg_json.read_text(encoding='utf-8')).get('version') or '').strip()
        cur_gsap = str(json.loads(gsap_pkg_json.read_text(encoding='utf-8')).get('version') or '').strip()
    except (OSError, ValueError):
        return _make_item('hyperframes', label, 'tool', 'skipped', '无法读取当前版本，已跳过', to_version=target_label)
    cur_label = f'{cur_hf} / GSAP {cur_gsap}'
    cmp_hf = compare_versions(cur_hf, target_hf)
    cmp_gsap = compare_versions(cur_gsap, target_gsap)
    if cmp_hf is None or cmp_gsap is None:
        return _make_item('hyperframes', label, 'tool', 'skipped', '版本格式不可比，已跳过', from_version=cur_label, to_version=target_label)
    if cmp_hf >= 0 and cmp_gsap >= 0:
        reason = '已是目标版本' if (cmp_hf == 0 and cmp_gsap == 0) else '本机版本高于目标基线，已跳过'
        return _make_item('hyperframes', label, 'tool', 'skipped', reason, from_version=cur_label, to_version=target_label)
    if cmp_hf > 0 or cmp_gsap > 0:
        return _make_item('hyperframes', label, 'tool', 'skipped', '本机含更高版本包，避免降级已跳过', from_version=cur_label, to_version=target_label)

    node_bin = shutil.which('node')
    if not node_bin:
        return _make_item('hyperframes', label, 'tool', 'failed', '未检测到 Node.js，已保留旧版', from_version=cur_label, to_version=target_label)

    stage_root = Path(tempfile.mkdtemp(prefix='.stage-hf-', dir=str(tools_root)))
    try:
        stage_hf = stage_root / 'hyperframes'
        bootstrap_tools._install_npm_hyperframes(
            entry, stage_root, env=env, ignore_scripts=True, capture_output=True, timeout=300,
        )
        # Preserve any extra non-managed files in the existing hyperframes directory
        _copy_preserved_extras(target, stage_hf, {'node_modules', 'package.json', 'package-lock.json'})

        def _verify_hf(active_dir):
            h_meta = json.loads((active_dir / 'node_modules' / 'hyperframes' / 'package.json').read_text(encoding='utf-8'))
            g_meta = json.loads((active_dir / 'node_modules' / 'gsap' / 'package.json').read_text(encoding='utf-8'))
            if h_meta.get('version') != target_hf or g_meta.get('version') != target_gsap:
                raise RuntimeError('HyperFrames/GSAP package version mismatch')
            cli_ver = _extract_version_from_cli(
                [node_bin, str(active_dir / 'node_modules' / 'hyperframes' / 'bin' / 'hyperframes.mjs'), '--version'],
                env=env, timeout=20,
            )
            if cli_ver != target_hf:
                raise RuntimeError(f'HyperFrames CLI self-check mismatch: {cli_ver}')

        _verify_hf(stage_hf)
        outcome, reason = _transactional_dir_swap(stage_hf, target, _verify_hf, run_id=run_id)
        return _make_item('hyperframes', label, 'tool', outcome, reason, from_version=cur_label, to_version=target_label)
    except Exception as exc:
        return _make_item('hyperframes', label, 'tool', 'failed', _classify_error(exc), from_version=cur_label, to_version=target_label)
    finally:
        if stage_root.exists():
            bootstrap_tools._rmtree_force(stage_root)


def _update_blender_skills(tools_root, env, run_id):
    entry = bootstrap_tools.CATALOG_BY_ID['blender_skills']
    label = entry.get('display_name') or 'Blender Skills'
    target_tag = entry.get('git_tag') or ''
    target_rev = entry.get('pinned_revision') or ''
    target_label = f'{target_tag} ({target_rev[:8]})' if target_tag and target_rev else target_rev[:8]

    if os.environ.get('OPENEDIT_BLENDER_SKILLS_DIR', '').strip():
        return _make_item('blender_skills', label, 'tool', 'skipped', '检测到外部环境变量覆盖，已跳过', to_version=target_label)
    target = tools_root / entry['target_dir']
    if not target.is_dir():
        return _make_item('blender_skills', label, 'tool', 'skipped', '未在托管目录安装，保持原状', to_version=target_label)
    if _is_external_link(target, tools_root):
        return _make_item('blender_skills', label, 'tool', 'skipped', '指向外部目录，已跳过', to_version=target_label)
    if not target_rev or not target_tag:
        return _make_item('blender_skills', label, 'tool', 'skipped', '当前版本未锁定目标提交，已跳过')

    git_bin = shutil.which('git')
    if not git_bin or not (target / '.git').exists():
        return _make_item('blender_skills', label, 'tool', 'skipped', '非 Git 托管目录或缺少 Git，已跳过', to_version=target_label)

    try:
        origin = subprocess.run(
            [git_bin, '-C', str(target), 'remote', 'get-url', 'origin'],
            capture_output=True, text=True, timeout=10, check=True, creationflags=_WIN_NO_WINDOW,
        ).stdout.strip()
        expected_origin = _normalize_git_repo_url(entry.get('repo_url'))
        if not expected_origin or _normalize_git_repo_url(origin) != expected_origin:
            return _make_item('blender_skills', label, 'tool', 'skipped', '自定义仓库源，已跳过保护本地内容', to_version=target_label)
        dirty = subprocess.run(
            [git_bin, '-C', str(target), 'status', '--porcelain'],
            capture_output=True, text=True, timeout=10, check=True, creationflags=_WIN_NO_WINDOW,
        ).stdout.strip()
        if dirty:
            return _make_item('blender_skills', label, 'tool', 'skipped', '存在本地未提交改动，已跳过保留原仓库', to_version=target_label)
        cur_sha = subprocess.run(
            [git_bin, '-C', str(target), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, timeout=10, check=True, creationflags=_WIN_NO_WINDOW,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return _make_item('blender_skills', label, 'tool', 'failed', _classify_error(exc), to_version=target_label)

    cur_ver = None
    pkg_json = target / 'package.json'
    if pkg_json.is_file():
        try:
            cur_ver = str(json.loads(pkg_json.read_text(encoding='utf-8')).get('version') or '').strip()
        except (OSError, ValueError):
            cur_ver = None
    cur_label = f'v{cur_ver} ({cur_sha[:8]})' if cur_ver else cur_sha[:8]

    if cur_sha == target_rev:
        return _make_item('blender_skills', label, 'tool', 'skipped', '已是目标版本', from_version=cur_label, to_version=target_label)

    cmp_ver = compare_versions(cur_ver, target_tag) if cur_ver else None
    if cmp_ver is not None and cmp_ver > 0:
        return _make_item('blender_skills', label, 'tool', 'skipped', '本机版本高于目标基线，已跳过', from_version=cur_label, to_version=target_label)

    # Protect repositories with unknown local commits (only allow known full verified SHAs or strict remote-tracked commits)
    is_known_official = cur_sha in _KNOWN_OFFICIAL_BLENDER_SKILLS_SHAS
    if not is_known_official:
        has_origin_main = subprocess.run(
            [git_bin, '-C', str(target), 'rev-parse', '--verify', 'refs/remotes/origin/main'],
            capture_output=True, text=True, timeout=10, check=False, creationflags=_WIN_NO_WINDOW,
        )
        ahead_proc = subprocess.run(
            [git_bin, '-C', str(target), 'rev-list', '--count', 'refs/remotes/origin/main..HEAD'],
            capture_output=True, text=True, timeout=10, check=False, creationflags=_WIN_NO_WINDOW,
        ) if has_origin_main.returncode == 0 else None
        if ahead_proc is None or ahead_proc.returncode != 0 or ahead_proc.stdout.strip() != '0':
            return _make_item('blender_skills', label, 'tool', 'skipped', '检测到非官方本地提交，已跳过保护自定义仓库', from_version=cur_label, to_version=target_label)

    stage_root = Path(tempfile.mkdtemp(prefix='.stage-bs-', dir=str(tools_root)))
    try:
        bootstrap_tools._install_git_clone(entry, stage_root)
        stage_dir = stage_root / entry['target_dir']

        def _verify_bs(active_dir):
            actual = subprocess.run(
                [git_bin, '-C', str(active_dir), 'rev-parse', 'HEAD'],
                capture_output=True, text=True, timeout=10, check=True, creationflags=_WIN_NO_WINDOW,
            ).stdout.strip()
            if actual != target_rev:
                raise RuntimeError('Blender Skills revision mismatch after swap')
            for rel in (
                'skills/blender-core/SKILL.md',
                'skills/blender-core/scripts/env_report.py',
                'skills/blender-lighting-lookdev/scripts/turntable.py',
            ):
                if not (active_dir / rel).is_file():
                    raise RuntimeError(f'Missing expected file: {rel}')

        _verify_bs(stage_dir)
        outcome, reason = _transactional_dir_swap(stage_dir, target, _verify_bs, run_id=run_id)
        return _make_item('blender_skills', label, 'tool', outcome, reason, from_version=cur_label, to_version=target_label)
    except Exception as exc:
        return _make_item('blender_skills', label, 'tool', 'failed', _classify_error(exc), from_version=cur_label, to_version=target_label)
    finally:
        if stage_root.exists():
            bootstrap_tools._rmtree_force(stage_root)


def _uv_tool_dirs(uv_bin, env):
    try:
        t_dir = subprocess.run(
            [uv_bin, 'tool', 'dir'],
            env=env, capture_output=True, text=True, timeout=15, check=True, creationflags=_WIN_NO_WINDOW,
        ).stdout.strip()
        b_dir = subprocess.run(
            [uv_bin, 'tool', 'dir', '--bin'],
            env=env, capture_output=True, text=True, timeout=15, check=True, creationflags=_WIN_NO_WINDOW,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None, None
    return (Path(t_dir).resolve(), Path(b_dir).resolve()) if t_dir and b_dir else (None, None)


def _read_uv_receipt_entrypoints(tool_env_dir):
    receipt = Path(tool_env_dir) / 'uv-receipt.toml'
    if not receipt.is_file():
        return None
    try:
        parsed = tomllib.loads(receipt.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    tool_tbl = parsed.get('tool') if isinstance(parsed, dict) else None
    eps = tool_tbl.get('entrypoints') if isinstance(tool_tbl, dict) else None
    if not isinstance(eps, list):
        return []
    out = []
    for item in eps:
        if isinstance(item, dict) and item.get('install-path'):
            out.append({
                'name': str(item.get('name') or ''),
                'path': Path(str(item['install-path'])),
                'from': str(item.get('from') or ''),
            })
    return out


def _read_venv_package_version(venv_dir, package_name):
    pkg_low = package_name.lower().replace('_', '-')
    site_dirs = [Path(venv_dir) / 'Lib' / 'site-packages', *Path(venv_dir).glob('lib/python*/site-packages')]
    existing = [str(p) for p in site_dirs if p.is_dir()]
    if not existing:
        return None
    for dist in distributions(path=existing):
        name = (dist.metadata.get('Name') or '').lower().replace('_', '-')
        if name == pkg_low:
            return str(dist.version)
    return None


def _backup_entrypoint(src_path, dst_path):
    """Backup an executable or symlink entrypoint without dereferencing symlinks."""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if src_path.is_symlink():
        os.symlink(os.readlink(src_path), dst_path)
    elif src_path.is_file():
        shutil.copy2(src_path, dst_path)


def _restore_entrypoint(backup_path, target_path):
    if target_path.exists() or target_path.is_symlink():
        target_path.unlink()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    if backup_path.is_symlink():
        os.symlink(os.readlink(backup_path), target_path)
    elif backup_path.is_file():
        shutil.copy2(backup_path, target_path)


def _validate_uv_entrypoints(receipt_eps, pkg, tool_env, uv_bin_dir, exe_name, *, require_existing=False):
    """Validate non-empty uv receipt entrypoints belong strictly to pkg inside uv_bin_dir."""
    if not isinstance(receipt_eps, list) or not receipt_eps:
        return None, 'uv 入口清单为空或损坏，已跳过'
    pkg_norm = pkg.lower().replace('_', '-')
    bin_root_res = Path(uv_bin_dir).resolve()
    primary_key = os.path.normcase(str(bin_root_res / exe_name))
    owned = []
    seen_primary = False
    for ep in receipt_eps:
        if not isinstance(ep, dict):
            return None, 'uv 入口记录格式异常，已跳过'
        ep_name = str(ep.get('name') or '').strip()
        ep_from = str(ep.get('from') or '').strip()
        ep_path = ep.get('path')
        if not ep_name or not ep_from or not isinstance(ep_path, Path):
            return None, 'uv 入口缺少归属信息，已跳过保护外部命令'
        if ep_from.lower().replace('_', '-') != pkg_norm:
            return None, '入口归属不匹配，已跳过保护外部命令'
        if _is_link_or_junction(ep_path.parent) or ep_path.parent.resolve() != bin_root_res:
            return None, '入口位于受管目录外，已跳过'
        if _is_link_or_junction(ep_path) and not _is_within(ep_path, tool_env):
            return None, '入口软链接指向外部目标，已跳过'
        if require_existing and not (ep_path.exists() or _is_link_or_junction(ep_path)):
            return None, '缺少已声明的可执行入口'
        ep_res = bin_root_res / ep_path.name
        if os.path.normcase(str(ep_res)) == primary_key:
            seen_primary = True
        owned.append(ep_path)
    if not seen_primary:
        return None, '未声明受管主入口，已跳过保护外部命令'
    return owned, None


def _update_uv_or_venv_tool(entry, plugins_root, tools_root, env, run_id):
    import extensions

    ext_id = entry['id']
    pkg = entry['package']
    target_ver = str(entry.get('pinned_version') or '').strip()
    label = f'{pkg}（本地 CLI）'
    if not target_ver:
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '未配置锁定版本，已跳过')

    env_override_var = 'OPENEDIT_GFLOW_CLI' if ext_id == 'gflow' else ('OPENEDIT_COLAB_CLI' if ext_id == 'colab' else '')
    if env_override_var and os.environ.get(env_override_var, '').strip():
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '检测到外部环境变量覆盖，已跳过', to_version=target_ver)

    cli_name = 'gflow' if ext_id == 'gflow' else ('colab' if ext_id == 'colab' else pkg)
    ver_arg = '--version' if ext_id == 'gflow' else 'version'
    exe_name = f'{cli_name}.exe' if os.name == 'nt' else cli_name

    # Check ownership: managed plugin OR managed tools ownership record OR managed venv under tools/venvs/<pkg>
    ext_dir = plugins_root / entry['plugin_dir']
    marker = extensions._read_managed_marker(ext_dir) if ext_dir.is_dir() else None
    has_managed_plugin = bool(marker and marker.get('managed_by') == 'openedit-workbench' and marker.get('id') == ext_id)
    managed_tools = _read_managed_tools(tools_root)
    has_tool_record = bool((managed_tools.get(ext_id) or {}).get('managed_by') == 'openedit-workbench')

    venv_dir = tools_root / 'venvs' / pkg
    venv_bin = venv_dir / ('Scripts' if os.name == 'nt' else 'bin') / exe_name
    if venv_dir.is_dir() and venv_bin.is_file():
        if _is_external_link(venv_dir, tools_root) or _is_external_link(venv_bin, venv_dir):
            return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '指向外部目录，已跳过', to_version=target_ver)
        cur_ver = _read_venv_package_version(venv_dir, pkg) or _extract_version_from_cli([str(venv_bin), ver_arg], env=env)
        cmp_val = compare_versions(cur_ver, target_ver)
        if cmp_val is None:
            return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '无法识别当前版本，已跳过', from_version=cur_ver, to_version=target_ver)
        if cmp_val >= 0:
            reason = '已是目标版本' if cmp_val == 0 else '本机版本高于目标基线，已跳过'
            return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', reason, from_version=cur_ver, to_version=target_ver)

        # Phase 1: create complete backup BEFORE touching existing venv_dir
        try:
            backup = _unique_sibling_path(venv_dir, 'rollback', run_id)
            shutil.copytree(venv_dir, backup, symlinks=True)
        except Exception as exc:
            try:
                if 'backup' in locals() and backup.exists():
                    bootstrap_tools._rmtree_force(backup)
            except OSError:
                pass
            return _make_item(f'runtime:{ext_id}', label, 'runtime', 'failed', _classify_error(exc), from_version=cur_ver, to_version=target_ver)

        # Phase 2: in-place upgrade + strict metadata and CLI verification, rollback on failure
        try:
            venv_py = venv_dir / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
            proc = subprocess.run(
                [str(venv_py), '-I', '-m', 'pip', 'install', f'{pkg}=={target_ver}'],
                env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
                timeout=300, check=False, creationflags=_WIN_NO_WINDOW,
            )
            if proc.returncode != 0:
                raise RuntimeError('pip install failed')
            new_ver = _read_venv_package_version(venv_dir, pkg)
            cli_ver = _extract_version_from_cli([str(venv_bin), ver_arg], env=env) if venv_bin.is_file() else None
            if new_ver != target_ver or cli_ver != target_ver:
                raise RuntimeError(f'Version mismatch after pip update: {new_ver} / {cli_ver}')
        except Exception:
            try:
                failed_dir = _unique_sibling_path(venv_dir, 'failed', run_id)
                if venv_dir.exists():
                    venv_dir.rename(failed_dir)
                backup.rename(venv_dir)
                try:
                    if failed_dir.exists():
                        bootstrap_tools._rmtree_force(failed_dir)
                except OSError:
                    pass
                return _make_item(f'runtime:{ext_id}', label, 'runtime', 'rolled_back', '升级或自检失败，已自动回退至旧版', from_version=cur_ver, to_version=target_ver)
            except OSError:
                return _make_item(f'runtime:{ext_id}', label, 'runtime', 'rollback_failed', '升级失败且回退异常，已保留旧版备份', from_version=cur_ver, to_version=target_ver)

        # Phase 3: record & best-effort cleanup (never triggers rollback)
        try:
            record_managed_tool(tools_root, ext_id, installer='venv_pip', package=pkg, version=target_ver)
        except OSError:
            pass
        try:
            if backup.exists():
                bootstrap_tools._rmtree_force(backup)
        except OSError:
            pass
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'updated', '已升级并通过版本校验', from_version=cur_ver, to_version=target_ver)

    # Check uv managed tool (strictly requires workbench ownership via managed plugin or ownership record)
    uv_bin = shutil.which('uv')
    if not uv_bin:
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '未在托管目录安装，保持原状', to_version=target_ver)
    uv_tools_dir, uv_bin_dir = _uv_tool_dirs(uv_bin, env)
    if not uv_tools_dir or not uv_bin_dir:
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '无法探测 uv 工具目录，已跳过', to_version=target_ver)
    tool_env = uv_tools_dir / pkg
    if _is_link_or_junction(tool_env) or not _is_within(tool_env, uv_tools_dir):
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '工具目录指向外部路径，已跳过', to_version=target_ver)
    receipt_eps = _read_uv_receipt_entrypoints(tool_env)
    if not tool_env.is_dir() or receipt_eps is None:
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '未安装，保持原状', to_version=target_ver)
    if not (has_managed_plugin or has_tool_record):
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '非工作台托管工具，已跳过保护外部安装', to_version=target_ver)

    owned_eps, ep_err = _validate_uv_entrypoints(receipt_eps, pkg, tool_env, uv_bin_dir, exe_name, require_existing=False)
    if ep_err:
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', ep_err, to_version=target_ver)

    primary_exe = uv_bin_dir / exe_name
    cur_ver = _read_venv_package_version(tool_env, pkg) or (
        _extract_version_from_cli([str(primary_exe), ver_arg], env=env) if primary_exe.is_file() else None
    )
    cmp_val = compare_versions(cur_ver, target_ver)
    if cmp_val is None:
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', '无法识别当前 CLI 版本，已跳过', from_version=cur_ver, to_version=target_ver)
    if cmp_val >= 0:
        reason = '已是目标版本' if cmp_val == 0 else '本机版本高于目标基线，已跳过'
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'skipped', reason, from_version=cur_ver, to_version=target_ver)

    # Snapshot unrelated existing binaries in uv_bin_dir so rollback can never remove third-party tools
    bin_root_res = uv_bin_dir.resolve()
    owned_keys = {os.path.normcase(str(bin_root_res / p.name)) for p in owned_eps}
    third_party_keys = set()
    if bin_root_res.is_dir():
        for child in bin_root_res.iterdir():
            k = os.path.normcase(str(bin_root_res / child.name))
            if k not in owned_keys:
                third_party_keys.add(k)

    # Backup full uv tool env + owned entrypoints BEFORE touching active install
    backup_root = Path(tempfile.mkdtemp(prefix=f'.rollback-uv-{ext_id}-', dir=str(uv_tools_dir)))
    backup_env = backup_root / pkg
    backup_bins = backup_root / 'bin'
    backup_bins.mkdir(parents=True, exist_ok=True)
    saved_eps = []
    try:
        shutil.copytree(tool_env, backup_env, symlinks=True)
        for ep_path in owned_eps:
            if ep_path.exists() or _is_link_or_junction(ep_path):
                bk = backup_bins / ep_path.name
                _backup_entrypoint(ep_path, bk)
                saved_eps.append((bk, ep_path))
    except Exception as exc:
        try:
            bootstrap_tools._rmtree_force(backup_root)
        except OSError:
            pass
        return _make_item(f'runtime:{ext_id}', label, 'runtime', 'failed', _classify_error(exc), from_version=cur_ver, to_version=target_ver)

    pkg_norm = pkg.lower().replace('_', '-')

    def _restore_uv_backup():
        # Read newly installed receipt BEFORE removing tool_env so any newly created pkg entrypoints can be cleaned
        new_eps = _read_uv_receipt_entrypoints(tool_env) or []
        if tool_env.exists() or _is_link_or_junction(tool_env):
            bootstrap_tools._rmtree_force(tool_env)
        for ep in new_eps:
            if not isinstance(ep, dict):
                continue
            ep_from = str(ep.get('from') or '').strip().lower().replace('_', '-')
            p = ep.get('path')
            if ep_from != pkg_norm or not isinstance(p, Path):
                continue
            if _is_link_or_junction(p.parent) or p.parent.resolve() != bin_root_res:
                continue
            key = os.path.normcase(str(bin_root_res / p.name))
            if key in third_party_keys:
                continue
            if p.exists() or _is_link_or_junction(p):
                p.unlink()
        shutil.copytree(backup_env, tool_env, symlinks=True)
        for bk, ep_path in saved_eps:
            _restore_entrypoint(bk, ep_path)

    try:
        # Remove only our owned uv tool env & entrypoints so uv tool install succeeds without --force clobbering third-party binaries
        bootstrap_tools._rmtree_force(tool_env)
        for _, ep_path in saved_eps:
            if ep_path.exists() or _is_link_or_junction(ep_path):
                ep_path.unlink()
        proc = subprocess.run(
            [uv_bin, 'tool', 'install', f'{pkg}=={target_ver}'],
            env=env, capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=300, check=False, creationflags=_WIN_NO_WINDOW,
        )
        if proc.returncode != 0:
            raise RuntimeError('uv tool install failed')
        new_eps = _read_uv_receipt_entrypoints(tool_env)
        valid_new_eps, new_ep_err = _validate_uv_entrypoints(new_eps, pkg, tool_env, uv_bin_dir, exe_name, require_existing=True)
        if new_ep_err or not valid_new_eps:
            raise RuntimeError(f'uv receipt validation failed: {new_ep_err}')
        new_ver = _read_venv_package_version(tool_env, pkg)
        cli_ver = _extract_version_from_cli([str(primary_exe), ver_arg], env=env) if (primary_exe.exists() or _is_link_or_junction(primary_exe)) else None
        if new_ver != target_ver or cli_ver != target_ver:
            raise RuntimeError(f'uv tool version mismatch: {new_ver} / {cli_ver}')
    except Exception:
        try:
            _restore_uv_backup()
            try:
                bootstrap_tools._rmtree_force(backup_root)
            except OSError:
                pass
            return _make_item(f'runtime:{ext_id}', label, 'runtime', 'rolled_back', '升级或自检失败，已自动回退至旧版', from_version=cur_ver, to_version=target_ver)
        except OSError:
            return _make_item(f'runtime:{ext_id}', label, 'runtime', 'rollback_failed', '升级失败且回退异常，已保留旧版备份', from_version=cur_ver, to_version=target_ver)

    try:
        record_managed_tool(tools_root, ext_id, installer='uv_tool', package=pkg, version=target_ver)
    except OSError:
        pass
    try:
        bootstrap_tools._rmtree_force(backup_root)
    except OSError:
        pass
    return _make_item(f'runtime:{ext_id}', label, 'runtime', 'updated', '已升级并通过版本校验', from_version=cur_ver, to_version=target_ver)


def _update_openmotion(entry, tools_root, env, run_id):
    import extensions

    label = 'OpenMotion Studio（本地运行态）'
    target_ver = str(entry.get('pinned_version') or '').strip()
    if os.environ.get('OPENEDIT_OPENMOTION_DIR', '').strip():
        return _make_item('runtime:motion', label, 'runtime', 'skipped', '检测到外部环境变量覆盖，已跳过', to_version=target_ver)
    app_target = tools_root / 'openmotion-app'
    if not (app_target.is_dir() and (app_target / 'mcp.ts').is_file()):
        return _make_item('runtime:motion', label, 'runtime', 'skipped', '未在托管目录安装，保持原状', to_version=target_ver)
    if _is_external_link(app_target, tools_root):
        return _make_item('runtime:motion', label, 'runtime', 'skipped', '指向外部目录，已跳过', to_version=target_ver)
    pkg_json = app_target / 'package.json'
    if not pkg_json.is_file():
        return _make_item('runtime:motion', label, 'runtime', 'review', '缺少版本清单，需人工核对 OpenMotion 版本', to_version=target_ver)
    try:
        cur_ver = str(json.loads(pkg_json.read_text(encoding='utf-8')).get('version') or '').strip()
    except (OSError, ValueError):
        return _make_item('runtime:motion', label, 'runtime', 'review', '无法解析当前版本清单，需人工核对', to_version=target_ver)
    if not target_ver:
        return _make_item('runtime:motion', label, 'runtime', 'skipped', '未锁定目标版本，已跳过', from_version=cur_ver)
    cmp_val = compare_versions(cur_ver, target_ver)
    if cmp_val is None:
        return _make_item('runtime:motion', label, 'runtime', 'review', '当前版本与锁定格式不可直接比对，需人工核对', from_version=cur_ver, to_version=target_ver)
    if cmp_val >= 0:
        reason = '已是目标版本' if cmp_val == 0 else '本机版本高于目标基线，已跳过'
        return _make_item('runtime:motion', label, 'runtime', 'skipped', reason, from_version=cur_ver, to_version=target_ver)

    stage_root = Path(tempfile.mkdtemp(prefix='.stage-om-', dir=str(tools_root)))
    try:
        staged_app = extensions._install_openmotion_app(entry['package'], target_ver, stage_root, env)

        def _verify_om(active_dir):
            if not (active_dir / 'mcp.ts').is_file() or not (active_dir / 'node_modules').is_dir():
                raise RuntimeError('OpenMotion files incomplete')
            meta = json.loads((active_dir / 'package.json').read_text(encoding='utf-8'))
            if str(meta.get('version') or '').strip() != target_ver:
                raise RuntimeError(f'OpenMotion version mismatch: {meta.get("version")}')

        _verify_om(staged_app)
        outcome, reason = _transactional_dir_swap(staged_app, app_target, _verify_om, run_id=run_id)
        return _make_item('runtime:motion', label, 'runtime', outcome, reason, from_version=cur_ver, to_version=target_ver)
    except Exception as exc:
        return _make_item('runtime:motion', label, 'runtime', 'failed', _classify_error(exc), from_version=cur_ver, to_version=target_ver)
    finally:
        if stage_root.exists():
            bootstrap_tools._rmtree_force(stage_root)


def _update_pyscenedetect(engine_root, env, run_id):
    entry = bootstrap_tools.CATALOG_BY_ID['pyscenedetect']
    label = 'PySceneDetect 场景检测'
    target_ver = entry['package'].split('==')[-1]
    opt_root = engine_root / 'optional'
    if not opt_root.is_dir():
        return _make_item('pyscenedetect', label, 'tool', 'skipped', '未在托管目录安装，保持原状', to_version=target_ver)
    if _is_external_link(opt_root, engine_root):
        return _make_item('pyscenedetect', label, 'tool', 'skipped', '指向外部目录，已跳过', to_version=target_ver)
    existing_dirs = sorted([d for d in opt_root.glob('pyscenedetect-*') if d.is_dir()], reverse=True)
    if not existing_dirs:
        return _make_item('pyscenedetect', label, 'tool', 'skipped', '未在托管目录安装，保持原状', to_version=target_ver)
    if any(_is_external_link(d, opt_root) for d in existing_dirs):
        return _make_item('pyscenedetect', label, 'tool', 'skipped', '指向外部目录，已跳过', to_version=target_ver)

    best_ver = None
    for d in existing_dirs:
        for dist in distributions(path=[str(d)]):
            if (dist.metadata.get('Name') or '').lower() == 'scenedetect':
                v = str(dist.version)
                if best_ver is None or (compare_versions(best_ver, v) == -1):
                    best_ver = v
    if not best_ver:
        return _make_item('pyscenedetect', label, 'tool', 'skipped', '无法识别已装版本，已跳过', to_version=target_ver)
    cmp_val = compare_versions(best_ver, target_ver)
    if cmp_val is None or cmp_val >= 0:
        reason = '已是目标版本' if cmp_val == 0 else ('本机版本高于目标基线，已跳过' if cmp_val == 1 else '版本格式不可比，已跳过')
        return _make_item('pyscenedetect', label, 'tool', 'skipped', reason, from_version=best_ver, to_version=target_ver)

    target_dir_raw = engine_root / entry['target_subdir']
    if _is_external_link(target_dir_raw, engine_root):
        return _make_item('pyscenedetect', label, 'tool', 'skipped', '指向外部目录，已跳过', from_version=best_ver, to_version=target_ver)
    target_dir = target_dir_raw.resolve()
    stage_engine = Path(tempfile.mkdtemp(prefix='.stage-psd-', dir=str(opt_root)))
    try:
        bootstrap_tools._install_pyscenedetect(entry, stage_engine)
        staged_target = stage_engine / entry['target_subdir']

        def _verify_psd(active_dir):
            found_v = next(
                (str(d.version) for d in distributions(path=[str(active_dir)]) if (d.metadata.get('Name') or '').lower() == 'scenedetect'),
                None,
            )
            if found_v != target_ver or not (active_dir / 'scenedetect' / '__init__.py').is_file():
                raise RuntimeError(f'PySceneDetect verification failed: {found_v}')

        _verify_psd(staged_target)
        outcome, reason = _transactional_dir_swap(staged_target, target_dir, _verify_psd, run_id=run_id)
        return _make_item('pyscenedetect', label, 'tool', outcome, reason, from_version=best_ver, to_version=target_ver)
    except Exception as exc:
        return _make_item('pyscenedetect', label, 'tool', 'failed', _classify_error(exc), from_version=best_ver, to_version=target_ver)
    finally:
        if stage_engine.exists():
            bootstrap_tools._rmtree_force(stage_engine)


def _update_deepfilternet(tools_root, env, run_id):
    entry = bootstrap_tools.CATALOG_BY_ID['deepfilternet']
    label = entry.get('display_name') or 'DeepFilterNet'
    if os.environ.get('OPENEDIT_DEEPFILTER_CLI', '').strip():
        return _make_item('deepfilternet', label, 'tool', 'skipped', '检测到外部环境变量覆盖，已跳过')
    target_bin = tools_root / entry['target_rel']
    if not target_bin.is_file():
        return _make_item('deepfilternet', label, 'tool', 'skipped', '未在托管目录安装，保持原状')
    if _is_external_link(target_bin.parent, tools_root) or _is_external_link(target_bin, target_bin.parent):
        return _make_item('deepfilternet', label, 'tool', 'skipped', '指向外部目录或符号链接，已跳过')
    try:
        url = bootstrap_tools._platform_binary_url(entry)
    except Exception:
        return _make_item('deepfilternet', label, 'tool', 'skipped', '当前平台无锁定下载源，已跳过')
    m = re.search(r'/releases/download/v?(\d+\.\d+(?:\.\d+)?)/', url)
    if not m:
        return _make_item('deepfilternet', label, 'tool', 'skipped', '未锁定明确版本，已跳过')
    target_ver = m.group(1)
    cur_ver = _extract_version_from_cli([str(target_bin), '--version'], env=env)
    cmp_val = compare_versions(cur_ver, target_ver)
    if cmp_val is None:
        return _make_item('deepfilternet', label, 'tool', 'skipped', '无法识别当前版本，已跳过', from_version=cur_ver, to_version=target_ver)
    if cmp_val >= 0:
        reason = '已是目标版本' if cmp_val == 0 else '本机版本高于目标基线，已跳过'
        return _make_item('deepfilternet', label, 'tool', 'skipped', reason, from_version=cur_ver, to_version=target_ver)

    stage_root = Path(tempfile.mkdtemp(prefix='.stage-df-', dir=str(tools_root)))
    try:
        bootstrap_tools._install_platform_binary(entry, stage_root, force=True, timeout=180)
        stage_dir = (stage_root / entry['target_rel']).parent
        _copy_preserved_extras(target_bin.parent, stage_dir, {target_bin.name})

        def _verify_df(active_dir):
            exe = active_dir / target_bin.name
            v = _extract_version_from_cli([str(exe), '--version'], env=env)
            if v != target_ver:
                raise RuntimeError(f'DeepFilterNet version mismatch: {v}')

        _verify_df(stage_dir)
        outcome, reason = _transactional_dir_swap(stage_dir, target_bin.parent, _verify_df, run_id=run_id)
        return _make_item('deepfilternet', label, 'tool', outcome, reason, from_version=cur_ver, to_version=target_ver)
    except Exception as exc:
        return _make_item('deepfilternet', label, 'tool', 'failed', _classify_error(exc), from_version=cur_ver, to_version=target_ver)
    finally:
        if stage_root.exists():
            bootstrap_tools._rmtree_force(stage_root)


def _update_craft_pair(tools_root, engine_root):
    """Reuse verified paired activation for FilmCraft + EffectCraft only when an older managed pair exists."""
    fc_entry = bootstrap_tools.CATALOG_BY_ID['filmcraft']
    ec_entry = bootstrap_tools.CATALOG_BY_ID['effectcraft']
    target_label = f"FC {fc_entry['version']} / EC {ec_entry['version']}"
    label = 'FilmCraft + EffectCraft 双后端'
    if os.environ.get('OPENEDIT_FILMCRAFT_CLI', '').strip() or os.environ.get('OPENEDIT_EFFECTCRAFT_CLI', '').strip():
        return _make_item('craft_pair', label, 'core_pair', 'skipped', '检测到外部环境变量覆盖，已跳过', to_version=target_label)
    state_path = tools_root / 'upstream-state.json'
    try:
        state = software_detection._read_upstream_state(state_path)
    except ValueError:
        state = {}

    fc_ok, fc_info = bootstrap_tools._verified_active_craft_cli(fc_entry, tools_root, state)
    ec_ok, ec_info = bootstrap_tools._verified_active_craft_cli(ec_entry, tools_root, state)
    if fc_ok is not None and ec_ok is not None:
        cur_label = f"FC {fc_info['version']} / EC {ec_info['version']}"
        return _make_item('craft_pair', label, 'core_pair', 'skipped', '已是当前已验收配对基线', from_version=cur_label, to_version=target_label)

    # Require explicit managed active_pair + verified_versions evidence (never auto-upgrade unmanaged legacy layouts)
    active_pair = state.get('active_pair') if isinstance(state, dict) else None
    verified_map = state.get('verified_versions') if isinstance(state, dict) else None
    has_managed_pair = bool(
        isinstance(active_pair, dict)
        and isinstance(verified_map, dict)
        and all(
            isinstance(active_pair.get(app), str) and active_pair.get(app).strip()
            and isinstance(verified_map.get(app), dict) and verified_map[app].get('cli_sha256')
            for app in ('filmcraft', 'effectcraft')
        )
    )
    if not has_managed_pair:
        return _make_item('craft_pair', label, 'core_pair', 'skipped', '未检测到完整受管双后端，保持原状', to_version=target_label)

    # Only upgrade when a complete managed previous pair already exists (never auto-install missing half)
    prev = bootstrap_tools._previous_craft_pair(tools_root, state)
    if not prev:
        return _make_item('craft_pair', label, 'core_pair', 'skipped', '未检测到完整受管双后端，保持原状', to_version=target_label)
    _, prev_verified = prev
    fc_cur = (prev_verified.get('filmcraft') or {}).get('version')
    ec_cur = (prev_verified.get('effectcraft') or {}).get('version')
    cur_label = f'FC {fc_cur or "?"} / EC {ec_cur or "?"}'
    if compare_versions(fc_cur, fc_entry['version']) not in (-1, 0) or compare_versions(ec_cur, ec_entry['version']) not in (-1, 0):
        return _make_item('craft_pair', label, 'core_pair', 'skipped', '本机版本高于目标基线或不可比，已跳过', from_version=cur_label, to_version=target_label)
    if fc_cur == fc_entry['version'] and ec_cur == ec_entry['version']:
        return _make_item('craft_pair', label, 'core_pair', 'skipped', '已是目标版本', from_version=cur_label, to_version=target_label)

    try:
        report = bootstrap_tools.run_bootstrap(
            tier='core',
            only=['filmcraft', 'effectcraft'],
            tools_dir=tools_root,
            engine_dir=engine_root,
            force=False,
        )
        if report.get('status') == 'passed' and report.get('craft_pair'):
            return _make_item('craft_pair', label, 'core_pair', 'updated', '双后端已成对升级并校验通过（保留回退记录）', from_version=cur_label, to_version=target_label)
        return _make_item('craft_pair', label, 'core_pair', 'failed', '双后端配对升级未通过，保持原活动版本', from_version=cur_label, to_version=target_label)
    except Exception as exc:
        return _make_item('craft_pair', label, 'core_pair', 'failed', _classify_error(exc), from_version=cur_label, to_version=target_label)


def _resolve_whisper_snapshot(tools_root, repo):
    cache = tools_root / 'models' / ('models--' + repo.replace('/', '--'))
    if cache.is_dir() and any((cache / 'snapshots').glob('*/model.bin')):
        try:
            from transcribe import resolve_model
            return resolve_model(cache)
        except Exception:
            snaps = sorted((cache / 'snapshots').glob('*/model.bin'))
            if snaps:
                return snaps[-1].parent
    return None


def _audit_local_models_offline(tools_root, engine_root):
    """Strictly read-only offline hash audit of installed local AI models; never downloads anything."""
    results = []
    for entry in bootstrap_tools.CATALOG:
        if entry.get('kind') != 'files':
            continue
        cid = entry['id']
        label = entry.get('display_name') or cid
        files = entry.get('files') or ()
        whisper_snap = None
        if cid == 'whisper' and files and files[0].get('repo'):
            whisper_snap = _resolve_whisper_snapshot(tools_root, files[0]['repo'])

        present, _ = bootstrap_tools.detect_component(entry, tools_root, engine_root)
        if not present:
            has_any_file = any(
                (tools_root / spec['local']).is_file()
                or (whisper_snap is not None and spec.get('remote') and (whisper_snap / spec['remote']).is_file())
                for spec in files
                if spec.get('local')
            )
            if not has_any_file:
                continue

        pinned_specs = [spec for spec in files if spec.get('sha256')]
        if not pinned_specs:
            results.append(_make_item(f'model:{cid}', label, 'model', 'skipped', '本地已安装，当前版本未锁定权重哈希'))
            continue

        changed_bytes = 0
        missing_size = False
        changed_count = 0
        for spec in pinned_specs:
            local_path = tools_root / spec['local']
            if not local_path.is_file() and whisper_snap is not None and spec.get('remote'):
                local_path = whisper_snap / spec['remote']
            if not file_hash.matches(local_path, str(spec['sha256']).lower()):
                changed_count += 1
                sz = spec.get('size_bytes')
                if isinstance(sz, int) and sz > 0:
                    changed_bytes += sz
                else:
                    missing_size = True

        if changed_count == 0:
            results.append(_make_item(f'model:{cid}', label, 'model', 'skipped', '本地权重哈希与当前版本一致'))
        else:
            if changed_bytes > 0:
                mb = round(changed_bytes / (1024 * 1024), 1)
                est = f'预估需下载约 {mb} MB' + ('（部分文件大小待定）' if missing_size else '')
            else:
                est = f'预估约 {entry.get("size_mb", "?")} MB'
            results.append(_make_item(
                f'model:{cid}',
                label,
                'model',
                'review',
                f'检测到 {changed_count} 个权重文件哈希不一致或缺失（{est}），未自动下载，请手动确认更新',
                download_bytes=changed_bytes if changed_bytes > 0 else None,
            ))
    return results


def _audit_external_unpinned_tools(tools_root, engine_root):
    items = []
    for cid, note in (
        ('ffmpeg', '系统外部工具，由系统包管理器维护，不自动替换'),
        ('rife', '当前版本未锁定升级目标，保持原状'),
        ('torch_worker', '本地 PyTorch 环境不自动替换，保持原状'),
        ('acestep', '本地重型音乐环境不自动替换，保持原状'),
    ):
        entry = bootstrap_tools.CATALOG_BY_ID.get(cid)
        if not entry:
            continue
        present, _ = bootstrap_tools.detect_component(entry, tools_root, engine_root)
        if present:
            items.append(_make_item(cid, entry.get('display_name') or cid, 'tool', 'skipped', note))
    return items


def run_linked_update(
    *,
    plugins_dir,
    tools_dir,
    engine_dir,
    target_version=None,
    from_version=None,
    trigger='linked_release',
    run_id=None,
):
    """Execute the full linked component update synchronously and persist incremental receipts."""
    import extensions

    plugins_root = Path(plugins_dir).resolve()
    tools_root = Path(tools_dir).resolve()
    engine_root = Path(engine_dir).resolve()
    engine_root.mkdir(parents=True, exist_ok=True)
    tools_root.mkdir(parents=True, exist_ok=True)

    resolved_target = str(target_version or __version__).strip()
    rid = str(run_id or uuid4().hex[:16])
    started = time.time()

    receipt = {
        'schema_version': 1,
        'run_id': rid,
        'workbench_version': resolved_target,
        'from_version': from_version,
        'trigger': trigger,
        'status': 'running',
        'started_at': started,
        'updated_at': started,
        'finished_at': None,
        'message': '正在核对并更新已安装的受管插件与外围工具...',
        'summary': _summarize_items([]),
        'items': [],
    }

    lock_stream = runtime_common.acquire_file_lock(_worker_lock_path(engine_root), blocking=False)
    if lock_stream is None:
        return read_receipt(engine_root, current_version=resolved_target) or {
            **receipt,
            'status': 'failed',
            'finished_at': time.time(),
            'message': '已有组件联动更新任务正在运行，请稍后刷新查看结果。',
        }

    bootstrap_lock = None
    try:
        if runtime_common.is_file_locked(tools_root / '.bootstrap.lock'):
            receipt['status'] = 'failed'
            receipt['finished_at'] = time.time()
            receipt['updated_at'] = receipt['finished_at']
            receipt['message'] = '检测到另一项安装任务正在占用工具目录，已跳过本次联动更新。'
            _write_receipt_if_owned(engine_root, receipt, rid)
            return _sanitize_receipt(receipt)

        _write_receipt_if_owned(engine_root, receipt, rid)
        env = extensions._env_with_settings(engine_root)
        env.pop(LINKED_UPDATE_ENV, None)

        items = []

        def _record(item_or_items):
            if isinstance(item_or_items, list):
                items.extend(item_or_items)
            elif item_or_items is not None:
                items.append(item_or_items)
            receipt['items'] = items
            receipt['summary'] = _summarize_items(items)
            receipt['updated_at'] = time.time()
            _write_receipt_if_owned(engine_root, receipt, rid)

        def _run_step(step_id, label, kind, fn, *args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                return _make_item(step_id, label, kind, 'failed', _classify_error(exc))

        # 1. Core FilmCraft + EffectCraft paired check (run_bootstrap manages .bootstrap.lock internally)
        _record(_run_step('craft_pair', 'FilmCraft + EffectCraft 双后端', 'core_pair', _update_craft_pair, tools_root, engine_root))

        # Acquire .bootstrap.lock before mutating remaining managed tools/plugins
        bootstrap_lock = runtime_common.acquire_file_lock(tools_root / '.bootstrap.lock', blocking=False)
        if bootstrap_lock is None:
            receipt['status'] = 'failed'
            receipt['finished_at'] = time.time()
            receipt['updated_at'] = receipt['finished_at']
            receipt['message'] = '检测到另一项安装任务正在占用工具目录，已跳过本次联动更新。'
            _write_receipt_if_owned(engine_root, receipt, rid)
            return _sanitize_receipt(receipt)

        # 2. Managed extension templates + managed runtimes (gflow / colab / openmotion; never touches cloud)
        reg = extensions.load_registry()
        for entry in reg.get('extensions', []):
            ext_id = entry.get('id') or 'ext'
            ext_label = entry.get('display_name') or ext_id
            _record(_run_step(f'ext:{ext_id}', f'{ext_label}（插件模板）', 'plugin', _update_managed_extension_template, entry, plugins_root, rid))
            installer = entry.get('runtime_installer')
            if installer == 'uv_tool':
                _record(_run_step(f'runtime:{ext_id}', f"{entry.get('package') or ext_id}（本地 CLI）", 'runtime', _update_uv_or_venv_tool, entry, plugins_root, tools_root, env, rid))
            elif installer == 'npm_openmotion':
                _record(_run_step('runtime:motion', 'OpenMotion Studio（本地运行态）', 'runtime', _update_openmotion, entry, tools_root, env, rid))

        # 3. Managed peripheral tools (HyperFrames/GSAP, Blender Skills, PySceneDetect, DeepFilterNet)
        _record(_run_step('hyperframes', 'HyperFrames', 'tool', _update_hyperframes, tools_root, env, rid))
        _record(_run_step('blender_skills', 'Blender Skills', 'tool', _update_blender_skills, tools_root, env, rid))
        _record(_run_step('pyscenedetect', 'PySceneDetect 场景检测', 'tool', _update_pyscenedetect, engine_root, env, rid))
        _record(_run_step('deepfilternet', 'DeepFilterNet', 'tool', _update_deepfilternet, tools_root, env, rid))
        _record(_run_step('external_audit', '外部工具检查', 'tool', _audit_external_unpinned_tools, tools_root, engine_root))

        # 4. Offline read-only local AI model hash audit (never downloads)
        _record(_run_step('models_audit', '本机 AI 模型核对', 'model', _audit_local_models_offline, tools_root, engine_root))

        final_status = _overall_status(receipt['summary'])
        receipt['status'] = final_status
        receipt['finished_at'] = time.time()
        receipt['updated_at'] = receipt['finished_at']
        receipt['message'] = _build_summary_message(final_status, receipt['summary'])
        _write_receipt_if_owned(engine_root, receipt, rid)
        return _sanitize_receipt(receipt)
    except Exception as exc:
        receipt['status'] = 'failed'
        receipt['finished_at'] = time.time()
        receipt['updated_at'] = receipt['finished_at']
        receipt['message'] = f'组件联动同步异常中止：{_classify_error(exc)}'
        _write_receipt_if_owned(engine_root, receipt, rid)
        return _sanitize_receipt(receipt)
    finally:
        runtime_common.release_file_lock(bootstrap_lock)
        runtime_common.release_file_lock(lock_stream)


def launch_background_update(
    *,
    plugins_dir,
    tools_dir,
    engine_dir,
    target_version=None,
    from_version=None,
    trigger='linked_release',
):
    """Atomically initialize receipt to running and spawn an independent detached worker process."""
    plugins_root = Path(plugins_dir).resolve()
    tools_root = Path(tools_dir).resolve()
    engine_root = Path(engine_dir).resolve()
    engine_root.mkdir(parents=True, exist_ok=True)
    resolved_target = str(target_version or __version__).strip()

    with runtime_common.file_lock(_launch_lock_path(engine_root), blocking=True):
        existing = read_receipt(engine_root, current_version=resolved_target)
        if existing and existing.get('status') == 'running':
            return existing

        rid = uuid4().hex[:16]
        now = time.time()
        initial = {
            'schema_version': 1,
            'run_id': rid,
            'workbench_version': resolved_target,
            'from_version': from_version,
            'trigger': trigger,
            'status': 'running',
            'started_at': now,
            'updated_at': now,
            'finished_at': None,
            'message': '已启动后台组件联动同步（仅更新已装受管项，模型只核对哈希）。',
            'summary': _summarize_items([]),
            'items': [],
        }
        runtime_common.write_json_atomic(receipt_path(engine_root), initial)

        cmd = [
            sys.executable,
            '-I',
            str(Path(__file__).resolve()),
            '--plugins-dir', str(plugins_root),
            '--tools-dir', str(tools_root),
            '--engine-dir', str(engine_root),
            '--target-version', resolved_target,
            '--trigger', str(trigger),
            '--run-id', rid,
        ]
        if from_version:
            cmd.extend(['--from-version', str(from_version)])

        child_env = os.environ.copy()
        child_env.pop(LINKED_UPDATE_ENV, None)
        child_env['PYTHONDONTWRITEBYTECODE'] = '1'
        popen_kwargs = {
            'stdin': subprocess.DEVNULL,
            'stdout': subprocess.DEVNULL,
            'stderr': subprocess.DEVNULL,
            'env': child_env,
            'close_fds': True,
        }
        if os.name == 'nt':
            popen_kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW | getattr(subprocess, 'DETACHED_PROCESS', 0)
        else:
            popen_kwargs['start_new_session'] = True

        try:
            subprocess.Popen(cmd, **popen_kwargs)
        except OSError as exc:
            initial['status'] = 'failed'
            initial['finished_at'] = time.time()
            initial['updated_at'] = initial['finished_at']
            initial['message'] = f'后台组件联动任务启动失败：{_classify_error(exc)}'
            runtime_common.write_json_atomic(receipt_path(engine_root), initial)
        return _sanitize_receipt(initial)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run linked component updates in an isolated worker.')
    parser.add_argument('--plugins-dir', required=True)
    parser.add_argument('--tools-dir', required=True)
    parser.add_argument('--engine-dir', required=True)
    parser.add_argument('--target-version', default=__version__)
    parser.add_argument('--from-version', default=None)
    parser.add_argument('--trigger', default='linked_release')
    parser.add_argument('--run-id', default=None)
    args = parser.parse_args(argv)
    result = run_linked_update(
        plugins_dir=args.plugins_dir,
        tools_dir=args.tools_dir,
        engine_dir=args.engine_dir,
        target_version=args.target_version,
        from_version=args.from_version,
        trigger=args.trigger,
        run_id=args.run_id,
    )
    return 0 if result and result.get('status') in ('completed', 'partial') else 1


if __name__ == '__main__':
    raise SystemExit(main())
