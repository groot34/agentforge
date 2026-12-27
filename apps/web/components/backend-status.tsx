"use client";

import { useEffect, useState } from "react";

type Status = "checking" | "online" | "offline";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export default function BackendStatus() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    let cancelled = false;

    async function check() {
      try {
        const resp = await fetch(`${API_URL}/health`, {
          cache: "no-store",
          signal: AbortSignal.timeout(4000),
        });
        if (!cancelled) setStatus(resp.ok ? "online" : "offline");
      } catch {
        if (!cancelled) setStatus("offline");
      }
    }

    check();
    const id = setInterval(check, 5000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  const styles: Record<Status, { dot: string; text: string; label: string }> = {
    checking: {
      dot: "bg-zinc-500",
      text: "text-zinc-400",
      label: "API checking…",
    },
    online: {
      dot: "bg-emerald-400",
      text: "text-emerald-300",
      label: "API online",
    },
    offline: {
      dot: "bg-red-400",
      text: "text-red-300",
      label: "API offline",
    },
  };

  const s = styles[status];

  return (
    <div
      className={`flex items-center gap-2 font-mono text-xs ${s.text}`}
      title={API_URL}
    >
      <span className="relative flex h-2 w-2">
        {status === "online" && (
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
        )}
        <span className={`relative inline-flex h-2 w-2 rounded-full ${s.dot}`} />
      </span>
      {s.label}
    </div>
  );
}
