import { formatJobPresentation, humanizeErrorMessage } from './job-format';
import type {
  ActiveTab,
  CloudProfile,
  ComponentUpdateItem,
  ComponentUpdateItemStatus,
  ComponentUpdateReceipt,
  ComputeMode,
  EgoSitePreset,
  JobView,
  LoginProvider,
  ModelsCacheMode,
  SettingsUpdate,
  UpdateFeedback,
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
  refreshingLibtv: boolean;
  checkingUpdate: boolean;
  verifyingVersions: boolean;
  updatingWorkbench: boolean;
  updateFeedback: UpdateFeedback | null;
  notice: string;
  job: JobView | null;
  jobLogOpen: boolean;
  cancellingJob: boolean;
  onTabChange: (tab: ActiveTab) => void;
  onToggleSettings: () => void;
  onToggleJobLog: () => void;
  onCancelJob: () => void;
  onCloseJob: () => void;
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

function svgIcon(paths: string | string[], size = 15, extraClass = ''): SVGSVGElement {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('width', String(size));
  svg.setAttribute('height', String(size));
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.5');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  if (extraClass) svg.setAttribute('class', extraClass);
  const list = Array.isArray(paths) ? paths : [paths];
  for (const d of list) {
    const p = document.createElementNS(ns, 'path');
    p.setAttribute('d', d);
    svg.append(p);
  }
  return svg;
}

const ICON_CLOUD = 'M6.5 19h11a4.5 4.5 0 0 0 .9-8.9A5.5 5.5 0 0 0 7.7 8.4 4 4 0 0 0 6.5 19Z';
const ICON_SPARK = 'M12 3l2.1 5.9L20 11l-5.9 2.1L12 19l-2.1-5.9L4 11l5.9-2.1L12 3Z';
const ICON_CLAPPER = [
  'M3 7h18v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z',
  'M3 7l3-4h4l-2 4',
  'M12 3h4l-2 4',
  'M10 11l5 3-5 3v-6Z',
];
const ICON_SETTINGS = [
  'M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z',
  'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
];
const ICON_REFRESH = [
  'M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8',
  'M3 3v5h5',
  'M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16',
  'M16 16h5v5',
];
const ICON_ARROW_RIGHT = ['M5 12h14', 'm12 5 7 7-7 7'];
const ICON_CHEVRON_DOWN = 'm6 9 6 6 6-6';

function statusPhrase(text: string, tone: 'ok' | 'warn' | 'muted' = 'muted', pulse = false): HTMLElement {
  const dotClass = pulse ? 'status-dot pulse' : (tone === 'ok' ? 'status-dot ok' : (tone === 'warn' ? 'status-dot warn' : 'status-dot'));
  return el(
    'span',
    { className: `status-phrase${tone === 'warn' ? ' is-warn' : (tone === 'ok' ? ' is-ok' : '')}` },
    el('span', { className: dotClass }),
    text,
  );
}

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
    { id: 'local', label: '仅本机' },
    { id: 'hybrid', label: '双源混合' },
    { id: 'cloud_thin', label: '轻薄本云端' },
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

  let statusNode: HTMLElement;
  if (!cliInstalled) {
    statusNode = statusPhrase('未安装', 'muted');
  } else if (!authenticated) {
    statusNode = statusPhrase('待授权', 'warn');
  } else if (pSess) {
    statusNode = statusPhrase(`常驻计费中 · ${pSess.gpu || 'GPU'}`, 'warn', true);
  } else if (typeof activeCount === 'number' && activeCount > 0) {
    statusNode = statusPhrase(`运行中 ${activeCount} 台`, 'warn', true);
  } else {
    statusNode = statusPhrase('待机 · 0 实例', 'ok');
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

  let driveBar: HTMLElement | null = null;
  if (
    typeof colab?.drive_total_bytes === 'number'
    && colab.drive_total_bytes > 0
    && typeof colab.drive_used_bytes === 'number'
    && colab.drive_used_bytes >= 0
  ) {
    const rawPct = (colab.drive_used_bytes / colab.drive_total_bytes) * 100;
    const widthPct = colab.drive_used_bytes > 0 ? Math.min(100, Math.max(2, rawPct)) : 0;
    driveBar = el(
      'div',
      { className: 'drive-bar', role: 'progressbar', 'aria-label': 'Google Drive 已用空间', 'aria-valuenow': String(Math.round(rawPct)), 'aria-valuemin': '0', 'aria-valuemax': '100' },
      el('div', { className: 'drive-bar-fill', style: `width:${widthPct.toFixed(2)}%` }),
    );
  }

  const hero = el(
    'div',
    { className: 'hero-metric' },
    el('span', { className: 'metric-label' }, '算力余额'),
    el(
      'div',
      { className: 'hero-value-line' },
      el('span', { className: 'hero-val' }, balVal != null ? formatNumber(balVal, 2) : '--'),
      el('span', { className: 'hero-unit' }, 'Compute Units'),
    ),
  );

  const detailBand = el(
    'div',
    { className: 'detail-band' },
    el(
      'div',
      { className: 'sub-metrics' },
      el(
        'div',
        { className: 'sub-metric' },
        el('span', { className: 'metric-label' }, '活动实例'),
        el('span', { className: 'sub-val' }, instVal),
        el('span', { className: 'sub-hint', title: instHint }, instHint),
      ),
      el(
        'div',
        { className: 'sub-metric' },
        el('span', { className: 'metric-label' }, 'Google Drive'),
        el('span', { className: 'sub-val' }, driveTotal),
        el('span', { className: 'sub-hint', title: driveHint }, driveHint),
        driveBar,
      ),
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
  const jobRunning = ctx.job?.state === 'running' || ctx.job?.state === 'cancelling' || ctx.job?.state === 'timing_out';
  const taskBusy = ctx.busy || jobRunning;
  actions.append(
    el(
      'button',
      {
        ...(!cliInstalled ? { className: 'primary' } : {}),
        disabled: taskBusy,
        onclick: () => void ctx.bridge.startInstall('extension', 'colab', 'Colab Cloud GPU'),
      },
      cliInstalled ? '下载/更新' : '下载安装',
    ),
    el(
      'button',
      {
        disabled: ctx.busy,
        onclick: () => void ctx.bridge.launchLogin('colab', colabExt?.login_url || 'https://colab.research.google.com/'),
      },
      '登录',
    ),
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

  if (needsBootstrap && cliInstalled) {
    actions.append(
      el(
        'button',
        {
          className: !ready ? 'primary' : '',
          disabled: taskBusy,
          onclick: () => void ctx.bridge.bootstrapCloud(),
        },
        '一键初始化',
      ),
    );
  }

  if (cliInstalled && isRunning) {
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
  } else if (cliInstalled && (ready || authenticated)) {
    actions.append(
      el(
        'button',
        {
          className: 'primary',
          disabled: taskBusy,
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
          el('div', { className: 'acct-icon' }, svgIcon(ICON_CLOUD, 16)),
          el(
            'div',
            { className: 'acct-titles' },
            el('span', { className: 'acct-name' }, 'Google Colab'),
            el('span', { className: 'acct-sub', title: subParts.join(' · ') }, subParts.join(' · ')),
          ),
        ),
        statusNode,
      ),
      hero,
      detailBand,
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
  const egoInstalled = Boolean(flow?.ego_installed || gflowExt?.ego_installed);
  const egoCookies = Boolean(flow?.ego_cookies_present);
  const egoVer = flow?.ego_version || gflowExt?.ego_version || '';
  const egoDownloadUrl = flow?.ego_download_url || gflowExt?.download_url || 'https://lite.ego.app/';
  const cliInstalled = Boolean(flow?.cli_installed || gflowExt?.gflow_cli_installed);
  const profiles = flow?.profiles || [];
  const hasProfiles = profiles.length > 0;
  const totalCredits = flow?.total_credits;
  const hasCredits = totalCredits != null && (hasProfiles || totalCredits > 0);
  const hasAuthedProfiles = profiles.some((p) => p.authenticated || p.cookies_present);

  const statusNode = flow?.error
    ? statusPhrase('需注意', 'warn')
    : (egoInstalled && hasAuthedProfiles
      ? statusPhrase(`ego 就绪 · ${profiles.length} 账号`, 'ok')
      : (egoInstalled && egoCookies
        ? statusPhrase('ego 网页版就绪', 'ok')
        : (egoInstalled
          ? statusPhrase('待在 ego 登录', 'warn')
          : (cliInstalled
            ? statusPhrase('建议装 ego', 'warn')
            : statusPhrase('未安装 ego', 'muted')))));

  const subHead = egoInstalled
    ? `ego 网页版${egoVer ? ` ${egoVer}` : ''}${cliInstalled ? ` · gflow ${flow?.cli_version || ''}` : ' · flow.google.com'}`
    : `未安装 ego lite${cliInstalled ? ` · gflow ${flow?.cli_version || ''}` : ''}`;

  const heroValueNode = hasCredits
    ? el('span', { className: 'hero-val' }, formatNumber(totalCredits))
    : el('span', { className: 'hero-val is-text' }, egoInstalled ? 'ego 网页版' : '待装 ego');
  const heroUnitText = hasCredits
    ? 'Credits'
    : (egoInstalled
      ? (cliInstalled ? '点下方在 ego 打开 · 可绑 CLI 查积分' : '点下方在 ego 打开 · 可选装 CLI 查积分')
      : '满血生图/拆层/Veo 推荐用 ego 网页版');

  const hero = el(
    'div',
    { className: 'hero-metric' },
    el('span', { className: 'metric-label' }, hasCredits ? '总可用积分' : '网页版 / 可用积分'),
    el('div', { className: 'hero-value-line' }, heroValueNode, el('span', { className: 'hero-unit' }, heroUnitText)),
  );

  const subMetrics = el(
    'div',
    { className: 'sub-metrics' },
    el(
      'div',
      { className: 'sub-metric' },
      el('span', { className: 'metric-label' }, 'ego lite 网页版'),
      el('span', { className: 'sub-val' }, egoInstalled ? (egoCookies ? '已就绪' : '已安装') : '未安装'),
      el(
        'span',
        { className: 'sub-hint' },
        egoInstalled
          ? (egoCookies ? '已检测到本地登录会话' : '点「在 ego 登录」登录 flow.google.com')
          : '直接操作满血 Flow 网页版',
      ),
    ),
    el(
      'div',
      { className: 'sub-metric' },
      el('span', { className: 'metric-label' }, '积分查询 (gflow)'),
      el('span', { className: 'sub-val' }, hasProfiles ? `${profiles.length} 账号已绑定` : (cliInstalled ? '待绑定账号' : '未安装')),
      el(
        'span',
        { className: 'sub-hint' },
        hasProfiles
          ? `默认 ${flow?.default_profile || profiles[0]?.profile || ''}`
          : (cliInstalled ? '绑定后显示多账号实时积分' : '可选安装，用于实时查积分'),
      ),
      cliInstalled
        ? el(
            'button',
            {
              className: 'inline-link-btn',
              disabled: ctx.busy,
              onclick: () => void ctx.bridge.launchLogin('gflow-cli', gflowExt?.login_url || 'https://flow.google.com/'),
            },
            hasProfiles ? '绑定/切换 CLI 账号' : '绑定 CLI 查积分',
          )
        : null,
    ),
  );

  const detailBand = el('div', { className: 'detail-band' }, subMetrics);

  if (profiles.length > 0) {
    const listNode = el('div', { className: 'profile-list' });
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
              p.is_default ? '默认' : p.profile,
            ),
          ),
          el('span', { className: `profile-right${typeof p.credits === 'number' ? '' : ' muted'}` }, rightText),
        ),
      );
    }
    detailBand.append(listNode);
  }

  const actions = el('div', { className: 'actions' });
  const flowJobRunning = ctx.job?.state === 'running' || ctx.job?.state === 'cancelling' || ctx.job?.state === 'timing_out';
  if (!egoInstalled) {
    actions.append(
      el(
        'button',
        {
          className: 'primary',
          disabled: ctx.busy,
          onclick: () => ctx.bridge.openExternal(egoDownloadUrl),
        },
        '下载 ego',
      ),
    );
  } else {
    actions.append(
      el(
        'button',
        {
          disabled: ctx.busy || flowJobRunning,
          onclick: () => void ctx.bridge.startInstall('extension', 'gflow', 'Google Flow (查积分 CLI)'),
        },
        cliInstalled ? '更新 CLI' : '装查积分 CLI',
      ),
    );
  }
  actions.append(
    el(
      'button',
      {
        ...(egoInstalled && !egoCookies ? { className: 'primary' } : {}),
        disabled: ctx.busy,
        onclick: () => void ctx.bridge.launchLogin('gflow', gflowExt?.login_url || 'https://flow.google.com/'),
      },
      egoInstalled ? (egoCookies ? '在 ego 打开' : '在 ego 登录') : '网页登录',
    ),
    el(
      'button',
      {
        disabled: ctx.busy || ctx.refreshingFlow,
        onclick: () => void ctx.bridge.refreshAccounts('flow'),
      },
      ctx.refreshingFlow ? el('span', { className: 'spin' }) : null,
      ctx.refreshingFlow ? (cliInstalled ? '读取积分中 (~20s)...' : '刷新中...') : (cliInstalled ? '刷新积分' : '刷新状态'),
    ),
  );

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
          el('div', { className: 'acct-icon' }, svgIcon(ICON_SPARK, 16)),
          el(
            'div',
            { className: 'acct-titles' },
            el('span', { className: 'acct-name' }, 'Google Flow'),
            el('span', { className: 'acct-sub', title: subHead }, subHead),
          ),
        ),
        statusNode,
      ),
      hero,
      detailBand,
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

