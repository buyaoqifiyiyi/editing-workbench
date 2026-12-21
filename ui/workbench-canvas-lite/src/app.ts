import type { CanvasTransport } from './transport';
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
  sidebarOpen: boolean;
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
  confirmDeleteProj: string | null;
  lightboxNodeId: string | null;
  theaterNodeId: string | null;
  theaterStartTime: number;
  zoom: number;
  panX: number;
  panY: number;
  projectsSig: string;
  canvasSig: string;
  toast: string;
  newProjTitle: string;
  bootError: string;
}

const state: AppState = {
  sidebarOpen: true,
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
  confirmDeleteProj: null,
  lightboxNodeId: null,
  theaterNodeId: null,
  theaterStartTime: 0,
  zoom: 1,
  panX: 36,
  panY: 36,
  projectsSig: '',
  canvasSig: '',
  toast: '',
  newProjTitle: '',
  bootError: '',
};

let toastTimer: number | null = null;
let pollTimer: number | null = null;
let isDragging = false;
let isPanning = false;
let needsAutoFit = true;
let canvasLoadSeq = 0;
let isSwitchingProject = false;
let switchSeq = 0;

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
    if (item.video.getAttribute('src') === item.src) continue;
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
    if (video.getAttribute('src') === src) return;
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

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs?: Record<string, unknown> | null,
  ...children: Array<Node | string | null | undefined | false>
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'className') node.className = String(v);
      else if (k === 'value') (node as HTMLInputElement).value = String(v);
      else if (k === 'checked') (node as HTMLInputElement).checked = Boolean(v);
      else if (k === 'disabled') (node as HTMLButtonElement).disabled = Boolean(v);
      else if (k.startsWith('on') && typeof v === 'function') {
        node.addEventListener(k.slice(2).toLowerCase(), v as EventListener);
      } else {
        node.setAttribute(k, String(v === true ? '' : v));
      }
    }
  }
  for (const child of children) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === 'string' ? document.createTextNode(child) : child);
  }
  return node;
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
  return `${doc.project_id}|${doc.updated_at}|${doc.nodes.length}|${doc.edges.length}|`
    + doc.nodes.map((n) => `${n.id}:${n.status}:${n.approved ? 1 : 0}:${n.active_take}:${n.takes.length}:${Math.round(n.position?.x || 0)},${Math.round(n.position?.y || 0)}`).join(';');
}

