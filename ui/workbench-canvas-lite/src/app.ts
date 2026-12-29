import { el } from './dom';
import {
  attachImageCardMedia,
  attachVideoCardMedia,
  closeMediaPreview,
  initMediaPreview,
  isAnyVideoActive,
  isPreviewOpen,
  releaseAllPlayback,
} from './media-preview';
import type { CanvasTransport, ProjectsListResponse } from './transport';
import { generationSummary, progressPanel } from './progress';
import type {
  CanvasDoc,
  CanvasNode,
  CanvasTake,
  ProjectSummary,
  ProviderItem,
  ProviderTemplate,
  ProvidersResponse,
} from './types';

let activeTransport: CanvasTransport;
const FALLBACK_TEMPLATES: ProviderTemplate[] = [
  {
    id: 'wuwu',
    name: 'Wuwu 视频生成',
    kind: 'wuwu',
    base_url: 'https://wuwu055.top',
    catalog_url: 'https://wuwu055.top/v1/public/catalog.json',
    protocol: 'wuwu-videos',
    download_auth: 'always',
  },
  {
    id: 'orbis',
    name: 'Orbis AI',
    kind: 'orbis',
    base_url: 'https://api.orbiorbi.com',
    catalog_url: 'https://orbiorbi.com/api/catalog/models?currency=CNY',
    protocol: 'auto',
    download_auth: 'same_origin',
  },
  {
    id: 'up8',
    name: 'UpUp（UP8）',
    kind: 'up8',
    base_url: 'https://api.up8.me',
    catalog_url: '',
    protocol: 'up8-generations',
    download_auth: 'never',
  },
  {
    id: '',
    name: 'OpenAI 兼容视频',
    kind: 'custom',
    base_url: 'https://api.example.com',
    catalog_url: '',
    protocol: 'openai-tasks',
    download_auth: 'same_origin',
  },
  {
    id: '',
    name: 'OpenAI 兼容生图',
    kind: 'custom',
    base_url: 'https://api.example.com',
    catalog_url: '',
    protocol: 'openai-images',
    download_auth: 'same_origin',
  },
];

interface AppState {
  progressOpen: boolean;
  projects: ProjectSummary[];
  activeProjectId: string | null;
  canvas: CanvasDoc | null;
  providers: ProviderItem[];
  templates: ProviderTemplate[];
  uploaderMode: string;
  uploaderUrl: string;
  drawerOpen: boolean;
  addFormOpen: boolean;
  addDraft: {
    id: string;
    name: string;
    kind: string;
    base_url: string;
    catalog_url: string;
    protocol: string;
    download_auth: string;
    api_key: string;
  };
  zoom: number;
  panX: number;
  panY: number;
  projectsSig: string;
  canvasSig: string;
  toast: string;
  bootError: string;
  projectsError: string;
}

const state: AppState = {
  progressOpen: false,
  projects: [],
  activeProjectId: null,
  canvas: null,
  providers: [],
  templates: [...FALLBACK_TEMPLATES],
  uploaderMode: 'none',
  uploaderUrl: '',
  drawerOpen: false,
  addFormOpen: false,
  addDraft: {
    id: '',
    name: '',
    kind: 'custom',
    base_url: '',
    catalog_url: '',
    protocol: 'openai-tasks',
    download_auth: 'same_origin',
    api_key: '',
  },
  zoom: 1,
  panX: 36,
  panY: 36,
  projectsSig: '',
  canvasSig: '',
  toast: '',
  bootError: '',
  projectsError: '',
};

let toastTimer: number | null = null;
let pollTimer: number | null = null;
let isPanning = false;
let needsAutoFit = true;
let canvasLoadSeq = 0;
let isSwitchingProject = false;
let switchSeq = 0;
let projectsLoadSeq = 0;
let userSelectedProject = false;
let pendingDeferredRender = false;

function stillHere(project: string, epoch: number): boolean {
  return project === state.activeProjectId && epoch === switchSeq;
}

const MAX_CONCURRENT_VIDEO_LOADS = 2;
let videoQueueGen = 0;
let activeVideoLoads = 0;
const pendingVideoLoads: Array<{ video: HTMLVideoElement; src: string; gen: number }> = [];

function resetVideoLoadQueue() {
  videoQueueGen += 1;
  pendingVideoLoads.length = 0;
  activeVideoLoads = 0;
}

function attachVideoSrcNow(video: HTMLVideoElement, src: string, onDone?: () => void) {
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    window.clearTimeout(timer);
    video.removeEventListener('loadedmetadata', finish);
    video.removeEventListener('loadeddata', finish);
    video.removeEventListener('error', finish);
    onDone?.();
  };
  if (video.getAttribute('src') === src) {
    onDone?.();
    return;
  }
  const timer = window.setTimeout(finish, 1500);
  video.addEventListener('loadedmetadata', finish, { once: true });
  video.addEventListener('loadeddata', finish, { once: true });
  video.addEventListener('error', finish, { once: true });
  video.src = src;
}

function pumpVideoLoadQueue() {
  while (activeVideoLoads < MAX_CONCURRENT_VIDEO_LOADS && pendingVideoLoads.length > 0) {
    const item = pendingVideoLoads.shift()!;
    if (item.gen !== videoQueueGen || !item.video.isConnected) continue;
    if (item.video.getAttribute('src')) continue;
    activeVideoLoads += 1;
    const itemGen = item.gen;
    attachVideoSrcNow(item.video, item.src, () => {
      if (itemGen !== videoQueueGen) return;
      activeVideoLoads = Math.max(0, activeVideoLoads - 1);
      pumpVideoLoadQueue();
    });
  }
}

function enqueueVideoLoad(video: HTMLVideoElement, src: string) {
  const triggerNow = () => {
    if (video.getAttribute('src')) return;
    attachVideoSrcNow(video, src);
  };
  video.addEventListener('pointerdown', triggerNow, { once: true });
  video.addEventListener('play', triggerNow, { once: true });
  pendingVideoLoads.push({ video, src, gen: videoQueueGen });
  if (video.isConnected) {
    pumpVideoLoadQueue();
  }
}

function pauseAllStageVideos() {
  resetVideoLoadQueue();
  releaseAllPlayback({ keepCardMetadata: false });
  const videos = document.querySelectorAll('video');
  for (const node of videos) {
    const v = node as HTMLVideoElement;
    try {
      v.pause();
      v.removeAttribute('src');
      v.load();
    } catch {
      // ignore teardown errors
    }
  }
}

