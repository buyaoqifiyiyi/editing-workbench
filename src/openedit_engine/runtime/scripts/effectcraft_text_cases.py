"""Exercise EffectCraft 0.26.0 native text.* editing, font and animator workflows.

``verify(call, root)`` drives the real headless EffectCraft MCP batch runner injected
by the caller. ``call(calls, project=None)`` returns the ordered native results and
starts a fresh session, so every editing session lives inside one batch and persisted
state is checked by reopening the saved project with ``project=``.

Font and variable-axis evidence is selected from the installed font catalog at run
time: a Latin family whose weight actually changes the rendered glyphs, and a variable
family exposing a usable ``wght`` axis. When no installed font can provide that evidence
the corresponding case records a skip and the suite continues; a native command failure
still raises so upstream incompatibility is never mistaken for a missing font.
"""

from pathlib import Path

from PIL import Image

import file_hash


COMP = 'Text Check'
LAYER = {'comp': COMP, 'layer': 'Caption'}
SOURCE = {**LAYER, 'path': 'text/sourceText'}
ANIMATOR = {**LAYER, 'path': 'text/animators/#1/properties/position'}
SELECTOR = {**LAYER, 'path': 'text/animators/#1/selectors/#1/start'}


def _tool(name, /, **arguments):
    return {'tool': name, 'arguments': arguments}


def _command(command, **params):
    return _tool('execute_command', command=command, params=params)


def _require(condition, message):
    if not condition:
        raise AssertionError(message)


def _render(root, name, time=0):
    return _tool('render_frame', comp=COMP, time=time, max_side=0, transparent=True,
                 inline=False, path=str(root / name))


def _bbox(path):
    with Image.open(path) as image:
        return image.getchannel('A').getbbox()


def _pixels(path):
    with Image.open(path) as image:
        return image.size, image.convert('RGBA').tobytes()


def _bold_style(styles):
    if 'Bold' in styles:
        return 'Bold'
    return next((style for style in styles if 'Bold' in style), None)


def _regular_style(styles):
    return 'Regular' if 'Regular' in styles else (styles[0] if styles else None)


