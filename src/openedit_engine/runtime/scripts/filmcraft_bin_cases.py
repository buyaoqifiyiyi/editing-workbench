"""Exercise nested media bins through the public FilmCraft command interface."""
from file_hash import sha256
from filmcraft_native_cases import _call, _command, _require


def verify(job, work, source, item_ids):
    project = work / 'bin-edits.fcproj'
    prior_hash = sha256(source)
    def use_bin(step, field, source_step):
        return {**step, 'bindings': [{'from': [source_step, 'bin'], 'to': ['params', field]}]}

    original, parent, child, nested, renamed, moved, tree, _ = job([
        _call('project_inspect'), _command('file.newBin', name='素材总箱'),
        use_bin(_command('file.newBin', name='粗选', parent=None), 'parent', 2),
        _call('project_inspect'),
        use_bin(_command('project.renameBin', bin=None, name='精选'), 'bin', 3),
        use_bin(_command('project.moveToBin', items=list(item_ids), bin=None), 'bin', 3),
        _call('project_inspect'), _command('file.saveAs', path=str(project)),
    ], source)
    parent_id = parent['bin']
    media = [row for row in original['root']['children'] if row.get('item') in item_ids]
    _require([row['item'] for row in media] == list(item_ids), 'Source tree lost the imported media')

    child_id = child['bin']
    parent_node, = [node for node in nested['root']['children'] if node.get('id') == parent_id]
    child_node, = parent_node['children']
    _require(parent_node['name'] == '素材总箱' and child_node['id'] == child_id
             and child_node['name'] == '粗选' and not child_node['children'],
             'New bin did not nest under its parent')
    _require(renamed['bin'] == child_id and renamed['name'] == '精选' and moved['moved'] == len(item_ids),
             'Bin rename or media move reported the wrong target')
    children = tree['root']['children']
    bins = [node for node in children if 'children' in node]
    _require(len(bins) == 1 and bins[0]['id'] == parent_id and bins[0]['name'] == '素材总箱',
             'Rename or move disturbed the parent bin')
    stored = bins[0]['children']
    _require(len(stored) == 1 and stored[0]['id'] == child_id and stored[0]['name'] == '精选'
             and stored[0]['children'] == media
             and all(row.get('item') not in item_ids for row in children),
             'Moved media did not land intact in the renamed nested bin')
    reopened, = job([_call('project_inspect')], project)
    _require(reopened['root']['children'] == children
             and reopened['activeSequence'] == tree['activeSequence']
             and sha256(source) == prior_hash,
             'Reopened bins differ from the saved tree or the source project changed')
    return {'project': str(project), 'parent_bin': parent_id, 'child_bin': child_id,
            'renamed_to': '精选', 'moved_items': list(item_ids), 'source_unchanged': True}
