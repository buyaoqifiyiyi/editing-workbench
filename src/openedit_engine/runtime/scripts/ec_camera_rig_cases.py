"""EffectCraft 0.26.0 camera rig live regression through the public stdio MCP.

Covers the previously uncovered camera binding commands against a throwaway project:
``layer.cameraSettings`` (setter), ``camera.setFocusToLayer``, ``camera.linkFocusToLayer``,
``camera.linkFocusToPoi``, ``camera.orbitNull`` and ``camera.stereoRig``. Focus links are
verified by their generated expressions and by the evaluated focus distance following a
moved 3D target / point of interest; the orbit null by camera parenting; the stereo rig by
left/right eye pixel separation and a ProRes 4444 RGBA (``yuva444p12le``) transparent export
that is strictly decoded. A separate parallax clip exercises 3D solve and Blender script export.
"""
from pathlib import Path
import json
import math
import tempfile

from PIL import Image

import runtime_core as core
from craft_rpc import extract_png_bytes
from file_hash import sha256
from effectcraft_native_cases import _command, _require, _tool


COMP, WIDTH, HEIGHT, FPS = 'Rig', 320, 180, 24


def _png(reply, path):
    payload = extract_png_bytes(reply)
    _require(payload is not None, 'render_frame returned no inline PNG')
    Path(path).write_bytes(payload)
    return path


def _diff(a, b):
    left = Image.open(a).convert('RGBA').tobytes()
    right = Image.open(b).convert('RGBA').tobytes()
    _require(len(left) == len(right), 'Render sizes differ')
    return sum(left[i:i+4] != right[i:i+4] for i in range(0, len(left), 4))


def _streams(path):
    out = core.run([core.tool('ffprobe'), '-v', 'error', '-select_streams', 'v:0', '-count_frames',
                    '-show_entries', 'stream=codec_name,profile,pix_fmt,width,height,nb_read_frames',
                    '-of', 'json', str(path)])
    return json.loads(out.stdout)['streams']


def _render(comp_step, field):
    return {**_tool('render_frame', comp=None, time=0, transparent=True, max_side=0),
            'bindings': [{'from': [comp_step, field], 'to': ['comp']}]}


