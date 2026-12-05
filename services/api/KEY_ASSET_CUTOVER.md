# Explicit local asset metadata cutover

`asset_key_cutover.py` complements the **copy-only** migration described in
`KEY_MIGRATION.md`. It authenticates one ready local encrypted asset and its
already-created replacement, then changes only that asset's `object_key` and
`metadata.encryption` in PostgreSQL. It does not rewrite the original copy bundle,
encrypt new data, publish files, mutate keyrings, switch deployment configuration,
delete originals, retire keys or cover other stores.

The staff HTTP router and web control are default off. Enable only for an owned,
preapproved local operation with the real source writers and retention/rekey
activities quiescent. A boolean approval records that reviewed handoff; it
cannot establish quiescence by itself. Mandatory current database writer cell,
epoch and unexpired lease are checked regardless of optional application fence
settings. No ordinary tenant request can submit a path, key or approval.

## Frozen input and ciphertext

The private mode0600, single-link approval has exactly these fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | `local-asset-key-cutover-v1` |
| `operation_id` | Preapproved opaque identifier,1–64 ASCII letters/digits/underscore/hyphen. |
| `approved`, `source_quiescent` | Both explicitly true. |
| `expires_at` | UTC, current and at most24hours away. |
| `operator_id` | Exact current staff operator. |
| `writer` | Exact `{cell,epoch}` from the current unexpired writer fence. |
| `object_root` | Exact private local serving objects directory. |
| `asset` | Complete original `assets` row, including UTC timestamps and all metadata. A new schema column requires review. |
| `target_object_key` | Exact relative path to an original copy-bundle output under `object_root`. |
| `copy_receipt` | Exactly `{file,sha256,output}` for the private original copy receipt. |
| `keyrings` | Exactly `source`, `target`, `serving`; each `{file,sha256}`. |

The receipt must identify the target as `receipt_parent/objects/output`. Create
the copy bundle **originally** under the canonical objects directory, using a
closed, authoritative narrow source subtree or ciphertext export outside that
destination. Do not move an existing sealed bundle: moving breaks its original
copy-migration custody pins. The actual canonical original is independently
authenticated and must have the exact source ciphertext hash from the receipt.

Both files are private, regular, single-link and fully authenticated with the
authoritative context `artifact:<workspace_id>:<asset_id>`. Every encrypted frame,
final authentication tag, exact length and plaintext SHA must agree with the
original row and receipt. Plaintext stays within one64KiB frame in process
memory; ciphertext has a fixed64MiB per-object bound. No plaintext file is made.
Python cannot promise memory zeroization.

All path components are opened nofollow. File content/inode/owner/private mode,
ancestor directory identities and the canonical object root are frozen in the
ledger and rechecked after authentication and at mutation boundaries. A renamed
or replaced output directory cannot be adopted, even if its replacement holds
the same ciphertext. The original profile, receipt and all three keyring files
must retain exact identity and bytes.

The actual configured serving keyring must already resolve **both** original and
target keys with matching material, and use the target key as active for new
writes. This primitive does not install a combined keyring or change runtime
readers. Source keys with an in-progress legacy `previous_object_keys` cleanup
are refused. The legacy `rekey_assets.convert` and `cleanup_previous` routines
do not gain new authority and are never called by this feature.

## Database transitions and recovery

Every mutation takes current staff/session share locks, workspace update lock,
mandatory writer-fence share lock, then asset update lock. This preserves the
existing staff user-before-workspace and financial workspace-before-writer orders
across queued promotions. A current wall-clock writer
lease is rechecked after all potentially slow crypto/provider work and before
return. Browser operations additionally lock and recheck the exact live staff
session and current step-up using `clock_timestamp()`.
The HTTP transaction repeats writer, session and file-free approval deadline
checks after request binding and the final file reads, immediately before
transaction exit. There is no slow file/provider work after that final authority
boundary. This checks current authority before commit; it does not claim that a
wall-clock lease is held through the physical commit acknowledgment.

The one-way ledger state is `prepared → cutover → rolled_back`. Preparation
stores immutable complete old/new rows, private file evidence and input digest;
the row itself stays unchanged. Cutover compares the complete current row and
changes only the two storage fields. Rollback compares the **exact recorded new
row**, authenticates both retained objects again, and restores only the original
storage fields. A changed filename, retention, project, status, safety/source
metadata or ciphertext refuses rollback. Deleted, expired and rejected assets
are never resurrected. Ordinary current rights, source and safety checks run on
each transition and replay; the tool never changes a safety decision to ready.

