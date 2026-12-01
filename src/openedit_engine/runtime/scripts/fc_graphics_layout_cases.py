"""Verify FilmCraft graphics align, distribute, selection, moving and paint order against rendered pixels."""
from io import BytesIO
from pathlib import Path

import numpy as np
from copy import deepcopy
from PIL import Image, ImageChops

from craft_rpc import extract_png_bytes
from file_hash import sha256
from filmcraft_backend import TICKS_PER_SEC
from filmcraft_native_cases import _call, _command, _require

WIDTH, HEIGHT = 320, 180
EDGES = ('left', 'hcenter', 'right', 'top', 'vcenter', 'bottom')
TARGETS = ('frame', 'group', 'selection')
ALL_LAYERS = [0, 1, 2, 3]
LAYERS = (
    ('Red', '#ff0000', (60.0, 50.0), (40.0, 24.0)),
    ('Green', '#00ff00', (150.0, 90.0), (60.0, 30.0)),
    ('Blue', '#0000ff', (250.0, 140.0), (30.0, 40.0)),
    ('Yellow', '#ffff00', (100.0, 20.0), (24.0, 20.0)),
)
SHORTCUT_TARGETS = {'alignFrame': 'frame', 'alignGroup': 'group', 'alignSelection': 'selection'}
DISTRIBUTE_SHORTCUTS = {
    'distributeHorizontally': ('horizontal', False),
    'distributeSpaceHorizontally': ('horizontal', True),
    'distributeVertically': ('vertical', False),
    'distributeSpaceVertically': ('vertical', True),
}


def _rect(center, size):
    return [center[0] - size[0] / 2, center[1] - size[1] / 2,
            center[0] + size[0] / 2, center[1] + size[1] / 2]


def _union(rects):
    return [min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects)]


def _shift(rect, dx, dy):
    return [rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy]


def _delta(how, ref, box):
    if how == 'left':
        return ref[0] - box[0], 0.0
    if how == 'right':
        return ref[2] - box[2], 0.0
    if how == 'hcenter':
        return (ref[0] + ref[2]) / 2 - (box[0] + box[2]) / 2, 0.0
    if how == 'top':
        return 0.0, ref[1] - box[1]
    if how == 'bottom':
        return 0.0, ref[3] - box[3]
    return 0.0, (ref[1] + ref[3]) / 2 - (box[1] + box[3]) / 2


def _aligned(rects, how, to, indices):
    frame = [0.0, 0.0, float(WIDTH), float(HEIGHT)]
    chosen = [rects[i] for i in indices]
    union = _union(chosen)
    mode = 'frame' if to == 'selection' and len(chosen) < 2 else to
    group = _delta(how, frame, union)
    out = list(rects)
    for i in indices:
        if mode == 'frame':
            delta = _delta(how, frame, rects[i])
        elif mode == 'group':
            delta = group
        else:
            delta = _delta(how, union, rects[i])
        out[i] = _shift(rects[i], *delta)
    return out


def _distributed(rects, axis, space, indices):
    lo, hi = (1, 3) if axis == 'vertical' else (0, 2)
    order = sorted(indices, key=lambda i: (rects[i][lo] + rects[i][hi]) / 2)
    boxes = [rects[i] for i in order]
    count = len(boxes) - 1
    out = list(rects)
    if space:
        span = boxes[count][hi] - boxes[0][lo]
        total = sum(b[hi] - b[lo] for b in boxes)
        gap = (span - total) / count
        at = boxes[0][lo]
        for i, box in zip(order, boxes):
            delta = at - box[lo]
            at += box[hi] - box[lo] + gap
            out[i] = _shift(box, delta, 0.0) if axis == 'horizontal' else _shift(box, 0.0, delta)
    else:
        first = (boxes[0][lo] + boxes[0][hi]) / 2
        last = (boxes[count][lo] + boxes[count][hi]) / 2
        for step, (i, box) in enumerate(zip(order, boxes)):
            target = first + (last - first) * step / count
            delta = target - (box[lo] + box[hi]) / 2
            out[i] = _shift(box, delta, 0.0) if axis == 'horizontal' else _shift(box, 0.0, delta)
    return out


