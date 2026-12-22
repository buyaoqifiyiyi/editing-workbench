"""Activate the exact Craft pair that passed the workstation review, using one state-file switch."""
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
import tempfile

import craft_review
import file_hash
import runtime_common
import runtime_core as core
import upstream_guard as guard
from openedit_engine import software_detection


APPS = tuple(app for app, _ in guard.TRACKED_REPOS)


def selected(root, state, custom):
    if not custom:
        return {app: Path(software_detection.find_craft_cli(app)).resolve() for app in APPS}
    if 'active_pair' in state:
        return software_detection.resolve_active_pair(root, state['active_pair'])
    found = guard._detect_local_in_tools_root(root)
    if not all(found[app]['installed'] for app in APPS):
        raise ValueError('Install both Craft backends before reviewing upgrades')
    return {app: Path(found[app]['path']).resolve() for app in APPS}


def same_package(first, second):
    def files(root):
        return {p.relative_to(root): p for p in root.rglob('*') if p.is_file()}
    a, b = files(first), files(second)
    return a.keys() == b.keys() and all(file_hash.sha256(a[k]) == file_hash.sha256(b[k]) for k in a)


def activate(root, state, scan, receipt, staged, ledger, *, custom, keep_versions):
    if receipt['status'] != 'passed':
        raise ValueError('Pair comparison did not pass')
    active = selected(root, state, custom)
    if any(not path.is_relative_to(root) for path in active.values()):
        raise ValueError('Active binaries must be installed in the managed tools directory for automatic switching')
    old_pair = {app: path.relative_to(root).as_posix() for app, path in active.items()}
    previous = {}
    candidates = {}
    pair = dict(old_pair)
    now = datetime.now(timezone.utc).isoformat()
    for app in APPS:
        entry = scan['apps'][app]
        current = receipt['installed'][app]
        tested = receipt['candidate'][app]
        if (current['version'] != entry['local_version']
                or not file_hash.matches(active[app], current['cli_sha256'])):
            raise ValueError(f'{app}: active CLI changed during review')
        prev = state.get('verified_versions', {}).get(app, {})
        previous[app] = dict(prev if prev.get('version') == current['version'] else {},
                             version=current['version'], tag='v' + current['version'], cli_sha256=current['cli_sha256'])
        if tested['version'] != entry['latest_version']:
            raise ValueError(f'{app}: tested version differs from the requested release')
        if not entry['update_available']:
            if tested['cli_sha256'] != current['cli_sha256']:
                raise ValueError(f'{app}: unmodified companion differs from the tested binary')
            continue
        archive = receipt['archives'][app]
        if archive['tag'] != entry['latest_tag']:
            raise ValueError(f'{app}: archive tag differs from review')
        source = staged / app
        binary = Path(guard._find_staged_cli(source, app))
        if not file_hash.matches(binary, tested['cli_sha256']):
            raise ValueError(f'{app}: staged binary differs from the reviewed binary')
        dest = root / f"{app}-{tested['version']}"
        if dest.exists() and not same_package(source, dest):
            raise ValueError(f'{app}: version directory already exists with different contents: {dest}')
        pair[app] = (dest / binary.relative_to(source)).relative_to(root).as_posix()
        candidates[app] = (source, dest)

    path = root / 'upstream-state.json'
    # Pin the current pair before any newly visible version directory can win discovery.
    software_detection.resolve_active_pair(root, old_pair)
    pinned = dict(state, active_pair=old_pair, verified_versions=previous, review_dir=str(ledger))
    guard._write_json_atomic(path, pinned)
    for source, dest in candidates.values():
        if not dest.exists():
            source.rename(dest)
    new_paths = software_detection.resolve_active_pair(root, pair)
    verified = dict(previous)
    for app in candidates:
        tested = receipt['candidate'][app]
        if not file_hash.matches(new_paths[app], tested['cli_sha256']):
            raise ValueError(f'{app}: installed CLI hash mismatch; previous pair remains active')
        archive = receipt['archives'][app]
        verified[app] = dict(tag=archive['tag'], version=tested['version'], zip_sha256=archive['sha256'],
                             verified_at=now, cli_sha256=tested['cli_sha256'], cli_version_output=tested['version'],
                             adapter_fingerprint=guard._adapter_fingerprint())
        if 'command_change_verification' in tested:
            verified[app]['command_change_verification'] = tested['command_change_verification']
    result = dict(status='upgraded', upgraded=list(candidates), active_pair=pair, previous_pair=old_pair,
                  receipt=str(Path(receipt['directory']) / 'result.json'), checked_at=now)
    accepted = dict(pinned, schema_version=1, checked_at=now, previous_pair=old_pair,
                    previous_verified_versions=previous, active_pair=pair, verified_versions=verified,
                    rolled_back_tags={a:t for a,t in state.get('rolled_back_tags', {}).items() if a not in candidates},
                    last_seen_tags={a: scan['apps'][a]['latest_tag'] for a in APPS}, last_upgrade_summary=dict(result))
    guard._write_json_atomic(path, accepted)
    try:
        if selected(root, accepted, custom) != new_paths:
            raise ValueError('An explicit CLI, ROOT or PATH override still selects a different backend')
    except (ValueError, OSError, RuntimeError):
        guard._write_json_atomic(path, pinned)
        raise
    warnings = []
    for app in candidates:
        protected = {guard._find_owning_dir(root, p) for p in (active[app], new_paths[app])}
        _, _, issues = guard._prune_old_versions(root, app, max(2, keep_versions), protected)
        warnings.extend(issues)
    result['prune_warnings'] = warnings
    return result


