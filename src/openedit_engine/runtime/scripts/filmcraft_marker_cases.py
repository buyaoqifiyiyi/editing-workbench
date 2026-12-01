"""Verify sequence review notes through the public timeline and FilmCraft command interfaces."""
import csv
import json

from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require


def verify(job, run, root, source):
    root.mkdir()
    parent = job('timeline', {'project': str(source)})

    def edit(state, folder, steps):
        return job('timeline', {'project': state['project'], 'revision': state['revision'],
                                'out': str(root / folder), 'edits': json.dumps(steps, ensure_ascii=False)})

    def step(name, /, **params):
        return {'id': 'markers.' + name, 'params': params}

    note = '检查转场，保留环境声'
    state = edit(parent, 'notes', [
        step('addRange', frame=6, durationFrames=9, name='审片', comment=note, author='Reviewer'),
        step('addChapter', frame=24, name='第二章'), step('addFlashCue', frame=30, name='提示'),
    ])
    by_name = {m['name']: m for m in state['markers']}
    review, chapter, cue = [by_name[name] for name in ('审片', '第二章', '提示')]
    _require((review['start_frame'], review['end_frame'], review['comment']) == (6, 15, note)
             and chapter['kind'] == 'Chapter' and cue['kind'] == 'FlashCue', 'Review range or marker kinds differ')
    comment = '声音, "已校正"\n待复听'
    revised = edit(state, 'revised', [
        step('edit', marker=review['id'], frame=8, durationFrames=10, comment=comment, author='Editor'),
        step('delete', marker=cue['id']),
    ])
    saved = job('timeline', {'project': revised['project']})
    rows = {m['id']: m for m in saved['markers']}
    amended = rows[review['id']]
    _require((amended['start_frame'], amended['end_frame'], amended['comment'], amended['author']) ==
             (8, 18, comment, 'Editor') and rows[chapter['id']] == chapter and cue['id'] not in rows,
             'Saved review changed its neighbor or lost its edits')
    undone = job('timeline', {'project': revised['project'], 'undo': True})
    _require(undone['revision'] == state['revision'] and undone['markers'] == state['markers'],
             'Undo did not restore the prior review notes')
    path = root / 'review.csv'
    receipt, = run('filmcraft', [_command('markers.exportCsv', path=str(path))], project=revised['project'])
    with path.open(encoding='utf-8-sig', newline='') as stream:
        exported = {int(row['Marker ID']): row for row in csv.DictReader(stream)}
    row = exported[review['id']]
    _require(receipt['markers'] == len(rows) and exported.keys() == rows.keys() and row['Comment'] == comment
             and row['Author'] == 'Editor' and int(row['Start Ticks']) == amended['start']
             and int(row['Duration Ticks']) == amended['duration'], 'CSV lost marker identity, timing or quoted text')

    # Program In/Out is inclusive. A five-frame selection becomes a half-open five-frame range marker.
    tick = TICKS_PER_SEC // 30
    seek = []
    for suffix, frame in [('VideoIn', 3), ('AudioIn', 5), ('VideoOut', 13), ('AudioOut', 15)]:
        seek.extend([_command('markers.markSplit' + suffix, frame=frame, target='program'),
                     _command('markers.goToSplit' + suffix, target='program')])
    start, end = 4, 8
    calls = [_command('markers.markIn', frame=start, target='program'), _command('markers.markOut', frame=end, target='program'),
             _command('markers.addRangeInOut', name='选区'), _call('sequence_inspect'), *seek,
             _command('markers.clearInOut', target='program'), _call('sequence_inspect')]
    _, _, mark, marked, *tail = run('filmcraft', calls, project=revised['project'])
    selected = next(m for m in marked['markers'] if m['id'] == mark['marker'])
    _require((selected['start'], selected['duration']) == (start*tick, (end-start+1)*tick), 'In/Out span differs')
    _require([r['time'] for r in tail[1:8:2]] == [i*tick for i in (3, 5, 13, 15)], 'Split A/V navigation drifted')
    cleared = tail[-1]
    _require(cleared['in'] is None and cleared['out'] is None and all(v is None for v in cleared['split'].values()),
             'Clearing program marks left a split point')
    source_item = marked['video'][0]['items'][0]['item']
    _, _, source_note, _, empty_source, untouched_sequence = run('filmcraft', [
        _command('source.open', item=source_item, focus=False),
        _command('markers.add', target='source', time=tick*15, name='同步点'),
        _command('source.inspect'), _command('markers.clearAll', target='source'),
        _command('source.inspect'), _call('sequence_inspect'),
    ], project=revised['project'])
    _require(any(m['name'] == '同步点' and m['start'] == tick*15 for m in source_note['markers'])
             and not empty_source['markers'] and untouched_sequence['markers'] == [
                 m for m in marked['markers'] if m['id'] != mark['marker']
             ], 'Clearing source notes affected the sequence or left a source note')
    _, _, forward, _, backward, _, removed = run('filmcraft', [
        _command('playhead.set', frame=9), _command('markers.goNext', target='program'), _call('sequence_inspect'),
        _command('markers.goPrev', target='program'), _call('sequence_inspect'),
        _command('markers.clearCurrent', target='program'), _call('sequence_inspect'),
    ], project=revised['project'])
    _require(forward['playhead'] == chapter['start'] and backward['playhead'] == amended['start']
             and {m['id'] for m in removed['markers']} == rows.keys() - {review['id']},
             'Marker navigation or clearing at the playhead targeted the wrong note')
    _, _, _, at_in, _, at_out, _, after_in, _, after_out = run('filmcraft', [
        _command('playhead.set', frame=10), _command('markers.markClip'), _command('markers.goToIn', target='program'),
        _call('sequence_inspect'), _command('markers.goToOut', target='program'), _call('sequence_inspect'),
        _command('markers.clearIn', target='program'), _call('sequence_inspect'),
        _command('markers.clearOut', target='program'), _call('sequence_inspect'),
    ], project=revised['project'])
    first_clip = marked['video'][0]['items'][0]
    _require(at_in['playhead'] == at_in['in'] == first_clip['start']
             and at_out['playhead'] == at_out['out'] == first_clip['end'] - tick
             and after_in['in'] is None and after_in['out'] == at_out['out']
             and after_out['in'] is None and after_out['out'] is None,
             'Mark clip, navigation or independent In/Out clearing changed the selected bounds')
    return {'status': 'passed', 'project': revised['project'], 'csv': str(path),
            'native_commands': sorted(set(state['native_commands'] + revised['native_commands'])),
            'review_frames': [amended['start_frame'], amended['end_frame']], 'original_revision': parent['revision']}
