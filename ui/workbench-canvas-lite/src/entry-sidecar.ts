import { mountCanvasApp } from './app';
import type { CanvasTransport } from './transport';
import type { CanvasTake, ProvidersResponse } from './types';

declare global {
  interface Window {
    __ANTIGRAVITY_SIDECAR_CONFIG__?: {
      token?: string;
      conversationId?: string;
      remoteHost?: boolean;
    } | null;
    __ANTIGRAVITY_SIDECAR_SEARCH__?: string;
  }
}

function resolveToken(): string {
  const injected = window.__ANTIGRAVITY_SIDECAR_CONFIG__;
  if (injected && typeof injected.token === 'string' && injected.token) {
    return injected.token;
  }
  const rawSearch = typeof window.__ANTIGRAVITY_SIDECAR_SEARCH__ === 'string' && window.__ANTIGRAVITY_SIDECAR_SEARCH__
    ? window.__ANTIGRAVITY_SIDECAR_SEARCH__
    : (window.location.search || '');
  const search = rawSearch && !rawSearch.startsWith('?') ? `?${rawSearch}` : rawSearch;
  return new URLSearchParams(search).get('token') || '';
}

async function parseJsonResponse<T>(res: Response): Promise<T> {
  const text = await res.text();
  if (!text.trim()) {
    return (res.ok ? {} : { error: `HTTP ${res.status} ${res.statusText || 'Error'}`.trim() }) as T;
  }
  try {
    const parsed = JSON.parse(text) as Record<string, unknown>;
    if (!res.ok && parsed && typeof parsed === 'object' && !('error' in parsed)) {
      return { ...parsed, error: `HTTP ${res.status} ${res.statusText || 'Error'}`.trim() } as T;
    }
    return parsed as T;
  } catch {
    return { error: `HTTP ${res.status}: ${text.slice(0, 160).trim()}` } as T;
  }
}

interface HttpRequestOptions {
  timeoutMs?: number;
  controller?: AbortController;
}

const DEFAULT_GET_TIMEOUT_MS = 15000;
const DEFAULT_POST_TIMEOUT_MS = 30000;
const PLAYBACK_BLOB_TIMEOUT_MS = 15000;
const MAX_PLAYBACK_BLOB_BYTES = 64 * 1024 * 1024;

let activeCanvasController: AbortController | null = null;
let activeProjectsController: AbortController | null = null;

async function fetchPlaybackBlob(projectId: string, localPath: string, externalSignal?: AbortSignal): Promise<Blob | null> {
  if (!projectId || !localPath) return null;
  const url = `/api/media?project=${encodeURIComponent(projectId)}&path=${encodeURIComponent(localPath)}&playback=1`;
  const headers: Record<string, string> = {};
  const token = resolveToken();
  if (token) headers['X-Sidecar-Token'] = token;

  const ctrl = new AbortController();
  const onExternalAbort = () => ctrl.abort();
  if (externalSignal) {
    if (externalSignal.aborted) return null;
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }
  const timer = window.setTimeout(() => ctrl.abort(), PLAYBACK_BLOB_TIMEOUT_MS);
  try {
    const res = await fetch(url, {
      cache: 'no-store',
      credentials: 'same-origin',
      redirect: 'error',
      headers,
      signal: ctrl.signal,
    });
    if (res.status !== 200) {
      await res.body?.cancel().catch(() => {});
      return null;
    }
    const contentType = (res.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase();
    if (!contentType.startsWith('video/')) {
      await res.body?.cancel().catch(() => {});
      return null;
    }
    const rawLen = res.headers.get('Content-Length');
    const expectedLen = rawLen !== null ? Number(rawLen) : NaN;
    if (rawLen !== null && (!Number.isFinite(expectedLen) || expectedLen <= 0 || expectedLen > MAX_PLAYBACK_BLOB_BYTES)) {
      await res.body?.cancel().catch(() => {});
      return null;
    }
    const blob = await res.blob();
    if (ctrl.signal.aborted) return null;
    if (blob.size <= 0 || blob.size > MAX_PLAYBACK_BLOB_BYTES) return null;
    if (Number.isFinite(expectedLen) && expectedLen > 0 && blob.size !== expectedLen) return null;
    return blob;
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
    if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort);
  }
}

