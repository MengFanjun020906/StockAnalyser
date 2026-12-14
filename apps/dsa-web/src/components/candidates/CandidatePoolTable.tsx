import React from 'react';
import { ChevronRight } from 'lucide-react';
import type { CandidateDecisionTone } from './CandidateDecisionTable';
import { cn } from '../../utils/cn';

export type CandidatePoolRow = {
  id: string;
  code: string;
  name: string;
  market?: string;
  score?: number | null;
  action: {
    label: string;
    tone: CandidateDecisionTone;
    strength?: string;
    reason: string;
  };
  sources: string[];
  experts: string[];
  dimensions: string[];
  reason: string;
  lifecycle: string;
  occurrence: string;
  validUntil?: string;
  badges: Array<{ label: string; tone: CandidateDecisionTone }>;
  metrics: string[];
  evidence: Array<{ label: string; detail: string; tone: CandidateDecisionTone }>;
  risks: string[];
  note: string;
};

type CandidatePoolTableProps = {
  rows: CandidatePoolRow[];
  selectedId?: string;
  onSelect: (row: CandidatePoolRow) => void;
  toolbar?: React.ReactNode;
};

const actionStyles: Record<CandidateDecisionTone, string> = {
  success: 'border-success/25 bg-success/10 text-success',
  info: 'border-primary/25 bg-primary-soft text-primary-text',
  warning: 'border-warning/25 bg-warning/10 text-warning',
  danger: 'border-danger/25 bg-danger/10 text-danger',
  history: 'border-border bg-muted text-secondary-text',
  default: 'border-border bg-muted text-secondary-text',
};

const lifecycleStyles: Record<string, string> = {
  new: 'border-primary/25 bg-primary-soft text-primary-text',
  active: 'border-success/25 bg-success/10 text-success',
  watching: 'border-warning/25 bg-warning/10 text-warning',
  decayed: 'border-warning/25 bg-warning/5 text-warning',
  removed: 'border-danger/25 bg-danger/5 text-danger',
};

const scoreColor = (value?: number | null): string => {
  if (value == null) return 'text-muted-text';
  if (value >= 80) return 'text-primary-text';
  if (value >= 60) return 'text-success';
  if (value >= 40) return 'text-warning';
  return 'text-danger';
};

const formatScore = (value?: number | null): string => {
  if (value == null || Number.isNaN(Number(value))) return '--';
  return Number(value).toFixed(1);
};

const scoreWidth = (value?: number | null): string => {
  if (value == null) return '0%';
  return Math.max(0, Math.min(100, Number(value))) + '%';
};

const unique = (values: string[]): string[] => Array.from(new Set(values.filter(Boolean)));

