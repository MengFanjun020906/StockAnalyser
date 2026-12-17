import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { TraceChartView, type TraceChartData } from './TracePriceChart';

const plot = vi.hoisted(() => ({ setOption: vi.fn(), on: vi.fn(), dispose: vi.fn() }));
vi.mock('echarts', () => ({ init: () => plot }));
afterEach(() => vi.unstubAllGlobals());

it('keeps the original close and allows switching back to the dated snapshot', () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  const data: TraceChartData = {
    symbol: '600000', asof: '2026-12-01', bars: [
      ['2026-11-30', 10, 11, 9, 10, 10],
      ['2026-12-01', 10, 11, 9, 10, 20],
    ],
    zones: [{ label: '主方案', rank: 1, low: 9, high: 10, stop: 8, progress: '已触及，量价未确认' }],
    forward: [['2026-12-02', 10, 12, 9, 11, 25]],
  };
  render(<TraceChartView data={data} />);
  expect(screen.getByText('报告后 1 个交易日')).toBeInTheDocument();
  expect(screen.getByText('已触及，量价未确认')).toBeInTheDocument();
  const marks = plot.setOption.mock.calls[0][0].series[0].markLine.data;
  expect(marks).toEqual(expect.arrayContaining([
    { yAxis: 10 }, expect.objectContaining({ yAxis: 8 }), expect.objectContaining({ xAxis: data.asof }),
  ]));
  fireEvent.click(screen.getByText('只看原始行情'));
  expect(screen.queryByText('已触及，量价未确认')).toBeNull();
  expect(screen.getByRole('img')).toHaveAccessibleName('600000 截至2026-12-01的价格及成交量');
});
