import type { ReactNode } from "react";

/** Two-tone section heading: a dark lead phrase, then the rest in slate blue. */
export function SectionHeading({ lead, rest, className = "" }: { lead: string; rest?: string; className?: string }) {
  return (
    <h2 className={`font-display text-xl font-medium tracking-[-0.02em] text-lead ${className}`}>
      {lead}
      {rest ? <span className="text-rest"> {rest}</span> : null}
    </h2>
  );
}

type PillTone = "outline" | "filled" | "safe" | "watch" | "urgent" | "dark" | "quiet";

const pillTone: Record<PillTone, string> = {
  outline: "border border-line bg-white text-ink",
  filled: "border border-transparent bg-panel text-ink",
  safe: "border border-transparent bg-safe/15 text-safe-ink",
  watch: "border border-transparent bg-watch/20 text-watch-ink",
  urgent: "border border-transparent bg-urgent/15 text-urgent-ink",
  dark: "border border-transparent bg-primary text-white",
  quiet: "border border-dashed border-line bg-transparent text-muted",
};

export function Pill({ tone, children, className = "" }: { tone: PillTone; children: ReactNode; className?: string }) {
  return (
    <span
      className={`inline-flex h-6 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 text-xs font-medium ${pillTone[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-card border border-line bg-white ${className}`}>{children}</section>;
}

export function WarningIcon({ className = "" }: { className?: string }) {
  return (
    <svg aria-hidden viewBox="0 0 16 16" className={`h-4 w-4 shrink-0 ${className}`} fill="none">
      <path
        d="M8 2.2 14.2 13H1.8L8 2.2Z"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path d="M8 6.4v3.2" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      <circle cx="8" cy="11.3" r="0.8" fill="currentColor" />
    </svg>
  );
}
