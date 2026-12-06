"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/Button";
import { uploadFiles } from "@/lib/api";
import type { AccountType, UploadFiles, UploadResponse } from "@/lib/types";
import { AccountTagger } from "./AccountTagger";
import { errorMessage } from "./DatasetPicker";
import { FileDrop } from "./FileDrop";
import { ArrowIcon, CheckIcon, ErrorNote, Spinner } from "./icons";
import { FilePreviews, UploadErrors } from "./UploadReport";

type FileKey = "accounts" | "transactions" | "invoices";

const slots: { key: FileKey; label: string; hint: string; required: boolean }[] = [
  { key: "accounts", label: "accounts.csv", hint: "One row per account with its balance.", required: true },
  {
    key: "transactions",
    label: "transactions.csv",
    hint: "Completed and scheduled money movements.",
    required: true,
  },
  { key: "invoices", label: "invoices.csv", hint: "Issued invoices and supplier bills.", required: false },
];

function StepTitle({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <h3 className="flex items-center gap-3 font-display text-xl text-ink">
      <span className="money inline-flex h-7 w-7 items-center justify-center rounded-full border border-ink/30 text-sm">
        {n}
      </span>
      {children}
    </h3>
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
  const resultRef = useRef<HTMLDivElement>(null);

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

  return (
    <div className="mt-12">
      <StepTitle n={1}>Choose your files</StepTitle>
      <div className="mt-5 grid grid-cols-3 gap-5">
        {slots.map((slot) => (
          <FileDrop
            key={slot.key}
            label={slot.label}
            hint={slot.hint}
            required={slot.required}
            file={files[slot.key]}
            disabled={busy !== null}
            onChange={(file) => setFile(slot.key, file)}
          />
        ))}
      </div>

      <div className="mt-4 flex items-center gap-4">
        <Button onClick={() => send("check")} disabled={!ready || busy !== null} aria-busy={busy === "check"}>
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
            ? "Nothing is loaded until you confirm the account types."
            : "Add accounts.csv and transactions.csv to continue."}
        </p>
      </div>

      {requestError && <ErrorNote className="mt-5 max-w-[720px]">{requestError}</ErrorNote>}

      {result && (
        <div ref={resultRef} className="mt-14 scroll-mt-8" aria-live="polite">
          <div className="flex items-center gap-4">
            <StepTitle n={2}>Review what we read</StepTitle>
            {result.status !== "invalid" && (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-safe/20 px-3 py-1 text-sm font-medium text-safe-ink">
                <CheckIcon />
                Files look good
              </span>
            )}
          </div>

          <div className="mt-5 grid gap-5">
            {result.status === "invalid" && <UploadErrors result={result} />}
            {result.files.length > 0 && <FilePreviews files={result.files} />}
          </div>

          {canTag && (
            <>
              <div className="mt-14">
                <StepTitle n={3}>Tag your accounts</StepTitle>
              </div>
              <div className="mt-5">
                <AccountTagger
                  accounts={result.accounts}
                  tags={tags}
                  disabled={busy !== null}
                  onChange={(id, type) => setTags((t) => ({ ...t, [id]: type }))}
                />
              </div>

              <div className="mt-6 flex items-center gap-4">
                <Button
                  variant="accent"
                  className="h-12 px-6 text-base"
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
          )}
        </div>
      )}
    </div>
  );
}
