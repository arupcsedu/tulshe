# Offline provider invoice ingest

`tools/provider_invoice_ingest.py` is a separately operated finance boundary. The main API/generation `Runtime` remains unchanged and has no invoice secret. This tool never calls a vendor, creates a provider database, runs generation, derives a price, allocates an aggregate bill, converts currency, or changes customer credits. Its only business mutation is the existing `LiveProviderGateway.reconcile_invoice` transaction on an already approved provider evidence ledger. Over-cap circuits, signed credit/refund lines, line idempotency/conflict and unallocated totals keep their original rules.

Default is disabled. An authorized finance operator supplies a private owner-only approval profile, a separate32–128byte HMAC key mount outside the generation ledger directory, one exact original invoice-source file (at most32MiB), and one signed line. The deployment owner must separately ensure the finance key mount is inaccessible to the generation service; path separation alone is not an OS/IAM attestation. Do not put its key or profile settings in main runtime configuration.

```sh
TULSHE_PROVIDER_INVOICE_INGEST=1 .venv/bin/python tools/provider_invoice_ingest.py \
  --profile /private/finance/approved-line.json
```

A finance profile has the exact `FIELDS` in the tool: version `provider-invoice-ingest-v1`, `approved:true`, operator `profile_id`/`authority_id`, an external approval-receipt SHA, UTC approved/expiry times spanning at most24hours, canonical absolute existing database path plus device/inode and schema hash, private finance-key path/hash, private proof path/hash, original source path/hash and byte ceiling, canonical evidence hash, and exact scope. Scope contains the existing invoice/line/request/workspace/provider/account/operation/currency/allocation/line-type fields plus `max_amount_minor`; all must match the signed line. Profile approval is a trusted local operator input, never inferred from supplier prices or an unreviewed amount.

The proof is exactly `{schema_version:'provider-signed-invoice-line-v1', evidence:<existing12-field invoice line>, signature:<64-lowercase-hex HMAC-SHA256>}`. Compute the MAC over the UTF-8 bytes of the existing `services.provider_gateway.gateway.canonical(evidence)` function; do not sign a reformatted or inferred amount. `source_sha256` binds the exact retained original bytes, without OCR, content extraction or automatic conversion. One invocation accepts one JSON object/line, not a batch. The profile also freezes the entire proof and evidence hash, so its authority cannot be reused for changed line facts.

All input files must be regular, owned, private, single-link files with no symlink component. The database directory is private; the existing schema must contain only the four known provider tables with no added triggers/views/customer tables and match the approved schema digest. Missing database paths fail before SQLite open, and writable connections use `mode=rw`, bypassing the generation constructor's create/chmod/schema behavior. Approval/source/key/proof identities are rechecked before and inside the write transaction and before commit; expired or changed authority rolls back. Existing SQLite WAL sidecars must be private regular files.

Public stdout is only status, counts, hashes and allocation/reconciliation flags; no invoice bytes, source paths, workspace/account/request IDs, vendor URLs or key data. `APPLIED` versus `ALREADY_RECORDED` is computed under the same write transaction. A crash after commit but before stdout is ambiguous acknowledgement: retry only the same exact approved signed line, which the original invoice/line idempotency rule deduplicates; never invent a new line ID to retry. Preserve the original provider ledger and source/proof custody.

Reviewed internal proof is not authentic vendor invoice verification, bank/processor settlement, actual economic/TCO evidence, policy approval or production qualification. Genuine invoices, authority/key ownership, rate/account policy and finance review remain external prerequisites. Synthetic SQLite/HMAC tests establish boundary mechanics only.

Tests: `.venv/bin/python -m pytest -q tools/test_provider_invoice_ingest.py`.
