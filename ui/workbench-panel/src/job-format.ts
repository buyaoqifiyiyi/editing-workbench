import type { JobView } from './types';

export interface JobPresentation {
  tone: 'running' | 'ok' | 'warn' | 'err';
  badgeText: string;
  headline: string;
  detailLine?: string;
  hint?: string;
  percent: number | null;
  stepBadge?: string;
  rawLog: string;
  doneMarkers: number;
}

const FRIENDLY_NAMES: Record<string, string> = {
  whisper: 'Whisper large-v3-turbo 语音听写',
  birefnet: 'BiRefNet 满血抠像',
  siglip2: 'SigLIP 2 SO400M 中文搜镜',
  rvm: 'RVM 视频人像抠图',
  rife: 'RIFE 光流补帧',
  demucs: 'Demucs 人声分轨',
  clap: 'CLAP 音效搜索',
  depth: 'Depth Anything V2 景深',
  neuflow: 'NeuFlow 光流分析',
  deepfilter: 'DeepFilterNet 口播降噪',
  silero_vad: 'Silero VAD 自动剪气口',
  yunet: 'YuNet 人脸追踪',
  beat_this: 'Beat This 节拍识别',
  filmcraft: 'FilmCraft 剪辑引擎',
  effectcraft: 'EffectCraft 特效引擎',
  ffmpeg: 'FFmpeg 音视频处理',
  hyperframes: 'HyperFrames 数据动效',
  blender_skills: 'Blender 3D 技能库',
  pyscenedetect: 'PySceneDetect 镜头切分',
  matanyone2: 'MatAnyone 2 精细抠像',
  depth_video: '时域视频景深模型',
  acestep: 'ACE-Step 1.5 原创配乐',
  allin1: 'All-In-One 音乐结构分析',
  gflow: 'Google Flow',
  colab: 'Google Colab',
  libtv: 'LibTV',
  motion: 'OpenMotion 模板动效',
};

function friendlyName(raw: string): string {
  const key = raw.trim();
  if (!key) return '组件';
  return FRIENDLY_NAMES[key] || FRIENDLY_NAMES[key.toLowerCase()] || key;
}

