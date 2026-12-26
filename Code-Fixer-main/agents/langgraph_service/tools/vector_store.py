"""
In-process vector store using numpy cosine similarity.

Replaces ChromaDB with a zero-dependency implementation that works
everywhere. Each collection is a simple dict stored in process memory.

For production scale (10k+ chunks), swap this module with a
client for Pinecone, Weaviate, Qdrant, or ChromaDB.

Storage layout (per collection):
  _store[collection_name] = {
      "ids":       list[str],
      "vectors":   np.ndarray  shape (N, D),
      "documents": list[str],
      "metadatas": list[dict],
  }
"""

from __future__ import annotations

import threading
from typing import Any

import numpy as np

_lock = threading.Lock()
_store: dict[str, dict[str, Any]] = {}

TOP_K_DEFAULT = 4


def _cosine_similarity(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Batched cosine similarity: query (D,) vs matrix (N, D)."""
    query_norm = query / (np.linalg.norm(query) + 1e-10)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True) + 1e-10
    normed = matrix / norms
    return normed @ query_norm   # (N,)


def upsert_chunks(
    collection_name: str,
    chunk_ids: list[str],
    embeddings: list[list[float]],
    documents: list[str],
    metadatas: list[dict],
) -> None:
    """Add or replace chunks in the named collection."""
    vecs = np.array(embeddings, dtype=np.float32)

    with _lock:
        col = _store.setdefault(collection_name, {
            "ids": [],
            "vectors": np.empty((0, vecs.shape[1]), dtype=np.float32),
            "documents": [],
            "metadatas": [],
        })

        existing_ids = col["ids"]
        id_to_idx = {cid: i for i, cid in enumerate(existing_ids)}

        new_ids: list[str] = []
        new_vecs: list[np.ndarray] = []
        new_docs: list[str] = []
        new_metas: list[dict] = []

        for i, cid in enumerate(chunk_ids):
            if cid in id_to_idx:
                # Update existing
                idx = id_to_idx[cid]
                col["vectors"][idx] = vecs[i]
                col["documents"][idx] = documents[i]
                col["metadatas"][idx] = metadatas[i]
            else:
                new_ids.append(cid)
                new_vecs.append(vecs[i])
                new_docs.append(documents[i])
                new_metas.append(metadatas[i])

        if new_ids:
            col["ids"].extend(new_ids)
            col["vectors"] = np.vstack([col["vectors"], np.array(new_vecs, dtype=np.float32)])
            col["documents"].extend(new_docs)
            col["metadatas"].extend(new_metas)


def query_similar(
    collection_name: str,
    query_embedding: list[float],
    top_k: int = TOP_K_DEFAULT,
    where: dict | None = None,
    exclude_file: str | None = None,
) -> list[dict[str, Any]]:
    """Return top-k most similar chunks by cosine similarity."""
    with _lock:
        col = _store.get(collection_name)
        if col is None or len(col["ids"]) == 0:
            return []

        q_vec = np.array(query_embedding, dtype=np.float32)
        sims = _cosine_similarity(q_vec, col["vectors"])

        # Build result list, applying optional filters
        scored: list[tuple[float, int]] = []
        for idx, sim in enumerate(sims):
            meta = col["metadatas"][idx]
            if exclude_file and meta.get("filePath") == exclude_file:
                continue
            if where:
                skip = any(meta.get(k) != v for k, v in where.items())
                if skip:
                    continue
            scored.append((float(sim), idx))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[: top_k]

        return [
            {
                "chunkId": col["ids"][idx],
                "document": col["documents"][idx],
                "metadata": col["metadatas"][idx],
                "distance": 1.0 - sim,
            }
            for sim, idx in top
        ]


def delete_collection(collection_name: str) -> None:
    """Remove a job's collection to free memory."""
    with _lock:
        _store.pop(collection_name, None)


def collection_size(collection_name: str) -> int:
    with _lock:
        col = _store.get(collection_name)
        return len(col["ids"]) if col else 0
