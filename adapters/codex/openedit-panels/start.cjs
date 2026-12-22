const { spawn, spawnSync } = require('node:child_process');
const { homedir } = require('node:os');
const { join } = require('node:path');

const python = process.env.OPENEDIT_ENGINE_PYTHON || (process.platform === 'win32'
  ? join(process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local'),
    'OpenEditEngine', 'venv', 'Scripts', 'python.exe')
  : join(homedir(), 'OpenEditEngine', 'venv', 'bin', 'python'));
const args = ['-I', '-B', '-m', 'openedit_engine.mcp_server'];
const probe = spawnSync(python, [...args, '--help'], {
  encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true, timeout: 15000,
});
if (probe.error || probe.status !== 0) {
  console.error(`OpenEdit 引擎检查失败 (${python})。请检查引擎安装与 OPENEDIT_ENGINE_PYTHON。`);
  console.error(probe.error?.message || probe.stderr?.trim() || `退出状态 ${probe.status}`);
  process.exitCode = 1;
  return;
}
if (!/(?:^|[\s\[])--codex-panels(?=[\s,\]]|$)/m.test(probe.stdout)) {
  console.error(`当前 OpenEdit 引擎 (${python}) 不支持 --codex-panels。请安装支持 Codex 面板的版本，或将 OPENEDIT_ENGINE_PYTHON 指向兼容引擎。`);
  process.exitCode = 1;
  return;
}
if (process.argv[2] === '--check') return;

const child = spawn(python, [...args, '--codex-panels'], {
  stdio: 'inherit', windowsHide: true,
});
child.on('error', (err) => {
  console.error('OpenEdit 启动失败，请检查引擎安装与 OPENEDIT_ENGINE_PYTHON。', err.message);
  process.exitCode = 1;
});
child.on('exit', (code) => { process.exitCode = code ?? 1; });
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
