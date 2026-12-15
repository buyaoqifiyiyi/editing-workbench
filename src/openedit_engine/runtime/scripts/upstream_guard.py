"""Upstream release tracking, real-binary MCP/CLI contract checks, and gated auto-upgrades."""
import contextlib
from datetime import datetime, timezone
import gzip
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import craft_adaptation
import craft_rpc
import effectcraft_backend
import file_hash
import filmcraft_backend
import runtime_common
from runtime_common import write_json_atomic as _write_json_atomic
import runtime_core as core
import runtime_paths
from openedit_engine import software_detection

TRACKED_REPOS = (
    ('filmcraft', 'storytold/filmcraft'),
    ('effectcraft', 'storytold/effectcraft'),
)

FILMCRAFT_REQUIRED_TOOLS = (
    'command_batch',
    'command_list',
    'command_run',
    'media_import',
    'project_inspect',
    'sequence_inspect',
    'doc_inspect',
    'render_frame',
    'render_preview',
)

FILMCRAFT_REQUIRED_COMMANDS = (
    'file.newProject',
    'file.newSequence',
    'file.saveAs',
    'file.exportMedia',
    'file.exportOtio',
    'file.exportFcpxml',
    'timeline.place',
    'timeline.select',
    'timeline.trim',
    'clip.speedDuration',
    'clip.fillFrame',
    'clip.fitToFrame',
    'clip.nest',
    'effects.apply',
    'effects.setParam',
    'effects.setInterpolation',
    'masks.add',
    'masks.set',
    'lumetri.setInputLut',
    'lumetri.setLook',
    'essentialSound.setType',
    'essentialSound.autoMatch',
    'sequence.applyVideoTransition',
    'sequence.applyAudioTransition',
    'markers.add',
    'captions.newTrack',
    'captions.setStyle',
    'captions.add',
    'graphics.newText',
    'graphics.set',
    'graphics.setCharStyle',
)

EFFECTCRAFT_REQUIRED_TOOLS = (
    'batch',
    'command_batch',
    'command_list',
    'command_run',
    'describe_command',
    'doc_inspect',
    'get_layer',
    'get_project',
    'get_property',
    'history',
    'open_project',
    'redo',
    'render_preview',
    'script_ui',
    'undo',
    'list_commands',
    'execute_command',
    'set_property',
    'add_effect',
    'add_keyframe',
    'run_script',
    'save_project',
    'render_frame',
    'list_fonts',
    'list_effects',
    'get_state',
    'get_comp',
)

EFFECTCRAFT_REQUIRED_COMMANDS = (
    'comp.new',
    'comp.setSwitch',
    'file.import',
    'layer.newSolid',
    'layer.newShape',
    'layer.newCamera',
    'layer.addItem',
    'layer.newText',
    'layer.setText',
    'layer.applyTextPreset',
    'layer.setBlendMode',
    'layer.setSwitch',
    'layer.enableTimeRemap',
    'layer.addMask',
    'layer.setMask',
    'anim.applyBuiltinPreset',
)


def _command_catalog(payload):
    """Index the declared commands without shortcuts or current project selection state."""
    items = payload.get('commands', []) if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return {}
    commands = {}
    for item in items:
        declaration = item if isinstance(item, dict) else {}
        cid = item if isinstance(item, str) else declaration.get('id') or declaration.get('command')
        if not isinstance(cid, str) or not cid.strip() or cid in commands:
            return {}
        commands[cid] = {key: declaration[key] for key in ('label', 'params', 'schema') if key in declaration}
    return commands


def _breaking_inputs(before, after):
    """Identify input paths whose declarations disappeared or became more restrictive."""
    changes = {}

    def record(kind, path):
        changes.setdefault(kind, []).append(path or '$')

    def compare(old, new, path):
        if isinstance(old, dict) and new is None:
            record('missing_declaration', path)
            return
        if not isinstance(old, dict) or not isinstance(new, dict):
            return
        old_type, new_type = old.get('type'), new.get('type')
        if new_type:
            accepted = set(new_type if isinstance(new_type, list) else [new_type])
            if 'number' in accepted:
                accepted.add('integer')
            if not old_type or set(old_type if isinstance(old_type, list) else [old_type]) - accepted:
                record('type', path)
        if 'minimum' in new and ('minimum' not in old or new['minimum'] > old['minimum']):
            record('minimum', path)
        if 'maximum' in new and ('maximum' not in old or new['maximum'] < old['maximum']):
            record('maximum', path)
        if 'enum' in new and ('enum' not in old or any(value not in new['enum'] for value in old['enum'])):
            record('enum', path)
        prefix = f'{path}.' if path else ''
        previous, current = old.get('properties', {}), new.get('properties', {})
        for key in sorted(set(new.get('required', [])) - set(old.get('required', []))):
            record('new_required', prefix + key)
        for key, child in previous.items():
            if key not in current:
                record('removed', prefix + key)
            else:
                compare(child, current[key], prefix + key)
        if 'items' in old and 'items' in new:
            compare(old['items'], new['items'], path + '[]')

    compare(before, after, '')
    return {kind: sorted(paths) for kind, paths in changes.items()}


def _tool_input_changes(app, before, after, routes):
    changes = {}
    for name, old_schema in before.items():
        route = routes.get(name, {})
        target = route.get('native_tool', name)
        if target not in after:
            continue
        new_schema = after[target]
        if old_schema == new_schema and name == target:
            continue
        if app == 'effectcraft':
            old_schema = craft_adaptation.command_input_contract(name, old_schema)
            new_schema = craft_adaptation.command_input_contract(target, new_schema)
        difference = _breaking_inputs(old_schema, new_schema)
        if difference:
            changes[name] = difference
    return changes


def _narrowed_effect_parameters(before, after):
    """Compare editable ranges and choices using native value IDs when the backend publishes them."""
    previous = {p['id']: p for p in before.get('paramInfo', [])}
    current = {p['id']: p for p in after.get('paramInfo', [])}
    changed = {}
    for key in sorted(previous.keys() & current.keys()):
        old, new = previous[key], current[key]
        reasons = []
        if old.get('type') != new.get('type'):
            reasons.append('type')
        for bound in ('min', 'max'):
            a, b = old.get(bound), new.get(bound)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                if (bound == 'min' and b > a) or (bound == 'max' and b < a):
                    reasons.append(bound)
        old_options, new_options = old.get('options'), new.get('options')
        if isinstance(old_options, list) and isinstance(new_options, list):
            if all(isinstance(option, str) for option in old_options):
                # FilmCraft stores choices by index. Inserting an item before an old choice changes its meaning.
                if new_options[:len(old_options)] != old_options:
                    reasons.append('choice_indices')
            else:
                old_values = [o['value'] for o in old_options if isinstance(o, dict) and 'value' in o]
                new_values = [o['value'] for o in new_options if isinstance(o, dict) and 'value' in o]
                if any(value not in new_values for value in old_values):
                    reasons.append('choice_values')
        if reasons:
            changed[key] = reasons
    return changed


def _effect_catalog(payload, *, filmcraft=False):
    """Index a complete native effect catalog by ID for release comparison."""
    items = payload.get('effects') if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return {}
    effects = {}
    fields = ('id', 'name', 'kind') if filmcraft else ('id', 'name', 'category')
    for item in items:
        if not isinstance(item, dict) or any(not isinstance(item.get(key), str) or not item[key].strip()
                                             for key in fields):
            return {}
        if item['id'] in effects:
            return {}
        if filmcraft:
            info = item.get('paramInfo')
            if (not isinstance(info, list) or not all(isinstance(p, dict) and isinstance(p.get('id'), str) for p in info)
                    or item.get('params') != [p['id'] for p in info]):
                return {}
            effects[item['id']] = {key: item[key] for key in ('name', 'kind', 'params', 'paramInfo')}
        else:
            effects[item['id']] = {'name': item['name'], 'category': item['category']}
            if 'params' in item:
                params = item['params']
                if not isinstance(params, list) or not all(isinstance(p, dict) and isinstance(p.get('id'), str) for p in params):
                    return {}
                effects[item['id']].update(params=[p['id'] for p in params], paramInfo=params)
    return effects


