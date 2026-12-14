import React, { useState } from 'react';
import {
  LogOut,
} from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { cn } from '../../utils/cn';
import { ConfirmDialog } from '../common/ConfirmDialog';
import { NAV_GROUPS } from './navConfig';

type SidebarNavProps = {
  /** Kept for API compatibility with the old collapsible shell. */
  collapsed?: boolean;
  onNavigate?: () => void;
};

export const SidebarNav: React.FC<SidebarNavProps> = ({ onNavigate }) => {
  const { authEnabled, logout } = useAuth();
  const [showLogoutConfirm, setShowLogoutConfirm] = useState(false);

  return (
    <div className="flex h-full w-full min-w-0 flex-col">
      <div className="flex items-center gap-2.5 px-2 pb-1 pt-1">
        <img src="/stock-analyser.svg" width="36" height="36" alt="" />
        <div className="min-w-0">
          <p className="truncate text-[15px] font-semibold leading-tight tracking-tight text-foreground">StockAnalyser</p>
          <p className="truncate text-[11px] leading-tight text-muted-text">股票研究与复盘</p>
        </div>
      </div>

      <nav className="mt-6 flex flex-1 flex-col gap-6 overflow-y-auto pb-4" aria-label="主导航">
        {NAV_GROUPS.map((group) => (
          <div key={group.key}>
            <p className="mb-1 px-2 text-[11px] font-medium tracking-[0.08em] text-muted-text">{group.label}</p>
            <div className="flex flex-col gap-0.5">
              {group.items.map(({ key, label, to, icon: Icon }) => (
                <NavLink
                  key={key}
                  to={to}
                  onClick={onNavigate}
                  aria-label={label}
                  className={({ isActive }) =>
                    cn(
                      'group flex h-11 items-center gap-3 rounded-lg px-3 text-sm transition-colors lg:h-9',
                      isActive
                        ? 'bg-primary-soft font-semibold text-primary-text'
                        : 'text-secondary-text hover:bg-muted hover:text-foreground',
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon className={cn('h-4 w-4 shrink-0', isActive ? 'text-primary-text' : 'text-muted-text')} />
                      <span className="truncate">{label}</span>
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      {authEnabled ? (
        <button
          type="button"
          onClick={() => setShowLogoutConfirm(true)}
          className="mt-auto flex h-8 w-full items-center gap-2.5 rounded-md px-2 text-[13px] text-secondary-text transition-colors hover:bg-card/70 hover:text-foreground"
        >
          <LogOut className="h-4 w-4 shrink-0 text-muted-text" />
          <span>退出登录</span>
        </button>
      ) : null}

      <ConfirmDialog
        isOpen={showLogoutConfirm}
        title="退出登录"
        message="确认退出当前登录状态吗？退出后需要重新输入密码。"
        confirmText="确认退出"
        cancelText="取消"
        isDanger
        onConfirm={() => {
          setShowLogoutConfirm(false);
          onNavigate?.();
          void logout();
        }}
        onCancel={() => setShowLogoutConfirm(false)}
      />
    </div>
  );
};
