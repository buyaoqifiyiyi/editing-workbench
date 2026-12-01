"""Verify scene detection creates reusable native edits in both backends."""
from io import BytesIO

from PIL import Image

from craft_rpc import extract_png_bytes
from ec_layer_timing_cases import make_color_steps
from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command as ec_cmd, _tool
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command as fc_cmd, _require


def verify_filmcraft(run, root):
    root.mkdir()
    media, base, edited = (root / name for name in ('shots.mp4', 'before.fcproj', 'detected.fcproj'))
    make_color_steps(media)
    media_hash = sha256(media)

    _, imported, placed, _ = run('filmcraft', [
        fc_cmd('file.newSequence', name='Scene detection', width=160, height=96, fps=24, video=1, audio=1),
        _call('media_import', paths=[str(media)]),
        {**fc_cmd('timeline.place', item=None, track='V1', frame=12),
         'bindings': [{'from': [2, 'items', 0], 'to': ['params', 'item']}]},
        fc_cmd('file.saveAs', path=str(base)),
    ])
    before = sha256(base)
    result, _ = run('filmcraft', [
        fc_cmd('clip.sceneEditDetection', clips=placed['clips'], sensitivity=70, minShotFrames=4,
               createSubclips=True, generateMarkers=True, wait=True),
        fc_cmd('file.saveAs', path=str(edited)),
    ], base)
    detection, = result['clips']
    tick = TICKS_PER_SEC // 24
    cuts = [12, 24, 36]
    _require(result['frames'] == 48 and detection['mediaCuts'] == [f * tick for f in cuts]
             and detection['cuts'] == [(12 + f) * tick for f in cuts],
             'Scene detection did not distinguish source cuts from timeline cuts')

    sequence, project, _, source, *renders = run('filmcraft', [
        _call('sequence_inspect'), _call('project_inspect'),
        fc_cmd('source.open', item=imported['items'][0], focus=False), fc_cmd('source.inspect'),
        *[_call('render_frame', seconds=frame / 24, max_side=160) for frame in (18, 30, 42, 54)],
    ], edited)
    clips = sequence['video'][0]['items']
    _require([(item['startFrame'], item['endFrame']) for item in clips]
             == [(12, 24), (24, 36), (36, 48), (48, 60)]
             and [marker['start'] for marker in source['markers']] == detection['mediaCuts'],
             'Saved scene clips or source markers did not survive reopening')
    bin_row, = (item for item in project['root']['children'] if item['name'] == 'shots.mp4 Scenes')
    _require([(item['type'], item['duration']) for item in bin_row['children']] == [('Subclip', 12 * tick)] * 4,
             'Scene subclips were not preserved as reusable source ranges')
    colors = []
    for index, reply in enumerate(renders):
        data = extract_png_bytes(reply)
        _require(data is not None, 'Native scene render did not return a PNG')
        (root / f'shot-{index}.png').write_bytes(data)
        with Image.open(BytesIO(data)) as png:
            colors.append(png.convert('RGB').getpixel((80, 48)))
    signatures = [tuple(channel > 180 for channel in pixel) for pixel in colors]
    _require(signatures == [(True, False, False), (False, True, False), (False, False, True), (True, True, False)]
             and sha256(media) == media_hash and sha256(base) == before,
             'Scene detection changed source content or the rendered shot order')
    return {'status': 'passed', 'source_cut_frames': cuts, 'timeline_cut_frames': [12 + f for f in cuts],
            'subclips': len(bin_row['children']), 'colors': colors, 'source_sha256': media_hash}


def verify_effectcraft(run, root):
    root.mkdir()
    media, base = root / 'shots.mp4', root / 'before.ecproj'
    make_color_steps(media)
    media_hash = sha256(media)
    render = [_tool('render_frame', time=frame / 24, transparent=True) for frame in (6, 18, 30, 42)]
    _, _, *original = run('effectcraft', [
        ec_cmd('file.import', paths=[str(media)], newComp=True), _tool('save_project', path=str(base)), *render,
    ])
    images = [_rgba(reply) for reply in original]
    before = sha256(base)
    expected_cuts = [.5, 1, 1.5]
    modes = {}
    for mode in ('markers', 'split', 'splitPrecompose'):
        saved = root / f'{mode}.ecproj'
        detected, _ = run('effectcraft', [
            ec_cmd('layer.sceneEditDetection', layer='shots.mp4', mode=mode, threshold=.1, wait=True),
            _tool('save_project', path=str(saved)),
        ], base)
        composition, project, *reopened = run('effectcraft', [_tool('get_comp'), _tool('get_project'), *render], saved)
        layers = composition['layers']
        _require(detected['cuts'] == expected_cuts and {row['id'] for row in layers} == set(detected['layers'])
                 and all(_rgba(reply).tobytes() == image.tobytes() for reply, image in zip(reopened, images, strict=True)),
                 f'{mode}: reopened scene detection lost cuts or changed rendered shots')
        spans = sorted((row['in'], row['out']) for row in layers)
        if mode == 'markers':
            markers, = run('effectcraft', [ec_cmd('markers.list', layer=layers[0]['id'])], saved)
            _require(spans == [(0, 2)] and [marker['time'] for marker in markers] == expected_cuts,
                     'Layer markers did not survive reopening')
        else:
            layer_type = 'Composition' if mode == 'splitPrecompose' else 'Footage'
            _require(spans == [(0, .5), (.5, 1), (1, 1.5), (1.5, 2)]
                     and all(row['type'] == layer_type for row in layers),
                     f'{mode}: scenes did not become separate editable layers')
            if mode == 'splitPrecompose':
                children = [row for row in project['items'] if row['type'] == 'Composition' and ' Scene ' in row['name']]
                _require(len(children) == 4 and all(row['duration'] == .5 for row in children),
                         'Scene precompositions were not saved at shot length')
        modes[mode] = {'cuts': detected['cuts'], 'layers': len(layers), 'spans': spans}
        if mode == 'splitPrecompose':
            for index, reply in enumerate(reopened):
                _rgba(reply).save(root / f'shot-{index}.png')
    _require(sha256(media) == media_hash and sha256(base) == before, 'Scene detection changed an input file')
    return {'status': 'passed', 'modes': modes, 'source_sha256': media_hash}
