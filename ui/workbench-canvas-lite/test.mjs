// Run after build.mjs with OPENEDIT_PYTHON and CANVAS_TEST_BROWSER set to local executables.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const python = process.env.OPENEDIT_PYTHON;
const browser = process.env.CANVAS_TEST_BROWSER;
assert.ok(python && browser, 'Set OPENEDIT_PYTHON and CANVAS_TEST_BROWSER');
const tmp = await mkdtemp(path.join(os.tmpdir(), 'openedit-canvas-ui-'));
const env = { ...process.env, OPENEDIT_ENGINE_DIR: tmp, ANTIGRAVITY_SIDECAR_UI_TOKEN: '', PYTHONDONTWRITEBYTECODE: '1' };
const sidecarFile = fileURLToPath(new URL('../../src/openedit_engine/runtime/plugins/editing-workbench/sidecars/canvas_ui/main.mjs', import.meta.url));
const cli = (...args) => JSON.parse(execFileSync(python, ['-I', '-B', '-m', 'openedit_engine', 'canvas', ...args], { env, encoding: 'utf8' }));

async function until(check, label) {
  const expiry = Date.now() + 12000;
  while (Date.now() < expiry) {
    const value = await check();
    if (value) return value;
    await delay(80);
  }
  throw new Error(`Timed out: ${label}`);
}