def _probe_craft_contract(app_id, cli_finder, backend_info, required_tools, list_cmd_tool, required_commands, inventory):
    """Run live MCP handshake and verify required tools and command IDs."""
    base = {
        'version': backend_info.get('version'),
        'path': backend_info.get('path'),
        'verified_baseline': backend_info.get('verified_baseline'),
        'verified_range': backend_info.get('verified_range'),
        'version_status': backend_info.get('version_status'),
        'warning': backend_info.get('warning'),
        'contract_ok': False,
        'tool_count': 0,
        'command_count': 0,
        'missing_tools': list(required_tools),
        'missing_commands': list(required_commands),
        'error': None,
    }
    try:
        cli_path = cli_finder()
        base['path'] = cli_path
        with craft_rpc.CraftMcpClient([cli_path, 'mcp']) as client:
            tools = {tool['name']: tool for tool in client.list_tools()
                     if isinstance(tool, dict) and tool.get('name')}
            compatibility = getattr(client, 'compatibility', {})
            schemas = {name: tool.get('inputSchema', {}) for name, tool in tools.items()
                       if craft_adaptation.METADATA not in tool}
            tool_names = set(schemas)
            available = {name for name in tools if compatibility.get(name, {}).get('status') != 'unavailable'}
            missing_tools = [name for name in required_tools if name not in available]
            base['compatibility'] = compatibility
            commands = {}
            if list_cmd_tool in available:
                declaration = tools[list_cmd_tool].get('inputSchema') or {}
                options = {'schemas': True} if inventory and 'schemas' in declaration.get('properties', {}) else {}
                commands = _command_catalog(client.call_tool(list_cmd_tool, options))
                if not commands:
                    base['error'] = f'{app_id} {list_cmd_tool}: empty or invalid native command catalog'
            missing_commands = [cid for cid in required_commands if cid not in commands]
            effects = {}
            if inventory and app_id == 'filmcraft' and 'effects.list' in commands and 'command_run' in available:
                try:
                    effects = _effect_catalog(client.call_tool('command_run', {
                        'id': 'effects.list', 'params': {'detail': True},
                    }), filmcraft=True)
                except (ValueError, RuntimeError, OSError) as exc:
                    base['effect_catalog_error'] = str(exc)
            if inventory and app_id == 'effectcraft' and 'list_effects' in tool_names:
                try:
                    effects = _effect_catalog(client.call_tool('list_effects', {}))
                except (ValueError, RuntimeError, OSError) as exc:
                    base['effect_catalog_error'] = str(exc)
        if inventory:
            base['inventory'] = {'tools': sorted(tool_names), 'tool_schemas': schemas,
                                 'commands': dict(sorted(commands.items()))}
            if Path(cli_path).is_file():
                try:
                    # Native tools/list is served by the CLI. Reserve an unused port to avoid touching an open editor.
                    with socket.socket() as endpoint:
                        endpoint.bind(('127.0.0.1', 0))
                        port = str(endpoint.getsockname()[1])
                        address = f'127.0.0.1:{port}' if app_id == 'filmcraft' else port
                        with craft_rpc.CraftMcpClient([cli_path, 'mcp', '--bridge', address]) as bridge:
                            declarations = bridge.list_tools()
                            base['inventory']['bridge_tool_schemas'] = {
                                t['name']: t.get('inputSchema', {}) for t in declarations if craft_adaptation.METADATA not in t
                            }
                            base['bridge_compatibility'] = bridge.compatibility
                except (ValueError, RuntimeError, OSError) as exc:
                    base['bridge_catalog_error'] = str(exc)
                try:
                    help_text = core.run([str(cli_path), '--help'], timeout=10)
                    lines = (help_text.stdout + '\n' + help_text.stderr).splitlines()
                    base['inventory']['cli_help'] = [line.strip() for line in lines if line.strip()]
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    base['cli_help_error'] = str(exc)
            if effects:
                base['inventory']['effects'] = dict(sorted(effects.items()))
        base['tool_count'] = len(tool_names)
        base['command_count'] = len(commands)
        base['missing_tools'] = missing_tools
        base['missing_commands'] = missing_commands
        base['contract_ok'] = not missing_tools and not missing_commands and not base['error']
        return base
    except (ValueError, RuntimeError, OSError) as exc:
        base['error'] = f'{app_id} MCP 契约检查失败: {exc}'
        return base


def _generate_fixture_clip(ffmpeg_bin, out_path, *, video_filter, freq_hz):
    core.run([
        ffmpeg_bin, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-f', 'lavfi', '-i', video_filter,
        '-f', 'lavfi', '-i', f'sine=frequency={freq_hz}:sample_rate=48000:duration=1.5',
        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '96k',
        str(out_path),
    ], timeout=60)


def _run_micro_e2e(work_dir, *, output_kept):
    """Build and strictly verify a miniature multi-feature project against real binaries."""
    import open_engine

    t0 = time.monotonic()
    ffmpeg_bin = core.tool('ffmpeg')
    media_dir = work_dir / 'media'
    media_dir.mkdir(parents=True, exist_ok=True)
    clip_a = media_dir / 'clip_a.mp4'
    clip_b = media_dir / 'clip_b.mp4'
    _generate_fixture_clip(ffmpeg_bin, clip_a, video_filter='testsrc2=size=640x360:rate=30:duration=1.5', freq_hz=440)
    _generate_fixture_clip(ffmpeg_bin, clip_b, video_filter='color=c=#1E293B:s=640x360:r=30:d=1.5', freq_hz=660)

    plan_path = work_dir / 'edit-plan.json'
    plan = {
        'schema_version': 2,
        'name': 'contract-regression',
        'canvas': {'width': 640, 'height': 360, 'fps': 30},
        'clips': [
            {
                'path': str(clip_a),
                'start': 0.0,
                'duration': 1.5,
                'volume': 0.5,
                'grading': {'exposure': 0.1, 'contrast': 5, 'saturation': 105},
                'mask': {
                    'shape': 'ellipse',
                    'center_x': 0.5,
                    'center_y': 0.5,
                    'width': 0.6,
                    'height': 0.6,
                    'feather': 0,
                },
            },
            {
                'path': str(clip_b),
                'start': 1.5,
                'duration': 1.5,
                'volume': 0.5,
                'transition': {'name': 'Cross Dissolve', 'duration': 0.3, 'edge': 'in'},
            },
        ],
        'captions': [
            {
                'text': '契约回归测试',
                'start': 0.2,
                'duration': 1.2,
                'highlights': [{'start': 0, 'end': 2, 'color': '#FACC15'}],
            },
        ],
        'overlays': [
            {
                'name': 'contract_lt',
                'track': 'overlay',
                'start': 0.4,
                'duration': 1.8,
                'recipe': 'lower_third',
                'params': {'title': '契约回归', 'subtitle': 'OpenEdit 实机验收'},
            },
        ],
    }
    core.write_json(plan_path, plan)

    proj_out = work_dir / 'build'
    mp4_path = work_dir / 'final.mp4'
    otio_path = work_dir / 'timeline.otio'
    fcpxml_path = work_dir / 'timeline.fcpxml'
    report = open_engine.build(
        plan_path,
        proj_out,
        preview_times=[0.8],
        export_path=mp4_path,
        export_otio=otio_path,
        export_fcpxml=fcpxml_path,
        use_overlay_cache=False,
    )

    previews = report.get('previews') or []
    overlays = report.get('overlays') or []
    export_info = report.get('export') or {}
    overlay_pix_fmt = (overlays[0].get('overlay_video') or {}).get('pix_fmt') if overlays else None
    preview_ok = bool(previews) and all(Path(p['path']).is_file() and Path(p['path']).stat().st_size > 0 for p in previews)
    interchange_ok = otio_path.is_file() and otio_path.stat().st_size > 0 and fcpxml_path.is_file() and fcpxml_path.stat().st_size > 0
    project_ok = Path(report.get('project', '')).is_file()
    decode_ok = export_info.get('strict_decode') == 'passed' and mp4_path.is_file()
    alpha_ok = overlay_pix_fmt == 'yuva444p12le' and overlays[0]['overlay_video'].get('strict_decode') == 'passed'
    passed = bool(report.get('status') == 'passed' and project_ok and preview_ok and interchange_ok and decode_ok and alpha_ok)

    return {
        'status': 'passed' if passed else 'failed',
        'elapsed_seconds': round(time.monotonic() - t0, 3),
        'strict_decode': export_info.get('strict_decode'),
        'overlay_pix_fmt': overlay_pix_fmt,
        'preview_count': len(previews),
        'interchange_formats': sorted(report.get('interchange', {}).keys()),
        'output_kept': output_kept,
        'output_dir': str(work_dir) if output_kept else None,
    }


@contextlib.contextmanager
def _temp_cli_env(filmcraft_cli=None, effectcraft_cli=None):
    overrides = {}
    if filmcraft_cli is not None:
        overrides['OPENEDIT_FILMCRAFT_CLI'] = str(filmcraft_cli)
    if effectcraft_cli is not None:
        overrides['OPENEDIT_EFFECTCRAFT_CLI'] = str(effectcraft_cli)
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, orig in previous.items():
            if orig is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = orig


