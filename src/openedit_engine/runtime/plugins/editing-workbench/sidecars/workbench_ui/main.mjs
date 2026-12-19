import { execFile, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { readFileSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { SidecarApp } from 'sidecar_sdk';

const execFileAsync = promisify(execFile);
const __dirname = dirname(fileURLToPath(import.meta.url));
const PYTHON_EXE = process.env.OPENEDIT_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const SAFE_ID_RE = /^[a-z0-9][a-z0-9_-]{0,48}$/;
const MAX_LOG_CHARS = 32768;
const MAX_STREAM_CHARS = 16384;
const MAX_JOBS = 32;
const STATE_TTL_MS = 20000;
const INDEX_PATH = join(__dirname, 'index.html');
const HYDRATION_MARKER = '<!--__INITIAL_STATE__-->';

const jobs = new Map();

let htmlCache = null;
let htmlMtimeMs = -1;
let cachedState = null;
let cachedAt = 0;
let inFlightRefresh = null;

function appendLog(job, chunk) {
  const next = job.log + chunk;
  job.log = next.length > MAX_LOG_CHARS ? next.slice(next.length - MAX_LOG_CHARS) : next;
}

function appendStream(job, streamKey, chunk) {
  const nextStream = (job[streamKey] || '') + chunk;
  job[streamKey] = nextStream.length > MAX_STREAM_CHARS ? nextStream.slice(nextStream.length - MAX_STREAM_CHARS) : nextStream;
  appendLog(job, chunk);
}

function serializeJob(job) {
  if (!job) return null;
  return {
    job_id: job.job_id,
    kind: job.kind || null,
    item_id: job.item_id || null,
    label: job.label || null,
    state: job.state,
    returncode: job.returncode ?? null,
    started_at: job.started_at ?? null,
    log: job.log || '',
    stdout_tail: job.stdout_tail || '',
    stderr_tail: job.stderr_tail || '',
  };
}

function findActiveJob(kinds = null) {
  const list = [...jobs.values()];
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const job = list[i];
    if (job && (job.state === 'running' || job.state === 'cancelling' || job.state === 'timing_out')) {
      if (!kinds || kinds.includes(job.kind)) return job;
    }
  }
  return null;
}

function currentActiveJobSnapshot() {
  return serializeJob(findActiveJob(['workbench', 'tier', 'extension', 'component', 'cloud']));
}

function pruneJobs() {
  if (jobs.size <= MAX_JOBS) return;
  for (const [id, job] of jobs.entries()) {
    if (job.state !== 'running') {
      jobs.delete(id);
      if (jobs.size <= MAX_JOBS) break;
    }
  }
}

function loadIndexTemplate() {
  try {
    const mtime = statSync(INDEX_PATH).mtimeMs;
    if (htmlCache !== null && mtime === htmlMtimeMs) {
      return htmlCache;
    }
    htmlCache = readFileSync(INDEX_PATH, 'utf-8');
    htmlMtimeMs = mtime;
    return htmlCache;
  } catch {
    return readFileSync(INDEX_PATH, 'utf-8');
  }
}

function buildHydratedHtml() {
  const tpl = loadIndexTemplate();
  if (!cachedState || !tpl.includes(HYDRATION_MARKER)) {
    return tpl.replace(HYDRATION_MARKER, '');
  }
  const hydrated = { ...cachedState, active_job: currentActiveJobSnapshot() };
  const safeJson = JSON.stringify(hydrated).replace(/</g, '\\u003c');
  return tpl.replace(HYDRATION_MARKER, `<script>window.__INITIAL_STATE__=${safeJson};</script>`);
}

function isCacheFresh() {
  return Boolean(cachedState && cachedState.core && (Date.now() - cachedAt) < STATE_TTL_MS);
}

function invalidateCache() {
  cachedAt = 0;
}

async function runExtensionsCli(args, timeoutMs = 30000) {
  let stdout = '';
  let stderr = '';
  try {
    ({ stdout, stderr } = await execFileAsync(
      PYTHON_EXE,
      ['-I', '-m', 'openedit_engine', 'extensions', ...args],
      {
        timeout: timeoutMs,
        maxBuffer: 8 * 1024 * 1024,
        windowsHide: true,
        env: process.env,
      },
    ));
  } catch (err) {
    stdout = err?.stdout ? String(err.stdout) : '';
    stderr = err?.stderr ? String(err.stderr) : (err instanceof Error ? err.message : String(err));
  }
  const text = (stdout || '').trim();
  try {
    if (text) return JSON.parse(text);
  } catch {
    // fall through to structured error
  }
  return { status: 'failed', error: (stderr || text || 'Invalid JSON output').slice(0, 600) };
}

async function refreshStateCache({ liveCloud = false } = {}) {
  if (!liveCloud && inFlightRefresh) {
    return await inFlightRefresh;
  }
  const args = ['list'];
  if (liveCloud) {
    args.push('--live-cloud');
  }
  const run = runExtensionsCli(args, 35000).then((data) => {
    if (data && data.core) {
      cachedState = data;
      cachedAt = Date.now();
    }
    return data;
  });
  if (!liveCloud) {
    inFlightRefresh = run.finally(() => {
      if (inFlightRefresh === run) {
        inFlightRefresh = null;
      }
    });
    return await inFlightRefresh;
  }
  return await run;
}

function mergeAccountsIntoCache(target, res) {
  if (!cachedState || !res || !res.accounts) return;
  cachedState.accounts = res.accounts;
  if (res.cloud) {
    cachedState.cloud = res.cloud;
    const colabExt = Array.isArray(cachedState.extensions)
      ? cachedState.extensions.find((item) => item && item.id === 'colab')
      : null;
    if (colabExt) {
      colabExt.cloud_ready = Boolean(res.cloud.ready);
      if (res.cloud.summary_line) colabExt.runtime_detail = res.cloud.summary_line;
      colabExt.cloud_status = {
        layer1_checks: res.cloud?.layer1?.checks,
        manifest_present: res.cloud?.layer2?.present,
        live: res.cloud.live,
        warnings: res.cloud.warnings,
        persistent_session: res.cloud.persistent_session,
        active_assignments: res.cloud?.live?.active_assignments,
      };
    }
  }
  if (res.accounts.flow && Array.isArray(cachedState.extensions)) {
    const flowExt = cachedState.extensions.find((item) => item && item.id === 'gflow');
    if (flowExt) {
      const fl = res.accounts.flow;
      const egoInstalled = Boolean(fl.ego_installed);
      const cliInstalled = Boolean(fl.cli_installed);
      flowExt.ego_installed = egoInstalled;
      flowExt.gflow_cli_installed = cliInstalled;
      flowExt.runtime_ready = egoInstalled || cliInstalled;
      const verSuffix = fl.ego_version ? ` ${fl.ego_version}` : '';
      if (egoInstalled && cliInstalled) {
        flowExt.runtime_detail = `ego lite${verSuffix} 网页版就绪 · 已配 gflow CLI 查积分`;
      } else if (egoInstalled) {
        flowExt.runtime_detail = `ego lite${verSuffix} 网页版就绪（可选装 gflow CLI 查积分）`;
      } else if (cliInstalled) {
        flowExt.runtime_detail = '已装 gflow CLI 查积分（建议下载 ego lite 跑网页版）';
      }
    }
  }
  if (res.accounts.libtv && Array.isArray(cachedState.extensions)) {
    const ltvExt = cachedState.extensions.find((item) => item && item.id === 'libtv');
    if (ltvExt) {
      const ltv = res.accounts.libtv;
      const authed = Boolean(ltv.authenticated && !ltv.expired);
      const configured = Boolean(ltv.configured);
      ltvExt.configured = configured;
      ltvExt.authenticated = authed;
      ltvExt.runtime_ready = configured && authed;
      if (ltv.nickname || ltv.member_name) {
        ltvExt.runtime_detail = [ltv.nickname, ltv.member_name].filter(Boolean).join(' · ');
      }
    }
  }
  if (target === 'colab' || target === 'flow' || target === 'libtv' || target === 'all') {
    cachedAt = Date.now();
  }
}

function patchSettingsIntoCache(data, savedSettings) {
  if (!cachedState) return;
  if (savedSettings && typeof savedSettings === 'object' && !savedSettings.error) {
    cachedState.settings = { ...(cachedState.settings || {}), ...savedSettings };
    if (cachedState.accounts?.colab && savedSettings.compute_mode) {
      cachedState.accounts.colab.compute_mode = savedSettings.compute_mode;
    }
    if (cachedState.accounts?.colab && savedSettings.cloud_profile) {
      cachedState.accounts.colab.profile = savedSettings.cloud_profile;
    }
    if (cachedState.ego_web) {
      if ('ego_ai_site' in savedSettings) {
        cachedState.ego_web.preferred_url = savedSettings.ego_ai_site || '';
      }
      if (Array.isArray(savedSettings.ego_custom_sites)) {
        cachedState.ego_web.custom_sites = savedSettings.ego_custom_sites;
      }
    }
  } else if (data && typeof data === 'object') {
    cachedState.settings = { ...(cachedState.settings || {}), ...data };
  }
  cachedAt = 0;
}

const app = new SidecarApp();

app.page('/', () => {
  if (!isCacheFresh()) {
    void refreshStateCache().catch(() => {});
  }
  return buildHydratedHtml();
});

app.api('/api/state', async (data) => {
  const liveCloud = data?.live_cloud === true || data?.live_cloud === 'true' || data?.live_cloud === '1';
  const force = data?.force === true || data?.force === 'true' || data?.force === '1';
  const activeJob = currentActiveJobSnapshot();
  try {
    if (!liveCloud && !force && cachedState && cachedState.core) {
      const stale = !isCacheFresh();
      if (stale) {
        void refreshStateCache().catch(() => {});
      }
      return { ...cachedState, active_job: activeJob, _cached: true, _stale: stale };
    }
    const fresh = await refreshStateCache({ liveCloud });
    if (fresh && typeof fresh === 'object') {
      return { ...fresh, active_job: currentActiveJobSnapshot() };
    }
    return fresh;
  } catch (err) {
    if (cachedState && cachedState.core && !liveCloud) {
      return { ...cachedState, active_job: activeJob, _cached: true, _stale: true };
    }
    return { status: 'failed', error: err instanceof Error ? err.message : String(err), active_job: activeJob };
  }
}, 'GET');

app.api('/api/accounts/refresh', async (data) => {
  const target = typeof data?.target === 'string' ? data.target.trim().toLowerCase() : 'all';
  if (!['colab', 'flow', 'libtv', 'all'].includes(target)) {
    return { status: 'failed', error: 'Invalid refresh target' };
  }
  const timeoutMs = target === 'colab' ? 35000 : (target === 'libtv' ? 20000 : 75000);
  try {
    const res = await runExtensionsCli(['accounts', '--refresh', target], timeoutMs);
    if (res && res.accounts) {
      mergeAccountsIntoCache(target, res);
    }
    return res;
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/open-url', (data) => {
  const raw = typeof data?.url === 'string' ? data.url.trim() : '';
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    return { status: 'rejected', error: 'Invalid URL' };
  }
  if (parsed.protocol !== 'https:') {
    return { status: 'rejected', error: 'Only https:// URLs are allowed' };
  }
  const child = spawn(
    PYTHON_EXE,
    ['-I', '-c', 'import sys, webbrowser; webbrowser.open(sys.argv[1], new=2)', parsed.href],
    {
      detached: true,
      stdio: 'ignore',
      windowsHide: true,
      env: process.env,
    },
  );
  child.unref();
  return { status: 'launched', url: parsed.href };
}, 'POST');

app.api('/api/ego/open', async (data) => {
  const raw = typeof data?.url === 'string' ? data.url.trim() : '';
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    return { status: 'rejected', error: 'Invalid URL' };
  }
  if (parsed.protocol !== 'https:') {
    return { status: 'rejected', error: 'Only https:// URLs are allowed' };
  }
  try {
    return await runExtensionsCli(['open-ego', '--url', parsed.href], 15000);
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/auth/login', async (data) => {
  const provider = typeof data?.provider === 'string' ? data.provider.trim().toLowerCase() : '';
  if (!['colab', 'gflow', 'gflow-cli', 'libtv'].includes(provider)) {
    return { status: 'rejected', error: 'Invalid login provider' };
  }
  try {
    return await runExtensionsCli(['login', '--provider', provider], 20000);
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/install', async (data) => {
  const kind = ['workbench', 'tier', 'extension', 'component'].includes(data?.kind) ? data.kind : '';
  const itemId = typeof data?.item_id === 'string' ? data.item_id.trim() : '';
  if (!kind || !SAFE_ID_RE.test(itemId)) {
    return { status: 'rejected', error: 'Invalid kind or item_id' };
  }
  const existing = findActiveJob(['workbench', 'tier', 'extension', 'component']);
  if (existing) {
    return { ...serializeJob(existing), attached: true };
  }
  const label = (typeof data?.label === 'string' && data.label.trim()) ? data.label.trim() : itemId;
  const args = ['-I', '-m', 'openedit_engine', 'extensions', 'install', '--kind', kind, '--id', itemId];
  if (data?.skip_runtime === true || data?.skip_runtime === 'true') args.push('--skip-runtime');
  if (data?.hf_mirror === true || data?.hf_mirror === 'true') args.push('--hf-mirror');

  pruneJobs();
  const jobId = randomUUID().slice(0, 12);
  const job = {
    job_id: jobId,
    kind,
    item_id: itemId,
    label,
    state: 'running',
    returncode: null,
    started_at: Date.now(),
    log: '',
    stdout_tail: '',
    stderr_tail: '',
    child: null,
  };
  jobs.set(jobId, job);

  const child = spawn(PYTHON_EXE, args, {
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
    env: process.env,
  });
  job.child = child;
  child.stdout?.on('data', (buf) => appendStream(job, 'stdout_tail', buf.toString('utf8')));
  child.stderr?.on('data', (buf) => appendStream(job, 'stderr_tail', buf.toString('utf8')));
  child.on('error', (err) => {
    job.child = null;
    job.state = 'failed';
    job.returncode = -1;
    appendStream(job, 'stderr_tail', `\n启动失败: ${err.message}\n`);
  });
  child.on('close', (code) => {
    job.child = null;
    job.returncode = typeof code === 'number' ? code : 1;
    if (job.state === 'cancelling') {
      job.state = 'cancelled';
    } else {
      job.state = code === 0 ? 'succeeded' : 'failed';
    }
    invalidateCache();
    void refreshStateCache().catch(() => {});
  });

  return serializeJob(job);
}, 'POST');

app.api('/api/job', (data) => {
  const jobId = typeof data?.job_id === 'string' ? data.job_id : '';
  const job = jobs.get(jobId);
  if (!job) return { job_id: jobId, state: 'unknown', log: '任务不存在或已清理' };
  return serializeJob(job);
}, 'GET');

app.api('/api/job/cancel', (data) => {
  const jobId = typeof data?.job_id === 'string' ? data.job_id.trim() : '';
  const job = jobs.get(jobId);
  if (!job) return { job_id: jobId, state: 'unknown', error: '任务不存在或已结束' };
  if ((job.state === 'running' || job.state === 'timing_out') && job.child && !job.child.killed) {
    job.state = 'cancelling';
    appendStream(job, 'stderr_tail', '\n[OpenEdit] 已收到取消指令，正在停止后台任务...\n');
    const pid = job.child.pid;
    if (process.platform === 'win32' && pid) {
      execFile('taskkill', ['/PID', String(pid), '/T', '/F'], { windowsHide: true }, () => {
        try {
          if (job.child && !job.child.killed) job.child.kill();
        } catch {
          // ignore if already exited
        }
      });
    } else {
      try {
        job.child.kill('SIGTERM');
      } catch {
        // ignore if already exited
      }
    }
  }
  return serializeJob(job);
}, 'POST');

app.api('/api/uninstall', async (data) => {
  const itemId = typeof data?.item_id === 'string' ? data.item_id.trim() : '';
  if (!SAFE_ID_RE.test(itemId)) {
    return { status: 'failed', error: 'Invalid item_id' };
  }
  try {
    const res = await runExtensionsCli(['uninstall', '--id', itemId], 30000);
    invalidateCache();
    void refreshStateCache().catch(() => {});
    return res;
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/settings', async (data) => {
  const args = ['save-settings'];
  if (typeof data?.proxy === 'string') args.push('--proxy', data.proxy.trim());
  if (data?.hf_mirror !== undefined) {
    args.push('--hf-mirror', data.hf_mirror === true || data.hf_mirror === 'true' ? 'true' : 'false');
  }
  if (typeof data?.compute_mode === 'string' && ['local', 'cloud_thin', 'hybrid'].includes(data.compute_mode)) {
    args.push('--compute-mode', data.compute_mode);
  }
  if (typeof data?.cloud_profile === 'string' && ['t4-16g', 'l4-24g', 'a100-80g'].includes(data.cloud_profile)) {
    args.push('--cloud-profile', data.cloud_profile);
  }
  if (typeof data?.cloud_drive_dir === 'string') {
    args.push('--cloud-drive-dir', data.cloud_drive_dir.trim());
  }
  if (data?.commercial_only !== undefined) {
    args.push('--commercial-only', data.commercial_only === true || data.commercial_only === 'true' ? 'true' : 'false');
  }
  if (typeof data?.models_cache === 'string' && ['auto', 'hf_only', 'drive_only', 'refresh'].includes(data.models_cache)) {
    args.push('--models-cache', data.models_cache);
  }
  if (typeof data?.ego_ai_site === 'string') {
    args.push('--ego-ai-site', data.ego_ai_site.trim());
  }
  if (Array.isArray(data?.ego_custom_sites)) {
    args.push('--ego-custom-sites', data.ego_custom_sites.map((item) => String(item || '').trim()).filter(Boolean).join(','));
  } else if (typeof data?.ego_custom_sites === 'string') {
    args.push('--ego-custom-sites', data.ego_custom_sites.trim());
  }
  try {
    const saved = await runExtensionsCli(args, 15000);
    if (saved && saved.status === 'failed') {
      return saved;
    }
    patchSettingsIntoCache(data, saved);
    void refreshStateCache().catch(() => {});
    return { settings: saved, state: cachedState };
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/release/check', async () => {
  try {
    const res = await runExtensionsCli(['check-release'], 25000);
    if (cachedState?.core && res && typeof res === 'object' && res.status) {
      cachedState.core.release = res;
      if (res.plugin_version !== undefined) {
        cachedState.core.plugin_version = res.plugin_version;
      }
    }
    return res;
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/cloud/start', async () => {
  try {
    const { stdout } = await execFileAsync(
      PYTHON_EXE,
      ['-I', '-m', 'openedit_engine', 'cloud', 'start'],
      {
        timeout: 180000,
        maxBuffer: 4 * 1024 * 1024,
        windowsHide: true,
        env: process.env,
      },
    );
    invalidateCache();
    void refreshStateCache().catch(() => {});
    const text = (stdout || '').trim();
    return JSON.parse(text || '{}');
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/cloud/stop', async () => {
  try {
    const { stdout } = await execFileAsync(
      PYTHON_EXE,
      ['-I', '-m', 'openedit_engine', 'cloud', 'stop'],
      {
        timeout: 60000,
        maxBuffer: 4 * 1024 * 1024,
        windowsHide: true,
        env: process.env,
      },
    );
    invalidateCache();
    void refreshStateCache().catch(() => {});
    const text = (stdout || '').trim();
    return JSON.parse(text || '{}');
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/cloud/bootstrap', () => {
  const existing = findActiveJob(['cloud']);
  if (existing) {
    return { ...serializeJob(existing), attached: true };
  }
  pruneJobs();
  const jobId = randomUUID().slice(0, 12);
  const job = {
    job_id: jobId,
    kind: 'cloud',
    item_id: 'bootstrap',
    label: '云端一键初始化',
    state: 'running',
    returncode: null,
    started_at: Date.now(),
    log: '',
    stdout_tail: '',
    stderr_tail: '',
    child: null,
  };
  jobs.set(jobId, job);
  const child = spawn(PYTHON_EXE, ['-I', '-m', 'openedit_engine', 'cloud', 'bootstrap', '--live'], {
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
    env: process.env,
  });
  job.child = child;
  child.stdout?.on('data', (buf) => appendStream(job, 'stdout_tail', buf.toString('utf8')));
  child.stderr?.on('data', (buf) => appendStream(job, 'stderr_tail', buf.toString('utf8')));
  child.on('error', (err) => {
    job.child = null;
    job.state = 'failed';
    job.returncode = -1;
    appendStream(job, 'stderr_tail', `\n启动失败: ${err.message}\n`);
  });
  child.on('close', (code) => {
    job.child = null;
    job.returncode = typeof code === 'number' ? code : 1;
    if (job.state === 'cancelling') {
      job.state = 'cancelled';
    } else {
      job.state = code === 0 ? 'succeeded' : 'failed';
    }
    invalidateCache();
    void refreshStateCache().catch(() => {});
  });
  return serializeJob(job);
}, 'POST');

app.api('/api/cloud/cache-clean', async (data) => {
  const args = ['-I', '-m', 'openedit_engine', 'cloud', 'cache-clean'];
  if (data?.all === true) {
    args.push('--all');
  } else {
    const key = typeof data?.key === 'string' ? data.key.trim() : '';
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(key)) {
      return { status: 'failed', error: 'Invalid cached model key' };
    }
    args.push('--keys', key);
  }
  try {
    const { stdout } = await execFileAsync(PYTHON_EXE, args, {
      timeout: 120000,
      maxBuffer: 4 * 1024 * 1024,
      windowsHide: true,
      env: process.env,
    });
    invalidateCache();
    void refreshStateCache().catch(() => {});
    const text = (stdout || '').trim();
    return JSON.parse(text || '{}');
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/cloud/stop-all', async () => {
  try {
    const { stdout } = await execFileAsync(
      PYTHON_EXE,
      ['-I', '-m', 'openedit_engine', 'cloud', 'stop-all'],
      {
        timeout: 45000,
        maxBuffer: 4 * 1024 * 1024,
        windowsHide: true,
        env: process.env,
      },
    );
    invalidateCache();
    void refreshStateCache().catch(() => {});
    const text = (stdout || '').trim();
    return JSON.parse(text || '{}');
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

// Warm up state cache immediately on sidecar launch so the very first panel open is instant.
void refreshStateCache().catch(() => {});

app.run();
