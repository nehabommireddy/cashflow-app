import { money, shortDate } from "@/lib/format";
import type { UpcomingPayout } from "@/lib/types";
import { Card, Pill, SectionHeading } from "./parts";

const COLUMNS = "grid grid-cols-[minmax(0,1fr)_60px_60px_88px] gap-x-3";

/** "expected 4 days late"; the day count is the API's own `days_late`. */
function delayText(payout: UpcomingPayout): string | null {
  if (payout.days_late === null) return null;
  return `expected ${payout.days_late} ${payout.days_late === 1 ? "day" : "days"} late`;
}

function PayoutFlag({ payout }: { payout: UpcomingPayout }) {
  const delay = payout.likely_late ? delayText(payout) : null;
  // Without a predicted delay the note stands in for it, so it is not repeated below.
  const detail = payout.likely_late ? (delay ?? payout.note) : null;
  const noteBelow = payout.note && payout.note !== detail ? payout.note : null;

  return (
    <div className="mt-1.5 flex flex-col gap-1">
      <div className="flex min-w-0 items-center gap-2">
        {payout.overdue ? (
          <Pill tone="urgent">Overdue</Pill>
        ) : payout.likely_late ? (
          <Pill tone="watch">Usually late</Pill>
        ) : (
          <Pill tone="outline">On time</Pill>
        )}
        {detail ? <span className="money truncate text-xs text-muted">{detail}</span> : null}
      </div>
      {noteBelow ? <p className="text-xs leading-snug text-muted">{noteBelow}</p> : null}
    </div>
  );
}

export function UpcomingPayouts({ payouts, windowDays }: { payouts: UpcomingPayout[]; windowDays: number }) {
  return (
    <Card className="px-5 pb-3 pt-5">
      <SectionHeading lead="Upcoming payouts" rest={`next ${windowDays} days`} className="text-lg" />
      {payouts.length === 0 ? (
        <p className="py-6 text-sm text-muted">No payouts expected in this window.</p>
      ) : (
        <>
          <div className={`${COLUMNS} mt-4 border-b border-line pb-2 text-xs text-muted`}>
            <span>Source</span>
            <span className="text-right">Scheduled</span>
            <span className="text-right">Expected</span>
            <span className="text-right">Amount</span>
          </div>
          <ul className="divide-y divide-line/70">
            {payouts.map((payout) => (
              <li key={payout.id} className="py-2.5 text-sm">
                <div className={`${COLUMNS} items-baseline`}>
                  <span className="truncate text-ink">{payout.source}</span>
                  <span className="money whitespace-nowrap text-right text-muted">{shortDate(payout.scheduled_date)}</span>
                  <span className="money whitespace-nowrap text-right text-ink">
                    {payout.expected_date ? shortDate(payout.expected_date) : "–"}
                  </span>
                  <span className="money whitespace-nowrap text-right text-ink">{money(payout.amount)}</span>
                </div>
                <PayoutFlag payout={payout} />
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
