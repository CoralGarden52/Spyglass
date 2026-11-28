export const statusLabels: Record<string, string> = {
  pending: '等待执行',
  running: '运行中',
  completed: '已完成',
  complete: '已完成',
  failed: '失败',
  cancelled: '已取消',
  cancel_requested: '正在取消',
  waiting_approval: '等待确认',
  needs_review: '需复核',
  partial: '部分结果',
  valid: '可引用',
  rejected: '未采纳',
  supported: '有来源支持',
  unsupported: '未关联来源',
  insufficient_evidence: '证据不足',
};
export const categoryLabels: Record<string, string> = {
  product: '产品能力',
  pricing: '定价策略',
  review: '用户评价',
  market: '市场动态',
};
export const dateTime = (value?: string | null) =>
  value ? new Date(value).toLocaleString('zh-CN') : '—';
export function safeUrl(value?: string | null) {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : undefined;
  } catch {
    return undefined;
  }
}
export function duration(start?: string | null, end?: string | null) {
  if (!start || !end) return '—';
  const seconds = Math.max(0, (new Date(end).getTime() - new Date(start).getTime()) / 1000);
  return seconds < 60
    ? `${seconds.toFixed(1)} 秒`
    : `${Math.floor(seconds / 60)} 分 ${Math.floor(seconds % 60)} 秒`;
}

export function totalCounts(counts?: Record<string, number>) {
  return counts ? Object.values(counts).reduce((sum, value) => sum + value, 0) : undefined;
}
