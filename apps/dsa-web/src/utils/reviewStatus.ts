export function reviewStatus(data: {
  exists?: boolean;
  updatedAt?: string | null;
  autoSession?: string | null;
  autoStatus?: string | null;
} | null) {
  const state = data?.autoStatus;
  const updated = data?.updatedAt && new Date(data.updatedAt);
  const timestamp = updated && Number.isFinite(updated.getTime())
    ? updated.toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
    : '';
  const label = timestamp ? `更新于 ${timestamp}` : data?.exists ? '已生成' : '文件未生成';
  if (state === 'minute_pending') return `${label} · 部分分钟线待补`;
  if (state === 'failed' || state === 'pending') return `${label} · 后台将重试`;
  if (state === 'ok' && data?.autoSession) return `${label} · 已复盘至 ${data.autoSession}`;
  return label;
}
