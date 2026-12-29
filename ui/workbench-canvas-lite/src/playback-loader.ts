import type { CanvasTransport } from './transport';

export interface ActivePlaybackState {
  key: string;
  objectUrl: string | null;
  fallbackSrc: string | null;
  controller: AbortController | null;
  promise: Promise<string | null> | null;
  cardVideo: HTMLVideoElement | null;
  dialogVideo: HTMLVideoElement | null;
  blobFailed: boolean;
}

export interface PreparePlaybackOptions {
  projectId: string;
  localPath: string;
  fallbackSrc: string | null;
  target: 'card' | 'dialog';
  video: HTMLVideoElement;
  transport: CanvasTransport | null;
  forceReload?: boolean;
}

export interface PreparePlaybackResult {
  seq: number;
  url: string | null;
  isBlob: boolean;
  aborted: boolean;
}

let active: ActivePlaybackState | null = null;
let intentSeq = 0;

export function makePlaybackKey(projectId: string, localPath: string): string {
  return `${projectId}\0${localPath}`;
}

export function getPlaybackIntentSeq(): number {
  return intentSeq;
}

export function bumpPlaybackIntentSeq(): number {
  intentSeq += 1;
  return intentSeq;
}

export function isPlaybackPreparing(): boolean {
  return Boolean(active && active.promise !== null);
}

export function getActivePlaybackUrl(projectId: string, localPath: string): string | null {
  if (!active || active.blobFailed || !active.objectUrl) return null;
  return active.key === makePlaybackKey(projectId, localPath) ? active.objectUrl : null;
}

export function applySeekSafely(video: HTMLVideoElement, targetTime: number) {
  if (!Number.isFinite(targetTime) || targetTime <= 0) return;
  const doSeek = () => {
    if (!video.isConnected) return;
    try {
      const maxT = Number.isFinite(video.duration) && video.duration > 0.1 ? video.duration - 0.05 : targetTime;
      video.currentTime = Math.max(0, Math.min(targetTime, maxT));
    } catch {
      // ignore seek errors before media is ready
    }
  };
  if (video.readyState >= 1) {
    doSeek();
  } else {
    video.addEventListener('loadedmetadata', doSeek, { once: true });
  }
}

function restoreCardToMetadata(entry: ActivePlaybackState) {
  const cardVid = entry.cardVideo;
  if (!cardVid || !cardVid.isConnected) return;
  const curSrc = cardVid.getAttribute('src') || '';
  if (!entry.objectUrl || curSrc !== entry.objectUrl) return;
  const rawTime = Number.isFinite(cardVid.currentTime) ? cardVid.currentTime : 0;
  const savedAttr = Number(cardVid.dataset.savedTime || '0');
  const preserveTime = rawTime > 0 ? rawTime : (Number.isFinite(savedAttr) ? savedAttr : 0);
  if (preserveTime > 0) {
    cardVid.dataset.savedTime = String(preserveTime);
  }
  try {
    cardVid.pause();
  } catch {
    // ignore pause error
  }
  if (entry.fallbackSrc) {
    cardVid.src = entry.fallbackSrc;
    if (preserveTime > 0) applySeekSafely(cardVid, preserveTime);
  } else {
    cardVid.removeAttribute('src');
    try {
      cardVid.load();
    } catch {
      // ignore load error
    }
  }
}

export function releaseActivePlayback(opts: { keepCardMetadata?: boolean } = {}) {
  const prev = active;
  active = null;
  if (!prev) return;
  if (prev.controller) {
    try {
      prev.controller.abort();
    } catch {
      // ignore abort error
    }
  }
  if (opts.keepCardMetadata !== false) {
    restoreCardToMetadata(prev);
  }
  if (prev.objectUrl) {
    try {
      URL.revokeObjectURL(prev.objectUrl);
    } catch {
      // ignore revoke error
    }
  }
}

export function markActiveBlobFailed(projectId: string, localPath: string) {
  const key = makePlaybackKey(projectId, localPath);
  if (!active || active.key !== key) return;
  active.blobFailed = true;
  if (active.objectUrl) {
    const staleUrl = active.objectUrl;
    active.objectUrl = null;
    try {
      URL.revokeObjectURL(staleUrl);
    } catch {
      // ignore revoke error
    }
  }
}

