import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, FileText, Loader2, RefreshCw, ShieldCheck, Sparkles, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api, ApiError, type BriefResult, type Job } from "@/lib/api";
import { fmt } from "@/lib/format";
import { isActive, useJob } from "@/lib/jobs";

/** "Generate brief" on the provider profile: an AI-written brief, verified number by number
 * against the computed facts and quote by quote against OIG guidance passages. */
export function BriefCard({ npi }: { npi: string }) {
  const queryClient = useQueryClient();
  const [jobId, setJobId] = useState<string | null>(null);
  const latest = useQuery({
    queryKey: ["brief", npi],
    queryFn: async () => {
      try {
        return await api<Job<BriefResult>>(`/api/providers/${npi}/brief`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
  const create = useMutation({
    mutationFn: () => api<Job<BriefResult>>(`/api/providers/${npi}/brief`, { method: "POST" }),
    onSuccess: (job) => setJobId(job.id),
  });
  const job = useJob<BriefResult>(jobId ?? latest.data?.id);
  const current = job.data ?? latest.data ?? null;
  const done = current && !isActive(current) ? current.id : null;
  useEffect(() => {
    if (done) queryClient.invalidateQueries({ queryKey: ["brief", npi] });
  }, [done, npi, queryClient]);

  const busy = create.isPending || isActive(current ?? undefined);
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle className="flex items-center gap-2 text-base">
            <FileText className="size-4" aria-hidden /> Investigator brief
          </CardTitle>
          <CardDescription>
            Written by an AI model from this provider's computed facts and OIG guidance only. A checker removes any
            sentence whose numbers or quotes it cannot verify.
          </CardDescription>
        </div>
        <Button onClick={() => create.mutate()} disabled={busy} variant={current?.result ? "outline" : "default"}>
          {busy ? (
            <Loader2 className="size-4 animate-spin" aria-hidden />
          ) : current?.result ? (
            <RefreshCw className="size-4" aria-hidden />
          ) : (
            <Sparkles className="size-4" aria-hidden />
          )}
          {current?.result ? "Regenerate" : "Generate brief"}
        </Button>
      </CardHeader>
      <CardContent>
        {create.error && <ErrorNote error={create.error} />}
        {busy && (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden />
            {current?.status === "queued" ? "Waiting for the worker" : "Retrieving guidance, writing and checking the brief"}
          </p>
        )}
        {!busy && current?.status === "failed" && (
          <p className="flex items-start gap-2 text-sm text-[#a52a2b]">
            <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden /> {current.error ?? "The brief could not be written."}
          </p>
        )}
        {!busy && current?.result && <Brief brief={current.result} job={current} />}
        {!busy && !current && !create.error && (
          <p className="text-sm text-muted-foreground">No brief yet for this provider.</p>
        )}
      </CardContent>
    </Card>
  );
}

function Brief({ brief, job }: { brief: BriefResult; job: Job<BriefResult> }) {
  const facts = Object.fromEntries(brief.facts.map((f) => [f.id, f]));
  const passages = Object.fromEntries(brief.passages.map((p) => [p.id, p]));
  const cited = brief.passages.filter((p) => p.cited);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 font-medium text-violet-800">
          <ShieldCheck className="size-3" aria-hidden /> {brief.label}
        </span>
        <span className="text-muted-foreground">
          {brief.stats.kept} of {brief.stats.proposed} sentences kept · model {brief.model_version} · {brief.data_year} data ·{" "}
          {fmt.dateTime(brief.generated_at)}
        </span>
      </div>

      {brief.sections.map((section) => (
        <section key={section.key} aria-label={section.title}>
          <h3 className="mb-1 text-sm font-semibold">{section.title}</h3>
          <p className="text-sm leading-relaxed text-zinc-800">
            {section.sentences.map((s, i) => (
              <span key={i}>
                {s.text}
                {s.facts.map((id) => (
                  <Tooltip key={id}>
                    <TooltipTrigger asChild>
                      <sup className="ml-0.5 cursor-help rounded bg-zinc-100 px-1 text-[10px] font-medium text-zinc-600">{id}</sup>
                    </TooltipTrigger>
                    <TooltipContent className="max-w-sm">{facts[id]?.text ?? id}</TooltipContent>
                  </Tooltip>
                ))}
                {s.passages.map((id) => (
                  <a
                    key={id}
                    href={passages[id]?.link}
                    target="_blank"
                    rel="noreferrer"
                    title={passages[id]?.title}
                    className="ml-0.5 align-super text-[10px] font-medium text-[var(--series-1)] underline-offset-2 hover:underline"
                  >
                    {id}
                  </a>
                ))}{" "}
              </span>
            ))}
          </p>
        </section>
      ))}

      {cited.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-semibold">Sources</h3>
          <ul className="space-y-1 text-sm">
            {cited.map((p) => (
              <li key={p.id} className="flex items-start gap-2">
                <span className="mt-0.5 text-xs font-medium text-muted-foreground">{p.id}</span>
                <a href={p.link} target="_blank" rel="noreferrer" className="inline-flex items-start gap-1 hover:underline">
                  {p.title}
                  <ExternalLink className="mt-1 size-3 shrink-0" aria-hidden />
                </a>
                <span className="text-xs text-muted-foreground">
                  OIG{p.published ? `, ${fmt.date(p.published)}` : ""}
                  {p.page ? `, p. ${p.page}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {brief.removed.length > 0 && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer">
            {brief.removed.length} sentence{brief.removed.length > 1 ? "s" : ""} removed by the checker
          </summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {brief.removed.map((r, i) => (
              <li key={i}>
                "{r.text}" ({r.reason}
                {r.detail ? `: ${r.detail}` : ""})
              </li>
            ))}
          </ul>
        </details>
      )}
      <p className="text-xs text-muted-foreground">
        {brief.disclaimer} LLM cost ${brief.cost_usd.toFixed(4)}
        {job.duration_ms != null && ` · ${(job.duration_ms / 1000).toFixed(1)} s`}.
      </p>
    </div>
  );
}
