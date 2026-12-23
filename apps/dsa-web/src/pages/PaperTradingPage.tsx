import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { Activity, CircleAlert, Clock3, RefreshCw } from 'lucide-react';
import { paperTradingApi } from '../api/paperTrading';
import { cn } from '../utils/cn';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError, toApiErrorMessage } from '../api/error';
import {
  ApiErrorAlert,
  Badge,
  Button,
  EmptyState,
  InlineAlert,
  Input,
  PageHeader,
  SectionCard,
  Tabs,
} from '../components/common';
import type {
  MarketIndexDashboardResponse,
  MarketIndexItem,
  PaperTradingBookId,
  PaperTradingBooksResponse,
  PaperTradingDecisionsResponse,
  PaperTradingNavResponse,
  PaperTradingOverviewResponse,
  PaperTradingPositionsResponse,
  PaperTradingTrade,
  PaperTradingTradesResponse,
} from '../types/paperTrading';
import { buildIndexChartOption, buildNavChartOption, type IndexChartMode } from './paperTradingChartOptions';

const POLL_FAST_MS = 30_000;
const POLL_SLOW_MS = 60_000;

function fmtMoney(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return Number(value).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function fmtPct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  const sign = Number(value) > 0 ? '+' : '';
  return `${sign}${Number(value).toFixed(2)}%`;
}

function fmtPrice(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return Number(value).toFixed(2);
}

function fmtTime(value?: string | null): string {
  if (!value) return '--';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value.length > 16 ? value.slice(0, 16).replace('T', ' ') : value;
  }
  return date.toLocaleString('zh-CN', { hour12: false });
}

function changeTone(value?: number | null): 'danger' | 'success' | 'default' {
  if (value == null || !Number.isFinite(Number(value)) || Number(value) === 0) return 'default';
  return Number(value) > 0 ? 'danger' : 'success';
}

function useEchartOption(option: unknown) {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!ref.current) return undefined;
    const chart = echarts.init(ref.current);
    chart.setOption(option as echarts.EChartsOption);
    const resize = () => chart.resize();
    window.addEventListener('resize', resize);
    return () => {
      window.removeEventListener('resize', resize);
      chart.dispose();
    };
  }, [option]);

  return ref;
}

const INDEX_CHART_HEIGHT = 'h-[440px]';
const NAV_CHART_HEIGHT = 'h-[280px]';

function toneClass(value?: number | null, size: 'lg' | 'sm' = 'lg'): string {
  const tone = changeTone(value);
  const color = tone === 'danger' ? 'text-danger' : tone === 'success' ? 'text-success' : 'text-foreground';
  const base = size === 'lg' ? 'text-lg font-semibold' : 'text-[11px] font-medium';
  return `${base} tabular-nums tracking-tight ${color}`;
}

const IndexChart: React.FC<{ index: MarketIndexItem | null; mode: IndexChartMode }> = ({ index, mode }) => {
  const option = useMemo(() => (index ? buildIndexChartOption(index, mode) : null), [index, mode]);
  const ref = useEchartOption(option);

  if (!index || (mode === 'intraday' ? index.intraday.points.length === 0 : index.daily.bars.length === 0)) {
    return (
      <div className={`flex ${INDEX_CHART_HEIGHT} items-center justify-center`}>
        <EmptyState
          title={mode === 'intraday' ? '暂无分时数据' : '暂无日线数据'}
          description="数据源暂不可用，稍后自动重试。"
        />
      </div>
    );
  }

  return <div ref={ref} className={`${INDEX_CHART_HEIGHT} w-full min-w-0`} />;
};

const NavChart: React.FC<{ nav: PaperTradingNavResponse | null }> = ({ nav }) => {
  const option = useMemo(() => (nav && nav.points.length ? buildNavChartOption(nav) : null), [nav]);
  const ref = useEchartOption(option);

  if (!nav || nav.points.length === 0) {
    return (
      <div className={`flex ${NAV_CHART_HEIGHT} items-center justify-center`}>
        <EmptyState title="暂无净值曲线" description="账本完成首次收盘结算后生成。" />
      </div>
    );
  }

  return <div ref={ref} className={`${NAV_CHART_HEIGHT} w-full min-w-0`} />;
};