def contract_check(*, out_dir=None, skip_e2e=False, filmcraft_cli=None, effectcraft_cli=None, inventory=False):
    """Verify real FilmCraft/EffectCraft MCP tools, required commands, and optional micro E2E build."""
    previous = {}
    for app, candidate, finder, list_tool in (
        ('filmcraft', filmcraft_cli, filmcraft_backend.find_cli, 'command_list'),
        ('effectcraft', effectcraft_cli, effectcraft_backend.find_cli, 'list_commands'),
    ):
        if candidate is not None:
            try:
                installed = finder()
                if Path(installed).resolve() != Path(candidate).resolve():
                    previous[app] = _probe_craft_contract(app, lambda: installed, {}, (list_tool,), list_tool, (), True)
            except software_detection.CraftCliNotInstalled:
                continue
            except (OSError, RuntimeError, ValueError) as exc:
                previous[app] = {'error': str(exc)}
    with _temp_cli_env(filmcraft_cli=filmcraft_cli, effectcraft_cli=effectcraft_cli):
        backends = software_detection.detect_backends()
        fc_res = _probe_craft_contract(
            'filmcraft',
            filmcraft_backend.find_cli,
            backends['filmcraft'],
            FILMCRAFT_REQUIRED_TOOLS,
            'command_list',
            FILMCRAFT_REQUIRED_COMMANDS,
            inventory or 'filmcraft' in previous,
        )
        ec_res = _probe_craft_contract(
            'effectcraft',
            effectcraft_backend.find_cli,
            backends['effectcraft'],
            EFFECTCRAFT_REQUIRED_TOOLS,
            'list_commands',
            EFFECTCRAFT_REQUIRED_COMMANDS,
            inventory or 'effectcraft' in previous,
        )
        for app, result in (('filmcraft', fc_res), ('effectcraft', ec_res)):
            if app not in previous:
                continue
            old, new = previous[app].get('inventory'), result.get('inventory')
            if old is not None and new is not None and previous[app]['contract_ok']:
                result['changes_from_installed'] = {}
                include_effects = old.get('effects') and new.get('effects')
                areas = ['tool_schemas', 'commands']
                if include_effects:
                    areas.append('effects')
                if old.get('bridge_tool_schemas') and new.get('bridge_tool_schemas'):
                    areas.append('bridge_tool_schemas')
                for key in areas:
                    before, after = old[key], new[key]
                    changes = {
                        'added': sorted(after.keys() - before.keys()),
                        'removed': sorted(before.keys() - after.keys()),
                        'changed': sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
                    }
                    if key == 'effects':
                        changes['details'] = {
                            effect_id: {'installed': before.get(effect_id), 'candidate': after.get(effect_id)}
                            for effect_id in sorted(changes['added'] + changes['removed'] + changes['changed'])
                        }
                    if key == 'commands' and changes['changed']:
                        changes['details'] = {
                            cid: {field: {'installed': before[cid].get(field), 'candidate': after[cid].get(field)}
                                  for field in sorted(before[cid].keys() | after[cid].keys())
                                  if before[cid].get(field) != after[cid].get(field)}
                            for cid in changes['changed']
                        }
                    result['changes_from_installed'][key] = changes
                if old.get('cli_help') and new.get('cli_help'):
                    before_lines, after_lines = set(old['cli_help']), set(new['cli_help'])
                    result['changes_from_installed']['cli_help'] = {
                        'added': sorted(after_lines - before_lines), 'removed': sorted(before_lines - after_lines),
                    }
                # Keep previously reachable native operations available to existing Agent workflows.
                changes = result['changes_from_installed']
                routes = result.get('compatibility', {})
                lost = {
                    'tools': [name for name in changes['tool_schemas']['removed']
                              if routes.get(name, {}).get('status') != 'adapted'],
                    'commands': changes['commands']['removed'],
                    'effects': changes.get('effects', {}).get('removed', []),
                }
                input_changes = {}
                for cid in changes['commands']['changed']:
                    breaking = _breaking_inputs(old['commands'][cid].get('schema'), new['commands'][cid].get('schema'))
                    if breaking:
                        input_changes[cid] = breaking
                if input_changes:
                    lost['command_parameters'] = input_changes
                tool_inputs = _tool_input_changes(app, old['tool_schemas'], new['tool_schemas'], routes)
                if tool_inputs:
                    lost['tool_parameters'] = tool_inputs
                if old.get('effects') and not new.get('effects'):
                    lost['catalogs'] = ['effects.list' if app == 'filmcraft' else 'list_effects']
                if 'bridge_tool_schemas' in changes:
                    bridge_routes = result.get('bridge_compatibility', {})
                    lost['bridge_tools'] = [name for name in changes['bridge_tool_schemas']['removed']
                                            if bridge_routes.get(name, {}).get('status') != 'adapted']
                    bridge_inputs = _tool_input_changes(app, old['bridge_tool_schemas'], new['bridge_tool_schemas'], bridge_routes)
                    if bridge_inputs:
                        lost['bridge_tool_parameters'] = bridge_inputs
                elif old.get('bridge_tool_schemas'):
                    lost.setdefault('catalogs', []).append('bridge tools/list')
                if include_effects:
                    removed_params = {}
                    narrowed_params = {}
                    for effect_id in changes['effects']['changed']:
                        previous_effect, candidate_effect = old['effects'][effect_id], new['effects'][effect_id]
                        removed = sorted(set(previous_effect.get('params', [])) - set(candidate_effect.get('params', [])))
                        if removed:
                            removed_params[effect_id] = removed
                        narrowed = _narrowed_effect_parameters(previous_effect, candidate_effect)
                        if narrowed:
                            narrowed_params[effect_id] = narrowed
                    if removed_params:
                        lost['effect_parameters'] = removed_params
                    if narrowed_params:
                        lost['effect_constraints'] = narrowed_params
                unresolved = {kind: names for kind, names in lost.items() if names}
                if unresolved:
                    result['requires_adaptation'] = unresolved
                    result['contract_ok'] = False
                if previous[app].get('compatibility') or result.get('compatibility'):
                    result['compatibility_from_installed'] = {
                        'installed': previous[app].get('compatibility', {}),
                        'candidate': result.get('compatibility', {}),
                    }
            else:
                reason = previous[app].get('error') or result.get('error') or f'{app} native command catalog unavailable'
                result['comparison_error'] = f'Cannot compare {app} with the installed version: {reason}'
                result['contract_ok'] = False
            if not inventory:
                result.pop('inventory', None)
        ff_info = backends['ffmpeg']
        contracts_ok = fc_res['contract_ok'] and ec_res['contract_ok']

        if skip_e2e:
            e2e_res = {'status': 'skipped', 'reason': '用户指定 --skip-e2e，跳过实机渲染回归。'}
        elif fc_res.get('error') or ec_res.get('error'):
            e2e_res = {'status': 'skipped', 'reason': '原生 MCP 探测失败，无法建立组合回归环境。'}
        elif not ff_info.get('installed'):
            e2e_res = {'status': 'failed', 'error': '缺少 ffmpeg/ffprobe，无法执行实机渲染回归。'}
        else:
            try:
                from craft_agent_cases import verify
                directory = (contextlib.nullcontext(core.new_directory(out_dir)) if out_dir is not None
                             else tempfile.TemporaryDirectory(prefix='openedit-contract-'))
                with directory as target:
                    work_dir = Path(target)
                    started = time.monotonic()
                    try:
                        e2e_res = _run_micro_e2e(work_dir, output_kept=out_dir is not None)
                    except (ValueError, RuntimeError, OSError) as exc:
                        e2e_res = {'status': 'failed', 'error': str(exc), 'output_kept': out_dir is not None}
                    try:
                        cases = verify(work_dir)
                    except Exception as exc:
                        cases = {'public_mcp': {'status': 'failed', 'error': str(exc) or type(exc).__name__}}
                    e2e_res['agent_cases'] = cases
                    e2e_res['elapsed_seconds'] = round(time.monotonic() - started, 3)
                    errors = [f"{name}: {case.get('error') or 'See case evidence'}"
                              for name, case in cases.items() if case['status'] == 'failed']
                    if errors:
                        if e2e_res.get('error'):
                            errors.insert(0, e2e_res['error'])
                        e2e_res.update(status='failed', error='\n'.join(errors))
            except (ValueError, RuntimeError, OSError) as exc:
                e2e_res = {'status': 'failed', 'error': str(exc), 'output_kept': bool(out_dir)}

        for backend, result in (('filmcraft', fc_res), ('effectcraft', ec_res)):
            diff = result.get('changes_from_installed', {}).get('commands')
            if diff is None:
                continue
            affected = set(diff['added'] + diff['changed'])
            cases = e2e_res.get('agent_cases', {})
            suite = cases.get(backend, {})
            suite_status = suite.get('status', 'not_run')
            if any(row.get('status') == 'failed' for name, row in cases.items() if name.startswith(backend + '-')):
                suite_status = 'failed'
            invoked = set(suite.get('command_coverage', {}).get('invoked_by_native_cases', []))
            confirmed = affected & invoked if suite_status == 'passed' else set()
            result['command_change_verification'] = {
                'suite_status': suite_status,
                'invoked_in_passing_suite': sorted(confirmed),
                'without_passing_direct_case': sorted(affected - confirmed),
            }
        e2e_ok = True if skip_e2e else (e2e_res.get('status') == 'passed')
        warnings = [item['warning'] for item in (fc_res, ec_res) if item.get('warning')]
        return {
            'status': 'passed' if (contracts_ok and e2e_ok) else 'failed',
            'e2e_executed': 'agent_cases' in e2e_res,
            'filmcraft': fc_res,
            'effectcraft': ec_res,
            'ffmpeg': {
                'installed': ff_info.get('installed'),
                'version': ff_info.get('version'),
                'path': ff_info.get('path'),
            },
            'e2e': e2e_res,
            'warnings': warnings,
        }


