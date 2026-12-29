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
from functools import wraps
import math
import tempfile
import uuid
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
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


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


def _transaction(fn):
    """Serialize short read/modify/write operations across hosts, never network or rendering."""
    @wraps(fn)
    def write(*args, **kwargs):
        with runtime_common.file_lock(projects_root(kwargs.get('engine_dir')) / '.write.lock', blocking=True):
            return fn(*args, **kwargs)
    return write


def _check_revision(doc, expected):
    if expected is not None and doc.get('revision', 0) != expected:
        raise ValueError(f"Canvas changed (revision {doc.get('revision', 0)}). Refresh before editing.")


def _load_index(engine_dir=None) -> dict[str, Any]:
    path = _index_path(engine_dir)
    if not path.exists():
        return {'version': 1, 'active_project_id': None, 'projects': {}}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('projects'), dict):
        raise ValueError(f'Invalid canvas index: {path}')
    return data


def _save_index(index: dict[str, Any], engine_dir=None) -> Path:
    path = _index_path(engine_dir)
    if path.is_file():
        runtime_common.write_json_atomic(path.with_suffix('.previous.json'), _load_index(engine_dir))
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
    return _read_version(cpath, project_record['id'])


def _read_version(path, pid):
    doc = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(doc, dict) or doc.get('project_id', pid) != pid
            or not isinstance(doc.get('nodes'), list) or not isinstance(doc.get('edges', []), list)):
        raise ValueError(f'Invalid canvas or different project: {path}')
    doc.setdefault('revision', 0)
    doc.setdefault('edges', [])
    if type(doc['revision']) is not int or doc['revision'] < 0:
        raise ValueError('Invalid canvas revision')
    seen = set()
    for node in doc['nodes']:
        if (not isinstance(node, dict) or not isinstance(node.get('id'), str) or node['id'] in seen
                or node.get('kind') not in _VALID_KINDS or not isinstance(node.get('takes', []), list)
                or not all(isinstance(t, dict) for t in node.get('takes', []))):
            raise ValueError('Invalid canvas node')
        seen.add(node['id'])
        node.setdefault('takes', [])
        if 'approved_take' not in node:
            node['approved_take'] = node.get('active_take', 0) if node.get('approved') and node.get('takes') else None
        chosen = node['approved_take']
        if chosen is not None and (type(chosen) is not int or not 0 <= chosen < len(node['takes'])):
            raise ValueError(f"Invalid approval for {node['id']}")
        node['approved'] = chosen is not None or (not node.get('takes') and bool(node.get('approved')))
    return doc


def _save_canvas(project_record: dict[str, Any], doc: dict[str, Any], index: dict[str, Any],
                 engine_dir=None, *, recovering=False) -> None:
    now = _now_iso()
    doc['updated_at'] = now
    pdir = Path(project_record['dir'])
    pdir.mkdir(parents=True, exist_ok=True)
    if _canvas_path(pdir).exists() and not recovering:
        previous = _read_raw_canvas(project_record)
        history = pdir / '.openedit-history'
        runtime_common.write_json_atomic(history / f"{previous['revision']:012d}.json", previous)
        for stale in sorted(history.glob('[0-9]' * 12 + '.json'))[:-30]:
            stale.unlink(missing_ok=True)
    doc['revision'] = doc.get('revision', 0) + 1
    runtime_common.write_json_atomic(_canvas_path(pdir), doc)
    project_record['updated_at'] = now
    project_record['revision'] = doc['revision']
    project_record['budget'] = doc.get('budget')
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


