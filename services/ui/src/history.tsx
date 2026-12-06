import { useCallback, useState } from "react";
import { decisionLabel, workflowLabels, type Client, type Decision, type RunSummary } from "./api";
import type { Verdict } from "./analysis-contracts";
import { Badge } from "./components";
import { ShortDate } from "./dashboard";
import { RecordState, percent, runHref, useRecord, verdictHref } from "./records";

interface Entry {
  run: RunSummary;
  ideaId?: string;
  title: string;
  verdict?: Verdict;
}

async function loadHistory(api: Client, offset: number, signal: AbortSignal) {
  const [ideas, page] = await Promise.all([api.ideas(signal), api.runPage(offset, 10, signal)]);
  const titles = new Map(ideas.items.map(({ idea }) => [idea.id, idea.title]));
  const entries = await Promise.all(page.items.map(async (run): Promise<Entry[]> => {
    const title = (run.idea_id && titles.get(run.idea_id)) || `${workflowLabels[run.workflow]} evaluation`;
    const fallback: Entry = { run, title, ideaId: run.idea_id ?? undefined };
    if (run.status !== "succeeded") return [fallback];
    const result = await api.run(run.run_id, signal);
    if (result.ranked_ideas?.length) return result.ranked_ideas.map((item) => ({
      run, ideaId: item.idea_id, title: item.title, verdict: item.verdict,
    }));
    return [{ ...fallback, verdict: result.verdict ?? result.challenge?.verdict ?? undefined }];
  }));
  return { entries: entries.flat(), next: page.next_offset };
}

const decisions: Decision[] = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"];

export function History({ api, onIdea }: { api: Client; onIdea: (id: string) => void }) {
  const [page, setPage] = useState(0);
  const [offsets, setOffsets] = useState([0]);
  const [query, setQuery] = useState("");
  const [decision, setDecision] = useState("");
  const [workflow, setWorkflow] = useState("");
  const [selection, setSelection] = useState<string[]>([]);
  function select(key: string) {
    setSelection((items) => items.includes(key) ? items.filter((item) => item !== key) : [...items, key].slice(0, 2));
  }
  return <section className="records-page">
    <header className="page-heading"><h1>History</h1><p>Review persisted evaluations and revisit earlier idea versions.</p></header>
    <div className="records-controls">
      <label>Search by idea title<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
      <label>Verdict<select value={decision} onChange={(event) => setDecision(event.target.value)}>
        <option value="">All verdicts</option>{decisions.map((item) => <option key={item} value={item}>{decisionLabel(item)}</option>)}
        <option value="none">No verdict</option>
      </select></label>
      <label>Evaluation type<select value={workflow} onChange={(event) => setWorkflow(event.target.value)}>
        <option value="">All types</option>{Object.entries(workflowLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
    </div>
    <div className="records-actions">
      <span className="muted">Filters apply to the current page. {selection.length} of 2 selected.</span>
      {selection.length > 0 && <button className="text-button" onClick={() => setSelection([])}>Clear selection</button>}
      {selection.length === 2 && <a className="button primary" href={`#/compare?${new URLSearchParams({ left: selection[0], right: selection[1] })}`}>Compare selected</a>}
    </div>
    <HistoryPage key={page} api={api} offset={offsets[page]} page={page} query={query} decision={decision} workflow={workflow}
      selection={selection} onSelect={select} onIdea={onIdea} previous={() => setPage(page - 1)} next={(offset) => {
        setOffsets([...offsets.slice(0, page + 1), offset]);
        setPage(page + 1);
      }} />
  </section>;
}

function HistoryPage({ api, offset, page, query, decision, workflow, selection, onSelect, onIdea, previous, next }: {
  api: Client; offset: number; page: number; query: string; decision: string; workflow: string;
  selection: string[]; onSelect: (key: string) => void; onIdea: (id: string) => void; previous: () => void; next: (offset: number) => void;
}) {
  const load = useCallback((signal: AbortSignal) => loadHistory(api, offset, signal), [api, offset]);
  const record = useRecord(load);
  if (!record.value || record.error) return <RecordState {...record} label="Loading evaluation history…" />;
  const { entries, next: nextOffset } = record.value;
  const filtered = entries.filter(({ title, verdict, run }) =>
    title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())
    && (!decision || decision === (verdict?.verdict ?? "none"))
    && (!workflow || workflow === run.workflow));
  return <>
    {filtered.length ? <div className="records-scroll" tabIndex={0} role="region" aria-label="Evaluation history">
      <table className="records-table history-table">
        <thead><tr>{["Compare", "Idea", "Type", "Date", "Version", "Verdict", "Score / 100", "Confidence", "Details"].map((label) => <th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{filtered.map(({ run, ideaId, title, verdict }) => {
          const version = verdict?.version ?? run.idea_version;
          const key = ideaId && version ? `${ideaId}:${version}` : "";
          return <tr key={`${run.run_id}/${ideaId ?? ""}`}>
            <td>{key && <input type="checkbox" aria-label={`Compare ${title}, version ${version}`} checked={selection.includes(key)}
              disabled={selection.length === 2 && !selection.includes(key)} onChange={() => onSelect(key)} />}</td>
            <th scope="row">{title}</th><td>{workflowLabels[run.workflow]}</td><td><ShortDate value={run.created_at} /></td>
            <td>{version ?? "—"} {ideaId && <button className="text-button" onClick={() => onIdea(ideaId)}>Versions</button>}</td>
            <td>{verdict ? decisionLabel(verdict.verdict) : <Badge status={run.status} />}</td><td>{verdict?.score ?? "—"}</td><td>{percent(verdict?.confidence)}</td>
            <td>{verdict && ideaId ? <a className="action-link" href={verdictHref(run.run_id, ideaId, run.workflow)}>Open verdict</a>
              : <a className="action-link" href={runHref(run.run_id, run.workflow)}>Open evaluation</a>}</td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <p role="status" className="muted">{entries.length ? "No evaluations match these filters on this page." : "No evaluations have been saved yet."}</p>}
    {(page > 0 || nextOffset != null) && <nav className="records-actions" aria-label="History pages">
      <button className="button secondary" disabled={page === 0} onClick={previous}>Previous</button>
      <span>Page {page + 1}</span>
      <button className="button secondary" disabled={nextOffset == null} onClick={() => { if (nextOffset != null) next(nextOffset); }}>Next</button>
    </nav>}
  </>;
}