function showToast(msg: string, ms = 2400) {
  state.toast = msg;
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  renderToastOnly();
  toastTimer = window.setTimeout(() => {
    state.toast = '';
    renderToastOnly();
  }, ms);
}

function mediaUrl(projectId: string, take: CanvasTake | null): string | null {
  return activeTransport ? activeTransport.resolveMediaUrl(projectId, take) : null;
}

function attachImgFallback(img: HTMLImageElement, projectId: string, take: CanvasTake | null) {
  if (!take?.local_path || take.exists === false || !activeTransport?.readMediaFallback) return;
  let tried = false;
  const loadFallback = () => {
    if (tried || !activeTransport.readMediaFallback || !take.local_path) return;
    tried = true;
    void activeTransport.readMediaFallback(projectId, take.local_path).then((dataUrl) => {
      if (dataUrl) img.src = dataUrl;
    });
  };
  img.addEventListener('error', loadFallback);
  if (!img.getAttribute('src')) loadFallback();
}

function activeTake(node: CanvasNode): CanvasTake | null {
  if (!node.takes || node.takes.length === 0) return null;
  const idx = Math.max(0, Math.min(node.active_take || 0, node.takes.length - 1));
  return node.takes[idx];
}

function cardWidth(node: CanvasNode): number {
  return node.kind === 'video' ? 296 : 260;
}

function cardCenterOffsetY(node: CanvasNode): number {
  if (node.kind === 'prompt') return 72;
  return 118;
}

function computeProjectsSig(list: ProjectSummary[], activeId: string | null): string {
  return `${activeId || ''}|` + list.map((p) => `${p.id}:${p.updated_at || ''}:${p.node_count}:${p.approved_count}`).join(',');
}

function computeCanvasSig(doc: CanvasDoc | null): string {
  if (!doc) return '';
  if (Number.isInteger(doc.revision)) return `${doc.project_id}|${doc.revision}|${doc.review?.id ?? ''}|${JSON.stringify(doc.jobs ?? [])}`;
  return `${doc.project_id}|${doc.updated_at}|${doc.nodes.length}|${doc.edges.length}|`
    + doc.nodes.map((n) => `${n.id}:${n.status}:${n.approved ? 1 : 0}:${n.active_take}:${n.takes.length}:${Math.round(n.position?.x || 0)},${Math.round(n.position?.y || 0)}`).join(';');
}

function applyViewportTransform() {
  const stage = document.getElementById('canvas-stage');
  const zoomLabel = document.getElementById('zoom-label');
  if (stage) {
    stage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
    const invZoom = Math.min(2.1, Math.max(1, 1 / Math.max(0.25, state.zoom)));
    stage.style.setProperty('--canvas-inv-zoom', invZoom.toFixed(3));
  }
  if (zoomLabel) {
    zoomLabel.textContent = `${Math.round(state.zoom * 100)}%`;
  }
}

function fitViewport() {
  const vp = document.getElementById('canvas-viewport');
  const nodes = state.canvas?.nodes || [];
  if (!vp || nodes.length === 0) {
    state.zoom = 1;
    state.panX = 36;
    state.panY = 36;
    applyViewportTransform();
    return;
  }
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const n of nodes) {
    const x = n.position?.x ?? 60;
    const y = n.position?.y ?? 60;
    const w = cardWidth(n);
    const h = n.kind === 'prompt' ? 150 : 240;
    minX = Math.min(minX, x);
    minY = Math.min(minY, y);
    maxX = Math.max(maxX, x + w);
    maxY = Math.max(maxY, y + h);
  }
  const pad = 48;
  const contentW = Math.max(100, maxX - minX + pad * 2);
  const contentH = Math.max(100, maxY - minY + pad * 2);
  const rect = vp.getBoundingClientRect();
  const nextZoom = Math.max(0.35, Math.min(1.15, Math.min(rect.width / contentW, rect.height / contentH)));
  state.zoom = nextZoom;
  state.panX = (rect.width - (maxX - minX) * nextZoom) / 2 - minX * nextZoom;
  state.panY = (rect.height - (maxY - minY) * nextZoom) / 2 - minY * nextZoom;
  applyViewportTransform();
}

function renderEdgesSvg(): SVGSVGElement {
  const svgNS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgNS, 'svg');
  svg.setAttribute('class', 'edges-svg');
  const nodes = state.canvas?.nodes || [];
  const edges = state.canvas?.edges || [];
  const byId = new Map(nodes.map((n) => [n.id, n]));

  for (const edge of edges) {
    const src = byId.get(edge.source);
    const dst = byId.get(edge.target);
    if (!src || !dst) continue;
    const x1 = (src.position?.x ?? 0) + cardWidth(src);
    const y1 = (src.position?.y ?? 0) + cardCenterOffsetY(src);
    const x2 = dst.position?.x ?? 0;
    const y2 = (dst.position?.y ?? 0) + cardCenterOffsetY(dst);
    const dx = Math.max(48, Math.abs(x2 - x1) * 0.45);
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;

    const path = document.createElementNS(svgNS, 'path');
    path.setAttribute('class', 'edge-path');
    path.setAttribute('d', d);
    svg.append(path);

    if (edge.label) {
      const mx = (x1 + x2) / 2;
      const my = (y1 + y2) / 2;
      const w = Math.max(40, edge.label.length * 10 + 14);
      const rect = document.createElementNS(svgNS, 'rect');
      rect.setAttribute('class', 'edge-label-bg');
      rect.setAttribute('x', String(mx - w / 2));
      rect.setAttribute('y', String(my - 10));
      rect.setAttribute('width', String(w));
      rect.setAttribute('height', '20');
      rect.setAttribute('rx', '10');
      const txt = document.createElementNS(svgNS, 'text');
      txt.setAttribute('class', 'edge-label-text');
      txt.setAttribute('x', String(mx));
      txt.setAttribute('y', String(my));
      txt.textContent = edge.label;
      svg.append(rect, txt);
    }
  }
  return svg;
}

