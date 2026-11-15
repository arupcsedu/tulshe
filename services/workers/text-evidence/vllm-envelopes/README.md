# Existing-cell exact token envelope evidence

Two private synthetic requests completed on the existing Qwen3.5-9B BF16 vLLM cell on GPU0 without restarting it. The real private tokenizer includes chat-template overhead. Both streams produced authoritative integer usage and reached their frozen output cap with `finish_reason=length`.

| Exact templated input/output | Completed/admitted | TTFT | Completion | Output SHA256 |
| --- | --- | --- | --- | --- |
| 4096/512 | 1/1 | 1.280s | 16.441s | `da53ad78f73ee966921da5d76590b6f4fcae7c7c9dfdaca0d9f95a227d7a262d` |
| 8000/2000 | 1/1 | 0.705s | 60.664s | `866f6bb0399b12fedb82673d9a58a958848e8977423e5fc661aac9a496876951` |

The second row is the exact **decimal8000/2000** app profile and10000-token context. It is not binary8192/2048, which requires10240 context and separate acceptance. The resident model was warm; prefix caching was disabled. There were zero failures or retries.293 GPU0 telemetry samples observed55,735MiB peak used and25,418MiB minimum free. Memory includes the existing engine allocation. No claim about uncontended production traffic or exclusive GPU attribution is made.

`result.json` records model/checkpoint/tokenizer/template/runtime pins, actual harness/adapter/source hashes, input/token-ID/output hashes, streaming chunk timing, usage, hardware and telemetry summary. Output text is original public synthetic model output. The single-request wall times are a conservative GPU reservation upper bound, not kernel-active GPU seconds. One observation per envelope cannot establish P95,99% completion, goodput/SLO, human quality or fleet economics.

Reproduce on the already running private cell; this command does not start/restart it:

```sh
.venv/bin/python infra/gpu/qualify_envelopes.py --output-directory .data/vllm-envelope-repeat --samples 1
```

No weight downloads, vendor requests, wallet mutations or public capability changes were made by this harness.
