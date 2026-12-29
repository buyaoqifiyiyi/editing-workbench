#!/usr/bin/env python3
"""UpUp (UP8) Open API v1 protocol helpers for OpenEdit Canvas / media-api.

Verified against https://up8.me/docs & https://up8.me/openapi/upwow-openapi-v1.yaml:
- Base URL: https://api.up8.me/v1 (stored normalized as host base https://api.up8.me)
- Auth: Authorization: Bearer <API Key> (never forwarded across redirects or to CDN URLs)
- Catalog: GET /v1/models (requires API Key; no anonymous catalog)
- Account: GET /v1/account (optional balance check in connectivity test)
- Upload: POST /v1/files (multipart/form-data: file, purpose=reference -> fileId, 24h retention)
- Estimate: POST /v1/generations/estimate (zero-billing live quote in points)
- Submit: POST /v1/generations (requires Idempotency-Key header, 8..128 chars -> 202)
- Poll: GET /v1/generations/{id} (queued -> running -> succeeded/failed/cancelled)
- Refresh signed URL: GET /v1/files/{fileId}/content -> 302 Location (download Location without Bearer)
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

UP8_DEFAULT_BASE_URL = 'https://api.up8.me'
UP8_PROTOCOL = 'up8-generations'
UP8_FILE_ID_RE = re.compile(r'^file_[A-Za-z0-9_-]{3,128}$')
UP8_MAX_REFERENCES = 50
UP8_IDEMPOTENCY_MIN = 8
UP8_IDEMPOTENCY_MAX = 128
_USER_AGENT = 'OpenEditCanvas/1.0'
_MAX_429_RETRY_AFTER = 120.0

_CONTENT_TYPE_EXT = {
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/webp': '.webp',
    'image/gif': '.gif',
    'video/mp4': '.mp4',
    'video/quicktime': '.mov',
    'video/webm': '.webm',
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _fingerprint(value) -> str:
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def normalize_up8_base_url(raw: str) -> str:
    """Normalize https://api.up8.me/v1[/] -> https://api.up8.me so /v1 is appended once."""
    cleaned = str(raw or '').strip().rstrip('/')
    if not cleaned:
        return ''
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme not in ('https', 'http') or not parsed.netloc:
        raise ValueError(f'base_url must be an http(s):// URL: {cleaned}')
    path = parsed.path.rstrip('/')
    if path.lower().endswith('/v1'):
        path = path[:-3].rstrip('/')
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, path, '', '', '')).rstrip('/')


def is_up8_provider(provider: dict | None) -> bool:
    if not isinstance(provider, dict):
        return False
    return provider.get('kind') == 'up8' or provider.get('protocol') == UP8_PROTOCOL


def is_up8_file_id(value: str | None) -> bool:
    return bool(isinstance(value, str) and UP8_FILE_ID_RE.fullmatch(value.strip()))


def validate_up8_idempotency_key(key: str) -> str:
    cleaned = str(key or '').strip()
    if not (UP8_IDEMPOTENCY_MIN <= len(cleaned) <= UP8_IDEMPOTENCY_MAX):
        raise ValueError(
            f'UpUp（UP8）的 Idempotency-Key 长度须在 {UP8_IDEMPOTENCY_MIN}..{UP8_IDEMPOTENCY_MAX} 个字符之间。'
        )
    return cleaned


def _sanitize_text(text: str | None, *, api_key: str = '') -> str:
    cleaned = str(text or '').strip()
    if not cleaned:
        return ''
    if api_key:
        cleaned = cleaned.replace(api_key, '***')
    cleaned = re.sub(r'https?://[^\s"\'<>]+\?[^\s"\'<>]+', '<signed-url>', cleaned)
    cleaned = re.sub(r'upwow_sk_[A-Za-z0-9_-]+', 'upwow_***', cleaned)
    return cleaned[:240]


