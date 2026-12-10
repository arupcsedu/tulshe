# Explicit BF16 64K cold profile and main-app acceptance

The public route already has bounded isolated native/browser evidence. This
change adds a canonical, optional GPU 0 cell and explicit cold-model preparation
support so a separately qualified deployment can activate that same profile in
the main app. Source and CPU checks do not establish current native acceptance.
Only physical A100s **0 and 4** are permitted. GPU 0 owns one cold model at a time.

The capability is `text-qwen38-27b-64k-bf16`, route
`native-sglang-text-64k-bf16`, runtime slot `research64k_bf16`, and controller key
`research64k-bf16`. Its exact BF16 image remains
`sha256:2e2a89d9ceaba3acea105e3d095fefa4eb175e780351dfb64f541b4e15a9840d`.
It uses the existing approved Qwen3.8 27B revision
`37561816e66b5b9153b1b64c10968c18c1e6f4a0` and readonly snapshot.

The admitted envelope stays 63,486 full-template input tokens, 2,048 output
and two reserved context tokens, totaling 65,536. Execution is bounded to 600
seconds with one running request, no cache, no JSON/tools, no automatic model
selection and no FP8 activation. Standard text limits and its 32K cell remain
separate. The public capability continues to disclose provisional engineering
readiness and unqualified quality/cost/performance.

## Existing main deployment: stopped installation

These explicit operator actions use the existing main controller and approved
local snapshot. They create stopped resources only. They do not change application
flags, qualified authority, running peers, model images, downloads or credits:

```bash
.venv/bin/python -m infra.gpu.research64k plan
.venv/bin/python -m infra.gpu.research64k stage
.venv/bin/python -m infra.gpu.research64k tokenizer-plan
.venv/bin/python -m infra.gpu.research64k stage-tokenizer
```

Supply `--cache-root` if the already verified snapshots live elsewhere; the
companion must match the exact installed GPU model mount and reverify every
snapshot file. A different cache root is refused before companion mutation.
GPU staging preserves its original body, service token and create intent across
acknowledgment loss. CPU staging separately seals that original parent authority,
its own body/token and actual immutable image defaults. An unknown missing CPU
create is refused without replay. Keep the original journal and inspect its
original resource before any further action.

The GPU container is `tulshe-research64k-bf16-gpu0`; the separately owned CPU
companion is `tulshe-research64k-bf16-tokenizer`. Main installation stores its
private journals under `.data/research64k-bf16/`. Its generated `runtime.json`
has `enabled=false` and **no** `public_text_profile` authority.

## Fresh machine

Use the current [V2 native bootstrap](../NATIVE_BOOTSTRAP.md), whose exact 22-cell
plan includes the stopped GPU cell and a fresh independent token/configuration.
The historical V1 artifact and release remain unchanged. Before activating any
fresh GPU cell, use:

```bash
.venv/bin/python -m infra.gpu.research64k fresh-tokenizer-plan
.venv/bin/python -m infra.gpu.research64k stage-fresh-tokenizer
```

This verifies the original V2 plan, current source/weight/file pins, controller
nonce and exact cell. It never adopts the main-server installer journal or a
later unplanned optional cell. CPU companion evidence is new to this machine;
historical qualification, credentials, app data and private adapters are not
copied into fresh authority.

## Explicit activation and qualification

1. Preserve main DB, wallet, source/runtime bytes, installed cell identities,
   actual GPU UUIDs and complete foreign-resource inventory. Drain active work
   using the authoritative main admission guards. Retain unknown fault/maintenance
   markers. The controller refuses foreign GPU allocations and never evicts them.
2. Reconcile the original CPU create and exact image/body/token/mount receipt,
   then explicitly start that original CPU container ID once. Observe an unknown
   start acknowledgment before taking further action; do not create a replacement.
   It runs `runc` with no GPU request/device or `/shared` mount, a 4 GiB memory
   bound and two CPU cores. It exposes its authenticated service only inside its
   existing internal network; no host port is published.
3. Start an owned loopback proxy using the existing
   `infra.gpu.resident_hardening proxy` command. Use the attested CPU private
   address, `--port 18012 --upstream-port 18012`, its exact internal subnet,
   `--idle-seconds 120 --total-seconds 1200`. Record the original PID/start ticks,
   UID, argv and log; retain ownership during cleanup. The companion command is
   `/opt/sglang/bin/python3 -m services.workers.text_tokenizer --model-path /models
   --port 18012 --model-id Qwen/Qwen3.8-27B --context-window 65536
   --max-message-characters 262144` with CUDA visibility disabled.
4. Explicitly activate `research64k-bf16` through the unchanged two-A100 controller.
   Its normal maintenance/drain/fault/foreign-allocation checks remain authoritative.
   The controller owns model proxy port 18011 to upstream 8000. The BF16 flags
   match the separately verified 64K launch, with 65,536 max-total-tokens,
   max-running-requests 1, static memory fraction 0.88, Mamba cache size 1,
   chunked prefill 2,048 and radix cache disabled.
5. Qualify the actual independent tokenizer and native model with fresh bounded
   original requests and authoritative input/output usage, native finish/DONE and
   captured original bytes. Preserve failures and unknown outcomes; never rerun
   generation just to repair a missing proof. Bind any approved public profile
   record to its exact pins, limits, runtime settings, tokenizer policy and real
   evidence hashes. Staging and health calls never mint that authority.
6. Publish the approved runtime/token selectors and explicit
   `TULSHE_SGLANG_TEXT_64K_BF16_ENABLED=1` coherently through trusted main operator
   settings and affected services. Existing preparation remains separately gated.
   Generate a new owner-private preparation inventory filename: the third entry
   binds this exact profile digest/cell and the current controller/control-source
   hashes. Preserve the earlier inventory. Preparation itself uses no prompts,
   assets, quotes, generation, holds or credits.
7. Run the normal web composer acceptance below. Independent source/SQL/native
   review must join the original browser operation, accepted quote, job, attempt,
   token usage, closed physical lease and exactly one settlement.

Fresh `native_host` initially allows only its separately checked 9B engineering
flag. Other native flags remain off until their own explicitly reviewed
qualification and host rollout; the fresh default app can run with 64K unavailable.
No service token, private runtime file or historical passed receipt belongs in Git.

## Bounded browser acceptance

Select the explicit 64K model in the ordinary main composer; Auto remains the
standard route. When cold, preparation recovers one original body/key/operation,
loads the exact cell and makes Create available without admitting a generation.
The independent tokenizer must report 65,536; a standard 32K tokenizer is refused.
A near-boundary controlled original prompt must complete with verified usage.
One-token overflow must fail before a job, hold or native POST. Preserve ordinary
history/copy, foreign-workspace denial, queued Stop and exact-authority withdrawal
behavior. Recover unknown browser admission with its original key/body/job; no
new generation request repairs an acknowledgment.

A separate ordinary native media job on physical GPU 4 supplies the two-card
coverage requested by the user. Retain separate job/attempt/settlement/decoded
artifact evidence for that route. Shared logical leases or simultaneous start
times alone do not prove concurrent kernels. Finish with zero held credits/open
leases, valid once-only settlements and an exact reviewed restoration or durable
approved cold-profile state. Current development safety does not establish a
qualified production moderation service, semantic quality, latency SLOs, measured
request kernel coverage or actual fiat cost.
