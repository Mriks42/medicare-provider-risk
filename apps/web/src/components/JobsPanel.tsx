import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock, Download, Loader2, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api, download, type Job } from "@/lib/api";
import { fmt } from "@/lib/format";

const STATUS = {
  queued: { icon: Clock, label: "Queued", className: "text-zinc-500" },
  running: { icon: Loader2, label: "Running", className: "text-zinc-700 animate-spin" },
  succeeded: { icon: CheckCircle2, label: "Ready", className: "text-[var(--success-text)]" },
  failed: { icon: XCircle, label: "Failed", className: "text-[#a52a2b]" },
} as const;

function describe(job: Job) {
  const p = job.payload as Record<string, string | boolean | null>;
  const parts = [p.tier && `${p.tier} tier`, p.specialty, p.state, p.q && `"${p.q}"`].filter(Boolean);
  return parts.length ? parts.join(", ") : "Whole list";
}

export function JobsPanel({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Job[]>("/api/jobs"),
    // Poll while anything is still waiting or running.
    refetchInterval: (q) =>
      (q.state.data ?? []).some((j) => j.status === "queued" || j.status === "running") ? 1500 : false,
  });

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent className="w-[420px] sm:max-w-[420px]">
        <SheetHeader>
          <SheetTitle>Exports</SheetTitle>
          <SheetDescription>
            CSV work lists, built in the background (up to 5,000 rows, in rank order). Each file starts with the
            disclaimer line.
          </SheetDescription>
        </SheetHeader>
        <ul className="divide-y px-4">
          {(jobs.data ?? []).map((job) => {
            const s = STATUS[job.status];
            const Icon = s.icon;
            return (
              <li key={job.id} className="flex items-start gap-3 py-3">
                <Icon className={`mt-0.5 size-4 shrink-0 ${s.className}`} aria-hidden />
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-medium">{describe(job)}</div>
                  <div className="text-xs text-muted-foreground">
                    {s.label}
                    {job.result?.rows != null && ` · ${fmt.int(job.result.rows)} rows`}
                    {job.duration_ms != null && ` · ${(job.duration_ms / 1000).toFixed(1)} s`}
                    {job.attempts > 1 && ` · attempt ${job.attempts} of ${job.max_attempts}`}
                    {` · ${fmt.dateTime(job.created_at)}`}
                  </div>
                  {job.status === "failed" && job.error && (
                    <div className="mt-1 text-xs text-[#a52a2b]">{job.error}</div>
                  )}
                </div>
                {job.status === "succeeded" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => download(`/api/jobs/${job.id}/download`, "risk-list.csv")}
                  >
                    <Download className="size-4" aria-hidden />
                    CSV
                  </Button>
                )}
              </li>
            );
          })}
          {jobs.data?.length === 0 && (
            <li className="py-6 text-sm text-muted-foreground">No exports yet.</li>
          )}
        </ul>
      </SheetContent>
    </Sheet>
  );
}
