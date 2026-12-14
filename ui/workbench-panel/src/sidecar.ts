import { renderWorkbench } from './render';
import type {
  AccountRefreshTarget,
  ActiveTab,
  JobView,
  SettingsUpdate,
  WorkbenchHostBridge,
  WorkbenchState,
} from './types';

declare global {
  interface Window {
    __INITIAL_STATE__?: WorkbenchState;
  }
}

const CACHE_KEY = 'openedit_wb_state_v2';

function loadInitialState(): { state: WorkbenchState | null; fromInline: boolean } {
  if (window.__INITIAL_STATE__ && window.__INITIAL_STATE__.core) {
    saveCachedState(window.__INITIAL_STATE__);
    return { state: window.__INITIAL_STATE__, fromInline: true };
  }
  try {
    const raw = window.localStorage.getItem(CACHE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as WorkbenchState;
      if (parsed && parsed.core) {
        return { state: parsed, fromInline: false };
      }
    }
  } catch {
    // ignore storage errors
  }
  return { state: null, fromInline: false };
}

function saveCachedState(next: WorkbenchState | null): void {
  if (!next || !next.core) return;
  try {
    window.localStorage.setItem(CACHE_KEY, JSON.stringify(next));
  } catch {
    // ignore storage quota errors
  }
}

const boot = loadInitialState();
let activeTab: ActiveTab = 'overview';
let settingsOpen = false;
let busy = false;
let savingSettings = false;
let refreshingState = false;
let refreshingColab = false;
let refreshingFlow = false;
let notice = '';
let state: WorkbenchState | null = boot.state;
let job: JobView | null = null;
let pollTimer: number | null = null;

function stopPoll() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer);
    pollTimer = null;
  }
}

async function apiGet(path: string): Promise<Record<string, unknown>> {
  const res = await fetch(path, { credentials: 'same-origin' });
  return await res.json() as Record<string, unknown>;
}

async function apiPost(path: string, body: Record<string, unknown>): Promise<Record<string, unknown>> {
  const res = await fetch(path, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return await res.json() as Record<string, unknown>;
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
    const qs: string[] = [];
    if (opts?.liveCloud) qs.push('live_cloud=1');
    if (opts?.force) qs.push('force=1');
    const url = qs.length ? `/api/state?${qs.join('&')}` : '/api/state';
    const data = await apiGet(url);
    if (data && 'core' in data) {
      state = data as unknown as WorkbenchState;
      saveCachedState(state);
      notice = '';
    } else if (data && data.error) {
      notice = `读取状态失败: ${String(data.error)}`;
    }
  } catch (err) {
    notice = `读取状态失败: ${err instanceof Error ? err.message : String(err)}`;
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
    const data = await apiPost('/api/accounts/refresh', { target });
    if (data && data.accounts && state) {
      state = {
        ...state,
        accounts: data.accounts as WorkbenchState['accounts'],
        ...(data.cloud ? { cloud: data.cloud as WorkbenchState['cloud'] } : {}),
      };
      saveCachedState(state);
      notice = '';
    } else if (data && data.error) {
      notice = `刷新账号信息失败: ${String(data.error)}`;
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
    const data = await apiGet(`/api/job?job_id=${encodeURIComponent(jobId)}`);
    const jobState = String(data.state || 'running');
    job = { jobId, label, state: jobState, log: String(data.log || `任务状态: ${jobState}`) };
    draw();
    if (jobState === 'running') {
      pollTimer = window.setTimeout(() => void pollJob(jobId, label), 1200);
      return;
    }
    await refreshState({ force: true });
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
    const data = await apiPost('/api/install', {
      kind,
      item_id: itemId,
      skip_runtime: false,
      hf_mirror: Boolean(state?.settings?.hf_mirror),
    });
    const jobId = typeof data?.job_id === 'string' ? data.job_id : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动安装任务');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label, state: 'running', log: '任务已启动，正在下载与配置，请稍候...' };
    busy = false;
    draw();
    await pollJob(jobId, label);
  } catch (err) {
    notice = `安装失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    draw();
  }
}

async function uninstallExtension(itemId: string, label: string) {
  busy = true;
  notice = '';
  draw();
  try {
    const data = await apiPost('/api/uninstall', { item_id: itemId });
    if (data?.error) notice = String(data.error);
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
    const data = await apiPost('/api/settings', opts as Record<string, unknown>);
    if (data?.error) {
      if (state && prevSettings) state.settings = prevSettings;
      notice = String(data.error);
    } else if (data?.state && typeof data.state === 'object' && 'core' in (data.state as Record<string, unknown>)) {
      state = data.state as WorkbenchState;
      saveCachedState(state);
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
    const data = await apiPost('/api/cloud/start', {});
    job = {
      jobId: '-',
      label: '开启常驻机',
      state: data?.status === 'started' || data?.status === 'already_running' ? 'succeeded' : 'failed',
      log: JSON.stringify(data, null, 2),
    };
    await refreshState({ force: true });
  } catch (err) {
    notice = `开启常驻机失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    busy = false;
    draw();
  }
}

async function stopAllCloud() {
  busy = true;
  notice = '';
  draw();
  try {
    const data = await apiPost('/api/cloud/stop-all', {});
    job = {
      jobId: '-',
      label: 'Colab 全停止损',
      state: data?.status === 'stopped' ? 'succeeded' : 'failed',
      log: JSON.stringify(data, null, 2),
    };
    await refreshState({ force: true });
  } catch (err) {
    notice = `全停失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    busy = false;
    draw();
  }
}

async function bootstrapCloud() {
  busy = true;
  notice = '';
  draw();
  try {
    const data = await apiPost('/api/cloud/bootstrap', {});
    const jobId = typeof data?.job_id === 'string' ? data.job_id : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动云端初始化任务');
      busy = false;
      draw();
      return;
    }
    job = { jobId, label: '云端一键初始化', state: 'running', log: '正在自动配置 Colab CLI、rclone 与 OpenEditCloud 目录...' };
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
    const data = await apiPost('/api/cloud/cache-clean', opts);
    if (data?.error || data?.status === 'failed') {
      notice = String(data?.error || '缓存清理失败');
    } else {
      job = {
        jobId: '-',
        label: opts.all ? '清空云盘模型缓存' : `清理缓存 ${opts.key || ''}`,
        state: 'succeeded',
        log: JSON.stringify(data, null, 2),
      };
      await refreshState({ force: true });
    }
  } catch (err) {
    notice = `缓存清理失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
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

draw();
if (!boot.fromInline || (boot.state && '_stale' in (boot.state as unknown as Record<string, unknown>))) {
  void refreshState();
} else if (boot.state) {
  // Subtle background refresh only if local cached state is missing accounts metadata.
  if (!boot.state.accounts) {
    void refreshState();
  }
}