The ledger transition, asset compare-and-swap, deterministic phase audit and
original UUID request binding commit in one transaction. A lost commit
acknowledgment is reconciled only with the same operation, input/evidence, phase,
request key, ledger state and exact audit. Conflicting keys or changed scopes
roll back the entire request. The database trigger refuses ledger before-image
changes, reverse transitions and deletion of migration evidence.

The core library requires a caller-owned transaction. Its result is provisional
until that transaction acknowledges commit. The HTTP route returns after that
acknowledgment. File outputs are never deleted or modified by a failed request.

## Fresh rollback authority after writer handoff

The original profile is not evergreen authority. If its approval expires or its
writer epoch changes, it cannot perform another forward transition or rollback.
A separately preapproved private rollback permit can authorize **only rollback**:

| Field | Meaning |
| --- | --- |
| `schema_version` | `local-asset-key-rollback-permit-v1` |
| `approved`, `source_quiescent` | Both explicitly true under the new handoff. |
| `operation_id` | Original migration operation. |
| `original_profile_sha256` | Exact unchanged original private approval. |
| `intent_sha256` | Exact original persisted intent, including both rows, receipt and file pins. |
| `operator_id`, `writer` | Current approved staff and exact current `{cell,epoch}`. |
| `expires_at` | Fresh UTC expiry, current and at most24hours away. |
| `request_key` | Exact preapproved lowercase UUIDv4 for this rollback request. |

The original approval remains historical evidence. Both original objects/keys,
the exact current new row and all original context/receipt bindings are still
required. The hosted asset must remain unexpired and ready. The immutable
rollback audit binds the new authority, permit digest and original UUID. Lost
rollback acknowledgment needs that same permit and UUID. A new permit cannot
adopt another permit's already-completed rollback. No second cutover is allowed.

## Configured staff control

Set `TULSHE_ASSET_KEY_CUTOVER_ENABLED=1` and
`TULSHE_ASSET_KEY_CUTOVER_REGISTRY=/PRIVATE/registry.json` deliberately. The
private registry has schema `asset-key-cutover-registry-v1` and up to16 closed
`operations` entries. Each opaque ID maps to exactly `{profile,profile_sha256,
readers}` and optionally `rollback_permit:{file,sha256}`. `readers` contains only
server-selected `source` and `target`; the serving reader always comes from
actual current application configuration. A local reader spec is
`{backend:'local',file}`. An existing wrapped reader spec is
`{backend:'aws-kms',file,region,key_arn,environment}` and retains the existing KMS
workload identity/endpoint/current-key restrictions. No browser credential or
arbitrary target reader is accepted.

Authenticated current staff with recent step-up may GET
`/v1/admin/asset-key-cutovers/<operation_id>` for sanitized historical status,
then POST the same route with only `{phase:'prepared'|'cutover'|'rolled_back'}`
and the exact `Idempotency-Key`. Cookie mutations use the existing origin/CSRF
checks. Status is historical evidence, never a new AES/provider health claim.
The staff panel provides separate explicit actions for every phase. It saves an
original request identity before dispatch and retains it across unknown
acknowledgments/reloads. It never auto-submits the next phase. User/workspace
scope changes fence stale callbacks; account erasure clears pending metadata.

## Qualification and limitations

Offline tests use real local AES, fake database transactions and in-process HTTP;
an explicitly synthetic KMS protocol exercises the existing wrapped reader.
Guarded owned-PostgreSQL tests are separately authored for actual CAS/trigger,
locking, current session/CSRF and ordinary application decryption. They must be
executed against a disposable `cpu_qa` database, never the default main DSN.

These mechanics do not establish authentic IAM/KMS policy or deployment,
complete store inventory, actual global writer quiescence, database encryption,
backup coverage, retention compliance, independent human review or production
eligibility. Existing wrapped-reader SDK retries/timeouts apply; a separate
approved deployment workload/provider budget and authentic-resource acceptance
remain necessary before cloud use. The copy-only migration's prior qualification
is unchanged. Both ciphertexts/keys remain retained; retiring or deleting them
requires separately approved complete inventory and rollback-retention policy.
No global `retirement_ready` or managed-cloud qualification flag becomes true.
