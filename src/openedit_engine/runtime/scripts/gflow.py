#!/usr/bin/env python3
"""Optional Google Flow (gflow-cli) AI B-roll generation, frame bridging, and provenance recording."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import editor
import file_hash
import media_prep
import prompt_guard
import runtime_paths

RETIRING_MODELS = {
    'nano-pro': '2026-12-22 (use nano3 or nano2 instead)',
    'omni-flash': '2026-12-07 (use omni-1.2 or omni-1.2-flash instead)',
    'veo-fast': '2026-12-07 (use veo-lite or omni-1.2 instead)',
    'veo-quality': '2026-12-07 (use veo-lite or omni-1.2 instead)',
}
IMAGE_MODELS = ('nano3', 'nano-3', 'nano2', 'nano21', 'nano2.1', 'nano-2.1', 'nano-pro', 'nano2-lite', 'image4', 'imagen4')
VIDEO_MODELS = ('omni-1.2', 'omni-1.2-flash', 'omni-flash', 'veo-lite', 'veo-fast', 'veo-quality', 'veo-lite-lp')
IMAGE_ASPECTS = ('16:9', '9:16', '1:1', '4:3', '3:4', '8:1', '4:1', '21:9', '3:2', '5:4', '1:8', '1:4', '2:3', '4:5')
VIDEO_ASPECTS = ('16:9', '9:16')
DEFAULT_REVIEW_NOTE = (
    'AI-generated via user Google Flow account (gflow-cli); '
    'visual and rights review required before final release'
)
_SAFE_NAME_RE = re.compile(r'[^a-zA-Z0-9_-]+')


def _load_env_overrides():
    """Read optional GFLOW_CLI_BROWSER_PROXY / HTTPS_PROXY from stock config without exposing secrets."""
    values = {}
    try:
        cfg = runtime_paths.stock_config()
    except ValueError:
        cfg = None
    if cfg and cfg.is_file():
        for line in cfg.read_text(encoding='utf-8-sig').splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#') or '=' not in stripped:
                continue
            key, _, val = stripped.partition('=')
            key = key.strip()
            if key in ('GFLOW_CLI_BROWSER_PROXY', 'HTTPS_PROXY', 'HTTP_PROXY'):
                values[key] = val.strip().strip('"\'')
    env = os.environ.copy()
    for key in ('GFLOW_CLI_BROWSER_PROXY', 'HTTPS_PROXY', 'HTTP_PROXY'):
        if not env.get(key) and values.get(key):
            env[key] = values[key]
    env.setdefault('PYTHONUTF8', '1')
    env.setdefault('PYTHONIOENCODING', 'utf-8')
    env.setdefault('NO_COLOR', '1')
    return env


def _proxy_status(env):
    browser_proxy = bool((env.get('GFLOW_CLI_BROWSER_PROXY') or '').strip())
    https_proxy = bool((env.get('HTTPS_PROXY') or '').strip())
    warnings = []
    if browser_proxy != https_proxy:
        warnings.append(
            'Only one of GFLOW_CLI_BROWSER_PROXY and HTTPS_PROXY is set; '
            'gflow-cli recommends setting both to the same local proxy exit.'
        )
    return {
        'browser_proxy_configured': browser_proxy,
        'https_proxy_configured': https_proxy,
        'warnings': warnings,
    }


def _model_warnings(model):
    if model in RETIRING_MODELS:
        return [f'Model {model} is scheduled for Flow retirement on {RETIRING_MODELS[model]}.']
    return []


def _prompt_costume_warnings(prompt, refs):
    """Warn when i2i period prompts risk copying modern clothing from a character reference instead of translating tailoring."""
    return prompt_guard.lint_costume_period(prompt, refs)


def _prompt_crowd_and_motion_warnings(prompt):
    """Warn when anthropomorphic crowd or retreat prompts risk human-face reversion, human hands, or converging crowds."""
    return prompt_guard.lint_crowd_and_motion(prompt)


def _prompt_hygiene_warnings(prompt, refs=None, *, is_video=False):
    """Run unified prompt-hygiene checks (costume, pink-elephant bans, attribute bleeding, crowd/flow)."""
    return prompt_guard.lint_prompt(prompt, refs=refs, is_video=is_video)


def _parse_json_output(text):
    raw = (text or '').strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for idx in range(len(raw) - 1, -1, -1):
        if raw[idx] in ('{', '['):
            try:
                parsed, _ = decoder.raw_decode(raw[idx:])
                return parsed
            except json.JSONDecodeError:
                continue
    return None


def _run_gflow(cli_path, args, *, env, timeout=120, allow_exit_codes=(0,)):
    cmd = [str(cli_path)] + [str(a) for a in args]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )
    if proc.returncode not in allow_exit_codes:
        detail = (proc.stderr or proc.stdout or '').strip()[-2000:]
        raise ValueError(f'gflow failed (exit {proc.returncode}): {detail or "no output"}')
    return proc


def _require_cli(explicit=None):
    cli_path = runtime_paths.discover_gflow_cli(explicit)
    if cli_path is None:
        raise ValueError(
            'gflow-cli executable not found; install with `uv tool install gflow-cli` '
            'or pass --cli / set OPENEDIT_GFLOW_CLI'
        )
    return cli_path


def _sanitize_stem(name, fallback):
    cleaned = _SAFE_NAME_RE.sub('-', (name or '').strip()).strip('-_')
    return (cleaned[:64] if cleaned else fallback)


def _create_attempt_lock(out_dir, mode, model, prompt):
    stamp = f'{int(time.time())}-{os.getpid()}'
    lock_path = out_dir / f'.gflow-attempt-{stamp}.json'
    payload = {
        'status': 'started',
        'mode': mode,
        'model': model,
        'prompt_preview': prompt[:160],
        'started_at': int(time.time()),
    }
    with open(lock_path, 'x', encoding='utf-8') as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    return lock_path, payload


def _finish_attempt_lock(lock_path, payload, *, status, detail=None):
    payload = {**payload, 'status': status, 'finished_at': int(time.time())}
    if detail:
        payload['detail'] = str(detail)[:1000]
    tmp = lock_path.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(lock_path)


def _place(staged, destination):
    if destination.exists():
        raise FileExistsError(f'Output file already exists; choose a new --name or --out: {destination}')
    staged.rename(destination)


def write_provenance(
    staged,
    destination,
    *,
    expected_kind,
    generation_mode,
    model,
    prompt,
    review_note=None,
    aspect=None,
    flow_meta=None,
    source_frames=None,
    normalized_from=None,
):
    """Verify media via ffprobe and atomically write a compatible .provenance.json sidecar."""
    destination = Path(destination).resolve()
    staged_path = Path(staged).resolve() if staged is not None else destination
    info = dict(editor.probe(staged_path), path=str(destination))
    if info['kind'] != expected_kind:
        raise ValueError(f'Generated media kind {info["kind"]} differs from expected {expected_kind}')
    note = (review_note or '').strip() or DEFAULT_REVIEW_NOTE
    digest = file_hash.sha256(staged_path)
    sidecar_path = destination.with_name(destination.name + '.provenance.json')
    if sidecar_path.exists():
        raise FileExistsError(f'Provenance sidecar already exists: {sidecar_path}')
    if staged is not None and destination.exists():
        raise FileExistsError(f'Output file already exists: {destination}')

    flow_meta = flow_meta or {}
    entry = {
        'provider': 'google_flow',
        'generator': 'gflow-cli',
        'generation_mode': generation_mode,
        'model': model,
        'prompt': prompt,
        'local_path': str(destination),
        'sha256': digest,
        'media_probe': info,
        'license': 'google_flow_user_account',
        'license_verification': 'agent_review_recorded',
        'attribution': f'Google Flow ({model})',
        'review_note': note,
        'reviewed_at': int(time.time()),
        'rights_clearance': 'not_a_legal_guarantee',
    }
    if aspect:
        entry['aspect'] = aspect
    for key in ('flow_media_id', 'flow_project_id', 'credits_used'):
        if flow_meta.get(key) is not None:
            entry[key] = flow_meta[key]
    if source_frames:
        entry['source_frames'] = list(source_frames)
    if normalized_from:
        entry['normalized_from'] = str(normalized_from)

    temp_sidecar = None
    try:
        with tempfile.NamedTemporaryFile(
            'w', encoding='utf-8', dir=destination.parent, prefix='.gflow-prov-', suffix='.tmp', delete=False
        ) as handle:
            temp_sidecar = Path(handle.name)
            json.dump(entry, handle, ensure_ascii=False, indent=2)
        _place(temp_sidecar, sidecar_path)
    finally:
        if temp_sidecar is not None:
            temp_sidecar.unlink(missing_ok=True)

    if staged is not None:
        try:
            _place(staged_path, destination)
        except BaseException:
            sidecar_path.unlink(missing_ok=True)
            raise

    return {
        'media': str(destination),
        'provenance': str(sidecar_path),
        'kind': info['kind'],
        'sha256': digest,
        'probe': info,
    }


def _collect_staged_files(payload, staged_dir, valid_exts):
    found = []
    if isinstance(payload, dict):
        for key in ('files', 'outputs', 'paths', 'media_files'):
            val = payload.get(key)
            if isinstance(val, list):
                for item in val:
                    p = Path(item.get('path') or item.get('file') or '') if isinstance(item, dict) else Path(str(item))
                    if p.is_file() and p.suffix.lower() in valid_exts:
                        found.append(p.resolve())
        for key in ('file', 'path', 'output', 'output_file'):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                p = Path(val)
                if p.is_file() and p.suffix.lower() in valid_exts:
                    found.append(p.resolve())
    seen = []
    for p in found:
        if p not in seen:
            seen.append(p)
    if seen:
        return seen
    disk_files = [
        p.resolve() for p in sorted(staged_dir.rglob('*'))
        if p.is_file() and p.suffix.lower() in valid_exts
    ]
    return disk_files


def _extract_flow_meta(payload):
    if not isinstance(payload, dict):
        return {}
    return {
        'flow_media_id': payload.get('media_id') or payload.get('id'),
        'flow_project_id': payload.get('project_id'),
        'credits_used': payload.get('credits_used'),
    }


def _validate_image_ref(path_text, label):
    if not path_text or '\x00' in str(path_text):
        raise ValueError(f'Invalid {label} path')
    p = Path(path_text).expanduser().resolve()
    info = editor.probe(p)
    if info.get('kind') != 'image':
        raise ValueError(f'{label} must be an image file, got {info.get("kind")}: {p}')
    return str(p)


def _common_gflow_flags(args, out_flag, out_dir):
    flags = [
        '--model', args.model,
        '--aspect', args.aspect,
        '--count', str(args.count),
        out_flag, str(out_dir),
        '--json',
    ]
    if getattr(args, 'project', None):
        flags.extend(['--project', args.project])
    if getattr(args, 'profile', None):
        flags.extend(['--profile', args.profile])
    if getattr(args, 'browser_visibility', None):
        flags.extend(['--browser-visibility', args.browser_visibility])
    return flags


def cmd_status(args):
    env = _load_env_overrides()
    proxy = _proxy_status(env)
    cli_path = runtime_paths.discover_gflow_cli(getattr(args, 'cli', None))
    result = {
        'installed': cli_path is not None,
        'cli_path': str(cli_path) if cli_path else None,
        'version': None,
        'proxy': proxy,
        'warnings': list(proxy['warnings']),
    }
    if cli_path is None:
        result['warnings'].append('gflow-cli is not installed; run `uv tool install gflow-cli`.')
        return result

    ver_proc = _run_gflow(cli_path, ['--version'], env=env, timeout=30)
    result['version'] = (ver_proc.stdout or ver_proc.stderr).strip()

    if getattr(args, 'live', False):
        auth_proc = _run_gflow(cli_path, ['auth', 'list', '--json'], env=env, timeout=60, allow_exit_codes=(0, 1))
        result['auth_profiles'] = _parse_json_output(auth_proc.stdout)
        doc_args = ['doctor', '--json']
        if getattr(args, 'profile', None):
            doc_args.extend(['--profile', args.profile])
        doc_proc = _run_gflow(cli_path, doc_args, env=env, timeout=60, allow_exit_codes=(0, 1))
        result['doctor'] = _parse_json_output(doc_proc.stdout)
    return result


def cmd_credits(args):
    env = _load_env_overrides()
    cli_path = _require_cli(getattr(args, 'cli', None))
    sub = ['credits', 'list', '--json'] if getattr(args, 'all', False) else ['credits', 'user', '--json']
    if not getattr(args, 'all', False) and getattr(args, 'profile', None):
        sub.extend(['--profile', args.profile])
    if getattr(args, 'refresh', False):
        sub.append('--refresh')
    proc = _run_gflow(cli_path, sub, env=env, timeout=120)
    parsed = _parse_json_output(proc.stdout)
    return {
        'status': 'ok',
        'cli_path': str(cli_path),
        'credits': parsed if parsed is not None else proc.stdout.strip(),
        'proxy': _proxy_status(env),
    }


def cmd_models(args):
    env = _load_env_overrides()
    cli_path = _require_cli(getattr(args, 'cli', None))
    proc = _run_gflow(cli_path, ['models', '--json'], env=env, timeout=60)
    parsed = _parse_json_output(proc.stdout)
    return {
        'status': 'ok',
        'cli_path': str(cli_path),
        'models': parsed if parsed is not None else proc.stdout.strip(),
        'retiring_models': RETIRING_MODELS,
    }


def cmd_image(args):
    import prompt_optimizer
    out_dir = runtime_paths.external_directory(args.out, '--out')
    refs = [_validate_image_ref(r, '--ref') for r in (getattr(args, 'ref', None) or [])]
    mode = 'i2i' if refs else 't2i'
    env = _load_env_overrides()
    cli_path = runtime_paths.discover_gflow_cli(getattr(args, 'cli', None))
    opt_an = prompt_optimizer.analyze_prompt(
        args.prompt, model=args.model, aspect=getattr(args, 'aspect', None),
        is_video=False, refs=refs, include_cases=False,
    )
    opt_summary = prompt_optimizer.summarize_optimization_for_embed(opt_an)

    gflow_args = ['image', mode, args.prompt]
    for r in refs:
        gflow_args.extend(['--ref', r])
    gflow_args.extend(_common_gflow_flags(args, '--out', out_dir / '.gflow-staging'))

    if getattr(args, 'dry_run', False):
        return {
            'status': 'dry_run',
            'mode': mode,
            'model': args.model,
            'aspect': args.aspect,
            'count': args.count,
            'out': str(out_dir),
            'cli_path': str(cli_path) if cli_path else None,
            'command': [str(cli_path or 'gflow')] + gflow_args,
            'prompt_optimization': opt_summary,
            'warnings': list(dict.fromkeys(
                _model_warnings(args.model) + _proxy_status(env)['warnings']
                + _prompt_hygiene_warnings(args.prompt, refs, is_video=False)
                + list(opt_an.get('warnings') or [])
            )),
        }

    cli_path = _require_cli(getattr(args, 'cli', None))
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _sanitize_stem(getattr(args, 'name', None), f'flow-{mode}-{int(time.time())}')
    with tempfile.TemporaryDirectory(prefix='.gflow-img-', dir=out_dir) as temp:
        staged_dir = Path(temp)
        gflow_args = ['image', mode, args.prompt]
        for r in refs:
            gflow_args.extend(['--ref', r])
        gflow_args.extend(_common_gflow_flags(args, '--out', staged_dir))
        proc = _run_gflow(cli_path, gflow_args, env=env, timeout=600)
        payload = _parse_json_output(proc.stdout)
        staged_files = _collect_staged_files(payload, staged_dir, editor.IMAGE_EXT)
        if not staged_files:
            raise ValueError('gflow completed without producing any image file')
        flow_meta = _extract_flow_meta(payload)
        outputs = []
        for idx, staged_file in enumerate(staged_files, 1):
            suffix = staged_file.suffix.lower() or '.png'
            filename = f'{stem}{suffix}' if len(staged_files) == 1 else f'{stem}-{idx}{suffix}'
            outputs.append(write_provenance(
                staged_file,
                out_dir / filename,
                expected_kind='image',
                generation_mode=mode,
                model=args.model,
                prompt=args.prompt,
                review_note=getattr(args, 'review_note', None),
                aspect=args.aspect,
                flow_meta=flow_meta,
            ))
    return {
        'status': 'passed',
        'mode': mode,
        'model': args.model,
        'aspect': args.aspect,
        'outputs': outputs,
        'prompt_optimization': opt_summary,
        'warnings': list(dict.fromkeys(
            _model_warnings(args.model) + _proxy_status(env)['warnings']
            + _prompt_hygiene_warnings(args.prompt, refs, is_video=False)
            + list(opt_an.get('warnings') or [])
        )),
    }


def _inspect_frame_quality(paths, target_aspect):
    """Inspect local i2v/r2v input frames for low resolution or aspect mismatch before spending video credits."""
    expected_map = {'16:9': 16.0 / 9.0, '9:16': 9.0 / 16.0}
    expected_ratio = expected_map.get(str(target_aspect or '').strip())
    frames = []
    warnings = []
    for raw_path in paths:
        try:
            info = editor.probe(raw_path)
        except Exception:
            continue
        width = int(info.get('width') or 0)
        height = int(info.get('height') or 0)
        if width <= 0 or height <= 0:
            continue
        low_res = (min(width, height) < 720) or (max(width, height) < 1280)
        aspect_mismatch = False
        if expected_ratio and height > 0:
            actual_ratio = width / float(height)
            aspect_mismatch = abs(actual_ratio - expected_ratio) / expected_ratio > 0.20
        frames.append({
            'path': str(raw_path),
            'width': width,
            'height': height,
            'low_res': low_res,
            'aspect_mismatch': aspect_mismatch,
        })
        name = Path(raw_path).name
        if low_res:
            warnings.append(
                f'Input frame {name} ({width}x{height}) is below 1280x720; redraw to 2.7K via '
                f'`openedit gflow image --model nano3 --ref "{raw_path}"` and verify text 1:1 before i2v.'
            )
        if aspect_mismatch:
            warnings.append(
                f'Input frame {name} ({width}x{height}) mismatches target aspect {target_aspect}; reframe via '
                f'`openedit gflow image --model nano3 --aspect {target_aspect} --ref "{raw_path}"` before i2v.'
            )
    return {'frames': frames, 'warnings': warnings}


def _resolve_video_mode(args):
    init_frame = getattr(args, 'initial_frame', None)
    end_frame = getattr(args, 'end_frame', None)
    refs = list(getattr(args, 'ref', None) or [])
    if end_frame and not init_frame:
        raise ValueError('--end-frame requires --initial-frame')
    if refs and (init_frame or end_frame):
        raise ValueError('--ref cannot be combined with --initial-frame or --end-frame')

    mode = getattr(args, 'mode', 'auto')
    if mode == 'auto':
        if init_frame:
            mode = 'i2v'
        elif refs:
            mode = 'r2v'
        else:
            mode = 't2v'

    if mode == 't2v' and (init_frame or end_frame or refs):
        raise ValueError('mode=t2v does not accept frame or reference inputs')
    if mode == 'i2v':
        if not init_frame:
            raise ValueError('mode=i2v requires --initial-frame')
        init_frame = _validate_image_ref(init_frame, '--initial-frame')
        if end_frame:
            end_frame = _validate_image_ref(end_frame, '--end-frame')
    if mode == 'r2v':
        if not refs:
            raise ValueError('mode=r2v requires at least one --ref image')
        refs = [_validate_image_ref(r, '--ref') for r in refs]
    return mode, init_frame, end_frame, refs


def cmd_video(args, *, source_frames=None):
    out_dir = runtime_paths.external_directory(args.out, '--out')
    mode, init_frame, end_frame, refs = _resolve_video_mode(args)
    guard_res = prompt_guard.lint_generation_blockers(
        args.prompt,
        refs=refs,
        is_video=True,
        model=args.model,
        duration=getattr(args, 'duration', None),
        aspect=getattr(args, 'aspect', None),
        has_initial_frame=bool(init_frame),
        has_end_frame=bool(end_frame),
    )
    force = bool(getattr(args, 'force', False))
    if guard_res['blockers'] and not getattr(args, 'dry_run', False) and not force:
        raise ValueError(
            'Blocked gflow video generation due to prompt guard error(s): '
            + ' | '.join(guard_res['blockers'])
            + ' (fix prompt/refs or pass --force to override)'
        )
    frame_qc = _inspect_frame_quality([x for x in (init_frame, end_frame, *refs) if x], getattr(args, 'aspect', None))
    env = _load_env_overrides()
    cli_path = runtime_paths.discover_gflow_cli(getattr(args, 'cli', None))

    def _build_args(target_dir):
        gflow_args = ['video', mode]
        if mode == 'i2v':
            gflow_args.extend(['--initial-frame', init_frame])
            if end_frame:
                gflow_args.extend(['--end-frame', end_frame])
            gflow_args.append(args.prompt)
        elif mode == 'r2v':
            gflow_args.append(args.prompt)
            for r in refs:
                gflow_args.extend(['--ref', r])
        else:
            gflow_args.append(args.prompt)
        gflow_args.extend(_common_gflow_flags(args, '--out-dir', target_dir))
        if getattr(args, 'duration', None) is not None:
            gflow_args.extend(['--duration', str(args.duration)])
        if getattr(args, 'resolution', None):
            gflow_args.extend(['--resolution', args.resolution])
        if getattr(args, 'max_credits', None) is not None:
            gflow_args.extend(['--max-credits', str(args.max_credits)])
        return gflow_args

    preview_args = _build_args(out_dir / '.gflow-staging')
    if getattr(args, 'dry_run', False):
        return {
            'status': 'dry_run',
            'mode': mode,
            'model': args.model,
            'aspect': args.aspect,
            'count': args.count,
            'out': str(out_dir),
            'cli_path': str(cli_path) if cli_path else None,
            'command': [str(cli_path or 'gflow')] + preview_args,
            'normalize': bool(getattr(args, 'normalize', False)),
            'input_frame_qc': frame_qc['frames'],
            'prompt_guard': {
                'status': guard_res['status'],
                'blockers': guard_res['blockers'],
                'warnings': guard_res['warnings'],
                'forced': bool(force and guard_res['blockers']),
                **({'knowledge_review': guard_res['knowledge_review']} if 'knowledge_review' in guard_res else {}),
                **({'prompt_optimization': guard_res['prompt_optimization']} if 'prompt_optimization' in guard_res else {}),
            },
            'warnings': list(dict.fromkeys(
                _model_warnings(args.model) + _proxy_status(env)['warnings'] + frame_qc['warnings']
                + _prompt_hygiene_warnings(args.prompt, refs, is_video=True)
                + guard_res['blockers'] + guard_res['warnings']
            )),
        }

    cli_path = _require_cli(getattr(args, 'cli', None))
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = _sanitize_stem(getattr(args, 'name', None), f'flow-{mode}-{int(time.time())}')
    lock_path, lock_payload = _create_attempt_lock(out_dir, mode, args.model, args.prompt)
    try:
        with tempfile.TemporaryDirectory(prefix='.gflow-vid-', dir=out_dir) as temp:
            staged_dir = Path(temp)
            proc = _run_gflow(cli_path, _build_args(staged_dir), env=env, timeout=900)
            payload = _parse_json_output(proc.stdout)
            staged_files = _collect_staged_files(payload, staged_dir, editor.VIDEO_EXT)
            if not staged_files:
                raise ValueError('gflow completed without producing any video file')
            flow_meta = _extract_flow_meta(payload)
            outputs = []
            for idx, staged_file in enumerate(staged_files, 1):
                suffix = staged_file.suffix.lower() or '.mp4'
                filename = f'{stem}{suffix}' if len(staged_files) == 1 else f'{stem}-{idx}{suffix}'
                rec = write_provenance(
                    staged_file,
                    out_dir / filename,
                    expected_kind='video',
                    generation_mode=mode,
                    model=args.model,
                    prompt=args.prompt,
                    review_note=getattr(args, 'review_note', None),
                    aspect=args.aspect,
                    flow_meta=flow_meta,
                    source_frames=source_frames,
                )
                if getattr(args, 'normalize', False):
                    target_fps = int(getattr(args, 'target_fps', 30) or 30)
                    norm_path = out_dir / 'normalized' / f'{Path(rec["media"]).stem}-cfr{target_fps}fps.mp4'
                    norm_res = media_prep.normalize_media(rec['media'], norm_path, fps=target_fps)
                    norm_prov = write_provenance(
                        None,
                        norm_res['output'],
                        expected_kind='video',
                        generation_mode=mode,
                        model=args.model,
                        prompt=args.prompt,
                        review_note=getattr(args, 'review_note', None),
                        aspect=args.aspect,
                        flow_meta=flow_meta,
                        source_frames=source_frames,
                        normalized_from=rec['media'],
                    )
                    rec['normalized'] = norm_prov
                outputs.append(rec)
        _finish_attempt_lock(lock_path, lock_payload, status='succeeded')
    except BaseException as exc:
        _finish_attempt_lock(lock_path, lock_payload, status='failed', detail=exc)
        raise

    return {
        'status': 'passed',
        'mode': mode,
        'model': args.model,
        'aspect': args.aspect,
        'attempt_lock': str(lock_path),
        'outputs': outputs,
        'input_frame_qc': frame_qc['frames'],
        'prompt_guard': {
            'status': guard_res['status'],
            'blockers': guard_res['blockers'],
            'warnings': guard_res['warnings'],
            'forced': bool(force and guard_res['blockers']),
            **({'knowledge_review': guard_res['knowledge_review']} if 'knowledge_review' in guard_res else {}),
            **({'prompt_optimization': guard_res['prompt_optimization']} if 'prompt_optimization' in guard_res else {}),
        },
        'warnings': list(dict.fromkeys(
            _model_warnings(args.model) + _proxy_status(env)['warnings'] + frame_qc['warnings']
            + _prompt_hygiene_warnings(args.prompt, refs, is_video=True)
            + guard_res['blockers'] + guard_res['warnings']
        )),
    }


def _extract_png_frame(video_path, ts, out_png):
    out_png.parent.mkdir(parents=True, exist_ok=True)
    editor.run([
        editor.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-ss', f'{ts:.6f}', '-i', str(video_path),
        '-frames:v', '1', '-map_metadata', '-1', str(out_png),
    ], timeout=120)
    info = editor.probe(out_png)
    if info.get('kind') != 'image':
        raise ValueError(f'Extracted frame is not a valid image: {out_png}')
    return {'path': str(out_png), 'time': ts, 'probe': info}


def cmd_lint(args):
    """Lint generation prompt for pollution/costume/crowd issues and optionally validate cast bible + blocking."""
    refs = [_validate_image_ref(r, '--ref') for r in (getattr(args, 'ref', None) or [])]
    strict_richness = bool(getattr(args, 'strict_richness', False))
    is_video = bool(getattr(args, 'is_video', False))
    prompt_warnings = (
        prompt_guard.lint_prompt(args.prompt, refs=refs, is_video=is_video, strict_richness=strict_richness)
        if getattr(args, 'prompt', None)
        else []
    )
    board_res = None
    shots_list = []
    genre = getattr(args, 'genre', None)
    if getattr(args, 'cast_bible', None) or getattr(args, 'shots', None):
        import prompt_craft
        bible = editor.read_json(args.cast_bible) if getattr(args, 'cast_bible', None) else {}
        shots_payload = editor.read_json(args.shots) if getattr(args, 'shots', None) else []
        shots_list = shots_payload.get('shots', shots_payload) if isinstance(shots_payload, dict) else shots_payload
        wf_mode = getattr(args, 'workflow_mode', None) or (shots_payload.get('workflow_mode') if isinstance(shots_payload, dict) else None)
        genre = genre or (shots_payload.get('genre') if isinstance(shots_payload, dict) else None)
        guard_genre, guard_wf = prompt_craft._guard_genre_and_workflow(genre, wf_mode)
        board_res = prompt_guard.validate_cast_and_blocking(
            bible, shots_list, workflow_mode=guard_wf, genre=guard_genre, strict_richness=strict_richness,
        )
    import knowledge_router
    import prompt_optimizer
    kr = knowledge_router.route_knowledge(
        genre=genre,
        prompt=getattr(args, 'prompt', None),
        shots=shots_list if shots_list else None,
        refs=refs,
        stage='storyboard' if shots_list else 'prompt',
    )
    opt_embed = None
    opt_warnings = []
    if getattr(args, 'prompt', None):
        an = prompt_optimizer.analyze_prompt(
            args.prompt, is_video=is_video, genre=genre, refs=refs,
        )
        opt_embed = prompt_optimizer.summarize_optimization_for_embed(an)
        opt_warnings = list(an.get('warnings') or [])
    status = board_res['status'] if board_res is not None else 'passed'
    errors = list(board_res['errors']) if board_res is not None else []
    warnings = list(dict.fromkeys(
        prompt_warnings
        + (list(board_res['warnings']) if board_res is not None else [])
        + list(kr.get('warnings') or [])
        + opt_warnings
    ))
    res = {
        'status': status,
        'errors': errors,
        'warnings': warnings,
        'prompt_warnings': prompt_warnings,
        'cast_blocking': board_res,
        'knowledge_review': kr,
        'prompt_optimization': opt_embed,
    }
    if getattr(args, 'prompt', None) and is_video:
        res['richness'] = prompt_guard.score_video_prompt_richness(args.prompt)
    return res


def cmd_bridge(args):
    out_dir = runtime_paths.external_directory(args.out, '--out')
    from_path = Path(args.from_video).expanduser().resolve()
    from_info = editor.probe(from_path)
    if from_info.get('kind') != 'video' or from_info.get('duration', 0) <= 0:
        raise ValueError(f'--from-video must be a readable video with positive duration: {from_path}')

    from_dur = float(from_info['duration'])
    from_time = args.from_time
    if from_time is None:
        from_time = max(0.0, round(from_dur - 0.15, 3))
    else:
        from_time = float(editor.number(from_time, '--from-time', 0, from_dur))

    inferred_aspect = '16:9' if from_info.get('width', 0) >= from_info.get('height', 0) else '9:16'
    aspect = args.aspect or inferred_aspect

    stem = _sanitize_stem(getattr(args, 'name', None), 'bridge')
    frames_dir = out_dir / 'frames'
    start_frame = _extract_png_frame(from_path, from_time, frames_dir / f'{stem}-start.png')
    extracted = {'start': start_frame}
    source_frames = [{'role': 'start', 'video': str(from_path), 'time': from_time, 'image': start_frame['path']}]

    end_frame_path = None
    if getattr(args, 'to_video', None):
        to_path = Path(args.to_video).expanduser().resolve()
        to_info = editor.probe(to_path)
        if to_info.get('kind') != 'video' or to_info.get('duration', 0) <= 0:
            raise ValueError(f'--to-video must be a readable video with positive duration: {to_path}')
        to_dur = float(to_info['duration'])
        to_time = args.to_time
        if to_time is None:
            to_time = round(min(0.15, to_dur * 0.5), 3)
        else:
            to_time = float(editor.number(to_time, '--to-time', 0, to_dur))
        end_frame = _extract_png_frame(to_path, to_time, frames_dir / f'{stem}-end.png')
        extracted['end'] = end_frame
        end_frame_path = end_frame['path']
        source_frames.append({'role': 'end', 'video': str(to_path), 'time': to_time, 'image': end_frame_path})

    if not getattr(args, 'prompt', None):
        return {
            'status': 'frames_extracted',
            'inferred_aspect': inferred_aspect,
            'aspect': aspect,
            'frames': extracted,
            'note': 'Pass --prompt to generate an i2v transition clip from these extracted frames.',
        }

    video_args = argparse.Namespace(
        prompt=args.prompt,
        out=str(out_dir),
        mode='i2v',
        name=stem,
        initial_frame=start_frame['path'],
        end_frame=end_frame_path,
        ref=None,
        model=args.model,
        aspect=aspect,
        duration=getattr(args, 'duration', None),
        resolution=getattr(args, 'resolution', None),
        count=1,
        max_credits=getattr(args, 'max_credits', None),
        project=getattr(args, 'project', None),
        profile=getattr(args, 'profile', None),
        browser_visibility=getattr(args, 'browser_visibility', None),
        normalize=bool(getattr(args, 'normalize', False)),
        target_fps=getattr(args, 'target_fps', 30),
        review_note=getattr(args, 'review_note', None),
        dry_run=bool(getattr(args, 'dry_run', False)),
        cli=getattr(args, 'cli', None),
    )
    video_res = cmd_video(video_args, source_frames=source_frames)
    return {
        **video_res,
        'inferred_aspect': inferred_aspect,
        'frames': extracted,
    }


def _add_common_gen_flags(parser):
    parser.add_argument('--out', required=True, help='External output directory outside engine/Skills')
    parser.add_argument('--name', help='Optional base filename stem for placed media')
    parser.add_argument('--project', help='Existing Google Flow project ID')
    parser.add_argument('--profile', help='gflow auth profile name')
    parser.add_argument('--browser-visibility', choices=('auto', 'headless', 'headed'))
    parser.add_argument('--review-note', help='Optional review note recorded in .provenance.json')
    parser.add_argument('--dry-run', action='store_true', help='Validate inputs and print command without calling Flow')
    parser.add_argument('--cli', help='Optional explicit absolute path to gflow executable')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_status = sub.add_parser('status', help='Check gflow-cli discovery, version, and proxy configuration')
    p_status.add_argument('--cli', help='Optional explicit absolute path to gflow executable')
    p_status.add_argument('--live', action='store_true', help='Also run `gflow auth list` and `gflow doctor`')
    p_status.add_argument('--profile', help='Optional gflow profile name for live doctor')

    p_credits = sub.add_parser('credits', help='Read Flow Veo credit balance via gflow-cli')
    p_credits.add_argument('--cli')
    p_credits.add_argument('--profile')
    p_credits.add_argument('--all', action='store_true', help='Query all authenticated profiles')
    p_credits.add_argument('--refresh', action='store_true')

    p_models = sub.add_parser('models', help='List gflow supported image/video models and retirement advisories')
    p_models.add_argument('--cli')

    p_img = sub.add_parser('image', help='Generate B-roll/reference image via gflow image t2i/i2i + provenance')
    p_img.add_argument('--prompt', required=True)
    p_img.add_argument('--ref', action='append', default=[], help='Optional reference image path (switches to i2i)')
    p_img.add_argument('--model', choices=IMAGE_MODELS, default='nano2')
    p_img.add_argument('--aspect', choices=IMAGE_ASPECTS, default='16:9')
    p_img.add_argument('--count', type=int, choices=range(1, 5), default=1)
    _add_common_gen_flags(p_img)

    p_vid = sub.add_parser('video', help='Generate B-roll video via gflow video t2v/i2v/r2v + optional CFR normalize')
    p_vid.add_argument('--prompt', required=True)
    p_vid.add_argument('--mode', choices=('auto', 't2v', 'i2v', 'r2v'), default='auto')
    p_vid.add_argument('--initial-frame')
    p_vid.add_argument('--end-frame')
    p_vid.add_argument('--ref', action='append', default=[])
    p_vid.add_argument('--model', choices=VIDEO_MODELS, default='veo-lite')
    p_vid.add_argument('--aspect', choices=VIDEO_ASPECTS, default='16:9')
    p_vid.add_argument('--duration', type=int, choices=range(3, 16))
    p_vid.add_argument('--resolution', choices=('360p', '720p'))
    p_vid.add_argument('--count', type=int, choices=range(1, 5), default=1)
    p_vid.add_argument('--max-credits', type=int)
    p_vid.add_argument('--normalize', action='store_true', help='Normalize output to CFR H.264/AAC for FilmCraft')
    p_vid.add_argument('--target-fps', type=int, default=30)
    p_vid.add_argument('--force', action='store_true', help='Override prompt_guard hard blockers before generation')
    _add_common_gen_flags(p_vid)

    p_br = sub.add_parser('bridge', help='Extract clean frame(s) from local video and optionally generate i2v bridge')
    p_br.add_argument('--from-video', required=True)
    p_br.add_argument('--from-time', type=float)
    p_br.add_argument('--to-video')
    p_br.add_argument('--to-time', type=float)
    p_br.add_argument('--prompt', help='Optional motion prompt; omit to extract frames only ($0 cost)')
    p_br.add_argument('--model', choices=VIDEO_MODELS, default='veo-lite')
    p_br.add_argument('--aspect', choices=VIDEO_ASPECTS)
    p_br.add_argument('--duration', type=int, choices=range(3, 16))
    p_br.add_argument('--resolution', choices=('360p', '720p'))
    p_br.add_argument('--max-credits', type=int)
    p_br.add_argument('--normalize', action='store_true')
    p_br.add_argument('--target-fps', type=int, default=30)
    _add_common_gen_flags(p_br)

    p_lint = sub.add_parser('lint', help='Lint prompt hygiene, pink-elephant pollution, cast bible, and spatial blocking')
    p_lint.add_argument('--prompt', help='Generation prompt text to lint')
    p_lint.add_argument('--ref', action='append', default=[], help='Reference image paths bound to the prompt')
    p_lint.add_argument('--is-video', action='store_true', help='Lint as video prompt')
    p_lint.add_argument('--strict-richness', action='store_true', help='Warn when a video prompt lacks 6-dimension director detail')
    p_lint.add_argument('--cast-bible', help='Optional cast-bible.json path')
    p_lint.add_argument('--shots', help='Optional shots JSON path (list or {"shots": [...]})')
    p_lint.add_argument('--workflow-mode', choices=prompt_guard.WORKFLOW_MODES, help='Workflow mode override')
    p_lint.add_argument(
        '--genre',
        choices=tuple(sorted(prompt_guard.GENRE_TO_WORKFLOW_MODE)) + ('mixed_media', 'mixed-media', 'mixedmedia'),
        help='Target genre',
    )

    args = parser.parse_args()
    try:
        dispatch = {
            'status': cmd_status,
            'credits': cmd_credits,
            'models': cmd_models,
            'lint': cmd_lint,
            'image': cmd_image,
            'video': cmd_video,
            'bridge': cmd_bridge,
        }
        result = dispatch[args.command](args)
        editor.emit(result)
        return 2 if isinstance(result, dict) and result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        editor.emit({'status': 'failed', 'error': str(exc)})
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
