import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { Activity, Boxes, CandlestickChart, Database, RefreshCw, ScanLine, Search, TrendingUp } from 'lucide-react';
import { kronosApi, type KronosAnalyzeResponse, type KronosPatternInstance, type KronosStatusResponse } from '../api/kronos';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError } from '../api/error';
import { ApiErrorAlert, Badge, Button, EmptyState, Field, FIELD_INPUT_CLASS, InlineAlert, KeyValueList, PageHeader, StatCard } from '../components/common';
import { buildKronosChartOption } from './kronosChartOption';

function fmtPct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  const sign = Number(value) > 0 ? '+' : '';
  return `${sign}${Number(value).toFixed(2)}%`;
}

function fmtNum(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return Number(value).toFixed(2);
}

function confidencePct(value?: number | null): string {
  if (value == null || !Number.isFinite(Number(value))) return '--';
  return `${Math.round(Number(value) * 100)}%`;
}

function biasLabel(value?: string): string {
  if (value === 'bullish') return '偏多';
  if (value === 'bearish') return '偏空';
  if (value === 'neutral') return '中性';
  return value || '--';
}

function biasTone(value?: string): React.ComponentProps<typeof Badge>['variant'] {
  if (value === 'bullish') return 'success';
  if (value === 'bearish') return 'danger';
  if (value === 'neutral') return 'default';
  return 'warning';
}

function patternTone(value?: string): React.ComponentProps<typeof Badge>['variant'] {
  if (value === 'bullish') return 'success';
  if (value === 'bearish') return 'danger';
  return 'info';
}

function statusLabel(value?: string): string {
  const labels: Record<string, string> = {
    ok: '已完成',
    unavailable: '未启用',
    insufficient_data: '样本不足',
    unsupported_market: '市场不支持',
    unsupported_frequency: '周期不支持',
    error: '失败',
  };
  return labels[value || ''] || value || '--';
}

function statusTone(value?: string): React.ComponentProps<typeof Badge>['variant'] {
  if (value === 'ok') return 'success';
  if (value === 'unavailable' || value === 'insufficient_data') return 'warning';
  if (value === 'error' || value === 'unsupported_market' || value === 'unsupported_frequency') return 'danger';
  return 'default';
}

const KronosKlineChart: React.FC<{ data: KronosAnalyzeResponse | null }> = ({ data }) => {
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!ref.current || !data || !data.bars.length) return undefined;
    const chart = echarts.init(ref.current);
    try {
      chart.setOption(buildKronosChartOption(data));
    } catch (error) {
      console.error('Kronos chart render failed:', error);
      chart.dispose();
      return undefined;
    }
    const resize = () => chart.resize();
    window.addEventListener('resize', resize);
    return () => {
      window.removeEventListener('resize', resize);
      chart.dispose();
    };
  }, [data]);

  if (!data || !data.bars.length) {
    return (
      <EmptyState
        title="暂无 K 线结果"
        description="运行一次 Kronos 分析后展示日线、预测线和形态红框。"
        icon={<CandlestickChart className="h-7 w-7" />}
        className="min-h-[420px] rounded-xl border border-dashed border-border"
      />
    );
  }

  return <div className="rounded-xl border border-border bg-card p-2"><div ref={ref} className="h-[460px] w-full" data-testid="kronos-kline-chart" /></div>;
};

