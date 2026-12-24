from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Callable

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.config import ALLOWED_ORIGINS, MAX_PDF_SIZE_BYTES
from app.database import (
    DocumentRecord,
    delete_document,
    ensure_page_embeddings,
    get_document,
    get_document_pages,
    init_db,
    save_document,
    save_document_pages,
    save_prompt_run,
    utc_now_iso,
)
from app.embeddings import EmbeddingUnavailableError
from app.pdf_extractor import extract_pdf_pages
from app.processor import (
    AnalysisCancelledError,
    LlmServiceError,
    process_report_and_prompt,
)
from app.schemas import (
    HealthCheckResponse,
    JobStatus,
    PdfCitation,
    PdfUploadResponse,
    PromptJobStartResponse,
    PromptJobStatusResponse,
    PromptRequest,
    PromptResponse,
)

APP_VERSION = "0.1.0"
MAX_STORED_JOBS = 50


@dataclass
class _PromptJob:
    """Tracks a background prompt analysis job so the frontend can poll safely."""

    job_id: str
    status: JobStatus = "queued"
    progress_message: str = "Queued for analysis..."
    result: PromptResponse | None = None
    error: str | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)


_jobs: dict[str, _PromptJob] = {}
_jobs_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=2)


# Code inside `lifespan` runs once when the server starts up (and cleans up when it stops).
@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Make sure our SQLite database and tables are ready before any user makes a request.
    init_db()
    yield
    _executor.shutdown(wait=False, cancel_futures=True)


# Create the FastAPI web app.
app = FastAPI(
    title="Financial Report Analyzer API",
    version=APP_VERSION,
    lifespan=lifespan,
)

# Let the Next.js frontend (on a different port like 3000) call this backend (on port 8000).
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _validate_pdf_bytes(file_name: str, content_type: str, file_bytes: bytes) -> None:
    """Ensure uploaded bytes represent a non-empty PDF within the size limit."""
    is_pdf = content_type == "application/pdf" or file_name.lower().endswith(".pdf")
    if not is_pdf:
        raise HTTPException(
            status_code=400,
            detail="Only PDF files (.pdf) are supported.",
        )
    if not file_bytes:
        raise HTTPException(
            status_code=400,
            detail="The uploaded PDF file is empty.",
        )
    if len(file_bytes) > MAX_PDF_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="File size exceeds the 25 MB limit.",
        )


def _store_pdf_bytes(file_name: str, file_bytes: bytes) -> DocumentRecord:
    """Extract PDF pages, save to SQLite, and pre-index page embeddings if Ollama is running."""
    pages = extract_pdf_pages(file_bytes)
    document = save_document(
        file_name=file_name,
        mime_type="application/pdf",
        file_data=file_bytes,
    )
    save_document_pages(document.document_id, pages)
    try:
        ensure_page_embeddings(document.document_id)
    except EmbeddingUnavailableError as exc:
        # Don't fail upload if Ollama isn't running yet; embeddings can be computed at prompt time.
        print(f"[Embeddings Skipped On Upload] {exc}", flush=True)
    return document


