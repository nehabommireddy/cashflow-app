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

const frame = "flex min-h-[420px] flex-col rounded-hero p-7";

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
    return <div aria-busy="true" aria-label="Loading the current dataset" className={`${frame} animate-pulse bg-panel`} />;
  }

  if (!summary) {
    return (
      <section aria-labelledby="current-title" className={`${frame} border border-dashed border-line bg-panel/60`}>
        <h2 id="current-title" className="text-sm font-medium text-muted">
          Current dataset
        </h2>
        <div className="my-auto max-w-[360px]">
          {error ? (
            <>
              <ErrorNote>{error}</ErrorNote>
              <Button variant="ghost" className="mt-4" onClick={onRetry}>
                Try again
              </Button>
            </>
          ) : (
            <>
              <p className="font-display text-2xl tracking-[-0.02em] text-ink">Nothing is loaded yet</p>
              <p className="mt-2 text-sm leading-relaxed text-muted">
                Load a sample dataset from the list, or upload your own files below. The forecast
                opens as soon as a dataset is loaded.
              </p>
            </>
          )}
        </div>
      </section>
    );
  }

  return (
    <section aria-labelledby="current-title" className={`${frame} hero-gradient text-white`}>
      <div className="flex items-center justify-between gap-4">
        <h2 id="current-title" className="flex items-center gap-2 text-sm font-medium text-white/70">
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-mint" />
          Current dataset
        </h2>
        <span className="rounded-full border border-white/25 px-2.5 py-0.5 text-xs font-medium text-white/85">
          {summary.dataset.kind === "upload" ? "Uploaded" : "Sample"}
        </span>
      </div>

      <div className="mt-4 flex items-end justify-between gap-6">
        <div className="min-w-0">
          <p className="truncate font-display text-2xl tracking-[-0.02em]">{summary.company}</p>
          <p className="money mt-1 truncate text-sm text-white/60">
            As of {longDate(summary.as_of)}
            {description ? ` · ${description}` : ""}
          </p>
        </div>
      </div>

      <div className="mt-6 flex items-end justify-between gap-6 border-t border-white/15 pt-6">
        <div className="flex items-end gap-4">
          <p className="headline money text-mint-gradient text-[72px] leading-[0.9]">
            {runwayText(summary.runway)}
          </p>
          <div className="flex flex-col items-start gap-2 pb-0.5">
            <span className="inline-flex rounded-full bg-white">
              <StatusChip status={summary.status} />
            </span>
            <span className="font-display text-base text-white/75">months of runway</span>
          </div>
        </div>
        <dl className="shrink-0 text-right">
          <dt className="text-xs text-white/60">{summary.runway.cash_out_date ? "Cash runs out" : "Cash-out date"}</dt>
          <dd className="money mt-0.5 font-display text-lg">
            {summary.runway.cash_out_date
              ? longDate(summary.runway.cash_out_date)
              : `None within ${summary.runway.max_months} months`}
          </dd>
        </dl>
      </div>

      <table className="mt-6 w-full border-collapse text-left text-sm">
        <caption className="sr-only">Accounts in this dataset</caption>
        <thead>
          <tr className="text-xs text-white/55">
            <th scope="col" className="pb-2 font-normal">
              Account
            </th>
            <th scope="col" className="pb-2 font-normal">
              Runway
            </th>
            <th scope="col" className="pb-2 text-right font-normal">
              Balance
            </th>
          </tr>
        </thead>
        <tbody>
          {summary.accounts.map((account) => (
            <tr key={account.account_id} className="border-t border-white/15">
              <td className="py-2.5 pr-4 text-white">{account.account_name}</td>
              <td className="py-2.5 pr-4">
                {account.counts_toward_runway ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-mint px-2.5 py-0.5 text-xs font-medium whitespace-nowrap text-navy-900">
                    <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-navy-900" />
                    Counted
                  </span>
                ) : (
                  <span className="inline-flex rounded-full border border-dashed border-white/35 px-2.5 py-0.5 text-xs font-medium whitespace-nowrap text-white/75">
                    Not counted
                  </span>
                )}
              </td>
              <td
                className={`money py-2.5 text-right font-display text-base ${
                  account.counts_toward_runway ? "text-white" : "text-white/55"
                }`}
              >
                {money(account.balance)}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr className="border-t border-white/30">
            <th scope="row" colSpan={2} className="pt-3 text-sm font-normal text-white/70">
              Operating cash
            </th>
            <td className="money pt-3 text-right font-display text-base text-white">
              {money(summary.operating_cash)}
            </td>
          </tr>
        </tfoot>
      </table>

      <div className="mt-auto flex items-center gap-4 pt-6">
        <Button variant="accent" onClick={() => router.push("/dashboard")} className="focus-visible:outline-white">
          Open forecast
          <ArrowIcon />
        </Button>
      </div>
    </section>
  );
}
