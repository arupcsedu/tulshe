# Resident worker isolation and recovery

`infra/gpu/resident_hardening.py` prepares source-only immutable layers for the
seven legacy language/media cells and the optional conditioned-image GPU4 cell.
Existing launchers are retained. No replacement happens during planning/building;
`apply --run --maintenance-confirmed` is a separate, scheduled operator action.

Original Docker inspection can contain credentials. Keep it only in ignored
private directories with mode0700 and0600 files. The local reviewed originals
and plans are under `.data/resident-hardening/`. The controller never prints raw
Docker Env/Cmd or credential values. It extracts vLLM's fixed literal flags using
AST parsing rather than executing the old inline bootstrap. New credentials are
file mounts; old inline service-key environment variables are removed.

The new layers use each exact old image ID and only approved worker/client Python
source. Content-addressed build contexts reject unexpected files and symlinks.
Offline CPU builds do not install dependencies, download models or call models.
An unprivileged CPU-only filesystem probe checks for accidentally baked app
`.data`/`.env` paths. Checkpoints/codecs are mounted read-only; only the cell's
own runtime state and shared device-lock directory are writable. Media receives
only the scoped decode broker socket/token, never a Docker socket. The project
root is never mounted. ACE-Step retains its approved `/opt/acestep` Python path.

Each cell gets its own owned internal network, denied external DNS forwarding,
read-only root, no capabilities and no-new-privileges. Owned loopback proxies
preserve existing origins while mapping18000/18001 to upstream8000; other ports
retain their numbers. Proxies verify PID/start ticks, process group, address and
port before stopping a process. Default idle/total deadlines are120/900seconds,
configurable only within bounded controller policy. These are transport limits,
not a new inference deadline or qualification claim.

Observed idle PID/thread counts were816(vLLM),751(SGLang),197(tokenizer),197
(speech),324(music),73(effects),263(video). Planned limits are2048 for text
engines,1024 for media and512 for tokenizer, with explicit OMP/MKL4,OpenBLAS1,
Torch4/interop1,Numba4 and MAX_JOBS2. CPU quotas are8 for GPU workers and4 for
CPU tokenizer; memory limits are96GiB for SGLang,64GiB for vLLM/media and8GiB for
tokenizer. Video already used26.35GiB at idle, so a generic32GiB ceiling would be
poorly justified. These measurements do not establish cold/generation peaks.

`services/workers/isolated_entrypoint.py` installs poison-aware media locking
before profile imports, leaves original core bytes unchanged, bounds threads,
and holds initialization under the shared mutex. Nested initialization calls do
not recursively acquire the nonreentrant lock. CUDA drains before HTTP binding.
Generation subsequently acquires the shared mutex, and poisoned health becomes
unready. Canonical text engines retain an exclusive physical lock for their
whole process lifetime. GPU4 cells use the same existing `gpu4.lock` as the
conditioned-image cell. Fault markers are never automatically cleared.

Before applying: pause admission for the entire pool, drain managed workers and
confirm no live jobs. GPU4 requires all five old/unfenced participants stopped
before loading the first new participant. The controller checks the live database,
uses a per-pool host maintenance flock, verifies exact old ID/image/config/mount
fingerprints, and refuses a live unguarded GPU4 peer or poison marker. The flag
`--maintenance-confirmed` is the operator's explicit assertion that admission is
paused; the controller is not a distributed admission pause service.

On replacement, keep the exact stopped original as rollback. Startup failures,
including a lost stop/rename acknowledgement, inspect the exact old identity
before restoration. Do not stop an unowned canonical-name container. Never
restart a legacy rollback while the shared device is poisoned. Restore original
configuration only if the controller still owns the corresponding pin update.

Commands operate on private reviewed plan files:

```sh
.venv/bin/python -m infra.gpu.resident_hardening plan --snapshot PRIVATE/inventory.json --output PRIVATE/plans.json
.venv/bin/python -m infra.gpu.resident_hardening build --plans PRIVATE/plans.json --cell tulshe-text-gpu0 --run
.venv/bin/python -m infra.gpu.resident_hardening apply --plans PRIVATE/plans.json --cell tulshe-text-gpu0 --run --maintenance-confirmed
```

After authenticated native readiness, text/research `image_digest` pins update
atomically, retaining the first exact original. Media catalog pins come from
live authenticated health. For conditioned image, root must atomically update
`.data/conditioned-runtime/runtime.json` at
`targets.kandinsky6-image.runtime_image_digest`, preserving audio/Wan entries,
before public traffic resumes. A completed private clone does not authorize
public inference, quality, fleet or production SLO claims.

The final eight CPU-only layers and reviewed plan IDs are recorded in
`artifacts/verification/resident-hardening/source-builds.json`. Private plans,
originals and build receipts remain under `.data/resident-hardening/`.
Replanning archives previous receipts by plan ID; it does not replace the exact
original snapshot. Startup may perform engine-internal warmup, so a controller
receipt with zero explicit generation requests does not claim zero startup GPU
work. The source packet has not itself replaced any resident cell.

New plans explicitly use `fingerprint_version: 2`: mount list order is canonical,
but every mount field remains part of the hash. Docker inspection can reorder
that list without changing configuration. Plans without this field keep their
historical version1 algorithm and labels; already-applied cells stay idempotent.
Use `plan_fingerprint(plan, inspection)` when checking either version. The local
transition replanned only five unapplied GPU4 cells, preserving the three applied
language/tokenizer plans and all earlier plan/build history byte for byte.
