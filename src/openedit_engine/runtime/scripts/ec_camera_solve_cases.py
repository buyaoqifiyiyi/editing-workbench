"""Check a 3D camera solve against four planes with known screen motion."""
import ast
import json
import math
import subprocess

import numpy as np
from PIL import Image

from effectcraft_native_cases import _command, _require, _tool
import runtime_core as core


def _plate(path):
    rng = np.random.default_rng(759)
    textures = []
    for w, h in [(640, 240), (120, 82), (110, 95), (65, 40)]:
        noise = rng.integers(20, 235, (h // 3, w // 3), dtype=np.uint8)
        textures.append(Image.fromarray(noise).resize((w, h), Image.Resampling.BILINEAR).convert('RGB'))
    planes = [(115, 7, 2), (242, 78, 3), (53, 123, 1.5)]
    frames = []
    for i in range(36):
        frame = textures[0].crop((i, 0, 320 + i, 180))
        for image, (x, y, speed) in zip(textures[1:], planes):
            frame.paste(image, (round(x - speed * i), y + round(i * speed * .1)))
        frames.append(frame.tobytes())
    subprocess.run([core.tool('ffmpeg'), '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                    '-s', '320x180', '-r', '24', '-i', '-', '-c:v', 'libx264', '-crf', '10',
                    '-pix_fmt', 'yuv420p', str(path)], input=b''.join(frames), check=True)
    return [(x, y, image.width, image.height, speed) for image, (x, y, speed) in zip(textures[1:], planes)]


def verify(run, root):
    plate, solved, placed = root / 'parallax.mp4', root / 'solved.ecproj', root / 'placed.ecproj'
    planes = _plate(plate)
    _, tracked, _ = run('effectcraft', [
        _command('file.import', paths=[str(plate)], newComp=True),
        _command('track.camera', shotType='specify', aov=55, solveMethod='typical', wait=True),
        _tool('save_project', path=str(solved))])
    target = {'layer': tracked['layer'], 'effect': tracked['effect']}
    def cam(name, **params):
        return _command('camera.' + name, **target, **params)

    status, first, later = run('effectcraft', [cam('solveStatus'), cam('points', time=0), cam('points', time=.5)], solved)
    _require(status['solved'] and status['solvedFrames'] == 36 and status['averageError'] < 1,
             '3D solve lost frames or exceeds one pixel reprojection error')
    matches = {point['id']: point['comp'] for point in later['points']}
    shifts = [[] for _ in range(len(planes) + 1)]
    for point in first['points']:
        if point['id'] in matches:
            x, y = point['comp']
            group = next((i for i, (left, top, w, h, _) in enumerate(planes, 1)
                          if left + 4 < x < left + w - 4 and top + 4 < y < top + h - 4), 0)
            shifts[group].append(matches[point['id']][0] - x)
    medians = []
    for samples, speed in zip(shifts, [1] + [plane[-1] for plane in planes]):
        _require(len(samples) >= 5, 'Insufficient shared solve points on a depth plane')
        median = float(np.median(samples))
        _require(abs(median + 12 * speed) < 1, f'Camera solve gave a wrong screen displacement: {median}')
        medians.append(median)
    selected = [min(first['points'], key=lambda p: math.dist(p['comp'], xy))['id']
                for xy in [(25, 15), (90, 85), (160, 160)]]
    export = root / 'tracked.py'
    picked, plane, camera, null, script, _ = run('effectcraft', [
        _command('camera.selectPoints', points=selected), cam('setGroundPlane', points=selected), cam('create'),
        cam('createFromSolve', kind='null', points=selected), cam('exportBlender', path=str(export), startFrame=5),
        _tool('save_project', path=str(placed))], solved)
    state, position, subject, removed, rerun, after = run('effectcraft', [
        cam('solveStatus'), _tool('get_property', layer=camera['camera'], path='transform/position'),
        _tool('get_layer', layer=null['layers'][0]), cam('deletePoints', points=selected[:1], wait=True),
        cam('analyze', wait=True), cam('solveStatus')], placed)
    _require(set(picked['selected']) == set(selected) and state['groundPlane'] and abs(math.hypot(*plane['normal']) - 1) < .001
             and state['cameraLayer'] == camera['camera'] == null['camera'] and subject['type'] == 'Null'
             and len(position['keys']) == 36 and removed['deleted'] == selected[:1] and after['deleted'] == 1
             and not rerun['running'] and after['solved'] and after['solvedFrames'] == 36,
             'Ground plane, camera animation, null or deleted point did not match the solve')
    tree = ast.parse(export.read_text(encoding='utf8'))
    blob = next(n.value.args[0] for n in tree.body if isinstance(n, ast.Assign)
                and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'DATA')
    data = json.loads(ast.literal_eval(blob))
    _require(script['frames'] == 36 and len(data['points']) == status['points']
             and [f['frame'] for f in data['frames']] == list(range(5, 41))
             and data['frames'][0]['location'] != data['frames'][-1]['location'], 'Invalid Blender camera script payload')
    return dict(project=str(placed), blender_script=str(export), frames=status['solvedFrames'],
                points=status['points'], error_px=status['averageError'], displacement_px=medians)
