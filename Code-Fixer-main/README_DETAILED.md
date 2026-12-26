# Auto Bug Fix — Full Technical Documentation

## 1. Project Overview and Purpose

Auto Bug Fix is an AI-powered developer tool that automates the detection and fixing of bugs in GitHub repositories. A developer pastes a repository URL, and the system clones the repo, uses GPT-4 to analyze every code file, produces a structured bug report, and (only after explicit user approval) applies selected fixes using another GPT-4 agent. The user can download the fixed files as a ZIP.

The core design principle is **user-first**: the system never modifies code without explicit permission. Every fix goes through a review → select → confirm → apply flow.

---

## 2. Architecture Diagram (ASCII)

```
┌─────────────────────────────────────────────────────────────────┐
│                        USER BROWSER                              │
│                                                                  │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │                 React.js Frontend (JS)                    │  │
│  │                                                           │  │
│  │  [ GitHub URL Input ]  →  [ Analyze Button ]             │  │
│  │         ↓                                                 │  │
│  │  [ Progress Indicator ]  (polling /api/status/:jobId)    │  │
│  │         ↓                                                 │  │
│  │  [ Bug Report Panel ] (checkboxes, severity badges)      │  │
│  │         ↓                                                 │  │
│  │  [ Confirm Modal ] → [ Approve & Fix Selected Bugs ]     │  │
│  │         ↓                                                 │  │
│  │  [ Diff Viewer ] (before/after per file)                 │  │
│  │         ↓                                                 │  │
│  │  [ Download ZIP Button ]                                  │  │
│  └──────────────────────────────────────────────────────────┘  │
└────────────────────────┬────────────────────────────────────────┘
                         │ HTTP REST (JSON)
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│              Node.js + Express.js Backend (JS)                   │
│                                                                  │
│  POST /api/analyze  →  creates job  →  spawns Python agent      │
│  GET  /api/status/:jobId  →  returns job progress + data        │
│  POST /api/fix      →  creates fix job  →  spawns Python agent  │
│  GET  /api/fix/:id/download  →  streams ZIP of fixed files      │
│                                                                  │
│  In-memory job store (Map)                                       │
└────────────────────────┬────────────────────────────────────────┘
                         │ subprocess (stdin/stdout JSON)
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                   Python AI Agents                               │
│                                                                  │
│  agent_repo_explorer.py                                          │
│    └─ git clone --depth=1 <repo_url> → walk files → JSON        │
│                                                                  │
│  agent_analyzer.py                                               │
│    └─ reads files → GPT-4 prompt per file → bug JSON array      │
│                                                                  │
│  agent_fixer.py                                                  │
│    └─ reads files + approved bugs → GPT-4 fixes → diff JSON     │
└─────────────────────────────────────────────────────────────────┘
                         │
                         ▼
               ┌───────────────────┐
               │   GitHub.com      │
               │  (public repos)   │
               └───────────────────┘
```

---

## 3. Tech Stack Deep Dive

### Why Python for AI Agents
Python has the most mature OpenAI SDK and is the de facto standard for LLM-powered workflows. The `openai` library is battle-tested and simple. Python's subprocess model makes it easy to isolate agent execution without threading complexities.

### Why Node.js + Express for Backend
Express.js is lightweight, fast, and ideal for an API gateway that orchestrates Python subprocesses. The non-blocking I/O model of Node.js handles concurrent job polling requests efficiently without spinning up threads.

### Why React for Frontend
React's component model suits the multi-phase UI (input → loading → report → confirm → diff) cleanly. State transitions between phases are explicit and easy to follow with `useState`.

### Why GitPython / Git subprocess for Repo Cloning
Direct `git clone --depth=1` via subprocess is the most reliable way to clone public repos. It respects `.gitignore`, handles submodules, and works with all public repo formats without any authentication overhead.

### Why OpenAI GPT-4 for Analysis and Fixing
GPT-4 provides state-of-the-art code understanding across all major languages. Its instruction-following capability allows precise JSON-structured output from well-engineered prompts, making it suitable for both structured bug detection and targeted code modification.

### Why NOT TypeScript
This project deliberately avoids TypeScript to maximize accessibility for developers who prefer plain JavaScript. The AI agents are Python, so there is no benefit to a TypeScript-only monolith. Plain JS reduces toolchain complexity and removes the compilation step for rapid iteration.

---

## 4. Component-by-Component Breakdown

### Frontend Components

