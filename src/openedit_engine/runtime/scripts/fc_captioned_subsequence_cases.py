"""Verify a caption-bearing FilmCraft subsequence through the public timeline MCP operation."""
from pathlib import Path

from PIL import Image

from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require
from file_hash import sha256


def verify(job, run, root):
    root.mkdir()
    ordinary = _verify_rate(job, run, root / '24fps', 24, 1)
    broadcast = _verify_rate(job, run, root / 'ntsc', 30000, 1001)
    return {**ordinary, 'broadcast_rate': broadcast}


def _verify_rate(job, run, root, rate_num, rate_den):
    root.mkdir()
    tick = TICKS_PER_SEC * rate_den // rate_num

    def timestamp(frame):
        milliseconds = round(frame * 1000 * rate_den / rate_num)
        seconds, fraction = divmod(milliseconds, 1000)
        return f'00:00:{seconds:02}.{fraction:03}'

    media = [root / f'{color}.png' for color in ('red', 'blue', 'lime')]
    for file in media:
        Image.new('RGB', (160, 96), file.stem).save(file)
    caption_file = root / 'source.vtt'
    caption_file.write_text('WEBVTT\n\nSTYLE\n::cue { color: lime; }\n\n'
                            f'opening\n{timestamp(2)} --> {timestamp(7)} line:15% align:start\n'
                            f'<v Speaker><i>开头</i>\n\nclosing\n{timestamp(10)} --> {timestamp(16)}\n'
                            f'结尾\n\noutside\n{timestamp(18)} --> {timestamp(21)}\n不要带入\n\n', encoding='utf-8')
    project = root / 'source.fcproj'
    setup = [_command('file.newSequence', name='Original', width=160, height=96,
                      fps=rate_num / rate_den, video=1, audio=0),
             _call('media_import', paths=list(map(str, media)))]
    for index, start in enumerate((0, 8, 16)):
        setup.append({**_command('timeline.place', item=None, track='V1', frame=start, duration={'frame': 8}),
                      'bindings': [{'from': [2, 'items', index], 'to': ['params', 'item']}]})
    setup.extend([
        _command('captions.import', path=str(caption_file), name='交付字幕', language='zh'),
        _command('captions.setStyle', track='C1', size=46, background=False, color='#eeffffff', align='left'),
        _command('captions.setTrack', track='C1', locked=True, syncLock=False),
        _command('captions.newTrack', name='Reference', language='en'),
        {**_command('captions.add', track=None, text='Reference', seconds=6 * rate_den / rate_num,
                    durationSeconds=3 * rate_den / rate_num),
         'bindings': [{'from': [9, 'track'], 'to': ['params', 'track']}]},
        {**_command('captions.setTrack', track=None, enabled=False),
         'bindings': [{'from': [9, 'track'], 'to': ['params', 'track']}]},
        _command('markers.markIn', target='program', frame=2),
        _command('markers.markOut', target='program', frame=20),
        _command('file.saveAs', path=str(project)),
    ])
    source = run('filmcraft', setup)[0]['sequence']
    audit = [_call('sequence_inspect'), _command('captions.list')]
    original, source_subs = run('filmcraft', audit, project)
    digest = sha256(project)

    result = job('timeline', {'project': str(project), 'revision': digest, 'out': str(root / 'version'),
                              'edits': [{'id': 'sequence.makeCaptionedSubsequence',
                                         'params': {'name': 'Handoff', 'start_frame': 4, 'end_frame': 14}}]})
    revised = Path(result['project'])
    delivered_vtt = root / 'delivered.vtt'
    picture_a, picture_b = root / 'cut-before.png', root / 'cut-after.png'
    child, subs = run('filmcraft', audit, revised)
    source_tracks = {track['name']: track for track in source_subs['tracks']}
    child_tracks = {track['name']: track for track in subs['tracks']}
    styled, hidden = child_tracks['交付字幕'], child_tracks['Reference']
    _, _, _, _, original_again, subs_again = run('filmcraft', [
        _command('captions.export', track=styled['id'], format='vtt', path=str(delivered_vtt)),
        _command('file.exportFrame', target='program', path=str(picture_a), format='png', time=3 * tick),
        _command('file.exportFrame', target='program', path=str(picture_b), format='png', time=4 * tick),
        _command('sequence.open', item=source), *audit,
    ], revised)
    spans = [[row['name'], row['startFrame'], row['endFrame'], row['sourceIn'] // tick, row['sourceOut'] // tick]
             for row in child['video'][0]['items']]
    rate = child['settings']['frame_rate']
    _require(rate == {'num': rate_num, 'den': rate_den} and result['native_commands'] == ['sequence.makeSubsequence']
             and result['sequence'] == child['id']
             and child['id'] != source and child['durationFrames'] == 10 and child['name'] == 'Handoff'
             and spans == [['red.png', 0, 4, 4, 8], ['blue.png', 4, 10, 0, 6]],
             f'Workstation did not save the intended subsequence: {spans}')
    native_cues = [[cue['text'], cue['start'] // tick, cue['end'] // tick, cue['speaker'], cue['settings']]
                   for cue in styled['captions']]
    _require(native_cues == [['<i>开头</i>', 0, 3, 'Speaker', 'line:15% align:start'], ['结尾', 6, 10, None, '']]
             and styled['name'] == '交付字幕' and styled['language'] == 'zh' and styled['locked']
             and not styled['syncLock'] and styled['style'] == source_tracks['交付字幕']['style']
             and list(child_tracks) == list(source_tracks)
             and hidden['name'] == 'Reference' and not hidden['enabled'] and len(hidden['captions']) == 1,
             f'Subsequence lost a cue, track flag or style: {subs}')
    vtt = delivered_vtt.read_text(encoding='utf-8')
    _require(all(marker in vtt for marker in ('STYLE', 'opening\n', 'closing\n')) and 'outside\n' not in vtt,
             'WebVTT cue IDs or style block were lost after reopening')
    _require(original_again['video'] == original['video'] and original_again['in'] == original['in']
             and original_again['out'] == original['out'] and subs_again['tracks'] == source_subs['tracks']
             and sha256(project) == digest, 'Creating a subsequence changed the source sequence or project')
    colors = []
    for file in (picture_a, picture_b):
        with Image.open(file) as frame:
            colors.append(frame.convert('RGB').getpixel((80, 48)))
    _require(colors == [(255, 0, 0), (0, 0, 255)], f'Reopened child rendered the wrong cut: {colors}')
    return {'status': 'passed', 'child_frames': 10, 'frame_rate': rate, 'video_ranges': spans, 'cue_ranges': native_cues,
            'hidden_track_cues': len(hidden['captions']), 'style_preserved': True, 'webvtt_roundtrip': True,
            'source_hash': digest, 'preview_rgb': colors}
