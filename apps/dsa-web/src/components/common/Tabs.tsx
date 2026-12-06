import type React from 'react';
import { cn } from '../../utils/cn';

export type TabItem<T extends string> = {
  value: T;
  label: React.ReactNode;
  /** Optional count or short hint rendered after the label. */
  meta?: React.ReactNode;
};

interface TabsProps<T extends string> {
  items: TabItem<T>[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
  /** `underline` for page-level sections, `segmented` for compact toggles. */
  variant?: 'underline' | 'segmented';
  ariaLabel?: string;
}

export function Tabs<T extends string>({
  items,
  value,
  onChange,
  className = '',
  variant = 'underline',
  ariaLabel,
}: TabsProps<T>) {
  if (variant === 'segmented') {
    return (
      <div
        role="tablist"
        aria-label={ariaLabel}
        className={cn('inline-flex items-center gap-0.5 rounded-lg border border-border bg-muted p-0.5', className)}
      >
        {items.map((item) => {
          const active = item.value === value;
          return (
            <button
              key={item.value}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => onChange(item.value)}
              className={cn(
                'inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium transition-colors',
                active
                  ? 'bg-card text-foreground shadow-[var(--shadow-soft-card)] ring-1 ring-border'
                  : 'text-secondary-text hover:text-foreground',
              )}
            >
              {item.label}
              {item.meta != null ? <span className="text-muted-text">{item.meta}</span> : null}
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <div role="tablist" aria-label={ariaLabel} className={cn('flex items-center gap-5 border-b border-border', className)}>
      {items.map((item) => {
        const active = item.value === value;
        return (
          <button
            key={item.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(item.value)}
            className={cn(
              '-mb-px inline-flex h-9 items-center gap-1.5 border-b-2 text-[13px] font-medium transition-colors',
              active
                ? 'border-primary text-foreground'
                : 'border-transparent text-secondary-text hover:text-foreground',
            )}
          >
            {item.label}
            {item.meta != null ? (
              <span
                className={cn(
                  'rounded-full px-1.5 text-[11px] leading-4',
                  active ? 'bg-primary-soft text-primary-text' : 'bg-muted text-muted-text',
                )}
              >
                {item.meta}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
