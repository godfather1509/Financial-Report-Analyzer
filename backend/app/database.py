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
        # Table 3: stores every prompt the user sends and the output we returned.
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


def search_document_pages(
    document_id: str,
    query: str,
    limit: int = 5,
    db_path: Path = DB_PATH,
) -> list[PageRecord]:
    """Find the pages that best match the words in `query`."""
    terms = [t for t in re.findall(r"[a-z0-9]+", query.lower()) if len(t) > 1]
    pages = get_document_pages(document_id, db_path=db_path)
    if not terms:
        return pages[:limit]

    # Count keyword matches and prefer data/table pages over Table of Contents pages on ties.
    scored: list[tuple[int, PageRecord]] = []
    for page in pages:
        haystack = page.text_content.lower()
        keyword_hits = sum(haystack.count(term) for term in terms)
        if keyword_hits > 0:
            number_tokens = len(re.findall(r"\b\d[\d,\.]*\b", page.text_content))
            toc_penalty = 15 if "table of contents" in haystack and number_tokens < 25 else 0
            score = (keyword_hits * 3) + min(number_tokens, 20) - toc_penalty
            scored.append((score, page))

    scored.sort(key=lambda item: (-item[0], item[1].page_number))
    return [page for _, page in scored[:limit]]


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
