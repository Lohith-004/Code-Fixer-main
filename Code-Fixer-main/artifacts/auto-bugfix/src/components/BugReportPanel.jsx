import { useMemo } from "react";
import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";

const SEVERITY_CONFIG = {
  Critical: {
    badge: "bg-red-500/20 text-red-400 border-red-500/30",
    dot: "bg-red-500",
    border: "border-l-red-500",
  },
  High: {
    badge: "bg-orange-500/20 text-orange-400 border-orange-500/30",
    dot: "bg-orange-500",
    border: "border-l-orange-500",
  },
  Medium: {
    badge: "bg-yellow-500/20 text-yellow-400 border-yellow-500/30",
    dot: "bg-yellow-500",
    border: "border-l-yellow-500",
  },
  Low: {
    badge: "bg-blue-500/20 text-blue-400 border-blue-500/30",
    dot: "bg-blue-500",
    border: "border-l-blue-500",
  },
};

function BugCard({ bug, isSelected, onToggle }) {
  const config = SEVERITY_CONFIG[bug.severity] || SEVERITY_CONFIG.Low;

  return (
    <div
      className={cn(
        "border border-border rounded-md p-3 bg-card hover:bg-card/80 transition-colors cursor-pointer border-l-4",
        config.border,
        isSelected && "ring-1 ring-primary/40 bg-primary/5"
      )}
      onClick={() => onToggle(bug.id)}
    >
      <div className="flex items-start gap-3">
        <Checkbox
          checked={isSelected}
          onCheckedChange={() => onToggle(bug.id)}
          className="mt-0.5 shrink-0"
          onClick={(e) => e.stopPropagation()}
        />
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap mb-1.5">
            <Badge className={cn("text-xs font-semibold border", config.badge)}>
              {bug.severity}
            </Badge>
            <Badge variant="outline" className="text-xs font-mono text-muted-foreground">
              {bug.type}
            </Badge>
            {bug.line > 0 && (
              <span className="text-xs text-muted-foreground font-mono">
                line {bug.line}
              </span>
            )}
          </div>
          <p className="text-sm text-foreground font-medium mb-1 leading-snug">{bug.description}</p>
          {bug.suggestedFix && (
            <p className="text-xs text-muted-foreground leading-snug">
              <span className="font-semibold text-primary/80">Fix:</span> {bug.suggestedFix}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}

function FileGroup({ filePath, bugs, selectedBugIds, onToggle }) {
  const selected = bugs.filter((b) => selectedBugIds.has(b.id)).length;

  return (
    <div className="mb-4">
      <div className="flex items-center gap-2 mb-2">
        <code className="text-xs font-mono text-muted-foreground bg-muted/30 px-2 py-0.5 rounded truncate max-w-[70%]">
          {filePath}
        </code>
        <Badge variant="outline" className="text-xs shrink-0">
          {bugs.length} issue{bugs.length !== 1 ? "s" : ""}
        </Badge>
        {selected > 0 && (
          <Badge variant="outline" className="text-xs shrink-0 text-primary border-primary/40">
            {selected} selected
          </Badge>
        )}
      </div>
      <div className="space-y-2 pl-0">
        {bugs.map((bug) => (
          <BugCard
            key={bug.id}
            bug={bug}
            isSelected={selectedBugIds.has(bug.id)}
            onToggle={onToggle}
          />
        ))}
      </div>
    </div>
  );
}

export default function BugReportPanel({ bugs, selectedBugIds, onToggle }) {
  const grouped = useMemo(() => {
    const map = new Map();
    for (const bug of bugs) {
      const key = bug.file || "unknown";
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(bug);
    }
    return map;
  }, [bugs]);

  const severityCounts = useMemo(() => {
    const counts = { Critical: 0, High: 0, Medium: 0, Low: 0 };
    for (const bug of bugs) {
      if (bug.severity in counts) counts[bug.severity]++;
    }
    return counts;
  }, [bugs]);

  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-4 p-3 bg-card rounded-lg border border-border">
        {Object.entries(severityCounts).map(([sev, count]) => {
          const config = SEVERITY_CONFIG[sev];
          return count > 0 ? (
            <div key={sev} className="flex items-center gap-1.5">
              <div className={cn("w-2 h-2 rounded-full", config.dot)} />
              <span className="text-xs text-muted-foreground">{count} {sev}</span>
            </div>
          ) : null;
        })}
        <Separator orientation="vertical" className="h-4 mx-1" />
        <span className="text-xs text-muted-foreground">{grouped.size} file{grouped.size !== 1 ? "s" : ""} affected</span>
      </div>

      <ScrollArea className="h-[60vh] pr-2">
        {Array.from(grouped.entries()).map(([filePath, fileBugs]) => (
          <FileGroup
            key={filePath}
            filePath={filePath}
            bugs={fileBugs}
            selectedBugIds={selectedBugIds}
            onToggle={onToggle}
          />
        ))}
      </ScrollArea>
    </div>
  );
}
