import { render, screen } from '@testing-library/react';
import type React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  rebuild: vi.fn(),
}));

vi.mock('./api/agentVerdictReviews', () => ({
  agentVerdictReviewsApi: {
    list: mocks.list,
    rebuild: mocks.rebuild,
  },
}));

vi.mock('./contexts/AuthContext', () => ({
  AuthProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useAuth: () => ({
    authEnabled: false,
    loggedIn: true,
    isLoading: false,
    loadError: null,
    refreshStatus: vi.fn(),
    logout: vi.fn(),
  }),
}));

import App from './App';

describe('App routes', () => {
  beforeEach(() => {
    mocks.list.mockReset();
    mocks.rebuild.mockReset();
    mocks.list.mockResolvedValue({
      exists: true,
      total: 1,
      summary: {
        total: 1,
        completedCount: 1,
        completionRatePct: 100,
        avgFutureReturnPct: 2.5,
        chainCounts: { stock_selection: 1, single_stock_analysis: 0 },
        labelCounts: { hit: 1 },
      },
      items: [
        {
          chainType: 'stock_selection',
          traceId: 'trace-route',
          decisionDate: '2024-01-01',
          symbol: '600001',
          name: '路由测试',
          reviewLabel: 'hit',
          windows: { 30: { evalStatus: 'completed', futureReturnPct: 2.5 } },
        },
      ],
    });
  });

  afterEach(() => {
    window.history.pushState({}, '', '/');
  });

  it('renders the verdict review page on /agent-verdict-reviews instead of redirecting to signal preview', async () => {
    window.history.pushState({}, '', '/agent-verdict-reviews');

    render(<App />);

    expect(await screen.findByText('Agent 后验复盘')).toBeInTheDocument();
    // The route must stay canonical rather than bouncing into the signal preview page.
    expect(window.location.pathname).toBe('/agent-verdict-reviews');
    expect(screen.queryByRole('heading', { name: '信号预览' })).not.toBeInTheDocument();
    expect(mocks.list).toHaveBeenCalled();
  });

  it('keeps the historical typo alias redirecting to the canonical page', async () => {
    window.history.pushState({}, '', '/agent-verdict-reviewsz');

    render(<App />);

    expect(await screen.findByText('Agent 后验复盘')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/agent-verdict-reviews');
  });

  it('exposes a sidebar entry for the verdict review page', async () => {
    window.history.pushState({}, '', '/agent-verdict-reviews');

    render(<App />);

    const link = await screen.findByRole('link', { name: '后验复盘' });
    expect(link).toHaveAttribute('href', '/agent-verdict-reviews');
  });
});