function applyViewportTransform() {
  const stage = document.getElementById('canvas-stage');
  const zoomLabel = document.getElementById('zoom-label');
  if (stage) {
    stage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;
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
    { className: 'card-head', title: '拖动可移动卡片位置' },
    el(
      'div',
      { className: 'card-title-wrap' },
      el('span', { className: `kind-dot ${node.kind}`, 'aria-hidden': 'true' }),
      el('span', { className: 'card-title', title: node.title || node.id }, node.title || node.id),
    ),
    sourceText ? el('span', { className: 'badge' }, sourceText) : null,
  );

  // Drag header to reposition node
  head.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    isDragging = true;
    const startClientX = e.clientX;
    const startClientY = e.clientY;
    const origX = node.position?.x ?? 60;
    const origY = node.position?.y ?? 60;
    let moved = false;
    head.setPointerCapture(e.pointerId);

    const onMove = (ev: PointerEvent) => {
      const dx = (ev.clientX - startClientX) / state.zoom;
      const dy = (ev.clientY - startClientY) / state.zoom;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) moved = true;
      const nx = Math.round(origX + dx);
      const ny = Math.round(origY + dy);
      node.position = { x: nx, y: ny };
      card.style.left = `${nx}px`;
      card.style.top = `${ny}px`;
      const oldSvg = document.querySelector('#canvas-stage .edges-svg');
      if (oldSvg) oldSvg.replaceWith(renderEdgesSvg());
    };

    const onUp = () => {
      isDragging = false;
      head.removeEventListener('pointermove', onMove);
      head.removeEventListener('pointerup', onUp);
      head.removeEventListener('pointercancel', onUp);
      if (moved) {
        void activeTransport.updateNode({
          project: projectId,
          id: node.id,
          x: node.position.x,
          y: node.position.y,
        }).then(() => {
          state.canvasSig = computeCanvasSig(state.canvas);
        });
      }
    };

    head.addEventListener('pointermove', onMove);
    head.addEventListener('pointerup', onUp);
    head.addEventListener('pointercancel', onUp);
  });

  card.append(head);

  // Body
  if (node.kind === 'prompt') {
    card.append(
      el(
        'div',
        {
          className: 'prompt-body',
          title: '点击查看完整提示词',
          onclick: () => openLightbox(node.id),
        },
        node.prompt || '（暂无提示词）',
      ),
    );
  } else {
    const box = el('div', { className: `media-box${srcUrl ? ' has-media' : ''}` });
    if (node.status === 'generating' && !srcUrl) {
      box.append(el('div', { className: 'placeholder-text' }, el('span', { className: 'pulse-dot' }), '正在调用 API 生成...'));
    } else if (node.kind === 'video' && srcUrl) {
      const video = el('video', {
        controls: true,
        preload: 'metadata',
        playsinline: true,
      }) as HTMLVideoElement;
      video.addEventListener('pointerdown', (ev) => ev.stopPropagation());
      video.addEventListener('dblclick', (ev) => {
        ev.stopPropagation();
        openTheater(node.id);
      });
      box.append(video);
      enqueueVideoLoad(video, srcUrl);
    } else if (srcUrl || (node.kind !== 'video' && take?.local_path && take.exists !== false && activeTransport?.readMediaFallback)) {
      const img = el('img', {
        ...(srcUrl ? { src: srcUrl } : {}),
        alt: node.title || node.id,
        loading: 'lazy',
        onclick: () => openLightbox(node.id),
      }) as HTMLImageElement;
      attachImgFallback(img, projectId, take);
      box.append(img);
    } else {
      box.append(el('div', { className: 'placeholder-text' }, node.kind === 'video' ? '待生成视频' : '待出图'));
    }
    card.append(box);
  }

  if (node.status === 'error' && node.error) {
    card.append(el('div', { className: 'card-err' }, node.error));
  }

  // Footer (minimal read-only metadata + version pills + single approve toggle)
  const left = el('div', { className: 'foot-left' });
  if (node.status === 'generating' && srcUrl) {
    left.append(el('span', { className: 'badge warn' }, '生成中'));
  }
  if (take?.duration) {
    left.append(el('span', { className: 'badge' }, `${Number(take.duration).toFixed(1)}s`));
  }
  if (take?.resolution) {
    left.append(el('span', { className: 'badge' }, take.resolution));
  }
  if (take?.cfr) {
    left.append(el('span', { className: 'badge ok' }, 'CFR'));
  }
  if (node.kind === 'prompt' && node.model) {
    left.append(el('span', { className: 'badge' }, node.model));
  }
  if (node.takes.length > 1) {
    node.takes.forEach((_, idx) => {
      left.append(
        el(
          'button',
          {
            type: 'button',
            className: `ver-pill${idx === node.active_take ? ' active' : ''}`,
            onclick: () => void switchTake(node, idx),
          },
          `v${idx + 1}`,
        ),
      );
    });
  }

  const right = el('div', { className: 'foot-right' });
  if (node.kind === 'video' && srcUrl) {
    right.append(
      el(
        'button',
        {
          type: 'button',
          className: 'ver-pill',
          title: '影院全屏播放',
          onclick: () => openTheater(node.id),
        },
        '全屏',
      ),
      el(
        'button',
        {
          type: 'button',
          className: 'ver-pill',
          onclick: () => openLightbox(node.id),
        },
        '详情',
      ),
    );
  }
  if (node.kind !== 'prompt') {
    right.append(
      el(
        'button',
        {
          type: 'button',
          className: `approve-btn${node.approved ? ' on' : ''}`,
          onclick: () => void toggleApprove(node),
        },
        node.approved ? '✓ 已采用' : '采用',
      ),
    );
  }

  card.append(el('div', { className: 'card-foot' }, left, right));
  return card;
}

async function toggleApprove(node: CanvasNode) {
  if (!state.activeProjectId) return;
  const next = !node.approved;
  node.approved = next;
  renderAll();
  const res = await activeTransport.updateNode({
    project: state.activeProjectId,
    id: node.id,
    approved: next,
  });
  if (res.error) {
    node.approved = !next;
    showToast(`操作失败：${res.error}`);
    renderAll();
    return;
  }
  if (res.node && state.canvas) {
    const idx = state.canvas.nodes.findIndex((n) => n.id === node.id);
    if (idx >= 0) state.canvas.nodes[idx] = res.node;
    state.canvasSig = computeCanvasSig(state.canvas);
  }
}

