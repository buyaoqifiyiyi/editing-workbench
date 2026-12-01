"""Verify model and view cameras and cancel an active camera solve through the public MCP."""
import base64
from contextlib import contextmanager
import json
import struct
from time import monotonic, sleep

from craft_session_cases import _text_json, headless_session
from ec_camera_solve_cases import _plate
from effectcraft_native_cases import _require


def _gltf_fixture(path):
    positions = struct.pack('<9f', -.5, -.5, 0, .5, -.5, 0, 0, .5, 0)
    data = {
        'asset': {'version': '2.0'},
        'scene': 0, 'scenes': [{'nodes': [0, 1, 2]}],
        'nodes': [{'name': 'Plate', 'mesh': 0},
                  {'name': 'Reference Perspective', 'camera': 0, 'translation': [0, 0, 3]},
                  {'name': 'Reference Ortho', 'camera': 1, 'translation': [1, 2, 4]}],
        'cameras': [{'name': 'Reference Perspective', 'type': 'perspective', 'perspective':
                         {'aspectRatio': 5 / 3, 'yfov': .6, 'znear': .01, 'zfar': 100}},
                    {'name': 'Reference Ortho', 'type': 'orthographic', 'orthographic':
                         {'xmag': 2, 'ymag': 1.2, 'znear': .01, 'zfar': 100}}],
        'buffers': [{'byteLength': len(positions),
                     'uri': 'data:application/octet-stream;base64,' + base64.b64encode(positions).decode()}],
        'bufferViews': [{'buffer': 0, 'byteLength': len(positions), 'target': 34962}],
        'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3,
                       'type': 'VEC3', 'min': [-.5, -.5, 0], 'max': [.5, .5, 0]}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
    }
    path.write_text(json.dumps(data), encoding='utf-8')


def verify(call, root):
    root.mkdir()

    @contextmanager
    def opened(project=None):
        with headless_session(call, 'effectcraft', project) as invoke:
            def native(tool, **arguments):
                return _text_json(invoke(tool, **arguments))

            def command(name, /, **params):
                return native('execute_command', command=name, params=params)

            yield native, command

    model_asset = root / 'cameras.gltf'
    _gltf_fixture(model_asset)
    project = root / 'model.ecproj'
    with opened() as (native, command):
        comp = command('comp.new', name='Model cameras', width=160, height=96, frameRate=24, duration=1)['comp']
        model = command('layer.newModel', path=str(model_asset), name='Model', position=[80, 48])['layer']
        ids = command('camera.fromModel', comp=comp, layers=[model])['layers']
        native('save_project', path=str(project))
    with opened(project) as (native, command):
        cameras = {layer['id']: layer['name'] for layer in native('get_comp')['layers'] if layer['type'] == 'Camera'}
        _require(set(cameras) == set(ids) and set(cameras.values()) == {'Reference Perspective', 'Reference Ortho'},
                 f'Model camera layers did not survive reopening: {cameras}')
        positions = {name: native('get_property', layer=layer, path='transform/position')['value']
                     for layer, name in cameras.items()}
        _require(all(len(value) == 3 for value in positions.values())
                 and positions['Reference Perspective'] != positions['Reference Ortho'],
                 f'The two model camera placements were lost: {positions}')
        model_state = command('view.get3D')

    view_project = root / 'view.ecproj'
    with opened() as (native, command):
        command('comp.new', name='3D view', width=160, height=96, frameRate=24, duration=1)
        command('view.set3DView', view='custom1')
        command('view.set3DViewCamera', view='custom1', eye=[10, 20, -150], poi=[3, 5, 7], zoom=120)
        view = command('view.get3D')['camera']
        camera = command('camera.fromView')
        _require(camera['from'] == 'custom1', 'Camera was created from the wrong view')
        native('save_project', path=str(view_project))
    with opened(view_project) as (native, command):
        command('view.set3DView', view='activeCamera')
        active = command('view.get3D')
        _require(active['activeCameraLayer']['id'] == camera['layer'] and active['camera'] == view,
                 f'Reopened camera geometry differs from the source view: {active}')

    plate = root / 'motion.mp4'
    _plate(plate)
    with opened() as (native, command):
        command('file.import', paths=[str(plate)], newComp=True)
        tracked = command('track.camera', shotType='specify', aov=55, solveMethod='typical', wait=False)
        addr = {key: tracked[key] for key in ('layer', 'effect')}
        _require(tracked['running'] and command('camera.cancel')['stopped'],
                 'EffectCraft did not start and accept cancellation of the background camera analysis')
        deadline = monotonic() + 8
        while True:
            ending = command('camera.solveStatus', **addr)
            if not ending['running'] or monotonic() >= deadline:
                break
            sleep(.05)
        _require(not ending['running'] and not ending['solved'],
                 f'Cancelled camera analysis did not stop before solving: {ending}')
        rerun = command('camera.analyze', **addr, wait=True)
        solved = command('camera.solveStatus', **addr)
        _require(not rerun['running'] and solved['solved'] and solved['solvedFrames'] == 36,
                 f'Camera analysis could not be rerun after cancellation: {solved}')
    return {'status': 'passed', 'camera_from_model': {'layers': cameras, 'positions': positions, 'view': model_state},
            'camera_from_view': active, 'camera_cancel': {'after_cancellation': ending, 'solved_frames_after_retry': 36}}
