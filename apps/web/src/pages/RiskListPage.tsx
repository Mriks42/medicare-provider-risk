import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type ColumnDef,
  type SortingState,
  flexRender,
  getCoreRowModel,
  useReactTable,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, Download, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { Disclaimer } from "@/components/Disclaimer";
import { ErrorNote, PageHeader, StatTile } from "@/components/PageHeader";
import { TierBadge } from "@/components/TierBadge";
import { JobsPanel } from "@/components/JobsPanel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, qs, type Job, type Meta, type Page, type RiskRow } from "@/lib/api";
import { fmt } from "@/lib/format";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 50;
const ALL = "__all";
const SORTABLE = new Set(["rank", "payment", "name", "specialty", "state"]);

function useDebounced<T>(value: T, ms = 300) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function RiskListPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const state = params.get("state") ?? "";
  const specialty = params.get("specialty") ?? "";
  const tier = params.get("tier") ?? "";
  const excluded = params.get("excluded") ?? "";
  const page = Number(params.get("page") ?? "1");
  const sort = params.get("sort") ?? "rank";
  const order = (params.get("order") ?? "asc") as "asc" | "desc";
  const [search, setSearch] = useState(params.get("q") ?? "");
  const q = useDebounced(search);
  const [jobsOpen, setJobsOpen] = useState(false);

  function update(next: Record<string, string>) {
    const p = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) {
      if (v && v !== ALL) p.set(k, v);
      else p.delete(k);
    }
    if (!("page" in next)) p.delete("page");
    setParams(p, { replace: true });
  }

  useEffect(() => {
    if ((params.get("q") ?? "") !== q) update({ q });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const meta = useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta"), staleTime: 300_000 });
  const filters = { state, specialty, tier, q, excluded };
  const list = useQuery({
    queryKey: ["providers", filters, page, sort, order],
    queryFn: () =>
      api<Page<RiskRow>>(`/api/providers${qs({ ...filters, page, page_size: PAGE_SIZE, sort, order })}`),
    placeholderData: keepPreviousData,
  });

  const exportJob = useMutation({
    mutationFn: () =>
      api<Job>("/api/jobs/exports", {
        method: "POST",
        body: JSON.stringify({
          state: state || null,
          specialty: specialty || null,
          tier: tier || null,
          q: q || null,
          excluded: excluded === "" ? null : excluded === "true",
          limit: 5000,
        }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      setJobsOpen(true);
    },
  });

  const sorting: SortingState = [{ id: sort, desc: order === "desc" }];
  const columns = useMemo<ColumnDef<RiskRow>[]>(
    () => [
      {
        id: "rank",
        header: "Rank",
        cell: ({ row }) => {
          const r = row.original;
          const prior =
            r.prior_year_percentile != null ? `Last year: ${fmt.percentile(r.prior_year_percentile)} percentile` : "No prior scored year";
          return (
            <span className="tabular whitespace-nowrap" title={prior}>
              <span className="font-semibold text-zinc-900">{fmt.int(r.rank)}</span>
              <span className="ml-1.5 text-xs text-muted-foreground">{fmt.top(r.rank, r.n_scored)}</span>
            </span>
          );
        },
      },
      {
        id: "name",
        header: "Provider",
        cell: ({ row }) => {
          const r = row.original;
          const name = `${r.display_name ?? r.npi_label}${r.credentials ? `, ${r.credentials}` : ""}`;
          return (
            <Link
              to={`/providers/${r.npi}`}
              className="block max-w-56 truncate font-medium text-zinc-900 hover:underline"
              title={`${name} · ${r.npi_label}`}
              onClick={(e) => e.stopPropagation()}
            >
              {name}
            </Link>
          );
        },
      },
      {
        id: "specialty",
        header: "Specialty",
        cell: ({ row }) => (
          <span className="block max-w-44 truncate" title={row.original.specialty ?? undefined}>
            {row.original.specialty ?? "-"}
          </span>
        ),
      },
      {
        id: "state",
        header: "State",
        cell: ({ row }) => <span className="tabular">{row.original.state ?? "-"}</span>,
      },
      {
        id: "tier",
        header: "Tier",
        enableSorting: false,
        cell: ({ row }) => (
          <div className="flex items-center gap-1.5">
            <TierBadge tier={row.original.tier} />
            {row.original.currently_excluded && (
              <span
                className="rounded border px-1 py-px text-[11px] text-muted-foreground"
                title={`Already on the OIG exclusion list since ${fmt.date(row.original.excluded_on)}`}
              >
                Excluded
              </span>
            )}
          </div>
        ),
      },
      {
        id: "reason",
        header: "Top reason",
        enableSorting: false,
        cell: ({ row }) => (
          <span className="block max-w-[26rem] min-w-48 truncate text-zinc-700" title={row.original.top_reason ?? undefined}>
            {row.original.top_reason ?? "-"}
          </span>
        ),
      },
      {
        id: "payment",
        header: "Medicare payment",
        cell: ({ row }) => <span className="tabular">{fmt.money(row.original.total_payment_amount)}</span>,
      },
    ],
    [],
  );

  const table = useReactTable({
    data: list.data?.items ?? [],
    columns,
    getCoreRowModel: getCoreRowModel(),
    manualSorting: true,
    manualPagination: true,
    state: { sorting },
  });

  function toggleSort(id: string) {
    if (!SORTABLE.has(id)) return;
    const nextOrder = sort === id ? (order === "asc" ? "desc" : "asc") : id === "payment" ? "desc" : "asc";
    update({ sort: id, order: nextOrder });
  }

  const total = list.data?.total ?? 0;
  const from = total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const to = Math.min(page * PAGE_SIZE, total);
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-5">
      <PageHeader
        title="Risk list"
        description={
          meta.data
            ? `${fmt.int(meta.data.n_scored)} providers billing Medicare Part B in ${meta.data.data_year}, ranked by model version ${meta.data.model_version}. High = top 1%, elevated = next 4%.`
            : "Providers ranked by the model"
        }
        actions={
          <>
            <Button variant="outline" size="sm" onClick={() => setJobsOpen(true)}>
              Exports
            </Button>
            <Button size="sm" onClick={() => exportJob.mutate()} disabled={exportJob.isPending || total === 0}>
              <Download className="size-4" aria-hidden />
              Export CSV
            </Button>
          </>
        }
      />
      <Disclaimer />

      {meta.data && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatTile label="Providers scored" value={fmt.int(meta.data.n_scored)} hint={`billing year ${meta.data.data_year}`} />
          <StatTile label="High tier" value={fmt.int(meta.data.tier_high)} hint="top 1% by rank" />
          <StatTile label="Elevated tier" value={fmt.int(meta.data.tier_elevated)} hint="the next 4%" />
          <StatTile label="Model" value={`Version ${meta.data.model_version}`} hint={`scored ${fmt.date(meta.data.scored_at)}`} />
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-72">
          <Search className="pointer-events-none absolute top-2.5 left-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input
            aria-label="Search by name or NPI"
            placeholder="Search name or NPI"
            className="pl-8"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <FilterSelect
          label="State"
          allLabel="All states"
          value={state}
          onChange={(v) => update({ state: v })}
          options={(meta.data?.states ?? []).map((s) => ({ value: s, label: s }))}
          width="w-28"
        />
        <FilterSelect
          label="Specialty"
          allLabel="All specialties"
          value={specialty}
          onChange={(v) => update({ specialty: v })}
          options={(meta.data?.specialties ?? []).map((s) => ({ value: s.specialty, label: s.specialty }))}
          width="w-64"
        />
        <FilterSelect
          label="Tier"
          allLabel="All tiers"
          value={tier}
          onChange={(v) => update({ tier: v })}
          options={[
            { value: "high", label: "High" },
            { value: "elevated", label: "Elevated" },
            { value: "low", label: "Low" },
          ]}
          width="w-32"
        />
        <FilterSelect
          label="LEIE status"
          allLabel="Any LEIE status"
          value={excluded}
          onChange={(v) => update({ excluded: v })}
          options={[
            { value: "false", label: "Not excluded" },
            { value: "true", label: "Already excluded" },
          ]}
          width="w-40"
        />
        {(state || specialty || tier || excluded || q) && (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setSearch("");
              setParams(new URLSearchParams(), { replace: true });
            }}
          >
            Clear
          </Button>
        )}
      </div>

      {list.error ? (
        <ErrorNote error={list.error} />
      ) : (
        <div className="overflow-hidden rounded-xl border bg-card shadow-xs">
          <Table className="text-[13px]">
            <TableHeader className="bg-zinc-50/80">
              {table.getHeaderGroups().map((hg) => (
                <TableRow key={hg.id} className="hover:bg-transparent">
                  {hg.headers.map((h) => {
                    const sortable = SORTABLE.has(h.column.id);
                    const active = sort === h.column.id;
                    return (
                      <TableHead key={h.id} className="h-9 text-xs font-medium text-muted-foreground">
                        {sortable ? (
                          <button
                            type="button"
                            className="inline-flex items-center gap-1 hover:text-zinc-900"
                            onClick={() => toggleSort(h.column.id)}
                            aria-label={`Sort by ${String(h.column.columnDef.header)}`}
                          >
                            {flexRender(h.column.columnDef.header, h.getContext())}
                            {active ? (
                              order === "asc" ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />
                            ) : (
                              <ArrowUpDown className="size-3 opacity-40" />
                            )}
                          </button>
                        ) : (
                          flexRender(h.column.columnDef.header, h.getContext())
                        )}
                      </TableHead>
                    );
                  })}
                </TableRow>
              ))}
            </TableHeader>
            <TableBody>
              {list.isLoading
                ? Array.from({ length: 8 }).map((_, i) => (
                    <TableRow key={i}>
                      {columns.map((_c, j) => (
                        <TableCell key={j}>
                          <Skeleton className="h-4 w-full" />
                        </TableCell>
                      ))}
                    </TableRow>
                  ))
                : table.getRowModel().rows.map((row) => (
                    <TableRow
                      key={row.id}
                      className={cn("cursor-pointer", list.isFetching && "opacity-70")}
                      onClick={() => navigate(`/providers/${row.original.npi}`)}
                    >
                      {row.getVisibleCells().map((cell) => (
                        <TableCell key={cell.id} className="py-2.5 align-top">
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
              {!list.isLoading && total === 0 && (
                <TableRow>
                  <TableCell colSpan={columns.length} className="py-10 text-center text-sm text-muted-foreground">
                    No providers match these filters.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
          <div className="flex items-center justify-between border-t px-4 py-2 text-sm text-muted-foreground">
            <span className="tabular">
              {fmt.int(from)}-{fmt.int(to)} of {fmt.int(total)}
            </span>
            <div className="flex items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                disabled={page <= 1}
                onClick={() => update({ page: String(page - 1) })}
                aria-label="Previous page"
              >
                <ChevronLeft className="size-4" />
              </Button>
              <span className="tabular px-2">
                Page {fmt.int(page)} of {fmt.int(pages)}
              </span>
              <Button
                variant="ghost"
                size="sm"
                disabled={page >= pages}
                onClick={() => update({ page: String(page + 1) })}
                aria-label="Next page"
              >
                <ChevronRight className="size-4" />
              </Button>
            </div>
          </div>
        </div>
      )}
      <JobsPanel open={jobsOpen} onOpenChange={setJobsOpen} />
    </div>
  );
}

function FilterSelect({
  label,
  allLabel,
  value,
  onChange,
  options,
  width,
}: {
  label: string;
  allLabel: string;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  width: string;
}) {
  return (
    <Select value={value || ALL} onValueChange={onChange}>
      <SelectTrigger className={cn("h-9", width)} aria-label={label}>
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent className="max-h-80">
        <SelectItem value={ALL}>{allLabel}</SelectItem>
        {options.map((o) => (
          <SelectItem key={o.value} value={o.value}>
            {o.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
