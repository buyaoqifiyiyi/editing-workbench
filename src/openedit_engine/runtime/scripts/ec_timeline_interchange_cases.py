"""Round-trip a timed, transparent badge and a sound bed through timeline interchange."""
from io import BytesIO
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
import filmcraft_native_cases as film
from file_hash import sha256
import runtime_core as core


WIDTH, HEIGHT = 160, 96
TIMES = (.25, .75, 1.5)


def _pixels(replies, preview):
    images = []
    for reply in replies:
        png = extract_png_bytes(reply)
        _require(png is not None, 'Missing timeline preview PNG')
        with Image.open(BytesIO(png)) as image:
            rgba = image.convert('RGBA')
            _require(rgba.size == (WIDTH, HEIGHT), 'Timeline preview changed canvas dimensions')
            images.append(rgba)
    images[1].save(preview)
    return [(image.getpixel((30, 24)), image.getpixel((80, 48))) for image in images]


def _check_sidecar(movie):
    info = core.run([core.tool('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                     'stream=codec_name,profile,pix_fmt,width,height', '-of', 'json', movie])
    stream, = json.loads(info.stdout)['streams']
    _require((stream['codec_name'], stream['profile'], stream['pix_fmt'], stream['width'], stream['height'])
             == ('prores', '4444', 'yuva444p12le', WIDTH, HEIGHT), f'Alpha sidecar format changed: {stream}')
    mask = subprocess.check_output([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(movie),
                                    '-vf', 'alphaextract', '-pix_fmt', 'gray', '-f', 'rawvideo', '-'])
    stride = WIDTH * HEIGHT
    _require(len(mask) == 18 * stride, 'Alpha sidecar does not contain exactly 18 decodable frames')
    for offset in range(0, len(mask), stride):
        _require(115 <= mask[offset + 24 * WIDTH + 30] <= 140 and mask[offset + 48 * WIDTH + 80] == 0,
                 'Encoded sidecar changed badge opacity or its transparent surroundings')
    return {'path': str(movie), 'sha256': sha256(movie), 'frames': 18, 'strict_decode': 'passed', **stream}


def _filmcraft_roundtrip(run, path, root, *, deliver_audio=False):
    imported = (film._command('file.importAaf', path=str(path)) if path.suffix == '.aaf'
                else film._command('file.import', paths=[str(path)]))
    project = root / 'handoff.fcproj'
    receipt, _ = run('filmcraft', [imported, film._command('file.saveAs', path=str(project))])
    results = receipt.get('documents', [receipt])
    report, = results
    _require(not receipt.get('errors') and not report['offlineMedia'] and report['linkedMedia'] == 2,
             f'FilmCraft could not link both interchange sources: {receipt}')
    sequence, *replies = run('filmcraft', [film._call('sequence_inspect'), *[
        film._call('render_frame', seconds=t, max_side=160) for t in TIMES]], project)
    video = [[(item['name'], item['startFrame'], item['endFrame']) for item in t['items']] for t in sequence['video']]
    audio = [(item['startFrame'], item['endFrame']) for t in sequence['audio'] for item in t['items']]
    _require(sequence['durationFrames'] == 48 and video == [[('bed.mp4', 0, 48)], [('Badge', 12, 30)]]
             and audio == [(0, 48)], 'FilmCraft interchange lost a track, clip, or boundary')
    pixels = _pixels(replies, root / 'filmcraft.png')
    before, during, after = [row[0] for row in pixels]
    _require(before == after and before[0] > 200 and during[0] > 90 and during[1] > 90
             and all(row[1] == pixels[0][1] for row in pixels),
             f'FilmCraft composite does not show only the timed translucent badge: {pixels}')
    result = {'project': str(project), 'video': video, 'audio': audio, 'pixels': pixels}
    if deliver_audio:
        out = root / 'handoff.mp4'
        rendered, = run('filmcraft', [film._command('file.exportMedia', path=str(out), format='h264', wait=True)], project)
        ffmpeg = core.tool('ffmpeg')
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', out, '-f', 'null', '-'])
        pcm = subprocess.check_output([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', str(out),
                                       '-vn', '-t', '1', '-ac', '1', '-ar', '48000',
                                       '-c:a', 'pcm_s16le', '-f', 's16le', '-'])
        samples = np.frombuffer(pcm, dtype='<i2')
        _require(len(samples) == 48000, 'FilmCraft audio verification did not decode one second')
        hz = float(np.argmax(np.abs(np.fft.rfft(samples))))
        _require(rendered['result']['frames'] == 48 and abs(hz - 520) <= 2, 'Exported handoff lost video or sound')
        result.update(movie=str(out), movie_sha256=sha256(out), audio_hz=hz, strict_decode='passed')
    return result


def verify(run, root):
    root.mkdir()
    media = root / 'bed.mp4'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=160x96:r=24:d=2',
              '-f', 'lavfi', '-i', 'sine=f=520:r=48000:d=2', '-c:v', 'libx264', '-c:a', 'aac',
              '-pix_fmt', 'yuv420p', media])
    source = root / 'source.ecproj'

    def ec(calls, project=None):
        return run('effectcraft', calls, project)

    _, badge = ec([
        _command('file.import', paths=[str(media)], newComp=True),
        _command('layer.newShape', name='Badge', kind='rect', size=[32, 20], position=[30, 24], fill='#00ff00'),
        _command('layer.timing', layers=['Badge'], start=.5, **{'in': .5, 'out': 1.25}),
        _tool('set_property', layer='Badge', path='transform/opacity', value=50),
        _tool('save_project', path=str(source)),
    ])[:2]
    _require(badge['layer'] > 0, 'The source composition did not create the badge')
    original = sha256(source)
    renders = [_tool('render_frame', time=time, transparent=True) for time in TIMES]
    expected = _pixels(ec(renders, source), root / 'source.png')
    _require(expected[0] == expected[2] and expected[0][0] != expected[1][0], 'Wrong source badge visibility')
    formats = {}
    for kind in ('otio', 'fcpxml', 'aaf', 'xml', 'edl', 'omf'):
        dest = root / kind
        dest.mkdir()
        path = dest / f'handoff.{kind}'
        layered = kind not in ('edl', 'omf')
        params = {'path': str(path), 'prerender': 'unsupported' if layered else 'none'}
        if kind == 'aaf':
            queued, listed, waited = ec([_command('file.exportTimeline', **params, background=True),
                                         _command('jobs.list'), _command('jobs.wait')], source)
            done, = (row for row in waited['finished'] if row['id'] == queued['job'])
            _require(queued['started'] and done['status'] == 'done'
                     and any(row['id'] == queued['job'] for row in listed['running'] + listed['finished']),
                     'AAF background export did not complete in the same session')
            exported = done['result']
        else:
            exported, = ec([_command('file.exportTimeline', **params)], source)
        reopened = dest / 'reopened.ecproj'
        parsed, _ = ec([
            _command('file.importTimeline', path=str(path), **({'edlFrameRate': 24} if kind == 'edl' else {})),
            _tool('save_project', path=str(reopened)),
        ])
        _require(exported['format'] == parsed['format'] == kind and not parsed['missing']
                 and exported['audioTracks'] == 1 and exported['bytes'] == path.stat().st_size,
                 f'{kind}: wrong format or missing source')
        composition, = ec([_tool('get_comp')], reopened)
        data = {'exchange': str(path), 'exchange_sha256': sha256(path), 'warnings': exported['warnings']}
        layers = composition['layers']
        _require(composition['frameRate'] == 24 and composition['duration'] == 2
                 and layers[-1]['name'] == 'bed.mp4 (audio)' and (layers[-1]['in'], layers[-1]['out']) == (0, 2),
                 f'{kind}: audio placement or timeline duration was lost')
        if layered:
            _require(not exported['warnings'] and exported['videoTracks'] == 2 and exported['clips'] == 3
                     and [(l['name'], l['in'], l['out']) for l in layers[:2]]
                     == [('Badge', .5, 1.25), ('bed.mp4', 0, 2)], f'{kind}: visual layer timing changed')
            sidecar, = exported['prerendered']
            data['sidecar'] = _check_sidecar(Path(sidecar))
            actual = _pixels(ec(renders, reopened), dest / 'effectcraft.png')
            _require(np.abs(np.array(actual) - np.array(expected)).max() <= 4,
                     f'{kind}: rendered round trip differs from the original composition')
            data['filmcraft'] = _filmcraft_roundtrip(run, path, dest, deliver_audio=kind == 'aaf')
            if kind == 'aaf':
                data['background_job'] = queued['job']
        else:
            expected_layers = 2 if kind == 'edl' else 1
            _require(len(layers) == expected_layers and not exported['prerendered'] and exported['warnings'],
                     f'{kind}: output did not explain omitted video')
        formats[kind] = data
    _require(sha256(source) == original, 'Interchange changed the original composition')
    return {'status': 'passed', 'source_sha256': original, 'formats': formats}
