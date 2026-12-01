"""Durable release-by-release review and isolated comparison of the two Craft backends."""
from datetime import datetime, timezone
from contextlib import nullcontext
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from PIL import Image, ImageChops, ImageStat

import upstream_guard as guard
import file_hash
import runtime_common
import runtime_core as core
from openedit_engine import software_backends, software_detection


def release_range(repo, base, latest, timeout):
    """Return all stable releases in (base, latest], even if publication order differs."""
    parse = software_detection.parse_semver
    low, high = parse(base), parse(latest)
    if not low or not high or low > high:
        raise ValueError(f'Invalid release range for {repo}: {base}..{latest}')
    if low == high:
        return []
    releases = {}
    found_base = False
    page = 1
    while True:
        batch = guard._github_json(repo, f'releases?per_page=100&page={page}', timeout=timeout)
        if not isinstance(batch, list):
            raise ValueError(f'Invalid releases response for {repo}')
        for release in batch:
            tag = release['tag_name']
            version = parse(tag)
            if version == low and not (release['prerelease'] or release['draft']):
                found_base = True
            if version and low < version <= high and not (release['prerelease'] or release['draft']):
                releases[tag] = release
        if len(batch) < 100:
            break
        page += 1
    if not found_base or latest not in releases:
        raise ValueError(f'Range endpoint missing from {repo} listing: {base}..{latest}')
    return sorted(releases.values(), key=lambda r: parse(r['tag_name']))


def compare_changes(repo, previous, tag, timeout):
    commits = {}
    page = 1
    while True:
        comparison = guard._github_json(repo, f'compare/{previous}...{tag}?per_page=100&page={page}', timeout=timeout)
        if comparison['status'] not in ('ahead', 'identical'):
            raise ValueError(f'{previous}..{tag} is not a forward history; inspect both branches')
        before = len(commits)
        for commit in comparison['commits']:
            commits[commit['sha']] = commit['commit']['message'].splitlines()[0]
        if len(commits) == comparison['total_commits']:
            break
        if len(comparison['commits']) < 100 or before == len(commits):
            raise ValueError(f'Incomplete commit comparison for {repo} {previous}..{tag}')
        page += 1
    return commits


def capture(release, previous, repo, timeout):
    tag = release['tag_name']
    body = release.get('body') or ''
    content = re.split(r'(?im)^##\s+New Contributors\s*$|^\*\*Full Changelog\*\*', body, maxsplit=1)[0]
    bullets = re.split(r'(?m)^\s*[-*+]\s+', content)
    changes = [part.split('\n\n')[0].strip() for part in bullets[1:]]
    if not changes:
        changes = [body.strip() or 'No release notes; inspect the tag comparison']
    rows = {}
    for change in changes:
        if not change:
            continue
        pr = re.search(r'/pull/(\d+)\b', change)
        digest = hashlib.sha256(change.encode()).hexdigest()[:16]
        key = f'PR-{pr[1]}' if pr else digest
        if key in rows:
            key += '-' + digest
        rows[key] = dict(change=change, impact='', decision='pending', evidence='')
    compare = f'https://github.com/{repo}/compare/{previous}...{tag}'
    declared = re.search(r'(?im)^\*\*Full Changelog\*\*:\s*(https://\S+)', body)
    source = 'release-notes'
    if len(bullets) == 1 or (declared and declared[1] != compare):
        commits = compare_changes(repo, previous, tag, timeout)
        rows = {sha: dict(change=title, url=f'https://github.com/{repo}/commit/{sha}',
                          impact='', decision='pending', evidence='') for sha, title in commits.items()}
        source = 'tag-comparison'
    return dict(tag=tag, url=release['html_url'], published_at=release['published_at'],
                compare=compare, source=source, notes=body, changes=rows)


def progress(component):
    assessed = component['from_tag']
    pending = 0
    decisions = {}
    for tag, release in component['releases'].items():
        for row in release['changes'].values():
            state = row['decision']
            if (state not in ('verified', 'unaffected', 'deferred', 'needs-adaptation')
                    or not row['impact'].strip() or not row['evidence'].strip()):
                pending += 1
                state = 'pending'
            decisions[state] = decisions.get(state, 0) + 1
        if not pending:
            assessed = tag
    return dict(assessed_through=assessed, pending_items=pending, decisions=decisions)


