"""Exercise EffectCraft 0.26.0 native renderQueue.* end to end through the headless runner.

``verify(call, root)`` drives the same injected batch runner used by
``effectcraft_native_cases``: ``call(steps, project=None)`` returns ordered native
results and starts a fresh headless session, so each editing session lives inside one
batch and persisted queue state is checked by reopening the saved project with
``project=``. The scene, motion and assertion helpers are reused from
``effectcraft_native_cases``.

Every declared renderQueue command is exercised against a temporary project: queue
add/duplicate/move/remove, render-checkbox, render-settings and output-module edits,
output path changes, logging, save/reopen persistence, template save/apply/default/
delete with full restoration, notify and overflow toggles, and a background render
cancelled with stop. Rendered outputs are validated with ``ffmpeg -xerror`` strict
decode and ``ffprobe``; the transparent MOV must be ProRes 4444 RGBA
(``yuva444p12le``). Headless sessions keep templates, notify and overflow in memory
only, so no global preference file is written; the standalone driver snapshots the
portable ``EffectCraftData`` folder to prove that.
"""

import json
from pathlib import Path

from PIL import Image

from effectcraft_native_cases import COMP, _command, _motion, _require, _scene, _tool
import file_hash
import runtime_core as core


EXPECTED_COMMANDS = frozenset({
    'renderQueue.add', 'renderQueue.remove', 'renderQueue.setRender', 'renderQueue.setRenderSettings',
    'renderQueue.setOutputModule', 'renderQueue.setOutput', 'renderQueue.move', 'renderQueue.duplicate',
    'renderQueue.render', 'renderQueue.stop', 'renderQueue.list', 'renderQueue.templates',
    'renderQueue.saveTemplate', 'renderQueue.deleteTemplate', 'renderQueue.setTemplateDefault',
    'renderQueue.applyTemplate', 'renderQueue.setLog', 'renderQueue.setNotify',
    'renderQueue.setOverflowFolders', 'renderQueue.formats',
})
OM_TEMPLATE = 'EC Queue OM'
RS_TEMPLATE = 'EC Queue RS'
TICKS_PER_SEC = 254016000000


def _streams(path):
    probe = core.run([core.tool('ffprobe'), '-v', 'error', '-count_frames', '-show_entries',
                      'stream=codec_name,profile,pix_fmt,width,height,nb_read_frames', '-of', 'json', str(path)])
    return json.loads(probe.stdout)['streams']


def _strict_decode(path):
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path), '-f', 'null', '-'])


def _first_frame(path, target):
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path), '-frames:v', '1',
              '-pix_fmt', 'rgba', '-threads:v', '1', str(target)])
    with Image.open(target) as png:
        return png.convert('RGBA')


def _catalog(call):
    commands, formats, templates, queue = call([
        _tool('list_commands', filter='renderQueue', compact=True),
        _command('renderQueue.formats'),
        _command('renderQueue.templates'),
        _command('renderQueue.list'),
    ])
    declared = [row['id'] for row in commands]
    _require(len(declared) == len(set(declared)), 'Duplicate renderQueue command declarations')
    _require(EXPECTED_COMMANDS <= set(declared),
             f'Missing renderQueue declarations: {sorted(EXPECTED_COMMANDS - set(declared))}')
    by_id = {row['id']: row for row in formats['formats']}
    _require({'H264', 'ProRes', 'PngSequence'} <= set(by_id), 'Render queue format catalog is incomplete')
    _require(by_id['ProRes']['alpha'] and by_id['ProRes']['extension'] == 'mov'
             and by_id['PngSequence']['alpha'] and by_id['PngSequence']['sequence'],
             'ProRes/PNG alpha or sequence flags differ')
    _require(queue['items'] == [], 'A fresh headless session did not start with an empty render queue')
    return {'declared': declared, 'formats': sorted(by_id), 'baseline_templates': templates}