const Metric: React.FC<{
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  tone?: number | null;
}> = ({ label, value, hint, tone }) => (
  <div className="flex min-w-0 flex-col">
    <span className="text-[11px] text-muted-text">{label}</span>
    <span className={toneClass(tone)}>{value}</span>
    {hint ? <span className="text-[11px] text-secondary-text">{hint}</span> : null}
  </div>
);

const IndexTicker: React.FC<{
  index: MarketIndexItem;
  active: boolean;
  onSelect: () => void;
}> = ({ index, active, onSelect }) => {
  const realtime = index.realtime;
  return (
    <button
      type="button"
      onClick={onSelect}
      className={[
        'flex items-baseline gap-2 rounded-md px-2 py-1 text-left transition-colors',
        active
          ? 'bg-primary-soft/70 text-foreground'
          : 'text-secondary-text hover:bg-muted/60 hover:text-foreground',
      ].join(' ')}
    >
      <span className="text-[13px] font-medium">{index.name}</span>
      <span className={toneClass(realtime?.changePct)}>{realtime ? fmtPrice(realtime.current) : '--'}</span>
      <span className={toneClass(realtime?.changePct, 'sm')}>{realtime ? fmtPct(realtime.changePct) : '--'}</span>
    </button>
  );
};

const PositionsTable: React.FC<{ positions: PaperTradingPositionsResponse | null }> = ({ positions }) => {
  if (!positions || positions.items.length === 0) {
    return <EmptyState title="当前无持仓" description="账本结算后若有买入成交，这里会展示持仓明细。" />;
  }

  return (
    <div className="overflow-x-auto">
      <table className="min-w-full text-left text-sm">
        <thead className="bg-elevated text-xs uppercase tracking-[0.08em] text-secondary-text">
          <tr>
            <th className="px-3 py-2.5">标的</th>
            <th className="px-3 py-2.5 text-right">数量</th>
            <th className="px-3 py-2.5 text-right">成本</th>
            <th className="px-3 py-2.5 text-right">现价</th>
            <th className="px-3 py-2.5 text-right">市值</th>
            <th className="px-3 py-2.5 text-right">浮盈</th>
            <th className="px-3 py-2.5 text-right" title="占总资产（现金 + 持仓市值）的比例">
              仓位
            </th>
            <th className="px-3 py-2.5 text-right">止损 / 目标</th>
            <th className="px-3 py-2.5 text-right">持有</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {positions.items.map((item) => {
            const tone = changeTone(item.unrealizedPnlPct);
            return (
              <tr key={item.symbol} className="hover:bg-muted/40">
                <td className="px-3 py-2.5">
                  <div className="font-medium text-foreground">{item.name}</div>
                  <div className="flex items-center gap-1.5 text-[11px] text-muted-text">
                    <span>{item.symbol}</span>
                    <Badge size="sm" variant={item.priceSource === 'realtime' ? 'info' : 'history'}>
                      {item.priceSource === 'realtime' ? '实时' : '收盘'}
                    </Badge>
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  {item.quantity}
                  <div className="text-[11px] text-muted-text">可用 {item.availableQuantity}</div>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">{fmtPrice(item.avgPrice)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{fmtPrice(item.currentPrice)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  {fmtMoney(item.marketValue)}
                  {item.settledMarketValue != null &&
                  Math.abs(item.settledMarketValue - item.marketValue) > 0.01 ? (
                    <div className="text-[11px] text-muted-text">
                      结算 {fmtMoney(item.settledMarketValue)}
                    </div>
                  ) : null}
                </td>
                <td
                  className={[
                    'px-3 py-2.5 text-right tabular-nums',
                    tone === 'danger' ? 'text-danger' : tone === 'success' ? 'text-success' : 'text-foreground',
                  ].join(' ')}
                >
                  {fmtMoney(item.unrealizedPnl)}
                  <div className="text-[11px]">{fmtPct(item.unrealizedPnlPct)}</div>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">{fmtPct(item.weightPct)}</td>
                <td className="px-3 py-2.5 text-right text-[12px] tabular-nums text-secondary-text">
                  <div>{fmtPrice(item.stopLoss)}</div>
                  <div>{fmtPrice(item.target1)} / {fmtPrice(item.target2)}</div>
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">
                  {item.holdingDays == null ? '--' : `${item.holdingDays} 天`}
                  <div className="text-[11px] text-muted-text">{item.entryAsOf || '--'}</div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

const TradesTable: React.FC<{ trades: PaperTradingTradesResponse | null }> = ({ trades }) => {
  if (!trades || trades.items.length === 0) {
    return <EmptyState title="暂无成交" description="模拟盘不会在盘中撮合，成交以每日收盘结算结果为准。" />;
  }

  return (
    <div className="max-h-[320px] overflow-auto">
      <table className="min-w-full text-left text-sm">
        <thead className="sticky top-0 bg-elevated text-xs uppercase tracking-[0.08em] text-secondary-text">
          <tr>
            <th className="px-3 py-2.5">日期</th>
            <th className="px-3 py-2.5">代码</th>
            <th className="px-3 py-2.5">方向</th>
            <th className="px-3 py-2.5 text-right">数量</th>
            <th className="px-3 py-2.5 text-right">价格</th>
            <th className="px-3 py-2.5 text-right">金额</th>
            <th className="px-3 py-2.5 text-right">费用</th>
            <th className="px-3 py-2.5">原因</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {trades.items.map((trade: PaperTradingTrade) => (
            <tr key={trade.tradeId} className="hover:bg-muted/40">
              <td className="px-3 py-2.5 text-secondary-text">{trade.asOf}</td>
              <td className="px-3 py-2.5 font-medium text-foreground">{trade.symbol}</td>
              <td className="px-3 py-2.5">
                <Badge size="sm" variant={trade.side === 'buy' ? 'danger' : 'success'}>
                  {trade.side === 'buy' ? '买入' : '卖出'}
                </Badge>
              </td>
              <td className="px-3 py-2.5 text-right tabular-nums">{trade.quantity}</td>
              <td className="px-3 py-2.5 text-right tabular-nums">{fmtPrice(trade.price)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums">{fmtMoney(trade.amount)}</td>
              <td className="px-3 py-2.5 text-right tabular-nums text-secondary-text">{fmtMoney(trade.fees)}</td>
              <td className="px-3 py-2.5 text-[12px] text-secondary-text">{trade.reason === 'day_two_close' ? '次日收盘退出' : trade.reason || '--'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

const DecisionsTable: React.FC<{ decisions: PaperTradingDecisionsResponse | null }> = ({ decisions }) => {
  if (!decisions || decisions.items.length === 0) {
    return <EmptyState title="暂无决策记录" description="AI 动作与触价入场会在这里沉淀为可回溯的决策台账。" />;
  }

  const stats = decisions.stats;
  return (
    <div>
      {stats ? (
        <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-secondary-text">
          <Badge variant="default">共 {stats.total}</Badge>
          <Badge variant="info">持仓中 {stats.open}</Badge>
          <Badge variant="history">已退出 {stats.closed}</Badge>
          {stats.winRate != null ? <Badge variant="success">胜率 {fmtPct(stats.winRate)}</Badge> : null}
        </div>
      ) : null}
      <div className="max-h-[320px] overflow-auto">
        <table className="min-w-full text-left text-sm">
          <thead className="sticky top-0 bg-elevated text-xs uppercase tracking-[0.08em] text-secondary-text">
            <tr>
              <th className="px-3 py-2.5">入场日</th>
              <th className="px-3 py-2.5">代码</th>
              <th className="px-3 py-2.5 text-right">入场价</th>
              <th className="px-3 py-2.5 text-right">数量</th>
              <th className="px-3 py-2.5">状态</th>
              <th className="px-3 py-2.5 text-right">已实现</th>
              <th className="px-3 py-2.5 text-right">T+5</th>
              <th className="px-3 py-2.5 text-right">T+20</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {decisions.items.map((item) => (
              <tr key={item.decisionId} className="hover:bg-muted/40">
                <td className="px-3 py-2.5 text-secondary-text">{item.entryAsOf}</td>
                <td className="px-3 py-2.5 font-medium text-foreground">{item.symbol}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{fmtPrice(item.entryPrice)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{item.quantity}</td>
                <td className="px-3 py-2.5">
                  <Badge size="sm" variant={item.status === 'open' ? 'info' : 'history'}>
                    {item.status === 'open' ? '持仓中' : '已退出'}
                  </Badge>
                </td>
                <td
                  className={[
                    'px-3 py-2.5 text-right tabular-nums',
                    changeTone(item.realizedReturn) === 'danger'
                      ? 'text-danger'
                      : changeTone(item.realizedReturn) === 'success'
                        ? 'text-success'
                        : 'text-foreground',
                  ].join(' ')}
                >
                  {item.realizedReturn == null ? '--' : fmtPct(item.realizedReturn * 100)}
                </td>
                <td className="px-3 py-2.5 text-right tabular-nums">{item.t5Return == null ? '--' : fmtPct(item.t5Return * 100)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{item.t20Return == null ? '--' : fmtPct(item.t20Return * 100)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

const PaperTradingPage: React.FC = () => {
  const [book, setBook] = useState<PaperTradingBookId>('A');
  const [books, setBooks] = useState<PaperTradingBooksResponse | null>(null);
  const [overview, setOverview] = useState<PaperTradingOverviewResponse | null>(null);
  const [positions, setPositions] = useState<PaperTradingPositionsResponse | null>(null);
  const [nav, setNav] = useState<PaperTradingNavResponse | null>(null);
  const [trades, setTrades] = useState<PaperTradingTradesResponse | null>(null);
  const [decisions, setDecisions] = useState<PaperTradingDecisionsResponse | null>(null);
  const [indexDashboard, setIndexDashboard] = useState<MarketIndexDashboardResponse | null>(null);
  const [selectedIndex, setSelectedIndex] = useState('sh000001');
  const [indexMode, setIndexMode] = useState<IndexChartMode>('intraday');
  const [lastUpdated, setLastUpdated] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [settling, setSettling] = useState(false);
  const [settleNotice, setSettleNotice] = useState<{ variant: 'success' | 'warning'; text: string } | null>(null);
  const [riskCap, setRiskCap] = useState('0');
  const [riskDrawdown, setRiskDrawdown] = useState('0');
  const [riskBaseline, setRiskBaseline] = useState<{ cap: number; drawdown: number }>({
    cap: 0,
    drawdown: 0,
  });
  const [savingRisk, setSavingRisk] = useState(false);
  const [riskNotice, setRiskNotice] = useState<{ variant: 'success' | 'warning'; text: string } | null>(null);

  const loadAccount = useCallback(async () => {
    try {
      const [booksData, overviewData, positionsData] = await Promise.all([
        paperTradingApi.getBooks(),
        paperTradingApi.getOverview(book),
        paperTradingApi.getPositions(book),
      ]);
      setBooks(booksData);
      setOverview(overviewData);
      setPositions(positionsData);
      setLastUpdated(new Date().toLocaleTimeString('zh-CN', { hour12: false }));
      setError(null);
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setLoading(false);
    }
  }, [book]);

  const loadIndex = useCallback(async () => {
    try {
      setIndexDashboard(await paperTradingApi.getIndexDashboard());
    } catch (err) {
      console.warn('Index dashboard load failed:', err);
    }
  }, []);

  const loadSlow = useCallback(async () => {
    try {
      const [navData, tradesData, decisionsData] = await Promise.all([
        paperTradingApi.getNav(book),
        paperTradingApi.getTrades(book),
        paperTradingApi.getDecisions(book),
      ]);
      setNav(navData);
      setTrades(tradesData);
      setDecisions(decisionsData);
    } catch (err) {
      setError(getParsedApiError(err));
    }
  }, [book]);

  const handleSettle = useCallback(async () => {
    setSettling(true);
    try {
      const result = await paperTradingApi.settle();
      // Only a full success is green; partial / refused settlements stay warning.
      const succeeded = result.status === 'ok' && result.message.startsWith('已完成结算');
      setSettleNotice({ variant: succeeded ? 'success' : 'warning', text: result.message });
      await Promise.all([loadAccount(), loadSlow()]);
    } catch (err) {
      setSettleNotice({ variant: 'warning', text: toApiErrorMessage(err, '触发结算失败，请稍后重试。') });
    } finally {
      setSettling(false);
    }
  }, [loadAccount, loadSlow]);

  const loadRiskConfig = useCallback(async () => {
    try {
      const config = await paperTradingApi.getRiskConfig();
      const cap = Number(config.positionCapPct ?? 0);
      const drawdown = Number(config.maxDrawdownPct ?? 0);
      setRiskCap(String(cap));
      setRiskDrawdown(String(drawdown));
      setRiskBaseline({ cap, drawdown });
    } catch (err) {
      console.warn('Risk config load failed:', err);
    }
  }, []);

  const handleSaveRisk = useCallback(async () => {
    const cap = Number(riskCap);
    const drawdown = Number(riskDrawdown);
    const invalid = [cap, drawdown].some((value) => !Number.isFinite(value) || value < 0 || value > 100);
    if (invalid) {
      setRiskNotice({ variant: 'warning', text: '请输入 0–100 之间的数值。' });
      return;
    }
    // Only send what actually changed: the API treats omitted fields as
    // "keep current", so a partial edit can never zero the other knob.
    const payload: { positionCapPct?: number; maxDrawdownPct?: number } = {};
    if (cap !== riskBaseline.cap) payload.positionCapPct = cap;
    if (drawdown !== riskBaseline.drawdown) payload.maxDrawdownPct = drawdown;
    if (payload.positionCapPct == null && payload.maxDrawdownPct == null) {
      setRiskNotice({ variant: 'warning', text: '参数未变化，无需保存。' });
      return;
    }
    setSavingRisk(true);
    try {
      const saved = await paperTradingApi.updateRiskConfig(payload);
      const nextCap = Number(saved.positionCapPct ?? cap);
      const nextDrawdown = Number(saved.maxDrawdownPct ?? drawdown);
      setRiskCap(String(nextCap));
      setRiskDrawdown(String(nextDrawdown));
      setRiskBaseline({ cap: nextCap, drawdown: nextDrawdown });
      setRiskNotice({ variant: 'success', text: '风控参数已写入服务器 .env，下次结算生效。' });
      await loadAccount();
    } catch (err) {
      setRiskNotice({ variant: 'warning', text: toApiErrorMessage(err, '保存失败，请稍后重试。') });
    } finally {
      setSavingRisk(false);
    }
  }, [riskCap, riskDrawdown, riskBaseline, loadAccount]);

  useEffect(() => {
    void loadAccount();
    void loadIndex();
    void loadSlow();
    void loadRiskConfig();
    const accountTimer = window.setInterval(() => {
      if (!document.hidden) void loadAccount();
    }, POLL_FAST_MS);
    const indexTimer = window.setInterval(() => {
      if (!document.hidden) void loadIndex();
    }, POLL_FAST_MS);
    const slowTimer = window.setInterval(() => {
      if (!document.hidden) void loadSlow();
    }, POLL_SLOW_MS);
    return () => {
      window.clearInterval(accountTimer);
      window.clearInterval(indexTimer);
      window.clearInterval(slowTimer);
    };
  }, [loadAccount, loadIndex, loadSlow, loadRiskConfig]);

  useEffect(() => {
    if (indexDashboard?.indices.length && !indexDashboard.indices.some((item) => item.code === selectedIndex)) {
      setSelectedIndex(indexDashboard.indices[0].code);
    }
  }, [indexDashboard, selectedIndex]);

  const account = overview?.account ?? null;
  const intraday = overview?.intraday ?? null;
  const featured = book === 'C' || book === 'E';
  const risk = overview?.risk ?? null;
  const estimate = intraday?.available ? intraday : null;
  const estimateActive = Boolean(estimate);
  const estimateLabel = estimate?.basis === 'close' ? '收盘估值' : '盘中估值';
  const estimateShort = estimate?.basis === 'close' ? '收盘' : '盘中';
  const displayEquity = estimate ? estimate.equity : account?.equity;
  const displayMarketValue = estimate ? estimate.marketValue : account?.marketValue;
  const displayTodayReturn = estimate ? estimate.todayReturn : account?.todayReturn;
  const displayTodayPct = estimate ? estimate.todayReturnPct : account?.todayReturnPct;
  // Keep total/excess return on the same basis as the displayed equity:
  // estimates must not lift 总资产 while 累计收益 stays at the settled value.
  const displayTotalReturn = estimate ? estimate.totalReturn : account?.totalReturn;
  const displayTotalReturnPct = estimate ? estimate.totalReturnPct : account?.totalReturnPct;
  const displayExcessPct =
    estimateActive
      ? displayTotalReturnPct != null && account?.benchmarkReturnPct != null
        ? Math.round((displayTotalReturnPct - account.benchmarkReturnPct) * 100) / 100
        : null
      : account?.excessReturnPct;
  const displayWeightPct =
    displayEquity && displayMarketValue != null ? (displayMarketValue / displayEquity) * 100 : null;
  const activeIndex =
    indexDashboard?.indices.find((item) => item.code === selectedIndex) ?? indexDashboard?.indices[0] ?? null;
  const market = indexDashboard?.market ?? overview?.market ?? null;
  const bookTabs = (books?.books?.length
    ? books.books.map((item) => ({
        value: item.book as PaperTradingBookId,
        label: item.label,
        meta: item.returnPct != null ? fmtPct(item.returnPct) : '无数据',
      }))
    : [
        { value: 'A' as PaperTradingBookId, label: 'A 账本 · AI 动作驱动', meta: '' },
        { value: 'B' as PaperTradingBookId, label: 'B 账本 · 价格触发', meta: '' },
        { value: 'C' as PaperTradingBookId, label: 'C 账本 · 首选回踩', meta: '' },
        { value: 'E' as PaperTradingBookId, label: 'E 账本 · 首选动态', meta: '' },
      ]);

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-5 p-4 sm:p-6">
      <PageHeader
        title="模拟盘"
        description="A 盘只执行明确开仓和获批条件单，暂时观望时不下单。B 跟踪价格区间。C、E 仅模拟报告首选，分别测试回踩与动态入场，不提交真实委托。"
        actions={
          <>
            <Badge variant={market?.isLive ? 'success' : 'warning'}>
              {market?.isLive ? <Activity className="mr-1 h-3 w-3" /> : <Clock3 className="mr-1 h-3 w-3" />}
              {market?.label || '--'}
            </Badge>
            <span className="text-xs text-secondary-text">更新于 {lastUpdated || '--'}</span>
            <Button variant="secondary" size="sm" onClick={() => { void loadAccount(); void loadIndex(); void loadSlow(); }}>
              <RefreshCw className="h-3.5 w-3.5" />
              刷新
            </Button>
          </>
        }
      />

      {error ? <ApiErrorAlert error={error} /> : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs<PaperTradingBookId>
          items={bookTabs}
          value={book}
          onChange={setBook}
          variant="segmented"
          ariaLabel="切换模拟盘账本"
          className="max-w-full overflow-x-auto whitespace-nowrap"
        />
        <div className="flex items-center gap-2 text-xs text-secondary-text">
          <Badge variant="history">每 {POLL_FAST_MS / 1000} 秒刷新行情</Badge>
          <span>{overview?.settlement?.message || '--'}</span>
        </div>
      </div>

      {overview && !overview.enabled ? (
        <InlineAlert variant="warning" title="模拟盘未启用" message={overview.message} />
      ) : null}

      {overview && overview.enabled && !overview.available ? (
        <InlineAlert
          variant="info"
          title="账本尚无结算数据"
          message={overview.message}
          action={
            <Button
              variant="secondary"
              size="sm"
              isLoading={settling}
              loadingText="结算中…"
              onClick={() => void handleSettle()}
            >
              立即执行首次结算
            </Button>
          }
        />
      ) : null}

      {settleNotice ? (
        <InlineAlert variant={settleNotice.variant} title="结算结果" message={settleNotice.text} />
      ) : null}

      <div className="grid grid-cols-2 gap-4 rounded-xl border border-border bg-card p-4 tabular-nums sm:grid-cols-3 xl:grid-cols-6">
        <Metric
          label={estimateActive ? `总资产（${estimateLabel}）` : '总资产（收盘结算）'}
          value={loading && displayEquity == null ? '--' : `¥ ${fmtMoney(displayEquity)}`}
          hint={
            estimateActive
              ? `${estimateLabel}不写入账本${overview?.asOf ? ` · 结算日 ${overview.asOf}` : ''}`
              : `结算日 ${overview?.asOf || '--'}`
          }
        />
        <Metric
          label="区间收益"
          value={displayTodayReturn == null ? '--' : `¥ ${fmtMoney(displayTodayReturn)}`}
          hint={
            overview?.account?.returnBaseAsOf
              ? `较 ${overview.account.returnBaseAsOf} 结算 · ${fmtPct(displayTodayPct)}`
              : `较本金 · ${fmtPct(displayTodayPct)}`
          }
          tone={displayTodayPct}
        />
        <Metric
          label="累计收益"
          value={fmtPct(displayTotalReturnPct)}
          hint={
            account
              ? `¥ ${fmtMoney(displayTotalReturn)} / 本金 ¥ ${fmtMoney(account.initialCash)}${estimateActive ? ` · ${estimateLabel}` : ''}`
              : '--'
          }
          tone={displayTotalReturnPct}
        />
        <Metric
          label="超额收益"
          value={fmtPct(displayExcessPct)}
          hint={
            account?.benchmarkReturnPct != null
              ? `基准 ${fmtPct(account.benchmarkReturnPct)}${estimateActive ? ` · ${estimateShort}估算` : ''}`
              : '基准数据待生成'
          }
          tone={displayExcessPct}
        />
        <Metric label="最大回撤" value={fmtPct(account?.maxDrawdownPct)} hint="按收盘净值峰谷计算" />
        <Metric
          label="仓位"
          value={fmtPct(displayWeightPct)}
          hint={
            account
              ? `现金 ¥ ${fmtMoney(account.cash)} · ${estimateActive ? estimateLabel : '结算口径'}`
              : '--'
          }
        />
      </div>

      {!!overview?.executionHistory?.length && (
        <section aria-label="开仓复盘" className="border-y border-border py-3 text-[13px]">
          <div className="mb-1 flex flex-wrap items-baseline justify-between gap-1">
            <h3 className="font-semibold">开仓复盘</h3>
            <span className="text-xs text-secondary-text">{featured ? '首选实验独立定价，触发后仍需通过风控' : '按原版计划核对'}</span>
          </div>
          {overview.executionHistory.map((day, index) => (
            <details key={day.day} open={index === 0} className="border-t border-border/50 first-of-type:border-0">
              <summary className="cursor-pointer py-2 tabular-nums">
                {day.day}
                <span className="ml-4 text-secondary-text">
                  {day.details.length} 个标的{day.triggered != null && ` · ${day.triggered} 个触发`} · {day.filled} 个成交
                  {!!day.skipped.length && ` · ${day.skipped.length} 项跳过`}
                </span>
              </summary>
              <ul className="space-y-1 pb-2 pl-4 leading-6">
                {day.details.map(row => (
                  <li className="flex gap-4" key={row.symbol}>
                    <strong className="tabular-nums">{row.symbol}</strong><span>{row.reason}</span>
                  </li>
                ))}
                {day.skipped.map((reason, i) => <li className="text-secondary-text" key={i}>跳过 · {reason}</li>)}
                {!day.details.length && !day.skipped.length && <li>本次没有可供核对的{featured ? '首选' : '有效计划'}。</li>}
              </ul>
            </details>
          ))}
        </section>
      )}

      <details className="rounded-xl border border-border bg-card px-4 py-3">
        <summary className="cursor-pointer text-[13px] font-medium">
          风控设置
          <span className={cn('ml-3 text-xs font-normal', risk?.triggered ? 'text-warning' : 'text-secondary-text')}>
            {!risk ? '暂无风控数据' : risk.triggered ? (featured ? '已触发：停止开仓，继续止损' : '已触发：停止开仓，忽略止损') : `当前回撤 ${fmtPct(risk.currentDrawdownPct)} · ${risk.maxDrawdownPct ? `阈值 ${risk.maxDrawdownPct}%` : '未设回撤阈值'}`}
          </span>
        </summary>
        <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-4">
            <Input
              label="单票仓位硬上限（%）"
              hint="0 = 不限制；计划给的仓位会被截断到这个值"
              type="number"
              min={0}
              max={100}
              step={1}
              value={riskCap}
              onChange={(event) => setRiskCap(event.target.value)}
              className="w-44"
            />
            <Input
              label="组合最大回撤阈值（%）"
              hint="0 = 关闭，超过阈值停止开仓"
              type="number"
              min={0}
              max={100}
              step={1}
              value={riskDrawdown}
              onChange={(event) => setRiskDrawdown(event.target.value)}
              className="w-44"
            />
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              isLoading={savingRisk}
              loadingText="保存中…"
              onClick={() => void handleSaveRisk()}
            >
              保存
            </Button>
          </div>
        </div>
        <p className="mt-2 text-[11px] text-muted-text">
          C、E 最多持有 3 只，单股上限 15%，单笔计划风险上限 0.5%。回撤触发后 A、B 暂停止损，C、E 仍执行 1.5 ATR 止损和次日收盘退出。参数写入服务器 .env，下次结算生效。
        </p>
      </details>

      {riskNotice ? (
        <InlineAlert variant={riskNotice.variant} title="风控参数" message={riskNotice.text} />
      ) : null}

      <section className="rounded-xl border border-border bg-card p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-1">
            {(indexDashboard?.indices || []).map((item) => (
              <IndexTicker
                key={item.code}
                index={item}
                active={item.code === selectedIndex}
                onSelect={() => setSelectedIndex(item.code)}
              />
            ))}
            {!indexDashboard ? <span className="text-xs text-muted-text">正在获取指数行情…</span> : null}
          </div>
          <Tabs<IndexChartMode>
            items={[
              { value: 'intraday', label: '分时' },
              { value: 'daily', label: '日 K' },
            ]}
            value={indexMode}
            onChange={setIndexMode}
            variant="segmented"
            ariaLabel="切换指数图表周期"
          />
        </div>

        <IndexChart index={activeIndex} mode={indexMode} />

        <p className="mt-2 text-[11px] text-muted-text">
          {activeIndex
            ? `${activeIndex.intraday.date} ${indexMode === 'intraday' ? '分时' : '日 K'} · 行情时间 ${
                market?.asOf ? fmtTime(market.asOf) : '--'
              }${activeIndex.intraday.stale || activeIndex.realtimeStale ? ' · 缓存数据' : ''}`
            : '分时与日线来自公开行情源，仅用于展示。'}
        </p>
        {indexDashboard?.errors?.length ? (
          <p className="mt-1 flex items-center gap-1.5 text-[11px] text-warning">
            <CircleAlert className="h-3 w-3" />
            {indexDashboard.errors.join('；')}
          </p>
        ) : null}
      </section>

      <SectionCard
        title="净值曲线 vs 基准"
        subtitle="NAV"
        description="官方净值每日收盘后结算；图中为累计收益率，基准取自账本记录的指数净值。"
      >
        <NavChart nav={nav} />
      </SectionCard>

      <SectionCard title="持仓" subtitle="Positions" description="现价在盘中取实时行情，收盘后取最新收盘报价；仓位按总资产计算。">
        {positions?.settledMismatch ? (
          <p className="mb-2 text-[11px] text-warning">
            持仓重算市值（{fmtMoney(positions.settledMarketValue)}）与净值行记录的市值（
            {fmtMoney(positions.navMarketValue)}）不一致，账本可能被外部写入。
          </p>
        ) : null}
        <PositionsTable positions={positions} />
      </SectionCard>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <SectionCard title="成交台账" subtitle="Trades">
          <TradesTable trades={trades} />
        </SectionCard>
        <SectionCard title="决策台账" subtitle="Decisions">
          <DecisionsTable decisions={decisions} />
        </SectionCard>
      </div>

      <p className="text-[11px] leading-5 text-muted-text">
        风险提示：模拟盘数据仅用于策略研究与过程展示，不构成任何投资建议。成交按 T+1、手续费、印花税与触价规则在收盘后回放生成，
        盘中展示的资产为估值，不会写入账本。
      </p>
    </div>
  );
};

export default PaperTradingPage;
