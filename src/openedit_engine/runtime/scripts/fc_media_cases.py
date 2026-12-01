"""Exercise media relocation, proxies and clip replacement on disposable camera originals."""
from io import BytesIO
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _check_png, _command, _require
import runtime_core as core


def verify(run_native, root, relink_template):
    root.mkdir(parents=True)
    original, moved = root / 'original', root / 'relocated'
    original.mkdir()
    moved.mkdir()
    files = [original / f'{color}.mp4' for color in ('red', 'blue')]
    for path in files:
        core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                  f'color={path.stem}:s=320x180:r=24:d=1', '-c:v', 'libx264', str(path)])

    def run(calls, project=None):
        return run_native('filmcraft', calls, project)

    saved, linked, proxy_project = [root / name for name in ('cut.fcproj', 'linked.fcproj', 'proxy.fcproj')]
    _, imported, _, _ = run([
        _command('file.newSequence', name='Relink', width=320, height=180, fps=24, video=1, audio=1),
        _call('media_import', paths=list(map(str, files))),
        {**_command('timeline.place', item=None, track='V1', frame=0, duration={'frame': 24}),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        _command('file.saveAs', path=str(saved))])
    ids = imported['items']
    red, blue = ids
    digest = sha256(saved)
    for path in files:
        path.rename(moved / path.name)
    red_path, blue_path = [str(moved / path.name) for path in files]
    missing, offline, remaining = run([_command('media.findMissing'), _command('media.offlineAll'),
                                       _command('media.autoRelink', folder=str(moved))], saved)
    _require(sorted(i['item'] for i in missing['missing']) == ids and sorted(offline['offline']) == ids
             and sorted(remaining['remaining']) == ids and not remaining['relinked'],
             'Auto relink changed a source explicitly kept offline')
    relink = {**relink_template, 'arguments': {**relink_template['arguments'], 'params': {'folder': str(moved)}}}
    found, auto, state, _ = run([_command('media.search', item=red, folder=str(moved)),
                                 relink, _command('media.status'),
                                 _command('file.saveCopy', path=str(linked))], saved)
    _require(found['results'][0]['candidates'][0]['identityMatch'] and not auto['remaining']
             and [(s['item'], s['path']) for s in state] == list(zip(ids, (red_path, blue_path)))
             and all(s['status'] == 'online' for s in state), 'Relocation did not restore both sources')
    marked, _, search, manual, color, presets, img = run([
        _command('media.makeOffline', items=[red], deleteFiles=False), _command('media.refreshChanged'),
        _command('media.search', item=red, folder=str(moved)),
        _command('media.relink', item=red, path=red_path, relinkOthers=False), _command('media.colorInfo', item=red),
        _command('media.proxyPresets'), _call('render_frame', max_side=160)], linked)
    _require(marked['offline'] == [red] and not marked['deleted'] and search['results'][0]['candidates'][0]['ok']
             and manual['relinked'][0]['item'] == red and color['effective'] == 'rec709', 'Manual relink failed')
    _check_png(img, root / 'relinked-red.png', 0)
    proxies = []
    for preset in (p for p in presets if p['proxy']):
        dest = root / preset['id']
        result, state = run([_command('media.createProxies', items=[red], destination=str(dest),
                                      preset=preset['id'], attach=True, wait=True), _command('media.status', item=red)], linked)
        path = Path(result['outputs'][0]['path'])
        _require(state[0]['proxy'] == {'online': True, 'path': str(path)}, 'Generated proxy did not attach')
        core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path), '-f', 'null', '-'])
        info = core.probe(path)
        _require(info['video_codec'] == ('prores' if preset['prores'] else 'h264')
                 and abs(info['width'] - 320 * preset['scale']) <= 1
                 and abs(info['height'] - 180 * preset['scale']) <= 1, 'Proxy differs from declared preset')
        proxies.append({'preset': preset['id'], 'path': str(path), 'width': info['width'],
                        'height': info['height'], 'video_codec': info['video_codec'], 'sha256': sha256(path)})
    _require(proxies, 'Empty proxy preset catalog')
    proxy = proxies[-1]['path']
    attached, enabled, full, _ = run([
        _command('media.attachProxies', item=red, path=proxy), _command('media.toggleProxies', enabled=True),
        _command('media.reconnectFullRes', item=red, path=red_path), _command('file.saveCopy', path=str(proxy_project))], linked)
    state, detached, replaced, img = run([
        _command('media.status', item=red), _command('media.detachProxies', items=[red]),
        _command('media.replaceFootage', item=red, path=blue_path), _call('render_frame', max_side=160)], proxy_project)
    _require(attached['attached'][0]['path'] == proxy and enabled['enabled'] and enabled['clipsWithProxies'] == 1
             and full['relinked'][0]['path'] == red_path and state[0]['proxy']['path'] == proxy
             and detached['detached'] == 1 and replaced['relinked'][0]['path'] == blue_path,
             'Proxy attachment, full resolution source or replacement changed after reopen')
    _check_png(img, root / 'replaced-blue.png', 2)
    _require(sha256(saved) == digest, 'Source project changed on disk')
    return {'status': 'passed', 'linked_project': str(linked), 'proxy_project': str(proxy_project),
            'matched_items': ids, 'explicitly_offline': remaining['remaining'], 'proxies': proxies,
            'replacement_preview': str(root / 'replaced-blue.png')}


