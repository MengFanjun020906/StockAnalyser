import React, { useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { cn } from '../../utils/cn';

interface CollapsibleProps {
  title: string;
  children: React.ReactNode;
  defaultOpen?: boolean;
  icon?: React.ReactNode;
  className?: string;
}

export const Collapsible: React.FC<CollapsibleProps> = ({
  title,
  children,
  defaultOpen = false,
  icon,
  className = '',
}) => {
  const [isOpen, setIsOpen] = useState(defaultOpen);

  return (
    <div className={cn('overflow-hidden rounded-lg border border-border bg-card', className)}>
      <button
        type="button"
        onClick={() => setIsOpen(!isOpen)}
        aria-expanded={isOpen}
        className="flex w-full items-center justify-between px-3.5 py-2.5 text-left transition-colors hover:bg-muted/60"
      >
        <div className="flex items-center gap-2">
          {icon && <span className="text-muted-text">{icon}</span>}
          <span className="text-[13px] font-medium text-foreground">{title}</span>
        </div>
        <ChevronDown
          className={cn('h-4 w-4 text-muted-text transition-transform duration-200', isOpen && 'rotate-180')}
        />
      </button>

      <div className={cn('grid transition-all duration-200', isOpen ? 'grid-rows-[1fr]' : 'grid-rows-[0fr]')}>
        <div className="overflow-hidden">
          <div className="border-t border-border px-3.5 py-3">{children}</div>
        </div>
      </div>
    </div>
  );
};