export function humanizeErrorMessage(raw: string): { summary: string; hint?: string } {
  const text = (raw || '').trim();
  const low = text.toLowerCase();

  if (!text) {
    return {
      summary: '操作未能完成，后台未返回详细错误说明',
      hint: '可点击「查看日志」或「复制日志」发给助手帮忙排查。',
    };
  }
  if (low.includes('another openedit bootstrap task is already running') || low.includes('another openedit craft upgrade is running')) {
    return {
      summary: '后台已经有一个下载或升级任务正在运行中',
      hint: '不用重复点击，等它跑完即可；或点右上角刷新按钮查看最新状态。',
    };
  }
  if (low.includes('concurrent job limit reached') || low.includes('retained job limit')) {
    return {
      summary: '同时运行的后台任务数量已达上限',
      hint: '请先等待当前任务完成，或取消不需要的任务后再试。',
    };
  }
  if (low.includes('timed out') || low.includes('timeouterror') || low.includes('readtimeout') || low.includes('timed_out')) {
    return {
      summary: '连接下载服务器超时（网络波动或海外节点较慢）',
      hint: '建议点击右上角齿轮「设置」，开启「HuggingFace 国内镜像」或配置代理后重试。',
    };
  }
  if (
    low.includes('urlerror')
    || low.includes('connectionreset')
    || low.includes('connection aborted')
    || low.includes('remotedisconnected')
    || low.includes('sslerror')
    || low.includes('certificate_verify_failed')
    || low.includes('getaddrinfo failed')
    || low.includes('name resolution')
    || low.includes('failed to establish')
    || low.includes('http error 403')
    || low.includes('http error 404')
    || low.includes('http error 502')
    || low.includes('http error 503')
    || low.includes('proxyerror')
  ) {
    return {
      summary: '网络连接中断或暂时连不上模型下载源',
      hint: '请检查网络与代理设置，或在右上角「设置」中开启国内镜像后重试。',
    };
  }
  if (low.includes('no space left') || low.includes('enospc') || low.includes('winerror 112') || low.includes('disk full')) {
    return {
      summary: '磁盘剩余空间不足，无法继续保存下载文件',
      hint: '请先清理系统盘空间后再重新点击安装。',
    };
  }
  if (low.includes('sha-256 mismatch') || low.includes('checksum')) {
    return {
      summary: '下载文件校验未通过（传输中途可能出现损坏）',
      hint: '临时残损文件已自动清除，直接重新点击安装即可。',
    };
  }
  if (low.includes('npm not found')) {
    return {
      summary: '未检测到 Node.js / npm 环境，暂时无法安装 HyperFrames',
      hint: '请先在本机安装 Node.js（22.19 或以上），重启工作台后再试。',
    };
  }
  if (low.includes('git not found')) {
    return {
      summary: '未检测到 Git，暂时无法拉取代码依赖',
      hint: '请先安装 Git 并重启工作台后再试。',
    };
  }
  if (low.includes('pip install') && low.includes('failed')) {
    return {
      summary: 'Python 依赖包安装失败（通常是下载源超时或被拦截）',
      hint: '可点击下方或右上角「查看日志」/「复制日志」，发给助手帮你快速排查。',
    };
  }
  if (
    (low.includes('colab') || low.includes('rclone') || low.includes('gdrive') || low.includes('drive'))
    && (low.includes('not authenticated') || low.includes('unauthorized') || low.includes('oauth') || low.includes('login') || low.includes('missing'))
  ) {
    return {
      summary: 'Google Colab 或 Google Drive 尚未完成登录授权',
      hint: '请先打开「云端算力与扩展连接引导」完成登录授权，再点重试。',
    };
  }
  if (low.includes('unknown job_id') || text.includes('任务不存在')) {
    return {
      summary: '该后台任务已结束或已被重启清理',
      hint: '可以刷新工作台确认当前安装状态，如未完成可重新点击安装。',
    };
  }

  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const last = lines[lines.length - 1] || text;
  const cleaned = last.replace(/^\[OpenEdit(?::error)?\]\s*/i, '').trim();
  const clipped = cleaned.length > 120 ? `${cleaned.slice(0, 117)}...` : cleaned;
  return {
    summary: `任务出现异常：${clipped}`,
    hint: '原始运行日志已自动为你展开，点「复制日志」发给助手即可秒定位原因。',
  };
}

function extractTrailingJson(text: string): Record<string, unknown> | null {
  const src = (text || '').trim();
  if (!src) return null;
  const end = src.lastIndexOf('}');
  if (end < 0) return null;

  let depth = 0;
  let inString = false;
  let escaped = false;
  for (let i = end; i >= 0; i -= 1) {
    const ch = src[i];
    if (inString) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
      continue;
    }
    if (ch === '"') {
      inString = true;
      continue;
    }
    if (ch === '}') {
      depth += 1;
    } else if (ch === '{') {
      depth -= 1;
      if (depth === 0) {
        const candidate = src.slice(i, end + 1);
        try {
          const parsed = JSON.parse(candidate);
          if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
            return parsed as Record<string, unknown>;
          }
        } catch {
          return null;
        }
        return null;
      }
    }
  }
  return null;
}