function buildNodeCard(node: CanvasNode, projectId: string): HTMLElement {
  const take = activeTake(node);
  const srcUrl = mediaUrl(projectId, take);
  const posX = node.position?.x ?? 60;
  const posY = node.position?.y ?? 60;

  const card = el('article', {
    className: `card kind-${node.kind}${node.approved ? ' approved' : ''}`,
    'data-node-id': node.id,
    style: `left:${posX}px;top:${posY}px;`,
  });

  const sourceText = take?.source || node.source || '';
  const head = el(
    'div',
    { className: 'card-head' },
    el(
      'div',
      { className: 'card-title-wrap' },
      el('span', { className: `kind-dot ${node.kind}`, 'aria-hidden': 'true' }),
      el('span', { className: 'card-title', title: node.title || node.id }, node.title || node.id),
    ),
    sourceText ? el('span', { className: 'badge' }, sourceText) : null,
  );

  card.append(head);

  // Body
  if (node.kind === 'prompt') {
    card.append(
      el(
        'div',
        {
          className: 'prompt-body',
          title: node.prompt,
        },
        node.prompt || '（暂无提示词）',
      ),
    );
  } else {
    const box = el('div', { className: `media-box${srcUrl ? ' has-media' : ''}` });
    if (node.status === 'generating' && !srcUrl) {
      box.append(el('div', { className: 'placeholder-text' }, el('span', { className: 'pulse-dot' }), '正在调用 API 生成...'));
    } else if (node.kind === 'video' && take && (srcUrl || (take.local_path && take.exists !== false && activeTransport?.readMediaFallback))) {
      attachVideoCardMedia({
        box,
        node,
        projectId,
        take,
        srcUrl,
        enqueueVideoLoad,
        attachVideoSrcNow,
      });
    } else if (/\.(wav|mp3|m4a|aac)$/i.test(take?.local_path ?? '')) {
      box.append(srcUrl ? el('audio', { controls: true, preload: 'none', src: srcUrl }) : el('span', null, '音频素材'));
    } else if (take && (srcUrl || (node.kind !== 'video' && take.local_path && take.exists !== false && activeTransport?.readMediaFallback))) {
      attachImageCardMedia({
        box,
        node,
        projectId,
        take,
        srcUrl,
        attachImgFallback,
      });
    } else {
      box.append(el('div', { className: 'placeholder-text' }, node.kind === 'video' ? '待生成视频' : '待出图'));
    }
    card.append(box);
  }

  if (node.status === 'error' && node.error) {
    card.append(el('div', { className: 'card-err' }, node.error));
  }

  const meta = el('div', { className: 'card-foot' });
  if (node.status === 'generating') meta.append(el('span', { className: 'badge warn' }, '生成中'));
  const model = take?.model || node.model;
  if (model) meta.append(el('span', { className: 'badge', title: model }, model));
  if (take?.duration) meta.append(el('span', null, Number(take.duration).toFixed(1) + 's'));
  if (take?.cost) meta.append(el('span', null, take.cost));
  if (meta.childElementCount) card.append(meta);
  return card;
}

function buildTopbar() {
  const projects = el('select', { className: 'project-picker', 'aria-label': '切换项目',
    disabled: !state.projects.length, onchange: () => void selectProject(projects.value) },
    ...state.projects.map(p => el('option', { value: p.id }, p.title)));
  if (!state.projects.length) projects.append(el('option', { value: '' }, '素材画布'));
  projects.value = state.activeProjectId ?? '';
  const summary = generationSummary(state.canvas);
  return el('header', { className: 'topbar' }, projects,
    el('button', { className: 'btn ghost progress-toggle', 'aria-expanded': String(state.progressOpen),
      onclick: () => {
        state.progressOpen = !state.progressOpen;
        renderOverlayOnly();
      },
    }, '生成进度', summary.active ? el('span', { className: 'badge warn' }, String(summary.active)) : null),
    el('button', { className: 'btn api-settings', onclick: async (event: Event) => {
      const button = event.currentTarget as HTMLButtonElement;
      button.disabled = true;
      state.progressOpen = false;
      state.drawerOpen = true;
      try {
        await loadProviders();
      } catch {
        showToast('未能读取最新渠道配置');
      } finally {
        button.disabled = false;
        renderOverlayOnly();
      }
    } }, 'API 渠道'));
}

function buildViewport(): HTMLElement {
  const vp = el('section', { id: 'canvas-viewport', className: 'viewport', 'aria-label': '项目画布' });
  const stage = el('div', { id: 'canvas-stage', className: 'stage' });
  stage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
  stage.style.setProperty('--canvas-inv-zoom', Math.min(2.1, Math.max(1, 1 / Math.max(0.25, state.zoom))).toFixed(3));

  if (state.canvas && state.canvas.nodes.length > 0 && state.activeProjectId) {
    stage.append(renderEdgesSvg());
    for (const node of state.canvas.nodes) {
      stage.append(buildNodeCard(node, state.activeProjectId));
    }
  } else {
    const title = isSwitchingProject
      ? '正在切换项目...'
      : (state.bootError
        ? '画布加载失败'
        : (state.activeProjectId ? '当前画布为空' : '还没有画布项目'));
    const desc = isSwitchingProject
      ? '正在读取该项目的节点与素材...'
      : (state.bootError
        ? `${state.bootError}（正在自动重试）`
        : (state.activeProjectId
          ? '在对话里告诉 Agent 想做什么，参考素材和生成结果会在这里连起来。'
          : '在对话里开始制作，项目和素材会自动显示在这里。'));
    vp.append(
      el(
        'div',
        { className: 'empty-center' },
        el('div', { className: 'empty-card' }, el('h2', null, title), el('p', null, desc)),
      ),
    );
  }

  vp.append(stage);

  // Pan on empty canvas drag
  vp.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    if ((e.target as HTMLElement).closest('.card, .zoom-bar, .empty-card')) return;
    isPanning = true;
    vp.classList.add('panning');
    const sx = e.clientX;
    const sy = e.clientY;
    const ox = state.panX;
    const oy = state.panY;
    vp.setPointerCapture(e.pointerId);

    const onMove = (ev: PointerEvent) => {
      state.panX = ox + (ev.clientX - sx);
      state.panY = oy + (ev.clientY - sy);
      applyViewportTransform();
    };
    const onUp = () => {
      isPanning = false;
      vp.classList.remove('panning');
      vp.removeEventListener('pointermove', onMove);
      vp.removeEventListener('pointerup', onUp);
      vp.removeEventListener('pointercancel', onUp);
    };
    vp.addEventListener('pointermove', onMove);
    vp.addEventListener('pointerup', onUp);
    vp.addEventListener('pointercancel', onUp);
  });

  // Wheel zoom around cursor
  vp.addEventListener('wheel', (e) => {
    e.preventDefault();
    const rect = vp.getBoundingClientRect();
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    const factor = e.deltaY < 0 ? 1.1 : 0.91;
    const nextZoom = Math.max(0.25, Math.min(2.2, state.zoom * factor));
    const ratio = nextZoom / state.zoom;
    state.panX = cx - (cx - state.panX) * ratio;
    state.panY = cy - (cy - state.panY) * ratio;
    state.zoom = nextZoom;
    applyViewportTransform();
  }, { passive: false });

  const zoomBar = el(
    'div',
    { className: 'zoom-bar' },
    el('button', { type: 'button', className: 'btn xs ghost', 'aria-label': '缩小', onclick: () => { state.zoom = Math.max(0.25, state.zoom / 1.15); applyViewportTransform(); } }, '−'),
    el('span', { id: 'zoom-label', className: 'zoom-label' }, `${Math.round(state.zoom * 100)}%`),
    el('button', { type: 'button', className: 'btn xs ghost', 'aria-label': '放大', onclick: () => { state.zoom = Math.min(2.2, state.zoom * 1.15); applyViewportTransform(); } }, '+'),
    el('button', { type: 'button', className: 'btn xs ghost', onclick: () => fitViewport() }, '适应'),
  );
  vp.append(zoomBar);
  return vp;
}

