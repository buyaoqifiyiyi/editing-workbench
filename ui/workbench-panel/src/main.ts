import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

type TierItem = {
  id: string;
  display_name: string;
  approx_size: string;
  description: string;
  total_count: number;
  installed_count: number;
  ready: boolean;
};

type ExtensionItem = {
  id: string;
  plugin_dir: string;
  display_name: string;
  version: string;
  pinned_version?: string | null;
  description: string;
  platforms: string[];
  auth_hint: string;
  installed: boolean;
  managed: boolean;
  supported_on_current_platform?: boolean;
  runtime_ready: boolean;
  runtime_detail?: string;
};

type WorkbenchState = {
  core: {
    version: string;
    ready: boolean;
    release?: {
      status?: string;
      latest_tag?: string;
    };
  };
  tiers?: TierItem[];
  extensions: ExtensionItem[];
  settings: {
    proxy?: string;
    hf_mirror?: boolean;
  };
};

type JobView = {
  jobId: string;
  label: string;
  state: string;
  log: string;
};

const app = new App({ name: 'OpenEdit Video Workbench', version: '1.0.0' }, {});

let settingsOpen = false;
let busy = false;
let notice = '';
let state: WorkbenchState | null = null;
let job: JobView | null = null;
let pollTimer: number | null = null;

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs?: Record<string, string | boolean | (() => void)>,
  ...children: Array<Node | string | null | undefined>
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'className' && typeof v === 'string') {
        node.className = v;
      } else if (k === 'onclick' && typeof v === 'function') {
        node.onclick = v;
      } else if (k === 'onchange' && typeof v === 'function') {
        node.onchange = v;
      } else if (typeof v === 'boolean') {
        if (v) node.setAttribute(k, '');
      } else if (typeof v === 'string') {
        node.setAttribute(k, v);
      }
    }
  }
  for (const child of children) {
    if (child == null) continue;
    node.append(typeof child === 'string' ? document.createTextNode(child) : child);
  }
  return node;
}

function parseResultPayload(result: unknown): Record<string, unknown> | null {
  if (!result || typeof result !== 'object') return null;
  const r = result as { structuredContent?: unknown; content?: Array<{ type?: string; text?: string }> };
  if (r.structuredContent && typeof r.structuredContent === 'object') {
    return r.structuredContent as Record<string, unknown>;
  }
  if (Array.isArray(r.content)) {
    for (const item of r.content) {
      if (item?.type === 'text' && typeof item.text === 'string') {
        try {
          const parsed = JSON.parse(item.text);
          if (parsed && typeof parsed === 'object') return parsed as Record<string, unknown>;
        } catch {
          // ignore
        }
      }
    }
  }
  return null;
}

function applyContextTheme(ctx: ReturnType<typeof app.getHostContext>) {
  if (!ctx) return;
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

function stopPoll() {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer);
    pollTimer = null;
  }
}

