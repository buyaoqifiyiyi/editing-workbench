"""Verify non-destructive FilmCraft sequence simplification through public MCP."""
from io import BytesIO
import math
import struct
import wave

from PIL import Image

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _tone(path):
    with wave.open(str(path), 'wb') as handle:
        handle.setparams((1, 2, 48000, 0, 'NONE', ''))
        handle.writeframes(b''.join(
            struct.pack('<h', int(6000 * math.sin(n * 2 * math.pi * 500 / 48000))) for n in range(48000)
        ))


def verify(run, root):
    root.mkdir()
    red, green, blue, wav = (root / name for name in ('red.png', 'green.png', 'blue.png', 'tone.wav'))
    for path, color in ((red, 'red'), (green, 'lime'), (blue, 'blue')):
        Image.new('RGB', (160, 96), color).save(path)
    _tone(wav)
    sources = {file.name: sha256(file) for file in (red, green, blue, wav)}
    source, output = root / 'full.fcproj', root / 'delivery-variants.fcproj'
    tick = TICKS_PER_SEC // 24

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def place(index, track, frame, duration):
        return {**_command('timeline.place', item=None, track=track, frame=frame, duration={'frame': duration}),
                'bindings': [{'from': [2, 'items', index], 'to': ['params', 'item']}]}

    original, _, _, _, _, _, _, _, _, baseline, captions, _ = fc([
        _command('file.newSequence', name='Full edit', width=160, height=96, fps=24, video=3, audio=2),
        _call('media_import', paths=list(map(str, (red, green, blue, wav)))),
        place(0, 'V2', 4, 8), place(1, 'V3', 12, 6), place(2, 'V3', 20, 8), place(3, 'A2', 4, 8),
        {**_command('clip.enable', clips=[None]),
         'bindings': [{'from': [4, 'clips', 0], 'to': ['params', 'clips', 0]}]},
        {**_command('effects.apply', clips=[None], effect='invert'),
         'bindings': [{'from': [3, 'clips', 0], 'to': ['params', 'clips', 0]}]},
        _command('captions.add', track='C1', text='Reading', seconds=.25, durationSeconds=.15),
        _call('sequence_inspect'), _command('captions.list'), _command('file.saveAs', path=str(source)),
    ])
    source_hash = sha256(source)
    _require(baseline['durationFrames'] == 28 and not baseline['video'][2]['items'][0]['enabled']
             and any(e['effect'] == 'invert' for e in baseline['video'][1]['items'][0]['effects'])
             and captions['tracks'][0]['captions'][0]['text'] == 'Reading', 'The source fixture was not set up')

    name_video, name_audio = 'Picture clean', 'Audio handoff'
    clean, _, audio, tree, _ = fc([
        _command('sequence.simplify', name=name_video, closeGaps=True, moveClipsDown=True,
                 removeVideoEffects=True, removeText=True, keep='video'),
        _command('sequence.open', item=original['sequence']),
        _command('sequence.simplify', name=name_audio, closeGaps=True, removeText=True, keep='audio'),
        _call('project_inspect'), _command('file.saveAs', path=str(output)),
    ], source)
    variants = {row['name']: row['item'] for row in tree['root']['children'] if row['type'] == 'Sequence'}
    _require(variants == {'Full edit': original['sequence'], name_video: clean['sequence'], name_audio: audio['sequence']}
             and clean['closedGaps'] == 12 * tick and clean['movedClips'] == 2
             and clean['removedClips'] == 1 and clean['removedEffects'] == 1 and clean['removedTracks'] == 2
             and audio['closedGaps'] == 4 * tick, 'Simplification variants or operation counts differ')

    pic, sound = root / 'picture.mp4', root / 'audio.wav'
    _, picture_state, picture_captions, first, second, exported, _, audio_state, audio_captions, _ = fc([
        _command('sequence.open', item=clean['sequence']), _call('sequence_inspect'), _command('captions.list'),
        _call('render_frame', seconds=4 / 24, max_side=160), _call('render_frame', seconds=12 / 24, max_side=160),
        _command('file.exportMedia', path=str(pic), format='h264', wait=True),
        _command('sequence.open', item=audio['sequence']), _call('sequence_inspect'), _command('captions.list'),
        _command('file.exportMedia', path=str(sound), format='wav', wait=True),
    ], output)
    video_track, = picture_state['video']
    _require([(i['name'], i['startFrame'], i['endFrame']) for i in video_track['items']]
             == [('red.png', 0, 8), ('blue.png', 8, 16)] and not picture_state['audio']
             and not picture_captions['tracks'] and exported['result']['frames'] == 16 and
             all(e['effect'] != 'invert' for row in video_track['items'] for e in row['effects']),
             'Picture handoff did not preserve the expected compact editable clips')
    audio_track, = audio_state['audio']
    clip, = audio_track['items']
    _require(audio_state['durationFrames'] == 8 and (clip['name'], clip['startFrame'], clip['endFrame']) == ('tone.wav', 0, 8)
             and not audio_state['video'] and not audio_captions['tracks'], 'Audio handoff contains unexpected tracks')

    colors = []
    for name, reply in (('picture-red', first), ('picture-blue', second)):
        payload = extract_png_bytes(reply)
        _require(payload is not None, 'No inline FilmCraft preview')
        (root / f'{name}.png').write_bytes(payload)
        with Image.open(BytesIO(payload)) as png:
            colors.append(png.convert('RGB').getpixel((80, 48)))
    _require(colors[0][0] > 230 and max(colors[0][1:]) < 25
             and colors[1][2] > 230 and max(colors[1][:2]) < 25, 'Picture handoff still shows disabled footage or FX')
    ffmpeg = core.tool('ffmpeg')
    for file in (pic, sound):
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', file, '-f', 'null', '-'])
    mono = root / 'audio-mono.pcm'
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', sound, '-f', 's16le',
              '-ar', '48000', '-ac', '1', mono])
    samples = [value for value, in struct.iter_unpack('<h', mono.read_bytes())]
    crossings = sum(a <= 0 < b for a, b in zip(samples, samples[1:]))
    _require(len(samples) == 16000 and 164 <= crossings <= 168 and max(samples) > 1000,
             'Audio-only output lost its source signal or duration')

    _, current, kept_captions = fc([
        _command('sequence.open', item=original['sequence']), _call('sequence_inspect'), _command('captions.list'),
    ], output)
    _require(current['video'] == baseline['video'] and current['audio'] == baseline['audio']
             and kept_captions['tracks'] == captions['tracks'] and sha256(source) == source_hash
             and sources == {file.name: sha256(file) for file in (red, green, blue, wav)},
             'Simplification changed the original sequence, project file or assets')
    return {'status': 'passed', 'picture': clean, 'audio': audio, 'picture_frames': 16, 'audio_frames': 8,
            'preview_rgb': colors, 'source_sha256': source_hash, 'movie_sha256': sha256(pic),
            'audio_sha256': sha256(sound), 'strict_decode': 'passed'}
