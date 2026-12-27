/**
 * Typed client for the AgentForge FastAPI backend.
 *
 * This is the single place that knows the backend base URL, the request/
 * response shapes and how a FastAPI error becomes a message a user can read.
 * Components import these functions instead of calling `fetch` directly, so no
 * endpoint URL or error-handling detail is duplicated across the UI.
 *
 * Endpoints wrapped here (see `services/api/app/routers/`):
 *   - `POST /documents/ingest`      synchronous text ingestion
 *   - `POST /documents/upload`      synchronous file ingestion (multipart)
 *   - `POST /jobs/ingest/url`       asynchronous URL ingestion (202 + job id)
 *   - `POST /jobs/ingest/github`    asynchronous GitHub ingestion (202 + job id)
 *   - `GET  /jobs/{job_id}`         job status / result / safe error
 *   - `POST /chat/ask`              retrieval-augmented question answering
 *
 * Text and file sources stay on the synchronous endpoints; URL and GitHub use
 * the asynchronous job queue (their fetching is the slow part). This mirrors
 * exactly what the backend offers — no contract is invented here.
 */

/** Backend base URL, overridable at build time via `NEXT_PUBLIC_API_URL`. */
export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Synchronous embedding can be slow on CPU, so ingestion gets a long budget. */
const INGEST_TIMEOUT_MS = 120_000;
/** RAG generation runs the local chat model on CPU, so it needs a long budget too. */
const ASK_TIMEOUT_MS = 120_000;
/** Job submission and status polling are cheap; a short timeout surfaces issues. */
const DEFAULT_TIMEOUT_MS = 20_000;

/** A failed backend call: a non-2xx response or a transport failure. */
export class ApiError extends Error {
  /** HTTP status, or `0` when the request never reached the backend. */
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface IngestResponse {
  document_id: string;
  chunks: number;
  point_ids: string[];
}

export interface GitHubFileResult {
  path: string;
  document_id: string | null;
  chunks: number;
  reason: string | null;
}

export interface GitHubIngestResponse {
  repository_url: string;
  owner: string;
  repository: string;
  ref: string;
  commit_sha: string;
  files_selected: number;
  files_processed: number;
  files_skipped: number;
  files_failed: number;
  files_excluded: number;
  total_chunks: number;
  limit_reached: boolean;
  documents: GitHubFileResult[];
  skipped: GitHubFileResult[];
  failed: GitHubFileResult[];
}

/** Returned by `202` on job submission (see `JobSubmissionResponse`). */
export interface JobSubmission {
  job_id: string;
  status: string;
  deduplicated: boolean;
}

/**
 * Job states the status endpoint can report. `not_found` is surfaced by the
 * backend as a `404`, so the client never receives it inside a body — it is
 * kept here only for completeness.
 */
export type JobState = "queued" | "running" | "complete" | "failed" | "not_found";

export interface JobStatus {
  job_id: string;
  status: JobState;
  result: Record<string, unknown> | null;
  error: string | null;
}

/**
 * One citation for a chunk that grounded a RAG answer (`SourceModel` on the
 * backend). `metadata` carries the chunk's caller/provenance metadata, e.g. the
 * GitHub `file_path` / `repository_*` keys; it is never fabricated by the UI.
 */
export interface AnswerSource {
  document_id: string | null;
  chunk_index: number | null;
  score: number;
  point_id: string | number;
  metadata: Record<string, unknown>;
}

/** Response body of `POST /chat/ask` (`AskResponse` on the backend). */
export interface AskResponse {
  answer: string;
  sources: AnswerSource[];
  model: string;
}

interface RequestOptions {
  method?: string;
  body?: BodyInit;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
}

/** Cap an echoed backend body so an unexpected payload cannot flood the UI. */
const MAX_ERROR_BODY = 300;

/** Turn a FastAPI error body into a single readable message. */
async function readErrorMessage(response: Response): Promise<string> {
  const fallback = `Request failed (${response.status} ${response.statusText})`.trim();
  let text: string;
  try {
    text = await response.text();
  } catch {
    return fallback;
  }
  if (!text) return fallback;
  try {
    const data = JSON.parse(text) as { detail?: unknown };
    const { detail } = data;
    if (typeof detail === "string" && detail.trim()) return detail;
    // FastAPI validation errors: detail is a list of {msg, loc, ...}.
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) =>
          item && typeof item === "object" && typeof (item as { msg?: unknown }).msg === "string"
            ? (item as { msg: string }).msg
            : null,
        )
        .filter((msg): msg is string => Boolean(msg));
      if (messages.length) return messages.join("; ");
    }
  } catch {
    // Not JSON — fall through and echo the raw text (bounded).
  }
  return text.length > MAX_ERROR_BODY ? `${text.slice(0, MAX_ERROR_BODY)}...` : text;
}

