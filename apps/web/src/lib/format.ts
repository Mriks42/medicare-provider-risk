const usd0 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const usd2 = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const int = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

export const fmt = {
  money: (v: number | null | undefined) => (v == null ? "-" : Math.abs(v) < 10 ? usd2.format(v) : usd0.format(v)),
  moneyCompact: (v: number | null | undefined) => (v == null ? "-" : `$${compact.format(v)}`),
  int: (v: number | null | undefined) => (v == null ? "-" : int.format(v)),
  compact: (v: number | null | undefined) => (v == null ? "-" : compact.format(v)),
  num: (v: number | null | undefined, digits = 1) =>
    v == null ? "-" : v.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits }),
  /** 0-100 percentile -> "99.7th" */
  percentile: (v: number | null | undefined) => (v == null ? "-" : `${ordinal(v)}`),
  /** 0-1 share -> "37%" */
  share: (v: number | null | undefined) => (v == null ? "-" : `${Math.round(v * 100)}%`),
  /** rank among n -> "top 0.08%" */
  top: (rank: number, n: number) => {
    const p = (rank / n) * 100;
    if (p < 0.01) return "top 0.01%";
    return `top ${p < 0.1 ? p.toFixed(2) : p < 1 ? p.toFixed(1) : Math.round(p)}%`;
  },
  /** a small share as "1 in 20,300" */
  oneIn: (share: number) => (share > 0 ? `1 in ${int.format(Math.round(1 / share / 100) * 100)}` : "-"),
  date: (v: string | null | undefined) =>
    v ? new Date(v).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" }) : "-",
  dateTime: (v: string | null | undefined) =>
    v
      ? new Date(v).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })
      : "-",
  duration: (seconds: number | null | undefined) => {
    if (seconds == null) return "-";
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const m = seconds / 60;
    return m < 60 ? `${m.toFixed(1)} min` : `${(m / 60).toFixed(1)} h`;
  },
};

export function ordinal(v: number) {
  const n = v >= 99.95 ? 100 : v >= 10 ? Math.floor(v) : Math.floor(v * 10) / 10;
  if (!Number.isInteger(n)) return `${n}th`;
  const mod100 = n % 100;
  const suffix = mod100 >= 11 && mod100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${suffix}`;
}

export function sentenceCase(s: string) {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}
