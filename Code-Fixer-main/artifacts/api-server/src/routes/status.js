/**
 * GET /api/status/:jobId
 *
 * Proxies to the LangGraph service and normalises the response
 * for the React frontend.
 *
 * Translation layer
 *   LangGraph "awaiting_approval"
 *     → frontend "completed" with bugs populated
 *     (Analysis phase is done; user can now select bugs to fix)
 *
 *   LangGraph "completed" (with fixedFiles)
 *     → frontend "completed" with fixedFiles populated
 *     (Fix phase is done)
 */

import { Router } from "express";

const router = Router();
const LG_BASE = process.env.LANGGRAPH_SERVICE_URL || "http://localhost:8000";

router.get("/status/:jobId", async (req, res) => {
  const { jobId } = req.params;

  try {
    const lgRes = await fetch(`${LG_BASE}/jobs/${jobId}/status`);

    if (lgRes.status === 404) {
      return res.status(404).json({ error: "Job not found" });
    }
    if (!lgRes.ok) {
      const err = await lgRes.json().catch(() => ({ detail: lgRes.statusText }));
      return res.status(lgRes.status).json({ error: err.detail || "LangGraph service error" });
    }

    const data = await lgRes.json();

    // Translate awaiting_approval → completed so the frontend polling stops
    // and the bug report is shown to the user.
    let frontendStatus = data.status;
    if (data.status === "awaiting_approval") {
      frontendStatus = "completed";
    }

    return res.json({
      jobId,
      status: frontendStatus,
      stage: data.stage || "queued",
      progress: data.progress ?? 0,
      fileCount: data.fileCount ?? 0,
      bugs: data.bugs ?? null,
      fixedFiles: data.fixedFiles ?? null,
      awaitingApproval: data.awaitingApproval ?? false,
      error: data.error ?? null,
    });
  } catch (err) {
    return res.status(502).json({
      error: `LangGraph service unreachable: ${err.message}`,
    });
  }
});

export default router;