async function switchTake(node: CanvasNode, takeIndex: number) {
  if (!state.activeProjectId || takeIndex === node.active_take) return;
  node.active_take = takeIndex;
  renderAll();
  const res = await activeTransport.updateNode({
    project: state.activeProjectId,
    id: node.id,
    active_take: takeIndex,
  });
  if (res.error) {
    showToast(`切换版本失败：${res.error}`);
    return;
  }
  if (res.node && state.canvas) {
    const idx = state.canvas.nodes.findIndex((n) => n.id === node.id);
    if (idx >= 0) state.canvas.nodes[idx] = res.node;
    state.canvasSig = computeCanvasSig(state.canvas);
  }
}

function pauseCardVideo(nodeId: string): number {
  const cards = document.querySelectorAll('.card');
  for (const card of cards) {
    if (card.getAttribute('data-node-id') !== nodeId) continue;
    const v = card.querySelector('video') as HTMLVideoElement | null;
    if (v) {
      const t = Number.isFinite(v.currentTime) ? v.currentTime : 0;
      v.pause();
      return t;
    }
  }
  return 0;
}

function openLightbox(nodeId: string) {
  pauseCardVideo(nodeId);
  state.lightboxNodeId = nodeId;
  renderOverlayOnly();
}

function closeLightbox() {
  state.lightboxNodeId = null;
  renderOverlayOnly();
}

function openTheater(nodeId: string, startTime?: number) {
  const cardTime = pauseCardVideo(nodeId);
  state.theaterStartTime = typeof startTime === 'number' && Number.isFinite(startTime) && startTime > 0
    ? startTime
    : cardTime;
  state.lightboxNodeId = null;
  state.theaterNodeId = nodeId;
  renderOverlayOnly();
}

function closeTheater() {
  state.theaterNodeId = null;
  state.theaterStartTime = 0;
  renderOverlayOnly();
}

async function handleOpenExternal(projectId: string, localPath: string) {
  if (!activeTransport.openMediaExternal) return;
  const res = await activeTransport.openMediaExternal(projectId, localPath);
  if (res.error || res.status === 'failed') {
    showToast(`唤起播放器失败：${res.error || '未知错误'}`, 3200);
    return;
  }
  showToast('已用系统播放器打开', 2000);
}

function buildTopbar(): HTMLElement {
  const activeProj = state.projects.find((p) => p.id === state.activeProjectId);
  const nodes = state.canvas?.nodes || [];
  let assets = 0;
  let shots = 0;
  let dur = 0;
  for (const n of nodes) {
    if (n.kind === 'asset' || n.kind === 'image') assets += 1;
    if (n.kind === 'video') {
      shots += 1;
      const t = activeTake(n);
      if (t?.duration) dur += Number(t.duration);
    }
  }
  const statParts: string[] = [];
  if (activeProj) {
    statParts.push(`${assets} 素材`);
    statParts.push(`${shots} 镜头`);
    if (dur > 0) statParts.push(`${dur.toFixed(1)}s`);
  }

  return el(
    'header',
    { className: 'topbar' },
    el(
      'div',
      { className: 'topbar-left' },
      el(
        'button',
        {
          type: 'button',
          className: 'btn ghost',
          title: state.sidebarOpen ? '收起项目栏' : '展开项目栏',
          onclick: () => {
            state.sidebarOpen = !state.sidebarOpen;
            renderAll();
          },
        },
        '项目',
      ),
      el('span', { className: 'project-heading' }, activeProj?.title || '制片画布'),
      statParts.length > 0 ? el('span', { className: 'stats' }, statParts.join(' · ')) : null,
    ),
    el(
      'div',
      { className: 'topbar-right' },
      el('button', { type: 'button', className: 'btn ghost', onclick: () => fitViewport() }, '适应'),
      el('button', { type: 'button', className: 'btn ghost', onclick: () => void refreshAll(true) }, '刷新'),
      el(
        'button',
        {
          type: 'button',
          className: 'btn',
          onclick: () => {
            state.drawerOpen = true;
            void loadProviders();
            renderOverlayOnly();
          },
        },
        'API 渠道',
        el('span', { className: 'pill-count' }, String(state.providers.length)),
      ),
    ),
  );
}

