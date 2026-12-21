import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import AgentVerdictReviewsPage from '../AgentVerdictReviewsPage';

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  rebuild: vi.fn(),
}));

vi.mock('../../api/agentVerdictReviews', () => ({
  agentVerdictReviewsApi: {
    list: mocks.list,
    rebuild: mocks.rebuild,
  },
}));

describe('AgentVerdictReviewsPage', () => {
  beforeEach(() => {
    mocks.list.mockReset();
    mocks.rebuild.mockReset();
    mocks.list.mockResolvedValue(makeResponse());
    mocks.rebuild.mockResolvedValue({
      traceCount: 2,
      reviewCount: 2,
      skipped: 0,
      outputPath: 'data/agent_reviews/verdict_review.jsonl',
      evalWindows: [7, 30],
    });
  });

  it('renders stock-selection and single-stock verdict review rows', async () => {
    mocks.list.mockResolvedValue({ ...makeResponse(), autoSession: '2026-12-18', autoStatus: 'ok', updatedAt: '2026-12-18T09:15:00Z' });
    render(<AgentVerdictReviewsPage />);

    expect(await screen.findByText('Agent 后验复盘')).toBeInTheDocument();
    expect(await screen.findByText(/17:15.*已复盘至 2026-12-18/)).toBeInTheDocument();
    expect(mocks.rebuild).not.toHaveBeenCalled();
    expect(screen.getAllByText('选股链路').length).toBeGreaterThan(0);
    expect(screen.getAllByText('单股链路').length).toBeGreaterThan(0);
    expect(screen.getAllByText('错过上涨').length).toBeGreaterThan(0);
    expect(screen.getAllByText('命中').length).toBeGreaterThan(0);
    expect(screen.getByText('600001')).toBeInTheDocument();
    expect(screen.getByText('600519')).toBeInTheDocument();
    expect(screen.getByText('+6.00%')).toHaveClass('text-danger');
    expect(screen.getByText('+3.00%')).toHaveClass('text-danger');

    // Window status is broken out so pending/insufficient samples stay visible.
    expect(screen.getByText(/评估窗口：7 \/ 30 个交易日/)).toBeInTheDocument();
    expect(screen.getByText(/只计入样本数/)).toBeInTheDocument();
  });

  it('submits filters to the API', async () => {
    render(<AgentVerdictReviewsPage />);

    await screen.findByText('Agent 后验复盘');
    fireEvent.change(screen.getByLabelText('链路'), { target: { value: 'single_stock_analysis' } });
    fireEvent.change(screen.getByLabelText('标签'), { target: { value: 'hit' } });
    fireEvent.change(screen.getByPlaceholderText('600519'), { target: { value: '600519' } });
    fireEvent.click(screen.getByRole('button', { name: '筛选' }));

    await waitFor(() => {
      expect(mocks.list).toHaveBeenLastCalledWith({
        chainType: 'single_stock_analysis',
        reviewLabel: 'hit',
        symbol: '600519',
        limit: 300,
      });
    });
  });

  it('excludes pending and insufficient windows from the average return', async () => {
    const base = makeResponse();
    const immatureRows = [
      {
        chainType: 'stock_selection',
        traceId: 'trace-pending',
        decisionDate: '2024-01-02',
        symbol: '000001',
        name: '待评估样本',
        reviewLabel: 'neutral_ok',
        windows: { 30: { evalStatus: 'pending', futureReturnPct: null } },
      },
      {
        chainType: 'stock_selection',
        traceId: 'trace-insufficient',
        decisionDate: '2024-01-02',
        symbol: '000002',
        name: '数据不足样本',
        reviewLabel: 'insufficient_data',
        windows: { 30: { evalStatus: 'insufficient_data', futureReturnPct: -300 } },
      },
    ];
    mocks.list.mockResolvedValue({
      ...base,
      total: 3,
      summary: { ...base.summary, total: 3, completedCount: 1, completionRatePct: 33.33, avgFutureReturnPct: -97 },
      items: [...base.items, ...immatureRows],
    });

    render(<AgentVerdictReviewsPage />);

    await screen.findByText('Agent 后验复盘');
    // 数据不足 appears in the label filter, the row badge and the status strip.
    expect(screen.getAllByText('数据不足').length).toBeGreaterThan(1);
    expect(screen.getByText(/评估异常/)).toBeInTheDocument();
    // Completed-only average over the two fixture rows: (6 + 3) / 2 = 4.50%.
    expect(screen.getByText('+4.50%')).toBeInTheDocument();
    expect(screen.queryByText('-97.00%')).not.toBeInTheDocument();
  });

  it('shows empty state when no review rows exist', async () => {
    mocks.list.mockResolvedValue({ exists: false, total: 0, summary: {}, items: [] });

    render(<AgentVerdictReviewsPage />);

    expect(await screen.findByText('还没有可展示的复盘样本')).toBeInTheDocument();
    expect(screen.getByText('文件未生成')).toBeInTheDocument();
  });

  it('rebuilds review samples and reloads the list', async () => {
    render(<AgentVerdictReviewsPage />);

    await screen.findByText('Agent 后验复盘');
    fireEvent.click(screen.getByRole('button', { name: '重建样本' }));

    expect(await screen.findByText(/输出 2 条样本/)).toBeInTheDocument();
    expect(screen.getByText(/未重跑 Agent、未拉取外网行情/)).toBeInTheDocument();
    expect(mocks.rebuild).toHaveBeenCalledWith({ windows: '7,30', limit: 300 });
    expect(mocks.list).toHaveBeenCalledTimes(2);
  });
});

function makeResponse() {
  return {
    exists: true,
    total: 2,
    summary: {
      total: 2,
      completedCount: 2,
      completionRatePct: 100,
      avgFutureReturnPct: 4.5,
      chainCounts: {
        stock_selection: 1,
        single_stock_analysis: 1,
      },
      labelCounts: {
        missed_up: 1,
        hit: 1,
      },
    },
    items: [
      {
        chainType: 'stock_selection',
        traceId: 'trace-selection',
        decisionDate: '2024-01-01',
        symbol: '600001',
        name: '测试一',
        symbolAction: 'wait',
        finalAction: 'wait',
        primaryPlanVerdict: 'accept_with_changes',
        regime: 'range_bound',
        reviewLabel: 'missed_up',
        windows: {
          7: { evalStatus: 'completed', futureReturnPct: 6 },
        },
      },
      {
        chainType: 'single_stock_analysis',
        traceId: 'trace-single',
        decisionDate: '2024-01-01',
        symbol: '600519',
        name: '贵州茅台',
        symbolAction: 'hold',
        finalAction: 'hold',
        operationAdvice: '持有',
        decisionType: 'hold',
        reviewLabel: 'hit',
        windows: {
          7: { evalStatus: 'completed', futureReturnPct: 3 },
        },
      },
    ],
  };
}