# Search hints for reviewers. Only a recorded assessment can advance the review cursor.
def suggested_checks(title, component):
    topics = (
        (r'caption|subtitle|timecode|time format', '旧工程字幕起止帧、剪切后随动、成片字幕'),
        (r'audio|mixdown|voice.over|\bpcm\b', '混音导出、起点同步及音轨内容'),
        (r'timeline|sequence|keyframe|ripple|\btrim\b', '时间线局部改稿与旧工程回放'),
        (r'alpha|matte|opacity|blend|composit|prores', '透明 MOV 的 Alpha 与成片合成像素'),
        (r'export|encoder|codec|decoder|long.gop', '实际素材读取、分段导出、严格解码与帧数'),
        (r'\bmcp\b|\bcli\b|scripting', '工作台实际调用的 CLI/MCP 参数和返回值'),
    )
    matches = [check for pattern, check in topics if re.search(pattern, title, re.I)]
    if matches:
        return matches
    return ['核对主剪辑适配器的实际调用'] if component == 'filmcraft' else ['核对动效适配器的实际调用']


def collect(entry, component, timeout):
    latest = entry['latest_tag']
    component['installed_version'] = entry['local_version']
    component['runtime_verified_version'] = entry.get('local_baseline', {}).get('runtime_verified_version')
    component['seen_tag'] = latest
    previous = component['from_tag']
    # Keep review decisions from previous runs. Re-fetch the range to catch amended notes.
    for release in release_range(entry['repo'], previous, latest, timeout):
        record = capture(release, previous, entry['repo'], timeout)
        tag = record['tag']
        before = component['releases'].get(tag, {})
        for key, row in record['changes'].items():
            saved = before.get('changes', {}).get(key)
            if saved and row['change'] == saved['change']:
                record['changes'][key] = saved
            record['changes'][key]['suggested_checks'] = suggested_checks(row['change'], entry['repo'].split('/')[-1])
        superseded = [row for key, row in before.get('changes', {}).items()
                      if row.get('decision') != 'pending' and row != record['changes'].get(key)]
        if superseded or before.get('superseded_assessments'):
            record['superseded_assessments'] = before.get('superseded_assessments', []) + superseded
        component['releases'][tag] = record
        previous = tag
    component['releases'] = dict(sorted(component['releases'].items(),
                                       key=lambda item: software_detection.parse_semver(item[0])))
    component.update(progress(component))


def record_pair_acceptance(data, updates, receipt, accepted_at):
    """Stamp upgrade-range rows that still lack a human assessment with the real pair receipt.

    Only pending rows with no human conclusion are stamped; impact/evidence/decision are
    never overwritten. The stamp records that the row was accepted by the pair comparison
    only and has not been individually verified.
    """
    parse = software_detection.parse_semver
    covered = []
    for app, entry in updates.items():
        for tag, release in data['components'][app]['releases'].items():
            if parse(entry['local_version']) < parse(tag) <= parse(entry['latest_tag']):
                for key, row in release['changes'].items():
                    if row['decision'] == 'pending' and (not row['impact'].strip() or not row['evidence'].strip()):
                        row['pair_acceptance'] = dict(receipt=receipt, accepted_at=accepted_at,
                                                      individually_verified=False)
                        covered.append(dict(app=app, tag=tag, key=key))
    return covered


def render_pair(directory, binaries):
    report = guard.contract_check(out_dir=directory, filmcraft_cli=binaries['filmcraft'],
                                  effectcraft_cli=binaries['effectcraft'])
    for name, binary in binaries.items():
        report[name]['cli_sha256'] = file_hash.sha256(binary)
    if report['status'] == 'passed':
        export = core.probe(directory / 'final.mp4')
        report['media'] = {k: export[k] for k in ('duration_us', 'fps', 'width', 'height', 'audio_codec',
                                                   'video_codec', 'sample_rate', 'channels', 'pix_fmt')}
        build = core.read_json(directory / 'build' / 'build-report.json')
        report['preview'] = build['previews'][0]['path']
        report['decoded_streams'] = stream_hashes(directory / 'final.mp4')
        report['project'] = build['project']
    return report


def stream_hashes(movie):
    return core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-i', movie, '-map', '0:v:0',
                     '-map', '0:a:0', '-f', 'streamhash', '-hash', 'sha256', '-']).stdout.splitlines()


def stage(app, entry, directory, cache, timeout):
    repo = entry['repo']
    rel = guard._fetch_github_latest_release(repo, timeout=timeout)
    if rel['tag_name'] != entry['latest_tag']:
        raise ValueError(f'{app} release changed during review; rescan')
    version = entry['latest_version']
    asset, sums = guard._select_portable_asset(app, version, rel['assets'])
    if not asset or asset['name'] != f'{app}-{version}-windows-{guard._windows_arch()}-portable.zip':
        raise ValueError(f'Missing exact portable release for {app} {version}')
    digest = guard._expected_sha256(asset, sums, repo, timeout=timeout)
    if not digest:
        raise ValueError(f'Missing official SHA-256 for {app} {version}')
    cache.mkdir(exist_ok=True)
    archive = cache / (digest + '.zip')
    if not file_hash.matches(archive, digest):
        pending = cache / (digest + '.partial')
        guard._download_verified_zip(asset['download_url'], pending, digest, repo, timeout=max(timeout, 120))
        os.replace(pending, archive)
    folder = directory / app
    guard._safe_extract_zip(archive, folder)
    cli = guard._find_staged_cli(folder, app)
    output = core.run([cli, '--version']).stdout
    if not re.search(r'(?<![\d.])' + re.escape(version) + r'(?![\d.])', output):
        raise ValueError(f'{app} executable version differs from {version}: {output}')
    return cli, dict(tag=rel['tag_name'], asset=asset['name'], sha256=digest)