def _resolve_github_token():
    """Resolve a GitHub API token from env vars, config.env, or `gh auth token`."""
    for name in ('GITHUB_TOKEN', 'GH_TOKEN'):
        token = (os.environ.get(name) or '').strip()
        if token:
            return token
    try:
        config_path = runtime_paths.stock_config()
        if config_path.is_file():
            values = {}
            for line in config_path.read_text(encoding='utf-8-sig').splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith('#'):
                    continue
                key, sep, val = stripped.partition('=')
                key = key.strip()
                if sep and key in ('GITHUB_TOKEN', 'GH_TOKEN'):
                    values[key] = val.strip().strip('"\'').strip()
            for name in ('GITHUB_TOKEN', 'GH_TOKEN'):
                if values.get(name):
                    return values[name]
    except (OSError, ValueError):
        pass
    gh_bin = shutil.which('gh')
    if not gh_bin:
        return None
    try:
        proc = subprocess.run(
            [gh_bin, 'auth', 'token'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=5,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    token = (proc.stdout or '').strip()
    if token and not any(ch.isspace() for ch in token):
        return token
    return None


def _github_json(repo, endpoint, *, timeout):
    url = f'https://api.github.com/repos/{repo}/{endpoint}'
    headers = {
        'User-Agent': 'openedit-engine-upstream-check/1.0',
        'Accept': 'application/vnd.github+json',
        'Accept-Encoding': 'gzip',
    }
    token = _resolve_github_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=int(timeout)) as resp:
                payload = resp.read()
                if resp.headers.get('Content-Encoding') == 'gzip':
                    payload = gzip.decompress(payload)
            return json.loads(payload.decode('utf-8'))
        except (IncompleteRead, EOFError, ssl.SSLEOFError, urllib.error.URLError) as exc:
            if isinstance(exc, urllib.error.URLError) and not isinstance(exc.reason, ssl.SSLEOFError):
                raise
            if attempt:
                raise OSError(f'Incomplete GitHub response for {repo}/{endpoint}') from exc


def _normalize_release_payload(data):
    raw_body = (data.get('body') or '').strip()
    if len(raw_body) > 1500:
        raw_body = raw_body[:1500].rstrip() + '...'
    assets = []
    for asset in data.get('assets') or []:
        if isinstance(asset, dict) and asset.get('name'):
            assets.append({
                'name': asset['name'],
                'size': asset.get('size'),
                'digest': asset.get('digest'),
                'download_url': asset.get('browser_download_url'),
            })
    return {
        'tag_name': data.get('tag_name'),
        'name': data.get('name'),
        'published_at': data.get('published_at'),
        'html_url': data.get('html_url'),
        'prerelease': bool(data.get('prerelease', False)),
        'body_excerpt': raw_body,
        'assets': assets,
    }


def _fetch_github_latest_release(repo, *, timeout=15):
    data = _github_json(repo, 'releases/latest', timeout=timeout)
    return _normalize_release_payload(data)


def _fetch_github_release_by_tag(repo, tag, *, timeout=15):
    encoded_tag = urllib.parse.quote(str(tag), safe='')
    data = _github_json(repo, f'releases/tags/{encoded_tag}', timeout=timeout)
    return _normalize_release_payload(data)


def _classify_update(local_version, latest_version):
    if not local_version:
        return False, 'not_installed'
    loc = software_detection.parse_semver(local_version)
    lat = software_detection.parse_semver(latest_version)
    if loc is None or lat is None:
        return False, 'unknown'
    if lat <= loc:
        return False, 'none'
    if lat[0] > loc[0]:
        return True, 'major'
    if lat[1] > loc[1]:
        return True, 'minor'
    if lat[2] > loc[2]:
        return True, 'patch'
    return True, 'prerelease'


def _read_state_file(path):
    if not path.is_file():
        return {}, None
    try:
        data = core.read_json(path)
        if not isinstance(data, dict):
            return {}, f'状态文件格式无效（非 JSON 对象）: {path}'
        return data, None
    except (OSError, ValueError) as exc:
        return {}, f'读取状态文件失败 ({path}): {exc}'


def upstream_check(*, state_path=None, save_state=False, timeout=15):
    """Read-only check of upstream GitHub Releases for FilmCraft and EffectCraft."""
    checked_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    backends = software_detection.detect_backends()

    resolved_state = None
    prev_state = {}
    state_warning = None
    if state_path is not None:
        resolved_state = Path(os.path.expandvars(str(state_path))).expanduser().resolve()
        prev_state, state_warning = _read_state_file(resolved_state)

    prev_tags = prev_state.get('last_seen_tags') if isinstance(prev_state.get('last_seen_tags'), dict) else {}
    prev_repos = prev_state.get('repos') if isinstance(prev_state.get('repos'), dict) else {}
    next_tags = dict(prev_tags)
    next_repos = dict(prev_repos)

    apps = {}
    succeeded = 0
    for app_id, repo in TRACKED_REPOS:
        local_info = backends[app_id]
        local_version = local_info.get('version')
        prev_tag = prev_tags.get(app_id)
        entry = {
            'repo': repo,
            'local_version': local_version,
            'local_installed': bool(local_info.get('installed')),
            'local_baseline': {
                'verified_baseline': local_info.get('verified_baseline'),
                'runtime_verified_version': local_info.get('runtime_verified_version'),
                'verified_range': local_info.get('verified_range'),
                'version_status': local_info.get('version_status'),
            },
            'previous_seen_tag': prev_tag,
            'fetch_ok': False,
        }
        try:
            rel = _fetch_github_latest_release(repo, timeout=timeout)
            tag_name = rel.get('tag_name') or ''
            latest_version = tag_name.lstrip('vV') if tag_name else None
            update_available, update_kind = _classify_update(local_version, latest_version)
            entry.update({
                'fetch_ok': True,
                'latest_tag': tag_name or None,
                'latest_version': latest_version,
                'release_name': rel.get('name'),
                'published_at': rel.get('published_at'),
                'html_url': rel.get('html_url'),
                'prerelease': rel.get('prerelease'),
                'body_excerpt': rel.get('body_excerpt'),
                'update_available': update_available,
                'update_kind': update_kind,
                'changed_since_last_check': bool(prev_tag is not None and tag_name and tag_name != prev_tag),
                'first_recorded': prev_tag is None,
                'latest_vs_baseline': software_detection.check_version_baseline(
                    app_id, latest_version, check_runtime_state=False,
                ),
                'error': None,
            })
            if tag_name:
                next_tags[app_id] = tag_name
            next_repos[app_id] = {
                'repo': repo,
                'latest_tag': entry['latest_tag'],
                'published_at': entry['published_at'],
                'html_url': entry['html_url'],
                'local_version': local_version,
                'update_available': update_available,
            }
            succeeded += 1
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            entry.update({
                'latest_tag': None,
                'latest_version': None,
                'update_available': False,
                'update_kind': 'error',
                'changed_since_last_check': False,
                'first_recorded': prev_tag is None,
                'error': str(exc),
            })
        apps[app_id] = entry

    state_saved = False
    if resolved_state is not None and save_state and succeeded > 0:
        with runtime_common.file_lock(resolved_state.parent / '.upstream-upgrade.lock', busy_message='Upgrade in progress'):
            current, warning = _read_state_file(resolved_state)
            if warning:
                raise ValueError(warning)
            ok = {a for a in apps if apps[a]['fetch_ok']}
            _write_json_atomic(resolved_state, {
                **current, 'schema_version': 1, 'checked_at': checked_at,
                'last_seen_tags': {**current.get('last_seen_tags', {}), **{a: next_tags[a] for a in ok if a in next_tags}},
                'verified_versions': current.get('verified_versions', {}), 'failed_versions': current.get('failed_versions', {}),
                'repos': {**current.get('repos', {}), **{a: next_repos[a] for a in ok}},
            })
        state_saved = True

    any_update = any(bool(item.get('update_available')) for item in apps.values())
    any_changed = any(bool(item.get('changed_since_last_check')) for item in apps.values())
    if succeeded == len(TRACKED_REPOS):
        status = 'ok'
    elif succeeded > 0:
        status = 'partial'
    else:
        status = 'failed'

    next_steps = []
    if any_update:
        next_steps = [
            '请勿直接覆盖 %LOCALAPPDATA%\\OpenEditTools 中的现有稳定版本目录。',
            '先将上游新版便携包解压到临时目录，并在新终端设置 $env:OPENEDIT_FILMCRAFT_CLI / $env:OPENEDIT_EFFECTCRAFT_CLI 指向新版 cli.exe。',
            '执行 openedit contract-check 运行实机 MCP 契约 + 微型全特性 E2E 严格解码回归验收；全部通过后再移入 OpenEditTools 并保留旧版以便回滚。',
        ]

    ff_info = backends['ffmpeg']
    return {
        'status': status,
        'checked_at': checked_at,
        'read_only_binaries': True,
        'any_update_available': any_update,
        'any_changed_since_last_check': any_changed,
        'apps': apps,
        'local_only': {
            'ffmpeg': {
                'installed': ff_info.get('installed'),
                'version': ff_info.get('version'),
                'path': ff_info.get('path'),
                'note': '仅报告本机版本；FFmpeg 不经 GitHub Releases 自动追踪。',
            },
        },
        'state': {
            'path': str(resolved_state) if resolved_state is not None else None,
            'saved': state_saved,
            'previous_checked_at': prev_state.get('checked_at'),
            'warning': state_warning,
        },
        'recommended_next_steps': next_steps,
    }


def _adapter_fingerprint():
    scripts_dir = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for name in ('craft_rpc.py', 'craft_adaptation.py', 'effectcraft_backend.py', 'filmcraft_backend.py', 'craft_tools.py',
                 'craft_agent_cases.py', 'craft_bridge_cases.py', 'filmcraft_native_cases.py', 'filmcraft_script_cases.py',
                 'effectcraft_native_cases.py', 'ec_camera_rig_cases.py', 'ec_camera_solve_cases.py',
                 'ec_camera_commands_cases.py', 'ec_mask_edge_cases.py', 'ec_roto_classic_cases.py',
                 'ec_mask_tracking_cases.py', 'ec_timeline_interchange_cases.py', 'ec_content_fill_cases.py',
                 'ec_expression_cases.py', 'ec_track_matte_cases.py', 'craft_scene_cases.py',
                 'ec_video_data_cases.py', 'ec_autosave_session_cases.py', 'ec_model_cases.py', 'ec_comp_from_selection_cases.py',
                 'ec_save_current_preview_cases.py',
                 'ec_tracking_cases.py', 'ec_lottie_cases.py', 'ec_media_cases.py', 'ec_autotrace_cases.py',
                 'ec_frameblend_cases.py', 'ec_marker_cases.py', 'ec_anim_preset_cases.py', 'filmcraft_caption_cases.py',
                 'caption_review.py', 'captions.py', 'filmcraft_caption_export.py', 'timeline_edit.py',
                 'fc_embedded_captions.py', 'fc_embedded_caption_cases.py', 'filmcraft_marker_cases.py',
                 'filmcraft_bin_cases.py', 'fc_speed_cases.py', 'fc_mask_cases.py', 'fc_mixer_routing_cases.py', 'ec_audio_keys_cases.py',
                 'ec_key_group_cases.py', 'ec_key_assist_cases.py', 'fc_color_cases.py', 'fc_transcript.py',
                 'fc_transcript_cases.py', 'fc_essential_sound_cases.py', 'fc_export_queue_cases.py',
                 'runtime_core.py', 'media_prep.py', 'transcribe.py',
                 'craft_cli.py', 'craft_cli_cases.py', 'fc_video_effect_cases.py', 'fc_audio_effect_cases.py',
                 'fc_transition_cases.py', 'resume_export.py', 'upstream_guard.py', '../fixtures/two-layers.pcraft',
                 'craft_stdio.py', 'craft_session_cases.py', 'multicam_preview.py', 'fc_multicam_cases.py',
                 'fc_media_cases.py', 'fc_project_manager_cases.py', 'fc_project_template_cases.py', 'fc_trim_cases.py',
                 'fc_advanced_trim_cases.py', 'fc_subclip_cases.py', 'fc_audio_channel_cases.py', 'fc_music_remix_cases.py',
                 'fc_clip_sync_cases.py', 'fc_assemble_cases.py', 'fc_autosave_session_cases.py', 'fc_search_bin_cases.py',
                 'fc_simplify_cases.py', 'fc_interpret_cases.py', 'fc_frame_match_cases.py', 'fc_duplicate_frame_cases.py',
                 'fc_interchange_cases.py', 'fc_offline_placeholder_cases.py', 'fc_render_preview_cases.py',
                 'fc_captioned_subsequence.py', 'fc_captioned_subsequence_cases.py',
                 'effectcraft_text_cases.py',
                 'ec_render_queue_cases.py', 'ec_style_cases.py', 'ec_project_cleanup_cases.py',
                 'ec_footage_replace_cases.py', 'ec_footage_audio_cases.py', 'ec_render_modules_cases.py',
                 'effectcraft_layout.py', 'ec_layout_cases.py', 'ec_layer_timing_cases.py', 'ec_puppet_cases.py',
                 'ec_paint_cases.py', 'ec_essential_cases.py', 'fc_graphics_layout_cases.py', 'fc_graphics_text_cases.py',
                 'fc_sequence_nesting_cases.py', 'fc_targeting_cases.py', 'ec_precomp_cases.py', 'ec_canvas_cases.py', 'ec_effect_stack_cases.py',
                 'composition_graph.jsx', '../../craft_sessions.py', '../../filmcraft_recovery.py',
                 '../../software_backends.py', '../../api.py', '../../mcp_server.py', '../../jobs.py'):
        path = scripts_dir / name
        digest.update(f'{name}:{file_hash.sha256(path)}\n'.encode('utf-8'))
    return digest.hexdigest()


def _windows_arch():
    return 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'


def _select_portable_asset(app_id, version, assets):
    if sys.platform == 'darwin':
        exact = f'{app_id}-cli-{version}-macos-universal.zip'
        prefix = f'{app_id}-cli-'
        suffix = '-macos-universal.zip'
        portable = None
        fallback = None
        sums_asset = None
        for item in assets or ():
            name = item.get('name', '')
            if name == exact:
                portable = item
            elif name.startswith(prefix) and name.endswith(suffix) and fallback is None:
                fallback = item
            elif name == 'SHA256SUMS.txt':
                sums_asset = item
        return portable or fallback, sums_asset
    arch = _windows_arch()
    exact = f'{app_id}-{version}-windows-{arch}-portable.zip'
    suffix = f'-windows-{arch}-portable.zip'
    portable = None
    fallback = None
    sums_asset = None
    for item in assets or ():
        name = item.get('name', '')
        if name == exact:
            portable = item
        elif name.startswith(f'{app_id}-') and name.endswith(suffix) and fallback is None:
            fallback = item
        elif name == 'SHA256SUMS.txt':
            sums_asset = item
    return portable or fallback, sums_asset


def _select_linux_asset(app_id, version, assets):
    exact = f'{app_id}-{version}-linux-x86_64.tar.gz'
    prefix = f'{app_id}-'
    suffix = '-linux-x86_64.tar.gz'
    tarball = None
    fallback = None
    sums_asset = None
    for item in assets or ():
        name = item.get('name', '')
        if name == exact:
            tarball = item
        elif name.startswith(prefix) and name.endswith(suffix) and fallback is None:
            fallback = item
        elif name == 'SHA256SUMS.txt':
            sums_asset = item
    return tarball or fallback, sums_asset


def _expected_sha256(asset, sums_asset, repo, *, timeout=15):
    digest = asset.get('digest')
    if isinstance(digest, str):
        m = re.fullmatch(r'sha256:([0-9a-fA-F]{64})', digest.strip())
        if m:
            return m.group(1).lower()
    if sums_asset and isinstance(sums_asset.get('download_url'), str):
        url = sums_asset['download_url']
        prefix = f'https://github.com/{repo}/releases/download/'
        if not url.startswith(prefix):
            raise RuntimeError(f'拒绝非官方校验和下载地址: {url}')
        req = urllib.request.Request(url, headers={'User-Agent': 'openedit-engine-upstream-upgrade/1.0'})
        with urllib.request.urlopen(req, timeout=int(timeout)) as resp:
            text = resp.read().decode('utf-8', errors='replace')
        target_name = asset.get('name', '')
        for line in text.splitlines():
            m = re.match(r'^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$', line.strip())
            if m and Path(m.group(2)).name == target_name:
                return m.group(1).lower()
    return None


def _download_verified_zip(url, dest_path, expected_sha256, repo, *, timeout=120):
    prefix = f'https://github.com/{repo}/releases/download/'
    if not isinstance(url, str) or not url.startswith(prefix):
        raise RuntimeError(f'拒绝非官方 Release 下载地址: {url}')
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', expected_sha256):
        raise RuntimeError('上游发布缺少有效 SHA-256 摘要，拒绝安装未校验包')
    expected_lower = expected_sha256.lower()
    req = urllib.request.Request(url, headers={'User-Agent': 'openedit-engine-upstream-upgrade/1.0'})
    hasher = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=int(timeout)) as resp, Path(dest_path).open('wb') as out:
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            hasher.update(chunk)
            out.write(chunk)
    actual = hasher.hexdigest().lower()
    if actual != expected_lower:
        try:
            Path(dest_path).unlink()
        except OSError:
            pass
        raise RuntimeError(f'SHA-256 校验失败: 期望 {expected_lower}，实际 {actual}')
    return actual


