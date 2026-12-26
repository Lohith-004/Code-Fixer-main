# Auto Bug Fix — Complete System Documentation

AI-powered GitHub bug detector and auto-fixer. Paste any public GitHub URL, review an AI-generated report of every bug and security vulnerability, approve the ones you want fixed, and download corrected source files — all powered by a LangGraph multi-agent pipeline.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Service Map](#2-service-map)
3. [End-to-End Data Flow](#3-end-to-end-data-flow)
4. [Communication Architecture](#4-communication-architecture)
5. [Component READMEs](#5-component-readmes)
6. [Environment Setup](#6-environment-setup)
7. [Running the System](#7-running-the-system)

---

## 1. System Overview

The application is three cooperating services. No service knows the internal details of the others — they communicate only through HTTP.

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                                                                                  │
│   USER'S BROWSER                                                                 │
│                                                                                  │
│   ┌─────────────────────────────────────────────────────────────────────────┐   │
│   │  React + Vite + Tailwind + shadcn/ui                   port 18750       │   │
│   │                                                                          │   │
│   │   URL Input ──► Progress Bar ──► Bug Report ──► Confirm ──► Diff View  │   │
│   └───────────────────────────────┬─────────────────────────────────────────┘   │
│                                   │  HTTP/JSON                                   │
└───────────────────────────────────┼─────────────────────────────────────────────┘
                                    │  (via reverse proxy / dev server)
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│  Node.js / Express API Gateway                                   port 8080       │
│                                                                                  │
│  Thin proxy layer — validates, translates state, forwards all AI work           │
│                                                                                  │
│   POST /api/analyze ──────────────────────────────────────────────────────►     │
│   GET  /api/status/:id  (translates awaiting_approval → completed) ──────►     │
│   POST /api/fix ──────────────────────────────────────────────────────────►     │
│   GET  /api/fix/:id/download ─────────────────────────────────────────────►     │
└───────────────────────────────────┬─────────────────────────────────────────────┘
                                    │  Internal HTTP  (localhost:8090)
                                    ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│  Python FastAPI + LangGraph AI Microservice                      port 8090       │
│                                                                                  │
│  ┌───────────────────────────────────────────────────────────────────────────┐  │
│  │                      LangGraph StateGraph                                  │  │
│  │                                                                            │  │
│  │   START                                                                    │  │
│  │     │                                                                      │  │
│  │     ▼                                                                      │  │
│  │  repository_agent ──── clones repo, reads files, GPT-4o summary           │  │
│  │     │                                                                      │  │
│  │     ▼                                                                      │  │
│  │  chunking_agent ─────── splits files into 400-line overlapping chunks     │  │
│  │     │                                                                      │  │
│  │     ▼                                                                      │  │
│  │  embedding_agent ────── embeds all chunks → numpy vector store (RAG)      │  │
│  │     │                                                                      │  │
│  │     ├────────────────────────────┐  (parallel fan-out)                    │  │
│  │     ▼                            ▼                                         │  │
│  │  security_agent          bug_analysis_agent                               │  │
│  │  (OWASP/CWE)             (logic, perf, quality)                           │  │
│  │     │                            │                                         │  │
│  │     └────────────────────────────┘  (merge)                               │  │
│  │                    │                                                       │  │
│  │                    ▼                                                       │  │
│  │           validation_agent ──── dedup, filter, rank                       │  │
│  │                    │                                                       │  │
│  │                    ▼                                                       │  │
│  │           human_approval ─────── interrupt() ◄── graph PAUSES HERE        │  │
│  │                    │                          ◄── resumes on POST /approve │  │
│  │                    ▼                                                       │  │
│  │           code_fix_agent ─────── RAG-assisted targeted fixes              │  │
│  │                    │                                                       │  │
│  │                   END                                                      │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
│                                                                                  │
│  numpy vector store (in-process RAG)   MemorySaver checkpointer                 │
└─────────────────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼  git clone --depth=1
                           ┌────────────────┐
                           │  GitHub.com    │
                           │  (public repo) │
                           └────────────────┘
```

---

## 2. Service Map

| Service | Language | Port | Start Command |
|---|---|---|---|
| **React Frontend** | JavaScript / JSX | 18750 | `pnpm --filter @workspace/auto-bugfix run dev` |
| **Node.js API Gateway** | JavaScript (Node.js 24) | 8080 | `pnpm --filter @workspace/api-server run dev` |
| **LangGraph AI Service** | Python 3 | 8090 | `python -m uvicorn agents.langgraph_service.main:app --host 0.0.0.0 --port 8090` |

All three services run behind a **reverse proxy** or dev server:
- `/` → React frontend
- `/api/*` → Node.js API gateway

The Node.js gateway calls the LangGraph service on `localhost:8090` (internal, not exposed via proxy).

---

## 3. End-to-End Data Flow

### Phase 1 — Analysis

```
  Browser                     Node.js Gateway              LangGraph Service
     │                              │                             │
     │  POST /api/analyze           │                             │
     │  { "repoUrl": "https://..." }│                             │
     │─────────────────────────────►│                             │
     │                              │  POST /analyze              │
     │                              │  { "repoUrl": "..." }       │
     │                              │────────────────────────────►│
     │                              │  { "jobId": "abc123" }      │
     │                              │◄────────────────────────────│
     │  { "jobId": "abc123" }       │     [graph starts in        │
     │◄─────────────────────────────│      background thread]     │
     │                              │                             │
     │  ┌─── POLLING LOOP (every 2s) ──────────────────────────► │
     │  │                           │                             │
     │  │  GET /api/status/abc123   │                             │
     │  │─────────────────────────►│                             │
     │  │                           │  GET /jobs/abc123/status    │
     │  │                           │────────────────────────────►│
     │  │                           │  { status: "running",       │
     │  │                           │    stage:  "cloning",       │
     │  │                           │    progress: 5 }            │
     │  │                           │◄────────────────────────────│
     │  │  { status:"running",      │                             │
     │  │    stage: "cloning",      │                             │
     │  │    progress: 5 }          │                             │
     │  │◄─────────────────────────│                             │
     │  │                           │                             │
     │  │  ...polling continues for each stage...                 │
     │  │   cloning(5%) → chunking(10%) → embedding(20%)         │
     │  │   → analyzing(40%) → security_scan(60%)                │
     │  │   → validating(70%) → awaiting_approval(80%)           │
     │  │                           │                             │
     │  │                    ┌──────┴──────────────────────────┐  │
     │  │                    │  KEY TRANSLATION:               │  │
     │  │                    │  LangGraph "awaiting_approval"  │  │
     │  │                    │  → Gateway sends "completed"    │  │
     │  │                    │  so the browser polling stops   │  │
     │  │                    └──────┬──────────────────────────┘  │
     │  │                           │                             │
     │  │  { status: "completed",   │    [graph PAUSED here,      │
     │  │    bugs: [...],           │     awaiting human input]   │
     │  │    progress: 80 }         │                             │
     │  │◄─────────────────────────│                             │
     │  └─── POLLING STOPS                                        │
     │                              │                             │
     │  [User reviews bug list,     │                             │
     │   checks boxes to select]    │                             │
```

### Phase 2 — Approval & Fix

```
  Browser                     Node.js Gateway              LangGraph Service
     │                              │                             │
     │  POST /api/fix               │                             │
     │  { sourceJobId: "abc123",    │                             │
     │    selectedBugIds: [...] }   │                             │
     │─────────────────────────────►│                             │
     │                              │  POST /jobs/abc123/approve  │
     │                              │  { selectedBugIds: [...] }  │
     │                              │────────────────────────────►│
     │                              │  { ok: true }               │
     │                              │◄────────────────────────────│
     │  { fixJobId: "abc123" }      │    [graph RESUMES on same   │
     │◄─────────────────────────────│     thread via Command()]   │
     │                              │                             │
     │  ┌─── POLLING LOOP (every 2s, same jobId) ──────────────► │
     │  │  GET /api/status/abc123   │                             │
     │  │  → { stage: "fixing", progress: 85..90..100 }          │
     │  └─── POLLING STOPS when "completed"                       │
     │                              │                             │
     │  { fixedFiles: [             │                             │
     │      { file, originalContent,│                             │
     │        fixedContent,         │                             │
     │        changesApplied }      │                             │
     │    ] }                       │                             │
     │◄─────────────────────────────│                             │
     │                              │                             │
     │  GET /api/fix/abc123/download│                             │
     │─────────────────────────────►│  GET /jobs/abc123/download  │
     │                              │────────────────────────────►│
     │  [ZIP file download]         │  [ZIP bytes streamed]       │
     │◄─────────────────────────────│◄────────────────────────────│
```

---

## 4. Communication Architecture

### How services discover each other

```
  ┌──────────────────────────────────────────────────────────────────┐
  │  Service Discovery                                                │
  │                                                                   │
  │  Browser → Proxy → Node.js Gateway (port 8080)                    │
  │            ↑ URL-based routing by proxy                          │
  │            /api/* → api-server:8080                              │
  │            /*     → auto-bugfix:18750                            │
  │                                                                   │
  │  Node.js → LangGraph (localhost:8090)                            │
  │            ↑ Environment variable: LANGGRAPH_SERVICE_URL         │
  │            Default: http://localhost:8090                         │
  │                                                                   │
  │  LangGraph → GitHub                                              │
  │            ↑ git clone --depth=1 <repoUrl>                       │
  │                                                                   │
  │  LangGraph → OpenAI API                                          │
  │            ↑ Environment variable: OPENAI_API_KEY                │
  │            Models: gpt-4o, text-embedding-3-small                │
  └──────────────────────────────────────────────────────────────────┘
```

### HTTP contracts between services

```
  Browser ←──────────────────────────────────── API Gateway (public API)
  
  POST /api/analyze       { repoUrl }           → { jobId }
  GET  /api/status/:id    (poll)                → { status, stage, progress, bugs, fixedFiles, error }
  POST /api/fix           { sourceJobId, bugIds }→ { fixJobId }
  GET  /api/fix/:id/download                    → ZIP binary stream
  GET  /api/healthz                             → { status: "ok" }


  API Gateway ───────────────────────────────── LangGraph Service (internal API)

  POST /analyze           { repoUrl }           → { jobId }
  GET  /jobs/:id/status   (poll)                → { status, stage, progress, bugs, fixedFiles, error }
  POST /jobs/:id/approve  { selectedBugIds }    → { ok: true }
  GET  /jobs/:id/download                       → ZIP binary stream
  GET  /healthz                                 → { status: "ok", openai_key_set: bool }
```

### State model at each layer

```
  LangGraph internal ──► API Gateway ──────────────────► Browser
  ─────────────────────────────────────────────────────────────
  "pending"             "running"              progress bar
  "running"             "running"              progress bar + stage label
  "awaiting_approval"   "completed"  ◄ KEY     bug list + approve button
  "completed"           "completed"            diff view + download button
  "failed"              "failed"               error alert with instructions
```

---

## 5. Component READMEs

| Component | Detailed README |
|---|---|
| React Frontend | [`artifacts/auto-bugfix/README.md`](artifacts/auto-bugfix/README.md) |
| Node.js API Gateway | [`artifacts/api-server/README.md`](artifacts/api-server/README.md) |
| LangGraph AI Service | [`agents/langgraph_service/README.md`](agents/langgraph_service/README.md) |

---

## 6. Environment Setup

### Required

| Variable | Where set | Description |
|---|---|---|
| `OPENAI_API_KEY` | `.env` / Environment Variables | GPT-4o + text-embedding-3-small access |

### Optional

| Variable | Default | Description |
|---|---|---|
| `OPENAI_MODEL` | `gpt-4o` | Override AI model for analysis/fixing |
| `LANGGRAPH_SERVICE_URL` | `http://localhost:8090` | URL of the LangGraph service |
| `SESSION_SECRET` | — | Express session secret |
| `PORT` | `8080` | API gateway port |

**Setting `OPENAI_API_KEY`:**
1. Create a `.env` file in the project root
2. Add: `OPENAI_API_KEY=your_key_here`
3. Restart the service

---

## 7. Running the System

```bash
# Install Node dependencies
pnpm install

# Install Python dependencies
pip install -r agents/langgraph_service/requirements.txt

# Start all three services (in three terminals):
pnpm --filter @workspace/api-server run dev          # terminal 1 — port 8080
pnpm --filter @workspace/auto-bugfix run dev         # terminal 2 — port 18750
python -m uvicorn agents.langgraph_service.main:app \
  --host 0.0.0.0 --port 8090                         # terminal 3 — port 8090
```

### Verify all services are healthy

```bash
curl localhost:8080/api/healthz          # Node.js gateway
curl localhost:8090/healthz             # LangGraph service (shows openai_key_set)
```

### Project layout

```
.
├── artifacts/
│   ├── api-server/          Node.js Express API gateway → artifacts/api-server/README.md
│   └── auto-bugfix/         React + Vite frontend       → artifacts/auto-bugfix/README.md
├── agents/
│   └── langgraph_service/   Python LangGraph AI service → agents/langgraph_service/README.md
├── README.md                This file
└── README_DETAILED.md       Detailed documentation
```
