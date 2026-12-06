"use client";

import { useId, useState } from "react";
import { AlertIcon, FileIcon, UploadIcon } from "./icons";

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
      <label
        htmlFor={id}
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
        className={`group flex min-h-[168px] cursor-pointer flex-col rounded-card border bg-page p-5 transition-colors duration-150 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-ink ${
          over ? "border-ink bg-accent/15" : file ? "border-ink/40" : "border-dashed border-line hover:border-ink/50"
        } ${disabled ? "cursor-not-allowed opacity-60" : ""}`}
      >
        <span className="flex items-center justify-between gap-3">
          <span className="font-display text-lg text-ink">{label}</span>
          <span
            className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
              required ? "bg-primary text-white" : "border border-line text-muted"
            }`}
          >
            {required ? "Required" : "Optional"}
          </span>
        </span>
        <span className="mt-1 text-sm text-muted">{hint}</span>

        <span className="mt-auto flex items-center gap-2 pt-6 text-sm">
          {file ? (
            <>
              <FileIcon className="shrink-0 text-ink" />
              <span className="truncate font-medium text-ink" title={file.name}>
                {file.name}
              </span>
            </>
          ) : (
            <>
              <UploadIcon className="shrink-0 text-muted" />
              <span className="text-muted">
                Drop the file here or <span className="text-ink underline underline-offset-2">browse</span>
              </span>
            </>
          )}
        </span>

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

      <div className="mt-2 flex min-h-5 items-start justify-between gap-3 text-sm">
        {problem ? (
          <p role="alert" className="flex items-start gap-1.5 text-urgent-ink">
            <AlertIcon className="mt-0.5 shrink-0" />
            <span>
              <span className="font-medium">Error: </span>
              {problem}
            </span>
          </p>
        ) : (
          <span />
        )}
        {file && !disabled && (
          <button
            type="button"
            onClick={() => onChange(null)}
            className="shrink-0 rounded-sm text-muted underline underline-offset-2 transition-colors duration-150 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            Remove<span className="sr-only"> {file.name}</span>
          </button>
        )}
      </div>
    </div>
  );
}
