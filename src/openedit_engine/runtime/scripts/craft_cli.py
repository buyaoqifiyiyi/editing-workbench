"""Run native FilmCraft and EffectCraft workflows headlessly."""

import argparse
from contextlib import nullcontext
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

import file_hash
from openedit_engine.software_detection import find_craft_cli
import runtime_core as core


# A listed option consumes a value unless it is in the flag set. Positionals have
# their own arity because both upstream CLIs accept options in any order.
ACTIONS = {
    'filmcraft': {
        'probe': ('MEDIA [--image-sequence]', '', '--image-sequence'),
        'bench-decode': ('MEDIA [--frames N]', '--frames', ''),
        'render': ('--out PNG [--seconds S] [--scale K] [--allow-offline]',
                   '--out --seconds --scale', '--allow-offline'),
        'export': (
            '--list-presets [QUERY] | OUT [--preset NAME] [--format FORMAT] '
            '[--range entire|inOut|workArea | --start S --end S] '
            '[--settings JSON] [--scale K] [--quality N] [--no-audio] [--gpu-rendering auto|off] '
            '[--queue] [--allow-offline] [--bundle]',
            '--preset --format --range --start --end --scale --quality --gpu-rendering --settings',
            '--list-presets --no-audio --queue --allow-offline --bundle',
        ),
    },
    'effectcraft': {
        'replay': ('JOURNAL.jsonl [--keep-going] (headless project and edit journal)', '', '--keep-going'),
        'render-frame': (
            '--out PNG [--comp C | --template FILE.ectemplate [--values FILE.json]] '
            '[--time S | --frame N] [--max-side PX | --scale K] [--transparent] [--gpu]',
            '--out --comp --template --values --time --frame --max-side --scale', '--transparent --gpu',
        ),
        'render': (
            '--out FILE [--format FORMAT] [--channels rgb|rgba] [--audio auto|on|off] '
            '[--comp C | --template FILE.ectemplate [--values FILE.json]] '
            '[--start S and/or --end S | --work-area] [--fps N] [--resolution full|half|third|quarter|K] '
            '[--quality best|draft] [--prores PROFILE] [--bitrate KBPS] [--progress] '
            '[--profile P] [--level L] [--rate-control M] [--video-quality N] [--keyint N] '
            '[--webm-codec C] [--audio-bitrate N] [--opus-app A] [--jpeg-quality N] '
            '[--exr-compression C] [--exr-depth D] [--allow-missing] [--allow-missing-effects] [--gpu] '
            '| --queue --out NEW_DIR [--progress] [--gpu]',
            '--out --comp --template --values --start --end --fps --resolution --scale --quality '
            '--format --prores --channels --audio --bitrate --profile --level --rate-control '
            '--video-quality --keyint --webm-codec --audio-bitrate --opus-app --jpeg-quality '
            '--exr-compression --exr-depth', '--work-area --progress --queue --gpu --allow-missing --allow-missing-effects',
        ),
        'bench': (
            '[--comp C] [--time S] [--n N] ([--scale K] [--play N] | --gpu [--adv3d]) '
            '| --ops [--small] [--layers N] [--comps N] [--footage N] '
            '| --roto [--frames N] [--fixes] [--sam2 FILE] [--mobilesam FILE] [--clip DIR --truth DIR]',
            '--comp --time --scale --n --play --layers --comps --footage --frames --sam2 --mobilesam --clip --truth',
            '--gpu --adv3d --ops --small --roto --fixes',
        ),
    },
}
FC_SEQUENCES = {'.png': 'png', '.tif': 'tiff', '.tiff': 'tiff', '.bmp': 'bmp', '.jpg': 'jpg',
                '.jpeg': 'jpg', '.tga': 'tga', '.dpx': 'dpx', '.exr': 'exr'}
FC_FORMATS = {
    '.mp4': ('h264', 'hevc', 'av1'), '.m4v': ('h264', 'hevc', 'av1'),
    '.mov': ('prores', 'dnxhr', 'apv', 'mjpeg', 'h264', 'hevc'), '.mxf': ('mxf-op1a', 'mxf-opatom'),
    '.gif': ('gif',), '.wav': ('wav',), '.aif': ('aiff',), '.aiff': ('aiff',),
    '.aac': ('aac',), '.m4a': ('aac',), '.mp3': ('mp3',), '.flac': ('flac',),
    **{ext: (fmt,) for ext, fmt in FC_SEQUENCES.items()},
}
EC_SEQUENCES = {'.png': 'png', '.jpg': 'jpeg', '.jpeg': 'jpeg', '.tif': 'tiff',
                '.tiff': 'tiff', '.exr': 'exr', '.tga': 'tga'}
EC_FORMATS = {
    '.mp4': ('h264', 'hevc', 'av1'), '.mov': ('prores', 'uncompressed'), '.webm': ('webm',),
    '.gif': ('gif',), '.wav': ('wav',), '.aif': ('aiff',), '.aiff': ('aiff',), '.aifc': ('aiff',),
    **{ext: (fmt,) for ext, fmt in EC_SEQUENCES.items()},
}
EC_EXTENSIONS = {'jpeg': '.jpg', 'tiff': '.tif', 'aiff': '.aif'}
FC_ALIASES = {
    'h264': 'mp4 avc m4v', 'hevc': 'h265 hvc1 hev1 x265', 'av1': 'av01',
    'prores': 'mov appleprores', 'dnxhr': 'dnxhd dnx avid aviddnxhr aviddnxhd vc3',
    'apv': 'apv1', 'mjpeg': 'motionjpeg jpeg', 'mxf-op1a': 'mxf op1a', 'mxf-opatom': 'opatom mxfatom avidmxf',
    'png': 'pngsequence', 'tiff': 'tif tiffsequence', 'bmp': 'bmpsequence',
    'jpg': 'jpgsequence jpegsequence', 'tga': 'targa tgasequence targasequence',
    'dpx': 'dpxsequence', 'exr': 'openexr exrsequence openexrsequence', 'gif': 'animatedgif',
    'wav': 'waveform waveformaudio', 'aiff': 'aif aifc', 'aac': 'aacaudio m4a adts',
    'mp3': 'mp3audio mpeg3 mpeglayer3', 'flac': 'fla',
}
EC_ALIASES = {
    'h264': 'mp4 avc', 'hevc': 'h265 hevch265 hvc1 x265', 'av1': 'av01 mp4av1',
    'prores': 'mov quicktime quicktimeprores', 'uncompressed': 'quicktimeuncompressed rawvideo',
    'png': 'pngsequence', 'jpeg': 'jpg jpegsequence', 'tiff': 'tif tiffsequence',
    'exr': 'openexr openexrsequence', 'tga': 'targa targasequence', 'gif': 'animatedgif',
    'webm': 'vp9 webmvp9opus', 'wav': 'wave', 'aiff': 'aif aifc',
}
EC_MOV_OPTIONS = {'--format': 'prores', '--prores': '4444', '--channels': 'rgba', '--audio': 'off'}
EC_PATH_VARIABLES = ('compName', 'projectName', 'fileExtension', 'width', 'height', 'frameRate',
                     'startFrame', 'endFrame', 'outputModuleName')