function renderLibtvCard(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const ltv = s.accounts?.libtv;
  const ltvExt = s.extensions.find((e) => e.id === 'libtv');
  const configured = Boolean(ltv?.configured || ltvExt?.configured);
  const pluginInstalled = Boolean(ltv?.plugin_installed || ltvExt?.installed);
  const authed = Boolean((ltv?.authenticated || ltvExt?.authenticated) && !ltv?.expired);
  const needsRefresh = Boolean(!authed && ltv?.has_refresh_token && ltv?.expired);
  const memberName = ltv?.member_name || null;

  const statusNode = !configured
    ? statusPhrase('未安装', 'muted')
    : (ltv?.error
      ? statusPhrase('需注意', 'warn')
      : (authed
        ? statusPhrase('已授权', 'ok')
        : (needsRefresh ? statusPhrase('令牌待续期', 'warn') : statusPhrase('待登录', 'warn'))));

  const subText = configured
    ? `Remote MCP · ${ltv?.config_source === 'global' ? '全局已接入' : '插件已接入'}${ltv?.nickname ? ` · ${ltv.nickname}` : ''}`
    : '未接入 LibTV Remote MCP';

  let heroVal = '未接入';
  let heroUnit = '点下载安装自动配置';
  if (memberName) {
    heroVal = memberName;
    heroUnit = ltv?.member_effective ? (needsRefresh ? '令牌待续期 · 点刷新' : 'VIP 生效中') : '会员状态';
  } else if (authed) {
    heroVal = '已授权';
    heroUnit = '点刷新读取会员权益';
  } else if (needsRefresh) {
    heroVal = '令牌待续期';
    heroUnit = '点刷新自动续期或重授';
  } else if (configured) {
    heroVal = '待登录';
    heroUnit = '点登录直接弹出 MCP 授权页';
  }

  const hero = el(
    'div',
    { className: 'hero-metric' },
    el('span', { className: 'metric-label' }, '当前权益'),
    el(
      'div',
      { className: 'hero-value-line' },
      el('span', { className: 'hero-val is-text' }, heroVal),
      el('span', { className: 'hero-unit' }, heroUnit),
    ),
  );

  const gwText = ltv?.gateway_ready === true
    ? '网关在线'
    : (ltv?.gateway_ready === false ? '网关不可达' : (configured ? '已配置' : '未配置'));
  const adm = ltv?.execution_admission;
  const admText = adm && adm.canvasRun && adm.agentStart
    ? '画布 · Agent 可用'
    : (ltv?.expires_in ? `Token ${ltv.expires_in}` : 'speech-2.8-hd · 视频');

  const detailBand = el(
    'div',
    { className: 'detail-band' },
    el(
      'div',
      { className: 'sub-metrics' },
      el(
        'div',
        { className: 'sub-metric' },
        el('span', { className: 'metric-label' }, 'Remote MCP'),
        el('span', { className: 'sub-val' }, gwText),
        el('span', { className: 'sub-hint', title: ltv?.mcp_url || 'https://mcp.liblib.tv/mcp' }, 'mcp.liblib.tv/mcp'),
      ),
      el(
        'div',
        { className: 'sub-metric' },
        el('span', { className: 'metric-label' }, '核心能力'),
        el('span', { className: 'sub-val' }, '0积分抽词 · 配音'),
        el('span', { className: 'sub-hint', title: admText }, admText),
      ),
    ),
  );

  const actions = el('div', { className: 'actions' });
  const libtvJobRunning = ctx.job?.state === 'running' || ctx.job?.state === 'cancelling' || ctx.job?.state === 'timing_out';
  actions.append(
    el(
      'button',
      {
        ...(!pluginInstalled && !configured ? { className: 'primary' } : {}),
        disabled: ctx.busy || libtvJobRunning,
        onclick: () => void ctx.bridge.startInstall('extension', 'libtv', 'LibTV (云端视频与配音)'),
      },
      pluginInstalled || configured ? '下载/更新' : '下载安装',
    ),
    el(
      'button',
      {
        disabled: ctx.busy,
        onclick: () => void ctx.bridge.launchLogin('libtv', ltvExt?.login_url || ltv?.login_url || 'https://www.liblib.tv/'),
      },
      '登录',
    ),
    el(
      'button',
      {
        disabled: ctx.busy || ctx.refreshingLibtv,
        onclick: () => void ctx.bridge.refreshAccounts('libtv'),
      },
      ctx.refreshingLibtv ? el('span', { className: 'spin' }) : null,
      ctx.refreshingLibtv ? '核验中...' : '刷新状态',
    ),
  );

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
          el('div', { className: 'acct-icon' }, svgIcon(ICON_CLAPPER, 16)),
          el(
            'div',
            { className: 'acct-titles' },
            el('span', { className: 'acct-name' }, 'LibTV'),
            el('span', { className: 'acct-sub', title: subText }, subText),
          ),
        ),
        statusNode,
      ),
      hero,
      detailBand,
      ltv?.error ? el('div', { className: 'card-inline-warn' }, ltv.error) : null,
    ),
    el(
      'div',
      { className: 'acct-foot' },
      el('span', { className: 'sync-meta' }, formatSyncTime(ltv?.checked_at)),
      actions,
    ),
  );
}

function shortBackendVer(name: string, ver: string | null | undefined): string {
  const shortName = name.startsWith('FFmpeg') ? 'FFmpeg' : name;
  const cleanVer = ver ? String(ver).split('-')[0].trim() : '';
  return cleanVer ? `${shortName} ${cleanVer}` : shortName;
}

function siteDisplayLabel(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    return parsed.hostname.replace(/^(www|app)\./i, '') || rawUrl;
  } catch {
    return rawUrl;
  }
}

function sameSiteUrl(a: string | undefined | null, b: string | undefined | null): boolean {
  const norm = (val: string | undefined | null) => String(val || '').trim().replace(/\/+$/, '').toLowerCase();
  const na = norm(a);
  const nb = norm(b);
  return Boolean(na && nb && na === nb);
}

