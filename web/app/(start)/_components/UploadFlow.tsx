"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { uploadFiles } from "@/lib/api";
import type { AccountType, UploadFiles, UploadResponse } from "@/lib/types";
import { AccountTagger } from "./AccountTagger";
import { errorMessage } from "./DatasetList";
import { FileDrop } from "./FileDrop";
import { ArrowIcon, CheckIcon, ErrorNote, Spinner } from "./icons";
import { FilePreviews, UploadErrors } from "./UploadReport";

type FileKey = "accounts" | "transactions" | "invoices";

const slots: { key: FileKey; label: string; hint: string; required: boolean }[] = [
  { key: "accounts", label: "accounts.csv", hint: "Accounts and balances", required: true },
  {
    key: "transactions",
    label: "transactions.csv",
    hint: "Past and scheduled payments",
    required: true,
  },
  { key: "invoices", label: "invoices.csv", hint: "Invoices and supplier bills", required: false },
];

type StepState = "upcoming" | "active" | "done";

const badge: Record<StepState, string> = {
  upcoming: "border border-line text-muted",
  active: "bg-linear-to-br from-cyan-pale to-lavender text-ink",
  done: "bg-primary text-white",
};

/** One numbered row of the workflow: the step on the left, its controls on the right. */
function Step({
  n,
  title,
  note,
  state,
  children,
  ref,
}: {
  n: number;
  title: string;
  note: string;
  state: StepState;
  children?: React.ReactNode;
  ref?: React.Ref<HTMLLIElement>;
}) {
  return (
    <li
      ref={ref}
      aria-current={state === "active" ? "step" : undefined}
      className="grid scroll-mt-20 grid-cols-[248px_minmax(0,1fr)] gap-8 px-6 py-6"
    >
      <div className="flex items-start gap-3">
        <span
          className={`money inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-sm font-medium transition-colors duration-200 ${badge[state]}`}
        >
          {state === "done" ? <CheckIcon /> : n}
        </span>
        <div>
          <h3 className={`font-display text-base font-medium ${state === "upcoming" ? "text-muted" : "text-ink"}`}>
            {title}
            {state === "done" && <span className="sr-only"> (done)</span>}
          </h3>
          <p className="mt-1 text-sm leading-relaxed text-muted">{note}</p>
        </div>
      </div>
      <div className="min-w-0">{children}</div>
    </li>
  );
}

