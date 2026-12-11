# Main-web performance and measurement report

`performance_report.py` is an offline report builder for root-collected browser, canonical job, execution-lease and hardware receipts. It performs no HTTP, SQL, GPU/model calls, process launch or billing mutation. The root runner remains responsible for authorized workload execution, source/runtime pinning, hardware identity, private evidence custody and final system restoration.

```sh
.venv/bin/python -m infra.performance_report --input PRIVATE_INPUT.json --output PRIVATE_REPORT.json
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q infra/test_performance_report.py -p no:cacheprovider
```

Input and optional raw kernel traces must be owner-private regular files, not symlinks. CLI input is bounded to32MiB. Output files default to0600. Review the scalar report before publishing it. Invalid evidence produces a static error code, without echoing source values or filesystem paths.

## Scope and existing components

The existing direct-engine text harness measures private engine HTTP streams, not normal browser quote/admission/dispatch/publication. This reporter accepts the actual main-web case receipts instead. It complements `infra/gpu/text_load.py`, `infra/gpu/attribution.py` and the immutable Staff execution reports; it changes none of their producers.

The output distinguishes:

- Client-observed arrival/submission/first-output/completion latency, exact planned/offered/admitted/outcome counts, observed outstanding requests and mechanical goodput.
- Recorded logical execution leases, unioned per physical GPU0/4. A lease includes dispatcher/control-plane time and does not establish CUDA execution or release.
- GPU device power samples and optional NVML cumulative energy. These measure device electricity in an observation window, including idle or other work in that window; they are not per-request, full-node or PUE measurements.
- Optional verified raw Kineto process spans. They remain process-local measurements. Job labels do not attribute individual kernels of a batched engine to individual requests.
- Declared-rate and electricity-rate models, separately sourced invoice metadata and missing economic evidence. Actual fiat and landed cost remain unknown in this component.

Point P50/P95 uses nearest-rank observations. The P95 interval uses an exact binomial/order-statistic method under an IID uncensored-request assumption; small, censored or over-bound samples retain an unknown bound. Wilson intervals retain each actual reliability denominator. These statistics do not establish representativeness, useful response/media quality, production SLOs or economic qualification.

## Frozen input v1

All top-level keys are required; optional evidence uses empty arrays or `null`:

```json
{
  "schema_version": "1.0.0",
  "campaign_id": "main-web-approved-synthetic-cohort",
  "source_head": "<40 lowercase hex characters>",
  "clock_id": "<canonical UUID identifying the timing domain>",
  "started_monotonic": 100.0,
  "finished_monotonic": 200.0,
  "cases": [],
  "execution_leases": [],
  "hardware": [],
  "kernel_traces": [],
  "economic_evidence": null
}
```

There must be1–512 cases and a positive campaign window of at most24hours. Unknown fields are rejected, including accidental browser cookies, prompts, outputs, URLs or workspace data. Model identifiers also reject URI schemes and double-slash URL forms. Use public synthetic case/cohort labels. Preserve the private raw source receipt and its hash separately.

### Browser cases

Each case requires these exact fields; only `first_output_kind` is optional:

| Fields | Contract |
| --- | --- |
| `case_id`, `cohort` | Unique case identifier and approved cohort label; bounded identifier strings |
| `mode` | `text`, `image`, `song`, `speech`, `effects`, `video`, `research`, `export` |
| `offered_at`, `submitted_at`, `first_output_at`, `finished_at` | Same-domain monotonic seconds or `null`; known values must be ordered inside the campaign window |
| `first_output_kind` | Optional `text_delta`, `visible_text`, `asset_ready`, `unknown`, `none`; absent means unknown |
| `admission` | `accepted`, `rejected`, `unknown`, `not_offered` |
| `outcome` | `completed`, `partial`, `failed`, `cancelled`, `timeout`, `unknown`, `rejected`, `not_started` |
| `quote_posts`, `job_posts` | Actual observed POST counts, each0–16; no implicit retry is performed |
| `job_id` | Acknowledged canonical job ID or `null`; accepted jobs must be unique |
| `pins_sha256` | Producer-compatible accepted quote pin digest; always required for an accepted job, otherwise may be `null` |
| `model_id`, `release_id`, `runtime_image_digest`, `checkpoint_digest` | Accepted public model/release pins or `null`; accepted jobs require all four except the strict CPU evidence case below |
| `canonical` | `null`, or exactly `{state,charge_state,max_credits,charged_credits,released_credits}` from the saved job snapshot |
| `usage` | `null`, or exactly `{authoritative,input_tokens,output_tokens,total_tokens}`; totals must agree |
| `mechanical_valid` | Boolean from the browser's declared mechanical predicate or `null`; never a human/semantic quality claim |
| `targets` | Exactly `{ttft_seconds,end_to_end_seconds}`, each positive seconds or `null` |

