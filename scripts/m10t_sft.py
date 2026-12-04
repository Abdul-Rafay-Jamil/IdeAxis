"""Supervised fine-tuning core for M10 (Qwen3-1.7B): tokenisation, loss masking and checks.

This module imports no ML library, so it is unit-tested without a GPU and is copied into the
training bundle for the Kaggle notebook (``jobs/m10/kaggle_m10_finetune.ipynb``). The notebook
supplies the tokenizer. Nothing here trains anything.

The training text is exactly what the model sees at serving time plus the answer:

    prompt  = chat template of the system and user messages, with the generation prompt and
              thinking DISABLED (Qwen3 appends an empty ``<think></think>`` block)
    target  = the answer JSON followed by ``<|im_end|>``

Loss is computed on the target only (the answer and the end token), never on the prompt, so the
model is trained to write the judgment and to stop, and the evidence it reads is not a training
target. Prompt and target are tokenised separately and joined, which is how serving works too:
the prompt is encoded alone and the model continues it.
"""

import json
import re
import shutil
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol

IGNORE = -100  # the label value PyTorch's cross-entropy skips
END_TOKEN = "<|im_end|>"
PAD_TOKEN = "<|endoftext|>"
TEMPLATE_KWARGS = {"enable_thinking": False}


class Tokenizer(Protocol):
    def apply_chat_template(self, messages: list[dict[str, str]], **kwargs: Any) -> str: ...

    def __call__(self, text: str, **kwargs: Any) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class SftConfig:
    """Every setting that affects the result. It is written to the training record."""

    base_repo: str = "Qwen/Qwen3-1.7B"
    base_revision: str = "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"
    mode: str = "lora_fp16"  # "lora_fp16", or "qlora_4bit" when GPU memory is insufficient
    rank: int = 16
    alpha: int = 32
    dropout: float = 0.05
    target_modules: tuple[str, ...] = (
        "q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj",
    )  # fmt: skip
    learning_rate: float = 2e-4
    epochs: float = 3.0
    warmup_ratio: float = 0.03
    scheduler: str = "cosine"
    weight_decay: float = 0.0
    max_length: int = 2048
    per_device_batch: int = 1
    grad_accum: int = 16
    seed: int = 5
    save_steps: int = 50
    eval_strategy: str = "epoch"
    gradient_checkpointing: bool = True
    template_kwargs: Mapping[str, Any] = field(default_factory=lambda: dict(TEMPLATE_KWARGS))

    def as_record(self) -> dict[str, Any]:
        return asdict(self) | {"effective_batch": self.per_device_batch * self.grad_accum}


def split_record(record: Mapping[str, Any]) -> tuple[list[dict[str, str]], str]:
    """The prompt messages and the answer text of one exported chat record."""
    messages = [dict(m) for m in record["messages"]]
    if [m["role"] for m in messages] != ["system", "user", "assistant"]:
        raise ValueError("a training record is one system, one user and one assistant message")
    answer = messages.pop()["content"]
    json.loads(answer)  # the target must itself be a JSON object, as M10 parses it
    return messages, answer


def prompt_text(tok: Tokenizer, messages: list[dict[str, str]], kwargs: Mapping[str, Any]) -> str:
    return tok.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True, **dict(kwargs)
    )


def encode(
    tok: Tokenizer, record: Mapping[str, Any], max_length: int, kwargs: Mapping[str, Any]
) -> dict[str, list[int]] | None:
    """Token ids, labels (prompt masked) and attention mask. ``None`` when too long.

    A record that does not fit is dropped, never truncated: cutting the prompt would remove
    evidence the answer cites, and cutting the answer would teach the model to stop early.
    """
    messages, answer = split_record(record)
    prompt_ids = list(
        tok(prompt_text(tok, messages, kwargs), add_special_tokens=False)["input_ids"]
    )
    target_ids = list(tok(answer + END_TOKEN, add_special_tokens=False)["input_ids"])
    if len(prompt_ids) + len(target_ids) > max_length:
        return None
    ids = prompt_ids + target_ids
    return {
        "input_ids": ids,
        "labels": [IGNORE] * len(prompt_ids) + target_ids,
        "attention_mask": [1] * len(ids),
    }


