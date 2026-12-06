import React from 'react';
import { cn } from '../../utils/cn';

type ButtonVariant =
  | 'primary'
  | 'secondary'
  | 'outline'
  | 'ghost'
  | 'gradient'
  | 'danger'
  | 'danger-subtle'
  | 'settings-primary'
  | 'settings-secondary'
  | 'action-primary'
  | 'action-secondary'
  | 'home-action-ai'
  | 'home-action-report';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: 'xsm' | 'sm' | 'md' | 'lg' | 'xl';
  isLoading?: boolean;
  /** Custom loading text. */
  loadingText?: string;
  /** Kept for API compatibility; shadows are no longer used. */
  glow?: boolean;
}

const BUTTON_SIZE_STYLES = {
  xsm: 'h-6 rounded-md px-2 text-xs',
  sm: 'h-8 rounded-md px-3 text-[13px]',
  md: 'h-9 rounded-lg px-3.5 text-[13px]',
  lg: 'h-10 rounded-lg px-4 text-sm',
  xl: 'h-12 rounded-xl px-6 text-sm',
} as const;

const SOLID_PRIMARY =
  'border border-primary bg-primary text-primary-foreground hover:bg-primary/90 hover:border-primary/90';

const BUTTON_VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary: SOLID_PRIMARY,
  secondary:
    'border border-border bg-card text-foreground hover:bg-muted hover:border-foreground/20',
  outline:
    'border border-primary/35 bg-transparent text-primary-text hover:bg-primary-soft',
  ghost:
    'border border-transparent bg-transparent text-secondary-text hover:bg-muted hover:text-foreground',
  gradient: SOLID_PRIMARY,
  danger:
    'border border-danger bg-danger text-white hover:bg-danger/90',
  'danger-subtle':
    'border border-danger/25 bg-danger/5 text-danger hover:bg-danger/10',
  'settings-primary': SOLID_PRIMARY,
  'settings-secondary':
    'border border-border bg-card text-foreground hover:bg-muted',
  'action-primary':
    'border border-primary/25 bg-primary-soft text-primary-text hover:bg-primary/10',
  'action-secondary':
    'border border-border bg-card text-secondary-text hover:bg-muted hover:text-foreground',
  'home-action-ai':
    'border border-primary/25 bg-primary-soft text-primary-text hover:bg-primary/10',
  'home-action-report':
    'border border-border bg-card text-secondary-text hover:bg-muted hover:text-foreground',
};

/**
 * Flat, warm-paper button. Solid terracotta for the primary action,
 * quiet outlined surfaces for everything else.
 */
export const Button: React.FC<ButtonProps> = ({
  children,
  variant = 'primary',
  size = 'md',
  isLoading = false,
  loadingText = '处理中...',
  glow,
  className = '',
  disabled,
  type = 'button',
  ...props
}) => {
  void glow; // accepted for API compatibility, intentionally unused
  return (
    <button
      type={type}
      aria-busy={isLoading || undefined}
      data-variant={variant}
      className={cn(
        'inline-flex cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap font-medium transition-colors duration-150',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 focus-visible:ring-offset-1 focus-visible:ring-offset-background',
        'disabled:pointer-events-none disabled:opacity-45',
        BUTTON_SIZE_STYLES[size],
        BUTTON_VARIANT_STYLES[variant],
        className,
      )}
      disabled={disabled || isLoading}
      {...props}
    >
      {isLoading ? (
        <span className="flex items-center justify-center gap-2">
          <svg
            className="h-3.5 w-3.5 animate-spin"
            xmlns="http://www.w3.org/2000/svg"
            fill="none"
            viewBox="0 0 24 24"
          >
            <circle
              className="opacity-25"
              cx="12"
              cy="12"
              r="10"
              stroke="currentColor"
              strokeWidth="4"
            />
            <path
              className="opacity-80"
              fill="currentColor"
              d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"
            />
          </svg>
          {loadingText}
        </span>
      ) : (
        children
      )}
    </button>
  );
};
