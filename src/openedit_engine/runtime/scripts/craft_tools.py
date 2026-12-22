"""Run native tools in a headless session or an explicitly selected local desktop session."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from openedit_engine.api import FILMCRAFT_SEARCH_BINS_TOOL, craft_mcp_args

import craft_rpc
import craft_adaptation
import effectcraft_backend
import filmcraft_backend
from resume_export import publish
import runtime_core as core
from openedit_engine.software_backends import CRAFT_DESKTOP_TOOLS
from openedit_engine.software_detection import parse_semver

# FilmCraft 0.21.0 crates/project/src/script.rs, ScriptColor::ALL. Exercised by the candidate suite.
FILMCRAFT_SCRIPT_COLORS = (
    'Default', 'White', 'Gray', 'Violet', 'Iris', 'Caribbean', 'Lavender', 'Cerulean', 'Forest', 'Rose',
    'Mango', 'Purple', 'Blue', 'Teal', 'Magenta', 'Tan', 'Green', 'Brown', 'Yellow',
)


def discover_effects(client, backend, query):
    if backend == 'effectcraft':
        rows = client.call_tool('list_effects', {})
    else:
        rows = client.call_tool('command_run', {'id': 'effects.list', 'params': {'detail': True}})
    if isinstance(rows, dict):
        rows = rows.get('effects')
    if not isinstance(rows, list):
        raise ValueError(f'{backend}: invalid native effect catalog')
    query = query.casefold()
    matches = []
    for row in rows:
        required = ('id', 'name', 'kind') if backend == 'filmcraft' else ('id', 'name')
        if not isinstance(row, dict) or any(not isinstance(row.get(key), str) for key in required):
            raise ValueError(f'{backend}: invalid effect declaration (expected {", ".join(required)})')
        category = row.get('category') or ''
        if isinstance(category, list) and all(isinstance(part, str) for part in category):
            category = '/'.join(category)
        if not isinstance(category, str):
            raise ValueError(f'{backend}: invalid category for {row["id"]}')
        fields = (row['id'], row['name'], row.get('kind', ''), category)
        if query != '*' and not any(query in field.casefold() for field in fields):
            continue
        if backend == 'effectcraft':
            entrypoint = {'tool': 'add_effect'}
        else:
            command = {'Video': 'effects.apply', 'Audio': 'mixer.addInsert',
                       'VideoTransition': 'sequence.applyVideoTransition',
                       'AudioTransition': 'sequence.applyAudioTransition'}.get(row['kind'])
            if row['id'] in ('motion', 'opacity', 'time_remap', 'volume', 'channel_volume', 'panner'):
                command = 'effects.setParam'
            elif row['id'] in ('graphic_text', 'graphic_shape'):
                command = 'graphics.newText' if row['id'] == 'graphic_text' else 'graphics.newShape'
            entrypoint = {'tool': 'command_run', 'command': command} if command else None
        matches.append({**row, 'entrypoint': entrypoint})
    return matches


def discover_commands(client, backend, query):
    args = {} if query == '*' else {'filter': query}
    if backend == 'filmcraft':
        rows = client.call_tool('command_list', args)
        tool, key = 'command_run', 'id'
    else:
        rows = client.call_tool('list_commands', {**args, 'schemas': True})
        tool, key = 'execute_command', 'command'
    if isinstance(rows, dict):
        rows = rows.get('commands')
    if not isinstance(rows, list):
        raise ValueError(f'{backend}: invalid native command catalog')
    entries = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or not row['id']:
            raise ValueError(f'{backend}: invalid native command declaration')
        entry = {**row, 'call': {'tool': tool, 'arguments': {key: row['id'], 'params': {}}}}
        if backend == 'filmcraft' and row['id'] in ('sequence.lift', 'sequence.extract'):
            edit = 'sequence.liftRange' if row['id'] == 'sequence.lift' else 'sequence.cutRange'
            entry['input_note'] = (f'For a saved revision, use timeline with {edit}, start_frame and exclusive '
                                   'end_frame. The active sequence track targets and locks still apply.')
        if backend == 'filmcraft' and row['id'] in ('clip.replaceFromBin', 'clip.replaceFromSource',
                                                     'clip.replaceFromSourceMatchFrame'):
            entry['input_note'] = ('Use timeline to save a revision with explicit clip IDs and item ID. '
                                   'For Match Frame pass sourceFrame in the replacement media and programFrame '
                                   'in the active sequence. Read replacements for affected clips and short media.')
        if backend == 'filmcraft' and row['id'] in ('sequence.addEdit', 'sequence.addEditAllTracks',
                                                     'sequence.closeGap', 'sequence.joinThroughEdits'):
            entry['input_note'] = ('For a saved revision use timeline with the same edit ID. Pass frame and tracks '
                                   'for targeted cuts, frame for all tracks, track and gap frame to close it, '
                                   'or cut with the adjacent left and right clip IDs to join a through edit.')
        if backend == 'filmcraft' and row['id'] in ('timeline.roll', 'timeline.slide', 'timeline.slip'):
            entry['input_note'] = ('Use timeline to save a revision. Roll takes left and right clip IDs. '
                                   'Slide and Slip take clip. Supply deltaFrames in sequence frames, '
                                   'or delta in ticks. Use followLinks=false for a picture-only edit.')
        if backend == 'filmcraft' and row['id'] == 'file.projectManager':
            entry['input_note'] = ('Preview the handoff with dryRun=true and a fresh destination. Collect copies '
                                   'the source media. Consolidate trims around used ranges with handles. Set '
                                   'wait=true to receive the completed package in the same call.')
        if backend == 'filmcraft' and row['id'] in ('file.saveAsTemplate', 'file.newProjectFromTemplate'):
            entry['input_note'] = ('Pass an explicit local .fcproj template path in headless mode. The template '
                                   'keeps its source media references. Save the new project to a different path.')
        if backend == 'filmcraft' and row['id'] in ('clip.makeSubclip', 'clip.editSubclip'):
            entry['input_note'] = ('startFrame and endFrame use native media frames, with an exclusive end. '
                                   'Use item for a bin source or clip to capture an existing timeline span. '
                                   'Read the opened subclip with source.inspect.')
        if backend == 'filmcraft' and row['id'] == 'clip.audioChannels':
            entry['input_note'] = ('Source channels are zero-based. To select the right source channel in mono '
                                   'for new placements, pass format=mono and clips=[[1]].')
        if backend == 'filmcraft' and row['id'] == 'clip.extractAudio':
            entry['input_note'] = ('Pass a bin item or subclip ID and an existing output directory. Extraction uses '
                                   'the original physical channels and honors a subclip range.')
        if backend == 'filmcraft' and row['id'] in ('file.newSearchBin', 'project.editSearchBin',
                                                     'project.searchBinItems', 'project.deleteSearchBin'):
            entry['input_note'] = ('List existing IDs with openedit_search_bins. Pass bin to query or edit a search bin. '
                                   'For matching, use rows with column, operator and text, and matchAll to combine them.')
            if row['id'] in ('file.newSearchBin', 'project.editSearchBin'):
                entry['value_hints'] = {'rows[].operator': ['contains', 'doesNotContain', 'beginsWith', 'endsWith']}
        if backend == 'filmcraft' and row['id'] == 'clip.automateToSequence':
            entry['input_note'] = ('Pass bin item IDs in the wanted order with ordering=selection. For marker '
                                   'placement, create Program markers with name="" at the intended frames. Named '
                                   'review markers are skipped. The at_markers template overwrites at those '
                                   'positions without adding transitions. Save in the same batch.')
            entry['alternative_calls'] = {'at_markers': {'tool': tool, 'arguments': {
                key: row['id'], 'params': {'items': [], 'ordering': 'selection', 'placement': 'unnumberedMarkers',
                                           'method': 'overwrite', 'overlapFrames': 0,
                                           'videoTransition': False, 'audioTransition': False},
            }}}
        if backend == 'filmcraft' and row['id'] == 'sequence.simplify':
            entry['input_note'] = ('Creates and opens a simplified copy of the active sequence. Keep the original '
                                   'sequence ID if you want to create another variant. The result sequence ID '
                                   'can be opened with sequence.open. Pass keep=video or keep=audio for handoffs.')
        if backend == 'filmcraft' and row['id'] == 'clip.interpretFootage':
            entry['input_note'] = ('Pass source project item IDs. Read color.spaces for colorSpace IDs and '
                                   'media.colorInfo for detected, overridden and effective color metadata. '
                                   'Use colorSpace=auto and pixelAspect=file to restore file interpretation.')
        if backend == 'effectcraft' and row['id'] == 'file.exportTimeline':
            entry['input_note'] = ('Use a new interchange path. prerender=unsupported writes transparent ProRes '
                                   'sidecars for unsupported layers. Keep these next to the exchange file and read '
                                   'warnings. For background=true, wait with jobs.wait in the same session.')
        if backend == 'effectcraft' and row['id'] == 'file.newCompFromSelection':
            entry['input_note'] = ('Select project item IDs with project.select in the same session. single=true '
                                   'groups them in one composition. Add sequence=true to arrange them, or add overlap '
                                   'and overlapDuration for overlapping layers. Check the returned comps by ID.')
        if backend == 'effectcraft' and row['id'] == 'project.usedIn':
            entry['input_note'] = ('Pass the project item ID. The result shows direct references and their layer '
                                   'counts. Query each parent composition item to follow nested dependencies.')
        if backend == 'effectcraft' and row['id'] == 'render.saveCurrentPreview':
            entry['input_note'] = ('Saves a numbered preview sequence for the work area. Use a new basename. '
                                   'For one current frame with optional transparency, use comp.saveFrameAs.')
        if backend == 'effectcraft' and row['id'] == 'comp.saveFrameAs':
            entry['input_note'] = ('For one PNG, pass a new path. The default time is the current composition '
                                   'playhead. Pass time in seconds to choose another frame, scale to resize, '
                                   'or transparent=false to include the composition background.')
        if backend == 'effectcraft' and row['id'] in ('anim.savePreset', 'anim.applyPreset'):
            entry['input_note'] = ('Select the source property with prop.select or keys.select, then save an '
                                   '.ecpreset. Set the destination CTI before applying. An effect parameter '
                                   'saved as a property requires a matching effect on the destination layer.')
        if backend == 'filmcraft' and (row['id'].startswith(('graphics.fontSize', 'graphics.leading', 'graphics.alignText'))
                                       or row['id'] in ('graphics.setText', 'graphics.setCharStyle', 'graphics.setTextType',
                                                        'graphics.deleteLayer')):
            entry['input_note'] = ('For a saved revision use timeline with an edit of this name. Provide clip and '
                                   'the numeric zero-based layer from graphics.list. Text shortcuts select that layer '
                                   'in the clip. Character style ranges include start and exclude end.')
        if backend == 'effectcraft' and row['id'] == 'mask.new':
            entry['input_note'] = ('For a filled contour, pass closed=true with the vertices in layer pixels. '
                                   'Read the resulting mask UID from the reply or get_layer.')
        if backend == 'effectcraft' and row['id'] == 'track.mask':
            entry['input_note'] = ('Provide the footage layer and mask UID. Use start and end in composition seconds '
                                   'and wait=true for headless tracking. Reopen the saved project and read the '
                                   'Mask Path keys to check the result.')
        if backend == 'effectcraft' and row['id'] == 'contentFill.generate':
            entry['input_note'] = ('Target the footage layer with a transparent hole. In a headless session pass '
                                   'an explicit outputDir and wait=true. Keep the generated PNG sequence with '
                                   'the saved project and inspect the filled area after reopening.')
        if backend == 'effectcraft' and row['id'] in ('file.importLottie', 'file.exportLottie'):
            entry['input_note'] = ('Use a local .json or .lottie path. Import returns the composition ID. '
                                   'For export provide the composition ID and a new path. Check warnings and '
                                   'render representative frames after reimporting the exported animation.')
        if backend == 'effectcraft' and row['id'] == 'file.createProxy':
            entry['input_note'] = ('To generate a composition proxy, pass comp, kind and output. For existing '
                                   'footage, use file.setProxy with its project item ID and a local proxy path.')
        if backend == 'effectcraft' and row['id'] == 'footage.info':
            entry['input_note'] = 'Open the footage with footage.open using its item ID, then call footage.info in the same session.'
        if backend == 'effectcraft' and row['id'] == 'file.relinkFootage':
            entry['input_note'] = ('Start with dryRun=true and wait=true on the replacement folder. Check candidates, '
                                   'run again with dryRun=false, then check footage.missing before saving a new project.')
        if backend == 'effectcraft' and row['id'] in ('camera.create', 'camera.createFromSolve', 'camera.exportBlender'):
            entry['input_note'] = ('Run track.camera on a footage layer with wait=true. Check camera.solveStatus '
                                   'for solved and solvedFrames, then use the returned layer and effect IDs. '
                                   'To add an ordinary camera without a solve, use layer.newCamera.')
        if backend == 'effectcraft' and row['id'] == 'camera.linkFocusToLayer':
            entry['input_note'] = ('In render-overlay or build, give a camera layer focus_target equal to the '
                                   'unique target layer name. Reopen the project and read evaluated from '
                                   'get_property at cameraOptions/focusDistance for each sample time.')
        if backend == 'effectcraft' and row['id'] == 'mask.interpolate':
            entry['input_note'] = ('Use add_keyframe on the Mask Path property to write the two endpoint shapes. '
                                   'Pass the layer and mask UIDs, both endpoint times in seconds, and keyframeRate. '
                                   'Use get_property to read the generated editable keys.')
        if backend == 'filmcraft' and row['id'] == 'essentialSound.savePreset':
            entry['input_note'] = ('Headless Essential Sound presets last for the current process. To reuse a saved '
                                   'source clip, open its project, then run copy_to_project in one batch. Fill the '
                                   'source and destination audio clip IDs, destination project, and new save path.')
            entry['copy_to_project'] = [
                {'tool': tool, 'arguments': {key: command, 'params': params}} for command, params in (
                    ('essentialSound.savePreset', {'clips': [], 'name': 'Copied mix settings'}),
                    ('file.open', {'path': None}),
                    ('essentialSound.applyPreset', {'clips': [], 'preset': 'Copied mix settings', 'type': None}),
                    ('file.saveAs', {'path': None}))]
            entry['copy_to_project'][2]['bindings'] = [{'from': [1, 'type'], 'to': ['params', 'type']}]
        if backend == 'filmcraft' and row['id'] == 'masks.track':
            entry['input_note'] = ('For a saved project revision, use timeline with an edit named masks.track. '
                                   'Provide clip, effect and mask from masks.list, and two inclusive sequence '
                                   'frame numbers startFrame and endFrame. Reversing them tracks backward.')
        if backend == 'filmcraft' and row['id'] in ('transcript.set', 'transcript.createCaptions'):
            entry['input_note'] = ('For offline transcribe --word-timestamps output, submit a timeline edit with '
                                   'id=transcript.importWords, item and report. Include the audio clip ID and '
                                   'captionTrack to create subtitles preserving model word spacing and sequence timing.')
        if backend == 'filmcraft' and row['id'] == 'transcript.generate':
            entry['input_note'] = ('Inspect transcript.models for native recognizer availability. Workbench transcribe '
                                   'with word_timestamps=true also supports import into FilmCraft with transcript.importWords.')
            entry['alternative_calls'] = {'inspect_models': {'tool': tool, 'arguments': {key: 'transcript.models', 'params': {}}}}
        if backend == 'filmcraft' and row['id'] == 'lumetri.applyPreset':
            entry['input_note'] = 'List preset names and folders, then pass an exact name and explicit video clip IDs.'
            entry['alternative_calls'] = {'list_presets': {'tool': tool, 'arguments': {key: 'lumetri.presets', 'params': {}}}}
        if backend == 'filmcraft' and row['id'] == 'lumetri.applyMatch':
            entry['input_note'] = ('referenceFrame is a sequence frame in another shot. Inspect clip ranges first. '
                                   'For a versioned edit use timeline with clip and referenceFrame.')
        if backend == 'effectcraft' and row['id'] == 'keys.selectLabelGroup':
            entry['input_note'] = ('Select a seed key first, then use scope=all to collect keys of its label. '
                                   'Read their layer, property and layer-local time in the same session before editing.')
            entry['alternative_calls'] = {
                'select_seed': {'tool': tool, 'arguments': {key: 'keys.select', 'params': {
                    'keys': [{'layer': None, 'prop': None, 'time': None}], 'selectProperties': True}}},
                'inspect_selection': {'tool': tool, 'arguments': {key: 'keys.info', 'params': {}}},
            }
        if backend == 'effectcraft' and row['id'] == 'keys.rpfCameraImport':
            entry['input_note'] = ('For a sampled camera position track, supply a local CSV with a time,x,y,z '
                                   'header and time in seconds. The result includes the camera layer ID and key count.')
            entry['alternative_calls'] = {'inspect_position': {'tool': 'get_property', 'arguments': {
                'layer': None, 'path': 'transform/position', 'time': 0}}}
        if backend == 'effectcraft' and row['id'] == 'keys.audioToKeyframes':
            entry['input_note'] = ('Read the returned layer ID with inspect_controller to find the channel names '
                                   'and slider paths. Use get_property on each slider to read its frame keys.')
            entry['alternative_calls'] = {'inspect_controller': {'tool': 'get_layer', 'arguments': {'layer': None}}}
        if backend == 'filmcraft' and row['id'] == 'timeline.setTargeting':
            entry['input_note'] = ('targeted selects tracks for edit commands; sourcePatch routes the picture '
                                   'or sound of incoming media. Read targeting[active_sequence] in the same '
                                   'session after editing. A missing entry indicates native defaults.')
            entry['alternative_calls'] = {
                'inspect_targeting': {'tool': tool, 'arguments': {key: 'state.inspect', 'params': {}}},
                'inspect_switches': {'tool': 'sequence_inspect', 'arguments': {}},
            }
        if backend == 'effectcraft' and row['id'] in ('essential.revert', 'essential.pushToComp'):
            entry['input_note'] = ('For a single override, use the numeric control ID from essential.instance. '
                                   'Workbench single-command calls also resolve a unique instance control name. '
                                   'Omit control only to apply to every override.')
        if backend == 'effectcraft' and row['id'] == 'paint.stroke':
            entry['input_note'] = ('For clone strokes, specify cloneSource (layer ID) and clonePosition ([x,y]). '
                                   'Use eraseMode=paintOnly to reveal the underlying footage, or '
                                   'layerSourceAndPaint to erase its alpha. Save the returned stroke ID for removeStroke.')
        if backend == 'effectcraft' and row['id'] == 'puppet.setPin':
            entry['input_note'] = ('Use the pin ID and kind from puppet.info. For an advanced pin use rotation/scale, '
                                   'for starch use amount/extent, and for overlap use numeric inFront (e.g. 75).')
        if backend == 'effectcraft' and row['id'] == 'puppet.follow':
            entry['input_note'] = 'Use pin IDs from puppet.info for leader and pins. Specify delay in seconds.'
        if backend == 'effectcraft' and row['id'] == 'puppet.recordPin':
            entry['input_note'] = 'Samples are [relativeTime, x, y] with a separate start time in seconds.'
        if backend == 'effectcraft' and row['id'] == 'effect.manage':
            entry['input_note'] = ('To inspect the installed effects without the manager window, list the '
                                   'plug-ins and helpers. Find effect parameters with effect.list.')
            entry['alternative_calls'] = {
                field: {'tool': tool, 'arguments': {key: command, 'params': {}}}
                for field, command in (('plugins', 'effect.plugins.list'), ('helpers', 'effect.helpers.list'))
            }
        if backend == 'effectcraft' and row['id'] in ('comp.flowchart', 'comp.miniFlowchart'):
            entry['input_note'] = ('Headless workbench calls return graph.nodes and graph.edges for source-layer '
                                   'references. The mini flowchart shows direct parents and sources of the active comp.')
        if backend == 'effectcraft' and row['id'] == 'comp.copyFrame':
            entry['input_note'] = 'To inspect the current composition frame inline, use the PNG call below.'
            entry['alternative_calls'] = {'inline_frame': {'tool': 'render_frame', 'arguments': {'transparent': True}}}
        if backend == 'effectcraft' and row['id'] == 'layer.unprecompose' and 'dryRun' in str(row.get('params', '')):
            entry['alternative_calls'] = {'inspect_unpack': {
                'tool': tool, 'arguments': {key: row['id'], 'params': {'dryRun': True}}}}
        if backend == 'filmcraft' and row['id'].startswith('graphics.align'):
            prefix, _, edge = row['id'].rpartition('.')
            target = {'graphics.alignFrame': 'frame', 'graphics.alignGroup': 'group',
                      'graphics.alignSelection': 'selection'}.get(prefix)
            if target and edge in ('left', 'hcenter', 'right', 'top', 'vcenter', 'bottom'):
                entry['input_note'] = ('For layers inside a single graphic clip fill in clip and the zero-based '
                                       'layer indices from graphics.list. This call specifies its own targets.')
                entry['alternative_calls'] = {'explicit_layers': {
                    'tool': tool, 'arguments': {key: 'graphics.align',
                        'params': {'clip': None, 'layers': [], 'align': edge, 'to': target}}}}
        if backend == 'filmcraft' and row['id'] == 'script.setTakeStyle':
            entry['value_hints'] = {field: list(FILMCRAFT_SCRIPT_COLORS) for field in ('color', 'lineColors[].color')}
        if backend == 'filmcraft' and row['id'] == 'media.linkMedia' and 'media.autoRelink' in str(row.get('params', '')):
            entry['input_note'] = ('For missing files, pass the new folder to auto_relink_folder and inspect remaining '
                                   'and needsReview. For items deliberately marked offline, inspect media.search '
                                   'candidates and use media.relink for the intended item.')
            entry['alternative_calls'] = {'auto_relink_folder': {
                'tool': tool, 'arguments': {key: 'media.autoRelink', 'params': {'folder': None}},
            }}
        parsed_ec = parse_semver(client.server_version or '')
        if (backend == 'effectcraft' and parsed_ec is not None and parsed_ec[:3] >= (0, 26, 0)
                and row['id'] == 'text.setSelection'
                and isinstance(row.get('schema'), dict)
                and set(row['schema'].get('properties') or {}) == {'layer', 'start', 'end'}):
            entry['input_note'] = ('Use start/end for anchor/caret positions. To select all on the active text '
                                   'layer use the select_all call.')
            entry['alternative_calls'] = {'select_all': {
                'tool': tool, 'arguments': {key: 'text.edit', 'params': {'select': 'all'}},
            }}
        if backend == 'effectcraft' and row['id'] == 'layer.style.options' and 'blendingOptions' in str(row.get('params', '')):
            entry['input_note'] = ('In headless sessions inspect the layer with flat=true, then use get_property or '
                                   'set_property on the returned layerStyles/ paths.')
            entry['alternative_calls'] = {'inspect_properties': {'tool': 'get_layer', 'arguments': {'flat': True}}}
        entries.append(entry)
    return entries


def _path_value(value, path):
    for part in path:
        if isinstance(value, dict) and isinstance(part, str) and part in value:
            value = value[part]
        elif isinstance(value, list) and type(part) is int and 0 <= part < len(value):
            value = value[part]
        else:
            raise ValueError(f'No value at {path!r}')
    return value


def _prepare_bindings(step, index):
    """Locate null placeholders before any native edit is sent."""
    args = step.get('arguments', {})
    bindings = step.get('bindings', [])
    if not isinstance(bindings, list):
        raise ValueError('bindings must be an array')
    if not bindings:
        return args, []
    args = deepcopy(args)
    prepared = []
    destinations = set()
    for binding in bindings:
        if not isinstance(binding, dict) or set(binding) != {'from', 'to'}:
            raise ValueError('A binding requires from and to paths')
        source, target = binding['from'], binding['to']
        for path in (source, target):
            if not isinstance(path, list) or not path or not all(
                    isinstance(p, str) or (type(p) is int and p >= 0) for p in path):
                raise ValueError('Binding paths must be nonempty arrays of names or nonnegative indices')
        if type(source[0]) is not int or not 1 <= source[0] < index:
            raise ValueError('from must begin with an earlier step number (starting at 1)')
        if _path_value(args, target) is not None or tuple(target) in destinations:
            raise ValueError(f'to must identify a distinct null argument at {target!r}')
        destinations.add(tuple(target))
        prepared.append((_path_value(args, target[:-1]), target[-1], source))
    return args, prepared


def execute(backend, calls=None, project=None, bridge_port=None, *, effect_filter=None, command_filter=None,
            offset=0, limit=None, data_dir=None):
    queries = [term for term in (effect_filter, command_filter) if term is not None]
    if queries and (len(queries) != 1 or calls is not None or not isinstance(queries[0], str) or not queries[0].strip()):
        raise ValueError('Specify one catalog filter with a search term or * and without calls')
    if type(offset) is not int or offset < 0 or (limit is not None and (type(limit) is not int or limit < 1)):
        raise ValueError('offset must be nonnegative and limit must be positive')
    if not queries and (offset or limit is not None):
        raise ValueError('Pagination requires a catalog filter')
    args = craft_mcp_args(backend, project, data_dir, bridge_port)
    engine = {'filmcraft': filmcraft_backend, 'effectcraft': effectcraft_backend}[backend]
    command = [engine.find_cli(), *args]
    mode = 'bridge' if bridge_port is not None else 'headless'
    with craft_rpc.CraftMcpClient(command) as client:
        if queries:
            field, discover = ('effects', discover_effects) if effect_filter is not None else ('commands', discover_commands)
            matches = discover(client, backend, queries[0].strip())
            end = len(matches) if limit is None else offset + limit
            return {'status': 'passed', 'backend': backend, 'mode': mode, 'cli': str(command[0]),
                    'version': client.server_version, 'total': len(matches), 'offset': offset,
                    'next_offset': end if end < len(matches) else None, field: matches[offset:end]}
        catalog = {tool['name']: tool for tool in client.list_tools()}
        search_tool = FILMCRAFT_SEARCH_BINS_TOOL['name']
        search_adapter = backend == 'filmcraft' and search_tool not in catalog and 'command_run' in catalog
        if search_adapter:
            catalog[search_tool] = {**FILMCRAFT_SEARCH_BINS_TOOL, craft_adaptation.METADATA: {'via': 'file.saveCopy'}}
        desktop = CRAFT_DESKTOP_TOOLS[backend]
        if calls is None:
            if bridge_port is not None:
                with craft_rpc.CraftMcpClient([command[0], 'mcp']) as headless:
                    desktop = desktop | (catalog.keys() - {t['name'] for t in headless.list_tools()})
            return {'status': 'passed', 'backend': backend, 'mode': mode, 'cli': str(command[0]),
                    'version': client.server_version, 'tools': [
                {**tool, 'requires_desktop': name in desktop} for name, tool in catalog.items()
            ]}
        if not isinstance(calls, list) or not calls:
            raise ValueError('calls must be a non-empty array of {tool, arguments}')
        prepared = []
        for index, step in enumerate(calls, 1):
            if (not isinstance(step, dict) or set(step) - {'tool', 'arguments', 'native', 'bindings'}
                    or not isinstance(step.get('native', False), bool)
                    or not isinstance(step.get('tool'), str) or not isinstance(step.get('arguments', {}), dict)):
                raise ValueError(f'Invalid tool call at step {index}: expected {{tool, arguments}}')
            name = step['tool']
            if name in desktop and bridge_port is None:
                raise ValueError(f'{backend} step {index}: {name} requires the open desktop bridge_port')
            if name not in catalog:
                raise ValueError(f'{backend} step {index}: unknown native tool {name}')
            if step.get('native') and craft_adaptation.METADATA in catalog[name]:
                raise ValueError(f'{backend} step {index}: {name} is an adapter alias, absent from the native catalog')
            try:
                prepared.append(_prepare_bindings(step, index))
            except ValueError as exc:
                raise ValueError(f'{backend} step {index} ({name}): {exc}') from exc

        results = []
        for index, step in enumerate(calls, 1):
            name = step['tool']
            try:
                args, bindings = prepared[index - 1]
                for container, key, source in bindings:
                    try:
                        value = _path_value(results[source[0] - 1], source[1:])
                    except ValueError as exc:
                        raise ValueError(f'Cannot bind result of step {source[0]}: {exc}') from exc
                    container[key] = deepcopy(value)
                invoke = client.call_native_tool if step.get('native') else client.call_tool
                if search_adapter and name == search_tool:
                    if args:
                        raise ValueError(f'{search_tool} takes no arguments')
                    with TemporaryDirectory(prefix='openedit-fc-search-bins-') as folder:
                        snapshot = Path(folder) / 'search-bins.fcproj'
                        client.call_tool('command_run', {'id': 'file.saveCopy', 'params': {'path': str(snapshot)}})
                        result = craft_adaptation.filmcraft_search_bins(snapshot)
                else:
                    result = invoke(name, args)
                if mode == 'headless' and not step.get('native'):
                    result = craft_adaptation.finish_headless(backend, name, args, result, client.call_tool)
            except (RuntimeError, OSError, ValueError) as exc:
                raise RuntimeError(f'{backend} step {index} ({name}): {exc}') from exc
            if craft_adaptation.reports_failure(craft_adaptation.result_status_field(backend, name, args), result):
                raise RuntimeError(f'{backend} step {index} ({name}): {result}')
            results.append(result)
        return {'status': 'passed', 'backend': backend, 'mode': mode, 'results': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', choices=('filmcraft', 'effectcraft'), required=True)
    parser.add_argument('--calls', help='JSON steps or path to an array. Optional bindings copy earlier results into '
                        'null argument slots. Omit to discover tool schemas.')
    parser.add_argument('--project')
    parser.add_argument('--data-dir', help='Use this FilmCraft headless profile for presets and preferences')
    parser.add_argument('--bridge-port', type=int, help='Use the open desktop project at this local control port')
    parser.add_argument('--effect-filter', help='Find native effect definitions and their entrypoints by ID, name or category; * lists every effect')
    parser.add_argument('--command-filter', help='Find native commands and templates; * lists every command')
    parser.add_argument('--offset', '--effect-offset', type=int, default=0)
    parser.add_argument('--limit', '--effect-limit', type=int, help='Entries per page; defaults to 24 inline or all in an output file')
    parser.add_argument('--out', help='Write the full response to a new JSON file')
    args = parser.parse_args()
    try:
        calls = None
        if args.calls is not None:
            calls = (json.loads(args.calls, parse_constant=core.reject_constant) if args.calls.lstrip().startswith('[')
                     else core.read_json(Path(args.calls)))
            if not isinstance(calls, list):
                raise ValueError('calls must be an array')
        path = Path(args.out).resolve() if args.out else None
        if path and (path.exists() or not path.parent.is_dir()):
            raise ValueError(f'Output must be a new file in an existing directory: {path}')
        limit = args.limit
        if (args.effect_filter is not None or args.command_filter is not None) and path is None and limit is None:
            limit = 24
        report = execute(args.backend, calls, args.project, args.bridge_port, effect_filter=args.effect_filter,
                         command_filter=args.command_filter, offset=args.offset, limit=limit, data_dir=args.data_dir)
        if path:
            with TemporaryDirectory(dir=path.parent) as temp:
                staged = Path(temp) / 'response.json'
                with staged.open('w', encoding='utf-8') as stream:
                    json.dump(report, stream, ensure_ascii=False)
                publish(staged, path)
            report = {'status': 'passed', 'backend': args.backend, 'mode': report['mode'], 'out': str(path)}
        core.emit(report)
        return 0
    except (ValueError, RuntimeError, OSError) as exc:
        core.emit({'status': 'failed', 'error': str(exc)})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