function buildSidebar(): HTMLElement {
  const newInput = el('input', {
    type: 'text',
    className: 'input',
    placeholder: '新项目名称，回车创建',
    value: state.newProjTitle,
    'aria-label': '新项目名称',
  }) as HTMLInputElement;
  newInput.addEventListener('input', () => {
    state.newProjTitle = newInput.value;
  });

  const form = el(
    'form',
    {
      className: 'new-proj-form',
      onsubmit: (e: Event) => {
        e.preventDefault();
        void handleCreateProject(newInput.value.trim());
      },
    },
    newInput,
    el('button', { type: 'submit', className: 'btn primary' }, '新建'),
  );

  const list = el('div', { className: 'proj-list' });
  if (state.projects.length === 0) {
    list.append(el('div', { className: 'stats', style: 'padding:10px 8px;line-height:1.5' }, '暂无项目，输入片名点新建，或直接让 Agent 推送素材。'));
  } else {
    for (const proj of state.projects) {
      const active = proj.id === state.activeProjectId;
      const confirming = state.confirmDeleteProj === proj.id;
      const delBtn = el(
        'button',
        {
          type: 'button',
          className: `btn xs ghost proj-del${confirming ? ' confirming' : ''}`,
          title: confirming ? '再次点击移出列表（不删外部目录）' : '移除项目',
          onclick: (e: Event) => {
            e.stopPropagation();
            if (confirming) {
              void handleDeleteProject(proj.id);
            } else {
              state.confirmDeleteProj = proj.id;
              renderAll();
              window.setTimeout(() => {
                if (state.confirmDeleteProj === proj.id) {
                  state.confirmDeleteProj = null;
                  renderAll();
                }
              }, 3500);
            }
          },
        },
        confirming ? '确认?' : '移除',
      );
      list.append(
        el(
          'div',
          {
            className: `proj-item${active ? ' active' : ''}`,
            role: 'button',
            tabindex: '0',
            onclick: () => void selectProject(proj.id),
            onkeydown: (e: KeyboardEvent) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                void selectProject(proj.id);
              }
            },
          },
          el(
            'div',
            { className: 'proj-meta' },
            el('div', { className: 'proj-name', title: proj.title }, proj.title),
            el('div', { className: 'proj-sub' }, `${proj.node_count} 节点 · ${proj.approved_count} 已采用`),
          ),
          delBtn,
        ),
      );
    }
  }

  return el(
    'aside',
    { className: `sidebar${state.sidebarOpen ? '' : ' collapsed'}`, 'aria-label': '项目列表' },
    el(
      'div',
      { className: 'sidebar-head' },
      el('div', { className: 'sidebar-title-row' }, el('span', null, '项目列表'), el('span', null, `${state.projects.length}`)),
      form,
    ),
    list,
  );
}

function buildViewport(): HTMLElement {
  const vp = el('section', { id: 'canvas-viewport', className: 'viewport', 'aria-label': '项目画布' });
  const stage = el('div', { id: 'canvas-stage', className: 'stage' });
  stage.style.transform = `translate(${state.panX}px, ${state.panY}px) scale(${state.zoom})`;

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
        ? `${state.bootError}（点击右上角「刷新」重试）`
        : (state.activeProjectId
          ? '直接告诉 Agent 你想生成的角色图或镜头，结果会通过你配好的 API（或 MJ/Flow 网页）自动推到这张画布。'
          : '在左侧输入片名新建项目，每个项目独立保存互不干扰。'));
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
    if (e.button !== 0 || isDragging) return;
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
              el('span', { className: 'badge' }, `${p.model_count || 0} 模型`),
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
    protoSel.addEventListener('change', () => { state.addDraft.protocol = protoSel.value; });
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
    ['custom', '自定义私有上传接口'],
  ]) {
    modeSel.append(el('option', { value: val }, label));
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
      el('h2', null, 'API 渠道（仅你按需增删）'),
      el('button', { type: 'button', className: 'btn xs ghost', onclick: () => { state.drawerOpen = false; renderOverlayOnly(); } }, '关闭'),
    ),
    body,
  );
  frag.append(backdrop, drawer);
  return frag;
}

