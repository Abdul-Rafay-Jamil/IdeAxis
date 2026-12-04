"""SFT core: Qwen3-style template, loss masking and the bundles. No model or GPU is used.

The tokenizer below imitates the parts of the Qwen3 chat template that matter (role markers,
the empty think block when thinking is disabled, ``<|im_end|>``). The real tokenizer is checked
at the top of the Kaggle notebook before any training step.
"""

import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest

from scripts.m10t_dataset import chat_record
from scripts.m10t_sft import (
    END_TOKEN,
    IGNORE,
    SftConfig,
    check_masking,
    check_template_prefix,
    encode,
    length_stats,
    prompt_text,
    split_record,
    summarise_log,
)
from scripts.m10t_train_bundle import eval_rows, train_manifest, write_train_bundle
from services.model.prompt import PROMPT_VERSION_V3
from tests.test_m10t_dataset import example

SPECIAL = ["<|im_start|>", "<|im_end|>", "<think>", "</think>", "<|endoftext|>"]
THINK = "<think>\n\n</think>\n\n"
KWARGS = {"enable_thinking": False}


class ToyQwen:
    """Special tokens are one id each; everything else is one id per character."""

    def __init__(self, template_bug: bool = False) -> None:
        self.bug = template_bug
        self._pattern = re.compile("(" + "|".join(re.escape(s) for s in SPECIAL) + ")")

    def apply_chat_template(self, messages: list[dict[str, str]], **kw: Any) -> str:
        think = "" if kw.get("enable_thinking", True) else THINK
        text = ""
        for message in messages:
            body = message["content"]
            if message["role"] == "assistant":
                body = (think if not self.bug else "") + body
            text += f"<|im_start|>{message['role']}\n{body}<|im_end|>\n"
        if kw.get("add_generation_prompt"):
            text += f"<|im_start|>assistant\n{think}"
        return text

    def __call__(self, text: str, **_: Any) -> dict[str, list[int]]:
        ids = []
        for piece in self._pattern.split(text):
            if piece in SPECIAL:
                ids.append(1_000_000 + SPECIAL.index(piece))
            else:
                ids.extend(ord(c) for c in piece)
        return {"input_ids": ids}

    def decode(self, ids: list[int]) -> str:
        return "".join(SPECIAL[i - 1_000_000] if i >= 1_000_000 else chr(i) for i in ids)


def record(n: int = 1) -> dict[str, Any]:
    return chat_record(example(n))


def test_the_prompt_is_the_serving_prompt_with_thinking_disabled() -> None:
    messages, answer = split_record(record())
    text = prompt_text(ToyQwen(), messages, KWARGS)
    assert text.endswith("<|im_start|>assistant\n" + THINK) and answer not in text
    assert json.loads(answer)["abstain"] is False


def test_loss_falls_on_the_answer_and_the_end_token_only() -> None:
    tok = ToyQwen()
    encoded = encode(tok, record(), 100_000, KWARGS)
    assert encoded is not None
    ids, labels = encoded["input_ids"], encoded["labels"]
    assert len(ids) == len(labels) == len(encoded["attention_mask"])
    trained = [i for i, label in zip(ids, labels, strict=True) if label != IGNORE]
    _, answer = split_record(record())
    assert tok.decode(trained) == answer + END_TOKEN
    assert trained[-1] == 1_000_001  # the stop token is trained, so the model learns to stop
    first = next(n for n, label in enumerate(labels) if label != IGNORE)
    assert all(label == IGNORE for label in labels[:first])
    assert labels[first:] == ids[first:]
    report = check_masking(tok, record(), KWARGS)
    assert report["trained_tokens"] == len(trained) and report["prompt_tokens"] == first


def test_a_record_that_does_not_fit_is_dropped_never_truncated() -> None:
    assert encode(ToyQwen(), record(), 50, KWARGS) is None
    assert encode(ToyQwen(), record(), 100_000, KWARGS) is not None


def test_the_template_check_catches_a_template_that_differs_from_serving() -> None:
    check_template_prefix(ToyQwen(), record(), KWARGS)
    with pytest.raises(AssertionError, match="differently from serving"):
        check_template_prefix(ToyQwen(template_bug=True), record(), KWARGS)


def test_a_malformed_record_is_refused() -> None:
    bad: dict[str, Any] = {
        "messages": [{"role": "user", "content": "x"}, {"role": "assistant", "content": "{}"}]
    }
    with pytest.raises(ValueError, match="one system, one user"):
        split_record(bad)
    broken = record() | {
        "messages": record()["messages"][:2] + [{"role": "assistant", "content": "no"}]
    }
    with pytest.raises(ValueError):
        split_record(broken)


def test_config_records_every_setting_and_the_effective_batch() -> None:
    config = SftConfig().as_record()
    assert config["mode"] == "lora_fp16" and config["effective_batch"] == 16
    assert config["template_kwargs"] == {"enable_thinking": False}
    assert config["base_revision"] == "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"
    assert SftConfig(mode="qlora_4bit").mode == "qlora_4bit"


