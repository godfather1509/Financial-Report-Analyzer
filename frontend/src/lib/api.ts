import type {
  HealthCheckResponse,
  PdfUploadResponse,
  PromptJobStartResponse,
  PromptJobStatusResponse,
  PromptRequest,
  PromptResponse,
} from "@/types/pdf";

export const API_ENDPOINTS = {
  health: "/api/health",
  uploadPdf: "/api/pdf/upload",
  submitPrompt: "/api/pdf/prompt",
  submitPromptAsync: "/api/pdf/prompt/async",
  analyzePdf: "/api/pdf/analyze",
  analyzePdfAsync: "/api/pdf/analyze/async",
  promptJob: (jobId: string) =>
    `/api/pdf/jobs/${encodeURIComponent(jobId)}`,
  deletePdf: (documentId: string) =>
    `/api/pdf/${encodeURIComponent(documentId)}`,
} as const;

export class ApiError extends Error {
  readonly status: number;
  readonly endpoint: string;
  readonly details?: unknown;

  constructor(
    message: string,
    options: { status: number; endpoint: string; details?: unknown },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options.status;
    this.endpoint = options.endpoint;
    this.details = options.details;
  }
}

export interface RequestOptions {
  signal?: AbortSignal;
  baseUrl?: string;
}

/**
 * Returns the configured backend base URL without a trailing slash.
 * Defaults to "" (same-origin relative paths) when NEXT_PUBLIC_API_BASE_URL is unset.
 */
export function getApiBaseUrl(override?: string): string {
  const raw = override ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
  return raw.trim().replace(/\/+$/, "");
}

