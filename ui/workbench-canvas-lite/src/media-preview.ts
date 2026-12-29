import { el } from './dom';
import {
  applySeekSafely,
  bumpPlaybackIntentSeq,
  detachDialogFromActivePlayback,
  getActivePlaybackUrl,
  getPlaybackIntentSeq,
  isPlaybackPreparing,
  markActiveBlobFailed,
  preparePlaybackBlob,
  releaseActivePlayback,
} from './playback-loader';
import type { CanvasTransport } from './transport';
import type { CanvasDoc, CanvasNode, CanvasTake } from './types';

export interface PreviewRuntime {
  getCanvas: () => CanvasDoc | null;
  getProjectId: () => string | null;
  getTransport: () => CanvasTransport | null;
  resolveMediaUrl: (projectId: string, take: CanvasTake | null) => string | null;
  showToast: (msg: string, ms?: number) => void;
}

interface PreviewEntry {
  node: CanvasNode;
  take: CanvasTake;
  kind: 'video' | 'image';
  src: string | null;
  cardVideo?: HTMLVideoElement | null;
}

let runtime: PreviewRuntime | null = null;
let dialogEl: HTMLDialogElement | null = null;
let activeKind: 'video' | 'image' | null = null;
let activeNodeId: string | null = null;
let activeCardVideo: HTMLVideoElement | null = null;
let activeDialogVideo: HTMLVideoElement | null = null;
let activeDialogCleanup: (() => void) | null = null;
let returnFocusEl: HTMLElement | null = null;

const STALL_TIMEOUT_MS = 8000;

export const releaseAllPlayback = releaseActivePlayback;

export function initMediaPreview(rt: PreviewRuntime) {
  runtime = rt;
}

export function isPreviewOpen(): boolean {
  return Boolean(dialogEl && (dialogEl.open || dialogEl.hasAttribute('open')));
}

export function isAnyVideoActive(): boolean {
  if (isPreviewOpen() || isPlaybackPreparing()) return true;
  const videos = document.querySelectorAll('video');
  for (const elNode of videos) {
    const v = elNode as HTMLVideoElement;
    if (v.isConnected && !v.paused && !v.ended) return true;
  }
  return false;
}

function attachStallGuard(video: HTMLVideoElement, onStalled: () => void): () => void {
  let timer: number | null = null;
  const clear = () => {
    if (timer !== null) {
      window.clearTimeout(timer);
      timer = null;
    }
  };
  const arm = () => {
    if (video.paused || video.ended || !video.isConnected) return;
    if (timer !== null) return;
    timer = window.setTimeout(() => {
      timer = null;
      if (!video.isConnected || video.paused || video.ended) return;
      if (video.readyState < 3) onStalled();
    }, STALL_TIMEOUT_MS);
  };
  video.addEventListener('waiting', arm);
  video.addEventListener('stalled', arm);
  video.addEventListener('playing', clear);
  video.addEventListener('timeupdate', clear);
  video.addEventListener('pause', clear);
  video.addEventListener('ended', clear);
  video.addEventListener('error', clear);
  return () => {
    clear();
    video.removeEventListener('waiting', arm);
    video.removeEventListener('stalled', arm);
    video.removeEventListener('playing', clear);
    video.removeEventListener('timeupdate', clear);
    video.removeEventListener('pause', clear);
    video.removeEventListener('ended', clear);
    video.removeEventListener('error', clear);
  };
}

function showStageNotice(stage: HTMLElement, msg: string, ms = 2800): () => void {
  stage.querySelector('.preview-notice')?.remove();
  const note = el('div', { className: 'preview-notice', role: 'status' }, msg);
  stage.append(note);
  const timer = window.setTimeout(() => note.remove(), ms);
  return () => {
    window.clearTimeout(timer);
    note.remove();
  };
}

function activeTakeOf(node: CanvasNode): CanvasTake | null {
  if (!node.takes || node.takes.length === 0) return null;
  const idx = Math.max(0, Math.min(node.active_take || 0, node.takes.length - 1));
  return node.takes[idx];
}

function isAudioPath(localPath?: string | null): boolean {
  return /\.(wav|mp3|m4a|aac)$/i.test(localPath ?? '');
}

export function pauseOtherVideos(except?: HTMLVideoElement | null) {
  const videos = document.querySelectorAll('video');
  for (const elNode of videos) {
    const v = elNode as HTMLVideoElement;
    if (v === except) continue;
    if (!v.paused) {
      try {
        v.pause();
      } catch {
        // ignore pause failures
      }
    }
  }
}

