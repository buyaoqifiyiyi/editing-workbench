"""Verify FilmCraft saved and unsaved search bins through the public workbench."""
from io import BytesIO

from PIL import Image

from craft_rpc import extract_png_bytes
from craft_session_cases import _text_json
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require
import runtime_core as core


def verify(run, root, session_call):
    root.mkdir()
    names = ('TAKE-A-green', 'take-A-red', 'take-B-blue')
    assets = [root / f'{name}.png' for name in names]
    for path, color in zip(assets, ('lime', 'red', 'blue'), strict=True):
        Image.new('RGB', (160, 96), color).save(path)
    source_hashes = [sha256(path) for path in assets]
    base, stored, used, removed = (root / f'{label}.fcproj' for label in ('base', 'stored', 'used', 'removed'))

    def fc(calls, project=None):
        return run('filmcraft', calls, project)

    def save(path):
        return _command('file.saveAs', path=str(path))

    def row(text, operator='contains'):
        return {'column': 'Name', 'operator': operator, 'text': text}

    _, imported, _ = fc([
        _command('file.newSequence', name='Selected takes', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=list(map(str, assets))), save(base),
    ])
    green, red, blue = imported['items']
    original = sha256(base)
    empty, case, conjunction, summary, _ = fc([
        _call('openedit_search_bins'),
        _command('file.newSearchBin', name='精确大小写', caseSensitive=True, **row('take-A')),
        _command('file.newSearchBin', name='素材交集', rows=[
            row('take-A', 'beginsWith'), row('.png', 'endsWith'), row('red', 'doesNotContain'),
        ], matchAll=True),
        _call('openedit_search_bins'), save(stored),
    ], base)
    _require(empty['bins'] == [] and case['items'] == [red] and conjunction['items'] == [green]
             and [entry['bin'] for entry in summary['bins']] == [case['bin'], conjunction['bin']],
             'The live search-bin list or the case-sensitive and intersection queries differ')
    original_stored = sha256(stored)

    summaries, live_before, _, changed_matches, edited, live_after, _, _ = fc([
        _call('openedit_search_bins'),
        {**_command('project.searchBinItems', bin=None),
         'bindings': [{'from': [1, 'bins', 1, 'bin'], 'to': ['params', 'bin']}]},
        _command('clip.rename', item=blue, name='take-A blue'),
        _command('project.searchBinItems', bin=case['bin']),
        _command('project.editSearchBin', bin=conjunction['bin'], name='红或蓝', rows=[row('red'), row('blue')],
                 matchAll=False),
        _command('project.searchBinItems', bin=conjunction['bin']),
        {**_command('timeline.place', item=None, track='V1', frame=0, duration={'frame': 12}),
         'bindings': [{'from': [6, 'items', 1], 'to': ['params', 'item']}]},
        save(used),
    ], stored)
    _require(summaries == summary and live_before['items'] == [green]
             and changed_matches['items'] == [red, blue] and edited['query']['match_all'] is False
             and live_after['items'] == [red, blue],
             'Reopened search-bin IDs or the edited union did not produce the expected media')
    movie = root / 'selection.mp4'
    actual, state, image, rendered = fc([
        _call('openedit_search_bins'), _call('sequence_inspect'),
        _call('render_frame', seconds=.25, max_side=160),
        _command('file.exportMedia', path=str(movie), format='h264', wait=True),
    ], used)
    actual_rows = {entry['bin']: entry for entry in actual['bins']}
    _require(actual_rows[conjunction['bin']]['name'] == '红或蓝' and state['video'][0]['items'][0]['item'] == blue
             and rendered['result']['frames'] == 12, 'The chosen search result was not placed or exported')
    payload = extract_png_bytes(image)
    _require(payload is not None, 'FilmCraft did not return a search-result PNG')
    (root / 'selected.png').write_bytes(payload)
    with Image.open(BytesIO(payload)) as png:
        pixel = png.convert('RGB').getpixel((80, 48))
        _require(pixel[2] > 230 and max(pixel[:2]) < 25, 'The search-selected media rendered the wrong source')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', movie, '-f', 'null', '-'])

    def session(**arguments):
        return session_call('craft_session', arguments)

    sid = _text_json(session(action='open', backend='filmcraft', project=str(used)))['session_id']
    try:
        declared = _text_json(session(action='list', session_id=sid))['tools']
        _require(any(row['name'] == 'openedit_search_bins' and row['requires_desktop'] is False for row in declared),
                 'The persistent public directory omitted the search-bin tool')
        found = _text_json(session(action='call', session_id=sid, tool='openedit_search_bins'))
        _require(found == actual, 'The persistent session and the batch tool listed different bins')
        _text_json(session(action='call', session_id=sid, tool='command_run',
                           arguments={'id': 'project.deleteSearchBin', 'params': {'bin': conjunction['bin']}}))
        live = _text_json(session(action='call', session_id=sid, tool='openedit_search_bins'))
        _require([entry['bin'] for entry in live['bins']] == [case['bin']],
                 'A search-bin deletion was missing from the live unsaved list')
        _text_json(session(action='call', session_id=sid, tool='command_run',
                           arguments={'id': 'file.saveAs', 'params': {'path': str(removed)}}))
    finally:
        _text_json(session(action='close', session_id=sid))
    final, project, edit = fc([_call('openedit_search_bins'), _call('project_inspect'), _call('sequence_inspect')], removed)
    _require(final == live and {green, red, blue} <= {item.get('item') for item in project['root']['children']}
             and edit['video'][0]['items'][0]['item'] == blue and sha256(base) == original
             and sha256(stored) == original_stored and [sha256(path) for path in assets] == source_hashes,
             'Deleting a search rule changed the source projects, source media or timeline')
    return {'status': 'passed', 'case_search': case['items'], 'after_rename': changed_matches['items'],
            'intersection': live_before['items'],
            'union': live_after['items'], 'placed_item': blue, 'preview_rgb': pixel,
            'frames': rendered['result']['frames'], 'strict_decode': 'passed', 'movie_sha256': sha256(movie)}
