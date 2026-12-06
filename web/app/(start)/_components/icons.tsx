type IconProps = { className?: string };

const base = {
  width: 16,
  height: 16,
  viewBox: "0 0 16 16",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.5,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
};

export function AlertIcon({ className }: IconProps) {
  return (
    <svg {...base} className={className}>
      <path d="M8 2.2 14.3 13H1.7L8 2.2Z" />
      <path d="M8 6.6v3" />
      <path d="M8 11.4v.1" />
    </svg>
  );
}

export function CheckIcon({ className }: IconProps) {
  return (
    <svg {...base} className={className}>
      <path d="m3.2 8.4 3 3 6.6-6.8" />
    </svg>
  );
}

export function ArrowIcon({ className }: IconProps) {
  return (
    <svg {...base} className={className}>
      <path d="M3 8h10" />
      <path d="m9 4 4 4-4 4" />
    </svg>
  );
}

export function FileIcon({ className }: IconProps) {
  return (
    <svg {...base} className={className}>
      <path d="M4 1.8h5l3 3v9.4H4V1.8Z" />
      <path d="M9 1.8v3h3" />
    </svg>
  );
}

export function UploadIcon({ className }: IconProps) {
  return (
    <svg {...base} className={className}>
      <path d="M8 10.5v-8" />
      <path d="m4.8 5.4 3.2-3 3.2 3" />
      <path d="M2.5 10.5v3h11v-3" />
    </svg>
  );
}

export function Spinner({ className = "" }: IconProps) {
  return (
    <span
      aria-hidden
      className={`inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent ${className}`}
    />
  );
}

/** Errors are always the urgent colour plus an icon and words, never colour alone. */
export function ErrorNote({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <div role="alert" className={`rounded-card bg-page ${className}`}>
      <p className="flex items-start gap-2 rounded-card border border-urgent/40 bg-urgent/10 px-3 py-2.5 text-sm text-urgent-ink">
        <AlertIcon className="mt-0.5 shrink-0" />
        <span>
          <span className="font-medium">Error: </span>
          {children}
        </span>
      </p>
    </div>
  );
}
