import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowRight } from "lucide-react";
import { decisionLabel, errorMessage, type Client } from "./api";
import { dimensions, type Dimension, type EvaluationDetail, type WhatIfResult } from "./analysis-contracts";
import { Alert, Busy } from "./components";

export function WhatIf({ api, detail, onImprove }: { api: Client; detail: EvaluationDetail; onImprove: (changes: string[]) => void }) {
  const [result, setResult] = useState<WhatIfResult>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    api.whatIf(detail.verdict.run_id, detail.idea.id, abort.signal).then((value) => {
      if (!abort.signal.aborted) setResult(value);
    }).catch((cause: unknown) => { if (!abort.signal.aborted) setError(errorMessage(cause)); });
    return () => abort.abort();
  }, [api, detail, retry]);
  if (error) return <><Alert>{error}</Alert><button className="button secondary" onClick={() => { setError(""); setRetry((value) => value + 1); }}>Retry analysis</button></>;
  if (!result) return <div role="status"><Busy>Requesting an M11 projection…</Busy></div>;
  return <div className="stack">
    <p><strong>Current:</strong> {decisionLabel(result.current.verdict)}{result.current.score != null && ` · ${result.current.score} / 100`}</p>
    {result.projected && <p><strong>Hypothetical:</strong> {decisionLabel(result.projected.verdict)}{result.projected.score != null && ` · ${result.projected.score} / 100`}</p>}
    <p className="muted">{result.explanation}</p>
    {!!result.changes.length && <ul className="analysis-detail-list">{result.changes.map((change) => <li key={change.dimension}>
      <strong>{dimensions[change.dimension]} · {change.original_score} → {change.proposed_score}</strong><p>{change.explanation}</p></li>)}</ul>}
    {!!result.blockers.length && <ul className="analysis-detail-list" aria-label="Remaining blockers">{result.blockers.map((item) => <li key={item.code}>{item.explanation}</li>)}</ul>}
    <button className="button primary" onClick={() => onImprove(result.changes.map((change) => change.explanation))}>Edit and re-evaluate a new version <ArrowRight size={16} /></button>
  </div>;
}

export function Improve({ api, detail, suggestions, onRun }: { api: Client; detail: EvaluationDetail; suggestions: string[]; onRun: (id: string) => void }) {
  const [text, setText] = useState(detail.version.text);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const locked = useRef(false);
  const submission = useRef<{ text: string; key: string }>();
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (locked.current) return;
    const idea_text = text.trim();
    if (!idea_text || idea_text === detail.version.text.trim()) { setError("Edit the idea text before creating another version."); return; }
    if (submission.current?.text !== idea_text) submission.current = { text: idea_text, key: crypto.randomUUID() };
    setError("");
    setBusy(true);
    locked.current = true;
    try {
      const result = await api.validate({ title: detail.idea.title, idea_id: detail.idea.id, base_version: detail.version.version, idea_text }, submission.current.key);
      onRun(result.run_id);
    } catch (cause) { setError(errorMessage(cause)); }
    finally { locked.current = false; setBusy(false); }
  }
  return <form className="stack" onSubmit={(event) => void submit(event)}>
    <p className="muted">Start from version {detail.version.version}. Your edits go through a new evaluation and the original version stays in History.</p>
    {!!suggestions.length && <ul aria-label="What-if suggestions">{suggestions.map((note) => <li key={note}>{note}</li>)}</ul>}
    <label>Revised idea<textarea required maxLength={4096} rows={6} value={text} onChange={(event) => setText(event.target.value)} /></label>
    {error && <Alert>{error}</Alert>}
    <button className="button primary" disabled={busy}>{busy ? <Busy>Starting evaluation…</Busy> : "Create version and evaluate"}</button>
  </form>;
}

export function Challenge({ api, detail, onRun }: { api: Client; detail: EvaluationDetail; onRun: (id: string) => void }) {
  const claims = detail.verdict.scores.filter((item) => item.evidence_ids.length > 0);
  const [dimension, setDimension] = useState<Dimension | "">(claims[0]?.dimension ?? "");
  const [kind, setKind] = useState<"recheck" | "counterevidence">("recheck");
  const [sources, setSources] = useState<string[]>([]);
  const [excerpt, setExcerpt] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);
  const pending = useRef<{ fingerprint: string; key: string }>();
  const claim = claims.find((item) => item.dimension === dimension);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!dimension || locked.current) return;
    if (kind === "counterevidence" && (!sources.length || !excerpt.trim())) {
      setError("Select a citation and enter a literal excerpt."); return;
    }
    const data = { base_run_id: detail.verdict.run_id, version: detail.version.version, dimension, kind,
      ...(kind === "counterevidence" ? { evidence_ids: sources, excerpt: excerpt.trim() } : {}) };
    const fingerprint = JSON.stringify(data);
    if (pending.current?.fingerprint !== fingerprint) pending.current = { fingerprint, key: crypto.randomUUID() };
    locked.current = true;
    setBusy(true);
    setError("");
    try { onRun((await api.challenge(detail.idea.id, data, pending.current.key)).run_id); }
    catch (cause) { setError(errorMessage(cause)); }
    finally { locked.current = false; setBusy(false); }
  }
  if (!claims.length) return <p className="muted">This verdict has no evidence-backed scores to challenge.</p>;
  return <form className="stack" onSubmit={(event) => void submit(event)}>
    <label>Claim dimension<select value={dimension} onChange={(event) => setDimension(event.target.value as Dimension)}>{claims.map((item) =>
      <option key={item.dimension} value={item.dimension}>{dimensions[item.dimension]}</option>)}</select></label>
    {claim && <><p>{claim.reason}</p><p className="muted">Citations: {claim.evidence_ids.join(", ")}</p></>}
    <label>Review type<select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}>
      <option value="recheck">Verify the existing evidence</option><option value="counterevidence">Provide a contradictory excerpt</option>
    </select></label>
    {kind === "counterevidence" && <>
      <fieldset className="evidence-picker"><legend>Citations (up to six)</legend>
        {detail.evidence.map((item) => <label key={item.evidence_id}><input type="checkbox" checked={sources.includes(item.evidence_id)}
          disabled={busy || (!sources.includes(item.evidence_id) && sources.length >= 6)} onChange={(event) => setSources(
            event.target.checked ? [...sources, item.evidence_id] : sources.filter((id) => id !== item.evidence_id),
          )} />{item.source} · {item.evidence_id}</label>)}
      </fieldset>
      <label>Literal excerpt<textarea required rows={3} maxLength={256} value={excerpt} onChange={(event) => setExcerpt(event.target.value)} /></label>
    </>}
    {error && <Alert>{error}</Alert>}
    <button className="button primary" disabled={busy}>{busy ? <Busy>Submitting challenge…</Busy> : "Submit for critic review"}</button>
  </form>;
}