class Up8ApiError(RuntimeError):
    """Structured, redacted error returned by UpUp (UP8) API."""

    def __init__(
        self,
        status: int,
        code: str = 'HTTP_ERROR',
        message: str = '',
        *,
        request_id: str | None = None,
        retry_after: float | None = None,
    ):
        self.status = int(status)
        self.code = str(code or 'HTTP_ERROR').strip() or 'HTTP_ERROR'
        self.request_id = str(request_id).strip() if request_id else None
        self.retry_after = retry_after
        parts = [f'UpUp API HTTP {self.status} ({self.code})']
        if message:
            parts.append(message)
        if self.request_id:
            parts.append(f'[requestId: {self.request_id}]')
        self.safe_message = ': '.join(parts[:2]) + (f' {parts[2]}' if len(parts) > 2 else '')
        super().__init__(self.safe_message)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Never follow HTTP redirects automatically so Authorization headers cannot leak."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


def _no_redirect_opener():
    return urllib.request.build_opener(_NoRedirectHandler())


def _parse_retry_after(header_val, details: dict | None = None) -> float | None:
    candidates = [header_val]
    if isinstance(details, dict):
        candidates.append(details.get('retryAfterSeconds'))
    for raw in candidates:
        if raw is None or str(raw).strip() == '':
            continue
        try:
            val = float(str(raw).strip())
            if math.isfinite(val) and val >= 0:
                return val
        except (TypeError, ValueError):
            continue
    return None


def _parse_up8_http_error(exc: urllib.error.HTTPError, *, api_key: str = '') -> Up8ApiError:
    raw_body = ''
    try:
        raw_body = exc.read().decode('utf-8', errors='replace')[:2000]
    except Exception:
        pass
    parsed = None
    try:
        parsed = json.loads(raw_body) if raw_body.strip() else None
    except json.JSONDecodeError:
        parsed = None
    err_obj = parsed.get('error') if isinstance(parsed, dict) and isinstance(parsed.get('error'), dict) else {}
    code = str(err_obj.get('code') or 'HTTP_ERROR').strip()
    message = _sanitize_text(err_obj.get('message') or exc.reason or f'HTTP {exc.code}', api_key=api_key)
    req_id = err_obj.get('requestId') or (exc.headers.get('X-Request-Id') if exc.headers else None)
    retry_after = _parse_retry_after(
        exc.headers.get('Retry-After') if exc.headers else None,
        err_obj.get('details') if isinstance(err_obj.get('details'), dict) else None,
    )
    return Up8ApiError(exc.code, code, message, request_id=req_id, retry_after=retry_after)


def up8_http_json(
    url: str,
    *,
    api_key: str,
    method: str = 'GET',
    headers: dict | None = None,
    payload: dict | None = None,
    timeout: int | float = 30,
    retryable: bool = True,
    max_429_retries: int = 3,
    sleep_fn=time.sleep,
) -> dict | list:
    """Send an authenticated JSON request to UpUp without forwarding Bearer across redirects."""
    opener = _no_redirect_opener()
    data = None
    req_headers = {'User-Agent': _USER_AGENT, 'Accept': 'application/json'}
    if headers:
        for hk, hv in headers.items():
            if hk.lower() != 'authorization':
                req_headers[hk] = hv
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        req_headers.setdefault('Content-Type', 'application/json')

    for attempt in range(max_429_retries + 1):
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        req.add_unredirected_header('Authorization', f'Bearer {api_key}')
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            err = _parse_up8_http_error(exc, api_key=api_key)
            if err.status == 429 and retryable and attempt < max_429_retries:
                delay = err.retry_after if err.retry_after is not None else float(2 ** min(attempt, 5))
                if delay > _MAX_429_RETRY_AFTER:
                    raise err from None
                sleep_fn(delay)
                continue
            raise err from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f'UpUp network error: {_sanitize_text(str(exc.reason), api_key=api_key)}') from None
    raise RuntimeError('UpUp request exhausted retries.')


