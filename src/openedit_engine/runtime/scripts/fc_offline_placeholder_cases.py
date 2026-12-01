"""Verify FilmCraft offline assembly, logging and relink through the public MCP."""
from PIL import Image

from craft_session_cases import _center_rgb, _png, _text_json, headless_session
from file_hash import sha256
from filmcraft_native_cases import _require
import runtime_core as core


def verify(call, root):
    root.mkdir()
    offline = root / 'offline.fcproj'
    online = root / 'linked.fcproj'
    media = root / 'planned.mp4'
    movie = root / 'delivery.mp4'
    tick = core.TICKS_PER_SEC // 24
    metadata = {'Description': 'offline notes', 'Tape Name': 'R001', 'Scene': '03', 'Shot': 'B', 'Log Note': 'keep'}

    def command(native, name, /, **params):
        return _text_json(native('command_run', id=name, params=params))

    def span(native):
        sequence = _text_json(native('sequence_inspect'))
        clip, = sequence['video'][0]['items']
        return (clip['clip'], clip['item'], clip['startFrame'], clip['endFrame'],
                clip['sourceIn'] // tick, clip['sourceOut'] // tick)

    with headless_session(call, 'filmcraft') as native:
        command(native, 'file.newSequence', name='Offline assembly', width=160, height=96, fps=24, video=1, audio=0)
        item = command(native, 'file.newOfflineFile', name='Planned', fileName=media.name, tapeName='Draft',
                       video=True, audio=False, width=160, height=96, fps=24, seconds=2)['item']
        edited = command(native, 'clip.editOffline', item=item, mediaName=media.name, tapeName='R001',
                         description='offline notes', scene='03', shot='B', logNote='keep')
        _require(edited['metadata'] == metadata, f'FilmCraft did not record the offline shooting log: {edited}')
        clip, = command(native, 'timeline.place', item=item, track='V1', frame=6,
                        sourceIn={'frame': 3}, duration={'frame': 12})['clips']
        _require(span(native) == (clip, item, 6, 18, 3, 15), 'Placeholder could not preserve planned trim')
        command(native, 'file.saveAs', path=str(offline))

    source_hash = sha256(offline)
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi',
              '-i', 'color=c=lime:s=160x96:r=24:d=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', media])
    media_hash = sha256(media)
    with headless_session(call, 'filmcraft', offline) as native:
        status, = command(native, 'media.status', item=item)
        _require(status['status'] == 'offline' and span(native) == (clip, item, 6, 18, 3, 15),
                 'Saved placeholder appeared online or its trim changed before relinking')
        relinked = command(native, 'media.relink', item=item, path=str(media), relinkOthers=False)
        _require([row['item'] for row in relinked['relinked']] == [item] and not relinked['needsReview'],
                 f'Could not relink the placeholder to its original media: {relinked}')
        command(native, 'file.saveAs', path=str(online))

    with headless_session(call, 'filmcraft', online) as native:
        status, = command(native, 'media.status', item=item)
        _require(status['status'] == 'online' and span(native) == (clip, item, 6, 18, 3, 15),
                 'Reopened linked project lost source identity or trim')
        command(native, 'file.saveCopy', path=str(root / 'verify.fcproj'))
        saved = core.read_json(root / 'verify.fcproj')
        _require(saved['project']['items'][str(item)]['metadata'] == metadata,
                 'Relinking or reopening lost the offline shooting log')
        with _png(native('render_frame', seconds=0.5, max_side=160), root / 'linked.png') as frame:
            rgb = _center_rgb(frame)
        _require(rgb[1] > 230, f'Relinked timeline did not show the green original: {rgb}')
        exported = command(native, 'file.exportMedia', path=str(movie), format='h264',
                           range='custom', startSeconds=0.25, endSeconds=0.75, wait=True)
        _require(exported['result']['frames'] == 12 and not exported['offlineMedia'],
                 f'Delivery used offline media or the wrong frame count: {exported}')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])
    _require(sha256(offline) == source_hash and sha256(media) == media_hash, 'Relinking changed an original file')
    return {'status': 'passed', 'clip': clip, 'item': item, 'metadata': metadata, 'reopened_span': [6, 18, 3, 15],
            'preview_rgb': rgb, 'frames': 12, 'strict_decode': 'passed', 'media_sha256': media_hash,
            'original_project_sha256': source_hash, 'delivery_sha256': sha256(movie),
            'image_sequence': _image_sequence(call, root / 'image-sequence')}


def _image_sequence(call, root):
    root.mkdir()
    project = root / 'images.fcproj'
    media = [root / f'source{i:04d}.png' for i in range(1, 4)]
    for file, color in zip(media, ('red', 'lime', 'blue'), strict=True):
        Image.new('RGB', (160, 96), color).save(file)
    hashes = [sha256(file) for file in media]

    def command(native, name, /, **params):
        return _text_json(native('command_run', id=name, params=params))

    with headless_session(call, 'filmcraft') as native:
        command(native, 'file.newSequence', name='Numbered images', width=160, height=96, fps=24, video=1, audio=0)
        result = command(native, 'file.importImageSequence', path=str(media[0]))
        item, = result['items']
        _require(result['imageSequences'] == [{'item': item, 'frames': 3, 'missing': []}] and not result['errors'],
                 f'Numbered images did not import as one sequence: {result}')
        command(native, 'timeline.place', item=item, track='V1', frame=0, duration={'frame': 3})
        command(native, 'file.saveAs', path=str(project))
    with headless_session(call, 'filmcraft', project) as native:
        sequence = _text_json(native('sequence_inspect'))
        clip, = sequence['video'][0]['items']
        _require(clip['item'] == item and clip['startFrame'] == 0 and clip['endFrame'] == 3,
                 'Image sequence did not reopen as one clip spanning three frames')
        colors = []
        for frame in range(3):
            with _png(native('render_frame', seconds=frame / 24, max_side=160), root / f'frame-{frame}.png') as png:
                colors.append(_center_rgb(png))
    _require(colors == [[255, 0, 0], [0, 255, 0], [0, 0, 255]] and hashes == [sha256(file) for file in media],
             f'Image sequence playback is out of order or an input changed: {colors}')
    return {'frames': 3, 'item': item, 'preview_rgb': colors, 'source_sha256': hashes}
