"use client";

import { useState } from "react";
import {
  AlertIcon,
  CheckIcon,
  CopyIcon,
  FilePdfIcon,
  SpinnerIcon,
} from "@/components/Icons";
import { MarkdownOutput } from "@/components/MarkdownOutput";
import { formatTimestamp } from "@/lib/format";
import type { PromptHistoryItem, PromptResponse } from "@/types/pdf";

interface OutputPanelProps {
  output: PromptResponse | null;
  error: {
    message: string;
    endpoint?: string;
    status?: number;
  } | null;
  isLoading: boolean;
  progressMessage?: string | null;
  history: PromptHistoryItem[];
  onSelectHistory: (item: PromptHistoryItem) => void;
  onClearOutput: () => void;
}

export function OutputPanel({
  output,
  error,
  isLoading,
  progressMessage,
  history,
  onSelectHistory,
  onClearOutput,
}: OutputPanelProps) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    if (!output?.output) return;
    try {
      await navigator.clipboard.writeText(output.output);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be unavailable in restricted contexts.
    }
  };

  return (
    <section className="flex h-full flex-col rounded-lg border border-slate-300 bg-white p-5 shadow-2xs dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:text-slate-400">
            Step 03
          </p>
          <h2 className="mt-0.5 text-sm font-semibold text-slate-900 dark:text-slate-100">
            Generated Output
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Analytical response and referenced document citations.
          </p>
        </div>

        {output && !isLoading && (
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {copied ? (
                <>
                  <CheckIcon className="h-3.5 w-3.5 text-emerald-700 dark:text-emerald-400" />
                  Copied
                </>
              ) : (
                <>
                  <CopyIcon className="h-3.5 w-3.5" />
                  Copy
                </>
              )}
            </button>
            <button
              type="button"
              onClick={onClearOutput}
              className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              Clear
            </button>
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col">
        {isLoading ? (
          <div className="flex flex-1 flex-col items-center justify-center rounded-md border border-dashed border-slate-300 bg-slate-50/70 px-6 py-16 text-center dark:border-slate-800 dark:bg-slate-950/40">
            <SpinnerIcon className="mb-3 h-6 w-6 animate-spin text-slate-700 dark:text-slate-300" />
            <p className="text-sm font-medium text-slate-800 dark:text-slate-200">
              Processing document inquiry…
            </p>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {progressMessage || "Awaiting response from the API endpoint."}
            </p>
          </div>
        ) : error ? (
          <div
            role="alert"
            className="rounded-md border border-red-300 bg-red-50/90 p-4 text-sm text-red-950 dark:border-red-900/70 dark:bg-red-950/40 dark:text-red-200"
          >
            <div className="flex items-start gap-2.5">
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0 text-red-700 dark:text-red-400" />
              <div className="min-w-0 space-y-1.5">
                <p className="font-semibold">API request failed</p>
                <p className="text-xs leading-relaxed text-red-900 dark:text-red-300">
                  {error.message}
                </p>
                {error.endpoint && (
                  <p className="break-all font-mono text-[11px] text-red-800/90 dark:text-red-300/80">
                    Endpoint: {error.endpoint}
                    {typeof error.status === "number" && error.status > 0
                      ? ` (HTTP ${error.status})`
                      : ""}
                  </p>
                )}
              </div>
            </div>
          </div>
        ) : output ? (
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2 text-[11px] text-slate-600 dark:text-slate-400">
              {output.model && (
                <span className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 font-mono dark:border-slate-700 dark:bg-slate-950">
                  {output.model}
                </span>
              )}
              {typeof output.tokensUsed === "number" && (
                <span className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 font-mono dark:border-slate-700 dark:bg-slate-950">
                  {output.tokensUsed.toLocaleString()} tokens
                </span>
              )}
              {typeof output.processingTimeMs === "number" && (
                <span className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 font-mono dark:border-slate-700 dark:bg-slate-950">
                  {(output.processingTimeMs / 1000).toFixed(2)}s
                </span>
              )}
              <span className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 font-mono dark:border-slate-700 dark:bg-slate-950">
                {formatTimestamp(output.createdAt)}
              </span>
            </div>

            <div className="rounded-md border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/60">
              <MarkdownOutput content={output.output} />
            </div>

            {output.citations && output.citations.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:text-slate-400">
                  Document Citations
                </h3>
                <ul className="space-y-2">
                  {output.citations.map((citation, index) => (
                    <li
                      key={`${citation.page}-${index}`}
                      className="rounded-md border border-slate-200 bg-white p-3 text-xs dark:border-slate-800 dark:bg-slate-950/60"
                    >
                      <span className="mb-1 inline-block rounded border border-slate-300 bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
                        Page {citation.page}
                      </span>
                      <p className="leading-relaxed text-slate-600 dark:text-slate-300">
                        {citation.excerpt}
                      </p>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center rounded-md border border-dashed border-slate-300 bg-slate-50/50 px-6 py-16 text-center dark:border-slate-800 dark:bg-slate-950/30">
            <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-md border border-slate-300 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400">
              <FilePdfIcon className="h-5 w-5" />
            </div>
            <p className="text-sm font-medium text-slate-800 dark:text-slate-200">
              Awaiting Analysis
            </p>
            <p className="mt-1 max-w-xs text-xs leading-relaxed text-slate-500 dark:text-slate-400">
              Upload a PDF document and submit a prompt to display the API
              response here.
            </p>
          </div>
        )}
      </div>

      {history.length > 0 && (
        <div className="mt-5 border-t border-slate-200 pt-4 dark:border-slate-800">
          <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:text-slate-400">
            Session Log ({history.length})
          </h3>
          <div className="flex max-h-40 flex-col gap-1.5 overflow-y-auto pr-1">
            {history.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectHistory(item)}
                className="flex items-center justify-between gap-3 rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2 text-left text-xs transition-colors hover:border-slate-400 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-950/40 dark:hover:border-slate-600 dark:hover:bg-slate-800/60"
              >
                <span className="truncate font-medium text-slate-800 dark:text-slate-200">
                  {item.prompt}
                </span>
                <span className="shrink-0 font-mono text-[11px] text-slate-400">
                  {item.fileName}
                </span>
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