def _quad_bounds(quad):
    xs = [point[0] for point in quad]
    ys = [point[1] for point in quad]
    return [min(xs), min(ys), max(xs), max(ys)]


def _listing_rects(listing):
    return [_quad_bounds(layer['quad']) for layer in listing['layers']]


def _require_rects(actual, expected, label):
    _require(len(actual) == len(expected), f'{label}: layer count {len(actual)} != {len(expected)}')
    for got, want in zip(actual, expected):
        _require(all(abs(a - b) <= 1e-6 for a, b in zip(got, want)),
                 f'{label}: bounds {got} differ from expected {want}')


def _disjoint(rects):
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            a, b = rects[i], rects[j]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                return False
    return True


def _color_mask(pixels, name):
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    return {
        'Red': (red > 200) & (green < 60) & (blue < 60),
        'Green': (green > 200) & (red < 60) & (blue < 60),
        'Blue': (blue > 200) & (red < 60) & (green < 60),
        'Yellow': (red > 200) & (green > 200) & (blue < 60),
        'Cyan': (green > 200) & (blue > 200) & (red < 60),
    }[name]


def _render_png(result, path):
    payload = extract_png_bytes(result)
    _require(payload is not None, 'render_frame returned no inline PNG')
    with Image.open(BytesIO(payload)) as image:
        _require(image.format == 'PNG' and image.size == (WIDTH, HEIGHT),
                 f'Unexpected render format or size: {image.format} {image.size}')
        pixels = image.convert('RGB')
    path.write_bytes(payload)
    return pixels


def _pixel_boxes(pixels, names):
    arr = np.asarray(pixels, dtype=np.int16)
    boxes = []
    for name in names:
        ys, xs = np.where(_color_mask(arr, name))
        _require(len(xs) > 0, f'{name} layer is not visible in the render')
        boxes.append([int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1])
    return boxes


def _require_pixel_boxes(pixels, rects, label, names=None):
    _require(_disjoint(rects), f'{label}: fixture rectangles overlap, pixel boxes would be occluded')
    boxes = _pixel_boxes(pixels, names or [layer[0] for layer in LAYERS])
    for box, rect in zip(boxes, rects):
        _require(all(abs(a - b) <= 1.5 for a, b in zip(box, rect)),
                 f'{label}: pixel box {box} differs from rendered geometry {rect}')
    return boxes


