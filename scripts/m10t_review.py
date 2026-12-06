"""M10t human review: snapshot, merge, split, balanced 60-example sample, local review app.

Everything written here holds third-party excerpts and private ideas, so it must live OUTSIDE the
repository. Nothing here calls a model or the internet, and nothing here fills in a human
judgment: the reviewer columns come only from a person using ``serve``.

    python -m scripts.m10t_review prepare --out-dir DIR --requests F... --store LABEL=DIR...
    python -m scripts.m10t_review serve   --dir DIR --reviewer momin
    python -m scripts.m10t_review import  --dir DIR --out checked.jsonl
"""

# ruff: noqa: E501
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
import webbrowser
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from scripts.m10t_dataset import (
    apply_review,
    assign_splits,
    dump,
    load,
    outside_repo,
    protected_ideas,
    review_rows,
)
from scripts.m10t_merge import merge_stores
from scripts.m10t_teacher import RESULTS, Store, load_items
from shared.inference_checks import check_judgment
from shared.schemas.inference import ModelJudgment
from shared.schemas.training import TrainingExample

DIMENSIONS = ("demand_pain", "competition", "differentiation", "feasibility", "learning", "risk")
PER_DIMENSION = 10
REVIEWERS = ("momin", "rafay")
BANDS = ("abstain", "low", "mid", "high")


def band(e: TrainingExample) -> str:
    score = e.target.score
    if e.target.abstain or score is None:
        return "abstain"
    return "low" if score < 2 else "mid" if score <= 3 else "high"


def quality(e: TrainingExample) -> str:
    n = len(e.request.evidence)
    return "thin" if n <= 2 else "ok" if n <= 4 else "rich"


def snapshot_stores(stores: Sequence[tuple[str, Path]], target: Path) -> dict[str, Any]:
    """Copy each store's results up to its last complete line. The sources are only read."""
    manifest: dict[str, Any] = {"taken_at": datetime.now(UTC).isoformat(), "stores": {}}
    for label, source in stores:
        raw = (source / RESULTS).read_bytes()
        raw = raw[: raw.rfind(b"\n") + 1]  # drop a half-written last line
        directory = target / label
        directory.mkdir(parents=True, exist_ok=True)
        (directory / RESULTS).write_bytes(raw)
        manifest["stores"][label] = {
            "lines": raw.count(b"\n"), "sha256": hashlib.sha256(raw).hexdigest()[:16],
        }  # fmt: skip
    return manifest


def grounded(e: TrainingExample) -> bool:
    ids = {x.evidence_id for x in e.request.evidence}
    return (
        bool(ids)
        and bool(e.target.evidence_ids)
        and e.target.basis == "evidence"
        and not any("poison" in i for i in ids)
    )


def verified(e: TrainingExample) -> bool:
    """Cited ids are real ones of this request, and the output checks still pass."""
    ids = {x.evidence_id for x in e.request.evidence}
    ok = set(e.target.evidence_ids) <= ids
    return ok and not check_judgment(e.target, e.request, allow_profile_basis=True)


def side(e: TrainingExample) -> str:
    return "heldout" if e.split in ("dev", "test") else "train"


def select(
    pool: Sequence[TrainingExample], seed: int, heldout: int
) -> tuple[list[TrainingExample], dict[str, Any]]:
    """Greedy balanced pick: 10 per dimension, then spread over band, teacher, evidence level,
    held-out side and idea. Deterministic for a seed."""
    rng = random.Random(seed)
    teachers = sorted({e.teacher.model for e in pool if e.teacher})
    seen: dict[str, Counter[str]] = {k: Counter() for k in ("band", "teacher", "quality", "side")}
    used_ideas: set[str] = set()
    chosen: list[TrainingExample] = []
    for dimension in DIMENSIONS:
        group = [e for e in pool if e.request.dimension.value == dimension]
        rng.shuffle(group)
        for _ in range(min(PER_DIMENSION, len(group))):

            def cost(e: TrainingExample) -> tuple[int, float]:
                taken_side = sum(1 for c in chosen if side(c) == "heldout")
                need_side = side(e) == "heldout" and taken_side < heldout
                spread = (
                    seen["band"][band(e)] / max(1, len(BANDS) - 1)
                    + seen["teacher"][e.teacher.model if e.teacher else ""] / max(1, len(teachers))
                    + seen["quality"][quality(e)] / 3
                    + seen["side"][side(e)] / 2
                    - (2.0 if need_side else 0.0)
                )  # fmt: skip
                return (int(e.idea_id in used_ideas), spread)

            best = min(group, key=cost)
            group.remove(best)
            chosen.append(best)
            used_ideas.add(best.idea_id)
            seen["band"][band(best)] += 1
            seen["teacher"][best.teacher.model if best.teacher else ""] += 1
            seen["quality"][quality(best)] += 1
            seen["side"][side(best)] += 1
    return chosen, {k: dict(v) for k, v in seen.items()} | {"ideas": len(used_ideas)}


