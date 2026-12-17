import React from 'react';

export function PageHeader({
  title,
  badge,
  subtitle,
  actions,
  meta,
  titleClassName = 'text-2xl sm:text-3xl font-bold tracking-tight',
  subtitleClassName = 'text-muted-foreground text-[13px] sm:text-sm mt-1',
}) {
  const titleBlock = (
    <div>
      {badge ? (
        <div className="flex items-center gap-2 mb-1">
          <h1 className={titleClassName}>{title}</h1>
          {badge}
        </div>
      ) : (
        <h1 className={titleClassName}>{title}</h1>
      )}
      {subtitle && <p className={subtitleClassName}>{subtitle}</p>}
    </div>
  );

  return (
    <div className="pb-5 border-b border-border">
      {actions ? (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          {titleBlock}
          <div className="flex items-center gap-2 flex-wrap">{actions}</div>
        </div>
      ) : (
        titleBlock
      )}
      {meta && <div className="flex flex-wrap gap-2 mt-4">{meta}</div>}
    </div>
  );
}
