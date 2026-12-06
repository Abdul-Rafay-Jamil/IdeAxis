import { useCallback, useState } from "react";
import { decisionLabel, identifier, type Client, type IdeaDetails } from "./api";
import { dimensions, type Dimension, type EvaluationDetail, type Evidence } from "./analysis-contracts";
import { EvidenceLink } from "./results";
import { humanize, percent, RecordState, useRecord, verdictHref } from "./records";

type Version = IdeaDetails["versions"][number];
type Choice = { id: string; version: number };

function readChoice(query: URLSearchParams, side: string): Choice {
  const match = /^(.*):(0|[1-9]\d*)$/.exec(query.get(side) ?? "");
  return match && identifier.test(match[1]) ? { id: match[1], version: Number(match[2]) } : { id: "", version: 0 };
}

function selectedVersion(idea: IdeaDetails, version: number) {
  if (version) return idea.versions.find((item) => item.version.version === version);
  const ordered = [...idea.versions].sort((a, b) => b.version.version - a.version.version);
  return ordered.find((item) => item.verdict) ?? ordered[0];
}

export function CompareIdeas({ api, query }: { api: Client; query: URLSearchParams }) {
  const [left, setLeft] = useState(() => readChoice(query, "left"));
  const [right, setRight] = useState(() => readChoice(query, "right"));
  const record = useRecord(api.ideas);
  const ideas = record.value?.items;
  function choose(side: "left" | "right", choice: Choice) {
    const next = new URLSearchParams(window.location.hash.split("?")[1]);
    if (choice.id) next.set(side, `${choice.id}:${choice.version}`);
    else next.delete(side);
    const search = next.toString();
    window.history.replaceState(null, "", search ? `#/compare?${search}` : "#/compare");
    if (side === "left") setLeft(choice);
    else setRight(choice);
  }
  return <section className="records-page">
    <header className="page-heading"><h1>Compare Ideas</h1><p>Compare saved verdicts across all six scoring dimensions.</p></header>
    {!ideas || record.error ? <RecordState {...record} label="Loading saved ideas…" />
      : ideas.length === 0 ? <p role="status">Save an evaluated idea to start comparing.</p>
        : <>
          <div className="records-controls">
            {([{ side: "left", choice: left, label: "First idea" }, { side: "right", choice: right, label: "Second idea" }] as const).map(({ side, choice, label }) =>
              <label key={label}>{label}<select value={choice.id} onChange={(event) => choose(side, { id: event.target.value, version: 0 })}>
                <option value="">Choose an idea</option>
                {ideas.map(({ idea }) => <option key={idea.id} value={idea.id}>{idea.title}</option>)}
              </select></label>)}
          </div>
          {left.id && right.id ? <CompareVersions key={`${left.id}/${right.id}`} api={api} left={left} right={right}
            setLeft={(choice) => choose("left", choice)} setRight={(choice) => choose("right", choice)} />
            : <p className="muted">Choose two ideas, or choose the same idea twice to compare versions.</p>}
        </>}
  </section>;
}

function CompareVersions({ api, left, right, setLeft, setRight }: {
  api: Client; left: Choice; right: Choice; setLeft: (value: Choice) => void; setRight: (value: Choice) => void;
}) {
  const leftId = left.id;
  const rightId = right.id;
  const load = useCallback(async (signal: AbortSignal) => {
    const first = api.idea(leftId, signal);
    const [a, b] = await Promise.all([first, leftId === rightId ? first : api.idea(rightId, signal)]);
    return { a, b };
  }, [api, leftId, rightId]);
  const record = useRecord(load);
  if (!record.value || record.error) return <RecordState {...record} label="Loading stored versions…" />;
  const { a, b } = record.value;
  const first = selectedVersion(a, left.version);
  const second = selectedVersion(b, right.version);
  return <>
    <div className="records-controls">{[
      { idea: a, version: first, set: setLeft, label: "First version" },
      { idea: b, version: second, set: setRight, label: "Second version" },
    ].map(({ idea, version, set, label }) => <label key={label}>{label}
      <select value={version?.version.version ?? ""} onChange={(event) => set({ id: idea.idea.id, version: Number(event.target.value) })}>
        {!version && <option value="">Version unavailable</option>}
        {[...idea.versions].sort((a, b) => b.version.version - a.version.version).map((item) =>
          <option key={item.version.version} value={item.version.version}>Version {item.version.version}{item.verdict ? "" : " · no verdict"}</option>)}
      </select>
    </label>)}</div>
    {a.idea.id === b.idea.id && first?.version.version === second?.version.version
      ? <p className="muted" role="status">Choose different versions of this idea.</p>
      : <ComparisonTable key={`${first?.version.version}/${second?.version.version}`} api={api}
        left={{ ...a.idea, version: first }} right={{ ...b.idea, version: second }} />}
  </>;
}

