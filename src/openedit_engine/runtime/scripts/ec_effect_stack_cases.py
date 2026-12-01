"""Verify edits to a layer's effects against rendered frames, including a pre-existing effect."""
from PIL import Image

from effectcraft_native_cases import COMP, LAYER, _command, _require, _scene, _tool
from file_hash import sha256


def _copy_and_reorder(run, target, uid, project):
    layer = target['layer']
    inspect = _tool('get_layer', **target)
    before, duplicate, _, copied, pasted, after, _, reset = run('effectcraft', [
        inspect, _command('effect.duplicate', layer=layer, effect=uid),
        _command('effect.reorder', layer=layer, effect=uid, index=1),
        _command('effect.copy', layer=layer, effects=[uid]), _command('effect.paste', layers=[layer]),
        inspect, _command('effect.reset', layer=layer, effect=uid), inspect], project)

    def stack(state):
        return next(p['children'] for p in state['properties']['children'] if p['match'] == 'effects')

    def mappings(effect):
        return {p['match']: p['value'] for p in effect['children'] if p['match'] in ('black', 'white')}

    original = stack(before)
    ordered = stack(after)
    restored = stack(reset)
    pasted_uid, = pasted['effects']
    ids = [e['uid'] for e in ordered]
    expected = [uid, *(e['uid'] for e in original if e['uid'] != uid), duplicate, pasted_uid]
    _require(ids == expected and len(set(ids)) == len(ids) and copied['effects'] == 1,
             'Duplicate, reorder or clipboard changed the wrong effect')
    edited = mappings(ordered[0])
    _require(edited == mappings(ordered[-2]) == mappings(ordered[-1]) and len(edited) == 2,
             'Copied effects lost their parameter values')
    _require([e['uid'] for e in restored] == ids and mappings(restored[0]) == {
        'black': [0, 0, 0, 1], 'white': [1, 1, 1, 1]} and
        all(mappings(e) == edited for e in restored[-2:]), 'Reset affected the wrong instance')
    return ids


def verify(run, root, inventory, *, project=None, comp=COMP, layer='Badge', time=0):
    root.mkdir()
    original_hash = sha256(project) if project else None
    seed = root / 'effect-added.ecproj'
    saved = root / 'effect-edited.ecproj'
    target = {'comp': comp, 'layer': layer}

    def frame(label):
        return _tool('render_frame', comp=comp, time=time, max_side=480, transparent=True,
                     inline=False, path=str(root / (label + '.png')))

    def pixels(label):
        with Image.open(root / (label + '.png')) as image:
            _require(image.mode == 'RGBA', f'{label}: expected RGBA')
            return image.size, image.tobytes()

    setup = [] if project else [*_scene(), _tool('add_effect', **LAYER, effect='ec.blur.gaussian',
                                                values={'blurriness': 2})]
    results = run('effectcraft', [
        *setup, inventory['plugins'], inventory['helpers'], _command('effect.list', filter='Tint'),
        frame('original'), _command('effect.apply', layers=[layer], effect='ec.color.tint'),
        _tool('save_project', path=str(seed))], project)
    plugins, helpers, effects, _, added, _ = results[-6:]
    _require(isinstance(plugins['plugins'], list) and isinstance(helpers['helpers'], list)
             and isinstance(helpers['blocked'], list), 'Effect manager inventory is incomplete')
    tint, = [effect for effect in effects if effect['id'] == 'ec.color.tint']
    _require({'black', 'white'} <= {p['id'] for p in tint['params']}, 'Tint color mappings missing')
    uid, = added['effects']
    path, = added['paths']
    swap = _command('effect.swapTintColors', layer=layer, effect=uid)
    black = {**target, 'path': path + '/black'}
    white = {**target, 'path': path + '/white'}
    green, red = [0, 1, 0, 1], [1, 0, 0, 1]
    run('effectcraft', [
        _tool('set_property', **black, value=green), _tool('set_property', **white, value=red),
        frame('edited'), _tool('save_project', path=str(saved))], seed)
    results = run('effectcraft', [
        frame('reopened'), swap, _tool('get_property', **black), _tool('get_property', **white), frame('swapped'),
        _tool('undo'), frame('restored'), _command('effect.toggle', layer=layer, effect=uid, value=False),
        frame('bypassed'), _tool('undo'), frame('enabled'), _command('effect.remove', layer=layer, effect=uid),
        frame('removed')], saved)
    _require(results[2]['value'] == red and results[3]['value'] == green, 'Tint did not swap the two properties')
    base, edited, swapped = (pixels(label) for label in ('original', 'edited', 'swapped'))
    _require(base[0] == edited[0] == swapped[0] and len({base[1], edited[1], swapped[1]}) == 3,
             'Tint edits did not produce three distinguishable frames')
    _require(all(pixels(label) == edited for label in ('reopened', 'restored', 'enabled')),
             'Reopen or undo failed to restore the edited frame')
    _require(all(pixels(label) == base for label in ('bypassed', 'removed')),
             'Bypass or removal changed the underlying frame')
    ordered = _copy_and_reorder(run, target, uid, saved)
    if project:
        _require(sha256(project) == original_hash, 'Input artwork changed on disk')
    return {'status': 'passed', 'project': str(saved), 'effect_path': path, 'uid': uid,
            'plugins': len(plugins['plugins']), 'helpers': len(helpers['helpers']),
            'original_sha256': original_hash, 'preview': str(root / 'edited.png'),
            'swap_undo': True, 'bypass_matches_original': True, 'reordered_uids': ordered}