function buildLightbox(): HTMLElement | null {
  if (!state.lightboxNodeId || !state.canvas || !state.activeProjectId) return null;
  const node = state.canvas.nodes.find((n) => n.id === state.lightboxNodeId);
  if (!node) return null;
  const take = activeTake(node);
  const srcUrl = mediaUrl(state.activeProjectId, take);

  const media = el('div', { className: 'modal-media' });
  let lightboxVideo: HTMLVideoElement | null = null;
  if (node.kind === 'video' && srcUrl) {
    lightboxVideo = el('video', { controls: true, autoplay: false, preload: 'metadata', playsinline: true, src: srcUrl }) as HTMLVideoElement;
    media.append(lightboxVideo);
  } else if (node.kind !== 'prompt' && (srcUrl || (take?.local_path && take.exists !== false && activeTransport?.readMediaFallback))) {
    const img = el('img', { ...(srcUrl ? { src: srcUrl } : {}), alt: node.title || node.id }) as HTMLImageElement;
    attachImgFallback(img, state.activeProjectId, take);
    media.append(img);
  }

  const headActions = el('div', { className: 'modal-head-actions' });
  if (node.kind === 'video' && srcUrl) {
    headActions.append(
      el(
        'button',
        {
          type: 'button',
          className: 'btn xs primary',
          onclick: () => {
            const t = lightboxVideo && Number.isFinite(lightboxVideo.currentTime) ? lightboxVideo.currentTime : 0;
            lightboxVideo?.pause();
            openTheater(node.id, t);
          },
        },
        '影院全屏',
      ),
    );
  }
  if (take?.local_path && take.exists !== false && activeTransport.openMediaExternal) {
    const pid = state.activeProjectId;
    const lp = take.local_path;
    headActions.append(
      el(
        'button',
        {
          type: 'button',
          className: 'btn xs',
          onclick: () => {
            lightboxVideo?.pause();
            void handleOpenExternal(pid, lp);
          },
        },
        '系统播放器',
      ),
    );
  }
  headActions.append(el('button', { type: 'button', className: 'btn xs ghost', onclick: () => closeLightbox() }, '关闭'));

  const meta = el('div', { className: 'meta-row' });
  if (take?.source || node.source) meta.append(el('span', { className: 'badge' }, take?.source || node.source));
  if (take?.model || node.model) meta.append(el('span', { className: 'badge' }, take?.model || node.model));
  if (take?.resolution) meta.append(el('span', { className: 'badge' }, take.resolution));
  if (take?.duration) meta.append(el('span', { className: 'badge' }, `${Number(take.duration).toFixed(1)}s`));
  if (take?.cost) meta.append(el('span', { className: 'badge' }, take.cost));
  if (take?.cfr) meta.append(el('span', { className: 'badge ok' }, 'CFR'));

  const modal = el(
    'div',
    {
      className: 'modal-backdrop',
      onclick: (e: Event) => {
        if (e.target === modal) closeLightbox();
      },
    },
    el(
      'div',
      { className: 'modal-card', role: 'dialog', 'aria-label': node.title || node.id },
      el(
        'div',
        { className: 'modal-head' },
        el('strong', null, node.title || node.id),
        headActions,
      ),
      media.childNodes.length > 0 ? media : null,
      el(
        'div',
        { className: 'modal-info' },
        meta,
        (take?.prompt || node.prompt) ? el('pre', { className: 'modal-prompt' }, take?.prompt || node.prompt) : null,
      ),
    ),
  );
  return modal;
}

