import type React from 'react';
import type { ParsedApiError } from '../../api/error';

interface ApiErrorAlertProps {
  error: ParsedApiError;
  className?: string;
  actionLabel?: string;
  onAction?: () => void;
  dismissLabel?: string;
  onDismiss?: () => void;
}

export const ApiErrorAlert: React.FC<ApiErrorAlertProps> = ({
  error,
  className = '',
  actionLabel,
  onAction,
  dismissLabel = '关闭',
  onDismiss,
}) => {
  const showDetails = error.rawMessage.trim() && error.rawMessage.trim() !== error.message.trim();

  return (
    <div
      className={`rounded-lg border border-danger/25 bg-danger/5 px-3.5 py-2.5 text-danger ${className}`}
      role="alert"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[13px] font-semibold">{error.title}</p>
          <p className="mt-0.5 text-xs opacity-90">{error.message}</p>
        </div>
        {onDismiss ? (
          <button
            type="button"
            className="shrink-0 rounded-md px-1.5 py-0.5 text-[11px] text-danger/80 transition-colors hover:bg-danger/10 hover:text-danger"
            onClick={onDismiss}
          >
            {dismissLabel}
          </button>
        ) : null}
      </div>
      {showDetails ? (
        <details className="mt-2 rounded-md border border-danger/15 bg-card px-2.5 py-1.5">
          <summary className="cursor-pointer text-[11px] opacity-80">查看详情</summary>
          <pre className="mt-1.5 whitespace-pre-wrap break-words text-[11px] leading-5 opacity-80">
            {error.rawMessage}
          </pre>
        </details>
      ) : null}
      {actionLabel && onAction ? (
        <button
          type="button"
          className="mt-2 inline-flex h-7 items-center rounded-md border border-danger/25 bg-card px-2.5 text-xs font-medium text-danger transition-colors hover:bg-danger/5"
          onClick={onAction}
        >
          {actionLabel}
        </button>
      ) : null}
    </div>
  );
};