def check_masking(
    tok: Tokenizer, record: Mapping[str, Any], kwargs: Mapping[str, Any]
) -> dict[str, Any]:
    """Raise unless loss falls on the answer and the end token only. Returns what was checked."""
    messages, answer = split_record(record)
    encoded = encode(tok, record, 10**9, kwargs)
    assert encoded is not None
    trained = [
        i
        for i, label in zip(encoded["input_ids"], encoded["labels"], strict=True)
        if label != IGNORE
    ]
    decode = getattr(tok, "decode")  # noqa: B009 - the Protocol keeps the notebook's tokenizer free
    if decode(trained) != answer + END_TOKEN:
        raise AssertionError("the trained tokens are not exactly the answer and the end token")
    if any(label != IGNORE for label in encoded["labels"][: len(encoded["labels"]) - len(trained)]):
        raise AssertionError("a prompt token carries a label")
    prompt = prompt_text(tok, messages, kwargs)
    return {
        "prompt_tokens": len(encoded["input_ids"]) - len(trained),
        "trained_tokens": len(trained),
        "prompt_ends_with": prompt[-24:],
    }


def check_template_prefix(
    tok: Tokenizer, record: Mapping[str, Any], kwargs: Mapping[str, Any]
) -> None:
    """The full conversation rendered by the template must start with the serving prompt, and
    the text after it must be the answer then the end token. Otherwise training would not match
    what the model is served."""
    messages, answer = split_record(record)
    serving = prompt_text(tok, messages, kwargs)
    full = tok.apply_chat_template(
        [*messages, {"role": "assistant", "content": answer}], tokenize=False, **dict(kwargs)
    )
    if not full.startswith(serving):
        raise AssertionError("the template renders the training turn differently from serving")
    rest = full[len(serving) :]
    if not rest.startswith(answer + END_TOKEN):
        raise AssertionError(f"unexpected text after the serving prompt: {rest[:60]!r}")


def length_stats(lengths: Sequence[int]) -> dict[str, Any]:
    if not lengths:
        return {"n": 0}
    ordered = sorted(lengths)
    p95 = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
    return {
        "n": len(ordered), "min": ordered[0], "median": ordered[len(ordered) // 2],
        "p95": p95, "max": ordered[-1],
    }  # fmt: skip


def summarise_log(history: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Aggregates from a trainer's ``log_history``: loss curve, evaluation loss and counts."""
    train = [(h["step"], h["loss"]) for h in history if "loss" in h and "step" in h]
    evals = [(h["step"], h["eval_loss"]) for h in history if "eval_loss" in h and "step" in h]
    return {
        "logged_steps": len(train),
        "first_loss": train[0][1] if train else None,
        "last_loss": train[-1][1] if train else None,
        "train_loss_curve": train,
        "eval_loss_curve": evals,
        "best_eval_loss": min((v for _, v in evals), default=None),
    }


def dataset_counts(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "records": len(records),
        "origins": dict(Counter(str(r.get("origin")) for r in records)),
    }


_CHECKPOINT = re.compile(r"^checkpoint-(\d+)$")


def latest_checkpoint(directory: Path) -> str | None:
    """The newest COMPLETE trainer checkpoint in ``directory``, or ``None``.

    The trainer writes ``trainer_state.json`` last, so a checkpoint without a readable one was
    cut off by a crash and is skipped: resuming from it would load a half-written state.
    """
    best: tuple[int, Path] | None = None
    if not directory.is_dir():
        return None
    for child in directory.iterdir():
        match = _CHECKPOINT.match(child.name)
        if not (match and child.is_dir()):
            continue
        try:
            json.loads((child / "trainer_state.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        step = int(match.group(1))
        if best is None or step > best[0]:
            best = (step, child)
    return str(best[1]) if best else None


def import_checkpoint(roots: Sequence[Path], destination: Path) -> str | None:
    """Copy the newest complete checkpoint found under ``roots`` (for example a dataset that
    holds a checkpoint saved by an earlier, interrupted session) into ``destination``."""
    candidates: list[tuple[int, Path]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("checkpoint-*"):
            found = latest_checkpoint(path.parent)
            if found and Path(found) == path:
                candidates.append((int(path.name.split("-")[1]), path))
    if not candidates:
        return None
    step, source = max(candidates)
    target = destination / source.name
    if not target.exists():
        shutil.copytree(source, target)
    return latest_checkpoint(destination)
