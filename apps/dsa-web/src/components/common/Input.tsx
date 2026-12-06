import type React from 'react';
import { useId, useState } from 'react';
import { Lock, Key } from 'lucide-react';
import { cn } from '../../utils/cn';
import { EyeToggleIcon } from './EyeToggleIcon';

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  hint?: string;
  error?: string;
  trailingAction?: React.ReactNode;
  /** Selects a scoped visual appearance for the input. */
  appearance?: 'default' | 'login';
  /** Enables the built-in password visibility toggle. */
  allowTogglePassword?: boolean;
  /** Controls the leading icon style. */
  iconType?: 'password' | 'key' | 'none';
  /** Allows external visibility state control. */
  passwordVisible?: boolean;
  /** Notifies the parent when visibility changes in controlled mode. */
  onPasswordVisibleChange?: (visible: boolean) => void;
}

export const Input = ({
  label,
  hint,
  error,
  className = '',
  id,
  trailingAction,
  appearance = 'default',
  allowTogglePassword,
  iconType = 'none',
  passwordVisible,
  onPasswordVisibleChange,
  ...props
}: InputProps) => {
  const generatedId = useId();
  const inputId = id ?? props.name ?? generatedId;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  const describedBy = [props['aria-describedby'], errorId ?? hintId].filter(Boolean).join(' ') || undefined;
  const ariaInvalid = props['aria-invalid'] ?? (error ? true : undefined);

  const [isPasswordVisible, setIsPasswordVisible] = useState(false);
  const isPasswordInput = props.type === 'password';
  const isVisibilityControlled = typeof passwordVisible === 'boolean';
  const visible = isVisibilityControlled ? passwordVisible : isPasswordVisible;
  const effectiveType = isPasswordInput && allowTogglePassword && visible ? 'text' : props.type;
  const isLoginAppearance = appearance === 'login';

  const renderLeadingIcon = () => {
    if (iconType === 'password') {
      return <Lock className="h-4 w-4 text-muted-text" />;
    }
    if (iconType === 'key') {
      return <Key className="h-4 w-4 text-muted-text" />;
    }
    return null;
  };

  const leadingIcon = renderLeadingIcon();

  const defaultTrailingAction = isPasswordInput && allowTogglePassword ? (
    <button
      type="button"
      className={cn(
        'inline-flex h-7 w-7 items-center justify-center rounded-md border transition-colors',
        'focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/30',
        visible
          ? 'border-primary/30 bg-primary/10 text-primary-text'
          : 'border-border bg-transparent text-muted-text hover:border-foreground/25 hover:text-foreground',
      )}
      onClick={() => {
        const nextVisible = !visible;
        if (!isVisibilityControlled) {
          setIsPasswordVisible(nextVisible);
        }
        onPasswordVisibleChange?.(nextVisible);
      }}
      aria-label={visible ? '隐藏内容' : '显示内容'}
      tabIndex={-1}
    >
      <EyeToggleIcon visible={visible} />
    </button>
  ) : null;

  const finalTrailingAction = trailingAction || defaultTrailingAction;

  return (
    <div className="flex flex-col">
      {label ? (
        <label htmlFor={inputId} className="mb-1.5 text-[13px] font-medium text-foreground">
          {label}
        </label>
      ) : null}
      <div className="relative flex items-center">
        {leadingIcon && <div className="pointer-events-none absolute left-3 z-10">{leadingIcon}</div>}
        <input
          id={inputId}
          aria-describedby={describedBy}
          aria-invalid={ariaInvalid}
          data-appearance={appearance}
          className={cn(
            'input-surface h-9 w-full rounded-lg border bg-card px-3 text-[13px] text-foreground transition-colors',
            'placeholder:text-muted-text focus:outline-none',
            isLoginAppearance ? 'input-appearance-login h-10 text-sm' : '',
            error ? 'border-danger/50' : '',
            leadingIcon ? 'pl-10' : '',
            finalTrailingAction ? 'pr-11' : '',
            'disabled:cursor-not-allowed disabled:bg-muted disabled:opacity-60',
            className,
          )}
          {...props}
          type={effectiveType}
        />
        {finalTrailingAction ? (
          <div className="absolute inset-y-0 right-1.5 flex items-center">{finalTrailingAction}</div>
        ) : null}
      </div>
      {error ? (
        <p id={errorId} role="alert" className="mt-1.5 text-xs text-danger">
          {error}
        </p>
      ) : hint ? (
        <p id={hintId} className="mt-1.5 text-xs text-muted-text">
          {hint}
        </p>
      ) : null}
    </div>
  );
};
