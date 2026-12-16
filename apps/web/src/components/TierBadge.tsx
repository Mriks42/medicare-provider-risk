import type { Tier } from "@/lib/api";
import { cn } from "@/lib/utils";

// Status colors are reserved for state and always ship with the text label (never color alone).
const STYLES: Record<Tier, { label: string; dot: string; chip: string }> = {
  high: { label: "High", dot: "bg-critical", chip: "border-critical/30 bg-critical/8 text-[#a52a2b]" },
  elevated: { label: "Elevated", dot: "bg-serious", chip: "border-serious/40 bg-serious/10 text-[#9a4a1f]" },
  low: { label: "Low", dot: "bg-zinc-300", chip: "border-zinc-200 bg-zinc-50 text-zinc-600" },
};

export function TierBadge({ tier, className }: { tier: Tier | null | undefined; className?: string }) {
  if (!tier) return <span className="text-muted-foreground">-</span>;
  const s = STYLES[tier];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        s.chip,
        className,
      )}
    >
      <span className={cn("size-1.5 rounded-full", s.dot)} aria-hidden />
      {s.label}
    </span>
  );
}