export async function openExternalMedia(projectId: string, localPath: string) {
  const transport = runtime?.getTransport();
  if (!transport?.openMediaExternal) return;
  const res = await transport.openMediaExternal(projectId, localPath).catch((err) => ({
    status: 'failed',
    error: err instanceof Error ? err.message : String(err),
  }));
  if (res.error || res.status === 'failed') {
    runtime?.showToast(`打开系统播放器失败：${res.error || '未知错误'}`, 3200);
    return;
  }
  runtime?.showToast('已用系统播放器打开', 2000);
}

function canOpenExternally(take: CanvasTake | null): boolean {
  return Boolean(take?.local_path && take.exists !== false && runtime?.getTransport()?.openMediaExternal);
}

function listPeerEntries(kind: 'video' | 'image'): PreviewEntry[] {
  const canvas = runtime?.getCanvas();
  const projectId = runtime?.getProjectId();
  if (!canvas || !projectId) return [];
  const out: PreviewEntry[] = [];
  for (const node of canvas.nodes) {
    const take = activeTakeOf(node);
    if (!take) continue;
    if (kind === 'video') {
      if (node.kind !== 'video') continue;
      const src = runtime?.resolveMediaUrl(projectId, take) || null;
      const cardVideo = document.querySelector(`.card[data-node-id="${CSS.escape(node.id)}"] video`) as HTMLVideoElement | null;
      if (src || cardVideo?.currentSrc || cardVideo?.getAttribute('src') || (take.local_path && take.exists !== false && runtime?.getTransport()?.readMediaFallback)) {
        out.push({ node, take, kind: 'video', src: cardVideo?.currentSrc || cardVideo?.getAttribute('src') || src, cardVideo });
      }
    } else {
      if (node.kind === 'video' || node.kind === 'prompt' || isAudioPath(take.local_path)) continue;
      const src = runtime?.resolveMediaUrl(projectId, take) || null;
      const cardImg = document.querySelector(`.card[data-node-id="${CSS.escape(node.id)}"] img`) as HTMLImageElement | null;
      if (src || cardImg?.currentSrc || cardImg?.getAttribute('src') || (take.local_path && take.exists !== false && runtime?.getTransport()?.readMediaFallback)) {
        out.push({ node, take, kind: 'image', src: cardImg?.currentSrc || cardImg?.getAttribute('src') || src });
      }
    }
  }
  return out;
}

function teardownDialogVideo() {
  if (activeDialogCleanup) {
    activeDialogCleanup();
    activeDialogCleanup = null;
  }
  if (!activeDialogVideo) return;
  const v = activeDialogVideo;
  const cardVid = activeCardVideo;
  const savedTime = v.readyState >= 1 && Number.isFinite(v.currentTime) && v.currentTime > 0 ? v.currentTime : 0;
  const muted = v.muted;
  const volume = v.volume;
  try {
    v.pause();
    v.removeAttribute('src');
    v.load();
  } catch {
    // ignore cleanup error
  }
  activeDialogVideo = null;
  detachDialogFromActivePlayback(v, cardVid, savedTime, muted, volume);
}

export function closeMediaPreview() {
  bumpPlaybackIntentSeq();
  if (!dialogEl) return;
  teardownDialogVideo();
  activeKind = null;
  activeNodeId = null;
  activeCardVideo = null;
  if (dialogEl.open) {
    try {
      dialogEl.close();
    } catch {
      dialogEl.removeAttribute('open');
    }
  } else {
    dialogEl.removeAttribute('open');
  }
  dialogEl.replaceChildren();
  const focusBack = returnFocusEl;
  returnFocusEl = null;
  if (focusBack && focusBack.isConnected) {
    try {
      focusBack.focus({ preventScroll: true });
    } catch {
      // ignore focus failure
    }
  }
}

function ensureDialog(): HTMLDialogElement {
  if (dialogEl && dialogEl.isConnected) return dialogEl;
  const dlg = document.createElement('dialog');
  dlg.className = 'preview-dialog';
  dlg.setAttribute('aria-label', '媒体预览');
  dlg.addEventListener('cancel', (ev) => {
    ev.preventDefault();
    closeMediaPreview();
  });
  dlg.addEventListener('click', (ev) => {
    if (ev.target !== dlg) return;
    const frame = dlg.querySelector('.preview-frame');
    if (frame) {
      const r = frame.getBoundingClientRect();
      const inside = ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
      if (inside) return;
    }
    closeMediaPreview();
  });
  dlg.addEventListener('keydown', (ev) => {
    if (ev.key === 'ArrowLeft') {
      ev.preventDefault();
      stepPreview(-1);
    } else if (ev.key === 'ArrowRight') {
      ev.preventDefault();
      stepPreview(1);
    }
  });
  document.body.append(dlg);
  dialogEl = dlg;
  return dlg;
}

