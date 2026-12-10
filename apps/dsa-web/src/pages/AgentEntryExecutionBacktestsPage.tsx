import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { Activity, BarChart3, CalendarDays, ChevronLeft, ChevronRight, CloudDownload, Database, Filter, GitCompareArrows, Percent, RefreshCw, Search } from 'lucide-react';
import { agentEntryExecutionBacktestsApi, type EntryExecutionBacktestBuildResult, type EntryExecutionBacktestResponse, type EntryExecutionBacktestRow, type EntryExecutionDailyBar, type EntryExecutionMinuteSyncJob, type EntryExecutionMinuteSyncResponse, type EntryExecutionStrategyMetrics, type EntryExecutionStrategyResult, type EntryExecutionTradePlan } from '../api/agentEntryExecutionBacktests';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError } from '../api/error';
import {
  ApiErrorAlert,
  AppPage,
  Badge,
  Button,
  Card,
  Drawer,
  EmptyState,
  Field,
  InlineAlert,
  Input,
  KeyValueList,
  PageHeader,
  SectionCard,
  Select,
  StatCard,
} from '../components/common';
import { cn } from '../utils/cn';

const strategyOptions = [
  '',
  'strict_ai_entry',
  'next_open_baseline',
  'atr_elastic_entry',
  'breakout_fallback_entry',
  'strict_entry_hold',
];
const comparisonStrategies = strategyOptions.filter((item) => item);

const strategyLabels: Record<string, string> = {
  strict_ai_entry: '严格入场',
  next_open_baseline: '次日开盘',
  atr_elastic_entry: 'ATR 弹性',
  breakout_fallback_entry: '突破跟随',
  strict_entry_hold: '买入持有（无止损止盈）',
};

const klineLegendItems = [
  { label: '当前策略入场', className: 'bg-primary', text: '入' },
  { label: '当前策略出场', className: 'bg-warning', text: '出' },
  { label: 'AI 入场区', className: 'bg-primary/25' },
  { label: '止盈 / 止损线', className: 'bg-danger/70' },
];

const PAGE_SIZE = 20;

const statusLabels: Record<string, string> = {
  filled: '已成交',
  not_filled: '未成交',
  strategy_skipped: '跳过',
  insufficient_start_price: '缺起始价',
  insufficient_forward_bars: '缺未来行情',
  invalid_trade_plan: '异常价位',
  unknown: '未知',
};

const reasonLabels: Record<string, string> = {
  signal_expired: '信号过期未触发',
  missing_signal_validity: '缺少信号有效期',
  entry_timeout: '入场窗口未触发',
  missing_entry_zone: '缺少入场区间',
  breakout_not_hit: '突破未触发',
  stop_loss: '止损',
  take_profit: '止盈',
  timeout_exit: '持有到期',
  ambiguous_stop_first: '同柱止损优先',
  entry_gap_below_stop_loss: '跳空跌破止损',
  entry_gap_above_take_profit: '跳空高于止盈',
};

function fmtPct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  const sign = Number(value) > 0 ? '+' : '';
  return `${sign}${Number(value).toFixed(2)}%`;
}

function fmtPrice(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return Number(value).toFixed(2);
}

function fmtCount(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '0';
  return String(Number(value));
}

function statusVariant(status?: string): React.ComponentProps<typeof Badge>['variant'] {
  if (status === 'filled') return 'success';
  if (status === 'not_filled') return 'warning';
  if (status === 'strategy_skipped') return 'default';
  if (status === 'invalid_trade_plan' || status?.startsWith('insufficient')) return 'danger';
  return 'default';
}

function pnlClass(value?: number | null): string {
  return Number(value) > 0 ? 'text-danger' : Number(value) < 0 ? 'text-success' : 'text-foreground';
}

function strategyResult(row: EntryExecutionBacktestRow, strategy: string): EntryExecutionStrategyResult {
  return row.strategies?.[strategy] || {};
}

function dayKey(value?: string | null): string | null {
  return value ? value.slice(0, 10) : null;
}

function compactDateTime(value?: string | null): string {
  if (!value) return '--';
  const [datePart, timePart] = value.split(' ');
  if (!timePart) return value;
  return `${datePart.slice(5)} ${timePart.slice(0, 5)}`;
}

function priceDataVariant(granularity?: string): React.ComponentProps<typeof Badge>['variant'] {
  if (granularity === 'minute') return 'success';
  if (granularity === 'daily') return 'warning';
  if (granularity === 'none') return 'danger';
  return 'default';
}

function priceDataLabel(granularity?: string): string {
  if (granularity === 'minute') return '分钟线';
  if (granularity === 'daily') return '日线兜底';
  if (granularity === 'none') return '无行情';
  return granularity || '未知';
}

function signalValidityLabel(plan?: EntryExecutionTradePlan): string {
  const days = plan?.signalValidDays ?? plan?.entryExpiryDays;
  if (days == null || !Number.isFinite(Number(days))) return '--';
  return `${Number(days)} 个交易日`;
}

function reasonLabel(value?: string | null): string {
  if (!value) return '--';
  return reasonLabels[value] || value;
}

