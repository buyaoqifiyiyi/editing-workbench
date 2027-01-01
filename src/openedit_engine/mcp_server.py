"""Official MCP SDK stdio adapter for the pure open-source editing engine."""
import argparse
import asyncio
import base64
from contextlib import asynccontextmanager
import json
import mimetypes
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import time
from typing import Any, Literal
import anyio

from mcp import MCPError
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, Icon, ImageContent, TextContent
from pydantic import StrictBool, StrictInt

from . import __version__, api
from .craft_sessions import CraftSessions
from .jobs import JobManager
from .runtime.scripts import extensions, workbench_release

WORKBENCH_APP_URI = 'ui://openedit/workbench.html'
CANVAS_APP_URI = 'ui://openedit/canvas.html'
CANVAS_MEDIA_PORT = 18923
CANVAS_MEDIA_ORIGIN = f'http://127.0.0.1:{CANVAS_MEDIA_PORT}'


def _load_workbench_panel_html() -> str:
    override = os.environ.get('OPENEDIT_WORKBENCH_PANEL_HTML', '').strip()
    html_path = Path(override).expanduser().resolve() if override else (api.RUNTIME / 'ui' / 'workbench_panel.html')
    return html_path.read_text(encoding='utf-8')


def _load_canvas_panel_html() -> str:
    override = os.environ.get('OPENEDIT_CANVAS_PANEL_HTML', '').strip()
    html_path = Path(override).expanduser().resolve() if override else (api.RUNTIME / 'ui' / 'canvas_panel.html')
    return html_path.read_text(encoding='utf-8')


_media_probe_cache: dict[str, Any] = {'ts': 0.0, 'origin': None}


def _probe_canvas_media_origin() -> str | None:
    now = time.monotonic()
    try:
        from .runtime.scripts import media_providers
        marker = media_providers._engine_dir() / 'canvas-media-port.json'
        if marker.is_file():
            meta = json.loads(marker.read_text(encoding='utf-8'))
            port = int(meta.get('port', 0))
            if 1 <= port <= 65535:
                origin = f'http://127.0.0.1:{port}'
                _media_probe_cache['ts'] = now
                _media_probe_cache['origin'] = origin
                return origin
    except (OSError, ValueError, TypeError):
        pass
    if (now - float(_media_probe_cache['ts'])) < 10.0:
        return _media_probe_cache['origin']
    origin = None
    try:
        with socket.create_connection(('127.0.0.1', CANVAS_MEDIA_PORT), timeout=0.05):
            origin = CANVAS_MEDIA_ORIGIN
    except OSError:
        origin = None
    _media_probe_cache['ts'] = now
    _media_probe_cache['origin'] = origin
    return origin


def _panel_media(path):
    """Return a bounded preview when the host has no loopback media server."""
    import runtime_core as core

    limit = 8 * 1024 * 1024
    mime = mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
    with TemporaryDirectory(prefix='openedit-preview-') as tmp:
        source = path
        if mime.startswith('video/') and (path.stat().st_size > limit or path.suffix.lower() not in ('.mp4', '.webm')):
            seconds = max(1, float(core.probe(path)['duration']))
            kbps = min(1600, int(57000 / seconds) - 96)
            if kbps < 100:
                raise ValueError('Use the media sidecar to preview long video files')
            path = Path(tmp) / 'preview.mp4'
            core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', source,
                      '-map', '0:v:0', '-map', '0:a:0?', '-vf', "scale=w='trunc(min(iw,960)/2)*2':h=-2",
                      '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                      '-b:v', f'{kbps}k', '-maxrate', f'{kbps}k', '-bufsize', f'{kbps}k',
                      '-c:a', 'aac', '-b:a', '80k', '-ac', '2', '-movflags', '+faststart', path])
            mime = 'video/mp4'
        if path.stat().st_size > limit:
            raise ValueError('Media preview exceeds 8 MiB. Use the media sidecar.')
        encoded = base64.b64encode(path.read_bytes()).decode('ascii')
        return {'data_url': f'data:{mime};base64,{encoded}', 'mime': mime, 'proxy': path != source}


