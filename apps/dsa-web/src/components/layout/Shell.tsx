import type React from 'react';
import { useEffect, useState } from 'react';
import { Menu } from 'lucide-react';
import { useLocation, Outlet } from 'react-router-dom';
import { Drawer } from '../common/Drawer';
import { NAV_GROUPS } from './navConfig';
import { SidebarNav } from './SidebarNav';

type ShellProps = {
  children?: React.ReactNode;
};

const findCurrentLabel = (pathname: string): string => {
  const item = NAV_GROUPS.flatMap((group) => group.items).find(
    (navItem) => pathname === navItem.to || pathname.startsWith(`${navItem.to}/`),
  );
  return item?.label ?? 'StockAnalyser';
};

export const Shell: React.FC<ShellProps> = ({ children }) => {
  // Remember which path the mobile drawer was opened on, so navigating away closes it.
  const [mobileOpenPath, setMobileOpenPath] = useState<string | null>(null);
  const location = useLocation();
  const currentLabel = findCurrentLabel(location.pathname);
  const mobileOpen = mobileOpenPath === location.pathname;
  const setMobileOpen = (open: boolean) => setMobileOpenPath(open ? location.pathname : null);

  useEffect(() => {
    if (!mobileOpen) {
      return undefined;
    }

    const handleResize = () => {
      if (window.innerWidth >= 1024) {
        setMobileOpenPath(null);
      }
    };

    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
    };
  }, [mobileOpen]);

  return (
    <div className="min-h-screen bg-background text-foreground">
      <div className="flex min-h-screen">
        <aside
          className="sticky top-0 hidden h-screen w-[228px] shrink-0 flex-col border-r border-border bg-[hsl(40_24%_94%)] px-2.5 py-3 lg:flex"
          aria-label="桌面侧边导航"
        >
          <SidebarNav onNavigate={() => setMobileOpen(false)} />
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-12 items-center gap-3 border-b border-border bg-background/95 px-4 backdrop-blur-sm lg:hidden">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md text-secondary-text transition-colors hover:bg-muted hover:text-foreground"
              aria-label="打开导航菜单"
            >
              <Menu className="h-4 w-4" />
            </button>
            <span className="text-[13px] font-medium text-foreground">{currentLabel}</span>
          </header>

          <main className="min-h-0 min-w-0 flex-1 touch-pan-y">
            {children ?? <Outlet />}
          </main>
        </div>
      </div>

      <Drawer
        isOpen={mobileOpen}
        onClose={() => setMobileOpen(false)}
        title="导航菜单"
        width="max-w-[260px]"
        zIndex={90}
        side="left"
        backdropClassName="bg-[hsl(40_20%_12%/0.3)]"
      >
        <SidebarNav onNavigate={() => setMobileOpen(false)} />
      </Drawer>
    </div>
  );
};
