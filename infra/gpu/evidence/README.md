# Actual GPU smoke evidence, 2026-11-14 America/New_York

UTC artifacts may show 2026-11-15 because this run occurred after 19:00 local time. The server bound only to loopback, used one reserved A100 per worker, and the script removed the container on exit. Hardware inventory alone is not an inference result.

`vllm-qwen35-9b/result.json` records a real Qwen3.5-9B BF16 stream over vLLM on A100 GPU0:

| Measurement | Observed |
|---|---:|
| Short synthetic requests / successful / failed | 5 / 5 / 0 |
| Output token cap / concurrency / prefix reuse | 32 / 1 / disabled |
| Server cold startup | 197.0721 seconds |
| Peak observed VRAM | 55,389 MiB |
| TTFT median / empirical P95 (maximum of 5) | 0.0925 / 4.9916 seconds |
| Allocated inference GPU-seconds per successful result | 1.5600 |

Request GPU-seconds are allocated one-GPU wall time including transport and exclude the separate cold startup. This is not utilization-integrated kernel time or full landed cost. The first request incurred a cold delay; the empirical P95 exceeds the 2.5-second target even though these requests are much smaller than the target workload. Five requests cannot establish tail behavior, failure yield, tool/JSON quality, language quality, tenant caching, cancellation release, 4k/512 SLOs, 8k/2k sellable capacity or fleet economics. Production and SLO qualification remain false. The default application still uses fixtures.

`vllm-qwen35-9b-initial/` preserves the prior failed harness attempt. The runtime actually started, but all five synthetic inputs were rejected by the local exact-tokenizer guard before model dispatch: Transformers 5.5 `apply_chat_template` returned `BatchEncoding` by default. The fix requests `return_dict=False`, producing actual token IDs. The initial harness also wrote a root-owned output file; the second run uses the host UID/GID and succeeds. Initial artifact metadata enrichment could not finish due that ownership bug, so no cold-start timing is invented for it. These five locally blocked samples are separate from the five accepted engine requests in the passing run.

Exact runtime/model/tokenizer/template digests, hardware UUID/driver, synthetic outputs, integer usage and sanitized logs are retained per run. The model's 19.33 GB weights remain outside Git at the explicit cache path in `infra/gpu/README.md`.

`sglang-qwen35-9b/result.json` records the actual paired 9B SGLang run on the other reserved A100 (host GPU1; container maps it to index0). All five short synthetic requests completed with validated integer usage. Peak VRAM was 58,114 MiB, cold startup 50.7937 s, TTFT median / empirical P95 0.1544 / 0.6971 s, and allocated inference GPU-seconds per success 0.4535. The same checkpoint/tokenizer/template, BF16, prompts, sampling, cap and concurrency were used. Engine library versions and execution graph settings differ: vLLM eager, SGLang default CUDA graphs. Generated lengths differ. These smoke results do not select an engine, establish quality or validate the separate 27B research candidate and 32K/64K profiles. One capped sample ends mid-sentence, illustrating why transport completion is distinct from language-quality acceptance.
