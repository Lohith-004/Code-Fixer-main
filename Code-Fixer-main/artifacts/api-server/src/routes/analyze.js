/**
 * POST /api/analyze
 *
 * Delegates to the LangGraph microservice (localhost:8000).
 * Returns { jobId } immediately; the graph runs asynchronously.
 */

import { Router } from "express";

const router = Router();
const LG_BASE = process.env.LANGGRAPH_SERVICE_URL || "http://localhost:8000";

router.post("/analyze", async (req, res) => {
  const { repoUrl } = req.body;

  if (!repoUrl || typeof repoUrl !== "string") {
    return res.status(400).json({ error: "repoUrl is required and must be a string" });
  }

  const trimmed = repoUrl.trim();
  if (!trimmed.includes("github.com")) {
    return res.status(400).json({ error: "Only GitHub repository URLs are supported" });
  }

  try {
    const lgRes = await fetch(`${LG_BASE}/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repoUrl: trimmed }),
    });

    if (!lgRes.ok) {
      const err = await lgRes.json().catch(() => ({ detail: lgRes.statusText }));
      return res.status(lgRes.status).json({ error: err.detail || "LangGraph service error" });
    }

    const data = await lgRes.json();
    return res.json({ jobId: data.jobId });
  } catch (err) {
    return res.status(502).json({
      error: `LangGraph service unreachable: ${err.message}. Is the AI service running?`,
    });
  }
});

export default router;
