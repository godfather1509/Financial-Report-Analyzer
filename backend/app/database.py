from __future__ import annotations

import re
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import DB_PATH


# Simple Python objects to hold one row from each database table.
@dataclass(frozen=True)
class DocumentRecord:
    """Holds one uploaded PDF file and its details from the `documents` table."""

    document_id: str
    file_name: str
    file_size: int
    mime_type: str
    file_data: bytes
    uploaded_at: str


@dataclass(frozen=True)
class PageRecord:
    """Holds the extracted text of one PDF page from the `document_pages` table."""

    document_id: str
    page_number: int
    text_content: str


@dataclass(frozen=True)
class PromptRunRecord:
    """Holds one prompt and its response from the `prompt_runs` table."""

    run_id: str
    document_id: str
    prompt: str
    output: str
    created_at: str


def utc_now_iso() -> str:
    """Get the current date and time in a standard text format (UTC)."""
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_connection(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open the SQLite database file, save changes when done, and close it safely."""
    # Make sure the `data/` folder exists before creating or opening the database file.
    db_path.parent.mkdir(parents=True, exist_ok=True)

    # Open the SQLite file. `check_same_thread=False` lets FastAPI handle requests across threads.
    conn = sqlite3.connect(str(db_path), check_same_thread=False)

    # Let us read columns by name (like row["file_name"]) instead of only by number (row[1]).
    conn.row_factory = sqlite3.Row
    try:
        # Turn on foreign-key rules so deleting a document also deletes its pages and saved prompts.
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
        # Save all changes if nothing went wrong.
        conn.commit()
    except Exception:
        # Undo changes if an error happened.
        conn.rollback()
        raise
    finally:
        # Always close the database connection when finished.
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    """Create the database tables if they don't exist yet."""
    with get_connection(db_path) as conn:
        # Table 1: stores every uploaded PDF report and its file bytes.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                file_name TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                mime_type TEXT NOT NULL,
                file_data BLOB NOT NULL,
                uploaded_at TEXT NOT NULL
            );
            """
        )
        # Table 2: stores extracted text for each page of an uploaded PDF.
        # Saving pages here lets our search/read tools inspect specific pages quickly.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS document_pages (
                document_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                text_content TEXT NOT NULL,
                PRIMARY KEY (document_id, page_number),
                FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
            );
            """
        )
        # Table 3: stores semantic embedding vectors for each PDF page (for vector search).
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS page_embeddings (
                document_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                model TEXT NOT NULL,
                embedding BLOB NOT NULL,
                PRIMARY KEY (document_id, page_number),
                FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
            );
            """
        )
        # Table 4: stores every prompt the user sends and the output we returned.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS prompt_runs (
                id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                prompt TEXT NOT NULL,
                output TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
            );
            """
        )


def save_document(
    *,
    file_name: str,
    mime_type: str,
    file_data: bytes,
    db_path: Path = DB_PATH,
) -> DocumentRecord:
    """Save an uploaded PDF report into the `documents` table and return it."""
    document_id = uuid.uuid4().hex
    uploaded_at = utc_now_iso()
    file_size = len(file_data)

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO documents (id, file_name, file_size, mime_type, file_data, uploaded_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (document_id, file_name, file_size, mime_type, file_data, uploaded_at),
        )

    return DocumentRecord(
        document_id=document_id,
        file_name=file_name,
        file_size=file_size,
        mime_type=mime_type,
        file_data=file_data,
        uploaded_at=uploaded_at,
    )


def save_document_pages(
    document_id: str,
    pages: list[tuple[int, str]],
    db_path: Path = DB_PATH,
) -> None:
    """Save extracted (page_number, text_content) rows for a PDF document."""
    if not pages:
        return

    with get_connection(db_path) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO document_pages (document_id, page_number, text_content)
            VALUES (?, ?, ?);
            """,
            [(document_id, page_num, text) for page_num, text in pages],
        )


def save_page_embeddings(
    document_id: str,
    model: str,
    vectors: list[tuple[int, bytes]],
    db_path: Path = DB_PATH,
) -> None:
    """Store serialized float32 page embeddings in SQLite."""
    if not vectors:
        return

    with get_connection(db_path) as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO page_embeddings (document_id, page_number, model, embedding)
            VALUES (?, ?, ?, ?);
            """,
            [(document_id, page_num, model, blob) for page_num, blob in vectors],
        )


