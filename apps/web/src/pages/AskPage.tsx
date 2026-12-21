import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Clock, Copy, Loader2, Send, Sparkles, XCircle } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { HorizontalBars, ValueLines } from "@/components/charts";
import { Disclaimer } from "@/components/Disclaimer";
import { ErrorNote, PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type AskResult, type Cell, type Job } from "@/lib/api";
import { fmt, sentenceCase } from "@/lib/format";
import { isActive, useJob, useMeta } from "@/lib/jobs";

const EXAMPLES = [
  "Which 5 states have the most high-tier providers?",
  "Total Medicare payment to cardiology providers by year since 2019",
  "How many fraud-related exclusions took effect in each year from 2019 to 2024?",
  "How many providers saw their payment fall by more than 80% from 2023 to 2024?",
];

export function AskPage() {
  const meta = useMeta();
  const queryClient = useQueryClient();
  const [question, setQuestion] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const history = useQuery({
    queryKey: ["jobs", "ask"],
    queryFn: () => api<Job<AskResult>[]>("/api/jobs?kind=ask"),
  });
  const ask = useMutation({
    mutationFn: (q: string) => api<Job<AskResult>>("/api/ai/ask", { method: "POST", body: JSON.stringify({ question: q }) }),
    onSuccess: (job) => {
      setSelected(job.id);
      setQuestion("");
      queryClient.invalidateQueries({ queryKey: ["jobs", "ask"] });
    },
  });
  const current = selected ?? history.data?.[0]?.id ?? null;
  // each question once (the newest run of it), the last 8
  const recent = (history.data ?? [])
    .filter((j, i, all) => all.findIndex((k) => sameQuestion(k, j)) === i)
    .slice(0, 8);
  const job = useJob<AskResult>(current);
  const finished = job.data && !isActive(job.data) ? job.data.id : null;
  useEffect(() => {
    // refresh the list once the selected question has finished
    if (finished) queryClient.invalidateQueries({ queryKey: ["jobs", "ask"] });
  }, [finished, queryClient]);

  const available = meta.data?.ai_features.includes("ask");
  function submit(e: FormEvent) {
    e.preventDefault();
    const q = question.trim();
    if (q.length >= 3) ask.mutate(q);
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Ask the data"
        description="Questions in plain English, answered with one read-only SQL query over allow-listed views in Snowflake. Every answer shows the exact SQL that ran."
      />
      <Disclaimer compact />

      {meta.data && !available && (
        <div role="note" className="rounded-md border bg-zinc-50 px-3 py-2 text-sm text-zinc-700">
          Ask the data is not available right now: no worker with an AI key and the read-only Snowflake user is running.
        </div>
      )}

      <Card>
        <CardContent>
          <form onSubmit={submit} className="space-y-3">
            <label htmlFor="question" className="sr-only">
              Question
            </label>
            <textarea
              id="question"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit(e);
              }}
              maxLength={500}
              rows={2}
              placeholder="e.g. Which specialties had the highest total Medicare payment in 2024?"
              className="w-full resize-none rounded-md border bg-white px-3 py-2 text-sm shadow-xs outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
              disabled={!available}
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {EXAMPLES.map((ex) => (
                  <button
                    key={ex}
                    type="button"
                    onClick={() => setQuestion(ex)}
                    className="rounded-full border px-2.5 py-1 text-xs text-zinc-600 hover:bg-zinc-50 disabled:opacity-50"
                    disabled={!available}
                  >
                    {ex}
                  </button>
                ))}
              </div>
              <Button type="submit" disabled={!available || question.trim().length < 3 || ask.isPending}>
                {ask.isPending ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Send className="size-4" aria-hidden />}
                Ask
              </Button>
            </div>
            {ask.error && <ErrorNote error={ask.error} />}
          </form>
        </CardContent>
      </Card>

      <div className="grid gap-5 lg:grid-cols-[1fr_280px]">
        <div className="min-w-0">
          {job.data ? <AskAnswer job={job.data} /> : history.data?.length === 0 ? <EmptyState /> : null}
        </div>
        <Card className="h-fit">
          <CardHeader>
            <CardTitle className="text-base">Your recent questions</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="space-y-1">
              {recent.map((j) => (
                <li key={j.id}>
                  <button
                    type="button"
                    onClick={() => setSelected(j.id)}
                    className={`w-full rounded-md px-2 py-1.5 text-left text-sm hover:bg-zinc-100 ${j.id === current ? "bg-zinc-100 font-medium" : "text-zinc-700"}`}
                  >
                    <span className="line-clamp-2">{String(j.payload.question ?? "")}</span>
                    <span className="text-xs font-normal text-muted-foreground">{fmt.dateTime(j.created_at)}</span>
                  </button>
                </li>
              ))}
              {history.data?.length === 0 && <li className="text-sm text-muted-foreground">None yet.</li>}
            </ul>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function sameQuestion(a: Job<AskResult>, b: Job<AskResult>) {
  const norm = (j: Job<AskResult>) => String(j.payload.question ?? "").trim().toLowerCase();
  return norm(a) === norm(b);
}

