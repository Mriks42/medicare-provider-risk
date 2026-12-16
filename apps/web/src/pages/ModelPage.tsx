import { useQuery } from "@tanstack/react-query";
import { HorizontalBars } from "@/components/charts";
import { ErrorNote, PageHeader, StatTile } from "@/components/PageHeader";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";
import { fmt } from "@/lib/format";

interface AtK {
  k: number;
  hits: number;
  precision: number;
  recall: number;
  lift: number;
}
interface ModelResult {
  valid_pr_auc: number;
  test: { n: number; positives: number; base_rate: number; pr_auc: number; pr_auc_ci: [number, number]; at_k: Record<string, AtK> };
}
interface FairRow {
  group: string;
  rows: number;
  positives: number;
  flag_rate: number;
  precision: number;
  recall: number;
}
interface Report {
  split: { train_years: number[]; valid_year: number; test_year: number; label_window_years: number; neg_rate: number };
  data: { train_rows: number; train_positives: number; test_rows: number; test_positives: number; features: number };
  results: Record<string, ModelResult>;
  fairness: Record<string, FairRow[]>;
  importance: { feature: string; label: string; mean_abs_shap: number }[];
}
interface ModelResponse {
  model: { model_name: string; model_version: string; label_definition: string; disclaimer: string; recorded_at: string; report: Report };
  limitations: string[];
}

const NAMES: Record<string, string> = {
  baseline: "Peer-outlier rule (baseline, no ML)",
  logistic_regression: "Logistic regression",
  lightgbm: "LightGBM (the model in use)",
  isolation_forest: "Isolation Forest (unsupervised)",
};

// Postgres jsonb reorders object keys, so the table order is fixed here.
const ORDER = ["baseline", "logistic_regression", "lightgbm", "isolation_forest"];
function ordered(results: Record<string, ModelResult>) {
  return Object.entries(results).sort(([a], [b]) => ORDER.indexOf(a) - ORDER.indexOf(b));
}

export function ModelPage() {
  const q = useQuery({ queryKey: ["model"], queryFn: () => api<ModelResponse>("/api/model") });
  if (q.error) return <ErrorNote error={q.error} />;
  if (!q.data) return <Skeleton className="h-96 w-full" />;
  const { model, limitations } = q.data;
  const r = model.report;
  const main = r.results.lightgbm?.test;
  const pct = (v: number) => `${(v * 100).toFixed(2)}%`;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Model"
        description={`${model.model_name} version ${model.model_version}. Trained on ${r.split.train_years[0]}-${r.split.train_years[r.split.train_years.length - 1]}, tuned on ${r.split.valid_year}, tested once on ${r.split.test_year}.`}
      />
      <Card>
        <CardHeader>
          <CardTitle className="text-base">What the model predicts</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p>
            For each provider and billing year: will OIG exclude this provider for a fraud-related reason within the{" "}
            {r.split.label_window_years} calendar years after that year?
          </p>
          <p className="text-muted-foreground">
            Only exclusions where LEIE itself lists the provider's NPI count. "Not excluded" does not mean "no fraud":
            most fraud is never prosecuted. {model.disclaimer}
          </p>
        </CardContent>
      </Card>

      {main && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile label={`Test year ${r.split.test_year}`} value={fmt.int(main.n)} hint={`${main.positives} later excluded for fraud (${fmt.oneIn(main.base_rate)})`} />
          <StatTile label="Found in the top 1%" value={`${main.at_k.top_1pct.hits} of ${main.positives}`} hint={`top ${fmt.int(main.at_k.top_1pct.k)} providers`} />
          <StatTile label="Lift in the top 1%" value={`${main.at_k.top_1pct.lift.toFixed(1)}x`} hint="vs a random list" />
          <StatTile label="PR-AUC" value={main.pr_auc.toFixed(4)} hint={`95% CI ${main.pr_auc_ci[0].toFixed(4)}-${main.pr_auc_ci[1].toFixed(4)}`} />
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Test-year results against the baseline</CardTitle>
          <CardDescription>
            Full test year, never downsampled. Precision at k = share of the top k later excluded for fraud (hits in
            brackets). With so few positives, the confidence intervals are wide.
          </CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                {["Model", "PR-AUC (95% CI)", "Top 100", "Top 500", "Top 1%", "Recall top 1%", "Lift top 1%"].map((h) => (
                  <TableHead key={h} className="text-xs">
                    {h}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {ordered(r.results).map(([name, res]) => (
                <TableRow key={name} className={name === "lightgbm" ? "bg-zinc-50 font-medium" : ""}>
                  <TableCell>{NAMES[name] ?? name}</TableCell>
                  <TableCell className="tabular">
                    {res.test.pr_auc.toFixed(4)} ({res.test.pr_auc_ci[0].toFixed(4)}-{res.test.pr_auc_ci[1].toFixed(4)})
                  </TableCell>
                  {["top_100", "top_500", "top_1pct"].map((k) => (
                    <TableCell key={k} className="tabular">
                      {pct(res.test.at_k[k].precision)} ({res.test.at_k[k].hits})
                    </TableCell>
                  ))}
                  <TableCell className="tabular">{pct(res.test.at_k.top_1pct.recall)}</TableCell>
                  <TableCell className="tabular">{res.test.at_k.top_1pct.lift.toFixed(1)}x</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Lift in the top 1%</CardTitle>
            <CardDescription>How many times more later-excluded providers than a random list of the same size.</CardDescription>
          </CardHeader>
          <CardContent>
            <HorizontalBars
              data={ordered(r.results).map(([name, res]) => ({ label: NAMES[name] ?? name, value: res.test.at_k.top_1pct.lift }))}
              format={(v) => `${v.toFixed(1)}x`}
              thresholds={[{ value: 1, label: "random" }]}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Most influential inputs</CardTitle>
            <CardDescription>Mean absolute SHAP value on the validation year.</CardDescription>
          </CardHeader>
          <CardContent>
            <HorizontalBars
              data={r.importance.slice(0, 10).map((i) => ({ label: i.label || i.feature, value: i.mean_abs_shap }))}
              format={(v) => v.toFixed(3)}
            />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Fairness in the test year</CardTitle>
          <CardDescription>
            Share of each group flagged (top 1%), and precision and recall where the group has later exclusions.
            Groups with few positives can't be told apart statistically.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-6 lg:grid-cols-3">
          {(
            [
              ["specialty_group", "Specialty group"],
              ["ruca_class", "Urban / rural"],
              ["state", "Largest states"],
            ] as const
          ).map(([key, title]) => (
            <div key={key}>
              <div className="mb-2 text-sm font-medium">{title}</div>
              <Table>
                <TableHeader>
                  <TableRow>
                    {["Group", "Flag rate", "Positives", "Precision"].map((h) => (
                      <TableHead key={h} className="h-8 text-xs">
                        {h}
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(r.fairness[key] ?? []).slice(0, 8).map((g) => (
                    <TableRow key={g.group}>
                      <TableCell className="py-1.5">{g.group}</TableCell>
                      <TableCell className="tabular py-1.5">{pct(g.flag_rate)}</TableCell>
                      <TableCell className="tabular py-1.5">{g.positives}</TableCell>
                      <TableCell className="tabular py-1.5">{g.positives ? pct(g.precision) : "-"}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Limitations</CardTitle>
        </CardHeader>
        <CardContent>
          <ul className="list-disc space-y-1.5 pl-5 text-sm text-zinc-700">
            {limitations.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
