"""FilmCraft 0.21 project-template regression through the public craft-tools runner.

``verify(run, root)`` requires run(backend, calls, project=None, data_dir=...).
All projects, media and the headless profile are created below a fresh work directory.
"""
from pathlib import Path
from tempfile import mkdtemp

from PIL import Image

from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require


def verify(run, root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix='fc-project-template-', dir=root))
    template_name = work.name
    profile = work / 'profile'
    profile.mkdir()
    media = work / 'plate.png'
    Image.new('RGB', (160, 96), (220, 30, 30)).save(media)
    source, template, project = (work / name for name in ('source.fcproj', 'template.fcproj', 'created.fcproj'))

    def fc(calls, project_path=None):
        result = run('filmcraft', calls, project=str(project_path) if project_path else None,
                     data_dir=str(profile))
        _require(isinstance(result, list) and len(result) == len(calls), 'Missing native results')
        return result

    built = fc([
        _command('file.newProject', name='Template source'),
        _command('file.newSequence', name='Template sequence', width=160, height=96, fps=30, video=2, audio=1),
        _call('media_import', paths=[str(media)]),
        {**_command('timeline.place', item=None, track='V1', frame=0, duration={'frame': 30}),
         'bindings': [{'from': [3, 'items', 0], 'to': ['params', 'item']}]},
        _command('markers.add', frame=5, name='Cut note', comment='Retained'),
        _command('file.saveAs', path=str(source)),
        _command('file.saveAsTemplate', name=template_name, path=str(template)),
        _command('file.templates'),
    ])
    _require(not built[2]['errors'] and len(built[2]['items']) == 1 and source.is_file() and template.is_file(),
             'Source, media or template was not saved')
    _require(built[6]['name'] == template_name and Path(built[6]['path']).resolve() == template,
             'Template save returned the wrong name or path')
    # Headless FC 0.21 has no template data directory: a supplied path is not registered in file.templates.
    _require(built[7] == [], f'Unexpected headless template list: {built[7]}')
    source_hash, template_hash, media_hash = map(sha256, (source, template, media))

    # With no registered templates FC treats the supplied name as a file path.
    try:
        fc([_command('file.newProjectFromTemplate', template=template_name, name='By name')])
    except RuntimeError as exc:
        _require(template_name in str(exc) and 'os error 2' in str(exc),
                 f'Name lookup failed for an unexpected reason: {exc}')
    else:
        raise ValueError('Unregistered template unexpectedly opened by name')

    created, info, seq, status, saved = fc([
        _command('file.newProjectFromTemplate', template=str(template), name='Created from template'),
        _call('project_inspect'), _call('sequence_inspect'), _command('media.status'),
        _command('file.saveAs', path=str(project)),
    ])
    _require(created['items'] == 2 and info['name'] == 'Created from template' and info['path'] is None
             and project.is_file() and Path(saved['path']).resolve() == project,
             'Template did not create a new, independently saved project')

    def check_sequence(state):
        _require(state['name'] == 'Template sequence' and state['durationFrames'] == 30
                 and [t['name'] for t in state['video']] == ['Video 1', 'Video 2']
                 and [t['name'] for t in state['audio']] == ['Audio 1']
                 and [(c['startFrame'], c['endFrame']) for c in state['video'][0]['items']] == [(0, 30)]
                 and not state['video'][1]['items'] and not state['audio'][0]['items']
                 and [(m['name'], m['comment'], m['start']) for m in state['markers']] == [
                     ('Cut note', 'Retained', 5 * (TICKS_PER_SEC // 30))],
                 'Sequence, tracks, clip or marker changed')

    def check_online(rows):
        _require(len(rows) == 1 and rows[0]['status'] == 'online'
                 and Path(rows[0]['path']).resolve() == media, 'Media reference was not preserved')

    check_sequence(seq)
    check_online(status)
    reopened, reopened_seq, reopened_media = fc([
        _call('project_inspect'), _call('sequence_inspect'), _command('media.status'),
    ], project)
    _require(reopened['name'] == project.stem and Path(reopened['path']).resolve() == project,
             'Saved project did not reopen under its own name and path')
    check_sequence(reopened_seq)
    check_online(reopened_media)

    hidden = work / 'plate.hidden.png'
    media.rename(hidden)
    try:
        missing, = fc([_command('media.findMissing')], project)
        _require(len(missing['missing']) == 1, 'Project did not report the removed original as missing')
    finally:
        hidden.rename(media)
    _require([sha256(p) for p in (source, template, media)] == [source_hash, template_hash, media_hash],
             'Template creation or reopening modified an input')
    return {'status': 'passed', 'native_commands': ['file.saveAsTemplate', 'file.templates',
            'file.newProjectFromTemplate'], 'work_dir': str(work), 'source': str(source),
            'template': str(template), 'template_sha256': template_hash, 'project': str(project),
            'template_list': built[7], 'template_name': template_name,
            'name_lookup': 'unregistered name treated as a missing path',
            'sequence': 'Template sequence', 'video_tracks': 2, 'audio_tracks': 1,
            'marker': 'Cut note', 'created_name': info['name'], 'reopened_name': reopened['name'], 'media': str(media),
            'media_behavior': 'Original path retained; removing the original makes the reopened project report missing media.'}
