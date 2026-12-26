"""
Auto Bug Fix — LangGraph FastAPI Microservice
──────────────────────────────────────────────
Exposes the LangGraph pipeline over HTTP so the Node.js API server can
delegate all AI work to this service instead of spawning raw Python scripts.

API surface (consumed by Node.js api-server)
  POST /analyze                    → { jobId }
  GET  /jobs/{job_id}/status       → JobStatus
  POST /jobs/{job_id}/approve      → { ok: true }
  GET  /jobs/{job_id}/download     → ZIP stream
  GET  /healthz                    → { status: "ok" }

Internal architecture
  • Each job runs in a background thread (ThreadPoolExecutor)
  • LangGraph MemorySaver checkpointer preserves state per thread_id
  • Job metadata (status, progress, stage) is kept in an in-process dict
  • On approval, the graph is resumed via Command(resume=selected_ids)
  • ZIP archive is built in-memory using the zipfile stdlib module
"""

from __future__ import annotations

import io
import os
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
# pyrefly: ignore [missing-import]
from langgraph.types import Command
from pydantic import BaseModel

load_dotenv()

from .graph import checkpointer, graph  # noqa: E402 — import after dotenv
from .state import RepoState  # noqa: E402
from .tools.git_tools import cleanup_repo  # noqa: E402
from .tools.vector_store import delete_collection  # noqa: E402

# Try importing GraphInterrupt — available in langgraph >= 0.2
try:
    # pyrefly: ignore [missing-import]
    from langgraph.errors import GraphInterrupt
except ImportError:
    GraphInterrupt = None  # type: ignore

