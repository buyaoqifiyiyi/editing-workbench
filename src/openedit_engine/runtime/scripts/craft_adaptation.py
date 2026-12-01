"""Adapt native Craft MCP replies and tool declarations for the workbench."""
import json
from pathlib import Path
import re

CATALOG_FIELDS = {'filter': 'string', 'enabled_only': 'boolean', 'schemas': 'boolean', 'compact': 'boolean'}
COMMAND_FIELDS = {'command', 'id'}
ALIASES = {
    'list_commands': 'command_list',
    'command_list': 'list_commands',
    'execute_command': 'command_run',
    'command_run': 'execute_command',
}
DEFAULT_FIELDS = {'execute_command': 'command', 'command_run': 'id'}
EVIDENCE = 'https://github.com/storytold/effectcraft/blob/v0.26.0/docs/agents.md#tools'
METADATA = 'openedit_compatibility'


def filmcraft_search_bins(path):
    snapshot = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('project'), dict):
        raise ValueError('FilmCraft project copy did not contain a project object')
    bins = snapshot['project'].get('search_bins', [])
    if not isinstance(bins, list):
        raise ValueError('FilmCraft returned an unsupported search-bin format')
    seen = set()
    result = []
    for row in bins:
        if (not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] <= 0
                or row['id'] in seen or not isinstance(row.get('name'), str) or not isinstance(row.get('query'), dict)):
            raise ValueError('FilmCraft returned an invalid search bin')
        seen.add(row['id'])
        result.append({'bin': row['id'], 'name': row['name'], 'query': row['query']})
    return {'bins': result}


def essential_lookup(backend, tool, arguments):
    """EC treats a nonnumeric optional selector as if it were omitted (all overrides)."""
    if backend != 'effectcraft' or tool not in ('command_run', 'execute_command', 'batch', 'command_batch'):
        return None
    batch = tool in ('batch', 'command_batch')
    steps = arguments.get('steps', []) if batch else [arguments]
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            continue
        command = step.get('command') or step.get('id')
        params = step.get('params')
        if (command not in ('essential.revert', 'essential.pushToComp')
                or not isinstance(params, dict) or 'control' not in params):
            continue
        selector = params['control']
        if type(selector) is int and 0 < selector < 2**64:
            continue
        if batch and isinstance(selector, str):
            reference = re.fullmatch(r'\$([1-9][0-9]*)\.(control|controls\.[0-9]+(?:\.control)?|mirrors\.[0-9]+)', selector)
            if reference and int(reference[1]) < index:
                producer = steps[int(reference[1]) - 1]
                if not isinstance(producer, dict):
                    raise ValueError(f'{command}: invalid step referenced by {selector}')
                source = producer.get('command') or producer.get('id')
                field = reference[2]
                if ((source == 'essential.instance' and field.endswith('.control'))
                        or (source == 'essential.addProperty' and field.split('.')[-1].isdigit())
                        or (field == 'control' and source in (
                            'essential.addGroup', 'essential.addComment', 'essential.addMedia', 'essential.addMirror',
                            'essential.rename', 'essential.move', 'essential.linkProperty', 'essential.unlinkProperty'))
                        or (field == 'control' and source == 'essential.set' and 'item' in producer.get('params', {}))):
                    continue
        if not batch and isinstance(selector, str) and selector and 'layer' in params:
            return {'layer': params['layer']}
        raise ValueError(f'{command}: use a numeric control ID from essential.instance, '
                         'or omit control to apply to all overrides')
    return None


def essential_named_args(arguments, instance):
    params = arguments['params']
    matches = [c['control'] for c in instance['controls'] if c['name'] == params['control']]
    if len(matches) != 1 or type(matches[0]) is not int or not 0 < matches[0] < 2**64:
        raise ValueError(f"Expected one instance control named {params['control']!r}; inspect essential.instance for its ID")
    return {**arguments, 'params': {**params, 'control': matches[0]}}


def graph_command(backend, name, arguments):
    if backend == 'effectcraft' and name in ('command_run', 'execute_command'):
        command = arguments.get('command') or arguments.get('id')
        if command in ('comp.flowchart', 'comp.miniFlowchart'):
            return command
    return None