def _summarize_project(record: dict[str, Any], doc=None) -> dict[str, Any]:
    if doc is None:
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
        chosen = node.get('approved_take')
        take = node['takes'][chosen] if chosen is not None else _active_take(node)
        if take:
            if kind == 'video' and (node.get('shot', {}).get('duration_sec') or take.get('duration')):
                try:
                    total_duration += float(node.get('shot', {}).get('duration_sec') or take['duration'])
                except (TypeError, ValueError):
                    pass
            if not preview_path and kind in ('image', 'asset') and take.get('local_path') and Path(take['local_path']).is_file():
                preview_path = take['local_path']
    return {
        **{key: value for key, value in record.items() if key != 'review'},
        'revision': doc.get('revision', 0),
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
    items = []
    for rec in index['projects'].values():
        try:
            items.append(_summarize_project(rec))
        except (OSError, ValueError) as exc:
            items.append({**rec, 'error': str(exc), 'node_count': 0, 'approved_count': 0})
    items.sort(key=lambda r: (str(r.get('updated_at') or ''), str(r.get('id') or '')), reverse=True)
    active = index.get('active_project_id')
    if active not in index['projects']:
        active = items[0]['id'] if items else None
    return {
        'active_project_id': active,
        'projects': items,
    }


@_transaction
def create_project(title, **kwargs):
    return _create_project(title, **kwargs)


def _create_project(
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


@_transaction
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
        'project': _summarize_project(record, doc),
        'canvas': {**_annotate_canvas(doc), 'review': _available_review(record),
                   'jobs': media_providers.generation_jobs(record['id'], engine_dir=engine_dir)},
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
    if inside_project or resolved == Path((record.get('review') or {}).get('local_path', '')):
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


@_transaction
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
    job_id: str | None = None,
    error: str | None = None,
    expected_revision: int | None = None,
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
        if expected_revision is not None:
            raise ValueError('Project no longer exists')
        _create_project(project_title or pid, project_id=pid, engine_dir=engine_dir)
        index = _load_index(engine_dir)
    record = index['projects'][pid]
    doc = _read_raw_canvas(record)
    _check_revision(doc, expected_revision)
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
            'approved': False,
            'approved_take': None,
            'position': _next_column_position(nodes, kind),
            'takes': [],
            'active_take': 0,
            'error': error or '',
            'updated_at': now,
        }
        nodes.append(node)
    else:
        if node.get('locked'):
            raise ValueError(f'Locked shot: {nid}')
        if node.get('shot') and kind != 'video':
            raise ValueError(f'Storyboard shot {nid} requires a video')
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
            'job_id': job_id,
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

    if approved is not None:
        _approve(node, approved)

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
    return {'project': _summarize_project(record, doc), 'revision': doc['revision'],
            'node': _annotate_canvas(doc)['nodes'][nodes.index(node)]}


def _approve(node, approved):
    if approved and node['kind'] == 'video' and not node.get('takes'):
        raise ValueError('Cannot approve a video without a take')
    node['approved'] = approved
    node['approved_take'] = node['active_take'] if approved and node.get('takes') else None
    if node['approved_take'] is not None:
        import file_hash
        take = node['takes'][node['approved_take']]
        path = take.get('local_path')
        if path:
            take['sha256'] = file_hash.sha256(path)


@_transaction
def update_node(
    project_id: str,
    node_id: str,
    *,
    approved: bool | None = None,
    active_take: int | None = None,
    locked: bool | None = None,
    expected_revision: int | None = None,
    comment: str | None = None,
    time_sec: float | None = None,
    x: float | None = None,
    y: float | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    index, record = _get_project_record(project_id, engine_dir)
    nid = _validate_node_id(node_id)
    doc = _read_raw_canvas(record)
    _check_revision(doc, expected_revision)
    nodes = list(doc.get('nodes') or [])
    node = next((n for n in nodes if n.get('id') == nid), None)
    if node is None:
        raise KeyError(f'Unknown node {nid!r} in project {project_id!r}')
    if node.get('locked') and approved is not None:
        raise ValueError(f'Unlock {nid} before changing approval')
    if active_take is not None:
        takes = node.get('takes') or []
        if type(active_take) is not int or not 0 <= active_take < len(takes):
            raise ValueError('Unknown take')
        node['active_take'] = active_take
    if approved is not None:
        _approve(node, approved)
    if locked is not None:
        if type(locked) is not bool:
            raise ValueError('locked must be a boolean')
        node['locked'] = locked
    if comment is not None:
        seconds = float(time_sec or 0)
        if not comment.strip() or not math.isfinite(seconds) or seconds < 0:
            raise ValueError('A comment and nonnegative time are required')
        node.setdefault('comments', []).append({'text': comment.strip(), 'time_sec': seconds,
                                                'take': node.get('active_take'), 'at': _now_iso()})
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
    return {'project': _summarize_project(record, doc), 'revision': doc['revision'], 'node': out_node}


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
    budget: float | None = None,
    from_shot: bool = False,
    ref_nodes: list[str] | None = None,
    expected_revision: int | None = None,
    idempotency_key: str | None = None,
    auto_cfr: bool = False,
    fps: float | None = None,
    dry_run: bool = False,
    force: bool = False,
    project_title: str | None = None,
    engine_dir=None,
) -> dict[str, Any]:
    if kind not in ('image', 'video'):
        raise ValueError(f'Invalid generation kind: {kind!r}')
    pid = _validate_project_id(project_id)
    node_id = _validate_node_id(node_id)
    index = _load_index(engine_dir)
    current = {}
    node = None
    if pid in index['projects']:
        current = _read_raw_canvas(index['projects'][pid])
        node = next((n for n in current['nodes'] if n['id'] == node_id), None)
        if node and (node.get('locked') or (node.get('shot') and kind != 'video')):
            raise ValueError(f'Locked or incompatible shot: {node_id}')
    _check_revision(current, expected_revision)
    if from_shot:
        if not node or not node.get('shot'):
            raise ValueError('Import this shot before generating from the storyboard')
        shot = node['shot']
        prompt = prompt or shot.get('prompt')
        if not prompt and 'prompt' not in shot and not (shot.get('subject') or shot.get('script')):
            prompt = node.get('prompt')
        if not prompt:
            import prompt_craft
            subject = shot.get('subject') or shot.get('script')
            if not subject:
                raise ValueError(f'{node_id}: provide a subject, script or explicit prompt')
            spec = {**shot, 'subject': subject}
            if 'model' not in spec and model_id in prompt_craft.SUPPORTED_MODELS:
                spec['model'] = model_id
            prompt = prompt_craft.compile_shot_prompt(spec)['prompt']
        duration = duration if duration is not None else shot.get('recommended_gen_duration_sec') or shot.get('duration_sec')
        title = title or node['title']
    if not prompt or not prompt.strip():
        raise ValueError('A prompt or --from-shot is required')
    if ref_nodes:
        import file_hash
        connect_from = list(connect_from or [])
        refs = {'image': list(ref_images or []), 'video': list(ref_videos or []), 'audio': list(ref_audios or [])}
        for rid in ref_nodes:
            reference = next((n for n in current.get('nodes', []) if n['id'] == rid), None)
            if not reference or reference.get('approved_take') is None:
                raise ValueError(f'{rid}: approve a reference version first')
            take = reference['takes'][reference['approved_take']]
            path = take.get('local_path')
            if not path or not Path(path).is_file() or (take.get('sha256') and not file_hash.matches(path, take['sha256'])):
                raise ValueError(f'{rid}: local reference is missing or changed')
            suffix = Path(path).suffix.lower()
            if suffix not in _ALLOWED_MEDIA_SUFFIXES:
                raise ValueError('Unsupported reference format')
            ref_kind = 'audio' if suffix in ('.wav', '.mp3', '.m4a', '.aac') else (
                'image' if suffix in ('.png', '.jpg', '.jpeg', '.webp', '.gif') else 'video')
            refs[ref_kind].append(path)
            connect_from.append(rid)
        ref_images, ref_videos, ref_audios = refs['image'], refs['video'], refs['audio']
    for ref in connect_from or []:
        _validate_node_id(ref)
    if fps is None:
        fps = current.get('format', {}).get('fps', 24)
    if not 1 <= fps <= 120:
        raise ValueError('Invalid fps')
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

    is_up8 = prov_cfg.get('kind') == 'up8' or offering.get('protocol') == 'up8-generations'
    preflight = media_providers.generation_preflight(
        offering, kind=kind, prompt=prompt, params=params, ref_images=ref_images,
        style_images=style_images, first_frame=first_frame, last_frame=last_frame,
        ref_videos=ref_videos, ref_audios=ref_audios, idempotency_key=idempotency_key or 'dry-run',
        budget=budget, force=force, dry_run=dry_run, allow_local_refs=is_up8,
        genre=current.get('genre'),
    )
    guard_report = preflight['prompt_guard']
    if dry_run:
        return {'dry_run': True, 'project': pid, 'node_id': node_id, 'provider': provider_id,
                'model': model_entry['id'], 'offering_key': offering['offering_key'],
                'project_budget': current.get('budget'), **preflight}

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

    def stage():
        return dict(ref_images=_stage_ref_list(ref_images), style_images=_stage_ref_list(style_images),
                    first_frame=_stage_ref_url(first_frame), last_frame=_stage_ref_url(last_frame),
                    ref_videos=_stage_ref_list(ref_videos), ref_audios=_stage_ref_list(ref_audios))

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
        expected_revision=current.get('revision'),
        engine_dir=engine_dir,
    )

    use_external_stage = not (prov_cfg.get('kind') == 'up8' or offering.get('protocol') == 'up8-generations')
    stage_fn = stage if use_external_stage else None

    try:
        gen_res = media_providers.execute_generation(
            prov_cfg,
            offering,
            kind=kind,
            prompt=prompt,
            out_dir=assets_dir,
            params=params,
            ref_images=ref_images,
            style_images=style_images,
            first_frame=first_frame,
            last_frame=last_frame,
            ref_videos=ref_videos,
            ref_audios=ref_audios,
            stage=stage_fn, idempotency_key=idempotency_key, project_id=pid, node_id=node_id,
            engine_dir=engine_dir, budget=budget, force=force, project_budget=current.get('budget'),
            genre=current.get('genre'),
        )
        updated = _attach_result(pid, node_id, gen_res, kind=kind, title=title, source=source_label,
                                 prompt=prompt, model=model_entry['id'], connect_from=connect_from,
                                 edge_label=edge_label, duration=duration, resolution=resolution,
                                 aspect_ratio=aspect_ratio, auto_cfr=auto_cfr, fps=fps, engine_dir=engine_dir)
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


