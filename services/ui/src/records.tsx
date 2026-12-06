import { useEffect, useState } from "react";
import { errorMessage, type Workflow } from "./api";
import { Alert, Busy } from "./components";

export function useRecord<T>(load: (signal: AbortSignal) => Promise<T>) {
  const [value, setValue] = useState<T>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    load(abort.signal).then((result) => {
      if (!abort.signal.aborted) setValue(result);
    }).catch((cause: unknown) => {
      if (!abort.signal.aborted) setError(errorMessage(cause));
    });
    return () => abort.abort();
  }, [load, attempt]);
  return { value, error, retry: () => { setError(""); setAttempt((count) => count + 1); } };
}

export function RecordState({ error, retry, label }: { error: string; retry: () => void; label: string }) {
  return error ? <div className="stack"><Alert>{error}</Alert><button className="button secondary" onClick={retry}>Try again</button></div>
    : <div role="status"><Busy>{label}</Busy></div>;
}

export function runHref(runId: string, workflow?: Workflow) {
  const page = workflow === "discover" || workflow === "validate" ? workflow : "dashboard";
  return `#/${page}/run/${runId}`;
}

export function verdictHref(runId: string, ideaId: string, workflow?: Workflow) {
  return `${runHref(runId, workflow)}/result/${ideaId}`;
}

export function percent(value: number | null | undefined) {
  return value == null ? "Unavailable" : `${(value * 100).toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
}

export function humanize(value: string) {
  return value.replaceAll("_", " ");
}
