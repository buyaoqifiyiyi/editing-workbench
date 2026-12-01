"""Keep a native project copy for an opted-in headless FilmCraft session."""
import asyncio
import json
from pathlib import Path
import re

import anyio
from mcp import MCPError


def _project_state(reply):
    content = next((item.text for item in reply.content if item.type == 'text'), '')
    if reply.is_error:
        raise ValueError(f'FilmCraft could not inspect the project: {content}')
    state = json.loads(content)
    if not isinstance(state, dict) or type(state.get('revision')) is not int or type(state.get('dirty')) is not bool:
        raise ValueError('FilmCraft did not report a project revision and dirty state')
    return state


class FilmCraftRecovery:
    def __init__(self, state_dir, session_id):
        root = Path(state_dir) / 'craft-recovery' / 'filmcraft'
        self.path = root / session_id / 'snapshot.fcproj'
        self.revision = None
        self.error = None
        self.previous = []
        candidates = []
        for path in root.glob('*/snapshot.fcproj'):
            if not re.fullmatch(r'[0-9a-f]{32}', path.parent.name) or path == self.path or path.resolve() != path:
                continue
            try:
                if path.is_file():
                    candidates.append((path.stat().st_mtime_ns, path))
            except FileNotFoundError:
                continue
        for _, path in sorted(candidates, reverse=True)[:5]:
            self.previous.append({'session_id': path.parent.name, 'autosave': str(path)})

    def status(self):
        return {'enabled': True, 'folder': str(self.path.parent),
                'latestPath': str(self.path) if self.revision is not None else None,
                'previousSessions': self.previous, 'error': self.error}

    async def after_call(self, client, tool, reply):
        inspection = tool == 'project_inspect' and not reply.is_error
        state = None
        try:
            async with asyncio.timeout(30):
                state = _project_state(reply if inspection else await client.call_tool('project_inspect', {}))
                revision = state['revision']
                if state['dirty'] and (revision != self.revision or not self.path.is_file()):
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    saved = await client.call_tool('command_run', {
                        'id': 'file.saveCopy', 'params': {'path': str(self.path)},
                    })
                    if saved.is_error or not self.path.is_file():
                        detail = next((item.text for item in saved.content if item.type == 'text'), 'no project copy')
                        raise ValueError(f'FilmCraft could not write a recovery copy: {detail}')
                    self.revision = revision
                self.error = None
        except (OSError, ValueError, MCPError, anyio.ClosedResourceError, anyio.BrokenResourceError) as exc:
            self.error = str(exc) or 'Could not confirm the FilmCraft recovery checkpoint'

        status = self.status()
        reply.meta = {**(reply.meta or {}), 'filmcraftAutoSave': status}
        if inspection and state is not None:
            state['autosave'] = status
            next(item for item in reply.content if item.type == 'text').text = json.dumps(state, ensure_ascii=False)
            if reply.structured_content is not None:
                reply.structured_content = state
