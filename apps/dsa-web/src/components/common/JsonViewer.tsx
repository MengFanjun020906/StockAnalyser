import React, { useMemo, useState } from 'react';
import { Check, Copy } from 'lucide-react';

interface JsonViewerProps {
  data: Record<string, unknown> | unknown[] | null | undefined;
  maxHeight?: string;
  className?: string;
}

const TOKEN_PATTERN = /("(?:\\.|[^"\\])*")(\s*:)?|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|\b(true|false|null)\b/g;

/**
 * 结构化 JSON 展示。浅色等宽块，支持复制。
 * 使用 React 节点渲染而不是 innerHTML，避免注入风险。
 */
export const JsonViewer: React.FC<JsonViewerProps> = ({
  data,
  maxHeight = '400px',
  className = '',
}) => {
  const [copied, setCopied] = useState(false);

  const jsonString = useMemo(
    () => (data == null ? '' : JSON.stringify(data, null, 2)),
    [data],
  );

  if (!data) {
    return <div className="py-4 text-center text-[13px] italic text-muted-text">暂无数据</div>;
  }

  const handleCopy = async () => {
    await navigator.clipboard.writeText(jsonString);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };

  const renderLine = (line: string, lineIndex: number) => {
    const nodes: React.ReactNode[] = [];
    let cursor = 0;
    let match: RegExpExecArray | null;
    const pattern = new RegExp(TOKEN_PATTERN.source, 'g');

    while ((match = pattern.exec(line)) !== null) {
      if (match.index > cursor) {
        nodes.push(line.slice(cursor, match.index));
      }
      const [full, str, colon, num, literal] = match;
      if (str) {
        nodes.push(
          <span
            key={`${lineIndex}-${match.index}`}
            className={colon ? 'text-primary-text' : 'text-success'}
          >
            {str}
          </span>,
        );
        if (colon) nodes.push(colon);
      } else if (num) {
        nodes.push(
          <span key={`${lineIndex}-${match.index}`} className="text-warning">
            {num}
          </span>,
        );
      } else if (literal) {
        nodes.push(
          <span key={`${lineIndex}-${match.index}`} className="text-muted-text">
            {literal}
          </span>,
        );
      } else {
        nodes.push(full);
      }
      cursor = match.index + full.length;
    }

    if (cursor < line.length) {
      nodes.push(line.slice(cursor));
    }

    return (
      <div key={lineIndex} className="leading-relaxed">
        {nodes.length ? nodes : '\u00a0'}
      </div>
    );
  };

  return (
    <div className={`relative ${className}`}>
      <button
        type="button"
        onClick={handleCopy}
        className="absolute right-2 top-2 z-10 inline-flex h-7 items-center gap-1 rounded-md border border-border bg-card px-2 text-[11px] text-secondary-text transition-colors hover:bg-muted hover:text-foreground"
      >
        {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
        {copied ? '已复制' : '复制'}
      </button>

      <div
        className="overflow-auto rounded-lg border border-border bg-[hsl(40_24%_95%)] p-3 font-mono text-xs leading-5 text-secondary-text"
        style={{ maxHeight }}
      >
        <pre className="whitespace-pre-wrap break-words">{jsonString.split('\n').map(renderLine)}</pre>
      </div>
    </div>
  );
};
