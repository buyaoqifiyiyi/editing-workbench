"""Own interactive native MCP processes for the lifetime of a workbench connection."""
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from mcp import Client, StdioServerParameters
from mcp_types import CallToolResult, TextContent

from .api import FILMCRAFT_SEARCH_BINS_TOOL, craft_session_command
from .filmcraft_recovery import FilmCraftRecovery
from .runtime.scripts import craft_adaptation
from .software_backends import CRAFT_DESKTOP_TOOLS


def effectcraft_layout_params(scene, layers, action, edge, to):
    if not layers or len(set(layers)) != len(layers):
        raise ValueError('Supply distinct layer IDs from the composition')
    if action == 'distribute' and to is not None:
        raise ValueError('Distribution uses the two outermost layers. Omit the alignment reference.')
    by_id = {row['id']: row for row in scene['layers']}
    unknown = [i for i in layers if i not in by_id]
    if unknown:
        raise ValueError(f"Layer IDs outside composition {scene['id']}: {unknown}")
    locked = [i for i in layers if by_id[i]['switches']['locked']]
    editable = [i for i in layers if not by_id[i]['switches']['locked']]
    minimum = 3 if action == 'distribute' else 2 if to == 'selection' else 1
    if len(editable) < minimum:
        raise ValueError(f'{action} requires {minimum} unlocked layer(s), found {len(editable)}. Locked: {locked}')
    params = {'edge': edge, 'to': to or 'composition'} if action == 'align' else {'mode': edge}
    return {**params, 'layers': editable}, locked


class CraftSession:
    def __init__(self, command, backend, mode, recovery=None):
        self.backend = backend
        self.mode = mode
        self.recovery = recovery
        self.desktop = CRAFT_DESKTOP_TOOLS[backend]
        self.client = Client(StdioServerParameters(command=command[0], args=command[1:], env=dict(os.environ)),
                             mode='legacy')
        self.ready = asyncio.get_running_loop().create_future()
        self.stop = asyncio.Event()
        self.lock = asyncio.Lock()
        self.task = asyncio.create_task(self._serve())

    async def _serve(self):
        # The SDK transport must enter and exit its task group in the same task.
        async with self.client:
            self.ready.set_result(None)
            await self.stop.wait()

    async def wait_ready(self):
        await asyncio.wait((self.ready, self.task), return_when=asyncio.FIRST_COMPLETED)
        if self.task.done():
            await self.task
            raise ValueError('Craft session ended during initialization')

    async def close(self):
        self.stop.set()
        if not self.ready.done():
            self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def search_bins(self, arguments):
        if arguments:
            raise ValueError(f"{FILMCRAFT_SEARCH_BINS_TOOL['name']} takes no arguments")
        with TemporaryDirectory(prefix='openedit-fc-search-bins-') as folder:
            snapshot = Path(folder) / 'search-bins.fcproj'
            saved = await self.client.call_tool('command_run', {'id': 'file.saveCopy', 'params': {'path': str(snapshot)}})
            if saved.is_error:
                return saved
            result = craft_adaptation.filmcraft_search_bins(snapshot)
        return CallToolResult(content=[TextContent(text=json.dumps(result, ensure_ascii=False))],
                              structured_content=result)


