import type React from 'react';
import { cn } from '../../utils/cn';

interface CardProps {
  title?: string;
  subtitle?: string;
  children: React.ReactNode;
  className?: string;
  style?: React.CSSProperties;
  variant?: 'default' | 'bordered' | 'gradient';
  hoverable?: boolean;
  padding?: 'none' | 'sm' | 'md' | 'lg';
}

const PADDING_STYLES = {
  none: '',
  sm: 'p-3.5',
  md: 'p-5',
  lg: 'p-6',
} as const;

/**
 * Flat surface card: white background, 1px warm border, 12px radius.
 */
export const Card: React.FC<CardProps> = ({
  title,
  subtitle,
  children,
  className = '',
  style,
  hoverable = false,
  padding = 'md',
}) => {
  return (
    <div
      style={style}
      className={cn(
        'rounded-xl border border-border bg-card',
        hoverable && 'transition-colors hover:border-foreground/20',
        PADDING_STYLES[padding],
        className,
      )}
    >
      {(title || subtitle) && (
        <div className="mb-4">
          {subtitle ? <span className="label-uppercase">{subtitle}</span> : null}
          {title ? (
            <h3 className={cn('text-[15px] font-semibold text-foreground', subtitle && 'mt-1')}>{title}</h3>
          ) : null}
        </div>
      )}
      {children}
    </div>
  );
};
