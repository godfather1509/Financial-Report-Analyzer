from typing import Literal
from pydantic import BaseModel, Field

# These classes describe the exact shape of the JSON data sent to and from the frontend.
# FastAPI uses them to check incoming data automatically and format outgoing responses.


class HealthCheckResponse(BaseModel):
    """Data sent back when the frontend checks if the backend is running."""

    status: Literal["ok", "degraded", "down"]
    version: str
    timestamp: str


class PdfUploadResponse(BaseModel):
    """Information sent back after the user uploads a PDF file."""

    documentId: str
    fileName: str
    fileSize: int
    mimeType: str
    pageCount: int | None = None
    uploadedAt: str


class PromptRequest(BaseModel):
    """Data the frontend must send when submitting a prompt for an uploaded PDF."""

    # Both documentId and prompt must have at least 1 character.
    documentId: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    model: str | None = None
    temperature: float | None = None


class PdfCitation(BaseModel):
    """Page reference and text quote (ready for future PDF analysis features)."""

    page: int
    excerpt: str


class PromptResponse(BaseModel):
    """Result sent back to the frontend after running a prompt."""

    output: str
    documentId: str
    model: str | None = None
    tokensUsed: int | None = None
    processingTimeMs: int | None = None
    citations: list[PdfCitation] | None = None
    createdAt: str


JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class PromptJobStartResponse(BaseModel):
    """Immediate reply returned when a prompt job starts in the background."""

    jobId: str
    status: JobStatus


class PromptJobStatusResponse(BaseModel):
    """Current status, live progress message, and final output of a background prompt job."""

    jobId: str
    status: JobStatus
    progressMessage: str | None = None
    result: PromptResponse | None = None
    error: str | None = None
