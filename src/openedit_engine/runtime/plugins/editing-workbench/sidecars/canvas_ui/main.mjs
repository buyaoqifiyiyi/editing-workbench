import { spawn } from 'node:child_process';
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync, unlinkSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.ANTIGRAVITY_SIDECAR_WEB_PORT || process.env.SIDECAR_PORT || 0);
if (!Number.isInteger(PORT) || PORT < 1 || PORT > 65535) {
  console.error('[canvas-ui] Invalid ANTIGRAVITY_SIDECAR_WEB_PORT / SIDECAR_PORT');
  process.exit(1);
}

const BIND_HOST = '127.0.0.1';
const PYTHON_EXE = process.env.OPENEDIT_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const UI_TOKEN = process.env.ANTIGRAVITY_SIDECAR_UI_TOKEN || '';
const INDEX_PATH = path.join(__dirname, 'index.html');
const SAFE_PROJECT_RE = /^[a-z0-9][a-z0-9_-]{0,60}$/;
const MUTATING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const SCF_ORIGIN_RE = /^https:\/\/[a-z0-9-]+\.scf\.usercontent\.goog(?::\d+)?$/i;

let loggedFirstUiHit = false;

const INITIAL_STREAM_RANGE_CHUNK = 512 * 1024; // 512 KiB for initial open-ended Range: bytes=0-
const STREAM_RANGE_CHUNK = 1024 * 1024; // 1 MiB max per 206 chunk for video/audio

const ALLOWED_MEDIA_MIME = {
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.gif': 'image/gif',
  '.mp4': 'video/mp4',
  '.mov': 'video/quicktime',
  '.webm': 'video/webm',
  '.mkv': 'video/x-matroska',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
  '.m4a': 'audio/mp4',
  '.aac': 'audio/aac',
};

function isStreamedMediaMime(mime) {
  return mime.startsWith('video/') || mime.startsWith('audio/');
}

const PRELOAD_CANDIDATES = [
  path.join(os.homedir(), '.gemini', 'antigravity', 'lib', 'node_modules', 'sidecar_sdk', 'preload.js'),
  path.join(os.homedir(), '.gemini', 'config', 'node_modules', 'sidecar_sdk', 'preload.js'),
];

let cachedHtml = null;
let cachedHtmlMtime = -1;
let cachedPreloadJs = null;

function resolveEngineDir() {
  const override = (process.env.OPENEDIT_ENGINE_DIR || '').trim();
  if (override) return path.resolve(override);
  if (process.platform === 'win32') {
    return path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'OpenEditEngine');
  }
  if (process.platform === 'darwin') {
    return path.join(os.homedir(), 'Library', 'Application Support', 'OpenEditEngine');
  }
  return path.join(process.env.XDG_DATA_HOME || path.join(os.homedir(), '.local', 'share'), 'OpenEditEngine');
}

function loadIndexHtml() {
  try {
    const mtime = statSync(INDEX_PATH).mtimeMs;
    if (cachedHtml !== null && mtime === cachedHtmlMtime) return cachedHtml;
    cachedHtml = readFileSync(INDEX_PATH, 'utf-8');
    cachedHtmlMtime = mtime;
    return cachedHtml;
  } catch {
    return '<!doctype html><html><body><p>canvas_ui index.html missing</p></body></html>';
  }
}

function loadPreloadJs() {
  if (cachedPreloadJs !== null) return cachedPreloadJs;
  for (const cand of PRELOAD_CANDIDATES) {
    try {
      if (existsSync(cand)) {
        cachedPreloadJs = readFileSync(cand, 'utf-8');
        return cachedPreloadJs;
      }
    } catch {
      // try next
    }
  }
  cachedPreloadJs = '';
  return cachedPreloadJs;
}