def verify_replacement(job, run, root):
    root.mkdir()
    ffmpeg = core.tool('ffmpeg')
    old, new, short = [root / name for name in ('old.mp4', 'new.mp4', 'short.mp4')]
    for path, color, duration, hz in ((old, 'red', 3, 440), (short, 'blue', 0.5, 660)):
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', f'color={color}:s=160x96:r=24:d={duration}',
                  '-f', 'lavfi', '-i', f'sine=f={hz}:r=48000:d={duration}', '-c:v', 'libx264',
                  '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', path])
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'color=blue:s=160x96:r=30:d=1',
              '-f', 'lavfi', '-i', 'color=lime:s=160x96:r=30:d=2', '-f', 'lavfi', '-i', 'sine=f=880:r=48000:d=3',
              '-filter_complex', '[0:v][1:v]concat=n=2:v=1:a=0[v]', '-map', '[v]', '-map', '2:a',
              '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', new])

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(path):
        return _command('file.saveAs', path=str(path))

    imported = root / 'imported.fcproj'
    _, media, placed, _ = fc([
        _command('file.newSequence', name='Replace', fps=24, width=160, height=96, video=1, audio=1),
        _call('media_import', paths=list(map(str, (old, new, short)))),
        {**_command('timeline.place', item=None, track='V1', frame=4, sourceIn={'frame': 12}, duration={'frame': 24}),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        save(imported),
    ])
    old_item, new_item, short_item = media['items']
    picture, sound = placed['clips']
    source = root / 'source.fcproj'
    fc([_command('effects.setParam', clip=picture, effect='motion', param='scale', value=50),
        _command('clip.audioGain', clips=[sound], mode='set', db=-6),
        _command('source.open', item=new_item, focus=False), _command('markers.markIn', target='source', frame=18),
        _command('playhead.set', frame=7), save(source)], imported)
    digest = sha256(source)
    tick = TICKS_PER_SEC
    verified = {'status': 'passed', 'replacements': {}, 'native_commands': []}

    def edit(mode, name, params, base=source):
        return job('timeline', {'project': str(base), 'revision': sha256(base), 'out': str(root / mode),
                                'edits': [{'id': name, 'params': {'clips': [picture], **params}}]})

    for mode, name, params, expected_in in (
            ('bin', 'clip.replaceFromBin', {'item': new_item, 'keepSourceIn': True}, tick // 2),
            ('source', 'clip.replaceFromSource', {'item': new_item}, 3 * tick // 5),
            ('match', 'clip.replaceFromSourceMatchFrame', {'item': new_item, 'sourceFrame': 45, 'programFrame': 10},
             5 * tick // 4)):
        reply = edit(mode, name, params)
        sequence, frame = fc([_call('sequence_inspect'), _call('render_frame', seconds=10 / 24, max_side=160)],
                             reply['project'])
        clips = [sequence[kind][0]['items'][0] for kind in ('video', 'audio')]
        result, = reply['replacements']
        _require([clip['clip'] for clip in clips] == [picture, sound]
                 and clips[0]['link'] == clips[1]['link'] is not None and clips[1]['gainDb'] == -6
                 and all((clip['item'], clip['startFrame'], clip['endFrame'], clip['sourceIn'], clip['sourceOut'])
                         == (new_item, 4, 28, expected_in, expected_in + tick) for clip in clips)
                 and sequence['playhead'] == 7 * tick // 24
                 and reply['native_commands'] == [name] and set(result['clips']) == {picture, sound}
                 and result['requestedClips'] == [picture] and not result['short'],
                 f'{mode}: replacement lost clip timing, link, gain or the original playhead')
        if mode == 'match':
            _require(result['sourcePlayheadTicks'] == 3 * tick // 2, 'Match did not use the media frame rate')
        png = extract_png_bytes(frame)
        with Image.open(BytesIO(png)) as image:
            pixels = image.convert('RGB')
            center, edge = pixels.getpixel((80, 48)), pixels.getpixel((4, 48))
        expected_channel = 1 if mode == 'match' else 2
        _require(center[expected_channel] > 220 and max(edge) < 16, f'{mode}: wrong source or retained scale: {center}, {edge}')
        (root / f'{mode}.png').write_bytes(png)
        verified['native_commands'].extend(reply['native_commands'])
        verified['replacements'][mode] = {**result, 'project': reply['project'], 'center': center}

    short_reply = edit('short', 'clip.replaceFromBin', {'item': short_item})
    short_result, = short_reply['replacements']
    _require({row['clip'] for row in short_result['short']} == {picture, sound}
             and all(row['shortByFrames'] >= 10 for row in short_result['short']),
             'Short-media warning was lost')
    for label, source_frame, program_frame, message in (
            ('outside-source', 999, 10, 'outside the source monitor range'),
            ('outside-target', 45, 2, 'within every requested clip')):
        try:
            edit(label, 'clip.replaceFromSourceMatchFrame',
                 {'item': new_item, 'sourceFrame': source_frame, 'programFrame': program_frame})
        except RuntimeError as exc:
            _require(message in str(exc) and not (root / label).exists(), f'Expected a clean rejection: {exc}')
        else:
            raise ValueError(f'Matched a different frame than requested: {label}')
    locked = root / 'locked.fcproj'
    fc([_command('timeline.setTrack', track='A1', locked=True), save(locked)], source)
    try:
        guarded = edit('guarded', 'clip.replaceFromBin', {'item': new_item}, locked)
    except RuntimeError as exc:
        _require('locked track' in str(exc) and not (root / 'guarded').exists(),
                 f'Replacement did not reject the linked locked track cleanly: {exc}')
    else:
        locked_state, = fc([_call('sequence_inspect')], guarded['project'])
        _require(locked_state['audio'][0]['items'][0]['item'] == old_item, 'Replacement changed a locked linked clip')
    _require(sha256(source) == digest, 'Replacing a clip changed the source project')

    output = root / 'match.mp4'
    fc([_command('file.exportMedia', path=str(output), format='h264', wait=True)], verified['replacements']['match']['project'])
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', output, '-f', 'null', '-'])
    raw = subprocess.check_output([ffmpeg, '-nostdin', '-v', 'error', '-ss', '0.3',
                                   '-i', str(output), '-t', '0.5', '-vn', '-ac', '1', '-ar', '48000',
                                   '-c:a', 'pcm_s16le', '-f', 's16le', '-'])
    samples = np.frombuffer(raw, dtype='<i2')
    hz = float(np.argmax(abs(np.fft.rfft(samples))) * 48000 / len(samples))
    _require(abs(hz - 880) < 4, f'Replaced movie exported the wrong source audio: {hz} Hz')
    return {**verified, 'short': short_result['short'], 'locked_audio_preserved': True,
            'movie': str(output), 'audio_hz': hz, 'strict_decode': 'passed'}