def verify(run, root):
    """Run the graphics layout checks via run('filmcraft', steps, project=None), writing evidence to root."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    checks = {}
    render = _call('render_frame', seconds=0, max_side=WIDTH)

    def job(steps, project=None):
        results = run('filmcraft', steps, project=str(project) if project is not None else None)
        _require(isinstance(results, list) and len(results) == len(steps),
                 'Native runner must return one ordered result per call')
        return results

    def check(name, action):
        try:
            evidence = action()
        except Exception as exc:
            checks[name] = {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'}
            return None
        checks[name] = {'status': 'passed', **evidence}
        return evidence

    def expect_failure(name, steps, fragment, project):
        def action():
            try:
                job(steps, project)
            except RuntimeError as exc:
                _require(fragment in str(exc), f'{name}: unexpected refusal {exc}')
                return {'refusal': str(exc), 'expected_fragment': fragment}
            raise AssertionError(f'{name} unexpectedly succeeded')
        return check(name, action)

    seed = root / 'layout-seed.fcproj'
    state = {}

    def create_seed():
        first = root / 'layout-first.fcproj'
        _, _, shape, _ = job([
            _command('file.newProject', name='Graphics layout regression'),
            _command('file.newSequence', name='Layout', width=WIDTH, height=HEIGHT, fps=30, video=1, audio=1),
            _command('graphics.newShape', shape='rectangle', position=list(LAYERS[0][2]), size=list(LAYERS[0][3])),
            _command('file.saveAs', path=str(first)),
        ])
        clip = shape['clip']
        steps = [_command('graphics.newShape', shape='rectangle', clip=clip,
                          position=list(center), size=list(size)) for _, _, center, size in LAYERS[1:]]
        steps.extend(_command('graphics.set', clip=clip, layer=index, props={'fill_color': fill})
                     for index, (_, fill, _, _) in enumerate(LAYERS))
        steps.append(_command('file.saveAs', path=str(seed)))
        job(steps, first)
        listing, image = job([_command('graphics.list', clip=clip), render], seed)
        rects = _listing_rects(listing)
        expected = [_rect(center, size) for _, _, center, size in LAYERS]
        _require(listing['canvas'] == [WIDTH, HEIGHT], f'Graphic canvas differs from the sequence: {listing["canvas"]}')
        _require_rects(rects, expected, 'seed')
        pixels = _render_png(image, root / 'seed.png')
        boxes = _require_pixel_boxes(pixels, expected, 'seed')
        state.update(clip=clip, rects=expected)
        return {'project': str(seed), 'clip': clip, 'rects': expected, 'pixel_boxes': boxes,
                'preview': str(root / 'seed.png')}

    fixture = check('fixture.seed', create_seed)
    if fixture is None:
        return {'status': 'failed', 'backend': 'filmcraft', 'cases': checks}
    clip = state['clip']
    seed_rects = state['rects']
    listing_call = _command('graphics.list', clip=clip)

    def align_case(how, to, indices=ALL_LAYERS):
        expected = _aligned(seed_rects, how, to, indices)
        _, listing, image = job([_command('graphics.align', clip=clip, layers=indices, align=how, to=to),
                                 listing_call, render], seed)
        _require_rects(_listing_rects(listing), expected, f'align {to}/{how}')
        pixels = _render_png(image, root / f'align-{to}-{how}.png')
        boxes = _require_pixel_boxes(pixels, expected, f'align {to}/{how}')
        return {'align': how, 'to': to, 'layers': indices, 'rects': expected, 'pixel_boxes': boxes,
                'preview': str(root / f'align-{to}-{how}.png')}

    for to in TARGETS:
        for how in EDGES:
            check(f'align.{to}.{how}', lambda how=how, to=to: align_case(how, to))
    check('align.selection_subset', lambda: align_case('left', 'selection', [0, 2]))
    check('align.selection_subset_top', lambda: align_case('top', 'selection', [0, 2]))
    check('align.single_selection_fallback', lambda: align_case('left', 'selection', [1]))

    def shortcut_case(command_id, expected):
        _, _, listing = job([_command('graphics.selectLayer', clip=clip, layers=ALL_LAYERS),
                             _command(command_id, clip=clip), listing_call], seed)
        _require_rects(_listing_rects(listing), expected, command_id)
        return {'command': command_id, 'rects': expected}

    for family, to in SHORTCUT_TARGETS.items():
        for how in EDGES:
            command_id = f'graphics.{family}.{how}'
            expected = _aligned(seed_rects, how, to, ALL_LAYERS)
            check(f'shortcut.{family}.{how}', lambda cid=command_id, exp=expected: shortcut_case(cid, exp))
    for command_id, (axis, space) in DISTRIBUTE_SHORTCUTS.items():
        expected = _distributed(seed_rects, axis, space, ALL_LAYERS)
        check(f'shortcut.{command_id}',
              lambda cid=f'graphics.{command_id}', exp=expected: shortcut_case(cid, exp))

    def distribute_case(axis, space, indices=ALL_LAYERS):
        expected = _distributed(seed_rects, axis, space, indices)
        _, listing, image = job([_command('graphics.distribute', clip=clip, layers=indices, axis=axis, space=space),
                                 listing_call, render], seed)
        _require_rects(_listing_rects(listing), expected, f'distribute {axis} space={space}')
        pixels = _render_png(image, root / f'distribute-{axis}-{"space" if space else "center"}.png')
        boxes = _require_pixel_boxes(pixels, expected, f'distribute {axis} space={space}')
        return {'axis': axis, 'space': space, 'layers': indices, 'rects': expected, 'pixel_boxes': boxes,
                'preview': str(root / f'distribute-{axis}-{"space" if space else "center"}.png')}

    for axis in ('horizontal', 'vertical'):
        for space in (False, True):
            check(f'distribute.{axis}.{"space" if space else "center"}',
                  lambda axis=axis, space=space: distribute_case(axis, space))
    check('distribute.subset', lambda: distribute_case('horizontal', False, [0, 1, 2]))

    def move_default():
        delta = [10.0, -5.0]
        expected = list(seed_rects)
        for i in (1, 3):
            expected[i] = _shift(seed_rects[i], *delta)
        _, _, listing = job([_command('graphics.selectLayer', clip=clip, layers=[1, 3]),
                             _command('graphics.moveLayers', clip=clip, delta=delta), listing_call], seed)
        _require_rects(_listing_rects(listing), expected, 'moveLayers default selection')
        return {'delta': delta, 'layers': [1, 3], 'rects': expected}

    def move_explicit():
        delta = [-20.0, 15.0]
        expected = list(seed_rects)
        expected[0] = _shift(seed_rects[0], *delta)
        _, listing = job([_command('graphics.moveLayers', clip=clip, layers=[0], delta=delta), listing_call], seed)
        _require_rects(_listing_rects(listing), expected, 'moveLayers explicit layers')
        return {'delta': delta, 'layers': [0], 'rects': expected}

    def nudge_selection():
        expected = list(seed_rects)
        expected[2] = _shift(seed_rects[2], 5.0, 0.0)
        expected[2] = _shift(expected[2], 0.0, -1.0)
        _, _, _, listing = job([_command('graphics.selectLayer', clip=clip, layers=[2]),
                                _command('graphics.nudgeRight5'), _command('graphics.nudgeUp'), listing_call], seed)
        _require_rects(_listing_rects(listing), expected, 'nudge shortcuts')
        return {'commands': ['graphics.nudgeRight5', 'graphics.nudgeUp'], 'rects': expected}

    check('selection.move_default', move_default)
    check('selection.move_explicit', move_explicit)
    check('selection.nudge', nudge_selection)

    def _order(listing, rects):
        centers = [[(r[0] + r[2]) / 2, (r[1] + r[3]) / 2] for r in rects]
        order = []
        for layer in listing['layers']:
            bounds = _quad_bounds(layer['quad'])
            center = [(bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2]
            matches = [i for i, want in enumerate(centers)
                       if abs(center[0] - want[0]) <= 1e-6 and abs(center[1] - want[1]) <= 1e-6]
            _require(len(matches) == 1, f'Cannot identify layer at {center} against {centers}')
            order.append(matches[0])
        return order

    def arrange_case(steps, expected_order, label):
        listing = job([*steps, listing_call], seed)[-1]
        order = _order(listing, seed_rects)
        _require(order == expected_order, f'{label}: paint order {order} != {expected_order}')
        return {'order': order}

    check('arrange.front_back', lambda: arrange_case(
        [_command('graphics.arrangeLayer', clip=clip, layer=0, to='front'),
         _command('graphics.arrangeLayer', clip=clip, layer=3, to='back')], [0, 1, 2, 3], 'arrange front/back'))
    check('arrange.forward_backward', lambda: arrange_case(
        [_command('graphics.arrangeLayer', clip=clip, layer=1, to='forward'),
         _command('graphics.arrangeLayer', clip=clip, layer=2, to='backward')], [0, 1, 2, 3], 'arrange forward/backward'))
    check('arrange.index', lambda: arrange_case(
        [_command('graphics.arrangeLayer', clip=clip, layer=0, to=2)], [1, 2, 0, 3], 'arrange to index'))
    check('arrange.shortcuts', lambda: arrange_case(
        [_command('graphics.bringToFront', clip=clip, layer=0),
         _command('graphics.sendToBack', clip=clip, layer=3),
         _command('graphics.bringForward', clip=clip, layer=1),
         _command('graphics.sendBackward', clip=clip, layer=2)], [0, 1, 2, 3], 'arrange shortcuts'))

    def occlusion():
        overlap = list(LAYERS[0][2])
        _, front, _, back = job([
            _command('graphics.set', clip=clip, layer=1, props={'position': overlap}), render,
            _command('graphics.arrangeLayer', clip=clip, layer=1, to='back'), render], seed)
        front_pixels = _render_png(front, root / 'occlusion-front.png')
        back_pixels = _render_png(back, root / 'occlusion-back.png')
        center = (int(overlap[0]), int(overlap[1]))
        _require(front_pixels.getpixel(center) == (0, 255, 0),
                 f'Front layer did not win the overlap: {front_pixels.getpixel(center)}')
        _require(back_pixels.getpixel(center) == (255, 0, 0),
                 f'Sent-to-back layer still covers the overlap: {back_pixels.getpixel(center)}')
        return {'overlap_center': list(center), 'front_rgb': [0, 255, 0], 'back_rgb': [255, 0, 0],
                'front_preview': str(root / 'occlusion-front.png'), 'back_preview': str(root / 'occlusion-back.png')}

    check('arrange.occlusion', occlusion)

    def layer_cycle():
        steps = [_command('graphics.selectLayer', clip=clip, layers=[0])]
        steps.extend(_command('graphics.selectNextLayer') for _ in range(4))
        steps.append(_command('graphics.selectPreviousLayer'))
        rows = job(steps, seed)
        picked = [row['layer'] for row in rows[1:]]
        _require(picked == [1, 2, 3, 0, 3], f'Layer selection cycle produced {picked}')
        return {'cycle': picked}

    def graphic_cycle():
        two = root / 'layout-two-graphics.fcproj'
        second, _ = job([_command('graphics.newShape', shape='rectangle', position=[160.0, 90.0],
                                  size=[20.0, 20.0], time=2 * TICKS_PER_SEC),
                         _command('file.saveAs', path=str(two))], seed)
        first_pick, second_pick, back_pick, inspected = job([
            _command('graphics.selectNextGraphic'), _command('graphics.selectNextGraphic'),
            _command('graphics.selectPreviousGraphic'), _call('sequence_inspect')], two)
        _require([first_pick['clip'], second_pick['clip'], back_pick['clip']]
                 == [clip, second['clip'], clip], 'Graphic selection cycle visited the wrong clips')
        _require(inspected['playhead'] == 2 * TICKS_PER_SEC,
                 f'Playhead did not follow the selected graphic: {inspected["playhead"]}')
        return {'project': str(two), 'clips': [clip, second['clip']], 'cycle': ['next', 'next', 'previous']}

    check('select.layer_cycle', layer_cycle)
    check('select.graphic_cycle', graphic_cycle)

    def enabled_gates():
        query = _call('command_list', filter='graphics.alignGroup.left', enabled_only=True)
        before, _, after = job([query, _command('graphics.selectLayer', clip=clip, layers=[0, 1]), query], seed)
        _require(before == [] and [row['id'] for row in after] == ['graphics.alignGroup.left'],
                 'alignGroup shortcut did not become enabled after selecting two layers')
        return {'command': 'graphics.alignGroup.left', 'enabled_after_selection': True}

    check('gates.enabled_state', enabled_gates)

    expect_failure('failures.distribute_two_layers',
                   [_command('graphics.distribute', clip=clip, layers=[0, 1], axis='horizontal')],
                   'select three or more layers', seed)
    expect_failure('failures.distribute_no_selection',
                   [_command('graphics.distribute', clip=clip, axis='horizontal')],
                   'select three or more layers', seed)
    expect_failure('failures.alignGroup_unselected',
                   [_command('graphics.alignGroup.left', clip=clip)], 'two or more', seed)
    expect_failure('failures.align_bad_edge',
                   [_command('graphics.align', clip=clip, align='diagonal')], 'unknown alignment', seed)
    expect_failure('failures.arrange_bad_to',
                   [_command('graphics.arrangeLayer', clip=clip, layer=0, to='sideways')], 'unknown `to`', seed)
    expect_failure('failures.align_missing_layer',
                   [_command('graphics.align', clip=clip, layers=[9], align='left')], 'no layer 9', seed)
    expect_failure('failures.move_no_delta',
                   [_command('graphics.moveLayers', clip=clip, layers=[0])], 'need `delta`', seed)

    def undo_align():
        _, edited, _, restored = job([_command('graphics.align', clip=clip, layers=ALL_LAYERS, align='left'),
                                      listing_call, _command('edit.undo'), listing_call], seed)
        _require_rects(_listing_rects(edited), _aligned(seed_rects, 'left', 'frame', ALL_LAYERS), 'undo before')
        _require_rects(_listing_rects(restored), seed_rects, 'undo after')
        return {'single_undo_restored': True}

    check('undo.align', undo_align)

    def save_reopen():
        saved = root / 'layout-edited.fcproj'
        revision = sha256(seed)
        expected = _aligned(seed_rects, 'hcenter', 'group', ALL_LAYERS)
        expected = _distributed(expected, 'vertical', True, ALL_LAYERS)
        expected = [expected[i] for i in (1, 2, 3, 0)]
        _, _, _, before, _ = job([
            _command('graphics.align', clip=clip, layers=ALL_LAYERS, align='hcenter', to='group'),
            _command('graphics.distribute', clip=clip, layers=ALL_LAYERS, axis='vertical', space=True),
            _command('graphics.arrangeLayer', clip=clip, layer=0, to='front'),
            render, _command('file.saveAs', path=str(saved))], seed)
        listing, after = job([listing_call, render], saved)
        _require_rects(_listing_rects(listing), expected, 'reopened layout')
        before_pixels = _render_png(before, root / 'edited-before-save.png')
        after_pixels = _render_png(after, root / 'edited-reopened.png')
        _require(ImageChops.difference(before_pixels, after_pixels).getbbox() is None,
                 'Reopened render differs from the pre-save render')
        _require(sha256(seed) == revision, 'The seed project changed while saving a copy')
        boxes = _require_pixel_boxes(after_pixels, [expected[i] for i in (3, 0, 1, 2)], 'reopened layout')
        return {'project': str(saved), 'rects': expected, 'pixel_boxes': boxes,
                'preview': str(root / 'edited-reopened.png')}

    check('persist.save_reopen', save_reopen)

    def template_roundtrip():
        template = root / 'layout-template.fcgt'
        consumer = root / 'layout-template-applied.fcproj'
        controls = [{'layer': 0, 'param': 'position', 'kind': 'position', 'name': 'Anchor'},
                    {'layer': 1, 'param': 'fill_color', 'kind': 'color', 'name': 'Tint'}]
        exported, = job([_command('graphics.template.export', clip=clip, name='Layout probe',
                                  controls=controls, path=str(template))], seed)
        _require(exported['path'] == str(template) and template.is_file(),
                 f'Template export did not write the requested file: {exported}')
        anchor = [200.0, 100.0]
        _, _, applied, _ = job([
            _command('file.newProject', name='Template consumer'),
            _command('file.newSequence', name='Layout', width=WIDTH, height=HEIGHT, fps=30, video=1, audio=1),
            _command('graphics.template.apply', template=str(template),
                     values={'Anchor': anchor, 'Tint': '#00ffff'}),
            _command('file.saveAs', path=str(consumer))], None)
        applied_clip = applied['clip']
        _require([row['name'] for row in applied['controls']] == ['Anchor', 'Tint'],
                 f'Applied template lost its controls: {applied["controls"]}')
        listing, control_rows, image = job([
            _command('graphics.list', clip=applied_clip),
            _command('graphics.template.controls', clip=applied_clip), render], consumer)
        _require([row['name'] for row in control_rows['controls']] == ['Anchor', 'Tint'],
                 f'Reopened template controls differ: {control_rows}')
        rects = _listing_rects(listing)
        expected = list(seed_rects)
        expected[0] = _rect(anchor, LAYERS[0][3])
        _require_rects(rects, expected, 'applied template')
        pixels = _render_png(image, root / 'template-applied.png')
        arr = np.asarray(pixels, dtype=np.int16)
        ys, xs = np.where(_color_mask(arr, 'Cyan'))
        _require(len(xs) > 0, 'The Tint control did not recolor the second layer')
        boxes = _require_pixel_boxes(pixels, expected, 'applied template', ['Red', 'Cyan', 'Blue', 'Yellow'])
        return {'template': str(template), 'id': exported['id'], 'applied_clip': applied_clip,
                'applied_project': str(consumer),
                'controls': ['Anchor', 'Tint'], 'anchor': anchor, 'pixel_boxes': boxes,
                'preview': str(root / 'template-applied.png')}

    check('template.export_apply', template_roundtrip)

    def template_bad_values():
        template = root / 'layout-template.fcgt'
        try:
            job([_command('file.newProject', name='Template refusal'),
                 _command('file.newSequence', name='Layout', width=WIDTH, height=HEIGHT, fps=30, video=1, audio=1),
                 _command('graphics.template.apply', template=str(template), values={'Missing': 'x'})], None)
        except RuntimeError as exc:
            _require('no property `Missing`' in str(exc),
                     f'Unexpected template refusal: {exc}')
            refusal = str(exc)
        else:
            raise AssertionError('An unknown template control was accepted')
        return {'refusal': refusal, 'rollback_case': 'filmcraft-layout-session'}

    check('template.bad_values_refusal', template_bad_values)

    failed = any(row['status'] != 'passed' for row in checks.values())
    return {'status': 'failed' if failed else 'passed', 'backend': 'filmcraft', 'cases': checks}


def verify_live(session_call, commands, evidence, root):
    from craft_session_cases import _png, _text_json
    seed = evidence['cases']['fixture.seed']
    clip = seed['clip']
    opened = session_call('craft_session', {'action': 'open', 'backend': 'filmcraft', 'project': seed['project']})
    sid = _text_json(opened)['session_id']

    def native(tool, **arguments):
        return session_call('craft_session', {'action': 'call', 'session_id': sid, 'tool': tool, 'arguments': arguments})

    def cmd(name, **params):
        return _text_json(native('command_run', id=name, params=params))

    try:
        verified = []
        for row in commands:
            entry = row.get('alternative_calls', {}).get('explicit_layers')
            if not entry:
                continue
            step = deepcopy(entry)
            args = step['arguments']
            args['params'].update(clip=clip, layers=ALL_LAYERS)
            _text_json(native(step['tool'], **args))
            actual = _listing_rects(cmd('graphics.list', clip=clip))
            original = evidence['cases']['shortcut.' + row['id'].removeprefix('graphics.')]
            _require_rects(actual, original['rects'], row['id'])
            cmd('edit.undo')
            verified.append(row['id'])
        _require(len(verified) == len(EDGES) * len(TARGETS), 'Missing explicit alignment call templates')
        cmd('graphics.moveLayers', clip=clip, layers=[0], delta=[7, 3])
        before = _text_json(native('sequence_inspect'))
        geometry = _listing_rects(cmd('graphics.list', clip=clip))
        image = _png(native('render_frame', seconds=0, max_side=WIDTH), root / 'before-template-error.png')
        template = evidence['cases']['template.export_apply']['template']
        rejected = native('command_run', id='graphics.template.apply',
                          params={'template': template, 'values': {'Anchor': [28, 46], 'Missing': 'unknown'}})
        _require(rejected.is_error and 'no property' in str(rejected.content), 'Unexpected template response')
        after = _text_json(native('sequence_inspect'))
        for field in ('video', 'audio', 'durationFrames'):
            _require(before[field] == after[field], f'Rejected template changed {field}')
        _require_rects(_listing_rects(cmd('graphics.list', clip=clip)), geometry, 'rejected live template')
        restored = _png(native('render_frame', seconds=0, max_side=WIDTH), root / 'after-template-error.png')
        _require(restored.size == image.size and restored.tobytes() == image.tobytes(),
                 'Rejected live template changed the program frame')
        cmd('edit.undo')
        _require_rects(_listing_rects(cmd('graphics.list', clip=clip)), seed['rects'], 'undo preceding layout')
        return {'status': 'passed', 'templates': verified, 'template_error': rejected.content[0].text,
                'tracks_restored': True, 'frame_restored': True, 'preceding_edit_undoable': True,
                'changed_sequence_fields': sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))}
    finally:
        session_call('craft_session', {'action': 'close', 'session_id': sid})
