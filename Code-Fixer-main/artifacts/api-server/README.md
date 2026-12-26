# Auto Bug Fix — Node.js / Express API Gateway

The API gateway is the bridge between the React browser application and the Python LangGraph AI microservice. It is intentionally thin — its job is to be a **stable, validated interface** for the frontend while shielding it from LangGraph's internal complexity.

**Stack:** Node.js 24 · Express 5 · Pino logging · plain JavaScript (no TypeScript)

---

## Table of Contents

1. [Role of the API Gateway](#1-role-of-the-api-gateway)
2. [Request Routing Diagram](#2-request-routing-diagram)
3. [Route-by-Route Walkthrough](#3-route-by-route-walkthrough)
4. [The Key State Translation](#4-the-key-state-translation)
5. [Error Handling Strategy](#5-error-handling-strategy)
6. [Middleware Stack](#6-middleware-stack)
7. [File Reference](#7-file-reference)
8. [Internal vs External API](#8-internal-vs-external-api)
9. [Development Guide](#9-development-guide)

---

## 1. Role of the API Gateway

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                        API Gateway Responsibilities                           │
│                                                                               │
│  ✓  Expose a clean, stable REST API to the React browser app                │
│  ✓  Validate all incoming requests (URL format, field types, required fields)│
│  ✓  Forward validated requests to the LangGraph service (localhost:8090)    │
│  ✓  Translate LangGraph's internal state to a simpler frontend model        │
│     (specifically: "awaiting_approval" → "completed")                       │
│  ✓  Proxy the binary ZIP download stream without buffering in memory        │
│  ✓  Return well-formed error responses to the browser on any failure        │
│  ✓  Provide a health check endpoint                                         │
│                                                                               │
│  ✗  Does NOT contain any AI logic                                           │
│  ✗  Does NOT call OpenAI                                                    │
│  ✗  Does NOT store job state (that lives in the LangGraph service)          │
│  ✗  Does NOT know about LangGraph's internal graph structure                │
└──────────────────────────────────────────────────────────────────────────────┘
```

**Why have a gateway at all?**

The gateway exists to decouple the frontend from the AI backend. If LangGraph's internal state model changes, only the gateway needs to be updated — not the frontend. It also centralises input validation and lets the frontend use simple relative URLs (`/api/...`) without worrying about service addresses.

---

## 2. Request Routing Diagram

```
  BROWSER REQUEST
       │
       │  All requests arrive at the proxy on port 8080 or dev server
       │  The proxy routes /api/* to this service on port 8080
       ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  Express App  (src/app.js)                                              │
  │                                                                         │
  │  Middleware stack (applied to every request):                          │
  │    1. pino-http        — structured JSON logging                        │
  │    2. cors             — allow all origins in development               │
  │    3. express.json()   — parse JSON request bodies                      │
  │                                                                         │
  │  Routes mounted at /api:                                               │
  │                                                                         │
  │    GET  /api/healthz          ──────────────────► health.js            │
  │    POST /api/analyze          ──────────────────► analyze.js           │
  │    GET  /api/status/:jobId    ──────────────────► status.js            │
  │    POST /api/fix              ──────────────────► fix.js               │
  │    GET  /api/fix/:id/download ──────────────────► fix.js               │
  └────────────────────────────────────────────────────────────────────────┘
       │
       │  Each route calls fetch(LG_BASE + "...") internally
       │  LG_BASE = process.env.LANGGRAPH_SERVICE_URL || "http://localhost:8090"
       ▼
  LangGraph AI Service (port 8090)
```

---

## 3. Route-by-Route Walkthrough

### `POST /api/analyze` — Start an analysis job

```
  Browser                     Gateway                     LangGraph
     │                            │                           │
     │  POST /api/analyze         │                           │
     │  { "repoUrl": "https://github.com/WebGoat/WebGoat" }  │
     │───────────────────────────►│                           │
     │                            │  Validate:                │
     │                            │  - repoUrl present?       │
     │                            │  - contains "github.com"? │
     │                            │                           │
     │                            │  POST /analyze            │
     │                            │  { "repoUrl": "..." }     │
     │                            │──────────────────────────►│
     │                            │  { "jobId": "abc123" }    │
     │                            │◄──────────────────────────│
     │  { "jobId": "abc123" }     │                           │
     │◄───────────────────────────│                           │
     │                            │    [LangGraph starts      │
     │                            │     background thread]    │
```

**Validation rules:**
- `repoUrl` must be a non-empty string
- Must contain `"github.com"`

**Errors returned:**
- `400` — `"repoUrl is required"` or `"repoUrl must contain github.com"`
- `502` — `"LangGraph service unreachable: ..."` (service down)

---

### `GET /api/status/:jobId` — Poll job progress

This is the most important route. It polls LangGraph and applies the state translation.

```
  Browser                     Gateway                     LangGraph
     │                            │                           │
     │  GET /api/status/abc123    │                           │
     │───────────────────────────►│                           │
     │                            │  GET /jobs/abc123/status  │
     │                            │──────────────────────────►│
     │                            │  {                        │
     │                            │    status: "awaiting_approval",
     │                            │    stage:  "awaiting_approval",
     │                            │    progress: 80,          │
     │                            │    bugs: [...],           │
     │                            │    fileCount: 42          │
     │                            │  }                        │
     │                            │◄──────────────────────────│
     │                            │                           │
     │                            │  ┌─────────────────────┐  │
     │                            │  │ TRANSLATION:         │  │
     │                            │  │ "awaiting_approval"  │  │
     │                            │  │      →  "completed"  │  │
     │                            │  └─────────────────────┘  │
     │                            │                           │
     │  {                         │                           │
     │    status:   "completed",  │  ← browser polling stops  │
     │    stage:    "awaiting_approval",                       │
     │    progress: 80,           │                           │
     │    bugs:     [...],        │                           │
     │    fileCount: 42           │                           │
     │  }                         │                           │
     │◄───────────────────────────│                           │
```

**All possible LangGraph statuses and how they are handled:**

```javascript
// src/routes/status.js

LangGraph status      frontendStatus (sent to browser)
──────────────────────────────────────────────────────
"pending"          →  "running"     (queued, not started yet)
"running"          →  "running"     (pipeline executing)
"awaiting_approval"→  "completed"   ← KEY TRANSLATION
"completed"        →  "completed"   (fix phase done)
"failed"           →  "failed"      (error, message in .error field)
```

---

### `POST /api/fix` — Approve bugs and start fixing

```
  Browser                     Gateway                     LangGraph
     │                            │                           │
     │  POST /api/fix             │                           │
     │  {                         │                           │
     │    sourceJobId: "abc123",  │                           │
     │    selectedBugIds: [       │                           │
     │      "bug-uuid-1",         │                           │
     │      "bug-uuid-2"          │                           │
     │    ]                       │                           │
     │  }                         │                           │
     │───────────────────────────►│                           │
     │                            │  POST /jobs/abc123/approve│
     │                            │  { selectedBugIds: [...] }│
     │                            │──────────────────────────►│
     │                            │  { ok: true }             │
     │                            │◄──────────────────────────│
     │                            │    [LangGraph RESUMES the │
     │                            │     same paused thread]   │
     │  { fixJobId: "abc123" }    │                           │
     │◄───────────────────────────│                           │
     │                            │                           │
     │  NOTE: fixJobId === sourceJobId                        │
     │  The fix uses the SAME job thread — no new job created │
```

**Why the same ID?** LangGraph checkpoints the entire agent state when `interrupt()` is called. When we call `/approve`, LangGraph *resumes the exact same graph thread* from where it paused. There is no "new" job for the fix phase — it's a continuation.

---

### `GET /api/fix/:fixJobId/download` — Download fixed files as ZIP

```
  Browser                     Gateway                     LangGraph
     │                            │                           │
     │  GET /api/fix/abc123/      │                           │
     │      download              │                           │
     │───────────────────────────►│                           │
     │                            │  GET /jobs/abc123/download│
     │                            │──────────────────────────►│
     │                            │  ← application/zip stream │
     │                            │◄──────────────────────────│
     │  ← ZIP binary stream       │                           │
     │    Content-Disposition:    │                           │
     │    attachment;             │                           │
     │    filename="fixed_abc123  │                           │
     │    .zip"                   │                           │
     │◄───────────────────────────│                           │
```

The ZIP stream is not buffered — it is read as an `ArrayBuffer` from LangGraph and written directly to the browser response. The ZIP preserves the original file directory structure.

---

## 4. The Key State Translation

The most important logic in the gateway is the translation of `"awaiting_approval"` to `"completed"`. Without this, the browser would poll forever because it only stops when it sees `"completed"` or `"failed"`.

```
WHY THIS TRANSLATION IS NEEDED
───────────────────────────────────────────────────────────────────────

LangGraph's state model has 5 statuses:
  pending → running → awaiting_approval → completed / failed

The browser's polling model knows only 3 statuses:
  running → completed / failed

"awaiting_approval" = "The analysis pipeline is done. The graph is paused
                        at the human_approval node waiting for the user
                        to select which bugs to fix."

From the browser's perspective, this IS a "completed" analysis.
The user should stop seeing the progress bar and start seeing the bug list.

TRANSLATION:
  LangGraph "awaiting_approval"  →  browser sees "completed"
  stage field still shows "awaiting_approval" so the frontend can read it

IMPORTANT:
  The stage field is NOT translated. Only the status field is changed.
  This allows the frontend to still display "Analysis complete — review bugs"
  as the stage label.
```

---

## 5. Error Handling Strategy

Every route implements three layers of error handling:

```javascript
router.post("/analyze", async (req, res) => {

  // Layer 1: Input validation (synchronous, before any network call)
  const { repoUrl } = req.body;
  if (!repoUrl || !repoUrl.includes("github.com")) {
    return res.status(400).json({ error: "repoUrl must be a GitHub URL" });
  }

  try {
    const lgRes = await fetch(`${LG_BASE}/analyze`, {
      method: "POST",
      body: JSON.stringify({ repoUrl }),
      headers: { "Content-Type": "application/json" },
    });

    // Layer 2: LangGraph returned a non-2xx status
    if (!lgRes.ok) {
      const err = await lgRes.json().catch(() => ({ detail: lgRes.statusText }));
      return res.status(lgRes.status).json({ error: err.detail || "AI service error" });
    }

    return res.json(await lgRes.json());

  } catch (err) {
    // Layer 3: Network error — LangGraph service is unreachable
    return res.status(502).json({
      error: `LangGraph service unreachable: ${err.message}. Is the AI service running?`,
    });
  }
});
```

**Error response format** (always the same shape so the frontend can parse reliably):

```json
{
  "error": "Human-readable description of what went wrong"
}
```

---

## 6. Middleware Stack

```
Every request flows through this stack before reaching a route handler:

  Request
    │
    ▼
  pino-http (logger)
    │  Assigns a request ID, logs method + URL on arrival
    │  Logs status + response time on completion
    │  Attaches req.log for route-level logging
    ▼
  cors
    │  Allows all origins (cross-origin requests from the browser)
    │  Methods: GET, POST, PUT, DELETE, OPTIONS
    ▼
  express.json()
    │  Parses Content-Type: application/json request bodies
    │  Limit: 10mb (default)
    ▼
  Route handlers  (health.js / analyze.js / status.js / fix.js)
    │
    ▼
  Response
```

---

## 7. File Reference

```
artifacts/api-server/src/
 ├── index.js          Server entry point
 │                     Reads PORT from env, starts HTTP server
 │                     Handles graceful shutdown on SIGTERM
 │
 ├── app.js            Express application
 │                     Configures middleware, mounts routes at /api
 │
 ├── lib/
 │   └── logger.js     Pino logger singleton
 │                     Exports one logger instance for non-request code
 │                     Uses pino-pretty transport in development
 │
 └── routes/
     ├── health.js     GET /api/healthz → { status: "ok" }
     ├── analyze.js    POST /api/analyze → proxy to LangGraph
     ├── status.js     GET /api/status/:jobId → proxy + translate
     └── fix.js        POST /api/fix → proxy
                       GET  /api/fix/:id/download → proxy ZIP stream
```

### `src/index.js` — startup sequence

```javascript
const port = parseInt(process.env.PORT || "8080", 10);

const server = http.createServer(app);

server.listen(port, "0.0.0.0", () => {
  logger.info({ port }, "Server listening");
});

// Graceful shutdown — allow in-flight requests to complete
process.on("SIGTERM", () => {
  server.close(() => {
    logger.info("Server closed");
    process.exit(0);
  });
});
```

---

## 8. Internal vs External API

The gateway exposes two distinct API shapes:

```
EXTERNAL API (browser-facing, stable contract)
─────────────────────────────────────────────
POST   /api/analyze
GET    /api/status/:jobId
POST   /api/fix
GET    /api/fix/:id/download
GET    /api/healthz


INTERNAL API (LangGraph-facing, may change with LangGraph updates)
──────────────────────────────────────────────────────────────────
POST   /analyze
GET    /jobs/:id/status
POST   /jobs/:id/approve
GET    /jobs/:id/download
GET    /healthz
```

The gateway maps external → internal. If the LangGraph service URL format changes, only the gateway routes need to be updated. The browser app is untouched.

---

## 9. Development Guide

```bash
# Start with hot reload (node --watch)
pnpm --filter @workspace/api-server run dev

# Manual API testing (use port 80 via proxy, not 8080 directly)
curl localhost:80/api/healthz
curl -X POST localhost:80/api/analyze \
  -H "Content-Type: application/json" \
  -d '{"repoUrl":"https://github.com/WebGoat/WebGoat"}'

curl localhost:80/api/status/<JOB_ID>

curl -X POST localhost:80/api/fix \
  -H "Content-Type: application/json" \
  -d '{"sourceJobId":"<JOB_ID>","selectedBugIds":["bug1","bug2"]}'

curl -o fixed.zip localhost:80/api/fix/<JOB_ID>/download
```

### Adding a new route

1. Create `src/routes/my-route.js` — define a router with `const router = Router()`
2. Add `router.get(...)` or `router.post(...)` handler
3. Import and mount in `src/app.js`: `app.use("/api", myRoute)`
4. Add corresponding endpoint in `agents/langgraph_service/main.py`
