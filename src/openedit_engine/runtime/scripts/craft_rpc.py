"""Minimal stdio JSON-RPC 2.0 MCP client for headless FilmCraft and EffectCraft processes."""
import json
import logging
import os
from pathlib import Path
import subprocess
from openedit_engine import __version__, software_detection

import craft_adaptation

LOGGER = logging.getLogger(__name__)


def _normalize_effectcraft_mcp_command(command):
    cmd = [str(part) for part in command]
    if not cmd:
        return cmd
    exe_name = Path(cmd[0]).name.lower()
    if not exe_name.startswith('effectcraft-cli') or '--bridge' in cmd or '--headless' in cmd:
        return cmd
    if cmd[-2:] == ['mcp', '--autosave']:
        autosave, tail_len = True, 2
    elif cmd[-1:] == ['mcp']:
        autosave, tail_len = False, 1
    else:
        return cmd
    extra = []
    for index, part in enumerate(cmd[:-tail_len]):
        if part == '--project' and index + 1 < len(cmd) - tail_len:
            extra.append(cmd[index + 1])
    tail = software_detection.effectcraft_headless_mcp_args(cmd[0], autosave=autosave, extra_paths=extra)
    return [*cmd[:-tail_len], *tail]


class CraftMcpClient:
    """Spawn and drive an ArtCraft `*-cli mcp` server cleanly over stdio JSON-RPC."""

    def __init__(self, command, *, timeout=180, env=None):
        self.command = _normalize_effectcraft_mcp_command(command)
        self.timeout = timeout
        self.env = dict(env) if env is not None else None
        self._proc = None
        self._next_id = 0
        self._server_name = None
        self.server_version = None
        self._adaptation_routes = None
        self.compatibility = {}

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def start(self):
        if self._proc is not None:
            return
        proc_env = dict(os.environ, PYTHONIOENCODING='utf-8')
        if self.env:
            proc_env.update(self.env)
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1,
            env=proc_env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
        initialized = self.request(
            'initialize',
            {
                'protocolVersion': '2025-03-26',
                'capabilities': {},
                'clientInfo': {'name': 'openedit-engine', 'version': __version__},
            },
        )
        self._server_name = (initialized.get('serverInfo') or {}).get('name')
        self.server_version = (initialized.get('serverInfo') or {}).get('version')
        self.notify('notifications/initialized')

    def _send(self, payload):
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError('MCP server is not running')
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + '\n')
        self._proc.stdin.flush()

    def _recv_id(self, request_id):
        while True:
            line = self._proc.stdout.readline()
            if not line:
                stderr = self._proc.stderr.read() if self._proc.stderr else ''
                rc = self._proc.poll()
                raise RuntimeError(
                    f'MCP server closed stdout while waiting for id={request_id} (rc={rc}): {stderr[-1000:]}'
                )
            text = line.strip()
            if not text:
                continue
            message = json.loads(text)
            if message.get('id') == request_id:
                return message
            if message.get('method') == 'notifications/tools/list_changed':
                self._adaptation_routes = None
                self.compatibility = {}

    def request(self, method, params=None):
        self._next_id += 1
        rid = self._next_id
        payload = {'jsonrpc': '2.0', 'id': rid, 'method': method}
        if params is not None:
            payload['params'] = params
        self._send(payload)
        resp = self._recv_id(rid)
        if 'error' in resp:
            raise RuntimeError(f'MCP {method} error: {resp["error"]}')
        return resp.get('result', {})

    def notify(self, method, params=None):
        payload = {'jsonrpc': '2.0', 'method': method}
        if params is not None:
            payload['params'] = params
        self._send(payload)

    def list_native_tools(self):
        """Read the native directory, including all pages, without adding aliases."""
        page = self.request('tools/list')
        tools = list(page['tools'])
        seen = set()
        while cursor := page.get('nextCursor'):
            if cursor in seen:
                raise RuntimeError('Native tools/list returned a repeated cursor')
            seen.add(cursor)
            page = self.request('tools/list', {'cursor': cursor})
            tools.extend(page['tools'])
        return tools

    def list_tools(self):
        """Expose native tools and any additional stable workbench names."""
        tools = self.list_native_tools()
        if self._server_name != 'effectcraft':
            return tools
        self._adaptation_routes = craft_adaptation.routes_for(tools)
        self.compatibility = craft_adaptation.decisions_for(self._adaptation_routes)
        return craft_adaptation.public_catalog(tools, self._adaptation_routes, self.compatibility)

    def call_tool(self, name, arguments=None):
        arguments = arguments or {}
        lookup = craft_adaptation.essential_lookup(self._server_name, name, arguments)
        if lookup is not None:
            instance = self.call_tool('execute_command', {'command': 'essential.instance', 'params': lookup})
            arguments = craft_adaptation.essential_named_args(arguments, instance)
        native_name = name
        if self._server_name == 'effectcraft' and name in craft_adaptation.ALIASES:
            if self._adaptation_routes is None:
                self.list_tools()
            native_name, arguments, decision = craft_adaptation.prepare_call(
                name, arguments, self._adaptation_routes[name],
            )
            if decision:
                LOGGER.warning('Craft MCP adaptation %s', json.dumps(decision, sort_keys=True))
        return self.call_native_tool(native_name, arguments)

    def call_native_tool(self, name, arguments):
        """Send exactly one request using the selected native declaration."""
        result = self.request('tools/call', {'name': name, 'arguments': arguments})
        is_err = result.get('isError', False)
        contents = result.get('content', [])
        if any(item.get('type') == 'image' for item in contents) and not is_err:
            return contents
        parsed = []
        for item in contents:
            if item.get('type') == 'text':
                raw = item.get('text', '')
                try:
                    parsed.append(json.loads(raw))
                except ValueError:
                    parsed.append(raw)
            else:
                parsed.append(item)
        value = parsed[0] if len(parsed) == 1 else parsed
        if is_err:
            raise RuntimeError(f'MCP tool {name} failed: {value}')
        return value

    def close(self):
        if self._proc is None:
            return 0, ''
        proc = self._proc
        self._proc = None
        self._server_name = None
        self.server_version = None
        self._adaptation_routes = None
        self.compatibility = {}
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait()
        stderr = proc.stderr.read() if proc.stderr else ''
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        return rc, stderr


def extract_png_bytes(tool_result):
    """Extract raw PNG bytes from an inline MCP image content reply."""
    import base64

    items = tool_result if isinstance(tool_result, list) else [tool_result]
    for item in items:
        if isinstance(item, dict) and item.get('type') == 'image' and 'data' in item:
            return base64.b64decode(item['data'])
    return None
