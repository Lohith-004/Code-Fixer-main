"""
Chunking Agent Node
───────────────────
Splits large files into overlapping chunks so that:
  • Every chunk fits comfortably within GPT-4o's context window
  • Overlap preserves semantic continuity across chunk boundaries
  • Small files are kept as a single chunk (no unnecessary splits)

Chunking strategy
  CHUNK_LINES  = 400 lines per chunk
  OVERLAP_LINES = 30 lines of overlap between adjacent chunks

Each chunk receives a stable ID:  <filePath>__chunk<index>
"""

from __future__ import annotations

import uuid

# pyrefly: ignore [missing-import]
from ..state import Chunk, FileInfo, RepoState

CHUNK_LINES = 400
OVERLAP_LINES = 30


def _chunk_file(file_info: FileInfo) -> list[Chunk]:
    lines = file_info["content"].split("\n")
    total_lines = len(lines)

    if total_lines <= CHUNK_LINES:
        return [
            Chunk(
                chunkId=f"{file_info['filePath']}__chunk0",
                filePath=file_info["filePath"],
                content=file_info["content"],
                startLine=1,
                endLine=total_lines,
                chunkIndex=0,
                totalChunks=1,
                language=file_info["language"],
            )
        ]

    chunks: list[Chunk] = []
    start = 0
    idx = 0

    while start < total_lines:
        end = min(start + CHUNK_LINES, total_lines)
        chunk_lines = lines[start:end]
        content = "\n".join(chunk_lines)

        chunks.append(
            Chunk(
                chunkId=f"{file_info['filePath']}__chunk{idx}",
                filePath=file_info["filePath"],
                content=content,
                startLine=start + 1,
                endLine=end,
                chunkIndex=idx,
                totalChunks=-1,       # backfilled below
                language=file_info["language"],
            )
        )

        idx += 1
        start = end - OVERLAP_LINES   # step back for overlap

    # Back-fill totalChunks
    for c in chunks:
        c["totalChunks"] = len(chunks)

    return chunks


def chunking_agent(state: RepoState) -> dict:
    """LangGraph node: chunk all repository files."""
    files = state.get("files", [])

    all_chunks: list[Chunk] = []
    for f in files:
        all_chunks.extend(_chunk_file(f))

    return {
        "chunks": all_chunks,
        "totalChunks": len(all_chunks),
        "stage": "embedding",
        "progress": 20,
    }
