"""
Embedding Agent Node
────────────────────
Embeds every chunk using Google Gemini `text-embedding-004` and stores the
vectors in a job-scoped collection in the numpy vector store.

After this node, every chunk is queryable via vector similarity so that
the analysis agents can retrieve related context before judging a file.
"""

from __future__ import annotations

import os

from google import genai
from google.genai import types as genai_types

# pyrefly: ignore [missing-import]
from ..state import Chunk, RepoState
# pyrefly: ignore [missing-import]
from ..tools.vector_store import upsert_chunks

EMBEDDING_MODEL = "gemini-embedding-001"


def _get_client() -> genai.Client:
    return genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))


def _embed_texts(texts: list[str]) -> list[list[float]]:
    client = _get_client()
    embeddings = []
    for text in texts:
        result = client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=text,
        )
        embeddings.append(result.embeddings[0].values)
    return embeddings


def embedding_agent(state: RepoState) -> dict:
    """LangGraph node: embed all chunks and store in the vector store."""
    chunks: list[Chunk] = state.get("chunks", [])
    job_id = state["jobId"]
    collection_name = f"job_{job_id.replace('-', '_')}"

    if not chunks:
        return {
            "collectionName": collection_name,
            "embeddingsDone": True,
            "stage": "analyzing",
            "progress": 35,
        }

    chunk_ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict] = []

    for chunk in chunks:
        label = (
            f"File: {chunk['filePath']}\n"
            f"Lines {chunk['startLine']}–{chunk['endLine']} "
            f"(chunk {chunk['chunkIndex'] + 1}/{chunk['totalChunks']}):\n\n"
            f"{chunk['content']}"
        )
        chunk_ids.append(chunk["chunkId"])
        documents.append(label)
        metadatas.append({
            "filePath": chunk["filePath"],
            "language": chunk["language"],
            "startLine": chunk["startLine"],
            "endLine": chunk["endLine"],
            "chunkIndex": chunk["chunkIndex"],
            "totalChunks": chunk["totalChunks"],
        })

    try:
        all_embeddings = _embed_texts(documents)

        upsert_chunks(
            collection_name=collection_name,
            chunk_ids=chunk_ids,
            embeddings=all_embeddings,
            documents=documents,
            metadatas=metadatas,
        )

    except Exception as exc:
        return {
            "stage": "failed",
            "progress": 25,
            "errors": [f"Embedding failed: {exc}"],
        }

    return {
        "collectionName": collection_name,
        "embeddingsDone": True,
        "stage": "analyzing",
        "progress": 40,
    }
