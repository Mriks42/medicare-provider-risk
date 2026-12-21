import { BarChart3, FileCheck2, Info, MessageSquareText } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router";
import { Brand } from "@/components/Brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/lib/auth";

const FEATURES = [
  {
    icon: BarChart3,
    title: "A ranked list, refreshed monthly",
    text: "Every Medicare Part B provider, scored against peers in the same specialty and state.",
  },
  {
    icon: FileCheck2,
    title: "Briefs checked against the data",
    text: "AI-written summaries where every number and every OIG quote is verified before you see it.",
  },
  {
    icon: MessageSquareText,
    title: "Ask the data",
    text: "Plain-English questions, answered with read-only SQL you can inspect.",
  },
];

export function LoginPage() {
  const { user, login } = useAuth();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const from = (location.state as { from?: string } | null)?.from ?? "/";

  if (user) return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch {
      setError("Wrong email or password.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen bg-white lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      {/* Brand panel (large screens) */}
      <aside className="relative hidden overflow-hidden bg-zinc-950 px-12 py-10 text-white lg:flex lg:flex-col">
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.35]"
          style={{
            backgroundImage:
              "radial-gradient(60rem 40rem at 15% -10%, rgba(47,134,236,0.45), transparent 60%), radial-gradient(40rem 30rem at 110% 110%, rgba(23,87,172,0.5), transparent 60%)",
          }}
          aria-hidden
        />
        <div
          className="pointer-events-none absolute inset-0 opacity-[0.04]"
          style={{
            backgroundImage:
              "linear-gradient(to right, white 1px, transparent 1px), linear-gradient(to bottom, white 1px, transparent 1px)",
            backgroundSize: "44px 44px",
          }}
          aria-hidden
        />
        <Brand inverted subtitle="Investigator console" className="relative" />

        <div className="relative my-auto max-w-md py-12">
          <p className="text-sm font-medium text-[#7fb6f5]">Medicare Part B · OIG exclusions</p>
          <h2 className="mt-3 text-3xl leading-tight font-semibold tracking-tight">
            Find the billing that deserves a closer look.
          </h2>
          <p className="mt-4 text-[15px] leading-relaxed text-zinc-400">
            A model trained on providers later excluded for fraud ranks billing patterns, and explains each rank in
            plain English.
          </p>
          <ul className="mt-10 space-y-6">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-4">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-white/[0.06] ring-1 ring-white/10">
                  <Icon className="size-[18px] text-[#7fb6f5]" aria-hidden />
                </span>
                <span>
                  <span className="block text-sm font-medium text-white">{title}</span>
                  <span className="mt-0.5 block text-sm leading-relaxed text-zinc-400">{text}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative flex items-start gap-2 text-xs leading-relaxed text-zinc-400">
          <Info className="mt-px size-3.5 shrink-0" aria-hidden />
          <span>
            <span className="font-medium text-zinc-200">Prioritization for investigators, not a fraud verdict.</span>{" "}
            Data: CMS Medicare Physician & Other Practitioners, OIG LEIE.
          </span>
        </p>
      </aside>

      {/* Sign-in form */}
      <main className="flex flex-col justify-center px-6 py-12 sm:px-12">
        <div className="mx-auto w-full max-w-sm">
          <Brand subtitle="Investigator console" className="mb-10 lg:hidden" />
          <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
          <p className="mt-2 text-sm text-muted-foreground">Welcome back. Use your investigator account.</p>

          <form onSubmit={submit} className="mt-8 space-y-5">
            <div className="space-y-2">
              <Label htmlFor="email">Email</Label>
              <Input
                id="email"
                type="email"
                autoComplete="username"
                placeholder="you@agency.gov"
                className="h-10"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                className="h-10"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            {error && (
              <p role="alert" className="rounded-md border border-critical/30 bg-critical/5 px-3 py-2 text-sm text-[#a52a2b]">
                {error}
              </p>
            )}
            <Button type="submit" className="h-10 w-full" disabled={busy}>
              {busy ? "Signing in" : "Sign in"}
            </Button>
          </form>

          <p className="mt-6 text-xs leading-relaxed text-muted-foreground">
            Accounts are created by an administrator. Sessions end when you close the tab or after an hour.
          </p>
          <p className="mt-10 text-xs text-muted-foreground lg:hidden">
            Prioritization for investigators, not a fraud verdict.
          </p>
        </div>
      </main>
    </div>
  );
}
