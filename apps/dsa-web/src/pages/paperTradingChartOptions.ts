import type {
  MarketIndexItem,
  PaperTradingNavResponse,
} from '../types/paperTrading';

const COLOR_UP = '#B84A36';
const COLOR_DOWN = '#2E7A5B';
const COLOR_LINE = '#AE5334';
const COLOR_BENCHMARK = '#8a857a';
const COLOR_GRID = '#e6e2d8';
const COLOR_AXIS_TEXT = '#8a857a';
const COLOR_TOOLTIP_BG = '#ffffff';
const COLOR_TOOLTIP_TEXT = '#28251f';

function fmtNum(value?: number | null, digits = 2): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return Number(value).toFixed(digits);
}

function fmtPct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  const sign = Number(value) > 0 ? '+' : '';
  return `${sign}${Number(value).toFixed(2)}%`;
}

export type IndexChartMode = 'intraday' | 'daily';

export function buildIndexChartOption(index: MarketIndexItem, mode: IndexChartMode) {
  const realtime = index.realtime;
  const prevClose = realtime?.prevClose ?? null;
  const upColor = (realtime?.change ?? 0) >= 0 ? COLOR_UP : COLOR_DOWN;

  if (mode === 'daily') {
    const bars = index.daily.bars.slice(-120);
    const dates = bars.map((bar) => bar.date.slice(5));
    const candles = bars.map((bar) => [bar.open ?? bar.close, bar.close, bar.low ?? bar.close, bar.high ?? bar.close]);
    return {
      backgroundColor: 'transparent',
      animation: false,
      grid: { left: 58, right: 24, top: 18, bottom: 40 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross' },
        borderWidth: 1,
        borderColor: COLOR_GRID,
        backgroundColor: COLOR_TOOLTIP_BG,
        textStyle: { color: COLOR_TOOLTIP_TEXT, fontSize: 12 },
        formatter: (params: unknown) => {
          const rows = Array.isArray(params) ? params : [params];
          const first = rows[0] as { axisValue?: string; data?: unknown } | undefined;
          const candle = Array.isArray(first?.data) ? (first?.data as number[]) : null;
          if (!candle) return String(first?.axisValue ?? '');
          return [
            String(first?.axisValue ?? ''),
            `开 ${fmtNum(candle[0])} / 收 ${fmtNum(candle[1])}`,
            `低 ${fmtNum(candle[2])} / 高 ${fmtNum(candle[3])}`,
          ].join('<br/>');
        },
      },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: COLOR_GRID } },
        axisLabel: { color: COLOR_AXIS_TEXT, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { color: COLOR_AXIS_TEXT, fontSize: 11 },
        splitLine: { lineStyle: { color: COLOR_GRID, type: 'dashed' } },
      },
      dataZoom: [{ type: 'inside', start: 40, end: 100 }],
      series: [
        {
          name: index.name,
          type: 'candlestick',
          data: candles,
          itemStyle: {
            color: COLOR_UP,
            color0: COLOR_DOWN,
            borderColor: COLOR_UP,
            borderColor0: COLOR_DOWN,
          },
        },
      ],
    };
  }

  const points = index.intraday.points;
  const times = points.map((point) => point.time);
  const prices = points.map((point) => point.price);
  const avgLine = points.map((point) => point.avg ?? null);

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 58, right: 24, top: 18, bottom: 40 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      borderWidth: 1,
      borderColor: COLOR_GRID,
      backgroundColor: COLOR_TOOLTIP_BG,
      textStyle: { color: COLOR_TOOLTIP_TEXT, fontSize: 12 },
      formatter: (params: unknown) => {
        const rows = Array.isArray(params) ? params : [params];
        const first = rows[0] as { axisValue?: string; data?: number } | undefined;
        const price = first?.data;
        const pct = prevClose && price != null ? ((price - prevClose) / prevClose) * 100 : null;
        return [String(first?.axisValue ?? ''), `${fmtNum(price)} (${fmtPct(pct)})`].join('<br/>');
      },
    },
    xAxis: {
      type: 'category',
      data: times,
      boundaryGap: false,
      axisLine: { lineStyle: { color: COLOR_GRID } },
      axisLabel: { color: COLOR_AXIS_TEXT, fontSize: 11, interval: Math.max(0, Math.floor(times.length / 8) - 1) },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: COLOR_AXIS_TEXT, fontSize: 11 },
      splitLine: { lineStyle: { color: COLOR_GRID, type: 'dashed' } },
    },
    series: [
      {
        name: '价格',
        type: 'line',
        data: prices,
        showSymbol: false,
        lineStyle: { color: upColor, width: 1.6 },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: `${upColor}33` },
              { offset: 1, color: `${upColor}05` },
            ],
          },
        },
        markLine: prevClose
          ? {
              symbol: 'none',
              silent: true,
              lineStyle: { color: COLOR_BENCHMARK, type: 'dashed', width: 1 },
              label: {
                formatter: `昨收 ${fmtNum(prevClose)}`,
                color: COLOR_AXIS_TEXT,
                fontSize: 10,
                position: 'insideEndTop',
              },
              data: [{ yAxis: prevClose }],
            }
          : undefined,
      },
      ...(avgLine.some((value) => value != null)
        ? [
            {
              name: '均价',
              type: 'line' as const,
              data: avgLine,
              showSymbol: false,
              lineStyle: { color: '#b5893c', width: 1, type: 'dashed' as const },
            },
          ]
        : []),
    ],
  };
}

