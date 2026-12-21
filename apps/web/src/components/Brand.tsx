import { ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";

/** The product mark: a shield on a blue tile, with the name (and an optional line under it). */
export function Brand({ subtitle, inverted = false, className }: { subtitle?: string; inverted?: boolean; className?: string }) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <span
        className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-[#2f86ec] to-[#1757ac] shadow-sm ring-1 ring-black/5"
        aria-hidden
      >
        <ShieldCheck className="size-[18px] text-white" strokeWidth={2.25} />
      </span>
      <span className="min-w-0 leading-tight">
        <span className={cn("block text-sm font-semibold tracking-tight", inverted ? "text-white" : "text-zinc-900")}>
          Medicare Provider Risk
        </span>
        {subtitle && (
          <span className={cn("block text-xs", inverted ? "text-zinc-400" : "text-muted-foreground")}>{subtitle}</span>
        )}
      </span>
    </div>
  );
}
