import { useEffect, useState } from "react";
import { decisionLabel, errorMessage, type Client, type IdeaDetails, type IdeaSummary } from "./api";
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

function ScoreComparison({ api, leftId, rightId }: { api: Client; leftId: string; rightId: string }) {
  const left = useIdea(api, leftId);
  const right = useIdea(api, rightId);
  const error = left.error || right.error;
  if (error) return <Alert>{error}</Alert>;
  if (!left.idea || !right.idea) return <div role="status"><Busy>Loading stored scores…</Busy></div>;
  const latestScored = (idea: IdeaDetails) => [...idea.versions].reverse().find((version) => version.verdict);
  const a = latestScored(left.idea);
  const b = latestScored(right.idea);
  if (!a?.verdict || !b?.verdict) return <p className="muted">Both ideas need a stored verdict to compare their scores.</p>;
  const dimensions = [...new Set([...a.verdict.scores, ...b.verdict.scores].map((score) => score.dimension))];
  return <>
    <p className="muted">Stored verdicts from version {a.version.version} and version {b.version.version}. Scores are out of 5.</p>
    {dimensions.length ? <table className="orbital-compare"><thead><tr><th scope="col">Dimension</th><th scope="col">{left.idea.idea.title}</th><th scope="col">{right.idea.idea.title}</th></tr></thead>
      <tbody>{dimensions.map((dimension) => <tr key={dimension}><th scope="row">{dimension.replaceAll("_", " ")}</th>
        <td>{a.verdict?.scores.find((score) => score.dimension === dimension)?.score ?? "Unavailable"}</td>
        <td>{b.verdict?.scores.find((score) => score.dimension === dimension)?.score ?? "Unavailable"}</td></tr>)}</tbody>
    </table> : <p className="muted">No dimension scores were available for these verdicts.</p>}
  </>;
}

export function CompareIdeas({ api }: { api: Client }) {
  const [ideas, setIdeas] = useState<IdeaSummary[]>();
  const [error, setError] = useState("");
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    api.ideas(abort.signal).then((result) => { if (!abort.signal.aborted) setIdeas(result.items); })
      .catch((cause: unknown) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [api]);
  if (error) return <Alert>{error}</Alert>;
  if (!ideas) return <div role="status"><Busy>Loading ideas…</Busy></div>;
  if (ideas.length < 2) return <p className="muted">Save at least two ideas to compare their stored evaluations.</p>;
  const fields = [
    { id: left, change: setLeft, other: right, label: "First idea" },
    { id: right, change: setRight, other: left, label: "Second idea" },
  ];
  return <div className="stack">{fields.map(({ id, change, other, label }) =>
    <label key={label}>{label}<select value={id} onChange={(event) => change(event.target.value)}>
      <option value="">Choose an idea</option>
      {ideas.filter(({ idea }) => idea.id !== other).map(({ idea }) => <option key={idea.id} value={idea.id}>{idea.title}</option>)}
    </select></label>,
  )}{left && right && <ScoreComparison key={`${left}/${right}`} api={api} leftId={left} rightId={right} />}</div>;
}
