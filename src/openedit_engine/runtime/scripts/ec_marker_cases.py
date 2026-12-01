"""EffectCraft 0.26.0 review-marker live regression through the public stdio MCP.

Covers composition and layer markers: ``markers.set`` (new comp marker) and ``markers.list``
read back comment / time / duration / label, ``layer.addMarker`` adds a layer marker,
``markers.convert`` moves a comp marker onto a layer, and ``markers.delete`` removes a layer
marker. A saved reopen preserves both marker kinds. Source project hash is asserted unchanged.
"""
from pathlib import Path
import tempfile

from file_hash import sha256
from effectcraft_native_cases import _command, _require, _tool


def verify(run, root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='ec-markers-'))
    base = work / 'base.ecproj'
    checks = {}

    def job(calls, proj=None):
        results = run('effectcraft', calls, project=str(proj) if proj is not None else None)
        _require(isinstance(results, list) and len(results) == len(calls),
                 'Native runner must return one ordered result per call')
        return results

    def check(name, action, *dependencies):
        blocked = [key for key in dependencies if checks[key]['status'] != 'passed']
        if blocked:
            checks[name] = {'status': 'blocked', 'blocked_by': blocked}
            return None
        try:
            evidence = action()
        except Exception as exc:
            checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            return None
        checks[name] = {'status': 'passed', **evidence}
        return evidence

    setup = job([
        _tool('open_project', new=True),
        _command('comp.new', name='Markers', width=160, height=96, frameRate=24, duration=2),
        _command('layer.newSolid', name='Plate', color='#3366ff'),
        _tool('get_comp'),
        _tool('save_project', path=str(base)),
    ])
    layer = setup[3]['layers'][0]['id']
    base_hash = sha256(base)

    marked = work / 'marked.ecproj'
    session = job([
        _command('markers.set', new=True, time=0.5, duration=0.25, comment='review note', label='Red'),
        _command('markers.list'),
        _command('layer.addMarker', layers=[layer], time=1.0, comment='layer note'),
        _command('markers.list', layer=layer),
        _tool('save_project', path=str(marked)),
    ], proj=base)

    def comp_marker():
        marker = session[1][0]
        _require(session[0]['index'] == 0 and marker['comment'] == 'review note'
                 and marker['time'] == 0.5 and marker['duration'] == 0.25 and marker['label'] == 'Red',
                 f'Comp marker not read back: {session[0]} / {session[1]}')
        return {'index': session[0]['index'], 'marker': marker}

    def layer_marker():
        marker = session[3][0]
        _require(marker['comment'] == 'layer note' and marker['time'] == 1.0,
                 f'Layer marker not read back: {session[3]}')
        return {'marker': marker}

    reopen = job([_command('markers.list'), _command('markers.list', layer=layer)], proj=marked)

    def save_reopen():
        _require(reopen[0][0]['comment'] == 'review note' and reopen[1][0]['comment'] == 'layer note',
                 f'Reopened project lost markers: {reopen}')
        return {'project': str(marked), 'comp_markers': len(reopen[0]), 'layer_markers': len(reopen[1])}

    converted = work / 'converted.ecproj'
    convert_session = job([
        _command('markers.convert', index=0, toLayer=layer),
        _command('markers.list'),
        _command('markers.list', layer=layer),
        _tool('save_project', path=str(converted)),
    ], proj=marked)

    def markers_convert():
        _require(convert_session[1] == [] and len(convert_session[2]) == 2,
                 f'convert did not move the comp marker onto the layer: {convert_session[1]} / {convert_session[2]}')
        return {'comp_after': convert_session[1], 'layer_count': len(convert_session[2])}

    delete_session = job([
        _command('markers.delete', layer=layer, index=0),
        _command('markers.list', layer=layer),
    ], proj=converted)

    def markers_delete():
        _require(len(delete_session[1]) == 1,
                 f'delete did not remove one layer marker: {delete_session[1]}')
        return {'layer_markers_after': len(delete_session[1])}

    def source_hashes():
        _require(sha256(base) == base_hash, 'Source project hash changed during marker edits')
        return {'base_project_sha256': base_hash, 'base_project': str(base)}

    check('markers.set+list', comp_marker)
    check('layer.addMarker', layer_marker)
    check('save_reopen', save_reopen, 'markers.set+list', 'layer.addMarker')
    check('markers.convert', markers_convert, 'save_reopen')
    check('markers.delete', markers_delete, 'markers.convert')
    check('source_hashes', source_hashes)

    passed = all(row['status'] == 'passed' for row in checks.values())
    return {'status': 'passed' if passed else 'failed', 'backend': 'effectcraft',
            'work_dir': str(work), 'project': str(marked), 'checks': checks}