Use `offered_at` for the planned user submission becoming eligible, and `submitted_at` for its actual observed job POST. `first_output_at` is a client-visible event, not a model-internal timestamp. Text TTFT statistics include only explicitly identified text deltas/visible text. An untyped first output remains in generic first-output measurements. Asset readiness must not be reported as a text token. An observed deadline is not evidence that the remote job stopped: retain its canonical active state, reserved credits and timeout/unknown outcome.

`not_offered` cases have null timings, zero POSTs and `not_started` outcome; they remain in the planned denominator. An unknown admission is not silently rejected or retried. Completed/partial outcomes require canonical evidence; terminal canonical credit totals must reconcile. Missing first output or completion timing remains censored. Mechanical goodput additionally requires the declared end target, applicable text target and a positive mechanical predicate.

`quote_pins_sha256(quote)` projects precisely the existing producer's accepted pin fields, excluding prompt/input data. It mirrors `services/api/execution_accounting.py` and is guarded by a source-contract test. Public report records contain job hashes, not raw job IDs. Customer credit units remain separate from GPU time and fiat.

Pure CPU tasks such as extractive research can have no model or image checkpoint. An accepted case always needs its acknowledged job ID and valid quote-pin SHA. Missing model/release/runtime/checkpoint pins are permitted only after all supplied execution leases validate and that job has a nonempty complete claim sequence from1, every claim is closed, every placement is CPU with no physical GPU, every quote-pin SHA matches and no clock anomaly exists. A GPU/unknown/mixed placement, open claim, missing history or claim gap rejects incomplete model pins. Cases cannot assert their own CPU exception, and native GPU jobs still require all four pins. Available pin values are retained and unavailable values remain null.

The report identifies these cases with `records[].model_pins_status=cpu_without_complete_model_pins`, per-cohort `cpu_jobs_with_incomplete_model_pins` and top-level `model_pin_coverage.cpu_with_incomplete_model_pins`. Closed CPU leases add zero logical GPU allocation; they do not manufacture an engine, model execution or GPU time. A partial CPU report remains partial with its actual canonical credit settlement. Those credits are never converted into fiat, and quality/economic/production qualification remains false. Lease source custody is still root's responsibility; this offline joiner does not authenticate a live source independently.

### Clock domains

Browser cases must share one clock origin. For a root runner joining Python `time.monotonic()` hardware samples, verify the Node/Python monotonic origin first; Linux `process.hrtime.bigint()/1e9` can be used when that match is established. `performance.now()` is process-relative; the host boot UUID alone does not make its origin identical to a host sampler. Do not infer an offset from unrelated timestamps. Hardware with another clock ID remains an unmatched observation, never a campaign-aligned measurement. The report does not compare UTC lease timestamps against client monotonic timestamps.

### Execution leases

Collect all pages of one immutable Staff report or use its authenticated full export. A partial page is not a complete snapshot. The helper

```python
execution_rows(full_export, job_ids=accepted_cohort_job_ids)
```

requires `row_count == len(items)` before projecting/filtering and omits workspace/rate/token fields. Each normalized row is exactly:

```text
id, job_id, claim_ordinal, physical_device, placement_status,
pins_sha256, interval_start, interval_end, closed, clock_anomaly, close_reason
```

`interval_start`/`interval_end` are timezone-aware ISO timestamps from the immutable server snapshot. `closed` is `closed_at is not None`. Placement is `known` with device0/4, `cpu` with no device, or `unknown` with no device. Duplicate receipt/claim IDs, foreign jobs and accepted-pin mismatches fail. Claim ordinals must cover every recorded attempt from1 for complete history. Missing history, gaps, open leases, unknown placement and clock anomalies are reported and withhold the allocation-price estimate. Valid logical intervals remain separately visible. GPU intervals are unioned per physical device; summed request lease seconds are explicitly nonadditive when they overlap. Closure does not confirm CUDA drain.

