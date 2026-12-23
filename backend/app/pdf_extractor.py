from __future__ import annotations

import pymupdf  # PyMuPDF library for opening PDF files.
import pymupdf4llm  # Converts PDF pages and tables into aligned Markdown text.


def extract_pdf_pages(file_bytes: bytes) -> list[tuple[int, str]]:
    """Read a PDF from raw bytes and return a list of (page_number, markdown_text) pairs.

    Using Markdown keeps financial table rows and columns aligned instead of
    flattening numbers into a single vertical list. Page numbers start at 1.
    """
    try:
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError("Could not open file as a valid PDF.") from exc

    pages: list[tuple[int, str]] = []
    try:
        # Extract each page as a separate Markdown chunk with page metadata.
        chunks = pymupdf4llm.to_markdown(doc, page_chunks=True)
        for index, chunk in enumerate(chunks, start=1):
            metadata = chunk.get("metadata") or {}
            page_num = int(metadata.get("page_number") or index)
            text = (chunk.get("text") or "").strip()

            # Fall back to plain text if Markdown extraction produced an empty page.
            if not text and 1 <= page_num <= len(doc):
                text = (doc[page_num - 1].get_text("text") or "").strip()

            # Remove Markdown bold/strikethrough clutter (`**`, `~~`) while keeping table `|` alignment.
            text = text.replace("**", "").replace("~~", "")

            pages.append((page_num, text))
    finally:
        doc.close()

    return pages
