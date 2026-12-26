"""
Repository Agent Node
─────────────────────
Clones the GitHub repository (shallow, depth=1) into a temp directory,
walks all code files (respecting ignore lists), and populates the state
with file metadata and contents.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from google import genai
from google.genai import types as genai_types

# pyrefly: ignore [missing-import]
from ..state import RepoState
# pyrefly: ignore [missing-import]
from ..tools.git_tools import clone_repo, walk_files

MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")

SYSTEM_PROMPT = (
    "You are a senior software architect. "
    "Given a file manifest, write ONE paragraph describing "
    "the repository: its purpose, primary language, framework, "
    "and architecture pattern. Be concise and technical."
)


def _get_client() -> genai.Client:
    return genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))


def _summarise_repo(files: list[dict]) -> str:
    """Ask Gemini for a one-paragraph description of the repository."""
    manifest = "\n".join(
        f"- {f['filePath']} ({f['language']}, {f['lineCount']} lines)"
        for f in files[:80]
    )
    suffix = f"\n... and {len(files) - 80} more files" if len(files) > 80 else ""
    try:
        client = _get_client()
        resp = client.models.generate_content(
            model=MODEL,
            contents=f"File manifest:\n{manifest}{suffix}",
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.2,
                max_output_tokens=200,
            ),
        )
        return resp.text.strip()
    except Exception:
        return f"Repository with {len(files)} files."


def repository_agent(state: RepoState) -> dict:
    """LangGraph node: clone repo and walk files."""
    repo_url = state["repoUrl"]

    try:
        repo_path = clone_repo(repo_url)
        files = walk_files(repo_path)

        summary = _summarise_repo(files)

        return {
            "repoPath": repo_path,
            "files": files,
            "totalFiles": len(files),
            "repoSummary": summary,
            "stage": "chunking",
            "progress": 10,
            "startedAt": datetime.now(timezone.utc).isoformat(),
        }

    except Exception as exc:
        return {
            "stage": "failed",
            "progress": 0,
            "errors": [str(exc)],
        }
