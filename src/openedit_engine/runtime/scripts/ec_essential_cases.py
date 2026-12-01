"""Author, package and revise a graphics template through public EffectCraft commands."""
from PIL import Image

from effectcraft_native_cases import _command, _require, _tool
from ec_precomp_cases import _rgba
from file_hash import sha256


def verify(run, root):
    root.mkdir()
    media, alternative = root / 'badge.png', root / 'blue.png'
    for path, color in [(media, '#ffaa22'), (alternative, '#3355ee')]:
        Image.new('RGBA', (40, 24), color).save(path)
    author, template = root / 'author.ecproj', root / '角标.ectemplate'
    parent, variant, pushed = (root / (s + '.ecproj') for s in ('parent', 'variant', 'pushed'))

    def e(name, /, **params):
        return _command('essential.' + name, **params)

    def save(path):
        return _tool('save_project', path=str(path))

    def ec(steps, project=None):
        return run('effectcraft', steps, project)

    def frame(comp):
        return _tool('render_frame', comp=comp, time=0, transparent=True)

    def center(reply):
        image = _rgba(reply)
        return image.getpixel((image.width // 2, image.height // 2))

    _, primary, named, supported, solo, group, _ = ec([
        _command('file.import', paths=[str(media)], newComp=True), e('setPrimary', comp='badge'),
        e('setName', comp='badge', name='角标'), e('canAdd', layer='#1', path='transform/opacity'),
        e('soloSupported', on=True), e('addGroup', name='样式'), save(author)])
    _require(primary['comp'] == named['comp'] and named['name'] == '角标' and supported == {'ok': True, 'type': 'slider'}
             and solo['on'], 'Template primary, name or supported property differs')
    group = group['control']
    comment, prop, replace, twin, _ = ec([
        e('addComment', group=group, text='替换图案'), e('addProperty', layer='#1', path='transform/opacity',
            group=group, name='强度'), e('addMedia', layer='#1', name='图案'),
        _command('layer.newNull', name='Twin'), save(author)], author)
    opacity, = prop['controls']
    layer = twin['layer']
    mirror, linked, state, _, unlinked, _, _, _, organized, exported, manifest = ec([
        e('addMirror', control=opacity, name='镜像'),
        e('linkProperty', control=opacity, layer=layer, path='transform/opacity'), e('list'),
        e('unlinkProperty', control=opacity, layer=layer, path='transform/opacity'), e('list'),
        e('rename', control=opacity, name='透明度'), e('move', control=replace['control'], group=group, index=0),
        e('remove', control=comment['control']), e('list'),
        e('exportTemplate', comp='badge', path=str(template)), e('templateInfo', path=str(template))], author)
    prop = state['controls'][0]['children'][1]
    _require(prop['links'][0]['prop'] == linked['prop'] and prop['mirrors'] == [mirror['control']]
             and not unlinked['controls'][0]['children'][1]['links'], 'Control link or mirror differs')
    _require([c['name'] for c in organized['controls'][0]['children']] == ['图案', '透明度']
             and exported['controls'] == len(manifest['controls']) == 4 and manifest['name'] == '角标',
             'Final template control order, count or name differs')
    template_hash = sha256(template)
    _, instance, asset, _ = ec([
        _command('comp.new', name='广告', width=80, height=48, frameRate=24, duration=1),
        e('importTemplate', path=str(template), comp='广告', addToComp=True),
        _command('file.import', paths=[str(alternative)]), save(parent)])
    layer, source = instance['layer'], instance['comp']
    original, _, _, state, edited, _ = ec([frame('广告'), e('set', layer=layer, control='透明度', value=50),
        e('set', layer=layer, control='图案', item=asset['items'][0]), e('instance', layer=layer),
        frame('广告'), save(variant)], parent)
    ids = {c['name']: c['control'] for c in state['controls'] if c['overridden']}
    _require({'图案', '透明度'} <= ids.keys() and center(original) == (255, 170, 34, 255)
             and center(edited)[2] > 225 and center(edited)[3] == 128, 'Instance overrides not visible')
    reverted, still = ec([e('revert', layer=layer, control='图案'), frame('广告')], variant)
    wrote, state, _ = ec([e('pushToComp', layer=layer, control='透明度'), e('instance', layer=layer), save(pushed)], variant)
    master, child = ec([frame(source), frame('广告')], pushed)
    _require(reverted['reverted'] == [ids['图案']] and center(still)[0] > 240 and center(still)[3] == 128,
             'Scoped revert changed opacity or failed to restore the image')
    remaining = {c['name'] for c in state['controls'] if c['overridden']}
    _require(set(wrote['pushed']) == {ids['透明度'], ids['镜像']} and remaining == {'图案'}
             and center(master)[0] > 240 and center(master)[3] == 128 and center(child) == center(edited)
             and sha256(template) == template_hash,
             f'Scoped push: {wrote}, remaining={remaining}, master={center(master)}, child={center(child)}, edited={center(edited)}')
    return {'status': 'passed', 'template': str(template), 'variant': str(variant), 'pushed': str(pushed),
            'template_sha256': template_hash, 'original': center(original), 'overridden': center(edited),
            'reverted_media': center(still), 'master_after_push': center(master)}