/** A friendly message for a request that never produced a response. */
function transportMessage(error: unknown): string {
  if (error instanceof DOMException && error.name === "TimeoutError") {
    return "The request timed out. Is the backend running and responsive?";
  }
  return "Could not reach the backend. Is it running and reachable?";
}

/**
 * Perform a request and return the parsed body.
 *
 * Network failures, timeouts and non-2xx responses all become an `ApiError`
 * with a user-safe message; a caller-supplied `signal` cancels the request on
 * unmount, and the timeout is enforced independently.
 */
async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    headers,
    signal,
    timeoutMs = DEFAULT_TIMEOUT_MS,
  } = options;
  const timeout = AbortSignal.timeout(timeoutMs);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      body,
      headers,
      cache: "no-store",
      signal: combined,
    });
  } catch (error) {
    throw new ApiError(transportMessage(error), 0);
  }

  if (!response.ok) {
    throw new ApiError(await readErrorMessage(response), response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const JSON_HEADERS = { "Content-Type": "application/json" };

/** Synchronously ingest pasted text; resolves once it is chunked and stored. */
export function ingestText(
  text: string,
  documentId?: string,
  signal?: AbortSignal,
): Promise<IngestResponse> {
  return request<IngestResponse>("/documents/ingest", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ text, document_id: documentId ?? null, metadata: {} }),
    signal,
    timeoutMs: INGEST_TIMEOUT_MS,
  });
}

/** Synchronously ingest an uploaded text-like file via multipart form data. */
export function ingestFile(
  file: File,
  documentId?: string,
  signal?: AbortSignal,
): Promise<IngestResponse> {
  const form = new FormData();
  form.append("file", file);
  if (documentId) form.append("document_id", documentId);
  return request<IngestResponse>("/documents/upload", {
    method: "POST",
    body: form,
    signal,
    timeoutMs: INGEST_TIMEOUT_MS,
  });
}

/** Queue an asynchronous URL ingestion; returns the job id to poll. */
export function submitUrlJob(
  url: string,
  signal?: AbortSignal,
): Promise<JobSubmission> {
  return request<JobSubmission>("/jobs/ingest/url", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({ url, document_id: null, metadata: {} }),
    signal,
  });
}

/** Queue an asynchronous GitHub repository ingestion; returns the job id. */
export function submitGithubJob(
  repositoryUrl: string,
  ref?: string,
  signal?: AbortSignal,
): Promise<JobSubmission> {
  return request<JobSubmission>("/jobs/ingest/github", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({
      repository_url: repositoryUrl,
      ref: ref || null,
      document_id: null,
      metadata: {},
    }),
    signal,
  });
}

/** Fetch a job's current status, result summary or safe failure reason. */
export function getJobStatus(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobStatus> {
  return request<JobStatus>(`/jobs/${encodeURIComponent(jobId)}`, { signal });
}

/**
 * Ask a natural-language question against the ingested knowledge base.
 *
 * Calls `POST /chat/ask`; the backend retrieves the closest chunks, generates a
 * grounded answer and returns the citations those chunks came from. A
 * whitespace-only question is a `422`, an unavailable Ollama/Qdrant is a `503`.
 */
export function ask(question: string, signal?: AbortSignal): Promise<AskResponse> {
  return request<AskResponse>("/chat/ask", {
    method: "POST",
    headers: JSON_HEADERS,
    body: JSON.stringify({
      question,
      top_k: null,
      document_id: null,
    }),
    signal,
    timeoutMs: ASK_TIMEOUT_MS,
  });
}