def note_activation(ledger, result, state):
    with runtime_common.file_lock(ledger / '.review.lock', busy_message='Review ledger is busy'):
        path = ledger / 'review.json'
        data = core.read_json(path)
        if result['status'] in ('upgraded', 'rolled_back'):
            for app in APPS:
                version = state['verified_versions'][app]['version']
                data['components'][app].update(installed_version=version, runtime_verified_version=version)
        data['last_activation'] = result
        guard._write_json_atomic(path, data)
        craft_review.write_summary(ledger, data)


def unresolved_changes(components, updates):
    blocked = []
    parse = software_detection.parse_semver
    for app, entry in updates.items():
        for tag, release in components[app]['releases'].items():
            if parse(entry['local_version']) < parse(tag) <= parse(entry['latest_tag']):
                for key, row in release['changes'].items():
                    if row['decision'] == 'needs-adaptation':
                        reason = 'needs-adaptation'
                    elif row['decision'] != 'pending' and (not row['impact'].strip() or not row['evidence'].strip()):
                        reason = 'missing impact or evidence'
                    else:
                        continue
                    blocked.append(dict(app=app, tag=tag, key=key, reason=reason))
    return blocked


def run(root, state, directory, *, custom_tools, rollback, min_age_hours, keep_versions, dry_run, retry_failed, timeout):
    path = root / 'upstream-state.json'
    if rollback:
        from craft_activation import rollback as restore
        result = restore(root, path)
        if directory:
            try:
                note_activation(Path(directory).resolve(), result, core.read_json(path))
            except (OSError, ValueError) as exc:
                result['ledger_warning'] = str(exc)
        return result
    if not directory:
        raise ValueError('Select the review directory for this managed pair with --review-dir')
    ledger = Path(directory).expanduser().resolve()
    current = selected(root, state, custom_tools)
    # For an isolated tools directory, run the same probe against its own binaries.
    env = guard._temp_cli_env(current['filmcraft'], current['effectcraft']) if custom_tools else nullcontext()
    with env:
        scan = guard.upstream_check(timeout=timeout)
        if scan['status'] != 'ok':
            return dict(status='failed', errors={app:e['error'] for app,e in scan['apps'].items() if not e['fetch_ok']})
        updates = {app:e for app,e in scan['apps'].items() if e['update_available']}
        held = [app for app,e in updates.items() if state.get('rolled_back_tags', {}).get(app) == e['latest_tag']]
        if held and not retry_failed:
            return dict(status='deferred', held_after_rollback=held)
        for entry in updates.values():
            age = guard._release_age_hours(entry['published_at'], datetime.now(timezone.utc))
            if min_age_hours and (age is None or age < min_age_hours):
                return dict(status='deferred', reason='release cooldown', tag=entry['latest_tag'])
        if dry_run:
            return dict(status='dry_run_updates_available' if updates else 'up_to_date',
                        candidates={a:e['latest_tag'] for a,e in updates.items()})
        if not updates:
            # Record new review sources even if another installer already updated the workstation.
            review = craft_review.review(scan, ledger, verify=False, timeout=timeout)
            return dict(status='up_to_date' if review['status'] == 'passed' else 'failed', review=review)
    # Keep candidate files on the destination volume until both the comparison and activation finish.
    with tempfile.TemporaryDirectory(dir=root, prefix='.craft-candidate-') as tmp:
        staged = Path(tmp)
        with guard._temp_cli_env(current['filmcraft'], current['effectcraft']):
            review = craft_review.review(scan, ledger, verify=True, timeout=timeout, stage_dir=staged)
        if review['status'] != 'passed':
            result = dict(status='blocked', reason='pair review did not pass', review=review)
            if review.get('receipt'):
                guard._write_json_atomic(Path(review['receipt']).with_name('activation.json'), result)
            try:
                note_activation(ledger, result, state)
            except (OSError, ValueError) as exc:
                result['ledger_warning'] = str(exc)
            return result
        receipt = core.read_json(review['receipt'])
        failure = None
        with runtime_common.file_lock(ledger / '.review.lock', busy_message='Review ledger is busy'):
            data = core.read_json(ledger / 'review.json')
            blockers = unresolved_changes(data['components'], updates)
            if blockers:
                result = dict(status='blocked', changes=blockers, review=review)
            else:
                try:
                    result = activate(root, state, scan, receipt, staged, ledger, custom=custom_tools, keep_versions=keep_versions)
                except (OSError, ValueError, RuntimeError) as exc:
                    failure = exc
                    result = dict(status='failed', error=str(exc), review=review)
                else:
                    try:
                        receipt_rel = Path(review['receipt']).relative_to(ledger).as_posix()
                        covered = craft_review.record_pair_acceptance(data, updates, receipt_rel, result['checked_at'])
                        if covered:
                            result['pair_accepted_changes'] = covered
                            guard._write_json_atomic(ledger / 'review.json', data)
                    except (OSError, ValueError) as exc:
                        result['ledger_warning'] = str(exc)
        if result['status'] != 'upgraded':
            guard._write_json_atomic(Path(receipt['directory']) / 'activation.json', result)
            try:
                note_activation(ledger, result, state)
            except (OSError, ValueError) as exc:
                result['ledger_warning'] = str(exc)
            if failure is not None:
                raise failure
            return result
        try:
            guard._write_json_atomic(Path(receipt['directory']) / 'activation.json', result)
            note_activation(ledger, result, core.read_json(path))
        except (OSError, ValueError) as exc:
            result['ledger_warning'] = str(exc)
        upgraded = result.get('upgraded') or []
        if not custom_tools and upgraded:
            upgraded_tags = {app: scan['apps'][app]['latest_tag'] for app in upgraded}
            result['cloud_linux_sync'] = guard.sync_cloud_linux_tools(
                list(upgraded), target_tags=upgraded_tags, timeout=timeout,
            )
        return result