def get_page_embeddings(
    document_id: str,
    model: str,
    db_path: Path = DB_PATH,
) -> dict[int, bytes]:
    """Load cached page embedding BLOBs for a document and embedding model."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT page_number, embedding
            FROM page_embeddings
            WHERE document_id = ? AND model = ?
            ORDER BY page_number ASC;
            """,
            (document_id, model),
        ).fetchall()

    return {row["page_number"]: bytes(row["embedding"]) for row in rows}


def get_document(
    document_id: str,
    db_path: Path = DB_PATH,
) -> DocumentRecord | None:
    """Find and return one saved PDF report by its ID (or None if not found)."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, file_name, file_size, mime_type, file_data, uploaded_at
            FROM documents
            WHERE id = ?;
            """,
            (document_id,),
        ).fetchone()

    if row is None:
        return None

    return DocumentRecord(
        document_id=row["id"],
        file_name=row["file_name"],
        file_size=row["file_size"],
        mime_type=row["mime_type"],
        file_data=bytes(row["file_data"]),
        uploaded_at=row["uploaded_at"],
    )


def get_document_pages(
    document_id: str,
    db_path: Path = DB_PATH,
) -> list[PageRecord]:
    """Return all saved pages for a document, ordered from page 1 onward."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT document_id, page_number, text_content
            FROM document_pages
            WHERE document_id = ?
            ORDER BY page_number ASC;
            """,
            (document_id,),
        ).fetchall()

    return [
        PageRecord(
            document_id=row["document_id"],
            page_number=row["page_number"],
            text_content=row["text_content"],
        )
        for row in rows
    ]


def get_pages_range(
    document_id: str,
    start_page: int,
    end_page: int,
    db_path: Path = DB_PATH,
) -> list[PageRecord]:
    """Return pages between `start_page` and `end_page` (inclusive)."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT document_id, page_number, text_content
            FROM document_pages
            WHERE document_id = ? AND page_number BETWEEN ? AND ?
            ORDER BY page_number ASC;
            """,
            (document_id, start_page, end_page),
        ).fetchall()

    return [
        PageRecord(
            document_id=row["document_id"],
            page_number=row["page_number"],
            text_content=row["text_content"],
        )
        for row in rows
    ]


def is_toc_page_text(text: str) -> bool:
    """Detect Table of Contents pages while ignoring repeated page-top nav links."""
    lowered = text.lower()
    if lowered.count(".....") >= 2:
        return True
    for line in lowered.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if (stripped.startswith("#") or len(stripped) <= 60) and stripped.lstrip("# ").startswith(
            "table of contents"
        ):
            return True
    return False


def keyword_search_document_pages(
    document_id: str,
    query: str,
    limit: int = 5,
    db_path: Path = DB_PATH,
) -> list[PageRecord]:
    """Fallback keyword search across saved pages (used when embeddings are unavailable)."""
    terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) > 1]
    pages = get_document_pages(document_id, db_path=db_path)
    if not terms:
        return pages[:limit]

    scored: list[tuple[int, PageRecord]] = []
    for page in pages:
        haystack = page.text_content.lower()
        keyword_hits = sum(haystack.count(term) for term in terms)
        if keyword_hits > 0:
            number_tokens = len(re.findall(r"\b\d[\d,\.]*\b", page.text_content))
            toc_penalty = 50 if is_toc_page_text(page.text_content) else 0
            score = (keyword_hits * 3) + min(number_tokens, 20) - toc_penalty
            scored.append((score, page))

    scored.sort(key=lambda item: (-item[0], item[1].page_number))
    return [page for _, page in scored[:limit]]


def ensure_page_embeddings(
    document_id: str,
    pages: list[PageRecord] | None = None,
    db_path: Path = DB_PATH,
) -> dict[int, bytes]:
    """Return cached embeddings for all pages, generating and saving any missing ones."""
    from app.config import OLLAMA_EMBED_MODEL
    from app.embeddings import embed_documents, encode_vector

    all_pages = pages if pages is not None else get_document_pages(document_id, db_path=db_path)
    if not all_pages:
        return {}

    cached = get_page_embeddings(document_id, OLLAMA_EMBED_MODEL, db_path=db_path)
    missing = [p for p in all_pages if p.page_number not in cached]
    if missing:
        vectors = embed_documents([p.text_content for p in missing])
        to_save = [
            (p.page_number, encode_vector(vec))
            for p, vec in zip(missing, vectors)
        ]
        save_page_embeddings(document_id, OLLAMA_EMBED_MODEL, to_save, db_path=db_path)
        for page_num, blob in to_save:
            cached[page_num] = blob
    return cached


