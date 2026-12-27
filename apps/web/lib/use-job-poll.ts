"use client";

/**
 * Poll a background ingestion job until it reaches a terminal state.
 *
 * Guarantees:
 * - polls `GET /jobs/{job_id}` on an interval while the job is non-terminal;
 * - **stops** as soon as the backend reports `complete` or `failed`, when the
 *   result is gone (`404`), or on a transport error — it never claims a job is
 *   finished before the backend confirms it;
 * - **never overlaps** requests: a tick is skipped while one is in flight;
 * - **stops on unmount**: the in-flight request is aborted and the timer cleared;
 * - treats a `404` (expired/unknown job) as its own terminal state, distinct
 *   from a failed job, and exposes `retry()` to resume after a transport error.
 *
 * The result is stored together with the job id it belongs to, so switching to
 * a different job reads as a fresh, empty state without a synchronous
 * `setState` in the effect body (which React discourages).
 */

import { useCallback, useEffect, useState } from "react";

import { ApiError, getJobStatus, type JobStatus } from "@/lib/api";

export interface JobPollState {
  /** Last known job view, or `null` before the first successful poll. */
  job: JobStatus | null;
  /** The job id is unknown or its result expired (backend `404`). */
  expired: boolean;
  /** A transport error message (network/timeout/5xx) that stopped polling. */
  error: string | null;
  /** Resume polling after a transient error. */
  retry: () => void;
}

interface PollResult {
  job: JobStatus | null;
  expired: boolean;
  error: string | null;
}

const IDLE: PollResult = { job: null, expired: false, error: null };
const DEFAULT_INTERVAL_MS = 2000;

function isTerminal(status: JobStatus["status"]): boolean {
  return status === "complete" || status === "failed";
}

export function useJobPoll(
  jobId: string | null,
  intervalMs: number = DEFAULT_INTERVAL_MS,
): JobPollState {
  const [stored, setStored] = useState<{ id: string | null; result: PollResult }>(
    { id: jobId, result: IDLE },
  );
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!jobId) return;
    const id = jobId;
    let cancelled = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const controller = new AbortController();

    async function tick() {
      if (cancelled || inFlight) return;
      inFlight = true;
      let stop = false;
      try {
        const view = await getJobStatus(id, controller.signal);
        if (cancelled) return;
        setStored({ id, result: { job: view, expired: false, error: null } });
        stop = isTerminal(view.status);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 404) {
          setStored({ id, result: { job: null, expired: true, error: null } });
        } else {
          setStored({
            id,
            result: {
              job: null,
              expired: false,
              error:
                err instanceof Error
                  ? err.message
                  : "Could not read the job status.",
            },
          });
        }
        stop = true;
      } finally {
        inFlight = false;
      }
      if (!cancelled && !stop) {
        timer = setTimeout(tick, intervalMs);
      }
    }

    void tick();

    return () => {
      cancelled = true;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [jobId, intervalMs, attempt]);

  const retry = useCallback(() => {
    setStored({ id: jobId, result: IDLE });
    setAttempt((n) => n + 1);
  }, [jobId]);

  const current = stored.id === jobId ? stored.result : IDLE;
  return {
    job: current.job,
    expired: current.expired,
    error: current.error,
    retry,
  };
}