function stepPreview(delta: number) {
  if (!activeKind || !activeNodeId) return;
  const peers = listPeerEntries(activeKind);
  if (peers.length <= 1) return;
  const idx = peers.findIndex((p) => p.node.id === activeNodeId);
  if (idx < 0) return;
  const next = peers[(idx + delta + peers.length) % peers.length];
  if (activeKind === 'video') {
    openTheaterPreview(next.node, next.take, {
      cardVideo: next.cardVideo || null,
      src: next.src,
      triggerEl: returnFocusEl,
    });
  } else {
    openImagePreview(next.node, next.take, {
      src: next.src,
      triggerEl: returnFocusEl,
    });
  }
}

function buildDialogNav(kind: 'video' | 'image', nodeId: string): HTMLElement | null {
  const peers = listPeerEntries(kind);
  if (peers.length <= 1) return null;
  const idx = peers.findIndex((p) => p.node.id === nodeId);
  return el(
    'div',
    { className: 'preview-nav' },
    el('button', { type: 'button', className: 'btn xs ghost', 'aria-label': '上一个素材', title: '上一个 (←)', onclick: () => stepPreview(-1) }, '‹'),
    el('span', { className: 'preview-counter' }, `${idx >= 0 ? idx + 1 : 1} / ${peers.length}`),
    el('button', { type: 'button', className: 'btn xs ghost', 'aria-label': '下一个素材', title: '下一个 (→)', onclick: () => stepPreview(1) }, '›'),
  );
}