async def _validate_and_store_pdf(file: UploadFile) -> DocumentRecord:
    """Read, validate, extract pages from, and save an uploaded PDF to SQLite."""
    file_name = file.filename or "report.pdf"
    content_type = file.content_type or "application/pdf"
    file_bytes = await file.read()
    _validate_pdf_bytes(file_name, content_type, file_bytes)

    try:
        return _store_pdf_bytes(file_name, file_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _run_prompt_pipeline(
    document: DocumentRecord,
    raw_prompt: str,
    *,
    model: str | None = None,
    temperature: float | None = None,
    on_progress: Callable[[str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> PromptResponse:
    """Send the saved report and prompt to our processor function, save to DB, and reply."""
    prompt = raw_prompt.strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt must not be empty.")

    started = time.perf_counter()
    try:
        analysis = process_report_and_prompt(
            document_id=document.document_id,
            file_name=document.file_name,
            report_bytes=document.file_data,
            prompt=prompt,
            model=model,
            temperature=temperature,
            on_progress=on_progress,
            should_cancel=should_cancel,
        )
    except LlmServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    run = save_prompt_run(
        document_id=document.document_id,
        prompt=prompt,
        output=analysis.output,
    )

    citations = [
        PdfCitation(page=c["page"], excerpt=c["excerpt"])
        for c in analysis.citations
    ] or None

    return PromptResponse(
        output=run.output,
        documentId=run.document_id,
        model=analysis.model,
        tokensUsed=analysis.tokens_used,
        processingTimeMs=elapsed_ms,
        citations=citations,
        createdAt=run.created_at,
    )


def _create_job(initial_message: str) -> _PromptJob:
    job = _PromptJob(job_id=uuid.uuid4().hex, progress_message=initial_message)
    with _jobs_lock:
        _jobs[job.job_id] = job
        # Trim oldest finished jobs so memory stays bounded.
        if len(_jobs) > MAX_STORED_JOBS:
            oldest_done = [
                jid
                for jid, j in _jobs.items()
                if j.status in ("completed", "failed", "cancelled")
            ]
            for jid in oldest_done[: len(_jobs) - MAX_STORED_JOBS]:
                _jobs.pop(jid, None)
    return job


def _update_job(
    job: _PromptJob,
    *,
    status: JobStatus | None = None,
    progress_message: str | None = None,
    result: PromptResponse | None = None,
    error: str | None = None,
) -> None:
    with _jobs_lock:
        if status is not None:
            job.status = status
        if progress_message is not None:
            job.progress_message = progress_message
        if result is not None:
            job.result = result
        if error is not None:
            job.error = error


def _execute_background_prompt(
    job: _PromptJob,
    *,
    document: DocumentRecord | None,
    raw_file_name: str | None,
    raw_file_bytes: bytes | None,
    prompt: str,
    model: str | None,
    temperature: float | None,
) -> None:
    """Worker run in the background threadpool for async prompt jobs."""
    try:
        if job.cancel_event.is_set():
            _update_job(job, status="cancelled", progress_message="Cancelled.")
            return

        _update_job(job, status="running")

        target_doc = document
        if target_doc is None:
            assert raw_file_name is not None and raw_file_bytes is not None
            _update_job(job, progress_message="Extracting PDF pages...")
            target_doc = _store_pdf_bytes(raw_file_name, raw_file_bytes)

        response = _run_prompt_pipeline(
            target_doc,
            prompt,
            model=model,
            temperature=temperature,
            on_progress=lambda msg: _update_job(job, progress_message=msg),
            should_cancel=job.cancel_event.is_set,
        )
        _update_job(
            job,
            status="completed",
            progress_message="Analysis complete.",
            result=response,
        )
    except AnalysisCancelledError:
        _update_job(job, status="cancelled", progress_message="Cancelled by user.")
    except HTTPException as exc:
        _update_job(job, status="failed", error=str(exc.detail))
    except Exception as exc:
        _update_job(job, status="failed", error=str(exc))


@app.get("/api/health", response_model=HealthCheckResponse)
def health_check() -> HealthCheckResponse:
    """Simple endpoint so the frontend can check whether the backend server is online."""
    return HealthCheckResponse(
        status="ok",
        version=APP_VERSION,
        timestamp=utc_now_iso(),
    )


@app.post("/api/pdf/upload", response_model=PdfUploadResponse)
async def upload_pdf(file: UploadFile = File(...)) -> PdfUploadResponse:
    """Receive a PDF file from the frontend, save it in SQLite, and return its new ID."""
    document = await _validate_and_store_pdf(file)
    page_count = len(get_document_pages(document.document_id))
    return PdfUploadResponse(
        documentId=document.document_id,
        fileName=document.file_name,
        fileSize=document.file_size,
        mimeType=document.mime_type,
        pageCount=page_count,
        uploadedAt=document.uploaded_at,
    )


@app.post("/api/pdf/prompt", response_model=PromptResponse)
def submit_prompt(payload: PromptRequest) -> PromptResponse:
    """Synchronous prompt endpoint (kept for direct API clients)."""
    document = get_document(payload.documentId)
    if document is None:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{payload.documentId}' was not found.",
        )
    return _run_prompt_pipeline(
        document,
        payload.prompt,
        model=payload.model,
        temperature=payload.temperature,
    )


@app.post("/api/pdf/prompt/async", response_model=PromptJobStartResponse)
async def start_prompt_job(payload: PromptRequest) -> PromptJobStartResponse:
    """Start prompt analysis in the background and return a jobId immediately (prevents timeouts)."""
    if not payload.prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt must not be empty.")

    document = get_document(payload.documentId)
    if document is None:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{payload.documentId}' was not found.",
        )

    job = _create_job("Starting document analysis...")
    _executor.submit(
        _execute_background_prompt,
        job,
        document=document,
        raw_file_name=None,
        raw_file_bytes=None,
        prompt=payload.prompt,
        model=payload.model,
        temperature=payload.temperature,
    )
    return PromptJobStartResponse(jobId=job.job_id, status=job.status)


@app.post("/api/pdf/analyze", response_model=PromptResponse)
async def analyze_pdf_with_prompt(
    file: UploadFile = File(...),
    prompt: str = Form(...),
    model: str | None = Form(None),
    temperature: float | None = Form(None),
) -> PromptResponse:
    """Synchronous single-request route accepting both PDF and prompt."""
    document = await _validate_and_store_pdf(file)
    return _run_prompt_pipeline(
        document,
        prompt,
        model=model,
        temperature=temperature,
    )


@app.post("/api/pdf/analyze/async", response_model=PromptJobStartResponse)
async def start_analyze_job(
    file: UploadFile = File(...),
    prompt: str = Form(...),
    model: str | None = Form(None),
    temperature: float | None = Form(None),
) -> PromptJobStartResponse:
    """Background single-request route accepting PDF + prompt and returning jobId immediately."""
    if not prompt.strip():
        raise HTTPException(status_code=400, detail="Prompt must not be empty.")

    file_name = file.filename or "report.pdf"
    content_type = file.content_type or "application/pdf"
    file_bytes = await file.read()
    _validate_pdf_bytes(file_name, content_type, file_bytes)

    job = _create_job("Extracting PDF pages...")
    _executor.submit(
        _execute_background_prompt,
        job,
        document=None,
        raw_file_name=file_name,
        raw_file_bytes=file_bytes,
        prompt=prompt,
        model=model,
        temperature=temperature,
    )
    return PromptJobStartResponse(jobId=job.job_id, status=job.status)


@app.get("/api/pdf/jobs/{job_id}", response_model=PromptJobStatusResponse)
async def get_prompt_job(job_id: str) -> PromptJobStatusResponse:
    """Poll the status, live progress message, and final result of a background job."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail=f"Job '{job_id}' was not found.",
            )
        return PromptJobStatusResponse(
            jobId=job.job_id,
            status=job.status,
            progressMessage=job.progress_message,
            result=job.result,
            error=job.error,
        )


@app.delete("/api/pdf/jobs/{job_id}", status_code=204)
async def cancel_prompt_job(job_id: str) -> None:
    """Signal a running background job to stop."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail=f"Job '{job_id}' was not found.",
            )
        job.cancel_event.set()
        if job.status == "queued":
            job.status = "cancelled"
            job.progress_message = "Cancelled by user."


@app.delete("/api/pdf/{document_id}", status_code=204)
def remove_pdf(document_id: str) -> None:
    """Remove an uploaded PDF (and its prompt history) from SQLite."""
    deleted = delete_document(document_id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{document_id}' was not found.",
        )