def _editing(call, root):
    """Create editable text, move the caret across positions, edit, undo and reopen."""
    created, layer, entered, word, end, extended, selected, inserted, hello, reset_sel, reset, \
        start, word_sel, deleted_back, beta, deleted_word, gamma, saved = call([
            _command('comp.new', name=COMP, width=320, height=180, frameRate=24, duration=2),
            _command('layer.newText', name=LAYER['layer'], text='Hello World', position=[160, 90],
                     size=40, fill='#FFFFFF', edit=True),
            _command('text.edit', layer=LAYER['layer'], select=[0, 0]),
            _command('text.moveCaret', to='wordRight'),
            _command('text.moveCaret', to='end'),
            _command('text.moveCaret', to='left', extend=True),
            _command('text.setSelection', start=6, end=11),
            _command('text.insert', text='EC'),
            _tool('get_property', **SOURCE),
            _command('text.setSelection', start=0, end=8),
            _command('text.insert', text='alpha beta gamma'),
            _command('text.moveCaret', to='start'),
            _command('text.moveCaret', to='wordRight', extend=True),
            _command('text.delete', direction='backward'),
            _tool('get_property', **SOURCE),
            _command('text.delete', direction='forward', word=True),
            _tool('get_property', **SOURCE),
            _tool('save_project', path=str(root / 'phase1.ecproj')),
        ])
    _require(created['comp'] and layer['layer'], 'Text composition or layer was not created')
    _require((entered['anchor'], entered['caret']) == (0, 0), 'text.edit select:[0,0] did not place the caret')
    _require(word['caret'] == 5 and end['caret'] == 11, 'wordRight/end caret positions differ')
    _require((extended['anchor'], extended['caret']) == (11, 10), 'extend:left did not anchor the selection')
    _require((selected['anchor'], selected['caret']) == (6, 11) and inserted['caret'] == 8,
             'Selection replacement caret differs')
    _require(hello['value'] == 'Hello EC', 'Inserting over the selection did not replace it')
    _require(reset['caret'] == 16 and (word_sel['anchor'], word_sel['caret']) == (0, 5),
             'Reset text or word selection differs')
    _require(beta['value'] == ' beta gamma' and gamma['value'] == ' gamma',
             'Backward selection delete or forward word delete differs')
    _require(saved['dirty'] is False, 'Phase 1 save left a dirty project')

    reopened_gamma, entered2, surrounded, gmma, ranged, ma, ins_x, ins_y, merged, undone, final, \
        ended, after_end, frame, saved2 = call([
            _tool('get_property', **SOURCE),
            _command('text.edit', layer=LAYER['layer'], select=[0, 2]),
            _command('text.deleteSurrounding', before=0, after=1),
            _tool('get_property', **SOURCE),
            _command('text.delete', range=[1, 3]),
            _tool('get_property', **SOURCE),
            _command('text.insert', text='X', merge=True),
            _command('text.insert', text='Y', merge=True),
            _tool('get_property', **SOURCE),
            _tool('undo'),
            _tool('get_property', **SOURCE),
            _command('text.endEdit'),
            _tool('get_property', **SOURCE),
            _render(root, 'edit.png'),
            _tool('save_project', path=str(root / 'edit.ecproj')),
        ], project=root / 'phase1.ecproj')
    _require(reopened_gamma['value'] == ' gamma', 'Edited text did not survive the first reopen')
    _require((surrounded['anchor'], surrounded['caret']) == (0, 2) and gmma['value'] == ' gmma',
             'deleteSurrounding did not keep the selection while deleting after it')
    _require(ranged['caret'] == 1 and ma['value'] == ' ma', 'Range delete differs')
    _require(merged['value'] == ' XYma' and undone['steps'] == 1 and final['value'] == ' Xma',
             'Merged inserts did not undo as one edit')
    _require(after_end['value'] == ' Xma', 'endEdit changed the source text')
    _require(frame['width'] == 320 and frame['height'] == 180, 'Edit frame dimensions differ')

    persisted, reopen_frame = call([
        _tool('get_property', **SOURCE),
        _render(root, 'reopen-edit.png'),
    ], project=root / 'edit.ecproj')
    _require(persisted['value'] == ' Xma', 'Final edited text did not persist')
    _require(_pixels(root / 'reopen-edit.png') == _pixels(root / 'edit.png'),
             'Reopened session rendered the edited text differently')
    return {
        'project': str(root / 'edit.ecproj'), 'sha256': file_hash.sha256(root / 'edit.ecproj'),
        'final_text': persisted['value'], 'edit_png': str(root / 'edit.png'),
        'caret_trace': {'word_right': word['caret'], 'end': end['caret'],
                        'extend_left': [extended['anchor'], extended['caret']],
                        'word_select': [word_sel['anchor'], word_sel['caret']]},
        'merged_undo_steps': undone['steps'], 'reopen_pixel_match': True,
    }


def _selection_all_form(call, project):
    """Record whether the documented ``select:'all'`` form is actually accepted."""
    try:
        call([_command('text.edit', layer=LAYER['layer'], select=[0, 0]),
              _command('text.setSelection', select='all')], project=project)
        return 'accepted'
    except Exception as exc:
        message = str(exc)
        if 'text.setSelection' in message and 'unknown parameter' in message:
            return f'rejected: {message}'
        raise


def _select_all_alternative(call, root):
    """Prove the working select-all path: ``text.edit select:'all'`` on multibyte text.

    Reads the selection back by character index and replaces the whole selection, so a
    four-character Chinese+emoji string selects 0..4 and is fully replaced.
    """
    text = '中文🙂A'
    created, layer, entered, before, inserted, after = call([
        _command('comp.new', name=COMP, width=320, height=180, frameRate=24, duration=2),
        _command('layer.newText', name=LAYER['layer'], text=text, position=[160, 90],
                 size=40, fill='#FFFFFF', edit=True),
        _command('text.edit', layer=LAYER['layer'], select='all'),
        _tool('get_property', **SOURCE),
        _command('text.insert', text='OK'),
        _tool('get_property', **SOURCE),
    ])
    _require((entered['start'], entered['end']) == (0, 4)
             and (entered['anchor'], entered['caret']) == (0, 4),
             'text.edit select:all did not select the four characters by index')
    _require(before['value'] == text and after['value'] == 'OK',
             'Select-all replacement did not replace the whole multibyte text')
    return {'text': text, 'characters': 4, 'selection': [entered['start'], entered['end']],
            'anchor_caret': [entered['anchor'], entered['caret']], 'replaced_text': after['value']}


