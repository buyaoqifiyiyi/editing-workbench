import { execFile, spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { SidecarApp } from 'sidecar_sdk';

const execFileAsync = promisify(execFile);
const __dirname = dirname(fileURLToPath(import.meta.url));
const PYTHON_EXE = process.env.OPENEDIT_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const SAFE_ID_RE = /^[a-z0-9][a-z0-9_-]{0,48}$/;
const MAX_LOG_CHARS = 32768;
const MAX_JOBS = 32;

const jobs = new Map();

function appendLog(job, chunk) {
  const next = job.log + chunk;
  job.log = next.length > MAX_LOG_CHARS ? next.slice(next.length - MAX_LOG_CHARS) : next;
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

async function runExtensionsCli(args, timeoutMs = 30000) {
  const { stdout, stderr } = await execFileAsync(
    PYTHON_EXE,
    ['-I', '-m', 'openedit_engine', 'extensions', ...args],
    {
      timeout: timeoutMs,
      maxBuffer: 8 * 1024 * 1024,
      windowsHide: true,
      env: process.env,
    },
  );
  const text = (stdout || '').trim();
  try {
    return JSON.parse(text);
  } catch {
    return { status: 'failed', error: (stderr || text || 'Invalid JSON output').slice(0, 600) };
  }
}

const app = new SidecarApp();

app.page('/', () => readFileSync(join(__dirname, 'index.html'), 'utf-8'));

app.api('/api/state', async () => {
  try {
    return await runExtensionsCli(['list'], 30000);
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'GET');

app.api('/api/install', async (data) => {
  const kind = ['workbench', 'tier', 'extension', 'component'].includes(data?.kind) ? data.kind : '';
  const itemId = typeof data?.item_id === 'string' ? data.item_id.trim() : '';
  if (!kind || !SAFE_ID_RE.test(itemId)) {
    return { status: 'rejected', error: 'Invalid kind or item_id' };
  }
  const args = ['-I', '-m', 'openedit_engine', 'extensions', 'install', '--kind', kind, '--id', itemId];
  if (data?.skip_runtime === true || data?.skip_runtime === 'true') args.push('--skip-runtime');
  if (data?.hf_mirror === true || data?.hf_mirror === 'true') args.push('--hf-mirror');

  pruneJobs();
  const jobId = randomUUID().slice(0, 12);
  const job = {
    job_id: jobId,
    state: 'running',
    returncode: null,
    log: `启动安装任务: ${kind} / ${itemId}\n`,
  };
  jobs.set(jobId, job);

  const child = spawn(PYTHON_EXE, args, {
    stdio: ['ignore', 'pipe', 'pipe'],
    windowsHide: true,
    env: process.env,
  });
  child.stdout?.on('data', (buf) => appendLog(job, buf.toString('utf8')));
  child.stderr?.on('data', (buf) => appendLog(job, buf.toString('utf8')));
  child.on('error', (err) => {
    job.state = 'failed';
    job.returncode = -1;
    appendLog(job, `\n启动失败: ${err.message}\n`);
  });
  child.on('close', (code) => {
    job.returncode = typeof code === 'number' ? code : 1;
    job.state = code === 0 ? 'succeeded' : 'failed';
  });

  return { job_id: jobId, state: 'running' };
}, 'POST');

app.api('/api/job', (data) => {
  const jobId = typeof data?.job_id === 'string' ? data.job_id : '';
  const job = jobs.get(jobId);
  if (!job) return { job_id: jobId, state: 'unknown', log: '任务不存在或已清理' };
  return { job_id: job.job_id, state: job.state, returncode: job.returncode, log: job.log };
}, 'GET');

app.api('/api/uninstall', async (data) => {
  const itemId = typeof data?.item_id === 'string' ? data.item_id.trim() : '';
  if (!SAFE_ID_RE.test(itemId)) {
    return { status: 'failed', error: 'Invalid item_id' };
  }
  try {
    return await runExtensionsCli(['uninstall', '--id', itemId], 30000);
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.api('/api/settings', async (data) => {
  const proxy = typeof data?.proxy === 'string' ? data.proxy.trim() : '';
  const hfMirror = data?.hf_mirror === true || data?.hf_mirror === 'true' ? 'true' : 'false';
  try {
    return await runExtensionsCli(['save-settings', '--proxy', proxy, '--hf-mirror', hfMirror], 15000);
  } catch (err) {
    return { status: 'failed', error: err instanceof Error ? err.message : String(err) };
  }
}, 'POST');

app.run();
