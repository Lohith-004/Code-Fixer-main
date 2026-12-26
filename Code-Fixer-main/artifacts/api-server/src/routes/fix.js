/**
 * POST /api/fix           — approve selected bugs and trigger fixing
 * GET  /api/fix/:id/download — stream the ZIP of fixed files
 *
 * In the LangGraph architecture the analysis job and the fix job share
 * the same LangGraph thread (same job_id). Fixing is achieved by
 * resuming the paused graph with the approved bug IDs.
 *
 * The frontend receives fixJobId === sourceJobId (same ID) and polls
 * GET /api/status/:fixJobId, which will transition from running → completed
 * once the code_fix_agent finishes.
 */

import { Router } from "express";

const router = Router();
const LG_BASE = process.env.LANGGRAPH_SERVICE_URL || "http://localhost:8000";

router.post("/fix", async (req, res) => {
  const { sourceJobId, selectedBugIds } = req.body;

  if (!sourceJobId || !Array.isArray(selectedBugIds) || selectedBugIds.length === 0) {
    return res.status(400).json({
      error: "sourceJobId and selectedBugIds (non-empty array) are required",
    });
  }

  try {
    // Resume the paused LangGraph graph with the user-approved bug IDs
    const lgRes = await fetch(`${LG_BASE}/jobs/${sourceJobId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ selectedBugIds }),
    });

    if (!lgRes.ok) {
      const err = await lgRes.json().catch(() => ({ detail: lgRes.statusText }));
      return res.status(lgRes.status).json({ error: err.detail || "LangGraph service error" });
    }

    // fixJobId is the same as sourceJobId — same LangGraph thread, resumed
    return res.json({ fixJobId: sourceJobId });
  } catch (err) {
    return res.status(502).json({
      error: `LangGraph service unreachable: ${err.message}`,
    });
  }
});

router.get("/fix/:fixJobId/download", async (req, res) => {
  const { fixJobId } = req.params;

  try {
    const lgRes = await fetch(`${LG_BASE}/jobs/${fixJobId}/download`);

    if (!lgRes.ok) {
      const err = await lgRes.json().catch(() => ({ detail: lgRes.statusText }));
      return res.status(lgRes.status).json({ error: err.detail || "Fixed files not ready" });
    }

    res.setHeader("Content-Type", "application/zip");
    res.setHeader(
      "Content-Disposition",
      `attachment; filename="fixed_${fixJobId.slice(0, 8)}.zip"`
    );

    // Stream the ZIP body directly from FastAPI to the browser
    const buf = await lgRes.arrayBuffer();
    return res.end(Buffer.from(buf));
  } catch (err) {
    return res.status(502).json({
      error: `LangGraph service unreachable: ${err.message}`,
    });
  }
});

export default router;