export function openTheaterPreview(
  node: CanvasNode,
  take: CanvasTake,
  opts: {
    cardVideo?: HTMLVideoElement | null;
    src?: string | null;
    requestFullscreen?: boolean;
    triggerEl?: HTMLElement | null;
  } = {},
) {
  const projectId = runtime?.getProjectId();
  if (!projectId) return;
  teardownDialogVideo();
  const dlg = ensureDialog();
  if (!returnFocusEl && opts.triggerEl) returnFocusEl = opts.triggerEl;
  else if (opts.triggerEl && !isPreviewOpen()) returnFocusEl = opts.triggerEl;

  const cardVid = opts.cardVideo || null;
  let resumeAt = 0;
  let inheritMuted = false;
  let inheritVolume = 1;
  if (cardVid) {
    const liveTime = cardVid.readyState >= 1 && Number.isFinite(cardVid.currentTime) ? cardVid.currentTime : 0;
    const savedAttr = Number(cardVid.dataset.savedTime || '0');
    resumeAt = liveTime > 0 ? liveTime : (Number.isFinite(savedAttr) ? savedAttr : 0);
    inheritMuted = cardVid.muted;
    inheritVolume = cardVid.volume;
  }
  pauseOtherVideos(null);

  activeKind = 'video';
  activeNodeId = node.id;
  activeCardVideo = cardVid;

  const resolvedFallback = runtime?.resolveMediaUrl(projectId, take) || null;
  const optNonBlobSrc = opts.src && !opts.src.startsWith('blob:') ? opts.src : null;
  const fallbackSrc = resolvedFallback || optNonBlobSrc;
  const canUseBlob = Boolean(take.local_path && take.exists !== false && runtime?.getTransport()?.readPlaybackBlob);

  const video = el('video', {
    className: 'preview-video',
    controls: true,
    playsinline: true,
    preload: 'auto',
  }) as HTMLVideoElement;
  video.muted = inheritMuted;
  video.volume = inheritVolume;
  activeDialogVideo = video;

  const stage = el('div', { className: 'preview-stage' }, video);
  let blobFallbackTried = false;
  let clearNotice: (() => void) | null = null;
  const notifyInStage = (msg: string, ms = 2800) => {
    clearNotice?.();
    clearNotice = showStageNotice(stage, msg, ms);
  };

  const clearStageOverlays = () => {
    stage.querySelector('.media-err-box')?.remove();
    stage.querySelector('.preview-status')?.remove();
  };

  const showStageOverlay = (message: string, optsOverlay: { canDirectPlay?: boolean } = {}) => {
    clearStageOverlays();
    stage.append(
      buildErrorOverlay(projectId, take, () => {
        void loadAndPlay(true);
      }, {
        message,
        onPlayNow: optsOverlay.canDirectPlay
          ? () => {
              clearStageOverlays();
              void video.play().catch((err) => {
                if (err && err.name === 'AbortError') return;
                showStageOverlay('无法自动播放，可重试或用系统播放器');
              });
            }
          : undefined,
      }),
    );
  };

  const attachAndPlay = (url: string) => {
    clearStageOverlays();
    video.src = url;
    if (resumeAt > 0) applySeekSafely(video, resumeAt);
    void video.play().catch((err) => {
      if (err && err.name === 'AbortError') return;
      if (!video.isConnected || activeDialogVideo !== video) return;
      showStageOverlay('点击继续播放', { canDirectPlay: true });
    });
  };

  const cleanupStall = attachStallGuard(video, () => {
    if (!video.isConnected || activeDialogVideo !== video) return;
    showStageOverlay('播放缓冲中断');
  });
  activeDialogCleanup = () => {
    cleanupStall();
    clearNotice?.();
    clearNotice = null;
  };

  const loadAndPlay = async (forceReload = false) => {
    clearStageOverlays();
    if (forceReload) {
      blobFallbackTried = false;
      if (video.readyState >= 1 && Number.isFinite(video.currentTime) && video.currentTime > 0) {
        resumeAt = video.currentTime;
      }
    }
    if (canUseBlob && take.local_path) {
      const cached = !forceReload ? getActivePlaybackUrl(projectId, take.local_path) : null;
      let statusEl: HTMLElement | null = null;
      if (!cached) {
        statusEl = el('div', { className: 'preview-status', role: 'status' }, '正在准备完整视频…');
        stage.append(statusEl);
      }
      const res = await preparePlaybackBlob({
        projectId,
        localPath: take.local_path,
        fallbackSrc,
        target: 'dialog',
        video,
        transport: runtime?.getTransport() ?? null,
        forceReload,
      });
      statusEl?.remove();
      if (res.aborted || !isPreviewOpen() || activeDialogVideo !== video || res.seq !== getPlaybackIntentSeq()) return;
      if (res.url) {
        attachAndPlay(res.url);
        return;
      }
      if (fallbackSrc) {
        blobFallbackTried = true;
        attachAndPlay(fallbackSrc);
        return;
      }
      showStageOverlay('加载失败');
      return;
    }

    const directUrl = fallbackSrc || opts.src || null;
    if (directUrl) {
      attachAndPlay(directUrl);
      return;
    }

    if (take.local_path && runtime?.getTransport()?.readMediaFallback) {
      const statusEl = el('div', { className: 'preview-status', role: 'status' }, '正在加载本地预览…');
      stage.append(statusEl);
      const seq = bumpPlaybackIntentSeq();
      const url = await runtime.getTransport()!.readMediaFallback!(projectId, take.local_path).catch(() => null);
      statusEl.remove();
      if (!isPreviewOpen() || activeDialogVideo !== video || seq !== getPlaybackIntentSeq()) return;
      if (url) {
        attachAndPlay(url);
      } else {
        showStageOverlay('加载失败');
      }
    }
  };

  video.addEventListener('error', () => {
    if (!video.getAttribute('src') || activeDialogVideo !== video) return;
    const curSrc = video.getAttribute('src') || '';
    if (curSrc.startsWith('blob:') && !blobFallbackTried && fallbackSrc) {
      blobFallbackTried = true;
      if (take.local_path) markActiveBlobFailed(projectId, take.local_path);
      attachAndPlay(fallbackSrc);
      return;
    }
    showStageOverlay('加载失败');
  });

  const actions = el('div', { className: 'preview-actions' });
  const nav = buildDialogNav('video', node.id);
  if (nav) actions.append(nav);

  const tryFullscreen = () => {
    if (typeof document.fullscreenEnabled === 'boolean' && !document.fullscreenEnabled) {
      notifyInStage('当前面板限制原生全屏，已保留影院模式', 2800);
      return;
    }
    if (typeof video.requestFullscreen !== 'function') {
      notifyInStage('当前面板不支持原生全屏，已保留影院模式', 2800);
      return;
    }
    void video.requestFullscreen().catch(() => {
      notifyInStage(
        canOpenExternally(take) ? '当前面板不支持原生全屏，可点「系统播放器」' : '当前面板不支持原生全屏，已保留影院模式',
        2800,
      );
    });
  };

  actions.append(el('button', { type: 'button', className: 'btn xs', onclick: tryFullscreen }, '全屏'));
  if (canOpenExternally(take) && take.local_path) {
    const lp = take.local_path;
    actions.append(
      el('button', {
        type: 'button',
        className: 'btn xs',
        onclick: () => {
          video.pause();
          void openExternalMedia(projectId, lp);
        },
      }, '系统播放器'),
    );
  }
  actions.append(
    el('button', {
      type: 'button',
      className: 'btn xs primary',
      'aria-label': '关闭预览',
      onclick: () => closeMediaPreview(),
    }, '关闭'),
  );

  const frame = el(
    'div',
    { className: 'preview-frame' },
    el(
      'div',
      { className: 'preview-head' },
      el('strong', { className: 'preview-title', title: node.title || node.id }, node.title || node.id),
      actions,
    ),
    stage,
  );
  dlg.replaceChildren(frame);
  if (!dlg.open) {
    if (typeof dlg.showModal === 'function') dlg.showModal();
    else dlg.setAttribute('open', '');
  }

  void loadAndPlay(false);
  if (opts.requestFullscreen) tryFullscreen();
}

