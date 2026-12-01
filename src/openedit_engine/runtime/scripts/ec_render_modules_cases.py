"""Verify EffectCraft pre-rendering and multiple outputs from one queue item."""
import json
import struct

from PIL import Image, ImageDraw

from craft_session_cases import _png, _text_json, headless_session
from effectcraft_native_cases import _require
from file_hash import sha256
import runtime_core as core


def _verify_media(path, video_codec, pixel_format, audio_codec, profile):
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path, '-map', '0', '-f', 'null', '-'])
    streams = json.loads(core.run([core.tool('ffprobe'), '-v', 'error', '-show_entries',
                                   'stream=codec_type,codec_name,pix_fmt,profile,nb_frames,duration',
                                   '-of', 'json', path]).stdout)['streams']
    video, = (track for track in streams if track['codec_type'] == 'video')
    audio, = (track for track in streams if track['codec_type'] == 'audio')
    _require((video['codec_name'], video['pix_fmt'], video['nb_frames']) == (video_codec, pixel_format, '24')
             and (profile is None or video['profile'] == profile) and audio['codec_name'] == audio_codec
             and abs(float(audio['duration']) - 1) < .05, f'Wrong output stream properties: {path.name}, {streams}')
    pcm = path.with_suffix('.pcm')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-ss', '0.1', '-i', path, '-t', '0.8',
              '-map', '0:a:0', '-ac', '1', '-ar', '48000', '-f', 's16le', pcm])
    samples = [value for value, in struct.iter_unpack('<h', pcm.read_bytes())]
    frequency = sum(a <= 0 < b for a, b in zip(samples, samples[1:])) * 48000 / len(samples)
    _require(len(samples) == 38400 and abs(frequency - 880) < 5 and max(samples) > 1000,
             f'Output sound is missing or has the wrong tone: {path.name}, {frequency}')
    png = path.with_suffix('.png')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path, '-frames:v', '1',
              '-threads:v', '1', '-pix_fmt', 'rgba', png])
    with Image.open(png) as image:
        inside, outside = image.getpixel((80, 48)), image.getpixel((5, 5))
    _require(inside[0] > 230 and max(inside[1:3]) < 30 and inside[3] == 255
             and (outside[3] == 0 if video_codec == 'prores' else max(outside[:3]) < 20),
             f'Output lost colors or alpha: {path.name}, {inside}, {outside}')
    return {'codec': video_codec, 'pixels': pixel_format, 'profile': video['profile'], 'audio': audio_codec,
            'frames': 24, 'tone_hz': round(frequency, 2), 'sample_rgba': [inside, outside],
            'strict_decode': 'passed', 'sha256': sha256(path)}


def _verify_output_paths(native, new_output, footage, project):
    results = {}
    for kind, path in (('new_output', new_output), ('footage', footage), ('project', project)):
        result = _text_json(native('execute_command', command='file.checkOutput', params={'path': str(path)}))
        _require(result['blocked'] is (kind != 'new_output') and result.get('source') == (
            None if kind == 'new_output' else kind), f'Unexpected output protection for {kind}: {result}')
        results[kind] = {'blocked': result['blocked'], 'source': result.get('source')}
    return results


