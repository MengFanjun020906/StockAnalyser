import React from 'react';
import { AlertTriangle, ArrowRight, CheckCircle2, ShieldAlert, Target } from 'lucide-react';
import type { AgentTraceRunResponse } from '../../api/agent';
import { cn } from '../../utils/cn';

type TraceStatus = 'idle' | 'running' | 'done' | 'error';
type VerdictJumpTarget = 'chain' | 'score' | 'report' | 'observability';

type TraceVerdictPanelProps = {
  result: AgentTraceRunResponse;
  traceStatus: TraceStatus;
  planner: Record<string, unknown> | null;
  debate: Record<string, unknown> | null;
  compositeVerdict: Record<string, unknown> | null;
  riskPayload: Record<string, unknown> | null;
  l1Narrative: string;
  decisionNarrative: string;
  riskNarrative: string;
  failedToolCount: number;
  routeLabel?: string;
  /** Lets evidence rows jump to the matching page tab. */
  onOpenTab?: (tab: VerdictJumpTarget) => void;
};

const asRecord = (value: unknown): Record<string, unknown> | null => (
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null
);

const toStringList = (value: unknown): string[] => (
  Array.isArray(value) ? value.map((item) => String(item)).filter(Boolean) : []
);

const toFiniteNumber = (value: unknown): number | null => {
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
};

const formatCount = (value: unknown): string => {
  const num = Number(value);
  if (!Number.isFinite(num)) return '--';
  return num.toLocaleString(undefined, { maximumFractionDigits: 0 });
};

const ACTION_LABELS: Record<string, string> = {
  buy: '买入',
  add: '加仓',
  hold: '持有',
  reduce: '减仓',
  sell: '卖出',
  wait: '等待',
  monitor: '观察',
  reject: '回避',
  avoid: '回避',
  insufficient: '证据不足',
  insufficient_data: '证据不足',
};

const actionLabel = (value: string): string => {
  if (!value) return '--';
  const key = value.trim().toLowerCase();
  return ACTION_LABELS[key] ? ACTION_LABELS[key] + ' · ' + value : value;
};

const STATUS_STYLES: Record<string, string> = {
  success: 'border-success/25 bg-success/10 text-success',
  error: 'border-danger/25 bg-danger/10 text-danger',
  running: 'border-warning/25 bg-warning/10 text-warning',
  default: 'border-border bg-muted text-secondary-text',
};

const TONE_TEXT = {
  success: 'text-success',
  danger: 'text-danger',
  info: 'text-foreground',
} as const;

