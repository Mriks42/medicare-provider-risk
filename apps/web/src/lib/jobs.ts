import { useQuery } from "@tanstack/react-query";
import { api, type Job, type Meta } from "@/lib/api";

const ACTIVE = new Set(["queued", "running"]);

/** One background job, polled while it is queued or running. */
export function useJob<R>(id: string | null | undefined) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: () => api<Job<R>>(`/api/jobs/${id}`),
    enabled: !!id,
    refetchInterval: (q) => (q.state.data && ACTIVE.has(q.state.data.status) ? 1500 : false),
  });
}

export function isActive(job: Job<unknown> | undefined) {
  return !!job && ACTIVE.has(job.status);
}

/** The app-wide meta (filters, tiers, which AI features a live worker offers). */
export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: () => api<Meta>("/api/meta"), staleTime: 60_000 });
}
