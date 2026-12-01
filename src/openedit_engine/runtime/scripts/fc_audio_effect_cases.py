"""Exercise FilmCraft's Audio catalog through saved clip effects, inserts and PCM exports."""
from array import array
import json
from math import log10, sin, sqrt, tau
from pathlib import Path
from random import Random
from tempfile import mkdtemp
import wave

from file_hash import sha256
from filmcraft_native_cases import _batch_result, _call, _command, _require, _step
import runtime_core as core


_RATE = 48000
_GROUP_SIZE = 8
_INTRINSIC = {
    'volume': ('level', -6.0),
    'channel_volume': ('left', -9.0),
    'panner': ('balance', 60.0),
}
# FilmCraft 0.21.0 Audio registry IDs, corroborated by its bundled README
# documenting the absence of VST3 and Audio Units hosting in that release.
_KNOWN_BUILTINS = set(_INTRINSIC) | {
    'amplify', 'analog_delay', 'balance_a', 'bandpass', 'bass', 'binauralizer',
    'channel_mixer_a', 'channel_volume_a', 'chorus_flanger', 'convolution_reverb',
    'declicker', 'deesser', 'dehummer', 'delay', 'denoise', 'dereverb',
    'distortion', 'dynamics', 'dynamics_rack', 'fft_filter', 'fill_left', 'fill_right',
    'flanger', 'graphic_eq', 'graphic_eq_20', 'graphic_eq_30', 'guitar_suite',
    'hard_limiter', 'highpass', 'invert_a', 'loudness_radar', 'lowpass', 'mastering',
    'multiband_compressor', 'multitap_delay', 'mute', 'notch', 'panner_ambisonics',
    'parametric_eq', 'phaser', 'pitch_shifter', 'scientific_filter', 'simple_eq',
    'simple_notch', 'single_band_compressor', 'speech_enhance', 'stereo_expander',
    'stereo_width', 'studio_reverb', 'surround_reverb', 'swap_channels', 'treble',
    'tube_compressor', 'vocal_enhancer', 'volume_a',
}
# Use non-neutral settings where defaults might leave this fixture unchanged.
_PARAMS = {
    'amplify': {'gain': -6.0},
    'balance_a': {'balance': 60.0},
    'bass': {'boost': 8.0},
    'channel_mixer_a': {'l_from_r': 60.0},
    'channel_volume_a': {'left': -6.0},
    'declicker': {'threshold': 10.0},
    'deesser': {'threshold': -34.0},
    'delay': {'delay': 0.13},
    'fft_filter': {'p4_gain': -16.0},
    'graphic_eq': {'gain': -6.0, 'b6': 6.0},
    'graphic_eq_20': {'gain': -6.0, 'b11': 6.0},
    'graphic_eq_30': {'gain': -6.0, 'b16': 6.0},
    'hard_limiter': {'max': -14.0},
    'mastering': {'eq_mid': 8.0},
    'mute': {'mute': True},
    'notch': {'n1_on': True},
    'panner_ambisonics': {'pan': 90.0, 'tilt': 30.0},
    'parametric_eq': {'mid_gain': -12.0},
    'pitch_shifter': {'semitones': 4.0},
    'simple_eq': {'boost': 9.0},
    'stereo_expander': {'expand': 160.0},
    'stereo_width': {'width': 60.0},
    'treble': {'boost': 9.0},
    'volume_a': {'level': -6.0},
}


def _fixture(path):
    # Independent L/R tones, hum, sibilant frequencies, noise and impulses.
    # A dry interval exposes tails, and two signal levels exercise dynamics.
    rng = Random(203)
    samples = array('h')
    for n in range(_RATE):
        t = n * tau / _RATE
        gain = 1.0 if n < 24000 else 0.18 if n < 36000 else 0.0
        left = 0.25 * sin(1000 * t) + 0.12 * sin(60 * t) + 0.23 * sin(6000 * t)
        right = 0.28 * sin(613 * t) + 0.10 * sin(120 * t) + 0.17 * sin(9500 * t)
        click = 0.35 if n in (8000, 19200, 31900) else 0.0
        samples.extend(round(32767 * (gain * tone + 0.02 * rng.uniform(-1, 1) + click))
                       if gain else 0 for tone in (left, right))
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, _RATE, 0, 'NONE', 'not compressed'))
        # wave accepts native-endian PCM and handles endian conversion itself.
        stream.writeframes(samples.tobytes())
    return samples


