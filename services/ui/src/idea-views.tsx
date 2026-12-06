import { useEffect, useState } from "react";
import { decisionLabel, errorMessage, type Client, type IdeaDetails } from "./api";
import { Alert, Busy } from "./components";
import { ShortDate } from "./dashboard";

function useIdea(api: Client, id: string) {
  const [idea, setIdea] = useState<IdeaDetails>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!id) return;
    const abort = new AbortController();
    api.idea(id, abort.signal).then((result) => { if (!abort.signal.aborted) setIdea(result); })
      .catch((cause: unknown) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [api, id]);
  return { idea, error };
}

export function IdeaView({ api, id, close }: { api: Client; id: string; close: () => void }) {
  const { idea, error } = useIdea(api, id);
  if (error) return <Alert>{error}</Alert>;
  if (!idea) return <div role="status"><Busy>Loading idea…</Busy></div>;
  return <div className="stack">
    <h3>{idea.idea.title}</h3>
    {[...idea.versions].reverse().map(({ version, verdict, run_id }, index) => <details className="orbital-version" key={version.version} open={index === 0}>
      <summary>Version {version.version} · <ShortDate value={version.created_at} /></summary>
      <p>{version.text}</p>
      {verdict && <p><strong>{decisionLabel(verdict.verdict)}</strong> · {verdict.reason}</p>}
      {run_id && <a href={`#/dashboard/run/${run_id}`} className="action-link" onClick={close}>Open evaluation</a>}
      {run_id && verdict && <> · <a href={`#/dashboard/run/${run_id}/result/${id}`} className="action-link" onClick={close}>Open verdict</a></>}
    </details>)}
  </div>;
}