function modelModalityLabel(modality?: string): string {
  const kind = (modality || '').trim().toLowerCase();
  if (kind === 'image') return '图片';
  if (kind === 'video') return '视频';
  return '';
}

function modelSettings(provider: ProviderItem) {
  const models = provider.models ?? [];
  const list = el('div', { className: 'model-list' });
  for (const m of models) {
    const prices = (m.offerings ?? []).map(o => {
      const price = o.pricing;
      const label = price?.summary || (price?.base != null ? price.base + ' ' + (price.currency || '') : '未报价');
      return [o.route_name, price?.local ? '本地估价' : '', label].filter(Boolean).join(' · ');
    });
    const rawId = (m.id || '').trim();
    const displayName = (m.display_name || '').trim();
    const hasDistinctName = Boolean(displayName && displayName !== rawId);
    const kindLabel = modelModalityLabel(m.modality);
    const head = el(
      'div',
      { className: 'model-head' },
      el('span', { className: 'model-name' }, hasDistinctName ? displayName : rawId),
      kindLabel ? el('span', { className: 'model-kind' }, kindLabel) : null,
    );
    list.append(
      el(
        'div',
        { className: 'model-item' },
        head,
        el('small', { className: 'model-price' }, prices.join(' / ') || '未报价'),
        hasDistinctName && rawId ? el('code', { className: 'model-id', title: rawId }, rawId) : null,
      ),
    );
  }
  const section = el('details', { className: 'adv-box model-settings' },
    el('summary', null, '模型与价格'), list);
  if (provider.kind !== 'custom') {
    if (!models.length) list.append(el('p', null, '同步目录后查看渠道报价。'));
    return section;
  }
  const choices = el('datalist', { id: 'models-' + provider.id },
    ...models.map(m => el('option', { value: m.id })));
  const id = el('input', { className: 'input', placeholder: '模型 ID', 'aria-label': '模型 ID', required: true, list: choices.id });
  const amount = el('input', { className: 'input', type: 'number', min: 0, step: 'any',
    required: true, placeholder: '单价', 'aria-label': '单价' });
  const currency = el('input', { className: 'input', required: true, value: 'CNY', 'aria-label': '币种或积分', placeholder: 'CNY / credits' });
  const mode = el('select', { className: 'select', 'aria-label': '计价方式' },
    el('option', { value: 'fixed_request' }, '按次'), el('option', { value: 'per_second' }, '按秒'));
  const submit = el('button', { className: 'btn xs primary', type: 'submit' }, '保存估价');
  const clear = el('button', { className: 'btn xs', type: 'button', hidden: true }, '移除估价');
  id.oninput = () => {
    const rate = models.find(m => m.id === id.value.trim())?.local_rate;
    clear.hidden = !rate;
    amount.value = rate ? String(rate.base) : '';
    currency.value = rate?.currency || 'CNY';
    mode.value = rate?.mode || 'fixed_request';
  };
  async function save(remove: boolean) {
    submit.disabled = clear.disabled = true;
    try {
      const model_rate = { model: id.value.trim(), amount: Number(amount.value), currency: currency.value.trim(),
        mode: mode.value, clear: remove };
      const result = await activeTransport.saveProviders({ providers: [{ id: provider.id, model_rate }] });
      if (result.error || !result.providers) throw new Error(result.error || '保存失败');
      state.providers = result.providers;
      const updated = result.providers.find(p => p.id === provider.id);
      if (updated) {
        const next = modelSettings(updated);
        next.open = true;
        const count = section.closest('.prov-card')?.querySelector('.model-count');
        if (count) count.textContent = (updated.model_count || 0) + ' 模型';
        section.replaceWith(next);
      }
      showToast(remove ? '已移除本地估价' : '已保存本地估价');
    } catch (error) {
      showToast(String(error));
    } finally {
      submit.disabled = clear.disabled = false;
    }
  }
  clear.onclick = () => void save(true);
  section.append(el('form', { className: 'adv-content', onsubmit: (event: Event) => {
    event.preventDefault();
    if (!submit.disabled) void save(false);
  } }, el('small', null, '可录入自定义模型。渠道有报价时优先使用渠道报价。'),
    id, choices, el('div', { className: 'grid-2' }, amount, currency), mode,
    el('div', { className: 'tpl-row' }, submit, clear)));
  return section;
}

