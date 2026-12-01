"""Exercise screenplay edits, slate coverage, and source cues on an isolated FilmCraft project."""
from craft_tools import FILMCRAFT_SCRIPT_COLORS
from filmcraft_native_cases import TICKS_PER_SEC, _command, _require


def verify(job, work, seed, sources):
    project = work / 'script-edits.fcproj'
    created, _ = job([_command('script.create', name='站台分镜'),
                      _command('file.saveAs', path=str(project))], seed)
    item = created['item']

    def step(name, /, **params):
        return _command(f'script.{name}', item=item, **params)

    def edit(*steps):
        # A fresh headless session reopens the last saved state for each group.
        return job([*steps, _command('file.saveAs', path=str(project))], project)[:-1]

    def inspect():
        result, = job([step('inspect')], project)
        return result['document']

    opening, = inspect()['lines']
    first = opening['id']
    edit(step('editLine', line=first, text='走过站台'),
         step('setLabel', line=first, scene='2A', page='3'),
         step('pasteText', afterLine=first, text='列车进站\n车门打开\n离开'))
    lines = inspect()['lines']
    text = ['走过站台', '列车进站', '车门打开', '离开']
    _require([row['text'] for row in lines] == text and lines[0]['scene'] == '2A' and lines[0]['page'] == '3',
             'Script text, scene or page changed after reopening')
    _, second, third, last = [row['id'] for row in lines]
    split, = edit(step('splitLine', line=second, text=text[1], at=2))
    _require([row['text'] for row in inspect()['lines']][1:3] == ['列车', '进站'], 'Split used the wrong text offset')
    merged, inserted = edit(step('mergeWithPrevious', line=split['line'], text='进站'),
                            step('insertLine', after=third, text='临时台词'))
    _require(merged['line'] == second and merged['text'] == text[1]
             and inspect()['lines'][3] == {'id': inserted['line'], 'text': '临时台词'},
             'Merge or insert changed the wrong line')
    edit(step('deleteLine', line=inserted['line']))
    _require(inspect()['lines'] == lines, 'Removing the temporary line affected the rest of the screenplay')

    slate = edit(step('addSlate', name='站台'))[0]['slate']
    red, blue = sources
    a, b = edit(step('addTake', slate=slate, source=red, startLine=first, endLine=second),
                step('addTake', slate=slate, source=blue, startLine=first, endLine=third))
    take, alternate = a['take'], b['take']
    color_checks = []
    for color in FILMCRAFT_SCRIPT_COLORS:
        color_checks.extend([step('setTakeStyle', take=take, color=color, lineColors=[{'line': first, 'color': color}]),
                             step('inspect')])
    results = edit(*color_checks)
    for color, result in zip(FILMCRAFT_SCRIPT_COLORS, results[1::2], strict=True):
        observed = result['document']['slates'][0]['takes'][0]
        _require(observed['color'] == color and observed['line_colors'] == [{'line': first, 'color': color}],
                 f'Script style {color} did not reach both the take and the individual line')
    point = TICKS_PER_SEC // 2
    *_, marker = edit(step('setCoverage', take=take, startLine=first, endLine=third),
                      step('setTakeStyle', take=take, color='Blue', lineColors=[{'line': second, 'color': 'Rose'}],
                           offscreenLines=[second]),
                      step('setThumbnailTime', take=take, time=TICKS_PER_SEC),
                      step('moveTake', take=alternate, direction=-1),
                      step('addMark', take=take, line=first, sourceTime=TICKS_PER_SEC))
    mark = marker['mark']
    edit(step('setMarkTime', take=take, mark=mark, sourceTime=point),
         step('moveMark', take=take, mark=mark, line=second),
         step('moveThumbnail', slate=slate, line=first, x=110))
    board, = inspect()['slates']
    moved = board['takes'][1]
    _require([row['id'] for row in board['takes']] == [alternate, take]
             and (moved['start_line'], moved['end_line'], moved['offscreen_lines']) == (first, third, [second])
             and moved['color'] == 'Blue' and moved['line_colors'] == [{'line': second, 'color': 'Rose'}]
             and moved['thumbnail_time'] == TICKS_PER_SEC and (board['thumbnail_line'], board['thumbnail_x']) == (first, 110)
             and moved['marks'] == [{'id': mark, 'line': second, 'source_time': point}], 'Take edits did not persist')
    edit(step('shiftSlate', slate=slate, delta=1, x=140))
    board, = inspect()['slates']
    moved = board['takes'][1]
    _require((board['thumbnail_line'], board['thumbnail_x']) == (second, 140)
             and (moved['start_line'], moved['end_line'], moved['offscreen_lines']) == (second, last, [third])
             and moved['marks'][0]['line'] == third, 'Slate shift lost relative coverage or mark placement')
    cue, section = job([step('cueLine', take=take, line=third),
                        step('copySection', startLine=first, endLine=last, slates=[slate])], project)
    _require(cue['item'] == red and abs(cue['time'] - point) <= TICKS_PER_SEC // 24
             and section['lines'] == lines and section['slates'] == [board], 'Line cue or copied section differs')
    pasted, = edit(step('pasteSection', section=section, afterLine=last))
    doc = inspect()
    copied = doc['lines'][len(lines):]
    copied_ids = [row['id'] for row in copied]
    _require([row['text'] for row in copied] == text and copied[0]['scene'] == '2A' and copied[0]['page'] == '3'
             and len(set(copied_ids) | {row['id'] for row in lines}) == 2 * len(lines)
             and (pasted['startLine'], pasted['endLine']) == (copied_ids[0], copied_ids[-1]),
             'Pasted lines lost their text, labels or independent IDs')
    clone, = [row for row in doc['slates'] if row['id'] != slate]
    copied_take = clone['takes'][1]
    copied_mark, = copied_take['marks']
    _require(copied_take['id'] != take and copied_mark['id'] != mark and copied_take['source'] == red
             and copied_mark['line'] == copied_ids[2] and copied_mark['source_time'] == point,
             'Pasted take or mark still refers to the original section')
    snapshot = work / 'script-copied.fcproj'
    job([_command('file.saveAs', path=str(snapshot))], project)
    edit(step('deleteMark', take=take, mark=mark))
    _require(not inspect()['slates'][0]['takes'][1].get('marks'), 'Deleted mark survived reopening')
    edit(step('rebindTake', take=take, source=blue, discardMarks=True),
         step('deleteTake', take=alternate))
    remaining, = inspect()['slates'][0]['takes']
    _require(remaining['id'] == take and remaining['source'] == blue, 'Rebind or deletion changed the wrong take')
    edit(step('deleteSlate', slate=slate))
    _require(inspect()['slates'] == [clone], 'Deleting the original slate damaged its independent copy')
    final_cue, = job([step('cueMark', take=copied_take['id'], mark=copied_mark['id'])], project)
    _require(final_cue == cue, 'Copied mark no longer cues the original footage after editing its source section')
    return {'project': str(project), 'copied_project': str(snapshot), 'lines': text, 'copied_lines': copied_ids,
            'source': red, 'rebound_source': blue, 'copied_mark': copied_mark['id'], 'cue_ticks': cue['time'],
            'verified_colors': list(FILMCRAFT_SCRIPT_COLORS)}
