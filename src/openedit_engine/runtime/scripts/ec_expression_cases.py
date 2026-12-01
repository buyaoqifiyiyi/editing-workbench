"""Exercise expression discovery, targeted errors, repair and persistence."""

from ec_precomp_cases import _rgba
from effectcraft_native_cases import _command, _require, _tool


def verify(run, root):
    root.mkdir()
    broken = root / 'broken.ecproj'
    repaired = root / 'repaired.ecproj'
    disabled = root / 'disabled.ecproj'
    timed = root / 'timed-error.ecproj'
    linked = root / 'linked.ecproj'
    copied = root / 'copied-expression.ecproj'
    dimension = root / 'dimension-link.ecproj'
    effect_link = root / 'effect-link.ecproj'
    renamed_link = root / 'renamed-link.ecproj'
    reused_name = root / 'reused-name.ecproj'
    named_link = root / 'named-link.ecproj'
    duplicates = root / 'duplicate-names.ecproj'
    cyclic = root / 'cyclic.ecproj'
    partial = root / 'partial-repair.ecproj'
    syntax_repaired = root / 'syntax-repaired.ecproj'
    prop = {'layer': 'Badge', 'path': 'transform/opacity'}
    bad_expression = 'thisComp.layer("Missing").transform.opacity'
    expression = 'linear(time, 0, 1, 20, 80)'
    menu, state = run('effectcraft', [_command('expr.languageMenu'), _tool('get_state')])
    entries = {group['category']: {item['text'] for item in group['items']} for group in menu}
    _require('time' in entries.get('Global', set()) and
             'linear(t, tMin, tMax, value1, value2)' in entries.get('Interpolation', set()),
             'Expression language menu lacks the entries used by the repair')

    _, layer, _, errors, _, = run('effectcraft', [
        _command('comp.new', name='Expression', width=160, height=96, frameRate=8, duration=2),
        _command('layer.newShape', name='Badge', kind='rect', size=[24, 20], position=[80, 48]),
        _command('prop.setExpression', **prop, expression=bad_expression),
        _command('expr.errors', time=.5), _tool('save_project', path=str(broken)),
    ])
    reopened_errors, = run('effectcraft', [_command('expr.errors', time=.5)], broken)
    for report in (errors, reopened_errors):
        _require(report['count'] == 1 and len(report['errors']) == 1, 'Expected one targeted expression error')
        error = report['errors'][0]
        _require(error['layer'] == layer['layer'] and error['layerName'] == 'Badge'
                 and error['path'] == prop['path'] and 'Missing' in error['message']
                 and not error['disabled'], 'Expression error points to the wrong property or cause')

    off, suppressed, retained, on, restored = run('effectcraft', [
        _command('layer.expressions', layers=['Badge'], enabled=False),
        _command('expr.errors', time=.5), _tool('get_property', **prop, time=.5),
        _command('layer.expressions', layers=['Badge'], enabled=True),
        _command('expr.errors', time=.5),
    ], broken)
    _require(off['expressions'] == on['expressions'] == 1 and suppressed['count'] == 0
             and retained['expression'] == bad_expression and restored['count'] == 1
             and restored['errors'][0]['path'] == prop['path'],
             'Disabling and re-enabling the broken expression did not suppress and restore its error')
    other, first_errors, other_errors = run('effectcraft', [
        _command('comp.new', name='Other', width=160, height=96, frameRate=8, duration=2),
        _command('expr.errors', comp='Expression', time=.5),
        _command('expr.errors', comp='Other', time=.5),
    ], broken)
    _require(first_errors['count'] == 1 and first_errors['errors'][0]['layer'] == layer['layer']
             and other_errors['comp'] == other['comp'] and other_errors['count'] == 0,
             'Expression errors were not scoped to the requested composition')

    second = {'layer': 'Second', 'path': 'transform/opacity'}
    _, syntax_result, both_errors, revealed, _, remaining, revealed_after, _ = run('effectcraft', [
        _command('layer.newShape', name='Second', kind='rect', size=[24, 20], position=[40, 48]),
        _command('prop.setExpression', **second, expression='linear('),
        _command('expr.errors', time=.5), _command('layer.revealExpressionErrors'),
        _command('prop.setExpression', **prop, expression='50'), _command('expr.errors', time=.5),
        _command('layer.revealExpressionErrors'), _tool('save_project', path=str(partial)),
    ], broken)
    errors_by_layer = {error['layerName']: error for error in both_errors['errors']}
    _require(both_errors['count'] == 2 and set(errors_by_layer) == {'Badge', 'Second'}
             and 'SyntaxError' in syntax_result['error']
             and errors_by_layer['Second']['disabled'] and 'SyntaxError' in errors_by_layer['Second']['message']
             and not errors_by_layer['Badge']['disabled'] and 'Missing' in errors_by_layer['Badge']['message']
             and len(revealed['errors']) == 1 and revealed['errors'][0]['layer'] == layer['layer']
             and 'Missing' in revealed['errors'][0]['error'] and not revealed_after['errors']
             and remaining['count'] == 1 and remaining['errors'][0]['layerName'] == 'Second',
             'Independent syntax and runtime errors were not retained after a partial repair')
    saved_errors, saved_badge, saved_second = run('effectcraft', [
        _command('expr.errors', time=.5), _tool('get_property', **prop, time=.5),
        _tool('get_property', **second, time=.5),
    ], partial)
    _require(saved_errors['count'] == 1 and saved_errors['errors'][0]['layerName'] == 'Second'
             and saved_errors['errors'][0]['disabled'] and saved_badge['evaluated'] == 50
             and saved_second['expression'] == 'linear(' and 'SyntaxError' in saved_second['expressionError'],
             'Reopening lost the partial repair or the remaining syntax error')
    _, fully_clean, repaired_frame, _ = run('effectcraft', [
        _command('prop.setExpression', **second, expression='25'), _command('expr.errors', time=.5),
        _tool('render_frame', time=.5, transparent=True), _tool('save_project', path=str(syntax_repaired)),
    ], partial)
    repaired_image = _rgba(repaired_frame)
    repaired_pixels = [repaired_image.getpixel((x, 48))[3] for x in (80, 40)]
    _require(fully_clean['count'] == 0 and repaired_pixels == [128, 64],
             'Repairing the remaining syntax error did not restore both rendered properties')
    reopened_clean, reopened_second, reopened_frame = run('effectcraft', [
        _command('expr.errors', time=.5), _tool('get_property', **second, time=.5),
        _tool('render_frame', time=.5, transparent=True),
    ], syntax_repaired)
    reopened_pixels = [_rgba(reopened_frame).getpixel((x, 48))[3] for x in (80, 40)]
    _require(reopened_clean['count'] == 0 and reopened_second['expression'] == '25'
             and reopened_second['evaluated'] == 25 and reopened_pixels == repaired_pixels,
             'Reopening lost the syntax repair or its rendered pixels')

    timed_expression = 'time < 0.5 ? 40 : thisComp.layer("Missing").transform.opacity'
    run('effectcraft', [_command('prop.setExpression', **prop, expression=timed_expression),
                        _tool('save_project', path=str(timed))], broken)
    timed_times = (.25, .75, .25)
    timed_reports = run('effectcraft', [_command('expr.errors', time=t) for t in timed_times] +
                        [_tool('get_property', **prop, time=t) for t in timed_times] +
                        [_tool('render_frame', time=t, transparent=True) for t in timed_times], timed)
    timed_errors, timed_states, timed_frames = timed_reports[:3], timed_reports[3:6], timed_reports[6:]
    timed_alpha = [_rgba(frame).getpixel((80, 48))[3] for frame in timed_frames]
    _require([report['count'] for report in timed_errors] == [0, 1, 0]
             and timed_errors[1]['errors'][0]['path'] == prop['path']
             and 'Missing' in timed_errors[1]['errors'][0]['message']
             and all(item['expression'] == timed_expression for item in timed_states)
             and [item['evaluated'] for item in timed_states] == [40, 100, 40]
             and timed_alpha == [102, 255, 102],
             'Time-dependent expression error, fallback or recovery differed after reopening')

    follower = {'layer': 'Follower', 'path': 'transform/opacity'}
    controller = {'layer': 'Controller', 'path': 'transform/opacity'}
    *_, pick_expression, _ = run('effectcraft', [
        _command('comp.new', name='Linked', width=160, height=96, frameRate=8, duration=2),
        _command('layer.newShape', name='Follower', kind='rect', size=[24, 20], position=[40, 48]),
        _command('layer.newShape', name='Controller', kind='rect', size=[24, 20], position=[120, 48]),
        _tool('set_property', **controller, value=20),
        _command('prop.setExpression', **controller, expression='time * 40'),
        _command('prop.pickWhip', **follower, target=controller),
        _tool('save_project', path=str(linked)),
    ])
    linked_times = (.5, 1.5)
    linked_results = run('effectcraft', [_command('expr.errors', time=t) for t in linked_times] +
                         [_tool('get_property', **follower, time=t) for t in linked_times] +
                         [_tool('get_property', **controller, time=t) for t in linked_times] +
                         [_tool('render_frame', time=t, transparent=True) for t in linked_times], linked)
    linked_alpha = [[_rgba(frame).getpixel((x, 48))[3] for x in (40, 120)] for frame in linked_results[6:]]
    _require(pick_expression == 'thisComp.layer("Controller").transform.opacity'
             and [item['count'] for item in linked_results[:2]] == [0, 0]
             and all(item['expression'] == pick_expression for item in linked_results[2:4])
             and [item['evaluated'] for item in linked_results[2:4]] == [20, 60]
             and [item['evaluated'] for item in linked_results[4:6]] == [20, 60]
             and linked_alpha == [[51, 51], [153, 153]],
             'Reopened cross-layer expression did not follow its animated controller')

    _, renamed_errors, _ = run('effectcraft', [
        _command('layer.rename', layer='Controller', name='Renamed Controller'),
        _command('expr.errors', time=.5), _tool('save_project', path=str(renamed_link)),
    ], linked)
    reopened_rename_errors, = run('effectcraft', [_command('expr.errors', time=.5)], renamed_link)
    for report in (renamed_errors, reopened_rename_errors):
        _require(report['count'] == 1 and report['errors'][0]['layerName'] == 'Follower'
                 and report['errors'][0]['path'] == follower['path']
                 and 'Controller' in report['errors'][0]['message'],
                 'Renamed reference did not report its unresolved target')
    fixed_link, fixed_errors, fixed_state, fixed_frame = run('effectcraft', [
        _command('prop.pickWhip', **follower,
                 target={'layer': 'Renamed Controller', 'path': 'transform/opacity'}),
        _command('expr.errors', time=1.5), _tool('get_property', **follower, time=1.5),
        _tool('render_frame', time=1.5, transparent=True),
    ], renamed_link)
    renamed_alpha = _rgba(fixed_frame).getpixel((40, 48))[3]
    _require(fixed_link == 'thisComp.layer("Renamed Controller").transform.opacity'
             and fixed_errors['count'] == 0 and fixed_state['evaluated'] == 60 and renamed_alpha == 153,
             'Relinking the renamed controller did not restore the expression')
    run('effectcraft', [
        _command('layer.newShape', name='Controller', kind='rect', size=[24, 20], position=[140, 48]),
        _tool('set_property', layer='Controller', path='transform/opacity', value=80),
        _tool('save_project', path=str(reused_name)),
    ], renamed_link)
    reuse_errors, reused_state, original_state, reused_frame = run('effectcraft', [
        _command('expr.errors', time=.5), _tool('get_property', **follower, time=.5),
        _tool('get_property', layer='Renamed Controller', path='transform/opacity', time=.5),
        _tool('render_frame', time=.5, transparent=True),
    ], reused_name)
    reused_alpha = _rgba(reused_frame).getpixel((40, 48))[3]
    _require(abs(reused_alpha - min(100, max(0, reused_state['evaluated'])) * 255 / 100) <= 1,
             'Reused-name expression value did not match the rendered opacity')
    _, restored_state, restored_frame = run('effectcraft', [
        _command('prop.pickWhip', **follower,
                 target={'layer': 'Renamed Controller', 'path': 'transform/opacity'}),
        _tool('get_property', **follower, time=.5), _tool('render_frame', time=.5, transparent=True),
    ], reused_name)
    restored_alpha = _rgba(restored_frame).getpixel((40, 48))[3]
    _require(restored_state['evaluated'] == original_state['evaluated'] == 20 and restored_alpha == 51,
             'Relinking after name reuse did not restore the original target')
    silent_retarget = (reuse_errors['count'] == 0 and reused_state['evaluated'] != original_state['evaluated'])

    _, _, copied_result, _, pasted_result, _ = run('effectcraft', [
        _tool('add_keyframe', **follower, keys=[{'time': 0, 'value': 10}, {'time': 1, 'value': 90}]),
        _command('prop.select', **controller), _command('edit.copyExpressionOnly'),
        _command('prop.select', **follower), _command('edit.paste'),
        _tool('save_project', path=str(copied)),
    ], linked)
    copy_states = run('effectcraft', [_tool('get_property', **item, time=1.5)
                                     for item in (controller, follower)] +
                      [_command('expr.errors', time=1.5),
                       _tool('render_frame', time=1.5, transparent=True)], copied)
    copy_image = _rgba(copy_states[3])
    copy_alpha = [copy_image.getpixel((x, 48))[3] for x in (120, 40)]
    _require(copied_result['expressions'] == pasted_result['expressions'] == 1
             and [item['expression'] for item in copy_states[:2]] == ['time * 40'] * 2
             and [item['value'] for item in copy_states[:2]] == [20, 90]
             and [(key['time'], key['value']) for key in copy_states[1]['keys']] == [(0, 10), (1, 90)]
             and [item['evaluated'] for item in copy_states[:2]] == [60, 60]
             and copy_states[2]['count'] == 0 and copy_alpha == [153, 153],
             'Copy expression only changed the target base value or failed to persist')
    _, copy_disabled_frame = run('effectcraft', [
        _command('layer.expressions', layers=['Follower'], enabled=False),
        _tool('render_frame', time=1.5, transparent=True),
    ], copied)
    copy_disabled_alpha = _rgba(copy_disabled_frame).getpixel((40, 48))[3]
    _require(copy_disabled_alpha in (229, 230), 'Disabling the copied expression did not restore target keys')

    position = {'layer': 'Controller', 'path': 'transform/position'}
    dimension_expression, _ = run('effectcraft', [
        _command('prop.pickWhip', **follower, target={**position, 'dimension': 0},
                 expression='200 - 0', range=[6, 7]),
        _tool('save_project', path=str(dimension)),
    ], linked)
    before_state, before_frame, _, after_state, after_frame = run('effectcraft', [
        _tool('get_property', **follower, time=.5), _tool('render_frame', time=.5, transparent=True),
        _tool('set_property', **position, value=[140, 48]),
        _tool('get_property', **follower, time=.5), _tool('render_frame', time=.5, transparent=True),
    ], dimension)
    dimension_alpha = [_rgba(frame).getpixel((40, 48))[3] for frame in (before_frame, after_frame)]
    _require(dimension_expression == '200 - thisComp.layer("Controller").transform.position[0]'
             and before_state['expression'] == after_state['expression'] == dimension_expression
             and [before_state['evaluated'], after_state['evaluated']] == [80, 60]
             and dimension_alpha == [204, 153],
             'Pick whip did not insert and preserve the selected position dimension')

    blur = {'layer': 'Controller', 'path': 'effects/#1/blurriness'}
    _, _, effect_expression, _ = run('effectcraft', [
        _tool('add_effect', layer='Controller', effect='ec.blur.gaussian'),
        _tool('set_property', **blur, value=20),
        _command('prop.pickWhip', **follower, target=blur, byIndex=True),
        _tool('save_project', path=str(effect_link)),
    ], linked)
    before_state, before_frame, _, after_state, after_frame = run('effectcraft', [
        _tool('get_property', **follower, time=.5), _tool('render_frame', time=.5, transparent=True),
        _tool('set_property', **blur, value=40),
        _tool('get_property', **follower, time=.5), _tool('render_frame', time=.5, transparent=True),
    ], effect_link)
    effect_alpha = [_rgba(frame).getpixel((40, 48))[3] for frame in (before_frame, after_frame)]
    _require(effect_expression == 'thisComp.layer("Controller").effect("Gaussian Blur")(1)'
             and before_state['expression'] == after_state['expression'] == effect_expression
             and [before_state['evaluated'], after_state['evaluated']] == [20, 40]
             and effect_alpha == [51, 102], 'Indexed effect link did not survive reopening and editing')

    named_follower = {'layer': '跟随', 'path': 'transform/opacity'}
    named_controller = {'layer': '控制 "甲"', 'path': 'transform/opacity'}
    *_, named_expression, _ = run('effectcraft', [
        _command('comp.new', name='命名测试', width=160, height=96, frameRate=8, duration=2),
        _command('layer.newShape', name=named_follower['layer'], kind='rect', size=[24, 20], position=[40, 48]),
        _command('layer.newShape', name=named_controller['layer'], kind='rect', size=[24, 20], position=[120, 48]),
        _tool('set_property', **named_controller, value=30),
        _command('prop.pickWhip', **named_follower, target=named_controller),
        _tool('save_project', path=str(named_link)),
    ])
    named_errors, named_state, named_frame = run('effectcraft', [
        _command('expr.errors', time=.5), _tool('get_property', **named_follower, time=.5),
        _tool('render_frame', time=.5, transparent=True),
    ], named_link)
    named_alpha = _rgba(named_frame).getpixel((40, 48))[3]
    _require(named_expression == 'thisComp.layer("控制 \\\"甲\\\"").transform.opacity'
             and named_state['expression'] == named_expression and named_state['evaluated'] == 30
             and named_errors['count'] == 0 and named_alpha in (76, 77),
             'Pick whip did not preserve the quoted Unicode layer name after reopening')

    _, duplicate_follower, duplicate_first, duplicate_second, _ = run('effectcraft', [
        _command('comp.new', name='Duplicate', width=160, height=96, frameRate=8, duration=2),
        _command('layer.newShape', name='Follower', kind='rect', size=[24, 20], position=[40, 48]),
        _command('layer.newShape', name='Control', kind='rect', size=[24, 20], position=[100, 48]),
        _command('layer.newShape', name='Control', kind='rect', size=[24, 20], position=[140, 48]),
        _tool('save_project', path=str(duplicates)),
    ])
    duplicate_prop = {'layer': duplicate_follower['layer'], 'path': 'transform/opacity'}
    first = {'layer': duplicate_first['layer'], 'path': 'transform/opacity'}
    second_control = {'layer': duplicate_second['layer'], 'path': 'transform/opacity'}
    _, _, first_link, first_state, second_link, second_state, _ = run('effectcraft', [
        _tool('set_property', **first, value=20), _tool('set_property', **second_control, value=80),
        _command('prop.pickWhip', **duplicate_prop, target=first), _tool('get_property', **duplicate_prop, time=.5),
        _command('prop.pickWhip', **duplicate_prop, target=second_control),
        _tool('get_property', **duplicate_prop, time=.5), _tool('save_project', path=str(duplicates)),
    ], duplicates)
    duplicate_state, duplicate_errors, duplicate_frame = run('effectcraft', [
        _tool('get_property', **duplicate_prop, time=.5), _command('expr.errors', time=.5),
        _tool('render_frame', time=.5, transparent=True),
    ], duplicates)
    duplicate_alpha = _rgba(duplicate_frame).getpixel((40, 48))[3]
    _require(first_link == 'thisComp.layer("Control").transform.opacity'
             and second_link == 'thisComp.layer("Control 2").transform.opacity'
             and [first_state['evaluated'], second_state['evaluated'], duplicate_state['evaluated']] == [20, 80, 80]
             and duplicate_state['expression'] == second_link and duplicate_errors['count'] == 0
             and duplicate_alpha == 204, 'Pick whip linked the wrong renamed duplicate layer')

    a = {'layer': 'A', 'path': 'transform/opacity'}
    b = {'layer': 'B', 'path': 'transform/opacity'}
    run('effectcraft', [
        _command('comp.new', name='Cycle', width=160, height=96, frameRate=8, duration=2),
        _command('layer.newShape', name='A', kind='rect', size=[24, 20], position=[40, 48]),
        _command('layer.newShape', name='B', kind='rect', size=[24, 20], position=[120, 48]),
        _tool('set_property', **a, value=20), _tool('set_property', **b, value=80),
        _command('prop.setExpression', **a, expression='thisComp.layer("B").transform.opacity + 5'),
        _command('prop.setExpression', **b, expression='thisComp.layer("A").transform.opacity + 10'),
        _tool('save_project', path=str(cyclic)),
    ])
    cycle_errors, cycle_a, cycle_b, cycle_frame, _, after_errors, after_a, after_b, after_frame = run('effectcraft', [
        _command('expr.errors', time=.5), _tool('get_property', **a, time=.5),
        _tool('get_property', **b, time=.5), _tool('render_frame', time=.5, transparent=True),
        _command('layer.expressions', layers=['B'], enabled=False), _command('expr.errors', time=.5),
        _tool('get_property', **a, time=.5), _tool('get_property', **b, time=.5),
        _tool('render_frame', time=.5, transparent=True),
    ], cyclic)
    cycle_values = [cycle_a['evaluated'], cycle_b['evaluated']]
    after_values = [after_a['evaluated'], after_b['evaluated']]
    cycle_pixels = [[_rgba(frame).getpixel((x, 48))[3] for x in (40, 120)]
                    for frame in (cycle_frame, after_frame)]
    _require(all(abs(pixel - value * 255 / 100) <= 1 for pixels, values in
                 zip(cycle_pixels, (cycle_values, after_values)) for pixel, value in zip(pixels, values)),
             'Cycle inspection values do not match rendered opacity')

    (_, clean, fixed_frame, _, undone_errors, undone_state, undone_frame,
     _, redone_errors, redone_frame, _) = run('effectcraft', [
        _command('prop.setExpression', **prop, expression=expression),
        _command('expr.errors', time=.5), _tool('render_frame', time=.5, transparent=True),
        _tool('undo'), _command('expr.errors', time=.5), _tool('get_property', **prop, time=.5),
        _tool('render_frame', time=.5, transparent=True), _tool('redo'),
        _command('expr.errors', time=.5), _tool('render_frame', time=.5, transparent=True),
        _tool('save_project', path=str(repaired)),
    ], broken)
    history_alpha = [_rgba(frame).getpixel((80, 48))[3] for frame in (fixed_frame, undone_frame, redone_frame)]
    _require([clean['count'], undone_errors['count'], redone_errors['count']] == [0, 1, 0]
             and undone_state['expression'] == bad_expression and history_alpha == [128, 255, 128],
             'Undo and redo did not restore the broken and repaired expressions')
    times = (0, .5, 1)
    calls = [_tool('get_property', **prop, time=t) for t in times]
    frames = [_tool('render_frame', time=t, transparent=True) for t in times]
    reopened = run('effectcraft', [*calls, _command('expr.errors', time=.5), *frames], repaired)
    states, clean = reopened[:3], reopened[3]
    images = [_rgba(frame) for frame in reopened[4:]]
    alpha = [image.getpixel((80, 48))[3] for image in images]
    _require(clean['count'] == 0 and all(state['expression'] == expression for state in states)
             and [state['evaluated'] for state in states] == [20, 50, 80]
             and alpha == [51, 128, 204], 'Reopened repaired expression did not produce the expected pixels')

    toggled, _, = run('effectcraft', [
        _command('layer.expressions', layers=['Badge'], enabled=False),
        _tool('save_project', path=str(disabled)),
    ], repaired)
    disabled_state, disabled_frame = run('effectcraft', [
        _tool('get_property', **prop, time=.5), _tool('render_frame', time=.5, transparent=True),
    ], disabled)
    disabled_image = _rgba(disabled_frame)
    disabled_alpha = disabled_image.getpixel((80, 48))[3]
    _require(toggled['expressions'] == 1 and disabled_state['expression'] == expression
             and disabled_alpha == 255, 'Disabled expression was lost or still affected pixels after reopening')
    enabled, frame = run('effectcraft', [
        _command('layer.expressions', layers=['Badge'], enabled=True),
        _tool('render_frame', time=.5, transparent=True),
    ], disabled)
    enabled_image = _rgba(frame)
    _require(enabled['expressions'] == 1 and enabled_image.getpixel((80, 48))[3] == 128,
             'Re-enabled expression did not restore the evaluated pixels')
    for i, image in enumerate(images):
        image.save(root / f'repaired-{i}.png')
    disabled_image.save(root / 'disabled.png')
    enabled_image.save(root / 'reenabled.png')
    return {'status': 'passed', 'version': state['app']['version'], 'menu_categories': len(menu),
            'error': reopened_errors['errors'][0],
            'disabled_error_count': suppressed['count'], 'reenabled_error_count': restored['count'],
            'other_comp_error_count': other_errors['count'],
            'multiple_error_counts': [both_errors['count'], remaining['count'], saved_errors['count'],
                                      fully_clean['count']], 'multiple_repaired_alpha': repaired_pixels,
            'syntax_repair_reopened_errors': reopened_clean['count'],
            'syntax_repair_reopened_alpha': reopened_pixels,
            'revealed_error_counts': [len(revealed['errors']), len(revealed_after['errors'])],
            'timed_error_counts': [report['count'] for report in timed_errors],
            'timed_alpha': timed_alpha,
            'linked_alpha': linked_alpha,
            'pick_whip_expression': pick_expression,
            'renamed_link_error_count': reopened_rename_errors['count'], 'renamed_relinked_alpha': renamed_alpha,
            'name_reuse_diagnostic': {'errors': reuse_errors['count'], 'evaluated': reused_state['evaluated'],
                                      'original_target': original_state['evaluated'], 'alpha': reused_alpha,
                                      'silent_retarget': silent_retarget, 'restored_alpha': restored_alpha,
                                      'warning': ('A reused layer name silently redirected the expression; '
                                                  'relink to the intended layer after renaming.'
                                                  if silent_retarget else None)},
            'copied_expression_alpha': copy_alpha,
            'copied_expression_disabled_alpha': copy_disabled_alpha,
            'pick_whip_dimension_alpha': dimension_alpha,
            'pick_whip_effect_alpha': effect_alpha,
            'quoted_unicode_link_alpha': named_alpha,
            'duplicate_name_links': [first_link, second_link], 'duplicate_name_alpha': duplicate_alpha,
            'cycle_diagnostic': {'errors': cycle_errors['count'], 'evaluated': cycle_values,
                                 'after_disabling_b_errors': after_errors['count'],
                                 'after_disabling_b_evaluated': after_values, 'alpha': cycle_pixels,
                                 'warning': ('The cyclic expressions produced no reported error; '
                                             'a clean error report does not prove references are acyclic.'
                                             if cycle_errors['count'] == 0 else None)},
            'repaired_expression': expression, 'times': list(times), 'reopened_alpha': alpha,
            'undo_redo_error_counts': [clean['count'], undone_errors['count'], redone_errors['count']],
            'undo_redo_alpha': history_alpha,
            'disabled_alpha': disabled_alpha, 'reenabled_alpha': 128,
            'broken_project': str(broken), 'repaired_project': str(repaired),
            'disabled_project': str(disabled)}
