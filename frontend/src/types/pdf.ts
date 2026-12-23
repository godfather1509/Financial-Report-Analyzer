export type UploadStatus = "idle" | "uploading" | "uploaded" | "error";

export interface PdfUploadResponse {
  documentId: string;
  fileName: string;
  fileSize: number;
  mimeType: string;
  pageCount?: number;
  uploadedAt: string;
}

export interface PromptRequest {
  documentId: string;
  prompt: string;
  model?: string;
  temperature?: number;
}

export interface PdfCitation {
  page: number;
  excerpt: string;
}

export interface PromptResponse {
  output: string;
  documentId: string;
  model?: string;
  tokensUsed?: number;
  processingTimeMs?: number;
  citations?: PdfCitation[];
  createdAt: string;
}

export interface HealthCheckResponse {
  status: "ok" | "degraded" | "down";
  version?: string;
  timestamp?: string;
}

export interface PromptHistoryItem {
  id: string;
  fileName: string;
  prompt: string;
  response: PromptResponse;
}

export type PromptJobStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export interface PromptJobStartResponse {
  jobId: string;
  status: PromptJobStatus;
}

export interface PromptJobStatusResponse {
  jobId: string;
  status: PromptJobStatus;
  progressMessage?: string | null;
  result?: PromptResponse | null;
  error?: string | null;
}
