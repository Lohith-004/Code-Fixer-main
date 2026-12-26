import { useState, useCallback } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import { Separator } from "@/components/ui/separator";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import BugReportPanel from "@/components/BugReportPanel";
import ConfirmModal from "@/components/ConfirmModal";
import DiffViewer from "@/components/DiffViewer";
import { analyzeRepo, pollJobUntilDone, fixBugs, getDownloadUrl } from "@/lib/api";

const STAGE_LABELS = {
  queued:             "Queued — waiting to start...",
  cloning:            "Cloning repository...",
  chunking:           "Splitting files into chunks...",
  embedding:          "Generating embeddings (RAG)...",
  analyzing:          "AI is analyzing code files...",
  security_scan:      "Running security scan (OWASP/CWE)...",
  validating:         "Validating and ranking findings...",
  awaiting_approval:  "Analysis complete — review bugs below",
  fixing:             "Applying AI-generated fixes...",
  done:               "All fixes applied",
  failed:             "Analysis failed",
  applying_fixes:     "Applying fixes...",
};

function getStageLabel(stage) {
  return STAGE_LABELS[stage] || "Processing...";
}

export default function HomePage() {
  const [repoUrl, setRepoUrl] = useState("");
  const [phase, setPhase] = useState("idle");
  const [jobStatus, setJobStatus] = useState(null);
  const [bugs, setBugs] = useState([]);
  const [selectedBugIds, setSelectedBugIds] = useState(new Set());
  const [showConfirm, setShowConfirm] = useState(false);
  const [fixJobId, setFixJobId] = useState(null);
  const [fixedFiles, setFixedFiles] = useState([]);
  const [error, setError] = useState(null);
  const [analysisJobId, setAnalysisJobId] = useState(null);

  const handleAnalyze = useCallback(async () => {
    const url = repoUrl.trim();
    if (!url) return;

    setPhase("analyzing");
    setError(null);
    setBugs([]);
    setSelectedBugIds(new Set());
    setFixedFiles([]);
    setFixJobId(null);
    setJobStatus(null);

    try {
      const { jobId } = await analyzeRepo(url);
      setAnalysisJobId(jobId);

      const finalStatus = await pollJobUntilDone(jobId, (status) => {
        setJobStatus(status);
      });

      setBugs(finalStatus.bugs || []);
      setPhase("report");
    } catch (err) {
      setError(err.message);
      setPhase("idle");
    }
  }, [repoUrl]);

  const toggleBug = useCallback((id) => {
    setSelectedBugIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  }, []);

  const selectAll = useCallback(() => {
    setSelectedBugIds(new Set(bugs.map((b) => b.id)));
  }, [bugs]);

  const deselectAll = useCallback(() => {
    setSelectedBugIds(new Set());
  }, []);

  const handleApproveClick = useCallback(() => {
    if (selectedBugIds.size === 0) return;
    setShowConfirm(true);
  }, [selectedBugIds]);

  const handleConfirmFix = useCallback(async () => {
    setShowConfirm(false);
    setPhase("fixing");
    setError(null);

    try {
      const { fixJobId: newFixJobId } = await fixBugs(analysisJobId, Array.from(selectedBugIds));
      setFixJobId(newFixJobId);

      const finalStatus = await pollJobUntilDone(newFixJobId, (status) => {
        setJobStatus(status);
      });

      setFixedFiles(finalStatus.fixedFiles || []);
      setPhase("diff");
    } catch (err) {
      setError(err.message);
      setPhase("report");
    }
  }, [analysisJobId, selectedBugIds]);

  const affectedFileCount = new Set(
    bugs.filter((b) => selectedBugIds.has(b.id)).map((b) => b.file)
  ).size;

  const progress = jobStatus?.progress ?? 0;
  const stage = jobStatus?.stage ?? "";
  const fileCount = jobStatus?.fileCount ?? 0;

  const isApiKeyError =
    error &&
    (error.toLowerCase().includes("openai_api_key") ||
      error.toLowerCase().includes("api key") ||
      error.toLowerCase().includes("authentication"));

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border bg-card/50 backdrop-blur-sm sticky top-0 z-40">
        <div className="max-w-5xl mx-auto px-4 py-4 flex items-center gap-3">
          <div className="w-8 h-8 rounded-md bg-primary flex items-center justify-center">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
              <path d="M8 1L10.5 6H14L11 9.5L12.5 14L8 11.5L3.5 14L5 9.5L2 6H5.5L8 1Z" fill="currentColor" className="text-primary-foreground"/>
            </svg>
          </div>
          <div>
            <h1 className="text-lg font-semibold leading-none">Auto Bug Fix</h1>
            <p className="text-xs text-muted-foreground mt-0.5">AI-Powered GitHub Bug Detector &amp; Fixer</p>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <Badge variant="outline" className="text-xs font-mono text-muted-foreground">GPT-4o</Badge>
            <Badge variant="outline" className="text-xs font-mono text-muted-foreground">LangGraph</Badge>
          </div>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 py-8">
        <div className="mb-8">
          <h2 className="text-2xl font-bold mb-1">Analyze a GitHub Repository</h2>
          <p className="text-muted-foreground text-sm">
            Paste a public GitHub repository URL to detect bugs, security vulnerabilities, and code issues using AI.
          </p>
        </div>

        <div className="flex gap-3 mb-4">
          <Input
            value={repoUrl}
            onChange={(e) => setRepoUrl(e.target.value)}
            placeholder="https://github.com/username/repository"
            className="font-mono text-sm flex-1"
            disabled={phase === "analyzing" || phase === "fixing"}
            onKeyDown={(e) => e.key === "Enter" && phase === "idle" && handleAnalyze()}
          />
          <Button
            onClick={handleAnalyze}
            disabled={!repoUrl.trim() || phase === "analyzing" || phase === "fixing"}
            className="shrink-0"
          >
            {phase === "analyzing" ? "Analyzing..." : "Analyze Repository"}
          </Button>
        </div>

        {error && (
          <Alert variant="destructive" className="mb-6">
            {isApiKeyError ? (
              <>
                <AlertTitle className="font-semibold mb-1">OpenAI API Key Required</AlertTitle>
                <AlertDescription className="space-y-1">
                  <p>{error}</p>
                  <p className="text-xs opacity-80 mt-2">
                    <strong>How to fix:</strong> Open the Secrets panel (🔒 padlock icon in the left sidebar),
                    add a secret named <code className="bg-black/20 px-1 rounded">OPENAI_API_KEY</code> with your OpenAI key,
                    then restart the <strong>LangGraph AI Service</strong> workflow.
                  </p>
                </AlertDescription>
              </>
            ) : (
              <AlertDescription>{error}</AlertDescription>
            )}
          </Alert>
        )}

        {(phase === "analyzing" || phase === "fixing") && (
          <div className="border border-border rounded-lg p-4 mb-6 bg-card">
            <div className="flex items-center justify-between mb-3">
              <span className="text-sm font-medium text-foreground">
                {getStageLabel(stage)}
              </span>
              <span className="text-sm text-muted-foreground font-mono">{progress}%</span>
            </div>
            <Progress value={progress} className="h-2" />
            <div className="flex items-center justify-between mt-2">
              {fileCount > 0 && (
                <p className="text-xs text-muted-foreground">
                  {fileCount} file{fileCount !== 1 ? "s" : ""} found
                </p>
              )}
              <p className="text-xs text-muted-foreground ml-auto font-mono opacity-60">
                {stage && stage !== "queued" ? stage : ""}
              </p>
            </div>
          </div>
        )}

        {phase === "report" && bugs.length === 0 && (
          <div className="border border-border rounded-lg p-8 text-center bg-card">
            <div className="text-4xl mb-3">✓</div>
            <h3 className="text-lg font-semibold mb-1">No bugs detected</h3>
            <p className="text-sm text-muted-foreground">The AI analysis found no issues in this repository.</p>
          </div>
        )}

        {phase === "report" && bugs.length > 0 && (
          <>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-3">
                <h3 className="text-lg font-semibold">Bug Report</h3>
                <Badge variant="destructive">{bugs.length} issues</Badge>
              </div>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={selectAll}>Select All</Button>
                <Button variant="outline" size="sm" onClick={deselectAll}>Deselect All</Button>
                <Button
                  size="sm"
                  disabled={selectedBugIds.size === 0}
                  onClick={handleApproveClick}
                  className="font-semibold"
                >
                  Approve &amp; Fix Selected ({selectedBugIds.size})
                </Button>
              </div>
            </div>

            <BugReportPanel
              bugs={bugs}
              selectedBugIds={selectedBugIds}
              onToggle={toggleBug}
            />

            <div className="mt-4 flex justify-end">
              <Button
                disabled={selectedBugIds.size === 0}
                onClick={handleApproveClick}
                size="lg"
                className="font-semibold"
              >
                Approve &amp; Fix Selected Bugs ({selectedBugIds.size})
              </Button>
            </div>
          </>
        )}

        {phase === "diff" && fixedFiles.length > 0 && (
          <>
            <div className="flex items-center justify-between mb-4">
              <div className="flex items-center gap-3">
                <h3 className="text-lg font-semibold">Fixed Files</h3>
                <Badge className="bg-green-500/20 text-green-400 border-green-500/30">
                  {fixedFiles.length} file{fixedFiles.length !== 1 ? "s" : ""} modified
                </Badge>
              </div>
              <a
                href={getDownloadUrl(fixJobId)}
                download="fixed_files.zip"
                className="inline-flex"
              >
                <Button variant="outline" size="sm">
                  Download Fixed Files (.zip)
                </Button>
              </a>
            </div>

            <DiffViewer fixedFiles={fixedFiles} />

            <Separator className="my-6" />

            <div className="flex justify-between items-center">
              <Button
                variant="outline"
                onClick={() => {
                  setPhase("report");
                  setFixedFiles([]);
                }}
              >
                Back to Bug Report
              </Button>
              <Button
                onClick={() => {
                  setPhase("idle");
                  setRepoUrl("");
                  setBugs([]);
                  setSelectedBugIds(new Set());
                  setFixedFiles([]);
                  setJobStatus(null);
                }}
              >
                Analyze Another Repo
              </Button>
            </div>
          </>
        )}
      </main>

      <ConfirmModal
        open={showConfirm}
        onCancel={() => setShowConfirm(false)}
        onConfirm={handleConfirmFix}
        bugCount={selectedBugIds.size}
        fileCount={affectedFileCount}
      />
    </div>
  );
}