async function refreshState() {
  busy = true;
  render();
  try {
    const res = await app.callServerTool({ name: 'wb_state', arguments: {} });
    const data = parseResultPayload(res);
    if (data && 'core' in data) {
      state = data as unknown as WorkbenchState;
      notice = '';
    }
  } catch (err) {
    notice = `刷新状态失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    busy = false;
    render();
  }
}

async function pollJob(jobId: string, label: string) {
  stopPoll();
  try {
    const res = await app.callServerTool({ name: 'job_status', arguments: { job_id: jobId } });
    const data = parseResultPayload(res);
    if (data) {
      const jobState = String(data.state || 'running');
      const tail = String(data.stdout_tail || data.stderr_tail || data.error || '');
      job = { jobId, label, state: jobState, log: tail || `任务状态: ${jobState}` };
      render();
      if (jobState === 'running' || jobState === 'cancelling' || jobState === 'timing_out') {
        pollTimer = window.setTimeout(() => void pollJob(jobId, label), 1200);
        return;
      }
      await refreshState();
    }
  } catch (err) {
    job = { jobId, label, state: 'failed', log: String(err) };
    render();
  }
}

async function startInstall(kind: 'workbench' | 'tier' | 'extension', itemId: string, label: string) {
  busy = true;
  notice = '';
  render();
  try {
    const res = await app.callServerTool({
      name: 'wb_install',
      arguments: {
        kind,
        item_id: itemId,
        skip_runtime: false,
        hf_mirror: Boolean(state?.settings?.hf_mirror),
      },
    });
    const data = parseResultPayload(res);
    const jobId = data?.job_id ? String(data.job_id) : '';
    if (!jobId) {
      notice = String(data?.error || '未能启动安装任务');
      busy = false;
      render();
      return;
    }
    job = { jobId, label, state: String(data?.state || 'running'), log: '任务已启动，正在下载与配置...' };
    busy = false;
    render();
    await pollJob(jobId, label);
  } catch (err) {
    notice = `安装启动失败: ${err instanceof Error ? err.message : String(err)}`;
    busy = false;
    render();
  }
}

async function runUninstall(extId: string, label: string) {
  busy = true;
  notice = '';
  render();
  try {
    const res = await app.callServerTool({ name: 'wb_uninstall', arguments: { item_id: extId } });
    const data = parseResultPayload(res);
    if (data && 'error' in data && data.error) notice = String(data.error);
    else {
      job = { jobId: '-', label: `移除 ${label}`, state: 'succeeded', log: JSON.stringify(data, null, 2) };
      await refreshState();
    }
  } catch (err) {
    notice = `移除失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    busy = false;
    render();
  }
}

async function saveNetworkSettings(proxyValue: string, hfMirrorValue: boolean, closeDrawer: boolean) {
  busy = true;
  notice = '';
  render();
  try {
    const res = await app.callServerTool({
      name: 'wb_settings',
      arguments: { proxy: proxyValue.trim(), hf_mirror: hfMirrorValue },
    });
    const data = parseResultPayload(res);
    if (data && 'error' in data && data.error) notice = String(data.error);
    else {
      if (closeDrawer) settingsOpen = false;
      await refreshState();
    }
  } catch (err) {
    notice = `保存设置失败: ${err instanceof Error ? err.message : String(err)}`;
  } finally {
    busy = false;
    render();
  }
}

function renderTiers(s: WorkbenchState): HTMLElement {
  const grid = el('div', { className: 'grid-2' });
  for (const t of (s.tiers || [])) {
    const badge = t.ready
      ? el('span', { className: 'badge ok' }, '已装齐')
      : el('span', { className: 'badge' }, `${t.installed_count}/${t.total_count}`);
    const btn = t.ready
      ? el('button', { disabled: busy, onclick: () => void startInstall('tier', t.id, t.display_name) }, '修复')
      : el('button', { className: 'primary', disabled: busy, onclick: () => void startInstall('tier', t.id, t.display_name) }, '一步装齐');

    grid.append(
      el(
        'div',
        { className: 'card' },
        el(
          'div',
          { className: 'card-top' },
          el(
            'div',
            { className: 'card-title-row' },
            el('span', { className: 'card-title' }, t.display_name),
            badge,
          ),
          el('p', { className: 'card-desc' }, t.description),
        ),
        el('div', { className: 'card-foot' }, el('span', { className: 'card-desc' }, t.approx_size), btn),
      ),
    );
  }
  return grid;
}

function renderAddons(s: WorkbenchState): HTMLElement {
  const grid = el('div', { className: 'grid-3' });
  const addons = s.extensions.filter((ext) => ext.id !== 'hyperframes');
  for (const ext of addons) {
    const isReady = Boolean(ext.runtime_ready);
    const badge = isReady ? el('span', { className: 'badge ok' }, '已就绪') : el('span', { className: 'badge' }, '未安装');
    const btns = el('div', { className: 'actions' });
    if (isReady) {
      btns.append(el('button', { disabled: busy, onclick: () => void startInstall('extension', ext.id, ext.display_name) }, '同步'));
    } else {
      btns.append(
        el(
          'button',
          {
            className: 'primary',
            disabled: busy || ext.supported_on_current_platform === false,
            onclick: () => void startInstall('extension', ext.id, ext.display_name),
          },
          '一键安装',
        ),
      );
    }
    if (ext.installed && ext.managed) {
      btns.append(el('button', { className: 'danger', disabled: busy, onclick: () => void runUninstall(ext.id, ext.display_name) }, '卸载'));
    }
    grid.append(
      el(
        'div',
        { className: 'card' },
        el(
          'div',
          { className: 'card-top' },
          el(
            'div',
            { className: 'card-title-row' },
            el('span', { className: 'card-title' }, ext.display_name),
            badge,
          ),
          el('p', { className: 'card-desc' }, ext.description),
        ),
        el('div', { className: 'card-foot' }, el('span', undefined), btns),
      ),
    );
  }
  return grid;
}

