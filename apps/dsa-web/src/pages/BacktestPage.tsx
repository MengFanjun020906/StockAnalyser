import type React from 'react';
import { useState, useEffect, useCallback } from 'react';
import { Check, Minus, X } from 'lucide-react';
import { backtestApi } from '../api/backtest';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError } from '../api/error';
import { ApiErrorAlert, Badge, Button, EmptyState, FIELD_INPUT_CLASS, Loading, Pagination, Tooltip } from '../components/common';
import { cn } from '../utils/cn';
import type {
  BacktestResultItem,
  BacktestRunResponse,
  PerformanceMetrics,
} from '../types/backtest';

const TOGGLE_CHIP_CLASS =
  'inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-lg border px-3 text-[13px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60';

// ============ Helpers ============

function pct(value?: number | null): string {
  if (value == null) return '--';
  return `${value.toFixed(1)}%`;
}

function outcomeBadge(outcome?: string) {
  if (!outcome) return <Badge variant="default">--</Badge>;
  switch (outcome) {
    case 'win':
      return <Badge variant="success">WIN</Badge>;
    case 'loss':
      return <Badge variant="danger">LOSS</Badge>;
    case 'neutral':
      return <Badge variant="warning">NEUTRAL</Badge>;
    default:
      return <Badge variant="default">{outcome}</Badge>;
  }
}

function statusBadge(status: string) {
  switch (status) {
    case 'completed':
      return <Badge variant="success">completed</Badge>;
    case 'insufficient':
    case 'insufficient_data':
      return <Badge variant="warning">insufficient</Badge>;
    case 'error':
      return <Badge variant="danger">error</Badge>;
    default:
      return <Badge variant="default">{status}</Badge>;
  }
}

function actualMovementBadge(movement?: string | null) {
  switch (movement) {
    case 'up':
      return <Badge variant="success">UP</Badge>;
    case 'down':
      return <Badge variant="danger">DOWN</Badge>;
    case 'flat':
      return <Badge variant="warning">FLAT</Badge>;
    default:
      return <Badge variant="default">--</Badge>;
  }
}

const BOOL_CHIP_CLASS = 'inline-flex h-6 w-6 items-center justify-center rounded-full border';

function boolIcon(value?: boolean | null) {
  if (value === true) {
    return (
      <span className={cn(BOOL_CHIP_CLASS, 'border-success/25 bg-success/10 text-success')} aria-label="yes">
        <Check className="h-3.5 w-3.5" />
      </span>
    );
  }

  if (value === false) {
    return (
      <span className={cn(BOOL_CHIP_CLASS, 'border-danger/25 bg-danger/10 text-danger')} aria-label="no">
        <X className="h-3.5 w-3.5" />
      </span>
    );
  }

  return (
    <span className={cn(BOOL_CHIP_CLASS, 'border-border bg-muted text-muted-text')} aria-label="unknown">
      <Minus className="h-3.5 w-3.5" />
    </span>
  );
}

// ============ Metric Row ============

const MetricRow: React.FC<{ label: string; value: string; accent?: boolean }> = ({ label, value, accent }) => (
  <div className="flex items-center justify-between gap-3 py-1.5 text-[13px]">
    <span className="text-secondary-text">{label}</span>
    <span className={cn('font-mono tabular-nums', accent ? 'font-semibold text-foreground' : 'text-secondary-text')}>{value}</span>
  </div>
);

// ============ Performance Card ============