def compare_pair(scan, root, timeout, *, stage_dir=None):
    from uuid import uuid4
    run = root / 'runs' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + uuid4().hex[:8])
    run.mkdir(parents=True)
    receipt = dict(status='failed', archives={}, directory=str(run))
    try:
        runtime = runtime_common.runtime_source_identity(Path(__file__).resolve().parents[1])
        receipt['runtime_sha256'] = hashlib.sha256(json.dumps(runtime, sort_keys=True).encode()).hexdigest()
        installed = {app: software_detection.find_craft_cli(app) for app, _ in guard.TRACKED_REPOS}
        receipt['installed'] = render_pair(run / 'installed', installed)
        with (nullcontext(stage_dir) if stage_dir is not None else
              tempfile.TemporaryDirectory(prefix='openedit-craft-candidate-')) as tmp:
            candidate = dict(installed)
            for app, _ in guard.TRACKED_REPOS:
                entry = scan['apps'][app]
                if receipt['installed'][app]['version'] != entry['local_version']:
                    raise ValueError('Installed pair changed during review')
                if software_detection.parse_semver(entry['latest_tag']) < software_detection.parse_semver(entry['local_version']):
                    raise ValueError(f'{app} is ahead of the latest stable release')
                if entry['local_version'] != entry['latest_version']:
                    candidate[app], receipt['archives'][app] = stage(app, entry, Path(tmp), root / 'archives', timeout)
            new = (render_pair(run / 'candidate', candidate) if candidate != installed else receipt['installed'])
            receipt['same_binaries'] = candidate == installed
            receipt['candidate'] = new
            if receipt['installed']['status'] == new['status'] == 'passed' and candidate != installed:
                old_project = Path(receipt['installed']['project'])
                before = file_hash.sha256(old_project)
                # Open the old project with the candidate in a read-only export session.
                playback = {}
                for label, pair in [('installed', installed), ('candidate', candidate)]:
                    movie = run / f'old-project-in-{label}.mp4'
                    with guard._temp_cli_env(pair['filmcraft'], pair['effectcraft']):
                        guard.filmcraft_backend.export_project(old_project, movie)
                    playback[label] = stream_hashes(movie)
                receipt['old_project'] = dict(sha256=before, unchanged=file_hash.matches(old_project, before),
                                              streams_match=playback['installed'] == playback['candidate'], playback=playback)
        old = receipt['installed']
        if old['status'] == new['status'] == 'passed':
            with Image.open(old['preview']) as a, Image.open(new['preview']) as b:
                diff = ImageChops.difference(a.convert('RGB'), b.convert('RGB'))
                receipt['preview_mean_abs_rgb'] = ImageStat.Stat(diff).mean
            receipt['media_matches'] = old['media'] == new['media']
            receipt['decoded_streams_match'] = old['decoded_streams'] == new['decoded_streams']
            old_project = receipt.get('old_project', {})
            old_ok = old_project.get('unchanged', True) and old_project.get('streams_match', True)
            same = receipt['media_matches'] and receipt['decoded_streams_match'] and not any(receipt['preview_mean_abs_rgb'])
            receipt['status'] = 'passed' if same and old_ok else 'needs-review'
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        receipt['error'] = str(exc)
    guard._write_json_atomic(run / 'result.json', receipt)
    return receipt


