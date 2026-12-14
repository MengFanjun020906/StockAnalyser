const labels: Record<string, string> = {
  wait: '等待', monitor: '观察', watch: '观察', open: '开仓', buy: '买入',
  add: '加仓', hold: '持有', reduce: '减仓', close: '清仓', sell: '卖出',
  reject: '回避', avoid: '回避', insufficient: '证据不足',
  insufficient_data: '证据不足', manual_review: '人工复核',
};

export const traceActionLabel = (value: unknown): string => {
  const raw = String(value || '-').trim();
  return labels[raw.toLowerCase()] ?? raw;
};
