import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const distDir = path.join(__dirname, 'dist');
const outHtml = path.resolve(__dirname, '../../src/openedit_engine/runtime/ui/workbench_panel.html');

await fs.mkdir(distDir, { recursive: true });
await fs.mkdir(path.dirname(outHtml), { recursive: true });

await esbuild.build({
  entryPoints: [path.join(__dirname, 'src/main.ts')],
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['es2022'],
  outfile: path.join(distDir, 'bundle.js'),
});

const [js, css] = await Promise.all([
  fs.readFile(path.join(distDir, 'bundle.js'), 'utf8'),
  fs.readFile(path.join(__dirname, 'src/styles.css'), 'utf8'),
]);

const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OpenEdit 视频工作台</title>
<style>${css}</style>
</head>
<body>
<div id="root"></div>
<script>${js}</script>
</body>
</html>
`;

await fs.writeFile(outHtml, html, 'utf8');
console.log(`Built ${outHtml} (${Buffer.byteLength(html, 'utf8')} bytes)`);
