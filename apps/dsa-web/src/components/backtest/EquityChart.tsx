import { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import type { BenchmarkSeries, EquityPoint } from '../../api/backtestRuns';

type EquityChartProps = {
  points: EquityPoint[];
  benchmarks?: BenchmarkSeries[];
  height?: number;
};

const BENCHMARK_COLORS = ['#7a8b5c', '#c9a24a', '#8a7fae', '#5f8fa3'];
const CHART_COLORS = {
  equity: '#d4785b',
  equityArea: 'rgba(212, 120, 91, 0.08)',
  benchmark: '#8a857a',
  drawdown: '#b84a36',
  drawdownArea: 'rgba(184, 74, 54, 0.06)',
  grid: 'rgba(120, 108, 88, 0.12)',
  axis: 'rgba(120, 108, 88, 0.22)',
  text: '#8a857a',
};

export const EquityChart = ({ points, benchmarks = [], height = 320 }: EquityChartProps) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = echarts.init(containerRef.current);
    chartRef.current = chart;
    const handleResize = () => chart.resize();
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    if (!points.length) {
      chart.clear();
      return;
    }
    const hasBenchmark = points.some((point) => point.benchmarkValue != null);
    const sessions = points.map((point) => point.session);
    const series: echarts.EChartsOption['series'] = [
      {
        name: '策略权益',
        type: 'line',
        data: points.map((point) => point.equity),
        showSymbol: false,
        smooth: false,
        lineStyle: { color: CHART_COLORS.equity, width: 2 },
        areaStyle: { color: CHART_COLORS.equityArea },
      },
    ];
    if (hasBenchmark) {
      series.push({
        name: '基准',
        type: 'line',
        data: points.map((point) => point.benchmarkValue ?? null),
        showSymbol: false,
        smooth: false,
        lineStyle: { color: CHART_COLORS.benchmark, width: 1.5, type: 'dashed' },
      });
    }
    benchmarks.forEach((benchmark, index) => {
      if (!benchmark.points.length) return;
      const bySession = new Map(benchmark.points.map((point) => [point.session, point.value]));
      series.push({
        name: benchmark.name,
        type: 'line',
        data: sessions.map((session) => bySession.get(session) ?? null),
        showSymbol: false,
        smooth: false,
        connectNulls: true,
        lineStyle: {
          color: BENCHMARK_COLORS[index % BENCHMARK_COLORS.length],
          width: 1.3,
          type: 'dashed',
        },
      });
    });
    series.push({
      name: '回撤 %',
      type: 'line',
      yAxisIndex: 1,
      data: points.map((point) => point.drawdownPct),
      showSymbol: false,
      lineStyle: { color: CHART_COLORS.drawdown, width: 1 },
      areaStyle: { color: CHART_COLORS.drawdownArea },
    });
    const option: echarts.EChartsOption = {
      animation: false,
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#ffffff',
        borderColor: '#e6e2d8',
        textStyle: { color: '#28251f', fontSize: 12 },
        valueFormatter: (value) => (typeof value === 'number' ? value.toFixed(2) : String(value)),
      },
      legend: { top: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 3, textStyle: { color: CHART_COLORS.text, fontSize: 11 } },
      grid: { left: 56, right: 56, top: 36, bottom: 28 },
      xAxis: {
        type: 'category',
        boundaryGap: false,
        data: points.map((point) => point.session),
        axisLabel: { color: CHART_COLORS.text },
        axisLine: { lineStyle: { color: CHART_COLORS.axis } },
        axisTick: { show: false },
      },
      yAxis: [
        {
          type: 'value',
          scale: true,
          axisLabel: { color: CHART_COLORS.text },
          splitLine: { lineStyle: { color: CHART_COLORS.grid } },
        },
        {
          type: 'value',
          max: 0,
          axisLabel: { color: CHART_COLORS.drawdown, formatter: '{value}%' },
          splitLine: { show: false },
        },
      ],
      series,
    };
    chart.setOption(option, true);
  }, [points, benchmarks]);

  return <div ref={containerRef} style={{ height }} className="w-full" />;
};