def verify(run, root):
    """Run via run(backend, calls, project=None); return per-command evidence and checks."""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=root, prefix='ec-camera-rig-'))
    project = work / 'camera-rig.ecproj'
    mov = work / 'stereo.mov'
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

    focus = _tool('get_property', layer='Cam', path='cameraOptions/focusDistance', time=0)
    rig = job([
        _tool('open_project', new=True),
        _command('comp.new', name=COMP, width=WIDTH, height=HEIGHT, frameRate=FPS, duration=2),
        _command('layer.newSolid', name='Target', color='#3366ff'),
        _command('layer.setSwitch', layers=['Target'], switch='3d', value=True),
        _tool('set_property', layer='Target', path='transform/position', value=[160, 90, 150]),
        _command('layer.newCamera', name='Cam', position=[160, 90, -300], poi=[160, 90, 0],
                 dof=True, focusDistance=300, aperture=5, fStop=2.8),
        _command('layer.cameraSettings', layer='Cam', zoom=600, focusDistance=390),
        _tool('get_property', layer='Cam', path='cameraOptions/zoom', time=0),
        _tool('get_property', layer='Cam', path='cameraOptions/focusDistance', time=0),
        _command('camera.setFocusToLayer', camera='Cam', layer='Target'),
        focus,
        _command('camera.linkFocusToLayer', camera='Cam', layer='Target'),
        focus,
        _tool('set_property', layer='Target', path='transform/position', value=[160, 90, 600]),
        focus,
        _command('camera.linkFocusToPoi', camera='Cam'),
        focus,
        _tool('set_property', layer='Cam', path='transform/poi', value=[160, 90, 200]),
        focus,
        _command('camera.orbitNull', layer='Cam'),
        _tool('get_layer', layer='Cam', flat=True),
        _command('camera.stereoRig', configuration='stereoPair', sceneDepth=8, convergence=True),
        _render(22, 'leftComp'),
        _render(22, 'rightComp'),
        _render(22, 'stereoComp'),
        {**_command('renderQueue.add', comp=None, format='prores', output=str(mov), timeSpan='custom',
                    start=0, end=0.25, proresProfile='4444', audio='off', channels='rgba'),
         'bindings': [{'from': [22, 'stereoComp'], 'to': ['params', 'comp']}]},
        _command('renderQueue.render', wait=True),
        _tool('save_project', path=str(project)),
    ])
    stereo = rig[21]
    left = _png(rig[22], work / 'stereo-left.png')
    right = _png(rig[23], work / 'stereo-right.png')
    anaglyph = _png(rig[24], work / 'stereo-anaglyph.png')

    def camera_settings():
        _require(rig[7]['value'] == 600 and rig[8]['value'] == 390,
                 f'cameraSettings setter not read back: zoom={rig[7]["value"]} focus={rig[8]["value"]}')
        return {'zoom': rig[7]['value'], 'focus_distance': rig[8]['value'], 'setter_returns': rig[6]}

    def set_focus():
        returned = rig[9]['focusDistance']
        _require(math.isclose(returned, 450, abs_tol=1e-6)
                 and math.isclose(rig[10]['value'], returned, abs_tol=1e-6) and rig[10]['expression'] is None,
                 f'setFocusToLayer did not set a static focus distance: {rig[9]} / {rig[10]}')
        return {'focus_distance': returned, 'static_value': rig[10]['value']}

    def link_focus_layer():
        expr = rig[11]['expression']
        before, after = rig[12]['evaluated'], rig[14]['evaluated']
        _require('Target' in expr and after > before + 100,
                 f'linkFocusToLayer expression did not follow the 3D target: {before} -> {after}')
        return {'expression': expr, 'evaluated_before': before, 'evaluated_after': after}

    def link_focus_poi():
        expr = rig[15]['expression']
        before, after = rig[16]['evaluated'], rig[18]['evaluated']
        _require('pointOfInterest' in expr and after > before + 50,
                 f'linkFocusToPoi expression did not follow the poi: {before} -> {after}')
        return {'expression': expr, 'evaluated_before': before, 'evaluated_after': after}

    def orbit_null():
        null_id = rig[19]['null']
        parent = rig[20]['parent']
        _require(parent == null_id,
                 f'orbitNull did not parent the camera to its null: {rig[19]} parent={parent}')
        return {'null': null_id, 'camera_parent': parent, 'null_position': rig[19]['position']}

    def stereo_rig():
        separation = _diff(left, right)
        _require({'leftComp', 'rightComp', 'stereoComp', 'controls'} <= set(stereo) and separation > 0,
                 f'Stereo rig did not separate the eyes: {stereo} diff={separation}')
        return {'rig': stereo, 'left_right_pixel_diff': separation,
                'left_png': str(left), 'right_png': str(right), 'anaglyph_png': str(anaglyph)}

    def prores_transparent():
        added, rendered = rig[25], rig[26]
        _require(added['frames'] == 6 and added['output']['prores_profile'] == 'P4444'
                 and added['output']['channels'] == 'Rgba' and rendered['failed'] == 0,
                 f'ProRes 4444 RGBA queue item differs: {added} / {rendered}')
        core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
                  '-i', str(mov), '-map', '0:v:0', '-f', 'null', '-'])
        stream = _streams(mov)[0]
        _require(stream['codec_name'] == 'prores' and stream['profile'] == '4444'
                 and stream['pix_fmt'] == 'yuva444p12le' and stream['nb_read_frames'] == '6',
                 f'Transparent export is not ProRes 4444 RGBA: {stream}')
        first = work / 'stereo-first.png'
        core.run([core.tool('ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
                  '-i', str(mov), '-frames:v', '1', str(first)])
        return {'mov': str(mov), 'sha256': sha256(mov), 'strict_decode': 'passed', 'stream': stream,
                'first_frame_png': str(first)}

    def save_reopen():
        reopened_focus, reopened_cam, reopened_anaglyph = job([
            focus, _tool('get_layer', layer='Cam', flat=True),
            _tool('render_frame', comp=stereo['stereoComp'], time=0, transparent=True, max_side=0),
        ], project)
        again = _png(reopened_anaglyph, work / 'stereo-reopen.png')
        _require(reopened_focus['expression'] and reopened_cam['parent'] == rig[19]['null']
                 and _diff(anaglyph, again) == 0,
                 'Reopened project lost the focus expression, orbit parent or stereo pixels')
        return {'project': str(project), 'focus_expression_persisted': bool(reopened_focus['expression']),
                'camera_parent': reopened_cam['parent'], 'reopen_pixel_diff': _diff(anaglyph, again)}

    check('layer.cameraSettings', camera_settings)
    check('camera.setFocusToLayer', set_focus)
    check('camera.linkFocusToLayer', link_focus_layer)
    check('camera.linkFocusToPoi', link_focus_poi)
    check('camera.orbitNull', orbit_null)
    check('camera.stereoRig', stereo_rig)
    check('prores4444_transparent', prores_transparent, 'camera.stereoRig')
    check('save_reopen', save_reopen, 'camera.orbitNull', 'camera.stereoRig')

    import ec_camera_solve_cases
    check('3d_camera_solve', lambda: ec_camera_solve_cases.verify(run, work))
    passed = all(row['status'] == 'passed' for row in checks.values())
    return {'status': 'passed' if passed else 'failed', 'backend': 'effectcraft',
            'work_dir': str(work), 'project': str(project),
            'checks': checks}
