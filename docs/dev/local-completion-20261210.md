# Local implementation and acceptance — December 10, 2026

Verification uses physical A100s **0 and 4**. This follow-up preserves the scope
and failures of the [December 5 results](local-completion-20261205.md); it does
not promote untested model combinations or external acceptance.
The [December 11 continuation](local-completion-20261211.md) records subsequent
Maya source and native diagnostic work.

## Completed local work

The public BF16 64K profile passed raw native boundary testing and main-app
browser acceptance. The raw boundary response used **63,486 input and 2,048
output tokens**. The original main text job used **63,486 input and 17 output
tokens**. Same-key model preparation recovered one original operation after a
withheld browser acknowledgement; an oversized input was rejected before job
creation. A separate original native 720p video completed and passed playback,
seek, download, authenticated decryption and full CPU decoding. These two main
jobs charged 245 test credits, leaving 655 available and zero held. Ordinary
9B text was restored on GPU 0; the 64K profile remains explicitly preparable.
See [details](public64k-main.md#main-server-acceptance-on-december-10-2026) and
[sanitized evidence](../../artifacts/verification/local-completion-20261210/main64k.json).

The original combined browser harness incorrectly required optional
`total_tokens`; a read-only continuation checked the same original jobs without
another generation. Its failure remains preserved. A separate video-check
assertion incorrectly expected 48 kHz rather than the actual supported 44.1 kHz;
the original artifact passed the corrected check without GPU replay.

The retired NASA/NWS raw research campaign was **actually removed before its
expiry**, after freeze and dry-run checks. Cleanup removed 8,697 files and 3,422
directories including the campaign root. Sanitized evidence, receipts, runtime
configuration and financial records were preserved. The earlier administrator
context dependency is closed for this campaign; no timer remains necessary.
See [cleanup evidence](../../artifacts/verification/local-completion-20261210/research-retention.json).

Seven native CUPTI controls passed independent verification: eager launches,
overlapping streams, explicit and captured graphs, the final buffered kernel,
deliberate activity loss, and subscriber conflict. The five positive controls
contain 73 kernel records. The deliberate-loss control observed **83 dropped
records** and correctly refused a complete timing result. Three further native
AutoFree/runtime controls contain 40 matched kernel records with zero drops.
All used physical GPU 4 while preserving GPU 0's original service epoch. Video
was restored and the exited owned test containers were closed. See the
[control evidence](../../artifacts/verification/local-completion-20261210/cupti-controls.json),
[runtime evidence](../../artifacts/verification/local-completion-20261210/cupti-runtime-autofree.json)
and [performance report](../../infra/PERFORMANCE_REPORT.md).

The [portable control tools](../../tools/cupti_control/README.md) include exact
calibrated C sources, authenticated stopped-image SDK extraction, fresh-build
tools and independent parsers. Their combined 318 CPU tests and actual CPU
rebuilds passed. SDKs, generated binaries, credentials and private raw captures
are excluded from Git. A rebuild must earn its own native qualification.

A separate two-kernel Driver shutdown control also passed on A100 4. Its
ordinary `atexit` readback advanced from one to two, and CUPTI closed the capture
after observing Driver shutdown, with zero drops. Video was restored and GPU 0
was preserved. The [portable shutdown source](../../tools/cupti_shutdown/README.md)
passed 146 CPU tests and a fresh compile-only rebuild. See the
[scoped source and control evidence](../../artifacts/verification/local-completion-20261210/cupti-shutdown-source-rebuild.json).
This fixed control establishes no whole-model request or cost measurement.

The stock Torch lifecycle gate subsequently passed on A100 4. It captured
**32 kernel activities**, with a 92,831 ns interval union and zero drops. The
29 known Torch additions, late GPU increment and two additional ordinary
enqueues were all accounted for. Both observer-owned primary-context references
were released before Driver shutdown; the collector then closed through CUPTI
after observing status 4. GPU 0 was preserved and video was restored. The
[portable Torch successor](../../tools/cupti_request/README.md) passed 317 CPU
tests and a fresh compile-only rebuild. See
[the scoped evidence](../../artifacts/verification/local-completion-20261210/cupti-torch-shutdown.json).
The prior failed ELF-finalizer attempt remains preserved. This lifecycle result
has the fixed TinyTorch scope; the subsequent graph-copy result follows below.

The mixed kernel/copy graph gate subsequently passed on A100 0: **eight kernels
and eight memory copies**, with zero drops. The 986,906 ns kernel interval union
excludes the separate 20,064 ns copy union. Fifteen source-node Driver queries
crosschecked three captured creator bindings across four replay snapshots;
historical clone identities remained valid after host-handle destruction. Two
unassigned resource observations remained untyped and supplied no execution
budget. The earlier raw-type and extra-handle failures remain preserved. The
original text container was restored with its expected new process epoch;
video and foreign GPU services retained their epochs and configurations, and
the financial bookend was unchanged. See the
[scoped graph evidence](../../artifacts/verification/local-completion-20261210/cupti-source-graph.json).
The [portable source tools](../../tools/cupti_source_graph/README.md) preserve all
13 calibrated C/header files byte-for-byte; 363 CPU tests and a fresh compile-only
rebuild passed. The new build requires its own native qualification.
This closes the fixed source-graph gate; full Maya request verification remains
pending. A foreign workload currently occupies A100 4, so new tests use the
separately qualified physical GPU 0 profile.

Native-host database/preparation checks and the canonical 64K controller profile
also passed. Main has 901 jobs, 40 migration rows and 17 healthy services after
these completed campaigns, with no held credits or financial invariant errors.
The requirements generator now includes the later dated annotations; the
original 193-row snapshot remains 145 implemented, 47 partial and one superseded.

## Remaining acceptance

| Scope | Remaining work or required input |
| --- | --- |
| Broader native coverage | Untested combinations remain unavailable. Authentic required-safety qualification requires the approved scanner and immutable policy release. |
| Live research | Independent unseen semantic-support, contradiction, corroboration, coverage and report-quality evaluation; approved access/retention policies for additional sources. The retired campaign's cleanup is complete. |
| Advanced media | LTX licensed access is unavailable per the user. Exact unsupported native sizes/options remain unavailable. Human perceptual and lip-sync evaluation needs approved material and reviewers. |
| Training/private models | Broader rights/consent/retention-approved training and held-out data, supported exact profiles, criteria and execution budgets. Existing four-update versus resumed 2+2 fixture proofs retain their limited scope. |
| Performance/economics | Full stock-model request kernel coverage remains under implementation/verification. Small native CUDA controls do not establish it. Actual covered-period costs, allocation policy, node/idle/failure/PUE accounting and fleet acceptance require authentic records or separate infrastructure. |
| Quality/accessibility | Actual independent text/research/media, Bengali listening/lyric-order, lip-sync and human screen-reader observations. The user will arrange reviewers. |
| Integrations/deployment | User-provisioned authentic payment/provider/OIDC/moderation, managed KMS/secrets/encrypted database and recovery resources, plus approved finance policies. Local fixture tests do not qualify these services. |

See [the exact external inputs](external-acceptance-inputs.md). No human review,
vendor transaction, managed deployment, actual fiat cost or large-fleet result
is inferred from local fixtures. GitHub CI repair and hosted waits remain skipped.