def resume_to_canvas(project_id, job_id, *, fps=None, auto_cfr=True, engine_dir=None):
    _, record = _get_project_record(project_id, engine_dir)
    job = next((j for j in media_providers.generation_jobs(record['id'], engine_dir=engine_dir)
                if j['id'] == job_id), None)
    doc = _read_raw_canvas(record)
    if fps is None:
        fps = doc.get('format', {}).get('fps', 24)
    if not job or not job.get('node_id') or not 1 <= fps <= 120:
        raise ValueError('Invalid job for this project or invalid fps')
    node = next((n for n in doc['nodes'] if n['id'] == job['node_id']), None)
    if not node or node.get('locked') or node['kind'] != job['kind']:
        raise ValueError('Target shot unavailable or locked')
    gen = media_providers.resume_generation(job_id, engine_dir=engine_dir)
    return _attach_result(record['id'], job['node_id'], gen, kind=job['kind'], source=job['provider_id'],
                          auto_cfr=auto_cfr, fps=fps, engine_dir=engine_dir)


def _attach_result(pid, node_id, gen_res, *, kind, auto_cfr, fps, engine_dir, **attributes):
    final_path = gen_res['primary_path']
    cfr = None
    if auto_cfr and kind == 'video':
        import media_prep
        src = Path(final_path).resolve()
        dst = src.with_name(f'{src.stem}_cfr{fps}.mp4')
        if not dst.exists():
            media_prep.normalize_media(src, dst, fps=fps, codec='h264', crf=16, force=False)
        final_path, cfr = str(dst), True
    cost = gen_res.get('cost_estimate') or {}
    label = cost.get('summary') or cost.get('label')
    if cost.get('amount') is not None:
        label = f"{cost['amount']} {cost.get('currency', '')}".strip()
    return upsert_node(pid, node_id, kind=kind, status='ready', file_path=final_path,
                       remote_url=gen_res.get('remote_url'), cfr=cfr, cost=label,
                       job_id=gen_res.get('job_id'), error='', engine_dir=engine_dir, **attributes)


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
    out_png = assets_dir / f'{tgt_nid}-{uuid.uuid4().hex}.png'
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
    out_wav = assets_dir / f'{tgt_nid}-{uuid.uuid4().hex}.wav'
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


