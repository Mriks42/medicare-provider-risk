// Charts follow the dataviz reference palette and mark specs: one axis per chart, thin marks,
// 4px rounded bar ends on the baseline, 2px lines, >=8px markers with a surface ring, recessive
// grid, hover tooltips, text in text inks (never the series color), a legend for >= 2 series
// plus direct end labels for <= 4.
import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)"] as const;
const AXIS = { stroke: "var(--chart-axis)", tick: { fill: "var(--chart-ink-secondary)", fontSize: 11 }, tickLine: false };
const GRID = { stroke: "var(--chart-grid)", strokeDasharray: "", vertical: false };

function TooltipBox({ title, rows }: { title: ReactNode; rows: { label: string; value: string; color?: string }[] }) {
  return (
    <div className="rounded-md border bg-white px-3 py-2 text-xs shadow-md">
      <div className="mb-1 font-medium text-[var(--chart-ink)]">{title}</div>
      {rows.map((r) => (
        <div key={r.label} className="flex items-center gap-2 text-[var(--chart-ink-secondary)]">
          {r.color && <span className="size-2 rounded-full" style={{ background: r.color }} aria-hidden />}
          <span>{r.label}</span>
          <span className="tabular ml-auto pl-3 font-medium text-[var(--chart-ink)]">{r.value}</span>
        </div>
      ))}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  if (items.length < 2) return null;
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--chart-ink-secondary)]">
      {items.map((i) => (
        <li key={i.label} className="flex items-center gap-1.5">
          <span className="h-0.5 w-3 rounded" style={{ background: i.color }} aria-hidden />
          {i.label}
        </li>
      ))}
    </ul>
  );
}

/** One series of bars over categories (e.g. payment per year). */
type Row = Record<string, unknown>;

export function SimpleBars({
  data,
  x,
  y,
  label,
  format,
  height = 200,
  highlight,
}: {
  data: readonly object[];
  x: string;
  y: string;
  label: string;
  format: (v: number) => string;
  height?: number;
  highlight?: (row: Row) => boolean;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data as Row[]} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap="28%">
        <CartesianGrid {...GRID} />
        <XAxis dataKey={x} {...AXIS} />
        <YAxis {...AXIS} axisLine={false} width={56} tickFormatter={(v) => format(Number(v))} />
        <Tooltip
          cursor={{ fill: "rgba(0,0,0,0.04)" }}
          content={({ active, payload }) =>
            active && payload?.length ? (
              <TooltipBox
                title={String(payload[0].payload[x])}
                rows={[{ label, value: format(Number(payload[0].value)) }]}
              />
            ) : null
          }
        />
        <Bar
          dataKey={y}
          fill="var(--series-1)"
          radius={[4, 4, 0, 0]}
          maxBarSize={36}
          isAnimationActive={false}
          shape={(props: unknown) => {
            const p = props as { x: number; y: number; width: number; height: number; payload: Row };
            const fill = highlight && !highlight(p.payload) ? "var(--seq-250)" : "var(--series-1)";
            const r = Math.min(4, p.height / 2, p.width / 2);
            if (p.height <= 0) return <g />;
            return (
              <path
                d={`M${p.x},${p.y + p.height} V${p.y + r} Q${p.x},${p.y} ${p.x + r},${p.y} H${p.x + p.width - r} Q${p.x + p.width},${p.y} ${p.x + p.width},${p.y + r} V${p.y + p.height} Z`}
                fill={fill}
              />
            );
          }}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Up to three lines on one 0-100 scale, legend + direct labels at the line ends. */
export function PercentileLines({
  data,
  x,
  series,
  height = 220,
  yLabel = "Percentile",
}: {
  data: readonly object[];
  x: string;
  series: { key: string; label: string; short?: string }[];
  height?: number;
  yLabel?: string;
}) {
  const last = data[data.length - 1] as Row | undefined;
  // Direct end labels, nudged apart when the line ends sit close (>= 13 px between labels).
  const plotHeight = height - 8 - 30;
  const ends = series
    .map((s) => ({ key: s.key, v: last?.[s.key] as number | null | undefined }))
    .filter((e): e is { key: string; v: number } => e.v != null)
    .map((e) => ({ key: e.key, y: (1 - e.v / 100) * plotHeight }))
    .sort((a, b) => a.y - b.y);
  const offset: Record<string, number> = {};
  let prev = -Infinity;
  for (const e of ends) {
    const y = Math.max(e.y, prev + 13);
    offset[e.key] = y - e.y;
    prev = y;
  }
  return (
    <div className="space-y-2">
      <Legend items={series.map((s, i) => ({ label: s.label, color: SERIES[i] }))} />
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data as Row[]} margin={{ top: 8, right: series.length > 1 ? 96 : 16, bottom: 0, left: 0 }}>
          <CartesianGrid {...GRID} />
          <XAxis dataKey={x} {...AXIS} padding={{ left: 12, right: 12 }} />
          <YAxis {...AXIS} axisLine={false} width={40} domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} />
          <ReferenceLine y={50} stroke="var(--chart-axis)" strokeDasharray="3 3" />
          <Tooltip
            cursor={{ stroke: "var(--chart-axis)" }}
            content={({ active, payload, label }) =>
              active && payload?.length ? (
                <TooltipBox
                  title={String(label)}
                  rows={payload.map((p, i) => ({
                    label: series.find((s) => s.key === p.dataKey)?.label ?? String(p.dataKey),
                    value: p.value == null ? "-" : `${Number(p.value).toFixed(0)}`,
                    color: SERIES[series.findIndex((s) => s.key === p.dataKey)] ?? SERIES[i],
                  }))}
                />
              ) : null
            }
          />
          {series.map((s, i) => (
            <Line
              key={s.key}
              dataKey={s.key}
              name={s.label}
              stroke={SERIES[i]}
              strokeWidth={2}
              dot={{ r: 4, strokeWidth: 2, stroke: "var(--chart-surface)", fill: SERIES[i] }}
              activeDot={{ r: 5, strokeWidth: 2, stroke: "var(--chart-surface)" }}
              connectNulls
              isAnimationActive={false}
            >
              {series.length > 1 && last?.[s.key] != null && (
                <LabelList
                  dataKey={s.key}
                  content={(props) => {
                    const { x: lx, y: ly, index } = props as { x: number; y: number; index: number };
                    if (index !== data.length - 1) return null;
                    return (
                      <text x={lx + 10} y={ly + 4 + (offset[s.key] ?? 0)} fontSize={11} fill="var(--chart-ink-secondary)">
                        {s.short ?? s.label}
                      </text>
                    );
                  }}
                />
              )}
            </Line>
          ))}
        </LineChart>
      </ResponsiveContainer>
      <span className="sr-only">{yLabel}</span>
    </div>
  );
}