export const CandidatePoolTable: React.FC<CandidatePoolTableProps> = ({ rows, selectedId, onSelect, toolbar }) => {
  return (
    <section className="overflow-hidden rounded-xl border border-border bg-card">
      <h2 className="sr-only">候选入池榜</h2>

      {toolbar ? <div className="border-b border-border px-3 py-3">{toolbar}</div> : null}

      <div className="max-h-[max(280px,calc(100dvh-280px))] overflow-auto">
        <table className="w-full border-collapse text-left max-lg:[&_tr>:nth-child(n+4):not(:last-child)]:hidden lg:min-w-[1040px]">
          <thead className="sticky top-0 z-10 bg-background">
            <tr className="border-b border-border text-[11px] uppercase tracking-[0.06em] text-muted-text">
              <th className="px-3 py-2.5 font-medium lg:w-[190px]">代码 / 名称</th>
              <th className="w-20 px-1 py-2.5 font-medium lg:w-[104px]">动作</th>
              <th className="w-14 px-1 py-2.5 font-medium lg:w-[122px]">评分</th>
              <th className="w-[210px] px-2 py-2.5 font-medium">来源 / 专家</th>
              <th className="px-2 py-2.5 font-medium">入池理由</th>
              <th className="w-[92px] px-2 py-2.5 font-medium">生命周期</th>
              <th className="w-[132px] px-2 py-2.5 font-medium">出现 / 有效期</th>
              <th className="w-[34px] px-2 py-2.5" />
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const sources = unique([...row.experts, ...row.sources]);
              const visibleSources = sources.slice(0, 2);
              const hiddenSources = Math.max(0, sources.length - visibleSources.length);
              const isSelected = selectedId === row.id;
              return (
                <tr
                  key={row.id}
                  className={cn(
                    'cursor-pointer border-b border-border transition-colors hover:bg-foreground/[0.025]',
                    isSelected && 'bg-primary-soft/60 hover:bg-primary-soft/60',
                  )}
                  onClick={() => onSelect(row)}
                >
                  <td className="px-3 py-3 align-top">
                    <div className="flex flex-col gap-0.5">
                      <span className="font-mono text-[11px] font-medium text-muted-text">{row.code}</span>
                      <button type="button" className="text-left text-sm font-medium text-foreground hover:text-primary-text">{row.name || row.code}</button>
                      <span className="hidden text-[11px] text-muted-text lg:block">{row.market || 'A 股'}</span>
                      <span className="line-clamp-2 text-xs leading-5 text-secondary-text [overflow-wrap:anywhere] lg:hidden">{row.reason}</span>
                    </div>
                  </td>
                  <td className="px-2 py-3 align-top">
                    <span className={cn('inline-flex items-center whitespace-nowrap rounded-md border px-2 py-0.5 text-[11px] font-semibold', actionStyles[row.action.tone])}>
                      {row.action.label}
                    </span>
                    {row.action.strength ? <div className="mt-1 text-[10px] text-muted-text">强度 {row.action.strength}</div> : null}
                  </td>
                  <td className="px-2 py-3 align-top">
                    <div className="flex items-baseline gap-1.5">
                      <span className={cn('font-mono text-base font-semibold tabular-nums', scoreColor(row.score))}>{formatScore(row.score)}</span>
                      <span className="hidden text-[10px] text-muted-text lg:inline">分</span>
                    </div>
                    <div className="mt-1 hidden h-1 w-14 overflow-hidden rounded-full bg-muted lg:block">
                      <div className="h-full rounded-full bg-primary/70" style={{ width: scoreWidth(row.score) }} />
                    </div>
                  </td>
                  <td className="px-2 py-3 align-top">
                    <div className="flex max-w-[200px] flex-wrap gap-1">
                      {visibleSources.map((source) => (
                        <span key={source} className="inline-flex max-w-full items-center truncate rounded border border-border bg-muted px-1.5 py-0.5 text-[10px] text-secondary-text">
                          {source}
                        </span>
                      ))}
                      {hiddenSources ? <span className="rounded border border-border bg-muted px-1.5 py-0.5 text-[10px] text-muted-text">+{hiddenSources}</span> : null}
                      {!sources.length ? <span className="text-[10px] text-muted-text">--</span> : null}
                    </div>
                    {row.dimensions.length ? <div className="mt-1 text-[10px] text-muted-text">{row.dimensions.slice(0, 3).join(' · ')}</div> : null}
                  </td>
                  <td className="px-2 py-3 align-top">
                    <p className="line-clamp-2 max-w-[360px] text-xs leading-5 text-secondary-text">{row.reason || '暂无入池理由'}</p>
                    {row.badges.length ? (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {row.badges.slice(0, 3).map((badge) => (
                          <span key={badge.label} className={cn('rounded border px-1.5 py-0.5 text-[9px]', actionStyles[badge.tone])}>{badge.label}</span>
                        ))}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-2 py-3 align-top">
                    <span className={cn('inline-flex whitespace-nowrap rounded border px-1.5 py-0.5 text-[10px]', lifecycleStyles[row.lifecycle] || lifecycleStyles.new)}>
                      {row.lifecycle}
                    </span>
                  </td>
                  <td className="px-2 py-3 align-top text-[10px] leading-5 text-muted-text">
                    <div>{row.occurrence}</div>
                    <div className="truncate">{row.validUntil ? '有效至 ' + row.validUntil : '--'}</div>
                  </td>
                  <td className="px-2 py-3 align-middle text-muted-text">
                    <ChevronRight className="h-4 w-4" />
                  </td>
                </tr>
              );
            })}
            {!rows.length ? (
              <tr>
                <td colSpan={8} className="px-4 py-14 text-center text-sm text-muted-text">
                  当前筛选下没有候选，试试切换筛选或清空搜索。
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </section>
  );
};
