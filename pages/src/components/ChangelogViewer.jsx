import React from 'react';

export function ChangelogViewer({ text, headingLevel = 3 }) {
  if (!text) return null;

  const baseLevel = Math.min(5, Math.max(2, Number(headingLevel) || 3));

  // Strip emojis (upstream notes use them, e.g. "### 🐛 Bug Fixes").
  // Data stays untouched — this is display-only.
  const clean = text
    .replace(/[\uFE0F\u200D]/g, '')
    .replace(/\p{Extended_Pictographic}/gu, '');

  const lines = clean.replace(/\r\n/g, '\n').split('\n');
  const hasH2 = lines.some((line) => /^##(?!#)\s*/.test(line.trim()));

  const renderFormattedText = (line) => {
    const parts = [];
    let lastIndex = 0;
    const linkRegex = /\[([^\]]+)\]\(([^)]+)\)/g;
    let match;

    while ((match = linkRegex.exec(line)) !== null) {
      if (match.index > lastIndex) {
        parts.push(line.substring(lastIndex, match.index));
      }
      parts.push(
        <a
          key={match.index}
          href={match[2]}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium underline underline-offset-2 hover:opacity-70"
        >
          {match[1]}
        </a>
      );
      lastIndex = match.index + match[0].length;
    }
    if (lastIndex < line.length) {
      parts.push(line.substring(lastIndex));
    }

    return parts.map((part, pIdx) => {
      if (typeof part !== 'string') return part;

      const subParts = [];
      const codeRegex = /`([^`]+)`|\*\*([^*]+)\*\*/g;
      let subLast = 0;
      let subMatch;

      while ((subMatch = codeRegex.exec(part)) !== null) {
        if (subMatch.index > subLast) {
          subParts.push(part.substring(subLast, subMatch.index));
        }
        if (subMatch[1]) {
          subParts.push(
            <code key={subMatch.index} className="px-1.5 py-0.5 rounded bg-muted font-mono text-xs">
              {subMatch[1]}
            </code>
          );
        } else if (subMatch[2]) {
          subParts.push(
            <strong key={subMatch.index} className="font-semibold">
              {subMatch[2]}
            </strong>
          );
        }
        subLast = subMatch.index + subMatch[0].length;
      }
      if (subLast < part.length) {
        subParts.push(part.substring(subLast));
      }
      return <React.Fragment key={pIdx}>{subParts}</React.Fragment>;
    });
  };

  const blocks = [];
  let currentList = null;

  const flushList = () => {
    if (currentList) {
      blocks.push(currentList);
      currentList = null;
    }
  };

  lines.forEach((line, idx) => {
    const trimmed = line.trim();

    if (!trimmed) {
      flushList();
      blocks.push({ type: 'spacer', key: idx });
      return;
    }

    if (trimmed.startsWith('###') || trimmed.startsWith('##')) {
      flushList();
      const isSubheading = trimmed.startsWith('###');
      const level = isSubheading && hasH2 ? Math.min(6, baseLevel + 1) : baseLevel;
      blocks.push({
        type: 'heading',
        level,
        content: trimmed.replace(/^#+\s*/, ''),
        key: idx,
      });
      return;
    }

    if (trimmed.startsWith('* ') || trimmed.startsWith('- ')) {
      const content = trimmed.substring(2);
      if (currentList && currentList.type === 'ul') {
        currentList.items.push({ content, key: idx });
      } else {
        flushList();
        currentList = { type: 'ul', key: idx, items: [{ content, key: idx }] };
      }
      return;
    }

    if (/^\d+\.\s/.test(trimmed)) {
      const content = trimmed.replace(/^\d+\.\s*/, '');
      if (currentList && currentList.type === 'ol') {
        currentList.items.push({ content, key: idx });
      } else {
        flushList();
        currentList = { type: 'ol', key: idx, items: [{ content, key: idx }] };
      }
      return;
    }

    flushList();
    blocks.push({ type: 'paragraph', content: trimmed, key: idx });
  });

  flushList();

  return (
    <div className="space-y-2 text-sm leading-relaxed">
      {blocks.map((block) => {
        if (block.type === 'spacer') {
          return <div key={block.key} className="h-1.5" />;
        }

        if (block.type === 'heading') {
          const HeadingTag = `h${block.level}`;
          return (
            <HeadingTag key={block.key} className="pt-3 pb-1 border-b border-border font-semibold text-[14px]">
              {renderFormattedText(block.content)}
            </HeadingTag>
          );
        }

        if (block.type === 'ul') {
          return (
            <ul key={block.key} className="list-disc pl-5 space-y-1 text-[13px] text-muted-foreground">
              {block.items.map((item) => (
                <li key={item.key}>{renderFormattedText(item.content)}</li>
              ))}
            </ul>
          );
        }

        if (block.type === 'ol') {
          return (
            <ol key={block.key} className="list-decimal pl-5 space-y-1 text-[13px] text-muted-foreground">
              {block.items.map((item) => (
                <li key={item.key}>{renderFormattedText(item.content)}</li>
              ))}
            </ol>
          );
        }

        return (
          <p key={block.key} className="text-[13px] text-muted-foreground">
            {renderFormattedText(block.content)}
          </p>
        );
      })}
    </div>
  );
}
