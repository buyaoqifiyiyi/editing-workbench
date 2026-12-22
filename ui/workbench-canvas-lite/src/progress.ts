import { el } from './dom';
import type { CanvasDoc } from './types';

const states: Record<string, string> = {
  submitting: '提交中', submitted: '已提交', queued: '排队中', polling: '生成中',
  running: '生成中', downloading: '下载中', completed: '已完成', failed: '失败',
  submission_unknown: '提交结果待核对',
};

export function generationSummary(doc: CanvasDoc | null) {
  const jobs = doc?.jobs ?? [];
  const totals = new Map<string, number>();
  let active = 0, uncertain = 0, unquoted = 0;
  for (const job of jobs) {
    if (job.status === 'submission_unknown') uncertain++;
    else if (!['completed', 'failed'].includes(job.status)) active++;
    const currency = job.cost?.currency?.toUpperCase();
    const amount = job.cost?.amount;
    if (!currency || currency === 'UNKNOWN' || amount == null) unquoted++;
    else totals.set(currency, (totals.get(currency) ?? 0) + amount);
  }
  const nodes = (doc?.nodes ?? []).filter(n => n.status === 'generating' && !jobs.some(j =>
    j.node_id === n.id && !['completed', 'failed'].includes(j.status)));
  return { jobs, active: active + nodes.length, nodes, totals, uncertain, unquoted };
}

export function progressPanel(doc: CanvasDoc | null, close: () => void) {
  const { jobs, active, nodes, totals, uncertain, unquoted } = generationSummary(doc);
  const body = el('div', { className: 'drawer-body progress-body' });
  const prices = Array.from(totals, ([unit, value]) => Number(value.toFixed(6)) + ' ' + unit);
  if (unquoted) prices.push(unquoted + ' 项未报价');
  const info = [active + ' 进行中', jobs.filter(j => j.status === 'completed').length + ' 已完成',
    jobs.filter(j => j.status === 'failed').length + ' 失败'];
  if (uncertain) info.push(uncertain + ' 待核对');
  body.append(el('strong', null, info.join(' · ')));
  if (prices.length) body.append(el('div', { className: 'estimate' }, '项目预估费用 · ' + prices.join(' / '),
    el('small', null, '含失败和待核对任务的预留金额，实际扣费以渠道为准。')));
  const titles = new Map(doc?.nodes.map(n => [n.id, n.title]));
  const items = el('ul', { className: 'job-list' });
  for (const node of nodes) items.append(el('li', null, node.title, el('span', { className: 'badge warn' }, '生成中')));
  for (const job of jobs) {
    const cost = job.cost;
    const price = cost?.label || (cost?.amount != null ? [cost.amount, cost.currency].join(' ') : '未报价');
    const tag = job.status === 'completed' ? 'ok' : job.status === 'failed' ? 'err' : 'warn';
    const name = job.node_id && titles.get(job.node_id);
    items.append(el('li', { title: job.id },
      el('strong', null, name || job.node_id || (job.kind === 'image' ? '图片' : '视频')),
      el('span', { className: 'badge ' + tag }, states[job.status] || job.status),
      el('small', null, [job.provider_id, job.model_id || job.offering_key, price].filter(Boolean).join(' · ')),
      job.error ? el('small', { className: 'error-text' }, job.error) : null));
  }
  body.append(items.childElementCount ? items : el('p', null, '当前项目还没有生成任务。'));
  const fragment = document.createDocumentFragment();
  fragment.append(el('div', { className: 'drawer-backdrop', onclick: close }),
    el('aside', { className: 'drawer', role: 'dialog', 'aria-label': '生成进度' },
      el('div', { className: 'drawer-head' }, el('h2', null, '生成进度'),
        el('button', { className: 'btn xs ghost', onclick: close }, '关闭')), body));
  return fragment;
}