const StrategyBars: React.FC<{ summary: EntryExecutionBacktestResponse['summary'] }> = ({ summary }) => {
  const avg = summary.avgPnlPct || {};
  const counts = summary.strategyCounts || {};
  // Normalize the bars against the largest absolute average so the four strategies
  // stay comparable instead of every bar saturating at full width.
  const maxAbs = Math.max(
    ...comparisonStrategies.map((strategy) => Math.abs(Number(avg[strategy]) || 0)),
    0.01,
  );
  return (
    <SectionCard title="各策略平均收益" description="按当前日期与筛选结果汇总">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        {comparisonStrategies.map((strategy) => {
          const value = avg[strategy];
          const hasValue = value != null && Number.isFinite(Number(value));
          const positive = Number(value) > 0;
          return (
            <div key={strategy} className="rounded-lg border border-border bg-background p-3">
              <div className="mb-1.5 flex items-center justify-between gap-3">
                <span className="text-[12px] font-medium text-secondary-text">{strategyLabels[strategy] || strategy}</span>
                <span className="text-[11px] tabular-nums text-muted-text">{counts[strategy] ?? 0} 样本</span>
              </div>
              <div className={cn('text-xl font-semibold tabular-nums tracking-tight', positive ? 'text-danger' : Number(value) < 0 ? 'text-success' : 'text-foreground')}>
                {fmtPct(value)}
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
                <div
                  className={cn('h-full rounded-full', hasValue ? (positive ? 'bg-danger/70' : 'bg-success/70') : 'bg-border')}
                  style={{ width: `${hasValue ? Math.max(4, (Math.abs(Number(value)) / maxAbs) * 100) : 100}%` }}
                />
              </div>
              <div className="mt-1.5 text-[11px] text-muted-text">{hasValue ? '已成交策略样本均值' : '暂无成交样本'}</div>
            </div>
          );
        })}
      </div>
    </SectionCard>
  );
};

