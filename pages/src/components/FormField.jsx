import React, { useId } from 'react';
import { TriangleAlert } from 'lucide-react';

const DEFAULT_LABEL_CLASS =
  'block text-[11px] font-semibold text-muted-foreground uppercase tracking-wider mb-1.5';

export function FormField({
  label,
  hint,
  error,
  required = false,
  group = false,
  errorLive = 'alert',
  className = '',
  labelClassName = DEFAULT_LABEL_CLASS,
  children,
}) {
  const baseId = useId();
  const controlId = `${baseId}-control`;
  const labelId = `${baseId}-label`;
  const hintId = `${baseId}-hint`;
  const errorId = `${baseId}-error`;

  const hasError = Boolean(error);
  const describedBy = hasError ? errorId : hint ? hintId : undefined;

  const controlProps = {
    id: controlId,
    'aria-invalid': hasError ? 'true' : undefined,
    'aria-describedby': describedBy,
    'aria-required': required ? 'true' : undefined,
  };

  const errorLiveProps =
    errorLive === 'alert'
      ? { role: 'alert' }
      : errorLive === 'polite'
        ? { 'aria-live': 'polite' }
        : {};

  return (
    <div className={className || undefined}>
      {group ? (
        <>
          <span id={labelId} className={labelClassName}>
            {label}
          </span>
          <div role="group" aria-labelledby={labelId} aria-describedby={describedBy}>
            {typeof children === 'function' ? children(controlProps) : children}
          </div>
        </>
      ) : (
        <>
          <label htmlFor={controlId} className={labelClassName}>
            {label}
          </label>
          {typeof children === 'function' ? children(controlProps) : children}
        </>
      )}
      {hasError ? (
        <p id={errorId} {...errorLiveProps} className="flex items-start gap-1.5 text-xs mt-1.5">
          <TriangleAlert size={12} aria-hidden="true" className="mt-0.5 shrink-0" />
          <span>{error}</span>
        </p>
      ) : (
        hint && (
          <p id={hintId} className="text-xs text-muted-foreground mt-1.5">
            {hint}
          </p>
        )
      )}
    </div>
  );
}
