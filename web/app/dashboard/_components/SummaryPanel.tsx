import type { Summary } from "@/lib/types";
import { WarningIcon } from "./parts";

export function SummaryPanel({ summary, scenarioShown }: { summary: Summary; scenarioShown: boolean }) {
  return (
    <div className="flex flex-col gap-4">
      <section className="rounded-card bg-panel px-7 py-6">
        <p className="text-sm font-medium text-muted">
          {scenarioShown ? "Baseline summary · before the scenario" : "Summary"}
        </p>
        <p className="headline mt-2 text-[28px] text-ink">{summary.headline}</p>
        {summary.summary.length > 0 ? (
          <ul className="mt-4 flex flex-col gap-1.5 text-[15px] leading-relaxed text-ink/80">
            {summary.summary.map((sentence, i) => (
              <li key={i}>{sentence}</li>
            ))}
          </ul>
        ) : null}
      </section>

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