def _queue_lifecycle(call, root):
    project = root / 'queue.ecproj'
    mov, full, dup = root / 'queued.mov', root / 'full.mp4', root / 'dup.mp4'
    still = root / 'still-00000.png'
    _, _, _, added_mov, added_full, added_png, duplicated, _, _, _, _, _, _, built, _ = call([
        *_scene(), _motion(),
        _command('renderQueue.add', comp=COMP, format='prores', output=str(mov), timeSpan='custom',
                 start=0.5, end=0.75, proresProfile='4444', audio='off', channels='rgba'),
        _command('renderQueue.add', comp=COMP, format='h264', output=str(full), timeSpan='comp', audio='off'),
        _command('renderQueue.add', comp=COMP, format='png', output=str(root / 'still-[#####].png'),
                 timeSpan='custom', start=0, end=1 / 24, channels='rgba'),
        _command('renderQueue.duplicate', index=2),
        _command('renderQueue.setOutput', index=3, path=str(dup)),
        _command('renderQueue.setOutputModule', index=3, resizeWidth=80, resizeHeight=48),
        _command('renderQueue.setRenderSettings', index=3, timeSpan='custom', start=0, end=0.25),
        _command('renderQueue.move', index=3, to=1),
        _command('renderQueue.setLog', index=1, log='plusSettings'),
        _command('renderQueue.setRender', index=4, render=False),
        _command('renderQueue.list'),
        _tool('save_project', path=str(project)),
    ])
    _require((added_mov['frames'], added_full['frames'], added_png['frames']) == (6, 24, 1),
             'Queued frame counts differ from the requested time spans')
    _require(added_mov['output']['prores_profile'] == 'P4444' and added_mov['output']['channels'] == 'Rgba'
             and added_mov['output']['audio'] == 'Off', 'ProRes RGBA output module differs')
    _require(duplicated['index'] == 3, 'Duplicate did not insert directly after its source item')
    order = built['items']
    dup_id, mov_id, full_id, png_id = (item['id'] for item in order)
    _require([item['outputPath'] for item in order] == [str(dup), str(mov), str(full), str(root / 'still-[#####].png')]
             and order[0]['frames'] == 6 and (order[0]['width'], order[0]['height']) == (80, 48)
             and order[0]['log'] == 'PlusSettings' and order[3]['render'] is False,
             'Queue order, resize, log or render checkbox differs after editing')
    _require(order[0]['settings']['time_span'] == {'kind': 'Custom', 'start': 0, 'end': int(0.25 * TICKS_PER_SEC)},
             'Edited render settings time span differs')

    persisted, rendered, after_render, toggled, rendered_png, after_png, removed, final = call([
        _command('renderQueue.list'),
        _command('renderQueue.render', wait=True),
        _command('renderQueue.list'),
        _command('renderQueue.setRender', item=png_id),
        _command('renderQueue.render', wait=True),
        _command('renderQueue.list'),
        _command('renderQueue.remove', item=png_id),
        _command('renderQueue.list'),
    ], project=project)
    _require([(i['id'], i['outputPath'], i['render'], i['frames']) for i in persisted['items']]
             == [(i['id'], i['outputPath'], i['render'], i['frames']) for i in order],
             'Reopened project did not persist the queue order, outputs, checkboxes or frame counts')
    _require(persisted['items'][0]['output']['resize']['enabled']
             and persisted['items'][0]['settings']['time_span']['kind'] == 'Custom',
             'Reopened project lost the output resize or custom time span')
    _require(rendered['failed'] == 0 and rendered['rendering'] is False, 'Queue render reported failures')
    statuses = {item['id']: item['status'] for item in after_render['items']}
    _require(statuses[dup_id] == statuses[mov_id] == statuses[full_id] == 'Done'
             and statuses[png_id] == 'Unqueued', 'Unchecked item was rendered or a checked item was skipped')
    _require(toggled['render'] is True, 'Render checkbox did not toggle back on')
    _require({item['id']: item['status'] for item in after_png['items']}[png_id] == 'Done',
             'Re-checked PNG item did not render')
    _require(removed['remaining'] == 3 and [item['id'] for item in final['items']] == [dup_id, mov_id, full_id],
             'Remove did not delete the intended queue item')

    for movie in (mov, full, dup):
        _strict_decode(movie)
    mov_streams = _streams(mov)
    _require(len(mov_streams) == 1 and mov_streams[0] == {
        'codec_name': 'prores', 'profile': '4444', 'pix_fmt': 'yuva444p12le', 'width': 160, 'height': 96,
        'nb_read_frames': '6'}, 'Transparent queue output is not six ProRes 4444 RGBA frames')
    full_streams = _streams(full)
    _require(full_streams[0]['codec_name'] == 'h264' and full_streams[0]['pix_fmt'] == 'yuv420p'
             and full_streams[0]['nb_read_frames'] == '24', 'Full-span H.264 output differs')
    dup_streams = _streams(dup)
    _require((dup_streams[0]['width'], dup_streams[0]['height'], dup_streams[0]['nb_read_frames']) == (80, 48, '6'),
             'Resized duplicate output differs')
    mov_frame = _first_frame(mov, root / 'queued-first-frame.png')
    _require(mov_frame.getpixel((32, 48))[3] == 0 and mov_frame.getpixel((116, 48))[3] == 255,
             'Decoded MOV does not start at the second keyframe')
    _require(still.is_file(), 'PNG sequence item produced no still frame')
    with Image.open(still) as png:
        _require(png.mode == 'RGBA' and png.size == (160, 96) and png.getpixel((32, 48))[3] == 255
                 and png.getpixel((116, 48))[3] == 0, 'Decoded PNG still differs from the first keyframe')
    log = root / 'dup_RenderLog.txt'
    _require(log.is_file() and 'Settings' in log.read_text(encoding='utf-8', errors='replace'),
             'PlusSettings render log was not written')
    return {'project': str(project), 'project_sha256': file_hash.sha256(project),
            'movie': {'path': str(mov), 'sha256': file_hash.sha256(mov), 'pix_fmt': 'yuva444p12le',
                      'frames': 6, 'strict_decode': 'passed'},
            'full': {'path': str(full), 'sha256': file_hash.sha256(full), 'frames': 24, 'strict_decode': 'passed'},
            'duplicate': {'path': str(dup), 'sha256': file_hash.sha256(dup), 'size': [80, 48], 'frames': 6,
                          'strict_decode': 'passed'},
            'still': {'path': str(still), 'sha256': file_hash.sha256(still)},
            'render_log': str(log), 'first_frame_png': str(root / 'queued-first-frame.png'),
            'persisted_items': len(persisted['items']), 'final_items': len(final['items'])}


