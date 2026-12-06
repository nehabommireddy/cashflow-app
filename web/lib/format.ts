// Formatting only. Nothing here adds, subtracts, or rounds beyond display precision.

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const usdWhole = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const usdCompact = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 1,
});

/** $12,345.67 */
export function money(value: number): string {
  return usd.format(value);
}

/** $12,346 (for dense tables and chart labels) */
export function moneyWhole(value: number): string {
  return usdWhole.format(value);
}

/** $12.3K (chart axis ticks only) */
export function moneyCompact(value: number): string {
  return usdCompact.format(value);
}

function parse(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

/** Mar 6, 2027 */
export function longDate(iso: string): string {
  return parse(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** Mar 6 */
export function shortDate(iso: string): string {
  return parse(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** 4.2 (the engine already rounds runway to one decimal) */
export function months(value: number): string {
  return value.toFixed(1);
}
