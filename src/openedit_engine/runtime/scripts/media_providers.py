#!/usr/bin/env python3
"""Pluggable media API provider store, dynamic catalog sync, cost estimation, and async execution.

Pre-configured providers (verified against live API schemas):
- orbis: https://api.orbiorbi.com (catalog: https://orbiorbi.com/api/catalog/models?currency=CNY)
  Supports Smart Key + optional per-route keys, async /v1/tasks (openai-video) and sync
  /v1/images/generations (image-generation). Never forwards Bearer key to external CDN downloads.
- wuwu: https://wuwu055.top (catalog: https://wuwu055.top/v1/public/catalog.json)
  Async /v1/videos with idempotency_key, poll /v1/videos/{id} (never calls /cancel -> 403),
  download /v1/videos/{id}/content WITH Bearer auth.
- up8: https://api.up8.me (UpUp Open API v1: Bearer GET /v1/models, POST /v1/files,
  POST /v1/generations/estimate, POST /v1/generations with Idempotency-Key, GET /v1/generations/{id}).
- custom: User-defined OpenAI-compatible providers (openai-tasks, openai-images, wuwu-videos).
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

_SCRIPTS_DIR = Path(__file__).resolve().parent
_SRC_DIR = Path(__file__).resolve().parents[3]
for _p in (str(_SRC_DIR), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap_tools
from generation_ledger import GenerationLedger
import runtime_common
import up8_provider

CONFIG_FILE = 'canvas-providers.json'
CATALOG_CACHE_DIR = 'catalog-cache'
UPLOAD_CACHE_FILE = '.canvas-upload-cache.json'
_SAFE_PROVIDER_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,48}$')
_DEFAULT_TIMEOUT = 30
_USER_AGENT = 'OpenEditCanvas/1.0'

ORBIS_CATALOG_URL = 'https://orbiorbi.com/api/catalog/models?currency=CNY'
ORBIS_MODEL_DETAIL_URL = 'https://orbiorbi.com/api/catalog/model?currency=CNY&key={key}'
WUWU_CATALOG_URL = 'https://wuwu055.top/v1/public/catalog.json'

DEFAULT_PROVIDERS: dict[str, dict] = {}

PROVIDER_TEMPLATES: dict[str, dict] = {
    'wuwu': {
        'id': 'wuwu',
        'name': 'Wuwu 视频生成',
        'kind': 'wuwu',
        'base_url': 'https://wuwu055.top',
        'catalog_url': WUWU_CATALOG_URL,
        'protocol': 'wuwu-videos',
        'download_auth': 'always',
        'notes': 'POST /v1/videos（带幂等键）；不支持取消；下载成片须携带 Bearer Key。',
    },
    'orbis': {
        'id': 'orbis',
        'name': 'Orbis AI',
        'kind': 'orbis',
        'base_url': 'https://api.orbiorbi.com',
        'catalog_url': ORBIS_CATALOG_URL,
        'protocol': 'auto',
        'download_auth': 'same_origin',
        'notes': '按量中转站，支持智能 Key 或按线路独立 Key；按目录自动匹配协议。',
    },
    'up8': {
        'id': 'up8',
        'name': 'UpUp（UP8）',
        'kind': 'up8',
        'base_url': up8_provider.UP8_DEFAULT_BASE_URL,
        'catalog_url': '',
        'protocol': up8_provider.UP8_PROTOCOL,
        'download_auth': 'never',
        'notes': 'UpUp 开放平台 API（POST /v1/generations，带幂等键）；需填 API Key 同步 /v1/models；下载签名链接不透传 Key。',
    },
    'openai_tasks': {
        'id': '',
        'name': 'OpenAI 兼容异步任务',
        'kind': 'custom',
        'base_url': 'https://api.example.com',
        'catalog_url': '',
        'protocol': 'openai-tasks',
        'download_auth': 'same_origin',
        'notes': 'POST /v1/tasks -> GET /v1/tasks/{id}。',
    },
    'openai_images': {
        'id': '',
        'name': 'OpenAI 兼容生图',
        'kind': 'custom',
        'base_url': 'https://api.example.com',
        'catalog_url': '',
        'protocol': 'openai-images',
        'download_auth': 'same_origin',
        'notes': 'POST /v1/images/generations。',
    },
}

DEFAULT_UPLOADER = {
    'mode': 'none',  # 'none' | 'custom_http' | 'litterbox' | 'uguu'
    'url': '',
    'field': 'file',
    'headers': {},
    'json_path': 'url',
    'ttl_hours': 24,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _engine_dir(engine_dir=None) -> Path:
    if engine_dir is not None:
        return Path(os.path.expandvars(str(engine_dir))).expanduser().resolve()
    env_override = os.environ.get('OPENEDIT_ENGINE_DIR', '').strip()
    if env_override:
        return Path(os.path.expandvars(env_override)).expanduser().resolve()
    return bootstrap_tools.default_engine_dir()


def config_path(engine_dir=None) -> Path:
    return _engine_dir(engine_dir) / CONFIG_FILE


def catalog_cache_path(provider_id: str, engine_dir=None) -> Path:
    pid = _validate_provider_id(provider_id)
    return _engine_dir(engine_dir) / CATALOG_CACHE_DIR / f'{pid}.json'


def _validate_provider_id(value: str) -> str:
    cleaned = str(value or '').strip().lower()
    if not _SAFE_PROVIDER_ID_RE.fullmatch(cleaned):
        raise ValueError(f'Invalid provider id: {value!r}')
    return cleaned


def _validate_http_url(raw: str, label: str = 'url', *, allow_empty: bool = False) -> str:
    cleaned = str(raw or '').strip()
    if not cleaned:
        if allow_empty:
            return ''
        raise ValueError(f'{label} must not be empty')
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ('https', 'http') or not parsed.netloc:
        raise ValueError(f'{label} must be an http(s):// URL: {cleaned}')
    return cleaned.rstrip('/')


def mask_secret(value: str) -> str:
    """Return a non-reversible masked key preview suitable for UI/MCP output."""
    text = str(value or '').strip()
    if not text:
        return ''
    if len(text) <= 8:
        return '*' * len(text)
    if text.startswith(('sk-', 'wwu_', 'upwow_')) and len(text) > 10:
        prefix_len = 6 if text.startswith(('wwu_', 'upwow_')) else 5
        return f'{text[:prefix_len]}***{text[-4:]}'
    return f'{text[:3]}***{text[-4:]}'


def _default_config_doc() -> dict:
    return {
        'schema': 'openedit.canvas_providers.v1',
        'providers': json.loads(json.dumps(DEFAULT_PROVIDERS)),
        'uploader': json.loads(json.dumps(DEFAULT_UPLOADER)),
        'updated_at': _now_iso(),
    }


def load_config(engine_dir=None) -> dict:
    """Load provider configuration from engine_dir/canvas-providers.json (includes secrets)."""
    path = config_path(engine_dir)
    if not path.is_file():
        return _default_config_doc()
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError):
        return _default_config_doc()
    doc = _default_config_doc()
    providers = raw.get('providers')
    if isinstance(providers, dict):
        for pid, entry in providers.items():
            if not isinstance(entry, dict):
                continue
            try:
                safe_id = _validate_provider_id(pid)
            except ValueError:
                continue
            base = dict(PROVIDER_TEMPLATES.get(safe_id, {
                'id': safe_id,
                'name': safe_id,
                'kind': 'custom',
                'base_url': '',
                'catalog_url': '',
                'api_key': '',
                'route_keys': {},
                'protocol': 'openai-tasks',
                'download_auth': 'same_origin',
                'enabled': True,
                'notes': '',
                'models': [],
            }))
            base.setdefault('api_key', '')
            base.setdefault('route_keys', {})
            base.setdefault('enabled', True)
            base.setdefault('models', [])
            base.update(entry)
            base['id'] = safe_id
            if not isinstance(base.get('route_keys'), dict):
                base['route_keys'] = {}
            if not isinstance(base.get('models'), list):
                base['models'] = []
            doc['providers'][safe_id] = base
    uploader = raw.get('uploader')
    if isinstance(uploader, dict):
        merged = dict(DEFAULT_UPLOADER)
        merged.update(uploader)
        if merged.get('mode') not in ('none', 'custom_http', 'litterbox', 'uguu'):
            merged['mode'] = 'none'
        if not isinstance(merged.get('headers'), dict):
            merged['headers'] = {}
        doc['uploader'] = merged
    if raw.get('updated_at'):
        doc['updated_at'] = str(raw['updated_at'])
    return doc


def save_config(doc: dict, engine_dir=None) -> Path:
    """Persist provider config atomically."""
    doc = dict(doc)
    doc['schema'] = 'openedit.canvas_providers.v1'
    doc['updated_at'] = _now_iso()
    path = config_path(engine_dir)
    runtime_common.write_json_atomic(path, doc)
    try:
        if os.name != 'nt':
            os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def update_providers_config(payload: dict, engine_dir=None) -> dict:
    """Merge UI/MCP provider updates while preserving masked/omitted existing keys."""
    doc = load_config(engine_dir)
    incoming_providers = payload.get('providers')
    if isinstance(incoming_providers, dict):
        # Support deleting custom providers via explicit remove_ids
        pass
    for remove_id in (payload.get('remove_ids') or []):
        try:
            rid = _validate_provider_id(remove_id)
        except ValueError:
            continue
        removed = doc['providers'].pop(rid, None)
        if removed is not None:
            catalog_cache_path(rid, engine_dir).unlink(missing_ok=True)

    if isinstance(incoming_providers, list):
        incoming_map = {}
        for item in incoming_providers:
            if isinstance(item, dict) and item.get('id'):
                incoming_map[str(item['id'])] = item
    elif isinstance(incoming_providers, dict):
        incoming_map = incoming_providers
    else:
        incoming_map = {}

    for pid, patch in incoming_map.items():
        if not isinstance(patch, dict):
            continue
        safe_id = _validate_provider_id(pid)
        prev = doc['providers'].get(safe_id)
        is_new = prev is None
        default_kind = str(patch.get('kind') or ('up8' if patch.get('protocol') == up8_provider.UP8_PROTOCOL else 'custom')).strip()
        default_proto = up8_provider.UP8_PROTOCOL if default_kind == 'up8' else 'openai-tasks'
        default_dl_auth = 'never' if default_kind == 'up8' else 'same_origin'
        existing = dict(prev or {
            'id': safe_id,
            'name': str(patch.get('name') or safe_id).strip(),
            'kind': default_kind,
            'base_url': '',
            'catalog_url': '',
            'api_key': '',
            'route_keys': {},
            'protocol': default_proto,
            'download_auth': default_dl_auth,
            'enabled': True,
            'notes': '',
            'models': [],
        })
        for field in ('name', 'notes'):
            if field in patch and patch[field] is not None:
                existing[field] = str(patch[field]).strip()
        if 'kind' in patch and patch['kind'] in ('orbis', 'wuwu', 'up8', 'custom'):
            existing['kind'] = patch['kind']
        if 'protocol' in patch and patch['protocol'] in ('auto', 'openai-tasks', 'openai-images', 'wuwu-videos', up8_provider.UP8_PROTOCOL):
            existing['protocol'] = patch['protocol']
        if existing.get('protocol') == up8_provider.UP8_PROTOCOL:
            existing['kind'] = 'up8'
        elif existing.get('kind') == 'up8':
            existing['protocol'] = up8_provider.UP8_PROTOCOL
        if 'download_auth' in patch and patch['download_auth'] in ('same_origin', 'always', 'never'):
            existing['download_auth'] = patch['download_auth']
        elif is_new and existing.get('kind') == 'up8':
            existing['download_auth'] = 'never'
        if 'enabled' in patch:
            existing['enabled'] = bool(patch['enabled'])
        if 'base_url' in patch and patch['base_url'] is not None:
            raw_url = _validate_http_url(patch['base_url'], 'base_url', allow_empty=(safe_id in PROVIDER_TEMPLATES))
            if raw_url and up8_provider.is_up8_provider(existing):
                raw_url = up8_provider.normalize_up8_base_url(raw_url)
            existing['base_url'] = raw_url
        elif existing.get('base_url') and up8_provider.is_up8_provider(existing):
            existing['base_url'] = up8_provider.normalize_up8_base_url(existing['base_url'])
        if 'catalog_url' in patch and patch['catalog_url'] is not None:
            existing['catalog_url'] = _validate_http_url(patch['catalog_url'], 'catalog_url', allow_empty=True)
        if 'clear_api_key' in patch and patch['clear_api_key']:
            existing['api_key'] = ''
        elif 'api_key' in patch and isinstance(patch['api_key'], str):
            raw_key = patch['api_key'].strip()
            if raw_key and '***' not in raw_key:
                existing['api_key'] = raw_key
        if 'route_keys' in patch and isinstance(patch['route_keys'], dict):
            merged_rk = dict(existing.get('route_keys') or {})
            for rk, rv in patch['route_keys'].items():
                rk_s = str(rk).strip()
                if not rk_s:
                    continue
                if rv is None or str(rv).strip() == '':
                    merged_rk.pop(rk_s, None)
                elif '***' not in str(rv):
                    merged_rk[rk_s] = str(rv).strip()
            existing['route_keys'] = merged_rk
        if 'models' in patch and isinstance(patch['models'], list):
            existing['models'] = [m for m in patch['models'] if isinstance(m, dict) and m.get('id')]
        if 'model_rate' in patch:
            if safe_id not in doc['providers'] or existing.get('kind') != 'custom':
                raise ValueError('Local model rates require an existing custom provider.')
            rate = patch['model_rate']
            mid = str(rate.get('model') or '').strip() if isinstance(rate, dict) else ''
            if not mid:
                raise ValueError('Model ID is required.')
            rates = existing.setdefault('local_rates', {})
            if rate.get('clear'):
                rates.pop(mid, None)
            else:
                mode = rate.get('mode') or 'fixed_request'
                currency = str(rate.get('currency') or '').strip().upper()
                if mode not in ('fixed_request', 'per_second') or not currency or currency == 'UNKNOWN':
                    raise ValueError('Choose a currency and a fixed or per-second model rate.')
                amount = float(_nonnegative_amount(rate.get('amount')))
                if mode == 'per_second' and _custom_models(existing, [{'id': mid}])[0]['modality'] == 'image':
                    raise ValueError('Image prices must be per request.')
                unit = '秒' if mode == 'per_second' else '次'
                rates[mid] = dict(local=True, mode=mode, base=amount, currency=currency,
                                  summary=f'{amount:g} {currency}/{unit}')
        if prev is not None and (up8_provider.is_up8_provider(prev) or up8_provider.is_up8_provider(existing)):
            changed = any(
                (prev.get(k) or '') != (existing.get(k) or '')
                for k in ('kind', 'protocol', 'base_url', 'api_key')
            )
            if changed:
                catalog_cache_path(safe_id, engine_dir).unlink(missing_ok=True)
        doc['providers'][safe_id] = existing

    uploader_patch = payload.get('uploader')
    if isinstance(uploader_patch, dict):
        u = dict(doc.get('uploader') or DEFAULT_UPLOADER)
        if uploader_patch.get('mode') in ('none', 'custom_http', 'litterbox', 'uguu'):
            u['mode'] = uploader_patch['mode']
        if 'url' in uploader_patch:
            u['url'] = _validate_http_url(uploader_patch.get('url') or '', 'uploader.url', allow_empty=True)
        if 'field' in uploader_patch and uploader_patch['field']:
            u['field'] = str(uploader_patch['field']).strip()
        if 'json_path' in uploader_patch and uploader_patch['json_path']:
            u['json_path'] = str(uploader_patch['json_path']).strip()
        if 'ttl_hours' in uploader_patch:
            try:
                u['ttl_hours'] = max(1, min(168, int(uploader_patch['ttl_hours'])))
            except (TypeError, ValueError):
                pass
        if 'headers' in uploader_patch and isinstance(uploader_patch['headers'], dict):
            merged_h = dict(u.get('headers') or {})
            for hk, hv in uploader_patch['headers'].items():
                hks = str(hk).strip()
                if not hks:
                    continue
                if hv is None or str(hv).strip() == '':
                    merged_h.pop(hks, None)
                elif '***' not in str(hv):
                    merged_h[hks] = str(hv).strip()
            u['headers'] = merged_h
        doc['uploader'] = u

    save_config(doc, engine_dir)
    return mask_provider_config(doc, engine_dir=engine_dir)


def load_cached_catalog(provider_id: str, engine_dir=None) -> dict | None:
    path = catalog_cache_path(provider_id, engine_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def save_cached_catalog(provider_id: str, catalog: dict, engine_dir=None) -> Path:
    path = catalog_cache_path(provider_id, engine_dir)
    runtime_common.write_json_atomic(path, catalog)
    return path


def mask_provider_config(doc: dict | None = None, *, engine_dir=None, include_models: bool = True) -> dict:
    """Return UI/MCP-safe provider config with API keys masked and cached catalog merged."""
    cfg = doc if doc is not None else load_config(engine_dir)
    providers_out = []
    for pid, p in (cfg.get('providers') or {}).items():
        cache = load_cached_catalog(pid, engine_dir) if include_models else None
        if cache is not None and up8_provider.is_up8_provider(p) and not _up8_cache_matches(p, cache):
            cache = None
        models = _effective_models(p, cache) if include_models else []
        raw_rk = p.get('route_keys') or {}
        masked_rk = {rk: mask_secret(rv) for rk, rv in raw_rk.items() if rv}
        providers_out.append({
            'id': pid,
            'name': p.get('name') or pid,
            'kind': p.get('kind') or 'custom',
            'base_url': p.get('base_url') or '',
            'catalog_url': p.get('catalog_url') or '',
            'has_api_key': bool(str(p.get('api_key') or '').strip()),
            'api_key_masked': mask_secret(p.get('api_key') or ''),
            'route_keys_masked': masked_rk,
            'protocol': p.get('protocol') or 'auto',
            'download_auth': p.get('download_auth') or 'same_origin',
            'enabled': bool(p.get('enabled', True)),
            'notes': p.get('notes') or '',
            'is_builtin': False,
            'catalog_synced_at': (cache or {}).get('synced_at'),
            'model_count': len(models),
            'models': models if include_models else [],
        })
    uploader = dict(cfg.get('uploader') or DEFAULT_UPLOADER)
    raw_headers = uploader.get('headers') or {}
    uploader['headers_masked'] = {
        hk: (mask_secret(hv) if any(tok in hk.lower() for tok in ('auth', 'key', 'token', 'secret')) else str(hv))
        for hk, hv in raw_headers.items()
    }
    uploader.pop('headers', None)
    return {
        'schema': 'openedit.canvas_providers.v1',
        'config_path': str(config_path(engine_dir)),
        'providers': providers_out,
        'templates': list(PROVIDER_TEMPLATES.values()),
        'uploader': uploader,
        'updated_at': cfg.get('updated_at'),
    }


def _http_json(url: str, *, method: str = 'GET', headers: dict | None = None, payload: dict | None = None, timeout: int = _DEFAULT_TIMEOUT) -> dict | list:
    req_headers = {'User-Agent': _USER_AGENT, 'Accept': 'application/json'}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        req_headers.setdefault('Content-Type', 'application/json')
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='replace')
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        body = ''
        try:
            body = exc.read().decode('utf-8', errors='replace')[:1000]
        except Exception:
            pass
        raise RuntimeError(f'HTTP {exc.code} {url}: {body or exc.reason}') from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f'Network error calling {url}: {exc.reason}') from exc


def _http_download(url: str, dest: Path, *, headers: dict | None = None, timeout: int = 180) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req_headers = {'User-Agent': _USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method='GET')
    tmp = dest.with_name(f'.{dest.name}.{uuid.uuid4().hex}.part')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open('wb') as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        os.replace(tmp, dest)
        return dest
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f'Download failed HTTP {exc.code} for {url}: {exc.reason}') from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _parse_orbis_spec_item_map(offering: dict) -> dict:
    spec = offering.get('spec') or {}
    items = spec.get('items') or []
    notes = (spec.get('notes') or {}).get('values') or []
    notes_text = '\n'.join(str(n) for n in notes)
    capabilities = list(offering.get('capabilities') or (spec.get('capabilities') or {}).get('values') or [])
    access_protocols = []
    for acc in (offering.get('access') or []):
        for p in (acc.get('protocols') or []):
            if p not in access_protocols:
                access_protocols.append(p)

    # Determine endpoint protocol: some image offerings (e.g. orbis/seedream-5.5-exclusive & midjourney-v9)
    # explicitly instruct POST /v1/tasks in access.protocols or spec.notes.
    is_async_tasks = (
        'openai-video' in access_protocols
        or 'POST /v1/tasks' in notes_text
        or '/v1/tasks' in notes_text
    )
    protocol = 'openai-tasks' if is_async_tasks else 'openai-images'

    duration_field = 'duration_sec'
    durations = None
    resolution_field = None
    resolutions = []
    default_resolution = None
    aspect_field = 'aspect_ratio'
    aspects = []
    default_aspect = None
    ref_images_field = None
    max_ref_images = 0
    style_images_field = None
    max_style_images = 0
    ref_videos_field = None
    max_ref_videos = 0
    ref_audios_field = None
    max_ref_audios = 0
    prompt_max_chars = 8000
    extra_fields = {}
    audio_toggle_field = None
    n_max = 1
    format_field = None
    formats = []
    background_field = None
    backgrounds = []
    first_last_frame = (
        'first_last_frame' in capabilities
        or '首尾帧' in notes_text
        or 'last_image_url' in notes_text
        or '尾帧' in notes_text
    )
    first_frame_field = 'image_url' if 'image_url' in notes_text else 'first_frame'
    last_frame_field = 'last_image_url' if 'last_image_url' in notes_text else 'last_frame'

    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get('key') or '')
        field = item.get('field')
        itype = str(item.get('type') or '')
        if itype == 'unsupported':
            continue
        if key == 'duration' and field:
            duration_field = field
            if itype == 'range':
                durations = {
                    'min': item.get('min'),
                    'max': item.get('max'),
                    'values': None,
                    'default': item.get('default') if item.get('default') is not None else item.get('min'),
                }
            elif itype == 'enum' and item.get('values'):
                durations = {
                    'min': min(item['values']),
                    'max': max(item['values']),
                    'values': list(item['values']),
                    'default': item.get('default') if item.get('default') is not None else item['values'][0],
                }
        elif key in ('resolution', 'x_image_spec') and field:
            if itype == 'enum' and item.get('values'):
                resolution_field = field
                resolutions = [str(v) for v in item['values']]
                default_resolution = str(item.get('default') or resolutions[0])
            elif itype == 'text' and not resolution_field:
                resolution_field = field
                if field == 'size':
                    resolutions = ['1024x1024', '2048x2048', '1920x1080', '1080x1920']
                    default_resolution = '2048x2048'
        elif key == 'aspect_ratio' and field:
            aspect_field = field
            if itype == 'enum' and item.get('values'):
                aspects = [str(v) for v in item['values']]
                default_aspect = str(item.get('default') or aspects[0])
        elif key == 'reference_images' and field:
            ref_images_field = field
            max_ref_images = int(item.get('max') or 0)
        elif key == 'x_style_reference_images' and field:
            style_images_field = field
            max_style_images = int(item.get('max') or 0)
        elif key == 'reference_videos' and field:
            ref_videos_field = field
            max_ref_videos = int(item.get('max') or 0)
        elif key == 'reference_audios' and field:
            ref_audios_field = field
            max_ref_audios = int(item.get('max') or 0)
        elif key == 'prompt_length':
            if item.get('max'):
                prompt_max_chars = int(item['max'])
        elif key == 'generate_audio' and field:
            audio_toggle_field = field
            if itype == 'enum' and item.get('values'):
                extra_fields[field] = item['values'][0] if item.get('default') is None else item['default']
        elif key == 'n' and field:
            if itype == 'range' and item.get('max'):
                n_max = int(item['max'])
        elif key == 'format' and field and itype == 'enum' and item.get('values'):
            format_field = field
            formats = [str(v) for v in item['values']]
        elif key == 'transparent_background' and field and itype == 'enum' and item.get('values'):
            background_field = field
            backgrounds = [str(v) for v in item['values']]

    # Fallback parameters if spec.items omitted aspect/resolution
    for p in (offering.get('parameters') or []):
        pname = p.get('name')
        rule = ((p.get('declaration') or {}).get('rule') or {})
        if pname == 'aspect_ratio' and not aspects and rule.get('enum'):
            aspects = [str(v) for v in rule['enum']]
            default_aspect = str(rule.get('default') or aspects[0])
        elif pname == 'resolution' and not resolutions and rule.get('enum'):
            resolution_field = resolution_field or 'resolution'
            resolutions = [str(v) for v in rule['enum']]
            default_resolution = str(rule.get('default') or resolutions[0])

    if not aspects:
        aspects = ['16:9', '9:16', '1:1', '4:3', '3:4']
        default_aspect = default_aspect or '16:9'

    # Pricing rule extraction
    pricing = {'currency': 'CNY', 'mode': 'unknown', 'base': None, 'factors': [], 'summary': ''}
    prices = offering.get('prices') or []
    if prices and isinstance(prices[0], dict):
        p0 = prices[0]
        pricing['currency'] = str(p0.get('currency') or 'CNY')
        rule = p0.get('rule') or {}
        if rule.get('base') is not None:
            try:
                base_val = float(rule['base'])
                factors = list(rule.get('factors') or [])
                has_dur_factor = any(f.get('param') in ('duration_sec', 'duration') for f in factors)
                pricing['base'] = base_val
                pricing['factors'] = factors
                pricing['mode'] = 'per_second' if has_dur_factor else 'fixed_request'
                if has_dur_factor:
                    pricing['summary'] = f'¥{base_val:.3f}/秒 起'
                else:
                    pricing['summary'] = f'¥{base_val:.2f}/次'
            except (TypeError, ValueError):
                pass
        elif p0.get('components'):
            c0 = p0['components'][0]
            try:
                amt = float(c0.get('amount'))
                pricing['base'] = amt
                pricing['mode'] = 'fixed_request'
                pricing['summary'] = f'¥{amt:.2f}/次'
            except (TypeError, ValueError):
                pass

    return {
        'offering_key': str(offering.get('offering_key') or ''),
        'route_name': str(offering.get('name') or offering.get('source_label') or offering.get('offering_key') or ''),
        'source_key': str(offering.get('source_key') or ''),
        'invocation_id': str(offering.get('invocation_id') or ''),
        'protocol': protocol,
        'access_protocols': access_protocols,
        'callable': bool(offering.get('callable', True)),
        'recommended': bool(offering.get('recommended', False)),
        'capabilities': capabilities,
        'durations': durations,
        'duration_field': duration_field,
        'resolutions': resolutions,
        'resolution_field': resolution_field,
        'default_resolution': default_resolution,
        'aspects': aspects,
        'aspect_field': aspect_field,
        'default_aspect': default_aspect,
        'ref_images_field': ref_images_field,
        'max_ref_images': max_ref_images,
        'style_images_field': style_images_field,
        'max_style_images': max_style_images,
        'ref_videos_field': ref_videos_field,
        'max_ref_videos': max_ref_videos,
        'ref_audios_field': ref_audios_field,
        'max_ref_audios': max_ref_audios,
        'first_last_frame': first_last_frame,
        'first_frame_field': first_frame_field,
        'last_frame_field': last_frame_field,
        'frame_exclusive_with_refs': False,
        'audio_toggle_field': audio_toggle_field,
        'n_max': n_max,
        'format_field': format_field,
        'formats': formats,
        'background_field': background_field,
        'backgrounds': backgrounds,
        'prompt_max_chars': prompt_max_chars,
        'extra_fields': extra_fields,
        'notes': [str(n) for n in notes],
        'pricing': pricing,
    }


def normalize_orbis_model_detail(detail_json: dict) -> dict | None:
    """Convert Orbis /api/catalog/model payload into uniform canvas model entry."""
    data = detail_json.get('data') if isinstance(detail_json, dict) else None
    m = (data or {}).get('model') if isinstance(data, dict) else None
    if not isinstance(m, dict):
        return None
    modality = str(m.get('modality') or '').lower()
    if modality not in ('image', 'video'):
        outs = [str(x).lower() for x in (m.get('output_modalities') or [])]
        if 'video' in outs:
            modality = 'video'
        elif 'image' in outs:
            modality = 'image'
        else:
            return None
    offerings = [
        _parse_orbis_spec_item_map(off)
        for off in (m.get('offerings') or [])
        if isinstance(off, dict) and off.get('availability', 'available') == 'available'
    ]
    if not offerings:
        return None
    default_off = next((o for o in offerings if o['recommended']), offerings[0])
    return {
        'id': str(m.get('configured_model_id') or default_off['invocation_id'] or m.get('model_key')),
        'model_key': str(m.get('model_key') or ''),
        'display_name': str(m.get('name') or m.get('configured_model_id') or ''),
        'vendor': str(m.get('provider') or ''),
        'modality': modality,
        'description': str(m.get('description') or ''),
        'default_offering_key': default_off['offering_key'],
        'offerings': offerings,
    }


def sync_orbis_catalog(provider: dict, *, engine_dir=None, timeout: int = 20) -> dict:
    """Fetch anonymous Orbis catalog + per-model offering specs (image & video models only)."""
    base_catalog_url = provider.get('catalog_url') or ORBIS_CATALOG_URL
    listing = _http_json(base_catalog_url, timeout=timeout)
    raw_models = (((listing or {}).get('data') or {}).get('models') or [])
    media_keys = []
    for item in raw_models:
        if not isinstance(item, dict):
            continue
        mod = str(item.get('modality') or '').lower()
        outs = [str(x).lower() for x in (item.get('output_modalities') or [])]
        if mod in ('image', 'video') or 'image' in outs or 'video' in outs:
            mk = item.get('model_key')
            if mk:
                media_keys.append(str(mk))

    models = []
    errors = []

    def _fetch_one(mk: str):
        url = ORBIS_MODEL_DETAIL_URL.format(key=urllib.parse.quote(mk, safe=''))
        try:
            detail = _http_json(url, timeout=timeout)
            return mk, normalize_orbis_model_detail(detail), None
        except Exception as exc:
            return mk, None, str(exc)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for mk, entry, err in pool.map(_fetch_one, media_keys):
            if err is not None:
                errors.append({'model_key': mk, 'error': err})
            elif entry:
                models.append(entry)

    catalog = {
        'provider_id': provider['id'],
        'source_url': base_catalog_url,
        'synced_at': _now_iso(),
        'models': models,
        'errors': errors,
    }
    save_cached_catalog(provider['id'], catalog, engine_dir)
    return catalog


def normalize_wuwu_catalog(raw_json: dict, *, provider_id: str = 'wuwu') -> dict:
    """Convert Wuwu /v1/public/catalog.json into uniform canvas model entries."""
    items = raw_json.get('data') if isinstance(raw_json, dict) else []
    models = []
    for item in (items or []):
        if not isinstance(item, dict) or not item.get('id'):
            continue
        if item.get('available') is False:
            continue
        cap = str(item.get('capability') or 'video').lower()
        if cap not in ('video', 'image'):
            continue
        price_obj = item.get('price') or {}
        if not price_obj and item.get('pricing'):
            price_obj = item['pricing'][0]
        billing_mode = str(price_obj.get('billing_mode') or 'fixed_request')
        unit_credits = price_obj.get('unit_credits')
        summary = '未报价'
        if unit_credits is not None:
            unit_credits = float(unit_credits)
            summary = f'{unit_credits:g} 积分/秒' if billing_mode == 'per_second' else f'{unit_credits:g} 积分/次'
        resolutions = [str(r) for r in (item.get('resolutions') or ['720p'])]
        aspects = [str(r) for r in (item.get('ratios') or ['16:9', '9:16'])]
        defaults = item.get('default_options') or {}
        durs = item.get('durations') or {'min': 4, 'max': 15, 'values': None, 'default': 5}
        frame_mode = str(item.get('frame_mode') or '')
        offering = {
            'offering_key': f"{provider_id}/{item['id']}",
            'route_name': str(item.get('channel_id') or 'Wuwu 默认线路'),
            'source_key': str(item.get('channel_id') or ''),
            'invocation_id': str(item['id']),
            'protocol': 'wuwu-videos',
            'access_protocols': ['wuwu-videos'],
            'callable': True,
            'recommended': True,
            'capabilities': list(item.get('operations') or []),
            'durations': durs,
            'duration_field': 'duration',
            'resolutions': resolutions,
            'resolution_field': 'resolution',
            'default_resolution': str(defaults.get('vquality') or resolutions[0]),
            'aspects': aspects,
            'aspect_field': 'aspect_ratio',
            'default_aspect': str(defaults.get('size') or aspects[0]),
            'ref_images_field': 'reference_images',
            'max_ref_images': int(item.get('max_reference_images') or 0),
            'style_images_field': None,
            'max_style_images': 0,
            'ref_videos_field': 'reference_videos',
            'max_ref_videos': int(item.get('max_reference_videos') or 0),
            'ref_audios_field': 'reference_audios',
            'max_ref_audios': int(item.get('max_reference_audios') or 0),
            'max_combined_reference_media': int(item.get('max_combined_reference_media') or 0),
            'first_last_frame': 'first_last' in frame_mode or 'image_to_video' in (item.get('operations') or []),
            'first_frame_field': 'first_frame',
            'last_frame_field': 'last_frame',
            'frame_exclusive_with_refs': True,
            'audio_toggle_field': None,
            'n_max': 1,
            'format_field': None,
            'formats': [],
            'background_field': None,
            'backgrounds': [],
            'prompt_max_chars': int(item.get('prompt_max_chars') or 8000),
            'extra_fields': {},
            'notes': ['不支持 API 取消任务；失败自动退回积分；参考图不可与首尾帧混用。'],
            'pricing': {
                'currency': 'credits',
                'mode': billing_mode,
                'base': unit_credits,
                'factors': [],
                'summary': summary,
                'tiers': list(item.get('pricing') or []),
            },
        }
        models.append({
            'id': str(item['id']),
            'model_key': str(item['id']),
            'display_name': str(item.get('display_name') or item['id']),
            'vendor': 'Wuwu',
            'modality': cap,
            'description': '',
            'default_offering_key': offering['offering_key'],
            'offerings': [offering],
        })
    return {
        'provider_id': provider_id,
        'source_url': WUWU_CATALOG_URL,
        'synced_at': _now_iso(),
        'models': models,
        'errors': [],
    }


def sync_wuwu_catalog(provider: dict, *, engine_dir=None, timeout: int = 20) -> dict:
    url = provider.get('catalog_url') or WUWU_CATALOG_URL
    raw = _http_json(url, timeout=timeout)
    catalog = normalize_wuwu_catalog(raw, provider_id=provider['id'])
    catalog['source_url'] = url
    save_cached_catalog(provider['id'], catalog, engine_dir)
    return catalog


def sync_up8_catalog(provider: dict, *, engine_dir=None, timeout: int = 20) -> dict:
    api_key = str(provider.get('api_key') or '').strip()
    if not api_key:
        raise ValueError('UpUp（UP8）需要填写 API Key 后才能同步模型目录（不支持匿名拉取）。')
    raw_base = provider.get('base_url') or up8_provider.UP8_DEFAULT_BASE_URL
    base = up8_provider.normalize_up8_base_url(_validate_http_url(raw_base, 'provider.base_url'))
    raw = up8_provider.up8_http_json(f'{base}/v1/models', api_key=api_key, timeout=timeout, retryable=True)
    catalog = up8_provider.normalize_up8_catalog(
        raw if isinstance(raw, dict) else {},
        provider_id=provider['id'],
        base_url=base,
        base_url_digest=_fingerprint(base),
        api_key_digest=_fingerprint(api_key),
    )
    save_cached_catalog(provider['id'], catalog, engine_dir)
    return catalog


def sync_custom_catalog(provider: dict, *, engine_dir=None, timeout: int = 20) -> dict:
    base = str(provider.get('base_url') or '').rstrip('/')
    catalog_url = provider.get('catalog_url') or (f'{base}/v1/models' if base else '')
    if not catalog_url:
        raise ValueError('Custom provider has no base_url or catalog_url configured')
    headers = {}
    if provider.get('api_key'):
        headers['Authorization'] = f"Bearer {provider['api_key']}"
    raw = _http_json(catalog_url, headers=headers, timeout=timeout)
    # Auto-detect Wuwu catalog shape
    if isinstance(raw, dict) and isinstance(raw.get('data'), list) and raw['data'] and 'max_reference_images' in raw['data'][0]:
        catalog = normalize_wuwu_catalog(raw, provider_id=provider['id'])
        catalog['source_url'] = catalog_url
        save_cached_catalog(provider['id'], catalog, engine_dir)
        return catalog
    items = raw.get('data') if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    models = _custom_models(provider, items)
    catalog = {
        'provider_id': provider['id'],
        'source_url': catalog_url,
        'synced_at': _now_iso(),
        'models': models,
        'errors': [],
    }
    save_cached_catalog(provider['id'], catalog, engine_dir)
    return catalog


def _custom_models(provider, items):
    proto = provider.get('protocol') or 'openai-tasks'
    modality = 'image' if proto == 'openai-images' else 'video'
    models = []
    for item in (items or []):
        mid = str(item.get('id') or '') if isinstance(item, dict) else ''
        if not mid:
            continue
        mod = modality
        if any(k in mid.lower() for k in ('image', 'flux', 'seedream', 'midjourney', 'banana', 'mj')):
            mod = 'image'
        off = {
            'offering_key': f"{provider['id']}/{mid}",
            'route_name': provider.get('name') or provider['id'],
            'source_key': provider['id'],
            'invocation_id': mid,
            'protocol': 'openai-images' if mod == 'image' else (proto if proto != 'auto' else 'openai-tasks'),
            'access_protocols': [proto],
            'callable': True,
            'recommended': True,
            'capabilities': [],
            'durations': None if mod == 'image' else {'min': 4, 'max': 30, 'values': None, 'default': 5},
            'duration_field': 'duration' if proto == 'wuwu-videos' else 'duration_sec',
            'resolutions': ['1K', '2K'] if mod == 'image' else ['720p', '1080p'],
            'resolution_field': 'size' if mod == 'image' else 'resolution',
            'default_resolution': '1K' if mod == 'image' else '720p',
            'aspects': ['16:9', '9:16', '1:1', '4:3', '3:4'],
            'aspect_field': 'aspect_ratio',
            'default_aspect': '16:9',
            'ref_images_field': 'reference_images',
            'max_ref_images': 10,
            'style_images_field': None,
            'max_style_images': 0,
            'ref_videos_field': None,
            'max_ref_videos': 0,
            'ref_audios_field': None,
            'max_ref_audios': 0,
            'first_last_frame': mod == 'video',
            'first_frame_field': 'first_frame' if proto == 'wuwu-videos' else 'image_url',
            'last_frame_field': 'last_frame' if proto == 'wuwu-videos' else 'last_image_url',
            'frame_exclusive_with_refs': proto == 'wuwu-videos',
            'audio_toggle_field': None,
            'n_max': 1,
            'format_field': None,
            'formats': [],
            'background_field': None,
            'backgrounds': [],
            'prompt_max_chars': 8000,
            'extra_fields': {},
            'notes': [],
            'pricing': {'currency': 'unknown', 'mode': 'unknown', 'base': None, 'factors': [], 'summary': '自定义线路'},
        }
        models.append({
            'id': mid,
            'model_key': mid,
            'display_name': str(item.get('name') or mid),
            'vendor': provider.get('name') or 'Custom',
            'modality': mod,
            'description': '',
            'default_offering_key': off['offering_key'],
            'offerings': [off],
        })
    return models


def _up8_cache_matches(provider: dict, cache: dict | None) -> bool:
    if not isinstance(cache, dict):
        return False
    api_key = str(provider.get('api_key') or '').strip()
    if not api_key:
        return False
    base_raw = str(provider.get('base_url') or '').strip()
    if not base_raw:
        return False
    try:
        base = up8_provider.normalize_up8_base_url(base_raw)
    except ValueError:
        return False
    if cache.get('base_url_digest') and cache['base_url_digest'] != _fingerprint(base):
        return False
    if cache.get('api_key_digest') and cache['api_key_digest'] != _fingerprint(api_key):
        return False
    return True


def _effective_models(provider, cache):
    # A locally supplied estimate fills missing prices only. Never replace catalog billing rules.
    if up8_provider.is_up8_provider(provider):
        if not _up8_cache_matches(provider, cache):
            return []
        return list((cache or {}).get('models') or [])
    models = list((cache or {}).get('models') or provider.get('models') or [])
    rates = provider.get('local_rates') or {}
    if not rates or provider.get('kind') != 'custom':
        return models
    known = {m['id'] for m in models}
    models.extend(_custom_models(provider, [{'id': mid} for mid in rates if mid not in known]))
    for i, model in enumerate(models):
        rate = rates.get(model['id'])
        if not rate:
            continue
        offerings = []
        for offer in model.get('offerings', []):
            price = offer.get('pricing') or {}
            if (price.get('mode') in (None, 'unknown') and price.get('base') is None
                    and price.get('unit_credits') is None and not price.get('factors')):
                offer = {**offer, 'pricing': rate}
            offerings.append(offer)
        models[i] = {**model, 'offerings': offerings, 'local_rate': rate}
    return models


def sync_provider_catalog(provider_id: str | None = None, *, engine_dir=None) -> dict:
    doc = load_config(engine_dir)
    targets = [provider_id] if provider_id else list(doc['providers'].keys())
    results = {}
    for pid in targets:
        safe_id = _validate_provider_id(pid)
        prov = doc['providers'].get(safe_id)
        if not prov:
            results[safe_id] = {'status': 'failed', 'error': f'Unknown provider: {safe_id}'}
            continue
        try:
            kind = prov.get('kind') or 'custom'
            if up8_provider.is_up8_provider(prov):
                cat = sync_up8_catalog(prov, engine_dir=engine_dir)
            elif kind == 'orbis':
                cat = sync_orbis_catalog(prov, engine_dir=engine_dir)
            elif kind == 'wuwu':
                cat = sync_wuwu_catalog(prov, engine_dir=engine_dir)
            else:
                cat = sync_custom_catalog(prov, engine_dir=engine_dir)
            results[safe_id] = {
                'status': 'ok',
                'synced_at': cat['synced_at'],
                'model_count': len(cat['models']),
                'error_count': len(cat.get('errors') or []),
            }
        except Exception as exc:
            results[safe_id] = {'status': 'failed', 'error': str(exc)}
    return {
        'results': results,
        'config': mask_provider_config(doc, engine_dir=engine_dir),
    }


def resolve_model_offering(provider_id: str, model_id: str, offering_key: str | None = None, *, engine_dir=None) -> tuple[dict, dict, dict]:
    """Return (provider_cfg, model_entry, offering_dict) from config + cached catalog."""
    doc = load_config(engine_dir)
    pid = _validate_provider_id(provider_id)
    prov = doc['providers'].get(pid)
    if not prov:
        raise ValueError(f'Unknown provider: {pid}')
    cache = load_cached_catalog(pid, engine_dir)
    models = _effective_models(prov, cache)
    matched_model = None
    for m in models:
        if m.get('id') == model_id or m.get('model_key') == model_id:
            matched_model = m
            break
    if matched_model is None:
        raise ValueError(
            f'Model {model_id!r} not found in provider {pid!r} catalog (please sync catalog first).'
        )
    offerings = matched_model.get('offerings') or []
    if not offerings:
        raise ValueError(f'Model {model_id!r} has no available offerings')
    chosen = None
    if offering_key:
        chosen = next((o for o in offerings if o.get('offering_key') == offering_key or o.get('source_key') == offering_key), None)
    if chosen is None:
        default_key = matched_model.get('default_offering_key')
        chosen = next((o for o in offerings if o.get('offering_key') == default_key), offerings[0])
    return prov, matched_model, chosen


def _resolve_api_key(provider: dict, offering: dict) -> str:
    route_keys = provider.get('route_keys') or {}
    for candidate in (offering.get('offering_key'), offering.get('source_key'), offering.get('invocation_id')):
        if candidate and str(route_keys.get(candidate) or '').strip():
            return str(route_keys[candidate]).strip()
    return str(provider.get('api_key') or '').strip()


def _nonnegative_amount(value) -> Decimal:
    try:
        amount = Decimal(str(value))
        if amount.is_finite() and amount >= 0 and math.isfinite(float(amount)):
            return amount
    except (InvalidOperation, OverflowError, ValueError):
        pass
    raise ValueError('Expected a finite non-negative amount.')


def estimate_request_cost(offering: dict, params: dict | None = None) -> dict:
    """Compute an estimated cost from the configured price and request options."""
    params = dict(params or {})
    pricing = offering.get('pricing') or {}
    default_currency = 'credits' if pricing.get('unit_credits') is not None else 'unknown'
    currency = str(pricing.get('currency') or default_currency).strip()
    base = pricing.get('base', pricing.get('unit_credits'))
    mode = str(pricing.get('mode') or 'unknown')
    durations = offering.get('durations') or {}
    duration = params.get('duration')
    if duration is None:
        duration = params.get('duration_sec', durations.get('default'))
    params.update(duration=duration, duration_sec=duration)
    resolution = params.get('resolution') or params.get('quality') or params.get('spec') or offering.get('default_resolution')
    params.update(resolution=resolution, quality=resolution, spec=resolution)
    aspect = params.get('aspect_ratio') or params.get('aspect') or offering.get('default_aspect')
    params.update(aspect_ratio=aspect, aspect=aspect)
    factors = pricing.get('factors') or []
    try:
        total = _nonnegative_amount(base)
        breakdown = [f'base={total:g}']
        for factor in factors:
            name = factor.get('param')
            value = params.get(name)
            if value is None:
                value = factor.get('default')
            if factor.get('kind') == 'number':
                multiplier = _nonnegative_amount(value)
            elif factor.get('kind') == 'enum':
                matched = next((o for o in factor.get('options', []) if str(o.get('value')) == str(value)), {})
                multiplier = _nonnegative_amount(matched.get('ratio'))
            else:
                raise ValueError('Unknown pricing rule.')
            total *= multiplier
            breakdown.append(f'{name}=x{multiplier:g}')
        if mode == 'per_second' and not any(f.get('param') in ('duration', 'duration_sec') for f in factors):
            seconds = _nonnegative_amount(duration)
            total *= seconds
            breakdown.append(f'duration={seconds:g}s')
        if params.get('n') is not None and not any(f.get('param') == 'n' for f in factors):
            count = max(1, int(params['n']))
            total *= count
            if count > 1:
                breakdown.append(f'n={count}')
        amount = float(_nonnegative_amount(total))
    except (ArithmeticError, TypeError, ValueError):
        return {'amount': None, 'currency': currency, 'label': '未报价', 'breakdown': []}
    if currency.upper() == 'CNY':
        label = f'¥{total:.2f}'
    elif currency.lower() == 'credits':
        label = f'{total:g} 积分'
    else:
        label = f'{total:.2f} {currency}'
    return {
        'amount': amount,
        'currency': currency,
        'label': label,
        'breakdown': breakdown,
    }


def build_provider_payload(
    offering: dict,
    *,
    prompt: str,
    kind: str | None = None,
    params: dict | None = None,
    ref_images: list[str] | None = None,
    style_images: list[str] | None = None,
    first_frame: str | None = None,
    last_frame: str | None = None,
    ref_videos: list[str] | None = None,
    ref_audios: list[str] | None = None,
    idempotency_key: str | None = None,
    allow_dry_run_local_refs: bool = False,
) -> tuple[str, str, dict]:
    """Validate inputs against offering schema and return (protocol, endpoint_path, json_payload)."""
    protocol = str(offering.get('protocol') or 'openai-tasks')
    if protocol == up8_provider.UP8_PROTOCOL:
        return up8_provider.build_up8_payload(
            offering,
            prompt=prompt,
            kind=kind,
            params=params,
            ref_images=ref_images,
            style_images=style_images,
            first_frame=first_frame,
            last_frame=last_frame,
            ref_videos=ref_videos,
            ref_audios=ref_audios,
            allow_dry_run_local_refs=allow_dry_run_local_refs,
        )
    params = params or {}
    text = str(prompt or '').strip()
    if not text:
        raise ValueError('Prompt must not be empty')
    max_chars = int(offering.get('prompt_max_chars') or 8000)
    if len(text) > max_chars:
        raise ValueError(f'Prompt length {len(text)} exceeds model limit {max_chars} chars')

    ref_images = [str(u).strip() for u in (ref_images or []) if str(u).strip()]
    style_images = [str(u).strip() for u in (style_images or []) if str(u).strip()]
    ref_videos = [str(u).strip() for u in (ref_videos or []) if str(u).strip()]
    ref_audios = [str(u).strip() for u in (ref_audios or []) if str(u).strip()]
    ff = str(first_frame or '').strip() or None
    lf = str(last_frame or '').strip() or None

    if lf and not ff:
        raise ValueError('尾帧（last_frame）必须与首帧（first_frame）同时提供。')

    protocol = str(offering.get('protocol') or 'openai-tasks')
    if offering.get('frame_exclusive_with_refs') and ref_images and (ff or lf):
        raise ValueError('当前 Wuwu 线路限制：普通参考图（reference_images）不可与首尾帧（first_frame / last_frame）混用。')

    max_ri = int(offering.get('max_ref_images') or 0)
    if ref_images and len(ref_images) > max_ri:
        raise ValueError(f'参考图数量 {len(ref_images)} 超过该线路上限 {max_ri} 张。')
    max_si = int(offering.get('max_style_images') or 0)
    if style_images and len(style_images) > max_si:
        raise ValueError(f'风格参考图数量 {len(style_images)} 超过该线路上限 {max_si} 张。')
    max_rv = int(offering.get('max_ref_videos') or 0)
    if ref_videos and len(ref_videos) > max_rv:
        raise ValueError(f'参考视频数量 {len(ref_videos)} 超过该线路上限 {max_rv} 段。')
    max_ra = int(offering.get('max_ref_audios') or 0)
    if ref_audios and len(ref_audios) > max_ra:
        raise ValueError(f'参考音频数量 {len(ref_audios)} 超过该线路上限 {max_ra} 段。')

    payload: dict = {
        'model': offering.get('invocation_id') or offering.get('model_id'),
        'prompt': text,
    }

    # Duration
    dur_spec = offering.get('durations')
    dur_val = params.get('duration') if params.get('duration') is not None else params.get('duration_sec')
    if dur_spec is not None and dur_val is not None:
        dur_int = int(round(float(dur_val)))
        if dur_spec.get('values'):
            allowed = [int(v) for v in dur_spec['values']]
            if dur_int not in allowed:
                raise ValueError(f'Duration {dur_int}s not in allowed values {allowed}')
        else:
            dmin = dur_spec.get('min')
            dmax = dur_spec.get('max')
            if dmin is not None and dur_int < int(dmin):
                raise ValueError(f'Duration {dur_int}s below model minimum {dmin}s')
            if dmax is not None and dur_int > int(dmax):
                raise ValueError(f'Duration {dur_int}s exceeds model maximum {dmax}s')
        payload[offering.get('duration_field') or 'duration_sec'] = dur_int

    # Aspect ratio
    aspect_val = params.get('aspect_ratio') or params.get('aspect')
    if aspect_val:
        payload[offering.get('aspect_field') or 'aspect_ratio'] = str(aspect_val)

    # Resolution / quality / spec
    res_field = offering.get('resolution_field')
    res_val = params.get('resolution') or params.get('quality') or params.get('spec')
    if res_field and res_val:
        payload[res_field] = str(res_val)

    # Optional image params
    if params.get('n') is not None and int(offering.get('n_max') or 1) > 1:
        payload['n'] = max(1, min(int(offering['n_max']), int(params['n'])))
    if offering.get('format_field') and params.get('output_format'):
        payload[offering['format_field']] = str(params['output_format'])
    if offering.get('background_field') and params.get('background'):
        payload[offering['background_field']] = str(params['background'])
    if offering.get('audio_toggle_field'):
        payload[offering['audio_toggle_field']] = bool(params.get('enable_audio', offering.get('extra_fields', {}).get(offering['audio_toggle_field'], True)))

    for ek, ev in (offering.get('extra_fields') or {}).items():
        payload.setdefault(ek, ev)

    # Reference media fields mapped verbatim from offering schema
    if ref_images:
        ri_field = offering.get('ref_images_field') or 'reference_images'
        payload[ri_field] = ref_images
    if style_images and offering.get('style_images_field'):
        payload[offering['style_images_field']] = style_images
    if ref_videos and offering.get('ref_videos_field'):
        payload[offering['ref_videos_field']] = ref_videos
    if ref_audios and offering.get('ref_audios_field'):
        payload[offering['ref_audios_field']] = ref_audios
    if ff:
        payload[offering.get('first_frame_field') or 'image_url'] = ff
    if lf:
        payload[offering.get('last_frame_field') or 'last_image_url'] = lf

    if protocol == 'wuwu-videos':
        if not idempotency_key:
            idempotency_key = f'openedit-{uuid.uuid4().hex}'
        payload['idempotency_key'] = str(idempotency_key)[:160]
        return 'wuwu-videos', '/v1/videos', payload
    if protocol == 'openai-images':
        return 'openai-images', '/v1/images/generations', payload
    return 'openai-tasks', '/v1/tasks', payload


def generation_preflight(
    offering: dict, *, kind: str, prompt: str, params: dict | None = None,
    budget: float | None = None, force: bool = False, dry_run: bool = False,
    allow_local_refs: bool = False, genre: str | None = None, medium: str | None = None, **media,
) -> dict:
    """Validate payload, creative blockers and single-request budget without I/O."""
    import prompt_guard

    if kind not in ('image', 'video'):
        raise ValueError('Generation kind must be image or video.')
    protocol, endpoint, payload = build_provider_payload(
        offering, prompt=prompt, kind=kind, params=params,
        allow_dry_run_local_refs=bool(dry_run or allow_local_refs), **media,
    )
    # Quote the rounded/clamped values actually sent, including custom field names or nested UpUp parameters.
    nested = payload.get('parameters') if isinstance(payload.get('parameters'), dict) else {}
    quoted_params = {**(params or {}), **payload, **nested}
    duration_val = (
        nested.get('durationSeconds')
        if protocol == up8_provider.UP8_PROTOCOL
        else payload.get(offering.get('duration_field') or 'duration_sec')
    )
    if duration_val is None:
        duration_val = (offering.get('durations') or {}).get('default')
    resolution_val = (
        nested.get('resolution') or nested.get('quality')
        if protocol == up8_provider.UP8_PROTOCOL
        else payload.get(offering.get('resolution_field'))
    )
    aspect_val = (
        nested.get('aspectRatio')
        if protocol == up8_provider.UP8_PROTOCOL
        else payload.get(offering.get('aspect_field') or 'aspect_ratio')
    )
    count_val = nested.get('count', 1) if protocol == up8_provider.UP8_PROTOCOL else payload.get('n', 1)
    quoted_params.update(
        duration=duration_val,
        resolution=resolution_val,
        aspect_ratio=aspect_val or quoted_params.get('aspect_ratio'),
        n=count_val,
    )
    quoted_params.update(
        duration_sec=quoted_params['duration'], quality=quoted_params['resolution'], spec=quoted_params['resolution'],
    )
    guard = prompt_guard.lint_generation_blockers(
        prompt,
        refs=list(media.get('ref_images') or []) + list(media.get('style_images') or []),
        is_video=(kind == 'video'),
        model=offering.get('invocation_id') or offering.get('model_id'),
        duration=quoted_params['duration'],
        aspect=quoted_params.get('aspect_ratio'),
        has_initial_frame=bool(media.get('first_frame')),
        has_end_frame=bool(media.get('last_frame')),
        genre=genre,
        medium=medium,
    )
    guard['forced'] = bool(force and guard['blockers'])
    cost = estimate_request_cost(offering, quoted_params)
    if protocol == up8_provider.UP8_PROTOCOL:
        cost = {**cost, 'source': 'local_catalog'}
    limit = _nonnegative_amount(budget) if budget is not None else None
    budget_error = None
    if limit is not None:
        if cost['amount'] is None or cost['currency'].strip().lower() in ('', 'unknown'):
            budget_error = 'Cannot verify budget because this route has no numeric quote in a known currency.'
        elif _nonnegative_amount(cost['amount']) > limit:
            budget_error = 'Estimated generation cost exceeds the budget.'
    if not dry_run and guard['blockers'] and not force:
        raise ValueError('Blocked generation due to prompt guard error(s): ' + ' | '.join(guard['blockers']))
    if not dry_run and budget_error:
        raise ValueError(budget_error)
    return {
        'protocol': protocol, 'endpoint': endpoint, 'payload_preview': payload,
        'prompt_guard': guard, 'cost_estimate': cost,
        'budget': float(limit) if limit is not None else None,
        'budget_error': budget_error,
    }


def _extract_json_path(obj, path_expr: str):
    cur = obj
    for part in str(path_expr or '').split('.'):
        part = part.strip()
        if not part:
            continue
        if isinstance(cur, list) and part.isdigit():
            cur = cur[int(part)]
        elif isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _multipart_post(url: str, field_name: str, file_path: Path, *, extra_fields: dict | None = None, headers: dict | None = None, timeout: int = 120) -> str:
    boundary = f'----OpenEditBoundary{uuid.uuid4().hex}'
    parts: list[bytes] = []
    for k, v in (extra_fields or {}).items():
        parts.append(
            (
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
                f'{v}\r\n'
            ).encode('utf-8')
        )
    mime = mimetypes.guess_type(file_path.name)[0] or 'application/octet-stream'
    data = file_path.read_bytes()
    parts.append(
        (
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="{field_name}"; filename="{file_path.name}"\r\n'
            f'Content-Type: {mime}\r\n\r\n'
        ).encode('utf-8')
    )
    parts.append(data)
    parts.append(f'\r\n--{boundary}--\r\n'.encode('utf-8'))
    body = b''.join(parts)

    req_headers = {
        'User-Agent': _USER_AGENT,
        'Content-Type': f'multipart/form-data; boundary={boundary}',
        'Content-Length': str(len(body)),
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode('utf-8', errors='replace')


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def stage_reference_media(
    local_path: str | Path | None,
    *,
    remote_url: str | None = None,
    project_dir: str | Path | None = None,
    uploader_config: dict | None = None,
) -> dict:
    """Resolve a reference media item to a public HTTPS URL without silent third-party uploads."""
    if remote_url and str(remote_url).strip().startswith(('https://', 'http://')):
        return {'url': str(remote_url).strip(), 'source': 'reused_remote_url'}
    if not local_path:
        raise ValueError('Reference media has neither a local_path nor a public remote_url.')
    src = Path(local_path).resolve()
    if not src.is_file():
        raise ValueError(f'Reference media file not found: {src}')

    digest = _sha256_file(src)
    cache_path = (Path(project_dir).resolve() / UPLOAD_CACHE_FILE) if project_dir else None
    cache = {}
    if cache_path and cache_path.is_file():
        try:
            cache = json.loads(cache_path.read_text(encoding='utf-8-sig'))
        except (OSError, json.JSONDecodeError):
            cache = {}
    cached = cache.get(digest)
    now = time.time()
    if isinstance(cached, dict) and cached.get('url') and float(cached.get('expires_at') or 0) > now:
        return {'url': str(cached['url']), 'source': 'cached_upload'}

    uploader = uploader_config if uploader_config is not None else (load_config().get('uploader') or DEFAULT_UPLOADER)
    mode = str(uploader.get('mode') or 'none')
    if mode == 'none':
        raise ValueError(
            f'参考素材「{src.name}」仅在本地磁盘，Orbis/Wuwu 需要公网 HTTPS 直链。'
            '为保护本地素材隐私，系统不会擅自上传到第三方图床。'
            '请在「API 渠道设置 -> 参考素材图床」配置私有上传接口（custom_http）、'
            '显式启用临时图床（litterbox/uguu），或在素材节点直接粘贴公网 URL。'
        )

    ttl_hours = max(1, int(uploader.get('ttl_hours') or 24))
    if mode == 'litterbox':
        raw = _multipart_post(
            'https://litterbox.catbox.moe/resources/internals/api.php',
            'fileToUpload',
            src,
            extra_fields={'reqtype': 'fileupload', 'time': '24h'},
        )
        uploaded_url = raw.strip()
    elif mode == 'uguu':
        raw = _multipart_post('https://uguu.se/upload', 'files[]', src)
        parsed = json.loads(raw)
        uploaded_url = str(((parsed.get('files') or [{}])[0]).get('url') or '').strip()
        ttl_hours = 3
    elif mode == 'custom_http':
        up_url = str(uploader.get('url') or '').strip()
        if not up_url:
            raise ValueError('custom_http uploader requires uploader.url')
        raw = _multipart_post(
            up_url,
            str(uploader.get('field') or 'file'),
            src,
            headers=uploader.get('headers') or {},
        )
        if uploader.get('json_path'):
            parsed = json.loads(raw)
            uploaded_url = str(_extract_json_path(parsed, uploader['json_path']) or '').strip()
        else:
            uploaded_url = raw.strip()
    else:
        raise ValueError(f'Unsupported uploader mode: {mode}')

    if not uploaded_url.startswith(('https://', 'http://')):
        raise RuntimeError(f'Uploader ({mode}) returned invalid URL: {uploaded_url[:200]}')

    if cache_path:
        cache[digest] = {
            'url': uploaded_url,
            'mode': mode,
            'filename': src.name,
            'uploaded_at': _now_iso(),
            'expires_at': now + ttl_hours * 3600,
        }
        runtime_common.write_json_atomic(cache_path, cache)
    return {'url': uploaded_url, 'source': f'uploaded:{mode}'}


def _extract_result_media(resp: dict, *, kind: str) -> list[dict]:
    """Extract normalized list of {'url': ..., 'b64_json': ...} from diverse API responses."""
    items = []
    if not isinstance(resp, dict):
        return items
    if resp.get('outputsExpired') is True or isinstance(resp.get('outputs'), list):
        up8_items = up8_provider.extract_up8_outputs(resp)
        if up8_items:
            return up8_items
    meta = resp.get('metadata') if isinstance(resp.get('metadata'), dict) else {}
    output = resp.get('output') if isinstance(resp.get('output'), dict) else {}
    for candidate in (meta.get('url'), output.get('url'), resp.get('url'), resp.get('video_url'), resp.get('image_url')):
        if isinstance(candidate, str) and candidate.strip():
            items.append({'url': candidate.strip()})
    for arr_key in ('urls', 'images', 'videos', 'results'):
        arr = meta.get(arr_key) or output.get(arr_key) or resp.get(arr_key)
        if isinstance(arr, list):
            for entry in arr:
                if isinstance(entry, str) and entry.strip():
                    items.append({'url': entry.strip()})
                elif isinstance(entry, dict) and entry.get('url'):
                    items.append({'url': str(entry['url']).strip()})
    data_arr = resp.get('data')
    if isinstance(data_arr, list):
        for entry in data_arr:
            if not isinstance(entry, dict):
                continue
            if entry.get('url'):
                items.append({'url': str(entry['url']).strip()})
            elif entry.get('b64_json'):
                items.append({'b64_json': str(entry['b64_json'])})
    # Deduplicate preserving order
    seen = set()
    unique = []
    for it in items:
        sig = it.get('url') or ('b64:' + hashlib.sha1(it.get('b64_json', '').encode('ascii', 'ignore')).hexdigest())
        if sig in seen:
            continue
        seen.add(sig)
        unique.append(it)
    return unique


def _should_send_download_auth(provider: dict, provider_base_url: str, target_url: str) -> bool:
    policy = str(provider.get('download_auth') or 'same_origin')
    if policy == 'always':
        return True
    if policy == 'never':
        return False
    base = urllib.parse.urlparse(provider_base_url)
    target = urllib.parse.urlparse(target_url)
    return bool(base.netloc and (base.scheme, base.netloc.lower()) == (target.scheme, target.netloc.lower()))


def _guess_ext(url: str | None, kind: str, content_type: str | None = None) -> str:
    by_ct = up8_provider.guess_ext_from_content_type(content_type)
    if by_ct:
        return by_ct
    if url:
        path = urllib.parse.urlparse(url).path
        suffix = Path(path).suffix.lower()
        if suffix in ('.mp4', '.mov', '.webm', '.png', '.jpg', '.jpeg', '.webp', '.jfif'):
            return '.jpg' if suffix == '.jfif' else suffix
    return '.mp4' if kind == 'video' else '.png'


_SUCCEEDED = ('completed', 'succeeded', 'done')
_FAILED = ('failed', 'error', 'cancelled', 'canceled')


def _generation_status(response):
    return str(response.get('status') or '').strip().lower()


def _fingerprint(value) -> str:
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def _generation_result(job: dict, payload=None) -> dict:
    return {
        'job_id': job['id'],
        'project_id': job['project_id'],
        'node_id': job['node_id'],
        'protocol': job['protocol'],
        'endpoint': job['endpoint'],
        'task_id': job.get('task_id'),
        'remote_url': None if '?' in str(job.get('remote_url')) else job.get('remote_url'),
        'local_paths': job['local_paths'],
        'primary_path': job['primary_path'],
        'payload_sent': None,
        'cost_estimate': job['cost'],
        'budget': job['budget'],
        'project_budget': job.get('project_budget'),
    }


def _completed_locally(job: dict) -> bool:
    return job['status'] == 'completed' and all(Path(p).is_file() for p in job['local_paths'])


def _extract_bearer_token(headers: dict | None) -> str:
    auth = str((headers or {}).get('Authorization') or '').strip()
    if auth.lower().startswith('bearer '):
        return auth[7:].strip()
    return ''


def _poll_generation(job, base_url, headers, *, intervals, max_wait_seconds, notify):
    if job['protocol'] == up8_provider.UP8_PROTOCOL:
        default_intervals = (2.0, 3.0, 5.0)
    elif job['protocol'] == 'wuwu-videos':
        default_intervals = (6.0, 8.0, 10.0)
    else:
        default_intervals = (5.0, 8.0, 15.0)
    intervals = intervals or default_intervals
    url = f"{base_url}{job['endpoint']}/{urllib.parse.quote(job['task_id'], safe='')}"
    deadline = time.monotonic() + max_wait_seconds
    attempt = 0
    api_key = _extract_bearer_token(headers)
    while time.monotonic() < deadline:
        timeout = min(45, max(1, deadline - time.monotonic()))
        if job['protocol'] == up8_provider.UP8_PROTOCOL:
            response = up8_provider.up8_http_json(url, api_key=api_key, timeout=timeout, retryable=True)
        else:
            response = _http_json(url, headers=headers, timeout=timeout)
        if isinstance(response, dict) and _generation_status(response) in (*_SUCCEEDED, *_FAILED):
            return response
        pct = min(90, 10 + attempt * 5)
        detail = ''
        if isinstance(response, dict) and job['protocol'] == up8_provider.UP8_PROTOCOL:
            raw_prog = response.get('progress')
            if isinstance(raw_prog, (int, float)) and not isinstance(raw_prog, bool):
                pct = max(5, min(95, int(raw_prog)))
            detail = _generation_status(response)
        notify('polling', pct, detail)
        remaining = max(0, deadline - time.monotonic())
        time.sleep(min(remaining, intervals[min(attempt, len(intervals) - 1)]))
        attempt += 1
    raise TimeoutError('Generation polling timed out.')


def _download_generated(job, media_items, provider, base_url, headers):
    saved_paths = []
    api_key = _extract_bearer_token(headers)
    is_up8 = job['protocol'] == up8_provider.UP8_PROTOCOL
    for idx, item in enumerate(media_items):
        suffix = f'_{idx + 1}' if len(media_items) > 1 else ''
        url = item.get('url')
        file_id = item.get('file_id')
        ext = _guess_ext(url, job['kind'], item.get('content_type'))
        dest = Path(job['out_dir']) / f"{job['kind']}_{job['id']}{suffix}{ext}"
        if not dest.is_file():
            if is_up8:
                downloaded = False
                if url:
                    if urllib.parse.urlsplit(url).scheme not in ('http', 'https'):
                        raise ValueError('Unsupported generated media URL.')
                    try:
                        # Signed UpUp CDN URLs must NEVER receive the Bearer API key.
                        _http_download(url, dest, headers=None)
                        downloaded = True
                    except RuntimeError as dl_exc:
                        if not file_id or not any(tok in str(dl_exc) for tok in ('HTTP 401', 'HTTP 403', 'HTTP 404', 'HTTP 410')):
                            raise
                if not downloaded:
                    if not file_id:
                        raise RuntimeError('UpUp output has neither a downloadable URL nor a fileId.')
                    mode, target = up8_provider.up8_resolve_file_download(base_url, api_key, file_id, dest)
                    if mode == 'redirect':
                        # Download redirected signed URL without Authorization.
                        _http_download(str(target), dest, headers=None)
            elif url:
                if urllib.parse.urlsplit(url).scheme not in ('http', 'https'):
                    raise ValueError('Unsupported generated media URL.')
                send_auth = _should_send_download_auth(provider, base_url, url)
                _http_download(url, dest, headers=headers if send_auth else None)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(f'.{dest.name}.{uuid.uuid4().hex}.part')
                try:
                    tmp.write_bytes(base64.b64decode(item['b64_json'], validate=True))
                    os.replace(tmp, dest)
                finally:
                    tmp.unlink(missing_ok=True)
        saved_paths.append(str(dest))
    return saved_paths


def _finish_generation(
    ledger, job, provider, base_url, headers, *, response=None, payload=None,
    poll_intervals=None, max_wait_seconds=900, notify,
):
    job_id = job['id']
    try:
        media_items = job.get('media')
        if not media_items:
            if job.get('pollable') and (response is None or _generation_status(response) not in (*_SUCCEEDED, *_FAILED)):
                response = _poll_generation(
                    job, base_url, headers, intervals=poll_intervals,
                    max_wait_seconds=max_wait_seconds, notify=notify,
                )
            if _generation_status(response) in _FAILED:
                fail_msg = 'Provider reported a terminal generation failure.'
                if job['protocol'] == up8_provider.UP8_PROTOCOL and isinstance(response, dict):
                    err_obj = response.get('error') if isinstance(response.get('error'), dict) else {}
                    code = str(err_obj.get('code') or '').strip()
                    req_id = str(err_obj.get('requestId') or '').strip()
                    status_name = _generation_status(response)
                    tags = [t for t in (status_name, code, f'requestId={req_id}' if req_id else '') if t]
                    if tags:
                        fail_msg = f"Provider reported a terminal generation failure ({', '.join(tags)})."
                ledger.update(job_id, status='failed', error=fail_msg)
                raise RuntimeError(fail_msg)
            media_items = _extract_result_media(response, kind=job['kind'])
            if not media_items and job['protocol'] == 'wuwu-videos' and job.get('task_id'):
                task_path = urllib.parse.quote(job['task_id'], safe='')
                media_items = [{'url': f'{base_url}/v1/videos/{task_path}/content'}]
            if not media_items:
                raise RuntimeError('Provider response contained no downloadable media.')
        ledger.update(job_id, status='downloading', error=None)
        notify('downloading', 92, f'{len(media_items)} file(s)')
        paths = _download_generated(job, media_items, provider, base_url, headers)
        first_url = media_items[0].get('url')
        safe_remote_url = None if (first_url and '?' in str(first_url)) else first_url
        done = ledger.update(
            job_id, status='completed', error=None, local_paths=paths, primary_path=paths[0],
            remote_url=safe_remote_url,
        )
    except Exception as exc:
        current = ledger.get(job_id)
        if _completed_locally(current):
            return _generation_result(current, payload)
        if isinstance(exc, up8_provider.Up8ApiError) and (exc.status == 410 or exc.code == 'FILE_EXPIRED'):
            message = exc.safe_message
            ledger.update(job_id, status='failed', error=message)
            raise RuntimeError(f'{message} Local job ID: {job_id}') from None
        if current['status'] == 'failed':
            message = current['error']
        elif isinstance(exc, TimeoutError):
            message = 'Generation polling timed out. Resume the local job.'
        else:
            message = 'Generation polling or download was interrupted. Resume the local job.'
        ledger.update(job_id, error=message)
        if isinstance(exc, TimeoutError):
            raise TimeoutError(f'{message} Local job ID: {job_id}') from None
        raise RuntimeError(f'{message} Local job ID: {job_id}') from None
    notify('completed', 100, '')
    return _generation_result(done, payload)


def generation_jobs(project_id=None, *, engine_dir=None) -> list[dict]:
    """List local generation checkpoints without credentials, payloads or signed URLs."""
    return GenerationLedger(_engine_dir(engine_dir)).jobs(project_id)


def _resume_generation(ledger, job, provider, *, payload=None, poll_intervals=None, max_wait_seconds=900, notify):
    job_id = job['id']
    if _completed_locally(job):
        return _generation_result(job, payload)
    if job['status'] == 'failed':
        raise RuntimeError(f'Provider reported a terminal generation failure. Local job ID: {job_id}')
    if not job.get('pollable') and not job.get('media'):
        raise RuntimeError(
            f'No recoverable provider response was saved. Local job ID: {job_id}. '
            'Check the provider for the original submission before starting another generation.'
        )
    provider = provider or {}
    base_url = str(provider.get('base_url') or '').strip().rstrip('/')
    if job.get('protocol') == up8_provider.UP8_PROTOCOL and base_url:
        try:
            base_url = up8_provider.normalize_up8_base_url(base_url)
        except ValueError:
            base_url = ''
    api_key = _resolve_api_key(provider, job['route'])
    # A provider ID may now point to a different server. Never poll that server with the old job ID.
    if _fingerprint(base_url) != job['base_url_digest'] or not api_key:
        raise ValueError(f'The original provider endpoint and an API key are required. Local job ID: {job_id}')
    return _finish_generation(
        ledger, job, provider, base_url, {'Authorization': f'Bearer {api_key}'},
        payload=payload, poll_intervals=poll_intervals, max_wait_seconds=max_wait_seconds, notify=notify,
    )


def resume_generation(job_id, *, engine_dir=None) -> dict:
    """Resume a saved generation using only polling and download requests."""
    ledger = GenerationLedger(_engine_dir(engine_dir))
    job = ledger.get(job_id)
    provider = load_config(engine_dir)['providers'].get(job['provider_id'])
    return _resume_generation(ledger, job, provider, notify=lambda *_: None)


def _sanitize_canvas_refs(canvas_refs: dict | None) -> dict | None:
    """Keep only safe local visual node IDs and non-secret snapshot fields for ledger persistence."""
    if not isinstance(canvas_refs, dict):
        return None
    raw_nodes = canvas_refs.get('used_ref_nodes')
    nodes = list(dict.fromkeys(str(x).strip() for x in (raw_nodes or []) if str(x).strip()))
    raw_snaps = canvas_refs.get('used_ref_snapshots')
    snaps: dict = {}
    if isinstance(raw_snaps, dict):
        allowed_keys = {
            'exists', 'kind', 'approved_take', 'sha256', 'local_path', 'disk_ok',
            'approved_replaced_by', 'effective_replacements', 'replacement_snapshots',
        }
        for k, v in raw_snaps.items():
            ks = str(k or '').strip()
            if ks and isinstance(v, dict):
                snaps[ks] = {sk: sv for sk, sv in v.items() if sk in allowed_keys}
    if not nodes and not snaps:
        return None
    return {'used_ref_nodes': nodes, 'used_ref_snapshots': snaps}


def _job_canvas_refs(
    job_id: str | None,
    *,
    project_id: str | None = None,
    node_id: str | None = None,
    engine_dir=None,
    default: dict | None = None,
) -> dict | None:
    """Read per-job canvas visual reference snapshots saved at submission time without mutating public job listings."""
    if not job_id:
        return default
    try:
        job = GenerationLedger(_engine_dir(engine_dir)).get(job_id)
    except ValueError:
        return default
    if project_id is not None and job.get('project_id') != project_id:
        return None
    if node_id is not None and job.get('node_id') != node_id:
        return None
    refs = job.get('canvas_refs')
    return dict(refs) if isinstance(refs, dict) else None


def execute_generation(
    provider: dict,
    offering: dict,
    *,
    kind: str,
    prompt: str,
    out_dir: str | Path,
    params: dict | None = None,
    ref_images: list[str] | None = None,
    style_images: list[str] | None = None,
    first_frame: str | None = None,
    last_frame: str | None = None,
    ref_videos: list[str] | None = None,
    ref_audios: list[str] | None = None,
    idempotency_key: str | None = None,
    poll_intervals: tuple[float, ...] | None = None,
    max_wait_seconds: int = 900,
    on_progress=None,
    project_id: str | None = None,
    node_id: str | None = None,
    engine_dir=None,
    budget: float | None = None,
    force: bool = False,
    project_budget: dict[str, float] | None = None,
    stage=None,
    genre: str | None = None,
    medium: str | None = None,
    canvas_refs: dict | None = None,
) -> dict:
    """Submit one paid job or continue the previously claimed job.

    An explicit, unused idempotency key requests a new take. Project budget
    limits apply to new reservations in this engine directory, per currency.
    """
    is_up8 = offering.get('protocol') == up8_provider.UP8_PROTOCOL
    preflight = generation_preflight(
        offering, kind=kind, prompt=prompt, params=params, budget=budget, force=force,
        allow_local_refs=is_up8, genre=genre, medium=medium,
        ref_images=ref_images, style_images=style_images, first_frame=first_frame, last_frame=last_frame,
        ref_videos=ref_videos, ref_audios=ref_audios, idempotency_key='preflight',
    )
    limits = None
    if project_budget is not None:
        if not project_id or not isinstance(project_budget, dict):
            raise ValueError('Project budget requires a project ID and a currency-to-limit mapping.')
        limits = {}
        for currency, limit in project_budget.items():
            code = str(currency).strip().upper()
            if code in ('', 'UNKNOWN') or code in limits:
                raise ValueError('Project budget requires unique known currencies.')
            limits[code] = float(_nonnegative_amount(limit))
    api_key = _resolve_api_key(provider, offering)
    if not api_key:
        raise ValueError('The provider has no API key configured.')
    try:
        base_url = _validate_http_url(provider.get('base_url') or '', 'provider.base_url')
        if is_up8:
            base_url = up8_provider.normalize_up8_base_url(base_url)
    except ValueError:
        raise ValueError('The provider must have a valid HTTP(S) endpoint.') from None

    def notify(stage_name, pct, detail):
        if on_progress is not None:
            on_progress(stage_name, pct, detail)

    protocol, endpoint = preflight['protocol'], preflight['endpoint']
    payload = preflight['payload_preview']
    payload.pop('idempotency_key', None)
    provider_id = provider.get('id')
    route = {key: offering.get(key) for key in ('offering_key', 'source_key', 'invocation_id')}
    base_url_digest = _fingerprint(base_url)
    identity_payload = payload
    up8_raw_refs: list[tuple[str, str]] = []
    if is_up8:
        import file_hash
        clean_payload = {k: v for k, v in payload.items() if k != 'references'}
        ref_tokens = []
        for group_name, group in (('image', ref_images), ('video', ref_videos), ('audio', ref_audios)):
            for raw_ref in (group or []):
                ref = str(raw_ref or '').strip()
                if not ref:
                    continue
                if up8_provider.is_up8_file_id(ref):
                    ref_tokens.append(('file_id', ref))
                    up8_raw_refs.append(('file_id', ref))
                else:
                    p = Path(ref)
                    if not p.is_file():
                        raise ValueError(f'UpUp 参考素材文件不存在：{p.name}')
                    digest = file_hash.sha256(p)
                    ref_tokens.append(('sha256', digest))
                    up8_raw_refs.append(('local', str(p.resolve())))
        identity_payload = [clean_payload, ref_tokens]
    elif stage:
        import file_hash
        local = [x for x in [*(ref_images or []), *(style_images or []), *(ref_videos or []),
                             *(ref_audios or []), first_frame, last_frame]
                 if x and not str(x).startswith(('https://', 'http://'))]
        if local:
            identity_payload = [payload, {str(p): file_hash.sha256(p) for p in local}]
    fingerprint = _fingerprint([
        provider_id, base_url_digest, project_id, node_id, protocol, kind, route, identity_payload,
    ])
    if is_up8:
        explicit_key = up8_provider.validate_up8_idempotency_key(idempotency_key) if idempotency_key is not None else None
    else:
        explicit_key = str(idempotency_key)[:160] if idempotency_key else None
    dedup_key = _fingerprint(['explicit', provider_id, explicit_key]) if explicit_key else fingerprint
    job_id = uuid.uuid4().hex
    key = explicit_key or f'openedit-{job_id}'
    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    notify('submitting', 5, f'POST {endpoint}')
    ledger = GenerationLedger(_engine_dir(engine_dir))
    safe_canvas_refs = _sanitize_canvas_refs(canvas_refs)
    job_record = {
        'id': job_id, 'project_id': project_id, 'node_id': node_id, 'provider_id': provider_id,
        'kind': kind, 'out_dir': str(out_path), 'base_url_digest': base_url_digest,
        'route': route, 'offering_key': route['offering_key'], 'protocol': protocol, 'endpoint': endpoint,
        'fingerprint': fingerprint, 'idempotency_key': key,
        'cost': preflight['cost_estimate'], 'budget': preflight['budget'],
        'project_budget': limits,
    }
    if safe_canvas_refs is not None:
        job_record['canvas_refs'] = safe_canvas_refs
    job, claimed = ledger.reserve(dedup_key, job_record)
    if job['fingerprint'] != fingerprint:
        raise ValueError(f"Idempotency key is already bound to a different request. Local job ID: {job['id']}")
    key = job['idempotency_key']
    if protocol == 'wuwu-videos':
        payload['idempotency_key'] = key
    if not claimed:
        return _resume_generation(
            ledger, job, provider, payload=payload, poll_intervals=poll_intervals,
            max_wait_seconds=max_wait_seconds, notify=notify,
        )

    if is_up8:
        try:
            uploaded_by_sha: dict[str, str] = {}
            resolved_file_ids: list[str] = []
            if up8_raw_refs:
                import file_hash
                notify('uploading', 8, f'POST /v1/files ({len(up8_raw_refs)})')
                for idx, (ref_kind, ref_val) in enumerate(up8_raw_refs):
                    if ref_kind == 'file_id':
                        resolved_file_ids.append(ref_val)
                    else:
                        digest = file_hash.sha256(ref_val)
                        fid = uploaded_by_sha.get(digest)
                        if not fid:
                            upload_key = f'up8file-{digest[:32]}'
                            up_res = up8_provider.up8_upload_file(
                                base_url, api_key, ref_val, idempotency_key=upload_key,
                            )
                            fid = str(up_res['fileId']).strip()
                            uploaded_by_sha[digest] = fid
                        resolved_file_ids.append(fid)
            _, _, payload = build_provider_payload(
                offering, prompt=prompt, kind=kind, params=params,
                ref_images=resolved_file_ids, allow_dry_run_local_refs=False,
            )
            # Zero-billing live estimate before charging / submitting.
            est_raw = up8_provider.up8_http_json(
                f'{base_url}/v1/generations/estimate', api_key=api_key,
                method='POST', payload=payload, timeout=30, retryable=True,
            )
            live_cost = up8_provider.parse_up8_estimate(est_raw)
            if budget is not None and _nonnegative_amount(live_cost['amount']) > _nonnegative_amount(budget):
                raise ValueError('Estimated generation cost exceeds the budget.')
            job = ledger.update_reserved_cost(job_id, live_cost)
        except Exception:
            ledger.release_unsubmitted(job_id)
            raise
    elif stage:
        try:
            _, _, payload = build_provider_payload(offering, prompt=prompt, params=params,
                                                   idempotency_key=key, **stage())
        except Exception:
            ledger.release_unsubmitted(job_id)
            raise
    headers = {'Authorization': f'Bearer {api_key}'}
    try:
        if is_up8:
            response = up8_provider.up8_http_json(
                f'{base_url}{endpoint}', api_key=api_key, method='POST',
                headers={'Idempotency-Key': key}, payload=payload, timeout=90, retryable=True,
            )
        else:
            response = _http_json(
                f'{base_url}{endpoint}', method='POST', headers={**headers, 'Idempotency-Key': key},
                payload=payload, timeout=90,
            )
        if not isinstance(response, dict):
            raise ValueError('Invalid submit response.')
        task_id = str(response.get('id') or response.get('task_id') or '').strip() or None
        pollable = bool(task_id and protocol != 'openai-images')
        if task_id:
            job = ledger.update(job_id, status='submitted', task_id=task_id, pollable=pollable)
        if not pollable:
            # A sync result cannot be fetched by task ID. Retain only the result media.
            media = _extract_result_media(response, kind=kind)
            if _generation_status(response) not in _FAILED:
                if not media:
                    raise ValueError('No recoverable provider response.')
                job = ledger.update(job_id, status='downloading', media=media)
    except up8_provider.Up8ApiError as exc:
        if 400 <= exc.status < 500:
            ledger.release_unsubmitted(job_id)
            raise RuntimeError(exc.safe_message) from None
        message = 'Submission outcome is unknown. Check the original job before starting another generation.'
        ledger.update(job_id, status='submission_unknown', error=message)
        raise RuntimeError(f'{message} Local job ID: {job_id}') from None
    except Exception:
        message = 'Submission outcome is unknown. Check the original job before starting another generation.'
        ledger.update(job_id, status='submission_unknown', error=message)
        raise RuntimeError(f'{message} Local job ID: {job_id}') from None
    return _finish_generation(
        ledger, job, provider, base_url, headers, response=response, payload=payload,
        poll_intervals=poll_intervals, max_wait_seconds=max_wait_seconds, notify=notify,
    )


def test_provider_connection(provider_id: str, *, engine_dir=None) -> dict:
    """Non-billing connectivity check: anonymous catalog + /v1/models Bearer check."""
    doc = load_config(engine_dir)
    pid = _validate_provider_id(provider_id)
    prov = doc['providers'].get(pid)
    if not prov:
        return {'status': 'failed', 'error': f'Unknown provider: {pid}'}
    if up8_provider.is_up8_provider(prov):
        out = {'provider_id': pid, 'catalog_ok': False, 'auth_ok': False, 'model_count': 0, 'message': ''}
        api_key = str(prov.get('api_key') or '').strip()
        if not api_key:
            out['auth_error'] = 'UpUp（UP8）未填写 API Key，请填入后再测试连通或同步目录。'
            out['message'] = out['auth_error']
            out['status'] = 'failed'
            return out
        try:
            base = up8_provider.normalize_up8_base_url(_validate_http_url(prov.get('base_url') or up8_provider.UP8_DEFAULT_BASE_URL, 'base_url'))
        except ValueError as exc:
            out['auth_error'] = str(exc)
            out['status'] = 'failed'
            return out
        try:
            res = up8_provider.up8_http_json(f'{base}/v1/models', api_key=api_key, timeout=15, retryable=True)
            out['auth_ok'] = True
            out['catalog_ok'] = True
            raw_models = res.get('data') if isinstance(res, dict) and isinstance(res.get('data'), list) else []
            out['auth_model_count'] = len(raw_models)
            norm = up8_provider.normalize_up8_catalog(res if isinstance(res, dict) else {}, provider_id=pid, base_url=base)
            out['model_count'] = len(norm['models'])
        except Exception as exc:
            out['auth_ok'] = False
            out['auth_error'] = str(exc)
            out['status'] = 'failed'
            return out
        try:
            acc = up8_provider.up8_http_json(f'{base}/v1/account', api_key=api_key, timeout=15, retryable=True)
            if isinstance(acc, dict):
                out['account_ok'] = True
                if acc.get('balancePoints') is not None:
                    out['balance_points'] = acc.get('balancePoints')
                if acc.get('balanceCny') is not None:
                    out['balance_cny'] = acc.get('balanceCny')
                if acc.get('pointsPerCny') is not None:
                    out['points_per_cny'] = acc.get('pointsPerCny')
                if acc.get('currency'):
                    out['currency'] = str(acc.get('currency'))
        except Exception as exc:
            out['account_ok'] = False
            out['account_error'] = str(exc)
            out['message'] = '模型鉴权通过，但余额接口未可读。'
        out['status'] = 'ok'
        return out
    base_url = str(prov.get('base_url') or '').rstrip('/')
    out = {'provider_id': pid, 'catalog_ok': False, 'auth_ok': None, 'model_count': 0, 'message': ''}
    # 1. Public catalog check
    cat_url = prov.get('catalog_url') or ''
    if cat_url:
        try:
            raw = _http_json(cat_url, timeout=15)
            out['catalog_ok'] = True
            if isinstance(raw, dict) and isinstance(raw.get('data'), dict) and isinstance(raw['data'].get('models'), list):
                out['model_count'] = len(raw['data']['models'])
            elif isinstance(raw, dict) and isinstance(raw.get('data'), list):
                out['model_count'] = len(raw['data'])
        except Exception as exc:
            out['catalog_error'] = str(exc)
    # 2. Key check via GET /v1/models (zero-billing)
    api_key = str(prov.get('api_key') or '').strip()
    if api_key and base_url:
        try:
            res = _http_json(f'{base_url}/v1/models', headers={'Authorization': f'Bearer {api_key}'}, timeout=15)
            out['auth_ok'] = True
            if isinstance(res, dict) and isinstance(res.get('data'), list):
                out['auth_model_count'] = len(res['data'])
        except Exception as exc:
            out['auth_ok'] = False
            out['auth_error'] = str(exc)
    elif prov.get('route_keys'):
        out['auth_ok'] = None
        out['message'] = '已配置按线路独立 Key（无通用 Key），将在调用具体线路时验证。'
    else:
        out['message'] = '未填写 API Key（匿名目录可正常同步）。'
    out['status'] = 'ok' if (out['catalog_ok'] or out['auth_ok'] is True) and out['auth_ok'] is not False else 'failed'
    return out


def main(argv=None):
    import argparse

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stdin, 'reconfigure'):
        sys.stdin.reconfigure(encoding='utf-8')

    parser = argparse.ArgumentParser(description='Lightweight pluggable media API CLI (Wuwu / Orbis / UpUp UP8 / OpenAI-compatible BYOK)')
    sub = parser.add_subparsers(dest='subcommand', required=True)

    p_list = sub.add_parser('providers', help='List masked providers and optional quick-fill templates')
    p_list.add_argument('--include-models', action='store_true')

    p_add = sub.add_parser('add', help='Add or update a provider')
    p_add.add_argument('--id', required=True)
    p_add.add_argument('--name')
    p_add.add_argument('--kind', choices=('orbis', 'wuwu', 'up8', 'custom'), default='custom')
    p_add.add_argument('--base-url', required=True)
    p_add.add_argument('--catalog-url')
    p_add.add_argument('--protocol', choices=('auto', 'openai-tasks', 'openai-images', 'wuwu-videos', up8_provider.UP8_PROTOCOL), default=None)
    p_add.add_argument('--download-auth', choices=('same_origin', 'always', 'never'), default=None)
    p_add.add_argument('--api-key')

    p_rate = sub.add_parser('model-rate', help='Set or clear a local estimate for a custom model')
    p_rate.add_argument('--provider', required=True)
    p_rate.add_argument('--model', required=True)
    p_rate.add_argument('--mode', choices=('fixed_request', 'per_second'))
    p_rate.add_argument('--currency')
    p_rate.add_argument('--amount', type=float)
    p_rate.add_argument('--clear', action='store_true')

    p_rm = sub.add_parser('remove', help='Remove any provider by id')
    p_rm.add_argument('--id', required=True)

    p_sync = sub.add_parser('sync-catalog', help='Sync anonymous live model catalog')
    p_sync.add_argument('--provider')

    p_test = sub.add_parser('test', help='Zero-billing connectivity & auth check')
    p_test.add_argument('--provider', required=True)

    p_est = sub.add_parser('estimate', help='Estimate request cost from cached catalog pricing rules (or live UpUp estimate with --prompt)')
    p_est.add_argument('--provider', required=True)
    p_est.add_argument('--model', required=True)
    p_est.add_argument('--offering-key')
    p_est.add_argument('--duration', type=float)
    p_est.add_argument('--resolution')
    p_est.add_argument('--aspect-ratio')
    p_est.add_argument('--prompt')

    p_jobs = sub.add_parser('jobs', help='List local generation jobs')
    p_jobs.add_argument('--project-id')
    p_jobs.add_argument('--engine-dir')

    p_resume = sub.add_parser('resume', help='Resume a saved generation without another submit')
    p_resume.add_argument('--job-id', required=True)
    p_resume.add_argument('--engine-dir')

    p_gen = sub.add_parser('generate', help='Generate image or video via configured provider (optional --auto-cfr)')
    p_gen.add_argument('--provider', required=True)
    p_gen.add_argument('--model', required=True)
    p_gen.add_argument('--offering-key')
    p_gen.add_argument('--kind', choices=('image', 'video'), default='video')
    p_gen.add_argument('--prompt', required=True)
    p_gen.add_argument('--out-dir', required=True)
    p_gen.add_argument('--duration', type=float)
    p_gen.add_argument('--aspect-ratio')
    p_gen.add_argument('--resolution')
    p_gen.add_argument('--ref-image', action='append', default=[])
    p_gen.add_argument('--style-image', action='append', default=[])
    p_gen.add_argument('--first-frame')
    p_gen.add_argument('--last-frame')
    p_gen.add_argument('--ref-video', action='append', default=[])
    p_gen.add_argument('--ref-audio', action='append', default=[])
    p_gen.add_argument('--idempotency-key')
    p_gen.add_argument('--project-id')
    p_gen.add_argument('--node-id')
    p_gen.add_argument('--engine-dir')
    p_gen.add_argument('--budget', type=float, help='Maximum estimated cost in the route currency')
    p_gen.add_argument('--force', action='store_true', help='Override prompt guard hard blockers')
    p_gen.add_argument('--dry-run', action='store_true')
    p_gen.add_argument('--auto-cfr', action='store_true')
    p_gen.add_argument('--fps', type=int, default=30)

    args = parser.parse_args(argv)
    cmd = args.subcommand
    if cmd == 'providers':
        res = mask_provider_config(include_models=bool(args.include_models))
    elif cmd == 'add':
        is_up8_cmd = args.kind == 'up8' or args.protocol == up8_provider.UP8_PROTOCOL
        patch = {
            'id': args.id,
            'name': args.name or ('UpUp（UP8）' if is_up8_cmd and args.id == 'up8' else args.id),
            'kind': 'up8' if is_up8_cmd else args.kind,
            'base_url': args.base_url,
            'protocol': args.protocol or (up8_provider.UP8_PROTOCOL if is_up8_cmd else 'openai-tasks'),
            'download_auth': args.download_auth or ('never' if is_up8_cmd else 'same_origin'),
            'enabled': True,
        }
        if args.catalog_url is not None:
            patch['catalog_url'] = args.catalog_url
        if args.api_key:
            patch['api_key'] = args.api_key
        res = update_providers_config({'providers': [patch]})
    elif cmd == 'model-rate':
        rate = dict(model=args.model, mode=args.mode, currency=args.currency, amount=args.amount, clear=args.clear)
        res = update_providers_config({'providers': [{'id': args.provider, 'model_rate': rate}]})
    elif cmd == 'remove':
        res = update_providers_config({'remove_ids': [args.id]})
    elif cmd == 'sync-catalog':
        res = sync_provider_catalog(args.provider)
    elif cmd == 'test':
        res = test_provider_connection(args.provider)
    elif cmd == 'estimate':
        prov_cfg, model_entry, offering = resolve_model_offering(args.provider, args.model, args.offering_key)
        params = {}
        if args.duration is not None:
            params['duration'] = args.duration
        if args.resolution:
            params['resolution'] = args.resolution
        if args.aspect_ratio:
            params['aspect_ratio'] = args.aspect_ratio
        if args.prompt and offering.get('protocol') == up8_provider.UP8_PROTOCOL:
            api_key = _resolve_api_key(prov_cfg, offering)
            if not api_key:
                raise ValueError('UpUp 远程实时报价需要已配置 API Key。')
            base = up8_provider.normalize_up8_base_url(_validate_http_url(prov_cfg.get('base_url') or up8_provider.UP8_DEFAULT_BASE_URL, 'provider.base_url'))
            _, _, up8_payload = build_provider_payload(offering, prompt=args.prompt, params=params)
            est_raw = up8_provider.up8_http_json(
                f'{base}/v1/generations/estimate', api_key=api_key,
                method='POST', payload=up8_payload, timeout=30, retryable=True,
            )
            cost_est = up8_provider.parse_up8_estimate(est_raw)
            pricing_source = 'live_estimate'
        else:
            cost_est = estimate_request_cost(offering, params)
            pricing_source = 'local_catalog'
            if offering.get('protocol') == up8_provider.UP8_PROTOCOL:
                cost_est = {**cost_est, 'source': 'local_catalog'}
        res = {
            'provider': args.provider,
            'model': model_entry['id'],
            'offering_key': offering['offering_key'],
            'pricing_source': pricing_source,
            'cost_estimate': cost_est,
        }
    elif cmd == 'jobs':
        res = generation_jobs(args.project_id, engine_dir=args.engine_dir)
    elif cmd == 'resume':
        res = resume_generation(args.job_id, engine_dir=args.engine_dir)
    elif cmd == 'generate':
        prov_cfg, model_entry, offering = resolve_model_offering(
            args.provider, args.model, args.offering_key, engine_dir=args.engine_dir,
        )
        params = {}
        if args.duration is not None:
            params['duration'] = args.duration
        if args.resolution:
            params['resolution'] = args.resolution
        if args.aspect_ratio:
            params['aspect_ratio'] = args.aspect_ratio
        request = dict(
            kind=args.kind, prompt=args.prompt, params=params, budget=args.budget, force=args.force,
            ref_images=args.ref_image, style_images=args.style_image, first_frame=args.first_frame,
            last_frame=args.last_frame, ref_videos=args.ref_video, ref_audios=args.ref_audio,
        )
        if args.dry_run:
            res = {
                'dry_run': True,
                'provider': args.provider,
                'model': model_entry['id'],
                'offering_key': offering['offering_key'],
                **generation_preflight(offering, dry_run=True, idempotency_key='dry-run', **request),
            }
        else:
            project_budget = None
            if args.project_id:
                import canvas_store
                projects = canvas_store._load_index(args.engine_dir)['projects']
                args.project_id = canvas_store._validate_project_id(args.project_id)
                record = projects.get(args.project_id)
                if record:
                    project_budget = canvas_store._read_raw_canvas(record).get('budget')
            res = execute_generation(
                prov_cfg,
                offering,
                out_dir=args.out_dir,
                project_budget=project_budget,
                idempotency_key=args.idempotency_key,
                engine_dir=args.engine_dir,
                project_id=args.project_id,
                node_id=args.node_id,
                **request,
            )
            if args.auto_cfr and args.kind == 'video':
                import media_prep
                src_p = Path(res['primary_path']).resolve()
                cfr_p = src_p.with_name(f'{src_p.stem}_cfr{int(args.fps)}.mp4')
                norm = media_prep.normalize_media(src_p, cfr_p, fps=int(args.fps), codec='h264', crf=16, force=True)
                res['cfr_path'] = str(cfr_p)
                res['normalized'] = True
                res['cfr_probe'] = (norm or {}).get('probe')
    else:
        raise ValueError(f'Unknown subcommand: {cmd}')
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
