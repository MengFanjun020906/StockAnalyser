export type PaperTradingBookId = 'A' | 'B' | 'C' | 'E';

export interface MarketPhase {
  phase: 'open' | 'break' | 'pre_open' | 'closed' | string;
  label: string;
  isTradingDay: boolean;
  isLive: boolean;
  asOf: string;
}

export interface PaperTradingAccount {
  initialCash: number;
  cash: number;
  marketValue: number;
  equity: number;
  positionsCount: number;
  totalReturn: number;
  totalReturnPct?: number | null;
  todayReturn: number;
  todayReturnPct?: number | null;
  /** 上一结算日；今日收益 = 最新结算净值 − 该日净值 */
  returnBaseAsOf?: string | null;
  benchmarkNav?: number | null;
  benchmarkReturnPct?: number | null;
  excessReturnPct?: number | null;
  maxDrawdownPct?: number | null;
}

export interface PaperTradingIntraday {
  available: boolean;
  /** realtime = 盘中实时行情；close = 收盘后到结算前按最新收盘价估算 */
  basis?: 'realtime' | 'close' | string;
  equity: number;
  cash: number;
  marketValue: number;
  totalReturn: number;
  totalReturnPct?: number | null;
  todayReturn: number;
  todayReturnPct?: number | null;
  quoteAsOf?: string | null;
  stale: boolean;
  note: string;
}

export interface PaperTradingTrade {
  tradeId: string;
  asOf: string;
  symbol: string;
  side: 'buy' | 'sell' | string;
  quantity: number;
  price?: number | null;
  fees?: number | null;
  amount?: number | null;
  reason?: string | null;
  decisionId?: string | null;
  closeInZone?: boolean | null;
}

export interface PaperTradingRiskState {
  maxDrawdownPct: number;
  positionCapPct: number;
  currentDrawdownPct?: number | null;
  peakEquity?: number | null;
  triggered: boolean;
  stopOpening: boolean;
  holdThroughStopLoss: boolean;
}

export interface PaperTradingRiskConfig {
  positionCapPct: number;
  maxDrawdownPct: number;
  envFile?: string;
  updatedKeys?: string[];
  configVersion?: string;
  runtimeScope?: string;
}

export interface PaperTradingOverviewResponse {
  enabled: boolean;
  book: string;
  bookLabel: string;
  available: boolean;
  market: MarketPhase;
  message: string;
  asOf?: string | null;
  account?: PaperTradingAccount | null;
  intraday?: PaperTradingIntraday | null;
  settlement: {
    state: 'settled' | 'pending' | 'non_trading_day' | string;
    settledAsOf?: string | null;
    message: string;
  };
  tradesToday: PaperTradingTrade[];
  executionHistory?: {
    day: string;
    filled: number;
    triggered: number | null;
    details: { symbol: string; reason: string }[];
    skipped: string[];
  }[];
  risk?: PaperTradingRiskState;
}

export interface PaperTradingPositionItem {
  symbol: string;
  name: string;
  quantity: number;
  availableQuantity: number;
  avgPrice: number;
  lastPrice: number;
  currentPrice: number;
  priceSource: 'realtime' | 'close' | string;
  marketValue: number;
  /** 最近一次收盘结算市值（与实时口径分开，便于对齐总览） */
  settledMarketValue?: number | null;
  cost: number;
  unrealizedPnl: number;
  unrealizedPnlPct?: number | null;
  weightPct?: number | null;
  stopLoss?: number | null;
  target1?: number | null;
  target2?: number | null;
  target1ExitRatio?: number | null;
  target1Done: boolean;
  entryAsOf?: string | null;
  holdingDays?: number | null;
  decisionId?: string | null;
}

export interface PaperTradingPositionsResponse {
  enabled: boolean;
  book: string;
  asOf?: string | null;
  message?: string;
  market?: MarketPhase;
  items: PaperTradingPositionItem[];
  cash?: number;
  /** 现金 + 展示市值；仓位权重的分母 */
  equity?: number;
  totalMarketValue?: number;
  /** 最近一次收盘结算的持仓市值与总资产 */
  settledMarketValue?: number;
  settledEquity?: number;
  /** 账本净值行记录的市值；与 settledMarketValue 不一致说明账本被外部写入 */
  navMarketValue?: number | null;
  settledMismatch?: boolean;
  totalUnrealizedPnl?: number;
  weightBasis?: 'equity' | string;
  note?: string;
}

export interface PaperTradingNavPoint {
  asOf: string;
  cash?: number | null;
  marketValue?: number | null;
  equity: number;
  nav?: number | null;
  benchmarkNav?: number | null;
  benchmarkRelative?: number | null;
}

export interface PaperTradingNavResponse {
  enabled: boolean;
  book: string;
  initialCash?: number | null;
  totalPoints?: number;
  returnedPoints?: number;
  points: PaperTradingNavPoint[];
}

export interface PaperTradingTradesResponse {
  enabled: boolean;
  book: string;
  items: PaperTradingTrade[];
}

export interface PaperTradingDecisionItem {
  decisionId: string;
  symbol: string;
  source?: string | null;
  entryAsOf: string;
  entryPrice: number;
  quantity: number;
  entryFees?: number | null;
  status: string;
  exitAsOf?: string | null;
  exitPrice?: number | null;
  realizedReturn?: number | null;
  t5Date?: string | null;
  t5Return?: number | null;
  t20Date?: string | null;
  t20Return?: number | null;
  closeInZone?: boolean | null;
}

export interface PaperTradingDecisionsResponse {
  enabled: boolean;
  book: string;
  items: PaperTradingDecisionItem[];
  totalItems?: number;
  returnedItems?: number;
  stats: {
    total: number;
    open: number;
    closed: number;
    winCount: number;
    winRate?: number | null;
  } | null;
}

export interface PaperTradingBookSummary {
  book: string;
  label: string;
  available: boolean;
  asOf?: string | null;
  equity?: number | null;
  returnPct?: number | null;
  positionsCount: number;
}

export interface PaperTradingBooksResponse {
  enabled: boolean;
  market: MarketPhase;
  books: PaperTradingBookSummary[];
}

export interface PaperTradingSettleResponse {
  status: string;
  asOf?: string | null;
  books: Record<string, string | null>;
  message: string;
}

export interface MarketIndexRealtime {
  code: string;
  name: string;
  current: number;
  change: number;
  changePct: number;
  open: number;
  high: number;
  low: number;
  prevClose: number;
  volume?: number;
  amount?: number;
  amplitude?: number;
}

export interface MarketIndexIntradayPoint {
  time: string;
  price: number;
  avg?: number | null;
  volume?: number | null;
}

export interface MarketIndexDailyBar {
  date: string;
  open?: number | null;
  close: number;
  high?: number | null;
  low?: number | null;
  volume?: number | null;
  amount?: number | null;
}

export interface MarketIndexItem {
  code: string;
  name: string;
  realtime?: MarketIndexRealtime | null;
  realtimeStale: boolean;
  intraday: {
    date: string;
    points: MarketIndexIntradayPoint[];
    stale: boolean;
  };
  daily: {
    bars: MarketIndexDailyBar[];
    stale: boolean;
  };
}

export interface MarketIndexDashboardResponse {
  asOf: string;
  market: MarketPhase;
  indices: MarketIndexItem[];
  errors: string[];
}