function buildProviderDrawer(): DocumentFragment {
  const frag = document.createDocumentFragment();
  if (!state.drawerOpen) return frag;

  const backdrop = el('div', {
    className: 'drawer-backdrop',
    onclick: () => {
      state.drawerOpen = false;
      renderOverlayOnly();
    },
  });

  const body = el('div', { className: 'drawer-body' });

  if (state.providers.length === 0) {
    body.append(el('div', { className: 'stats', style: 'line-height:1.55' }, '当前未配置 API 渠道。只用 MJ/Flow 等网页订阅可留空；想让 Agent 直调 API，在下方添加即可。'));
  } else {
    for (const p of state.providers) {
      const nameInput = el('input', { className: 'input', value: p.name || p.id, 'aria-label': '渠道名称' }) as HTMLInputElement;
      const baseInput = el('input', { className: 'input', value: p.base_url || '', 'aria-label': 'Base URL' }) as HTMLInputElement;
      const keyInput = el('input', {
        className: 'input',
        type: 'password',
        placeholder: p.has_api_key ? `已存 ${p.api_key_masked || '***'}（留空保持不变）` : '填入 API Key',
        'aria-label': 'API Key',
      }) as HTMLInputElement;

      body.append(
        el(
          'div',
          { className: 'prov-card' },
          el(
            'div',
            { className: 'prov-card-head' },
            el(
              'div',
              { className: 'prov-title-line' },
              el('strong', null, p.name || p.id),
              p.has_api_key ? el('span', { className: 'badge ok' }, p.api_key_masked || '已配 Key') : el('span', { className: 'badge warn' }, '未填 Key'),
              el('span', { className: 'badge model-count' }, `${p.model_count || 0} 模型`),
            ),
            el(
              'button',
              {
                type: 'button',
                className: 'btn xs danger',
                onclick: () => void handleRemoveProvider(p.id),
              },
              '删除',
            ),
          ),
          el('label', { className: 'field-label' }, '显示名称', nameInput),
          el('label', { className: 'field-label' }, 'Base URL', baseInput),
          el('label', { className: 'field-label' }, 'API Key', keyInput),
          el(
            'div',
            { className: 'prov-actions' },
            el(
              'div',
              { className: 'prov-actions-left' },
              el('button', { type: 'button', className: 'btn xs', onclick: () => void handleSyncProvider(p.id) }, '同步目录'),
              el('button', { type: 'button', className: 'btn xs', onclick: () => void handleTestProvider(p.id) }, '测连通'),
            ),
            el(
              'div',
              { className: 'prov-actions-right' },
              el(
                'button',
                {
                  type: 'button',
                  className: 'btn xs primary',
                  onclick: () => void handleSaveProvider({
                    id: p.id,
                    name: nameInput.value.trim() || p.id,
                    kind: p.kind,
                    base_url: baseInput.value.trim(),
                    catalog_url: p.catalog_url || '',
                    protocol: p.protocol || 'openai-tasks',
                    download_auth: p.download_auth || 'same_origin',
                    ...(keyInput.value.trim() ? { api_key: keyInput.value.trim() } : {}),
                  }),
                },
                '保存',
              ),
            ),
          ),
          modelSettings(p),
        ),
      );
    }
  }

  // Add provider section
  const addBox = el('div', { className: 'add-box' });
  addBox.append(el('div', { className: 'section-label' }, '添加 API 渠道（可选快速模板）'));
  const tplRow = el('div', { className: 'tpl-row' });
  for (const tpl of state.templates) {
    tplRow.append(
      el(
        'button',
        {
          type: 'button',
          className: 'btn xs',
          onclick: () => {
            state.addFormOpen = true;
            state.addDraft = {
              id: tpl.id || '',
              name: tpl.name || '',
              kind: tpl.kind || 'custom',
              base_url: tpl.base_url || '',
              catalog_url: tpl.catalog_url || '',
              protocol: tpl.protocol || 'openai-tasks',
              download_auth: tpl.download_auth || 'same_origin',
              api_key: '',
            };
            renderOverlayOnly();
          },
        },
        `+ ${tpl.name || tpl.id || '模板'}`,
      ),
    );
  }
  tplRow.append(
    el(
      'button',
      {
        type: 'button',
        className: 'btn xs',
        onclick: () => {
          state.addFormOpen = !state.addFormOpen;
          renderOverlayOnly();
        },
      },
      state.addFormOpen ? '收起表单' : '+ 手动添加',
    ),
  );
  addBox.append(tplRow);

  if (state.addFormOpen) {
    const idIn = el('input', { className: 'input', placeholder: '例如 myapi', value: state.addDraft.id }) as HTMLInputElement;
    const nameIn = el('input', { className: 'input', placeholder: '显示名称', value: state.addDraft.name }) as HTMLInputElement;
    const baseIn = el('input', { className: 'input', placeholder: 'https://api.example.com', value: state.addDraft.base_url }) as HTMLInputElement;
    const protoSel = el('select', { className: 'select' }) as HTMLSelectElement;
    for (const [val, label] of [
      ['wuwu-videos', 'Wuwu /v1/videos'],
      ['auto', '自动 (Orbis)'],
      ['up8-generations', 'UpUp（UP8） /v1/generations'],
      ['openai-tasks', 'OpenAI 异步任务'],
      ['openai-images', 'OpenAI 兼容生图'],
    ]) {
      protoSel.append(el('option', { value: val }, label));
    }
    protoSel.value = state.addDraft.protocol || 'openai-tasks';
    const keyIn = el('input', { className: 'input', type: 'password', placeholder: '粘贴 API Key（可先留空）', value: state.addDraft.api_key }) as HTMLInputElement;

    idIn.addEventListener('input', () => { state.addDraft.id = idIn.value; });
    nameIn.addEventListener('input', () => { state.addDraft.name = nameIn.value; });
    baseIn.addEventListener('input', () => { state.addDraft.base_url = baseIn.value; });
    protoSel.addEventListener('change', () => {
      const nextProto = protoSel.value;
      state.addDraft.protocol = nextProto;
      if (nextProto === 'up8-generations') {
        state.addDraft.kind = 'up8';
        state.addDraft.download_auth = 'never';
        state.addDraft.catalog_url = '';
        if (!state.addDraft.base_url || state.addDraft.base_url === 'https://api.example.com') {
          state.addDraft.base_url = 'https://api.up8.me';
          baseIn.value = state.addDraft.base_url;
        }
      } else if (nextProto === 'wuwu-videos') {
        state.addDraft.kind = 'wuwu';
        state.addDraft.download_auth = 'always';
      } else if (nextProto === 'auto') {
        state.addDraft.kind = /orbiorbi\.com/i.test(state.addDraft.base_url) ? 'orbis' : 'custom';
        state.addDraft.download_auth = 'same_origin';
      } else {
        state.addDraft.kind = 'custom';
        state.addDraft.download_auth = 'same_origin';
      }
    });
    keyIn.addEventListener('input', () => { state.addDraft.api_key = keyIn.value; });

    addBox.append(
      el('div', { className: 'grid-2' },
        el('label', { className: 'field-label' }, '渠道 ID', idIn),
        el('label', { className: 'field-label' }, '名称', nameIn),
      ),
      el('label', { className: 'field-label' }, 'Base URL', baseIn),
      el('div', { className: 'grid-2' },
        el('label', { className: 'field-label' }, '协议', protoSel),
        el('label', { className: 'field-label' }, 'API Key', keyIn),
      ),
      el(
        'button',
        {
          type: 'button',
          className: 'btn primary',
          onclick: () => void handleAddProviderSubmit(),
        },
        '确认添加',
      ),
    );
  }
  body.append(addBox);

  // Collapsed uploader settings
  const modeSel = el('select', { className: 'select' }) as HTMLSelectElement;
  for (const [val, label] of [
    ['none', '关闭（默认，不上传本地原图）'],
    ['custom_http', '自定义私有上传接口'],
  ]) {
    modeSel.append(el('option', { value: val }, label));
  }
  if (['litterbox', 'uguu'].includes(state.uploaderMode)) {
    modeSel.append(el('option', { value: state.uploaderMode }, state.uploaderMode));
  }
  modeSel.value = state.uploaderMode || 'none';
  const epIn = el('input', { className: 'input', placeholder: 'https://your-upload.example/api', value: state.uploaderUrl || '' }) as HTMLInputElement;
  const adv = el(
    'details',
    { className: 'adv-box' },
    el('summary', null, '高级：本地参考图公网图床'),
    el(
      'div',
      { className: 'adv-content' },
      el('label', { className: 'field-label' }, '上传方式', modeSel),
      el('label', { className: 'field-label' }, '上传接口（仅自定义模式）', epIn),
      el(
        'button',
        {
          type: 'button',
          className: 'btn xs',
          onclick: () => void handleSaveUploader(modeSel.value, epIn.value.trim()),
        },
        '保存图床设置',
      ),
    ),
  );
  body.append(adv);

  const drawer = el(
    'aside',
    { className: 'drawer', role: 'dialog', 'aria-label': 'API 渠道设置' },
    el(
      'div',
      { className: 'drawer-head' },
      el('h2', null, 'API 渠道'),
      el('button', { type: 'button', className: 'btn xs ghost', onclick: () => { state.drawerOpen = false; renderOverlayOnly(); } }, '关闭'),
    ),
    body,
  );
  frag.append(backdrop, drawer);
  return frag;
}

