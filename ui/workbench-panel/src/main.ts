import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';
import { renderWorkbench } from './render';
import type {
  AccountRefreshTarget,
  ActiveTab,
  JobView,
  SettingsUpdate,
  WorkbenchHostBridge,
  WorkbenchState,
} from './types';

const CACHE_KEY = 'openedit_wb_state_v2';
const app = new App({ name: 'OpenEdit Video Workbench', version: '1.0.0' }, {});

let activeTab: ActiveTab = 'overview';
let settingsOpen = false;
let busy = false;
let savingSettings = false;
let refreshingState = false;
let refreshingColab = false;
let refreshingFlow = false;
let notice = '';
let state: WorkbenchState | null = loadCachedState();
let job: JobView | null = null;
let pollTimer: number | null = null;

function loadCachedState(): WorkbenchState | null {
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as WorkbenchState;
    return parsed && parsed.core ? parsed : null;
  } catch {
    return null;
  }
}

function saveCachedState(next: WorkbenchState | null): void {
  if (!next || !next.core) return;
  try {
    window.localStorage.setItem(CACHE_KEY, JSON.stringify(next));
  } catch {
    // ignore storage quota errors
  }
}

function parseResultPayload(result: unknown): Record<string, unknown> | null {
  if (!result || typeof result !== 'object') return null;
  const r = result as { structuredContent?: unknown; content?: Array<{ type?: string; text?: string }> };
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
          // ignore
        }
      }
    }
  }
  return null;
}

function applyContextTheme(ctx: ReturnType<typeof app.getHostContext>) {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

function stopPoll() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer);
    pollTimer = null;
  }
}

function draw() {
  const root = document.getElementById('root');
  if (!root) return;
  renderWorkbench(root, {
    state,
    activeTab,
    settingsOpen,
    busy,
    savingSettings,
    refreshingState,
    refreshingColab,
    refreshingFlow,
    notice,
    job,
    onTabChange: (tab) => {
      activeTab = tab;
      draw();
    },
    onToggleSettings: () => {
      settingsOpen = !settingsOpen;
      draw();
    },
    onDismissJob: () => {
      stopPoll();
      job = null;
      draw();
    },
    bridge,
  });
}

async function refreshState(opts?: { force?: boolean; liveCloud?: boolean }) {
  refreshingState = true;
  draw();
  try {
    const res = await app.callServerTool({
      name: 'wb_state',
      arguments: {
        ...(opts?.liveCloud ? { live_cloud: true } : {}),
        ...(opts?.force ? { force: true } : {}),
      },
    });
    const data = parseResultPayload(res);
    if (data && 'core' in data) {
      state = data as unknown as WorkbenchState;
      saveCachedState(state);
      notice = '';
    }
  } catch (err) {
    notice = `刷新状态失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    refreshingState = false;
    draw();
  }
}

async function refreshAccounts(target: AccountRefreshTarget) {
  if (target === 'colab' || target === 'all') refreshingColab = true;
  if (target === 'flow' || target === 'all') refreshingFlow = true;
  draw();
  try {
    const res = await app.callServerTool({
      name: 'wb_state',
      arguments: { live_accounts: target, force: true },
    });
    const data = parseResultPayload(res);
    if (data && 'core' in data) {
      state = data as unknown as WorkbenchState;
      saveCachedState(state);
      notice = '';
    }
  } catch (err) {
    notice = `刷新账号信息失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    if (target === 'colab' || target === 'all') refreshingColab = false;
    if (target === 'flow' || target === 'all') refreshingFlow = false;
    draw();
  }
}

async function pollJob(jobId: string, label: string) {
  stopPoll();
  try {
    const res = await app.callServerTool({ name: 'job_status', arguments: { job_id: jobId } });
    const data = parseResultPayload(res);
    if (data) {
      const jobState = String(data.state || 'running');
      const tail = String(data.stdout_tail || data.stderr_tail || data.error || '');
      job = { jobId, label, state: jobState, log: tail || `任务状态: ${jobState}` };
      draw();
      if (jobState === 'running' || jobState === 'cancelling' || jobState === 'timing_out') {
        pollTimer = window.setTimeout(() => void pollJob(jobId, label), 1200);
        return;
      }
      await refreshState({ force: true });
    }
  } catch (err) {
    job = { jobId, label, state: 'failed', log: String(err) };
    draw();
  }
}

async function startInstall(kind: 'workbench' | 'tier' | 'extension' | 'component', itemId: string, label: string) {
  busy = true;
  notice = '';
  draw();
  try {
    const res = await app.callServerTool({
      name: 'wb_install',
      arguments: {
        kind,
        item_id: itemId,
        skip_runtime: false,
        hf_mirror: Boolean(state?.settings?.hf_mirror),
      },
    });
    const data = parseResultPayload(res);
    const jobId = data?.job_id ? String(data.job_id) : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动安装任务');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label, state: String(data?.state || 'running'), log: '任务已启动，正在下载与配置...' };
    busy = false;
    draw();
    await pollJob(jobId, label);
  } catch (err) {
    notice = `安装启动失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    draw();
  }
}

async function uninstallExtension(extId: string, label: string) {
  busy = true;
  notice = '';
  draw();
  try {
    const res = await app.callServerTool({ name: 'wb_uninstall', arguments: { item_id: extId } });
    const data = parseResultPayload(res);
    if (data && 'error' in data && data.error) notice = String(data.error);
    else {
      job = { jobId: '-', label: `移除 ${label}`, state: 'succeeded', log: JSON.stringify(data, null, 2) };
      await refreshState({ force: true });
    }
  } catch (err) {
    notice = `移除失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    busy = false;
    draw();
  }
}

