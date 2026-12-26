import { Router } from "express";
import healthRouter from "./health.js";
import analyzeRouter from "./analyze.js";
import fixRouter from "./fix.js";
import statusRouter from "./status.js";

const router = Router();

router.use(healthRouter);
router.use(analyzeRouter);
router.use(fixRouter);
router.use(statusRouter);

export default router;
