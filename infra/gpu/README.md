# Explicit local GPU staging

Default API execution stays on CPU-dev fixtures. These commands run only local nonproduction inference, download no gated checkpoint and incur no provider charge. They do use a reserved GPU. Coordinate the reservation and keep serving, research, media and training isolated. Available A100 indices are 0, 1, 2 and 4; index 3 is a display adapter and is rejected. The staging script takes a per-GPU file lock, verifies an idle A100 and all model file digests, requires an immutable locally available image, binds ingress to loopback, generates a short-lived private runtime key, disables network model downloads and prefix reuse, runs at most five synthetic requests, sanitizes logs, and removes its container after the attempt.

Download the exact public Qwen snapshot (19.33 GB, 21 GB hard ceiling). Weights live outside Git:

```sh
python3 infra/gpu/download_snapshot.py \
  --repo Qwen/Qwen3.5-9B \
  --revision c202236235762e1c871ad0ccb60c8ee5ba337b9a \
  --destination /raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a
```

Run the pinned vLLM candidate:

```sh
python3 infra/gpu/stage_text.py \
  --engine vllm \
  --image vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833 \
  --model-path /raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a \
  --release-id qwen35-9b-c2022362-vllm-0191 \
  --gpu-index 0 --samples 5 \
  --output infra/gpu/evidence/vllm-qwen35-9b
```

The result records actual model/image/tokenizer/template digests, hardware/driver, measured TTFT and completion, peak VRAM, allocated inference GPU-seconds, success/failure denominators and explicit `slo_qualified:false`. Runtime/harness logs are sanitized. Kernel-integrated GPU time is not measured; allocated one-GPU inference wall time is named explicitly. Startup latency and its peak memory are separate from request time. These five prompts do not qualify production latency or 8k/2k limits.

SGLang uses the same script and corpus with `--engine sglang`, an independently installed exact `image@sha256`, its own GPU reservation/port and the same checkpoint for a paired 9B comparison. The actual paired smoke uses the independently pulled official `lmsysorg/sglang@sha256:b2947675b7736f6e51b18d0f1ef248fba904058b3c5340b2cf69db8b60f5a346` image (SGLang 0.5.9, torch 2.9.1+cu130, transformers 4.57.1). The script itself refuses to pull or guess an image. Qualify the 27B research target and 32K/64K envelopes separately.

`compose.vllm.yaml` and `compose.sglang.yaml` provide independent long-running staging definitions. Required environment values have no mutable defaults. Use the exact installed engine's CLI help before enabling a different build. The observed vLLM build uses `--no-enable-prefix-caching`; newer documentation may name that flag differently. Supply secrets through the explicit environment profile, never in Git. A production network should enforce mTLS/private service ingress and guarded egress; the loopback smoke is local development evidence only.

Reproduce the paired SGLang 9B smoke after reserving GPU1:

```sh
python3 infra/gpu/stage_text.py \
  --engine sglang \
  --image lmsysorg/sglang@sha256:b2947675b7736f6e51b18d0f1ef248fba904058b3c5340b2cf69db8b60f5a346 \
  --model-path /raid/arup/.cache/tulshe-models/Qwen3.5-9B/c202236235762e1c871ad0ccb60c8ee5ba337b9a \
  --release-id qwen35-9b-c2022362-sglang-059 \
  --gpu-index 1 --port 18001 --samples 5 \
  --output infra/gpu/evidence/sglang-qwen35-9b
```

The observed vLLM launch uses eager execution; the SGLang launch uses its default CUDA graphs. Their measured values are smoke observations, not a controlled capacity ranking. See the full comparison limitations in `docs/dev/model-compatibility.md`.
