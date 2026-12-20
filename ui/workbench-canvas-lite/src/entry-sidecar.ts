import { mountCanvasApp } from './app';
import type { CanvasTransport } from './transport';
import type { CanvasTake, ProvidersResponse } from './types';

const TOKEN = new URLSearchParams(window.location.search).get('token') || '';

async function httpGet<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: 'no-store' });
  return await res.json() as T;
}

async function httpPost<T>(url: string, body: Record<string, unknown>): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (TOKEN) headers['X-Sidecar-Token'] = TOKEN;
  const res = await fetch(url, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  return await res.json() as T;
}

const transport: CanvasTransport = {
  mode: 'http',
  getProjects: () => httpGet('/api/projects'),
  createProject: (title) => httpPost('/api/projects', { title }),
  deleteProject: (project) => httpPost('/api/projects/delete', { project }),
  getCanvas: (project) => httpGet(`/api/canvas?project=${encodeURIComponent(project)}`),
  updateNode: (body) => httpPost('/api/canvas/node', body),
  getProviders: () => httpGet<ProvidersResponse & { error?: string }>('/api/providers'),
  saveProviders: (body) => httpPost('/api/providers/save', body),
  syncProvider: (provider) => httpPost('/api/providers/sync', { provider }),
  testProvider: (provider) => httpPost('/api/providers/test', { provider }),
  resolveMediaUrl(projectId: string, take: CanvasTake | null): string | null {
    if (!take) return null;
    if (take.local_path && take.exists !== false) {
      return `/api/media?project=${encodeURIComponent(projectId)}&path=${encodeURIComponent(take.local_path)}`;
    }
    if (take.remote_url && /^https?:\/\//i.test(take.remote_url)) {
      return take.remote_url;
    }
    return null;
  },
};

mountCanvasApp(transport);