def _decode(path, exported):
    native = exported['result']
    _require(native['frames'] == _RATE and not exported['offlineMedia'] and path.is_file()
             and native['bytes'] == path.stat().st_size,
             f'Native export did not produce one second of online audio: {exported}')
    info = core.probe(path)
    _require(info['audio_codec'] == 'pcm_s16le' and info['channels'] == 2
             and info['sample_rate'] == _RATE and info['duration_us'] == 1_000_000,
             f'Wrong exported WAV format: {info}')
    core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
              '-i', path, '-map', '0:a:0', '-f', 'null', '-'])
    samples = array('h')
    with wave.open(str(path), 'rb') as stream:
        samples.frombytes(stream.readframes(_RATE))
    _require(len(samples) == 2 * _RATE, 'Decoded audio sample count differs from the export')
    return samples, {
        'wav': str(path), 'sha256': sha256(path), 'strict_decode': 'passed',
        'codec': info['audio_codec'], 'sample_rate': _RATE, 'channels': 2, 'sample_frames': _RATE,
        'peak_pcm16': max(map(abs, samples)), 'warnings': exported['warnings'],
    }


def _difference(a, b):
    return sqrt(sum((left - right) ** 2 for left, right in zip(a, b, strict=True)) / len(a))


def _check_intrinsic_audio(effect, audio, samples, baseline):
    changes = {}
    for index, channel in enumerate(('left', 'right')):
        wet_energy = sum(sample ** 2 for sample in samples[index::2])
        dry_energy = sum(sample ** 2 for sample in baseline[index::2])
        changes[channel] = round(10 * log10(wet_energy / dry_energy), 4) if wet_energy and dry_energy else None
    audio['channel_rms_change_db'] = changes
    left, right = changes.values()
    _require(left is not None and right is not None, f'{effect} lost signal in a channel: {changes}')
    if effect == 'volume':
        matches = abs(left + 6) < 0.1 and abs(right + 6) < 0.1
        check = 'both channels attenuated by 6 dB'
    elif effect == 'channel_volume':
        matches = abs(left + 9) < 0.1 and abs(right) < 0.1
        check = 'left channel attenuated by 9 dB; right channel preserved'
    else:
        matches = left < -3 and abs(right) < 0.1
        check = 'rightward balance attenuated the left channel and preserved the right'
    _require(matches, f'{effect} expected {check}; measured RMS change {changes}')
    audio['check'] = check


def _export_steps(track, output):
    return [
        _step('mixer.setStrip', strip=track, solo=True),
        _step('file.exportMedia', path=str(output), format='wav', wait=True),
        _step('mixer.setStrip', strip=track, solo=False),
    ]


