"""
Code Fix Agent Node
────────────────────
Applies ONLY the human-approved bug fixes using Google Gemini gemini-1.5-flash.
"""

from __future__ import annotations

import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed

from google import genai
from google.genai import types as genai_types

# pyrefly: ignore [missing-import]
from ..state import Bug, FileInfo, FixedFile, RepoState
# pyrefly: ignore [missing-import]
from ..tools.vector_store import query_similar

MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
MAX_WORKERS = 2
CONTEXT_CHUNKS = 2

SYSTEM_PROMPT = """\
You are a principal software engineer applying targeted bug fixes.

Rules (MUST follow):
1. Apply ONLY the fixes described in the bug list — change nothing else
2. Preserve ALL formatting, indentation, comments, and unrelated logic exactly
3. Return the COMPLETE fixed file (not a patch or diff)
4. List every distinct change you made

Return ONLY this JSON object (no markdown, no prose):
{
  "fixedContent": "<complete fixed file as a string>",
  "changesApplied": ["<change 1>", "<change 2>", ...]
}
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


def _fix_file(
    file_info: FileInfo,
    bugs_for_file: list[Bug],
    collection_name: str,
) -> FixedFile | None:
    file_path = file_info["filePath"]
    content = file_info["content"]

    bug_list_text = "\n".join(
        f"- Line {b.get('line', '?')}: [{b.get('severity')}] {b.get('type')}: "
        f"{b.get('description')} | Fix: {b.get('suggestedFix')}"
        for b in bugs_for_file
    )

    try:
        file_embedding = _embed_text(content[:4000])
        related = query_similar(
            collection_name,
            file_embedding,
            top_k=CONTEXT_CHUNKS,
            exclude_file=file_path,
        )
        context_block = ""
        if related:
            parts = ["\n\n=== RELATED FILES (for context) ==="]
            for r in related:
                parts.append(f"\n-- {r['metadata']['filePath']} --\n{r['document'][:500]}")
            context_block = "".join(parts)
    except Exception:
        context_block = ""

    _, ext = os.path.splitext(file_path)
    lang = ext.lstrip(".") or "text"

    prompt = (
        f"Apply the following bug fixes to this file.\n"
        f"Change ONLY what is needed for these specific bugs.\n\n"
        f"File: {file_path}\n\n"
        f"Bugs to fix:\n{bug_list_text}\n\n"
        f"Original file:\n```{lang}\n{content[:12000]}\n```"
        f"{context_block}\n\n"
        f"Return ONLY the JSON object with fixedContent and changesApplied."
    )

    try:
        client = _get_client()
        resp = client.models.generate_content(
            model=MODEL,
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.05,
                max_output_tokens=4096,
            ),
        )
        raw = resp.text.strip()
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        result = json.loads(raw)

        return FixedFile(
            file=file_path,
            originalContent=content,
            fixedContent=result.get("fixedContent", content),
            changesApplied=result.get("changesApplied", []),
        )

    except (json.JSONDecodeError, Exception):
        return None


def code_fix_agent(state: RepoState) -> dict:
    """LangGraph node: apply approved fixes to each affected file."""
    approved_ids: list[str] = state.get("approvedBugIds", [])
    all_bugs: list[Bug] = state.get("bugs", [])
    files: list[FileInfo] = state.get("files", [])
    collection_name = state.get("collectionName", "")

    if not approved_ids:
        return {"fixedFiles": [], "stage": "done", "progress": 100}

    approved_set = set(approved_ids)
    approved_bugs = [b for b in all_bugs if b["id"] in approved_set]

    bugs_by_file: dict[str, list[Bug]] = defaultdict(list)
    for bug in approved_bugs:
        bugs_by_file[bug["file"]].append(bug)

    file_map: dict[str, FileInfo] = {f["filePath"]: f for f in files}
    fixed_files: list[FixedFile] = []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = {
            ex.submit(_fix_file, file_map[fp], bugs, collection_name): fp
            for fp, bugs in bugs_by_file.items()
            if fp in file_map
        }
        for future in as_completed(futures):
            try:
                result = future.result()
                if result:
                    fixed_files.append(result)
            except Exception:
                pass

    return {
        "fixedFiles": fixed_files,
        "stage": "done",
        "progress": 100,
        "awaitingApproval": False,
    }
