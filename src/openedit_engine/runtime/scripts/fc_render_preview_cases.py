"""Verify FilmCraft work-area export and the lifecycle of picture and sound previews."""
from pathlib import Path

from PIL import Image

from craft_session_cases import _text_json, headless_session
from file_hash import sha256
from filmcraft_native_cases import _require
import runtime_core as core


def verify(call, root):
    root.mkdir()
    picture, sound = root / 'plate.png', root / 'tone.wav'
    project, movie = root / 'preview.fcproj', root / 'work-area.mp4'
    Image.new('RGB', (160, 96), 'red').save(picture)
    ffmpeg = core.tool('ffmpeg')
    core.run([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
              'sine=frequency=500:sample_rate=48000:duration=1', sound])
    input_hashes = [sha256(path) for path in (picture, sound)]
    tick = core.TICKS_PER_SEC // 24
    marks = {'start': 4 * tick, 'end': 12 * tick}

    def command(native, name, /, **params):
        return _text_json(native('command_run', id=name, params=params))

    with headless_session(call, 'filmcraft') as native:
        command(native, 'file.newSequence', name='Preview cache', width=160, height=96, fps=24, video=1, audio=1)
        video, audio = _text_json(native('media_import', paths=[str(picture), str(sound)]))['items']
        clip, = command(native, 'timeline.place', item=video, track='V1', frame=0, duration={'frame': 24})['clips']
        command(native, 'timeline.place', item=audio, track='A1', frame=0, duration={'frame': 24})
        command(native, 'file.saveAs', path=str(project))
    project_hash = sha256(project)
    decoded = {}
    with headless_session(call, 'filmcraft', project) as native:
        _require(command(native, 'sequence.workAreaBar', show=True)['show'], 'Work area bar did not turn on')
        _require(command(native, 'sequence.setWorkArea', start=0, end=24 * tick) == {'start': 0, 'end': 24 * tick},
                 'Could not set the full work area')
        command(native, 'sequence.setWorkAreaIn', frame=4)
        trimmed = command(native, 'sequence.setWorkAreaOut', frame=12)
        _require(trimmed == marks, f'The work area edges differ: {trimmed}')
        exported = command(native, 'file.exportMedia', path=str(movie), format='h264', range='workArea', wait=True)
        _require(exported['result']['frames'] == 8 and not exported['offlineMedia'], 'Work area export has the wrong range')
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])

        command(native, 'markers.markIn', target='program', frame=4)
        command(native, 'markers.markOut', target='program', frame=11)
        window = command(native, 'sequence.renderInToOut', wait=True)
        partial = command(native, 'sequence.renderBar')
        path = Path(partial['dir']).resolve()
        _require(path.is_relative_to(root.resolve()) and partial['files'] == 1 and window['frames'] == 8
                 and partial['segments'][0]['renderedFrames'] == 8, f'Wrong partial cache: {partial}')
        for preview in path.glob('*.mov'):
            core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', preview, '-f', 'null', '-'])
            decoded[preview.name] = sha256(preview)
        _require(len(decoded) == 1, 'Expected exactly one decodable video preview')
        removed = command(native, 'sequence.deleteRenderFilesInToOut')
        empty = command(native, 'sequence.renderBar')
        _require(removed['deleted'] == 1 and empty['files'] == empty['segments'][0]['renderedFrames'] == 0
                 and not list(path.glob('*.mov')), 'Deleting the marked preview did not invalidate its cache')

        command(native, 'markers.clearInOut', target='program')
        command(native, 'timeline.select', clips=[clip])
        selected = command(native, 'sequence.renderSelection', wait=True)
        all_video = command(native, 'sequence.renderBar')
        _require(selected['frames'] == 24 and all_video['segments'][0]['renderedFrames'] == 24
                 and all_video['segments'][0]['state'] == 'green', 'Selected video did not fully render')
        audio_preview = command(native, 'sequence.renderAudio', wait=True)
        cache = command(native, 'sequence.renderBar')
        waves = list(path.glob('*.wav'))
        _require(audio_preview['samples'] == 48000 and len(waves) == 1 and cache['files'] == 2,
                 f'Audio preview did not produce a one-second WAV: {audio_preview}')
        wav, = waves
        pcm = root / 'preview-mono.pcm'
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', wav,
                  '-f', 's16le', '-ar', '48000', '-ac', '1', pcm])
        _require(pcm.stat().st_size == 48000 * 2, 'The one-second audio preview decoded to the wrong duration')
        decoded[wav.name] = sha256(wav)
        deleted = command(native, 'sequence.deleteRenderFiles')
        final = command(native, 'sequence.renderBar')
        _require(deleted['deleted'] == 2 and final['files'] == 0 and not any(path.iterdir()),
                 'Preview cache still contained files after clearing the sequence')
    _require(project_hash == sha256(project) and input_hashes == [sha256(path) for path in (picture, sound)],
             'Preview work changed the original project or source media')
    return {'status': 'passed', 'work_area': marks, 'work_area_export_frames': exported['result']['frames'],
            'partial_preview_frames': window['frames'], 'selected_preview_frames': selected['frames'],
            'audio_samples': audio_preview['samples'], 'decoded_preview_hashes': decoded,
            'export_sha256': sha256(movie), 'strict_decode': 'passed', 'cache_empty': True,
            'effects_preview': _effects_preview(call, root, picture, ffmpeg)}


def _effects_preview(call, root, picture, ffmpeg):
    project = root / 'effect-preview.fcproj'

    def command(native, name, /, **params):
        return _text_json(native('command_run', id=name, params=params))

    with headless_session(call, 'filmcraft') as native:
        command(native, 'file.newSequence', name='Effects preview', width=160, height=96, fps=120, video=1, audio=0)
        item, = _text_json(native('media_import', paths=[str(picture)]))['items']
        clip, = command(native, 'timeline.place', item=item, track='V1', frame=0, duration={'frame': 16})['clips']
        command(native, 'file.saveAs', path=str(project))
        # The effects-only render selects clips whose estimated cost exceeds its preview budget.
        for _ in range(40):
            command(native, 'effects.apply', clips=[clip], effect='Gaussian Blur')
        before = command(native, 'sequence.renderBar')
        segment, = before['segments']
        _require(segment['state'] == 'red' and segment['costMs'] > segment['budgetMs'],
                 f'Effects-only fixture did not exceed the preview budget: {segment}')
        command(native, 'markers.markIn', target='program', frame=4)
        command(native, 'markers.markOut', target='program', frame=7)
        preview = command(native, 'sequence.renderEffectsInToOut', wait=True)
        cached = command(native, 'sequence.renderBar')
        _require(preview['frames'] == cached['segments'][0]['renderedFrames'] == 4 and cached['files'] == 1,
                 f'Effects-only render did not cache exactly the marked range: {preview}, {cached}')
        path = Path(cached['dir']).resolve()
        _require(path.is_relative_to(root.resolve()), 'Effects preview wrote outside the fixture')
        result, = path.glob('*.mov')
        core.run([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-i', result, '-f', 'null', '-'])
        return {'frames': 4, 'cost_ms': segment['costMs'], 'budget_ms': segment['budgetMs'],
                'strict_decode': 'passed', 'sha256': sha256(result)}
