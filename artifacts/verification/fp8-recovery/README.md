# Bounded FP8 recovery diagnostics

These November20 diagnostics use the exact staged public
`Qwen/Qwen3.8-27B-FP8@c3a462cc3d38cf351f3b26cbd763469eeb74ef81`
snapshot:80 files,30,890,040,135bytes, composite
`108224f1aa17a00f78d9bca688c849718ae78836c45b333e5a67db7ede362ae9`.
All file bytes are independently hashed on CPU before each GPU window.

The candidate uses the same immutable hardened SGLang image as canonical BF16:
`sha256:2e2a89d9ceaba3acea105e3d095fefa4eb175e780351dfb64f541b4e15a9840d`.
It has its own internal network, no published ports, nonroot user, read-only root,
no capabilities, no-new-privileges,96GiB/8CPU/2048PID ceilings, read-only exact
weights and file credential, private writable state and the canonical GPU2
mutex. No project, broad `.data`, Docker socket or signing/encryption key mount
is supplied. The allocated device is A10080GB GPU2; display GPU3 is excluded.
Both live candidate inspections preserve16 distinct isolation assertions.

The installed engine source establishes that `--skip-server-warmup` can move the
HTTP server to Up without waiting for its default warmup generation. This is
diagnostic only: an authenticated200 health result is insufficient to qualify
inference. `SGLANG_ENABLE_HEALTH_ENDPOINT_GENERATION=0` prevents the repeated
readiness polls from silently issuing health tokens. One explicit bounded
request is issued per candidate, with zero automatic retries.

The first [8K chat candidate](20261120-skipwarmup-8k/result.json) reached
authenticated health/model identity in76.24seconds but its sole chat SSE request
timed out before response headers, text or usage. This remains a failed/uncertain
inference proof. Its exact [executed harness](20261120-skipwarmup-8k/tested-harness.py)
is preserved separately from the extended diagnostic source; the SHA matches
the per-run record.

The second candidate uses the native `/generate` endpoint with exact
pretokenized input IDs. Its CPU tokenizer companion is reused only after
verifying byte-identical FP8 tokenizer and chat-template digests. This isolates
native generation from the OpenAI chat frontend; the actual application adapter
still uses `/v1/chat/completions`, so native success alone would not qualify the
application path. The total header/body deadline for this single request is
120seconds. Its [per-run result](20261120-skipwarmup-8k-native/result.json)
records authenticated readiness in76.14seconds and HTTP200 native headers, but
no accepted terminal text/usage within the120.10second total deadline. The
native request therefore remains failed/uncertain, with no inference pass.
Its [executed source](20261120-skipwarmup-8k-native/tested-harness.py) matches
the recorded controller SHA. No64K expansion was attempted after these failures.

Canonical BF16 and the previous control rows were restored after both runs:
107.10seconds for the first restoration and96.79seconds for the second. The two
GPU maintenance windows totaled553.85seconds, within the15minute combined bound.
Exact original container/image/fingerprint and configuration SHA stayed fixed.
Both candidates and their private networks were removed; rollback cells were
untouched.

[CPU forensics](forensics.json) hashes the four exact installed SGLang source
files and records both retained JIT-cache/log scopes. With radix caching disabled,
the inspected capacity code uses one Mamba state slot per request and rejects
zero effective capacity; it does not establish that these initialized one-slot
candidates needed an extra slot. Completed prefill logs are emitted during result
processing, so absent logs cannot locate the stall before dispatch. Both caches
contain completed auxiliary kernels, with no explicit OOM in the retained logs.
Scheduler admission, first-forward/JIT and quantized-kernel stalling remain
unresolved alternatives, not diagnosed causes. A future investigation needs a
separately planned bounded stack/profiler capture; these unknown attempts are not
silently replayed.

Each window briefly pauses new admission for the canonical27B model, drains the
research pool, holds the maintenance flock through cleanup/restoration, checks
the shared-device fault fence, and stops only the exact inspected canonical
container ID. Cleanup reconciles lost launch acknowledgments by exact labels
and identity. A cleanup error cannot skip restoration. Persistent fault fences
are preserved; restoration refuses an occupied or poisoned device. The original
container/image, configuration bytes and previous operations-control row are
restored before the window is reported closed.

The controller changes no public model capability, quote price or accepted job
pin. Each candidate has a separate versioned profile and request record. No64K,
quality, semantic accuracy, representative latency, fleet or production pass is
inferred. Device-total memory snapshots are not per-process GPU-seconds.
Earlier graph/eager failures remain in their original evidence directories.

CPU guard regressions are reproducible without Docker/GPU execution:

```sh
.venv/bin/python -m pytest -q infra/gpu/test_fp8_recovery.py
```

The13 CPU cases pass independently of the two unsuccessful real model requests.
They cover scoped launch/device identity, no stream replay, correct native usage,
fault fencing, lost stop acknowledgments and restoration despite cleanup error.

The diagnostic CLI requires an explicitly coordinated idle GPU2 window and
`--run`; it is never called by application startup or CI. Repeating either
candidate requires a new bounded diagnostic plan; an unknown request is not
silently replayed. Full private sanitized startup logs stay in ignored storage
and their SHA256 values are retained in the run records.