export function UploadFlow() {
  const router = useRouter();
  const [files, setFiles] = useState<Record<FileKey, File | null>>({
    accounts: null,
    transactions: null,
    invoices: null,
  });
  const [result, setResult] = useState<UploadResponse | null>(null);
  const [tags, setTags] = useState<Record<string, AccountType>>({});
  const [busy, setBusy] = useState<"check" | "load" | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [fetching, setFetching] = useState(false);
  const resultRef = useRef<HTMLLIElement>(null);

  // A file dropped beside a drop zone would otherwise make the browser open it and leave the page.
  useEffect(() => {
    const stop = (e: DragEvent) => e.preventDefault();
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => {
      window.removeEventListener("dragover", stop);
      window.removeEventListener("drop", stop);
    };
  }, []);

  useEffect(() => {
    if (!result) return;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    resultRef.current?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
  }, [result]);

  const ready = files.accounts !== null && files.transactions !== null;
  const hasOperating = Object.values(tags).includes("operating");
  const canTag = result !== null && result.status !== "invalid" && result.accounts.length > 0;

  function setFile(key: FileKey, file: File | null) {
    setFiles((f) => ({ ...f, [key]: file }));
    // The report describes the old files, so it goes when a file changes.
    setResult(null);
    setRequestError(null);
  }

  /** Fills the three rows with the sample CSV files served with the app. */
  async function addSamples() {
    if (fetching || busy) return;
    setFetching(true);
    setRequestError(null);
    try {
      const entries = await Promise.all(
        slots.map(async (slot) => {
          const res = await fetch(`/sample-files/${slot.label}`);
          if (!res.ok) throw new Error(slot.label);
          return [slot.key, new File([await res.blob()], slot.label, { type: "text/csv" })] as const;
        }),
      );
      setFiles(Object.fromEntries(entries) as Record<FileKey, File>);
      setResult(null);
    } catch {
      setRequestError("The sample files could not be fetched. Add your own files instead.");
    } finally {
      setFetching(false);
    }
  }

  async function send(step: "check" | "load") {
    if (!files.accounts || !files.transactions || busy) return;
    const payload: UploadFiles = {
      accounts: files.accounts,
      transactions: files.transactions,
      invoices: files.invoices,
    };
    setBusy(step);
    setRequestError(null);
    try {
      const res = await uploadFiles(payload, step === "load" ? tags : undefined);
      if (res.status === "loaded") {
        router.push("/dashboard");
        return; // keep the button busy until the dashboard takes over
      }
      setResult(res);
      if (step === "check") {
        setTags(Object.fromEntries(res.accounts.map((a) => [a.account_id, a.suggested_type])));
      }
      setBusy(null);
    } catch (err) {
      setRequestError(errorMessage(err));
      setBusy(null);
    }
  }

  const valid = result !== null && result.status !== "invalid";

  return (
    <section
      id="upload"
      aria-labelledby="upload-title"
      className="mt-6 scroll-mt-20 overflow-hidden rounded-card border border-line bg-white"
    >
      <div className="flex items-baseline justify-between gap-6 border-b border-line bg-panel px-6 py-4">
        <h2 id="upload-title" className="font-display text-lg font-medium tracking-[-0.02em] text-ink">
          Import files
        </h2>
        <p className="text-sm text-muted">
          CSV exports from your bank and billing tools. Nothing is loaded until you confirm which accounts are
          operating cash.
        </p>
      </div>

      <ol className="divide-y divide-line">
        <Step
          n={1}
          title="Add files"
          note="Drop each file on its row or browse for it."
          state={valid ? "done" : "active"}
        >
          <div className="grid grid-cols-3 gap-3">
            {slots.map((slot) => (
              <FileDrop
                key={slot.key}
                label={slot.label}
                hint={slot.hint}
                required={slot.required}
                file={files[slot.key]}
                disabled={busy !== null || fetching}
                onChange={(file) => setFile(slot.key, file)}
              />
            ))}
          </div>

          <div className="mt-4 flex items-center gap-4">
            <Button
              variant={result ? "ghost" : "primary"}
              onClick={() => send("check")}
              disabled={!ready || busy !== null}
              aria-busy={busy === "check"}
            >
              {busy === "check" ? (
                <>
                  <Spinner />
                  Checking files
                </>
              ) : result ? (
                "Check again"
              ) : (
                "Check files"
              )}
            </Button>
            <p className="text-sm text-muted">
              {ready
                ? "Checking reads the files and shows what was found. It does not load them."
                : "Add accounts.csv and transactions.csv to continue."}
            </p>
            {!ready && (
              <Button variant="ghost" className="ml-auto shrink-0" onClick={addSamples} disabled={fetching} aria-busy={fetching}>
                {fetching ? (
                  <>
                    <Spinner />
                    Fetching
                  </>
                ) : (
                  "Use sample files"
                )}
              </Button>
            )}
          </div>

          {requestError && <ErrorNote className="mt-4 max-w-[720px]">{requestError}</ErrorNote>}
        </Step>

        <Step
          ref={resultRef}
          n={2}
          title="Review"
          note={
            result === null
              ? "A preview of each file and any problems found, grouped by file."
              : valid
                ? "The first rows of each file as they were read."
                : "Fix the problems in your files, add them again, then check once more."
          }
          state={result === null ? "upcoming" : valid ? "done" : "active"}
        >
          {result ? (
            <div aria-live="polite" className="grid gap-4">
              {valid && (
                <p className="inline-flex items-center gap-1.5 justify-self-start rounded-full bg-safe/20 px-3 py-1 text-sm font-medium text-safe-ink">
                  <CheckIcon />
                  Files look good
                </p>
              )}
              {result.status === "invalid" && <UploadErrors result={result} />}
              {result.files.length > 0 && <FilePreviews files={result.files} />}
            </div>
          ) : (
            <p className="pt-1 text-sm text-muted">Available after the files are checked.</p>
          )}
        </Step>

        <Step
          n={3}
          title="Tag accounts and load"
          note="Only accounts tagged Operating feed the forecast. Customer funds are never counted."
          state={canTag ? "active" : "upcoming"}
        >
          {canTag ? (
            <>
              <AccountTagger
                accounts={result.accounts}
                tags={tags}
                disabled={busy !== null}
                onChange={(id, type) => setTags((t) => ({ ...t, [id]: type }))}
              />

              <div className="mt-4 flex items-center gap-4">
                <Button
                  variant="accent"
                  onClick={() => send("load")}
                  disabled={!hasOperating || busy !== null}
                  aria-busy={busy === "load"}
                  aria-describedby={hasOperating ? undefined : "operating-required"}
                >
                  {busy === "load" ? (
                    <>
                      <Spinner />
                      Loading forecast
                    </>
                  ) : (
                    <>
                      Load and forecast
                      <ArrowIcon />
                    </>
                  )}
                </Button>
                {!hasOperating && (
                  <p id="operating-required" role="status" className="text-sm font-medium text-urgent-ink">
                    Mark at least one account as Operating to continue.
                  </p>
                )}
              </div>
            </>
          ) : (
            <p className="pt-1 text-sm text-muted">Available after the files pass the check.</p>
          )}
        </Step>
      </ol>
    </section>
  );
}