export function openImagePreview(
  node: CanvasNode,
  take: CanvasTake,
  opts: { src?: string | null; triggerEl?: HTMLElement | null } = {},
) {
  const projectId = runtime?.getProjectId();
  if (!projectId) return;
  teardownDialogVideo();
  const dlg = ensureDialog();
  if (!returnFocusEl && opts.triggerEl) returnFocusEl = opts.triggerEl;
  else if (opts.triggerEl && !isPreviewOpen()) returnFocusEl = opts.triggerEl;

  activeKind = 'image';
  activeNodeId = node.id;
  activeCardVideo = null;

  let zoom = 1;
  let panX = 0;
  let panY = 0;
  let dragging = false;
  let sx = 0;
  let sy = 0;
  let ox = 0;
  let oy = 0;

  const img = el('img', {
    className: 'preview-img',
    alt: node.title || node.id,
    draggable: false,
  }) as HTMLImageElement;

  const zoomLabel = el('span', { className: 'preview-counter' }, '100%');
  const applyImgTransform = () => {
    if (zoom <= 1.01) {
      panX = 0;
      panY = 0;
    }
    img.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
    img.classList.toggle('is-zoomed', zoom > 1.02);
    zoomLabel.textContent = `${Math.round(zoom * 100)}%`;
  };
  const setZoom = (next: number) => {
    zoom = Math.max(0.5, Math.min(4, next));
    applyImgTransform();
  };

  const stage = el('div', { className: 'preview-stage is-image' }, img);
  stage.addEventListener('wheel', (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const factor = ev.deltaY < 0 ? 1.15 : 0.87;
    setZoom(zoom * factor);
  }, { passive: false });

  stage.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0 || zoom <= 1.02) return;
    dragging = true;
    sx = ev.clientX;
    sy = ev.clientY;
    ox = panX;
    oy = panY;
    stage.setPointerCapture(ev.pointerId);
    stage.classList.add('is-dragging');
  });
  stage.addEventListener('pointermove', (ev) => {
    if (!dragging) return;
    panX = ox + (ev.clientX - sx);
    panY = oy + (ev.clientY - sy);
    applyImgTransform();
  });
  const endDrag = () => {
    dragging = false;
    stage.classList.remove('is-dragging');
  };
  stage.addEventListener('pointerup', endDrag);
  stage.addEventListener('pointercancel', endDrag);
  img.addEventListener('dblclick', () => {
    if (zoom > 1.05) setZoom(1);
    else setZoom(2);
  });

  const srcUrl = opts.src || runtime?.resolveMediaUrl(projectId, take) || null;
  if (srcUrl) {
    img.src = srcUrl;
  } else if (take.local_path && runtime?.getTransport()?.readMediaFallback) {
    void runtime.getTransport()!.readMediaFallback!(projectId, take.local_path).then((url) => {
      if (url && img.isConnected) img.src = url;
    });
  }
  img.addEventListener('error', () => {
    if (!img.getAttribute('src')) return;
    stage.querySelector('.media-err-box')?.remove();
    stage.append(buildErrorOverlay(projectId, take, () => {
      stage.querySelector('.media-err-box')?.remove();
      if (srcUrl) img.src = `${srcUrl}${srcUrl.includes('?') ? '&' : '?'}_r=${Date.now()}`;
    }));
  });

  const actions = el('div', { className: 'preview-actions' });
  const nav = buildDialogNav('image', node.id);
  if (nav) actions.append(nav);
  actions.append(
    el('button', { type: 'button', className: 'btn xs ghost', 'aria-label': '缩小图片', onclick: () => setZoom(zoom / 1.2) }, '−'),
    zoomLabel,
    el('button', { type: 'button', className: 'btn xs ghost', 'aria-label': '放大图片', onclick: () => setZoom(zoom * 1.2) }, '+'),
    el('button', { type: 'button', className: 'btn xs ghost', onclick: () => setZoom(1) }, '重置'),
  );
  if (canOpenExternally(take) && take.local_path) {
    const lp = take.local_path;
    actions.append(
      el('button', { type: 'button', className: 'btn xs', onclick: () => void openExternalMedia(projectId, lp) }, '系统播放器'),
    );
  }
  actions.append(
    el('button', {
      type: 'button',
      className: 'btn xs primary',
      'aria-label': '关闭预览',
      onclick: () => closeMediaPreview(),
    }, '关闭'),
  );

  const frame = el(
    'div',
    { className: 'preview-frame' },
    el(
      'div',
      { className: 'preview-head' },
      el('strong', { className: 'preview-title', title: node.title || node.id }, node.title || node.id),
      actions,
    ),
    stage,
  );
  dlg.replaceChildren(frame);
  applyImgTransform();
  if (!dlg.open) {
    if (typeof dlg.showModal === 'function') dlg.showModal();
    else dlg.setAttribute('open', '');
  }
}