def up8_upload_file(
    base_url: str,
    api_key: str,
    file_path: str | Path,
    *,
    purpose: str = 'reference',
    idempotency_key: str | None = None,
    timeout: int = 120,
    max_429_retries: int = 3,
    sleep_fn=time.sleep,
) -> dict:
    """Upload a local reference file to POST /v1/files and return parsed JSON containing fileId."""
    src = Path(file_path).resolve()
    if not src.is_file():
        raise ValueError(f'参考素材文件不存在：{src.name}')
    base = normalize_up8_base_url(base_url)
    url = f'{base}/v1/files'
    boundary = f'----OpenEditUp8{uuid.uuid4().hex}'
    mime = mimetypes.guess_type(src.name)[0] or 'application/octet-stream'
    safe_filename = src.name.replace('"', '_').replace('\r', '').replace('\n', '')
    data = src.read_bytes()
    body = b''.join([
        (
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="purpose"\r\n\r\n'
            f'{purpose}\r\n'
        ).encode('utf-8'),
        (
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="file"; filename="{safe_filename}"\r\n'
            f'Content-Type: {mime}\r\n\r\n'
        ).encode('utf-8'),
        data,
        f'\r\n--{boundary}--\r\n'.encode('utf-8'),
    ])
    req_headers = {
        'User-Agent': _USER_AGENT,
        'Accept': 'application/json',
        'Content-Type': f'multipart/form-data; boundary={boundary}',
        'Content-Length': str(len(body)),
    }
    if idempotency_key:
        req_headers['Idempotency-Key'] = validate_up8_idempotency_key(idempotency_key)

    opener = _no_redirect_opener()
    for attempt in range(max_429_retries + 1):
        req = urllib.request.Request(url, data=body, headers=req_headers, method='POST')
        req.add_unredirected_header('Authorization', f'Bearer {api_key}')
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
                parsed = json.loads(raw) if raw.strip() else {}
                if not isinstance(parsed, dict) or not is_up8_file_id(parsed.get('fileId')):
                    raise RuntimeError('UpUp /v1/files 未返回有效的 fileId。')
                return parsed
        except urllib.error.HTTPError as exc:
            err = _parse_up8_http_error(exc, api_key=api_key)
            if err.status == 429 and attempt < max_429_retries:
                delay = err.retry_after if err.retry_after is not None else float(2 ** min(attempt, 5))
                if delay > _MAX_429_RETRY_AFTER:
                    raise err from None
                sleep_fn(delay)
                continue
            raise err from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f'UpUp /v1/files network error: {_sanitize_text(str(exc.reason), api_key=api_key)}') from None
    raise RuntimeError('UpUp /v1/files exhausted retries.')


