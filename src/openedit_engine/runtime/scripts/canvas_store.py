#!/usr/bin/env python3
"""Lightweight multi-project visual canvas store and direct API generation bridge.

Each project lives in its own isolated folder containing ``canvas.json`` and ``assets/``.
The user views results, switches versions, approves clips, and manages API providers;
the Agent creates/updates nodes via ``openedit canvas upsert`` or generates straight
from configured BYOK providers via ``openedit canvas generate``.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import media_providers
import runtime_common

PROJECTS_DIRNAME = 'canvas-projects'
INDEX_FILE = 'index.json'
CANVAS_FILE = 'canvas.json'
_SAFE_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,60}$')
_VALID_KINDS = ('asset', 'prompt', 'image', 'video')
_VALID_STATUSES = ('ready', 'generating', 'error')
_ALLOWED_MEDIA_SUFFIXES = {
    '.png', '.jpg', '.jpeg', '.webp', '.gif',
    '.mp4', '.mov', '.webm', '.mkv',
    '.mp3', '.wav', '.m4a', '.aac',
}

_COLUMN_X = {
    'asset': 60,
    'prompt': 400,
    'image': 720,
    'video': 1060,
}
_ROW_GAP = {
    'asset': 270,
    'prompt': 170,
    'image': 270,
    'video': 290,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _slugify_id(raw: str, prefix: str = 'proj') -> str:
    text = str(raw or '').strip()
    if not text:
        raise ValueError('ID/title must not be empty')
    ascii_part = re.sub(r'[^a-z0-9_-]+', '-', text.lower()).strip('-_')
    if ascii_part and _SAFE_ID_RE.match(ascii_part):
        return ascii_part[:60]
    digest = hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]
    if ascii_part:
        head = re.sub(r'^[^a-z0-9]+', '', ascii_part)[:40].rstrip('-_')
        if head:
            return f'{head}-{digest}'
    return f'{prefix}-{digest}'


def _validate_project_id(raw: str) -> str:
    pid = str(raw or '').strip().lower()
    if not _SAFE_ID_RE.match(pid):
        raise ValueError(f'Invalid project id: {raw!r}')
    return pid


def _validate_node_id(raw: str) -> str:
    nid = str(raw or '').strip()
    if not nid or len(nid) > 80 or not re.match(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$', nid):
        raise ValueError(f'Invalid node id: {raw!r}')
    return nid


def projects_root(engine_dir=None) -> Path:
    return media_providers._engine_dir(engine_dir) / PROJECTS_DIRNAME


def _index_path(engine_dir=None) -> Path:
    return projects_root(engine_dir) / INDEX_FILE


def _load_index(engine_dir=None) -> dict[str, Any]:
    path = _index_path(engine_dir)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('projects'), dict):
                return {
                    'version': 1,
                    'active_project_id': data.get('active_project_id'),
                    'projects': dict(data['projects']),
                }
        except (OSError, ValueError):
            pass
    return {'version': 1, 'active_project_id': None, 'projects': {}}


def _save_index(index: dict[str, Any], engine_dir=None) -> Path:
    path = _index_path(engine_dir)
    runtime_common.write_json_atomic(path, index)
    return path


def _empty_canvas(project_id: str, title: str, *, genre: str | None = None, style_profile: str | None = None) -> dict[str, Any]:
    now = _now_iso()
    doc: dict[str, Any] = {
        'version': 1,
        'project_id': project_id,
        'title': title,
        'updated_at': now,
        'nodes': [],
        'edges': [],
    }
    if genre:
        doc['genre'] = genre
    if style_profile:
        doc['style_profile'] = style_profile
    return doc


def _canvas_path(project_dir: Path) -> Path:
    return project_dir / CANVAS_FILE


def _read_raw_canvas(project_record: dict[str, Any]) -> dict[str, Any]:
    pdir = Path(project_record['dir'])
    cpath = _canvas_path(pdir)
    if cpath.is_file():
        try:
            doc = json.loads(cpath.read_text(encoding='utf-8'))
            if isinstance(doc, dict):
                doc.setdefault('version', 1)
                doc.setdefault('project_id', project_record['id'])
                doc.setdefault('title', project_record.get('title') or project_record['id'])
                doc.setdefault('updated_at', project_record.get('updated_at') or _now_iso())
                doc.setdefault('nodes', [])
                doc.setdefault('edges', [])
                return doc
        except (OSError, ValueError):
            pass
    return _empty_canvas(project_record['id'], project_record.get('title') or project_record['id'])


def _save_canvas(project_record: dict[str, Any], doc: dict[str, Any], index: dict[str, Any], engine_dir=None) -> None:
    now = _now_iso()
    doc['updated_at'] = now
    pdir = Path(project_record['dir'])
    pdir.mkdir(parents=True, exist_ok=True)
    runtime_common.write_json_atomic(_canvas_path(pdir), doc)
    project_record['updated_at'] = now
    index['projects'][project_record['id']] = project_record
    index['active_project_id'] = project_record['id']
    _save_index(index, engine_dir)


def _active_take(node: dict[str, Any]) -> dict[str, Any] | None:
    takes = node.get('takes') or []
    if not takes:
        return None
    idx = node.get('active_take', len(takes) - 1)
    try:
        idx = int(idx)
    except (TypeError, ValueError):
        idx = len(takes) - 1
    idx = max(0, min(idx, len(takes) - 1))
    return takes[idx]


def _annotate_canvas(doc: dict[str, Any]) -> dict[str, Any]:
    out_nodes = []
    for node in (doc.get('nodes') or []):
        item = dict(node)
        takes = []
        for take in (node.get('takes') or []):
            t = dict(take)
            lp = str(t.get('local_path') or '').strip()
            t['exists'] = bool(lp and Path(lp).is_file())
            takes.append(t)
        item['takes'] = takes
        if takes:
            try:
                cur = int(item.get('active_take', len(takes) - 1))
            except (TypeError, ValueError):
                cur = len(takes) - 1
            item['active_take'] = max(0, min(cur, len(takes) - 1))
        else:
            item['active_take'] = 0
        out_nodes.append(item)
    return {
        **doc,
        'nodes': out_nodes,
        'edges': list(doc.get('edges') or []),
    }


def _summarize_project(record: dict[str, Any]) -> dict[str, Any]:
    doc = _read_raw_canvas(record)
    nodes = doc.get('nodes') or []
    asset_count = 0
    image_count = 0
    video_count = 0
    approved_count = 0
    total_duration = 0.0
    preview_path = None
    for node in nodes:
        kind = node.get('kind') or 'asset'
        if kind == 'asset':
            asset_count += 1
        elif kind == 'image':
            image_count += 1
        elif kind == 'video':
            video_count += 1
        if node.get('approved'):
            approved_count += 1
        take = _active_take(node)
        if take:
            if kind == 'video' and take.get('duration'):
                try:
                    total_duration += float(take['duration'])
                except (TypeError, ValueError):
                    pass
            if not preview_path and kind in ('image', 'asset') and take.get('local_path') and Path(take['local_path']).is_file():
                preview_path = take['local_path']
    return {
        **record,
        'node_count': len(nodes),
        'asset_count': asset_count,
        'image_count': image_count,
        'video_count': video_count,
        'approved_count': approved_count,
        'total_duration': round(total_duration, 2),
        'preview_path': preview_path,
        'updated_at': doc.get('updated_at') or record.get('updated_at') or '',
    }


def list_projects(engine_dir=None) -> dict[str, Any]:
    index = _load_index(engine_dir)
    items = [_summarize_project(rec) for rec in index['projects'].values() if isinstance(rec, dict) and rec.get('id')]
    items.sort(key=lambda r: (str(r.get('updated_at') or ''), str(r.get('id') or '')), reverse=True)
    active = index.get('active_project_id')
    if active not in index['projects']:
        active = items[0]['id'] if items else None
    return {
        'active_project_id': active,
        'projects': items,
    }


def create_project(
    title: str,
    *,
    project_id: str | None = None,
    project_dir: str | Path | None = None,
    genre: str | None = None,
    style_profile: str | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    clean_title = str(title or '').strip()
    if not clean_title:
        raise ValueError('Project title must not be empty')
    norm_genre = str(genre).strip().lower() if genre and str(genre).strip() else None
    norm_profile = str(style_profile).strip() if style_profile and str(style_profile).strip() else None
    action_card = None
    if norm_genre:
        import prompt_craft
        wf = prompt_craft.recommend_workflow(norm_genre)
        action_card = wf.get('action_card')
        if not norm_profile:
            norm_profile = wf.get('style_profile')
    if norm_profile:
        import style_profiles
        if norm_profile not in style_profiles.STYLE_PROFILES:
            raise ValueError(f'Unknown style_profile: {norm_profile!r}')
        if action_card is None:
            action_card = style_profiles.profile_action_card(norm_profile)
    index = _load_index(engine_dir)
    if project_id:
        pid = _validate_project_id(project_id)
    else:
        base_id = _slugify_id(clean_title)
        pid = base_id
        if pid in index['projects']:
            suffix = hashlib.sha1(f'{clean_title}:{_now_iso()}:{len(index["projects"])}'.encode('utf-8')).hexdigest()[:6]
            pid = f'{base_id[:52]}-{suffix}'

    if pid in index['projects']:
        record = index['projects'][pid]
        doc = _annotate_canvas(_read_raw_canvas(record))
        index['active_project_id'] = pid
        _save_index(index, engine_dir)
        out_existing: dict[str, Any] = {'project': _summarize_project(record), 'canvas': doc, 'created': False}
        if action_card is not None:
            out_existing['action_card'] = action_card
        return out_existing

    root = projects_root(engine_dir).resolve()
    if project_dir is not None and str(project_dir).strip():
        target_dir = Path(os.path.expandvars(str(project_dir))).expanduser().resolve()
        managed = False
    else:
        target_dir = (root / pid).resolve()
        managed = True

    (target_dir / 'assets').mkdir(parents=True, exist_ok=True)
    now = _now_iso()
    record: dict[str, Any] = {
        'id': pid,
        'title': clean_title,
        'dir': str(target_dir),
        'managed': managed,
        'created_at': now,
        'updated_at': now,
    }
    if norm_genre:
        record['genre'] = norm_genre
    if norm_profile:
        record['style_profile'] = norm_profile
    doc = _empty_canvas(pid, clean_title, genre=norm_genre, style_profile=norm_profile)
    if _canvas_path(target_dir).is_file():
        doc = _read_raw_canvas(record)
        doc['title'] = clean_title
        if norm_genre:
            doc['genre'] = norm_genre
        if norm_profile:
            doc['style_profile'] = norm_profile
    _save_canvas(record, doc, index, engine_dir)
    out_created: dict[str, Any] = {'project': _summarize_project(record), 'canvas': _annotate_canvas(doc), 'created': True}
    if action_card is not None:
        out_created['action_card'] = action_card
    return out_created


def _get_project_record(project_id: str, engine_dir=None) -> tuple[dict[str, Any], dict[str, Any]]:
    pid = _validate_project_id(project_id)
    index = _load_index(engine_dir)
    record = index['projects'].get(pid)
    if not record:
        raise KeyError(f'Unknown project: {pid}')
    return index, record


def delete_project(project_id: str, *, purge_files: bool = False, engine_dir=None) -> dict[str, Any]:
    index, record = _get_project_record(project_id, engine_dir)
    pid = record['id']
    pdir = Path(record['dir']).resolve()
    root = projects_root(engine_dir).resolve()
    removed_files = False
    if purge_files and record.get('managed'):
        try:
            is_inside = pdir.is_relative_to(root) and pdir != root
        except AttributeError:
            is_inside = str(pdir).startswith(str(root) + os.sep)
        if is_inside and pdir.is_dir():
            shutil.rmtree(pdir)
            removed_files = True
    index['projects'].pop(pid, None)
    if index.get('active_project_id') == pid:
        remaining = sorted(
            index['projects'].values(),
            key=lambda r: str(r.get('updated_at') or ''),
            reverse=True,
        )
        index['active_project_id'] = remaining[0]['id'] if remaining else None
    _save_index(index, engine_dir)
    return {
        'deleted': pid,
        'removed_files': removed_files,
        'active_project_id': index.get('active_project_id'),
    }


def load_canvas(project_id: str, *, engine_dir=None) -> dict[str, Any]:
    _, record = _get_project_record(project_id, engine_dir)
    doc = _read_raw_canvas(record)
    return {
        'project': _summarize_project(record),
        'canvas': _annotate_canvas(doc),
    }


def resolve_authorized_media_path(project_id: str, target_path: str | Path, *, engine_dir=None) -> Path:
    _, record = _get_project_record(project_id, engine_dir)
    pdir = Path(record['dir']).resolve()
    resolved = Path(target_path).expanduser().resolve()
    if resolved.suffix.lower() not in _ALLOWED_MEDIA_SUFFIXES:
        raise PermissionError(f'Unsupported media extension: {resolved.suffix}')
    if not resolved.is_file():
        raise FileNotFoundError(f'Media file not found: {resolved}')
    try:
        inside_project = resolved.is_relative_to(pdir)
    except AttributeError:
        inside_project = str(resolved).startswith(str(pdir) + os.sep)
    if inside_project:
        return resolved

    doc = _read_raw_canvas(record)
    for node in (doc.get('nodes') or []):
        for take in (node.get('takes') or []):
            lp = str(take.get('local_path') or '').strip()
            if not lp:
                continue
            try:
                if Path(lp).resolve() == resolved:
                    return resolved
            except OSError:
                continue
    raise PermissionError(f'Path is not authorized for project {project_id}: {resolved}')


def _next_column_position(nodes: list[dict[str, Any]], kind: str) -> dict[str, float]:
    col_x = _COLUMN_X.get(kind, _COLUMN_X['asset'])
    gap = _ROW_GAP.get(kind, 270)
    col_ys = []
    for n in nodes:
        if (n.get('kind') or 'asset') == kind:
            pos = n.get('position') or {}
            try:
                col_ys.append(float(pos.get('y', 60)))
            except (TypeError, ValueError):
                pass
    next_y = (max(col_ys) + gap) if col_ys else 60.0
    return {'x': float(col_x), 'y': float(next_y)}


def upsert_node(
    project_id: str,
    node_id: str,
    *,
    kind: str = 'asset',
    title: str | None = None,
    source: str | None = None,
    prompt: str | None = None,
    model: str | None = None,
    status: str = 'ready',
    file_path: str | None = None,
    remote_url: str | None = None,
    connect_from: list[str] | None = None,
    edge_label: str | None = None,
    duration: float | None = None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    cfr: bool | None = None,
    approved: bool | None = None,
    cost: str | None = None,
    error: str | None = None,
    project_title: str | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    pid = _validate_project_id(project_id)
    nid = _validate_node_id(node_id)
    if kind not in _VALID_KINDS:
        raise ValueError(f'Invalid node kind: {kind!r}')
    if status not in _VALID_STATUSES:
        raise ValueError(f'Invalid node status: {status!r}')

    index = _load_index(engine_dir)
    if pid not in index['projects']:
        create_project(project_title or pid, project_id=pid, engine_dir=engine_dir)
        index = _load_index(engine_dir)
    record = index['projects'][pid]
    doc = _read_raw_canvas(record)
    nodes: list[dict[str, Any]] = list(doc.get('nodes') or [])
    edges: list[dict[str, Any]] = list(doc.get('edges') or [])

    node = next((n for n in nodes if n.get('id') == nid), None)
    now = _now_iso()
    if node is None:
        node = {
            'id': nid,
            'kind': kind,
            'title': title or nid,
            'source': source or '',
            'prompt': prompt or '',
            'model': model or '',
            'status': status,
            'approved': bool(approved) if approved is not None else False,
            'position': _next_column_position(nodes, kind),
            'takes': [],
            'active_take': 0,
            'error': error or '',
            'updated_at': now,
        }
        nodes.append(node)
    else:
        if kind and not node.get('kind'):
            node['kind'] = kind
        elif kind and kind != node.get('kind'):
            node['kind'] = kind
        if title is not None:
            node['title'] = title
        if source is not None:
            node['source'] = source
        if prompt is not None:
            node['prompt'] = prompt
        if model is not None:
            node['model'] = model
        if status is not None:
            node['status'] = status
        if approved is not None:
            node['approved'] = bool(approved)
        if error is not None:
            node['error'] = error
        node['updated_at'] = now

    norm_local = str(Path(file_path).expanduser().resolve()) if file_path else ''
    norm_remote = str(remote_url or '').strip()
    if norm_local or norm_remote:
        takes = list(node.get('takes') or [])
        existing_idx = None
        for idx, t in enumerate(takes):
            if (norm_local and t.get('local_path') == norm_local) or (norm_remote and not norm_local and t.get('remote_url') == norm_remote):
                existing_idx = idx
                break
        take_data: dict[str, Any] = {
            'local_path': norm_local or None,
            'remote_url': norm_remote or None,
            'source': source if source is not None else (node.get('source') or ''),
            'model': model if model is not None else (node.get('model') or ''),
            'prompt': prompt if prompt is not None else (node.get('prompt') or ''),
            'duration': float(duration) if duration is not None else None,
            'resolution': resolution,
            'aspect_ratio': aspect_ratio,
            'cfr': bool(cfr) if cfr is not None else None,
            'cost': cost,
            'created_at': now,
        }
        if existing_idx is not None:
            merged = {**takes[existing_idx]}
            for k, v in take_data.items():
                if v is not None and v != '':
                    merged[k] = v
            takes[existing_idx] = merged
            node['active_take'] = existing_idx
        else:
            takes.append(take_data)
            node['active_take'] = len(takes) - 1
        node['takes'] = takes

    if connect_from:
        existing_keys = {(e.get('source'), e.get('target')) for e in edges}
        for src in connect_from:
            src_id = _validate_node_id(src)
            if src_id == nid:
                continue
            if (src_id, nid) not in existing_keys:
                edges.append({
                    'id': f'{src_id}->{nid}',
                    'source': src_id,
                    'target': nid,
                    'label': edge_label or '',
                })
                existing_keys.add((src_id, nid))

    doc['nodes'] = nodes
    doc['edges'] = edges
    _save_canvas(record, doc, index, engine_dir)
    return {'project': _summarize_project(record), 'node': _annotate_canvas(doc)['nodes'][nodes.index(node)]}


def update_node(
    project_id: str,
    node_id: str,
    *,
    approved: bool | None = None,
    active_take: int | None = None,
    x: float | None = None,
    y: float | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    index, record = _get_project_record(project_id, engine_dir)
    nid = _validate_node_id(node_id)
    doc = _read_raw_canvas(record)
    nodes = list(doc.get('nodes') or [])
    node = next((n for n in nodes if n.get('id') == nid), None)
    if node is None:
        raise KeyError(f'Unknown node {nid!r} in project {project_id!r}')
    if approved is not None:
        node['approved'] = bool(approved)
    if active_take is not None:
        takes = node.get('takes') or []
        if takes:
            node['active_take'] = max(0, min(int(active_take), len(takes) - 1))
        else:
            node['active_take'] = 0
    if x is not None or y is not None:
        pos = dict(node.get('position') or {'x': 60.0, 'y': 60.0})
        if x is not None:
            pos['x'] = round(float(x), 1)
        if y is not None:
            pos['y'] = round(float(y), 1)
        node['position'] = pos
    node['updated_at'] = _now_iso()
    doc['nodes'] = nodes
    _save_canvas(record, doc, index, engine_dir)
    annotated = _annotate_canvas(doc)
    out_node = next(n for n in annotated['nodes'] if n.get('id') == nid)
    return {'project': _summarize_project(record), 'node': out_node}


def generate_to_canvas(
    project_id: str,
    node_id: str,
    *,
    provider_id: str,
    model_id: str,
    offering_key: str | None = None,
    kind: str = 'video',
    prompt: str = '',
    title: str | None = None,
    duration: float | None = None,
    resolution: str | None = None,
    aspect_ratio: str | None = None,
    ref_images: list[str] | None = None,
    style_images: list[str] | None = None,
    first_frame: str | None = None,
    last_frame: str | None = None,
    ref_videos: list[str] | None = None,
    ref_audios: list[str] | None = None,
    connect_from: list[str] | None = None,
    edge_label: str | None = None,
    idempotency_key: str | None = None,
    auto_cfr: bool = False,
    fps: int = 24,
    dry_run: bool = False,
    force: bool = False,
    project_title: str | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    if kind not in ('image', 'video'):
        raise ValueError(f'Invalid generation kind: {kind!r}')
    import prompt_guard
    guard_refs = list(ref_images or []) + list(style_images or [])
    guard_res = prompt_guard.lint_generation_blockers(
        prompt,
        refs=guard_refs,
        is_video=(kind == 'video'),
        model=model_id,
        duration=duration,
        has_initial_frame=bool(first_frame),
        has_end_frame=bool(last_frame),
    )
    guard_report = {
        'status': guard_res['status'],
        'blockers': guard_res['blockers'],
        'warnings': guard_res['warnings'],
        'forced': bool(force and guard_res['blockers']),
    }
    if guard_res['blockers'] and not dry_run and not force:
        raise ValueError(
            'Blocked generation due to prompt guard error(s): '
            + ' | '.join(guard_res['blockers'])
            + ' (fix prompt/refs or pass --force to override)'
        )
    prov_cfg, model_entry, offering = media_providers.resolve_model_offering(
        provider_id, model_id, offering_key, engine_dir=engine_dir,
    )
    params: dict[str, Any] = {}
    if duration is not None:
        params['duration'] = duration
    if resolution:
        params['resolution'] = resolution
    if aspect_ratio:
        params['aspect_ratio'] = aspect_ratio

    if dry_run:
        proto, ep, payload = media_providers.build_provider_payload(
            offering,
            prompt=prompt,
            params=params,
            ref_images=ref_images,
            style_images=style_images,
            first_frame=first_frame,
            last_frame=last_frame,
            ref_videos=ref_videos,
            ref_audios=ref_audios,
            idempotency_key=idempotency_key or 'dry-run',
        )
        return {
            'dry_run': True,
            'project': project_id,
            'node_id': node_id,
            'provider': provider_id,
            'model': model_entry['id'],
            'offering_key': offering['offering_key'],
            'protocol': proto,
            'endpoint': ep,
            'cost_estimate': media_providers.estimate_request_cost(offering, params),
            'prompt_guard': guard_report,
            'payload_preview': payload,
        }

    pid = _validate_project_id(project_id)
    index = _load_index(engine_dir)
    if pid not in index['projects']:
        create_project(project_title or pid, project_id=pid, engine_dir=engine_dir)
        index = _load_index(engine_dir)
    record = index['projects'][pid]
    assets_dir = Path(record['dir']).resolve() / 'assets'
    assets_dir.mkdir(parents=True, exist_ok=True)
    source_label = str(prov_cfg.get('name') or provider_id)

    proj_dir = Path(record['dir']).resolve()
    uploader_cfg = media_providers.load_config(engine_dir).get('uploader')

    def _stage_ref_url(item: str | None) -> str | None:
        if item is None:
            return None
        raw = str(item).strip()
        if not raw:
            return None
        if raw.startswith(('https://', 'http://')):
            return raw
        return media_providers.stage_reference_media(
            raw,
            project_dir=proj_dir,
            uploader_config=uploader_cfg,
        )['url']

    def _stage_ref_list(items: list[str] | None) -> list[str] | None:
        if not items:
            return items
        return [u for u in (_stage_ref_url(it) for it in items) if u]

    staged_ref_images = _stage_ref_list(ref_images)
    staged_style_images = _stage_ref_list(style_images)
    staged_first_frame = _stage_ref_url(first_frame)
    staged_last_frame = _stage_ref_url(last_frame)
    staged_ref_videos = _stage_ref_list(ref_videos)
    staged_ref_audios = _stage_ref_list(ref_audios)

    upsert_node(
        pid,
        node_id,
        kind=kind,
        title=title or node_id,
        source=source_label,
        prompt=prompt,
        model=model_entry['id'],
        status='generating',
        connect_from=connect_from,
        edge_label=edge_label,
        error='',
        project_title=project_title,
        engine_dir=engine_dir,
    )

    try:
        gen_res = media_providers.execute_generation(
            prov_cfg,
            offering,
            kind=kind,
            prompt=prompt,
            out_dir=assets_dir,
            params=params,
            ref_images=staged_ref_images,
            style_images=staged_style_images,
            first_frame=staged_first_frame,
            last_frame=staged_last_frame,
            ref_videos=staged_ref_videos,
            ref_audios=staged_ref_audios,
            idempotency_key=idempotency_key,
        )
        final_path = gen_res['primary_path']
        cfr_applied = None
        if auto_cfr and kind == 'video':
            import media_prep
            src_p = Path(final_path).resolve()
            cfr_p = src_p.with_name(f'{src_p.stem}_cfr{int(fps)}.mp4')
            media_prep.normalize_media(src_p, cfr_p, fps=int(fps), codec='h264', crf=16, force=True)
            final_path = str(cfr_p)
            cfr_applied = True
        cost_obj = gen_res.get('cost_estimate') or {}
        cost_text = cost_obj.get('summary') or cost_obj.get('label') or (str(cost_obj['total']) if cost_obj.get('total') is not None else '')
        updated = upsert_node(
            pid,
            node_id,
            kind=kind,
            title=title,
            source=source_label,
            prompt=prompt,
            model=model_entry['id'],
            status='ready',
            file_path=final_path,
            remote_url=gen_res.get('remote_url'),
            connect_from=connect_from,
            edge_label=edge_label,
            duration=duration,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            cfr=cfr_applied,
            cost=cost_text or None,
            error='',
            engine_dir=engine_dir,
        )
        return {
            **updated,
            'prompt_guard': guard_report,
            'generation': gen_res,
        }
    except Exception as exc:
        upsert_node(
            pid,
            node_id,
            kind=kind,
            title=title,
            source=source_label,
            prompt=prompt,
            model=model_entry['id'],
            status='error',
            error=str(exc)[:600],
            engine_dir=engine_dir,
        )
        raise


def extract_frame_to_canvas(
    project_id: str,
    source_node_id: str,
    target_node_id: str,
    *,
    at_sec: float | None = None,
    tail_offset: float = 0.1,
    title: str | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    """Extract a tail or timestamp PNG frame from a canvas video node and link it onto the canvas (0 credits)."""
    import subprocess
    import runtime_core as core

    pid = _validate_project_id(project_id)
    src_nid = _validate_node_id(source_node_id)
    tgt_nid = _validate_node_id(target_node_id)
    _, record = _get_project_record(pid, engine_dir)
    doc = _read_raw_canvas(record)
    src_node = next((n for n in (doc.get('nodes') or []) if n.get('id') == src_nid), None)
    if src_node is None:
        raise KeyError(f'Unknown source node {src_nid!r} in project {pid!r}')
    take = _active_take(src_node)
    src_lp = str((take or {}).get('local_path') or '').strip()
    src_path = Path(src_lp).expanduser().resolve() if src_lp else None
    if src_path is None or not src_path.is_file():
        raise FileNotFoundError(f'Source video file missing for node {src_nid!r}: {src_lp!r}')

    info = core.probe(src_path)
    dur = float(info.get('duration') or (take or {}).get('duration') or 0.0)
    if at_sec is not None:
        ts = max(0.0, min(float(at_sec), max(0.0, dur - 0.02)) if dur > 0.02 else float(at_sec))
    else:
        ts = max(0.0, dur - max(0.02, float(tail_offset)))

    assets_dir = Path(record['dir']).resolve() / 'assets'
    assets_dir.mkdir(parents=True, exist_ok=True)
    out_png = assets_dir / f'{tgt_nid}.png'
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-ss', f'{ts:.3f}', '-i', str(src_path), '-frames:v', '1', str(out_png),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if proc.returncode != 0 or not out_png.is_file():
        raise RuntimeError(f'ffmpeg frame extraction failed ({proc.returncode}): {proc.stderr.strip()}')

    updated = upsert_node(
        pid,
        tgt_nid,
        kind='image',
        title=title or f'{src_nid} 截帧',
        source='截帧',
        file_path=str(out_png),
        connect_from=[src_nid],
        edge_label='截帧',
        engine_dir=engine_dir,
    )
    return {**updated, 'extracted_at_sec': round(ts, 3), 'output_path': str(out_png)}


def extract_voice_to_canvas(
    project_id: str,
    source_node_id: str,
    target_node_id: str,
    *,
    start: float = 0.0,
    duration: float = 4.0,
    title: str | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    """Extract a clean mono 48kHz WAV voice anchor from a canvas video/audio node for --ref-audio reuse (0 credits)."""
    import subprocess
    import runtime_core as core

    pid = _validate_project_id(project_id)
    src_nid = _validate_node_id(source_node_id)
    tgt_nid = _validate_node_id(target_node_id)
    _, record = _get_project_record(pid, engine_dir)
    doc = _read_raw_canvas(record)
    src_node = next((n for n in (doc.get('nodes') or []) if n.get('id') == src_nid), None)
    if src_node is None:
        raise KeyError(f'Unknown source node {src_nid!r} in project {pid!r}')
    take = _active_take(src_node)
    src_lp = str((take or {}).get('local_path') or '').strip()
    src_path = Path(src_lp).expanduser().resolve() if src_lp else None
    if src_path is None or not src_path.is_file():
        raise FileNotFoundError(f'Source media file missing for node {src_nid!r}: {src_lp!r}')

    info = core.probe(src_path)
    if not info.get('has_audio'):
        raise ValueError(f'Source node {src_nid!r} has no audio stream: {src_path}')
    start_s = max(0.0, float(start))
    dur_s = max(0.2, float(duration))

    assets_dir = Path(record['dir']).resolve() / 'assets'
    assets_dir.mkdir(parents=True, exist_ok=True)
    out_wav = assets_dir / f'{tgt_nid}.wav'
    cmd = [
        core.tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
        '-ss', f'{start_s:.3f}', '-t', f'{dur_s:.3f}', '-i', str(src_path),
        '-vn', '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(out_wav),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if proc.returncode != 0 or not out_wav.is_file():
        raise RuntimeError(f'ffmpeg voice extraction failed ({proc.returncode}): {proc.stderr.strip()}')

    updated = upsert_node(
        pid,
        tgt_nid,
        kind='asset',
        title=title or f'{src_nid} 音色锚',
        source='音色抽样',
        file_path=str(out_wav),
        duration=dur_s,
        connect_from=[src_nid],
        edge_label='音色锚',
        engine_dir=engine_dir,
    )
    return {**updated, 'start_sec': round(start_s, 3), 'duration_sec': round(dur_s, 3), 'output_path': str(out_wav)}


def export_edit_plan(project_id: str, out_path: str | Path, *, engine_dir=None) -> dict[str, Any]:
    _, record = _get_project_record(project_id, engine_dir)
    doc = _read_raw_canvas(record)
    videos = [
        n for n in (doc.get('nodes') or [])
        if n.get('kind') == 'video' and _active_take(n) and (_active_take(n) or {}).get('local_path')
    ]
    approved = [n for n in videos if n.get('approved')]
    chosen = approved if approved else videos
    chosen.sort(key=lambda n: (float((n.get('position') or {}).get('x', 0)), float((n.get('position') or {}).get('y', 0))))

    sources = []
    timeline = []
    cursor = 0.0
    for idx, node in enumerate(chosen):
        take = _active_take(node) or {}
        dur = float(take['duration']) if take.get('duration') else 5.0
        src_entry = {
            'id': f's{idx + 1}',
            'path': take['local_path'],
            'label': node.get('title') or node.get('id'),
        }
        sources.append(src_entry)
        timeline.append({
            'id': f'c{idx + 1}',
            'source': src_entry['id'],
            'track': 'V1',
            'in': 0.0,
            'out': round(dur, 3),
            'start': round(cursor, 3),
        })
        cursor += dur

    out_file = Path(out_path).expanduser().resolve()
    plan = {
        'project': record.get('title') or record['id'],
        'canvas_project_id': record['id'],
        'sources': sources,
        'timeline': timeline,
        'output': {
            'path': str(out_file.with_name(f'{record["id"]}_final.mp4')),
            'fps': 24,
        },
    }
    if doc.get('style_profile') or record.get('style_profile'):
        plan['style_profile'] = doc.get('style_profile') or record.get('style_profile')
    if doc.get('genre') or record.get('genre'):
        plan['genre'] = doc.get('genre') or record.get('genre')
    runtime_common.write_json_atomic(out_file, plan)
    return {
        'status': 'ok',
        'out': str(out_file),
        'clip_count': len(timeline),
        'total_duration': round(cursor, 3),
    }


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stdin, 'reconfigure'):
        sys.stdin.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='Lightweight multi-project visual canvas store')
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_proj = sub.add_parser('projects', help='List isolated canvas projects')
    p_proj.add_argument('--engine-dir')

    p_new = sub.add_parser('create-project', help='Create or register a canvas project')
    p_new.add_argument('--title', required=True)
    p_new.add_argument('--id')
    p_new.add_argument('--dir')
    p_new.add_argument('--genre', help='Optional genre key to attach style_profile and emit action_card')
    p_new.add_argument('--style-profile', help='Optional explicit style_profile override')
    p_new.add_argument('--engine-dir')

    p_del = sub.add_parser('delete-project', help='Unregister a project (optionally purge managed folder)')
    p_del.add_argument('--project', required=True)
    p_del.add_argument('--purge-files', action='store_true')
    p_del.add_argument('--engine-dir')

    p_show = sub.add_parser('show', help='Show canvas JSON for one project')
    p_show.add_argument('--project', required=True)
    p_show.add_argument('--engine-dir')

    p_up = sub.add_parser('upsert', help='Upsert an asset, prompt, image, or video node onto a project canvas')
    p_up.add_argument('--project', required=True)
    p_up.add_argument('--project-title')
    p_up.add_argument('--id', required=True)
    p_up.add_argument('--kind', choices=_VALID_KINDS, default='asset')
    p_up.add_argument('--title')
    p_up.add_argument('--source')
    p_up.add_argument('--prompt')
    p_up.add_argument('--model')
    p_up.add_argument('--status', choices=_VALID_STATUSES, default='ready')
    p_up.add_argument('--file')
    p_up.add_argument('--url')
    p_up.add_argument('--connect-from', action='append', default=[])
    p_up.add_argument('--edge-label')
    p_up.add_argument('--duration', type=float)
    p_up.add_argument('--resolution')
    p_up.add_argument('--aspect-ratio')
    p_up.add_argument('--cfr', action='store_true', default=None)
    p_up.add_argument('--approved', action='store_true', default=None)
    p_up.add_argument('--cost')
    p_up.add_argument('--engine-dir')

    p_upd = sub.add_parser('update-node', help='Approve a node, switch active take, or move position')
    p_upd.add_argument('--project', required=True)
    p_upd.add_argument('--id', required=True)
    p_upd.add_argument('--approved', choices=('true', 'false'))
    p_upd.add_argument('--active-take', type=int)
    p_upd.add_argument('--x', type=float)
    p_upd.add_argument('--y', type=float)
    p_upd.add_argument('--engine-dir')

    p_gen = sub.add_parser('generate', help='Generate directly via configured BYOK media API onto a canvas node')
    p_gen.add_argument('--project', required=True)
    p_gen.add_argument('--project-title')
    p_gen.add_argument('--id', required=True)
    p_gen.add_argument('--provider', required=True)
    p_gen.add_argument('--model', required=True)
    p_gen.add_argument('--offering-key')
    p_gen.add_argument('--kind', choices=('image', 'video'), default='video')
    p_gen.add_argument('--title')
    p_gen.add_argument('--prompt', required=True)
    p_gen.add_argument('--duration', type=float)
    p_gen.add_argument('--aspect-ratio')
    p_gen.add_argument('--resolution')
    p_gen.add_argument('--ref-image', action='append', default=[])
    p_gen.add_argument('--style-image', action='append', default=[])
    p_gen.add_argument('--first-frame')
    p_gen.add_argument('--last-frame')
    p_gen.add_argument('--ref-video', action='append', default=[])
    p_gen.add_argument('--ref-audio', action='append', default=[])
    p_gen.add_argument('--connect-from', action='append', default=[])
    p_gen.add_argument('--edge-label')
    p_gen.add_argument('--idempotency-key')
    p_gen.add_argument('--dry-run', action='store_true')
    p_gen.add_argument('--force', action='store_true', help='Override prompt_guard hard blockers before paid generation')
    p_gen.add_argument('--auto-cfr', dest='auto_cfr', action='store_true', default=True, help='Automatically normalize generated video to CFR (default on)')
    p_gen.add_argument('--no-auto-cfr', dest='auto_cfr', action='store_false', help='Skip automatic CFR normalization after video generation')
    p_gen.add_argument('--fps', type=int, default=24)
    p_gen.add_argument('--engine-dir')

    p_ef = sub.add_parser('extract-frame', help='Extract a tail or timestamp PNG frame from a video node onto canvas')
    p_ef.add_argument('--project', required=True)
    p_ef.add_argument('--from-node', dest='from_node', required=True)
    p_ef.add_argument('--id', required=True)
    p_ef.add_argument('--at-sec', dest='at_sec', type=float)
    p_ef.add_argument('--tail-offset', dest='tail_offset', type=float, default=0.1)
    p_ef.add_argument('--title')
    p_ef.add_argument('--engine-dir')

    p_ev = sub.add_parser('extract-voice', help='Extract a mono 48kHz WAV voice anchor from a canvas node for --ref-audio')
    p_ev.add_argument('--project', required=True)
    p_ev.add_argument('--from-node', dest='from_node', required=True)
    p_ev.add_argument('--id', required=True)
    p_ev.add_argument('--start', type=float, default=0.0)
    p_ev.add_argument('--duration', type=float, default=4.0)
    p_ev.add_argument('--title')
    p_ev.add_argument('--engine-dir')

    p_exp = sub.add_parser('export-plan', help='Export approved video nodes to starter FilmCraft edit-plan.json')
    p_exp.add_argument('--project', required=True)
    p_exp.add_argument('--out', required=True)
    p_exp.add_argument('--engine-dir')

    p_prov = sub.add_parser('provider-update', help='Read JSON provider patch from stdin and return masked config')
    p_prov.add_argument('--engine-dir')

    args = parser.parse_args(argv)
    cmd = args.subcommand
    if cmd == 'projects':
        res = list_projects(engine_dir=args.engine_dir)
    elif cmd == 'create-project':
        res = create_project(
            args.title,
            project_id=args.id,
            project_dir=args.dir,
            genre=args.genre,
            style_profile=args.style_profile,
            engine_dir=args.engine_dir,
        )
    elif cmd == 'delete-project':
        res = delete_project(args.project, purge_files=args.purge_files, engine_dir=args.engine_dir)
    elif cmd == 'show':
        res = load_canvas(args.project, engine_dir=args.engine_dir)
    elif cmd == 'upsert':
        res = upsert_node(
            args.project,
            args.id,
            kind=args.kind,
            title=args.title,
            source=args.source,
            prompt=args.prompt,
            model=args.model,
            status=args.status,
            file_path=args.file,
            remote_url=args.url,
            connect_from=args.connect_from,
            edge_label=args.edge_label,
            duration=args.duration,
            resolution=args.resolution,
            aspect_ratio=args.aspect_ratio,
            cfr=args.cfr,
            approved=args.approved,
            cost=args.cost,
            project_title=args.project_title,
            engine_dir=args.engine_dir,
        )
    elif cmd == 'update-node':
        approved_val = None if args.approved is None else (args.approved == 'true')
        res = update_node(
            args.project,
            args.id,
            approved=approved_val,
            active_take=args.active_take,
            x=args.x,
            y=args.y,
            engine_dir=args.engine_dir,
        )
    elif cmd == 'generate':
        res = generate_to_canvas(
            args.project,
            args.id,
            provider_id=args.provider,
            model_id=args.model,
            offering_key=args.offering_key,
            kind=args.kind,
            prompt=args.prompt,
            title=args.title,
            duration=args.duration,
            resolution=args.resolution,
            aspect_ratio=args.aspect_ratio,
            ref_images=args.ref_image,
            style_images=args.style_image,
            first_frame=args.first_frame,
            last_frame=args.last_frame,
            ref_videos=args.ref_video,
            ref_audios=args.ref_audio,
            connect_from=args.connect_from,
            edge_label=args.edge_label,
            idempotency_key=args.idempotency_key,
            auto_cfr=args.auto_cfr,
            fps=args.fps,
            dry_run=args.dry_run,
            force=args.force,
            project_title=args.project_title,
            engine_dir=args.engine_dir,
        )
    elif cmd == 'extract-frame':
        res = extract_frame_to_canvas(
            args.project, args.from_node, args.id,
            at_sec=args.at_sec, tail_offset=args.tail_offset, title=args.title, engine_dir=args.engine_dir,
        )
    elif cmd == 'extract-voice':
        res = extract_voice_to_canvas(
            args.project, args.from_node, args.id,
            start=args.start, duration=args.duration, title=args.title, engine_dir=args.engine_dir,
        )
    elif cmd == 'export-plan':
        res = export_edit_plan(args.project, args.out, engine_dir=args.engine_dir)
    elif cmd == 'provider-update':
        raw = sys.stdin.read()
        patch = json.loads(raw) if raw.strip() else {}
        if not isinstance(patch, dict):
            raise ValueError('provider-update expects a JSON object on stdin')
        res = media_providers.update_providers_config(patch, engine_dir=args.engine_dir)
    else:
        raise ValueError(f'Unknown subcommand: {cmd}')

    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
