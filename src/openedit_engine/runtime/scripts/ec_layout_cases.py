"""Check composition-space layout against rendered colored bounds and saved EC projects."""
from io import BytesIO
import base64
import json

from PIL import Image, ImageChops

from craft_rpc import extract_png_bytes
from effectcraft_native_cases import _command, _require, _tool
from file_hash import sha256


EDGES = ('left', 'hcenter', 'right', 'top', 'vcenter', 'bottom')
PLATES = [('Red', [32, 20], [20, 12], '#FF0000'), ('Green', [70, 50], [34, 18], '#00FF00'),
          ('Blue', [146, 90], [28, 22], '#0000FF')]


def _image(reply):
    with Image.open(BytesIO(extract_png_bytes(reply))) as png:
        return png.convert('RGBA')


def _boxes(image):
    alpha = image.getchannel('A').point(lambda value: 255 if value > 220 else 0)
    boxes = [ImageChops.multiply(alpha, band).getbbox() for band in image.split()[:3]]
    _require(all(boxes), 'A layout plate is missing from the render')
    return boxes


def _coordinate(box, edge):
    axis = 0 if edge in EDGES[:3] else 1
    lo, hi = box[axis], box[axis + 2]
    if edge in ('left', 'top'):
        return lo
    if edge in ('right', 'bottom'):
        return hi
    return (lo + hi) / 2


def _live(session_call, project, ids, comp, expected):
    def request(tool, /, **params):
        reply = session_call(tool, params)
        _require(not reply.is_error, f'{tool} failed: {reply.content}')
        return reply

    opened = request('craft_session', action='open', backend='effectcraft', project=str(project))
    sid = json.loads(opened.content[0].text)['session_id']

    def native(tool, **params):
        return request('craft_session', action='call', session_id=sid, tool=tool, arguments=params)

    def pixels():
        reply = native('render_frame', time=0, transparent=True)
        png = next(c for c in reply.content if c.type == 'image')
        with Image.open(BytesIO(base64.b64decode(png.data))) as image:
            return _boxes(image.convert('RGBA'))

    try:
        native('execute_command', command='comp.open', params={'comp': comp})
        native('execute_command', command='layer.nudge', params={'x': 3, 'layers': [ids[0]]})
        initial = pixels()
        reply = request('effectcraft_layout', session_id=sid, layers=ids, action='align', edge='left')
        report = reply.structured_content
        _require(report['locked'] == ids[1:2] and set(report['moved']) == {ids[0], ids[2]}
                 and pixels() == expected, 'Live layout did not respect the layer lock')
        native('undo')
        _require(pixels() == initial and initial[0][0] == 25, 'Undo failed to restore the unsaved nudge')
        return {**report, 'undo_restored': True}
    finally:
        request('craft_session', action='close', session_id=sid)


def _sequence(run, ids, root):
    frames = [3, 9, 15, 21, 27]
    full, rg, gb = [255, 0, 0], [255, 255, 0], [0, 255, 255]
    green, blue, blank = [0, 255, 0], [0, 0, 255], [0, 0, 0]
    samples = {}
    for name, command, params, expected in [
            ('stagger', 'quickOffset', {'delta': .5}, [full, rg, gb, blue, blank]),
            ('sequence', 'sequence', {}, [full, full, green, green, blue]),
            ('dissolve', 'sequence', {'overlap': True, 'duration': .25, 'transition': 'crossDissolve'},
             [full, [128, 128, 0], [0, 128, 128], blue, blank])]:
        project = root / (name + '.ecproj')
        run([_command('layer.timing', layers=ids, **{'in': 0, 'out': .5}),
             _command('layer.' + command, layers=ids, **params), _tool('save_project', path=str(project))])
        replies = run([_tool('render_frame', time=t / 24, transparent=True) for t in frames], project)
        actual = []
        for reply in replies:
            picture = _image(reply)
            actual.append([picture.getpixel(tuple(pos))[3] for _, pos, _, _ in PLATES])
        _require(actual == expected, f'{name} changed temporal order or overlap opacity: {actual}')
        samples[name] = {'project': str(project), 'frames': frames, 'alpha': actual}
    return samples


