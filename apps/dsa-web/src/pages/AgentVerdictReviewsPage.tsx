import type React from 'react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Activity, BarChart3, Database, Filter, GitBranch, RefreshCw, Search } from 'lucide-react';
import { agentVerdictReviewsApi, type VerdictReviewBuildResult, type VerdictReviewResponse, type VerdictReviewRow } from '../api/agentVerdictReviews';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError } from '../api/error';
import {
  ApiErrorAlert,
  AppPage,
  Badge,
  Button,
  Card,
  EmptyState,
  Field,
  InlineAlert,
  Input,
  Loading,
  PageHeader,
  Select,
  StatCard,
  Tooltip,
} from '../components/common';
import { cn } from '../utils/cn';

type ChainFilter = '' | 'stock_selection' | 'single_stock_analysis';

const reviewLabels = ['', 'hit', 'missed_up', 'avoided_down', 'wrong_direction', 'no_edge', 'neutral_ok', 'insufficient_data'];

const chainLabels: Record<string, string> = {
  stock_selection: '选股链路',
  single_stock_analysis: '单股链路',
};

const labelText: Record<string, string> = {
  hit: '命中',
  missed_up: '错过上涨',
  missedUp: '错过上涨',
  avoided_down: '避开下跌',
  avoidedDown: '避开下跌',
  wrong_direction: '方向错误',
  wrongDirection: '方向错误',
  no_edge: '无明显优势',
  noEdge: '无明显优势',
  neutral_ok: '中性',
  neutralOk: '中性',
  insufficient_data: '数据不足',
  insufficientData: '数据不足',
  unclassified: '未分类',
};

const canonicalReviewLabel: Record<string, string> = {
  missedUp: 'missed_up',
  avoidedDown: 'avoided_down',
  wrongDirection: 'wrong_direction',
  noEdge: 'no_edge',
  neutralOk: 'neutral_ok',
  insufficientData: 'insufficient_data',
};

function fmtPct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  const sign = Number(value) > 0 ? '+' : '';
  return `${sign}${Number(value).toFixed(2)}%`;
}

/** Share-style percentage, without the signed-return prefix. */
function fmtRatePct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return `${Number(value).toFixed(2)}%`;
}

function labelVariant(label?: string): React.ComponentProps<typeof Badge>['variant'] {
  const key = canonicalReviewLabel[label || ''] || label;
  if (key === 'hit' || key === 'avoided_down' || key === 'neutral_ok') return 'success';
  if (key === 'missed_up' || key === 'wrong_direction') return 'danger';
  if (key === 'insufficient_data') return 'warning';
  return 'default';
}

function chainVariant(chain?: string): React.ComponentProps<typeof Badge>['variant'] {
  return chain === 'stock_selection' ? 'info' : 'history';
}

function preferredWindow(row: VerdictReviewRow) {
  return row.windows?.['30'] || row.windows?.['7'] || Object.values(row.windows || {}).find((item) => item?.evalStatus === 'completed') || {};
}

function countValue(counts: Record<string, number> | undefined, ...keys: string[]): number {
  if (!counts) return 0;
  for (const key of keys) {
    const value = counts[key];
    if (typeof value === 'number') return value;
  }
  return 0;
}

const regimeLabels: Record<string, string> = {
  trending_up: '上行趋势',
  bull_volatile: '高波动上涨',
  trending_down: '下行趋势',
  range_bound: '震荡市',
  high_volatility: '高波动',
  risk_off: '避险',
  panic: '恐慌',
  unknown: '未知',
};

const actionLabels: Record<string, string> = {
  open: '开仓',
  buy: '买入',
  add: '加仓',
  hold: '持有',
  watch: '观察',
  wait: '等待',
  reduce: '减仓',
  sell: '卖出',
  close: '清仓',
  avoid: '回避',
};

const decisionLabels: Record<string, string> = {
  pass: '通过',
  accepted: '接受',
  downgrade: '降级',
  downgraded: '降级',
  block: '阻断',
  blocked: '阻断',
  reject: '拒绝',
  rejected: '拒绝',
  buy: '买入',
  hold: '持有',
  sell: '卖出',
  watchlist_scan: '观察池扫描',
  planning_execute: '计划执行',
};

const evalStatusLabels: Record<string, string> = {
  completed: '已完成',
  pending: '待评估',
  insufficient: '数据不足',
  insufficient_data: '数据不足',
  error: '评估异常',
  unknown: '未知',
};

