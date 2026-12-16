import { Info } from "lucide-react";

export function Disclaimer({ compact = false }: { compact?: boolean }) {
  return (
    <div
      role="note"
      className="flex items-start gap-2 rounded-md border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-900"
    >
      <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
      <p>
        <span className="font-medium">Prioritization for investigators, not a fraud verdict.</span>
        {!compact && (
          <>
            {" "}
            A high rank means this billing resembles providers who were later excluded for fraud. It
            is a reason to look, never a finding.
          </>
        )}
      </p>
    </div>
  );
}
