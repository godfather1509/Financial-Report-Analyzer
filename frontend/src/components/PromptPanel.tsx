"use client";

import { SendIcon, SpinnerIcon } from "@/components/Icons";

interface PromptPanelProps {
  prompt: string;
  hasFile: boolean;
  isSubmitting: boolean;
  onPromptChange: (value: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
}

export function PromptPanel({
  prompt,
  hasFile,
  isSubmitting,
  onPromptChange,
  onSubmit,
  onCancel,
}: PromptPanelProps) {
  const trimmedLength = prompt.trim().length;
  const canSubmit = hasFile && trimmedLength > 0 && !isSubmitting;

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && canSubmit) {
      event.preventDefault();
      onSubmit();
    }
  };

  return (
    <section className="rounded-lg border border-slate-300 bg-white p-5 shadow-2xs dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-4 flex items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:text-slate-400">
            Step 02
          </p>
          <h2 className="mt-0.5 text-sm font-semibold text-slate-900 dark:text-slate-100">
            Analysis Prompt
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Specify instructions or questions for the uploaded document.
          </p>
        </div>
        <span className="font-mono text-xs text-slate-400 dark:text-slate-500">
          {prompt.length} chars
        </span>
      </div>

      <textarea
        value={prompt}
        onChange={(e) => onPromptChange(e.target.value)}
        onKeyDown={handleKeyDown}
        rows={6}
        placeholder="Enter instructions or inquiries regarding the uploaded PDF document..."
        aria-label="Prompt for PDF"
        disabled={isSubmitting}
        className="w-full resize-y rounded-md border border-slate-300 bg-slate-50/50 px-3.5 py-3 text-sm leading-relaxed text-slate-900 placeholder:text-slate-400 focus:border-slate-700 focus:bg-white focus:ring-2 focus:ring-slate-700/15 focus:outline-none disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950/60 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-slate-400 dark:focus:bg-slate-950"
      />

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {!hasFile
            ? "Upload a PDF document above before submitting."
            : "Press Ctrl + Enter or Cmd + Enter to submit."}
        </p>

        <div className="flex items-center gap-2">
          {prompt.length > 0 && !isSubmitting && (
            <button
              type="button"
              onClick={() => onPromptChange("")}
              className="rounded-md px-3 py-2 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
            >
              Clear
            </button>
          )}

          {isSubmitting ? (
            <button
              type="button"
              onClick={onCancel}
              className="inline-flex items-center gap-2 rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <SpinnerIcon className="h-4 w-4 animate-spin" />
              Cancel Request
            </button>
          ) : (
            <button
              type="button"
              disabled={!canSubmit}
              onClick={onSubmit}
              className="inline-flex items-center gap-2 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-500 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white dark:disabled:bg-slate-800 dark:disabled:text-slate-500"
            >
              <SendIcon className="h-4 w-4" />
              Submit Prompt
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