const PerformanceCard: React.FC<{ metrics: PerformanceMetrics; title: string }> = ({ metrics, title }) => (
  <section className="rounded-xl border border-border bg-card p-4">
    <span className="label-uppercase">{title}</span>
    <div className="mt-2 divide-y divide-border/60">
      <MetricRow label="Direction Accuracy" value={pct(metrics.directionAccuracyPct)} accent />
      <MetricRow label="Win Rate" value={pct(metrics.winRatePct)} accent />
      <MetricRow label="Avg Sim. Return" value={pct(metrics.avgSimulatedReturnPct)} />
      <MetricRow label="Avg Stock Return" value={pct(metrics.avgStockReturnPct)} />
      <MetricRow label="SL Trigger Rate" value={pct(metrics.stopLossTriggerRate)} />
      <MetricRow label="TP Trigger Rate" value={pct(metrics.takeProfitTriggerRate)} />
      <MetricRow label="Avg Days to Hit" value={metrics.avgDaysToFirstHit != null ? metrics.avgDaysToFirstHit.toFixed(1) : '--'} />
    </div>
    <div className="mt-3 space-y-1.5 border-t border-border pt-3 text-xs">
      <div className="flex items-center justify-between">
        <span className="text-muted-text">Evaluations</span>
        <span className="font-mono text-secondary-text">
          {Number(metrics.completedCount)} / {Number(metrics.totalEvaluations)}
        </span>
      </div>
      <div className="flex items-center justify-between">
        <span className="text-muted-text">W / L / N</span>
        <span className="font-mono">
          <span className="text-success">{metrics.winCount}</span>
          {' / '}
          <span className="text-danger">{metrics.lossCount}</span>
          {' / '}
          <span className="text-warning">{metrics.neutralCount}</span>
        </span>
      </div>
    </div>
  </section>
);

// ============ Run Summary ============

const RunSummary: React.FC<{ data: BacktestRunResponse }> = ({ data }) => (
  <div className="flex flex-wrap gap-x-5 gap-y-1 rounded-lg border border-border bg-muted/50 px-3 py-2 text-xs text-secondary-text">
    <span>Processed: <span className="font-mono font-medium text-foreground">{data.processed}</span></span>
    <span>Saved: <span className="font-mono font-medium text-primary-text">{data.saved}</span></span>
    <span>Completed: <span className="font-mono font-medium text-success">{data.completed}</span></span>
    <span>Insufficient: <span className="font-mono font-medium text-warning">{data.insufficient}</span></span>
    {data.errors > 0 && (
      <span>Errors: <span className="font-mono font-medium text-danger">{data.errors}</span></span>
    )}
  </div>
);

// ============ Main Page ============