def verify(run, work_dir, catalog):
    """Return one workflow verdict per native Audio ID and save the projects, WAVs and evidence."""
    rows = [row for row in catalog if row['kind'] == 'Audio']
    cases = {
        row['id']: {
            'name': row['name'], 'catalog_path': row['path'],
            'origin': 'built_in' if row['id'] in _KNOWN_BUILTINS else 'unknown',
            'plugin_dependency': 'none' if row['id'] in _KNOWN_BUILTINS else 'unknown',
            'placement': 'intrinsic_clip_effect' if row['id'] in _INTRINSIC else 'mixer_insert',
        }
        for row in rows
    }
    root = Path(work_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(dir=root, prefix='fc-audio-effects-'))
    source = work / 'source.wav'
    report = {
        'cases': cases, 'source': str(source), 'audio_catalog_count': len(rows),
        'export_granularity': 'one soloed track and WAV per effect, with a dry reference',
        'origin_evidence': 'FilmCraft 0.21.0 Audio catalog and bundled README plugin hosting status',
        'evidence_file': str(work / 'evidence.json'),
    }

    def job(calls, project=None):
        results = run('filmcraft', calls, project=str(project) if project else None)
        _require(isinstance(results, list) and len(results) == len(calls),
                 'FilmCraft runner must return one ordered result per call')
        return results

    def batch(steps, project):
        result, = job([_call('command_batch', steps=steps)], project)
        return _batch_result(result, len(steps))

    def fail(ids, stage, exc):
        for effect in ids:
            cases[effect].update(status='failed', stage=stage, error=f'{type(exc).__name__}: {exc}')

    def render(project, tracks, baseline):
        # A failed public batch drops its result array. Bisect only on errors
        # and allocate new output paths for retries after partial exports.
        outputs = Path(mkdtemp(dir=project.parent, prefix='wav-'))
        paths = {effect: outputs / f'{track}.wav' for effect, track in tracks.items()}
        steps = [step for effect, track in tracks.items() for step in _export_steps(track, paths[effect])]
        try:
            results = batch(steps, project)
        except Exception as exc:
            if len(tracks) == 1:
                fail(tracks, 'export', exc)
            else:
                items = list(tracks.items())
                middle = len(items) // 2
                render(project, dict(items[:middle]), baseline)
                render(project, dict(items[middle:]), baseline)
            return
        for index, (effect, track) in enumerate(tracks.items()):
            try:
                solo, exported, reset = results[3 * index:3 * index + 3]
                _require(solo['ref'] == reset['ref'] == track and solo['solo'] and not reset['solo'],
                         f'Native mixer failed to isolate {track}')
                samples, audio = _decode(paths[effect], exported)
                delta = _difference(samples, baseline)
                audio['delta_from_dry_rms_pcm16'] = round(delta, 6)
                cases[effect]['audio'] = audio
                if effect in _INTRINSIC:
                    _check_intrinsic_audio(effect, audio, samples, baseline)
                elif effect == 'mute':
                    _require(audio['peak_pcm16'] <= 1, 'Mute insert rendered audible samples')
                    audio['check'] = 'silent PCM'
                elif effect == 'loudness_radar':
                    _require(delta <= 1, 'Loudness meter insert altered the rendered audio')
                    audio['check'] = 'transparent PCM; meter readout not exposed by this workflow'
                else:
                    _require(audio['peak_pcm16'] > 1, 'Effect rendered no audible samples')
                    _require(delta > 2, 'Effect output matches the dry reference within PCM quantization')
                    audio['check'] = 'non-silent PCM with a measurable change from dry'
                cases[effect]['status'] = 'passed'
            except Exception as exc:
                fail([effect], 'audio_check', exc)

    def group(ids, base, baseline, clips=None):
        group_dir = Path(mkdtemp(dir=work, prefix='group-'))
        project = group_dir / 'effects.fcproj'
        tracks = {effect: f'A{index}' for index, effect in enumerate(ids, 2)}
        steps = []
        for effect, track in tracks.items():
            if clips is not None:
                param, value = _INTRINSIC[effect]
                steps.append(_step('effects.setParam', clip=clips[track], effect=effect, param=param, value=value))
            else:
                steps.append(_step('mixer.addInsert', strip=track, effect=effect, slot=0))
                if effect in _PARAMS:
                    steps.append(_step('mixer.setInsert', strip=track, slot=0, params=_PARAMS[effect]))
        try:
            batch([*steps, _step('file.saveAs', path=str(project))], base)
        except Exception as exc:
            if len(ids) == 1:
                fail(ids, 'edit_and_save' if clips is not None else 'attach_and_save', exc)
            else:
                middle = len(ids) // 2
                group(ids[:middle], base, baseline, clips)
                group(ids[middle:], base, baseline, clips)
            return

        try:
            if clips is not None:
                sequence, = job([_call('sequence_inspect')], project)
            else:
                mixer, = job([_command('mixer.inspect')], project)
                strips = {strip['ref']: strip for strip in mixer['strips']}
        except Exception as exc:
            fail(ids, 'reopen', exc)
            return
        ready = {}
        for effect, track in tracks.items():
            try:
                if clips is not None:
                    clip, = sequence['audio'][int(track[1:]) - 1]['items']
                    _require(clip['clip'] == clips[track], f'Reopened {track} lost clip {clips[track]}')
                    saved, = (entry for entry in clip['effects'] if entry['effect'] == effect)
                    param, value = _INTRINSIC[effect]
                    _require(saved['enabled'] and saved['params'].get(param) == {
                        'keyframes': 0, 'value': f'Float({value})',
                    }, f'Reopened {effect} lost enabled static {param}={value}: {saved}')
                    cases[effect].update(clip=clip['clip'], reopened_clip_effect=saved)
                else:
                    insert, = strips[track]['inserts']
                    _require(strips[track]['kind'] == 'audio' and insert['effect'] == effect
                             and insert['slot'] == 0 and insert['enabled'],
                             f'Reopened {track} did not retain enabled {effect}: {insert}')
                    for key, value in _PARAMS.get(effect, {}).items():
                        _require(insert['params'].get(key) == value, f'Reopened {effect} lost {key}={value}')
                    cases[effect]['reopened_insert'] = insert
                cases[effect].update(track=track, project=str(project))
                ready[effect] = track
            except Exception as exc:
                fail([effect], 'reopen', exc)
        if ready:
            render(project, ready, baseline)

    try:
        _require(cases and len(rows) == len(cases), 'Audio catalog is empty or has duplicate native IDs')
        source_samples = _fixture(source)
        original = work / 'imported.fcproj'
        _, _, imported, _ = job([
            _command('file.newProject', name='Audio effect regression'),
            _command('file.newSequence', name='Audio inserts', width=320, height=180, fps=30,
                     sampleRate=_RATE, mix='Stereo', video=1, audio=_GROUP_SIZE + 1),
            _call('media_import', paths=[str(source)]),
            _command('file.saveAs', path=str(original)),
        ])
        _require(not imported['errors'] and len(imported['items']) == 1, f'WAV import failed: {imported}')
        item, = imported['items']
        base = work / 'dry.fcproj'
        *placed, _ = batch([
            *[_step('timeline.place', item=item, track=f'A{number}', frame=0, duration={'frame': 30})
              for number in range(1, _GROUP_SIZE + 2)],
            _step('file.saveAs', path=str(base)),
        ], original)
        clips = {f'A{number}': result['clips'][0] for number, result in enumerate(placed, 1)}
        dry_output = work / 'dry.wav'
        _, dry_export, _ = batch(_export_steps('A1', dry_output), base)
        baseline, audio = _decode(dry_output, dry_export)
        dry_delta = _difference(baseline, source_samples)
        _require(dry_delta <= 2, f'Soloed dry track differs from the source: RMS delta {dry_delta} PCM16')
        report['dry_reference'] = {**audio, 'delta_from_source_rms_pcm16': round(dry_delta, 6)}
    except Exception as exc:
        fail(cases, 'fixture', exc)
        report['error'] = f'{type(exc).__name__}: {exc}'
    else:
        intrinsic = [effect for effect in _INTRINSIC if effect in cases]
        if intrinsic:
            group(intrinsic, base, baseline, clips)
        ids = [effect for effect in cases if effect not in _INTRINSIC]
        for offset in range(0, len(ids), _GROUP_SIZE):
            group(ids[offset:offset + _GROUP_SIZE], base, baseline)

    report['status'] = ('passed' if cases and not report.get('error')
                        and all(row['status'] == 'passed' for row in cases.values()) else 'failed')
    Path(report['evidence_file']).write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n',
                                             encoding='utf-8')
    return report