### Hardware and optional NVML cumulative energy

Each hardware row is exactly:

```json
{
  "physical_device": 0,
  "gpu_uuid": "GPU-<canonical UUID>",
  "clock_id": "<host timing-domain UUID>",
  "started_monotonic": 100.0,
  "finished_monotonic": 200.0,
  "source_sha256": "<hash of private root observation>",
  "max_sample_gap_seconds": 2,
  "power_samples": [
    {"at_monotonic": 100.0, "power_watts": 150.0},
    {"at_monotonic": 200.0, "power_watts": 160.0}
  ],
  "cumulative_energy": {
    "source": "nvmlDeviceGetTotalEnergyConsumption",
    "gpu_uuid": "GPU-<same canonical UUID>",
    "clock_id": "<same timing-domain UUID>",
    "started_monotonic": 100.0,
    "finished_monotonic": 200.0,
    "start_millijoules": 100000,
    "end_millijoules": 200000
  }
}
```

The numbers above illustrate field types only; with this100-second sample gap and2-second policy the power estimate is intentionally incomplete. Record actual frequent samples. Convert NVML `power_mw` to watts by dividing by1000. `total_energy_mj` values remain integer millijoules; their monotonic difference divided by1000 is joules. `cumulative_energy` may be `null` if unsupported. At most one hardware row per physical device0/4 is accepted. GPU UUIDs are hashed in public output.

Power timestamps must increase strictly within the observation window. Trapezoidal integration clips valid neighboring pairs to the campaign window, rejects nonfinite/negative readings and skips missing readings or gaps above the declared bound. Partial covered joules and coverage seconds remain visible, but a full-window value is withheld when coverage is incomplete. This remains a sampled estimate even with complete declared coverage.

NVML cumulative counters bind the same GPU UUID and clock as their hardware row. A decreasing counter is a reset/wrap with unknown energy, not a negative or zero measurement. The counter's own-window energy is separate from campaign energy. Exact campaign counter energy requires start/end timestamps to match the campaign envelope within one microsecond and the same clock domain. Choose a genuine root observation envelope around the entire browser campaign if that is the intended quantity; never fabricate matching timestamps. Neither counter nor sampled power establishes individual request energy or full-node/PUE cost.

`hardware_rows(observation, physical_device_map, source_sha256=..., max_sample_gap_seconds=...)` projects existing `infra.gpu.attribution.Observation` receipts into power-only hardware rows, preserving the original host clock and discarding process/tree/VRAM logs. It does not invent cumulative counters.

### Optional raw kernel traces

A `kernel_traces` item is exactly `{receipt,trace_file,physical_devices,job_ids}`. `receipt` is the successful measurement shape produced by the existing `infra.gpu.attribution.KernelProfile`, including its declared exclusive-process flag, raw trace hash, actual CUDA UUID list, host clock, window, process PID and numeric measurements. `physical_devices` maps its GPU UUID to physical0 or4; current ingestion supports a single logical CUDA0 per trace. `job_ids` must belong to the admitted cohort.

The raw trace is required, owner-private and bounded to64MiB. The reporter recomputes its hash and kernel union using the original attempt annotation and physical mapping, and compares measurements against the receipt. Numeric-only kernel assertions, changed hashes, changed measurements, duplicate traces and undeclared exclusivity fail. Memory-copy events are excluded by the existing parser.

This is integrity validation, not cryptographic origin authentication: the existing producer checks actual CUDA UUIDs and synchronization in-process, but its JSON is not signed. Root must independently verify producer custody/exclusivity and saved source. A parent-process profiler cannot capture a separate vLLM/SGLang engine's kernels. A process span in a continuously batching engine cannot be split by simply listing job IDs. Public reports retain process-local kernel measurements and explicitly null request/campaign-native kernel attribution; overlapping process traces are not added into a fabricated campaign total.

### Rates, bills and economics

`economic_evidence` is `null` or exactly:

```text
{
  declared_rate: null | {kind, currency, hourly_usd, source_sha256},
  electricity_rate: null | {kind, currency, usd_per_kwh, source_sha256},
  hardware_invoice: null | {kind, currency, total_usd, period_start, period_end,
                            source_sha256, review_receipt_sha256},
  allocation_evidence_sha256: null | SHA256
}
```

