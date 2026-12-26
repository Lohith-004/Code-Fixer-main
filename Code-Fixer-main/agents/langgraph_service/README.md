# Auto Bug Fix — LangGraph AI Microservice

The AI brain of the system. A Python FastAPI service that wraps a LangGraph multi-agent pipeline. Eight specialized agents cooperate through a shared state object to clone, analyze, and fix code in any public GitHub repository.

**Stack:** Python 3 · FastAPI · LangGraph 0.2+ · OpenAI GPT-4o · NumPy RAG · GitPython

---

## Table of Contents

1. [Role of the AI Service](#1-role-of-the-ai-service)
2. [Agent Pipeline Overview](#2-agent-pipeline-overview)
3. [Agent Communication Model](#3-agent-communication-model)
4. [Agent-by-Agent Deep Dive](#4-agent-by-agent-deep-dive)
5. [The RAG System](#5-the-rag-system)
6. [Human-in-the-Loop Mechanism](#6-human-in-the-loop-mechanism)
7. [LangGraph State Schema](#7-langgraph-state-schema)
8. [FastAPI Endpoints](#8-fastapi-endpoints)
9. [Job Lifecycle](#9-job-lifecycle)
10. [Error Handling](#10-error-handling)
11. [File Reference](#11-file-reference)
12. [Configuration Reference](#12-configuration-reference)

---

## 1. Role of the AI Service

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                      AI Service Responsibilities                               │
│                                                                                │
│  ✓  Receive a GitHub repo URL and return a jobId immediately                 │
│  ✓  Run the 8-agent LangGraph pipeline in a background thread               │
│  ✓  Clone the repository from GitHub                                         │
│  ✓  Split code files into embedding-ready chunks                            │
│  ✓  Embed all chunks using OpenAI text-embedding-3-small                    │
│  ✓  Run security analysis with cross-file RAG context (OWASP/CWE focus)    │
│  ✓  Run general bug analysis with cross-file RAG context (in parallel)     │
│  ✓  Deduplicate, filter, and rank all found bugs                            │
│  ✓  Pause at human_approval (interrupt) — wait for user selection           │
│  ✓  Resume with selected bug IDs and apply targeted fixes via GPT-4o       │
│  ✓  Serve a ZIP archive of all fixed files                                  │
│  ✓  Report progress and stage at each step for the polling UI              │
│                                                                                │
│  ✗  Does NOT know about the frontend                                        │
│  ✗  Does NOT manage user sessions or auth                                   │
│  ✗  Does NOT persist to a database (MemorySaver is in-process)             │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Agent Pipeline Overview

```
                              ╔══════════════════════════════╗
  GitHub.com ─── git clone ──►║  1. repository_agent         ║
                              ║  • shallow clone (depth=1)    ║
                              ║  • walk files (max 500)       ║
                              ║  • filter binaries + deps     ║
                              ║  • GPT-4o repo summary        ║
                              ╚══════════════════════════════╝
                                            │
                                            ▼ state.files = [FileInfo...]
                              ╔══════════════════════════════╗
                              ║  2. chunking_agent           ║
                              ║  • 400-line chunks           ║
                              ║  • 30-line overlap           ║
                              ║  • stable chunk IDs          ║
                              ╚══════════════════════════════╝
                                            │
                                            ▼ state.chunks = [Chunk...]
                              ╔══════════════════════════════╗
                              ║  3. embedding_agent          ║
                              ║  • text-embedding-3-small    ║
                              ║  • batches of 100            ║
                              ║  • stores in numpy store     ║
                              ╚══════════════════════════════╝
                                            │
                          ┌─────────────────┴─────────────────┐
                          │  parallel fan-out (both run at     │
                          │  the same time via LangGraph)      │
                          ▼                                     ▼
          ╔══════════════════════════╗   ╔══════════════════════════╗
          ║  4. security_agent       ║   ║  5. bug_analysis_agent   ║
          ║  • OWASP Top 10          ║   ║  • null/undefined deref  ║
          ║  • CWE classifications   ║   ║  • off-by-one errors     ║
          ║  • injection flaws       ║   ║  • logic errors          ║
          ║  • hardcoded secrets     ║   ║  • resource leaks        ║
          ║  • broken crypto         ║   ║  • race conditions       ║
          ║  • 6 files in parallel   ║   ║  • N+1 query patterns    ║
          ║  writes: securityBugs    ║   ║  writes: analysisBugs    ║
          ╚══════════════════════════╝   ╚══════════════════════════╝
                          │                                     │
                          └─────────────────┬─────────────────┘
                                            │  both write to separate
                                            │  state keys, then merge
                                            ▼
                              ╔══════════════════════════════╗
                              ║  6. validation_agent         ║
                              ║  • merge securityBugs +      ║
                              ║    analysisBugs              ║
                              ║  • fuzzy dedup               ║
                              ║  • confidence filter (>0.3)  ║
                              ║  • re-rank by severity       ║
                              ╚══════════════════════════════╝
                                            │
                                            ▼ state.bugs = [Bug...]
                              ╔══════════════════════════════╗
                              ║  7. human_approval           ║ ← GRAPH PAUSES
                              ║  • interrupt()               ║   HERE
                              ║  • graph state checkpointed  ║
                              ║  • waits for POST /approve   ║
                              ╚══════════════════════════════╝
                                            │
                                            │ resumed with selectedBugIds
                                            ▼
                              ╔══════════════════════════════╗
                              ║  8. code_fix_agent           ║
                              ║  • RAG context per file      ║
                              ║  • one GPT-4o call per file  ║
                              ║  • all bugs in a file fixed  ║
                              ║    in a single call          ║
                              ║  • 4 files in parallel       ║
                              ╚══════════════════════════════╝
                                            │
                                            ▼ state.fixedFiles = [FixedFile...]
                                           END
```

---

## 3. Agent Communication Model

Agents do NOT call each other directly. They communicate exclusively through a **shared `RepoState` TypedDict** that LangGraph manages and checkpoints.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    How Agents Share State                                    │
│                                                                              │
│  Each agent:                                                                 │
│    - Receives the FULL current state as input                               │
│    - Reads only the fields it needs                                         │
│    - Returns a PARTIAL dict of the fields it wants to update                │
│    - LangGraph merges the partial dict into the shared state                │
│                                                                              │
│  Example — embedding_agent:                                                 │
│                                                                              │
│    def embedding_agent(state: RepoState) -> dict:                          │
│        chunks = state["chunks"]          ← READ from previous agents        │
│        ...                                                                   │
│        return {                          ← WRITE to shared state             │
│            "collectionName": name,                                           │
│            "embeddingsDone": True,                                           │
│            "stage": "analyzing",                                             │
│            "progress": 40,                                                   │
│        }                                                                     │
│                                                                              │
│  Parallel agents use REDUCERS to avoid write conflicts:                     │
│                                                                              │
│    class RepoState(TypedDict):                                              │
│        securityBugs: Annotated[list[Bug], operator.add]  ← appended        │
│        analysisBugs: Annotated[list[Bug], operator.add]  ← appended        │
│                                                                              │
│    When security_agent writes securityBugs = [b1, b2]                      │
│    and bug_analysis_agent writes analysisBugs = [b3, b4]                   │
│    at the same time — LangGraph uses operator.add to APPEND                │
│    both results without one overwriting the other.                          │
└─────────────────────────────────────────────────────────────────────────────┘
```

### State flow between agents

```
  ─────────────────────────────────────────────────────────────────────────
  Field                  Written by              Read by
  ─────────────────────────────────────────────────────────────────────────
  repoUrl                (initial state)         repository_agent
  jobId                  (initial state)         embedding_agent, code_fix_agent
  repoPath               repository_agent        (cleanup reference)
  files                  repository_agent        chunking_agent
  totalFiles             repository_agent        status endpoint (file count)
  repoSummary            repository_agent        security_agent, bug_analysis_agent
  chunks                 chunking_agent          embedding_agent
  totalChunks            chunking_agent          (informational)
  collectionName         embedding_agent         security_agent, bug_analysis_agent, code_fix_agent
  embeddingsDone         embedding_agent         (routing guard)
  securityBugs           security_agent          validation_agent (via reducer)
  analysisBugs           bug_analysis_agent      validation_agent (via reducer)
  bugs                   validation_agent        human_approval, code_fix_agent, status endpoint
  approvedBugIds         human_approval          code_fix_agent
  awaitingApproval       validation_agent        status endpoint (triggers translation)
  fixedFiles             code_fix_agent          status endpoint, download endpoint
  stage                  every agent             status endpoint, progress display
  progress               every agent             status endpoint, progress bar
  errors                 any failing agent       routing functions (→ END on error)
  ─────────────────────────────────────────────────────────────────────────
```

---

## 4. Agent-by-Agent Deep Dive

### Agent 1: `repository_agent`

**Input:** `state.repoUrl`
**Output:** `state.files`, `state.repoPath`, `state.totalFiles`, `state.repoSummary`

```
  repository_agent workflow:

  repoUrl
    │
    ▼
  git clone --depth=1 --quiet <repoUrl> /tmp/autobugfix_lg_XXXX
    │  timeout = 120 seconds
    │  on failure → return {"stage":"failed","errors":["git clone failed: ..."]}
    │
    ▼
  walk all files in the temp directory:
    │
    ├── skip: .git, node_modules, __pycache__, .venv, vendor, target ...
    ├── skip: binary extensions (.png, .jpg, .class, .jar, .so, .exe ...)
    ├── skip: generated files (*.min.js, *.min.css, *.map)
    ├── skip: files > 150 KB
    ├── skip: empty files (0 bytes)
    └── stop after 500 files
    │
    ▼
  for each file:
    read content as UTF-8
    detect language from extension (.java → "java", .py → "python", ...)
    record: filePath, content, language, sizeBytes, lineCount
    │
    ▼
  call GPT-4o with file manifest (first 80 files listed)
  → one-paragraph repo summary
  (wrapped in try/except — if API fails, returns "Repository with N files.")
    │
    ▼
  return { files, repoPath, totalFiles, repoSummary, stage:"chunking", progress:10 }
```

**Supported languages (via extension mapping):**
`.py .js .jsx .ts .tsx .java .c .cpp .h .cs .go .rb .php .swift .kt .rs .scala .html .css .scss .json .yaml .toml .sh .sql .graphql .vue .svelte .r .lua .xml`

---

### Agent 2: `chunking_agent`

**Input:** `state.files`
**Output:** `state.chunks`, `state.totalChunks`

```
  chunking_agent workflow:

  for each file in state.files:
    │
    ├── if lineCount ≤ 400:
    │     → single chunk: chunkId = "path/to/file.java__chunk0"
    │
    └── if lineCount > 400:
          split into overlapping windows:
          
          window 1: lines   1–400  (chunk 0)
          window 2: lines 371–770  (chunk 1)  ← 30-line overlap with window 1
          window 3: lines 741–1140 (chunk 2)  ← 30-line overlap with window 2
          ...

          WHY OVERLAP? Code context matters. A class definition on line 395
          would be lost without overlap between the first and second chunk.

  Chunk object:
  {
    chunkId:     "src/SqlInjection.java__chunk0",
    filePath:    "src/SqlInjection.java",
    content:     "... 400 lines of Java ...",
    startLine:   1,
    endLine:     400,
    chunkIndex:  0,
    totalChunks: 3,
    language:    "java",
  }

  return { chunks: [...], totalChunks: N, stage:"embedding", progress:20 }
```

---

### Agent 3: `embedding_agent`

**Input:** `state.chunks`, `state.jobId`
**Output:** `state.collectionName`, `state.embeddingsDone`

```
  embedding_agent workflow:

  collectionName = "job_<jobId with dashes removed>"

  for each chunk, prepend a header:
    "File: src/SqlInjection.java\nLines 1–400 (chunk 1/3):\n\n<code>"

  split chunks into batches of 100

  for each batch:
    call OpenAI text-embedding-3-small
    receive 1536-dimensional float32 vectors
    store in numpy vector store at collection_name

  The numpy vector store is in-process memory:
  {
    "job_abc123_...": {
      ids:       ["src/file.java__chunk0", ...],
      vectors:   np.ndarray(shape=(N, 1536), dtype=float32),
      documents: ["File: src/file.java\nLines 1–400:\n\n..."],
      metadatas: [{"filePath": "src/file.java", "startLine": 1, ...}]
    }
  }

  return { collectionName, embeddingsDone:True, stage:"analyzing", progress:40 }

  on failure (e.g. no API key):
  return { stage:"failed", errors:["Embedding failed: <error>"] }
  → conditional edge routes to END immediately
```

---

### Agent 4: `security_agent` (runs in parallel with bug_analysis_agent)

**Input:** `state.files`, `state.collectionName`, `state.repoSummary`
**Output:** `state.securityBugs` (appended via operator.add reducer)

```
  security_agent workflow:

  filter to security-relevant languages:
  Python, JavaScript, TypeScript, Java, Go, Ruby, PHP, C#, C, C++, Rust,
  Kotlin, Swift, Scala

  for each file (up to 6 files in parallel via ThreadPoolExecutor):
    │
    ├── embed file content (first 6000 chars) with text-embedding-3-small
    │
    ├── query vector store for 3 most similar chunks from OTHER files
    │   (cross-file RAG context — enables detecting "file A is vulnerable
    │    because of how file B exports its query helper")
    │
    ├── build GPT-4o prompt:
    │   - system: "You are an elite application security engineer (OWASP/CWE)..."
    │   - user:   repo summary + file content + related code snippets + instructions
    │
    └── call GPT-4o → parse JSON array of Bug objects

  Security issues detected:
  ┌──────────────────────────────────────────────────────────────┐
  │  SQL / NoSQL injection          XML External Entity (XXE)    │
  │  Cross-site scripting (XSS)     SSRF                        │
  │  Command/shell injection         IDOR                        │
  │  Path traversal                 Missing authentication       │
  │  Hardcoded secrets/API keys     Broken cryptography          │
  │  Insecure deserialization       Open redirect               │
  │  Race conditions (security)     Buffer overflow              │
  └──────────────────────────────────────────────────────────────┘

  Each Bug object:
  {
    id:          "uuid-v4",
    file:        "src/SqlInjection.java",
    line:        42,
    severity:    "Critical",      // Critical | High | Medium | Low
    type:        "SQL Injection",
    description: "User input concatenated into SQL at line 42...",
    suggestedFix:"Use PreparedStatement with parameterized queries",
    category:    "security",
    confidence:  0.95,            // 0.0–1.0
    relatedFiles:["src/DBUtil.java"]
  }

  writes to: state.securityBugs (appended, not overwritten)
```

---

### Agent 5: `bug_analysis_agent` (runs in parallel with security_agent)

**Input:** `state.files`, `state.collectionName`, `state.repoSummary`
**Output:** `state.analysisBugs` (appended via operator.add reducer)

```
  bug_analysis_agent workflow:
  (identical structure to security_agent, different system prompt and focus)

  Bugs detected:
  ┌──────────────────────────────────────────────────────────────┐
  │  Null/None/undefined dereference    Missing error handling   │
  │  Off-by-one errors                  Resource leaks           │
  │  Wrong comparison operators         Memory leaks             │
  │  Logic errors / dead branches       Infinite loops           │
  │  Race conditions (non-security)     N+1 query patterns       │
  │  Blocking async operations          Integer overflow         │
  │  Unused variables / dead code       Type mismatches          │
  │  Deprecated API usage               Missing input validation │
  └──────────────────────────────────────────────────────────────┘

  category field: "bug" | "performance" | "style"

  writes to: state.analysisBugs (appended, not overwritten)
```

### How parallel agents avoid write conflicts

```
  LangGraph executes security_agent and bug_analysis_agent in parallel.
  Both try to write to state at the same time.

  Without reducers, one would overwrite the other.
  With reducers, both writes are MERGED.

  State definition:
    class RepoState(TypedDict):
        securityBugs: Annotated[list[Bug], operator.add]
        analysisBugs: Annotated[list[Bug], operator.add]

  LangGraph's merge logic:
    security_agent writes:    { "securityBugs": [B1, B2] }
    bug_analysis_agent writes: { "analysisBugs": [B3, B4] }

    Final state after merge:
    {
      "securityBugs": [B1, B2],   ← operator.add appended to []
      "analysisBugs": [B3, B4],   ← operator.add appended to []
    }

  validation_agent then reads BOTH lists and combines them.
```

---

### Agent 6: `validation_agent`

**Input:** `state.securityBugs`, `state.analysisBugs`
**Output:** `state.bugs` (final merged, deduped, ranked list)

```
  validation_agent workflow:

  1. Combine: combined = securityBugs + analysisBugs

  2. Confidence filter:
     drop any bug where confidence < 0.3
     (low-confidence findings are likely hallucinations)

  3. Fuzzy deduplication:
     two bugs are duplicates when ALL of these are true:
     - same file path
     - line numbers within 3 of each other
     - SequenceMatcher("type_a", "type_b").ratio() > 0.5
     (catches "SQL injection" vs "SQL Injection vulnerability" as duplicates)

  4. Ensure all bugs have UUIDs (assign if missing)

  5. Re-rank by (severity, -confidence, file_path):
     Critical at top, then High, Medium, Low
     within same severity: higher confidence first
     within same severity+confidence: alphabetical by file

  6. Set awaitingApproval = True (signals gateway to translate status)

  return { bugs: ranked, awaitingApproval: True, stage:"awaiting_approval", progress:80 }
```

---

### Agent 7: `human_approval` (the interrupt node)

**Input:** `state.bugs`
**Output:** `state.approvedBugIds` (after resumption)

```
  human_approval workflow:

  ┌─────────────────────────────────────────────────────────────────────┐
  │  FIRST INVOCATION (before human input):                             │
  │                                                                      │
  │  approved_ids = interrupt({                                         │
  │    "message": "Select which bugs to fix",                           │
  │    "bugCount": len(bugs),                                           │
  │    "bugs": [summarized bug list],                                   │
  │  })                                                                 │
  │                                                                      │
  │  ↑ interrupt() raises GraphInterrupt internally                     │
  │  ↑ LangGraph catches GraphInterrupt, saves full state to            │
  │    MemorySaver (checkpointer) under thread_id=jobId                 │
  │  ↑ The graph.stream() generator ends (StopIteration)               │
  │  ↑ Job status becomes "awaiting_approval"                           │
  │                                                                      │
  │  THE FUNCTION NEVER RETURNS AT THIS POINT.                         │
  │  Python execution is suspended inside interrupt().                  │
  └─────────────────────────────────────────────────────────────────────┘

  [USER REVIEWS BUG LIST IN BROWSER, SELECTS BUGS, CLICKS APPROVE]

  ┌─────────────────────────────────────────────────────────────────────┐
  │  RESUMPTION (after POST /jobs/:id/approve):                         │
  │                                                                      │
  │  graph.invoke(                                                      │
  │    Command(resume=selected_bug_ids),    ← IDs chosen by user       │
  │    config={"configurable":{"thread_id": job_id}}                   │
  │  )                                                                  │
  │                                                                      │
  │  LangGraph restores full state from MemorySaver                    │
  │  Re-runs human_approval node from the beginning                    │
  │  interrupt() now RETURNS selected_bug_ids instead of raising       │
  │                                                                      │
  │  approved_ids = selected_bug_ids   ← provided by Command(resume=) │
  │                                                                      │
  │  return {                                                           │
  │    approvedBugIds: approved_ids,                                   │
  │    awaitingApproval: False,                                        │
  │    stage: "fixing",                                                │
  │    progress: 85,                                                   │
  │  }                                                                  │
  └─────────────────────────────────────────────────────────────────────┘
```

---

### Agent 8: `code_fix_agent`

**Input:** `state.approvedBugIds`, `state.bugs`, `state.files`, `state.collectionName`
**Output:** `state.fixedFiles`

```
  code_fix_agent workflow:

  1. Map approved bug IDs to Bug objects
  2. Group bugs by file path
  3. For each affected file (up to 4 in parallel):
     │
     ├── embed file content (first 4000 chars)
     │   → query vector store for 2 related chunks from other files
     │   (RAG context helps GPT-4o understand how this file interacts with others)
     │
     ├── build GPT-4o prompt:
     │   - system: "You are a principal software engineer applying targeted fixes..."
     │   - user:   full file content
     │           + list of bugs to fix in this file (with line numbers + descriptions)
     │           + related code snippets from vector store
     │           + instructions: fix ONLY the listed bugs, preserve everything else
     │
     ├── call GPT-4o (temperature=0.05 for determinism, max_tokens=4096)
     │
     └── parse JSON response:
         {
           "fixedContent":    "... complete fixed file ...",
           "changesApplied":  ["Line 42: Replaced string concat with PreparedStatement"]
         }
         on parse failure → falls back to original content (no change)

  4. Collect all FixedFile objects

  return {
    fixedFiles: [
      {
        file:            "src/SqlInjection.java",
        originalContent: "...",
        fixedContent:    "...",
        changesApplied:  ["..."]
      }
    ],
    stage: "done",
    progress: 100
  }
```

**Why one GPT-4o call per file (not per bug)?**
Multiple bugs in the same file must be fixed together. If bug A changes line 42 and bug B changes line 45, fixing them separately could produce conflicting diffs. A single call fixes all bugs in the file atomically.

---

## 5. The RAG System

RAG (Retrieval-Augmented Generation) gives the AI agents cross-file context — without it, an agent analyzing `SqlInjection.java` would not know how `DBUtil.java` is structured or what security helpers already exist.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          RAG Architecture                                    │
│                                                                              │
│  WRITE PHASE (embedding_agent):                                             │
│                                                                              │
│   chunk text  ──► text-embedding-3-small ──► 1536-dim vector               │
│                                                    │                        │
│                                                    ▼                        │
│   numpy store: { "job_abc": {                                               │
│     ids:       [...],                                                       │
│     vectors:   np.ndarray(N, 1536),    ← float32, cosine-comparable        │
│     documents: [...],                                                       │
│     metadatas: [{ filePath, startLine, endLine, ... }]                     │
│   }}                                                                        │
│                                                                              │
│  READ PHASE (security_agent, bug_analysis_agent, code_fix_agent):          │
│                                                                              │
│   file content                                                              │
│       │                                                                     │
│       ▼                                                                     │
│   text-embedding-3-small ──► query_vector (1536 dim)                       │
│       │                                                                     │
│       ▼                                                                     │
│   cosine_similarity(query_vector, all_stored_vectors)                      │
│       │                                                                     │
│       ▼                                                                     │
│   top-K results (excluding same file — no self-context)                    │
│       │                                                                     │
│       ▼                                                                     │
│   include in GPT-4o prompt as "related code context"                       │
│                                                                              │
│  Cosine similarity formula:                                                 │
│   similarity = (query · stored) / (|query| × |stored|)                    │
│              = dot product of unit-normalized vectors                       │
└─────────────────────────────────────────────────────────────────────────────┘
```

**Why numpy instead of ChromaDB?**
NumPy is available, portable, and zero-dependency. The interface (`upsert_chunks`, `query_similar`) is identical to what a vector database would expose — swapping in Pinecone or Weaviate for production requires only replacing `vector_store.py`.

---

## 6. Human-in-the-Loop Mechanism

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    LangGraph interrupt() Lifecycle                           │
│                                                                              │
│  ANALYSIS PHASE:                                                            │
│                                                                              │
│  Thread A (background)              Checkpointer (MemorySaver)              │
│  ─────────────────────────          ───────────────────────────             │
│  validation_agent runs              saves state: { bugs:[...], progress:80} │
│  ↓                                                                          │
│  human_approval node starts                                                 │
│  ↓                                                                          │
│  interrupt({...}) called            saves interrupted state                 │
│  ↓                                  key: thread_id=job_abc123              │
│  GraphInterrupt raised                                                      │
│  ↓                                                                          │
│  graph.stream() ends                                                        │
│  ↓                                                                          │
│  _run_analysis() catches it                                                 │
│  → sets job status = "awaiting_approval"                                   │
│                                                                              │
│  ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ USER REVIEWS BUGS ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─      │
│                                                                              │
│  FIX PHASE:                                                                 │
│                                                                              │
│  Thread B (background)              Checkpointer                            │
│  ─────────────────────────          ───────────────────────────             │
│  POST /jobs/abc123/approve                                                  │
│  selectedBugIds = ["id1","id2"]                                            │
│  ↓                                                                          │
│  graph.invoke(                      restores state from                     │
│    Command(resume=["id1","id2"]),   key thread_id=job_abc123               │
│    config={thread_id:"abc123"}      re-runs human_approval node            │
│  )                                                                          │
│  ↓                                                                          │
│  interrupt() returns ["id1","id2"]  (no more pause — value is provided)   │
│  ↓                                                                          │
│  human_approval returns             { approvedBugIds: ["id1","id2"] }      │
│  ↓                                                                          │
│  code_fix_agent runs                                                        │
│  ↓                                                                          │
│  graph completes                                                            │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## 7. LangGraph State Schema

The full `RepoState` TypedDict defined in `state.py`:

```python
class RepoState(TypedDict):
    # ── Input ──────────────────────────────────────────────────────────────
    repoUrl:        str           # "https://github.com/WebGoat/WebGoat"
    jobId:          str           # UUID from POST /analyze

    # ── Repository ─────────────────────────────────────────────────────────
    repoPath:       str           # "/tmp/autobugfix_lg_xxxx" (temp dir)
    files:          list[FileInfo]# all code files read from disk
    totalFiles:     int           # count of files processed
    repoSummary:    str           # GPT-4o one-paragraph description

    # ── Chunks ─────────────────────────────────────────────────────────────
    chunks:         list[Chunk]   # all chunks from all files
    totalChunks:    int           # total chunk count

    # ── Vector store ───────────────────────────────────────────────────────
    collectionName: str           # "job_<jobId without dashes>"
    embeddingsDone: bool          # True once embedding_agent completes

    # ── Parallel analysis (reducers allow concurrent writes) ────────────────
    securityBugs:  Annotated[list[Bug], operator.add]   # from security_agent
    analysisBugs:  Annotated[list[Bug], operator.add]   # from bug_analysis_agent

    # ── Merged + validated ─────────────────────────────────────────────────
    bugs:           list[Bug]     # from validation_agent (ranked + deduped)

    # ── Human approval ─────────────────────────────────────────────────────
    approvedBugIds: list[str]     # IDs selected by user via POST /approve
    awaitingApproval: bool        # True when graph is paused at human_approval

    # ── Fix results ────────────────────────────────────────────────────────
    fixedFiles:     list[FixedFile]  # from code_fix_agent

    # ── Progress tracking ──────────────────────────────────────────────────
    stage:          str           # current pipeline stage name
    progress:       int           # 0–100 percentage

    # ── Error tracking ─────────────────────────────────────────────────────
    errors:         list[str]     # accumulated error messages

    # ── Timestamps ─────────────────────────────────────────────────────────
    startedAt:      str           # ISO 8601
    completedAt:    Optional[str] # ISO 8601, None until done
```

**Stage progression:**

```
queued → cloning → chunking → embedding → analyzing → security_scan
→ validating → awaiting_approval → fixing → done | failed
```

---

## 8. FastAPI Endpoints

### POST /analyze

```http
POST /analyze
{ "repoUrl": "https://github.com/WebGoat/WebGoat" }
→ { "jobId": "550e8400-e29b-41d4-a716-446655440000" }
```

Validation: `OPENAI_API_KEY` is checked immediately. If not set, returns:
```json
{ "status": "failed", "error": "OPENAI_API_KEY is not set. Add it in .env file or environment variables..." }
```

### GET /jobs/{job_id}/status

```json
{
  "jobId":            "550e8400-...",
  "status":           "running" | "awaiting_approval" | "completed" | "failed",
  "stage":            "cloning" | "chunking" | "embedding" | "analyzing"
                    | "security_scan" | "validating" | "awaiting_approval"
                    | "fixing" | "done" | "failed",
  "progress":         0-100,
  "bugs":             null | [ Bug... ],
  "fixedFiles":       null | [ FixedFile... ],
  "awaitingApproval": false | true,
  "error":            null | "error message",
  "fileCount":        0-500
}
```

### POST /jobs/{job_id}/approve

```http
POST /jobs/550e8400-.../approve
{ "selectedBugIds": ["uuid1", "uuid2"] }
→ { "ok": true, "jobId": "550e8400-..." }
```

Resumes the paused LangGraph thread. The fix runs asynchronously — keep polling `/status`.

### GET /jobs/{job_id}/download

Returns `application/zip` binary stream. ZIP preserves original directory structure.

### GET /healthz

```json
{ "status": "ok", "service": "langgraph", "openai_key_set": true }
```

---

## 9. Job Lifecycle

```
  POST /analyze received
        │
        ▼
  Job created: status="pending"
        │
        ▼
  Background thread starts
        │
        ▼
  OPENAI_API_KEY check
        │
   not set ──────────────────────────────────────────► status="failed"
        │                                               (immediate)
   set ↓
        │
  status="running", stage="cloning", progress=5
        │
  repository_agent
        │
   fails ─────────────────────────────────────────────► status="failed"
        │                                               (graph routes to END)
   ok ↓
        │
  progress=10, stage="chunking"
        │
  chunking_agent → progress=20, stage="embedding"
        │
  embedding_agent
        │
   fails ─────────────────────────────────────────────► status="failed"
        │
   ok ↓
        │
  progress=40, stage="analyzing"
        │
  security_agent (parallel)
  bug_analysis_agent (parallel)
        │
  progress=60..70, stage="security_scan"
        │
  validation_agent
        │
  progress=80, stage="awaiting_approval"
  status="awaiting_approval"
        │
  human_approval → interrupt() ──────────────────────► GRAPH PAUSES
        │                                               (status stays "awaiting_approval")
        │
  POST /jobs/:id/approve received
        │
        ▼
  Graph RESUMES
        │
  progress=85, stage="fixing"
        │
  code_fix_agent (4 files in parallel)
        │
  progress=100, stage="done"
  status="completed"
        │
  GET /jobs/:id/download available
```

---

## 10. Error Handling

### Pre-flight check (job start)

```python
if not os.getenv("OPENAI_API_KEY"):
    _update_job(job_id, status="failed", error="OPENAI_API_KEY is not set...")
    return
```

### Node-level error handling

Each node that calls external services wraps its calls in try/except:

```python
def embedding_agent(state):
    try:
        # call OpenAI
        ...
    except Exception as exc:
        return {"stage": "failed", "errors": [f"Embedding failed: {exc}"]}
```

If a node returns `stage="failed"` or `errors=[...]`, the routing function detects it:

```python
def _has_errors(state) -> bool:
    return bool(state.get("errors")) or state.get("stage") == "failed"

def _route_after_repository(state) -> str:
    if _has_errors(state):
        return END          # ← short-circuits the pipeline immediately
    return "chunking_agent"
```

### Pipeline-level cleanup

After the `graph.stream()` loop ends, if the job is still `"running"` (stream ended without setting a terminal state), it is explicitly failed:

```python
job = _get_job(job_id)
if job.get("status") == "running":
    _update_job(job_id, status="failed", error="Analysis ended unexpectedly.")
```

### `GraphInterrupt` handling

When `interrupt()` fires in `human_approval`, LangGraph raises `GraphInterrupt`. This is caught explicitly and treated as a successful pause — NOT a failure:

```python
except Exception as exc:
    if type(exc).__name__ == "GraphInterrupt" or isinstance(exc, GraphInterrupt):
        _update_job(job_id, status="awaiting_approval", ...)
    else:
        _update_job(job_id, status="failed", error=str(exc))
```

---

## 11. File Reference

```
agents/langgraph_service/
 ├── main.py                FastAPI app, job store, background threads, 5 endpoints
 ├── graph.py               LangGraph StateGraph — nodes, edges, error routing
 ├── state.py               RepoState TypedDict, Bug, FileInfo, Chunk, FixedFile
 ├── requirements.txt       Python dependencies (no chromadb)
 │
 ├── nodes/
 │   ├── repository_agent.py   clone + walk + GPT-4o summary
 │   ├── chunking_agent.py     400-line overlapping chunks
 │   ├── embedding_agent.py    OpenAI embeddings → numpy vector store
 │   ├── security_agent.py     OWASP/CWE analysis, ThreadPoolExecutor(6)
 │   ├── bug_analysis_agent.py General bug analysis, ThreadPoolExecutor(6)
 │   ├── validation_agent.py   Dedup, filter, rank
 │   ├── human_approval.py     interrupt() node
 │   └── code_fix_agent.py     RAG-assisted fixes, ThreadPoolExecutor(4)
 │
 └── tools/
     ├── git_tools.py         clone_repo(), walk_files(), cleanup_repo()
     └── vector_store.py      upsert_chunks(), query_similar() — numpy cosine RAG
```

---

## 12. Configuration Reference

### Environment variables

| Variable | Required | Default | Effect |
|---|---|---|---|
| `OPENAI_API_KEY` | **Yes** | — | All GPT-4o and embedding calls |
| `OPENAI_MODEL` | No | `gpt-4o` | Override AI model |

### Tunable constants

| Constant | File | Default | Notes |
|---|---|---|---|
| `CHUNK_LINES` | chunking_agent.py | 400 | Lines per chunk |
| `OVERLAP_LINES` | chunking_agent.py | 30 | Overlap between chunks |
| `MAX_FILE_BYTES` | git_tools.py | 150,000 | Skip files larger than this |
| `MAX_FILES` | git_tools.py | 500 | Max files per repo |
| `BATCH_SIZE` | embedding_agent.py | 100 | Embeddings per API call |
| `MAX_WORKERS` | security_agent.py | 6 | Parallel file analysis threads |
| `MAX_WORKERS` | bug_analysis_agent.py | 6 | Parallel file analysis threads |
| `MAX_WORKERS` | code_fix_agent.py | 4 | Parallel file fix threads |
| `CONTEXT_CHUNKS` | security_agent.py | 3 | RAG chunks retrieved per file |
| `MIN_CONFIDENCE` | validation_agent.py | 0.3 | Drop bugs below this threshold |
| `TOP_K_DEFAULT` | vector_store.py | 4 | Default top-K similarity results |

### Upgrading for production scale

| Component | Current | Production upgrade |
|---|---|---|
| Checkpointer | `MemorySaver` | `PostgresSaver` (shared across instances) |
| Vector store | numpy (in-process) | Pinecone / Weaviate / Qdrant |
| Job store | `dict` (in-process) | Redis or PostgreSQL |
| Clone storage | local `/tmp` | S3-backed ephemeral storage |
| Uvicorn workers | 1 | Multiple (requires shared-state checkpointer) |