def verify_unicode_selection(call, root):
    """Exercise code-point selection and byte-count deletion as one native editing session."""
    text = 'e\u0301甲🙂乙é丙'
    saved = root / 'unicode-selection.ecproj'
    _, _, selected, extended, _, normalized, _, surrounded, deleted, _ = call([
        _command('comp.new', name=COMP, width=320, height=180, frameRate=24, duration=2),
        _command('layer.newText', name=LAYER['layer'], text=text, position=[160, 90], size=40, edit=True),
        _command('text.edit', layer=LAYER['layer'], select=[2, 1]),
        _command('text.moveCaret', to='left', extend=True),
        _command('text.insert', text='é'),
        _tool('get_property', **SOURCE),
        _command('text.setSelection', start=3, end=4),
        _command('text.deleteSurrounding', before=4, after=2, bytes=True),
        _tool('get_property', **SOURCE),
        _tool('save_project', path=str(saved)),
    ])
    _require((selected['anchor'], selected['caret']) == (2, 1)
             and (extended['anchor'], extended['caret']) == (2, 0)
             and normalized['value'] == 'é甲🙂乙é丙',
             'Combining mark did not occupy its own selection position')
    _require((surrounded['anchor'], surrounded['caret']) == (2, 3) and deleted['value'] == 'é甲乙丙',
             'Byte-count deletion split a multibyte character or lost the selected character')
    reopened, = call([_tool('get_property', **SOURCE)], project=saved)
    _require(reopened['value'] == deleted['value'], 'Unicode edit did not survive project reopening')
    return {'original': text, 'after_replacement': normalized['value'], 'after_delete': reopened['value'],
            'selected_range_after_delete': [surrounded['anchor'], surrounded['caret']]}


def _font_switch(call, root, edit_project, families):
    """Pick an installed family whose bold weight visibly changes the Latin glyphs."""
    original = _pixels(root / 'edit.png')
    tried = []
    for family in families:
        bold = _bold_style(family.get('styles') or [])
        if not bold:
            continue
        name = family['family']
        restyled, features, frame, saved = call([
            _command('layer.setText', layer=LAYER['layer'], font=name, style=bold),
            _command('text.fontFeatures', font=name, style=bold),
            _render(root, 'font.png'),
            _tool('save_project', path=str(root / 'styled.ecproj')),
        ], project=edit_project)
        tried.append(name)
        if features['missing']:
            continue
        if _pixels(root / 'font.png') != original:
            return {'family': name, 'style': bold, 'project': str(root / 'styled.ecproj'),
                    'font_png': str(root / 'font.png'), 'font_features': len(features['features']),
                    'candidates_tried': tried}
    return {'skipped': 'No installed font family changed the rendered Latin glyphs',
            'candidates_tried': tried}


def _animator(call, root, base_project, base_png):
    """Drive an animator range selector, then remove animators and restore the frame."""
    added, position, selector_added, anim_frame, selector_start, removed, removed_frame, saved = call([
        _command('layer.addTextAnimator', layer=LAYER['layer'], properties=['position'], name='Rise'),
        _tool('set_property', **ANIMATOR, value=[0, -30]),
        _command('text.addSelector', layer=LAYER['layer'], animator=1, kind='range'),
        _render(root, 'anim.png'),
        _tool('get_property', **SELECTOR),
        _command('text.removeAllAnimators', layers=[LAYER['layer']]),
        _render(root, 'removed.png'),
        _tool('save_project', path=str(root / 'animated.ecproj')),
    ], project=base_project)
    _require(position['value'][:2] == [0, -30] and selector_start['value'] == 0,
             'Animator position or range selector start differs')
    base_box, anim_box = _bbox(base_png), _bbox(root / 'anim.png')
    _require(anim_box[1] == base_box[1] - 30 and anim_box[3] == base_box[3] - 30,
             'Range selector did not shift the glyphs by the animator position')
    _require(_pixels(root / 'removed.png') == _pixels(base_png),
             'removeAllAnimators did not restore the unanimated frame')
    return {'project': str(root / 'animated.ecproj'), 'animator_uid': added['animator'],
            'selector_uid': selector_added['selector'], 'base_bbox': base_box,
            'animator_bbox': anim_box, 'removed_restores_pixels': True}