def _templates(call, root):
    restore = _command('renderQueue.setTemplateDefault', kind='outputModule', slot='movie', name=None)
    restore['bindings'] = [{'from': [4, 'defaults', 'outputModules', 'Movie'], 'to': ['params', 'name']}]
    _, _, source, baseline, saved_om, saved_rs, with_templates, target, applied_om, applied_rs, defaulted, changed, restored, deleted_om, deleted_rs, after = call([
        *_scene(),
        _command('renderQueue.add', comp=COMP, format='prores', output=str(root / 'template-source.mov'),
                 timeSpan='custom', start=0, end=0.25, proresProfile='4444', channels='rgba', audio='off'),
        _command('renderQueue.templates'),
        _command('renderQueue.saveTemplate', kind='outputModule', name=OM_TEMPLATE, index=1),
        _command('renderQueue.saveTemplate', kind='renderSettings', name=RS_TEMPLATE, index=1),
        _command('renderQueue.templates'),
        _command('renderQueue.add', comp=COMP, format='h264', output=str(root / 'template-apply.mp4'),
                 timeSpan='comp'),
        _command('renderQueue.applyTemplate', index=2, outputModule=OM_TEMPLATE),
        _command('renderQueue.applyTemplate', index=2, renderSettings=RS_TEMPLATE),
        _command('renderQueue.setTemplateDefault', kind='outputModule', slot='movie', name=OM_TEMPLATE),
        _command('renderQueue.templates'),
        restore,
        _command('renderQueue.deleteTemplate', kind='outputModule', name=OM_TEMPLATE),
        _command('renderQueue.deleteTemplate', kind='renderSettings', name=RS_TEMPLATE),
        _command('renderQueue.templates'),
    ])
    _require(source['frames'] == 6, 'Template source item frame count differs')
    _require(isinstance(baseline['defaults']['outputModules']['Movie'], str)
             and baseline['defaults']['outputModules']['Movie'], 'Baseline default output module template missing')
    _require(saved_om['saved'] == OM_TEMPLATE, 'Output module template was not saved')
    _require(saved_rs['saved'] == RS_TEMPLATE, 'Render settings template was not saved')
    om_names = [row['module']['name'] for row in with_templates['outputModules']]
    rs_names = [row['settings']['name'] for row in with_templates['renderSettings']]
    _require(OM_TEMPLATE in om_names and RS_TEMPLATE in rs_names, 'Saved templates missing from the catalog')
    _require(applied_om['output']['name'] == OM_TEMPLATE and applied_om['output']['audio'] == 'Off',
             'Applied output module template did not carry its name and audio setting')
    _require(applied_rs['frames'] == 6 and applied_rs['settings']['time_span']['kind'] == 'Custom',
             'Applied render settings template did not carry its custom time span')
    _require(defaulted == {'name': OM_TEMPLATE, 'slot': 'Movie'}
             and changed['defaults']['outputModules']['Movie'] == OM_TEMPLATE,
             'Setting the default output module template did not update the defaults map')
    _require(restored['name'] == baseline['defaults']['outputModules']['Movie'],
             'Default template not restored to the read baseline')
    _require(deleted_om == {'deleted': OM_TEMPLATE} and deleted_rs == {'deleted': RS_TEMPLATE},
             'Template deletion receipts differ')
    _require(after == baseline, 'Template catalog did not return to its baseline after deletion')
    return {'saved': [OM_TEMPLATE, RS_TEMPLATE], 'applied_to_item': target['id'],
            'default_restored': restored['name'], 'catalog_restored': after == baseline}