function renderOverlayOnly() {
  const host = document.getElementById('overlay-root');
  if (!host) return;
  document.querySelector('.progress-toggle')?.setAttribute('aria-expanded', String(state.progressOpen));
  if (state.progressOpen) {
    const scroll = host.querySelector('.progress-body')?.scrollTop ?? 0;
    host.replaceChildren(progressPanel(state.canvas, () => {
      state.progressOpen = false;
      renderOverlayOnly();
    }));
    const body = host.querySelector('.progress-body');
    if (body) body.scrollTop = scroll;
  } else host.replaceChildren(buildProviderDrawer());
}

function renderToastOnly() {
  const old = document.getElementById('toast-el');
  if (old) old.remove();
  if (!state.toast) return;
  document.body.append(el('div', { id: 'toast-el', className: 'toast', role: 'status' }, state.toast));
}

function renderAll() {
  const app = document.getElementById('app');
  if (!app) return;
  resetVideoLoadQueue();
  if (!isPreviewOpen()) {
    releaseAllPlayback({ keepCardMetadata: false });
  }
  pendingDeferredRender = false;
  app.replaceChildren(
    el(
      'div',
      { className: 'shell' },
      buildTopbar(),
      state.projectsError ? el('div', { className: 'load-error', role: 'status' }, `项目列表读取失败：${state.projectsError}`) : null,
      state.bootError ? el('div', { className: 'load-error', role: 'status' }, state.bootError) : null,
      el('div', { className: 'workspace' }, buildViewport()),
    ),
    el('div', { id: 'overlay-root' }),
  );
  pumpVideoLoadQueue();
  renderOverlayOnly();
  renderToastOnly();
  if (needsAutoFit && state.canvas && state.canvas.nodes.length > 0) {
    needsAutoFit = false;
    requestAnimationFrame(() => fitViewport());
  }
}

function resetProject(projectId: string | null) {
  closeMediaPreview();
  pendingDeferredRender = false;
  state.progressOpen = false;
  switchSeq += 1;
  isSwitchingProject = false;
  isPanning = false;
  pauseAllStageVideos();
  state.activeProjectId = projectId;
  state.canvas = null;
  state.canvasSig = '';
  state.projectsSig = computeProjectsSig(state.projects, projectId);
  state.bootError = '';
  needsAutoFit = true;
}

async function selectProject(projectId: string) {
  if (state.activeProjectId === projectId && state.canvas?.project_id === projectId && !isSwitchingProject) return;
  userSelectedProject = true;
  resetProject(projectId);
  const mySwitch = switchSeq;
  isSwitchingProject = true;
  saveBootCache();
  renderAll();
  try {
    await loadCanvas(projectId, true);
    if (mySwitch === switchSeq && state.activeProjectId === projectId && state.bootError) {
      showToast(`切换项目失败：${state.bootError}`, 3200);
    }
  } finally {
    if (mySwitch === switchSeq) {
      isSwitchingProject = false;
      renderAll();
    }
  }
}

async function loadProjects(): Promise<boolean> {
  const seq = ++projectsLoadSeq;
  const epoch = switchSeq;
  const res = await activeTransport.getProjects().catch((error): ProjectsListResponse => ({ error: String(error) }));
  if (res.aborted || seq !== projectsLoadSeq || epoch !== switchSeq || state.drawerOpen || isPreviewOpen()) return false;
  if (res.error || !Array.isArray(res.projects)) {
    const msg = res.error || '项目列表响应异常';
    const changed = state.projectsError !== msg;
    state.projectsError = msg;
    return changed;
  }
  const previousError = state.projectsError;
  state.projectsError = '';
  const nextActive = !userSelectedProject && res.active_project_id
    ? res.active_project_id : state.activeProjectId && res.projects.some((p) => p.id === state.activeProjectId)
    ? state.activeProjectId
    : (res.active_project_id || res.projects[0]?.id || null);
  const sig = computeProjectsSig(res.projects, nextActive);
  const changed = Boolean(previousError) || sig !== state.projectsSig;
  if (nextActive !== state.activeProjectId) resetProject(nextActive);
  state.projects = res.projects;
  state.activeProjectId = nextActive;
  state.projectsSig = sig;
  return changed;
}

