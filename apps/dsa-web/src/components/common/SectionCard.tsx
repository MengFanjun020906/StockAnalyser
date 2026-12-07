import type React from 'react';
import { Card } from './Card';

interface SectionCardProps {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  /** Optional description under the title. */
  description?: string;
}

export const SectionCard: React.FC<SectionCardProps> = ({
  title,
  subtitle,
  actions,
  children,
  className = '',
  description,
}) => {
  return (
    <Card className={className} padding="md" variant="bordered">
      <div className="mb-4 flex items-start justify-between gap-3">
        <div className="min-w-0">
          {subtitle ? <span className="label-uppercase">{subtitle}</span> : null}
          <h2 className="text-[15px] font-semibold text-foreground">{title}</h2>
          {description ? <p className="mt-1 text-[13px] text-secondary-text">{description}</p> : null}
        </div>
        {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
      </div>
      {children}
    </Card>
  );
};
