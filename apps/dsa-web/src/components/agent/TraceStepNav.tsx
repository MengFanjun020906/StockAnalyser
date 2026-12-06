import React from 'react';
import { AlertTriangle, Check, Circle, Loader2 } from 'lucide-react';
import { cn } from '../../utils/cn';

export type TraceStepStatus = 'pending' | 'active' | 'done' | 'error';

export type TraceNavStep = {
  key: string;
  label: string;
  title: string;
  status: TraceStepStatus;
  meta?: string;
};

type TraceStepNavProps = {
  steps: TraceNavStep[];
  activeKey: string;
  onSelect: (key: string) => void;
};

const StatusIcon: React.FC<{ status: TraceStepStatus }> = ({ status }) => {
  if (status === 'done') return <Check className="h-3 w-3" />;
  if (status === 'active') return <Loader2 className="h-3 w-3 animate-spin" />;
  if (status === 'error') return <AlertTriangle className="h-3 w-3" />;
  return <Circle className="h-2 w-2" />;
};

const statusClass = (status: TraceStepStatus): string => {
  if (status === 'done') return 'border-success/30 bg-success/10 text-success';
  if (status === 'active') return 'border-primary/40 bg-primary-soft text-primary-text';
  if (status === 'error') return 'border-danger/30 bg-danger/10 text-danger';
  return 'border-border bg-muted text-muted-text';
};

export const TraceStepNav: React.FC<TraceStepNavProps> = ({ steps, activeKey, onSelect }) => (
  <nav className="h-fit rounded-xl border border-border bg-card p-1.5 lg:sticky lg:top-4" aria-label="Trace 步骤导航">
    <ol className="space-y-0.5">
      {steps.map((step) => {
        const isActive = activeKey === step.key;
        return (
          <li key={step.key}>
            <button
              type="button"
              onClick={() => onSelect(step.key)}
              className={cn(
                'flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition-colors',
                isActive ? 'bg-muted' : 'hover:bg-muted/60',
              )}
              aria-current={isActive ? 'step' : undefined}
            >
              <span className={cn('inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full border', statusClass(step.status))}>
                <StatusIcon status={step.status} />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1.5">
                  <span className={cn('font-mono text-[10px] font-medium', isActive ? 'text-primary-text' : 'text-muted-text')}>{step.label}</span>
                  {step.meta ? <span className="truncate text-[10px] text-muted-text">{step.meta}</span> : null}
                </span>
                <span className={cn('block truncate text-[13px]', isActive ? 'font-medium text-foreground' : 'text-secondary-text')}>{step.title}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  </nav>
);
