# Bounded real-engine text load harness

`text_load.py` adds reusable source alongside the unchanged five-prompt smoke and existing evidence. It uses the shared vLLM/SGLang adapters and existing immutable `RuntimeConfig`; it never starts/restarts an engine, downloads a model, resets a cache, retries a generation or mutates billing. Only committed public synthetic fixture IDs are accepted. Matrix input lengths are exact templated token targets; output lengths are maximums, and an authoritative early stop is recorded using actual output tokens.

Default execution is local plan inspection only. It reads the runtime/matrix JSON but does not read credentials, tokenize remotely or generate:

```sh
.venv/bin/python -m infra.gpu.text_load \
  --runtime-file .data/text-runtime.json \
  --arrival-mode burst --concurrency 4 --burst-size 2 --burst-interval-seconds 1
```

The checked-in `text_load_fixtures.json` declares six requests across128/1024/4096/8000 exact input targets and64/128/512/2000 output ceilings. The decimal8000/2000 cohort is distinct from binary8192/2048. A matrix may add approved fixture repetitions, explicit cancellation times and long-context targets within the selected profile's actual limits. Unsupported lengths fail locally. Exact token preparation makes at most12 bounded tokenizer calls per unique fixture/length and has a bounded preparation window. It does not approximate token IDs or infer successful usage from the requested cap. Prepared prompts/token IDs remain in memory; evidence records only hashes, sizes, counters and public fixture identities.

A separately coordinated live campaign requires all three of `--run`, an explicit private mounted `--token-file`, and a NEW `--output`. For example, after the operator has coordinated the cell reservation:

```sh
.venv/bin/python -m infra.gpu.text_load \
  --runtime-file .data/text-runtime.json --token-file .data/text-runtime.token \
  --matrix infra/gpu/text_load_fixtures.json \
  --arrival-mode rate --offered-rps 0.5 --concurrency 1 \
  --max-requests 8 --max-seconds 120 --request-timeout-seconds 60 \
  --max-output-tokens-total 4096 --max-cost-usd 0 \
  --run --output .data/text-load/new-campaign.json
```

Live mode reserves and fsyncs an exclusive0600 intent receipt before reading the token or making any network request. Existing/racing paths cannot dispatch. The receipt binds a run ID, matrix digest and deterministic request-ID format. A crash or failed run leaves a nonreusable `prepared`, `failed_before_network` or `incomplete_unknown` receipt; it is never deleted or implicitly retried. A complete measurement atomically replaces only its owned receipt, preserving per-request results, including failures. `state:complete` means the measurement returned, not that all generations or SLOs passed.

Arrival modes are simultaneous, fixed offered rate, or fixed-size bursts at declared intervals. Harness slots are clamped to the lower of requested concurrency and the immutable runtime concurrency; both requested and effective limits and the observed maximum are reported. The campaign wall budget includes preparation, admission/queue time, offered-load waits and inference; per-request timeouts include harness queue waits. Every planned row remains in the denominator, including preflight failures and requests that cannot start within the campaign. Open-loop arrivals do not silently transform rejected work into retries.

Reports distinguish planned, offered, started, transport-attempt and admitted-SSE counts. `success`, `partial`, `cancelled`, `failed`, `backpressure`, `timeout` and `not_started` are exclusive primary outcomes and sum to planned requests. A partial result additionally retains its cause (failure/cancel/timeout). Uncertain attempts without HTTP admission remain explicitly unknown. Successful usage is authoritative; absent usage is not synthesized. Point metrics include harness queue, service/arrival TTFT, observed decode/end latency and inter-chunk intervals. Chunks are not individual token timestamps. Goodput requires authoritative completion, the declared TTFT/end targets and the fixture's automatic predicate (exact12 or merely nonempty); this is not human model-quality evaluation.

Completion/admission/goodput proportions include explicit95% Wilson intervals and their denominators. Latency intervals use bounded exact binomial/order-statistic calculations for up to128 independent uncensored request observations. Small samples can have null/unbounded limits, including P95 upper bounds; censored outcomes never receive finite completion-latency upper confidence bounds. Inter-chunk observations are correlated and receive no request-level confidence interval. Nearest-rank point estimates and confidence assumptions are labeled. All SLO, human-quality, production, cache-reuse and cold-start qualification flags remain false, even with all-success small samples.

`runtime_pins` are declared immutable configuration/launch-manifest pins. Existing readiness checks verify the served model alias, not independent remote image/checkpoint attestation. The report hashes the complete runtime configuration and rejects mutation before dispatch. Fair comparisons still require independently verified identical checkpoint where compatible, hardware SKU, precision, matrix, offered load, tokenizer/template/parser settings, quality threshold and traffic isolation. A9B comparison cannot qualify a27B research route.

GPU fields are explicitly declared allocation-window proxies (`declared_gpu_count × observation wall seconds`), not kernel meters or exclusive request attribution. Per-request wall proxies overlap and must not be added. KV/VRAM headroom and kernel GPU seconds remain null without a meter. Shared traffic and server release after cancellation are unmeasured. Without a supplied hourly tariff, hardware cost is unknown; direct external-provider cost is zero because this harness has only private local engine/tokenizer calls. With a declared tariff, the entire maximum allocation window must fit the explicit dollar cap before any live work; modeled observed-window cost is separate from billing and cannot bound unknown post-cancel work. Default dollar cap is zero. There is no engine cold-start or cache reset: labels describe only first/repeated client fixtures without a reset, or unknown resident state.

Offline checks (no GPU calls):

```sh
.venv/bin/python -W error::ResourceWarning -m unittest infra.gpu.test_text_load -v
```

The tests use both actual shared engine adapters with `httpx.MockTransport` plus fake clocks. They cover exact target construction/failure, rate/burst timing, queue/profile concurrency, early-stop actual usage, failure/partial/cancel/timeout/backpressure denominators, unknown usage, nonadditive GPU proxies, parameter/cost limits, small/censored confidence intervals, no-I/O plan mode, refusal of existing/racing live output before secret reads, retained failed intents and owned atomic finalization. Source implementation and fixture tests are separate from actual engine load/capacity, statistical SLO, cache/cold, quality, fleet or price qualification. No new physical generation was dispatched when adding this packet.