function EmptyState() {
  return (
    <div className="rounded-lg border border-dashed px-6 py-10 text-center text-sm text-muted-foreground">
      Ask about the risk list, billing history, exclusions, peer groups or the live check.
    </div>
  );
}

function AskAnswer({ job }: { job: Job<AskResult> }) {
  const question = String(job.payload.question ?? "");
  if (isActive(job)) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-base">{question}</CardTitle>
        </CardHeader>
        <CardContent className="flex items-center gap-2 text-sm text-muted-foreground">
          {job.status === "queued" ? <Clock className="size-4" aria-hidden /> : <Loader2 className="size-4 animate-spin" aria-hidden />}
          {job.status === "queued" ? "Waiting for the worker" : "Writing and running the query"}
          {job.attempts > 1 && ` (attempt ${job.attempts} of ${job.max_attempts})`}
        </CardContent>
      </Card>
    );
  }
  if (job.status === "failed" || !job.result) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-base">{question}</CardTitle>
        </CardHeader>
        <CardContent className="flex items-start gap-2 text-sm text-[#a52a2b]">
          <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden /> {job.error ?? "The question could not be answered."}
        </CardContent>
      </Card>
    );
  }
  const r = job.result;
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">{r.question}</CardTitle>
          <CardDescription className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-full bg-violet-50 px-2 py-0.5 text-xs font-medium text-violet-800">
              <Sparkles className="size-3" aria-hidden /> AI-generated
            </span>
            <span>Every number in the answer was checked against the query result.</span>
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <p className="text-[15px] leading-relaxed">{r.answer}</p>
          {r.note && r.status === "answered" && <p className="text-xs text-muted-foreground">Note: {r.note}</p>}
          {r.removed.length > 0 && (
            <details className="text-xs text-muted-foreground">
              <summary className="cursor-pointer">
                {r.removed.length} sentence{r.removed.length > 1 ? "s" : ""} removed by the checker
              </summary>
              <ul className="mt-1 list-disc pl-5">
                {r.removed.map((x, i) => (
                  <li key={i}>
                    "{x.sentence}" ({x.reason}: {x.detail})
                  </li>
                ))}
              </ul>
            </details>
          )}
        </CardContent>
      </Card>

      {r.chart && r.rows.length > 1 && (
        <Card>
          <CardContent>
            <ResultChart result={r} />
          </CardContent>
        </Card>
      )}

      {r.columns.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Result</CardTitle>
            <CardDescription>
              {fmt.int(r.row_count)} row{r.row_count === 1 ? "" : "s"}
              {r.truncated && " (cut at the 500-row limit)"}
            </CardDescription>
          </CardHeader>
          <CardContent className="max-h-[420px] overflow-auto">
            <ResultTable columns={r.columns} rows={r.rows} />
          </CardContent>
        </Card>
      )}

      {r.sql && <SqlCard result={r} job={job} />}
    </div>
  );
}