def _variable_font(call, root, base_project, variable_families):
    """Select an installed variable family and drive a real wght axis to a new weight."""
    tried = []
    for family in variable_families:
        name = family['family']
        regular = _regular_style(family.get('styles') or [])
        params = {'layer': LAYER['layer'], 'font': name}
        if regular:
            params['style'] = regular
        set_font, axes, default_frame = call([
            _command('layer.setText', **params),
            _command('text.animatorFontAxes', layer=LAYER['layer']),
            _render(root, 'var-default.png'),
        ], project=base_project)
        tried.append(name)
        axis = next((a for a in axes.get('axes', []) if a['tag'] == 'wght' and a['max'] > a['min']), None)
        if axis is None:
            continue
        bold_set, bold_frame, saved = call([
            _command('layer.setText', variations={axis['tag']: axis['max']}, **params),
            _render(root, 'var-bold.png'),
            _tool('save_project', path=str(root / 'variable.ecproj')),
        ], project=base_project)
        if _pixels(root / 'var-bold.png') != _pixels(root / 'var-default.png'):
            return {'family': name, 'project': str(root / 'variable.ecproj'),
                    'axis': {'tag': axis['tag'], 'min': axis['min'], 'max': axis['max']},
                    'axes_listed': [a['tag'] for a in axes['axes']],
                    'default_bbox': _bbox(root / 'var-default.png'),
                    'bold_bbox': _bbox(root / 'var-bold.png'),
                    'axis_pixel_change': True, 'candidates_tried': tried}
    return {'skipped': 'No installed variable font produced wght-axis pixel evidence',
            'candidates_tried': tried}


def _presets(call, root, base_project, preset_ids):
    """Apply a text preset, prove it animates over time, and reopen the saved result."""
    _require('typewriter' in preset_ids, 'Typewriter preset missing from text.presets')
    applied, empty, partial, saved = call([
        _command('layer.applyTextPreset', layer=LAYER['layer'], preset='typewriter'),
        _render(root, 'preset0.png', time=0),
        _render(root, 'preset1.png', time=1.5),
        _tool('save_project', path=str(root / 'final.ecproj')),
    ], project=base_project)
    _require(applied['animators'], 'Typewriter preset added no animators')
    _require(_bbox(root / 'preset0.png') is None, 'Typewriter preset showed glyphs at time 0')
    _require(_bbox(root / 'preset1.png') is not None, 'Typewriter preset revealed no glyphs by 1.5s')
    digest = file_hash.sha256(root / 'final.ecproj')
    persisted, reopen = call([
        _tool('get_property', **SOURCE),
        _render(root, 'reopen-final.png', time=1.5),
    ], project=root / 'final.ecproj')
    _require(persisted['value'] == ' Xma', 'Preset project lost the edited text')
    _require(_pixels(root / 'reopen-final.png') == _pixels(root / 'preset1.png'),
             'Reopened preset rendered differently at the same time')
    _require(file_hash.sha256(root / 'final.ecproj') == digest, 'Readback changed the saved project')
    return {'project': str(root / 'final.ecproj'), 'sha256': digest, 'presets': preset_ids,
            'preset0_bbox': _bbox(root / 'preset0.png'), 'preset1_bbox': _bbox(root / 'preset1.png'),
            'reopen_pixel_match': True}


def verify(call, root) -> dict:
    """Return text.* workflow evidence from the real native runner, or raise on failure."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    editing = _editing(call, root)
    alternative = _select_all_alternative(call, root)
    all_fonts, var_fonts, presets, anim_props = call([
        _command('text.fonts'),
        _command('text.fonts', variable=True),
        _command('text.presets'),
        _command('text.animatorProperties'),
    ])
    _require(any(p['property'] == 'position' for p in anim_props), 'Position animator property unavailable')
    preset_ids = [preset['id'] for preset in presets]

    font = _font_switch(call, root, Path(editing['project']), all_fonts['families'])
    base_project = Path(font.get('project', editing['project']))
    base_png = Path(font.get('font_png', editing['edit_png']))
    animator = _animator(call, root, base_project, base_png)
    variable = _variable_font(call, root, Path(animator['project']), var_fonts['families'])
    preset_base = Path(variable.get('project', animator['project']))
    presets_evidence = _presets(call, root, preset_base, preset_ids)
    return {
        'status': 'passed', 'backend': 'effectcraft', 'work_dir': str(root),
        'editing': editing, 'select_all_alternative': alternative, 'font_switch': font, 'animator': animator,
        'variable_font': variable, 'presets': presets_evidence, 'unicode_selection': verify_unicode_selection(call, root),
        'findings': {'text_setSelection_select_all_form': _selection_all_form(call, Path(editing['project']))},
    }
