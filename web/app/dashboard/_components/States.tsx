import Link from "next/link";
import { Button } from "@/components/ui/Button";

function Block({ className = "" }: { className?: string }) {
  return <div className={`animate-pulse rounded-card bg-panel ${className}`} />;
}

/** Same blocks and heights as the loaded page, so nothing jumps when data arrives. */
export function DashboardSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading forecast" className="flex flex-col gap-10">
      <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-x-12">
        <div>
          <div className="flex h-7 items-center">
            <Block className="h-4 w-20" />
          </div>
          <Block className="mt-2 h-[115px] w-[420px]" />
          <div className="mt-4 h-5" />
        </div>
        <Block className="h-[150px] w-[280px]" />
      </div>
      <Block className="h-[206px]" />
      <div>
        <Block className="h-7 w-72" />
        <div className="mt-4 grid grid-cols-2 gap-4">
          <Block className="h-[90px]" />
          <Block className="h-[90px]" />
        </div>
      </div>
      <Block className="h-[436px]" />
      <div className="grid grid-cols-2 gap-6">
        <Block className="h-[420px]" />
        <Block className="h-[420px]" />
      </div>
    </div>
  );
}

function CenteredState({ title, body, children }: { title: string; body: string; children: React.ReactNode }) {
  return (
    <div className="mx-auto flex min-h-[60vh] max-w-md flex-col items-center justify-center text-center">
      <h1 className="headline text-4xl text-ink">{title}</h1>
      <p className="mt-4 text-[15px] leading-relaxed text-muted">{body}</p>
      <div className="mt-8">{children}</div>
    </div>
  );
}

export function NoDatasetState() {
  return (
    <CenteredState
      title="No data loaded yet"
      body="Pick one of the demo companies or upload your own files, and the forecast will appear here."
    >
      <Link
        href="/"
        className="inline-flex h-10 items-center justify-center rounded-btn bg-accent px-5 text-sm font-medium text-ink transition-[filter] duration-150 hover:brightness-95 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        Pick a dataset
      </Link>
    </CenteredState>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <CenteredState title="The forecast didn't load" body={message}>
      <Button onClick={onRetry}>Retry</Button>
    </CenteredState>
  );
}

/** A failed refetch while the last good numbers are still on screen. */
export function ErrorBanner({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-4 rounded-card border border-line bg-panel px-5 py-3">
      <p className="text-sm text-ink">
        <span className="font-medium">Couldn&apos;t refresh.</span> {message}
      </p>
      <Button variant="ghost" className="h-8 bg-white" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}
