"""Check source patching, editing targets and track switches on independently addressed tracks."""
from io import BytesIO
import wave

from PIL import Image

from craft_rpc import extract_png_bytes
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(run, root, inspectors):
    root.mkdir()
    source = root / 'source.mp4'
    project = root / 'patched.fcproj'
    core.run([core.tool('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=160x96:r=24:d=1',
              '-f', 'lavfi', '-i', 'sine=f=440:r=48000:d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', '-shortest', str(source)])
    inspect = inspectors['inspect_switches']
    state = inspectors['inspect_targeting']

    def session(steps, src=None):
        return run('filmcraft', steps, src)

    def cmd(name, **params):
        return _command('timeline.' + name, **params)

    _, imported, seq, _, _, patch, _, placed, _ = session([
        _command('file.newSequence', name='Patch targets', width=160, height=96, fps=24, audio=8, video=8),
        _call('media_import', paths=[str(source)]), inspect,
        cmd('setTargeting', track='V3', sourcePatch=True), cmd('setTargeting', track='A4', sourcePatch=True),
        state, {**cmd('place', item=None, frame=0), 'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        inspect, _command('file.saveAs', path=str(project))])
    video, audio = ([tr['id'] for tr in seq[k]] for k in ('video', 'audio'))
    target = patch['targeting'][str(seq['id'])]
    _require(not imported['errors'] and (target['video_dest'], target['audio_dest']) == (video[2], audio[3])
             and {tr['id'] for tr in placed['video'] + placed['audio'] if tr['items']} == {video[2], audio[3]},
             'Placement ignored source patching or put media on extra tracks')

    for kind, letter, ids, other in [('Video', 'V', video, audio), ('Audio', 'A', audio, video)]:
        steps = [cmd('toggleAll' + kind + 'Targets')]
        steps.extend(cmd('toggleTarget' + letter + str(i)) for i in range(1, len(ids) + 1))
        steps.append(cmd('toggleAll' + kind + 'Targets'))
        results = session(steps, project)
        for i, result in enumerate(results[:-1]):
            _require(set(result['targeted']) == set(other + ids[:i]), f'{letter} target mismatch after {i}')
        _require(set(results[-1]['targeted']) == set(other), f'All {kind} targets did not clear')

    av = [cmd('toggleAllVideoTargets'), cmd('toggleAllAudioTargets'), cmd('toggleTargetV3'), cmd('toggleTargetA4')]
    vup, aup, vdown, adown, voff, von, aoff, aon = session([
        *av, cmd('moveVideoTargetsUp'), cmd('moveAudioTargetsUp'), cmd('moveVideoTargetsDown'),
        cmd('moveAudioTargetsDown'), cmd('toggleAllSourceVideo'), cmd('toggleAllSourceVideo'),
        cmd('toggleAllSourceAudio'), cmd('toggleAllSourceAudio')], project)[len(av):]
    for result, expected in zip((vup, aup, vdown, adown),
                                ((video[3], audio[3]), (video[3], audio[2]), (video[2], audio[2]), (video[2], audio[3]))):
        _require(set(result['targeted']) == set(expected), 'Unexpected visual direction of track movement')
    _require(voff['videoDest'] is None and von['videoDest'] == video[0]
             and aoff['audioDest'] is None and aon['audioDest'] == audio[0], 'Source patch toggles differ')

    frame = _call('render_frame', seconds=.5, max_side=160)
    def wav(name):
        return _command('file.exportMedia', path=str(root / name), format='wav', wait=True)
    base, dry, _, off, hidden, _, restored, _, muted, silent, _, solo = session([
        *av, frame, wav('original.wav'), cmd('toggleOutputTargetedVideo'), inspect, frame,
        _command('edit.undo'), frame, cmd('toggleMuteTargetedAudio'), inspect, wav('muted.wav'),
        cmd('toggleSoloTargetedAudio'), inspect], project)[len(av):]
    def image(data):
        with Image.open(BytesIO(extract_png_bytes(data))) as png:
            return png.convert('RGB')
    first, black, again = map(image, (base, hidden, restored))
    _require(first.getpixel((80, 48))[0] > 220 and max(black.getpixel((80, 48))) < 16
             and first.tobytes() == again.tobytes(), 'Target output or undo produced incorrect frames')
    _require([t['id'] for t in off['video'] if not t['enabled']] == [video[2]]
             and [t['id'] for t in muted['audio'] if t['muted']] == [audio[3]]
             and [t['id'] for t in solo['audio'] if t['solo']] == [audio[3]], 'Wrong track switches changed')
    samples = []
    for name, receipt in [('original.wav', dry), ('muted.wav', silent)]:
        path = root / name
        _require(not receipt['offlineMedia'], f'{name}: missing source media')
        core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path), '-f', 'null', '-'])
        with wave.open(str(path)) as stream:
            _require(stream.getframerate() == stream.getnframes() == receipt['result']['frames'] == 48000
                     and stream.getsampwidth() == 2, f'{name}: expected one second of 48 kHz PCM16')
            samples.append(stream.readframes(stream.getnframes()))
    _require(any(samples[0]) and len(samples[0]) == len(samples[1]) and not any(samples[1]),
             'Target mute did not silence the exported audio')
    return {'status': 'passed', 'video_tracks': len(video), 'audio_tracks': len(audio), 'project': str(project),
            'video_source_track': 'V3', 'audio_source_track': 'A4', 'undo_frame_match': True,
            'muted_wav': str(root / 'muted.wav'), 'strict_decode': 'passed'}
