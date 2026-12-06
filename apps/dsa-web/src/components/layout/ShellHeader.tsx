import type React from 'react';
import { Menu } from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { NAV_GROUPS } from './navConfig';

type ShellHeaderProps = {
  collapsed: boolean;
  onToggleSidebar: () => void;
  onOpenMobileNav: () => void;
};

/**
 * Legacy header. The shell now renders its own slim mobile bar;
 * this component is kept for API compatibility.
 */
export const ShellHeader: React.FC<ShellHeaderProps> = ({ onOpenMobileNav }) => {
  const location = useLocation();
  const current = NAV_GROUPS.flatMap((group) => group.items).find(
    (item) => location.pathname === item.to || location.pathname.startsWith(`${item.to}/`),
  );

  return (
    <header className="sticky top-0 z-30 flex h-12 items-center gap-3 border-b border-border bg-background/95 px-4 backdrop-blur-sm">
      <button
        type="button"
        onClick={onOpenMobileNav}
        className="inline-flex h-8 w-8 items-center justify-center rounded-md text-secondary-text transition-colors hover:bg-muted hover:text-foreground lg:hidden"
        aria-label="打开导航菜单"
      >
        <Menu className="h-4 w-4" />
      </button>
      <p className="truncate text-[13px] font-medium text-foreground">{current?.label ?? 'StockAnalyser'}</p>
    </header>
  );
};
