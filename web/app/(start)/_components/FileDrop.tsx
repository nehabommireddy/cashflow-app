"use client";

import { useId, useState } from "react";
import { AlertIcon, CheckIcon, FileIcon } from "./icons";

/** One compact file row. Click it to browse, or drop a .csv on it. */
export function FileDrop({
  label,
  hint,
  required,
  file,
  disabled,
  onChange,
}: {
  label: string;
  hint: string;
  required: boolean;
  file: File | null;
  disabled: boolean;
  onChange: (file: File | null) => void;
}) {
  const id = useId();
  const [over, setOver] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  function take(next: File | undefined) {
    if (!next) return;
    if (!next.name.toLowerCase().endsWith(".csv")) {
      setProblem(`${next.name} is not a .csv file.`);
      return;
    }
    setProblem(null);
    onChange(next);
  }

  return (
    <div>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!disabled) take(e.dataTransfer.files[0]);
        }}
        className={`flex items-center rounded-card border transition-colors duration-150 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink ${
          over
            ? "border-ink bg-accent/15"
            : file
              ? "border-line bg-panel/60"
              : "border-dashed border-line bg-white hover:border-ink/50"
        } ${disabled ? "opacity-60" : ""}`}
      >
        <label
          htmlFor={id}
          className={`flex min-w-0 flex-1 items-center gap-3 py-3 pl-3 ${
            file ? "pr-1" : "pr-3"
          } ${disabled ? "cursor-not-allowed" : "cursor-pointer"}`}
        >
          <span
            className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-btn transition-colors duration-150 ${
              file ? "bg-primary text-white" : "bg-panel text-muted"
            }`}
          >
            {file ? <CheckIcon /> : <FileIcon />}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-2">
              <span className="truncate font-mono text-[13px] font-medium text-ink">{label}</span>
              <span
                className={`shrink-0 rounded-full px-2 py-px text-[11px] font-medium ${
                  required ? "bg-primary text-white" : "border border-line text-muted"
                }`}
              >
                {required ? "Required" : "Optional"}
              </span>
            </span>
            <span className="mt-0.5 block truncate text-sm text-muted" title={file ? file.name : undefined}>
              {file ? (
                <>
                  <span className="sr-only">Added: </span>
                  <span className="text-ink">{file.name}</span>
                </>
              ) : (
                hint
              )}
            </span>
          </span>
          {!file && <span className="shrink-0 text-sm font-medium text-ink underline underline-offset-2">Browse</span>}
          <input
            id={id}
            type="file"
            accept=".csv,text/csv"
            disabled={disabled}
            className="sr-only"
            onChange={(e) => {
              take(e.target.files?.[0]);
              e.target.value = ""; // choosing the same file again still fires a change
            }}
          />
        </label>
        {file && (
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChange(null)}
            className="mr-3 shrink-0 rounded-sm text-sm text-muted underline underline-offset-2 transition-colors duration-150 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed"
          >
            Remove<span className="sr-only"> {file.name}</span>
          </button>
        )}
      </div>

      {problem && (
        <p role="alert" className="mt-2 flex items-start gap-1.5 text-sm text-urgent-ink">
          <AlertIcon className="mt-0.5 shrink-0" />
          <span>
            <span className="font-medium">Error: </span>
            {problem}
          </span>
        </p>
      )}
    </div>
  );
}
