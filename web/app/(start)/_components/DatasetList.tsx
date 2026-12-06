"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { ApiError, selectDataset } from "@/lib/api";
import type { DatasetsResponse } from "@/lib/types";
import { CheckIcon, ErrorNote, Spinner } from "./icons";

export function errorMessage(err: unknown): string {
  return err instanceof ApiError ? err.message : "Something went wrong. Try again.";
}

const grid = "grid grid-cols-[minmax(0,1fr)_96px_96px_104px] items-center gap-4 px-5";

export function DatasetList({
  data,
  error,
  onRetry,
}: {
  data: DatasetsResponse | null;
  error: string | null;
  onRetry: () => void;
}) {
  const router = useRouter();
  const [pending, setPending] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ id: string; message: string } | null>(null);

  async function open(id: string) {
    if (pending) return;
    setPending(id);
    setFailed(null);
    try {
      await selectDataset(id);
      router.push("/dashboard");
      // Stay in the loading state until the forecast replaces this page.
    } catch (err) {
      setFailed({ id, message: errorMessage(err) });
      setPending(null);
    }
  }

  return (
    <section aria-labelledby="datasets-title" className="mt-6 flex flex-col overflow-hidden rounded-card border border-line bg-white">
      <div className="flex items-baseline justify-between gap-4 px-5 pt-5 pb-4">
        <h2 id="datasets-title" className="font-display text-lg font-medium tracking-[-0.02em] text-ink">
          Sample datasets
        </h2>
        <p className="text-sm text-muted">Invented companies to try the forecast with. Loading one replaces what is in the forecast.</p>
      </div>

      <div aria-hidden className={`${grid} border-y border-line bg-panel py-2 text-xs font-medium text-muted`}>
        <span>Dataset</span>
        <span>Type</span>
        <span>Status</span>
        <span />
      </div>

      {error ? (
        <div className="flex items-start gap-4 p-5">
          <ErrorNote className="flex-1">{error}</ErrorNote>
          <Button variant="ghost" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : !data ? (
        <ul aria-busy="true" aria-label="Loading datasets" className="divide-y divide-line">
          {[0, 1].map((i) => (
            <li key={i} className="px-5 py-5">
              <div className="h-10 animate-pulse rounded bg-panel" />
            </li>
          ))}
        </ul>
      ) : (
        <ul className="divide-y divide-line">
          {data.datasets.length === 0 && (
            <li className="px-5 py-6 text-sm text-muted">No sample data is available. Import your own files above.</li>
          )}
          {data.datasets.map((dataset) => {
            const active = data.active === dataset.id;
            const loading = pending === dataset.id;
            const problem = failed?.id === dataset.id ? failed.message : null;
            return (
              <li
                key={dataset.id}
                className={`transition-colors duration-150 ${
                  active ? "bg-panel/60" : "hover:bg-panel/50"
                }`}
              >
                <div className={`${grid} py-4`}>
                  <div className="min-w-0">
                    <p className="truncate font-display text-base text-ink">{dataset.description}</p>
                    <p className="mt-0.5 truncate text-sm text-muted">{dataset.name}</p>
                  </div>
                  <div>
                    <span
                      className={`inline-flex h-6 items-center rounded-full px-2.5 text-xs font-medium ${
                        "border border-line text-ink"
                      }`}
                    >
                      {dataset.kind === "upload" ? "Uploaded" : "Sample"}
                    </span>
                  </div>
                  <div>
                    {active ? (
                      <span className="inline-flex h-6 items-center gap-1 rounded-full bg-primary pr-2.5 pl-2 text-xs font-medium text-white">
                        <CheckIcon className="h-3.5 w-3.5" />
                        Loaded
                      </span>
                    ) : (
                      <span className="text-sm text-muted">Available</span>
                    )}
                  </div>
                  {active ? (
                    <span />
                  ) : (
                    <Button
                      variant="ghost"
                      className="h-9"
                      onClick={() => open(dataset.id)}
                      disabled={pending !== null}
                      aria-busy={loading}
                      aria-label={`Load ${dataset.name}: ${dataset.description}`}
                    >
                      {loading ? (
                        <>
                          <Spinner />
                          Loading
                        </>
                      ) : (
                        "Load"
                      )}
                    </Button>
                  )}
                </div>
                {problem && <ErrorNote className="mx-5 mb-4">{problem}</ErrorNote>}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
