"use client";

import { useRef, useState } from "react";
import {
  AlertIcon,
  CheckIcon,
  EyeIcon,
  FilePdfIcon,
  SpinnerIcon,
  TrashIcon,
  UploadIcon,
} from "@/components/Icons";
import { formatBytes, MAX_PDF_SIZE_BYTES } from "@/lib/format";
import type { PdfUploadResponse, UploadStatus } from "@/types/pdf";

interface PdfUploadPanelProps {
  file: File | null;
  previewUrl: string | null;
  uploadedDoc: PdfUploadResponse | null;
  uploadStatus: UploadStatus;
  uploadError: string | null;
  validationError: string | null;
  onSelectFile: (file: File) => void;
  onRetryUpload: () => void;
  onRemoveFile: () => void;
}

const STATUS_BADGE: Record<
  UploadStatus,
  { label: string; className: string }
> = {
  idle: {
    label: "Staged locally",
    className:
      "bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
  },
  uploading: {
    label: "Uploading…",
    className:
      "bg-slate-100 text-slate-800 border-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700",
  },
  uploaded: {
    label: "Uploaded",
    className:
      "bg-emerald-50 text-emerald-800 border-emerald-300 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
  },
  error: {
    label: "Pending upload",
    className:
      "bg-amber-50 text-amber-900 border-amber-300 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800",
  },
};

export function PdfUploadPanel({
  file,
  previewUrl,
  uploadedDoc,
  uploadStatus,
  uploadError,
  validationError,
  onSelectFile,
  onRetryUpload,
  onRemoveFile,
}: PdfUploadPanelProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [showPreview, setShowPreview] = useState(false);

  const handleFiles = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    onSelectFile(files[0]);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    handleFiles(event.dataTransfer.files);
  };

  const badge = STATUS_BADGE[uploadStatus];

  return (
    <section className="rounded-lg border border-slate-300 bg-white p-5 shadow-2xs dark:border-slate-800 dark:bg-slate-900">
      <div className="mb-4 flex items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-slate-500 dark:text-slate-400">
            Step 01
          </p>
          <h2 className="mt-0.5 text-sm font-semibold text-slate-900 dark:text-slate-100">
            Document Upload
          </h2>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Attach a PDF file up to {formatBytes(MAX_PDF_SIZE_BYTES)} for
            analysis.
          </p>
        </div>
        {file && (
          <span
            className={`inline-flex items-center gap-1.5 rounded border px-2 py-0.5 text-[11px] font-medium ${badge.className}`}
          >
            {uploadStatus === "uploading" && (
              <SpinnerIcon className="h-3 w-3 animate-spin" />
            )}
            {uploadStatus === "uploaded" && <CheckIcon className="h-3 w-3" />}
            {badge.label}
          </span>
        )}
      </div>

      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        className="sr-only"
        aria-label="Choose a PDF file"
        onChange={(e) => {
          handleFiles(e.target.files);
          e.target.value = "";
        }}
      />

      {!file ? (
        <div
          role="button"
          tabIndex={0}
          onClick={() => inputRef.current?.click()}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              inputRef.current?.click();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          className={`flex cursor-pointer flex-col items-center justify-center rounded-md border border-dashed px-6 py-9 text-center transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-800 ${
            isDragging
              ? "border-slate-700 bg-slate-100 dark:border-slate-400 dark:bg-slate-800/70"
              : "border-slate-300 bg-slate-50/70 hover:border-slate-500 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950/50 dark:hover:border-slate-500"
          }`}
        >
          <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-md border border-slate-300 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
            <UploadIcon className="h-4 w-4" />
          </div>
          <p className="text-sm font-medium text-slate-800 dark:text-slate-200">
            Drag and drop a PDF document, or{" "}
            <span className="underline underline-offset-4 hover:text-slate-950 dark:hover:text-white">
              select a file
            </span>
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Accepted format: PDF · Maximum size: {formatBytes(MAX_PDF_SIZE_BYTES)}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-slate-200 bg-slate-50 p-3.5 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="flex min-w-0 items-center gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                <FilePdfIcon className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <p
                  className="truncate text-sm font-medium text-slate-900 dark:text-slate-100"
                  title={file.name}
                >
                  {file.name}
                </p>
                <p className="font-mono text-xs text-slate-500 dark:text-slate-400">
                  {formatBytes(file.size)}
                  {uploadedDoc?.pageCount
                    ? ` · ${uploadedDoc.pageCount} pages`
                    : ""}
                  {uploadedDoc?.documentId
                    ? ` · ID: ${uploadedDoc.documentId}`
                    : ""}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {previewUrl && (
                <button
                  type="button"
                  onClick={() => setShowPreview((prev) => !prev)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  <EyeIcon className="h-3.5 w-3.5" />
                  {showPreview ? "Hide Preview" : "Preview"}
                </button>
              )}
              <button
                type="button"
                onClick={() => inputRef.current?.click()}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                Replace
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowPreview(false);
                  onRemoveFile();
                }}
                aria-label="Remove PDF"
                className="inline-flex items-center justify-center rounded-md border border-slate-300 bg-white p-1.5 text-slate-600 transition-colors hover:border-red-300 hover:bg-red-50 hover:text-red-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 dark:hover:border-red-900 dark:hover:bg-red-950/60 dark:hover:text-red-400"
              >
                <TrashIcon className="h-4 w-4" />
              </button>
            </div>
          </div>

          {showPreview && previewUrl && (
            <div className="overflow-hidden rounded-md border border-slate-300 bg-slate-100 dark:border-slate-800 dark:bg-slate-950">
              <iframe
                src={previewUrl}
                title={`Preview of ${file.name}`}
                className="h-80 w-full"
              />
            </div>
          )}

          {uploadStatus === "error" && uploadError && (
            <div className="flex items-start justify-between gap-3 rounded-md border border-amber-300 bg-amber-50/90 px-3.5 py-2.5 text-xs text-amber-950 dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-200">
              <div className="flex items-start gap-2">
                <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <p className="font-semibold">Upload endpoint unavailable</p>
                  <p className="mt-0.5 text-amber-900/90 dark:text-amber-300/90">
                    {uploadError} The document remains staged locally so you may
                    retry or submit directly.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={onRetryUpload}
                className="shrink-0 rounded border border-amber-400 bg-white px-2.5 py-1 text-xs font-medium text-amber-950 hover:bg-amber-100 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100 dark:hover:bg-amber-900"
              >
                Retry
              </button>
            </div>
          )}
        </div>
      )}

      {validationError && (
        <div
          role="alert"
          className="mt-3 flex items-center gap-2 rounded-md border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs text-red-800 dark:border-red-900/70 dark:bg-red-950/40 dark:text-red-300"
        >
          <AlertIcon className="h-4 w-4 shrink-0" />
          <span>{validationError}</span>
        </div>
      )}
    </section>
  );
}