async function loadCanvas(projectId: string, force = false): Promise<boolean> {
  const seq = ++canvasLoadSeq;
  const epoch = switchSeq;
  const res = await activeTransport.getCanvas(projectId).catch((error) => ({ error: String(error), canvas: undefined, aborted: false }));
  if (res.aborted) return false;
  if (seq !== canvasLoadSeq || !stillHere(projectId, epoch) || state.drawerOpen || (!force && isPreviewOpen())) return false;
  if (res.error || res.canvas?.project_id !== projectId) {
    const msg = res.error || '画布加载失败';
    const changed = state.bootError !== msg;
    state.bootError = msg;
    return changed;
  }
  const previousError = state.bootError;
  state.bootError = '';
  if (state.canvas && res.canvas.revision < state.canvas.revision) return Boolean(previousError);
  const sig = computeCanvasSig(res.canvas);
  if (!force && sig === state.canvasSig) return Boolean(previousError);
  state.canvas = res.canvas;
  state.canvasSig = sig;
  return true;
}

async function loadProviders(): Promise<void> {
  const res = await activeTransport.getProviders();
  if (res.error || !Array.isArray(res.providers)) return;
  state.providers = res.providers;
  if (Array.isArray(res.templates) && res.templates.length > 0) {
    state.templates = res.templates;
  }
  state.uploaderMode = res.uploader?.mode || 'none';
  state.uploaderUrl = res.uploader?.url || '';
}

async function handleSaveProvider(patch: Record<string, unknown>) {
  if (!patch.base_url || !/^https?:\/\//i.test(String(patch.base_url))) {
    showToast('Base URL 须以 http:// 或 https:// 开头');
    return;
  }
  const res = await activeTransport.saveProviders({ providers: [patch] });
  if (res.error || !Array.isArray(res.providers)) {
    showToast(`保存失败：${res.error || '未知错误'}`);
    return;
  }
  state.providers = res.providers;
  renderAll();
  showToast('已保存渠道设置');
}

async function handleAddProviderSubmit() {
  const id = state.addDraft.id.trim().toLowerCase();
  const baseUrl = state.addDraft.base_url.trim();
  if (!/^[a-z0-9][a-z0-9_-]{0,48}$/.test(id)) {
    showToast('渠道 ID 仅支持小写字母、数字、-、_');
    return;
  }
  if (!/^https?:\/\//i.test(baseUrl)) {
    showToast('Base URL 须以 http:// 或 https:// 开头');
    return;
  }
  const protocol = state.addDraft.protocol || 'openai-tasks';
  const kind = protocol === 'up8-generations' ? 'up8' : (state.addDraft.kind || 'custom');
  const downloadAuth = protocol === 'up8-generations' ? 'never' : (state.addDraft.download_auth || 'same_origin');
  const patch: Record<string, unknown> = {
    id,
    name: state.addDraft.name.trim() || id,
    kind,
    base_url: baseUrl,
    catalog_url: protocol === 'up8-generations' ? '' : (state.addDraft.catalog_url || ''),
    protocol,
    download_auth: downloadAuth,
    enabled: true,
  };
  if (state.addDraft.api_key.trim()) {
    patch.api_key = state.addDraft.api_key.trim();
  }
  const res = await activeTransport.saveProviders({ providers: [patch] });
  if (res.error || !Array.isArray(res.providers)) {
    showToast(`添加失败：${res.error || '未知错误'}`);
    return;
  }
  state.providers = res.providers;
  state.addFormOpen = false;
  state.addDraft = {
    id: '',
    name: '',
    kind: 'custom',
    base_url: '',
    catalog_url: '',
    protocol: 'openai-tasks',
    download_auth: 'same_origin',
    api_key: '',
  };
  renderAll();
  showToast(`已添加渠道 ${id}`);
}

async function handleRemoveProvider(id: string) {
  const res = await activeTransport.saveProviders({ remove_ids: [id] });
  if (res.error || !Array.isArray(res.providers)) {
    showToast(`删除失败：${res.error || '未知错误'}`);
    return;
  }
  if (res.providers.some((p) => p.id === id)) {
    showToast('后端仍未移除该渠道，请重开侧栏后再试');
    return;
  }
  state.providers = res.providers;
  renderAll();
  showToast(`已删除渠道 ${id}`);
}

async function handleSyncProvider(id: string) {
  showToast('正在同步模型目录...');
  const res = await activeTransport.syncProvider(id);
  if (res.error || res.status === 'failed') {
    showToast(`同步失败：${res.error || '请检查地址或网络'}`);
    return;
  }
  await loadProviders();
  renderAll();
  const count = res.results?.[0]?.count;
  showToast(count !== undefined ? `目录已同步（${count} 模型）` : '目录同步完成');
}

async function handleTestProvider(id: string) {
  showToast('正在检测连通性（不扣费）...');
  const res = await activeTransport.testProvider(id);
  if (res.status === 'ok') {
    const balance = res.balance_points !== undefined && res.balance_points !== null
      ? `，余额 ${res.balance_points} 积分`
      : (res.account_ok === false ? '，余额未可读' : '');
    const extra = res.auth_ok ? `鉴权通过（可见 ${res.auth_model_count ?? 0} 模型${balance}）` : '目录可达';
    showToast(`${id} 连通正常：${extra}`);
  } else {
    showToast(`检测未通过：${res.auth_error || res.error || res.message || '请检查 Key 和地址'}`);
  }
}

async function handleSaveUploader(mode: string, url: string) {
  if (mode === 'custom_http' && !/^https?:\/\//i.test(url)) {
    showToast('请填写上传接口地址');
    return;
  }
  const res = await activeTransport.saveProviders({
    uploader: { mode, url },
  });
  if (res.error) {
    showToast(`保存失败：${res.error}`);
    return;
  }
  state.uploaderMode = res.uploader?.mode || mode;
  state.uploaderUrl = res.uploader?.url || url;
  showToast('已更新图床设置');
}

