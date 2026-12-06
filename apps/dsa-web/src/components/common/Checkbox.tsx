import type React from 'react';
import { useId } from 'react';
import { cn } from '../../utils/cn';

interface CheckboxProps extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type'> {
  label?: string;
  containerClassName?: string;
}

/**
 * Native checkbox with the warm accent color.
 */
export const Checkbox: React.FC<CheckboxProps> = ({
  label,
  id,
  className = '',
  containerClassName = '',
  ...props
}) => {
  const generatedId = useId();
  const checkboxId = id ?? generatedId;

  return (
    <div className={cn('flex items-center gap-2.5', containerClassName)}>
      <input
        id={checkboxId}
        type="checkbox"
        className={cn(
          'h-4 w-4 cursor-pointer rounded border-border accent-primary',
          'focus-visible:ring-2 focus-visible:ring-primary/30',
          'disabled:cursor-not-allowed disabled:opacity-50',
          className,
        )}
        {...props}
      />
      {label && (
        <label htmlFor={checkboxId} className="cursor-pointer select-none text-[13px] text-foreground">
          {label}
        </label>
      )}
    </div>
  );
};
