"use client";

import Link from "next/link";
import { longDate } from "@/lib/format";
import { useForecast } from "@/lib/store";

export function TopBar() {
  const { summary } = useForecast();

  return (
    <header className="sticky top-0 z-20 border-b border-line bg-white/90 backdrop-blur">
      <div className="mx-auto flex h-14 w-full max-w-[1440px] items-center gap-6 px-8">
        <span className="font-display text-lg font-medium tracking-[-0.03em] text-ink">Runway</span>
        <span aria-hidden className="h-5 w-px bg-line" />
        {summary ? (
          <p className="min-w-0 truncate text-sm text-muted">
            <span className="font-medium text-ink">{summary.company}</span>
            <span className="money"> · as of {longDate(summary.as_of)}</span>
          </p>
        ) : (
          <span className="h-4 w-56 rounded bg-panel" />
        )}
        <Link
          href="/"
          className="ml-auto rounded-btn px-2 py-1 text-sm text-muted transition-colors duration-150 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Change data
        </Link>
      </div>
    </header>
  );
}
