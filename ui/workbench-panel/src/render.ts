import type {
  ActiveTab,
  CloudProfile,
  ComputeMode,
  JobView,
  ModelsCacheMode,
  WorkbenchHostBridge,
  WorkbenchState,
} from './types';

export interface RenderContext {
  state: WorkbenchState | null;
  activeTab: ActiveTab;
  settingsOpen: boolean;
  busy: boolean;
  savingSettings: boolean;
  refreshingState: boolean;
  refreshingColab: boolean;
  refreshingFlow: boolean;
  notice: string;
  job: JobView | null;
  onTabChange: (tab: ActiveTab) => void;
  onToggleSettings: () => void;
  onDismissJob: () => void;
  bridge: WorkbenchHostBridge;
}

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs?: Record<string, string | boolean | ((ev: Event) => void)> | null,
  ...children: Array<Node | string | null | undefined>
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'className' && typeof v === 'string') {
        node.className = v;
      } else if (k === 'onclick' && typeof v === 'function') {
        node.onclick = v as (ev: MouseEvent) => void;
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

function svgIcon(pathD: string): SVGSVGElement {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('width', '15');
  svg.setAttribute('height', '15');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.6');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  const p = document.createElementNS(ns, 'path');
  p.setAttribute('d', pathD);
  svg.append(p);
  return svg;
}

const ICON_CLOUD = 'M6.5 19h11a4.5 4.5 0 0 0 .9-8.9A5.5 5.5 0 0 0 7.7 8.4 4 4 0 0 0 6.5 19Z';
const ICON_SPARK = 'M12 3l2.1 5.9L20 11l-5.9 2.1L12 19l-2.1-5.9L4 11l5.9-2.1L12 3Z';

function formatBytes(bytes: number | null | undefined): string {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return '--';
  const tb = 1024 ** 4;
  const gb = 1024 ** 3;
  const mb = 1024 ** 2;
  if (bytes >= tb) {
    const val = bytes / tb;
    return `${val >= 10 ? val.toFixed(0) : val.toFixed(1)} TB`;
  }
  if (bytes >= gb) return `${(bytes / gb).toFixed(1)} GB`;
  return `${Math.max(1, Math.round(bytes / mb))} MB`;
}

function formatNumber(n: number | null | undefined, decimals = 0): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '--';
  return n.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function formatSyncTime(iso: string | null | undefined): string {
  if (!iso) return '未实时同步';
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return '已缓存';
  const diffSec = Math.max(0, Math.round((Date.now() - ms) / 1000));
  if (diffSec < 60) return '刚刚同步';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)} 小时前`;
  return `${Math.floor(diffSec / 86400)} 天前`;
}

function renderModeStrip(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const mode = (s.settings?.compute_mode || 'local') as ComputeMode;
  const prof = (s.settings?.cloud_profile || 'l4-24g') as CloudProfile;
  const disabled = ctx.busy || ctx.savingSettings;

  const modes: Array<{ id: ComputeMode; label: string }> = [
    { id: 'cloud_thin', label: '轻薄本云端' },
    { id: 'hybrid', label: '双源混合' },
    { id: 'local', label: '仅本机' },
  ];
  const modeGroup = el('div', { className: 'seg-group', role: 'group', 'aria-label': '算力模式' });
  for (const m of modes) {
    modeGroup.append(
      el(
        'button',
        {
          className: `seg-btn${mode === m.id ? ' active' : ''}`,
          disabled,
          onclick: () => {
            if (mode !== m.id) void ctx.bridge.saveSettings({ compute_mode: m.id }, false);
          },
        },
        m.label,
      ),
    );
  }

  const strip = el(
    'div',
    { className: 'mode-strip' },
    el('div', { className: 'mode-field' }, el('span', { className: 'mode-label' }, '算力模式'), modeGroup),
  );

  if (mode !== 'local') {
    const profiles: Array<{ id: CloudProfile; label: string }> = [
      { id: 'l4-24g', label: 'L4 24G' },
      { id: 'a100-80g', label: 'A100 80G' },
      { id: 't4-16g', label: 'T4 16G' },
    ];
    const profGroup = el('div', { className: 'seg-group', role: 'group', 'aria-label': '云端显卡' });
    for (const p of profiles) {
      profGroup.append(
        el(
          'button',
          {
            className: `seg-btn${prof === p.id ? ' active' : ''}`,
            disabled,
            onclick: () => {
              if (prof !== p.id) void ctx.bridge.saveSettings({ cloud_profile: p.id }, false);
            },
          },
          p.label,
        ),
      );
    }
    strip.append(el('div', { className: 'mode-field' }, el('span', { className: 'mode-label' }, '云端显卡'), profGroup));
  }

  return strip;
}

function renderColabCard(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const colab = s.accounts?.colab;
  const colabExt = s.extensions.find((e) => e.id === 'colab');
  const pSess = colab?.persistent_session || colabExt?.cloud_status?.persistent_session || s.cloud?.persistent_session;
  const activeCount = colab?.active_assignments ?? colabExt?.cloud_status?.active_assignments ?? s.cloud?.live?.active_assignments;
  const isRunning = Boolean(pSess) || (typeof activeCount === 'number' && activeCount > 0);
  const authenticated = Boolean(colab?.authenticated);
  const cliInstalled = Boolean(colab?.cli_installed || colabExt?.runtime_ready);
  const ready = Boolean(cliInstalled && authenticated && (colab?.drive_mounted || colabExt?.cloud_ready));

  let statusBadge: HTMLElement;
  if (!cliInstalled) {
    statusBadge = el('span', { className: 'badge' }, '未安装');
  } else if (!authenticated) {
    statusBadge = el('span', { className: 'badge warn' }, '待授权');
  } else if (pSess) {
    statusBadge = el('span', { className: 'badge warn' }, el('span', { className: 'status-dot pulse' }), `常驻计费中 · ${pSess.gpu || 'GPU'}`);
  } else if (typeof activeCount === 'number' && activeCount > 0) {
    statusBadge = el('span', { className: 'badge warn' }, el('span', { className: 'status-dot pulse' }), `运行中 ${activeCount} 台`);
  } else {
    statusBadge = el('span', { className: 'badge ok' }, el('span', { className: 'status-dot ok' }), '待机 · 0 实例');
  }

  const emailText = colab?.email || (authenticated ? '已登录 Google OAuth（点刷新读取邮箱）' : '尚未连接 Colab 账号');
  const subParts = [emailText];
  if (colab?.expires_in) subParts.push(`Token ${colab.expires_in}`);

  const balVal = colab?.balance;
  const instVal = isRunning ? (typeof activeCount === 'number' ? String(Math.max(1, activeCount)) : '1') : (typeof activeCount === 'number' ? String(activeCount) : '0');
  const instHint = pSess
    ? `${pSess.gpu || 'GPU'} 常驻复用`
    : (typeof colab?.usage_rate_per_hr === 'number' && colab.usage_rate_per_hr > 0
      ? `${colab.usage_rate_per_hr.toFixed(2)}/hr`
      : '0.00/hr 未计费');

  const driveTotal = formatBytes(colab?.drive_total_bytes);
  const driveHint = colab?.drive_total_bytes
    ? `已用 ${formatBytes(colab.drive_used_bytes)}`
    : (colab?.drive_path ? colab.drive_path : (colab?.drive_mounted ? 'G 盘已就绪' : '按需连接 Drive API'));

  const metrics = el(
    'div',
    { className: 'metrics-row' },
    el(
      'div',
      { className: 'metric' },
      el('span', { className: 'metric-label' }, '算力余额'),
      el('span', { className: 'metric-val' }, balVal != null ? formatNumber(balVal, 2) : '--'),
      el('span', { className: 'metric-hint' }, 'Compute Units'),
    ),
    el(
      'div',
      { className: 'metric' },
      el('span', { className: 'metric-label' }, '活动实例'),
      el('span', { className: 'metric-val' }, instVal),
      el('span', { className: 'metric-hint', title: instHint }, instHint),
    ),
    el(
      'div',
      { className: 'metric' },
      el('span', { className: 'metric-label' }, 'Google Drive'),
      el('span', { className: 'metric-val' }, driveTotal),
      el('span', { className: 'metric-hint', title: driveHint }, driveHint),
    ),
  );

  const l1Checks = s.cloud?.layer1?.checks;
  const manifestPresent = Boolean(s.cloud?.layer2?.present);
  const needsBootstrap = !ready || !manifestPresent;
  let onboardBox: HTMLElement | null = null;
  if (needsBootstrap && l1Checks) {
    const pills: Array<[string, boolean]> = [
      ['Colab CLI', Boolean(l1Checks.colab_cli)],
      ['Colab 授权', Boolean(l1Checks.colab_auth)],
      ['rclone', Boolean(l1Checks.rclone_cli)],
      ['Drive 授权', Boolean(l1Checks.rclone_remote)],
      ['云盘清单', manifestPresent],
    ];
    const hintParts: string[] = [];
    if (l1Checks.colab_cli && !l1Checks.colab_auth) hintParts.push('终端运行 `colab usage` 授权');
    if (l1Checks.rclone_cli && !l1Checks.rclone_remote) hintParts.push('终端运行 `rclone config create gdrive drive scope=drive` 授权');
    onboardBox = el(
      'div',
      { className: 'onboard-strip' },
      el(
        'div',
        { className: 'onboard-pills' },
        ...pills.map(([lbl, ok]) => el('span', { className: `badge${ok ? ' ok' : ' warn'}` }, `${lbl} ${ok ? '✓' : '·'}`)),
      ),
      hintParts.length > 0 ? el('div', { className: 'onboard-hint' }, hintParts.join('；')) : null,
    );
  }

  const actions = el('div', { className: 'actions' });
  actions.append(
    el(
      'button',
      {
        disabled: ctx.busy || ctx.refreshingColab,
        onclick: () => void ctx.bridge.refreshAccounts('colab'),
      },
      ctx.refreshingColab ? el('span', { className: 'spin' }) : null,
      ctx.refreshingColab ? '核验中...' : '刷新余额',
    ),
  );

  if (needsBootstrap) {
    actions.append(
      el(
        'button',
        {
          className: !cliInstalled || !ready ? 'primary' : '',
          disabled: ctx.busy,
          onclick: () => void ctx.bridge.bootstrapCloud(),
        },
        '一键初始化云端',
      ),
    );
  }

  if (!cliInstalled) {
    actions.append(
      el(
        'button',
        {
          className: 'primary',
          disabled: ctx.busy,
          onclick: () => void ctx.bridge.startInstall('extension', 'colab', 'Colab Cloud GPU'),
        },
        '安装扩展',
      ),
    );
  } else if (isRunning) {
    actions.append(
      el(
        'button',
        {
          className: 'danger',
          disabled: ctx.busy,
          onclick: () => void ctx.bridge.stopAllCloud(),
        },
        '关机停表',
      ),
    );
  } else if (ready || authenticated) {
    actions.append(
      el(
        'button',
        {
          className: 'primary',
          disabled: ctx.busy,
          onclick: () => void ctx.bridge.startPersistentCloud(),
        },
        '开启常驻机',
      ),
    );
  }

  return el(
    'section',
    { className: `acct-card${isRunning ? ' is-live-billing' : ''}` },
    el(
      'div',
      { className: 'acct-top' },
      el(
        'div',
        { className: 'acct-head' },
        el(
          'div',
          { className: 'acct-identity' },
          el('div', { className: 'acct-icon' }, svgIcon(ICON_CLOUD)),
          el(
            'div',
            { className: 'acct-titles' },
            el('div', { className: 'acct-name-row' }, el('span', { className: 'acct-name' }, 'Google Colab')),
            el('span', { className: 'acct-sub', title: subParts.join(' · ') }, subParts.join(' · ')),
          ),
        ),
        statusBadge,
      ),
      metrics,
      onboardBox,
      colab?.error ? el('div', { className: 'card-inline-warn' }, colab.error) : null,
    ),
    el(
      'div',
      { className: 'acct-foot' },
      el('span', { className: 'sync-meta' }, formatSyncTime(colab?.checked_at)),
      actions,
    ),
  );
}

function renderFlowCard(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const flow = s.accounts?.flow;
  const gflowExt = s.extensions.find((e) => e.id === 'gflow');
  const cliInstalled = Boolean(flow?.cli_installed || gflowExt?.runtime_ready);
  const profiles = flow?.profiles || [];
  const totalCredits = flow?.total_credits;

  const badge = !cliInstalled
    ? el('span', { className: 'badge' }, '未安装')
    : (flow?.error
      ? el('span', { className: 'badge warn' }, '需注意')
      : (profiles.some((p) => p.authenticated || p.cookies_present)
        ? el('span', { className: 'badge ok' }, `${profiles.length || 1} 账号就绪`)
        : el('span', { className: 'badge warn' }, '待登录')));

  const cliText = cliInstalled
    ? `gflow ${flow?.cli_version || gflowExt?.version || ''} · 默认 ${flow?.default_profile || '未指定'}`
    : '未安装 Google Flow CLI';

  const hero = el(
    'div',
    { className: 'flow-hero' },
    el(
      'div',
      null,
      el('span', { className: 'metric-label' }, 'Flow 总可用积分'),
      el(
        'div',
        null,
        el('span', { className: 'flow-hero-val' }, totalCredits != null ? formatNumber(totalCredits) : '--'),
        el('span', { className: 'flow-hero-unit' }, totalCredits != null ? 'Credits' : '点右侧刷新积分'),
      ),
    ),
    el(
      'span',
      { className: 'badge' },
      profiles.length > 0 ? `${profiles.length} 个 Profile` : '无本地账号',
    ),
  );

  const listNode = el('div', { className: 'profile-list' });
  if (profiles.length === 0) {
    listNode.append(
      el(
        'div',
        { className: 'profile-row' },
        el('span', { className: 'profile-email' }, cliInstalled ? '尚未检测到已保存的 Flow 账号' : '安装 gflow 后可管理多账号积分'),
        el('span', { className: 'profile-right muted' }, '--'),
      ),
    );
  } else {
    for (const p of profiles) {
      const label = p.email || p.profile;
      const rightText = typeof p.credits === 'number'
        ? `${formatNumber(p.credits)} 积分`
        : (p.cookies_present || p.authenticated ? '已登录 (未读积分)' : '未登录');
      listNode.append(
        el(
          'div',
          { className: 'profile-row' },
          el(
            'div',
            { className: 'profile-left' },
            el('span', { className: 'profile-email', title: `${p.profile} (${label})` }, label),
            el(
              'span',
              { className: `profile-tag${p.is_default ? ' default' : ''}` },
              p.is_default ? `${p.profile} · 默认` : p.profile,
            ),
          ),
          el('span', { className: `profile-right${typeof p.credits === 'number' ? '' : ' muted'}` }, rightText),
        ),
      );
    }
  }

  const actions = el('div', { className: 'actions' });
  if (cliInstalled) {
    actions.append(
      el(
        'button',
        {
          disabled: ctx.busy || ctx.refreshingFlow,
          onclick: () => void ctx.bridge.refreshAccounts('flow'),
        },
        ctx.refreshingFlow ? el('span', { className: 'spin' }) : null,
        ctx.refreshingFlow ? '读取积分中 (~20s)...' : '刷新积分',
      ),
    );
  } else {
    actions.append(
      el(
        'button',
        {
          className: 'primary',
          disabled: ctx.busy,
          onclick: () => void ctx.bridge.startInstall('extension', 'gflow', 'Google Flow (gflow)'),
        },
        '一键安装 gflow',
      ),
    );
  }

  return el(
    'section',
    { className: 'acct-card' },
    el(
      'div',
      { className: 'acct-top' },
      el(
        'div',
        { className: 'acct-head' },
        el(
          'div',
          { className: 'acct-identity' },
          el('div', { className: 'acct-icon' }, svgIcon(ICON_SPARK)),
          el(
            'div',
            { className: 'acct-titles' },
            el('div', { className: 'acct-name-row' }, el('span', { className: 'acct-name' }, 'Google Flow')),
            el('span', { className: 'acct-sub', title: cliText }, cliText),
          ),
        ),
        badge,
      ),
      hero,
      listNode,
      flow?.error ? el('div', { className: 'card-inline-warn' }, flow.error) : null,
    ),
    el(
      'div',
      { className: 'acct-foot' },
      el('span', { className: 'sync-meta' }, ctx.refreshingFlow ? '正在独立查询，不阻塞其他操作' : formatSyncTime(flow?.checked_at)),
      actions,
    ),
  );
}

function shortBackendVer(name: string, ver: string | null | undefined): string {
  const shortName = name.startsWith('FFmpeg') ? 'FFmpeg' : name;
  const cleanVer = ver ? String(ver).split('-')[0].trim() : '';
  return cleanVer ? `${shortName} ${cleanVer}` : shortName;
}

function renderSummaryStrip(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const backends = s.core?.backends || [];
  const installedCount = backends.filter((b) => b.installed).length;
  const verText = backends.length > 0
    ? backends.filter((b) => b.installed).map((b) => shortBackendVer(b.name, b.version)).join(' · ')
    : (s.core?.ready ? '核心已就绪' : '待安装核心');

  const caps = Object.values(s.cloud?.capabilities || {});
  const cloudReadyCaps = caps.filter((c) => c?.cloud_ready).length;
  const cachedItems = Object.values(s.cloud?.layer2?.cached_models || {});
  const cachedTotalBytes = cachedItems.reduce((sum, item) => sum + (typeof item.total_bytes === 'number' ? item.total_bytes : 0), 0);
  const extsReady = s.extensions.filter((e) => e.id !== 'hyperframes' && e.runtime_ready).length;
  const extsTotal = s.extensions.filter((e) => e.id !== 'hyperframes').length;

  return el(
    'div',
    { className: 'summary-strip' },
    el(
      'div',
      { className: 'summary-items' },
      el('span', null, el('span', { className: 'summary-strong' }, `核心 (${installedCount}/${backends.length || 3})`), `: ${verText}`),
      caps.length > 0 ? el('span', null, el('span', { className: 'summary-strong' }, '云端模型'), `: ${cloudReadyCaps}/${caps.length}`) : null,
      cachedItems.length > 0 ? el('span', null, el('span', { className: 'summary-strong' }, '云盘缓存'), `: ${cachedItems.length} 项 (${formatBytes(cachedTotalBytes)})`) : null,
      el('span', null, el('span', { className: 'summary-strong' }, '扩展'), `: ${extsReady}/${extsTotal}`),
    ),
    el(
      'button',
      {
        className: 'link-btn',
        onclick: () => ctx.onTabChange('setup'),
      },
      '管理安装与组件 →',
    ),
  );
}

function renderSetupTab(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const wrap = el('div', { className: 'setup-stack' });
  const computeMode = s.settings?.compute_mode || 'local';
  const release = s.core?.release;
  const hasUpdate = release?.status === 'update_available';

  // Tiers list (compact rows)
  const tierRows = el('div', { className: 'row-list' });
  for (const t of (s.tiers || [])) {
    let badge: HTMLElement;
    let btn: HTMLElement;
    if (t.id === 'cloud-gpu') {
      const active = computeMode === 'cloud_thin';
      badge = t.ready
        ? el('span', { className: 'badge ok' }, active ? '当前使用中' : '云端就绪')
        : el('span', { className: 'badge warn' }, `${t.installed_count}/${t.total_count}`);
      if (t.ready && !active) {
        btn = el('button', { className: 'primary', disabled: ctx.busy, onclick: () => void ctx.bridge.saveSettings({ compute_mode: 'cloud_thin' }, false) }, '切换此档');
      } else if (t.ready) {
        btn = el('button', { disabled: ctx.busy || ctx.refreshingColab, onclick: () => void ctx.bridge.refreshAccounts('colab') }, '实时核验');
      } else {
        btn = el('button', { className: 'primary', disabled: ctx.busy, onclick: () => void ctx.bridge.startInstall('tier', t.id, t.display_name) }, '启用云端档');
      }
    } else if (computeMode === 'cloud_thin' && t.cloud_covered) {
      badge = el('span', { className: 'badge ok' }, t.status_label || '云端接管');
      btn = el('button', { disabled: ctx.busy, onclick: () => void ctx.bridge.startInstall('tier', t.id, t.display_name) }, t.ready ? '修复本机' : '仍装本机');
    } else {
      badge = t.ready
        ? el('span', { className: 'badge ok' }, t.status_label || '已装齐')
        : el('span', { className: 'badge' }, `${t.installed_count}/${t.total_count}`);
      btn = el(
        'button',
        { ...(t.ready ? {} : { className: 'primary' }), disabled: ctx.busy, onclick: () => void ctx.bridge.startInstall('tier', t.id, t.display_name) },
        t.ready ? '修复' : '一步装齐',
      );
    }

    tierRows.append(
      el(
        'div',
        { className: 'row-item' },
        el(
          'div',
          { className: 'row-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, t.display_name), badge, el('span', { className: 'row-size' }, t.approx_size)),
          el('p', { className: 'row-desc' }, t.description),
        ),
        btn,
      ),
    );
  }

  wrap.append(
    el(
      'div',
      { className: 'section-card' },
      el(
        'div',
        { className: 'section-head' },
        el('h2', { className: 'section-title' }, `工作台算力与安装档位（v${s.core?.version || '?'}）`),
        el(
          'button',
          {
            ...(hasUpdate ? { className: 'primary' } : {}),
            disabled: ctx.busy,
            onclick: () => void ctx.bridge.startInstall('workbench', 'core', '更新工作台'),
          },
          hasUpdate ? `更新至 ${release?.latest_tag || '新版'}` : '更新工作台插件',
        ),
      ),
      tierRows,
    ),
  );

  // Extensions grid
  const extGrid = el('div', { className: 'ext-grid' });
  for (const ext of s.extensions.filter((e) => e.id !== 'hyperframes')) {
    const isColab = ext.id === 'colab';
    const isReady = isColab ? Boolean(ext.cloud_ready ?? ext.runtime_ready) : Boolean(ext.runtime_ready);
    const badge = isReady
      ? el('span', { className: 'badge ok' }, '已就绪')
      : el('span', { className: 'badge' }, ext.runtime_ready ? '待配置' : '未安装');

    const btns = el('div', { className: 'actions' });
    if (ext.runtime_ready) {
      btns.append(el('button', { disabled: ctx.busy, onclick: () => void ctx.bridge.startInstall('extension', ext.id, ext.display_name) }, '同步插件'));
    } else {
      btns.append(
        el(
          'button',
          {
            className: 'primary',
            disabled: ctx.busy || ext.supported_on_current_platform === false,
            onclick: () => void ctx.bridge.startInstall('extension', ext.id, ext.display_name),
          },
          '一键安装',
        ),
      );
    }
    if (ext.installed && ext.managed) {
      btns.append(el('button', { className: 'danger', disabled: ctx.busy, onclick: () => void ctx.bridge.uninstallExtension(ext.id, ext.display_name) }, '卸载'));
    }

    extGrid.append(
      el(
        'div',
        { className: 'ext-card' },
        el(
          'div',
          null,
          el('div', { className: 'row-title-line', style: 'justify-content:space-between' }, el('span', { className: 'row-title' }, ext.display_name), badge),
          el('p', { className: 'row-desc', style: 'margin-top:4px' }, ext.description),
        ),
        btns,
      ),
    );
  }

  wrap.append(
    el(
      'div',
      { className: 'section-card' },
      el('div', { className: 'section-head' }, el('h2', { className: 'section-title' }, '可选能力扩展')),
      extGrid,
    ),
  );

  // Google Drive Lazy-Cached Models Card
  const cachedModels = Object.values(s.cloud?.layer2?.cached_models || {});
  const cachedTotalBytes = cachedModels.reduce((acc, m) => acc + (typeof m.total_bytes === 'number' ? m.total_bytes : 0), 0);
  const cacheRows = el('div', { className: 'row-list' });
  if (cachedModels.length === 0) {
    cacheRows.append(
      el('div', { className: 'row-item' }, el('p', { className: 'row-desc' }, '云盘 OpenEditCloud/models/ 暂无已缓存的大模型权重（首次运行任务会自动写入云端仓库，不占本机硬盘）。')),
    );
  } else {
    for (const cm of cachedModels) {
      cacheRows.append(
        el(
          'div',
          { className: 'row-item' },
          el(
            'div',
            { className: 'row-main' },
            el(
              'div',
              { className: 'row-title-line' },
              el('span', { className: 'row-title' }, cm.cache_key),
              el('span', { className: `badge${cm.present_in_drive !== false ? ' ok' : ''}` }, cm.present_in_drive !== false ? '云盘已就绪' : '仅清单记录'),
              el('span', { className: 'row-size' }, `${formatBytes(cm.total_bytes)} · ${cm.file_count ?? '--'} 文件`),
            ),
            el('p', { className: 'row-desc' }, cm.source_repo ? `来源: ${cm.source_repo}` : '云端共享权重缓存'),
          ),
          el(
            'button',
            {
              className: 'danger',
              disabled: ctx.busy,
              onclick: () => void ctx.bridge.cleanCachedModels({ key: cm.cache_key }),
            },
            '清理',
          ),
        ),
      );
    }
  }
  wrap.append(
    el(
      'div',
      { className: 'section-card' },
      el(
        'div',
        { className: 'section-head' },
        el('h2', { className: 'section-title' }, `Google Drive 云盘模型缓存（${cachedModels.length} 项 · ${formatBytes(cachedTotalBytes)}）`),
        el(
          'div',
          { className: 'actions' },
          el('button', { disabled: ctx.busy, onclick: () => void ctx.bridge.bootstrapCloud() }, '初始化/同步云端'),
          cachedModels.length > 0
            ? el('button', { className: 'danger', disabled: ctx.busy, onclick: () => void ctx.bridge.cleanCachedModels({ all: true }) }, '清空缓存')
            : null,
        ),
      ),
      cacheRows,
    ),
  );

  // Collapsible local components
  const comps = s.components || [];
  if (comps.length > 0) {
    const installed = comps.filter((c) => c.installed).length;
    const compTable = el('div', { className: 'comp-table' });
    for (const c of comps) {
      compTable.append(
        el(
          'div',
          { className: 'comp-row' },
          el(
            'div',
            { className: 'row-title-line' },
            el('span', { className: 'row-title' }, c.id),
            el('span', { className: `badge${c.installed ? ' ok' : ''}` }, c.installed ? '已安装' : '未安装'),
            el('span', { className: 'row-size' }, `${c.tier} · ${c.size_mb} MB · ${c.license}`),
          ),
          el('span', { className: 'row-desc' }, c.description),
        ),
      );
    }
    const details = el(
      'details',
      { className: 'comp-details' },
      el('summary', null, `底层开源组件清单（本机已检出 ${installed}/${comps.length} 项）`),
      compTable,
    );
    wrap.append(details);
  }

  return wrap;
}

export function renderWorkbench(root: HTMLElement, ctx: RenderContext): void {
  root.replaceChildren();
  const s = ctx.state;
  const cMode = (s?.settings?.compute_mode || 'local') as ComputeMode;
  const release = s?.core?.release;
  const hasUpdate = release?.status === 'update_available';

  const tabOverviewBtn = el(
    'button',
    {
      className: `seg-btn${ctx.activeTab === 'overview' ? ' active' : ''}`,
      onclick: () => ctx.onTabChange('overview'),
    },
    '工作台',
  );
  const tabSetupBtn = el(
    'button',
    {
      className: `seg-btn${ctx.activeTab === 'setup' ? ' active' : ''}`,
      onclick: () => ctx.onTabChange('setup'),
    },
    '环境与安装',
    hasUpdate ? el('span', { className: 'update-pip', title: '发现新版本' }) : null,
  );

  const coreReady = Boolean(s?.core?.ready);
  const topbar = el(
    'header',
    { className: 'topbar' },
    el(
      'div',
      { className: 'brand-wrap' },
      el('span', { className: `status-dot ${coreReady ? 'ok' : (s ? 'warn' : '')}`, title: coreReady ? '核心引擎就绪' : '待检测' }),
      el('h1', null, 'OpenEdit 视频工作台'),
      cMode !== 'local' ? el('span', { className: 'badge ok' }, cMode === 'cloud_thin' ? '轻薄本云端' : '双源混合') : null,
    ),
    el(
      'div',
      { className: 'topbar-right' },
      el('div', { className: 'seg-group', role: 'tablist', 'aria-label': '工作台视图' }, tabOverviewBtn, tabSetupBtn),
      el(
        'button',
        {
          className: ctx.settingsOpen ? 'primary' : 'ghost',
          onclick: () => ctx.onToggleSettings(),
        },
        '设置',
      ),
      el(
        'button',
        {
          disabled: ctx.busy || ctx.refreshingState,
          onclick: () => void ctx.bridge.refreshState({ force: true }),
        },
        ctx.refreshingState ? el('span', { className: 'spin' }) : null,
        ctx.refreshingState ? '刷新中' : '刷新',
      ),
    ),
  );

  const shell = el('main', { className: 'shell' }, topbar);

  // Collapsible Settings Panel
  const settingsBox = el('section', { className: 'settings-panel', hidden: !ctx.settingsOpen });
  const driveInput = el('input', { type: 'text', placeholder: 'G:\\我的云端硬盘\\OpenEditCloud' }) as HTMLInputElement;
  driveInput.value = s?.settings?.cloud_drive_dir || '';
  const proxyInput = el('input', { type: 'text', placeholder: 'http://127.0.0.1:7897' }) as HTMLInputElement;
  proxyInput.value = s?.settings?.proxy || '';
  const hfCheck = el('input', { type: 'checkbox', disabled: ctx.busy || ctx.savingSettings }) as HTMLInputElement;
  hfCheck.checked = Boolean(s?.settings?.hf_mirror);
  const commCheck = el('input', { type: 'checkbox', disabled: ctx.busy || ctx.savingSettings }) as HTMLInputElement;
  commCheck.checked = s?.settings?.commercial_only !== false;
  const cacheSelect = el('select', { disabled: ctx.busy || ctx.savingSettings }) as HTMLSelectElement;
  const cacheOpts: Array<[ModelsCacheMode, string]> = [
    ['auto', '自动 (优先 Drive 内网恢复，首次 HF 自动回写)'],
    ['drive_only', '仅限 Drive 云盘恢复 (离线防限速)'],
    ['hf_only', '仅走 HuggingFace 直拉 (跳过 Drive)'],
    ['refresh', '强制刷新覆盖 Drive 缓存'],
  ];
  for (const [val, lbl] of cacheOpts) {
    cacheSelect.append(el('option', { value: val }, lbl));
  }
  cacheSelect.value = (s?.settings?.models_cache || 'auto') as ModelsCacheMode;

  settingsBox.append(
    el('label', { className: 'field' }, el('span', null, 'Google Drive 工作目录'), driveInput),
    el('label', { className: 'field' }, el('span', null, '本地代理 (HTTP/SOCKS5)'), proxyInput),
    el('label', { className: 'field' }, el('span', null, '云端大模型缓存策略'), cacheSelect),
    el(
      'div',
      { className: 'settings-checks' },
      el('label', { className: 'check-label' }, hfCheck, '国内镜像 (hf-mirror)'),
      el('label', { className: 'check-label' }, commCheck, '仅限商用安全权重'),
    ),
    el(
      'div',
      { className: 'actions', style: 'justify-content:flex-end' },
      el(
        'button',
        {
          className: 'primary',
          disabled: ctx.busy || ctx.savingSettings,
          onclick: () => void ctx.bridge.saveSettings({
            cloud_drive_dir: driveInput.value,
            proxy: proxyInput.value,
            models_cache: cacheSelect.value as ModelsCacheMode,
            hf_mirror: hfCheck.checked,
            commercial_only: commCheck.checked,
          }, true),
        },
        '保存设置',
      ),
    ),
  );
  shell.append(settingsBox);

  const cloudWarn = (s?.cloud?.warnings || []).join('；');
  const bannerText = [ctx.notice, cloudWarn].filter(Boolean).join(' ｜ ');
  shell.append(el('div', { className: 'banner', hidden: !bannerText }, bannerText));

  if (ctx.job) {
    shell.append(
      el(
        'section',
        { className: 'job-drawer' },
        el(
          'div',
          { className: 'job-head' },
          el('strong', null, `${ctx.job.label} · ${ctx.job.state}`),
          el('button', { onclick: () => ctx.onDismissJob() }, '收起日志'),
        ),
        el('pre', { className: 'log' }, ctx.job.log),
      ),
    );
  }

  if (!s) {
    shell.append(el('div', { className: 'section-card' }, '正在准备视频工作台...'));
  } else if (ctx.activeTab === 'setup') {
    shell.append(renderSetupTab(s, ctx));
  } else {
    shell.append(
      renderModeStrip(s, ctx),
      el('div', { className: 'accounts-grid' }, renderColabCard(s, ctx), renderFlowCard(s, ctx)),
      renderSummaryStrip(s, ctx),
    );
  }

  root.append(shell);
}
