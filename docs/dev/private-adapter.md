# Namespace-private CPU adapter deployment fixture

## Current native fixture lane and historical CPU scope

The separate [December3 native training/private-model path](training-private-models-20261203.md) trains server-generated, purpose-approved original CC0 fixtures within the current server-derived workspace/owner namespace. Its closed Qwen3.5-9B, ACE-Step1.5 Turbo and unpaired FLUX.2 Klein4B profiles have bounded native four-update versus two-plus-two full-state resume, independent evaluation, signed registration, native deployment canary and ordinary composer verification on A100s0/4. The [source-bound summary](../../artifacts/verification/training-private-20261203/summary.json) records exact profile outcomes and separates native evidence from CPU/owned-database fixtures.

That new development lane does not admit customer corpora, normal workspace prompts/uploads, provider outputs, arbitrary imported adapters or reference-edit/video training. Useful response, musical and visual quality, independent human safety/listening and production eligibility remain unqualified. Native source withdrawal and foreign-workspace browser denial are verified separately from the historical CPU deployment proof below. Retired native sources retain sticky signed DENY; a fresh qualified fixture never reactivates them.

This page's SmolLM2-135M model was trained on an original public CC0 fixture and then granted namespace-private CPU deployment rights. Its `private_training_performed:false` provenance remains correct, and its dated one-day main deployment grant is not renewed by the native campaign. The existing CPU fixture flags, cells, receipts and historical cleanup statements below refer to that CPU implementation; they are not the new GPU native-training controls. Generic imports and ordinary private customer-data training remain disabled in both current fixture paths.

The local engineering path can privately deploy the existing independently evaluated
SmolLM2-135M LoRA to one workspace and exercise it through the ordinary text job
flow. The adapter was trained on the original public CC0 fixture. Its original
training dataset digest and `public-synthetic` training namespace remain in every
manifest and result. A separate signed, one-day deployment rights grant binds the
selected workspace and its current owner. `private_training_performed:false`,
`quality_qualified:false` and `production_eligible:false` are explicit.

This closes a compatible private **deployment** and isolation engineering slice.
Private corpus training and generic imported adapter serving remain disabled.
`LineageStore.promote_private` continues to return `serve_enabled:false`; the new
fixture action cannot enable arbitrary uploads, different bases, model code,
tokenizers or datasets.

## Enabling and qualifying the local fixture

The default is off. The operator must explicitly set
`TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED=1` and select a private
`TULSHE_PRIVATE_REGISTRY_ROOT` (default `.data/private-registry`). The existing
cached, snapshot-verified SmolLM2-135M base, signed public CC0 release and exact
installed CPU runtime image are prerequisites. No download or paid call occurs.
The API staff action is responsible for checking current staff authority and
deriving the selected workspace's current owner on the server.

The supported host interface is:

```python
registry = ml.private_registry.configured()
manifest = registry.create_fixture(
    workspace_id, source_release_id,
    actor_id=staff_actor_id, account_id=current_workspace_owner_id,
    event_id=immutable_staff_action_id,
)
receipt = registry.qualify_fixture(
    manifest['release_id'], workspace_id,
    event_id=immutable_staff_action_id,
)
```

Creation verifies the original signed public fixture and independently recomputed
evaluation, scans every bounded safetensors tensor against the exact base geometry,
quarantines the adapter under namespace deployment rights, and signs the private
manifest. Training provenance is separate from the deployment grant. Artifact keys
and signing keys remain outside repository evidence.

Qualification records a durable intent before launching a cell or making a model
request. It makes one original `hello tulshe` request capped at twelve output tokens,
checks foreign namespace denial, erases its response, and proves that a purged
attempt cannot be replayed. Only a complete proof exposes `text-private-smollm` to
that workspace. Replaying a successful action returns its recorded receipt. A failed
or ambiguous action fails `PRIVATE_QUALIFICATION_UNCERTAIN` and does not infer again.
Launch by itself never exposes the capability. The explicit model is excluded from
Auto selection and remains an engineering fixture.

