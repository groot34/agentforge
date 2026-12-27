"use client";

/**
 * Ingestion form for every backend source.
 *
 * Method selection drives which fields are shown and which endpoint is called:
 * URL and GitHub repository go through the asynchronous job queue and are
 * followed by {@link JobStatusPanel}; pasted text and uploaded files go through
 * the synchronous endpoints and show their result inline.
 *
 * All input is validated before submission, the backend error message is shown
 * as-is (it is already the safe, user-facing `detail`), and the submit control
 * is disabled while a request is in flight.
 */

import { useState, type FormEvent } from "react";

import JobStatusPanel from "@/components/job-status";
import {
  ApiError,
  ingestFile,
  ingestText,
  submitGithubJob,
  submitUrlJob,
  type IngestResponse,
  type JobSubmission,
} from "@/lib/api";

type Method = "url" | "github" | "upload" | "text";

const TABS: { id: Method; label: string }[] = [
  { id: "url", label: "URL" },
  { id: "github", label: "GitHub repo" },
  { id: "upload", label: "File upload" },
  { id: "text", label: "Paste text" },
];

const HINTS: Record<Method, string> = {
  url: "Fetch a public documentation page and index its text. Runs as a background job.",
  github: "Index the text files of a public GitHub repository. Runs as a background job.",
  upload: "Upload a text-like file (txt, markdown, csv) to chunk, embed and store.",
  text: "Paste text to chunk, embed and store immediately.",
};

const INPUT_CLASS =
  "w-full rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500/60 focus:outline-none";

/** Return a validation message, or `null` when the input is usable. */
function validate(
  method: Method,
  fields: { url: string; repoUrl: string; text: string; file: File | null },
): string | null {
  if (method === "url") {
    const value = fields.url.trim();
    if (!value) return "Enter a URL to ingest.";
    let parsed: URL;
    try {
      parsed = new URL(value);
    } catch {
      return "Enter a valid URL, for example https://example.com/docs.";
    }
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return "Only http and https URLs are supported.";
    }
    return null;
  }
  if (method === "github") {
    if (!fields.repoUrl.trim())
      return "Enter a GitHub repository URL or owner/repo.";
    return null;
  }
  if (method === "upload") {
    if (!fields.file) return "Choose a file to upload.";
    return null;
  }
  if (!fields.text.trim()) return "Enter some text to ingest.";
  return null;
}

