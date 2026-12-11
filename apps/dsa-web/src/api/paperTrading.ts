import apiClient from './index';
import { toCamelCase } from './utils';
import type {
  MarketIndexDashboardResponse,
  PaperTradingBookId,
  PaperTradingBooksResponse,
  PaperTradingDecisionsResponse,
  PaperTradingNavResponse,
  PaperTradingOverviewResponse,
  PaperTradingPositionsResponse,
  PaperTradingRiskConfig,
  PaperTradingSettleResponse,
  PaperTradingTradesResponse,
} from '../types/paperTrading';

export const paperTradingApi = {
  async getBooks(): Promise<PaperTradingBooksResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/books');
    return toCamelCase<PaperTradingBooksResponse>(response.data);
  },

  async getOverview(book: PaperTradingBookId): Promise<PaperTradingOverviewResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/overview', {
      params: { book },
    });
    return toCamelCase<PaperTradingOverviewResponse>(response.data);
  },

  async getPositions(book: PaperTradingBookId): Promise<PaperTradingPositionsResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/positions', {
      params: { book },
    });
    return toCamelCase<PaperTradingPositionsResponse>(response.data);
  },

  async getNav(book: PaperTradingBookId): Promise<PaperTradingNavResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/nav', {
      params: { book },
    });
    return toCamelCase<PaperTradingNavResponse>(response.data);
  },

  async getTrades(book: PaperTradingBookId, limit = 100): Promise<PaperTradingTradesResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/trades', {
      params: { book, limit },
    });
    return toCamelCase<PaperTradingTradesResponse>(response.data);
  },

  async getDecisions(book: PaperTradingBookId): Promise<PaperTradingDecisionsResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/decisions', {
      params: { book },
    });
    return toCamelCase<PaperTradingDecisionsResponse>(response.data);
  },

  /** Run one settlement session for both books (same as the 18:00 background task). */
  async settle(asOf?: string): Promise<PaperTradingSettleResponse> {
    const response = await apiClient.post<Record<string, unknown>>(
      '/api/v1/paper-trading/settle',
      undefined,
      asOf ? { params: { as_of: asOf } } : undefined,
    );
    return toCamelCase<PaperTradingSettleResponse>(response.data);
  },

  async getRiskConfig(): Promise<PaperTradingRiskConfig> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/paper-trading/risk-config');
    return toCamelCase<PaperTradingRiskConfig>(response.data);
  },

  /** Persists into the server `.env`; omitted fields keep their current value. */
  async updateRiskConfig(payload: {
    positionCapPct?: number;
    maxDrawdownPct?: number;
  }): Promise<PaperTradingRiskConfig> {
    const body: Record<string, number> = {};
    if (payload.positionCapPct != null) body.position_cap_pct = payload.positionCapPct;
    if (payload.maxDrawdownPct != null) body.max_drawdown_pct = payload.maxDrawdownPct;
    const response = await apiClient.put<Record<string, unknown>>(
      '/api/v1/paper-trading/risk-config',
      body,
    );
    return toCamelCase<PaperTradingRiskConfig>(response.data);
  },

  async getIndexDashboard(): Promise<MarketIndexDashboardResponse> {
    const response = await apiClient.get<Record<string, unknown>>('/api/v1/market/indices/dashboard');
    return toCamelCase<MarketIndexDashboardResponse>(response.data);
  },
};