async function saveSettings(opts: SettingsUpdate, closeDrawer = false) {
  const prevSettings = state?.settings ? { ...state.settings } : undefined;
  if (state) {
    state = {
      ...state,
      settings: { ...(state.settings || {}), ...opts },
      accounts: state.accounts ? {
        ...state.accounts,
        colab: {
          ...state.accounts.colab,
          ...(opts.compute_mode ? { compute_mode: opts.compute_mode } : {}),
          ...(opts.cloud_profile ? { profile: opts.cloud_profile } : {}),
        },
      } : undefined,
    };
    saveCachedState(state);
  }
  if (closeDrawer) settingsOpen = false;
  savingSettings = true;
  notice = '';
  draw();
  try {
    const res = await app.callServerTool({ name: 'wb_settings', arguments: opts as Record<string, unknown> });
    const data = parseResultPayload(res);
    if (data && 'error' in data && data.error) {
      if (state && prevSettings) state.settings = prevSettings;
      notice = String(data.error);
    } else {
      await refreshState({ force: true });
    }
  } catch (err) {
    if (state && prevSettings) state.settings = prevSettings;
    notice = `保存设置失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    savingSettings = false;
    draw();
  }
}

async function startPersistentCloud() {
  busy = true;
  notice = '';
  draw();
  try {
    const res = await app.callServerTool({
      name: 'start_job',
      arguments: { operation: 'cloud', params: { subcommand: 'start' }, timeout_seconds: 180 },
    });
    const data = parseResultPayload(res);
    const jobId = data?.job_id ? String(data.job_id) : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动常驻工作会话');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label: '开启常驻机', state: String(data?.state || 'running'), log: '正在分配 Colab GPU 常驻工作会话...' };
    busy = false;
    draw();
    await pollJob(jobId, '开启常驻机');
  } catch (err) {
    notice = `开启常驻机失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    draw();
  }
}

async function stopAllCloud() {
  busy = true;
  notice = '';
  draw();
  try {
    const res = await app.callServerTool({
      name: 'start_job',
      arguments: { operation: 'cloud', params: { subcommand: 'stop-all' }, timeout_seconds: 60 },
    });
    const data = parseResultPayload(res);
    const jobId = data?.job_id ? String(data.job_id) : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动全停止损任务');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label: 'Colab 全停止损', state: String(data?.state || 'running'), log: '正在停止所有活动 Colab 实例...' };
    busy = false;
    draw();
    await pollJob(jobId, 'Colab 全停止损');
  } catch (err) {
    notice = `全停失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    draw();
  }
}

async function bootstrapCloud() {
  busy = true;
  notice = '';
  draw();
  try {
    const res = await app.callServerTool({
      name: 'start_job',
      arguments: { operation: 'cloud', params: { subcommand: 'bootstrap', live: true }, timeout_seconds: 300 },
    });
    const data = parseResultPayload(res);
    const jobId = data?.job_id ? String(data.job_id) : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动云端初始化任务');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label: '云端一键初始化', state: String(data?.state || 'running'), log: '正在自动配置 Colab CLI、rclone 与 OpenEditCloud 目录...' };
    busy = false;
    draw();
    await pollJob(jobId, '云端一键初始化');
  } catch (err) {
    notice = `云端初始化失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    draw();
  }
}

async function cleanCachedModels(opts: { key?: string; all?: boolean }) {
  busy = true;
  notice = '';
  draw();
  try {
    const params: Record<string, unknown> = { subcommand: 'cache-clean' };
    if (opts.all) params.all = true;
    else if (opts.key) params.keys = opts.key;
    const res = await app.callServerTool({
      name: 'start_job',
      arguments: { operation: 'cloud', params, timeout_seconds: 120 },
    });
    const data = parseResultPayload(res);
    const jobId = data?.job_id ? String(data.job_id) : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动缓存清理任务');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label: opts.all ? '清空云盘模型缓存' : `清理缓存 ${opts.key || ''}`, state: String(data?.state || 'running'), log: '正在清理 Google Drive 模型缓存...' };
    busy = false;
    draw();
    await pollJob(jobId, job.label);
  } catch (err) {
    notice = `缓存清理失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    draw();
  }
}

const bridge: WorkbenchHostBridge = {
  refreshState,
  refreshAccounts,
  saveSettings,
  startInstall,
  uninstallExtension,
  startPersistentCloud,
  stopAllCloud,
  bootstrapCloud,
  cleanCachedModels,
  stopPoll,
};

app.ontoolinput = () => {
  draw();
};

app.ontoolresult = (result) => {
  const payload = parseResultPayload(result);
  if (payload && 'core' in payload) {
    state = payload as unknown as WorkbenchState;
    saveCachedState(state);
    notice = '';
  }
  draw();
};

app.onhostcontextchanged = (ctx) => {
  applyContextTheme(ctx);
};

async function init() {
  draw();
  await app.connect();
  applyContextTheme(app.getHostContext());
  if (!state) {
    await refreshState();
  } else {
    void refreshState();
  }
}

void init();