def assign(chosen: Sequence[TrainingExample]) -> dict[str, list[TrainingExample]]:
    """Half of each dimension to each reviewer, alternating down a score-sorted list."""
    shares: dict[str, list[TrainingExample]] = {name: [] for name in REVIEWERS}
    for number, dimension in enumerate(DIMENSIONS):
        group = sorted(
            (e for e in chosen if e.request.dimension.value == dimension),
            key=lambda e: (band(e), e.target.score or 0, e.example_id),
        )
        for i, e in enumerate(group):
            shares[REVIEWERS[(i + number) % 2]].append(e)
    return shares


def card_links(snapshot: Path | None, cards: set[str]) -> dict[str, dict[str, str]]:
    if snapshot is None or not cards:
        return {}
    found: dict[str, dict[str, str]] = {}
    with gzip.open(snapshot / "cards.jsonl.gz", "rt", encoding="utf-8") as handle:
        for line in handle:
            card = json.loads(line)["card"]
            if card["id"] in cards:
                found[card["id"]] = {"name": card.get("name", ""), "url": card["primary_url"]}
    return found


def display(e: TrainingExample, links: dict[str, dict[str, str]]) -> dict[str, Any]:
    """What a reviewer sees. The teacher's judgment is deliberately not part of it."""
    row = review_rows([e], 1, 0)[0]
    return {
        "example_id": e.example_id, "dimension": e.request.dimension.value,
        "idea_text": e.request.idea_text, "profile": row["profile"], "rubric": row["rubric"],
        "anchors": dict(sorted(e.request.rubric.anchors.items())),
        "question": e.request.rubric.question,
        "evidence": [
            {"id": x.evidence_id, "source": x.source, "quote": x.quote}
            | links.get(x.evidence_id.split("#")[0], {})
            for x in e.request.evidence
        ],
    }  # fmt: skip


