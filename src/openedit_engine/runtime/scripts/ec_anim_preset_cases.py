"""Exercise EC animation presets through an injected public Craft runner.

Run directly with the installed engine Python and an empty output directory:
    python ec_anim_preset_cases.py OUTPUT_DIR
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from anyio.from_thread import start_blocking_portal
from mcp import Client, StdioServerParameters

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


def _text(run, root):
    preset, source, target = (root / name for name in ('text.ecpreset', 'text-source.ecproj', 'text-target.ecproj'))
    position = {'layer': 'Caption', 'path': 'text/animators/#1/properties/position'}
    _, _, _, _, _, saved_preset, _ = run('effectcraft', [
        _command('comp.new', name='Text Source', width=320, height=180, frameRate=8, duration=3),
        _command('layer.newText', name='Caption', text='Hello', position=[160, 90], size=40, fill='#FFFFFF'),
        _command('layer.addTextAnimator', layer='Caption', properties=['position'], name='Rise'),
        _tool('add_keyframe', **position, keys=[{'time': 0, 'value': [0, 0]}, {'time': 1, 'value': [0, -30]}]),
        _command('prop.select', **position),
        _command('anim.savePreset', path=str(preset), name='Text rise'),
        _tool('save_project', path=str(source)),
    ])
    _require(saved_preset['textAnimators'] == 1 and saved_preset['properties'] == 0 and preset.is_file(),
             'Selected text property did not save its animator')
    original = sha256(source)
    source_state, = run('effectcraft', [_tool('get_property', **position, time=.5)], source)
    _require([(k['time'], k['value'][:2]) for k in source_state['keys']] ==
             [(0, [0, 0]), (1, [0, -30])] and source_state['value'][:2] == [0, -15],
             'Reopened text source differs')
    _, _, cti, applied, _ = run('effectcraft', [
        _command('comp.new', name='Text Target', width=320, height=180, frameRate=8, duration=3),
        _command('layer.newText', name='Caption', text='Hello', position=[160, 90], size=40, fill='#FFFFFF'),
        _command('time.set', time=1),
        _command('anim.applyPreset', path=str(preset), layers=['Caption']),
        _tool('save_project', path=str(target)),
    ], source)
    state, before, after = run('effectcraft', [_tool('get_property', **position, time=1.5),
        _tool('render_frame', time=1, transparent=True), _tool('render_frame', time=2, transparent=True)], target)
    _require(cti['time'] == 1 and applied['applied'] == 1 and not applied['skipped']
             and [(k['time'], k['value'][:2]) for k in state['keys']] == [(1, [0, 0]), (2, [0, -30])]
             and state['value'][:2] == [0, -15], 'Reopened text target differs')
    before_box, after_box = (_rgba(frame).getchannel('A').getbbox() for frame in (before, after))
    _require(before_box and after_box and after_box == (before_box[0], before_box[1] - 30,
             before_box[2], before_box[3] - 30), 'Rendered text did not move up by 30 pixels')
    _rgba(after).save(root / 'text-rise.png')
    _require(sha256(source) == original, 'Text source changed')
    return {'source_sha256': original, 'preset': str(preset), 'target_project': str(target),
            'target_keys': [1, 2], 'midpoint_position': state['value'],
            'rendered_bounds': [before_box, after_box], 'preview': str(root / 'text-rise.png')}


def _effect(run, root):
    preset, source, target = (root / name for name in ('blur.ecpreset', 'blur-source.ecproj', 'blur-target.ecproj'))
    blur = {'layer': 'Badge', 'path': 'effects/#1/blurriness'}
    _, _, _, _, _, saved_preset, _ = run('effectcraft', [
        _command('comp.new', name='Blur Source', width=160, height=96, frameRate=8, duration=3),
        _command('layer.newShape', name='Badge', kind='rect', size=[32, 32], position=[80, 48]),
        _tool('add_effect', layer='Badge', effect='ec.blur.gaussian'),
        _tool('add_keyframe', **blur, keys=[{'time': 0, 'value': 0}, {'time': 1, 'value': 12}]),
        _command('prop.select', **blur),
        _command('anim.savePreset', path=str(preset), name='Blur test'),
        _tool('save_project', path=str(source)),
    ])
    _require(saved_preset['properties'] == 1 and saved_preset['effects'] == 0 and preset.is_file(),
             'Selected effect parameter was not saved as a property')
    original = sha256(source)
    source_state, = run('effectcraft', [_tool('get_property', **blur, time=.5)], source)
    _require([(k['time'], k['value']) for k in source_state['keys']] == [(0, 0), (1, 12)]
             and source_state['value'] == 6, 'Reopened source blur differs')
    try:
        run('effectcraft', [
            _command('comp.new', name='No Effect', width=160, height=96, frameRate=8, duration=3),
            _command('layer.newShape', name='Badge', kind='rect', size=[32, 32], position=[80, 48]),
            _command('anim.applyPreset', path=str(preset), layers=['Badge']),
        ], source)
    except Exception as exc:
        _require('nothing in this preset fits the selected layer' in str(exc),
                 f'Unexpected failure applying to a layer without the effect: {exc}')
    else:
        raise AssertionError('Effect parameter preset unexpectedly applied without a matching effect')
    _, _, _, cti, applied, _ = run('effectcraft', [
        _command('comp.new', name='Blur Target', width=160, height=96, frameRate=8, duration=3),
        _command('layer.newShape', name='Badge', kind='rect', size=[32, 32], position=[80, 48]),
        _tool('add_effect', layer='Badge', effect='ec.blur.gaussian'),
        _command('time.set', time=1),
        _command('anim.applyPreset', path=str(preset), layers=['Badge']),
        _tool('save_project', path=str(target)),
    ], source)
    state, sharp, blurred = run('effectcraft', [_tool('get_property', **blur, time=1.5),
        _tool('render_frame', time=1, transparent=True), _tool('render_frame', time=2, transparent=True)], target)
    _require(cti['time'] == 1 and applied['applied'] == 1 and not applied['skipped']
             and [(k['time'], k['value']) for k in state['keys']] == [(1, 0), (2, 12)]
             and state['value'] == 6, 'Reopened target blur differs')
    _require(_rgba(sharp).tobytes() != _rgba(blurred).tobytes(), 'Animated blur did not change the rendered frame')
    _rgba(blurred).save(root / 'blurred.png')
    _require(sha256(source) == original, 'Effect source changed')
    return {'source_sha256': original, 'preset': str(preset), 'target_project': str(target),
            'target_keys': [1, 2], 'midpoint_blurriness': state['value'],
            'preview': str(root / 'blurred.png'),
            'missing_effect_rejected': True,
            'constraint': 'Selected effect parameter is saved as a property; the target must contain a matching effect.'}


def verify(run, root):
    root.mkdir()
    preset = root / 'opacity.ecpreset'
    source = root / 'source.ecproj'
    target = root / 'target.ecproj'
    prop = {'layer': 'Badge', 'path': 'transform/opacity'}
    _, _, _, selected, saved_preset, _ = run('effectcraft', [
        _command('comp.new', name='Source', width=160, height=96, frameRate=8, duration=3),
        _command('layer.newShape', name='Badge', kind='rect', size=[16, 16], position=[80, 48]),
        _tool('add_keyframe', **prop, keys=[{'time': 0, 'value': 0}, {'time': 1, 'value': 100}]),
        _command('keys.select', keys=[dict(prop, time=0), dict(prop, time=1)], selectProperties=True),
        _command('anim.savePreset', path=str(preset), name='Opacity test'),
        _tool('save_project', path=str(source)),
    ])
    _require(selected == 2 and saved_preset['properties'] == 1 and saved_preset['effects'] == 0
             and preset.is_file(), 'Selected opacity property was not saved')
    original = sha256(source)
    source_state, = run('effectcraft', [_tool('get_property', **prop, time=.5)], source)
    _require([(k['time'], k['value']) for k in source_state['keys']] == [(0, 0), (1, 100)]
             and source_state['value'] == 50, 'Reopened source animation differs')
    _, _, cti, applied, _ = run('effectcraft', [
        _command('comp.new', name='Target', width=160, height=96, frameRate=8, duration=3),
        _command('layer.newShape', name='Badge', kind='rect', size=[16, 16], position=[80, 48]),
        _command('time.set', time=1),
        _command('anim.applyPreset', path=str(preset), layers=['Badge']),
        _tool('save_project', path=str(target)),
    ], source)
    state, frame = run('effectcraft', [_tool('get_property', **prop, time=1.5),
        _tool('render_frame', time=1.5, transparent=True)], target)
    _require(cti['time'] == 1 and applied['applied'] == 1 and not applied['skipped']
             and [(k['time'], k['value']) for k in state['keys']] == [(1, 0), (2, 100)]
             and state['value'] == 50, 'Reopened target animation differs at the shifted CTI')
    image = _rgba(frame)
    alpha = image.getchannel('A').getextrema()
    _require(alpha == (0, 128), 'Rendered midpoint does not match the applied opacity')
    image.save(root / 'midpoint.png')
    _require(sha256(source) == original, 'Source project changed')
    effect = _effect(run, root)
    text = _text(run, root)
    return {'status': 'passed', 'effect': effect, 'text': text, 'source_sha256': original, 'source_project': str(source),
            'target_project': str(target), 'preset': str(preset), 'source_keys': [0, 1],
            'target_keys': [1, 2], 'target_midpoint_opacity': state['value'],
            'midpoint_alpha': alpha, 'preview': str(root / 'midpoint.png'),
            'native_commands': ['anim.savePreset', 'anim.applyPreset']}


def main():
    root = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix='ec-preset-mcp-') as tmp, start_blocking_portal() as portal:
        env = dict(os.environ, TMP=tmp, TEMP=tmp, TMPDIR=tmp)
        server = StdioServerParameters(command=sys.executable, env=env, args=[
            '-m', 'openedit_engine.mcp_server', '--no-release-check', '--state-dir', tmp])
        with portal.wrap_async_context_manager(Client(server)) as client:
            def call(tool, params):
                reply = portal.call(client.call_tool, tool, params)
                if reply.is_error or not isinstance(reply.structured_content, dict):
                    raise RuntimeError(f'{tool}: {reply.content}')
                return reply.structured_content

            def run(backend, calls, project=None):
                with tempfile.TemporaryDirectory(dir=tmp) as exchange:
                    output = Path(exchange) / 'response.json'
                    params = {'backend': backend, 'calls': calls, 'out': str(output)}
                    if project is not None:
                        params['project'] = str(project)
                    status = call('start_job', {'operation': 'craft-tools', 'params': params, 'timeout_seconds': 120})
                    if not status.get('job_id'):
                        raise RuntimeError(f'craft-tools rejected: {status}')
                    while status.get('finished') is None:
                        time.sleep(.1)
                        status = call('job_status', {'job_id': status['job_id']})
                    if status['state'] != 'succeeded':
                        raise RuntimeError(status.get('stderr_tail') or status.get('stdout_tail') or str(status))
                    return json.loads(output.read_text(encoding='utf-8'))['results']

            print(json.dumps(verify(run, root), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