# Checked against the 0.26.0 command catalog. New commands require checking
# their file, helper and desktop behavior before admitting them to an assertion.
REPLAY_EDITS = frozenset(
    ('file.newProject file.openDemoProject file.open file.import file.importPlaceholder file.importSolid '
     'file.projectSettings file.cycleBitDepth '
     'comp.new comp.settings comp.open comp.workArea comp.setPosterTime comp.addMarker comp.deleteAllMarkers '
     'layer.newText layer.newSolid layer.newNull layer.newShape layer.newAdjustment layer.newLight layer.newCamera '
     'layer.addItem layer.replaceSource layer.select layer.settings layer.rename layer.setComment layer.setSwitch '
     'layer.setBlendMode layer.setTrackMatte layer.setParent layer.timing layer.arrange layer.precompose '
     'layer.addMask layer.setMask layer.setText layer.transform layer.setTransform layer.addTextAnimator '
     'layer.addTextAnimatorProperty layer.addTextSelector layer.timeStretch layer.timeReverse layer.enableTimeRemap '
     'layer.freezeFrame layer.addMarker layer.deleteAllMarkers layer.mask.remove layer.mask.invert '
     'layer.style.add layer.style.remove layer.style.toggle layer.style.dropShadow shape.fillStroke shape.newPath '
     'mask.new mask.addVertex mask.setVertex mask.setClosed mask.remove '
     'prop.set prop.toggleAnimation prop.addKey prop.toggleKey prop.setExpression prop.reset '
     'prop.separateDimensions prop.convertExpressionToKeyframes '
     'effect.apply effect.remove effect.toggle effect.reorder effect.duplicate effect.reset '
     'project.select project.rename project.move project.newFolder project.setLabel project.setComment project.duplicate '
     'project.delete edit.undo edit.redo edit.duplicate edit.splitLayer edit.history.goto '
     'renderQueue.add renderQueue.remove renderQueue.setRender renderQueue.setRenderSettings '
     'renderQueue.setOutputModule renderQueue.setOutput renderQueue.move renderQueue.duplicate render.addOutputModule '
     'time.set time.step time.nextFrame time.previousFrame time.start time.end time.go').split()
)
REPLAY_QUERIES = frozenset(
    ('comp.info comp.flowchart comp.miniFlowchart layer.tree prop.get project.summary project.usage project.usedIn '
     'item.metadata footage.info footage.missing effect.list effect.warning expr.errors edit.history.list '
     'layer.style.list mask.featherPoint.list renderQueue.list renderQueue.formats renderQueue.templates').split()
)


def _token(value):
    if not isinstance(value, str) or not value.strip() or any(c in value for c in '\0\r\n'):
        raise ValueError('Each argument must be a nonempty string without NUL or line breaks')
    return value


def _parse(args, valued, flags):
    if not isinstance(args, list):
        raise ValueError('args must be a JSON array of strings')
    options, positional = {}, []
    tokens = iter(map(_token, args))
    for token in tokens:
        if not token.startswith('-'):
            positional.append(token)
            continue
        key, sep, inline = token.partition('=')
        if key in options:
            raise ValueError(f'Duplicate option: {key}')
        if key in valued:
            value = _token(inline if sep else next(tokens, None))
            if value.strip().startswith('-'):
                raise ValueError(f'{key} needs a value, not another option')
            options[key] = value
        elif key in flags and not sep:
            options[key] = None
        else:
            raise ValueError(f'Option is outside the action whitelist: {key}')
    return positional, options


def _input(value, label, suffix=None):
    path = Path(core.local_media_path(_token(value), Path.cwd(), label))
    if suffix and path.suffix.lower() != suffix:
        raise ValueError(f'{label} must use {suffix}')
    return str(path)


def _new_path(path, kind):
    path = path.parent.resolve(strict=True) / path.name
    if path.exists() or path.is_symlink() or not path.parent.is_dir():
        raise ValueError(f'Output must be a new {kind} in an existing directory: {path}')
    if os.name == 'nt' and (any(c in path.name for c in ':*?"<>|') or path.is_reserved()
                            or path.name.endswith((' ', '.'))):
        raise ValueError(f'Output must be a regular {kind} path')
    return path


def _output(value, suffixes, *, ec_movie=False, bundle=False):
    if not value or '://' in value:
        raise ValueError('An explicit local output file is required')
    path = Path(value).absolute()
    if path.suffix.lower() not in suffixes:
        raise ValueError(f'Output extension must be one of: {", ".join(sorted(suffixes))}')
    path = (_new_path(path.parent, 'directory') / path.name if bundle else _new_path(path, 'file'))
    if bundle and os.name == 'nt' and (path.is_reserved() or any(c in path.name for c in ':*?"<>|')):
        raise ValueError('Output must be a regular file name')
    if ec_movie and any(f'[{key}]' in str(path) for key in EC_PATH_VARIABLES):
        raise ValueError('EffectCraft output directory contains a native output substitution token')
    return path


def _number(value, key, *, minimum=0, maximum=None, integer=False):
    try:
        number = int(value) if integer else float(value)
        if integer and (not value.isascii() or not value.lstrip('+').isdigit()):
            raise ValueError
        if (not math.isfinite(number) or number < minimum
                or (maximum is not None and number > maximum) or '_' in value):
            raise ValueError
    except (ValueError, OverflowError) as exc:
        raise ValueError(f'Invalid numeric value for {key}: {value}') from exc
    return number


def _format(value, aliases):
    normalized = re.sub(r'[ ._()+-]', '', value.strip().lower())
    for name, synonyms in aliases.items():
        if normalized == name.replace('-', '') or normalized in synonyms.split():
            return name
    raise ValueError(f'Unknown native format: {value}')


