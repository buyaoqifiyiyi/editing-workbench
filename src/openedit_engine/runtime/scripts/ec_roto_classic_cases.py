"""Verify Classic Roto Brush propagation, freeze and transparent export through public MCP."""
from contextlib import contextmanager
import json

import numpy as np
from PIL import Image, ImageDraw

from craft_session_cases import _png, _text_json, headless_session
from effectcraft_native_cases import _require
import file_hash
import runtime_core as core


def _fixture(root):
    video = root / 'motion.mp4'
    for frame in range(12):
        image = Image.new('RGB', (160, 96), (26, 70, 117))
        draw = ImageDraw.Draw(image)
        x, y = 43 + 3 * frame, 46
        draw.ellipse((x - 17, y - 17, x + 17, y + 17), fill=(235, 40, 35))
        for offset in (-8, 0, 8):
            draw.line((x + offset, y - 9, x + offset, y + 9), fill=(250, 130, 50), width=2)
        image.save(root / f'plate-{frame:02d}.png')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-framerate', '24', '-i', root / 'plate-%02d.png',
              '-c:v', 'libx264', '-crf', '12', '-pix_fmt', 'yuv420p', video])
    return video


def _expected_iou(image, frame):
    expected = Image.new('1', (160, 96))
    x, y = 43 + 3 * frame, 46
    ImageDraw.Draw(expected).ellipse((x - 17, y - 17, x + 17, y + 17), fill=1)
    predicted = np.asarray(image.convert('RGBA').getchannel('A')) >= 128
    target = np.asarray(expected)
    return float(np.count_nonzero(predicted & target) / np.count_nonzero(predicted | target))


