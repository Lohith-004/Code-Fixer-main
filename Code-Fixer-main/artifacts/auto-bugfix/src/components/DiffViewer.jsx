import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { cn } from "@/lib/utils";

function computeDiffLines(original, fixed) {
  const origLines = original.split("\n");
  const fixedLines = fixed.split("\n");

  const result = [];

  const maxLen = Math.max(origLines.length, fixedLines.length);

  for (let i = 0; i < maxLen; i++) {
    const origLine = origLines[i];
    const fixedLine = fixedLines[i];

    if (origLine === undefined) {
      result.push({ type: "added", lineNo: i + 1, content: fixedLine });
    } else if (fixedLine === undefined) {
      result.push({ type: "removed", lineNo: i + 1, content: origLine });
    } else if (origLine !== fixedLine) {
      result.push({ type: "removed", lineNo: i + 1, content: origLine });
      result.push({ type: "added", lineNo: i + 1, content: fixedLine });
    } else {
      result.push({ type: "context", lineNo: i + 1, content: origLine });
    }
  }

  return result;
}

function filterDiffLines(lines) {
  const CONTEXT = 3;
  const changedIdx = new Set(
    lines
      .map((l, i) => (l.type !== "context" ? i : -1))
      .filter((i) => i !== -1)
  );

  const visible = new Set();
  for (const idx of changedIdx) {
    for (let j = Math.max(0, idx - CONTEXT); j <= Math.min(lines.length - 1, idx + CONTEXT); j++) {
      visible.add(j);
    }
  }

  const result = [];
  let lastIdx = -1;
  for (const idx of Array.from(visible).sort((a, b) => a - b)) {
    if (lastIdx !== -1 && idx > lastIdx + 1) {
      result.push({ type: "separator" });
    }
    result.push(lines[idx]);
    lastIdx = idx;
  }

  return result;
}

function FileDiff({ fixedFile }) {
  const [expanded, setExpanded] = useState(true);
  const [mode, setMode] = useState("diff");

  const allDiffLines = computeDiffLines(fixedFile.originalContent, fixedFile.fixedContent);
  const filteredLines = filterDiffLines(allDiffLines);

  const addedCount = allDiffLines.filter((l) => l.type === "added").length;
  const removedCount = allDiffLines.filter((l) => l.type === "removed").length;
  const hasChanges = addedCount > 0 || removedCount > 0;

  return (
    <div className="border border-border rounded-lg overflow-hidden mb-4">
      <div
        className="flex items-center gap-3 p-3 bg-card cursor-pointer hover:bg-card/80 transition-colors"
        onClick={() => setExpanded((v) => !v)}
      >
        <svg
          width="12"
          height="12"
          viewBox="0 0 12 12"
          className={cn("transition-transform shrink-0", expanded ? "rotate-90" : "")}
        >
          <path d="M3 2L9 6L3 10V2Z" fill="currentColor" className="text-muted-foreground" />
        </svg>
        <code className="text-xs font-mono text-foreground flex-1 truncate">{fixedFile.file}</code>
        <div className="flex items-center gap-2 shrink-0">
          {addedCount > 0 && <span className="text-xs text-green-400 font-mono">+{addedCount}</span>}
          {removedCount > 0 && <span className="text-xs text-red-400 font-mono">-{removedCount}</span>}
          {!hasChanges && <Badge variant="outline" className="text-xs">unchanged</Badge>}
        </div>
      </div>

      {expanded && hasChanges && (
        <div>
          <div className="flex items-center gap-2 px-3 py-2 bg-muted/20 border-t border-border">
            <Button
              variant={mode === "diff" ? "secondary" : "ghost"}
              size="sm"
              className="h-6 text-xs"
              onClick={(e) => { e.stopPropagation(); setMode("diff"); }}
            >
              Diff
            </Button>
            <Button
              variant={mode === "fixed" ? "secondary" : "ghost"}
              size="sm"
              className="h-6 text-xs"
              onClick={(e) => { e.stopPropagation(); setMode("fixed"); }}
            >
              Fixed
            </Button>
            <Button
              variant={mode === "original" ? "secondary" : "ghost"}
              size="sm"
              className="h-6 text-xs"
              onClick={(e) => { e.stopPropagation(); setMode("original"); }}
            >
              Original
            </Button>
            {fixedFile.changesApplied?.length > 0 && (
              <span className="ml-auto text-xs text-muted-foreground">
                {fixedFile.changesApplied.length} change{fixedFile.changesApplied.length !== 1 ? "s" : ""} applied
              </span>
            )}
          </div>

          {fixedFile.changesApplied?.length > 0 && (
            <div className="px-3 py-2 bg-green-500/5 border-t border-border">
              <ul className="space-y-0.5">
                {fixedFile.changesApplied.map((change, i) => (
                  <li key={i} className="text-xs text-green-400 flex items-start gap-1.5">
                    <span className="mt-0.5 shrink-0">✓</span>
                    <span>{change}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <ScrollArea className="h-96 border-t border-border">
            <div className="font-mono text-xs">
              {mode === "diff" && filteredLines.map((line, i) => {
                if (line.type === "separator") {
                  return (
                    <div key={i} className="bg-muted/10 text-muted-foreground text-center py-1 border-y border-border/50">
                      ···
                    </div>
                  );
                }
                return (
                  <div
                    key={i}
                    className={cn(
                      "flex px-3 py-0.5 leading-relaxed whitespace-pre-wrap",
                      line.type === "added" && "bg-green-500/10 text-green-300",
                      line.type === "removed" && "bg-red-500/10 text-red-300 line-through opacity-70",
                      line.type === "context" && "text-muted-foreground"
                    )}
                  >
                    <span className="w-8 text-muted-foreground/40 shrink-0 select-none">
                      {line.lineNo}
                    </span>
                    <span className="w-4 shrink-0 select-none text-center">
                      {line.type === "added" ? "+" : line.type === "removed" ? "-" : " "}
                    </span>
                    <span className="flex-1 break-all">{line.content}</span>
                  </div>
                );
              })}

              {mode === "fixed" && fixedFile.fixedContent.split("\n").map((line, i) => (
                <div key={i} className="flex px-3 py-0.5 leading-relaxed whitespace-pre-wrap text-foreground">
                  <span className="w-8 text-muted-foreground/40 shrink-0 select-none">{i + 1}</span>
                  <span className="flex-1 break-all">{line}</span>
                </div>
              ))}

              {mode === "original" && fixedFile.originalContent.split("\n").map((line, i) => (
                <div key={i} className="flex px-3 py-0.5 leading-relaxed whitespace-pre-wrap text-muted-foreground">
                  <span className="w-8 text-muted-foreground/30 shrink-0 select-none">{i + 1}</span>
                  <span className="flex-1 break-all">{line}</span>
                </div>
              ))}
            </div>
          </ScrollArea>
        </div>
      )}
    </div>
  );
}

export default function DiffViewer({ fixedFiles }) {
  if (!fixedFiles || fixedFiles.length === 0) {
    return (
      <div className="text-center py-8 text-muted-foreground text-sm">
        No files were modified.
      </div>
    );
  }

  return (
    <div>
      {fixedFiles.map((f) => (
        <FileDiff key={f.file} fixedFile={f} />
      ))}
    </div>
  );
}
