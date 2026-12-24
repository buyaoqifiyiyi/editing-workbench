import { formatJobPresentation } from './job-format';
import { parseWorkbenchUpdateLog, renderWorkbench } from './render';
import type {
  AccountRefreshTarget,
  ActiveTab,
  JobView,
  LoginProvider,
  SettingsUpdate,
  UpdateFeedback,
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
let userPickedTab = false;
let settingsOpen = false;
let busy = false;
let savingSettings = false;
let refreshingState = false;
let refreshingColab = false;
let refreshingFlow = false;
let refreshingLibtv = false;
let checkingUpdate = false;
let verifyingVersions = false;
let updatingWorkbench = false;
let updateFeedback: UpdateFeedback | null = null;
let notice = '';
let state: WorkbenchState | null = boot.state;
let job: JobView | null = null;
let jobLogOpen = false;
let userToggledJobLog = false;
let cancellingJob = false;
let lastDoneMarkers = 0;
let pollTimer: number | null = null;
let authWatchTimer: number | null = null;
let compUpdateTimer: number | null = null;
let compUpdateWatchStarted = 0;

function stopComponentUpdateWatch() {
  if (compUpdateTimer !== null) {
    window.clearTimeout(compUpdateTimer);
    compUpdateTimer = null;
  }
}

function syncComponentUpdateWatch() {
  const rec = state?.core?.component_update || updateFeedback?.componentUpdate;
  if (!rec || rec.status !== 'running') {
    compUpdateWatchStarted = 0;
    stopComponentUpdateWatch();
    return;
  }
  if (!compUpdateWatchStarted) {
    compUpdateWatchStarted = Date.now();
  }
  if (Date.now() - compUpdateWatchStarted > 120000) {
    stopComponentUpdateWatch();
    return;
  }
  if (compUpdateTimer !== null) return;
  compUpdateTimer = window.setTimeout(() => {
    compUpdateTimer = null;
    void refreshState({ force: true }).finally(() => syncComponentUpdateWatch());
  }, 2500);
}

function syncInitialTab() {
  if (!userPickedTab && state && !state.core?.ready) {
    activeTab = 'setup';
  }
}

syncInitialTab();

function stopAuthWatch() {
  if (authWatchTimer !== null) {
    window.clearTimeout(authWatchTimer);
    authWatchTimer = null;
  }
}

function stopPoll() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer);
    pollTimer = null;
  }
  stopAuthWatch();
}

function startAuthWatch(provider: LoginProvider) {
  stopAuthWatch();
  const watchStart = Date.now() / 1000 - 2;
  let attempts = 0;
  const tick = async () => {
    attempts += 1;
    if (attempts > 48) {
      stopAuthWatch();
      return;
    }
    try {
      await refreshState({ force: true });
      const auth = state?.auth_login;
      if (auth && auth.provider === provider && (auth.started_at || 0) >= watchStart) {
        if (auth.state === 'succeeded') {
          stopAuthWatch();
          notice = auth.message || `${provider === 'colab' ? 'Google Colab' : 'LibTV MCP'} 授权成功，正在同步最新状态...`;
          draw();
          void refreshAccounts(provider === 'colab' ? 'colab' : 'libtv');
          return;
        }
        if (auth.state === 'failed') {
          stopAuthWatch();
          notice = auth.message || `授权失败：${auth.error || '未知错误'}`;
          draw();
          return;
        }
      }
    } catch {
      // retry next tick
    }
    authWatchTimer = window.setTimeout(() => void tick(), 2500);
  };
  authWatchTimer = window.setTimeout(() => void tick(), 2500);
}

function combineJobLogs(stderr: string, stdout: string, fallback = ''): string {
  const parts = [stderr.trim(), stdout.trim()].filter(Boolean);
  return parts.length > 0 ? parts.join('\n') : fallback.trim();
}

