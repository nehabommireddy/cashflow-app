"use client";

import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { TooltipContentProps } from "recharts";
import { longDate, money, moneyCompact, moneyWhole, shortDate } from "@/lib/format";
import { useForecast } from "@/lib/store";
import type { Days, ForecastEvent, ForecastResponse, Series } from "@/lib/types";
import { Card, SectionHeading } from "./parts";

const DAY_OPTIONS: Days[] = [30, 60, 90];
const CHART_HEIGHT = 340;
// Where the plot area ends above the date axis; a label this low moves above its dot.
const PLOT_BOTTOM = CHART_HEIGHT - 30;
// The red band runs from zero to the bottom of the axis, whatever the axis turns out to be:
// this is a position far off the chart that gets clipped to the plot, not a figure.
const FAR_BELOW = -1e12;

// Chart tokens from globals.css; the fallbacks are the same values.
const BASELINE = "var(--color-chart-baseline, #1a1919)";
const SCENARIO = "var(--color-chart-scenario, #0e9aa7)";
const GRID = "var(--color-chart-grid, #e7e4e1)";
const NEGATIVE = "var(--color-chart-negative, #e5484d)";
const TICK = { fontSize: 12, fill: "var(--color-muted, #6b6661)" };

interface Row {
  date: string;
  baseline: number;
  scenario?: number;
  events: ForecastEvent[];
  scenarioEvents?: ForecastEvent[];
}

/** One row per day: the baseline point and, when present, the scenario point for that date. */
function toRows(forecast: ForecastResponse): Row[] {
  const scenarioByDate = new Map(forecast.scenario?.daily.map((point) => [point.date, point]));
  return forecast.baseline.daily.map((point) => {
    const other = scenarioByDate.get(point.date);
    return {
      date: point.date,
      baseline: point.balance,
      scenario: other?.balance,
      events: point.events,
      scenarioEvents: other?.events,
    };
  });
}

function sameEvents(a: ForecastEvent[], b: ForecastEvent[]): boolean {
  return a.length === b.length && a.every((event, i) => event.id === b[i].id && event.amount === b[i].amount);
}