class CraftSessions:
    def __init__(self, state_dir=None):
        self.sessions = {}
        self.state_dir = state_dir

    async def dispatch(self, action, session_id, backend, project, tool, arguments, data_dir=None, bridge_port=None,
                       *, autosave=None):
        if action == 'open':
            if not backend or session_id is not None or tool is not None or arguments is not None:
                raise ValueError('open requires backend and accepts an optional project')
            return await self.open(backend, project, data_dir, bridge_port, autosave=False if autosave is None else autosave)
        if not session_id or any(value is not None for value in (backend, project, data_dir, bridge_port, autosave)):
            raise ValueError('Use the session_id from open; backend, project, data_dir, bridge_port and autosave belong to open')
        if action == 'call':
            if not tool:
                raise ValueError('call requires a native tool name')
            return await self.use(session_id, tool, arguments or {})
        if tool is not None or arguments is not None:
            raise ValueError('tool and arguments belong to call')
        if action == 'list':
            return await self.use(session_id, None, None)
        if action != 'close':
            raise ValueError(f'Unknown session action: {action}')
        await self.close(session_id)
        return {'session_id': session_id, 'closed': True}

    async def open(self, backend, project, data_dir=None, bridge_port=None, *, autosave=False):
        if type(autosave) is not bool:
            raise ValueError('autosave must be a boolean')
        if autosave and bridge_port is not None:
            raise ValueError('autosave requires a headless session')
        native_autosave = autosave and backend == 'effectcraft'
        command = craft_session_command(backend, project, data_dir, bridge_port, autosave=native_autosave)
        mode = 'bridge' if bridge_port is not None else 'headless'
        session_id = uuid4().hex
        fc_recovery = None
        if autosave and backend == 'filmcraft':
            if self.state_dir is None:
                raise ValueError('FilmCraft autosave requires a workbench state directory')
            fc_recovery = FilmCraftRecovery(self.state_dir, session_id)
        session = self.sessions[session_id] = CraftSession(command, backend, mode, fc_recovery)
        try:
            async with asyncio.timeout(30):
                await session.wait_ready()
                info = session.client.server_info
                if not info or info.name != backend:
                    raise ValueError(f'Expected {backend} MCP server, received {info.name if info else None}')
                if mode == 'bridge':
                    probe = await session.client.call_tool('ui_inspect', {})
                    if probe.is_error:
                        detail = next((item.text for item in probe.content if item.type == 'text'), 'no desktop reply')
                        raise ValueError(f'{backend} desktop bridge: {detail}')
                recovery = None
                if fc_recovery is not None:
                    recovery = fc_recovery.status()
                if native_autosave:
                    init = session.client.session.initialize_result
                    recovery = ((init.meta or {}).get('effectcraftAutoSave') if init is not None else None)
                    if not isinstance(recovery, dict) or recovery.get('enabled') is not True:
                        raise ValueError('EffectCraft did not confirm headless autosave')
            report = {'session_id': session_id, 'backend': backend, 'mode': mode, 'version': info.version, 'cli': command[0]}
            if recovery is not None:
                report['autosave'] = recovery
            return report
        except BaseException:
            self.sessions.pop(session_id, None)
            await session.close()
            raise

    async def use(self, session_id, tool, arguments):
        session = self.sessions.get(session_id)
        if session is None:
            raise ValueError('Unknown or closed Craft session')
        async with session.lock:
            if session.task.done() or session_id not in self.sessions:
                raise ValueError('Craft session has ended')
            if tool is not None:
                if session.mode == 'headless' and tool in session.desktop:
                    raise ValueError(f'{tool} requires a desktop session opened with bridge_port')
                lookup = craft_adaptation.essential_lookup(session.backend, tool, arguments)
                if lookup is not None:
                    key = 'id' if tool == 'command_run' else 'command'
                    found = await session.client.call_tool(tool, {key: 'essential.instance', 'params': lookup})
                    if found.is_error:
                        return found
                    arguments = craft_adaptation.essential_named_args(arguments, json.loads(found.content[0].text))
                search_tool = FILMCRAFT_SEARCH_BINS_TOOL['name']
                if session.backend == 'filmcraft' and tool == search_tool:
                    reply = await session.search_bins(arguments)
                else:
                    reply = await session.client.call_tool(tool, arguments)
                graph = (craft_adaptation.graph_command(session.backend, tool, arguments)
                         if session.mode == 'headless' else None)
                if graph and not reply.is_error and len(reply.content) == 1 and reply.content[0].type == 'text':
                    try:
                        marker = json.loads(reply.content[0].text)
                    except ValueError:
                        marker = None
                    if marker == {'frontend': graph}:
                        with TemporaryDirectory(prefix='openedit-ec-graph-') as folder:
                            snapshot = Path(folder) / 'graph.ecproj'
                            saved = await session.client.call_tool(
                                'execute_command', {'command': 'file.saveCopy', 'params': {'path': str(snapshot)}},
                            )
                            if saved.is_error:
                                return saved
                            result = {**marker, 'graph': craft_adaptation.effectcraft_composition_graph(
                                snapshot, local=(graph == 'comp.miniFlowchart'),
                            )}
                        reply.content[0].text = json.dumps(result, ensure_ascii=False)
                        if reply.structured_content is not None:
                            reply.structured_content = result
                if (session.mode == 'headless' and craft_adaptation.checks_missing_footage(session.backend, tool, arguments)
                        and not reply.is_error and len(reply.content) == 1 and reply.content[0].type == 'text'):
                    data = json.loads(reply.content[0].text)
                    if isinstance(data, dict) and 'items' in data:
                        with TemporaryDirectory(prefix='openedit-ec-missing-') as folder:
                            snapshot = Path(folder) / 'missing.ecproj'
                            saved = await session.client.call_tool(
                                'execute_command', {'command': 'file.saveCopy', 'params': {'path': str(snapshot)}},
                            )
                            if saved.is_error:
                                return saved
                            missing = craft_adaptation.effectcraft_missing_footage(snapshot)
                        result = {**data, 'items': list(dict.fromkeys([*data['items'], *missing]))}
                        reply.content[0].text = json.dumps(result, ensure_ascii=False)
                        if reply.structured_content is not None:
                            reply.structured_content = result
                field = craft_adaptation.result_status_field(session.backend, tool, arguments)
                if (field or session.mode == 'headless') and not reply.is_error:
                    for item in reply.content:
                        if item.type == 'text':
                            try:
                                summary = json.loads(item.text)
                            except ValueError:
                                continue
                            action = (craft_adaptation.pending_desktop_action(tool, summary)
                                      if session.mode == 'headless' else None)
                            if action:
                                reply.content.insert(0, TextContent(text=action))
                                reply.is_error = True
                                break
                            if craft_adaptation.reports_failure(field, summary):
                                reply.is_error = True
                                break
                if session.recovery is not None:
                    await session.recovery.after_call(session.client, tool, reply)
                return reply
            tools = []
            cursor = None
            seen = set()
            while True:
                page = await session.client.list_tools(cursor=cursor, cache_mode='refresh')
                tools.extend({**t.model_dump(by_alias=True, exclude_none=True), 'requires_desktop': t.name in session.desktop}
                             for t in page.tools)
                cursor = page.next_cursor
                if not cursor:
                    names = {row['name'] for row in tools}
                    if (session.backend == 'filmcraft' and FILMCRAFT_SEARCH_BINS_TOOL['name'] not in names
                            and 'command_run' in names):
                        tools.append({**FILMCRAFT_SEARCH_BINS_TOOL, 'requires_desktop': False,
                                      craft_adaptation.METADATA: {'via': 'file.saveCopy'}})
                    return {'tools': tools}
                if cursor in seen:
                    raise ValueError('Native tools/list returned a repeated cursor')
                seen.add(cursor)

    async def close(self, session_id):
        session = self.sessions.pop(session_id, None)
        if session is None:
            raise ValueError('Unknown or closed Craft session')
        await session.close()

    async def copy_filmcraft_project(self, session_id, path):
        session = self.sessions.get(session_id)
        if session is None or session.backend != 'filmcraft':
            raise ValueError('Use an open FilmCraft session for a multicamera preview')
        reply = await self.use(session_id, 'command_run', {'id': 'file.saveCopy', 'params': {'path': str(path)}})
        if reply.is_error or not path.is_file():
            raise ValueError(f'Could not copy the active FilmCraft project: {reply.content}')

    async def layout(self, session_id, layers, action, edge, to):
        session = self.sessions.get(session_id)
        if session is None or session.backend != 'effectcraft':
            raise ValueError('Layout requires an open EffectCraft session')
        async def value(name, arguments):
            reply = await session.client.call_tool(name, arguments)
            if reply.is_error:
                raise ValueError(f'{name} failed: {reply.content}')
            return json.loads(reply.content[0].text)
        async with session.lock:
            if session.task.done() or session_id not in self.sessions:
                raise ValueError('Craft session has ended')
            scene = await value('get_comp', {})
            params, locked = effectcraft_layout_params(scene, layers, action, edge, to)
            result = await value('execute_command', {'command': 'layer.' + action, 'params': params})
            return {'comp': scene['id'], 'requested': layers, 'locked': locked, 'moved': result['moved']}

    async def shutdown(self):
        sessions = list(self.sessions.values())
        self.sessions.clear()
        await asyncio.gather(*(session.close() for session in sessions))
