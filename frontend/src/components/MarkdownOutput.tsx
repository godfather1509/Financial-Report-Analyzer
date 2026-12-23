"use client";

import type { ReactNode } from "react";

interface MarkdownOutputProps {
  content: string;
}

function renderInline(text: string): ReactNode[] {
  // Match **bold**, `code`, or *italic* segments without using raw HTML injection.
  const tokenPattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;
  const parts = text.split(tokenPattern);

  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong
          key={index}
          className="font-semibold text-slate-900 dark:text-slate-50"
        >
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={index}
          className="rounded border border-slate-200 bg-slate-100 px-1 py-0.5 font-mono text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return (
        <em key={index} className="italic">
          {part.slice(1, -1)}
        </em>
      );
    }
    return part;
  });
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  return /^\|?(\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?$/.test(trimmed);
}

function splitTableRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

export function MarkdownOutput({ content }: MarkdownOutputProps) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Markdown table block
    if (
      trimmed.includes("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().includes("|")) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }

      blocks.push(
        <div
          key={`table-${i}`}
          className="overflow-x-auto rounded border border-slate-200 dark:border-slate-800"
        >
          <table className="w-full border-collapse text-left text-xs">
            <thead className="bg-slate-100 text-slate-800 dark:bg-slate-800/80 dark:text-slate-100">
              <tr>
                {headers.map((header, idx) => (
                  <th
                    key={idx}
                    className="border-b border-slate-200 px-3 py-2 font-semibold dark:border-slate-700"
                  >
                    {renderInline(header)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr
                  key={rIdx}
                  className="border-b border-slate-100 last:border-b-0 dark:border-slate-800/70"
                >
                  {headers.map((_, cIdx) => (
                    <td
                      key={cIdx}
                      className="px-3 py-2 text-slate-700 dark:text-slate-300"
                    >
                      {renderInline(row[cIdx] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Headings (#, ##, ###, ####)
    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const headingText = headingMatch[2];
      const sizeClass =
        level <= 2
          ? "text-base font-semibold text-slate-900 dark:text-slate-50"
          : "text-sm font-semibold text-slate-900 dark:text-slate-100";

      blocks.push(
        <h3
          key={`h-${i}`}
          className={`pt-2 first:pt-0 tracking-tight ${sizeClass}`}
        >
          {renderInline(headingText)}
        </h3>,
      );
      i += 1;
      continue;
    }

    // Unordered list (- or *)
    if (/^[-*•]\s+/.test(trimmed)) {
      const items: { text: string; indent: number }[] = [];
      while (i < lines.length) {
        const current = lines[i];
        const match = /^(\s*)[-*•]\s+(.+)$/.exec(current);
        if (!match) break;
        items.push({ indent: match[1].length, text: match[2].trim() });
        i += 1;
      }

      blocks.push(
        <ul key={`ul-${i}`} className="space-y-1.5 pl-4">
          {items.map((item, idx) => (
            <li
              key={idx}
              style={item.indent >= 2 ? { marginLeft: "1rem" } : undefined}
              className="list-disc text-sm leading-6 text-slate-800 dark:text-slate-200"
            >
              {renderInline(item.text)}
            </li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list (1. 2. ...)
    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length) {
        const match = /^\s*\d+\.\s+(.+)$/.exec(lines[i]);
        if (!match) break;
        items.push(match[1].trim());
        i += 1;
      }

      blocks.push(
        <ol key={`ol-${i}`} className="space-y-1.5 pl-5">
          {items.map((item, idx) => (
            <li
              key={idx}
              className="list-decimal text-sm leading-6 text-slate-800 dark:text-slate-200"
            >
              {renderInline(item)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph (collect consecutive plain lines)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const nextTrimmed = lines[i].trim();
      if (
        !nextTrimmed ||
        /^(#{1,4})\s+/.test(nextTrimmed) ||
        /^[-*•]\s+/.test(nextTrimmed) ||
        /^\d+\.\s+/.test(nextTrimmed)
      ) {
        break;
      }
      paraLines.push(nextTrimmed);
      i += 1;
    }

    blocks.push(
      <p
        key={`p-${i}`}
        className="text-sm leading-6 text-slate-800 dark:text-slate-200"
      >
        {renderInline(paraLines.join(" "))}
      </p>,
    );
  }

  return <div className="space-y-3">{blocks}</div>;
}
