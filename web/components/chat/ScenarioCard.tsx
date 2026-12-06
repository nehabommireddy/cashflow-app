import { StatusChip } from "@/components/ui/StatusChip";
import { longDate, months } from "@/lib/format";
import type { Runway, ScenarioState } from "@/lib/types";

// Formatting only: every figure and date below is copied from the API's ScenarioState.

function runwayValue(runway: Runway): string {
  if (runway.beyond_horizon || runway.months === null) return `${runway.max_months}+`;
  return months(runway.months);
}

function cashOut(runway: Runway): string {
  if (runway.cash_out_date === null) return `none within ${runway.max_months} months`;
  return longDate(runway.cash_out_date);
}

/** "−2.4 months" / "+4.7 months": the API's own delta with an explicit sign. */
function signedMonths(change: number): string {
  const sign = change < 0 ? "−" : change > 0 ? "+" : "";
  return `${sign}${months(Math.abs(change))} months`;
}

function Arrow() {
  return (
    <span aria-hidden className="text-muted">
      →
    </span>
  );
}

export function ScenarioCard({ scenario }: { scenario: ScenarioState }) {
  const { runway_before, runway_after, status_before, status_after, months_change, changes } = scenario;
  const before = runwayValue(runway_before);
  const after = runwayValue(runway_after);
  const dateBefore = cashOut(runway_before);
  const dateAfter = cashOut(runway_after);
  const statusChanged = status_before.level !== status_after.level;

  return (
    <section aria-label="Scenario applied" className="chat-in shrink-0 rounded-card border border-line bg-panel p-4">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-xs font-medium tracking-wide text-muted uppercase">Runway in this scenario</p>
        {months_change !== null && (
          <p key={months_change} className="chat-in money text-sm font-medium text-ink">
            {signedMonths(months_change)}
          </p>
        )}
      </div>

      <p className="headline money mt-1.5 flex flex-wrap items-baseline gap-x-2 text-4xl text-ink">
        <span className="sr-only">From </span>
        <span className="text-muted">{before}</span>
        <span className="sr-only"> to </span>
        <Arrow />
        {/* Keyed on the value so a stacked follow-up replays the short fade in place. */}
        <span key={after} className="chat-in">
          {after}
        </span>
        <span className="text-lg text-muted">months</span>
      </p>

      <div className="mt-2 flex flex-wrap items-end justify-between gap-x-3 gap-y-2">
        <dl className="text-sm">
          <dt className="text-xs text-muted">Cash runs out</dt>
          <dd className="money mt-0.5 flex flex-wrap items-baseline gap-x-2 text-ink">
            <span className="text-muted">{dateBefore}</span>
            <span className="sr-only"> changes to </span>
            <Arrow />
            <span key={dateAfter} className="chat-in">
              {dateAfter}
            </span>
          </dd>
        </dl>
        <div className="flex items-center gap-1.5">
          {statusChanged && (
            <>
              <StatusChip status={status_before} className="px-2.5! py-0.5! text-xs!" />
              <span className="sr-only"> changes to </span>
              <Arrow />
            </>
          )}
          <StatusChip status={status_after} className="px-2.5! py-0.5! text-xs!" />
        </div>
      </div>

      <ul aria-label="Changes applied" className="mt-3 flex flex-wrap gap-1.5">
        {changes.map((change, i) => (
          <li
            key={`${i}-${change.label}`}
            className="chat-in rounded-full border border-line bg-page px-2.5 py-1 text-xs text-ink"
          >
            {change.label}
          </li>
        ))}
      </ul>
      {changes.length > 1 && (
        <p className="mt-2 text-xs text-muted">
          <span className="money">{changes.length}</span> changes applied on top of the baseline
        </p>
      )}
    </section>
  );
}