Rates are nonnegative bounded decimal strings in USD. `declared_rate.kind` is `planning_tariff` or `declared_allocation_rate`; its result is a declared logical-allocation estimate only. `electricity_rate.kind` is `utility_rate`; GPU sampled electricity multiplied by this rate remains a GPU-only electricity model, with complete device/window coverage required. It is not a billed electricity or landed-cost measurement.

`hardware_invoice.kind` must be `hardware_invoice`, with a distinct source hash, review-receipt hash and valid UTC invoice period. A planning-rate object cannot be relabeled by copying its fields or source hash into invoice evidence. The reporter exposes the recorded invoice total and provenance only; it does not allocate a shared invoice to jobs or prove payment/authenticity. An allocation-evidence hash is evidence bookkeeping, not an allocation calculation. Actual economics still needs independently verified bills/rates, hardware/utilization allocation, node and infrastructure/PUE evidence and the complete failed/cancelled/idle-work denominator. `actual_fiat_usd`, `landed_cost_usd_per_success` and economic qualification remain null/false. Existing planning tariffs never become actual costs.

## Saved evidence and interpretation

Keep the private raw receipts, callback logs, immutable Staff export, raw power/counter samples, optional raw trace and cost source documents under root's reviewed custody. Public output contains hashes and selected numeric fields, not prompts, outputs, cookies, auth material, signed URLs, raw process IDs, hardware UUIDs or host paths. Its input digest binds the supplied saved cohort, not an independent observation of the live app. Use a separate cohort for each profile and phase, such as a cold and warm run; assess their individual latency and target denominators in `cohorts`. Mixed top-level timing is descriptive and establishes no profile SLO. Different model/release cohorts must not be presented as a paired engine comparison. Root separately records sample representativeness, source/runtime/hardware provenance, moderation/quality/accessibility outcomes and final service/ledger/drain restoration.

## Explicit offline v1.1 recorded request observations

Version1.0 input/output behavior is preserved exactly. To attach an already
independently verified exclusive Maya child observation to **its original
cohort**, use schema_version1.1.0, retain every v1.0 field, and add
`recorded_request_observations` (empty by default). No API, Staff snapshot,
SDK, database, worker, billing or native-model interface imports these paths.
The public Staff report remains `coverage=recorded_leases_only` and its
`native_kernel_seconds` remains null.

The offline CLI alone accepts an explicit private packet root:

```sh
.venv/bin/python -m infra.performance_report \
  --input PRIVATE_V11_INPUT.json --observation-root PRIVATE_PACKET_ROOT \
  --output NEW_PRIVATE_REPORT.json
```

A nonempty observation list requires that root. The root and direct packet
children must be canonical owner0700 directories, never symlinks. Each item has
exactly these fields:

```text
case_id, packet_directory, manifest_sha256,
verification_sha256, verification_source_sha256
```

`packet_directory` is one bounded directory name, not a path or URL. Its only
entries are `manifest.json` plus these fixed files. Each is an original copied
owner0600, single-link, bounded regular file; identities and bytes are rechecked.
The projected derivative is at most64MiB; other files are at most1MiB.

| Manifest key | Fixed filename | Original evidence |
| --- | --- | --- |
| verification | verification.json | Passed independently executed `maya-retained-native-verification-v1` report, profile/CAPTURED branch |
| verification_source | verification.py | Exact reviewed verifier source bytes named by that report's verifier SHA; this tool never executes/imports them |
| quote | quote.json | Original immutable accepted quote |
| wire_body | wire-body.json | Original native wire body whose ASCII hash was checked by the independent verifier |
| parent_result | parent-result.json | Original closed retained parent result |
| claim | claim.json | Original claim, including original root-identity provenance |
| policy | policy.json | Original short-lived engineering policy used for that completed request; copying it grants no new authority |
| intent | intent.json | Original published capture intent |
| measurement | measurement.json | Original published recorded-observation measurement |
| projected | projected.json | Original bounded privacy-minimal projected intervals; never a raw trace |

The manifest is exactly
`{schema_version:recorded-request-observation-packet-v1,files:{KEY:SHA256,...}}`.
Both the manifest and expected verification/source hashes must be supplied by
root from the completed independently reviewed proof. The checker does not
invent or run a verifier, discover a model, authorize a new request, revive an
expired engineering policy, reconstruct raw child-result bytes or claim that an
unsigned JSON report has cryptographic origin authentication. It reads no WAV,
credential, service token, application keyring, database or GPU.

