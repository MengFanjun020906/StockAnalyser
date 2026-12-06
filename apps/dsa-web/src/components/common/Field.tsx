import type React from 'react';
import { cn } from '../../utils/cn';

/** Shared class names for raw form controls that are not wrapped by <Input />. */
export const FIELD_INPUT_CLASS =
  'input-surface h-9 w-full rounded-lg border bg-card px-3 text-[13px] text-foreground placeholder:text-muted-text focus:outline-none disabled:cursor-not-allowed disabled:bg-muted disabled:opacity-60';
export const FIELD_SELECT_CLASS = `${FIELD_INPUT_CLASS} cursor-pointer appearance-none bg-[url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='%238a857a' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E")] bg-[length:14px] bg-[right_10px_center] bg-no-repeat pr-8`;

interface FieldProps {
  label: React.ReactNode;
  htmlFor?: string;
  hint?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

/**
 * Label + control + optional hint, stacked. Keeps forms consistent.
 */
export const Field: React.FC<FieldProps> = ({ label, htmlFor, hint, children, className = '' }) => {
  return (
    <div className={cn('flex min-w-0 flex-col gap-1.5', className)}>
      <label htmlFor={htmlFor} className="text-xs font-medium text-secondary-text">
        {label}
      </label>
      {children}
      {hint ? <p className="text-[11px] text-muted-text">{hint}</p> : null}
    </div>
  );
};

interface KeyValueListProps {
  items: Array<{ label: React.ReactNode; value: React.ReactNode; tone?: 'default' | 'success' | 'warning' | 'danger' }>;
  className?: string;
}

const KV_TONE = {
  default: 'text-foreground',
  success: 'text-success',
  warning: 'text-warning',
  danger: 'text-danger',
};

/**
 * Compact two-column definition list for small metric groups.
 */
export const KeyValueList: React.FC<KeyValueListProps> = ({ items, className = '' }) => {
  return (
    <dl className={cn('divide-y divide-border/70', className)}>
      {items.map((item, index) => (
        <div key={index} className="flex items-center justify-between gap-3 py-2 text-[13px]">
          <dt className="text-secondary-text">{item.label}</dt>
          <dd className={cn('font-medium tabular-nums', KV_TONE[item.tone ?? 'default'])}>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
};