function syncActiveJobFromState(nextState: WorkbenchState | null): void {
  const active = nextState?.active_job;
  if (!active || !active.job_id) return;
  const activeRunning = active.state === 'running' || active.state === 'cancelling' || active.state === 'timing_out';
  if (!activeRunning) return;
  if (
    job
    && job.jobId === active.job_id
    && (job.state === 'running' || job.state === 'cancelling' || job.state === 'timing_out')
  ) {
    return;
  }
  const stdout = typeof active.stdout_tail === 'string' ? active.stdout_tail : '';
  const stderr = typeof active.stderr_tail === 'string' ? active.stderr_tail : '';
  const label = active.label || '后台下载与安装';
  const log = combineJobLogs(stderr, stdout, typeof active.log === 'string' ? active.log : '');
  job = {
    jobId: active.job_id,
    label,
    state: active.state,
    log: log || `正在后台执行 ${label}...`,
    stdout,
    stderr,
    canCancel: true,
    attachedNotice: '已自动接回后台正在进行的任务进度。',
  };
  jobLogOpen = false;
  userToggledJobLog = false;
  lastDoneMarkers = formatJobPresentation(job).doneMarkers;
  draw();
  void pollJob(active.job_id, label);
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
    refreshingLibtv,
    checkingUpdate,
    verifyingVersions,
    updatingWorkbench,
    updateFeedback,
    notice,
    job,
    jobLogOpen,
    cancellingJob,
    onTabChange: (tab) => {
      userPickedTab = true;
      activeTab = tab;
      draw();
    },
    onToggleSettings: () => {
      settingsOpen = !settingsOpen;
      draw();
    },
    onToggleJobLog: () => {
      jobLogOpen = !jobLogOpen;
      userToggledJobLog = true;
      draw();
    },
    onCancelJob: () => {
      if (job && job.jobId && job.jobId !== '-') {
        void cancelJob(job.jobId);
      }
    },
    onCloseJob: () => {
      stopPoll();
      job = null;
      jobLogOpen = false;
      userToggledJobLog = false;
      cancellingJob = false;
      lastDoneMarkers = 0;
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
      syncInitialTab();
      syncActiveJobFromState(state);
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
  if (target === 'libtv' || target === 'all') refreshingLibtv = true;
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
    if (target === 'libtv' || target === 'all') refreshingLibtv = false;
    draw();
  }
}