export function detachDialogFromActivePlayback(
  dialogVideo: HTMLVideoElement,
  cardVideo: HTMLVideoElement | null,
  savedTime: number,
  muted: boolean,
  volume: number,
) {
  const cur = active;
  if (cur && cur.dialogVideo === dialogVideo) {
    cur.dialogVideo = null;
  }
  if (cardVideo && cardVideo.isConnected) {
    cardVideo.muted = muted;
    cardVideo.volume = volume;
    if (savedTime > 0) {
      cardVideo.dataset.savedTime = String(savedTime);
    }
    if (cur && cur.objectUrl && !cur.blobFailed && (cur.cardVideo === cardVideo || !cur.cardVideo)) {
      cur.cardVideo = cardVideo;
      if (cardVideo.getAttribute('src') !== cur.objectUrl) {
        try {
          cardVideo.pause();
        } catch {
          // ignore
        }
        cardVideo.src = cur.objectUrl;
      }
      if (savedTime > 0) {
        applySeekSafely(cardVideo, savedTime);
      }
      return;
    }
    if (savedTime > 0) {
      applySeekSafely(cardVideo, savedTime);
    }
  } else if (cur && (!cur.cardVideo || !cur.cardVideo.isConnected)) {
    releaseActivePlayback({ keepCardMetadata: false });
  }
}

export async function preparePlaybackBlob(opts: PreparePlaybackOptions): Promise<PreparePlaybackResult> {
  const seq = bumpPlaybackIntentSeq();
  const { projectId, localPath, fallbackSrc, target, video, transport, forceReload } = opts;
  const readBlob = transport?.readPlaybackBlob;
  if (!readBlob) {
    return { seq, url: null, isBlob: false, aborted: false };
  }

  const key = makePlaybackKey(projectId, localPath);
  if (forceReload && active && active.key === key) {
    releaseActivePlayback({ keepCardMetadata: false });
  }

  if (active && active.key === key) {
    if (target === 'card') active.cardVideo = video;
    else active.dialogVideo = video;
    if (fallbackSrc) active.fallbackSrc = fallbackSrc;

    if (active.objectUrl && !active.blobFailed) {
      return { seq, url: active.objectUrl, isBlob: true, aborted: false };
    }
    if (active.promise) {
      const resolved = await active.promise;
      const aborted = seq !== intentSeq;
      return { seq, url: resolved, isBlob: Boolean(resolved), aborted };
    }
    if (active.blobFailed) {
      return { seq, url: null, isBlob: false, aborted: false };
    }
  }

  if (active && active.key !== key) {
    releaseActivePlayback({ keepCardMetadata: true });
  }

  const controller = new AbortController();
  const entry: ActivePlaybackState = {
    key,
    objectUrl: null,
    fallbackSrc,
    controller,
    promise: null,
    cardVideo: target === 'card' ? video : null,
    dialogVideo: target === 'dialog' ? video : null,
    blobFailed: false,
  };
  active = entry;

  entry.promise = (async () => {
    try {
      const blob = await readBlob(projectId, localPath, controller.signal);
      if (controller.signal.aborted || active !== entry) return null;
      if (!blob) {
        entry.blobFailed = true;
        return null;
      }
      const objectUrl = URL.createObjectURL(blob);
      if (controller.signal.aborted || active !== entry) {
        try {
          URL.revokeObjectURL(objectUrl);
        } catch {
          // ignore
        }
        return null;
      }
      entry.objectUrl = objectUrl;
      return objectUrl;
    } catch {
      if (active === entry && !controller.signal.aborted) {
        entry.blobFailed = true;
      }
      return null;
    } finally {
      if (active === entry) {
        entry.controller = null;
        entry.promise = null;
      }
    }
  })();

  const resolved = await entry.promise;
  const aborted = seq !== intentSeq || controller.signal.aborted;
  return { seq, url: resolved, isBlob: Boolean(resolved), aborted };
}
