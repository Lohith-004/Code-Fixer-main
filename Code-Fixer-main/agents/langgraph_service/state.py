"""
LangGraph state schema for the Auto Bug Fix pipeline.
All nodes share and mutate this typed state.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Optional
from typing_extensions import TypedDict


class FileInfo(TypedDict):
    filePath: str
    content: str
    language: str
    sizeBytes: int
    lineCount: int


class Chunk(TypedDict):
    chunkId: str
    filePath: str
    content: str
    startLine: int
    endLine: int
    chunkIndex: int
    totalChunks: int
    language: str


class Bug(TypedDict):
    id: str
    file: str
    line: int
    severity: str          # Critical | High | Medium | Low
    type: str
    description: str
    suggestedFix: str
    category: str          # security | bug | performance | style
    confidence: float      # 0.0 – 1.0
    relatedFiles: list[str]


class FixedFile(TypedDict):
    file: str
    originalContent: str
    fixedContent: str
    changesApplied: list[str]


class RepoState(TypedDict):
    # ── Input ────────────────────────────────────────────────────────────────
    repoUrl: str
    jobId: str

    # ── Repository ───────────────────────────────────────────────────────────
    repoPath: str
    files: list[FileInfo]
    totalFiles: int
    repoSummary: str           # one-paragraph description of the repo

    # ── Chunks ───────────────────────────────────────────────────────────────
    chunks: list[Chunk]
    totalChunks: int

    # ── Vector DB ────────────────────────────────────────────────────────────
    collectionName: str
    embeddingsDone: bool

    # ── Analysis (parallel nodes both append into these lists) ───────────────
    securityBugs: Annotated[list[Bug], operator.add]
    analysisBugs: Annotated[list[Bug], operator.add]

    # ── Validated + merged results ────────────────────────────────────────────
    bugs: list[Bug]

    # ── Human approval ────────────────────────────────────────────────────────
    approvedBugIds: list[str]
    awaitingApproval: bool

    # ── Fix results ───────────────────────────────────────────────────────────
    fixedFiles: list[FixedFile]

    # ── Progress ──────────────────────────────────────────────────────
    # stage and progress may be written by both parallel agents — use last wins
    stage: Annotated[str, lambda a, b: b]   # queued | cloning | chunking | embedding | analyzing
                                             # security_scan | validating | awaiting_approval
                                             # fixing | done | failed
    progress: Annotated[int, lambda a, b: b if b > a else a]  # 0–100 — keep the higher value
    errors: Annotated[list[str], operator.add]

    # ── Metadata ──────────────────────────────────────────────────────
    startedAt: str
    completedAt: Optional[str]
