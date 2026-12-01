"""Verify project cleanup keeps nested dependencies and preserves external media."""
from PIL import Image

from craft_session_cases import _png, _text_json, headless_session
from effectcraft_native_cases import _require
from file_hash import sha256
import runtime_core as core


def verify(call, root):
    root.mkdir()
    media = root / 'media'
    media.mkdir()
    images = [media / name for name in ('keep.png', 'unused.png', 'other.png')]
    for path, color in zip(images, ('red', 'blue', 'green'), strict=True):
        Image.new('RGB', (64, 64), color).save(path)
    hashes = {path.name: sha256(path) for path in images}
    dimensions = dict(width=64, height=64, frameRate=24, duration=1)

    def command(native, name, /, **params):
        return _text_json(native('execute_command', command=name, params=params))

    def save(native, filename):
        path = root / filename
        reply = _text_json(native('save_project', path=str(path)))
        _require(not reply['dirty'], f'Could not save {filename}')
        return path, {int(key): row for key, row in core.read_json(path)['items'].items()}

    def sources(items, comp):
        return {layer['source']['item'] for layer in items[comp]['kind']['layers']}

    def preview(native, comp, filename):
        with _png(native('render_frame', comp=comp, time=0, transparent=True), root / filename) as image:
            return image.convert('RGBA').tobytes()

    with headless_session(call, 'effectcraft') as native:
        imported = command(native, 'file.import', paths=[str(path) for path in images])
        duplicate = command(native, 'file.import', paths=[str(images[0])])
        _require(not imported['errors'] and not duplicate['errors'], 'Failed to import the cleanup fixture')
        keep, unused, other_source = imported['items']
        dup, = duplicate['items']
        nested = command(native, 'comp.new', name='Nested', **dimensions)['comp']
        command(native, 'layer.addItem', item=keep)
        parent = command(native, 'comp.new', name='Parent', **dimensions)['comp']
        command(native, 'layer.addItem', item=nested)
        command(native, 'layer.addItem', item=dup)
        other = command(native, 'comp.new', name='Other', **dimensions)['comp']
        command(native, 'layer.addItem', item=other_source)
        original, items = save(native, 'original.ecproj')
        _require(set(items) == {keep, unused, other_source, dup, nested, parent, other}
                 and sources(items, nested) == {keep} and sources(items, parent) == {nested, dup},
                 'Wrong dependencies in the original cleanup fixture')
        original_digest = sha256(original)
        before_pixels = preview(native, parent, 'before.png')

        merged = command(native, 'file.consolidateFootage')
        _, merged_items = save(native, 'consolidated.ecproj')
        _require(merged['removed'] == 1 and set(merged_items) == set(items) - {dup}
                 and sources(merged_items, parent) == {nested, keep},
                 'Consolidating duplicate footage did not transfer its references')
        removed = command(native, 'file.removeUnusedFootage')
        _, used = save(native, 'used.ecproj')
        _require(removed['removed'] == 1 and set(used) == set(merged_items) - {unused}
                 and sources(used, other) == {other_source}, 'Removing unused footage removed a used item')
        _require(command(native, 'project.select', items=[parent]) == [parent], 'Could not select the parent comp')
        reduced = command(native, 'file.reduceProject')
        project, items = save(native, 'reduced.ecproj')
        _require(reduced['removed'] == 2 and set(items) == {keep, nested, parent}
                 and sources(items, parent) == {keep, nested} and sources(items, nested) == {keep},
                 'Reducing to the selected comp lost a transitive dependency')
    with headless_session(call, 'effectcraft', project) as native:
        used_in = command(native, 'project.usedIn', item=keep)
        nested_in = command(native, 'project.usedIn', item=nested)
        _require({comp['id'] for comp in used_in['comps']} == {parent, nested}
                 and {comp['id'] for comp in nested_in['comps']} == {parent},
                 'Reopened project lost a retained dependency')
        after_pixels = preview(native, parent, 'after.png')
    _require(after_pixels == before_pixels and after_pixels[:4] == bytes((255, 0, 0, 255)),
             'Reduced project changed the rendered parent composition')
    _require(hashes == {path.name: sha256(path) for path in images} and sha256(original) == original_digest,
             'Cleanup changed an original file')
    return {'status': 'passed', 'retained': [keep, nested, parent], 'consolidated_count': merged['removed'],
            'unused_count': removed['removed'], 'reduced_count': reduced['removed'], 'media_sha256': hashes,
            'reopened_footage_references': used_in['count'], 'reopened_nested_references': nested_in['count'],
            'preview_pixel_exact': True, 'saved_sha256': sha256(project)}
