# Namespace-private CPU adapter deployment fixture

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

`registry.reconcile()` refreshes policies and stops only identity-verified owned
cells after source/account withdrawal or expiry. It still checks rights and source
retirement when the fixture flag is off. Disabling stops cells without inventing a
rights withdrawal. `private_client.purge(request_id, workspace_id, release_id)`
remains available after disablement/retirement and can erase a stopped cell's own
encrypted receipt store with a durable tombstone. Metadata and immutable original
training provenance remain for audit. `snapshot()` returns safe staff metadata and
never returns private paths, origins, service credentials or keys.

## Verification

Run the bounded owner checks:

```sh
.venv/bin/python -m pytest -q ml/test_private_registry.py ml/test_private_cell.py ml/test_lineage.py
.venv/bin/python artifacts/verification/private-adapter/prove.py
```

The proof creates isolated `.data/private-adapter-proof/` custody and lineage stores,
uses the real cached CPU model and evaluated original adapter, then withdraws and
stops its own cell. It saves safe evidence under
`artifacts/verification/private-adapter/`; it does not activate a public model or
change existing public CPU cells. Browser/API integration evidence is recorded
separately by the integration owner. No private training, GPU, generic adapter
acceptance, production quality or external deployment is qualified by this proof.
