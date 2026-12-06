"use client";

import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { StatusChip } from "@/components/ui/StatusChip";
import { longDate, money, months } from "@/lib/format";
import type { Runway, Summary } from "@/lib/types";
import { ArrowIcon, ErrorNote } from "./icons";

/** "4.3", or "24+" when cash lasts past the horizon. Same rule as the forecast screen. */
function runwayText(runway: Runway): string {
  if (runway.beyond_horizon) return `${runway.max_months}+`;
  if (runway.months === null) return "–";
  return months(runway.months);
}

const frame = "rounded-card border border-line bg-white";
const term = "flex items-center gap-2 text-xs text-muted";
const figure = "money mt-1 font-display text-lg tracking-[-0.01em]";

/** One row saying what the forecast is running on right now. */
export function CurrentDataset({
  loading,
  summary,
  description,
  error,
  onRetry,
}: {
  loading: boolean;
  summary: Summary | null;
  description: string | null;
  error: string | null;
  onRetry: () => void;
}) {
  const router = useRouter();

  if (loading) {
    return <div aria-busy="true" aria-label="Loading the current dataset" className={`${frame} h-[84px] animate-pulse bg-panel`} />;
  }

  if (!summary) {
    return (
      <section aria-labelledby="current-title" className={`${frame} flex items-center gap-6 border-dashed bg-panel/60 px-6 py-5`}>
        <div className="min-w-0 flex-1">
          <h2 id="current-title" className="text-xs font-medium text-muted">
            In the forecast now
          </h2>
          {error ? (
            <ErrorNote className="mt-2">{error}</ErrorNote>
          ) : (
            <p className="mt-1 text-sm text-ink">
              Nothing is loaded yet. Import your files below, or load a sample dataset.
            </p>
          )}
        </div>
        {error && (
          <Button variant="ghost" onClick={onRetry}>
            Try again
          </Button>
        )}
      </section>
    );
  }

  return (
    <section aria-labelledby="current-title" className={`${frame} flex flex-wrap items-center gap-x-10 gap-y-4 px-6 py-4`}>
      <div className="min-w-0">
        <h2 id="current-title" className={`${term} font-medium`}>
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-safe" />
          In the forecast now
        </h2>
        <p className="mt-1 flex items-center gap-2">
          <span className="truncate font-display text-lg tracking-[-0.01em] text-ink">{summary.company}</span>
          <span className="shrink-0 rounded-full border border-line px-2 py-px text-[11px] font-medium text-ink">
            {summary.dataset.kind === "upload" ? "Uploaded" : "Sample"}
          </span>
        </p>
        <p className="money mt-0.5 truncate text-xs text-muted">
          As of {longDate(summary.as_of)}
          {description ? ` · ${description}` : ""}
        </p>
      </div>

      <dl className="flex flex-wrap items-start gap-x-10 gap-y-3 border-l border-line pl-10">
        {summary.accounts.map((account) => (
          <div key={account.account_id}>
            <dt className={term}>
              {account.account_name}
              {account.counts_toward_runway ? (
                <span className="rounded-full border border-transparent bg-safe/20 px-2 py-px text-[11px] font-medium text-safe-ink">Counted</span>
              ) : (
                <span className="rounded-full border border-dashed border-line px-2 py-px text-[11px] font-medium text-muted">
                  Not counted
                </span>
              )}
            </dt>
            <dd className={`${figure} ${account.counts_toward_runway ? "text-ink" : "text-muted"}`}>
              {money(account.balance)}
            </dd>
          </div>
        ))}
        <div>
          <dt className={term}>Runway</dt>
          <dd className={`${figure} flex items-center gap-2 text-ink`}>
            {runwayText(summary.runway)} months
            <StatusChip status={summary.status} />
          </dd>
        </div>
      </dl>

      <Button variant="primary" onClick={() => router.push("/dashboard")} className="ml-auto">
        Open forecast
        <ArrowIcon />
      </Button>
    </section>
  );
}
