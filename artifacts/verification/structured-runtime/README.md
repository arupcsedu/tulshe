# Actual shallow JSON-schema compatibility

[`actual-20261120.json`](actual-20261120.json) records 16 single private protocol
submissions against the unchanged canonical vLLM Qwen3.5-9B/GPU0 and SGLang
Qwen3.8-27B/GPU2 cells. The campaign completed in 12.31 seconds, with 1,442 combined
output-token ceilings and no automatic request retries. Both owned model-admission
controls and exact canonical configurations were restored. GPU3 was excluded.

| Result | vLLM | SGLang |
| --- | ---: | ---: |
| Curated positive JSON schemas valid | 5/5 | 5/5 |
| Malformed format envelope rejected with HTTP400 | 1 | 1 |
| Explicit client cancellation | After200headers | Beforeheaders; acceptance unknown |
| One-token output stopped with unusable truncated JSON | 1 | 1 |

The valid cases cover a bounded primitive object, exact Unicode values, a short
array, boolean/null and a fixed insufficient-information status. Independent
Draft2020-12 validation and the existing strict bounded parser both accept the
ten positive outputs. Exact private chat-template tokenization includes the schema
placed explicitly in each prompt; returned input usage matches that preflight.
The 12 authoritative responses, including two truncations, meter 845 input and
143 output tokens. Both cancelled requests retain unknown final usage and their
128-token ceilings. The insufficient-information fixture is a format check, not
a safety-refusal or model-calibration evaluation.

[`summary.json`](summary.json) separates positive, rejected, cancelled and
truncated denominators. All raw response captures remain under ignored private
storage, with SHA256 references in the actual receipt. Twelve HTTP200 response
bodies were independently revalidated after execution without another model call.
[`protocol-discovery.json`](protocol-discovery.json) records the exact installed
OpenAPI shapes, package versions and source hashes consulted before dispatch.

[`captured-harness.py`](captured-harness.py) preserves the exact source bytes used
for the real campaign. It is a provenance snapshot, not the launcher. Afterward,
the current `infra/gpu/qualify_structured.py` received stricter global-deadline
guards for already-expired runs and slow tokenization. Its CPU regressions and
source digest are separate; the prior actual execution is not relabelled as a run
of that later source. The combined structured/observer/load packet passes 81 CPU
tests; see [`checks.json`](checks.json).

Five curated valid cases per engine do not establish 99.5% schema reliability,
arbitrary-schema support, task/locale quality, tools, reasoning or release SLOs.
Both canonical parser profiles remain empty. No public capability, model flags or
customer route was activated by this compatibility proof.

Plan-only execution reads no credentials and opens no service clients:

```sh
.venv/bin/python -m infra.gpu.qualify_structured
```

An explicitly scheduled operator run adds `--run --output NEW_RECEIPT.json`.
It requires the existing private runtime files/keys and maintenance allocation,
checks immutable image/device/process identity, pauses and drains the model pool,
and restores only its exact owned control. Existing receipts are refused before
credentials or transports are accessed. A new run makes fresh model requests;
reuse the accepted response evidence for analysis instead of replaying it.

Protocol context comes from the primary
[vLLM structured-output documentation](https://docs.vllm.ai/en/stable/features/structured_outputs/)
and [SGLang maintained structured-output guide](https://github.com/sgl-project/sglang/blob/main/docs/docs/advanced_features/structured_outputs.mdx).
The installed source hashes and actual response records determine compatibility
for these exact builds; current documentation alone cannot qualify another build.
