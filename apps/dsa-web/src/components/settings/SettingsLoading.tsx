import type React from 'react';

export const SettingsLoading: React.FC = () => {
  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[200px_minmax(0,1fr)]">
      <div className="hidden space-y-2 lg:block">
        {Array.from({ length: 6 }).map((_, index) => (
          <div key={index} className="settings-skeleton-soft h-7 animate-pulse rounded-md" />
        ))}
      </div>
      <div className="rounded-xl border border-border bg-card">
        {Array.from({ length: 5 }).map((_, index) => (
          <div key={index} className="flex items-center justify-between gap-6 border-b border-border/70 px-5 py-4 last:border-0">
            <div className="flex-1 space-y-2">
              <div className="settings-skeleton-strong h-3 w-32 animate-pulse rounded" />
              <div className="settings-skeleton-soft h-2.5 w-56 animate-pulse rounded" />
            </div>
            <div className="settings-skeleton-soft h-9 w-64 animate-pulse rounded-lg" />
          </div>
        ))}
      </div>
    </div>
  );
};
