import React from 'react';
import { AlertTriangle, ArrowRight, ShieldAlert, Target } from 'lucide-react';
import { traceActionLabel as actionLabel } from '../../utils/traceAction';
import type { AgentTraceRunResponse } from '../../api/agent';
import { cn } from '../../utils/cn';

type TraceStatus = 'idle' | 'running' | 'done' | 'error';
type VerdictJumpTarget = 'chain' | 'score' | 'report' | 'observability';

type TraceVerdictPanelProps = {
  result: AgentTraceRunResponse;
  traceStatus: TraceStatus;
  debate: Record<string, unknown> | null;
  compositeVerdict: Record<string, unknown> | null;
  riskPayload: Record<string, unknown> | null;
  l1Narrative: string;
  riskNarrative: string;
  failedToolCount: number;
  routeLabel?: string;
  /** Lets evidence rows jump to the matching page tab. */
  onOpenTab?: (tab: VerdictJumpTarget, step?: string) => void;
};

const asRecord = (value: unknown): Record<string, unknown> | null => (
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null
);

const toStringList = (value: unknown): string[] => (
  Array.isArray(value) ? value.map((item) => String(item)).filter(Boolean) : []
);

const toFiniteNumber = (value: unknown): number | null => {
  if (value == null || typeof value === 'boolean' || String(value).trim() === '') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
};

const GATE_LABELS: Record<string, string> = {
  passed: '风控通过', blocked: '风控阻断', downgraded: '风控已降级', failed: '风控校验失败',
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
  debate,
  compositeVerdict,
  riskPayload,
  l1Narrative,
  riskNarrative,
  failedToolCount,
  routeLabel,
  onOpenTab,
}) => {
  const judge = debate?.success === false ? {} : asRecord(debate?.judge_decision) || {};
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

  const action = String(gate.allowed_action || judge.final_action || '暂无明确判断');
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
  const quality = asRecord(result.report_quality)?.status;
  const warning = quality === 'target_mismatch' ? '报告标的不一致'
    : quality === 'fallback' ? '降级报告'
      : traceStatus === 'error' ? '分析未完成' : '';
  const originalAction = String(gate.original_action || judge.final_action || '');
  const summary = originalAction && gate.allowed_action && originalAction !== action
    ? `风控将原判断「${actionLabel(originalAction)}」调整为「${actionLabel(action)}」。`
    : String(judge.decision_summary || judge.reason || '');
  const riskItems = [
    ...blockedReasons,
    ...riskControls,
    ...(failedToolCount > 0 ? [failedToolCount + ' 个工具调用失败'] : []),
    ...(failedChecks && failedChecks > 0 ? [failedChecks + ' 条风控检查未通过'] : []),
  ];
  const ledger: Array<{ key: string; text: string; target: VerdictJumpTarget }> = [
    { key: 'L1', text: l1Narrative, target: 'chain' },
    { key: 'L2', text: '工具 ' + result.tool_calls.length + ' 次，失败 ' + failedToolCount + ' 次', target: 'chain' },
    { key: 'L4', text: originalAction ? '研究判断：' + actionLabel(originalAction) : '暂无独立裁决', target: 'chain' },
    { key: 'S4', text: score != null ? '评分 ' + score.toFixed(1) + ' / ' + (scaleMax != null ? scaleMax.toFixed(0) : '--') : '评分尚未生成', target: 'score' },
    { key: 'L5', text: riskNarrative, target: 'chain' },
  ];

  return (
    <div className="space-y-4">
      {/* Headline verdict */}
      <section className="rounded-xl border border-border bg-card p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-secondary-text">{gate.allowed_action ? '风控后判断' : '研究判断'}</span>
              {warning ? <span className={cn('rounded-full border px-2 py-0.5 text-xs', STATUS_STYLES.error)}>{warning}</span> : null}
            </div>
            <div className={cn('mt-2 text-2xl font-semibold tracking-tight', TONE_TEXT[actionTone])}>{actionLabel(action)}</div>
            {summary ? <p className="mt-2 max-w-3xl text-sm leading-6 text-secondary-text">{summary}</p> : null}
            <div className="mt-3 flex flex-wrap gap-1.5 text-[11px] text-secondary-text">
              {routeLabel ? <span className="rounded-full border border-border bg-muted px-2 py-0.5">{routeLabel}</span> : null}
              <span className={cn('rounded-full border px-2 py-0.5', gateStatus === 'passed' ? STATUS_STYLES.success : gateStatus === '--' ? STATUS_STYLES.default : STATUS_STYLES.running)}>
                {GATE_LABELS[gateStatus] ?? (gateStatus === '--' ? '暂无风控结果' : `风控：${gateStatus}`)}
              </span>
            </div>
          </div>
          {score != null ? (
            <button
              type="button"
              onClick={() => onOpenTab?.('score')}
              className="flex shrink-0 items-center justify-between gap-2 rounded-lg border border-border bg-background px-4 py-3 text-right transition-colors hover:border-primary/50 sm:flex-col sm:items-end"
            >
              <div className="font-mono text-3xl font-semibold tabular-nums text-foreground">{score.toFixed(1)}</div>
              <div className="text-xs text-muted-text">综合评分{scaleMax != null ? ` / ${scaleMax.toFixed(0)}` : ''}</div>
            </button>
          ) : null}
        </div>
        {result.content && onOpenTab ? (
          <button type="button" onClick={() => onOpenTab('report')} className="mt-4 inline-flex items-center gap-2 text-[13px] font-medium text-primary-text hover:underline">
            阅读完整报告 <ArrowRight className="h-4 w-4" />
          </button>
        ) : null}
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
              <p className="text-xs text-muted-text">{gateStatus === 'passed' ? '未发现硬阻断，仍需结合仓位约束。' : '暂无详细风险说明，请核对风控结果与原始证据。'}</p>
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
                onClick={() => onOpenTab?.(row.target, row.target === 'chain' ? row.key : undefined)}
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