def export_edit_plan(project_id, out_path, *, engine_dir=None, episode=None, expected_revision=None, ready_ids=None):
    import file_hash
    import runtime_core as core
    import style_profiles

    _, record = _get_project_record(project_id, engine_dir)
    doc = _read_raw_canvas(record)
    _check_revision(doc, expected_revision)
    chosen = [n for n in doc['nodes'] if n['kind'] == 'video' and n.get('approved_take') is not None
              and (episode is None or n.get('shot', {}).get('episode') == episode)]
    if ready_ids is not None:
        chosen = [node for node in chosen if node['id'] in ready_ids]
    if not chosen:
        raise ValueError('No approved video takes for this cut')
    chosen.sort(key=lambda n: (n.get('shot', {}).get('order', math.inf),
                               n['position']['x'], n['position']['y']))
    profile = doc.get('style_profile') or record.get('style_profile')
    canvas = style_profiles.STYLE_PROFILES[profile]['canvas'] if profile else {
        'width': 1920, 'height': 1080, 'fps': 24,
    }
    canvas = dict(doc.get('format') or canvas)
    clips, audio, captions, cursor = [], [], [], 0
    assets = {n['id']: n for n in doc['nodes']}
    fps = canvas['fps']
    for node in chosen:
        sid = node['id']
        take = node['takes'][node['approved_take']]
        shot = node.get('shot', {})
        path = take.get('local_path')
        if not path or not Path(path).is_file():
            raise ValueError(f'{sid}: approved take must be downloaded before export')
        if take.get('sha256') and not file_hash.matches(path, take['sha256']):
            raise ValueError(f'{sid}: approved file changed, review it again')
        info = core.probe(path)
        if info.get('kind') != 'video':
            raise ValueError(f'{sid}: expected a video')
        source_in = float(shot.get('source_in') or 0)
        available = float(info['duration']) - source_in
        duration = float(shot.get('duration_sec') or available)
        frames = round(duration * fps)
        if frames < 1 or frames / fps > available + 0.5 / fps + 1e-6:
            raise ValueError(f'{sid}: planned cut does not fit the approved take ({available:g}s available)')
        clip = {'path': path, 'track': 'video', 'start': round(cursor / fps, 6),
                'duration': round((cursor + frames) / fps, 6) - round(cursor / fps, 6),
                'source_in': source_in, 'volume': 1.0 if info.get('has_audio') else 0.0,
                'notes': [f"{sid} / V{node['approved_take'] + 1}"]}
        for field in ('entry_bridge', 'audio_bridge', 'beat_change', 'cut_motivation'):
            if shot.get(field):
                clip['notes'].append(f'{field} = {shot[field]}')
        import knowledge_router
        shot_for_topics = {**shot, 'prompt': node.get('prompt') or shot.get('prompt') or ''}
        s_non_dlg, s_dlg = knowledge_router._extract_shot_texts(shot_for_topics)
        s_topics, _, _ = knowledge_router._detect_content_topics(s_non_dlg, dialogue_text=s_dlg)
        valid_topics = [t for t in s_topics if t in knowledge_router.TOPIC_REGISTRY][:3]
        if valid_topics:
            clip['notes'].append(f'knowledge_topics = {" ".join(valid_topics)}')
        try:
            import edit_decisions
            shot_intent = edit_decisions.primary_intent_for_shot(shot_for_topics)
            if shot_intent:
                clip['notes'].append(f'edit_intent = {shot_intent}')
        except Exception:
            pass
        if 'original_volume' in shot and info.get('has_audio'):
            clip['volume'] = shot['original_volume']
        if shot.get('subtitle'):
            captions.append(dict(kind='subtitle', text=shot['subtitle'], track='C1',
                                 start=clip['start'], duration=clip['duration']))
        for track in ('voice', 'music', 'sfx'):
            ref = shot.get(track + '_node')
            if not ref:
                continue
            asset = assets.get(ref)
            if not asset or asset.get('approved_take') is None:
                raise ValueError(f'{sid}: approve {track} asset {ref} before export')
            selected = asset['takes'][asset['approved_take']]
            local = selected.get('local_path')
            if not local or not Path(local).is_file() or (selected.get('sha256') and not file_hash.matches(local, selected['sha256'])):
                raise ValueError(f'{sid}: missing or changed {track} asset {ref}')
            sound = core.probe(local)
            offset = shot.get(track + '_in', 0)
            if not sound.get('has_audio') or sound['duration'] <= offset:
                raise ValueError(f'{sid}: no usable audio at {offset}s in {ref}')
            audio.append(dict(path=local, track=track, start=clip['start'], source_in=offset,
                              duration=min(clip['duration'], sound['duration'] - offset),
                              volume=shot.get(track + '_volume', 1.0)))
        clips.append(clip)
        cursor += frames

    plan = {'schema_version': 2, 'name': record['title'], 'canvas': canvas, 'clips': clips,
            'audio': audio, 'captions': captions,
            'layer_order': list(dict.fromkeys(item['track'] for item in clips + captions + audio)),
            'notes': [f"OpenEdit {record['id']} revision {doc['revision']}"]}
    if profile:
        plan['style_profile'] = profile
    out = Path(out_path).expanduser().resolve()
    if out.suffix.lower() != '.json' or out.name in (CANVAS_FILE, INDEX_FILE):
        raise ValueError('Choose a separate edit-plan JSON file')
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='.validate-') as tmp:
        candidate = Path(tmp) / 'edit-plan.json'
        runtime_common.write_json_atomic(candidate, plan)
        _, _, warnings = core.validate_plan(candidate)
    with runtime_common.file_lock(projects_root(engine_dir) / '.write.lock', blocking=True):
        _check_revision(_read_raw_canvas(_get_project_record(project_id, engine_dir)[1]), doc['revision'])
        if out.exists() and not core.read_json(out).get('schema_version'):
            raise ValueError('Refusing to replace a non-plan file')
        runtime_common.write_json_atomic(out, plan)
    return {'status': 'ok', 'out': str(out), 'clip_count': len(clips), 'revision': doc['revision'],
            'shots': [n['id'] for n in chosen], 'warnings': warnings, 'total_duration': cursor / fps}


@_transaction
def import_storyboard(project_id, path, *, episode=None, expected_revision=None, engine_dir=None):
    """Merge shots by stable ID without discarding takes, reviews or other episodes."""
    import prompt_craft
    import runtime_core as core

    index, record = _get_project_record(project_id, engine_dir)
    doc = _read_raw_canvas(record)
    _check_revision(doc, expected_revision)
    payload = core.read_json(path, unique_keys=True)
    board = {'shots': payload} if isinstance(payload, list) else payload
    if not isinstance(board, dict):
        raise ValueError('Expected shots.json or openedit.paper_edit.v1')
    rows = board.get('shots') or board.get('timeline_beats')
    if not isinstance(rows, list) or not rows or not all(isinstance(x, dict) for x in rows):
        raise ValueError('Expected a nonempty list of shots')
    episode = episode or board.get('episode') or ''
    if not isinstance(episode, str):
        raise ValueError('episode must be text')
    if 'shots' in board:
        paper = prompt_craft.scaffold_paper_edit(rows, genre=doc.get('genre'), board_meta=board)
    else:
        paper = board
    existing = {n['id']: n for n in doc['nodes']}
    next_order = max((n.get('shot', {}).get('order', 0) for n in doc['nodes']), default=0)
    changed, ids = [], set()
    for i, (raw, beat) in enumerate(zip(rows, paper['timeline_beats'], strict=True)):
        sid = _validate_node_id(raw.get('id') or f'shot-{i+1:04d}')
        if sid in ids:
            raise ValueError(f'Duplicate shot: {sid}')
        ids.add(sid)
        node = existing.get(sid)
        if node is None:
            node = {'id': sid, 'title': raw.get('title') or sid, 'kind': 'video', 'status': 'ready',
                    'position': _next_column_position(doc['nodes'], 'video'), 'approved': False,
                    'approved_take': None, 'takes': [], 'active_take': 0, 'source': '', 'model': '',
                    'prompt': '', 'error': ''}
            doc['nodes'].append(node)
        old = node.get('shot', {})
        if node['kind'] != 'video' or (old and old.get('episode') != episode):
            raise ValueError(f'{sid}: shot IDs must be unique across episodes and assets')
        if not old:
            next_order += 1
        if 'duration' in raw and beat.get('duration_sec') is None and 'shots' in board:
            raise ValueError(f'{sid}: invalid duration')
        if old and 'shots' in board:
            # A patch to dialogue or framing must not clear an existing cut or its bridges.
            beat = {k: v for k, v in beat.items() if k in raw or k not in old or (
                'duration' in raw and k in ('duration_sec', 'recommended_gen_duration_sec', 'production_tier'))}
        shot = {**old, **beat, **raw, 'id': sid, 'episode': episode,
                'order': raw.get('order', old.get('order', next_order))}
        if type(shot['order']) is not int or shot['order'] < 0:
            raise ValueError(f'{sid}: invalid order')
        for field in ('voice_node', 'music_node', 'sfx_node'):
            if shot.get(field):
                _validate_node_id(shot[field])
                if not isinstance(shot[field], str):
                    raise ValueError(f'{sid}: invalid {field}')
        if shot.get('subtitle') and not isinstance(shot['subtitle'], str):
            raise ValueError(f'{sid}: invalid subtitle')
        for field in ('duration_sec', 'source_in', 'voice_in', 'music_in', 'sfx_in', 'original_volume',
                      'voice_volume', 'music_volume', 'sfx_volume'):
            value = shot.get(field)
            if value is not None and (type(value) not in (float, int) or not math.isfinite(value)
                                      or value < 0 or (field == 'duration_sec' and value == 0)
                                      or (field.endswith('_volume') and value > 4)):
                raise ValueError(f'{sid}: invalid {field}')
        if old == shot:
            continue
        if node.get('locked'):
            raise ValueError(f'Locked shot: {sid}')
        node.update(shot=shot, title=raw.get('title') or node['title'],
                    prompt=raw.get('prompt', node['prompt']), updated_at=_now_iso())
        changed.append(sid)
    if board.get('canvas'):
        fmt = board['canvas']
        if not isinstance(fmt, dict) or any(type(fmt.get(k)) is not int or not 64 <= fmt[k] <= limit
                for k, limit in [('width', 7680), ('height', 4320)]) or (
                type(fmt.get('fps')) not in (int, float) or not 1 <= fmt['fps'] <= 120):
            raise ValueError('Expected canvas width, height and fps')
        doc['format'] = fmt
    if 'budget' in board:
        limits = board['budget']
        if not isinstance(limits, dict) or not limits or any(
                not currency.strip() or type(amount) not in (int, float) or amount < 0 or not math.isfinite(amount)
                for currency, amount in limits.items()):
            raise ValueError('budget must map currency names to nonnegative limits')
        normalized = {k.strip().upper(): v for k, v in limits.items()}
        if len(normalized) != len(limits) or 'UNKNOWN' in normalized:
            raise ValueError('Project budget requires unique known currencies')
        doc['budget'] = normalized
    for key in ('series', 'cast_bible', 'director_intent'):
        if key in board:
            doc[key] = board[key]
    if paper.get('iteration_protocol'):
        doc.setdefault('iteration_protocols', {})[episode] = paper['iteration_protocol']
    _save_canvas(record, doc, index, engine_dir)
    return {'project': record['id'], 'episode': episode, 'revision': doc['revision'],
            'changed': changed, 'triad_audit': paper.get('triad_audit'),
            'knowledge_review': paper.get('knowledge_review')}


