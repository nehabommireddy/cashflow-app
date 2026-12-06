"use client";

import { useState } from "react";
import type { UploadFileReport, UploadResponse } from "@/lib/types";
import { AlertIcon } from "./icons";

function fileLabel(files: UploadFileReport[], key: string): string {
  return files.find((f) => f.file === key)?.filename ?? `${key}.csv`;
}

/** Problems grouped by file. Missing columns get their own callout at the top of each group. */
export function UploadErrors({ result }: { result: UploadResponse }) {
  const keys: string[] = [];
  for (const f of result.files) if (f.missing_columns.length > 0) keys.push(f.file);
  for (const e of result.errors) if (!keys.includes(e.file)) keys.push(e.file);
  const order = ["accounts", "transactions", "invoices"];
  keys.sort((a, b) => order.indexOf(a) - order.indexOf(b));

  return (
    <section
      role="alert"
      aria-labelledby="upload-errors-title"
      className="rounded-card border border-urgent/50 bg-page p-6"
    >
      <div className="flex items-center gap-3">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-urgent/15 px-3 py-1 text-sm font-medium text-urgent-ink">
          <AlertIcon />
          Needs fixing
        </span>
        <h4 id="upload-errors-title" className="font-display text-xl text-ink">
          These files can&apos;t be loaded yet
        </h4>
      </div>
      <p className="mt-2 text-sm text-muted">
        Fix the problems below in your files, choose them again, then check once more. Row 1 is the
        first row after the header.
      </p>

      <div className="mt-6 grid gap-4">
        {keys.map((key) => {
          const name = fileLabel(result.files, key);
          const missing = result.files.find((f) => f.file === key)?.missing_columns ?? [];
          // A missing column is already called out above the list; don't repeat it.
          const rows = result.errors.filter(
            (e) => e.file === key && !(e.row === null && e.column !== null && missing.includes(e.column)),
          );
          return (
            <div key={key} className="rounded-card bg-panel p-5">
              <h5 className="font-display text-base font-medium text-ink">{name}</h5>

              {missing.length > 0 && (
                <div className="mt-3 flex flex-wrap items-center gap-2 rounded-card border border-urgent/50 bg-urgent/10 px-4 py-3 text-urgent-ink">
                  <AlertIcon className="shrink-0" />
                  <span className="text-sm font-medium">
                    {missing.length === 1 ? "Missing column:" : "Missing columns:"}
                  </span>
                  {missing.map((col) => (
                    <code
                      key={col}
                      className="rounded-full border border-urgent/50 bg-page px-2.5 py-0.5 font-mono text-[13px]"
                    >
                      {col}
                    </code>
                  ))}
                </div>
              )}

              {rows.length > 0 && (
                <ul className="mt-3 divide-y divide-line text-sm">
                  {rows.map((e, i) => (
                    <li key={i} className="flex items-start gap-2 py-2.5">
                      <AlertIcon className="mt-0.5 shrink-0 text-urgent" />
                      <span className="text-ink">
                        <span className="money font-medium text-urgent-ink">
                          {[name, e.row !== null ? `row ${e.row}` : null, e.column].filter(Boolean).join(", ")}:
                        </span>{" "}
                        {e.message}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/** First rows of each file, one tab per file. */
export function FilePreviews({ files }: { files: UploadFileReport[] }) {
  const [selected, setSelected] = useState(files[0]?.file);
  const current = files.find((f) => f.file === selected) ?? files[0];
  if (!current) return null;

  return (
    <section aria-labelledby="preview-title" className="rounded-card border border-line bg-page p-6">
      <div className="flex items-center justify-between gap-6">
        <h4 id="preview-title" className="font-display text-xl text-ink">
          What we read
        </h4>
        <div role="tablist" aria-label="Uploaded files" className="flex gap-1 rounded-full bg-panel p-1">
          {files.map((f) => {
            const on = f.file === current.file;
            return (
              <button
                key={f.file}
                type="button"
                role="tab"
                id={`tab-${f.file}`}
                aria-selected={on}
                aria-controls="preview-panel"
                onClick={() => setSelected(f.file)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors duration-150 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${
                  on ? "bg-primary text-white" : "text-muted hover:text-ink"
                }`}
              >
                {f.missing_columns.length > 0 && (
                  <>
                    <AlertIcon className={on ? "text-white" : "text-urgent"} />
                    <span className="sr-only">Has missing columns: </span>
                  </>
                )}
                {f.filename}
              </button>
            );
          })}
        </div>
      </div>

      <div id="preview-panel" role="tabpanel" aria-labelledby={`tab-${current.file}`} className="mt-4">
        <p className="money text-sm text-muted">
          {current.row_count.toLocaleString("en-US")} {current.row_count === 1 ? "row" : "rows"},{" "}
          {current.columns.length} columns. Showing the first {current.preview.length}.
        </p>
        <div
          tabIndex={0}
          role="group"
          aria-label={`Preview of ${current.filename}`}
          className="mt-3 overflow-x-auto rounded-card border border-line focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          <table className="money w-full border-collapse text-left text-sm">
            <thead>
              <tr className="bg-panel">
                {current.columns.map((col) => (
                  <th
                    key={col}
                    scope="col"
                    className="border-b border-line px-4 py-2.5 font-mono text-xs font-medium whitespace-nowrap text-muted"
                  >
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {current.preview.map((row, i) => (
                <tr key={i} className="border-b border-line last:border-b-0">
                  {current.columns.map((col) => (
                    <td key={col} className="px-4 py-2.5 whitespace-nowrap text-ink">
                      {row[col] ? row[col] : <span className="text-muted">(blank)</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
