"""
Human Approval Node
────────────────────
This node implements the human-in-the-loop checkpoint using LangGraph's
`interrupt()` primitive (langgraph >= 0.2).

When the graph reaches this node it pauses execution and surfaces the
current bug list to the caller. The graph thread is preserved in the
checkpointer so it can be resumed later when the human submits their
selected bug IDs.

Resumption
  After the human selects bugs, the Node.js backend calls:
    POST /jobs/{job_id}/approve  { "selectedBugIds": [...] }
  The FastAPI service resumes the graph via:
    graph.invoke(Command(resume=selected_bug_ids), config=thread_config)

  LangGraph replays the human_approval node with the resumed value,
  which becomes the return value of interrupt(). The node then writes
  the approved IDs to state and execution continues to code_fix_agent.
"""

from __future__ import annotations

# pyrefly: ignore [missing-import]
from langgraph.types import interrupt

# pyrefly: ignore [missing-import]
from ..state import RepoState


def human_approval(state: RepoState) -> dict:
    """
    LangGraph node: pause and wait for human bug selection.

    Returns the approved bug IDs provided by the human via interrupt resume.
    """
    bugs = state.get("bugs", [])

    # Pause here — execution resumes when the caller provides selected IDs
    approved_ids: list[str] = interrupt({
        "message": "Select which bugs to fix",
        "bugCount": len(bugs),
        "bugs": [
            {
                "id": b["id"],
                "file": b["file"],
                "line": b["line"],
                "severity": b["severity"],
                "type": b["type"],
                "description": b["description"],
            }
            for b in bugs
        ],
    })

    return {
        "approvedBugIds": approved_ids if isinstance(approved_ids, list) else [],
        "awaitingApproval": False,
        "stage": "fixing",
        "progress": 85,
    }