def verify(call, root):
    root.mkdir()
    video = _fixture(root)
    saved = root / 'roto.ecproj'
    overlay = root / 'roto.mov'
    frames = (0, 8, 11)

    @contextmanager
    def opened(project=None):
        with headless_session(call, 'effectcraft', project) as native:
            def value(tool, **arguments):
                return _text_json(native(tool, **arguments))

            def command(name, /, **params):
                return value('execute_command', command=name, params=params)

            yield native, value, command

    with opened() as (native, value, command):
        command('file.import', paths=[str(video)], newComp=True)
        comp = value('get_comp')
        layer, = (item['id'] for item in comp['layers'])
        models = {row['id']: row['installed'] for row in command('roto.models')['models']}
        _require(models['classical'], 'Classic Roto Brush is absent from the installed models')
        choice = command('roto.model.select', id='classical', wait=True)
        _require(choice['model'] == 'classical', 'Could not select the Classic Roto Brush engine')
        command('roto.options', autoPropagate=False)
        fg = command('roto.stroke', layer=layer, frame=4, kind='fg', points=[[51, 46], [59, 46]], radius=4)
        target = {'layer': layer, 'effect': fg['effect']}
        bg = command('roto.stroke', **target, frame=4, kind='bg', points=[[10, 12], [148, 12]], radius=3)
        span = command('roto.span', **target, start=0, end=11)
        done = command('roto.propagate', **target, direction='both', wait=True)
        _require(bg['strokes'] == 2 and span['span'] == [0, 11] and done['frames'] == 12
                 and not done['running'] and done['status']['computed'] == list(range(12)),
                 'Classic Roto Brush did not propagate both strokes over all 12 frames')
        freeze = command('roto.freeze', **target, wait=True)
        _require(freeze['frozen'] and freeze['frames'] == 12, 'Roto Brush did not freeze all propagated frames')
        value('save_project', path=str(saved))
        with _png(native('render_frame', time=8 / 24, transparent=True), root / 'before-reopen.png') as image:
            prior_pixels = image.tobytes()

    with opened(saved) as (native, _, command):
        readouts = []
        for frame in frames:
            matte = command('roto.status', **target, frame=frame, compute=True)
            _require(matte['frozen'] and matte['source'] == 'classical' and matte.get('area', 0) > 0,
                     f'Frozen Classic matte is missing after reopening: {matte}')
            with _png(native('render_frame', time=frame / 24, transparent=True), root / f'frame-{frame}.png') as image:
                iou = _expected_iou(image, frame)
                _require(iou >= .90, f'Roto matte at frame {frame} overlaps the reference by only {iou:.3f}')
                if frame == 8:
                    _require(image.tobytes() == prior_pixels, 'Frozen frame changed after project reopening')
            readouts.append({'frame': frame, 'area': matte['area'], 'centroid': matte['centroid'], 'iou': round(iou, 4)})
        queued = command('renderQueue.add', comp=comp['name'], format='prores', output=str(overlay),
                         timeSpan='custom', start=0, end=.5, proresProfile='4444', audio='off', channels='rgba')
        rendered = command('renderQueue.render', wait=True)
        _require(queued['frames'] == 12 and rendered['items'][0]['status'] == 'Done' and rendered['failed'] == 0,
                 'EffectCraft did not export all 12 frozen Roto Brush frames')
        mutable = command('roto.unfreeze', **target)
        _require(not mutable['frozen'], f'Roto Brush remained frozen: {mutable}')
        command('roto.clearStrokes', **target, frame=4, kind='bg')
        strokes = command('roto.status', **target, frame=4)
        _require(strokes['strokes'] == 1 and strokes['strokeFrames'] == [4],
                 f'Clearing background strokes removed the wrong strokes: {strokes}')

    ffprobe = core.run([core.tool('ffprobe'), '-v', 'error', '-count_frames', '-show_entries',
                        'stream=codec_name,profile,pix_fmt,nb_read_frames', '-of', 'json', overlay]).stdout
    stream, = json.loads(ffprobe)['streams']
    _require(stream == {'codec_name': 'prores', 'profile': '4444', 'pix_fmt': 'yuva444p12le', 'nb_read_frames': '12'},
             f'Roto export did not preserve its ProRes 4444 alpha channel: {stream}')
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', overlay, '-f', 'null', '-'])
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', overlay, '-vf', "select=eq(n\\,8)",
              '-frames:v', '1', '-pix_fmt', 'rgba', '-threads:v', '1', root / 'encoded.png'])
    with Image.open(root / 'encoded.png') as encoded:
        encoded_iou = _expected_iou(encoded, 8)
        _require(encoded_iou >= .90, f'Encoded Roto matte overlaps the reference by only {encoded_iou:.3f}')
    object_project = root / 'object-matte.ecproj'
    with opened() as (_, value, command):
        command('file.import', paths=[str(video)], newComp=True)
        layer, = (item['id'] for item in value('get_comp')['layers'])
        applied = command('objectMatte.apply', layer=layer, frame=4, point=[55, 46], box=[36, 27, 74, 65],
                          track=True, before=4, after=7)
        target = {'layer': layer, 'effect': applied['effect']}
        propagated = command('objectMatte.propagate', **target, direction='both', wait=True)
        status = command('objectMatte.status', **target)
        freeze = command('objectMatte.freeze', **target, wait=True)
        _require(applied['span'] == [0, 11] and status['track'] and status['computed'] == list(range(12))
                 and propagated['frames'] == freeze['frames'] == 12 and freeze['frozen'],
                 'Object Matte did not track and freeze all 12 frames')
        value('save_project', path=str(object_project))
    with opened(object_project) as (native, _, command):
        state = command('objectMatte.status', **target)
        _require(state['frozen'] and state['track'], 'Object Matte lost its frozen tracking mode on reopening')
        frames_iou = {}
        for frame in (0, 4, 8, 11):
            reply = native('render_frame', time=frame / 24, transparent=True)
            with _png(reply, root / f'object-{frame}.png') as image:
                iou = _expected_iou(image, frame)
            _require(iou >= .90, f'Object Matte at frame {frame} overlaps the reference by only {iou:.3f}')
            frames_iou[frame] = round(iou, 4)
        unfreeze = command('objectMatte.unfreeze', **target)
        _require(not unfreeze['frozen'], 'Object Matte remained frozen')

    return {'status': 'passed', 'models_in_clean_profile': models, 'render_samples': readouts,
            'reopen_pixel_exact': True, 'remaining_strokes_after_unfreeze': strokes['strokes'],
            'stream': stream, 'strict_decode': 'passed', 'encoded_iou': round(encoded_iou, 4),
            'project_sha256': file_hash.sha256(saved), 'overlay_sha256': file_hash.sha256(overlay),
            'object_matte': {'tracked_frames': propagated['frames'], 'reopened_frozen': state['frozen'],
                             'sample_iou': frames_iou, 'project_sha256': file_hash.sha256(object_project)}}
