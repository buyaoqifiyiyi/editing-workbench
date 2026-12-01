"""Verify native FilmCraft exchange exports and reimport through the public stdio MCP."""
import csv
import struct

from PIL import Image

from craft_session_cases import _text_json, headless_session
from filmcraft_native_cases import _require
from file_hash import sha256
import runtime_core as core


def verify(call, root):
    root.mkdir()
    source = root / 'source.mp4'
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-f', 'lavfi',
              '-i', 'testsrc2=size=160x96:rate=24:duration=2',
              '-f', 'lavfi', '-i', 'sine=frequency=500:sample_rate=48000:duration=2',
              '-c:v', 'libx264', '-c:a', 'aac', '-pix_fmt', 'yuv420p', source])
    unused = root / 'unused.png'
    Image.new('RGB', (160, 96), 'blue').save(unused)
    base = root / 'original.fcproj'
    reference = root / 'reference.png'
    tick = core.TICKS_PER_SEC // 24
    expected = [[0, 12, 6, 18], [12, 24, 24, 36]]
    formats = {
        'file.exportOtio': 'otio', 'file.exportFcpxml': 'fcpxml', 'file.exportFcp7Xml': 'xml',
        'file.exportEdl': 'edl', 'file.exportAaf': 'aaf', 'file.exportOmf': 'omf',
        'file.exportInterchange': 'otio',
    }

    def command(native, name, /, **params):
        return _text_json(native('command_run', id=name, params=params))

    def spans(sequence, kind):
        return [[row['startFrame'], row['endFrame'], row['sourceIn'] // tick, row['sourceOut'] // tick]
                for track in sequence[kind] for row in track['items']]

    with headless_session(call, 'filmcraft') as native:
        seq = command(native, 'file.newSequence', name='OpenEdit Exchange', width=160, height=96, fps=24)['sequence']
        item, _ = _text_json(native('media_import', paths=[str(source), str(unused)]))['items']
        for start, source_in in ((0, 6), (12, 24)):
            command(native, 'timeline.place', item=item, track='V1', frame=start,
                    sourceIn={'frame': source_in}, duration={'frame': 12})
        initial = _text_json(native('sequence_inspect'))
        _require(spans(initial, 'video') == spans(initial, 'audio') == expected,
                 'FilmCraft exchange fixture has the wrong picture or audio cuts')
        command(native, 'file.newSequence', name='Unused sequence', width=160, height=96, fps=24)
        command(native, 'sequence.open', item=seq)
        command(native, 'file.saveAs', path=str(base))
    original = {'project': sha256(base), 'media': sha256(source)}
    outputs = {}
    selection = root / 'handoff' / 'selected.fcproj'
    selection.parent.mkdir()
    with headless_session(call, 'filmcraft', base) as native:
        command(native, 'file.exportFrame', path=str(reference), format='png', target='program', time=14 * tick)
        picked = command(native, 'file.exportSelectionProject', path=str(selection), items=[seq])
        _require(len(picked['items']) == 2, f'Selected project did not include exactly the sequence and media: {picked}')
        ale = root / 'metadata.ale'
        result = command(native, 'file.exportAle', path=str(ale), items=[item])
        heading, data = ale.read_text(encoding='utf-8-sig').split('\nData\n', 1)
        columns = heading.split('\nColumn\n', 1)[1].strip().split('\t')
        row, = csv.DictReader(data.splitlines(), fieldnames=columns, delimiter='\t')
        _require(result['clips'] == 1 and (row['Name'], row['Tracks'], row['Start'], row['End'])
                 == ('source.mp4', 'VA1', '00:00:00:00', '00:00:02:00'),
                 f'ALE did not represent the selected source clip: {row}')
        for name, fmt in formats.items():
            out = root / f'{name.removeprefix("file.")}.{fmt}'
            params = {'format': fmt} if name == 'file.exportInterchange' else {}
            exported = command(native, name, path=str(out), **params)
            _require(out.stat().st_size == exported['bytes'] > 0, f'{name} returned the wrong file size')
            outputs[name] = (out, exported['report'])

    with headless_session(call, 'filmcraft', selection) as native:
        project = _text_json(native('project_inspect'))
        names = sorted(row['name'] for row in project['root']['children'])
        state = _text_json(native('sequence_inspect'))
        _require(names == ['OpenEdit Exchange', 'source.mp4']
                 and spans(state, 'video') == spans(state, 'audio') == expected,
                 f'Selected project did not reopen with just the selected sequence and dependencies: {names}')
        picture = selection.parent / 'reopened.png'
        command(native, 'file.exportFrame', path=str(picture), format='png', target='program', time=14 * tick)
        with Image.open(reference) as before, Image.open(picture) as after:
            _require(before.size == after.size and before.tobytes() == after.tobytes(),
                     'Moving the selected project into a separate folder lost its linked media')
    _require(outputs['file.exportOtio'][0].read_bytes() == outputs['file.exportInterchange'][0].read_bytes(),
             'Generic OTIO export differed from the dedicated command')
    evidence = {}
    for name, (out, export_notes) in outputs.items():
        with headless_session(call, 'filmcraft') as native:
            if out.suffix == '.aaf':
                imported = command(native, 'file.importAaf', path=str(out))
            else:
                reply = _text_json(native('media_import', paths=[str(out)]))
                _require(not reply['errors'] and len(reply['documents']) == 1, f'Cannot read {out.name}: {reply}')
                imported, = reply['documents']
            sequence = _text_json(native('sequence_inspect'))
            video, audio = spans(sequence, 'video'), spans(sequence, 'audio')
            sound_only = out.suffix == '.omf'
            _require(video == ([] if sound_only else expected) and audio == expected
                     and not imported['offlineMedia'] and imported['linkedMedia'] >= 1,
                     f'{name} changed edit ranges or lost its source: {video}, {audio}, {imported}')
            notes = imported['report']
            if out.suffix == '.edl':
                _require(any('assumed 24 fps' in note for note in notes),
                         f'EDL did not report its inferred frame rate: {notes}')
            if sound_only:
                _require(any('audio only' in note for note in export_notes), 'OMF omitted its no-video report')
            else:
                sample = root / f'{out.stem}.png'
                command(native, 'file.exportFrame', path=str(sample), format='png', target='program', time=14 * tick)
                with Image.open(reference) as a, Image.open(sample) as b:
                    dimensions = b.size
                    if out.suffix == '.edl':
                        # EDL carries no raster. FilmCraft creates a default-size sequence.
                        pixels = (a.convert('RGB').getpixel((a.width // 2, a.height // 2)),
                                  b.convert('RGB').getpixel((b.width // 2, b.height // 2)))
                        _require(max(abs(x - y) for x, y in zip(*pixels)) <= 5,
                                 f'EDL program frame center differs after reimport: {a.size}, {b.size}, {pixels}')
                    else:
                        _require(a.size == b.size and a.convert('RGB').tobytes() == b.convert('RGB').tobytes(),
                                 f'{name} rendered a different frame after reimport: {a.size}, {b.size}')
            if out.suffix in ('.aaf', '.omf'):
                wav = root / f'{out.suffix[1:]}-reopened.wav'
                exported = command(native, 'file.exportMedia', path=str(wav), format='wav', wait=True)
                _require(not exported['offlineMedia'], f'{name} reopened audio contains offline media: {exported}')
                pcm = wav.with_suffix('.pcm')
                core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', wav,
                          '-f', 's16le', '-ar', '48000', '-ac', '1', pcm])
                samples = [value for value, in struct.iter_unpack('<h', pcm.read_bytes())]
                crossings = sum(a <= 0 < b for a, b in zip(samples, samples[1:]))
                _require(len(samples) == 48000 and 495 <= crossings <= 505 and max(samples) > 1000,
                         f'{name} reopened audio is silent, shortened or has the wrong frequency: {crossings}')
            evidence[name] = {'format': imported['format'], 'video_ranges': video, 'audio_ranges': audio,
                              'export_notes': export_notes, 'import_notes': notes, 'sha256': sha256(out),
                              'program_frame_check': None if sound_only else (
                                  'center_pixel' if out.suffix == '.edl' else 'pixel_exact'),
                              'program_frame_size': None if sound_only else dimensions,
                              'audio_decode': 'passed' if out.suffix in ('.aaf', '.omf') else None}
    _require(original == {'project': sha256(base), 'media': sha256(source)},
             'Interchange changed a source project or asset')
    return {'status': 'passed', 'formats': evidence, 'ale': {'clips': result['clips'], 'source_name': row['Name']},
            'reference_frame': 14, 'source_hashes': original, 'selection_project': names}