def _safe_extract_zip(zip_path, dest_dir):
    dest_root = Path(dest_dir).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, 'r') as zf:
        for info in zf.infolist():
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise RuntimeError(f'压缩包包含非法符号链接: {info.filename}')
            if not info.filename or info.filename.startswith(('/', '\\')) or Path(info.filename).drive:
                raise RuntimeError(f'压缩包包含非法绝对路径: {info.filename}')
            target = (dest_root / info.filename).resolve()
            if target != dest_root and not target.is_relative_to(dest_root):
                raise RuntimeError(f'压缩包存在路径穿越风险: {info.filename}')
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, 'r') as src, target.open('wb') as dst:
                    shutil.copyfileobj(src, dst)
                if os.name != 'nt':
                    unix_mode = (info.external_attr >> 16) & 0o777
                    if unix_mode & 0o111:
                        os.chmod(target, unix_mode | 0o700)


def _find_staged_cli(stage_dir, app_id):
    cli_name = f'{app_id}-cli.exe' if os.name == 'nt' else f'{app_id}-cli'
    matches = sorted(Path(stage_dir).rglob(cli_name))
    for item in matches:
        if item.is_file():
            return str(item.resolve())
    raise RuntimeError(f'解压目录中未找到 {cli_name}: {stage_dir}')


