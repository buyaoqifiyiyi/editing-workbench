"""Verify dual-system audio synchronization and merged clips through FilmCraft MCP."""
from io import BytesIO
import wave

import numpy as np
from PIL import Image

from craft_rpc import extract_png_bytes
from fc_audio_channel_cases import _read_wav
from fc_multicam_cases import _ffmpeg
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require


def _sources(root):
    rate = 48000
    signal = np.zeros(2 * rate)
    rng = np.random.default_rng(543)
    for start, length in ((8000, 2800), (25000, 5100), (39000, 2400), (58000, 7600), (70000, 3000)):
        signal[start:start + length] = rng.uniform(-.7, .7, length) * np.hanning(length)
    reference, external, camera = (root / name for name in ('reference.wav', 'external.wav', 'camera.mov'))
    for path, samples in ((reference, signal), (external, np.roll(signal, rate // 4))):
        with wave.open(str(path), 'wb') as stream:
            stream.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
            stream.writeframes((samples * 13000).astype('<i2').tobytes())
    _ffmpeg('-f', 'lavfi', '-i', 'color=blue:s=160x96:r=24:d=2', '-i', reference,
            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'pcm_s16le', '-shortest', camera)
    return camera, external, signal


def verify(run, root):
    root.mkdir()
    camera, external, signal = _sources(root)
    source_hashes = {path.name: sha256(path) for path in (camera, external)}
    base, saved = root / 'before.fcproj', root / 'aligned-and-merged.fcproj'

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def place(item, track, frame, **params):
        return {**_command('timeline.place', item=None, track=track, frame=frame, **params),
                'bindings': [{'from': item, 'to': ['params', 'item']}]}

    _, imported, placed_camera, placed_external, _ = fc([
        _command('file.newSequence', name='Dual-system recording', width=160, height=96, fps=24, video=1, audio=2),
        _call('media_import', paths=[str(camera), str(external)]),
        place([2, 'items', 0], 'V1', 24, audioTrack='A1'),
        place([2, 'items', 1], 'A2', 0, video=False),
        _command('file.saveAs', path=str(base)),
    ])
    camera_clip, camera_audio = placed_camera['clips']
    external_clip, = placed_external['clips']
    before = sha256(base)

    aligned, merged, placed, _ = fc([
        _command('clip.synchronize', clips=[camera_clip, external_clip], reference=camera_clip, method='audio'),
        _command('clip.mergeClips', items=imported['items'], method='audio', name='Matched', removeVideoAudio=True),
        place([2, 'item'], 'V1', 96, audioTrack='A1'),
        _command('file.saveAs', path=str(saved)),
    ], base)
    _require(aligned['moved'] == 1 and [row['startFrame'] for row in aligned['clips']] == [24, 18]
             and [row['startFrame'] for row in merged['clips']] == [6, 0]
             and all(pair['clips'][1]['audio']['reliable'] and pair['clips'][1]['audio']['lagSamples'] == -12000
                     for pair in (aligned, merged)),
             'The native commands did not detect the 250 ms audio offset')

    wav, movie = root / 'aligned-and-merged.wav', root / 'aligned-and-merged.mp4'
    frames = (100, 108)
    sequence, project, wav_export, movie_export, *images = fc([
        _call('sequence_inspect'), _call('project_inspect'),
        _command('file.exportMedia', path=str(wav), format='wav', wait=True),
        _command('file.exportMedia', path=str(movie), format='h264', wait=True),
        *[_call('render_frame', seconds=frame / 24, max_side=160) for frame in frames],
    ], saved)
    merged_video, merged_audio = placed['clips']
    tracks = [*sequence['video'], *sequence['audio']]
    _require([[(row['clip'], row['startFrame'], row['endFrame']) for row in track['items']] for track in tracks]
             == [[(camera_clip, 24, 72), (merged_video, 96, 150)],
                 [(camera_audio, 24, 72), (merged_audio, 96, 150)], [(external_clip, 18, 66)]],
             'Reopen changed sync positions or the merged clip layout')
    _require(any(row['item'] == merged['item'] and row['type'] == 'Merged Clip' and row['name'] == 'Matched'
                 for row in project['root']['children']), 'Reusable merged source was missing from the project bin')

    colors = []
    for frame, result in zip(frames, images, strict=True):
        data = extract_png_bytes(result)
        _require(data is not None, f'No preview for frame {frame}')
        (root / f'frame-{frame}.png').write_bytes(data)
        with Image.open(BytesIO(data)) as png:
            colors.append(png.convert('RGB').getpixel((80, 48)))
    _require(max(colors[0]) < 12 and colors[1][2] > 220 and max(colors[1][:2]) < 20,
             'Merged source did not preserve its six-frame audio lead')

    for path in (wav, movie):
        _ffmpeg('-xerror', '-i', path, '-f', 'null', '-')
    samples = _read_wav(wav)[:, 0].astype(float)
    doubled, single = samples[48000:48000 + 80000], samples[204000:204000 + 80000]
    correlations = [float(np.corrcoef(part, signal[:len(part)])[0, 1]) for part in (doubled, single)]
    ratio = float(np.linalg.norm(single) / np.linalg.norm(doubled))
    _require(len(samples) == wav_export['result']['frames'] == 300000 and movie_export['result']['frames'] == 150
             and min(correlations) > .999 and .49 < ratio < .51,
             f'Export lost phase alignment or retained the scratch microphone in the merge: {correlations}, {ratio}')
    _require(sha256(base) == before and source_hashes == {path.name: sha256(path) for path in (camera, external)},
             'Synchronize or merge modified the input project or source recording')
    return {'status': 'passed', 'offset_frames': 6, 'lag_samples': aligned['clips'][1]['audio']['lagSamples'],
            'preview_colors': colors, 'correlations': correlations, 'merged_to_aligned_rms': ratio,
            'source_sha256': source_hashes, 'wav_sha256': sha256(wav), 'mp4_sha256': sha256(movie),
            'strict_decode': 'passed'}
