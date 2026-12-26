"""
LangGraph Pipeline Graph
────────────────────────
Defines the full analysis + fix pipeline as a compiled StateGraph.

Node execution order
  START
    │
    ▼
  repository_agent      ← clone repo, walk files, summarise
    │
    ▼
  chunking_agent        ← split large files into overlapping chunks
    │
    ▼
  embedding_agent       ← embed all chunks → numpy vector store
    │
    ├──────────────────┐
    ▼                  ▼
  security_agent   bug_analysis_agent   ← parallel (both write to state via reducers)
    │                  │
    └──────────────────┘
               │
               ▼
          validation_agent   ← merge, dedup, rank
               │
               ▼
          human_approval     ← interrupt() — waits for user bug selection
               │
               ▼
          code_fix_agent     ← apply approved fixes with RAG context
               │
               ▼
             END

Checkpointing
  Uses LangGraph's MemorySaver (in-process). Swap for AsyncSqliteSaver
  or AsyncPostgresSaver for production multi-replica deployments.

Human-in-the-loop
  The human_approval node calls interrupt(), which pauses the thread.
  Resumption happens via:
    graph.invoke(Command(resume=selected_ids), config=thread_config)

Error routing
  Any node can return {"stage": "failed", "errors": [...]} to short-circuit
  the pipeline. The routing functions check for errors and jump to END.
"""

from __future__ import annotations

# pyrefly: ignore [missing-import]
from langgraph.checkpoint.memory import MemorySaver
# pyrefly: ignore [missing-import]
from langgraph.graph import END, START, StateGraph

from .nodes.bug_analysis_agent import bug_analysis_agent
from .nodes.chunking_agent import chunking_agent
from .nodes.code_fix_agent import code_fix_agent
from .nodes.embedding_agent import embedding_agent
from .nodes.human_approval import human_approval
from .nodes.repository_agent import repository_agent
from .nodes.security_agent import security_agent
from .nodes.validation_agent import validation_agent
from .state import RepoState


def _has_errors(state: RepoState) -> bool:
    """True if any node has recorded a failure in the errors list."""
    errors = state.get("errors", [])
    stage = state.get("stage", "")
    return bool(errors) or stage == "failed"


def _route_after_repository(state: RepoState) -> str:
    if _has_errors(state):
        return END
    return "chunking_agent"


def _route_after_chunking(state: RepoState) -> str:
    if _has_errors(state):
        return END
    return "embedding_agent"


def _route_after_embedding(state: RepoState) -> list[str]:
    """Fan out to both analysis agents in parallel, or short-circuit on errors."""
    if _has_errors(state):
        return [END]
    return ["security_agent", "bug_analysis_agent"]


def build_graph() -> StateGraph:
    builder = StateGraph(RepoState)

    builder.add_node("repository_agent", repository_agent)
    builder.add_node("chunking_agent", chunking_agent)
    builder.add_node("embedding_agent", embedding_agent)
    builder.add_node("security_agent", security_agent)
    builder.add_node("bug_analysis_agent", bug_analysis_agent)
    builder.add_node("validation_agent", validation_agent)
    builder.add_node("human_approval", human_approval)
    builder.add_node("code_fix_agent", code_fix_agent)

    # Each early node has an error exit so failures are caught immediately
    builder.add_edge(START, "repository_agent")

    builder.add_conditional_edges(
        "repository_agent",
        _route_after_repository,
        ["chunking_agent", END],
    )

    builder.add_conditional_edges(
        "chunking_agent",
        _route_after_chunking,
        ["embedding_agent", END],
    )

    # Parallel fan-out to both analysis agents
    builder.add_conditional_edges(
        "embedding_agent",
        _route_after_embedding,
        ["security_agent", "bug_analysis_agent", END],
    )

    # Both agents converge at validation
    builder.add_edge("security_agent", "validation_agent")
    builder.add_edge("bug_analysis_agent", "validation_agent")

    # Human approval → fix → done
    builder.add_edge("validation_agent", "human_approval")
    builder.add_edge("human_approval", "code_fix_agent")
    builder.add_edge("code_fix_agent", END)

    return builder


checkpointer = MemorySaver()

graph = build_graph().compile(checkpointer=checkpointer)