_HYBRID_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "what", "when", "where",
        "which", "how", "much", "many", "does", "have", "show", "showing", "give",
        "report", "financial", "company", "statements", "statement", "consolidated",
        "condensed", "total", "activities", "provided", "used",
    }
)


def _keyword_coverage_bonus(query: str, text: str) -> float:
    """Small lexical coverage bonus (0..0.15) to break dense-vector ties accurately."""
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", query.lower())
        if tok not in _HYBRID_STOPWORDS
    }
    if not tokens:
        return 0.0
    lowered = text.lower()
    hits = sum(1 for tok in tokens if tok in lowered)
    return 0.15 * (hits / len(tokens))


def _table_density_bonus(text: str) -> float:
    """Reward primary numeric financial statements while penalizing formula, standalone, and segment tables."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return -0.08
    lowered = text.lower()
    if (
        "formulae for computation" in lowered
        or "formula for computation" in lowered
        or "computation of ratios" in lowered
    ):
        return -0.25

    table_lines = sum(1 for line in lines if "|" in line)
    ratio = table_lines / len(lines)
    big_nums = len(re.findall(r"\b\d[\d,]*\d\b", text))
    penalty = 0.0
    if "standalone" in lowered and "consolidated" not in lowered:
        penalty -= 0.08
    if (
        "segment information" in lowered
        or "segment revenue" in lowered
        or "derivatives included in" in lowered
    ):
        penalty -= 0.08

    if ratio >= 0.70:
        base = 0.14 if big_nums >= 25 else -0.12
    elif ratio >= 0.35:
        base = 0.02 if big_nums >= 20 else -0.08
    else:
        base = -0.08
    return base + penalty


def semantic_search_pages(
    document_id: str,
    query: str,
    *,
    limit: int = 5,
    prefers_table: bool = False,
    db_path: Path = DB_PATH,
) -> list[PageRecord]:
    """Rank PDF pages using hybrid search: Ollama semantic similarity + light keyword/table signals."""
    from app.embeddings import cosine_similarities, decode_vector, embed_query

    pages = [
        p
        for p in get_document_pages(document_id, db_path=db_path)
        if p.text_content.strip()
    ]
    if not pages:
        return []

    cached = ensure_page_embeddings(document_id, pages=pages, db_path=db_path)
    query_vec = embed_query(query)
    page_vecs = [decode_vector(cached[p.page_number]) for p in pages]
    sims = cosine_similarities(query_vec, page_vecs)

    scored: list[tuple[float, PageRecord]] = []
    for page, sim in zip(pages, sims):
        toc_penalty = 0.35 if is_toc_page_text(page.text_content) else 0.0
        table_bias = _table_density_bonus(page.text_content) if prefers_table else 0.0
        kw_bonus = _keyword_coverage_bonus(query, page.text_content)
        scored.append((sim + kw_bonus + table_bias - toc_penalty, page))

    scored.sort(key=lambda item: (-item[0], item[1].page_number))
    return [page for _, page in scored[:limit]]


def search_document_pages(
    document_id: str,
    query: str,
    limit: int = 5,
    db_path: Path = DB_PATH,
) -> list[PageRecord]:
    """Search pages semantically via embeddings, falling back to keywords if Ollama is offline."""
    from app.embeddings import EmbeddingUnavailableError

    try:
        return semantic_search_pages(
            document_id, query, limit=limit, db_path=db_path
        )
    except EmbeddingUnavailableError:
        return keyword_search_document_pages(
            document_id, query, limit=limit, db_path=db_path
        )


def delete_document(document_id: str, db_path: Path = DB_PATH) -> bool:
    """Delete a saved PDF report (and its pages & prompt history). Returns True if it existed."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "DELETE FROM documents WHERE id = ?;",
            (document_id,),
        )
        return cursor.rowcount > 0


def save_prompt_run(
    *,
    document_id: str,
    prompt: str,
    output: str,
    db_path: Path = DB_PATH,
) -> PromptRunRecord:
    """Save a user's prompt and our response into the `prompt_runs` table."""
    run_id = uuid.uuid4().hex
    created_at = utc_now_iso()

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO prompt_runs (id, document_id, prompt, output, created_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (run_id, document_id, prompt, output, created_at),
        )

    return PromptRunRecord(
        run_id=run_id,
        document_id=document_id,
        prompt=prompt,
        output=output,
        created_at=created_at,
    )