function buildTheater(): HTMLElement | null {
  if (!state.theaterNodeId || !state.canvas || !state.activeProjectId) return null;
  const node = state.canvas.nodes.find((n) => n.id === state.theaterNodeId);
  if (!node || node.kind !== 'video') return null;
  const take = activeTake(node);
  const srcUrl = mediaUrl(state.activeProjectId, take);
  if (!srcUrl) return null;

  const video = el('video', {
    controls: true,
    autoplay: true,
    playsinline: true,
    src: srcUrl,
  }) as HTMLVideoElement;
  const resumeAt = state.theaterStartTime;
  if (resumeAt > 0) {
    video.addEventListener('loadedmetadata', () => {
      try {
        video.currentTime = Math.min(resumeAt, Math.max(0, (video.duration || resumeAt) - 0.1));
      } catch {
        // ignore seek before ready
      }
    }, { once: true });
  }

  const actions = el('div', { className: 'theater-actions' });
  if (typeof document.fullscreenEnabled === 'boolean' && document.fullscreenEnabled) {
    actions.append(
      el(
        'button',
        {
          type: 'button',
          className: 'btn xs',
          onclick: () => {
            void video.requestFullscreen?.().catch(() => {
              showToast('当前面板不支持原生全屏，可点「系统播放器」', 2800);
            });
          },
        },
        '原生全屏',
      ),
    );
  }
  if (take?.local_path && take.exists !== false && activeTransport.openMediaExternal) {
    const pid = state.activeProjectId;
    const lp = take.local_path;
    actions.append(
      el(
        'button',
        {
          type: 'button',
          className: 'btn xs',
          onclick: () => {
            video.pause();
            void handleOpenExternal(pid, lp);
          },
        },
        '系统播放器',
      ),
    );
  }
  actions.append(
    el(
      'button',
      {
        type: 'button',
        className: 'btn xs primary',
        onclick: () => closeTheater(),
      },
      '退出 (Esc)',
    ),
  );

  const stage = el('div', { className: 'theater-stage' }, video);
  const overlay = el(
    'div',
    {
      className: 'theater-overlay',
      role: 'dialog',
      'aria-modal': 'true',
      'aria-label': node.title || node.id,
      onclick: (e: Event) => {
        if (e.target === overlay || e.target === stage) closeTheater();
      },
    },
    el(
      'div',
      { className: 'theater-bar' },
      el('strong', { className: 'theater-title', title: node.title || node.id }, node.title || node.id),
      actions,
    ),
    stage,
  );
  return overlay;
}

function renderOverlayOnly() {
  const host = document.getElementById('overlay-root');
  if (!host) return;
  host.replaceChildren();
  host.append(buildProviderDrawer());
  const lb = buildLightbox();
  if (lb) host.append(lb);
  const theater = buildTheater();
  if (theater) host.append(theater);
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
  const focusedNew = document.activeElement?.getAttribute('aria-label') === '新项目名称';
  app.replaceChildren(
    el(
      'div',
      { className: 'shell' },
      buildTopbar(),
      el('div', { className: 'workspace' }, buildSidebar(), buildViewport()),
    ),
    el('div', { id: 'overlay-root' }),
  );
  pumpVideoLoadQueue();
  renderOverlayOnly();
  renderToastOnly();
  if (focusedNew) {
    const inp = app.querySelector('input[aria-label="新项目名称"]') as HTMLInputElement | null;
    inp?.focus();
  }
  if (needsAutoFit && state.canvas && state.canvas.nodes.length > 0) {
    needsAutoFit = false;
    requestAnimationFrame(() => fitViewport());
  }
}

async function handleCreateProject(title: string) {
  if (!title) return;
  const res = await activeTransport.createProject(title);
  if (res.error || !res.project) {
    showToast(`创建失败：${res.error || '未知错误'}`);
    return;
  }
  switchSeq += 1;
  isSwitchingProject = false;
  state.newProjTitle = '';
  state.activeProjectId = res.project.id;
  state.canvas = res.canvas || null;
  needsAutoFit = true;
  await loadProjects();
  state.canvasSig = computeCanvasSig(state.canvas);
  showToast(`已创建项目「${res.project.title}」`);
  renderAll();
}

async function handleDeleteProject(projectId: string) {
  state.confirmDeleteProj = null;
  const res = await activeTransport.deleteProject(projectId);
  if (res.error) {
    showToast(`移除失败：${res.error}`);
    return;
  }
  switchSeq += 1;
  isSwitchingProject = false;
  if (state.activeProjectId === projectId) {
    state.activeProjectId = res.active_project_id || null;
    state.canvas = null;
    needsAutoFit = true;
  }
  await refreshAll(true);
  showToast('已从列表移除');
}