def _filmcraft_export_output(value, options):
    suffix = Path(value).suffix.lower()
    if suffix not in FC_FORMATS:
        return _output(value, FC_FORMATS)
    settings = {}
    if '--settings' in options:
        settings = json.loads(options['--settings'])
        if not isinstance(settings, dict):
            raise ValueError('--settings must be a FilmCraft ExportSettings JSON object')
        ignored = settings.keys() & {'path', 'range', 'partOfBatch'}
        if ignored:
            raise ValueError(f'Use the output/range arguments instead of these settings: {", ".join(sorted(ignored))}')
        if 'format' in settings:
            options.setdefault('--format', _token(settings.pop('format')))
        image_overlay = settings.get('effects', {}).get('imageOverlay') if isinstance(settings.get('effects'), dict) else None
        if isinstance(image_overlay, dict) and image_overlay.get('path'):
            image_overlay['path'] = _input(image_overlay['path'], 'FilmCraft export image overlay')
    if '--format' in options:
        options['--format'] = _format(options['--format'], FC_ALIASES)
        if options['--format'] not in FC_FORMATS[suffix]:
            raise ValueError(f'Unsupported --format for {suffix}: {options["--format"]}')
    elif '--preset' not in options:
        options['--format'] = FC_FORMATS[suffix][0]
    if options.get('--format') in {'h264', 'hevc'}:
        mux = 'mov' if suffix == '.mov' else 'mp4'
        if settings.get('multiplexer', mux) != mux:
            raise ValueError(f'FilmCraft {suffix} requires multiplexer {mux}')
        if suffix == '.mov':
            settings['multiplexer'] = mux
    if settings or '--settings' in options:
        options['--settings'] = json.dumps(settings, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    for key, choices in (('--range', {'entire', 'inOut', 'workArea'}), ('--gpu-rendering', {'auto', 'off'})):
        if key in options and options[key] not in choices:
            raise ValueError(f'Unsupported {key}: {options[key]}')
    if (suffix in FC_SEQUENCES or options.get('--format') == 'mxf-opatom'
            or settings.get('captionSidecar') not in (None, '', 'none')):
        options.setdefault('--bundle', None)
    return _output(value, FC_FORMATS, bundle='--bundle' in options)


def _effectcraft_render_output(options):
    value = options.pop('--out', None)
    suffix = Path(value or '').suffix.lower()
    sequence = suffix in EC_SEQUENCES
    output = _output(value, EC_FORMATS, ec_movie=True, bundle=sequence)
    if sequence and '#' in str(output.parent.parent):
        raise ValueError('EffectCraft sequence staging directory cannot contain #')
    choices = EC_FORMATS[output.suffix.lower()]
    fmt = options['--format'] = _format(options['--format'], EC_ALIASES) if '--format' in options else choices[0]
    channels = options.setdefault('--channels', 'rgb')
    if fmt not in choices or channels not in {'rgb', 'rgba'}:
        raise ValueError('EffectCraft format must match the output extension and channels must be rgb or rgba')
    audio = options.get('--audio', 'auto')
    if audio not in {'auto', 'on', 'off'}:
        raise ValueError('--audio must be auto, on or off')
    if channels == 'rgba' and not sequence:
        if any(options.get(key, value) != value for key, value in EC_MOV_OPTIONS.items()):
            raise ValueError('EffectCraft RGBA render requires ProRes 4444 RGBA in MOV with audio off')
        options.update(EC_MOV_OPTIONS)
    elif (fmt == 'gif' and audio == 'on') or (fmt in {'wav', 'aiff'} and audio == 'off'):
        raise ValueError(f'--audio {audio} is incompatible with {fmt}')
    if sequence and (audio == 'on' or (fmt == 'jpeg' and channels == 'rgba')):
        raise ValueError(f'Unsupported audio or alpha for {fmt} sequence')
    _effectcraft_encoding(options, fmt)
    if '--quality' in options and options['--quality'] not in {'best', 'draft'}:
        raise ValueError('--quality must be best or draft')
    if '--scale' in options:
        if '--resolution' in options:
            raise ValueError('Use either --scale or --resolution')
        options['--resolution'] = options.pop('--scale')
    resolution = options.get('--resolution', 'full')
    if resolution not in {'full', 'half', 'third', 'quarter'}:
        fraction = _number(resolution, '--resolution', maximum=1)
        if fraction == 0:
            raise ValueError('--resolution must be positive')
        options['--resolution'] = str(fraction)
    return output


def _effectcraft_encoding(options, fmt):
    codec_options = fmt in {'hevc', 'av1'} or (fmt == 'webm' and options.get('--webm-codec') == 'av1')
    families = [
        (fmt == 'prores', '--prores'), (fmt in {'h264', 'hevc', 'av1', 'webm'}, '--bitrate'),
        (codec_options, '--profile --level --rate-control'), (codec_options or fmt == 'webm', '--video-quality'),
        (fmt in {'h264', 'hevc', 'av1', 'webm'}, '--keyint'), (fmt == 'webm', '--webm-codec'),
        (fmt == 'webm' and options.get('--audio') != 'off', '--audio-bitrate --opus-app'),
        (fmt == 'jpeg', '--jpeg-quality'), (fmt == 'exr', '--exr-compression --exr-depth'),
    ]
    for enabled, keys in families:
        if not enabled and (invalid := options.keys() & set(keys.split())):
            raise ValueError(f'Options incompatible with {fmt}: {", ".join(sorted(invalid))}')
    for key, choices in {
        '--prores': 'proxy lt standard hq 4444 4444xq', '--profile': 'main main10',
        '--rate-control': 'bitrate quality', '--webm-codec': 'vp9 av1', '--opus-app': 'audio voice',
        '--exr-depth': 'half float', '--exr-compression': 'none rle zips zip piz pxr24 b44 b44a dwaa dwab',
    }.items():
        if key in options and options[key] not in choices.split():
            raise ValueError(f'{key} must be one of: {choices}')
    if (level := options.get('--level', 'auto')) != 'auto':
        numeric = _number(level.removeprefix('l'), '--level', minimum=1, maximum=73)
        if (numeric if numeric >= 10 else numeric * 10) > 73:
            raise ValueError('Invalid --level')
    for key, limits in {'--bitrate': (50, 500000), '--video-quality': (1, 100), '--jpeg-quality': (1, 100),
                        '--keyint': (0, 100000), '--audio-bitrate': (6, 510)}.items():
        if key in options:
            options[key] = str(_number(options[key], key, minimum=limits[0], maximum=limits[1], integer=True))
    if '--quality' in options and options.keys() & {'--video-quality', '--jpeg-quality'}:
        raise ValueError('Native render uses one quality field; use a queue output module to set both qualities')
    if codec_options and options.get('--video-quality') and options.get('--rate-control', 'quality') != 'quality':
        raise ValueError('--video-quality requires quality rate control')


def _bench_options(options, project):
    modes = options.keys() & {'--ops', '--roto', '--gpu'}
    if len(modes) > 1:
        raise ValueError('--ops, --roto and --gpu are mutually exclusive benchmark modes')
    mode = next(iter(modes), 'cpu')
    allowed = {
        'cpu': {'--comp', '--time', '--scale', '--n', '--play'},
        '--gpu': {'--gpu', '--adv3d', '--comp', '--time', '--n'},
        '--ops': {'--ops', '--small', '--layers', '--comps', '--footage'},
        '--roto': {'--roto', '--frames', '--fixes', '--sam2', '--mobilesam', '--clip', '--truth'},
    }
    if invalid := options.keys() - allowed[mode]:
        raise ValueError(f'Options incompatible with bench {mode}: {", ".join(sorted(invalid))}')
    if mode == 'cpu' and project is None:
        raise ValueError('EffectCraft CPU bench requires a project')
    if mode in {'--ops', '--roto'} and project is not None:
        raise ValueError(f'EffectCraft bench {mode} does not accept a project')
    if mode == '--roto':
        if ('--clip' in options) != ('--truth' in options):
            raise ValueError('--clip and --truth must be supplied together')
        for key in options.keys() & {'--clip', '--truth'}:
            value = options[key]
            path = Path(value).resolve()
            if '://' in value or not path.is_dir():
                raise ValueError(f'{key} must be an existing local directory')
            options[key] = str(path)
        for key in options.keys() & {'--sam2', '--mobilesam'}:
            options[key] = _input(options[key], key)


def _selection(backend, action, args, project):
    try:
        _, valued, flags = ACTIONS[backend][action]
    except KeyError as exc:
        raise ValueError(f'Unsupported headless action: {backend}/{action}') from exc
    pos, options = _parse(args, valued.split(), flags.split())
    output = None
    single = {'--frames', '--frame', '--max-side', '--n', '--play', '--bitrate', '--layers', '--comps', '--footage'}
    positive = (single - {'--frame', '--footage'}) | {'--scale', '--fps'}
    limits = {'--frames': 240 if backend == 'effectcraft' else 2**63 - 1, '--max-side': 2**32 - 1,
              '--scale': 1, '--quality': 100, '--n': 10000, '--play': 10000, '--layers': 10000,
              '--comps': 1000, '--footage': 1000}
    numbers = {}
    numeric = single | {'--start', '--end', '--time', '--seconds', '--scale', '--fps'}
    if backend == 'filmcraft':
        numeric.add('--quality')
    for key in numeric & options.keys():
        # Upstream ops measures a property edit on Main's 11th layer.
        minimum = 11 if key == '--layers' else int(key in positive & single)
        numbers[key] = _number(options[key], key, minimum=minimum,
                               maximum=limits.get(key), integer=key in single or key == '--quality')
        if key in positive and numbers[key] == 0:
            raise ValueError(f'{key} must be positive')
        # Send canonical numbers so upstream cannot interpret a Python-specific spelling as a default.
        options[key] = str(numbers[key])
    if {'--start', '--end'} & options.keys():
        if backend == 'filmcraft' and not {'--start', '--end'} <= options.keys():
            raise ValueError('FilmCraft custom export range requires both --start and --end')
        if '--end' in numbers and numbers['--end'] <= numbers.get('--start', 0):
            raise ValueError('--end must be greater than --start (default 0)')
        if {'--range', '--work-area'} & options.keys():
            raise ValueError('Custom bounds cannot be combined with --range or --work-area')

    if backend == 'filmcraft':
        if action in ('probe', 'bench-decode'):
            if len(pos) != 1 or project is not None:
                raise ValueError(f'{action} takes exactly one media file and no project')
            pos[0] = _input(pos[0], 'FilmCraft media')
        elif '--list-presets' in options:
            if len(pos) > 1 or len(options) != 1 or project is not None:
                raise ValueError('--list-presets takes at most one query and no export options or project')
        elif action == 'render':
            if pos or project is None:
                raise ValueError('FilmCraft render requires a project and --out PNG')
            output = _output(options.pop('--out', None), {'.png'})
        else:
            if len(pos) != 1 or project is None:
                raise ValueError('FilmCraft export requires a project and one output path')
            output = _filmcraft_export_output(pos.pop(), options)
    elif action == 'replay':
        if len(pos) != 1 or project is not None:
            raise ValueError('replay requires one journal and no project')
        pos[0] = _input(pos[0], 'EffectCraft journal', '.jsonl')
    elif action == 'bench':
        if pos:
            raise ValueError('bench does not accept positional arguments')
        _bench_options(options, project)
    elif '--queue' in options:
        if pos or project is None or options.keys() - {'--queue', '--out', '--progress', '--gpu'} or '--out' not in options:
            raise ValueError('EffectCraft queue requires a project and --out NEW_DIR, with optional --progress or --gpu')
        value = options.pop('--out')
        if '://' in value:
            raise ValueError('EffectCraft queue requires a local output directory')
        output = _new_path(Path(value).absolute(), 'directory')
        if any(f'[{key}]' in str(output.parent) for key in EC_PATH_VARIABLES) or '#' in str(output.parent):
            raise ValueError('EffectCraft queue staging parent contains a native output substitution token or #')
    else:
        if pos:
            raise ValueError(f'{action} does not accept positional arguments')
        if '--template' in options:
            if project is not None or '--comp' in options:
                raise ValueError('--template cannot be combined with project or --comp')
            options['--template'] = _input(options['--template'], 'EffectCraft template', '.ectemplate')
        elif project is None:
            raise ValueError(f'EffectCraft {action} requires project or --template')
        if '--values' in options:
            if '--template' not in options:
                raise ValueError('--values requires --template')
            options['--values'] = _input(options['--values'], 'EffectCraft values', '.json')
        if action == 'render-frame':
            if {'--time', '--frame'} <= options.keys() or {'--scale', '--max-side'} <= options.keys():
                raise ValueError('Use one time selector and one size selector for render-frame')
            output = _output(options.pop('--out', None), {'.png'})
        elif action == 'render':
            output = _effectcraft_render_output(options)

    project = _input(project, f'{backend} project', '.fcproj' if backend == 'filmcraft' else '.ecproj') if project is not None else None
    return pos, options, project, output


def _stage_journal(source, staged):
    # Match the native size limits and validate both command dispatch sites.
    maximum = 64 * 1024 * 1024
    directory = Path(source).parent

    def local(value, label, suffix=None):
        if '://' in _token(value):
            raise ValueError(f'{label} requires a local file')
        return _input(str(directory / value), label, suffix)

    with Path(source).open('rb') as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError('EffectCraft replay journal exceeds 64 MiB')
    lines = []
    started = False
    steps = 0
    for index, text in enumerate(data.decode('utf-8-sig').split('\n'), 1):
        if index > 100_000 and text:
            raise ValueError('EffectCraft replay journal exceeds 100000 lines')
        text = text.strip()
        if not text or text.startswith(('#', '//')):
            lines.append('')
            continue
        try:
            row = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f'Invalid JSON on EffectCraft journal line {index}: {exc.msg}') from exc
        try:
            if not isinstance(row, dict):
                raise ValueError('expected a JSON object')
            if 'start' in row and not started and not steps:
                if row.keys() - {'start', 'allow_errors', 'app', 'version', 'os', 'exported', 'crash', 'dropped', 'note'}:
                    raise ValueError('unknown start fields')
                if not isinstance(row.get('allow_errors', False), bool):
                    raise ValueError('allow_errors must be a boolean')
                start = row['start']
                if isinstance(start, dict) and start.keys() == {'project'}:
                    start['project'] = local(start['project'], 'EffectCraft start project', '.ecproj')
                elif start not in ('new', 'demo'):
                    raise ValueError('invalid start state')
                started = True
            elif 'command' in row and row.keys() <= {'command', 'params', 'expect_error'}:
                command = row['command']
                params = row.get('params') or {}
                expected = row.get('expect_error')
                if (not isinstance(command, str) or (command not in REPLAY_EDITS and command not in REPLAY_QUERIES)
                        or not isinstance(params, dict) or row.get('params') not in (None, params)
                        or (expected is not None and not isinstance(expected, (bool, str)))):
                    raise ValueError('command or parameters are outside the headless replay whitelist')
                if command == 'file.open':
                    params['path'] = local(params.get('path'), 'EffectCraft replay project', '.ecproj')
                elif command == 'file.import':
                    paths = params.get('paths')
                    if not isinstance(paths, list) or not paths:
                        raise ValueError('file.import requires a nonempty paths array')
                    params['paths'] = [local(path, 'EffectCraft replay media') for path in paths]
                if params:
                    row['params'] = params
                steps += 1
            elif row.keys() == {'expect'} and isinstance(check := row['expect'], dict):
                if (check.keys() - {'query', 'params', 'pointer', 'equals'}
                        or not isinstance(check.get('query'), str) or check['query'] not in REPLAY_QUERIES
                        or not isinstance(check.get('params', {}), (type(None), dict))
                        or not isinstance(check.get('pointer', ''), str)):
                    raise ValueError('assertion is outside the headless replay query whitelist')
                steps += 1
            elif row == {'expect_no_error': True}:
                steps += 1
            elif row.keys() != {'comment'}:
                raise ValueError('invalid or repeated journal step')
            lines.append(json.dumps(row, ensure_ascii=False, allow_nan=False))
        except (ValueError, OSError) as exc:
            raise ValueError(f'EffectCraft replay journal line {index}: {exc}') from exc
    if not steps:
        raise ValueError('EffectCraft replay journal line 1: no commands or assertions')
    snapshot = '\n'.join(lines).encode('utf-8')
    if len(snapshot) > maximum:
        raise ValueError('Resolved EffectCraft replay journal exceeds 64 MiB')
    staged.write_bytes(snapshot)


