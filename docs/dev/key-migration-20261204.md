# Authenticated application-key copy migration

The explicit [migration tool](../../services/api/KEY_MIGRATION.md) authenticates
approved local encrypted files and exported sealed JSON in bounded memory, then
creates and verifies new ciphertext under an existing managed-keyring profile.
It preserves originals and keys. It does not change a database row, object-store
pointer, deployment configuration or serving authority, and cannot retire keys.

Root reruns passed 98 offline tests against the integrated implementation. A
separate owned proof copied three original encrypted fixtures, independently
opened the new ciphertext with the normal application crypto implementation,
rejected incorrect contexts and recovered an acknowledgement lost after a
prepared output was linked. Original ciphertext and both keyrings were unchanged.
The proof also detached the destination objects directory just before sealing:
the tool refused a false completion, preserved the detached and replacement
directories, and denied resume before provider dispatch.

Real AES encryption/authentication ran. The KMS transport was explicitly injected:
there were zero authentic AWS calls, no main data or database changes, and no
managed-KMS or production qualification. The
[sanitized receipt](../../artifacts/verification/key-migration-20261204/summary.json)
keeps those boundaries explicit.

Authentic execution awaits the user-provisioned workload role, customer-managed
KMS profile and existing target keyring. Live migration also requires a complete
approved store inventory with authoritative encryption contexts, a quiescent
writer handoff, and separately implemented and verified store-specific
compare-and-swap cutover/rollback. Successful fixture copying cannot establish
that all live references have migrated or that an original key may be retired.
