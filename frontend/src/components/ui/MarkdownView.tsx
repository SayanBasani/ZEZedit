import React from 'react';

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const tokens: React.ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let keyIdx = 0;

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push(text.slice(lastIndex, match.index));
    }
    const raw = match[0];
    if (raw.startsWith('**') && raw.endsWith('**')) {
      tokens.push(
        <strong key={`b_${keyIdx++}`} className="font-semibold text-text-primary">
          {raw.slice(2, -2)}
        </strong>
      );
    } else if (raw.startsWith('`') && raw.endsWith('`')) {
      tokens.push(
        <code
          key={`c_${keyIdx++}`}
          className="px-1.5 py-0.5 rounded bg-surface-active border border-border font-mono text-[12px] text-text-primary"
        >
          {raw.slice(1, -1)}
        </code>
      );
    } else if (raw.startsWith('[') && raw.includes('](') && raw.endsWith(')')) {
      const splitIdx = raw.indexOf('](');
      const label = raw.slice(1, splitIdx);
      const href = raw.slice(splitIdx + 2, -1);
      const safeHref = /^(https?:\/\/|\/|#)/i.test(href) ? href : '#';
      tokens.push(
        <a
          key={`a_${keyIdx++}`}
          href={safeHref}
          target={safeHref.startsWith('http') ? '_blank' : undefined}
          rel={safeHref.startsWith('http') ? 'noreferrer' : undefined}
          className="text-indigo-400 hover:text-indigo-300 underline underline-offset-2"
        >
          {label}
        </a>
      );
    } else if (raw.startsWith('*') && raw.endsWith('*')) {
      tokens.push(
        <em key={`i_${keyIdx++}`} className="italic text-text-primary">
          {raw.slice(1, -1)}
        </em>
      );
    }
    lastIndex = match.index + raw.length;
  }

  if (lastIndex < text.length) {
    tokens.push(text.slice(lastIndex));
  }
  return tokens;
}

export interface MarkdownViewProps {
  content: string;
}

/**
 * Dependency-free, XSS-safe Markdown block & inline renderer for ZezEdit guides.
 */
export const MarkdownView: React.FC<MarkdownViewProps> = ({ content }) => {
  const lines = content.replace(/\r\n/g, '\n').split('\n');
  const nodes: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (line.trim().startsWith('```')) {
      const lang = line.trim().slice(3).trim();
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i++;
      }
      i++;
      nodes.push(
        <pre
          key={`pre_${nodes.length}`}
          className="p-3.5 rounded-xl bg-canvas border border-border overflow-x-auto text-xs font-mono text-text-primary leading-relaxed"
        >
          {lang ? <div className="text-[10px] uppercase tracking-wider text-text-muted mb-1.5">{lang}</div> : null}
          <code>{codeLines.join('\n')}</code>
        </pre>
      );
      continue;
    }

    if (!line.trim()) {
      i++;
      continue;
    }

    if (line.startsWith('# ')) {
      nodes.push(
        <h1 key={`h1_${nodes.length}`} className="text-2xl font-bold text-text-primary tracking-tight pb-2 border-b border-border">
          {renderInlineMarkdown(line.slice(2))}
        </h1>
      );
      i++;
      continue;
    }
    if (line.startsWith('## ')) {
      nodes.push(
        <h2 key={`h2_${nodes.length}`} className="text-lg font-semibold text-text-primary pt-3 pb-1 border-b border-border/60">
          {renderInlineMarkdown(line.slice(3))}
        </h2>
      );
      i++;
      continue;
    }
    if (line.startsWith('### ')) {
      nodes.push(
        <h3 key={`h3_${nodes.length}`} className="text-base font-semibold text-text-primary pt-2">
          {renderInlineMarkdown(line.slice(4))}
        </h3>
      );
      i++;
      continue;
    }
    if (line.startsWith('#### ')) {
      nodes.push(
        <h4 key={`h4_${nodes.length}`} className="text-sm font-semibold text-text-primary pt-1">
          {renderInlineMarkdown(line.slice(5))}
        </h4>
      );
      i++;
      continue;
    }

    if (line.startsWith('> ')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].startsWith('> ')) {
        quoteLines.push(lines[i].slice(2));
        i++;
      }
      nodes.push(
        <blockquote
          key={`bq_${nodes.length}`}
          className="border-l-2 border-indigo-500/60 pl-3.5 py-1 text-text-secondary bg-surface-subtle/50 rounded-r-lg"
        >
          {renderInlineMarkdown(quoteLines.join(' '))}
        </blockquote>
      );
      continue;
    }

    if (/^[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^[-*]\s+/, ''));
        i++;
      }
      nodes.push(
        <ul key={`ul_${nodes.length}`} className="list-disc pl-5 space-y-1.5 text-text-secondary">
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item)}</li>
          ))}
        </ul>
      );
      continue;
    }

    if (/^\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\d+\.\s+/, ''));
        i++;
      }
      nodes.push(
        <ol key={`ol_${nodes.length}`} className="list-decimal pl-5 space-y-1.5 text-text-secondary">
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item)}</li>
          ))}
        </ol>
      );
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4}\s|> |[-*]\s|\d+\.\s|```)/.test(lines[i])
    ) {
      paraLines.push(lines[i]);
      i++;
    }
    nodes.push(
      <p key={`p_${nodes.length}`} className="text-text-secondary">
        {renderInlineMarkdown(paraLines.join(' '))}
      </p>
    );
  }

  return <div className="space-y-3 text-sm leading-relaxed">{nodes}</div>;
};
