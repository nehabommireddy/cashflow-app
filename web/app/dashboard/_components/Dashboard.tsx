"use client";

import { ChatPanel } from "@/components/chat/ChatPanel";
import { useForecast } from "@/lib/store";
import { AccountsStrip } from "./AccountsStrip";
import { CashChart } from "./CashChart";
import { RunwayHero } from "./RunwayHero";
import { DashboardSkeleton, ErrorBanner, ErrorState, NoDatasetState } from "./States";
import { SummaryPanel } from "./SummaryPanel";
import { TopBar } from "./TopBar";
import { UpcomingCosts } from "./UpcomingCosts";
import { UpcomingPayouts } from "./UpcomingPayouts";

export function Dashboard() {
  const { summary, forecast, scenario, messages, error, refresh } = useForecast();
  // The explanation of the scenario on screen: the latest answer that applied a change.
  const scenarioText =
    [...messages].reverse().find((message) => message.response?.understood)?.content ?? null;
  const retry = () => void refresh();

  const noDataset = error?.code === "no_dataset";
  const ready = summary !== null && forecast !== null;
  const failed = error !== null && !ready;

  return (
    <div className="flex min-h-screen flex-col bg-page">
      <TopBar />
      {noDataset || failed ? (
        <main className="mx-auto w-full max-w-[1440px] px-8 py-10">
          {noDataset ? <NoDatasetState /> : <ErrorState message={error.message} onRetry={retry} />}
        </main>
      ) : (
        <div className="mx-auto grid w-full max-w-[1440px] grid-cols-1 gap-8 px-8 py-6 lg:grid-cols-[minmax(0,1fr)_400px]">
          <main className="min-w-0 pb-16 pt-4">
            {ready ? (
              <div className="flex flex-col gap-8">
                {error ? <ErrorBanner message={error.message} onRetry={retry} /> : null}
                <RunwayHero summary={summary} />
                <CashChart forecast={forecast} />
                <SummaryPanel summary={summary} scenario={scenario} scenarioText={scenarioText} />
                <AccountsStrip accounts={summary.accounts} />
                <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
                  <UpcomingPayouts payouts={summary.upcoming_payouts} windowDays={summary.upcoming_window_days} />
                  <UpcomingCosts costs={summary.upcoming_costs} windowDays={summary.upcoming_window_days} />
                </div>
              </div>
            ) : (
              <DashboardSkeleton />
            )}
          </main>
          {/* The top bar is sticky (3.5rem), so the rail sits below it and stays in view. */}
          <div className="h-[640px] lg:sticky lg:top-20 lg:h-[calc(100vh-6.5rem)]">
            <ChatPanel />
          </div>
        </div>
      )}
    </div>
  );
}