def _release_age_hours(published_at, now_utc):
    if not isinstance(published_at, str) or not published_at.strip():
        return None
    try:
        dt = datetime.fromisoformat(published_at.strip().replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (now_utc - dt.astimezone(timezone.utc)).total_seconds() / 3600.0)
    except ValueError:
        return None


def _list_installed_dirs(tools_root, app_id):
    if not tools_root.is_dir():
        return []
    dirs = [p for p in tools_root.glob(f'{app_id}-*') if p.is_dir() and not p.is_symlink() and not p.is_junction()
            and software_detection.parse_semver(p.name[len(app_id) + 1:]) is not None]
    return sorted(dirs, key=software_detection._path_semver_key, reverse=True)


def _detect_local_in_tools_root(tools_root):
    out = {}
    for app_id, _ in TRACKED_REPOS:
        cli_name = f'{app_id}-cli.exe' if os.name == 'nt' else f'{app_id}-cli'
        chosen = None
        for folder in _list_installed_dirs(tools_root, app_id):
            matches = sorted(folder.rglob(cli_name))
            for item in matches:
                if item.is_file():
                    chosen = item.resolve()
                    break
            if chosen is not None:
                break
        if chosen is not None:
            ver = software_detection._query_cli_version(chosen)
            out[app_id] = {'installed': True, 'version': ver, 'path': str(chosen)}
        else:
            out[app_id] = {'installed': False, 'version': None, 'path': None}
    return out


def _promote_staged_dir(stage_dir, target_dir):
    tools_root = target_dir.parent
    tools_root.mkdir(parents=True, exist_ok=True)
    promote_tmp = tools_root / f'.promote-{target_dir.name}-{os.getpid()}'
    backup_tmp = tools_root / f'.backup-{target_dir.name}-{os.getpid()}'
    if promote_tmp.exists():
        shutil.rmtree(promote_tmp)
    if backup_tmp.exists():
        shutil.rmtree(backup_tmp)
    shutil.move(str(stage_dir), str(promote_tmp))
    try:
        if target_dir.exists():
            target_dir.rename(backup_tmp)
        promote_tmp.rename(target_dir)
    except OSError:
        if backup_tmp.exists() and not target_dir.exists():
            try:
                backup_tmp.rename(target_dir)
            except OSError:
                pass
        raise
    if backup_tmp.exists():
        shutil.rmtree(backup_tmp, ignore_errors=True)


def _prune_old_versions(tools_root, app_id, keep_versions, protected_dirs):
    dirs = _list_installed_dirs(tools_root, app_id)
    keep_limit = max(1, int(keep_versions))
    protected = {Path(p).resolve() for p in protected_dirs if p}
    kept = []
    removed = []
    warnings = []
    for idx, folder in enumerate(dirs):
        resolved = folder.resolve()
        if idx < keep_limit or resolved in protected:
            kept.append(folder.name)
            continue
        try:
            shutil.rmtree(folder)
            removed.append(folder.name)
        except OSError as exc:
            kept.append(folder.name)
            warnings.append(f'清理旧版本目录 {folder.name} 失败: {exc}')
    return kept, removed, warnings


def _summarize_contract_failure(app_id, report):
    app_rep = report.get(app_id) or {}
    e2e_rep = report.get('e2e') or {}
    return {
        'missing_tools': app_rep.get('missing_tools', []),
        'missing_commands': app_rep.get('missing_commands', []),
        'app_error': app_rep.get('error'),
        'comparison_error': app_rep.get('comparison_error'),
        'e2e_status': e2e_rep.get('status'),
        'e2e_error': e2e_rep.get('error'),
        'changes_from_installed': app_rep.get('changes_from_installed'),
        'command_change_verification': app_rep.get('command_change_verification'),
        'compatibility': app_rep.get('compatibility', {}),
        'compatibility_from_installed': app_rep.get('compatibility_from_installed'),
        'requires_adaptation': app_rep.get('requires_adaptation', {}),
    }


def _find_owning_dir(tools_root, path_str):
    if not path_str:
        return None
    try:
        resolved = Path(path_str).resolve()
        root = tools_root.resolve()
    except OSError:
        return None
    if not resolved.is_relative_to(root):
        return None
    for parent in resolved.parents:
        if parent.parent == root:
            return parent
    return None


def upstream_upgrade(*, state_path=None, tools_dir=None, min_age_hours=0, keep_versions=2,
                     dry_run=False, retry_failed=False, timeout=30, review_dir=None, rollback=False):
    """Check upstream releases, verify SHA-256 + real sandbox contract-check, and promote passing builds."""
    if int(min_age_hours) < 0:
        raise ValueError('min_age_hours must be >= 0')
    if int(keep_versions) < 1:
        raise ValueError('keep_versions must be >= 1')
    if int(timeout) < 5:
        raise ValueError('timeout must be >= 5')

    custom_tools = tools_dir is not None
    tools_root = (
        Path(os.path.expandvars(str(tools_dir))).expanduser().resolve()
        if custom_tools
        else (Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'OpenEditTools').resolve()
    )
    resolved_state = (
        Path(os.path.expandvars(str(state_path))).expanduser().resolve()
        if state_path is not None
        else (tools_root / 'upstream-state.json')
    )

    lock = contextlib.nullcontext() if dry_run else runtime_common.file_lock(
        tools_root / '.upstream-upgrade.lock', busy_message='已有另一场 OpenEdit 上游升级正在执行')
    with lock:
        canonical = tools_root / 'upstream-state.json'
        state, warning = _read_state_file(canonical)
        if warning:
            raise ValueError(warning)
        ledger = review_dir or state.get('review_dir')
        if not ledger and not custom_tools and resolved_state == canonical:
            ledger = tools_root.parent / 'OpenEditEngine' / 'upstream-review'
        if rollback or ledger or 'active_pair' in state:
            import reviewed_upgrade
            if resolved_state != canonical:
                raise ValueError('Reviewed pair activation uses upstream-state.json in the tools directory')
            if rollback and dry_run:
                raise ValueError('Choose --rollback or --dry-run')
            result = reviewed_upgrade.run(tools_root, state, ledger, custom_tools=custom_tools, rollback=rollback,
                                          min_age_hours=min_age_hours, keep_versions=keep_versions, dry_run=dry_run,
                                          retry_failed=retry_failed, timeout=timeout)
            if ledger:
                result['review_dir'] = str(Path(ledger).expanduser().resolve())
            return result
        return _run_upstream_upgrade(
            tools_root=tools_root,
            custom_tools=custom_tools,
            resolved_state=resolved_state,
            min_age_hours=int(min_age_hours),
            keep_versions=int(keep_versions),
            dry_run=bool(dry_run),
            retry_failed=bool(retry_failed),
            timeout=int(timeout),
        )


