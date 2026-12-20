import { Activity, BarChart3, Boxes, ListOrdered, LogOut, MessageSquareText, ShieldCheck } from "lucide-react";
import { Suspense } from "react";
import { NavLink, Outlet } from "react-router";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAuth } from "@/lib/auth";
import { useMeta } from "@/lib/jobs";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "/", label: "Risk list", icon: ListOrdered, end: true },
  { to: "/peers", label: "Peer explorer", icon: Boxes },
  { to: "/ask", label: "Ask the data", icon: MessageSquareText, feature: "ask" },
  { to: "/model", label: "Model", icon: BarChart3 },
  { to: "/health", label: "Data health", icon: Activity },
];

export function AppShell() {
  const { user, logout } = useAuth();
  const meta = useMeta();
  // AI features appear only while a worker that runs them is alive (it holds the AI key).
  const nav = NAV.filter((n) => !n.feature || meta.data?.ai_features.includes(n.feature));
  return (
    <div className="flex min-h-screen">
      <div className="hidden w-56 shrink-0 border-r bg-sidebar md:block">
      <aside className="sticky top-0 flex h-screen flex-col px-3 py-4">
        <div className="flex items-center gap-2 px-2 pb-6">
          <ShieldCheck className="size-5 text-[var(--series-1)]" aria-hidden />
          <span className="text-sm font-semibold tracking-tight">Medicare Provider Risk</span>
        </div>
        <nav className="flex flex-col gap-0.5" aria-label="Main">
          {nav.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm text-zinc-600 hover:bg-zinc-200/60 hover:text-zinc-900",
                  isActive && "bg-white font-medium text-zinc-900 shadow-sm ring-1 ring-zinc-200",
                )
              }
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-auto px-2 text-xs leading-relaxed text-muted-foreground">
          Prioritization for investigators, not a fraud verdict.
        </div>
      </aside>
      </div>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 items-center justify-end border-b bg-background/80 px-6 backdrop-blur">
          <DropdownMenu>
            <DropdownMenuTrigger className="rounded-md px-2 py-1 text-sm text-zinc-700 hover:bg-zinc-100">
              {user?.name}
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel className="font-normal">
                <div className="text-sm font-medium">{user?.name}</div>
                <div className="text-xs text-muted-foreground">{user?.email}</div>
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={logout}>
                <LogOut className="size-4" aria-hidden /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-6 py-6">
          <Suspense fallback={<div className="h-96 animate-pulse rounded-lg bg-zinc-100" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
