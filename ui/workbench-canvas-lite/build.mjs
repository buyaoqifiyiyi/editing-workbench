import fs from 'node:fs/promises';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const sharedNodeModules = path.resolve(__dirname, '../workbench-panel/node_modules');
const esbuild = require(path.join(sharedNodeModules, 'esbuild/lib/main.js'));

const outSidecarHtml = path.resolve(
  __dirname,
  '../../src/openedit_engine/runtime/plugins/editing-workbench/sidecars/canvas_ui/index.html',
);
const outMcpHtml = path.resolve(
  __dirname,
  '../../src/openedit_engine/runtime/ui/canvas_panel.html',
);

const css = await fs.readFile(path.join(__dirname, 'src/styles.css'), 'utf8');

async function buildTarget(entryRel, outFile, { includePreload = false } = {}) {
  const result = await esbuild.build({
    entryPoints: [path.join(__dirname, entryRel)],
    bundle: true,
    minify: true,
    write: false,
    format: 'iife',
    target: ['es2022'],
    nodePaths: [sharedNodeModules],
  });
  const js = result.outputFiles[0].text;
  const preloadTag = includePreload ? '\n<script src="/preload.js"></script>' : '';
  const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>制片画布</title>${preloadTag}
<style>${css}</style>
</head>
<body>
<div id="app"></div>
<script>${js}</script>
</body>
</html>
`;
  await fs.mkdir(path.dirname(outFile), { recursive: true });
  await fs.writeFile(outFile, html, 'utf8');
  return Buffer.byteLength(html, 'utf8');
}

const [sidecarBytes, mcpBytes] = await Promise.all([
  buildTarget('src/entry-sidecar.ts', outSidecarHtml, { includePreload: true }),
  buildTarget('src/entry-mcp.ts', outMcpHtml, { includePreload: false }),
]);

await fs.copyFile(path.join(__dirname, 'src/sidecar.mjs'), path.join(path.dirname(outSidecarHtml), 'main.mjs'));
console.log(`Built ${outSidecarHtml} (${sidecarBytes} bytes) & ${outMcpHtml} (${mcpBytes} bytes)`);