async function cancelJob(jobId: string) {
  if (!job || job.jobId !== jobId || cancellingJob) return;
  cancellingJob = true;
  job = { ...job, state: 'cancelling' };
  draw();
  try {
    await apiPost('/api/job/cancel', { job_id: jobId });
    await pollJob(jobId, job.label);
  } catch (err) {
    notice = `取消任务失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    cancellingJob = false;
    draw();
  }
}

async function pollJob(jobId: string, label: string) {
  stopPoll();
  try {
    const data = await apiGet(`/api/job?job_id=${encodeURIComponent(jobId)}`);
    const jobState = String(data.state || 'running');
    const stdout = typeof data.stdout_tail === 'string' ? data.stdout_tail : '';
    const stderr = typeof data.stderr_tail === 'string' ? data.stderr_tail : '';
    const rawLog = typeof data.log === 'string' ? data.log : '';
    const errStr = typeof data.error === 'string' ? data.error : '';
    const nextJob: JobView = {
      jobId,
      label,
      state: jobState,
      log: rawLog || combineJobLogs(stderr, stdout, errStr) || `正在执行 ${label}...`,
      stdout,
      stderr,
      canCancel: job?.jobId === jobId ? job.canCancel : true,
      ...(job?.jobId === jobId && job.attachedNotice && jobState === 'running' ? { attachedNotice: job.attachedNotice } : {}),
    };
    job = nextJob;
    const pres = formatJobPresentation(nextJob);
    if (jobState === 'running' || jobState === 'cancelling' || jobState === 'timing_out') {
      if (pres.doneMarkers > lastDoneMarkers) {
        lastDoneMarkers = pres.doneMarkers;
        void refreshState({ force: true });
      }
      draw();
      pollTimer = window.setTimeout(() => void pollJob(jobId, label), 1200);
      return;
    }
    if (!userToggledJobLog && pres.tone === 'err') {
      jobLogOpen = true;
    }
    draw();
    await refreshState({ force: true });
  } catch (err) {
    job = { jobId, label, state: 'failed', log: String(err), canCancel: false };
    if (!userToggledJobLog) jobLogOpen = true;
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
      label,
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
    const resolvedLabel = typeof data?.label === 'string' && data.label.trim() ? data.label.trim() : label;
    const attached = data?.attached === true;
    const stdout = typeof data?.stdout_tail === 'string' ? data.stdout_tail : '';
    const stderr = typeof data?.stderr_tail === 'string' ? data.stderr_tail : '';
    const rawLog = typeof data?.log === 'string' ? data.log : '';
    jobLogOpen = false;
    userToggledJobLog = false;
    lastDoneMarkers = 0;
    job = {
      jobId,
      label: resolvedLabel,
      state: String(data?.state || 'running'),
      log: rawLog || combineJobLogs(stderr, stdout) || `正在准备自动下载并配置 ${resolvedLabel}，请稍候...`,
      stdout,
      stderr,
      canCancel: true,
      ...(attached ? { attachedNotice: '后台已有下载或安装任务在跑，已为你自动接回实时进度。' } : {}),
    };
    busy = false;
    draw();
    await pollJob(jobId, resolvedLabel);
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
      jobLogOpen = false;
      userToggledJobLog = false;
      job = {
        jobId: '-',
        label: `移除 ${label}`,
        state: 'succeeded',
        log: JSON.stringify(data, null, 2),
        stdout: JSON.stringify(data, null, 2),
        canCancel: false,
      };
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
      ego_web: state.ego_web ? {
        ...state.ego_web,
        ...(opts.ego_ai_site !== undefined ? { preferred_url: opts.ego_ai_site } : {}),
        ...(Array.isArray(opts.ego_custom_sites) ? { custom_sites: opts.ego_custom_sites } : {}),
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
    const ok = data?.status === 'started' || data?.status === 'already_running';
    jobLogOpen = !ok;
    userToggledJobLog = false;
    job = {
      jobId: '-',
      label: '开启常驻机',
      state: ok ? 'succeeded' : 'failed',
      log: JSON.stringify(data, null, 2),
      stdout: JSON.stringify(data, null, 2),
      canCancel: false,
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
    const ok = data?.status === 'stopped';
    jobLogOpen = !ok;
    userToggledJobLog = false;
    job = {
      jobId: '-',
      label: 'Colab 全停止损',
      state: ok ? 'succeeded' : 'failed',
      log: JSON.stringify(data, null, 2),
      stdout: JSON.stringify(data, null, 2),
      canCancel: false,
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
    const attached = data?.attached === true;
    const stdout = typeof data?.stdout_tail === 'string' ? data.stdout_tail : '';
    const stderr = typeof data?.stderr_tail === 'string' ? data.stderr_tail : '';
    const rawLog = typeof data?.log === 'string' ? data.log : '';
    jobLogOpen = false;
    userToggledJobLog = false;
    lastDoneMarkers = 0;
    job = {
      jobId,
      label: '云端一键初始化',
      state: String(data?.state || 'running'),
      log: rawLog || combineJobLogs(stderr, stdout) || '正在自动配置 Colab CLI、rclone 与 OpenEditCloud 目录...',
      stdout,
      stderr,
      canCancel: true,
      ...(attached ? { attachedNotice: '后台已有云端初始化任务在跑，已为你自动接回实时进度。' } : {}),
    };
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
      jobLogOpen = false;
      userToggledJobLog = false;
      job = {
        jobId: '-',
        label: opts.all ? '清空云盘模型缓存' : `清理缓存 ${opts.key || ''}`,
        state: 'succeeded',
        log: JSON.stringify(data, null, 2),
        stdout: JSON.stringify(data, null, 2),
        canCancel: false,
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

async function checkUpdate() {
  checkingUpdate = true;
  updateFeedback = { phase: 'checking', message: '正在向 GitHub Releases 核对最新正式版...' };
  draw();
  try {
    const data = await apiPost('/api/release/check', {});
    const status = typeof data?.status === 'string' ? data.status : 'failed';
    if (state?.core && data) {
      state = {
        ...state,
        core: {
          ...state.core,
          ...(data.plugin_version !== undefined ? { plugin_version: data.plugin_version as string | null } : {}),
          ...(typeof data.editable_checkout === 'boolean' ? { editable_checkout: data.editable_checkout } : {}),
          release: {
            ...(state.core.release || {}),
            status,
            ...(typeof data.latest_tag === 'string' ? { latest_tag: data.latest_tag } : {}),
            ...(typeof data.url === 'string' ? { url: data.url } : {}),
            ...(typeof data.error === 'string' ? { error: data.error } : {}),
            ...(typeof data.installed_version === 'string' ? { installed_version: data.installed_version } : {}),
            ...(typeof data.finished_at === 'number' ? { finished_at: data.finished_at } : {}),
          },
        },
      };
      saveCachedState(state);
    }
    if (status === 'update_available') {
      const tag = typeof data?.latest_tag === 'string' ? data.latest_tag : '新版';
      updateFeedback = {
        phase: 'succeeded',
        status,
        message: `发现新正式版 ${tag}，点击「更新至 ${tag}」即可拉取更新。`,
      };
    } else if (status === 'up_to_date') {
      const curVer = state?.core?.version || '?';
      const latestVer = typeof data?.latest_tag === 'string' ? String(data.latest_tag).replace(/^v/i, '') : '';
      const ahead = Boolean(latestVer) && latestVer !== curVer;
      updateFeedback = {
        phase: 'succeeded',
        status,
        message: ahead
          ? `本地版本（${curVer}）高于云端最新正式版（${latestVer}）；如刚推新标签，请等待 GitHub Actions 发版完成后再点击「检查更新」。`
          : `当前已是最新正式版（${curVer}），前后台版本一致。`,
      };
    } else if (status === 'no_stable_release') {
      updateFeedback = {
        phase: 'succeeded',
        status,
        message: 'GitHub Releases 暂未发布正式版本。',
      };
    } else {
      updateFeedback = {
        phase: 'failed',
        status: 'failed',
        message: `检查更新失败：${String(data?.error || '无法连接 GitHub Releases，请检查网络或代理设置。')}`,
      };
    }
  } catch (err) {
    updateFeedback = {
      phase: 'failed',
      status: 'failed',
      message: `检查更新失败：${err instanceof Error ? err.message : String(err)}`,
    };
  } finally {
    checkingUpdate = false;
    draw();
  }
}

async function verifyVersions() {
  verifyingVersions = true;
  updateFeedback = { phase: 'verifying', message: '正在核验界面插件与后台引擎版本...' };
  draw();
  try {
    await refreshState({ force: true });
    if (notice) {
      updateFeedback = { phase: 'failed', message: notice };
      return;
    }
    const bVer = state?.core?.version || '?';
    const uVer = state?.core?.plugin_version || null;
    if (!uVer) {
      updateFeedback = {
        phase: 'succeeded',
        message: `后台运行版本为 ${bVer}（尚未安装核心界面插件，可点击「重新同步」补齐）。`,
      };
    } else if (uVer === bVer) {
      updateFeedback = {
        phase: 'succeeded',
        message: `前后台版本核验通过：当前界面与后台引擎均为 ${bVer}。`,
      };
    } else {
      updateFeedback = {
        phase: 'failed',
        message: `检测到版本不一致：界面插件为 ${uVer}，实际后台为 ${bVer}，可重新同步或重启 Antigravity。`,
      };
    }
  } finally {
    verifyingVersions = false;
    draw();
  }
}

async function runWorkbenchUpdate(itemId: string) {
  updatingWorkbench = true;
  notice = '';
  updateFeedback = {
    phase: 'updating',
    message: itemId === 'sync' ? '正在同步当前引擎的插件...' : '正在下载指定正式版并刷新插件...',
  };
  draw();
  try {
    const startData = await apiPost('/api/install', {
      kind: 'workbench',
      item_id: itemId,
      skip_runtime: false,
      hf_mirror: Boolean(state?.settings?.hf_mirror),
    });
    const jobId = typeof startData?.job_id === 'string' ? startData.job_id : '';
    if (!jobId) {
      updateFeedback = {
        phase: 'failed',
        status: 'failed',
        message: String(startData?.error || '未能启动工作台更新任务'),
      };
      return;
    }
    let finalState = 'running';
    let finalLog = '';
    const deadline = Date.now() + 600000;
    while (Date.now() < deadline) {
      await new Promise((resolve) => window.setTimeout(resolve, 1200));
      const poll = await apiGet(`/api/job?job_id=${encodeURIComponent(jobId)}`);
      finalState = String(poll?.state || 'running');
      finalLog = String(poll?.log || '');
      if (finalState !== 'running' && finalState !== 'cancelling' && finalState !== 'timing_out') {
        break;
      }
    }
    if (finalState === 'running' || finalState === 'cancelling' || finalState === 'timing_out') {
      updateFeedback = {
        phase: 'failed',
        status: 'failed',
        message: '更新任务等待超时，请稍后核验前后台版本确认状态。',
        ...(finalLog.trim() ? { detail: finalLog.trim() } : {}),
      };
    } else {
      updateFeedback = parseWorkbenchUpdateLog(finalLog, finalState);
    }
    await refreshState({ force: true });
    syncComponentUpdateWatch();
  } catch (err) {
    updateFeedback = {
      phase: 'failed',
      status: 'failed',
      message: `更新失败：${err instanceof Error ? err.message : String(err)}`,
    };
  } finally {
    updatingWorkbench = false;
    draw();
  }
}

function openExternal(url: string) {
  void apiPost('/api/open-url', { url })
    .then((data) => {
      if (data?.status === 'failed' || data?.status === 'rejected') {
        window.open(url, '_blank', 'noopener,noreferrer');
      }
    })
    .catch(() => {
      window.open(url, '_blank', 'noopener,noreferrer');
    });
}

async function openInEgo(url: string) {
  notice = '';
  draw();
  try {
    const data = await apiPost('/api/ego/open', { url });
    if (typeof data?.message === 'string' && data.message.trim()) {
      notice = data.message.trim();
      draw();
    }
    if (data?.status === 'failed' || data?.status === 'rejected') {
      openExternal(url);
    }
  } catch {
    openExternal(url);
  }
}

async function launchLogin(provider: LoginProvider, fallbackUrl: string) {
  notice = '';
  draw();
  try {
    const data = await apiPost('/api/auth/login', { provider });
    if (typeof data?.message === 'string' && data.message.trim()) {
      notice = data.message.trim();
      draw();
    }
    const method = typeof data?.method === 'string' ? data.method : '';
    const status = typeof data?.status === 'string' ? data.status : '';
    if ((method === 'oauth_browser' || method === 'mcp_oauth') && status === 'launched') {
      startAuthWatch(provider);
      return;
    }
    if (status === 'needs_install' || method === 'mcp_oauth' || method === 'oauth_browser') {
      return;
    }
    if (status === 'failed' || status === 'rejected') {
      openExternal(fallbackUrl);
    }
  } catch {
    if (provider === 'gflow') {
      openExternal(fallbackUrl);
    } else {
      notice = '拉起授权页失败，请确认后台 Sidecar 正常后重试。';
      draw();
    }
  }
}

const bridge: WorkbenchHostBridge = {
  channelLabel: 'sidecar-http',
  refreshState,
  refreshAccounts,
  saveSettings,
  startInstall,
  uninstallExtension,
  checkUpdate,
  verifyVersions,
  runWorkbenchUpdate,
  openExternal,
  openInEgo,
  launchLogin,
  startPersistentCloud,
  stopAllCloud,
  bootstrapCloud,
  cleanCachedModels,
  cancelJob,
  stopPoll,
};

draw();
syncActiveJobFromState(state);
syncComponentUpdateWatch();
window.addEventListener('pagehide', () => {
  stopPoll();
  stopAuthWatch();
  stopComponentUpdateWatch();
});
window.addEventListener('beforeunload', () => {
  stopPoll();
  stopAuthWatch();
  stopComponentUpdateWatch();
});
if (!boot.fromInline || (boot.state && '_stale' in (boot.state as unknown as Record<string, unknown>))) {
  void refreshState();
} else if (boot.state) {
  // Subtle background refresh only if local cached state is missing accounts metadata.
  if (!boot.state.accounts) {
    void refreshState();
  }
}