export function buildApiUrl(path: string, baseUrlOverride?: string): string {
  const base = getApiBaseUrl(baseUrlOverride);
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${base}${normalizedPath}`;
}

async function parseErrorDetails(response: Response): Promise<{
  message: string;
  details?: unknown;
}> {
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      const payload = (await response.json()) as Record<string, unknown>;
      const serverMessage =
        typeof payload.error === "string"
          ? payload.error
          : typeof payload.message === "string"
            ? payload.message
            : typeof payload.detail === "string"
              ? payload.detail
              : null;
      return {
        message:
          serverMessage ??
          `Request failed with status ${response.status} (${response.statusText || "Error"})`,
        details: payload,
      };
    } catch {
      // Fall through to generic status message when JSON parsing fails.
    }
  }

  try {
    const text = (await response.text()).trim();
    if (text && !text.startsWith("<!DOCTYPE") && !text.startsWith("<html")) {
      return { message: text, details: text };
    }
  } catch {
    // Ignore body read failures.
  }

  if (response.status === 404) {
    return {
      message:
        "Endpoint not found (404). Make sure your backend API server is running and implements this route.",
    };
  }

  return {
    message: `Request failed with status ${response.status} (${response.statusText || "Error"})`,
  };
}

async function performRequest(
  path: string,
  init: RequestInit,
  options?: RequestOptions,
): Promise<Response> {
  const url = buildApiUrl(path, options?.baseUrl);

  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      signal: options?.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    const reason = err instanceof Error ? err.message : "Network error";
    throw new ApiError(
      `Unable to reach backend at ${url} (${reason}).`,
      { status: 0, endpoint: url, details: err },
    );
  }

  if (!response.ok) {
    const { message, details } = await parseErrorDetails(response);
    throw new ApiError(message, {
      status: response.status,
      endpoint: url,
      details,
    });
  }

  return response;
}

async function requestJson<T>(
  path: string,
  init: RequestInit,
  options?: RequestOptions,
): Promise<T> {
  const response = await performRequest(path, init, options);
  return (await response.json()) as T;
}

/**
 * Uploads a PDF file to the backend via multipart/form-data (`POST /api/pdf/upload`).
 */
export async function uploadPdf(
  file: File,
  options?: RequestOptions,
): Promise<PdfUploadResponse> {
  const formData = new FormData();
  formData.append("file", file, file.name);

  return requestJson<PdfUploadResponse>(
    API_ENDPOINTS.uploadPdf,
    {
      method: "POST",
      body: formData,
    },
    options,
  );
}

/**
 * Sends a prompt against a previously uploaded PDF document (`POST /api/pdf/prompt`).
 */
export async function submitPrompt(
  payload: PromptRequest,
  options?: RequestOptions,
): Promise<PromptResponse> {
  return requestJson<PromptResponse>(
    API_ENDPOINTS.submitPrompt,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
    },
    options,
  );
}

/**
 * Single-call alternative that sends both the PDF file and prompt together (`POST /api/pdf/analyze`).
 */
export async function analyzePdfWithPrompt(
  file: File,
  prompt: string,
  options?: RequestOptions & { model?: string; temperature?: number },
): Promise<PromptResponse> {
  const formData = new FormData();
  formData.append("file", file, file.name);
  formData.append("prompt", prompt);
  if (options?.model) formData.append("model", options.model);
  if (typeof options?.temperature === "number") {
    formData.append("temperature", String(options.temperature));
  }

  return requestJson<PromptResponse>(
    API_ENDPOINTS.analyzePdf,
    {
      method: "POST",
      body: formData,
    },
    options,
  );
}

/**
 * Deletes an uploaded PDF document from the backend (`DELETE /api/pdf/:documentId`).
 */
export async function deletePdf(
  documentId: string,
  options?: RequestOptions,
): Promise<void> {
  await performRequest(
    API_ENDPOINTS.deletePdf(documentId),
    { method: "DELETE" },
    options,
  );
}

/**
 * Checks whether the backend API is reachable (`GET /api/health`).
 */
export async function checkBackendHealth(
  options?: RequestOptions,
): Promise<HealthCheckResponse> {
  return requestJson<HealthCheckResponse>(
    API_ENDPOINTS.health,
    {
      method: "GET",
      headers: { Accept: "application/json" },
    },
    options,
  );
}

function waitForPollDelay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

async function pollJobUntilDone(
  jobId: string,
  options?: RequestOptions & {
    onProgress?: (message: string) => void;
    pollIntervalMs?: number;
  },
): Promise<PromptResponse> {
  const interval = options?.pollIntervalMs ?? 1500;
  const jobPath = API_ENDPOINTS.promptJob(jobId);

  try {
    while (true) {
      const statusResp = await requestJson<PromptJobStatusResponse>(
        jobPath,
        { method: "GET", headers: { Accept: "application/json" } },
        options,
      );

      if (statusResp.progressMessage) {
        options?.onProgress?.(statusResp.progressMessage);
      }

      if (statusResp.status === "completed" && statusResp.result) {
        return statusResp.result;
      }

      if (statusResp.status === "failed") {
        throw new ApiError(
          statusResp.error || "Analysis job failed on the backend.",
          {
            status: 500,
            endpoint: buildApiUrl(jobPath, options?.baseUrl),
          },
        );
      }

      if (statusResp.status === "cancelled") {
        throw new DOMException("Aborted", "AbortError");
      }

      await waitForPollDelay(interval, options?.signal);
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      void performRequest(jobPath, { method: "DELETE" }, { baseUrl: options?.baseUrl }).catch(() => {});
    }
    throw err;
  }
}

/**
 * Starts prompt analysis in the background and polls until completion so long CPU runs never time out.
 */
export async function submitPromptWithPolling(
  payload: PromptRequest,
  options?: RequestOptions & { onProgress?: (message: string) => void },
): Promise<PromptResponse> {
  const start = await requestJson<PromptJobStartResponse>(
    API_ENDPOINTS.submitPromptAsync,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    options,
  );
  return pollJobUntilDone(start.jobId, options);
}

/**
 * Starts single-request PDF upload + prompt analysis in the background and polls until completion.
 */
export async function analyzePdfWithPolling(
  file: File,
  prompt: string,
  options?: RequestOptions & {
    model?: string;
    temperature?: number;
    onProgress?: (message: string) => void;
  },
): Promise<PromptResponse> {
  const formData = new FormData();
  formData.append("file", file, file.name);
  formData.append("prompt", prompt);
  if (options?.model) formData.append("model", options.model);
  if (typeof options?.temperature === "number") {
    formData.append("temperature", String(options.temperature));
  }

  const start = await requestJson<PromptJobStartResponse>(
    API_ENDPOINTS.analyzePdfAsync,
    {
      method: "POST",
      body: formData,
    },
    options,
  );
  return pollJobUntilDone(start.jobId, options);
}
