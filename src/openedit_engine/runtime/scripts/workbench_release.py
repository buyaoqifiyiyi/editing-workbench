"""Read the public workbench release channel once on MCP connection."""
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import urllib.error
import urllib.request

from openedit_engine import __version__
from openedit_engine.software_detection import parse_semver

REPO = 'buyaoqifiyiyi/editing-workbench'
RELEASES = f'https://github.com/{REPO}/releases'


def _configured_proxy():
    for key in ('HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy'):
        if os.environ.get(key, '').strip():
            return ''
    cfg_path = status_path().parent / 'config.env'
    try:
        lines = cfg_path.read_text(encoding='utf-8-sig').splitlines()
    except OSError:
        return ''
    values = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        key, sep, val = stripped.partition('=')
        if sep:
            values[key.strip()] = val.strip().strip('"\'').strip()
    proxy = values.get('HTTPS_PROXY') or values.get('HTTP_PROXY') or ''
    return proxy if proxy.lower().startswith(('http://', 'https://')) else ''


def github(endpoint):
    req = urllib.request.Request(f'https://api.github.com/repos/{REPO}{endpoint}',
                                 headers={'User-Agent': 'openedit-workbench-release-check'})
    proxy = _configured_proxy()
    if proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
        with opener.open(req, timeout=10) as response:
            return json.load(response)
    with urllib.request.urlopen(req, timeout=10) as response:
        return json.load(response)


def check_release():
    try:
        release = github('/releases/latest')
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        # A private/missing repository and an empty release channel both return 404.
        github('')
        return {'status': 'no_stable_release', 'url': RELEASES}
    tag = release['tag_name']
    latest, installed = parse_semver(tag), parse_semver(__version__)
    if not latest or not latest[3] or release['draft'] or release['prerelease']:
        raise ValueError(f'Expected a stable workbench version tag, received {tag!r}')
    outcome = 'update_available' if latest > installed else 'up_to_date'
    return {'status': outcome, 'latest_tag': tag, 'url': RELEASES + '/tag/' + tag}


def status_path():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'OpenEditEngine' / 'workbench-release.json'


def status():
    try:
        value = json.loads(status_path().read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError('Invalid MCP update receipt')
        return value
    except FileNotFoundError:
        return {'status': 'not_checked'}
    except (OSError, ValueError) as exc:
        return {'status': 'unreadable', 'error': str(exc)}


def fresh(record):
    finished = record.get('finished_at')
    status_val = record.get('status')
    if status_val == 'no_stable_release':
        interval = 300
    elif status_val in ('update_available', 'up_to_date'):
        interval = 1800
    else:
        interval = 3600
    return (record.get('installed_version') == __version__ and isinstance(finished, (int, float))
            and 0 <= time.time() - finished < interval)


def launch():
    from openedit_engine.api import console_python

    if fresh(status()):
        return
    process = subprocess.Popen(
        [console_python(), str(Path(__file__).resolve())], stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        start_new_session=os.name != 'nt',
    )
    # Reap the one-shot worker without tying stdio or MCP shutdown to its lifetime.
    threading.Thread(target=process.wait, daemon=True).start()
    return process


def run():
    import runtime_common

    path = status_path()
    lock = runtime_common.acquire_file_lock(path.with_suffix('.lock'))
    if lock is None:
        return
    try:
        if fresh(status()):
            return
        record = {'status': 'checking', 'started_at': time.time(), 'installed_version': __version__, 'url': RELEASES}
        runtime_common.write_json_atomic(path, record)
        try:
            record.update(check_release())
        except Exception as exc:
            record.update(status='failed', error=str(exc))
        record['finished_at'] = time.time()
        runtime_common.write_json_atomic(path, record)
    finally:
        runtime_common.release_file_lock(lock)


if __name__ == '__main__':
    run()
