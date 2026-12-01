"""EffectCraft 0.26.0 media-management live regression through the public stdio MCP.

Covers previously uncovered footage commands against a throwaway project: proxy switch
pixels (``file.setProxy`` / ``file.useProxy`` / ``file.setProxyNone``), ``file.createProxy``
comp configuration, ``file.interpretFootage`` readback, offline relink
(``footage.missing`` / ``footage.relink``), folder relink (``file.relinkFootage`` dry-run
then real) and ``file.collectFiles`` with a self-contained reopen plus a ProRes 4444 RGBA
(``yuva444p12le``) transparent export that is strictly decoded. Self-containment is proven
physically: after collecting, the original source media is moved out of reach and the
collected project must still report no missing footage and render identical pixels. The
source project and the source media hashes are asserted unchanged across every edit.

Native quirks recorded as evidence, not failures: ``file.createProxy`` routes its ``item``
argument as a composition id (pass ``comp``) and materializes the proxy movie headlessly,
possibly after the calling session returns; ``footage.info`` takes no argument and reports
the item opened by ``footage.open``.
"""
from pathlib import Path
import json
import tempfile
from shutil import move

from PIL import Image

import runtime_core as core
from craft_rpc import extract_png_bytes
from file_hash import sha256
from effectcraft_native_cases import _command, _require, _tool


WIDTH, HEIGHT, FPS, FRAMES = 160, 96, 8, 8
PROXY_WIDTH, PROXY_HEIGHT = 80, 48


def _png(reply, path):
    payload = extract_png_bytes(reply)
    _require(payload is not None, 'render_frame returned no inline PNG')
    Path(path).write_bytes(payload)
    return path


def _diff(a, b):
    left = Image.open(a).convert('RGBA').tobytes()
    right = Image.open(b).convert('RGBA').tobytes()
    _require(len(left) == len(right), 'Render sizes differ')
    return sum(left[i:i + 4] != right[i:i + 4] for i in range(0, len(left), 4))