| Component | File | Purpose |
|---|---|---|
| App | `App.jsx` | Router setup, React Query provider |
| HomePage | `pages/HomePage.jsx` | Orchestrates all phases: idle, analyzing, report, fixing, diff |
| BugReportPanel | `components/BugReportPanel.jsx` | Groups bugs by file, renders BugCard list with checkboxes |
| BugCard | (inside BugReportPanel) | Shows severity badge, type, description, suggested fix, checkbox |
| ConfirmModal | `components/ConfirmModal.jsx` | Dialog confirming bug count + file count before fixing |
| DiffViewer | `components/DiffViewer.jsx` | File-by-file diff with added/removed/context line highlighting |
| api.js | `lib/api.js` | REST client: analyzeRepo, getJobStatus, fixBugs, pollJobUntilDone |

### Backend Routes

| Route | Method | Purpose |
|---|---|---|
| `/api/healthz` | GET | Health check |
| `/api/analyze` | POST | Accepts repoUrl, creates async job, returns jobId |
| `/api/status/:jobId` | GET | Returns job status, progress %, bug array |
| `/api/fix` | POST | Accepts sourceJobId + selectedBugIds, creates fix job |
| `/api/fix/:fixJobId/download` | GET | Streams ZIP of fixed files |

### Python Agents

**agent_repo_explorer.py**
- Input (stdin): `{ "repoUrl": "..." }`
- Runs `git clone --depth=1` into a temp directory
- Walks all files, filtering out `node_modules`, `.git`, images, binaries
- Returns array of `{ filePath, content }` objects
- Handles rate limits, invalid URLs, timeout (120s) gracefully
- Cleans up temp directory on exit

**agent_analyzer.py**
- Input (stdin): `{ "files": [{ filePath, content }] }`
- Sends each file to GPT-4 with a structured detection prompt
- Returns flat array of bug objects with id, file, line, severity, type, description, suggestedFix
- Falls back to `[]` on parse errors rather than crashing

**agent_fixer.py**
- Input (stdin): `{ "files": [...], "selectedBugs": [...] }`
- Groups approved bugs by file
- Sends each affected file to GPT-4 with the specific bug list
- Returns `{ fixedFiles: [{ file, originalContent, fixedContent, changesApplied }] }`

---

## 5. Complete Data Flow (Step by Step)

### Analysis Flow

**Step 1**: User types `https://github.com/user/repo` and clicks "Analyze Repository"

**Step 2**: Frontend calls `POST /api/analyze` with `{ repoUrl }`

**Step 3**: Backend creates a job in the in-memory store, returns `{ jobId }`, then asynchronously:
- Spawns `agent_repo_explorer.py` → gets file list
- Spawns `agent_analyzer.py` with files → gets bug array
- Updates job status at each stage

**Step 4**: Frontend polls `GET /api/status/:jobId` every 2 seconds, updates progress bar

**Step 5**: When status = "completed", frontend reads `bugs` array from the response and renders the Bug Report Panel

### Fix Flow

**Step 6**: User reviews bugs, checks selected ones, clicks "Approve & Fix Selected Bugs"

**Step 7**: ConfirmModal shows: "You are about to fix X bugs across Y files. Proceed?"

**Step 8**: User clicks "Confirm & Apply Fixes"

**Step 9**: Frontend calls `POST /api/fix` with `{ sourceJobId, selectedBugIds }`

**Step 10**: Backend creates fix job, spawns `agent_repo_explorer.py` again (re-clones), then spawns `agent_fixer.py` with files + selected bugs

**Step 11**: Frontend polls fix job status, shows "Applying fixes..." progress

**Step 12**: When fix job completes, frontend shows DiffViewer with all changed files

**Step 13**: User can download `GET /api/fix/:fixJobId/download` → receives ZIP

---

## 6. User Permission Flow — Why It Exists and How It Works

The permission flow exists to ensure the user has full control over what changes are made to their code. Auto-fixing without review could introduce regressions, break working code, or apply fixes the user disagrees with.

**Exact sequence:**
1. Analysis runs → bug report shown → **NO code modified yet**
2. User checks which bugs to fix (individually or "Select All")
3. "Approve & Fix Selected Bugs" button activates (disabled until ≥1 selected)
4. ConfirmModal appears with bug count + affected file count
5. **ONLY** after "Confirm & Apply Fixes" → Python fixer agent runs
6. Fixer receives **only the approved bug IDs** — all others are ignored
7. Diff view shows exactly what changed

---

## 7. Bug Detection Strategy

The analyzer prompt instructs GPT-4 to detect:

