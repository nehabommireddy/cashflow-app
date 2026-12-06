import type { Status } from "@/lib/types";

const tone: Record<Status["level"], string> = {
  safe: "bg-safe/15 text-safe-ink",
  watch: "bg-watch/20 text-watch-ink",
  urgent: "bg-urgent/15 text-urgent-ink",
};

const dot: Record<Status["level"], string> = {
  safe: "bg-safe",
  watch: "bg-watch",
  urgent: "bg-urgent",
};

/** Status is always a colour plus a text label, never colour alone. */
export function StatusChip({ status, className = "" }: { status: Status; className?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full px-3 py-1 text-sm font-medium transition-colors duration-200 ${tone[status.level]} ${className}`}
    >
      <span aria-hidden className={`h-2 w-2 rounded-full transition-colors duration-200 ${dot[status.level]}`} />
      {status.label}
    </span>
  );
}