These hashes and copied source bytes provide **integrity and source bookkeeping**
under the root operator's independent evidence custody. They are not financial,
human-review, external-vendor, model-release or production authority; an attacker
who controls the same operator's complete evidence namespace is outside this
receipt-integrity boundary. Synthetic CPU fixtures test contracts only and must
never be supplied as actual native evidence.

The helper rechecks the original case/job/quote hashes, accepted model/release/
checkpoint/runtime pins, native ASCII wire hash, original UTF8 child-envelope
scope, parent/claim/policy/intent/measurement hashes, exactly one closed physical4
lease and the campaign source/host-clock identity. It requires the original
independent CAPTURED/artifact/child/phase proof. Numeric assertions, another
profile, failed/missing/unverified results, process-only traces, duplicate
case/claim/run/derivative, another source or clock, and other jobs fail closed.
In particular an isolated P4 observation can join only that original P4 cohort;
it cannot be attached to a main Alice job or another request with the same model.
Copied root inode numbers remain original provenance, not identity claims about
the newly copied packet directory.

An independent Decimal parser recomputes every projected interval and per-phase
union without calling the producer's summarizer. Warmup/generation kernels,
closed phase markers, logical CUDA0, no crossing/outside events and all original
recorded-only limits are required. This establishes what the supplied capture
recorded, not lossless capture or CUDA graph replay coverage.

A v1.1 record gains `recorded_kernel_observation` (null if absent). The nonnull
value contains `recorded_kernel_union_seconds`, duration sum, event counts,
per-phase observations, measured span, physical4/logical0, source evidence hashes
and explicit `coverage=recorded_observations_only`. It omits filenames, host
paths, raw job/PID/UUID values, prompts, outputs and audio. The top-level count
records the number of admitted observations; no cross-request kernel total is
computed. The following remain null or false:

- `records[].request_kernel_seconds` and top-level `native_kernel_seconds`;
- full request GPU time, lossless/graph coverage and batched attribution;
- actual fiat, landed cost, financial/human/external authority and production
  qualification.

Recorded kernel observations never feed rate multiplication, reservation,
settlement, customer credits or billing. Existing logical-allocation/electricity
models retain their separate definitions. Root packages actual original evidence
and runs this offline check after the native proof; no replacement inference is
needed or authorized. Public/API presentation would require separately scoped
real-job persisted authority and is outside this offline extension.

## Native CUPTI control calibration — December 10, 2026

The [independent seven-control proof](../artifacts/verification/local-completion-20261210/cupti-controls.json)
passed on physical A100 **4**, using the Maya image's exact CUDA/CUPTI **12.8.90**
libraries and `CUpti_ActivityKernel9`. Physical A100 **0** retained its original
warm text process. This qualifies the bounded controls' own captures; it does
not qualify a Maya request, another engine, shared-batch attribution or costs.

| Control | Device completion count | Recorded kernel events | Result |
| --- | ---: | ---: | --- |
| Eager driver launches | 16 | 16 | Complete, zero drops |
| Four concurrent streams | 32 | 32 | Complete, zero drops; overlapping intervals unioned |
| Explicit graph: three nodes, four replays | 12 | 12 | Complete, zero drops; original capture reconciled read-only |
| Captured graph: three nodes, four replays | 12 | 12 | Complete, zero drops |
| Last buffered kernel | 1 | 1 | Complete; explicit flush delivered the final record |
| Deliberately denied buffers | 32 | 0 | 83 dropped activity records observed; complete capture refused, time null |
| Conflicting second subscriber | 0 | 0 | Status 39 observed; complete capture refused, time null |

Five positive controls contain 73 kernel events; the two expected negative
controls pass by refusing an unjustified timing result. The loss counter was
83 on its first read and zero on later reads: the verifier preserves the total
of 83. Completion callbacks, final drop reads, native synchronization, flush,
source/build/SDK pins and root exit/drain receipts are independently joined.
The multistream duration sum is 3,307,069 ns and its interval union is 868,735 ns;
adding overlapping durations would overstate busy time.

These are separate native cases. The original first create was rejected before
CUDA because its selected runtime was unavailable; its exact resource was
observed absent and the original video service restored. A subsequent case
completed three controls, then its checker rejected legitimate ordered CREATED
and CLONED notifications for the same graph node. A separate narrow parser
reconciled that original graph capture without rerunning it. Four remaining
controls ran in a fresh bounded case. Original failure outcomes, raw captures
and sources remain unchanged; no single uninterrupted campaign is claimed.