function parseRunningProgress(lines: string[], baseLabel: string): {
  headline: string;
  detailLine?: string;
  percent: number | null;
  stepBadge?: string;
} {
  let stepBadge: string | undefined;
  let coarsePercent: number | null = null;
  let stepHeadline: string | undefined;

  for (let i = lines.length - 1; i >= 0; i -= 1) {
    const line = lines[i];

    // Live byte progress emitted by bootstrap_tools.download_file
    const progPctMatch = line.match(/^\[OpenEdit:progress\]\s*(.+?)\s*\|\s*([0-9.]+)\/([0-9.]+)\s*MB\s*\((\d+)%\)\s*\|\s*(.+)$/);
    if (progPctMatch) {
      const target = progPctMatch[1].trim();
      const doneMb = progPctMatch[2];
      const totalMb = progPctMatch[3];
      const pct = Math.max(1, Math.min(99, Number(progPctMatch[4])));
      const speed = progPctMatch[5].trim();
      // Find latest step badge if present earlier
      for (let j = i - 1; j >= 0; j -= 1) {
        const sm = lines[j].match(/^\[OpenEdit\s+(\d+)\/(\d+)\]/);
        if (sm) {
          stepBadge = `第 ${sm[1]}/${sm[2]} 步`;
          break;
        }
      }
      return {
        headline: `正在下载 ${target}`,
        detailLine: `已下载 ${doneMb} / ${totalMb} MB (${pct}%) · 速度 ${speed}`,
        percent: pct,
        stepBadge,
      };
    }

    const progUnknownMatch = line.match(/^\[OpenEdit:progress\]\s*(.+?)\s*\|\s*已下载\s*([0-9.]+)\s*MB\s*\|\s*(.+)$/);
    if (progUnknownMatch) {
      const target = progUnknownMatch[1].trim();
      const doneMb = progUnknownMatch[2];
      const speed = progUnknownMatch[3].trim();
      for (let j = i - 1; j >= 0; j -= 1) {
        const sm = lines[j].match(/^\[OpenEdit\s+(\d+)\/(\d+)\]/);
        if (sm) {
          stepBadge = `第 ${sm[1]}/${sm[2]} 步`;
          break;
        }
      }
      return {
        headline: `正在下载 ${target}`,
        detailLine: `已下载 ${doneMb} MB · 速度 ${speed}`,
        percent: null,
        stepBadge,
      };
    }

    if (!stepHeadline) {
      const stepNewMatch = line.match(/^\[OpenEdit\s+(\d+)\/(\d+)\]\s*正在下载\/安装\s+(.+?)\s*\(([a-z0-9_-]+),\s*(~?[^)]+)\)\.{0,3}$/i);
      if (stepNewMatch) {
        const cur = Number(stepNewMatch[1]);
        const tot = Number(stepNewMatch[2]);
        const disp = stepNewMatch[3].trim();
        const sizeTxt = stepNewMatch[5].trim();
        stepBadge = `第 ${cur}/${tot} 步`;
        coarsePercent = tot > 1 ? Math.max(4, Math.min(95, Math.round(((cur - 0.5) / tot) * 100))) : null;
        stepHeadline = `正在下载并配置 ${disp}（约 ${sizeTxt.replace(/^~/, '')}）`;
        break;
      }

      const stepOldMatch = line.match(/^\[OpenEdit\s+(\d+)\/(\d+)\]\s*正在下载\/安装\s+([a-z0-9_-]+)\s*\((~?[^)]+)\)\.{0,3}$/i);
      if (stepOldMatch) {
        const cur = Number(stepOldMatch[1]);
        const tot = Number(stepOldMatch[2]);
        const disp = friendlyName(stepOldMatch[3]);
        const sizeTxt = stepOldMatch[4].trim();
        stepBadge = `第 ${cur}/${tot} 步`;
        coarsePercent = tot > 1 ? Math.max(4, Math.min(95, Math.round(((cur - 0.5) / tot) * 100))) : null;
        stepHeadline = `正在下载并配置 ${disp}（约 ${sizeTxt.replace(/^~/, '')}）`;
        break;
      }

      const ffmpegMatch = line.match(/^\[OpenEdit\s+(\d+)\/(\d+)\]\s*正在自动检查\/安装\s*FFmpeg/i);
      if (ffmpegMatch) {
        const cur = Number(ffmpegMatch[1]);
        const tot = Number(ffmpegMatch[2]);
        stepBadge = `第 ${cur}/${tot} 步`;
        coarsePercent = tot > 1 ? Math.max(4, Math.min(95, Math.round(((cur - 0.5) / tot) * 100))) : null;
        stepHeadline = '正在自动检测并配置 FFmpeg 音视频基础组件...';
        break;
      }

      if (line.includes('正在安装 Python AI 依赖')) {
        stepHeadline = '正在安装 Python AI 运行库（首次配置需要几分钟，请耐心等待）...';
        break;
      }
      if (line.includes('[OpenEdit] 正在配置扩展')) {
        stepHeadline = line.replace('[OpenEdit]', '').trim();
        break;
      }
      if (line.includes('[OpenEdit:done]')) {
        const doneItem = line.replace('[OpenEdit:done]', '').trim();
        stepHeadline = `已完成 ${doneItem}，正在衔接下一步...`;
        break;
      }
      if (line.startsWith('[openedit-cloud]')) {
        const body = line.replace('[openedit-cloud]', '').trim().toLowerCase();
        if (body.includes('allocating')) stepHeadline = '正在向 Google Colab 申请云端 GPU 实例...';
        else if (body.includes('allocated') || body.includes('reusing')) stepHeadline = 'Colab GPU 实例已就绪，正在衔接云盘环境...';
        else if (body.includes('stopping')) stepHeadline = '正在关闭 Colab 云端实例并停止计费...';
        else if (body.includes('credentials') || body.includes('rclone') || body.includes('manifest')) stepHeadline = '正在同步 Google Drive 云盘缓存与凭证...';
        else stepHeadline = '正在连接并配置 Colab 云端环境...';
        break;
      }
    }
  }

  return {
    headline: stepHeadline || `正在准备并执行：${baseLabel}...`,
    detailLine: stepHeadline ? '正在后台持续处理，你可以切换界面但先别关闭 Antigravity' : '正在连接后台任务并准备资源，请稍候...',
    percent: coarsePercent,
    stepBadge,
  };
}