- **Syntax errors** — parse failures, missing brackets, invalid syntax
- **Null/undefined/None references** — accessing properties on potentially null values
- **Security vulnerabilities** — SQL injection, XSS, command injection, path traversal, hardcoded API keys/passwords
- **Logic errors** — off-by-one, wrong comparison operators, incorrect conditions
- **Performance anti-patterns** — N+1 queries, memory leaks, blocking async operations
- **Unused variables and dead code**
- **Poor error handling** — bare `except`, swallowed errors, missing `try/catch`
- **Deprecated API usage**
- **Missing input validation**
- **Type mismatches**

The prompt is engineered to return structured JSON only, with temperature=0.1 for deterministic outputs.

---

## 8. Bug Fixing Strategy

The fixer agent:
1. Groups approved bugs by file to minimize LLM calls
2. Sends the full file + specific bug list to GPT-4
3. Instructs GPT-4 to **only modify what is needed** for the listed bugs
4. Returns the complete fixed file (not a patch) + a list of `changesApplied` descriptions
5. Falls back to the original content if GPT-4 output cannot be parsed

---

## 9. API Reference

### POST /api/analyze
**Request:** `{ "repoUrl": "https://github.com/user/repo" }`
**Response:** `{ "jobId": "uuid-string" }`
**Errors:** 400 (missing/invalid repoUrl), 500 (server error)

### GET /api/status/:jobId
**Response:**
```json
{
  "jobId": "...",
  "status": "pending" | "running" | "completed" | "failed",
  "stage": "queued" | "cloning" | "analyzing" | "done",
  "progress": 0-100,
  "fileCount": 42,
  "bugs": [...] | null,
  "fixedFiles": [...] | null,
  "error": "message" | null,
  "createdAt": "ISO8601"
}
```
**Errors:** 404 (job not found)

### POST /api/fix
**Request:** `{ "sourceJobId": "...", "selectedBugIds": ["id1", "id2"] }`
**Response:** `{ "fixJobId": "uuid-string" }`
**Errors:** 400 (invalid input), 404 (source job not found)

### GET /api/fix/:fixJobId/download
**Response:** ZIP file stream (`application/zip`)
**Errors:** 404 (job not found or not completed)

### GET /api/healthz
**Response:** `{ "status": "ok" }`

---

## 10. Environment Variables

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | Yes | OpenAI API key for GPT-4 calls in Python agents |
| `SESSION_SECRET` | No | Express session secret (if sessions added later) |
| `NODE_ENV` | No | `development` or `production`; controls pino-pretty transport |
| `PORT` | No | API server port (default 8080) |
| `BASE_PATH` | No | Base path prefix if running behind proxy |

---

## 11. Error Handling Strategy

| Layer | Strategy |
|---|---|
| Frontend | `try/catch` around all API calls; error state renders alert banner |
| API routes | Input validation first; `try/catch` with meaningful error messages |
| Job runner | Uncaught errors → job status = "failed" + error message stored |
| Python agents | `try/except` per file; failed files return `[]`, not crash |
| Git clone | Timeout (120s), non-zero exit code caught and reported |
| GPT-4 responses | JSON parse failures fall back gracefully (empty array / original content) |

---

## 12. Security Considerations

- **Temp directory cleanup** — `agent_repo_explorer.py` always runs `shutil.rmtree` in a `finally` block
- **File size limits** — Files >100KB are skipped to prevent prompt injection via oversized files
- **File count limits** — Maximum 200 files per analysis to prevent runaway GPT-4 costs
- **Extension filtering** — Binary, image, and non-code files are excluded
- **URL validation** — Backend checks that repoUrl contains `github.com` before processing
- **Rate limiting** — Can be added via `express-rate-limit` middleware
- **No secrets stored** — Jobs are in-memory only and not persisted to disk or database

---

## 13. Future Improvements

- **Private repo support** — Accept GitHub personal access tokens for private repos
- **Persistent job storage** — Use PostgreSQL to survive server restarts
- **Streaming analysis** — Stream GPT-4 output via SSE instead of polling
- **Direct GitHub PR creation** — Create a pull request with fixes via GitHub API
- **Support more VCS** — GitLab, Bitbucket, arbitrary git URLs
- **Rate limiting** — Add `express-rate-limit` to prevent abuse
- **Caching** — Cache analysis results by commit SHA to avoid re-analysis
- **Webhook triggers** — Allow CI/CD pipelines to trigger analysis
- **Custom rules** — Let users define project-specific bug patterns
- **Language-specific prompts** — Tailor GPT-4 prompts per language for better accuracy