type Side = IdeaDetails["idea"] & { version?: Version };

function ScoreCell({ dimension, side, sources }: { dimension: Dimension; side: Side; sources: Evidence[] }) {
  const score = side.version?.verdict?.scores.find((item) => item.dimension === dimension);
  if (!score) return <span className="muted">Score unavailable</span>;
  const cited = sources.filter((item) => score.evidence_ids.includes(item.evidence_id));
  return <>
    <span>{score.score} / 5</span>
    <div className="comparison-track" aria-hidden="true"><span style={{ width: `${score.score * 20}%` }} /></div>
    {cited.length > 0 && <details className="records-details"><summary>Supporting evidence ({cited.length})</summary>
      <ul>{cited.map((item) => <li key={item.evidence_id}>{item.source_title && <span>{item.source_title} · </span>}<EvidenceLink item={item} /></li>)}</ul>
    </details>}
  </>;
}

function ComparisonTable({ api, left, right }: { api: Client; left: Side; right: Side }) {
  const leftRun = left.version?.verdict?.run_id;
  const rightRun = right.version?.verdict?.run_id;
  const leftId = left.id;
  const rightId = right.id;
  const load = useCallback(async (signal: AbortSignal) => {
    const settled = await Promise.allSettled([
      leftRun ? api.evaluation(leftRun, leftId, signal) : undefined,
      rightRun ? api.evaluation(rightRun, rightId, signal) : undefined,
    ]);
    return { details: settled.map((item): EvaluationDetail | undefined => item.status === "fulfilled" ? item.value : undefined),
      incomplete: settled.some((item) => item.status === "rejected") };
  }, [api, leftRun, leftId, rightRun, rightId]);
  const record = useRecord(load);
  const sides = [left, right];
  const verdicts = sides.map((side) => side.version?.verdict);
  const rows = [
    ["Verdict", ...verdicts.map((verdict) => verdict ? decisionLabel(verdict.verdict) : "No stored verdict")],
    ["Overall score", ...verdicts.map((verdict) => verdict?.score == null ? "Unavailable" : `${verdict.score} / 100`)],
    ["Confidence", ...verdicts.map((verdict) => percent(verdict?.confidence))],
    ["Stability", ...verdicts.map((verdict) => verdict?.stability ? humanize(verdict.stability) : "Unavailable")],
  ];
  const gates = [...new Set(verdicts.flatMap((verdict) => Object.keys(verdict?.gates ?? {})))];
  return <>
    {!record.value && <RecordState {...record} label="Loading supporting evidence…" />}
    {record.value?.incomplete && <div className="records-actions"><p role="status">Some supporting evidence could not be loaded.</p>
      <button className="text-button" onClick={record.retry}>Retry evidence</button></div>}
    <div className="records-scroll" tabIndex={0} role="region" aria-label="Verdict comparison">
      <table className="records-table comparison-table">
        <thead><tr><th scope="col">Metric</th>{sides.map((side, index) => <th scope="col" key={index}>{side.title}</th>)}</tr></thead>
        <tbody>{rows.map(([label, a, b]) => <tr key={label}><th scope="row">{label}</th><td>{a}</td><td>{b}</td></tr>)}
          {Object.entries(dimensions).map(([id, label]) => <tr key={id}><th scope="row">{label}</th>
            {sides.map((side, index) => <td key={index}><ScoreCell dimension={id as Dimension} side={side} sources={record.value?.details[index]?.evidence ?? []} /></td>)}
          </tr>)}
          <tr><th scope="row">Detailed verdict</th>{sides.map((side, index) => <td key={index}>{verdicts[index]
            ? <a className="action-link" href={verdictHref(verdicts[index].run_id, side.id)}>Open verdict</a> : "Unavailable"}</td>)}</tr>
        </tbody>
      </table>
    </div>
    <details className="records-details" open><summary>Hard gates</summary>
      {gates.length ? <table className="records-table comparison-table" aria-label="Hard gate differences">
        <thead><tr><th scope="col">Gate</th>{sides.map((side, index) => <th scope="col" key={index}>{side.title}</th>)}</tr></thead>
        <tbody>{gates.map((gate) => {
          const [a, b] = verdicts.map((verdict) => verdict?.gates[gate]);
          return <tr key={gate}><th scope="row">{humanize(gate)}{a && b && a !== b && <small className="gate-difference">Different</small>}</th>
            <td>{a ? humanize(a) : "Unavailable"}</td><td>{b ? humanize(b) : "Unavailable"}</td></tr>;
        })}</tbody>
      </table> : <p className="muted">Hard gate results are unavailable.</p>}
    </details>
  </>;
}
