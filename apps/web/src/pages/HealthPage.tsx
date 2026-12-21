import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { AlertTriangle, CheckCircle2, CircleHelp, Loader2, XCircle } from "lucide-react";
import { HorizontalBars } from "@/components/charts";
import { ErrorNote, PageHeader, StatTile } from "@/components/PageHeader";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type AiUsage } from "@/lib/api";
import { fmt } from "@/lib/format";

interface Source {
  source: string;
  description: string;
  latest_release: string | null;
  coverage: string | null;
  age_days: number | null;
  status: string;
  detail: string | null;
  checked_at: string;
}
interface Run {
  run_key: string;
  job: string;
  env: string;
  status: string;
  started_at: string;
  seconds: number | null;
  credits_estimated: number | null;
  credits_metered: number | null;
  failed_steps: string | null;
  image_tag: string | null;
  error: string | null;
  note: string | null;
}
interface LiveCheckRow {
  check_kind: "prospective" | "retrospective";
  leie_month: string;
  scored_year: number | null;
  new_exclusions: number;
  fraud_related: number;
  fraud_with_npi: number;
  fraud_in_scored_year: number;
  median_percentile: number | null;
  in_top_1pct: number;
  in_top_5pct: number;
  in_top_10pct: number;
}
interface Health {
  sources: Source[];
  runs: Run[];
  dbt: {
    run: { run_key: string; completed_at: string; invocations: number } | null;
    summary: { resource_type: string; status: string; n: number }[];
    problems: { name: string; resource_type: string; status: string; failures: number | null; message: string | null }[];
  };
  live_check: LiveCheckRow[];
  drift: { feature: string; label: string; psi: number | null; level: string; ref_year: number; cur_year: number }[];
  export: { export_id: string; loaded_at: string; tables: number; rows: number } | null;
  ai: AiUsage | null;
}

const STATUS: Record<string, { icon: typeof CheckCircle2; label: string; className: string }> = {
  ok: { icon: CheckCircle2, label: "OK", className: "text-[var(--success-text)]" },
  success: { icon: CheckCircle2, label: "Success", className: "text-[var(--success-text)]" },
  pass: { icon: CheckCircle2, label: "Pass", className: "text-[var(--success-text)]" },
  stale: { icon: AlertTriangle, label: "Stale", className: "text-[#9a6a00]" },
  attention: { icon: AlertTriangle, label: "Attention", className: "text-[#9a6a00]" },
  running: { icon: Loader2, label: "Running", className: "text-zinc-600" },
  failure: { icon: XCircle, label: "Failed", className: "text-[#a52a2b]" },
  fail: { icon: XCircle, label: "Fail", className: "text-[#a52a2b]" },
  error: { icon: XCircle, label: "Error", className: "text-[#a52a2b]" },
  lost: { icon: XCircle, label: "Lost", className: "text-[#9a4a1f]" },
};

function Status({ value }: { value: string }) {
  const s = STATUS[value] ?? { icon: CircleHelp, label: value, className: "text-zinc-500" };
  const Icon = s.icon;
  return (
    <span className={`inline-flex items-center gap-1.5 text-sm font-medium ${s.className}`}>
      <Icon className="size-4" aria-hidden />
      {s.label}
    </span>
  );
}

const SOURCE_NAMES: Record<string, string> = {
  cms_by_provider: "CMS billing (by provider)",
  leie: "OIG exclusions (LEIE)",
  leie_supplements: "LEIE monthly supplements",
  npi_registry: "NPI Registry",
  labels: "Labels",
  scores: "Risk scores",
};
const sourceName = (s: string) => SOURCE_NAMES[s] ?? s.replace(/_/g, " ");

