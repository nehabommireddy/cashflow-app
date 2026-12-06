"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { ApiError, getDatasets, selectDataset } from "@/lib/api";
import type { Dataset, DatasetsResponse } from "@/lib/types";
import { ArrowIcon, ErrorNote, Spinner } from "./icons";

export function errorMessage(err: unknown): string {
  return err instanceof ApiError ? err.message : "Something went wrong. Try again.";
}

// The fill is the same pale cyan and lavender on every card; alternating the direction
// is enough to tell neighbours apart.
const fills = [
  "card-pastel",
  "rounded-hero bg-linear-to-bl from-cyan-pale to-lavender",
  "rounded-hero bg-linear-to-tr from-cyan-pale to-lavender",
];

const columns: Record<number, string> = { 1: "grid-cols-1", 2: "grid-cols-2", 3: "grid-cols-3" };

export function DatasetPicker() {
  const router = useRouter();
  const [data, setData] = useState<DatasetsResponse | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ id: string; message: string } | null>(null);

  const load = useCallback(() => {
    getDatasets()
      .then((res) => {
        setData(res);
        setLoadError(null);
      })
      .catch((err) => setLoadError(errorMessage(err)));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function open(id: string) {
    if (pending) return;
    setPending(id);
    setFailed(null);
    try {
      await selectDataset(id);
      router.push("/dashboard");
      // Stay in the loading state until the dashboard replaces this page.
    } catch (err) {
      setFailed({ id, message: errorMessage(err) });
      setPending(null);
    }
  }

  if (loadError) {
    return (
      <div className="mt-12 flex max-w-[720px] items-start gap-4">
        <ErrorNote className="flex-1">{loadError}</ErrorNote>
        <Button
          variant="ghost"
          onClick={() => {
            setLoadError(null);
            load();
          }}
        >
          Try again
        </Button>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mt-12 grid grid-cols-2 gap-6" aria-busy="true" aria-label="Loading sample data">
        {[0, 1].map((i) => (
          <div key={i} className="card-pastel h-[300px] animate-pulse opacity-60" />
        ))}
      </div>
    );
  }

  if (data.datasets.length === 0) {
    return <p className="mt-12 text-muted">No sample data is available. Upload your own files below.</p>;
  }

  return (
    <ul className={`mt-12 grid gap-6 ${columns[data.datasets.length] ?? "grid-cols-3"}`}>
      {data.datasets.map((dataset, i) => (
        <DatasetCard
          key={dataset.id}
          dataset={dataset}
          fill={fills[i % fills.length]}
          active={data.active === dataset.id}
          loading={pending === dataset.id}
          disabled={pending !== null}
          error={failed?.id === dataset.id ? failed.message : null}
          onOpen={() => open(dataset.id)}
        />
      ))}
    </ul>
  );
}

function DatasetCard({
  dataset,
  fill,
  active,
  loading,
  disabled,
  error,
  onOpen,
}: {
  dataset: Dataset;
  fill: string;
  active: boolean;
  loading: boolean;
  disabled: boolean;
  error: string | null;
  onOpen: () => void;
}) {
  return (
    <li
      className={`${fill} flex min-h-[300px] flex-col p-8 transition-shadow duration-200 hover:shadow-[0_12px_32px_-16px_rgb(2_41_75/0.35)]`}
    >
      <div className="flex items-center gap-2">
        <span className="rounded-full border border-transparent bg-white/70 px-3 py-1 text-sm font-medium text-ink">
          {dataset.kind === "upload" ? "Your upload" : "Sample company"}
        </span>
        {active && (
          <span className="inline-flex items-center gap-2 rounded-full border border-ink/20 px-3 py-1 text-sm text-ink">
            <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-ink" />
            Loaded now
          </span>
        )}
      </div>

      <h3 className="headline mt-8 text-[32px] leading-[1.15]">
        <span className="text-lead">{dataset.description}</span>{" "}
        <span className="text-rest">{dataset.name}</span>
      </h3>

      <div className="mt-auto pt-10">
        {error && <ErrorNote className="mb-4">{error}</ErrorNote>}
        <Button onClick={onOpen} disabled={disabled} aria-busy={loading}>
          {loading ? (
            <>
              <Spinner />
              Loading forecast
            </>
          ) : (
            <>
              Open forecast
              <ArrowIcon />
            </>
          )}
        </Button>
      </div>
    </li>
  );
}