export function buildNavChartOption(nav: PaperTradingNavResponse) {
  const points = nav.points ?? [];
  const dates = points.map((point) => point.asOf);
  const bookReturns = points.map((point) =>
    point.nav == null ? null : Number(((point.nav - 1) * 100).toFixed(2)),
  );
  const benchmarkReturns = points.map((point) =>
    point.benchmarkRelative == null ? null : Number(((point.benchmarkRelative - 1) * 100).toFixed(2)),
  );
  const hasBenchmark = benchmarkReturns.some((value) => value != null);

  return {
    backgroundColor: 'transparent',
    animation: false,
    grid: { left: 52, right: 20, top: 34, bottom: 40 },
    legend: {
      top: 4,
      right: 4,
      itemWidth: 12,
      itemHeight: 8,
      textStyle: { color: COLOR_AXIS_TEXT, fontSize: 11 },
      data: hasBenchmark ? ['模拟盘收益', '基准收益'] : ['模拟盘收益'],
    },
    tooltip: {
      trigger: 'axis',
      borderWidth: 1,
      borderColor: COLOR_GRID,
      backgroundColor: COLOR_TOOLTIP_BG,
      textStyle: { color: COLOR_TOOLTIP_TEXT, fontSize: 12 },
      valueFormatter: (value: unknown) => fmtPct(value as number | null),
    },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLine: { lineStyle: { color: COLOR_GRID } },
      axisLabel: { color: COLOR_AXIS_TEXT, fontSize: 11 },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: COLOR_AXIS_TEXT, fontSize: 11, formatter: '{value}%' },
      splitLine: { lineStyle: { color: COLOR_GRID, type: 'dashed' } },
    },
    series: [
      {
        name: '模拟盘收益',
        type: 'line',
        data: bookReturns,
        showSymbol: points.length <= 30,
        connectNulls: false,
        lineStyle: { color: COLOR_LINE, width: 2 },
        itemStyle: { color: COLOR_LINE },
      },
      ...(hasBenchmark
        ? [
            {
              name: '基准收益',
              type: 'line' as const,
              data: benchmarkReturns,
              showSymbol: false,
              connectNulls: false,
              lineStyle: { color: COLOR_BENCHMARK, width: 1.4, type: 'dashed' as const },
            },
          ]
        : []),
    ],
  };
}