def graph_script(command):
    source = Path(__file__).with_name('composition_graph.jsx').read_text(encoding='utf-8')
    local = 'true' if command == 'comp.miniFlowchart' else 'false'
    return {'name': 'Inspect composition sources', 'code': source.rstrip() + '(' + local + ')'}


def graph_result(marker, script):
    if not isinstance(script, dict) or not script.get('ok') or not isinstance(script.get('result'), dict):
        raise ValueError(f'EffectCraft could not inspect composition sources: {script}')
    return {**marker, 'graph': script['result']}


def checks_missing_footage(backend, tool, arguments):
    params = arguments.get('params')
    return (backend == 'effectcraft' and tool in DEFAULT_FIELDS
            and (arguments.get('command') or arguments.get('id')) == 'file.findMissing'
            and isinstance(params, dict) and params.get('what') == 'footage')


MISSING_FOOTAGE_SCRIPT = {
    'name': 'Check linked footage files',
    'code': '''(function () {
        var result = [];
        for (var i = 1; i <= app.project.numItems; i++) {
            var item = app.project.item(i);
            var file = item.file;
            if (file && file.fsName && file.exists === false) result.push(item.id);
        }
        return result;
    })()''',
}


def missing_footage_result(native, script):
    missing = script.get('result') if isinstance(script, dict) and script.get('ok') is True else None
    if not isinstance(missing, list) or any(type(item) is not int or item <= 0 for item in missing):
        raise ValueError('EffectCraft could not verify the linked footage files')
    return {**native, 'items': list(dict.fromkeys([*native['items'], *missing]))}


def result_status_field(backend, tool, arguments):
    if tool == 'command_batch':
        return 'failed'
    if backend == 'effectcraft' and (tool == 'run_script' or
            (tool in ('execute_command', 'command_run') and
             (arguments.get('command') or arguments.get('id')) == 'script.run')):
        return 'ok'
    return None


def reports_failure(field, result):
    if not isinstance(result, dict):
        return False
    return (field == 'failed' and bool(result.get('failed'))) or (field == 'ok' and result.get('ok') is False)


def pending_desktop_action(tool, result):
    """Identify a native request for UI dispatch that a headless engine cannot perform."""
    if not isinstance(result, dict):
        return None
    rows = result.get('results')
    if tool in ('batch', 'command_batch') and isinstance(rows, list):
        for index, row in enumerate(rows, 1):
            step = row.get('result', row) if tool == 'command_batch' and isinstance(row, dict) else row
            action = pending_desktop_action('execute_command', step)
            if action:
                return f'Batch step {index}: {action} Earlier steps may already have run.'
    if tool in DEFAULT_FIELDS and result.keys() == {'frontend'} and isinstance(result['frontend'], str):
        return f"{result['frontend']} requires an open desktop connection. Pass its bridge_port when opening the session."
    return None


def finish_headless(backend, tool, arguments, result, invoke):
    graph = graph_command(backend, tool, arguments)
    if graph and result == {'frontend': graph}:
        result = graph_result(result, invoke('run_script', graph_script(graph)))
    if checks_missing_footage(backend, tool, arguments) and isinstance(result, dict) and 'items' in result:
        result = missing_footage_result(result, invoke('run_script', MISSING_FOOTAGE_SCRIPT))
    action = pending_desktop_action(tool, result)
    if action:
        raise ValueError(action)
    return result


