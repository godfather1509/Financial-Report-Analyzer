import os
from pathlib import Path

# Path to the main `backend/` folder.
BASE_DIR = Path(__file__).resolve().parent.parent

# Folder where we keep our SQLite database file.
DATA_DIR = BASE_DIR / "data"

# Full path to the SQLite database file (defaults to `backend/data/reports.db`).
DB_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "reports.db")))

# Maximum PDF file size we allow: 25 megabytes.
MAX_PDF_SIZE_BYTES = 25 * 1024 * 1024

# Website addresses that are allowed to talk to this backend from the browser.
# By default, this allows our Next.js frontend running on port 3000.
ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]

# Local Ollama server settings for running open-source models like qwen2.5:7b and nomic-embed-text.
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "600"))
OLLAMA_EMBED_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_EMBED_TIMEOUT_SECONDS", "60"))

# Maximum number of tool-calling rounds allowed for a single prompt (prevents infinite loops).
MAX_TOOL_STEPS = int(os.getenv("MAX_TOOL_STEPS", "6"))