The video cell was restored after each case, GPU 0's epoch remained unchanged,
and all seven exited owned control containers were subsequently removed while
retaining their private evidence. Root custody is unsigned technical evidence,
not remote hardware attestation. Whole-request startup/teardown, runtime/Torch
launch paths, actual economics and human quality remain separate gates.
The existing 245,194-event Kineto observation retains its recorded-only status.

The [portable control tools](../tools/cupti_control/README.md) include the exact
calibrated C sources, a build tool, strict independent parsers and authenticated
read-only SDK extraction from the pinned runtime image. Their source/permission
fork passed 218 CPU tests, an actual stopped-image SDK extraction and a CPU
rebuild. These rebuild checks ran no CUDA output and confer no historical GPU
authority on a newly built binary. SDK libraries, binaries, private lifecycle
records and raw traces are excluded from Git.

Three additional [native runtime and AutoFree controls](../artifacts/verification/local-completion-20261210/cupti-runtime-autofree.json)
also passed on physical 4: driver captured AutoFree12, runtime eager16 and runtime
captured AutoFree12. All 40 kernel records matched device counters, with zero
drops/outstanding buffers; AutoFree used the exact CUDA12.8 named flag value1.
The actual runtime paths used 16 eager and seven graph logical enqueues with
nested driver callbacks sharing the same correlation IDs. Runtime-only and
different-correlation variants remain CPU-tested rather than native-qualified.
The original seven controls were not replayed. GPU 0 stayed unchanged, video720
was restored and the three exited test containers were closed. These results
still do not qualify the stock Torch path, Python/native-finalizer tail, a Maya
request or actual cost.

The [portable profile extension](../tools/cupti_control/PROFILES.md) ships these
exact C variants with public-source/private-evidence readers and fresh-build
qualification boundaries. Its combined 318 CPU tests and
[two CPU rebuilds from authenticated SDK files](../artifacts/verification/local-completion-20261210/cupti-runtime-tools-rebuild.json)
passed. Neither rebuilt binary was executed or assigned historical GPU authority.

## Portable indexed observer source — December 10, 2026

The [diagnostic observer source and rebuild instructions](../tools/cupti_request/README.md)
now include authenticated GET-only extraction of installed compiler inputs,
compile-only builds and 156 passing CPU tests. The [sanitized rebuild summary](../artifacts/verification/local-completion-20261210/cupti-request-source-rebuild.json)
records the output hashes without distributing SDK files, libraries, binaries,
private receipts or user content. Fresh stopped-container IDs are supported for
the exact installed image; this does not claim an upstream reproducible image.

The original V3 full-process probe completed its Torch readbacks, then failed
when an ELF-finalizer Driver call returned `CUDA_ERROR_DEINITIALIZED` (4).
This source publication does not qualify full-request GPU time, a model request
or actual operating cost. The separate shutdown-control work remains distinct.
The running application and native deployment were not changed.

## Driver shutdown control source

The [portable shutdown control](../tools/cupti_shutdown/README.md) tests two
known Driver kernels, including an ordinary `atexit` witness. The original
native control on A100 4 passed both readbacks and zero-loss collection; its
214,432 ns kernel union was closed with CUPTI after observing Driver status 4.
GPU 0 was preserved and video was restored. This is a fixed control rather than
a stock-model request measurement.

The published source passed 146 CPU tests and a fresh compile-only rebuild.
The [publication evidence](../artifacts/verification/local-completion-20261210/cupti-shutdown-source-rebuild.json)
records the original native scope separately from that new build. Twelve
calibrated C/H files are unchanged; one public copy removes 27 blank-line spaces,
with exact hashes recorded. No rebuilt output was executed or native-qualified.
Actual costs and full model-request timing remain unqualified.

## Stock Torch shutdown lifecycle successor

The [Torch successor](../tools/cupti_request/README.md) passed its original
native gate on A100 4 with 32 dynamically joined kernel activities, zero drops
and a 92,831 ns kernel union. It includes the known 29 Torch additions, one late
GPU increment and two additional ordinary enqueues. Each observer-owned
reference was released while the Driver was live. The collector remained
active through cleanup and closed with CUPTI after observing Driver status 4.
GPU 0 was preserved and video was restored.

