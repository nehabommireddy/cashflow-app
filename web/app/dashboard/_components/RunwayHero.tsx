"use client";

import { useLayoutEffect, useRef } from "react";
import { StatusChip } from "@/components/ui/StatusChip";
import { longDate, money, months } from "@/lib/format";
import { useForecast } from "@/lib/store";
import type { Runway, Summary } from "@/lib/types";
import { Pill } from "./parts";

const COUNT_MS = 250;

/** The runway figure as shown: "4.4", or "24+" when cash lasts past the horizon. */
function runwayFigure(runway: Runway): { value: number | null; text: string; plus: boolean } {
  if (runway.beyond_horizon) return { value: runway.max_months, text: String(runway.max_months), plus: true };
  if (runway.months === null) return { value: null, text: "–", plus: false };
  return { value: runway.months, text: months(runway.months), plus: false };
}

/**
 * Counts the on-screen number from the previous value to the new one. Display only: the
 * animation always ends on `finalText`, the API value, and is skipped for reduced motion.
 */
function useCountUp(target: number | null, finalText: string) {
  const ref = useRef<HTMLSpanElement>(null);
  const previous = useRef(target);

  useLayoutEffect(() => {
    const node = ref.current;
    const from = previous.current;
    previous.current = target;
    if (!node || from === null || target === null || from === target) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const start = performance.now();
    node.textContent = months(from);
    let frame = requestAnimationFrame(function tick(now) {
      // The frame timestamp can be slightly earlier than `start`, so clamp both ends.
      const t = Math.min(1, Math.max(0, (now - start) / COUNT_MS));
      if (t >= 1) {
        node.textContent = finalText;
        return;
      }
      const eased = 1 - (1 - t) ** 3;
      node.textContent = months(from + (target - from) * eased);
      frame = requestAnimationFrame(tick);
    });
    return () => {
      cancelAnimationFrame(frame);
      node.textContent = finalText;
    };
  }, [target, finalText]);

  return ref;
}

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="py-4 first:pt-0 last:pb-0">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="money mt-1 font-display text-2xl font-medium tracking-[-0.02em] text-ink">{children}</dd>
    </div>
  );
}

export function RunwayHero({ summary }: { summary: Summary }) {
  const { scenario } = useForecast();

  const runway = scenario ? scenario.runway_after : summary.runway;
  const status = scenario ? scenario.status_after : summary.status;
  const figure = runwayFigure(runway);
  const numberRef = useCountUp(figure.value, figure.text);

  const before = scenario ? runwayFigure(scenario.runway_before) : null;
  const spoken = `${figure.text}${figure.plus ? "+" : ""} months of runway`;

  return (
    <section aria-label="Runway" className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-x-12 gap-y-6">
      <div className="min-w-0">
        <div className="flex min-h-7 flex-wrap items-center gap-x-3 gap-y-1">
          <span className="text-sm font-medium text-muted">Runway</span>
          {scenario ? (
            <>
              <Pill tone="dark">Scenario</Pill>
              <span className="min-w-0 text-sm text-muted">
                {scenario.changes.map((change) => change.label).join(" + ")}
              </span>
            </>
          ) : null}
        </div>

        <div className="mt-2 flex items-end gap-5">
          <p className="headline money flex items-start text-[128px] leading-[0.9] text-ink">
            <span className="sr-only">{spoken}</span>
            <span aria-hidden ref={numberRef}>
              {figure.text}
            </span>
            {figure.plus ? <span aria-hidden>+</span> : null}
          </p>
          <div className="flex flex-col items-start gap-3 pb-2">
            <StatusChip status={status} />
            <span aria-hidden className="font-display text-2xl tracking-[-0.02em] text-rest">
              months of runway
            </span>
          </div>
        </div>

        <p className="money mt-4 h-5 text-sm text-muted">
          {scenario && before ? (
            <>
              was {before.text}
              {before.plus ? "+" : ""} months
              {scenario.runway_before.cash_out_date ? ` · ${longDate(scenario.runway_before.cash_out_date)}` : ""}
            </>
          ) : null}
        </p>
      </div>

      <dl className="w-[280px] divide-y divide-line border-l border-line pl-8">
        <Stat label={runway.cash_out_date ? "Cash runs out" : "Cash-out date"}>
          {runway.cash_out_date ? (
            longDate(runway.cash_out_date)
          ) : (
            <span className="text-xl">No cash-out within {runway.max_months} months</span>
          )}
        </Stat>
        <Stat label="Operating cash">{money(summary.operating_cash)}</Stat>
      </dl>
    </section>
  );
}