function summarizeSucceededJson(payload: Record<string, unknown>, label: string): Omit<JobPresentation, 'rawLog' | 'doneMarkers'> {
  const status = typeof payload.status === 'string' ? payload.status : '';

  // 1) Bootstrap or Tier install result
  const boot = (payload.bootstrap && typeof payload.bootstrap === 'object'
    ? (payload.bootstrap as Record<string, unknown>)
    : payload);
  const summary = boot.summary && typeof boot.summary === 'object'
    ? (boot.summary as Record<string, unknown>)
    : null;

  if (summary && ('installed' in summary || 'already_installed' in summary)) {
    const installedCount = Number(summary.installed || 0);
    const alreadyCount = Number(summary.already_installed || 0);
    const failedCount = Number(summary.failed || 0);
    const components = Array.isArray(boot.components) ? (boot.components as Array<Record<string, unknown>>) : [];
    const failedItems = components.filter((c) => c.status === 'failed');

    if (failedCount > 0 || status === 'failed') {
      const firstErr = failedItems.map((c) => String(c.error || '')).find(Boolean) || String(payload.error || '');
      const names = failedItems.map((c) => friendlyName(String(c.id || ''))).join('、');
      const hum = humanizeErrorMessage(firstErr);
      return {
        tone: 'err',
        badgeText: '部分失败',
        headline: names ? `${names} 未安装成功：${hum.summary}` : hum.summary,
        detailLine: `本次新装 ${installedCount} 项 · 已就绪 ${alreadyCount} 项 · 失败 ${failedCount} 项`,
        hint: hum.hint,
        percent: 100,
      };
    }

    const parts: string[] = [];
    if (installedCount > 0) parts.push(`新装/升级 ${installedCount} 项`);
    if (alreadyCount > 0) parts.push(`已有就绪 ${alreadyCount} 项`);
    return {
      tone: 'ok',
      badgeText: '已完成',
      headline: installedCount > 0 ? `${label} 已全部装好` : `${label} 原本就已就绪`,
      detailLine: parts.length > 0 ? `${parts.join(' · ')}，所有功能都可以直接使用了` : '全部组件均已准备就绪',
      percent: 100,
    };
  }

  // 2) Cloud GPU tier (incomplete vs passed)
  if (payload.tier === 'cloud-gpu') {
    if (status === 'incomplete') {
      return {
        tone: 'warn',
        badgeText: '需继续授权',
        headline: '云端核心已装好，还差 Google Colab / Drive 登录授权',
        detailLine: '按下方「云端算力与扩展连接引导」完成登录和初始化后即可全面接管。',
        percent: 100,
      };
    }
    return {
      tone: 'ok',
      badgeText: '已就绪',
      headline: '云端高显存档已配置完成',
      detailLine: '本地保持轻量化剪辑核心，大显存重型 AI 会自动转到 Colab 运行。',
      percent: 100,
    };
  }

  // 3) Extension install / uninstall
  if (status === 'installed' && typeof payload.id === 'string') {
    const extName = friendlyName(payload.id);
    const runtime = payload.runtime && typeof payload.runtime === 'object' ? (payload.runtime as Record<string, unknown>) : null;
    const rtDetail = runtime && typeof runtime.detail === 'string' && runtime.detail.trim() ? runtime.detail.trim() : '';
    const rtWarn = runtime && typeof runtime.rclone_warning === 'string' ? runtime.rclone_warning : '';
    if (runtime && runtime.status === 'failed') {
      const hum = humanizeErrorMessage(String(runtime.error || ''));
      return {
        tone: 'err',
        badgeText: '配置失败',
        headline: `${extName} 运行环境未配置成功：${hum.summary}`,
        hint: hum.hint,
        percent: 100,
      };
    }
    return {
      tone: 'ok',
      badgeText: '已安装',
      headline: `${extName} 已下载并配置完成`,
      detailLine: rtDetail || '如未立即生效，重启一次工作台即可识别。',
      ...(rtWarn ? { hint: `补充提醒：rclone 配置有提醒（${rtWarn}），可在云端引导里核对。` } : {}),
      percent: 100,
    };
  }

  if (status === 'uninstalled' || label.startsWith('移除')) {
    return {
      tone: 'ok',
      badgeText: '已移除',
      headline: `${label} 完成`,
      detailLine: '已清理对应扩展插件，不会影响核心剪辑和已下载模型。',
      percent: 100,
    };
  }

  // 4) Cloud operations
  if (status === 'started' || status === 'already_running') {
    const gpu = typeof payload.gpu === 'string' && payload.gpu ? `${payload.gpu} ` : '';
    return {
      tone: 'ok',
      badgeText: '已开机',
      headline: status === 'already_running' ? `Colab ${gpu}常驻机已经在运行中，可直接复用` : `Colab ${gpu}常驻机已开启`,
      detailLine: '记得任务全部做完后点「关机停表」，避免继续消耗算力点数。',
      percent: 100,
    };
  }

  if (status === 'stopped' || label.includes('停')) {
    return {
      tone: 'ok',
      badgeText: '已停表',
      headline: '已停止所有活动中的 Colab 云端实例',
      detailLine: '云端显卡当前处于待机 0 实例状态，不再产生按小时计费。',
      percent: 100,
    };
  }

  if (label.includes('云端一键初始化') || ('cloud' in payload && 'checks' in payload)) {
    const cloudObj = payload.cloud && typeof payload.cloud === 'object' ? (payload.cloud as Record<string, unknown>) : null;
    if (status === 'incomplete' || (cloudObj && cloudObj.ready === false)) {
      return {
        tone: 'warn',
        badgeText: '待完成授权',
        headline: '云端基础工具已就绪，还差账号登录授权',
        detailLine: '请在下方「云端算力与扩展连接引导」完成 Colab / Google Drive 授权后点刷新。',
        percent: 100,
      };
    }
    return {
      tone: 'ok',
      badgeText: '云端已打通',
      headline: 'Colab 云端与 Google Drive 缓存工作区已准备就绪',
      detailLine: '高显存 AI 模型与云端剪辑协同能力现已全部可用。',
      percent: 100,
    };
  }

  if (label.includes('缓存') || 'removed_count' in payload || 'freed_bytes' in payload) {
    const count = typeof payload.removed_count === 'number' ? payload.removed_count : (Array.isArray(payload.removed) ? payload.removed.length : null);
    return {
      tone: 'ok',
      badgeText: '已清理',
      headline: 'Google Drive 云盘模型缓存已清理',
      detailLine: count !== null ? `本次共清理 ${count} 项缓存记录（下次用到对应模型时会自动重新拉取）。` : '已清理对应缓存（下次用到时会自动重新同步）。',
      percent: 100,
    };
  }

  // 5) Workbench update / generic message
  if (status === 'failed' || (typeof payload.error === 'string' && payload.error.trim())) {
    const hum = humanizeErrorMessage(String(payload.error || ''));
    return {
      tone: 'err',
      badgeText: '执行失败',
      headline: hum.summary,
      hint: hum.hint,
      percent: 100,
    };
  }

  if (typeof payload.message === 'string' && payload.message.trim()) {
    return {
      tone: 'ok',
      badgeText: '已完成',
      headline: payload.message.trim(),
      percent: 100,
    };
  }

  return {
    tone: 'ok',
    badgeText: '已完成',
    headline: `${label} 已顺利完成`,
    percent: 100,
  };
}