type StatusBreakdown = {
  completed: number;
  pending: number;
  insufficient: number;
  failed: number;
  other: number;
  /** Average future return over completed windows only. */
  avgCompletedReturnPct: number | null;
};

/**
 * Derives per-status sample counts and a completed-only average return.
 *
 * The API summary averages every numeric `future_return_pct`, which includes
 * windows that are still pending or short of forward bars. Immature samples must
 * not move the headline return, so the page recomputes it from completed windows.
 */
function summarizeStatuses(rows: VerdictReviewRow[]): StatusBreakdown {
  const breakdown: StatusBreakdown = {
    completed: 0,
    pending: 0,
    insufficient: 0,
    failed: 0,
    other: 0,
    avgCompletedReturnPct: null,
  };
  let sum = 0;
  let counted = 0;
  for (const row of rows) {
    const status = String(preferredWindow(row).evalStatus || 'pending');
    if (status === 'completed') {
      breakdown.completed += 1;
      const value = Number(preferredWindow(row).futureReturnPct);
      if (Number.isFinite(value)) {
        sum += value;
        counted += 1;
      }
    } else if (status === 'pending') {
      breakdown.pending += 1;
    } else if (status === 'insufficient' || status === 'insufficient_data') {
      breakdown.insufficient += 1;
    } else if (status === 'error') {
      breakdown.failed += 1;
    } else {
      breakdown.other += 1;
    }
  }
  breakdown.avgCompletedReturnPct = counted ? sum / counted : null;
  return breakdown;
}

const localizeEnum = (value: string | null | undefined, labels: Record<string, string>): string | null | undefined => (
  value ? labels[value] || value : value
);

const LabelDistribution: React.FC<{ counts?: Record<string, number> }> = ({ counts = {} }) => {
  const rows = Object.entries(counts)
    .filter(([, count]) => Number(count) > 0)
    .sort((a, b) => Number(b[1]) - Number(a[1]));
  if (!rows.length) return null;
  const max = Math.max(...rows.map(([, count]) => Number(count) || 0), 1);
  return (
    <Card
      title="标签分布"
      subtitle="复盘口径"
      className="self-start"
      padding="md"
    >
      <div className="space-y-2.5">
        {rows.map(([label, count]) => (
          <div key={label} className="grid grid-cols-[80px_1fr_32px] items-center gap-3">
            <span className="truncate text-[12px] text-secondary-text">
              {labelText[label] || labelText[canonicalReviewLabel[label]] || label}
            </span>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-primary/70"
                style={{ width: `${Math.max(6, (Number(count) / max) * 100)}%` }}
              />
            </div>
            <span className="text-right text-[12px] tabular-nums text-foreground">{count}</span>
          </div>
        ))}
      </div>
    </Card>
  );
};

