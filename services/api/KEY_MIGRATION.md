# Explicit application-key copy migration

`key_migration.py` adds an operator-invoked copy migration for the application's
chunk-authenticated encrypted files and **exported** sealed-JSON records. It
reads the exact approved local keyring and an existing AWS-KMS-wrapped target
keyring. It authenticates the complete original plaintext in bounded memory,
reencrypts it under the target active key and verifies exact plaintext equality.
Original ciphertext, keyrings, database rows, configuration and serving authority
are never modified. No plaintext scratch file is created.

This is a migration-bundle primitive, not a live-database/S3 cutover or global key
retirement. Application assets carry encryption metadata in database/object-store
records; changing an object file alone would leave those references stale. The
operator must separately inventory and export each relevant store with its true
context, review the complete result, then implement an authenticated, writer-fenced
compare-and-swap cutover/rollback for that store. Object KMS does not automatically
migrate native-registry/signing keys, PVC/database storage or external backups.

## Exact input scope

The private, regular, single-link profile must be owned by the current runtime
owner and mode0600. Its approval has a finite UTC expiry no more than24hours away
and an explicit source-quiescent handoff. The source directory and destination
parent must be existing owned private0700 directories. Source files must all be
owned, mode0600, regular and single-link. Directory traversal is nofollow,
source paths cannot escape their root, nested device changes and unknown files
are refused. Keyrings stay outside the source inventory. No glob discovery,
SQL query, network source fetch, automatic source-context inference or key
provisioning occurs.

The closed profile has exactly:

| Field | Meaning |
| --- | --- |
| `schema_version` | `application-key-migration-v1` |
| `approved`, `source_quiescent` | Explicit true only after actual scope/writer review; the tool cannot establish an untrue handoff. |
| `migration_id` | Bounded nonsecret opaque identifier. |
| `expires_at` | Finite UTC approval deadline, at most24hours from invocation. |
| `source_root` | Absolute exact existing ciphertext/export directory. |
| `source_keyring_file`, `source_keyring_sha256` | Absolute original local keyring and exact source-byte digest. |
| `target` | Exactly `file`, `sha256`, `region`, `key_arn`, `environment`, matching the existing wrapped keyring and immutable customer KMS key. |
| `destination` | New absolute private bundle directory outside the source tree. |
| `max_object_bytes`, `max_total_bytes` | At most64MiB per original ciphertext and512MiB total, with at most64 files and bounded directory depth/node count. Sealed JSON plaintext is additionally at most1MiB. |
| `max_kms_sdk_calls` | Original-operation budget of4–256 logical DescribeKey/Decrypt SDK calls. SDK retries may issue up to2 HTTP attempts per call; workload-credential resolution has its existing separate bounded SDK behavior. This is not an actual vendor invoice. |
| `entries` | Exact list of `{path,kind,context,sha256}` for every source file; kind is `envelope` or `sealed-json`. Each true context is supplied by its authoritative exporter, never guessed from filenames. |

The target profile must already have been provisioned through the existing
managed-keyring path. No Encrypt/GenerateDataKey/rotation API is used by migration.
Only existing-key DescribeKey and Decrypt are permitted. Every logical call is
recorded durably before dispatch and consumes the original finite budget even if
its response is lost. Resume retains that budget; it does not refresh approval. The plan reports the minimum first-run calls; explicitly approved recovery headroom is needed for later reauthentication.
Current target key identity/state and exact wrapped metadata are rechecked during
migration. Target key identifiers must not collide with original local IDs.

## Invoke deliberately

First run the network-free source-authentication plan:

```sh
.venv/bin/python -m services.api.key_migration plan --profile /PRIVATE/APPROVED-PROFILE.json
```

Plan reads/authenticates the original local ciphertext and validates target
metadata only. It makes no KMS call and creates no destination. It reports only
counts, ciphertext-inventory hashes and pending target authentication.

After the profile, target resources and finite provider budget are approved:

```sh
TULSHE_KEY_MIGRATION_ENABLED=1 .venv/bin/python -m services.api.key_migration migrate \
  --profile /PRIVATE/APPROVED-PROFILE.json
```

The unchanged KMS workload-identity/region/ARN/endpoint restrictions apply.
Main feature flags, environment and database routing are not consulted or changed.
Missing keys, unsupported ciphertext, wrong context, changed inventory or expired
approval fail closed. Plaintext and data keys exist in process memory; Python
cannot promise memory zeroization.

## Journal, reconciliation and publication

A fresh exclusive bundle contains a frozen input intent, append-only fsynced
hash-chain journal, private encrypted outputs and a final private receipt.
The intent freezes the destination root directory, output directory and lock
device/inode/owner/mode identities before provider access. The open output
directory descriptor is checked against both its root-relative nofollow entry
and the declared full path at every custody guard and before sealing. Moving it
away, replacing it with another directory or symlink, or making it public blocks
success and preserves both the original evidence and replacement. Destination
root replacement and lock replacement are also refused across resume; a missing
resume lock is never recreated. Experimental bundles created without these
persisted custody pins cannot be resumed or adopted by this version.

The journal binds inode/content identity, original input fingerprints and exact
source/target keyring hashes. A nonblocking owned lock excludes another operator.
No original file or preexisting destination entry is overwritten.

The full original is authenticated **before** an encrypted partial output is
written. A prepared event binds that output's original inode, bytes and plaintext
hash before no-replacement publication. Completed outputs use the same original
bytes on resume; no replacement ciphertext is generated for them.

An explicitly requested resume can reconcile a prepared output after lost link,
unlink, completion or final-receipt acknowledgment:

```sh
TULSHE_KEY_MIGRATION_ENABLED=1 .venv/bin/python -m services.api.key_migration resume \
  --profile /PRIVATE/SAME-APPROVED-PROFILE.json
```

A partial write without a completed prepared receipt is fenced as
`partial_output_requires_reconciliation`. It is preserved, never automatically
removed or retried. Unknown files, changed source/approval/key material, corrupted
journal lines and replaced output/lock directories also block. Operator recovery
must preserve the original evidence and establish one known state before a new
scope; do not edit/relabel the original journal or extend its expiry to bypass it.
A sealed bundle is not installed automatically. An interruption after receipt
publication can leave a historical receipt without a completed journal event.
The original current directory custody must still be verified before any resume
can return success; receipt presence alone never authorizes installation.

## Private receipt and retirement preparation

The receipt contains per-object original/new ciphertext hashes, authenticated
plaintext hashes/lengths, hashed contexts, original/new key IDs and output mapping.
These details remain private: low-entropy plaintext hashes can reveal information
and must not be copied into public logs. CLI output contains only aggregate
counts, receipt/ciphertext-inventory hashes and qualification flags.

Every result explicitly retains:

- `source_ciphertexts_retained:true` and `source_keys_retained:true`;
- original key IDs that must remain recoverable for originals/rollback;
- `deployment_switched:false`, `global_no_references_verified:false`, and
  `retirement_ready:false`;
- `managed_kms_qualified:false` and `production_eligible:false`.

A separate retirement decision needs authoritative complete database/object/S3/
backup/export/registry coverage, successful writer-fenced cutover, independent
recovery proof and the actual old-key/rollback-retention policy. This tool neither
calls `Keyring.retire` nor disables/deletes a KMS key. A successful copy is not
proof that old references disappeared.

Offline tests use genuine local AES-GCM envelopes and exported records with an
explicitly injected synthetic KMS protocol. They cover chunk boundaries, wrong
context/corruption, scope/ownership, provider budget/revocation, original-byte
preservation, lost-acknowledgment recovery, partial-output fencing and unknown
replacement refusal. They do not supply authentic AWS/IAM/key-policy/deployment
or human approval evidence.
