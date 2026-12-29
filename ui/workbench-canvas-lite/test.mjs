// Run after build.mjs with OPENEDIT_PYTHON and CANVAS_TEST_BROWSER set to local executables.
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { once } from 'node:events';
import { copyFile, mkdir, mkdtemp, readFile, rm, stat, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';

const python = process.env.OPENEDIT_PYTHON;
const browser = process.env.CANVAS_TEST_BROWSER;
const customVideo = (process.env.CANVAS_TEST_VIDEO || '').trim();
assert.ok(python && browser, 'Set OPENEDIT_PYTHON and CANVAS_TEST_BROWSER');
const tmp = await mkdtemp(path.join(os.tmpdir(), 'openedit-canvas-ui-'));
const env = { ...process.env, OPENEDIT_ENGINE_DIR: tmp, ANTIGRAVITY_SIDECAR_UI_TOKEN: '', PYTHONDONTWRITEBYTECODE: '1' };
const sidecarFile = fileURLToPath(new URL('../../src/openedit_engine/runtime/plugins/editing-workbench/sidecars/canvas_ui/main.mjs', import.meta.url));
const cli = (...args) => JSON.parse(execFileSync(python, ['-I', '-B', '-m', 'openedit_engine', 'canvas', ...args], { env, encoding: 'utf8' }));

async function until(check, label, timeoutMs = 15000, onTimeoutDiag = null) {
  const expiry = Date.now() + timeoutMs;
  while (Date.now() < expiry) {
    const value = await check();
    if (value) return value;
    await delay(100);
  }
  let extra = '';
  if (onTimeoutDiag) {
    try {
      extra = ` | diag=${JSON.stringify(await onTimeoutDiag())}`;
    } catch (err) {
      extra = ` | diagErr=${err instanceof Error ? err.message : String(err)}`;
    }
  }
  throw new Error(`Timed out: ${label}${extra}`);
}

function probeDurationSec(filePath) {
  const raw = execFileSync(
    'ffprobe',
    ['-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', filePath],
    { encoding: 'utf8' },
  ).trim();
  const sec = Number.parseFloat(raw);
  assert.ok(Number.isFinite(sec) && sec > 4, `Expected probe duration > 4s, got ${raw}`);
  return sec;
}

let server;
let chromium;
let socket;
try {
  const { project } = cli('create-project', '--id', 'ui-a', '--title', 'Canvas A');
  cli('create-project', '--id', 'ui-b', '--title', 'Canvas B');

  const assetsDir = path.join(project.dir, 'assets');
  await mkdir(assetsDir, { recursive: true });

  // Primary clip (shot-a take 0): either CANVAS_TEST_VIDEO copy or >=2 MiB 9:16 portrait motion clip with AAC audio
  const clipOne = path.join(assetsDir, 'one.mp4');
  let oneDuration = 10;
  if (customVideo) {
    await copyFile(customVideo, clipOne);
    oneDuration = probeDurationSec(clipOne);
  } else {
    execFileSync('ffmpeg', [
      '-v', 'error', '-y',
      '-f', 'lavfi', '-i', 'testsrc2=size=540x960:rate=24:duration=10',
      '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:duration=10',
      '-c:v', 'libx264', '-preset', 'ultrafast', '-b:v', '2600k', '-maxrate', '3200k', '-bufsize', '2000k',
      '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart',
      clipOne,
    ]);
    oneDuration = probeDurationSec(clipOne);
  }
  const oneSize = (await stat(clipOne)).size;
  assert.ok(oneSize > 2 * 1024 * 1024, `Expected one.mp4 > 2 MiB, got ${oneSize} bytes`);
  cli('upsert', '--project', 'ui-a', '--id', 'shot-a', '--kind', 'video', '--file', clipOne, '--duration', oneDuration.toFixed(2), '--cost=¥1.25', '--approved');

  // Secondary take and peer video
  const clipTwo = path.join(assetsDir, 'two.mp4');
  execFileSync('ffmpeg', [
    '-v', 'error', '-y',
    '-f', 'lavfi', '-i', 'color=blue:size=90x160:rate=24:duration=2',
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
    clipTwo,
  ]);
  cli('upsert', '--project', 'ui-a', '--id', 'shot-a', '--kind', 'video', '--file', clipTwo, '--duration', '2', '--cost=¥1.25', '--approved');

  const clipThree = path.join(assetsDir, 'three.mp4');
  execFileSync('ffmpeg', [
    '-v', 'error', '-y',
    '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=24:duration=3',
    '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
    clipThree,
  ]);
  cli('upsert', '--project', 'ui-a', '--id', 'shot-b', '--kind', 'video', '--file', clipThree, '--duration', '3', '--cost=¥1.25', '--approved');

  const still = path.join(assetsDir, 'ref.png');
  execFileSync('ffmpeg', ['-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=orange:size=120x160', '-frames:v', '1', still]);
  cli('upsert', '--project', 'ui-a', '--id', 'ref-img', '--kind', 'image', '--file', still, '--title', '参考图');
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
  const eventHandlers = new Map();
  let nextId = 0;
  socket.addEventListener('message', ({ data }) => {
    const msg = JSON.parse(data);
    if (msg.id) {
      pending.get(msg.id)?.(msg);
      pending.delete(msg.id);
      return;
    }
    if (msg.method && eventHandlers.has(msg.method)) {
      for (const fn of eventHandlers.get(msg.method)) {
        void fn(msg.params);
      }
    }
  });

  function onCdpEvent(method, fn) {
    if (!eventHandlers.has(method)) eventHandlers.set(method, []);
    eventHandlers.get(method).push(fn);
  }

  async function sendCdp(method, params = {}) {
    const id = ++nextId;
    const result = new Promise((resolve) => pending.set(id, resolve));
    socket.send(JSON.stringify({ id, method, params }));
    const reply = await result;
    assert.ok(!reply.error, `CDP ${method} failed: ${JSON.stringify(reply.error)}`);
    return reply.result;
  }

  async function evaluate(expression) {
    const reply = await sendCdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    assert.ok(!reply.exceptionDetails, JSON.stringify(reply));
    return reply.result.value;
  }

  const expect = (expression, label = expression, timeoutMs = 15000, onTimeoutDiag = null) =>
    until(() => evaluate(expression), label, timeoutMs, onTimeoutDiag);
  const click = (selector) => evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const choose = (id) => evaluate(`(() => {
    const picker = document.querySelector('.project-picker');
    picker.value = ${JSON.stringify(id)};
    picker.dispatchEvent(new Event('change'));
  })()`);

  async function pressEscape() {
    await sendCdp('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
    await sendCdp('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
  }

  async function installVideoHelpers() {
    await evaluate(`(() => {
      window.__trackVideo = (v) => {
        if (!v || v.__tracked) return;
        v.__tracked = true;
        v.__rvfcCount = 0;
        const onFrame = () => {
          v.__rvfcCount = (v.__rvfcCount || 0) + 1;
          if (v.isConnected && typeof v.requestVideoFrameCallback === 'function') {
            v.requestVideoFrameCallback(onFrame);
          }
        };
        if (typeof v.requestVideoFrameCallback === 'function') {
          v.requestVideoFrameCallback(onFrame);
        }
      };
      window.__videoDiag = (selector) => {
        const v = document.querySelector(selector);
        if (!v) return { missing: selector };
        const rawSrc = v.currentSrc || v.getAttribute('src') || '';
        const srcKind = rawSrc.startsWith('blob:') ? 'blob' : rawSrc.includes('/api/media') ? 'api' : (rawSrc ? 'other' : 'empty');
        const buffered = [];
        for (let i = 0; i < v.buffered.length; i += 1) {
          buffered.push([Number(v.buffered.start(i).toFixed(2)), Number(v.buffered.end(i).toFixed(2))]);
        }
        const vr = v.getBoundingClientRect();
        const container = v.closest('.preview-stage, .media-box');
        const cr = container ? container.getBoundingClientRect() : null;
        const quality = typeof v.getVideoPlaybackQuality === 'function' ? v.getVideoPlaybackQuality() : null;
        return {
          srcKind,
          currentTime: Number((v.currentTime || 0).toFixed(2)),
          duration: Number.isFinite(v.duration) ? Number(v.duration.toFixed(2)) : null,
          paused: v.paused,
          ended: v.ended,
          readyState: v.readyState,
          networkState: v.networkState,
          errorCode: v.error ? v.error.code : null,
          videoWidth: v.videoWidth,
          videoHeight: v.videoHeight,
          decodedFrames: quality ? quality.totalVideoFrames : (v.webkitDecodedFrameCount || 0),
          presentedFrames: v.__rvfcCount || 0,
          buffered,
          rect: { left: Math.round(vr.left), top: Math.round(vr.top), right: Math.round(vr.right), bottom: Math.round(vr.bottom), width: Math.round(vr.width), height: Math.round(vr.height) },
          containerRect: cr ? { left: Math.round(cr.left), top: Math.round(cr.top), right: Math.round(cr.right), bottom: Math.round(cr.bottom), width: Math.round(cr.width), height: Math.round(cr.height) } : null,
        };
      };
    })()`);
  }

  async function runPlaybackSuite({ label, runFullToEnd, strictLayout }) {
    const issues = [];
    await installVideoHelpers();
    await expect(`document.querySelectorAll('.card').length === 3 && document.querySelector('.edge-path') !== null`, `${label}: 3 cards and edge`);

    // 1. Portrait 9:16 video card has visible center play button and unclipped video box
    await expect(`(() => {
      const card = document.querySelector('.card[data-node-id="shot-a"]');
      const box = card?.querySelector('.media-box');
      const video = card?.querySelector('video');
      const playBtn = card?.querySelector('.media-play-hit');
      if (!box || !video || !playBtn) return false;
      const br = box.getBoundingClientRect();
      const vr = video.getBoundingClientRect();
      const pr = playBtn.getBoundingClientRect();
      return br.height > 40 && vr.height <= br.height + 2 && pr.width > 20 && pr.height > 20 && pr.bottom < br.bottom - 10;
    })()`, `${label}: visible center play button and unclipped 9:16 video box`);

    // 2. Single click card play button -> continuous playback >= 4.0s with advancing frames
    await evaluate(`(() => {
      const card = document.querySelector('.card[data-node-id="shot-a"]');
      const v = card.querySelector('video');
      window.__trackVideo(v);
      v.muted = true;
      card.querySelector('.media-play-hit').click();
    })()`);
    await expect(
      `(() => {
        const d = window.__videoDiag('.card[data-node-id="shot-a"] video');
        return !d.paused && d.videoWidth > 0 && d.currentTime >= 4.0 && (d.presentedFrames >= 10 || d.decodedFrames >= 24);
      })()`,
      `${label}: card continuous playback >= 4s with video frames`,
      20000,
      () => evaluate(`window.__videoDiag('.card[data-node-id="shot-a"] video')`),
    );
    const card4s = await evaluate(`window.__videoDiag('.card[data-node-id="shot-a"] video')`);

    // 3. Pause and resume on card
    await evaluate(`document.querySelector('.card[data-node-id="shot-a"] .media-play-hit').click()`);
    await expect(`document.querySelector('.card[data-node-id="shot-a"] video')?.paused === true`, `${label}: card pause`);
    const paused1 = await evaluate(`window.__videoDiag('.card[data-node-id="shot-a"] video')`);
    await evaluate(`document.querySelector('.card[data-node-id="shot-a"] .media-play-hit').click()`);
    await expect(
      `(() => {
        const d = window.__videoDiag('.card[data-node-id="shot-a"] video');
        return !d.paused && d.currentTime >= ${paused1.currentTime + 0.5} && (d.presentedFrames > ${paused1.presentedFrames} || d.decodedFrames > ${paused1.decodedFrames});
      })()`,
      `${label}: card resume advances time and frames`,
      12000,
      () => evaluate(`window.__videoDiag('.card[data-node-id="shot-a"] video')`),
    );
    await evaluate(`document.querySelector('.card[data-node-id="shot-a"] .media-play-hit').click()`);
    await expect(`document.querySelector('.card[data-node-id="shot-a"] video')?.paused === true`, `${label}: card pause before theater`);
    const pausedTime = await evaluate(`document.querySelector('.card[data-node-id="shot-a"] video').currentTime`);

    // 4. Double-click opens theater, inherits time, plays >= 1.5s past pausedTime, fits inside .preview-stage
    const beforeTransform = await evaluate(`document.getElementById('canvas-stage').style.transform`);
    await evaluate(`(() => {
      const btn = document.querySelector('.card[data-node-id="shot-a"] .media-play-hit');
      btn.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
    })()`);
    await expect(`(() => {
      const dlg = document.querySelector('dialog.preview-dialog[open]');
      const v = dlg?.querySelector('video');
      if (v) { window.__trackVideo(v); v.muted = true; }
      return Boolean(dlg && v && v.controls);
    })()`, `${label}: theater opens on double-click`);

    const theaterPlayTarget = Math.min(oneDuration - 1.0, pausedTime + 1.5);
    await expect(
      `(() => {
        const d = window.__videoDiag('dialog.preview-dialog[open] video');
        return !d.missing && !d.paused && d.videoWidth > 0 && d.currentTime >= ${theaterPlayTarget} && (d.presentedFrames >= 5 || d.decodedFrames >= 12);
      })()`,
      `${label}: theater plays >= 1.5s past inherited time with video frames`,
      18000,
      () => evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`),
    );
    const theaterMid = await evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`);

    // Check theater video bounds inside .preview-stage
    const vr = theaterMid.rect;
    const sr = theaterMid.containerRect;
    const layoutOk = Boolean(
      vr && sr && vr.width > 40 && vr.height > 80
      && vr.left >= sr.left - 2 && vr.right <= sr.right + 2
      && vr.top >= sr.top - 2 && vr.bottom <= sr.bottom + 2,
    );
    if (!layoutOk) {
      const msg = `${label}: theater video overflows preview-stage: video=${JSON.stringify(vr)} stage=${JSON.stringify(sr)}`;
      if (strictLayout) issues.push(msg);
      console.log(`[LAYOUT-ISSUE] ${msg}`);
    }

    // 5. Seek to ~70% duration and confirm seeked + time & frames advance
    const seekTarget = Number((oneDuration * 0.7).toFixed(2));
    await evaluate(`(() => {
      const v = document.querySelector('dialog.preview-dialog[open] video');
      window.__seekedOk = false;
      v.addEventListener('seeked', () => { window.__seekedOk = true; }, { once: true });
      v.currentTime = ${seekTarget};
      if (v.paused) void v.play();
    })()`);
    await expect(`window.__seekedOk === true`, `${label}: theater seeked to 70%`, 12000, () => evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`));
    const afterSeekSnap = await evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`);
    await expect(
      `(() => {
        const d = window.__videoDiag('dialog.preview-dialog[open] video');
        return !d.paused && d.currentTime >= ${Math.min(oneDuration - 0.3, seekTarget + 0.6)} && (d.presentedFrames > ${afterSeekSnap.presentedFrames} || d.decodedFrames > ${afterSeekSnap.decodedFrames});
      })()`,
      `${label}: theater advances time and frames after 70% seek`,
      12000,
      () => evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`),
    );
    const afterSeekPlay = await evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`);

    // 6. Optional full playback from 0 to ended (for real G1 run)
    let fullEndDiag = null;
    if (runFullToEnd) {
      const tStart = Date.now();
      await evaluate(`(() => {
        const v = document.querySelector('dialog.preview-dialog[open] video');
        v.__rvfcCount = 0;
        v.currentTime = 0;
        void v.play();
      })()`);
      await expect(
        `(() => {
          const d = window.__videoDiag('dialog.preview-dialog[open] video');
          return d.ended === true && d.currentTime >= ${Math.max(1, oneDuration - 0.6)};
        })()`,
        `${label}: real clip full continuous playback to ended (${oneDuration.toFixed(2)}s)`,
        Math.ceil((oneDuration + 25) * 1000),
        () => evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`),
      );
      fullEndDiag = await evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`);
      const elapsedSec = ((Date.now() - tStart) / 1000).toFixed(1);
      assert.ok(fullEndDiag.presentedFrames >= 20 || fullEndDiag.decodedFrames >= 60, `Expected real frames during full playback, got ${JSON.stringify(fullEndDiag)}`);
      console.log(`[${label}] full-to-end ok: duration=${oneDuration.toFixed(2)}s final=${fullEndDiag.currentTime}s frames=${fullEndDiag.presentedFrames}/${fullEndDiag.decodedFrames} wall=${elapsedSec}s src=${fullEndDiag.srcKind}`);
    }

    // Pause at a non-zero position before closing (if ended, park near 70% so retained position check is unambiguous)
    const parkTarget = runFullToEnd ? seekTarget : afterSeekPlay.currentTime;
    if (runFullToEnd) {
      await evaluate(`(() => {
        const v = document.querySelector('dialog.preview-dialog[open] video');
        v.pause();
        v.currentTime = ${parkTarget};
      })()`);
    } else {
      await evaluate(`document.querySelector('dialog.preview-dialog[open] video')?.pause()`);
    }
    const theaterExitTime = await evaluate(`document.querySelector('dialog.preview-dialog[open] video').currentTime`);

    // 7. Mock /api/media/open & fullscreen fallback (only in normal run)
    if (label === 'normal') {
      await evaluate(`(() => {
        window.__openCalls = [];
        const orig = window.fetch;
        window.__restoreOpenFetch = () => { window.fetch = orig; };
        window.fetch = (url, opts) => {
          if (url === '/api/media/open') {
            window.__openCalls.push(JSON.parse(opts.body));
            return Promise.resolve(Response.json({ status: 'launched', path: JSON.parse(opts.body).path }));
          }
          return orig(url, opts);
        };
        const dlg = document.querySelector('dialog.preview-dialog[open]');
        const v = dlg.querySelector('video');
        v.requestFullscreen = () => Promise.reject(new Error('blocked in test'));
        const fsBtn = [...dlg.querySelectorAll('button')].find((b) => b.textContent.includes('全屏'));
        fsBtn?.click();
        const extBtn = [...dlg.querySelectorAll('button')].find((b) => b.textContent.includes('系统播放器'));
        extBtn?.click();
      })()`);
      await expect(`window.__openCalls?.length === 1 && window.__openCalls[0].project === 'ui-a' && window.__openCalls[0].path.endsWith('one.mp4') && Boolean(document.querySelector('dialog.preview-dialog[open]'))`, 'external player mocked payload and fullscreen fallback keeps theater open');
      await evaluate(`window.__restoreOpenFetch?.()`);
    }

    // 8. Close theater via Escape and verify transform & card playback time retained
    await pressEscape();
    await expect(`!document.querySelector('dialog.preview-dialog[open]')`, `${label}: theater closed via Escape`);
    const afterTransform = await evaluate(`document.getElementById('canvas-stage').style.transform`);
    assert.equal(afterTransform, beforeTransform, `${label}: canvas transform must remain unchanged after closing theater`);
    await expect(
      `(() => {
        const v = document.querySelector('.card[data-node-id="shot-a"] video');
        return Boolean(v && Math.abs(v.currentTime - ${theaterExitTime}) < 0.6);
      })()`,
      `${label}: card retains theater playback position`,
      8000,
      () => evaluate(`window.__videoDiag('.card[data-node-id="shot-a"] video')`),
    );

    // 9. Open theater via action button and switch to next peer (shot-b)
    await evaluate(`document.querySelector('.card[data-node-id="shot-a"] .media-act-btn[aria-label="影院放大播放"]').click()`);
    await expect(`Boolean(document.querySelector('dialog.preview-dialog[open] video'))`, `${label}: theater opens via button`);
    await evaluate(`document.querySelector('dialog.preview-dialog[open] [aria-label="下一个素材"]').click()`);
    await expect(`(() => {
      const dlg = document.querySelector('dialog.preview-dialog[open]');
      const title = dlg?.querySelector('.preview-title')?.textContent || '';
      const v = dlg?.querySelector('video');
      if (v) { window.__trackVideo(v); v.muted = true; }
      return Boolean(v && title.includes('shot-b') && v.videoWidth > 0 && !v.paused && v.currentTime > 0.25);
    })()`, `${label}: peer switch loads and plays shot-b`, 12000, () => evaluate(`window.__videoDiag('dialog.preview-dialog[open] video')`));
    await pressEscape();
    await expect(`!document.querySelector('dialog.preview-dialog[open]')`, `${label}: peer theater closed via Escape`);

    console.log(`[${label}] ok: card4s=${card4s.currentTime}s(${card4s.srcKind}) theaterMid=${theaterMid.currentTime}s(${theaterMid.srcKind}) seek70=${afterSeekPlay.currentTime}s layoutOk=${layoutOk} videoRect=${JSON.stringify(vr)} stageRect=${JSON.stringify(sr)}`);
    return issues;
  }

  await sendCdp('Network.enable');
  await expect(`document.querySelectorAll('.project-picker option').length === 2 && document.querySelector('#canvas-viewport')`);
  assert.equal(await evaluate(`document.querySelectorAll('.view-btn,.sidebar,.audience,.approve-btn,.ver-pill,.production-tools').length`), 0);
  await choose('ui-a');

  // --- Scenario A: Normal local Chrome playback (plus full play-to-end when CANVAS_TEST_VIDEO is provided) ---
  const normalIssues = await runPlaybackSuite({
    label: 'normal',
    runFullToEnd: Boolean(customVideo),
    strictLayout: true,
  });

  // --- Scenario B: Simulated host proxy dropping Media Range continuation after initial 512 KiB chunk ---
  const simStats = { mediaInitialAllowed: 0, mediaRangeBlocked: 0, fetchAllowed: 0 };
  onCdpEvent('Fetch.requestPaused', async (params) => {
    const reqId = params.requestId;
    try {
      if (params.resourceType === 'Media') {
        const headers = params.request?.headers || {};
        const rangeKey = Object.keys(headers).find((k) => k.toLowerCase() === 'range');
        const rangeVal = rangeKey ? String(headers[rangeKey]) : '';
        const match = /^bytes=(\d+)-/i.exec(rangeVal.trim());
        if (match && Number(match[1]) > 0) {
          simStats.mediaRangeBlocked += 1;
          await sendCdp('Fetch.failRequest', { requestId: reqId, errorReason: 'Aborted' });
          return;
        }
        simStats.mediaInitialAllowed += 1;
        await sendCdp('Fetch.continueRequest', { requestId: reqId });
        return;
      }
      simStats.fetchAllowed += 1;
      await sendCdp('Fetch.continueRequest', { requestId: reqId });
    } catch {
      // ignore closed socket on shutdown
    }
  });

  await sendCdp('Network.clearBrowserCache');
  await sendCdp('Fetch.enable', {
    patterns: [{ urlPattern: `${base}/api/media*`, requestStage: 'Request' }],
  });
  await sendCdp('Page.reload', { ignoreCache: true });
  await expect(`document.querySelectorAll('.project-picker option').length === 2 && document.querySelector('#canvas-viewport')`, 'sim reload');
  await choose('ui-a');

  const simIssues = await runPlaybackSuite({
    label: 'simulated-range-drop',
    runFullToEnd: false,
    strictLayout: true,
  });
  console.log(`[simulated-range-drop] stats=${JSON.stringify(simStats)}`);
  await sendCdp('Fetch.disable');

  const allLayoutIssues = [...normalIssues, ...simIssues];
  assert.equal(allLayoutIssues.length, 0, allLayoutIssues.join(' ; '));

  // Image card click opens image lightbox and wheel zooms without moving canvas
  const beforeImgCanvasTransform = await evaluate(`document.getElementById('canvas-stage').style.transform`);
  await evaluate(`document.querySelector('.card[data-node-id="ref-img"] .media-img-hit').click()`);
  await expect(`Boolean(document.querySelector('dialog.preview-dialog[open] img.preview-img'))`, 'image lightbox opens');
  const beforeImgScale = await evaluate(`document.querySelector('dialog.preview-dialog[open] img.preview-img').style.transform`);
  await evaluate(`(() => {
    const stage = document.querySelector('dialog.preview-dialog[open] .preview-stage');
    stage.dispatchEvent(new WheelEvent('wheel', { deltaY: -120, bubbles: true, cancelable: true }));
  })()`);
  const afterImgScale = await evaluate(`document.querySelector('dialog.preview-dialog[open] img.preview-img').style.transform`);
  assert.notEqual(afterImgScale, beforeImgScale, 'wheel zoom must scale preview image');
  assert.equal(await evaluate(`document.getElementById('canvas-stage').style.transform`), beforeImgCanvasTransform, 'lightbox wheel must not zoom canvas');
  await evaluate(`document.querySelector('dialog.preview-dialog[open] [aria-label="关闭预览"]').click()`);
  await expect(`!document.querySelector('dialog.preview-dialog[open]')`, 'image lightbox closed');

  await click('.progress-toggle');
  await expect(`document.querySelector('.job-list')?.textContent.includes('fixture failure') && document.querySelector('.job-list').textContent.includes('CNY fixture quote') && document.querySelector('.estimate').textContent.includes('3.75 CNY')`);
  await click('.drawer-head button');

  async function resize(width) {
    await sendCdp('Emulation.setDeviceMetricsOverride', {
      width, height: 800, deviceScaleFactor: 1, mobile: false,
    });
    await expect(`window.innerWidth === ${width} && [...document.querySelectorAll('.project-picker, .progress-toggle, .api-settings')].every(b => {
      const r = b.getBoundingClientRect(); return r.width > 0 && r.left >= 0 && r.right <= innerWidth;
    })`);
  }
  await resize(320);
  await evaluate(`document.querySelector('.card[data-node-id="shot-a"] .media-act-btn[aria-label="影院放大播放"]').click()`);
  await expect(`(() => {
    const dlg = document.querySelector('dialog.preview-dialog[open]');
    const closeBtn = dlg?.querySelector('[aria-label="关闭预览"]');
    const v = dlg?.querySelector('video');
    const s = dlg?.querySelector('.preview-stage');
    if (!dlg || !closeBtn || !v || !s) return false;
    const r = closeBtn.getBoundingClientRect();
    const vr = v.getBoundingClientRect();
    const sr = s.getBoundingClientRect();
    return r.width > 0 && r.left >= 0 && r.right <= innerWidth && vr.bottom <= sr.bottom + 2 && vr.right <= sr.right + 2;
  })()`, '320px narrow pane theater dialog stays operable and unclipped');
  await evaluate(`document.querySelector('dialog.preview-dialog[open] [aria-label="关闭预览"]').click()`);
  await expect(`!document.querySelector('dialog.preview-dialog[open]')`, '320px theater closed');

  await click('.api-settings');
  await expect(`document.querySelector('[aria-label="API 渠道设置"]')`);
  await evaluate(`[...document.querySelectorAll('.drawer .tpl-row button')].find(b => b.textContent.includes('UpUp（UP8）')).click()`);
  await expect(`document.querySelector('.drawer [placeholder="https://api.example.com"]')?.value === 'https://api.up8.me' && document.querySelector('.drawer select.select')?.value === 'up8-generations'`, 'UpUp (UP8) template prefills base_url and protocol');
  await evaluate(`[...document.querySelectorAll('.drawer button')].find(b => b.textContent === '确认添加').click()`);
  await expect(`[...document.querySelectorAll('.drawer .prov-title-line strong')].some(el => el.textContent === 'UpUp（UP8）')`, 'UpUp (UP8) provider added from template');
  execFileSync(python, ['-I', '-B', '-c', `
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(r'${process.cwd().replace(/\\/g, '\\\\')}') / 'src' / 'openedit_engine' / 'runtime' / 'scripts'))
import media_providers, up8_provider
eng = os.environ['OPENEDIT_ENGINE_DIR']
key = 'upwow_sk_test_ui_fixture_0001'
media_providers.update_providers_config({'providers': [{'id': 'up8', 'api_key': key}]}, eng)
cat = up8_provider.normalize_up8_catalog({
    'data': [
        {'id': 'mdl_ui_img_01', 'displayName': 'Nano Banana Pro · 1k', 'kind': 'IMAGE', 'available': True, 'billing': {'unit': 'REQUEST', 'points': 5}},
        {'id': 'mdl_ui_vid_01', 'displayName': '视频生成 2.5', 'kind': 'VIDEO', 'available': True, 'billing': {'unit': 'SECOND', 'points': 3}},
        {'id': 'mdl_ui_unnamed_01', 'displayName': '', 'kind': 'IMAGE', 'available': True, 'billing': {'unit': 'REQUEST', 'points': 2}},
    ]
}, provider_id='up8', base_url='https://api.up8.me', base_url_digest=media_providers._fingerprint('https://api.up8.me'), api_key_digest=media_providers._fingerprint(key))
media_providers.save_cached_catalog('up8', cat, eng)
`], { env });
  await click('.drawer-head button');
  await click('.api-settings');
  await expect(`document.querySelector('[aria-label="API 渠道设置"]')`);
  await evaluate(`[...document.querySelectorAll('.drawer .prov-card')].find(c => c.textContent.includes('UpUp（UP8）')).querySelector('.model-settings summary').click()`);
  await expect(`(() => {
    const card = [...document.querySelectorAll('.drawer .prov-card')].find(c => c.textContent.includes('UpUp（UP8）'));
    const items = [...(card?.querySelectorAll('.model-list > .model-item') || [])];
    if (items.length !== 3) return false;
    const [img, vid, unnamed] = items;
    const imgOk = img.querySelector('.model-name')?.textContent === 'Nano Banana Pro · 1k'
      && img.querySelector('.model-kind')?.textContent === '图片'
      && img.querySelector('.model-price')?.textContent.includes('5 积分/次')
      && img.querySelector('.model-id')?.textContent === 'mdl_ui_img_01';
    const vidOk = vid.querySelector('.model-name')?.textContent === '视频生成 2.5'
      && vid.querySelector('.model-kind')?.textContent === '视频'
      && vid.querySelector('.model-price')?.textContent.includes('3 积分/秒')
      && vid.querySelector('.model-id')?.textContent === 'mdl_ui_vid_01';
    const unnamedOk = unnamed.querySelector('.model-name')?.textContent === 'mdl_ui_unnamed_01'
      && !unnamed.querySelector('.model-id')
      && unnamed.textContent.split('mdl_ui_unnamed_01').length === 2;
    return imgOk && vidOk && unnamedOk;
  })()`, 'UpUp model list shows readable display_name, modality tag, price, copyable id, and single-id fallback');
  await evaluate(`[...document.querySelectorAll('.drawer .prov-card')].find(c => c.textContent.includes('UpUp（UP8）')).querySelector('button.danger').click()`);
  await expect(`![...document.querySelectorAll('.drawer .prov-title-line strong')].some(el => el.textContent === 'UpUp（UP8）')`, 'UpUp (UP8) provider removed');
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
  const quote = JSON.parse(execFileSync(python, ['-I', '-B', '-m', 'openedit_engine', 'media-api', 'estimate',
    '--provider', 'fixture', '--model', 'demo-video', '--duration', '6'], { env, encoding: 'utf8' }));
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
  console.log(`Canvas Chromium: normal + simulated-range-drop playback (${customVideo ? 'real-clip' : 'synthetic-9x16'}, ${oneDuration.toFixed(2)}s), theater seek/layout, peer switch, Escape, image lightbox, project isolation, 320/480/1130px`);
} finally {
  socket?.close();
  for (const proc of [chromium, server]) {
    if (proc && proc.exitCode === null) {
      proc.kill();
      await once(proc, 'exit');
    }
  }
  await rm(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
}