function SqlCard({ result: r, job }: { result: AskResult; job: Job<AskResult> }) {
  const [copied, setCopied] = useState(false);
  const last = r.attempts[r.attempts.length - 1];
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">SQL that ran</CardTitle>
        <CardDescription>
          Read-only, as the AGENT_READER role on allow-listed views (30-second limit).
          {r.attempts.length > 1 && ` The first query ${describeAttempt(r.attempts[0].status)}, so it was fixed once.`}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        <div className="relative">
          <pre className="overflow-x-auto rounded-md bg-zinc-950 p-3 pr-12 text-xs leading-relaxed whitespace-pre-wrap text-zinc-100">
            <code>{r.sql}</code>
          </pre>
          <Button
            size="sm"
            variant="ghost"
            className="absolute top-1.5 right-1.5 h-7 text-zinc-300 hover:bg-zinc-800 hover:text-white"
            aria-label="Copy SQL"
            onClick={() => {
              navigator.clipboard.writeText(r.sql ?? "");
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            }}
          >
            {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
          </Button>
        </div>
        {r.status === "failed" && last?.error && <p className="text-xs text-[#a52a2b]">{last.error}</p>}
        <p className="text-xs text-muted-foreground">
          {last && `${fmt.int(last.elapsed_ms)} ms in ${r.backend === "snowflake" ? "Snowflake" : r.backend}`}
          {` · about ${r.credits_est.toFixed(4)} credits`}
          {` · LLM $${r.cost_usd.toFixed(4)}`}
          {job.duration_ms != null && ` · ${(job.duration_ms / 1000).toFixed(1)} s in total`}
        </p>
      </CardContent>
    </Card>
  );
}

function describeAttempt(status: string) {
  return { rejected: "was rejected by the safety check", error: "failed", empty: "returned no rows" }[status] ?? status;
}

function label(column: string) {
  return sentenceCase(column.replace(/_/g, " ").replace(/\busd\b/, "($)").replace(/\bpctl\b/, "percentile"));
}

function formatter(column: string): (v: number) => string {
  const c = column.toLowerCase();
  if (/year|month/.test(c)) return (v) => String(v);
  if (/usd|payment|charges|amount|allowed/.test(c) && !/pctl|percentile|change|share/.test(c)) return (v) => fmt.money(v);
  if (/share|change/.test(c) && !/pct|percent/.test(c)) return (v) => `${(v * 100).toFixed(1)}%`;
  return (v) => (Number.isInteger(v) ? fmt.int(v) : v.toLocaleString("en-US", { maximumFractionDigits: 2 }));
}

function show(column: string, v: Cell) {
  if (v == null) return "-";
  if (typeof v === "number") return formatter(column)(v);
  if (typeof v === "boolean") return v ? "yes" : "no";
  return v;
}

function ResultTable({ columns, rows }: { columns: string[]; rows: Cell[][] }) {
  const numeric = columns.map((_, j) => rows.some((r) => typeof r[j] === "number") && rows.every((r) => r[j] == null || typeof r[j] === "number"));
  return (
    <Table>
      <TableHeader>
        <TableRow>
          {columns.map((c, j) => (
            <TableHead key={c} className={`text-xs whitespace-nowrap ${numeric[j] ? "text-right" : ""}`}>
              {label(c)}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row, i) => (
          <TableRow key={i}>
            {row.map((v, j) => (
              <TableCell key={j} className={typeof v === "number" ? "tabular text-right" : ""}>
                {show(columns[j], v)}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ResultChart({ result: r }: { result: AskResult }) {
  if (!r.chart) return null;
  const xi = r.columns.indexOf(r.chart.x);
  const ys = r.chart.y.map((y) => ({ key: y, i: r.columns.indexOf(y) }));
  if (r.chart.type === "line") {
    const data = r.rows.map((row) => Object.fromEntries([[r.chart!.x, row[xi]], ...ys.map((y) => [y.key, row[y.i]])]));
    return (
      <ValueLines
        data={data}
        x={r.chart.x}
        series={ys.map((y) => ({ key: y.key, label: label(y.key) }))}
        format={(v) => (formatter(ys[0].key)(v).startsWith("$") ? fmt.moneyCompact(v) : fmt.compact(v))}
      />
    );
  }
  const y = ys[0];
  const data = r.rows.map((row) => ({ label: String(row[xi] ?? "-"), value: Number(row[y.i] ?? 0) }));
  return <HorizontalBars data={data} format={(v) => (formatter(y.key)(v).startsWith("$") ? fmt.moneyCompact(v) : formatter(y.key)(v))} />;
}