async function httpGet<T>(url: string, opts?: HttpRequestOptions): Promise<T> {
  const headers: Record<string, string> = {};
  const token = resolveToken();
  if (token) headers['X-Sidecar-Token'] = token;
  const timeoutMs = opts?.timeoutMs ?? DEFAULT_GET_TIMEOUT_MS;
  const ctrl = opts?.controller ?? new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    ctrl.abort();
  }, timeoutMs);
  try {
    const res = await fetch(url, {
      cache: 'no-store',
      credentials: 'same-origin',
      headers,
      signal: ctrl.signal,
    });
    return await parseJsonResponse<T>(res);
  } catch (err) {
    if (timedOut) {
      return { error: `请求超时（${Math.round(timeoutMs / 1000)}s），请点击右上角「刷新」重试` } as T;
    }
    if (ctrl.signal.aborted) {
      return { error: '请求已取消', aborted: true } as T;
    }
    return { error: err instanceof Error ? err.message : String(err) } as T;
  } finally {
    window.clearTimeout(timer);
  }
}

async function httpPost<T>(url: string, body: object, opts?: HttpRequestOptions): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const token = resolveToken();
  if (token) headers['X-Sidecar-Token'] = token;
  const timeoutMs = opts?.timeoutMs ?? DEFAULT_POST_TIMEOUT_MS;
  const ctrl = opts?.controller ?? new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    ctrl.abort();
  }, timeoutMs);
  try {
    const res = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers,
      body: JSON.stringify(body),
      signal: ctrl.signal,
    });
    return await parseJsonResponse<T>(res);
  } catch (err) {
    if (timedOut) {
      return { error: `请求超时（${Math.round(timeoutMs / 1000)}s），请点击右上角「刷新」重试` } as T;
    }
    if (ctrl.signal.aborted) {
      return { error: '请求已取消', aborted: true } as T;
    }
    return { error: err instanceof Error ? err.message : String(err) } as T;
  } finally {
    window.clearTimeout(timer);
  }
}

const transport: CanvasTransport = {
  mode: 'http',
  getProjects: async () => {
    if (activeProjectsController) activeProjectsController.abort();
    const controller = new AbortController();
    activeProjectsController = controller;
    try {
      return await httpGet('/api/projects', { controller });
    } finally {
      if (activeProjectsController === controller) activeProjectsController = null;
    }
  },
  getCanvas: async (project) => {
    if (activeCanvasController) activeCanvasController.abort();
    const controller = new AbortController();
    activeCanvasController = controller;
    try {
      return await httpGet(`/api/canvas?project=${encodeURIComponent(project)}`, { controller });
    } finally {
      if (activeCanvasController === controller) activeCanvasController = null;
    }
  },
  getProviders: () => httpGet<ProvidersResponse & { error?: string }>('/api/providers'),
  saveProviders: (body) => httpPost('/api/providers/save', body),
  syncProvider: (provider) => httpPost('/api/providers/sync', { provider }, { timeoutMs: 95000 }),
  testProvider: (provider) => httpPost('/api/providers/test', { provider }, { timeoutMs: 35000 }),
  openMediaExternal: (project, path) => httpPost('/api/media/open', { project, path }),
  readPlaybackBlob: (project, path, signal) => fetchPlaybackBlob(project, path, signal),
  resolveMediaUrl(projectId: string, take: CanvasTake | null): string | null {
    if (!take) return null;
    if (take.local_path && take.exists !== false) {
      const token = resolveToken();
      const suffix = token ? `&token=${encodeURIComponent(token)}` : '';
      return `/api/media?project=${encodeURIComponent(projectId)}&path=${encodeURIComponent(take.local_path)}${suffix}`;
    }
    if (take.remote_url && /^https?:\/\//i.test(take.remote_url)) {
      return take.remote_url;
    }
    return null;
  },
};

mountCanvasApp(transport);