export function HealthPage() {
  const q = useQuery({ queryKey: ["health"], queryFn: () => api<Health>("/api/health") });
  if (q.error) return <ErrorNote error={q.error} />;
  if (!q.data) return <Skeleton className="h-96 w-full" />;
  const h = q.data;
  const retro = h.live_check.filter((r) => r.check_kind === "retrospective");
  const pro = h.live_check.filter((r) => r.check_kind === "prospective");
  const sum = (rows: LiveCheckRow[], k: keyof LiveCheckRow) => rows.reduce((a, r) => a + Number(r[k] ?? 0), 0);
  const scored = sum(retro, "fraud_in_scored_year");
  const top1 = sum(retro, "in_top_1pct");
  const top5 = sum(retro, "in_top_5pct");
  const dbtCounts = h.dbt.summary.reduce<Record<string, number>>((a, r) => ({ ...a, [r.status]: (a[r.status] ?? 0) + r.n }), {});

  return (
    <div className="space-y-5">
      <PageHeader
        title="Data health"
        description={
          h.export
            ? `Serving data from export ${h.export.export_id}, loaded ${fmt.dateTime(h.export.loaded_at)}. The app reads only this copy, so it keeps working when Snowflake is off.`
            : "Freshness, pipeline runs, tests and the live check."
        }
      />

      <HealthSummary h={h} />

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Sources</CardTitle>
          <CardDescription>Checked by every monthly run. LEIE is due monthly (around the 10th); CMS publishes one billing year a year.</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                {["Source", "Status", "Latest", "Coverage", "Detail"].map((x) => (
                  <TableHead key={x} className="text-xs">
                    {x}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {h.sources.map((s) => (
                <TableRow key={s.source}>
                  <TableCell className="whitespace-normal">
                    <div className="font-medium">{sourceName(s.source)}</div>
                    <div className="max-w-xs text-xs text-muted-foreground">{s.description}</div>
                  </TableCell>
                  <TableCell>
                    <Status value={s.status} />
                  </TableCell>
                  <TableCell className="tabular whitespace-nowrap">
                    {s.latest_release ?? "-"}
                    {s.age_days != null && <div className="text-xs text-muted-foreground">{s.age_days === 0 ? "today" : `${s.age_days} day${s.age_days === 1 ? "" : "s"} ago`}</div>}
                  </TableCell>
                  <TableCell className="max-w-xs whitespace-normal text-sm">{s.coverage}</TableCell>
                  <TableCell className="max-w-xs whitespace-normal text-xs text-muted-foreground">{s.detail}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Live check</CardTitle>
          <CardDescription>
            For providers newly excluded for fraud in each monthly LEIE file: where did the model rank them in the billing
            year before? A random list puts 1% of them in the top 1%. Prospective checks use only scores that existed
            before the file was downloaded; retrospective ones use today's scores to cover the months before scoring began.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile label="Months checked" value={`${retro.length} retrospective`} hint={`${pro.length} prospective so far`} />
            <StatTile label="Newly excluded and scored" value={fmt.int(scored)} hint={`of ${fmt.int(sum(retro, "fraud_related"))} fraud-related exclusions`} />
            <StatTile label="In the top 1%" value={fmt.int(top1)} hint={scored ? `${(top1 / scored * 100).toFixed(0)}% vs 1% expected` : undefined} />
            <StatTile label="In the top 5%" value={fmt.int(top5)} hint={scored ? `${(top5 / scored * 100).toFixed(0)}% vs 5% expected` : undefined} />
          </div>
          <Table>
            <TableHeader>
              <TableRow>
                {["LEIE month", "Kind", "Fraud-related", "With NPI", "Scored", "Median percentile", "Top 1%", "Top 5%", "Top 10%"].map((x) => (
                  <TableHead key={x} className="text-xs">
                    {x}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {[...h.live_check].reverse().map((r) => (
                <TableRow key={`${r.leie_month}-${r.check_kind}`}>
                  <TableCell className="tabular">{r.leie_month}</TableCell>
                  <TableCell className="text-xs">{r.check_kind}</TableCell>
                  <TableCell className="tabular">{r.fraud_related}</TableCell>
                  <TableCell className="tabular">{r.fraud_with_npi}</TableCell>
                  <TableCell className="tabular">{r.fraud_in_scored_year}</TableCell>
                  <TableCell className="tabular">{r.median_percentile == null ? "-" : fmt.percentile(r.median_percentile)}</TableCell>
                  <TableCell className="tabular">{r.in_top_1pct}</TableCell>
                  <TableCell className="tabular">{r.in_top_5pct}</TableCell>
                  <TableCell className="tabular">{r.in_top_10pct}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Pipeline runs</CardTitle>
            <CardDescription>
              Credits: estimated at the end of a run; metered by Snowflake about 3 hours later (each hour split across
              the runs in it). Failed and lost runs show what went wrong.
            </CardDescription>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  {["Started", "Job", "Where", "Status", "Duration", "Credits"].map((x) => (
                    <TableHead key={x} className="text-xs">
                      {x}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {h.runs.slice(0, 10).map((r) => {
                  const why = r.note ?? (r.status === "success" || r.status === "running" ? null : r.error?.split("\n")[0]);
                  return (
                    <Fragment key={r.run_key}>
                      <TableRow className={why ? "border-b-0" : undefined}>
                        <TableCell className="tabular whitespace-nowrap text-xs">{fmt.dateTime(r.started_at)}</TableCell>
                        <TableCell className="text-xs">{r.job.replace("_job", "")}</TableCell>
                        <TableCell className="text-xs">{r.env}</TableCell>
                        <TableCell>
                          <Status value={r.status} />
                        </TableCell>
                        <TableCell className="tabular text-xs">{fmt.duration(r.seconds)}</TableCell>
                        <TableCell className="tabular text-xs">
                          {r.credits_metered != null ? `${credits(r.credits_metered)} metered` : r.credits_estimated != null ? `~${credits(r.credits_estimated)}` : "-"}
                        </TableCell>
                      </TableRow>
                      {why && (
                        <TableRow>
                          <TableCell colSpan={6} className="pt-0 pb-2 text-xs whitespace-normal text-muted-foreground">
                            {why}
                          </TableCell>
                        </TableRow>
                      )}
                    </Fragment>
                  );
                })}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">dbt tests and models</CardTitle>
            <CardDescription>
              Latest run with dbt{h.dbt.run ? `: ${fmt.dateTime(h.dbt.run.completed_at)}, ${h.dbt.run.invocations} invocations` : ""}.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex flex-wrap gap-4 text-sm">
              {Object.entries(dbtCounts).map(([status, n]) => (
                <span key={status} className="inline-flex items-center gap-2">
                  <Status value={status} /> <span className="tabular">{n}</span>
                </span>
              ))}
            </div>
            {h.dbt.problems.length ? (
              <ul className="space-y-1 text-sm">
                {h.dbt.problems.map((p) => (
                  <li key={p.name}>
                    <Status value={p.status} /> {p.name}
                    {p.failures ? ` (${p.failures} rows)` : ""}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted-foreground">No failing tests or models.</p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            Feature drift{h.drift[0] ? `, ${h.drift[0].cur_year} vs ${h.drift[0].ref_year}` : ""}
          </CardTitle>
          <CardDescription>
            Population stability index of the inputs that moved most. Below 0.1 is stable; above 0.25 is a major shift.
            {h.drift.every((d) => (d.psi ?? 0) < 0.1) && " Every input is stable this year (all below 0.1)."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <HorizontalBars
            data={h.drift.slice(0, 10).map((d) => ({ label: d.label || d.feature, value: d.psi ?? 0 }))}
            format={(v) => v.toFixed(3)}
            thresholds={[
              { value: 0.1, label: "0.1" },
              { value: 0.25, label: "0.25" },
            ]}
          />
        </CardContent>
      </Card>

      {h.ai && <AiUsageCard ai={h.ai} />}
    </div>
  );
}

/** One line that answers "is anything wrong?" before the details. */
function HealthSummary({ h }: { h: Health }) {
  const okSources = h.sources.filter((s) => s.status === "ok").length;
  const last = h.runs[0];
  const failing = h.dbt.problems.filter((p) => p.status === "error" || p.status === "fail").length;
  const aiKinds = [...new Set((h.ai?.workers ?? []).flatMap((w) => w.kinds).filter((k) => k === "ask" || k === "brief"))];
  const items: { ok: boolean | null; label: string; value: string }[] = [
    { ok: okSources === h.sources.length, label: "Sources", value: `${okSources} of ${h.sources.length} OK` },
    {
      ok: last ? last.status === "success" : null,
      label: "Last pipeline run",
      value: last ? `${last.status === "success" ? "Succeeded" : last.status === "failure" ? "Failed" : last.status[0].toUpperCase() + last.status.slice(1)}, ${fmt.date(last.started_at)}` : "None yet",
    },
    { ok: failing === 0, label: "dbt tests and models", value: failing === 0 ? "None failing" : `${failing} failing` },
    { ok: aiKinds.length ? true : null, label: "AI features", value: aiKinds.length ? `On (${aiKinds.join(", ")})` : "Off" },
  ];
  return (
    <div className="grid gap-px overflow-hidden rounded-xl border bg-border shadow-xs sm:grid-cols-2 lg:grid-cols-4">
      {items.map((i) => {
        const Icon = i.ok === null ? CircleHelp : i.ok ? CheckCircle2 : AlertTriangle;
        const color = i.ok === null ? "text-zinc-400" : i.ok ? "text-[var(--success-text)]" : "text-[#9a6a00]";
        return (
          <div key={i.label} className="flex items-center gap-3 bg-card px-4 py-3">
            <Icon className={`size-5 shrink-0 ${color}`} aria-hidden />
            <div className="min-w-0">
              <div className="text-xs text-muted-foreground">{i.label}</div>
              <div className="truncate text-sm font-medium text-zinc-900">{i.value}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Credits to 2 decimals; a small non-zero amount reads "<0.01", not "0.00". */
function credits(v: number) {
  return v > 0 && v < 0.005 ? "<0.01" : v.toFixed(2);
}

function AiUsageCard({ ai }: { ai: AiUsage }) {
  const count = (kind: string) => ai.jobs.filter((j) => j.kind === kind).reduce((n, j) => n + j.n, 0);
  const dropped = ai.removals.reduce((n, r) => n + r.n, 0);
  const worker = ai.workers[0];
  const off = worker?.off ? Object.entries(worker.off) : [];
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">AI features, last {ai.days} days</CardTitle>
        <CardDescription>
          Ask the data and briefs, all investigators. Snowflake credits are estimated from query time (the warehouse
          bills at least 60 seconds each time it resumes).
          {worker
            ? ` Live worker runs: ${worker.kinds.join(", ")}.`
            : " No worker is running AI jobs right now (no AI key, or the worker is down)."}
          {off.length > 0 && ` Off: ${off.map(([k, v]) => `${k} (${v})`).join("; ")}.`}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile label="Questions" value={fmt.int(count("ask"))} hint={`${fmt.int(ai.ask?.queries ?? 0)} SQL queries run`} />
          <StatTile label="Briefs" value={fmt.int(count("brief"))} hint={`${fmt.int(dropped)} sentences dropped by checkers`} />
          <StatTile label="LLM cost" value={`$${ai.cost_usd.toFixed(ai.cost_usd < 1 ? 4 : 2)}`} hint={ai.llm[0]?.model ?? "no calls"} />
          <StatTile label="Snowflake credits" value={(ai.ask?.credits_est ?? 0).toFixed(4)} hint="estimated from query time, agent warehouse" />
        </div>
        {ai.removals.length > 0 && (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-xs">Checker</TableHead>
                <TableHead className="text-xs">Why a sentence was dropped</TableHead>
                <TableHead className="text-right text-xs">Sentences</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {ai.removals.map((r) => (
                <TableRow key={`${r.kind}-${r.reason}`}>
                  <TableCell>{r.kind === "brief" ? "Brief" : "Answer"}</TableCell>
                  <TableCell>{r.reason}</TableCell>
                  <TableCell className="tabular text-right">{fmt.int(r.n)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