The public API also requires the matching **completed durable staff action**:
workspace namespace, release ID, checkpoint digest and actual CPU output receipt
must agree. File-registry qualification that survives a process crash before the
PostgreSQL action commits cannot authorize catalog availability, quote admission,
dispatch or publication. The staff controller checks its current lease, role,
session and fresh step-up before and after qualification and at final action
publication. Lost authority retires only that deployment's source grant and stops
its own cell; it never withdraws another workspace or the original public source.

## Isolation, dispatch and withdrawal

Each release has a separate source-only immutable image, service token, adapter
encryption key, encrypted response key, SQLite attempt store and private internal
Docker network. There are no published ports. The nonroot CPU container has a read
only root, all capabilities dropped, no new privileges, bounded CPU/memory/processes,
no GPU, and only four scoped mounts: exact base read only, its own release read only,
its signed policy read only, and its own response store. It receives no project root,
global signing/decryption key, database credentials or foreign workspace state.
Clear adapter bytes are materialized only in container tmpfs while loading the
validated primitive tensors; arbitrary Python model code is never loaded.

The release/checkpoint/image pins bind the namespace, original training provenance,
deployment grant and frozen runtime. `registry.assert_allowed` and
`registry.dependencies(release_id, workspace_id)` support quote, admission,
dispatch and publication checks. Dependencies include both deployment and indexed
original-source source/account IDs, so pending database withdrawal events can block
before asynchronous cleanup. The web/API integration performs that pending-event
check at each boundary.

The host bridge rechecks rights before dispatch and before publishing each output
chunk. The cell checks an expiring signed namespace policy at request entry, at
every generated token and after inference. A changed or expired policy fences
completion. Responses are encrypted with namespace/release/request AAD; attempt
IDs cannot be reused with another body or after purge. Incomplete requests are
never silently repeated.

Source or receipt withdrawal also blocks release of a held safety result. The
canonical coordinator erases held output, marks the job failed and releases its
hold before a retired-route assertion can interrupt settlement. The actual
PostgreSQL negative/recovery checks are in
`services/api/test_private_adapter.py` and
`services/api/test_independent_private_boundary.py`; scanner and model fixtures in
those tests are explicitly synthetic. A definite `release_retired` admission
rejection clears the web client's stale accepted request. Network, authentication
and unknown service outcomes retain their original request identity.

`registry.reconcile()` refreshes policies and stops only identity-verified owned
cells after source/account withdrawal or expiry. It still checks rights and source
retirement when the fixture flag is off. Disabling stops cells without inventing a
rights withdrawal. `private_client.purge(request_id, workspace_id, release_id)`
remains available after disablement/retirement and can erase a stopped cell's own
encrypted receipt store with a durable tombstone. Metadata and immutable original
training provenance remain for audit. `snapshot()` returns safe staff metadata and
never returns private paths, origins, service credentials or keys.

The controller admits at most twenty exactly owned **running** CPU cells per
registry root, including candidates that have not committed warm state. Admission
and orphan cleanup share the registry lock. Stopped or retired metadata does not
consume active capacity. Each cell has its own internal IP and no published port,
so the internal listener can reuse18210 across cells. The controller never probes
host or foreign namespace ports. Docker must still have free configured address
space; it fails closed rather than selecting an arbitrary production subnet.

## Interrupted launch recovery

The API cleanup hook calls `services.api.private_adapter.reconcile()`. It holds the
admin admission advisory lock and passes callbacks to
`registry.reconcile(active_release_ids=callback, approved_release_ids=completed_callback)`.
They read the fresh
signed state under the registry file lock and binds exact qualification event,
namespace, release, source and request hashes to currently running staff actions
with a positive lease, current staff role/session and fresh step-up. New claims
cannot appear during that snapshot. A different action in the same workspace
cannot protect an orphan. Calling `reconcile()` without this explicit authority
retains the existing rights/disable lifecycle and performs no orphan scan.
The completed callback binds the exact namespace/release/checkpoint to a durable
completed server action. A qualified warm file receipt without that approval is
reclaimed once its live action is gone, closing the process-crash window before
PostgreSQL completion. Omitting the approved callback preserves standalone caller
behavior; the API always supplies it.

Cleanup requires a signed local manifest plus the exact immutable image, container
name, namespace label, private network and four scoped mounts. The writable state
mount must belong to this registry root. Foreign/mismatched resources and valid
completed warm cells are preserved. Current live qualification leases are
protected; feature disablement or actual rights withdrawal still fences and stops
the cell. An expired or interrupted qualification is never retried automatically.