def history(project_id, *, engine_dir=None):
    _, record = _get_project_record(project_id, engine_dir)
    folder = Path(record['dir']) / '.openedit-history'
    return {'project': record['id'], 'last_saved_revision': record.get('revision'),
            'revisions': sorted((int(f.stem)
            for f in folder.glob('[0-9]' * 12 + '.json')), reverse=True)}


@_transaction
def restore(project_id, revision, *, expected_revision, engine_dir=None):
    index, record = _get_project_record(project_id, engine_dir)
    folder = Path(record['dir'])
    snapshot = _read_version(folder / '.openedit-history' / f'{revision:012d}.json', record['id'])
    backup = None
    try:
        current = _read_raw_canvas(record)
    except (ValueError, FileNotFoundError):
        if not record.get('revision') or expected_revision != record['revision']:
            raise ValueError('Cannot recover without the last saved revision from history')
        current = record
        damaged = _canvas_path(folder)
        if damaged.exists():
            backup = folder / '.openedit-history' / f'damaged-{uuid.uuid4().hex}.bak'
            shutil.copyfile(damaged, backup)
    _check_revision(current, expected_revision)
    # Rolling back an edit must never lift or reset today's spending limits.
    snapshot.pop('budget', None)
    if current.get('budget') is not None:
        snapshot['budget'] = current['budget']
    snapshot['revision'] = current['revision']
    record.pop('review', None)
    _save_canvas(record, snapshot, index, engine_dir, recovering=current is record)
    return {'restored': revision, 'revision': snapshot['revision'],
            'damaged_backup': str(backup) if backup else None}


def production_progress(project_id, *, engine_dir=None, episode=None, since=None):
    """Current handoff, including changes to the approved cut since a stored revision."""
    _, record = _get_project_record(project_id, engine_dir)
    doc = _read_raw_canvas(record)
    def shots(version):
        return {n['id']: n for n in version['nodes'] if n['kind'] == 'video'
                and (episode is None or n.get('shot', {}).get('episode') == episode)}
    current = shots(doc)
    previous = {}
    older = {}
    if since is not None:
        older = doc if doc['revision'] == since else _read_version(
            Path(record['dir']) / '.openedit-history' / f'{since:012d}.json', record['id'])
        previous = shots(older)

    def assets(version):
        return {n['id']: n['takes'][n['approved_take']] for n in version.get('nodes', [])
                if n.get('approved_take') is not None}

    current_assets, old_assets = assets(doc), assets(older)

    def cut(node, media):

        if not node or node.get('approved_take') is None:
            return None
        take = node['takes'][node['approved_take']]
        shot = node.get('shot', {})
        sounds = []
        for key in ('voice', 'music', 'sfx'):
            ref = shot.get(key + '_node')
            source = media.get(ref, {})
            if ref:
                sounds.append((key, ref, shot.get(key + '_in'), shot.get(key + '_volume'),
                               source.get('local_path'), source.get('sha256')))
        return (take.get('local_path'), take.get('sha256'), shot.get('order', node.get('position')),
                shot.get('source_in'), shot.get('duration_sec'), shot.get('subtitle'), shot.get('original_volume'),
                sounds)

    jobs = media_providers.generation_jobs(record['id'], engine_dir=engine_dir)
    estimates = {}
    unknown = []
    for job in jobs:
        cost = job.get('cost') or {}
        if cost.get('amount') is None:
            unknown.append(job['id'])
        else:
            currency = cost['currency']
            estimates[currency] = round(estimates.get(currency, 0) + cost['amount'], 8)
    import file_hash
    pending = []
    ready = []
    for sid, node in current.items():
        selected = cut(node, current_assets)
        if selected and selected[0] and Path(selected[0]).is_file():
            if selected[1] and not file_hash.matches(selected[0], selected[1]):
                pending.append({'id': sid, 'action': 'changed_on_disk', 'locked': bool(node.get('locked'))})
            else:
                for _, ref, _, _, path, digest in selected[-1]:
                    if not path or not Path(path).is_file() or (digest and not file_hash.matches(path, digest)):
                        pending.append({'id': sid, 'action': 'review_audio', 'asset': ref, 'locked': bool(node.get('locked'))})
                        break
                else:
                    ready.append(sid)
        else:
            reason = 'download' if selected else ('review' if node.get('takes') else 'generate')
            pending.append({'id': sid, 'action': reason, 'locked': bool(node.get('locked'))})
    return {
        'project': record['id'], 'title': doc['title'], 'revision': doc['revision'], 'episode': episode,
        'ready': ready, 'pending': pending,
        'changed': sorted(sid for sid in current.keys() | previous.keys()
                          if cut(current.get(sid), current_assets) != cut(previous.get(sid), old_assets)
                          or (since is not None and doc.get('format') != older.get('format'))),
        'comments': {sid: n['comments'] for sid, n in current.items() if n.get('comments')},
        'budget': doc.get('budget'), 'estimated_project_cost': estimates, 'unquoted_jobs': unknown,
        'jobs': [j for j in jobs if episode is None or j.get('node_id') in current],
    }


