import React, { useId } from 'react';
import { Search, X } from 'lucide-react';

export function SearchInput({
  value,
  onChange,
  onClear,
  label,
  placeholder,
  clearLabel = 'Clear search',
  className = '',
}) {
  const id = useId();

  return (
    <div className={`relative flex-1 ${className}`.trim()}>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <Search
        size={15}
        aria-hidden="true"
        className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground pointer-events-none"
      />
      <input
        id={id}
        type="text"
        placeholder={placeholder}
        value={value}
        onChange={onChange}
        className="w-full h-10 pl-9 pr-9 bg-background border border-border rounded-lg text-sm placeholder:text-muted-foreground focus:outline-none focus:border-foreground transition-colors"
      />
      {value && (
        <button
          type="button"
          onClick={onClear}
          className="absolute right-2 top-1/2 -translate-y-1/2 w-6 h-6 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          aria-label={clearLabel}
        >
          <X size={14} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