def verify(call, root):
    root.mkdir()
    still, audio = root / 'alpha.png', root / 'tone.wav'
    plate = Image.new('RGBA', (160, 96), (0, 0, 0, 0))
    ImageDraw.Draw(plate).rectangle((40, 24, 120, 72), fill=(255, 0, 0, 255))
    plate.save(still)
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
              'sine=frequency=880:sample_rate=48000:duration=1', audio])
    prerender, primary, extra = root / 'prerender.mov', root / 'primary.mp4', root / 'additional.mov'
    original, revised = root / 'original.ecproj', root / 'revised.ecproj'

    def command(native, name, /, **params):
        return _text_json(native('execute_command', command=name, params=params))

    def source_project_item(project, parent):
        items = core.read_json(project)['items']
        nested, = items[str(parent)]['kind']['layers']
        item = nested['source']['item']
        return item, items[str(item)]['name']

    with headless_session(call, 'effectcraft') as native:
        dimensions = dict(width=160, height=96, frameRate=24, duration=1)
        comp = command(native, 'comp.new', name='Alpha and audio', **dimensions)['comp']
        items = command(native, 'file.import', paths=[str(still), str(audio)])['items']
        for item in items:
            command(native, 'layer.addItem', comp=comp, item=item)
        parent = command(native, 'comp.new', name='Parent', **dimensions)['comp']
        command(native, 'layer.addItem', comp=parent, item=comp)
        _text_json(native('save_project', path=str(original)))
        original_hash = sha256(original)
        _require(source_project_item(original, parent)[0] == comp, 'Parent did not originally reference the child comp')
        output_paths = _verify_output_paths(native, prerender, still, original)
        cpu = command(native, 'render.backend', backend='cpu')
        gpu = command(native, 'render.backend', backend='gpu')
        active = command(native, 'render.backend')
        _require(cpu['active'] == 'cpu' and cpu['gpuAcceleration'] is False and gpu['gpuAcceleration'] is True
                 and active['active'] == 'cpu' and active['gpuAcceleration'] is True,
                 'Renderer preference and actual headless backend were not reported separately')
        invalid = native('execute_command', command='render.backend', params={'backend': 'invalid'})
        _require(invalid.is_error and 'backend' in invalid.content[0].text, 'Invalid renderer was accepted')
        command(native, 'render.backend', backend='cpu')
        queued = command(native, 'render.preRender', comp=comp, output=str(prerender), format='prores')
        _require(queued['frames'] == 24 and queued['post_render'] == 'ImportAndReplace' and not prerender.exists(),
                 'Pre-render did not create the expected queued work')
        completed = command(native, 'renderQueue.render', wait=True)
        _require(not completed['failed'] and prerender.is_file(), 'Queued pre-render did not complete')
        _text_json(native('save_project', path=str(revised)))
        delivery = command(native, 'renderQueue.add', comp=comp, format='h264', output=str(primary),
                           timeSpan='comp', audio='on', channels='rgb')
        second = command(native, 'render.addOutputModule', format='prores', output=str(extra),
                         channels='rgba', proresProfile='4444', audio='on')
        _require(second['id'] == delivery['id'] and second['outputModules'] == 2
                 and second['extraOutputs'][0]['outputPath'] == str(extra), 'Output module was attached to the wrong item')
        completed = command(native, 'renderQueue.render', wait=True)
        _require(not completed['failed'] and primary.is_file() and extra.is_file(), 'Multiple-output render did not complete')

        item, = command(native, 'file.import', paths=[str(prerender)])['items']
        reuse = command(native, 'comp.new', name='Reuse pre-render', **dimensions)['comp']
        command(native, 'layer.addItem', comp=reuse, item=item)
        reply = native('render_frame', comp=reuse, time=.25, transparent=True)
        with _png(reply, root / 'reused.png') as image:
            center, corner = image.convert('RGBA').getpixel((80, 48)), image.convert('RGBA').getpixel((5, 5))
        _require(center[0] > 230 and center[3] == 255 and corner[3] == 0, 'Reused pre-render lost the expected alpha')
    after, name = source_project_item(revised, parent)
    _require(after != comp and name == prerender.name and sha256(original) == original_hash,
             'The pre-render did not replace the parent reference or changed the original file')
    with headless_session(call, 'effectcraft', revised) as native:
        reply = native('render_frame', comp=parent, time=.25, transparent=True)
        with _png(reply, root / 'replaced-parent.png') as image:
            rgba = image.convert('RGBA')
            reopened = [rgba.getpixel((80, 48)), rgba.getpixel((5, 5))]
        _require(reopened == [center, corner], 'Reopened parent does not render the automatically replaced footage')
    outputs = {
        'prerender': _verify_media(prerender, 'prores', 'yuva444p12le', 'pcm_s16le', 'XQ'),
        'primary': _verify_media(primary, 'h264', 'yuv420p', 'aac', None),
        'additional': _verify_media(extra, 'prores', 'yuva444p12le', 'pcm_s16le', '4444'),
    }
    return {'status': 'passed', 'outputs': outputs, 'reused_rgba': [center, corner],
            'diagnostics': {'output_paths': output_paths, 'active_with_gpu_preference': active,
                            'invalid_backend_rejected': True},
            'automatic_replacement': {'old_item': comp, 'new_item': after, 'reopened_rgba': reopened,
                                      'original_sha256': original_hash}}
