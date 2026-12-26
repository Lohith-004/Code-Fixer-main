import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

export default function ConfirmModal({ open, onCancel, onConfirm, bugCount, fileCount }) {
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onCancel()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Confirm Bug Fixes</DialogTitle>
          <DialogDescription>
            You are about to apply fixes to{" "}
            <span className="font-semibold text-foreground">{bugCount} bug{bugCount !== 1 ? "s" : ""}</span>{" "}
            across{" "}
            <span className="font-semibold text-foreground">{fileCount} file{fileCount !== 1 ? "s" : ""}</span>.
          </DialogDescription>
        </DialogHeader>

        <div className="border border-border rounded-md p-3 bg-muted/20 text-sm text-muted-foreground">
          <p className="font-medium text-foreground mb-1">What happens next:</p>
          <ul className="space-y-1 text-xs">
            <li>• The AI agent will apply <strong>only the selected fixes</strong></li>
            <li>• All other code remains completely unchanged</li>
            <li>• You will see a diff view of every modified file</li>
            <li>• You can download the fixed files as a ZIP archive</li>
          </ul>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>
            Cancel
          </Button>
          <Button onClick={onConfirm} className="font-semibold">
            Confirm &amp; Apply Fixes
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
