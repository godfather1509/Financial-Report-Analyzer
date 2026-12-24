from __future__ import annotations

import json
import urllib.error
import urllib.request

import numpy as np

from app.config import (
    OLLAMA_BASE_URL,
    OLLAMA_EMBED_MODEL,
    OLLAMA_EMBED_TIMEOUT_SECONDS,
)

# nomic-embed-text supports up to 8192 tokens; capping characters keeps batch calls fast.
MAX_EMBED_CHARS = 12000
EMBED_BATCH_SIZE = 16


class EmbeddingUnavailableError(RuntimeError):
    """Raised when the local Ollama embedding endpoint cannot be reached or fails."""


def encode_vector(vector: list[float]) -> bytes:
    """Convert a list of floats into compact float32 bytes for SQLite storage."""
    return np.asarray(vector, dtype=np.float32).tobytes()


def decode_vector(raw: bytes) -> np.ndarray:
    """Restore a float32 numpy vector from SQLite bytes."""
    return np.frombuffer(raw, dtype=np.float32)


def _embed_batch(
    texts: list[str],
    *,
    prefix: str,
    model: str = OLLAMA_EMBED_MODEL,
) -> list[list[float]]:
    """Call Ollama's `/api/embed` endpoint in batches to turn texts into meaning vectors."""
    if not texts:
        return []

    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[start : start + EMBED_BATCH_SIZE]
        formatted = [
            f"{prefix}{text.strip()[:MAX_EMBED_CHARS]}"
            if text.strip()
            else f"{prefix}(blank page)"
            for text in batch
        ]
        payload = {
            "model": model,
            "input": formatted,
            "keep_alive": "10m",
        }
        req = urllib.request.Request(
            f"{OLLAMA_BASE_URL}/api/embed",
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(
                req, timeout=OLLAMA_EMBED_TIMEOUT_SECONDS
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            raise EmbeddingUnavailableError(
                f"Ollama embedding request failed: {exc}"
            ) from exc

        batch_vectors = data.get("embeddings")
        if not isinstance(batch_vectors, list) or len(batch_vectors) != len(batch):
            raise EmbeddingUnavailableError(
                "Ollama returned an unexpected embedding response."
            )
        vectors.extend(batch_vectors)

    return vectors


def embed_documents(
    texts: list[str], *, model: str = OLLAMA_EMBED_MODEL
) -> list[list[float]]:
    """Embed PDF pages using `search_document:` prefix (recommended for nomic-embed-text)."""
    return _embed_batch(texts, prefix="search_document: ", model=model)


def embed_query(query: str, *, model: str = OLLAMA_EMBED_MODEL) -> np.ndarray:
    """Embed a search query using `search_query:` prefix (recommended for nomic-embed-text)."""
    vec = _embed_batch([query], prefix="search_query: ", model=model)[0]
    return np.asarray(vec, dtype=np.float32)


def cosine_similarities(
    query_vec: np.ndarray, page_vecs: list[np.ndarray]
) -> list[float]:
    """Compute cosine similarity between one query vector and a list of page vectors."""
    if not page_vecs:
        return []

    q_norm = float(np.linalg.norm(query_vec))
    if q_norm == 0.0:
        return [0.0] * len(page_vecs)

    matrix = np.vstack(page_vecs)
    norms = np.linalg.norm(matrix, axis=1)
    dots = matrix @ query_vec

    scores: list[float] = []
    for dot, norm in zip(dots, norms):
        if norm == 0.0:
            scores.append(0.0)
        else:
            scores.append(float(dot / (q_norm * norm)))
    return scores
