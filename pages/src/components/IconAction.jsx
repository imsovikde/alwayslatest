import React from 'react';

export function IconAction({
  href,
  icon,
  label,
  srSuffix = '',
  responsive = false,
  className = '',
  ...rest
}) {
  if (typeof label !== 'string' || !label.trim()) {
    throw new Error('IconAction requires a non-empty `label` prop.');
  }

  const renderedIcon = React.isValidElement(icon)
    ? React.cloneElement(icon, {
        'aria-hidden': 'true',
        focusable: 'false',
      })
    : null;

  const content = (
    <>
      {renderedIcon}
      <span className={responsive ? 'sr-only sm:not-sr-only' : 'sr-only'}>
        {label}
      </span>
      {srSuffix ? <span className="sr-only">{srSuffix}</span> : null}
    </>
  );

  const combinedClassName = className ? `relative ${className}` : 'relative';

  if (href) {
    return (
      <a href={href} className={combinedClassName} {...rest}>
        {content}
      </a>
    );
  }

  return (
    <button type="button" className={combinedClassName} {...rest}>
      {content}
    </button>
  );
}
