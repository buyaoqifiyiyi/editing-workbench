"""Official MCP SDK stdio adapter for the pure open-source editing engine."""
import argparse
import asyncio
import base64
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from typing import Any
import anyio

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import CallToolResult, ImageContent, TextContent
from pydantic import StrictInt

from . import __version__, api
from .jobs import JobManager
from .runtime.scripts import workbench_release


def create_server(state_dir=None, *, check_releases=True):
    manager = JobManager(state_dir)
    launch_error = None
    update_process = None

    @asynccontextmanager
    async def lifespan(server):
        nonlocal launch_error, update_process
        if check_releases:
            try:
                update_process = await asyncio.to_thread(workbench_release.launch)
            except (OSError, RuntimeError) as exc:
                launch_error = str(exc)
        try:
            yield {}
        finally:
            with anyio.CancelScope(shield=True):
                await manager.close()

    server = MCPServer(
        'openedit-engine',
        version=__version__,
        lifespan=lifespan,
        instructions=(
            'Open-source video editing and VFX engine (FilmCraft + EffectCraft + FFmpeg + offline AI). '
            'For new or full-reedit creative work, first read_guide("planning") and consult search_knowledge to design both story/content progression and visual-audio editing decisions (including peer-reference study, proactive transition/connection creation, and contrast checks) before building timelines; for scoped edits, review only affected clips and adjacent transitions. '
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

    @server.tool(structured_output=True)
    async def start_job(
        operation: str,
        arguments: list[str] | None = None,
        params: dict[str, Any] | None = None,
        timeout_seconds: float = 1800,
    ) -> dict[str, Any]:
        """Start one whitelisted operation using CLI tokens or structured params; returns quickly with a job ID."""
        try:
            if arguments is not None and params is not None:
                raise ValueError('Specify either arguments or params, not both')
            tokens = (api.arguments_from_params(operation, params) if params is not None
                      else ([] if arguments is None else arguments))
            with anyio.CancelScope(shield=True):
                return await manager.start(operation, tokens, timeout_seconds)
        except (ValueError, OSError) as exc:
            return {'state': 'rejected', 'error': str(exc), 'job_id': None, 'returncode': None}

    @server.tool(structured_output=True)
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
    async def preview_frame(project: str, seconds: float, out: str, max_side: StrictInt = 1280) -> CallToolResult:
        """Return one composited project frame as an inline PNG. Use a fresh output directory; max_side is 1..2160."""
        if not 1 <= max_side <= 2160:
            raise ToolError('max_side must be in 1..2160')
        await render_job('preview', dict(project=project, times=[seconds], out=out, max_side=max_side))
        report = json.loads((Path(out) / 'preview.json').read_text(encoding='utf-8'))
        return await image_reply(report, Path(out) / 'frame-0.png')

    @server.tool()
    async def caption_review(project: str, text: str, out: str, occurrence: StrictInt | None = None,
                             replacement: str | None = None, position: list[float] | None = None) -> CallToolResult:
        """Find exact text in the active .fcproj sequence and return its composited image. Use a fresh output directory. Optional edits save a new project; position [x,y] in pixels is for graphics."""
        await render_job('caption-review', dict(project=project, text=text, out=out, occurrence=occurrence,
                                               replacement=replacement, position=position))
        report = json.loads((Path(out) / 'review.json').read_text(encoding='utf-8'))
        return await image_reply(report, Path(out) / 'frame.png')

    @server.tool(structured_output=True)
    async def cancel_job(job_id: str) -> dict[str, Any]:
        """Stop this job's owned process tree and wait for readers to finish."""
        try:
            return await manager.cancel(job_id)
        except ValueError as exc:
            return {'state': 'unknown', 'error': str(exc), 'job_id': job_id, 'returncode': None}

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', default=os.environ.get('OPENEDIT_ENGINE_STATE_DIR'))
    parser.add_argument('--no-release-check', action='store_true', help='Skip the background workbench release check')
    args = parser.parse_args(argv)
    create_server(args.state_dir, check_releases=not args.no_release_check).run(transport='stdio')


if __name__ == '__main__':
    main()
