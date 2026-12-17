import { useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import apiClient from '../../api';

type Bar = [string, number, number, number, number, number | null];
type Zone = { label: string; rank: number; low: number; high: number; stop?: number | null; progress?: string; deadline?: string };
export type TraceChartData = { symbol: string; asof: string; bars: Bar[]; zones: Zone[]; forward?: Bar[]; notice?: string };
const red = '#df5454';
const green = '#099879';
const prices = (value: number) => value.toFixed(2);
const compactVolume = (value: number | null) => value == null ? '—'
  : value >= 1e8 ? (value / 1e8).toFixed(2) + '亿' : (value / 1e4).toFixed(1) + '万';

function explainVolume(bars: Bar[]) {
  const recent = bars.slice(-20);
  if (recent.length < 20 || recent.some(row => row[5] == null)) return null;
  const previous = recent[18][5];
  const last = recent[19][5];
  const average = recent.reduce((sum, row) => sum + (row[5] ?? 0), 0) / recent.length;
  if (!previous || !last || !average) return null;
  const delta = (last / previous - 1) * 100;
  const high = Math.max(...recent.map(row => row[2]));
  const retreat = (1 - recent[19][4] / high) * 100;
  return <>报告日收盘较近20日最高价 <strong>{prices(high)}</strong> 低 {retreat.toFixed(1)}%。
    成交量较前一日{delta < 0 ? '减少' : '增加'} {Math.abs(delta).toFixed(1)}%，
    {delta < 0 && last > average ? '但仍' : ''}为近20日均量的 <strong>{(last / average).toFixed(2)} 倍</strong>。</>;
}

function followUpSummary(history: Bar[], forward: Bar[]) {
  const all = [...history, ...forward];
  if (!forward.length || all.length < 21) return null;
  const last = all[all.length - 1];
  const mean = (end: number, length: number) =>
    all.slice(end - length, end).reduce((sum, b) => sum + b[4], 0) / length;
  const above10 = last[4] >= mean(all.length, 10);
  let streak = 0;
  for (let end = all.length; end > history.length && end >= 20; end -= 1) {
    if (all[end - 1][4] < mean(end, 20)) break;
    streak += 1;
  }
  const previous = all.slice(-6, -1);
  const avg = previous.every(row => row[5] != null)
    ? previous.reduce((sum, row) => sum + (row[5] ?? 0), 0) / 5 : null;
  return <>最新收盘{above10 ? '站上' : '低于'}10日均线 {prices(mean(all.length, 10))}，
    {streak ? `报告后连续 ${streak} 个交易日收在20日均线及以上` : '仍低于20日均线'}。
    {avg && last[5] != null ? `成交量为此前5日均量的 ${(last[5] / avg).toFixed(2)} 倍。` : '成交量待核实。'}</>;
}

export function TraceChartView({ data }: { data: TraceChartData }) {
  const host = useRef<HTMLDivElement>(null);
  const [windowSize, setWindowSize] = useState(60);
  const [weekly, setWeekly] = useState(false);
  const [showLevels, setShowLevels] = useState(true);
  const [showAll, setShowAll] = useState(false);
  const zones = useMemo(() => showAll ? data.zones : data.zones.slice(0, 1), [showAll, data.zones]);
  const [cursor, setCursor] = useState<number | null>(null);
  const [review, setReview] = useState(true);
  const latest = data.forward?.at(-1);
  const reference = data.bars[data.bars.length - 1][4];
  const bars = useMemo(() => {
    const daily = review && data.forward ? [...data.bars, ...data.forward] : data.bars;
    if (!weekly) return daily;
    const weeks = new Map<number, Bar>();
    for (const bar of daily) {
      const stamp = Date.parse(bar[0]);
      const monday = stamp - (new Date(stamp).getUTCDay() + 6) % 7 * 86400000;
      const prev = weeks.get(monday);
      weeks.set(monday, prev ? [bar[0], prev[1], Math.max(prev[2], bar[2]), Math.min(prev[3], bar[3]),
        bar[4], prev[5] == null || bar[5] == null ? null : prev[5] + bar[5]] : bar);
    }
    return Array.from(weeks.values());
  }, [data, weekly, review]);
  const visible = useMemo(() => bars.slice(weekly ? -24 : -windowSize), [bars, weekly, windowSize]);
  const index = Math.min(cursor ?? visible.length - 1, visible.length - 1);
  const current = visible[index];
  const previous = bars[bars.length - visible.length + index - 1];
  const change = previous ? (current[4] / previous[4] - 1) * 100 : null;

  useEffect(() => {
    const node = host.current;
    if (!node) return;
    const chart = echarts.init(node, undefined, { renderer: 'svg' });
    const dates = visible.map(b => b[0]);
    const avg = (period: number) => visible.map((_, i) => {
      const end = bars.length - visible.length + i + 1;
      return end < period ? null : bars.slice(end - period, end).reduce((sum, b) => sum + b[4], 0) / period;
    });
    const tone = getComputedStyle(node).color;
    const axis = { type: 'category' as const, data: dates, axisTick: { show: false },
      axisLine: { show: false }, axisPointer: { label: { show: false } } };
    const stops = showLevels ? Array.from(new Set(zones.flatMap(z => z.stop ? [z.stop] : []))) : [];
    const levels = showLevels ? [...stops, ...zones.flatMap(z => [z.low, z.high])] : [];
    const option: echarts.EChartsOption = {
      animation: false,
      grid: [{ left: 5, right: 55, top: 10, bottom: 90 }, { left: 5, right: 55, bottom: 28, height: 48 }],
      tooltip: { trigger: 'axis', showContent: false, axisPointer: { type: 'line' } },
      axisPointer: { link: [{ xAxisIndex: 'all' }] },
      xAxis: [{ ...axis, axisLabel: { show: false } },
        { ...axis, gridIndex: 1, axisLabel: { color: tone, hideOverlap: true, formatter: (v: string) => v.slice(5) } }],
      yAxis: [{ scale: true, position: 'right', splitNumber: 4,
        min: bounds => Math.min(bounds.min, reference, ...levels) * 0.996,
        max: bounds => Math.max(bounds.max, reference, ...levels) * 1.004, axisLabel: { color: tone, formatter: prices },
        splitLine: { lineStyle: { color: tone, opacity: 0.14 } } },
        { gridIndex: 1, show: false }],
      series: [
        { type: 'candlestick', data: visible.map(b => [b[1], b[4], b[3], b[2]]), barMaxWidth: 16,
          itemStyle: { color: red, borderColor: red, color0: green, borderColor0: green },
          markArea: { silent: true, itemStyle: { color: 'rgba(14,165,161,.13)', borderWidth: 1, borderColor: 'rgba(14,165,161,.45)' },
            data: showLevels ? zones.map(z => [{ yAxis: z.low }, { yAxis: z.high }]) : [] },
          markLine: { silent: true, symbol: 'none', label: { show: false },
            lineStyle: { color: tone, type: 'dashed' }, data: [
              { yAxis: reference },
              ...stops.map(price => ({ yAxis: price, lineStyle: { color: red } })),
              ...(review && !weekly && latest && dates.includes(data.asof) ? [{
                xAxis: data.asof, label: { show: true, formatter: '报告基准日', position: 'insideEndTop' as const, color: tone },
              }] : []),
            ] } },
        { type: 'line', showSymbol: false, data: avg(5), lineStyle: { color: '#dc942e', width: 1.5 } },
        { type: 'line', showSymbol: false, data: avg(20), lineStyle: { color: '#8284dd', width: 1.5 } },
        { type: 'bar', xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 16, data: visible.map(b => ({
          value: b[5] ?? '-', itemStyle: { color: b[4] >= b[1] ? red : green, opacity: 0.65 },
        })) },
      ],
    };
    chart.setOption(option);
    chart.on('updateAxisPointer', event => {
      const value = (event as { axesInfo?: { value: number }[] }).axesInfo?.[0]?.value;
      if (typeof value === 'number' && visible[value]) setCursor(value);
    });
    chart.on('globalout', () => setCursor(null));
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(node);
    return () => { observer.disconnect(); chart.dispose(); };
  }, [visible, bars, data, showLevels, reference, review, latest, weekly, zones]);

  return (
    <section aria-label="报告日量价走势" className="my-5 border-y border-border py-4 text-sm">
      {latest && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <strong>报告后 {data.forward?.length} 个交易日</strong>
            <span className="ml-3 text-xs tabular-nums text-muted-text">截至 {latest[0]} · 较基准收盘 {((latest[4] / reference - 1) * 100).toFixed(2)}%</span>
          </div>
          <button className="rounded border border-border px-2.5 py-1 text-xs hover:bg-primary/10" type="button"
            onClick={() => { setReview(!review); setCursor(null); }}>
            {review ? '只看原始行情' : '展开后续走势'}
          </button>
        </div>
      )}
      {data.notice && <p className="mb-3 text-xs text-muted-text">{data.notice}</p>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <strong className="text-xl tabular-nums">{prices(current[4])}</strong>
          {change != null && <span style={{ color: change >= 0 ? red : green }}>{change >= 0 ? '+' : ''}{change.toFixed(2)}%</span>}
          <span className="text-xs text-muted-text">{current[0]}</span>
        </div>
        <div className="flex gap-1 text-xs">
          {[20, 60, 120, 0].filter(n => !n || n === 20 || bars.length >= n).map(n => (
            <button type="button" key={n} aria-pressed={n ? !weekly && n === windowSize : weekly}
              className="rounded px-2 py-1.5 text-muted-text hover:text-foreground aria-pressed:bg-primary/10 aria-pressed:text-primary"
              onClick={() => { setWeekly(!n); setWindowSize(n || 60); setCursor(null); }}>
              {n ? Math.min(n, bars.length) + '日' : '周线'}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-muted-text">
        <span>开 {prices(current[1])}</span><span>高 {prices(current[2])}</span><span>低 {prices(current[3])}</span>
        <span>成交量 {compactVolume(current[5])}</span>
        <span className="before:mr-1 before:text-[#dc942e] before:content-['━']">5{weekly ? '周' : '日'}均线</span>
        <span className="before:mr-1 before:text-[#8284dd] before:content-['━']">20{weekly ? '周' : '日'}均线</span>
      </div>
      <div ref={host} className="h-[285px] w-full text-muted-text sm:h-[336px]" role="img"
        aria-label={data.symbol + ' 截至' + visible[visible.length - 1][0] + '的价格及成交量'} />
      {data.zones.length > 0 && <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={showLevels}
          onChange={e => setShowLevels(e.target.checked)} className="accent-teal-600" />标注区间</label>
        {data.zones.length > 1 && <button className="py-1 text-primary-text hover:underline" type="button"
          aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
          {showAll ? '收起其他方案' : `查看其他 ${data.zones.length - 1} 个方案`}</button>}
        {zones.map(z => <div key={z.rank} className="w-full py-1 tabular-nums">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 leading-5">
            <strong>{z.label} · {prices(z.low)} – {prices(z.high)}</strong>
            {z.stop && <span>失效参考 {prices(z.stop)}</span>}
            {z.deadline && <span className="text-muted-text">确认截止 {z.deadline}</span>}
          </div>
          {review && z.progress && <div className="mt-1 font-medium text-primary-text">{z.progress}</div>}
        </div>)}
      </div>}
      <div className="mt-2 text-xs text-muted-text">基准日 {data.asof} · {weekly ? '按周汇总，首尾周可能不完整' : '虚线为报告日收盘价'} · 仅核对价格与成交量，资金、消息及账户限制需另行复核</div>
      <div className="mt-3 border-l-2 border-primary/60 pl-3 text-[13px] leading-6 empty:hidden">{review && latest ? followUpSummary(data.bars, data.forward ?? []) : explainVolume(data.bars)}</div>
    </section>
  );
}

export default function TracePriceChart({ runId }: { runId: string }) {
  const [payload, setPayload] = useState<TraceChartData | null | undefined>();
  useEffect(() => {
    const controller = new AbortController();
    apiClient.get<TraceChartData | null>('/api/v1/agent/trace/runs/' + encodeURIComponent(runId) + '/chart',
      { signal: controller.signal }).then(({ data }) => {
        if (!controller.signal.aborted) setPayload(data?.bars?.length ? data : null);
      }).catch(() => { if (!controller.signal.aborted) setPayload(null); });
    return () => controller.abort();
  }, [runId]);
  if (!payload) return <p className="my-3 text-xs text-muted-text">{payload === undefined ? '正在读取报告日行情…' : '缺少与报告日匹配的行情，暂不绘制走势。'}</p>;
  return <TraceChartView data={payload} />;
}