def prepare(args: argparse.Namespace) -> None:
    out = outside_repo(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    pairs = []
    for spec in args.store:
        label, _, directory = spec.partition("=")
        if not label or not Path(directory).is_dir():
            raise SystemExit(f"--store needs LABEL=DIR with an existing DIR, got {spec!r}")
        pairs.append((label, Path(directory)))
    manifest = snapshot_stores(pairs, out / "snapshot")
    items = [i for path in args.requests for i in load_items(path)]
    stores = [(label, Store(out / "snapshot" / label)) for label, _ in pairs]
    merged, summary = merge_stores(items, stores)
    accepted = sum(
        1 for _, s in stores for r in s.results if r["status"] == "accepted"
    )  # fmt: skip
    ids: set[str] = set()
    texts: set[str] = set()
    for path in args.protect:
        more_ids, more_texts = protected_ideas(json.loads(path.read_text(encoding="utf-8")))
        ids |= more_ids
        texts |= more_texts
    good = [e for e in merged if verified(e)]
    kept, excluded = assign_splits(good, args.dev_share, ids, texts, test_share=args.test_share)
    (out / "split.jsonl").write_text(dump(kept), encoding="utf-8")
    pool = [e for e in kept if grounded(e)]
    chosen, balance = select(pool, args.seed, args.heldout)
    shares = assign(chosen)
    all_links = card_links(
        args.snapshot, {x.evidence_id.split("#")[0] for e in chosen for x in e.request.evidence}
    )
    for name, share in shares.items():
        rows = [display(e, all_links) for e in share]
        (out / f"assignment-{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
    by_split = Counter(e.split for e in kept)
    kb_split = Counter(e.split for e in pool)
    reviewed_split = Counter(e.split for e in chosen)
    report = {
        "snapshot": manifest, "accepted_in_stores": accepted, "merged": len(merged),
        "failed_evidence_check": len(merged) - len(good), "excluded_as_protected": excluded,
        "kept": len(kept), "kb_grounded": len(pool), "supplementary": len(kept) - len(pool),
        "by_split_all": dict(by_split), "by_split_kb": dict(kb_split),
        "by_teacher": summary["by_teacher_model"], "reviewed": len(chosen),
        "reviewed_by_split": dict(reviewed_split), "balance": balance,
        "per_reviewer": {n: len(s) for n, s in shares.items()},
        "per_reviewer_dimension": {
            n: dict(Counter(e.request.dimension.value for e in s)) for n, s in shares.items()
        },
        "projected_training_examples": {
            "train_now": by_split["train"],
            "if_every_reviewed_train_example_were_rejected": by_split["train"]
            - reviewed_split["train"],
            "held_out_validation": by_split["dev"], "held_out_test": by_split["test"],
            "note": "reviewer rejections are unknown until the review is done",
        },
    }  # fmt: skip
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


PAGE = """<!doctype html><meta charset=utf-8><title>M10t review</title>
<style>body{font:15px system-ui;margin:0;display:flex;height:100vh}
#l,#r{overflow:auto;padding:14px}#l{width:58%;border-right:1px solid #ccc}#r{width:42%}
pre{white-space:pre-wrap;margin:4px 0}.ev{border:1px solid #ddd;padding:6px;margin:6px 0}
.t{background:#fff6dc;padding:8px;border:1px solid #e0c36a}
button{margin:4px 4px 4px 0;padding:6px 12px}input,textarea{font:inherit}
textarea{width:98%}small{color:#666}</style>
<div id=l></div><div id=r></div>
<script>
let items=[],i=0,teacher=null;const R=document.getElementById('r'),L=document.getElementById('l');
async function api(p,b){const r=await fetch(p,b?{method:'POST',body:JSON.stringify(b)}:{});
 if(!r.ok)throw new Error(await r.text());return r.json()}
async function boot(){items=await api('/api/items');i=Math.max(0,items.findIndex(x=>!x.done));
 if(items.every(x=>x.done))i=0;show()}
function esc(s){return String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]))}
function show(){teacher=null;const x=items[i];
 L.innerHTML=`<b>${i+1}/${items.length}</b> <small>${items.filter(a=>a.done).length} done</small>
 <button onclick="go(-1)">Prev</button><button onclick="go(1)">Next</button>
 <h3>${esc(x.dimension)}: ${esc(x.question)}</h3><b>Idea</b><pre>${esc(x.idea_text)}</pre>
 <b>Profile</b><pre>${esc(x.profile)}</pre><b>Rubric</b><pre>${Object.entries(x.anchors)
 .map(([k,v])=>k+': '+esc(v)).join('\\n')}</pre><b>Evidence</b>`+x.evidence.map(e=>
 `<div class=ev><b>${esc(e.id)}</b> (${esc(e.source)}) ${e.url?`<a href="${esc(e.url)}"
 target=_blank>${esc(e.name||e.url)}</a>`:''}<pre>${esc(e.quote)}</pre></div>`).join('');
 const prev=x.done?'<p><b>Already reviewed:</b> '+esc(x.done)+'</p>':'';
 R.innerHTML=prev+`<h3>1. Your own judgment (before you see the teacher's)</h3>
 abstain <input type=checkbox id=ab> score 0-5 <input id=sc size=3> confidence 0-1
 <input id=cf size=3><br>note<br><textarea id=n1 rows=2></textarea><br>
 <button onclick=reveal()>Save mine and reveal teacher</button><div id=t></div>`}
function go(d){i=Math.min(items.length-1,Math.max(0,i+d));show()}
async function reveal(){const x=items[i];
 const b={example_id:x.example_id,abstain:ab.checked,score:sc.value,confidence:cf.value,note:n1.value};
 if(!b.abstain&&(b.score===''||isNaN(+b.score))){alert('Enter your score (or tick abstain).');return}
 teacher=await api('/api/reveal',b);const t=teacher;
 document.getElementById('t').innerHTML=`<div class=t><b>Teacher</b> (${esc(t.model)})<br>
 abstain ${t.abstain} score ${t.score} confidence ${t.confidence}<br>cited ${esc(t.evidence_ids.join(' '))}
 <pre>${esc(t.reason)}</pre><small>${esc(JSON.stringify(t.gates))}</small></div>
 ${aiBox(t.ai)}<h3>2. Decision</h3><button onclick="decide('accepted')">Accept</button>
 <button onclick="decide('rejected')">Reject</button><button onclick="corr()">Correct...</button>
 <div id=c></div><br>note<br><textarea id=n2 rows=2></textarea>`}
function aiBox(a){if(!a)return '';const c=a.proposed_correction;
 return `<div class=t style="background:#e8f1ff;border-color:#8ab"><b>AI suggestion (not a human review)</b>: ${esc(a.recommendation)}
 <br><small>${esc(a.issues.join(', '))}</small><pre>${esc(a.rationale)}</pre>`+(c?`<small>proposed: abstain ${c.abstain}
 score ${c.score} conf ${c.confidence} cites ${esc(c.evidence_ids.join(' '))}</small><pre>${esc(c.reason)}</pre>
 <button onclick="corr(true)">Load AI correction into the form</button>`:'')+`</div>`}
function corr(useAi){const t=useAi&&teacher.ai&&teacher.ai.proposed_correction?teacher.ai.proposed_correction:teacher;c.innerHTML=`abstain <input type=checkbox id=ca ${t.abstain?'checked':''}>
 score <input id=cs size=3 value="${t.score??''}"> confidence <input id=cc size=3 value="${t.confidence??''}"><br>
 evidence ids (space separated, with #c suffix)<br><input id=ci size=60 value="${esc(t.evidence_ids.join(' '))}">
 <br>reason (must contain each cited id)<br><textarea id=cr rows=3>${esc(t.reason)}</textarea>
 <br><button onclick="decide('corrected')">Save correction</button>`}
async function decide(d){const b={example_id:items[i].example_id,decision:d,note:n2.value};
 if(d==='corrected'){Object.assign(b,{corrected_abstain:ca.checked,corrected_score:cs.value,
  corrected_confidence:cc.value,corrected_evidence_ids:ci.value,corrected_reason:cr.value})}
 try{await api('/api/decide',b)}catch(e){alert(e.message);return}
 items[i].done=d;if(i<items.length-1)i++;show()}
boot()
</script>"""


def read_log(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def number(value: Any) -> float | None:
    text = str(value).strip()
    return float(text) if text else None


class Review:
    """State of one reviewer's session. The log is append-only and the only record."""

    def __init__(self, directory: Path, reviewer: str, ai: bool = False) -> None:
        self.reviewer = reviewer
        self.ai: dict[str, Any] = {}
        if ai:  # AI suggestions are shown only after the reviewer's own judgment is saved
            path = directory / "ai-suggestions.json"
            rows = json.loads(path.read_text(encoding="utf-8"))["suggestions"]
            self.ai = {r["example_id"]: r for r in rows}
        self.items = [
            json.loads(x)
            for x in (directory / f"assignment-{reviewer}.jsonl").read_text("utf-8").splitlines()
            if x
        ]
        split = {e.example_id: e for e in load(directory / "split.jsonl")}
        self.examples = {i["example_id"]: split[i["example_id"]] for i in self.items}
        self.path = directory / f"review-{reviewer}.jsonl"

    def append(self, row: dict[str, Any]) -> None:
        row |= {"reviewer": self.reviewer, "at": datetime.now(UTC).isoformat()}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def status(self) -> list[dict[str, Any]]:
        done = {r["example_id"]: r["decision"] for r in read_log(self.path) if "decision" in r}
        return [i | {"done": done.get(i["example_id"], "")} for i in self.items]

    def reveal(self, body: dict[str, Any]) -> dict[str, Any]:
        e = self.examples[body["example_id"]]
        self.append(
            {"example_id": e.example_id, "kind": "independent", "abstain": bool(body["abstain"]),
             "score": number(body["score"]), "confidence": number(body["confidence"]),
             "note": str(body["note"])[:600], "ai_shown": bool(self.ai)}
        )  # fmt: skip
        t = e.target
        return {
            "model": e.teacher.model if e.teacher else "", "abstain": t.abstain,
            "score": t.score, "confidence": t.confidence, "evidence_ids": t.evidence_ids,
            "reason": t.reason, "ai": self.ai.get(e.example_id),
            "gates": {k: v for k, v in t.model_dump().items()
                      if k in ("estimated_build_hours", "legal_or_safety_blocker",
                               "duplicate_product", "duplicate_evidence_id") and v is not None},
        }  # fmt: skip

    def decide(self, body: dict[str, Any]) -> None:
        e = self.examples[body["example_id"]]
        seen = {r["example_id"] for r in read_log(self.path) if r.get("kind") == "independent"}
        if e.example_id not in seen:
            raise ValueError("record your own judgment first")
        row: dict[str, Any] = {
            "example_id": e.example_id, "kind": "decision", "decision": body["decision"],
            "note": str(body.get("note", ""))[:600], "ai_shown": bool(self.ai),
        }  # fmt: skip
        if body["decision"] == "corrected":
            fix = {k: body[k] for k in body if k.startswith("corrected_")}
            ModelJudgment(
                abstain=bool(fix["corrected_abstain"]), score=number(fix["corrected_score"]),
                confidence=number(fix["corrected_confidence"]),
                evidence_ids=str(fix["corrected_evidence_ids"]).split(),
                reason=str(fix["corrected_reason"]),
                basis=e.target.basis,
            )  # fmt: skip
            row |= fix
        elif body["decision"] not in ("accepted", "rejected"):
            raise ValueError("unknown decision")
        self.append(row)


def serve(args: argparse.Namespace) -> None:
    review = Review(outside_repo(args.dir), args.reviewer, args.ai)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/api/items":
                self._send(200, json.dumps(review.status()).encode())
            else:
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")

        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            try:
                if self.path == "/api/reveal":
                    self._send(200, json.dumps(review.reveal(body)).encode())
                else:
                    review.decide(body)
                    self._send(200, b"{}")
            except (ValueError, KeyError) as exc:
                self._send(400, str(exc).encode(), "text/plain")

        def log_message(self, *_: Any) -> None:
            return

    url = f"http://127.0.0.1:{args.port}/"
    print(f"Reviewing as {args.reviewer}: {url}  (Ctrl+C to stop; progress is saved)")
    if not args.no_browser:
        webbrowser.open(url)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


def import_reviews(args: argparse.Namespace) -> None:
    out = outside_repo(args.out)
    directory = outside_repo(args.dir)
    examples = load(directory / "split.jsonl")
    rows: list[dict[str, str]] = []
    agree: list[float] = []
    by_id = {e.example_id: e for e in examples}
    for name in REVIEWERS:
        log = read_log(directory / f"review-{name}.jsonl")
        mine = {r["example_id"]: r for r in log if r.get("kind") == "independent"}
        final = {r["example_id"]: r for r in log if r.get("kind") == "decision"}  # last one wins
        for key, row in final.items():
            own = mine.get(key, {})
            if own.get("score") is not None and by_id[key].target.score is not None:
                agree.append(abs(own["score"] - by_id[key].target.score))
            note = f"independent score {own.get('score')}, conf {own.get('confidence')}"
            note += f"; {row['note']}" if row.get("note") else ""
            rows.append(
                {
                    "example_id": key,
                    "reviewer": name,
                    "decision": row["decision"],
                    "errors_found": "",
                    "note": note,
                    "corrected_abstain": str(row.get("corrected_abstain", "")).lower(),
                    "corrected_score": str(row.get("corrected_score") or ""),
                    "corrected_confidence": str(row.get("corrected_confidence") or ""),
                    "corrected_evidence_ids": str(row.get("corrected_evidence_ids", "")),
                    "corrected_reason": str(row.get("corrected_reason", "")),
                }  # fmt: skip
            )
    updated, outcome = apply_review(examples, rows, datetime.now(UTC))
    out.write_text(dump(updated), encoding="utf-8")
    checked = [e for e in updated if e.human_check and e.usable]
    held = [e for e in checked if e.split in ("dev", "test")]
    print(json.dumps(
        {"outcome": dict(outcome),
         "mean_abs_score_gap_reviewer_vs_teacher": round(sum(agree) / len(agree), 3) if agree else None,
         "human_checked_usable": len(checked), "held_out_human_checked": len(held),
         "usable_by_split": dict(Counter(e.split for e in updated if e.usable))}, indent=2))  # fmt: skip


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--requests", type=Path, nargs="+", required=True)
    p.add_argument("--store", action="append", required=True, metavar="LABEL=DIR")
    p.add_argument("--protect", type=Path, nargs="+", required=True)
    p.add_argument("--snapshot", type=Path, help="M6 snapshot directory, for source links")
    p.add_argument("--seed", type=int, default=5)
    p.add_argument("--dev-share", type=float, default=0.2)
    p.add_argument("--test-share", type=float, default=0.1)
    p.add_argument("--heldout", type=int, default=24, help="reviewed examples from dev/test ideas")
    p = sub.add_parser("serve")
    p.add_argument("--dir", type=Path, required=True)
    p.add_argument("--reviewer", choices=REVIEWERS, required=True)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--ai", action="store_true", help="show AI suggestions after your own judgment")
    p = sub.add_parser("import")
    p.add_argument("--dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    {"prepare": prepare, "serve": serve, "import": import_reviews}[args.command](args)


if __name__ == "__main__":
    main()
