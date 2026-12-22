"""Run the supported native workflows as an Agent using the public stdio MCP."""
import base64
from collections import defaultdict
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from anyio.from_thread import start_blocking_portal
from mcp import Client, StdioServerParameters

from openedit_engine.software_detection import parse_semver
import effectcraft_native_cases
import filmcraft_native_cases


def case_result(evidence):
    """A child suite can report several failures without raising on the first one."""
    status = evidence['status']
    report = {'status': status, 'evidence': evidence}
    if status != 'passed':
        rows = evidence.get('cases') or evidence.get('tools') or evidence.get('checks') or {}
        problems = [f"{name}: {row.get('error', row.get('reason', row['status']))}"
                    for name, row in rows.items() if row['status'] == 'failed']
        report.update(status='failed', error='; '.join(problems) or evidence.get('error') or 'Suite did not pass')
    return report


def _native_command_ids(tool, arguments):
    if tool in ('execute_command', 'command_run'):
        entries = [arguments]
    elif tool in ('command_batch', 'batch'):
        entries = arguments.get('steps', [])
    else:
        return
    for entry in entries:
        command = entry.get('id') or entry.get('command')
        if isinstance(command, str):
            yield command


def _session_case(call, run_case):
    opened = {}
    commands = defaultdict(set)

    def tracked(tool, params):
        reply = call(tool, params)
        if tool != 'craft_session' or reply.is_error:
            return reply
        action = params['action']
        session_id = params.get('session_id')
        if action == 'open':
            state = json.loads(reply.content[0].text)
            if state['mode'] == 'headless':
                opened[state['session_id']] = state['backend']
        elif action == 'close':
            opened.pop(session_id, None)
        elif action == 'call' and session_id in opened and params['tool'] in ('command_run', 'execute_command'):
            commands[opened[session_id]].update(
                _native_command_ids(params['tool'], params.get('arguments') or {}))
        return reply

    report = run_case(tracked)
    return report, commands if report['status'] == 'passed' else {}


def filmcraft_effects(run, directory, catalog):
    import fc_audio_effect_cases
    import fc_transition_cases
    import fc_video_effect_cases

    ids = {row['id'] for row in catalog}
    if not ids or len(ids) != len(catalog):
        raise ValueError('FilmCraft returned an empty catalog or duplicate effect IDs')
    groups = {}
    outstanding = set(ids)
    errors = []
    for name, kinds, suite in (
        ('video', {'Video'}, fc_video_effect_cases),
        ('audio', {'Audio'}, fc_audio_effect_cases),
        ('transitions', {'VideoTransition', 'AudioTransition'}, fc_transition_cases),
    ):
        expected = {row['id'] for row in catalog if row['kind'] in kinds}
        try:
            evidence = suite.verify(run, directory, catalog)
            groups[name] = case_result(evidence)
            rows = evidence['cases']
            passed = {key for key, row in rows.items() if row['status'] == 'passed'}
            outstanding -= expected & passed
            if groups[name]['status'] != 'passed':
                errors.append(f"{name}: {groups[name]['error']}")
            if set(rows) - expected:
                errors.append(f'{name}: unexpected IDs {sorted(set(rows) - expected)}')
        except Exception as exc:
            groups[name] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
            errors.append(f"{name}: {groups[name]['error']}")
    if outstanding:
        errors.append(f'Unverified effect IDs: {sorted(outstanding)}')
    report = {'status': 'failed' if errors else 'passed', 'declared': len(ids),
              'verified': len(ids - outstanding), 'unverified': sorted(outstanding), 'groups': groups}
    if errors:
        report['error'] = '\n'.join(errors)
    return report