function render() {
  const root = document.getElementById('root');
  if (!root) return;
  root.replaceChildren();

  const shell = el('div', { className: 'shell' });
  const coreBadge = state?.core?.ready ? el('span', { className: 'badge ok' }, '已就绪') : el('span', { className: 'badge warn' }, '待检查');
  const release = state?.core?.release;
  const hasUpdate = release?.status === 'update_available';
  const updateBadge = hasUpdate
    ? el('span', { className: 'badge warn' }, release?.latest_tag ? `有新版 ${release.latest_tag}` : '有新版')
    : undefined;
  const hfQuick = el('input', {
    type: 'checkbox',
    disabled: busy,
    onchange: () => void saveNetworkSettings(state?.settings?.proxy || '', hfQuick.checked, false),
  }) as HTMLInputElement;
  hfQuick.checked = Boolean(state?.settings?.hf_mirror);

  shell.append(
    el(
      'div',
      { className: 'header' },
      el(
        'div',
        { className: 'brand' },
        el('h1', undefined, 'OpenEdit 视频工作台'),
        coreBadge,
        updateBadge,
      ),
      el(
        'div',
        { className: 'actions' },
        el('label', { className: 'mirror-toggle' }, hfQuick, '国内镜像'),
        el('button', { disabled: busy, onclick: () => { settingsOpen = !settingsOpen; render(); } }, '代理'),
        el('button', { ...(hasUpdate ? { className: 'primary' } : {}), disabled: busy, onclick: () => void startInstall('workbench', 'core', '更新工作台') }, '更新'),
        el('button', { disabled: busy, onclick: () => void refreshState() }, busy ? '处理中...' : '刷新'),
      ),
    ),
  );

  const settingsBox = el('div', { className: 'settings-panel', hidden: !settingsOpen });
  const proxyInput = el('input', { type: 'text', placeholder: 'http://127.0.0.1:7897' }) as HTMLInputElement;
  proxyInput.value = state?.settings?.proxy || '';
  settingsBox.append(
    el('label', undefined, '本地代理:', proxyInput),
    el('button', { className: 'primary', disabled: busy, onclick: () => void saveNetworkSettings(proxyInput.value, hfQuick.checked, true) }, '保存'),
  );
  shell.append(settingsBox);
  shell.append(el('div', { className: 'banner', hidden: !notice }, notice));

  if (job) {
    shell.append(
      el(
        'div',
        { className: 'job-drawer' },
        el(
          'div',
          { className: 'job-head' },
          el('strong', undefined, `${job.label} · ${job.state}`),
          el('button', { onclick: () => { stopPoll(); job = null; render(); } }, '收起日志'),
        ),
        el('pre', { className: 'log' }, job.log),
      ),
    );
  }

  if (!state) {
    shell.append(el('div', { className: 'card' }, '正在加载工作台状态...'));
  } else {
    shell.append(
      el(
        'div',
        undefined,
        el('div', { className: 'section-title' }, '选择档位'),
        renderTiers(state),
      ),
      el(
        'div',
        undefined,
        el('div', { className: 'section-title' }, '可选扩展'),
        renderAddons(state),
      ),
    );
  }

  root.append(shell);
}

app.ontoolinput = () => {
  render();
};

app.ontoolresult = (result) => {
  const payload = parseResultPayload(result);
  if (payload && 'core' in payload) {
    state = payload as unknown as WorkbenchState;
    notice = '';
  }
  render();
};

app.onhostcontextchanged = (ctx) => {
  applyContextTheme(ctx);
};

async function init() {
  render();
  await app.connect();
  applyContextTheme(app.getHostContext());
  if (!state) {
    await refreshState();
  }
}

void init();