async function selectProject(projectId: string) {
  if (state.activeProjectId === projectId && state.canvas?.project_id === projectId && !isSwitchingProject) return;
  const mySwitch = ++switchSeq;
  pauseAllStageVideos();
  isSwitchingProject = true;
  state.activeProjectId = projectId;
  state.canvas = null;
  state.canvasSig = '';
  state.projectsSig = computeProjectsSig(state.projects, projectId);
  state.bootError = '';
  state.confirmDeleteProj = null;
  state.lightboxNodeId = null;
  state.theaterNodeId = null;
  needsAutoFit = true;
  saveBootCache();
  renderAll();
  try {
    const ok = await loadCanvas(projectId, true);
    if (!ok && mySwitch === switchSeq && state.activeProjectId === projectId && state.bootError) {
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
  const res = await activeTransport.getProjects();
  if (res.aborted) return false;
  if (res.error || !Array.isArray(res.projects)) {
    const msg = res.error || '项目列表响应异常';
    const changed = state.bootError !== msg;
    state.bootError = msg;
    return changed;
  }
  state.bootError = '';
  const nextActive = state.activeProjectId && res.projects.some((p) => p.id === state.activeProjectId)
    ? state.activeProjectId
    : (res.active_project_id || res.projects[0]?.id || null);
  const sig = computeProjectsSig(res.projects, nextActive);
  const changed = sig !== state.projectsSig;
  state.projects = res.projects;
  state.activeProjectId = nextActive;
  state.projectsSig = sig;
  return changed;
}

async function loadCanvas(projectId: string, force = false): Promise<boolean> {
  const seq = ++canvasLoadSeq;
  const res = await activeTransport.getCanvas(projectId);
  if (res.aborted) return false;
  if (seq !== canvasLoadSeq || projectId !== state.activeProjectId) return false;
  if (res.error || !res.canvas) {
    if (force) {
      state.bootError = res.error || '画布加载失败';
    }
    return false;
  }
  state.bootError = '';
  const sig = computeCanvasSig(res.canvas);
  if (!force && sig === state.canvasSig) return false;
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
  const patch: Record<string, unknown> = {
    id,
    name: state.addDraft.name.trim() || id,
    kind: state.addDraft.kind || 'custom',
    base_url: baseUrl,
    catalog_url: state.addDraft.catalog_url || '',
    protocol: state.addDraft.protocol || 'openai-tasks',
    download_auth: state.addDraft.download_auth || 'same_origin',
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
  state.addDraft = { ...state.addDraft, id: '', name: '', base_url: '', api_key: '' };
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
    const extra = res.auth_ok ? `鉴权通过（可见 ${res.auth_model_count ?? 0} 模型）` : '目录可达';
    showToast(`${id} 连通正常：${extra}`);
  } else {
    showToast(`检测未通过：${res.auth_error || res.error || '请检查 Key 和地址'}`);
  }
}

async function handleSaveUploader(mode: string, url: string) {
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
  const mySwitch = force ? ++switchSeq : switchSeq;
  try {
    const projChanged = await loadProjects();
    let canvasChanged = false;
    if (state.activeProjectId) {
      canvasChanged = await loadCanvas(state.activeProjectId, force);
    }
    if (force || !state.providers.length) {
      await loadProviders();
    }
    if (!force && (projChanged || canvasChanged)) {
      renderAll();
    }
  } finally {
    if (force && mySwitch === switchSeq) {
      isSwitchingProject = false;
      renderAll();
    }
  }
}

function schedulePoll() {
  if (pollTimer !== null) window.clearTimeout(pollTimer);
  pollTimer = window.setTimeout(async () => {
    if (!isDragging && !isPanning && !isSwitchingProject && !state.drawerOpen && !state.lightboxNodeId && !state.theaterNodeId && !document.hidden) {
      const projChanged = await loadProjects();
      if (!isDragging && !isPanning && !isSwitchingProject && !state.drawerOpen && !state.lightboxNodeId && !state.theaterNodeId && !document.hidden) {
        const canvasChanged = state.activeProjectId ? await loadCanvas(state.activeProjectId, false) : false;
        if (!isSwitchingProject && (projChanged || canvasChanged)) {
          renderAll();
        }
      }
    }
    schedulePoll();
  }, 2500);
}

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    if (state.theaterNodeId) closeTheater();
    else if (state.lightboxNodeId) closeLightbox();
    else if (state.drawerOpen) {
      state.drawerOpen = false;
      renderOverlayOnly();
    }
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
      const nextActive = boot.projects.active_project_id || boot.projects.projects[0]?.id || null;
      state.projects = boot.projects.projects;
      state.activeProjectId = nextActive;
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
    if (boot.active_canvas?.canvas) {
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