function buildErrorOverlay(
  projectId: string,
  take: CanvasTake,
  onRetry: () => void,
  opts: { message?: string; onPlayNow?: () => void } = {},
): HTMLElement {
  const row = el('div', { className: 'media-err-actions' });
  if (opts.onPlayNow) {
    row.append(
      el('button', {
        type: 'button',
        className: 'btn xs primary',
        onclick: (ev: Event) => {
          ev.stopPropagation();
          opts.onPlayNow?.();
        },
      }, '点击播放'),
    );
  }
  row.append(
    el('button', {
      type: 'button',
      className: 'btn xs',
      onclick: (ev: Event) => {
        ev.stopPropagation();
        onRetry();
      },
    }, '重试'),
  );
  if (canOpenExternally(take) && take.local_path) {
    const lp = take.local_path;
    row.append(
      el('button', {
        type: 'button',
        className: 'btn xs',
        onclick: (ev: Event) => {
          ev.stopPropagation();
          void openExternalMedia(projectId, lp);
        },
      }, '系统播放器'),
    );
  }
  const box = el('div', { className: 'media-err-box' }, el('span', null, opts.message || '加载失败'), row);
  box.addEventListener('pointerdown', (ev) => ev.stopPropagation());
  return box;
}

export function attachVideoCardMedia(opts: {
  box: HTMLElement;
  node: CanvasNode;
  projectId: string;
  take: CanvasTake;
  srcUrl: string | null;
  enqueueVideoLoad: (video: HTMLVideoElement, src: string) => void;
  attachVideoSrcNow: (video: HTMLVideoElement, src: string) => void;
}) {
  const { box, node, projectId, take, srcUrl, enqueueVideoLoad, attachVideoSrcNow } = opts;
  const video = el('video', {
    className: 'card-video',
    controls: true,
    preload: 'metadata',
    playsinline: true,
  }) as HTMLVideoElement;
  video.addEventListener('pointerdown', (ev) => ev.stopPropagation());

  let resolvedUrl = srcUrl;
  let loadingFallback = false;
  let loadingBlob = false;
  let blobFallbackTried = false;
  let upgradingNativePlay = false;
  const canUseBlob = Boolean(take.local_path && take.exists !== false && runtime?.getTransport()?.readPlaybackBlob);

  const playBadge = el('span', { className: 'media-play-badge', 'aria-hidden': 'true' }, '▶');
  const playHit = el(
    'button',
    {
      type: 'button',
      className: 'media-play-hit',
      'aria-label': '播放视频',
      title: '单击播放，双击影院放大',
    },
    playBadge,
  ) as HTMLButtonElement;

  const setCardLoading = (loading: boolean) => {
    loadingBlob = loading;
    box.classList.toggle('is-loading', loading);
    playBadge.textContent = loading ? '…' : '▶';
    playHit.setAttribute('aria-busy', loading ? 'true' : 'false');
  };

  const clearErr = () => box.querySelector('.media-err-box')?.remove();
  const showErr = (message = '加载失败', allowDirectPlay = false) => {
    clearErr();
    box.classList.remove('is-playing');
    box.append(
      buildErrorOverlay(
        projectId,
        take,
        () => {
          clearErr();
          void startCardPlayback({ forceReload: true });
        },
        {
          message,
          onPlayNow: allowDirectPlay
            ? () => {
                clearErr();
                pauseOtherVideos(video);
                void video.play().catch((err) => {
                  if (err && err.name !== 'AbortError') showErr('播放失败');
                });
              }
            : undefined,
        },
      ),
    );
  };

  const syncPlayState = () => {
    const playing = !video.paused && !video.ended;
    box.classList.toggle('is-playing', playing);
    playHit.setAttribute('aria-label', playing ? '暂停视频' : '播放视频');
    playHit.setAttribute('title', playing ? '单击暂停，双击影院放大' : '单击播放，双击影院放大');
  };

  const loadLazyAndPlay = async (playAfter: boolean): Promise<string | null> => {
    if (resolvedUrl) {
      if (!video.getAttribute('src')) attachVideoSrcNow(video, resolvedUrl);
      return resolvedUrl;
    }
    const readFallback = runtime?.getTransport()?.readMediaFallback;
    if (!take.local_path || !readFallback || loadingFallback) return null;
    loadingFallback = true;
    setCardLoading(true);
    try {
      const url = await readFallback(projectId, take.local_path).catch(() => null);
      if (!video.isConnected) return null;
      if (url) {
        resolvedUrl = url;
        attachVideoSrcNow(video, url);
        if (playAfter && !isPreviewOpen()) {
          pauseOtherVideos(video);
          void video.play().catch((err) => {
            if (err && err.name !== 'AbortError') showErr('无法播放该视频', true);
          });
        }
        return url;
      }
      showErr('加载失败');
      return null;
    } finally {
      loadingFallback = false;
      setCardLoading(false);
    }
  };

  const startCardPlayback = async (playOpts: { resumeAt?: number; forceReload?: boolean } = {}) => {
    clearErr();
    if (!resolvedUrl && !canUseBlob) {
      await loadLazyAndPlay(true);
      return;
    }
    const liveTime = video.readyState >= 1 && Number.isFinite(video.currentTime) ? video.currentTime : 0;
    const savedAttr = Number(video.dataset.savedTime || '0');
    const targetTime = playOpts.resumeAt ?? (liveTime > 0 ? liveTime : (Number.isFinite(savedAttr) ? savedAttr : 0));

    if (canUseBlob && take.local_path && (!blobFallbackTried || playOpts.forceReload)) {
      if (playOpts.forceReload) blobFallbackTried = false;
      const cachedUrl = !playOpts.forceReload ? getActivePlaybackUrl(projectId, take.local_path) : null;
      if (cachedUrl && video.getAttribute('src') === cachedUrl) {
        bumpPlaybackIntentSeq();
        pauseOtherVideos(video);
        void video.play().catch((err) => {
          if (err && err.name !== 'AbortError') showErr('点击继续播放', true);
        });
        return;
      }
      if (!cachedUrl) setCardLoading(true);
      try {
        const res = await preparePlaybackBlob({
          projectId,
          localPath: take.local_path,
          fallbackSrc: resolvedUrl,
          target: 'card',
          video,
          transport: runtime?.getTransport() ?? null,
          forceReload: playOpts.forceReload,
        });
        if (res.aborted || !video.isConnected || isPreviewOpen() || res.seq !== getPlaybackIntentSeq()) return;
        const playUrl = res.url || resolvedUrl;
        if (!playUrl) {
          showErr('加载失败');
          return;
        }
        if (!res.url) blobFallbackTried = true;
        if (video.getAttribute('src') !== playUrl) {
          video.src = playUrl;
          if (targetTime > 0) applySeekSafely(video, targetTime);
        }
        pauseOtherVideos(video);
        void video.play().catch((err) => {
          if (err && err.name !== 'AbortError') showErr('点击继续播放', true);
        });
      } finally {
        setCardLoading(false);
      }
      return;
    }

    if (resolvedUrl) {
      if (playOpts.forceReload) {
        const retryUrl = `${resolvedUrl}${resolvedUrl.includes('?') ? '&' : '?'}_r=${Date.now()}`;
        video.src = retryUrl;
        if (targetTime > 0) applySeekSafely(video, targetTime);
      } else if (!video.getAttribute('src')) {
        attachVideoSrcNow(video, resolvedUrl);
      }
      pauseOtherVideos(video);
      void video.play().catch((err) => {
        if (err && err.name !== 'AbortError') showErr('点击继续播放', true);
      });
    }
  };

  video.addEventListener('play', () => {
    clearErr();
    pauseOtherVideos(video);
    const curSrc = video.getAttribute('src') || '';
    if (canUseBlob && take.local_path && !curSrc.startsWith('blob:') && !blobFallbackTried && !loadingBlob && !upgradingNativePlay) {
      upgradingNativePlay = true;
      const resumeAt = video.readyState >= 1 && Number.isFinite(video.currentTime) ? video.currentTime : 0;
      try {
        video.pause();
      } catch {
        // ignore pause before upgrade
      }
      void startCardPlayback({ resumeAt }).finally(() => {
        upgradingNativePlay = false;
      });
      return;
    }
    syncPlayState();
  });
  video.addEventListener('playing', syncPlayState);
  video.addEventListener('pause', () => {
    if (video.readyState >= 1 && Number.isFinite(video.currentTime) && video.currentTime > 0) {
      video.dataset.savedTime = String(video.currentTime);
    }
    syncPlayState();
  });
  video.addEventListener('ended', syncPlayState);
  video.addEventListener('error', () => {
    if (!video.getAttribute('src')) return;
    const curSrc = video.getAttribute('src') || '';
    if (curSrc.startsWith('blob:') && !blobFallbackTried && resolvedUrl && take.local_path) {
      blobFallbackTried = true;
      markActiveBlobFailed(projectId, take.local_path);
      video.src = resolvedUrl;
      return;
    }
    showErr('加载失败');
  });

  attachStallGuard(video, () => {
    if (!video.isConnected || isPreviewOpen()) return;
    showErr('播放缓冲中断');
  });

  playHit.addEventListener('pointerdown', (ev) => ev.stopPropagation());
  playHit.addEventListener('click', (ev) => {
    ev.stopPropagation();
    if (ev.detail >= 2 || loadingBlob) return;
    clearErr();
    if (video.paused || video.ended) {
      void startCardPlayback();
    } else {
      bumpPlaybackIntentSeq();
      video.pause();
    }
  });

  playHit.addEventListener('dblclick', (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    openTheaterPreview(node, take, { cardVideo: video, src: resolvedUrl, triggerEl: playHit });
  });

  const actions = el(
    'div',
    { className: 'media-actions' },
    el('button', {
      type: 'button',
      className: 'media-act-btn',
      'aria-label': '影院放大播放',
      title: '影院放大播放',
      onclick: (ev: Event) => {
        ev.stopPropagation();
        openTheaterPreview(node, take, { cardVideo: video, src: resolvedUrl, triggerEl: ev.currentTarget as HTMLElement });
      },
    }, '放大'),
    el('button', {
      type: 'button',
      className: 'media-act-btn',
      'aria-label': '全屏播放',
      title: '全屏播放',
      onclick: (ev: Event) => {
        ev.stopPropagation();
        openTheaterPreview(node, take, {
          cardVideo: video,
          src: resolvedUrl,
          requestFullscreen: true,
          triggerEl: ev.currentTarget as HTMLElement,
        });
      },
    }, '全屏'),
  );
  if (canOpenExternally(take) && take.local_path) {
    const lp = take.local_path;
    actions.append(
      el('button', {
        type: 'button',
        className: 'media-act-btn',
        'aria-label': '用系统播放器打开',
        title: '系统播放器',
        onclick: (ev: Event) => {
          ev.stopPropagation();
          video.pause();
          void openExternalMedia(projectId, lp);
        },
      }, '系统'),
    );
  }
  actions.addEventListener('pointerdown', (ev) => ev.stopPropagation());

  box.classList.add('has-media', 'is-video');
  box.append(video, playHit, actions);
  if (resolvedUrl) {
    enqueueVideoLoad(video, resolvedUrl);
  }
}