def test_training_logs_are_summarised_to_aggregates() -> None:
    history = [
        {"step": 10, "loss": 1.5}, {"step": 20, "loss": 1.0},
        {"step": 25, "eval_loss": 0.9}, {"step": 40, "loss": 0.7}, {"step": 50, "eval_loss": 0.8},
    ]  # fmt: skip
    summary = summarise_log(history)
    assert summary["first_loss"] == 1.5 and summary["last_loss"] == 0.7
    assert summary["best_eval_loss"] == 0.8 and summary["eval_loss_curve"] == [(25, 0.9), (50, 0.8)]
    assert length_stats([10, 20, 30, 40])["max"] == 40 and length_stats([]) == {"n": 0}


# --- bundles -------------------------------------------------------------------------------------


def test_training_bundle_requires_a_clean_protected_idea_check(tmp_path: Path) -> None:
    train = "".join(json.dumps(record(n)) + "\n" for n in range(1, 4))
    dev = json.dumps(record(9)) + "\n"
    clean = {"protected_texts": 40, "leaks": {"train.chat.jsonl": []}}
    manifest = train_manifest(train, dev, clean, PROMPT_VERSION_V3)
    assert manifest["train_records"] == 3 and manifest["dev_records"] == 1
    assert manifest["protected_idea_check"]["leaks"] == 0 and len(manifest["train_sha256"]) == 64
    bad_reports: list[dict[str, Any]] = [
        {}, {"leaks": {}}, {"leaks": {"train.chat.jsonl": [{"idea_id": "x"}]}},
    ]  # fmt: skip
    for bad in bad_reports:
        with pytest.raises(ValueError, match="protected-idea check"):
            train_manifest(train, dev, bad, PROMPT_VERSION_V3)
    path = write_train_bundle(manifest, train, dev, tmp_path, "bundle")
    names = set(zipfile.ZipFile(path).namelist())
    assert {"data/train.chat.jsonl", "data/dev.chat.jsonl", "data/manifest.json",
            "scripts/m10t_sft.py", "services/model/prompt.py"} <= names  # fmt: skip


def test_the_evaluation_bundle_holds_only_human_checked_examples_of_one_split() -> None:
    check = {"reviewer": "momin", "checked_at": "2026-12-05T00:00:00Z", "decision": "accepted"}
    checked = example(1, origin="human_checked", human_check=check, split="test")
    draft = example(2, split="test")
    other_split = example(3, origin="human_checked", human_check=check, split="dev")
    rows = eval_rows([checked, draft, other_split], "test")
    assert [r["probe"] for r in rows] == ["idea_1"] and len(str(rows[0]["request_key"])) == 16
    target = rows[0]["target"]
    assert (
        isinstance(target, dict) and target["blind"] is False and target["reviewers"] == ["momin"]
    )
    assert target["grade"] == "human_checked_from_teacher_draft"


# --- checkpoints ---


def make_checkpoint(root: Path, step: int, complete: bool = True) -> Path:
    path = root / f"checkpoint-{step}"
    path.mkdir(parents=True)
    (path / "adapter_model.safetensors").write_bytes(b"x")
    if complete:
        (path / "trainer_state.json").write_text(json.dumps({"global_step": step}))
    return path


def test_resume_picks_the_newest_complete_checkpoint_and_skips_a_cut_off_one(
    tmp_path: Path,
) -> None:
    from scripts.m10t_sft import latest_checkpoint

    assert latest_checkpoint(tmp_path / "missing") is None and latest_checkpoint(tmp_path) is None
    make_checkpoint(tmp_path, 50)
    make_checkpoint(tmp_path, 100)
    make_checkpoint(tmp_path, 150, complete=False)  # the session died while saving this one
    (tmp_path / "checkpoint-200").write_text("a file, not a folder")
    (tmp_path / "other-300").mkdir()
    assert latest_checkpoint(tmp_path) == str(tmp_path / "checkpoint-100")
    (tmp_path / "checkpoint-100" / "trainer_state.json").write_text("{not json")
    assert latest_checkpoint(tmp_path) == str(tmp_path / "checkpoint-50")


def test_a_checkpoint_from_an_earlier_session_can_be_imported_to_resume(tmp_path: Path) -> None:
    from scripts.m10t_sft import import_checkpoint, latest_checkpoint

    inputs, work = tmp_path / "input" / "saved", tmp_path / "work"
    make_checkpoint(inputs, 50)
    make_checkpoint(inputs, 100)
    assert import_checkpoint([tmp_path / "nothing"], work) is None
    resumed = import_checkpoint([tmp_path / "input"], work)
    assert resumed == str(work / "checkpoint-100") == latest_checkpoint(work)
    assert (work / "checkpoint-100" / "adapter_model.safetensors").exists()
    assert import_checkpoint([tmp_path / "input"], work) == resumed  # idempotent