The [sanitized evidence](../artifacts/verification/local-completion-20261210/cupti-torch-shutdown.json)
separates this completed fixed gate from the new public source build, whose
317 CPU tests and compile-only rebuild passed. Its generated outputs were not
executed or native-qualified. This result establishes no whole Maya request,
shared-batch attribution, human quality, actual cost or fleet qualification.
The prior V3 failure and its original source commit remain preserved.

## Mixed source graph kernel and copy control

The [source graph control](../artifacts/verification/local-completion-20261210/cupti-source-graph.json)
passed on physical A100 0 with eight kernels and eight memory copies, zero drops,
and readbacks 4/5. Its kernel interval union was 986,906 ns; the separately
reported copy union was 20,064 ns. Fifteen main-thread Driver source queries
crosschecked three captured creator bindings across four replay snapshots.
Historical clone IDs remained usable after host-handle destruction. Two
unassigned resource observations stayed untyped and supplied no execution
budget. The earlier raw-type and extra-handle failures remain preserved.

The original text container was restored with its expected new process epoch.
Video and foreign GPU services retained their full configurations and epochs;
the financial bookend was unchanged. This separate physical GPU 0 profile permitted
verification while a foreign workload occupied GPU 4. It establishes the fixed
source-graph kernel/copy scope; full Maya request timing, representative
concurrency, actual costs and fleet acceptance remain separate work.

The [portable source and rebuild tools](../tools/cupti_source_graph/README.md)
preserve all 13 calibrated C/header algorithm files byte-for-byte. Their 363 CPU
tests and a fresh compile-only rebuild passed; the rebuilt output was never
executed and inherits no native qualification.

## Maya diagnostic attempt — December 11, 2026

The [preserved native model attempt](../artifacts/verification/local-completion-20261211/maya-permission-failure.json)
failed with `PermissionError` and produced no WAV. Its clean partial trace has
993 kernels: 992 associated with the failed pipeline and one diagnostic witness.
The 15,714,455 ns total kernel union is not a completed-request measurement.
Zero drops, clean reference closure and process exit zero do not qualify a
failed stock-model result. No positive model root-run or pass was created.

The original text service was restored, with video/then-current foreign services
and finances unchanged. The [portable source package](../tools/cupti_maya/README.md)
passed 430 CPU tests and a fresh compile-only rebuild. Its generated outputs
were not executed or assigned historical native qualification. Subsequent
configuration experiments retain separate outcomes and denominators.
The later explicit-driver-path configuration also failed without audio; its
separate 993-kernel trace had a 16,205,160 ns union and zero drops. Both actual
model starts remain failed, with two restored financial/resource bookends.

The subsequent [diagnostic attempt](../artifacts/verification/local-completion-20261211/maya-diagnostic-failure.json)
also failed without audio. Its 993-kernel partial trace had a 16,231,202 ns union
and zero drops. Bounded errno/hashed-frame metadata joined to authenticated
installed source identifies PTXAS version discovery calling `_fork_exec` under
the process restriction. This establishes this attempt's fault location, with
no retrospective claim about the first two failures or a compiler-cache miss.
The original text service was restored, video and foreign services retained their
epochs/configurations, and financial bookends matched. The additive diagnostic
source passed 54 CPU tests and a compile-only rebuild; it establishes no completed
model result, completed-request timing or actual operating cost.

## Maya scoped host-kernel acceptance — December 11, 2026

The [extended-launch/memset continuation](../docs/dev/maya-extended-native-20261211.md)
passed one fixed GPU0 stock request with 3.440-second fully decoded audio and a
45.331494-second container lifespan. Independent source/creator/clone joins derive
159,851 recorded kernel executions: 159,850 model-associated plus one ordinary
diagnostic. The model-associated interval union is **2.759826995 seconds**;
the separate diagnostic is 2,080 ns. All 22 buffers returned with zero reported
drops. Four real native controls supply the required launch and source-type roots.

Initialization and cleanup are included. Copies and memsets supply no kernel
budget or timing. Total physical GPU work, complete child-process scope, actual
operating cost and representative SLOs remain unqualified. This isolated benchmark
created no main job or charge. Text0 was restored, GPU4 preserved and all fourteen
accounting/idle invariants remain zero. See the
[sanitized evidence](../artifacts/verification/maya-extended-20261211/summary.json).