def _streams(path):
    out = core.run([core.tool('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-count_frames',
                    '-show_entries', 'stream=codec_name,profile,pix_fmt,width,height,nb_read_frames',
                    '-of', 'json', str(path)])
    return json.loads(out.stdout)['streams']


def _media(work):
    for index in range(FRAMES):
        image = Image.new('RGB', (WIDTH, HEIGHT))
        pixels = image.load()
        for y in range(HEIGHT):
            for x in range(WIDTH):
                pixels[x, y] = (235, 235, 235) if ((x // 8) + (y // 8)) % 2 == 0 else (20, 20, 20)
        image.save(work / f'plate{index:03}.png')
    clip = work / 'clip.mp4'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-framerate', str(FPS), '-i', str(work / 'plate%03d.png'),
              '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(clip)])
    proxy = work / 'proxy.mov'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-i', str(clip),
              '-vf', f'scale={PROXY_WIDTH}:{PROXY_HEIGHT}',
              '-c:v', 'libx264', '-crf', '10', '-pix_fmt', 'yuv420p', str(proxy)])
    return clip, proxy


def verify(run, root):
    """Run via run(backend, calls, project=None); return per-command evidence and checks."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='ec-media-'))
    clip, proxy = _media(work)
    base = work / 'base.ecproj'
    checks = {}

    def job(calls, proj=None):
        results = run('effectcraft', calls, project=str(proj) if proj is not None else None)
        _require(isinstance(results, list) and len(results) == len(calls),
                 'Native runner must return one ordered result per call')
        return results

    def check(name, action, *dependencies):
        blocked = [key for key in dependencies if checks[key]['status'] != 'passed']
        if blocked:
            checks[name] = {'status': 'blocked', 'blocked_by': blocked}
            return None
        try:
            evidence = action()
        except Exception as exc:
            checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            return None
        checks[name] = {'status': 'passed', **evidence}
        return evidence

    setup = job([
        _tool('open_project', new=True),
        _command('file.import', paths=[str(clip)], importAs='footage', newComp=True),
        _tool('get_comp'),
        _tool('save_project', path=str(base)),
    ])
    item = setup[1]['items'][0]
    comp = setup[2]['id']
    base_hash, clip_hash = sha256(base), sha256(clip)

    comp_proxy = work / 'comp-proxy.mov'
    revised = work / 'revised.ecproj'
    proxy_session = job([
        _command('file.setProxy', path=str(proxy), item=item),
        _command('footage.open', item=item),
        _command('footage.info'),
        _command('file.useProxy', item=item, on=True),
        _tool('render_frame', time=0, transparent=True, max_side=0),
        _command('file.useProxy', item=item, on=False),
        _tool('render_frame', time=0, transparent=True, max_side=0),
        _command('file.setProxyNone', item=item),
        _command('file.createProxy', kind='movie', comp=comp, output=str(comp_proxy), resolution=0.5),
        _tool('save_project', path=str(revised)),
    ], proj=base)
    proxy_on = _png(proxy_session[4], work / 'proxy-on.png')
    proxy_off = _png(proxy_session[6], work / 'proxy-off.png')

    def proxy_switch():
        attached = proxy_session[0]
        difference = _diff(proxy_on, proxy_off)
        _require(attached['width'] == PROXY_WIDTH and attached['height'] == PROXY_HEIGHT
                 and attached['items'] == [item] and difference > 1000,
                 f'Proxy switch did not change the rendered pixels: {attached} diff={difference}')
        _require(proxy_session[3]['on'] is True and proxy_session[5]['on'] is False
                 and proxy_session[7]['items'] == [item],
                 f'useProxy/setProxyNone did not toggle the footage proxy: {proxy_session[3]} / '
                 f'{proxy_session[5]} / {proxy_session[7]}')
        return {'proxy_size': [attached['width'], attached['height']],
                'on_off_pixel_diff': difference, 'pixels': WIDTH * HEIGHT,
                'proxy_on_png': str(proxy_on), 'proxy_off_png': str(proxy_off)}

    def create_proxy():
        configured = proxy_session[8]
        _require(configured['kind'] == 'movie' and configured['comp'] == comp
                 and configured['output'] == str(comp_proxy),
                 f'createProxy did not register the comp proxy output: {configured}')
        return {'configured': configured, 'materialized_headless': comp_proxy.exists(),
                'note': 'item argument is routed as a composition id; the proxy movie materializes '
                        'headlessly, possibly after the calling session returns'}

    interpreted = work / 'interpreted.ecproj'
    interpret_session = job([
        _command('file.interpretFootage', item=item, frameRate=12),
        _command('footage.open', item=item),
        _command('footage.info'),
        _tool('save_project', path=str(interpreted)),
    ], proj=revised)

    def interpret_footage():
        applied = interpret_session[0]['items'][0]
        info = interpret_session[2]
        _require(applied['frameRate'] == 12.0 and info['frameRate'] == 12.0 and info['item'] == item,
                 f'interpretFootage frame rate not read back: {applied} / {info}')
        return {'applied_frame_rate': applied['frameRate'], 'info_frame_rate': info['frameRate'],
                'alpha': applied['alpha'], 'name': info['name']}

    moved = work / 'moved'
    moved.mkdir()
    move(str(clip), str(moved / 'clip.mp4'))
    relinked = work / 'relinked.ecproj'
    relink_session = job([
        _command('footage.missing'),
        _command('footage.relink', item=item, path=str(moved / 'clip.mp4')),
        _command('footage.missing'),
        _tool('render_frame', time=0, transparent=True, max_side=0),
        _tool('save_project', path=str(relinked)),
    ], proj=interpreted)
    relink_png = _png(relink_session[3], work / 'relinked.png')

    def offline_relink():
        before, restored, after = relink_session[0], relink_session[1], relink_session[2]
        _require([row['item'] for row in before['missing']] == [item]
                 and restored['relinked'] == [item] and restored['stillMissing'] == 0
                 and after['missing'] == [],
                 f'Offline relink did not restore the moved footage: {before} / {restored} / {after}')
        return {'missing_before': before['missing'], 'relinked': restored['relinked'],
                'still_missing': restored['stillMissing'], 'relinked_png': str(relink_png)}

    moved2 = work / 'moved2'
    moved2.mkdir()
    move(str(moved / 'clip.mp4'), str(moved2 / 'clip.mp4'))
    folder_linked = work / 'folder-linked.ecproj'
    folder_session = job([
        _command('footage.missing'),
        _command('file.relinkFootage', folder=str(moved2), dryRun=True, wait=True),
        _command('file.relinkFootage', folder=str(moved2), dryRun=False, wait=True),
        _command('footage.missing'),
        _tool('save_project', path=str(folder_linked)),
    ], proj=relinked)

    def folder_relink():
        dry, real = folder_session[1], folder_session[2]
        _require(dry['dryRun'] is True and dry['matched'] >= 1 and dry['relinked'] == 0
                 and real['dryRun'] is False and real['relinked'] >= 1
                 and folder_session[3]['missing'] == [],
                 f'Folder relink dry-run/real differed: {dry} / {real}')
        confidence = dry['items'][0]['candidates'][0]['confidence']
        return {'dry_run_matched': dry['matched'], 'real_relinked': real['relinked'],
                'confidence': confidence, 'unresolved': real['unresolved']}

    collected = work / 'collected'
    collect_session = job([
        _command('file.collectFiles', folder=str(collected)),
    ], proj=folder_linked)
    collected_project = Path(collect_session[0]['project'])
    collected_copies = list(collected.rglob('clip.mp4'))
    quarantine = work / 'quarantine'
    quarantine.mkdir()
    move(str(moved2 / 'clip.mp4'), str(quarantine / 'clip.mp4'))

    def collect_files():
        result = collect_session[0]
        _require(result['copied'] >= 1 and result['errors'] == []
                 and collected_project.is_file() and len(collected_copies) == 1,
                 f'collectFiles did not produce a self-contained folder: {result}')
        copy_sha = sha256(collected_copies[0])
        _require(copy_sha == clip_hash, 'Collected footage copy differs from the source media')
        return {'copied': result['copied'], 'project': str(collected_project),
                'collected_footage': str(collected_copies[0]), 'collected_footage_sha256': copy_sha}

    mov = work / 'collected.mov'
    reopen_session = job([
        _command('footage.missing'),
        _tool('get_comp'),
        _tool('render_frame', time=0, transparent=True, max_side=0),
        _command('renderQueue.add', comp=comp, format='prores', output=str(mov), timeSpan='custom',
                 start=0, end=0.5, proresProfile='4444', audio='off', channels='rgba'),
        _command('renderQueue.render', wait=True),
    ], proj=collected_project)
    reopen_png = _png(reopen_session[2], work / 'collected.png')

    def reopen_prores():
        missing, added, rendered = reopen_session[0], reopen_session[3], reopen_session[4]
        _require(missing['missing'] == [],
                 f'Collected project is not self-contained after removing the source: {missing}')
        _require(added['frames'] == 4 and added['output']['channels'] == 'Rgba'
                 and rendered['failed'] == 0 and _diff(relink_png, reopen_png) == 0,
                 f'Collected reopen lost pixels or the ProRes queue item differs: {added} / {rendered}')
        core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
                  '-i', str(mov), '-map', '0:v:0', '-f', 'null', '-'])
        stream = _streams(mov)[0]
        _require(stream['codec_name'] == 'prores' and stream['profile'] == '4444'
                 and stream['pix_fmt'] == 'yuva444p12le' and stream['nb_read_frames'] == '4',
                 f'Collected export is not ProRes 4444 RGBA: {stream}')
        return {'mov': str(mov), 'sha256': sha256(mov), 'strict_decode': 'passed', 'stream': stream,
                'reopen_pixel_diff': _diff(relink_png, reopen_png), 'collected_png': str(reopen_png),
                'source_removed': True, 'missing_after_removal': missing['missing']}

    def source_hashes():
        _require(sha256(base) == base_hash and sha256(quarantine / 'clip.mp4') == clip_hash,
                 'Source project or source media hash changed during the media edits')
        return {'base_project_sha256': base_hash, 'source_media_sha256': clip_hash,
                'base_project': str(base), 'source_media_final': str(quarantine / 'clip.mp4')}

    check('file.setProxy+useProxy', proxy_switch)
    check('file.createProxy', create_proxy)
    check('file.interpretFootage', interpret_footage)
    check('footage.missing+relink', offline_relink, 'file.interpretFootage')
    check('file.relinkFootage', folder_relink, 'footage.missing+relink')
    check('file.collectFiles', collect_files, 'file.relinkFootage')
    check('prores4444_transparent', reopen_prores, 'file.collectFiles')
    check('source_hashes', source_hashes)

    passed = all(row['status'] == 'passed' for row in checks.values())
    return {'status': 'passed' if passed else 'failed', 'backend': 'effectcraft',
            'work_dir': str(work), 'project': str(collected_project), 'checks': checks}