def up8_resolve_file_download(
    base_url: str,
    api_key: str,
    file_id: str,
    dest: Path,
    *,
    timeout: int = 180,
    max_429_retries: int = 3,
    sleep_fn=time.sleep,
) -> tuple[str, str | Path]:
    """Call GET /v1/files/{fileId}/content with Bearer and NO automatic redirect.

    Returns:
      - ('redirect', location_url) when server responds 30x (caller downloads without Authorization)
      - ('saved', dest_path) when server streams 200 directly from the same origin
    """
    if not is_up8_file_id(file_id):
        raise ValueError('Invalid UpUp fileId.')
    base = normalize_up8_base_url(base_url)
    url = f"{base}/v1/files/{urllib.parse.quote(file_id, safe='')}/content"
    opener = _no_redirect_opener()
    for attempt in range(max_429_retries + 1):
        req = urllib.request.Request(url, headers={'User-Agent': _USER_AGENT}, method='GET')
        req.add_unredirected_header('Authorization', f'Bearer {api_key}')
        try:
            with opener.open(req, timeout=timeout) as resp:
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(f'.{dest.name}.{uuid.uuid4().hex}.part')
                try:
                    with tmp.open('wb') as out:
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            out.write(chunk)
                    os.replace(tmp, dest)
                finally:
                    if tmp.exists():
                        tmp.unlink(missing_ok=True)
                return 'saved', dest
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                location = str(exc.headers.get('Location') or '').strip() if exc.headers else ''
                if location.startswith('/'):
                    location = urllib.parse.urljoin(f'{base}/', location)
                parsed = urllib.parse.urlsplit(location)
                if parsed.scheme not in ('http', 'https') or not parsed.netloc:
                    raise RuntimeError('UpUp /v1/files/{fileId}/content returned an invalid redirect URL.') from None
                return 'redirect', location
            err = _parse_up8_http_error(exc, api_key=api_key)
            if err.status == 410 or err.code == 'FILE_EXPIRED':
                raise Up8ApiError(
                    410, 'FILE_EXPIRED', '生成文件已超过 24 小时保留期（410 FILE_EXPIRED），无法下载。',
                    request_id=err.request_id,
                ) from None
            if err.status == 429 and attempt < max_429_retries:
                delay = err.retry_after if err.retry_after is not None else float(2 ** min(attempt, 5))
                if delay > _MAX_429_RETRY_AFTER:
                    raise err from None
                sleep_fn(delay)
                continue
            raise err from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f'UpUp file refresh network error: {_sanitize_text(str(exc.reason), api_key=api_key)}') from None
    raise RuntimeError('UpUp file refresh exhausted retries.')


