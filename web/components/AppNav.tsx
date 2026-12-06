"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { longDate } from "@/lib/format";

const tabs = [
  { href: "/dashboard", label: "Forecast" },
  { href: "/", label: "Data" },
];

/**
 * The top bar shared by every screen. It is sticky and 3.5rem tall; the dashboard's
 * right rail is offset by that height.
 */
export function AppNav({
  context,
  pending = false,
}: {
  /** The loaded dataset, when known. */
  context?: { company: string; asOf: string } | null;
  /** True while the loaded dataset is still being fetched. */
  pending?: boolean;
}) {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-20 border-b border-line bg-white/90 backdrop-blur">
      <div className="mx-auto flex h-14 w-full max-w-[1440px] items-center gap-8 px-8">
        <Link
          href="/dashboard"
          className="rounded-sm font-display text-lg font-medium tracking-[-0.03em] text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
        >
          Runway
        </Link>

        <nav aria-label="Main" className="flex h-full items-stretch gap-1">
          {tabs.map((tab) => {
            const active = tab.href === "/" ? pathname === "/" : pathname.startsWith(tab.href);
            return (
              <Link
                key={tab.href}
                href={tab.href}
                aria-current={active ? "page" : undefined}
                className={`group relative flex items-center px-3 text-sm font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink ${
                  active ? "text-ink" : "text-muted hover:text-ink"
                }`}
              >
                {tab.label}
                <span
                  aria-hidden
                  className={`absolute inset-x-3 -bottom-px h-[3px] rounded-t-full transition-colors duration-150 ${
                    active ? "bg-accent" : "bg-transparent group-hover:bg-line"
                  }`}
                />
              </Link>
            );
          })}
        </nav>

        <div className="ml-auto flex min-w-0 items-center">
          {context ? (
            <p className="flex min-w-0 items-center gap-2 text-sm text-muted">
              <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-safe" />
              <span className="truncate font-medium text-ink">{context.company}</span>
              <span className="money shrink-0">as of {longDate(context.asOf)}</span>
            </p>
          ) : pending ? (
            <span aria-hidden className="h-4 w-56 rounded bg-panel" />
          ) : (
            <p className="text-sm text-muted">No data loaded</p>
          )}
        </div>
      </div>
    </header>
  );
}