def verify(work_dir):
    import craft_scene_cases

    reports = {}
    with tempfile.TemporaryDirectory(prefix='openedit-craft-jobs-') as tmp, start_blocking_portal() as portal:
        # Keep bridge fixtures and EffectCraft recovery checkpoints isolated.
        ec_profile = Path(tmp) / 'effectcraft-config'
        ec_token = '0123456789abcdef' * 4
        environment = dict(os.environ, TMP=tmp, TEMP=tmp, TMPDIR=tmp, FILMCRAFT_CONTROL_TOKEN='openedit-test-session',
                           EFFECTCRAFT_CONTROL_TOKEN=ec_token, EFFECTCRAFT_CONFIG_DIR=str(ec_profile))
        parameters = StdioServerParameters(command=sys.executable, env=environment, args=[
            '-m', 'openedit_engine.mcp_server', '--no-release-check', '--state-dir', tmp,
        ])
        with portal.wrap_async_context_manager(Client(parameters)) as client:
            def call(tool, params):
                reply = portal.call(client.call_tool, tool, params)
                if reply.is_error or not isinstance(reply.structured_content, dict):
                    raise RuntimeError(f'{tool} failed: {reply.content}')
                return reply.structured_content

            def job(operation, params):
                status = call('start_job', {'operation': operation, 'params': params, 'timeout_seconds': 120})
                if not status.get('job_id'):
                    raise RuntimeError(f'{operation} rejected: {status}')
                while status['finished'] is None:
                    time.sleep(.1)
                    status = call('job_status', {'job_id': status['job_id']})
                if status['state'] != 'succeeded':
                    raise RuntimeError(status.get('stdout_tail') or status.get('stderr_tail') or str(status))
                pages = []
                offset = 0
                while offset is not None:
                    page = call('read_job_output', {'job_id': status['job_id'], 'offset': offset, 'limit': 65536})
                    if 'text' not in page:
                        raise RuntimeError(f"{operation}: {page.get('error', 'MCP returned no job output')}")
                    if page['truncated']:
                        raise RuntimeError(f'{operation}: job output truncated')
                    pages.append(page['text'])
                    offset = page['next_offset']
                return json.loads(''.join(pages))

            def native(backend, calls=None, project=None, **filters):
                with tempfile.TemporaryDirectory(dir=tmp) as exchange:
                    response = Path(exchange) / 'response.json'
                    params = {'backend': backend, 'out': str(response), **filters}
                    if calls is not None:
                        if len(calls) > 12:
                            request = Path(exchange) / 'calls.json'
                            request.write_text(json.dumps(calls, ensure_ascii=False), encoding='utf-8')
                            params['calls'] = str(request)
                        else:
                            params['calls'] = calls
                    if project is not None:
                        params['project'] = str(project)
                    job('craft-tools', params)
                    return json.loads(response.read_text(encoding='utf-8'))

            def session_call(tool, params):
                return portal.call(client.call_tool, tool, params)

            session_commands = defaultdict(dict)

            def verify_session_case(name, run_case):
                report, executed = _session_case(session_call, run_case)
                for backend, commands in executed.items():
                    if commands:
                        session_commands[backend][name] = commands
                return report

            try:
                import craft_session_cases
                reports['interactive-sessions'] = verify_session_case('interactive-sessions', lambda call:
                    craft_session_cases.verify(call, work_dir))
            except Exception as exc:
                reports['interactive-sessions'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
            try:
                import fc_autosave_session_cases
                reports['filmcraft-session-autosave'] = verify_session_case('filmcraft-session-autosave', lambda call:
                    fc_autosave_session_cases.verify(call, work_dir / 'filmcraft-session-autosave', Path(tmp)))
            except Exception as exc:
                reports['filmcraft-session-autosave'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
            try:
                import ec_autosave_session_cases
                reports['effectcraft-session-autosave'] = verify_session_case('effectcraft-session-autosave', lambda call:
                    ec_autosave_session_cases.verify(call, work_dir / 'effectcraft-session-autosave', ec_profile))
            except Exception as exc:
                reports['effectcraft-session-autosave'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}

            def paged_catalog(backend, field, filter_name):
                search = {filter_name: '*'}
                rows = native(backend, **search)[field]
                ids = [row['id'] for row in rows]
                search['backend'] = backend
                first = job('craft-tools', search)
                if first['total'] != len(ids) or [row['id'] for row in first[field]] != ids[:24]:
                    raise ValueError(f'{backend} inline {field} disagree with full inventory')
                if len(ids) > 24:
                    tail = job('craft-tools', {**search, 'offset': len(ids) - 2})
                    if (first['next_offset'] != 24 or tail['next_offset'] is not None
                            or [row['id'] for row in tail[field]] != ids[-2:]):
                        raise ValueError(f'{backend} inline {field} pagination lost the final IDs')
                return rows

            try:
                import craft_bridge_cases
                def screenshot(params):
                    reply = portal.call(client.call_tool, 'desktop_screenshot', params)
                    if reply.is_error:
                        raise ValueError(f'desktop_screenshot failed: {reply.content}')
                    return base64.b64decode(next(item.data for item in reply.content if item.type == 'image'))

                reports['desktop_bridge_protocol'] = craft_bridge_cases.verify(
                    job, Path(tmp).resolve(), screenshot, session_call, effectcraft_token=ec_token,
                )
            except Exception as exc:
                reports['desktop_bridge_protocol'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}

            for backend, cases in [('filmcraft', filmcraft_native_cases), ('effectcraft', effectcraft_native_cases)]:
                used = set()
                invoked_commands = set()

                def run(backend, calls, project=None, *, data_dir=None):
                    profile = {'data_dir': str(data_dir)} if data_dir is not None else {}
                    report = native(backend, calls, project, **profile)
                    used.update(step['tool'] for step in calls)
                    for step in calls:
                        invoked_commands.update(_native_command_ids(step['tool'], step.get('arguments', {})))
                    return report['results']

                try:
                    discovery = native(backend)
                    catalog = discovery['tools']
                    expected = os.environ.get(f'OPENEDIT_{backend.upper()}_CLI')
                    if expected and Path(expected).resolve() != Path(discovery['cli']).resolve():
                        raise RuntimeError(f"{backend}: public MCP used {discovery['cli']}, expected {expected}")
                    headless = {tool['name'] for tool in catalog if not tool['requires_desktop']}
                    directory = work_dir / backend
                    directory.mkdir()
                    evidence = cases.verify(run, directory, version=discovery['version'])
                    effects = paged_catalog(backend, 'effects', 'effect_filter')
                    if backend == 'filmcraft':
                        reports['filmcraft-effects'] = filmcraft_effects(run, directory, effects)
                        import fc_export_queue_cases
                        try:
                            queue = fc_export_queue_cases.verify(run, directory / 'export-queue')
                            reports['filmcraft-export-queue'] = {**queue, 'version': discovery['version']}
                        except Exception as exc:
                            reports['filmcraft-export-queue'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_mask_cases
                        try:
                            masks = fc_mask_cases.verify(job, run, directory / 'masks')
                            reports['filmcraft-masks'] = masks
                            invoked_commands.update(masks['native_commands'])
                        except Exception as exc:
                            reports['filmcraft-masks'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_mixer_routing_cases
                        try:
                            reports['filmcraft-mixer-routing'] = fc_mixer_routing_cases.verify(run, directory / 'mixer')
                        except Exception as exc:
                            reports['filmcraft-mixer-routing'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_speed_cases
                        try:
                            speed = fc_speed_cases.verify(job, run, directory / 'clip-timing')
                            reports['filmcraft-clip-timing'] = speed
                            invoked_commands.update(speed['native_clip_commands'])
                        except Exception as exc:
                            reports['filmcraft-clip-timing'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_sequence_nesting_cases
                        try:
                            reports['filmcraft-sequence-nesting'] = case_result(fc_sequence_nesting_cases.verify(
                                run, directory / 'sequence-nesting'))
                        except Exception as exc:
                            reports['filmcraft-sequence-nesting'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_graphics_text_cases
                        try:
                            titles = fc_graphics_text_cases.verify(job, run, directory / 'graphics-text')
                            reports['filmcraft-graphics-text'] = titles
                            invoked_commands.update(titles['native_commands'])
                        except Exception as exc:
                            reports['filmcraft-graphics-text'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_graphics_layout_cases
                        try:
                            reports['filmcraft-graphics-layout'] = case_result(fc_graphics_layout_cases.verify(
                                run, directory / 'graphics-layout'))
                        except Exception as exc:
                            reports['filmcraft-graphics-layout'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_multicam_cases
                        def multicam_preview(params):
                            reply = session_call('multicam_preview', params)
                            if reply.is_error:
                                raise ValueError(str(reply.content))
                            report = json.loads(next(item.text for item in reply.content if item.type == 'text'))
                            png = base64.b64decode(next(item.data for item in reply.content if item.type == 'image'))
                            return report, png

                        try:
                            reports['filmcraft-multicam'] = fc_multicam_cases.verify(
                                job, run, multicam_preview, directory / 'multicam', session_call)
                        except Exception as exc:
                            reports['filmcraft-multicam'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        cut = evidence['tools']['command_batch']
                        if cut['status'] == 'passed':
                            from filmcraft_marker_cases import verify as verify_markers
                            reports['filmcraft-review-markers'] = verify_markers(job, run, directory / 'markers',
                                                                                cut['original_project'])
                            invoked_commands.update(reports['filmcraft-review-markers']['native_commands'])
                            import fc_trim_cases
                            try:
                                reports['filmcraft-trim'] = fc_trim_cases.verify(
                                    run, cut['original_project'], directory / 'trim-monitor')
                            except Exception as exc:
                                reports['filmcraft-trim'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                            try:
                                ranges = fc_trim_cases.verify_ranges(job, run, cut['original_project'],
                                                                    directory / 'range-edits')
                                reports['filmcraft-range-edits'] = ranges
                                invoked_commands.update(ranges['native_commands'])
                            except Exception as exc:
                                reports['filmcraft-range-edits'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                            try:
                                edits = fc_trim_cases.verify_sequence_edits(job, run, directory / 'sequence-edits')
                                reports['filmcraft-sequence-edits'] = edits
                                invoked_commands.update(edits['native_commands'])
                            except Exception as exc:
                                reports['filmcraft-sequence-edits'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                            import fc_advanced_trim_cases
                            try:
                                advanced = fc_advanced_trim_cases.verify(job, run, directory / 'advanced-trim')
                                reports['filmcraft-advanced-trim'] = advanced
                                invoked_commands.update(advanced['native_commands'])
                            except Exception as exc:
                                reports['filmcraft-advanced-trim'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        captions = evidence['tools']['captions.editing']
                        if captions['status'] == 'passed':
                            from filmcraft_caption_cases import verify_review
                            reports['filmcraft-caption-review'] = verify_review(job, directory, captions)
                    elif evidence['cases']['effect_roundtrip']['status'] == 'passed':
                        verified = evidence['cases']['effect_roundtrip']['evidence']['projects']
                        attached = {item for group in verified for item in group['effects']}
                        if (not attached or {row['id'] for row in effects} != attached
                                or any(row['entrypoint']['tool'] != 'add_effect' for row in effects)):
                            raise ValueError('EffectCraft workbench effect directory differs from exercised native effects')
                    listing = 'command_list' if backend == 'filmcraft' else 'list_commands'
                    catalog_rows, = native(backend, [{'tool': listing}])['results']
                    if isinstance(catalog_rows, dict):
                        catalog_rows = catalog_rows['commands']
                    declared = {row if isinstance(row, str) else row['id'] for row in catalog_rows}
                    commands = paged_catalog(backend, 'commands', 'command_filter')
                    if backend == 'filmcraft':
                        import fc_targeting_cases
                        import fc_transcript_cases
                        import fc_essential_sound_cases
                        try:
                            audio_preset = next(row for row in commands if row['id'] == 'essentialSound.savePreset')
                            sound = fc_essential_sound_cases.verify(job, run, directory / 'essential-sound',
                                                                    audio_preset['copy_to_project'])
                            reports['filmcraft-essential-sound'] = sound
                            invoked_commands.update(sound['native_commands'])
                        except Exception as exc:
                            reports['filmcraft-essential-sound'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        try:
                            speech = next(row for row in commands if row['id'] == 'transcript.generate')
                            reports['filmcraft-transcript'] = fc_transcript_cases.verify(
                                job, run, directory / 'transcript', speech['alternative_calls']['inspect_models'])
                        except Exception as exc:
                            reports['filmcraft-transcript'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_color_cases
                        try:
                            preset = next(row for row in commands if row['id'] == 'lumetri.applyPreset')
                            color = fc_color_cases.verify(job, run, directory / 'color', preset['alternative_calls']['list_presets'])
                            reports['filmcraft-color'] = color
                            invoked_commands.update(color['native_clip_commands'])
                        except Exception as exc:
                            reports['filmcraft-color'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        try:
                            targeting = next(c for c in commands if c['id'] == 'timeline.setTargeting')
                            reports['filmcraft-targeting'] = fc_targeting_cases.verify(
                                run, directory / 'targeting', targeting['alternative_calls'])
                        except Exception as exc:
                            reports['filmcraft-targeting'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        graphics = reports['filmcraft-graphics-layout']
                        if graphics['status'] == 'passed':
                            try:
                                reports['filmcraft-layout-session'] = fc_graphics_layout_cases.verify_live(
                                    session_call, commands, graphics['evidence'], directory / 'graphics-layout')
                            except Exception as exc:
                                reports['filmcraft-layout-session'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_media_cases
                        link = next(row for row in commands if row['id'] == 'media.linkMedia')
                        try:
                            reports['filmcraft-media'] = fc_media_cases.verify(
                                run, directory / 'media-relink', link['alternative_calls']['auto_relink_folder'])
                        except Exception as exc:
                            reports['filmcraft-media'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        try:
                            replacements = fc_media_cases.verify_replacement(job, run, directory / 'replace-media')
                            reports['filmcraft-clip-replacement'] = replacements
                            invoked_commands.update(replacements['native_commands'])
                        except Exception as exc:
                            reports['filmcraft-clip-replacement'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_project_manager_cases
                        try:
                            reports['filmcraft-project-manager'] = fc_project_manager_cases.verify(run, directory / 'project-manager')
                        except Exception as exc:
                            reports['filmcraft-project-manager'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_project_template_cases
                        try:
                            reports['filmcraft-project-template'] = fc_project_template_cases.verify(run, directory / 'project-template')
                        except Exception as exc:
                            reports['filmcraft-project-template'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_subclip_cases
                        try:
                            reports['filmcraft-subclips'] = fc_subclip_cases.verify(job, run, directory / 'subclips')
                        except Exception as exc:
                            reports['filmcraft-subclips'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_audio_channel_cases
                        try:
                            reports['filmcraft-audio-channels'] = fc_audio_channel_cases.verify(run, directory / 'audio-channels')
                        except Exception as exc:
                            reports['filmcraft-audio-channels'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_music_remix_cases
                        try:
                            reports['filmcraft-music-remix'] = fc_music_remix_cases.verify(run, directory / 'music-remix')
                        except Exception as exc:
                            reports['filmcraft-music-remix'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_clip_sync_cases
                        try:
                            reports['filmcraft-clip-sync'] = fc_clip_sync_cases.verify(run, directory / 'clip-sync')
                        except Exception as exc:
                            reports['filmcraft-clip-sync'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        try:
                            reports['filmcraft-scene-detection'] = craft_scene_cases.verify_filmcraft(
                                run, directory / 'scene-detection')
                        except Exception as exc:
                            reports['filmcraft-scene-detection'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_assemble_cases
                        try:
                            assembly = next(row for row in commands if row['id'] == 'clip.automateToSequence')
                            reports['filmcraft-assembly'] = fc_assemble_cases.verify(
                                run, directory / 'assembly', assembly['alternative_calls']['at_markers'])
                        except Exception as exc:
                            reports['filmcraft-assembly'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_search_bin_cases
                        try:
                            reports['filmcraft-search-bins'] = verify_session_case('filmcraft-search-bins', lambda call:
                                fc_search_bin_cases.verify(run, directory / 'search-bins', call))
                        except Exception as exc:
                            reports['filmcraft-search-bins'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_simplify_cases
                        try:
                            reports['filmcraft-simplify'] = fc_simplify_cases.verify(run, directory / 'simplify')
                        except Exception as exc:
                            reports['filmcraft-simplify'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_interpret_cases
                        try:
                            reports['filmcraft-interpret-footage'] = fc_interpret_cases.verify(run, directory / 'interpret')
                        except Exception as exc:
                            reports['filmcraft-interpret-footage'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_embedded_caption_cases
                        try:
                            reports['filmcraft-embedded-captions'] = fc_embedded_caption_cases.verify(
                                job, run, directory / 'embedded-captions')
                        except Exception as exc:
                            reports['filmcraft-embedded-captions'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_frame_match_cases
                        try:
                            reports['filmcraft-frame-match'] = verify_session_case(
                                'filmcraft-frame-match',
                                lambda call: fc_frame_match_cases.verify(call, directory / 'frame-match'))
                        except Exception as exc:
                            reports['filmcraft-frame-match'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_duplicate_frame_cases
                        try:
                            reports['filmcraft-duplicate-frames'] = verify_session_case(
                                'filmcraft-duplicate-frames',
                                lambda call: fc_duplicate_frame_cases.verify(call, directory / 'duplicate-frames'))
                        except Exception as exc:
                            reports['filmcraft-duplicate-frames'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_interchange_cases
                        try:
                            reports['filmcraft-native-interchange'] = verify_session_case(
                                'filmcraft-native-interchange',
                                lambda call: fc_interchange_cases.verify(call, directory / 'native-interchange'))
                        except Exception as exc:
                            reports['filmcraft-native-interchange'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_offline_placeholder_cases
                        try:
                            reports['filmcraft-offline-placeholder'] = verify_session_case(
                                'filmcraft-offline-placeholder',
                                lambda call: fc_offline_placeholder_cases.verify(call, directory / 'offline-placeholder'))
                        except Exception as exc:
                            reports['filmcraft-offline-placeholder'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_render_preview_cases
                        try:
                            reports['filmcraft-preview-cache'] = verify_session_case(
                                'filmcraft-preview-cache',
                                lambda call: fc_render_preview_cases.verify(call, directory / 'preview-cache'))
                        except Exception as exc:
                            reports['filmcraft-preview-cache'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import fc_captioned_subsequence_cases
                        try:
                            subsequence = fc_captioned_subsequence_cases.verify(job, run, directory / 'captioned-subsequence')
                            reports['filmcraft-captioned-subsequence'] = subsequence
                            invoked_commands.add('sequence.makeSubsequence')
                        except Exception as exc:
                            reports['filmcraft-captioned-subsequence'] = {
                                'status': 'failed', 'error': str(exc) or type(exc).__name__}
                    if backend == 'effectcraft':
                        import ec_render_modules_cases
                        try:
                            reports['effectcraft-render-modules'] = verify_session_case(
                                'effectcraft-render-modules',
                                lambda call: ec_render_modules_cases.verify(call, directory / 'render-modules'))
                        except Exception as exc:
                            reports['effectcraft-render-modules'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_project_cleanup_cases
                        try:
                            reports['effectcraft-project-cleanup'] = verify_session_case(
                                'effectcraft-project-cleanup',
                                lambda call: ec_project_cleanup_cases.verify(call, directory / 'project-cleanup'))
                        except Exception as exc:
                            reports['effectcraft-project-cleanup'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_footage_replace_cases
                        try:
                            reports['effectcraft-footage-replacement'] = verify_session_case(
                                'effectcraft-footage-replacement',
                                lambda call: ec_footage_replace_cases.verify(call, run, directory / 'footage-replacement'))
                        except Exception as exc:
                            reports['effectcraft-footage-replacement'] = {
                                'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_footage_audio_cases
                        try:
                            reports['effectcraft-footage-audio-delivery'] = verify_session_case(
                                'effectcraft-footage-audio-delivery',
                                lambda call: ec_footage_audio_cases.verify(call, directory / 'footage-audio'))
                        except Exception as exc:
                            reports['effectcraft-footage-audio-delivery'] = {
                                'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_expression_cases
                        try:
                            reports['effectcraft-expressions'] = ec_expression_cases.verify(run, directory / 'expressions')
                        except Exception as exc:
                            reports['effectcraft-expressions'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_track_matte_cases
                        try:
                            reports['effectcraft-track-matte'] = ec_track_matte_cases.verify(run, directory / 'track-matte')
                        except Exception as exc:
                            reports['effectcraft-track-matte'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        try:
                            reports['effectcraft-scene-detection'] = craft_scene_cases.verify_effectcraft(
                                run, directory / 'scene-detection')
                        except Exception as exc:
                            reports['effectcraft-scene-detection'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_video_data_cases
                        try:
                            reports['effectcraft-video-data'] = ec_video_data_cases.verify(run, directory / 'video-data')
                        except Exception as exc:
                            reports['effectcraft-video-data'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_model_cases
                        try:
                            reports['effectcraft-model'] = ec_model_cases.verify(run, directory / 'model')
                        except Exception as exc:
                            reports['effectcraft-model'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_comp_from_selection_cases
                        try:
                            reports['effectcraft-selection-comps'] = ec_comp_from_selection_cases.verify(
                                run, directory / 'selection-comps')
                        except Exception as exc:
                            reports['effectcraft-selection-comps'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_save_current_preview_cases
                        try:
                            reports['effectcraft-current-preview'] = ec_save_current_preview_cases.verify(
                                run, directory / 'current-preview')
                        except Exception as exc:
                            reports['effectcraft-current-preview'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_content_fill_cases
                        try:
                            reports['effectcraft-content-fill'] = ec_content_fill_cases.verify(run, directory / 'content-fill')
                        except Exception as exc:
                            reports['effectcraft-content-fill'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_timeline_interchange_cases
                        def interchange_run(target, calls, project=None):
                            if target == 'filmcraft':
                                return native(target, calls, project)['results']
                            return run(target, calls, project)

                        try:
                            reports['effectcraft-timeline-interchange'] = ec_timeline_interchange_cases.verify(
                                interchange_run, directory / 'timeline-interchange')
                        except Exception as exc:
                            reports['effectcraft-timeline-interchange'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_mask_tracking_cases
                        try:
                            reports['effectcraft-mask-tracking'] = ec_mask_tracking_cases.verify(run, directory / 'mask-tracking')
                        except Exception as exc:
                            reports['effectcraft-mask-tracking'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_anim_preset_cases
                        try:
                            reports['effectcraft-animation-presets'] = ec_anim_preset_cases.verify(run, directory / 'animation-presets')
                        except Exception as exc:
                            reports['effectcraft-animation-presets'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_autotrace_cases
                        import ec_frameblend_cases
                        import ec_marker_cases
                        for name, suite in (('frame-blending', ec_frameblend_cases), ('auto-trace', ec_autotrace_cases),
                                            ('markers', ec_marker_cases)):
                            try:
                                reports['effectcraft-' + name] = case_result(suite.verify(run, directory / name))
                            except Exception as exc:
                                reports['effectcraft-' + name] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_lottie_cases
                        try:
                            reports['effectcraft-lottie'] = ec_lottie_cases.verify(run, directory / 'lottie')
                        except Exception as exc:
                            reports['effectcraft-lottie'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_media_cases
                        try:
                            reports['effectcraft-media'] = case_result(ec_media_cases.verify(run, directory / 'media-management'))
                        except Exception as exc:
                            reports['effectcraft-media'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_essential_cases
                        try:
                            reports['effectcraft-essential'] = ec_essential_cases.verify(run, directory / 'essential')
                        except Exception as exc:
                            reports['effectcraft-essential'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_paint_cases
                        try:
                            reports['effectcraft-paint'] = ec_paint_cases.verify(run, directory / 'paint')
                        except Exception as exc:
                            reports['effectcraft-paint'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_roto_classic_cases
                        try:
                            reports['effectcraft-roto-classic'] = verify_session_case(
                                'effectcraft-roto-classic',
                                lambda call: ec_roto_classic_cases.verify(call, directory / 'roto-classic'))
                        except Exception as exc:
                            reports['effectcraft-roto-classic'] = {
                                'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_camera_rig_cases
                        try:
                            rig = ec_camera_rig_cases.verify(run, directory / 'camera-rig')
                            reports['effectcraft-camera-rig'] = {**rig, 'version': discovery['version']}
                        except Exception as exc:
                            reports['effectcraft-camera-rig'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_camera_commands_cases
                        try:
                            reports['effectcraft-camera-commands'] = verify_session_case(
                                'effectcraft-camera-commands',
                                lambda call: ec_camera_commands_cases.verify(call, directory / 'camera-commands'))
                        except Exception as exc:
                            reports['effectcraft-camera-commands'] = {
                                'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        reports['effectcraft-focus-target'] = cases.verify_camera_focus_target(job, run, directory / 'focus-target')
                        import ec_puppet_cases
                        try:
                            reports['effectcraft-puppet'] = ec_puppet_cases.verify(run, directory / 'puppet')
                        except Exception as exc:
                            reports['effectcraft-puppet'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_audio_keys_cases
                        try:
                            audio_keys = next(c for c in commands if c['id'] == 'keys.audioToKeyframes')
                            reports['effectcraft-audio-keys'] = ec_audio_keys_cases.verify(
                                run, directory / 'audio-keys', audio_keys['alternative_calls']['inspect_controller'])
                        except Exception as exc:
                            reports['effectcraft-audio-keys'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_effect_stack_cases
                        try:
                            manager = next(c for c in commands if c['id'] == 'effect.manage')
                            reports['effectcraft-effect-stack'] = ec_effect_stack_cases.verify(
                                run, directory / 'effect-stack', manager['alternative_calls'])
                        except Exception as exc:
                            reports['effectcraft-effect-stack'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_precomp_cases
                        import ec_canvas_cases
                        try:
                            unpack = next(c for c in commands if c['id'] == 'layer.unprecompose')
                            nested = ec_precomp_cases.verify(run, directory / 'nesting', session_call,
                                                            unpack['alternative_calls']['inspect_unpack'],
                                                            version=discovery['version'])
                            reports['effectcraft-precompose'] = nested
                        except Exception as exc:
                            reports['effectcraft-precompose'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        if reports['effectcraft-precompose']['status'] == 'passed':
                            try:
                                copy = next(c for c in commands if c['id'] == 'comp.copyFrame')
                                reports['effectcraft-canvas'] = ec_canvas_cases.verify(
                                    run, nested['seed'], directory / 'canvas', copy['alternative_calls']['inline_frame'])
                            except Exception as exc:
                                reports['effectcraft-canvas'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_layer_timing_cases
                        try:
                            reports['effectcraft-layer-timing'] = ec_layer_timing_cases.verify(run, directory / 'layer-timing')
                        except Exception as exc:
                            reports['effectcraft-layer-timing'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_layout_cases
                        try:
                            reports['effectcraft-layout'] = verify_session_case('effectcraft-layout', lambda call:
                                ec_layout_cases.verify(job, run, directory / 'layer-layout', call))
                        except Exception as exc:
                            reports['effectcraft-layout'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        import ec_style_cases
                        try:
                            options = next(row for row in commands if row['id'] == 'layer.style.options')
                            reports['effectcraft-layer-styles'] = ec_style_cases.verify(
                                run, directory / 'layer-styles', options['alternative_calls']['inspect_properties'])
                        except Exception as exc:
                            reports['effectcraft-layer-styles'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                        selection, = (row for row in commands if row['id'] == 'text.setSelection')
                        parsed_ec = parse_semver(discovery['version'])
                        if parsed_ec is not None and parsed_ec[:3] >= (0, 26, 0):
                            select_all = selection['alternative_calls']['select_all']
                            _, _, selected, _, text_value = run(backend, [
                                {'tool': 'execute_command', 'arguments': {'command': 'comp.new', 'params': {'name': 'Text'}}},
                                {'tool': 'execute_command', 'arguments': {'command': 'layer.newText', 'params': {'name': 'Title', 'text': 'A字🙂B'}}},
                                select_all,
                                {'tool': 'execute_command', 'arguments': {'command': 'text.insert', 'params': {'text': '已校对'}}},
                                {'tool': 'get_property', 'arguments': {'comp': 'Text', 'layer': 'Title', 'path': 'text/sourceText'}}])
                            if (selected['start'], selected['end'], text_value['value']) != (0, 4, '已校对'):
                                raise ValueError('Catalog select-all template did not replace the whole Unicode text')
                            reports['effectcraft-text-selection'] = {'status': 'passed', 'selection': selected,
                                'replacement': text_value['value']}
                        reports['effectcraft-vertex-masks'] = cases.verify_vertex_masks(job, directory / 'vertex-masks')
                        import ec_mask_edge_cases
                        reports['effectcraft-mask-edges'] = ec_mask_edge_cases.verify(job, run, directory / 'mask-edges')
                        reports['effectcraft-parenting'] = cases.verify_parenting(job, run, directory / 'parenting')
                        reports['effectcraft-key-curves'] = cases.verify_key_curves(job, run, directory / 'key-curves')
                        import ec_key_group_cases
                        label_group = next(row for row in commands if row['id'] == 'keys.selectLabelGroup')
                        reports['effectcraft-key-groups'] = ec_key_group_cases.verify(
                            run, reports['effectcraft-key-curves']['revised'], directory / 'key-groups',
                            label_group['alternative_calls'])
                        import ec_key_assist_cases
                        camera_import = next(row for row in commands if row['id'] == 'keys.rpfCameraImport')
                        reports['effectcraft-key-assistants'] = ec_key_assist_cases.verify(
                            run, directory / 'key-assistants', reports['effectcraft-key-curves']['revised'],
                            camera_import['alternative_calls']['inspect_position'])
                        reports['effectcraft-adjustment'] = cases.verify_adjustment(job, run, directory / 'adjustment')
                        import ec_tracking_cases
                        try:
                            reports['effectcraft-point-tracking'] = ec_tracking_cases.verify(job, run, work_dir / 'point-tracking')
                        except Exception as exc:
                            reports['effectcraft-point-tracking'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                            raise
                        try:
                            script_dir = directory / 'script-cli'
                            script_dir.mkdir(exist_ok=True)
                            script_out = script_dir / 'renamed.ecproj'
                            sentinel = script_dir / 'after-failed-script.ecproj'
                            setup = [
                                {'command': 'comp.new', 'params': {'name': 'Script Check', 'width': 160, 'height': 96}},
                                {'command': 'layer.newSolid', 'params': {'name': 'Badge'}},
                            ]
                            false_run = job('effectcraft-exec', {'commands': json.dumps(setup), 'script': 'false'})
                            renamed = job('effectcraft-exec', {
                                'commands': json.dumps(setup),
                                'script': "app.project.activeItem.layer('Badge').name = 'Editorial'; 42;",
                                'save_as': str(script_out),
                            })
                            if (false_run.get('script_result', {}).get('ok') is not True
                                    or false_run['script_result'].get('result') is not False
                                    or renamed['comp']['layers'][0]['name'] != 'Editorial'
                                    or not script_out.is_file()):
                                raise ValueError(f'Unexpected CLI script results: {false_run} / {renamed}')
                            try:
                                job('effectcraft-exec', {
                                    'commands': json.dumps(setup),
                                    'script': "throw new Error('layout failed')",
                                    'save_as': str(sentinel),
                                })
                            except RuntimeError as exc:
                                if 'layout failed' not in str(exc) or sentinel.exists():
                                    raise ValueError(f'CLI script failure leaked or lost error: {exc}') from exc
                            else:
                                raise ValueError('effectcraft-exec accepted a throwing JSX script')
                            reports['effectcraft-script-cli'] = {
                                'status': 'passed',
                                'false_result': false_run['script_result']['result'],
                                'renamed_layer': renamed['comp']['layers'][0]['name'],
                                'error_blocked_save': True,
                            }
                        except Exception as exc:
                            reports['effectcraft-script-cli'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
                    script_case = evidence.get('tools', {}).get('script.editing', {})
                    if backend == 'filmcraft' and script_case.get('status') == 'passed':
                        style, = (row for row in commands if row['id'] == 'script.setTakeStyle')
                        for field in ('color', 'lineColors[].color'):
                            if style.get('value_hints', {}).get(field) != script_case['verified_colors']:
                                raise ValueError(f'FilmCraft {field} hints differ from the exercised script colors')
                    if not declared or len(commands) != len(declared) or {c['id'] for c in commands} != declared:
                        raise ValueError(f'{backend} workbench command directory differs from native declarations')
                    fc = backend == 'filmcraft'
                    sample = 'file.newSequence' if fc else 'comp.new'
                    entries = native(backend, command_filter=sample)['commands']
                    entry, = (row for row in entries if row['id'] == sample)
                    if (not entry['enabled'] or 'width' not in entry['params']
                            or (not fc and 'width' not in entry['schema']['properties'])):
                        raise ValueError(f'{backend} missing enabled state or input declaration for {sample}')
                    template = entry['call']
                    template['arguments']['params'] = {'name': 'Catalog roundtrip', 'width': 160, 'height': 96}
                    inspect = 'project_inspect' if fc else 'get_project'
                    created, state = run(backend, [template, {'tool': inspect}])
                    active = state['activeSequence' if fc else 'activeComp']
                    if not active or active != created['sequence' if fc else 'comp']:
                        raise ValueError(f'{backend} command template did not activate the created object')
                    sessions = {name: sorted(declared & ids) for name, ids in session_commands[backend].items()}
                    invoked_commands.update(command for ids in sessions.values() for command in ids)
                    reports[backend] = {
                        **case_result(evidence), 'cli': discovery['cli'], 'tools_exercised': sorted(used),
                        'untested_tools': sorted(headless - used),
                        'desktop_tools': sorted(tool['name'] for tool in catalog if tool['requires_desktop']),
                        'command_coverage': {'declared': len(declared), 'discoverable': len(commands),
                                             'template_verified': sample, 'invoked_by_native_cases': sorted(invoked_commands),
                                             'invoked_by_headless_sessions': sessions,
                                             'outside_native_cases': sorted(declared - invoked_commands)},
                    }
                except Exception as exc:
                    reports[backend] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
            try:
                import craft_cli_cases
                directory = work_dir / 'craft-cli'
                directory.mkdir()
                reports['craft-cli'] = case_result(craft_cli_cases.verify(job, directory))
            except Exception as exc:
                reports['craft-cli'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
            try:
                build = json.loads((work_dir / 'build' / 'build-report.json').read_text(encoding='utf-8'))
                output = work_dir / 'auto-encoder.mp4'
                encoded = job('craft-cli', {'backend': 'filmcraft', 'action': 'export', 'project': build['project'],
                              'args': [str(output), '--start', '0', '--end', '0.5', '--gpu-rendering', 'auto',
                                       '--settings', '{"hardwareEncoding":"auto"}']})
                native_result = encoded['result']['result']
                if (not native_result.get('encoder') or native_result['frames'] != 15
                        or encoded['strict_decode'] != 'passed' or encoded['probe']['video_codec'] != 'h264'):
                    raise ValueError('Automatic encoder did not deliver the half-second reference clip')
                reports['filmcraft-auto-encoder'] = {'status': 'passed', 'encoder': native_result['encoder'],
                    'frames': native_result['frames'], 'sha256': encoded['sha256'], 'strict_decode': 'passed'}
            except Exception as exc:
                reports['filmcraft-auto-encoder'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
            try:
                build = json.loads((work_dir / 'build' / 'build-report.json').read_text(encoding='utf-8'))
                checkpoints = work_dir / 'checkpoints'
                params = {'project': build['project'], 'work': str(checkpoints), 'segment_frames': 45}
                first = job('resume-export', params)
                # Replay an interruption after the segments were verified but before final delivery.
                (checkpoints / 'final.mp4').unlink()
                resumed = job('resume-export', params)
                if (len(first['rendered']) < 3 or first['rendered'] != resumed['reused'] or resumed['rendered']
                        or first['frames'] != resumed['frames'] or resumed['strict_decode'] != 'passed'):
                    raise ValueError('Verified segments were not reused for the full-length decoded export')
                reports['resume-export'] = {'status': 'passed', 'frames': resumed['frames'],
                                            'reused': resumed['reused'], 'strict_decode': resumed['strict_decode']}
            except Exception as exc:
                reports['resume-export'] = {'status': 'failed', 'error': str(exc) or type(exc).__name__}
    return reports