function renderEgoTakeoverStrip(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const egoWeb = s.ego_web;
  const egoInstalled = Boolean(egoWeb?.installed || s.accounts?.flow?.ego_installed);
  const egoVer = egoWeb?.version || s.accounts?.flow?.ego_version || '';
  const downloadUrl = egoWeb?.download_url || s.accounts?.flow?.ego_download_url || 'https://lite.ego.app/';
  const preferredUrl = egoWeb?.preferred_url || s.settings?.ego_ai_site || '';
  const presets: EgoSitePreset[] = egoWeb?.presets?.length
    ? egoWeb.presets
    : [
        { id: 'flow', name: 'Google Flow', url: 'https://flow.google.com/', hint: 'Nano Banana 3 · Veo / Omni' },
        { id: 'jimeng', name: '即梦 AI', url: 'https://jimeng.jianying.com/', hint: 'Seedream · Seedance' },
        { id: 'kling', name: '可灵 AI', url: 'https://klingai.com/', hint: 'Kling 视频与动效' },
        { id: 'hailuo', name: '海螺 AI', url: 'https://hailuoai.com/', hint: 'MiniMax 海螺视频' },
        { id: 'vidu', name: 'Vidu', url: 'https://www.vidu.cn/', hint: '多主体一致视频' },
        { id: 'runway', name: 'Runway', url: 'https://app.runwayml.com/', hint: 'Gen-4.5 · Aleph' },
      ];
  const customSites = egoWeb?.custom_sites || s.settings?.ego_custom_sites || [];

  const statusNode = egoInstalled
    ? statusPhrase(`ego lite${egoVer ? ` ${egoVer}` : ''} 就绪`, 'ok')
    : statusPhrase('未安装 ego', 'warn');

  const headRight = !egoInstalled
    ? el(
        'button',
        {
          className: 'primary',
          disabled: ctx.busy,
          onclick: () => ctx.bridge.openExternal(downloadUrl),
        },
        '下载 ego',
      )
    : copyCmdButton('ego-browser import --browser chrome', '复制 Chrome 导入命令');

  const headRow = el(
    'div',
    { className: 'ego-strip-head' },
    el(
      'div',
      { className: 'ego-strip-title-wrap' },
      el('div', { className: 'row-title-line' }, el('span', { className: 'ego-strip-title' }, 'ego 网页 AI 接管'), statusNode),
      el('span', { className: 'ego-strip-desc' }, '不用 Flow 也没关系：在 ego 登录任意生图/生视频网站后告诉我，即可直接接管操作'),
    ),
    el('div', { className: 'actions' }, headRight),
  );

  const sitesRow = el('div', { className: 'ego-sites-row' });
  for (const item of presets) {
    const active = sameSiteUrl(preferredUrl, item.url);
    sitesRow.append(
      el(
        'button',
        {
          className: `site-chip${active ? ' active' : ''}`,
          disabled: ctx.busy || ctx.savingSettings,
          title: `${item.url}${item.hint ? ` · ${item.hint}` : ''}`,
          onclick: () => {
            void (async () => {
              if (!active) {
                await ctx.bridge.saveSettings({ ego_ai_site: item.url });
              }
              await ctx.bridge.openInEgo(item.url);
            })();
          },
        },
        el('span', null, item.name),
        active ? el('span', { className: 'site-chip-tag' }, '默认') : null,
      ),
    );
  }

  for (const url of customSites) {
    const active = sameSiteUrl(preferredUrl, url);
    sitesRow.append(
      el(
        'div',
        { className: `site-chip-wrap${active ? ' active' : ''}` },
        el(
          'button',
          {
            className: `site-chip${active ? ' active' : ''}`,
            disabled: ctx.busy || ctx.savingSettings,
            title: url,
            onclick: () => {
              void (async () => {
                if (!active) {
                  await ctx.bridge.saveSettings({ ego_ai_site: url });
                }
                await ctx.bridge.openInEgo(url);
              })();
            },
          },
          el('span', null, siteDisplayLabel(url)),
          active ? el('span', { className: 'site-chip-tag' }, '默认') : null,
        ),
        el(
          'button',
          {
            className: 'site-chip-del',
            title: `移除 ${url}`,
            'aria-label': `移除 ${url}`,
            disabled: ctx.busy || ctx.savingSettings,
            onclick: () => {
              const nextCustoms = customSites.filter((u) => !sameSiteUrl(u, url));
              const patch: SettingsUpdate = { ego_custom_sites: nextCustoms };
              if (sameSiteUrl(preferredUrl, url)) {
                patch.ego_ai_site = '';
              }
              void ctx.bridge.saveSettings(patch);
            },
          },
          '×',
        ),
      ),
    );
  }

  const customError = el('span', { className: 'ego-custom-error' });
  const customInput = el('input', {
    type: 'text',
    className: 'ego-custom-input',
    placeholder: '输入其他生图/生视频网站（如 https://www.midjourney.com/ 或 lovart.ai），回车用 ego 打开并记住',
    disabled: ctx.busy || ctx.savingSettings,
  }) as HTMLInputElement;

  const submitCustom = () => {
    const raw = customInput.value.trim();
    if (!raw) return;
    const cand = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
    let parsed: URL;
    try {
      parsed = new URL(cand);
    } catch {
      customError.textContent = '请输入合法的网站域名或 https:// 网址';
      return;
    }
    if (parsed.protocol !== 'https:' || !parsed.hostname) {
      customError.textContent = '为保障浏览器安全，仅支持 https:// 网址';
      return;
    }
    const normalized = parsed.href;
    if (/[\s,"'`;]/.test(normalized)) {
      customError.textContent = '网址中不能包含空格、逗号或引号';
      return;
    }
    customError.textContent = '';
    customInput.value = '';
    const existsInPresets = presets.some((p) => sameSiteUrl(p.url, normalized));
    const existsInCustom = customSites.some((u) => sameSiteUrl(u, normalized));
    const nextCustoms = (existsInPresets || existsInCustom)
      ? customSites
      : [...customSites, normalized].slice(-12);
    void (async () => {
      await ctx.bridge.saveSettings({ ego_ai_site: normalized, ego_custom_sites: nextCustoms });
      await ctx.bridge.openInEgo(normalized);
    })();
  };

  customInput.onkeydown = (ev: KeyboardEvent) => {
    if (ev.key === 'Enter') {
      ev.preventDefault();
      submitCustom();
    }
  };

  const customForm = el(
    'div',
    { className: 'ego-custom-form' },
    customInput,
    el(
      'button',
      {
        disabled: ctx.busy || ctx.savingSettings,
        onclick: submitCustom,
      },
      '用 ego 打开并记住',
    ),
  );

  return el('section', { className: 'ego-strip' }, headRow, sitesRow, customForm, customError);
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

  const ledger = el(
    'div',
    { className: 'ledger-items' },
    el(
      'div',
      { className: 'ledger-item' },
      el('span', { className: 'ledger-label' }, '核心引擎'),
      el('span', { className: 'ledger-val' }, `${installedCount}/${backends.length || 3}`),
      verText ? el('span', { className: 'ledger-sub' }, verText) : null,
    ),
    caps.length > 0
      ? el(
        'div',
        { className: 'ledger-item' },
        el('span', { className: 'ledger-label' }, '云端模型'),
        el('span', { className: 'ledger-val' }, `${cloudReadyCaps}/${caps.length}`),
      )
      : null,
    cachedItems.length > 0
      ? el(
        'div',
        { className: 'ledger-item' },
        el('span', { className: 'ledger-label' }, '云盘缓存'),
        el('span', { className: 'ledger-val' }, `${cachedItems.length} 项 (${formatBytes(cachedTotalBytes)})`),
      )
      : null,
    el(
      'div',
      { className: 'ledger-item' },
      el('span', { className: 'ledger-label' }, '扩展插件'),
      el('span', { className: 'ledger-val' }, `${extsReady}/${extsTotal}`),
    ),
    ...(() => {
      if (!s.hardware) return [];
      const hw = s.hardware;
      let hwShort = '核显 / CPU';
      if (hw.nvidia) {
        hwShort = `${hw.gpu_name || 'NVIDIA 独显'}${typeof hw.vram_gb === 'number' ? ` (${hw.vram_gb.toFixed(1)}G)` : ''}`;
      } else if (hw.apple_silicon) {
        hwShort = hw.gpu_name || 'Apple Silicon';
      }
      if (typeof hw.ram_gb === 'number') {
        hwShort = `${hwShort} · ${Math.round(hw.ram_gb)}G 内存`;
      }
      return [
        el(
          'div',
          { className: 'ledger-item' },
          el('span', { className: 'ledger-label' }, '本机配置'),
          el('span', { className: 'ledger-val' }, hwShort),
          s.recommendation ? el('span', { className: 'ledger-sub' }, `推荐：${s.recommendation.title}`) : null,
        ),
      ];
    })(),
    ...(() => {
      const psComp = (s.companions || []).find((c) => c.id === 'retouch-workbench');
      if (!psComp) return [];
      const psLabel = psComp.ready
        ? `PS 修图工作台 (已就绪${psComp.version ? ` v${psComp.version}` : ''})`
        : (psComp.installed ? 'PS 修图工作台 (已安装)' : 'PS 修图工作台 (未安装)');
      return [
        el(
          'div',
          { className: 'ledger-item' },
          el('span', { className: 'ledger-label' }, '协作伙伴'),
          el('span', { className: 'ledger-val' }, psLabel),
          psComp.ready ? el('span', { className: 'ledger-sub' }, '支持 .pcraft 分层导入 / 共享 Colab & Flow') : null,
        ),
      ];
    })(),
  );

  return el(
    'footer',
    { className: 'summary-strip' },
    ledger,
    el(
      'button',
      {
        className: 'link-btn',
        onclick: () => ctx.onTabChange('setup'),
      },
      '管理安装与组件',
      el('span', { className: 'link-arrow' }, svgIcon(ICON_ARROW_RIGHT, 13)),
    ),
  );
}

function extractComponentUpdateReceipt(obj: Record<string, unknown>): ComponentUpdateReceipt | null {
  const direct = obj.component_update;
  const nested = (obj.plugin && typeof obj.plugin === 'object')
    ? (obj.plugin as Record<string, unknown>).component_update
    : null;
  const raw = (direct && typeof direct === 'object') ? direct : nested;
  if (!raw || typeof raw !== 'object') return null;
  const rec = raw as Record<string, unknown>;
  const status = typeof rec.status === 'string' ? rec.status : '';
  if (!['running', 'completed', 'partial', 'failed'].includes(status)) return null;
  return rec as unknown as ComponentUpdateReceipt;
}

export function parseWorkbenchUpdateLog(rawLog: string, jobState: string): UpdateFeedback {
  const detail = rawLog.trim();
  const firstBrace = detail.indexOf('{');
  const lastBrace = detail.lastIndexOf('}');
  if (firstBrace >= 0 && lastBrace > firstBrace) {
    try {
      const parsed = JSON.parse(detail.slice(firstBrace, lastBrace + 1)) as Record<string, unknown>;
      if (parsed && typeof parsed === 'object') {
        const status = typeof parsed.status === 'string' ? parsed.status : '';
        const rawErr = typeof parsed.error === 'string' && parsed.error.trim() ? parsed.error.trim() : '';
        const phase: UpdateFeedback['phase'] = (jobState === 'succeeded' && status !== 'failed') ? 'succeeded' : 'failed';
        const componentUpdate = extractComponentUpdateReceipt(parsed);
        let msg = '';
        if (typeof parsed.message === 'string' && parsed.message.trim()) {
          msg = parsed.message.trim();
        } else if (rawErr) {
          const hum = humanizeErrorMessage(rawErr);
          msg = hum.hint ? `${hum.summary}（${hum.hint}）` : hum.summary;
        } else {
          msg = phase === 'succeeded'
            ? '工作台已更新并刷新插件，请重启 Antigravity 生效。'
            : '更新未能完成，可展开下方技术详情查看原因。';
        }
        return {
          phase,
          ...(status ? { status } : {}),
          message: msg,
          ...(detail ? { detail } : {}),
          ...(componentUpdate ? { componentUpdate } : {}),
        };
      }
    } catch {
      // fall through to plain-text parsing
    }
  }
  const phase: UpdateFeedback['phase'] = jobState === 'succeeded' ? 'succeeded' : 'failed';
  if (phase === 'succeeded') {
    return { phase, message: '工作台更新已完成，请重启 Antigravity 生效。', ...(detail ? { detail } : {}) };
  }
  const hum = humanizeErrorMessage(detail);
  const message = hum.hint ? `${hum.summary}（${hum.hint}）` : hum.summary;
  return { phase, message, ...(detail ? { detail } : {}) };
}

const COMP_STATUS_META: Record<ComponentUpdateItemStatus, { label: string; tone: string }> = {
  updated: { label: '已更新', tone: 'ok' },
  skipped: { label: '已跳过', tone: '' },
  review: { label: '待核对', tone: 'warn' },
  rolled_back: { label: '已回退', tone: 'warn' },
  failed: { label: '保留旧版', tone: 'err' },
  rollback_failed: { label: '回退异常', tone: 'err' },
};

function renderComponentUpdateBox(receipt: ComponentUpdateReceipt | null | undefined): HTMLElement | null {
  if (!receipt || typeof receipt !== 'object') return null;
  const items: ComponentUpdateItem[] = Array.isArray(receipt.items) ? receipt.items : [];
  const sum = receipt.summary || {
    updated: items.filter((i) => i.status === 'updated').length,
    skipped: items.filter((i) => i.status === 'skipped').length,
    failed: items.filter((i) => i.status === 'failed').length,
    rolled_back: items.filter((i) => i.status === 'rolled_back').length,
    rollback_failed: items.filter((i) => i.status === 'rollback_failed').length,
    review: items.filter((i) => i.status === 'review').length,
  };
  const hasAttention = sum.failed > 0 || sum.rolled_back > 0 || sum.rollback_failed > 0 || sum.review > 0;

  let pillText = '已装组件已同步';
  let pillTone = 'ok';
  if (receipt.status === 'running') {
    pillText = '组件同步中...';
    pillTone = 'warn';
  } else if (receipt.status === 'failed' || sum.rollback_failed > 0) {
    pillText = '联动同步异常';
    pillTone = 'err';
  } else if (receipt.status === 'partial' || hasAttention) {
    pillText = '部分需处理';
    pillTone = 'warn';
  }

  const statParts: string[] = [];
  if (sum.updated > 0) statParts.push(`已更新 ${sum.updated}`);
  if (sum.skipped > 0) statParts.push(`跳过 ${sum.skipped}`);
  if (sum.review > 0) statParts.push(`待核对 ${sum.review}`);
  if (sum.rolled_back > 0) statParts.push(`已回退 ${sum.rolled_back}`);
  if (sum.failed > 0) statParts.push(`失败 ${sum.failed}`);
  if (sum.rollback_failed > 0) statParts.push(`回退异常 ${sum.rollback_failed}`);
  const statsText = statParts.length > 0
    ? statParts.join(' · ')
    : (receipt.status === 'running' ? '正在逐项核对已安装插件与工具...' : '无可更新的已装组件');

  const verTag = receipt.workbench_version ? `v${String(receipt.workbench_version).replace(/^v/i, '')}` : '';
  const bodyChildren: Array<Node | string> = [
    el(
      'div',
      { className: 'ver-sync-head' },
      el('span', { className: 'ver-sync-title' }, verTag ? `组件联动同步（${verTag}）` : '组件联动同步'),
      el('span', { className: `badge${pillTone ? ` ${pillTone}` : ''}` }, pillText),
    ),
    el('div', { className: 'ver-sync-stats' }, statsText),
  ];

  if (receipt.message) {
    bodyChildren.push(el('div', { className: 'ver-sync-msg' }, receipt.message));
  }

  if (items.length > 0) {
    const rows = items.map((item) => {
      const meta = COMP_STATUS_META[item.status] || { label: item.status, tone: '' };
      const verSpan = item.from_version && item.to_version && item.from_version !== item.to_version
        ? `${item.from_version} → ${item.to_version}`
        : (item.to_version || item.from_version || '');
      const dlHint = typeof item.download_mb === 'number' && item.download_mb > 0
        ? `约 ${item.download_mb} MB`
        : '';
      const subParts = [verSpan, item.reason || '', dlHint].filter(Boolean).join(' · ');
      return el(
        'li',
        { className: 'ver-sync-item' },
        el(
          'div',
          { className: 'ver-sync-item-top' },
          el('span', { className: 'ver-sync-item-name' }, item.label || item.id),
          el('span', { className: `badge${meta.tone ? ` ${meta.tone}` : ''}` }, meta.label),
        ),
        subParts ? el('div', { className: 'ver-sync-item-sub' }, subParts) : '',
      );
    });
    const openByDefault = hasAttention || sum.updated > 0;
    bodyChildren.push(
      el(
        'details',
        { className: 'ver-sync-details', ...(openByDefault ? { open: true } : {}) },
        el('summary', null, `逐项结果（共 ${items.length} 项）`),
        el('ul', { className: 'ver-sync-list' }, ...rows),
      ),
    );
  }

  return el('div', { className: `ver-sync-box${pillTone === 'err' ? ' is-err' : (pillTone === 'warn' ? ' is-warn' : '')}` }, ...bodyChildren);
}

function renderVersionUpdateSection(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const backendVer = s.core?.version || '?';
  const uiVer = s.core?.plugin_version || backendVer;
  const versionMismatch = Boolean(s.core?.plugin_version && s.core.plugin_version !== backendVer);
  const release = s.core?.release;
  const relStatus = release?.status || 'not_checked';
  const latestTag = release?.latest_tag || '';
  const rawLatest = release?.latest_tag ? String(release.latest_tag).replace(/^v/i, '') : '';
  const hasUpdate = relStatus === 'update_available';
  // Both install bridges forward item_id, and the sidecar accepts only safe IDs.
  const releaseItemId = `release-${latestTag.replaceAll('.', '_')}`;
  const updateItemId = !hasUpdate ? 'sync'
    : /^v?[0-9]+\.[0-9]+\.[0-9]+$/.test(latestTag) && releaseItemId.length <= 49 ? releaseItemId : '';
  const localAhead = relStatus === 'up_to_date' && Boolean(rawLatest) && rawLatest !== backendVer;
  const targetVer = rawLatest || (relStatus === 'up_to_date' ? backendVer : '待检查');
  const releasesUrl = release?.url || s.core?.releases_url || 'https://github.com/buyaoqifiyiyi/editing-workbench/releases';

  let badgeText = '待检查';
  let badgeTone = '';
  if (ctx.updatingWorkbench) {
    badgeText = '更新中...';
    badgeTone = 'warn';
  } else if (ctx.checkingUpdate) {
    badgeText = '检查中...';
  } else if (ctx.verifyingVersions) {
    badgeText = '核验中...';
  } else if (ctx.updateFeedback?.phase === 'failed') {
    badgeText = '更新失败';
    badgeTone = 'err';
  } else if (ctx.updateFeedback?.phase === 'succeeded') {
    if (ctx.updateFeedback.status === 'synced_dev') {
      badgeText = '已同步本地';
      badgeTone = 'ok';
    } else if (ctx.updateFeedback.status === 'updated') {
      badgeText = '已更新，请重启';
      badgeTone = 'ok';
    } else if (hasUpdate) {
      badgeText = `发现新版 ${release?.latest_tag || `v${rawLatest}`}`;
      badgeTone = 'warn';
    } else if (versionMismatch) {
      badgeText = '版本不一致';
      badgeTone = 'warn';
    } else if (localAhead) {
      badgeText = '本地领先云端';
      badgeTone = '';
    } else if (relStatus === 'up_to_date') {
      badgeText = '已是最新';
      badgeTone = 'ok';
    } else {
      badgeText = '核验完成';
      badgeTone = 'ok';
    }
  } else if (hasUpdate) {
    badgeText = `发现新版 ${release?.latest_tag || `v${rawLatest}`}`;
    badgeTone = 'warn';
  } else if (versionMismatch) {
    badgeText = '版本不一致';
    badgeTone = 'warn';
  } else if (localAhead) {
    badgeText = '本地领先云端';
  } else if (relStatus === 'up_to_date') {
    badgeText = '已是最新';
    badgeTone = 'ok';
  } else if (relStatus === 'failed') {
    badgeText = '检查失败';
    badgeTone = 'err';
  } else if (relStatus === 'no_stable_release') {
    badgeText = '暂无正式版';
  }

  let msgText = '点击检查更新以向 GitHub Releases 核对最新正式版。';
  if (ctx.updateFeedback?.message) {
    msgText = ctx.updateFeedback.message;
  } else if (hasUpdate && !updateItemId) {
    msgText = '正式版标签无效，请重新检查更新。';
  } else if (hasUpdate) {
    msgText = `发现 GitHub 新正式版 ${release?.latest_tag || rawLatest}，点击「更新至 ${release?.latest_tag || `v${rawLatest}`}」将升级核心并同步已装的受管插件与工具，模型仅核对哈希、云端保持锁定。`;
  } else if (versionMismatch) {
    msgText = `检测到界面插件 (${uiVer}) 与实际运行后台 (${backendVer}) 版本不一致，可点击「重新同步」或重启 Antigravity。`;
  } else if (localAhead) {
    msgText = `本地版本（${backendVer}）高于云端最新正式版（${rawLatest}）；如刚推新标签，请等待 GitHub Actions 发版完成后再点击「检查更新」。`;
  } else if (relStatus === 'up_to_date') {
    msgText = `当前已是最新正式版（${backendVer}），前后台版本一致。`;
  } else if (relStatus === 'failed') {
    msgText = `检查更新失败：${release?.error || '无法连接 GitHub Releases，请检查网络或代理设置后重试。'}`;
  } else if (relStatus === 'no_stable_release') {
    msgText = 'GitHub Releases 暂未发布正式版本，点击检查更新可随时重试。';
  }

  const compReceipt = s.core?.component_update || ctx.updateFeedback?.componentUpdate || null;
  const compSyncBox = renderComponentUpdateBox(compReceipt);

  const msgChildren: Array<Node | string> = [el('div', null, msgText)];
  if (compSyncBox) {
    msgChildren.push(compSyncBox);
  }
  if (ctx.updateFeedback?.detail) {
    msgChildren.push(
      el(
        'details',
        { className: 'ver-detail' },
        el('summary', null, '查看运行日志（排错用）'),
        el('div', { className: 'ver-detail-actions' }, copyCmdButton(ctx.updateFeedback.detail, '复制日志')),
        el('pre', { className: 'log' }, ctx.updateFeedback.detail),
      ),
    );
  }

  const updateBtnLabel = ctx.updatingWorkbench
    ? '更新中...'
    : (hasUpdate ? `更新至 ${release?.latest_tag || '新版'}` : '重新同步');

  const opBusy = ctx.busy || ctx.checkingUpdate || ctx.verifyingVersions || ctx.updatingWorkbench;

  return el(
    'section',
    { className: 'setup-section ver-card' },
    el(
      'div',
      { className: 'ver-head' },
      el(
        'div',
        { className: 'ver-title-wrap' },
        el('h2', { className: 'section-title' }, '运行版本与在线更新'),
        el('span', { className: 'ver-sub' }, `${s.core?.editable_checkout ? '本机源码' : 'Stable'} · ${backendVer}`),
      ),
      el('span', { className: `badge${badgeTone ? ` ${badgeTone}` : ''}` }, badgeText),
    ),
    el(
      'div',
      { className: 'ver-grid' },
      el(
        'div',
        { className: 'ver-cell' },
        el('span', { className: 'ver-cell-label' }, '当前界面版本'),
        el('span', { className: `ver-cell-val${versionMismatch ? ' is-warn' : ''}` }, uiVer),
      ),
      el(
        'div',
        { className: 'ver-cell' },
        el('span', { className: 'ver-cell-label' }, '实际运行后台'),
        el('span', { className: 'ver-cell-val' }, backendVer),
      ),
      el(
        'div',
        { className: 'ver-cell' },
        el('span', { className: 'ver-cell-label' }, '通信桥接通道'),
        el('span', { className: 'ver-cell-val' }, ctx.bridge.channelLabel),
      ),
      el(
        'div',
        { className: 'ver-cell' },
        el('span', { className: 'ver-cell-label' }, '目标版本'),
        el('span', { className: 'ver-cell-val' }, targetVer),
      ),
    ),
    el('div', { className: 'ver-msg-box' }, ...msgChildren),
    el(
      'div',
      { className: 'ver-actions' },
      el(
        'button',
        { disabled: opBusy, onclick: () => void ctx.bridge.checkUpdate() },
        ctx.checkingUpdate ? '检查中...' : '检查更新',
      ),
      el(
        'button',
        { disabled: opBusy, onclick: () => void ctx.bridge.verifyVersions() },
        ctx.verifyingVersions ? '核验中...' : '核验前后台版本',
      ),
      el(
        'button',
        {
          ...((hasUpdate || versionMismatch) ? { className: 'primary' } : {}),
          disabled: opBusy || !updateItemId,
          onclick: () => void ctx.bridge.runWorkbenchUpdate(updateItemId),
        },
        updateBtnLabel,
      ),
      el(
        'button',
        { onclick: () => ctx.bridge.openExternal(releasesUrl) },
        '查看发布页',
      ),
    ),
  );
}

function copyCmdButton(cmd: string, label = '复制命令'): HTMLButtonElement {
  const btn = el('button', { className: 'copy-cmd-btn' }, label) as HTMLButtonElement;
  btn.onclick = () => {
    const markCopied = () => {
      btn.textContent = '已复制 ✓';
      window.setTimeout(() => {
        btn.textContent = label;
      }, 1800);
    };
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      void navigator.clipboard.writeText(cmd).then(markCopied).catch(() => {
        btn.textContent = '请手动复制';
      });
      return;
    }
    try {
      const ta = document.createElement('textarea');
      ta.value = cmd;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.append(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      markCopied();
    } catch {
      btn.textContent = '请手动复制';
    }
  };
  return btn;
}

function renderCloudGuideSection(s: WorkbenchState, ctx: RenderContext, installBusy: boolean): HTMLElement {
  const l1Checks = s.cloud?.layer1?.checks;
  const manifestPresent = Boolean(s.cloud?.layer2?.present);
  const colabReady = Boolean(s.cloud?.ready);
  const colabCliReady = Boolean(l1Checks?.colab_cli && l1Checks?.rclone_cli);
  const colabAuthReady = Boolean(l1Checks?.colab_auth);
  const driveReady = Boolean(l1Checks?.rclone_remote);
  const flow = s.accounts?.flow;
  const gflowExt = s.extensions.find((e) => e.id === 'gflow');
  const egoInstalled = Boolean(flow?.ego_installed || gflowExt?.ego_installed);
  const egoCookies = Boolean(flow?.ego_cookies_present);
  const egoDownloadUrl = flow?.ego_download_url || gflowExt?.download_url || 'https://lite.ego.app/';
  const flowCliReady = Boolean(flow?.cli_installed || gflowExt?.gflow_cli_installed);
  const flowAuthReady = Boolean((flow?.profiles || []).some((p) => p.authenticated));
  const libtvExt = s.extensions.find((e) => e.id === 'libtv');
  const libtvConfigured = Boolean(s.accounts?.libtv?.configured || libtvExt?.configured);
  const libtvAuthReady = Boolean((s.accounts?.libtv?.authenticated || libtvExt?.authenticated) && !s.accounts?.libtv?.expired);
  const libtvNeedsRefresh = Boolean(!libtvAuthReady && s.accounts?.libtv?.has_refresh_token && s.accounts?.libtv?.expired);
  const computeMode = s.settings?.compute_mode || 'local';
  const shouldOpen = !colabReady && (computeMode !== 'local' || !s.core?.ready);

  const guideBody = el(
    'div',
    { className: 'guide-body' },
    el(
      'div',
      { className: 'guide-group' },
      el('div', { className: 'guide-group-title' }, 'Colab 云端大显存（24G / 80G 按需加速，不连接也能全程纯本地使用）'),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '1. 安装 Colab CLI 与 rclone'), statusPhrase(colabCliReady ? '已安装' : '未安装', colabCliReady ? 'ok' : 'muted')),
          el('p', { className: 'row-desc' }, '在隔离环境安装云端连接工具与 Google Drive 传输客户端。'),
        ),
        !colabCliReady
          ? el('button', { className: 'primary', disabled: installBusy, onclick: () => void ctx.bridge.startInstall('extension', 'colab', 'Colab Cloud GPU') }, '一键安装')
          : null,
      ),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '2. 浏览器登录 Google Colab 授权'), statusPhrase(colabAuthReady ? '已授权' : '待授权', colabAuthReady ? 'ok' : 'warn')),
          el('p', { className: 'row-desc' }, '点击直接弹出 Google Colab OAuth 授权登录页（选账号并点击允许即可，无需敲终端命令）；Colab 点数绑定个人账号、不能家庭组共享，可按需买 Pay-As-You-Go 点数包或先用免费额度。'),
          el('div', { className: 'cmd-row' }, el('code', { className: 'cmd-chip' }, 'colab usage'), copyCmdButton('colab usage')),
        ),
        el('button', { disabled: installBusy, onclick: () => void ctx.bridge.launchLogin('colab', 'https://colab.research.google.com/') }, '跳转登录'),
      ),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '3. 连接 Google Drive 云盘缓存'), statusPhrase(driveReady ? '已连接' : '待配置', driveReady ? 'ok' : 'warn')),
          el('p', { className: 'row-desc' }, '授权 rclone 读写同名个人 Google Drive，用于大模型缓存与视频输入输出秒传。'),
          el('div', { className: 'cmd-row' }, el('code', { className: 'cmd-chip' }, 'rclone config create gdrive drive scope=drive'), copyCmdButton('rclone config create gdrive drive scope=drive')),
        ),
      ),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '4. 初始化云盘工作区并核验'), statusPhrase(manifestPresent ? '已就绪' : '待初始化', manifestPresent ? 'ok' : 'muted')),
          el('p', { className: 'row-desc' }, '创建 OpenEditCloud/models 目录与云端清单，并刷新查看余额与实例状态。'),
        ),
        el(
          'div',
          { className: 'actions' },
          el('button', { disabled: installBusy, onclick: () => void ctx.bridge.bootstrapCloud() }, '一键初始化云端'),
          el('button', { disabled: installBusy || ctx.refreshingColab, onclick: () => void ctx.bridge.refreshAccounts('colab') }, ctx.refreshingColab ? '核验中...' : '刷新核验'),
        ),
      ),
    ),
    el(
      'div',
      { className: 'guide-group' },
      el('div', { className: 'guide-group-title' }, 'Google Flow AI 生图 / 生视频（ego 网页版主力 + CLI 查积分）'),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '1. 下载安装 ego lite 网页版（主力通道）'), statusPhrase(egoInstalled ? '已安装' : '未安装', egoInstalled ? 'ok' : 'muted')),
          el('p', { className: 'row-desc' }, '在 https://lite.ego.app/ 下载安装 ego lite；Agent 可通过 ego-browser 直接操控满血 Nano Banana 3 生图/拆层、分层 SVG、2K/4K 与 Veo/Omni 视频。'),
        ),
        !egoInstalled
          ? el('button', { className: 'primary', disabled: installBusy, onclick: () => ctx.bridge.openExternal(egoDownloadUrl) }, '下载 ego')
          : null,
      ),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '2. 在 ego lite 中登录 Google Flow'), statusPhrase(egoCookies ? '已检测到会话' : (egoInstalled ? '待登录' : '待安装 ego'), egoCookies ? 'ok' : 'warn')),
          el('p', { className: 'row-desc' }, '点击直接在 ego lite 弹出 Google 账号授权登录页并跳转 flow.google.com；或运行下方命令从 Chrome 一键导入现有登录态。'),
          el('div', { className: 'cmd-row' }, el('code', { className: 'cmd-chip' }, 'ego-browser import --browser chrome'), copyCmdButton('ego-browser import --browser chrome')),
        ),
        el('button', { ...(egoInstalled && !egoCookies ? { className: 'primary' } : {}), disabled: installBusy, onclick: () => void ctx.bridge.launchLogin('gflow', 'https://flow.google.com/') }, '在 ego 打开 Flow'),
      ),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '3. 可选：安装 gflow CLI 实时查询多账号积分'), statusPhrase(flowAuthReady ? '已绑定' : (flowCliReady ? '已安装' : '未安装'), flowAuthReady ? 'ok' : (flowCliReady ? 'warn' : 'muted'))),
          el('p', { className: 'row-desc' }, '保留用于 0 积分实时读取多账号可用积分，也可作为无头命令行批量生成的备选方案。'),
          el('div', { className: 'cmd-row' }, el('code', { className: 'cmd-chip' }, 'gflow auth login --browser chrome'), copyCmdButton('gflow auth login --browser chrome')),
        ),
        el(
          'div',
          { className: 'actions' },
          el('button', { disabled: installBusy, onclick: () => void ctx.bridge.startInstall('extension', 'gflow', 'Google Flow (查积分 CLI)') }, flowCliReady ? '更新 CLI' : '安装 CLI'),
          el('button', { disabled: installBusy, onclick: () => void ctx.bridge.launchLogin('gflow-cli', 'https://flow.google.com/') }, 'CLI 登录查积分'),
          el('button', { disabled: installBusy || ctx.refreshingFlow, onclick: () => void ctx.bridge.refreshAccounts('flow') }, ctx.refreshingFlow ? '刷新中...' : '刷新积分'),
        ),
      ),
    ),
    el(
      'div',
      { className: 'guide-group' },
      el('div', { className: 'guide-group-title' }, 'LibTV 云端策划 / 配音 / 视频（可选）'),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '1. 下载安装 LibTV 扩展'), statusPhrase(libtvConfigured ? '已接入' : '未安装', libtvConfigured ? 'ok' : 'muted')),
          el('p', { className: 'row-desc' }, '自动接入 LibTV Remote MCP（https://mcp.liblib.tv/mcp），用于 0 积分抽词策划、speech-2.8-hd 配音与云端视频生成。'),
        ),
        el('button', { disabled: installBusy, onclick: () => void ctx.bridge.startInstall('extension', 'libtv', 'LibTV (云端视频与配音)') }, libtvConfigured ? '下载/更新' : '下载安装'),
      ),
      el(
        'div',
        { className: 'guide-step' },
        el(
          'div',
          { className: 'guide-step-main' },
          el('div', { className: 'row-title-line' }, el('span', { className: 'row-title' }, '2. 登录 LibTV 并完成 OAuth 授权'), statusPhrase(libtvAuthReady ? '已授权' : (libtvNeedsRefresh ? '令牌待续期' : '待登录'), libtvAuthReady ? 'ok' : 'muted')),
          el('p', { className: 'row-desc' }, '点击直接弹出 LibTV MCP OAuth 授权登录页，完成后自动回填凭证并同步状态；令牌过期时点「刷新状态」可自动续期。'),
        ),
        el(
          'div',
          { className: 'actions' },
          el('button', { disabled: installBusy, onclick: () => void ctx.bridge.launchLogin('libtv', 'https://www.liblib.tv/') }, '跳转登录'),
          el('button', { disabled: installBusy || ctx.refreshingLibtv, onclick: () => void ctx.bridge.refreshAccounts('libtv') }, ctx.refreshingLibtv ? '核验中...' : '刷新状态'),
        ),
      ),
    ),
  );

  return el(
    'details',
    { id: 'cloud-guide', className: 'guide-details', ...(shouldOpen ? { open: true } : {}) },
    el(
      'summary',
      null,
      el('div', { className: 'row-title-line' }, el('span', null, '云端算力与扩展连接引导（Colab / Google Flow / LibTV）'), statusPhrase(colabReady ? '云端已就绪' : '按需引导', colabReady ? 'ok' : 'muted')),
      el('span', { className: 'summary-chevron' }, svgIcon(ICON_CHEVRON_DOWN, 14)),
    ),
    guideBody,
  );
}

