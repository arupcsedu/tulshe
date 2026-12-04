# Native training registry recovery

`infra.native_registry_backup` handles the separate native training registry.
It does not replace the PostgreSQL, historical pretrained/lineage, object-store,
runtime or signing-key recovery procedures. It never starts a worker/model,
accesses a database, calls a provider, or contacts a key-management service.

The source must be an existing private registry owned by the current operator.
The backup holds its existing lock without creating or changing source files.
Only the four registry key/control files, signed namespace files and indexed
encrypted dataset/run bundles are admitted. Unknown files, links, bad signatures,
wrong namespace/component digests, missing active bundles and corrupt primitive
checkpoint/adapter tensors fail closed. Model weights, worker request stores,
logs, arbitrary imports and application prompts are excluded.

Supply a separate, already provisioned recipient keyring explicitly. The archive
uses authenticated application encryption and retains the native registry's
signing/encryption keys inside that envelope. Keep the recipient key and the
returned registry public-key SHA-256 in separate recovery custody. This local
recipient mechanism makes no managed KMS, workload-identity, database encryption
or regional recovery claim. Plain archive/extraction scratch is bounded and kept
under private `/dev/shm`; published recovery files contain registry keys and
original encrypted bundles, not a plaintext dataset export.

An operator-reviewed example, not an automatic deployment action:

```sh
.venv/bin/python -m infra.native_registry_backup backup \
  --registry /approved/source/native-training-registry \
  --archive /approved/recovery/native-registry.enc \
  --keyring /approved/separate/recipient-keyring.json

.venv/bin/python -m infra.native_registry_backup restore \
  --registry /approved/new-private-parent/recovered-native-registry \
  --archive /approved/recovery/native-registry.enc \
  --keyring /approved/separate/recipient-keyring.json \
  --backup-id BACKUP_ID_FROM_BACKUP_RECEIPT \
  --registry-key-sha256 PUBLIC_KEY_SHA256_FROM_SEPARATE_CUSTODY
```

Restore accepts only a new or empty private destination, verifies the recipient
envelope, exact file closure, original registry signature and separately retained
public-key identity, then publishes a fully validated root. Every old allowed
subject becomes signed DENY. Existing DENY envelopes and retired releases remain
denied. All restored releases are retired and unavailable, admission is paused,
and old deployment action IDs and receipts are cleared. Restoring files is not
a new SQL staff approval or a new native deployment canary. This tool supplies
no command to reauthorize or unretire restored releases.

Revoked and expired sources do not restore dataset/checkpoint payloads. A source
that expires between backup and restore is retired, its dependent releases are
retired, and its authorization remains denied. The backup receipt reports the
earliest active source expiry. Operators must remove expired/withdrawn backup
copies according to approved retention and legal-hold policy: refusing payload
publication does not physically erase independently retained archive copies.

A snapshot cannot reveal withdrawals recorded after it was created. Before any
restored root is connected to an API/worker, admission is resumed, or retained
payloads are read, reconcile
the latest independent rights/tombstone records and the PostgreSQL source/action
chain. Verify current owner, dataset rights/retention, exact base/checkpoint and
runtime/executor compatibility, then obtain fresh scoped approval and actual
native canary evidence. An unavailable current revocation record is not proof
that a historical source remains authorized. Never enable old serving by
editing a JSON boolean or replaying a completed staff action.

Run the isolated CPU custody checks with:

```sh
.venv/bin/python -B -m pytest -q infra/test_native_registry_backup.py
```

They use temporary keys, original fixture strings and explicitly synthetic
training-result metadata. They exercise actual encryption, signatures, primitive
tensor integrity, withdrawal/expiry, recipient identity, links and overwrite
denials. They do not perform native optimization or qualify model output.