def sync_cloud_linux_tools(upgraded_apps=None, *, target_tags=None, timeout=180):
    """Best-effort sync of upgraded Craft Linux tarballs to Drive OpenEditCloud/linux-tools/."""
    apps = [a for a in (upgraded_apps or ()) if a in dict(TRACKED_REPOS)]
    if not apps:
        return {'status': 'skipped', 'reason': 'no_upgraded_apps'}
    try:
        import cloud_runtime
        sync_res = cloud_runtime.sync_linux_tools_to_drive(
            apps=tuple(apps), target_tags=target_tags, timeout=int(timeout),
        )
        if sync_res.get('synced') or sync_res.get('skipped'):
            try:
                cloud_runtime.init_manifest(live=False)
            except Exception:
                pass
        return sync_res
    except Exception as exc:
        return {'status': 'warning', 'error': str(exc)}


def _run_upstream_upgrade(*, tools_root, custom_tools, resolved_state, min_age_hours,
                          keep_versions, dry_run, retry_failed, timeout):
    now_utc = datetime.now(timezone.utc).replace(microsecond=0)
    checked_at = now_utc.isoformat().replace('+00:00', 'Z')
    local_backends = _detect_local_in_tools_root(tools_root) if custom_tools else software_detection.detect_backends()
    prev_state, state_warning = _read_state_file(resolved_state)

    prev_tags = dict(prev_state.get('last_seen_tags')) if isinstance(prev_state.get('last_seen_tags'), dict) else {}
    verified_versions = dict(prev_state.get('verified_versions')) if isinstance(prev_state.get('verified_versions'), dict) else {}
    failed_versions = dict(prev_state.get('failed_versions')) if isinstance(prev_state.get('failed_versions'), dict) else {}
    prev_repos = dict(prev_state.get('repos')) if isinstance(prev_state.get('repos'), dict) else {}
    fingerprint = _adapter_fingerprint()

    apps = {}
    candidates = {}
    fetch_ok_count = 0

    for app_id, repo in TRACKED_REPOS:
        local_info = local_backends[app_id]
        local_version = local_info.get('version')
        entry = {
            'repo': repo,
            'local_version': local_version,
            'local_path': local_info.get('path'),
            'fetch_ok': False,
            'action': 'pending',
        }
        try:
            rel = _fetch_github_latest_release(repo, timeout=min(timeout, 30))
            fetch_ok_count += 1
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            entry['action'] = 'fetch_error'
            entry['error'] = str(exc)
            apps[app_id] = entry
            continue

        tag_name = rel.get('tag_name') or ''
        latest_version = tag_name.lstrip('vV') if tag_name else None
        update_available, update_kind = _classify_update(local_version, latest_version)
        age_hours = _release_age_hours(rel.get('published_at'), now_utc)
        portable_asset, sums_asset = _select_portable_asset(app_id, latest_version, rel.get('assets'))

        entry.update({
            'fetch_ok': True,
            'latest_tag': tag_name or None,
            'latest_version': latest_version,
            'published_at': rel.get('published_at'),
            'release_age_hours': round(age_hours, 2) if age_hours is not None else None,
            'html_url': rel.get('html_url'),
            'body_excerpt': rel.get('body_excerpt'),
            'update_available': update_available,
            'update_kind': update_kind,
            'error': None,
        })
        if tag_name:
            prev_tags[app_id] = tag_name
        prev_repos[app_id] = {
            'repo': repo,
            'latest_tag': entry['latest_tag'],
            'published_at': entry['published_at'],
            'html_url': entry['html_url'],
            'local_version': local_version,
            'update_available': update_available,
        }

        if not update_available:
            entry['action'] = 'up_to_date'
        elif min_age_hours > 0 and (age_hours is None or age_hours < min_age_hours):
            entry['action'] = 'deferred_cooldown'
            entry['reason'] = f'发布不足 {min_age_hours} 小时冷静期（当前约 {entry["release_age_hours"]}h），暂缓升级以避开零日热修。'
        else:
            known_fail = failed_versions.get(app_id)
            if (not retry_failed and isinstance(known_fail, dict)
                    and known_fail.get('tag') == tag_name
                    and known_fail.get('adapter_fingerprint') == fingerprint):
                entry['action'] = 'skipped_known_failure'
                entry['failure_summary'] = known_fail.get('summary')
                entry['reason'] = '该版本此前已在本机沙箱契约检查中失败，且本地适配未变更；使用 --retry-failed 可强制重试。'
            elif not portable_asset or not portable_asset.get('download_url'):
                entry['action'] = 'error_missing_asset'
                target_label = 'macOS universal' if sys.platform == 'darwin' else f'Windows ({_windows_arch()})'
                entry['error'] = f'Release {tag_name} 中未找到适用 {target_label} 便携版压缩包'
            elif dry_run:
                entry['action'] = 'would_upgrade'
                entry['asset'] = portable_asset['name']
            else:
                candidates[app_id] = {
                    'repo': repo,
                    'tag': tag_name,
                    'version': latest_version,
                    'asset': portable_asset,
                    'sums_asset': sums_asset,
                }
        apps[app_id] = entry

    upgraded = []
    blocked = []
    prune_warnings = []

    if candidates and not dry_run:
        with tempfile.TemporaryDirectory(prefix='openedit-upgrade-stage-') as stage_root_str:
            stage_root = Path(stage_root_str)
            staged = {}
            for app_id, cand in candidates.items():
                try:
                    expected_hash = _expected_sha256(cand['asset'], cand['sums_asset'], cand['repo'], timeout=min(timeout, 30))
                    if not expected_hash:
                        raise RuntimeError(f'{cand["asset"]["name"]} 缺少 GitHub digest 与 SHA256SUMS.txt 校验和')
                    zip_path = stage_root / cand['asset']['name']
                    actual_hash = _download_verified_zip(
                        cand['asset']['download_url'], zip_path, expected_hash, cand['repo'],
                        timeout=max(timeout, 120),
                    )
                    extract_dir = stage_root / f'extract-{app_id}'
                    _safe_extract_zip(zip_path, extract_dir)
                    cli_path = _find_staged_cli(extract_dir, app_id)
                    staged[app_id] = {
                        **cand,
                        'stage_dir': extract_dir,
                        'cli': cli_path,
                        'sha256': actual_hash,
                    }
                except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError,
                        ValueError, RuntimeError, zipfile.BadZipFile) as exc:
                    is_hash_err = 'SHA-256' in str(exc) or '校验' in str(exc)
                    apps[app_id]['action'] = 'error_checksum' if is_hash_err else 'error_download'
                    apps[app_id]['error'] = str(exc)

            approved = {}
            if len(staged) == 2:
                combined = contract_check(
                    filmcraft_cli=staged['filmcraft']['cli'],
                    effectcraft_cli=staged['effectcraft']['cli'],
                    skip_e2e=False,
                )
                if combined.get('status') == 'passed':
                    for app_id, st in staged.items():
                        approved[app_id] = (st, combined)
                else:
                    solo_reports = {}
                    for app_id, st in staged.items():
                        kwargs = {'skip_e2e': False, f'{app_id}_cli': st['cli']}
                        solo_reports[app_id] = contract_check(**kwargs)
                    both_solo_passed = all(rep.get('status') == 'passed' for rep in solo_reports.values())
                    for app_id, st in staged.items():
                        rep = solo_reports[app_id]
                        if rep.get('status') == 'passed' and not both_solo_passed:
                            approved[app_id] = (st, rep)
                        else:
                            failure = _summarize_contract_failure(app_id, combined if both_solo_passed else rep)
                            if both_solo_passed:
                                failure['pair_incompatibility'] = '单独检查均通过但联合 E2E 失败，已拦截以避免破坏双后端协同。'
                            apps[app_id]['action'] = 'blocked_contract_failed'
                            apps[app_id]['failure_summary'] = failure
                            failed_versions[app_id] = {
                                'tag': st['tag'],
                                'version': st['version'],
                                'adapter_fingerprint': fingerprint,
                                'failed_at': checked_at,
                                'summary': failure,
                            }
                            blocked.append(app_id)
            elif len(staged) == 1:
                app_id, st = next(iter(staged.items()))
                kwargs = {'skip_e2e': False, f'{app_id}_cli': st['cli']}
                solo = contract_check(**kwargs)
                if solo.get('status') == 'passed':
                    approved[app_id] = (st, solo)
                else:
                    failure = _summarize_contract_failure(app_id, solo)
                    apps[app_id]['action'] = 'blocked_contract_failed'
                    apps[app_id]['failure_summary'] = failure
                    failed_versions[app_id] = {
                        'tag': st['tag'],
                        'version': st['version'],
                        'adapter_fingerprint': fingerprint,
                        'failed_at': checked_at,
                        'summary': failure,
                    }
                    blocked.append(app_id)

            for app_id, (st, report) in approved.items():
                target_dir = tools_root / f'{app_id}-{st["version"]}'
                prev_owner = _find_owning_dir(tools_root, apps[app_id].get('local_path'))
                try:
                    _promote_staged_dir(st['stage_dir'], target_dir)
                    new_cli = _find_staged_cli(target_dir, app_id)
                    installed_ver = software_detection._query_cli_version(new_cli)
                    if not custom_tools and not os.environ.get(f'OPENEDIT_{app_id.upper()}_CLI'):
                        resolved_cli = Path(software_detection.find_craft_cli(app_id)).resolve()
                        if not resolved_cli.is_relative_to(target_dir.resolve()):
                            raise RuntimeError(f'新安装目录未成为默认解析入口: {resolved_cli}')
                    protected = {target_dir}
                    if keep_versions >= 2 and prev_owner is not None:
                        protected.add(prev_owner)
                    kept, removed, p_warns = _prune_old_versions(tools_root, app_id, keep_versions, protected)
                    prune_warnings.extend(p_warns)
                    verified_versions[app_id] = {
                        'version': st['version'],
                        'tag': st['tag'],
                        'verified_at': checked_at,
                        'adapter_fingerprint': fingerprint,
                        'zip_sha256': st['sha256'],
                        'cli_version_output': installed_ver,
                        'changes_from_installed': report.get(app_id, {}).get('changes_from_installed'),
                        'command_change_verification': report.get(app_id, {}).get('command_change_verification'),
                        'compatibility': report.get(app_id, {}).get('compatibility', {}),
                        'compatibility_from_installed': report.get(app_id, {}).get('compatibility_from_installed'),
                        'agent_cases': (report.get('e2e') or {}).get('agent_cases', {}).get(app_id),
                        'cli_cases': (report.get('e2e') or {}).get('agent_cases', {}).get('craft-cli'),
                        'bridge_cases': (report.get('e2e') or {}).get('agent_cases', {}).get('desktop_bridge_protocol'),
                        'interactive_sessions': (report.get('e2e') or {}).get('agent_cases', {})
                            .get('interactive-sessions', {}).get('backends', {}).get(app_id),
                    }
                    if app_id == 'filmcraft':
                        verified_versions[app_id]['sequence_nesting'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-sequence-nesting')
                        verified_versions[app_id]['graphics_text'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-graphics-text')
                        verified_versions[app_id]['track_targeting'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-targeting')
                        verified_versions[app_id]['clip_timing'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-clip-timing')
                        verified_versions[app_id]['masks'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-masks')
                        verified_versions[app_id]['export_queue'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-export-queue')
                        verified_versions[app_id]['essential_sound'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-essential-sound')
                        verified_versions[app_id]['mixer_routing'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-mixer-routing')
                        verified_versions[app_id]['color'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-color')
                        verified_versions[app_id]['transcript'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-transcript')
                        verified_versions[app_id]['effect_cases'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-effects')
                        verified_versions[app_id]['multicam'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-multicam')
                        verified_versions[app_id]['media_relink'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-media')
                        verified_versions[app_id]['trim_monitor'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-trim')
                        verified_versions[app_id]['graphics_layout'] = (report.get('e2e') or {}).get('agent_cases', {}).get('filmcraft-graphics-layout')
                    else:
                        verified_versions[app_id]['point_tracking'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-point-tracking')
                        verified_versions[app_id]['camera_rig'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-camera-rig')
                        verified_versions[app_id]['focus_target'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-focus-target')
                        verified_versions[app_id]['mask_edges'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-mask-edges')
                        verified_versions[app_id]['puppet'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-puppet')
                        verified_versions[app_id]['paint'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-paint')
                        verified_versions[app_id]['essential'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-essential')
                        verified_versions[app_id]['layer_styles'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-layer-styles')
                        verified_versions[app_id]['layer_layout'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-layout')
                        verified_versions[app_id]['layer_timing'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-layer-timing')
                        verified_versions[app_id]['precompose'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-precompose')
                        verified_versions[app_id]['canvas'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-canvas')
                        verified_versions[app_id]['effect_stack'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-effect-stack')
                        verified_versions[app_id]['audio_keys'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-audio-keys')
                        verified_versions[app_id]['key_groups'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-key-groups')
                        verified_versions[app_id]['key_assistants'] = (report.get('e2e') or {}).get('agent_cases', {}).get('effectcraft-key-assistants')
                    failed_versions.pop(app_id, None)
                    apps[app_id].update({
                        'action': 'upgraded',
                        'installed_path': new_cli,
                        'zip_sha256': st['sha256'],
                        'contract_e2e_seconds': (report.get('e2e') or {}).get('elapsed_seconds'),
                        'compatibility': report.get(app_id, {}).get('compatibility', {}),
                        'kept_versions': kept,
                        'removed_versions': removed,
                    })
                    upgraded.append(app_id)
                except (OSError, ValueError, RuntimeError) as exc:
                    apps[app_id]['action'] = 'error_install'
                    apps[app_id]['error'] = str(exc)

    for app_id, item in apps.items():
        if item.get('action') in ('skipped_known_failure', 'error_missing_asset', 'error_checksum', 'error_download', 'error_install'):
            if app_id not in blocked:
                blocked.append(app_id)

    any_fetch_error = any(item.get('action') == 'fetch_error' for item in apps.values())
    any_deferred = any(item.get('action') == 'deferred_cooldown' for item in apps.values())
    any_would = any(item.get('action') == 'would_upgrade' for item in apps.values())

    if fetch_ok_count == 0:
        status = 'failed'
    elif dry_run:
        if any_would:
            status = 'dry_run_updates_available'
        elif blocked:
            status = 'blocked'
        elif any_deferred:
            status = 'deferred'
        else:
            status = 'up_to_date'
    elif upgraded and (blocked or any_fetch_error):
        status = 'partial'
    elif upgraded:
        status = 'upgraded'
    elif blocked:
        status = 'blocked'
    elif any_deferred:
        status = 'deferred'
    elif any_fetch_error:
        status = 'partial'
    else:
        status = 'up_to_date'

    state_saved = False
    if not dry_run and fetch_ok_count > 0:
        _write_json_atomic(resolved_state, {
            'schema_version': 1,
            'checked_at': checked_at,
            'last_seen_tags': prev_tags,
            'verified_versions': verified_versions,
            'failed_versions': failed_versions,
            'repos': prev_repos,
            'last_upgrade_summary': {
                'status': status,
                'upgraded': upgraded,
                'blocked': blocked,
            },
        })
        state_saved = True

    upgraded_tags = {
        app_id: (verified_versions.get(app_id) or {}).get('tag')
        for app_id in upgraded
        if (verified_versions.get(app_id) or {}).get('tag')
    }
    cloud_linux_sync = (
        sync_cloud_linux_tools(upgraded, target_tags=upgraded_tags, timeout=timeout)
        if (upgraded and not custom_tools and not dry_run)
        else None
    )

    rollback_versions = {
        app_id: [p.name for p in _list_installed_dirs(tools_root, app_id)]
        for app_id, _ in TRACKED_REPOS
    }
    out_payload = {
        'status': status,
        'dry_run': dry_run,
        'checked_at': checked_at,
        'tools_dir': str(tools_root),
        'upgraded': upgraded,
        'blocked': blocked,
        'apps': apps,
        'rollback_versions': rollback_versions,
        'prune_warnings': prune_warnings,
        'state': {
            'path': str(resolved_state),
            'saved': state_saved,
            'warning': state_warning,
        },
    }
    if cloud_linux_sync is not None:
        out_payload['cloud_linux_sync'] = cloud_linux_sync
    return out_payload
