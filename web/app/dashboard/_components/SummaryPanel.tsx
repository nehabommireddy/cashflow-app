import { longDate, months } from "@/lib/format";
import type { Runway, ScenarioState, Summary } from "@/lib/types";
import { WarningIcon } from "./parts";

/** Used when no answer is on hand (for example after a page reload mid-scenario). */
function outcome(runway: Runway): string {
  if (runway.beyond_horizon || runway.months === null || runway.cash_out_date === null) {
    return `Operating cash lasts more than ${runway.max_months} months.`;
  }
  return `About ${months(runway.months)} months of operating cash left. It runs out on ${longDate(runway.cash_out_date)}.`;
}

export function SummaryPanel({
  summary,
  scenario,
  scenarioText,
}: {
  summary: Summary;
  scenario: ScenarioState | null;
  /** The answer that explains the scenario on screen, when there is one. */
  scenarioText: string | null;
}) {
  const explanation = scenarioText ?? (scenario ? outcome(scenario.runway_after) : null);

  return (
    <div className="flex flex-col gap-4">
      {scenario ? (
        <section className="rounded-card bg-panel px-7 py-6">
          <p className="text-sm font-medium text-muted">In this scenario</p>
          {explanation ? (
            <p className="headline mt-2 text-[22px] leading-snug text-ink">{explanation}</p>
          ) : null}
          <p className="mt-4 text-sm leading-relaxed text-muted">Without the change: {summary.headline}</p>
        </section>
      ) : (
        <section className="rounded-card bg-panel px-7 py-6">
          <p className="text-sm font-medium text-muted">Summary</p>
          <p className="headline mt-2 text-[28px] text-ink">{summary.headline}</p>
          {summary.summary.length > 0 ? (
            <ul className="mt-4 flex flex-col gap-1.5 text-[15px] leading-relaxed text-ink/80">
              {summary.summary.map((sentence, i) => (
                <li key={i}>{sentence}</li>
              ))}
            </ul>
          ) : null}
        </section>
      )}

      {summary.warnings.length > 0 ? (
        <section aria-label="Warnings" className="rounded-card border border-watch/60 bg-watch/10 px-7 py-5">
          <ul className="flex flex-col gap-3">
            {summary.warnings.map((warning, i) => (
              <li key={i} className="flex items-start gap-3 text-sm leading-relaxed text-ink">
                <span className="mt-0.5 inline-flex shrink-0 items-center gap-1.5 font-medium text-watch-ink">
                  <WarningIcon />
                  Warning
                </span>
                <span>{warning}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
