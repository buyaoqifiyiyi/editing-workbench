"""Atomic rollback of the pinned FilmCraft/EffectCraft CLI pair.

The caller must already hold tools_root/.upstream-upgrade.lock. This module
validates the previous path group and its SHA-256 records as hard conditions,
checks the current active pair best-effort (corruption is recorded, not fatal),
performs one atomic state write, then reads the state back and re-verifies the
new active pair. Any failed hard check leaves the state file untouched.
"""
from datetime import datetime, timezone
from pathlib import Path

import file_hash
import upstream_guard
from openedit_engine import software_detection

APPS = ('filmcraft', 'effectcraft')


def _verify_cli_sha(app_id, cli_path, entry, source):
    expected = entry.get('cli_sha256') if isinstance(entry, dict) else None
    if not isinstance(expected, str) or not expected.strip():
        raise ValueError(f'{app_id} 在 {source} 中缺少 cli_sha256，拒绝回退')
    if not file_hash.matches(cli_path, expected.strip().lower()):
        raise ValueError(f'{app_id} CLI 与 {source} 记录的 SHA-256 不符，拒绝回退: {cli_path}')


def rollback(tools_root, state_path):
    """Swap active_pair back to previous_pair.

    Hard conditions: previous_pair resolves to existing CLIs inside tools_root
    and both match previous_verified_versions cli_sha256. The current active
    pair is checked best-effort; corruption or loss is recorded in
    active_condition and does not block recovery. Records rolled_back_tags and
    last_upgrade_summary, clears previous_pair, keeps unrelated state fields,
    then reads the state back and re-verifies the new active pair.
    """
    tools_root = Path(tools_root).resolve()
    state_path = Path(state_path).resolve()
    state, warning = upstream_guard._read_state_file(state_path)
    if warning:
        raise ValueError(warning)
    previous = state.get('previous_pair')
    if not isinstance(previous, dict) or not previous:
        raise ValueError('状态文件缺少可回退的 previous_pair')
    previous_verified = state.get('previous_verified_versions')
    if not isinstance(previous_verified, dict):
        raise ValueError('状态文件缺少 previous_verified_versions，无法核验回退')
    previous_paths = software_detection.resolve_active_pair(tools_root, previous)
    for app_id in APPS:
        _verify_cli_sha(app_id, previous_paths[app_id], previous_verified.get(app_id), 'previous_verified_versions')

    active = state.get('active_pair')
    if not isinstance(active, dict):
        active = {}
    verified = state.get('verified_versions') if isinstance(state.get('verified_versions'), dict) else {}
    active_paths = {}
    active_condition = {}
    for app_id in APPS:
        condition = {'path_ok': False, 'sha256_ok': False, 'error': None}
        try:
            active_paths[app_id] = software_detection._resolve_pair_cli(tools_root, app_id, active.get(app_id))
            condition['path_ok'] = True
        except ValueError as exc:
            condition['error'] = str(exc)
        if condition['path_ok']:
            entry = verified.get(app_id)
            expected = entry.get('cli_sha256') if isinstance(entry, dict) else None
            if isinstance(expected, str) and expected.strip() and file_hash.matches(active_paths[app_id], expected.strip().lower()):
                condition['sha256_ok'] = True
            else:
                condition['error'] = f'{app_id} 当前 CLI 与 verified_versions 的 SHA-256 不符或记录缺失'
        active_condition[app_id] = condition

    rolled_back = [app_id for app_id in APPS if active_paths.get(app_id) != previous_paths[app_id]]
    if not rolled_back:
        raise ValueError('active_pair 与 previous_pair 指向相同 CLI，无需回退')

    rolled_back_tags = dict(state.get('rolled_back_tags')) if isinstance(state.get('rolled_back_tags'), dict) else {}
    for app_id in rolled_back:
        entry = verified.get(app_id)
        tag = entry.get('tag') if isinstance(entry, dict) else None
        if not isinstance(tag, str) or not tag.strip():
            source = str(active_paths.get(app_id) or active.get(app_id) or '')
            match = software_detection._PATH_SEMVER_RE.search(source)
            tag = f'v{match.group(1)}' if match else None
        rolled_back_tags[app_id] = tag

    summary = {
        'status': 'rolled_back',
        'rolled_back': rolled_back,
        'rolled_back_tags': dict(rolled_back_tags),
        'rolled_back_at': datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z'),
    }
    updated = dict(state)
    updated['active_pair'] = dict(previous)
    updated['verified_versions'] = dict(previous_verified)
    updated['previous_pair'] = {}
    updated['rolled_back_tags'] = rolled_back_tags
    updated['last_upgrade_summary'] = summary
    upstream_guard._write_json_atomic(state_path, updated)

    saved, readback_warning = upstream_guard._read_state_file(state_path)
    if readback_warning:
        raise RuntimeError(f'回退后状态回读失败: {readback_warning}')
    saved_active = saved.get('active_pair')
    saved_paths = software_detection.resolve_active_pair(tools_root, saved_active)
    saved_verified = saved.get('verified_versions') if isinstance(saved.get('verified_versions'), dict) else {}
    for app_id in APPS:
        if saved_paths[app_id] != previous_paths[app_id]:
            raise RuntimeError(f'回退后 {app_id} active_pair 与预期不符: {saved_active!r}')
        _verify_cli_sha(app_id, saved_paths[app_id], saved_verified.get(app_id), '回读 verified_versions')

    return {
        'status': 'rolled_back',
        'active_pair': saved_active,
        'rolled_back': rolled_back,
        'rolled_back_tags': rolled_back_tags,
        'active_condition': active_condition,
        'last_upgrade_summary': summary,
        'state_path': str(state_path),
    }
