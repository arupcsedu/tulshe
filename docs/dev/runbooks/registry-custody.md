# Encrypted registry and lineage custody

`infra.registry_backup` backs up only the pretrained control-plane keys, service token/public key, routing state, signed immutable release manifests, checked adapters and frozen serving code; and the lineage signing/encryption keys, signed dependency index and encrypted namespace-private imports. It excludes model weights, unfinished candidates, cells, attempt databases, prompts, request state and logs. Keep this archive separate from the PostgreSQL snapshot and retain both for a coordinated recovery point.

The archive uses the existing chunk-authenticated AES-256-GCM envelope and an externally retained versioned keyring. Its context binds it to the returned backup ID. The encryption keyring is never included in the archive: retain it in the deployment's separate secret custody system. Do not retire an encryption key while a retained custody archive references its key ID. The archive contains registry/lineage signing keys and a service token and requires restricted access even while encrypted. Rotate the service token during an operational recovery before accepting clients.

Plain tar archives and extraction scratch exist only in a workload-private `0700` directory under `/dev/shm` and are removed on success or failure. Source files are read under registry/lineage locks through a scoped `O_NOFOLLOW` path walk. The utility accepts at most 4096 files and an archive of 1 GiB; adapter, code and JSON limits are tighter. A process alarm caps each operation at 120 seconds. This is a main-thread operator command, not a request handler. Symlinks, hard links, special files, arbitrary paths, sparse entries, path traversal, duplicate entries, trailing archive bytes and unexpected files inside approved release/import trees are rejected. Unrelated root-level runtime/model directories are never traversed.

Use an existing mounted backup keyring; the command does not create or print key material:

```sh
.venv/bin/python -m infra.registry_backup backup \
  --registry .data/pretrained-registry --lineage .data/lineage \
  --keyring /run/secrets/backup-keyring.json \
  --archive /encrypted-backups/registry-custody.enc
```

Save the returned backup ID with the encrypted archive and key ID. Restore only into new, distinct empty roots. Existing content is rejected. Restored roots are `0700` and custody files are `0600`; use a qualified encrypted filesystem for retained custody roots, with mounted secrets and workload identities appropriate to the deployment. Plaintext intermediate archives remain in tmpfs.

```sh
.venv/bin/python -m infra.registry_backup restore \
  --archive /encrypted-backups/registry-custody.enc --backup-id <saved-backup-id> \
  --registry /recovery/new-registry --lineage /recovery/new-lineage \
  --keyring /run/secrets/backup-keyring.json
```

Restore authenticates the entire encrypted stream and every archived entry, verifies registry/lineage signatures, adapter hashes and bounded safetensors, serving-code digests and harmless package initializers, public/private namespace boundaries, dataset-to-release bindings, encrypted private import integrity and withdrawal state. It preserves immutable release IDs and adapters. It clears all warm-cell entries, disables canary traffic and leaves routing paused. A restored file is never evidence that a runtime cell is healthy. Legacy signed releases without frozen code remain historical artifacts; the current launcher rejects them for fresh cells. Stage the exact public base checkpoint separately, rebuild/check the pinned runtime, recover cells with the existing launcher and explicitly verify warm health before unpausing rollout. Reconcile pending dataset withdrawals before admission. The utility never starts or restarts a cell and never enables private training or serving.

The nonmutating local drill restores into temporary private tmpfs roots, verifies the restored inventory and confirms the original source inventory remained unchanged. Only aggregate counts, digests, encryption key ID, backup ID and elapsed time are printed:

```sh
.venv/bin/python -m infra.registry_backup exercise \
  --registry .data/pretrained-registry --lineage .data/lineage \
  --keyring .data/encryption-keyring.json --output .data/registry-custody-drill
.venv/bin/python -W error::ResourceWarning -m unittest infra.test_registry_backup -v
```

The checked-in aggregate proof at `infra/evidence/registry-custody.json` records a real roundtrip of four existing public synthetic releases, their frozen bundles/keys and the current signed lineage index. The test suite separately recovers an encrypted synthetic private import with an account withdrawal, verifies its namespace and continued revocation, and covers key/context/ciphertext corruption, traversal/hard-link attacks, serving-code/signature tampering, nonempty restore targets, entry/size limits, deadline interruption and unchanged live routing. This establishes local custody recoverability; regional storage durability, secret-manager recovery, independent operational access and production RPO/RTO remain deployment qualification gates.