def _cut_ranges(plan, selection, sources):
    fps = plan['canvas']['fps']
    subtitles = {round(c['start'] * fps): c for c in plan.get('captions', [])}
    result = []
    for sid, clip in zip(selection['shots'], plan['clips'], strict=True):
        start = round(clip['start'] * fps)
        end = round((clip['start'] + clip['duration']) * fps)
        identity = ['canvas-cut-v1', plan['canvas'], plan.get('style_profile'), sources[clip['path']],
                    clip['source_in'], start, end, subtitles.get(start)]
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        result.append(dict(id=sid, start=start, end=end, key=key, source_in=clip['source_in']))
    return result


def _review_actions(audit, ranges, fps):
    actions = []
    for category in ('trim', 'post_fix', 'regenerate'):
        for finding in audit.get('triage', {}).get(category, []):
            item = dict(finding, category=category, scope='sequence')
            time = finding.get('time_s')
            if finding.get('kind') == 'head_freeze':
                time = 0
            elif finding.get('kind') == 'tail_freeze':
                time = (ranges[-1]['end'] - 1) / fps
            if time is not None:
                frame = math.floor(time * fps + 1e-6)
                shot = next((r for r in ranges if r['start'] <= frame < r['end']), None)
                if shot:
                    item.update(scope='shot', shot=shot['id'], timeline_frame=frame,
                                source_sec=round(shot['source_in'] + (frame - shot['start']) / fps, 6))
            actions.append(item)
    return actions


def _incremental_export(build, out, movie, ranges, previous):
    from types import SimpleNamespace
    import resume_export
    import runtime_core as core

    args = SimpleNamespace(project=build['project'], work=out / 'segments',
                           segment_frames=300, codec='h264', bit_depth=8)
    receipt = resume_export.export(args, shot_ranges=ranges, previous=previous)
    if receipt['frames'] != build['duration_frames']:
        raise ValueError('Export frame count does not match the compiled cut')
    os.replace(receipt['output'], movie)
    build['export'] = dict(path=str(movie), sha256=receipt['sha256'], bytes=movie.stat().st_size,
                           scale=1.0, draft=False, probe=core.probe(movie), strict_decode='passed',
                           render_result=dict(frames=receipt['frames'], encoder='software', path=str(movie)))
    runtime_common.write_json_atomic(out / 'build' / 'build-report.json', build)
    reused = set(receipt['reused'])
    return {r['id']: ('reused' if f"video-{r['start']:09d}.mov" in reused else 'rendered') for r in ranges}


def produce(project_id, out_dir, *, engine_dir=None, episode=None, expected_revision=None,
            draft=False, incremental=False, previous=None):
    """Build a new cut, retain an editable project, review sheets and a versioned handoff."""
    import file_hash
    import open_engine
    import runtime_core as core
    from openedit_engine import api

    state = production_progress(project_id, engine_dir=engine_dir, episode=episode)
    _check_revision(state, expected_revision)
    if not draft and any(p['action'] == 'changed_on_disk' for p in state['pending']):
        raise ValueError('Approved files changed on disk. Review the affected shots first.')
    if not state['ready'] or (state['pending'] and not draft):
        raise ValueError('Approve or download pending shots first. Use progress for the list or draft for a partial cut.')
    previous_dir = None
    if previous:
        previous_dir = Path(previous).expanduser().resolve(strict=True)
        prior = core.read_json(previous_dir / 'delivery.json')
        if (prior.get('project') != state['project'] or prior.get('episode') != episode
                or not prior.get('incremental') or prior.get('draft')):
            raise ValueError('Use an incremental delivery from the same project and episode')
        incremental = True
    if incremental and draft:
        raise ValueError('Incremental export requires a full-resolution cut')
    out = core.new_directory(out_dir)
    plan_path = out / 'edit-plan.json'
    selection = export_edit_plan(project_id, plan_path, episode=episode, expected_revision=state['revision'],
                                 engine_dir=engine_dir, ready_ids=set(state['ready']))
    plan = core.read_json(plan_path)
    paths = {clip['path'] for clip in plan['clips'] + plan['audio']}
    sources = {path: file_hash.sha256(path) for path in paths}
    movie = out / ('draft.mp4' if draft else 'final.mp4')
    previews = [clip['start'] + clip['duration'] / 2 for clip in plan['clips']]
    if len(previews) > 12:
        previews = [previews[round(i * (len(previews) - 1) / 11)] for i in range(12)]
    ranges = _cut_ranges(plan, selection, sources)
    build = open_engine.build(plan_path, out / 'build', export_path=None if incremental else movie,
                              preview_times=previews, draft=draft)
    segments = {}
    if incremental:
        segments = _incremental_export(build, out, movie, ranges,
                                       previous_dir / 'segments' if previous_dir else None)
    qc_dir = out / 'audit'
    core.run(api.command_for('audit', [
        '--plan', str(plan_path), '--build-dir', str(out / 'build'), '--export', str(movie),
        '--out', str(qc_dir), '--contact-sheet', '--visual-qc', '--motion-review',
    ]), timeout=3600)
    audit = core.read_json(qc_dir / 'audit-report.json')
    issues = list(audit.get('attention_reasons') or []) + selection['warnings']
    if any(not file_hash.matches(path, sha) for path, sha in sources.items()):
        issues.append('Source media changed during the build')
    if _read_raw_canvas(_get_project_record(project_id, engine_dir)[1])['revision'] != state['revision']:
        issues.append('Project revision changed during the build')
    if audit['export_probe'].get('sha256') != build['export']['sha256']:
        issues.append('Export changed before audit')
    report = {
        'status': 'attention' if issues or audit['status'] != 'passed' else 'passed',
        'draft': draft, 'project': state['project'], 'episode': episode, 'revision': state['revision'],
        'incremental': incremental, 'segments': segments, 'ranges': ranges,
        'review_actions': _review_actions(audit, ranges, plan['canvas']['fps']),
        'plan': selection, 'project_file': build['project'], 'export': build['export'],
        'sources': sources, 'audit': str(qc_dir / 'audit-report.json'), 'issues': issues,
        'estimates': state['estimated_project_cost'], 'unquoted_jobs': state['unquoted_jobs'],
        'omitted': state['pending'], 'human_audiovisual_review': 'unverified',
    }
    runtime_common.write_json_atomic(out / 'delivery.json', report)
    if (audit['export_probe'].get('sha256') == build['export']['sha256']
            and build['export'].get('strict_decode') == 'passed'):
        _publish_review(report, plan['canvas']['fps'], engine_dir=engine_dir)
    return report