def verify(job, run_native, root, session_call):
    root.mkdir()
    seed, locked = root / 'layout.ecproj', root / 'locked.ecproj'
    render = _tool('render_frame', comp='Layout', time=0, transparent=True)
    def run(steps, project=seed):
        return run_native('effectcraft', steps, project)

    created = run([_command('comp.new', name='Layout', width=200, height=120, duration=2, frameRate=24),
                   *[_command('layer.newShape', name=name, position=pos, size=size, fill=color, kind='rect')
                     for name, pos, size, color in PLATES], _tool('save_project', path=str(seed)), render], None)
    comp = created[0]['comp']
    ids = [r['layer'] for r in created[1:4]]
    source = _image(created[-1])
    source.save(root / 'before.png')
    bounds = _boxes(source)
    _require(bounds == [(22, 14, 42, 26), (53, 41, 87, 59), (132, 79, 160, 101)], 'Wrong fixture placement')
    union = tuple(f(b[i] for b in bounds) for i, f in enumerate([min, min, max, max]))
    results = {}
    for edge in EDGES:
        axis = 0 if edge in EDGES[:3] else 1
        coords = [_coordinate(b, edge) for b in bounds]
        for mode in ('composition', 'selection', 'distribute'):
            if mode == 'distribute':
                edit = _command('layer.distribute', mode=edge, layers=ids)
                targets = [coords[0], (coords[0] + coords[2]) / 2, coords[2]]
            else:
                edit = _command('layer.align', edge=edge, to=mode, layers=ids)
                targets = [_coordinate(union if mode == 'selection' else (0, 0, 200, 120), edge)] * 3
            changed, frame = run([edit, render])
            actual = _boxes(_image(frame))
            for old, new, initial, target in zip(bounds, actual, coords, targets):
                delta = target - initial
                _require(all(abs(new[i] - old[i] - (delta if i % 2 == axis else 0)) <= .5 for i in range(4)),
                         f'{mode} {edge}: rendered {new} from {old}, expected shift {delta}')
            results[f'{mode}.{edge}'] = {'moved': changed['moved'], 'bounds': actual}

    select = _command('layer.select', layers=[ids[1]])
    _, below, above, _, state, _, extended = run([
        select, _command('layer.selectNext'), _command('layer.selectPrevious'), _command('layer.extendSelectionNext'),
        _tool('get_state'), select, _command('layer.extendSelectionPrevious')])
    _require((below, above, extended) == (ids[0], ids[1], ids[2])
             and set(state['state']['selected_layers']) == set(ids[:2]), 'Layer selection traversal differs')
    _, nudged, frame, _, anchor, same, _, centered = run([
        _command('layer.select', layers=[ids[0], ids[2]]), _command('layer.nudge', x=7, y=-3), render,
        _command('layer.quickSetAnchor', layers=[ids[0]], point='bottomRight'),
        _tool('get_property', layer=ids[0], path='transform/anchor'), render,
        _command('layer.centerAnchor', layers=[ids[0]]), render])
    moved = _image(frame)
    _require(set(nudged['moved']) == {ids[0], ids[2]} and _boxes(moved) == [
        (29, 11, 49, 23), bounds[1], (139, 76, 167, 98)] and any(anchor['value'][:2])
        and _image(same).tobytes() == moved.tobytes() == _image(centered).tobytes(), 'Nudge or anchor compensation differs')
    _, _, _, front, _, back = run([
        _command('layer.align', edge='hcenter', layers=ids), _command('layer.align', edge='vcenter', layers=ids),
        _command('layer.arrange', to='front', layers=[ids[0]]), render,
        _command('layer.arrange', to='back', layers=[ids[0]]), render])
    _require(_image(front).getpixel((100, 60)) == (255, 0, 0, 255)
             and _image(back).getpixel((100, 60)) == (0, 0, 255, 255), 'Stack order differs in composite')

    reference, media_project = root / 'reference.png', root / 'with-footage.ecproj'
    Image.new('RGBA', (20, 12), (113, 44, 155, 255)).save(reference)
    run([_command('file.import', paths=[str(reference)]),
         {**_command('layer.addItem', item=None),
          'bindings': [{'from': [1, 'items', 0], 'to': ['params', 'item']}]},
         _tool('save_project', path=str(media_project))])
    distributed = root / 'delivery' / 'distributed.ecproj'
    spaced = job('effectcraft-layout', {'project': str(media_project), 'layers': ids, 'action': 'distribute',
                                        'edge': 'hcenter', 'out': str(distributed)})
    frame, = run([render], distributed)
    spaced_image = _image(frame)
    _require(spaced['moved'] == ids[1:2] and spaced_image.getpixel((89, 50)) == (0, 255, 0, 255)
             and spaced_image.getpixel((100, 60)) == (113, 44, 155, 255),
             'Distributed plate or referenced footage did not survive Save As into another folder')
    run([_command('layer.setSwitch', layers=[ids[1]], switch='lock', value=True),
         _command('comp.new', name='Other', width=160, height=96), _tool('save_project', path=str(locked))])
    digest = sha256(locked)
    out = root / 'aligned.ecproj'
    params = {'project': str(locked), 'comp': comp, 'out': str(out), 'action': 'align', 'edge': 'left', 'layers': ids}
    receipt = job('effectcraft-layout', params)
    state, frame = run([_tool('get_comp'), render], out)
    locked_frame = _image(frame)
    locked_frame.save(root / 'locked-align.png')
    _require(state['id'] == comp and _boxes(locked_frame) == [(0, 14, 20, 26), bounds[1], (0, 79, 28, 101)]
             and receipt['locked'] == [ids[1]] and set(receipt['moved']) == {ids[0], ids[2]}
             and sha256(locked) == digest, 'Published project moved the locked layer or used the wrong composition')
    rejected = root / 'invalid.ecproj'
    try:
        job('effectcraft-layout', {**params, 'action': 'distribute', 'out': str(rejected)})
    except (RuntimeError, ValueError) as exc:
        _require('requires 3 unlocked' in str(exc) and not rejected.exists(), 'Invalid selection created a project')
    else:
        raise ValueError('Distributed fewer than three unlocked layers')
    live = _live(session_call, locked, ids, comp, _boxes(locked_frame))
    sequencing = _sequence(run, ids, root)
    return {'status': 'passed', 'directions': results, 'locked_alignment': receipt, 'distribution': spaced, 'live': live,
            'sequencing': sequencing, 'render': str(root / 'locked-align.png'), 'preview': str(root / 'before.png')}
