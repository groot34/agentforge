"use client";

/**
 * Live status panel for one asynchronous ingestion job.
 *
 * It calls {@link useJobPoll} to follow `GET /jobs/{job_id}` and renders the
 * backend-reported state. It shows a spinner while queued/running, a result
 * summary on `complete`, the safe failure reason on `failed`, and a distinct
 * message when the job id is unknown or its result expired. A terminal job, an
 * expired id and a transport error all offer a way to ingest another source.
 */

import { useJobPoll } from "@/lib/use-job-poll";
import type { JobState } from "@/lib/api";

const STATUS_STYLES: Record<
  JobState,
  { label: string; pill: string; dot: string }
> = {
  queued: {
    label: "Queued",
    pill: "bg-amber-500/10 text-amber-300 ring-amber-500/30",
    dot: "bg-amber-400",
  },
  running: {
    label: "Running",
    pill: "bg-sky-500/10 text-sky-300 ring-sky-500/30",
    dot: "bg-sky-400",
  },
  complete: {
    label: "Complete",
    pill: "bg-emerald-500/10 text-emerald-300 ring-emerald-500/30",
    dot: "bg-emerald-400",
  },
  failed: {
    label: "Failed",
    pill: "bg-red-500/10 text-red-300 ring-red-500/30",
    dot: "bg-red-400",
  },
  not_found: {
    label: "Not found",
    pill: "bg-zinc-700/40 text-zinc-300 ring-zinc-600/40",
    dot: "bg-zinc-400",
  },
};

/** Result fields worth showing, in display order (a subset may be present). */
const RESULT_ROWS: { key: string; label: string }[] = [
  { key: "document_id", label: "Document ID" },
  { key: "chunks", label: "Chunks" },
  { key: "repository_url", label: "Repository" },
  { key: "files_processed", label: "Files processed" },
  { key: "files_selected", label: "Files selected" },
  { key: "files_failed", label: "Files failed" },
  { key: "total_chunks", label: "Total chunks" },
];

function resultRows(result: Record<string, unknown>) {
  return RESULT_ROWS.filter(({ key }) => result[key] !== undefined).map(
    ({ key, label }) => ({ label, value: String(result[key]) }),
  );
}

function Spinner() {
  return (
    <span
      className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
      aria-hidden="true"
    />
  );
}

interface JobStatusPanelProps {
  jobId: string;
  /** True when this submission reused an already-queued identical job. */
  deduplicated?: boolean;
  /** Return to the form to submit another source. */
  onReset: () => void;
}

export default function JobStatusPanel({
  jobId,
  deduplicated = false,
  onReset,
}: JobStatusPanelProps) {
  const { job, expired, error, retry } = useJobPoll(jobId);

  const statusKey: JobState = job?.status ?? "queued";
  const style = STATUS_STYLES[statusKey];
  const isBusy = !expired && !error && (!job || statusKey === "queued" || statusKey === "running");
  const isTerminal = expired || Boolean(error) || (job !== null && !isBusy);

  return (
    <div className="rounded-lg border border-zinc-800/70 bg-zinc-900/40 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 font-mono text-xs text-zinc-400">
          <span className="text-emerald-400">{"// job"}</span>
          <span className="truncate" title={jobId}>
            {jobId}
          </span>
        </div>
        {!expired && !error && (
          <span
            className={`flex items-center gap-2 rounded-md px-2.5 py-1 font-mono text-xs ring-1 ${style.pill}`}
          >
            {isBusy ? (
              <Spinner />
            ) : (
              <span className={`inline-block h-2 w-2 rounded-full ${style.dot}`} />
            )}
            {style.label}
          </span>
        )}
      </div>

      {deduplicated && (
        <p className="mt-3 font-mono text-xs text-amber-300/90">
          An identical job was already queued; tracking the existing one.
        </p>
      )}

      <div className="mt-4 text-sm">
        {expired && (
          <p className="text-zinc-400">
            This job is unknown or its result has expired. Submit the source
            again to start a new job.
          </p>
        )}

        {error && (
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-red-300">{error}</p>
            <button
              type="button"
              onClick={retry}
              className="rounded-md border border-zinc-700 px-3 py-1 font-mono text-xs text-zinc-200 hover:border-emerald-500/60 hover:text-emerald-300"
            >
              Retry
            </button>
          </div>
        )}

        {!expired && !error && isBusy && (
          <p className="text-zinc-400">
            {statusKey === "queued"
              ? "Waiting for a worker to pick up this job."
              : "Fetching and indexing the source."}
          </p>
        )}

        {!expired && !error && job?.status === "complete" && (
          <div>
            <p className="text-emerald-300">Ingestion complete.</p>
            {job.result && (
              <dl className="mt-3 grid grid-cols-1 gap-x-6 gap-y-1.5 sm:grid-cols-2">
                {resultRows(job.result).map(({ label, value }) => (
                  <div key={label} className="flex justify-between gap-4">
                    <dt className="font-mono text-xs text-zinc-500">{label}</dt>
                    <dd className="truncate font-mono text-xs text-zinc-300" title={value}>
                      {value}
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </div>
        )}

        {!expired && !error && job?.status === "failed" && (
          <p className="text-red-300">
            {job.error ?? "The job could not be completed."}
          </p>
        )}
      </div>

      {isTerminal && (
        <button
          type="button"
          onClick={onReset}
          className="mt-5 rounded-md bg-emerald-500/10 px-4 py-2 font-mono text-xs font-semibold text-emerald-300 ring-1 ring-emerald-500/30 hover:bg-emerald-500/20"
        >
          Ingest another source
        </button>
      )}
    </div>
  );
}