export default function IngestForm() {
  const [method, setMethod] = useState<Method>("url");
  const [url, setUrl] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [ref, setRef] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<IngestResponse | null>(null);
  const [job, setJob] = useState<JobSubmission | null>(null);

  function reset() {
    setResult(null);
    setJob(null);
    setError(null);
  }

  function selectMethod(next: Method) {
    if (next === method) return;
    setMethod(next);
    reset();
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const invalid = validate(method, { url, repoUrl, text, file });
    if (invalid) {
      setError(invalid);
      return;
    }

    setBusy(true);
    setError(null);
    setResult(null);
    setJob(null);
    try {
      if (method === "text") {
        setResult(await ingestText(text));
      } else if (method === "upload" && file) {
        setResult(await ingestFile(file));
      } else if (method === "url") {
        setJob(await submitUrlJob(url.trim()));
      } else {
        setJob(await submitGithubJob(repoUrl.trim(), ref.trim() || undefined));
      }
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "Submission failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  const submitLabel =
    method === "url" || method === "github"
      ? "Queue ingestion job"
      : "Ingest document";

  return (
    <div className="rounded-lg border border-zinc-800/70 bg-zinc-900/40 p-6">
      <div className="flex flex-wrap gap-2">
        {TABS.map((tab) => {
          const active = tab.id === method;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => selectMethod(tab.id)}
              aria-pressed={active}
              className={`rounded-md px-3 py-1.5 font-mono text-xs ring-1 transition-colors ${
                active
                  ? "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30"
                  : "bg-zinc-950/40 text-zinc-400 ring-zinc-800 hover:text-zinc-200"
              }`}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      <p className="mt-4 text-sm text-zinc-500">{HINTS[method]}</p>

      <form onSubmit={onSubmit} className="mt-5 space-y-4">
        {method === "url" && (
          <div>
            <label
              htmlFor="ingest-url"
              className="mb-1.5 block font-mono text-xs text-zinc-400"
            >
              URL
            </label>
            <input
              id="ingest-url"
              type="url"
              inputMode="url"
              autoComplete="off"
              placeholder="https://example.com/docs"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              disabled={busy}
              className={INPUT_CLASS}
            />
          </div>
        )}

        {method === "github" && (
          <>
            <div>
              <label
                htmlFor="ingest-repo"
                className="mb-1.5 block font-mono text-xs text-zinc-400"
              >
                Repository
              </label>
              <input
                id="ingest-repo"
                type="text"
                autoComplete="off"
                placeholder="https://github.com/owner/repo or owner/repo"
                value={repoUrl}
                onChange={(e) => setRepoUrl(e.target.value)}
                disabled={busy}
                className={INPUT_CLASS}
              />
            </div>
            <div>
              <label
                htmlFor="ingest-ref"
                className="mb-1.5 block font-mono text-xs text-zinc-400"
              >
                Ref <span className="text-zinc-600">(optional branch, tag or commit)</span>
              </label>
              <input
                id="ingest-ref"
                type="text"
                autoComplete="off"
                placeholder="main"
                value={ref}
                onChange={(e) => setRef(e.target.value)}
                disabled={busy}
                className={INPUT_CLASS}
              />
            </div>
          </>
        )}

        {method === "upload" && (
          <div>
            <label
              htmlFor="ingest-file"
              className="mb-1.5 block font-mono text-xs text-zinc-400"
            >
              File
            </label>
            <input
              id="ingest-file"
              type="file"
              accept=".txt,.md,.markdown,.csv,text/plain,text/markdown,text/csv"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              disabled={busy}
              className="block w-full cursor-pointer rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-sm text-zinc-400 file:mr-3 file:rounded file:border-0 file:bg-zinc-800 file:px-3 file:py-1 file:font-mono file:text-xs file:text-zinc-200"
            />
          </div>
        )}

        {method === "text" && (
          <div>
            <label
              htmlFor="ingest-text"
              className="mb-1.5 block font-mono text-xs text-zinc-400"
            >
              Text
            </label>
            <textarea
              id="ingest-text"
              rows={8}
              placeholder="Paste the document text here..."
              value={text}
              onChange={(e) => setText(e.target.value)}
              disabled={busy}
              className={`${INPUT_CLASS} resize-y font-mono`}
            />
          </div>
        )}

        <button
          type="submit"
          disabled={busy}
          className="inline-flex items-center gap-2 rounded-md bg-emerald-500/10 px-5 py-2 font-mono text-sm font-semibold text-emerald-300 ring-1 ring-emerald-500/30 hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy && (
            <span
              className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
              aria-hidden="true"
            />
          )}
          {busy ? "Submitting..." : submitLabel}
        </button>
      </form>

      {error && (
        <p className="mt-4 rounded-md border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm text-red-300">
          {error}
        </p>
      )}

      {result && (
        <div className="mt-4 rounded-md border border-emerald-500/30 bg-emerald-500/5 px-4 py-3">
          <p className="text-sm text-emerald-300">
            Ingested {result.chunks} chunk{result.chunks === 1 ? "" : "s"}.
          </p>
          <p className="mt-1 font-mono text-xs text-zinc-400">
            document_id: <span className="text-zinc-300">{result.document_id}</span>
          </p>
          <button
            type="button"
            onClick={reset}
            className="mt-3 rounded-md bg-emerald-500/10 px-4 py-2 font-mono text-xs font-semibold text-emerald-300 ring-1 ring-emerald-500/30 hover:bg-emerald-500/20"
          >
            Ingest another source
          </button>
        </div>
      )}

      {job && (
        <div className="mt-4">
          <JobStatusPanel
            jobId={job.job_id}
            deduplicated={job.deduplicated}
            onReset={reset}
          />
        </div>
      )}
    </div>
  );
}
