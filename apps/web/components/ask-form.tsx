"use client";

/**
 * Ask form for retrieval-augmented question answering.
 *
 * Sends a natural-language question to `POST /chat/ask` (through the shared
 * client in `@/lib/api`) and renders the grounded answer plus the citations the
 * backend returned. It shows the honest "insufficient context" case when the
 * backend reports no sources, and surfaces validation and transport errors
 * instead of swallowing them. An in-flight request is aborted when the form
 * unmounts or another question is submitted, so a stale answer can never
 * overwrite a newer one.
 *
 * The answer and citations are rendered as **text** — backend content is never
 * interpreted as markup, and citations are never invented by the UI.
 */

import { useEffect, useRef, useState, type FormEvent } from "react";

import { ApiError, ask, type AskResponse } from "@/lib/api";

const INPUT_CLASS =
  "w-full rounded-md border border-zinc-800 bg-zinc-950/60 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-600 focus:border-emerald-500/60 focus:outline-none";

/** Metadata entries safe to render: primitive values only, never nested data. */
function metadataEntries(
  metadata: Record<string, unknown>,
): { key: string; value: string }[] {
  return Object.entries(metadata)
    .filter(
      ([, value]) =>
        typeof value === "string" ||
        typeof value === "number" ||
        typeof value === "boolean",
    )
    .map(([key, value]) => ({ key, value: String(value) }));
}

/** Format a similarity score without pretending to more precision than there is. */
function formatScore(score: number): string {
  return Number.isFinite(score) ? score.toFixed(4) : String(score);
}

function Spinner() {
  return (
    <span
      className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
      aria-hidden="true"
    />
  );
}

export default function AskForm() {
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AskResponse | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  // Abort any in-flight request when the component unmounts.
  useEffect(() => () => controllerRef.current?.abort(), []);

  function reset() {
    controllerRef.current?.abort();
    controllerRef.current = null;
    setResult(null);
    setError(null);
    setQuestion("");
    setBusy(false);
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const value = question.trim();
    if (!value) {
      setError("Enter a question to ask.");
      return;
    }

    // Cancel a previous request so a stale answer cannot overwrite this one.
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;

    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = await ask(value, controller.signal);
      if (controller.signal.aborted) return;
      setResult(response);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "The question could not be answered.",
      );
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const answered = result !== null;
  const noSources = answered && result.sources.length === 0;

  return (
    <div className="rounded-lg border border-zinc-800/70 bg-zinc-900/40 p-6">
      <form onSubmit={onSubmit} className="space-y-4">
        <div>
          <label
            htmlFor="ask-question"
            className="mb-1.5 block font-mono text-xs text-zinc-400"
          >
            Question
          </label>
          <textarea
            id="ask-question"
            rows={3}
            autoComplete="off"
            placeholder="What would you like to know about your ingested sources?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={busy}
            className={`${INPUT_CLASS} resize-y`}
          />
        </div>

        <button
          type="submit"
          disabled={busy}
          className="inline-flex items-center gap-2 rounded-md bg-emerald-500/10 px-5 py-2 font-mono text-sm font-semibold text-emerald-300 ring-1 ring-emerald-500/30 hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy && <Spinner />}
          {busy ? "Searching..." : "Ask"}
        </button>
      </form>

      {error && (
        <p className="mt-4 rounded-md border border-red-500/30 bg-red-500/5 px-3 py-2 text-sm text-red-300">
          {error}
        </p>
      )}

      {answered && (
        <div className="mt-5 space-y-5">
          <div className="rounded-md border border-emerald-500/30 bg-emerald-500/5 px-4 py-3">
            <h3 className="font-mono text-xs font-semibold text-emerald-400">
              {"// answer"}
            </h3>
            <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-zinc-100">
              {result.answer}
            </p>
            <p className="mt-2 font-mono text-xs text-zinc-500">
              model: <span className="text-zinc-400">{result.model}</span>
            </p>
          </div>

          {noSources ? (
            <p className="rounded-md border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-300">
              No relevant sources were found for this question, so the answer is
              not grounded in your knowledge base. Ingest more relevant sources
              and try again.
            </p>
          ) : (
            <div>
              <h3 className="font-mono text-xs font-semibold text-zinc-300">
                Sources ({result.sources.length})
              </h3>
              <ol className="mt-3 space-y-3">
                {result.sources.map((source, index) => {
                  const entries = metadataEntries(source.metadata);
                  return (
                    <li
                      key={`${source.point_id}-${source.chunk_index ?? index}`}
                      className="rounded-md border border-zinc-800/70 bg-zinc-950/40 px-4 py-3"
                    >
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-xs text-zinc-400">
                        <span className="text-emerald-400">[{index + 1}]</span>
                        <span className="truncate" title={source.document_id ?? ""}>
                          document_id:{" "}
                          <span className="text-zinc-300">
                            {source.document_id ?? "—"}
                          </span>
                        </span>
                        <span>
                          chunk:{" "}
                          <span className="text-zinc-300">
                            {source.chunk_index ?? "—"}
                          </span>
                        </span>
                        <span>
                          score:{" "}
                          <span className="text-zinc-300">
                            {formatScore(source.score)}
                          </span>
                        </span>
                      </div>
                      <p className="mt-1 truncate font-mono text-xs text-zinc-600" title={String(source.point_id)}>
                        point_id: {String(source.point_id)}
                      </p>
                      {entries.length > 0 && (
                        <dl className="mt-2 grid grid-cols-1 gap-x-6 gap-y-1 sm:grid-cols-2">
                          {entries.map(({ key, value }) => (
                            <div key={key} className="flex justify-between gap-4">
                              <dt className="font-mono text-xs text-zinc-500">
                                {key}
                              </dt>
                              <dd
                                className="truncate font-mono text-xs text-zinc-300"
                                title={value}
                              >
                                {value}
                              </dd>
                            </div>
                          ))}
                        </dl>
                      )}
                    </li>
                  );
                })}
              </ol>
            </div>
          )}

          <button
            type="button"
            onClick={reset}
            className="rounded-md bg-emerald-500/10 px-4 py-2 font-mono text-xs font-semibold text-emerald-300 ring-1 ring-emerald-500/30 hover:bg-emerald-500/20"
          >
            Ask another question
          </button>
        </div>
      )}
    </div>
  );
}
