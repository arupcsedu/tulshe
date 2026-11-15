# One bounded explicit eager FP8-Marlin candidate

This is a separately versioned candidate following the retained graph-capture startup failure. It uses the same exact public FP8 checkpoint and SGLang image, with forced A100 Marlin W8A16 and both `--disable-cuda-graph` and `--disable-piecewise-cuda-graph`. It has its own release, config directory and private ports. It never activates a public route or substitutes for a user job.

The single attempt failed its300s readiness deadline. Actual logs confirm that the flags took effect: graph-capture time was0s. Weights loaded in15.25s, scheduler initialization took20.34s,64K BF16 KV allocated4GiB, and45.42GB remained free after the memory pool. The HTTP server started but `/health` continued503 until the deadline. No explicit OOM or checkpoint-unsupported error appeared. Zero qualification stream requests were dispatched, so there are no invented output/usage/quality passes. The unresolved blocker is readiness/warmup of this exact pinned FP8-Marlin service. No further tuning or candidate retries were made.

The guarded candidate source reserves the installed engine's two context tokens before dispatch: input63,486 plus output maximum2,048 uses65,534 usable tokens within65,536 engine context. Boundary/type tests verify rejection before transport when that overhead would overflow. Because this eager engine did not become ready, this guarded FP8 envelope has no real inference result; its test is a source/contract guard, not a compatibility pass.

Canonical32K BF16 was restored in63.27s. `restoration.json` verifies health, actual model IDs, exact checkpoint/tokenizer/template/image/release pins,32K engine flags, and byte-identical canonical configuration. GPU0 text remained healthy and unchanged. The token file was preserved. Candidate containers were removed, and no64K/FP8 application capability was enabled.

`result.json`, exact `tested-harness.py` bytes matching recorded source hashes, immutable original32K config and sanitized startup observations preserve the outcome. Full sanitized local logs are retained under ignored `.log` paths. The preceding BF16 campaign is distinct: its long and short requests completed, with measured65,534 usable tokens under the64K engine. Neither campaign establishes production latency, human/research quality, concurrent-load yield or fleet economics.

The source-operable launcher remains reproducible, but a repeat requires its documented coordinated maintenance window; it is not automatically run by CI or application startup:

```sh
.venv/bin/python infra/gpu/qualify_research_profiles.py --coordinated-maintenance --eager-fp8 --output-directory .data/research-eager-repeat
```
