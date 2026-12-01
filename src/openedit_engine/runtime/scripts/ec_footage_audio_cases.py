"""Verify native EffectCraft H.264/AAC delivery after replacing a linked video."""
import json
import struct

from PIL import Image

from craft_session_cases import _png, _text_json, headless_session
from effectcraft_native_cases import _require
from file_hash import sha256
import runtime_core as core


def _make_video(path, colors, tones):
    first, second = colors
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
              f'color={first}:s=160x96:r=24:d=3', '-f', 'lavfi', '-i',
              f'sine=frequency={tones[0]}:sample_rate=48000:duration=1.5', '-f', 'lavfi', '-i',
              f'sine=frequency={tones[1]}:sample_rate=48000:duration=1.5', '-filter_complex',
              f'[0:v]drawbox=x=0:y=0:w=iw:h=ih:color={second}:t=fill:enable=gte(t\\,1.5)[v];'
              '[1:a][2:a]concat=n=2:v=0:a=1[a]', '-map', '[v]', '-map', '[a]',
              '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', path])


def verify(call, root):
    root.mkdir()
    original, changed = root / 'original.ecproj', root / 'changed.ecproj'
    red, replacement, movie = root / 'original.mp4', root / 'replacement.mp4', root / 'delivery.mp4'
    _make_video(red, ('red', 'blue'), (440, 660))
    _make_video(replacement, ('lime', 'yellow'), (880, 1320))
    media_hashes = [sha256(file) for file in (red, replacement)]

    def command(native, name, /, **params):
        return _text_json(native('execute_command', command=name, params=params))

    def layer_span(native):
        track, = _text_json(native('get_comp', comp=comp))['layers']
        _require(track['id'] == layer, 'Replacing footage changed the layer ID')
        return [track[key] for key in ('in', 'out', 'start', 'stretch')]

    with headless_session(call, 'effectcraft') as native:
        comp = command(native, 'comp.new', name='Sound replacement', width=160, height=96,
                       frameRate=24, duration=3)['comp']
        item, = command(native, 'file.import', paths=[str(red)])['items']
        layer = command(native, 'layer.addItem', comp=comp, item=item)['layer']
        span = layer_span(native)
        _require(span == [0, 3, 0, 100], f'Wrong source duration: {span}')
        _text_json(native('save_project', path=str(original)))
    original_hash = sha256(original)
    with headless_session(call, 'effectcraft', original) as native:
        command(native, 'file.replaceFootage', item=item, path=str(replacement))
        _require(layer_span(native) == span, 'Replacing footage changed layer timing')
        _text_json(native('save_project', path=str(changed)))
    with headless_session(call, 'effectcraft', changed) as native:
        _require(layer_span(native) == span, 'Reopening changed layer timing')
        command(native, 'renderQueue.add', comp=comp, format='h264', output=str(movie),
                timeSpan='comp', audio='on', channels='rgb')
        done = command(native, 'renderQueue.render', wait=True)
        _require(done['failed'] == 0 and done['items'][0]['status'] == 'Done',
                 f'EffectCraft failed to export the replaced composition: {done}')
    with headless_session(call, 'effectcraft', original) as native:
        with _png(native('render_frame', comp=comp, time=.5, transparent=True), root / 'original-reopened.png') as image:
            original_pixel = image.convert('RGB').getpixel((80, 48))
        _require(original_pixel[0] > 180 and original_pixel[1] < 50, 'Original project did not reopen as red')
    _require(original_hash == sha256(original) and media_hashes == [sha256(file) for file in (red, replacement)],
             'Replacing and exporting altered the original project or media')

    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-map', '0', '-f', 'null', '-'])
    tracks = json.loads(core.run([core.tool('ffprobe'), '-v', 'error', '-show_entries',
                                 'stream=codec_type,codec_name,nb_frames,start_time,duration',
                                 '-of', 'json', movie]).stdout)['streams']
    video, = (track for track in tracks if track['codec_type'] == 'video')
    audio, = (track for track in tracks if track['codec_type'] == 'audio')
    _require(video['codec_name'] == 'h264' and int(video['nb_frames']) == 72 and audio['codec_name'] == 'aac'
             and abs(float(audio['start_time'])) < .05 and abs(float(audio['duration']) - 3) < .05,
             f'Delivery did not contain the expected H.264/AAC streams: {tracks}')
    pixels = []
    for index in (35, 36):
        png = root / f'export-{index}.png'
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-vf', f'select=eq(n\\,{index})',
                  '-frames:v', '1', '-threads:v', '1', png])
        with Image.open(png) as frame:
            pixels.append(frame.convert('RGB').getpixel((80, 48)))
    green, yellow = pixels
    _require(green[0] < 50 and green[1] > 180 and yellow[0] > 180 and yellow[1] > 180 and yellow[2] < 50,
             f'The exported video did not switch colors on frame 36: {pixels}')
    tones = []
    for index, (start, expected) in enumerate(((.4, 880), (1.9, 1320))):
        pcm = root / f'tone-{index}.pcm'
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-ss', start, '-i', movie,
                  '-t', .5, '-map', '0:a:0', '-ar', 48000, '-ac', '1', '-f', 's16le', pcm])
        values = [value for value, in struct.iter_unpack('<h', pcm.read_bytes())]
        frequency = sum(a <= 0 < b for a, b in zip(values, values[1:])) * 2
        _require(len(values) == 24000 and max(values) > 1000 and abs(frequency - expected) <= 4,
                 f'Exported audio window {index} is silent or has the wrong frequency: {frequency}')
        tones.append(frequency)
    return {'status': 'passed', 'span': span, 'frames': 72, 'switch_frames_rgb': pixels, 'export_tones_hz': tones,
            'strict_decode': 'passed', 'delivery_sha256': sha256(movie), 'original_project_sha256': original_hash}
