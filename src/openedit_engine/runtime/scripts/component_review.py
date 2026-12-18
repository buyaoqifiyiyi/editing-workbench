"""On-demand upstream observations for the non-Craft editing components."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
from http.client import HTTPException
from importlib.metadata import distributions
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request

import bootstrap_tools as bootstrap
import file_hash
import runtime_common
import runtime_core as core
import runtime_paths
import upstream_guard as guard


RELEASES = {
    'hyperframes': 'heygen-com/hyperframes',
    'scenes': 'Breakthrough/PySceneDetect',
    'rife': 'nihui/rife-ncnn-vulkan',
    'rvm': 'PeterL1n/RobustVideoMatting',
    'matanyone2': 'pq-yang/MatAnyone2',
    'piper': 'OHF-Voice/piper1-gpl',
    'gflow': 'ffroliva/gflow-cli',
    'deepfilternet': 'Rikorose/DeepFilterNet',
}
OPERATIONS = {
    'ffmpeg': 'inspect, normalize-media, export, audit, media-qc', 'hyperframes': 'render-overlay, build',
    'gsap': 'render-overlay, build', 'scenes': 'reference, shot-search',
    'gflow': 'gflow', 'colab': 'colab-sr, colab-3d, music-gen', 'deepfilternet': 'denoise-audio',
    'demucs': 'separate', 'whisper': 'transcribe', 'vad': 'auto-cut', 'face': 'auto-reframe, inspect',
    'birefnet': 'matting', 'rvm': 'matting', 'beat_this': 'music-structure', 'clap': 'sfx-search',
    'flow': 'motion-analyze', 'depth': 'depth', 'siglip2': 'shot-search', 'matanyone2': 'matting',
    'matanyone2_vendor': 'matting', 'depth_video': 'depth', 'video_depth_anything_vendor': 'depth',
    'allin1': 'music-structure', 'rife': 'interpolate', 'piper': 'voiceover',
    'torch_worker': 'matting, depth, music-structure',
    'blender_skills': 'blender', 'acestep': 'music-gen',
    'rclone': 'cloud', 'cloud_seedvr2': 'cloud', 'cloud_trellis': 'cloud',
    'cloud_practical_rife': 'cloud', 'cloud_whisperx': 'cloud',
    'cloud_birefnet_hr': 'cloud', 'cloud_sam2': 'cloud', 'cloud_siglip2': 'cloud',
    'cloud_whisper_v3': 'cloud', 'cloud_wan21_vace': 'cloud', 'cloud_qwen_vl': 'cloud',
    'cloud_qwen3_vl': 'cloud', 'cloud_trellis2': 'cloud', 'cloud_blender': 'cloud',
    'cloud_videoscore2': 'cloud', 'cloud_grounding_dino': 'cloud',
    'cloud_opencv_yunet': 'cloud', 'cloud_opencv_sface': 'cloud',
}

CLOUD_GROUP_ITEMS = (
    'rclone', 'cloud_seedvr2', 'cloud_trellis', 'cloud_trellis2', 'cloud_practical_rife', 'cloud_whisperx',
    'cloud_birefnet_hr', 'cloud_sam2', 'cloud_siglip2', 'cloud_whisper_v3',
    'cloud_wan21_vace', 'cloud_qwen_vl', 'cloud_qwen3_vl', 'cloud_blender',
    'cloud_videoscore2', 'cloud_grounding_dino', 'cloud_opencv_yunet', 'cloud_opencv_sface',
)

_CLOUD_HF_TARGETS = {
    'cloud_birefnet_hr': 'ZhengPeng7/BiRefNet_HR',
    'cloud_sam2': 'facebook/sam2.1-hiera-large',
    'cloud_siglip2': 'google/siglip2-so400m-patch16-384',
    'cloud_whisper_v3': 'openai/whisper-large-v3',
    'cloud_wan21_vace': 'Wan-AI/Wan2.1-VACE-1.3B-diffusers',
    'cloud_qwen_vl': 'Qwen/Qwen2.5-VL-7B-Instruct',
    'cloud_qwen3_vl': 'Qwen/Qwen3-VL-8B-Instruct',
    'cloud_videoscore2': 'TIGER-Lab/VideoScore2',
    'cloud_grounding_dino': 'IDEA-Research/grounding-dino-base',
    'cloud_opencv_yunet': 'opencv/face_detection_yunet',
    'cloud_opencv_sface': 'opencv/face_recognition_sface',
}

_CLOUD_PINNED_MAP = {
    'cloud_seedvr2': 'seedvr2',
    'cloud_trellis': 'trellis',
    'cloud_trellis2': 'trellis2',
    'cloud_practical_rife': 'practical_rife',
}


def _response(url, timeout):
    req = urllib.request.Request(url, headers={'User-Agent': 'OpenEdit-component-review'})
    open_url = urllib.request.urlopen
    if os.name == 'nt' and not ({'https', 'http', 'all'} & urllib.request.getproxies().keys()):
        # A standalone NO_PROXY makes urllib skip the configured Windows system proxy.
        proxies = urllib.request.getproxies_registry()
        if proxies:
            open_url = urllib.request.build_opener(urllib.request.ProxyHandler(proxies)).open
    with open_url(req, timeout=timeout) as response:
        return response.read().decode('utf-8')


def _version_line(path):
    result = subprocess.run([path, '-version'], capture_output=True, text=True, errors='replace', timeout=10,
                            check=True)
    return result.stdout.splitlines()[0]


def _local_cli_state(cli, version_arg):
    if not cli:
        return {'installed': False, 'path': None, 'installed_version': None}
    version = None
    try:
        result = subprocess.run([str(cli), version_arg], capture_output=True, text=True,
                                errors='replace', timeout=15, check=False)
        if result.returncode == 0:
            lines = [line.strip() for line in (result.stdout or result.stderr).splitlines() if line.strip()]
            if lines:
                match = re.search(r'\d+\.\d+(?:\.\d+)?(?:[-+.\w]*)?', lines[0])
                version = match.group(0) if match else lines[0]
    except (OSError, subprocess.SubprocessError):
        version = None
    return {'installed': True, 'path': str(cli), 'installed_version': version}


def _git_revision(folder):
    if not (folder / '.git').exists():
        return None
    result = subprocess.run(['git', '-C', str(folder), 'rev-parse', 'HEAD'], text=True,
                            capture_output=True, timeout=10, check=True)
    return result.stdout.strip()


def _hf_model(entry, timeout):
    files = entry['files']
    repo = files[0]['repo']
    info = json.loads(_response(f'https://huggingface.co/api/models/{repo}?blobs=true', timeout))
    siblings = {item['rfilename']: item for item in info['siblings']}
    upstream_files = {}
    local = {}
    tools = bootstrap.default_tools_dir()
    cache_snapshot = None
    if entry['id'] == 'whisper':
        from transcribe import resolve_model
        cache = tools / 'models' / ('models--' + repo.replace('/', '--'))
        if cache.is_dir() and any((cache / 'snapshots').glob('*/model.bin')):
            cache_snapshot = resolve_model(cache)
    for spec in files:
        name = spec['remote']
        meta = siblings.get(name)
        target = tools / spec['local']
        if not target.is_file() and cache_snapshot:
            target = cache_snapshot / name
        state = {'installed': target.is_file()}
        if not meta:
            upstream_files[name] = {'missing_upstream': True}
        else:
            expected = (meta.get('lfs') or {}).get('sha256')
            upstream_files[name] = {'blob': meta.get('blobId'), 'sha256': expected, 'size': meta.get('size')}
            if expected and state['installed']:
                state['sha256'] = file_hash.sha256(target)
                state['matches_upstream'] = state['sha256'] == expected
            elif state['installed'] and re.fullmatch(r'[0-9a-f]{40}', meta.get('blobId') or ''):
                digest = hashlib.sha1(f'blob {target.stat().st_size}\0'.encode())
                with target.open('rb') as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(block)
                state['git_blob'] = digest.hexdigest()
                state['matches_upstream'] = state['git_blob'] == meta['blobId']
        local[name] = state
    upstream = {'revision': info['sha'], 'source': f'https://huggingface.co/{repo}/commits/{info["sha"]}',
                'files': upstream_files, 'repository_files': sorted(siblings)}
    return upstream, {'catalog_files': local}


def _observe(name, timeout):
    tools = bootstrap.default_tools_dir()
    engine = bootstrap.default_engine_dir()
    entry = bootstrap.CATALOG_BY_ID.get('pyscenedetect' if name == 'scenes' else name, {})
    if name == 'rclone':
        release = guard._github_json('rclone/rclone', 'releases/latest', timeout=timeout)
        if release.get('draft') or release.get('prerelease'):
            raise ValueError('Expected stable rclone release')
        cli = runtime_paths.discover_rclone_cli()
        return (
            {'revision': release['tag_name'], 'source': release['html_url'], 'notes': (release.get('body') or '')[:500]},
            _local_cli_state(cli, 'version'),
        )
    if name in _CLOUD_PINNED_MAP:
        import cloud_tasks
        pkey = _CLOUD_PINNED_MAP[name]
        repo_url, pinned_sha = cloud_tasks.PINNED_CLOUD_REPOS[pkey]
        slug = repo_url.removeprefix('https://github.com/').removesuffix('.git')
        latest = guard._github_json(slug, 'commits?per_page=1', timeout=timeout)[0]
        return (
            {'revision': latest['sha'], 'source': latest['html_url'], 'notes': latest['commit']['message']},
            {'pinned_revision': pinned_sha, 'matches_pinned': latest['sha'] == pinned_sha},
        )
    if name == 'cloud_whisperx':
        info = json.loads(_response('https://pypi.org/pypi/whisperx/json', timeout))
        ver = info['info']['version']
        return {'revision': ver, 'source': f'https://pypi.org/project/whisperx/{ver}/'}, {'cloud_env': '/content/oe_venvs/whisperx'}
    if name in _CLOUD_HF_TARGETS:
        repo = _CLOUD_HF_TARGETS[name]
        info = json.loads(_response(f'https://huggingface.co/api/models/{repo}?blobs=false', timeout))
        siblings = sorted(item['rfilename'] for item in (info.get('siblings') or []) if 'rfilename' in item)
        return (
            {'revision': info['sha'], 'source': f'https://huggingface.co/{repo}/commits/{info["sha"]}'},
            {'repo': repo, 'file_count': len(siblings)},
        )
    if name == 'cloud_blender':
        tags = guard._github_json('blender/blender', 'tags?per_page=15', timeout=timeout)
        vers = [str(t.get('name') or '').lstrip('vV') for t in tags if re.match(r'^v?5\.2\.\d+$', str(t.get('name') or ''))]
        latest_ver = max(set(vers), key=lambda v: tuple(map(int, v.split('.')))) if vers else '5.2.3'
        return (
            {'revision': latest_ver, 'source': f'https://github.com/blender/blender/releases/tag/v{latest_ver}'},
            {'pinned_cloud_version': '5.2.3', 'matches_pinned': latest_ver == '5.2.3'},
        )
    if name == 'ffmpeg':
        url = 'https://ffmpeg.org/download.html'
        versions = re.findall(r'ffmpeg-(\d+\.\d+(?:\.\d+)?)\.tar\.xz', _response(url, timeout))
        if not versions:
            raise ValueError('No stable source release found on FFmpeg download page')
        version = max(versions, key=lambda value: tuple(map(int, value.split('.'))))
        binaries = {key: _version_line(path) for key, path in bootstrap._system_ffmpeg_status().items()}
        return {'revision': version, 'source': url, 'notes': f'https://github.com/FFmpeg/FFmpeg/blob/n{version}/Changelog'}, binaries
    if name in ('gsap', 'torch_worker'):
        url = 'https://registry.npmjs.org/gsap/latest' if name == 'gsap' else 'https://pypi.org/pypi/torch/json'
        info = json.loads(_response(url, timeout))
        if name == 'gsap':
            pkg = tools / 'hyperframes/node_modules/gsap/package.json'
            return {'revision': info['version'], 'source': url}, {
                'catalog_version': bootstrap.CATALOG_BY_ID['hyperframes']['packages'][1].split('@')[-1],
                'installed_version': core.read_json(pkg)['version'] if pkg.is_file() else None}
        worker = runtime_paths.discover_torch_worker_python()
        package_dirs = []
        if worker:
            root = worker.parent.parent
            package_dirs = [root / 'Lib/site-packages', *root.glob('lib/python*/site-packages')]
        installed_version = next((d.version for d in distributions(path=package_dirs)
                                  if (d.metadata['Name'] or '').lower() == 'torch'), None)
        return {'revision': info['info']['version'], 'source': 'https://pypi.org/project/torch/'}, {
            'worker_detected': worker is not None, 'installed_version': installed_version,
            'install_index': bootstrap.DEFAULT_TORCH_INDEX_URL}
    if name == 'colab':
        info = json.loads(_response('https://pypi.org/pypi/google-colab-cli/json', timeout))
        version = info['info']['version']
        cli = runtime_paths.discover_colab_cli()
        return (
            {
                'revision': version,
                'source': f'https://pypi.org/project/google-colab-cli/{version}/',
                'notes': f'https://github.com/googlecolab/google-colab-cli/tree/v{version}',
            },
            _local_cli_state(cli, 'version'),
        )
    if name == 'acestep':
        latest = guard._github_json('ACE-Music/ACE-Step-1.5', 'commits?per_page=1', timeout=timeout)[0]
        installed, found = bootstrap.detect_component(entry, tools, engine)
        return (
            {'revision': latest['sha'], 'source': latest['html_url'], 'notes': latest['commit']['message']},
            {'catalog_install_detected': installed, 'path': found},
        )
    if entry.get('files') and entry['files'][0]['kind'] == 'hf':
        return _hf_model(entry, timeout)
    if name == 'face' or entry.get('kind') == 'git_clone':
        if name == 'face':
            repo = 'opencv/opencv_zoo'
            endpoint = 'commits?path=models/face_detection_yunet&per_page=1'
            spec = entry['files'][0]
            target = tools / spec['local']
            local = {'selected_file': target.name, 'installed_sha256': file_hash.sha256(target) if target.is_file() else None}
        else:
            repo = entry['repo_url'].removeprefix('https://github.com/').removesuffix('.git')
            endpoint = 'commits?per_page=1'
            local = {'installed_revision': _git_revision(tools / entry['target_dir'])}
        latest = guard._github_json(repo, endpoint, timeout=timeout)[0]
        return {'revision': latest['sha'], 'source': latest['html_url'], 'notes': latest['commit']['message']}, local
    release = guard._github_json(RELEASES[name], 'releases/latest', timeout=timeout)
    if release.get('draft') or release.get('prerelease'):
        raise ValueError('Expected stable public release')
    upstream = {'revision': release['tag_name'], 'source': release['html_url'], 'notes': release.get('body') or ''}
    if name == 'piper':
        return upstream, {'configuration': 'Caller-supplied executable and voice'}
    if name in ('gflow', 'deepfilternet'):
        cli = runtime_paths.discover_gflow_cli() if name == 'gflow' else runtime_paths.discover_deepfilter_cli()
        return upstream, _local_cli_state(cli, '--version')
    installed, _ = bootstrap.detect_component(entry, tools, engine)
    local = {'catalog_install_detected': installed}
    if name == 'hyperframes':
        cli = runtime_paths.discover_hyperframes_cli()
        pkg = cli.parent.parent / 'package.json' if cli else None
        manifest = core.read_json(pkg) if pkg and pkg.is_file() else {}
        local.update(catalog_version=entry['packages'][0].split('@')[-1],
                     installed_version=manifest.get('version') if manifest.get('name') == 'hyperframes' else None)
    elif name == 'scenes':
        local['catalog_version'] = entry['package'].split('==')[-1]
        if installed:
            local['installed_version'] = next((d.version for d in distributions(path=[str(engine / entry['target_subdir'])])
                                               if d.metadata['Name'].lower() == 'scenedetect'), None)
    else:
        local['catalog_source'] = entry.get('url') or entry['files'][0]['url']
    return upstream, local


def _record(component, upstream, local, now):
    history = component.setdefault('history', [])
    previous = history[-1]['upstream'] if history else None
    if previous != upstream:
        change = {'upstream': upstream, 'first_seen': now, 'decision': 'pending', 'impact': '', 'evidence': ''}
        if previous:
            change['previous_revision'] = previous['revision']
            source = upstream.get('source', '')
            if previous['revision'] != upstream['revision'] and source.startswith('https://github.com/'):
                repo_url = '/'.join(source.split('/')[:5])
                change['compare'] = f'{repo_url}/compare/{previous["revision"]}...{upstream["revision"]}'
            elif source == 'https://ffmpeg.org/download.html':
                change['compare'] = f'https://github.com/FFmpeg/FFmpeg/compare/n{previous["revision"]}...n{upstream["revision"]}'
            elif source.startswith('https://pypi.org/project/google-colab-cli/'):
                change['compare'] = f'https://github.com/googlecolab/google-colab-cli/compare/v{previous["revision"]}...v{upstream["revision"]}'
            if 'files' in upstream:
                before, after = previous.get('files', {}), upstream['files']
                change['changed_catalog_files'] = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
                change['added_repository_files'] = sorted(set(upstream['repository_files']) - set(previous.get('repository_files', [])))
                change['removed_repository_files'] = sorted(set(previous.get('repository_files', [])) - set(upstream['repository_files']))
        history.append(change)
    component.update(local=local, checked_at=now)
    return history[-1]


def _write_summary(ledger, data):
    def cell(text):
        return str(text).replace('|', r'\|').replace('\n', ' ')

    lines = ['# 工作台组件上游记录', '', f"最近检查 {data['last_scan']['checked_at']}。",
             '', '| 组件 | 观察版本 | 工作台入口 | 决定 | 影响 | 证据 |',
             '| --- | --- | --- | --- | --- | --- |']
    for name, component in sorted(data['components'].items()):
        for row in component['history']:
            source = row['upstream']
            revision = f"[{source['revision']}]({source['source']})"
            lines.append('| ' + ' | '.join(map(cell, (name, revision, component['operations'], row['decision'],
                                                      row['impact'], row['evidence']))) + ' |')
    for name, message in data['last_scan']['errors'].items():
        lines.append(f'\n{name} 本轮获取失败：{message}')
    lines.extend(['', '## 最近一次成功观察', ''])
    for name, component in sorted(data['components'].items()):
        row = component['history'][-1]
        source = row['upstream']
        lines.append(f"### {name} · {source['revision']}")
        lines.append('')
        if row.get('compare'):
            lines.append(f"[与上次观察版本对比]({row['compare']})")
        if notes := source.get('notes'):
            if notes.startswith('https://') and not any(char.isspace() for char in notes):
                lines.append(f'[上游变更说明]({notes})')
            else:
                # Keep release notes as quoted text, including when they contain Markdown.
                lines.extend('> ' + line for line in notes[:700].splitlines())
                lines.append(f"[完整上游说明]({source['source']})")
        if 'changed_catalog_files' in row:
            changed = ', '.join(row['changed_catalog_files']) or '无'
            lines.append(f'工作台所用文件变化：{changed}。仓库另增 {len(row["added_repository_files"])} 个文件，移除 {len(row["removed_repository_files"])} 个。')
        if files := component['local'].get('catalog_files'):
            matches = sum(item.get('matches_upstream') is True for item in files.values())
            lines.append(f'本机与上游内容核对一致 {matches}/{len(files)} 个所用文件。')
        lines.append('')
    destination = ledger.with_suffix('.md')
    temporary = ledger.with_suffix('.md.tmp')
    temporary.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.replace(temporary, destination)


def scan(groups, directory, timeout):
    """Only explicitly selected groups are queried. Keep the last good observation on fetch failure."""
    if timeout <= 0:
        raise ValueError('timeout must be positive')
    names = []
    for group in dict.fromkeys(groups):
        if group == 'models':
            names.extend(n for n in OPERATIONS if n not in ('ffmpeg', 'hyperframes', 'gsap', 'scenes', 'gflow', 'colab', 'deepfilternet', *CLOUD_GROUP_ITEMS))
        elif group == 'cloud':
            names.extend(CLOUD_GROUP_ITEMS)
        else:
            names.extend(('hyperframes', 'gsap') if group == 'hyperframes' else (group,))
    ledger = Path(directory).expanduser().resolve() / 'component-review.json' if directory else None
    lock = runtime_common.file_lock(ledger.with_suffix('.lock'), busy_message='Component review in progress') if ledger else nullcontext()
    with lock:
        data = core.read_json(ledger) if ledger and ledger.exists() else {'schema_version': 1, 'components': {}}
        if data.get('schema_version') != 1 or not isinstance(data.get('components'), dict):
            raise ValueError('Unsupported component review ledger')
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        result = {}
        errors = {}
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = {name: pool.submit(_observe, name, timeout) for name in names}
            for name, future in futures.items():
                try:
                    upstream, local = future.result()
                    if not upstream.get('revision'):
                        raise ValueError('Upstream revision missing')
                except (OSError, HTTPException, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
                    errors[name] = str(exc)
                    continue
                component = data['components'].setdefault(name, {})
                component['operations'] = OPERATIONS[name]
                current = _record(component, upstream, local, now)
                result[name] = {**current, 'local': local, 'operations': component['operations']}
        data['last_scan'] = {'checked_at': now, 'groups': list(groups), 'errors': errors}
        if ledger:
            runtime_common.write_json_atomic(ledger, data)
            _write_summary(ledger, data)
        return {'status': 'failed' if errors else 'passed', 'ledger': str(ledger) if ledger else None,
                'components': result, 'errors': errors}