def _signature(tool, name):
    """Recognize the documented input shape, without interpreting unfamiliar constraints."""
    schema = tool.get('inputSchema', {})
    if not isinstance(schema, dict) or schema.get('type') != 'object' or schema.keys() - {
        '$schema', 'type', 'properties', 'required', 'additionalProperties', 'title', 'description',
    }:
        return None
    properties = schema.get('properties', {})
    required = schema.get('required', [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        return None

    def field_matches(key, kind):
        field = properties.get(key)
        if not isinstance(field, dict) or field.get('type') != kind:
            return False
        allowed = {'type', 'description', 'title', 'default'}
        if kind == 'object' and field.get('additionalProperties') is True:
            allowed.add('additionalProperties')
        return field.keys() <= allowed

    if name not in DEFAULT_FIELDS:
        return () if not required and all(field_matches(key, kind) for key, kind in CATALOG_FIELDS.items()) else None
    if not field_matches('params', 'object'):
        return None
    fields = tuple(key for key in (DEFAULT_FIELDS[name], DEFAULT_FIELDS[ALIASES[name]])
                   if field_matches(key, 'string') and all(item == key for item in required))
    return fields or None


def routes_for(tools):
    native = {tool['name']: tool for tool in tools}
    signatures = {name: _signature(native[name], name) for name in ALIASES if name in native}
    routes = {}
    for name, alias in ALIASES.items():
        target = name if signatures.get(name) is not None else alias
        fields = signatures.get(target)
        routes[name] = (native[target], fields) if fields is not None else None
    return routes


def command_input_contract(name, schema):
    """Use the single logical command selector accepted by prepare_call for known dispatcher shapes."""
    fields = _signature({'inputSchema': schema}, name) if name in DEFAULT_FIELDS else None
    if not fields:
        return schema
    properties = {key: value for key, value in schema['properties'].items() if key not in fields}
    properties['command'] = schema['properties'][fields[0]]
    return {**schema, 'properties': properties, 'required': ['command']}


def decisions_for(routes):
    decisions = {}
    for name, route in routes.items():
        if route is None:
            decisions[name] = {'status': 'unavailable', 'reason': 'No compatible declared input schema',
                               'evidence': EVIDENCE}
            continue
        tool, fields = route
        if tool['name'] != name or (fields and DEFAULT_FIELDS[name] not in fields):
            decisions[name] = route_receipt(name, tool['name'], {
                DEFAULT_FIELDS[name]: fields[0],
            } if fields and DEFAULT_FIELDS[name] not in fields else {})
    return decisions


def route_receipt(name, target, parameter_map):
    return {'status': 'adapted', 'requested_tool': name, 'native_tool': target,
            'parameter_map': parameter_map, 'evidence': EVIDENCE}


def public_catalog(tools, routes, decisions):
    """Append stable names that are missing from the native view."""
    names = {tool['name'] for tool in tools}
    projected = list(tools)
    for name, route in routes.items():
        if name in names or route is None:
            continue
        tool, fields = route
        schema = tool['inputSchema']
        if fields:
            public_key = DEFAULT_FIELDS[name]
            properties = {key: value for key, value in schema['properties'].items() if key not in COMMAND_FIELDS}
            properties[public_key] = schema['properties'].get(public_key, schema['properties'][fields[0]])
            projected_schema = {**schema, 'properties': properties, 'required': [public_key]}
        else:
            projected_schema = schema
        projected.append({**tool, 'name': name, 'inputSchema': projected_schema, METADATA: decisions[name]})
    return projected


def prepare_call(name, arguments, route):
    """Decide on one wire call before sending any potentially mutating request."""
    if route is None:
        raise ValueError(f'EffectCraft {name}: no compatible declared input schema')
    tool, fields = route
    target = tool['name']
    parameter_map = {}
    if fields:
        provided = COMMAND_FIELDS & arguments.keys()
        if target == name and provided.issubset(fields):
            return target, arguments, None
        if len(provided) != 1:
            raise ValueError(f'EffectCraft {name}: provide exactly one of command or id')
        source = next(iter(provided))
        if source not in fields:
            arguments = dict(arguments)
            arguments[fields[0]] = arguments.pop(source)
            parameter_map[source] = fields[0]
    if target != name or parameter_map:
        unknown = arguments.keys() - tool['inputSchema']['properties'].keys()
        if unknown:
            raise ValueError(f'EffectCraft {name}: undeclared arguments for {target}: {", ".join(sorted(unknown))}')
        if fields:
            command = next(arguments[key] for key in fields if key in arguments)
            if not isinstance(command, str) or not command:
                raise ValueError(f'EffectCraft {name}: command id must be a non-empty string')
            if 'params' in arguments and not isinstance(arguments['params'], dict):
                raise ValueError(f'EffectCraft {name}: params must be an object for {target}')
        return target, arguments, route_receipt(name, target, parameter_map)
    return target, arguments, None