function renderSetupTab(s: WorkbenchState, ctx: RenderContext): HTMLElement {
  const wrap = el('div', { className: 'setup-stack' });
  const computeMode = s.settings?.compute_mode || 'local';
  const coreReady = Boolean(s.core?.ready);
  const jobRunning = ctx.job?.state === 'running' || ctx.job?.state === 'cancelling' || ctx.job?.state === 'timing_out';
  const installBusy = ctx.busy || jobRunning;

  const onboardSteps = !coreReady
    ? el(
      'div',
      { className: 'onboard-steps' },
      el('div', { className: 'onboard-step is-done' }, el('span', { className: 'onboard-num' }, '1'), el('span', null, '工作台插件本体'), statusPhrase('已就绪 ✓', 'ok')),
      el('div', { className: 'onboard-step is-active' }, el('span', { className: 'onboard-num' }, '2'), el('span', null, '一键下载推荐组合'), statusPhrase(jobRunning ? '下载中...' : '点击下方采用', jobRunning ? 'warn' : 'muted', jobRunning)),
      el('div', { className: 'onboard-step' }, el('span', { className: 'onboard-num' }, '3'), el('span', null, '按需连接 Colab / Flow'), statusPhrase(s.cloud?.ready ? '已就绪' : '可选', s.cloud?.ready ? 'ok' : 'muted')),
    )
    : null;

  const versionSection = renderVersionUpdateSection(s, ctx);

  // Hardware-aware recommendation card
  const rec = s.recommendation;
  const hw = s.hardware;
  let recCard: HTMLElement | null = null;
  if (hw && rec) {
    const recTier = (s.tiers || []).find((t) => t.id === rec.tier_id);
    let recAction: HTMLElement;
    if (computeMode === rec.compute_mode && Boolean(recTier?.ready)) {
      recAction = statusPhrase('已按推荐配置就绪', 'ok');
    } else if (recTier?.ready) {
      recAction = el(
        'button',
        {
          className: 'primary',
          disabled: installBusy || ctx.savingSettings,
          onclick: () => void ctx.bridge.saveSettings({ compute_mode: rec.compute_mode }, false),
        },
        '切换至推荐模式',
      );
    } else {
      recAction = el(
        'button',
        {
          className: 'primary',
          disabled: installBusy || ctx.savingSettings,
          onclick: () => {
            void (async () => {
              if (rec.tier_id !== 'cloud-gpu' && computeMode !== rec.compute_mode) {
                await ctx.bridge.saveSettings({ compute_mode: rec.compute_mode }, false);
              }
              await ctx.bridge.startInstall('tier', rec.tier_id, recTier?.display_name || rec.title);
            })();
          },
        },
        jobRunning ? el('span', { className: 'spin' }) : null,
        jobRunning ? '正在自动下载...' : '一键采用推荐组合',
      );
    }

    const recActions = el(
      'div',
      { className: 'hw-rec-actions' },
      recAction,
      !s.cloud?.ready
        ? el(
          'button',
          {
            disabled: ctx.savingSettings,
            onclick: () => {
              const target = document.getElementById('cloud-guide') as HTMLDetailsElement | null;
              if (target) {
                target.open = true;
                target.scrollIntoView({ behavior: 'smooth', block: 'start' });
              }
            },
          },
          '想连 Colab？看引导',
        )
        : null,
    );

    recCard = el(
      'div',
      { className: 'hw-rec-card' },
      el(
        'div',
        { className: 'hw-rec-main' },
        el(
          'div',
          { className: 'row-title-line' },
          el('span', { className: 'badge ok' }, '为当前电脑推荐'),
          el('span', { className: 'row-title' }, rec.title),
          rec.use_gpu ? el('span', { className: 'badge' }, '自动 CUDA') : null,
        ),
        el('div', { className: 'hw-meta' }, hw.summary),
        el('p', { className: 'row-desc' }, rec.reason),
      ),
      recActions,
    );
  }

  // Tiers list (frameless hairline rows)
  const tierRows = el('div', { className: 'row-list' });
  for (const t of (s.tiers || [])) {
    let status: HTMLElement;
    let btn: HTMLElement;
    if (t.id === 'cloud-gpu') {
      const active = computeMode === 'cloud_thin';
      status = t.ready
        ? statusPhrase(active ? '当前使用中' : '云端就绪', 'ok')
        : statusPhrase(`${t.installed_count}/${t.total_count}`, 'warn');
      if (t.ready && !active) {
        btn = el('button', { ...(t.recommended ? { className: 'primary' } : {}), disabled: installBusy, onclick: () => void ctx.bridge.saveSettings({ compute_mode: 'cloud_thin' }, false) }, '切换此档');
      } else if (t.ready) {
        btn = el('button', { disabled: installBusy || ctx.refreshingColab, onclick: () => void ctx.bridge.refreshAccounts('colab') }, '实时核验');
      } else {
        btn = el('button', { ...(t.recommended ? { className: 'primary' } : {}), disabled: installBusy, onclick: () => void ctx.bridge.startInstall('tier', t.id, t.display_name) }, '启用云端档');
      }
    } else if (computeMode === 'cloud_thin' && t.cloud_covered) {
      status = statusPhrase(t.status_label || '云端接管', 'ok');
      btn = el('button', { disabled: installBusy, onclick: () => void ctx.bridge.startInstall('tier', t.id, t.display_name) }, t.ready ? '修复本机' : '仍装本机');
    } else {
      status = t.ready
        ? statusPhrase(t.status_label || '已装齐', 'ok')
        : statusPhrase(`${t.installed_count}/${t.total_count}`, 'muted');
      btn = el(
        'button',
        { ...(t.recommended && !t.ready ? { className: 'primary' } : {}), disabled: installBusy, onclick: () => void ctx.bridge.startInstall('tier', t.id, t.display_name) },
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
          el(
            'div',
            { className: 'row-title-line' },
            el('span', { className: 'row-title' }, t.display_name),
            t.recommended ? el('span', { className: 'badge ok' }, '推荐') : null,
            status,
            el('span', { className: 'row-size' }, t.approx_size),
          ),
          el('p', { className: 'row-desc' }, t.description),
        ),
        btn,
      ),
    );
  }

  const tiersSection = el(
    'section',
    { className: 'setup-section' },
    el(
      'div',
      { className: 'section-head' },
      el('h2', { className: 'section-title' }, '工作台算力与安装档位'),
    ),
    recCard,
    tierRows,
  );

  const cloudGuideSection = renderCloudGuideSection(s, ctx, installBusy);

  // Extensions grid
  const extGrid = el('div', { className: 'ext-grid' });
  const extLoginMap: Record<string, { provider: LoginProvider; url: string }> = {
    colab: { provider: 'colab', url: 'https://colab.research.google.com/' },
    gflow: { provider: 'gflow', url: 'https://flow.google.com/' },
    libtv: { provider: 'libtv', url: 'https://www.liblib.tv/' },
  };
  for (const ext of s.extensions.filter((e) => e.id !== 'hyperframes')) {
    const isColab = ext.id === 'colab';
    const isReady = isColab ? Boolean(ext.cloud_ready ?? ext.runtime_ready) : Boolean(ext.runtime_ready);
    const status = isReady
      ? statusPhrase('已就绪', 'ok')
      : statusPhrase(ext.runtime_ready || ext.configured ? '待配置' : '未安装', ext.runtime_ready || ext.configured ? 'warn' : 'muted');

    const btns = el('div', { className: 'actions' });
    if (ext.id === 'gflow') {
      const egoOk = Boolean(ext.ego_installed || s.accounts?.flow?.ego_installed);
      const cliOk = Boolean(ext.gflow_cli_installed || s.accounts?.flow?.cli_installed);
      if (!egoOk) {
        btns.append(
          el(
            'button',
            {
              className: 'primary',
              disabled: installBusy,
              onclick: () => ctx.bridge.openExternal(ext.download_url || s.accounts?.flow?.ego_download_url || 'https://lite.ego.app/'),
            },
            '下载 ego',
          ),
        );
      }
      btns.append(
        el(
          'button',
          {
            disabled: installBusy || ext.supported_on_current_platform === false,
            onclick: () => void ctx.bridge.startInstall('extension', ext.id, ext.display_name),
          },
          cliOk ? '更新 CLI' : '装查积分 CLI',
        ),
        el(
          'button',
          {
            disabled: installBusy,
            onclick: () => void ctx.bridge.launchLogin('gflow', ext.login_url || 'https://flow.google.com/'),
          },
          '在 ego 打开',
        ),
      );
    } else {
      if (ext.runtime_ready || ext.installed || ext.configured) {
        btns.append(el('button', { disabled: installBusy, onclick: () => void ctx.bridge.startInstall('extension', ext.id, ext.display_name) }, '下载/更新'));
      } else {
        btns.append(
          el(
            'button',
            {
              className: 'primary',
              disabled: installBusy || ext.supported_on_current_platform === false,
              onclick: () => void ctx.bridge.startInstall('extension', ext.id, ext.display_name),
            },
            '下载安装',
          ),
        );
      }
      const loginMeta = extLoginMap[ext.id];
      if (loginMeta) {
        btns.append(
          el(
            'button',
            {
              disabled: installBusy,
              onclick: () => void ctx.bridge.launchLogin(loginMeta.provider, ext.login_url || loginMeta.url),
            },
            '登录',
          ),
        );
      }
    }
    if (ext.installed && ext.managed) {
      btns.append(el('button', { className: 'danger', disabled: installBusy, onclick: () => void ctx.bridge.uninstallExtension(ext.id, ext.display_name) }, '卸载'));
    }

    extGrid.append(
      el(
        'div',
        { className: 'ext-card' },
        el(
          'div',
          null,
          el('div', { className: 'row-title-line', style: 'justify-content:space-between' }, el('span', { className: 'row-title' }, ext.display_name), status),
          el('p', { className: 'row-desc', style: 'margin-top:6px' }, ext.description),
        ),
        btns,
      ),
    );
  }

  const extSection = el(
    'section',
    { className: 'setup-section' },
    el('div', { className: 'section-head' }, el('h2', { className: 'section-title' }, '可选能力扩展')),
    extGrid,
  );

  // Google Drive Lazy-Cached Models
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
              statusPhrase(cm.present_in_drive !== false ? '云盘已就绪' : '仅清单记录', cm.present_in_drive !== false ? 'ok' : 'muted'),
              el('span', { className: 'row-size' }, `${formatBytes(cm.total_bytes)} · ${cm.file_count ?? '--'} 文件`),
            ),
            el('p', { className: 'row-desc' }, cm.source_repo ? `来源: ${cm.source_repo}` : '云端共享权重缓存'),
          ),
          el(
            'button',
            {
              className: 'danger',
              disabled: installBusy,
              onclick: () => void ctx.bridge.cleanCachedModels({ key: cm.cache_key }),
            },
            '清理',
          ),
        ),
      );
    }
  }
  const cacheSection = el(
    'section',
    { className: 'setup-section' },
    el(
      'div',
      { className: 'section-head' },
      el('h2', { className: 'section-title' }, `Google Drive 云盘模型缓存（${cachedModels.length} 项 · ${formatBytes(cachedTotalBytes)}）`),
      el(
        'div',
        { className: 'actions' },
        el('button', { disabled: installBusy, onclick: () => void ctx.bridge.bootstrapCloud() }, '初始化/同步云端'),
        cachedModels.length > 0
          ? el('button', { className: 'danger', disabled: installBusy, onclick: () => void ctx.bridge.cleanCachedModels({ all: true }) }, '清空缓存')
          : null,
      ),
    ),
    cacheRows,
  );

  // Plain-Chinese 3-column Self-Service Full-Strength Models Catalog
  const comps = (s.components || []).filter((c) => c.user_facing !== false);
  const cloudExclusive = s.cloud_exclusive_models || [];
  const cloudReadyFlag = Boolean(s.cloud?.ready);
  let modelsSection: HTMLElement | null = null;
  if (comps.length > 0 || cloudExclusive.length > 0) {
    const installedCount = comps.filter((c) => c.installed).length;
    const legacyCount = comps.filter((c) => !c.installed && c.legacy_present).length;
    const fmtSize = (mb: number) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${mb} MB`);

    const modelTable = el(
      'div',
      { className: 'model-table' },
      el(
        'div',
        { className: 'model-head' },
        el('span', { className: 'model-col-name' }, '模型名字'),
        el('span', { className: 'model-col-req' }, '配置要求（内存 + 显存）'),
        el('span', { className: 'model-col-func' }, '功能'),
        el('span', { className: 'model-col-act' }, '操作'),
      ),
    );

    for (const c of comps) {
      const statusBadge = c.installed
        ? statusPhrase('已就绪', 'ok')
        : (c.legacy_present ? statusPhrase('旧轻量版', 'warn') : statusPhrase('未安装', 'muted'));
      const fitChip = !c.installed && c.fit_label
        ? el('span', { className: `model-fit${c.fit_status === 'tight' ? ' tight' : ''}` }, c.fit_label)
        : null;
      const actionCell = c.installed
        ? el('span', { className: 'model-done' }, '已装满血')
        : el(
            'button',
            {
              ...(c.legacy_present ? { className: 'primary' } : {}),
              disabled: installBusy,
              onclick: () => void ctx.bridge.startInstall('component', c.id, c.display_name || c.id),
            },
            c.legacy_present ? '升级满血' : '安装',
          );

      modelTable.append(
        el(
          'div',
          { className: 'model-row' },
          el(
            'div',
            { className: 'model-col-name' },
            el('span', { className: 'model-name-text' }, c.display_name || c.id),
            el('div', { className: 'model-name-tags' }, statusBadge, fitChip),
          ),
          el(
            'div',
            { className: 'model-col-req' },
            el('span', null, c.hw_req || '--'),
            el('span', { className: 'model-size-sub' }, fmtSize(c.size_mb)),
          ),
          el('div', { className: 'model-col-func' }, c.plain_func || c.description),
          el('div', { className: 'model-col-act' }, actionCell),
        ),
      );
    }

    for (const cm of cloudExclusive) {
      modelTable.append(
        el(
          'div',
          { className: 'model-row is-cloud' },
          el(
            'div',
            { className: 'model-col-name' },
            el('span', { className: 'model-name-text' }, cm.display_name),
            el('div', { className: 'model-name-tags' }, statusPhrase(cloudReadyFlag ? 'Colab 已就绪' : '需接 Colab', cloudReadyFlag ? 'ok' : 'muted')),
          ),
          el('div', { className: 'model-col-req' }, el('span', null, cm.hw_req)),
          el('div', { className: 'model-col-func' }, cm.plain_func),
          el('div', { className: 'model-col-act' }, el('span', { className: 'model-done' }, '云端专享')),
        ),
      );
    }

    const summaryRight = legacyCount > 0
      ? `本机满血 ${installedCount}/${comps.length} · 有 ${legacyCount} 项旧轻量版可升级`
      : `本机满血已装 ${installedCount}/${comps.length} 项`;
    modelsSection = el(
      'section',
      { className: 'setup-section' },
      el(
        'div',
        { className: 'section-head' },
        el('h2', { className: 'section-title' }, 'AI 模型清单（全满血 · 按需自选）'),
        el('span', { className: 'row-size' }, summaryRight),
      ),
      modelTable,
    );
  }

  if (!coreReady) {
    if (onboardSteps) wrap.append(onboardSteps);
    wrap.append(tiersSection);
    if (modelsSection) wrap.append(modelsSection);
    wrap.append(cloudGuideSection, extSection, versionSection, cacheSection);
  } else {
    wrap.append(versionSection, tiersSection);
    if (modelsSection) wrap.append(modelsSection);
    wrap.append(cloudGuideSection, extSection, cacheSection);
  }

  return wrap;
}

export function renderWorkbench(root: HTMLElement, ctx: RenderContext): void {
  root.replaceChildren();
  const s = ctx.state;
  const release = s?.core?.release;
  const hasUpdate = release?.status === 'update_available';

  const tabOverviewBtn = el(
    'button',
    {
      role: 'tab',
      'aria-selected': String(ctx.activeTab === 'overview'),
      className: `tab-btn${ctx.activeTab === 'overview' ? ' active' : ''}`,
      onclick: () => ctx.onTabChange('overview'),
    },
    '工作台',
  );
  const tabSetupBtn = el(
    'button',
    {
      role: 'tab',
      'aria-selected': String(ctx.activeTab === 'setup'),
      className: `tab-btn${ctx.activeTab === 'setup' ? ' active' : ''}`,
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
    ),
    el(
      'div',
      { className: 'topbar-right' },
      el('div', { className: 'tab-bar', role: 'tablist', 'aria-label': '工作台视图' }, tabOverviewBtn, tabSetupBtn),
      el('span', { className: 'topbar-sep', 'aria-hidden': 'true' }),
      el(
        'button',
        {
          className: `icon-btn${ctx.settingsOpen ? ' is-open' : ''}`,
          'aria-label': '设置',
          'aria-expanded': String(ctx.settingsOpen),
          title: '设置',
          onclick: () => ctx.onToggleSettings(),
        },
        svgIcon(ICON_SETTINGS, 15),
      ),
      el(
        'button',
        {
          className: 'icon-btn',
          'aria-label': ctx.refreshingState ? '刷新中' : '刷新状态',
          title: ctx.refreshingState ? '刷新中' : '刷新',
          disabled: ctx.busy || ctx.refreshingState,
          onclick: () => void ctx.bridge.refreshState({ force: true }),
        },
        svgIcon(ICON_REFRESH, 15, ctx.refreshingState ? 'spin-svg' : ''),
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
  const hfCheck = el('input', { type: 'checkbox', className: 'switch-input', disabled: ctx.busy || ctx.savingSettings }) as HTMLInputElement;
  hfCheck.checked = Boolean(s?.settings?.hf_mirror);
  const commCheck = el('input', { type: 'checkbox', className: 'switch-input', disabled: ctx.busy || ctx.savingSettings }) as HTMLInputElement;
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
    el(
      'div',
      { className: 'settings-grid' },
      el('label', { className: 'field' }, el('span', null, 'Google Drive 工作目录'), driveInput),
      el('label', { className: 'field' }, el('span', null, '本地代理 (HTTP/SOCKS5)'), proxyInput),
      el('label', { className: 'field' }, el('span', null, '云端大模型缓存策略'), cacheSelect),
    ),
    el(
      'div',
      { className: 'settings-foot' },
      el(
        'div',
        { className: 'settings-checks' },
        el('label', { className: 'switch-label' }, hfCheck, el('span', null, '国内镜像 (hf-mirror)')),
        el('label', { className: 'switch-label' }, commCheck, el('span', null, '仅限商用安全权重')),
      ),
      el(
        'div',
        { className: 'actions' },
        el('button', { className: 'ghost', disabled: ctx.busy || ctx.savingSettings, onclick: () => ctx.onToggleSettings() }, '取消'),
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
    ),
  );
  shell.append(settingsBox);

  const cloudWarn = (s?.cloud?.warnings || []).join('；');
  const bannerText = [ctx.notice, cloudWarn].filter(Boolean).join(' ｜ ');
  shell.append(el('div', { className: 'banner', hidden: !bannerText }, bannerText));

  if (ctx.job) {
    const pres = formatJobPresentation(ctx.job);
    const jobRunning = ctx.job.state === 'running' || ctx.job.state === 'cancelling' || ctx.job.state === 'timing_out';
    const badgeClass = pres.tone === 'err' ? 'err' : (pres.tone === 'ok' ? 'ok' : (pres.tone === 'warn' ? 'warn' : ''));
    const headActions = el('div', { className: 'job-head-actions' });
    headActions.append(
      el(
        'button',
        { className: 'ghost', onclick: () => ctx.onToggleJobLog() },
        ctx.jobLogOpen ? '收起日志' : '查看日志',
      ),
    );
    if (pres.rawLog) {
      headActions.append(copyCmdButton(pres.rawLog, '复制日志'));
    }
    if (jobRunning && ctx.job.canCancel !== false) {
      headActions.append(
        el(
          'button',
          {
            className: 'danger',
            disabled: ctx.cancellingJob || ctx.job.state === 'cancelling',
            onclick: () => ctx.onCancelJob(),
          },
          ctx.cancellingJob || ctx.job.state === 'cancelling' ? '正在停止...' : '取消任务',
        ),
      );
    } else if (!jobRunning) {
      headActions.append(
        el('button', { className: 'ghost', onclick: () => ctx.onCloseJob() }, '关闭'),
      );
    }

    const bodyNodes: Array<Node | null> = [
      el('div', { className: 'job-headline' }, pres.headline),
    ];

    if (jobRunning) {
      const fillAttrs: Record<string, string> = {
        className: pres.percent !== null ? 'job-progress-fill' : 'job-progress-fill is-indeterminate',
      };
      if (pres.percent !== null) {
        fillAttrs.style = `width:${pres.percent}%`;
      }
      bodyNodes.push(
        el(
          'div',
          { className: 'job-progress-wrap' },
          el(
            'div',
            {
              className: 'job-progress-track',
              role: 'progressbar',
              ...(pres.percent !== null ? { 'aria-valuenow': String(pres.percent), 'aria-valuemin': '0', 'aria-valuemax': '100' } : {}),
            },
            el('div', fillAttrs),
          ),
          el(
            'div',
            { className: 'job-meta' },
            el('span', null, pres.detailLine || '正在持续运行中...'),
            pres.stepBadge ? el('span', { className: 'job-step-badge' }, pres.stepBadge) : null,
          ),
        ),
      );
    } else if (pres.detailLine) {
      bodyNodes.push(el('div', { className: 'job-subline' }, pres.detailLine));
    }

    if (pres.hint) {
      bodyNodes.push(el('div', { className: 'job-hint' }, pres.hint));
    }

    if (ctx.jobLogOpen) {
      bodyNodes.push(
        el(
          'div',
          { className: 'job-log-wrap' },
          el('div', { className: 'job-log-head' }, '详细运行日志（排错用 · 不会影响当前进度）'),
          el('pre', { className: 'log' }, pres.rawLog || '暂无更多输出...'),
        ),
      );
    }

    const titleIndicator = jobRunning
      ? el('span', { className: 'spin' })
      : el('span', { className: `status-dot${pres.tone === 'ok' ? ' ok' : (pres.tone === 'warn' || pres.tone === 'err' ? ' warn' : '')}` });

    shell.append(
      el(
        'section',
        { className: `job-drawer is-${pres.tone}` },
        el(
          'div',
          { className: 'job-head' },
          el(
            'div',
            { className: 'job-title-wrap' },
            titleIndicator,
            el('strong', null, ctx.job.label),
            el('span', { className: `badge${badgeClass ? ` ${badgeClass}` : ''}` }, pres.badgeText),
          ),
          headActions,
        ),
        ...bodyNodes,
      ),
    );
  }

  if (!s) {
    shell.append(el('div', { className: 'empty-state' }, '正在准备视频工作台...'));
  } else if (ctx.activeTab === 'setup') {
    shell.append(renderSetupTab(s, ctx));
  } else {
    shell.append(
      renderModeStrip(s, ctx),
      el('div', { className: 'accounts-grid' }, renderColabCard(s, ctx), renderFlowCard(s, ctx), renderLibtvCard(s, ctx)),
      renderEgoTakeoverStrip(s, ctx),
      renderSummaryStrip(s, ctx),
    );
  }

  root.append(shell);
}
