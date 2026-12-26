"""
Validation Agent Node
──────────────────────
Merges results from the security_agent and bug_analysis_agent,
then performs deduplication, confidence filtering, and re-ranking.

Deduplication strategy
  Two bugs are considered duplicates when:
    • Same file AND
    • Line numbers within 3 of each other AND
    • Edit distance of their type labels is < 0.5 (fuzzy match)

Re-ranking
  Bugs are sorted by:
    1. Severity  (Critical > High > Medium > Low)
    2. Confidence (descending)
    3. File path  (alphabetical — groups file-level issues together)

Confidence filter
  Bugs with confidence < 0.3 are dropped (likely false positives).
"""

from __future__ import annotations

import uuid
from difflib import SequenceMatcher

from ..state import Bug, RepoState

SEVERITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
MIN_CONFIDENCE = 0.3


def _severity_key(bug: Bug) -> int:
    return SEVERITY_ORDER.get(bug.get("severity", "Low"), 3)


def _are_duplicates(a: Bug, b: Bug) -> bool:
    if a["file"] != b["file"]:
        return False
    line_close = abs(a.get("line", 0) - b.get("line", 0)) <= 3
    if not line_close:
        return False
    ratio = SequenceMatcher(None, a["type"].lower(), b["type"].lower()).ratio()
    return ratio > 0.5


def _deduplicate(bugs: list[Bug]) -> list[Bug]:
    unique: list[Bug] = []
    for bug in bugs:
        is_dup = any(_are_duplicates(bug, existing) for existing in unique)
        if not is_dup:
            unique.append(bug)
    return unique


def _ensure_ids(bugs: list[Bug]) -> list[Bug]:
    for b in bugs:
        if not b.get("id"):
            b["id"] = str(uuid.uuid4())
    return bugs


def validation_agent(state: RepoState) -> dict:
    """LangGraph node: merge, deduplicate, and rank all found bugs."""
    security_bugs: list[Bug] = state.get("securityBugs", [])
    analysis_bugs: list[Bug] = state.get("analysisBugs", [])

    combined = list(security_bugs) + list(analysis_bugs)

    # Confidence filter
    filtered = [b for b in combined if b.get("confidence", 1.0) >= MIN_CONFIDENCE]

    # Deduplication
    deduped = _deduplicate(filtered)

    # Ensure all bugs have IDs
    _ensure_ids(deduped)

    # Re-rank
    ranked = sorted(
        deduped,
        key=lambda b: (
            _severity_key(b),
            -(b.get("confidence", 0.5)),
            b.get("file", ""),
        ),
    )

    return {
        "bugs": ranked,
        "awaitingApproval": True,
        "stage": "awaiting_approval",
        "progress": 80,
    }