function isTrustedOrigin(rawOrigin) {
  const raw = String(rawOrigin || '').trim().toLowerCase();
  return raw === 'null'
    || raw.startsWith('plugin://')
    || raw.startsWith('http://127.0.0.1')
    || raw.startsWith('http://localhost')
    || raw.startsWith('http://[::1]')
    || SCF_ORIGIN_RE.test(raw);
}

function isAuthorizedRequest(req, url) {
  if (req.method === 'GET' || req.method === 'HEAD') return true;
  const hasOrigin = req.headers.origin !== undefined;
  const trustedOrigin = hasOrigin && isTrustedOrigin(req.headers.origin);
  if (hasOrigin && !trustedOrigin) return false;
  const fetchSite = String(req.headers['sec-fetch-site'] || '').toLowerCase();
  if (fetchSite === 'cross-site' && !trustedOrigin) return false;
  if (!UI_TOKEN) return true;
  const provided = req.headers['x-sidecar-token'] || url.searchParams.get('token') || '';
  return provided === UI_TOKEN;
}

function sendJson(res, status, payload) {
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(JSON.stringify(payload));
}

function readJsonBody(req, maxBytes = 256 * 1024) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    req.on('data', (chunk) => {
      total += chunk.length;
      if (total > maxBytes) {
        reject(new Error('Request body too large'));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      const raw = Buffer.concat(chunks).toString('utf-8').trim();
      if (!raw) {
        resolve({});
        return;
      }
      try {
        resolve(JSON.parse(raw));
      } catch {
        reject(new Error('Invalid JSON body'));
      }
    });
    req.on('error', reject);
  });
}

function runOpenEdit(args, { stdinJson, timeoutMs = 45000 } = {}) {
  return new Promise((resolve) => {
    const child = spawn(PYTHON_EXE, ['-I', '-X', 'utf8', '-m', 'openedit_engine', ...args], {
      windowsHide: true,
      stdio: [stdinJson !== undefined ? 'pipe' : 'ignore', 'pipe', 'pipe'],
      env: { ...process.env, PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8' },
    });
    let stdout = '';
    let stderr = '';
    let done = false;
    const timer = setTimeout(() => {
      if (done) return;
      done = true;
      try {
        child.kill('SIGTERM');
      } catch {
        // ignore
      }
      resolve({ status: 'failed', error: 'Command timed out' });
    }, timeoutMs);

    child.stdout?.on('data', (buf) => { stdout += buf.toString('utf-8'); });
    child.stderr?.on('data', (buf) => { stderr += buf.toString('utf-8'); });
    child.on('error', (err) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      resolve({ status: 'failed', error: err.message });
    });
    child.on('close', (code) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      const text = stdout.trim();
      if (text) {
        try {
          const parsed = JSON.parse(text);
          if (code !== 0 && parsed && typeof parsed === 'object' && !parsed.error) {
            parsed.status = 'failed';
            parsed.error = stderr.trim().slice(-600) || `Exited with code ${code}`;
          }
          resolve(parsed);
          return;
        } catch {
          // fall through
        }
      }
      resolve({
        status: 'failed',
        error: (stderr || text || `Command exited with code ${code}`).trim().slice(-600),
      });
    });

    if (stdinJson !== undefined && child.stdin) {
      child.stdin.write(JSON.stringify(stdinJson));
      child.stdin.end();
    }
  });
}

function isInsideDir(filePath, dirPath) {
  const rel = path.relative(dirPath, filePath);
  return rel !== '' && !rel.startsWith('..') && !path.isAbsolute(rel);
}