const SystemMetricsOverview: React.FC<{
  summary: EntryExecutionBacktestResponse['summary'];
  selectedStrategy: string;
  title: string;
  description: string;
}> = ({ summary, selectedStrategy, title, description }) => {
  const metrics = summary.strategyMetrics || {};
  const headline = summary.headlineMetrics || {};
  const bestStrategy = headline.bestStrategy || selectedStrategy || 'strict_ai_entry';
  const bestMetrics = metrics[bestStrategy] || {};
  const selectedMetrics = metrics[selectedStrategy] || {};

  return (
    <SectionCard
      title={title}
      description={description}
      actions={(
        <span className="flex items-center gap-2 text-[12px] text-secondary-text">
          最佳策略
          <Badge variant="info">{strategyLabels[bestStrategy] || bestStrategy}</Badge>
        </span>
      )}
    >
      <div className="grid gap-3 md:grid-cols-4">
        <StatCard
          label="最佳策略平均单笔 PnL"
          value={fmtPct(headline.bestAvgPnlPct)}
          hint={`${strategyLabels[bestStrategy] || bestStrategy} · ${fmtCount(bestMetrics.filled)} 笔成交`}
          icon={<BarChart3 className="h-4 w-4" />}
          tone="primary"
        />
        <StatCard
          label="最佳策略胜率"
          value={fmtPct(headline.bestWinRatePct)}
          hint={`成交率 ${fmtPct(headline.bestFillRatePct)}`}
          icon={<Percent className="h-4 w-4" />}
        />
        <StatCard
          label="当前策略平均单笔 PnL"
          value={fmtPct(selectedMetrics.avgPnlPct)}
          hint={strategyLabels[selectedStrategy] || selectedStrategy}
          icon={<GitCompareArrows className="h-4 w-4" />}
        />
        <StatCard
          label="当前策略胜率"
          value={fmtPct(selectedMetrics.winRatePct)}
          hint={`${fmtCount(selectedMetrics.winCount)} 胜 / ${fmtCount(selectedMetrics.filled)} 成交`}
          icon={<Activity className="h-4 w-4" />}
        />
      </div>

      <div className="mt-4 overflow-x-auto rounded-lg border border-border">
        <table className="ds-table min-w-[980px]">
          <thead>
            <tr>
              <th>策略</th>
              <th className="ds-table-num">成交/样本</th>
              <th className="ds-table-num">成交率</th>
              <th className="ds-table-num">胜率</th>
              <th className="ds-table-num">满仓连乘 PnL</th>
              <th className="ds-table-num">平均 PnL</th>
              <th className="ds-table-num">中位 PnL</th>
              <th className="ds-table-num">最好/最差</th>
              <th className="ds-table-num">盈亏比</th>
            </tr>
          </thead>
          <tbody>
            {comparisonStrategies.map((strategy) => {
              const item = metrics[strategy] || {} as EntryExecutionStrategyMetrics;
              return (
                <tr key={strategy} className={strategy === bestStrategy ? 'bg-primary-soft/60' : ''}>
                  <td className="font-medium text-foreground">{strategyLabels[strategy] || strategy}</td>
                  <td className="ds-table-num tabular-nums">{fmtCount(item.filled)} / {fmtCount(item.total)}</td>
                  <td className="ds-table-num tabular-nums">{fmtPct(item.fillRatePct)}</td>
                  <td className="ds-table-num tabular-nums">{fmtPct(item.winRatePct)}</td>
                  <td className={cn('ds-table-num font-semibold tabular-nums', pnlClass(item.compoundedPnlPct))}>{fmtPct(item.compoundedPnlPct)}</td>
                  <td className={cn('ds-table-num tabular-nums', pnlClass(item.avgPnlPct))}>{fmtPct(item.avgPnlPct)}</td>
                  <td className={cn('ds-table-num tabular-nums', pnlClass(item.medianPnlPct))}>{fmtPct(item.medianPnlPct)}</td>
                  <td className="ds-table-num tabular-nums">{fmtPct(item.bestPnlPct)} / {fmtPct(item.worstPnlPct)}</td>
                  <td className="ds-table-num tabular-nums">{item.payoffRatio != null ? Number(item.payoffRatio).toFixed(2) : '--'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-[11px] leading-relaxed text-muted-text">
        满仓连乘 PnL：每笔按 100% 资金逐笔复利，未处理并发持仓，不等同组合收益。
        {(summary.duplicateSignalRows ?? 0) > 0
          ? ` 已合并同标的同日重复信号 ${fmtCount(summary.duplicateSignalRows)} 条。`
          : ''}
      </p>
    </SectionCard>
  );
};

const DatePager: React.FC<{
  decisionDate: string;
  availableDates: string[];
  page: number;
  totalPages: number;
  total: number;
  onDateChange: (value: string) => void;
  onPageChange: (value: number) => void;
}> = ({ decisionDate, availableDates, page, totalPages, total, onDateChange, onPageChange }) => {
  const dateIndex = decisionDate ? availableDates.indexOf(decisionDate) : -1;
  const canGoOlder = dateIndex >= 0 && dateIndex < availableDates.length - 1;
  const canGoNewer = dateIndex > 0;
  const safeTotalPages = Math.max(1, totalPages || 1);
  return (
    <Card padding="sm">
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div className="flex items-center gap-2 text-[12px] text-secondary-text">
          <CalendarDays className="h-4 w-4 text-muted-text" />
          <span>
            当前日期 <span className="font-medium text-foreground">{decisionDate || '全部日期'}</span>
            {' · '}共 <span className="font-medium text-foreground">{total}</span> 条
            {' · '}第 <span className="font-medium text-foreground">{page}/{safeTotalPages}</span> 页
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="secondary" size="sm" onClick={() => onDateChange(availableDates[dateIndex + 1])} disabled={!canGoOlder}>
            <ChevronLeft className="h-4 w-4" />
            前一日期
          </Button>
          <Button variant="secondary" size="sm" onClick={() => onDateChange(availableDates[dateIndex - 1])} disabled={!canGoNewer}>
            后一日期
            <ChevronRight className="h-4 w-4" />
          </Button>
          <span className="mx-1 h-5 w-px bg-border" />
          <Button variant="secondary" size="sm" onClick={() => onPageChange(Math.max(1, page - 1))} disabled={page <= 1}>
            <ChevronLeft className="h-4 w-4" />
            上一页
          </Button>
          <Button variant="secondary" size="sm" onClick={() => onPageChange(Math.min(safeTotalPages, page + 1))} disabled={page >= safeTotalPages}>
            下一页
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </Card>
  );
};

const EntryExecutionKlineChart: React.FC<{
  bars?: EntryExecutionDailyBar[];
  plan?: EntryExecutionTradePlan;
  result: EntryExecutionStrategyResult;
  strategyName: string;
  /** Chart body height, e.g. "h-[170px]" in a table cell or "h-[300px]" in a drawer. */
  heightClass?: string;
  /** Render at the container width instead of a fixed 360px column. */
  fullWidth?: boolean;
}> = ({ bars = [], plan = {}, result, strategyName, heightClass = 'h-[170px]', fullWidth = false }) => {
  const ref = useRef<HTMLDivElement | null>(null);
  const usableBars = useMemo(() => bars
    .filter((bar) => bar.date && Number.isFinite(Number(bar.high)) && Number.isFinite(Number(bar.low)) && Number.isFinite(Number(bar.close)))
    .slice(0, 40), [bars]);

  useEffect(() => {
    if (!ref.current || !usableBars.length) return undefined;
    const chart = echarts.init(ref.current);
    const dates = usableBars.map((bar) => bar.date || '');
    const values = usableBars.map((bar) => [
      Number(bar.open ?? bar.close),
      Number(bar.close),
      Number(bar.low),
      Number(bar.high),
    ]);
    const hasEntryRange = plan.entryZoneLow != null && plan.entryZoneHigh != null
      && Math.abs(Number(plan.entryZoneHigh) - Number(plan.entryZoneLow)) > 0.0001;
    const entryLineColor = '#C4703F';
    const markLines = [
      plan.entryZoneHigh != null ? {
        yAxis: Number(plan.entryZoneHigh),
        name: hasEntryRange ? 'AI 入场上沿' : 'AI 入场',
        lineStyle: { color: entryLineColor, type: hasEntryRange ? 'dotted' : 'solid', width: hasEntryRange ? 1.4 : 2.2 },
        label: { color: entryLineColor, formatter: `${hasEntryRange ? '入场上沿' : '入场'} ${fmtPrice(plan.entryZoneHigh)}` },
      } : null,
      hasEntryRange && plan.entryZoneLow != null ? {
        yAxis: Number(plan.entryZoneLow),
        name: 'AI 入场下沿',
        lineStyle: { color: entryLineColor, type: 'dotted', width: 1.4 },
        label: { color: entryLineColor, formatter: `入场下沿 ${fmtPrice(plan.entryZoneLow)}` },
      } : null,
      plan.takeProfitPrice != null ? {
        yAxis: Number(plan.takeProfitPrice),
        name: '止盈',
        lineStyle: { color: '#B84A36', type: 'dashed', width: 1.2 },
        label: { color: '#B84A36', formatter: `TP ${fmtPrice(plan.takeProfitPrice)}` },
      } : null,
      plan.stopLossPrice != null ? {
        yAxis: Number(plan.stopLossPrice),
        name: '止损',
        lineStyle: { color: '#2E7A5B', type: 'dashed', width: 1.2 },
        label: { color: '#2E7A5B', formatter: `SL ${fmtPrice(plan.stopLossPrice)}` },
      } : null,
    ].filter(Boolean);
    const entryArea = hasEntryRange
      ? [[
        {
          yAxis: Number(plan.entryZoneHigh),
          itemStyle: { color: 'rgba(196, 112, 63, 0.12)' },
          label: { color: '#C4703F', formatter: 'AI 入场区' },
        },
        { yAxis: Number(plan.entryZoneLow) },
      ]]
      : [];
    const marker = (item: EntryExecutionStrategyResult | undefined, kind: 'entry' | 'exit') => {
      const date = dayKey(kind === 'entry' ? item?.entryDate : item?.exitDate);
      const price = kind === 'entry' ? item?.entryPrice : item?.exitPrice;
      return date && price != null ? [[date, Number(price)]] : [];
    };

    chart.setOption({
      backgroundColor: 'transparent',
      animation: false,
      grid: { left: 44, right: 54, top: 18, bottom: 52 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        borderWidth: 1,
        formatter: (params: unknown) => {
          const rows = Array.isArray(params) ? params as Array<{ seriesType?: string; data?: unknown; dataIndex?: number; seriesName?: string; value?: unknown }> : [params as { seriesType?: string; data?: unknown; dataIndex?: number; seriesName?: string; value?: unknown }];
          const candle = rows.find((row) => row.seriesType === 'candlestick');
          const index = Number(candle?.dataIndex ?? 0);
          const bar = usableBars[index];
          if (!bar) return '';
          const markerRows = rows
            .filter((row) => row.seriesType === 'scatter')
            .map((row) => `${row.seriesName}: ${fmtPrice(Array.isArray(row.value) ? Number(row.value[1]) : null)}`)
            .join('<br/>');
          return `${bar.date}<br/>开 ${fmtPrice(bar.open)} / 收 ${fmtPrice(bar.close)}<br/>高 ${fmtPrice(bar.high)} / 低 ${fmtPrice(bar.low)}${markerRows ? `<br/>${markerRows}` : ''}`;
        },
      },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: '#8A857A' } },
        axisLabel: { color: '#8A857A', fontSize: 10, hideOverlap: true, margin: 8 },
      },
      yAxis: {
        scale: true,
        splitLine: { lineStyle: { color: 'rgba(138,133,122,0.18)' } },
        axisLabel: { color: '#8A857A', fontSize: 10 },
      },
      dataZoom: [{ type: 'inside' }, { type: 'slider', height: 14, bottom: 4 }],
      series: [
        {
          name: '日K',
          type: 'candlestick',
          data: values,
          itemStyle: { color: '#B84A36', color0: '#2E7A5B', borderColor: '#B84A36', borderColor0: '#2E7A5B' },
          markArea: { silent: true, data: entryArea },
          markLine: { symbol: 'none', data: markLines, silent: true },
        },
        {
          name: `${strategyLabels[strategyName] || strategyName}入场`,
          type: 'scatter',
          data: marker(result, 'entry'),
          symbol: 'pin',
          symbolSize: 24,
          itemStyle: { color: '#C4703F' },
          label: { show: true, formatter: '入', color: '#3B362E', fontSize: 10, fontWeight: 700 },
          z: 6,
        },
        {
          name: `${strategyLabels[strategyName] || strategyName}出场`,
          type: 'scatter',
          data: marker(result, 'exit'),
          symbol: 'diamond',
          symbolSize: 18,
          itemStyle: { color: '#A07422' },
          label: { show: true, formatter: '出', color: '#3B362E', fontSize: 10, fontWeight: 700 },
          z: 6,
        },
      ],
    });
    const resize = () => chart.resize();
    window.addEventListener('resize', resize);
    return () => {
      window.removeEventListener('resize', resize);
      chart.dispose();
    };
  }, [plan, result, strategyName, usableBars]);

  if (!usableBars.length) return <span className="text-xs text-secondary-text">--</span>;
  return (
    <div className={fullWidth ? 'w-full min-w-0' : 'w-[360px]'}>
      <div ref={ref} className={cn('w-full', heightClass)} data-testid="entry-execution-kline" />
      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] leading-4 text-secondary-text">
        {klineLegendItems.map((item) => (
          <span key={item.label} className="inline-flex items-center gap-1">
            <span className={cn('inline-flex h-3 w-3 items-center justify-center text-[8px] font-bold leading-none text-primary-foreground', item.text ? 'rounded-sm' : '', item.className)}>
              {item.text || ''}
            </span>
            {item.label}
          </span>
        ))}
      </div>
    </div>
  );
};

const EntryBacktestTable: React.FC<{
  rows: EntryExecutionBacktestRow[];
  strategy: string;
  onOpen: (row: EntryExecutionBacktestRow) => void;
}> = ({ rows, strategy, onOpen }) => {
  const selectedStrategy = strategy || 'strict_ai_entry';
  return (
    <Card padding="none" className="overflow-hidden">
      <div className="overflow-x-auto">
        <table className="ds-table min-w-[1180px]">
          <thead>
            <tr>
              <th className="w-[96px]">日期</th>
              <th className="w-[120px]">标的</th>
              <th className="w-[170px]">入场区间</th>
              <th className="w-[150px]">信号有效期</th>
              <th className="w-[96px]">数据</th>
              <th className="w-[110px]">策略状态</th>
              <th className="w-[96px] ds-table-num">收益</th>
              <th className="w-[190px]">退出</th>
              <th className="w-[120px] text-right">明细</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const plan = row.tradePlan || {};
              const result = strategyResult(row, selectedStrategy);
              const status = result.status || 'unknown';
              const priceData = row.priceData || {};
              const strategyEntryLabel = result.entryPrice != null
                ? `${strategyLabels[selectedStrategy] || selectedStrategy} ${fmtPrice(result.entryPrice)}`
                : `${strategyLabels[selectedStrategy] || selectedStrategy} --`;
              return (
                <tr
                  key={`${row.traceId}-${row.tsCode}-${row.rank}`}
                  className="cursor-pointer"
                  onClick={() => onOpen(row)}
                >
                  <td className="whitespace-nowrap">{row.decisionDate || '--'}</td>
                  <td>
                    <div className="font-medium text-foreground">{row.tsCode || '--'}</div>
                    <div className="text-[11px] text-muted-text">{row.name || `rank ${row.rank ?? '-'}`}</div>
                  </td>
                  <td>
                    <div className="text-foreground">{fmtPrice(plan.entryZoneLow)} - {fmtPrice(plan.entryZoneHigh)}</div>
                    <div className="text-[11px] text-primary-text">{strategyEntryLabel}</div>
                    <div className="text-[11px] text-muted-text">SL {fmtPrice(plan.stopLossPrice)} / TP {fmtPrice(plan.takeProfitPrice)}</div>
                  </td>
                  <td>
                    <div className="font-medium text-foreground">{signalValidityLabel(plan)}</div>
                    <div className="text-[11px] text-muted-text">截至 {plan.signalValidUntil || '--'}</div>
                    <div className="text-[11px] text-muted-text">超期未触发则不成交</div>
                  </td>
                  <td className="whitespace-nowrap">
                    <Badge variant={priceDataVariant(priceData.granularity)}>{priceDataLabel(priceData.granularity)}</Badge>
                    <div className="mt-1 text-[11px] text-muted-text">
                      {priceData.barCount != null ? `${priceData.barCount} 根` : '--'}
                      {priceData.frequency ? ` / ${priceData.frequency}m` : ''}
                    </div>
                  </td>
                  <td className="whitespace-nowrap">
                    <Badge variant={statusVariant(status)}>{statusLabels[status] || status}</Badge>
                    {result.ambiguousBar ? <div className="mt-1 text-[11px] text-warning">同日止盈止损，按止损优先</div> : null}
                    {result.tradeRule === 'cn_t_plus_1' ? <div className="mt-1 text-[11px] text-muted-text">A 股 T+1，买入日不判卖出</div> : null}
                  </td>
                  <td className="ds-table-num whitespace-nowrap">
                    <span className={cn('font-semibold tabular-nums', Number(result.pnlPct) > 0 ? 'text-danger' : Number(result.pnlPct) < 0 ? 'text-success' : 'text-secondary-text')}>
                      {fmtPct(result.pnlPct)}
                    </span>
                    <div className="text-[11px] font-normal text-muted-text">{result.holdingDays != null ? `${result.holdingDays} 日` : '--'}</div>
                  </td>
                  <td className="w-[190px]">
                    <div className="text-foreground">{reasonLabel(result.exitReason || result.entryReason)}</div>
                    <div className="mt-1 grid grid-cols-[34px_1fr] gap-x-1 gap-y-0.5 text-[11px] text-muted-text">
                      <span>入</span>
                      <span className="truncate tabular-nums" aria-label={result.entryDate || undefined}>
                        {compactDateTime(result.entryDate)}
                      </span>
                      <span>出</span>
                      <span className="truncate tabular-nums" aria-label={result.exitDate || undefined}>
                        {compactDateTime(result.exitDate)}
                      </span>
                    </div>
                    <div className="mt-1 text-[11px] tabular-nums text-muted-text">价 {fmtPrice(result.exitPrice)}</div>
                  </td>
                  <td className="w-[120px] text-right">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-1 text-[11px] text-secondary-text transition-colors hover:border-primary/35 hover:bg-primary-soft hover:text-primary-text focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
                      aria-label={`查看 ${row.tsCode || '该标的'} 的日K与策略明细`}
                      onClick={(event) => {
                        event.stopPropagation();
                        onOpen(row);
                      }}
                    >
                      日K
                      <ChevronRight className="h-3 w-3" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
};

const EntryDetailDrawer: React.FC<{
  row: EntryExecutionBacktestRow | null;
  strategy: string;
  onClose: () => void;
}> = ({ row, strategy, onClose }) => {
  const selectedStrategy = strategy || 'strict_ai_entry';
  const plan = row?.tradePlan || {};
  const priceData = row?.priceData || {};
  const selectedResult = row ? strategyResult(row, selectedStrategy) : {};
  const heading = 'mb-2 text-[13px] font-semibold text-foreground';

  return (
    <Drawer
      isOpen={Boolean(row)}
      onClose={onClose}
      title={row ? [row.tsCode, row.name].filter(Boolean).join(' ') || '样本明细' : '样本明细'}
      width="max-w-3xl"
    >
      {row ? (
        <div className="flex flex-col gap-5">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="history">{row.decisionDate || '--'}</Badge>
            <Badge variant={priceDataVariant(priceData.granularity)}>{priceDataLabel(priceData.granularity)}</Badge>
            <Badge variant={statusVariant(selectedResult.status)}>
              {statusLabels[selectedResult.status || ''] || selectedResult.status || '未知'}
            </Badge>
            <span className="ml-auto max-w-[55%] truncate font-mono text-[11px] text-muted-text">
              {row.traceId || row.traceDir || '--'}
            </span>
          </div>

          <div>
            <h3 className={heading}>入场计划</h3>
            <KeyValueList
              items={[
                { label: '入场区间', value: `${fmtPrice(plan.entryZoneLow)} - ${fmtPrice(plan.entryZoneHigh)}` },
                { label: '止损价', value: fmtPrice(plan.stopLossPrice), tone: 'danger' },
                { label: '止盈价', value: fmtPrice(plan.takeProfitPrice), tone: 'success' },
                { label: '信号有效期', value: signalValidityLabel(plan) },
                { label: '失效日期', value: plan.signalValidUntil || '--' },
                { label: '行情数据', value: `${priceData.barCount != null ? `${priceData.barCount} 根` : '--'}${priceData.frequency ? ` / ${priceData.frequency}m` : ''}` },
              ]}
            />
          </div>

          <div>
            <h3 className={heading}>日K与出入场</h3>
            <div className="rounded-lg border border-border bg-background p-3">
              <EntryExecutionKlineChart
                bars={priceData.dailyBars}
                plan={plan}
                result={selectedResult}
                strategyName={selectedStrategy}
                fullWidth
                heightClass="h-[300px]"
              />
            </div>
            <p className="mt-1.5 text-[11px] text-muted-text">
              图中标记为「{strategyLabels[selectedStrategy] || selectedStrategy}」的入出场点，虚线为 AI 入场区与止盈/止损。
            </p>
          </div>

          <div>
            <h3 className={heading}>各策略结果</h3>
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="ds-table min-w-[520px]">
                <thead>
                  <tr>
                    <th>策略</th>
                    <th>状态</th>
                    <th className="ds-table-num">收益</th>
                    <th className="ds-table-num">持有</th>
                    <th>退出原因</th>
                  </tr>
                </thead>
                <tbody>
                  {comparisonStrategies.map((item) => {
                    const itemResult = strategyResult(row, item);
                    const isActive = item === selectedStrategy;
                    return (
                      <tr key={item} className={isActive ? 'bg-primary-soft/60' : ''}>
                        <td className={cn('font-medium', isActive ? 'text-primary-text' : 'text-foreground')}>
                          {strategyLabels[item] || item}
                        </td>
                        <td>
                          <Badge variant={statusVariant(itemResult.status)}>
                            {statusLabels[itemResult.status || ''] || itemResult.status || '未知'}
                          </Badge>
                        </td>
                        <td className={cn('ds-table-num tabular-nums', Number(itemResult.pnlPct) > 0 ? 'text-danger' : Number(itemResult.pnlPct) < 0 ? 'text-success' : 'text-secondary-text')}>
                          {fmtPct(itemResult.pnlPct)}
                        </td>
                        <td className="ds-table-num tabular-nums">
                          {itemResult.holdingDays != null ? `${itemResult.holdingDays} 日` : '--'}
                        </td>
                        <td>{reasonLabel(itemResult.exitReason || itemResult.entryReason)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}
    </Drawer>
  );
};

const AgentEntryExecutionBacktestsPage: React.FC = () => {
  const [data, setData] = useState<EntryExecutionBacktestResponse | null>(null);
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncJob, setSyncJob] = useState<EntryExecutionMinuteSyncJob | null>(null);
  const [buildResult, setBuildResult] = useState<EntryExecutionBacktestBuildResult | null>(null);
  const [syncResult, setSyncResult] = useState<EntryExecutionMinuteSyncResponse | null>(null);
  const [strategy, setStrategy] = useState('');
  const [symbol, setSymbol] = useState('');
  const [decisionDate, setDecisionDate] = useState('');
  const [startDate, setStartDate] = useState('2026-11-01');
  const [hasAutoSelectedDate, setHasAutoSelectedDate] = useState(false);
  const [page, setPage] = useState(1);
  const [activeRow, setActiveRow] = useState<EntryExecutionBacktestRow | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await agentEntryExecutionBacktestsApi.list({
        strategy: strategy || undefined,
        symbol: symbol.trim() || undefined,
        decisionDate: decisionDate || undefined,
        startDate: startDate || undefined,
        page,
        pageSize: PAGE_SIZE,
        limit: 300,
      });
      setData(result);
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setLoading(false);
    }
  }, [decisionDate, page, startDate, strategy, symbol]);

  const rebuildData = useCallback(async () => {
    setRebuilding(true);
    setError(null);
    try {
      const result = await agentEntryExecutionBacktestsApi.rebuild({ limit: 300, startDate: startDate || undefined });
      setBuildResult(result);
      await loadData();
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setRebuilding(false);
    }
  }, [loadData, startDate]);

  const syncMinuteBars = useCallback(async () => {
    setSyncing(true);
    setError(null);
    setSyncJob(null);
    try {
      let job = await agentEntryExecutionBacktestsApi.createMinuteSyncJob({
        symbol: symbol.trim() || undefined,
        frequency: '5',
        adjustflag: '3',
        rebuild: true,
      });
      setSyncJob(job);
      const maxPolls = 1800;
      for (let index = 0; index < maxPolls && (job.status === 'queued' || job.status === 'running'); index += 1) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        job = await agentEntryExecutionBacktestsApi.getMinuteSyncJob(job.jobId);
        setSyncJob(job);
      }
      if (job.status === 'queued' || job.status === 'running') {
        throw new Error(`分钟线同步仍在后台运行，任务 ${job.jobId}，请稍后刷新查看结果`);
      }
      if (job.status === 'failed' || job.status === 'interrupted') {
        throw new Error(job.errorMessage || '分钟线同步失败');
      }
      const result = job.result;
      if (!result) throw new Error('分钟线同步任务未返回结果');
      setSyncResult(result);
      setBuildResult(result.rebuild ?? null);
      await loadData();
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setSyncing(false);
    }
  }, [loadData, symbol]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const summary = data?.summary || {};
  const historySummary = data?.historySummary || {};
  const rows = useMemo(() => data?.items ?? [], [data]);
  const availableDates = useMemo(() => data?.availableDates ?? [], [data]);
  const selectedStrategy = strategy || 'strict_ai_entry';
  const currentPage = data?.page ?? page;
  const totalPages = data?.totalPages ?? 0;

  useEffect(() => {
    if (!hasAutoSelectedDate && !decisionDate && availableDates.length) {
      setHasAutoSelectedDate(true);
      setDecisionDate(availableDates[0]);
      setPage(1);
    }
  }, [availableDates, decisionDate, hasAutoSelectedDate]);

  const changeDecisionDate = useCallback((value: string) => {
    setDecisionDate(value || '');
    setPage(1);
  }, []);

  const changePage = useCallback((value: number) => {
    setPage(Math.max(1, value));
  }, []);

  return (
    <AppPage>
      <div className="flex flex-col gap-5">
        <PageHeader
          title="入场执行回测"
          description="只评估选股报告最终输出标的，按 AI 入场区间、信号有效期、止盈、止损和 30 日超时退出回放；未给有效期时默认 5 个交易日内未触发买入则失效，A 股按 T+1 处理，买入当日不触发卖出。"
          actions={
            <>
              <Button variant="secondary" size="md" onClick={() => void loadData()} disabled={loading || rebuilding} isLoading={loading} loadingText="刷新中">
                <RefreshCw className="h-4 w-4" />
                刷新
              </Button>
              <Button variant="secondary" size="md" onClick={() => void rebuildData()} disabled={loading || rebuilding || syncing} isLoading={rebuilding} loadingText="重建中">
                <Database className="h-4 w-4" />
                重建样本
              </Button>
              <Button variant="primary" size="md" onClick={() => void syncMinuteBars()} disabled={loading || rebuilding || syncing} isLoading={syncing} loadingText={syncing && typeof syncJob?.progress === 'number' ? `同步中 ${Math.round((syncJob.progress || 0) * 100)}%` : '同步中'}>
                <CloudDownload className="h-4 w-4" />
                同步历史分钟线至最新
              </Button>
            </>
          }
        />

        <Card padding="md">
          <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)_minmax(0,1fr)_minmax(0,1.1fr)_auto] md:items-end">
            <Field label="策略视角" htmlFor="entry-strategy-filter">
              <Select
                id="entry-strategy-filter"
                placeholder=""
                value={strategy}
                onChange={(value) => {
                  setStrategy(value);
                  setPage(1);
                }}
                options={strategyOptions.map((item) => ({
                  value: item,
                  label: item ? strategyLabels[item] || item : '默认：严格入场',
                }))}
              />
            </Field>
            <Field label="决策日期" htmlFor="entry-date-filter">
              <Select
                id="entry-date-filter"
                placeholder=""
                value={decisionDate}
                onChange={changeDecisionDate}
                options={[
                  { value: '', label: '全部日期' },
                  ...availableDates.map((item) => ({ value: item, label: item })),
                ]}
              />
            </Field>
            <Field label="统计起点" htmlFor="entry-start-date">
              <Input
                id="entry-start-date"
                type="date"
                value={startDate}
                onChange={(event) => {
                  setStartDate(event.target.value);
                  setDecisionDate('');
                  setHasAutoSelectedDate(false);
                  setPage(1);
                }}
              />
            </Field>
            <Field label="股票代码" htmlFor="entry-symbol-filter">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-text" />
                <Input
                  id="entry-symbol-filter"
                  className="pl-8"
                  value={symbol}
                  onChange={(event) => {
                    setSymbol(event.target.value);
                    setPage(1);
                  }}
                  placeholder="600519"
                />
              </div>
            </Field>
            <Button
              variant="primary"
              size="md"
              onClick={() => {
                setPage(1);
                void loadData();
              }}
            >
              <Filter className="h-4 w-4" />
              筛选
            </Button>
          </div>
          <p className="mt-3 text-[11px] leading-relaxed text-muted-text">
            分钟线已写入本地数据库；「同步历史分钟线至最新」只补缺失尾部，已覆盖标的会自动跳过。北交所标的（如 920491）不支持 Baostock 分钟线，会使用日线兜底。
          </p>
        </Card>

        {error ? <ApiErrorAlert error={error} /> : null}
        {syncResult?.sync ? (
          <InlineAlert
            variant="success"
            title="分钟线已同步"
            message={`已同步 ${syncResult.sync.fetchedSymbols ?? 0}/${syncResult.sync.symbolCount ?? 0} 只历史最终报告标的分钟线至最新，跳过已覆盖 ${syncResult.sync.coveredSymbols ?? 0} 只，拉取 ${syncResult.sync.fetchedRows ?? 0} 根，新增 ${syncResult.sync.writtenRows ?? 0} 根，失败 ${syncResult.sync.failedSymbols ?? 0} 只。`}
          />
        ) : null}
        {buildResult ? (
          <InlineAlert
            variant="success"
            title="入场执行样本已重建"
            message={`已重建 ${buildResult.reviewCount ?? 0} 条入场执行样本，扫描 ${buildResult.traceCount ?? 0} 个 Trace，跳过 ${buildResult.skipped ?? 0} 个。`}
          />
        ) : null}

        <SystemMetricsOverview
          summary={summary}
          selectedStrategy={selectedStrategy}
          title={decisionDate ? '当日总览指标' : '当前筛选总览指标'}
          description={decisionDate ? `仅统计 ${decisionDate} 的样本；主指标为平均单笔 PnL，满仓连乘见策略表。` : '按当前筛选范围统计；主指标为平均单笔 PnL，满仓连乘见策略表。'}
        />

        <SystemMetricsOverview
          summary={historySummary}
          selectedStrategy={selectedStrategy}
          title="历史总览指标"
          description="统计历史全部日期样本；保留股票代码等非日期筛选，忽略当前决策日期。"
        />

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard label="样本数" value={String(summary.total ?? data?.total ?? 0)} hint={data?.exists ? 'entry_execution_backtest.jsonl' : '文件未生成'} icon={<Database className="h-4 w-4" />} />
          <StatCard label="严格入场成交率" value={fmtPct(summary.fillRatePct)} hint="filled / final outputs" icon={<Activity className="h-4 w-4" />} tone="primary" />
          <StatCard label="当前策略均值" value={fmtPct(summary.avgPnlPct?.[selectedStrategy])} hint={strategyLabels[selectedStrategy] || selectedStrategy} icon={<BarChart3 className="h-4 w-4" />} />
          <StatCard label="当前策略中位数" value={fmtPct(summary.medianPnlPct?.[selectedStrategy])} hint="不设本金，逐信号等权" icon={<GitCompareArrows className="h-4 w-4" />} />
        </div>

        <div className="flex flex-col gap-3">
          <StrategyBars summary={summary} />
          <DatePager
            decisionDate={decisionDate}
            availableDates={availableDates}
            page={currentPage}
            totalPages={totalPages}
            total={data?.total ?? 0}
            onDateChange={changeDecisionDate}
            onPageChange={changePage}
          />
          {rows.length ? (
            <EntryBacktestTable rows={rows} strategy={strategy} onOpen={setActiveRow} />
          ) : (
            <Card padding="none">
              <EmptyState
                title="还没有可展示的入场执行样本"
                description="先点击重建样本，或运行 scripts/build_agent_entry_execution_backtests.py 生成 data/agent_reviews/entry_execution_backtest.jsonl。"
                icon={<Database className="h-7 w-7" />}
              />
            </Card>
          )}
        </div>
      </div>

      <EntryDetailDrawer row={activeRow} strategy={strategy} onClose={() => setActiveRow(null)} />
    </AppPage>
  );
};

export default AgentEntryExecutionBacktestsPage;