/** Horizontal histogram-like bars (one series), e.g. PSI per feature, with threshold lines. */
export function HorizontalBars({
  data,
  format,
  thresholds = [],
  height,
}: {
  data: { label: string; value: number }[];
  format: (v: number) => string;
  thresholds?: { value: number; label: string }[];
  height?: number;
}) {
  return (
    <ResponsiveContainer width="100%" height={height ?? Math.max(120, data.length * 26 + 30)}>
      <BarChart data={data} layout="vertical" margin={{ top: 4, right: 40, bottom: 0, left: 8 }} barCategoryGap="24%">
        <CartesianGrid {...GRID} horizontal={false} vertical />
        <XAxis type="number" {...AXIS} tickFormatter={(v) => format(Number(v))} />
        <YAxis
          type="category"
          dataKey="label"
          {...AXIS}
          axisLine={false}
          width={Math.min(220, Math.max(36, Math.max(...data.map((d) => d.label.length)) * 6.5 + 12))}
          interval={0}
        />
        {thresholds.map((t) => (
          <ReferenceLine
            key={t.value}
            x={t.value}
            stroke="var(--chart-axis)"
            strokeDasharray="3 3"
            label={{ value: t.label, position: "top", fontSize: 10, fill: "var(--chart-ink-secondary)" }}
          />
        ))}
        <Tooltip
          cursor={{ fill: "rgba(0,0,0,0.04)" }}
          content={({ active, payload }) =>
            active && payload?.length ? (
              <TooltipBox title={String(payload[0].payload.label)} rows={[{ label: "Value", value: format(Number(payload[0].value)) }]} />
            ) : null
          }
        />
        <Bar dataKey="value" fill="var(--series-1)" radius={[0, 4, 4, 0]} maxBarSize={16} isAnimationActive={false}>
          <LabelList
            dataKey="value"
            position="right"
            formatter={(v: unknown) => format(Number(v))}
            style={{ fontSize: 11, fill: "var(--chart-ink-secondary)" }}
          />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Up to three series over years on a free scale ("Ask the data" trends). */
export function ValueLines({
  data,
  x,
  series,
  format,
  height = 220,
}: {
  data: readonly object[];
  x: string;
  series: { key: string; label: string }[];
  format: (v: number) => string;
  height?: number;
}) {
  return (
    <div className="space-y-2">
      <Legend items={series.map((s, i) => ({ label: s.label, color: SERIES[i] }))} />
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data as Row[]} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <CartesianGrid {...GRID} />
          <XAxis dataKey={x} {...AXIS} padding={{ left: 12, right: 12 }} />
          <YAxis {...AXIS} axisLine={false} width={64} tickFormatter={(v) => format(Number(v))} />
          <Tooltip
            cursor={{ stroke: "var(--chart-axis)" }}
            content={({ active, payload, label }) =>
              active && payload?.length ? (
                <TooltipBox
                  title={String(label)}
                  rows={payload.map((p) => {
                    const i = series.findIndex((s) => s.key === p.dataKey);
                    return {
                      label: series[i]?.label ?? String(p.dataKey),
                      value: p.value == null ? "-" : format(Number(p.value)),
                      color: SERIES[i],
                    };
                  })}
                />
              ) : null
            }
          />
          {series.map((s, i) => (
            <Line
              key={s.key}
              dataKey={s.key}
              name={s.label}
              stroke={SERIES[i]}
              strokeWidth={2}
              dot={{ r: 4, strokeWidth: 2, stroke: "var(--chart-surface)", fill: SERIES[i] }}
              activeDot={{ r: 5, strokeWidth: 2, stroke: "var(--chart-surface)" }}
              connectNulls
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