function resolveAuthorizedMedia(projectId, requestedPath) {
  if (!SAFE_PROJECT_RE.test(projectId)) return { error: 'Invalid project id', status: 400 };
  if (!requestedPath) return { error: 'Missing path', status: 400 };
  const ext = path.extname(requestedPath).toLowerCase();
  const mime = ALLOWED_MEDIA_MIME[ext];
  if (!mime) return { error: 'Unsupported media extension', status: 403 };

  const indexPath = path.join(resolveEngineDir(), 'canvas-projects', 'index.json');
  if (!existsSync(indexPath)) return { error: 'Project index not found', status: 404 };
  let indexDoc;
  try {
    indexDoc = JSON.parse(readFileSync(indexPath, 'utf-8'));
  } catch {
    return { error: 'Failed to read project index', status: 500 };
  }
  const rec = indexDoc?.projects?.[projectId];
  if (!rec || !rec.dir) return { error: 'Project not found', status: 404 };

  const projDir = path.resolve(rec.dir);
  const resolved = path.resolve(requestedPath);
  if (!existsSync(resolved)) return { error: 'Media file not found', status: 404 };

  let authorized = isInsideDir(resolved, projDir)
    || Boolean(rec.review?.local_path && path.resolve(rec.review.local_path) === resolved);
  if (!authorized) {
    const canvasPath = path.join(projDir, 'canvas.json');
    if (existsSync(canvasPath)) {
      try {
        const doc = JSON.parse(readFileSync(canvasPath, 'utf-8'));
        for (const node of (doc?.nodes || [])) {
          for (const take of (node?.takes || [])) {
            if (take?.local_path && path.resolve(take.local_path) === resolved) {
              authorized = true;
              break;
            }
          }
          if (authorized) break;
        }
      } catch {
        // leave unauthorized
      }
    }
  }
  if (!authorized) return { error: 'Forbidden media path', status: 403 };
  return { filePath: resolved, mime };
}

function pipeFileStream(req, res, filePath, opts) {
  const stream = opts ? createReadStream(filePath, opts) : createReadStream(filePath);
  const cleanup = () => {
    if (!stream.destroyed) stream.destroy();
  };
  req.on('close', cleanup);
  res.on('close', cleanup);
  stream.on('error', (err) => {
    console.error(`[canvas-ui] media stream error for ${filePath}:`, err?.message || err);
    if (!res.headersSent) {
      sendJson(res, 500, { error: 'Failed to read media file' });
    } else if (!res.writableEnded) {
      res.destroy(err);
    }
  });
  stream.pipe(res);
}

function serveMedia(req, res, filePath, mime) {
  let stats;
  try {
    stats = statSync(filePath);
    if (!stats.isFile()) {
      sendJson(res, 404, { error: 'Not a file' });
      return;
    }
  } catch {
    sendJson(res, 404, { error: 'File unavailable' });
    return;
  }

  const total = stats.size;
  const rangeHeader = req.headers.range;
  const baseHeaders = {
    'Content-Type': mime,
    'Accept-Ranges': 'bytes',
    'Cache-Control': 'private, max-age=60',
    'Cross-Origin-Resource-Policy': 'cross-origin',
  };

  if (total === 0) {
    if (rangeHeader) {
      res.writeHead(416, { 'Content-Range': 'bytes */0' });
      res.end();
      return;
    }
    res.writeHead(200, {
      ...baseHeaders,
      'Content-Length': 0,
    });
    res.end();
    return;
  }

  if (rangeHeader) {
    const match = /^bytes=(\d*)-(\d*)$/i.exec(String(rangeHeader).trim());
    if (!match || (match[1] === '' && match[2] === '')) {
      res.writeHead(416, { 'Content-Range': `bytes */${total}` });
      res.end();
      return;
    }
    let start;
    let end;
    if (match[1] === '' && match[2] !== '') {
      const suffix = Number(match[2]);
      if (!Number.isFinite(suffix) || suffix <= 0) {
        res.writeHead(416, { 'Content-Range': `bytes */${total}` });
        res.end();
        return;
      }
      start = Math.max(0, total - suffix);
      end = total - 1;
    } else {
      start = Number(match[1]);
      end = match[2] ? Math.min(Number(match[2]), total - 1) : total - 1;
    }
    if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || start >= total || start > end) {
      res.writeHead(416, { 'Content-Range': `bytes */${total}` });
      res.end();
      return;
    }
    if (isStreamedMediaMime(mime)) {
      const isInitialProbe = match[1] === '0' && match[2] === '';
      const maxChunk = isInitialProbe ? INITIAL_STREAM_RANGE_CHUNK : STREAM_RANGE_CHUNK;
      end = Math.min(end, start + maxChunk - 1, total - 1);
    }
    res.writeHead(206, {
      ...baseHeaders,
      'Content-Range': `bytes ${start}-${end}/${total}`,
      'Content-Length': end - start + 1,
    });
    if (req.method === 'HEAD') {
      res.end();
      return;
    }
    pipeFileStream(req, res, filePath, { start, end });
    return;
  }

  res.writeHead(200, {
    ...baseHeaders,
    'Content-Length': total,
  });
  if (req.method === 'HEAD') {
    res.end();
    return;
  }
  pipeFileStream(req, res, filePath, null);
}

