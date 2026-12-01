"""Measure the music and dialogue separately in reopened FilmCraft mixdowns."""
from array import array
from copy import deepcopy
from math import cos, hypot, log10, sin, tau
from pathlib import Path
import subprocess

from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def _tones(path):
    raw = subprocess.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
                          '-ac', '1', '-ar', '48000', '-f', 's16le', '-'], check=True, capture_output=True)
    samples = array('h')
    samples.frombytes(raw.stdout)
    _require(len(samples) == 6 * 48000, 'Expected six seconds of decoded audio')
    levels = []
    for start in (24000, 144000, 264000):
        window = samples[start:start + 9600]
        row = []
        for frequency in (220, 900):
            phase = tau * frequency / 48000
            row.append(hypot(sum(v * cos(phase*i) for i, v in enumerate(window)),
                             sum(v * sin(phase*i) for i, v in enumerate(window))) / len(window))
        levels.append(row)
    return levels


def verify(job, run, root, copy_steps):
    root.mkdir()
    profile = root / 'profile'
    base = root / 'base.fcproj'
    music, voice = root / 'music.wav', root / 'voice.wav'
    for path, frequency, seconds in [(music, 220, 6), (voice, 900, 2)]:
        core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                  f'sine=frequency={frequency}:duration={seconds}:sample_rate=48000', path])

    def fc(steps, project=None):
        return run('filmcraft', steps, project, data_dir=str(profile))

    placements = [{**_command('timeline.place', track=track, item=None, frame=frame, video=False, audio=True),
                   'bindings': [{'from': [2, 'items', n], 'to': ['params', 'item']}]}
                  for n, track, frame in [(0, 'A1', 0), (1, 'A2', 48)]]
    _, _, bed, speech, _ = fc([_command('file.newSequence', name='Music and VO', width=160, height=96,
                                        fps=24, video=1, audio=2), _call('media_import', paths=[str(music), str(voice)]),
                                *placements, _command('file.saveAs', path=str(base))])
    bed, speech = bed['clips'], speech['clips']
    commands = set()

    def edit(source, folder, steps):
        reply = job('timeline', {'project': str(source), 'revision': sha256(source), 'out': str(root/folder),
                                 'edits': steps})
        commands.update(reply['native_commands'])
        return reply

    def step(name, clips, **params):
        return {'id': 'essentialSound.' + name, 'params': {'clips': clips, **params}}

    def inspect(project):
        report, = fc([_command('essentialSound.inspect', clips=bed + speech)], project)
        return report

    def render(project, label):
        output = root / (label + '.wav')
        fc([_command('file.exportMedia', path=str(output), format='wav', wait=True)], project)
        return _tones(output)

    source_hash = sha256(base)
    tagged = Path(edit(base, 'tagged', [step('setType', bed, type='music'), step('setType', speech, type='dialogue'),
                                        step('applyPreset', bed, preset='Duck Under Dialogue', type='music'),
                                        step('set', bed, values={'ducking.reduceDb': -12})])['project'])
    state = inspect(tagged)
    _require({r['clip']: r['type'] for r in state['clips']} == {bed[0]: 'Music', speech[0]: 'Dialogue'},
             'Reopened project has incorrect audio roles')
    # Start with the unedited destination. Copy only the bed's settings, then tag its dialogue separately.
    transfer = deepcopy(copy_steps)
    copied = root / 'copied.fcproj'
    for s, override in zip(transfer, [{'clips': bed}, {'path': str(base)}, {'clips': bed}, {'path': str(copied)}]):
        s['arguments']['params'].update(override)
    preset = transfer[0]['arguments']['params']['name']
    *_, final = fc([*transfer, _command('essentialSound.deletePreset', name=preset, type='music'),
                             _command('essentialSound.inspect', clips=bed)], tagged)
    _require(all(p['name'] != preset for p in final['presets']['Music']), 'Deleted session preset is still listed')
    copied_state = inspect(copied)
    copied_bed = next(r for r in copied_state['clips'] if r['clip'] == bed[0])
    _require(copied_bed['type'] == 'Music' and copied_bed['settings']['ducking']['reduce_db'] == -12
             and not next(r for r in copied_state['clips'] if r['clip'] == speech[0])['type'],
             'Copied preset changed another clip or lost its ducking amount after reopen')
    changed = edit(copied, 'mixed', [step('setType', speech, type='dialogue'), step('autoMatch', speech, target=-22),
                                     step('generateDucking', bed)])
    gain, duck = [entry['clips'][0] for entry in changed['audio_analysis']]
    keys = duck['keyframes']
    _require(duck['triggers'] == speech and [k['levelDb'] for k in keys] == [0, -12, -12, 0]
             and keys[0]['seconds'] < 2 and abs(keys[1]['seconds']-2) < .05
             and abs(keys[2]['seconds']-4) < .05 and keys[3]['seconds'] > 4,
             'Ducking envelope does not cover the dialogue interval')
    _require(gain['clip'] == speech[0] and abs(gain['gainDb'] + gain['measuredLufs'] + 22) < .01,
             'Dialogue gain does not match the measured loudness and target')
    dry = render(tagged, 'dry')
    mixed = Path(changed['project'])
    wet = render(mixed, 'wet')
    bed_db = [20 * log10(b[0] / a[0]) for a,b in zip(dry, wet)]
    voice_db = 20 * log10(wet[1][1] / dry[1][1])
    _require(max(abs(a-b) for a,b in zip(bed_db, [0,-12,0])) < .1 and abs(voice_db-gain['gainDb']) < .1,
             f'Decoded mix differs from the envelope/gain: music {bed_db}, voice {voice_db}')
    cleared = edit(mixed, 'cleared', [step('clearType', speech)])
    state = inspect(cleared['project'])
    types = {r['clip']:r['type'] for r in state['clips']}
    _require(types[bed[0]] == 'Music' and types[speech[0]] != 'Dialogue' and
             all(p['name'] != preset for p in state['presets']['Music']) and sha256(base) == source_hash,
             'Clearing a role changed the wrong item')
    return {'status': 'passed', 'project': str(mixed), 'wav': str(root/'wet.wav'), 'music_db': bed_db,
            'dialogue_db': voice_db, 'strict_decode': 'passed', 'native_commands': sorted(commands)}
