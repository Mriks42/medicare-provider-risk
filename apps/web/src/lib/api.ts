// Typed client for the FastAPI backend (same origin: /api). The bearer token lives in
// sessionStorage (gone when the tab closes); a 401 anywhere signs the user out.

const TOKEN_KEY = "mpr.token";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = tokenStore.get();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const res = await fetch(path, { ...init, headers });
  if (res.status === 401 && !path.endsWith("/auth/login")) {
    tokenStore.clear();
    onUnauthorized();
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export function qs(params: Record<string, string | number | boolean | null | undefined>) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** Download a file behind auth (a plain <a href> can't send the bearer token). */
export async function download(path: string, fallbackName: string) {
  const res = await fetch(path, { headers: { Authorization: `Bearer ${tokenStore.get()}` } });
  if (!res.ok) throw new ApiError(res.status, res.statusText);
  const name =
    /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

// ---------------------------------------------------------------------------
// Response types (mirror apps/api routes)
// ---------------------------------------------------------------------------
export type Tier = "high" | "elevated" | "low";

export interface User {
  id: number;
  email: string;
  name: string;
  role: string;
}

export interface Meta {
  data_year: number;
  model_version: string;
  scored_at: string;
  n_scored: number;
  tier_high: number;
  tier_elevated: number;
  states: string[];
  specialties: { specialty: string; providers: number }[];
  disclaimer: string;
  tiers: { tier: Tier; label: string; rule: string }[];
  ai_features: string[];
}

export interface RiskRow {
  npi: string;
  npi_label: string;
  display_name: string | null;
  credentials: string | null;
  specialty: string | null;
  specialty_group: string | null;
  city: string | null;
  state: string | null;
  zip5: string | null;
  ruca_class: string | null;
  tier: Tier;
  rank: number;
  n_scored: number;
  percentile: number;
  prior_year_percentile: number | null;
  prior_year_tier: Tier | null;
  top_reason: string | null;
  total_payment_amount: number | null;
  total_beneficiaries: number | null;
  total_services: number | null;
  currently_excluded: boolean;
  excluded_on: string | null;
  exclusion_type: string | null;
  data_year: number;
  model_version: string;
  scored_at?: string;
}

export interface Page<T> {
  total: number;
  page: number;
  page_size: number;
  items: T[];
}

export interface Reason {
  feature: string;
  contribution: number;
  sentence: string;
}

export interface ProviderYear {
  npi: string;
  data_year: number;
  specialty: string | null;
  state: string | null;
  benes: number | null;
  services: number | null;
  hcpcs_codes: number | null;
  submitted_charges: number | null;
  allowed_amount: number | null;
  payment_amount: number | null;
  pay_per_bene: number | null;
  services_per_bene: number | null;
  pay_per_service: number | null;
  payment_yoy: number | null;
  drug_pay_share: number | null;
  pay_per_bene_pctl_spec: number | null;
  services_per_bene_pctl_spec: number | null;
  pay_per_service_pctl_spec: number | null;
  payment_amount_pctl_spec: number | null;
  pay_per_bene_z_spec_state: number | null;
  services_per_bene_z_spec_state: number | null;
  pay_per_service_z_spec_state: number | null;
  payment_amount_z_spec_state: number | null;
  n_peers_spec_state: number | null;
}

export interface PeerGroup {
  data_year: number;
  specialty: string;
  state: string;
  providers: number;
  tier_high: number;
  tier_elevated: number;
  [measureQuantile: string]: string | number | null;
}

export interface Profile {
  npi: string;
  npi_label: string;
  risk: (RiskRow & { reasons: Reason[]; first_name: string | null; zip5: string | null }) | null;
  years: ProviderYear[];
  history: {
    data_year: number;
    model_version: string;
    rank: number;
    n_scored: number;
    percentile: number;
    tier: Tier;
    scored_at: string;
  }[];
  peers: Record<string, PeerGroup>;
  disclaimer: string;
}

export type Measure = "pay_per_bene" | "services_per_bene" | "pay_per_service" | "payment_amount";

export interface Distribution {
  data_year: number;
  specialty: string;
  state: string;
  measure: Measure;
  measure_label: string;
  providers: number;
  tier_high: number;
  tier_elevated: number;
  quantiles: Record<"p25" | "p50" | "p75" | "p90" | "p99", number | null>;
  histogram: { bucket: number; bin_start: number; bin_end: number; providers: number; high: number; elevated: number }[];
  outliers: (RiskRow & { value: number; z: number | null })[];
}

export interface ExportResult {
  rows?: number;
  filename?: string;
  bytes?: number;
}

export interface Job<R = ExportResult> {
  id: string;
  kind: string;
  status: "queued" | "running" | "succeeded" | "failed";
  payload: Record<string, unknown>;
  result: R | null;
  error: string | null;
  attempts: number;
  max_attempts: number;
  created_at: string;
  finished_at: string | null;
  duration_ms: number | null;
  cost_usd: number;
  input_tokens?: number | null;
  output_tokens?: number | null;
}

// ---------------------------------------------------------------------------
// AI features (M7): results of the `ask` and `brief` jobs
// ---------------------------------------------------------------------------
export type Cell = string | number | boolean | null;

export interface Removed {
  sentence?: string;
  text?: string;
  section?: string;
  reason: string;
  detail: string;
}

export interface AskResult {
  question: string;
  status: "answered" | "no_rows" | "unanswerable" | "failed";
  answer: string;
  label: string;
  note: string;
  sql: string | null;
  views_offered: string[];
  columns: string[];
  rows: Cell[][];
  row_count: number;
  truncated: boolean;
  chart: { type: "line" | "bar"; x: string; y: string[] } | null;
  attempts: { n: number; status: string; error: string | null; rows: number; elapsed_ms: number; sql: string | null }[];
  removed: Removed[];
  cost_usd: number;
  credits_est: number;
  backend: string;
}

export interface BriefFact {
  id: string;
  topic: string;
  text: string;
}

export interface BriefPassage {
  id: string;
  doc_id: string;
  title: string;
  url: string;
  link: string;
  published: string | null;
  collection: string;
  page: number | null;
  text: string;
  cited: boolean;
}

export interface BriefResult {
  npi: string;
  label: string;
  disclaimer: string;
  sections: { key: string; title: string; sentences: { text: string; facts: string[]; passages: string[] }[] }[];
  facts: BriefFact[];
  passages: BriefPassage[];
  removed: Removed[];
  stats: { proposed: number; kept: number; removed: number };
  cost_usd: number;
  model_version: string | null;
  data_year: number | null;
  generated_at: string;
}

export interface AiUsage {
  days: number;
  jobs: { kind: string; status: string; n: number; avg_ms: number | null }[];
  llm: { purpose: string; model: string; calls: number; input_tokens: number; output_tokens: number; cost_usd: number; avg_latency_ms: number | null }[];
  ask: { queries: number; questions: number; credits_est: number | null; ok: number | null; failed: number | null } | null;
  removals: { kind: string; reason: string; n: number }[];
  workers: { name: string; kinds: string[]; heartbeat_at: string; off: Record<string, string> | null }[];
  cost_usd: number;
}
