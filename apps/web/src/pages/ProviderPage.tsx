import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router";
import { BriefCard } from "@/components/BriefCard";
import { PercentileLines, SimpleBars } from "@/components/charts";
import { Disclaimer } from "@/components/Disclaimer";
import { ErrorNote, StatTile } from "@/components/PageHeader";
import { TierBadge } from "@/components/TierBadge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, type PeerGroup, type Profile, type ProviderYear } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useMeta } from "@/lib/jobs";

const MEASURES = [
  { key: "pay_per_bene", label: "Payment per beneficiary", format: fmt.money },
  { key: "services_per_bene", label: "Services per beneficiary", format: (v: number | null) => fmt.num(v, 1) },
  { key: "pay_per_service", label: "Payment per service", format: fmt.money },
  { key: "payment_amount", label: "Total Medicare payment", format: fmt.money },
] as const;

export function ProviderPage() {
  const { npi = "" } = useParams();
  const profile = useQuery({
    queryKey: ["provider", npi],
    queryFn: () => api<Profile>(`/api/providers/${npi}`),
  });
  const meta = useMeta();

  if (profile.isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-80" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (profile.error || !profile.data) return <ErrorNote error={profile.error} />;
  const p = profile.data;
  const r = p.risk;
  const latest = p.years[p.years.length - 1];
  const statePeers = latest?.state ? p.peers[latest.state] : undefined;
  const nationalPeers = p.peers["ALL"];
  const pctlRows = p.years.map((y) => ({
    year: y.data_year,
    pay_per_bene: pct(y.pay_per_bene_pctl_spec),
    services_per_bene: pct(y.services_per_bene_pctl_spec),
    pay_per_service: pct(y.pay_per_service_pctl_spec),
  }));
  const versions = [...new Set(p.history.map((h) => h.model_version))];
  const historyRows = [...new Set(p.history.map((h) => h.data_year))]
    .sort()
    .map((year) => {
      const row: Record<string, number> = { year };
      for (const h of p.history.filter((x) => x.data_year === year)) row[`v${h.model_version}`] = h.percentile;
      return row;
    });

  return (
    <div className="space-y-5">
      <Link to="/" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-zinc-900">
        <ArrowLeft className="size-4" aria-hidden /> Risk list
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
              {r?.display_name ?? p.npi_label}
              {r?.credentials ? `, ${r.credentials}` : ""}
            </h1>
            {r && <TierBadge tier={r.tier} />}
          </div>
          <p className="mt-1 text-sm text-muted-foreground">
            {p.npi_label} · {r?.specialty ?? latest?.specialty ?? "-"} ·{" "}
            {[r?.city, r?.state ?? latest?.state].filter(Boolean).join(", ")}
            {r?.ruca_class ? ` · ${r.ruca_class.replace("_", " ")}` : ""}
          </p>
        </div>
      </div>

      <Disclaimer />

      {r?.currently_excluded && (
        <div role="note" className="flex items-start gap-2 rounded-md border border-critical/30 bg-critical/5 px-3 py-2 text-sm text-[#a52a2b]">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />
          <p>
            <span className="font-medium">Already excluded.</span> LEIE lists this NPI since {fmt.date(r.excluded_on)} (
            {r.exclusion_type}). There is nothing left to find before the exclusion.
          </p>
        </div>
      )}

      {r ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile label={`Rank in ${r.data_year}`} value={`#${fmt.int(r.rank)}`} hint={`${fmt.top(r.rank, r.n_scored)} of ${fmt.int(r.n_scored)}`} />
          <StatTile
            label="Percentile"
            value={fmt.percentile(r.percentile)}
            hint={r.prior_year_percentile != null ? `${r.data_year - 1}: ${fmt.percentile(r.prior_year_percentile)}` : "no prior scored year"}
          />
          <StatTile label={`Medicare payment ${r.data_year}`} value={fmt.money(r.total_payment_amount)} hint={`${fmt.int(r.total_beneficiaries)} beneficiaries`} />
          <StatTile label="Model" value={`Version ${r.model_version}`} hint={`scored ${fmt.date(r.scored_at)}`} />
        </div>
      ) : (
        <p className="text-sm text-muted-foreground">
          This provider is not in the latest scored year; billing history only.
        </p>
      )}

      {r && meta.data?.ai_features.includes("brief") && <BriefCard npi={p.npi} />}

      {r && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Why the model ranks this provider here</CardTitle>
            <CardDescription>
              The inputs that raised this provider's score the most (SHAP contributions), in plain English. They
              describe billing patterns, not conduct.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {r.reasons.length ? (
              <ol className="space-y-2">
                {r.reasons.map((reason, i) => (
                  <li key={reason.feature} className="flex gap-3 text-sm">
                    <span className="tabular flex size-5 shrink-0 items-center justify-center rounded-full bg-zinc-100 text-xs font-medium">
                      {i + 1}
                    </span>
                    {reason.sentence}
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-sm text-muted-foreground">No input raised this provider's score.</p>
            )}
          </CardContent>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Medicare payment by year</CardTitle>
            <CardDescription>Total Medicare Part B payment for services this provider rendered.</CardDescription>
          </CardHeader>
          <CardContent>
            <SimpleBars data={p.years} x="data_year" y="payment_amount" label="Medicare payment" format={(v) => fmt.moneyCompact(v)} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Percentile among {latest?.specialty ?? "specialty"} peers nationally</CardTitle>
            <CardDescription>50 = the median peer. Higher = more than most peers.</CardDescription>
          </CardHeader>
          <CardContent>
            <PercentileLines
              data={pctlRows}
              x="year"
              series={[
                { key: "pay_per_bene", label: "Payment per beneficiary", short: "Pay / bene" },
                { key: "services_per_bene", label: "Services per beneficiary", short: "Services / bene" },
                { key: "pay_per_service", label: "Payment per service", short: "Pay / service" },
              ]}
            />
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Compared with peers in {latest?.data_year}</CardTitle>
            <CardDescription>
              Peer range from the 25th to the 90th percentile, median marked, this provider as a dot (log scale).{" "}
              {statePeers ? `${fmt.int(statePeers.providers)} peers in ${statePeers.state}` : ""}
              {nationalPeers ? `, ${fmt.int(nationalPeers.providers)} nationally.` : ""}
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {latest &&
              MEASURES.map((m) => (
                <PeerRange
                  key={m.key}
                  label={m.label}
                  value={latest[m.key as keyof ProviderYear] as number | null}
                  peers={statePeers ?? nationalPeers}
                  measure={m.key}
                  format={m.format}
                />
              ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Risk percentile by billing year</CardTitle>
            <CardDescription>
              Each year scored by the model (years it trained on are never scored). Rises before an exclusion are
              what the model looks for.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {historyRows.length ? (
              <PercentileLines
                data={historyRows}
                x="year"
                series={versions.map((v) => ({ key: `v${v}`, label: `Model version ${v}` }))}
                height={200}
              />
            ) : (
              <p className="text-sm text-muted-foreground">No scored years.</p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Billing by year</CardTitle>
          <CardDescription>The figures behind the charts (CMS Medicare Physician & Other Practitioners, by provider).</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                {["Year", "Specialty", "State", "Beneficiaries", "Services", "Medicare payment", "Payment / beneficiary", "Services / beneficiary", "Change vs prior year"].map((h) => (
                  <TableHead key={h} className="text-xs">
                    {h}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {[...p.years].reverse().map((y) => (
                <TableRow key={y.data_year}>
                  <TableCell className="tabular font-medium">{y.data_year}</TableCell>
                  <TableCell>{y.specialty}</TableCell>
                  <TableCell>{y.state}</TableCell>
                  <TableCell className="tabular">{fmt.int(y.benes)}</TableCell>
                  <TableCell className="tabular">{fmt.int(y.services)}</TableCell>
                  <TableCell className="tabular">{fmt.money(y.payment_amount)}</TableCell>
                  <TableCell className="tabular">{fmt.money(y.pay_per_bene)}</TableCell>
                  <TableCell className="tabular">{fmt.num(y.services_per_bene, 1)}</TableCell>
                  <TableCell className="tabular">
                    {y.payment_yoy == null ? "-" : `${y.payment_yoy >= 0 ? "+" : ""}${Math.round(y.payment_yoy * 100)}%`}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}

function pct(v: number | null) {
  return v == null ? null : Math.round(v * 1000) / 10;
}

function PeerRange({
  label,
  value,
  peers,
  measure,
  format,
}: {
  label: string;
  value: number | null;
  peers: PeerGroup | undefined;
  measure: string;
  format: (v: number | null) => string;
}) {
  const q = (k: string) => {
    const v = peers?.[`${measure}_${k}`];
    return typeof v === "number" && v > 0 ? v : null;
  };
  const [p25, p50, p90, p99] = [q("p25"), q("p50"), q("p90"), q("p99")];
  if (!p25 || !p50 || !p90 || !value || value <= 0) {
    return (
      <div className="text-sm">
        <div className="font-medium">{label}</div>
        <div className="text-muted-foreground">{value == null ? "No value" : format(value)} · peer range unavailable</div>
      </div>
    );
  }
  // log scale from a bit under p25 to above max(p99, value)
  const lo = Math.log(p25 / 2);
  const hi = Math.log(Math.max(p99 ?? p90, value) * 1.2);
  const pos = (v: number) => `${((Math.log(v) - lo) / (hi - lo)) * 100}%`;
  const above = value > p90;
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between text-sm">
        <span className="font-medium">{label}</span>
        <span className="tabular text-muted-foreground">
          <span className="font-medium text-zinc-900">{format(value)}</span> · peer median {format(p50)}
        </span>
      </div>
      <div className="relative h-4" role="img" aria-label={`${label}: ${format(value)}; peers 25th-90th percentile ${format(p25)} to ${format(p90)}, median ${format(p50)}`}>
        <div className="absolute top-1.5 h-1 w-full rounded bg-zinc-100" />
        <div className="absolute top-1 h-2 rounded bg-[var(--seq-250)]" style={{ left: pos(p25), width: `calc(${pos(p90)} - ${pos(p25)})` }} />
        <div className="absolute top-0.5 h-3 w-0.5 bg-[var(--seq-600)]" style={{ left: pos(p50) }} />
        <div
          className="absolute top-0 size-4 -translate-x-1/2 rounded-full border-2 border-white shadow"
          style={{ left: pos(value), background: above ? "var(--series-2)" : "var(--series-1)" }}
        />
      </div>
      {above && <div className="mt-0.5 text-xs text-muted-foreground">Above the peers' 90th percentile</div>}
    </div>
  );
}
