# Auto Bug Fix — Frontend

React single-page application that drives the entire user experience. It owns a linear state machine of five phases, makes REST calls to the API gateway, and renders different UI panels as each phase completes.

**Stack:** React 19 · Vite 7 · Tailwind CSS 4 · shadcn/ui · plain JavaScript (no TypeScript)

---

## Table of Contents

1. [Role of the Frontend](#1-role-of-the-frontend)
2. [UI Phase State Machine](#2-ui-phase-state-machine)
3. [Component Architecture](#3-component-architecture)
4. [API Communication Flow](#4-api-communication-flow)
5. [Polling Strategy](#5-polling-strategy)
6. [File Reference](#6-file-reference)
7. [Full Request Lifecycle in Code](#7-full-request-lifecycle-in-code)
8. [Styling System](#8-styling-system)
9. [Development Guide](#9-development-guide)

---

## 1. Role of the Frontend

The frontend has exactly **one responsibility**: present the user experience. It contains zero business logic, zero AI code, and zero knowledge of how bugs are found or fixed. Everything it knows comes from API responses.

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     Frontend Responsibilities                            │
│                                                                          │
│  ✓  Accept a GitHub URL from the user                                   │
│  ✓  Call POST /api/analyze and receive a jobId                          │
│  ✓  Poll GET /api/status/:jobId until status = "completed" or "failed"  │
│  ✓  Render a progress bar + stage label during polling                  │
│  ✓  Render the bug list with severity badges and checkboxes             │
│  ✓  Show a confirmation modal before sending fixes                      │
│  ✓  Call POST /api/fix with selected bug IDs                            │
│  ✓  Poll again until the fix job completes                              │
│  ✓  Render a file-by-file diff view of changed code                     │
│  ✓  Provide a ZIP download link for fixed files                         │
│                                                                          │
│  ✗  Does NOT call OpenAI                                                │
│  ✗  Does NOT clone or read GitHub repos                                 │
│  ✗  Does NOT contain any fix logic                                      │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. UI Phase State Machine

The entire application is driven by a single `phase` string in `HomePage.jsx`. There are no URL routes — the page content changes based on the phase.

```
                         ┌──────────────────────────────────────────────────────┐
                         │              PHASE STATE MACHINE                      │
                         │                                                        │
                         │                                                        │
                         │  ┌──────────┐                                         │
                         │  │          │  handleAnalyze()                         │
                         │  │   idle   │──────────────────────────────┐          │
                         │  │          │                               │          │
                         │  └──────────┘                               ▼          │
                         │        ▲                           ┌─────────────────┐ │
                         │        │ catch(err)                │                 │ │
                         │        │ setPhase("idle")          │   analyzing     │ │
                         │        │ setError(msg)             │                 │ │
                         │        │                           │  [polling every │ │
                         │        │                           │   2 seconds]    │ │
                         │        │                           └────────┬────────┘ │
                         │        │                                    │          │
                         │        │                   pollJobUntilDone resolves   │
                         │        │                                    │          │
                         │        │                                    ▼          │
                         │        │                           ┌─────────────────┐ │
                         │        │                           │                 │ │
                         │        │                           │    report       │ │
                         │        │                           │                 │ │
                         │        │                           │  [bug list +    │ │
                         │        │                           │   checkboxes]   │ │
                         │        │                           └────────┬────────┘ │
                         │        │                                    │          │
                         │        │                        handleConfirmFix()     │
                         │        │                                    │          │
                         │        │                                    ▼          │
                         │        │                           ┌─────────────────┐ │
                         │        │                           │                 │ │
                         │        │                           │    fixing       │ │
                         │        │◄──────────────────────────│                 │ │
                         │        │        catch(err)         │  [polling fix   │ │
                         │        │        setPhase("report") │   progress]     │ │
                         │        │                           └────────┬────────┘ │
                         │        │                                    │          │
                         │        │                   pollJobUntilDone resolves   │
                         │        │                                    │          │
                         │        │                                    ▼          │
                         │        │                           ┌─────────────────┐ │
                         │        │                           │                 │ │
                         │        │                           │      diff       │ │
                         │        │                           │                 │ │
                         │        │                           │  [diff view +   │ │
                         │        │          setPhase("idle") │   download ZIP] │ │
                         │        └───────────────────────────│                 │ │
                         │                                    └─────────────────┘ │
                         │                                                        │
                         └──────────────────────────────────────────────────────┘

  Phase transitions:
    idle       → analyzing    when POST /api/analyze returns jobId
    analyzing  → report       when poll returns status="completed" with bugs array
    analyzing  → idle         when poll returns status="failed" (error shown)
    report     → fixing       when user approves selected bugs (POST /api/fix)
    fixing     → diff         when poll returns status="completed" with fixedFiles
    fixing     → report       when poll returns status="failed" during fix
    diff       → idle         when user clicks "Analyze Another Repo"
    diff       → report       when user clicks "Back to Bug Report"
```

### What renders in each phase

| Phase | UI Elements Shown |
|---|---|
| `idle` | URL input + Analyze button + (optional error alert) |
| `analyzing` | URL input (disabled) + progress bar with stage label + file count |
| `report` | Bug list (grouped by file, severity badges, checkboxes) + Approve button |
| `fixing` | Progress bar showing fix progress |
| `diff` | File-by-file diff view + Download ZIP button + Back/New Repo buttons |

---

## 3. Component Architecture

```
src/
 ├── main.jsx                       React entry — mounts <App />
 ├── App.jsx                        Wraps with QueryClientProvider
 └── pages/
     └── HomePage.jsx               ◄── ALL phase state lives here
           │
           ├── [idle/analyzing]
           │     Input (shadcn)     URL text input, Enter key triggers analyze
           │     Button (shadcn)    "Analyze Repository" / "Analyzing..."
           │     Progress (shadcn)  Animated progress bar 0–100%
           │     Stage label        Text showing current pipeline stage
           │     File count         "X files found" when available
           │
           ├── [report]
           │     ── BugReportPanel.jsx
           │           │  receives: bugs[], selectedBugIds Set, onToggle fn
           │           │
           │           └── [for each file group]
           │                 File header: path + issue count + selected count
           │                 └── [for each bug]
           │                       BugCard
           │                         Checkbox (shadcn)
           │                         Severity badge (color-coded)
           │                         Bug type label
           │                         Description paragraph
           │                         "Suggested fix" collapsible text
           │                         Related files list
           │
           ├── [confirm modal — overlaid on report]
           │     ── ConfirmModal.jsx
           │           Dialog (shadcn)
           │           Shows: "Fix X bugs across Y files"
           │           Buttons: Cancel | Confirm & Apply Fixes
           │
           └── [diff]
                 ── DiffViewer.jsx
                       │  receives: fixedFiles[]
                       │
                       └── [for each fixed file]
                             File path header
                             Tab buttons: Diff | Fixed | Original
                             └── [Diff tab]
                                   context lines (grey background)
                                   removed lines (red, strikethrough)
                                   added lines (green background)
                                   separator markers between hunks
```

### State managed in HomePage.jsx

```javascript
phase           // "idle" | "analyzing" | "report" | "fixing" | "diff"
repoUrl         // string — controlled input value
jobStatus       // object from last poll (stage, progress, fileCount, bugs, fixedFiles)
bugs            // Bug[] — populated when analysis completes
selectedBugIds  // Set<string> — which bugs are checked
showConfirm     // boolean — whether the modal is open
analysisJobId   // string — ID returned by POST /api/analyze
fixJobId        // string — returned by POST /api/fix (same as analysisJobId)
fixedFiles      // FixedFile[] — populated when fix completes
error           // string | null — last error message
```

---

## 4. API Communication Flow

The frontend talks exclusively to the Node.js API gateway at `/api/*`. It never calls the LangGraph service or GitHub directly.

```
 Frontend (browser)                    Node.js Gateway (/api/*)
 ─────────────────────────────────────────────────────────────
 
 1. POST /api/analyze
    Body:  { repoUrl: "https://github.com/..." }
    → Returns immediately with a job ID
    ← { jobId: "550e8400-..." }

 2. GET /api/status/:jobId   (polled every 2 seconds)
    ← { status: "running", stage: "cloning", progress: 5 }
    ← { status: "running", stage: "embedding", progress: 20 }
    ← { status: "running", stage: "analyzing", progress: 40 }
    ← { status: "completed", stage: "awaiting_approval", bugs: [...], progress: 80 }
       ↑ polling STOPS here

 3. POST /api/fix
    Body:  { sourceJobId: "550e8400-...", selectedBugIds: ["id1","id2"] }
    ← { fixJobId: "550e8400-..." }   ← SAME ID as step 1

 4. GET /api/status/:fixJobId   (polled every 2 seconds)
    ← { status: "running", stage: "fixing", progress: 85 }
    ← { status: "completed", stage: "done", fixedFiles: [...], progress: 100 }
       ↑ polling STOPS here

 5. GET /api/fix/:fixJobId/download
    ← application/zip binary stream
```

### Bug object shape

```javascript
{
  id:          "uuid-v4",
  file:        "src/main/java/org/owasp/webgoat/SqlInjection.java",
  line:        42,
  severity:    "Critical",          // "Critical" | "High" | "Medium" | "Low"
  type:        "SQL Injection",
  description: "User-supplied input is concatenated directly into the SQL query...",
  suggestedFix:"Use PreparedStatement: ps = conn.prepareStatement('SELECT...')",
  category:    "security",          // "security" | "bug" | "performance" | "style"
  confidence:  0.95,                // 0.0–1.0
  relatedFiles: ["src/db/DBUtil.java"]
}
```

### FixedFile object shape

```javascript
{
  file:            "src/main/java/org/owasp/webgoat/SqlInjection.java",
  originalContent: "// original file content as string",
  fixedContent:    "// fixed file content as string",
  changesApplied:  [
    "Line 42: Replaced string concatenation with PreparedStatement",
    "Line 58: Added input validation for userId parameter"
  ]
}
```

---

## 5. Polling Strategy

The frontend uses **interval polling** rather than WebSockets or Server-Sent Events. This keeps the implementation stateless and the connection management trivial.

```javascript
// src/lib/api.js

export async function pollJobUntilDone(jobId, onProgress, intervalMs = 2000) {
  return new Promise((resolve, reject) => {
    const interval = setInterval(async () => {
      try {
        const status = await getJobStatus(jobId);

        onProgress(status);                    // ← updates the UI (progress bar)

        if (status.status === "completed") {
          clearInterval(interval);
          resolve(status);                     // ← resolves the await in handleAnalyze
        } else if (status.status === "failed") {
          clearInterval(interval);
          reject(new Error(status.error || "Job failed"));  // ← caught in try/catch
        }
        // "running" → keep polling
      } catch (err) {
        clearInterval(interval);
        reject(err);
      }
    }, intervalMs);
  });
}
```

**Why polling, not WebSockets?**
- No additional server-side infrastructure needed
- Works across standard reverse proxies without special configuration
- 2-second granularity is sufficient for jobs that take 30–120 seconds
- Stateless — the browser can refresh and resume by resubmitting

**The gateway translation that makes this work:**
LangGraph's internal state `"awaiting_approval"` means "analysis done, waiting for human". The gateway translates this to `"completed"` before it reaches the browser. Without this translation, the browser would never stop polling (it only stops on `"completed"` or `"failed"`).

---

## 6. File Reference

```
artifacts/auto-bugfix/src/
 ├── main.jsx                 React entry point — mounts App
 ├── App.jsx                  QueryClientProvider wrapper
 ├── index.css                CSS custom properties (dark theme variables)
 │
 ├── lib/
 │   ├── api.js               All HTTP calls + pollJobUntilDone
 │   └── utils.js             cn() — Tailwind class merge utility (clsx + tailwind-merge)
 │
 ├── pages/
 │   └── HomePage.jsx         Main page — all phase state, all event handlers
 │
 └── components/
     ├── BugReportPanel.jsx   Bug list grouped by file, with checkboxes
     ├── DiffViewer.jsx       Before/after diff view with tab switcher
     ├── ConfirmModal.jsx     Approval confirmation dialog
     └── ui/                  shadcn/ui generated components
         ├── alert.jsx
         ├── badge.jsx
         ├── button.jsx
         ├── dialog.jsx
         ├── input.jsx
         ├── progress.jsx
         └── separator.jsx
```

### `src/lib/api.js` — function reference

```
analyzeRepo(repoUrl)
  POST /api/analyze { repoUrl }
  Returns { jobId }

getJobStatus(jobId)
  GET /api/status/:jobId
  Returns full status object

fixBugs(sourceJobId, selectedBugIds[])
  POST /api/fix { sourceJobId, selectedBugIds }
  Returns { fixJobId }

getDownloadUrl(fixJobId)
  Returns "/api/fix/:fixJobId/download" as a plain string
  Used as <a href> — no fetch needed

pollJobUntilDone(jobId, onProgress, intervalMs=2000)
  Polls getJobStatus() every intervalMs ms
  Calls onProgress(status) on each tick
  Resolves with final status when "completed"
  Rejects with Error when "failed" or network error
```

### `src/components/DiffViewer.jsx` — diff algorithm

The diff is computed **client-side** on the strings returned by the API:

```
1. Split originalContent and fixedContent into line arrays
2. For each line position, compare original vs fixed:
   - same text  → "context" (shown in grey, filtered to ±3 lines near changes)
   - different  → "removed" (red, strikethrough) + "added" (green)
   - only in fixed   → "added"
   - only in original → "removed"
3. Insert "separator" markers between non-adjacent changed hunks
4. Render with 3 lines of context around each hunk
```

### `src/components/BugReportPanel.jsx` — severity colors

```
Severity   Left border             Badge color
─────────────────────────────────────────────
Critical   border-l-red-500        bg-red-500/20    text-red-400
High       border-l-orange-500     bg-orange-500/20 text-orange-400
Medium     border-l-yellow-500     bg-yellow-500/20 text-yellow-400
Low        border-l-blue-500       bg-blue-500/20   text-blue-400
```

---

## 7. Full Request Lifecycle in Code

```javascript
// HomePage.jsx — handleAnalyze()

async function handleAnalyze() {
  setPhase("analyzing");         // 1. Switch UI to loading state
  setError(null);

  const { jobId } = await analyzeRepo(repoUrl);   // 2. POST /api/analyze
  setAnalysisJobId(jobId);

  const finalStatus = await pollJobUntilDone(      // 3. Poll every 2s
    jobId,
    (status) => setJobStatus(status)               //    → updates progress bar
  );
  // finalStatus.status === "completed", finalStatus.bugs is populated

  setBugs(finalStatus.bugs || []);
  setPhase("report");            // 4. Switch UI to bug report
}

// HomePage.jsx — handleConfirmFix()

async function handleConfirmFix() {
  setPhase("fixing");

  const { fixJobId } = await fixBugs(             // 5. POST /api/fix
    analysisJobId,
    Array.from(selectedBugIds)
  );

  const finalStatus = await pollJobUntilDone(      // 6. Poll again
    fixJobId,
    (status) => setJobStatus(status)               //    → updates progress bar
  );
  // finalStatus.fixedFiles is populated

  setFixedFiles(finalStatus.fixedFiles || []);
  setPhase("diff");              // 7. Switch UI to diff view
}
```

---

## 8. Styling System

Dark developer theme using CSS custom properties following the shadcn/ui HSL convention.

```css
/* src/index.css */
.dark {
  --background:    224 71% 4%;    /* near-black blue background */
  --foreground:    213 31% 91%;   /* light grey text */
  --card:          224 71% 7%;    /* slightly lighter card surface */
  --primary:       210 100% 56%;  /* blue accent (buttons, links) */
  --destructive:   0 63% 31%;     /* dark red (errors) */
  --border:        216 34% 17%;   /* subtle dark border */
  --muted:         223 47% 11%;   /* muted backgrounds */
}
```

All component colors adapt automatically via these variables. Switching to a light theme only requires changing the variable values — no component code changes needed.

---

## 9. Development Guide

```bash
# Start the dev server
pnpm --filter @workspace/auto-bugfix run dev
# Runs: vite --config vite.config.js --host 0.0.0.0
# Port: 18750 (set via PORT env var)

# Build for production (checks for errors, does not run the server)
pnpm --filter @workspace/auto-bugfix run build
```

Vite's HMR (hot module replacement) applies most changes instantly without a page reload.

### Adding a new UI phase

1. Add the phase name to the `phase` useState comment
2. Add a conditional render block in `HomePage.jsx`:
   ```jsx
   {phase === "my-new-phase" && <MyNewComponent />}
   ```
3. Add the transition logic (when to `setPhase("my-new-phase")`)
4. If it has a server stage name, add it to `STAGE_LABELS`

### Adding a new API call

1. Add a function to `src/lib/api.js`
2. Call it from `HomePage.jsx`
3. No routing, proxy config, or build changes needed