const BacktestPage: React.FC = () => {
  // Set page title
  useEffect(() => {
    document.title = '策略回测 - StockAnalyser';
  }, []);

  // Input state
  const [codeFilter, setCodeFilter] = useState('');
  const [analysisDateFrom, setAnalysisDateFrom] = useState('');
  const [analysisDateTo, setAnalysisDateTo] = useState('');
  const [evalDays, setEvalDays] = useState('');
  const [forceRerun, setForceRerun] = useState(false);
  const [isRunning, setIsRunning] = useState(false);
  const [runResult, setRunResult] = useState<BacktestRunResponse | null>(null);
  const [runError, setRunError] = useState<ParsedApiError | null>(null);
  const [pageError, setPageError] = useState<ParsedApiError | null>(null);

  // Results state
  const [results, setResults] = useState<BacktestResultItem[]>([]);
  const [totalResults, setTotalResults] = useState(0);
  const [currentPage, setCurrentPage] = useState(1);
  const [isLoadingResults, setIsLoadingResults] = useState(false);
  const pageSize = 20;

  // Performance state
  const [overallPerf, setOverallPerf] = useState<PerformanceMetrics | null>(null);
  const [stockPerf, setStockPerf] = useState<PerformanceMetrics | null>(null);
  const [isLoadingPerf, setIsLoadingPerf] = useState(false);
  const effectiveWindowDays = evalDays ? parseInt(evalDays, 10) : overallPerf?.evalWindowDays;
  const isNextDayValidation = effectiveWindowDays === 1;
  const showNextDayActualColumns = isNextDayValidation;

  // Fetch results
  const fetchResults = useCallback(async (
    page = 1,
    code?: string,
    windowDays?: number,
    startDate?: string,
    endDate?: string,
  ) => {
    setIsLoadingResults(true);
    try {
      const response = await backtestApi.getResults({
        code: code || undefined,
        evalWindowDays: windowDays,
        analysisDateFrom: startDate || undefined,
        analysisDateTo: endDate || undefined,
        page,
        limit: pageSize,
      });
      setResults(response.items);
      setTotalResults(response.total);
      setCurrentPage(response.page);
      setPageError(null);
    } catch (err) {
      console.error('Failed to fetch backtest results:', err);
      setPageError(getParsedApiError(err));
    } finally {
      setIsLoadingResults(false);
    }
  }, []);

  // Fetch performance
  const fetchPerformance = useCallback(async (
    code?: string,
    windowDays?: number,
    startDate?: string,
    endDate?: string,
  ) => {
    setIsLoadingPerf(true);
    try {
      const overall = await backtestApi.getOverallPerformance({
        evalWindowDays: windowDays,
        analysisDateFrom: startDate || undefined,
        analysisDateTo: endDate || undefined,
      });
      setOverallPerf(overall);

      if (code) {
        const stock = await backtestApi.getStockPerformance(code, {
          evalWindowDays: windowDays,
          analysisDateFrom: startDate || undefined,
          analysisDateTo: endDate || undefined,
        });
        setStockPerf(stock);
      } else {
        setStockPerf(null);
      }
      setPageError(null);
    } catch (err) {
      console.error('Failed to fetch performance:', err);
      setPageError(getParsedApiError(err));
    } finally {
      setIsLoadingPerf(false);
    }
  }, []);

  // Initial load — fetch performance first, then filter results by its window
  useEffect(() => {
    const init = async () => {
      // Get latest performance (unfiltered returns most recent summary)
      const overall = await backtestApi.getOverallPerformance();
      setOverallPerf(overall);
      // Use the summary's eval_window_days to filter results consistently
      const windowDays = overall?.evalWindowDays;
      if (windowDays && !evalDays) {
        setEvalDays(String(windowDays));
      }
      fetchResults(1, undefined, windowDays, undefined, undefined);
    };
    init();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Run backtest
  const handleRun = async () => {
    setIsRunning(true);
    setRunResult(null);
    setRunError(null);
    try {
      const code = codeFilter.trim() || undefined;
      const evalWindowDays = evalDays ? parseInt(evalDays, 10) : undefined;
      const response = await backtestApi.run({
        code,
        force: forceRerun || undefined,
        minAgeDays: forceRerun ? 0 : undefined,
        evalWindowDays,
      });
      setRunResult(response);
      // Refresh data with same eval_window_days
      fetchResults(1, codeFilter.trim() || undefined, evalWindowDays, analysisDateFrom, analysisDateTo);
      fetchPerformance(codeFilter.trim() || undefined, evalWindowDays, analysisDateFrom, analysisDateTo);
    } catch (err) {
      setRunError(getParsedApiError(err));
    } finally {
      setIsRunning(false);
    }
  };

  // Filter by code
  const handleFilter = () => {
    const code = codeFilter.trim() || undefined;
    const windowDays = evalDays ? parseInt(evalDays, 10) : undefined;
    setCurrentPage(1);
    fetchResults(1, code, windowDays, analysisDateFrom, analysisDateTo);
    fetchPerformance(code, windowDays, analysisDateFrom, analysisDateTo);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      handleFilter();
    }
  };

  const handleShowNextDay = () => {
    const code = codeFilter.trim() || undefined;
    setEvalDays('1');
    setCurrentPage(1);
    fetchResults(1, code, 1, analysisDateFrom, analysisDateTo);
    fetchPerformance(code, 1, analysisDateFrom, analysisDateTo);
  };

  // Pagination
  const totalPages = Math.ceil(totalResults / pageSize);
  const handlePageChange = (page: number) => {
    const windowDays = evalDays ? parseInt(evalDays, 10) : undefined;
    fetchResults(page, codeFilter.trim() || undefined, windowDays, analysisDateFrom, analysisDateTo);
  };

  return (
    <div className="space-y-4">
      {/* Filters */}
      <section className="rounded-xl border border-border bg-card p-4">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={codeFilter}
            onChange={(e) => setCodeFilter(e.target.value.toUpperCase())}
            onKeyDown={handleKeyDown}
            placeholder="Filter by stock code (leave empty for all)"
            disabled={isRunning}
            className={cn(FIELD_INPUT_CLASS, 'min-w-0 flex-[1_1_240px]')}
          />
          <Button variant="secondary" size="md" onClick={handleFilter} disabled={isLoadingResults}>
            Filter
          </Button>
          <label className="flex items-center gap-2 whitespace-nowrap text-xs text-muted-text">
            Window
            <input
              type="number"
              min={1}
              max={120}
              value={evalDays}
              onChange={(e) => setEvalDays(e.target.value)}
              placeholder="10"
              disabled={isRunning}
              className={cn(FIELD_INPUT_CLASS, 'w-20 text-center tabular-nums')}
            />
          </label>
          <label className="flex items-center gap-2 whitespace-nowrap text-xs text-muted-text">
            From
            <input
              type="date"
              aria-label="Analysis date from"
              value={analysisDateFrom}
              onChange={(e) => setAnalysisDateFrom(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isRunning}
              className={cn(FIELD_INPUT_CLASS, 'w-36 tabular-nums')}
            />
          </label>
          <label className="flex items-center gap-2 whitespace-nowrap text-xs text-muted-text">
            To
            <input
              type="date"
              aria-label="Analysis date to"
              value={analysisDateTo}
              onChange={(e) => setAnalysisDateTo(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isRunning}
              className={cn(FIELD_INPUT_CLASS, 'w-36 tabular-nums')}
            />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
          <button
            type="button"
            onClick={handleShowNextDay}
            disabled={isLoadingResults || isLoadingPerf}
            aria-pressed={isNextDayValidation}
            className={cn(
              TOGGLE_CHIP_CLASS,
              isNextDayValidation ? 'border-primary/40 bg-primary-soft text-primary-text' : 'border-border bg-card text-secondary-text hover:text-foreground',
            )}
          >
            1D Validation
          </button>
          <button
            type="button"
            onClick={() => setForceRerun(!forceRerun)}
            disabled={isRunning}
            aria-pressed={forceRerun}
            className={cn(
              TOGGLE_CHIP_CLASS,
              forceRerun ? 'border-primary/40 bg-primary-soft text-primary-text' : 'border-border bg-card text-secondary-text hover:text-foreground',
            )}
          >
            Force
          </button>
          <p className="min-w-0 flex-1 text-xs text-muted-text">
            {isNextDayValidation
              ? 'Next-day validation mode compares AI predictions with the next trading day close.'
              : 'Use window = 1 to review AI predictions against the next trading day close.'}
          </p>
          <Button size="md" onClick={handleRun} disabled={isRunning} isLoading={isRunning} loadingText="Running...">
            Run Backtest
          </Button>
        </div>
        {runResult && (
          <div className="mt-3">
            <RunSummary data={runResult} />
          </div>
        )}
        {runError && (
          <ApiErrorAlert error={runError} className="mt-3" />
        )}
      </section>

      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        {/* Performance */}
        <aside className="space-y-4">
          {isLoadingPerf ? (
            <div className="flex items-center justify-center rounded-xl border border-border bg-card py-10">
              <Loading />
            </div>
          ) : overallPerf ? (
            <PerformanceCard metrics={overallPerf} title="Overall Performance" />
          ) : (
            <EmptyState
              title="No Metrics Yet"
              description="Run a backtest to generate portfolio-level performance metrics."
              className="min-h-[12rem] border-dashed"
            />
          )}

          {stockPerf && (
            <PerformanceCard metrics={stockPerf} title={`${stockPerf.code || codeFilter}`} />
          )}
        </aside>

        {/* Results table */}
        <section className="min-w-0">
          {pageError ? (
            <ApiErrorAlert error={pageError} className="mb-3" />
          ) : null}
          {isLoadingResults ? (
            <div className="flex h-64 flex-col items-center justify-center rounded-xl border border-border bg-card">
              <Loading />
              <p className="mt-3 text-sm text-secondary-text">Loading results...</p>
            </div>
          ) : results.length === 0 ? (
            <EmptyState
              title="No Results"
              description="Run a backtest to evaluate historical analysis accuracy"
              className="border-dashed"
            />
          ) : (
            <div className="rounded-xl border border-border bg-card">
              <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border px-4 py-3">
                <div className="flex flex-wrap items-baseline gap-2">
                  <span className="text-[13px] font-semibold text-foreground">{isNextDayValidation ? 'Next-Day Validation' : 'Result Set'}</span>
                  <span className="text-xs text-muted-text">
                    {codeFilter.trim() ? `Filtered by ${codeFilter.trim()}` : 'All stocks'}
                    {evalDays ? ` · ${evalDays} day window` : ''}
                    {analysisDateFrom ? ` · from ${analysisDateFrom}` : ''}
                    {analysisDateTo ? ` · to ${analysisDateTo}` : ''}
                  </span>
                </div>
                <span className="text-[11px] text-muted-text">
                  {totalResults} result{totalResults !== 1 ? 's' : ''} total · page {currentPage} of {Math.max(totalPages, 1)}
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="ds-table min-w-[840px]">
                  <thead>
                    <tr>
                      <th>Stock</th>
                      <th>Analysis Date</th>
                      <th>AI Prediction</th>
                      <th>{showNextDayActualColumns ? 'Actual' : 'Window Return'}</th>
                      <th>{showNextDayActualColumns ? 'Accuracy' : 'Direction Match'}</th>
                      <th>Outcome</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {results.map((row) => (
                      <tr key={row.analysisHistoryId}>
                        <td>
                          <div className="flex flex-col">
                            <span className="font-mono text-xs font-medium text-foreground">{row.code}</span>
                            <span className="text-xs text-muted-text">{row.stockName || '--'}</span>
                          </div>
                        </td>
                        <td className="tabular-nums">{row.analysisDate || '--'}</td>
                        <td className="max-w-[220px] text-foreground">
                          {(row.trendPrediction || row.operationAdvice) ? (
                            <Tooltip
                              content={[row.trendPrediction, row.operationAdvice].filter(Boolean).join(' / ')}
                              focusable
                            >
                              <div className="flex flex-col gap-0.5">
                                <span className="block truncate">{row.trendPrediction || '--'}</span>
                                <span className="block truncate text-xs text-secondary-text">{row.operationAdvice || '--'}</span>
                              </div>
                            </Tooltip>
                          ) : (
                            '--'
                          )}
                        </td>
                        <td>
                          <div className="flex items-center gap-2">
                            {actualMovementBadge(row.actualMovement)}
                            <span className={cn(
                              'font-mono tabular-nums',
                              row.actualReturnPct != null
                                ? row.actualReturnPct > 0 ? 'text-success' : row.actualReturnPct < 0 ? 'text-danger' : 'text-secondary-text'
                                : 'text-muted-text',
                            )}>
                              {pct(row.actualReturnPct)}
                            </span>
                          </div>
                        </td>
                        <td>
                          <span className="flex items-center gap-2">
                            {boolIcon(row.directionCorrect)}
                            <span className="text-muted-text">{row.directionExpected || ''}</span>
                          </span>
                        </td>
                        <td>{outcomeBadge(row.outcome)}</td>
                        <td>{statusBadge(row.evalStatus)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {totalPages > 1 ? (
                <div className="border-t border-border px-4 py-3">
                  <Pagination
                    currentPage={currentPage}
                    totalPages={totalPages}
                    onPageChange={handlePageChange}
                  />
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};

export default BacktestPage;