app = FastAPI(title="Auto Bug Fix — LangGraph Service", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── In-process job store ───────────────────────────────────────────────────────
# { job_id: { status, stage, progress, error, bugs, fixedFiles, awaitingApproval } }
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


def _update_job(job_id: str, **kwargs: Any) -> None:
    with _jobs_lock:
        if job_id in _jobs:
            _jobs[job_id].update(kwargs)


def _get_job(job_id: str) -> dict[str, Any]:
    with _jobs_lock:
        return dict(_jobs.get(job_id, {}))


# ── Background graph runner ────────────────────────────────────────────────────

def _run_analysis(job_id: str, repo_url: str) -> None:
    """Run the LangGraph analysis pipeline in a background thread."""
    thread_config = {"configurable": {"thread_id": job_id}}

    # ── Pre-flight: check for GOOGLE_API_KEY ────────────────────────────────
    if not os.getenv("GOOGLE_API_KEY"):
        _update_job(
            job_id,
            status="failed",
            stage="failed",
            progress=0,
            error=(
                "GOOGLE_API_KEY is not set. "
                "Add it to your .env file and restart the LangGraph AI Service."
            ),
        )
        return

    _update_job(job_id, status="running", stage="cloning", progress=5)

    initial_state: dict = {
        "repoUrl": repo_url,
        "jobId": job_id,
        "repoPath": "",
        "files": [],
        "totalFiles": 0,
        "repoSummary": "",
        "chunks": [],
        "totalChunks": 0,
        "collectionName": "",
        "embeddingsDone": False,
        "securityBugs": [],
        "analysisBugs": [],
        "bugs": [],
        "approvedBugIds": [],
        "awaitingApproval": False,
        "fixedFiles": [],
        "stage": "queued",
        "progress": 0,
        "errors": [],
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "completedAt": None,
    }

    last_progress = 5

    try:
        # Stream events so we can update job progress incrementally
        for event in graph.stream(
            initial_state,
            config=thread_config,
            stream_mode="values",
        ):
            stage = event.get("stage", "")
            progress = event.get("progress", last_progress)
            errors = event.get("errors", [])
            bugs = event.get("bugs")
            awaiting = event.get("awaitingApproval", False)
            total_files = event.get("totalFiles", 0)

            last_progress = progress

            update: dict[str, Any] = {
                "stage": stage,
                "progress": progress,
            }
            if total_files:
                update["totalFiles"] = total_files
            if bugs is not None:
                update["bugs"] = bugs
            if errors:
                update["errors"] = errors

            if stage == "failed":
                update["status"] = "failed"
                update["error"] = errors[0] if errors else "Analysis failed"
            elif stage == "awaiting_approval" or awaiting:
                update["status"] = "awaiting_approval"
                update["awaitingApproval"] = True
            else:
                update["status"] = "running"

            _update_job(job_id, **update)

            # Graph interrupted at human_approval — stop streaming
            if awaiting or stage == "awaiting_approval":
                break

    except Exception as exc:
        # Check if this is a GraphInterrupt (human_approval node fired interrupt())
        # GraphInterrupt means the graph paused successfully — NOT a failure.
        exc_type = type(exc).__name__
        if exc_type == "GraphInterrupt" or (
            GraphInterrupt is not None and isinstance(exc, GraphInterrupt)
        ):
            # Normal interruption — ensure job is marked awaiting_approval
            job = _get_job(job_id)
            if job.get("status") != "awaiting_approval":
                _update_job(
                    job_id,
                    status="awaiting_approval",
                    stage="awaiting_approval",
                    awaitingApproval=True,
                    progress=80,
                )
        else:
            _update_job(
                job_id,
                status="failed",
                stage="failed",
                progress=last_progress,
                error=str(exc),
            )
            # ── Cleanup on failure: free disk + RAM ────────────────────────────
            job = _get_job(job_id)
            repo_path = job.get("repoPath", "")
            if repo_path:
                cleanup_repo(repo_path)
            delete_collection(f"job_{job_id.replace('-', '_')}")
        return

    # ── Post-stream cleanup ────────────────────────────────────────────────────
    # If the stream ended without setting a terminal status (e.g. error route to
    # END), finalize the job so polling doesn't hang forever.
    job = _get_job(job_id)
    if job.get("status") == "running":
        errors = job.get("errors", [])
        if errors:
            _update_job(
                job_id,
                status="failed",
                stage="failed",
                error=errors[0],
            )
        else:
            # Stream ended normally without terminal state — should not happen,
            # but guard against infinite polling.
            _update_job(
                job_id,
                status="failed",
                stage="failed",
                error="Analysis ended unexpectedly. Please try again.",
            )
    # ── Always clean up cloned repo from disk ─────────────────────────────────
    job = _get_job(job_id)
    repo_path = job.get("repoPath", "")
    if repo_path:
        cleanup_repo(repo_path)


def _run_fix(job_id: str, selected_bug_ids: list[str]) -> None:
    """Resume the graph after human approval in a background thread."""
    thread_config = {"configurable": {"thread_id": job_id}}

    _update_job(job_id, status="running", stage="fixing", progress=85)

    last_progress = 85

    try:
        for event in graph.stream(
            Command(resume=selected_bug_ids),
            config=thread_config,
            stream_mode="values",
        ):
            stage = event.get("stage", "fixing")
            progress = event.get("progress", last_progress)
            fixed_files = event.get("fixedFiles")
            errors = event.get("errors", [])

            last_progress = progress

            update: dict[str, Any] = {"stage": stage, "progress": progress}
            if fixed_files is not None:
                update["fixedFiles"] = fixed_files
            if errors:
                update["errors"] = errors

            if stage == "done":
                update["status"] = "completed"
                update["completedAt"] = datetime.now(timezone.utc).isoformat()
            elif stage == "failed":
                update["status"] = "failed"
                update["error"] = errors[0] if errors else "Fix failed"
            else:
                update["status"] = "running"

            _update_job(job_id, **update)

    except Exception as exc:
        _update_job(
            job_id,
            status="failed",
            stage="failed",
            progress=last_progress,
            error=str(exc),
        )

    # ── Post-stream cleanup for fix phase ─────────────────────────────────────
    job = _get_job(job_id)
    if job.get("status") == "running":
        _update_job(
            job_id,
            status="failed",
            stage="failed",
            error="Fix ended unexpectedly. Please try again.",
        )
    # Free vector store memory now that fixes are done (or failed)
    delete_collection(f"job_{job_id.replace('-', '_')}")


# ── Request / response models ──────────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    repoUrl: str


class ApproveRequest(BaseModel):
    selectedBugIds: list[str]


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/healthz")
def health():
    return {
        "status": "ok",
        "service": "langgraph",
        "google_api_key_set": bool(os.getenv("GOOGLE_API_KEY")),
    }


@app.post("/analyze")
def start_analysis(body: AnalyzeRequest):
    repo_url = body.repoUrl.strip()
    if not repo_url:
        raise HTTPException(status_code=400, detail="repoUrl is required")

    job_id = str(uuid.uuid4())

    with _jobs_lock:
        _jobs[job_id] = {
            "jobId": job_id,
            "status": "pending",
            "stage": "queued",
            "progress": 0,
            "bugs": None,
            "fixedFiles": None,
            "awaitingApproval": False,
            "error": None,
            "errors": [],
            "totalFiles": 0,
            "repoUrl": repo_url,
        }

    thread = threading.Thread(
        target=_run_analysis,
        args=(job_id, repo_url),
        daemon=True,
    )
    thread.start()

    return {"jobId": job_id}


@app.get("/jobs/{job_id}/status")
def get_status(job_id: str):
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    out = {
        "jobId": job_id,
        "status": job.get("status", "pending"),
        "stage": job.get("stage", "queued"),
        "progress": job.get("progress", 0),
        "bugs": job.get("bugs"),
        "fixedFiles": job.get("fixedFiles"),
        "awaitingApproval": job.get("awaitingApproval", False),
        "error": job.get("error"),
        "fileCount": job.get("totalFiles", 0),
    }
    return out


@app.post("/jobs/{job_id}/approve")
def approve_bugs(job_id: str, body: ApproveRequest):
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("status") not in ("awaiting_approval",):
        raise HTTPException(
            status_code=400,
            detail=f"Job is not awaiting approval (status={job.get('status')})",
        )

    _update_job(job_id, status="running", awaitingApproval=False, stage="fixing")

    thread = threading.Thread(
        target=_run_fix,
        args=(job_id, body.selectedBugIds),
        daemon=True,
    )
    thread.start()

    return {"ok": True, "jobId": job_id}


@app.get("/jobs/{job_id}/download")
def download_fixed_files(job_id: str):
    job = _get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    fixed_files = job.get("fixedFiles")
    if not fixed_files:
        raise HTTPException(
            status_code=404,
            detail="No fixed files available. Ensure the fix step has completed.",
        )

    # Build ZIP in memory
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for ff in fixed_files:
            file_path = ff.get("file", "unknown")
            fixed_content = ff.get("fixedContent", "")
            zf.writestr(file_path, fixed_content)

    buf.seek(0)

    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="fixed_{job_id[:8]}.zip"'
        },
    )