async function refreshAll(force = false) {
  if (state.drawerOpen || (!force && isAnyVideoActive())) return;
  const projChanged = await loadProjects();
  if (isSwitchingProject || state.drawerOpen) return;
  if (!force && isAnyVideoActive()) {
    if (projChanged) pendingDeferredRender = true;
    return;
  }
  const epoch = switchSeq;
  const canvasChanged = state.activeProjectId ? await loadCanvas(state.activeProjectId, force) : false;
  if (epoch !== switchSeq || state.drawerOpen) return;
  const needsRender = force || projChanged || canvasChanged || pendingDeferredRender;
  if (!needsRender) return;
  if (!force && isAnyVideoActive()) {
    pendingDeferredRender = true;
    return;
  }
  renderAll();
}

function schedulePoll() {
  if (pollTimer !== null) window.clearTimeout(pollTimer);
  pollTimer = window.setTimeout(async () => {
    try {
      if (!isPanning && !isSwitchingProject && !isAnyVideoActive() && !document.hidden) {
        if (pendingDeferredRender && !state.drawerOpen) {
          renderAll();
        } else {
          await refreshAll();
        }
      }
    } finally {
      schedulePoll();
    }
  }, 2500);
}

window.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !isPreviewOpen() && (state.drawerOpen || state.progressOpen)) {
    state.drawerOpen = state.progressOpen = false;
    renderOverlayOnly();
  }
});

const BOOT_CACHE_KEY = 'openedit_canvas_boot_v1';

function readBootCache() {
  try {
    const raw = window.localStorage.getItem(BOOT_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as {
      projects?: ProjectSummary[];
      activeProjectId?: string | null;
      providers?: ProviderItem[];
      templates?: ProviderTemplate[];
      uploaderMode?: string;
      uploaderUrl?: string;
    };
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

function saveBootCache() {
  try {
    window.localStorage.setItem(BOOT_CACHE_KEY, JSON.stringify({
      projects: state.projects,
      activeProjectId: state.activeProjectId,
      providers: state.providers,
      templates: state.templates,
      uploaderMode: state.uploaderMode,
      uploaderUrl: state.uploaderUrl,
    }));
  } catch {
    // ignore storage limits / opaque origin
  }
}

export function mountCanvasApp(transport: CanvasTransport) {
  activeTransport = transport;
  initMediaPreview({
    getCanvas: () => state.canvas,
    getProjectId: () => state.activeProjectId,
    getTransport: () => activeTransport,
    resolveMediaUrl: mediaUrl,
    showToast,
  });
  let receivedBootData = false;
  let fallbackTimer: number | null = null;
  let pollStarted = false;

  const ensurePoll = () => {
    if (!pollStarted) {
      pollStarted = true;
      schedulePoll();
    }
  };

  const cached = readBootCache();
  if (cached) {
    if (Array.isArray(cached.projects)) {
      state.projects = cached.projects;
      state.activeProjectId = cached.activeProjectId || cached.projects[0]?.id || null;
      state.projectsSig = computeProjectsSig(state.projects, state.activeProjectId);
    }
    if (Array.isArray(cached.providers)) state.providers = cached.providers;
    if (Array.isArray(cached.templates) && cached.templates.length > 0) state.templates = cached.templates;
    if (typeof cached.uploaderMode === 'string') state.uploaderMode = cached.uploaderMode;
    if (typeof cached.uploaderUrl === 'string') state.uploaderUrl = cached.uploaderUrl;
  }

  const applyInitial = () => {
    const boot = transport.getInitialData?.();
    if (!boot) return false;
    let applied = false;
    if (boot.projects && Array.isArray(boot.projects.projects)) {
      const nextActive = userSelectedProject ? state.activeProjectId : boot.projects.active_project_id || boot.projects.projects[0]?.id || null;
      state.projects = boot.projects.projects;
      if (nextActive !== state.activeProjectId) resetProject(nextActive);
      state.projectsSig = computeProjectsSig(state.projects, nextActive);
      applied = true;
    }
    if (boot.providers && Array.isArray(boot.providers.providers)) {
      state.providers = boot.providers.providers;
      if (Array.isArray(boot.providers.templates) && boot.providers.templates.length > 0) {
        state.templates = boot.providers.templates;
      }
      state.uploaderMode = boot.providers.uploader?.mode || 'none';
      state.uploaderUrl = boot.providers.uploader?.url || '';
      applied = true;
    }
    if (!userSelectedProject && !state.canvas && boot.active_canvas?.canvas?.project_id === state.activeProjectId) {
      state.canvas = boot.active_canvas.canvas;
      state.canvasSig = computeCanvasSig(state.canvas);
      needsAutoFit = true;
      applied = true;
    }
    if (applied) {
      receivedBootData = true;
      if (fallbackTimer !== null) {
        window.clearTimeout(fallbackTimer);
        fallbackTimer = null;
      }
      saveBootCache();
    }
    return applied;
  };

  transport.onExternalUpdate?.(() => {
    if (state.drawerOpen || isAnyVideoActive()) {
      pendingDeferredRender = true;
      return;
    }
    if (receivedBootData || userSelectedProject) {
      void refreshAll();
      ensurePoll();
      return;
    }
    applyInitial();
    if (state.activeProjectId && !state.canvas) {
      void loadCanvas(state.activeProjectId, true).then(() => {
        renderAll();
        ensurePoll();
      });
    } else {
      renderAll();
      ensurePoll();
    }
  });

  applyInitial();
  renderAll();

  if (transport.mode === 'mcp') {
    if (receivedBootData) {
      ensurePoll();
    } else {
      fallbackTimer = window.setTimeout(() => {
        fallbackTimer = null;
        if (receivedBootData) return;
        void (async () => {
          await Promise.all([loadProjects(), loadProviders()]);
          if (state.activeProjectId) {
            await loadCanvas(state.activeProjectId, true);
          }
          saveBootCache();
          renderAll();
          ensurePoll();
        })();
      }, 900);
    }
  } else {
    void (async () => {
      try {
        await Promise.all([loadProjects(), loadProviders()]);
        if (state.activeProjectId) {
          await loadCanvas(state.activeProjectId, true);
        }
        saveBootCache();
        renderAll();
      } catch (err) {
        state.bootError = err instanceof Error ? err.message : String(err);
        renderAll();
        showToast(`加载画布失败：${state.bootError}`, 4000);
      } finally {
        ensurePoll();
      }
    })();
  }
}