const PatternTable: React.FC<{ patterns: KronosPatternInstance[] }> = ({ patterns }) => {
  if (!patterns.length) {
    return (
      <EmptyState
        title="未识别到形态实例"
        description="当前样本没有形成可标注的 Kronos 形态区间。"
        icon={<ScanLine className="h-7 w-7" />}
        className="py-8"
      />
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="ds-table min-w-[880px]">
        <thead>
          <tr>
            <th>形态</th>
            <th>方向</th>
            <th className="ds-table-num">置信度</th>
            <th>区间</th>
            <th className="ds-table-num">价格框</th>
            <th>摘要</th>
          </tr>
        </thead>
        <tbody>
          {patterns.map((pattern) => (
            <tr key={pattern.patternId}>
              <td className="font-medium text-foreground">{pattern.label || pattern.patternType}</td>
              <td><Badge variant={patternTone(pattern.direction)}>{biasLabel(pattern.direction)}</Badge></td>
              <td className="ds-table-num">{confidencePct(pattern.confidence)}</td>
              <td className="whitespace-nowrap">{pattern.startTime} 至 {pattern.endTime}</td>
              <td className="ds-table-num">{fmtNum(pattern.priceLow)} / {fmtNum(pattern.priceHigh)}</td>
              <td>{pattern.summary || '--'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
};

const DataQualityPanel: React.FC<{ data: KronosAnalyzeResponse | null; status: KronosStatusResponse | null }> = ({ data, status }) => {
  const flags = data?.dataQuality?.flags || [];
  const warnings = data?.dataQuality?.warnings || [];
  return (
    <section className="rounded-xl border border-border bg-card p-5">
      <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-foreground">
        <Database className="h-3.5 w-3.5 text-primary-text" />
        数据与模型状态
      </h3>
      <KeyValueList
        className="mt-2"
        items={[
          { label: '模型', value: <span className="font-normal">{status?.modelName || '--'}</span> },
          { label: '权重', value: status?.enabled ? '已启用' : '未启用', tone: status?.enabled ? 'success' : 'warning' },
          { label: '样本', value: `${data?.dataQuality?.barCount ?? '--'} / ${data?.dataQuality?.requiredBars ?? '--'}` },
          { label: '来源', value: <span className="font-normal">{data?.dataQuality?.source || '--'}</span> },
        ]}
      />
      {flags.length || warnings.length ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
          {flags.map((flag) => <Badge key={flag} variant="warning">{flag}</Badge>)}
          {warnings.slice(0, 2).map((warning) => <span key={warning} className="text-xs text-secondary-text">{warning}</span>)}
        </div>
      ) : null}
    </section>
  );
};

const KronosPage: React.FC = () => {
  const [stockCode, setStockCode] = useState('600519');
  const [lookback, setLookback] = useState(160);
  const [predLen, setPredLen] = useState(10);
  const [fallbackToNetwork, setFallbackToNetwork] = useState(true);
  const [status, setStatus] = useState<KronosStatusResponse | null>(null);
  const [result, setResult] = useState<KronosAnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ParsedApiError | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await kronosApi.getStatus());
    } catch (err) {
      setError(getParsedApiError(err));
    }
  }, []);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  const runAnalysis = useCallback(async () => {
    const code = stockCode.trim();
    if (!code) return;
    setLoading(true);
    setError(null);
    try {
      const data = await kronosApi.analyze({
        stockCode: code,
        lookback,
        predLen,
        fallbackToNetwork,
      });
      setResult(data);
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setLoading(false);
    }
  }, [fallbackToNetwork, lookback, predLen, stockCode]);

  const metrics = useMemo(() => {
    const summary = result?.forecastSummary || {};
    const signal = result?.signal || {};
    return [
      { label: '预期收益', value: fmtPct(summary.expectedReturnPct), hint: `预测终值 ${fmtNum(summary.finalClose)}`, icon: <TrendingUp className="h-4 w-4" />, tone: Number(summary.expectedReturnPct) > 0 ? 'success' as const : 'danger' as const },
      { label: '方向', value: biasLabel(signal.bias), hint: `置信度 ${confidencePct(signal.confidence)}`, icon: <Activity className="h-4 w-4" />, tone: signal.bias === 'bullish' ? 'success' as const : signal.bias === 'bearish' ? 'danger' as const : 'default' as const },
      { label: '盈亏比', value: summary.riskReward != null ? Number(summary.riskReward).toFixed(2) : '--', hint: `最大上行 ${fmtPct(summary.maxUpsidePct)}`, icon: <Boxes className="h-4 w-4" />, tone: 'primary' as const },
      { label: '形态数', value: String(result?.patternInstances?.length ?? 0), hint: result?.asOf ? `截至 ${result.asOf}` : '等待分析', icon: <ScanLine className="h-4 w-4" />, tone: 'default' as const },
    ];
  }, [result]);

  return (
    <div className="ds-page space-y-5">
      <PageHeader
        eyebrow="Kronos · A股日线"
        title="K线形态识别"
        description="用 Kronos 模型预测未来走势，并在日线上标注识别出的形态区间。"
        actions={(
          <>
            <Badge variant={status?.enabled ? 'success' : 'warning'}>{status?.enabled ? '模型已启用' : '模型未启用'}</Badge>
            <Badge variant={status?.repoAvailable ? 'success' : 'warning'}>{status?.repoAvailable ? 'Kronos仓库可用' : 'Kronos仓库未找到'}</Badge>
            <Button variant="secondary" size="sm" onClick={() => void loadStatus()}>
              <RefreshCw className="h-3.5 w-3.5" />
              刷新
            </Button>
          </>
        )}
      />

      {error ? <ApiErrorAlert error={error} onDismiss={() => setError(null)} /> : null}

      <section className="rounded-xl border border-border bg-card p-4">
        <div className="grid gap-3 md:grid-cols-[minmax(160px,1fr)_120px_120px_auto_auto] md:items-end">
          <Field label="股票代码" htmlFor="kronos-stock-code">
            <input
              id="kronos-stock-code"
              className={FIELD_INPUT_CLASS}
              value={stockCode}
              onChange={(event) => setStockCode(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') void runAnalysis(); }}
              placeholder="600519"
            />
          </Field>
          <Field label="Lookback" htmlFor="kronos-lookback">
            <input
              id="kronos-lookback"
              className={FIELD_INPUT_CLASS}
              type="number"
              min={30}
              max={512}
              value={lookback}
              onChange={(event) => setLookback(Math.max(30, Number(event.target.value) || 30))}
            />
          </Field>
          <Field label="预测天数" htmlFor="kronos-pred-len">
            <input
              id="kronos-pred-len"
              className={FIELD_INPUT_CLASS}
              type="number"
              min={1}
              max={60}
              value={predLen}
              onChange={(event) => setPredLen(Math.max(1, Number(event.target.value) || 1))}
            />
          </Field>
          <label className="flex h-9 items-center gap-2 rounded-lg border border-border px-3 text-[13px] text-secondary-text">
            <input
              type="checkbox"
              className="h-4 w-4 accent-[hsl(var(--primary))]"
              checked={fallbackToNetwork}
              onChange={(event) => setFallbackToNetwork(event.target.checked)}
            />
            网络补数
          </label>
          <Button onClick={() => void runAnalysis()} isLoading={loading} loadingText="分析中" size="md">
            <Search className="h-4 w-4" />
            分析
          </Button>
        </div>
      </section>

      {result ? (
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={statusTone(result.status)}>{statusLabel(result.status)}</Badge>
          {result.signal?.bias ? <Badge variant={biasTone(result.signal.bias)}>{biasLabel(result.signal.bias)}</Badge> : null}
          {result.reason ? <span className="text-[13px] text-secondary-text">{result.reason}</span> : null}
        </div>
      ) : null}

      {result?.status === 'unavailable' ? (
        <InlineAlert variant="warning" message="KRONOS_ENABLED 当前为 false，页面会保留状态但不触发模型推理。" />
      ) : null}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {metrics.map((metric) => (
          <StatCard key={metric.label} label={metric.label} value={<span className="tabular-nums">{metric.value}</span>} hint={metric.hint} icon={metric.icon} tone={metric.tone} />
        ))}
      </div>

      <KronosKlineChart data={result} />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <section className="min-w-0 rounded-xl border border-border bg-card">
          <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3">
            <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-foreground">
              <ScanLine className="h-3.5 w-3.5 text-primary-text" />
              形态实例
            </h3>
            <span className="font-mono text-[11px] text-muted-text">Seed gate: backtest_pending</span>
          </div>
          <PatternTable patterns={result?.patternInstances ?? []} />
        </section>
        <div className="space-y-4">
          <DataQualityPanel data={result} status={status} />
          <section className="rounded-xl border border-border bg-card p-5">
            <h3 className="text-[13px] font-semibold text-foreground">来源链</h3>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {(result?.sourceChain || []).length ? (
                result?.sourceChain?.map((item) => <Badge key={item} variant="history">{item}</Badge>)
              ) : (
                <span className="text-[13px] text-muted-text">--</span>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
};

export default KronosPage;