function openMediaInOsPlayer(filePath) {
  const child = spawn(
    PYTHON_EXE,
    [
      '-I',
      '-c',
      'import os, subprocess, sys; p = sys.argv[1]; os.startfile(p) if sys.platform == "win32" else subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", p])',
      filePath,
    ],
    {
      detached: true,
      stdio: 'ignore',
      windowsHide: true,
      env: process.env,
    },
  );
  child.unref();
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', `http://${BIND_HOST}:${PORT}`);
  const pathname = url.pathname;
  res.on('finish', () => {
    if (res.statusCode >= 400 && pathname !== '/favicon.ico') {
      console.error(`[canvas-ui] ${req.method} ${pathname} -> ${res.statusCode}`);
    }
  });
  try {
    if (MUTATING_METHODS.has(req.method || '') && !isAuthorizedRequest(req, url)) {
      sendJson(res, 403, { error: 'Forbidden request source' });
      return;
    }

    if (req.method === 'GET' && pathname === '/') {
      if (!loggedFirstUiHit) {
        loggedFirstUiHit = true;
        console.log('[canvas-ui] UI served (first hit)');
      }
      res.writeHead(200, {
        'Content-Type': 'text/html; charset=utf-8',
        'Cache-Control': 'no-store',
      });
      res.end(loadIndexHtml());
      return;
    }

    if (req.method === 'POST' && pathname === '/_sidecar/get-conversation-metadata') {
      sendJson(res, 200, { response: {} });
      return;
    }

  if (req.method === 'GET' && pathname === '/preload.js') {
    res.writeHead(200, {
      'Content-Type': 'application/javascript; charset=utf-8',
      'Cache-Control': 'no-store',
    });
    res.end(loadPreloadJs());
    return;
  }

  if ((req.method === 'GET' || req.method === 'HEAD') && pathname === '/api/media') {
    const projectId = (url.searchParams.get('project') || '').trim().toLowerCase();
    const targetPath = (url.searchParams.get('path') || '').trim();
    const check = resolveAuthorizedMedia(projectId, targetPath);
    if (check.error) {
      sendJson(res, check.status, { error: check.error });
      return;
    }
    serveMedia(req, res, check.filePath, check.mime);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/media/open') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    const projectId = String(body?.project || '').trim().toLowerCase();
    const targetPath = String(body?.path || '').trim();
    const check = resolveAuthorizedMedia(projectId, targetPath);
    if (check.error) {
      sendJson(res, check.status, { status: 'failed', error: check.error });
      return;
    }
    try {
      openMediaInOsPlayer(check.filePath);
      sendJson(res, 200, { status: 'launched', path: check.filePath });
    } catch (err) {
      sendJson(res, 500, { status: 'failed', error: err instanceof Error ? err.message : String(err) });
    }
    return;
  }

  if (req.method === 'GET' && pathname === '/api/projects') {
    const data = await runOpenEdit(['canvas', 'projects']);
    sendJson(res, data?.status === 'failed' ? 500 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/projects') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    const title = String(body?.title || '').trim();
    if (!title) {
      sendJson(res, 400, { status: 'failed', error: '请填写项目名称' });
      return;
    }
    const args = ['canvas', 'create-project', '--title', title];
    if (body?.id) args.push('--id', String(body.id).trim());
    if (body?.dir) args.push('--dir', String(body.dir).trim());
    const data = await runOpenEdit(args);
    sendJson(res, data?.status === 'failed' ? 400 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/projects/delete') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    const project = String(body?.project || '').trim().toLowerCase();
    if (!SAFE_PROJECT_RE.test(project)) {
      sendJson(res, 400, { status: 'failed', error: 'Invalid project id' });
      return;
    }
    const args = ['canvas', 'delete-project', '--project', project];
    if (body?.purge_files === true) args.push('--purge-files');
    const data = await runOpenEdit(args);
    sendJson(res, data?.status === 'failed' ? 400 : 200, data);
    return;
  }

  if (req.method === 'GET' && pathname === '/api/canvas') {
    const project = (url.searchParams.get('project') || '').trim().toLowerCase();
    if (!SAFE_PROJECT_RE.test(project)) {
      sendJson(res, 400, { status: 'failed', error: 'Invalid project id' });
      return;
    }
    const data = await runOpenEdit(['canvas', 'show', '--project', project]);
    sendJson(res, data?.status === 'failed' ? 404 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/canvas/production') {
    const body = await readJsonBody(req);
    const data = await runOpenEdit(['canvas', 'panel'], { stdinJson: body, timeoutMs: 7200000 });
    sendJson(res, data.error ? 400 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/canvas/node') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    const project = String(body?.project || '').trim().toLowerCase();
    const id = String(body?.id || '').trim();
    if (!SAFE_PROJECT_RE.test(project) || !id) {
      sendJson(res, 400, { status: 'failed', error: 'Invalid project or node id' });
      return;
    }
    const args = ['canvas', 'update-node', '--project', project, '--id', id];
    if (typeof body.approved === 'boolean') args.push('--approved', body.approved ? 'true' : 'false');
    if (Number.isInteger(body.active_take)) args.push('--active-take', String(body.active_take));
    if (Number.isInteger(body.expected_revision)) args.push('--expected-revision', String(body.expected_revision));
    if (typeof body.locked === 'boolean') args.push('--locked', String(body.locked));
    if (typeof body.comment === 'string') args.push(`--comment=${body.comment}`);
    if (typeof body.time_sec === 'number' && Number.isFinite(body.time_sec)) args.push('--time-sec', String(body.time_sec));
    if (typeof body.x === 'number' && Number.isFinite(body.x)) args.push('--x', String(body.x));
    if (typeof body.y === 'number' && Number.isFinite(body.y)) args.push('--y', String(body.y));
    const data = await runOpenEdit(args);
    sendJson(res, data?.status === 'failed' ? 400 : 200, data);
    return;
  }

  if (req.method === 'GET' && pathname === '/api/providers') {
    const data = await runOpenEdit(['media-api', 'providers', '--include-models']);
    sendJson(res, data?.status === 'failed' ? 500 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/providers/save') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    // Pass JSON via stdin so API keys never appear on CLI argv.
    const data = await runOpenEdit(['canvas', 'provider-update'], { stdinJson: body, timeoutMs: 25000 });
    sendJson(res, data?.status === 'failed' ? 400 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/providers/sync') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    const args = ['media-api', 'sync-catalog'];
    if (body?.provider) args.push('--provider', String(body.provider).trim());
    const data = await runOpenEdit(args, { timeoutMs: 90000 });
    sendJson(res, data?.status === 'failed' ? 400 : 200, data);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/providers/test') {
    let body;
    try {
      body = await readJsonBody(req);
    } catch (err) {
      sendJson(res, 400, { status: 'failed', error: err.message });
      return;
    }
    const provider = String(body?.provider || '').trim();
    if (!provider) {
      sendJson(res, 400, { status: 'failed', error: 'Missing provider id' });
      return;
    }
    const data = await runOpenEdit(['media-api', 'test', '--provider', provider], { timeoutMs: 30000 });
    sendJson(res, data?.status === 'failed' ? 400 : 200, data);
    return;
  }

  sendJson(res, 404, { error: 'Not found' });
  } catch (err) {
    console.error(`[canvas-ui] request error on ${req.method} ${pathname}:`, err);
    if (!res.headersSent) {
      sendJson(res, 500, { status: 'failed', error: err instanceof Error ? err.message : String(err) });
    } else if (!res.writableEnded) {
      res.end();
    }
  }
});

server.on('error', (err) => {
  console.error('[canvas-ui] Server error:', err);
  process.exit(1);
});

server.listen(PORT, BIND_HOST, () => {
  const addr = server.address();
  const actual = typeof addr === 'object' && addr ? addr.port : PORT;
  console.log(`[canvas-ui] listening on ${BIND_HOST}:${actual}`);
});

const MEDIA_PORT = Number(process.env.OPENEDIT_CANVAS_MEDIA_PORT || 18923);
const MEDIA_PORT_FILE = path.join(resolveEngineDir(), 'canvas-media-port.json');
let wroteMediaPortFile = false;

function writeMediaPortFile(portNum) {
  try {
    mkdirSync(path.dirname(MEDIA_PORT_FILE), { recursive: true });
    writeFileSync(MEDIA_PORT_FILE, JSON.stringify({ port: portNum, pid: process.pid }), 'utf-8');
    wroteMediaPortFile = true;
  } catch {
    // non-fatal
  }
}

function removeMediaPortFileIfOwned() {
  if (!wroteMediaPortFile) return;
  wroteMediaPortFile = false;
  try {
    if (existsSync(MEDIA_PORT_FILE)) {
      const meta = JSON.parse(readFileSync(MEDIA_PORT_FILE, 'utf-8'));
      if (meta && meta.pid === process.pid) {
        unlinkSync(MEDIA_PORT_FILE);
      }
    }
  } catch {
    // non-fatal
  }
}

const mediaServer = http.createServer((req, res) => {
  const url = new URL(req.url || '/', `http://${BIND_HOST}:${MEDIA_PORT}`);
  if ((req.method === 'GET' || req.method === 'HEAD') && url.pathname === '/api/media') {
    const projectId = (url.searchParams.get('project') || '').trim().toLowerCase();
    const targetPath = (url.searchParams.get('path') || '').trim();
    const check = resolveAuthorizedMedia(projectId, targetPath);
    if (check.error) {
      sendJson(res, check.status, { error: check.error });
      return;
    }
    serveMedia(req, res, check.filePath, check.mime);
    return;
  }
  sendJson(res, 404, { error: 'Not found' });
});
mediaServer.on('error', (err) => {
  if (err && err.code === 'EADDRINUSE') {
    console.warn(`[canvas-ui] media port ${MEDIA_PORT} already in use; reusing existing listener`);
    return;
  }
  console.warn(`[canvas-ui] media listener error: ${err?.message || err}`);
});
if (Number.isInteger(MEDIA_PORT) && MEDIA_PORT >= 1 && MEDIA_PORT <= 65535 && MEDIA_PORT !== PORT) {
  mediaServer.listen(MEDIA_PORT, BIND_HOST, () => {
    writeMediaPortFile(MEDIA_PORT);
    console.log(`[canvas-ui] media-only listener on ${BIND_HOST}:${MEDIA_PORT}`);
  });
}

for (const sig of ['SIGTERM', 'SIGINT']) {
  process.once(sig, () => {
    removeMediaPortFileIfOwned();
    try { mediaServer.close(); } catch {}
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 1000).unref();
  });
}
process.once('exit', removeMediaPortFileIfOwned);
