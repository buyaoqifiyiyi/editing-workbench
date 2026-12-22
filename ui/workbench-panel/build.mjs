import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const distDir = path.join(__dirname, 'dist');
const outMcpHtml = path.resolve(__dirname, '../../src/openedit_engine/runtime/ui/workbench_panel.html');
const outSidecarHtml = path.resolve(
  __dirname,
  '../../src/openedit_engine/runtime/plugins/editing-workbench/sidecars/workbench_ui/index.html',
);

await fs.mkdir(distDir, { recursive: true });
await fs.mkdir(path.dirname(outMcpHtml), { recursive: true });
await fs.mkdir(path.dirname(outSidecarHtml), { recursive: true });

await Promise.all([
  esbuild.build({
    entryPoints: [path.join(__dirname, 'src/main.ts')],
    bundle: true,
    minify: true,
    format: 'iife',
    target: ['es2022'],
    outfile: path.join(distDir, 'bundle.js'),
  }),
  esbuild.build({
    entryPoints: [path.join(__dirname, 'src/sidecar.ts')],
    bundle: true,
    minify: true,
    format: 'iife',
    target: ['es2022'],
    outfile: path.join(distDir, 'sidecar.js'),
  }),
]);

const [mcpJs, sidecarJs, css] = await Promise.all([
  fs.readFile(path.join(distDir, 'bundle.js'), 'utf8'),
  fs.readFile(path.join(distDir, 'sidecar.js'), 'utf8'),
  fs.readFile(path.join(__dirname, 'src/styles.css'), 'utf8').then((css) => css.replaceAll('\r\n', '\n')),
]);

const mcpHtml = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OpenEdit 视频工作台</title>
<style>${css}</style>
</head>
<body>
<div id="root"></div>
<script>${mcpJs}</script>
</body>
</html>
`;

const sidecarHtml = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OpenEdit 视频工作台</title>
<script src="/preload.js"></script>
<style>${css}</style>
</head>
<body>
<div id="root"></div>
<!--__INITIAL_STATE__-->
<script>${sidecarJs}</script>
</body>
</html>
`;

await Promise.all([
  fs.writeFile(outMcpHtml, mcpHtml, 'utf8'),
  fs.writeFile(outSidecarHtml, sidecarHtml, 'utf8'),
]);
console.log(
  `Built ${outMcpHtml} (${Buffer.byteLength(mcpHtml, 'utf8')} bytes) & ${outSidecarHtml} (${Buffer.byteLength(sidecarHtml, 'utf8')} bytes)`,
);