export function attachImageCardMedia(opts: {
  box: HTMLElement;
  node: CanvasNode;
  projectId: string;
  take: CanvasTake;
  srcUrl: string | null;
  attachImgFallback: (img: HTMLImageElement, projectId: string, take: CanvasTake | null) => void;
}) {
  const { box, node, projectId, take, srcUrl, attachImgFallback } = opts;
  const img = el('img', {
    ...(srcUrl ? { src: srcUrl } : {}),
    alt: node.title || node.id,
    loading: 'lazy',
  }) as HTMLImageElement;
  attachImgFallback(img, projectId, take);

  const imgHit = el('button', {
    type: 'button',
    className: 'media-img-hit',
    'aria-label': `查看大图：${node.title || node.id}`,
    title: '点击放大查看',
    onclick: (ev: Event) => {
      ev.stopPropagation();
      openImagePreview(node, take, {
        src: img.currentSrc || img.getAttribute('src') || srcUrl,
        triggerEl: ev.currentTarget as HTMLElement,
      });
    },
  });
  imgHit.addEventListener('pointerdown', (ev) => ev.stopPropagation());

  const actions = el(
    'div',
    { className: 'media-actions' },
    el('button', {
      type: 'button',
      className: 'media-act-btn',
      'aria-label': '放大查看图片',
      title: '放大查看',
      onclick: (ev: Event) => {
        ev.stopPropagation();
        openImagePreview(node, take, {
          src: img.currentSrc || img.getAttribute('src') || srcUrl,
          triggerEl: ev.currentTarget as HTMLElement,
        });
      },
    }, '放大'),
  );
  if (canOpenExternally(take) && take.local_path) {
    const lp = take.local_path;
    actions.append(
      el('button', {
        type: 'button',
        className: 'media-act-btn',
        'aria-label': '用系统查看器打开',
        title: '系统打开',
        onclick: (ev: Event) => {
          ev.stopPropagation();
          void openExternalMedia(projectId, lp);
        },
      }, '系统'),
    );
  }
  actions.addEventListener('pointerdown', (ev) => ev.stopPropagation());

  box.classList.add('is-image');
  box.append(img, imgHit, actions);
}