export const TraceVerdictPanel: React.FC<TraceVerdictPanelProps> = ({
  result,
  traceStatus,
  planner,
  debate,
  compositeVerdict,
  riskPayload,
  l1Narrative,
  decisionNarrative,
  riskNarrative,
  failedToolCount,
  routeLabel,
  onOpenTab,
}) => {
  const judge = asRecord(debate?.judge_decision) || {};
  const gate = asRecord(riskPayload?.risk_gate) || {};
  const composite = asRecord(compositeVerdict?.composite_verdict) || {};
  const tradePlan = asRecord(riskPayload?.trade_plan) || {};
  const planAction = String(tradePlan.action || '');
  const reviewTriggers = toStringList(tradePlan.review_triggers);
  const entryLow = toFiniteNumber(tradePlan.entry_zone_low);
  const entryHigh = toFiniteNumber(tradePlan.entry_zone_high);
  const stopLoss = toFiniteNumber(tradePlan.stop_loss_price);
  const takeProfit = toFiniteNumber(tradePlan.take_profit_price);
  const targetPosition = toFiniteNumber(tradePlan.target_position_pct);
  const fmtPlanNumber = (value: number | null): string => (value != null ? value.toFixed(2) : '--');

  const action = String(judge.final_action || gate.allowed_action || (result.success ? 'done' : '--'));
  const actionKey = action.trim().toLowerCase();
  const actionTone: keyof typeof TONE_TEXT = ['buy', 'add'].includes(actionKey)
    ? 'success'
    : ['reduce', 'sell', 'reject', 'avoid'].includes(actionKey)
      ? 'danger'
      : 'info';
  const gateStatus = String(gate.status || (riskPayload?.status === 'failed' ? 'failed' : '--'));
  const blockedReasons = toStringList(gate.blocked_reasons);
  const riskControls = toStringList(judge.risk_controls);
  const failedChecks = toFiniteNumber(gate.failed_check_count);
  const score = toFiniteNumber(composite.score);
  const scaleMax = toFiniteNumber(composite.scale_max);
  const statusKey = traceStatus === 'done' && result.success
    ? 'success'
    : traceStatus === 'error' || result.success === false
      ? 'error'
      : traceStatus === 'running'
        ? 'running'
        : 'default';
  const statusText = traceStatus === 'running' ? '运行中' : traceStatus === 'error' || result.success === false ? '执行失败' : traceStatus === 'done' ? '执行成功' : '待运行';
  const riskItems = [
    ...blockedReasons,
    ...riskControls,
    ...(failedToolCount > 0 ? [failedToolCount + ' 个工具调用失败'] : []),
    ...(failedChecks && failedChecks > 0 ? [failedChecks + ' 条风控检查未通过'] : []),
  ];
  const ledger: Array<{ key: string; text: string; target: VerdictJumpTarget }> = [
    { key: 'L1', text: l1Narrative, target: 'chain' },
    { key: 'L2', text: '工具 ' + result.tool_calls.length + ' 次，失败 ' + failedToolCount + ' 次', target: 'chain' },
    { key: 'L4', text: 'Judge ' + actionLabel(action), target: 'chain' },
    { key: 'S4', text: score != null ? '评分 ' + score.toFixed(1) + ' / ' + (scaleMax != null ? scaleMax.toFixed(0) : '--') : '评分尚未生成', target: 'score' },
    { key: 'L5', text: riskNarrative, target: 'chain' },
  ];
  const stats = [
    { label: '步骤', value: formatCount(result.total_steps) },
    { label: 'Token', value: formatCount(result.total_tokens) },
    { label: '工具调用', value: String(result.tool_calls.length) },
    { label: '失败', value: String(failedToolCount), tone: failedToolCount ? 'text-danger' : 'text-success' },
  ];

  return (
    <div className="space-y-4">
      {/* Headline verdict */}
      <section className="rounded-xl border border-border bg-card p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="label-uppercase">Judge 动作</span>
              <span className={cn('inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px]', STATUS_STYLES[statusKey])}>
                {statusKey === 'success' ? <CheckCircle2 className="h-3 w-3" /> : null}
                {statusKey === 'error' ? <AlertTriangle className="h-3 w-3" /> : null}
                {statusText}
              </span>
            </div>
            <div className={cn('mt-2 text-2xl font-semibold tracking-tight', TONE_TEXT[actionTone])}>{actionLabel(action)}</div>
            <p className="mt-2 max-w-3xl text-[13px] leading-6 text-secondary-text">{decisionNarrative}</p>
            <div className="mt-3 flex flex-wrap gap-1.5 text-[11px] text-secondary-text">
              {routeLabel ? <span className="rounded-full border border-border bg-muted px-2 py-0.5">{routeLabel}</span> : null}
              <span className="rounded-full border border-border bg-muted px-2 py-0.5">风控 {gateStatus}</span>
              {planner?.intent ? (
                <span className="rounded-full border border-border bg-muted px-2 py-0.5">意图 {String(planner.intent)}</span>
              ) : null}
            </div>
          </div>
          {score != null ? (
            <button
              type="button"
              onClick={() => onOpenTab?.('score')}
              className="shrink-0 rounded-lg border border-border bg-background px-4 py-3 text-right transition-colors hover:border-foreground/20"
            >
              <div className="font-mono text-3xl font-semibold tabular-nums text-foreground">{score.toFixed(1)}</div>
              <div className="mt-0.5 text-[11px] text-muted-text">S4 / {scaleMax != null ? scaleMax.toFixed(0) : '--'}</div>
            </button>
          ) : null}
        </div>
        <dl className="mt-5 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-border bg-border sm:grid-cols-4">
          {stats.map((stat) => (
            <div key={stat.label} className="bg-card px-3 py-2.5">
              <dt className="text-[11px] text-muted-text">{stat.label}</dt>
              <dd className={cn('mt-0.5 font-mono text-sm tabular-nums text-foreground', stat.tone)}>{stat.value}</dd>
            </div>
          ))}
        </dl>
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Execution plan */}
        <section className="rounded-xl border border-border bg-card p-5">
          <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-foreground">
            <Target className="h-3.5 w-3.5 text-primary-text" />
            执行方案
          </h3>
          {planAction ? (
            <div className="mt-3 space-y-3">
              <div className="flex items-center justify-between gap-2 text-[13px]">
                <span className="text-secondary-text">当前动作</span>
                <span className={cn('font-medium', TONE_TEXT[actionTone])}>{actionLabel(planAction)}</span>
              </div>
              {planAction === 'wait' || planAction === 'monitor' ? (
                <p className="text-xs leading-5 text-secondary-text">当前没有有效入场区，等待触发条件；不要在观察阶段追价。</p>
              ) : (
                <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-[13px]">
                  <div className="flex justify-between gap-2"><dt className="text-muted-text">入场区</dt><dd className="font-mono tabular-nums text-foreground">{fmtPlanNumber(entryLow)} – {fmtPlanNumber(entryHigh)}</dd></div>
                  <div className="flex justify-between gap-2"><dt className="text-muted-text">止损</dt><dd className="font-mono tabular-nums text-foreground">{fmtPlanNumber(stopLoss)}</dd></div>
                  <div className="flex justify-between gap-2"><dt className="text-muted-text">目标</dt><dd className="font-mono tabular-nums text-foreground">{fmtPlanNumber(takeProfit)}</dd></div>
                  <div className="flex justify-between gap-2"><dt className="text-muted-text">仓位</dt><dd className="font-mono tabular-nums text-foreground">{targetPosition != null ? targetPosition.toFixed(1) + '%' : '--'}</dd></div>
                </dl>
              )}
              {reviewTriggers.length ? (
                <ul className="space-y-1 border-t border-border/70 pt-2">
                  {reviewTriggers.slice(0, 3).map((trigger, index) => (
                    <li key={trigger + index} className="text-xs leading-5 text-muted-text">· {trigger}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : (
            <p className="mt-3 text-xs text-muted-text">尚未生成执行方案。</p>
          )}
        </section>

        {/* Risks */}
        <section className="rounded-xl border border-border bg-card p-5">
          <h3 className="flex items-center gap-1.5 text-[13px] font-semibold text-foreground">
            <ShieldAlert className="h-3.5 w-3.5 text-warning" />
            风险与限制
          </h3>
          <div className="mt-3 space-y-1.5">
            {riskItems.length ? riskItems.slice(0, 6).map((item, index) => (
              <div key={item + index} className="flex items-start gap-2 rounded-lg bg-warning/8 px-3 py-2 text-xs leading-5 text-warning">
                <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                <span>{item}</span>
              </div>
            )) : (
              <p className="text-xs text-muted-text">未发现硬阻断，仍需结合仓位约束。</p>
            )}
          </div>
        </section>
      </div>

      {/* Evidence ledger */}
      <section className="rounded-xl border border-border bg-card">
        <h3 className="border-b border-border px-5 py-3 text-[13px] font-semibold text-foreground">证据账本</h3>
        <ul className="divide-y divide-border/70">
          {ledger.map((row) => (
            <li key={row.key}>
              <button
                type="button"
                onClick={() => onOpenTab?.(row.target)}
                className="group flex w-full items-start gap-3 px-5 py-2.5 text-left transition-colors hover:bg-foreground/[0.025]"
              >
                <span className="mt-0.5 w-6 shrink-0 font-mono text-[11px] font-medium text-primary-text">{row.key}</span>
                <span className="min-w-0 flex-1 text-[13px] leading-6 text-secondary-text">{row.text}</span>
                <ArrowRight className="mt-1.5 h-3.5 w-3.5 shrink-0 text-muted-text opacity-0 transition-opacity group-hover:opacity-100" />
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
};
