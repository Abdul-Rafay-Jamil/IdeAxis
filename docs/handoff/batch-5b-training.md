# Batch 5B · Kaggle training and M10 handoff

The provisional Qwen3-1.7B FP16 LoRA run completed on 2026-12-06 at 22:57 PKT (17:57:36 UTC). The bundle records Git HEAD `662ed7c239bdbedda24c15c4af6c75820e4c5f31` and prompt `m10-prompt@v3` with thinking disabled.

| Measure | Recorded result |
| --- | --- |
| Pinned base | Qwen/Qwen3-1.7B at `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e` |
| Run | Tesla T4, FP16 LoRA, three epochs, 54 steps, fresh run |
| LoRA | Rank 16, alpha 32, dropout 0.05, seven attention and MLP projections, 17,432,576 trainable parameters |
| Settings | Learning rate 0.0002, cosine schedule, warmup ratio 0.03, effective batch 16, 2,048 tokens, seed 5 |
| Data | 278 train, 51 dev, zero length drops |
| Training loss | 0.543661 mean. Logged loss fell from 1.396806 at step 5 to 0.318580 at step 50 |
| Dev loss | 0.566717 at step 18, 0.528375 at step 36, 0.521561 at step 54 |
| Resources | 1,856.9 seconds wall time, 7.016 GiB peak GPU allocation |
| Versions | Torch 2.11.0+cu130, Transformers 5.20.2, PEFT 0.21.2, Accelerate 1.15.0 |

Verified the private ZIP in `E:/ideaxis-artifacts/m10/finetuned` by CRC. Its embedded training record matches the standalone JSON. The 392 FP32 tensors have contiguous payload ranges totaling 17,432,576 parameters, and the SHA-256 of `adapter_model.safetensors` matches the record: `d0e5aae93e75040bbf29f3c69960e3345646be7c3c595e991925436f48b1f1d3`. The PEFT config agrees with the recorded revision, rank, alpha, dropout and target projections. Adapter loading and inference have yet to be tested.

The loss curves measure fit to provisional labels. Training includes 184 KB-bearing requests. Three genuine human decisions exist across the candidate, with two usable references and one of those in test. The 300 KB-based examples, 60 hand checks, independent base/tuned/hosted comparison and tuned scoring deployment remain open. See [dataset recovery](batch-5b-recovery.md).

## Merge and convert

The inspected local M10 model directory has a Qwen2.5 GGUF and no pinned Qwen3 HF snapshot or merged export. Use the exact Qwen3 snapshot from the Kaggle cache if available. Run the following in the recorded training environment after extracting the verified adapter archive into a private `ADAPTER_DIR`. Set `MERGED_DIR` to a fresh private directory. If the cache misses, populate the exact revision once on the conversion host.

```python
import os

import torch
from huggingface_hub import snapshot_download
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

base_dir = snapshot_download(
    "Qwen/Qwen3-1.7B",
    revision="70d244cc86ccca08cf5af4e1e306ecf908b1ad5e",
    local_files_only=True,
)
adapter_dir = os.environ["ADAPTER_DIR"]
merged_dir = os.environ["MERGED_DIR"]
base = AutoModelForCausalLM.from_pretrained(base_dir, dtype=torch.float16)
model = PeftModel.from_pretrained(base, adapter_dir).merge_and_unload(safe_merge=True)
model.save_pretrained(merged_dir, safe_serialization=True)
AutoTokenizer.from_pretrained(adapter_dir).save_pretrained(merged_dir)
```

From a llama.cpp checkout at tag `b12973`, in a separate environment with the same release's `llama-quantize` on PATH, set `OUT` to a private output directory.

```bash
python -m pip install -r requirements/requirements-convert_hf_to_gguf.txt
python convert_hf_to_gguf.py "$MERGED_DIR" --outtype f16 --outfile "$OUT/qwen3-1.7b-ft-f16.gguf"
llama-quantize "$OUT/qwen3-1.7b-ft-f16.gguf" "$OUT/qwen3-1.7b-ft-q4_k_m.gguf" Q4_K_M
sha256sum "$OUT/qwen3-1.7b-ft-q4_k_m.gguf"
wc -c < "$OUT/qwen3-1.7b-ft-q4_k_m.gguf"
```

## Deploy through M10

1. Add `qwen3-1.7b-ft-q4_k_m` to `services/model/models.json`, using the existing Qwen3 entry as a field template. Set `kind` to `finetuned`, retain the pinned base and `{"enable_thinking": false}`, use a private artifact identifier for `repository`, and set `revision` to the full adapter hash. Fill `artifact`, `bytes` and `sha256` from the final quantized GGUF. Keep all weights outside Git and image build contexts.
2. Run `python -m services.model.verify_weights --models-dir <private-dir> --model-id qwen3-1.7b-ft-q4_k_m`. Start `llama-server -m <private-gguf> --host 127.0.0.1 --port 18080 --ctx-size 4096 --parallel 1 --threads 2 --jinja --no-ui`. Test the M10 API using its existing image or app factory, with model ID set to the new entry, runtime URL `http://127.0.0.1:18080`, and `IDEAXIS_MODEL_PROMPT_VERSION=m10-prompt@v3`.
3. Provision the GGUF privately into the `model-weights` PVC. Set `IDEAXIS_MODEL_MODEL_ID` and `IDEAXIS_MODEL_ARTIFACT=qwen3-1.7b-ft-q4_k_m.gguf` in `model-config`. The weights verifier and llama sidecar share the artifact setting. Set `IDEAXIS_MODEL_PROMPT_VERSION=m10-prompt@v3` in `model-config` and `IDEAXIS_SCORERS_PROMPT_VERSION=m10-prompt@v3` in `scorers-config`. Build and load the M10 image with the updated manifest using `minikube -p ideaxis image load`, then apply `kubectl --context ideaxis apply -k k8s-scoring`. Restart model and scorers if needed to reload ConfigMaps. See [M10 inference](../architecture/m10-inference.md).
4. Check `kubectl --context ideaxis rollout status deployment/model --timeout=120s`, then check M10 `/ready`, authenticated `/internal/model` and one `/internal/score` request with the managed internal token. Verify fine-tuned identity, prompt v3, and a valid cited judgment or permitted abstention. Record actual memory and latency.

Merge, conversion, runtime smoke and deployment commands are pending execution. The current manifest and overlay continue to select the existing pretrained artifact.
