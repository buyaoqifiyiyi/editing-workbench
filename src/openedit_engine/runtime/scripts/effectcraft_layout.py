"""Align or distribute explicitly identified layers and publish an editable EC project copy."""
import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

from openedit_engine.craft_sessions import effectcraft_layout_params

from craft_rpc import CraftMcpClient
from effectcraft_backend import find_cli
from file_hash import sha256
from resume_export import publish
import runtime_core as core


def layout(project, out, layers, action, edge, to=None, comp=None):
    source, target = Path(project).resolve(strict=True), Path(out).resolve()
    if source.suffix.lower() != '.ecproj' or target.suffix.lower() != '.ecproj' or target.exists():
        raise ValueError('Supply an EffectCraft project and a new .ecproj output path')
    revision = sha256(source)
    with CraftMcpClient([find_cli(), '--project', source, 'mcp']) as client:
        if comp is not None:
            client.call_tool('execute_command', {'command': 'comp.open', 'params': {'comp': comp}})
        scene = client.call_tool('get_comp')
        params, locked = effectcraft_layout_params(scene, layers, action, edge, to)
        result = client.call_tool('execute_command', {'command': 'layer.' + action, 'params': params})
        if not set(result['moved']).issubset(params['layers']):
            raise ValueError('EffectCraft reported moving a layer outside the editable selection')
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, suffix='.ecproj', delete=False) as staging:
            pending = Path(staging.name)
        try:
            client.call_tool('save_project', {'path': str(pending)})
            if not pending.stat().st_size or sha256(source) != revision:
                raise ValueError('Empty saved project or source changed during layout')
            publish(pending, target)
        finally:
            pending.unlink(missing_ok=True)
    return {'status': 'passed', 'project': str(target), 'sha256': sha256(target), 'source_revision': revision,
            'comp': scene['id'], 'requested': layers, 'locked': locked, 'moved': result['moved']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--comp', type=int)
    parser.add_argument('--layer', dest='layers', action='append', type=int, required=True)
    parser.add_argument('--action', choices=('align', 'distribute'), required=True)
    parser.add_argument('--edge', choices=('left', 'hcenter', 'right', 'top', 'vcenter', 'bottom'), required=True)
    parser.add_argument('--to', choices=('composition', 'selection'))
    try:
        core.emit(layout(**vars(parser.parse_args())))
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
