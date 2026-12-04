"""The fine-tuning notebook cannot run here (it needs a GPU), so these tests pin what it must do."""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NB = json.loads((ROOT / "jobs/m10/kaggle_m10_finetune.ipynb").read_text(encoding="utf-8"))
CODE = [("".join(c["source"])) for c in NB["cells"] if c["cell_type"] == "code"]
ALL = "\n".join(CODE)


def test_every_code_cell_is_valid_python_and_has_no_outputs() -> None:
    for source in CODE:
        ast.parse(source)
    assert all(c.get("outputs", []) == [] for c in NB["cells"] if c["cell_type"] == "code")


def test_it_trains_in_fp16_with_the_qwen3_template_and_thinking_disabled() -> None:
    assert "bf16=False" in ALL and "fp16=True" in ALL and "USE_BF16 = False" in ALL
    assert 'BASE_REPO = "Qwen/Qwen3-1.7B"' in ALL and "BASE_REVISION" in ALL
    assert "check_template_prefix" in ALL and "check_masking" in ALL
    assert '{"enable_thinking": False}' in ALL and "<|im_end|>" in ALL
    assert 'tok.pad_token == "<|endoftext|>"' in ALL


def test_lora_is_preferred_with_an_automatic_qlora_fallback_on_out_of_memory() -> None:
    assert 'MODE = "lora_fp16"' in ALL and 'ACTUAL_MODE = "qlora_4bit"' in ALL
    assert "torch.cuda.OutOfMemoryError" in ALL and "AUTO_FALLBACK" in ALL
    assert "load_in_4bit=True" in ALL and "bnb_4bit_compute_dtype=torch.float16" in ALL
    assert "p.data = p.data.float()" in ALL  # fp16 gradients cannot be unscaled


def test_it_checkpoints_resumes_and_records_the_run() -> None:
    assert "save_steps=CONFIG.save_steps" in ALL and "resume_from_checkpoint=LAST" in ALL
    assert "latest_checkpoint(CKPT)" in ALL and "import_checkpoint(" in ALL
    for field in ('"config"', '"first_loss"', "gpu_memory", "runtime_seconds", "adapter_sha256"):
        assert field in ALL or field in json.dumps(NB)
    assert "summarise_log(trainer.state.log_history)" in ALL
    assert "save_pretrained(str(ADAPTER))" in ALL


def test_it_refuses_a_bundle_that_did_not_pass_the_protected_idea_check() -> None:
    assert 'MANIFEST["protected_idea_check"]["leaks"] == 0' in ALL
    assert 'MANIFEST["prompt_version"] == "m10-prompt@v3"' in ALL
    assert "train_sha256" in ALL and "dev_sha256" in ALL


def test_training_libraries_are_installed_in_the_notebook_only() -> None:
    requirements = "\n".join(
        p.read_text(encoding="utf-8").lower() for p in ROOT.glob("requirements*.txt")
    )
    assert "peft" not in requirements and "bitsandbytes" not in requirements
    assert "pip" in ALL and "peft" in ALL


def test_the_benchmark_notebook_can_score_the_adapter_on_the_same_requests() -> None:
    bench = (ROOT / "jobs/m10/kaggle_m10_benchmark.ipynb").read_text(encoding="utf-8")
    for needle in (
        "qwen3-1.7b-ft",
        "PeftModel",
        "merge_and_unload",
        "PROMPT_USED",
        "adapter_sha256",
    ):
        assert needle in bench
