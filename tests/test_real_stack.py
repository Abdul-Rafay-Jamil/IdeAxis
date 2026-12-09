"""The native real-model launcher must stop, never substitute, when the weights are wrong."""

from pathlib import Path

import pytest

from scripts import real_stack


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr("sys.argv", ["real_stack", *args])
    real_stack.main()


def test_refuses_to_start_when_the_gguf_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="not verified: missing"):
        run_main(monkeypatch, "--gguf", str(tmp_path / "qwen3-1.7b-ft-q4_k_m.gguf"))


def test_refuses_a_file_that_does_not_match_the_pinned_checksum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "qwen3-1.7b-ft-q4_k_m.gguf"
    fake.write_bytes(b"not the fine-tuned model")
    with pytest.raises(SystemExit, match="not verified: size mismatch"):
        run_main(monkeypatch, "--gguf", str(fake))


def test_refuses_another_models_filename_for_the_finetuned_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = tmp_path / "qwen2.5-1.5b-instruct-q4_k_m.gguf"
    other.write_bytes(b"x")
    with pytest.raises(SystemExit, match="does not match the pinned model"):
        run_main(monkeypatch, "--gguf", str(other))
