# Financial Report Analyzer — Backend

FastAPI backend with SQLite storage, PDF page extraction, Python financial calculation tools, and local Ollama (`qwen2.5:7b`) tool-calling support.

## Setup & Run

Make sure Ollama is running and your model is pulled (for example `ollama pull qwen2.5:7b`), then:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

(Under the hood, `main.py` starts Uvicorn for you. You can also run `uvicorn app.main:app --reload --port 8000` directly.)

The SQLite database is created automatically at `backend/data/reports.db` on startup.

## Optional Environment Variables

- `OLLAMA_BASE_URL` — defaults to `http://127.0.0.1:11434`
- `OLLAMA_MODEL` — defaults to `qwen2.5:7b`
- `OLLAMA_TIMEOUT_SECONDS` — defaults to `180`
- `MAX_TOOL_STEPS` — defaults to `6`

## Endpoints

- `GET /api/health` — API health check
- `POST /api/pdf/upload` — Accepts a PDF file (`multipart/form-data`), extracts pages, stores file + pages in SQLite (`documents`, `document_pages`), and returns `{ documentId, fileName, fileSize, mimeType, pageCount, uploadedAt }`
- `POST /api/pdf/prompt` — Accepts `{ documentId, prompt }`, runs the Ollama tool-calling loop with `financial_tools` + `report_tools`, saves the run in SQLite (`prompt_runs`), and returns `{ output, documentId, model, tokensUsed, processingTimeMs, citations, createdAt }`
- `POST /api/pdf/analyze` — Single-request alternative accepting `file` + `prompt` (`multipart/form-data`)
- `DELETE /api/pdf/{document_id}` — Deletes a stored document (and cascaded pages + prompt runs)