def _finite_nonnegative(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
        if dec.is_finite() and dec >= 0 and math.isfinite(float(dec)):
            return float(dec)
    except (InvalidOperation, ValueError, TypeError):
        return None
    return None


def _parse_duration_constraint(raw) -> dict | None:
    if isinstance(raw, list):
        vals = []
        for v in raw:
            num = _finite_nonnegative(v)
            if num is not None and num > 0:
                vals.append(int(num) if float(num).is_integer() else num)
        if vals:
            return {'min': min(vals), 'max': max(vals), 'values': vals, 'default': vals[0]}
    elif isinstance(raw, dict):
        dmin = _finite_nonnegative(raw.get('min'))
        dmax = _finite_nonnegative(raw.get('max'))
        ddef = _finite_nonnegative(raw.get('default'))
        vals = raw.get('values') if isinstance(raw.get('values'), list) else None
        if vals:
            return _parse_duration_constraint(vals)
        if dmin is not None or dmax is not None:
            default_val = ddef if ddef is not None else (dmin if dmin is not None else dmax)
            return {
                'min': int(dmin) if dmin is not None and float(dmin).is_integer() else dmin,
                'max': int(dmax) if dmax is not None and float(dmax).is_integer() else dmax,
                'values': None,
                'default': int(default_val) if default_val is not None and float(default_val).is_integer() else default_val,
            }
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
        num = _finite_nonnegative(raw)
        if num is not None and num > 0:
            val = int(num) if float(num).is_integer() else num
            return {'min': val, 'max': val, 'values': [val], 'default': val}
    return None


def _parse_max_refs(raw) -> int:
    if raw is False:
        return 0
    if isinstance(raw, int) and not isinstance(raw, bool):
        return max(0, min(UP8_MAX_REFERENCES, raw))
    if isinstance(raw, dict):
        if raw.get('enabled') is False or raw.get('supported') is False:
            return 0
        for key in ('max', 'maxCount', 'maxFiles', 'limit'):
            val = raw.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                return max(0, min(UP8_MAX_REFERENCES, val))
    return UP8_MAX_REFERENCES


def _parse_count_constraint(raw) -> tuple[int, list[int] | None]:
    if isinstance(raw, list):
        vals = [int(v) for v in raw if isinstance(v, (int, float)) and not isinstance(v, bool) and int(v) >= 1]
        if vals:
            return max(vals), vals
    elif isinstance(raw, dict):
        cmax = raw.get('max')
        if isinstance(cmax, (int, float)) and not isinstance(cmax, bool) and int(cmax) >= 1:
            return int(cmax), None
    elif isinstance(raw, (int, float)) and not isinstance(raw, bool) and int(raw) >= 1:
        return int(raw), [int(raw)]
    return 1, None


def normalize_up8_catalog(
    raw_json: dict,
    *,
    provider_id: str = 'up8',
    base_url: str = UP8_DEFAULT_BASE_URL,
    base_url_digest: str = '',
    api_key_digest: str = '',
) -> dict:
    """Convert UpUp GET /v1/models response into uniform canvas model entries."""
    items = raw_json.get('data') if isinstance(raw_json, dict) else []
    models = []
    for item in (items or []):
        if not isinstance(item, dict) or not item.get('id'):
            continue
        if item.get('available') is False:
            continue
        raw_kind = str(item.get('kind') or '').strip().upper()
        if raw_kind not in ('IMAGE', 'VIDEO'):
            continue
        modality = 'image' if raw_kind == 'IMAGE' else 'video'
        mid = str(item['id']).strip()
        display_name = str(item.get('displayName') or mid).strip() or mid

        billing = item.get('billing') if isinstance(item.get('billing'), dict) else {}
        unit = str(billing.get('unit') or '').strip().upper()
        points = _finite_nonnegative(billing.get('points'))
        price_version = str(billing.get('priceVersion') or '').strip() or None
        if points is not None and unit in ('REQUEST', 'SECOND'):
            pricing_mode = 'per_second' if unit == 'SECOND' else 'fixed_request'
            summary = f'{points:g} 积分/秒' if pricing_mode == 'per_second' else f'{points:g} 积分/次'
            pricing = {
                'currency': 'credits',
                'mode': pricing_mode,
                'base': points,
                'factors': [],
                'summary': summary,
                'price_version': price_version,
                'unit': unit,
            }
        else:
            pricing = {
                'currency': 'credits',
                'mode': 'unknown',
                'base': None,
                'factors': [],
                'summary': '未报价',
                'price_version': price_version,
                'unit': unit or None,
            }

        constraints = item.get('constraints') if isinstance(item.get('constraints'), dict) else {}
        aspects = [str(v) for v in constraints.get('aspectRatio', [])] if isinstance(constraints.get('aspectRatio'), list) else []
        resolutions = [str(v) for v in constraints.get('resolution', [])] if isinstance(constraints.get('resolution'), list) else []
        qualities = [str(v) for v in constraints.get('quality', [])] if isinstance(constraints.get('quality'), list) else []
        durations = _parse_duration_constraint(constraints.get('durationSeconds')) if modality == 'video' else None
        n_max, allowed_counts = _parse_count_constraint(constraints.get('count'))
        max_refs = _parse_max_refs(constraints.get('references'))

        offering = {
            'offering_key': f'{provider_id}/{mid}',
            'route_name': 'UpUp（UP8）',
            'source_key': provider_id,
            'invocation_id': mid,
            'modality': modality,
            'up8_kind': raw_kind,
            'protocol': UP8_PROTOCOL,
            'access_protocols': [UP8_PROTOCOL],
            'callable': True,
            'recommended': True,
            'capabilities': [modality],
            'durations': durations,
            'duration_field': 'durationSeconds',
            'resolutions': resolutions,
            'resolution_field': 'resolution',
            'default_resolution': resolutions[0] if resolutions else None,
            'qualities': qualities,
            'aspects': aspects,
            'aspect_field': 'aspectRatio',
            'default_aspect': aspects[0] if aspects else None,
            'ref_images_field': 'references',
            'max_ref_images': max_refs,
            'style_images_field': None,
            'max_style_images': 0,
            'ref_videos_field': 'references',
            'max_ref_videos': max_refs,
            'ref_audios_field': 'references',
            'max_ref_audios': max_refs,
            'max_combined_reference_media': max_refs,
            'first_last_frame': False,
            'first_frame_field': None,
            'last_frame_field': None,
            'frame_exclusive_with_refs': False,
            'audio_toggle_field': None,
            'n_max': n_max,
            'allowed_counts': allowed_counts,
            'format_field': None,
            'formats': [],
            'background_field': None,
            'backgrounds': [],
            'prompt_max_chars': None,
            'extra_fields': {},
            'up8_constraints': constraints,
            'notes': ['POST /v1/generations 异步提交；支持 /v1/files 参考上传与提交前 /v1/generations/estimate 实时预估；产物保留 24 小时。'],
            'pricing': pricing,
        }
        models.append({
            'id': mid,
            'model_key': mid,
            'display_name': display_name,
            'vendor': 'UpUp',
            'modality': modality,
            'description': '',
            'default_offering_key': offering['offering_key'],
            'offerings': [offering],
        })

    base = normalize_up8_base_url(base_url) if base_url else UP8_DEFAULT_BASE_URL
    return {
        'provider_id': provider_id,
        'provider_kind': 'up8',
        'source_url': f'{base}/v1/models',
        'base_url_digest': base_url_digest or _fingerprint(base),
        'api_key_digest': api_key_digest,
        'synced_at': _now_iso(),
        'models': models,
        'errors': [],
    }


def _validate_enum_or_range(name: str, value, constraint) -> None:
    if constraint is None:
        return
    if isinstance(constraint, list):
        if not constraint:
            return
        allowed_strs = [str(v) for v in constraint]
        if str(value) not in allowed_strs:
            raise ValueError(f'UpUp 参数 {name}={value!r} 不在模型允许范围内：{constraint}')
    elif isinstance(constraint, dict):
        num = _finite_nonnegative(value)
        if num is None:
            raise ValueError(f'UpUp 参数 {name}={value!r} 必须是有效数值。')
        cmin = _finite_nonnegative(constraint.get('min'))
        cmax = _finite_nonnegative(constraint.get('max'))
        if cmin is not None and num < cmin:
            raise ValueError(f'UpUp 参数 {name}={value} 低于模型最小值 {cmin}。')
        if cmax is not None and num > cmax:
            raise ValueError(f'UpUp 参数 {name}={value} 超过模型最大值 {cmax}。')
    elif isinstance(constraint, (int, float)) and not isinstance(constraint, bool):
        num = _finite_nonnegative(value)
        if num is None or num != float(constraint):
            raise ValueError(f'UpUp 参数 {name}={value!r} 与模型约束 {constraint} 不符。')


def build_up8_payload(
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
    allow_dry_run_local_refs: bool = False,
) -> tuple[str, str, dict]:
    """Validate inputs against UpUp model constraints and build POST /v1/generations body."""
    params = dict(params or {})
    text = str(prompt or '').strip()
    if not text:
        raise ValueError('Prompt must not be empty')
    max_chars = offering.get('prompt_max_chars')
    if isinstance(max_chars, int) and max_chars > 0 and len(text) > max_chars:
        raise ValueError(f'Prompt length {len(text)} exceeds model limit {max_chars} chars')

    offering_kind = str(offering.get('up8_kind') or '').strip().upper()
    if offering_kind not in ('IMAGE', 'VIDEO'):
        mod = str(offering.get('modality') or '').strip().lower()
        offering_kind = 'IMAGE' if mod == 'image' else 'VIDEO'

    if kind is not None:
        req_kind = str(kind).strip().upper()
        if req_kind not in ('IMAGE', 'VIDEO'):
            raise ValueError('Generation kind must be image or video.')
        if req_kind != offering_kind:
            raise ValueError(
                f'模型 {offering.get("invocation_id") or offering.get("model_id")} 的类型为 {offering_kind}，'
                f'与请求的 {req_kind} 不一致（避免 422 MODEL_KIND_MISMATCH）。'
            )

    if str(first_frame or '').strip() or str(last_frame or '').strip():
        raise ValueError('UpUp（UP8）协议不支持独立首尾帧字段，请改用普通参考素材（--ref-image / references）。')
    style_list = [str(u).strip() for u in (style_images or []) if str(u).strip()]
    if style_list:
        raise ValueError('UpUp（UP8）协议不支持独立风格参考字段，请改用普通参考素材（--ref-image / references）。')

    constraints = offering.get('up8_constraints') if isinstance(offering.get('up8_constraints'), dict) else {}
    parameters: dict = {}

    aspect_val = params.get('aspect_ratio') or params.get('aspect') or params.get('aspectRatio')
    if aspect_val is not None and str(aspect_val).strip():
        aspect_str = str(aspect_val).strip()
        _validate_enum_or_range('aspectRatio', aspect_str, constraints.get('aspectRatio'))
        parameters['aspectRatio'] = aspect_str

    res_val = params.get('resolution') or params.get('spec')
    if res_val is not None and str(res_val).strip():
        res_str = str(res_val).strip()
        _validate_enum_or_range('resolution', res_str, constraints.get('resolution'))
        parameters['resolution'] = res_str

    qual_val = params.get('quality')
    if qual_val is not None and str(qual_val).strip():
        qual_str = str(qual_val).strip()
        _validate_enum_or_range('quality', qual_str, constraints.get('quality'))
        parameters['quality'] = qual_str

    dur_val = params.get('duration')
    if dur_val is None:
        dur_val = params.get('duration_sec')
    if dur_val is None:
        dur_val = params.get('durationSeconds')
    if dur_val is not None:
        if offering_kind == 'IMAGE':
            raise ValueError('UpUp 图片模型不支持 duration / durationSeconds 参数。')
        dur_num = _finite_nonnegative(dur_val)
        if dur_num is None or dur_num <= 0:
            raise ValueError(f'UpUp durationSeconds 须为正数：{dur_val!r}')
        dur_clean = int(round(dur_num)) if abs(dur_num - round(dur_num)) < 1e-9 else dur_num
        dur_constraint = constraints.get('durationSeconds')
        if dur_constraint is not None:
            _validate_enum_or_range('durationSeconds', dur_clean, dur_constraint)
        elif offering.get('durations'):
            dspec = offering['durations']
            if dspec.get('values'):
                _validate_enum_or_range('durationSeconds', dur_clean, dspec['values'])
            else:
                _validate_enum_or_range('durationSeconds', dur_clean, dspec)
        parameters['durationSeconds'] = dur_clean

    count_val = params.get('n') if params.get('n') is not None else params.get('count')
    if count_val is not None:
        if isinstance(count_val, bool):
            raise ValueError('UpUp count 须为正整数。')
        try:
            count_int = int(count_val)
        except (TypeError, ValueError):
            raise ValueError(f'UpUp count 须为正整数：{count_val!r}') from None
        if count_int < 1:
            raise ValueError(f'UpUp count 须 >= 1：{count_int}')
        count_constraint = constraints.get('count')
        if count_constraint is not None:
            _validate_enum_or_range('count', count_int, count_constraint)
        elif offering.get('allowed_counts'):
            _validate_enum_or_range('count', count_int, offering['allowed_counts'])
        elif int(offering.get('n_max') or 1) >= 1 and count_int > int(offering.get('n_max') or 1):
            raise ValueError(f'UpUp count={count_int} 超过模型上限 {offering.get("n_max")}。')
        parameters['count'] = count_int

    all_refs = [
        str(u).strip()
        for group in (ref_images or [], ref_videos or [], ref_audios or [])
        for u in group
        if str(u).strip()
    ]
    max_refs = min(
        UP8_MAX_REFERENCES,
        int(offering.get('max_combined_reference_media') if offering.get('max_combined_reference_media') is not None else UP8_MAX_REFERENCES),
    )
    if all_refs and len(all_refs) > max_refs:
        raise ValueError(f'UpUp 参考素材数量 {len(all_refs)} 超过上限 {max_refs} 个。')

    references: list[dict] = []
    for ref in all_refs:
        if ref.lower().startswith(('http://', 'https://')):
            raise ValueError('UpUp（UP8）仅接受经 /v1/files 上传得到的 fileId 或本地文件路径，不支持直接传入外部 URL。')
        if is_up8_file_id(ref):
            references.append({'fileId': ref})
            continue
        if allow_dry_run_local_refs:
            p = Path(ref)
            if not p.is_file():
                raise ValueError(f'UpUp 参考素材不是有效的 fileId（file_...），且本地文件不存在：{p.name}')
            references.append({'fileId': f'<pending-upload:{p.name}>'})
            continue
        raise ValueError(f'UpUp 请求体仅接受有效的 fileId（file_...），不可直接发送路径或非法标识：{Path(ref).name}')

    payload: dict = {
        'model': str(offering.get('invocation_id') or offering.get('model_id') or '').strip(),
        'kind': offering_kind,
        'prompt': text,
    }
    if parameters:
        payload['parameters'] = parameters
    if references:
        payload['references'] = references
    return UP8_PROTOCOL, '/v1/generations', payload


def parse_up8_estimate(raw_json: dict) -> dict:
    """Normalize POST /v1/generations/estimate response into OpenEdit cost_estimate dict."""
    if not isinstance(raw_json, dict):
        raise ValueError('UpUp /v1/generations/estimate 返回了非法的响应结构。')
    points = _finite_nonnegative(raw_json.get('points'))
    if points is None:
        raise ValueError('UpUp /v1/generations/estimate 未返回有效的非负积分报价。')
    unit = str(raw_json.get('unit') or '').strip().upper() or None
    price_version = str(raw_json.get('priceVersion') or '').strip() or None
    raw_breakdown = raw_json.get('breakdown')
    if isinstance(raw_breakdown, list):
        breakdown = [str(item) for item in raw_breakdown]
    elif isinstance(raw_breakdown, dict):
        breakdown = [f'{k}={v}' for k, v in raw_breakdown.items()]
    elif raw_breakdown is not None:
        breakdown = [str(raw_breakdown)]
    else:
        breakdown = [f'points={points:g}']
    return {
        'amount': float(points),
        'currency': 'credits',
        'label': f'{points:g} 积分',
        'breakdown': breakdown,
        'source': 'live_estimate',
        'unit': unit,
        'price_version': price_version,
    }


def extract_up8_outputs(resp: dict) -> list[dict]:
    """Extract downloadable file outputs from UpUp GET /v1/generations/{id} response."""
    if not isinstance(resp, dict):
        return []
    if resp.get('outputsExpired') is True:
        raise Up8ApiError(410, 'FILE_EXPIRED', '生成产物已超过 24 小时保留期（outputsExpired=true），无法下载。')
    outputs = resp.get('outputs')
    if not isinstance(outputs, list):
        return []
    items: list[dict] = []
    for entry in outputs:
        if not isinstance(entry, dict):
            continue
        etype = str(entry.get('type') or '').strip().lower()
        if etype == 'text':
            continue
        url = str(entry.get('url') or '').strip() or None
        file_id = str(entry.get('fileId') or '').strip() or None
        content_type = str(entry.get('contentType') or '').strip().lower() or None
        if not url and not file_id:
            continue
        item = {'url': url, 'file_id': file_id, 'content_type': content_type}
        items.append(item)
    return items


def guess_ext_from_content_type(content_type: str | None) -> str | None:
    if not content_type:
        return None
    clean = str(content_type).split(';', 1)[0].strip().lower()
    return _CONTENT_TYPE_EXT.get(clean)
