"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { OutputPanel } from "@/components/OutputPanel";
import { PdfUploadPanel } from "@/components/PdfUploadPanel";
import { PromptPanel } from "@/components/PromptPanel";
import {
  analyzePdfWithPolling,
  ApiError,
  checkBackendHealth,
  deletePdf,
  getApiBaseUrl,
  submitPromptWithPolling,
  uploadPdf,
} from "@/lib/api";
import { validatePdfFile } from "@/lib/format";
import type {
  PdfUploadResponse,
  PromptHistoryItem,
  PromptResponse,
  UploadStatus,
} from "@/types/pdf";

type BackendStatus = "checking" | "online" | "offline";

export function PdfWorkspace() {
  const [file, setFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [uploadedDoc, setUploadedDoc] = useState<PdfUploadResponse | null>(
    null,
  );
  const [uploadStatus, setUploadStatus] = useState<UploadStatus>("idle");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const [prompt, setPrompt] = useState("");
  const [output, setOutput] = useState<PromptResponse | null>(null);
  const [submitError, setSubmitError] = useState<{
    message: string;
    endpoint?: string;
    status?: number;
  } | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [progressMessage, setProgressMessage] = useState<string | null>(null);
  const [history, setHistory] = useState<PromptHistoryItem[]>([]);

  const [backendStatus, setBackendStatus] = useState<BackendStatus>("checking");

  const uploadControllerRef = useRef<AbortController | null>(null);
  const promptControllerRef = useRef<AbortController | null>(null);

  const verifyBackend = useCallback(async () => {
    setBackendStatus("checking");
    try {
      const health = await checkBackendHealth();
      setBackendStatus(health.status === "down" ? "offline" : "online");
    } catch {
      setBackendStatus("offline");
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    checkBackendHealth()
      .then((health) => {
        if (!cancelled) {
          setBackendStatus(health.status === "down" ? "offline" : "online");
        }
      })
      .catch(() => {
        if (!cancelled) {
          setBackendStatus("offline");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  useEffect(() => {
    const uploadController = uploadControllerRef;
    const promptController = promptControllerRef;
    return () => {
      uploadController.current?.abort();
      promptController.current?.abort();
    };
  }, []);

  const performUpload = useCallback(async (targetFile: File) => {
    uploadControllerRef.current?.abort();
    const controller = new AbortController();
    uploadControllerRef.current = controller;

    setUploadStatus("uploading");
    setUploadError(null);

    try {
      const result = await uploadPdf(targetFile, { signal: controller.signal });
      setUploadedDoc(result);
      setUploadStatus("uploaded");
      setBackendStatus("online");
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setUploadedDoc(null);
      setUploadStatus("error");
      setUploadError(
        err instanceof Error ? err.message : "Failed to upload PDF.",
      );
    }
  }, []);

  const handleSelectFile = useCallback(
    (nextFile: File) => {
      const validation = validatePdfFile(nextFile);
      if (validation) {
        setValidationError(validation);
        return;
      }

      setValidationError(null);
      setSubmitError(null);

      if (uploadedDoc?.documentId) {
        void deletePdf(uploadedDoc.documentId).catch(() => {});
      }

      setPreviewUrl(URL.createObjectURL(nextFile));
      setFile(nextFile);
      setUploadedDoc(null);
      void performUpload(nextFile);
    },
    [performUpload, uploadedDoc],
  );

  const handleRemoveFile = useCallback(() => {
    uploadControllerRef.current?.abort();
    promptControllerRef.current?.abort();

    if (uploadedDoc?.documentId) {
      void deletePdf(uploadedDoc.documentId).catch(() => {});
    }

    setPreviewUrl(null);
    setFile(null);
    setUploadedDoc(null);
    setUploadStatus("idle");
    setUploadError(null);
    setValidationError(null);
    setIsSubmitting(false);
  }, [uploadedDoc]);

  const handleRetryUpload = useCallback(() => {
    if (!file) return;
    void performUpload(file);
  }, [file, performUpload]);

  const handleSubmit = useCallback(async () => {
    if (!file || !prompt.trim()) return;

    promptControllerRef.current?.abort();
    const controller = new AbortController();
    promptControllerRef.current = controller;

    setIsSubmitting(true);
    setProgressMessage("Starting background analysis...");
    setSubmitError(null);

    try {
      const response = uploadedDoc?.documentId
        ? await submitPromptWithPolling(
            {
              documentId: uploadedDoc.documentId,
              prompt: prompt.trim(),
            },
            {
              signal: controller.signal,
              onProgress: setProgressMessage,
            },
          )
        : await analyzePdfWithPolling(file, prompt.trim(), {
            signal: controller.signal,
            onProgress: setProgressMessage,
          });

      setOutput(response);
      setBackendStatus("online");
      setHistory((prev) => [
        {
          id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
          fileName: file.name,
          prompt: prompt.trim(),
          response,
        },
        ...prev,
      ]);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      if (err instanceof ApiError) {
        setSubmitError({
          message: err.message,
          endpoint: err.endpoint,
          status: err.status,
        });
      } else {
        setSubmitError({
          message:
            err instanceof Error
              ? err.message
              : "Unexpected error while calling API.",
        });
      }
    } finally {
      setIsSubmitting(false);
      setProgressMessage(null);
    }
  }, [file, prompt, uploadedDoc]);

  const handleCancelSubmit = useCallback(() => {
    promptControllerRef.current?.abort();
    setIsSubmitting(false);
    setProgressMessage(null);
  }, []);

  const configuredBaseUrl = getApiBaseUrl();

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-4 py-8 sm:px-6 lg:px-8">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-300 pb-5 dark:border-slate-800">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500 dark:text-slate-400">
            PDF Inquiry System
          </p>
          <h1 className="mt-1 font-serif text-2xl font-semibold tracking-tight text-slate-900 dark:text-slate-50">
            Financial Report Analyzer
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Upload a PDF document, submit an analytical prompt, and review the
            generated response.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex items-center gap-2 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
            <span
              className={`h-2 w-2 rounded-full ${
                backendStatus === "online"
                  ? "bg-emerald-600 dark:bg-emerald-500"
                  : backendStatus === "checking"
                    ? "animate-pulse bg-amber-600 dark:bg-amber-400"
                    : "bg-slate-400"
              }`}
            />
            <span>
              API Status:{" "}
              <strong className="font-semibold text-slate-900 dark:text-slate-100">
                {backendStatus === "online"
                  ? "Connected"
                  : backendStatus === "checking"
                    ? "Checking…"
                    : "Disconnected"}
              </strong>
            </span>
            <span className="hidden font-mono text-[11px] text-slate-400 sm:inline">
              ({configuredBaseUrl || "same-origin /api"})
            </span>
          </div>

          <button
            type="button"
            onClick={() => void verifyBackend()}
            className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Verify Connection
          </button>
        </div>
      </header>

      <div className="grid flex-1 grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="flex flex-col gap-6 lg:col-span-5">
          <PdfUploadPanel
            file={file}
            previewUrl={previewUrl}
            uploadedDoc={uploadedDoc}
            uploadStatus={uploadStatus}
            uploadError={uploadError}
            validationError={validationError}
            onSelectFile={handleSelectFile}
            onRetryUpload={handleRetryUpload}
            onRemoveFile={handleRemoveFile}
          />

          <PromptPanel
            prompt={prompt}
            hasFile={Boolean(file)}
            isSubmitting={isSubmitting}
            onPromptChange={setPrompt}
            onSubmit={() => void handleSubmit()}
            onCancel={handleCancelSubmit}
          />
        </div>

        <div className="lg:col-span-7">
          <OutputPanel
            output={output}
            error={submitError}
            isLoading={isSubmitting}
            progressMessage={progressMessage}
            history={history}
            onSelectHistory={(item) => {
              setPrompt(item.prompt);
              setOutput(item.response);
              setSubmitError(null);
            }}
            onClearOutput={() => {
              setOutput(null);
              setSubmitError(null);
            }}
          />
        </div>
      </div>
    </div>
  );
}