function EventList({ title, events }: { title: string; events: ForecastEvent[] }) {
  if (events.length === 0) return null;
  return (
    <div className="mt-2 border-t border-line pt-2">
      <p className="text-xs text-muted">{title}</p>
      <ul className="mt-1 flex flex-col gap-1">
        {events.map((event, i) => (
          <li key={`${event.id}-${i}`} className="flex items-baseline justify-between gap-6">
            <span className="text-ink">{event.name}</span>
            <span className="money text-ink">{money(event.amount)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ChartTooltip({ active, payload }: TooltipContentProps) {
  const row = payload?.[0]?.payload as Row | undefined;
  if (!active || !row) return null;
  const split = row.scenarioEvents !== undefined && !sameEvents(row.events, row.scenarioEvents);

  return (
    <div className="min-w-[220px] rounded-card border border-line bg-white px-3.5 py-3 text-[13px] shadow-[0_8px_24px_rgb(12_10_8/0.08)]">
      <p className="money font-medium text-ink">{longDate(row.date)}</p>
      <dl className="mt-2 flex flex-col gap-1">
        <div className="flex items-baseline justify-between gap-6">
          <dt className="flex items-center gap-2 text-muted">
            <span aria-hidden className="h-0.5 w-3 rounded-full bg-chart-baseline" />
            Baseline
          </dt>
          <dd className="money text-ink">{money(row.baseline)}</dd>
        </div>
        {row.scenario !== undefined ? (
          <div className="flex items-baseline justify-between gap-6">
            <dt className="flex items-center gap-2 text-muted">
              <span aria-hidden className="h-0.5 w-3 rounded-full bg-chart-scenario" />
              Scenario
            </dt>
            <dd className="money text-ink">{money(row.scenario)}</dd>
          </div>
        ) : null}
      </dl>
      {split ? (
        <>
          <EventList title="Baseline, this day" events={row.events} />
          <EventList title="Scenario, this day" events={row.scenarioEvents ?? []} />
        </>
      ) : (
        <EventList title="This day" events={row.events} />
      )}
    </div>
  );
}

interface LabelBox {
  viewBox?: { x?: number; y?: number; width?: number; height?: number };
}

/**
 * Label under a lowest-point dot (a line never runs below its own minimum), anchored away
 * from the nearer side edge and lifted above the dot when it would sit on the date axis.
 */
function lowestLabel(series: Series, rows: Row[], fill: string) {
  const index = rows.findIndex((row) => row.date === series.lowest_date);
  const anchorEnd = index > rows.length * 0.55;
  const text = `Lowest ${moneyWhole(series.lowest_balance)} · ${shortDate(series.lowest_date)}`;

  return function renderLabel({ viewBox }: LabelBox) {
    if (!viewBox) return null;
    const cx = (viewBox.x ?? 0) + (viewBox.width ?? 0) / 2;
    const cy = (viewBox.y ?? 0) + (viewBox.height ?? 0) / 2;
    const above = cy + 28 > PLOT_BOTTOM;
    return (
      <text
        x={cx + (anchorEnd ? 2 : -2)}
        y={cy + (above ? -12 : 20)}
        textAnchor={anchorEnd ? "end" : "start"}
        fontSize={12}
        fontWeight={500}
        fill={fill}
        stroke="#ffffff"
        strokeWidth={5}
        strokeLinejoin="round"
        paintOrder="stroke"
        className="money"
      >
        {text}
      </text>
    );
  };
}

function DaysToggle() {
  const { days, setDays } = useForecast();
  return (
    <div role="group" aria-label="Forecast length" className="inline-flex rounded-full border border-line bg-white p-1">
      {DAY_OPTIONS.map((option) => {
        const active = option === days;
        return (
          <button
            key={option}
            type="button"
            aria-pressed={active}
            onClick={() => {
              if (!active) setDays(option);
            }}
            className={`money h-7 min-w-11 rounded-full px-3 text-sm font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${
              active ? "bg-accent text-ink" : "text-muted hover:text-ink"
            }`}
          >
            {option}
            <span className="sr-only"> days</span>
          </button>
        );
      })}
    </div>
  );
}

function LegendItem({ swatch, label }: { swatch: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-muted">
      <span aria-hidden className={`h-0.5 w-4 rounded-full ${swatch}`} />
      {label}
    </span>
  );
}

export function CashChart({ forecast }: { forecast: ForecastResponse }) {
  const { scenario: scenarioState } = useForecast();
  const { baseline, scenario } = forecast;
  const rows = useMemo(() => toRows(forecast), [forecast]);

  // The scenario line draws in once per scenario (applied or stacked). After that it is
  // settled, so switching 30 / 60 / 90 redraws both lines without animating either.
  const scenarioKey = scenario ? (scenarioState?.changes.map((change) => change.label).join("|") ?? "scenario") : null;
  const [settledKey, setSettledKey] = useState<string | null>(null);
  if (scenarioKey === null && settledKey !== null) setSettledKey(null);

  const belowZero = baseline.goes_below_zero || (scenario?.goes_below_zero ?? false);

  return (
    <Card className="px-6 pb-4 pt-5">
      <div className="flex items-center justify-between gap-6">
        <SectionHeading lead="Cash balance" rest={`next ${forecast.days} days`} />
        <div className="flex items-center gap-5">
          {scenario ? (
            <div className="flex items-center gap-4">
              <LegendItem swatch="bg-chart-baseline" label="Baseline" />
              <LegendItem swatch="bg-chart-scenario" label="Scenario" />
            </div>
          ) : null}
          <DaysToggle />
        </div>
      </div>

      <div className="mt-5" style={{ height: CHART_HEIGHT }}>
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 880, height: CHART_HEIGHT }}>
          <LineChart data={rows} margin={{ top: 24, right: 16, bottom: 0, left: 0 }} accessibilityLayer>
            <CartesianGrid stroke={GRID} strokeWidth={1} vertical={false} />
            <XAxis
              dataKey="date"
              tickFormatter={shortDate}
              tick={TICK}
              tickLine={false}
              axisLine={{ stroke: GRID }}
              tickMargin={10}
              minTickGap={48}
              interval="preserveStart"
            />
            <YAxis
              tickFormatter={moneyCompact}
              tick={TICK}
              tickLine={false}
              axisLine={false}
              width={64}
              tickMargin={8}
              domain={belowZero ? ["auto", "auto"] : [0, "auto"]}
            />

            {belowZero ? <ReferenceArea y1={FAR_BELOW} y2={0} fill={NEGATIVE} fillOpacity={0.08} stroke="none" ifOverflow="hidden" /> : null}
            {belowZero ? <ReferenceLine y={0} stroke={NEGATIVE} strokeOpacity={0.55} strokeWidth={1} /> : null}

            <Tooltip
              content={ChartTooltip}
              cursor={{ stroke: "var(--color-line, #d2cecb)", strokeWidth: 1 }}
              animationDuration={150}
              offset={16}
            />

            <Line
              type="stepAfter"
              dataKey="baseline"
              name="Baseline"
              stroke={BASELINE}
              strokeWidth={2}
              dot={false}
              activeDot={{ r: 4, fill: BASELINE, stroke: "#ffffff", strokeWidth: 2 }}
              isAnimationActive={false}
            />
            {scenario && scenarioKey ? (
              <Line
                key={scenarioKey}
                type="stepAfter"
                dataKey="scenario"
                name="Scenario"
                stroke={SCENARIO}
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, fill: SCENARIO, stroke: "#ffffff", strokeWidth: 2 }}
                isAnimationActive={settledKey !== scenarioKey}
                animationDuration={400}
                animationEasing="ease-out"
                onAnimationEnd={() => setSettledKey(scenarioKey)}
              />
            ) : null}

            <ReferenceDot
              x={baseline.lowest_date}
              y={baseline.lowest_balance}
              r={4}
              fill={BASELINE}
              stroke="#ffffff"
              strokeWidth={2}
              label={lowestLabel(baseline, rows, BASELINE)}
            />
            {scenario ? (
              <ReferenceDot
                x={scenario.lowest_date}
                y={scenario.lowest_balance}
                r={4}
                fill={SCENARIO}
                stroke="#ffffff"
                strokeWidth={2}
                label={lowestLabel(scenario, rows, SCENARIO)}
              />
            ) : null}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}
