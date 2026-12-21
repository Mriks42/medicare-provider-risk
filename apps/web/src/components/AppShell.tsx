import { Activity, BarChart3, Boxes, Info, ListOrdered, LogOut, Menu, MessageSquareText } from "lucide-react";
import { Suspense, useState } from "react";
import { NavLink, Outlet } from "react-router";
import { Brand } from "@/components/Brand";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useAuth } from "@/lib/auth";
import { useMeta } from "@/lib/jobs";
import { cn } from "@/lib/utils";

type Item = { to: string; label: string; icon: typeof ListOrdered; end?: boolean; feature?: string };
const GROUPS: { label: string; items: Item[] }[] = [
  {
    label: "Investigate",
    items: [
      { to: "/", label: "Risk list", icon: ListOrdered, end: true },
      { to: "/peers", label: "Peer explorer", icon: Boxes },
      { to: "/ask", label: "Ask the data", icon: MessageSquareText, feature: "ask" },
    ],
  },
  {
    label: "Model and data",
    items: [
      { to: "/model", label: "Model", icon: BarChart3 },
      { to: "/health", label: "Data health", icon: Activity },
    ],
  },
];

function initials(name: string | undefined) {
  return (name ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { user, logout } = useAuth();
  const meta = useMeta();
  // AI features appear only while a worker that runs them is alive (it holds the AI key).
  const visible = (i: Item) => !i.feature || meta.data?.ai_features.includes(i.feature);
  return (
    <div className="flex h-full flex-col px-3 py-4">
      <Brand subtitle="Investigator console" className="px-2 pb-6" />
      <nav className="flex flex-col gap-5" aria-label="Main">
        {GROUPS.map((g) => (
          <div key={g.label}>
            <div className="px-2 pb-1.5 text-[11px] font-medium tracking-wide text-zinc-400 uppercase">{g.label}</div>
            <div className="flex flex-col gap-0.5">
              {g.items.filter(visible).map(({ to, label, icon: Icon, end }) => (
                <NavLink
                  key={to}
                  to={to}
                  end={end}
                  onClick={onNavigate}
                  className={({ isActive }) =>
                    cn(
                      "group flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm text-zinc-600 transition-colors hover:bg-zinc-100 hover:text-zinc-900",
                      isActive && "bg-zinc-100 font-medium text-zinc-900",
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon
                        className={cn("size-4", isActive ? "text-[var(--series-1)]" : "text-zinc-400 group-hover:text-zinc-600")}
                        aria-hidden
                      />
                      {label}
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          </div>
        ))}
      </nav>

      <div className="mt-auto space-y-3">
        <div className="flex items-start gap-2 rounded-lg bg-zinc-50 px-3 py-2.5 text-xs leading-relaxed text-zinc-500 ring-1 ring-zinc-200/70">
          <Info className="mt-0.5 size-3.5 shrink-0 text-zinc-400" aria-hidden />
          Prioritization for investigators, not a fraud verdict.
        </div>
        <div className="flex items-center gap-2.5 rounded-lg px-2 py-1.5">
          <span
            className="flex size-8 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-xs font-medium text-white"
            aria-hidden
          >
            {initials(user?.name) || "?"}
          </span>
          <span className="min-w-0 flex-1 leading-tight">
            <span className="block truncate text-sm font-medium text-zinc-900">{user?.name}</span>
            <span className="block truncate text-xs text-muted-foreground">{user?.email}</span>
          </span>
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={logout}
                className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900"
                aria-label="Sign out"
              >
                <LogOut className="size-4" aria-hidden />
              </button>
            </TooltipTrigger>
            <TooltipContent>Sign out</TooltipContent>
          </Tooltip>
        </div>
      </div>
    </div>
  );
}

export function AppShell() {
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-64 shrink-0 border-r bg-white md:block">
        {/* the column spans the whole page; its contents stay pinned while the page scrolls */}
        <div className="sticky top-0 h-screen">
          <Sidebar />
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Narrow screens: a top bar with the menu */}
        <header className="flex h-14 items-center justify-between border-b bg-white px-4 md:hidden">
          <Brand />
          <button
            type="button"
            onClick={() => setMenuOpen(true)}
            className="rounded-md p-2 text-zinc-600 hover:bg-zinc-100"
            aria-label="Open menu"
          >
            <Menu className="size-5" aria-hidden />
          </button>
        </header>
        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetContent side="left" className="w-64 p-0">
            <SheetTitle className="sr-only">Menu</SheetTitle>
            <Sidebar onNavigate={() => setMenuOpen(false)} />
          </SheetContent>
        </Sheet>
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-8 sm:py-8">
          <Suspense fallback={<div className="h-96 animate-pulse rounded-xl bg-zinc-100" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
