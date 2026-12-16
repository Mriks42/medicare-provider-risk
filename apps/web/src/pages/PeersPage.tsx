import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ErrorNote, PageHeader, StatTile } from "@/components/PageHeader";
import { TierBadge } from "@/components/TierBadge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, qs, type Distribution, type Measure, type Meta, type PeerGroup } from "@/lib/api";
import { fmt } from "@/lib/format";

const MEASURES: { value: Measure; label: string; format: (v: number | null) => string }[] = [
  { value: "pay_per_bene", label: "Payment per beneficiary", format: fmt.money },
  { value: "services_per_bene", label: "Services per beneficiary", format: (v) => fmt.num(v, 1) },
  { value: "pay_per_service", label: "Payment per service", format: fmt.money },
  { value: "payment_amount", label: "Total Medicare payment", format: fmt.money },
];

export function PeersPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const specialty = params.get("specialty") ?? "Internal Medicine";
  const state = params.get("state") ?? "ALL";
  const measure = (params.get("measure") ?? "pay_per_bene") as Measure;
  const m = MEASURES.find((x) => x.value === measure) ?? MEASURES[0];

  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    p.set(k, v);
    if (k === "specialty") p.set("state", "ALL");
    setParams(p, { replace: true });
  };

  const meta = useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta"), staleTime: 300_000 });
  const groups = useQuery({
    queryKey: ["peer-groups", specialty],
    queryFn: () => api<PeerGroup[]>(`/api/peers/groups${qs({ specialty })}`),
  });
  const dist = useQuery({
    queryKey: ["peer-dist", specialty, state, measure],
    queryFn: () => api<Distribution>(`/api/peers/distribution${qs({ specialty, state, measure })}`),
  });

  const bins = (dist.data?.histogram ?? []).map((b) => ({
    ...b,
    label: m.format(Math.sqrt(b.bin_start * b.bin_end)),
  }));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Peer explorer"
        description="How one billing measure is spread across a specialty, in one state or nationally, and who sits at the far end. Latest scored year."
      />
      <div className="flex flex-wrap gap-2">
        <Select value={specialty} onValueChange={(v) => set("specialty", v)}>
          <SelectTrigger className="h-9 w-72" aria-label="Specialty">
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-h-80">
            {(meta.data?.specialties ?? []).map((s) => (
              <SelectItem key={s.specialty} value={s.specialty}>
                {s.specialty} ({fmt.int(s.providers)})
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={state} onValueChange={(v) => set("state", v)}>
          <SelectTrigger className="h-9 w-44" aria-label="State">
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-h-80">
            {(groups.data ?? []).map((g) => (
              <SelectItem key={g.state} value={g.state}>
                {g.state === "ALL" ? "All states" : g.state} ({fmt.int(g.providers)})
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={measure} onValueChange={(v) => set("measure", v)}>
          <SelectTrigger className="h-9 w-64" aria-label="Measure">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {MEASURES.map((x) => (
              <SelectItem key={x.value} value={x.value}>
                {x.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {dist.error ? (
        <ErrorNote error={dist.error} />
      ) : !dist.data ? (
        <Skeleton className="h-80 w-full" />
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile label="Providers in the group" value={fmt.int(dist.data.providers)} hint={`${dist.data.specialty}, ${state === "ALL" ? "all states" : state}, ${dist.data.data_year}`} />
            <StatTile label="Median" value={m.format(dist.data.quantiles.p50)} hint={`middle half ${m.format(dist.data.quantiles.p25)} to ${m.format(dist.data.quantiles.p75)}`} />
            <StatTile label="90th / 99th percentile" value={m.format(dist.data.quantiles.p90)} hint={`99th: ${m.format(dist.data.quantiles.p99)}`} />
            <StatTile
              label="High or elevated risk"
              value={fmt.int(dist.data.tier_high + dist.data.tier_elevated)}
              hint={`${fmt.int(dist.data.tier_high)} high, ${fmt.int(dist.data.tier_elevated)} elevated`}
            />
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Distribution of {m.label.toLowerCase()}</CardTitle>
              <CardDescription>Providers per range (log-scaled ranges, since billing is heavily skewed). Hover a bar for its range and risk tiers.</CardDescription>
            </CardHeader>
            <CardContent>
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={bins} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap={2}>
                  <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
                  <XAxis
                    dataKey="label"
                    stroke="var(--chart-axis)"
                    tickLine={false}
                    tick={{ fill: "var(--chart-ink-secondary)", fontSize: 11 }}
                    interval="preserveStartEnd"
                    minTickGap={40}
                  />
                  <YAxis stroke="var(--chart-axis)" axisLine={false} tickLine={false} tick={{ fill: "var(--chart-ink-secondary)", fontSize: 11 }} width={56} tickFormatter={(v) => fmt.int(Number(v))} />
                  <Tooltip
                    cursor={{ fill: "rgba(0,0,0,0.04)" }}
                    content={({ active, payload }) => {
                      if (!active || !payload?.length) return null;
                      const b = payload[0].payload as (typeof bins)[number];
                      return (
                        <div className="rounded-md border bg-white px-3 py-2 text-xs shadow-md">
                          <div className="mb-1 font-medium">
                            {m.format(b.bin_start)} to {m.format(b.bin_end)}
                          </div>
                          <div className="tabular text-[var(--chart-ink-secondary)]">
                            {fmt.int(b.providers)} providers · {fmt.int(b.high)} high · {fmt.int(b.elevated)} elevated
                          </div>
                        </div>
                      );
                    }}
                  />
                  <Bar dataKey="providers" fill="var(--series-1)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Highest {m.label.toLowerCase()} in the group</CardTitle>
              <CardDescription>
                The 25 providers at the top of this measure, with their risk rank. An extreme value alone is not a
                finding: some specialties and patient mixes legitimately bill more.
              </CardDescription>
            </CardHeader>
            <CardContent className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    {["Provider", m.label, "z-score in state", "Risk tier", "Risk rank"].map((h) => (
                      <TableHead key={h} className="text-xs">
                        {h}
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {dist.data.outliers.map((o) => (
                    <TableRow key={o.npi} className="cursor-pointer" onClick={() => navigate(`/providers/${o.npi}`)}>
                      <TableCell>
                        <div className="font-medium">{o.display_name ?? o.npi_label}</div>
                        <div className="tabular text-xs text-muted-foreground">{o.npi_label}</div>
                      </TableCell>
                      <TableCell className="tabular">{m.format(o.value)}</TableCell>
                      <TableCell className="tabular">{o.z == null ? "-" : `${o.z >= 0 ? "+" : ""}${o.z.toFixed(1)}`}</TableCell>
                      <TableCell>
                        <TierBadge tier={o.tier} />
                      </TableCell>
                      <TableCell className="tabular">
                        #{fmt.int(o.rank)} <span className="text-xs text-muted-foreground">({fmt.top(o.rank, o.n_scored)})</span>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
