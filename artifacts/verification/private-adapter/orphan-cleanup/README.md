# Interrupted private CPU launch cleanup

Current actual control proof:
[`20261120T132205Z-4e2457/result.json`](20261120T132205Z-4e2457/result.json).
The ordinary production Docker network allocation is used. Two simultaneous idle
CPU listeners bind18210 on separate internal networks. Both report Torch absent;
there are **zero model loads, inference/generation calls, GPU calls or external
service calls**. This is actual Docker/controller/SQLite evidence, separate from
the prior real-model private serving proof.

The proof simulates a process disappearing after Docker run but before warm-state
commit. It verifies exact root/mount/image/namespace ownership, callback execution
under the actual registry lock, orphan removal, preservation of another active
deployment in the same workspace/account, retained uncertain outcome and denied
automatic qualification retry. It checks encrypted payload erasure, durable
not-started purge tombstones, foreign-row denial, purge after disablement/removal
without warm metadata, feature-disable override and stale-lease cleanup. All own
containers and networks are removed; public routing and frozen runtime CODE stay
unchanged. The exact helper and proof source hashes remain stable during execution.

Owner checks:44 pass with
`.venv/bin/python -m pytest -q ml/test_private_registry.py ml/test_private_cell.py ml/test_private_launch.py ml/test_lineage.py`.
They include the twenty-live-cell bound, pre-warm physical capacity, stopped
lifetime metadata, per-network port reuse, exact network-ID replacement protection
and Docker missing-network versus daemon/authorization errors. The independent
77-case host/API receipt is [`../orphan-independent.json`](../orphan-independent.json).
It covers ownership mismatches, active/completed/stale cases, offline purge,
interrupted removal recovery and the durable completed-action serving gate.
The final actual [three-engine browser follow-up](../browser-20261120T133203Z-3c6a6b.json)
uses the later active-and-approved cleanup callbacks concurrently with real model
qualification. It records91 pre-warm protection observations and removes all three
cells/networks before canonical offline purge acknowledgement. Its dated live
isolation snapshots and later signed-record replay remain distinct.

Cleanup never changes runtime CODE, accepted manifests or model images. An explicit
active set/callback authorizes orphan scanning; the API holds its admin admission
lock and derives current event-bound protection under the registry lock. Only
deployment-specific source dependencies are withdrawn. Signed cleanup records
retain previous outcomes and exact container/network IDs. Empty original networks
are removed by ID; replacements and ambiguous legacy resources are preserved.
Stopped/retired metadata does not consume the twenty-active-cell resource limit.
The API also supplies an exact completed-receipt set: a qualified warm file receipt
without a completed PostgreSQL action is reclaimed after its live lease ends.
Existing standalone callers that omit this approved set retain their old behavior.

Historical outcomes remain distinct:

- `failed-20261120T131421Z-3ccb97.json`: the first idle listener succeeded, but the
  second network hit Docker default address-pool capacity. Its exact owned resource
  was reclaimed. Docker's `network … not found` spelling then prevented the
  original final report write; its log hash and executed helper hashes are retained.
- `20261120T131702Z-fc2f99/result.json`: a proof-only IPAM discovery bug encountered
  null metadata before any listener launched.
- `20261120T131711Z-09277d/result.json`: both listeners passed on two explicitly
  preflight-free proof-only/29 subnets. A subsequent host-only network-ID race guard
  is validated by the current ordinary-allocation proof above.

The root coordinator separately reclaimed thirteen exact empty old fixture networks
in [`../empty-network-cleanup.json`](../empty-network-cleanup.json), without pruning
or touching containers. No earlier failed receipt is relabeled as a later pass.
