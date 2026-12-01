"""Reopen FilmCraft send/submix edits and compare their PCM exports with the dry track."""
from math import log10

from fc_audio_effect_cases import _decode, _fixture
from filmcraft_native_cases import _call, _command, _require


def verify(run, root):
    root.mkdir()
    source, dry = root / 'input.wav', root / 'dry.fcproj'
    _fixture(source)
    run('filmcraft', [
        _command('file.newSequence', name='Send return', width=160, height=96, fps=30, video=1, audio=1),
        _call('media_import', paths=[str(source)]),
        {**_command('timeline.place', item=None, track='A1', frame=0, audio=True, video=False),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        _command('mixer.setValue', strip='A1', lane='volume', value=-12),
        _command('file.saveAs', path=str(dry))])

    def render(project):
        wav = project.with_suffix('.wav')
        state, export = run('filmcraft', [_command('mixer.inspect'),
                            _command('file.exportMedia', path=str(wav), format='wav', wait=True)], project)
        samples, _ = _decode(wav, export)
        return {s['ref']: s for s in state['strips']}, samples

    strips, reference = render(dry)
    _require(strips['A1']['at']['volumeDb'] == -12 and not strips['A1']['sends'] and max(reference) > 500,
             'Dry mixer settings or signal differ')
    parallel = root / 'parallel.fcproj'
    bus, send, _ = run('filmcraft', [
        _command('mixer.addSubmix', name='Parallel', channels='Stereo'),
        {**_command('mixer.addSend', strip='A1', target=None, levelDb=0, preFader=False),
         'bindings': [{'from': [1, 'ref'], 'to': ['params', 'target']}]},
        _command('file.saveAs', path=str(parallel))], dry)
    ref, index = bus['ref'], send['send']
    strips, wet = render(parallel)
    route, = strips['A1']['sends']
    _require(strips[ref]['name'] == 'Parallel' and route['target'] == ref and route['send'] == index
             and route['levelDb'] == 0 and not route['preFader'] and not route['muted'], 'Send was not restored')
    gain = 10 * log10(sum(x*x for x in wet) / sum(x*x for x in reference))
    _require(abs(gain - 6.02) < .1, f'Unity parallel send: expected +6.02 dB, measured {gain:.3f}')

    muted = root / 'muted.fcproj'
    run('filmcraft', [_command('mixer.setSend', strip='A1', send=index, muted=True),
                      _command('file.saveAs', path=str(muted))], parallel)
    strips, samples = render(muted)
    _require(strips['A1']['sends'][0]['muted'] and samples == reference, 'Muting the send did not restore dry PCM')
    removed = root / 'removed.fcproj'
    run('filmcraft', [_command('mixer.removeSend', strip='A1', send=index),
                      _command('mixer.deleteSubmix', strip=ref), _command('file.saveAs', path=str(removed))], muted)
    strips, samples = render(removed)
    _require(ref not in strips and not strips['A1']['sends'] and samples == reference,
             'Removing the bus and send did not restore the dry mixer')
    return {'status': 'passed', 'parallel_gain_db': gain, 'muted_pcm_equals_dry': True,
            'removed_pcm_equals_dry': True, 'project': str(parallel)}