def _native(command, timeout, *, env=None):
    return subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, encoding='utf-8', errors='replace',
        timeout=timeout, env=env, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )


def _repoint(value, staged, output):
    if isinstance(value, list):
        return [_repoint(item, staged, output) for item in value]
    if isinstance(value, dict):
        return {key: _repoint(item, staged, output) for key, item in value.items()}
    if isinstance(value, str) and os.path.normcase(value) == os.path.normcase(str(staged)):
        return str(output)
    return value


def _repoint_tree(value, staged, output):
    if isinstance(value, dict):
        return {key: _repoint_tree(item, staged, output) for key, item in value.items()}
    if isinstance(value, list):
        return [_repoint_tree(item, staged, output) for item in value]
    if isinstance(value, str) and Path(value).is_absolute():
        try:
            return str(output / Path(value).relative_to(staged))
        except ValueError:
            pass
    return value


def _artifact_probe(path):
    if path.suffix.lower() in core.MEDIA_EXT:
        return core.probe(path)
    data = core.run([core.tool('ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(path)])
    stream, = json.loads(data.stdout)['streams']
    pix = stream.get('pix_fmt', '')
    still = stream['codec_type'] == 'video'
    return {'path': str(path), 'kind': 'image' if still else 'audio',
            'width': stream.get('width', 0), 'height': stream.get('height', 0),
            'has_video': still, 'has_audio': not still, 'pix_fmt': pix or None,
            'has_alpha': bool(re.match(r'(yuva|gbrap|rgba|bgra|argb|abgr|ya)', pix)),
            'video_codec': stream['codec_name'] if still else None,
            'audio_codec': None if still else stream['codec_name'],
            'sample_rate': int(stream['sample_rate']) if not still else None, 'channels': stream.get('channels')}


_IMAGE_CODECS = {'png': 'png', 'tiff': 'tiff', 'bmp': 'bmp', 'jpg': 'mjpeg', 'jpeg': 'mjpeg',
                 'exr': 'exr', 'tga': 'targa', 'dpx': 'dpx'}
_VIDEO_CODECS = {'h264': 'h264', 'hevc': 'hevc', 'av1': 'av1', 'prores': 'prores', 'dnxhr': 'dnxhd',
                 'apv': 'apv', 'mjpeg': 'mjpeg', 'webm': 'vp9', 'gif': 'gif', 'uncompressed': 'rawvideo'}


def _file_receipt(path, delivery, *, fmt=None, audio=None, alpha=False, overlay=False, webm_codec=None):
    if not path.is_file() or path.is_symlink() or path.stat().st_size == 0:
        raise RuntimeError(f'Native CLI did not produce the expected file: {delivery}')
    info = _artifact_probe(path)
    if overlay and (info.get('video_codec'), info.get('pix_fmt'), info.get('has_alpha'), info.get('has_audio')) != (
            'prores', 'yuva444p12le', True, False):
        raise RuntimeError('EffectCraft output failed the ProRes 4444 RGBA media check')
    if alpha and not info['has_alpha']:
        raise RuntimeError('Rendered output lost alpha')
    expected = webm_codec if fmt == 'webm' and webm_codec else _VIDEO_CODECS.get(fmt, _IMAGE_CODECS.get(fmt))
    if expected and info['video_codec'] != expected:
        raise RuntimeError(f'{delivery} has codec {info["video_codec"]}, expected {expected}')
    if fmt in {'wav', 'aiff', 'aac', 'mp3', 'flac'} and (not info['has_audio'] or info['has_video']):
        raise RuntimeError(f'{delivery} must contain audio only')
    if audio in {'on', 'off'} and info['has_audio'] != (audio == 'on'):
        raise RuntimeError('Output audio does not match the requested audio setting')
    if fmt == 'webm' and info['has_audio'] and info['audio_codec'] != 'opus':
        raise RuntimeError('WebM output must contain Opus audio')
    core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
              '-f', 'null', '-'], timeout=300)
    return {'output': str(delivery), 'sha256': file_hash.sha256(path), 'bytes': path.stat().st_size,
            'probe': {**info, 'path': str(delivery)}, 'strict_decode': 'passed'}


def _sequence_receipt(base, delivery, fmt, expected, *, backend, first_native=None, last_native=None, alpha=False):
    if type(expected) is not int or expected < 1:
        raise RuntimeError('Native CLI did not report a positive sequence frame count')
    if backend == 'effectcraft':
        marker = re.search(r'\[(#+)\]|(#+)', base.stem)
        if marker:
            before, after, width = base.stem[:marker.start()], base.stem[marker.end():], len(marker[1] or marker[2])
        else:
            before, after, width = base.stem + '_', '', 5
    else:
        before, after, width = base.stem, '', max(3, len(str(expected)))
        # FilmCraft owns the naming rule. Its first path gives the actual padding.
        if first_native:
            width = len(Path(first_native).stem.removeprefix(before))
    after += base.suffix
    pattern = re.compile(re.escape(before) + r'(-?\d+)' + re.escape(after), re.ASCII)
    frames = []
    for child in base.parent.iterdir():
        match = pattern.fullmatch(child.name)
        if match:
            number = int(match[1])
            if (child.is_symlink() or not child.is_file() or not child.stat().st_size
                    or match[1] != f'{number:0{width}d}'):
                raise RuntimeError(f'Invalid frame file: {child.name}')
            frames.append((number, child))
    frames.sort()
    if not frames or len(frames) != expected or any(n != frames[0][0] + i for i, (n, _) in enumerate(frames)):
        raise RuntimeError(f'Incomplete image sequence: expected {expected} consecutive frames, found {len(frames)}')
    start, first = frames[0]
    end, last = frames[-1]
    if ((first_native and Path(first_native) != first) or (last_native and Path(last_native) != last)
            or (backend == 'filmcraft' and start != 0)):
        raise RuntimeError('Image sequence does not match the native first/last frame report')
    info = _artifact_probe(first)
    if info['video_codec'] != _IMAGE_CODECS[fmt] or (alpha and not info['has_alpha']):
        raise RuntimeError(f'Image sequence failed the {fmt} codec or alpha check')
    # image2 reads the entire contiguous sequence, and progress confirms the
    # decoder actually emitted one frame for every file.
    pattern_path = (str(base.parent) + os.sep + before).replace('%', '%%') + f'%0{width}d' + after.replace('%', '%%')
    decoded = core.run([core.tool('ffmpeg'), '-nostdin', '-v', 'error', '-xerror', '-f', 'image2',
                        '-start_number', str(start), '-start_number_range', '1', '-i', pattern_path,
                        '-fps_mode', 'passthrough', '-progress', 'pipe:1', '-f', 'null', '-'], timeout=300)
    counts = re.findall(r'^frame=\s*(\d+)\s*$', decoded.stdout, re.MULTILINE)
    if not counts or int(counts[-1]) != expected:
        raise RuntimeError(f'Image sequence did not decode all {expected} frames')
    return {'kind': 'sequence', 'pattern': str(delivery / f'{before}%0{width}d{after}'),
            'first': str(delivery / first.name), 'last': str(delivery / last.name),
            'first_frame': start, 'last_frame': end, 'frames': expected,
            'bytes': sum(path.stat().st_size for _, path in frames),
            'probe': {**info, 'path': str(delivery / first.name)}, 'strict_decode': 'passed'}, {p for _, p in frames}


def _verify_extra_files(directory, delivery, checked, *, backend, allow_opatom=False):
    extras = []
    for path in sorted(directory.iterdir()):
        if path in checked:
            continue
        target = delivery / path.name
        if allow_opatom and path.suffix.lower() == '.mxf':
            extras.append(_file_receipt(path, target, audio='on'))
            if extras[-1]['probe']['has_video']:
                raise RuntimeError(f'Unexpected picture in MXF OP-Atom audio output: {target}')
            continue
        if (backend == 'effectcraft' and path.name.startswith('.effectcraft-cleanup-')
                and not path.is_symlink() and path.is_dir() and not any(path.iterdir())):
            path.rmdir()
            continue
        suffixes = {'.srt', '.vtt'} if backend == 'filmcraft' else {'.txt', '.log'}
        if path.suffix.lower() not in suffixes or path.is_symlink() or not path.is_file():
            raise RuntimeError(f'Unexpected file produced by the native CLI: {target}')
        path.read_text(encoding='utf-8-sig')
        extras.append({'output': str(target), 'bytes': path.stat().st_size, 'sha256': file_hash.sha256(path)})
    return extras


_EC_QUEUE_FORMATS = {
    'H264': 'h264', 'Hevc': 'hevc', 'Av1': 'av1', 'ProRes': 'prores', 'Uncompressed': 'uncompressed',
    'WebM': 'webm', 'Gif': 'gif', 'Wav': 'wav', 'Aiff': 'aiff', 'PngSequence': 'png',
    'JpegSequence': 'jpeg', 'TiffSequence': 'tiff', 'ExrSequence': 'exr', 'TargaSequence': 'tga',
}


def _json_native(argv):
    completed = _native(argv, 180)
    if completed.returncode:
        raise RuntimeError((completed.stderr or completed.stdout or 'Native queue preparation failed').strip())
    return json.loads(completed.stdout)


def _prepare_ec_queue(executable, project, stage, group):
    # Take the plan and relocated copy from one session. Later calls open
    # that copy so edits to the original cannot introduce unstaged outputs.
    source_copy = stage / 'source' / Path(project).name
    source_copy.parent.mkdir()
    original = _json_native([executable, '--project', project, '--json', '--save-as', str(source_copy),
                             'exec', 'renderQueue.list'])
    if not source_copy.is_file() or Path(original.get('saved', '')) != source_copy:
        raise RuntimeError('EffectCraft did not snapshot the source render queue')
    listed = original['result']
    commands = []
    modules = []
    items = [item for item in listed['items'] if item['status'] == 'Queued' and item['render']]
    if not items:
        raise RuntimeError('EffectCraft project has no queued render item')
    for item in items:
        item_id = item['id']
        if type(item_id) is not int or item_id < 0:
            raise RuntimeError('Invalid native queue item ID')
        commands.append({'command': 'renderQueue.setRenderSettings', 'params': {
            'item': item_id, 'storageOverflow': False,
        }})
        for number, (module, resolved) in enumerate(zip(
            [item['output'], *item.get('extra_outputs', [])],
            [item['outputPath'], *(row['outputPath'] for row in item['extraOutputs'])], strict=True
        ), 1):
            fmt = _EC_QUEUE_FORMATS.get(module['format'])
            if not resolved or not fmt:
                raise ValueError(f'EffectCraft queue item {item_id}, module {number} needs a supported output path')
            channels = module['channels']
            audio = module['audio'].lower()
            overlay = channels == 'Rgba' and fmt not in _IMAGE_CODECS
            if overlay and (fmt != 'prores' or module['prores_profile'] != 'P4444' or audio != 'off'):
                raise ValueError(f'EffectCraft queue item {item_id}, module {number} requires ProRes 4444 RGBA with audio off')
            directory = group / f'item-{item_id}' / f'module-{number}'
            directory.mkdir(parents=True)
            base = _new_path(directory / Path(resolved).name, 'file')
            commands.append({'command': 'renderQueue.setOutput', 'params': {
                'item': item_id, 'module': number, 'path': str(base),
            }})
            modules.append((item, number, base, fmt, channels, audio, overlay, module['webm_codec'].lower()))
    batch = stage / 'queue.json'
    batch.write_text(json.dumps(commands, ensure_ascii=False), encoding='utf-8')
    snapshot = stage / Path(project).name
    saved = _json_native([executable, '--project', str(source_copy), '--json', '--save-as', str(snapshot),
                          'run', '--commands', str(batch)])
    if not isinstance(saved, dict) or not snapshot.is_file() or Path(saved.get('saved', '')) != snapshot:
        raise RuntimeError('EffectCraft did not save the staged render queue')
    return snapshot, items, modules


def _verify_ec_queue(result, items, modules, group, output):
    rendered = result.get('rendered')
    if not isinstance(rendered, list) or len(rendered) != len(items):
        raise RuntimeError('EffectCraft did not complete every queued item')
    artifacts = []
    for item, number, base, fmt, channels, audio, overlay, webm_codec in modules:
        target = output / base.relative_to(group)
        if fmt in _IMAGE_CODECS:
            receipt, checked = _sequence_receipt(base, target.parent, fmt, item['frames'],
                                                  backend='effectcraft', alpha=channels == 'Rgba')
        else:
            receipt = _file_receipt(base, target, fmt=fmt, overlay=overlay, audio=audio, webm_codec=webm_codec)
            checked = {base}
        extras = _verify_extra_files(base.parent, target.parent, checked, backend='effectcraft')
        artifacts.append({'item': item['id'], 'comp': item['compName'], 'module': number, **receipt, 'extras': extras})
    return artifacts


def _filmcraft_export_row(result, queued):
    if not queued:
        return result
    rows = [row for row in result.get('items', []) if row['id'] in result.get('added', [])]
    if len(rows) != 1 or rows[0].get('status') != 'done':
        raise RuntimeError('FilmCraft queue did not complete the requested export')
    return rows[0]


def _publish_group(group, output):
    if output.exists() or output.is_symlink():
        raise FileExistsError(f'Output directory appeared during rendering: {output}')
    # The directory and target are on the same volume. On Windows rename also
    # refuses an existing destination. On POSIX it may replace an empty dir.
    group.rename(output)


def execute(backend, action='discover', args=None, project=None):
    """Return the public JSON report; failed native commands retain their diagnostics."""
    args = [] if args is None else args
    report = {'status': 'passed', 'backend': backend, 'action': action}
    if backend not in ACTIONS:
        raise ValueError(f'Unsupported Craft backend: {backend}')
    if action == 'discover':
        if args != [] or project is not None:
            raise ValueError('discover takes no args or project')
    else:
        pos, options, project, output = _selection(backend, action, args, project)

    executable = find_craft_cli(backend)
    if Path(executable).name.lower() not in {f'{backend}-cli', f'{backend}-cli.exe'}:
        raise ValueError(f'Configured executable must be {backend}-cli')
    if action == 'discover':
        version = _native([executable, '--version'], 15)
        if version.returncode or not version.stdout.startswith(f'{backend}-cli '):
            raise RuntimeError(f'Could not identify {backend} CLI: {version.stderr.strip()}')
        return {**report, 'cli': executable, 'version': version.stdout.strip(), 'actions': {
            name: spec[0] for name, spec in ACTIONS[backend].items()
        }}

    benchmark = action in {'bench', 'bench-decode'}
    bench_ops = action == 'bench' and '--ops' in options
    bench_roto = action == 'bench' and '--roto' in options
    json_output = (not benchmark and (backend, action) != ('filmcraft', 'render')) or bench_ops or bench_roto
    ec_queue = backend == 'effectcraft' and action == 'render' and '--queue' in options
    fc_queue = backend == 'filmcraft' and action == 'export' and '--queue' in options
    sequence_format = (FC_SEQUENCES if backend == 'filmcraft' else EC_SEQUENCES).get(output.suffix.lower()) if (
        output and (backend, action) in {('filmcraft', 'export'), ('effectcraft', 'render')} and not ec_queue
    ) else None
    bundle = '--bundle' in options or bool(sequence_format) or ec_queue
    options.pop('--bundle', None)
    delivery = output.parent if bundle and not ec_queue else output
    # Keep failed/partial output off the delivery path. The staged file is on
    # the same volume, so final publication can atomically refuse overwrites.
    if output or action == 'replay' or bench_ops:
        stage = TemporaryDirectory(prefix='.craft-cli-', dir=delivery.parent if delivery else None)
    else:
        stage = nullcontext()
    with stage as temp:
        group = Path(temp) / 'delivery' if bundle else None
        if group is not None:
            group.mkdir()
        if ec_queue:
            project, queue_items, queue_modules = _prepare_ec_queue(executable, project, Path(temp), group)
        native_output = None
        if output is not None and not ec_queue:
            ext = output.suffix.lower()
            if backend == 'effectcraft':
                ext = EC_EXTENSIONS.get(options.get('--format'), ext)
            else:
                ext = {'.aiff': '.aif', '.m4v': '.mp4'}.get(ext, ext)
            # EC sequence naming accepts # placeholders in the requested basename.
            name = output.stem if bundle else 'artifact'
            native_output = (group or Path(temp)) / f'{name}{ext}'
        command = [executable]
        if project is not None:
            command.extend(['--project', str(project)])
        command.extend(['--compact' if backend == 'filmcraft' else '--json', action])
        if '--template' in options:
            template = Path(temp) / 'template.ectemplate'
            shutil.copyfile(options['--template'], template)
            options['--template'] = str(template)
        if action == 'replay':
            journal = Path(temp) / 'replay.jsonl'
            _stage_journal(pos[0], journal)
            pos[0] = str(journal)
        if native_output is not None and backend == 'filmcraft' and action == 'export':
            pos.append(str(native_output))
        elif native_output is not None:
            options['--out'] = str(native_output)
        argv = [*command, *pos, *(key if value is None else f'{key}={value}' for key, value in options.items())]
        if bench_ops:
            # The native ops benchmark saves and autosaves a generated project under its OS temp directory.
            native = _native(argv, 180, env=dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp))
        else:
            native = _native(argv, 900 if output else 180)
        stdout = native.stdout.strip()
        stderr = native.stderr.strip()
        if group is not None:
            stderr = stderr.replace(str(group), str(delivery))
            stdout_diagnostic = stdout.replace(str(group), str(delivery))
        else:
            stdout_diagnostic = stdout
        result = None
        if json_output and stdout:
            try:
                result = json.loads(stdout)
            except json.JSONDecodeError:
                pass
        if native.returncode:
            error = (stderr or stdout_diagnostic or 'No diagnostic from native CLI')[-4000:]
            if native_output is not None:
                error = error.replace(str(native_output), str(output))
            if group is not None:
                result = _repoint_tree(result, group, delivery)
            return {**report, 'status': 'failed', 'returncode': native.returncode, 'error': error,
                    'result': _repoint(result, native_output, output) if native_output is not None and not bundle else result}
        if benchmark and not (stdout or stderr):
            raise RuntimeError('Native benchmark produced no output')
        shape = dict if bench_ops else list if bench_roto else (dict, list)
        if json_output and not isinstance(result, shape):
            raise RuntimeError(f'Native CLI did not return a JSON report: {stdout[-1000:]}')
        if action == 'replay' and (not isinstance(result, dict) or result.get('ok') is not True):
            raise RuntimeError(f'EffectCraft replay did not pass: {result}')
        if benchmark:
            report.update(result=result if json_output else (stdout or stderr),
                          benchmark_stream='stdout' if stdout else 'stderr')
        else:
            report['result'] = result
        report['returncode'] = 0
        if stderr and (not benchmark or stdout):
            report['stderr'] = stderr.replace(str(native_output), str(output)) if native_output is not None else stderr
        if ec_queue:
            artifacts = _verify_ec_queue(result, queue_items, queue_modules, group, output)
            report.update(output=str(output), artifacts=artifacts, strict_decode='passed',
                          result=_repoint_tree(result, group, output))
            _publish_group(group, output)
        elif native_output is not None:
            row = _filmcraft_export_row(result, fc_queue) if backend == 'filmcraft' and action == 'export' else None
            fmt = 'png' if action == 'render-frame' or (backend == 'filmcraft' and action == 'render') else options.get('--format')
            if fc_queue and not fmt:
                fmt = row.get('format')
            audio = options.get('--audio')
            if backend == 'filmcraft' and action == 'export' and '--no-audio' in options and fmt not in {
                'wav', 'aiff', 'aac', 'mp3', 'flac'
            }:
                audio = 'off'
            alpha = (options.get('--channels') == 'rgba' or '--transparent' in options)
            if sequence_format:
                if backend == 'filmcraft':
                    stats = row.get('result') or {}
                    first, last = row.get('path') if not fc_queue else stats.get('path'), row.get('lastPath')
                    alpha = json.loads(options.get('--settings', '{}')).get('alpha') is True
                else:
                    rendered, = result['rendered']
                    stats = rendered['timing']
                    first, last = rendered['output'], None
                receipt, checked = _sequence_receipt(native_output, delivery, sequence_format, stats.get('frames'),
                                                      backend=backend, first_native=first, last_native=last, alpha=alpha)
            else:
                if row is not None and row.get('path') and Path(row['path']) != native_output:
                    raise RuntimeError(f'FilmCraft selected a different output extension for {output}')
                receipt = _file_receipt(native_output, delivery / native_output.name if bundle else output,
                                        fmt=fmt, audio=audio, alpha=alpha,
                                        overlay=backend == 'effectcraft' and action == 'render' and alpha,
                                        webm_codec=options.get('--webm-codec'))
                checked = {native_output}
            if bundle:
                extras = _verify_extra_files(group, delivery, checked, backend=backend,
                                             allow_opatom=fmt == 'mxf-opatom')
                report.update(output=str(delivery), artifacts=[receipt, *extras], strict_decode='passed',
                              result=_repoint_tree(result, group, delivery))
                _publish_group(group, delivery)
            else:
                if backend == 'filmcraft' and {p for p in native_output.parent.iterdir()} != checked:
                    raise RuntimeError('FilmCraft produced companion files; rerun with --bundle')
                report.update(**receipt, result=_repoint(result, native_output, output))
                if os.name == 'nt':
                    native_output.rename(output)
                else:
                    os.link(native_output, output)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--backend', choices=tuple(ACTIONS), required=True)
    parser.add_argument('--action', default='discover')
    parser.add_argument('--project')
    tokens = parser.add_mutually_exclusive_group()
    tokens.add_argument('--arg', action='append', help='One native token; use --arg=TOKEN for a flag')
    tokens.add_argument('--args', help='JSON array of native argument tokens')
    options = parser.parse_args(argv)
    try:
        args = json.loads(options.args) if options.args is not None else options.arg or []
        if not isinstance(args, list):
            raise ValueError('args must be a JSON array of strings')
        report = execute(options.backend, options.action, args, options.project)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        report = {'status': 'failed', 'backend': options.backend, 'action': options.action,
                  'error': str(exc)}
    core.emit(report)
    return int(report['status'] != 'passed')


if __name__ == '__main__':
    raise SystemExit(main())