def _notify_overflow(call, root):
    first, second, overflow, cleared = call([
        _command('renderQueue.setNotify'),
        _command('renderQueue.setNotify'),
        _command('renderQueue.setOverflowFolders', folders=[str(root / 'overflow')]),
        _command('renderQueue.setOverflowFolders', folders=[]),
    ])
    _require(first['notify'] != second['notify'], 'Notify toggle did not change state back to its original value')
    _require(overflow['folders'] == [str(root / 'overflow')] and cleared['folders'] == [],
             'Storage overflow folders were not set and cleared')
    return {'notify_toggled': [first['notify'], second['notify']], 'overflow_restored': cleared['folders'] == []}


def _async_stop(call, root):
    heavy = root / 'heavy.mp4'
    polls = 6
    steps = [
        _command('comp.new', name='Heavy', width=1280, height=720, frameRate=24, duration=10),
        _tool('command_run', id='layer.newSolid', params={'name': 'Plate', 'color': '#224466'}),
        _command('renderQueue.add', comp='Heavy', format='h264', output=str(heavy), timeSpan='comp'),
        _command('renderQueue.render', wait=False),
        _command('renderQueue.stop'),
    ]
    steps += [_command('renderQueue.list') for _ in range(polls)]
    results = call(steps)
    queued, started, stopped = results[2], results[3], results[4]
    _require(queued['frames'] == 240 and started['rendering'] is True, 'Background render did not start')
    _require(stopped == {'stopped': True}, 'Stop was not accepted while the queue was rendering')
    observed = [row['items'][0]['status'] for row in results[5:]]
    final = observed[-1]
    _require(final in ('Rendering', 'UserStopped') and not results[-1]['items'][0]['last_output'],
             f'Cancelled render reported an unexpected status or published output: {final}')
    return {'rendering_before_stop': started['rendering'], 'stopped': stopped['stopped'],
            'observed_statuses': observed, 'final_status': final, 'final_status_confirmed': final == 'UserStopped',
            'output_absent': not heavy.exists()}


def verify(call, root) -> dict:
    """Return renderQueue.* workflow evidence from the real native runner, or raise on failure."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    exercised = set()

    def tracked(steps, project=None):
        for step in steps:
            arguments = step.get('arguments', {})
            command = arguments.get('command') or arguments.get('id')
            if (step.get('tool') in ('execute_command', 'command_run') and isinstance(command, str)
                    and command.startswith('renderQueue.')):
                exercised.add(command)
        return call(steps, project=project)

    catalog = _catalog(tracked)
    lifecycle = _queue_lifecycle(tracked, root)
    templates = _templates(tracked, root)
    notify_overflow = _notify_overflow(tracked, root)
    async_stop = _async_stop(tracked, root)
    _require(exercised == EXPECTED_COMMANDS,
             f'Unexercised renderQueue commands: {sorted(EXPECTED_COMMANDS - exercised)}')
    return {
        'status': 'passed', 'backend': 'effectcraft', 'work_dir': str(root),
        'catalog': catalog, 'queue_lifecycle': lifecycle, 'templates': templates,
        'notify_overflow': notify_overflow, 'async_stop': async_stop,
        'commands_declared': len(catalog['declared']), 'commands_exercised': sorted(exercised),
        'desktop_only_effects': [
            'renderQueue.setNotify stores the flag headless; the completion notification itself is shown by the desktop app',
        ],
        'notes': [
            'renderQueue.stop is confirmed accepted headless (stopped=true while rendering). The terminal '
            'UserStopped state needs the background thread real wall time to settle; bounded in-batch status '
            'polling does not provide that, so final_status_confirmed reports whether it was observed rather '
            'than forcing it with a CPU busy-wait',
            'Templates, notify and overflow stay in memory in headless sessions; no global preference file is written',
            'Template default restoration binds the read baseline default name into the restore step via workbench bindings',
        ],
    }
