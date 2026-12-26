"""
Security Analysis Agent Node
─────────────────────────────
Performs a dedicated security-focused pass over all code files using
Google Gemini gemini-1.5-flash (free tier).
"""

from __future__ import annotations

import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed

from google import genai
from google.genai import types as genai_types

# pyrefly: ignore [missing-import]
from ..state import Bug, FileInfo, RepoState
# pyrefly: ignore [missing-import]
from ..tools.vector_store import query_similar

MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
MAX_WORKERS = 2
CONTEXT_CHUNKS = 3
MAX_ANALYZE_FILES = 100

SYSTEM_PROMPT = """\
You are an elite application security engineer (OWASP Top 10, CWE/SANS).
Your sole job is to find SECURITY vulnerabilities in source code.

For every vulnerability you find, output a JSON object:
{
  "id": "<unique string>",
  "file": "<file path>",
  "line": <integer or 0>,
  "severity": "Critical" | "High" | "Medium" | "Low",
  "type": "<CWE label or short name>",
  "description": "<exact location, what is wrong, why it is exploitable>",
  "suggestedFix": "<specific remediation code or approach>",
  "confidence": <float 0.0–1.0>
}

Rules:
- Only report REAL, exploitable security issues — not style preferences
- Be precise: name the exact variable / function / line
- Return ONLY a valid JSON array (can be []) — no markdown, no prose
"""


def _get_client() -> genai.Client:
    return genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))


def _embed_text(text: str) -> list[float]:
    client = _get_client()
    result = client.models.embed_content(
        model="gemini-embedding-001",
        contents=text,
    )
    return result.embeddings[0].values


def _analyse_file_security(
    file_info: FileInfo,
    collection_name: str,
    repo_summary: str,
    _unused,
) -> list[Bug]:
    file_path = file_info["filePath"]
    content = file_info["content"]

    try:
        file_embedding = _embed_text(content[:6000])
        related = query_similar(
            collection_name,
            file_embedding,
            top_k=CONTEXT_CHUNKS,
            exclude_file=file_path,
        )
        context_block = ""
        if related:
            context_parts = ["\n\n=== RELATED FILES (for context) ==="]
            for r in related:
                context_parts.append(
                    f"\n-- {r['metadata']['filePath']} "
                    f"(lines {r['metadata']['startLine']}–{r['metadata']['endLine']}) --\n"
                    f"{r['document'][:800]}"
                )
            context_block = "".join(context_parts)
    except Exception:
        context_block = ""
        related = []

    _, ext = os.path.splitext(file_path)
    lang = ext.lstrip(".") or "text"

    prompt = (
        f"Repository context: {repo_summary}\n\n"
        f"Analyze this file for SECURITY vulnerabilities only.\n\n"
        f"File: {file_path}\n"
        f"```{lang}\n{content[:10000]}\n```"
        f"{context_block}\n\n"
        f"Return ONLY a JSON array of security bug objects (can be [])."
    )

    try:
        client = _get_client()
        resp = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.1,
                max_output_tokens=2000,
            ),
        )
        raw = resp.text.strip()
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        items = json.loads(raw)
        if not isinstance(items, list):
            return []

        bugs: list[Bug] = []
        for item in items:
            bugs.append(
                Bug(
                    id=item.get("id") or str(uuid.uuid4()),
                    file=file_path,
                    line=int(item.get("line", 0)),
                    severity=item.get("severity", "High"),
                    type=item.get("type", "Security Issue"),
                    description=item.get("description", ""),
                    suggestedFix=item.get("suggestedFix", ""),
                    category="security",
                    confidence=float(item.get("confidence", 0.8)),
                    relatedFiles=[r["metadata"]["filePath"] for r in related],
                )
            )
        return bugs

    except (json.JSONDecodeError, Exception):
        return []


def security_agent(state: RepoState) -> dict:
    """LangGraph node: security-focused analysis across all files."""
    files: list[FileInfo] = state.get("files", [])
    collection_name = state.get("collectionName", "")
    repo_summary = state.get("repoSummary", "")

    CODE_LANGS = {
        "python", "javascript", "typescript", "java", "go", "ruby",
        "php", "csharp", "cpp", "c", "rust", "kotlin", "swift", "scala",
    }
    target_files = [f for f in files if f["language"] in CODE_LANGS]
    target_files = target_files[:MAX_ANALYZE_FILES]

    all_bugs: list[Bug] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {
            ex.submit(_analyse_file_security, f, collection_name, repo_summary, None): f
            for f in target_files
        }
        for future in as_completed(futures):
            try:
                all_bugs.extend(future.result())
            except Exception:
                pass

    return {
        "securityBugs": all_bugs,
        "stage": "security_scan",
        "progress": 60,
    }