export function formatJobPresentation(job: JobView): JobPresentation {
  const combinedParts = [job.stderr?.trim(), job.stdout?.trim(), job.log?.trim()].filter((v): v is string => Boolean(v));
  // Deduplicate exact identical chunks when job.log already mirrors stderr+stdout
  let rawLog = '';
  if (job.stderr?.trim() || job.stdout?.trim()) {
    const merged = [job.stderr?.trim(), job.stdout?.trim()].filter(Boolean).join('\n');
    rawLog = merged.length >= (job.log?.trim().length || 0) ? merged : (job.log?.trim() || merged);
  } else {
    rawLog = combinedParts[0] || '';
  }

  const lines = rawLog.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const doneMarkers = lines.filter((line) => line.startsWith('[OpenEdit:done]')).length;
  const label = job.label || '后台任务';
  const state = job.state || 'running';

  if (state === 'cancelling') {
    return {
      tone: 'warn',
      badgeText: '正在停止',
      headline: '正在取消当前后台任务...',
      detailLine: '正在安全中止下载并清理临时残损文件，请稍候。',
      percent: null,
      rawLog,
      doneMarkers,
    };
  }

  if (state === 'running' || state === 'timing_out') {
    const parsed = parseRunningProgress(lines, label);
    return {
      tone: 'running',
      badgeText: '进行中',
      headline: parsed.headline,
      detailLine: parsed.detailLine,
      ...(job.attachedNotice ? { hint: job.attachedNotice } : {}),
      percent: parsed.percent,
      stepBadge: parsed.stepBadge,
      rawLog,
      doneMarkers,
    };
  }

  if (state === 'cancelled') {
    return {
      tone: 'warn',
      badgeText: '已取消',
      headline: `已手动取消「${label}」`,
      detailLine: '未下完的临时文件不会破坏现有环境，随时可以重新开始。',
      percent: null,
      rawLog,
      doneMarkers,
    };
  }

  const jsonPayload = extractTrailingJson(job.stdout || rawLog);

  if (state === 'succeeded') {
    if (jsonPayload) {
      const res = summarizeSucceededJson(jsonPayload, label);
      return { ...res, rawLog, doneMarkers };
    }
    return {
      tone: 'ok',
      badgeText: '已完成',
      headline: `${label} 已顺利完成`,
      percent: 100,
      rawLog,
      doneMarkers,
    };
  }

  // Failed / timed_out / unknown
  if (state === 'timed_out') {
    const hum = humanizeErrorMessage('timed_out');
    return {
      tone: 'err',
      badgeText: '执行超时',
      headline: `${label} 等待超时：${hum.summary}`,
      hint: hum.hint,
      percent: null,
      rawLog,
      doneMarkers,
    };
  }

  let errRaw = '';
  if (jsonPayload && typeof jsonPayload.error === 'string' && jsonPayload.error.trim()) {
    errRaw = jsonPayload.error.trim();
  } else {
    const errLines = lines.filter((line) => line.startsWith('[OpenEdit:error]') || /error|exception|failed|timed out/i.test(line));
    errRaw = errLines[errLines.length - 1] || lines[lines.length - 1] || rawLog;
  }
  const hum = humanizeErrorMessage(errRaw);
  return {
    tone: 'err',
    badgeText: '执行失败',
    headline: hum.summary,
    ...(jsonPayload && jsonPayload.tier ? { detailLine: `任务「${label}」未能全部完成` } : {}),
    hint: hum.hint,
    percent: null,
    rawLog,
    doneMarkers,
  };
}