def create_server(state_dir=None, *, check_releases=True, codex_panels=False):
    manager = JobManager(state_dir)
    craft = CraftSessions(manager.state_dir)
    launch_error = None
    update_process = None
    _state_cache_ttl = 15.0
    _state_cache: dict[str, Any] = {'data': None, 'ts': 0.0, 'plugins_dir': None}

    def _invalidate_state_cache() -> None:
        _state_cache['data'] = None
        _state_cache['ts'] = 0.0
        _state_cache['plugins_dir'] = None

    def _current_plugins_dir_key() -> str:
        return os.environ.get('OPENEDIT_PLUGINS_DIR', '').strip()

    def _resolve_install_label(kind: str, item_id: str) -> str:
        if kind == 'workbench':
            return '工作台本体'
        if kind == 'tier':
            for tier_spec in extensions.TIER_SPECS:
                if tier_spec.get('id') == item_id:
                    return str(tier_spec.get('display_name') or item_id)
        if kind == 'component':
            comp = extensions.bootstrap_tools.CATALOG_BY_ID.get(item_id)
            if comp:
                return str(comp.get('display_name') or item_id)
        if kind == 'extension':
            try:
                ext = extensions._extension_by_id(item_id)
                return str(ext.get('display_name') or item_id)
            except ValueError:
                pass
        return item_id

    def _resolve_cloud_label(params: dict[str, Any] | None, arguments: list[str] | None) -> str:
        sub = ''
        if isinstance(params, dict) and params.get('subcommand'):
            sub = str(params['subcommand']).strip().lower()
        elif isinstance(arguments, list):
            for tok in arguments:
                if isinstance(tok, str) and not tok.startswith('-'):
                    sub = tok.strip().lower()
                    break
        mapping = {
            'start': '开启常驻机',
            'stop-all': 'Colab 全停止损',
            'stop': '停止云端实例',
            'bootstrap': '云端一键初始化',
            'cache-clean': '清理云盘模型缓存',
        }
        return mapping.get(sub, 'Colab 云端任务')

    def _active_panel_job() -> dict[str, Any] | None:
        active = manager.active_jobs(operations=('extensions', 'cloud'))
        if not active:
            return None
        snap = active[0]
        meta = snap.get('meta') or {}
        default_label = '云端任务' if snap['operation'] == 'cloud' else '安装任务'
        return {
            'job_id': snap['job_id'],
            'operation': snap['operation'],
            'state': snap['state'],
            'label': meta.get('label') or default_label,
            'kind': meta.get('kind'),
            'item_id': meta.get('item_id'),
            'started': snap['started'],
            'stdout_tail': snap['stdout_tail'],
            'stderr_tail': snap['stderr_tail'],
            'error': snap['error'],
        }

    async def _get_cached_state(
        *,
        live_cloud: bool = False,
        live_accounts: Literal['none', 'colab', 'flow', 'all'] = 'none',
        force: bool = False,
    ) -> dict[str, Any]:
        pdir_key = _current_plugins_dir_key()
        now = time.monotonic()
        if (
            not live_cloud
            and live_accounts == 'none'
            and not force
            and _state_cache['data'] is not None
            and _state_cache['plugins_dir'] == pdir_key
            and (now - float(_state_cache['ts'])) < _state_cache_ttl
        ):
            return _state_cache['data']
        fresh = await asyncio.to_thread(
            extensions.list_state,
            live_cloud=live_cloud,
            live_accounts=live_accounts,
        )
        _state_cache['data'] = fresh
        _state_cache['ts'] = time.monotonic()
        _state_cache['plugins_dir'] = pdir_key
        return fresh

    @asynccontextmanager
    async def lifespan(server):
        nonlocal launch_error, update_process
        if codex_panels:
            # The normal engine connection already serves the model. Only keep UI calls here.
            for tool in await server.list_tools():
                if (tool.meta or {}).get('ui', {}).get('visibility') != ['app']:
                    server.remove_tool(tool.name)
        if check_releases:
            try:
                update_process = await asyncio.to_thread(workbench_release.launch)
            except (OSError, RuntimeError) as exc:
                launch_error = str(exc)
        try:
            yield {}
        finally:
            with anyio.CancelScope(shield=True):
                await asyncio.gather(manager.close(), craft.shutdown())

    server = MCPServer(
        'openedit-panels' if codex_panels else 'openedit-engine',
        version=__version__,
        lifespan=lifespan,
        instructions=None if codex_panels else (
            'Open-source video editing and VFX engine (FilmCraft + EffectCraft + FFmpeg + offline AI). '
            'For new or full-reedit creative work, first read_guide("planning") and consult search_knowledge to design both story/content progression and visual-audio editing decisions (including peer-reference study, proactive transition/connection creation, and contrast checks) before building timelines; for scoped edits, review only affected clips and adjacent transitions. '
            'For standalone screenwriting, genre planning, storyboarding/blocking, or AI image/video prompt writing (even without timeline rendering), proactively use read_guide or search_knowledge across reference/screenwriting-craft, reference/genre-playbooks, reference/storyboard-blocking-camera, reference/prompt-compilation-craft, reference/ai-video-prompting-and-appeal, and reference/whitebox-mannequin before drafting, and use prompt-craft (list/compile/lint) or whitebox (analyze/mannequin-prompt/assemble and photo-grid/scaffold/probe/prompt/render) for camera moves, 3D white-model conversion, and whitebox previs. '
            'Use the production canvas for asset relationships, generation progress and API configuration. '
            'Show images and playable cuts in the conversation for feedback. Handle version selection, editing and export through the engine. '
            'start_job returns a job ID; poll job_status until terminal state and read_job_output for complete JSON. '
            'The server checks the workbench GitHub Releases in the background on connection. '
            'describe_operations reports the latest workbench_release outcome. '
            'Only music-edit analyze/review call external configured multimodal endpoints (require task-specific authorization and exact video/audio version alignment); all core operations run locally. '
            'Before final delivery, verify preview frames and run audit (--contact-sheet) while keeping technical checks distinct from human continuous audiovisual review.'
        ),
    )

    @server.tool(structured_output=True)
    async def describe_operations(operation: str | None = None, include_backends: bool = False) -> dict[str, Any]:
        """Discover open-source engine operations, structured schemas, guides, job limits, and backend availability."""
        value = api.operations() if callable(api.operations) else api.operations
        job_limits = {
            'concurrent_limit': manager.concurrent_limit,
            'retained_terminal_limit': manager.job_limit,
            'eviction': 'lru_terminal_only',
            'logs_persisted_on_disk': True,
        }
        if operation is not None:
            try:
                schema = api.operation_schemas(operation)
            except ValueError as exc:
                return {'operation': operation, 'error': str(exc), 'job_limits': job_limits}
            result = {
                'operation': operation,
                'description': value[operation],
                'schema': schema,
                'guides': list(api.paths()['guides']),
                'transport': 'stdio',
                'persistent_jobs': False,
                'job_limits': job_limits,
            }
        else:
            result = {
                'operations': value,
                'operation_schemas': api.operation_schemas(),
                'guides': list(api.paths()['guides']),
                'transport': 'stdio',
                'persistent_jobs': False,
                'job_limits': job_limits,
            }
        update = {'status': 'disabled'}
        if check_releases:
            update = await asyncio.to_thread(workbench_release.status)
            if launch_error:
                update = {'status': 'failed', 'error': launch_error}
            elif update_process is not None:
                exit_code = update_process.poll()
                if exit_code not in (0, None):
                    update = {'status': 'failed', 'error': f'Workbench release check exited with code {exit_code}'}
                elif exit_code is None and update['status'] == 'not_checked':
                    update = {'status': 'starting'}
        result['workbench_release'] = update
        if include_backends:
            result['backends'] = await asyncio.to_thread(api.backends)
        return result

    @server.tool(structured_output=True)
    async def read_guide(name: str) -> dict[str, Any]:
        """Read a named bundled guide through the core API; no arbitrary filesystem paths are accepted."""
        try:
            text = await asyncio.to_thread(api.read_guide, name)
            return {'name': name, 'text': text[:131072], 'truncated': len(text) > 131072}
        except (ValueError, OSError) as exc:
            return {'name': name, 'error': str(exc)}

    @server.tool(structured_output=True)
    async def search_knowledge(query: str, limit: StrictInt = 5) -> dict[str, Any]:
        """Search bundled editing guides and technique libraries using offline BM25."""
        try:
            return await asyncio.to_thread(api.search_knowledge, query, limit)
        except (ValueError, OSError) as exc:
            return {'query': query, 'results': [], 'error': str(exc)}

    job_meta = {'ui': {'visibility': ['app']}} if codex_panels else None

    @server.tool(structured_output=True, meta=job_meta)
    async def start_job(
        operation: str,
        arguments: list[str] | None = None,
        params: dict[str, Any] | None = None,
        timeout_seconds: float = 1800,
    ) -> dict[str, Any]:
        """Start one whitelisted operation using CLI tokens or structured params; returns quickly with a job ID."""
        try:
            if codex_panels and operation != 'cloud':
                raise ValueError('The workbench panel only starts cloud jobs through this tool')
            if arguments is not None and params is not None:
                raise ValueError('Specify either arguments or params, not both')
            if operation == 'cloud':
                _invalidate_state_cache()
            tokens = (api.arguments_from_params(operation, params) if params is not None
                      else ([] if arguments is None else arguments))
            meta = {'label': _resolve_cloud_label(params, arguments), 'kind': 'cloud'} if operation == 'cloud' else None
            with anyio.CancelScope(shield=True):
                return await manager.start(operation, tokens, timeout_seconds, meta=meta)
        except (ValueError, OSError) as exc:
            return {'state': 'rejected', 'error': str(exc), 'job_id': None, 'returncode': None}

    @server.tool(structured_output=True, meta=job_meta)
    async def job_status(job_id: str) -> dict[str, Any]:
        """Return lifecycle state, exit code, bounded stdout/stderr, and log file locations."""
        try:
            return await manager.status(job_id)
        except ValueError as exc:
            return {'state': 'unknown', 'error': str(exc), 'job_id': job_id, 'returncode': None}

    @server.tool(structured_output=True)
    async def read_job_output(job_id: str, stream: str = 'stdout', offset: StrictInt = 0,
                              limit: StrictInt = 32768) -> dict[str, Any]:
        """Page a finished job's retained stdout/stderr by character offset."""
        try:
            return await manager.read_output(job_id, stream, offset, limit)
        except (ValueError, OSError) as exc:
            return {'state': 'rejected', 'error': str(exc), 'job_id': job_id}

    async def render_job(operation, params):
        try:
            tokens = api.arguments_from_params(operation, params)
            with anyio.CancelScope(shield=True):
                job = await manager.start(operation, tokens, timeout_seconds=120)
        except (ValueError, OSError) as exc:
            raise ToolError(str(exc)) from exc
        try:
            finished = await manager.wait(job['job_id'])
        except asyncio.CancelledError:
            with anyio.CancelScope(shield=True):
                await manager.cancel(job['job_id'])
            raise
        if finished['state'] != 'succeeded':
            raise ToolError(finished['stdout_tail'] or finished['stderr_tail'] or finished['state'])

    async def image_reply(report, png_path):
        png = await asyncio.to_thread(Path(png_path).read_bytes)
        return CallToolResult(content=[
            TextContent(text=json.dumps(report, ensure_ascii=False)),
            ImageContent(data=base64.b64encode(png).decode('ascii'), mime_type='image/png'),
        ])

    @server.tool()
    async def craft_session(action: Literal['open', 'list', 'call', 'close'], session_id: str | None = None,
                            backend: Literal['filmcraft', 'effectcraft'] | None = None, project: str | None = None,
                            tool: str | None = None, arguments: dict[str, Any] | None = None,
                            data_dir: str | None = None, bridge_port: StrictInt | None = None,
                            autosave: StrictBool | None = None) -> CallToolResult:
        """Keep a native editing session across calls. Open with backend and an optional project for headless editing,
        or pass bridge_port to connect to an already open local desktop. Headless FilmCraft also accepts data_dir.
        List or call native tools and close with session_id. Render and screenshot tools return inline pixels.
        Headless open accepts autosave=true for recovery checkpoints and reports previous sessions.
        For FilmCraft, project_inspect and tool reply metadata report whether the checkpoint was saved.
        Save explicitly to deliver a project. Closing a bridge session disconnects it from the local desktop."""
        try:
            with anyio.CancelScope(shield=action == 'close'):
                result = await craft.dispatch(action, session_id, backend, project, tool, arguments, data_dir, bridge_port,
                                              autosave=autosave)
        except TimeoutError as exc:
            raise ToolError('Timed out waiting for the native Craft engine') from exc
        except (ValueError, OSError, MCPError, anyio.ClosedResourceError, anyio.BrokenResourceError) as exc:
            raise ToolError(str(exc) or 'The native Craft connection closed') from exc
        if isinstance(result, CallToolResult):
            return result
        return CallToolResult(content=[TextContent(text=json.dumps(result, ensure_ascii=False))])

    @server.tool()
    async def effectcraft_layout(session_id: str, layers: list[StrictInt], action: Literal['align', 'distribute'],
                                 edge: Literal['left', 'hcenter', 'right', 'top', 'vcenter', 'bottom'],
                                 to: Literal['composition', 'selection'] | None = None) -> dict[str, Any]:
        """Align or distribute unlocked layers in the active EC composition, using IDs from get_comp.
        Returns moved and skipped locked IDs. The edit is undoable in the same session.
        For a saved copy use start_job('effectcraft-layout', ...)."""
        return await craft.layout(session_id, layers, action, edge, to)

    @server.tool()
    async def preview_frame(project: str, seconds: float, out: str, max_side: StrictInt = 1280,
                            comp: str | None = None) -> CallToolResult:
        """Return an inline PNG from a .fcproj sequence or a .ecproj composition (optional comp name). Use a fresh directory."""
        if not 1 <= max_side <= 2160:
            raise ToolError('max_side must be in 1..2160')
        await render_job('preview', dict(project=project, times=[seconds], out=out, max_side=max_side, comp=comp))
        report = json.loads((Path(out) / 'preview.json').read_text(encoding='utf-8'))
        return await image_reply(report, Path(out) / 'frame-0.png')

    @server.tool()
    async def multicam_preview(frame: StrictInt, out: str, project: str | None = None, page: StrictInt = 0,
                               cell_side: StrictInt = 320,
                               layout: Literal['auto', '2x2', '3x3', '4x4'] | None = None,
                               session_id: str | None = None) -> CallToolResult:
        """Compare camera angles on one zero-based FilmCraft program frame. Returns an inline labeled PNG
        and camera identities. Pass a saved project or a live session_id, and a new output directory."""
        if (project is None) == (session_id is None):
            raise ToolError('Supply exactly one of project or session_id')
        params = dict(frame=frame, page=page, cell_side=cell_side)
        if layout is not None:
            params['layout'] = layout
        target = Path(out).resolve()
        if session_id is None:
            await render_job('multicam-preview', dict(params, project=project, out=str(target)))
            report = json.loads((target / 'multicam.json').read_text(encoding='utf-8'))
        else:
            if target.exists():
                raise ToolError(f'Output already exists: {target}')
            target.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix='openedit-cameras-', dir=target.parent) as tmp:
                snapshot = Path(tmp) / 'snapshot.fcproj'
                stage = Path(tmp) / 'angles'
                try:
                    with anyio.CancelScope(shield=True):
                        await craft.copy_filmcraft_project(session_id, snapshot)
                    await render_job('multicam-preview', dict(params, project=str(snapshot), out=str(stage)))
                    receipt = stage / 'multicam.json'
                    report = json.loads(receipt.read_text(encoding='utf-8'))
                    report.update(project=None, source_session=session_id, preview=str(target / 'cameras.png'))
                    receipt.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                    if target.exists():
                        raise FileExistsError(f'Output already exists: {target}')
                    stage.rename(target)
                except (OSError, ValueError, MCPError, anyio.ClosedResourceError, anyio.BrokenResourceError) as exc:
                    raise ToolError(str(exc) or 'The FilmCraft session closed') from exc
        return await image_reply(report, report['preview'])

    @server.tool()
    async def desktop_screenshot(backend: Literal['filmcraft', 'effectcraft'], bridge_port: StrictInt) -> CallToolResult:
        """Return the current window as an inline PNG from an already-open local FC or EC control port."""
        if not 1 <= bridge_port <= 65535:
            raise ToolError('bridge_port must be in 1..65535')
        tool = 'ui_screenshot' if backend == 'filmcraft' else 'screenshot'
        with TemporaryDirectory(prefix='openedit-desktop-') as tmp:
            response = Path(tmp) / 'response.json'
            await render_job('craft-tools', {'backend': backend, 'bridge_port': bridge_port,
                                             'calls': [{'tool': tool}], 'out': str(response)})
            report = json.loads(await asyncio.to_thread(response.read_text, encoding='utf-8'))
        for item in report['results'][0]:
            if isinstance(item, dict) and item.get('type') == 'image' and item.get('mimeType') == 'image/png':
                return CallToolResult(content=[ImageContent(data=item['data'], mime_type='image/png')])
        raise ToolError(f'{backend} desktop returned no PNG')

    @server.tool()
    async def caption_review(project: str, text: str, out: str, occurrence: StrictInt | None = None,
                             replacement: str | None = None, position: list[float] | None = None,
                             start_frame: StrictInt | None = None, end_frame: StrictInt | None = None) -> CallToolResult:
        """Find exact text and return its composited frame. Edits save a new .fcproj. Native subtitles accept a zero-based start_frame and exclusive end_frame. Graphics accept position [x,y] in pixels."""
        await render_job('caption-review', dict(project=project, text=text, out=out, occurrence=occurrence,
                                               replacement=replacement, position=position,
                                               start_frame=start_frame, end_frame=end_frame))
        report = json.loads((Path(out) / 'review.json').read_text(encoding='utf-8'))
        return await image_reply(report, Path(out) / 'frame.png')

    @server.tool(structured_output=True, meta=job_meta)
    async def cancel_job(job_id: str) -> dict[str, Any]:
        """Stop this job's owned process tree and wait for readers to finish."""
        try:
            return await manager.cancel(job_id)
        except ValueError as exc:
            return {'state': 'unknown', 'error': str(exc), 'job_id': job_id, 'returncode': None}

    def panel_meta(uri):
        if not codex_panels:
            return {'ui': {'resourceUri': uri}}
        return {
            'ui': {'resourceUri': uri, 'visibility': ['app']},
            'openai/ui': {'entrypoints': [{'type': 'global'}, {'type': 'thread'}]},
        }

    def panel_icons(filename):
        if not codex_panels:
            return None
        logo = api.RUNTIME / 'plugins' / 'editing-workbench' / 'assets' / filename
        data = base64.b64encode(logo.read_bytes()).decode('ascii')
        return [Icon(src=f'data:image/svg+xml;base64,{data}', mime_type='image/svg+xml')]

    @server.resource(
        WORKBENCH_APP_URI,
        name='OpenEdit Video Workbench Panel',
        mime_type='text/html;profile=mcp-app',
        meta={'ui': {'prefersBorder': False}},
    )
    async def workbench_panel_html() -> str:
        return await asyncio.to_thread(_load_workbench_panel_html)

    @server.tool(
        name='workbench_panel',
        title='视频工作台',
        meta=panel_meta(WORKBENCH_APP_URI),
        icons=panel_icons('logo.svg'),
        structured_output=True,
    )
    async def workbench_panel() -> dict[str, Any]:
        """Open the interactive Video Workbench extension manager and environment status panel."""
        state = await _get_cached_state()
        return {**state, 'active_job': _active_panel_job()}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_state(
        live_cloud: StrictBool = False,
        live_accounts: Literal['none', 'colab', 'flow', 'libtv', 'all'] = 'none',
        force: StrictBool = False,
    ) -> dict[str, Any]:
        """App-only tool: refresh core workbench, on-demand extensions, AI packs, cloud readiness, accounts, and settings."""
        state = await _get_cached_state(
            live_cloud=bool(live_cloud),
            live_accounts=live_accounts,
            force=bool(force),
        )
        return {**state, 'active_job': _active_panel_job()}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_install(
        kind: Literal['workbench', 'tier', 'extension', 'component'],
        item_id: str,
        skip_runtime: StrictBool = False,
        hf_mirror: StrictBool = False,
    ) -> dict[str, Any]:
        """App-only tool: start an async background job to install an on-demand extension or AI pack."""
        try:
            _invalidate_state_cache()
            existing = manager.find_active(operations=('extensions',))
            if existing is not None:
                snap = await manager.status(existing.job_id)
                return {
                    **snap,
                    'attached': True,
                    'label': existing.meta.get('label') or _resolve_install_label(kind, item_id),
                }
            tokens = ['install', '--kind', kind, '--id', item_id]
            if skip_runtime:
                tokens.append('--skip-runtime')
            if hf_mirror:
                tokens.append('--hf-mirror')
            label = _resolve_install_label(kind, item_id)
            with anyio.CancelScope(shield=True):
                started = await manager.start(
                    'extensions',
                    tokens,
                    timeout_seconds=1800,
                    meta={'label': label, 'kind': kind, 'item_id': item_id},
                )
                return {**started, 'label': label}
        except (ValueError, OSError) as exc:
            return {'state': 'rejected', 'error': str(exc), 'job_id': None, 'returncode': None}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_uninstall(item_id: str) -> dict[str, Any]:
        """App-only tool: uninstall a managed on-demand extension plugin."""
        try:
            _invalidate_state_cache()
            return await asyncio.to_thread(extensions.uninstall_extension, item_id)
        except (ValueError, OSError) as exc:
            return {'status': 'failed', 'error': str(exc), 'id': item_id}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_settings(
        proxy: str | None = None,
        hf_mirror: StrictBool | None = None,
        compute_mode: Literal['local', 'cloud_thin', 'hybrid'] | None = None,
        cloud_profile: Literal['t4-16g', 'l4-24g', 'a100-80g'] | None = None,
        cloud_drive_dir: str | None = None,
        commercial_only: StrictBool | None = None,
        models_cache: Literal['auto', 'hf_only', 'drive_only', 'refresh'] | None = None,
        ego_ai_site: str | None = None,
        ego_custom_sites: list[str] | None = None,
    ) -> dict[str, Any]:
        """App-only tool: save proxy, HF mirror, thin-client cloud, and ego web AI site settings to config.env."""
        try:
            _invalidate_state_cache()
            return await asyncio.to_thread(
                extensions.save_settings,
                proxy=proxy,
                hf_mirror=None if hf_mirror is None else bool(hf_mirror),
                compute_mode=compute_mode,
                cloud_profile=cloud_profile,
                cloud_drive_dir=cloud_drive_dir,
                commercial_only=None if commercial_only is None else bool(commercial_only),
                models_cache=models_cache,
                ego_ai_site=ego_ai_site,
                ego_custom_sites=ego_custom_sites,
            )
        except (ValueError, OSError) as exc:
            return {'status': 'failed', 'error': str(exc)}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_check_release() -> dict[str, Any]:
        """App-only tool: check GitHub Releases for the workbench synchronously."""
        try:
            _invalidate_state_cache()
            return await asyncio.to_thread(extensions.check_release)
        except (ValueError, OSError) as exc:
            return {'status': 'failed', 'error': str(exc)}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_login(provider: str) -> dict[str, Any]:
        """App-only tool: launch each provider's real OAuth or interactive login page."""
        target = str(provider or '').strip().lower()
        if target not in ('colab', 'gflow', 'gflow-cli', 'libtv'):
            return {'status': 'rejected', 'error': f'Invalid login provider: {provider!r}'}
        try:
            _invalidate_state_cache()
            return await asyncio.to_thread(extensions.launch_login, target)
        except (ValueError, OSError) as exc:
            return {'status': 'failed', 'error': str(exc)}

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_open_ego(url: str) -> dict[str, Any]:
        """App-only tool: open an https:// AI creation website in ego lite (or fallback browser)."""
        try:
            return await asyncio.to_thread(extensions.open_in_ego, url)
        except (ValueError, OSError) as exc:
            return {'status': 'failed', 'error': str(exc)}

    @server.resource(
        CANVAS_APP_URI,
        name='OpenEdit Production Canvas',
        mime_type='text/html;profile=mcp-app',
        meta={
            'ui': {
                'prefersBorder': False,
                'csp': {
                    'resourceDomains': [CANVAS_MEDIA_ORIGIN],
                },
            }
        },
    )
    async def workbench_canvas_html() -> str:
        return await asyncio.to_thread(_load_canvas_panel_html)

    @server.tool(
        name='workbench_canvas',
        title='制片画布',
        meta=panel_meta(CANVAS_APP_URI),
        icons=panel_icons('canvas.svg'),
        structured_output=True,
    )
    async def workbench_canvas() -> dict[str, Any]:
        """Open the asset graph, generation status and API provider settings. Review media in chat."""
        def _boot() -> dict[str, Any]:
            from .runtime.scripts import canvas_store, media_providers
            projs = canvas_store.list_projects()
            active_id = projs.get('active_project_id')
            active_canvas = None
            if active_id:
                try:
                    active_canvas = canvas_store.load_canvas(str(active_id))
                except (KeyError, ValueError, OSError):
                    active_canvas = None
            return {
                'projects': projs,
                'providers': media_providers.mask_provider_config(include_models=True),
                'active_canvas': active_canvas,
                'media_origin': _probe_canvas_media_origin(),
            }
        return await asyncio.to_thread(_boot)

    @server.tool(
        meta={'ui': {'visibility': ['app']}},
        structured_output=True,
    )
    async def wb_canvas_rpc(action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """App-only tool: fresh disk-backed RPC for the built-in multi-project canvas UI."""
        def _exec() -> dict[str, Any]:
            from .runtime.scripts import canvas_store, media_providers
            body = payload if isinstance(payload, dict) else {}
            act = str(action or '').strip().lower()
            if act == 'projects':
                res = canvas_store.list_projects()
                res['media_origin'] = _probe_canvas_media_origin()
                return res
            if act == 'create_project':
                return canvas_store.create_project(
                    str(body.get('title') or ''),
                    project_id=body.get('project_id') or None,
                    project_dir=body.get('project_dir') or None,
                )
            if act == 'delete_project':
                return canvas_store.delete_project(
                    str(body.get('project') or ''),
                    purge_files=bool(body.get('purge_files', False)),
                )
            if act == 'canvas':
                res = canvas_store.load_canvas(str(body.get('project') or ''))
                res['media_origin'] = _probe_canvas_media_origin()
                return res
            if act == 'update_node':
                approved_val = body['approved'] if isinstance(body.get('approved'), bool) else None
                take_val = body['active_take'] if isinstance(body.get('active_take'), int) and not isinstance(body.get('active_take'), bool) else None
                x_val = float(body['x']) if isinstance(body.get('x'), (int, float)) else None
                y_val = float(body['y']) if isinstance(body.get('y'), (int, float)) else None
                return canvas_store.update_node(
                    str(body.get('project') or ''),
                    str(body.get('id') or ''),
                    approved=approved_val,
                    active_take=take_val,
                    locked=body.get('locked'),
                    confirm_assets=(body.get('confirm_assets') is True),
                    review_action=body.get('review_action'),
                    expected_revision=body.get('expected_revision'),
                    comment=body.get('comment'),
                    time_sec=body.get('time_sec'),
                    x=x_val,
                    y=y_val,
                )
            if act == 'production':
                return canvas_store.panel_action(body)
            if act == 'providers':
                return media_providers.mask_provider_config(include_models=True)
            if act == 'save_providers':
                return media_providers.update_providers_config(body)
            if act == 'sync_provider':
                return media_providers.sync_provider_catalog(body.get('provider') or None)
            if act == 'test_provider':
                return media_providers.test_provider_connection(str(body.get('provider') or ''))
            if act == 'read_media':
                path = canvas_store.resolve_authorized_media_path(
                    str(body.get('project') or ''),
                    str(body.get('path') or ''),
                )
                return _panel_media(path)
            raise ValueError(f'Unknown canvas action: {act!r}')

        try:
            return await asyncio.to_thread(_exec)
        except (ValueError, KeyError, RuntimeError, OSError) as exc:
            return {'status': 'failed', 'error': str(exc)}

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', default=os.environ.get('OPENEDIT_ENGINE_STATE_DIR'))
    parser.add_argument('--no-release-check', action='store_true', help='Skip the background workbench release check')
    parser.add_argument('--codex-panels', action='store_true', help='Serve only the two Codex sidebar apps and their UI tools')
    args = parser.parse_args(argv)
    create_server(args.state_dir, check_releases=not (args.no_release_check or args.codex_panels),
                  codex_panels=args.codex_panels).run(transport='stdio')


if __name__ == '__main__':
    main()
