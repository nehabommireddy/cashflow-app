"use client";

import { useCallback, useEffect, useState } from "react";
import { AppNav } from "@/components/AppNav";
import { ApiError, getDatasets, getSummary } from "@/lib/api";
import type { DatasetsResponse, Summary } from "@/lib/types";
import { CurrentDataset } from "./CurrentDataset";
import { DatasetList, errorMessage } from "./DatasetList";
import { UploadFlow } from "./UploadFlow";

type Loaded = {
  datasets: DatasetsResponse;
  /** Null when nothing is loaded. */
  summary: Summary | null;
  /** Set when a dataset is loaded but its figures could not be read. */
  summaryError: string | null;
};

async function fetchAll(): Promise<Loaded> {
  const datasets = await getDatasets();
  if (!datasets.active) return { datasets, summary: null, summaryError: null };
  try {
    return { datasets, summary: await getSummary(), summaryError: null };
  } catch (err) {
    if (err instanceof ApiError && err.code === "no_dataset") {
      return { datasets: { ...datasets, active: null }, summary: null, summaryError: null };
    }
    return { datasets, summary: null, summaryError: errorMessage(err) };
  }
}

export function DataWorkspace() {
  const [data, setData] = useState<Loaded | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  const load = useCallback(() => {
    fetchAll()
      .then((res) => {
        setData(res);
        setLoadError(null);
      })
      .catch((err) => setLoadError(errorMessage(err)));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const retry = () => {
    setLoadError(null);
    setData(null);
    load();
  };

  const summary = data?.summary ?? null;
  const active = data?.datasets.datasets.find((d) => d.id === data.datasets.active) ?? null;

  return (
    <div className="flex min-h-screen flex-col bg-page text-ink">
      <AppNav
        context={summary ? { company: summary.company, asOf: summary.as_of } : null}
        pending={data === null && loadError === null}
      />

      <main className="mx-auto w-full max-w-[1440px] px-8 pt-8 pb-16">
        <header>
          <h1 className="headline text-[32px] text-ink">Data</h1>
          <p className="mt-2 text-sm text-muted">
            The accounts, transactions and invoices behind the forecast. Load a sample dataset or upload
            your own CSV files.
          </p>
        </header>

        <div className="mt-6 grid grid-cols-[minmax(0,5fr)_minmax(0,7fr)] items-stretch gap-6">
          <CurrentDataset
            loading={data === null && loadError === null}
            summary={summary}
            description={active?.description ?? null}
            error={loadError ?? data?.summaryError ?? null}
            onRetry={retry}
          />
          <DatasetList data={data?.datasets ?? null} error={loadError} onRetry={retry} />
        </div>

        <UploadFlow />
      </main>
    </div>
  );
}