@_transaction
def _publish_review(report, fps, *, engine_dir=None):
    # A render is a viewing copy. Do not advance the edit revision or alter approvals.
    index, record = _get_project_record(report['project'], engine_dir)
    doc = _read_raw_canvas(record)
    if doc['revision'] != report['revision']:
        return
    nodes = {n['id']: n for n in doc['nodes']}
    ranges = []
    for item in report['ranges']:
        node = nodes[item['id']]
        take = node['approved_take']
        ranges.append(dict(id=node['id'], start=item['start'], end=item['end'],
                           source_in=item['source_in'], take=take))
    export = report['export']
    path = Path(export['path']).resolve()
    record['review'] = dict(id=uuid.uuid4().hex, local_path=str(path), fps=fps, ranges=ranges,
                            draft=report['draft'], episode=report['episode'], revision=doc['revision'],
                            sha256=export['sha256'], mtime=path.stat().st_mtime_ns, size=path.stat().st_size)
    index['active_project_id'] = record['id']
    _save_index(index, engine_dir)


def _available_review(record):
    review = record.get('review')
    if review:
        try:
            info = Path(review['local_path']).stat()
            if info.st_size == review['size'] and info.st_mtime_ns == review['mtime']:
                return review
        except OSError:
            pass
    return None


@_transaction
def _review_feedback(pid, body, *, engine_dir=None):
    index, record = _get_project_record(pid, engine_dir)
    doc = _read_raw_canvas(record)
    text, seconds = body.get('comment'), body.get('time_sec')
    if (not isinstance(text, str) or not text.strip() or type(seconds) not in (float, int)
            or not math.isfinite(seconds) or seconds < 0):
        raise ValueError('请填写意见并定位到有效的播放时间')
    comment = dict(text=text.strip(), at=_now_iso())
    if body.get('review_id'):
        review = _available_review(record)
        if not review or review['id'] != body['review_id']:
            raise ValueError('审片版本已更新，请重新确认画面')
        fps = review['fps']
        frame = min(math.floor(seconds * fps + 1e-6), review['ranges'][-1]['end'] - 1)
        item = next(r for r in review['ranges'] if r['start'] <= frame < r['end'])
        sid, take = item['id'], item['take']
        comment.update(review_id=review['id'], timeline_sec=round(frame / fps, 6),
                       time_sec=round(item['source_in'] + (frame - item['start']) / fps, 6))
    else:
        _check_revision(doc, body['expected_revision'])
        sid, take = body.get('id'), body.get('take')
        comment['time_sec'] = seconds
    node = next((n for n in doc['nodes'] if n['id'] == sid and n['kind'] == 'video'), None)
    if not node or type(take) is not int or not 0 <= take < len(node['takes']):
        raise ValueError('镜头版本已变化，请重新确认画面')
    comment['take'] = take
    node.setdefault('comments', []).append(comment)
    node['updated_at'] = comment['at']
    _save_canvas(record, doc, index, engine_dir)
    return dict(id=sid, comment=comment, revision=doc['revision'])