def write_summary(root, ledger):
    def cell(value):
        return html.escape(str(value)).replace('|', '&#124;').replace('[', '&#91;').replace('\n', ' ')

    labels = {'verified': '定向验证', 'unaffected': '当前流程不受影响', 'deferred': '暂缓',
              'needs-adaptation': '需要适配', 'pending': '待评估'}
    lines = ['# Craft 上游变更与验收', '', f"最近扫描 {ledger['last_scan']}。逐项决定保存在同目录 review.json。", '']
    activation = ledger.get('last_activation')
    if activation:
        lines.extend([f"最近一次版本切换：{cell(activation['status'])}。正式使用的版本见各组件的“本机使用”。", ''])
    pair = ledger.get('last_pair_check')
    if pair:
        receipt = Path(pair['receipt'])
        path = (Path('runs') / receipt.parent.name / receipt.name).as_posix()
        versions = '、'.join(f'{app} {tag}' for app, tag in pair['tags'].items())
        lines.extend([f"最近一次组合验收为 {versions}，结果 {pair['status']}。[实测回执]({path})", ''])
        for app, coverage in pair.get('command_change_verification', {}).items():
            verified = coverage['invoked_in_passing_suite']
            pending = coverage['without_passing_direct_case']
            if verified or pending:
                lines.append(f"{cell(app)} 本次新增或变更的 {len(verified) + len(pending)} 条命令中，"
                             f"{len(verified)} 条已在通过的用例中直接调用。")
                if pending:
                    lines.append('尚缺直接验证的命令包括 ' + '、'.join(cell(name) for name in pending) + '。')
                lines.append('')
    for name, component in ledger['components'].items():
        lines.extend([f'## {name}', ''])
        if name in ledger['errors']:
            lines.extend([f"本次扫描未完成。{cell(ledger['errors'][name])}", ''])
        lines.extend([f"本机使用 {component.get('installed_version') or '未知'}，上游已发现 "
                      f"{component.get('seen_tag') or '未知'}，连续评估至 {progress(component)['assessed_through']}。", ''])
        for tag, record in component['releases'].items():
            lines.extend([f'### {tag}', '', f"[发布说明]({record['url']}) · [相邻版本差异]({record['compare']})",
                          '', '| 上游条目 | 对工作台的影响 | 决定 | 依据或待验内容 |', '|---|---|---|---|'])
            for row in record['changes'].values():
                title = row['change'].split(' by @')[0]
                impact = row['impact'] or '待核对：' + '、'.join(row.get('suggested_checks', []))
                if row['evidence']:
                    evidence = cell(row['evidence'])
                elif row.get('pair_acceptance'):
                    evidence = '成对验收通过，未专项验证（[实测回执](' + row['pair_acceptance']['receipt'] + ')）'
                else:
                    evidence = '尚无逐项实测'
                lines.append('| ' + ' | '.join([cell(title), cell(impact),
                    cell(labels.get(row['decision'], row['decision'])), evidence]) + ' |')
            lines.append('')
    pending = root / '.review-summary.tmp'
    pending.write_text('\n'.join(lines), encoding='utf-8')
    os.replace(pending, root / 'review.md')


def review(scan, directory, *, verify, timeout, stage_dir=None):
    root = Path(directory).resolve()
    root.mkdir(parents=True, exist_ok=True)
    ledger = root / 'review.json'
    errors = {}
    with runtime_common.file_lock(root / '.review.lock', busy_message='Another Craft review is running'):
        data = core.read_json(ledger) if ledger.exists() else dict(schema_version=1, components={})
        if data.get('schema_version') != 1:
            raise ValueError('Unsupported Craft review ledger version')
        catalog = {item['id']: item for item in software_backends.catalog()}
        for app, _ in guard.TRACKED_REPOS:
            entry = scan['apps'][app]
            component = data['components'].setdefault(app, dict(repo=entry['repo'], releases={},
                from_tag='v' + entry['local_baseline']['verified_baseline']))
            component['roles'] = catalog[app]['admitted_roles']
            component['adapter'] = f'runtime/scripts/{app}_backend.py'
            if not entry['fetch_ok']:
                errors[app] = entry['error']
                continue
            try:
                collect(entry, component, timeout)
            except (OSError, ValueError, RuntimeError) as exc:
                errors[app] = str(exc)
        data.update(last_scan=scan['checked_at'], errors=errors)
        guard._write_json_atomic(ledger, data)
        result = dict(status='failed' if errors else 'passed', ledger=str(ledger), errors=errors,
                      progress={app: progress(c) for app, c in data['components'].items()})
        if verify and not errors:
            pair = compare_pair(scan, root, timeout, stage_dir=stage_dir)
            result.update(status=pair['status'], receipt=str(Path(pair['directory']) / 'result.json'))
            coverage = {app: entry['command_change_verification'] for app, entry in pair.get('candidate', {}).items()
                        if app in data['components'] and 'command_change_verification' in entry}
            data['last_pair_check'] = dict(status=pair['status'], receipt=Path(result['receipt']).relative_to(root).as_posix(),
                                          tags={app: scan['apps'][app]['latest_tag'] for app, _ in guard.TRACKED_REPOS},
                                          command_change_verification=coverage)
            guard._write_json_atomic(ledger, data)
        write_summary(root, data)
        result['summary'] = str(root / 'review.md')
        return result
