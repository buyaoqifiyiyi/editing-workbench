"""Exercise real native bridge clients against an isolated loopback control-protocol fixture."""
import base64
import hashlib
import hmac
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import threading

from PIL import Image

from openedit_engine.api import console_python
from craft_rpc import CraftMcpClient, extract_png_bytes


def _control_proof(token, role, client_nonce, server_nonce):
    key = token.lower().encode('ascii')
    message = f'photocraft-control-v1 {role}\n{client_nonce.lower()}\n{server_nonce.lower()}'.encode('ascii')
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def verify(job, temp_root, screenshot, session_call, *, effectcraft_token=None):
    token = effectcraft_token if effectcraft_token is not None else os.environ.get('EFFECTCRAFT_CONTROL_TOKEN') or ''

    class Control(socketserver.StreamRequestHandler):
        def handle(self):
            nonces = None
            for line in self.rfile:
                request = json.loads(line)
                method = request['method']
                params = request.get('params', {})
                if method == 'auth.challenge':
                    client_nonce = str(params.get('clientNonce', ''))
                    server_nonce = secrets.token_hex(32)
                    nonces = (client_nonce, server_nonce)
                    response = {
                        'id': request['id'], 'ok': True,
                        'result': {'serverNonce': server_nonce, 'serverProof': _control_proof(token, 'server', client_nonce, server_nonce)},
                    }
                    self.wfile.write((json.dumps(response) + '\n').encode())
                    continue
                if method == 'auth':
                    if nonces is not None:
                        ok = bool(token) and hmac.compare_digest(
                            str(params.get('proof', '')).lower(),
                            _control_proof(token, 'client', *nonces),
                        )
                    else:
                        ok = bool(token) and hmac.compare_digest(str(params.get('token', '')).lower(), token.lower())
                    response = ({'id': request['id'], 'ok': True, 'result': {'authenticated': True}} if ok
                                else {'id': request['id'], 'ok': False, 'error': 'authentication required'})
                    self.wfile.write((json.dumps(response) + '\n').encode())
                    continue
                self.server.requests.append((method, params))
                response = {'id': request['id'], 'ok': True, 'result': {'handled': method}}
                if method == 'ui.screenshot':
                    if 'path' in params:
                        path = Path(params['path']).resolve()
                        if not path.is_relative_to(temp_root) or path.exists() or path.suffix != '.png':
                            response.update(ok=False, error='Unexpected screenshot target')
                        else:
                            Image.new('RGB', (12, 8), (33, 102, 210)).save(path, format='PNG')
                    elif params.get('base64'):
                        buffer = BytesIO()
                        Image.new('RGB', (12, 8), (33, 102, 210)).save(buffer, format='PNG')
                        response['result'] = {
                            'png': base64.b64encode(buffer.getvalue()).decode('ascii'),
                            'width': 12,
                            'height': 8,
                        }
                    else:
                        response.update(ok=False, error='Unexpected screenshot target')
                self.wfile.write((json.dumps(response) + '\n').encode())

    report = {}
    with socketserver.ThreadingTCPServer(('127.0.0.1', 0), Control) as server:
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for backend in ('filmcraft', 'effectcraft'):
                server.requests = []
                params = {'backend': backend, 'bridge_port': server.server_address[1]}
                catalog = job('craft-tools', params)
                steps = [
                    ('ui_inspect', {}, 'ui.inspect'), ('ui_elements', {'prefix': 'tools.'}, 'ui.elements'),
                    ('ui_click', {'id': 'tools.Select'}, 'ui.click'),
                    ('ui_drag', {'from': {'x': 10, 'y': 10}, 'to': {'x': 12, 'y': 12}}, 'ui.drag'),
                    ('ui_key', {'key': 'Space'}, 'ui.key'), ('ui_type', {'text': '字幕'}, 'ui.type'),
                ]
                if backend == 'effectcraft':
                    steps.append(('ui_set', {'tool': 'Select'}, 'ui.set'))
                generic = 'ui_control' if backend == 'filmcraft' else 'control'
                steps.append((generic, {'method': 'ui.inspect', 'params': {}}, 'ui.inspect'))
                shot = 'ui_screenshot' if backend == 'filmcraft' else 'screenshot'
                steps.append((shot, {}, 'ui.screenshot'))
                calls = [{'tool': name, 'arguments': args} for name, args, _ in steps]
                result = job('craft-tools', {**params, 'calls': calls})
                if result['mode'] != 'bridge' or len(result['results']) != len(calls):
                    raise ValueError(f'{backend}: missing bridge results')
                if [method for method, _ in server.requests] != [method for _, _, method in steps]:
                    raise ValueError(f'{backend}: unexpected control methods {server.requests}')
                if server.requests[5][1].get('text') != '字幕':
                    raise ValueError(f'{backend}: native bridge lost the requested text')
                with Image.open(BytesIO(extract_png_bytes(result['results'][-1]))) as actual:
                    if actual.size != (12, 8) or actual.convert('RGB').getpixel((0, 0)) != (33, 102, 210):
                        raise ValueError(f'{backend}: incorrect screenshot payload')
                with Image.open(BytesIO(screenshot(params))) as inline:
                    if (inline.format != 'PNG' or inline.size != (12, 8)
                            or inline.convert('RGB').getpixel((0, 0)) != (33, 102, 210)):
                        raise ValueError(f'{backend}: incorrect inline MCP screenshot')
                server.requests = []
                opened = session_call('craft_session', {'action': 'open', **params})
                if opened.is_error:
                    raise ValueError(f'{backend}: could not open a persistent bridge: {opened.content}')
                session = json.loads(opened.content[0].text)
                handle = {'session_id': session['session_id']}
                test_calls = (
                    ('ui_inspect', {}, 'ui.inspect'),
                    ('ui_click', {'id': 'tools.Select'}, 'ui.click'),
                    (shot, {}, 'ui.screenshot'),
                )
                if backend == 'effectcraft':
                    test_calls += (('execute_command', {'command': 'window.panel', 'params': {'panel': 'project'}},
                                    'engine.execute'),)
                try:
                    listed = session_call('craft_session', {'action': 'list', **handle})
                    available = json.loads(listed.content[0].text)['tools']
                    if listed.is_error or session['mode'] != 'bridge' or not any(t['name'] == 'ui_click' for t in available):
                        raise ValueError(f'{backend}: persistent bridge did not list desktop tools')
                    for name, arguments, _ in test_calls:
                        reply = session_call('craft_session', {
                            'action': 'call', **handle, 'tool': name, 'arguments': arguments,
                        })
                        if reply.is_error:
                            raise ValueError(f'{backend}: {name} failed in persistent bridge: {reply.content}')
                        if name == shot and not any(item.type == 'image' for item in reply.content):
                            raise ValueError(f'{backend}: persistent bridge screenshot did not return an image')
                finally:
                    closed = session_call('craft_session', {'action': 'close', **handle})
                    if closed.is_error or not json.loads(closed.content[0].text)['closed']:
                        raise ValueError(f'{backend}: persistent bridge did not disconnect')
                if [method for method, _ in server.requests] != ['ui.inspect', *[method for _, _, method in test_calls]]:
                    raise ValueError(f'{backend}: unexpected persistent bridge routing {server.requests}')
                server.requests = []
                cmd = [console_python(), '-I', '-m', 'openedit_engine', 'craft-session',
                       '--backend', backend, '--bridge-port', server.server_address[1]]
                cli_env = {'FILMCRAFT_CONTROL_TOKEN': 'openedit-test-session'}
                if token:
                    cli_env['EFFECTCRAFT_CONTROL_TOKEN'] = token
                with CraftMcpClient(cmd, env=cli_env) as native:
                    direct = native.call_tool('ui_inspect', {})
                if direct != {'handled': 'ui.inspect'} or [method for method, _ in server.requests] != ['ui.inspect']:
                    raise ValueError(f'{backend}: CLI stdio did not connect to the same desktop protocol')
                used = {name for name, _, _ in steps}
                report[backend] = {'routed_tools': sorted(used), 'tool_count': len(catalog['tools']),
                                   'inline_screenshot': 'passed',
                                   'cli_stdio': 'passed',
                                   'persistent_session': {'status': 'passed', 'methods': [s[2] for s in test_calls]},
                                   'other_bridge_tools': sorted(t['name'] for t in catalog['tools']
                                                                if t['requires_desktop'] and t['name'] not in used)}
        finally:
            server.shutdown()
            thread.join()
    with socket.socket() as reserved:
        reserved.bind(('127.0.0.1', 0))
        port = reserved.getsockname()[1]
        for backend in ('filmcraft', 'effectcraft'):
            refused = session_call('craft_session', {'action': 'open', 'backend': backend, 'bridge_port': port})
            if not refused.is_error or 'bridge' not in refused.content[0].text:
                raise ValueError(f'{backend}: did not reject an unreachable desktop bridge during open')

    panel = {'command': 'window.panel', 'params': {'panel': 'project'}}
    headless_steps = (
        {'tool': 'execute_command', 'arguments': panel},
        {'tool': 'batch', 'arguments': {'steps': [panel]}},
        {'tool': 'command_batch', 'arguments': {'steps': [{'id': panel['command'], 'params': panel['params']}]}},
    )
    for step in headless_steps:
        try:
            job('craft-tools', {'backend': 'effectcraft', 'calls': [step]})
        except RuntimeError as exc:
            if 'window.panel' not in str(exc) or 'bridge_port' not in str(exc):
                raise
        else:
            raise ValueError(f"Headless {step['tool']} reported an unapplied panel command as successful")
    raw = job('craft-tools', {'backend': 'effectcraft', 'calls': [{**headless_steps[0], 'native': True}]})
    if raw['results'] != [{'frontend': 'window.panel'}]:
        raise ValueError('Raw EC diagnostics did not preserve the native frontend marker')
    try:
        job('effectcraft-exec', {'commands': json.dumps([{'command': 'comp.new'}, panel])})
    except RuntimeError as exc:
        if 'window.panel' not in str(exc) or 'bridge_port' not in str(exc):
            raise
    else:
        raise ValueError('effectcraft-exec reported the unapplied panel command as successful')
    opened = session_call('craft_session', {'action': 'open', 'backend': 'effectcraft'})
    if opened.is_error:
        raise ValueError(f'Could not open the headless EC fixture: {opened.content}')
    handle = {'session_id': json.loads(opened.content[0].text)['session_id']}
    try:
        for step in headless_steps:
            denied = session_call('craft_session', {'action': 'call', **handle, **step})
            if not denied.is_error or 'bridge_port' not in denied.content[0].text:
                raise ValueError(f"Headless session {step['tool']} did not report the pending panel command")
    finally:
        session_call('craft_session', {'action': 'close', **handle})
    return {'status': 'passed', 'endpoint': 'loopback protocol fixture', 'backends': report,
            'unreachable_port': 'rejected', 'legacy_exec_frontend': 'rejected',
            'headless_frontend': sorted(step['tool'] for step in headless_steps)}