For an orphan, only its deployment-specific source grant is withdrawn. Another
deployment owned by the same account and the original public training source stay
eligible. A signed cleanup record retains the previous qualification outcome,
container ID, exact attested network ID and purge acknowledgements. Dispatching
becomes uncertain; an existing uncertain outcome is preserved. Cleanup removes
only that attested container and its empty original network. A same-name network
replacement is never removed, and ambiguous legacy network-only resources require
operator review. There is no global prune.

Encrypted response payloads are erased while attempt identities and tombstones
remain. Purge also works after a pre-warm orphan is removed and the feature is
disabled: it requires the exact signed cleanup record and rechecks stopped/removed
ownership, then updates only that namespace's own SQLite store. Foreign rows,
arbitrary paths and reappeared running containers are rejected. No model restart,
inference or invented warm-health record is used for acknowledgement.

## Verification

Run the bounded owner checks:

```sh
.venv/bin/python -m pytest -q ml/test_private_registry.py ml/test_private_cell.py ml/test_lineage.py
.venv/bin/python -m pytest -q ml/test_private_launch.py services/api/test_independent_private_orphans.py
.venv/bin/python -m pytest -q services/api/test_private_admin.py services/api/test_admin.py
.venv/bin/python artifacts/verification/private-adapter/prove.py
.venv/bin/python tests/verification/private_adapter/browser_fixture.py run
.venv/bin/python artifacts/verification/private-adapter/orphan-cleanup/prove.py
```

The proof creates isolated `.data/private-adapter-proof/` custody and lineage stores,
uses the real cached CPU model and evaluated original adapter, then withdraws and
stops its own cell. It saves safe evidence under
`artifacts/verification/private-adapter/`; it does not activate a public model or
change existing public CPU cells. Browser/API integration evidence is recorded
under the same evidence directory with exact source hashes. The isolated browser
campaign uses real Chromium, Firefox and WebKit, the ordinary staff and composer
surfaces, real CPU generation, canonical PostgreSQL charges, pending withdrawal
and response purge. It uses a read-only view of the existing signed public source
so its private-only cleanup cannot mutate canonical public routing. No private training, GPU, generic adapter
acceptance, production quality or external deployment is qualified by this proof.

The orphan-control proof uses two inert stdlib HTTP listeners in the same immutable
CPU image. Both bind18210 on separate internal networks; neither imports Torch or
loads/executes the model. Its ordinary Docker allocation, exact source hashes,
active/stale lease handling, scoped purge and full resource cleanup are recorded
in `artifacts/verification/private-adapter/orphan-cleanup/20261120T132205Z-4e2457/result.json`.
The independent adversarial receipt is
`artifacts/verification/private-adapter/orphan-independent.json`.
The later actual three-engine serving proof is
`artifacts/verification/private-adapter/browser-20261120T140803Z-5765d2.json`.
It runs the real reconciliation hook concurrently with live model qualification,
captures actual live isolation before removal, then records dated historical
snapshots and signed removed-cell attestations. Canonical runtime purge is
acknowledged after removal without a native HTTP DELETE.

The actual main-app Alice canary is documented in
`artifacts/verification/private-adapter/main-canary/README.md`, with passing receipt
`20261120T140713Z-6bdfa0/result.json` under that directory. Staff used a fresh local
step-up and entered the existing `workspace_alpha` ID; suggestions are bounded and
the backend derives the current owner. Alice explicitly selected the private model
in a new engineering-canary project. One six-token job settled 20 existing credits,
with a single native intent/outbox/settlement and completed response purge. The
namespace-owned model remains available until its separate one-day grant expires
on 2026-11-21 at 14:06:30 UTC. No source rights, account, funding or routing was changed.

The main canary is separately opt-in:
`tests/verification/private_adapter/main_canary.py --run`. It can spend 20 existing
credits and create a project, so it is not part of routine automated verification.
A failed or unknown accepted job must be audited, never retried automatically;
`--collect-only .data/private-main-canary/<run>` checks its canonical records
without another action or inference. Main canary evidence contains hashes and
metadata, with browser traces, page snapshots and raw generated text disabled.