const ReviewTable: React.FC<{ rows: VerdictReviewRow[] }> = ({ rows }) => (
  <Card padding="none" className="overflow-hidden">
    <div className="overflow-x-auto">
      <table className="ds-table min-w-full">
        <thead>
          <tr>
            <th>日期</th>
            <th>链路</th>
            <th>标的</th>
            <th>动作</th>
            <th>标签</th>
            <th className="ds-table-num">后验收益</th>
            <th>追踪</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const window = preferredWindow(row);
            const returnPct = window.futureReturnPct;
            const numericPct = Number(returnPct);
            return (
              <tr key={`${row.traceId}-${row.symbol}-${row.chainType}`}>
                <td className="whitespace-nowrap">{row.decisionDate || '--'}</td>
                <td className="whitespace-nowrap">
                  <Badge variant={chainVariant(row.chainType)}>{chainLabels[row.chainType || ''] || row.chainType || '--'}</Badge>
                </td>
                <td>
                  <div className="font-medium text-foreground">{row.symbol || '--'}</div>
                  <div className="text-[11px] text-muted-text">
                    {row.name || regimeLabels[row.regime || ''] || row.regime || '--'}
                  </div>
                </td>
                <td>
                  <div className="text-foreground">{localizeEnum(row.symbolAction || row.finalAction, actionLabels) || '--'}</div>
                  <div className="text-[11px] text-muted-text">
                    {row.operationAdvice || localizeEnum(row.primaryPlanVerdict, decisionLabels) || localizeEnum(row.decisionType, decisionLabels) || '--'}
                  </div>
                </td>
                <td className="whitespace-nowrap">
                  <Badge variant={labelVariant(row.reviewLabel)}>{labelText[row.reviewLabel || ''] || row.reviewLabel || '--'}</Badge>
                </td>
                <td className="ds-table-num whitespace-nowrap">
                  <span
                    className={cn(
                      'font-semibold tabular-nums',
                      numericPct > 0 ? 'text-danger' : numericPct < 0 ? 'text-success' : 'text-secondary-text',
                    )}
                  >
                    {fmtPct(returnPct)}
                  </span>
                  <div className="text-[11px] font-normal text-muted-text">
                    {localizeEnum(window.evalStatus, evalStatusLabels) || '未知'}
                  </div>
                </td>
                <td className="max-w-[200px]">
                  <Tooltip content={row.traceId || row.traceDir || '无追踪号'} side="top">
                    <span className="block truncate font-mono text-[11px] text-muted-text">
                      {row.traceId || '--'}
                    </span>
                  </Tooltip>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  </Card>
);

const AgentVerdictReviewsPage: React.FC = () => {
  const [data, setData] = useState<VerdictReviewResponse | null>(null);
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const [rebuilding, setRebuilding] = useState(false);
  const [buildResult, setBuildResult] = useState<VerdictReviewBuildResult | null>(null);
  const [chainType, setChainType] = useState<ChainFilter>('');
  const [reviewLabel, setReviewLabel] = useState('');
  const [symbol, setSymbol] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await agentVerdictReviewsApi.list({
        chainType: chainType || undefined,
        reviewLabel: reviewLabel || undefined,
        symbol: symbol.trim() || undefined,
        limit: 300,
      });
      setData(result);
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setLoading(false);
    }
  }, [chainType, reviewLabel, symbol]);

  const rebuildData = useCallback(async () => {
    setRebuilding(true);
    setError(null);
    try {
      const result = await agentVerdictReviewsApi.rebuild({ windows: '7,30', limit: 300 });
      setBuildResult(result);
      await loadData();
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setRebuilding(false);
    }
  }, [loadData]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const summary = data?.summary || {};
  const rows = useMemo(() => data?.items ?? [], [data]);
  const statusBreakdown = useMemo(() => summarizeStatuses(rows), [rows]);
  const busy = loading || rebuilding;
  const showInitialLoading = loading && !data;
  const evalWindowsLabel = (buildResult?.evalWindows ?? []).join(' / ') || '7 / 30';

  return (
    <AppPage>
      <div className="flex flex-col gap-5">
        <PageHeader
          title="Agent 后验复盘"
          description="扫描历史 Agent Trace 与本地 StockDaily，回看 7 / 30 个交易日后给每条决策打标签：命中、错过上涨、避开下跌、方向错误或数据不足。样本只来自本地，不重跑 Agent、不拉外网行情，复盘结果也不回灌线上决策。"
          actions={
            <>
              <Button
                variant="secondary"
                size="md"
                onClick={() => void loadData()}
                disabled={busy}
                isLoading={loading}
                loadingText="刷新中"
              >
                <RefreshCw className="h-4 w-4" />
                刷新
              </Button>
              <Button
                variant="primary"
                size="md"
                onClick={() => void rebuildData()}
                disabled={busy}
                isLoading={rebuilding}
                loadingText="重建中"
              >
                <Database className="h-4 w-4" />
                重建样本
              </Button>
            </>
          }
        />

        <Card padding="md">
          <div className="grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.2fr)_auto] md:items-end">
            <Field label="链路" htmlFor="verdict-chain-filter">
              <Select
                id="verdict-chain-filter"
                placeholder=""
                value={chainType}
                onChange={(value) => setChainType(value as ChainFilter)}
                options={[
                  { value: '', label: '全部链路' },
                  { value: 'stock_selection', label: '选股链路' },
                  { value: 'single_stock_analysis', label: '单股链路' },
                ]}
              />
            </Field>
            <Field label="标签" htmlFor="verdict-label-filter">
              <Select
                id="verdict-label-filter"
                placeholder=""
                value={reviewLabel}
                onChange={setReviewLabel}
                options={reviewLabels.map((item) => ({
                  value: item,
                  label: item ? (labelText[item] || item) : '全部标签',
                }))}
              />
            </Field>
            <Field label="股票代码" htmlFor="verdict-symbol-filter">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-text" />
                <Input
                  id="verdict-symbol-filter"
                  className="pl-8"
                  value={symbol}
                  onChange={(event) => setSymbol(event.target.value)}
                  placeholder="600519"
                />
              </div>
            </Field>
            <Button variant="primary" size="md" onClick={() => void loadData()} disabled={busy}>
              <Filter className="h-4 w-4" />
              筛选
            </Button>
          </div>
        </Card>

        {error ? <ApiErrorAlert error={error} /> : null}
        {buildResult ? (
          <InlineAlert
            variant="success"
            title="复盘样本已重建"
            message={
              <>
                扫描 {buildResult.traceCount ?? 0} 个本地 Trace，输出 {buildResult.reviewCount ?? 0} 条样本，跳过 {buildResult.skipped ?? 0} 个，已完成窗口 {summary.completedCount ?? 0} 条，评估窗口 {evalWindowsLabel} 日。
                <br />
                本次只读取本地 Trace 和本地行情，未重跑 Agent、未拉取外网行情。
              </>
            }
          />
        ) : null}

        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            label="样本数"
            value={String(summary.total ?? data?.total ?? 0)}
            hint={data?.exists ? 'verdict_review.jsonl' : '文件未生成'}
            icon={<Database className="h-4 w-4" />}
          />
          <StatCard
            label="窗口完成率"
            value={fmtRatePct(summary.completionRatePct)}
            hint={`${statusBreakdown.completed} 条已完成 · 窗口 ${evalWindowsLabel} 日`}
            icon={<Activity className="h-4 w-4" />}
            tone="primary"
          />
          <StatCard
            label="平均后验收益"
            value={fmtPct(statusBreakdown.avgCompletedReturnPct)}
            hint={`仅统计已完成窗口（${statusBreakdown.completed} 条）`}
            icon={<BarChart3 className="h-4 w-4" />}
          />
          <StatCard
            label="链路覆盖"
            value={`${countValue(summary.chainCounts, 'stock_selection', 'stockSelection')}/${countValue(summary.chainCounts, 'single_stock_analysis', 'singleStockAnalysis')}`}
            hint="选股 / 单股"
            icon={<GitBranch className="h-4 w-4" />}
          />
        </div>

        <p className="-mt-2 text-[11px] leading-5 text-muted-text">
          评估窗口：{evalWindowsLabel} 个交易日，收益优先取 30 日、其次 7 日。待评估（pending）与数据不足（insufficient_data）的样本不计入平均后验收益，只计入样本数。
        </p>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-border bg-card px-3.5 py-2.5 text-[12px]">
          <span className="font-medium text-foreground">窗口状态</span>
          <span className="text-secondary-text">已完成 <span className="font-medium tabular-nums text-success">{statusBreakdown.completed}</span></span>
          <span className="text-secondary-text">待评估 <span className="font-medium tabular-nums text-foreground">{statusBreakdown.pending}</span></span>
          <span className="text-secondary-text">数据不足 <span className="font-medium tabular-nums text-warning">{statusBreakdown.insufficient}</span></span>
          <span className="text-secondary-text">评估异常 <span className="font-medium tabular-nums text-danger">{statusBreakdown.failed}</span></span>
          {statusBreakdown.other > 0 ? (
            <span className="text-secondary-text">其它 <span className="font-medium tabular-nums">{statusBreakdown.other}</span></span>
          ) : null}
          <span className="ml-auto text-[11px] text-muted-text">统计口径为当前展示样本</span>
        </div>

        <div className="grid gap-4 lg:grid-cols-[300px_minmax(0,1fr)] lg:items-start">
          <LabelDistribution counts={summary.labelCounts} />
          {showInitialLoading ? (
            <Card padding="none">
              <Loading label="正在读取复盘样本…" />
            </Card>
          ) : rows.length ? (
            <ReviewTable rows={rows} />
          ) : (
            <Card padding="none">
              <EmptyState
                title="还没有可展示的复盘样本"
                description="先运行 scripts/build_agent_verdict_reviews.py 生成 data/agent_reviews/verdict_review.jsonl，或调整筛选条件。"
                icon={<Database className="h-7 w-7" />}
              />
            </Card>
          )}
        </div>
      </div>
    </AppPage>
  );
};

export default AgentVerdictReviewsPage;
