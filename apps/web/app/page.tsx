import BackendStatus from "@/components/backend-status";
import IngestForm from "@/components/ingest-form";
import AskForm from "@/components/ask-form";

const FEATURES = [
  {
    title: "Ingest anything",
    body: "GitHub repos, documentation URLs, and uploaded files — indexed into a local vector store.",
  },
  {
    title: "RAG answers with citations",
    body: "Retrieval-augmented generation grounded in your sources, powered by local Ollama models.",
  },
  {
    title: "Agentic workflows",
    body: "LangGraph agents that plan, call tools, and handle multi-step research questions.",
  },
  {
    title: "Local-first & open source",
    body: "No API keys, no cloud bills. Qdrant, Postgres, Redis and Ollama — all self-hosted.",
  },
];

export default function Home() {
  return (
    <main className="flex flex-1 flex-col">
      <header className="border-b border-zinc-800/60">
        <div className="mx-auto flex w-full max-w-5xl items-center justify-between px-6 py-4">
          <div className="flex items-center gap-2">
            <span className="font-mono text-lg font-bold text-emerald-400">
              {"//"}
            </span>
            <span className="text-lg font-semibold tracking-tight text-zinc-100">
              AgentForge
            </span>
          </div>
          <BackendStatus />
        </div>
      </header>

      <section className="mx-auto flex w-full max-w-5xl flex-col items-center px-6 py-16 text-center">
        <p className="mb-4 font-mono text-sm text-emerald-400">
          {"// local-first ai knowledge platform"}
        </p>
        <h1 className="max-w-3xl text-4xl font-bold tracking-tight text-zinc-50 sm:text-6xl">
          Turn repositories & docs into
          <span className="text-emerald-400"> queryable knowledge</span>
        </h1>
        <p className="mt-6 max-w-2xl text-lg leading-8 text-zinc-400">
          AgentForge ingests GitHub repositories, documentation, and uploaded
          documents, indexes them locally, and answers questions with
          retrieval-augmented generation and autonomous AI agents.
        </p>
        <div className="mt-10 flex gap-4">
          <span className="rounded-md bg-emerald-500/10 px-4 py-2 font-mono text-sm text-emerald-300 ring-1 ring-emerald-500/30">
            Phase 1 — Foundation
          </span>
          <span className="rounded-md bg-zinc-800/60 px-4 py-2 font-mono text-sm text-zinc-400 ring-1 ring-zinc-700/50">
            Ollama · Qdrant · Postgres · Redis
          </span>
        </div>
      </section>

      <section className="border-t border-zinc-800/60">
        <div className="mx-auto w-full max-w-5xl px-6 py-16">
          <h2 className="font-mono text-sm font-semibold text-emerald-400">
            {"// ingest a source"}
          </h2>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-zinc-400">
            Add knowledge to the local index. URL and GitHub repository ingests
            run as background jobs you can monitor below; pasted text and
            uploaded files are indexed immediately.
          </p>
          <div className="mt-6">
            <IngestForm />
          </div>
        </div>
      </section>

      <section className="border-t border-zinc-800/60 bg-zinc-950/60">
        <div className="mx-auto w-full max-w-5xl px-6 py-16">
          <h2 className="font-mono text-sm font-semibold text-emerald-400">
            {"// ask your knowledge base"}
          </h2>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-zinc-400">
            Ask a natural-language question and get a grounded answer with the
            citations it was built from. Answers come only from your ingested
            sources — when nothing relevant is found, it says so.
          </p>
          <div className="mt-6">
            <AskForm />
          </div>
        </div>
      </section>

      <section className="border-t border-zinc-800/60">
        <div className="mx-auto grid w-full max-w-5xl grid-cols-1 gap-6 px-6 py-16 sm:grid-cols-2">
          {FEATURES.map((f) => (
            <div
              key={f.title}
              className="rounded-lg border border-zinc-800/70 bg-zinc-900/40 p-6"
            >
              <h2 className="font-mono text-sm font-semibold text-zinc-200">
                <span className="text-emerald-400">&gt;_ </span>
                {f.title}
              </h2>
              <p className="mt-2 text-sm leading-6 text-zinc-400">{f.body}</p>
            </div>
          ))}
        </div>
      </section>

      <footer className="border-t border-zinc-800/60">
        <div className="mx-auto w-full max-w-5xl px-6 py-6 font-mono text-xs text-zinc-600">
          AgentForge — open source · MIT · built with Next.js, FastAPI,
          LangGraph &amp; Ollama
        </div>
      </footer>
    </main>
  );
}
