"""Verify FilmCraft's stereo source mapping, mono breakouts and subclip WAV extraction."""
from pathlib import Path
import wave

import numpy as np

from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _read_wav(path):
    with wave.open(str(path)) as stream:
        _require(stream.getframerate() == 48000 and stream.getsampwidth() == 2, f'Unexpected PCM format: {path}')
        return np.frombuffer(stream.readframes(stream.getnframes()), dtype='<i2').reshape((-1, stream.getnchannels()))


def _frequency(samples):
    return float(np.argmax(np.abs(np.fft.rfft(samples))) * 48000 / len(samples))


def verify(run, root):
    root.mkdir()
    source = root / 'separate.wav'
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=2',
              '-f', 'lavfi', '-i', 'sine=f=880:r=48000:d=2', '-filter_complex', '[0:a][1:a]amerge=inputs=2',
              '-c:a', 'pcm_s16le', source])
    digest = sha256(source)
    project = root / 'mix.fcproj'

    def fc(calls, context=None):
        return run('filmcraft', calls, context)

    _, imported, broken, _ = fc([
        _command('file.newSequence', name='Separate channels', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(source)]),
        {**_command('clip.breakoutToMono', items=[None]),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'items', 0]}]},
        _command('file.saveAs', path=str(project)),
    ])
    parent, = imported['items']
    left, right = broken['items']
    revised = root / 'selected.fcproj'

    def place(item, frame):
        return _command('timeline.place', item=item, track='A1', frame=frame, duration={'frame': 12}, video=False)

    _, _, mapping, _, subclip, _ = fc([
        place(left, 0), place(right, 12), _command('clip.audioChannels', items=[parent], format='mono', clips=[[1]]),
        place(parent, 24), _command('clip.makeSubclip', item=parent, name='Slice',
                                   start=TICKS_PER_SEC // 2, end=TICKS_PER_SEC),
        _command('file.saveAs', path=str(revised)),
    ], project)
    _require(mapping['items'] == [{'item': parent, 'clips': [[1]], 'format': 'Mono'}], 'Explicit mono map was not applied')
    extracted_dir = root / 'extract'
    extracted_dir.mkdir()
    mix = root / 'mix.wav'
    state, result, audio = fc([
        _call('sequence_inspect'), _command('clip.extractAudio', items=[subclip['item']], dir=str(extracted_dir)),
        _command('file.exportMedia', path=str(mix), format='wav', wait=True),
    ], revised)
    items = state['audio'][0]['items']
    _require([(item['item'], item['startFrame'], item['endFrame']) for item in items]
             == [(left, 0, 12), (right, 12, 24), (parent, 24, 36)]
             and items[0]['name'].endswith(' Left') and items[1]['name'].endswith(' Right'),
             'The three mapped timeline clips did not survive reopen')
    extraction, = result['extracted']
    extracted = Path(extraction['path'])
    _require(extracted.parent == extracted_dir and extraction['from'] == subclip['item'],
             'Extraction was not linked to the requested source subclip')
    for path in (mix, extracted):
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path, '-f', 'null', '-'])
    mix_samples, extracted_samples = _read_wav(mix), _read_wav(extracted)
    _require(len(mix_samples) == audio['result']['frames'] == 72000 and extracted_samples.shape == (24000, 2),
             'Audio delivery or source extraction has an incorrect duration or layout')
    measured = [_frequency(mix_samples[i + 2400:i + 21600, 0]) for i in (0, 24000, 48000)]
    channels = [_frequency(extracted_samples[:, i]) for i in range(2)]
    _require(measured == [440, 880, 880] and channels == [440, 880] and sha256(source) == digest,
             f'Incorrect mixed or extracted channels: {measured}, {channels}')
    return {'status': 'passed', 'project': str(revised), 'mix_hz': measured, 'extracted_hz': channels,
            'source_sha256': digest, 'mix_sha256': sha256(mix), 'extracted_sha256': sha256(extracted),
            'extracted_frames': len(extracted_samples), 'strict_decode': 'passed'}
