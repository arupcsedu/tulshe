# Local text cache and bounded load evidence

The new workspace-cache feature is an explicit operator-provisioned capability.
Its source and deletion boundary are described in
[the dedicated cache runbook](runbooks/dedicated-text-cache.md). Shared canonical
language/research profiles remain cache-disabled. A signed cache profile is
technical cache-isolation qualification, not response-quality or production-SLO
qualification.

Actual GPU1 probes use the same pinned public Qwen3.5-9B BF16 checkpoint on the
same A100, sequentially alongside the unchanged resident image model. Each probe
uses an 819-token public synthetic prompt and at most eight output tokens.
vLLM reported cached tokens 0 then 528; SGLang reported 0 then 768. Wrong workspace,
wrong release and native administrative calls were denied. Native reset returned
a verified boolean, the cell retired, the old container was destroyed, and a
fresh namespace again reported 0 then positive reuse. Exact source/control hashes,
seven runtime pins, limits and all checks are retained under
`artifacts/verification/text-cache/`. Historical proofs retain their original
control SHA and cannot authorize a subsequently changed shim. Failed startup and
meter-discovery attempts were retained; they do not count as successful probes.

The GPU0 vLLM9B and GPU2 SGLang27B canonical profiles also ran bounded exact-token
load campaigns. Each engine received three rate arrivals and a three-request
burst with one explicit cancellation: 128, 1024 and 4096 input-token targets, at
most 32 output tokens each, effective concurrency 1. Each engine recorded five
completed requests and one cancellation, with no retries, failures, partials,
backpressure or timeouts. Completed requests authoritatively used 9472 input and
160 output tokens per engine; the cancelled request has unknown final usage and
retains its configured 32-token ceiling. It is included in every applicable
denominator. vLLM's two campaigns took 6.04 seconds wall time; SGLang's took 10.70.

| Engine / arrival | Queue P95 seconds | Arrival TTFT P95 seconds | End P95 seconds |
| --- | ---: | ---: | ---: |
| vLLM / rate |0.923 |1.276 |2.130 |
| vLLM / burst |2.162 |1.303 |2.223 |
| SGLang / rate |1.546 |2.644 |3.723 |
| SGLang / burst |3.317 |2.237 |3.369 |

These are nearest-rank sample points with only two or three completed requests
per cohort. The reports include 95% Wilson proportion intervals and latency
order-statistic intervals; small samples and cancellation censoring do not yield
finite P95 confidence bounds. Their model checkpoints differ, so the table does
not establish a fair engine winner. No cold start, saturation, fleet concurrency,
long-context maximum, output quality or production SLO was established. Hardware
kernel time and peak memory were not measured. Declared allocation-window
GPU-seconds are clearly labeled proxies; provider spend was zero and local
hardware fiat cost remains unpriced. See
`artifacts/verification/text-load-bounded/summary.json` and the four complete
campaign reports for pins, request counts, usage, scheduling, latency intervals,
cancellation and goodput denominators.

The ordinary web UI also exercised the signed dedicated profile with exactly two
identical public observatory prompts. Each authoritatively used 1,049 input and
six output tokens; displayed cached tokens rose from zero to 528. Deleting an
uploaded source removed the model option, and private staff status showed the
cell retired and physically purged. Independent controller checks confirmed a
verified native reset, zero active leases, no remaining cache containers and
GPU1 restored to its original 16,113 MiB image-model allocation. Both jobs had
exactly one reservation and one settlement, all journals balanced, and the cache
invalidation outbox was complete. The maintenance lock was released. See
`artifacts/verification/text-cache/web-lifecycle.json`.