let server;
let chromium;
let socket;
try {
  const { project } = cli('create-project', '--id', 'ui-a', '--title', 'Canvas A');
  cli('create-project', '--id', 'ui-b', '--title', 'Canvas B');
  for (const [id, color, file] of [
    ['shot-a', 'red', 'one.mp4'], ['shot-a', 'blue', 'two.mp4'], ['shot-b', 'green', 'three.mp4'],
  ]) {
    const clip = path.join(project.dir, 'assets', file);
    await mkdir(path.dirname(clip), { recursive: true });
    execFileSync('ffmpeg', ['-v', 'error', '-f', 'lavfi', '-i', `color=${color}:size=160x90:rate=24:duration=2`, '-c:v', 'libx264', '-pix_fmt', 'yuv420p', clip]);
    cli('upsert', '--project', 'ui-a', '--id', id, '--kind', 'video', '--file', clip, '--duration', '2', '--cost=¥1.25', '--approved');
  }
  cli('update-node', '--project', 'ui-a', '--id', 'shot-a', '--active-take', '0');
  const fixture = path.join(project.dir, 'canvas.json');
  const doc = JSON.parse(await readFile(fixture, 'utf8'));
  doc.nodes.find((node) => node.id === 'shot-a').shot = { order: 1, source_in: 0.5, duration_sec: 0.5, episode: 'EP01', script: '测试剧本' };
  doc.nodes.find((node) => node.id === 'shot-b').shot = { order: 2 };
  doc.format = { fps: 24, width: 160, height: 90 };
  doc.edges = [{ id: 'link', source: 'shot-a', target: 'shot-b', label: '参考' }];
  await writeFile(fixture, JSON.stringify(doc));
  execFileSync(python, ['-I', '-B', '-c',
    'from pathlib import Path; import sys; from openedit_engine.runtime.scripts.generation_ledger import GenerationLedger; ledger = GenerationLedger(Path(sys.argv[1])); ledger.reserve("ui-job", {"id": "ui-job", "project_id": "ui-a", "node_id": "shot-a", "provider_id": "local-fixture", "project_budget": None, "cost": {"label": "CNY fixture quote", "currency":"CNY", "amount":3.75}}); ledger.update("ui-job", status="failed", error="fixture failure")',
    tmp,
  ], { env });
  cli('upsert', '--project', 'ui-b', '--id', 'shot-a', '--kind', 'prompt', '--prompt', 'B-only');

  const probe = createServer().listen(0, '127.0.0.1');
  await once(probe, 'listening');
  const port = String(probe.address().port);
  await new Promise((resolve) => probe.close(resolve));
  const base = `http://127.0.0.1:${port}`;
  server = spawn(process.execPath, [sidecarFile], { env: { ...env, SIDECAR_PORT: port, ANTIGRAVITY_SIDECAR_WEB_PORT: port, OPENEDIT_CANVAS_MEDIA_PORT: port }, stdio: 'inherit' });
  await until(() => fetch(base).then((res) => res.ok).catch(() => false), 'sidecar port');

  const profile = path.join(tmp, 'chromium');
  chromium = spawn(browser, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
    '--no-first-run', '--disable-background-networking', '--no-default-browser-check',
    '--autoplay-policy=no-user-gesture-required', '--window-size=1130,800', base,
  ], { windowsHide: true, stdio: 'ignore' });
  const debuggingPort = await until(async () => (await readFile(path.join(profile, 'DevToolsActivePort'), 'utf8').catch(() => '')).split(/\r?\n/)[0], 'DevTools');
  const [page] = (await (await fetch(`http://127.0.0.1:${debuggingPort}/json/list`)).json()).filter((target) => target.type === 'page');
  socket = new WebSocket(page.webSocketDebuggerUrl);
  await once(socket, 'open');
  const pending = new Map();
  let nextId = 0;
  socket.addEventListener('message', ({ data }) => {
    const reply = JSON.parse(data);
    pending.get(reply.id)?.(reply);
    pending.delete(reply.id);
  });
  async function evaluate(expression) {
    const id = ++nextId;
    const result = new Promise((resolve) => pending.set(id, resolve));
    socket.send(JSON.stringify({ id, method: 'Runtime.evaluate', params: { expression, awaitPromise: true, returnByValue: true } }));
    const response = await result;
    assert.ok(!response.error && !response.result.exceptionDetails, JSON.stringify(response));
    return response.result.result.value;
  }
  const expect = (expression, label = expression) => until(() => evaluate(expression), label);
  const click = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const choose = id => evaluate(`(() => {
    const picker = document.querySelector('.project-picker');
    picker.value = ${JSON.stringify(id)};
    picker.dispatchEvent(new Event('change'));
  })()`);
  await expect(`document.querySelectorAll('.project-picker option').length === 2 && document.querySelector('#canvas-viewport')`);
  assert.equal(await evaluate(`document.querySelectorAll('.view-btn,.sidebar,.audience,.approve-btn,.ver-pill,.production-tools').length`), 0);
  await choose('ui-a');
  await expect(`document.querySelectorAll('.card').length === 2 && document.querySelector('.edge-path') !== null`);
  await click('.progress-toggle');
  await expect(`document.querySelector('.job-list')?.textContent.includes('fixture failure') && document.querySelector('.job-list').textContent.includes('CNY fixture quote') && document.querySelector('.estimate').textContent.includes('3.75 CNY')`);
  await click('.drawer-head button');
  async function resize(width) {
    const id = ++nextId;
    const result = new Promise(resolve => pending.set(id, resolve));
    socket.send(JSON.stringify({ id, method: 'Emulation.setDeviceMetricsOverride', params: {
      width, height: 800, deviceScaleFactor: 1, mobile: false,
    } }));
    assert.ok(!(await result).error);
    await expect(`window.innerWidth === ${width} && [...document.querySelectorAll('.project-picker, .progress-toggle, .api-settings')].every(b => {
      const r = b.getBoundingClientRect(); return r.width > 0 && r.left >= 0 && r.right <= innerWidth;
    })`);
  }
  await resize(320);
  await click('.api-settings');
  await expect(`document.querySelector('[aria-label="API 渠道设置"]')`);
  await evaluate(`[...document.querySelectorAll('.drawer button')].find(b => b.textContent.includes('手动添加')).click()`);
  await evaluate(`(() => {
    for (const [placeholder, value] of [['例如 myapi','fixture'],['显示名称','本地测试'],['https://api.example.com','https://example.invalid']]) {
      const field = document.querySelector('[placeholder="' + placeholder + '"]');
      field.value = value;
      field.dispatchEvent(new Event('input'));
    }
    document.querySelector('.drawer input[type=password]').value = '';
    [...document.querySelectorAll('.drawer button')].find(b => b.textContent === '确认添加').click();
  })()`);
  await expect(`document.querySelector('.drawer [aria-label="渠道名称"]')?.value === '本地测试' && document.querySelector('.drawer [aria-label="API Key"]')?.type === 'password'`);
  await click('.model-settings summary');
  await evaluate(`(() => {
    const form = document.querySelector('.model-settings form');
    form.querySelector('[aria-label="模型 ID"]').value = 'demo-video';
    form.querySelector('[aria-label="单价"]').value = '1.25';
    form.querySelector('select').value = 'per_second';
    form.requestSubmit();
  })()`);
  await expect(`document.querySelector('.model-list')?.textContent.includes('1.25 CNY/秒')`);
  const quote = JSON.parse(execFileSync(python, ['-I','-B','-m','openedit_engine','media-api','estimate',
    '--provider','fixture','--model','demo-video','--duration','6'], { env, encoding:'utf8' }));
  assert.equal(quote.cost_estimate.amount, 7.5);
  await click('.drawer-head button');
  await resize(480);
  await resize(1130);
  await choose('ui-b');
  await expect(`document.querySelector('.prompt-body')?.textContent === 'B-only'`);
  await click('.progress-toggle');
  await expect(`document.querySelector('.progress-body')?.textContent.includes('还没有生成任务') && !document.querySelector('.progress-body').textContent.includes('fixture failure')`);
  await click('.drawer-head button');
  const saved = JSON.parse(await readFile(fixture, 'utf8'));
  assert.deepEqual(saved, doc, 'viewing the canvas must not mutate the project');
  await evaluate(`window.originalFetch = fetch; window.fetch = (url, options) => url.startsWith('/api/canvas?') || url === '/api/projects'
    ? Promise.resolve(Response.json({ error: '模拟读取失败' }, { status: 500 })) : originalFetch(url, options)`);
  await expect(`document.querySelectorAll('.load-error').length === 2 && document.querySelector('.prompt-body')?.textContent === 'B-only'`);
  console.log('Canvas Chromium: graph, project isolation, job status and price, custom model, agent quote, no project writes, 320/480/1130px');
} finally {
  socket?.close();
  for (const process of [chromium, server]) {
    if (process && process.exitCode === null) {
      process.kill();
      await once(process, 'exit');
    }
  }
  await rm(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
}
