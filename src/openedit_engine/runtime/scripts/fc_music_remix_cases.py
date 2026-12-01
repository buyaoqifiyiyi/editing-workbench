"""Verify FilmCraft's beat-aware clip remix through the public MCP."""
import wave

import numpy as np

from fc_audio_channel_cases import _frequency, _read_wav
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _music(path):
    rate = 48000
    time = np.arange(rate // 2) / rate
    pulse = np.exp(-13 * time) * (np.sin(2 * np.pi * 105 * time) + .2 * np.sin(2 * np.pi * 1100 * time))
    fade = np.minimum(200 * time, 1) * np.minimum(200 * (.5 - time), 1)
    pitches = [250] * 4 + [330, 392, 440, 392] * 8 + [610] * 4
    beats = [(.43 * pulse + .17 * np.sin(2 * np.pi * pitch * time)) * fade for pitch in pitches]
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes((np.concatenate(beats) * 32767).astype('<i2').tobytes())


def _check_plan(result, target, original):
    pieces = result['pieces']
    _require(result['remixed'] and result['targetSeconds'] == target and 115 <= result['bpm'] <= 125
             and abs(result['seconds'] - target) <= 60 / result['bpm']
             and result['originalSeconds'] == original / TICKS_PER_SEC
             and len(pieces) >= 2 and len(result['cuts']) == len(pieces) - 1
             and pieces[0]['src'] == 0 and pieces[-1]['src'] + pieces[-1]['len'] == original
             and all(0 <= p['src'] < p['src'] + p['len'] <= original for p in pieces)
             and sum(p['len'] for p in pieces) == result['duration']
             and result['cuts'] == [{'out': a['src'] + a['len'], 'in': b['src']}
                                    for a, b in zip(pieces, pieces[1:])],
             f'Remix did not return a valid beat plan for {target} seconds: {result}')


def verify(run, root):
    root.mkdir()
    source = root / 'music.wav'
    base, shortened, restored, crowded = (root / f'{name}.fcproj' for name in
                                         ('original', 'shortened', 'restored', 'crowded'))
    _music(source)
    source_hash = sha256(source)
    original = 20 * TICKS_PER_SEC

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(path):
        return _command('file.saveAs', path=str(path))

    def export(path):
        return _command('file.exportMedia', path=str(path), format='wav', wait=True)

    _, imported, placed, _ = fc([
        _command('file.newSequence', name='Music remix', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(source)]),
        {**_command('timeline.place', item=None, track='A1', frame=0, video=False),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        save(base),
    ])
    clip, = placed['clips']
    before = sha256(base)

    enabled, short, _ = fc([
        _command('clip.remix.enable', clip=clip),
        _command('clip.remix.properties', clip=clip, seconds=12, segments=64, variations=31),
        save(shortened),
    ], base)
    _require(enabled['remixed'] and enabled['clip'] == clip
             and enabled['pieces'] == [{'src': 0, 'len': original}]
             and short['clip'] == clip and (short['segments'], short['variations']) == (64, 31),
             'Enabling remix moved the clip or the requested controls were not applied')
    _check_plan(short, 12, original)

    short_wav = root / 'shortened.wav'
    state, short_export, reverted, _ = fc([
        _call('sequence_inspect'), export(short_wav), _command('clip.remix.revert', clip=clip), save(restored),
    ], shortened)
    item, = state['audio'][0]['items']
    _require(item['clip'] == clip and item['start'] == 0 and item['duration'] == short['duration']
             and item['speed'] == 1 and any(row['effect'] == 'remix' and row['enabled'] for row in item['effects'])
             and reverted['clip'] == clip and reverted['duration'] == original and not reverted['remixed'],
             'The saved remix or revert did not preserve the timeline clip')

    long_wav = root / 'extended.wav'
    restored_state, long, long_export = fc([
        _call('sequence_inspect'), _command('clip.remix', clip=clip, seconds=27), export(long_wav),
    ], restored)
    item, = restored_state['audio'][0]['items']
    _require(item['clip'] == clip and item['duration'] == original
             and all(row['effect'] != 'remix' for row in item['effects']), 'Revert did not persist')
    _check_plan(long, 27, original)

    fc([_command('timeline.place', item=imported['items'][0], track='A1', frame=504,
                 duration={'frame': 24}, video=False), save(crowded)], base)
    crowded_hash = sha256(crowded)
    try:
        fc([_command('clip.remix', clip=clip, seconds=27)], crowded)
    except RuntimeError as exc:
        _require('would overlap the next clip' in str(exc), f'Unexpected remix failure with neighboring clip: {exc}')
    else:
        raise ValueError('Remix overwrote a neighboring clip')

    delivered = {}
    ffmpeg = core.tool('ffmpeg')
    for label, path, plan, exported in (
        ('shortened', short_wav, short, short_export), ('extended', long_wav, long, long_export),
    ):
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', path, '-f', 'null', '-'])
        samples = _read_wav(path)
        _require(len(samples) == exported['result']['frames'] and
                 abs(len(samples) - round(48000 * plan['duration'] / TICKS_PER_SEC)) <= 1,
                 f'{label} WAV duration does not agree with the remix length')
        intro, outro = samples[9600:19200, 0], samples[-14400:-4800, 0]
        _require(abs(_frequency(intro) - 250) <= 5 and abs(_frequency(outro) - 610) <= 5
                 and all(np.max(np.abs(block)) > 1000 for block in np.array_split(samples[:, 0], 20)),
                 f'{label} export lost the original intro, outro or interior audio')
        delivered[label] = {'seconds': plan['seconds'], 'target_seconds': plan['targetSeconds'], 'bpm': plan['bpm'],
                            'cuts': plan['cuts'], 'pieces': plan['pieces'], 'samples': len(samples),
                            'intro_hz': _frequency(intro), 'outro_hz': _frequency(outro), 'sha256': sha256(path)}
    _require(sha256(base) == before and sha256(crowded) == crowded_hash and sha256(source) == source_hash,
             'Remix changed an input project or source file')
    return {'status': 'passed', **delivered, 'reverted_seconds': reverted['seconds'],
            'collision_refused': True, 'source_sha256': source_hash, 'strict_decode': 'passed'}
