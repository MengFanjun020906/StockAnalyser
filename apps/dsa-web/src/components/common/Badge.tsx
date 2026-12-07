import React from 'react';
import { cn } from '../../utils/cn';

type BadgeVariant = 'default' | 'success' | 'warning' | 'danger' | 'info' | 'history';

interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  children: React.ReactNode;
  variant?: BadgeVariant;
  size?: 'sm' | 'md';
  /** Kept for API compatibility; badges have no glow. */
  glow?: boolean;
  className?: string;
  style?: React.CSSProperties;
}

const VARIANT_STYLES: Record<BadgeVariant, string> = {
  default: 'border-border bg-muted text-secondary-text',
  success: 'border-success/25 bg-success/10 text-success',
  warning: 'border-warning/25 bg-warning/10 text-warning',
  danger: 'border-danger/25 bg-danger/10 text-danger',
  info: 'border-primary/25 bg-primary-soft text-primary-text',
  history: 'border-border bg-transparent text-muted-text',
};

/**
 * Quiet status pill. Flat tint, 1px border, no glow.
 */
export const Badge: React.FC<BadgeProps> = ({
  children,
  variant = 'default',
  size = 'sm',
  glow,
  className = '',
  style,
  ...rest
}) => {
  void glow; // accepted for API compatibility, intentionally unused
  const sizeStyles = size === 'sm' ? 'px-2 py-px text-[11px]' : 'px-2.5 py-0.5 text-xs';

  return (
    <span
      {...rest}
      style={style}
      className={cn(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-full border font-medium leading-5',
        sizeStyles,
        VARIANT_STYLES[variant],
        className,
      )}
    >
      {children}
    </span>
  );
};