def panel_action(body, *, engine_dir=None):
    """Shared panel commands. The panel never chooses filesystem paths or supplies a provider URL."""
    if not isinstance(body, dict) or type(body.get('expected_revision')) is not int:
        raise ValueError('Reload the canvas to get its current revision')
    pid = _validate_project_id(body.get('project'))
    if body.get('action') == 'feedback':
        return _review_feedback(pid, body, engine_dir=engine_dir)
    _, record = _get_project_record(pid, engine_dir)
    doc = _read_raw_canvas(record)
    rev = body['expected_revision']
    _check_revision(doc, rev)
    action = body.get('action')
    episode = body.get('episode') or None
    if action == 'import':
        with tempfile.TemporaryDirectory() as tmp:
            board = Path(tmp) / 'shots.json'
            runtime_common.write_json_atomic(board, body.get('board'))
            return import_storyboard(pid, board, expected_revision=rev, engine_dir=engine_dir)
    if action == 'history':
        return history(pid, engine_dir=engine_dir)
    if action == 'restore':
        return restore(pid, int(body['revision']), expected_revision=rev, engine_dir=engine_dir)
    if action == 'resume':
        result = resume_to_canvas(pid, str(body.get('job_id')), engine_dir=engine_dir)
        return {'revision': result['revision']}
    if action in ('quote', 'generate'):
        refs = body.get('refs') or []
        if not isinstance(refs, list):
            raise ValueError('Select approved references')
        request = dict(provider_id=str(body.get('provider') or ''), model_id=str(body.get('model') or ''),
                       from_shot=True, ref_nodes=refs, expected_revision=rev, engine_dir=engine_dir,
                       auto_cfr=True)
        sid = _validate_node_id(body.get('id'))
        preview = generate_to_canvas(pid, sid, dry_run=True, **request)
        quote = preview['cost_estimate']
        blockers = preview['prompt_guard']['blockers']
        ticket = media_providers._fingerprint([pid, rev, sid, refs, preview])
        if action == 'quote':
            return dict(ticket=ticket, quote=quote, blockers=blockers,
                        warnings=preview['prompt_guard'].get('warnings', []),
                        knowledge_review=preview['prompt_guard'].get('knowledge_review'),
                        prompt_optimization=preview['prompt_guard'].get('prompt_optimization'),
                        prompt=preview['payload_preview'].get('prompt', ''))
        if body.get('ticket') != ticket or quote.get('amount') is None or blockers:
            raise ValueError('Obtain a current numeric quote and resolve all blockers before generating')
        key = _validate_node_id(body['new_take']) if body.get('new_take') else None
        result = generate_to_canvas(pid, sid, budget=quote['amount'], idempotency_key=key, **request)
        return {'revision': result['revision']}
    if action in ('draft', 'produce', 'plan'):
        parent = Path(record['dir']) / 'deliveries'
        out = parent / f"r{rev}-{action}-{uuid.uuid4().hex[:10]}"
        if action == 'plan':
            return export_edit_plan(pid, out / 'edit-plan.json', expected_revision=rev,
                                    episode=episode, engine_dir=engine_dir)
        report = produce(pid, out, expected_revision=rev, draft=action == 'draft',
                         episode=episode, engine_dir=engine_dir)
        return dict(status=report['status'], out=report['export']['path'], issues=report['issues'],
                    review_actions=report['review_actions'], omitted=report['omitted'])
    raise ValueError('Unsupported production action')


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
    p_up.add_argument('--expected-revision', type=int)
    p_up.add_argument('--engine-dir')

    p_upd = sub.add_parser('update-node', help='Approve a node, switch active take, or move position')
    p_upd.add_argument('--project', required=True)
    p_upd.add_argument('--id', required=True)
    p_upd.add_argument('--approved', choices=('true', 'false'))
    p_upd.add_argument('--active-take', type=int)
    p_upd.add_argument('--locked', choices=('true', 'false'))
    p_upd.add_argument('--comment')
    p_upd.add_argument('--time-sec', type=float)
    p_upd.add_argument('--expected-revision', type=int)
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
    p_gen.add_argument('--prompt')
    p_gen.add_argument('--from-shot', action='store_true', help='Compile an imported shot or reuse its prompt')
    p_gen.add_argument('--ref-node', action='append', default=[], help='Use the approved local version of this reference')
    p_gen.add_argument('--expected-revision', type=int)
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
    p_gen.add_argument('--budget', type=float)
    p_resume = sub.add_parser('resume', help='Recover a canvas generation without resubmitting')
    p_resume.add_argument('--project', required=True)
    p_resume.add_argument('--job-id', required=True)
    p_resume.add_argument('--engine-dir')
    p_resume.add_argument('--fps', type=float)
    p_resume.add_argument('--no-auto-cfr', action='store_true')
    p_gen.add_argument('--dry-run', action='store_true')
    p_gen.add_argument('--force', action='store_true', help='Override prompt_guard hard blockers before paid generation')
    p_gen.add_argument('--auto-cfr', dest='auto_cfr', action='store_true', default=True, help='Automatically normalize generated video to CFR (default on)')
    p_gen.add_argument('--no-auto-cfr', dest='auto_cfr', action='store_false', help='Skip automatic CFR normalization after video generation')
    p_gen.add_argument('--fps', type=float)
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
    p_exp.add_argument('--episode')
    p_exp.add_argument('--expected-revision', type=int)
    p_exp.add_argument('--engine-dir')

    p_import = sub.add_parser('import-shots', help='Merge shots.json or a paper edit by stable shot IDs')
    p_progress = sub.add_parser('progress', help='Check handoff, changes, pending shots and estimated spend')
    p_progress.add_argument('--since', type=int)
    p_progress.add_argument('--episode')
    p_produce = sub.add_parser('produce', help='Build a new cut and run local audiovisual checks')
    p_produce.add_argument('--out', required=True)
    p_produce.add_argument('--episode')
    p_produce.add_argument('--incremental', action='store_true', help='Keep verified per-shot ProRes segments')
    p_produce.add_argument('--previous', help='Reuse matching segments from an earlier incremental delivery directory')
    p_produce.add_argument('--expected-revision', type=int)
    p_produce.add_argument('--draft', action='store_true')
    p_history = sub.add_parser('history', help='List recoverable revisions')
    p_restore = sub.add_parser('restore', help='Restore an earlier revision as a new revision')
    for cmd_parser in (p_history, p_restore, p_import, p_progress, p_produce):
        cmd_parser.add_argument('--project', required=True)
        cmd_parser.add_argument('--engine-dir')
    p_import.add_argument('--shots', required=True)
    p_import.add_argument('--episode')
    p_import.add_argument('--expected-revision', type=int)
    p_restore.add_argument('--revision', type=int, required=True)
    p_restore.add_argument('--expected-revision', type=int, required=True)

    sub.add_parser('panel', help='Run a revision-bound production panel action from JSON stdin').add_argument('--engine-dir')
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
            cost=args.cost, expected_revision=args.expected_revision,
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
            locked=None if args.locked is None else args.locked == 'true',
            expected_revision=args.expected_revision,
            comment=args.comment, time_sec=args.time_sec,
            x=args.x,
            y=args.y,
            engine_dir=args.engine_dir,
        )
    elif cmd == 'resume':
        res = resume_to_canvas(args.project, args.job_id, fps=args.fps, auto_cfr=not args.no_auto_cfr,
                               engine_dir=args.engine_dir)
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
            idempotency_key=args.idempotency_key, budget=args.budget,
            from_shot=args.from_shot, ref_nodes=args.ref_node, expected_revision=args.expected_revision,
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
        res = export_edit_plan(args.project, args.out, episode=args.episode,
                               expected_revision=args.expected_revision, engine_dir=args.engine_dir)
    elif cmd == 'import-shots':
        res = import_storyboard(args.project, args.shots, episode=args.episode,
                                expected_revision=args.expected_revision, engine_dir=args.engine_dir)
    elif cmd == 'progress':
        res = production_progress(args.project, engine_dir=args.engine_dir, episode=args.episode, since=args.since)
    elif cmd == 'produce':
        res = produce(args.project, args.out, expected_revision=args.expected_revision,
                      engine_dir=args.engine_dir, episode=args.episode, draft=args.draft,
                      incremental=args.incremental, previous=args.previous)
    elif cmd == 'history':
        res = history(args.project, engine_dir=args.engine_dir)
    elif cmd == 'restore':
        res = restore(args.project, args.revision, expected_revision=args.expected_revision, engine_dir=args.engine_dir)
    elif cmd == 'panel':
        res = panel_action(json.load(sys.stdin), engine_dir=args.engine_dir)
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
