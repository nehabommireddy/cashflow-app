import { money, shortDate } from "@/lib/format";
import type { UpcomingCost } from "@/lib/types";
import { Card, Pill, SectionHeading } from "./parts";

export function UpcomingCosts({ costs, windowDays }: { costs: UpcomingCost[]; windowDays: number }) {
  return (
    <Card className="px-5 pb-3 pt-5">
      <SectionHeading lead="Upcoming costs" rest={`next ${windowDays} days`} className="text-lg" />
      {costs.length === 0 ? (
        <p className="py-6 text-sm text-muted">No costs due in this window.</p>
      ) : (
        <>
          <div className="mt-4 grid grid-cols-[minmax(0,1fr)_56px_88px] gap-x-3 border-b border-line pb-2 text-xs text-muted">
            <span>Cost</span>
            <span className="text-right">Date</span>
            <span className="text-right">Amount</span>
          </div>
          <ul className="divide-y divide-line/70">
            {costs.map((cost, i) => (
              <li
                key={`${cost.id}-${cost.date}-${i}`}
                className="grid grid-cols-[minmax(0,1fr)_56px_88px] items-center gap-x-3 py-2.5 text-sm"
              >
                <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="min-w-0 text-ink">{cost.name}</span>
                  {cost.cost_type === "fixed" ? (
                    <Pill tone="outline">Fixed</Pill>
                  ) : (
                    <Pill tone="filled">Usage-based</Pill>
                  )}
                </span>
                <span className="money whitespace-nowrap text-right text-muted">{shortDate(cost.date)}</span>
                <span className="money whitespace-nowrap text-right text-ink">{money(cost.amount)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
