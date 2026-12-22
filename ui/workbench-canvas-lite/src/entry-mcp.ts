import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';
import { mountCanvasApp } from './app';
import type { CanvasLoadResponse, CanvasTransport, ProjectsListResponse } from './transport';
import type { CanvasTake, ProvidersResponse } from './types';

const app = new App({ name: 'OpenEdit Production Canvas', version: '1.0.0' }, {});
let mediaOrigin: string | null = null;
let initialData: {
  projects?: ProjectsListResponse;
  providers?: ProvidersResponse;
  active_canvas?: CanvasLoadResponse | null;
} | null = null;
let externalUpdateCb: (() => void) | null = null;
const dataUrlCache = new Map<string, string>();
let resolveReady!: () => void;
const readyPromise = new Promise<void>((resolve) => { resolveReady = resolve; });

function parsePayload(result: unknown): Record<string, unknown> {
  if (!result || typeof result !== 'object') return { error: 'Empty response' };
  const r = result as { isError?: boolean; structuredContent?: unknown; content?: Array<{ type?: string; text?: string }> };
  if (r.structuredContent && typeof r.structuredContent === 'object') {
    return r.structuredContent as Record<string, unknown>;
  }
  if (Array.isArray(r.content)) {
    for (const item of r.content) {
      if (item?.type === 'text' && typeof item.text === 'string') {
        try {
          const parsed = JSON.parse(item.text);
          if (parsed && typeof parsed === 'object') return parsed as Record<string, unknown>;
        } catch {
          if (r.isError) return { error: item.text };
          // keep scanning
        }
      }
    }
  }
  return { error: 'Invalid MCP response' };
}

function captureMediaOrigin(data: Record<string, unknown>) {
  if ('media_origin' in data) {
    mediaOrigin = typeof data.media_origin === 'string' && data.media_origin ? data.media_origin : null;
  }
}

async function rpc<T>(action: string, payload?: object): Promise<T> {
  await readyPromise;
  const res = await app.callServerTool({
    name: 'wb_canvas_rpc',
    arguments: payload ? { action, payload: { ...payload } } : { action },
  });
  const data = parsePayload(res);
  if (action === 'projects') captureMediaOrigin(data);
  return data as T;
}

function applyTheme(ctx: ReturnType<typeof app.getHostContext>) {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

const transport: CanvasTransport = {
  mode: 'mcp',
  getInitialData: () => initialData,
  onExternalUpdate: (cb) => { externalUpdateCb = cb; },
  getProjects: () => rpc('projects'),
  getCanvas: (project) => rpc('canvas', { project }),
  getProviders: () => rpc('providers'),
  saveProviders: (body) => rpc('save_providers', body),
  syncProvider: (provider) => rpc('sync_provider', { provider }),
  testProvider: (provider) => rpc('test_provider', { provider }),
  resolveMediaUrl(projectId: string, take: CanvasTake | null): string | null {
    if (!take) return null;
    if (take.local_path && take.exists !== false) {
      if (mediaOrigin) {
        return `${mediaOrigin}/api/media?project=${encodeURIComponent(projectId)}&path=${encodeURIComponent(take.local_path)}`;
      }
      const cached = dataUrlCache.get(`${projectId}|${take.local_path}`);
      if (cached) return cached;
      if (take.remote_url && /^https?:\/\//i.test(take.remote_url)) {
        return take.remote_url;
      }
      return null;
    }
    if (take.remote_url && /^https?:\/\//i.test(take.remote_url)) {
      return take.remote_url;
    }
    return null;
  },
  async readMediaFallback(projectId: string, localPath: string): Promise<string | null> {
    const key = `${projectId}|${localPath}`;
    const hit = dataUrlCache.get(key);
    if (hit) return hit;
    const res = await rpc<{ data_url?: string; error?: string }>('read_media', { project: projectId, path: localPath });
    if (typeof res?.data_url === 'string' && res.data_url.startsWith('data:')) {
      if (dataUrlCache.size >= 10) dataUrlCache.delete(dataUrlCache.keys().next().value!);
      dataUrlCache.set(key, res.data_url);
      return res.data_url;
    }
    return null;
  },
};

app.ontoolresult = (result) => {
  const data = parsePayload(result);
  captureMediaOrigin(data);
  if (data.projects || data.providers || data.active_canvas) {
    initialData = {
      projects: data.projects as ProjectsListResponse | undefined,
      providers: data.providers as ProvidersResponse | undefined,
      active_canvas: (data.active_canvas as CanvasLoadResponse | null | undefined) ?? null,
    };
    externalUpdateCb?.();
  }
};

app.onhostcontextchanged = (ctx) => {
  applyTheme(ctx);
};

// Mount immediately before handshake finishes so frame 1 is never blank.
mountCanvasApp(transport);
void app.connect().then(() => {
  applyTheme(app.getHostContext());
  resolveReady();
}).catch(() => {
  resolveReady();
});
